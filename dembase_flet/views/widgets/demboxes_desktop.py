"""
=============================================================================
DemBase v3 — views/widgets/demboxes_desktop.py  (Flet 1.0.1)
Tela dedicada "DemBoxes" Desktop (`width >= 1024px`, Dark & Light Mode),
100% fiel aos protótipos Stitch Desktop e à paridade visual de
"Contas & Cartões Desktop":
  1. Barra de Subtítulo + Ações em 1 linha (`+ Quitar Dívida` | `+ Novo DemBox`)
  2. Linha de 4 KPIs compactos iguais (`Total Guardado`, `Faturas de Cartão`,
     `Caixinhas Mensais`, `Metas & Dívidas`) sem truncamento
  3. Barra de Filtros em Pílulas com contagem dinâmica:
     `Todos (N)` | `Faturas (N)` | `Mensais (N)` | `Metas & Dívidas (N)`
  4. 3 Seções em Grade de 3 Colunas (`Row(wrap=False)` com 3 slots `expand=1`,
     padding com `Container(expand=1)` invisível para alinhamento perfeito):
     - Seção 1 — Faturas de Cartão (chips inline `"Criar p/ fatura:"` com
       trava WCAG de luminância + CTA dinâmico `Pagar Fatura` / `+ Guardar`
       + menu rápido `Movimentar ⌄`)
     - Seção 2 — Caixinhas Mensais (metadados em 1 única linha limpa,
       `Raio-X ›`, `+ Abastecer` / `- Gastar`, card fantasma `Nova Caixinha Mensal`)
     - Seção 3 — Metas & Dívidas (título completo sem cortar, `Guardado` vs `Meta`,
       `Raio-X · Parcelas ›`, `+ Guardar` / `Movimentar ⌄`, card fantasma
       `+ Nova Meta ou Dívida`)

Blindagem Flet 1.0.1 Anti-Gray-Box:
  - ZERO `expand` dentro de `wrap=True` ou ancestrais roláveis.
  - ZERO `expand=True` vertical dentro de `Column(scroll=...)`.
  - Dimensões sempre finitas e não-negativas, `ProgressBar` clamped em `[0.0, 1.0]`.
  - ZERO `None` em `controls=[...]` e ZERO literais hex de 8 dígitos.
  - Isolamento total por instância (multi-usuário safe).
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Iterable

import flet as ft

from core import theme as T
from core.demboxes_mobile_logic import (
    DESKTOP_TAB_LABELS,
    TABS_ORDEM,
    CardActionItem,
    DemBoxesHeroVM,
    DemBoxesMobileSnapshot,
    DemBoxSectionVM,
    EligibleFaturaCardVM,
    FaturaCardVM,
    MensalCardVM,
    MetaDividaCardVM,
    build_demboxes_mobile_snapshot,
    clamp_ratio,
    normalize_tab,
    resolve_safe_accent_color,
    resolve_safe_chip_colors,
)
from core import security as _sec
from core.theme import (
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    borda,
    pad,
)


# =============================================================================
# ÍCONES E PALETA DESKTOP STITCH (DARK & LIGHT MODE)
# =============================================================================
_MAPA_ICONES_DESKTOP: dict[str, Any] = {
    "two_wheeler": ft.Icons.TWO_WHEELER_ROUNDED,
    "home": ft.Icons.HOME_ROUNDED,
    "person": ft.Icons.PERSON_ROUNDED,
    "handshake": ft.Icons.HANDSHAKE_ROUNDED,
    "warning": ft.Icons.WARNING_AMBER_ROUNDED,
    "directions_car": ft.Icons.DIRECTIONS_CAR_ROUNDED,
    "credit_card": ft.Icons.CREDIT_CARD_ROUNDED,
    "shopping_cart": ft.Icons.SHOPPING_CART_ROUNDED,
    "local_gas_station": ft.Icons.LOCAL_GAS_STATION_ROUNDED,
    "local_pharmacy": ft.Icons.LOCAL_PHARMACY_ROUNDED,
    "celebration": ft.Icons.CELEBRATION_ROUNDED,
    "savings": ft.Icons.SAVINGS_ROUNDED,
    "flag": ft.Icons.FLAG_ROUNDED,
    "inventory_2": ft.Icons.INVENTORY_2_ROUNDED,
    "track_changes": ft.Icons.TRACK_CHANGES_ROUNDED,
    "autorenew": ft.Icons.AUTORENEW_ROUNDED,
}

_SECTION_ICONS: dict[str, Any] = {
    "faturas": ft.Icons.CREDIT_CARD_ROUNDED,
    "mensais": ft.Icons.AUTORENEW_ROUNDED,
    "metas": ft.Icons.TRACK_CHANGES_ROUNDED,
}

_ACTION_ICONS: dict[str, Any] = {
    "guardar": ft.Icons.ADD_CIRCLE_OUTLINE_ROUNDED,
    "retirar": ft.Icons.OUTPUT_ROUNDED,
    "mover": ft.Icons.SWAP_HORIZ_ROUNDED,
    "pagar_fatura": ft.Icons.PAYMENTS_ROUNDED,
    "abater": ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
    "editar": ft.Icons.EDIT_OUTLINED,
    "historico": ft.Icons.HISTORY_ROUNDED,
    "excluir": ft.Icons.DELETE_OUTLINE_ROUNDED,
}


def _resolver_icone(nome: str | None, fallback: Any = ft.Icons.INVENTORY_2_ROUNDED) -> Any:
    chave = str(nome or "").strip().lower()
    return _MAPA_ICONES_DESKTOP.get(chave, fallback)


def _obter_paleta_desktop(is_dark: bool) -> dict[str, Any]:
    """Tokens visuais exatos Stitch Desktop Dark & Light Mode."""
    if is_dark:
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "card_bg": "#141B26",
            "card_high": "#1C2534",
            "ghost_bg": T.cor_com_opacidade("#141B26", 0.50),
            "border": "#222D3D",
            "border_variant": "#2E3B4E",
            "text_primary": "#F3F4F6",
            "text_muted": "#9CA3AF",
            "primary": "#10B981",
            "primary_text": "#10B981",
            "on_primary": "#052E1E",
            "primary_container": "#0E2923",
            "on_primary_container": "#34D399",
            "secondary": "#F59E0B",
            "secondary_text": "#F59E0B",
            "secondary_container": "#2A1F0D",
            "on_secondary_container": "#FBBF24",
            "error": "#EF4444",
            "error_text": "#F87171",
            "error_container": "#2B1418",
            "on_error_container": "#F87171",
            "info": "#3B82F6",
            "info_text": "#60A5FA",
            "purple": "#A78BFA",
            "purple_text": "#A78BFA",
            "purple_container": T.cor_com_opacidade("#A78BFA", 0.16),
            "tab_active_bg": "#10B981",
            "tab_active_fg": "#052E1E",
            "btn_primary_bg": "#10B981",
            "btn_primary_fg": "#052E1E",
            "card_tint_alpha": 0.13,
            "icon_bg_alpha": 0.16,
        }

    return {
        "is_dark": False,
        "bg": "#F4F6F9",
        "card_bg": "#FFFFFF",
        "card_high": "#F1F5F9",
        "ghost_bg": T.cor_com_opacidade("#FFFFFF", 0.70),
        "border": "#E5E7EB",
        "border_variant": "#CBD5E1",
        "text_primary": "#0F172A",
        "text_muted": "#475569",
        "primary": "#059669",
        "primary_text": "#065F46",
        "on_primary": "#FFFFFF",
        "primary_container": "#ECFDF5",
        "on_primary_container": "#065F46",
        "secondary": "#D97706",
        "secondary_text": "#92400E",
        "secondary_container": "#FEF3C7",
        "on_secondary_container": "#92400E",
        "error": "#DC2626",
        "error_text": "#DC2626",
        "error_container": "#FEE2E2",
        "on_error_container": "#991B1B",
        "info": "#2563EB",
        "info_text": "#1D4ED8",
        "purple": "#6D28D9",
        "purple_text": "#6D28D9",
        "purple_container": T.cor_com_opacidade("#7C3AED", 0.10),
        "tab_active_bg": "#047857",
        "tab_active_fg": "#FFFFFF",
        "btn_primary_bg": "#047857",
        "btn_primary_fg": "#FFFFFF",
        "card_tint_alpha": 0.09,
        "icon_bg_alpha": 0.12,
    }


def _tone_colors(tone: str, p: dict[str, Any]) -> tuple[str, str, str]:
    t = str(tone or "neutral").strip().lower()
    if t == "success":
        return (
            p["primary_container"],
            p["on_primary_container"],
            T.cor_com_opacidade(p["primary"], 0.30),
        )
    if t == "warning":
        return (
            p["secondary_container"],
            p["on_secondary_container"],
            T.cor_com_opacidade(p["secondary"], 0.35),
        )
    if t in ("error", "danger"):
        return (
            p["error_container"],
            p["on_error_container"],
            T.cor_com_opacidade(p["error"], 0.35),
        )
    if t == "info":
        return (
            T.cor_com_opacidade(p["info"], 0.14 if p["is_dark"] else 0.10),
            p["info_text"],
            T.cor_com_opacidade(p["info"], 0.30),
        )
    if t == "purple":
        return (
            p["purple_container"],
            p["purple_text"],
            T.cor_com_opacidade(p["purple"], 0.30),
        )
    if t == "primary":
        return (
            p["primary_container"],
            p["on_primary_container"],
            T.cor_com_opacidade(p["primary"], 0.30),
        )
    return (p["card_high"], p["text_muted"], p["border"])


def _tone_accent(tone: str, p: dict[str, Any]) -> str:
    t = str(tone or "neutral").strip().lower()
    if t in ("primary", "success"):
        return p["primary_text"]
    if t == "warning":
        return p["secondary_text"]
    if t in ("error", "danger"):
        return p["error_text"]
    if t == "info":
        return p["info_text"]
    if t == "purple":
        return p["purple_text"]
    return p["text_primary"]


# =============================================================================
# ESTADO ISOLADO POR INSTÂNCIA (MULTI-USUÁRIO SAFE)
# =============================================================================
@dataclass
class DemBoxesDesktopState:
    tab_ativa: str = "todos"
    privacidade: bool = False
    is_dark: bool = True
    carregando: bool = False


# =============================================================================
# 1. BARRA DE SUBTÍTULO + AÇÕES (PARIDADE COM CONTAS & CARTÕES DESKTOP)
# =============================================================================
def build_desktop_header_bar(
    *,
    is_dark: bool = True,
    on_quitar_divida: Callable[[], Any] | None = None,
    on_novo_box: Callable[[], Any] | None = None,
) -> ft.Row:
    p = _obter_paleta_desktop(is_dark)

    btn_quitar_divida = ft.Container(
        data="demboxes_desktop_btn_quitar_divida",
        height=40,
        padding=pad(h=16, v=0),
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        border_radius=RADIUS_MD,
        alignment=ft.Alignment(0, 0),
        ink=callable(on_quitar_divida),
        on_click=(lambda _: on_quitar_divida()) if callable(on_quitar_divida) else None,
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(
                    ft.Icons.TRACK_CHANGES_ROUNDED,
                    size=17,
                    color=p["secondary"],
                ),
                ft.Text(
                    "+ Quitar Dívida",
                    size=13.5,
                    weight=ft.FontWeight.W_600,
                    color=p["text_primary"],
                    max_lines=1,
                ),
            ],
        ),
    )

    btn_novo_box = ft.Container(
        data="demboxes_desktop_btn_novo_box",
        height=40,
        padding=pad(h=16, v=0),
        bgcolor=p["btn_primary_bg"],
        border_radius=RADIUS_MD,
        alignment=ft.Alignment(0, 0),
        ink=callable(on_novo_box),
        on_click=(lambda _: on_novo_box()) if callable(on_novo_box) else None,
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.ADD_ROUNDED, size=18, color=p["btn_primary_fg"]),
                ft.Text(
                    "Novo DemBox",
                    size=13.5,
                    weight=ft.FontWeight.W_600,
                    color=p["btn_primary_fg"],
                    max_lines=1,
                ),
            ],
        ),
    )

    return ft.Row(
        data="demboxes_desktop_header_bar",
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=16,
        controls=[
            ft.Container(
                expand=True,
                content=ft.Text(
                    "Separe dinheiro para faturas, provisões mensais e metas em um só lugar",
                    data="demboxes_desktop_subtitle",
                    size=13.5,
                    color=p["text_muted"],
                    max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ),
            ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[btn_quitar_divida, btn_novo_box],
            ),
        ],
    )


# =============================================================================
# 2. LINHA DE 4 KPIs COMPACTOS (MESMA ALTURA E ACABAMENTO DE CONTAS & CARTÕES)
# =============================================================================
def build_desktop_kpis_row(
    hero: DemBoxesHeroVM,
    *,
    is_dark: bool = True,
    on_select_tab: Callable[[str], Any] | None = None,
) -> ft.Row:
    p = _obter_paleta_desktop(is_dark)
    sombra = T.card_shadow(is_dark)

    def _kpi_card(
        *,
        data_id: str,
        titulo: str,
        valor_str: str,
        subtitulo: str,
        icone: Any,
        cor_valor: str,
        cor_icone: str,
        cor_icone_bg: str,
        cor_gradiente: str,
        tab_target: str | None = None,
    ) -> ft.Container:
        clicavel = bool(tab_target and callable(on_select_tab))
        return ft.Container(
            data=data_id,
            expand=1,
            height=118,
            bgcolor=p["card_bg"],
            gradient=T.build_kpi_subtle_gradient(cor_gradiente, is_dark),
            border_radius=RADIUS_LG,
            border=borda(1, p["border"]),
            shadow=sombra,
            padding=ft.Padding.symmetric(horizontal=18, vertical=16),
            ink=clicavel,
            on_click=(lambda _, t=tab_target: on_select_tab(t)) if clicavel else None,
            content=ft.Column(
                spacing=6,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Text(
                                titulo,
                                size=12,
                                weight=ft.FontWeight.W_500,
                                color=p["text_muted"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Container(
                                width=32,
                                height=32,
                                border_radius=RADIUS_SM,
                                bgcolor=cor_icone_bg,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Icon(icone, size=17, color=cor_icone),
                            ),
                        ],
                    ),
                    ft.Text(
                        valor_str,
                        data=f"{data_id}_value",
                        size=24,
                        weight=ft.FontWeight.BOLD,
                        color=cor_valor,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        subtitulo,
                        data=f"{data_id}_subtitle",
                        size=12,
                        color=p["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        )

    cor_total = p["error_text"] if hero.eh_negativo else p["primary_text"]

    return ft.Row(
        data="demboxes_desktop_kpis_row",
        spacing=16,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[
            _kpi_card(
                data_id="demboxes_desktop_kpi_total",
                titulo="Total Guardado",
                valor_str=hero.total_guardado_text,
                subtitulo=hero.ativos_label,
                icone=ft.Icons.SAVINGS_ROUNDED,
                cor_valor=cor_total,
                cor_icone=p["primary"] if is_dark else p["on_primary_container"],
                cor_icone_bg=p["primary_container"],
                cor_gradiente="#10B981" if is_dark else "#059669",
                tab_target="todos",
            ),
            _kpi_card(
                data_id="demboxes_desktop_kpi_faturas",
                titulo="Faturas de Cartão",
                valor_str=hero.subtotal_faturas_full_text,
                subtitulo=hero.kpi_faturas_subtitle,
                icone=ft.Icons.CREDIT_CARD_ROUNDED,
                cor_valor=p["secondary_text"],
                cor_icone=p["secondary"] if is_dark else p["on_secondary_container"],
                cor_icone_bg=p["secondary_container"],
                cor_gradiente="#F59E0B" if is_dark else "#D97706",
                tab_target="faturas",
            ),
            _kpi_card(
                data_id="demboxes_desktop_kpi_mensais",
                titulo="Caixinhas Mensais",
                valor_str=hero.subtotal_mensais_full_text,
                subtitulo=hero.kpi_mensais_subtitle,
                icone=ft.Icons.AUTORENEW_ROUNDED,
                cor_valor=p["text_primary"],
                cor_icone=p["primary"] if is_dark else p["on_primary_container"],
                cor_icone_bg=p["primary_container"],
                cor_gradiente="#10B981" if is_dark else "#059669",
                tab_target="mensais",
            ),
            _kpi_card(
                data_id="demboxes_desktop_kpi_metas",
                titulo="Metas & Dívidas",
                valor_str=hero.subtotal_metas_full_text,
                subtitulo=hero.kpi_metas_subtitle,
                icone=ft.Icons.TRACK_CHANGES_ROUNDED,
                cor_valor=p["purple_text"],
                cor_icone=p["purple_text"],
                cor_icone_bg=p["purple_container"],
                cor_gradiente="#8B5CF6" if is_dark else "#7C3AED",
                tab_target="metas",
            ),
        ],
    )


# =============================================================================
# 3. BARRA DE FILTROS EM PÍLULAS (1 LINHA COM CONTAGEM DINÂMICA)
# =============================================================================
def build_desktop_filter_pills(
    tab_ativa: str = "todos",
    *,
    tab_counts: dict[str, int] | None = None,
    is_dark: bool = True,
    on_select_tab: Callable[[str], Any] | None = None,
) -> ft.Row:
    p = _obter_paleta_desktop(is_dark)
    tab_norm = normalize_tab(tab_ativa)
    counts = tab_counts or {}

    pills: list[ft.Control] = []
    for tab_key in TABS_ORDEM:
        ativo = tab_norm == tab_key
        qtd = int(counts.get(tab_key, 0) or 0)
        rotulo = f"{DESKTOP_TAB_LABELS[tab_key]} ({qtd})"
        pills.append(
            ft.Container(
                data=f"demboxes_desktop_tab_{tab_key}",
                border_radius=RADIUS_FULL,
                padding=pad(h=16, v=7),
                bgcolor=p["tab_active_bg"] if ativo else ft.Colors.TRANSPARENT,
                alignment=ft.Alignment(0, 0),
                ink=True,
                on_click=(lambda _, k=tab_key: on_select_tab(k)) if callable(on_select_tab) else None,
                content=ft.Text(
                    rotulo,
                    size=12.5,
                    weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                    color=p["tab_active_fg"] if ativo else p["text_muted"],
                    max_lines=1,
                ),
            )
        )

    bar = ft.Container(
        data="demboxes_desktop_filter_tabs",
        border_radius=RADIUS_FULL,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        padding=pad(all_=4),
        content=ft.Row(
            spacing=4,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=pills,
        ),
    )

    return ft.Row(
        alignment=ft.MainAxisAlignment.START,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[bar],
    )


# =============================================================================
# 4. HELPERS COMPARTILHADOS DE SEÇÃO, GRADE 3 COLUNAS, CARD SHELL E MENUS
# =============================================================================
def _build_3col_grid(cards: list[ft.Control], *, data_id: str) -> ft.Column:
    """
    Organiza cards em grade exata de 3 colunas (Flet 1.0.1 Anti-Gray-Box):
    - Cada linha é um `ft.Row(wrap=False, spacing=16)` com 3 slots `expand=1`.
    - Colunas sobrando na última linha recebem `ft.Container(expand=1)` invisível
      para manter alinhamento perfeito de 1/3 de largura sem esticar o último card.
    """
    rows: list[ft.Control] = []
    for i in range(0, len(cards), 3):
        chunk = cards[i : i + 3]
        slots: list[ft.Control] = [ft.Container(expand=1, content=c) for c in chunk]
        while len(slots) < 3:
            slots.append(ft.Container(expand=1))
        rows.append(
            ft.Row(
                data=f"{data_id}_row_{i // 3}",
                spacing=16,
                vertical_alignment=ft.CrossAxisAlignment.START,
                controls=slots,
            )
        )

    return ft.Column(
        data=data_id,
        spacing=16,
        controls=rows,
    )


def _build_desktop_card_shell(
    *,
    data_id: str,
    accent_color: str,
    is_dark: bool,
    p: dict[str, Any],
    children: list[ft.Control],
) -> ft.Container:
    """Casca padrão Desktop (radius=18, padding=16, degradê vertical só no topo)."""
    cor_tint = resolve_safe_accent_color(accent_color, is_dark=is_dark)
    return ft.Container(
        data=data_id,
        border_radius=18,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        shadow=T.card_shadow(is_dark),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Container(
            padding=pad(all_=16),
            gradient=ft.LinearGradient(
                begin=ft.Alignment(0, -1),
                end=ft.Alignment(0, 1),
                colors=[
                    T.cor_com_opacidade(cor_tint, p["card_tint_alpha"]),
                    T.cor_com_opacidade(p["card_bg"], 0.0),
                    T.cor_com_opacidade(p["card_bg"], 0.0),
                ],
                stops=[0.0, 0.45, 1.0],
            ),
            content=ft.Column(
                spacing=14,
                tight=True,
                controls=children,
            ),
        ),
    )


def _build_desktop_icon_box(icone: Any, color: str, is_dark: bool, p: dict[str, Any]) -> ft.Container:
    safe_cor = resolve_safe_accent_color(color, is_dark=is_dark)
    return ft.Container(
        width=34,
        height=34,
        border_radius=10,
        bgcolor=T.cor_com_opacidade(safe_cor, p["icon_bg_alpha"]),
        alignment=ft.Alignment(0, 0),
        content=ft.Icon(icone, size=18, color=safe_cor),
    )


def _build_popup_menu_items(
    actions: Iterable[CardActionItem],
    *,
    data_prefix: str,
    p: dict[str, Any],
    on_select: Callable[[str], Any] | None = None,
) -> list[ft.PopupMenuItem]:
    items: list[ft.PopupMenuItem] = []
    for act in actions:
        cor_item = _tone_accent(act.tone, p) if act.enabled else p["text_muted"]
        ic_item = _ACTION_ICONS.get(act.key, ft.Icons.CIRCLE_OUTLINED)
        items.append(
            ft.PopupMenuItem(
                data=f"{data_prefix}_item_{act.key}",
                disabled=(not act.enabled),
                on_click=(
                    (lambda _, k=act.key: on_select(k))
                    if (act.enabled and callable(on_select))
                    else None
                ),
                content=ft.Row(
                    spacing=8,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ic_item, size=16, color=cor_item),
                        ft.Text(
                            act.label,
                            size=13,
                            weight=ft.FontWeight.W_500,
                            color=cor_item,
                            max_lines=1,
                        ),
                    ],
                ),
            )
        )
    return items


def _build_more_menu(
    actions: Iterable[CardActionItem],
    *,
    data_id: str,
    tooltip: str,
    p: dict[str, Any],
    on_select: Callable[[str], Any] | None = None,
) -> ft.PopupMenuButton:
    return ft.PopupMenuButton(
        data=data_id,
        tooltip=tooltip,
        padding=0,
        bgcolor=p["card_bg"],
        menu_position=ft.PopupMenuPosition.UNDER,
        content=ft.Container(
            width=28,
            height=28,
            border_radius=RADIUS_SM,
            alignment=ft.Alignment(0, 0),
            content=ft.Icon(ft.Icons.MORE_HORIZ_ROUNDED, size=18, color=p["text_muted"]),
        ),
        items=_build_popup_menu_items(actions, data_prefix=data_id, p=p, on_select=on_select),
    )


def _build_movimentar_button(
    actions: Iterable[CardActionItem],
    *,
    data_id: str,
    tooltip: str,
    p: dict[str, Any],
    on_select: Callable[[str], Any] | None = None,
    expand_slot: int | None = None,
) -> ft.PopupMenuButton:
    """Botão secundário 'Movimentar ⌄' (height=38, radius=12) com menu rápido Desktop."""
    btn_visual = ft.Container(
        height=38,
        padding=pad(h=14, v=0),
        border_radius=RADIUS_MD,
        bgcolor=p["card_high"],
        border=borda(1, p["border"]),
        alignment=ft.Alignment(0, 0),
        content=ft.Row(
            spacing=4,
            tight=True,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    "Movimentar",
                    size=12.5,
                    weight=ft.FontWeight.W_600,
                    color=p["text_primary"],
                    max_lines=1,
                ),
                ft.Icon(
                    ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED,
                    size=16,
                    color=p["text_muted"],
                ),
            ],
        ),
    )
    kwargs: dict[str, Any] = {
        "data": data_id,
        "tooltip": tooltip,
        "padding": 0,
        "bgcolor": p["card_bg"],
        "menu_position": ft.PopupMenuPosition.UNDER,
        "content": btn_visual,
        "items": _build_popup_menu_items(actions, data_prefix=data_id, p=p, on_select=on_select),
    }
    if expand_slot is not None and isinstance(expand_slot, int) and expand_slot >= 1:
        kwargs["expand"] = expand_slot
    return ft.PopupMenuButton(**kwargs)


def _build_progress_bar(progress: float, *, color: str, p: dict[str, Any], data_id: str) -> ft.ProgressBar:
    return ft.ProgressBar(
        data=data_id,
        value=clamp_ratio(progress),
        color=color,
        bgcolor=p["card_high"],
        height=5,
        border_radius=RADIUS_FULL,
    )


def build_desktop_section_header(
    section: DemBoxSectionVM,
    *,
    is_dark: bool = True,
    on_criar_fatura_cartao: Callable[[dict[str, Any]], Any] | None = None,
) -> ft.Row:
    """Cabeçalho de seção Desktop em 1 linha (+ faixa inline 'Criar p/ fatura:' na Seção 1)."""
    p = _obter_paleta_desktop(is_dark)
    cor_icone = section.accent_dark if is_dark else section.accent_light
    if section.key == "faturas":
        cor_sub = p["secondary_text"]
    elif section.key == "mensais":
        cor_sub = p["primary_text"]
    else:
        cor_sub = p["purple_text"]

    qtd_label = "1 ativa" if section.count == 1 else f"{section.count} ativas"

    bloco_esq = ft.Row(
        spacing=8,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Icon(
                _SECTION_ICONS.get(section.key, ft.Icons.INVENTORY_2_ROUNDED),
                size=19,
                color=cor_icone,
            ),
            ft.Text(
                section.title,
                size=16,
                weight=ft.FontWeight.W_600,
                color=p["text_primary"],
                max_lines=1,
            ),
            ft.Container(
                data=f"demboxes_desktop_section_count_{section.key}",
                padding=pad(h=10, v=2),
                border_radius=RADIUS_FULL,
                bgcolor=p["card_bg"],
                border=borda(1, p["border"]),
                content=ft.Text(
                    qtd_label,
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["text_muted"],
                    max_lines=1,
                ),
            ),
            ft.Text(
                section.subtotal_full_text,
                data=f"demboxes_desktop_section_subtotal_{section.key}",
                size=14,
                weight=ft.FontWeight.W_600,
                color=cor_sub,
                max_lines=1,
            ),
        ],
    )

    header_controls: list[ft.Control] = [bloco_esq]

    if section.key == "faturas" and section.show_eligible_strip:
        lbl_criar = ft.Text(
            "Criar p/ fatura:",
            size=12,
            weight=ft.FontWeight.W_600,
            color=p["text_muted"],
            max_lines=1,
            no_wrap=True,
        )
        chip_controls: list[ft.Control] = []
        for idx, card in enumerate(section.eligible_cards):
            chip_pal = resolve_safe_chip_colors(card.cor, is_dark=is_dark)
            chip_controls.append(
                ft.Container(
                    data=f"demboxes_desktop_eligible_chip_{card.cartao_id or idx}",
                    padding=ft.Padding.symmetric(horizontal=10, vertical=4),
                    border_radius=999,
                    bgcolor=chip_pal["bg"],
                    border=borda(1, chip_pal["border"]),
                    ink=True,
                    tooltip=f"Criar DemBox Fatura para {card.nome}",
                    on_click=(
                        (lambda _, raw=card.raw: on_criar_fatura_cartao(raw))
                        if callable(on_criar_fatura_cartao)
                        else None
                    ),
                    content=ft.Text(
                        card.chip_label,
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=chip_pal["fg"],
                        max_lines=1,
                        no_wrap=True,
                    ),
                )
            )

        if len(chip_controls) > 4:
            chips_row_or_list: list[ft.Control] = [
                lbl_criar,
                ft.Container(
                    width=360,
                    height=28,
                    content=ft.Row(
                        data="demboxes_desktop_eligible_scroll_row",
                        tight=True,
                        height=28,
                        scroll=ft.ScrollMode.HIDDEN,
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=chip_controls,
                    ),
                ),
            ]
        else:
            chips_row_or_list = [lbl_criar, *chip_controls]

        faixa_elegiveis = ft.Container(
            data="demboxes_desktop_eligible_strip",
            border_radius=14,
            bgcolor=p["card_bg"],
            border=borda(1, p["border"]),
            padding=ft.Padding.symmetric(horizontal=12, vertical=6),
            content=ft.Row(
                spacing=6,
                wrap=False,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=chips_row_or_list,
            ),
        )
        header_controls.append(faixa_elegiveis)

    return ft.Row(
        data=f"demboxes_desktop_section_header_{section.key}",
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        wrap=False,
        spacing=12,
        controls=header_controls,
    )


def build_desktop_ghost_card(
    *,
    data_id: str,
    label: str,
    is_dark: bool = True,
    on_click: Callable[[], Any] | None = None,
) -> ft.Container:
    """Card fantasma discreto ao final das grades de Mensais e Metas & Dívidas."""
    p = _obter_paleta_desktop(is_dark)
    return ft.Container(
        data=data_id,
        height=204,
        border_radius=18,
        bgcolor=p["ghost_bg"],
        border=borda(1.2, p["border_variant"]),
        alignment=ft.Alignment(0, 0),
        padding=pad(all_=16),
        ink=callable(on_click),
        on_click=(lambda _: on_click()) if callable(on_click) else None,
        content=ft.Column(
            spacing=10,
            tight=True,
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    width=40,
                    height=40,
                    border_radius=RADIUS_FULL,
                    bgcolor=p["card_high"],
                    border=borda(1, p["border"]),
                    alignment=ft.Alignment(0, 0),
                    content=ft.Icon(ft.Icons.ADD_ROUNDED, size=20, color=p["text_muted"]),
                ),
                ft.Text(
                    label,
                    size=13.5,
                    weight=ft.FontWeight.W_600,
                    color=p["text_muted"],
                    text_align=ft.TextAlign.CENTER,
                    max_lines=2,
                ),
            ],
        ),
    )


# =============================================================================
# 5. CARD ARQUÉTIPO 1 — FATURA DE CARTÃO (DESKTOP)
# =============================================================================
def build_desktop_fatura_card(
    vm: FaturaCardVM,
    *,
    is_dark: bool = True,
    on_action: Callable[[str, dict[str, Any]], Any] | None = None,
) -> ft.Container:
    p = _obter_paleta_desktop(is_dark)
    cor_tint = vm.cor or (p["primary"] if vm.is_covered else p["secondary"])
    cor_barra = p["primary"] if vm.is_covered else (p["error"] if vm.is_risk else p["secondary"])
    cor_valor = p["primary_text"] if vm.is_covered else p["text_primary"]

    def _emit(act_key: str) -> None:
        if callable(on_action):
            on_action(act_key, vm.raw)

    badge_bg, badge_fg, badge_bd = _tone_colors(vm.status_badge_tone, p)
    badge_status = ft.Container(
        data=f"demboxes_desktop_fatura_badge_{vm.id}",
        padding=pad(h=9, v=3),
        border_radius=RADIUS_FULL,
        bgcolor=badge_bg,
        border=borda(1, badge_bd),
        content=ft.Text(
            vm.status_badge_text,
            size=11,
            weight=ft.FontWeight.W_600,
            color=badge_fg,
            max_lines=1,
        ),
    )

    menu_btn = _build_more_menu(
        vm.menu_actions,
        data_id=f"demboxes_desktop_fatura_menu_{vm.id}",
        tooltip=f"Opções de {vm.nome}",
        p=p,
        on_select=_emit,
    )

    # Topo: ícone à esquerda; à direita Row 1 (título + badge + •••) e Row 2 (subtítulo 1 linha inteira)
    topo = ft.Row(
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[
            _build_desktop_icon_box(
                _resolver_icone(vm.icone, ft.Icons.CREDIT_CARD_ROUNDED),
                vm.cor,
                is_dark,
                p,
            ),
            ft.Column(
                spacing=3,
                tight=True,
                expand=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=6,
                        controls=[
                            ft.Text(
                                vm.nome,
                                size=15,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Row(
                                spacing=4,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[badge_status, menu_btn],
                            ),
                        ],
                    ),
                    ft.Text(
                        vm.subtitle,
                        data=f"demboxes_desktop_fatura_subtitle_{vm.id}",
                        size=11.5,
                        color=p["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        ],
    )

    meio_controls: list[ft.Control] = [
        ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.END,
            spacing=8,
            controls=[
                ft.Text(
                    vm.guardado_text,
                    data=f"demboxes_desktop_fatura_guardado_{vm.id}",
                    size=24,
                    weight=ft.FontWeight.BOLD,
                    color=cor_valor,
                    max_lines=1,
                ),
                ft.Text(
                    vm.de_fatura_text,
                    data=f"demboxes_desktop_fatura_total_{vm.id}",
                    size=12,
                    color=p["text_muted"],
                    max_lines=1,
                ),
            ],
        ),
        _build_progress_bar(
            vm.progress,
            color=cor_barra,
            p=p,
            data_id=f"demboxes_desktop_fatura_progress_{vm.id}",
        ),
    ]
    if vm.reembolso_label:
        meio_controls.append(
            ft.Text(
                vm.reembolso_label,
                size=11,
                weight=ft.FontWeight.W_600,
                color=p["info_text"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )

    meio = ft.Column(spacing=8, tight=True, controls=meio_controls)

    primary_icon = (
        ft.Icons.PAYMENTS_ROUNDED
        if vm.primary_action == "pagar_fatura"
        else ft.Icons.ADD_ROUNDED
    )
    btn_primario = ft.Container(
        data=f"demboxes_desktop_fatura_primary_{vm.id}",
        expand=1,
        height=38,
        border_radius=RADIUS_MD,
        bgcolor=p["btn_primary_bg"],
        alignment=ft.Alignment(0, 0),
        ink=True,
        on_click=lambda _: _emit(vm.primary_action),
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(primary_icon, size=15, color=p["btn_primary_fg"]),
                ft.Text(
                    vm.primary_label,
                    size=12.5,
                    weight=ft.FontWeight.W_600,
                    color=p["btn_primary_fg"],
                    max_lines=1,
                ),
            ],
        ),
    )

    btn_movimentar = _build_movimentar_button(
        vm.movimentar_actions,
        data_id=f"demboxes_desktop_fatura_movimentar_{vm.id}",
        tooltip=f"Movimentar {vm.nome}",
        p=p,
        on_select=_emit,
    )

    rodape = ft.Row(
        data=f"demboxes_desktop_fatura_actions_{vm.id}",
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[btn_primario, btn_movimentar],
    )

    return _build_desktop_card_shell(
        data_id=f"demboxes_desktop_fatura_card_{vm.id}",
        accent_color=cor_tint,
        is_dark=is_dark,
        p=p,
        children=[topo, meio, rodape],
    )


# =============================================================================
# 6. CARD ARQUÉTIPO 2 — CAIXINHA MENSAL (DESKTOP)
# =============================================================================
def build_desktop_mensal_card(
    vm: MensalCardVM,
    *,
    is_dark: bool = True,
    on_action: Callable[[str, dict[str, Any]], Any] | None = None,
) -> ft.Container:
    p = _obter_paleta_desktop(is_dark)
    cor_card = vm.cor or p["primary"]
    cor_barra = p["error"] if vm.disponivel < -0.005 else p["primary"]
    cor_val = p["error_text"] if vm.disponivel < -0.005 else p["text_primary"]

    def _emit(act_key: str) -> None:
        if callable(on_action):
            on_action(act_key, vm.raw)

    badge_bg, badge_fg, badge_bd = _tone_colors(vm.badge_tone, p)
    badge_status = ft.Container(
        data=f"demboxes_desktop_mensal_badge_{vm.id}",
        padding=pad(h=9, v=3),
        border_radius=RADIUS_FULL,
        bgcolor=badge_bg,
        border=borda(1, badge_bd),
        content=ft.Text(
            vm.badge_text,
            size=11,
            weight=ft.FontWeight.W_600,
            color=badge_fg,
            max_lines=1,
        ),
    )

    menu_btn = _build_more_menu(
        vm.menu_actions,
        data_id=f"demboxes_desktop_mensal_menu_{vm.id}",
        tooltip=f"Opções de {vm.nome}",
        p=p,
        on_select=_emit,
    )

    # Linha única de metadados com largura total disponível (sem quebrar "Santander" para linha 2)
    topo = ft.Row(
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[
            _build_desktop_icon_box(
                _resolver_icone(vm.icone, ft.Icons.INVENTORY_2_ROUNDED),
                cor_card,
                is_dark,
                p,
            ),
            ft.Column(
                spacing=3,
                tight=True,
                expand=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=6,
                        controls=[
                            ft.Text(
                                vm.nome,
                                size=15,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Row(
                                spacing=4,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[badge_status, menu_btn],
                            ),
                        ],
                    ),
                    ft.Text(
                        vm.metadata_line,
                        data=f"demboxes_desktop_mensal_meta_{vm.id}",
                        size=11.5,
                        color=p["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        ],
    )

    link_raio_x = ft.Container(
        data=f"demboxes_desktop_mensal_raiox_{vm.id}",
        padding=pad(h=4, v=2),
        border_radius=RADIUS_SM,
        ink=True,
        on_click=lambda _: _emit("raio_x"),
        content=ft.Text(
            vm.raio_x_label,
            size=12,
            weight=ft.FontWeight.W_600,
            color=p["primary_text"],
            max_lines=1,
        ),
    )

    meio = ft.Column(
        spacing=6,
        tight=True,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.END,
                spacing=8,
                controls=[
                    ft.Text(
                        vm.disponivel_text,
                        data=f"demboxes_desktop_mensal_valor_{vm.id}",
                        size=24,
                        weight=ft.FontWeight.BOLD,
                        color=cor_val,
                        max_lines=1,
                    ),
                    link_raio_x,
                ],
            ),
            ft.Text(
                vm.support_line,
                data=f"demboxes_desktop_mensal_support_{vm.id}",
                size=12,
                color=p["text_muted"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            _build_progress_bar(
                vm.progress,
                color=cor_barra,
                p=p,
                data_id=f"demboxes_desktop_mensal_progress_{vm.id}",
            ),
        ],
    )

    btn_abastecer = ft.Container(
        data=f"demboxes_desktop_mensal_abastecer_{vm.id}",
        expand=1,
        height=38,
        border_radius=RADIUS_MD,
        bgcolor=p["primary_container"],
        border=borda(1, T.cor_com_opacidade(p["primary"], 0.30 if is_dark else 0.25)),
        alignment=ft.Alignment(0, 0),
        ink=True,
        on_click=lambda _: _emit(vm.primary_action),
        content=ft.Text(
            vm.primary_label,
            size=12.5,
            weight=ft.FontWeight.W_600,
            color=p["on_primary_container"],
            max_lines=1,
        ),
    )

    btn_gastar = ft.Container(
        data=f"demboxes_desktop_mensal_gastar_{vm.id}",
        expand=1,
        height=38,
        border_radius=RADIUS_MD,
        bgcolor=p["error_container"],
        border=borda(1, T.cor_com_opacidade(p["error"], 0.30 if is_dark else 0.25)),
        alignment=ft.Alignment(0, 0),
        ink=True,
        on_click=lambda _: _emit(vm.secondary_action),
        content=ft.Text(
            vm.secondary_label,
            size=12.5,
            weight=ft.FontWeight.W_600,
            color=p["on_error_container"],
            max_lines=1,
        ),
    )

    rodape = ft.Row(
        data=f"demboxes_desktop_mensal_actions_{vm.id}",
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[btn_abastecer, btn_gastar],
    )

    return _build_desktop_card_shell(
        data_id=f"demboxes_desktop_mensal_card_{vm.id}",
        accent_color=cor_card,
        is_dark=is_dark,
        p=p,
        children=[topo, meio, rodape],
    )


# =============================================================================
# 7. CARD ARQUÉTIPO 3 — META / DÍVIDA ACUMULATIVA (DESKTOP)
# =============================================================================
def build_desktop_meta_divida_card(
    vm: MetaDividaCardVM,
    *,
    is_dark: bool = True,
    on_action: Callable[[str, dict[str, Any]], Any] | None = None,
) -> ft.Container:
    p = _obter_paleta_desktop(is_dark)
    cor_card = vm.cor or (p["secondary"] if vm.is_debt else p["purple"])
    cor_barra = p["primary"] if vm.is_completed else (p["secondary"] if vm.is_debt else p["purple"])

    def _emit(act_key: str) -> None:
        if callable(on_action):
            on_action(act_key, vm.raw)

    menu_btn = _build_more_menu(
        vm.menu_actions,
        data_id=f"demboxes_desktop_meta_menu_{vm.id}",
        tooltip=f"Opções de {vm.nome}",
        p=p,
        on_select=_emit,
    )

    topo = ft.Row(
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[
            _build_desktop_icon_box(
                _resolver_icone(
                    vm.icone,
                    ft.Icons.PERSON_ROUNDED if vm.is_debt else ft.Icons.FLAG_ROUNDED,
                ),
                cor_card,
                is_dark,
                p,
            ),
            ft.Column(
                spacing=3,
                tight=True,
                expand=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=6,
                        controls=[
                            ft.Text(
                                vm.nome,
                                data=f"demboxes_desktop_meta_title_{vm.id}",
                                size=15,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            menu_btn,
                        ],
                    ),
                    ft.Text(
                        vm.metadata_line,
                        data=f"demboxes_desktop_meta_meta_{vm.id}",
                        size=11.5,
                        color=p["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        ],
    )

    links_controls: list[ft.Control] = [
        ft.Container(
            data=f"demboxes_desktop_meta_raiox_{vm.id}",
            padding=pad(h=3, v=2),
            border_radius=RADIUS_SM,
            ink=True,
            on_click=lambda _: _emit("raio_x"),
            content=ft.Text(
                "Raio-X" if vm.show_parcelas else "Raio-X ›",
                size=12,
                weight=ft.FontWeight.W_600,
                color=p["primary_text"],
                max_lines=1,
            ),
        ),
    ]
    if vm.show_parcelas:
        links_controls.extend(
            [
                ft.Text("·", size=12, color=p["text_muted"]),
                ft.Container(
                    data=f"demboxes_desktop_meta_parcelas_{vm.id}",
                    padding=pad(h=3, v=2),
                    border_radius=RADIUS_SM,
                    ink=True,
                    on_click=lambda _: _emit("parcelas"),
                    content=ft.Text(
                        "Parcelas ›",
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=p["primary_text"],
                        max_lines=1,
                    ),
                ),
            ]
        )

    meio = ft.Column(
        spacing=6,
        tight=True,
        controls=[
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.END,
                spacing=8,
                controls=[
                    ft.Column(
                        spacing=1,
                        tight=True,
                        controls=[
                            ft.Text("Guardado", size=11, weight=ft.FontWeight.W_600, color=p["text_muted"]),
                            ft.Text(
                                vm.guardado_text,
                                data=f"demboxes_desktop_meta_guardado_{vm.id}",
                                size=24,
                                weight=ft.FontWeight.BOLD,
                                color=p["text_primary"],
                                max_lines=1,
                            ),
                        ],
                    ),
                    ft.Column(
                        spacing=1,
                        tight=True,
                        horizontal_alignment=ft.CrossAxisAlignment.END,
                        controls=[
                            ft.Text("Meta", size=11, weight=ft.FontWeight.W_600, color=p["text_muted"]),
                            ft.Text(
                                vm.meta_text,
                                data=f"demboxes_desktop_meta_alvo_{vm.id}",
                                size=15,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                                max_lines=1,
                            ),
                        ],
                    ),
                ],
            ),
            _build_progress_bar(
                vm.progress,
                color=cor_barra,
                p=p,
                data_id=f"demboxes_desktop_meta_progress_{vm.id}",
            ),
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Container(
                        expand=True,
                        content=ft.Text(
                            vm.progress_subtitle,
                            data=f"demboxes_desktop_meta_subtitle_{vm.id}",
                            size=12,
                            color=p["text_muted"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ),
                    ft.Row(
                        spacing=2,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=links_controls,
                    ),
                ],
            ),
        ],
    )

    btn_guardar = ft.Container(
        data=f"demboxes_desktop_meta_guardar_{vm.id}",
        expand=1,
        height=38,
        border_radius=RADIUS_MD,
        bgcolor=p["btn_primary_bg"],
        alignment=ft.Alignment(0, 0),
        ink=True,
        on_click=lambda _: _emit(vm.primary_action),
        content=ft.Text(
            vm.primary_label,
            size=12.5,
            weight=ft.FontWeight.W_600,
            color=p["btn_primary_fg"],
            max_lines=1,
        ),
    )

    btn_movimentar = _build_movimentar_button(
        vm.movimentar_actions,
        data_id=f"demboxes_desktop_meta_movimentar_{vm.id}",
        tooltip=f"Movimentar {vm.nome}",
        p=p,
        on_select=_emit,
        expand_slot=1,
    )

    rodape = ft.Row(
        data=f"demboxes_desktop_meta_actions_{vm.id}",
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[btn_guardar, btn_movimentar],
    )

    return _build_desktop_card_shell(
        data_id=f"demboxes_desktop_meta_card_{vm.id}",
        accent_color=cor_card,
        is_dark=is_dark,
        p=p,
        children=[topo, meio, rodape],
    )


# =============================================================================
# 8. EMPTY STATE & SKELETON DESKTOP (ANTI-FREEZE)
# =============================================================================
def _build_desktop_empty_state(
    title: str,
    subtitle: str,
    *,
    tab_ativa: str,
    is_dark: bool,
    on_novo_box: Callable[[], Any] | None = None,
    on_nova_mensal: Callable[[], Any] | None = None,
    on_nova_meta_divida: Callable[[], Any] | None = None,
) -> ft.Container:
    p = _obter_paleta_desktop(is_dark)

    if tab_ativa == "mensais" and callable(on_nova_mensal):
        cta_label = "+ Nova Caixinha Mensal"
        cta_fn = on_nova_mensal
    elif tab_ativa == "metas" and callable(on_nova_meta_divida):
        cta_label = "+ Nova Meta ou Dívida"
        cta_fn = on_nova_meta_divida
    else:
        cta_label = "+ Novo DemBox"
        cta_fn = on_novo_box

    body_controls: list[ft.Control] = [
        ft.Container(
            width=48,
            height=48,
            border_radius=RADIUS_LG,
            bgcolor=p["card_high"],
            alignment=ft.Alignment(0, 0),
            content=ft.Icon(ft.Icons.INVENTORY_2_OUTLINED, size=24, color=p["text_muted"]),
        ),
        ft.Text(
            title,
            size=15,
            weight=ft.FontWeight.BOLD,
            color=p["text_primary"],
            text_align=ft.TextAlign.CENTER,
        ),
        ft.Text(
            subtitle,
            size=13,
            color=p["text_muted"],
            text_align=ft.TextAlign.CENTER,
        ),
    ]
    if callable(cta_fn):
        body_controls.append(
            ft.Container(
                data="demboxes_desktop_empty_cta",
                height=38,
                padding=pad(h=18, v=0),
                border_radius=RADIUS_MD,
                bgcolor=p["btn_primary_bg"],
                alignment=ft.Alignment(0, 0),
                ink=True,
                on_click=lambda _: cta_fn(),
                content=ft.Text(
                    cta_label,
                    size=13,
                    weight=ft.FontWeight.W_600,
                    color=p["btn_primary_fg"],
                    max_lines=1,
                ),
            )
        )

    return ft.Container(
        data="demboxes_desktop_empty_state",
        border_radius=18,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        padding=pad(h=24, v=32),
        alignment=ft.Alignment(0, 0),
        content=ft.Column(
            spacing=10,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=body_controls,
        ),
    )


def _build_desktop_loading_skeleton(is_dark: bool) -> list[ft.Control]:
    p = _obter_paleta_desktop(is_dark)

    def _box(h: float, w: float | None = None, r: int = RADIUS_SM) -> ft.Container:
        return ft.Container(
            width=w,
            height=max(1.0, float(h)),
            border_radius=r,
            bgcolor=p["card_high"],
        )

    kpis_skel = ft.Row(
        data="demboxes_desktop_skeleton_kpis",
        spacing=16,
        controls=[
            ft.Container(
                expand=1,
                height=118,
                border_radius=RADIUS_LG,
                bgcolor=p["card_bg"],
                border=borda(1, p["border"]),
                padding=pad(all_=16),
                content=ft.Column(
                    spacing=10,
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[_box(14, 110), _box(26, 150), _box(12, 95)],
                ),
            )
            for _ in range(4)
        ],
    )

    cards_skel = ft.Row(
        data="demboxes_desktop_skeleton_cards",
        spacing=16,
        controls=[
            ft.Container(
                expand=1,
                border_radius=18,
                bgcolor=p["card_bg"],
                border=borda(1, p["border"]),
                padding=pad(all_=16),
                content=ft.Column(
                    spacing=12,
                    tight=True,
                    controls=[
                        _box(32, 180),
                        _box(24, 130),
                        _box(5, None, RADIUS_FULL),
                        ft.Row(
                            spacing=8,
                            controls=[
                                ft.Container(expand=1, content=_box(38, None, RADIUS_MD)),
                                ft.Container(expand=1, content=_box(38, None, RADIUS_MD)),
                            ],
                        ),
                    ],
                ),
            )
            for _ in range(3)
        ],
    )
    return [kpis_skel, cards_skel]


# =============================================================================
# 9. CONTROLADOR STATEFUL DESKTOP (ISOLADO POR INSTÂNCIA)
# =============================================================================
class DemBoxesDesktopController:
    """
    Controlador reativo isolado por sessão/instância do DemBoxes Desktop.
    Alterna entre as 4 abas e Modo Privacidade (Olhinho) instantaneamente
    em memória sem recarregar do banco.
    """

    def __init__(
        self,
        *,
        page: ft.Page | None = None,
        caixinhas: Iterable[dict[str, Any]] | None = None,
        boxes_fatura: Iterable[dict[str, Any]] | None = None,
        cartoes: Iterable[dict[str, Any]] | None = None,
        cartoes_sem_box: Iterable[dict[str, Any]] | None = None,
        potes: Iterable[dict[str, Any]] | None = None,
        contas: Iterable[dict[str, Any]] | None = None,
        tab_ativa: str = "todos",
        privacidade: bool = False,
        is_dark: bool | None = None,
        reference_date: date | None = None,
        on_novo_box: Callable[[], Any] | None = None,
        on_quitar_divida: Callable[[], Any] | None = None,
        on_nova_mensal: Callable[[], Any] | None = None,
        on_nova_meta_divida: Callable[[], Any] | None = None,
        on_criar_fatura_cartao: Callable[[dict[str, Any]], Any] | None = None,
        on_fatura_action: Callable[[str, dict[str, Any]], Any] | None = None,
        on_mensal_action: Callable[[str, dict[str, Any]], Any] | None = None,
        on_meta_action: Callable[[str, dict[str, Any]], Any] | None = None,
        on_tab_change: Callable[[str], Any] | None = None,
    ) -> None:
        self.page = page
        dark_init = (
            bool(is_dark)
            if is_dark is not None
            else (T.obter_tema_sessao(page) == "dark" if page is not None else bool(T.IS_DARK))
        )

        self.state = DemBoxesDesktopState(
            tab_ativa=normalize_tab(tab_ativa),
            privacidade=bool(privacidade),
            is_dark=dark_init,
            carregando=False,
        )
        self.caixinhas: list[dict[str, Any]] = list(caixinhas or [])
        self.boxes_fatura: list[dict[str, Any]] = list(boxes_fatura or [])
        self.cartoes: list[dict[str, Any]] | None = list(cartoes) if cartoes is not None else None
        self.cartoes_sem_box: list[dict[str, Any]] | None = (
            list(cartoes_sem_box) if cartoes_sem_box is not None else None
        )
        self.potes: list[dict[str, Any]] = list(potes or [])
        self.contas: list[dict[str, Any]] = list(contas or [])
        self.reference_date: date | None = reference_date

        self.on_novo_box = on_novo_box
        self.on_quitar_divida = on_quitar_divida or on_novo_box
        self.on_nova_mensal = on_nova_mensal or on_novo_box
        self.on_nova_meta_divida = on_nova_meta_divida or self.on_quitar_divida
        self.on_criar_fatura_cartao = on_criar_fatura_cartao
        self.on_fatura_action = on_fatura_action
        self.on_mensal_action = on_mensal_action
        self.on_meta_action = on_meta_action
        self.on_tab_change = on_tab_change

        self.last_snapshot: DemBoxesMobileSnapshot | None = None
        self.root: ft.Column = ft.Column(
            data="demboxes_desktop_root",
            spacing=20,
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
        *,
        caixinhas: Iterable[dict[str, Any]] | None = None,
        boxes_fatura: Iterable[dict[str, Any]] | None = None,
        cartoes: Iterable[dict[str, Any]] | None = None,
        cartoes_sem_box: Iterable[dict[str, Any]] | None = None,
        potes: Iterable[dict[str, Any]] | None = None,
        contas: Iterable[dict[str, Any]] | None = None,
        privacidade: bool | None = None,
        is_dark: bool | None = None,
        carregando: bool = False,
        atualizar_ui: bool = True,
    ) -> DemBoxesMobileSnapshot:
        if caixinhas is not None:
            self.caixinhas = list(caixinhas)
        if boxes_fatura is not None:
            self.boxes_fatura = list(boxes_fatura)
        if cartoes is not None:
            self.cartoes = list(cartoes)
        if cartoes_sem_box is not None:
            self.cartoes_sem_box = list(cartoes_sem_box)
        if potes is not None:
            self.potes = list(potes)
        if contas is not None:
            self.contas = list(contas)
        if privacidade is not None:
            self.state.privacidade = bool(privacidade)
        if is_dark is not None:
            self.state.is_dark = bool(is_dark)
        self.state.carregando = bool(carregando)
        return self.render(atualizar_ui=atualizar_ui)

    def set_tab(self, nova_tab: str) -> None:
        norm = normalize_tab(nova_tab)
        if self.state.tab_ativa == norm:
            return
        self.state.tab_ativa = norm
        if callable(self.on_tab_change):
            try:
                self.on_tab_change(norm)
            except Exception as ex:
                print(f"[DemBoxesDesktop] Aviso em on_tab_change: {_sec.sanitizar_mensagem_log(ex)}")
        self.render(atualizar_ui=True)

    def set_privacidade(self, oculto: bool) -> None:
        self.state.privacidade = bool(oculto)
        self.render(atualizar_ui=True)

    def _build_section_block(self, section: DemBoxSectionVM) -> ft.Column:
        sec_controls: list[ft.Control] = [
            build_desktop_section_header(
                section,
                is_dark=self.state.is_dark,
                on_criar_fatura_cartao=self.on_criar_fatura_cartao,
            )
        ]

        cards_ui: list[ft.Control] = []
        for card_vm in section.cards:
            if isinstance(card_vm, FaturaCardVM):
                cards_ui.append(
                    build_desktop_fatura_card(
                        card_vm,
                        is_dark=self.state.is_dark,
                        on_action=self.on_fatura_action,
                    )
                )
            elif isinstance(card_vm, MensalCardVM):
                cards_ui.append(
                    build_desktop_mensal_card(
                        card_vm,
                        is_dark=self.state.is_dark,
                        on_action=self.on_mensal_action,
                    )
                )
            elif isinstance(card_vm, MetaDividaCardVM):
                cards_ui.append(
                    build_desktop_meta_divida_card(
                        card_vm,
                        is_dark=self.state.is_dark,
                        on_action=self.on_meta_action,
                    )
                )

        # Cards fantasma discretos ao final de Mensais e Metas & Dívidas
        if section.key == "mensais":
            cards_ui.append(
                build_desktop_ghost_card(
                    data_id="demboxes_desktop_ghost_mensal",
                    label="Nova Caixinha Mensal",
                    is_dark=self.state.is_dark,
                    on_click=self.on_nova_mensal,
                )
            )
        elif section.key == "metas":
            cards_ui.append(
                build_desktop_ghost_card(
                    data_id="demboxes_desktop_ghost_meta",
                    label="+ Nova Meta ou Dívida",
                    is_dark=self.state.is_dark,
                    on_click=self.on_nova_meta_divida,
                )
            )

        if cards_ui:
            sec_controls.append(
                _build_3col_grid(
                    cards_ui,
                    data_id=f"demboxes_desktop_grid_{section.key}",
                )
            )

        return ft.Column(
            data=f"demboxes_desktop_section_{section.key}",
            spacing=12,
            controls=sec_controls,
        )

    def render(self, *, atualizar_ui: bool = True) -> DemBoxesMobileSnapshot:
        snap = build_demboxes_mobile_snapshot(
            caixinhas=self.caixinhas,
            boxes_fatura=self.boxes_fatura,
            cartoes=self.cartoes,
            cartoes_sem_box=self.cartoes_sem_box,
            potes=self.potes,
            contas=self.contas,
            tab_ativa=self.state.tab_ativa,
            privacidade=self.state.privacidade,
            hoje=self.reference_date,
        )
        self.last_snapshot = snap

        header_bar = build_desktop_header_bar(
            is_dark=self.state.is_dark,
            on_quitar_divida=self.on_quitar_divida,
            on_novo_box=self.on_novo_box,
        )

        if self.state.carregando and not self.caixinhas and not self.boxes_fatura:
            controles: list[ft.Control] = [
                header_bar,
                *_build_desktop_loading_skeleton(self.state.is_dark),
                ft.Container(height=24, data="demboxes_desktop_bottom_spacer"),
            ]
        else:
            controles = [
                header_bar,
                build_desktop_kpis_row(
                    snap.hero,
                    is_dark=self.state.is_dark,
                    on_select_tab=self.set_tab,
                ),
                build_desktop_filter_pills(
                    snap.tab_ativa,
                    tab_counts=snap.tab_counts,
                    is_dark=self.state.is_dark,
                    on_select_tab=self.set_tab,
                ),
            ]
            if snap.is_completely_empty:
                controles.append(
                    _build_desktop_empty_state(
                        snap.empty_state_title,
                        snap.empty_state_subtitle,
                        tab_ativa=snap.tab_ativa,
                        is_dark=self.state.is_dark,
                        on_novo_box=self.on_novo_box,
                        on_nova_mensal=self.on_nova_mensal,
                        on_nova_meta_divida=self.on_nova_meta_divida,
                    )
                )
            else:
                for sec in snap.visible_sections:
                    controles.append(self._build_section_block(sec))

            controles.append(ft.Container(height=24, data="demboxes_desktop_bottom_spacer"))

        self.root.controls = controles
        if atualizar_ui:
            self._safe_update_root()
        return snap


# =============================================================================
# ENTRYPOINTS PÚBLICOS DE CONVENIÊNCIA
# =============================================================================
def construir_demboxes_desktop(**kwargs: Any) -> DemBoxesDesktopController:
    """Cria e retorna um `DemBoxesDesktopController` pronto para acoplar ao Shell."""
    return DemBoxesDesktopController(**kwargs)


def build_demboxes_desktop_body(
    caixinhas: Iterable[dict[str, Any]] | None = None,
    *,
    page: ft.Page | None = None,
    boxes_fatura: Iterable[dict[str, Any]] | None = None,
    cartoes: Iterable[dict[str, Any]] | None = None,
    cartoes_sem_box: Iterable[dict[str, Any]] | None = None,
    potes: Iterable[dict[str, Any]] | None = None,
    contas: Iterable[dict[str, Any]] | None = None,
    tab_ativa: str = "todos",
    privacidade: bool = False,
    is_dark: bool = True,
    reference_date: date | None = None,
    on_novo_box: Callable[[], Any] | None = None,
    on_quitar_divida: Callable[[], Any] | None = None,
    on_nova_mensal: Callable[[], Any] | None = None,
    on_nova_meta_divida: Callable[[], Any] | None = None,
    on_criar_fatura_cartao: Callable[[dict[str, Any]], Any] | None = None,
    on_fatura_action: Callable[[str, dict[str, Any]], Any] | None = None,
    on_mensal_action: Callable[[str, dict[str, Any]], Any] | None = None,
    on_meta_action: Callable[[str, dict[str, Any]], Any] | None = None,
    on_tab_change: Callable[[str], Any] | None = None,
) -> ft.Column:
    """Construtor direto (retorna o `ft.Column` raiz) útil para previews e testes."""
    ctrl = DemBoxesDesktopController(
        page=page,
        caixinhas=caixinhas,
        boxes_fatura=boxes_fatura,
        cartoes=cartoes,
        cartoes_sem_box=cartoes_sem_box,
        potes=potes,
        contas=contas,
        tab_ativa=tab_ativa,
        privacidade=privacidade,
        is_dark=is_dark,
        reference_date=reference_date,
        on_novo_box=on_novo_box,
        on_quitar_divida=on_quitar_divida,
        on_nova_mensal=on_nova_mensal,
        on_nova_meta_divida=on_nova_meta_divida,
        on_criar_fatura_cartao=on_criar_fatura_cartao,
        on_fatura_action=on_fatura_action,
        on_mensal_action=on_mensal_action,
        on_meta_action=on_meta_action,
        on_tab_change=on_tab_change,
    )
    ctrl.root._controller = ctrl
    return ctrl.root
