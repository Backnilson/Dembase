"""
=============================================================================
DemBase v3 — views/widgets/mobile_drawer.py (Flet 1.0.1)
Menu Lateral customizado via `page.overlay` + `ft.Stack`, fiel ao protótipo
do Stitch (`in_cio_menu_lateral_drawer.html`), adaptado para Dark e Light Mode.

Por que `page.overlay` + `ft.Stack` em vez de `ft.NavigationDrawer`?
- No Flet 1.0.1, `ft.NavigationDrawer` não possui atributo `open` (definir
  `drawer.open = True` era no-op silencioso no Web).
- Montar o Drawer em `page.overlay` cobre toda a viewport (inclusive Header,
  BottomAppBar e FAB), com abertura e fechamento 100% instantâneos no Chrome
  Mobile e Desktop e limpeza garantida entre navegações.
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


def limpar_drawers_mobile_overlay(page: ft.Page | None) -> int:
    """
    Remove do `page.overlay` qualquer instância anterior do Drawer lateral
    customizado, evitando overlays órfãos em trocas de rota, tema ou resize.
    """
    if page is None:
        return 0
    removidos = 0
    try:
        overlay = getattr(page, "overlay", None)
        if not isinstance(overlay, list):
            return 0
        mantidos = []
        for ctrl in list(overlay):
            if getattr(ctrl, "_dembase_mobile_drawer", False):
                try:
                    ctrl.visible = False
                    ctrl.aberto = False
                except Exception:
                    pass
                removidos += 1
            else:
                mantidos.append(ctrl)
        if removidos:
            overlay[:] = mantidos
    except Exception:
        pass
    return removidos


def criar_drawer_mobile_stitch(
    page: ft.Page,
    nome_usuario: str,
    subtitulo_perfil: str,
    on_toggle_tema: Callable,
    on_navegar_rota: Callable[[str], None],
    on_abrir_gerenciar_home: Callable,
    on_logout: Callable,
    tokens: dict | None = None,
    obter_subtitulo_perfil: Callable[[], str] | None = None,
) -> ft.Stack:
    """
    Constrói o Menu Lateral (Drawer) customizado via `page.overlay` / `ft.Stack`
    fiel ao Stitch (`in_cio_menu_lateral_drawer.html`), com:
    - Backdrop escuro clicável para fechar imediatamente
    - Painel lateral esquerdo (~80% da largura, teto 320px)
    - Cabeçalho: Avatar com inicial, nome real, perfil ativo, botão Sol/Lua e botão X
    - Seção Organização: Minhas Contas, Seus 6 Potes, DemBoxes (Caixinhas),
      Investimentos, Plano de Dívidas, Perfil Trabalho / Entregas (badge Avançado)
    - Seção Sistema: Recursos do DemBase (Modo Essencial) (badge Ativo),
      Categorias & Regras, Configurações
    - Rodapé: Sair da conta (coral)
    """
    tk = tokens or T.obter_tokens_tema(page)
    eh_dark = bool(tk.get("IS_DARK", True))
    inicial = (str(nome_usuario or "U").strip()[:1] or "U").upper()

    drawer_ref: list[ft.Stack | None] = [None]
    painel_ref: list[ft.Container | None] = [None]

    def _calcular_largura_painel() -> int:
        try:
            largura_pg = float(getattr(page, "width", None) or 390)
        except (TypeError, ValueError):
            largura_pg = 390.0
        if largura_pg <= 0:
            largura_pg = 390.0
        return int(min(320, max(256, round(largura_pg * 0.80))))

    txt_subtitulo = ft.Text(
        subtitulo_perfil,
        size=12,
        color=tk["TEXT_MUTED"],
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )

    def _fechar_drawer(_=None):
        drw = drawer_ref[0]
        if drw is not None:
            drw.aberto = False
            drw.visible = False
        limpar_drawers_mobile_overlay(page)
        try:
            page.update()
        except Exception:
            pass

    def _abrir_drawer(_=None):
        drw = drawer_ref[0]
        if drw is None:
            return
        limpar_drawers_mobile_overlay(page)
        if painel_ref[0] is not None:
            painel_ref[0].width = _calcular_largura_painel()
        if callable(obter_subtitulo_perfil):
            try:
                novo_sub = obter_subtitulo_perfil()
                if novo_sub:
                    txt_subtitulo.value = novo_sub
            except Exception:
                pass
        drw.visible = True
        drw.aberto = True
        try:
            if not any(c is drw for c in page.overlay):
                page.overlay.append(drw)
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

    itens_menu: dict[str, ft.Container] = {}

    def _item_menu(
        chave: str,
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

        ctrl = ft.Container(
            data=f"drawer_item_{chave}",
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
        ctrl._dembase_bypass_guard = True
        itens_menu[chave] = ctrl
        return ctrl

    btn_tema = ft.Container(
        data="drawer_btn_tema",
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
    )
    btn_tema._dembase_bypass_guard = True

    btn_fechar = ft.Container(
        data="drawer_btn_fechar",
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
    )
    btn_fechar._dembase_bypass_guard = True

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
                                txt_subtitulo,
                            ],
                        ),
                    ],
                ),
                ft.Row(
                    spacing=6,
                    tight=True,
                    controls=[btn_tema, btn_fechar],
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
            _item_menu("contas", ft.Icons.ACCOUNT_BALANCE_OUTLINED, "Minhas Contas", _ao_clicar_rota("/contas")),
            _item_menu(
                "potes",
                ft.Icons.DONUT_LARGE_ROUNDED,
                "Seus 6 Potes",
                _ao_clicar_rota("/configuracoes?aba=potes"),
                cor_icone=tk["PRIMARY"],
            ),
            _item_menu("demboxes", ft.Icons.INVENTORY_2_OUTLINED, "DemBoxes (Caixinhas)", _ao_clicar_rota("/caixinhas")),
            _item_menu(
                "ondas",
                ft.Icons.WAVES_ROUNDED,
                "Plano de Ondas",
                _ao_clicar_rota("/ondas"),
                cor_icone=tk["PRIMARY"],
            ),
            _item_menu("investimentos", ft.Icons.TRENDING_UP_ROUNDED, "Investimentos", _ao_clicar_rota("/investimentos")),
            _item_menu("dividas", ft.Icons.RECEIPT_LONG_OUTLINED, "Plano de Dívidas", _ao_clicar_rota("/caixinhas")),
            _item_menu(
                "trabalho",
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
                    "recursos_home",
                    ft.Icons.TUNE_ROUNDED,
                    "Recursos do DemBase (Modo Essencial)",
                    _ao_clicar_gerenciar,
                    cor_icone=tk["PRIMARY"],
                    badge_texto="Ativo",
                    badge_destaque=True,
                    mostrar_seta=False,
                ),
                _item_menu("categorias", ft.Icons.SELL_OUTLINED, "Categorias & Regras", _ao_clicar_rota("/configuracoes?aba=categorias")),
                _item_menu("configuracoes", ft.Icons.SETTINGS_OUTLINED, "Configurações", _ao_clicar_rota("/configuracoes")),
            ],
        ),
    )

    # Rodapé: Sair da conta
    btn_sair = ft.Container(
        data="drawer_btn_logout",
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
    )
    btn_sair._dembase_bypass_guard = True
    itens_menu["logout"] = btn_sair

    rodape = ft.Container(
        padding=pad(top=GUTTER_MD),
        border=ft.Border(top=ft.BorderSide(1, tk["BORDER"])),
        content=btn_sair,
    )

    cor_scrim = (
        ft.Colors.with_opacity(0.70, "#0B0F17")
        if eh_dark
        else ft.Colors.with_opacity(0.45, "#0F172A")
    )

    backdrop = ft.Container(
        data="drawer_backdrop",
        left=0,
        top=0,
        right=0,
        bottom=0,
        bgcolor=cor_scrim,
        on_click=_fechar_drawer,
    )
    backdrop._dembase_bypass_guard = True

    painel = ft.Container(
        data="drawer_painel",
        left=0,
        top=0,
        bottom=0,
        width=_calcular_largura_painel(),
        bgcolor=tk["SURFACE"],
        border=ft.Border(right=ft.BorderSide(1, tk["BORDER"])),
        padding=pad(all_=GUTTER_LG),
        on_click=lambda _: None,  # Absorve toques no painel para não vazar hit-test ao backdrop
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
    painel._dembase_bypass_guard = True
    painel_ref[0] = painel

    drawer = ft.Stack(
        data="mobile_drawer_overlay",
        left=0,
        top=0,
        right=0,
        bottom=0,
        fit=ft.StackFit.EXPAND,
        expand=True,
        visible=False,
        controls=[backdrop, painel],
    )
    drawer._dembase_mobile_drawer = True
    drawer.aberto = False
    drawer.abrir = _abrir_drawer
    drawer.fechar = _fechar_drawer
    drawer.backdrop = backdrop
    drawer.painel = painel
    drawer.btn_tema = btn_tema
    drawer.btn_fechar = btn_fechar
    drawer.btn_logout = btn_sair
    drawer.itens_menu = itens_menu

    drawer_ref[0] = drawer
    return drawer
