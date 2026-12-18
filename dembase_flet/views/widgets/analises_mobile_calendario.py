"""
=============================================================================
DemBase v3 — views/widgets/analises_mobile_calendario.py  (Flet 1.0.1)
Componentes visuais Mobile da tela unificada `Análises` (Dark & Light Mode),
fidelidade Stitch e blindagem total Anti-Gray-Box:
  1. `construir_hero_saldo_mobile`: Card Hero `Saldo do Mês` compartilhado
     entre as abas (`build_kpi_subtle_gradient` 100% opaco, toggle
     `[Movimento | Com Saldo]`, valor principal, pílula `% comprometido`,
     pílula `⇄ vs Mês`, barra degradê clamped `[0.0, 1.0]`, base 3 colunas).
  2. `construir_tabs_mobile_analises`: Controle segmentado 2 abas 50%/50%
     (`Calendário` | `Gráficos`).
  3. `construir_aba_calendario_mobile`: Aba 1 (`Calendário`) contendo:
     - Card `Calendário Financeiro` (`Fluxo | Calor | Curva`, 4 filtros em
       linha única, faixa comparativa condicional de 1 linha, grade 7 colunas
       ou curva acumulada com altura finita, rodapé 3 métricas).
     - Card `Dia Selecionado` (data formatada, `+ Lançar` na data, faixa
       resumo, lista com divisórias 1px e link `Ver nos Relatórios ›`).
     - Card compacto `Blindagem de Fluxo de Caixa` (`build_kpi_subtle_gradient`
       âmbar 100% opaco, `Ver janelas ⌄` expansível, badge gargalo, 2 colunas
       `Teto Seguro p/ Gastar` e `Sobra Falsa`).
     - Card compacto `Próximas Despesas` (`Ver todas ›`, lista com divisórias
       1px e toque para selecionar o dia no calendário).

Regras Flet 1.0.1 Anti-Gray-Box garantidas:
  - ZERO `expand` dentro de `wrap=True` ou ancestrais com `scroll`.
  - ZERO `expand=0`, negativo ou `float`.
  - ZERO `Container(alignment=...)` sem `width` explícito em pílulas/badges.
  - ZERO `None` dentro de `controls=[...]`.
  - ZERO `cv.Canvas` nos modos `Fluxo` e `Calor`.
  - Gradientes 100% opacos (`#RRGGBB`) via `core.theme.build_kpi_subtle_gradient`.
=============================================================================
"""
from __future__ import annotations

from datetime import date, datetime
import math
from typing import Any, Callable

import flet as ft

from core import theme as T
from core.theme import borda, build_kpi_subtle_gradient, pad
from core.constants import formatar_moeda
from core.calendario_mobile_logic import (
    DIAS_SEMANA_CURTOS,
    FILTROS_ORDEM,
    PRIVACY_MASK_COMPACT,
    build_month_grid,
    format_selected_day_header,
    get_heatmap_cell_style,
)
from views.widgets.analises_charts import (
    MASCARA_PRIVACIDADE,
    construir_grafico_curva_comparativa,
)


_FILTROS_ROTULOS: dict[str, str] = {
    "entradas": "Entradas",
    "saidas": "Saídas",
    "investimentos": "Invest.",
    "cofrinhos": "Cofrinhos",
}

_MODOS_CAL_SPEC: tuple[tuple[str, str], ...] = (
    ("fluxo", "Fluxo"),
    ("calor", "Calor"),
    ("curva", "Curva"),
)


# =============================================================================
# UTILITÁRIOS SEGUROS (ZERO DIVISION / FINITE / PRIVACIDADE)
# =============================================================================
def _num(val: Any, default: float = 0.0) -> float:
    try:
        v = float(val if val is not None else default)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _clamp01(val: Any) -> float:
    return max(0.0, min(1.0, _num(val, 0.0)))


def _fmt_moeda(
    valor: Any,
    privacy_hidden: bool = False,
    *,
    com_sinal: bool = False,
) -> str:
    if privacy_hidden:
        return MASCARA_PRIVACIDADE
    v = round(_num(valor, 0.0), 2)
    if v < -0.005:
        return f"-{formatar_moeda(abs(v))}"
    if com_sinal and v > 0.005:
        return f"+{formatar_moeda(v)}"
    return formatar_moeda(abs(v))


def _normalizar_modo_saldo(modo: str | None) -> str:
    m = str(modo or "isolado").strip().lower()
    return "com_saldo" if m == "com_saldo" else "isolado"


def _normalizar_modo_cal(modo: str | None) -> str:
    m = str(modo or "fluxo").strip().lower()
    if m in ("calor", "mapa_calor"):
        return "calor"
    if m in ("curva", "curva_comparativa"):
        return "curva"
    return "fluxo"


