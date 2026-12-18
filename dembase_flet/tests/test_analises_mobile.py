"""
=============================================================================
DemBase v3 — tests/test_analises_mobile.py  (Flet 1.0.1)
Suíte completa de QA, integração, tokens Stitch Dark/Light, integridade dos
6 Potes, gradientes 100% opacos e blindagem recursiva Anti-Gray-Box para a
nova tela unificada Mobile `Análises` (`Calendário` & `Gráficos`).

Cobertura obrigatória:
  1. Renderização Mobile (`width=390`) em Dark Mode e Light Mode nas 2 abas
     (`Calendário` e `Gráficos`), incluindo mês vazio (`0` lançamentos,
     `0` cartões, receita `0` sem `ZeroDivisionError`) e os 3 estados extremos
     de saldo (`saldo == 0.0`, `saldo < 0.0`, `saldo > 0.0`).
  2. Gradientes 100% opacos (`#RRGGBB`, stops `[0.0, 0.36, 1.0]`, ZERO
     `with_opacity`, ZERO `#RRGGBBAA`) em `Saldo do Mês` e
     `Blindagem de Fluxo de Caixa`.
  3. Interações & Toggles reais:
     - `Calendário` ↔ `Gráficos`
     - `Movimento` ↔ `Com Saldo`
     - `Fluxo` ↔ `Calor` ↔ `Curva`
     - `Despesas` ↔ `Receitas`
     - `Categorias` ↔ `Subcategorias`
     - `⇄ vs Nov` (BottomSheet picker, troca de mês, `Sem comparação`)
     - 4 filtros (`Entradas`, `Saídas`, `Invest.`, `Cofrinhos`)
     - Seleção de dia atualizando dinamicamente o `Card do Dia Selecionado`
       (e toque em item de `Próximas Despesas` saltando para o dia).
  4. Atalhos & Expansões reais:
     - `Hoje`
     - `+ Lançar` (prefill com data selecionada + invalidação de cache no save)
     - `Ver janelas ⌄` (expande/recolhe janelas de sobrevivência)
     - `Ver todas ›` (Próximas Despesas e Raio-X de Categorias)
     - `Ver nos Relatórios ›` (Dia Selecionado e Raio-X de Categorias)
     - `Ajustar metas ›` -> `/configuracoes?aba=potes`
     - `Ver todos ›` (Crédito) -> `/contas-cartoes`
  5. Trava estrita das cores oficiais DemBase dos 6 Potes (`core/potes.py`):
     `Contas Fixas`, `Dia a Dia`, `Metas`, `Prazeres`, `Evolução`, `Liberdade`
     tanto no dot indicador quanto na barra de progresso (mesmo quando o banco
     retorna cores divergentes).
  6. Tokens Stitch Light Mode (`#F4F6F9`, `#FFFFFF`, `#E5E7EB`, `#047857`,
     `#059669`, `#ECFDF5`, `#F8FAFC`, `#E2E8F0`, `#0F172A`, texto `#FFFFFF`
     nas pílulas verdes sólidas, logo oficial `ft.Image` DemBase).
  7. Modo Privacidade (`R$ •••` / `R$ ••••`), `ScrollMode.HIDDEN` na coluna
     principal mobile, `padding.bottom >= 104` em AMBAS as abas e
     `mobile_bottom_nav_spacer >= 104`.
  8. Zero regressão em `Análises` Desktop (`width >= 1024`), Desktop Sidebar
     (7 itens oficiais) e Mobile Bottom Nav (5 itens com `Análises` ativa).
  9. Validador recursivo Anti-Gray-Box Flet 1.0.1 / Flutter (AST + runtime)
     em Dark & Light Mode, ambas as abas, estados extremos e mês vazio.
=============================================================================
"""
from __future__ import annotations

import ast
import calendar
from datetime import date
import math
import pathlib
import re
from typing import Any

import flet as ft
import flet.canvas as cv
import pytest

try:
    import flet_charts as fch
except Exception:
    fch = None

from core import periodo
from core import potes as core_potes
from core import router
from core import theme as T
from core.analises_engine import (
    construir_faixa_comparativa_dia_mobile,
    resumir_blindagem_mobile,
)
from views import calendario_view as cal_view
from views import shell_view
from views.widgets import analises_mobile_calendario as amc
from views.widgets import analises_mobile_graficos as amg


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

_OFFICIAL_POTES_BY_POS: dict[int, tuple[str, str]] = {
    int(p["posicao"]): (str(p["nome"]), str(p["cor"]).upper())
    for p in core_potes.POTES_PADRAO
}


# =============================================================================
# INFRAESTRUTURA DE TESTE (FAKE PAGE / SESSION, TRAVESSIA & AUDITOR ANTI-GRAY-BOX)
# =============================================================================

class _FakeSession:
    def __init__(self) -> None:
        self._d: dict[str, Any] = {}

    @property
    def store(self):
        return self

    def get(self, k: str, default: Any = None) -> Any:
        return self._d.get(k, default)

    def set(self, k: str, v: Any) -> None:
        self._d[k] = v

    def remove(self, k: str) -> None:
        self._d.pop(k, None)

    def contains_key(self, k: str) -> bool:
        return k in self._d


class _FakePage:
    def __init__(
        self,
        *,
        width: float = 390.0,
        height: float = 844.0,
        is_dark: bool = True,
        route: str = "/analises",
    ) -> None:
        self.width = width
        self.height = height
        self.web = True
        self.platform = ft.PagePlatform.ANDROID if width < 768 else ft.PagePlatform.WINDOWS
        self.route = route
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.session = _FakeSession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.overlay: list[Any] = []
        self.views: list[Any] = []
        self.controls: list[Any] = []
        self.services: list[Any] = []
        self.loop = None
        self.on_resize = None
        self.navigated: list[str] = []
        self.updated: int = 0
        self.dialog = None

    def navigate(self, r: str) -> None:
        self.navigated.append(r)
        self.route = r

    def update(self, *args, **kwargs) -> None:
        self.updated += 1

    def show_dialog(self, ctrl: Any) -> None:
        if ctrl not in self.overlay:
            self.overlay.append(ctrl)
        setattr(ctrl, "open", True)

    def pop_dialog(self) -> Any:
        if self.overlay:
            ctrl = self.overlay.pop()
            setattr(ctrl, "open", False)
            return ctrl
        return None

    def open(self, ctrl: Any) -> None:
        self.show_dialog(ctrl)

    def close(self, ctrl: Any) -> None:
        setattr(ctrl, "open", False)
        if ctrl in self.overlay:
            self.overlay.remove(ctrl)


def _set_mes(page: _FakePage, ano: int, mes: int) -> None:
    ult = calendar.monthrange(ano, mes)[1]
    periodo.persistir_estado_periodo(
        page,
        {
            "modo": "mes",
            "mes": mes,
            "ano": ano,
            "data_inicio": date(ano, mes, 1),
            "data_fim": date(ano, mes, ult),
        },
    )


def _percorrer(ctrl: Any):
    if ctrl is None:
        return
    yield ctrl
    if isinstance(ctrl, ft.View):
        for c in (ctrl.controls or []):
            yield from _percorrer(c)
        if getattr(ctrl, "bottom_appbar", None) is not None:
            yield from _percorrer(ctrl.bottom_appbar)
        if getattr(ctrl, "floating_action_button", None) is not None:
            yield from _percorrer(ctrl.floating_action_button)
        return
    for attr in ("content", "title", "subtitle", "leading", "trailing"):
        sub = getattr(ctrl, attr, None)
        if isinstance(sub, ft.Control):
            yield from _percorrer(sub)
    for attr_list in ("controls", "actions"):
        lst = getattr(ctrl, attr_list, None)
        if isinstance(lst, (list, tuple)):
            for c in lst:
                if isinstance(c, ft.Control):
                    yield from _percorrer(c)


def _encontrar_por_data(root: Any, target_data: str) -> Any | None:
    for c in _percorrer(root):
        if getattr(c, "data", None) == target_data:
            return c
    return None


def _encontrar_todos_por_data(root: Any, target_data: str) -> list[Any]:
    return [c for c in _percorrer(root) if getattr(c, "data", None) == target_data]


def _extrair_textos(root: Any) -> list[str]:
    out: list[str] = []
    for c in _percorrer(root):
        if isinstance(c, ft.Text) and c.value is not None:
            out.append(str(c.value))
    return out


def _disparar_click(ctrl: Any) -> Any:
    assert ctrl is not None, "Controle alvo é None"
    fn = getattr(ctrl, "on_click", None)
    assert callable(fn), f"Controle {type(ctrl).__name__}(data={getattr(ctrl, 'data', None)!r}) não tem on_click"
    return fn(type("Ev", (), {"control": ctrl, "data": None})())


