"""
=============================================================================
DemBase v3 — tests/test_relatorios_engine.py
Testes unitários completos para:
  - core/relatorios_engine.py (filtros, presets, contabilidade, ordenação,
    agrupamento diário, seleção em lote, adaptadores ReportContext e cartões)
  - services/relatorios_export_service.py (CSV UTF-8 BOM + PDF 1.4 multi-página)
  - services/supabase_client.py (consulta unificada de auditoria e updates em lote)
=============================================================================
"""
from __future__ import annotations

import asyncio
import csv
import io
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pypdf import PdfReader

from core.relatorios_engine import (
    RelatoriosFilterState,
    agrupar_por_data,
    alternar_preset,
    aplicar_preset_periodo,
    calcular_metricas_recorte,
    calcular_resumo_selecao,
    contar_filtros_avancados_ativos,
    contar_pendentes_periodo,
    criar_estado_padrao,
    eh_cartao_fatura,
    eh_emprestimo,
    eh_movimento_interno_dembox,
    eh_transferencia,
    estado_de_report_context,
    filtrar_lancamentos,
    limpar_filtros,
    ordenar_lancamentos,
    resumo_cartoes_parcelas,
    valor_assinado_item,
)
from core.report_context import ReportContext
from services import supabase_client as db
from services.relatorios_export_service import (
    CSV_COLUNAS,
    gerar_csv_relatorio,
    gerar_pdf_relatorio,
    nome_arquivo_exportacao,
    salvar_arquivo_exportacao,
)


# =============================================================================
# FIXTURES DE DADOS REALISTAS DEMBASE
# =============================================================================
REF_DATE = date(2026, 12, 15)

POTE_FIXAS = "2df4dd2f-4353-42cc-a5c9-8983085a5301"
POTE_DIA = "da6e1d2b-c611-481d-b48d-065cc5d584b4"
POTE_METAS = "986da9e8-3042-4562-b1df-c1f5cf0138b9"
POTE_PRAZERES = "c82b0736-fb01-419f-8155-923ebfec82b2"

CONTA_SANTANDER = "11111111-1111-4111-8111-111111111111"
CONTA_INTER = "22222222-2222-4222-8222-222222222222"
CARTAO_NUBANK = "33333333-3333-4333-8333-333333333333"
FATURA_DEZ = "44444444-4444-4444-8444-444444444444"

CAT_ALIM = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CAT_SAL = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
CAT_EQUIP = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
BOX_VIAGEM = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"


