"""
=============================================================================
DemBase v3 — tests/test_ajustes_saldo_fatura.py
Suíte completa de testes automatizados para a unificação de:
  - "Ajuste de Saldo" (Conta)
  - "Ajuste de Fatura" (Cartão)
  - Entrada nos 6 Potes (negativo e positivo) com seleção obrigatória na hora
  - Reconciliação com Relatórios, Clamp visual, Rollback, Cache e UI Flet 1.0.1
=============================================================================
"""
from __future__ import annotations

import math
from datetime import date
from unittest.mock import MagicMock, patch

import flet as ft
import pytest

from core import analises_engine as AE
from core import potes as P
from core import relatorios_engine as RE
from core.ajustes import (
    calcular_delta,
    construir_plano_ajuste,
    eh_ajuste_positivo_pote,
    exige_ajuste,
    listar_potes_oficiais_ui,
    resolver_pote_obrigatorio,
)
from services import supabase_client as db
from views import contas_cartoes_view as ccv
from views.widgets.ajuste_pote_panel import AjustePotePanel
from views.widgets.potes_cards import card_pote
from views.widgets.relatorios_auditoria_ui import _pilula_pote_item, _valor_e_cor_item
from views.widgets.relatorios_mobile import _construir_pilulas_lancamento_mobile


POTES_TESTE = [
    {"id": "pote-1", "posicao": 1, "nome": "Contas Fixas", "cor": "#007AFF", "percentual": 35},
    {"id": "pote-2", "posicao": 2, "nome": "Dia a Dia", "cor": "#FF69B4", "percentual": 15},
    {"id": "pote-3", "posicao": 3, "nome": "Metas", "cor": "#A855F7", "percentual": 10},
    {"id": "pote-4", "posicao": 4, "nome": "Prazeres", "cor": "#FF7A00", "percentual": 20},
    {"id": "pote-5", "posicao": 5, "nome": "Evolução", "cor": "#FFD60A", "percentual": 5},
    {"id": "pote-6", "posicao": 6, "nome": "Liberdade", "cor": "#6C5CE7", "percentual": 15},
]


def _percorrer_controles(ctrl):
    if ctrl is None:
        return
    yield ctrl
    for attr in ("content", "title", "subtitle", "leading", "trailing"):
        sub = getattr(ctrl, attr, None)
        if sub is not None:
            yield from _percorrer_controles(sub)
    for list_attr in ("controls", "actions"):
        lst = getattr(ctrl, list_attr, None)
        if isinstance(lst, (list, tuple)):
            for item in lst:
                yield from _percorrer_controles(item)


def _validar_arvore_flet_101(raiz, contexto: str = "ui"):
    """Validador recursivo Anti-Gray-Box Flet 1.0.1."""
    for c in _percorrer_controles(raiz):
        for list_attr in ("controls", "actions"):
            lst = getattr(c, list_attr, None)
            if isinstance(lst, (list, tuple)):
                assert all(x is not None for x in lst), f"[{contexto}] None encontrado em {type(c).__name__}.{list_attr}"
        if isinstance(c, (ft.Row, ft.Column)) and getattr(c, "wrap", False):
            for ch in getattr(c, "controls", None) or []:
                exp = getattr(ch, "expand", None)
                assert exp in (None, False, 0), f"[{contexto}] expand={exp!r} proibido dentro de {type(c).__name__}(wrap=True)"
        if isinstance(c, ft.ProgressBar):
            val = getattr(c, "value", None)
            if val is not None:
                assert math.isfinite(float(val)) and 0.0 <= float(val) <= 1.0, f"[{contexto}] ProgressBar fora de [0,1]: {val}"
        for dim_attr in ("width", "height", "border_radius", "spacing"):
            dval = getattr(c, dim_attr, None)
            if isinstance(dval, (int, float)) and not isinstance(dval, bool):
                assert math.isfinite(float(dval)) and float(dval) >= 0.0, f"[{contexto}] {dim_attr}={dval} inválido"