def _assert_opaque_hex6(color_str: Any, label: str = "") -> str:
    assert isinstance(color_str, str), f"[{label}] Cor deve ser str, obtido {type(color_str)}"
    s = color_str.strip().upper()
    assert "," not in s, f"[{label}] Proibida transparência ',alpha': {color_str}"
    assert not _HEX8_RE.match(s), f"[{label}] Proibido hex de 8 dígitos: {color_str}"
    assert "TRANSPARENT" not in s, f"[{label}] Proibida cor transparente: {color_str}"
    assert len(s) == 7 and _HEX6_RE.match(s), f"[{label}] Esperado '#RRGGBB' opaco, obtido {color_str!r}"
    return s


def _assert_kpi_gradient(
    container: ft.Container,
    *,
    expected_accent_hex: str,
    is_dark: bool,
    label: str,
) -> None:
    grad = getattr(container, "gradient", None)
    assert isinstance(grad, ft.LinearGradient), f"[{label}] Card deve usar ft.LinearGradient"
    assert grad.begin == ft.Alignment.TOP_CENTER
    assert grad.end == ft.Alignment.BOTTOM_CENTER
    assert grad.stops == [0.0, 0.36, 1.0], f"[{label}] stops esperados [0.0, 0.36, 1.0], obtido {grad.stops}"
    assert isinstance(grad.colors, list) and len(grad.colors) == 3

    c0 = _assert_opaque_hex6(grad.colors[0], f"{label}:c0")
    c1 = _assert_opaque_hex6(grad.colors[1], f"{label}:c1")
    c2 = _assert_opaque_hex6(grad.colors[2], f"{label}:c2")

    surface = "#141B26" if is_dark else "#FFFFFF"
    ratio = T.KPI_GRADIENT_RATIO_DARK if is_dark else T.KPI_GRADIENT_RATIO_LIGHT
    assert c0 == T.blend_hex(surface, expected_accent_hex, ratio)
    assert c1 == surface and c2 == surface
    assert getattr(container, "bgcolor", None) is not None
    assert getattr(container, "border_radius", None) == 18


def _eh_pill_ou_badge(node: ft.Container) -> bool:
    br = getattr(node, "border_radius", None)
    if isinstance(br, (int, float)) and br >= 999:
        return True
    data_s = str(getattr(node, "data", "") or "").lower()
    return any(tok in data_s for tok in ("pill", "badge", "filter", "btn_comparar", "comprometido"))


def _expand_esta_ativo(ctrl: Any) -> bool:
    exp = getattr(ctrl, "expand", None)
    if isinstance(exp, bool):
        return exp
    if isinstance(exp, (int, float)):
        return True
    return False


def _auditar_anti_gray_box_estrito(
    root: Any,
    contexto: str = "root",
    *,
    ancestral_scroll_vertical: bool = False,
    verificar_pills_alignment: bool = False,
) -> None:
    """
    Validador recursivo estrito Flet 1.0.1 / Flutter cobrindo TODAS as 5 regras de
    `regras_dembase.md` + regras extras de Mobile Análises:
      1) ZERO `expand` dentro de `Row(wrap=True)` / `Column(wrap=True)`.
      2) ZERO `expand=0`, negativo ou `float`.
      3) ZERO `None` dentro de `controls` / `actions`.
      4) ZERO `Container(alignment=...)` sem `width` explícito em pills/badges
         (verificado estritamente sobre a árvore de `Análises` Mobile).
      5) `ProgressBar.value` estritamente em `[0.0, 1.0]` e finito (ou `None`).
      6) Dimensões finitas (`math.isfinite` e `>= 0`) em `width`, `height`, `spacing`,
         `run_spacing`, `border_radius`, gráficos (`LineChart`, `cv.Canvas`) e marcadores.
      7) ZERO `expand` vertical ou `ListView`/`GridView` sem `height` finito dentro de
         ancestral rolável.
      8) ZERO hex de 8 dígitos `#RRGGBBAA` em cores e gradientes.
    """
    assert root is not None, f"[{contexto}] Controle None encontrado"
    nome_cls = type(root).__name__
    caminho = f"{contexto}/{nome_cls}"
    data_atual = str(getattr(root, "data", "") or "")
    checar_pills = verificar_pills_alignment or data_atual == "analises_mobile_root"

    # 2) expand válido
    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        assert isinstance(exp, int) and exp >= 1, f"[{caminho}] expand inválido ({exp!r})"

    # 6) Dimensões finitas e não-negativas
    for attr_dim in ("width", "height", "spacing", "run_spacing"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)) and not isinstance(val_dim, bool):
            assert math.isfinite(val_dim) and val_dim >= 0, f"[{caminho}] {attr_dim}={val_dim!r} inválido"

    br = getattr(root, "border_radius", None)
    if isinstance(br, (int, float)) and not isinstance(br, bool):
        assert math.isfinite(br) and br >= 0, f"[{caminho}] border_radius={br!r} inválido"

    # 4) Container(alignment=...) sem width explícito em pills/badges (na subárvore de Análises Mobile)
    if checar_pills and isinstance(root, ft.Container) and getattr(root, "alignment", None) is not None:
        if _eh_pill_ou_badge(root):
            w = getattr(root, "width", None)
            assert isinstance(w, (int, float)) and math.isfinite(w) and w > 0, (
                f"[{caminho}] Pill/badge com alignment={root.alignment!r} sem width explícito (data={root.data!r})"
            )

    # 5) ProgressBar clamped [0.0, 1.0]
    if isinstance(root, ft.ProgressBar) and root.value is not None:
        v = float(root.value)
        assert math.isfinite(v) and 0.0 <= v <= 1.0, f"[{caminho}] ProgressBar fora de [0,1]: {v}"

    # 6b) Gráficos (LineChart, Canvas) e marcador Hoje com dimensões finitas > 0
    if fch is not None and isinstance(root, fch.LineChart):
        h = getattr(root, "height", None)
        assert isinstance(h, (int, float)) and math.isfinite(h) and h > 0, f"[{caminho}] LineChart sem height finito"
    if isinstance(root, cv.Canvas):
        w = getattr(root, "width", None)
        h = getattr(root, "height", None)
        assert isinstance(w, (int, float)) and math.isfinite(w) and w > 0, f"[{caminho}] Canvas sem width finito"
        assert isinstance(h, (int, float)) and math.isfinite(h) and h > 0, f"[{caminho}] Canvas sem height finito"
    if getattr(root, "data", None) == "analises_pote_hoje_marker":
        w = getattr(root, "width", None)
        h = getattr(root, "height", None)
        assert isinstance(w, (int, float)) and w > 0 and isinstance(h, (int, float)) and h > 0

    # 7b) ListView / GridView sob scroll vertical
    if isinstance(root, (ft.ListView, ft.GridView)) and ancestral_scroll_vertical:
        h = getattr(root, "height", None)
        assert isinstance(h, (int, float)) and math.isfinite(h) and h > 0, (
            f"[{caminho}] {nome_cls} sem height finito dentro de scroll vertical"
        )

    # 8) Zero hex-8 (#RRGGBBAA)
    for c_attr in ("bgcolor", "color", "icon_color"):
        c_val = getattr(root, c_attr, None)
        if isinstance(c_val, str):
            assert not _HEX8_RE.match(c_val.strip()), f"[{caminho}] Hex-8 proibido em {c_attr}: {c_val}"
    grad = getattr(root, "gradient", None)
    if isinstance(grad, ft.LinearGradient):
        for gc in (grad.colors or []):
            if isinstance(gc, str):
                assert not _HEX8_RE.match(gc.strip()), f"[{caminho}] Hex-8 proibido em gradiente: {gc}"

    # Propagação de contexto para filhos
    scroll_mode = getattr(root, "scroll", None)
    eh_scroll_ativo = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_col_scroll = isinstance(root, ft.Column) and scroll_mode in _SCROLL_MODES_ATIVOS
    limita_h = isinstance(root, ft.Container) and isinstance(getattr(root, "height", None), (int, float))
    prox_scroll_v = False if limita_h else (ancestral_scroll_vertical or eh_col_scroll)

    if isinstance(root, ft.View):
        for idx, c in enumerate(root.controls or []):
            assert c is not None, f"[{caminho}] View.controls[{idx}] é None"
            _auditar_anti_gray_box_estrito(
                c,
                f"{caminho}[{idx}]",
                ancestral_scroll_vertical=False,
                verificar_pills_alignment=checar_pills,
            )
        if root.bottom_appbar is not None:
            _auditar_anti_gray_box_estrito(root.bottom_appbar, f"{caminho}.bottom_appbar")
        if root.floating_action_button is not None:
            _auditar_anti_gray_box_estrito(root.floating_action_button, f"{caminho}.fab")
        return

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
        for idx, filho in enumerate(filhos):
            assert filho is not None, f"[{caminho}] None em controls[{idx}]"
            exp_ativo = _expand_esta_ativo(filho)
            if eh_wrap and exp_ativo:
                raise AssertionError(
                    f"[{caminho}[{idx}]] expand={getattr(filho, 'expand', None)!r} dentro de {nome_cls}(wrap=True)"
                )
            if eh_scroll_ativo and exp_ativo:
                raise AssertionError(
                    f"[{caminho}[{idx}]] expand={getattr(filho, 'expand', None)!r} dentro de {nome_cls}(scroll={scroll_mode!r})"
                )
            if isinstance(root, ft.Column) and ancestral_scroll_vertical and exp_ativo:
                raise AssertionError(
                    f"[{caminho}[{idx}]] expand vertical={getattr(filho, 'expand', None)!r} sob scroll vertical"
                )
            if isinstance(filho, ft.Control):
                _auditar_anti_gray_box_estrito(
                    filho,
                    f"{caminho}[{idx}]",
                    ancestral_scroll_vertical=prox_scroll_v,
                    verificar_pills_alignment=checar_pills,
                )

    for attr_s in ("content", "title", "subtitle", "leading", "trailing"):
        sub = getattr(root, attr_s, None)
        if isinstance(sub, ft.Control):
            _auditar_anti_gray_box_estrito(
                sub,
                f"{caminho}.{attr_s}",
                ancestral_scroll_vertical=prox_scroll_v,
                verificar_pills_alignment=checar_pills,
            )

    actions = getattr(root, "actions", None)
    if isinstance(actions, (list, tuple)):
        for idx, act in enumerate(actions):
            assert act is not None, f"[{caminho}] None em actions[{idx}]"
            if isinstance(act, ft.Control):
                _auditar_anti_gray_box_estrito(
                    act,
                    f"{caminho}.actions[{idx}]",
                    ancestral_scroll_vertical=prox_scroll_v,
                    verificar_pills_alignment=checar_pills,
                )


