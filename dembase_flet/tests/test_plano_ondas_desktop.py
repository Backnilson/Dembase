"""
=============================================================================
DemBase v3 — tests/test_plano_ondas_desktop.py  (Flet 1.0.1)
Suíte completa de QA & Verificação — Plano de Ondas Desktop (Dark & Light Mode).
=============================================================================
Cobre integralmente todos os requisitos obrigatórios:
1. Função pura `compute_wave_chart_geometry`:
   - Todas as ondas R$ 0,00 (y_zero centralizado e nós exatamente sobre y_zero);
   - Todas positivas > 0 (y_zero próximo à margem inferior, curva acima);
   - Todas negativas < 0 (y_zero próximo à margem superior, curva abaixo);
   - Múltiplos cruzamentos do zero (neg -> pos -> neg e neg -> pos -> neg -> pos);
   - 1 onda, 2 ondas, 3 ondas, 4 ondas, 5 ondas (`x_i = (i + 0.5) / N * width`);
   - Dimensões inválidas/zero/NaN/Inf/lista vazia sem `ZeroDivisionError`;
   - Verificação matemática exata de que cada nó `(x_i, y_i)` coincide com a
     coordenada da curva (`curve_points` e extremos dos `bezier_segments`).
2. Renderização Desktop (`width=1440`) em Dark Mode e Light Mode:
   - Barra limpa em 1 linha (subtítulo + pílula `Ponte da Virada`, sem repetir
     o título "Plano de Ondas" em card redundante);
   - 2 cards executivos superiores com `build_kpi_subtle_gradient` 100% opaco
     (`#RRGGBB`, 7 chars, `stops=[0.0, 0.36, 1.0]`, zero vazamento de sombra);
   - Card assinatura `Curva das 4 Ondas` (`cv.Canvas` + barra seletora de 4 cards);
   - Painel inferior contextual (`expand=46` Raio-X + `expand=54` Contas & Lançamentos);
   - Contraste Light Mode (`#FFFFFF` em botões verdes sólidos sobre `#047857`).
3. Interatividade e isolamento em `page.session`:
   - Seleção inicial padrão na `Onda Atual` (ou Onda 1 quando não há atual);
   - Troca de seleção entre ondas (`Onda 1` -> `Onda 3` -> `Onda 4`) clicando
     tanto na barra seletora quanto nas colunas do gráfico, atualizando Raio-X
     e Contas & Lançamentos em tempo real;
   - Isolamento multi-usuário em `page.session` + revalidação ao trocar competência.
4. Rodapé inteligente e funções legadas preservadas:
   - Botão `Reservar R$ X em DemBox` em onda com déficit (`falta_cobrir > 0`)
     acionando o modal real;
   - Faixa clicável âmbar em onda no azul quando há déficits em outras ondas,
     e clique saltando direto para a primeira onda com déficit;
   - Presença destacada de `Retido p/ próximas ondas` quando > 0;
   - Botão `⇄ Mover` em itens movíveis + persistência e invalidação de cache;
   - Toggle `Ponte da Virada` + seletor `1d..5d` + invalidação de cache;
   - Modo privacidade (`R$ •••`) mascarando 100% dos valores monetários.
5. Preservação do layout Mobile (`width=390`) intacto sem regressão.
6. Validador recursivo Anti-Gray-Box (Flet 1.0.1) em Dark & Light Mode nos
   3 estados extremos (`saldo == 0`, `< 0`, `> 0`), vazio, carregando e rico.
"""
from __future__ import annotations

import asyncio
from datetime import date
import math
import re
from types import SimpleNamespace
from typing import Any

import flet as ft
import flet.canvas as cv
import pytest

from core import storage
from core import theme as T
from services import ondas_service
from services import supabase_client as db
from views import ondas_view
from views.widgets import ondas_chart_desktop as ocd
from views.widgets import ondas_desktop as od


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
        route: str = "/ondas",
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


def _assert_opaque_hex6(color_str: Any, label: str = "") -> str:
    assert isinstance(color_str, str), f"[{label}] Cor deve ser str, obtido {type(color_str)}"
    s = color_str.strip().upper()
    assert "," not in s, f"[{label}] Proibida transparência ',alpha' no degradê KPI: {color_str}"
    assert not _HEX8_RE.match(s), f"[{label}] Proibido hex de 8 dígitos: {color_str}"
    assert "TRANSPARENT" not in s, f"[{label}] Proibida cor transparente no degradê KPI: {color_str}"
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
    assert getattr(container, "bgcolor", None) is not None
    assert getattr(container, "border", None) is not None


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


