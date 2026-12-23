"""
=============================================================================
DemBase v3 — tests/test_relatorios_auditoria_ui.py
Testes completos de UI & integração da tela unificada `Relatórios & Auditoria`:
- Renderização Desktop & Mobile em Dark Mode e Light Mode + auditoria Anti-Gray-Box
- Header Global: oculta `< Mês Ano >` SOMENTE em `/relatorios`, preserva demais controles
- Remoção dos blocos legados (7 cards, Categorias, 6 Potes, Balanço 6 Meses, Empréstimos)
- Roteador `/relatorios?...` pré-aplicando filtros (ponte Fase 2 Análises) + sub-rotas intactas
- Fluxos interativos: chips de bancos, atalhos 1-clique (toggle-off + badge Pendentes),
  busca instantânea, switch Transferências/DemBoxes, visões Saldo por Banco & Cartões/Parcelas,
  seleção em lote + barra flutuante + guarda de cartão, modo privacidade, exportação CSV/PDF
  e contrato `relatorio_filtro_inicial`.
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date
import math
import re
from types import SimpleNamespace

import flet as ft
import pytest

from core import router, storage, theme as T
from core.report_context import ReportContext
from views import relatorios_view as rv, shell_view
from views.relatorios import hub_view
from views.widgets.relatorios_auditoria_ui import (
    construir_metric_cards_strip,
    obter_paleta_relatorios,
)


# =============================================================================
# INFRAESTRUTURA DE TESTE (FAKE PAGE + AUDITOR ANTI-GRAY-BOX)
# =============================================================================
class _FakeSessionStore:
    def __init__(self):
        self._data = {}

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self._data[key] = value

    def remove(self, key):
        self._data.pop(key, None)

    def contains_key(self, key):
        return key in self._data


class _FakeSession:
    def __init__(self):
        self.store = _FakeSessionStore()

    def get(self, key, default=None):
        return self.store.get(key, default)

    def set(self, key, value):
        self.store.set(key, value)

    def remove(self, key):
        self.store.remove(key)


class _FakePage:
    def __init__(self, *, width=1280, height=800, is_dark=True, web=True):
        self.width = width
        self.height = height
        self.web = web
        self.platform = ft.PagePlatform.ANDROID if width < 768 else ft.PagePlatform.WINDOWS
        self.session = _FakeSession()
        self.overlay = []
        self.services = []
        self.views = []
        self.route = "/relatorios"
        self.loop = None
        self.on_resize = None
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.dialogs_opened = []
        self.navigated = []
        self.session.set(getattr(storage, "KEY_PREFERENCIA_TEMA", "preferencia_tema"), "dark" if is_dark else "light")
        T.aplicar_paleta(is_dark)

    def update(self):
        pass

    def show_dialog(self, dlg):
        self.dialogs_opened.append(dlg)

    def pop_dialog(self):
        if self.dialogs_opened:
            self.dialogs_opened.pop()

    def navigate(self, route):
        self.navigated.append(route)
        self.route = route

    def run_task(self, handler, *args, **kwargs):
        return None


_HEX_8_RE = re.compile(r"^#[0-9a-fA-F]{8}$")


def _iterar_controles(root):
    if root is None:
        return
    yield root
    for attr in ("content", "leading", "trailing", "title", "subtitle", "bottom_appbar", "floating_action_button"):
        filho = getattr(root, attr, None)
        if isinstance(filho, ft.Control):
            yield from _iterar_controles(filho)
    for attr in ("controls", "actions"):
        lista = getattr(root, attr, None)
        if isinstance(lista, (list, tuple)):
            for item in lista:
                if isinstance(item, ft.Control):
                    yield from _iterar_controles(item)


def _extrair_textos(root) -> list[str]:
    out = []
    for ctrl in _iterar_controles(root):
        if isinstance(ctrl, ft.Text) and ctrl.value is not None:
            out.append(str(ctrl.value))
    return out


def _encontrar_por_data(root, data_id: str):
    for ctrl in _iterar_controles(root):
        if getattr(ctrl, "data", None) == data_id:
            return ctrl
    return None


def _auditar_arvore_anti_gray_box(root: ft.Control, caminho: str = "root") -> None:
    """Valida todas as 5 regras Anti-Gray-Box + proibição de cores #RRGGBBAA."""
    assert root is not None, f"Controle None em {caminho}"
    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"

    # Zero #RRGGBBAA (Flet 1.0.1)
    for cor_attr in ("bgcolor", "color", "icon_color", "fill_color", "border_color"):
        val_cor = getattr(root, cor_attr, None)
        if isinstance(val_cor, str) and _HEX_8_RE.match(val_cor.strip()):
            raise AssertionError(f"Cor #RRGGBBAA proibida ({cor_attr}={val_cor!r}) em {caminho_atual}")

    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        if isinstance(exp, float):
            raise AssertionError(f"expand float proibido ({exp!r}) em {caminho_atual}")
        if isinstance(exp, int) and exp <= 0:
            raise AssertionError(f"expand <= 0 proibido ({exp!r}) em {caminho_atual}")

    for attr_dim in ("width", "height", "spacing", "run_spacing"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)) and not isinstance(val_dim, bool):
            assert math.isfinite(val_dim) and val_dim >= 0, f"{attr_dim}={val_dim!r} inválido em {caminho_atual}"

    if isinstance(root, ft.ProgressBar) and root.value is not None:
        assert isinstance(root.value, (int, float)) and not isinstance(root.value, bool)
        assert math.isfinite(root.value) and 0.0 <= float(root.value) <= 1.0, f"ProgressBar fora de [0,1] em {caminho_atual}"

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
        scroll_mode = getattr(root, "scroll", None)
        tem_scroll = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in (
            ft.ScrollMode.AUTO, ft.ScrollMode.ADAPTIVE, ft.ScrollMode.ALWAYS, "auto", "adaptive", "always"
        )
        eh_stack = isinstance(root, ft.Stack)
        for idx, filho in enumerate(filhos):
            assert filho is not None, f"None em .controls[{idx}] de {caminho_atual}"
            exp_f = getattr(filho, "expand", None)
            exp_ativo = (isinstance(exp_f, bool) and exp_f) or (isinstance(exp_f, (int, float)) and not isinstance(exp_f, bool))
            if eh_wrap and exp_ativo:
                raise AssertionError(f"expand em wrap=True proibido em {caminho_atual}[{idx}]")
            if tem_scroll and exp_ativo:
                raise AssertionError(f"expand em scroll ativo proibido em {caminho_atual}[{idx}]")
            if eh_stack and exp_ativo:
                raise AssertionError(f"expand em Stack proibido em {caminho_atual}[{idx}]")
            _auditar_arvore_anti_gray_box(filho, f"{caminho_atual}[{idx}]")

    for attr in ("content", "bottom_appbar", "floating_action_button"):
        sub = getattr(root, attr, None)
        if isinstance(sub, ft.Control):
            _auditar_arvore_anti_gray_box(sub, f"{caminho_atual}.{attr}")


