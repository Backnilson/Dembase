"""
=============================================================================
DemBase v3 — tests/test_investimentos_mobile.py  (Flet 1.0.1)
Suíte completa de QA & Verificação — Investimentos Mobile (Dark & Light Mode).
=============================================================================
Cobre integralmente todos os requisitos obrigatórios:
1. Renderização completa Mobile (`width=390`) em Dark Mode & Light Mode:
   - Dataset populado realista (saldo > 0, Porquinho + Renda Fixa 102% CDI,
     6 meses nos 2 gráficos, 6 conquistas, histórico aporte/rendimento/resgate,
     cobertura real de sobrevivência);
   - Saldo == 0 (barras e metas zeradas, zero `ZeroDivisionError`);
   - Estado vazio (`0` ativos, `0` lançamentos, patrimônio `0`, zero `ZeroDivisionError`);
   - Caso extremo com saldo/rendimento negativo e `NaN`/`Inf`;
   - Top Bar Mobile limpa (logo oficial `icons/icon-192.png`, título `Investimentos`,
     sem hambúrguer, botões 32x32 Olhinho/Tema/Sininho, seletor perfil, seletor
     de mês, `+ Aporte`) e zero dados hardcoded.
2. Gradientes 100% opacos (`#RRGGBB` 7 chars, sem alpha/`with_opacity`, via
   `T.build_kpi_subtle_gradient` / `T.blend_hex`) nos cards Hero (`Patrimônio
   Acumulado` e `Renda Passiva Estimada`), cards de ativos e conquistas
   desbloqueadas — em Dark e Light Mode.
3. Paleta Light Mode vs Dark Mode (botões/abas verdes sólidos com `#FFFFFF` no
   Light e `#052E1E` no Dark; `Resgatar` âmbar `#FEF3C7`/`#B45309` no Light;
   mini-pílulas e badges `#ECFDF5`/`#047857` no Light; sub-cards `#F8FAFC` no
   Light e `#0B0F17` no Dark).
4. `Cobertura Real de Sobrevivência` (`Apenas Meu Custo`, `Custo da Casa (Total)`
   e botão `?`) EXCLUSIVAMENTE no card `Porquinho (Reserva de Emergência)` e
   AUSENTE em `Renda Fixa (102% CDI)`, além da validação de presença da
   `Cobertura Real de Sobrevivência` no `Investimentos` Desktop (`width=1280`).
5. Alternância funcional entre as abas `Bola de Neve` e `Aportes vs. Juros` no
   card único de gráficos (subtítulo, painel visível, barras zeradas sem
   `ZeroDivisionError`, altura explícita finita `175..190`).
6. Todas as ações legadas presentes e conectadas (callbacks + modais reais):
   - `↻` (atualizar), `CDI <taxa>%`, `+ Aporte` global;
   - Por ativo: lápis editar meta, `+ Aportar`, `Rendimento`, `Resgatar`;
   - `?` explicativo na Cobertura Real de Sobrevivência;
   - `tooltip` e `on_click` em todas as 6 Conquistas (`width` explícito no carrossel);
   - Mini-pílula de ativo (`no_wrap=True`, sem `alignment` esticando sem `width`)
     + ícone lixeira (excluir movimentação) no `Histórico Recente`.
7. Modo Privacidade (`R$ •••` ocultando valores sensíveis nos Hero, ativos,
   gráficos, conquistas e histórico), `ScrollMode.HIDDEN` no scroll principal e
   no carrossel de Conquistas, `padding.bottom >= 104` no scroll principal.
8. Preservação intacta da Bottom Nav Mobile (`[Início, Cartões, +, Análises, Mais]`
   com `Mais` ativo em `/investimentos`) e da Sidebar Desktop (ordem oficial dos
   7 itens).
9. Validador recursivo estrito Anti-Gray-Box Flet 1.0.1 em Mobile Dark Mode e
   Light Mode em todos os estados (populado, zero, vazio, negativo, ambas as
   abas, loading, privacidade e modal explicativo).
=============================================================================
"""
from __future__ import annotations

import asyncio
import math
import re
from typing import Any

import flet as ft
import pytest

from core import storage
from core import theme as T
from services import supabase_client as db
from views import investimentos_view as iv
from views import shell_view as sv


_HEX6_RE = re.compile(r"^#[0-9A-F]{6}$")
_HEX8_RE = re.compile(r"^#[0-9a-fA-F]{8}$")

_SCROLL_MODES_ATIVOS = (
    ft.ScrollMode.AUTO,
    ft.ScrollMode.ADAPTIVE,
    ft.ScrollMode.ALWAYS,
    ft.ScrollMode.HIDDEN,
    "auto",
    "adaptive",
    "always",
    "hidden",
)


# =============================================================================
# INFRAESTRUTURA DE TESTE (DUMMY SESSION/PAGE, TRAVESSIA & ANTI-GRAY-BOX)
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
        width: float = 390.0,
        height: float = 844.0,
        is_dark: bool = True,
        route: str = "/investimentos",
    ) -> None:
        self.web = True
        self.width = width
        self.height = height
        self.platform = ft.PagePlatform.ANDROID if width < 768 else ft.PagePlatform.WINDOWS
        self.platform_brightness = ft.Brightness.DARK if is_dark else ft.Brightness.LIGHT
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
        self.rebuild_calls = 0
        self.snackbars: list[ft.SnackBar] = []

    def _reconstruir_rota(self, forcar_rebuild: bool = False) -> None:
        self.rebuild_calls += 1

    def update(self) -> None:
        self.update_calls += 1

    def navigate(self, rota: str) -> None:
        self.navigated_routes.append(rota)

    def show_dialog(self, dlg: Any) -> None:
        dlg.open = True
        self.overlay.append(dlg)
        if isinstance(dlg, ft.SnackBar):
            self.snackbars.append(dlg)

    def open(self, ctrl: Any) -> None:
        self.show_dialog(ctrl)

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


def _disparar_click(ctrl: Any, evento: Any = None) -> Any:
    assert ctrl is not None, "Controle alvo é None!"
    handler = getattr(ctrl, "on_click", None)
    assert callable(handler), (
        f"Controle {type(ctrl).__name__}(data={getattr(ctrl, 'data', None)!r}) não tem on_click!"
    )
    res = handler(evento)
    if asyncio.iscoroutine(res):
        return asyncio.run(res)
    return res


def _extrair_slots_bottom_nav(view: ft.View) -> list[str]:
    assert view.bottom_appbar is not None
    row = view.bottom_appbar.content
    assert isinstance(row, ft.Row)
    slots: list[str] = []
    for ctrl in row.controls:
        data = getattr(ctrl, "data", None)
        if data is None and isinstance(ctrl, ft.Container) and getattr(ctrl, "width", None) == 56:
            slots.append("+")
        else:
            txts = [c.value for c in _iter_controls(ctrl) if isinstance(c, ft.Text) and c.value]
            slots.append(str(txts[0]) if txts else str(data))
    return slots


def _aba_bottom_nav_ativa(tab_ctrl: ft.Control, *, is_dark: bool) -> bool:
    tk = T.obter_tokens_tema("dark" if is_dark else "light")
    icones = [c for c in _iter_controls(tab_ctrl) if isinstance(c, ft.Icon)]
    assert len(icones) == 1
    return str(icones[0].color).upper() == str(tk["PRIMARY"]).upper()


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
    assert isinstance(grad, ft.LinearGradient), f"[{label}] Card deve possuir ft.LinearGradient!"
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
    qtd = 0
    for idx, c in enumerate(_iter_controls(root)):
        grad = getattr(c, "gradient", None)
        if isinstance(grad, ft.LinearGradient):
            qtd += 1
            assert grad.colors, f"[{contexto}] LinearGradient #{idx} sem cores"
            for ci, cor in enumerate(grad.colors):
                _assert_opaque_hex6(cor, f"{contexto}/grad[{idx}].colors[{ci}]")
    return qtd


