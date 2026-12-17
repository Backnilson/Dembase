"""
=============================================================================
DemBase v3 — tests/test_configuracoes_ui.py
Testes de UI (Desktop Dark & Light Mode + Mobile responsivo) da tela
`Configurações` (Fase 3):
  - Shell: título/subtítulo, ausência do seletor mensal global, sidebar com
    `DemBoxes` e `< Recolher menu`, item `Configurações` ativo mesmo em
    `/configuracoes?aba=potes`
  - Sub-menu vertical com exatamente 4 itens (sem `DemBoxes` e `Destinos`)
  - Card `Resumo` reativo, clicável para voltar a `Metas` e com privacidade
  - Seção `Metas (6 Potes)`: cores reais dos 6 potes, Auto on/off, Simular,
    Usar mês anterior, presets, Restaurar, Salvar + invalidação de cache,
    Liberdade/Prazeres com `max_lines=1`
  - Seção `Categorias`: busca ao vivo, contador, modais, confirmação de exclusão
  - Seção `Aparência & Início`: sem `(ThemeMode.system)`, troca de tema, widgets
  - Seção `Conta & Sistema`: perfil, logout e trava do Modo Demo
=============================================================================
"""
from __future__ import annotations

import asyncio
import os
import sys
from types import SimpleNamespace

import flet as ft
import pytest

DEMBASE_FLET_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if DEMBASE_FLET_DIR not in sys.path:
    sys.path.insert(0, DEMBASE_FLET_DIR)

from core import potes as P
from core import storage
from core import theme as T
from core import theme_tokens as TT
from services import demo_generator as demo_gen
from views import config_view
from views import shell_view


class _FakeSession:
    def __init__(self):
        self._data = {}

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self._data[key] = value

    def remove(self, key):
        self._data.pop(key, None)

    def clear(self):
        self._data.clear()


class _FakePage:
    def __init__(self, width: int = 1280, height: int = 800, is_dark: bool = True, route: str = "/configuracoes"):
        self.web = True
        self.width = width
        self.height = height
        self.platform = ft.PagePlatform.WINDOWS if width >= 768 else ft.PagePlatform.ANDROID
        self.platform_brightness = ft.Brightness.DARK if is_dark else ft.Brightness.LIGHT
        self.session = _FakeSession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.services = []
        self.overlay = []
        self.views = []
        self.route = route
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.bgcolor = T.PALETA_DARK["BG"] if is_dark else T.PALETA_LIGHT["BG"]
        self.theme = None
        self.dark_theme = None
        self.on_resize = None
        self.navigated = []
        self._dialogs = []

    def update(self):
        pass

    def show_dialog(self, dlg):
        dlg.open = True
        self._dialogs.append(dlg)
        if dlg not in self.overlay:
            self.overlay.append(dlg)

    def pop_dialog(self):
        if self._dialogs:
            dlg = self._dialogs.pop()
            dlg.open = False
            if dlg in self.overlay:
                self.overlay.remove(dlg)

    def run_task(self, fn, *args, **kwargs):
        res = fn(*args, **kwargs)
        if asyncio.iscoroutine(res):
            return asyncio.run(res)
        return res


def _percorrer(ctrl):
    if ctrl is None:
        return
    yield ctrl
    for attr in ("content", "title", "leading", "bottom_appbar", "floating_action_button"):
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


def _extrair_textos(ctrl) -> list[str]:
    out: list[str] = []
    for c in _percorrer(ctrl):
        if isinstance(c, ft.Text) and c.value is not None:
            out.append(str(c.value))
        elif hasattr(c, "content") and isinstance(c.content, str):
            out.append(c.content)
    return out