def _make_plano_stitch_dezembro() -> dict[str, Any]:
    """
    Dataset espelho realista dos protótipos Stitch Desktop Dark & Light:
      - Onda 1 (01–07): saldo -129,65 (déficit 129,65), 2 itens + receita
      - Onda 2 (08–14): saldo -195,66 (déficit 195,66), 1 item pendente movível
      - Onda 3 (15–21): Onda Atual, saldo +496,34 (coberta/no azul), 1 receita + 1 fatura
      - Onda 4 (22–31): prevista, saldo +962,27 (no azul, pendente 18,07), item movível
    """
    ondas = [
        {
            "onda_id": "semana_1",
            "semana_id": "semana_1",
            "ordem": 1,
            "dia_inicio": 1,
            "dia_fim": 7,
            "label_data": "01–07",
            "titulo": "Semana 1 (01–07)",
            "status_entrada": "Recebida",
            "eh_onda_atual": False,
            "receitas": [
                {"id": "r1", "descricao": "Salário", "valor": 2691.08, "data": "2026-12-04", "pago": True, "conta_nome": "Santander"},
            ],
            "entrada_total": 2691.08,
            "saldo_inicio": 0.0,
            "saldo_anterior": 0.0,
            "total_coberto_dembox_ou_pago": 2820.73,
            "total_pendente": 0.0,
            "cobertura_dembox_ponte": 0.0,
            "saldo_fim": -129.65,
            "saldo_final": -129.65,
            "deficit_liquido": 129.65,
            "falta_cobrir": 129.65,
            "retido_para_proximas_ondas": 0.0,
            "detalhes_retencao": [],
            "sobra_projetada": -129.65,
            "status_onda": "deficit",
            "badge_texto": "Falta R$ 129,65",
            "candidatos_abastecimento_direto": [
                {"caixinha_id": "bx-aluguel", "titulo": "DemBox · Aluguel", "valor_faltando": 129.65, "tipo_item": "dembox"}
            ],
            "itens": [
                {
                    "item_chave": "box:bx-aluguel",
                    "titulo": "DemBox · Aluguel",
                    "tipo_item": "dembox",
                    "data": "2026-12-05",
                    "valor_total": 1150.00,
                    "valor_coberto": 1150.00,
                    "valor_faltando": 0.0,
                    "status_cobertura": "coberto",
                    "status_label": "Já guardado no DemBox",
                    "subtitulo": "Já guardado no DemBox",
                },
                {
                    "item_chave": "lanc:d-internet",
                    "titulo": "Internet Fibra",
                    "tipo_item": "despesa",
                    "data": "2026-12-06",
                    "valor_total": 129.65,
                    "valor_coberto": 0.0,
                    "valor_faltando": 129.65,
                    "status_cobertura": "pendente",
                    "status_label": "Pendente",
                    "subtitulo": "Vence em 06/12",
                },
            ],
        },
        {
            "onda_id": "semana_2",
            "semana_id": "semana_2",
            "ordem": 2,
            "dia_inicio": 8,
            "dia_fim": 14,
            "label_data": "08–14",
            "titulo": "Semana 2 (08–14)",
            "status_entrada": "Recebida",
            "eh_onda_atual": False,
            "receitas": [
                {"id": "r2", "descricao": "Renda Extra", "valor": 190.00, "data": "2026-12-10", "pago": True},
            ],
            "entrada_total": 190.00,
            "saldo_inicio": -129.65,
            "saldo_anterior": -129.65,
            "total_coberto_dembox_ou_pago": 256.01,
            "total_pendente": 0.0,
            "cobertura_dembox_ponte": 0.0,
            "saldo_fim": -195.66,
            "saldo_final": -195.66,
            "deficit_liquido": 195.66,
            "falta_cobrir": 195.66,
            "retido_para_proximas_ondas": 0.0,
            "detalhes_retencao": [],
            "sobra_projetada": -195.66,
            "status_onda": "deficit",
            "badge_texto": "Falta R$ 195,66",
            "candidatos_abastecimento_direto": [],
            "itens": [
                {
                    "item_chave": "lanc:d-energia",
                    "titulo": "Energia Elétrica",
                    "tipo_item": "despesa",
                    "data": "2026-12-12",
                    "valor_total": 256.01,
                    "valor_coberto": 256.01,
                    "valor_faltando": 0.0,
                    "status_cobertura": "pago",
                    "status_label": "Pago",
                    "subtitulo": "Pago",
                },
            ],
        },
        {
            "onda_id": "semana_3",
            "semana_id": "semana_3",
            "ordem": 3,
            "dia_inicio": 15,
            "dia_fim": 21,
            "label_data": "15–21",
            "titulo": "Semana 3 (15–21)",
            "status_entrada": "Prevista",
            "eh_onda_atual": True,
            "receitas": [
                {"id": "r3", "descricao": "Receita / Salário", "valor": 692.00, "data": "2026-12-20", "pago": False, "conta_nome": "Santander"},
            ],
            "entrada_total": 692.00,
            "saldo_inicio": -195.66,
            "saldo_anterior": -195.66,
            "total_coberto_dembox_ou_pago": 0.0,
            "total_pendente": 0.0,
            "cobertura_dembox_ponte": 0.0,
            "saldo_fim": 496.34,
            "saldo_final": 496.34,
            "deficit_liquido": 0.0,
            "falta_cobrir": 0.0,
            "retido_para_proximas_ondas": 0.0,
            "detalhes_retencao": [],
            "sobra_projetada": 496.34,
            "status_onda": "coberta",
            "badge_texto": "Coberta · No azul",
            "candidatos_abastecimento_direto": [],
            "itens": [
                {
                    "item_chave": "fat:fat-mp",
                    "titulo": "Fatura MercadoPago",
                    "tipo_item": "fatura",
                    "data": "2026-12-19",
                    "valor_total": 110.16,
                    "valor_coberto": 110.16,
                    "valor_faltando": 0.0,
                    "status_cobertura": "coberto",
                    "status_label": "Já guardado no DemBox",
                    "subtitulo": "Vence em 19/12",
                },
            ],
        },
        {
            "onda_id": "semana_4",
            "semana_id": "semana_4",
            "ordem": 4,
            "dia_inicio": 22,
            "dia_fim": 31,
            "label_data": "22–31",
            "titulo": "Semana 4 (22–31)",
            "status_entrada": "Prevista",
            "eh_onda_atual": False,
            "receitas": [
                {"id": "r4", "descricao": "Bônus Fim de Mês", "valor": 484.00, "data": "2026-12-30", "pago": False},
            ],
            "entrada_total": 484.00,
            "saldo_inicio": 496.34,
            "saldo_anterior": 496.34,
            "total_coberto_dembox_ou_pago": 0.0,
            "total_pendente": 18.07,
            "cobertura_dembox_ponte": 0.0,
            "saldo_fim": 962.27,
            "saldo_final": 962.27,
            "deficit_liquido": 0.0,
            "falta_cobrir": 0.0,
            "retido_para_proximas_ondas": 0.0,
            "detalhes_retencao": [],
            "sobra_projetada": 962.27,
            "status_onda": "coberta",
            "badge_texto": "Coberta · No azul",
            "candidatos_abastecimento_direto": [],
            "itens": [
                {
                    "item_chave": "fat:fat-santander",
                    "titulo": "Fatura Santander Visa",
                    "tipo_item": "fatura",
                    "data": "2026-12-28",
                    "valor_total": 18.07,
                    "valor_coberto": 0.0,
                    "valor_faltando": 18.07,
                    "status_cobertura": "pendente",
                    "status_label": "Pendente",
                    "subtitulo": "Vence em 28/12",
                },
            ],
        },
    ]
    return {
        "ano": 2026,
        "mes": 12,
        "tem_receitas": True,
        "ponte_virada_ativa": False,
        "ponte_virada_dias": 3,
        "ondas": ondas,
        "resumo": {
            "total_entradas": 4057.08,
            "total_compromissos": 3094.81,
            "total_coberto": 3076.74,
            "total_pendente": 18.07,
            "salario_puro_projetado": 962.27,
            "saldo_inicial": 0.0,
            "saldo_final_mes": 962.27,
            "sobra_onda_atual_bruta": 496.34,
            "retido_proximas_ondas_hoje": 0.0,
            "detalhes_retencao_hoje": [],
            "sobra_real_hoje": 496.34,
            "sugestao_liberdade_hoje": 124.08,
            "sugestao_prazeres_hoje": 372.26,
            "perc_liberdade": 25.0,
            "perc_prazeres": 75.0,
            "todas_futuras_cobertas": True,
            "cobertura_dembox_ponte_total": 0.0,
            "texto_trava_caixa_livre": "✅ Próximas semanas cobertas · sobra 100% livre",
            "texto_veredito_home": "Hoje: R$ 496,34 livre · Próx. (22–31): +R$ 962,27 livres",
        },
    }


