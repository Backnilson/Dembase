"""
=============================================================================
DemBase v3 — views/widgets/demboxes_mobile.py  (Flet 1.0.1)
Corpo Mobile dedicado da nova tela "DemBoxes" (`width < 1024px`, Dark & Light),
fiel aos protótipos Stitch:
  1. Card Hero — "Total Guardado" (DNA do Calendário Hero):
     radius 20, padding 16, degradê vertical esmeralda sutil 0%->48% no topo,
     pílula dinâmica de cobertura das faturas, valor destaque + contagem de
     boxes ativos, barra segmentada fina (4px, radius 999) com pesos inteiros
     seguros (Faturas âmbar, Mensais verde, Metas/Dívidas roxo) e rodapé em
     3 colunas iguais com divisores verticais sutis.
  2. 4 Abas de Filtro em 1 Linha:
     [Todos] (padrão) | [Faturas] | [Mensais] | [Metas].
  3. 3 Seções Organizadas e Cards Compactos (MÁX 2 botões por card, height=38,
     radius=12, degradê sutil 7%-9% no topo):
     - Seção 1 — Faturas de Cartão (+ tirinha horizontal "Criar p/ fatura:"
       com altura finita e rolagem horizontal oculta; CTA dinâmico Pagar Fatura
       vs + Guardar; botão Movimentar ⌄ com BottomSheet Flet 1.0.1).
     - Seção 2 — Caixinhas Mensais (metadados em 1 linha com Pote canônico,
       badge Sobra / 100% livre / Estourado, Raio-X ›, + Abastecer / - Gastar).
     - Seção 3 — Metas & Dívidas (título inteiro sem truncar, Guardado vs Meta,
       Raio-X · Parcelas ›, + Guardar / Movimentar ⌄ com BottomSheet).

Blindagem Flet 1.0.1 Anti-Gray-Box:
  - ZERO `expand` dentro de `wrap=True` ou ancestrais roláveis.
  - Altura finita explícita na `Row` horizontal rolável de chips.
  - Dimensões sempre finitas e não-negativas, `expand` numérico `int >= 1`.
  - `ProgressBar.value` sempre clamped em `[0.0, 1.0]`.
  - ZERO `None` em `controls=[...]` e ZERO hex de 8 dígitos.
  - ZERO Bottom Nav paralela (reutiliza a Bottom Nav unificada do shell_view).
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
    TABS_ORDEM,
    TAB_LABELS,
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
    RADIUS_MD,
    RADIUS_SM,
    RADIUS_XL,
    abrir_dialogo,
    borda,
    fechar_dialogo,
    pad,
)


# =============================================================================
# MAPA DE ÍCONES E PALETA STITCH (DARK & LIGHT MODE — 100% FIEL AOS PROTÓTIPOS)
# =============================================================================
_MAPA_ICONES_MOBILE: dict[str, Any] = {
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
    return _MAPA_ICONES_MOBILE.get(chave, fallback)


def _obter_paleta_demboxes(is_dark: bool) -> dict[str, Any]:
    """Retorna os tokens visuais exatos do Stitch (Dark & Light Mode)."""
    if is_dark:
        return {
            "is_dark": True,
            "bg": "#0B0F17",
            "card_bg": "#141B26",
            "card_high": "#1C2534",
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
            "tab_active_bg": "#10B981",
            "tab_active_fg": "#052E1E",
            "btn_primary_bg": "#10B981",
            "btn_primary_fg": "#052E1E",
            "card_tint_alpha": 0.08,
            "icon_bg_alpha": 0.16,
            "chip_bg_alpha": 0.15,
            "count_badge_fg": "#9CA3AF",
        }

    return {
        "is_dark": False,
        "bg": "#F4F6F9",
        "card_bg": "#FFFFFF",
        "card_high": "#F1F5F9",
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
        "tab_active_bg": "#047857",
        "tab_active_fg": "#FFFFFF",
        "btn_primary_bg": "#047857",
        "btn_primary_fg": "#FFFFFF",
        "card_tint_alpha": 0.07,
        "icon_bg_alpha": 0.12,
        "chip_bg_alpha": 0.11,
        "count_badge_fg": "#334155",
    }


def _tone_colors(tone: str, p: dict[str, Any]) -> tuple[str, str, str]:
    """Retorna (bg, fg, border_color) de alto contraste para badges/tons."""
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
            T.cor_com_opacidade(p["purple"], 0.15 if p["is_dark"] else 0.10),
            p["purple_text"],
            T.cor_com_opacidade(p["purple"], 0.30),
        )
    if t == "primary":
        return (
            p["primary_container"],
            p["on_primary_container"],
            T.cor_com_opacidade(p["primary"], 0.30),
        )
    return (
        p["card_high"],
        p["text_muted"],
        p["border"],
    )


def _tone_accent(tone: str, p: dict[str, Any]) -> str:
    t = str(tone or "neutral").strip().lower()
    if t in ("primary", "success"):
        return p["primary_text"]
    if t == "warning":
        return p["on_secondary_container"] if not p["is_dark"] else p["secondary"]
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
class DemBoxesMobileState:
    tab_ativa: str = "todos"
    privacidade: bool = False
    is_dark: bool = True
    carregando: bool = False


# =============================================================================
# 1. CARD HERO — "TOTAL GUARDADO" (DNA DO CALENDÁRIO HERO)
# =============================================================================
def _build_hero_segmented_bar(hero: DemBoxesHeroVM, *, is_dark: bool, p: dict[str, Any]) -> ft.Container:
    """
    Barra segmentada fina (height=4, radius=999) com pesos inteiros seguros
    (`expand >= 1`, segmentos zerados omitidos — Anti-Gray-Box #3).
    """
    segs: list[ft.Control] = []
    for seg in hero.segments:
        flex_val = max(1, int(seg.flex))
        segs.append(
            ft.Container(
                data=f"demboxes_mobile_hero_seg_{seg.key}",
                expand=flex_val,
                height=4,
                border_radius=RADIUS_FULL,
                bgcolor=seg.color_dark if is_dark else seg.color_light,
            )
        )

    return ft.Container(
        data="demboxes_mobile_hero_bar",
        height=4,
        border_radius=RADIUS_FULL,
        bgcolor=p["card_high"],
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Row(
            spacing=2 if len(segs) > 1 else 0,
            controls=segs,
        ),
    )


def build_hero_card(
    hero: DemBoxesHeroVM,
    *,
    is_dark: bool = True,
) -> ft.Container:
    """Constrói o Card Hero 'Total Guardado' fiel ao Stitch Dark & Light."""
    p = _obter_paleta_demboxes(is_dark)

    pill_bg, pill_fg, pill_border = _tone_colors(hero.coverage_pill_tone, p)
    coverage_pill = ft.Container(
        data="demboxes_mobile_hero_coverage_pill",
        padding=pad(h=10, v=3),
        border_radius=RADIUS_FULL,
        bgcolor=pill_bg,
        border=borda(1, pill_border),
        content=ft.Text(
            hero.coverage_pill_text,
            size=11,
            weight=ft.FontWeight.W_600,
            color=pill_fg,
            max_lines=1,
        ),
    )

    linha_topo = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Text(
                "Total Guardado",
                size=12,
                weight=ft.FontWeight.W_500,
                color=p["text_muted"],
                max_lines=1,
            ),
            coverage_pill,
        ],
    )

    cor_total = p["error_text"] if hero.eh_negativo else p["text_primary"]
    linha_destaque = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.END,
        spacing=8,
        controls=[
            ft.Container(
                expand=True,
                content=ft.Text(
                    hero.total_guardado_text,
                    data="demboxes_mobile_hero_total",
                    size=30,
                    weight=ft.FontWeight.BOLD,
                    color=cor_total,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ),
            ft.Text(
                hero.ativos_label,
                data="demboxes_mobile_hero_ativos",
                size=12,
                weight=ft.FontWeight.W_500,
                color=p["text_muted"],
                max_lines=1,
            ),
        ],
    )

    barra_seg = _build_hero_segmented_bar(hero, is_dark=is_dark, p=p)

    def _col_sub(label: str, valor_txt: str, cor_val: str, data_id: str, pad_cfg: Any) -> ft.Container:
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
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        valor_txt,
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

    cor_sub_fat = p["on_secondary_container"]
    cor_sub_men = p["primary_text"]
    cor_sub_met = p["purple_text"]

    rodape_3_cols = ft.Container(
        padding=pad(top=2),
        content=ft.Row(
            spacing=0,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                _col_sub(
                    "Faturas",
                    hero.subtotal_faturas_text,
                    cor_sub_fat,
                    "demboxes_mobile_hero_sub_faturas",
                    pad(right=8),
                ),
                ft.Container(width=1, height=34, bgcolor=p["border"]),
                _col_sub(
                    "Mensais",
                    hero.subtotal_mensais_text,
                    cor_sub_men,
                    "demboxes_mobile_hero_sub_mensais",
                    pad(h=10),
                ),
                ft.Container(width=1, height=34, bgcolor=p["border"]),
                _col_sub(
                    "Metas / Dívidas",
                    hero.subtotal_metas_text,
                    cor_sub_met,
                    "demboxes_mobile_hero_sub_metas",
                    pad(left=10),
                ),
            ],
        ),
    )

    return ft.Container(
        data="demboxes_mobile_hero_card",
        border_radius=RADIUS_XL,
        bgcolor=p["card_bg"],
        gradient=T.build_kpi_subtle_gradient("#10B981" if is_dark else "#059669", is_dark),
        border=borda(1, p["border"]),
        shadow=T.card_shadow(is_dark),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        padding=pad(all_=16),
        content=ft.Column(
            spacing=14,
            tight=True,
            controls=[
                linha_topo,
                linha_destaque,
                barra_seg,
                rodape_3_cols,
            ],
        ),
    )


# =============================================================================
# 2. 4 ABAS DE FILTRO EM 1 LINHA ([Todos] [Faturas] [Mensais] [Metas])
# =============================================================================
def build_filter_tabs(
    tab_ativa: str = "todos",
    *,
    is_dark: bool = True,
    on_select_tab: Callable[[str], Any] | None = None,
) -> ft.Container:
    """Constrói o controle segmentado de 4 abas em 1 única linha."""
    p = _obter_paleta_demboxes(is_dark)
    tab_norm = normalize_tab(tab_ativa)

    botoes: list[ft.Control] = []
    for tab_key in TABS_ORDEM:
        ativo = tab_norm == tab_key
        botoes.append(
            ft.Container(
                data=f"demboxes_mobile_tab_{tab_key}",
                expand=1,
                border_radius=RADIUS_SM,
                padding=pad(h=6, v=7),
                bgcolor=p["tab_active_bg"] if ativo else ft.Colors.TRANSPARENT,
                alignment=ft.Alignment(0, 0),
                ink=True,
                on_click=(lambda _, k=tab_key: on_select_tab(k)) if callable(on_select_tab) else None,
                content=ft.Text(
                    TAB_LABELS[tab_key],
                    size=11.5,
                    weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                    color=p["tab_active_fg"] if ativo else p["text_muted"],
                    max_lines=1,
                    text_align=ft.TextAlign.CENTER,
                ),
            )
        )

    return ft.Container(
        data="demboxes_mobile_filter_tabs",
        border_radius=RADIUS_MD,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        padding=pad(all_=4),
        content=ft.Row(
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=botoes,
        ),
    )


# =============================================================================
# 3. CABEÇALHO DE SEÇÃO & TIRINHA "Criar p/ fatura:"
# =============================================================================
def build_section_header(
    section: DemBoxSectionVM,
    *,
    is_dark: bool = True,
    top_padding: int = 4,
) -> ft.Container:
    """Cabeçalho discreto de seção (ícone + título + contagem à esquerda; subtotal à direita)."""
    p = _obter_paleta_demboxes(is_dark)
    cor_icone = section.accent_dark if is_dark else section.accent_light
    if section.key == "faturas":
        cor_sub = p["on_secondary_container"]
    elif section.key == "mensais":
        cor_sub = p["primary_text"]
    else:
        cor_sub = p["purple_text"]

    return ft.Container(
        data=f"demboxes_mobile_section_header_{section.key}",
        padding=pad(left=4, right=4, top=max(0, int(top_padding))),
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
                        ft.Icon(
                            _SECTION_ICONS.get(section.key, ft.Icons.INVENTORY_2_ROUNDED),
                            size=16,
                            color=cor_icone,
                        ),
                        ft.Text(
                            section.title,
                            size=14,
                            weight=ft.FontWeight.W_600,
                            color=p["text_primary"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        ft.Container(
                            data=f"demboxes_mobile_section_count_{section.key}",
                            padding=pad(h=8, v=2),
                            border_radius=RADIUS_FULL,
                            bgcolor=p["card_high"],
                            content=ft.Text(
                                str(section.count),
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=p["count_badge_fg"],
                                max_lines=1,
                            ),
                        ),
                    ],
                ),
                ft.Text(
                    section.subtotal_text,
                    data=f"demboxes_mobile_section_subtotal_{section.key}",
                    size=12.5,
                    weight=ft.FontWeight.W_600,
                    color=cor_sub,
                    max_lines=1,
                    no_wrap=True,
                ),
            ],
        ),
    )


def build_eligible_fatura_strip(
    eligible_cards: Iterable[EligibleFaturaCardVM],
    *,
    is_dark: bool = True,
    on_criar_cartao: Callable[[dict[str, Any]], Any] | None = None,
) -> ft.Container:
    """
    Tirinha compacta de 1 única linha 'Criar p/ fatura:' com Row horizontal
    rolável de altura finita (height=36) para blindagem Anti-Gray-Box e
    contraste WCAG seguro por luminância (evita chips escuros invisíveis).
    """
    p = _obter_paleta_demboxes(is_dark)
    chips: list[ft.Control] = []

    for idx, card in enumerate(eligible_cards):
        chip_pal = resolve_safe_chip_colors(card.cor, is_dark=is_dark)
        chips.append(
            ft.Container(
                data=f"demboxes_mobile_eligible_chip_{card.cartao_id or idx}",
                height=26,
                padding=pad(h=10, v=0),
                border_radius=RADIUS_FULL,
                bgcolor=chip_pal["bg"],
                border=borda(1, chip_pal["border"]),
                alignment=ft.Alignment(0, 0),
                ink=True,
                tooltip=f"Criar DemBox Fatura para {card.nome}",
                on_click=(lambda _, raw=card.raw: on_criar_cartao(raw)) if callable(on_criar_cartao) else None,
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
    # Respiro direito interno para que o último chip nunca encoste/corte na borda
    if chips:
        chips.append(ft.Container(width=8))

    scroll_chips = ft.Row(
        data="demboxes_mobile_eligible_scroll_row",
        height=36,
        scroll=ft.ScrollMode.HIDDEN,
        spacing=6,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=chips,
    )

    return ft.Container(
        data="demboxes_mobile_eligible_strip",
        border_radius=RADIUS_MD,
        bgcolor=p["card_bg"],
        border=borda(1, p["border_variant"]),
        padding=pad(left=12, right=4, top=4, bottom=4),
        content=ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    "Criar p/ fatura:",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["text_muted"],
                    max_lines=1,
                    no_wrap=True,
                ),
                ft.Container(
                    expand=True,
                    height=36,
                    alignment=ft.Alignment(-1, 0),
                    content=scroll_chips,
                ),
            ],
        ),
    )


# =============================================================================
# 4. HELPERS COMPARTILHADOS DE CARD & MENU ••• & BOTTOMSHEET "MOVIMENTAR ⌄"
# =============================================================================
def _build_card_shell(
    *,
    data_id: str,
    accent_color: str,
    is_dark: bool,
    p: dict[str, Any],
    children: list[ft.Control],
) -> ft.Container:
    """Casca padrão Stitch dos cards DemBoxes Mobile (radius=18, padding=14, tint 7%-9%)."""
    cor_tint = accent_color or p["primary"]
    return ft.Container(
        data=data_id,
        border_radius=18,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        shadow=T.card_shadow(is_dark),
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        content=ft.Container(
            padding=pad(all_=14),
            gradient=ft.LinearGradient(
                begin=ft.Alignment(0, -1),
                end=ft.Alignment(0, 1),
                colors=[
                    T.cor_com_opacidade(cor_tint, p["card_tint_alpha"]),
                    T.cor_com_opacidade(p["card_bg"], 0.0),
                ],
                stops=[0.0, 0.45],
            ),
            content=ft.Column(
                spacing=12,
                tight=True,
                controls=children,
            ),
        ),
    )


def _build_icon_box(icone: Any, color: str, p: dict[str, Any]) -> ft.Container:
    safe_cor = resolve_safe_accent_color(color, is_dark=bool(p.get("is_dark", True)))
    return ft.Container(
        width=32,
        height=32,
        border_radius=RADIUS_MD,
        bgcolor=T.cor_com_opacidade(safe_cor, p["icon_bg_alpha"]),
        alignment=ft.Alignment(0, 0),
        content=ft.Icon(icone, size=17, color=safe_cor),
    )


def _build_popup_menu(
    actions: Iterable[CardActionItem],
    *,
    data_id: str,
    tooltip: str,
    p: dict[str, Any],
    on_select: Callable[[str], Any] | None = None,
) -> ft.PopupMenuButton:
    items: list[ft.PopupMenuItem] = []
    for act in actions:
        cor_item = _tone_accent(act.tone, p) if act.enabled else p["text_muted"]
        ic_item = _ACTION_ICONS.get(act.key, ft.Icons.CIRCLE_OUTLINED)
        items.append(
            ft.PopupMenuItem(
                data=f"{data_id}_item_{act.key}",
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

    return ft.PopupMenuButton(
        data=data_id,
        tooltip=tooltip,
        padding=0,
        bgcolor=p["card_bg"],
        content=ft.Container(
            width=26,
            height=26,
            border_radius=RADIUS_SM,
            alignment=ft.Alignment(0, 0),
            content=ft.Icon(ft.Icons.MORE_HORIZ_ROUNDED, size=18, color=p["text_muted"]),
        ),
        items=items,
    )


def _build_card_progress(
    progress: float,
    *,
    color: str,
    p: dict[str, Any],
    data_id: str,
) -> ft.ProgressBar:
    return ft.ProgressBar(
        data=data_id,
        value=clamp_ratio(progress),
        color=color,
        bgcolor=p["card_high"],
        height=4,
        border_radius=RADIUS_FULL,
    )


def build_movimentar_bottom_sheet(
    *,
    title: str,
    subtitle: str = "",
    actions: Iterable[CardActionItem],
    is_dark: bool = True,
    on_select: Callable[[str], Any] | None = None,
    on_close: Callable[[], Any] | None = None,
) -> ft.BottomSheet:
    """
    Constrói o BottomSheet 'Movimentar ⌄' (Flet 1.0.1 puro, altura natural
    enxuta, ZERO `expand=True` vertical, fechamento limpo sem travar UI).
    """
    p = _obter_paleta_demboxes(is_dark)
    action_controls: list[ft.Control] = []

    for act in actions:
        cor_fg = _tone_accent(act.tone, p) if act.enabled else p["text_muted"]
        bg_ic = T.cor_com_opacidade(cor_fg, 0.14 if is_dark else 0.10) if act.enabled else p["card_high"]
        ic_ctrl = _ACTION_ICONS.get(act.key, ft.Icons.ARROW_FORWARD_ROUNDED)

        def _click_item(_=None, k: str = act.key, enabled: bool = act.enabled) -> None:
            if not enabled:
                return
            if callable(on_close):
                on_close()
            if callable(on_select):
                on_select(k)

        action_controls.append(
            ft.Container(
                data=f"demboxes_movimentar_action_{act.key}",
                height=48,
                padding=pad(h=14, v=0),
                border_radius=RADIUS_MD,
                bgcolor=p["card_high"] if act.enabled else T.cor_com_opacidade(p["card_high"], 0.55),
                border=borda(1, p["border"]),
                ink=act.enabled,
                opacity=1.0 if act.enabled else 0.55,
                on_click=_click_item if act.enabled else None,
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
                                    width=30,
                                    height=30,
                                    border_radius=RADIUS_SM,
                                    bgcolor=bg_ic,
                                    alignment=ft.Alignment(0, 0),
                                    content=ft.Icon(ic_ctrl, size=16, color=cor_fg),
                                ),
                                ft.Text(
                                    act.label,
                                    size=13.5,
                                    weight=ft.FontWeight.W_600,
                                    color=p["text_primary"] if act.enabled else p["text_muted"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                        ft.Icon(
                            ft.Icons.CHEVRON_RIGHT_ROUNDED,
                            size=18,
                            color=p["text_muted"],
                        ),
                    ],
                ),
            )
        )

    header_items: list[ft.Control] = [
        ft.Text(
            f"Movimentar · {title}",
            data="demboxes_movimentar_sheet_title",
            size=15,
            weight=ft.FontWeight.BOLD,
            color=p["text_primary"],
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
    ]
    if subtitle:
        header_items.append(
            ft.Text(
                subtitle,
                size=12,
                color=p["text_muted"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )

    btn_fechar = ft.Container(
        data="demboxes_movimentar_close",
        height=40,
        border_radius=RADIUS_MD,
        bgcolor=ft.Colors.TRANSPARENT,
        border=borda(1, p["border"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        on_click=(lambda _: on_close()) if callable(on_close) else None,
        content=ft.Text(
            "Cancelar",
            size=13,
            weight=ft.FontWeight.W_600,
            color=p["text_muted"],
            max_lines=1,
        ),
    )

    return ft.BottomSheet(
        data="demboxes_mobile_movimentar_sheet",
        bgcolor=p["card_bg"],
        show_drag_handle=True,
        content=ft.Container(
            padding=pad(left=16, right=16, top=4, bottom=22),
            bgcolor=p["card_bg"],
            border_radius=ft.BorderRadius(top_left=20, top_right=20, bottom_left=0, bottom_right=0),
            content=ft.Column(
                spacing=10,
                tight=True,
                controls=[
                    ft.Column(spacing=2, tight=True, controls=header_items),
                    ft.Column(spacing=8, tight=True, controls=action_controls),
                    btn_fechar,
                ],
            ),
        ),
    )


def open_movimentar_bottom_sheet(
    page: ft.Page | None,
    *,
    title: str,
    subtitle: str = "",
    actions: Iterable[CardActionItem],
    is_dark: bool = True,
    on_select: Callable[[str], Any] | None = None,
) -> ft.BottomSheet:
    """Abre o BottomSheet 'Movimentar ⌄' usando a API oficial Flet 1.0.1."""
    sheet_ref: list[ft.BottomSheet | None] = [None]

    def _fechar() -> None:
        sheet = sheet_ref[0]
        if sheet is not None:
            sheet.open = False
        if page is not None:
            fechar_dialogo(page, sheet)

    sheet = build_movimentar_bottom_sheet(
        title=title,
        subtitle=subtitle,
        actions=actions,
        is_dark=is_dark,
        on_select=on_select,
        on_close=_fechar,
    )
    sheet_ref[0] = sheet
    if page is not None:
        abrir_dialogo(page, sheet)
    return sheet


# =============================================================================
# 5. CARD ARQUÉTIPO 1 — FATURA DE CARTÃO
# =============================================================================
def build_fatura_card(
    vm: FaturaCardVM,
    *,
    is_dark: bool = True,
    on_action: Callable[[str, dict[str, Any]], Any] | None = None,
    on_open_movimentar: Callable[[FaturaCardVM], Any] | None = None,
) -> ft.Container:
    """Constrói o Card compacto de Fatura de Cartão (máx 2 botões, height=38, radius=12)."""
    p = _obter_paleta_demboxes(is_dark)
    cor_tint = p["primary"] if vm.is_covered else (p["secondary"] if not vm.is_neutral else vm.cor)
    cor_barra = p["primary"] if vm.is_covered else (p["error"] if vm.is_risk else p["secondary"])
    cor_valor = p["primary_text"] if vm.is_covered else p["text_primary"]

    def _emit(act_key: str) -> None:
        if callable(on_action):
            on_action(act_key, vm.raw)

    badge_bg, badge_fg, badge_bd = _tone_colors(vm.status_badge_tone, p)
    badge_status = ft.Container(
        data=f"demboxes_mobile_fatura_badge_{vm.id}",
        padding=pad(h=7, v=2.5),
        border_radius=RADIUS_FULL,
        bgcolor=badge_bg,
        border=borda(1, badge_bd),
        content=ft.Text(
            vm.status_badge_text,
            size=10.5,
            weight=ft.FontWeight.W_600,
            color=badge_fg,
            max_lines=1,
        ),
    )

    menu_btn = _build_popup_menu(
        vm.menu_actions,
        data_id=f"demboxes_mobile_fatura_menu_{vm.id}",
        tooltip=f"Opções de {vm.nome}",
        p=p,
        on_select=_emit,
    )

    sub_fatura_mobile = vm.mobile_subtitle or vm.subtitle
    linha1 = ft.Row(
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[
            _build_icon_box(_resolver_icone(vm.icone, ft.Icons.CREDIT_CARD_ROUNDED), vm.cor, p),
            ft.Column(
                spacing=2,
                tight=True,
                expand=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=4,
                        controls=[
                            ft.Text(
                                vm.nome,
                                size=14,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Row(
                                spacing=2,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[badge_status, menu_btn],
                            ),
                        ],
                    ),
                    ft.Text(
                        sub_fatura_mobile,
                        data=f"demboxes_mobile_fatura_subtitle_{vm.id}",
                        size=11,
                        color=p["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        ],
    )

    bloco_valores_controls: list[ft.Control] = [
        ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.END,
            spacing=8,
            controls=[
                ft.Text(
                    vm.guardado_text,
                    data=f"demboxes_mobile_fatura_guardado_{vm.id}",
                    size=16,
                    weight=ft.FontWeight.BOLD,
                    color=cor_valor,
                    max_lines=1,
                ),
                ft.Text(
                    vm.de_fatura_text,
                    data=f"demboxes_mobile_fatura_total_{vm.id}",
                    size=12,
                    color=p["text_muted"],
                    max_lines=1,
                ),
            ],
        ),
        _build_card_progress(
            vm.progress,
            color=cor_barra,
            p=p,
            data_id=f"demboxes_mobile_fatura_progress_{vm.id}",
        ),
    ]
    if vm.reembolso_label:
        bloco_valores_controls.append(
            ft.Text(
                vm.reembolso_label,
                size=11,
                weight=ft.FontWeight.W_600,
                color=p["info_text"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )

    linha2 = ft.Column(spacing=6, tight=True, controls=bloco_valores_controls)

    # Botão 1 dinâmico: "Pagar Fatura" quando coberto > 0, senão "+ Guardar"
    primary_icon = (
        ft.Icons.PAYMENTS_ROUNDED
        if vm.primary_action == "pagar_fatura"
        else ft.Icons.ADD_ROUNDED
    )
    btn_primario = ft.Container(
        data=f"demboxes_mobile_fatura_primary_{vm.id}",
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

    btn_movimentar = ft.Container(
        data=f"demboxes_mobile_fatura_movimentar_{vm.id}",
        height=38,
        padding=pad(h=14, v=0),
        border_radius=RADIUS_MD,
        bgcolor=p["card_high"],
        border=borda(1, p["border"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        on_click=(
            (lambda _, v=vm: on_open_movimentar(v))
            if callable(on_open_movimentar)
            else (lambda _: _emit("movimentar"))
        ),
        content=ft.Row(
            spacing=4,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    vm.secondary_label,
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

    linha3 = ft.Row(
        data=f"demboxes_mobile_fatura_actions_{vm.id}",
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[btn_primario, btn_movimentar],
    )

    return _build_card_shell(
        data_id=f"demboxes_mobile_fatura_card_{vm.id}",
        accent_color=cor_tint,
        is_dark=is_dark,
        p=p,
        children=[linha1, linha2, linha3],
    )


# =============================================================================
# 6. CARD ARQUÉTIPO 2 — CAIXINHA MENSAL
# =============================================================================
def build_mensal_card(
    vm: MensalCardVM,
    *,
    is_dark: bool = True,
    on_action: Callable[[str, dict[str, Any]], Any] | None = None,
) -> ft.Container:
    """Constrói o Card compacto de Caixinha Mensal (máx 2 botões, height=38, radius=12)."""
    p = _obter_paleta_demboxes(is_dark)
    cor_card = vm.cor or p["primary"]
    cor_barra = p["error"] if vm.disponivel < -0.005 else p["primary"]
    cor_val = p["error_text"] if vm.disponivel < -0.005 else p["text_primary"]

    def _emit(act_key: str) -> None:
        if callable(on_action):
            on_action(act_key, vm.raw)

    badge_bg, badge_fg, badge_bd = _tone_colors(vm.badge_tone, p)
    badge_status = ft.Container(
        data=f"demboxes_mobile_mensal_badge_{vm.id}",
        padding=pad(h=7, v=2.5),
        border_radius=RADIUS_FULL,
        bgcolor=badge_bg,
        border=borda(1, badge_bd),
        content=ft.Text(
            vm.badge_text,
            size=10.5,
            weight=ft.FontWeight.W_600,
            color=badge_fg,
            max_lines=1,
        ),
    )

    menu_btn = _build_popup_menu(
        vm.menu_actions,
        data_id=f"demboxes_mobile_mensal_menu_{vm.id}",
        tooltip=f"Opções de {vm.nome}",
        p=p,
        on_select=_emit,
    )

    linha1 = ft.Row(
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[
            _build_icon_box(_resolver_icone(vm.icone, ft.Icons.INVENTORY_2_ROUNDED), cor_card, p),
            ft.Column(
                spacing=2,
                tight=True,
                expand=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=4,
                        controls=[
                            ft.Text(
                                vm.nome,
                                size=14,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            ft.Row(
                                spacing=2,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[badge_status, menu_btn],
                            ),
                        ],
                    ),
                    ft.Text(
                        vm.metadata_line,
                        data=f"demboxes_mobile_mensal_meta_{vm.id}",
                        size=11,
                        color=p["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        ],
    )

    link_raio_x = ft.Container(
        data=f"demboxes_mobile_mensal_raiox_{vm.id}",
        padding=pad(h=4, v=2),
        border_radius=RADIUS_SM,
        ink=True,
        on_click=lambda _: _emit("raio_x"),
        content=ft.Text(
            vm.raio_x_label,
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=p["primary_text"],
            max_lines=1,
        ),
    )

    linha2 = ft.Column(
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
                        data=f"demboxes_mobile_mensal_valor_{vm.id}",
                        size=16,
                        weight=ft.FontWeight.BOLD,
                        color=cor_val,
                        max_lines=1,
                    ),
                    link_raio_x,
                ],
            ),
            ft.Text(
                vm.support_line,
                data=f"demboxes_mobile_mensal_support_{vm.id}",
                size=12,
                color=p["text_muted"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            _build_card_progress(
                vm.progress,
                color=cor_barra,
                p=p,
                data_id=f"demboxes_mobile_mensal_progress_{vm.id}",
            ),
        ],
    )

    btn_abastecer = ft.Container(
        data=f"demboxes_mobile_mensal_abastecer_{vm.id}",
        expand=1,
        height=38,
        border_radius=RADIUS_MD,
        bgcolor=p["primary_container"],
        border=borda(1, T.cor_com_opacidade(p["primary"], 0.30)),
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
        data=f"demboxes_mobile_mensal_gastar_{vm.id}",
        expand=1,
        height=38,
        border_radius=RADIUS_MD,
        bgcolor=p["error_container"],
        border=borda(1, T.cor_com_opacidade(p["error"], 0.30)),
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

    linha3 = ft.Row(
        data=f"demboxes_mobile_mensal_actions_{vm.id}",
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[btn_abastecer, btn_gastar],
    )

    return _build_card_shell(
        data_id=f"demboxes_mobile_mensal_card_{vm.id}",
        accent_color=cor_card,
        is_dark=is_dark,
        p=p,
        children=[linha1, linha2, linha3],
    )


# =============================================================================
# 7. CARD ARQUÉTIPO 3 — META / DÍVIDA ACUMULATIVA
# =============================================================================
def build_meta_divida_card(
    vm: MetaDividaCardVM,
    *,
    is_dark: bool = True,
    on_action: Callable[[str, dict[str, Any]], Any] | None = None,
    on_open_movimentar: Callable[[MetaDividaCardVM], Any] | None = None,
) -> ft.Container:
    """Constrói o Card compacto de Meta / Dívida (máx 2 botões, height=38, radius=12)."""
    p = _obter_paleta_demboxes(is_dark)
    cor_card = vm.cor or (p["secondary"] if vm.is_debt else p["purple"])
    cor_barra = p["primary"] if vm.is_completed else (p["secondary"] if vm.is_debt else p["purple"])

    def _emit(act_key: str) -> None:
        if callable(on_action):
            on_action(act_key, vm.raw)

    menu_btn = _build_popup_menu(
        vm.menu_actions,
        data_id=f"demboxes_mobile_meta_menu_{vm.id}",
        tooltip=f"Opções de {vm.nome}",
        p=p,
        on_select=_emit,
    )

    linha1 = ft.Row(
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.START,
        controls=[
            _build_icon_box(
                _resolver_icone(vm.icone, ft.Icons.PERSON_ROUNDED if vm.is_debt else ft.Icons.FLAG_ROUNDED),
                cor_card,
                p,
            ),
            ft.Column(
                spacing=2,
                tight=True,
                expand=True,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=4,
                        controls=[
                            ft.Text(
                                vm.nome,
                                size=14,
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
                        data=f"demboxes_mobile_meta_meta_{vm.id}",
                        size=11,
                        color=p["text_muted"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
        ],
    )

    # Links clicáveis à direita da linha de progresso: Raio-X · Parcelas ›
    links_controls: list[ft.Control] = [
        ft.Container(
            data=f"demboxes_mobile_meta_raiox_{vm.id}",
            padding=pad(h=3, v=2),
            border_radius=RADIUS_SM,
            ink=True,
            on_click=lambda _: _emit("raio_x"),
            content=ft.Text(
                "Raio-X" if vm.show_parcelas else "Raio-X ›",
                size=11.5,
                weight=ft.FontWeight.W_600,
                color=p["primary_text"],
                max_lines=1,
            ),
        ),
    ]
    if vm.show_parcelas:
        links_controls.extend(
            [
                ft.Text("·", size=11.5, color=p["text_muted"]),
                ft.Container(
                    data=f"demboxes_mobile_meta_parcelas_{vm.id}",
                    padding=pad(h=3, v=2),
                    border_radius=RADIUS_SM,
                    ink=True,
                    on_click=lambda _: _emit("parcelas"),
                    content=ft.Text(
                        "Parcelas ›",
                        size=11.5,
                        weight=ft.FontWeight.W_600,
                        color=p["primary_text"],
                        max_lines=1,
                    ),
                ),
            ]
        )

    linha2 = ft.Column(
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
                                data=f"demboxes_mobile_meta_guardado_{vm.id}",
                                size=16,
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
                                data=f"demboxes_mobile_meta_alvo_{vm.id}",
                                size=14,
                                weight=ft.FontWeight.W_600,
                                color=p["text_primary"],
                                max_lines=1,
                            ),
                        ],
                    ),
                ],
            ),
            _build_card_progress(
                vm.progress,
                color=cor_barra,
                p=p,
                data_id=f"demboxes_mobile_meta_progress_{vm.id}",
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
                            data=f"demboxes_mobile_meta_subtitle_{vm.id}",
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
        data=f"demboxes_mobile_meta_guardar_{vm.id}",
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

    btn_movimentar = ft.Container(
        data=f"demboxes_mobile_meta_movimentar_{vm.id}",
        expand=1,
        height=38,
        border_radius=RADIUS_MD,
        bgcolor=p["card_high"],
        border=borda(1, p["border"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        on_click=(
            (lambda _, v=vm: on_open_movimentar(v))
            if callable(on_open_movimentar)
            else (lambda _: _emit("movimentar"))
        ),
        content=ft.Row(
            spacing=4,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    vm.secondary_label,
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

    linha3 = ft.Row(
        data=f"demboxes_mobile_meta_actions_{vm.id}",
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[btn_guardar, btn_movimentar],
    )

    return _build_card_shell(
        data_id=f"demboxes_mobile_meta_card_{vm.id}",
        accent_color=cor_card,
        is_dark=is_dark,
        p=p,
        children=[linha1, linha2, linha3],
    )


# =============================================================================
# 8. EMPTY STATE & SKELETON LEVE (ANTI-FREEZE)
# =============================================================================
def _build_empty_state(
    title: str,
    subtitle: str,
    *,
    is_dark: bool,
    on_novo_box: Callable[[], Any] | None = None,
) -> ft.Container:
    p = _obter_paleta_demboxes(is_dark)
    body_controls: list[ft.Control] = [
        ft.Container(
            width=48,
            height=48,
            border_radius=RADIUS_XL,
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
            size=12.5,
            color=p["text_muted"],
            text_align=ft.TextAlign.CENTER,
        ),
    ]
    if callable(on_novo_box):
        body_controls.append(
            ft.Container(
                data="demboxes_mobile_empty_novo_box",
                height=38,
                padding=pad(h=18, v=0),
                border_radius=RADIUS_MD,
                bgcolor=p["btn_primary_bg"],
                alignment=ft.Alignment(0, 0),
                ink=True,
                on_click=lambda _: on_novo_box(),
                content=ft.Text(
                    "+ Novo Box",
                    size=12.5,
                    weight=ft.FontWeight.W_600,
                    color=p["btn_primary_fg"],
                    max_lines=1,
                ),
            )
        )

    return ft.Container(
        data="demboxes_mobile_empty_state",
        border_radius=18,
        bgcolor=p["card_bg"],
        border=borda(1, p["border"]),
        padding=pad(h=20, v=28),
        alignment=ft.Alignment(0, 0),
        content=ft.Column(
            spacing=10,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=body_controls,
        ),
    )


def _build_loading_skeleton(is_dark: bool) -> list[ft.Control]:
    p = _obter_paleta_demboxes(is_dark)

    def _box(h: float, w: float | None = None, r: int = RADIUS_SM) -> ft.Container:
        return ft.Container(
            width=w,
            height=max(1.0, float(h)),
            border_radius=r,
            bgcolor=p["card_high"],
        )

    return [
        ft.Container(
            data="demboxes_mobile_skeleton_hero",
            border_radius=RADIUS_XL,
            bgcolor=p["card_bg"],
            border=borda(1, p["border"]),
            padding=pad(all_=16),
            content=ft.Column(
                spacing=12,
                tight=True,
                controls=[
                    _box(14, 120),
                    _box(32, 180),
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
            data="demboxes_mobile_skeleton_card",
            border_radius=18,
            bgcolor=p["card_bg"],
            border=borda(1, p["border"]),
            padding=pad(all_=14),
            content=ft.Column(
                spacing=10,
                tight=True,
                controls=[
                    _box(28, 200),
                    _box(18, 130),
                    _box(4, None, RADIUS_FULL),
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Container(expand=1, content=_box(38, None, RADIUS_MD)),
                            ft.Container(expand=1, content=_box(38, None, RADIUS_MD)),
                        ],
                    ),
                ],
            ),
        ),
    ]


# =============================================================================
# 9. CONTROLADOR STATEFUL DA TELA MOBILE (ISOLADO POR INSTÂNCIA)
# =============================================================================
class DemBoxesMobileController:
    """
    Controlador reativo isolado por sessão/instância do DemBoxes Mobile.
    Alterna entre as 4 abas e o Modo Privacidade (Olhinho) instantaneamente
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

        self.state = DemBoxesMobileState(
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
        self.on_criar_fatura_cartao = on_criar_fatura_cartao
        self.on_fatura_action = on_fatura_action
        self.on_mensal_action = on_mensal_action
        self.on_meta_action = on_meta_action
        self.on_tab_change = on_tab_change

        self.last_snapshot: DemBoxesMobileSnapshot | None = None
        self.last_bottom_sheet: ft.BottomSheet | None = None
        self.root: ft.Column = ft.Column(
            data="demboxes_mobile_root",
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
                print(f"[DemBoxesMobile] Aviso em on_tab_change: {_sec.sanitizar_mensagem_log(ex)}")
        self.render(atualizar_ui=True)

    def set_privacidade(self, oculto: bool) -> None:
        self.state.privacidade = bool(oculto)
        self.render(atualizar_ui=True)

    def open_movimentar_for_fatura(self, vm: FaturaCardVM) -> ft.BottomSheet:
        sheet = open_movimentar_bottom_sheet(
            self.page,
            title=vm.nome,
            subtitle=f"{vm.guardado_text} · {vm.de_fatura_text}",
            actions=vm.movimentar_actions,
            is_dark=self.state.is_dark,
            on_select=(
                (lambda act_key, raw=vm.raw: self.on_fatura_action(act_key, raw))
                if callable(self.on_fatura_action)
                else None
            ),
        )
        self.last_bottom_sheet = sheet
        return sheet

    def open_movimentar_for_meta(self, vm: MetaDividaCardVM) -> ft.BottomSheet:
        sheet = open_movimentar_bottom_sheet(
            self.page,
            title=vm.nome,
            subtitle=f"Guardado: {vm.guardado_text} · Meta: {vm.meta_text}",
            actions=vm.movimentar_actions,
            is_dark=self.state.is_dark,
            on_select=(
                (lambda act_key, raw=vm.raw: self.on_meta_action(act_key, raw))
                if callable(self.on_meta_action)
                else None
            ),
        )
        self.last_bottom_sheet = sheet
        return sheet

    def _build_section_controls(self, section: DemBoxSectionVM, index: int) -> list[ft.Control]:
        controls: list[ft.Control] = [
            build_section_header(
                section,
                is_dark=self.state.is_dark,
                top_padding=2 if index == 0 else 10,
            )
        ]

        if section.key == "faturas" and section.show_eligible_strip:
            controls.append(
                build_eligible_fatura_strip(
                    section.eligible_cards,
                    is_dark=self.state.is_dark,
                    on_criar_cartao=self.on_criar_fatura_cartao,
                )
            )

        for card_vm in section.cards:
            if isinstance(card_vm, FaturaCardVM):
                controls.append(
                    build_fatura_card(
                        card_vm,
                        is_dark=self.state.is_dark,
                        on_action=self.on_fatura_action,
                        on_open_movimentar=self.open_movimentar_for_fatura,
                    )
                )
            elif isinstance(card_vm, MensalCardVM):
                controls.append(
                    build_mensal_card(
                        card_vm,
                        is_dark=self.state.is_dark,
                        on_action=self.on_mensal_action,
                    )
                )
            elif isinstance(card_vm, MetaDividaCardVM):
                controls.append(
                    build_meta_divida_card(
                        card_vm,
                        is_dark=self.state.is_dark,
                        on_action=self.on_meta_action,
                        on_open_movimentar=self.open_movimentar_for_meta,
                    )
                )

        return controls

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

        if self.state.carregando and not self.caixinhas and not self.boxes_fatura:
            controles: list[ft.Control] = [
                *_build_loading_skeleton(self.state.is_dark),
                ft.Container(height=24, data="demboxes_mobile_bottom_spacer"),
            ]
        else:
            controles = [
                build_hero_card(snap.hero, is_dark=self.state.is_dark),
                build_filter_tabs(
                    snap.tab_ativa,
                    is_dark=self.state.is_dark,
                    on_select_tab=self.set_tab,
                ),
            ]
            if snap.is_completely_empty:
                controles.append(
                    _build_empty_state(
                        snap.empty_state_title,
                        snap.empty_state_subtitle,
                        is_dark=self.state.is_dark,
                        on_novo_box=self.on_novo_box,
                    )
                )
            else:
                for idx, sec in enumerate(snap.visible_sections):
                    controles.extend(self._build_section_controls(sec, idx))

            controles.append(ft.Container(height=24, data="demboxes_mobile_bottom_spacer"))

        self.root.controls = controles
        if atualizar_ui:
            self._safe_update_root()
        return snap


# =============================================================================
# ENTRYPOINTS PÚBLICOS DE CONVENIÊNCIA
# =============================================================================
def construir_demboxes_mobile(**kwargs: Any) -> DemBoxesMobileController:
    """Cria e retorna um `DemBoxesMobileController` pronto para acoplar ao Shell."""
    return DemBoxesMobileController(**kwargs)


def build_demboxes_mobile_body(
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
    on_criar_fatura_cartao: Callable[[dict[str, Any]], Any] | None = None,
    on_fatura_action: Callable[[str, dict[str, Any]], Any] | None = None,
    on_mensal_action: Callable[[str, dict[str, Any]], Any] | None = None,
    on_meta_action: Callable[[str, dict[str, Any]], Any] | None = None,
    on_tab_change: Callable[[str], Any] | None = None,
) -> ft.Column:
    """Construtor direto (retorna o `ft.Column` raiz) útil para previews e testes."""
    ctrl = DemBoxesMobileController(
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
        on_criar_fatura_cartao=on_criar_fatura_cartao,
        on_fatura_action=on_fatura_action,
        on_mensal_action=on_mensal_action,
        on_meta_action=on_meta_action,
        on_tab_change=on_tab_change,
    )
    ctrl.root._controller = ctrl
    return ctrl.root
