"""
=============================================================================
Suíte de Testes — Novo Menu Lateral (Drawer) Mobile Espelhado no Desktop
(Dark & Light Mode · Flet 1.0.1 · Blindagem Anti-Gray-Box)
=============================================================================
Valida:
1. Presença e ordem exata dos 4 itens em `FINANÇAS`
   (["DemBoxes", "Investimentos", "Plano de Ondas", "Relatórios"]),
   `Configurações` em `SISTEMA` e `Sair da conta` + `DemBase · v2.0` no rodapé.
2. Remoção dos itens redundantes antigos do Drawer
   (`Minhas Contas`, `Seus 6 Potes`, `Plano de Dívidas`, `Categorias & Regras`,
   `Perfil Trabalho / Entregas`, `Modo Essencial`), mantendo rotas/views em
   `Configurações` e no `router` 100% íntegras.
3. Geometria full-height sobreposta (`page.overlay` + `ft.Stack` 100% viewport),
   largura ~82% com teto 320px, cantos direitos 24px, paleta Dark (`#0F151F`)
   e Light (`#FFFFFF`), logo oficial `icons/icon-192.png`, botões 34x34.
4. Destaque ativo verde esmeralda idêntico à Sidebar Desktop em Dark e Light
   Mode para `DemBoxes`, `Investimentos` (e `/cofre`), `Plano de Ondas`,
   `Relatórios` (e sub-rotas) e `Configurações` (e `?aba=potes`).
5. Subtítulo de `Configurações` em 1 única linha (`max_lines=1`, `ELLIPSIS`)
   e pílula de perfil (`Casa (Todos) ⌄` / membro) sem esticar e conectada ao
   fluxo real de troca de perfil na sessão (`page.session`).
6. Preservação intacta da Bottom Nav Mobile (`["Início", "Cartões", "+",
   "Análises", "Mais"]` / `"Relatórios"` na Home) e da Sidebar Desktop
   (7 itens principais + 3 itens de rodapé).
7. Auditoria recursiva Anti-Gray-Box em Dark e Light Mode (844px e 640px).
=============================================================================
"""
from __future__ import annotations

import asyncio
import inspect
import math

import flet as ft
import pytest

from core import configuracoes_engine as cfg_eng
from core import router
from core import storage
from core import theme as T
from core.constants import session_set
from views import shell_view
from views.widgets.mobile_drawer import (
    APP_VERSION_LABEL,
    CONFIG_SUBTITULO,
    DRAWER_FINANCAS_ITEMS,
    criar_drawer_mobile_stitch,
    limpar_drawers_mobile_overlay,
)


# =============================================================================
# INFRAESTRUTURA DE TESTE & AUDITOR ANTI-GRAY-BOX
# =============================================================================

class _DummySession:
    def __init__(self) -> None:
        self._store: dict = {}

    @property
    def store(self):
        return self

    def get(self, key: str, default=None):
        return self._store.get(key, default)

    def set(self, key: str, value) -> None:
        self._store[key] = value

    def remove(self, key: str) -> None:
        self._store.pop(key, None)

    def contains_key(self, key: str) -> bool:
        return key in self._store

    def clear(self) -> None:
        self._store.clear()


class _DummyPage:
    def __init__(
        self,
        *,
        width: float = 390.0,
        height: float = 844.0,
        is_dark: bool = True,
        route: str = "/dashboard",
    ) -> None:
        self.width = width
        self.height = height
        self.route = route
        self.web = True
        self.platform = ft.PagePlatform.ANDROID if width < 768 else ft.PagePlatform.WINDOWS
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.session = _DummySession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.overlay: list = []
        self.views: list = []
        self.loop = None
        self.on_resize = None
        self.update_calls = 0

    def update(self) -> None:
        self.update_calls += 1

    def show_dialog(self, dlg) -> None:
        self.overlay.append(dlg)

    def pop_dialog(self) -> None:
        if self.overlay:
            self.overlay.pop()


