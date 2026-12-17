"""
=============================================================================
DemBase v3 — tests/test_investimentos_desktop.py  (Flet 1.0.1)
Suíte completa de QA & Verificação — Investimentos Desktop (Dark & Light Mode).
=============================================================================
Cobre integralmente todos os requisitos obrigatórios:
1. Renderização completa Desktop (`width=1440`) em Dark Mode & Light Mode:
   - Dataset populado realista (múltiplos cofres, 6 meses nos 2 gráficos,
     6 medalhas conquistadas/bloqueadas, histórico aporte/resgate/rendimento,
     cobertura real de sobrevivência);
   - Estado vazio (`0` ativos, `0` histórico, `0` evolução — zero ZeroDivisionError);
   - 3 estados extremos (`saldo == 0.0`, `saldo < 0.0`, `saldo > 0.0`);
   - Contagem ímpar de ativos (`1` e `3` cofres com placeholder `expand=1`);
   - Remoção do card hero gigante antigo e presença da barra limpa de
     subtítulo + 3 ações (`↻`, `CDI XX,XX% a.a.`, `+ Novo Aporte`).
2. Gradientes 100% opacos (`#RRGGBB`) & Barra Suor vs. Juros:
   - Todos os 4 KPIs usam `T.build_kpi_subtle_gradient` (3 stops opacos,
     ZERO `with_opacity` / `,alpha` / `rgba` / hex 8 dígitos) + `bgcolor` + `border`;
   - Cards de ativos e medalhas conquistadas também usam gradientes 100% opacos;
   - `inv_kpi_suor_bar` funcional com `total > 0`, `total == 0` e negativos
     (zero `ZeroDivisionError`, sem `expand=0` ou `float`).
3. Todas as ações legadas conectadas & funcionais:
   - Callbacks diretos no controlador (`inv_btn_refresh`, `inv_btn_cdi`,
     `inv_btn_novo_aporte`, `inv_btn_editar_meta_{cid}`, `inv_btn_aportar_{cid}`,
     `inv_btn_rendimento_{cid}`, `inv_btn_resgatar_{cid}`, `inv_btn_excluir_mov_{mid}`);
   - Integração ponta a ponta via `criar_view_investimentos(page)` com `db`
     mockado, validando `view._investimentos_desktop_controller`,
     `view._investimentos_desktop_actions` e abertura real dos modais legados.
4. Gráficos lado a lado & Geometria pura:
   - `inv_chart_bola_de_neve` e `inv_chart_historico_mensal` com altura finita
     explicita (180–200px, `PLOT_HEIGHT == 190`);
   - Funções puras `compute_evolucao_chart_geometry` e
     `compute_historico_mensal_geometry` blindadas contra vazio, `None`,
     zeros, negativos, `NaN`, `Inf` e >6 meses.
5. Modo Privacidade (`Olhinho -> R$ •••`):
   - `ocultar_valores=True` mascara KPIs, ativos (saldo, aportes, juros, meta,
     cobertura), ambos os gráficos (rótulos + tooltips), progresso dinâmico de
     medalhas e histórico — ZERO vazamento de valores monetários reais;
   - Alternância via `on_privacy_change` integrada na view.
6. Travas Anti-Regressão:
   - Sidebar Desktop preserva os 7 itens oficiais na ordem exata + rodapé
     (`Configurações`, `Sair`, `Recolher menu`);
   - Mobile (`width=390`) preserva a view Mobile intacta (sem controller Desktop)
     e a Bottom Nav Mobile (`Início`, `Cartões`, `+`, `Análises`, `Mais`);
   - Exports `ROTA_INVESTIMENTOS`, `criar_view_investimentos` e
     `abrir_modal_aporte_sobra_dashboard` preservados.
7. Validador recursivo Anti-Gray-Box (5 regras de `regras_dembase.md`) em Dark
   & Light Mode, populado, vazio, negativo, zero, positivo, ímpar e sob
   `ft.Column(scroll=ft.ScrollMode.AUTO)`.
=============================================================================
"""
from __future__ import annotations

import asyncio
import math
import re
from typing import Any

import flet as ft
import pytest

from core import theme as T
from services import supabase_client as db
from views import investimentos_view as iv
from views import shell_view as sv
from views.widgets import investimentos_charts_desktop as icd
from views.widgets import investimentos_desktop as inv_d


_HEX6_RE = re.compile(r"^#[0-9A-F]{6}$")
_HEX8_RE = re.compile(r"^#[0-9a-fA-F]{8}$")


# =============================================================================
# INFRAESTRUTURA DE TESTE (DUMMY PAGE / SESSION, TRAVESSIA & ANTI-GRAY-BOX)
# =============================================================================
class _DummySession:
    def __init__(self) -> None:
        self._store: dict[str, Any] = {}

    @property
    def store(self):
        return self

    def get(self, key: str, default: Any = None) -> Any:
        return self._store.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value

    def remove(self, key: str) -> None:
        self._store.pop(key, None)


class _DummyPage:
    def __init__(
        self,
        *,
        width: float = 1440.0,
        height: float = 900.0,
        is_dark: bool = True,
        route: str = "/investimentos",
    ) -> None:
        self.web = True
        self.width = width
        self.height = height
        self.platform = ft.PagePlatform.ANDROID if width < 768 else ft.PagePlatform.WINDOWS
        self.route = route
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.session = _DummySession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.overlay: list[Any] = []
        self.views: list[Any] = []
        self.services: list[Any] = []
        self.data: dict[str, Any] = {}
        self.loop = None
        self.on_resize = None
        self.update_calls = 0
        self.navigated_routes: list[str] = []
        self.tasks: list[tuple[Any, tuple, dict]] = []
        self.rebuild_calls = 0

    def _reconstruir_rota(self, forcar_rebuild: bool = False) -> None:
        self.rebuild_calls += 1

    def run_task(self, coro_fn, *args, **kwargs) -> None:
        self.tasks.append((coro_fn, args, kwargs))

    def flush_tasks(self) -> None:
        while self.tasks:
            pendentes = list(self.tasks)
            self.tasks.clear()
            for coro_fn, args, kwargs in pendentes:
                asyncio.run(coro_fn(*args, **kwargs))

    def update(self) -> None:
        self.update_calls += 1

    def navigate(self, rota: str) -> None:
        self.navigated_routes.append(rota)

    def show_dialog(self, dlg: Any) -> None:
        dlg.open = True
        self.overlay.append(dlg)

    def pop_dialog(self) -> None:
        if self.overlay:
            dlg = self.overlay.pop()
            try:
                dlg.open = False
            except Exception:
                pass


def _iter_controls(ctrl: Any):
    if ctrl is None:
        return
    yield ctrl
    for attr in (
        "content",
        "title",
        "subtitle",
        "leading",
        "trailing",
        "bottom_appbar",
        "floating_action_button",
        "appbar",
        "drawer",
    ):
        sub = getattr(ctrl, attr, None)
        if isinstance(sub, ft.Control):
            yield from _iter_controls(sub)
    for attr_list in ("controls", "actions", "items"):
        subs = getattr(ctrl, attr_list, None)
        if isinstance(subs, (list, tuple)):
            for c in subs:
                if isinstance(c, ft.Control):
                    yield from _iter_controls(c)


def _encontrar_por_data(root: Any, data_id: str) -> Any | None:
    for c in _iter_controls(root):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _extrair_textos(root: Any) -> list[str]:
    textos: list[str] = []
    for c in _iter_controls(root):
        if isinstance(c, ft.Text) and c.value is not None:
            textos.append(str(c.value))
    return textos


def _extrair_tooltips(root: Any) -> list[str]:
    dicas: list[str] = []
    for c in _iter_controls(root):
        tip = getattr(c, "tooltip", None)
        if isinstance(tip, str) and tip.strip():
            dicas.append(tip)
    return dicas


