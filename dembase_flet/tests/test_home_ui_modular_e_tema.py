"""
=============================================================================
Suíte de Testes — UI Fase 1 Mobile (Nova Home Dark + Light, Top Bar 360px,
Drawer via Overlay/Stack, Dados Reais Supabase, 13 Pontos Clicáveis e Motor
Modular de Cards `DASHBOARD_WIDGET_REGISTRY`).
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
import flet as ft
import pytest

from core import theme as T
from core import storage
from views.dashboard_view import (
    calcular_total_faturas_mobile,
    extrair_proximos_vencimentos_mobile,
    montar_estado_home_mobile,
)
from views.widgets.home_mobile_cards import (
    mascarar_valor,
    calcular_percentual_pote,
    extrair_lista_categorias,
    construir_card_hero_e_resumo,
    construir_card_faturas_contas,
    construir_card_seis_potes,
    construir_card_categorias_mes,
    construir_card_foco_dinamico,
    construir_rodape_gerenciar_home,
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
    abrir_gerenciar_home,
)
from views.widgets.mobile_drawer import (
    criar_drawer_mobile_stitch,
    limpar_drawers_mobile_overlay,
)
from views.widgets.seletor_perfil import _formatar_rotulo_mobile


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
    def __init__(self, web: bool = True, width: int = 360, height: int = 800):
        self.web = web
        self.width = width
        self.height = height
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
        self.on_resize = None
        self._dialogs_abertos = []

    def update(self):
        pass

    def show_dialog(self, dlg):
        dlg.open = True
        self._dialogs_abertos.append(dlg)
        if dlg not in self.overlay:
            self.overlay.append(dlg)

    def pop_dialog(self):
        if self._dialogs_abertos:
            dlg = self._dialogs_abertos.pop()
            dlg.open = False
            if dlg in self.overlay:
                self.overlay.remove(dlg)
        elif self.overlay:
            self.overlay.pop()


def _percorrer_controles(ctrl):
    """Itera recursivamente sobre todos os controles Flet na subárvore."""
    if ctrl is None:
        return
    yield ctrl
    for attr in ("content", "title", "leading", "bottom_appbar", "floating_action_button"):
        filho = getattr(ctrl, attr, None)
        if isinstance(filho, ft.Control):
            yield from _percorrer_controles(filho)
    for attr_list in ("controls", "actions"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    yield from _percorrer_controles(c)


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


def _encontrar_por_data(raiz, data_id: str):
    for c in _percorrer_controles(raiz):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _encontrar_clicavel_por_texto(raiz, texto_alvo: str):
    """Encontra o controle mais interno com on_click cujo texto contenha texto_alvo."""
    encontrado = None
    for c in _percorrer_controles(raiz):
        if callable(getattr(c, "on_click", None)):
            txts = " | ".join(_extrair_textos(c))
            if texto_alvo in txts:
                encontrado = c
    return encontrado


def _disparar_click(ctrl, evento=None):
    """Executa on_click (sync ou async) de um controle Flet."""
    handler = getattr(ctrl, "on_click", None)
    assert callable(handler), f"Controle {ctrl!r} não possui handler on_click real!"
    res = handler(evento)
    if asyncio.iscoroutine(res):
        return asyncio.run(res)
    return res


def _payload_realista_nov_2026() -> dict:
    """
    Fixture fiel ao cenário real de produção (Nov 2026: Entradas R$ 7.635, Saídas R$ 7.630),
    reproduzindo exatamente a estrutura e os nomes de chaves retornados pelo Supabase/serviços:
    - `potes` sem `percentual_usado` (chaves reais: `gasto`, `previsto`, `percentual`, `posicao`)
    - `despesas_por_categoria` e `receitas_por_categoria` como dict `{"total", "categorias": [...]}`
    - `r_cart` usando `fatura_valor`, `fatura_pago`, `fatura_status`, `data_vencimento`
    - `pacote_cal` com `dias` como `list[dict]` e `cartoes_faturas` como `list[dict]`
    - `dados_sobra` usando `valor_livre_culpa`, `gasto_investimento`, `teto_investimento`
    - `r_caixinhas` usando `total_saldo`, `total_guardado`, `total_meta`, `total_dividas_meta`, `total_dividas_guardado`
    """
    return {
        "rec": 7635.0,
        "desp": 7630.0,
        "overview": {
            "receitas": 7635.0,
            "despesas": 7630.0,
            "total_faturas": 0.0,  # Simula cenário onde overview zera em mês fechado/chave divergente
        },
        "dados_sobra": {
            "valor_livre_culpa": 1245.50,
            "gasto_investimento": 680.0,
            "teto_investimento": 1527.0,
            "em_deficit": False,
            "deficit": 0.0,
        },
        "r_potes_ui": {
            "renda": 7635.0,
            "potes": [
                {"id": "pote-1", "posicao": 1, "nome": "Contas Fixas", "gasto": 2850.0, "previsto": 3500.0, "percentual": 45.8},
                {"id": "pote-2", "posicao": 2, "nome": "Dia a Dia", "gasto": 1920.0, "previsto": 2000.0, "percentual": 26.2},
                {"id": "pote-3", "posicao": 3, "nome": "Metas", "gasto": 600.0, "previsto": 750.0, "percentual": 9.8},
                {"id": "pote-4", "posicao": 4, "nome": "Prazeres", "gasto": 1150.0, "previsto": 1000.0, "percentual": 13.1},  # 115% excedido
                {"id": "pote-5", "posicao": 5, "nome": "Evolução", "gasto": 430.0, "previsto": 500.0, "percentual": 6.5},
                {"id": "pote-6", "posicao": 6, "nome": "Liberdade", "gasto": 680.0, "previsto": 1527.0, "percentual": 20.0},
            ],
        },
        "ultimo_pacote": {
            "despesas_por_categoria": {
                "total": 7630.0,
                "categorias": [
                    {"categoria_id": "cat-moradia", "categoria": "Moradia", "total": 2400.0},
                    {"categoria_id": "cat-alim", "categoria": "Alimentação", "total": 1850.0},
                    {"categoria_id": "cat-transp", "categoria": "Transporte", "total": 980.0},
                    {"categoria_id": "cat-lazer", "categoria": "Lazer", "total": 610.0},
                ],
            },
            "receitas_por_categoria": {
                "total": 7635.0,
                "categorias": [
                    {"categoria_id": "cat-sal", "categoria": "Salário", "total": 5800.0},
                    {"categoria_id": "cat-freela", "categoria": "Freela & DJ", "total": 1835.0},
                ],
            },
        },
        "r_cart": {
            "cartoes": [
                {
                    "id": "cart-nubank",
                    "fatura_id": "fat-nubank-nov",
                    "nome": "Nubank",
                    "fatura_valor": 1480.0,
                    "fatura_pago": 200.0,
                    "fatura_status": "aberta",
                    "data_vencimento": "2026-11-18",
                    "dia_fechamento": 11,
                    "dia_vencimento": 18,
                },
            ],
        },
        "pacote_cal": {
            "kpis": {"investimentos_mes": 680.0, "despesas_cartao_mes": 1480.0},
            "cartoes_faturas": [
                {
                    "fatura_id": "fat-inter-nov",
                    "cartao_id": "cart-inter",
                    "cartao_nome": "Inter Black",
                    "fatura_mes": 11,
                    "fatura_ano": 2026,
                    "valor_total": 520.0,
                    "valor_pago": 0.0,
                    "status": "fechada",
                    "data_vencimento": "2026-11-25",
                }
            ],
            "dias": [
                {
                    "data": "2026-11-15",
                    "no_periodo_filtro": True,
                    "lancamentos": [
                        {
                            "tipo": "Despesa",
                            "descricao": "Aluguel Apartamento",
                            "valor": 1650.0,
                            "status": "Pendente",
                            "data": "2026-11-15",
                            "pote_posicao": 1,
                            "regra": "Essencial",
                        },
                        {
                            "tipo": "Despesa",
                            "descricao": "Internet Fibra",
                            "valor": 129.90,
                            "status": "Pago",
                            "data": "2026-11-10",
                            "pote_posicao": 1,
                            "regra": "Essencial",
                        },
                    ],
                }
            ],
        },
        "r_caixinhas": {
            "total_saldo": 4850.0,
            "total_guardado": 4850.0,
            "total_meta": 8000.0,
            "total_dividas_meta": 2400.0,
            "total_dividas_guardado": 900.0,
        },
    }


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

    assert T.obter_tema_sessao(page_a) == "dark"
    assert T.obter_tema_sessao(page_b) == "dark"

    asyncio.run(storage.salvar_preferencia_tema(page_a, "light"))
    assert T.obter_tema_sessao(page_a) == "light"
    assert T.obter_tema_sessao(page_b) == "dark"

    tk_a = T.obter_tokens_tema(page_a)
    tk_b = T.obter_tokens_tema(page_b)
    assert tk_a["BG"] == "#F4F6F9"
    assert tk_b["BG"] == "#0B0F17"


# =============================================================================
# 2. REGRESSÃO DE DADOS REAIS (PAYLOAD REAL SUPABASE — NOV 2026)
# =============================================================================
def test_pipeline_dados_reais_nov_2026_sem_zeros_em_potes_categorias_faturas_e_foco():
    """
    Teste de regressão direta para os 4 bugs de produção relatados em Nov 2026:
    1) 6 Potes exibiam 0% (ausência de `percentual_usado`)
    2) Categorias do Mês exibia vazio (RPC retorna dict `{"total", "categorias"}`)
    3) Mini-card Faturas R$ 0 e Faturas & Contas Próximas vazio (`fatura_valor` / `dias` list)
    4) Meta: Guardar 20% R$ 0,00 (`valor_livre_culpa`, `gasto_investimento`, `total_saldo`)
    """
    fx = _payload_realista_nov_2026()
    cliques_venc: list[str] = []

    estado = montar_estado_home_mobile(
        rec=fx["rec"],
        desp=fx["desp"],
        overview=fx["overview"],
        dados_sobra=fx["dados_sobra"],
        r_potes_ui=fx["r_potes_ui"],
        ultimo_pacote=fx["ultimo_pacote"],
        r_cart=fx["r_cart"],
        pacote_cal=fx["pacote_cal"],
        r_caixinhas=fx["r_caixinhas"],
        mes=11,
        ano=2026,
        data_ini="2026-11-01",
        data_fim="2026-11-30",
        on_tap_fatura=lambda cid: cliques_venc.append(f"fatura:{cid}"),
        on_tap_conta=lambda _: cliques_venc.append("conta"),
    )

    # Hero e mini-cards
    assert estado["carregando"] is False
    assert estado["livre_gastar"] == 1245.50
    assert estado["receitas"] == 7635.0
    assert estado["despesas"] == 7630.0
    # Faturas: Nubank aberto (1480 - 200 = 1280) + Inter fechado (520) = 1800
    assert estado["faturas"] == 1800.0

    # 1) Seus 6 Potes > 0% em todos os 6 potes
    assert len(estado["potes"]) == 6
    assert all(p["percentual_usado"] > 0 for p in estado["potes"])
    assert calcular_percentual_pote(fx["r_potes_ui"]["potes"][0]) == 81.4  # 2850 / 3500
    assert calcular_percentual_pote(fx["r_potes_ui"]["potes"][3]) == 115.0  # Prazeres excedido

    tk = T.obter_tokens_tema("dark")
    card_potes = construir_card_seis_potes(estado, tk)
    txt_potes = " | ".join(_extrair_textos(card_potes))
    for esperado in ("Contas Fixas", "81%", "Dia a Dia", "96%", "Prazeres", "115%", "Metas", "80%", "Liberdade", "44%", "Evolução", "86%"):
        assert esperado in txt_potes, f"Ausente em 6 Potes: {esperado} -> {txt_potes}"
    # Ordem oficial 2x3 do Stitch
    posicoes_txt = [txt_potes.index(n) for n in ("Contas Fixas", "Dia a Dia", "Prazeres", "Metas", "Liberdade", "Evolução")]
    assert posicoes_txt == sorted(posicoes_txt), f"Ordem 2x3 incorreta dos potes: {txt_potes}"

    # 2) Categorias do Mês: Despesas e Receitas reais (não estado vazio!)
    assert len(estado["despesas_por_categoria"]) == 4
    assert len(estado["receitas_por_categoria"]) == 2
    assert extrair_lista_categorias(fx["ultimo_pacote"]["despesas_por_categoria"])[0]["categoria"] == "Moradia"

    card_cat_desp = construir_card_categorias_mes({**estado, "categorias_aba": "despesas"}, tk)
    txt_cat_desp = " | ".join(_extrair_textos(card_cat_desp))
    assert "Sem despesas categorizadas" not in txt_cat_desp
    for nome_c in ("Moradia", "R$ 2.400", "Alimentação", "R$ 1.850", "Transporte", "R$ 980"):
        assert nome_c in txt_cat_desp
    assert "Lazer" not in txt_cat_desp  # Top 3

    # Verifica contraste branco #FFFFFF na pílula ativa Despesas
    pilula_desp = next(
        c for c in _percorrer_controles(card_cat_desp)
        if isinstance(c, ft.Text) and c.value == "Despesas"
    )
    assert pilula_desp.color == "#FFFFFF"

    card_cat_rec = construir_card_categorias_mes({**estado, "categorias_aba": "receitas"}, tk)
    txt_cat_rec = " | ".join(_extrair_textos(card_cat_rec))
    assert "Sem receitas categorizadas" not in txt_cat_rec
    assert "Salário" in txt_cat_rec and "R$ 5.800" in txt_cat_rec
    assert "Freela & DJ" in txt_cat_rec and "R$ 1.835" in txt_cat_rec

    # 3) Faturas & Contas Próximas: itens reais (1 fatura + 1 conta pendente)
    assert len(estado["proximos_vencimentos"]) == 2
    assert estado["proximos_vencimentos"][0]["tipo"] == "fatura"
    assert estado["proximos_vencimentos"][1]["tipo"] == "conta"
    card_venc = construir_card_faturas_contas(estado, tk)
    txt_venc = " | ".join(_extrair_textos(card_venc))
    assert "Tudo em dia!" not in txt_venc
    assert "Cartão Nubank" in txt_venc
    assert "Aluguel Apartamento" in txt_venc
    assert "1.280,00" in txt_venc
    assert "1.650,00" in txt_venc

    # 4) Card de Foco Dinâmico: Meta Guardar 20% + DemBoxes + Plano de Dívidas reais
    assert estado["meta_guardar_atual"] == 680.0
    assert estado["meta_guardar_alvo"] == 1527.0
    assert estado["demboxes_total"] == 4850.0
    assert estado["demboxes_meta"] == 8000.0
    assert estado["dividas_total"] == 2400.0
    assert estado["dividas_pago"] == 900.0

    card_f0 = construir_card_foco_dinamico({**estado, "foco_indice": 0}, tk)
    txt_f0 = " | ".join(_extrair_textos(card_f0))
    assert "R$ 680,00 guardados de R$ 1.527,00 no mês" in txt_f0
    assert "R$ 0,00 guardados" not in txt_f0

    card_f1 = construir_card_foco_dinamico({**estado, "foco_indice": 1}, tk)
    txt_f1 = " | ".join(_extrair_textos(card_f1))
    assert "DemBoxes / Investimentos" in txt_f1
    assert "4.850,00" in txt_f1

    card_f2 = construir_card_foco_dinamico({**estado, "foco_indice": 2}, tk)
    txt_f2 = " | ".join(_extrair_textos(card_f2))
    assert "Plano de Dívidas" in txt_f2
    assert "R$ 900,00 quitados de R$ 2.400,00" in txt_f2


def test_faturas_mes_fechado_pago_nao_zera_mini_card_nem_proximos():
    """Em mês já fechado/pago (ex: Nov 2026 com faturas pagas), mini-card e card ainda exibem dados reais."""
    r_cart_pago = {
        "cartoes": [
            {
                "id": "cart-1",
                "fatura_id": "fat-1",
                "nome": "XP Visa",
                "fatura_valor": 934.0,
                "fatura_pago": 934.0,
                "fatura_status": "paga",
                "data_vencimento": "2026-11-10",
            }
        ]
    }
    total = calcular_total_faturas_mobile(
        overview={"total_faturas": 0.0},
        r_cart_data=r_cart_pago,
        pacote_cal_data=None,
        mes=11,
        ano=2026,
    )
    assert total == 934.0

    proximos = extrair_proximos_vencimentos_mobile(
        r_cart_pago, None, mes=11, ano=2026
    )
    assert len(proximos) == 1
    assert proximos[0]["valor"] == 934.0
    assert "Fatura paga" in proximos[0]["prazo"]


# =============================================================================
# 3. MODO PRIVACIDADE (OLHINHO) E LOADING SEM FLASH DE R$ 0,00
# =============================================================================
def test_modo_privacidade_mascara_sem_alterar_dados_reais():
    page_a = _FakePage(web=True)
    page_b = _FakePage(web=True)

    assert storage.obter_modo_privacidade(page_a) is False
    assert storage.alternar_modo_privacidade(page_a) is True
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
    assert ctx["livre_gastar"] == 1240.50
    assert ctx["receitas"] == 7206.00


def test_loading_hero_nunca_exibe_zero_reais():
    ctx = {"carregando": True, "livre_gastar": 0.0, "receitas": 0.0, "despesas": 0.0, "faturas": 0.0}
    card = construir_card_hero_e_resumo(ctx, T.obter_tokens_tema("dark"))
    textos = " | ".join(_extrair_textos(card))
    assert "Carregando..." in textos
    assert "R$ 0,00" not in textos


# =============================================================================
# 4. TOP BAR MOBILE 360px (5 CONTROLES SEM OVERFLOW) E DESKTOP INTACTO
# =============================================================================
def test_topbar_mobile_360px_exatamente_5_controles_sem_todos_sem_seta_orfa_e_desktop_intacto(monkeypatch):
    from views import shell_view
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson Silva"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)

    # --- MOBILE 360px ---
    page_m = _FakePage(web=True, width=360, height=780)
    view_m = shell_view.criar_shell(
        page_m,
        rota_ativa="/dashboard",
        conteudo=ft.Text("Conteudo Home"),
    )

    top_bar = _encontrar_por_data(view_m, "topbar_mobile")
    assert top_bar is not None, "Top Bar Mobile (`topbar_mobile`) não encontrada!"

    btn_menu = _encontrar_por_data(top_bar, "topbar_btn_menu")
    btn_perfil = _encontrar_por_data(top_bar, "topbar_seletor_perfil_mobile")
    btn_mes = _encontrar_por_data(top_bar, "topbar_seletor_mes_mobile")
    btn_mic = _encontrar_por_data(top_bar, "topbar_btn_mic")
    btn_sininho = _encontrar_por_data(top_bar, "topbar_btn_sininho")

    assert all(c is not None for c in (btn_menu, btn_perfil, btn_mes, btn_mic, btn_sininho)), (
        "Top Bar Mobile precisa conter exatamente os 5 controles obrigatórios!"
    )
    assert (btn_menu.width, btn_menu.height) == (36, 36)
    assert (btn_mic.width, btn_mic.height) == (36, 36)
    assert (btn_sininho.width, btn_sininho.height) == (36, 36)

    # Perfil compacto: sem "(Todos)" e sem ícone HOME_ROUNDED
    txt_perfil = " ".join(_extrair_textos(btn_perfil))
    assert "(Todos)" not in txt_perfil
    assert "Casa" in txt_perfil
    icones_perfil = [c.icon for c in _percorrer_controles(btn_perfil) if isinstance(c, ft.Icon)]
    assert ft.Icons.HOME_ROUNDED not in icones_perfil

    # Formatação mobile para nomes variados
    assert _formatar_rotulo_mobile({"eh_casa": True, "nome": "Casa (Todos)"}) == "Casa"
    assert _formatar_rotulo_mobile({"eh_trabalho": True, "trabalho_nome": "Denilson · Motoboy"}) == "Motoboy"
    assert _formatar_rotulo_mobile({"eh_casa": False, "nome": "Erika Cristina"}) == "Erika"

    # Seletor de mês compacto: sem setas < > órfãs e sem ícone de calendário interno
    icones_topbar = [
        getattr(c, "icon", None)
        for c in _percorrer_controles(top_bar)
        if isinstance(c, (ft.Icon, ft.IconButton))
    ]
    assert ft.Icons.CHEVRON_LEFT_ROUNDED not in icones_topbar
    assert ft.Icons.CHEVRON_RIGHT_ROUNDED not in icones_topbar
    assert ft.Icons.CALENDAR_TODAY_ROUNDED not in icones_topbar

    # Drawer via overlay (view.drawer = None, instancia em view._dembase_mobile_drawer)
    assert view_m.drawer is None
    assert hasattr(view_m, "_dembase_mobile_drawer")
    assert isinstance(view_m._dembase_mobile_drawer, ft.Stack)

    # Bottom Bar 4 abas + FAB + spacer inferior de 96px no area_conteudo
    for tab_id in ("bottom_tab_início", "bottom_tab_cartões", "bottom_tab_calendário", "bottom_tab_relatórios"):
        assert _encontrar_por_data(view_m, tab_id) is not None
    assert _encontrar_por_data(view_m, "bottom_fab_novo_lancamento") is not None
    assert any(isinstance(c, ft.Container) and c.height == 96 for c in _percorrer_controles(view_m))

    # --- DESKTOP 1280px INTACTO ---
    page_d = _FakePage(web=True, width=1280, height=800)
    view_d = shell_view.criar_shell(
        page_d,
        rota_ativa="/dashboard",
        conteudo=ft.Text("Conteudo Desktop"),
    )
    assert _encontrar_por_data(view_d, "topbar_mobile") is None
    assert view_d.bottom_appbar is None
    assert view_d.floating_action_button is None
    assert "DemBase" in " | ".join(_extrair_textos(view_d))


# =============================================================================
# 5. DRAWER CUSTOMIZADO VIA OVERLAY/STACK — ABRIR, FECHAR, DARK/LIGHT E ITENS
# =============================================================================
def test_drawer_mobile_overlay_abrir_fechar_dark_light_e_todos_os_itens():
    page = _FakePage(web=True, width=360, height=800)
    eventos: list[str] = []

    async def _toggle_tema():
        atual = T.obter_tema_sessao(page)
        novo = "light" if atual == "dark" else "dark"
        await storage.salvar_preferencia_tema(page, novo)
        eventos.append(f"tema:{novo}")

    async def _logout():
        eventos.append("logout")

    drawer = criar_drawer_mobile_stitch(
        page=page,
        nome_usuario="Denilson",
        subtitulo_perfil="Perfil: Casa (Todos)",
        on_toggle_tema=_toggle_tema,
        on_navegar_rota=lambda r: eventos.append(f"rota:{r}"),
        on_abrir_gerenciar_home=lambda: eventos.append("gerenciar"),
        on_logout=_logout,
        tokens=T.obter_tokens_tema("dark"),
    )

    # Estrutura segura para Flet 1.0.1 Web (nunca colapsa para 0x0 no Overlay)
    assert isinstance(drawer, ft.Stack)
    assert (drawer.left, drawer.top, drawer.right, drawer.bottom) == (0, 0, 0, 0)
    assert drawer.fit == ft.StackFit.EXPAND
    assert drawer.visible is False
    assert drawer.aberto is False
    assert callable(drawer.painel.on_click)
    assert getattr(drawer.painel, "_dembase_bypass_guard", False) is True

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

    # 1) Abrir Drawer -> entra em page.overlay e fica visível
    drawer.abrir()
    assert drawer.aberto is True
    assert drawer.visible is True
    assert any(c is drawer for c in page.overlay)

    # 2) Fechar pelo botão X
    _disparar_click(drawer.btn_fechar)
    assert drawer.aberto is False
    assert drawer.visible is False
    assert not any(c is drawer for c in page.overlay)

    # 3) Abrir novamente e fechar clicando no backdrop
    drawer.abrir()
    assert drawer.aberto is True
    _disparar_click(drawer.backdrop)
    assert drawer.aberto is False
    assert not any(c is drawer for c in page.overlay)

    # 4) Troca Dark <-> Light pelo botão Sol/Lua (fecha drawer e alterna tema)
    drawer.abrir()
    _disparar_click(drawer.btn_tema)
    assert drawer.aberto is False
    assert T.obter_tema_sessao(page) == "light"
    assert "tema:light" in eventos

    # 5) Todos os itens de Organização, Sistema e Logout fecham Drawer e executam ação real
    esperados_itens = {
        "contas": "rota:/contas",
        "potes": "rota:/configuracoes?aba=potes",
        "demboxes": "rota:/caixinhas",
        "investimentos": "rota:/investimentos",
        "dividas": "rota:/caixinhas",
        "trabalho": "rota:/trabalho",
        "recursos_home": "gerenciar",
        "categorias": "rota:/configuracoes?aba=categorias",
        "configuracoes": "rota:/configuracoes",
        "logout": "logout",
    }
    for chave, evento_esp in esperados_itens.items():
        drawer.abrir()
        assert drawer.aberto is True
        _disparar_click(drawer.itens_menu[chave])
        assert drawer.aberto is False, f"Item '{chave}' não fechou o Drawer ao clicar!"
        assert evento_esp in eventos, f"Item '{chave}' não disparou '{evento_esp}'!"

    # Limpeza de overlays órfãos
    drawer.abrir()
    assert limpar_drawers_mobile_overlay(page) == 1
    assert not any(getattr(c, "_dembase_mobile_drawer", False) for c in page.overlay)


# =============================================================================
# 6. AUDITORIA EXAUSTIVA DOS 13 PONTOS INTERATIVOS DA HOME MOBILE
# =============================================================================
def test_auditoria_13_pontos_interativos_home_mobile_todos_disparam_handler(monkeypatch):
    """
    Dispara clique em 100% dos 13 pontos clicáveis da Home Mobile (Top Bar +
    Hero + Mini-Cards + Faturas/Contas + 6 Potes + Categorias + Foco + Rodapé
    + Bottom Bar) sem nenhuma exceção.
    """
    from views import shell_view
    import services.supabase_client as db

    monkeypatch.setattr(db, "ler_perfil", lambda: {"nome": "Denilson"})
    monkeypatch.setattr(shell_view, "criar_barra_modo_demo_mobile", lambda *a, **kw: None)
    monkeypatch.setattr(shell_view, "criar_badge_modo_demo_desktop", lambda *a, **kw: None)

    acoes: list[str] = []
    monkeypatch.setattr(shell_view, "ir_voz", lambda _p: acoes.append("mic:/voz"))
    monkeypatch.setattr(shell_view, "abrir_modal_periodo_mobills", lambda **kw: acoes.append("modal:mes"))
    monkeypatch.setattr(shell_view, "navegar", lambda _p, r: acoes.append(f"nav:{r}"))
    monkeypatch.setattr("core.nav.ir_notificacoes", lambda _p: acoes.append("sininho:/notificacoes"))
    monkeypatch.setattr("views.widgets.seletor_perfil.db.listar_membros", lambda: [])

    page = _FakePage(web=True, width=360, height=780)
    fx = _payload_realista_nov_2026()
    estado = montar_estado_home_mobile(
        rec=fx["rec"],
        desp=fx["desp"],
        overview=fx["overview"],
        dados_sobra=fx["dados_sobra"],
        r_potes_ui=fx["r_potes_ui"],
        ultimo_pacote=fx["ultimo_pacote"],
        r_cart=fx["r_cart"],
        pacote_cal=fx["pacote_cal"],
        r_caixinhas=fx["r_caixinhas"],
        mes=11,
        ano=2026,
        on_tap_fatura=lambda cid: acoes.append(f"fatura:{cid}"),
        on_tap_conta=lambda _: acoes.append("conta:/calendario"),
    )
    estado.update({
        "categorias_aba": "despesas",
        "foco_indice": 0,
        "privacidade_oculta": False,
        "on_toggle_privacidade": lambda _: acoes.append("olhinho:toggle"),
        "on_open_manager": lambda _: acoes.append("gerenciar_home:abrir"),
        "on_tap_protegido": lambda _: acoes.append("protegido:/relatorios"),
        "on_tap_entradas": lambda _: acoes.append("mini:entradas"),
        "on_tap_saidas": lambda _: acoes.append("mini:saidas"),
        "on_tap_faturas": lambda _: acoes.append("mini:faturas"),
        "on_ver_faturas_contas": lambda _: acoes.append("faturas_contas:ver_tudo"),
        "on_ver_potes": lambda _: acoes.append("potes:ver_detalhes"),
        "on_tap_pote": lambda pid: acoes.append(f"pote:{pid}"),
        "on_change_categorias_aba": lambda aba: acoes.append(f"cat_aba:{aba}"),
        "on_tap_categoria": lambda c, a: acoes.append(f"cat:{c.get('categoria')}:{a}"),
        "on_ver_relatorios": lambda _: acoes.append("cat:ver_relatorios"),
        "on_toggle_foco": lambda _: acoes.append("foco:alternar"),
        "on_acao_meta_guardar": lambda _: acoes.append("foco:separar_agora"),
        "on_acao_demboxes": lambda _: acoes.append("foco:ver_demboxes"),
        "on_acao_dividas": lambda _: acoes.append("foco:ver_dividas"),
    })

    tk = T.obter_tokens_tema("dark")
    cards = renderizar_widgets_home(obter_config_padrao_widgets(), estado, tk)
    cards.append(construir_rodape_gerenciar_home(estado["on_open_manager"], tk))
    conteudo_home = ft.Column(spacing=12, controls=cards)

    view = shell_view.criar_shell(page, rota_ativa="/dashboard", conteudo=conteudo_home)

    # Ponto 1: Hambúrguer abre Drawer
    _disparar_click(_encontrar_por_data(view, "topbar_btn_menu"))
    assert view._dembase_mobile_drawer.aberto is True
    view._dembase_mobile_drawer.fechar()

    # Ponto 2: Seletor de perfil abre modal de perfis
    _disparar_click(_encontrar_por_data(view, "topbar_seletor_perfil_mobile"))
    assert len(page._dialogs_abertos) == 1
    page.pop_dialog()

    # Ponto 3: Seletor de mês abre modal de período
    _disparar_click(_encontrar_por_data(view, "topbar_seletor_mes_mobile"))
    assert "modal:mes" in acoes

    # Ponto 4: Microfone abre /voz
    _disparar_click(_encontrar_por_data(view, "topbar_btn_mic"))
    assert "mic:/voz" in acoes

    # Ponto 5: Sininho abre /notificacoes
    _disparar_click(_encontrar_por_data(view, "topbar_btn_sininho"))
    assert "sininho:/notificacoes" in acoes

    # Ponto 6: Botão Olhinho (privacidade)
    btn_olho = next(
        c for c in _percorrer_controles(cards[0])
        if isinstance(c, ft.Container) and c.tooltip == "Ocultar ou exibir valores"
    )
    _disparar_click(btn_olho)
    assert "olhinho:toggle" in acoes

    # Ponto 7: Badge "• Modo Essencial"
    _disparar_click(_encontrar_clicavel_por_texto(cards[0], "Modo Essencial"))
    assert "gerenciar_home:abrir" in acoes

    # Ponto 8: Linha "Protegido ›"
    _disparar_click(_encontrar_clicavel_por_texto(cards[0], "Protegido"))
    assert "protegido:/relatorios" in acoes

    # Ponto 9: Mini-cards Entradas / Saídas / Faturas
    _disparar_click(_encontrar_clicavel_por_texto(cards[0], "Entradas"))
    _disparar_click(_encontrar_clicavel_por_texto(cards[0], "Saídas"))
    _disparar_click(_encontrar_clicavel_por_texto(cards[0], "Faturas"))
    assert {"mini:entradas", "mini:saidas", "mini:faturas"}.issubset(set(acoes))

    # Ponto 10: Faturas & Contas Próximas ("Ver tudo ›" + Fatura + Conta)
    _disparar_click(_encontrar_clicavel_por_texto(cards[1], "Ver tudo"))
    _disparar_click(_encontrar_clicavel_por_texto(cards[1], "Cartão Nubank"))
    _disparar_click(_encontrar_clicavel_por_texto(cards[1], "Aluguel Apartamento"))
    assert "faturas_contas:ver_tudo" in acoes
    assert "fatura:cart-nubank" in acoes
    assert "conta:/calendario" in acoes

    # Ponto 11: Seus 6 Potes ("Ver detalhes ›" + célula de pote)
    _disparar_click(_encontrar_clicavel_por_texto(cards[2], "Ver detalhes"))
    _disparar_click(_encontrar_clicavel_por_texto(cards[2], "Contas Fixas"))
    assert "potes:ver_detalhes" in acoes
    assert "pote:pote-1" in acoes

    # Ponto 12: Categorias do Mês (Despesas | Receitas + linha categoria + Ver relatórios ›)
    _disparar_click(_encontrar_clicavel_por_texto(cards[3], "Receitas"))
    _disparar_click(_encontrar_clicavel_por_texto(cards[3], "Despesas"))
    _disparar_click(_encontrar_clicavel_por_texto(cards[3], "Moradia"))
    _disparar_click(_encontrar_clicavel_por_texto(cards[3], "Ver relatórios"))
    assert "cat_aba:receitas" in acoes
    assert "cat_aba:despesas" in acoes
    assert "cat:Moradia:despesas" in acoes
    assert "cat:ver_relatorios" in acoes

    # Ponto 13: Card de Foco Dinâmico (`‹ ›` + CTA "Separar agora") + "Gerenciar tela inicial" + Bottom Bar
    _disparar_click(_encontrar_clicavel_por_texto(cards[4], "‹ ›"))
    _disparar_click(_encontrar_clicavel_por_texto(cards[4], "Separar agora"))
    _disparar_click(_encontrar_clicavel_por_texto(cards[-1], "Gerenciar tela inicial"))
    assert "foco:alternar" in acoes
    assert "foco:separar_agora" in acoes
    assert acoes.count("gerenciar_home:abrir") == 2

    # Bottom Bar 4 abas + FAB possuem handlers reais
    _disparar_click(_encontrar_por_data(view, "bottom_tab_cartões"))
    _disparar_click(_encontrar_por_data(view, "bottom_tab_calendário"))
    _disparar_click(_encontrar_por_data(view, "bottom_tab_relatórios"))
    assert "nav:/cartoes" in acoes
    assert "nav:/calendario" in acoes
    assert "nav:/relatorios" in acoes
    fab = _encontrar_por_data(view, "bottom_fab_novo_lancamento")
    assert callable(fab.on_click)


# =============================================================================
# 7. DASHBOARD_WIDGET_REGISTRY + MODAL GERENCIAR TELA INICIAL (SWITCH, ↑/↓, RESTAURAR)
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

    cfg = alternar_widget_visivel(cfg, "hero_livre_gastar", False)
    assert cfg[0]["enabled"] is True

    cfg = alternar_widget_visivel(cfg, "seis_potes", False)
    assert next(c for c in cfg if c["id"] == "seis_potes")["enabled"] is False

    cfg = mover_widget(cfg, "categorias_mes", -1)
    assert [c["id"] for c in cfg][1:4] == ["faturas_contas", "categorias_mes", "seis_potes"]

    cfg = mover_widget(cfg, "faturas_contas", -1)
    assert cfg[0]["id"] == "hero_livre_gastar"

    page_u1 = _FakePage(web=True)
    page_u2 = _FakePage(web=True)
    salvar_config_widgets_usuario(page_u1, cfg, user_id="user-1")
    cfg_u1 = carregar_config_widgets_usuario(page_u1, user_id="user-1")
    cfg_u2 = carregar_config_widgets_usuario(page_u2, user_id="user-2")
    assert [c["id"] for c in cfg_u1] != [c["id"] for c in cfg_u2]
    assert [c["id"] for c in cfg_u2] == ids_iniciais

    restaurado = restaurar_padrao_widgets(page_u1, user_id="user-1")
    assert [c["id"] for c in restaurado] == ids_iniciais
    assert all(c["enabled"] is True for c in restaurado)


def test_modal_gerenciar_tela_inicial_switch_reordenar_e_restaurar_atualizam_home():
    page = _FakePage(web=True, width=360)
    salvamentos: list[list[dict]] = []

    dlg = abrir_gerenciar_home(page, on_saved=lambda cfg: salvamentos.append(cfg), user_id="u-modal")
    assert dlg in page.overlay

    # Desliga o primeiro switch (faturas_contas)
    switches = [c for c in _percorrer_controles(dlg) if isinstance(c, ft.Switch)]
    assert len(switches) == 4
    switches[0].value = False
    switches[0].on_change(type("_Evt", (), {"control": switches[0]})())

    # Salvar fecha modal e dispara on_saved com faturas_contas desativado
    btn_salvar = _encontrar_clicavel_por_texto(dlg, "Salvar")
    _disparar_click(btn_salvar)
    assert len(salvamentos) == 1
    assert next(c for c in salvamentos[-1] if c["id"] == "faturas_contas")["enabled"] is False

    # Reabre modal e clica em "Restaurar padrão (Modo Essencial)" -> atualiza Home imediatamente
    dlg2 = abrir_gerenciar_home(page, on_saved=lambda cfg: salvamentos.append(cfg), user_id="u-modal")
    btn_restaurar = _encontrar_clicavel_por_texto(dlg2, "Restaurar padrão")
    _disparar_click(btn_restaurar)
    assert len(salvamentos) == 2
    assert all(c["enabled"] is True for c in salvamentos[-1])


# =============================================================================
# 8. ALTERNÂNCIA DESPESAS | RECEITAS, FOCO DINÂMICO E .dockerignore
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


def test_dockerignore_ignora_arquivos_stitch():
    dockerignore = Path(__file__).resolve().parents[2] / ".dockerignore"
    conteudo = dockerignore.read_text(encoding="utf-8")
    assert "dembase_flet/Arquivos/" in conteudo