def _dataset_mock():
    contas = [
        {"id": "cta-santander", "nome": "Santander", "tipo_conta": "corrente", "saldo_atual": 2500.0},
        {"id": "cta-inter", "nome": "Inter", "tipo_conta": "corrente", "saldo_atual": 900.0},
    ]
    categorias = [
        {"id": "cat-renda", "nome": "Renda", "cor": "#10B981"},
        {"id": "cat-alim", "nome": "Alimentação", "cor": "#F59E0B"},
        {"id": "cat-moradia", "nome": "Moradia", "cor": "#38BDF8"},
        {"id": "cat-metas", "nome": "Equipamentos", "cor": "#A855F7"},
    ]
    potes = [
        {"id": "pote-1", "posicao": 1, "nome": "Contas Fixas", "percentual": 50, "cor": "#60A5FA"},
        {"id": "pote-2", "posicao": 2, "nome": "Dia a Dia", "percentual": 15, "cor": "#F472B6"},
        {"id": "pote-3", "posicao": 3, "nome": "Metas", "percentual": 10, "cor": "#C084FC"},
        {"id": "pote-4", "posicao": 4, "nome": "Prazeres", "percentual": 10, "cor": "#FB923C"},
        {"id": "pote-5", "posicao": 5, "nome": "Evolução", "percentual": 5, "cor": "#FACC15"},
        {"id": "pote-6", "posicao": 6, "nome": "Liberdade", "percentual": 10, "cor": "#818CF8"},
    ]
    hoje = date.today()
    d1 = date(hoje.year, hoje.month, 10).isoformat()
    d2 = date(hoje.year, hoje.month, 12).isoformat()
    lancamentos = [
        {
            "id": "l-rec-1",
            "tipo": "Receita",
            "descricao": "Salário Mensal",
            "valor": 5000.0,
            "data": d1,
            "status": "Pago",
            "conta_id": "cta-santander",
            "conta_nome": "Santander",
            "categoria_id": "cat-renda",
            "categoria_nome": "Renda",
            "subcategoria_nome": "Salário",
        },
        {
            "id": "l-desp-1",
            "tipo": "Despesa",
            "descricao": "Supermercado Assaí",
            "valor": 450.0,
            "data": d2,
            "status": "Pago",
            "conta_id": "cta-santander",
            "conta_nome": "Santander",
            "categoria_id": "cat-alim",
            "categoria_nome": "Alimentação",
            "subcategoria_nome": "Mercado",
            "pote_id": "pote-1",
            "pote_posicao": 1,
            "pote_nome": "Contas Fixas",
        },
        {
            "id": "l-desp-pend",
            "tipo": "Despesa",
            "descricao": "Aluguel Apartamento",
            "valor": 1200.0,
            "data": d2,
            "status": "Pendente",
            "conta_id": "cta-inter",
            "conta_nome": "Inter",
            "categoria_id": "cat-moradia",
            "categoria_nome": "Moradia",
            "pote_id": "pote-1",
            "pote_posicao": 1,
            "pote_nome": "Contas Fixas",
        },
        {
            "id": "l-card-meta",
            "tipo": "Despesa",
            "descricao": "Controladora DJ",
            "valor": 350.0,
            "data": d2,
            "data_vencimento": d2,
            "status": "Pendente",
            "cartao_id": "cc-nubank",
            "cartao_nome": "Nubank",
            "fatura_id": "fat-1",
            "parcela_atual": 2,
            "total_parcelas": 10,
            "categoria_id": "cat-metas",
            "categoria_nome": "Equipamentos",
            "pote_id": "pote-3",
            "pote_posicao": 3,
            "pote_nome": "Metas",
        },
        {
            "id": "l-transf-1",
            "tipo": "Transferência",
            "descricao": "Transferência Santander → Inter",
            "valor": 600.0,
            "data": d1,
            "status": "Pago",
            "conta_id": "cta-santander",
            "conta_nome": "Santander",
            "destino_id": "cta-inter",
            "destino_nome": "Inter",
        },
        {
            "id": "l-dembox-1",
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha",
            "forma_movimentacao": "Caixinha",
            "neutro_caixinha": True,
            "caixinha_id": "box-viagem",
            "caixinha_nome": "Viagem",
            "descricao": "Hotel DemBox Viagem",
            "valor": 300.0,
            "data": d2,
            "status": "Pago",
        },
    ]
    cartoes = [
        {"id": "cc-nubank", "nome": "Nubank", "bandeira": "mastercard", "limite_total": 5000.0, "limite_disponivel": 4200.0},
    ]
    faturas = [
        {"id": "fat-1", "cartao_id": "cc-nubank", "valor_total": 350.0, "status": "Aberta"},
    ]
    return contas, categorias, potes, lancamentos, cartoes, faturas