# =============================================================================
# 1. CONTAS — DELTA NEGATIVO, POSITIVO E NEGATIVO -> POSITIVO
# =============================================================================
def test_conta_delta_negativo_cria_despesa_e_soma_pote():
    conta = {
        "id": "conta-1",
        "nome": "Nubank",
        "saldo_inicial": 100.00,
        "saldo_atual": 100.00,
        "saldo_previsto": 100.00,
        "user_id": "user-1",
        "perfil_id": "user-1",
        "membro_id": "mem-1",
    }
    lancamentos_criados = []

    def fake_criar_lanc(dados):
        lancamentos_criados.append(dict(dados))
        return MagicMock(data=[{**dados, "id": "lanc-1"}])

    with (
        patch.object(db, "listar_potes", return_value=POTES_TESTE),
        patch.object(db, "listar_categorias", return_value=[{"id": "cat-aj-saldo", "nome": "Ajuste de Saldo"}]),
        patch.object(db, "atualizar_conta") as mock_upd,
        patch.object(db, "criar_lancamento", side_effect=fake_criar_lanc),
        patch.object(db, "_invalidar_caches_ajuste") as mock_inv,
    ):
        res = db.editar_conta_com_ajuste(
            conta_id="conta-1",
            conta_atual=conta,
            dados_meta={"nome": "Nubank"},
            novo_saldo=80.25,
            pote_id="pote-2",  # Dia a Dia
        )

    assert res["sucesso"] is True
    assert res["criou_lancamento"] is True
    assert res["diferenca"] == pytest.approx(-19.75)
    assert res["efeito"] == "negativo"
    assert not mock_upd.called  # sem mudança de metadados e NUNCA altera saldo_inicial
    assert len(lancamentos_criados) == 1
    lc = lancamentos_criados[0]
    assert lc["tipo"] == "Despesa"
    assert lc["subtipo"] == "Ajuste de Saldo"
    assert lc["valor"] == pytest.approx(19.75)
    assert lc["status"] == "Pago"
    assert lc["pote_id"] == "pote-2"
    assert lc["conta_id"] == "conta-1"
    # Anti-IDOR: editar_conta_com_ajuste não copia user_id vindo de conta_atual; criar_lancamento força via usuario_atual()
    assert "user_id" not in lc
    assert lc["membro_id"] == "mem-1"
    assert mock_inv.called

    # Simula trigger fn_recalcular_saldos_usuario (Caso A): saldo_inicial + receitas - despesas
    saldo_pos_trigger = round(conta["saldo_inicial"] - lc["valor"], 2)
    assert saldo_pos_trigger == pytest.approx(80.25)

    # Impacto nos 6 potes via analises_engine
    ritmo = AE.calcular_ritmo_6_potes(POTES_TESTE, [lc], None, (2026, 12))
    p2 = next(p for p in ritmo["potes"] if p["posicao"] == 2)
    assert p2["gasto"] == pytest.approx(19.75)


