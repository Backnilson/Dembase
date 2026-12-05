"""
=============================================================================
Suíte de Testes — UI Fase 1 Mobile (Nova Home Dark + Light, Drawer e Motor
Modular de Cards `DASHBOARD_WIDGET_REGISTRY`).
=============================================================================
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
import flet as ft
import pytest

from core import theme as T
from core import storage
from views.widgets.home_mobile_cards import (
    mascarar_valor,
    construir_card_hero_e_resumo,
    construir_card_faturas_contas,
    construir_card_seis_potes,
    construir_card_categorias_mes,
    construir_card_foco_dinamico,
    obter_focos_disponiveis,
)
from views.widgets.dashboard_widgets import (
    DASHBOARD_WIDGET_REGISTRY,
    FUTURE_WIDGET_IDS,
    obter_config_padrao_widgets,
    normalizar_config_widgets,
    alternar_widget_visivel,
    mover_widget,
    restaurar_padrao_widgets,
    carregar_config_widgets_usuario,
    salvar_config_widgets_usuario,
    renderizar_widgets_home,
)
from views.widgets.mobile_drawer import criar_drawer_mobile_stitch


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
    def __init__(self, web: bool = True, width: int = 390):
        self.web = web
        self.width = width
        self.platform = ft.PagePlatform.ANDROID if width < 768 else ft.PagePlatform.WINDOWS
        self.session = _FakeSession()
        self.services = []
        self.overlay = []
        self.views = []
        self.route = "/dashboard"
        self.theme_mode = ft.ThemeMode.DARK
        self.bgcolor = T.PALETA_DARK["BG"]
        self.theme = None
        self.dark_theme = None

    def update(self):
        pass

    def show_dialog(self, dlg):
        self.overlay.append(dlg)

    def pop_dialog(self):
        if self.overlay:
            self.overlay.pop()


def _extrair_textos(ctrl) -> list[str]:
    """Percorre recursivamente uma árvore de controles Flet extraindo todos os textos."""
    achados: list[str] = []
    if ctrl is None:
        return achados
    if isinstance(ctrl, ft.Text) and ctrl.value is not None:
        achados.append(str(ctrl.value))
    if hasattr(ctrl, "content") and ctrl.content is not None:
        if isinstance(ctrl.content, str):
            achados.append(ctrl.content)
        else:
            achados.extend(_extrair_textos(ctrl.content))
    if hasattr(ctrl, "controls") and ctrl.controls:
        for c in ctrl.controls:
            achados.extend(_extrair_textos(c))
    return achados


# =============================================================================
# 1. TOKENS DARK & LIGHT + ISOLAMENTO DE TEMA ENTRE SESSÕES SIMULTÂNEAS
# =============================================================================
def test_tokens_dark_e_light_fieis_ao_stitch():
    assert T.PALETA_DARK["BG"] == "#0B0F17"
    assert T.PALETA_DARK["SURFACE"] == "#141B26"
    assert T.PALETA_DARK["BORDER"] == "#222D3D"
    assert T.PALETA_DARK["TEXT_PRIMARY"] == "#F3F4F6"
    assert T.PALETA_DARK["TEXT_MUTED"] == "#9CA3AF"
    assert T.PALETA_DARK["PRIMARY"] == "#10B981"

    assert T.PALETA_LIGHT["BG"] == "#F4F6F9"
    assert T.PALETA_LIGHT["SURFACE"] == "#FFFFFF"
    assert T.PALETA_LIGHT["BORDER"] == "#E5E7EB"
    assert T.PALETA_LIGHT["TEXT_PRIMARY"] == "#0F172A"
    assert T.PALETA_LIGHT["PRIMARY"] == "#059669"


def test_isolamento_troca_tema_entre_sessoes_simultaneas():
    page_a = _FakePage(web=True)
    page_b = _FakePage(web=True)

    # Ambas começam em dark
    assert T.obter_tema_sessao(page_a) == "dark"
    assert T.obter_tema_sessao(page_b) == "dark"

    # Sessão A alterna para light; Sessão B DEVE permanecer em dark
    asyncio.run(storage.salvar_preferencia_tema(page_a, "light"))
    assert T.obter_tema_sessao(page_a) == "light"
    assert T.obter_tema_sessao(page_b) == "dark"

    tk_a = T.obter_tokens_tema(page_a)
    tk_b = T.obter_tokens_tema(page_b)
    assert tk_a["BG"] == "#F4F6F9"
    assert tk_b["BG"] == "#0B0F17"


# =============================================================================
# 2. MODO PRIVACIDADE (OLHINHO) — MASCARAMENTO SEM ALTERAR DADOS REAIS
# =============================================================================
def test_modo_privacidade_mascara_sem_alterar_dados_reais():
    page_a = _FakePage(web=True)
    page_b = _FakePage(web=True)

    assert storage.obter_modo_privacidade(page_a) is False
    assert storage.alternar_modo_privacidade(page_a) is True
    # Sessão B continua isolada (não oculta)
    assert storage.obter_modo_privacidade(page_b) is False

    assert mascarar_valor("R$ 1.240,50", True) == "R$ •••••"
    assert mascarar_valor("R$ 1.240,50", False) == "R$ 1.240,50"

    ctx = {
        "carregando": False,
        "privacidade_oculta": True,
        "livre_gastar": 1240.50,
        "receitas": 7206.00,
        "despesas": 4429.00,
        "faturas": 934.00,
    }
    card = construir_card_hero_e_resumo(ctx, T.obter_tokens_tema("dark"))
    textos = " | ".join(_extrair_textos(card))
    assert "R$ •••••" in textos
    assert "1.240,50" not in textos
    # Dados originais permanecem intactos
    assert ctx["livre_gastar"] == 1240.50
    assert ctx["receitas"] == 7206.00


def test_loading_hero_nunca_exibe_zero_reais():
    ctx = {"carregando": True, "livre_gastar": 0.0, "receitas": 0.0, "despesas": 0.0, "faturas": 0.0}
    card = construir_card_hero_e_resumo(ctx, T.obter_tokens_tema("dark"))
    textos = " | ".join(_extrair_textos(card))
    assert "Carregando..." in textos
    assert "R$ 0,00" not in textos


# =============================================================================
# 3. DASHBOARD_WIDGET_REGISTRY — VISIBILIDADE, REORDENAÇÃO, RESTAURAR E ISOLAMENTO
# =============================================================================
def test_widget_registry_reordenacao_visibilidade_e_restaurar():
    assert "hero_livre_gastar" in DASHBOARD_WIDGET_REGISTRY
    assert DASHBOARD_WIDGET_REGISTRY["hero_livre_gastar"].locked is True
    assert "atalhos_rapidos" in FUTURE_WIDGET_IDS

    cfg = obter_config_padrao_widgets()
    ids_iniciais = [c["id"] for c in cfg]
    assert ids_iniciais == [
        "hero_livre_gastar",
        "faturas_contas",
        "seis_potes",
        "categorias_mes",
        "foco_dinamico",
    ]

    # Tentar desligar o Hero (locked) não deve desabilitá-lo
    cfg = alternar_widget_visivel(cfg, "hero_livre_gastar", False)
    assert cfg[0]["enabled"] is True

    # Desligar seis_potes
    cfg = alternar_widget_visivel(cfg, "seis_potes", False)
    assert next(c for c in cfg if c["id"] == "seis_potes")["enabled"] is False

    # Mover categorias_mes para cima (troca com seis_potes)
    cfg = mover_widget(cfg, "categorias_mes", -1)
    assert [c["id"] for c in cfg][1:4] == ["faturas_contas", "categorias_mes", "seis_potes"]

    # Tentar mover o primeiro card não-locked acima do Hero (locked) é bloqueado
    cfg = mover_widget(cfg, "faturas_contas", -1)
    assert cfg[0]["id"] == "hero_livre_gastar"

    # Persistência isolada por usuário
    page_u1 = _FakePage(web=True)
    page_u2 = _FakePage(web=True)
    salvar_config_widgets_usuario(page_u1, cfg, user_id="user-1")
    cfg_u1 = carregar_config_widgets_usuario(page_u1, user_id="user-1")
    cfg_u2 = carregar_config_widgets_usuario(page_u2, user_id="user-2")
    assert [c["id"] for c in cfg_u1] != [c["id"] for c in cfg_u2]
    assert [c["id"] for c in cfg_u2] == ids_iniciais

    # Restaurar padrão (Modo Essencial)
    restaurado = restaurar_padrao_widgets(page_u1, user_id="user-1")
    assert [c["id"] for c in restaurado] == ids_iniciais
    assert all(c["enabled"] is True for c in restaurado)


# =============================================================================
# 4. ALTERNÂNCIA DESPESAS | RECEITAS E CARD DE FOCO DINÂMICO
# =============================================================================
def test_categorias_mes_alternancia_despesas_receitas():
    tk = T.obter_tokens_tema("dark")
    ctx = {
        "carregando": False,
        "categorias_aba": "despesas",
        "despesas_por_categoria": [
            {"categoria": "Moradia", "total": 1619.0},
            {"categoria": "Alimentação", "total": 554.0},
        ],
        "receitas_por_categoria": [
            {"categoria": "Renda Principal", "total": 5420.0},
        ],
    }
    card_desp = construir_card_categorias_mes(ctx, tk)
    txt_desp = " | ".join(_extrair_textos(card_desp))
    assert "Moradia" in txt_desp
    assert "Renda Principal" not in txt_desp

    ctx["categorias_aba"] = "receitas"
    card_rec = construir_card_categorias_mes(ctx, tk)
    txt_rec = " | ".join(_extrair_textos(card_rec))
    assert "Renda Principal" in txt_rec
    assert "Moradia" not in txt_rec


def test_card_foco_dinamico_alternancia():
    tk = T.obter_tokens_tema("light")
    ctx = {
        "carregando": False,
        "foco_indice": 0,
        "meta_guardar_pct": 20,
        "meta_guardar_atual": 350.0,
        "meta_guardar_alvo": 776.0,
        "demboxes_total": 4850.0,
        "dividas_total": 1200.0,
        "dividas_pago": 400.0,
    }
    focos = obter_focos_disponiveis(ctx)
    assert len(focos) == 3

    c0 = construir_card_foco_dinamico(ctx, tk)
    assert "Meta: Guardar 20%" in " | ".join(_extrair_textos(c0))

    ctx["foco_indice"] = 1
    c1 = construir_card_foco_dinamico(ctx, tk)
    assert "DemBoxes / Investimentos" in " | ".join(_extrair_textos(c1))

    ctx["foco_indice"] = 2
    c2 = construir_card_foco_dinamico(ctx, tk)
    assert "Plano de Dívidas" in " | ".join(_extrair_textos(c2))


# =============================================================================
# 5. NAVIGATION DRAWER & .dockerignore
# =============================================================================
def test_drawer_mobile_contem_secoes_e_acoes():
    page = _FakePage(web=True)
    eventos = []

    drawer = criar_drawer_mobile_stitch(
        page=page,
        nome_usuario="Denilson",
        subtitulo_perfil="Perfil: Casa (Todos)",
        on_toggle_tema=lambda: eventos.append("tema"),
        on_navegar_rota=lambda r: eventos.append(f"rota:{r}"),
        on_abrir_gerenciar_home=lambda: eventos.append("gerenciar"),
        on_logout=lambda: eventos.append("logout"),
        tokens=T.obter_tokens_tema("dark"),
    )
    assert isinstance(drawer, ft.NavigationDrawer)
    textos = " | ".join(_extrair_textos(drawer))
    for esperado in (
        "Denilson",
        "Perfil: Casa (Todos)",
        "Organização",
        "Minhas Contas",
        "Seus 6 Potes",
        "DemBoxes (Caixinhas)",
        "Investimentos",
        "Plano de Dívidas",
        "Perfil Trabalho / Entregas",
        "Avançado",
        "Sistema",
        "Recursos do DemBase (Modo Essencial)",
        "Ativo",
        "Categorias & Regras",
        "Configurações",
        "Sair da conta",
    ):
        assert esperado in textos, f"Texto ausente no Drawer: {esperado}"


def test_dockerignore_ignora_arquivos_stitch():
    dockerignore = Path(__file__).resolve().parents[2] / ".dockerignore"
    conteudo = dockerignore.read_text(encoding="utf-8")
    assert "dembase_flet/Arquivos/" in conteudo