def _patch_shell_basico(monkeypatch):
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)


def _hidratar_view(view: ft.View, contas, categorias, potes, lancamentos, cartoes=None, faturas=None):
    dbg = view._relatorios_debug
    dbg["dados"]["contas"] = list(contas)
    dbg["dados"]["contas_resumo"] = list(contas)
    dbg["dados"]["categorias"] = list(categorias)
    dbg["dados"]["potes"] = list(potes)
    dbg["dados"]["lancamentos_brutos"] = list(lancamentos)
    dbg["dados"]["cartoes"] = list(cartoes or [])
    dbg["dados"]["faturas"] = list(faturas or [])
    dbg["renderizar_tudo"]()


# =============================================================================
# 1. RENDERIZAÇÃO DESKTOP & MOBILE (DARK & LIGHT) + ANTI-GRAY-BOX + HEADER
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("width", [1280, 390])
def test_relatorios_auditoria_desktop_mobile_dark_light_anti_gray_box(monkeypatch, is_dark, width):
    _patch_shell_basico(monkeypatch)
    contas, cats, potes, lancs, cartoes, faturas = _dataset_mock()
    page = _FakePage(width=width, height=844 if width < 768 else 800, is_dark=is_dark)

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar_view(view, contas, cats, potes, lancs, cartoes, faturas)

    _auditar_arvore_anti_gray_box(view, f"relatorios_w{width}_dark{is_dark}")

    textos = " | ".join(_extrair_textos(view))
    assert "Extrato Detalhado" in textos
    if width >= 1024:
        assert "Lançamentos Filtrados" in textos
        assert "Total Entradas" in textos
        assert "Total Saídas" in textos
        assert "Saldo do Recorte" in textos
    else:
        assert "Entradas" in textos
        assert "Saídas" in textos
        assert "Líquido" in textos
        assert "lançamentos encontrados no período" in textos

    # Blocos legados removidos da UI de Relatórios
    for legado in (
        "Relatórios Especializados",
        "Despesas por Categoria",
        "6 Potes Financeiros",
        "Balanço dos Últimos 6 Meses",
        "Empréstimos & Reembolsos",
        "Taxa de Poupança",
    ):
        assert legado not in textos

    # Header global oculta < Mês Ano > em /relatorios e preserva demais controles
    if width >= 1024:
        assert _encontrar_por_data(view, "desktop_seletor_mes") is None
        greeting = _encontrar_por_data(view, "desktop_topbar_greeting")
        subtitulo = _encontrar_por_data(view, "desktop_topbar_subtitle")
        assert greeting is not None and greeting.value == "Relatórios & Auditoria"
        assert subtitulo is not None and subtitulo.value == "Filtros avançados, extratos detalhados e auditoria"
        # Atualizar período externo não sobrescreve subtítulo fixo
        page._shell_atualizar_periodo()
        assert subtitulo.value == "Filtros avançados, extratos detalhados e auditoria"
        # Demais controles do topo seguem intactos
        assert _encontrar_por_data(view, "desktop_btn_privacidade") is not None
        assert _encontrar_por_data(view, "desktop_btn_tema") is not None
        assert _encontrar_por_data(view, "desktop_btn_sininho") is not None
        assert _encontrar_por_data(view, "desktop_btn_mic") is not None
        assert _encontrar_por_data(view, "desktop_btn_novo") is not None
    else:
        assert _encontrar_por_data(view, "topbar_seletor_mes_mobile") is None
        assert _encontrar_por_data(view, "topbar_btn_mic") is None
        assert _encontrar_por_data(view, "mobile_topbar_logo") is not None
        assert _encontrar_por_data(view, "mobile_btn_privacidade") is not None
        assert _encontrar_por_data(view, "mobile_btn_tema") is not None
        assert _encontrar_por_data(view, "topbar_btn_sininho") is not None
        assert _encontrar_por_data(view, "relatorios_btn_periodo") is not None
        assert _encontrar_por_data(view, "relatorios_mobile_btn_exportar") is not None
        assert _encontrar_por_data(view, "relatorios_mobile_btn_filtros") is not None