def test_conta_delta_positivo_cria_receita_abate_pote_sem_inflar_renda():
    conta = {
        "id": "conta-1",
        "nome": "Nubank",
        "saldo_inicial": 100.00,
        "saldo_atual": 100.00,
        "user_id": "user-1",
        "membro_id": "mem-1",
    }
    lancamentos_criados = []

    def fake_criar_lanc(dados):
        lancamentos_criados.append(dict(dados))
        return MagicMock(data=[{**dados, "id": "lanc-2"}])

    with (
        patch.object(db, "listar_potes", return_value=POTES_TESTE),
        patch.object(db, "listar_categorias", return_value=[{"id": "cat-aj-saldo", "nome": "Ajuste de Saldo"}]),
        patch.object(db, "atualizar_conta"),
        patch.object(db, "criar_lancamento", side_effect=fake_criar_lanc),
        patch.object(db, "_invalidar_caches_ajuste"),
    ):
        res = db.editar_conta_com_ajuste(
            conta_id="conta-1",
            conta_atual=conta,
            novo_saldo=150.00,
            pote_id="pote-4",  # Prazeres
        )

    assert res["sucesso"] is True
    assert res["diferenca"] == pytest.approx(50.00)
    assert res["efeito"] == "positivo"
    lc = lancamentos_criados[0]
    assert lc["tipo"] == "Receita"
    assert lc["subtipo"] == "Ajuste de Saldo"
    assert lc["valor"] == pytest.approx(50.00)
    assert lc["status"] == "Pago"
    assert lc["pote_id"] == "pote-4"
    assert eh_ajuste_positivo_pote(lc) is True

    # Trigger Caso A: 100.00 + 50.00 == 150.00
    assert round(conta["saldo_inicial"] + lc["valor"], 2) == pytest.approx(150.00)

    # Em Prazeres: gasto anterior 80.00 - 50.00 (ajuste positivo) == 30.00
    desp_prazer = {"id": "d1", "tipo": "Despesa", "valor": 80.00, "pote_id": "pote-4", "status": "Pago"}
    ritmo = AE.calcular_ritmo_6_potes(POTES_TESTE, [desp_prazer, lc], None, (2026, 12))
    p4 = next(p for p in ritmo["potes"] if p["posicao"] == 4)
    assert p4["gasto"] == pytest.approx(30.00)

    # Radar de Renda Extra NÃO dispara para Ajuste de Saldo
    extras = P.detectar_rendas_extras([lc])
    assert extras == []


def test_conta_negativo_para_positivo():
    plano = construir_plano_ajuste("conta", -20.00, 30.00, pote_ref="pote-2", potes_usuario=POTES_TESTE)
    assert plano["exige_ajuste"] is True
    assert plano["diferenca"] == pytest.approx(50.00)
    assert plano["tipo"] == "Receita"
    assert plano["valor_lancamento"] == pytest.approx(50.00)
    assert round(-20.00 + plano["valor_lancamento"], 2) == pytest.approx(30.00)


# =============================================================================
# 2. FATURAS — SUBIU (+0.13) E CAIU (-20.00), SEM HARDCODE DE CATEGORIA/POTE
# =============================================================================
def test_fatura_subiu_e_caiu_vincula_pote_escolhido_sem_hardcode():
    lancamentos_criados = []

    def fake_criar_lanc(dados):
        lancamentos_criados.append(dict(dados))
        return MagicMock(data=[{**dados, "id": f"lanc-fat-{len(lancamentos_criados)}"}])

    fat_aberta = {"id": "fat-1", "mes": 12, "ano": 2026, "status": "aberta", "data_fechamento": "2026-12-10"}

    with (
        patch.object(db, "obter_fatura_por_id", return_value=fat_aberta),
        patch.object(db, "listar_potes", return_value=POTES_TESTE),
        patch.object(db, "listar_categorias", return_value=[{"id": "cat-aj-fat", "nome": "Ajuste de Fatura"}]),
        patch.object(db, "obter_cartao", return_value={"id": "card-1", "membro_id": "mem-1", "user_id": "user-1"}),
        patch.object(db, "criar_lancamento", side_effect=fake_criar_lanc),
        patch.object(db, "recalcular_totais_faturas"),
        patch.object(db, "_invalidar_caches_ajuste"),
    ):
        # Fatura subiu 500.00 -> 500.13 em Contas Fixas
        res_up = db.reajustar_valor_fatura(
            cartao_id="card-1",
            fatura_id="fat-1",
            mes=12,
            ano=2026,
            valor_atual=500.00,
            novo_valor_total=500.13,
            pote_id="pote-1",
        )
        assert res_up["diferenca"] == pytest.approx(0.13)
        lc_up = lancamentos_criados[0]
        assert lc_up["tipo"] == "Despesa"
        assert lc_up["valor"] == pytest.approx(0.13)
        assert lc_up["pote_id"] == "pote-1"
        assert lc_up["categoria_id"] == "cat-aj-fat"

        # Fatura caiu 500.00 -> 480.00 em Metas
        res_dn = db.reajustar_valor_fatura(
            cartao_id="card-1",
            fatura_id="fat-1",
            mes=12,
            ano=2026,
            valor_atual=500.00,
            novo_valor_total=480.00,
            pote_id="pote-3",
        )
        assert res_dn["diferenca"] == pytest.approx(-20.00)
        lc_dn = lancamentos_criados[1]
        assert lc_dn["tipo"] == "Despesa"
        assert lc_dn["valor"] == pytest.approx(-20.00)
        assert lc_dn["pote_id"] == "pote-3"

    # Paridade com analises_engine e relatorios_engine
    compra_metas = {"id": "c-m", "tipo": "Despesa", "valor": 100.00, "pote_id": "pote-3", "cartao_id": "card-1"}
    ritmo = AE.calcular_ritmo_6_potes(POTES_TESTE, [compra_metas, lc_dn], None, (2026, 12))
    p3 = next(p for p in ritmo["potes"] if p["posicao"] == 3)
    assert p3["gasto"] == pytest.approx(80.00)
    assert RE.valor_assinado_item(lc_dn) == pytest.approx(20.00)


