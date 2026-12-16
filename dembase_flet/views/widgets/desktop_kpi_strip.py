"""
=============================================================================
DemBase v3 — views/widgets/desktop_kpi_strip.py (Flet 1.0.1)
Faixa 1 do Dashboard Desktop ("Modo Essencial Desktop"):
  4 cards de KPI em 4 colunas iguais, mesma altura:
  1. Livre para gastar (borda sutil primary, badge Modo Essencial, olhinho + carteira, rodapé Protegido)
  2. Receitas (seta cima verde, valor verde, legenda dinâmica de entradas)
  3. Despesas (seta baixo coral, valor coral, legenda dinâmica de lançamentos)
  4. Faturas Abertas (cartão âmbar, valor âmbar, legenda dinâmica de cartões)
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any, Callable

import flet as ft

from core import theme as T
from core.constants import formatar_moeda
from core.loading import skeleton_box
from core.theme import (
    GUTTER_LG,
    GUTTER_MD,
    GUTTER_SM,
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    borda,
    pad,
)
from views.widgets.livre_gastar_modal import (
    construir_subtitulo_livre_gastar,
    formatar_moeda_livre,
)

MASCARA_PRIVACIDADE = "R$ ••••"

_TOKENS_DARK: dict[str, str] = {
    "BG": "#0B0F17",
    "SURFACE": "#141B26",
    "SURFACE_ALT": "#1C2534",
    "BORDER": "#222D3D",
    "OUTLINE_VARIANT": "#2E3B4E",
    "TEXT_PRIMARY": "#F3F4F6",
    "TEXT_MUTED": "#9CA3AF",
    "PRIMARY": "#10B981",
    "ON_PRIMARY": "#052E1E",
    "PRIMARY_CONTAINER": "#0E2923",
    "ON_PRIMARY_CONTAINER": "#34D399",
    "SECONDARY": "#F59E0B",
    "ON_SECONDARY": "#1F1402",
    "SECONDARY_CONTAINER": "#2A1F0D",
    "ON_SECONDARY_CONTAINER": "#FBBF24",
    "ERROR": "#EF4444",
    "ON_ERROR": "#1F0505",
    "ERROR_CONTAINER": "#2B1418",
    "ON_ERROR_CONTAINER": "#F87171",
    "POT_BLUE": "#3B82F6",
    "POT_PURPLE": "#A855F7",
    "POT_CYAN": "#06B6D4",
    "POT_INDIGO": "#6366F1",
    "POT_PINK": "#EC4899",
}

_TOKENS_LIGHT: dict[str, str] = {
    "BG": "#F4F6F9",
    "SURFACE": "#FFFFFF",
    "SURFACE_ALT": "#F1F5F9",
    "BORDER": "#E5E7EB",
    "OUTLINE_VARIANT": "#CBD5E1",
    "TEXT_PRIMARY": "#0F172A",
    "TEXT_MUTED": "#637289",
    "PRIMARY": "#059669",
    "ON_PRIMARY": "#FFFFFF",
    "PRIMARY_CONTAINER": "#ECFDF5",
    "ON_PRIMARY_CONTAINER": "#065F46",
    "SECONDARY": "#D97706",
    "ON_SECONDARY": "#271400",
    "SECONDARY_CONTAINER": "#FEF3C7",
    "ON_SECONDARY_CONTAINER": "#92400E",
    "ERROR": "#DC2626",
    "ON_ERROR": "#FFFFFF",
    "ERROR_CONTAINER": "#FEE2E2",
    "ON_ERROR_CONTAINER": "#991B1B",
    "POT_BLUE": "#3B82F6",
    "POT_PURPLE": "#A855F7",
    "POT_CYAN": "#06B6D4",
    "POT_INDIGO": "#6366F1",
    "POT_PINK": "#EC4899",
}


def resolver_tokens_desktop(
    is_dark: bool = True,
    tokens: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Mescla tokens recebidos sobre a paleta oficial Stitch (Dark / Light)."""
    base = dict(_TOKENS_DARK if is_dark else _TOKENS_LIGHT)
    if isinstance(tokens, dict):
        for k, v in tokens.items():
            if isinstance(v, str) and v:
                base[k] = v
    if not is_dark and base.get("PRIMARY", "").upper() == "#059669":
        if base.get("ON_PRIMARY", "").upper() == "#02211A":
            base["ON_PRIMARY"] = "#FFFFFF"
    return base


