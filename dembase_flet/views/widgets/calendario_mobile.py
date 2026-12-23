"""
=============================================================================
DemBase v3 — views/widgets/calendario_mobile.py  (Flet 1.0.1)
Corpo Mobile dedicado do novo "Calendário Financeiro" (`width < 1024px`,
Dark & Light Mode), fiel aos protótipos Stitch:
  1. Card Hero — "Saldo do Mês" com degradê vertical sutil no topo,
     chavinha [Movimento | Com Saldo], destaque 32px, pílula "% comprometido",
     barra fina (4px) com gradiente verde->coral clamped [0.0, 1.0] e rodapé
     em 3 colunas (↑ Entradas, ↓ Saídas, ★ Guardado).
  2. Card Principal — Calendário Inteligente com 3 modos ([Fluxo] | [Calor] |
     [Extrato]), 4 chips combináveis ([Entradas] [Saídas] [Invest.] [Cofrinhos]),
     grade 7 colunas (D S T Q Q S S) com valores compactos sem "R$"/"..." e
     pontinhos multi-tipo, Mapa de Calor AUVP (Dark & Light) e rodapé de
     3 insights (MÉDIA / DIA, MAIOR GASTO, DIAS SEM GASTO).
  3. Card "Dia Selecionado" com botão "+ Lançar" pré-preenchido na data,
     mini-faixa de resumo, lista por tipo com quadrados 32x32 e link
     "Ver extrato completo do mês ›".
  4. Mini-Card "Próximas Despesas" (Prevista + Cartão) com toque para pular
     ao dia no calendário e link "Ver todas ›".

Blindagem Flet 1.0.1 Anti-Gray-Box:
  - ZERO `expand` dentro de `wrap=True` ou ancestrais roláveis.
  - ZERO `ListView`/`GridView` sem altura finita dentro de `Column` rolável.
  - Dimensões sempre finitas e não-negativas, `expand` numérico sempre `int >= 1`.
  - ZERO `None` em `controls=[...]` e ZERO hex de 8 dígitos.
  - Isolamento total por instância (zero estado global mutável).
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
import math
from typing import Any, Callable, Iterable

import flet as ft

from core import theme as T
from core.calendario_mobile_logic import (
    DIAS_SEMANA_CURTOS,
    FILTROS_ORDEM,
    FILTROS_PADRAO,
    PRIVACY_MASK,
    DayCellSummary,
    DayDetailItem,
    ExtratoDayGroup,
    HeroSummary,
    MobileCalendarSnapshot,
    MonthInsights,
    SelectedDayDetail,
    UpcomingExpenseItem,
    UpcomingExpensesResult,
    build_mobile_calendar_snapshot,
    clamp_ratio,
    format_brl_compact_int,
    format_brl_full,
    get_heatmap_cell_style,
    normalize_filtros,
    normalize_modo_saldo,
    resolve_default_selected_date,
)
from core import security as _sec
from core.theme import RADIUS_FULL, RADIUS_LG, RADIUS_MD, RADIUS_SM, RADIUS_XL, borda, pad


# =============================================================================
# TOKENS VISUAIS STITCH (DARK & LIGHT MODE — 100% FIÉIS AOS PROTÓTIPOS HTML)
# =============================================================================
_FILTRO_LABELS: dict[str, str] = {
    "entradas": "Entradas",
    "saidas": "Saídas",
    "investimentos": "Invest.",
    "cofrinhos": "Cofrinhos",
}

_MODO_LABELS: tuple[tuple[str, str], ...] = (
    ("fluxo", "Fluxo"),
    ("calor", "Calor"),
    ("extrato", "Extrato"),
)


def _obter_paleta_calendario(is_dark: bool) -> dict[str, Any]:
    """Retorna os tokens exatos do Stitch para Dark Mode ou Light Mode."""
    if is_dark:
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "card_bg": "#141B26",
            "card_high": "#1C2534",
            "cell_bg": "#192130",
            "cell_out_bg": T.cor_com_opacidade("#192130", 0.45),
            "border": "#222D3D",
            "border_variant": "#2E3B4E",
            "text_primary": "#F3F4F6",
            "text_muted": "#9CA3AF",
            "primary": "#10B981",
            "primary_text": "#10B981",
            "on_primary": "#052E1E",
            "primary_container": "#0E2923",
            "seg_bg": "#0B0F17",
            "seg_active_bg": "#10B981",
            "seg_active_fg": "#052E1E",
            "error": "#EF4444",
            "error_text": "#F87171",
            "error_container": "#2B1418",
            "on_error_container": "#F87171",
            "secondary": "#F59E0B",
            "secondary_container": "#2A1F0D",
            "on_secondary_container": "#FBBF24",
            "guardado_text": "#A78BFA",
            "hero_grad_top": T.cor_com_opacidade("#10B981", 0.08),
            "hero_grad_end": T.cor_com_opacidade("#141B26", 0.0),
            "bar_grad_start": "#10B981",
            "bar_grad_end": "#F87171",
            "selected_cell_bg": T.cor_com_opacidade("#10B981", 0.14),
            "selected_cell_border": "#10B981",
            "selected_day_text": "#10B981",
            "invoice_cell_border": T.cor_com_opacidade("#F59E0B", 0.50),
            "invoice_day_text": "#F59E0B",
            "cell_border_default": None,
            "summary_strip_bg": "#192130",
            "summary_strip_border": None,
            "chips": {
                "entradas": {
                    "bg": T.cor_com_opacidade("#10B981", 0.12),
                    "fg": "#34D399",
                    "dot": "#10B981",
                },
                "saidas": {
                    "bg": T.cor_com_opacidade("#F87171", 0.12),
                    "fg": "#FCA5A5",
                    "dot": "#EF4444",
                },
                "investimentos": {
                    "bg": T.cor_com_opacidade("#6366F1", 0.12),
                    "fg": "#A5B4FC",
                    "dot": "#6366F1",
                },
                "cofrinhos": {
                    "bg": T.cor_com_opacidade("#EC4899", 0.12),
                    "fg": "#F9A8D4",
                    "dot": "#EC4899",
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
        "card_bg": "#FFFFFF",
        "card_high": "#F1F5F9",
        "cell_bg": "#F8FAFC",
        "cell_out_bg": "#F1F5F9",
        "border": "#E5E7EB",
        "border_variant": "#CBD5E1",
        "text_primary": "#0F172A",
        "text_muted": "#637289",
        "primary": "#059669",
        "primary_text": "#065F46",
        "on_primary": "#FFFFFF",
        "primary_container": "#ECFDF5",
        "seg_bg": "#F1F5F9",
        "seg_active_bg": "#047857",
        "seg_active_fg": "#FFFFFF",
        "error": "#DC2626",
        "error_text": "#DC2626",
        "error_container": "#FEE2E2",
        "on_error_container": "#991B1B",
        "secondary": "#D97706",
        "secondary_container": "#FEF3C7",
        "on_secondary_container": "#92400E",
        "guardado_text": "#6D28D9",
        "hero_grad_top": T.cor_com_opacidade("#059669", 0.07),
        "hero_grad_end": T.cor_com_opacidade("#FFFFFF", 0.0),
        "bar_grad_start": "#059669",
        "bar_grad_end": "#DC2626",
        "selected_cell_bg": "#ECFDF5",
        "selected_cell_border": "#059669",
        "selected_day_text": "#065F46",
        "invoice_cell_border": T.cor_com_opacidade("#D97706", 0.60),
        "invoice_day_text": "#92400E",
        "cell_border_default": borda(1, T.cor_com_opacidade("#E5E7EB", 0.70)),
        "summary_strip_bg": "#F8FAFC",
        "summary_strip_border": borda(1, T.cor_com_opacidade("#E5E7EB", 0.70)),
        "chips": {
            "entradas": {
                "bg": T.cor_com_opacidade("#059669", 0.12),
                "fg": "#065F46",
                "dot": "#059669",
            },
            "saidas": {
                "bg": T.cor_com_opacidade("#DC2626", 0.12),
                "fg": "#991B1B",
                "dot": "#DC2626",
            },
            "investimentos": {
                "bg": T.cor_com_opacidade("#2563EB", 0.12),
                "fg": "#1D4ED8",
                "dot": "#2563EB",
            },
            "cofrinhos": {
                "bg": T.cor_com_opacidade("#DB2777", 0.12),
                "fg": "#9D174D",
                "dot": "#DB2777",
            },
        },
        "cell_value_colors": {
            "entradas": "#065F46",
            "saidas": "#DC2626",
            "saidas_selected": "#DC2626",
            "investimentos": "#2563EB",
            "cofrinhos": "#BE185D",
        },
        "dot_colors": {
            "entradas": "#059669",
            "saidas": "#DC2626",
            "investimentos": "#2563EB",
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
                "bg": "#FEE2E2",
                "fg": "#DC2626",
                "val_fg": "#DC2626",
                "icon": ft.Icons.ARROW_DOWNWARD_ROUNDED,
            },
            "cofrinho": {
                "bg": T.cor_com_opacidade("#DB2777", 0.12),
                "fg": "#DB2777",
                "val_fg": "#DB2777",
                "icon": ft.Icons.SAVINGS_ROUNDED,
            },
            "investimento": {
                "bg": T.cor_com_opacidade("#2563EB", 0.12),
                "fg": "#2563EB",
                "val_fg": "#2563EB",
                "icon": ft.Icons.TRENDING_UP_ROUNDED,
            },
            "entrada": {
                "bg": "#ECFDF5",
                "fg": "#065F46",
                "val_fg": "#065F46",
                "icon": ft.Icons.ARROW_UPWARD_ROUNDED,
            },
        },
    }


def _parse_date_safe(val: date | datetime | str | None, fallback: date) -> date:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        raw = val.strip()[:10]
        if len(raw) == 10:
            try:
                return date.fromisoformat(raw)
            except ValueError:
                return fallback
    return fallback


# =============================================================================
# ESTADO ISOLADO POR INSTÂNCIA (MULTI-USUÁRIO SAFE)
# =============================================================================
@dataclass
class CalendarioMobileState:
    ano: int
    mes: int
    selected_date: date
    modo_saldo: str = "movimento"
    modo_calendario: str = "fluxo"
    filtros_ativos: set[str] = field(default_factory=lambda: set(FILTROS_PADRAO))
    privacidade: bool = False
    mostrar_todas_proximas: bool = False
    is_dark: bool = True
    carregando: bool = False


# =============================================================================
# 1. CARD HERO — "SALDO DO MÊS"
# =============================================================================
def _build_gradient_progress_bar(progress_ratio: float, p: dict[str, Any]) -> ft.Container:
    """
    Barra de progresso fina (4px, radius 999) com gradiente verde->coral
    estritamente clamped em [0.0, 1.0] e sem `expand=0` (Anti-Gray-Box).
    """
    ratio = clamp_ratio(progress_ratio)
    filled_w = int(round(ratio * 1000))
    rest_w = 1000 - filled_w

    segs: list[ft.Control] = []
    if filled_w >= 1:
        segs.append(
            ft.Container(
                data="cal_mobile_hero_progress_fill",
                expand=filled_w,
                height=4,
                border_radius=RADIUS_FULL,
                gradient=ft.LinearGradient(
                    begin=ft.Alignment(-1, 0),
                    end=ft.Alignment(1, 0),
                    colors=[p["bar_grad_start"], p["bar_grad_end"]],
                ),
            )
        )
    if rest_w >= 1:
        segs.append(
            ft.Container(
                data="cal_mobile_hero_progress_rest",
                expand=rest_w,
                height=4,
            )
        )

    bar = ft.Container(
        data="cal_mobile_hero_progress_bar",
        height=4,
        border_radius=RADIUS_FULL,
        bgcolor=p["card_high"],
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Row(spacing=0, controls=segs),
    )
    bar._progress_ratio = ratio
    return bar


def build_hero_card(
    hero: HeroSummary,
    *,
    is_dark: bool = True,
    privacidade: bool = False,
    on_toggle_modo_saldo: Callable[[str], Any] | None = None,
) -> ft.Container:
    """Constrói o Card Hero 'Saldo do Mês' fiel ao Stitch Dark & Light."""
    p = _obter_paleta_calendario(is_dark)
    modo_norm = normalize_modo_saldo(hero.modo_saldo)

    def _btn_modo_saldo(chave: str, rotulo: str) -> ft.Container:
        ativo = modo_norm == chave
        return ft.Container(
            data=f"cal_mobile_saldo_mode_{chave}",
            padding=pad(h=10, v=4),
            border_radius=RADIUS_FULL,
            bgcolor=p["seg_active_bg"] if ativo else ft.Colors.TRANSPARENT,
            alignment=ft.Alignment(0, 0),
            ink=True,
            on_click=(lambda _, m=chave: on_toggle_modo_saldo(m)) if callable(on_toggle_modo_saldo) else None,
            content=ft.Text(
                rotulo,
                size=11,
                weight=ft.FontWeight.W_600,
                color=p["seg_active_fg"] if ativo else p["text_muted"],
                max_lines=1,
            ),
        )

    chavinha_modo = ft.Container(
        data="cal_mobile_saldo_toggle",
        padding=pad(all_=2),
        border_radius=RADIUS_FULL,
        bgcolor=p["seg_bg"],
        border=borda(1, p["border"]),
        content=ft.Row(
            spacing=0,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                _btn_modo_saldo("movimento", "Movimento"),
                _btn_modo_saldo("com_saldo", "Com Saldo"),
            ],
        ),
    )

    linha_topo = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Text(
                "Saldo do Mês",
                size=12,
                weight=ft.FontWeight.W_500,
                color=p["text_muted"],
                max_lines=1,
            ),
            chavinha_modo,
        ],
    )

    cor_valor_hero = p["primary_text"] if hero.eh_positivo else p["error_text"]
    valor_hero_str = format_brl_full(
        hero.saldo_principal,
        signed=True,
        privacidade=privacidade,
    )

    pilula_comprometido = ft.Container(
        data="cal_mobile_hero_comprometido",
        padding=pad(h=10, v=4),
        border_radius=RADIUS_FULL,
        bgcolor=p["card_high"],
        border=borda(1, p["border"]),
        content=ft.Text(
            hero.label_comprometido,
            size=11,
            weight=ft.FontWeight.W_600,
            color=p["text_muted"],
            max_lines=1,
        ),
    )

    linha_destaque = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Container(
                expand=True,
                content=ft.Text(
                    valor_hero_str,
                    data="cal_mobile_hero_valor",
                    size=30,
                    weight=ft.FontWeight.BOLD,
                    color=cor_valor_hero,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ),
            pilula_comprometido,
        ],
    )

    barra_progresso = _build_gradient_progress_bar(hero.progress_ratio, p)

    def _col_rodape(label: str, valor: float, cor_val: str, data_id: str, pad_cfg: Any) -> ft.Container:
        return ft.Container(
            expand=1,
            padding=pad_cfg,
            content=ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(
                        label,
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=p["text_muted"],
                        max_lines=1,
                    ),
                    ft.Text(
                        format_brl_compact_int(valor, signed=False, privacidade=privacidade),
                        data=data_id,
                        size=14,
                        weight=ft.FontWeight.W_600,
                        color=cor_val,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    rodape_3_cols = ft.Container(
        padding=pad(top=2),
        content=ft.Row(
            spacing=0,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                _col_rodape("↑ Entradas", hero.entradas, p["primary_text"], "cal_mobile_hero_entradas", pad(right=8)),
                ft.Container(width=1, height=34, bgcolor=p["border"]),
                _col_rodape("↓ Saídas", hero.saidas, p["error_text"], "cal_mobile_hero_saidas", pad(h=10)),
                ft.Container(width=1, height=34, bgcolor=p["border"]),
                _col_rodape("★ Guardado", hero.guardado, p["guardado_text"], "cal_mobile_hero_guardado", pad(left=10)),
            ],
        ),
    )

    # Outer container garante cor sólida de superfície + radius 20;
    # inner container aplica o degradê vertical sutil 0% -> 48% fiel ao Stitch.
    return ft.Container(
        data="cal_mobile_hero_card",
        border_radius=RADIUS_XL,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        shadow=T.card_shadow(is_dark),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Container(
            padding=pad(all_=16),
            gradient=ft.LinearGradient(
                begin=ft.Alignment(0, -1),
                end=ft.Alignment(0, 1),
                colors=[p["hero_grad_top"], p["hero_grad_end"]],
                stops=[0.0, 0.48],
            ),
            content=ft.Column(
                spacing=14,
                tight=True,
                controls=[
                    linha_topo,
                    linha_destaque,
                    barra_progresso,
                    rodape_3_cols,
                ],
            ),
        ),
    )


# =============================================================================
# 2. CARD PRINCIPAL — CALENDÁRIO INTELIGENTE (FLUXO | CALOR | EXTRATO)
# =============================================================================
def _build_fluxo_cell(
    grid_cell,
    summary: DayCellSummary | None,
    *,
    is_selected: bool,
    p: dict[str, Any],
    on_select_day: Callable[[date], Any] | None,
) -> ft.Container:
    """Constrói uma célula da grade 7 colunas no modo Fluxo (altura finita 58px)."""
    if not grid_cell.in_month:
        return ft.Container(
            data=f"cal_mobile_cell_out_{grid_cell.iso}",
            expand=1,
            height=58,
            border_radius=RADIUS_MD,
            bgcolor=p["cell_out_bg"],
            padding=pad(all_=5),
            content=ft.Column(
                spacing=0,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text(
                        str(grid_cell.day),
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=p["text_muted"],
                        max_lines=1,
                    ),
                ],
            ),
        )

    tem_fatura = bool(summary and summary.tem_fatura)
    fatura_aberta = bool(summary and summary.fatura_em_aberto)

    if is_selected:
        bg_cel = p["selected_cell_bg"]
        borda_cel = borda(2, p["selected_cell_border"])
        cor_dia = p["selected_day_text"]
        peso_dia = ft.FontWeight.BOLD
    elif fatura_aberta:
        bg_cel = p["cell_bg"]
        borda_cel = borda(1, p["invoice_cell_border"])
        cor_dia = p["invoice_day_text"]
        peso_dia = ft.FontWeight.W_600
    else:
        bg_cel = p["cell_bg"]
        borda_cel = p["cell_border_default"]
        cor_dia = p["text_primary"]
        peso_dia = ft.FontWeight.W_600

    topo_controls: list[ft.Control] = [
        ft.Text(
            str(grid_cell.day),
            size=11,
            weight=peso_dia,
            color=cor_dia,
            max_lines=1,
        )
    ]
    if tem_fatura:
        topo_controls.append(
            ft.Icon(
                ft.Icons.CREDIT_CARD_ROUNDED,
                size=11,
                color=p["secondary"],
            )
        )

    topo_row = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=0,
        controls=topo_controls,
    )

    col_controls: list[ft.Control] = [topo_row]

    primary_text = summary.primary_text if summary else ""
    primary_type = summary.primary_type if summary else None
    dot_types = summary.dot_types if summary else ()

    if primary_text:
        if primary_type == "saidas" and is_selected:
            val_cor = p["cell_value_colors"]["saidas_selected"]
        else:
            val_cor = p["cell_value_colors"].get(primary_type or "", p["text_primary"])

        base_controls: list[ft.Control] = [
            ft.Text(
                primary_text,
                size=10,
                weight=ft.FontWeight.W_600,
                color=val_cor,
                max_lines=1,
            )
        ]
        if len(dot_types) >= 2:
            dots = [
                ft.Container(
                    width=6,
                    height=6,
                    border_radius=RADIUS_FULL,
                    bgcolor=p["dot_colors"].get(dt_k, p["primary"]),
                )
                for dt_k in dot_types
            ]
            base_controls.append(
                ft.Row(
                    spacing=3,
                    tight=True,
                    controls=dots,
                )
            )
        col_controls.append(
            ft.Column(
                spacing=2,
                tight=True,
                controls=base_controls,
            )
        )

    return ft.Container(
        data=f"cal_mobile_cell_{grid_cell.iso}",
        expand=1,
        height=58,
        border_radius=RADIUS_MD,
        bgcolor=bg_cel,
        border=borda_cel,
        padding=pad(all_=5),
        ink=True,
        on_click=(lambda _, d=grid_cell.date: on_select_day(d)) if callable(on_select_day) else None,
        content=ft.Column(
            spacing=0,
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=col_controls,
        ),
    )


def _build_calor_cell(
    grid_cell,
    summary: DayCellSummary | None,
    *,
    is_selected: bool,
    is_dark: bool,
    p: dict[str, Any],
    on_select_day: Callable[[date], Any] | None,
) -> ft.Container:
    """Constrói uma célula da grade 7 colunas no modo Calor (Heatmap AUVP Dark & Light)."""
    if not grid_cell.in_month:
        return ft.Container(
            data=f"cal_mobile_heat_out_{grid_cell.iso}",
            expand=1,
            height=58,
            border_radius=RADIUS_MD,
            bgcolor=p["cell_out_bg"],
            padding=pad(all_=5),
            content=ft.Column(
                spacing=0,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Text(
                        str(grid_cell.day),
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=p["text_muted"],
                        max_lines=1,
                    ),
                ],
            ),
        )

    tier = int(summary.heatmap_tier) if summary else 0
    heat_style = get_heatmap_cell_style(tier, is_dark=is_dark)
    heat_text = summary.heatmap_text if summary else "-"
    tem_fatura = bool(summary and summary.tem_fatura)

    borda_cel = (
        borda(2, p["selected_cell_border"])
        if is_selected
        else (borda(1, p["invoice_cell_border"]) if (summary and summary.fatura_em_aberto) else p["cell_border_default"])
    )

    cor_ic_fat = "#FFFFFF" if (tier >= 3 and not is_dark) else p["secondary"]
    topo_controls: list[ft.Control] = [
        ft.Text(
            str(grid_cell.day),
            size=11,
            weight=ft.FontWeight.BOLD if is_selected else ft.FontWeight.W_600,
            color=heat_style["day_text"],
            max_lines=1,
        )
    ]
    if tem_fatura:
        topo_controls.append(
            ft.Icon(
                ft.Icons.CREDIT_CARD_ROUNDED,
                size=11,
                color=cor_ic_fat,
            )
        )

    return ft.Container(
        data=f"cal_mobile_cell_{grid_cell.iso}",
        expand=1,
        height=58,
        border_radius=RADIUS_MD,
        bgcolor=heat_style["bg"],
        border=borda_cel,
        padding=pad(all_=5),
        ink=True,
        on_click=(lambda _, d=grid_cell.date: on_select_day(d)) if callable(on_select_day) else None,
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


def _build_item_row_widget(
    item: DayDetailItem,
    *,
    p: dict[str, Any],
    on_click: Callable[[Any], Any] | None = None,
    data_id: str | None = None,
) -> ft.Container:
    """Linha padronizada de transação (Dia Selecionado e Extrato) com quadrado 32x32."""
    st = p["item_styles"].get(item.kind, p["item_styles"]["saida"])
    return ft.Container(
        data=data_id,
        padding=pad(v=8),
        ink=callable(on_click),
        on_click=on_click,
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
            controls=[
                ft.Row(
                    spacing=12,
                    expand=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            width=32,
                            height=32,
                            border_radius=RADIUS_MD,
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
                                    item.title,
                                    size=14,
                                    weight=ft.FontWeight.W_600,
                                    color=p["text_primary"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    item.subtitle,
                                    size=12,
                                    color=p["text_muted"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Text(
                    item.valor_text,
                    size=14,
                    weight=ft.FontWeight.W_600,
                    color=st["val_fg"],
                    max_lines=1,
                ),
            ],
        ),
    )


def _build_extrato_view(
    extrato_groups: list[ExtratoDayGroup],
    *,
    p: dict[str, Any],
    on_select_day: Callable[[date], Any] | None,
    on_edit_lancamento: Callable[[dict[str, Any]], Any] | None,
) -> ft.Column:
    """Modo Extrato: lista cronológica agrupada por data dentro do card do calendário."""
    if not extrato_groups:
        return ft.Column(
            data="cal_mobile_extrato_list",
            spacing=8,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    padding=pad(v=22, h=12),
                    alignment=ft.Alignment(0, 0),
                    content=ft.Column(
                        spacing=6,
                        tight=True,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.RECEIPT_LONG_OUTLINED, size=28, color=p["text_muted"]),
                            ft.Text(
                                "Nenhum lançamento para os filtros ativos",
                                size=13,
                                weight=ft.FontWeight.W_500,
                                color=p["text_muted"],
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ],
                    ),
                )
            ],
        )

    grupos_controls: list[ft.Control] = []
    for grp in extrato_groups:
        cor_saldo_grp = p["primary_text"] if grp.saldo_dia >= -0.005 else p["error_text"]
        cabecalho_grp = ft.Container(
            data=f"cal_mobile_extrato_day_{grp.iso}",
            padding=pad(h=10, v=6),
            border_radius=RADIUS_SM,
            bgcolor=p["summary_strip_bg"],
            border=p["summary_strip_border"],
            ink=callable(on_select_day),
            on_click=(lambda _, d=grp.date: on_select_day(d)) if callable(on_select_day) else None,
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Text(
                        grp.header_label,
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=p["text_primary"],
                        max_lines=1,
                    ),
                    ft.Text(
                        grp.saldo_dia_text,
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=cor_saldo_grp,
                        max_lines=1,
                    ),
                ],
            ),
        )

        itens_grp: list[ft.Control] = []
        for idx_i, it in enumerate(grp.items):
            if idx_i > 0:
                itens_grp.append(ft.Container(height=1, bgcolor=p["border"]))
            click_it = None
            if (not it.is_fatura) and callable(on_edit_lancamento) and it.raw.get("id"):
                click_it = lambda _, raw_it=it.raw: on_edit_lancamento(raw_it)
            elif callable(on_select_day):
                click_it = lambda _, d=grp.date: on_select_day(d)
            itens_grp.append(
                _build_item_row_widget(
                    it,
                    p=p,
                    on_click=click_it,
                    data_id=f"cal_mobile_extrato_item_{grp.iso}_{idx_i}",
                )
            )

        grupos_controls.append(
            ft.Column(
                spacing=4,
                tight=True,
                controls=[
                    cabecalho_grp,
                    ft.Column(spacing=0, tight=True, controls=itens_grp),
                ],
            )
        )

    return ft.Column(
        data="cal_mobile_extrato_list",
        spacing=10,
        tight=True,
        controls=grupos_controls,
    )


def _build_insights_footer(insights: MonthInsights, p: dict[str, Any]) -> ft.Container:
    """Rodapé único de 3 insights do mês: MÉDIA / DIA, MAIOR GASTO, DIAS SEM GASTO."""

    def _col_insight(titulo: str, valor: str, cor_val: str, data_id: str) -> ft.Container:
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
                        color=p["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        valor,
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

    return ft.Container(
        data="cal_mobile_insights_footer",
        border=ft.Border(top=ft.BorderSide(1, p["border"])),
        padding=pad(top=12),
        content=ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[
                _col_insight("MÉDIA / DIA", insights.media_dia_text, p["text_primary"], "cal_mobile_insight_media"),
                _col_insight("MAIOR GASTO", insights.maior_gasto_text, p["text_primary"], "cal_mobile_insight_maior"),
                _col_insight("DIAS SEM GASTO", insights.dias_sem_gasto_text, p["primary_text"], "cal_mobile_insight_sem_gasto"),
            ],
        ),
    )


def build_calendar_card(
    snapshot: MobileCalendarSnapshot,
    *,
    modo_calendario: str = "fluxo",
    selected_date: date | None = None,
    is_dark: bool = True,
    privacidade: bool = False,
    on_change_mode: Callable[[str], Any] | None = None,
    on_toggle_filter: Callable[[str], Any] | None = None,
    on_select_day: Callable[[date], Any] | None = None,
    on_edit_lancamento: Callable[[dict[str, Any]], Any] | None = None,
) -> ft.Container:
    """Constrói o Card Principal do Calendário Inteligente (3 modos + 4 filtros + 3 insights)."""
    p = _obter_paleta_calendario(is_dark)
    modo_norm = str(modo_calendario or "fluxo").strip().lower()
    if modo_norm not in ("fluxo", "calor", "extrato"):
        modo_norm = "fluxo"

    sel_iso = (selected_date or snapshot.selected_day.date).isoformat()

    # Linha 1: Controle segmentado 3 colunas [Fluxo | Calor | Extrato]
    botoes_modo: list[ft.Control] = []
    for chave_m, rotulo_m in _MODO_LABELS:
        ativo = modo_norm == chave_m
        botoes_modo.append(
            ft.Container(
                data=f"cal_mobile_mode_{chave_m}",
                expand=1,
                border_radius=RADIUS_SM,
                padding=pad(h=8, v=6),
                bgcolor=p["seg_active_bg"] if ativo else ft.Colors.TRANSPARENT,
                alignment=ft.Alignment(0, 0),
                ink=True,
                on_click=(lambda _, m=chave_m: on_change_mode(m)) if callable(on_change_mode) else None,
                content=ft.Text(
                    rotulo_m,
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["seg_active_fg"] if ativo else p["text_muted"],
                    max_lines=1,
                ),
            )
        )

    seletor_modos = ft.Container(
        data="cal_mobile_mode_segmented",
        border_radius=RADIUS_MD,
        bgcolor=p["seg_bg"],
        border=borda(1, p["border"]),
        padding=pad(all_=4),
        content=ft.Row(spacing=4, controls=botoes_modo),
    )

    # Linha 2: 4 Filtros Combináveis (scroll HIDDEN horizontal seguro, ZERO expand interno!)
    chips_controls: list[ft.Control] = []
    for chave_f in FILTROS_ORDEM:
        ativo_f = chave_f in snapshot.filtros_ativos
        cfg_f = p["chips"][chave_f]
        bg_chip = cfg_f["bg"] if ativo_f else p["card_high"]
        fg_chip = cfg_f["fg"] if ativo_f else p["text_muted"]
        dot_chip = cfg_f["dot"] if ativo_f else T.cor_com_opacidade(p["text_muted"], 0.45)
        borda_chip = None if ativo_f else borda(1, p["border"])

        chips_controls.append(
            ft.Container(
                data=f"cal_mobile_filter_{chave_f}",
                border_radius=RADIUS_FULL,
                bgcolor=bg_chip,
                border=borda_chip,
                padding=pad(h=9, v=5),
                ink=True,
                on_click=(lambda _, f=chave_f: on_toggle_filter(f)) if callable(on_toggle_filter) else None,
                content=ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            width=6,
                            height=6,
                            border_radius=RADIUS_FULL,
                            bgcolor=dot_chip,
                        ),
                        ft.Text(
                            _FILTRO_LABELS[chave_f],
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=fg_chip,
                            max_lines=1,
                        ),
                    ],
                ),
            )
        )

    linha_filtros = ft.Row(
        data="cal_mobile_filters_row",
        spacing=6,
        wrap=False,
        scroll=ft.ScrollMode.HIDDEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=chips_controls,
    )

    # Corpo central conforme o modo ativo
    if modo_norm == "extrato":
        corpo_calendario: ft.Control = _build_extrato_view(
            snapshot.extrato,
            p=p,
            on_select_day=on_select_day,
            on_edit_lancamento=on_edit_lancamento,
        )
    else:
        header_semana = ft.Row(
            spacing=4,
            controls=[
                ft.Container(
                    expand=1,
                    alignment=ft.Alignment(0, 0),
                    content=ft.Text(
                        dia_lbl,
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=p["text_muted"],
                        max_lines=1,
                    ),
                )
                for dia_lbl in DIAS_SEMANA_CURTOS
            ],
        )

        linhas_semanas: list[ft.Control] = []
        for semana in snapshot.weeks:
            celulas_row: list[ft.Control] = []
            for gcell in semana:
                sum_dia = snapshot.cells_by_iso.get(gcell.iso)
                is_sel = gcell.in_month and (gcell.iso == sel_iso)
                if modo_norm == "calor":
                    celulas_row.append(
                        _build_calor_cell(
                            gcell,
                            sum_dia,
                            is_selected=is_sel,
                            is_dark=is_dark,
                            p=p,
                            on_select_day=on_select_day,
                        )
                    )
                else:
                    celulas_row.append(
                        _build_fluxo_cell(
                            gcell,
                            sum_dia,
                            is_selected=is_sel,
                            p=p,
                            on_select_day=on_select_day,
                        )
                    )
            linhas_semanas.append(ft.Row(spacing=4, controls=celulas_row))

        corpo_calendario = ft.Column(
            data=f"cal_mobile_grid_{modo_norm}",
            spacing=6,
            tight=True,
            controls=[
                header_semana,
                ft.Column(spacing=4, tight=True, controls=linhas_semanas),
            ],
        )

    rodape_insights = _build_insights_footer(snapshot.insights, p)

    return ft.Container(
        data="cal_mobile_calendar_card",
        border_radius=RADIUS_XL,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        shadow=T.card_shadow(is_dark),
        padding=pad(all_=14),
        content=ft.Column(
            spacing=14,
            tight=True,
            controls=[
                seletor_modos,
                linha_filtros,
                corpo_calendario,
                rodape_insights,
            ],
        ),
    )


# =============================================================================
# 3. CARD "DIA SELECIONADO"
# =============================================================================
def build_selected_day_card(
    selected_day: SelectedDayDetail,
    *,
    is_dark: bool = True,
    privacidade: bool = False,
    on_add_lancamento: Callable[[date], Any] | None = None,
    on_view_extrato: Callable[[], Any] | None = None,
    on_edit_lancamento: Callable[[dict[str, Any]], Any] | None = None,
) -> ft.Container:
    """Constrói o Card 'Dia Selecionado' com '+ Lançar', faixa resumo, lista e link Extrato."""
    p = _obter_paleta_calendario(is_dark)

    btn_lancar = ft.Container(
        data="cal_mobile_btn_lancar",
        border_radius=RADIUS_FULL,
        bgcolor=p["primary_container"],
        border=borda(1, T.cor_com_opacidade(p["primary"], 0.30)),
        padding=pad(h=12, v=5),
        ink=True,
        on_click=(lambda _, d=selected_day.date: on_add_lancamento(d)) if callable(on_add_lancamento) else None,
        content=ft.Row(
            spacing=4,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.ADD_ROUNDED, size=14, color=p["primary_text"]),
                ft.Text(
                    "Lançar",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["primary_text"],
                    max_lines=1,
                ),
            ],
        ),
    )

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Text(
                selected_day.header_label,
                data="cal_mobile_selected_day_title",
                size=14,
                weight=ft.FontWeight.W_600,
                color=p["text_primary"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            btn_lancar,
        ],
    )

    cor_saldo_dia = p["primary_text"] if selected_day.saldo_dia >= -0.005 else p["error_text"]
    faixa_resumo = ft.Container(
        data="cal_mobile_selected_day_strip",
        border_radius=RADIUS_MD,
        bgcolor=p["summary_strip_bg"],
        border=p["summary_strip_border"],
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
                            color=p["text_primary"],
                            max_lines=1,
                        ),
                        ft.Text(
                            selected_day.saldo_dia_text,
                            data="cal_mobile_selected_day_saldo",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=cor_saldo_dia,
                            max_lines=1,
                        ),
                    ],
                ),
                ft.Text(
                    selected_day.qtd_label,
                    data="cal_mobile_selected_day_qtd",
                    size=11,
                    weight=ft.FontWeight.W_500,
                    color=p["text_muted"],
                    max_lines=1,
                ),
            ],
        ),
    )

    if not selected_day.items:
        lista_corpo: ft.Control = ft.Container(
            data="cal_mobile_selected_day_empty",
            padding=pad(v=18, h=8),
            alignment=ft.Alignment(0, 0),
            content=ft.Column(
                spacing=6,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.EVENT_AVAILABLE_OUTLINED, size=24, color=p["text_muted"]),
                    ft.Text(
                        "Nenhum lançamento neste dia",
                        size=13,
                        color=p["text_muted"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                ],
            ),
        )
    else:
        itens_ctrls: list[ft.Control] = []
        for idx_it, item in enumerate(selected_day.items):
            if idx_it > 0:
                itens_ctrls.append(ft.Container(height=1, bgcolor=p["border"]))
            click_fn = None
            if (not item.is_fatura) and callable(on_edit_lancamento) and item.raw.get("id"):
                click_fn = lambda _, raw_it=item.raw: on_edit_lancamento(raw_it)
            itens_ctrls.append(
                _build_item_row_widget(
                    item,
                    p=p,
                    on_click=click_fn,
                    data_id=f"cal_mobile_selected_item_{idx_it}",
                )
            )
        lista_corpo = ft.Column(
            data="cal_mobile_selected_day_items",
            spacing=0,
            tight=True,
            controls=itens_ctrls,
        )

    rodape_extrato = ft.Container(
        border=ft.Border(top=ft.BorderSide(1, p["border"])),
        padding=pad(top=10),
        alignment=ft.Alignment(0, 0),
        content=ft.Container(
            data="cal_mobile_link_extrato",
            padding=pad(h=8, v=4),
            border_radius=RADIUS_SM,
            ink=True,
            on_click=(lambda _: on_view_extrato()) if callable(on_view_extrato) else None,
            content=ft.Text(
                "Ver extrato completo do mês ›",
                size=12,
                weight=ft.FontWeight.W_600,
                color=p["primary_text"],
                text_align=ft.TextAlign.CENTER,
            ),
        ),
    )

    return ft.Container(
        data="cal_mobile_selected_day_card",
        border_radius=RADIUS_XL,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        shadow=T.card_shadow(is_dark),
        padding=pad(all_=16),
        content=ft.Column(
            spacing=12,
            tight=True,
            controls=[
                cabecalho,
                faixa_resumo,
                lista_corpo,
                rodape_extrato,
            ],
        ),
    )


# =============================================================================
# 4. MINI-CARD "PRÓXIMAS DESPESAS"
# =============================================================================
def build_upcoming_expenses_card(
    upcoming: UpcomingExpensesResult,
    *,
    is_dark: bool = True,
    privacidade: bool = False,
    expanded: bool = False,
    on_select_day: Callable[[date], Any] | None = None,
    on_toggle_ver_todas: Callable[[], Any] | None = None,
) -> ft.Container:
    """Constrói o Mini-Card 'Próximas Despesas' com salto direto para o dia no calendário."""
    p = _obter_paleta_calendario(is_dark)
    itens_visiveis = upcoming.all_items if expanded else upcoming.compact_items
    tem_mais = len(upcoming.all_items) > len(upcoming.compact_items)
    lbl_acao = "Mostrar menos" if (expanded and tem_mais) else "Ver todas ›"

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.SCHEDULE_ROUNDED, size=16, color=p["secondary"]),
                    ft.Text(
                        "Próximas Despesas",
                        size=14,
                        weight=ft.FontWeight.W_600,
                        color=p["text_primary"],
                        max_lines=1,
                    ),
                ],
            ),
            ft.Container(
                data="cal_mobile_upcoming_toggle",
                padding=pad(h=6, v=2),
                border_radius=RADIUS_SM,
                ink=True,
                on_click=(lambda _: on_toggle_ver_todas()) if callable(on_toggle_ver_todas) else None,
                content=ft.Text(
                    lbl_acao,
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=p["primary_text"],
                    max_lines=1,
                ),
            ),
        ],
    )

    if not itens_visiveis:
        corpo_proximas: ft.Control = ft.Container(
            data="cal_mobile_upcoming_empty",
            padding=pad(v=16, h=8),
            alignment=ft.Alignment(0, 0),
            content=ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED, size=18, color=p["primary_text"]),
                    ft.Text(
                        "Tudo quitado neste mês",
                        size=13,
                        weight=ft.FontWeight.W_500,
                        color=p["text_muted"],
                    ),
                ],
            ),
        )
    else:
        linhas_prox: list[ft.Control] = []
        for idx_p, up_item in enumerate(itens_visiveis):
            if idx_p > 0:
                linhas_prox.append(ft.Container(height=1, bgcolor=p["border"]))

            if up_item.is_cartao:
                badge_bg = p["secondary_container"]
                badge_fg = p["on_secondary_container"]
                icone_item = ft.Icon(ft.Icons.CREDIT_CARD_ROUNDED, size=15, color=p["secondary"])
            else:
                badge_bg = p["error_container"]
                badge_fg = p["on_error_container"]
                icone_item = ft.Icon(ft.Icons.HOME_OUTLINED, size=15, color=p["text_muted"])

            linhas_prox.append(
                ft.Container(
                    data=f"cal_mobile_upcoming_item_{idx_p}",
                    padding=pad(v=8),
                    ink=callable(on_select_day),
                    on_click=(lambda _, d=up_item.date: on_select_day(d)) if callable(on_select_day) else None,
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
                                        border_radius=RADIUS_FULL,
                                        bgcolor=badge_bg,
                                        content=ft.Text(
                                            up_item.date_badge,
                                            size=11,
                                            weight=ft.FontWeight.W_600,
                                            color=badge_fg,
                                            max_lines=1,
                                        ),
                                    ),
                                    icone_item,
                                    ft.Column(
                                        spacing=1,
                                        tight=True,
                                        expand=True,
                                        controls=[
                                            ft.Text(
                                                up_item.title,
                                                size=14,
                                                color=p["text_primary"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            ft.Text(
                                                up_item.tag,
                                                size=12,
                                                color=p["text_muted"],
                                                max_lines=1,
                                            ),
                                        ],
                                    ),
                                ],
                            ),
                            ft.Text(
                                up_item.valor_text,
                                size=14,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                                max_lines=1,
                            ),
                        ],
                    ),
                )
            )

        corpo_proximas = ft.Column(
            data="cal_mobile_upcoming_list",
            spacing=0,
            tight=True,
            controls=linhas_prox,
        )

    return ft.Container(
        data="cal_mobile_upcoming_card",
        border_radius=RADIUS_XL,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        shadow=T.card_shadow(is_dark),
        padding=pad(all_=14),
        content=ft.Column(
            spacing=8,
            tight=True,
            controls=[
                cabecalho,
                corpo_proximas,
            ],
        ),
    )


# =============================================================================
# SKELETON LEVE DE CARREGAMENTO INICIAL (ANTI-FREEZE)
# =============================================================================
def _build_loading_skeleton(is_dark: bool) -> list[ft.Control]:
    p = _obter_paleta_calendario(is_dark)

    def _box(h: float, w: float | None = None, r: int = RADIUS_SM) -> ft.Container:
        return ft.Container(
            width=w,
            height=max(1.0, float(h)),
            border_radius=r,
            bgcolor=p["card_high"],
        )

    return [
        ft.Container(
            data="cal_mobile_skeleton_hero",
            border_radius=RADIUS_XL,
            bgcolor=p["card_bg"],
            border=borda(1, p["border"]),
            padding=pad(all_=16),
            content=ft.Column(
                spacing=12,
                tight=True,
                controls=[
                    _box(14, 120),
                    _box(32, 190),
                    _box(4, None, RADIUS_FULL),
                    ft.Row(
                        spacing=10,
                        controls=[
                            ft.Container(expand=1, content=_box(28)),
                            ft.Container(expand=1, content=_box(28)),
                            ft.Container(expand=1, content=_box(28)),
                        ],
                    ),
                ],
            ),
        ),
        ft.Container(
            data="cal_mobile_skeleton_grid",
            border_radius=RADIUS_XL,
            bgcolor=p["card_bg"],
            border=borda(1, p["border"]),
            padding=pad(all_=14),
            content=ft.Column(
                spacing=10,
                tight=True,
                controls=[
                    _box(32, None, RADIUS_MD),
                    _box(26, None, RADIUS_FULL),
                    _box(220, None, RADIUS_MD),
                ],
            ),
        ),
    ]


# =============================================================================
# CONTROLADOR STATEFUL DA TELA MOBILE (SEM ESTADO GLOBAL MUTÁVEL)
# =============================================================================
class CalendarioMobileController:
    """
    Controlador reativo isolado por sessão/instância do Calendário Mobile.
    Atualiza modo de saldo, modo de visualização (Fluxo/Calor/Extrato),
    os 4 filtros combináveis, dia selecionado e privacidade instantaneamente
    em memória (ZERO reload de banco, ZERO flicker).
    """

    def __init__(
        self,
        *,
        page: ft.Page | None = None,
        ano: int | None = None,
        mes: int | None = None,
        selected_date: date | None = None,
        modo_saldo: str = "movimento",
        modo_calendario: str = "fluxo",
        filtros_ativos: Iterable[str] | None = None,
        privacidade: bool = False,
        is_dark: bool | None = None,
        pacote_calendario: dict[str, Any] | None = None,
        reference_date: date | None = None,
        on_add_lancamento: Callable[[date], Any] | None = None,
        on_edit_lancamento: Callable[[dict[str, Any]], Any] | None = None,
        on_modo_saldo_change: Callable[[str], Any] | None = None,
        compact_upcoming_limit: int = 4,
    ) -> None:
        self.page = page
        hoje_ref = reference_date or date.today()
        a_init = int(ano or hoje_ref.year)
        m_init = max(1, min(12, int(mes or hoje_ref.month)))
        sel_init = (
            _parse_date_safe(selected_date, resolve_default_selected_date(a_init, m_init, hoje_ref))
            if selected_date is not None
            else resolve_default_selected_date(a_init, m_init, hoje_ref)
        )
        dark_init = (
            bool(is_dark)
            if is_dark is not None
            else (T.obter_tema_sessao(page) == "dark" if page is not None else bool(T.IS_DARK))
        )

        self.state = CalendarioMobileState(
            ano=a_init,
            mes=m_init,
            selected_date=sel_init,
            modo_saldo=normalize_modo_saldo(modo_saldo),
            modo_calendario=str(modo_calendario or "fluxo").strip().lower(),
            filtros_ativos=set(normalize_filtros(filtros_ativos)),
            privacidade=bool(privacidade),
            mostrar_todas_proximas=False,
            is_dark=dark_init,
            carregando=False,
        )
        self.pacote_calendario: dict[str, Any] = dict(pacote_calendario) if isinstance(pacote_calendario, dict) else {}
        self.reference_date: date | None = reference_date
        self.compact_upcoming_limit: int = max(1, int(compact_upcoming_limit or 4))

        self.on_add_lancamento = on_add_lancamento
        self.on_edit_lancamento = on_edit_lancamento
        self.on_modo_saldo_change = on_modo_saldo_change

        self.last_snapshot: MobileCalendarSnapshot | None = None
        self.root: ft.Column = ft.Column(
            data="calendario_mobile_root",
            spacing=12,
            controls=[],
        )
        self.render(atualizar_ui=False)

    def _safe_update_root(self) -> None:
        try:
            self.root.update()
        except Exception:
            if self.page is not None:
                try:
                    self.page.update()
                except Exception:
                    pass

    def set_loading(self, carregando: bool, *, atualizar_ui: bool = True) -> None:
        self.state.carregando = bool(carregando)
        self.render(atualizar_ui=atualizar_ui)

    def set_data(
        self,
        pacote_calendario: dict[str, Any] | None,
        *,
        ano: int | None = None,
        mes: int | None = None,
        selected_date: date | None = None,
        privacidade: bool | None = None,
        is_dark: bool | None = None,
        carregando: bool = False,
        atualizar_ui: bool = True,
    ) -> MobileCalendarSnapshot:
        self.pacote_calendario = dict(pacote_calendario) if isinstance(pacote_calendario, dict) else {}
        if ano is not None:
            self.state.ano = int(ano)
        if mes is not None:
            self.state.mes = max(1, min(12, int(mes)))

        # Mantém selected_date válido dentro do mês ativo
        if selected_date is not None:
            self.state.selected_date = _parse_date_safe(
                selected_date,
                resolve_default_selected_date(self.state.ano, self.state.mes, self.reference_date),
            )
        elif (
            self.state.selected_date.year != self.state.ano
            or self.state.selected_date.month != self.state.mes
        ):
            self.state.selected_date = resolve_default_selected_date(
                self.state.ano,
                self.state.mes,
                self.reference_date,
            )

        if privacidade is not None:
            self.state.privacidade = bool(privacidade)
        if is_dark is not None:
            self.state.is_dark = bool(is_dark)
        self.state.carregando = bool(carregando)
        return self.render(atualizar_ui=atualizar_ui)

    def set_modo_saldo(self, novo_modo: str) -> None:
        norm = normalize_modo_saldo(novo_modo)
        if self.state.modo_saldo == norm:
            return
        self.state.modo_saldo = norm
        if callable(self.on_modo_saldo_change):
            try:
                self.on_modo_saldo_change(norm)
            except Exception as ex:
                print(f"[CalendarioMobile] Aviso ao persistir modo_saldo: {_sec.sanitizar_mensagem_log(ex)}")
        self.render(atualizar_ui=True)

    def set_modo_calendario(self, novo_modo: str) -> None:
        m = str(novo_modo or "fluxo").strip().lower()
        if m not in ("fluxo", "calor", "extrato"):
            m = "fluxo"
        if self.state.modo_calendario == m:
            return
        self.state.modo_calendario = m
        self.render(atualizar_ui=True)

    def toggle_filtro(self, filtro: str) -> None:
        f = str(filtro or "").strip().lower()
        if f not in FILTROS_PADRAO:
            return
        if f in self.state.filtros_ativos:
            self.state.filtros_ativos.discard(f)
        else:
            self.state.filtros_ativos.add(f)
        self.render(atualizar_ui=True)

    def select_day(self, target_date: date | str) -> None:
        dt = _parse_date_safe(target_date, self.state.selected_date)
        if dt.year != self.state.ano or dt.month != self.state.mes:
            return
        self.state.selected_date = dt
        self.render(atualizar_ui=True)

    def set_privacidade(self, oculto: bool) -> None:
        self.state.privacidade = bool(oculto)
        self.render(atualizar_ui=True)

    def jump_to_today(self, today_date: date | None = None) -> None:
        hoje_ref = today_date or self.reference_date or date.today()
        self.state.ano = hoje_ref.year
        self.state.mes = hoje_ref.month
        self.state.selected_date = hoje_ref
        self.render(atualizar_ui=True)

    def toggle_ver_todas_proximas(self) -> None:
        snap = self.last_snapshot
        if snap is not None and len(snap.upcoming.all_items) > len(snap.upcoming.compact_items):
            self.state.mostrar_todas_proximas = not self.state.mostrar_todas_proximas
            self.render(atualizar_ui=True)
            return
        # Quando todas já estão visíveis, alterna para o Extrato para visão completa do mês
        self.state.modo_calendario = "extrato"
        self.render(atualizar_ui=True)

    def _ao_clicar_lancar(self, target_date: date) -> None:
        if callable(self.on_add_lancamento):
            self.on_add_lancamento(target_date)

    def _ao_clicar_ver_extrato(self) -> None:
        self.set_modo_calendario("extrato")

    def render(self, *, atualizar_ui: bool = True) -> MobileCalendarSnapshot:
        snap = build_mobile_calendar_snapshot(
            self.pacote_calendario,
            self.state.ano,
            self.state.mes,
            selected_date=self.state.selected_date,
            modo_saldo=self.state.modo_saldo,
            filtros_ativos=self.state.filtros_ativos,
            privacidade=self.state.privacidade,
            reference_date=self.reference_date,
            compact_upcoming_limit=self.compact_upcoming_limit,
        )
        self.last_snapshot = snap

        if self.state.carregando and not self.pacote_calendario:
            controles: list[ft.Control] = [
                *_build_loading_skeleton(self.state.is_dark),
                ft.Container(height=16, data="cal_mobile_bottom_spacer"),
            ]
        else:
            hero_card = build_hero_card(
                snap.hero,
                is_dark=self.state.is_dark,
                privacidade=self.state.privacidade,
                on_toggle_modo_saldo=self.set_modo_saldo,
            )
            cal_card = build_calendar_card(
                snap,
                modo_calendario=self.state.modo_calendario,
                selected_date=self.state.selected_date,
                is_dark=self.state.is_dark,
                privacidade=self.state.privacidade,
                on_change_mode=self.set_modo_calendario,
                on_toggle_filter=self.toggle_filtro,
                on_select_day=self.select_day,
                on_edit_lancamento=self.on_edit_lancamento,
            )
            dia_card = build_selected_day_card(
                snap.selected_day,
                is_dark=self.state.is_dark,
                privacidade=self.state.privacidade,
                on_add_lancamento=self._ao_clicar_lancar,
                on_view_extrato=self._ao_clicar_ver_extrato,
                on_edit_lancamento=self.on_edit_lancamento,
            )
            prox_card = build_upcoming_expenses_card(
                snap.upcoming,
                is_dark=self.state.is_dark,
                privacidade=self.state.privacidade,
                expanded=self.state.mostrar_todas_proximas,
                on_select_day=self.select_day,
                on_toggle_ver_todas=self.toggle_ver_todas_proximas,
            )
            controles = [
                hero_card,
                cal_card,
                dia_card,
                prox_card,
                ft.Container(height=16, data="cal_mobile_bottom_spacer"),
            ]

        self.root.controls = controles
        if atualizar_ui:
            self._safe_update_root()
        return snap


# =============================================================================
# ENTRYPOINTS PÚBLICOS DE CONVENIÊNCIA
# =============================================================================
def construir_calendario_mobile(**kwargs: Any) -> CalendarioMobileController:
    """Cria e retorna um `CalendarioMobileController` pronto para acoplar ao Shell."""
    return CalendarioMobileController(**kwargs)


def build_calendario_mobile_body(
    pacote_calendario: dict[str, Any] | None,
    ano: int,
    mes: int,
    *,
    selected_date: date | None = None,
    modo_saldo: str = "movimento",
    modo_calendario: str = "fluxo",
    filtros_ativos: Iterable[str] | None = None,
    privacidade: bool = False,
    is_dark: bool = True,
    reference_date: date | None = None,
    on_add_lancamento: Callable[[date], Any] | None = None,
    on_edit_lancamento: Callable[[dict[str, Any]], Any] | None = None,
    on_modo_saldo_change: Callable[[str], Any] | None = None,
) -> ft.Column:
    """Construtor direto (retorna o `ft.Column` raiz) útil para previews e testes."""
    ctrl = CalendarioMobileController(
        ano=ano,
        mes=mes,
        selected_date=selected_date,
        modo_saldo=modo_saldo,
        modo_calendario=modo_calendario,
        filtros_ativos=filtros_ativos,
        privacidade=privacidade,
        is_dark=is_dark,
        pacote_calendario=pacote_calendario,
        reference_date=reference_date,
        on_add_lancamento=on_add_lancamento,
        on_edit_lancamento=on_edit_lancamento,
        on_modo_saldo_change=on_modo_saldo_change,
    )
    ctrl.root._controller = ctrl
    return ctrl.root