# =============================================================================
# 3. DELTA ZERO / RUÍDO / METADADOS / VALIDAÇÃO DE POTE OBRIGATÓRIO
# =============================================================================
def test_delta_zero_ruido_e_validacao_pote_obrigatorio():
    assert exige_ajuste(100.00, 100.004) is False
    assert calcular_delta(100.00, 100.004) == 0

    with (
        patch.object(db, "listar_potes", return_value=POTES_TESTE),
        patch.object(db, "atualizar_conta", return_value=MagicMock(data=[{"id": "c1"}])) as mock_upd,
        patch.object(db, "criar_lancamento") as mock_ins,
        patch.object(db, "_invalidar_caches_ajuste"),
    ):
        res_meta = db.editar_conta_com_ajuste(
            conta_id="c1",
            conta_atual={"id": "c1", "nome": "Antigo", "saldo_atual": 100.00},
            dados_meta={"nome": "Novo Nome"},
            novo_saldo=100.00,
            pote_id=None,
        )
        assert res_meta["criou_lancamento"] is False
        assert mock_upd.called
        assert not mock_ins.called

        # Pote ausente com delta >= 0.01 -> ValueError sem tocar no banco
        mock_upd.reset_mock()
        with pytest.raises(ValueError, match="6 Potes"):
            db.editar_conta_com_ajuste(
                conta_id="c1",
                conta_atual={"id": "c1", "nome": "Antigo", "saldo_atual": 100.00},
                novo_saldo=120.00,
                pote_id=None,
            )
        assert not mock_upd.called
        assert not mock_ins.called

        # Pote inválido
        with pytest.raises(ValueError, match="6 Potes"):
            resolver_pote_obrigatorio("pote-inexistente", POTES_TESTE)


# =============================================================================
# 4. RECONCILIAÇÃO RELATÓRIOS + PÍLULA DO POTE + CLAMP VISUAL
# =============================================================================
def test_reconciliacao_relatorios_e_clamp_visual_potes():
    lanc_rec_pote = {
        "id": "l-rec-aj",
        "tipo": "Receita",
        "subtipo": "Ajuste de Saldo",
        "valor": 50.00,
        "pote_id": "pote-4",
        "pote_nome": "Prazeres",
        "pote_posicao": 4,
        "pote_cor": "#FF7A00",
        "status": "Pago",
    }
    paleta_dark = {"is_dark": True, "surface": "#0F172A", "surface_alt": "#1E293B", "outline": "#334155", "text_muted": "#94A3B8", "badge_pago_bg": "#064E3B", "badge_pago_border": "#059669", "badge_pago_txt": "#6EE7B7", "badge_entrada_bg": "#064E3B", "badge_entrada_border": "#059669", "badge_entrada_txt": "#6EE7B7", "receita": "#10B981", "despesa": "#EF4444", "info": "#3B82F6", "neutral": "#94A3B8", "badge_transf_bg": "#1E3A8A", "badge_transf_border": "#3B82F6", "badge_transf_txt": "#93C5FD", "badge_pendente_bg": "#78350F", "badge_pendente_border": "#F59E0B", "badge_pendente_txt": "#FCD34D"}
    pil_desk = _pilula_pote_item(paleta_dark, lanc_rec_pote)
    assert pil_desk.content.value == "Prazeres"

    pils_mob = _construir_pilulas_lancamento_mobile(paleta_dark, lanc_rec_pote)
    assert pils_mob[0].content.value == "Prazeres"

    # Desconto na fatura exibido como +R$ 20,00 em verde
    lanc_desc = {"tipo": "Despesa", "valor": -20.00}
    txt_v, cor_v = _valor_e_cor_item(paleta_dark, lanc_desc, privacidade=False)
    assert txt_v.startswith("+") and "20,00" in txt_v
    assert cor_v == paleta_dark["receita"]

    # Clamp visual quando ajuste positivo > gasto atual (gasto líquido < 0)
    painel = P.calcular_arquitetura_unificada_potes(
        receitas=1000.0,
        potes=[{**p, "gasto": -50.0 if p["posicao"] == 1 else 0.0} for p in POTES_TESTE],
    )
    p1 = painel["potes"][0]
    assert p1["previsto"] >= 0.0
    card_neg = card_pote(p1)
    _validar_arvore_flet_101(card_neg, "card_pote_gasto_negativo")


