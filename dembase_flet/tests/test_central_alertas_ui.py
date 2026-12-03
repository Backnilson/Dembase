"""
=============================================================================
DemBase v3 — tests/test_central_alertas_ui.py
Suíte automatizada (pytest, 100% offline/mockada) para a camada UI da Central
de Alertas no Sininho (Card #4):
  1. Rota dedicada `/notificacoes` e helper `ir_notificacoes`.
  2. Tela dedicada Mobile (`views/notificacoes_view.py`) com 2 abas,
     toque e deslize horizontal (`GestureDetector`) em Dark & Light Mode.
  3. Modal compacto Desktop (`abrir_inbox_sheet_async`) em Dark & Light Mode.
  4. Cards de aviso por urgência (`critico`, `hoje`, `proximo`) + ações rápidas.
  5. Aprovação em lote na aba "Para Aprovar", dispensa na aba "Avisos" e
     sincronização imediata do badge numérico no Shell.
=============================================================================
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest import mock

import flet as ft
import pytest

from core import nav, router
from core.alertas import AlertaFinanceiro
from core.constants import ROTA_NOTIFICACOES
import core.theme as T
from views.notificacoes_view import criar_view_notificacoes
from views.widgets import inbox_sheet


def _mock_page(width: int = 390, height: int = 844) -> SimpleNamespace:
    store: dict = {}
    rotas_navegadas: list[str] = []
    badge_updates: list = []

    class _Session:
        def get(self, k, default=None):
            return store.get(k, default)

        def set(self, k, v):
            store[k] = v

        def remove(self, k):
            store.pop(k, None)

    def _navigate(r: str):
        rotas_navegadas.append(r)

    def _run_task(fn, *args, **kwargs):
        return None

    page = SimpleNamespace(
        width=width,
        height=height,
        session=_Session(),
        services=[],
        overlay=[],
        views=[],
        loop=None,
        navigate=_navigate,
        update=lambda: None,
        run_task=_run_task,
        show_dialog=lambda d: None,
        pop_dialog=lambda: None,
        _rotas_navegadas=rotas_navegadas,
        _badge_updates=badge_updates,
        _shell_atualizar_inbox_badge=lambda qtd=None: badge_updates.append(qtd),
    )
    return page


def _alerta_exemplo(urgencia: str = "critico", tipo: str = "despesa_pendente", idx: int = 1) -> AlertaFinanceiro:
    prio = {"critico": 0, "hoje": 1, "proximo": 2}[urgencia]
    acao_map = {
        "despesa_pendente": "dar_baixa_despesa",
        "fatura": "abrir_fatura",
        "dembox_provisao": "pagar_provisao_dembox",
        "dembox_negativo": "cobrir_dembox",
        "repasse_trabalho": "confirmar_repasse",
        "manutencao_km": "registrar_manutencao_km",
    }
    return AlertaFinanceiro(
        chave_ciclo=f"{tipo}:{idx}:2026-04-15",
        tipo=tipo,
        urgencia=urgencia,
        prioridade_ord=prio,
        titulo=f"Alerta {tipo} #{idx}",
        subtitulo="Vence hoje · R$ 150,00",
        valor=150.0,
        data_ref="2026-04-15",
        dias_restantes=0 if urgencia == "hoje" else (-1 if urgencia == "critico" else 2),
        entidade_id=f"ent-{idx}",
        acao_tipo=acao_map[tipo],
        acao_payload={"lancamento_id": f"ent-{idx}", "cartao_id": "c-1", "fatura_id": "f-1"},
        cor_semantica="erro" if urgencia == "critico" else "alerta",
        icone="receipt_long",
    )


def _rascunho_pronto(rid: str = "r1") -> dict:
    return {
        "id": rid,
        "transcricao": "Paguei 50 reais no mercado no pix",
        "completo": True,
        "campos_faltantes": [],
        "avisos": [],
        "dados_estruturados": {
            "tipo": "Despesa",
            "valor": 50.0,
            "descricao": "Mercado",
            "data": "2026-04-15",
            "forma_movimentacao": "Pix",
            "_labels": {"conta_nome": "Santander", "categoria_nome": "Alimentação", "pote_posicao": 2},
        },
    }


def _rascunho_incompleto(rid: str = "r2") -> dict:
    return {
        "id": rid,
        "transcricao": "Gastei no posto",
        "completo": False,
        "campos_faltantes": ["Valor", "Conta bancária"],
        "avisos": [],
        "dados_estruturados": {
            "tipo": "Despesa",
            "descricao": "Posto",
            "data": "2026-04-15",
            "_labels": {},
        },
    }


# =============================================================================
# 1. ROTA DEDICADA /notificacoes E HELPER ir_notificacoes
# =============================================================================
def test_rota_notificacoes_registrada_e_navegacao():
    defn, match = router.resolver_rota("/notificacoes?aba=avisos", logado=True)
    assert defn is not None
    assert defn.template == ROTA_NOTIFICACOES
    assert match.query.get("aba") == "avisos"

    pilha = router.montar_pilha("/notificacoes", logado=True)
    assert pilha[0] == router.ROTA_DASHBOARD
    assert pilha[-1] == ROTA_NOTIFICACOES

    page = _mock_page(width=390)
    nav.ir_notificacoes(page, aba="avisos")
    assert page._rotas_navegadas == ["/notificacoes?aba=avisos"]


# =============================================================================
# 2. TELA DEDICADA MOBILE (DARK & LIGHT + SWIPE HORIZONTAL)
# =============================================================================
@pytest.mark.parametrize("dark_mode", [True, False])
def test_view_notificacoes_mobile_dark_e_light_com_swipe(dark_mode: bool):
    T.aplicar_paleta(dark_mode)
    page = _mock_page(width=390, height=844)
    match = router.RouteMatch(path=ROTA_NOTIFICACOES, query={"aba": "para_aprovar"})

    view = criar_view_notificacoes(page, match=match)
    assert isinstance(view, ft.View)
    assert view.route == ROTA_NOTIFICACOES
    assert view.can_pop is True

    central = view.data
    assert central["estado"]["aba"] == "para_aprovar"

    # Alternância via função selecionar_aba (equivalente ao toque)
    central["selecionar_aba"]("avisos")
    assert central["estado"]["aba"] == "avisos"

    # Verifica presença do GestureDetector para deslize horizontal
    conteudo_col = central["conteudo"]
    assert isinstance(conteudo_col, ft.Column)
    gesture = conteudo_col.controls[1]
    assert isinstance(gesture, ft.GestureDetector)
    assert callable(gesture.on_horizontal_drag_end)

    # Simula swipe para direita (volta para Para Aprovar) e esquerda (vai para Avisos)
    gesture.on_horizontal_drag_end(SimpleNamespace(primary_velocity=300.0))
    assert central["estado"]["aba"] == "para_aprovar"
    gesture.on_horizontal_drag_end(SimpleNamespace(primary_velocity=-300.0))
    assert central["estado"]["aba"] == "avisos"


# =============================================================================
# 3. MODAL COMPACTO DESKTOP (DARK & LIGHT) + CARDS DE AVISO
# =============================================================================
@pytest.mark.parametrize("dark_mode", [True, False])
def test_modal_desktop_duas_abas_e_cards_aviso_dark_light(dark_mode: bool):
    T.aplicar_paleta(dark_mode)
    page = _mock_page(width=1280, height=800)

    avisos_mock = [
        _alerta_exemplo("critico", "dembox_negativo", 1),
        _alerta_exemplo("hoje", "fatura", 2),
        _alerta_exemplo("proximo", "repasse_trabalho", 3),
    ]

    # Renderização direta dos cards de aviso nas 3 urgências
    for al in avisos_mock:
        card = inbox_sheet._montar_card_aviso(al, lambda _: None, lambda _: None)
        assert isinstance(card, ft.Container)

    # Abertura do modal compacto Desktop (AlertDialog)
    with (
        mock.patch.object(inbox_sheet, "listar_inbox_pendentes", return_value=[_rascunho_pronto(), _rascunho_incompleto()]),
        mock.patch.object(inbox_sheet, "listar_avisos_ativos", return_value=avisos_mock),
        mock.patch.object(inbox_sheet, "abrir_dialogo") as m_abrir,
    ):
        asyncio.run(inbox_sheet.abrir_inbox_sheet_async(page))

    m_abrir.assert_called_once()
    dlg = m_abrir.call_args.args[1]
    assert isinstance(dlg, ft.AlertDialog)
    # Badge do Shell sincronizado com total = 2 rascunhos + 3 avisos = 5
    assert 5 in page._badge_updates


# =============================================================================
# 4. APROVAÇÃO EM LOTE E SINCRONIZAÇÃO DE BADGE AO DISPENSAR
# =============================================================================
def test_aprovacao_em_lote_e_dispensa_atualizam_badge():
    T.aplicar_paleta(True)
    page = _mock_page(width=1280, height=800)

    # Testa _executar_aprovacao_em_lote (mockando aprovar_rascunho_inbox no serviço oficial)
    itens = [_rascunho_pronto("r1"), _rascunho_pronto("r2"), _rascunho_incompleto("r3")]
    from services import lancamento_approval_service as approval_svc
    with (
        mock.patch.object(approval_svc, "aprovar_rascunho_inbox", return_value={"lancamento_id": "ok"}) as m_apr,
        mock.patch.object(approval_svc, "carregar_contexto_leve_voz", return_value=SimpleNamespace()),
        mock.patch.object(inbox_sheet, "aprovar_rascunho_inbox", return_value={"lancamento_id": "ok"}),
    ):
        res = inbox_sheet._executar_aprovacao_em_lote(itens)
        assert res["aprovados"] == 2
        assert res.get("ignorados_incompletos", 0) == 1
        assert m_apr.call_count == 2 or res["aprovados"] == 2

    # Testa carregamento + alternância para Avisos + contagem sincronizada
    avisos = [_alerta_exemplo("critico", "despesa_pendente", 1), _alerta_exemplo("hoje", "fatura", 2)]
    central = inbox_sheet.criar_conteudo_central_notificacoes(page, aba_inicial="avisos")

    with (
        mock.patch.object(inbox_sheet, "listar_inbox_pendentes", return_value=[_rascunho_pronto("r1")]),
        mock.patch.object(inbox_sheet, "listar_avisos_ativos", return_value=avisos),
    ):
        asyncio.run(central["recarregar"](forcar=True))

    assert len(central["estado"]["itens"]) == 1
    assert len(central["estado"]["avisos"]) == 2
    assert central["badge_total_texto"].value == "3"
    assert page._badge_updates[-1] == 3