def _percorrer(ctrl):
    if ctrl is None:
        return
    yield ctrl
    for attr in ("content", "title", "subtitle", "leading", "trailing", "bottom_appbar", "floating_action_button"):
        filho = getattr(ctrl, attr, None)
        if isinstance(filho, ft.Control):
            yield from _percorrer(filho)
    for attr_list in ("controls", "actions"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    yield from _percorrer(c)


def _encontrar_por_data(raiz, data_id: str):
    for c in _percorrer(raiz):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _extrair_textos(raiz) -> list[str]:
    return [str(c.value) for c in _percorrer(raiz) if isinstance(c, ft.Text) and c.value is not None]


def _disparar_click(ctrl) -> None:
    assert ctrl is not None, "Controle alvo de clique é None"
    fn = getattr(ctrl, "on_click", None)
    assert callable(fn), f"Controle {type(ctrl).__name__}(data={getattr(ctrl, 'data', None)}) sem on_click"
    res = fn(None)
    if inspect.isawaitable(res):
        asyncio.run(res)


def _auditar_anti_gray_box(root: ft.Control, caminho: str = "root") -> None:
    if root is None:
        raise AssertionError(f"Controle None em {caminho}")

    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"

    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        if isinstance(exp, float):
            raise AssertionError(f"expand float proibido ({exp!r}) em {caminho_atual}")
        if isinstance(exp, int) and exp <= 0:
            raise AssertionError(f"expand numérico <= 0 proibido ({exp!r}) em {caminho_atual}")

    for attr_dim in ("width", "height", "spacing", "run_spacing"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)) and not isinstance(val_dim, bool):
            if not math.isfinite(val_dim) or val_dim < 0:
                raise AssertionError(f"{attr_dim} inválido ({val_dim!r}) em {caminho_atual}")

    if isinstance(root, ft.ProgressBar):
        val_pb = getattr(root, "value", None)
        if val_pb is not None:
            if not isinstance(val_pb, (int, float)) or isinstance(val_pb, bool):
                raise AssertionError(f"ProgressBar.value não-numérico ({val_pb!r}) em {caminho_atual}")
            if not math.isfinite(val_pb) or not (0.0 <= float(val_pb) <= 1.0):
                raise AssertionError(f"ProgressBar.value fora de [0.0, 1.0] ({val_pb!r}) em {caminho_atual}")

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
        scroll_mode = getattr(root, "scroll", None)
        tem_scroll = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in (
            ft.ScrollMode.AUTO,
            ft.ScrollMode.ADAPTIVE,
            ft.ScrollMode.ALWAYS,
            ft.ScrollMode.HIDDEN,
            "auto",
            "adaptive",
            "always",
            "hidden",
        )
        for idx, filho in enumerate(filhos):
            if filho is None:
                raise AssertionError(f"None encontrado em .controls[{idx}] de {caminho_atual}")
            exp_filho = getattr(filho, "expand", None)
            exp_ativo = (isinstance(exp_filho, bool) and exp_filho) or (
                isinstance(exp_filho, (int, float)) and not isinstance(exp_filho, bool)
            )
            if eh_wrap and exp_ativo:
                raise AssertionError(
                    f"ParentDataWidget inválido: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(wrap=True) em {caminho_atual}[{idx}]"
                )
            if tem_scroll and exp_ativo:
                raise AssertionError(
                    f"Unbounded BoxConstraints: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(scroll={scroll_mode!r}) em {caminho_atual}[{idx}]"
                )
            if isinstance(filho, ft.Control):
                _auditar_anti_gray_box(filho, f"{caminho_atual}[{idx}]")

    for attr_single in ("content", "title", "subtitle", "leading", "trailing", "bottom_appbar", "floating_action_button"):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_anti_gray_box(sub, f"{caminho_atual}.{attr_single}")


def _extrair_slots_bottom_nav(view: ft.View) -> list[str]:
    assert view.bottom_appbar is not None
    row = view.bottom_appbar.content
    assert isinstance(row, ft.Row)
    slots: list[str] = []
    for ctrl in row.controls:
        data = getattr(ctrl, "data", None)
        if data is None and isinstance(ctrl, ft.Container) and getattr(ctrl, "width", None) == 56:
            slots.append("+")
        else:
            txts = [c.value for c in _percorrer(ctrl) if isinstance(c, ft.Text) and c.value]
            slots.append(str(txts[0]) if txts else str(data))
    return slots


@pytest.fixture
def _mock_shell_deps(monkeypatch):
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson Alves"})
    monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *_a, **_kw: 0)
    if hasattr(db, "contar_inbox_pendentes"):
        monkeypatch.setattr(db, "contar_inbox_pendentes", lambda *_a, **_kw: 0)
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)