def _assert_opaque_hex6(color_str: Any, label: str = "") -> str:
    assert isinstance(color_str, str), f"[{label}] Cor deve ser str, obtido {type(color_str)}"
    s = color_str.strip().upper()
    assert "," not in s, f"[{label}] Proibida transparência ',alpha' no gradiente: {color_str}"
    assert "RGBA" not in s and "RGB(" not in s, f"[{label}] Proibido rgba/rgb no gradiente: {color_str}"
    assert not _HEX8_RE.match(s), f"[{label}] Proibido hex de 8 dígitos: {color_str}"
    assert "TRANSPARENT" not in s, f"[{label}] Proibida cor transparente no gradiente: {color_str}"
    assert len(s) == 7 and _HEX6_RE.match(s), (
        f"[{label}] Cor deve ser hex 100% opaco '#RRGGBB' (7 chars), obtido: {color_str!r}"
    )
    return s


def _assert_kpi_gradient(
    container: ft.Container,
    *,
    expected_accent_hex: str,
    is_dark: bool,
    label: str,
) -> None:
    grad = getattr(container, "gradient", None)
    assert isinstance(grad, ft.LinearGradient), f"[{label}] KPI deve possuir ft.LinearGradient!"
    assert grad.begin == ft.Alignment.TOP_CENTER, f"[{label}] begin deve ser TOP_CENTER"
    assert grad.end == ft.Alignment.BOTTOM_CENTER, f"[{label}] end deve ser BOTTOM_CENTER"
    assert grad.stops == [0.0, 0.36, 1.0], f"[{label}] stops esperados [0.0, 0.36, 1.0], obtido {grad.stops}"
    assert isinstance(grad.colors, list) and len(grad.colors) == 3

    c0 = _assert_opaque_hex6(grad.colors[0], f"{label}:top")
    c1 = _assert_opaque_hex6(grad.colors[1], f"{label}:mid")
    c2 = _assert_opaque_hex6(grad.colors[2], f"{label}:bot")

    expected_surface = "#141B26" if is_dark else "#FFFFFF"
    expected_ratio = T.KPI_GRADIENT_RATIO_DARK if is_dark else T.KPI_GRADIENT_RATIO_LIGHT
    expected_top = T.blend_hex(expected_surface, expected_accent_hex, expected_ratio)

    assert c0 == expected_top, f"[{label}] cor topo esperada {expected_top}, obtida {c0}"
    assert c1 == expected_surface, f"[{label}] cor do meio deve ser {expected_surface}"
    assert c2 == expected_surface, f"[{label}] cor da base deve ser {expected_surface}"
    assert getattr(container, "bgcolor", None) is not None, f"[{label}] bgcolor sólido obrigatório"
    assert getattr(container, "border", None) is not None, f"[{label}] border obrigatória"


def _assert_todos_gradientes_opacos(root: ft.Control, contexto: str = "root") -> int:
    """Garante que TODO ft.LinearGradient na árvore usa exclusivamente cores #RRGGBB opacas."""
    qtd = 0
    for idx, c in enumerate(_iter_controls(root)):
        grad = getattr(c, "gradient", None)
        if isinstance(grad, ft.LinearGradient):
            qtd += 1
            assert grad.colors, f"[{contexto}] LinearGradient #{idx} sem cores"
            for ci, cor in enumerate(grad.colors):
                _assert_opaque_hex6(cor, f"{contexto}/grad[{idx}].colors[{ci}]")
    return qtd


def _auditar_anti_gray_box(
    root: ft.Control,
    caminho: str = "root",
    *,
    dentro_scroll_vertical: bool = False,
) -> None:
    """Validador recursivo estrito das 5 regras Anti-Gray-Box (Flet 1.0.1 / Flutter)."""
    assert root is not None, f"Controle None encontrado em {caminho}"
    tipo = type(root).__name__
    caminho_atual = f"{caminho}/{tipo}"

    # Regra #4: dimensões numéricas sempre finitas e não-negativas
    for attr in ("width", "height", "spacing", "run_spacing"):
        val = getattr(root, attr, None)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            assert math.isfinite(val) and val >= 0, (
                f"[Anti-Gray-Box #4] {caminho_atual}.{attr}={val!r} inválido"
            )

    # Regra #4: ProgressBar clampado em [0.0, 1.0]
    if isinstance(root, ft.ProgressBar) and root.value is not None:
        v = float(root.value)
        assert math.isfinite(v) and 0.0 <= v <= 1.0, (
            f"[Anti-Gray-Box #4] ProgressBar fora de [0,1] em {caminho_atual}: {v}"
        )

    # Regra #3: expand numérico estritamente int >= 1 (nunca 0, negativo ou float)
    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        assert isinstance(exp, int) and exp >= 1, (
            f"[Anti-Gray-Box #3] expand={exp!r} inválido em {caminho_atual}"
        )

    # Regra #5: proibição de hex 8 dígitos (#AARRGGBB)
    for attr in ("bgcolor", "color"):
        c_val = getattr(root, attr, None)
        if isinstance(c_val, str):
            assert not _HEX8_RE.match(c_val.strip()), (
                f"[Anti-Gray-Box #5] Hex de 8 dígitos proibido em {caminho_atual}.{attr}: {c_val}"
            )
    grad = getattr(root, "gradient", None)
    if isinstance(grad, ft.LinearGradient):
        for g_cor in (grad.colors or []):
            if isinstance(g_cor, str):
                assert not _HEX8_RE.match(g_cor.strip()), (
                    f"[Anti-Gray-Box #5] Hex de 8 dígitos em gradiente {caminho_atual}: {g_cor}"
                )

    eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
    scroll_mode = getattr(root, "scroll", None)
    eh_col_scroll = isinstance(root, ft.Column) and scroll_mode in (
        ft.ScrollMode.AUTO,
        ft.ScrollMode.ADAPTIVE,
        ft.ScrollMode.ALWAYS,
        "auto",
        "adaptive",
        "always",
    )

    if hasattr(root, "controls") and isinstance(root.controls, list):
        for idx, filho in enumerate(root.controls):
            assert filho is not None, f"[Anti-Gray-Box #5] None em controls[{idx}] de {caminho_atual}"
            f_exp = getattr(filho, "expand", None)
            exp_ativo = (isinstance(f_exp, bool) and f_exp) or (
                isinstance(f_exp, (int, float)) and not isinstance(f_exp, bool)
            )
            # Regra #1: sem expand dentro de wrap=True
            if eh_wrap and exp_ativo:
                raise AssertionError(
                    f"[Anti-Gray-Box #1] Filho {type(filho).__name__}(expand={f_exp!r}) "
                    f"dentro de {tipo}(wrap=True) em {caminho_atual}[{idx}]"
                )
            # Regra #2: sem expand vertical sob scroll vertical e ListView/GridView finitos
            if eh_col_scroll or dentro_scroll_vertical:
                if isinstance(root, ft.Column) and exp_ativo:
                    raise AssertionError(
                        f"[Anti-Gray-Box #2] Filho {type(filho).__name__}(expand={f_exp!r}) "
                        f"em Column sob scroll vertical em {caminho_atual}[{idx}]"
                    )
                if isinstance(filho, (ft.ListView, ft.GridView)):
                    fh = getattr(filho, "height", None)
                    assert isinstance(fh, (int, float)) and fh > 0, (
                        f"[Anti-Gray-Box #2] {type(filho).__name__} sem height finito sob scroll em {caminho_atual}[{idx}]"
                    )
            if isinstance(filho, ft.Control):
                _auditar_anti_gray_box(
                    filho,
                    f"{caminho_atual}[{idx}]",
                    dentro_scroll_vertical=(eh_col_scroll or dentro_scroll_vertical),
                )

    for attr_single in ("content", "leading", "trailing", "title", "subtitle"):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_anti_gray_box(
                sub,
                f"{caminho_atual}.{attr_single}",
                dentro_scroll_vertical=dentro_scroll_vertical,
            )