# =============================================================================
# FIXTURES RICAS, VAZIAS E ESTADOS EXTREMOS DE SALDO
# =============================================================================

def _make_rich_dataset(
    ano: int = 2026,
    mes: int = 12,
    *,
    fator: float = 1.0,
    saldo_contas: float = 2400.0,
    modo_saldo_extremo: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """
    Constrói dataset completo compatível com `_buscar_dados_completos_sync`:
    - 5 categorias de despesa (para testar `Ver todas (5) ›` > DEFAULT_CATS_LIMIT=4)
    - 2 categorias de receita
    - 5 despesas futuras / faturas (para testar `Ver todas ›` em Próximas Despesas)
    - Investimento + Aporte Cofrinho + Consumo neutro
    - Blindagem com gargalo e 2 janelas de sobrevivência
    """
    if modo_saldo_extremo == "zero":
        rec_sal = 2000.0
        rec_extra = 0.0
        v_mor = 1000.0
        v_ali = 500.0
        v_trans = 300.0
        v_laz = 100.0
        v_edu = 100.0
    elif modo_saldo_extremo == "negativo":
        rec_sal = 1200.0
        rec_extra = 0.0
        v_mor = 1400.0
        v_ali = 650.0
        v_trans = 420.0
        v_laz = 310.0
        v_edu = 200.0
    else:
        rec_sal = round(4200.0 * fator, 2)
        rec_extra = round(800.0 * fator, 2)
        v_mor = round(1200.0 * fator, 2)
        v_ali = round(750.0 * fator, 2)
        v_trans = round(420.0 * fator, 2)
        v_laz = round(280.0 * fator, 2)
        v_edu = round(190.0 * fator, 2)

    rec_tot = round(rec_sal + rec_extra, 2)
    desp_tot = round(v_mor + v_ali + v_trans + v_laz + v_edu, 2)
    res = round(rec_tot - desp_tot, 2)

    d05 = f"{ano:04d}-{mes:02d}-05"
    d07 = f"{ano:04d}-{mes:02d}-07"
    d12 = f"{ano:04d}-{mes:02d}-12"
    d16 = f"{ano:04d}-{mes:02d}-16"
    d18 = f"{ano:04d}-{mes:02d}-18"
    d20 = f"{ano:04d}-{mes:02d}-20"
    d22 = f"{ano:04d}-{mes:02d}-22"
    d25 = f"{ano:04d}-{mes:02d}-25"

    lancs = [
        {
            "id": f"l-rec-1-{ano}-{mes}",
            "tipo": "Receita",
            "valor": rec_sal,
            "data": d05,
            "descricao": "Salário Mensal",
            "status": "Pago",
            "forma_movimentacao": "Pix",
            "conta_nome": "Santander",
            "categoria_id": "cat-sal",
            "categorias": {"id": "cat-sal", "nome": "Salário", "cor": "#10B981"},
            "subcategorias": {"id": "sub-clt", "nome": "CLT"},
        },
        *(
            [
                {
                    "id": f"l-rec-2-{ano}-{mes}",
                    "tipo": "Receita",
                    "valor": rec_extra,
                    "data": d07,
                    "descricao": "Freela DJ",
                    "status": "Pago",
                    "forma_movimentacao": "Pix",
                    "conta_nome": "Itaú",
                    "categoria_id": "cat-dj",
                    "categorias": {"id": "cat-dj", "nome": "DJ", "cor": "#38BDF8"},
                    "subcategorias": {"id": "sub-evento", "nome": "Evento"},
                }
            ]
            if rec_extra > 0
            else []
        ),
        {
            "id": f"l-mor-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": v_mor,
            "data": d07,
            "descricao": "Aluguel Apartamento",
            "status": "Pago",
            "forma_movimentacao": "Pix",
            "conta_nome": "Santander",
            "categoria_id": "cat-mor",
            "pote_id": "pote-1",
            "pote_posicao": 1,
            "categorias": {"id": "cat-mor", "nome": "Moradia", "cor": "#3B82F6"},
            "subcategorias": {"id": "sub-alu", "nome": "Aluguel"},
        },
        {
            "id": f"l-ali-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": v_ali,
            "data": d16,
            "descricao": "Supermercado Atacadão",
            "status": "Pendente",
            "forma_movimentacao": "Débito",
            "conta_nome": "Santander",
            "categoria_id": "cat-ali",
            "pote_id": "pote-2",
            "pote_posicao": 2,
            "categorias": {"id": "cat-ali", "nome": "Alimentação", "cor": "#10B981"},
            "subcategorias": {"id": "sub-mer", "nome": "Mercado"},
        },
        {
            "id": f"l-trans-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": v_trans,
            "data": d18,
            "descricao": "Combustível Moto",
            "status": "Pendente",
            "forma_movimentacao": "Crédito",
            "cartao_id": "card-1",
            "parcela_atual": 1,
            "total_parcelas": 1,
            "conta_nome": "Nubank",
            "categoria_id": "cat-trans",
            "pote_id": "pote-2",
            "pote_posicao": 2,
            "categorias": {"id": "cat-trans", "nome": "Transporte", "cor": "#F59E0B"},
            "subcategorias": {"id": "sub-comb", "nome": "Combustível"},
        },
        {
            "id": f"l-laz-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": v_laz,
            "data": d20,
            "descricao": "Jantar & Cinema",
            "status": "Pendente",
            "forma_movimentacao": "Crédito",
            "cartao_id": "card-1",
            "parcela_atual": 2,
            "total_parcelas": 4,
            "conta_nome": "Nubank",
            "categoria_id": "cat-laz",
            "pote_id": "pote-4",
            "pote_posicao": 4,
            "categorias": {"id": "cat-laz", "nome": "Lazer", "cor": "#EC4899"},
            "subcategorias": {"id": "sub-rest", "nome": "Restaurante"},
        },
        {
            "id": f"l-edu-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": v_edu,
            "data": d22,
            "descricao": "Curso Python Flet",
            "status": "Pendente",
            "forma_movimentacao": "Crédito",
            "cartao_id": "card-2",
            "parcela_atual": 1,
            "total_parcelas": 3,
            "conta_nome": "Itaú Click",
            "categoria_id": "cat-edu",
            "pote_id": "pote-5",
            "pote_posicao": 5,
            "categorias": {"id": "cat-edu", "nome": "Educação", "cor": "#8B5CF6"},
            "subcategorias": {"id": "sub-cur", "nome": "Cursos"},
        },
        {
            "id": f"l-inv-{ano}-{mes}",
            "tipo": "Despesa",
            "subtipo": "investimento",
            "valor": 350.0,
            "data": d12,
            "descricao": "Tesouro Selic",
            "status": "Pago",
            "forma_movimentacao": "Pix",
            "conta_nome": "Inter",
            "pote_id": "pote-6",
            "pote_posicao": 6,
            "eh_investimento": True,
            "categoria_id": "cat-inv",
            "categorias": {"id": "cat-inv", "nome": "Investimento", "cor": "#6366F1"},
        },
        {
            "id": f"l-cof-{ano}-{mes}",
            "tipo": "Despesa",
            "subtipo": "Provisionamento",
            "valor": 150.0,
            "data": d07,
            "descricao": "Aporte Viagem",
            "status": "Pago",
            "caixinha_id": "cx-viagem",
            "caixinha_nome": "Viagem",
            "eh_aporte_cofrinho": True,
            "pote_id": "pote-3",
            "pote_posicao": 3,
            "categoria_id": "cat-met",
            "categorias": {"id": "cat-met", "nome": "Viagem", "cor": "#A855F7"},
        },
        {
            "id": f"l-net-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": 119.90,
            "data": d25,
            "descricao": "Internet Fibra",
            "status": "Pendente",
            "forma_movimentacao": "Pix",
            "conta_nome": "Santander",
            "categoria_id": "cat-mor",
            "pote_id": "pote-1",
            "pote_posicao": 1,
            "categorias": {"id": "cat-mor", "nome": "Moradia", "cor": "#3B82F6"},
            "subcategorias": {"id": "sub-int", "nome": "Internet"},
        },
        {
            "id": f"l-luz-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": 185.00,
            "data": d25,
            "descricao": "Energia Elétrica",
            "status": "Pendente",
            "forma_movimentacao": "Pix",
            "conta_nome": "Santander",
            "categoria_id": "cat-mor",
            "pote_id": "pote-1",
            "pote_posicao": 1,
            "categorias": {"id": "cat-mor", "nome": "Moradia", "cor": "#3B82F6"},
            "subcategorias": {"id": "sub-luz", "nome": "Energia"},
        },
        {
            "id": f"l-agua-{ano}-{mes}",
            "tipo": "Despesa",
            "valor": 75.00,
            "data": d25,
            "descricao": "Água Saneamento",
            "status": "Pendente",
            "forma_movimentacao": "Pix",
            "conta_nome": "Santander",
            "categoria_id": "cat-mor",
            "pote_id": "pote-1",
            "pote_posicao": 1,
            "categorias": {"id": "cat-mor", "nome": "Moradia", "cor": "#3B82F6"},
            "subcategorias": {"id": "sub-agua", "nome": "Água"},
        },
    ]

    dias_map: dict[str, list[dict[str, Any]]] = {}
    for l_it in lancs:
        dias_map.setdefault(l_it["data"], []).append(l_it)

    dias_list = []
    for dt_s, ls in sorted(dias_map.items()):
        r_d = sum(float(x["valor"]) for x in ls if x["tipo"] == "Receita")
        d_d = sum(float(x["valor"]) for x in ls if x["tipo"] == "Despesa" and not x.get("eh_investimento") and not x.get("eh_aporte_cofrinho"))
        inv_d = sum(float(x["valor"]) for x in ls if x.get("eh_investimento"))
        dias_list.append(
            {
                "data": dt_s,
                "dia": int(dt_s[-2:]),
                "mes": mes,
                "ano": ano,
                "no_mes_atual": True,
                "total_receitas": round(r_d, 2),
                "total_despesas": round(d_d, 2),
                "total_investimentos": round(inv_d, 2),
                "qtd_lancamentos": len(ls),
                "lancamentos": ls,
            }
        )

    pacote = {
        "mes": mes,
        "ano": ano,
        "saldo_contas_consolidado": saldo_contas,
        "saldo_abertura_mes": saldo_contas,
        "saldo_base_inicial": 0.0,
        "modo_saldo": "isolado",
        "kpis": {
            "receitas_mes": rec_tot,
            "despesas_mes": desp_tot,
            "resultado_mes": res,
            "investimentos_mes": 350.0,
            "dias_com_entrada": 2 if rec_extra > 0 else 1,
            "dias_com_saida": 6,
        },
        "dias": dias_list,
        "acumulados_por_dia": {
            d05: {"saldo_acum": rec_sal},
            d07: {"saldo_acum": round(rec_tot - v_mor, 2)},
            d16: {"saldo_acum": round(rec_tot - v_mor - v_ali, 2)},
            d25: {"saldo_acum": res},
        },
        "cartoes_faturas": [
            {
                "id": "fat-1",
                "cartao_id": "card-1",
                "cartao_nome": "Nubank Ultravioleta",
                "valor_total": round(v_trans + v_laz, 2),
                "limite_total": 5000.0,
                "limite_disponivel": round(5000.0 - (v_trans + v_laz), 2),
                "dia_vencimento_efetivo": 18,
                "data_vencimento": d18,
                "status": "aberta",
            },
            {
                "id": "fat-2",
                "cartao_id": "card-2",
                "cartao_nome": "Itaú Click",
                "valor_total": v_edu,
                "limite_total": 3000.0,
                "limite_disponivel": round(3000.0 - v_edu, 2),
                "dia_vencimento_efetivo": 22,
                "data_vencimento": d22,
                "status": "aberta",
            },
        ],
        "protecao_fluxo": {
            "sobra_projetada": res,
            "menor_saldo_futuro": round(res - 450.0, 2),
            "data_gargalo": d18,
            "teto_seguro_gasto": max(0.0, round(res - 500.0, 2)),
            "sobra_falsa_travada": 500.0 if res > 0 else 0.0,
            "proxima_entrada_data": d05,
            "proxima_entrada_valor": rec_sal,
            "tem_armadilha_fluxo": True,
            "fica_negativo_no_meio": res < 0,
            "pct_investimento": 20.0,
            "janelas_sobrevivencia": [
                {
                    "data_inicio": d05,
                    "data_fim": d18,
                    "teto_livre_janela": 1100.0,
                    "menor_saldo_janela": 820.0,
                    "despesas_janela": round(v_mor + v_ali + v_trans, 2),
                    "receita_inicio": rec_tot,
                    "eh_gargalo_do_mes": True,
                    "status": "atencao",
                },
                {
                    "data_inicio": d18,
                    "data_fim": d25,
                    "teto_livre_janela": 600.0,
                    "menor_saldo_janela": 450.0,
                    "despesas_janela": round(v_laz + v_edu, 2),
                    "receita_inicio": 0.0,
                    "eh_gargalo_do_mes": False,
                    "status": "ok",
                },
            ],
        },
    }
    return pacote, lancs


def _make_empty_dataset(ano: int = 2026, mes: int = 12) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    return (
        {
            "mes": mes,
            "ano": ano,
            "saldo_contas_consolidado": 0.0,
            "saldo_abertura_mes": 0.0,
            "saldo_base_inicial": 0.0,
            "modo_saldo": "isolado",
            "kpis": {
                "receitas_mes": 0.0,
                "despesas_mes": 0.0,
                "resultado_mes": 0.0,
                "investimentos_mes": 0.0,
                "dias_com_entrada": 0,
                "dias_com_saida": 0,
            },
            "dias": [],
            "acumulados_por_dia": {},
            "cartoes_faturas": [],
            "protecao_fluxo": {},
        },
        [],
    )


def _mock_db(
    monkeypatch,
    *,
    hoje_fixo: date = date(2026, 12, 16),
    empty: bool = False,
    modo_saldo_extremo: str | None = None,
) -> dict[str, list[Any]]:
    import services.supabase_client as db

    if empty:
        pac_dez, lancs_dez = _make_empty_dataset(2026, 12)
        pac_nov, lancs_nov = _make_empty_dataset(2026, 11)
        cartoes: list[dict[str, Any]] = []
        faturas: list[dict[str, Any]] = []
        potes_resumo: dict[str, Any] = {"renda": 0.0, "potes": []}
    else:
        pac_dez, lancs_dez = _make_rich_dataset(2026, 12, fator=1.0, modo_saldo_extremo=modo_saldo_extremo)
        pac_nov, lancs_nov = _make_rich_dataset(2026, 11, fator=0.85, modo_saldo_extremo=modo_saldo_extremo)
        cartoes = [
            {"id": "card-1", "nome": "Nubank Ultravioleta", "limite": 5000.0, "dia_vencimento": 18, "cor": "#8B5CF6"},
            {"id": "card-2", "nome": "Itaú Click", "limite": 3000.0, "dia_vencimento": 22, "cor": "#F97316"},
            {"id": "card-zero", "nome": "Cartão Zerado", "limite": 2000.0, "dia_vencimento": 28, "cor": "#64748B"},
        ]
        faturas = list(pac_dez["cartoes_faturas"]) + [
            {"id": "fat-0", "cartao_id": "card-zero", "valor_total": 0.0, "status": "aberta", "data_vencimento": "2026-12-28"}
        ]
        # Passa propositalmente cores NÃO oficiais (Stitch) no payload do banco para
        # provar que a UI trava ESTRITAMENTE nas cores oficiais de `core/potes.py`!
        potes_resumo = {
            "renda": pac_dez["kpis"]["receitas_mes"],
            "potes": [
                {"id": "pote-1", "posicao": 1, "nome": "Contas Fixas", "cor": "#111111", "percentual": 35.0, "previsto": 1750.0, "gasto": 1200.0},
                {"id": "pote-2", "posicao": 2, "nome": "Dia a Dia", "cor": "#222222", "percentual": 15.0, "previsto": 750.0, "gasto": 680.0},
                {"id": "pote-3", "posicao": 3, "nome": "Metas", "cor": "#333333", "percentual": 10.0, "previsto": 500.0, "gasto": 150.0},
                {"id": "pote-4", "posicao": 4, "nome": "Prazeres", "cor": "#444444", "percentual": 20.0, "previsto": 1000.0, "gasto": 280.0},
                {"id": "pote-5", "posicao": 5, "nome": "Evolução", "cor": "#555555", "percentual": 5.0, "previsto": 250.0, "gasto": 190.0},
                {"id": "pote-6", "posicao": 6, "nome": "Liberdade", "cor": "#666666", "percentual": 15.0, "previsto": 750.0, "gasto": 350.0},
            ],
        }

    calls: dict[str, list[Any]] = {
        "obter_cal": [],
        "recalcular": [],
        "abrir_lancamento": [],
        "invalidar": [],
    }

    def _obter_cal(mes, ano, **_kw):
        calls["obter_cal"].append((ano, mes))
        if (ano, mes) == (2026, 12):
            return dict(pac_dez)
        return dict(pac_nov)

    def _listar_lancs(data_inicio=None, **_kw):
        s = str(data_inicio or "")
        if s.startswith("2026-12"):
            return list(lancs_dez)
        return list(lancs_nov)

    def _recalc(pac, modo, saldo_contas=None):
        calls["recalcular"].append((pac.get("mes"), modo))
        pac["modo_saldo"] = modo
        pac["saldo_base_inicial"] = float(saldo_contas or 0.0) if modo == "com_saldo" else 0.0
        return pac

    monkeypatch.setattr(cal_view, "hoje", lambda: hoje_fixo)
    monkeypatch.setattr(shell_view, "obter_modo_saldo_calendario", lambda *_a, **_kw: "isolado", raising=False)
    monkeypatch.setattr(cal_view, "obter_modo_saldo_calendario", lambda *_a, **_kw: "isolado")
    monkeypatch.setattr(cal_view, "salvar_modo_saldo_calendario_sync", lambda *_a, **_kw: None)
    monkeypatch.setattr(db, "ler_perfil", lambda *_a, **_kw: {"nome": "Denilson"})
    monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *_a, **_kw: 1)
    if hasattr(db, "contar_inbox_pendentes"):
        monkeypatch.setattr(db, "contar_inbox_pendentes", lambda *_a, **_kw: 0)
    monkeypatch.setattr(db, "obter_calendario_financeiro_mes", _obter_cal)
    monkeypatch.setattr(db, "recalcular_modo_calendario", _recalc)
    monkeypatch.setattr(db, "obter_saldo_consolidado_contas", lambda *_a, **_kw: pac_dez["saldo_contas_consolidado"])
    monkeypatch.setattr(db, "listar_lancamentos", _listar_lancs)
    monkeypatch.setattr(db, "listar_cartoes", lambda *_a, **_kw: list(cartoes))
    monkeypatch.setattr(db, "listar_faturas", lambda *_a, **_kw: list(faturas))
    monkeypatch.setattr(db, "obter_resumo_potes", lambda *_a, **_kw: dict(potes_resumo))
    monkeypatch.setattr(db, "invalidar_cache", lambda k=None: calls["invalidar"].append(k))
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *_a, **_kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        cal_view,
        "abrir_lancamento",
        lambda pg, **kw: calls["abrir_lancamento"].append(kw),
    )
    return calls


