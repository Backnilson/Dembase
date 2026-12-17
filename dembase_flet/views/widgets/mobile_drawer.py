"""
=============================================================================
DemBase v2.0 — views/widgets/mobile_drawer.py (Flet 1.0.1)
Menu Lateral (Drawer) Mobile espelhado na Sidebar Desktop (Dark & Light Mode),
renderizado via `page.overlay` + `ft.Stack` em altura total (100% viewport)
sobre a Bottom Nav e o FAB `+`.

Diretrizes aplicadas:
- Largura ~82% da tela (teto confortável 320px), cantos direitos 24px,
  backdrop translúcido que fecha ao tocar fora.
- Topo com logo oficial DemBase (`icons/icon-192.png`) + botões compactos
  34x34 de Toggle de Tema (Sol/Lua) e Fechar (X).
- Card compacto do usuário com avatar circular (40x40), nome completo sem
  truncar e pílula compacta de perfil ativo (`Casa (Todos) ⌄` / membro) sem
  esticar (`alignment=None`, `Row(tight=True)`), conectada à troca real.
- Seção `FINANÇAS` na ordem oficial do Desktop sem duplicar a Bottom Nav:
  1. DemBoxes (`/caixinhas`)
  2. Investimentos (`/investimentos`)
  3. Plano de Ondas (`/ondas`)
  4. Relatórios (`/relatorios`)
- Divisor sutil + Seção `SISTEMA`:
  - Configurações (`/configuracoes`) com subtítulo em 1 linha limpa
    (`6 Potes · Categorias · Aparência · Conta`).
- Rodapé fixo inferior com `Sair da conta` + `DemBase · v2.0`.
- Blindagem Anti-Gray-Box (Flet 1.0.1): miolo de navegação rolável com
  `scroll=ft.ScrollMode.HIDDEN` sem `expand=True` em filhos diretos.
=============================================================================
"""
from __future__ import annotations

from typing import Callable
import flet as ft

from core import theme as T
from core.membro_state import obter_visao_membro_atual
from core.theme import (
    pad,
    borda,
    RADIUS_FULL,
)

APP_VERSION_LABEL = "DemBase · v2.0"

DRAWER_FINANCAS_ITEMS: tuple[dict, ...] = (
    {
        "chave": "demboxes",
        "label": "DemBoxes",
        "rota": "/caixinhas",
        "icone": ft.Icons.INVENTORY_2_OUTLINED,
        "icone_ativo": ft.Icons.INVENTORY_2_ROUNDED,
    },
    {
        "chave": "investimentos",
        "label": "Investimentos",
        "rota": "/investimentos",
        "icone": ft.Icons.TRENDING_UP_ROUNDED,
        "icone_ativo": ft.Icons.TRENDING_UP_ROUNDED,
    },
    {
        "chave": "ondas",
        "label": "Plano de Ondas",
        "rota": "/ondas",
        "icone": ft.Icons.WAVES_ROUNDED,
        "icone_ativo": ft.Icons.WAVES_ROUNDED,
    },
    {
        "chave": "relatorios",
        "label": "Relatórios",
        "rota": "/relatorios",
        "icone": ft.Icons.BAR_CHART_ROUNDED,
        "icone_ativo": ft.Icons.BAR_CHART_ROUNDED,
    },
)

CONFIG_SUBTITULO = "6 Potes · Categorias · Aparência · Conta"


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


def _normalizar_rota(rota: str | None) -> str:
    bruta = str(rota or "/dashboard").strip()
    limpa = bruta.split("?", 1)[0].rstrip("/")
    return limpa or "/dashboard"


def _item_drawer_esta_ativo(chave: str, rota_atual: str | None) -> bool:
    rota_limpa = _normalizar_rota(rota_atual)
    if chave == "demboxes":
        return rota_limpa == "/caixinhas" or rota_limpa.startswith("/caixinhas/")
    if chave == "investimentos":
        return (
            rota_limpa in ("/investimentos", "/cofre")
            or rota_limpa.startswith("/investimentos/")
        )
    if chave == "ondas":
        return rota_limpa == "/ondas" or rota_limpa.startswith("/ondas/")
    if chave == "relatorios":
        return rota_limpa == "/relatorios" or rota_limpa.startswith("/relatorios/")
    if chave == "configuracoes":
        return rota_limpa == "/configuracoes" or rota_limpa.startswith("/configuracoes/")
    return False


