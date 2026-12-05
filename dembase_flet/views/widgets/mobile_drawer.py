"""
=============================================================================
DemBase v3 — views/widgets/mobile_drawer.py (Flet 1.0.1)
Menu Lateral (Navigation Drawer) fiel ao protótipo do Stitch
(`in_cio_menu_lateral_drawer.html`), adaptado para Dark e Light Mode.
=============================================================================
"""
from __future__ import annotations

from typing import Callable
import flet as ft

from core import theme as T
from core.theme import (
    pad,
    borda,
    RADIUS_MD,
    RADIUS_FULL,
    GUTTER_XS,
    GUTTER_SM,
    GUTTER_MD,
    GUTTER_LG,
)


def criar_drawer_mobile_stitch(
    page: ft.Page,
    nome_usuario: str,
    subtitulo_perfil: str,
    on_toggle_tema: Callable,
    on_navegar_rota: Callable[[str], None],
    on_abrir_gerenciar_home: Callable,
    on_logout: Callable,
    tokens: dict | None = None,
) -> ft.NavigationDrawer:
    """
    Constrói o NavigationDrawer fiel ao Stitch com:
    - Cabeçalho: Avatar com inicial, nome real, perfil ativo, botão Sol/Lua e botão X
    - Seção Organização: Minhas Contas, Seus 6 Potes, DemBoxes (Caixinhas),
      Investimentos, Plano de Dívidas, Perfil Trabalho / Entregas (badge Avançado)
    - Seção Sistema: Recursos do DemBase (Modo Essencial) (badge Ativo),
      Categorias & Regras, Configurações
    - Rodapé: Sair da conta (coral suave)
    """
    tk = tokens or T.obter_tokens_tema(page)
    eh_dark = bool(tk.get("IS_DARK", True))
    inicial = (str(nome_usuario or "U").strip()[:1] or "U").upper()

    drawer_ref: list[ft.NavigationDrawer | None] = [None]

    def _fechar_drawer(_=None):
        drw = drawer_ref[0]
        if drw is not None:
            drw.open = False
            try:
                drw.update()
            except Exception:
                pass
        try:
            page.update()
        except Exception:
            pass

    async def _ao_alternar_tema(_=None):
        _fechar_drawer()
        res = on_toggle_tema()
        if hasattr(res, "__await__"):
            await res

    def _ao_clicar_rota(rota: str):
        def _handler(_=None):
            _fechar_drawer()
            on_navegar_rota(rota)
        return _handler

    def _ao_clicar_gerenciar(_=None):
        _fechar_drawer()
        on_abrir_gerenciar_home()

    async def _ao_clicar_logout(_=None):
        _fechar_drawer()
        res = on_logout()
        if hasattr(res, "__await__"):
            await res

    def _item_menu(
        icone,
        label: str,
        on_click,
        cor_icone: str | None = None,
        badge_texto: str | None = None,
        badge_destaque: bool = False,
        mostrar_seta: bool = True,
    ) -> ft.Container:
        direita: list[ft.Control] = []
        if badge_texto:
            direita.append(
                ft.Container(
                    bgcolor=tk["PRIMARY_CONTAINER"] if badge_destaque else tk["SURFACE_ALT"],
                    border=None if badge_destaque else borda(1, tk["BORDER"]),
                    border_radius=RADIUS_FULL,
                    padding=pad(h=8, v=2),
                    content=ft.Text(
                        badge_texto,
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=tk["ON_PRIMARY_CONTAINER"] if badge_destaque else tk["TEXT_MUTED"],
                    ),
                )
            )
        if mostrar_seta:
            direita.append(
                ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, size=18, color=tk["TEXT_MUTED"])
            )

        return ft.Container(
            border_radius=RADIUS_MD,
            padding=pad(h=8, v=10),
            ink=True,
            on_click=on_click,
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Row(
                        spacing=GUTTER_MD,
                        expand=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(icone, size=20, color=cor_icone or tk["TEXT_MUTED"]),
                            ft.Text(
                                label,
                                size=14,
                                color=tk["TEXT_PRIMARY"],
                                max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS,
                                expand=True,
                            ),
                        ],
                    ),
                    ft.Row(spacing=4, tight=True, controls=direita),
                ],
            ),
        )

    # Cabeçalho do Drawer
    cabecalho = ft.Container(
        padding=pad(bottom=GUTTER_MD),
        border=ft.Border(bottom=ft.BorderSide(1, tk["BORDER"])),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=GUTTER_SM,
            controls=[
                ft.Row(
                    spacing=GUTTER_MD,
                    expand=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            width=44,
                            height=44,
                            border_radius=RADIUS_FULL,
                            bgcolor=tk["PRIMARY_CONTAINER"],
                            border=borda(1, T.cor_com_opacidade(tk["PRIMARY"], 0.40)),
                            alignment=ft.Alignment(0, 0),
                            content=ft.Text(
                                inicial,
                                size=16,
                                weight=ft.FontWeight.W_600,
                                color=tk["ON_PRIMARY_CONTAINER"],
                            ),
                        ),
                        ft.Column(
                            spacing=1,
                            expand=True,
                            controls=[
                                ft.Text(
                                    nome_usuario,
                                    size=16,
                                    weight=ft.FontWeight.W_600,
                                    color=tk["TEXT_PRIMARY"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    subtitulo_perfil,
                                    size=12,
                                    color=tk["TEXT_MUTED"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Row(
                    spacing=6,
                    tight=True,
                    controls=[
                        ft.Container(
                            width=36,
                            height=36,
                            border_radius=RADIUS_MD,
                            bgcolor=tk["SURFACE_ALT"],
                            border=borda(1, tk["BORDER"]),
                            alignment=ft.Alignment(0, 0),
                            ink=True,
                            tooltip="Alternar para tema claro" if eh_dark else "Alternar para tema escuro",
                            on_click=_ao_alternar_tema,
                            content=ft.Icon(
                                ft.Icons.LIGHT_MODE_ROUNDED if eh_dark else ft.Icons.DARK_MODE_ROUNDED,
                                size=18,
                                color=tk["SECONDARY"] if eh_dark else tk["TEXT_PRIMARY"],
                            ),
                        ),
                        ft.Container(
                            width=36,
                            height=36,
                            border_radius=RADIUS_MD,
                            bgcolor=tk["SURFACE_ALT"],
                            border=borda(1, tk["BORDER"]),
                            alignment=ft.Alignment(0, 0),
                            ink=True,
                            tooltip="Fechar menu lateral",
                            on_click=_fechar_drawer,
                            content=ft.Icon(
                                ft.Icons.CLOSE_ROUNDED,
                                size=18,
                                color=tk["TEXT_MUTED"],
                            ),
                        ),
                    ],
                ),
            ],
        ),
    )

    # Seção Organização
    secao_org = ft.Column(
        spacing=GUTTER_XS,
        controls=[
            ft.Container(
                padding=pad(left=8, bottom=4),
                content=ft.Text("Organização", size=11, weight=ft.FontWeight.W_600, color=tk["TEXT_MUTED"]),
            ),
            _item_menu(ft.Icons.ACCOUNT_BALANCE_OUTLINED, "Minhas Contas", _ao_clicar_rota("/contas")),
            _item_menu(ft.Icons.DONUT_LARGE_ROUNDED, "Seus 6 Potes", _ao_clicar_rota("/dashboard"), cor_icone=tk["PRIMARY"]),
            _item_menu(ft.Icons.INVENTORY_2_OUTLINED, "DemBoxes (Caixinhas)", _ao_clicar_rota("/caixinhas")),
            _item_menu(ft.Icons.TRENDING_UP_ROUNDED, "Investimentos", _ao_clicar_rota("/investimentos")),
            _item_menu(ft.Icons.RECEIPT_LONG_OUTLINED, "Plano de Dívidas", _ao_clicar_rota("/caixinhas")),
            _item_menu(
                ft.Icons.TWO_WHEELER_ROUNDED,
                "Perfil Trabalho / Entregas",
                _ao_clicar_rota("/trabalho"),
                badge_texto="Avançado",
            ),
        ],
    )

    # Seção Sistema
    secao_sistema = ft.Container(
        padding=pad(top=GUTTER_SM),
        border=ft.Border(top=ft.BorderSide(1, tk["BORDER"])),
        content=ft.Column(
            spacing=GUTTER_XS,
            controls=[
                ft.Container(
                    padding=pad(left=8, bottom=4),
                    content=ft.Text("Sistema", size=11, weight=ft.FontWeight.W_600, color=tk["TEXT_MUTED"]),
                ),
                _item_menu(
                    ft.Icons.TUNE_ROUNDED,
                    "Recursos do DemBase (Modo Essencial)",
                    _ao_clicar_gerenciar,
                    cor_icone=tk["PRIMARY"],
                    badge_texto="Ativo",
                    badge_destaque=True,
                    mostrar_seta=False,
                ),
                _item_menu(ft.Icons.SELL_OUTLINED, "Categorias & Regras", _ao_clicar_rota("/configuracoes?aba=categorias")),
                _item_menu(ft.Icons.SETTINGS_OUTLINED, "Configurações", _ao_clicar_rota("/configuracoes")),
            ],
        ),
    )

    # Rodapé: Sair da conta
    rodape = ft.Container(
        padding=pad(top=GUTTER_MD),
        border=ft.Border(top=ft.BorderSide(1, tk["BORDER"])),
        content=ft.Container(
            border_radius=RADIUS_MD,
            padding=pad(h=8, v=10),
            ink=True,
            on_click=_ao_clicar_logout,
            content=ft.Row(
                spacing=GUTTER_MD,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.LOGOUT_ROUNDED, size=20, color=tk["ERROR"]),
                    ft.Text(
                        "Sair da conta",
                        size=14,
                        weight=ft.FontWeight.W_600,
                        color=tk["ERROR"],
                    ),
                ],
            ),
        ),
    )

    conteudo_drawer = ft.Container(
        bgcolor=tk["SURFACE"],
        padding=pad(all_=GUTTER_LG),
        expand=True,
        content=ft.Column(
            expand=True,
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            spacing=GUTTER_LG,
            controls=[
                ft.Column(
                    spacing=GUTTER_LG,
                    scroll=ft.ScrollMode.AUTO,
                    expand=True,
                    controls=[cabecalho, secao_org, secao_sistema],
                ),
                rodape,
            ],
        ),
    )

    drawer = ft.NavigationDrawer(
        bgcolor=tk["SURFACE"],
        controls=[conteudo_drawer],
    )
    drawer_ref[0] = drawer
    return drawer