def _attr_or_key(obj: Any, name: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _obter_paleta_mobile(is_dark: bool) -> dict[str, Any]:
    """Paleta oficial Mobile Análises (paridade estrita Stitch Dark & Light)."""
    if is_dark:
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "surface": "#141B26",
            "surface_subtle": "#0F1622",
            "surface_strip": "#0F1622",
            "surface_alt": "#1C2534",
            "seg_bg": "#0B0F17",
            "cell_bg": "#192130",
            "cell_out_bg": T.cor_com_opacidade("#192130", 0.45),
            "track_inactive": "#1C2534",
            "outline": "#222D3D",
            "outline_variant": "#2E3B4E",
            "text_primary": "#F3F4F6",
            "text_muted": "#9CA3AF",
            "text_secondary": "#9CA3AF",
            "primary": "#10B981",
            "primary_solid_bg": "#10B981",
            "on_primary_solid": "#052E1E",
            "primary_text": "#10B981",
            "primary_container": "#0E2923",
            "on_primary_container": "#34D399",
            "primary_border_soft": T.cor_com_opacidade("#10B981", 0.30),
            "tab_active_bg": T.cor_com_opacidade("#10B981", 0.16),
            "tab_active_border": T.cor_com_opacidade("#10B981", 0.50),
            "tab_active_fg": "#10B981",
            "secondary": "#F59E0B",
            "secondary_text": "#F59E0B",
            "secondary_container": "#2A1F0D",
            "on_secondary_container": "#FBBF24",
            "secondary_border": T.cor_com_opacidade("#F59E0B", 0.30),
            "due_cell_bg": "#192130",
            "due_cell_border": T.cor_com_opacidade("#F59E0B", 0.50),
            "due_day_text": "#F59E0B",
            "error": "#EF4444",
            "error_soft": "#F87171",
            "error_text": "#F87171",
            "error_container": "#2B1418",
            "on_error_container": "#F87171",
            "error_border": T.cor_com_opacidade("#EF4444", 0.30),
            "cyan_pill_bg": T.cor_com_opacidade("#06B6D4", 0.14),
            "cyan_pill_border": T.cor_com_opacidade("#22D3EE", 0.35),
            "cyan_pill_fg": "#22D3EE",
            "sky": "#38BDF8",
            "guardado_fg": "#A78BFA",
            "bar_grad_colors": ["#10B981", "#F59E0B", "#F87171"],
            "selected_cell_bg": T.cor_com_opacidade("#10B981", 0.14),
            "selected_cell_border": "#10B981",
            "selected_day_text": "#10B981",
            "today_cell_bg": T.cor_com_opacidade("#10B981", 0.08),
            "today_cell_border": T.cor_com_opacidade("#10B981", 0.70),
            "cell_border_default": None,
            "strip_border": None,
            "card_shadow": None,
            "chips": {
                "entradas": {
                    "bg": T.cor_com_opacidade("#10B981", 0.12),
                    "fg": "#34D399",
                    "dot": "#10B981",
                    "border": None,
                },
                "saidas": {
                    "bg": T.cor_com_opacidade("#F87171", 0.12),
                    "fg": "#FCA5A5",
                    "dot": "#EF4444",
                    "border": None,
                },
                "investimentos": {
                    "bg": T.cor_com_opacidade("#6366F1", 0.12),
                    "fg": "#A5B4FC",
                    "dot": "#6366F1",
                    "border": None,
                },
                "cofrinhos": {
                    "bg": T.cor_com_opacidade("#EC4899", 0.12),
                    "fg": "#F9A8D4",
                    "dot": "#EC4899",
                    "border": None,
                },
            },
            "cell_value_colors": {
                "entradas": "#10B981",
                "saidas": "#F87171",
                "saidas_selected": "#FCA5A5",
                "investimentos": "#A5B4FC",
                "cofrinhos": "#F472B6",
            },
            "dot_colors": {
                "entradas": "#10B981",
                "saidas": "#EF4444",
                "investimentos": "#6366F1",
                "cofrinhos": "#EC4899",
            },
            "item_styles": {
                "fatura": {
                    "bg": "#2A1F0D",
                    "fg": "#F59E0B",
                    "val_fg": "#F87171",
                    "icon": ft.Icons.CREDIT_CARD_ROUNDED,
                },
                "saida": {
                    "bg": "#2B1418",
                    "fg": "#F87171",
                    "val_fg": "#F87171",
                    "icon": ft.Icons.ARROW_DOWNWARD_ROUNDED,
                },
                "cofrinho": {
                    "bg": T.cor_com_opacidade("#EC4899", 0.16),
                    "fg": "#F472B6",
                    "val_fg": "#F472B6",
                    "icon": ft.Icons.SAVINGS_ROUNDED,
                },
                "investimento": {
                    "bg": T.cor_com_opacidade("#6366F1", 0.16),
                    "fg": "#A5B4FC",
                    "val_fg": "#A5B4FC",
                    "icon": ft.Icons.TRENDING_UP_ROUNDED,
                },
                "entrada": {
                    "bg": "#0E2923",
                    "fg": "#10B981",
                    "val_fg": "#10B981",
                    "icon": ft.Icons.ARROW_UPWARD_ROUNDED,
                },
            },
        }

    return {
        "is_dark": False,
        "bg": "#F4F6F9",
        "surface": "#FFFFFF",
        "surface_subtle": "#F8FAFC",
        "surface_strip": "#F8FAFC",
        "surface_alt": "#F1F5F9",
        "seg_bg": "#F8FAFC",
        "cell_bg": "#F8FAFC",
        "cell_out_bg": "#F1F5F9",
        "track_inactive": "#E2E8F0",
        "outline": "#E5E7EB",
        "outline_variant": "#CBD5E1",
        "text_primary": "#0F172A",
        "text_muted": "#475569",
        "text_secondary": "#64748B",
        "primary": "#059669",
        "primary_solid_bg": "#047857",
        "on_primary_solid": "#FFFFFF",
        "primary_text": "#047857",
        "primary_container": "#ECFDF5",
        "on_primary_container": "#047857",
        "primary_border_soft": "#A7F3D0",
        "tab_active_bg": "#ECFDF5",
        "tab_active_border": "#059669",
        "tab_active_fg": "#047857",
        "secondary": "#D97706",
        "secondary_text": "#B45309",
        "secondary_container": "#FEF3C7",
        "on_secondary_container": "#B45309",
        "secondary_border": "#FDE68A",
        "due_cell_bg": "#FFFBEB",
        "due_cell_border": "#FCD34D",
        "due_day_text": "#B45309",
        "error": "#DC2626",
        "error_soft": "#DC2626",
        "error_text": "#DC2626",
        "error_container": "#FEF2F2",
        "on_error_container": "#B91C1C",
        "error_border": "#FECACA",
        "cyan_pill_bg": "#ECFEFF",
        "cyan_pill_border": "#A5F3FC",
        "cyan_pill_fg": "#0E7490",
        "sky": "#0369A1",
        "guardado_fg": "#6D28D9",
        "bar_grad_colors": ["#047857", "#D97706", "#DC2626"],
        "selected_cell_bg": "#ECFDF5",
        "selected_cell_border": "#047857",
        "selected_day_text": "#047857",
        "today_cell_bg": "#ECFDF5",
        "today_cell_border": "#059669",
        "cell_border_default": borda(1, "#E5E7EB"),
        "strip_border": borda(1, "#E5E7EB"),
        "card_shadow": T.card_shadow(False),
        "chips": {
            "entradas": {
                "bg": "#ECFDF5",
                "fg": "#047857",
                "dot": "#047857",
                "border": borda(1, "#A7F3D0"),
            },
            "saidas": {
                "bg": "#FEF2F2",
                "fg": "#B91C1C",
                "dot": "#DC2626",
                "border": borda(1, "#FECACA"),
            },
            "investimentos": {
                "bg": "#EEF2FF",
                "fg": "#4338CA",
                "dot": "#4F46E5",
                "border": borda(1, "#C7D2FE"),
            },
            "cofrinhos": {
                "bg": "#FDF2F8",
                "fg": "#BE185D",
                "dot": "#DB2777",
                "border": borda(1, "#FBCFE8"),
            },
        },
        "cell_value_colors": {
            "entradas": "#047857",
            "saidas": "#DC2626",
            "saidas_selected": "#DC2626",
            "investimentos": "#4338CA",
            "cofrinhos": "#BE185D",
        },
        "dot_colors": {
            "entradas": "#047857",
            "saidas": "#DC2626",
            "investimentos": "#4F46E5",
            "cofrinhos": "#DB2777",
        },
        "item_styles": {
            "fatura": {
                "bg": "#FEF3C7",
                "fg": "#D97706",
                "val_fg": "#DC2626",
                "icon": ft.Icons.CREDIT_CARD_ROUNDED,
            },
            "saida": {
                "bg": "#FEF2F2",
                "fg": "#DC2626",
                "val_fg": "#DC2626",
                "icon": ft.Icons.ARROW_DOWNWARD_ROUNDED,
            },
            "cofrinho": {
                "bg": "#FDF2F8",
                "fg": "#DB2777",
                "val_fg": "#BE185D",
                "icon": ft.Icons.SAVINGS_ROUNDED,
            },
            "investimento": {
                "bg": "#EEF2FF",
                "fg": "#4F46E5",
                "val_fg": "#4338CA",
                "icon": ft.Icons.TRENDING_UP_ROUNDED,
            },
            "entrada": {
                "bg": "#ECFDF5",
                "fg": "#047857",
                "val_fg": "#047857",
                "icon": ft.Icons.ARROW_UPWARD_ROUNDED,
            },
        },
    }


def _construir_pilula_comparacao(
    rotulo_comp_abrev: str | None,
    *,
    data_id: str,
    pal: dict[str, Any],
    on_click: Callable[[], None] | None = None,
) -> ft.Container:
    """Pílula cyan clicável `⇄ vs Nov` (ou `⇄ Comparar`), sem alignment solto."""
    txt = f"⇄ vs {rotulo_comp_abrev}" if rotulo_comp_abrev else "⇄ Comparar"
    return ft.Container(
        data=data_id,
        padding=pad(h=10, v=3),
        border_radius=999,
        bgcolor=pal["cyan_pill_bg"],
        border=borda(1, pal["cyan_pill_border"]),
        ink=callable(on_click),
        on_click=(lambda _: on_click()) if callable(on_click) else None,
        content=ft.Text(
            txt,
            size=11,
            weight=ft.FontWeight.W_600,
            color=pal["cyan_pill_fg"],
            max_lines=1,
        ),
    )


def _construir_barra_comprometimento(
    ratio_raw: float,
    pal: dict[str, Any],
) -> ft.Container:
    """
    Barra horizontal fina (6px) com degradê verde -> âmbar -> coral,
    estritamente clamped em [0.0, 1.0] e ZERO `expand=0` (Anti-Gray-Box).
    """
    ratio = _clamp01(ratio_raw)
    filled_w = int(round(ratio * 1000))
    rest_w = 1000 - filled_w

    segs: list[ft.Control] = []
    if filled_w >= 1:
        segs.append(
            ft.Container(
                data="analises_mobile_hero_progress_fill",
                expand=filled_w,
                height=6,
                border_radius=999,
                gradient=ft.LinearGradient(
                    begin=ft.Alignment(-1, 0),
                    end=ft.Alignment(1, 0),
                    colors=pal["bar_grad_colors"],
                    stops=[0.0, 0.58, 1.0],
                ),
            )
        )
    if rest_w >= 1:
        segs.append(
            ft.Container(
                data="analises_mobile_hero_progress_rest",
                expand=rest_w,
                height=6,
            )
        )

    bar = ft.Container(
        data="analises_mobile_hero_progress",
        height=6,
        border_radius=999,
        bgcolor=pal["track_inactive"],
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Row(spacing=0, controls=segs),
    )
    bar._progress_ratio = ratio
    return bar