def _extrair_rotulo_perfil(
    visao: dict | None,
    perfil_ativo_nome: str | None = None,
    subtitulo_perfil: str | None = None,
) -> tuple[str, object]:
    """Resolve o rótulo limpo do perfil ativo (ex: 'Casa (Todos)') e seu ícone."""
    if isinstance(visao, dict) and visao.get("nome"):
        nome_p = str(visao["nome"]).strip() or "Casa (Todos)"
        if visao.get("eh_trabalho"):
            return nome_p, ft.Icons.WORK_OUTLINE_ROUNDED
        if visao.get("eh_casa"):
            return nome_p, ft.Icons.HOME_OUTLINED
        return nome_p, ft.Icons.PERSON_OUTLINE_ROUNDED

    if perfil_ativo_nome and str(perfil_ativo_nome).strip():
        nome_p = str(perfil_ativo_nome).strip()
        ic = ft.Icons.HOME_OUTLINED if nome_p.lower().startswith("casa") else ft.Icons.PERSON_OUTLINE_ROUNDED
        return nome_p, ic

    if subtitulo_perfil and str(subtitulo_perfil).strip():
        bruto = str(subtitulo_perfil).strip()
        if bruto.lower().startswith("perfil:"):
            bruto = bruto.split(":", 1)[1].strip()
        nome_p = bruto or "Casa (Todos)"
        ic = ft.Icons.HOME_OUTLINED if nome_p.lower().startswith("casa") else ft.Icons.PERSON_OUTLINE_ROUNDED
        return nome_p, ic

    return "Casa (Todos)", ft.Icons.HOME_OUTLINED


def _obter_paleta_drawer(eh_dark: bool) -> dict[str, str]:
    """Paleta oficial do Drawer Mobile (Stitch Dark + espelho Light da Sidebar Desktop)."""
    if eh_dark:
        return {
            "painel_bg": "#0F151F",
            "borda": "#222D3D",
            "card_bg": "#141B26",
            "btn_bg": "#141B26",
            "pill_bg": "#0B0F17",
            "avatar_bg": "#0E2923",
            "avatar_border": ft.Colors.with_opacity(0.30, "#10B981"),
            "avatar_fg": "#10B981",
            "texto": "#F3F4F6",
            "texto_secundario": "#9CA3AF",
            "icone_inativo": "#9CA3AF",
            "icone_fechar": "#9CA3AF",
            "icone_tema": "#F59E0B",
            "ativo_bg": ft.Colors.with_opacity(0.14, "#10B981"),
            "ativo_fg": "#10B981",
            "ativo_sub": "#34D399",
            "perfil_icone": "#10B981",
            "erro": "#EF4444",
            "versao": ft.Colors.with_opacity(0.75, "#9CA3AF"),
            "scrim": ft.Colors.with_opacity(0.72, "#05080F"),
            "sombra": ft.Colors.with_opacity(0.55, "#000000"),
        }
    return {
        "painel_bg": "#FFFFFF",
        "borda": "#E5E7EB",
        "card_bg": "#F8FAFC",
        "btn_bg": "#F8FAFC",
        "pill_bg": "#FFFFFF",
        "avatar_bg": "#ECFDF5",
        "avatar_border": "#A7F3D0",
        "avatar_fg": "#047857",
        "texto": "#0F172A",
        "texto_item": "#1E293B",
        "texto_secundario": "#64748B",
        "icone_inativo": "#64748B",
        "icone_fechar": "#475569",
        "icone_tema": "#475569",
        "ativo_bg": "#ECFDF5",
        "ativo_fg": "#047857",
        "ativo_sub": "#047857",
        "perfil_icone": "#047857",
        "erro": "#DC2626",
        "versao": "#64748B",
        "scrim": ft.Colors.with_opacity(0.45, "#0F172A"),
        "sombra": ft.Colors.with_opacity(0.14, "#0F172A"),
    }