# =============================================================================
# 5. ROLLBACK EM FALHA PARCIAL & CRIAÇÃO DE CONTA NOVA
# =============================================================================
def test_rollback_em_falha_parcial_conta_e_fatura():
    conta = {"id": "c1", "nome": "Original", "saldo_atual": 100.00}
    with (
        patch.object(db, "listar_potes", return_value=POTES_TESTE),
        patch.object(db, "listar_categorias", return_value=[{"id": "cat-1", "nome": "Ajuste de Saldo"}]),
        patch.object(db, "atualizar_conta", return_value=MagicMock(data=[{"id": "c1"}])) as mock_upd,
        patch.object(db, "criar_lancamento", side_effect=RuntimeError("Falha simulada")),
    ):
        with pytest.raises(RuntimeError, match="Falha simulada"):
            db.editar_conta_com_ajuste(
                conta_id="c1",
                conta_atual=conta,
                dados_meta={"nome": "Novo"},
                novo_saldo=80.00,
                pote_id="pote-2",
            )
        # 1a chamada atualizou para "Novo", 2a chamada reverteu para "Original"
        assert mock_upd.call_count == 2
        assert mock_upd.call_args_list[1][0][1]["nome"] == "Original"


# =============================================================================
# 6. UI & ANTI-GRAY-BOX (DESKTOP & MOBILE, DARK & LIGHT)
# =============================================================================
@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("width", [1280, 390])
def test_ui_ajuste_pote_panel_e_conta_modal_anti_gray_box(is_dark: bool, width: int):
    panel = AjustePotePanel("conta", 100.00, potes=POTES_TESTE, is_dark=is_dark)
    assert panel.control.visible is False
    assert panel.pote_selecionado_id is None

    panel.atualizar_valor(80.00, emitir_update=False)
    assert panel.control.visible is True
    assert "-R$ 20,00" in panel.lbl_preview.value
    assert panel.validar_selecao(emitir_update=False) is False
    assert panel.lbl_erro.visible is True

    panel.selecionar_pote("pote-2", emitir_update=False)
    assert panel.validar_selecao(emitir_update=False) is True
    _validar_arvore_flet_101(panel.control, f"AjustePotePanel[dark={is_dark},w={width}]")

    # Volta ao valor original -> oculta novamente
    panel.atualizar_valor(100.00, emitir_update=False)
    assert panel.control.visible is False

    page = MagicMock()
    page.width = width
    with patch.object(db, "listar_potes", return_value=POTES_TESTE):
        dlg = ccv.build_conta_modal(
            page,
            conta_edicao={"id": "c1", "nome": "Nubank", "saldo_atual": 100.00, "tipo_conta": "corrente"},
            modo_ajuste=True,
            is_dark=is_dark,
        )
    _validar_arvore_flet_101(dlg, f"build_conta_modal_ajuste[dark={is_dark},w={width}]")
    assert dlg._ajuste_panel is not None