# =============================================================================
# 1. CARD HERO COMPARTILHADO — "SALDO DO MÊS"
# =============================================================================
def construir_hero_saldo_mobile(
    *,
    saldo_mes: float,
    entradas: float,
    saidas: float,
    guardado: float,
    comprometimento_pct: float,
    modo_saldo: str = "isolado",
    rotulo_comp_abrev: str | None = None,
    on_modo_saldo_change: Callable[[str], None] | None = None,
    on_abrir_comparacao: Callable[[], None] | None = None,
    is_dark: bool = True,
    privacy_hidden: bool = False,
) -> ft.Container:
    """
    Card Hero compartilhado `Saldo do Mês`:
      - Gradiente vertical ultra-suave 100% opaco via `build_kpi_subtle_gradient`.
      - Toggle compacto `[Movimento] | [Com Saldo]` (texto branco sobre verde
        sólido no Light Mode).
      - Valor principal com cor semântica (verde >= 0, coral < 0) e privacidade.
      - Linha de pílulas `<X>% comprometido` + `⇄ vs Mês`.
      - Barra fina degradê clamped `[0.0, 1.0]`.
      - Base 3 colunas: `↑ Entradas` | `↓ Saídas` | `★ Guardado`.
    """
    pal = _obter_paleta_mobile(is_dark)
    modo_norm = _normalizar_modo_saldo(modo_saldo)
    eh_isolado = modo_norm != "com_saldo"

    saldo_val = _num(saldo_mes, 0.0)
    entradas_val = max(0.0, _num(entradas, 0.0))
    saidas_val = max(0.0, _num(saidas, 0.0))
    guardado_val = max(0.0, _num(guardado, 0.0))
    pct_c = max(0.0, _num(comprometimento_pct, 0.0))

    def _btn_modo(chave: str, rotulo: str, ativo: bool) -> ft.Container:
        return ft.Container(
            data=f"analises_mobile_modo_{chave}",
            padding=pad(h=10, v=4),
            border_radius=999,
            bgcolor=pal["primary_solid_bg"] if ativo else ft.Colors.TRANSPARENT,
            ink=callable(on_modo_saldo_change),
            on_click=(
                (lambda _, m=chave: on_modo_saldo_change(m))
                if callable(on_modo_saldo_change)
                else None
            ),
            content=ft.Text(
                rotulo,
                size=11,
                weight=ft.FontWeight.W_600,
                color=pal["on_primary_solid"] if ativo else pal["text_secondary"],
                max_lines=1,
            ),
        )

    toggle_modo = ft.Container(
        data="analises_mobile_saldo_toggle",
        padding=pad(all_=2),
        border_radius=999,
        bgcolor=pal["seg_bg"],
        border=borda(1, pal["outline"]),
        content=ft.Row(
            spacing=0,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                _btn_modo("isolado", "Movimento", eh_isolado),
                _btn_modo("com_saldo", "Com Saldo", not eh_isolado),
            ],
        ),
    )

    row_topo = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Text(
                "Saldo do Mês",
                size=12,
                weight=ft.FontWeight.W_500,
                color=pal["text_secondary"],
                max_lines=1,
            ),
            toggle_modo,
        ],
    )

    cor_saldo = pal["primary_text"] if saldo_val >= -0.005 else pal["error_text"]
    txt_saldo = ft.Text(
        _fmt_moeda(saldo_val, privacy_hidden, com_sinal=True),
        data="analises_mobile_hero_valor",
        size=30,
        weight=ft.FontWeight.W_700,
        color=cor_saldo,
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )

    if pct_c <= 70.0:
        comp_bg = pal["primary_container"]
        comp_bd = pal["primary_border_soft"]
        comp_fg = pal["on_primary_container"]
    elif pct_c <= 90.0:
        comp_bg = pal["secondary_container"]
        comp_bd = pal["secondary_border"]
        comp_fg = pal["secondary_text"]
    else:
        comp_bg = pal["error_container"]
        comp_bd = pal["error_border"]
        comp_fg = pal["on_error_container"]

    pilula_comp = ft.Container(
        data="analises_mobile_hero_comprometido",
        padding=pad(h=10, v=3),
        border_radius=999,
        bgcolor=comp_bg,
        border=borda(1, comp_bd),
        content=ft.Text(
            "•••% comprometido" if privacy_hidden else f"{int(round(pct_c))}% comprometido",
            size=11,
            weight=ft.FontWeight.W_600,
            color=comp_fg,
            max_lines=1,
        ),
    )

    pilula_vs = _construir_pilula_comparacao(
        rotulo_comp_abrev,
        data_id="analises_mobile_btn_comparar",
        pal=pal,
        on_click=on_abrir_comparacao,
    )

    row_badges = ft.Row(
        spacing=6,
        run_spacing=6,
        wrap=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[pilula_comp, pilula_vs],
    )

    barra_comp = _construir_barra_comprometimento(pct_c / 100.0, pal)

    def _col_metrica(
        rotulo: str,
        valor: float,
        cor_val: str,
        data_id: str,
        pad_cfg: ft.Padding,
    ) -> ft.Container:
        return ft.Container(
            expand=1,
            padding=pad_cfg,
            content=ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(
                        rotulo,
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=pal["text_secondary"],
                        max_lines=1,
                    ),
                    ft.Text(
                        _fmt_moeda(valor, privacy_hidden, com_sinal=False),
                        data=data_id,
                        size=13.5,
                        weight=ft.FontWeight.W_600,
                        color=cor_val,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    base_3_cols = ft.Container(
        padding=pad(top=2),
        content=ft.Row(
            spacing=0,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                _col_metrica(
                    "↑ Entradas",
                    entradas_val,
                    pal["primary_text"],
                    "analises_mobile_hero_entradas",
                    pad(right=8),
                ),
                ft.Container(width=1, height=34, bgcolor=pal["outline"]),
                _col_metrica(
                    "↓ Saídas",
                    saidas_val,
                    pal["error_text"],
                    "analises_mobile_hero_saidas",
                    pad(h=8),
                ),
                ft.Container(width=1, height=34, bgcolor=pal["outline"]),
                _col_metrica(
                    "★ Guardado",
                    guardado_val,
                    pal["guardado_fg"],
                    "analises_mobile_hero_guardado",
                    pad(left=8),
                ),
            ],
        ),
    )

    return ft.Container(
        data="analises_mobile_hero",
        bgcolor=pal["surface"],
        gradient=build_kpi_subtle_gradient("#10B981" if is_dark else "#059669", is_dark),
        border_radius=18,
        padding=pad(all_=14),
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=11,
            tight=True,
            controls=[
                row_topo,
                ft.Column(
                    spacing=6,
                    tight=True,
                    controls=[txt_saldo, row_badges],
                ),
                barra_comp,
                base_3_cols,
            ],
        ),
    )


# =============================================================================
# 2. SELETOR PRINCIPAL EM 2 ABAS (50% / 50% — CALENDÁRIO | GRÁFICOS)
# =============================================================================
def construir_tabs_mobile_analises(
    aba_ativa: str,
    *,
    on_change: Callable[[str], None] | None = None,
    is_dark: bool = True,
) -> ft.Container:
    """Controle segmentado 2 abas full-width: `Calendário` (padrão) | `Gráficos`."""
    pal = _obter_paleta_mobile(is_dark)
    eh_cal = str(aba_ativa or "calendario").strip().lower() != "graficos"

    def _tab(tid: str, rotulo: str, icone: Any, ativo: bool) -> ft.Container:
        cor_fg = pal["tab_active_fg"] if ativo else pal["text_secondary"]
        return ft.Container(
            data=f"analises_mobile_tab_{tid}",
            expand=1,
            padding=pad(h=10, v=9),
            border_radius=10,
            bgcolor=pal["tab_active_bg"] if ativo else ft.Colors.TRANSPARENT,
            border=borda(1, pal["tab_active_border"]) if ativo else None,
            ink=callable(on_change),
            on_click=(lambda _, _t=tid: on_change(_t)) if callable(on_change) else None,
            content=ft.Row(
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Icon(icone, size=16, color=cor_fg),
                    ft.Text(
                        rotulo,
                        size=12.5,
                        weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                        color=cor_fg,
                        max_lines=1,
                    ),
                ],
            ),
        )

    return ft.Container(
        data="analises_mobile_tabs",
        padding=pad(all_=4),
        border_radius=14,
        bgcolor=pal["surface"],
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        content=ft.Row(
            spacing=4,
            controls=[
                _tab("calendario", "Calendário", ft.Icons.CALENDAR_MONTH_ROUNDED, eh_cal),
                _tab("graficos", "Gráficos", ft.Icons.DONUT_LARGE_ROUNDED, not eh_cal),
            ],
        ),
    )