def _make_plano_com_retencao() -> dict[str, Any]:
    """Plano real gerado por `calcular_plano_ondas` com `retido_para_proximas_ondas > 0`."""
    return ondas_service.calcular_plano_ondas(
        ano=2026,
        mes=12,
        receitas=[
            {"id": "r1", "descricao": "Salário", "valor": 2000.0, "data": "2026-12-05", "status": "Pago"},
            {"id": "r2", "descricao": "Vale", "valor": 600.0, "data": "2026-12-20", "status": "Pendente"},
        ],
        despesas=[
            {"id": "d1", "descricao": "Aluguel", "valor": 1000.0, "data": "2026-12-06", "status": "Pendente"},
            {"id": "d3", "descricao": "Condomínio", "valor": 750.0, "data": "2026-12-20", "status": "Pendente"},
        ],
        hoje=date(2026, 12, 6),
    )


def _assert_nodes_coincidem_exatamente_na_curva(geom: dict[str, Any]) -> None:
    """
    Prova matemática obrigatória: cada nó `(x_i, y_i)` coincide EXATAMENTE
    com a coordenada da curva spline em `x_i` (zero deslocamento vertical).
    """
    nodes = geom["nodes"]
    curve_pts = geom["curve_points"]
    beziers = geom["bezier_segments"]
    assert len(beziers) == len(nodes) + 1

    for i, node in enumerate(nodes):
        nx, ny = float(node["x"]), float(node["y"])
        assert math.isfinite(nx) and math.isfinite(ny)

        # 1) Ponto extremo final do bezier i (que chega em P_i) == (nx, ny)
        seg_in_p3 = beziers[i]["p3"]
        assert seg_in_p3[0] == pytest.approx(nx, abs=1e-6)
        assert seg_in_p3[1] == pytest.approx(ny, abs=1e-6)

        # 2) Ponto extremo inicial do bezier i+1 (que sai de P_i) == (nx, ny)
        seg_out_p0 = beziers[i + 1]["p0"]
        assert seg_out_p0[0] == pytest.approx(nx, abs=1e-6)
        assert seg_out_p0[1] == pytest.approx(ny, abs=1e-6)

        # 3) `curve_points` passa exatamente por (nx, ny)
        min_dist = min(math.hypot(px - nx, py - ny) for px, py in curve_pts)
        assert min_dist <= 1e-6, f"Nó {i} ({nx}, {ny}) deslocado da curva (dist={min_dist})"