# =============================================================================
# 1. RENDERIZAÇÃO MOBILE DARK & LIGHT (2 ABAS), MÊS VAZIO E 3 ESTADOS EXTREMOS
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_renderiza_ambas_abas_dark_e_light_sem_gray_box(monkeypatch, is_dark):
    _mock_db(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=390.0, is_dark=is_dark, route="/analises")
    _set_mes(page, 2026, 12)

    view = cal_view.criar_view_analises(page)

    # Aba 1 (Calendário) — padrão ativo
    assert _encontrar_por_data(view, "analises_mobile_hero") is not None
    assert _encontrar_por_data(view, "analises_mobile_tabs") is not None
    assert _encontrar_por_data(view, "analises_card_calendario") is not None
    assert _encontrar_por_data(view, "analises_mobile_selected_day_card") is not None
    assert _encontrar_por_data(view, "analises_blindagem_banner") is not None
    assert _encontrar_por_data(view, "analises_mobile_proximas_card") is not None
    # ZERO cv.Canvas em Fluxo
    assert not any(isinstance(c, cv.Canvas) for c in _percorrer(view))
    _auditar_anti_gray_box_estrito(view, f"mobile_aba_cal[dark={is_dark}]")

    # Alterna para Aba 2 (Gráficos)
    _disparar_click(_encontrar_por_data(view, "analises_mobile_tab_graficos"))
    assert _encontrar_por_data(view, "analises_card_raio_x_categorias") is not None
    assert _encontrar_por_data(view, "analises_card_seis_potes") is not None
    assert _encontrar_por_data(view, "analises_card_raio_x_credito") is not None
    assert _encontrar_por_data(view, "analises_card_calendario") is None
    assert any(isinstance(c, cv.Canvas) for c in _percorrer(view))
    _auditar_anti_gray_box_estrito(view, f"mobile_aba_graf[dark={is_dark}]")

    # Volta para Aba 1 (Calendário)
    _disparar_click(_encontrar_por_data(view, "analises_mobile_tab_calendario"))
    assert _encontrar_por_data(view, "analises_card_calendario") is not None
    assert _encontrar_por_data(view, "analises_card_raio_x_categorias") is None


