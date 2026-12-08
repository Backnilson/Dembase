"""
DemBase v3 — core/loading.py
Placeholders, skeletons e card de erro de carregamento:
evita exibir `R$ 0,00` falso ou estados vazios antes do payload real.
"""
from __future__ import annotations

import math
from typing import Any, Callable

import flet as ft

PLACEHOLDER_CARREGANDO = "Carregando dados..."
PLACEHOLDER_INDISPONIVEL = "—"


def esta_carregando(texto: Any) -> bool:
    return str(getattr(texto, "value", texto) or "") == PLACEHOLDER_CARREGANDO


def finalizar_placeholders(*textos: Any) -> None:
    """Se a carga falhou (valor ainda é o placeholder), troca por '—' (nunca zero falso)."""
    for t in textos:
        try:
            if esta_carregando(t):
                t.value = PLACEHOLDER_INDISPONIVEL
        except Exception:
            pass


def resolver_cor_skeleton(
    tokens: dict[str, Any] | None = None,
    *,
    is_dark: bool = True,
) -> str:
    """Retorna a cor de skeleton sutil compatível com Dark e Light Mode."""
    if isinstance(tokens, dict):
        for chave in ("surface_container_high", "SURFACE_ALT", "outline", "BORDER"):
            val = tokens.get(chave)
            if isinstance(val, str) and val.strip():
                return val
    return "#1C2534" if is_dark else "#E5E7EB"


def skeleton_box(
    tokens: dict[str, Any] | None = None,
    *,
    width: int | float | None = None,
    height: int | float = 14,
    border_radius: int | float = 8,
    expand: bool | int | None = None,
    is_dark: bool = True,
    cor: str | None = None,
    data: str = "skeleton_placeholder",
) -> ft.Container:
    """
    Bloco/barra skeleton minimalista 100% blindado contra Gray Box (Flet 1.0.1):
    - height e border_radius sempre finitos e >= 0;
    - width apenas se finito e > 0;
    - expand apenas bool ou int >= 1.
    """
    h = float(height) if (isinstance(height, (int, float)) and math.isfinite(height) and height > 0) else 14.0
    br = float(border_radius) if (isinstance(border_radius, (int, float)) and math.isfinite(border_radius) and border_radius >= 0) else 8.0
    w = None
    if width is not None and isinstance(width, (int, float)) and not isinstance(width, bool):
        if math.isfinite(width) and width > 0:
            w = float(width)

    exp_seguro: bool | int | None = None
    if isinstance(expand, bool):
        exp_seguro = expand
    elif isinstance(expand, int) and expand >= 1:
        exp_seguro = expand

    kwargs: dict[str, Any] = {
        "data": data,
        "height": h,
        "border_radius": br,
        "bgcolor": cor or resolver_cor_skeleton(tokens, is_dark=is_dark),
    }
    if w is not None:
        kwargs["width"] = w
    if exp_seguro is not None:
        kwargs["expand"] = exp_seguro
    return ft.Container(**kwargs)


def construir_card_erro_dashboard(
    mensagem: str,
    on_retry: Callable | None = None,
    *,
    is_dark: bool = True,
    tokens: dict[str, Any] | None = None,
) -> ft.Container:
    """
    Card discreto de erro de carregamento com botão 'Tentar novamente'.
    Substitui qualquer fallback enganoso de `R$ 0,00` quando há falha real de rede/Supabase.
    """
    tk = tokens if isinstance(tokens, dict) else {}
    bg_card = str(tk.get("ERROR_CONTAINER") or tk.get("error_container") or ("#2B1418" if is_dark else "#FEE2E2"))
    fg_title = str(tk.get("ON_ERROR_CONTAINER") or tk.get("on_error_container") or ("#F87171" if is_dark else "#991B1B"))
    cor_icone = str(tk.get("ERROR") or tk.get("error") or ("#EF4444" if is_dark else "#DC2626"))
    cor_muted = str(tk.get("TEXT_MUTED") or tk.get("on_surface_variant") or ("#9CA3AF" if is_dark else "#637289"))
    cor_primary = str(tk.get("PRIMARY") or tk.get("primary") or ("#10B981" if is_dark else "#059669"))
    cor_on_primary = str(tk.get("ON_PRIMARY") or tk.get("on_primary") or ("#052E1E" if is_dark else "#FFFFFF"))

    msg_limpa = str(mensagem or "Não foi possível carregar os dados do período.").strip()

    def _clicar_retry(e: Any = None) -> None:
        if not callable(on_retry):
            return
        try:
            on_retry(e)
        except TypeError:
            on_retry()

    btn_retry = ft.Container(
        data="dashboard_error_retry_btn",
        bgcolor=cor_primary,
        border_radius=10,
        padding=ft.Padding.symmetric(horizontal=14, vertical=8),
        ink=callable(on_retry),
        on_click=_clicar_retry if callable(on_retry) else None,
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.REFRESH_ROUNDED, size=15, color=cor_on_primary),
                ft.Text(
                    "Tentar novamente",
                    size=12.5,
                    weight=ft.FontWeight.W_600,
                    color=cor_on_primary,
                ),
            ],
        ),
    )

    return ft.Container(
        data="dashboard_error_card",
        bgcolor=bg_card,
        border=ft.Border.all(1, ft.Colors.with_opacity(0.35, cor_icone)),
        border_radius=14,
        padding=ft.Padding.symmetric(horizontal=16, vertical=12),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=12,
            controls=[
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    expand=True,
                    controls=[
                        ft.Icon(ft.Icons.CLOUD_OFF_ROUNDED, size=20, color=cor_icone),
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    "Não foi possível carregar os dados do período",
                                    size=13,
                                    weight=ft.FontWeight.W_600,
                                    color=fg_title,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    msg_limpa,
                                    size=11.5,
                                    color=cor_muted,
                                    max_lines=2,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                btn_retry,
            ],
        ),
    )