@pytest.fixture
def lancamentos_amostra() -> list[dict]:
    """Conjunto rico cobrindo todas as regras contábeis do DemBase."""
    return [
        # 1. Receita normal paga
        {
            "id": "L1",
            "tipo": "Receita",
            "subtipo": "Receita",
            "forma_movimentacao": "Pix",
            "valor": 5000.00,
            "data": "2026-12-05",
            "data_vencimento": "2026-12-05",
            "hora": 9,
            "descricao": "Salário Mensal",
            "status": "Pago",
            "conta_id": CONTA_SANTANDER,
            "conta_nome": "Santander",
            "categoria_id": CAT_SAL,
            "categoria_nome": "Salário",
            "subcategoria_nome": "CLT",
            "neutro_caixinha": False,
            "is_emprestimo": False,
            "is_reembolso": False,
        },
        # 2. Despesa normal paga (acento para testar busca)
        {
            "id": "L2",
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": "Débito",
            "valor": 244.02,
            "data": "2026-12-12",
            "data_vencimento": "2026-12-12",
            "hora": 14,
            "descricao": "Açougue & Padaria Pão Quente",
            "status": "Pago",
            "conta_id": CONTA_SANTANDER,
            "conta_nome": "Santander",
            "categoria_id": CAT_ALIM,
            "categoria_nome": "Alimentação",
            "subcategoria_nome": "Supermercado",
            "pote_id": POTE_DIA,
            "pote_posicao": 2,
            "pote_nome": "Dia a Dia",
            "regra": "Essencial",
            "neutro_caixinha": False,
            "tags": ["mercado", "feira"],
            "observacao": "Compra semanal da casa",
        },
        # 3. Despesa pendente em conta
        {
            "id": "L3",
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": "Pix",
            "valor": 1200.00,
            "data": "2026-12-12",
            "data_vencimento": "2026-12-12",
            "hora": 10,
            "descricao": "Aluguel Apartamento",
            "status": "Pendente",
            "conta_id": CONTA_INTER,
            "conta_nome": "Inter",
            "categoria_id": CAT_ALIM,
            "categoria_nome": "Moradia",
            "subcategoria_nome": "Aluguel",
            "pote_id": POTE_FIXAS,
            "pote_posicao": 1,
            "pote_nome": "Contas Fixas",
            "regra": "Essencial",
            "neutro_caixinha": False,
        },
        # 4. Parcela de Cartão de Crédito classificada em Metas (Pote 3)
        # Compra em Novembro, vencimento da fatura em Dezembro!
        {
            "id": "L4",
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": "Crédito",
            "valor": 350.00,
            "data": "2026-11-23",
            "data_vencimento": "2026-12-10",
            "fatura_data_vencimento": "2026-12-10",
            "hora": 18,
            "descricao": "Controladora DJ Pioneer",
            "status": "Pendente",
            "cartao_id": CARTAO_NUBANK,
            "cartao_nome": "Nubank",
            "fatura_id": FATURA_DEZ,
            "categoria_id": CAT_EQUIP,
            "categoria_nome": "DJ",
            "subcategoria_nome": "Equipamentos",
            "pote_id": POTE_METAS,
            "pote_posicao": 3,
            "pote_nome": "Metas",
            "regra": "Investimento",
            "parcela_atual": 2,
            "total_parcelas": 10,
            "neutro_caixinha": False,
        },
        # 5. Provisionamento de DemBox (saída REAL que conta nas saídas e nos 6 potes!)
        {
            "id": "L5",
            "tipo": "Despesa",
            "subtipo": "Provisionamento",
            "forma_movimentacao": "Pix",
            "valor": 400.00,
            "data": "2026-12-08",
            "data_vencimento": "2026-12-08",
            "hora": 11,
            "descricao": "Aporte DemBox Viagem",
            "status": "Pago",
            "conta_id": CONTA_SANTANDER,
            "conta_nome": "Santander",
            "caixinha_id": BOX_VIAGEM,
            "caixinha_nome": "Viagem 2027",
            "pote_id": POTE_METAS,
            "pote_posicao": 3,
            "pote_nome": "Metas",
            "regra": "Investimento",
            "neutro_caixinha": False,
        },
        # 6. Consumo interno de DemBox (NEUTRO — oculto quando toggle OFF, nunca infla Saídas)
        {
            "id": "L6",
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha",
            "forma_movimentacao": "Caixinha",
            "valor": 180.00,
            "data": "2026-12-12",
            "data_vencimento": "2026-12-12",
            "hora": 16,
            "descricao": "Passagem Aérea (DemBox)",
            "status": "Pago",
            "conta_id": None,
            "caixinha_id": BOX_VIAGEM,
            "caixinha_nome": "Viagem 2027",
            "categoria_nome": "Viagem",
            "neutro_caixinha": True,
        },
        # 7. Transferência entre contas (oculta quando toggle OFF, nunca infla Entradas/Saídas)
        {
            "id": "L7",
            "tipo": "Transferência",
            "subtipo": "Pix",
            "forma_movimentacao": "Pix",
            "valor": 900.00,
            "data": "2026-12-09",
            "data_vencimento": "2026-12-09",
            "hora": 13,
            "descricao": "Transferência Santander -> Inter",
            "status": "Pago",
            "conta_id": CONTA_SANTANDER,
            "conta_nome": "Santander",
            "destino_id": CONTA_INTER,
            "destino_nome": "Inter",
            "neutro_caixinha": False,
        },
        # 8. Empréstimo a terceiro (is_emprestimo=True -> não infla despesa pessoal)
        {
            "id": "L8",
            "tipo": "Despesa",
            "subtipo": "Empréstimo",
            "forma_movimentacao": "Pix",
            "valor": 300.00,
            "data": "2026-12-11",
            "data_vencimento": "2026-12-11",
            "hora": 15,
            "descricao": "Empréstimo João Silva",
            "status": "Pago",
            "conta_id": CONTA_INTER,
            "conta_nome": "Inter",
            "is_emprestimo": True,
            "is_reembolso": False,
            "emprestimo_pessoa": "João Silva",
            "neutro_caixinha": False,
        },
        # 9. Reembolso de terceiro (is_reembolso=True -> não infla receita pessoal)
        {
            "id": "L9",
            "tipo": "Receita",
            "subtipo": "Reembolso",
            "forma_movimentacao": "Pix",
            "valor": 300.00,
            "data": "2026-12-14",
            "data_vencimento": "2026-12-14",
            "hora": 17,
            "descricao": "Reembolso · João Silva",
            "status": "Pendente",
            "conta_id": CONTA_INTER,
            "conta_nome": "Inter",
            "is_emprestimo": False,
            "is_reembolso": True,
            "emprestimo_pessoa": "João Silva",
            "neutro_caixinha": False,
        },
        # 10. Lançamento fora do mês (Novembro)
        {
            "id": "L10",
            "tipo": "Despesa",
            "subtipo": "Despesa",
            "forma_movimentacao": "Pix",
            "valor": 75.00,
            "data": "2026-11-10",
            "data_vencimento": "2026-11-10",
            "hora": 12,
            "descricao": "Lanche Novembro",
            "status": "Pago",
            "conta_id": CONTA_SANTANDER,
            "conta_nome": "Santander",
            "categoria_id": CAT_ALIM,
            "categoria_nome": "Alimentação",
            "pote_id": POTE_PRAZERES,
            "pote_posicao": 4,
            "pote_nome": "Prazeres",
        },
    ]