# =============================================================================
# 1. FUNÇÃO PURA `compute_wave_chart_geometry` — TODOS OS CASOS EXTREMOS
# =============================================================================
class TestComputeWaveChartGeometry:
    def test_todas_ondas_zero_centraliza_y_zero_e_nos_sobre_a_linha(self):
        geom = ocd.compute_wave_chart_geometry([0.0, 0.0, 0.0, 0.0], width=1000.0, height=220.0)
        assert geom["y_zero"] == pytest.approx(110.0)
        assert len(geom["nodes"]) == 4
        for idx, nd in enumerate(geom["nodes"]):
            assert nd["x"] == pytest.approx((idx + 0.5) / 4 * 1000.0)
            assert nd["y"] == pytest.approx(geom["y_zero"])
            assert nd["is_positive"] is True
        assert geom["zero_crossings"] == []
        assert geom["pos_area_polygons"] == []
        assert geom["neg_area_polygons"] == []
        _assert_nodes_coincidem_exatamente_na_curva(geom)

    def test_todas_ondas_positivas_y_zero_inferior_e_curva_inteira_acima(self):
        vals = [150.0, 620.0, 310.0, 980.0]
        geom = ocd.compute_wave_chart_geometry(vals, width=1000.0, height=220.0, top_margin=42.0, bottom_margin=42.0)
        y_zero = geom["y_zero"]
        assert y_zero == pytest.approx(220.0 - 42.0)
        assert 0.0 < y_zero < 220.0
        for nd in geom["nodes"]:
            assert nd["y"] <= y_zero + 1e-6
            assert nd["is_positive"] is True
        assert geom["zero_crossings"] == []
        assert geom["neg_segments"] == []
        assert len(geom["pos_segments"]) >= 1
        assert len(geom["pos_area_polygons"]) >= 1
        for seg in geom["pos_segments"]:
            assert all(py <= y_zero + 1e-5 for _, py in seg)
        _assert_nodes_coincidem_exatamente_na_curva(geom)

    def test_todas_ondas_negativas_y_zero_superior_e_curva_inteira_abaixo(self):
        vals = [-120.0, -540.0, -220.0, -80.0]
        geom = ocd.compute_wave_chart_geometry(vals, width=1000.0, height=220.0, top_margin=42.0, bottom_margin=42.0)
        y_zero = geom["y_zero"]
        assert y_zero == pytest.approx(42.0)
        assert 0.0 < y_zero < 220.0
        for nd in geom["nodes"]:
            assert nd["y"] >= y_zero - 1e-6
            assert nd["is_positive"] is False
        assert geom["zero_crossings"] == []
        assert geom["pos_segments"] == []
        assert len(geom["neg_segments"]) >= 1
        assert len(geom["neg_area_polygons"]) >= 1
        for seg in geom["neg_segments"]:
            assert all(py >= y_zero - 1e-5 for _, py in seg)
        _assert_nodes_coincidem_exatamente_na_curva(geom)

    def test_multiplos_cruzamentos_do_zero_neg_pos_neg_e_troca_exata_de_cor(self):
        # neg -> pos -> neg
        geom3 = ocd.compute_wave_chart_geometry([-180.0, 320.0, -240.0], width=900.0, height=220.0)
        y0 = geom3["y_zero"]
        assert len(geom3["zero_crossings"]) == 2
        for cx, cy in geom3["zero_crossings"]:
            assert 0.0 < cx < 900.0
            assert cy == pytest.approx(y0, abs=1e-6)
        assert len(geom3["neg_segments"]) == 2
        assert len(geom3["pos_segments"]) == 1
        for seg in geom3["pos_segments"]:
            assert all(py <= y0 + 1e-5 for _, py in seg)
        for seg in geom3["neg_segments"]:
            assert all(py >= y0 - 1e-5 for _, py in seg)
        _assert_nodes_coincidem_exatamente_na_curva(geom3)

        # neg -> pos -> neg -> pos (3 cruzamentos!)
        geom4 = ocd.compute_wave_chart_geometry([-200.0, 350.0, -150.0, 420.0], width=1000.0, height=220.0)
        assert len(geom4["zero_crossings"]) == 3
        assert len(geom4["neg_segments"]) == 2
        assert len(geom4["pos_segments"]) == 2
        _assert_nodes_coincidem_exatamente_na_curva(geom4)

    @pytest.mark.parametrize(
        "vals",
        [
            [450.0],                                   # 1 onda
            [-129.65, -195.66, 496.34, 962.27],       # 4 ondas (cenário Stitch)
            [-120.0, 80.0, -40.0, 210.0, 500.0],      # 5 ondas
        ],
    )
    def test_quantidade_variavel_de_ondas_1_4_5_e_alinhamento_exato(self, vals):
        w, h = 1000.0, 220.0
        geom = ocd.compute_wave_chart_geometry(vals, width=w, height=h)
        n = len(vals)
        assert len(geom["nodes"]) == n
        for i, nd in enumerate(geom["nodes"]):
            assert nd["x"] == pytest.approx(((i + 0.5) / n) * w)
            assert 6.0 <= nd["pill_y"] <= h - 6.0
        if n == 1:
            assert geom["nodes"][0]["x"] == pytest.approx(w * 0.5)
        _assert_nodes_coincidem_exatamente_na_curva(geom)

    @pytest.mark.parametrize(
        "vals,w,h,tm,bm",
        [
            ([], 1000.0, 220.0, 42.0, 42.0),
            (None, 0.0, 0.0, -10.0, -10.0),
            ([100.0, -50.0], 0.0, 220.0, 42.0, 42.0),
            ([100.0, -50.0], -500.0, -220.0, 42.0, 42.0),
            ([100.0, -50.0], float("nan"), float("inf"), 500.0, 500.0),
            ([float("nan"), float("inf"), -float("inf"), 250.0], 800.0, 180.0, 42.0, 42.0),
        ],
    )
    def test_dimensoes_invalidas_zero_e_nan_sem_zero_division_error(self, vals, w, h, tm, bm):
        geom = ocd.compute_wave_chart_geometry(vals, width=w, height=h, top_margin=tm, bottom_margin=bm)
        assert geom["width"] > 0.0 and math.isfinite(geom["width"])
        assert geom["height"] > 0.0 and math.isfinite(geom["height"])
        assert math.isfinite(geom["y_zero"])
        for nd in geom["nodes"]:
            assert math.isfinite(nd["x"]) and math.isfinite(nd["y"]) and math.isfinite(nd["pill_y"])
        if geom["nodes"]:
            _assert_nodes_coincidem_exatamente_na_curva(geom)