# =============================================================================
# FIXTURES / DATASETS REALISTAS (POPULADO, VAZIO, ZERO, NEGATIVO, ÍMPAR)
# =============================================================================
def _make_resumo_populado() -> dict[str, Any]:
    return {
        "patrimonio_total": 6842.55,
        "total_aportado_bruto": 6900.00,
        "total_resgatado": 400.00,
        "total_aportado_liquido": 6500.00,
        "total_rendimentos": 342.55,
        "lucro_pct": 5.27,
        "taxa_cdi_anual": 10.75,
        "renda_mensal_estimada": 59.84,
        "renda_diaria_estimada": 1.99,
        "cofres": [
            {
                "id": "cofre-porquinho",
                "nome": "Porquinho (Reserva de Emergência)",
                "tipo": "reserva_emergencia",
                "cor": "#10B981",
                "icone": "savings",
                "saldo_atual": 4125.40,
                "total_aportado": 4300.00,
                "total_resgatado": 400.00,
                "total_rendimentos": 225.40,
                "meta_valor": 10000.00,
                "percentual_cdi": 100.0,
                "ativo": True,
                "ordem": 1,
            },
            {
                "id": "cofre-cdi",
                "nome": "Renda Fixa (102% CDI)",
                "tipo": "renda_fixa",
                "cor": "#00E676",
                "icone": "rocket_launch",
                "saldo_atual": 2717.15,
                "total_aportado": 2600.00,
                "total_resgatado": 0.00,
                "total_rendimentos": 117.15,
                "meta_valor": 15000.00,
                "percentual_cdi": 102.0,
                "ativo": True,
                "ordem": 2,
            },
        ],
        "evolucao_patrimonial": [
            {"label": "Jul/26", "mes_chave": "2026-07", "aporte_acumulado": 1500.00, "rendimento_acumulado": 18.20, "patrimonio_total": 1518.20},
            {"label": "Ago/26", "mes_chave": "2026-08", "aporte_acumulado": 2600.00, "rendimento_acumulado": 45.60, "patrimonio_total": 2645.60},
            {"label": "Set/26", "mes_chave": "2026-09", "aporte_acumulado": 3800.00, "rendimento_acumulado": 92.15, "patrimonio_total": 3892.15},
            {"label": "Out/26", "mes_chave": "2026-10", "aporte_acumulado": 4900.00, "rendimento_acumulado": 161.80, "patrimonio_total": 5061.80},
            {"label": "Nov/26", "mes_chave": "2026-11", "aporte_acumulado": 5700.00, "rendimento_acumulado": 244.10, "patrimonio_total": 5944.10},
            {"label": "Dez/26", "mes_chave": "2026-12", "aporte_acumulado": 6500.00, "rendimento_acumulado": 342.55, "patrimonio_total": 6842.55},
        ],
        "historico_mensal": [
            {"label": "Jul/26", "mes_chave": "2026-07", "aportes": 1500.00, "rendimentos": 18.20, "resgates": 0.0, "saldo_liquido_mes": 1518.20},
            {"label": "Ago/26", "mes_chave": "2026-08", "aportes": 1100.00, "rendimentos": 27.40, "resgates": 0.0, "saldo_liquido_mes": 1127.40},
            {"label": "Set/26", "mes_chave": "2026-09", "aportes": 1200.00, "rendimentos": 46.55, "resgates": 0.0, "saldo_liquido_mes": 1246.55},
            {"label": "Out/26", "mes_chave": "2026-10", "aportes": 1100.00, "rendimentos": 69.65, "resgates": 200.0, "saldo_liquido_mes": 969.65},
            {"label": "Nov/26", "mes_chave": "2026-11", "aportes": 800.00, "rendimentos": 82.30, "resgates": 0.0, "saldo_liquido_mes": 882.30},
            {"label": "Dez/26", "mes_chave": "2026-12", "aportes": 800.00, "rendimentos": 98.45, "resgates": 200.0, "saldo_liquido_mes": 698.45},
        ],
        "badges": [
            {"id": "primeiro_passo", "titulo": "Primeiro Tijolo", "descricao": "Primeiro aporte no cofre.", "icone": "emoji_events", "atingido": True, "meta_label": "1º Aporte", "progresso": 1.0},
            {"id": "mil_reais", "titulo": "Reserva Inicial", "descricao": "R$ 1.000 acumulados.", "icone": "military_tech", "atingido": True, "meta_label": "R$ 1.000", "progresso": 1.0},
            {"id": "cinco_mil", "titulo": "Clube dos 5K", "descricao": "R$ 5.000 acumulados.", "icone": "shield", "atingido": True, "meta_label": "R$ 5.000", "progresso": 1.0},
            {"id": "dez_mil", "titulo": "Fortaleza 10K", "descricao": "R$ 10.000 acumulados.", "icone": "workspace_premium", "atingido": False, "meta_label": "R$ 10.000", "progresso": 0.68},
            {"id": "constancia", "titulo": "Constância Lendária", "descricao": "3+ meses seguidos.", "icone": "local_fire_department", "atingido": True, "meta_label": "6/3 Meses", "progresso": 1.0},
            {"id": "renda_ativa", "titulo": "Máquina Ligada", "descricao": "Mais de R$ 50 em juros.", "icone": "auto_awesome", "atingido": False, "meta_label": "R$ 34 / R$ 50", "progresso": 0.68},
        ],
        "movimentacoes_recentes": [
            {
                "id": "mov-aporte-1",
                "cofre_id": "cofre-porquinho",
                "tipo": "aporte",
                "valor": 800.00,
                "data": "2026-12-10",
                "descricao": "Aporte mensal dezembro",
                "cofre_nome": "Porquinho (Reserva de Emergência)",
                "cofre_cor": "#10B981",
            },
            {
                "id": "mov-rend-2",
                "cofre_id": "cofre-cdi",
                "tipo": "rendimento",
                "valor": 98.45,
                "data": "2026-12-12",
                "descricao": "Rendimento CDI Dezembro",
                "cofre_nome": "Renda Fixa (102% CDI)",
                "cofre_cor": "#00E676",
            },
            {
                "id": "mov-resg-3",
                "cofre_id": "cofre-porquinho",
                "tipo": "resgate",
                "valor": 200.00,
                "data": "2026-12-14",
                "descricao": "Resgate emergencial farmácia",
                "cofre_nome": "Porquinho (Reserva de Emergência)",
                "cofre_cor": "#10B981",
            },
        ],
    }


def _make_cobertura_populada() -> dict[str, Any]:
    return {
        "custo_individual": 1250.00,
        "custo_casa": 2500.00,
        "meses_individual": 3.3,
        "meses_casa": 1.65,
    }


def _make_resumo_vazio() -> dict[str, Any]:
    return {
        "patrimonio_total": 0.0,
        "total_aportado_bruto": 0.0,
        "total_resgatado": 0.0,
        "total_aportado_liquido": 0.0,
        "total_rendimentos": 0.0,
        "lucro_pct": 0.0,
        "taxa_cdi_anual": 10.75,
        "renda_mensal_estimada": 0.0,
        "renda_diaria_estimada": 0.0,
        "cofres": [],
        "evolucao_patrimonial": [],
        "historico_mensal": [],
        "badges": [],
        "movimentacoes_recentes": [],
    }