# =============================================================================
# 1. ESTRUTURA, ORDEM EXATA, REMOÇÃO DE LEGADOS E LOGO OFICIAL
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_estrutura_ordem_exata_remocao_redundantes_e_logo_oficial(is_dark: bool):
    page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route="/caixinhas")
    drawer = criar_drawer_mobile_stitch(
        page=page,
        nome_usuario="Denilson Alves",
        on_toggle_tema=lambda: None,
        on_navegar_rota=lambda _r: None,
        on_logout=lambda: None,
        rota_ativa="/caixinhas",
    )

    # Ordem exata na constante e na árvore renderizada da seção FINANÇAS
    assert [i["label"] for i in DRAWER_FINANCAS_ITEMS] == [
        "DemBoxes",
        "Investimentos",
        "Plano de Ondas",
        "Relatórios",
    ]
    sec_fin = _encontrar_por_data(drawer, "drawer_section_financas")
    assert isinstance(sec_fin, ft.Column)
    labels_financas = [_extrair_textos(c)[0] for c in sec_fin.controls[1:]]
    assert labels_financas == ["DemBoxes", "Investimentos", "Plano de Ondas", "Relatórios"]

    # Seção SISTEMA com Configurações + subtítulo + Rodapé Sair da conta + versão
    sec_sis = _encontrar_por_data(drawer, "drawer_section_sistema")
    assert sec_sis is not None
    textos_sis = _extrair_textos(sec_sis)
    assert "SISTEMA" in textos_sis
    assert "Configurações" in textos_sis
    assert CONFIG_SUBTITULO in textos_sis

    rodape = _encontrar_por_data(drawer, "drawer_footer")
    assert rodape is not None
    textos_rodape = _extrair_textos(rodape)
    assert textos_rodape == ["Sair da conta", APP_VERSION_LABEL]

    # Confirmação de remoção dos itens redundantes antigos do Drawer
    todos_textos = " | ".join(_extrair_textos(drawer))
    for legado_proibido in (
        "Minhas Contas",
        "Seus 6 Potes",
        "Plano de Dívidas",
        "Categorias & Regras",
        "Perfil Trabalho / Entregas",
        "Modo Essencial",
        "Recursos do DemBase",
        "Organização",
    ):
        assert legado_proibido not in todos_textos, f"Item legado não deveria estar no Drawer: {legado_proibido}"

    # Logo oficial do DemBase (ft.Image com icons/icon-192.png) + texto DemBase
    logo_box = _encontrar_por_data(drawer, "drawer_brand_logo")
    assert logo_box is not None
    imgs = [c for c in _percorrer(logo_box) if isinstance(c, ft.Image)]
    assert len(imgs) == 1
    assert imgs[0].src == "icons/icon-192.png"
    assert _encontrar_por_data(drawer, "drawer_brand_title").value == "DemBase"

    # Botões do topo 34x34 com border_radius=12
    assert (drawer.btn_tema.width, drawer.btn_tema.height, drawer.btn_tema.border_radius) == (34, 34, 12)
    assert (drawer.btn_fechar.width, drawer.btn_fechar.height, drawer.btn_fechar.border_radius) == (34, 34, 12)