# =============================================================================
# 2. RENDERIZAÇÃO DESKTOP 1440px (DARK & LIGHT MODE) + GRADIENTE OPACO + CONTRASTE
# =============================================================================
class TestRenderizacaoDesktopDarkLight:
    @pytest.mark.parametrize("is_dark", [True, False])
    def test_desktop_1440_layout_completo_gradientes_opacos_canvas_e_contraste_light(
        self, monkeypatch, is_dark
    ):
        plano = _make_plano_stitch_dezembro()
        monkeypatch.setattr(ondas_service, "carregar_plano_ondas_mes", lambda _db, _a, _m, _p=None: plano)
        monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "c1", "nome": "Santander"}])

        page = _DummyPage(width=1440.0, height=900.0, is_dark=is_dark)
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        ctrl = getattr(view, "_ondas_desktop_controller", None)
        assert ctrl is not None
        assert ctrl.selected_wave_index == 2  # Abre automaticamente na Onda Atual (Onda 3)

        root = ctrl.root
        textos = " | ".join(_extrair_textos(root))

        # 1) Barra superior 1-linha (sem card redundante repetindo título "Plano de Ondas")
        assert "Visualize o sobe e desce do seu caixa semana a semana e mova contas entre ondas" in textos
        assert "Ponte da Virada" in textos
        assert _encontrar_por_data(root, "ondas_desktop_ponte_switch") is not None
        assert "Salário Puro Projetado do Mês" not in textos  # Título legado Mobile não vaza pro Desktop

        # 2) 2 Cards executivos com build_kpi_subtle_gradient 100% opaco (#RRGGBB)
        kpi_proj = _encontrar_por_data(root, "ondas_desktop_kpi_projecao")
        kpi_ver = _encontrar_por_data(root, "ondas_desktop_kpi_veredito")
        assert kpi_proj is not None and kpi_ver is not None
        assert kpi_proj.expand == 1 and kpi_ver.expand == 1

        accent_green = "#10B981" if is_dark else "#059669"
        _assert_kpi_gradient(kpi_proj, expected_accent_hex=accent_green, is_dark=is_dark, label="kpi_projecao")
        _assert_kpi_gradient(kpi_ver, expected_accent_hex=accent_green, is_dark=is_dark, label="kpi_veredito")

        txt_proj = " | ".join(_extrair_textos(kpi_proj))
        for esperado in ("Projeção do Mês", "4 ondas", "R$ 962,27", "Entradas", "Compromissos", "Coberto", "Pendente"):
            assert esperado in txt_proj

        txt_ver = " | ".join(_extrair_textos(kpi_ver))
        for esperado in (
            "Veredito de Hoje",
            "✓ Próximas ondas cobertas",
            "Livre hoje: R$ 496,34",
            "Sugestão para a sobra de hoje:",
            "Liberdade (25%):",
            "R$ 124,08",
            "Prazeres sem culpa (75%):",
            "R$ 372,26",
        ):
            assert esperado in txt_ver

        # 3) Card Curva das 4 Ondas + cv.Canvas + barra seletora de 4 cards
        assert "Curva das 4 Ondas" in textos
        assert "Clique em uma onda para detalhar ou mover contas" in textos
        assert "Acima de R$ 0 (No azul)" in textos
        assert "Abaixo de R$ 0 (Atenção)" in textos
        assert "▾ Onda Atual" in textos
        for tab_lbl in ("Onda 1 · 01–07", "Onda 2 · 08–14", "Onda 3 · 15–21", "Onda 4 · 22–31"):
            assert tab_lbl in textos

        canvases = [c for c in _iter_controls(root) if isinstance(c, cv.Canvas)]
        assert len(canvases) == 1
        shapes = canvases[0].shapes
        assert any(isinstance(s, cv.Line) for s in shapes)
        assert any(isinstance(s, cv.Path) for s in shapes)
        # 4 nós * 3 círculos (halo + anel + núcleo) = 12 cv.Circle
        circles = [s for s in shapes if isinstance(s, cv.Circle)]
        assert len(circles) == 12

        # 4) Painel inferior contextual (46% / 54%): exibe apenas Onda 3
        rx_card = _encontrar_por_data(root, "ondas_desktop_raio_x_card")
        itens_card = _encontrar_por_data(root, "ondas_desktop_itens_card")
        assert rx_card is not None and itens_card is not None
        assert rx_card.expand == 46 and itens_card.expand == 54

        txt_rx = " | ".join(_extrair_textos(rx_card))
        assert "Onda 3 · 15 a 21 Dez" in txt_rx
        assert "Saldo trazido da Onda 2" in txt_rx
        assert "Saldo final da Onda 3" in txt_rx
        assert "+R$ 496,34" in txt_rx

        txt_itens = " | ".join(_extrair_textos(itens_card))
        assert "Contas & Lançamentos da Onda" in txt_itens
        assert "Receita / Salário" in txt_itens
        assert "Fatura MercadoPago" in txt_itens
        # Não empilha itens de outras ondas simultaneamente
        assert "Fatura Santander Visa" not in txt_itens
        assert "Energia Elétrica" not in txt_itens

        # 5) Contraste Light Mode nos botões verdes sólidos
        if not is_dark:
            assert rx_card.bgcolor == "#FFFFFF"
            # Seleciona Onda 1 (com déficit) para checar botão sólido verde "Reservar R$ X em DemBox"
            ctrl.select_wave(0, atualizar_ui=False)
            btn_res = _encontrar_por_data(ctrl.root, "ondas_desktop_btn_reservar_dembox")
            assert btn_res is not None
            assert str(btn_res.bgcolor).upper() == "#047857"
            for sub in _iter_controls(btn_res):
                if isinstance(sub, ft.Text):
                    assert str(sub.color).upper() == "#FFFFFF"
                elif isinstance(sub, ft.Icon):
                    assert str(sub.color).upper() == "#FFFFFF"

            # Estado vazio: botão verde sólido "Lançar receita" também tem texto #FFFFFF
            vazio = od.construir_estado_vazio_ondas_desktop(is_dark=False)
            btn_lanc = _encontrar_por_data(vazio, "ondas_desktop_btn_lancar_receita")
            assert btn_lanc is not None
            assert str(btn_lanc.bgcolor).upper() == "#047857"
            txt_lanc = next(c for c in _iter_controls(btn_lanc) if isinstance(c, ft.Text))
            assert str(txt_lanc.color).upper() == "#FFFFFF"

        _auditar_anti_gray_box(view, f"ondas_desktop_1440[dark={is_dark}]")


