"""
=============================================================================
DemBase v3 — views/widgets/physical_card.py  (Flet 1.0.1)
Componente reutilizável do Cartão Físico Minimalista (escala compacta 1280-1366px).
  - ZERO caixa cinza pendurada embaixo: todas as informações ficam DENTRO do cartão.
  - Gradiente fosco escuro via `resolve_card_gradient_colors(cartao)` (2 ou 3 cores).
  - Contraste automático WCAG via `get_card_foreground_colors(colors)`.
  - Suporta `width=None` (preenche 100% de coluna proporcional `expand=1`) e
    `width` explícito (ex.: `width=320.0` no preview do modal), com `height=172.0`.
  - Chip EMV metálico discreto + `CONTACTLESS_OUTLINED` limpo (sem círculo sólido).
  - Bandeira Mastercard (2 círculos sobrepostos em `ft.Stack`) e VISA estilizada.
  - Blindagem total Anti-Gray-Box e ZERO literais hex de 8 dígitos.
=============================================================================
"""
from __future__ import annotations

import math
from typing import Callable

import flet as ft

from core import theme as T
from core.card_styles import (
    get_bandeira_wordmark,
    get_card_foreground_colors,
    resolve_card_gradient_colors,
    sanitize_ultimos_digitos,
)
from core.constants import formatar_moeda


def _safe_float(value, default: float = 0.0) -> float:
    try:
        v = float(value)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _safe_dim(value: float | int | None, fallback: float) -> float:
    v = _safe_float(value, fallback)
    return v if v > 0 else fallback


def _safe_day(value, default: int = 10) -> int:
    try:
        d = int(value)
        return max(1, min(31, d))
    except (TypeError, ValueError):
        return default


def _build_emv_chip(fg: dict) -> ft.Container:
    """Chip EMV retangular metálico translúcido discreto (puro Flet 1.0.1)."""
    chip_fill = T.cor_com_opacidade(fg["chip_bg"], 0.24)
    chip_line = fg["chip_border"]
    return ft.Container(
        width=30,
        height=20,
        border_radius=5,
        bgcolor=chip_fill,
        border=T.borda(1, chip_line),
        padding=T.pad(h=3, v=2),
        content=ft.Column(
            spacing=2,
            alignment=ft.MainAxisAlignment.CENTER,
            controls=[
                ft.Container(height=1, bgcolor=chip_line),
                ft.Row(
                    spacing=3,
                    controls=[
                        ft.Container(width=7, height=5, border_radius=1, border=T.borda(0.8, chip_line)),
                        ft.Container(width=11, height=5, border_radius=1, border=T.borda(0.8, chip_line)),
                    ],
                ),
                ft.Container(height=1, bgcolor=chip_line),
            ],
        ),
    )


def _build_bandeira_widget(bandeira: str | None, fg: dict) -> ft.Control | None:
    """Wordmark minimalista da bandeira (Mastercard em Stack; VISA italic bold)."""
    chave = str(bandeira or "").strip().lower()
    if chave in ("mastercard", "master"):
        return ft.Stack(
            width=28,
            height=18,
            controls=[
                ft.Container(
                    left=0,
                    top=0,
                    width=18,
                    height=18,
                    border_radius=9999,
                    bgcolor="#EB001B,0.88",
                ),
                ft.Container(
                    left=10,
                    top=0,
                    width=18,
                    height=18,
                    border_radius=9999,
                    bgcolor="#F79E1B,0.88",
                ),
            ],
        )

    wordmark = get_bandeira_wordmark(chave)
    if not wordmark:
        return None

    is_visa = chave == "visa"
    return ft.Text(
        wordmark,
        size=13.5 if is_visa else 12,
        weight=ft.FontWeight.W_800 if is_visa else ft.FontWeight.W_700,
        italic=is_visa,
        color=fg["primary"],
        style=ft.TextStyle(letter_spacing=0.8) if is_visa else None,
        max_lines=1,
        overflow=ft.TextOverflow.CLIP,
    )


def _build_card_shadow(is_dark: bool) -> list[ft.BoxShadow]:
    if is_dark:
        return [
            ft.BoxShadow(
                spread_radius=0,
                blur_radius=12,
                color="#000000,0.28",
                offset=ft.Offset(0, 4),
            )
        ]
    return [
        ft.BoxShadow(
            spread_radius=0,
            blur_radius=14,
            color="#0F172A,0.16",
            offset=ft.Offset(0, 5),
        )
    ]