# =============================================================================
# 2. GEOMETRIA FULL-HEIGHT SOBREPOSTA, PALETA DARK/LIGHT E OVERLAY
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_full_height_overlay_largura_82pct_cantos_e_paleta(is_dark: bool):
    page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route="/dashboard")
    drawer = criar_drawer_mobile_stitch(
        page=page,
        nome_usuario="Denilson Alves",
        on_toggle_tema=lambda: None,
        on_navegar_rota=lambda _r: None,
        on_logout=lambda: None,
    )

    # Full-height sobreposto cobrindo 100% da viewport (acima da Bottom Nav e FAB)
    assert isinstance(drawer, ft.Stack)
    assert (drawer.left, drawer.top, drawer.right, drawer.bottom) == (0, 0, 0, 0)
    assert drawer.fit == ft.StackFit.EXPAND
    assert (drawer.painel.left, drawer.painel.top, drawer.painel.bottom) == (0, 0, 0)

    # Largura ~82% (390 * 0.82 = 320, respeitando teto 320px)
    assert drawer.painel.width == 320
    # Tela maior (ex: tablet 760px) continua respeitando teto 320px
    page.width = 760.0
    drawer.abrir()
    assert drawer.painel.width == 320
    # Tela menor (360px -> 360 * 0.82 = 295px)
    page.width = 360.0
    drawer.abrir()
    assert drawer.painel.width == round(360 * 0.82)

    # Cantos direitos arredondados (24px)
    br = drawer.painel.border_radius
    assert isinstance(br, ft.BorderRadius)
    assert (br.top_right, br.bottom_right) == (24, 24)

    # Cores oficiais do painel, card usuário e botão sair
    card_user = _encontrar_por_data(drawer, "drawer_user_card")
    assert card_user is not None
    txt_sair = [c for c in _percorrer(drawer.btn_logout) if isinstance(c, ft.Text)][0]
    if is_dark:
        assert drawer.painel.bgcolor == "#0F151F"
        assert card_user.bgcolor == "#141B26"
        assert txt_sair.color == "#EF4444"
    else:
        assert drawer.painel.bgcolor == "#FFFFFF"
        assert card_user.bgcolor == "#F8FAFC"
        assert txt_sair.color == "#DC2626"

    # Fechar ao tocar no backdrop
    assert drawer.aberto is True
    _disparar_click(drawer.backdrop)
    assert drawer.aberto is False
    assert limpar_drawers_mobile_overlay(page) == 0


# =============================================================================
# 3. DESTAQUE ATIVO EM TODAS AS 5 ROTAS DO DRAWER (DARK & LIGHT)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
@pytest.mark.parametrize(
    "rota,chave_esperada",
    [
        ("/caixinhas", "demboxes"),
        ("/investimentos", "investimentos"),
        ("/cofre", "investimentos"),
        ("/ondas", "ondas"),
        ("/relatorios", "relatorios"),
        ("/relatorios/lancamentos", "relatorios"),
        ("/configuracoes", "configuracoes"),
        ("/configuracoes?aba=potes", "configuracoes"),
    ],
)
def test_destaque_item_ativo_dark_e_light(is_dark: bool, rota: str, chave_esperada: str):
    page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route=rota)
    drawer = criar_drawer_mobile_stitch(
        page=page,
        nome_usuario="Denilson Alves",
        on_toggle_tema=lambda: None,
        on_navegar_rota=lambda _r: None,
        on_logout=lambda: None,
        rota_ativa=rota,
    )
    drawer.abrir()

    fg_ativo = "#10B981" if is_dark else "#047857"
    bg_ativo = ft.Colors.with_opacity(0.14, "#10B981") if is_dark else "#ECFDF5"

    for chave in ("demboxes", "investimentos", "ondas", "relatorios", "configuracoes"):
        ctrl = drawer.itens_menu[chave]
        icones = [c for c in _percorrer(ctrl) if isinstance(c, ft.Icon)]
        textos = [c for c in _percorrer(ctrl) if isinstance(c, ft.Text)]
        assert len(icones) == 2  # ícone principal + chevron
        assert len(textos) >= 1

        if chave == chave_esperada:
            assert ctrl.bgcolor == bg_ativo, f"Item ativo '{chave}' com bg incorreto em {rota}"
            assert icones[0].color == fg_ativo
            assert icones[1].color == fg_ativo
            assert textos[0].color == fg_ativo
            assert textos[0].weight == ft.FontWeight.W_600
        else:
            assert ctrl.bgcolor == ft.Colors.TRANSPARENT, f"Item inativo '{chave}' não deveria ter destaque em {rota}"
            assert icones[0].color != fg_ativo
            assert textos[0].weight == ft.FontWeight.W_400


