"""
=============================================================================
DemBase v3 — views/notificacoes_view.py  (Flet 1.0.1)
Tela dedicada Mobile (e acessível via rota `/notificacoes`) da Central de
Alertas no Sininho com 2 abas ("Para Aprovar" e "Avisos"), navegação rápida
por toque e deslize horizontal (`GestureDetector`), Dark & Light Mode.
=============================================================================
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

import flet as ft

from core.constants import ROTA_NOTIFICACOES
from core.nav import ir_voz, voltar
import core.theme as T
from core.theme import borda_bottom, pad
from views.widgets.inbox_sheet import criar_conteudo_central_notificacoes


def criar_view_notificacoes(
    page: ft.Page,
    match: Any = None,
) -> ft.View:
    """
    Constrói a view dedicada `/notificacoes` (especialmente otimizada para Mobile).
    Suporta query `?aba=para_aprovar` ou `?aba=avisos`.
    """
    aba_inicial = "para_aprovar"
    if match is not None:
        try:
            aba_q = match.get("aba") if hasattr(match, "get") else None
            if aba_q and str(aba_q).strip().lower() == "avisos":
                aba_inicial = "avisos"
        except Exception:
            pass

    central = criar_conteudo_central_notificacoes(
        page,
        aba_inicial=aba_inicial,
        modo_tela_cheia=True,
        habilitar_swipe=True,
    )

    btn_voltar = ft.IconButton(
        icon=ft.Icons.ARROW_BACK_ROUNDED,
        icon_color=T.TEXT_PRIMARY,
        tooltip="Voltar",
        on_click=lambda _: voltar(page, "/dashboard"),
    )

    btn_gravar = ft.FilledButton(
        content="+ Voz",
        icon=ft.Icons.MIC_ROUNDED,
        on_click=lambda _: ir_voz(page),
        style=ft.ButtonStyle(
            bgcolor=T.NEON,
            color=T.ON_NEON,
            icon_color=T.ON_NEON,
            overlay_color=T.NEON_HOVER,
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(h=11, v=7),
            text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_700),
        ),
    )

    header = ft.Container(
        content=ft.Row(
            controls=[
                btn_voltar,
                ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED, color=T.PRIMARY, size=20),
                        ft.Text(
                            "Notificações",
                            size=17,
                            weight=ft.FontWeight.W_700,
                            color=T.TEXT_PRIMARY,
                        ),
                        central["badge_total_pill"],
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    expand=True,
                ),
                btn_gravar,
            ],
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=T.SURFACE,
        padding=pad(left=6, right=12, top=8, bottom=8),
        border=borda_bottom(1, T.BORDER),
    )

    dica_swipe = ft.Container(
        content=ft.Text(
            "Toque nas abas ou deslize lateralmente para alternar",
            size=11,
            color=T.TEXT_MUTED,
            text_align=ft.TextAlign.CENTER,
        ),
        padding=pad(h=14, top=4, bottom=2),
        alignment=T.centro(),
    )

    corpo = ft.SafeArea(
        content=ft.Column(
            controls=[
                header,
                central["conteudo"],
                dica_swipe,
            ],
            spacing=0,
            expand=True,
        ),
        expand=True,
    )

    # Dispara carregamento assíncrono se houver event loop rodando
    try:
        loop = getattr(page, "loop", None)
        if isinstance(loop, asyncio.AbstractEventLoop) and loop.is_running() and hasattr(page, "run_task"):
            page.run_task(central["recarregar"], True)
    except Exception:
        pass

    view = ft.View(
        route=ROTA_NOTIFICACOES,
        can_pop=True,
        bgcolor=T.BG,
        padding=0,
        controls=[corpo],
    )
    # Expõe referência leve para testes/inspeção
    view.data = central
    return view