def _make_resumo_saldo_zero() -> dict[str, Any]:
    return {
        "patrimonio_total": 0.0,
        "total_aportado_bruto": 0.0,
        "total_resgatado": 0.0,
        "total_aportado_liquido": 0.0,
        "total_rendimentos": 0.0,
        "lucro_pct": 0.0,
        "taxa_cdi_anual": 10.75,
        "renda_mensal_estimada": 0.0,
        "renda_diaria_estimada": 0.0,
        "cofres": [
            {
                "id": "cofre-zero-1",
                "nome": "Porquinho",
                "tipo": "reserva_emergencia",
                "saldo_atual": 0.0,
                "total_aportado": 0.0,
                "total_resgatado": 0.0,
                "total_rendimentos": 0.0,
                "meta_valor": 5000.0,
                "percentual_cdi": 100.0,
            },
            {
                "id": "cofre-zero-2",
                "nome": "102% CDI",
                "tipo": "renda_fixa",
                "saldo_atual": 0.0,
                "total_aportado": 0.0,
                "total_resgatado": 0.0,
                "total_rendimentos": 0.0,
                "meta_valor": 0.0,
                "percentual_cdi": 102.0,
            },
        ],
        "evolucao_patrimonial": [
            {"label": f"M{i}", "mes_chave": f"2026-0{i}", "aporte_acumulado": 0.0, "rendimento_acumulado": 0.0, "patrimonio_total": 0.0}
            for i in range(1, 7)
        ],
        "historico_mensal": [
            {"label": f"M{i}", "mes_chave": f"2026-0{i}", "aportes": 0.0, "rendimentos": 0.0, "resgates": 0.0}
            for i in range(1, 7)
        ],
        "badges": [],
        "movimentacoes_recentes": [],
    }


def _make_resumo_saldo_negativo() -> dict[str, Any]:
    return {
        "patrimonio_total": -350.75,
        "total_aportado_bruto": 200.00,
        "total_resgatado": 400.00,
        "total_aportado_liquido": 0.0,
        "total_rendimentos": -150.75,
        "lucro_pct": -18.40,
        "taxa_cdi_anual": 10.75,
        "renda_mensal_estimada": 0.0,
        "renda_diaria_estimada": 0.0,
        "cofres": [
            {
                "id": "cofre-neg-1",
                "nome": "Porquinho",
                "tipo": "reserva_emergencia",
                "saldo_atual": -350.75,
                "total_aportado": 200.0,
                "total_resgatado": 400.0,
                "total_rendimentos": -150.75,
                "meta_valor": 6000.0,
                "percentual_cdi": 100.0,
            },
        ],
        "evolucao_patrimonial": [
            {"label": "Nov/26", "mes_chave": "2026-11", "aporte_acumulado": -100.0, "rendimento_acumulado": -50.0, "patrimonio_total": -150.0},
            {"label": "Dez/26", "mes_chave": "2026-12", "aporte_acumulado": -200.0, "rendimento_acumulado": -150.75, "patrimonio_total": -350.75},
        ],
        "historico_mensal": [
            {"label": "Nov/26", "mes_chave": "2026-11", "aportes": -100.0, "rendimentos": -50.0, "resgates": 200.0},
            {"label": "Dez/26", "mes_chave": "2026-12", "aportes": -50.0, "rendimentos": -100.75, "resgates": 200.0},
        ],
        "badges": [],
        "movimentacoes_recentes": [
            {
                "id": "mov-neg-1",
                "cofre_id": "cofre-neg-1",
                "tipo": "resgate",
                "valor": 400.0,
                "data": "2026-12-15",
                "descricao": "Resgate total",
                "cofre_nome": "Porquinho",
            }
        ],
    }


def _mock_db_investimentos(
    monkeypatch,
    *,
    resumo: dict[str, Any] | None = None,
    cobertura: dict[str, Any] | None = None,
) -> dict[str, list[Any]]:
    """Mocka todas as chamadas ao Supabase usadas por investimentos_view e shell_view."""
    dados_resumo = _make_resumo_populado() if resumo is None else resumo
    dados_cob = _make_cobertura_populada() if cobertura is None else cobertura
    chamadas: dict[str, list[Any]] = {
        "resumo": [],
        "cobertura": [],
        "invalidar": [],
        "salvar_cdi": [],
        "atualizar_cofre": [],
        "excluir_mov": [],
        "aporte": [],
    }

    monkeypatch.setattr(
        db,
        "obter_resumo_investimentos_patrimonio",
        lambda forcar_atualizacao=False: chamadas["resumo"].append(bool(forcar_atualizacao)) or dados_resumo,
    )
    monkeypatch.setattr(
        db,
        "obter_cobertura_reserva",
        lambda d_ini=None, d_fim=None: chamadas["cobertura"].append((d_ini, d_fim)) or dados_cob,
    )
    monkeypatch.setattr(
        db,
        "listar_cofres_investimento",
        lambda forcar_atualizacao=False: list(dados_resumo.get("cofres") or []),
    )
    monkeypatch.setattr(db, "garantir_cofres_padrao", lambda: None)
    monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "conta-1", "nome": "Santander"}])
    monkeypatch.setattr(
        db,
        "listar_potes",
        lambda: [
            {"id": "pote-1", "nome": "Contas Fixas", "percentual": 50, "posicao": 1},
            {"id": "pote-6", "nome": "Liberdade", "percentual": 10, "posicao": 6},
        ],
    )
    monkeypatch.setattr(
        db,
        "invalidar_cache",
        lambda chave=None: chamadas["invalidar"].append(chave),
    )
    monkeypatch.setattr(
        db,
        "salvar_config_taxa_cdi",
        lambda taxa: chamadas["salvar_cdi"].append(taxa),
    )
    monkeypatch.setattr(
        db,
        "atualizar_cofre_investimento",
        lambda cid, payload: chamadas["atualizar_cofre"].append((cid, payload)),
    )
    monkeypatch.setattr(
        db,
        "excluir_movimentacao_cofre",
        lambda mid: chamadas["excluir_mov"].append(mid),
    )
    monkeypatch.setattr(
        db,
        "registrar_aporte_cofre",
        lambda **kw: chamadas["aporte"].append(kw),
    )
    # Métodos consultados eventualmente pela Shell (perfil/notificações/usuário)
    if hasattr(db, "obter_perfil_atual"):
        monkeypatch.setattr(db, "obter_perfil_atual", lambda: {"id": "p1", "nome": "Denilson"})
    if hasattr(db, "usuario_atual"):
        monkeypatch.setattr(db, "usuario_atual", lambda: None)
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *a, **kw: 0)
    if hasattr(db, "eh_modo_demo"):
        monkeypatch.setattr(db, "eh_modo_demo", lambda *a, **kw: False)

    return chamadas