# =============================================================================
# 1. FILTROS COMBINADOS, BUSCA COM ACENTOS E REGRAS CONTÁBEIS
# =============================================================================
def test_toggle_transferencias_demboxes_e_invariantes_contabeis(lancamentos_amostra):
    state_off = criar_estado_padrao(REF_DATE)
    assert state_off.incluir_transferencias_demboxes is False

    # OFF: exclui L6 (Consumo Caixinha), L7 (Transferência) e L10 (Novembro)
    # Mantém L4 (Cartão Metas com vencimento Dez) e L5 (Provisionamento DemBox)
    filtrados_off = filtrar_lancamentos(lancamentos_amostra, state_off)
    ids_off = {x["id"] for x in filtrados_off}
    assert ids_off == {"L1", "L2", "L3", "L4", "L5", "L8", "L9"}

    metricas_off = calcular_metricas_recorte(filtrados_off, incluir_transferencias_demboxes=False)
    # Entradas reais: L1 (5000) — L9 (reembolso) NÃO infla
    # Saídas reais: L2 (244.02) + L3 (1200) + L4 (350, Metas) + L5 (400, Provisionamento) = 2194.02
    # L8 (empréstimo) NÃO infla
    assert metricas_off["quantidade"] == 7
    assert metricas_off["total_entradas"] == pytest.approx(5000.00)
    assert metricas_off["total_saidas"] == pytest.approx(2194.02)
    assert metricas_off["saldo_recorte"] == pytest.approx(2805.98)

    # ON: inclui L6 (DemBox interno) e L7 (Transferência) na lista, mas NÃO infla Entradas/Saídas!
    state_on = RelatoriosFilterState(
        data_inicio=date(2026, 12, 1),
        data_fim=date(2026, 12, 31),
        incluir_transferencias_demboxes=True,
    )
    filtrados_on = filtrar_lancamentos(lancamentos_amostra, state_on)
    ids_on = {x["id"] for x in filtrados_on}
    assert ids_on == {"L1", "L2", "L3", "L4", "L5", "L6", "L7", "L8", "L9"}

    metricas_on = calcular_metricas_recorte(filtrados_on, incluir_transferencias_demboxes=True)
    assert metricas_on["quantidade"] == 9
    assert metricas_on["total_entradas"] == pytest.approx(5000.00)
    assert metricas_on["total_saidas"] == pytest.approx(2194.02)
    assert metricas_on["saldo_recorte"] == pytest.approx(2805.98)


def test_classificadores_contabeis_individuais(lancamentos_amostra):
    mapa = {it["id"]: it for it in lancamentos_amostra}

    assert eh_transferencia(mapa["L7"]) is True
    assert eh_transferencia(mapa["L1"]) is False

    assert eh_movimento_interno_dembox(mapa["L6"]) is True
    assert eh_movimento_interno_dembox(mapa["L5"]) is False  # Provisionamento é despesa real!

    assert eh_emprestimo(mapa["L8"]) is True
    assert eh_emprestimo(mapa["L9"]) is True
    assert eh_emprestimo(mapa["L2"]) is False

    assert eh_cartao_fatura(mapa["L4"]) is True
    assert eh_cartao_fatura(mapa["L3"]) is False

    # Valor assinado: Receita +, Despesa -, Transferência neutra global e ± quando conta filtrada
    assert valor_assinado_item(mapa["L1"]) == 5000.00
    assert valor_assinado_item(mapa["L2"]) == -244.02
    assert valor_assinado_item(mapa["L6"]) == 0.0
    assert valor_assinado_item(mapa["L7"]) == 0.0
    assert valor_assinado_item(mapa["L7"], conta_id_filtro=CONTA_SANTANDER) == -900.00
    assert valor_assinado_item(mapa["L7"], conta_id_filtro=CONTA_INTER) == 900.00