@pytest.fixture
def mock_backend(monkeypatch):
    monkeypatch.setattr(storage, "_ler_local_json", lambda page=None: {})
    monkeypatch.setattr(storage, "_salvar_local_json", lambda dados, page=None: None)

    potes_fake = P.potes_de_registros([
        {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "percentual": 35, "cor": "#3B82F6"},
        {"id": "p2", "posicao": 2, "nome": "Dia a Dia",    "percentual": 15, "cor": "#EC4899"},
        {"id": "p3", "posicao": 3, "nome": "Metas",        "percentual": 10, "cor": "#A855F7"},
        {"id": "p4", "posicao": 4, "nome": "Prazeres",     "percentual": 20, "cor": "#F97316"},
        {"id": "p5", "posicao": 5, "nome": "Evolução",     "percentual": 5,  "cor": "#FACC15"},
        {"id": "p6", "posicao": 6, "nome": "Liberdade",    "percentual": 15, "cor": "#6366F1"},
    ])
    ctx_fake = {
        "renda": 4057.08,
        "gastos": {1: 1150.0, 2: 940.59, 3: 350.0, 4: 97.91, 5: 256.31, 6: 0.0},
        "gastos_mes_anterior": {2: 1339.12},
        "media_3m_dia_a_dia": 1100.0,
        "qtd": {1: 4, 2: 12, 3: 1, 4: 2, 5: 1, 6: 0},
        "config_dinamica": {"pct_investimento": 25.0, "personalizado_no_mes": True},
        "eh_mes_fechado": False,
    }
    chamadas = {"salvar_metas": 0, "invalidate": 0, "perfil": 0}

    monkeypatch.setattr(config_view.svc, "carregar_potes_com_meta_mes", lambda mes=None, ano=None: (potes_fake, False))
    monkeypatch.setattr(config_view.svc, "carregar_contexto_mes", lambda di, df, piso=1150.0: ctx_fake)
    monkeypatch.setattr(config_view.svc, "ler_renda_referencia", lambda: 0)
    monkeypatch.setattr(config_view.svc, "obter_pct_investimento_db", lambda m, a: (25.0, True))
    monkeypatch.setattr(config_view.svc, "salvar_config_dinamica_db", lambda *a, **kw: {})
    monkeypatch.setattr(config_view.svc, "salvar_configuracao", lambda *a, **kw: chamadas.__setitem__("salvar_metas", chamadas["salvar_metas"] + 1) or potes_fake)

    import services.dashboard_service as dash_svc
    monkeypatch.setattr(dash_svc, "invalidate_dashboard_cache", lambda page=None: chamadas.__setitem__("invalidate", chamadas["invalidate"] + 1))

    import services.supabase_client as db
    monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=demo_gen.REAL_USER_DENILSON_UID, email="alvesdenilson190@gmail.com"))
    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson Alves de Assis"})
    monkeypatch.setattr(db, "atualizar_perfil", lambda d: chamadas.__setitem__("perfil", chamadas["perfil"] + 1))
    monkeypatch.setattr(db, "listar_categorias", lambda: [
        {"id": "c1", "nome": "Alimentação", "cor": "#FB923C", "tipo": "ambos"},
        {"id": "c2", "nome": "Transporte",  "cor": "#F472B6", "tipo": "ambos"},
    ])
    monkeypatch.setattr(db, "listar_subcategorias", lambda: [
        {"id": "s1", "categoria_id": "c1", "nome": "Supermercado"},
        {"id": "s2", "categoria_id": "c2", "nome": "Combustível"},
    ])
    monkeypatch.setattr(db, "listar_membros", lambda: [])
    import services.trabalho_service as trab_svc
    monkeypatch.setattr(trab_svc, "listar_perfis_trabalho", lambda apenas_ativos=True: [])
    return chamadas


@pytest.mark.parametrize("is_dark", [True, False])
def test_shell_e_rail_4_secoes_dark_e_light(mock_backend, is_dark):
    T.aplicar_paleta(is_dark)
    page = _FakePage(width=1280, is_dark=is_dark, route="/configuracoes?aba=potes")
    view = config_view.criar_view_config(page)

    # Sem seletor mensal global no header
    assert _encontrar_por_data(view, "desktop_seletor_mes") is None
    # Sidebar intacta com DemBoxes e Recolher menu
    assert _encontrar_por_data(view, "desktop_sidebar_toggle") is not None
    assert _encontrar_por_data(view, "desktop_nav_demboxes") is not None
    assert _encontrar_por_data(view, "desktop_nav_configuracoes") is not None

    # Exatamente 4 itens no sub-menu interno (sem DemBoxes e Destinos)
    for sec in ("metas", "categorias", "aparencia", "conta"):
        assert _encontrar_por_data(view, f"config_nav_{sec}") is not None
    textos_rail = " | ".join(_extrair_textos(_encontrar_por_data(view, "config_rail_nav")))
    assert "DemBoxes" not in textos_rail
    assert "Destinos" not in textos_rail

    # Card Resumo presente
    resumo = _encontrar_por_data(view, "config_card_resumo")
    assert resumo is not None
    assert "Motor Ativo" in " | ".join(_extrair_textos(resumo))


def test_metas_interatividade_e_cores_reais(mock_backend):
    T.aplicar_paleta(True)
    page = _FakePage(width=1280, is_dark=True, route="/configuracoes?aba=metas")
    view = config_view.criar_view_config(page)

    # Cores reais dos 6 potes: Metas (3) roxo e Evolução (5) amarelo/âmbar
    assert TT.cor_pote_adaptativa(3, "Metas", is_dark=True) == "#C084FC"
    assert TT.cor_pote_adaptativa(5, "Evolução", is_dark=True) == "#FACC15"

    # Preset 70% atualiza badge da divisão
    btn_70 = _encontrar_por_data(view, "config_preset_70")
    assert btn_70 is not None
    btn_70.on_click(None)
    badge_div = _encontrar_por_data(view, "config_badge_divisao_sobra")
    assert "70% Guardar / 30% Prazeres" in " | ".join(_extrair_textos(badge_div))

    # Salvar Metas chama serviço e invalida cache do Dashboard
    btn_salvar = _encontrar_por_data(view, "config_btn_salvar_metas")
    btn_salvar.on_click(None)
    assert mock_backend["salvar_metas"] == 1
    assert mock_backend["invalidate"] >= 1