# =============================================================================
# 1. RENDERIZAÇÃO DESKTOP 1440px (DARK & LIGHT, POPULADO, VAZIO, EXTREMOS, ÍMPAR)
# =============================================================================
class TestRenderizacaoDesktopDarkLight:
    @pytest.mark.parametrize("is_dark", [True, False])
    def test_desktop_1440_populado_completo_dark_e_light(self, monkeypatch, is_dark):
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=1440.0, height=900.0, is_dark=is_dark)

        view = iv.criar_view_investimentos(page)
        ctrl = getattr(view, "_investimentos_desktop_controller", None)
        assert ctrl is not None
        assert ctrl.is_dark is is_dark

        root = ctrl.root
        textos = " | ".join(_extrair_textos(root))

        # 1) Hero gigante legado removido; barra superior 1-linha presente com subtítulo + 3 ações
        assert "Acompanhe seu patrimônio acumulado, juros compostos e renda passiva em um só lugar" in textos
        assert "O EFEITO BOLA DE NEVE" not in textos.upper()
        assert "MEU SUOR VS. JUROS" not in textos.upper()

        header_bar = _encontrar_por_data(root, "inv_header_bar")
        assert header_bar is not None
        assert _encontrar_por_data(root, "inv_btn_refresh") is not None
        btn_cdi = _encontrar_por_data(root, "inv_btn_cdi")
        assert btn_cdi is not None
        assert "CDI 10,75% a.a." in " | ".join(_extrair_textos(btn_cdi))
        btn_novo = _encontrar_por_data(root, "inv_btn_novo_aporte")
        assert btn_novo is not None
        assert "Novo Aporte" in " | ".join(_extrair_textos(btn_novo))

        # 2) 4 KPIs Executivos com valores reais
        assert "Patrimônio Acumulado" in textos
        assert "R$ 6.842,55" in textos
        assert "+5,27% de lucro geral" in textos
        assert "Meu Suor (Aportado)" in textos
        assert "R$ 6.500,00" in textos
        assert "Juros Compostos (Lucro)" in textos
        assert "R$ 342,55" in textos
        assert "Máquina de Renda Passiva" in textos
        assert "R$ 59,84 / mês" in textos
        assert "R$ 1,99 / dia" in textos

        # 3) Ativos no Cofre (2 ativos + cobertura real na Reserva)
        assert "Meus Ativos no Cofre" in textos
        assert "2 ativos" in textos
        assert _encontrar_por_data(root, "inv_asset_card_cofre-porquinho") is not None
        assert _encontrar_por_data(root, "inv_asset_card_cofre-cdi") is not None
        cob_pill = _encontrar_por_data(root, "inv_cobertura_reserva_cofre-porquinho")
        assert cob_pill is not None
        txt_cob = " | ".join(_extrair_textos(cob_pill))
        assert "3,3m individual" in txt_cob
        assert "1,6m casa" in txt_cob or "1,7m casa" in txt_cob

        # 4) 2 Gráficos lado a lado
        assert _encontrar_por_data(root, "inv_charts_row") is not None
        assert _encontrar_por_data(root, "inv_chart_bola_de_neve") is not None
        assert _encontrar_por_data(root, "inv_chart_historico_mensal") is not None
        assert "Efeito Bola de Neve (Evolução Patrimonial)" in textos
        assert "Histórico Mensal: Aportes vs. Juros" in textos

        # 5) 6 Medalhas de Conquista
        assert "Conquistas e Marcos Patrimoniais" in textos
        assert "4 de 6 conquistadas" in textos
        conq_row = _encontrar_por_data(root, "inv_conquistas_row")
        assert conq_row is not None and len(conq_row.controls) == 6
        assert "★ Conquistado" in textos

        # 6) Histórico Recente unificado (aporte, rendimento, resgate)
        hist_card = _encontrar_por_data(root, "inv_historico_card")
        assert hist_card is not None
        txt_hist = " | ".join(_extrair_textos(hist_card))
        assert "Histórico Recente de Movimentações" in txt_hist
        assert "Aporte mensal dezembro" in txt_hist
        assert "Rendimento CDI Dezembro" in txt_hist
        assert "Resgate emergencial farmácia" in txt_hist
        assert "+R$ 800,00" in txt_hist
        assert "+R$ 98,45" in txt_hist
        assert "-R$ 200,00" in txt_hist

        _auditar_anti_gray_box(view, f"inv_desktop_populado[dark={is_dark}]")

    @pytest.mark.parametrize("is_dark", [True, False])
    def test_desktop_estado_vazio_zero_ativos_zero_historico_zero_evolucao(self, is_dark):
        page = _DummyPage(width=1440.0, is_dark=is_dark)
        ctrl = inv_d.construir_investimentos_desktop(page, is_dark=is_dark)
        ctrl.set_data(_make_resumo_vazio(), {}, is_dark=is_dark, atualizar_ui=False)

        root = ctrl.root
        textos = " | ".join(_extrair_textos(root))

        assert "0 ativos" in textos
        assert _encontrar_por_data(root, "inv_ativos_empty") is not None
        assert _encontrar_por_data(root, "inv_historico_empty") is not None
        assert "0 de 6 conquistadas" in textos
        assert "0% do patrimônio" in textos
        assert "R$ 0,00" in textos

        bar = _encontrar_por_data(root, "inv_kpi_suor_bar")
        assert isinstance(bar, ft.ProgressBar)
        assert bar.value == pytest.approx(0.0)

        # Envelopado sob Column(scroll=AUTO) como no Shell Desktop real
        envoltorio_scroll = ft.Column(scroll=ft.ScrollMode.AUTO, controls=[root])
        _auditar_anti_gray_box(envoltorio_scroll, f"inv_vazio[dark={is_dark}]")

    @pytest.mark.parametrize("is_dark", [True, False])
    @pytest.mark.parametrize("qtd_ativos", [1, 3])
    def test_contagem_impar_de_ativos_preenche_coluna_com_placeholder_expand_1(self, is_dark, qtd_ativos):
        base = _make_resumo_populado()
        cofre_extra = {
            "id": "cofre-custom-3",
            "nome": "Tesouro Selic",
            "tipo": "personalizado",
            "saldo_atual": 1200.0,
            "total_aportado": 1150.0,
            "total_resgatado": 0.0,
            "total_rendimentos": 50.0,
            "meta_valor": 0.0,
        }
        todos = [base["cofres"][0], base["cofres"][1], cofre_extra]
        base["cofres"] = todos[:qtd_ativos]

        page = _DummyPage(width=1440.0, is_dark=is_dark)
        ctrl = inv_d.construir_investimentos_desktop(page, is_dark=is_dark)
        ctrl.set_data(base, _make_cobertura_populada(), is_dark=is_dark, atualizar_ui=False)

        sec = _encontrar_por_data(ctrl.root, "inv_ativos_section")
        assert sec is not None
        txt_sec = " | ".join(_extrair_textos(sec))
        expected_pill = "1 ativo" if qtd_ativos == 1 else f"{qtd_ativos} ativos"
        assert expected_pill in txt_sec

        grade_col = sec.controls[1]
        assert isinstance(grade_col, ft.Column)
        assert len(grade_col.controls) == math.ceil(qtd_ativos / 2)
        ultima_linha = grade_col.controls[-1]
        assert isinstance(ultima_linha, ft.Row)
        assert len(ultima_linha.controls) == 2
        placeholder = ultima_linha.controls[1]
        assert isinstance(placeholder, ft.Container)
        assert placeholder.expand == 1
        assert placeholder.content is None

        _auditar_anti_gray_box(
            ft.Column(scroll=ft.ScrollMode.AUTO, controls=[ctrl.root]),
            f"inv_impar_{qtd_ativos}[dark={is_dark}]",
        )