def test_busca_textual_sem_acento_e_filtros_combinados(lancamentos_amostra):
    base = criar_estado_padrao(REF_DATE)

    # Busca sem acento encontra "Açougue & Padaria Pão Quente" e "Alimentação"
    st_acento = RelatoriosFilterState(
        data_inicio=base.data_inicio,
        data_fim=base.data_fim,
        busca_texto="acougue",
    )
    assert [x["id"] for x in filtrar_lancamentos(lancamentos_amostra, st_acento)] == ["L2"]

    # Busca em tags / observação / pessoa de empréstimo
    st_tag = RelatoriosFilterState(data_inicio=base.data_inicio, data_fim=base.data_fim, busca_texto="feira")
    assert [x["id"] for x in filtrar_lancamentos(lancamentos_amostra, st_tag)] == ["L2"]

    st_obs = RelatoriosFilterState(data_inicio=base.data_inicio, data_fim=base.data_fim, busca_texto="semanal")
    assert [x["id"] for x in filtrar_lancamentos(lancamentos_amostra, st_obs)] == ["L2"]

    st_pessoa = RelatoriosFilterState(data_inicio=base.data_inicio, data_fim=base.data_fim, busca_texto="joao silva")
    assert {x["id"] for x in filtrar_lancamentos(lancamentos_amostra, st_pessoa)} == {"L8", "L9"}

    # Filtro combinado: Cartão Nubank + Pote Metas + Pendente
    st_comb = RelatoriosFilterState(
        data_inicio=base.data_inicio,
        data_fim=base.data_fim,
        conta_cartao_id=CARTAO_NUBANK,
        pote_id=POTE_METAS,
        status="pendente",
    )
    assert [x["id"] for x in filtrar_lancamentos(lancamentos_amostra, st_comb)] == ["L4"]

    # Filtro explícito tipo="transferencia" permite transferências mesmo com toggle OFF
    st_transf = RelatoriosFilterState(
        data_inicio=base.data_inicio,
        data_fim=base.data_fim,
        tipo="transferencia",
        incluir_transferencias_demboxes=False,
    )
    assert [x["id"] for x in filtrar_lancamentos(lancamentos_amostra, st_transf)] == ["L7"]

    # Filtro explícito tipo="emprestimo"
    st_emp = RelatoriosFilterState(
        data_inicio=base.data_inicio,
        data_fim=base.data_fim,
        tipo="emprestimo",
    )
    assert {x["id"] for x in filtrar_lancamentos(lancamentos_amostra, st_emp)} == {"L8", "L9"}

    # Conta destino em transferência quando toggle ON
    st_inter_on = RelatoriosFilterState(
        data_inicio=base.data_inicio,
        data_fim=base.data_fim,
        conta_cartao_id=CONTA_INTER,
        incluir_transferencias_demboxes=True,
    )
    assert "L7" in {x["id"] for x in filtrar_lancamentos(lancamentos_amostra, st_inter_on)}


# =============================================================================
# 2. PRESETS DE 1 CLIQUE, PRESETS DE PERÍODO E LIMPAR FILTROS
# =============================================================================
def test_presets_1_clique_ativacao_troca_e_toggle_off(lancamentos_amostra):
    st0 = criar_estado_padrao(REF_DATE)
    st0 = RelatoriosFilterState(
        view_mode="saldo_por_banco",
        data_inicio=st0.data_inicio,
        data_fim=st0.data_fim,
    )

    # Ativa "receitas" -> força extrato_geral e tipo="receita"
    st_rec = alternar_preset(st0, "receitas")
    assert st_rec.view_mode == "extrato_geral"
    assert st_rec.preset_ativo == "receitas"
    assert st_rec.tipo == "receita"
    assert {x["id"] for x in filtrar_lancamentos(lancamentos_amostra, st_rec)} == {"L1", "L9"}

    # Troca para "pendentes" -> limpa tipo="receita" do preset anterior e aplica status="pendente"
    st_pend = alternar_preset(st_rec, "pendentes")
    assert st_pend.preset_ativo == "pendentes"
    assert st_pend.tipo is None
    assert st_pend.status == "pendente"
    assert {x["id"] for x in filtrar_lancamentos(lancamentos_amostra, st_pend)} == {"L3", "L4", "L9"}

    # Troca para "maiores_gastos" -> limpa status="pendente", aplica tipo="despesa" e ordenacao="valor_desc"
    st_mg = alternar_preset(st_pend, "maiores_gastos")
    assert st_mg.preset_ativo == "maiores_gastos"
    assert st_mg.status == "todos"
    assert st_mg.tipo == "despesa"
    assert st_mg.ordenacao == "valor_desc"

    # Clica novamente em "maiores_gastos" -> toggle OFF restaura tipo=None e ordenacao="data_desc"
    st_off = alternar_preset(st_mg, "maiores_gastos")
    assert st_off.preset_ativo is None
    assert st_off.tipo is None
    assert st_off.ordenacao == "data_desc"

    # "despesas" toggle ON -> OFF
    st_desp = alternar_preset(st_off, "despesas")
    assert st_desp.preset_ativo == "despesas"
    assert st_desp.tipo == "despesa"
    st_desp_off = alternar_preset(st_desp, "despesas")
    assert st_desp_off.preset_ativo is None
    assert st_desp_off.tipo is None