@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_mes_vazio_zero_lancamentos_zero_cartoes_receita_zero(monkeypatch, is_dark):
    _mock_db(monkeypatch, hoje_fixo=date(2026, 12, 16), empty=True)
    page = _FakePage(width=390.0, is_dark=is_dark, route="/analises")
    _set_mes(page, 2026, 12)

    view = cal_view.criar_view_analises(page)
    _auditar_anti_gray_box_estrito(view, f"mobile_empty_cal[dark={is_dark}]")

    assert _encontrar_por_data(view, "analises_mobile_selected_day_empty") is not None
    assert _encontrar_por_data(view, "analises_mobile_proximas_empty") is not None
    assert "Fluxo Blindado" in " | ".join(_extrair_textos(_encontrar_por_data(view, "analises_blindagem_banner")))

    # Modo Calor e Curva em mês vazio (zero ZeroDivisionError)
    _disparar_click(_encontrar_por_data(view, "analises_cal_modo_calor"))
    _auditar_anti_gray_box_estrito(view, f"mobile_empty_calor[dark={is_dark}]")
    _disparar_click(_encontrar_por_data(view, "analises_cal_modo_curva"))
    _auditar_anti_gray_box_estrito(view, f"mobile_empty_curva[dark={is_dark}]")

    # Aba Gráficos em mês vazio (0 categorias, 0 potes, 0 cartões)
    _disparar_click(_encontrar_por_data(view, "analises_mobile_tab_graficos"))
    _auditar_anti_gray_box_estrito(view, f"mobile_empty_graf[dark={is_dark}]")
    txts_graf = " | ".join(_extrair_textos(view))
    assert "Nenhuma fatura ativa neste mês." in txts_graf
    assert "Sem despesas registradas neste período." in txts_graf


@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("estado_saldo", ["zero", "negativo", "positivo"])
def test_mobile_tres_estados_extremos_saldo_dark_e_light(monkeypatch, is_dark, estado_saldo):
    _mock_db(
        monkeypatch,
        hoje_fixo=date(2026, 12, 16),
        modo_saldo_extremo=None if estado_saldo == "positivo" else estado_saldo,
    )
    page = _FakePage(width=390.0, is_dark=is_dark, route="/analises")
    _set_mes(page, 2026, 12)

    view = cal_view.criar_view_analises(page)
    _auditar_anti_gray_box_estrito(view, f"extremo_cal[{estado_saldo}|dark={is_dark}]")

    txt_val = _encontrar_por_data(view, "analises_mobile_hero_valor")
    assert txt_val is not None
    if estado_saldo == "negativo":
        assert str(txt_val.value).startswith("-")
        assert str(txt_val.color).upper() in ("#F87171", "#DC2626")
    elif estado_saldo == "positivo":
        assert str(txt_val.value).startswith("+")
        assert str(txt_val.color).upper() in ("#10B981", "#047857")
    else:
        assert "0,00" in str(txt_val.value)

    # Verifica Aba Gráficos também nos 3 estados
    _disparar_click(_encontrar_por_data(view, "analises_mobile_tab_graficos"))
    _auditar_anti_gray_box_estrito(view, f"extremo_graf[{estado_saldo}|dark={is_dark}]")