# =============================================================================
# 2. GRADIENTES 100% OPACOS & BARRA SUOR VS. JUROS
# =============================================================================
class TestGradientesOpacosEBarraSuor:
    @pytest.mark.parametrize("is_dark", [True, False])
    def test_4_kpis_usam_build_kpi_subtle_gradient_e_todos_gradientes_sao_opacos(self, is_dark):
        page = _DummyPage(width=1440.0, is_dark=is_dark)
        ctrl = inv_d.construir_investimentos_desktop(page, is_dark=is_dark)
        ctrl.set_data(_make_resumo_populado(), _make_cobertura_populada(), is_dark=is_dark, atualizar_ui=False)

        pal = inv_d._obter_paleta_inv_desktop(is_dark)
        mapa_kpis = {
            "inv_kpi_patrimonio": pal["primary_accent"],
            "inv_kpi_suor": pal["indigo_accent"],
            "inv_kpi_juros": pal["primary_accent"],
            "inv_kpi_renda_passiva": pal["cyan_accent"],
        }
        for kpi_id, accent_hex in mapa_kpis.items():
            card = _encontrar_por_data(ctrl.root, kpi_id)
            assert isinstance(card, ft.Container), f"KPI {kpi_id} não encontrado"
            _assert_kpi_gradient(card, expected_accent_hex=accent_hex, is_dark=is_dark, label=kpi_id)

        # Ativos + 4 medalhas conquistadas também têm gradientes 100% opacos
        for asset_id in ("inv_asset_card_cofre-porquinho", "inv_asset_card_cofre-cdi"):
            card_a = _encontrar_por_data(ctrl.root, asset_id)
            assert isinstance(card_a, ft.Container)
            assert isinstance(card_a.gradient, ft.LinearGradient)
            for cor in card_a.gradient.colors:
                _assert_opaque_hex6(cor, asset_id)

        badge_unlocked = _encontrar_por_data(ctrl.root, "inv_badge_primeiro_passo")
        assert isinstance(badge_unlocked, ft.Container)
        assert isinstance(badge_unlocked.gradient, ft.LinearGradient)
        for cor in badge_unlocked.gradient.colors:
            _assert_opaque_hex6(cor, "inv_badge_primeiro_passo")

        badge_locked = _encontrar_por_data(ctrl.root, "inv_badge_dez_mil")
        assert isinstance(badge_locked, ft.Container)
        assert badge_locked.gradient is None

        # Varredura global em TODOS os LinearGradients da árvore inteira
        total_grads = _assert_todos_gradientes_opacos(ctrl.root, f"inv_all_grads[dark={is_dark}]")
        assert total_grads == 4 + 2 + 4  # 4 KPIs + 2 ativos + 4 badges conquistadas

    @pytest.mark.parametrize(
        "suor,juros,expected_ratio",
        [
            (6500.0, 342.55, 6500.0 / (6500.0 + 342.55)),
            (0.0, 0.0, 0.0),
            (1000.0, 0.0, 1.0),
            (0.0, 250.0, 0.0),
            (-500.0, -100.0, 0.0),
            (float("nan"), float("inf"), 0.0),
        ],
    )
    def test_barra_suor_vs_juros_segura_sem_zero_division_nem_expand_invalido(
        self, suor, juros, expected_ratio
    ):
        resumo = _make_resumo_vazio()
        resumo["total_aportado_liquido"] = suor
        resumo["total_rendimentos"] = juros
        resumo["patrimonio_total"] = (0.0 if not math.isfinite(suor) else suor) + (
            0.0 if not math.isfinite(juros) else juros
        )

        ctrl = inv_d.construir_investimentos_desktop(_DummyPage(), is_dark=True)
        ctrl.set_data(resumo, {}, is_dark=True, atualizar_ui=False)

        bar = _encontrar_por_data(ctrl.root, "inv_kpi_suor_bar")
        assert isinstance(bar, ft.ProgressBar)
        assert bar.value is not None
        assert math.isfinite(bar.value) and 0.0 <= bar.value <= 1.0
        assert bar.value == pytest.approx(expected_ratio, abs=1e-4)
        assert bar.height == 6
        # Garante que expand nunca é 0 nem float
        assert bar.expand is None or (isinstance(bar.expand, int) and bar.expand >= 1)
        _auditar_anti_gray_box(ctrl.root, "suor_bar_check")


# =============================================================================
# 3. TODAS AS AÇÕES LEGADAS CONECTADAS & INTEGRAÇÃO criar_view_investimentos
# =============================================================================
class TestAcoesLegadasEIntegracao:
    def test_todos_os_8_callbacks_diretos_no_controlador_desktop(self):
        eventos: dict[str, list[Any]] = {
            "refresh": [],
            "cdi": [],
            "novo_aporte": [],
            "editar_meta": [],
            "aportar": [],
            "rendimento": [],
            "resgatar": [],
            "excluir_mov": [],
        }

        ctrl = inv_d.construir_investimentos_desktop(
            _DummyPage(),
            is_dark=True,
            on_refresh=lambda *_: eventos["refresh"].append(True),
            on_config_cdi=lambda *_: eventos["cdi"].append(True),
            on_novo_aporte=lambda *_: eventos["novo_aporte"].append(True),
            on_editar_meta=lambda cf: eventos["editar_meta"].append(cf["id"]),
            on_aportar_cofre=lambda cf: eventos["aportar"].append(cf["id"]),
            on_rendimento_cofre=lambda cf: eventos["rendimento"].append(cf["id"]),
            on_resgatar_cofre=lambda cf: eventos["resgatar"].append(cf["id"]),
            on_excluir_movimentacao=lambda mid: eventos["excluir_mov"].append(mid),
        )
        ctrl.set_data(_make_resumo_populado(), _make_cobertura_populada(), atualizar_ui=False)

        _encontrar_por_data(ctrl.root, "inv_btn_refresh").on_click(None)
        _encontrar_por_data(ctrl.root, "inv_btn_cdi").on_click(None)
        _encontrar_por_data(ctrl.root, "inv_btn_novo_aporte").on_click(None)
        _encontrar_por_data(ctrl.root, "inv_btn_editar_meta_cofre-porquinho").on_click(None)
        _encontrar_por_data(ctrl.root, "inv_btn_aportar_cofre-cdi").on_click(None)
        _encontrar_por_data(ctrl.root, "inv_btn_rendimento_cofre-porquinho").on_click(None)
        _encontrar_por_data(ctrl.root, "inv_btn_resgatar_cofre-porquinho").on_click(None)
        _encontrar_por_data(ctrl.root, "inv_btn_excluir_mov_mov-resg-3").on_click(None)

        assert eventos == {
            "refresh": [True],
            "cdi": [True],
            "novo_aporte": [True],
            "editar_meta": ["cofre-porquinho"],
            "aportar": ["cofre-cdi"],
            "rendimento": ["cofre-porquinho"],
            "resgatar": ["cofre-porquinho"],
            "excluir_mov": ["mov-resg-3"],
        }

    def test_integracao_criar_view_investimentos_dispara_todos_modais_e_refresh(self, monkeypatch):
        chamadas = _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=1440.0, height=900.0, is_dark=True)

        view = iv.criar_view_investimentos(page)
        ctrl = getattr(view, "_investimentos_desktop_controller", None)
        actions = getattr(view, "_investimentos_desktop_actions", None)
        assert ctrl is not None
        assert isinstance(actions, dict)

        for chave in (
            "refresh",
            "config_cdi",
            "novo_aporte",
            "editar_meta",
            "aportar_cofre",
            "rendimento_cofre",
            "resgatar_cofre",
            "excluir_movimentacao",
            "carregar_dados",
            "privacy",
        ):
            assert chave in actions and callable(actions[chave])

        # 1) Refresh chama db.obter_resumo_investimentos_patrimonio(forcar_atualizacao=True)
        qtd_antes = len(chamadas["resumo"])
        _encontrar_por_data(ctrl.root, "inv_btn_refresh").on_click(None)
        assert len(chamadas["resumo"]) == qtd_antes + 1
        assert chamadas["resumo"][-1] is True

        # 2) Todos os 7 botões de modal abrem ft.AlertDialog no page.overlay
        botoes_modais = [
            "inv_btn_cdi",
            "inv_btn_novo_aporte",
            "inv_btn_editar_meta_cofre-porquinho",
            "inv_btn_aportar_cofre-porquinho",
            "inv_btn_rendimento_cofre-cdi",
            "inv_btn_resgatar_cofre-porquinho",
            "inv_btn_excluir_mov_mov-aporte-1",
        ]
        for btn_id in botoes_modais:
            page.overlay.clear()
            btn = _encontrar_por_data(ctrl.root, btn_id)
            assert btn is not None and callable(btn.on_click), f"Botão {btn_id} ausente ou sem on_click"
            btn.on_click(None)
            assert any(isinstance(d, ft.AlertDialog) for d in page.overlay), (
                f"Clique em {btn_id} não abriu AlertDialog!"
            )

        # 3) Loading indicator funciona sem violar Anti-Gray-Box
        ctrl.set_loading(True, atualizar_ui=False)
        assert _encontrar_por_data(ctrl.root, "inv_loading_ring") is not None
        _auditar_anti_gray_box(ctrl.root, "inv_loading_on")
        ctrl.set_loading(False, atualizar_ui=False)
        assert _encontrar_por_data(ctrl.root, "inv_loading_ring") is None


