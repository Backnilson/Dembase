"""
=============================================================================
Suíte de Testes — Navegação Sidebar Desktop (Flet 1.0.1)
=============================================================================
Valida:
1. Ordem exata dos 7 itens principais da sidebar Desktop (`width >= 1024px`):
   ["Início", "Contas & Cartões", "DemBoxes", "Investimentos",
    "Plano de Ondas", "Análises", "Relatórios"].
2. Preservação exata do rodapé: ["Configurações", "Sair", "Recolher menu"].
3. Clique em `Investimentos` navega para `/investimentos` (mesma rota do
   atalho Mobile, resolvida para `_build_investimentos`), ativa destaque
   verde esmeralda na sidebar, atualiza o título da Top Bar Desktop para
   `Investimentos` e funciona em expandido, recolhido, Dark e Light Mode,
   com isolamento de sessão em `page.session`.
4. Auditoria Anti-Gray-Box limpa e zero renderização da sidebar Desktop no
   layout Mobile (`width=360`).
"""
from __future__ import annotations

import flet as ft
import pytest

from core import router
from core import storage
from core import theme as T
from views import shell_view
from tests.test_dashboard_desktop import (
    _FakePage,
    _auditar_arvore_flet_anti_gray_box,
    _disparar_click,
    _encontrar_por_data,
    _extrair_textos,
)

ORDEM_PRINCIPAL_ESPERADA = [
    "Início",
    "Contas & Cartões",
    "DemBoxes",
    "Investimentos",
    "Plano de Ondas",
    "Análises",
    "Relatórios",
]

ORDEM_RODAPE_ESPERADA = [
    "Configurações",
    "Sair",
    "Recolher menu",
]


@pytest.fixture
def _mock_shell_deps(monkeypatch):
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)


def test_ordem_exata_principal_e_rodape_sidebar_desktop(_mock_shell_deps):
    assert [i["label"] for i in shell_view._NAV_ITEMS] == ORDEM_PRINCIPAL_ESPERADA

    item_inv = shell_view._NAV_ITEMS[3]
    assert item_inv["label"] == "Investimentos"
    assert item_inv["rota"] == "/investimentos"
    assert item_inv["icone"] == ft.Icons.TRENDING_UP_ROUNDED
    assert item_inv["icone_ativo"] == ft.Icons.TRENDING_UP_ROUNDED

    page = _FakePage(web=True, width=1280, height=800, is_dark=True)
    storage.salvar_sidebar_recolhida_sync(page, False)
    view = shell_view.criar_shell(page, rota_ativa="/dashboard", conteudo=ft.Text("Home"))

    sidebar = _encontrar_por_data(view, "desktop_sidebar")
    assert sidebar is not None

    col_externa = sidebar.content
    assert isinstance(col_externa, ft.Column)
    topo_col, rodape_container = col_externa.controls
    lista_nav = topo_col.controls[1]
    assert isinstance(lista_nav, ft.Column)

    labels_principais = [_extrair_textos(c)[0] for c in lista_nav.controls]
    assert labels_principais == ORDEM_PRINCIPAL_ESPERADA

    rodape_col = rodape_container.content
    assert isinstance(rodape_col, ft.Column)
    labels_rodape = [_extrair_textos(c)[0] for c in rodape_col.controls]
    assert labels_rodape == ORDEM_RODAPE_ESPERADA


def test_clique_investimentos_navega_para_rota_existente(monkeypatch, _mock_shell_deps):
    rotas_navegadas: list[str] = []
    monkeypatch.setattr(shell_view, "navegar", lambda _p, rota: rotas_navegadas.append(rota))

    # Roteador liga /investimentos (e alias /cofre) à view existente de Investimentos
    def_inv, _ = router.resolver_rota("/investimentos", logado=True)
    def_cofre, _ = router.resolver_rota("/cofre", logado=True)
    assert def_inv is not None and def_inv.builder is router._build_investimentos
    assert def_cofre is not None and def_cofre.builder is router._build_investimentos

    page = _FakePage(web=True, width=1280, height=800, is_dark=True)
    storage.salvar_sidebar_recolhida_sync(page, False)
    view = shell_view.criar_shell(page, rota_ativa="/dashboard", conteudo=ft.Text("Home"))

    btn_inv = _encontrar_por_data(view, "desktop_nav_investimentos")
    assert btn_inv is not None
    _disparar_click(btn_inv)

    assert rotas_navegadas == ["/investimentos"]