def test_presets_periodo_e_limpar_filtros():
    st = criar_estado_padrao(REF_DATE)
    assert st.data_inicio == date(2026, 12, 1)
    assert st.data_fim == date(2026, 12, 31)
    assert st.periodo_preset == "mes"

    st_30d = aplicar_preset_periodo(st, "30d", referencia=REF_DATE)
    assert st_30d.data_inicio == date(2026, 11, 16)
    assert st_30d.data_fim == date(2026, 12, 15)
    assert (st_30d.data_fim - st_30d.data_inicio).days == 29
    assert st_30d.periodo_preset == "30d"

    st_6m = aplicar_preset_periodo(st, "6m", referencia=REF_DATE)
    assert st_6m.data_inicio == date(2026, 7, 1)
    assert st_6m.data_fim == date(2026, 12, 31)
    assert st_6m.periodo_preset == "6m"

    st_sujo = RelatoriosFilterState(
        view_mode="cartoes_parcelas",
        preset_ativo="despesas",
        busca_texto="padaria",
        data_inicio=date(2026, 1, 1),
        data_fim=date(2026, 6, 30),
        conta_cartao_id=CONTA_SANTANDER,
        tipo="despesa",
        categoria_id=CAT_ALIM,
        pote_id=POTE_DIA,
        status="pendente",
        incluir_transferencias_demboxes=True,
        ordenacao="valor_desc",
        selecionados_ids={"L2", "L3"},
        periodo_preset="custom",
    )
    assert contar_filtros_avancados_ativos(st_sujo) >= 7

    st_limpo = limpar_filtros(st_sujo, referencia=REF_DATE)
    assert st_limpo.view_mode == "extrato_geral"
    assert st_limpo.preset_ativo is None
    assert st_limpo.busca_texto == ""
    assert st_limpo.data_inicio == date(2026, 12, 1)
    assert st_limpo.data_fim == date(2026, 12, 31)
    assert st_limpo.conta_cartao_id is None
    assert st_limpo.tipo is None
    assert st_limpo.categoria_id is None
    assert st_limpo.pote_id is None
    assert st_limpo.status == "todos"
    assert st_limpo.incluir_transferencias_demboxes is False
    assert st_limpo.ordenacao == "data_desc"
    assert st_limpo.selecionados_ids == set()
    assert contar_filtros_avancados_ativos(st_limpo) == 0


# =============================================================================
# 3. ORDENAÇÃO, AGRUPAMENTO DIÁRIO, PENDENTES, SELEÇÃO EM LOTE E CARTÕES
# =============================================================================
def test_ordenacao_e_agrupamento_diario_vs_plano(lancamentos_amostra):
    st = criar_estado_padrao(REF_DATE)
    filtrados = filtrar_lancamentos(lancamentos_amostra, st)

    # Ordenação por data desc -> agrupado por dia com cabeçalho PT-BR
    grupos_desc = agrupar_por_data(filtrados, "data_desc")
    assert all(g["agrupado"] is True for g in grupos_desc)
    assert grupos_desc[0]["data_iso"] == "2026-12-14"
    assert grupos_desc[0]["titulo"] == "14 de Dezembro, 2026"
    assert grupos_desc[1]["data_iso"] == "2026-12-12"
    assert grupos_desc[1]["titulo"] == "12 de Dezembro, 2026"
    assert grupos_desc[1]["saldo_dia"] == pytest.approx(-1444.02)  # -244.02 - 1200.00

    # Soma dos saldos diários deve bater exatamente com saldo_recorte!
    metricas = calcular_metricas_recorte(filtrados)
    soma_dias = round(sum(g["saldo_dia"] for g in grupos_desc), 2)
    assert soma_dias == pytest.approx(metricas["saldo_recorte"])

    # Ordenação por data asc
    grupos_asc = agrupar_por_data(filtrados, "data_asc")
    assert grupos_asc[0]["data_iso"] == "2026-12-05"

    # Ordenação por valor_desc -> NÃO agrupa por data (preserva ordem global por valor!)
    grupos_val_desc = agrupar_por_data(filtrados, "valor_desc")
    assert len(grupos_val_desc) == 1
    assert grupos_val_desc[0]["agrupado"] is False
    valores_desc = [it["valor"] for it in grupos_val_desc[0]["itens"]]
    assert valores_desc == sorted(valores_desc, reverse=True)
    assert grupos_val_desc[0]["itens"][0]["id"] == "L1"  # R$ 5.000,00

    # Ordenação por valor_asc -> menor valor primeiro
    ord_asc = ordenar_lancamentos(filtrados, "valor_asc")
    assert ord_asc[0]["id"] == "L2"  # R$ 244,02


def test_pendentes_e_resumo_selecao_lote(lancamentos_amostra):
    st = criar_estado_padrao(REF_DATE)
    # Pendentes no período (L3, L4, L9) — mesmo se status filtrado fosse "pago", badge mantém 3
    st_pago = RelatoriosFilterState(data_inicio=st.data_inicio, data_fim=st.data_fim, status="pago")
    assert contar_pendentes_periodo(lancamentos_amostra, st_pago) == 3

    # Seleção em lote com mistura de receita, despesa normal, cartão (L4) e ID inexistente
    resumo = calcular_resumo_selecao(lancamentos_amostra, {"L1", "L3", "L4", "L6", "INEXISTENTE"})
    assert resumo["quantidade"] == 4
    assert resumo["ids_validos"] == {"L1", "L3", "L4", "L6"}
    # L1 (+5000) + L3 (-1200) + L4 (-350) + L6 (0 neutro DemBox) = +3450.00
    assert resumo["soma_liquida"] == pytest.approx(3450.00)
    assert set(resumo["elegiveis_pago"]) == {"L1", "L3", "L6"}
    assert resumo["ignorados_cartao"] == ["L4"]