# =============================================================================
# 4. GRÁFICOS LADO A LADO & GEOMETRIA PURA
# =============================================================================
class TestGraficosLadoALadoEGeometriaPura:
    def test_altura_finita_180_a_200px_em_ambos_os_cards(self):
        assert 180 <= icd.PLOT_HEIGHT <= 200
        assert icd.LABEL_BAND_HEIGHT + icd.BAR_PLOT_HEIGHT + icd.X_AXIS_HEIGHT == icd.PLOT_HEIGHT

        res = _make_resumo_populado()
        for is_dark in (True, False):
            secao = icd.construir_secao_graficos_desktop(
                res["evolucao_patrimonial"],
                res["historico_mensal"],
                is_dark=is_dark,
            )
            assert isinstance(secao, ft.Row) and secao.wrap is False
            c_esq = _encontrar_por_data(secao, "inv_chart_bola_de_neve")
            c_dir = _encontrar_por_data(secao, "inv_chart_historico_mensal")
            assert c_esq is not None and c_dir is not None
            assert c_esq.expand == 1 and c_dir.expand == 1

            for nome, card in (("bola_de_neve", c_esq), ("historico_mensal", c_dir)):
                stacks = [c for c in _iter_controls(card) if isinstance(c, ft.Stack)]
                assert len(stacks) == 1, f"{nome} deve ter 1 ft.Stack de plotagem"
                assert stacks[0].height == icd.PLOT_HEIGHT
                assert 180 <= stacks[0].height <= 200

            _auditar_anti_gray_box(
                ft.Column(scroll=ft.ScrollMode.AUTO, controls=[secao]),
                f"charts_row[dark={is_dark}]",
            )

    def test_geometria_evolucao_populada_truncamento_6_meses_e_soma_segmentos(self):
        # 8 meses -> deve manter exatamente os 6 mais recentes
        dados_8 = [
            {
                "label": f"M{i}/26",
                "mes_chave": f"2026-{i:02d}",
                "aporte_acumulado": 500.0 * i,
                "rendimento_acumulado": 40.0 * i,
                "patrimonio_total": 540.0 * i,
            }
            for i in range(1, 9)
        ]
        geom = icd.compute_evolucao_chart_geometry(dados_8)
        assert geom["has_data"] is True
        assert geom["all_zero"] is False
        assert geom["count"] == 6
        assert [b["label"] for b in geom["bars"]] == [f"M{i}/26" for i in range(3, 9)]
        assert geom["latest_index"] == 5
        assert geom["bars"][-1]["is_latest"] is True
        assert geom["bars"][-1]["total_height"] == pytest.approx(icd.MAX_BAR_HEIGHT)

        for b in geom["bars"]:
            assert b["is_zero"] is False
            assert b["aporte_height"] > 0 and b["rendimento_height"] > 0
            assert b["aporte_height"] + b["rendimento_height"] == pytest.approx(b["total_height"], abs=0.05)

    @pytest.mark.parametrize(
        "entrada",
        [
            None,
            [],
            ["invalido", None, 123],
            [
                {"label": "Out/26", "aporte_acumulado": 0.0, "rendimento_acumulado": 0.0, "patrimonio_total": 0.0},
                {"label": "Nov/26", "aporte_acumulado": 0.0, "rendimento_acumulado": 0.0, "patrimonio_total": 0.0},
            ],
            [
                {"label": "Neg", "aporte_acumulado": -300.0, "rendimento_acumulado": -50.0, "patrimonio_total": -350.0},
                {"label": "NaN", "aporte_acumulado": float("nan"), "rendimento_acumulado": float("inf"), "patrimonio_total": -float("inf")},
                {"label": "SoJuros", "aporte_acumulado": 0.0, "rendimento_acumulado": 150.0, "patrimonio_total": 150.0},
                {"label": "SoAporte", "aporte_acumulado": 300.0, "rendimento_acumulado": 0.0, "patrimonio_total": 300.0},
            ],
        ],
    )
    def test_geometria_evolucao_casos_extremos_sem_zero_division(self, entrada):
        geom = icd.compute_evolucao_chart_geometry(
            entrada,
            max_bar_height=float("nan"),
            stub_height=-5.0,
            max_items=0,
        )
        assert math.isfinite(geom["max_value"]) and geom["max_value"] >= 0.0
        assert math.isfinite(geom["max_bar_height"]) and geom["max_bar_height"] > 0.0
        for b in geom["bars"]:
            assert math.isfinite(b["total_height"]) and b["total_height"] >= 0.0
            assert math.isfinite(b["aporte_height"]) and b["aporte_height"] >= 0.0
            assert math.isfinite(b["rendimento_height"]) and b["rendimento_height"] >= 0.0
            assert 0.0 <= b["ratio"] <= 1.0

    @pytest.mark.parametrize(
        "entrada",
        [
            None,
            [],
            ["lixo", None],
            [{"label": "Z1", "aportes": 0.0, "rendimentos": 0.0}],
            [
                {"label": "Neg", "aportes": -100.0, "rendimentos": -20.0, "resgates": -5.0},
                {"label": "NaN", "aportes": float("nan"), "rendimentos": float("inf"), "resgates": float("nan")},
                {"label": "Pos", "aportes": 500.0, "rendimentos": 42.5, "resgates": 100.0},
            ],
        ],
    )
    def test_geometria_historico_mensal_casos_extremos_sem_zero_division(self, entrada):
        geom = icd.compute_historico_mensal_geometry(
            entrada,
            max_bar_height=0.0,
            stub_height=float("inf"),
            max_items=-2,
        )
        assert math.isfinite(geom["max_value"]) and geom["max_value"] >= 0.0
        for b in geom["bars"]:
            assert math.isfinite(b["aporte_height"]) and b["aporte_height"] >= 0.0
            assert math.isfinite(b["rendimento_height"]) and b["rendimento_height"] >= 0.0
            assert 0.0 <= b["aporte_ratio"] <= 1.0
            assert 0.0 <= b["rendimento_ratio"] <= 1.0


# =============================================================================
# 5. MODO PRIVACIDADE (OLHINHO -> R$ •••) SEM VAZAMENTO EM TEXTOS OU TOOLTIPS
# =============================================================================
class TestModoPrivacidade:
    @pytest.mark.parametrize("is_dark", [True, False])
    def test_privacidade_mascara_kpis_ativos_graficos_tooltips_e_historico(self, monkeypatch, is_dark):
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=1440.0, height=900.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_desktop_controller

        # Liga modo privacidade via callback oficial da Top Bar
        view._investimentos_desktop_actions["privacy"](True)
        assert ctrl.ocultar_valores is True

        todos_textos = " | ".join(_extrair_textos(ctrl.root))
        todos_tooltips = " | ".join(_extrair_tooltips(ctrl.root))
        tudo = f"{todos_textos} || {todos_tooltips}"

        assert "R$ •••" in todos_textos
        assert "•••" in todos_textos
        assert "R$ •••" in todos_tooltips
        assert "Cobertura real: ••• meses" in todos_textos
        assert "R$ ••• / R$ 50" in todos_textos

        # ZERO vazamento de qualquer valor monetário real do usuário (KPIs, ativos, cobertura, gráficos, histórico)
        valores_sensiveis = (
            "6.842,55",
            "6.500,00",
            "342,55",
            "59,84",
            "1,99",
            "4.125,40",
            "2.717,15",
            "225,40",
            "117,15",
            "1.250,00",
            "2.500,00",
            "3,3m individual",
            "1.518,20",
            "2.645,60",
            "3.892,15",
            "5.061,80",
            "5.944,10",
            "1.500,00",
            "800,00",
            "98,45",
            "200,00",
            "R$ 34 /",
            "6,8k",
            "5,9k",
            "5,1k",
        )
        for vazamento in valores_sensiveis:
            assert vazamento not in tudo, f"Valor sensível {vazamento!r} vazou no modo privacidade!"

        # Desliga modo privacidade -> valores voltam imediatamente
        view._investimentos_desktop_actions["privacy"](False)
        assert ctrl.ocultar_valores is False
        textos_visiveis = " | ".join(_extrair_textos(ctrl.root))
        assert "R$ 6.842,55" in textos_visiveis
        assert "R$ 4.125,40" in textos_visiveis
        assert "+R$ 800,00" in textos_visiveis

        _auditar_anti_gray_box(view, f"inv_privacy_toggle[dark={is_dark}]")