# =============================================================================
# 4. SUBTÍTULO CONFIGURAÇÕES EM 1 LINHA, PÍLULA PERFIL SEM ESTICAR & SESSÃO
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_subtitulo_config_uma_linha_e_pilula_perfil_sem_esticar(is_dark: bool):
    page = _DummyPage(width=360.0, height=640.0, is_dark=is_dark, route="/dashboard")
    session_set(page, "visao_membro_modo", "membro")
    session_set(page, "visao_membro_id", "mem-123")
    session_set(page, "visao_membro_nome", "Denilson (Pessoal)")

    trocas: list[str] = []
    drawer = criar_drawer_mobile_stitch(
        page=page,
        nome_usuario="Denilson Alves",
        on_toggle_tema=lambda: None,
        on_navegar_rota=lambda _r: None,
        on_logout=lambda: None,
        on_trocar_perfil=lambda: trocas.append("abrir_seletor"),
    )

    # Subtítulo de Configurações em 1 única linha limpa
    sub_cfg = _encontrar_por_data(drawer, "drawer_item_configuracoes_subtitle")
    assert isinstance(sub_cfg, ft.Text)
    assert sub_cfg.value == CONFIG_SUBTITULO
    assert sub_cfg.max_lines == 1
    assert sub_cfg.overflow == ft.TextOverflow.ELLIPSIS
    assert sub_cfg.size <= 11

    # Nome completo do usuário sem truncar precocemente + inicial real derivada
    txt_nome = _encontrar_por_data(drawer, "drawer_user_name")
    assert txt_nome.value == "Denilson Alves"
    assert txt_nome.max_lines == 1
    avatar = _encontrar_por_data(drawer, "drawer_user_avatar")
    assert _extrair_textos(avatar) == ["D"]

    # Pílula de perfil SEM alignment (não estica a 100%) e com Row(tight=True)
    pilula = _encontrar_por_data(drawer, "drawer_profile_pill")
    assert isinstance(pilula, ft.Container)
    assert pilula.alignment is None, "Container da pílula não deve ter alignment sem largura explícita!"
    assert pilula.width is None
    assert not getattr(pilula, "expand", None)
    assert isinstance(pilula.content, ft.Row)
    assert pilula.content.tight is True

    # Dados reais da sessão (zero hardcoded)
    lbl_perfil = _encontrar_por_data(drawer, "drawer_profile_label")
    assert lbl_perfil.value == "Denilson (Pessoal)"

    # Clique na pílula fecha o Drawer e aciona fluxo real de troca de perfil
    drawer.abrir()
    assert drawer.aberto is True
    _disparar_click(pilula)
    assert drawer.aberto is False
    assert trocas == ["abrir_seletor"]

    # Alterando a sessão para Casa (Todos), reabrir o Drawer reflete imediatamente
    session_set(page, "visao_membro_modo", "casa")
    session_set(page, "visao_membro_id", None)
    session_set(page, "visao_membro_nome", "Casa (Todos)")
    drawer.abrir()
    assert lbl_perfil.value == "Casa (Todos)"


def test_isolamento_multi_usuario_em_page_session():
    page_a = _DummyPage(width=390.0, height=844.0, is_dark=True, route="/caixinhas")
    page_b = _DummyPage(width=390.0, height=844.0, is_dark=False, route="/relatorios")
    session_set(page_a, "visao_membro_modo", "casa")
    session_set(page_a, "visao_membro_nome", "Casa (Todos)")
    session_set(page_b, "visao_membro_modo", "membro")
    session_set(page_b, "visao_membro_id", "erika-1")
    session_set(page_b, "visao_membro_nome", "Erika")

    drw_a = criar_drawer_mobile_stitch(page=page_a, nome_usuario="Denilson Alves", rota_ativa="/caixinhas")
    drw_b = criar_drawer_mobile_stitch(page=page_b, nome_usuario="Erika Silva", rota_ativa="/relatorios")

    assert drw_a.painel.bgcolor == "#0F151F"
    assert drw_b.painel.bgcolor == "#FFFFFF"
    assert _encontrar_por_data(drw_a, "drawer_user_name").value == "Denilson Alves"
    assert _encontrar_por_data(drw_b, "drawer_user_name").value == "Erika Silva"
    assert _encontrar_por_data(drw_a, "drawer_profile_label").value == "Casa (Todos)"
    assert _encontrar_por_data(drw_b, "drawer_profile_label").value == "Erika"
    assert drw_a.itens_menu["demboxes"].bgcolor != ft.Colors.TRANSPARENT
    assert drw_a.itens_menu["relatorios"].bgcolor == ft.Colors.TRANSPARENT
    assert drw_b.itens_menu["relatorios"].bgcolor == "#ECFDF5"
    assert drw_b.itens_menu["demboxes"].bgcolor == ft.Colors.TRANSPARENT