def test_shell_mantem_seletor_periodo_em_outras_rotas(monkeypatch):
    _patch_shell_basico(monkeypatch)
    page = _FakePage(width=1280, height=800, is_dark=True)
    view_dash = shell_view.criar_shell(page, rota_ativa="/dashboard", conteudo=ft.Text("Home"))
    assert _encontrar_por_data(view_dash, "desktop_seletor_mes") is not None
    assert shell_view.resolver_titulo_topbar_desktop("/relatorios", nome_curto="Denilson") == "Relatórios & Auditoria"


def test_backend_compartilhado_permanece_intacto():
    import services.supabase_client as db

    assert callable(getattr(db, "obter_resumo_potes", None))
    assert callable(getattr(db, "obter_balanco_6_meses", None))
    assert callable(getattr(db, "obter_resumo_emprestimos_relatorio", None))
    assert callable(getattr(db, "obter_despesas_por_categoria", None))


@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("saldo", [-500.0, 0.0, 1250.0])
def test_metric_cards_strip_estados_extremos_dark_light(is_dark, saldo):
    paleta = obter_paleta_relatorios(is_dark)
    strip = construir_metric_cards_strip(
        paleta,
        metricas={"quantidade": 3, "total_entradas": 1500.0, "total_saidas": 1500.0 - saldo, "saldo_recorte": saldo},
        preset_ativo=None,
        privacidade=False,
        mobile=False,
        on_click_entradas=lambda: None,
        on_click_saidas=lambda: None,
    )
    _auditar_arvore_anti_gray_box(strip, f"metrics_dark{is_dark}_saldo{saldo}")