# =============================================================================
# 2. GRADIENTES 100% OPACOS (#RRGGBB, ZERO with_opacity)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_gradientes_100_porcento_opacos_hero_e_blindagem(monkeypatch, is_dark):
    _mock_db(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=390.0, is_dark=is_dark, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    hero = _encontrar_por_data(view, "analises_mobile_hero")
    blind = _encontrar_por_data(view, "analises_blindagem_banner")
    assert isinstance(hero, ft.Container)
    assert isinstance(blind, ft.Container)

    _assert_kpi_gradient(
        hero,
        expected_accent_hex="#10B981" if is_dark else "#059669",
        is_dark=is_dark,
        label=f"hero_saldo[dark={is_dark}]",
    )
    _assert_kpi_gradient(
        blind,
        expected_accent_hex="#F59E0B" if is_dark else "#D97706",
        is_dark=is_dark,
        label=f"blindagem[dark={is_dark}]",
    )


# =============================================================================
# 3. TOGGLES & INTERAÇÕES FUNCIONAIS (ABA 1 E ABA 2)
# =============================================================================

def test_interacoes_aba_calendario_modos_filtros_selecao_dia_e_comparacao(monkeypatch):
    calls = _mock_db(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=390.0, is_dark=True, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    # 1) Movimento <-> Com Saldo
    saldo_mov = _encontrar_por_data(view, "analises_mobile_hero_valor").value
    _disparar_click(_encontrar_por_data(view, "analises_mobile_modo_com_saldo"))
    assert any(m == "com_saldo" for _, m in calls["recalcular"])
    saldo_cs = _encontrar_por_data(view, "analises_mobile_hero_valor").value
    assert saldo_cs != saldo_mov
    _disparar_click(_encontrar_por_data(view, "analises_mobile_modo_isolado"))
    assert _encontrar_por_data(view, "analises_mobile_hero_valor").value == saldo_mov

    # 2) Fluxo -> Calor -> Curva -> Fluxo
    assert _encontrar_por_data(view, "analises_cal_grid_fluxo") is not None
    _disparar_click(_encontrar_por_data(view, "analises_cal_modo_calor"))
    assert _encontrar_por_data(view, "analises_cal_grid_calor") is not None
    assert not any(isinstance(c, cv.Canvas) for c in _percorrer(view))
    _auditar_anti_gray_box_estrito(view, "mobile_modo_calor")

    _disparar_click(_encontrar_por_data(view, "analises_cal_modo_curva"))
    assert _encontrar_por_data(view, "analises_curva_container") is not None
    _auditar_anti_gray_box_estrito(view, "mobile_modo_curva")

    _disparar_click(_encontrar_por_data(view, "analises_cal_modo_fluxo"))
    assert _encontrar_por_data(view, "analises_cal_grid_fluxo") is not None

    # 3) 4 Filtros clicáveis (`entradas`, `saidas`, `investimentos`, `cofrinhos`)
    st = view._analises_state_ref[0]
    assert st.camadas_ativas == {"entradas", "saidas", "investimentos", "cofrinhos"}
    for camada in ("entradas", "saidas", "investimentos", "cofrinhos"):
        pill = _encontrar_por_data(view, f"analises_cal_filter_{camada}")
        assert pill is not None
        _disparar_click(pill)
        assert camada not in st.camadas_ativas
        _disparar_click(_encontrar_por_data(view, f"analises_cal_filter_{camada}"))
        assert camada in st.camadas_ativas

    # 4) Seleção de dia atualiza Card do Dia Selecionado dinamicamente (sem abrir modal no mobile)
    assert "16 Dez" in _encontrar_por_data(view, "analises_mobile_selected_day_title").value
    assert "Supermercado Atacadão" in " | ".join(
        _extrair_textos(_encontrar_por_data(view, "analises_mobile_selected_day_card"))
    )
    _disparar_click(_encontrar_por_data(view, "analises_cal_cell_2026-12-07"))
    assert len(page.overlay) == 0  # single tap no mobile NÃO abre modal
    assert "07 Dez" in _encontrar_por_data(view, "analises_mobile_selected_day_title").value
    txts_dia_07 = " | ".join(_extrair_textos(_encontrar_por_data(view, "analises_mobile_selected_day_card")))
    assert "Aluguel Apartamento" in txts_dia_07
    assert "Freela DJ" in txts_dia_07

    # 5) Comparação `⇄ vs Nov`: faixa comparativa presente -> seleciona "Sem comparação" -> faixa oculta
    assert _encontrar_por_data(view, "analises_cal_faixa_comparativa") is not None
    _disparar_click(_encontrar_por_data(view, "analises_cal_btn_comparar"))
    assert any(isinstance(o, ft.BottomSheet) for o in page.overlay)
    bs = page.overlay[-1]
    opt_none = _encontrar_por_data(bs.content, "analises_mobile_comp_opt_nenhum")
    assert opt_none is not None
    _disparar_click(opt_none)
    assert view._analises_state_ref[0].mes_comparacao is None
    assert _encontrar_por_data(view, "analises_cal_faixa_comparativa") is None


def test_interacoes_aba_graficos_toggles_accordion_e_shortcuts(monkeypatch):
    _mock_db(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=390.0, is_dark=False, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    _disparar_click(_encontrar_por_data(view, "analises_mobile_tab_graficos"))

    # 1) Top 4 por padrão -> Ver todas (5) › expande todos
    btn_ver_todas = _encontrar_por_data(view, "analises_cat_ver_todas")
    assert btn_ver_todas is not None
    assert "Ver todas (" in " | ".join(_extrair_textos(btn_ver_todas))
    _disparar_click(btn_ver_todas)
    assert "Mostrar menos" in " | ".join(_extrair_textos(_encontrar_por_data(view, "analises_cat_ver_todas")))

    # 2) Clique numa categoria abre accordion de subcategorias inline
    item_mor = _encontrar_por_data(view, "analises_cat_item_cat-mor")
    assert item_mor is not None
    _disparar_click(item_mor)
    acc_mor = _encontrar_por_data(view, "analises_cat_accordion_cat-mor")
    assert acc_mor is not None
    assert "Aluguel" in " | ".join(_extrair_textos(acc_mor))

    # 3) Categorias <-> Subcategorias
    _disparar_click(_encontrar_por_data(view, "analises_cat_modo_subcategorias"))
    assert view._analises_state_ref[0].categorias_visao == "subcategorias"
    assert "Aluguel" in " | ".join(_extrair_textos(_encontrar_por_data(view, "analises_card_raio_x_categorias")))
    _auditar_anti_gray_box_estrito(view, "mobile_graf_subcategorias")

    _disparar_click(_encontrar_por_data(view, "analises_cat_modo_categorias"))
    assert view._analises_state_ref[0].categorias_visao == "categorias"

    # 4) Despesas <-> Receitas
    _disparar_click(_encontrar_por_data(view, "analises_cat_tipo_receitas"))
    assert view._analises_state_ref[0].categorias_tipo == "receitas"
    cat_txts = " | ".join(_extrair_textos(_encontrar_por_data(view, "analises_card_raio_x_categorias")))
    assert "Salário" in cat_txts and "em receitas" in cat_txts
    _auditar_anti_gray_box_estrito(view, "mobile_graf_receitas")

    # 5) Atalhos da Aba Gráficos:
    # Ver nos Relatórios › (Categorias)
    _disparar_click(_encontrar_por_data(view, "analises_cat_ver_relatorios"))
    assert page.navigated[-1].startswith("/relatorios?") and "preset=receitas" in page.navigated[-1]

    # Ajustar metas › (6 Potes) -> Configurações -> Metas
    _disparar_click(_encontrar_por_data(view, "analises_potes_ajustar_metas"))
    assert page.navigated[-1] == "/configuracoes?aba=potes"

    # Ver todos › (Raio-X do Crédito) -> Contas & Cartões
    _disparar_click(_encontrar_por_data(view, "analises_credito_ver_todos"))
    assert page.navigated[-1] == "/contas-cartoes"

    # Clique em cartão individual -> drill-down
    _disparar_click(_encontrar_por_data(view, "analises_credito_card_card-1"))
    assert "cartao=card-1" in page.navigated[-1]


# =============================================================================
# 4. ATALHOS & EXPANSÕES DA ABA CALENDÁRIO (HOJE, + LANÇAR + CACHE, BLINDAGEM, PRÓXIMAS)
# =============================================================================

def test_atalhos_aba_calendario_hoje_lancar_cache_blindagem_e_proximas(monkeypatch):
    calls = _mock_db(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=390.0, is_dark=True, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    # Seleciona dia 07 e clica "+ Lançar" -> prefill exato + on_saved invalida cache
    _disparar_click(_encontrar_por_data(view, "analises_cal_cell_2026-12-07"))
    _disparar_click(_encontrar_por_data(view, "analises_btn_lancar_dia"))
    assert len(calls["abrir_lancamento"]) == 1
    req = calls["abrir_lancamento"][-1]
    assert req["prefill"] == {"data": "2026-12-07"}
    assert callable(req["on_saved"])
    calls["invalidar"].clear()
    req["on_saved"]()
    assert "calendario" in calls["invalidar"] and "lancamentos" in calls["invalidar"]

    # Clica "Ver nos Relatórios ›" no Card do Dia Selecionado -> drill-down para 2026-12-07
    _disparar_click(_encontrar_por_data(view, "analises_mobile_selected_day_relatorios"))
    assert page.navigated[-1].startswith("/relatorios?")
    assert "ini=2026-12-07" in page.navigated[-1] and "fim=2026-12-07" in page.navigated[-1]

    # Clica "Hoje" na top bar -> retorna seleção para o dia atual real (hoje_atual)
    btn_hoje = _encontrar_por_data(view, "mobile_btn_hoje")
    assert btn_hoje is not None
    hoje_real = date.today()
    _disparar_click(btn_hoje)
    assert view._analises_state_ref[0].dia_selecionado == hoje_real.day
    assert f"{hoje_real.day:02d} " in _encontrar_por_data(view, "analises_mobile_selected_day_title").value

    # Blindagem: recolhida por padrão -> "Ver janelas ⌄" expande e mostra janelas reais
    body_blind = _encontrar_por_data(view, "analises_blindagem_body")
    assert body_blind is not None and body_blind.visible is False
    assert "Gargalo em 18/12" in " | ".join(_extrair_textos(_encontrar_por_data(view, "analises_blindagem_badge")))
    _disparar_click(_encontrar_por_data(view, "analises_blindagem_toggle"))
    body_blind_open = _encontrar_por_data(view, "analises_blindagem_body")
    assert body_blind_open is not None and body_blind_open.visible is True
    assert "Janela 05/12 → 18/12" in " | ".join(_extrair_textos(body_blind_open))
    assert "Pior Trecho" in " | ".join(_extrair_textos(body_blind_open))
    _auditar_anti_gray_box_estrito(view, "mobile_blindagem_expandida")

    # Próximas Despesas: "Ver todas ›" expande de compact (<=4) para todas (>=5) e clique seleciona o dia
    itens_antes = [c for c in _percorrer(view) if str(getattr(c, "data", "")).startswith("analises_mobile_proxima_item_")]
    assert len(itens_antes) <= 4
    _disparar_click(_encontrar_por_data(view, "analises_mobile_proximas_ver_todas"))
    itens_depois = [c for c in _percorrer(view) if str(getattr(c, "data", "")).startswith("analises_mobile_proxima_item_")]
    assert len(itens_depois) > len(itens_antes)
    assert len(itens_depois) >= 5  # 4 despesas pendentes em conta + 2 faturas abertas
    assert "Mostrar menos" in " | ".join(_extrair_textos(_encontrar_por_data(view, "analises_mobile_proximas_ver_todas")))

    # Tocar um item de Próximas Despesas seleciona a data no calendário
    _disparar_click(_encontrar_por_data(view, "analises_mobile_proxima_item_0"))
    assert view._analises_state_ref[0].dia_selecionado in (16, 18, 20, 22, 25)


# =============================================================================
# 5. TRAVA ESTRITA DAS CORES OFICIAIS DEMBASE DOS 6 POTES (core/potes.py)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_cores_oficiais_6_potes_travadas_em_core_potes(monkeypatch, is_dark):
    _mock_db(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=390.0, is_dark=is_dark, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    _disparar_click(_encontrar_por_data(view, "analises_mobile_tab_graficos"))
    card_potes = _encontrar_por_data(view, "analises_card_seis_potes")
    assert card_potes is not None

    # Verifica os 6 potes: nome oficial + cor oficial em AMBOS dot e progress bar
    for pos, (nome_esp, cor_esp) in _OFFICIAL_POTES_BY_POS.items():
        item = _encontrar_por_data(card_potes, f"analises_pote_item_{pos}")
        dot = _encontrar_por_data(card_potes, f"analises_pote_dot_{pos}")
        bar = _encontrar_por_data(card_potes, f"analises_pote_bar_{pos}")
        assert item is not None, f"Pote pos={pos} ({nome_esp}) ausente"
        assert dot is not None and str(dot.bgcolor).upper() == cor_esp, (
            f"Dot do pote {pos} ({nome_esp}) deve ser {cor_esp}, obtido {getattr(dot, 'bgcolor', None)}"
        )
        assert bar is not None and str(bar.bgcolor).upper() == cor_esp, (
            f"Barra do pote {pos} ({nome_esp}) deve ser {cor_esp}, obtido {getattr(bar, 'bgcolor', None)}"
        )
        assert nome_esp in " | ".join(_extrair_textos(item))

    # Marcador vertical "| Hoje" com alto contraste Dark (#FFFFFF) / Light (#0F172A)
    markers = _encontrar_todos_por_data(card_potes, "analises_pote_hoje_marker")
    assert len(markers) == 6
    cor_marker_esp = "#FFFFFF" if is_dark else "#0F172A"
    assert all(str(m.bgcolor).upper() == cor_marker_esp for m in markers)


# =============================================================================
# 6. TOKENS STITCH LIGHT MODE, TEXTO BRANCO EM PÍLULA VERDE SÓLIDA & LOGO OFICIAL
# =============================================================================

def test_light_mode_tokens_stitch_texto_branco_pilulas_verdes_e_logo_oficial(monkeypatch):
    _mock_db(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=390.0, is_dark=False, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    # Paletas oficiais Light Mode nos módulos
    pal_cal = amc._obter_paleta_mobile(False)
    pal_graf = amg._paleta_graficos_mobile(False)
    for pal in (pal_cal, pal_graf):
        assert pal["bg"].upper() == "#F4F6F9"
        assert pal["surface"].upper() == "#FFFFFF"
        assert pal["outline"].upper() == "#E5E7EB"
        assert pal["track_inactive"].upper() == "#E2E8F0"
        assert pal["text_primary"].upper() == "#0F172A"

    assert pal_cal["surface_subtle"].upper() == "#F8FAFC"
    assert pal_cal["primary_solid_bg"].upper() in ("#047857", "#059669")
    assert pal_cal["on_primary_solid"].upper() == "#FFFFFF"
    assert pal_cal["tab_active_bg"].upper() == "#ECFDF5"
    assert pal_cal["tab_active_border"].upper() == "#059669"
    assert pal_cal["tab_active_fg"].upper() == "#047857"
    assert pal_graf["primary"].upper() in ("#047857", "#059669")
    assert pal_graf["on_primary"].upper() == "#FFFFFF"
    assert pal_graf["hoje_marker"].upper() == "#0F172A"

    # Logo oficial DemBase na Top Bar Mobile (ft.Image oficial, sem ícone genérico)
    logo = _encontrar_por_data(view, "mobile_topbar_logo")
    assert logo is not None
    imgs = [c for c in _percorrer(logo) if isinstance(c, ft.Image)]
    assert len(imgs) >= 1 and "icon" in str(imgs[0].src).lower()

    # Pílula ativa [Movimento] no Hero Light Mode: fundo verde sólido + texto #FFFFFF
    btn_mov = _encontrar_por_data(view, "analises_mobile_modo_isolado")
    assert str(btn_mov.bgcolor).upper() in ("#047857", "#059669")
    assert str(btn_mov.content.color).upper() == "#FFFFFF"

    # Pílula ativa [Fluxo] no Calendário Light Mode: fundo verde sólido + texto #FFFFFF
    btn_fluxo = _encontrar_por_data(view, "analises_cal_modo_fluxo")
    assert str(btn_fluxo.bgcolor).upper() in ("#047857", "#059669")
    txts_fluxo = [c for c in _percorrer(btn_fluxo) if isinstance(c, ft.Text)]
    assert txts_fluxo and str(txts_fluxo[0].color).upper() == "#FFFFFF"

    # Aba ativa [Calendário]: #ECFDF5 bg, #059669 border, #047857 fg
    tab_cal = _encontrar_por_data(view, "analises_mobile_tab_calendario")
    assert str(tab_cal.bgcolor).upper() == "#ECFDF5"
    assert str(tab_cal.border.top.color).upper() == "#059669"

    # Aba Gráficos Light Mode: [Despesas] e [Categorias] ativos com texto #FFFFFF sobre verde sólido
    _disparar_click(_encontrar_por_data(view, "analises_mobile_tab_graficos"))
    btn_desp = _encontrar_por_data(view, "analises_cat_tipo_despesas")
    btn_cats = _encontrar_por_data(view, "analises_cat_modo_categorias")
    assert str(btn_desp.bgcolor).upper() in ("#047857", "#059669")
    assert str(btn_desp.content.color).upper() == "#FFFFFF"
    assert str(btn_cats.bgcolor).upper() in ("#047857", "#059669")
    assert str(btn_cats.content.color).upper() == "#FFFFFF"


# =============================================================================
# 7. PRIVACIDADE (`R$ •••`), `ScrollMode.HIDDEN` E `padding.bottom >= 104`
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_privacidade_scroll_hidden_e_padding_bottom_ambas_abas(monkeypatch, is_dark):
    _mock_db(monkeypatch, hoje_fixo=date(2026, 12, 16))
    page = _FakePage(width=390.0, is_dark=is_dark, route="/analises")
    _set_mes(page, 2026, 12)
    view = cal_view.criar_view_analises(page)

    # 1) Coluna principal rolável usa ScrollMode.HIDDEN
    scroll_cols = [
        c for c in _percorrer(view)
        if isinstance(c, ft.Column) and getattr(c, "scroll", None) is not None
    ]
    assert len(scroll_cols) >= 1
    assert scroll_cols[0].scroll == ft.ScrollMode.HIDDEN

    # 2) padding.bottom >= 104 em ambas as abas + mobile_bottom_nav_spacer >= 104
    body_pad = _encontrar_por_data(view, "analises_mobile_body_padding")
    assert body_pad is not None
    assert body_pad.padding.bottom >= 104
    spacer = _encontrar_por_data(view, "mobile_bottom_nav_spacer")
    assert spacer is not None and spacer.height >= 104

    # 3) Ativa modo privacidade -> mascara Hero, Dia Selecionado, Blindagem e Próximas
    _disparar_click(_encontrar_por_data(view, "mobile_btn_privacidade"))
    assert "R$ •••" in _encontrar_por_data(view, "analises_mobile_hero_valor").value
    assert "R$ •••" in _encontrar_por_data(view, "analises_mobile_hero_entradas").value
    assert "R$ •••" in _encontrar_por_data(view, "analises_mobile_hero_saidas").value
    assert "R$ •••" in _encontrar_por_data(view, "analises_mobile_hero_guardado").value
    assert "R$ •••" in _encontrar_por_data(view, "analises_mobile_selected_day_saldo").value
    assert "R$ •••" in _encontrar_por_data(view, "analises_blindagem_teto").value
    assert "R$ •••" in _encontrar_por_data(view, "analises_blindagem_sobra_falsa").value
    # Faixa comparativa também mascarada
    faixa_txts = " | ".join(_extrair_textos(_encontrar_por_data(view, "analises_cal_faixa_comparativa")))
    assert "R$ •••" in faixa_txts

    # 4) Troca para Aba Gráficos mantendo privacidade + padding.bottom >= 104
    _disparar_click(_encontrar_por_data(view, "analises_mobile_tab_graficos"))
    body_pad_graf = _encontrar_por_data(view, "analises_mobile_body_padding")
    assert body_pad_graf is not None and body_pad_graf.padding.bottom >= 104
    graf_txts = " | ".join(_extrair_textos(view))
    assert "R$ •••" in graf_txts
    assert "R$ 1.200,00" not in graf_txts
    _auditar_anti_gray_box_estrito(view, f"mobile_priv_graf[dark={is_dark}]")


# =============================================================================
# 8. ZERO REGRESSÃO: DESKTOP ANÁLISES, SIDEBAR (7 ITENS) E BOTTOM NAV (5 SLOTS)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_zero_regressao_desktop_sidebar_7_itens_e_bottom_nav_5_slots(monkeypatch, is_dark):
    _mock_db(monkeypatch, hoje_fixo=date(2026, 12, 16))

    # 1) Desktop Sidebar: exatamente 7 itens oficiais com "Análises"
    assert len(shell_view._NAV_ITEMS) == 7
    labels_nav = [i["label"] for i in shell_view._NAV_ITEMS]
    assert labels_nav == [
        "Início",
        "Contas & Cartões",
        "DemBoxes",
        "Investimentos",
        "Plano de Ondas",
        "Análises",
        "Relatórios",
    ]

    # 2) Análises Desktop (>= 1024px) intacta
    page_desk = _FakePage(width=1280.0, height=840.0, is_dark=is_dark, route="/analises")
    _set_mes(page_desk, 2026, 12)
    view_desk = cal_view.criar_view_analises(page_desk)
    assert view_desk.bottom_appbar is None
    assert _encontrar_por_data(view_desk, "analises_desktop_root") is not None
    assert _encontrar_por_data(view_desk, "analises_control_bar") is not None
    assert _encontrar_por_data(view_desk, "analises_main_grid") is not None
    assert _encontrar_por_data(view_desk, "analises_card_calendario") is not None
    assert _encontrar_por_data(view_desk, "analises_card_raio_x_categorias") is not None
    assert _encontrar_por_data(view_desk, "analises_card_raio_x_credito") is not None
    assert _encontrar_por_data(view_desk, "analises_card_seis_potes") is not None
    assert _encontrar_por_data(view_desk, "analises_mobile_tabs") is None
    _auditar_anti_gray_box_estrito(view_desk, f"desktop_analises[dark={is_dark}]")

    # 3) Mobile Bottom Nav: 5 slots com `Análises` ativa em verde esmeralda
    page_mob = _FakePage(width=390.0, height=844.0, is_dark=is_dark, route="/analises")
    _set_mes(page_mob, 2026, 12)
    view_mob = cal_view.criar_view_analises(page_mob)
    assert view_mob.bottom_appbar is not None
    row_nav = view_mob.bottom_appbar.content
    assert isinstance(row_nav, ft.Row) and len(row_nav.controls) == 5

    tab_an = _encontrar_por_data(view_mob.bottom_appbar, "bottom_tab_análises")
    assert tab_an is not None
    tk = T.obter_tokens_tema("dark" if is_dark else "light")
    icones_an = [c for c in _percorrer(tab_an) if isinstance(c, ft.Icon)]
    assert len(icones_an) == 1
    assert str(icones_an[0].color).upper() == str(tk["PRIMARY"]).upper()


# =============================================================================
# 9. HELPERS PUROS ENGINE MOBILE & AUDITORIA AST ANTI-GRAY-BOX NOS MÓDULOS NOVOS
# =============================================================================

def test_helpers_engine_faixa_comparativa_e_blindagem_edge_cases():
    # Sem comparação -> None
    assert construir_faixa_comparativa_dia_mobile(None, "Nov") is None
    assert construir_faixa_comparativa_dia_mobile({"valor_comp": None}, "Nov") is None
    assert construir_faixa_comparativa_dia_mobile({"valor_comp": 100.0}, None) is None

    # Diferença positiva, negativa, zero e privacidade
    f_pos = construir_faixa_comparativa_dia_mobile(
        {"data_atual": "2026-12-16", "valor_atual": 1200.0, "valor_comp": 900.0, "diferenca": 300.0},
        "Nov",
    )
    assert f_pos["sentimento"] == "positivo" and "▲" in f_pos["badge_texto"]
    assert "Até 16/12:" in f_pos["texto_esquerda"] and "Nov:" in f_pos["texto_esquerda"]

    f_priv = construir_faixa_comparativa_dia_mobile(
        {"data_atual": "2026-12-16", "valor_atual": 1200.0, "valor_comp": 900.0, "diferenca": 300.0},
        "Nov",
        privacidade=True,
    )
    assert "R$ ••••" in f_priv["texto_esquerda"] and "R$ ••••" in f_priv["badge_texto"]

    # Blindagem segura em None / {}
    b_vazia = resumir_blindagem_mobile(None)
    assert b_vazia["tem_armadilha"] is False
    assert b_vazia["badge_texto"] == "Fluxo Blindado"
    assert b_vazia["teto_seguro"] == 0.0
    assert b_vazia["janelas"] == []


def test_auditoria_ast_modulos_mobile_sem_hex8_nem_with_opacity_em_gradientes():
    raiz_widgets = pathlib.Path(__file__).resolve().parents[1] / "views" / "widgets"
    for fname in ("analises_mobile_calendario.py", "analises_mobile_graficos.py"):
        src = (raiz_widgets / fname).read_text(encoding="utf-8")
        # Zero #RRGGBBAA literal
        assert not re.search(r"#[0-9a-fA-F]{8}\b", src), f"Hex-8 encontrado em {fname}"
        # Zero ft.Colors.with_opacity legado
        assert "with_opacity" not in src, f"with_opacity proibido encontrado em {fname}"
        # AST válido e sem expand=0 literal
        tree = ast.parse(src, filename=fname)
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "expand":
                if isinstance(node.value, ast.Constant) and isinstance(node.value.value, (int, float)) and not isinstance(node.value.value, bool):
                    assert isinstance(node.value.value, int) and node.value.value >= 1, (
                        f"expand={node.value.value!r} proibido em {fname}:{node.lineno}"
                    )