def _valor_seguro(valor: Any) -> float:
    try:
        v = float(valor or 0.0)
        return v if math.isfinite(v) else 0.0
    except Exception:
        return 0.0


def _fmt_moeda(valor: Any, privacy_hidden: bool) -> str:
    return formatar_moeda_livre(valor, privacy_hidden=privacy_hidden, mascara=MASCARA_PRIVACIDADE)


def _sombra_card(is_dark: bool) -> ft.BoxShadow | None:
    if is_dark:
        return None
    return ft.BoxShadow(
        spread_radius=0,
        blur_radius=4,
        color=ft.Colors.with_opacity(0.05, "#0F172A"),
        offset=ft.Offset(0, 1),
    )


def _icone_box(icone: Any, cor_icone: str, cor_fundo: str) -> ft.Container:
    return ft.Container(
        width=32,
        height=32,
        border_radius=RADIUS_SM,
        bgcolor=cor_fundo,
        alignment=ft.Alignment(0, 0),
        content=ft.Icon(icone, size=16, color=cor_icone),
    )


def _invocar(cb: Callable | None, e: Any) -> None:
    if not callable(cb):
        return
    try:
        cb(e)
    except TypeError:
        cb()


def build_desktop_kpi_strip(
    *,
    livre_gastar: float = 0.0,
    livre_projetado_mes: float | None = None,
    subtitulo_prefixo: str | None = None,
    livre_gastar_detalhe: dict[str, Any] | None = None,
    receitas: float = 0.0,
    qtd_entradas: int = 0,
    despesas: float = 0.0,
    qtd_despesas: int = 0,
    faturas_abertas: float = 0.0,
    qtd_cartoes: int = 0,
    nome_modo: str = "Modo Essencial",
    protegido_texto: str = "Protegido · contas fixas reservadas",
    privacy_hidden: bool = False,
    is_dark: bool = True,
    is_loading: bool = False,
    tokens: dict[str, Any] | None = None,
    on_click_livre: Callable | None = None,
    on_click_receitas: Callable | None = None,
    on_click_despesas: Callable | None = None,
    on_click_faturas: Callable | None = None,
    on_toggle_privacy: Callable | None = None,
    on_click_modo: Callable | None = None,
) -> ft.ResponsiveRow:
    """
    Constrói a Faixa 1 do Dashboard Desktop com 4 KPIs de mesma altura em
    grade responsiva de 4 colunas (`col={"xs": 12, "md": 6, "lg": 3}`).
    """
    tk = resolver_tokens_desktop(is_dark=is_dark, tokens=tokens)
    sombra = _sombra_card(is_dark)

    v_livre = _valor_seguro(livre_gastar)
    v_receitas = _valor_seguro(receitas)
    v_despesas = _valor_seguro(despesas)
    v_faturas = _valor_seguro(faturas_abertas)
    n_entradas = max(0, int(qtd_entradas or 0))
    n_despesas = max(0, int(qtd_despesas or 0))
    n_cartoes = max(0, int(qtd_cartoes or 0))

    col_kpi = {"xs": 12, "md": 6, "lg": 3}
    card_height = 148

    # ------------------------------------------------------------------
    # KPI 1 — Livre para gastar (destaque sutil primary)
    # ------------------------------------------------------------------
    selo_modo = ft.Container(
        bgcolor=T.cor_com_opacidade(tk["PRIMARY_CONTAINER"], 0.85) if is_dark else tk["PRIMARY_CONTAINER"],
        border_radius=RADIUS_FULL,
        padding=pad(h=8, v=2),
        ink=callable(on_click_modo),
        on_click=(lambda e: _invocar(on_click_modo, e)) if callable(on_click_modo) else None,
        tooltip="Gerenciar modo da tela inicial" if callable(on_click_modo) else None,
        content=ft.Text(
            f"• {str(nome_modo or 'Modo Essencial').strip()}",
            size=11,
            weight=ft.FontWeight.W_600,
            color=tk["ON_PRIMARY_CONTAINER"],
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
    )

    olhinho_ctrl = ft.Container(
        width=26,
        height=26,
        border_radius=RADIUS_FULL,
        alignment=ft.Alignment(0, 0),
        ink=callable(on_toggle_privacy),
        on_click=(lambda e: _invocar(on_toggle_privacy, e)) if callable(on_toggle_privacy) else None,
        tooltip="Ocultar ou exibir valores",
        content=ft.Icon(
            ft.Icons.VISIBILITY_OFF_OUTLINED if privacy_hidden else ft.Icons.VISIBILITY_OUTLINED,
            size=16,
            color=tk["TEXT_MUTED"],
        ),
    )

    subtitulo_livre, subtitulo_negativo = construir_subtitulo_livre_gastar(
        livre_projetado_mes=livre_projetado_mes,
        subtitulo_prefixo=subtitulo_prefixo,
        livre_gastar_detalhe=livre_gastar_detalhe,
        protegido_texto=protegido_texto,
        privacy_hidden=privacy_hidden,
        fallback_legado="Protegido · contas fixas reservadas",
    )
    tem_proj_explicita = (
        livre_projetado_mes is not None
        or (isinstance(livre_gastar_detalhe, dict) and "livre_projetado_mes" in livre_gastar_detalhe)
    )

    cor_valor_livre = tk["ERROR"] if (not privacy_hidden and v_livre < -0.005) else tk["TEXT_PRIMARY"]
    cor_rodape_livre = tk["PRIMARY"] if is_dark else tk["ON_PRIMARY_CONTAINER"]
    if subtitulo_negativo or ((not tem_proj_explicita) and (not privacy_hidden) and v_livre < -0.005):
        cor_rodape_livre = tk["ERROR"]

    valor_livre_ctrl: ft.Control = (
        skeleton_box(tk, width=156, height=28, border_radius=RADIUS_SM, is_dark=is_dark)
        if is_loading
        else ft.Text(
            _fmt_moeda(v_livre, privacy_hidden),
            size=28,
            weight=ft.FontWeight.BOLD,
            color=cor_valor_livre,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
    )

    rodape_livre_ctrl: ft.Control = (
        ft.Row(
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                skeleton_box(tk, width=14, height=14, border_radius=RADIUS_FULL, is_dark=is_dark),
                ft.Text(
                    "Carregando...",
                    size=11.5,
                    color=tk["TEXT_MUTED"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    expand=True,
                ),
            ],
        )
        if is_loading
        else ft.Row(
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(
                    ft.Icons.VERIFIED_USER_OUTLINED,
                    size=15,
                    color=cor_rodape_livre,
                ),
                ft.Text(
                    subtitulo_livre,
                    size=11.5,
                    color=cor_rodape_livre,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    expand=True,
                ),
            ],
        )
    )

    kpi_livre = ft.Container(
        col=col_kpi,
        height=card_height,
        bgcolor=tk["SURFACE"],
        gradient=T.build_kpi_subtle_gradient("#10B981" if is_dark else "#059669", is_dark),
        border_radius=RADIUS_LG,
        border=borda(1, T.cor_com_opacidade(tk["PRIMARY"], 0.40)),
        shadow=sombra,
        padding=pad(all_=GUTTER_LG),
        ink=(not is_loading) and callable(on_click_livre),
        on_click=(lambda e: _invocar(on_click_livre, e)) if ((not is_loading) and callable(on_click_livre)) else None,
        tooltip="Ver detalhes de Livre para gastar (Hoje e Projeção do Mês)" if ((not is_loading) and callable(on_click_livre)) else None,
        content=ft.Column(
            spacing=GUTTER_SM,
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                    spacing=GUTTER_SM,
                    controls=[
                        ft.Column(
                            spacing=4,
                            expand=True,
                            controls=[
                                ft.Text(
                                    "Livre para gastar",
                                    size=12,
                                    weight=ft.FontWeight.W_500,
                                    color=tk["TEXT_MUTED"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                selo_modo,
                            ],
                        ),
                        ft.Row(
                            spacing=6,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                olhinho_ctrl,
                                _icone_box(
                                    ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED,
                                    tk["PRIMARY"],
                                    tk["PRIMARY_CONTAINER"],
                                ),
                            ],
                        ),
                    ],
                ),
                valor_livre_ctrl,
                rodape_livre_ctrl,
            ],
        ),
    )

    # ------------------------------------------------------------------
    # Helper para KPIs 2, 3 e 4 (Receitas, Despesas, Faturas Abertas)
    # ------------------------------------------------------------------
    def _card_kpi_padrao(
        titulo: str,
        valor: float,
        legenda: str,
        icone: Any,
        cor_valor: str,
        cor_icone_bg: str,
        cor_gradiente: str,
        on_click: Callable | None,
    ) -> ft.Container:
        valor_ctrl: ft.Control = (
            skeleton_box(tk, width=136, height=28, border_radius=RADIUS_SM, is_dark=is_dark)
            if is_loading
            else ft.Text(
                _fmt_moeda(valor, privacy_hidden),
                size=28,
                weight=ft.FontWeight.BOLD,
                color=cor_valor,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )
        legenda_ctrl: ft.Control = (
            skeleton_box(tk, width=104, height=12, border_radius=RADIUS_SM, is_dark=is_dark)
            if is_loading
            else ft.Text(
                legenda,
                size=12,
                color=tk["TEXT_MUTED"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
        )
        return ft.Container(
            col=col_kpi,
            height=card_height,
            bgcolor=tk["SURFACE"],
            gradient=T.build_kpi_subtle_gradient(cor_gradiente, is_dark),
            border_radius=RADIUS_LG,
            border=borda(1, tk["BORDER"]),
            shadow=sombra,
            padding=pad(all_=GUTTER_LG),
            ink=(not is_loading) and callable(on_click),
            on_click=(lambda e: _invocar(on_click, e)) if ((not is_loading) and callable(on_click)) else None,
            content=ft.Column(
                spacing=GUTTER_SM,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=GUTTER_SM,
                        controls=[
                            ft.Text(
                                titulo,
                                size=12,
                                weight=ft.FontWeight.W_500,
                                color=tk["TEXT_MUTED"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                            _icone_box(icone, cor_valor, cor_icone_bg),
                        ],
                    ),
                    valor_ctrl,
                    legenda_ctrl,
                ],
            ),
        )

    leg_entradas = f"{n_entradas} entrada no mês" if n_entradas == 1 else f"{n_entradas} entradas no mês"
    leg_despesas = f"{n_despesas} lançamento" if n_despesas == 1 else f"{n_despesas} lançamentos"
    leg_cartoes = f"{n_cartoes} cartão no mês" if n_cartoes == 1 else f"{n_cartoes} cartões no mês"

    kpi_receitas = _card_kpi_padrao(
        titulo="Receitas",
        valor=v_receitas,
        legenda=leg_entradas,
        icone=ft.Icons.ARROW_UPWARD_ROUNDED,
        cor_valor=tk["PRIMARY"],
        cor_icone_bg=tk["PRIMARY_CONTAINER"],
        cor_gradiente="#10B981" if is_dark else "#059669",
        on_click=on_click_receitas,
    )

    kpi_despesas = _card_kpi_padrao(
        titulo="Despesas",
        valor=v_despesas,
        legenda=leg_despesas,
        icone=ft.Icons.ARROW_DOWNWARD_ROUNDED,
        cor_valor=tk["ERROR"],
        cor_icone_bg=tk["ERROR_CONTAINER"],
        cor_gradiente="#EF4444" if is_dark else "#DC2626",
        on_click=on_click_despesas,
    )

    kpi_faturas = _card_kpi_padrao(
        titulo="Faturas Abertas",
        valor=v_faturas,
        legenda=leg_cartoes,
        icone=ft.Icons.CREDIT_CARD_OUTLINED,
        cor_valor=tk["SECONDARY"],
        cor_icone_bg=tk["SECONDARY_CONTAINER"],
        cor_gradiente="#F59E0B" if is_dark else "#D97706",
        on_click=on_click_faturas,
    )

    return ft.ResponsiveRow(
        columns=12,
        spacing=GUTTER_LG,
        run_spacing=GUTTER_LG,
        controls=[kpi_livre, kpi_receitas, kpi_despesas, kpi_faturas],
    )