def _expand_esta_ativo(ctrl: Any) -> bool:
    exp = getattr(ctrl, "expand", None)
    if isinstance(exp, bool):
        return exp
    if isinstance(exp, (int, float)):
        return True
    return False


def _validar_padding(pad_val: Any, caminho: str) -> None:
    if pad_val is None:
        return
    if isinstance(pad_val, (int, float)) and not isinstance(pad_val, bool):
        if not math.isfinite(pad_val) or pad_val < 0:
            raise AssertionError(f"padding inválido ({pad_val!r}) em {caminho}")
        return
    for lado in ("left", "right", "top", "bottom"):
        v = getattr(pad_val, lado, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if not math.isfinite(v) or v < 0:
                raise AssertionError(f"padding.{lado} inválido ({v!r}) em {caminho}")


def _auditar_anti_gray_box(
    root: ft.Control,
    caminho: str = "root",
    *,
    ancestral_scroll_vertical: bool = False,
    ancestral_wrap_ou_scroll_h: bool = False,
    verificar_alignment_sem_width: bool = True,
    em_stack_posicionado: bool = False,
) -> None:
    """
    Validador recursivo estrito Anti-Gray-Box (Flet 1.0.1 / Flutter):
      1) ZERO `expand` dentro de `Row(wrap=True)` / `Column(wrap=True)`.
      2) ZERO `expand` em filhos diretos de `Row`/`Column` com `scroll` ativo e
         ZERO `expand` vertical em `Column` sob ancestral com scroll vertical;
         `ListView`/`GridView` sob scroll vertical com `height` finito positivo.
      3) `expand` numérico estritamente `int >= 1` (nunca `0`, negativo ou `float`).
      4) Dimensões (`width`, `height`, `spacing`, `run_spacing`, `border_radius`,
         `padding`) sempre finitas e não-negativas (`>= 0`); `ProgressBar.value`
         estritamente clampado em `[0.0, 1.0]` (ou `None`).
      5) ZERO `None` em `.controls`, `.actions`, `.items`; ZERO hex 8 dígitos;
         ZERO `on_vertical_drag_update`.
      6) ZERO `Container(alignment=...)` sem `width` explícito (nem `expand`)
         em badges/pílulas ou dentro de `Row(wrap=True)`/`Row(scroll=...)`.
      7) Carrossel horizontal (`Row(scroll=...)`) exige filhos com `width` explícito.
    """
    if root is None:
        raise AssertionError(f"Controle None encontrado em {caminho}")

    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"

    if getattr(root, "on_vertical_drag_update", None) is not None:
        raise AssertionError(f"on_vertical_drag_update proibido em {caminho_atual}")

    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        if isinstance(exp, float):
            raise AssertionError(f"[Anti-Gray-Box #3] expand float proibido ({exp!r}) em {caminho_atual}")
        if isinstance(exp, int) and exp <= 0:
            raise AssertionError(f"[Anti-Gray-Box #3] expand numérico <= 0 proibido ({exp!r}) em {caminho_atual}")

    for attr_dim in ("width", "height", "spacing", "run_spacing"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)) and not isinstance(val_dim, bool):
            if not math.isfinite(val_dim) or val_dim < 0:
                raise AssertionError(f"[Anti-Gray-Box #4] {attr_dim} inválido ({val_dim!r}) em {caminho_atual}")

    _validar_padding(getattr(root, "padding", None), caminho_atual)

    br = getattr(root, "border_radius", None)
    if isinstance(br, (int, float)) and not isinstance(br, bool):
        if not math.isfinite(br) or br < 0:
            raise AssertionError(f"[Anti-Gray-Box #4] border_radius inválido ({br!r}) em {caminho_atual}")

    for attr_cor in ("bgcolor", "color"):
        c_val = getattr(root, attr_cor, None)
        if isinstance(c_val, str) and _HEX8_RE.match(c_val.strip()):
            raise AssertionError(f"[Anti-Gray-Box #5] Hex de 8 dígitos proibido em {caminho_atual}.{attr_cor}: {c_val}")

    grad = getattr(root, "gradient", None)
    if isinstance(grad, ft.LinearGradient):
        for g_cor in (grad.colors or []):
            if isinstance(g_cor, str) and _HEX8_RE.match(g_cor.strip()):
                raise AssertionError(f"[Anti-Gray-Box #5] Hex de 8 dígitos em gradiente de {caminho_atual}: {g_cor}")

    # Regra crítica Flet 1.0.1: Container(alignment=...) sem width explícito em badges/pílulas
    if verificar_alignment_sem_width and isinstance(root, ft.Container) and not em_stack_posicionado:
        al = getattr(root, "alignment", None)
        w = getattr(root, "width", None)
        if al is not None and w is None:
            if ancestral_wrap_ou_scroll_h or not _expand_esta_ativo(root):
                raise AssertionError(
                    f"[Anti-Gray-Box] Container(alignment={al!r}) sem width explícito "
                    f"em {caminho_atual} (data={getattr(root, 'data', None)!r})"
                )

    if isinstance(root, ft.ProgressBar):
        val_pb = getattr(root, "value", None)
        if val_pb is not None:
            if not isinstance(val_pb, (int, float)) or isinstance(val_pb, bool):
                raise AssertionError(f"[Anti-Gray-Box #4] ProgressBar.value não-numérico ({val_pb!r}) em {caminho_atual}")
            if not math.isfinite(val_pb) or not (0.0 <= float(val_pb) <= 1.0):
                raise AssertionError(f"[Anti-Gray-Box #4] ProgressBar.value fora de [0.0, 1.0] ({val_pb!r}) em {caminho_atual}")

    if isinstance(root, (ft.ListView, ft.GridView)):
        dim_h = getattr(root, "height", None)
        if ancestral_scroll_vertical:
            if not isinstance(dim_h, (int, float)) or isinstance(dim_h, bool) or not math.isfinite(dim_h) or dim_h <= 0:
                raise AssertionError(
                    f"[Anti-Gray-Box #2] {nome_cls} sem height finito/positivo ({dim_h!r}) em {caminho_atual}"
                )

    scroll_mode = getattr(root, "scroll", None)
    eh_scroll_ativo = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_row_scroll = isinstance(root, ft.Row) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_col_scroll = isinstance(root, ft.Column) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
    proximo_scroll_vertical = ancestral_scroll_vertical or eh_col_scroll
    proximo_wrap_ou_scroll_h = ancestral_wrap_ou_scroll_h or eh_wrap or eh_row_scroll

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        for idx, filho in enumerate(filhos):
            if filho is None:
                raise AssertionError(f"[Anti-Gray-Box #5] None encontrado em .controls[{idx}] de {caminho_atual}")
            exp_filho = getattr(filho, "expand", None)
            exp_ativo = _expand_esta_ativo(filho)
            if eh_wrap and exp_ativo:
                raise AssertionError(
                    f"[Anti-Gray-Box #1] {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(wrap=True) em {caminho_atual}[{idx}]"
                )
            if eh_scroll_ativo and exp_ativo:
                raise AssertionError(
                    f"[Anti-Gray-Box #2] {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(scroll={scroll_mode!r}) em {caminho_atual}[{idx}]"
                )
            if isinstance(root, ft.Column) and ancestral_scroll_vertical and exp_ativo:
                raise AssertionError(
                    f"[Anti-Gray-Box #2] {type(filho).__name__}(expand={exp_filho!r}) "
                    f"em Column sob scroll vertical em {caminho_atual}[{idx}]"
                )
            if eh_row_scroll and verificar_alignment_sem_width:
                fw = getattr(filho, "width", None)
                assert isinstance(fw, (int, float)) and math.isfinite(fw) and fw > 0, (
                    f"[Anti-Gray-Box] Card do carrossel horizontal sem width explícito ({fw!r}) "
                    f"em {caminho_atual}[{idx}]"
                )
            if isinstance(filho, ft.Control):
                filho_stack_pos = isinstance(root, ft.Stack) and any(
                    getattr(filho, lado, None) is not None for lado in ("top", "bottom", "left", "right")
                )
                _auditar_anti_gray_box(
                    filho,
                    f"{caminho_atual}[{idx}]",
                    ancestral_scroll_vertical=proximo_scroll_vertical,
                    ancestral_wrap_ou_scroll_h=proximo_wrap_ou_scroll_h,
                    verificar_alignment_sem_width=verificar_alignment_sem_width,
                    em_stack_posicionado=filho_stack_pos,
                )

    for attr_single in (
        "content",
        "title",
        "subtitle",
        "leading",
        "trailing",
        "bottom_appbar",
        "floating_action_button",
    ):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_anti_gray_box(
                sub,
                f"{caminho_atual}.{attr_single}",
                ancestral_scroll_vertical=proximo_scroll_vertical,
                ancestral_wrap_ou_scroll_h=proximo_wrap_ou_scroll_h,
                verificar_alignment_sem_width=verificar_alignment_sem_width,
            )

    for attr_list in ("actions", "items"):
        lista_extra = getattr(root, attr_list, None)
        if isinstance(lista_extra, (list, tuple)):
            for idx, item in enumerate(lista_extra):
                if item is None:
                    raise AssertionError(f"[Anti-Gray-Box #5] None encontrado em .{attr_list}[{idx}] de {caminho_atual}")
                if isinstance(item, ft.Control):
                    _auditar_anti_gray_box(
                        item,
                        f"{caminho_atual}.{attr_list}[{idx}]",
                        ancestral_scroll_vertical=proximo_scroll_vertical,
                        ancestral_wrap_ou_scroll_h=proximo_wrap_ou_scroll_h,
                        verificar_alignment_sem_width=verificar_alignment_sem_width,
                    )