def test_resumo_cartoes_parcelas(lancamentos_amostra):
    cartoes = [
        {
            "id": CARTAO_NUBANK,
            "nome": "Nubank",
            "bandeira": "Mastercard",
            "cor": "#8A05BE",
            "limite_total": 5000.0,
            "limite_disponivel": 3650.0,
            "dia_fechamento": 3,
            "dia_vencimento": 10,
        }
    ]
    faturas = [
        {
            "id": FATURA_DEZ,
            "cartao_id": CARTAO_NUBANK,
            "valor_total": 500.0,
            "status": "Aberta",
            "data_vencimento": "2026-12-10",
        }
    ]
    compra_a_vista = {
        "id": "L4B",
        "tipo": "Despesa",
        "forma_movimentacao": "Crédito",
        "valor": 150.0,
        "data": "2026-12-02",
        "data_vencimento": "2026-12-10",
        "descricao": "Restaurante Cartão",
        "status": "Pendente",
        "cartao_id": CARTAO_NUBANK,
        "cartao_nome": "Nubank",
        "fatura_id": FATURA_DEZ,
        "parcela_atual": 1,
        "total_parcelas": 1,
    }

    res = resumo_cartoes_parcelas(cartoes, faturas, [*lancamentos_amostra, compra_a_vista])
    assert res["total_faturas"] == pytest.approx(500.0)
    assert res["total_a_vista"] == pytest.approx(150.0)
    assert res["total_parcelado"] == pytest.approx(350.0)
    assert res["pct_a_vista"] == pytest.approx(30.0)
    assert res["pct_parcelado"] == pytest.approx(70.0)
    assert len(res["parcelamentos_ativos"]) == 1
    assert res["parcelamentos_ativos"][0]["parcelas_restantes"] == 8
    assert res["parcelamentos_ativos"][0]["valor_restante_estimado"] == pytest.approx(2800.0)
    assert len(res["por_cartao"]) == 1
    assert res["por_cartao"][0]["limite_usado"] == pytest.approx(1350.0)


# =============================================================================
# 4. ADAPTADORES REPORTCONTEXT E RELATORIO_FILTRO_INICIAL
# =============================================================================
def test_estado_de_report_context_e_filtro_inicial():
    ctx = ReportContext(
        data_inicio=date(2026, 10, 1),
        data_fim=date(2026, 10, 31),
        tipo="Despesa",
        conta_id=CONTA_SANTANDER,
        categoria_id=CAT_ALIM,
        pote_id=POTE_DIA,
        status="Pendente",
        busca="mercado",
    )
    st_ctx = estado_de_report_context(ctx=ctx, referencia=REF_DATE)
    assert st_ctx.data_inicio == date(2026, 10, 1)
    assert st_ctx.data_fim == date(2026, 10, 31)
    assert st_ctx.periodo_preset == "custom"
    assert st_ctx.tipo == "despesa"
    assert st_ctx.conta_cartao_id == CONTA_SANTANDER
    assert st_ctx.categoria_id == CAT_ALIM
    assert st_ctx.pote_id == POTE_DIA
    assert st_ctx.status == "pendente"
    assert st_ctx.busca_texto == "mercado"

    # Sessão `relatorio_filtro_inicial` do Dashboard (ex: clique em categoria do mês)
    filtro_sessao = {
        "tipo": "despesa",
        "categoria": "Alimentação",
        "categoria_id": CAT_ALIM,
        "mes": 11,
        "ano": 2026,
        "label": "Alimentação (Despesas) · Nov/26",
    }
    st_sess = estado_de_report_context(filtro_inicial=filtro_sessao, referencia=REF_DATE)
    assert st_sess.data_inicio == date(2026, 11, 1)
    assert st_sess.data_fim == date(2026, 11, 30)
    assert st_sess.tipo == "despesa"
    assert st_sess.preset_ativo == "despesas"
    assert st_sess.categoria_id == CAT_ALIM
    assert st_sess.categoria_nome_filtro == "Alimentação"