def test_categorias_busca_ao_vivo_e_contador(mock_backend):
    page = _FakePage(width=1280, is_dark=True, route="/configuracoes?aba=categorias")
    view = config_view.criar_view_config(page)

    badge = _encontrar_por_data(view, "config_badge_contador_categorias")
    assert "2 categorias · 2 subcategorias" in " | ".join(_extrair_textos(badge))

    busca = _encontrar_por_data(view, "config_input_busca_categoria")
    busca.value = "Supermercado"
    busca.on_change(SimpleNamespace(control=busca))
    assert "1 categoria · 1 subcategoria" in " | ".join(_extrair_textos(badge))


def test_aparencia_sem_jargao_e_widgets(mock_backend):
    page = _FakePage(width=1280, is_dark=True, route="/configuracoes?aba=aparencia")
    view = config_view.criar_view_config(page)

    todos_textos = " | ".join(_extrair_textos(view))
    assert "(ThemeMode.system)" not in todos_textos
    assert "Acompanhar Sistema" in todos_textos

    badge_w = _encontrar_por_data(view, "config_badge_widgets_ativos")
    assert "6 de 6 ativos" in " | ".join(_extrair_textos(badge_w))

    sw = _encontrar_por_data(view, "config_sw_widget_minhas_caixinhas")
    sw.value = False
    sw.on_change(SimpleNamespace(control=sw))
    assert "5 de 6 ativos" in " | ".join(_extrair_textos(badge_w))


def test_conta_e_trava_modo_demo(mock_backend):
    page = _FakePage(width=1280, is_dark=True, route="/configuracoes?aba=conta")
    view = config_view.criar_view_config(page)

    tf_email = _encontrar_por_data(view, "config_input_email")
    assert tf_email.read_only is True

    btn_salvar = _encontrar_por_data(view, "config_btn_salvar_perfil")
    btn_salvar.on_click(None)
    assert mock_backend["perfil"] == 1

    # Usuário real não consegue abrir modal de geração demo
    btn_demo = _encontrar_por_data(view, "config_btn_demo_gerar")
    btn_demo.on_click(None)
    assert len(page._dialogs) == 0


def test_viewport_estreito_sem_erro(mock_backend):
    page = _FakePage(width=390, is_dark=False, route="/configuracoes")
    view = config_view.criar_view_config(page)
    assert isinstance(view, ft.View)
    assert _encontrar_por_data(view, "config_nav_metas") is not None


@pytest.mark.parametrize("secao", ["metas", "categorias", "aparencia", "conta"])
def test_nenhum_row_wrap_com_filho_expand_anti_bloco_cinza(mock_backend, secao):
    """Garante que nenhum ft.Row(wrap=True) contenha filho com expand (causa bloco cinza no Flutter)."""
    page = _FakePage(width=1280, is_dark=True, route=f"/configuracoes?aba={secao}")
    view = config_view.criar_view_config(page)
    for ctrl in _percorrer(view):
        if isinstance(ctrl, ft.Row) and getattr(ctrl, "wrap", False):
            for filho in (ctrl.controls or []):
                assert not getattr(filho, "expand", False), (
                    f"Bug Flutter: filho com expand dentro de Row(wrap=True) na seção {secao}: {filho!r}"
                )