def _format_pill_text(
    *,
    is_best_card: bool,
    conta_nome: str | None,
    dia_vencimento: int,
) -> str:
    if is_best_card:
        return f"★ Melhor hoje · Vence {dia_vencimento:02d}"
    conta_limpa = (conta_nome or "").strip()
    if conta_limpa:
        if len(conta_limpa) > 12:
            conta_limpa = conta_limpa[:11].rstrip() + "…"
        return f"Conta {conta_limpa} · Vence {dia_vencimento:02d}"
    return f"Vence dia {dia_vencimento:02d}"


def build_physical_card(
    cartao: dict,
    *,
    width: float | None = None,
    height: float = 172.0,
    fatura_atual: float | None = None,
    conta_nome: str | None = None,
    is_best_card: bool = False,
    ocultar_valores: bool = False,
    is_dark: bool | None = None,
    preview_mode: bool = False,
    show_menu: bool = True,
    on_click: Callable[[dict], None] | None = None,
    on_edit: Callable[[dict], None] | None = None,
    on_delete: Callable[[dict], None] | None = None,
    on_open_fatura: Callable[[dict], None] | None = None,
) -> ft.Container:
    """
    Constrói o Cartão Físico Minimalista DemBase (Flet 1.0.1) em escala compacta
    calibrada para 1280px–1366px (`height=172.0`, `width=None` para colunas
    proporcionais `expand=1`, ou `width` explícito no preview do modal).
    """
    card_data = cartao if isinstance(cartao, dict) else {}
    card_w = _safe_dim(width, 320.0) if width is not None else None
    card_h = _safe_dim(height, 172.0)
    dark_mode = T.IS_DARK if is_dark is None else bool(is_dark)

    gradient_colors = resolve_card_gradient_colors(card_data)
    fg = get_card_foreground_colors(gradient_colors)

    nome = str(card_data.get("nome") or "Novo Cartão").strip() or "Novo Cartão"
    ultimos = sanitize_ultimos_digitos(card_data.get("ultimos_digitos"))
    bandeira = card_data.get("bandeira")
    dia_venc = _safe_day(card_data.get("dia_vencimento"), 10)

    limite_total = max(0.0, _safe_float(card_data.get("limite_total"), 0.0))
    if "limite_disponivel" in card_data and card_data.get("limite_disponivel") is not None:
        limite_disponivel = _safe_float(card_data.get("limite_disponivel"), limite_total)
    else:
        limite_disponivel = limite_total

    if fatura_atual is not None:
        valor_fatura = _safe_float(fatura_atual, 0.0)
    elif card_data.get("fatura_atual") is not None:
        valor_fatura = _safe_float(card_data.get("fatura_atual"), 0.0)
    else:
        valor_fatura = max(0.0, limite_total - limite_disponivel)

    # Percentual de uso estritamente clamped em [0.0, 1.0] (Regra 4 Anti-Gray-Box)
    if limite_total > 0.0:
        usado = max(0.0, limite_total - limite_disponivel)
        uso_ratio = max(0.0, min(1.0, usado / limite_total))
    else:
        uso_ratio = 0.0

    # Cor da barra de progresso mantendo contraste sobre fundos escuros e claros
    if uso_ratio >= 0.85:
        bar_color = "#DC2626" if fg["is_light"] else "#FCA5A5"
    elif uso_ratio >= 0.60:
        bar_color = "#D97706" if fg["is_light"] else "#FCD34D"
    else:
        bar_color = fg["progress"]

    def _fmt_money(val: float) -> str:
        return "R$ ••••" if ocultar_valores else formatar_moeda(val)

    # ── TOPO: Chip EMV + Contactless Outlined (sem círculo sólido) + Nome/4 dígitos
    name_column_controls: list[ft.Control] = [
        ft.Text(
            nome,
            size=14,
            weight=ft.FontWeight.W_600,
            color=fg["primary"],
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
    ]
    if ultimos:
        name_column_controls.append(
            ft.Text(
                f"•••• {ultimos}",
                size=10.5,
                weight=ft.FontWeight.W_600,
                color=fg["secondary"],
                max_lines=1,
            )
        )

    contactless_icon = getattr(ft.Icons, "CONTACTLESS_OUTLINED", ft.Icons.WIFI)
    contactless_color = "#0F172A,0.45" if fg["is_light"] else "#FFFFFF,0.45"

    top_left = ft.Row(
        spacing=7,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        expand=True,
        controls=[
            _build_emv_chip(fg),
            ft.Icon(
                contactless_icon,
                size=14,
                color=contactless_color,
            ),
            ft.Column(
                spacing=1,
                tight=True,
                expand=True,
                controls=name_column_controls,
            ),
        ],
    )

    top_right_controls: list[ft.Control] = []
    bandeira_widget = _build_bandeira_widget(bandeira, fg)
    if bandeira_widget is not None:
        top_right_controls.append(bandeira_widget)

    if show_menu and not preview_mode:
        menu_items: list[ft.PopupMenuItem] = []
        open_cb = on_open_fatura or on_click
        if open_cb is not None:
            menu_items.append(
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.RECEIPT_LONG_ROUNDED, size=16),
                            ft.Text("Abrir Fatura", size=13),
                        ],
                    ),
                    on_click=lambda _, c=card_data, cb=open_cb: cb(c),
                )
            )
        if on_edit is not None:
            menu_items.append(
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.EDIT_ROUNDED, size=16),
                            ft.Text("Editar Cartão", size=13),
                        ],
                    ),
                    on_click=lambda _, c=card_data, cb=on_edit: cb(c),
                )
            )
        if on_delete is not None:
            menu_items.append(
                ft.PopupMenuItem(
                    content=ft.Row(
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.DELETE_OUTLINE_ROUNDED, size=16, color=T.ERROR),
                            ft.Text("Excluir Cartão", size=13, color=T.ERROR),
                        ],
                    ),
                    on_click=lambda _, c=card_data, cb=on_delete: cb(c),
                )
            )
        if menu_items:
            top_right_controls.append(
                ft.PopupMenuButton(
                    icon=ft.Icons.MORE_HORIZ_ROUNDED,
                    icon_size=17,
                    icon_color=T.cor_com_opacidade(fg["icon"], 0.78),
                    tooltip="Opções do cartão",
                    padding=T.pad(all_=2),
                    items=menu_items,
                )
            )

    top_row = ft.Row(
        spacing=6,
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            top_left,
            ft.Row(
                spacing=4,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=top_right_controls,
            ),
        ],
    )

    # ── MEIO: Fatura Atual + valor (esq) | Pílula conta/vencimento (dir)
    conta_label = conta_nome if conta_nome is not None else card_data.get("conta_nome")
    pill_text = _format_pill_text(
        is_best_card=is_best_card,
        conta_nome=conta_label,
        dia_vencimento=dia_venc,
    )

    middle_row = ft.Row(
        spacing=6,
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.END,
        controls=[
            ft.Column(
                spacing=1,
                tight=True,
                expand=True,
                controls=[
                    ft.Text(
                        "FATURA ATUAL",
                        size=10,
                        weight=ft.FontWeight.W_600,
                        color=fg["muted"],
                        max_lines=1,
                    ),
                    ft.Text(
                        _fmt_money(valor_fatura),
                        size=20,
                        weight=ft.FontWeight.W_700,
                        color=fg["primary"],
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ],
            ),
            ft.Container(
                padding=T.pad(h=9, v=3),
                border_radius=9999,
                bgcolor=fg["pill_bg"],
                border=T.borda(1, fg["pill_border"]),
                content=ft.Text(
                    pill_text,
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=fg["primary"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ),
        ],
    )

    # ── BASE INTEGRADA: Barra de limite + Disp / Limite
    progress_bar = ft.ProgressBar(
        value=uso_ratio,
        bar_height=5,
        color=bar_color,
        bgcolor=fg["track_bg"],
        border_radius=9999,
    )

    bottom_labels = ft.Row(
        spacing=6,
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Text(
                f"Disp. {_fmt_money(limite_disponivel)}",
                size=11,
                weight=ft.FontWeight.W_600,
                color=fg["secondary"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            ft.Text(
                f"Limite {_fmt_money(limite_total)}",
                size=11,
                weight=ft.FontWeight.W_500,
                color=fg["muted"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
        ],
    )

    bottom_section = ft.Column(
        spacing=5,
        tight=True,
        controls=[progress_bar, bottom_labels],
    )

    click_handler = (
        (lambda _, c=card_data: on_click(c))
        if (on_click is not None and not preview_mode)
        else None
    )

    card_border_color = fg["card_border"] if fg["is_light"] else "#FFFFFF,0.14"

    return ft.Container(
        width=card_w,
        height=card_h,
        border_radius=18,
        padding=ft.Padding.symmetric(horizontal=16, vertical=14),
        gradient=ft.LinearGradient(
            begin=ft.Alignment(-1.0, -1.0),
            end=ft.Alignment(1.0, 1.0),
            colors=gradient_colors,
        ),
        border=T.borda(1, card_border_color),
        shadow=_build_card_shadow(dark_mode),
        ink=click_handler is not None,
        on_click=click_handler,
        animate=ft.Animation(150, ft.AnimationCurve.EASE_OUT),
        data={
            "cartao_id": card_data.get("id"),
            "gradient_colors": gradient_colors,
            "is_light_fg": fg["is_light"],
            "uso_ratio": uso_ratio,
        },
        content=ft.Column(
            spacing=8,
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[top_row, middle_row, bottom_section],
        ),
    )