# =============================================================================
# 3. INTERATIVIDADE, SELEÇÃO INICIAL, RODAPÉ INTELIGENTE & SESSÃO
# =============================================================================
class TestInteratividadeRodapeSessao:
    def test_selecao_inicial_onda_atual_e_fallback_onda_1_sem_atual(self):
        plano_com_atual = _make_plano_stitch_dezembro()
        assert od.obter_indice_onda_inicial(plano_com_atual["ondas"]) == 2

        plano_sem_atual = _make_plano_stitch_dezembro()
        for o in plano_sem_atual["ondas"]:
            o["eh_onda_atual"] = False
        assert od.obter_indice_onda_inicial(plano_sem_atual["ondas"]) == 0

        page = _DummyPage(width=1440.0, is_dark=True)
        ctrl = od.construir_plano_ondas_desktop(page, is_dark=True)
        ctrl.set_data(plano_sem_atual, atualizar_ui=False)
        assert ctrl.selected_wave_index == 0
        assert "Onda 1 · 01 a 07 Dez" in " | ".join(_extrair_textos(ctrl.root))

    def test_troca_selecao_ondas_1_3_4_atualiza_raio_x_e_itens_e_isola_sessao(self):
        plano = _make_plano_stitch_dezembro()
        page_a = _DummyPage(width=1440.0, is_dark=True)
        page_b = _DummyPage(width=1440.0, is_dark=False)

        ctrl_a = od.construir_plano_ondas_desktop(page_a, is_dark=True)
        ctrl_b = od.construir_plano_ondas_desktop(page_b, is_dark=False)
        ctrl_a.set_data(plano, atualizar_ui=False)
        ctrl_b.set_data(plano, atualizar_ui=False)

        # Ambos começam na Onda 3 (Onda Atual)
        assert ctrl_a.selected_wave_index == 2
        assert ctrl_b.selected_wave_index == 2

        # Clica fisicamente no card-aba da Onda 1 no gráfico de ctrl_a
        aba_1 = next(
            c for c in _iter_controls(ctrl_a.root)
            if isinstance(c, ft.Container) and callable(c.on_click) and "Onda 1 · 01–07" in " | ".join(_extrair_textos(c))
        )
        aba_1.on_click(None)

        assert ctrl_a.selected_wave_index == 0
        assert ctrl_b.selected_wave_index == 2  # Isolamento total entre sessões!
        txt_rx_1 = " | ".join(_extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_desktop_raio_x_card")))
        txt_it_1 = " | ".join(_extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_desktop_itens_card")))
        assert "Onda 1 · 01 a 07 Dez" in txt_rx_1
        assert "Saldo anterior" in txt_rx_1
        assert "Saldo final da Onda 1" in txt_rx_1
        assert "-R$ 129,65" in txt_rx_1
        assert "DemBox · Aluguel" in txt_it_1
        assert "Internet Fibra" in txt_it_1

        # Troca para Onda 3
        aba_3 = next(
            c for c in _iter_controls(ctrl_a.root)
            if isinstance(c, ft.Container) and callable(c.on_click) and "Onda 3 · 15–21" in " | ".join(_extrair_textos(c))
        )
        aba_3.on_click(None)
        assert ctrl_a.selected_wave_index == 2
        assert "Onda 3 · 15 a 21 Dez" in " | ".join(_extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_desktop_raio_x_card")))
        assert "Fatura MercadoPago" in " | ".join(_extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_desktop_itens_card")))

        # Troca para Onda 4
        aba_4 = next(
            c for c in _iter_controls(ctrl_a.root)
            if isinstance(c, ft.Container) and callable(c.on_click) and "Onda 4 · 22–31" in " | ".join(_extrair_textos(c))
        )
        aba_4.on_click(None)
        assert ctrl_a.selected_wave_index == 3
        txt_rx_4 = " | ".join(_extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_desktop_raio_x_card")))
        txt_it_4 = " | ".join(_extrair_textos(_encontrar_por_data(ctrl_a.root, "ondas_desktop_itens_card")))
        assert "Onda 4 · 22 a 31 Dez" in txt_rx_4
        assert "Saldo trazido da Onda 3" in txt_rx_4
        assert "Saldo final da Onda 4" in txt_rx_4
        assert "Fatura Santander Visa" in txt_it_4

        # Trocar competência com menos ondas revalida índice sem IndexError
        plano_jan = {
            **plano,
            "ano": 2027,
            "mes": 1,
            "ondas": [plano["ondas"][0]],
        }
        ctrl_a.set_data(plano_jan, atualizar_ui=False)
        assert ctrl_a.selected_wave_index == 0

    def test_faixa_ambar_clicavel_salta_para_onda_com_deficit_e_exibe_reservar_dembox(self, monkeypatch):
        plano = _make_plano_stitch_dezembro()
        monkeypatch.setattr(ondas_service, "carregar_plano_ondas_mes", lambda _db, _a, _m, _p=None: plano)
        monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "c1", "nome": "Santander"}])

        page = _DummyPage(width=1440.0, is_dark=True)
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        ctrl = view._ondas_desktop_controller
        # Na Onda 3 (no azul), deve existir a faixa âmbar clicável apontando Ondas 1 e 2 com déficit
        assert ctrl.selected_wave_index == 2
        assert _encontrar_por_data(ctrl.root, "ondas_desktop_btn_reservar_dembox") is None
        banner = _encontrar_por_data(ctrl.root, "ondas_desktop_banner_outras_ondas_deficit")
        assert banner is not None
        txt_banner = " | ".join(_extrair_textos(banner))
        assert "Ondas 1 e 2 com déficit" in txt_banner
        assert callable(banner.on_click)

        # Clicar na faixa âmbar salta direto para a primeira onda com déficit (Onda 1, índice 0)
        banner.on_click(None)
        assert ctrl.selected_wave_index == 0

        # Agora na Onda 1 (déficit R$ 129,65), exibe o botão verde "Reservar R$ 129,65 em DemBox"
        btn_res = _encontrar_por_data(ctrl.root, "ondas_desktop_btn_reservar_dembox")
        assert btn_res is not None
        assert "Reservar R$ 129,65 em DemBox" in " | ".join(_extrair_textos(btn_res))
        assert callable(btn_res.on_click)

        # Clicar no botão abre o modal real de reserva em DemBox (adicionado em page.overlay)
        btn_res.on_click(None)
        assert any(isinstance(d, ft.AlertDialog) for d in page.overlay)


# =============================================================================
# 4. RETIDO P/ PRÓXIMAS ONDAS, ⇄ MOVER, PONTE DA VIRADA E PRIVACIDADE (R$ •••)
# =============================================================================
class TestFuncoesLegadasEPrivacidade:
    def test_retido_para_proximas_ondas_exibido_no_veredito_e_no_raio_x(self):
        plano = _make_plano_com_retencao()
        assert plano["ondas"][0]["retido_para_proximas_ondas"] == pytest.approx(150.0)

        layout = od.construir_layout_ondas_desktop(plano, selected_index=0, is_dark=True)
        ver_ret = _encontrar_por_data(layout, "ondas_desktop_veredito_retencao")
        rx_ret = _encontrar_por_data(layout, "ondas_desktop_rx_retido")
        assert ver_ret is not None
        assert rx_ret is not None
        assert "Retido p/ próximas ondas" in " | ".join(_extrair_textos(ver_ret))
        assert "R$ 150,00" in " | ".join(_extrair_textos(ver_ret))
        assert "Retido p/ próximas ondas" in " | ".join(_extrair_textos(rx_ret))
        assert "R$ 150,00" in " | ".join(_extrair_textos(rx_ret))
        _auditar_anti_gray_box(layout, "desktop_retencao_dark")

    def test_botao_mover_em_itens_moviveis_e_persistencia_com_invalidacao_cache(self, monkeypatch):
        plano = _make_plano_stitch_dezembro()
        chamadas_mover: list[tuple] = []
        caches_invalidados: list[str] = []

        monkeypatch.setattr(ondas_service, "carregar_plano_ondas_mes", lambda _db, _a, _m, _p=None: plano)
        monkeypatch.setattr(
            ondas_service,
            "salvar_alocacao_manual_onda",
            lambda _db, a, m, chave, dest, _p=None: chamadas_mover.append((a, m, chave, dest)) or True,
        )
        monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "c1", "nome": "Santander"}])
        monkeypatch.setattr(
            ondas_view,
            "_invalidar_caches_pos_reserva",
            lambda: caches_invalidados.append("invalidado"),
        )

        page = _DummyPage(width=1440.0, is_dark=True)
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        # Seleciona Onda 4 onde "Fatura Santander Visa" está Pendente (movível)
        ctrl = view._ondas_desktop_controller
        ctrl.select_wave(3, atualizar_ui=False)

        btn_mover = _encontrar_por_data(ctrl.root, "ondas_desktop_btn_mover_0")
        assert isinstance(btn_mover, ft.PopupMenuButton)
        assert "⇄ Mover" in " | ".join(_extrair_textos(btn_mover.content))
        assert len(btn_mover.items) >= 4  # 3 outras ondas + Restaurar onda padrão

        # Aciona "Mover para Onda 1 · 01–07"
        item_mover_o1 = next(
            it for it in btn_mover.items
            if "Onda 1" in " | ".join(_extrair_textos(it.content))
        )
        item_mover_o1.on_click(None)
        page.flush_tasks()

        assert len(chamadas_mover) == 1
        assert chamadas_mover[0][2] == "fat:fat-santander"
        assert chamadas_mover[0][3] == "semana_1"
        assert len(caches_invalidados) >= 1

    def test_toggle_ponte_da_virada_e_chips_dias_persistem_e_invalidam_cache(self, monkeypatch):
        plano = _make_plano_stitch_dezembro()
        chamadas_ponte: list[tuple] = []
        caches_invalidados: list[str] = []

        monkeypatch.setattr(ondas_service, "carregar_plano_ondas_mes", lambda _db, _a, _m, _p=None: plano)
        monkeypatch.setattr(
            ondas_service,
            "salvar_config_ponte_virada",
            lambda _db, a, m, ativa, dias, _p=None: chamadas_ponte.append((a, m, ativa, dias)) or True,
        )
        monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "c1", "nome": "Santander"}])
        monkeypatch.setattr(
            ondas_view,
            "_invalidar_caches_pos_reserva",
            lambda: caches_invalidados.append("invalidado"),
        )

        page = _DummyPage(width=1440.0, is_dark=False)
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        ctrl = view._ondas_desktop_controller
        sw = _encontrar_por_data(ctrl.root, "ondas_desktop_ponte_switch")
        assert isinstance(sw, ft.Switch)
        assert sw.value is False
        assert _encontrar_por_data(ctrl.root, "ondas_desktop_ponte_dias_row") is None

        # Simula ativação do switch
        sw.value = True
        sw.on_change(SimpleNamespace(control=sw))
        assert _encontrar_por_data(ctrl.root, "ondas_desktop_ponte_dias_row") is not None

        # Chip ativo no Light Mode usa verde sólido #047857 com texto #FFFFFF
        chip_3d = _encontrar_por_data(ctrl.root, "ondas_desktop_ponte_dias_3")
        assert chip_3d is not None
        assert str(chip_3d.bgcolor).upper() == "#047857"
        assert str(chip_3d.content.color).upper() == "#FFFFFF"

        # Seleciona janela 5d
        chip_5d = _encontrar_por_data(ctrl.root, "ondas_desktop_ponte_dias_5")
        assert chip_5d is not None and callable(chip_5d.on_click)
        chip_5d.on_click(None)
        page.flush_tasks()

        assert any(c[2] is True and c[3] == 3 for c in chamadas_ponte)
        assert any(c[2] is True and c[3] == 5 for c in chamadas_ponte)
        assert len(caches_invalidados) >= 1

    @pytest.mark.parametrize("is_dark", [True, False])
    def test_modo_privacidade_mascara_todos_valores_como_rs_bolinhas(self, monkeypatch, is_dark):
        plano = _make_plano_stitch_dezembro()
        monkeypatch.setattr(ondas_service, "carregar_plano_ondas_mes", lambda _db, _a, _m, _p=None: plano)
        monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "c1", "nome": "Santander"}])

        page = _DummyPage(width=1440.0, is_dark=is_dark)
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        # Ativa privacidade pelo handler conectado à Top Bar
        view._ondas_desktop_actions["privacy"](True)
        ctrl = view._ondas_desktop_controller

        for idx_onda in (0, 2, 3):
            ctrl.select_wave(idx_onda, atualizar_ui=False)
            txts = " | ".join(_extrair_textos(ctrl.root))
            assert "R$ •••" in txts
            # Nenhum valor monetário real pode vazar (exceto o rótulo estrutural do eixo "R$ 0")
            for vazamento in (
                "962,27",
                "4.057,08",
                "3.094,81",
                "3.076,74",
                "18,07",
                "496,34",
                "124,08",
                "372,26",
                "129,65",
                "195,66",
                "692,00",
                "110,16",
            ):
                assert vazamento not in txts, f"Valor {vazamento} vazou no modo privacidade (onda={idx_onda})!"

        # Também testa privacidade com retenção ativa
        plano_ret = _make_plano_com_retencao()
        layout_ret_priv = od.construir_layout_ondas_desktop(
            plano_ret, selected_index=0, is_dark=is_dark, ocultar_valores=True
        )
        txts_ret = " | ".join(_extrair_textos(layout_ret_priv))
        assert "R$ •••" in txts_ret
        assert "150,00" not in txts_ret
        assert "850,00" not in txts_ret