# =============================================================================
# 5. EXPORTAÇÃO CSV E PDF (VALIDAÇÃO REAL COM PYPDF)
# =============================================================================
def test_exportacao_csv_utf8_bom_e_colunas(lancamentos_amostra, tmp_path):
    st = criar_estado_padrao(REF_DATE)
    filtrados = filtrar_lancamentos(lancamentos_amostra, st)
    metricas = calcular_metricas_recorte(filtrados)

    csv_bytes = gerar_csv_relatorio(filtrados, st, metricas)
    assert csv_bytes.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM

    texto = csv_bytes.decode("utf-8-sig")
    linhas = list(csv.reader(io.StringIO(texto), delimiter=";"))
    assert tuple(linhas[0]) == CSV_COLUNAS
    assert len(linhas) == len(filtrados) + 1
    # Verifica formatação de data BR, parcela (2/10) e moeda BR
    linha_dj = next(r for r in linhas[1:] if "Controladora DJ Pioneer" in r[1])
    assert linha_dj[0] == "10/12/2026"
    assert "(2/10)" in linha_dj[1]
    assert linha_dj[4] == "Nubank"
    assert linha_dj[5] == "Metas"
    assert linha_dj[8] == "-R$ 350,00"

    # Nome e salvamento seguro
    nome = nome_arquivo_exportacao(st, "csv")
    assert nome == "dembase_relatorio_2026-12-01_a_2026-12-31.csv"
    caminho = salvar_arquivo_exportacao(csv_bytes, nome, diretorio=str(tmp_path))
    with open(caminho, "rb") as f:
        assert f.read() == csv_bytes


def test_exportacao_pdf_valido_e_multipagina_com_pypdf(lancamentos_amostra):
    st = criar_estado_padrao(REF_DATE)
    filtrados = filtrar_lancamentos(lancamentos_amostra, st)
    metricas = calcular_metricas_recorte(filtrados)

    # 1. PDF de página única
    pdf_bytes = gerar_pdf_relatorio(filtrados, st, metricas, titulo="Relatórios & Auditoria")
    assert pdf_bytes.startswith(b"%PDF-1.4")
    assert b"%%EOF" in pdf_bytes

    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 1
    txt_p1 = reader.pages[0].extract_text()
    assert "Relatórios & Auditoria" in txt_p1
    assert "Salário Mensal" in txt_p1
    assert "Açougue & Padaria" in txt_p1
    assert "Página 1 de 1" in txt_p1

    # 2. PDF multi-página (80 linhas)
    muitos = []
    for i in range(80):
        base_it = dict(filtrados[i % len(filtrados)])
        base_it["id"] = f"MP-{i}"
        base_it["descricao"] = f"Lançamento Auditoria #{i + 1:02d}"
        muitos.append(base_it)

    pdf_multi = gerar_pdf_relatorio(muitos, st, calcular_metricas_recorte(muitos))
    reader_multi = PdfReader(io.BytesIO(pdf_multi))
    assert len(reader_multi.pages) >= 3
    assert "Lançamento Auditoria #01" in reader_multi.pages[0].extract_text()
    ultima_pag_txt = reader_multi.pages[-1].extract_text()
    assert "Lançamento Auditoria #80" in ultima_pag_txt
    assert f"Página {len(reader_multi.pages)} de {len(reader_multi.pages)}" in ultima_pag_txt


# =============================================================================
# 6. SUPABASE CLIENT (AUDITORIA PERÍODO E AÇÕES EM LOTE)
# =============================================================================
def test_supabase_obter_lancamentos_auditoria_periodo_on_vs_off(monkeypatch, lancamentos_amostra):
    chamadas: list[dict] = []

    def fake_obter_relatorio(data_inicio, data_fim, filtros=None, limite=50, offset=0):
        chamadas.append({"ini": data_inicio, "fim": data_fim, "filtros": dict(filtros or {}), "limite": limite})
        if (filtros or {}).get("tipo") == "Transferência":
            return {"lancamentos": [lancamentos_amostra[6], lancamentos_amostra[0]]}  # L7 + dup L1
        if (filtros or {}).get("tratamento_box") == "ocultar_neutros":
            return {"lancamentos": [lancamentos_amostra[0], lancamentos_amostra[1]]}
        return {"lancamentos": [lancamentos_amostra[0], lancamentos_amostra[1], lancamentos_amostra[5]]}

    monkeypatch.setattr(db, "obter_relatorio_lancamentos", fake_obter_relatorio)

    # OFF: 1 chamada com tratamento_box="ocultar_neutros"
    res_off = db.obter_lancamentos_auditoria_periodo(date(2026, 12, 1), date(2026, 12, 31), incluir_transferencias_demboxes=False)
    assert len(chamadas) == 1
    assert chamadas[0]["filtros"]["tratamento_box"] == "ocultar_neutros"
    assert [x["id"] for x in res_off] == ["L1", "L2"]

    # ON: 2 chamadas (sem tratamento_box + tipo="Transferência"), deduplicado por id
    chamadas.clear()
    res_on = db.obter_lancamentos_auditoria_periodo(date(2026, 12, 1), date(2026, 12, 31), incluir_transferencias_demboxes=True)
    assert len(chamadas) == 2
    assert "tratamento_box" not in chamadas[0]["filtros"]
    assert chamadas[1]["filtros"]["tipo"] == "Transferência"
    ids_on = [x["id"] for x in res_on]
    assert set(ids_on) == {"L1", "L2", "L6", "L7"}
    assert len(ids_on) == 4  # L1 duplicado foi removido

    # Wrapper async
    chamadas.clear()
    res_async = asyncio.run(
        db.obter_lancamentos_auditoria_periodo_async(date(2026, 12, 1), date(2026, 12, 31), incluir_transferencias_demboxes=False)
    )
    assert len(res_async) == 2