# =============================================================================
# 2. ROTEADOR `/relatorios?...` (PONTE FASE 2 ANÁLISES) + SUB-ROTAS INTACTAS
# =============================================================================
def test_router_relatorios_com_query_abre_tela_unificada_pre_filtrada(monkeypatch):
    _patch_shell_basico(monkeypatch)
    page = _FakePage(width=1280, height=800, is_dark=True)

    cat_uuid = "11111111-1111-1111-1111-111111111111"
    pote_uuid = "22222222-2222-2222-2222-222222222222"
    defn, match = router.resolver_rota(
        f"/relatorios?tipo=Despesa&cat={cat_uuid}&pote={pote_uuid}&status=Pendente&q=mercado",
        logado=True,
    )
    assert defn is not None
    assert defn.template == router.ROTA_RELATORIOS
    view = defn.builder(page, match)
    assert hasattr(view, "_relatorios_debug")
    st = view._relatorios_debug["estado_ref"][0]
    assert st.tipo == "despesa"
    assert st.categoria_id == cat_uuid
    assert st.pote_id == pote_uuid
    assert st.status == "pendente"
    assert st.busca_texto == "mercado"

    # Sub-rotas dedicadas seguem preservadas
    for sub_rota, tpl_esperado in [
        ("/relatorios/lancamentos", router.ROTA_RELATORIO_LANCAMENTOS),
        ("/contas/cta-1", router.ROTA_CONTA_DETALHE),
        ("/cartoes/cc-1", router.ROTA_CARTAO_DETALHE),
        ("/relatorios/categoria/cat-1", router.ROTA_RELATORIO_CATEGORIA),
        ("/relatorios/regra/essencial", router.ROTA_RELATORIO_REGRA),
        ("/relatorios/fluxo", router.ROTA_RELATORIO_FLUXO),
    ]:
        d_sub, _ = router.resolver_rota(sub_rota, logado=True)
        assert d_sub is not None and d_sub.template == tpl_esperado


# =============================================================================
# 3. INTERAÇÕES: BANCOS, PRESETS 1-CLIQUE, BUSCA, SWITCH INTERNOS, VISÕES
# =============================================================================
def test_fluxos_interativos_bancos_presets_busca_e_internos(monkeypatch):
    _patch_shell_basico(monkeypatch)
    contas, cats, potes, lancs, cartoes, faturas = _dataset_mock()
    page = _FakePage(width=1280, height=800, is_dark=True)

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar_view(view, contas, cats, potes, lancs, cartoes, faturas)

    # Padrão: Transferência e DemBox neutro ocultos -> 4 itens visíveis, 2 pendentes
    txts = " | ".join(_extrair_textos(view))
    assert "Salário Mensal" in txts
    assert "Supermercado Assaí" in txts
    assert "Controladora DJ" in txts
    assert "Transferência Santander" not in txts
    assert "Hotel DemBox Viagem" not in txts

    badge_pend = _encontrar_por_data(view, "relatorios_badge_pendentes")
    assert badge_pend is not None
    assert "2" in _extrair_textos(badge_pend)

    # 1) Clique no banco Santander filtra imediatamente
    chip_sant = _encontrar_por_data(view, "relatorios_chip_banco_cta-santander")
    assert chip_sant is not None
    chip_sant.on_click(None)
    txts_sant = " | ".join(_extrair_textos(view))
    assert "Supermercado Assaí" in txts_sant
    assert "Aluguel Apartamento" not in txts_sant

    # Voltar para Todos
    _encontrar_por_data(view, "relatorios_chip_banco_todos").on_click(None)

    # 2) Preset Só Receitas + toggle-off
    _encontrar_por_data(view, "relatorios_preset_receitas").on_click(None)
    assert view._relatorios_debug["estado_ref"][0].preset_ativo == "receitas"
    txts_rec = " | ".join(_extrair_textos(view))
    assert "Salário Mensal" in txts_rec
    assert "Supermercado Assaí" not in txts_rec
    _encontrar_por_data(view, "relatorios_preset_receitas").on_click(None)
    assert view._relatorios_debug["estado_ref"][0].preset_ativo is None

    # 3) Preset Pendentes
    _encontrar_por_data(view, "relatorios_preset_pendentes").on_click(None)
    txts_p = " | ".join(_extrair_textos(view))
    assert "Aluguel Apartamento" in txts_p
    assert "Controladora DJ" in txts_p
    assert "Salário Mensal" not in txts_p

    # 4) Preset Maiores Gastos -> ordenação por valor_desc (lista plana, sem cabeçalho de dia)
    _encontrar_por_data(view, "relatorios_preset_maiores_gastos").on_click(None)
    assert view._relatorios_debug["estado_ref"][0].ordenacao == "valor_desc"
    assert _encontrar_por_data(view, f"relatorios_grupo_dia_{lancs[1]['data']}") is None
    _encontrar_por_data(view, "relatorios_preset_maiores_gastos").on_click(None)

    # 5) Switch Transferências / DemBoxes ON: exibe itens internos SEM inflar Entradas/Saídas
    sw = _encontrar_por_data(view, "relatorios_switch_internos")
    assert sw is not None
    sw.value = True
    sw.on_change(SimpleNamespace(control=sw))
    txts_int = " | ".join(_extrair_textos(view))
    assert "Transferência Santander" in txts_int
    assert "Hotel DemBox Viagem" in txts_int
    # Total Entradas permanece R$ 5.000,00 (sem inflar pelos R$ 600 da transferência)
    card_ent = _encontrar_por_data(view, "relatorios_metric_entradas")
    assert "+R$ 5.000,00" in " ".join(_extrair_textos(card_ent))

    # 6) Busca instantânea (sem acento)
    busca = _encontrar_por_data(view, "relatorios_busca_input")
    busca.value = "assai"
    busca.on_change(SimpleNamespace(control=busca))
    txts_busca = " | ".join(_extrair_textos(view))
    assert "Supermercado Assaí" in txts_busca
    assert "Aluguel Apartamento" not in txts_busca

    # 7) Troca de visão: Saldo por Banco e Cartões & Parcelas
    _encontrar_por_data(view, "relatorios_btn_limpar").on_click(None)
    _encontrar_por_data(view, "relatorios_view_saldo_por_banco").on_click(None)
    txts_banco = " | ".join(_extrair_textos(view))
    assert "Saldo Inicial" in txts_banco
    assert "Saldo Final" in txts_banco
    _auditar_arvore_anti_gray_box(view, "visao_saldo_por_banco")

    _encontrar_por_data(view, "relatorios_view_cartoes_parcelas").on_click(None)
    txts_cc = " | ".join(_extrair_textos(view))
    assert "Total em Faturas" in txts_cc
    assert "Compras à Vista" in txts_cc
    assert "Compras Parceladas" in txts_cc
    assert "Controladora DJ" in txts_cc
    _auditar_arvore_anti_gray_box(view, "visao_cartoes_parcelas")