# =============================================================================
# FIXTURES / DATASETS REALISTAS (POPULADO, SALDO ZERO, VAZIO, NEGATIVO)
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
            {"label": "Jul/26", "mes_chave": "2026-07", "aportes": 1500.00, "rendimentos": 18.20, "resgates": 0.0},
            {"label": "Ago/26", "mes_chave": "2026-08", "aportes": 1100.00, "rendimentos": 27.40, "resgates": 0.0},
            {"label": "Set/26", "mes_chave": "2026-09", "aportes": 1200.00, "rendimentos": 46.55, "resgates": 0.0},
            {"label": "Out/26", "mes_chave": "2026-10", "aportes": 1100.00, "rendimentos": 69.65, "resgates": 200.0},
            {"label": "Nov/26", "mes_chave": "2026-11", "aportes": 800.00, "rendimentos": 82.30, "resgates": 0.0},
            {"label": "Dez/26", "mes_chave": "2026-12", "aportes": 800.00, "rendimentos": 98.45, "resgates": 200.0},
        ],
        "badges": [
            {"id": "primeiro_passo", "titulo": "Primeiro Tijolo", "descricao": "Primeiro aporte no cofre.", "icone": "emoji_events", "atingido": True, "meta_label": "1º Aporte", "progresso": 1.0},
            {"id": "mil_reais", "titulo": "Reserva Inicial", "descricao": "R$ 1.000 acumulados.", "icone": "military_tech", "atingido": True, "meta_label": "R$ 1.000", "progresso": 1.0},
            {"id": "cinco_mil", "titulo": "Clube dos 5K", "descricao": "Acumulou R$ 5.000,00 de patrimônio.", "icone": "shield", "atingido": True, "meta_label": "R$ 5.000", "progresso": 1.0},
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
                "id": "cofre-porquinho",
                "nome": "Porquinho (Reserva de Emergência)",
                "tipo": "reserva_emergencia",
                "saldo_atual": 0.0,
                "total_aportado": 0.0,
                "total_resgatado": 0.0,
                "total_rendimentos": 0.0,
                "meta_valor": 10000.0,
                "percentual_cdi": 100.0,
            },
            {
                "id": "cofre-cdi",
                "nome": "Renda Fixa (102% CDI)",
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
            {"label": f"M{i}/26", "mes_chave": f"2026-0{i}", "aporte_acumulado": 0.0, "rendimento_acumulado": 0.0, "patrimonio_total": 0.0}
            for i in range(1, 7)
        ],
        "historico_mensal": [
            {"label": f"M{i}/26", "mes_chave": f"2026-0{i}", "aportes": 0.0, "rendimentos": 0.0, "resgates": 0.0}
            for i in range(1, 7)
        ],
        "badges": [],
        "movimentacoes_recentes": [],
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


def _make_resumo_negativo() -> dict[str, Any]:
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
                "id": "cofre-porquinho",
                "nome": "Porquinho (Reserva de Emergência)",
                "tipo": "reserva_emergencia",
                "saldo_atual": -350.75,
                "total_aportado": 200.0,
                "total_resgatado": 400.0,
                "total_rendimentos": -150.75,
                "meta_valor": 6000.0,
                "percentual_cdi": 100.0,
            },
            {
                "id": "cofre-cdi",
                "nome": "Renda Fixa (102% CDI)",
                "tipo": "renda_fixa",
                "saldo_atual": -40.00,
                "total_aportado": 100.0,
                "total_resgatado": 120.0,
                "total_rendimentos": -20.00,
                "meta_valor": 5000.0,
                "percentual_cdi": 102.0,
            },
        ],
        "evolucao_patrimonial": [
            {"label": "Nov/26", "mes_chave": "2026-11", "aporte_acumulado": -100.0, "rendimento_acumulado": -50.0, "patrimonio_total": -150.0},
            {"label": "Dez/26", "mes_chave": "2026-12", "aporte_acumulado": float("nan"), "rendimento_acumulado": float("inf"), "patrimonio_total": -350.75},
        ],
        "historico_mensal": [
            {"label": "Nov/26", "mes_chave": "2026-11", "aportes": -100.0, "rendimentos": -50.0, "resgates": 200.0},
            {"label": "Dez/26", "mes_chave": "2026-12", "aportes": float("nan"), "rendimentos": float("inf"), "resgates": 200.0},
        ],
        "badges": [],
        "movimentacoes_recentes": [
            {
                "id": "mov-neg-1",
                "cofre_id": "cofre-porquinho",
                "tipo": "resgate",
                "valor": 400.0,
                "data": "2026-12-15",
                "descricao": "Resgate emergencial",
                "cofre_nome": "Porquinho (Reserva de Emergência)",
            }
        ],
    }


def _mock_db_investimentos(
    monkeypatch,
    *,
    resumo: dict[str, Any] | None = None,
    cobertura: dict[str, Any] | None = None,
) -> dict[str, list[Any]]:
    monkeypatch.setattr(storage, "_ler_local_json", lambda page=None: {})
    monkeypatch.setattr(storage, "_salvar_local_json", lambda dados, page=None: None)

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
    monkeypatch.setattr(db, "invalidar_cache", lambda chave=None: chamadas["invalidar"].append(chave))
    monkeypatch.setattr(db, "salvar_config_taxa_cdi", lambda taxa: chamadas["salvar_cdi"].append(taxa))
    monkeypatch.setattr(
        db,
        "atualizar_cofre_investimento",
        lambda cid, payload: chamadas["atualizar_cofre"].append((cid, payload)),
    )
    monkeypatch.setattr(db, "excluir_movimentacao_cofre", lambda mid: chamadas["excluir_mov"].append(mid))
    monkeypatch.setattr(db, "registrar_aporte_cofre", lambda **kw: chamadas["aporte"].append(kw))
    if hasattr(db, "obter_perfil_atual"):
        monkeypatch.setattr(db, "obter_perfil_atual", lambda: {"id": "p1", "nome": "Denilson"})
    if hasattr(db, "ler_perfil"):
        monkeypatch.setattr(db, "ler_perfil", lambda *_a, **_kw: {"nome": "Denilson"})
    if hasattr(db, "usuario_atual"):
        monkeypatch.setattr(db, "usuario_atual", lambda: None)
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *a, **kw: 2)
    if hasattr(db, "contar_inbox_pendentes"):
        monkeypatch.setattr(db, "contar_inbox_pendentes", lambda *a, **kw: 0)
    if hasattr(db, "eh_modo_demo"):
        monkeypatch.setattr(db, "eh_modo_demo", lambda *a, **kw: False)
    if hasattr(db, "listar_membros"):
        monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])

    return chamadas