# =============================================================================
# 3. ABA 1 — CALENDÁRIO (4 CARDS EMPILHADOS)
# =============================================================================
def _construir_celula_fluxo(
    gcell: Any,
    summary: Any,
    *,
    is_selected: bool,
    is_today: bool,
    pal: dict[str, Any],
    privacy_hidden: bool,
    on_day_click: Callable[[str], None] | None,
) -> ft.Container:
    """Célula compacta de dia no modo Fluxo (altura finita 58px, zero Canvas)."""
    iso = str(_attr_or_key(gcell, "iso", ""))
    day_num = int(_attr_or_key(gcell, "day", 1))
    in_month = bool(_attr_or_key(gcell, "in_month", True))

    if not in_month:
        return ft.Container(
            data=f"analises_cal_cell_out_{iso}",
            expand=1,
            height=58,
            border_radius=10,
            bgcolor=pal["cell_out_bg"],
            padding=pad(all_=5),
            content=ft.Column(
                spacing=0,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text(
                        str(day_num),
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=pal["text_muted"],
                        max_lines=1,
                    ),
                ],
            ),
        )

    tem_fatura = bool(_attr_or_key(summary, "tem_fatura", False))
    fatura_aberta = bool(_attr_or_key(summary, "fatura_em_aberto", False))

    if is_selected:
        bg_cel = pal["selected_cell_bg"]
        bd_cel = borda(2, pal["selected_cell_border"])
        cor_dia = pal["selected_day_text"]
        peso_dia = ft.FontWeight.W_700
    elif is_today:
        bg_cel = pal["today_cell_bg"]
        bd_cel = borda(1.5, pal["today_cell_border"])
        cor_dia = pal["selected_day_text"]
        peso_dia = ft.FontWeight.W_700
    elif fatura_aberta:
        bg_cel = pal["due_cell_bg"]
        bd_cel = borda(1, pal["due_cell_border"])
        cor_dia = pal["due_day_text"]
        peso_dia = ft.FontWeight.W_600
    else:
        bg_cel = pal["cell_bg"]
        bd_cel = pal["cell_border_default"]
        cor_dia = pal["text_primary"]
        peso_dia = ft.FontWeight.W_600

    topo_dir: list[ft.Control] = []
    if is_today and not tem_fatura:
        topo_dir.append(
            ft.Container(
                width=6,
                height=6,
                border_radius=999,
                bgcolor=pal["selected_cell_border"],
            )
        )
    if tem_fatura:
        topo_dir.append(
            ft.Icon(
                ft.Icons.CREDIT_CARD_ROUNDED,
                size=11,
                color=pal["secondary"],
            )
        )

    topo_row = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=0,
        controls=[
            ft.Text(
                str(day_num),
                size=11,
                weight=peso_dia,
                color=cor_dia,
                max_lines=1,
            ),
            *(topo_dir[:1]),
        ],
    )

    col_controls: list[ft.Control] = [topo_row]

    primary_text = str(_attr_or_key(summary, "primary_text", "") or "")
    primary_type = _attr_or_key(summary, "primary_type", None)
    dot_types = tuple(_attr_or_key(summary, "dot_types", ()) or ())

    if primary_text:
        val_txt = PRIVACY_MASK_COMPACT if privacy_hidden else primary_text
        if primary_type == "saidas" and is_selected:
            val_cor = pal["cell_value_colors"]["saidas_selected"]
        else:
            val_cor = pal["cell_value_colors"].get(str(primary_type or ""), pal["text_primary"])

        base_controls: list[ft.Control] = [
            ft.Text(
                val_txt,
                size=10,
                weight=ft.FontWeight.W_600,
                color=val_cor,
                max_lines=1,
            )
        ]
        if len(dot_types) >= 2:
            dots = [
                ft.Container(
                    width=5,
                    height=5,
                    border_radius=999,
                    bgcolor=pal["dot_colors"].get(str(dt_k), pal["primary"]),
                )
                for dt_k in dot_types[:4]
            ]
            base_controls.append(ft.Row(spacing=3, tight=True, controls=dots))
        col_controls.append(ft.Column(spacing=2, tight=True, controls=base_controls))
    elif is_today:
        col_controls.append(
            ft.Text(
                "Hoje",
                size=10,
                weight=ft.FontWeight.W_600,
                color=pal["selected_day_text"],
                max_lines=1,
            )
        )

    return ft.Container(
        data=f"analises_cal_cell_{iso}",
        expand=1,
        height=58,
        border_radius=10,
        bgcolor=bg_cel,
        border=bd_cel,
        padding=pad(all_=5),
        ink=callable(on_day_click),
        on_click=(lambda _, _iso=iso: on_day_click(_iso)) if callable(on_day_click) else None,
        content=ft.Column(
            spacing=0,
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=col_controls,
        ),
    )


def _construir_celula_calor(
    gcell: Any,
    summary: Any,
    *,
    is_selected: bool,
    is_dark: bool,
    pal: dict[str, Any],
    privacy_hidden: bool,
    on_day_click: Callable[[str], None] | None,
) -> ft.Container:
    """Célula de dia no modo Calor (Heatmap AUVP Dark & Light, altura finita 58px)."""
    iso = str(_attr_or_key(gcell, "iso", ""))
    day_num = int(_attr_or_key(gcell, "day", 1))
    in_month = bool(_attr_or_key(gcell, "in_month", True))

    if not in_month:
        return ft.Container(
            data=f"analises_cal_cell_out_{iso}",
            expand=1,
            height=58,
            border_radius=10,
            bgcolor=pal["cell_out_bg"],
            padding=pad(all_=5),
            content=ft.Column(
                spacing=0,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text(
                        str(day_num),
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=pal["text_muted"],
                        max_lines=1,
                    ),
                ],
            ),
        )

    tier = int(_num(_attr_or_key(summary, "heatmap_tier", 0), 0))
    heat_style = get_heatmap_cell_style(tier, is_dark=is_dark)
    heat_text_raw = str(_attr_or_key(summary, "heatmap_text", "-") or "-")
    heat_text = PRIVACY_MASK_COMPACT if (privacy_hidden and tier > 0) else heat_text_raw
    tem_fatura = bool(_attr_or_key(summary, "tem_fatura", False))
    fatura_aberta = bool(_attr_or_key(summary, "fatura_em_aberto", False))

    if is_selected:
        bd_cel = borda(2, pal["selected_cell_border"])
    elif fatura_aberta:
        bd_cel = borda(1, pal["due_cell_border"])
    else:
        bd_cel = pal["cell_border_default"]

    cor_ic_fat = "#FFFFFF" if (tier >= 3 and not is_dark) else pal["secondary"]
    topo_controls: list[ft.Control] = [
        ft.Text(
            str(day_num),
            size=11,
            weight=ft.FontWeight.W_700 if is_selected else ft.FontWeight.W_600,
            color=heat_style["day_text"],
            max_lines=1,
        )
    ]
    if tem_fatura:
        topo_controls.append(
            ft.Icon(ft.Icons.CREDIT_CARD_ROUNDED, size=11, color=cor_ic_fat)
        )

    return ft.Container(
        data=f"analises_cal_cell_{iso}",
        expand=1,
        height=58,
        border_radius=10,
        bgcolor=heat_style["bg"],
        border=bd_cel,
        padding=pad(all_=5),
        ink=callable(on_day_click),
        on_click=(lambda _, _iso=iso: on_day_click(_iso)) if callable(on_day_click) else None,
        content=ft.Column(
            spacing=0,
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=0,
                    controls=topo_controls,
                ),
                ft.Text(
                    heat_text,
                    size=10,
                    weight=ft.FontWeight.W_600 if tier > 0 else ft.FontWeight.W_400,
                    color=heat_style["text"],
                    max_lines=1,
                ),
            ],
        ),
    )