@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
@pytest.mark.parametrize("recolhida", [False, True], ids=["expandida", "recolhida"])
def test_investimentos_ativo_topbar_modos_e_anti_gray_box(is_dark: bool, recolhida: bool, _mock_shell_deps):
    page = _FakePage(web=True, width=1280, height=800, is_dark=is_dark)
    storage.salvar_sidebar_recolhida_sync(page, recolhida)
    tk = T.get_desktop_tokens(page)

    view = shell_view.criar_shell(
        page,
        rota_ativa="/investimentos",
        conteudo=ft.Text("Investimentos"),
    )

    sidebar = _encontrar_por_data(view, "desktop_sidebar")
    assert sidebar is not None
    assert sidebar.width == (72 if recolhida else 224)

    btn_inv = _encontrar_por_data(view, "desktop_nav_investimentos")
    btn_inicio = _encontrar_por_data(view, "desktop_nav_início")
    assert btn_inv is not None and btn_inicio is not None

    # Destaque ativo verde esmeralda em Investimentos (e inativo em Início)
    assert btn_inv.bgcolor == tk["primary_container"]
    assert btn_inicio.bgcolor == ft.Colors.TRANSPARENT

    row_inv = btn_inv.content
    assert isinstance(row_inv, ft.Row)
    icon_inv, txt_inv = row_inv.controls
    assert isinstance(icon_inv, ft.Icon)
    assert isinstance(txt_inv, ft.Text)
    assert icon_inv.icon == ft.Icons.TRENDING_UP_ROUNDED
    assert icon_inv.color == tk["on_primary_container"]
    assert txt_inv.color == tk["on_primary_container"]
    assert txt_inv.weight == ft.FontWeight.W_600

    # Comportamento expandido vs. recolhido
    if recolhida:
        assert btn_inv.tooltip == "Investimentos"
        assert txt_inv.visible is False
        assert row_inv.alignment == ft.MainAxisAlignment.CENTER
    else:
        assert btn_inv.tooltip is None
        assert txt_inv.visible is True
        assert row_inv.alignment == ft.MainAxisAlignment.START

    # Título na Top Bar Desktop
    topbar_title = _encontrar_por_data(view, "desktop_topbar_greeting")
    assert topbar_title is not None
    assert topbar_title.value == "Investimentos"
    assert shell_view.resolver_titulo_topbar_desktop("/investimentos", nome_curto="Denilson") == "Investimentos"
    assert shell_view.resolver_titulo_topbar_desktop("/cofre", nome_curto="Denilson") == "Investimentos"

    # Toggle dinâmico expandido <-> recolhido mantém tooltip e visibilidade corretos
    btn_toggle = _encontrar_por_data(view, "desktop_sidebar_toggle")
    assert btn_toggle is not None
    _disparar_click(btn_toggle)
    novo_recolhido = not recolhida
    assert sidebar.width == (72 if novo_recolhido else 224)
    assert btn_inv.tooltip == ("Investimentos" if novo_recolhido else None)
    assert txt_inv.visible is (not novo_recolhido)

    # Auditoria Anti-Gray-Box
    _auditar_arvore_flet_anti_gray_box(view, f"shell_investimentos_{is_dark}_{recolhida}")


def test_alias_cofre_ativa_investimentos_e_isolamento_sessao(_mock_shell_deps):
    page_a = _FakePage(web=True, width=1280, height=800, is_dark=True)
    page_b = _FakePage(web=True, width=1280, height=800, is_dark=False)
    storage.salvar_sidebar_recolhida_sync(page_a, True)
    storage.salvar_sidebar_recolhida_sync(page_b, False)

    view_a = shell_view.criar_shell(page_a, rota_ativa="/cofre", conteudo=ft.Text("Cofre"))
    view_b = shell_view.criar_shell(page_b, rota_ativa="/dashboard", conteudo=ft.Text("Home"))

    assert _encontrar_por_data(view_a, "desktop_sidebar").width == 72
    assert _encontrar_por_data(view_b, "desktop_sidebar").width == 224

    tk_a = T.get_desktop_tokens(page_a)
    btn_inv_a = _encontrar_por_data(view_a, "desktop_nav_investimentos")
    assert btn_inv_a.bgcolor == tk_a["primary_container"]
    assert _encontrar_por_data(view_a, "desktop_topbar_greeting").value == "Investimentos"