# =============================================================================
# 1. RENDERIZAÇÃO COMPLETA MOBILE (390px) — DARK & LIGHT, DADOS REAIS & EXTREMOS
# =============================================================================
class TestRenderizacaoMobileDarkLight:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_mobile_390_populado_completo_e_topbar_limpa(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark)

        view = iv.criar_view_investimentos(page)
        ctrl = getattr(view, "_investimentos_mobile_controller", None)
        assert ctrl is not None
        assert ctrl.is_dark is is_dark
        assert getattr(view, "_investimentos_desktop_controller", None) is None

        # Top Bar limpa: sem hambúrguer, sem duplicação, logo oficial DemBase (icon-192.png)
        assert _encontrar_por_data(view, "topbar_btn_menu") is None
        topbars = [c for c in _iter_controls(view) if getattr(c, "data", None) == "topbar_mobile"]
        assert len(topbars) == 1, "Top Bar Mobile não pode estar duplicada"

        logo = _encontrar_por_data(view, "mobile_topbar_logo")
        assert logo is not None
        logo_img = logo if isinstance(logo, ft.Image) else getattr(logo, "content", None)
        assert isinstance(logo_img, ft.Image)
        assert "icon-192.png" in str(logo_img.src)

        titulo = _encontrar_por_data(view, "mobile_topbar_title")
        assert titulo is not None and titulo.value == "Investimentos"

        for btn_id in ("mobile_btn_privacidade", "mobile_btn_tema", "topbar_btn_sininho"):
            b = _encontrar_por_data(view, btn_id)
            assert b is not None, f"Botão {btn_id} ausente na Top Bar Mobile"
            assert b.width == 32 and b.height == 32

        assert _encontrar_por_data(view, "topbar_seletor_mes_mobile_cc") is not None
        assert _encontrar_por_data(view, "mobile_btn_novo_aporte") is not None

        # Corpo completo com dados reais
        textos = " | ".join(_extrair_textos(ctrl.root))
        assert "Patrimônio & juros compostos" in textos
        assert "CDI 10,75%" in textos
        assert "Patrimônio Acumulado" in textos
        assert "R$ 6.842,55" in textos
        assert "+5,27% lucro" in textos
        assert "Meu Suor" in textos
        assert "R$ 6.500,00" in textos
        assert "Juros Compostos" in textos
        assert "R$ 342,55" in textos
        assert "Renda Passiva Estimada" in textos
        assert "R$ 59,84 / mês" in textos
        assert "R$ 1,99 / dia" in textos
        assert "Meus Ativos no Cofre" in textos
        assert "2 ativos" in textos
        assert "Porquinho (Reserva de Emergência)" in textos
        assert "Renda Fixa (102% CDI)" in textos
        assert "Bola de Neve" in textos
        assert "Aportes vs. Juros" in textos
        assert "Conquistas (4 de 6)" in textos
        assert "Histórico Recente" in textos
        assert "Aporte mensal dezembro" in textos
        assert "Rendimento CDI Dezembro" in textos
        assert "Resgate emergencial farmácia" in textos

    def test_zero_dados_hardcoded_reflete_valores_dinamicos_do_banco(self, monkeypatch):
        res_alt = _make_resumo_populado()
        res_alt["patrimonio_total"] = 12345.67
        res_alt["total_aportado_liquido"] = 11000.00
        res_alt["total_rendimentos"] = 1345.67
        res_alt["taxa_cdi_anual"] = 13.15
        res_alt["renda_mensal_estimada"] = 129.88
        _mock_db_investimentos(monkeypatch, resumo=res_alt)

        page = _DummyPage(width=390.0, is_dark=True)
        view = iv.criar_view_investimentos(page)
        txts = " | ".join(_extrair_textos(view))
        assert "R$ 12.345,67" in txts
        assert "CDI 13,15%" in txts
        assert "R$ 129,88 / mês" in txts
        assert "6.842,55" not in txts
        assert "889,04" not in txts  # valor do protótipo HTML jamais pode estar hardcoded

    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_mobile_estado_saldo_zero_vazio_e_negativo_sem_zero_division(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)

        # 1) Saldo == 0 (com ativos e 6 meses zerados)
        _mock_db_investimentos(
            monkeypatch,
            resumo=_make_resumo_saldo_zero(),
            cobertura={"custo_individual": 0.0, "custo_casa": 0.0},
        )
        page_zero = _DummyPage(width=390.0, is_dark=is_dark)
        view_zero = iv.criar_view_investimentos(page_zero)
        ctrl_zero = view_zero._investimentos_mobile_controller
        txts_zero = " | ".join(_extrair_textos(ctrl_zero.root))
        assert "R$ 0,00" in txts_zero
        assert "0,0 meses" in txts_zero
        assert "Conquistas (0 de 6)" in txts_zero
        assert _encontrar_por_data(ctrl_zero.root, "inv_mobile_historico_empty") is not None
        bar_zero = _encontrar_por_data(ctrl_zero.root, "inv_mobile_suor_bar")
        assert isinstance(bar_zero, ft.ProgressBar) and bar_zero.value == pytest.approx(0.0)
        # Alterna para Aportes vs. Juros com meses todos zerados sem ZeroDivisionError
        _disparar_click(_encontrar_por_data(ctrl_zero.root, "inv_mobile_tab_aportes_juros"))
        assert _encontrar_por_data(ctrl_zero.root, "inv_mobile_chart_panel_aportes_juros") is not None

        # 2) Estado completamente vazio (0 ativos, 0 lançamentos, 0 evolução, patrimônio 0)
        _mock_db_investimentos(monkeypatch, resumo=_make_resumo_vazio(), cobertura={})
        page_empty = _DummyPage(width=390.0, is_dark=is_dark)
        view_empty = iv.criar_view_investimentos(page_empty)
        ctrl_empty = view_empty._investimentos_mobile_controller
        txts_empty = " | ".join(_extrair_textos(ctrl_empty.root))
        assert "0 ativos" in txts_empty
        assert _encontrar_por_data(ctrl_empty.root, "inv_mobile_ativos_empty") is not None
        assert _encontrar_por_data(ctrl_empty.root, "inv_mobile_historico_empty") is not None
        assert "Sem histórico suficiente para exibir o gráfico." in txts_empty
        assert "Conquistas (0 de 6)" in txts_empty

        # 3) Caso extremo: saldo/rendimento negativo + NaN/Inf nos gráficos
        _mock_db_investimentos(
            monkeypatch,
            resumo=_make_resumo_negativo(),
            cobertura={"custo_individual": 1500.0, "custo_casa": 3000.0},
        )
        page_neg = _DummyPage(width=390.0, is_dark=is_dark)
        view_neg = iv.criar_view_investimentos(page_neg)
        ctrl_neg = view_neg._investimentos_mobile_controller
        pal = iv._obter_paleta_inv_mobile(is_dark)
        val_patr = _encontrar_por_data(ctrl_neg.root, "inv_mobile_patrimonio_valor")
        assert val_patr is not None
        assert "-R$ 350,75" in val_patr.value
        assert str(val_patr.color).upper() == pal["error"].upper()
        bar_neg = _encontrar_por_data(ctrl_neg.root, "inv_mobile_suor_bar")
        assert 0.0 <= float(bar_neg.value) <= 1.0