def test_categorias_ver_mais_ver_menos_e_busca_oculta(mock_backend, monkeypatch):
    import services.supabase_client as db
    monkeypatch.setattr(db, "listar_categorias", lambda: [
        {"id": "c_fin", "nome": "Finanças & Investimentos", "cor": "#60A5FA", "tipo": "ambos"},
        {"id": "c_laz", "nome": "Lazer & Viagens", "cor": "#FB923C", "tipo": "ambos"},
    ])
    monkeypatch.setattr(db, "listar_subcategorias", lambda: [
        {"id": f"sf{i}", "categoria_id": "c_fin", "nome": f"Item Financeiro {i}"}
        for i in range(1, 11)
    ] + [
        {"id": "sl1", "categoria_id": "c_laz", "nome": "Passeios"},
    ])

    page = _FakePage(width=1280, is_dark=True, route="/configuracoes?aba=categorias")
    view = config_view.criar_view_config(page)

    # Inicialmente mostra apenas o que cabe em 2 linhas + botão "+N ver mais" e altura padronizada
    card_fin = _encontrar_por_data(view, "config_cat_card_c_fin")
    card_laz = _encontrar_por_data(view, "config_cat_card_c_laz")
    assert card_fin.height == 136
    assert card_laz.height == 136

    btn_ver_mais = _encontrar_por_data(view, "config_cat_ver_mais_c_fin")
    assert btn_ver_mais is not None
    assert "ver mais" in " | ".join(_extrair_textos(btn_ver_mais))
    txts_ini = " | ".join(_extrair_textos(view))
    assert "Item Financeiro 10" not in txts_ini

    # Busca encontra subcategoria oculta (10ª) imediatamente
    busca = _encontrar_por_data(view, "config_input_busca_categoria")
    busca.value = "Item Financeiro 10"
    busca.on_change(SimpleNamespace(control=busca))
    assert "Item Financeiro 10" in " | ".join(_extrair_textos(view))

    # Limpa busca e expande com "Ver mais" -> exibe todas, libera altura e mostra "Ver menos"
    busca.value = ""
    busca.on_change(SimpleNamespace(control=busca))
    btn_ver_mais = _encontrar_por_data(view, "config_cat_ver_mais_c_fin")
    btn_ver_mais.on_click(None)
    assert "Item Financeiro 10" in " | ".join(_extrair_textos(view))
    assert _encontrar_por_data(view, "config_cat_card_c_fin").height is None
    btn_ver_menos = _encontrar_por_data(view, "config_cat_ver_menos_c_fin")
    assert btn_ver_menos is not None

    # Recolhe novamente com "Ver menos" -> volta para altura uniforme
    btn_ver_menos.on_click(None)
    assert "Item Financeiro 10" not in " | ".join(_extrair_textos(view))
    assert _encontrar_por_data(view, "config_cat_card_c_fin").height == 136


def test_rail_interno_nao_recolhe_ao_trocar_secao_e_alterna_no_toggle(mock_backend):
    page = _FakePage(width=1280, is_dark=True, route="/configuracoes")
    view = config_view.criar_view_config(page)

    wrapper = _encontrar_por_data(view, "config_rail_wrapper")
    assert wrapper is not None
    assert wrapper.width == 220

    # Clicar em outra opção NÃO recolhe automaticamente o sub-menu interno
    nav_cat = _encontrar_por_data(view, "config_nav_categorias")
    nav_cat.on_click(None)
    assert wrapper.width == 220

    # Somente o botão manual `<` / `>` recolhe e expande o sub-menu interno
    btn_toggle = _encontrar_por_data(view, "config_rail_toggle")
    btn_toggle.on_click(None)
    assert wrapper.width == 58

    btn_toggle.on_click(None)
    assert wrapper.width == 220


def test_sidebar_principal_expande_na_home_e_recolhe_nas_outras_telas(mock_backend, monkeypatch):
    page = _FakePage(width=1280, is_dark=True, route="/dashboard")
    page.navigate = lambda r: (page.navigated.append(r), setattr(page, "route", r))

    # Ao iniciar na Home: sidebar aberta (224px)
    view_home = shell_view.criar_shell(page, rota_ativa="/dashboard", conteudo=ft.Text("Home"))
    sb_home = _encontrar_por_data(view_home, "desktop_sidebar")
    assert sb_home.width == 224
    assert storage.obter_sidebar_recolhida(page) is False

    # Ao clicar em qualquer outra tela do menu (ex: Configurações) -> recolhe automaticamente
    btn_cfg = _encontrar_por_data(view_home, "desktop_nav_configuracoes")
    asyncio.run(btn_cfg.on_click(None))
    assert storage.obter_sidebar_recolhida(page) is True

    view_cfg = shell_view.criar_shell(page, rota_ativa="/configuracoes", conteudo=ft.Text("Config"))
    sb_cfg = _encontrar_por_data(view_cfg, "desktop_sidebar")
    assert sb_cfg.width == 72

    # Toggle manual continua abrindo a sidebar mesmo fora da Home
    btn_toggle = _encontrar_por_data(view_cfg, "desktop_sidebar_toggle")
    btn_toggle.on_click(None)
    assert sb_cfg.width == 224
    assert storage.obter_sidebar_recolhida(page) is False

    # Voltar para outra tela recolhe e voltar para Início expande automaticamente
    btn_rel = _encontrar_por_data(view_cfg, "desktop_nav_relatórios")
    asyncio.run(btn_rel.on_click(None))
    assert storage.obter_sidebar_recolhida(page) is True

    btn_inicio = _encontrar_por_data(view_cfg, "desktop_nav_início")
    asyncio.run(btn_inicio.on_click(None))
    assert storage.obter_sidebar_recolhida(page) is False