# =============================================================================
# 4. SELEÇÃO EM LOTE, BARRA FLUTUANTE, GUARDA DE CARTÃO, PRIVACIDADE & MOBILE SHEET
# =============================================================================
def test_selecao_lote_guarda_cartao_e_privacidade(monkeypatch):
    import services.supabase_client as db

    _patch_shell_basico(monkeypatch)
    contas, cats, potes, lancs, cartoes, faturas = _dataset_mock()
    page = _FakePage(width=1280, height=800, is_dark=True)

    chamadas_single = []
    monkeypatch.setattr(db, "atualizar_lancamento", lambda lid, dados: chamadas_single.append((lid, dados)))

    chamadas_lote = []

    async def _fake_lote_pago(ids, novo_status="Pago", lancamentos_contexto=None):
        chamadas_lote.append((list(ids), novo_status))
        return {
            "sucesso": True,
            "novo_status": novo_status,
            "atualizados": 1,
            "ids_atualizados": ["l-desp-pend"],
            "ignorados_cartao": ["l-card-meta"],
            "mensagem": "1 atualizado, 1 ignorado (cartão).",
        }

    monkeypatch.setattr(db, "atualizar_status_lancamentos_lote_async", _fake_lote_pago)

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar_view(view, contas, cats, potes, lancs, cartoes, faturas)

    # Barra flutuante começa oculta
    bulk_host = _encontrar_por_data(view, "relatorios_floating_bulk_host")
    assert bulk_host is not None and bulk_host.visible is False

    # Guarda individual: clicar em status de compra no cartão NÃO chama db.atualizar_lancamento
    btn_st_card = _encontrar_por_data(view, "relatorios_acao_status_l-card-meta")
    assert btn_st_card is not None
    btn_st_card.on_click(None)
    assert chamadas_single == []

    # Seleciona 2 lançamentos (1 normal pendente + 1 cartão pendente) -> barra aparece
    chk1 = _encontrar_por_data(view, "relatorios_chk_item_l-desp-pend")
    chk1.value = True
    chk1.on_change(SimpleNamespace(control=chk1))
    chk2 = _encontrar_por_data(view, "relatorios_chk_item_l-card-meta")
    chk2.value = True
    chk2.on_change(SimpleNamespace(control=chk2))

    assert bulk_host.visible is True
    txts_bulk = " | ".join(_extrair_textos(bulk_host))
    assert "2 selecionado(s)" in txts_bulk
    assert "-R$ 1.550,00" in txts_bulk

    # Modo privacidade mascara métricas e soma da barra flutuante, mantendo contagem inteira
    view._relatorios_debug["ao_mudar_privacidade"](True)
    card_qtd = _encontrar_por_data(view, "relatorios_metric_qtd")
    card_ent = _encontrar_por_data(view, "relatorios_metric_entradas")
    assert "4" in _extrair_textos(card_qtd)
    assert "R$ ••••" in " ".join(_extrair_textos(card_ent))
    assert "R$ ••••" in " ".join(_extrair_textos(bulk_host))
    view._relatorios_debug["ao_mudar_privacidade"](False)

    # Executar Marcar como Pago em lote
    asyncio.run(view._relatorios_debug["marcar_pago_lote_async"]())
    assert len(chamadas_lote) == 1
    assert bulk_host.visible is False

    # Seleciona novamente e fecha via botão X
    chk1 = _encontrar_por_data(view, "relatorios_chk_item_l-desp-pend")
    chk1.value = True
    chk1.on_change(SimpleNamespace(control=chk1))
    assert bulk_host.visible is True
    _encontrar_por_data(view, "relatorios_bulk_btn_fechar").on_click(None)
    assert bulk_host.visible is False