# =============================================================================
# 2. GRADIENTES 100% OPACOS (#RRGGBB) — HERO, ATIVOS E CONQUISTAS DESBLOQUEADAS
# =============================================================================
class TestGradientesOpacosMobile:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_hero_ativos_e_conquistas_usam_gradientes_100_porcento_opacos(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_mobile_controller
        pal = iv._obter_paleta_inv_mobile(is_dark)

        # 1) Hero Patrimônio Acumulado & Renda Passiva Estimada via build_kpi_subtle_gradient
        hero_patr = _encontrar_por_data(ctrl.root, "inv_mobile_hero_patrimonio")
        hero_renda = _encontrar_por_data(ctrl.root, "inv_mobile_hero_renda")
        assert isinstance(hero_patr, ft.Container)
        assert isinstance(hero_renda, ft.Container)
        _assert_kpi_gradient(
            hero_patr,
            expected_accent_hex=pal["primary_accent"],
            is_dark=is_dark,
            label="hero_patrimonio",
        )
        _assert_kpi_gradient(
            hero_renda,
            expected_accent_hex=pal["cyan_accent"],
            is_dark=is_dark,
            label="hero_renda",
        )

        # 2) Topo dos cards de ativos (Porquinho e Renda Fixa)
        card_porq = _encontrar_por_data(ctrl.root, "inv_mobile_asset_card_cofre-porquinho")
        card_cdi = _encontrar_por_data(ctrl.root, "inv_mobile_asset_card_cofre-cdi")
        _assert_kpi_gradient(
            card_porq,
            expected_accent_hex=pal["primary_accent"],
            is_dark=is_dark,
            label="asset_porquinho",
        )
        _assert_kpi_gradient(
            card_cdi,
            expected_accent_hex=pal["cyan_accent"],
            is_dark=is_dark,
            label="asset_cdi",
        )

        # 3) Conquistas desbloqueadas têm gradiente dourado 100% opaco; bloqueadas têm gradient=None
        expected_surface = "#141B26" if is_dark else "#FFFFFF"
        for bid in ("primeiro_passo", "mil_reais", "cinco_mil", "constancia"):
            card_b = _encontrar_por_data(ctrl.root, f"inv_mobile_badge_{bid}")
            assert isinstance(card_b, ft.Container)
            assert isinstance(card_b.gradient, ft.LinearGradient), f"Conquista {bid} deve ter gradiente"
            for ci, cor in enumerate(card_b.gradient.colors):
                _assert_opaque_hex6(cor, f"badge_{bid}[{ci}]")
            assert card_b.gradient.colors[-1].upper() == expected_surface

        for bid_locked in ("dez_mil", "renda_ativa"):
            card_bl = _encontrar_por_data(ctrl.root, f"inv_mobile_badge_{bid_locked}")
            assert isinstance(card_bl, ft.Container)
            assert card_bl.gradient is None

        # 4) Varredura global em TODOS os LinearGradients da árvore Mobile
        total_grads = _assert_todos_gradientes_opacos(ctrl.root, f"inv_mobile_all_grads[dark={is_dark}]")
        assert total_grads == 2 + 2 + 4  # 2 heros + 2 ativos + 4 conquistas desbloqueadas


# =============================================================================
# 3. PALETA LIGHT MODE VS DARK MODE (CONTRASTE E TOKENS EXATOS)
# =============================================================================
class TestPaletaLightVsDarkMobile:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_paleta_botoes_verdes_resgatar_pilulas_subcards_e_conquistas(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_mobile_controller

        expected_green_fg = "#052E1E" if is_dark else "#FFFFFF"
        expected_green_bgs = ("#10B981",) if is_dark else ("#047857", "#059669")

        # 1) Botões verdes sólidos (+ Aporte Top Bar, + Aportar no ativo, aba ativa Bola de Neve)
        btn_aporte_top = _encontrar_por_data(view, "mobile_btn_novo_aporte")
        btn_aportar_card = _encontrar_por_data(ctrl.root, "inv_mobile_btn_aportar_cofre-porquinho")
        tab_ativa = _encontrar_por_data(ctrl.root, "inv_mobile_tab_bola_neve")

        for nome_btn, btn in (
            ("mobile_btn_novo_aporte", btn_aporte_top),
            ("inv_mobile_btn_aportar", btn_aportar_card),
            ("inv_mobile_tab_bola_neve", tab_ativa),
        ):
            assert isinstance(btn, ft.Container), f"{nome_btn} não encontrado"
            assert str(btn.bgcolor).upper() in expected_green_bgs, (
                f"[{nome_btn}|dark={is_dark}] bgcolor={btn.bgcolor!r} inesperado"
            )
            for sub in _iter_controls(btn):
                if isinstance(sub, ft.Text):
                    assert str(sub.color).upper() == expected_green_fg, (
                        f"[{nome_btn}|dark={is_dark}] texto color={sub.color!r}, esperado {expected_green_fg}"
                    )
                elif isinstance(sub, ft.Icon):
                    assert str(sub.color).upper() == expected_green_fg, (
                        f"[{nome_btn}|dark={is_dark}] ícone color={sub.color!r}, esperado {expected_green_fg}"
                    )

        # 2) Botão Resgatar âmbar (#FEF3C7 / #FCD34D / #B45309 no Light; #2A1F0D / #FBBF24 no Dark)
        btn_resg = _encontrar_por_data(ctrl.root, "inv_mobile_btn_resgatar_cofre-porquinho")
        assert isinstance(btn_resg, ft.Container)
        txt_resg = next(c for c in _iter_controls(btn_resg) if isinstance(c, ft.Text))
        ic_resg = next(c for c in _iter_controls(btn_resg) if isinstance(c, ft.Icon))
        if is_dark:
            assert str(btn_resg.bgcolor).upper() == "#2A1F0D"
            assert str(txt_resg.color).upper() == "#FBBF24"
            assert str(ic_resg.color).upper() == "#FBBF24"
        else:
            assert str(btn_resg.bgcolor).upper() == "#FEF3C7"
            assert str(btn_resg.border.top.color).upper() == "#FCD34D"
            assert str(txt_resg.color).upper() == "#B45309"
            assert str(ic_resg.color).upper() == "#B45309"

        # 3) Mini-pílulas de ativo no Histórico & badges de lucro (#ECFDF5 / #047857 no Light)
        pill_mov = _encontrar_por_data(ctrl.root, "inv_mobile_mov_pill_mov-aporte-1")
        badge_lucro = _encontrar_por_data(ctrl.root, "inv_mobile_badge_lucro")
        for lbl_p, pill in (("mov_pill", pill_mov), ("badge_lucro", badge_lucro)):
            assert isinstance(pill, ft.Container), f"{lbl_p} ausente"
            txt_p = next(c for c in _iter_controls(pill) if isinstance(c, ft.Text))
            if is_dark:
                assert str(pill.bgcolor).upper() == "#0E2923"
                assert str(txt_p.color).upper() == "#34D399"
            else:
                assert str(pill.bgcolor).upper() == "#ECFDF5"
                assert str(txt_p.color).upper() == "#047857"

        # 4) Sub-cards de sobrevivência & botões secundários (Rendimento, CDI)
        sub_ind = _encontrar_por_data(ctrl.root, "inv_mobile_cobertura_ind_cofre-porquinho")
        btn_rend = _encontrar_por_data(ctrl.root, "inv_mobile_btn_rendimento_cofre-porquinho")
        btn_cdi = _encontrar_por_data(ctrl.root, "inv_mobile_btn_cdi")
        if is_dark:
            assert str(sub_ind.bgcolor).upper() == "#0B0F17"
            assert str(sub_ind.border.top.color).upper() == "#222D3D"
            assert str(btn_rend.bgcolor).upper() == "#1C2534"
        else:
            assert str(sub_ind.bgcolor).upper() == "#F8FAFC"
            assert str(sub_ind.border.top.color).upper() == "#E5E7EB"
            assert str(btn_rend.bgcolor).upper() == "#F8FAFC"
            assert str(btn_cdi.bgcolor).upper() == "#F8FAFC"

        # 5) Conquistas desbloqueadas no Light (#FFFFFF + borda #FCD34D)
        badge_ok = _encontrar_por_data(ctrl.root, "inv_mobile_badge_primeiro_passo")
        assert isinstance(badge_ok, ft.Container)
        if not is_dark:
            assert str(badge_ok.bgcolor).upper() == "#FFFFFF"
            assert str(badge_ok.border.top.color).upper() == "#FCD34D"


# =============================================================================
# 4. COBERTURA REAL DE SOBREVIVÊNCIA (EXCLUSIVA NO PORQUINHO + PARIDADE DESKTOP)
# =============================================================================
class TestCoberturaRealSobrevivencia:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_cobertura_exclusiva_no_porquinho_e_ausente_em_renda_fixa_mobile(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_mobile_controller

        card_porq = _encontrar_por_data(ctrl.root, "inv_mobile_asset_card_cofre-porquinho")
        card_cdi = _encontrar_por_data(ctrl.root, "inv_mobile_asset_card_cofre-cdi")
        assert card_porq is not None and card_cdi is not None

        # Presente no Porquinho com título, 2 sub-cards e botão ?
        cob_porq = _encontrar_por_data(card_porq, "inv_mobile_cobertura_cofre-porquinho")
        assert cob_porq is not None
        btn_help = _encontrar_por_data(cob_porq, "inv_mobile_btn_help_cobertura_cofre-porquinho")
        assert btn_help is not None and callable(btn_help.on_click)
        assert isinstance(btn_help.tooltip, str) and len(btn_help.tooltip) > 10

        sub_ind = _encontrar_por_data(cob_porq, "inv_mobile_cobertura_ind_cofre-porquinho")
        sub_casa = _encontrar_por_data(cob_porq, "inv_mobile_cobertura_casa_cofre-porquinho")
        assert sub_ind is not None and sub_casa is not None

        txts_porq_cob = " | ".join(_extrair_textos(cob_porq))
        assert "Cobertura Real de Sobrevivência" in txts_porq_cob
        assert "Apenas Meu Custo" in txts_porq_cob
        assert "3,3 meses" in txts_porq_cob
        assert "R$ 1.250,00/mês" in txts_porq_cob
        assert "Custo da Casa (Total)" in txts_porq_cob
        assert "1,6 meses" in txts_porq_cob or "1,7 meses" in txts_porq_cob
        assert "R$ 2.500,00/mês" in txts_porq_cob

        # Completamente AUSENTE no card Renda Fixa (102% CDI)
        assert _encontrar_por_data(card_cdi, "inv_mobile_cobertura_cofre-cdi") is None
        txts_cdi = " | ".join(_extrair_textos(card_cdi))
        assert "Cobertura Real de Sobrevivência" not in txts_cdi
        assert "Apenas Meu Custo" not in txts_cdi
        assert "Custo da Casa (Total)" not in txts_cdi

    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_cobertura_real_de_sobrevivencia_presente_no_desktop_1280(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=1280.0, height=800.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)

        ctrl_desk = getattr(view, "_investimentos_desktop_controller", None)
        assert ctrl_desk is not None
        assert getattr(view, "_investimentos_mobile_controller", None) is None

        card_porq = _encontrar_por_data(ctrl_desk.root, "inv_asset_card_cofre-porquinho")
        card_cdi = _encontrar_por_data(ctrl_desk.root, "inv_asset_card_cofre-cdi")
        assert card_porq is not None and card_cdi is not None

        cob_desk = _encontrar_por_data(card_porq, "inv_cobertura_reserva_cofre-porquinho")
        assert cob_desk is not None, "Cobertura Real de Sobrevivência ausente no Porquinho Desktop!"
        txt_cob_desk = " | ".join(_extrair_textos(cob_desk))
        assert "Cobertura real:" in txt_cob_desk
        assert "3,3m individual" in txt_cob_desk
        assert "1,6m casa" in txt_cob_desk or "1,7m casa" in txt_cob_desk
        assert _encontrar_por_data(card_cdi, "inv_cobertura_reserva_cofre-cdi") is None


# =============================================================================
# 5. CARD ÚNICO DE GRÁFICOS COM ABAS (BOLA DE NEVE <-> APORTES VS. JUROS)
# =============================================================================
class TestCardUnicoGraficosAbasMobile:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_alternancia_abas_subtitulo_altura_finita_e_barras_zeradas(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_mobile_controller

        # Altura explícita finita no intervalo 175..190
        assert 175 <= iv.MOBILE_CHART_HEIGHT <= 190
        plot = _encontrar_por_data(ctrl.root, "inv_mobile_chart_plot")
        assert isinstance(plot, ft.Stack)
        assert plot.height == iv.MOBILE_CHART_HEIGHT
        assert 175 <= plot.height <= 190

        # Estado padrão: Bola de Neve
        assert ctrl.aba_grafico == "bola_neve"
        sub = _encontrar_por_data(ctrl.root, "inv_mobile_chart_subtitle")
        assert sub is not None and sub.value == "Evolução do patrimônio mês a mês"
        assert _encontrar_por_data(ctrl.root, "inv_mobile_chart_panel_bola_neve") is not None
        assert _encontrar_por_data(ctrl.root, "inv_mobile_chart_panel_aportes_juros") is None

        # Alterna para Aportes vs. Juros
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_tab_aportes_juros"))
        assert ctrl.aba_grafico == "aportes_juros"
        sub2 = _encontrar_por_data(ctrl.root, "inv_mobile_chart_subtitle")
        assert sub2 is not None and sub2.value == "Aportes vs. rendimento mensal"
        assert _encontrar_por_data(ctrl.root, "inv_mobile_chart_panel_aportes_juros") is not None
        assert _encontrar_por_data(ctrl.root, "inv_mobile_chart_panel_bola_neve") is None

        # Cor da aba ativa após alternância
        tab_ap = _encontrar_por_data(ctrl.root, "inv_mobile_tab_aportes_juros")
        txt_ap = next(c for c in _iter_controls(tab_ap) if isinstance(c, ft.Text))
        assert str(txt_ap.color).upper() == ("#052E1E" if is_dark else "#FFFFFF")

        plot2 = _encontrar_por_data(ctrl.root, "inv_mobile_chart_plot")
        assert isinstance(plot2, ft.Stack) and 175 <= plot2.height <= 190

        # Volta para Bola de Neve
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_tab_bola_neve"))
        assert ctrl.aba_grafico == "bola_neve"
        assert _encontrar_por_data(ctrl.root, "inv_mobile_chart_panel_bola_neve") is not None

        # Barras com valores zerados nas 2 abas sem ZeroDivisionError
        ctrl.set_data(_make_resumo_saldo_zero(), {}, is_dark=is_dark, atualizar_ui=False)
        assert _encontrar_por_data(ctrl.root, "inv_mobile_chart_panel_bola_neve") is not None
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_tab_aportes_juros"))
        assert _encontrar_por_data(ctrl.root, "inv_mobile_chart_panel_aportes_juros") is not None
        _auditar_anti_gray_box(ctrl.root, f"charts_zero[dark={is_dark}]", ancestral_scroll_vertical=True)


# =============================================================================
# 6. TODAS AS AÇÕES LEGADAS CONECTADAS (CALLBACKS, MODAIS, CONQUISTAS, HISTÓRICO)
# =============================================================================
class TestAcoesLegadasMobile:
    def test_todos_callbacks_diretos_no_controlador_mobile(self):
        eventos: dict[str, list[Any]] = {
            "refresh": [],
            "cdi": [],
            "novo_aporte": [],
            "editar_meta": [],
            "aportar": [],
            "rendimento": [],
            "resgatar": [],
            "excluir_mov": [],
            "help_cob": [],
            "badge": [],
        }

        ctrl = iv.construir_investimentos_mobile(
            _DummyPage(width=390.0, is_dark=True),
            is_dark=True,
            on_refresh=lambda *_: eventos["refresh"].append(True),
            on_config_cdi=lambda *_: eventos["cdi"].append(True),
            on_novo_aporte=lambda *_: eventos["novo_aporte"].append(True),
            on_editar_meta=lambda cf: eventos["editar_meta"].append(cf["id"]),
            on_aportar_cofre=lambda cf: eventos["aportar"].append(cf["id"]),
            on_rendimento_cofre=lambda cf: eventos["rendimento"].append(cf["id"]),
            on_resgatar_cofre=lambda cf: eventos["resgatar"].append(cf["id"]),
            on_excluir_movimentacao=lambda mid: eventos["excluir_mov"].append(mid),
            on_help_cobertura=lambda *_: eventos["help_cob"].append(True),
            on_badge_click=lambda bd: eventos["badge"].append(bd["id"]),
        )
        ctrl.set_data(_make_resumo_populado(), _make_cobertura_populada(), atualizar_ui=False)

        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_btn_refresh"))
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_btn_cdi"))
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_btn_editar_meta_cofre-porquinho"))
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_btn_aportar_cofre-cdi"))
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_btn_rendimento_cofre-porquinho"))
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_btn_resgatar_cofre-porquinho"))
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_btn_help_cobertura_cofre-porquinho"))
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_btn_excluir_mov_mov-resg-3"))

        # Todas as 6 conquistas têm width explícito, tooltip e on_click funcional
        carrossel = _encontrar_por_data(ctrl.root, "inv_mobile_conquistas_carousel")
        assert isinstance(carrossel, ft.Row) and len(carrossel.controls) == 6
        for card_b in carrossel.controls:
            assert isinstance(card_b, ft.Container)
            assert card_b.width == iv.MOBILE_BADGE_CARD_WIDTH
            assert isinstance(card_b.tooltip, str) and len(card_b.tooltip) > 5
            _disparar_click(card_b)

        assert eventos == {
            "refresh": [True],
            "cdi": [True],
            "novo_aporte": [],
            "editar_meta": ["cofre-porquinho"],
            "aportar": ["cofre-cdi"],
            "rendimento": ["cofre-porquinho"],
            "resgatar": ["cofre-porquinho"],
            "excluir_mov": ["mov-resg-3"],
            "help_cob": [True],
            "badge": ["primeiro_passo", "mil_reais", "cinco_mil", "dez_mil", "constancia", "renda_ativa"],
        }

    def test_integracao_criar_view_investimentos_mobile_modais_conquistas_e_pilula_historico(self, monkeypatch):
        chamadas = _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, height=844.0, is_dark=True)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_mobile_controller
        actions = getattr(view, "_investimentos_mobile_actions", None)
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
            "help_cobertura",
            "badge_click",
            "carregar_dados",
            "privacy",
        ):
            assert chave in actions and callable(actions[chave])

        # 1) Refresh chama db.obter_resumo_investimentos_patrimonio(forcar_atualizacao=True)
        qtd_antes = len(chamadas["resumo"])
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_btn_refresh"))
        assert len(chamadas["resumo"]) == qtd_antes + 1
        assert chamadas["resumo"][-1] is True

        # 2) Todos os botões de ação (Top Bar + ativos + ajuda cobertura + excluir histórico) abrem AlertDialog
        botoes_alert = [
            ("mobile_btn_novo_aporte", view),
            ("inv_mobile_btn_cdi", ctrl.root),
            ("inv_mobile_btn_editar_meta_cofre-porquinho", ctrl.root),
            ("inv_mobile_btn_aportar_cofre-porquinho", ctrl.root),
            ("inv_mobile_btn_rendimento_cofre-cdi", ctrl.root),
            ("inv_mobile_btn_resgatar_cofre-porquinho", ctrl.root),
            ("inv_mobile_btn_help_cobertura_cofre-porquinho", ctrl.root),
            ("inv_mobile_btn_excluir_mov_mov-aporte-1", ctrl.root),
        ]
        for btn_id, escopo in botoes_alert:
            page.overlay.clear()
            btn = _encontrar_por_data(escopo, btn_id)
            assert btn is not None and callable(btn.on_click), f"Botão {btn_id} ausente ou sem on_click"
            _disparar_click(btn)
            assert any(isinstance(d, ft.AlertDialog) for d in page.overlay), (
                f"Clique em {btn_id} não abriu AlertDialog!"
            )

        # 3) Toque em qualquer conquista dispara feedback (SnackBar) com título e descrição
        page.overlay.clear()
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_badge_cinco_mil"))
        snacks = [c for c in page.overlay if isinstance(c, ft.SnackBar)]
        assert len(snacks) == 1
        assert snacks[-1].open is True
        txt_snack = " | ".join(_extrair_textos(snacks[-1]))
        assert "Clube dos 5K" in txt_snack

        # 4) Mini-pílula de ativo no Histórico Recente: no_wrap=True e sem alignment esticando sem width
        for mid, nome_curto in (
            ("mov-aporte-1", "Porquinho"),
            ("mov-rend-2", "Renda Fixa"),
            ("mov-resg-3", "Porquinho"),
        ):
            pill = _encontrar_por_data(ctrl.root, f"inv_mobile_mov_pill_{mid}")
            assert isinstance(pill, ft.Container)
            assert pill.alignment is None, f"Mini-pílula {mid} não pode usar alignment sem width"
            txt_pill = next(c for c in _iter_controls(pill) if isinstance(c, ft.Text))
            assert txt_pill.no_wrap is True
            assert txt_pill.value == nome_curto

            btn_del = _encontrar_por_data(ctrl.root, f"inv_mobile_btn_excluir_mov_{mid}")
            assert btn_del is not None and callable(btn_del.on_click)


# =============================================================================
# 7. PRIVACIDADE (R$ •••), SCROLLMODE.HIDDEN E PADDING.BOTTOM >= 104
# =============================================================================
class TestPrivacidadeEScrollMobile:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_modo_privacidade_mascara_todos_os_valores_sem_vazamento(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_mobile_controller

        # Liga privacidade pelo botão Olhinho real da Top Bar Mobile
        btn_priv = _encontrar_por_data(view, "mobile_btn_privacidade")
        assert btn_priv is not None
        _disparar_click(btn_priv)
        assert ctrl.ocultar_valores is True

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
            "3,3 meses",
            "1.518,20",
            "2.645,60",
            "5.944,10",
            "800,00",
            "98,45",
            "200,00",
            "R$ 34 /",
            "6,8k",
            "5,9k",
        )

        # Valida privacidade em ambas as abas do gráfico
        for aba_id in ("inv_mobile_tab_bola_neve", "inv_mobile_tab_aportes_juros"):
            _disparar_click(_encontrar_por_data(ctrl.root, aba_id))
            todos_textos = " | ".join(_extrair_textos(ctrl.root))
            todos_tooltips = " | ".join(_extrair_tooltips(ctrl.root))
            tudo = f"{todos_textos} || {todos_tooltips}"

            assert "R$ •••" in todos_textos
            assert "••• meses" in todos_textos
            assert "R$ ••• / R$ 50" in todos_textos
            for vazamento in valores_sensiveis:
                assert vazamento not in tudo, (
                    f"[{aba_id}|dark={is_dark}] Valor sensível {vazamento!r} vazou no modo privacidade!"
                )

        # Desliga privacidade pelo botão Olhinho -> valores voltam imediatamente
        _disparar_click(btn_priv)
        assert ctrl.ocultar_valores is False
        txts_visiveis = " | ".join(_extrair_textos(ctrl.root))
        assert "R$ 6.842,55" in txts_visiveis
        assert "R$ 4.125,40" in txts_visiveis
        assert "+R$ 800,00" in txts_visiveis

    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_scroll_mode_hidden_e_padding_bottom_maior_igual_104(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_mobile_controller

        # Carrossel de Conquistas usa ScrollMode.HIDDEN
        carrossel = _encontrar_por_data(ctrl.root, "inv_mobile_conquistas_carousel")
        assert isinstance(carrossel, ft.Row)
        assert carrossel.scroll == ft.ScrollMode.HIDDEN

        # Scroll principal usa ScrollMode.HIDDEN
        cols_scroll = [
            c for c in _iter_controls(view)
            if isinstance(c, ft.Column) and getattr(c, "scroll", None) is not None
        ]
        assert len(cols_scroll) >= 1
        assert any(c.scroll == ft.ScrollMode.HIDDEN for c in cols_scroll)

        # Padding inferior >= 104 no container do scroll principal
        pad_box = _encontrar_por_data(view, "investimentos_mobile_scroll_padding")
        assert isinstance(pad_box, ft.Container)
        assert pad_box.padding is not None
        assert float(pad_box.padding.bottom) >= 104.0


# =============================================================================
# 8. PRESERVAÇÃO DA BOTTOM NAV MOBILE E SIDEBAR DESKTOP
# =============================================================================
class TestPreservacaoBottomNavESidebar:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_bottom_nav_mobile_intacta_com_mais_ativo_e_sem_duplicacao(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route="/investimentos")
        view = iv.criar_view_investimentos(page)

        assert view.bottom_appbar is not None
        assert _extrair_slots_bottom_nav(view) == ["Início", "Cartões", "+", "Análises", "Mais"]
        assert view.floating_action_button is not None
        assert getattr(view.floating_action_button, "data", None) == "bottom_fab_novo_lancamento"

        abas = {
            tid: _encontrar_por_data(view.bottom_appbar, tid)
            for tid in ("bottom_tab_início", "bottom_tab_cartões", "bottom_tab_análises", "bottom_tab_mais")
        }
        assert all(ctrl is not None for ctrl in abas.values())
        assert _aba_bottom_nav_ativa(abas["bottom_tab_mais"], is_dark=is_dark) is True
        assert _aba_bottom_nav_ativa(abas["bottom_tab_início"], is_dark=is_dark) is False
        assert _aba_bottom_nav_ativa(abas["bottom_tab_cartões"], is_dark=is_dark) is False
        assert _aba_bottom_nav_ativa(abas["bottom_tab_análises"], is_dark=is_dark) is False

        # Tocar em Mais abre o drawer
        drawer = getattr(view, "_dembase_mobile_drawer", None)
        assert drawer is not None
        abriu = [0]
        drawer.abrir = lambda: abriu.__setitem__(0, abriu[0] + 1)
        _disparar_click(abas["bottom_tab_mais"])
        assert abriu[0] == 1

        # ZERO Bottom Nav duplicada dentro do corpo mobile
        ctrl = view._investimentos_mobile_controller
        for c in _iter_controls(ctrl.root):
            assert not isinstance(c, (ft.BottomAppBar, ft.NavigationBar))

    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_sidebar_desktop_preserva_7_itens_em_ordem_oficial(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=1280.0, height=800.0, is_dark=is_dark, route="/investimentos")
        page.session.set("sidebar_recolhida", False)

        view = iv.criar_view_investimentos(page)
        assert _encontrar_por_data(view, "inv_mobile_root") is None
        assert view.bottom_appbar is None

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

        sidebar = _encontrar_por_data(view, "desktop_sidebar")
        assert sidebar is not None
        txts_sidebar = _extrair_textos(sidebar)
        posicoes = [txts_sidebar.index(lbl) for lbl in esperado_nav]
        assert posicoes == sorted(posicoes), f"Ordem da sidebar alterada: {txts_sidebar}"
        joined = " | ".join(txts_sidebar)
        assert "Configurações" in joined
        assert "Sair" in joined


# =============================================================================
# 9. VALIDADOR RECURSIVO ANTI-GRAY-BOX FLET 1.0.1 (MOBILE DARK & LIGHT)
# =============================================================================
class TestAuditoriaAntiGrayBoxMobile:
    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    @pytest.mark.parametrize(
        "estado_nome,resumo_factory,cobertura",
        [
            ("populado", _make_resumo_populado, _make_cobertura_populada()),
            ("saldo_zero", _make_resumo_saldo_zero, {"custo_individual": 0.0, "custo_casa": 0.0}),
            ("vazio", _make_resumo_vazio, {}),
            ("saldo_negativo", _make_resumo_negativo, {"custo_individual": 1200.0, "custo_casa": 2400.0}),
        ],
    )
    def test_validador_recursivo_anti_gray_box_todos_os_estados_dark_e_light(
        self, monkeypatch, is_dark, estado_nome, resumo_factory, cobertura
    ):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch, resumo=resumo_factory(), cobertura=cobertura)
        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_mobile_controller

        # 1) Top Bar Mobile (estrito, incluindo Container(alignment) sem width)
        topbar = _encontrar_por_data(view, "topbar_mobile")
        assert topbar is not None
        _auditar_anti_gray_box(
            topbar,
            f"topbar_mobile[{estado_nome}|dark={is_dark}]",
            ancestral_scroll_vertical=False,
            verificar_alignment_sem_width=True,
        )

        # 2) Corpo Mobile sob scroll vertical — aba Bola de Neve
        _auditar_anti_gray_box(
            ctrl.root,
            f"inv_mobile_bola[{estado_nome}|dark={is_dark}]",
            ancestral_scroll_vertical=True,
            verificar_alignment_sem_width=True,
        )

        # 3) Corpo Mobile sob scroll vertical — aba Aportes vs. Juros
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_tab_aportes_juros"))
        _auditar_anti_gray_box(
            ctrl.root,
            f"inv_mobile_aportes[{estado_nome}|dark={is_dark}]",
            ancestral_scroll_vertical=True,
            verificar_alignment_sem_width=True,
        )

        # 4) Estado de carregamento (spinner) + modo privacidade
        ctrl.set_loading(True, atualizar_ui=False)
        assert _encontrar_por_data(ctrl.root, "inv_mobile_loading_ring") is not None
        _auditar_anti_gray_box(
            ctrl.root,
            f"inv_mobile_loading[{estado_nome}|dark={is_dark}]",
            ancestral_scroll_vertical=True,
            verificar_alignment_sem_width=True,
        )
        ctrl.set_loading(False, atualizar_ui=False)

        ctrl.set_privacidade(True, atualizar_ui=False)
        _auditar_anti_gray_box(
            ctrl.root,
            f"inv_mobile_priv[{estado_nome}|dark={is_dark}]",
            ancestral_scroll_vertical=True,
            verificar_alignment_sem_width=True,
        )

        # 5) View completa (shell + scroll + Bottom Nav)
        for rc in (view.controls or []):
            _auditar_anti_gray_box(
                rc,
                f"view_ctrl[{estado_nome}|dark={is_dark}]",
                verificar_alignment_sem_width=False,
            )
        if view.bottom_appbar is not None:
            _auditar_anti_gray_box(
                view.bottom_appbar,
                f"bottom_nav[{estado_nome}|dark={is_dark}]",
                verificar_alignment_sem_width=False,
            )

        # 6) Nenhum gradiente com canal alpha em qualquer estado
        _assert_todos_gradientes_opacos(ctrl.root, f"grads_mobile[{estado_nome}|dark={is_dark}]")

    @pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
    def test_modal_ajuda_cobertura_respeita_anti_gray_box(self, monkeypatch, is_dark):
        T.aplicar_paleta(is_dark)
        _mock_db_investimentos(monkeypatch)
        page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark)
        view = iv.criar_view_investimentos(page)
        ctrl = view._investimentos_mobile_controller

        page.overlay.clear()
        _disparar_click(_encontrar_por_data(ctrl.root, "inv_mobile_btn_help_cobertura_cofre-porquinho"))
        dlgs = [d for d in page.overlay if isinstance(d, ft.AlertDialog)]
        assert len(dlgs) == 1
        _auditar_anti_gray_box(dlgs[0], f"modal_help_cob[dark={is_dark}]", verificar_alignment_sem_width=True)