def _construir_card_calendario(
    *,
    ano: int,
    mes: int,
    weeks: list,
    cells_by_iso: dict,
    insights: Any,
    sel_iso: str,
    sel_day_num: int,
    modo_calendario: str,
    camadas_ativas: set[str] | frozenset[str],
    faixa_comparativa: dict | None,
    rotulo_comp_abrev: str | None,
    serie_curva_atual: list[dict],
    serie_curva_comp: list[dict],
    rotulo_atual_curto: str,
    rotulo_comp_curto: str | None,
    hoje_ref: date,
    on_modo_change: Callable[[str], None] | None,
    on_layer_toggle: Callable[[str], None] | None,
    on_abrir_comparacao: Callable[[], None] | None,
    on_day_click: Callable[[str], None] | None,
    pal: dict[str, Any],
    is_dark: bool,
    privacy_hidden: bool,
) -> ft.Container:
    modo_norm = _normalizar_modo_cal(modo_calendario)
    camadas_set = {str(c).strip().lower() for c in (camadas_ativas or set())}

    # 1. Header: Título + Pílula sincronizada `⇄ vs Nov`
    header_cal = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Text(
                "Calendário Financeiro",
                size=14,
                weight=ft.FontWeight.W_600,
                color=pal["text_primary"],
                max_lines=1,
            ),
            _construir_pilula_comparacao(
                rotulo_comp_abrev,
                data_id="analises_cal_btn_comparar",
                pal=pal,
                on_click=on_abrir_comparacao,
            ),
        ],
    )

    # 2. Sub-controle segmentado (3 opções): [Fluxo] | [Calor] | [Curva]
    botoes_modo: list[ft.Control] = []
    for chave_m, rotulo_m in _MODOS_CAL_SPEC:
        ativo = modo_norm == chave_m
        botoes_modo.append(
            ft.Container(
                data=f"analises_cal_modo_{chave_m}",
                expand=1,
                border_radius=8,
                padding=pad(h=6, v=6),
                bgcolor=pal["primary_solid_bg"] if ativo else ft.Colors.TRANSPARENT,
                ink=callable(on_modo_change),
                on_click=(
                    (lambda _, _m=chave_m: on_modo_change(_m))
                    if callable(on_modo_change)
                    else None
                ),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.CENTER,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            rotulo_m,
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=pal["on_primary_solid"] if ativo else pal["text_secondary"],
                            max_lines=1,
                        ),
                    ],
                ),
            )
        )

    sub_segmented = ft.Container(
        data="analises_cal_modo_segmented",
        border_radius=12,
        bgcolor=pal["seg_bg"],
        border=borda(1, pal["outline"]),
        padding=pad(all_=4),
        content=ft.Row(spacing=4, controls=botoes_modo),
    )

    # 3. 4 Filtros compactos em 1 única linha (sem alignment esticando, scroll HIDDEN)
    chips_ctrls: list[ft.Control] = []
    for chave_f in FILTROS_ORDEM:
        ativo_f = chave_f in camadas_set
        cfg_f = pal["chips"][chave_f]
        bg_c = cfg_f["bg"] if ativo_f else pal["surface_alt"]
        fg_c = cfg_f["fg"] if ativo_f else pal["text_secondary"]
        dot_c = cfg_f["dot"] if ativo_f else T.cor_com_opacidade(pal["text_secondary"], 0.45)
        bd_c = cfg_f["border"] if ativo_f else borda(1, pal["outline"])

        chips_ctrls.append(
            ft.Container(
                data=f"analises_cal_filter_{chave_f}",
                border_radius=999,
                bgcolor=bg_c,
                border=bd_c,
                opacity=1.0 if ativo_f else 0.55,
                padding=pad(h=8, v=4),
                ink=callable(on_layer_toggle),
                on_click=(
                    (lambda _, _k=chave_f: on_layer_toggle(_k))
                    if callable(on_layer_toggle)
                    else None
                ),
                content=ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            width=6,
                            height=6,
                            border_radius=999,
                            bgcolor=dot_c,
                        ),
                        ft.Text(
                            _FILTROS_ROTULOS[chave_f],
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=fg_c,
                            max_lines=1,
                        ),
                    ],
                ),
            )
        )

    row_filtros = ft.Row(
        data="analises_cal_filters_row",
        spacing=5,
        wrap=False,
        scroll=ft.ScrollMode.HIDDEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=chips_ctrls,
    )

    # 4. Mini-faixa comparativa de 1 linha (EXCLUSIVAMENTE quando comparação ativa)
    faixa_ctrl: ft.Container | None = None
    if isinstance(faixa_comparativa, dict) and faixa_comparativa.get("texto_esquerda"):
        sent = str(faixa_comparativa.get("sentimento") or "neutro").lower()
        if sent == "positivo":
            bdg_bg = T.cor_com_opacidade("#10B981", 0.15) if is_dark else "#ECFDF5"
            bdg_fg = "#10B981" if is_dark else "#047857"
        elif sent == "negativo":
            bdg_bg = T.cor_com_opacidade("#EF4444", 0.16) if is_dark else "#FEF2F2"
            bdg_fg = "#F87171" if is_dark else "#B91C1C"
        else:
            bdg_bg = pal["surface_alt"]
            bdg_fg = pal["text_muted"]

        badge_txt = str(faixa_comparativa.get("badge_texto") or "").strip()
        faixa_itens: list[ft.Control] = [
            ft.Text(
                str(faixa_comparativa["texto_esquerda"]),
                size=11,
                weight=ft.FontWeight.W_600,
                color=pal["text_muted"] if is_dark else pal["text_primary"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                expand=True,
            ),
        ]
        if badge_txt:
            faixa_itens.append(
                ft.Container(
                    padding=pad(h=8, v=2),
                    border_radius=999,
                    bgcolor=bdg_bg,
                    content=ft.Text(
                        badge_txt,
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=bdg_fg,
                        max_lines=1,
                    ),
                )
            )

        faixa_ctrl = ft.Container(
            data="analises_cal_faixa_comparativa",
            border_radius=12,
            bgcolor=pal["surface_strip"],
            border=borda(1, pal["outline"]),
            padding=pad(h=10, v=7),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=faixa_itens,
            ),
        )

    # 5. Área principal: Curva OU Grade Mensal (Fluxo / Calor)
    if modo_norm == "curva":
        corpo_cal: ft.Control = construir_grafico_curva_comparativa(
            serie_curva_atual or [],
            serie_curva_comp or None,
            rotulo_atual=rotulo_atual_curto or f"{mes:02d}/{str(ano)[-2:]}",
            rotulo_comp=rotulo_comp_curto,
            dia_destaque=sel_day_num,
            page_ou_dark=is_dark,
            mobile=True,
            privacy_hidden=privacy_hidden,
            altura=220,
        )
    else:
        semanas_eff = weeks if weeks else build_month_grid(ano, mes)
        mapa_celulas = cells_by_iso if isinstance(cells_by_iso, dict) else {}

        cabecalho_sem = ft.Row(
            spacing=4,
            controls=[
                ft.Container(
                    expand=1,
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                ds,
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=pal["text_secondary"],
                                max_lines=1,
                            )
                        ],
                    ),
                )
                for ds in DIAS_SEMANA_CURTOS
            ],
        )

        linhas_sem: list[ft.Control] = []
        for sem in semanas_eff:
            cels: list[ft.Control] = []
            for gcell in sem:
                iso_c = str(_attr_or_key(gcell, "iso", ""))
                in_m = bool(_attr_or_key(gcell, "in_month", True))
                dt_c = _attr_or_key(gcell, "date", None)
                sum_d = mapa_celulas.get(iso_c)
                eh_sel = in_m and (iso_c == sel_iso)
                eh_hoje = in_m and (dt_c == hoje_ref)
                if modo_norm == "calor":
                    cels.append(
                        _construir_celula_calor(
                            gcell,
                            sum_d,
                            is_selected=eh_sel,
                            is_dark=is_dark,
                            pal=pal,
                            privacy_hidden=privacy_hidden,
                            on_day_click=on_day_click,
                        )
                    )
                else:
                    cels.append(
                        _construir_celula_fluxo(
                            gcell,
                            sum_d,
                            is_selected=eh_sel,
                            is_today=eh_hoje,
                            pal=pal,
                            privacy_hidden=privacy_hidden,
                            on_day_click=on_day_click,
                        )
                    )
            linhas_sem.append(ft.Row(spacing=4, controls=cels))

        corpo_cal = ft.Column(
            data=f"analises_cal_grid_{modo_norm}",
            spacing=6,
            tight=True,
            controls=[
                cabecalho_sem,
                ft.Column(spacing=4, tight=True, controls=linhas_sem),
            ],
        )

    # 6. Rodapé 3 métricas com divisória fina superior
    media_txt_raw = str(_attr_or_key(insights, "media_dia_text", "R$ 0,00") or "R$ 0,00")
    maior_txt_raw = str(_attr_or_key(insights, "maior_gasto_text", "—") or "—")
    sem_gasto_txt = str(_attr_or_key(insights, "dias_sem_gasto_text", "0 dias") or "0 dias")

    media_txt = MASCARA_PRIVACIDADE if privacy_hidden else media_txt_raw
    maior_txt = MASCARA_PRIVACIDADE if (privacy_hidden and maior_txt_raw != "—") else maior_txt_raw

    def _col_insight(titulo: str, valor: str, cor: str, data_id: str) -> ft.Container:
        return ft.Container(
            expand=1,
            content=ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(
                        titulo,
                        size=10,
                        weight=ft.FontWeight.W_600,
                        color=pal["text_secondary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        valor,
                        data=data_id,
                        size=13.5,
                        weight=ft.FontWeight.W_600,
                        color=cor,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    rodape_3 = ft.Container(
        data="analises_cal_insights_footer",
        border=ft.Border(top=ft.BorderSide(1, pal["outline"])),
        padding=pad(top=11),
        content=ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[
                _col_insight("MÉDIA / DIA", media_txt, pal["text_primary"], "analises_cal_insight_media"),
                _col_insight("MAIOR GASTO", maior_txt, pal["text_primary"], "analises_cal_insight_maior"),
                _col_insight("DIAS SEM GASTO", sem_gasto_txt, pal["primary_text"], "analises_cal_insight_sem_gasto"),
            ],
        ),
    )

    card_controls: list[ft.Control] = [
        header_cal,
        sub_segmented,
        row_filtros,
    ]
    if faixa_ctrl is not None:
        card_controls.append(faixa_ctrl)
    card_controls.extend([corpo_cal, rodape_3])

    return ft.Container(
        data="analises_card_calendario",
        border_radius=18,
        bgcolor=pal["surface"],
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        padding=pad(all_=14),
        content=ft.Column(spacing=11, tight=True, controls=card_controls),
    )


def _construir_card_dia_selecionado(
    *,
    selected_day: Any,
    sel_iso: str,
    pal: dict[str, Any],
    privacy_hidden: bool,
    on_lancar_dia: Callable[[str], None] | None,
    on_ver_relatorios_dia: Callable[[str], None] | None,
) -> ft.Container:
    """Card dinâmico do Dia Selecionado diretamente abaixo do calendário."""
    header_lbl = str(_attr_or_key(selected_day, "header_label", "") or "")
    if not header_lbl:
        header_lbl = format_selected_day_header(sel_iso)

    saldo_dia = _num(_attr_or_key(selected_day, "saldo_dia", 0.0), 0.0)
    saldo_dia_txt = _fmt_moeda(saldo_dia, privacy_hidden, com_sinal=True)
    items = list(_attr_or_key(selected_day, "items", []) or [])
    qtd_n = int(_num(_attr_or_key(selected_day, "qtd_lancamentos", len(items)), len(items)))
    qtd_lbl = str(_attr_or_key(selected_day, "qtd_label", "") or "")
    if not qtd_lbl:
        qtd_lbl = f"{qtd_n} lançamento" if qtd_n == 1 else f"{qtd_n} lançamentos"

    btn_lancar = ft.Container(
        data="analises_btn_lancar_dia",
        border_radius=999,
        bgcolor=pal["primary_container"],
        border=borda(1, pal["primary_border_soft"]),
        padding=pad(h=11, v=5),
        ink=callable(on_lancar_dia),
        on_click=(lambda _, _iso=sel_iso: on_lancar_dia(_iso)) if callable(on_lancar_dia) else None,
        content=ft.Row(
            spacing=4,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.ADD_ROUNDED, size=14, color=pal["primary_text"]),
                ft.Text(
                    "Lançar",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=pal["primary_text"],
                    max_lines=1,
                ),
            ],
        ),
    )

    header_row = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Text(
                header_lbl,
                data="analises_mobile_selected_day_title",
                size=14,
                weight=ft.FontWeight.W_600,
                color=pal["text_primary"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            btn_lancar,
        ],
    )

    cor_saldo_dia = pal["primary_text"] if saldo_dia >= -0.005 else pal["error_text"]
    faixa_resumo = ft.Container(
        data="analises_mobile_selected_day_strip",
        border_radius=12,
        bgcolor=pal["cell_bg"],
        border=pal["strip_border"],
        padding=pad(h=12, v=8),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            controls=[
                ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            "Saldo do dia:",
                            size=12,
                            weight=ft.FontWeight.W_500,
                            color=pal["text_primary"],
                            max_lines=1,
                        ),
                        ft.Text(
                            saldo_dia_txt,
                            data="analises_mobile_selected_day_saldo",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=cor_saldo_dia,
                            max_lines=1,
                        ),
                    ],
                ),
                ft.Text(
                    qtd_lbl,
                    data="analises_mobile_selected_day_qtd",
                    size=11,
                    weight=ft.FontWeight.W_500,
                    color=pal["text_secondary"],
                    max_lines=1,
                ),
            ],
        ),
    )

    if not items:
        lista_corpo: ft.Control = ft.Container(
            data="analises_mobile_selected_day_empty",
            padding=pad(v=16, h=8),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.CENTER,
                controls=[
                    ft.Column(
                        spacing=6,
                        tight=True,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(
                                ft.Icons.EVENT_AVAILABLE_OUTLINED,
                                size=24,
                                color=pal["text_secondary"],
                            ),
                            ft.Text(
                                "Nenhum lançamento neste dia",
                                size=13,
                                color=pal["text_secondary"],
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ],
                    )
                ],
            ),
        )
    else:
        linhas_it: list[ft.Control] = []
        for idx_i, item in enumerate(items):
            if idx_i > 0:
                linhas_it.append(ft.Container(height=1, bgcolor=pal["outline"]))
            kind = str(_attr_or_key(item, "kind", "saida") or "saida").lower()
            st = pal["item_styles"].get(kind, pal["item_styles"]["saida"])
            titulo_it = str(_attr_or_key(item, "title", "Lançamento") or "Lançamento")
            sub_it = str(_attr_or_key(item, "subtitle", "") or "")
            val_txt_raw = str(_attr_or_key(item, "valor_text", "") or "")
            if privacy_hidden:
                val_txt = MASCARA_PRIVACIDADE
            elif val_txt_raw:
                val_txt = val_txt_raw
            else:
                val_txt = _fmt_moeda(
                    _attr_or_key(item, "valor_assinado", _attr_or_key(item, "valor", 0.0)),
                    False,
                    com_sinal=(kind == "entrada"),
                )

            linhas_it.append(
                ft.Container(
                    data=f"analises_mobile_selected_item_{idx_i}",
                    padding=pad(v=8),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=10,
                        controls=[
                            ft.Row(
                                spacing=10,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        width=32,
                                        height=32,
                                        border_radius=10,
                                        bgcolor=st["bg"],
                                        alignment=ft.Alignment(0, 0),
                                        content=ft.Icon(st["icon"], size=16, color=st["fg"]),
                                    ),
                                    ft.Column(
                                        spacing=1,
                                        tight=True,
                                        expand=True,
                                        controls=[
                                            ft.Text(
                                                titulo_it,
                                                size=13.5,
                                                weight=ft.FontWeight.W_600,
                                                color=pal["text_primary"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                sub_it,
                                                size=11.5,
                                                color=pal["text_secondary"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Text(
                                val_txt,
                                size=13.5,
                                weight=ft.FontWeight.W_600,
                                color=st["val_fg"],
                                max_lines=1,
                            ),
                        ],
                    ),
                )
            )
        lista_corpo = ft.Column(
            data="analises_mobile_selected_day_items",
            spacing=0,
            tight=True,
            controls=linhas_it,
        )

    rodape_rel = ft.Container(
        border=ft.Border(top=ft.BorderSide(1, pal["outline"])),
        padding=pad(top=9),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    data="analises_mobile_selected_day_relatorios",
                    padding=pad(h=8, v=4),
                    border_radius=8,
                    ink=callable(on_ver_relatorios_dia),
                    on_click=(
                        (lambda _, _iso=sel_iso: on_ver_relatorios_dia(_iso))
                        if callable(on_ver_relatorios_dia)
                        else None
                    ),
                    content=ft.Text(
                        "Ver nos Relatórios ›",
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=pal["primary_text"],
                        max_lines=1,
                    ),
                )
            ],
        ),
    )

    return ft.Container(
        data="analises_mobile_selected_day_card",
        border_radius=18,
        bgcolor=pal["surface"],
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        padding=pad(all_=14),
        content=ft.Column(
            spacing=11,
            tight=True,
            controls=[header_row, faixa_resumo, lista_corpo, rodape_rel],
        ),
    )


def _construir_card_blindagem(
    *,
    blindagem_resumo: dict | None,
    blindagem_expandida: bool,
    on_toggle_blindagem: Callable[[], None] | None,
    pal: dict[str, Any],
    is_dark: bool,
    privacy_hidden: bool,
) -> ft.Container:
    """
    Card compacto `Blindagem de Fluxo de Caixa`:
      - Gradiente âmbar suave 100% opaco via `build_kpi_subtle_gradient`.
      - Header com ícone escudo âmbar + botão `Ver janelas ⌄` expansível.
      - Badge `Gargalo em DD/MM` (ou `Fluxo Blindado`).
      - 2 mini-colunas 50%/50%: `Teto Seguro p/ Gastar` (azul/cyan) | `Sobra Falsa`.
      - Lista real expansível de janelas de sobrevivência.
    """
    br = blindagem_resumo if isinstance(blindagem_resumo, dict) else {}
    tem_arm = bool(br.get("tem_armadilha", False))
    fica_neg = bool(br.get("fica_negativo", False))
    badge_txt = str(br.get("badge_texto") or "Fluxo Blindado")
    teto_seg = _num(br.get("teto_seguro"), 0.0)
    sobra_falsa = max(0.0, _num(br.get("sobra_falsa"), 0.0))
    janelas = list(br.get("janelas") or [])

    btn_toggle = ft.Container(
        data="analises_blindagem_toggle",
        padding=pad(h=9, v=4),
        border_radius=999,
        bgcolor=pal["surface_alt"] if is_dark else pal["surface_subtle"],
        border=borda(1, pal["outline"]),
        ink=callable(on_toggle_blindagem),
        on_click=(lambda _: on_toggle_blindagem()) if callable(on_toggle_blindagem) else None,
        content=ft.Row(
            spacing=3,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    "Recolher" if blindagem_expandida else "Ver janelas",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=pal["text_muted"],
                    max_lines=1,
                ),
                ft.Icon(
                    ft.Icons.KEYBOARD_ARROW_UP_ROUNDED
                    if blindagem_expandida
                    else ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED,
                    size=15,
                    color=pal["text_muted"],
                ),
            ],
        ),
    )

    header_blind = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Row(
                spacing=7,
                expand=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.SHIELD_ROUNDED, size=16, color=pal["secondary"]),
                    ft.Text(
                        "Blindagem de Fluxo de Caixa",
                        size=13.5,
                        weight=ft.FontWeight.W_600,
                        color=pal["text_primary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                ],
            ),
            btn_toggle,
        ],
    )

    if fica_neg:
        bdg_bg = pal["error_container"]
        bdg_bd = pal["error_border"]
        bdg_fg = pal["on_error_container"]
    elif tem_arm:
        bdg_bg = pal["secondary_container"]
        bdg_bd = pal["secondary_border"]
        bdg_fg = pal["secondary_text"]
    else:
        bdg_bg = pal["primary_container"]
        bdg_bd = pal["primary_border_soft"]
        bdg_fg = pal["on_primary_container"]

    row_badge = ft.Row(
        controls=[
            ft.Container(
                data="analises_blindagem_badge",
                padding=pad(h=10, v=3),
                border_radius=999,
                bgcolor=bdg_bg,
                border=borda(1, bdg_bd),
                content=ft.Text(
                    badge_txt,
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=bdg_fg,
                    max_lines=1,
                ),
            )
        ],
    )

    mini_cols = ft.Row(
        spacing=10,
        controls=[
            ft.Container(
                expand=1,
                border_radius=12,
                bgcolor=pal["surface_strip"],
                border=borda(1, pal["outline"]),
                padding=pad(all_=10),
                content=ft.Column(
                    spacing=2,
                    tight=True,
                    controls=[
                        ft.Text(
                            "Teto Seguro p/ Gastar",
                            size=11,
                            weight=ft.FontWeight.W_500,
                            color=pal["text_secondary"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        ft.Text(
                            _fmt_moeda(teto_seg, privacy_hidden),
                            data="analises_blindagem_teto",
                            size=15.5,
                            weight=ft.FontWeight.W_700,
                            color=pal["sky"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ],
                ),
            ),
            ft.Container(
                expand=1,
                border_radius=12,
                bgcolor=pal["surface_strip"],
                border=borda(1, pal["outline"]),
                padding=pad(all_=10),
                content=ft.Column(
                    spacing=2,
                    tight=True,
                    controls=[
                        ft.Text(
                            "Sobra Falsa",
                            size=11,
                            weight=ft.FontWeight.W_500,
                            color=pal["text_secondary"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        ft.Text(
                            _fmt_moeda(sobra_falsa, privacy_hidden),
                            data="analises_blindagem_sobra_falsa",
                            size=15.5,
                            weight=ft.FontWeight.W_700,
                            color=pal["text_primary"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ],
                ),
            ),
        ],
    )

    janelas_ctrls: list[ft.Control] = [
        ft.Container(height=1, bgcolor=pal["outline"]),
    ]
    if not janelas:
        janelas_ctrls.append(
            ft.Text(
                "Nenhuma janela crítica identificada neste período.",
                size=11.5,
                color=pal["text_secondary"],
            )
        )
    else:
        for idx_j, j_it in enumerate(janelas[:6]):
            if not isinstance(j_it, dict):
                continue
            eh_garg = bool(j_it.get("eh_gargalo", False))
            st_j = str(j_it.get("status") or "ok").lower()
            cor_j = (
                pal["error_text"]
                if st_j == "critico"
                else (pal["secondary_text"] if (eh_garg or st_j == "atencao") else pal["sky"])
            )
            periodo_lbl = str(j_it.get("periodo_label") or "--/-- → --/--")
            menor_j = _num(j_it.get("menor_saldo"), 0.0)
            teto_j = _num(j_it.get("teto_livre"), 0.0)
            rec_j = _num(j_it.get("receita_inicio"), 0.0)
            desp_j = _num(j_it.get("despesas"), 0.0)

            topo_j: list[ft.Control] = [
                ft.Icon(
                    ft.Icons.WARNING_AMBER_ROUNDED if eh_garg else ft.Icons.TIMELINE_ROUNDED,
                    size=13,
                    color=cor_j,
                ),
                ft.Text(
                    f"Janela {periodo_lbl}",
                    size=11.5,
                    weight=ft.FontWeight.W_700,
                    color=pal["text_primary"],
                    max_lines=1,
                ),
            ]
            if eh_garg:
                topo_j.append(
                    ft.Container(
                        padding=pad(h=6, v=1),
                        border_radius=999,
                        bgcolor=pal["secondary"],
                        content=ft.Text(
                            "Pior Trecho",
                            size=9.5,
                            weight=ft.FontWeight.W_700,
                            color="#1F1402" if is_dark else "#FFFFFF",
                            max_lines=1,
                        ),
                    )
                )

            janelas_ctrls.append(
                ft.Container(
                    data=f"analises_blindagem_janela_{idx_j}",
                    padding=pad(h=10, v=8),
                    border_radius=12,
                    bgcolor=pal["secondary_container"] if eh_garg else pal["surface_strip"],
                    border=borda(1, pal["secondary"] if eh_garg else pal["outline"]),
                    content=ft.Column(
                        spacing=3,
                        tight=True,
                        controls=[
                            ft.Row(
                                spacing=5,
                                wrap=True,
                                run_spacing=4,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=topo_j,
                            ),
                            ft.Text(
                                f"Piso: {_fmt_moeda(menor_j, privacy_hidden)} · Livre: {_fmt_moeda(teto_j, privacy_hidden)}",
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=cor_j,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                f"Entrada: {_fmt_moeda(rec_j, privacy_hidden)} | Contas: {_fmt_moeda(desp_j, privacy_hidden)}",
                                size=10.5,
                                color=pal["text_secondary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    ),
                )
            )

    corpo_janelas = ft.Container(
        data="analises_blindagem_body",
        visible=bool(blindagem_expandida),
        padding=pad(top=6),
        content=ft.Column(spacing=8, tight=True, controls=janelas_ctrls),
    )

    return ft.Container(
        data="analises_blindagem_banner",
        bgcolor=pal["surface"],
        gradient=build_kpi_subtle_gradient("#F59E0B" if is_dark else "#D97706", is_dark),
        border_radius=18,
        padding=pad(all_=14),
        border=borda(1, pal["secondary_border"]),
        shadow=pal["card_shadow"],
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=[header_blind, row_badge, mini_cols, corpo_janelas],
        ),
    )


def _construir_card_proximas_despesas(
    *,
    upcoming: Any,
    mostrar_todas_proximas: bool,
    on_upcoming_click: Callable[[str], None] | None,
    on_ver_todas_proximas: Callable[[], None] | None,
    pal: dict[str, Any],
    privacy_hidden: bool,
) -> ft.Container:
    """Card compacto `Próximas Despesas` com salto ao dia no calendário."""
    all_items = list(_attr_or_key(upcoming, "all_items", []) or [])
    compact_items = list(_attr_or_key(upcoming, "compact_items", all_items[:4]) or [])
    itens_visiveis = all_items if mostrar_todas_proximas else compact_items
    tem_mais = len(all_items) > len(compact_items)
    lbl_acao = "Mostrar menos" if (mostrar_todas_proximas and tem_mais) else "Ver todas ›"

    header_prox = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Row(
                spacing=7,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.SCHEDULE_ROUNDED, size=16, color=pal["secondary"]),
                    ft.Text(
                        "Próximas Despesas",
                        size=14,
                        weight=ft.FontWeight.W_600,
                        color=pal["text_primary"],
                        max_lines=1,
                    ),
                ],
            ),
            ft.Container(
                data="analises_mobile_proximas_ver_todas",
                padding=pad(h=6, v=2),
                border_radius=8,
                ink=callable(on_ver_todas_proximas),
                on_click=(lambda _: on_ver_todas_proximas()) if callable(on_ver_todas_proximas) else None,
                content=ft.Text(
                    lbl_acao,
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=pal["primary_text"],
                    max_lines=1,
                ),
            ),
        ],
    )

    if not itens_visiveis:
        corpo_prox: ft.Control = ft.Container(
            data="analises_mobile_proximas_empty",
            padding=pad(v=14, h=8),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.CENTER,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Icon(
                        ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                        size=18,
                        color=pal["primary_text"],
                    ),
                    ft.Text(
                        "Tudo quitado neste mês",
                        size=13,
                        weight=ft.FontWeight.W_500,
                        color=pal["text_secondary"],
                    ),
                ],
            ),
        )
    else:
        linhas_p: list[ft.Control] = []
        for idx_p, up_item in enumerate(itens_visiveis):
            if idx_p > 0:
                linhas_p.append(ft.Container(height=1, bgcolor=pal["outline"]))

            eh_cartao = bool(_attr_or_key(up_item, "is_cartao", False))
            iso_up = str(_attr_or_key(up_item, "iso", "") or "")
            date_badge = str(_attr_or_key(up_item, "date_badge", "--/--") or "--/--")
            titulo_up = str(_attr_or_key(up_item, "title", "Despesa") or "Despesa")
            tag_up = str(_attr_or_key(up_item, "tag", "Cartão" if eh_cartao else "Prevista") or "")
            val_raw = str(_attr_or_key(up_item, "valor_text", "") or "")
            if privacy_hidden:
                val_up = MASCARA_PRIVACIDADE
            elif val_raw:
                val_up = val_raw
            else:
                val_up = _fmt_moeda(_attr_or_key(up_item, "valor", 0.0), False)

            if eh_cartao:
                bdg_bg = pal["secondary_container"]
                bdg_fg = pal["on_secondary_container"]
                icone_up = ft.Icon(ft.Icons.CREDIT_CARD_ROUNDED, size=15, color=pal["secondary"])
            else:
                bdg_bg = pal["error_container"]
                bdg_fg = pal["on_error_container"]
                icone_up = ft.Icon(ft.Icons.HOME_OUTLINED, size=15, color=pal["text_secondary"])

            linhas_p.append(
                ft.Container(
                    data=f"analises_mobile_proxima_item_{idx_p}",
                    padding=pad(v=8),
                    ink=callable(on_upcoming_click),
                    on_click=(
                        (lambda _, _iso=iso_up: on_upcoming_click(_iso))
                        if callable(on_upcoming_click)
                        else None
                    ),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Row(
                                spacing=8,
                                expand=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Container(
                                        padding=pad(h=8, v=2),
                                        border_radius=999,
                                        bgcolor=bdg_bg,
                                        content=ft.Text(
                                            date_badge,
                                            size=11,
                                            weight=ft.FontWeight.W_600,
                                            color=bdg_fg,
                                            max_lines=1,
                                        ),
                                    ),
                                    icone_up,
                                    ft.Column(
                                        spacing=1,
                                        tight=True,
                                        expand=True,
                                        controls=[
                                            ft.Text(
                                                titulo_up,
                                                size=13.5,
                                                weight=ft.FontWeight.W_500,
                                                color=pal["text_primary"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                tag_up,
                                                size=11.5,
                                                color=pal["text_secondary"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Text(
                                val_up,
                                size=13.5,
                                weight=ft.FontWeight.W_600,
                                color=pal["text_primary"],
                                max_lines=1,
                            ),
                        ],
                    ),
                )
            )
        corpo_prox = ft.Column(
            data="analises_mobile_proximas_list",
            spacing=0,
            tight=True,
            controls=linhas_p,
        )

    return ft.Container(
        data="analises_mobile_proximas_card",
        border_radius=18,
        bgcolor=pal["surface"],
        border=borda(1, pal["outline"]),
        shadow=pal["card_shadow"],
        padding=pad(all_=14),
        content=ft.Column(
            spacing=8,
            tight=True,
            controls=[header_prox, corpo_prox],
        ),
    )


def construir_aba_calendario_mobile(
    *,
    ano: int,
    mes: int,
    weeks: list,
    cells_by_iso: dict,
    insights: Any,
    selected_day: Any,
    upcoming: Any,
    modo_calendario: str,
    camadas_ativas: set[str] | frozenset[str],
    faixa_comparativa: dict | None,
    rotulo_comp_abrev: str | None,
    serie_curva_atual: list[dict],
    serie_curva_comp: list[dict],
    rotulo_atual_curto: str,
    rotulo_comp_curto: str | None,
    blindagem_resumo: dict,
    blindagem_expandida: bool,
    mostrar_todas_proximas: bool = False,
    hoje_ref: date | None = None,
    on_modo_change: Callable[[str], None] | None = None,
    on_layer_toggle: Callable[[str], None] | None = None,
    on_abrir_comparacao: Callable[[], None] | None = None,
    on_day_click: Callable[[str], None] | None = None,
    on_lancar_dia: Callable[[str], None] | None = None,
    on_ver_relatorios_dia: Callable[[str], None] | None = None,
    on_toggle_blindagem: Callable[[], None] | None = None,
    on_upcoming_click: Callable[[str], None] | None = None,
    on_ver_todas_proximas: Callable[[], None] | None = None,
    is_dark: bool = True,
    privacy_hidden: bool = False,
) -> list[ft.Control]:
    """
    Constrói os 4 cards empilhados da Aba 1 (`Calendário`) no Mobile:
      1. Card `Calendário Financeiro` (`Fluxo | Calor | Curva`)
      2. Card do Dia Selecionado (dinâmico ao toque)
      3. Card Compacto `Blindagem de Fluxo de Caixa` (expansível)
      4. Card Compacto `Próximas Despesas`
    """
    pal = _obter_paleta_mobile(is_dark)
    hoje_d = hoje_ref if isinstance(hoje_ref, date) else date.today()
    a = int(ano or hoje_d.year)
    m = max(1, min(12, int(mes or hoje_d.month)))

    sel_iso_raw = str(_attr_or_key(selected_day, "iso", "") or "")
    if not sel_iso_raw:
        sel_date_obj = _attr_or_key(selected_day, "date", None)
        if isinstance(sel_date_obj, datetime):
            sel_iso_raw = sel_date_obj.date().isoformat()
        elif isinstance(sel_date_obj, date):
            sel_iso_raw = sel_date_obj.isoformat()
        else:
            sel_iso_raw = date(a, m, 1).isoformat()
    sel_iso = sel_iso_raw[:10]
    try:
        sel_day_num = date.fromisoformat(sel_iso).day
    except ValueError:
        sel_day_num = 1

    card_calendario = _construir_card_calendario(
        ano=a,
        mes=m,
        weeks=weeks,
        cells_by_iso=cells_by_iso,
        insights=insights,
        sel_iso=sel_iso,
        sel_day_num=sel_day_num,
        modo_calendario=modo_calendario,
        camadas_ativas=camadas_ativas,
        faixa_comparativa=faixa_comparativa,
        rotulo_comp_abrev=rotulo_comp_abrev,
        serie_curva_atual=serie_curva_atual,
        serie_curva_comp=serie_curva_comp,
        rotulo_atual_curto=rotulo_atual_curto,
        rotulo_comp_curto=rotulo_comp_curto,
        hoje_ref=hoje_d,
        on_modo_change=on_modo_change,
        on_layer_toggle=on_layer_toggle,
        on_abrir_comparacao=on_abrir_comparacao,
        on_day_click=on_day_click,
        pal=pal,
        is_dark=is_dark,
        privacy_hidden=privacy_hidden,
    )

    card_dia_selecionado = _construir_card_dia_selecionado(
        selected_day=selected_day,
        sel_iso=sel_iso,
        pal=pal,
        privacy_hidden=privacy_hidden,
        on_lancar_dia=on_lancar_dia,
        on_ver_relatorios_dia=on_ver_relatorios_dia,
    )

    card_blindagem = _construir_card_blindagem(
        blindagem_resumo=blindagem_resumo,
        blindagem_expandida=blindagem_expandida,
        on_toggle_blindagem=on_toggle_blindagem,
        pal=pal,
        is_dark=is_dark,
        privacy_hidden=privacy_hidden,
    )

    card_proximas = _construir_card_proximas_despesas(
        upcoming=upcoming,
        mostrar_todas_proximas=mostrar_todas_proximas,
        on_upcoming_click=on_upcoming_click,
        on_ver_todas_proximas=on_ver_todas_proximas,
        pal=pal,
        privacy_hidden=privacy_hidden,
    )

    return [card_calendario, card_dia_selecionado, card_blindagem, card_proximas]