def test_supabase_atualizar_status_lancamentos_lote_guarda_cartao(monkeypatch, lancamentos_amostra):
    updates_executados: list[tuple[dict, list[str]]] = []
    caches_invalidados: list[str] = []

    class FakeQuery:
        def __init__(self, op: str, payload=None):
            self.op = op
            self.payload = payload
            self.ids: list[str] = []

        def select(self, *_args, **_kwargs):
            return self

        def update(self, payload):
            return FakeQuery("update", payload)

        def in_(self, _col, vals):
            self.ids = list(vals)
            return self

        def eq(self, *_args, **_kwargs):
            return self

        def execute(self):
            if self.op == "update":
                updates_executados.append((dict(self.payload), list(self.ids)))
                return SimpleNamespace(data=[{"id": i} for i in self.ids])
            # Fallback select para IDs fora do contexto: retorna L4 como compra de cartão
            return SimpleNamespace(
                data=[
                    {"id": "L4", "cartao_id": CARTAO_NUBANK, "fatura_id": FATURA_DEZ, "status": "Pendente"},
                    {"id": "L3", "cartao_id": None, "fatura_id": None, "status": "Pendente"},
                ]
            )

    fake_sb = MagicMock()
    fake_sb.table.return_value = FakeQuery("select")
    monkeypatch.setattr(db, "supabase", fake_sb)
    monkeypatch.setattr(db, "invalidar_cache", lambda tipo=None: caches_invalidados.append(str(tipo)))
    monkeypatch.setattr(db, "_aplicar_filtro_dono", lambda q: q)

    # 1. Com contexto: L3 elegível, L4 (cartão) bloqueado
    res = db.atualizar_status_lancamentos_lote(["L3", "L4"], "Pago", lancamentos_contexto=lancamentos_amostra)
    assert res["sucesso"] is True
    assert res["atualizados"] == 1
    assert res["ids_atualizados"] == ["L3"]
    assert res["ignorados_cartao"] == ["L4"]
    assert updates_executados == [({"status": "Pago"}, ["L3"])]
    assert "lancamentos" in caches_invalidados and "dashboard" in caches_invalidados

    # 2. Sem contexto (consulta defensiva no banco) e apenas item de cartão -> ZERO updates
    updates_executados.clear()
    caches_invalidados.clear()
    res_only_card = db.atualizar_status_lancamentos_lote(["L4"], "Pago")
    assert res_only_card["atualizados"] == 0
    assert res_only_card["ignorados_cartao"] == ["L4"]
    assert updates_executados == []
    assert caches_invalidados == []


def test_supabase_atualizar_pote_lancamentos_lote_sincroniza_regra(monkeypatch):
    updates_executados: list[tuple[dict, list[str]]] = []
    caches_invalidados: list[str] = []

    class FakeQuery:
        def __init__(self, payload=None):
            self.payload = payload
            self.ids: list[str] = []

        def update(self, payload):
            return FakeQuery(payload)

        def in_(self, _col, vals):
            self.ids = list(vals)
            return self

        def eq(self, *_args, **_kwargs):
            return self

        def execute(self):
            updates_executados.append((dict(self.payload), list(self.ids)))
            return SimpleNamespace(data=[{"id": i} for i in self.ids])

    fake_sb = MagicMock()
    fake_sb.table.return_value = FakeQuery()
    monkeypatch.setattr(db, "supabase", fake_sb)
    monkeypatch.setattr(db, "invalidar_cache", lambda tipo=None: caches_invalidados.append(str(tipo)))
    monkeypatch.setattr(db, "_aplicar_filtro_dono", lambda q: q)

    potes_mock = [
        {"id": POTE_METAS, "posicao": 3, "nome": "Metas"},
        {"id": POTE_PRAZERES, "posicao": 4, "nome": "Prazeres"},
    ]

    # Pote 3 (Metas) -> regra="Investimento"
    res = db.atualizar_pote_lancamentos_lote(["L2", "L3"], POTE_METAS, potes=potes_mock)
    assert res["sucesso"] is True
    assert res["pote_id"] == POTE_METAS
    assert res["regra"] == "Investimento"
    assert res["atualizados"] == 2
    assert updates_executados == [({"pote_id": POTE_METAS, "regra": "Investimento"}, ["L2", "L3"])]
    assert "potes_resumo" in caches_invalidados

    # Async wrapper com Pote 4 (Prazeres) -> regra="Estilo de Vida"
    updates_executados.clear()
    res_async = asyncio.run(
        db.atualizar_pote_lancamentos_lote_async(["L2"], POTE_PRAZERES, potes=potes_mock)
    )
    assert res_async["regra"] == "Estilo de Vida"
    assert updates_executados == [({"pote_id": POTE_PRAZERES, "regra": "Estilo de Vida"}, ["L2"])]