# =============================================================================
# 6. ANTI-REGRESSÃO (SIDEBAR DESKTOP, MOBILE 390, BOTTOM NAV, EXPORTS, RESIZE)
# =============================================================================
class TestAntiRegressaoShellEMobile:
    def test_sidebar_desktop_preserva_7_itens_em_ordem_oficial_e_rodape(self, monkeypatch):
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=1440.0, height=900.0, is_dark=True)
        # Mantém sidebar expandida para ler os textos diretamente
        page.session.set("sidebar_recolhida", False)

        view = iv.criar_view_investimentos(page)
        sidebar = _encontrar_por_data(view, "desktop_sidebar")
        assert sidebar is not None

        esperado_nav = [
            "Início",
            "Contas & Cartões",
            "DemBoxes",
            "Investimentos",
            "Plano de Ondas",
            "Análises",
            "Relatórios",
        ]
        assert [item["label"] for item in sv._NAV_ITEMS] == esperado_nav

        txts_sidebar = _extrair_textos(sidebar)
        # Confirma ordem exata dos 7 itens na sidebar renderizada
        posicoes = [txts_sidebar.index(lbl) for lbl in esperado_nav]
        assert posicoes == sorted(posicoes), f"Ordem da sidebar alterada: {txts_sidebar}"

        # Confirma rodapé oficial intacto
        txt_joined = " | ".join(txts_sidebar)
        assert "Configurações" in txt_joined
        assert "Sair" in txt_joined
        assert "Recolher menu" in txt_joined or "Expandir menu" in txt_joined

    @pytest.mark.parametrize("is_dark", [True, False])
    def test_mobile_390_preserva_layout_mobile_intacto_e_bottom_nav(self, monkeypatch, is_dark):
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark)

        view = iv.criar_view_investimentos(page)
        # Mobile NÃO ativa controlador Desktop
        assert getattr(view, "_investimentos_desktop_controller", None) is None
        assert getattr(view, "_investimentos_desktop_actions", None) is None

        # Layout Mobile legado intacto
        txts_view = " | ".join(_extrair_textos(view))
        assert "MEUS ATIVOS NO COFRE" in txts_view
        assert "CONQUISTAS E MARCOS PATRIMONIAIS" in txts_view
        assert "HISTÓRICO RECENTE DE MOVIMENTAÇÕES" in txts_view
        assert _encontrar_por_data(view, "inv_desktop_root") is None

        # Bottom Nav Mobile intacta: Início, Cartões, FAB (+), Análises, Mais
        assert view.bottom_appbar is not None
        assert view.floating_action_button is not None
        txts_bottom = _extrair_textos(view.bottom_appbar)
        assert txts_bottom == ["Início", "Cartões", "Análises", "Mais"]

    def test_exports_publicos_e_modal_aporte_sobra_dashboard_preservados(self, monkeypatch):
        assert iv.ROTA_INVESTIMENTOS == "/investimentos"
        assert callable(iv.criar_view_investimentos)
        assert callable(iv.abrir_modal_aporte_sobra_dashboard)

        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=1440.0, is_dark=True)
        iv.abrir_modal_aporte_sobra_dashboard(page, valor_sugerido=500.0)
        assert any(isinstance(d, ft.AlertDialog) for d in page.overlay)

    def test_resize_cruzando_breakpoint_solicita_reconstrucao_de_rota(self, monkeypatch):
        from core import nav_guard

        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=1440.0, height=900.0, is_dark=True)
        iv.criar_view_investimentos(page)
        assert callable(page.on_resize)

        # Mesmo lado Desktop (1440 -> 1280) não reconstrói
        page.width = 1280.0
        page.on_resize(None)
        assert page.rebuild_calls == 0

        # Cruza breakpoint Desktop 1024px (1280 -> 900) dispara rebuild exato 1x
        page.width = 900.0
        page.on_resize(None)
        assert page.rebuild_calls == 1

        # Quando o router real reconstrói, o token de nav_guard avança evitando rebuild duplicado
        nav_guard.nova_navegacao(page)
        page.width = 390.0
        page.on_resize(None)
        assert page.rebuild_calls >= 1


# =============================================================================
# 7. AUDITORIA RECURSIVA ANTI-GRAY-BOX NOS 3 ESTADOS EXTREMOS (DARK & LIGHT)
# =============================================================================
class TestAuditoriaAntiGrayBoxEstadosExtremos:
    @pytest.mark.parametrize("is_dark", [True, False])
    @pytest.mark.parametrize(
        "estado_nome,resumo_factory,cobertura",
        [
            ("saldo_zero", _make_resumo_saldo_zero, {"custo_individual": 0.0, "custo_casa": 0.0}),
            ("saldo_negativo", _make_resumo_saldo_negativo, {"custo_individual": 1200.0, "custo_casa": 2400.0}),
            ("saldo_positivo", _make_resumo_populado, _make_cobertura_populada()),
            ("vazio", _make_resumo_vazio, {}),
        ],
    )
    def test_anti_gray_box_completo_e_sob_column_scroll_auto(
        self, monkeypatch, is_dark, estado_nome, resumo_factory, cobertura
    ):
        resumo = resumo_factory()
        if estado_nome == "saldo_zero":
            assert resumo["patrimonio_total"] == pytest.approx(0.0)
        elif estado_nome == "saldo_negativo":
            assert resumo["patrimonio_total"] < 0.0
        elif estado_nome == "saldo_positivo":
            assert resumo["patrimonio_total"] > 0.0

        _mock_db_investimentos(monkeypatch, resumo=resumo, cobertura=cobertura)
        page = _DummyPage(width=1440.0, height=900.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_desktop_controller

        # 1) Árvore completa da View (inclui Shell Desktop + Column(scroll=AUTO))
        _auditar_anti_gray_box(view, f"view[{estado_nome}|dark={is_dark}]")

        # 2) Explicitamente sob Column(scroll=AUTO)
        _auditar_anti_gray_box(
            ft.Column(scroll=ft.ScrollMode.AUTO, controls=[ctrl.root]),
            f"scroll_auto[{estado_nome}|dark={is_dark}]",
        )

        # 3) Também em modo privacidade ativo
        ctrl.set_privacidade(True, atualizar_ui=False)
        _auditar_anti_gray_box(
            ft.Column(scroll=ft.ScrollMode.AUTO, controls=[ctrl.root]),
            f"scroll_auto_priv[{estado_nome}|dark={is_dark}]",
        )

        # 4) Nenhum gradiente com opacidade vazada em qualquer estado
        _assert_todos_gradientes_opacos(ctrl.root, f"grads[{estado_nome}|dark={is_dark}]")