def test_mobile_bottom_sheet_e_exportacao_csv_pdf(monkeypatch, tmp_path):
    _patch_shell_basico(monkeypatch)
    contas, cats, potes, lancs, cartoes, faturas = _dataset_mock()
    # Modo Desktop (web=False) para validar fallback local salvar_arquivo_exportacao
    page = _FakePage(width=390, height=844, is_dark=False, web=False)

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar_view(view, contas, cats, potes, lancs, cartoes, faturas)

    # Abre BottomSheet mobile de filtros avançados
    btn_funil = _encontrar_por_data(view, "relatorios_mobile_btn_filtros")
    assert btn_funil is not None
    btn_funil.on_click(None)
    assert len(page.dialogs_opened) == 1
    sheet = page.dialogs_opened[-1]
    assert isinstance(sheet, ft.BottomSheet)
    _auditar_arvore_anti_gray_box(sheet.content, "mobile_bottom_sheet_filtros")

    # Exportação CSV e PDF (fallback salvar_arquivo_exportacao)
    salvos = []
    monkeypatch.setattr(
        hub_view,
        "salvar_arquivo_exportacao",
        lambda conteudo, nome: (salvos.append((nome, conteudo)), str(tmp_path / nome))[1],
    )
    asyncio.run(view._relatorios_debug["exportar_async"]("csv"))
    asyncio.run(view._relatorios_debug["exportar_async"]("pdf"))

    assert len(salvos) == 2
    assert salvos[0][0].endswith(".csv")
    assert salvos[0][1].startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
    assert salvos[1][0].endswith(".pdf")
    assert salvos[1][1].startswith(b"%PDF-1.4")


def test_relatorio_filtro_inicial_preservado_com_limpar(monkeypatch):
    _patch_shell_basico(monkeypatch)
    page = _FakePage(width=1280, height=800, is_dark=True)
    rv.salvar_filtro_inicial_relatorio(
        page,
        tipo="despesa",
        categoria="Alimentação",
        categoria_id="cat-alim",
        mes=10,
        ano=2026,
        label="Alimentação · Out/26",
    )
    view = rv.criar_view_relatorios(page)
    assert page.session.get(rv.SESSION_KEY_FILTRO_RELATORIO) is None
    assert view.filtro_inicial_ativo is not None
    txts = " | ".join(_extrair_textos(view))
    assert "Filtro: Alimentação · Out/26" in txts
    assert "01/10/2026" in txts
    assert "× Limpar" in txts

    btn_limpar = _encontrar_por_data(view, "relatorios_btn_limpar_filtro_inicial")
    assert btn_limpar is not None
    btn_limpar.on_click(None)
    assert view.filtro_inicial_ativo is None