# =============================================================================
# 5. PRESERVAÇÃO DO LAYOUT MOBILE (width=390) INTACTO
# =============================================================================
class TestPreservacaoMobileIntacto:
    @pytest.mark.parametrize("is_dark", [True, False])
    def test_mobile_390_preserva_layout_original_sem_acionar_desktop(self, monkeypatch, is_dark):
        plano = _make_plano_stitch_dezembro()
        monkeypatch.setattr(ondas_service, "carregar_plano_ondas_mes", lambda _db, _a, _m, _p=None: plano)
        monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "c1", "nome": "Santander"}])

        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark)
        view = ondas_view.criar_view_ondas(page)
        page.flush_tasks()

        assert getattr(view, "_ondas_desktop_controller", None) is None
        assert getattr(view, "_ondas_mobile_controller", None) is not None
        txts = " | ".join(_extrair_textos(view))
        assert "Veredito de Hoje" in txts
        assert "Projeção do Mês" in txts
        assert "Curva das 4 Ondas" in txts
        assert "O1 · 01–07" in txts
        assert "O4 · 22–31" in txts
        assert "Saldo trazido" in txts
        assert "Saldo final" in txts
        _auditar_anti_gray_box(view, f"ondas_mobile_390[dark={is_dark}]")


# =============================================================================
# 6. BLINDAGEM ANTI-GRAY-BOX NOS 3 ESTADOS EXTREMOS (SALDO == 0, < 0, > 0)
# =============================================================================
class TestBlindagemAntiGrayBoxEstadosExtremos:
    def _build_plano_extremo(self, tipo: str) -> dict[str, Any]:
        if tipo == "saldo_zero":
            return ondas_service.calcular_plano_ondas(
                ano=2026,
                mes=12,
                receitas=[{"id": "r1", "descricao": "Salário", "valor": 1000.0, "data": "2026-12-05", "status": "Pago"}],
                despesas=[{"id": "d1", "descricao": "Aluguel", "valor": 1000.0, "data": "2026-12-06", "status": "Pago"}],
                hoje=date(2026, 12, 6),
            )
        if tipo == "saldo_negativo":
            return ondas_service.calcular_plano_ondas(
                ano=2026,
                mes=12,
                receitas=[{"id": "r1", "descricao": "Salário", "valor": 1000.0, "data": "2026-12-05", "status": "Pago"}],
                despesas=[
                    {"id": "d1", "descricao": "Aluguel", "valor": 1500.0, "data": "2026-12-06", "status": "Pendente"},
                    {"id": "d2", "descricao": "Fatura", "valor": 800.0, "data": "2026-12-20", "status": "Pendente"},
                ],
                hoje=date(2026, 12, 6),
            )
        if tipo == "saldo_positivo":
            return ondas_service.calcular_plano_ondas(
                ano=2026,
                mes=12,
                receitas=[
                    {"id": "r1", "descricao": "Salário", "valor": 3500.0, "data": "2026-12-05", "status": "Pago"},
                    {"id": "r2", "descricao": "Vale", "valor": 1200.0, "data": "2026-12-20", "status": "Pendente"},
                ],
                despesas=[{"id": "d1", "descricao": "Aluguel", "valor": 1200.0, "data": "2026-12-10", "status": "Pendente"}],
                hoje=date(2026, 12, 6),
            )
        return ondas_service.calcular_plano_ondas(
            ano=2026, mes=12, receitas=[], despesas=[], hoje=date(2026, 12, 6)
        )

    @pytest.mark.parametrize("is_dark", [True, False])
    @pytest.mark.parametrize("estado_nome", ["saldo_zero", "saldo_negativo", "saldo_positivo", "vazio"])
    def test_anti_gray_box_desktop_dark_e_light_todos_estados_extremos(
        self, monkeypatch, is_dark, estado_nome
    ):
        plano = self._build_plano_extremo(estado_nome)
        if estado_nome == "saldo_zero":
            assert plano["resumo"]["salario_puro_projetado"] == pytest.approx(0.0)
        elif estado_nome == "saldo_negativo":
            assert plano["resumo"]["salario_puro_projetado"] < 0.0
        elif estado_nome == "saldo_positivo":
            assert plano["resumo"]["salario_puro_projetado"] > 0.0

        monkeypatch.setattr(ondas_service, "carregar_plano_ondas_mes", lambda _db, _a, _m, _p=None: plano)
        monkeypatch.setattr(db, "listar_contas", lambda: [{"id": "c1", "nome": "Santander"}])

        page = _DummyPage(width=1440.0, height=900.0, is_dark=is_dark)
        view = ondas_view.criar_view_ondas(page)

        # Valida também o estado intermediário de loading antes do flush
        _auditar_anti_gray_box(view, f"loading[{estado_nome}|dark={is_dark}]")

        page.flush_tasks()
        _auditar_anti_gray_box(view, f"ready[{estado_nome}|dark={is_dark}]")

        # Percorre todas as ondas disponíveis no controller garantindo árvore limpa em cada seleção
        ctrl = view._ondas_desktop_controller
        for idx in range(len(plano.get("ondas") or [])):
            ctrl.select_wave(idx, atualizar_ui=False)
            _auditar_anti_gray_box(ctrl.root, f"onda_{idx}[{estado_nome}|dark={is_dark}]")