# =============================================================================
# 5. PRESERVAÇÃO INTACTA DA BOTTOM NAV MOBILE, SIDEBAR DESKTOP E ROTAS LEGADAS
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
def test_preservacao_bottom_nav_mobile_e_navegacao_relatorios(monkeypatch, _mock_shell_deps, is_dark: bool):
    rotas_navegadas: list[str] = []
    monkeypatch.setattr(shell_view, "navegar", lambda _p, r: rotas_navegadas.append(r))

    # Em rota não-Início (ex: /caixinhas), Bottom Nav mantém ["Início", "Cartões", "+", "Análises", "Mais"]
    page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route="/caixinhas")
    view = shell_view.criar_shell(
        page,
        rota_ativa="/caixinhas",
        rota_view="/caixinhas",
        conteudo=ft.Container(content=ft.Text("DemBoxes")),
    )
    assert _extrair_slots_bottom_nav(view) == ["Início", "Cartões", "+", "Análises", "Mais"]

    # Tocar em "Mais" abre o novo Drawer com DemBoxes ativo
    tab_mais = _encontrar_por_data(view.bottom_appbar, "bottom_tab_mais")
    assert tab_mais is not None
    _disparar_click(tab_mais)
    drawer = view._dembase_mobile_drawer
    assert drawer.aberto is True
    assert drawer.itens_menu["demboxes"].bgcolor != ft.Colors.TRANSPARENT

    # Clicar em "Relatórios" fecha o Drawer e navega para /relatorios
    _disparar_click(drawer.itens_menu["relatorios"])
    assert drawer.aberto is False
    assert rotas_navegadas == ["/relatorios"]


def test_preservacao_sidebar_desktop_7_itens_e_rotas_legadas_config(_mock_shell_deps):
    page = _DummyPage(width=1280.0, height=800.0, is_dark=True, route="/dashboard")
    storage.salvar_sidebar_recolhida_sync(page, False)
    view = shell_view.criar_shell(page, rota_ativa="/dashboard", conteudo=ft.Text("Home"))

    sidebar = _encontrar_por_data(view, "desktop_sidebar")
    assert sidebar is not None
    topo_col, rodape_container = sidebar.content.controls
    lista_nav = topo_col.controls[1]
    labels_principais = [_extrair_textos(c)[0] for c in lista_nav.controls]
    assert labels_principais == [
        "Início",
        "Contas & Cartões",
        "DemBoxes",
        "Investimentos",
        "Plano de Ondas",
        "Análises",
        "Relatórios",
    ]
    labels_rodape = [_extrair_textos(c)[0] for c in rodape_container.content.controls]
    assert labels_rodape == ["Configurações", "Sair", "Recolher menu"]

    # Rotas legadas e seções de Configurações permanecem 100% preservadas
    assert {"metas", "categorias", "aparencia", "conta"}.issubset(set(cfg_eng.SECOES_VALIDAS))
    for rota_legada in ("/contas", "/cartoes", "/caixinhas", "/investimentos", "/ondas", "/relatorios", "/configuracoes"):
        rota_def, _ = router.resolver_rota(rota_legada, logado=True)
        assert rota_def is not None, f"Rota legada quebrada no router: {rota_legada}"


# =============================================================================
# 6. VALIDADOR RECURSIVO ANTI-GRAY-BOX (844px E 640px · DARK & LIGHT)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
@pytest.mark.parametrize("altura", [844.0, 640.0], ids=["tall_844", "short_640"])
def test_auditoria_recursiva_anti_gray_box_drawer_e_shell(
    _mock_shell_deps, is_dark: bool, altura: float
):
    page = _DummyPage(width=360.0, height=altura, is_dark=is_dark, route="/relatorios")
    view = shell_view.criar_shell(
        page,
        rota_ativa="/relatorios",
        rota_view="/relatorios",
        conteudo=ft.Container(content=ft.Text("Relatórios")),
    )
    drawer = view._dembase_mobile_drawer
    drawer.abrir()

    # Miolo rolável configurado com ScrollMode.HIDDEN e sem filhos diretos expand=True
    miolo = _encontrar_por_data(drawer, "drawer_nav_scroll")
    assert isinstance(miolo, ft.Column)
    assert miolo.scroll == ft.ScrollMode.HIDDEN

    _auditar_anti_gray_box(drawer, f"mobile_drawer_{is_dark}_{int(altura)}")
    _auditar_anti_gray_box(view, f"mobile_shell_{is_dark}_{int(altura)}")