def test_bulk_alterar_pote_modal_e_aplicacao_lote(monkeypatch):
    """Regressão Fix #1: clicar em Alterar Pote abre modal sem NameError e aplica em lote."""
    import services.supabase_client as db

    _patch_shell_basico(monkeypatch)
    contas, cats, potes, lancs, cartoes, faturas = _dataset_mock()
    page = _FakePage(width=1280, height=800, is_dark=True)

    tarefas_agendadas = []
    page.run_task = lambda fn, *args, **kwargs: tarefas_agendadas.append((fn, args))

    chamadas_pote = []

    async def _fake_pote_lote(ids, pote_id, potes=None):
        chamadas_pote.append((list(ids), pote_id))
        return {"sucesso": True, "pote_id": pote_id, "regra": "Investimento", "atualizados": len(ids)}

    monkeypatch.setattr(db, "atualizar_pote_lancamentos_lote_async", _fake_pote_lote)

    view = hub_view.criar_view_hub_relatorios(page)
    _hidratar_view(view, contas, cats, potes, lancs, cartoes, faturas)

    chk = _encontrar_por_data(view, "relatorios_chk_item_l-desp-1")
    chk.value = True
    chk.on_change(SimpleNamespace(control=chk))

    btn_pote = _encontrar_por_data(view, "relatorios_bulk_btn_pote")
    assert btn_pote is not None
    btn_pote.on_click(None)

    assert len(page.dialogs_opened) == 1
    dlg = page.dialogs_opened[-1]
    assert isinstance(dlg, ft.AlertDialog)
    _auditar_arvore_anti_gray_box(dlg.content, "modal_alterar_pote_lote")

    opcao_metas = _encontrar_por_data(dlg.content, "relatorios_modal_pote_pote-3")
    assert opcao_metas is not None
    tarefas_agendadas.clear()
    opcao_metas.on_click(None)
    assert len(tarefas_agendadas) == 1
    fn_coro, coro_args = tarefas_agendadas[0]
    asyncio.run(fn_coro(*coro_args))

    assert chamadas_pote == [(["l-desp-1"], "pote-3")]
    assert _encontrar_por_data(view, "relatorios_floating_bulk_host").visible is False


def test_saldo_por_banco_consome_dict_rpc_e_cartoes_filtra_faturas_por_cartao(monkeypatch):
    """Regressão Fix #2 (dict RPC em Saldo por Banco) e Fix #3 (faturas filtradas por cartão)."""
    import services.supabase_client as db

    _patch_shell_basico(monkeypatch)
    contas, cats, potes, lancs, cartoes, faturas = _dataset_mock()
    page = _FakePage(width=1280, height=800, is_dark=True)

    async def _fake_contas_resumo(d_ini, d_fim):
        return {
            "saldo_total_atual": 4100.0,
            "contas": [
                {"id": "cta-rpc-1", "nome": "BTG Pactual", "tipo_conta": "corrente", "saldo_atual": 4100.0},
            ],
        }

    async def _fake_relatorio_conta(conta_id, d_ini, d_fim):
        return {
            "kpis": {
                "saldo_inicial_periodo": 3000.0,
                "entradas": 1500.0,
                "saidas": 400.0,
                "transferencias_recebidas": 0.0,
                "transferencias_enviadas": 0.0,
                "saldo_final_periodo": 4100.0,
            },
            "lancamentos": [],
        }

    monkeypatch.setattr(db, "obter_lista_contas_resumo_async", _fake_contas_resumo)
    monkeypatch.setattr(db, "obter_relatorio_conta_async", _fake_relatorio_conta)

    view = hub_view.criar_view_hub_relatorios(page)
    cartoes_multi = [
        {"id": "cc-nubank", "nome": "Nubank", "bandeira": "mastercard", "limite_total": 5000.0, "limite_disponivel": 4650.0},
        {"id": "cc-inter", "nome": "Inter Black", "bandeira": "mastercard", "limite_total": 8000.0, "limite_disponivel": 7000.0},
    ]
    faturas_multi = [
        {"id": "fat-1", "cartao_id": "cc-nubank", "valor_total": 350.0, "status": "Aberta"},
        {"id": "fat-2", "cartao_id": "cc-inter", "valor_total": 1000.0, "status": "Aberta"},
    ]
    _hidratar_view(view, contas, cats, potes, lancs, cartoes_multi, faturas_multi)

    # Fix #2: _carregar_visao_banco_async extrai res["contas"] do dict RPC real
    _encontrar_por_data(view, "relatorios_view_saldo_por_banco").on_click(None)
    asyncio.run(view._relatorios_debug["carregar_visao_banco_async"]())
    txts_banco = " | ".join(_extrair_textos(view))
    assert "BTG Pactual" in txts_banco
    assert "R$ 4.100,00" in txts_banco

    # Fix #3: Ao filtrar por cc-nubank em Cartões & Parcelas, Total em Faturas reflete R$ 350,00 (não R$ 1.350,00)
    _encontrar_por_data(view, "relatorios_view_cartoes_parcelas").on_click(None)
    txts_todos_cc = " | ".join(_extrair_textos(view))
    assert "R$ 1.350,00" in txts_todos_cc

    card_nubank = _encontrar_por_data(view, "relatorios_cartao_card_cc-nubank")
    assert card_nubank is not None
    card_nubank.on_click(None)
    txts_nubank = " | ".join(_extrair_textos(view))
    assert "R$ 350,00" in txts_nubank
    assert "R$ 1.350,00" not in txts_nubank
    # Ambos os cartões continuam selecionáveis
    assert _encontrar_por_data(view, "relatorios_cartao_card_cc-inter") is not None