def criar_drawer_mobile_stitch(
    page: ft.Page,
    nome_usuario: str,
    subtitulo_perfil: str | None = None,
    on_toggle_tema: Callable | None = None,
    on_navegar_rota: Callable[[str], None] | None = None,
    on_abrir_gerenciar_home: Callable | None = None,
    on_logout: Callable | None = None,
    tokens: dict | None = None,
    obter_subtitulo_perfil: Callable[[], str] | None = None,
    *,
    rota_ativa: str | None = None,
    perfil_ativo_nome: str | None = None,
    obter_perfil_ativo: Callable[[], dict] | None = None,
    on_trocar_perfil: Callable | None = None,
    versao_app: str = APP_VERSION_LABEL,
) -> ft.Stack:
    """
    Constrói o Menu Lateral (Drawer) Mobile full-height via `page.overlay` / `ft.Stack`,
    espelhado na Sidebar Desktop em Dark & Light Mode.
    """
    tk = tokens or T.obter_tokens_tema(page)
    eh_dark = bool(tk.get("IS_DARK", True))
    pal = _obter_paleta_drawer(eh_dark)
    cor_texto_item = pal["texto"] if eh_dark else pal["texto_item"]

    nome_exibicao = str(nome_usuario or "Usuário").strip() or "Usuário"
    inicial = (nome_exibicao[:1] or "U").upper()

    def _resolver_visao_sessao() -> dict | None:
        if callable(obter_perfil_ativo):
            try:
                vis = obter_perfil_ativo()
                if isinstance(vis, dict):
                    return vis
            except Exception:
                pass
        try:
            if page is not None:
                return obter_visao_membro_atual(page)
        except Exception:
            pass
        return None

    vis_inicial = _resolver_visao_sessao()
    # Se o chamador passou `perfil_ativo_nome` ou `subtitulo_perfil` explicitamente
    # e a sessão não definiu um membro específico diferente, respeitamos a sessão real
    # (exceto quando explicitamente fornecido para sobrescrita/testes).
    if perfil_ativo_nome:
        rotulo_perfil_init, icone_perfil_init = _extrair_rotulo_perfil(
            None, perfil_ativo_nome=perfil_ativo_nome
        )
    elif vis_inicial is not None and (
        not subtitulo_perfil or not vis_inicial.get("eh_casa", True)
    ):
        rotulo_perfil_init, icone_perfil_init = _extrair_rotulo_perfil(vis_inicial)
    else:
        rotulo_perfil_init, icone_perfil_init = _extrair_rotulo_perfil(
            vis_inicial, subtitulo_perfil=subtitulo_perfil
        )

    rota_inicial = rota_ativa or getattr(page, "route", None) or "/dashboard"

    drawer_ref: list[ft.Stack | None] = [None]
    painel_ref: list[ft.Container | None] = [None]

    def _calcular_largura_painel() -> int:
        try:
            largura_pg = float(getattr(page, "width", None) or 390)
        except (TypeError, ValueError):
            largura_pg = 390.0
        if largura_pg <= 0:
            largura_pg = 390.0
        return int(min(320, max(260, round(largura_pg * 0.82))))

    icone_perfil_ctrl = ft.Icon(
        icone_perfil_init,
        size=13,
        color=pal["perfil_icone"],
    )
    txt_perfil_ctrl = ft.Text(
        rotulo_perfil_init,
        data="drawer_profile_label",
        size=12,
        weight=ft.FontWeight.W_500,
        color=pal["texto"],
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )

    # Registros dos itens para sincronização reativa do estado ativo
    itens_menu: dict[str, ft.Container] = {}
    itens_meta: dict[str, dict] = {}

    def _aplicar_estilo_ativo(rota_ref: str | None) -> None:
        for chave, meta in itens_meta.items():
            ativo = _item_drawer_esta_ativo(chave, rota_ref)
            ctrl: ft.Container = meta["container"]
            icon_ctrl: ft.Icon = meta["icon"]
            title_ctrl: ft.Text = meta["title"]
            chevron_ctrl: ft.Icon = meta["chevron"]
            subtitle_ctrl: ft.Text | None = meta.get("subtitle")

            ctrl.bgcolor = pal["ativo_bg"] if ativo else ft.Colors.TRANSPARENT
            icon_ctrl.icon = meta["icone_ativo"] if ativo else meta["icone"]
            icon_ctrl.color = pal["ativo_fg"] if ativo else pal["icone_inativo"]
            title_ctrl.color = pal["ativo_fg"] if ativo else cor_texto_item
            title_ctrl.weight = ft.FontWeight.W_600 if ativo else ft.FontWeight.W_400
            chevron_ctrl.color = pal["ativo_fg"] if ativo else pal["icone_inativo"]
            if subtitle_ctrl is not None:
                subtitle_ctrl.color = pal["ativo_sub"] if ativo else pal["texto_secundario"]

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

        # Sincroniza perfil ativo diretamente da sessão real
        vis_atual = _resolver_visao_sessao()
        if vis_atual is not None:
            novo_rot, novo_ic = _extrair_rotulo_perfil(vis_atual)
            txt_perfil_ctrl.value = novo_rot
            icone_perfil_ctrl.icon = novo_ic
        elif callable(obter_subtitulo_perfil):
            try:
                novo_sub = obter_subtitulo_perfil()
                if novo_sub:
                    novo_rot, novo_ic = _extrair_rotulo_perfil(None, subtitulo_perfil=novo_sub)
                    txt_perfil_ctrl.value = novo_rot
                    icone_perfil_ctrl.icon = novo_ic
            except Exception:
                pass

        # Sincroniza destaque ativo com a rota atual (prioriza page.route se válida)
        rota_sessao = getattr(page, "route", None) or rota_inicial
        _aplicar_estilo_ativo(rota_ativa or rota_sessao)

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
        if callable(on_toggle_tema):
            res = on_toggle_tema()
            if hasattr(res, "__await__"):
                await res

    def _ao_clicar_rota(rota: str):
        def _handler(_=None):
            _fechar_drawer()
            if callable(on_navegar_rota):
                on_navegar_rota(rota)
        return _handler

    def _ao_clicar_perfil(_=None):
        _fechar_drawer()
        if callable(on_trocar_perfil):
            on_trocar_perfil()

    async def _ao_clicar_logout(_=None):
        _fechar_drawer()
        if callable(on_logout):
            res = on_logout()
            if hasattr(res, "__await__"):
                await res

    # =========================================================================
    # 1. TOPO DO DRAWER — MARCA OFICIAL DEMBASE + AÇÕES RÁPIDAS (34x34)
    # =========================================================================
    logo_oficial = ft.Container(
        data="drawer_brand_logo",
        width=36,
        height=36,
        border_radius=10,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        alignment=ft.Alignment(0, 0),
        content=ft.Image(
            src="icons/icon-192.png",
            width=36,
            height=36,
            fit=ft.BoxFit.CONTAIN,
            border_radius=10,
        ),
    )

    btn_tema = ft.Container(
        data="drawer_btn_tema",
        width=34,
        height=34,
        border_radius=12,
        bgcolor=pal["btn_bg"],
        border=borda(1, pal["borda"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Alternar para modo claro" if eh_dark else "Alternar para modo escuro",
        on_click=_ao_alternar_tema,
        content=ft.Icon(
            ft.Icons.LIGHT_MODE_ROUNDED if eh_dark else ft.Icons.DARK_MODE_OUTLINED,
            size=17,
            color=pal["icone_tema"],
        ),
    )
    btn_tema._dembase_bypass_guard = True

    btn_fechar = ft.Container(
        data="drawer_btn_fechar",
        width=34,
        height=34,
        border_radius=12,
        bgcolor=pal["btn_bg"],
        border=borda(1, pal["borda"]),
        alignment=ft.Alignment(0, 0),
        ink=True,
        tooltip="Fechar menu lateral",
        on_click=_fechar_drawer,
        content=ft.Icon(
            ft.Icons.CLOSE_ROUNDED,
            size=17,
            color=pal["icone_fechar"],
        ),
    )
    btn_fechar._dembase_bypass_guard = True

    topo_marca = ft.Row(
        data="drawer_header_brand",
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
        controls=[
            ft.Row(
                spacing=10,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    logo_oficial,
                    ft.Text(
                        "DemBase",
                        data="drawer_brand_title",
                        size=20,
                        weight=ft.FontWeight.W_700,
                        color=pal["texto"],
                        max_lines=1,
                    ),
                ],
            ),
            ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[btn_tema, btn_fechar],
            ),
        ],
    )

    # =========================================================================
    # 2. CARD COMPACTO DO USUÁRIO E SELETOR DE PERFIL (SEM TRUNCAR O NOME)
    # =========================================================================
    # ATENÇÃO Anti-Esticamento: NÃO usar `alignment=...` no Container da pílula
    # sem width explícito, para preservar o encolhimento justo ao texto.
    pilula_perfil = ft.Container(
        data="drawer_profile_pill",
        bgcolor=pal["pill_bg"],
        border=borda(1, pal["borda"]),
        border_radius=RADIUS_FULL,
        padding=pad(h=10, v=4),
        ink=True,
        tooltip="Trocar perfil ativo",
        on_click=_ao_clicar_perfil,
        content=ft.Row(
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                icone_perfil_ctrl,
                txt_perfil_ctrl,
                ft.Icon(
                    ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED,
                    size=14,
                    color=pal["texto_secundario"],
                ),
            ],
        ),
    )
    pilula_perfil._dembase_bypass_guard = True

    card_usuario = ft.Container(
        data="drawer_user_card",
        bgcolor=pal["card_bg"],
        border=borda(1, pal["borda"]),
        border_radius=16,
        padding=pad(all_=12),
        content=ft.Row(
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    data="drawer_user_avatar",
                    width=40,
                    height=40,
                    border_radius=RADIUS_FULL,
                    bgcolor=pal["avatar_bg"],
                    border=borda(1, pal["avatar_border"]),
                    alignment=ft.Alignment(0, 0),
                    content=ft.Text(
                        inicial,
                        size=16,
                        weight=ft.FontWeight.W_700,
                        color=pal["avatar_fg"],
                    ),
                ),
                ft.Column(
                    expand=1,
                    spacing=5,
                    tight=True,
                    horizontal_alignment=ft.CrossAxisAlignment.START,
                    controls=[
                        ft.Text(
                            nome_exibicao,
                            data="drawer_user_name",
                            size=15,
                            weight=ft.FontWeight.W_600,
                            color=pal["texto"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                        pilula_perfil,
                    ],
                ),
            ],
        ),
    )

    # =========================================================================
    # 3. HELPER DE ITEM DE NAVEGAÇÃO (FINANÇAS & SISTEMA)
    # =========================================================================
    def _criar_item_nav(
        chave: str,
        label: str,
        rota: str,
        icone,
        icone_ativo=None,
        subtitulo: str | None = None,
    ) -> ft.Container:
        ativo = _item_drawer_esta_ativo(chave, rota_inicial)
        ic_ativo_eff = icone_ativo or icone

        icon_ctrl = ft.Icon(
            ic_ativo_eff if ativo else icone,
            size=20,
            color=pal["ativo_fg"] if ativo else pal["icone_inativo"],
        )
        title_ctrl = ft.Text(
            label,
            size=14,
            weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_400,
            color=pal["ativo_fg"] if ativo else cor_texto_item,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
        chevron_ctrl = ft.Icon(
            ft.Icons.CHEVRON_RIGHT_ROUNDED,
            size=18,
            color=pal["ativo_fg"] if ativo else pal["icone_inativo"],
        )

        subtitle_ctrl: ft.Text | None = None
        if subtitulo:
            subtitle_ctrl = ft.Text(
                subtitulo,
                data=f"drawer_item_{chave}_subtitle",
                size=10.5,
                weight=ft.FontWeight.W_400,
                color=pal["ativo_sub"] if ativo else pal["texto_secundario"],
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
            )
            bloco_texto: ft.Control = ft.Column(
                expand=True,
                spacing=2,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.START,
                controls=[title_ctrl, subtitle_ctrl],
            )
            altura_item = None
            padding_item = pad(h=12, v=10)
        else:
            title_ctrl.expand = True
            bloco_texto = title_ctrl
            altura_item = 46
            padding_item = pad(h=12, v=0)

        ctrl = ft.Container(
            data=f"drawer_item_{chave}",
            height=altura_item,
            bgcolor=pal["ativo_bg"] if ativo else ft.Colors.TRANSPARENT,
            border_radius=14,
            padding=padding_item,
            ink=True,
            on_click=_ao_clicar_rota(rota),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Row(
                        expand=True,
                        spacing=12,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[icon_ctrl, bloco_texto],
                    ),
                    chevron_ctrl,
                ],
            ),
        )
        ctrl._dembase_bypass_guard = True
        itens_menu[chave] = ctrl
        itens_meta[chave] = {
            "container": ctrl,
            "icon": icon_ctrl,
            "title": title_ctrl,
            "chevron": chevron_ctrl,
            "subtitle": subtitle_ctrl,
            "icone": icone,
            "icone_ativo": ic_ativo_eff,
        }
        return ctrl

    def _rotulo_secao(texto: str, data_id: str) -> ft.Container:
        return ft.Container(
            data=data_id,
            padding=pad(left=8, bottom=4),
            content=ft.Text(
                texto,
                size=11,
                weight=ft.FontWeight.W_600,
                color=pal["texto_secundario"],
                style=ft.TextStyle(letter_spacing=0.8),
                max_lines=1,
            ),
        )

    # =========================================================================
    # 4. SEÇÃO PRINCIPAL — FINANÇAS (4 ITENS NA ORDEM DO DESKTOP)
    # =========================================================================
    secao_financas = ft.Column(
        data="drawer_section_financas",
        spacing=4,
        controls=[
            _rotulo_secao("FINANÇAS", "drawer_label_financas"),
            *[
                _criar_item_nav(
                    chave=item["chave"],
                    label=item["label"],
                    rota=item["rota"],
                    icone=item["icone"],
                    icone_ativo=item["icone_ativo"],
                )
                for item in DRAWER_FINANCAS_ITEMS
            ],
        ],
    )

    # =========================================================================
    # 5. DIVISOR SUTIL + SEÇÃO SISTEMA
    # =========================================================================
    secao_sistema = ft.Container(
        data="drawer_section_sistema",
        padding=pad(top=12),
        border=ft.Border(top=ft.BorderSide(1, pal["borda"])),
        content=ft.Column(
            spacing=4,
            controls=[
                _rotulo_secao("SISTEMA", "drawer_label_sistema"),
                _criar_item_nav(
                    chave="configuracoes",
                    label="Configurações",
                    rota="/configuracoes",
                    icone=ft.Icons.SETTINGS_OUTLINED,
                    icone_ativo=ft.Icons.SETTINGS_ROUNDED,
                    subtitulo=CONFIG_SUBTITULO,
                ),
            ],
        ),
    )

    # =========================================================================
    # 6. RODAPÉ FIXO INFERIOR (SAIR DA CONTA + VERSÃO)
    # =========================================================================
    btn_sair = ft.Container(
        data="drawer_btn_logout",
        border_radius=14,
        padding=pad(h=12, v=10),
        ink=True,
        on_click=_ao_clicar_logout,
        content=ft.Row(
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.LOGOUT_ROUNDED, size=20, color=pal["erro"]),
                ft.Text(
                    "Sair da conta",
                    size=14,
                    weight=ft.FontWeight.W_600,
                    color=pal["erro"],
                    max_lines=1,
                ),
            ],
        ),
    )
    btn_sair._dembase_bypass_guard = True
    itens_menu["logout"] = btn_sair

    txt_versao = ft.Container(
        padding=pad(left=12, top=2),
        content=ft.Text(
            versao_app,
            data="drawer_version_label",
            size=11,
            weight=ft.FontWeight.W_500,
            color=pal["versao"],
            max_lines=1,
        ),
    )

    rodape = ft.Container(
        data="drawer_footer",
        padding=pad(top=12),
        border=ft.Border(top=ft.BorderSide(1, pal["borda"])),
        content=ft.Column(
            spacing=4,
            tight=True,
            controls=[btn_sair, txt_versao],
        ),
    )

    # =========================================================================
    # 7. BACKDROP + PAINEL FULL-HEIGHT SOBREPOSTO (ANTI-GRAY-BOX)
    # =========================================================================
    backdrop = ft.Container(
        data="drawer_backdrop",
        left=0,
        top=0,
        right=0,
        bottom=0,
        bgcolor=pal["scrim"],
        on_click=_fechar_drawer,
    )
    backdrop._dembase_bypass_guard = True

    miolo_navegacao = ft.Column(
        data="drawer_nav_scroll",
        expand=True,
        scroll=ft.ScrollMode.HIDDEN,
        spacing=14,
        controls=[secao_financas, secao_sistema],
    )

    painel = ft.Container(
        data="drawer_painel",
        left=0,
        top=0,
        bottom=0,
        width=_calcular_largura_painel(),
        bgcolor=pal["painel_bg"],
        border=ft.Border(right=ft.BorderSide(1, pal["borda"])),
        border_radius=ft.BorderRadius.only(top_right=24, bottom_right=24),
        shadow=[
            ft.BoxShadow(
                spread_radius=0,
                blur_radius=40,
                color=pal["sombra"],
                offset=ft.Offset(16, 0),
            )
        ],
        padding=pad(left=16, right=16, top=24, bottom=24),
        on_click=lambda _: None,  # Absorve toques no painel para não fechar pelo backdrop
        content=ft.Column(
            expand=True,
            spacing=14,
            controls=[
                topo_marca,
                card_usuario,
                miolo_navegacao,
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
    drawer.atualizar_rota_ativa = _aplicar_estilo_ativo
    drawer.backdrop = backdrop
    drawer.painel = painel
    drawer.btn_tema = btn_tema
    drawer.btn_fechar = btn_fechar
    drawer.btn_logout = btn_sair
    drawer.pilula_perfil = pilula_perfil
    drawer.itens_menu = itens_menu

    drawer_ref[0] = drawer
    return drawer
