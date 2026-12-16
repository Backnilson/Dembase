"""
=============================================================================
DemBase v3 — tests/test_analises_engine.py
Testes unitários completos para o motor puro da Fase 2 (`Análises`):
  - Zero importação de Flet / I/O em `core/analises_engine.py`
  - Constantes e helpers PT-BR (zero inglês)
  - `AnalisesState` e factory `criar_estado_analises`
  - Deltas Mês vs Mês (positivo, negativo, anterior==0 -> "Novo", ambos 0 -> "= 0%",
    semântica de cores Receitas vs Despesas, `mes_comparacao=None`)
  - Clamping de dia (`31/12 -> 30/11`, `31/03 -> 28/02` e bissexto `29/02`)
  - Checkpoint diário, curva acumulada comparativa e rodapé comparativo do calendário
  - Agrupamento de Categorias & Subcategorias com delta MoM (regras DemBase)
  - Raio-X do Crédito (`À vista` vs `Parcelado`, exclusão de cartões R$ 0)
  - Ritmo & Saúde dos 6 Potes (mês atual, passado "Mês encerrado", futuro "Mês futuro")
  - Ponte completa de 8 Drill-Downs -> `ReportContext.from_query` -> `estado_de_report_context`
  - Helpers de navegação `ir_analises` e `ir_relatorios_drilldown`
=============================================================================
"""
from __future__ import annotations

import ast
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

import pytest

from core.analises_engine import (
    DIAS_SEMANA_PT,
    MESES_ABREV_PT,
    MESES_NOMES_PT,
    AnalisesState,
    agrupar_categorias_comparativo,
    calcular_checkpoint_dia,
    calcular_delta_percentual,
    calcular_delta_pp,
    calcular_kpis_comparativos,
    calcular_raio_x_credito,
    calcular_ritmo_6_potes,
    calcular_rodape_comparativo_calendario,
    clamp_dia_mes,
    construir_curva_acumulada_comparativa,
    construir_drilldown_relatorios,
    criar_estado_analises,
    formatar_data_extenso_pt,
    formatar_mes_ano_pt,
    formatar_mes_curto_ano_pt,
    formatar_mes_de_ano_pt,
    formatar_moeda_br,
    listar_opcoes_mes_comparacao,
    mes_anterior,
    nome_dia_semana_pt,
)
from core.nav import ir_analises, ir_relatorios_drilldown
from core.relatorios_engine import RelatoriosFilterState, estado_de_report_context
from core.report_context import ReportContext

# UUIDs válidos para testes de ponte ReportContext
CAT_ALIM = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
CAT_MORADIA = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
CAT_SAL = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
SUB_MERCADO = "11111111-1111-4111-8111-111111111111"
SUB_IFOOD = "22222222-2222-4222-8222-222222222222"
CARTAO_NUBANK = "33333333-3333-4333-8333-333333333333"
CARTAO_INTER = "44444444-4444-4444-8444-444444444444"
CARTAO_ZERADO = "55555555-5555-4555-8555-555555555555"
FATURA_NUBANK = "66666666-6666-4666-8666-666666666666"
FATURA_INTER = "77777777-7777-4777-8777-777777777777"

POTE_FIXAS = "2df4dd2f-4353-42cc-a5c9-8983085a5301"
POTE_DIA = "da6e1d2b-c611-481d-b48d-065cc5d584b4"
POTE_METAS = "986da9e8-3042-4562-b1df-c1f5cf0138b9"
POTE_PRAZERES = "c82b0736-fb01-419f-8155-923ebfec82b2"
POTE_EVOLUCAO = "e12b0736-fb01-419f-8155-923ebfec82b5"
POTE_LIBERDADE = "f12b0736-fb01-419f-8155-923ebfec82b6"


# =============================================================================
# 1. PUREZA DO MÓDULO (ZERO FLET) E CONSTANTES PT-BR
# =============================================================================
def test_analises_engine_zero_flet_imports():
    caminho = Path(__file__).resolve().parents[1] / "core" / "analises_engine.py"
    arvore = ast.parse(caminho.read_text(encoding="utf-8"))
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            for alias in no.names:
                assert not alias.name.startswith("flet"), f"Import proibido de Flet: {alias.name}"
        elif isinstance(no, ast.ImportFrom):
            mod = no.module or ""
            assert not mod.startswith("flet"), f"Import proibido de Flet: {mod}"
            assert mod != "core.report_context", "analises_engine não deve importar módulo que importa Flet"


def test_constantes_e_formatadores_pt_br():
    assert MESES_ABREV_PT == ("", "Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")
    assert MESES_NOMES_PT[12] == "Dezembro"
    assert MESES_NOMES_PT[3] == "Março"
    assert DIAS_SEMANA_PT == ("DOM", "SEG", "TER", "QUA", "QUI", "SEX", "SÁB")

    assert mes_anterior(2026, 1) == (2025, 12)
    assert mes_anterior(2026, 12) == (2026, 11)
    assert formatar_mes_ano_pt(2026, 12) == "Dezembro 2026"
    assert formatar_mes_de_ano_pt(2026, 12) == "Dezembro de 2026"
    assert formatar_mes_curto_ano_pt(2026, 11) == "Nov/26"
    assert formatar_data_extenso_pt(date(2026, 12, 16)) == "16 de Dezembro, 2026"
    assert nome_dia_semana_pt(date(2026, 12, 16)) == "Quarta-feira"
    assert formatar_moeda_br(1234.5) == "R$ 1.234,50"
    assert formatar_moeda_br(-89.9) == "-R$ 89,90"
    assert formatar_moeda_br(50.0, com_sinal=True) == "+R$ 50,00"

    opcoes = listar_opcoes_mes_comparacao((2026, 12), quantidade=6)
    assert len(opcoes) == 7
    assert opcoes[0]["valor"] == (2026, 11)
    assert opcoes[0]["label"] == "Novembro 2026"
    assert opcoes[0]["label_curto"] == "Nov/26"
    assert opcoes[-1]["valor"] is None
    assert opcoes[-1]["label"] == "Sem comparação"


# =============================================================================
# 2. ESTADO CANÔNICO AnalisesState E FACTORY
# =============================================================================
def test_criar_estado_analises_padroes_e_dia_selecionado():
    # Mês atual -> dia_selecionado = hoje.day, blindagem recolhida, comp = mês anterior
    st_atual = criar_estado_analises(2026, 12, hoje=date(2026, 12, 16))
    assert st_atual.mes_principal == (2026, 12)
    assert st_atual.mes_comparacao == (2026, 11)
    assert st_atual.modo_calculo == "movimento_puro"
    assert st_atual.blindagem_expandida is False
    assert st_atual.calendario_modo == "entradas_saidas"
    assert st_atual.camadas_ativas == {"entradas", "saidas", "investimentos", "cofrinhos"}
    assert st_atual.dia_selecionado == 16
    assert st_atual.categorias_tipo == "despesas"
    assert st_atual.categorias_visao == "categorias"
    assert st_atual.categoria_expandida_id is None

    # Mês passado com dias de movimento -> seleciona o último dia com movimento
    st_passado = criar_estado_analises(
        2026,
        11,
        hoje=date(2026, 12, 16),
        dias_com_movimento=["2026-11-05", "2026-11-28", "2026-12-01"],
    )
    assert st_passado.mes_comparacao == (2026, 10)
    assert st_passado.dia_selecionado == 28

    # Mês futuro sem movimento -> dia 1; alias "isolado" normaliza para "movimento_puro"
    st_futuro = criar_estado_analises(2027, 1, hoje=date(2026, 12, 16), modo_calculo="isolado")
    assert st_futuro.mes_comparacao == (2026, 12)
    assert st_futuro.dia_selecionado == 1
    assert st_futuro.modo_calculo == "movimento_puro"

    # Sanitização em AnalisesState com dia inválido (31 em Novembro -> 30)
    st_clamp = AnalisesState(mes_principal=(2026, 11), mes_comparacao=None, dia_selecionado=31)
    assert st_clamp.dia_selecionado == 30
    assert st_clamp.mes_comparacao is None


# =============================================================================
# 3. DELTAS MÊS VS MÊS E KPIS COMPARATIVOS
# =============================================================================
def test_deltas_percentuais_regras_e_semantica_de_cores():
    # Receitas subindo -> positivo
    d_rec_up = calcular_delta_percentual(5260.0, 5000.0, maior_eh_melhor=True)
    assert d_rec_up["pct"] == pytest.approx(5.2)
    assert d_rec_up["direcao"] == "up"
    assert d_rec_up["label"] == "+5,2%"
    assert d_rec_up["sentimento"] == "positivo"

    # Receitas caindo -> negativo
    d_rec_down = calcular_delta_percentual(4810.0, 5000.0, maior_eh_melhor=True)
    assert d_rec_down["pct"] == pytest.approx(-3.8)
    assert d_rec_down["direcao"] == "down"
    assert d_rec_down["label"] == "-3,8%"
    assert d_rec_down["sentimento"] == "negativo"

    # Despesas subindo -> negativo; Despesas caindo -> positivo
    d_desp_up = calcular_delta_percentual(2200.0, 2000.0, maior_eh_melhor=False)
    assert d_desp_up["direcao"] == "up"
    assert d_desp_up["sentimento"] == "negativo"
    assert d_desp_up["label"] == "+10,0%"

    d_desp_down = calcular_delta_percentual(1800.0, 2000.0, maior_eh_melhor=False)
    assert d_desp_down["direcao"] == "down"
    assert d_desp_down["sentimento"] == "positivo"
    assert d_desp_down["label"] == "-10,0%"

    # anterior == 0 e atual > 0 -> "Novo" (sem ZeroDivisionError!)
    d_novo_rec = calcular_delta_percentual(500.0, 0.0, maior_eh_melhor=True)
    assert d_novo_rec["pct"] is None
    assert d_novo_rec["label"] == "Novo"
    assert d_novo_rec["direcao"] == "up"
    assert d_novo_rec["sentimento"] == "positivo"

    d_novo_desp = calcular_delta_percentual(350.0, 0.0, maior_eh_melhor=False)
    assert d_novo_desp["pct"] is None
    assert d_novo_desp["label"] == "Novo"
    assert d_novo_desp["sentimento"] == "negativo"

    # Ambos zero -> "= 0%", neutro
    d_zero = calcular_delta_percentual(0.0, 0.0, maior_eh_melhor=True)
    assert d_zero["pct"] == 0.0
    assert d_zero["direcao"] == "flat"
    assert d_zero["label"] == "= 0%"
    assert d_zero["sentimento"] == "neutro"

    # Delta em pontos percentuais (Comprometimento)
    pp_up = calcular_delta_pp(68.9, 66.8)
    assert pp_up["pp"] == pytest.approx(2.1)
    assert pp_up["direcao"] == "up"
    assert pp_up["label"] == "+2,1pp"
    assert pp_up["sentimento"] == "negativo"

    pp_down = calcular_delta_pp(65.0, 66.5)
    assert pp_down["pp"] == pytest.approx(-1.5)
    assert pp_down["direcao"] == "down"
    assert pp_down["label"] == "-1,5pp"
    assert pp_down["sentimento"] == "positivo"

    pp_flat = calcular_delta_pp(70.0, 70.0)
    assert pp_flat["label"] == "= 0pp"
    assert pp_flat["sentimento"] == "neutro"


def test_calcular_kpis_comparativos_com_e_sem_comparacao():
    pacote_dez = {
        "mes": 12,
        "ano": 2026,
        "saldo_base_inicial": 1000.0,
        "kpis": {
            "receitas_mes": 5000.0,
            "despesas_mes": 3445.0,  # 68,9% -> Saudável
            "resultado_mes": 1555.0,
            "dias_com_entrada": 2,
            "dias_com_saida": 14,
        },
    }
    pacote_nov = {
        "mes": 11,
        "ano": 2026,
        "saldo_base_inicial": 800.0,
        "kpis": {
            "receitas_mes": 4800.0,
            "despesas_mes": 3600.0,  # 75,0% -> Atenção
            "resultado_mes": 1200.0,
            "dias_com_entrada": 2,
            "dias_com_saida": 16,
        },
    }

    kpis = calcular_kpis_comparativos(pacote_dez, pacote_nov, modo_calculo="movimento_puro")
    assert kpis["saldo_base"] == 0.0
    assert kpis["mes_comp_abrev"] == "Nov"
    assert kpis["mes_comp_curto"] == "Nov/26"
    assert kpis["receitas"]["valor"] == pytest.approx(5000.0)
    assert kpis["receitas"]["delta"]["sentimento"] == "positivo"
    assert kpis["despesas"]["valor"] == pytest.approx(3445.0)
    assert kpis["despesas"]["delta"]["sentimento"] == "positivo"  # gastou menos que Nov
    assert kpis["resultado_liquido"]["valor"] == pytest.approx(1555.0)
    assert kpis["comprometimento"]["pct"] == pytest.approx(68.9)
    assert kpis["comprometimento"]["status_label"] == "Saudável"
    assert kpis["comprometimento"]["delta_pp"]["label"] == "-6,1pp"
    assert kpis["comprometimento"]["delta_pp"]["sentimento"] == "positivo"

    # Modo com_saldo soma saldo_base no resultado_liquido
    kpis_saldo = calcular_kpis_comparativos(pacote_dez, pacote_nov, modo_calculo="com_saldo")
    assert kpis_saldo["saldo_base"] == pytest.approx(1000.0)
    assert kpis_saldo["resultado_liquido"]["valor"] == pytest.approx(2555.0)

    # Limiares de comprometimento (Atenção 71-90%, Crítico >90%)
    kpis_atencao = calcular_kpis_comparativos(
        {"kpis": {"receitas_mes": 1000.0, "despesas_mes": 800.0}}, None
    )
    assert kpis_atencao["comprometimento"]["status_label"] == "Atenção"
    assert kpis_atencao["mes_comp_abrev"] is None
    assert kpis_atencao["receitas"]["delta"] is None
    assert kpis_atencao["comprometimento"]["delta_pp"] is None

    kpis_critico = calcular_kpis_comparativos(
        {"kpis": {"receitas_mes": 1000.0, "despesas_mes": 950.0}}, None
    )
    assert kpis_critico["comprometimento"]["status_label"] == "Crítico"


# =============================================================================
# 4. CLAMPING DE DIA, CHECKPOINT, CURVA ACUMULADA E RODAPÉ DO CALENDÁRIO
# =============================================================================
def test_clamp_dia_mes_bissexto_e_limites():
    assert clamp_dia_mes(31, 2026, 11) == 30  # Novembro tem 30
    assert clamp_dia_mes(31, 2026, 2) == 28   # Fev não-bissexto
    assert clamp_dia_mes(31, 2024, 2) == 29   # Fev bissexto
    assert clamp_dia_mes(0, 2026, 12) == 1
    assert clamp_dia_mes(-5, 2026, 12) == 1
    assert clamp_dia_mes(16, 2026, 12) == 16


def test_checkpoint_dia_clamping_e_curva_comparativa():
    pacote_dez = {
        "mes": 12,
        "ano": 2026,
        "acumulados_por_dia": {
            "2026-12-01": {"saldo_acum": 1000.0},
            "2026-12-16": {"saldo_acum": 2400.0},
            "2026-12-31": {"saldo_acum": 1800.0},
        },
        "dias": [
            {"data": "2026-12-05", "total_despesas": 400.0},
            {"data": "2026-12-15", "total_despesas": 950.0},
        ],
    }
    pacote_nov = {
        "mes": 11,
        "ano": 2026,
        "acumulados_por_dia": {
            "2026-11-01": {"saldo_acum": 900.0},
            "2026-11-16": {"saldo_acum": 2000.0},
            "2026-11-30": {"saldo_acum": 1500.0},
        },
        "dias": [
            {"data": "2026-11-10", "total_despesas": 1100.0},
        ],
    }

    # 31/12 vs Nov -> clamp para 30/11 sem ValueError!
    cp_31 = calcular_checkpoint_dia(pacote_dez, pacote_nov, 31, (2026, 12), (2026, 11))
    assert cp_31["dia_atual"] == 31
    assert cp_31["dia_comp"] == 30
    assert cp_31["label_atual"] == "Até dia 31/12"
    assert cp_31["label_comp"] == "Em 30/11"
    assert cp_31["valor_atual"] == pytest.approx(1800.0)
    assert cp_31["valor_comp"] == pytest.approx(1500.0)
    assert cp_31["diferenca"] == pytest.approx(300.0)
    assert cp_31["direcao"] == "up"
    assert cp_31["sentimento"] == "positivo"

    # Sem comparação (None)
    cp_sem = calcular_checkpoint_dia(pacote_dez, None, 16, (2026, 12), None)
    assert cp_sem["label_atual"] == "Até dia 16/12"
    assert cp_sem["label_comp"] is None
    assert cp_sem["valor_comp"] is None
    assert cp_sem["diferenca"] is None

    # Curva acumulada comparativa (Dez 31 dias vs Nov 30 dias)
    curva = construir_curva_acumulada_comparativa(pacote_dez, pacote_nov, (2026, 12), (2026, 11))
    assert len(curva["pontos"]) == 31
    assert curva["pontos"][0]["dia"] == 1
    assert curva["pontos"][15]["valor_atual"] == pytest.approx(2400.0)
    assert curva["pontos"][15]["valor_comp"] == pytest.approx(2000.0)
    # Dia 31 não existe em Novembro -> valor_comp é None
    assert curva["pontos"][30]["dia"] == 31
    assert curva["pontos"][30]["valor_atual"] == pytest.approx(1800.0)
    assert curva["pontos"][30]["valor_comp"] is None
    assert curva["min_val"] == pytest.approx(900.0)
    assert curva["max_val"] == pytest.approx(2400.0)
    assert curva["label_atual"] == "Dez/26"
    assert curva["label_comp"] == "Nov/26"

    # Rodapé comparativo do calendário
    rodape = calcular_rodape_comparativo_calendario(pacote_dez, pacote_nov, (2026, 11))
    assert rodape["dias_com_saida"] == 2
    assert rodape["dias_com_saida_comp"] == 1
    assert rodape["pico_diario"] == {"data": "2026-12-15", "label_ddmm": "15/12", "valor": 950.0}
    assert rodape["pico_diario_comp"] == {"data": "2026-11-10", "label_ddmm": "10/11", "valor": 1100.0}

    rodape_sem = calcular_rodape_comparativo_calendario(pacote_dez, None, None)
    assert rodape_sem["dias_com_saida_comp"] is None
    assert rodape_sem["pico_diario_comp"] is None


# =============================================================================
# 5. RAIO-X DE CATEGORIAS & SUBCATEGORIAS (REGRAS DEMBASE + DELTA MOM)
# =============================================================================
def test_agrupar_categorias_e_subcategorias_com_exclusoes_dembase():
    lancs_atual = [
        # Alimentação -> Supermercado (300) + iFood (200) = 500
        {
            "tipo": "Despesa",
            "valor": 300.0,
            "categoria_id": CAT_ALIM,
            "categoria_nome": "Alimentação",
            "categoria_cor": "#10B981",
            "subcategoria_id": SUB_MERCADO,
            "subcategoria_nome": "Supermercado",
        },
        {
            "tipo": "Despesa",
            "valor": 200.0,
            "categoria_id": CAT_ALIM,
            "categoria_nome": "Alimentação",
            "categoria_cor": "#10B981",
            "subcategoria_id": SUB_IFOOD,
            "subcategoria_nome": "iFood",
        },
        # Moradia (via join aninhado Supabase) -> 1000
        {
            "tipo": "Despesa",
            "valor": 1000.0,
            "categoria_id": CAT_MORADIA,
            "categorias": {"nome": "Moradia", "cor": "#3B82F6", "icone": "home"},
            "subcategorias": {"nome": "Aluguel"},
        },
        # Provisionamento DemBox -> CONTA como despesa real!
        {
            "tipo": "Despesa",
            "subtipo": "Provisionamento",
            "valor": 100.0,
            "categoria_id": CAT_ALIM,
            "categoria_nome": "Alimentação",
            "subcategoria_id": SUB_MERCADO,
            "subcategoria_nome": "Supermercado",
            "neutro_caixinha": False,
        },
        # EXCLUSÕES DEMBASE (NÃO podem entrar!):
        {"tipo": "Transferência", "valor": 900.0, "categoria_id": CAT_ALIM, "categoria_nome": "Alimentação"},
        {
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha",
            "neutro_caixinha": True,
            "valor": 500.0,
            "categoria_id": CAT_ALIM,
            "categoria_nome": "Alimentação",
        },
        {
            "tipo": "Despesa",
            "is_emprestimo": True,
            "valor": 400.0,
            "categoria_id": CAT_ALIM,
            "categoria_nome": "Alimentação",
        },
        # Receitas (normal + reembolso excluído)
        {"tipo": "Receita", "valor": 5000.0, "categoria_id": CAT_SAL, "categoria_nome": "Salário"},
        {"tipo": "Receita", "is_reembolso": True, "valor": 300.0, "categoria_id": CAT_SAL, "categoria_nome": "Salário"},
    ]

    lancs_comp = [
        {
            "tipo": "Despesa",
            "valor": 500.0,
            "categoria_id": CAT_ALIM,
            "categoria_nome": "Alimentação",
            "subcategoria_id": SUB_MERCADO,
            "subcategoria_nome": "Supermercado",
        },
        # Moradia não existia no mês anterior -> deve marcar "Novo"
    ]

    res = agrupar_categorias_comparativo(lancs_atual, lancs_comp, tipo="despesas", visao="categorias")
    # Total despesas reais = Moradia (1000) + Alimentação (300 + 200 + 100 Provisionamento = 600) = 1600
    assert res["total_geral"] == pytest.approx(1600.0)
    assert len(res["categorias"]) == 2
    assert res["categorias"][0]["nome"] == "Moradia"
    assert res["categorias"][0]["total"] == pytest.approx(1000.0)
    assert res["categorias"][0]["pct"] == pytest.approx(62.5)
    assert res["categorias"][0]["delta"]["label"] == "Novo"
    assert res["categorias"][0]["delta"]["sentimento"] == "negativo"

    cat_alim = res["categorias"][1]
    assert cat_alim["nome"] == "Alimentação"
    assert cat_alim["total"] == pytest.approx(600.0)
    assert cat_alim["qtd_lancamentos"] == 3
    assert cat_alim["media"] == pytest.approx(200.0)
    assert cat_alim["delta"]["pct"] == pytest.approx(20.0)  # 600 vs 500 -> +20% (negativo p/ despesa)
    assert cat_alim["delta"]["sentimento"] == "negativo"
    assert [s["nome"] for s in cat_alim["subcategorias"]] == ["Supermercado", "iFood"]
    assert cat_alim["subcategorias"][0]["total"] == pytest.approx(400.0)  # 300 + 100
    assert cat_alim["subcategorias"][0]["delta"]["pct"] == pytest.approx(-20.0)  # 400 vs 500 -> caiu (positivo!)
    assert cat_alim["subcategorias"][0]["delta"]["sentimento"] == "positivo"

    # Visão plana de subcategorias
    res_sub = agrupar_categorias_comparativo(lancs_atual, lancs_comp, tipo="despesas", visao="subcategorias")
    assert res_sub["visao"] == "subcategorias"
    assert [s["nome"] for s in res_sub["itens"]] == ["Aluguel", "Supermercado", "iFood"]
    assert res_sub["itens"][1]["categoria_nome"] == "Alimentação"

    # Receitas (sem reembolso) e sem comparação
    res_rec = agrupar_categorias_comparativo(lancs_atual, None, tipo="receitas")
    assert res_rec["total_geral"] == pytest.approx(5000.0)
    assert res_rec["delta_geral"] is None
    assert res_rec["categorias"][0]["delta"] is None


# =============================================================================
# 6. RAIO-X DO CRÉDITO
# =============================================================================
def test_calcular_raio_x_credito_mix_e_filtro_cartoes_zerados():
    cartoes = [
        {"id": CARTAO_NUBANK, "nome": "Nubank", "cor": "#8A05BE", "limite_total": 5000.0, "limite_disponivel": 3500.0, "dia_vencimento": 10},
        {"id": CARTAO_INTER, "nome": "Inter", "cor": "#F97316", "limite_total": 3000.0, "limite_disponivel": 2600.0, "dia_vencimento": 15},
        {"id": CARTAO_ZERADO, "nome": "C6 Zerado", "cor": "#111827", "limite_total": 4000.0, "limite_disponivel": 4000.0, "dia_vencimento": 20},
    ]
    faturas = [
        {"id": FATURA_NUBANK, "cartao_id": CARTAO_NUBANK, "valor_total": 1000.0, "status": "Aberta", "data_vencimento": "2026-12-10"},
        {"id": FATURA_INTER, "cartao_id": CARTAO_INTER, "valor_total": 400.0, "status": "Fechada", "data_vencimento": "2026-12-15"},
    ]
    lancamentos = [
        {"id": "C1", "tipo": "Despesa", "valor": 700.0, "cartao_id": CARTAO_NUBANK, "fatura_id": FATURA_NUBANK, "parcela_atual": 2, "total_parcelas": 10},
        {"id": "C2", "tipo": "Despesa", "valor": 300.0, "cartao_id": CARTAO_NUBANK, "fatura_id": FATURA_NUBANK, "parcela_atual": 1, "total_parcelas": 1},
        {"id": "C3", "tipo": "Despesa", "valor": 400.0, "cartao_id": CARTAO_INTER, "fatura_id": FATURA_INTER, "parcela_atual": 1, "total_parcelas": 1},
    ]

    rx = calcular_raio_x_credito(cartoes, faturas, lancamentos)
    assert rx["total_credito"] == pytest.approx(1400.0)
    assert rx["total_a_vista"] == pytest.approx(700.0)
    assert rx["total_parcelado"] == pytest.approx(700.0)
    assert rx["pct_a_vista"] == pytest.approx(50.0)
    assert rx["pct_parcelado"] == pytest.approx(50.0)

    # Cartão zerado DEVE ser filtrado fora!
    assert len(rx["cartoes_ativos"]) == 2
    assert [c["cartao_id"] for c in rx["cartoes_ativos"]] == [CARTAO_NUBANK, CARTAO_INTER]
    assert rx["cartoes_ativos"][0]["valor_fatura"] == pytest.approx(1000.0)
    assert rx["cartoes_ativos"][0]["pct_limite"] == pytest.approx(30.0)
    assert rx["cartoes_ativos"][0]["dia_vencimento"] == 10


# =============================================================================
# 7. RITMO & SAÚDE DOS 6 POTES (ATUAL, PASSADO E FUTURO)
# =============================================================================
def test_calcular_ritmo_6_potes_atual_passado_e_futuro():
    potes_resumo = [
        {"id": POTE_FIXAS, "posicao": 1, "nome": "Contas Fixas", "cor": "#3B82F6", "percentual": 40.0, "previsto": 2000.0, "gasto": 2000.0},
        {"id": POTE_DIA, "posicao": 2, "nome": "Dia a Dia", "cor": "#10B981", "percentual": 20.0, "previsto": 1000.0, "gasto": 750.0},
        {"id": POTE_METAS, "posicao": 3, "nome": "Metas", "cor": "#A855F7", "percentual": 10.0, "previsto": 500.0, "gasto": 500.0},
        {"id": POTE_PRAZERES, "posicao": 4, "nome": "Prazeres", "cor": "#EC4899", "percentual": 10.0, "previsto": 500.0, "gasto": 150.0},
        {"id": POTE_EVOLUCAO, "posicao": 5, "nome": "Evolução", "cor": "#EAB308", "percentual": 5.0, "previsto": 250.0, "gasto": 0.0},
        {"id": POTE_LIBERDADE, "posicao": 6, "nome": "Liberdade", "cor": "#06B6D4", "percentual": 15.0, "previsto": 750.0, "gasto": 250.0},
    ]
    lancs_atual = [
        {"tipo": "Despesa", "valor": 2000.0, "pote_id": POTE_FIXAS, "categoria_nome": "Moradia", "status": "Pago"},
        {"tipo": "Despesa", "valor": 500.0, "pote_id": POTE_DIA, "categoria_nome": "Supermercado", "status": "Pago"},
        {"tipo": "Despesa", "valor": 250.0, "pote_id": POTE_DIA, "categoria_nome": "Transporte", "status": "Pago"},
        {"tipo": "Despesa", "valor": 500.0, "pote_id": POTE_METAS, "categoria_nome": "Equipamentos", "status": "Pago"},
        {"tipo": "Despesa", "valor": 150.0, "pote_id": POTE_PRAZERES, "categoria_nome": "Lazer", "status": "Pago"},
        {"tipo": "Despesa", "valor": 250.0, "pote_id": POTE_LIBERDADE, "categoria_nome": "Tesouro", "status": "Pago"},
    ]
    lancs_comp = [
        {"tipo": "Despesa", "valor": 600.0, "pote_id": POTE_DIA, "categoria_nome": "Supermercado"},
    ]

    # 1. Mês atual (Dia 16 de Dez/2026 -> 51,6% decorrido, 16 dias restantes)
    atual = calcular_ritmo_6_potes(potes_resumo, lancs_atual, lancs_comp, (2026, 12), hoje=date(2026, 12, 16))
    assert atual["estado_temporal"] == "atual"
    assert atual["mostrar_marcador_hoje"] is True
    assert atual["dias_restantes"] == 16
    assert "Dia 16" in atual["subtitulo"]
    assert "52% decorrido" in atual["subtitulo"]

    por_pos = {p["posicao"]: p for p in atual["potes"]}
    assert por_pos[1]["status_badge"] == "Quitado"
    assert por_pos[2]["status_badge"] == "Ritmo alto"  # 75% gasto vs 51,6% decorrido
    assert "restante" in por_pos[2]["metrica_direita"]
    assert por_pos[2]["maior_categoria"] == "Supermercado"
    assert por_pos[2]["delta_comp"]["pct"] == pytest.approx(25.0)  # 750 vs 600
    assert por_pos[3]["status_badge"] == "100% usado"
    assert por_pos[4]["status_badge"] == "Folgado"
    assert "livre" in por_pos[4]["metrica_direita"]
    assert por_pos[5]["status_badge"] == "Pendente"
    assert "a aplicar" in por_pos[6]["metrica_direita"]

    # 2. Mês passado -> marcador oculto, "Mês encerrado"
    passado = calcular_ritmo_6_potes(potes_resumo, lancs_atual, None, (2026, 11), hoje=date(2026, 12, 16))
    assert passado["estado_temporal"] == "passado"
    assert passado["mostrar_marcador_hoje"] is False
    assert passado["subtitulo"] == "Mês encerrado"
    assert all(p["delta_comp"] is None for p in passado["potes"])

    # 3. Mês futuro -> marcador oculto, "Mês futuro"
    potes_futuro = [dict(p, gasto=0.0) for p in potes_resumo]
    futuro = calcular_ritmo_6_potes(potes_futuro, [], None, (2027, 1), hoje=date(2026, 12, 16))
    assert futuro["estado_temporal"] == "futuro"
    assert futuro["mostrar_marcador_hoje"] is False
    assert futuro["subtitulo"] == "Mês futuro"
    assert all(p["status_badge"] == "Pendente" for p in futuro["potes"])


# =============================================================================
# 8. DRILL-DOWNS (8 ROTAS) + ROUND-TRIP ReportContext -> RelatoriosFilterState
# =============================================================================
@pytest.mark.parametrize(
    "origem,kwargs,esperado",
    [
        (
            "kpi_receitas",
            {},
            {"view_mode": "extrato_geral", "preset_ativo": "receitas", "tipo": "receita"},
        ),
        (
            "kpi_despesas",
            {},
            {"view_mode": "extrato_geral", "preset_ativo": "despesas", "tipo": "despesa"},
        ),
        (
            "kpi_resultado",
            {},
            {"view_mode": "extrato_geral", "preset_ativo": None, "tipo": None},
        ),
        (
            "categoria",
            {"categoria_id": CAT_ALIM, "tipo": "Despesa"},
            {"view_mode": "extrato_geral", "categoria_id": CAT_ALIM, "tipo": "despesa"},
        ),
        (
            "credito_todos",
            {},
            {"view_mode": "cartoes_parcelas", "preset_ativo": None, "tipo": None},
        ),
        (
            "cartao",
            {"cartao_id": CARTAO_NUBANK},
            {"view_mode": "cartoes_parcelas", "conta_cartao_id": CARTAO_NUBANK},
        ),
        (
            "pote",
            {"pote_id": POTE_DIA},
            {"view_mode": "extrato_geral", "pote_id": POTE_DIA},
        ),
        (
            "dia",
            {"data_iso": "2026-12-16"},
            {
                "view_mode": "extrato_geral",
                "data_inicio": date(2026, 12, 16),
                "data_fim": date(2026, 12, 16),
                "periodo_preset": "custom",
            },
        ),
    ],
)
def test_drilldowns_roundtrip_url_report_context_relatorios_state(origem, kwargs, esperado):
    url, state_direto = construir_drilldown_relatorios(origem, (2026, 12), **kwargs)
    assert url.startswith("/relatorios?")
    assert isinstance(state_direto, RelatoriosFilterState)

    # Faz round-trip completo pela URL real -> ReportContext.from_query -> estado_de_report_context
    parsed = urlparse(url)
    assert parsed.path == "/relatorios"
    query_flat = {k: v[0] for k, v in parse_qs(parsed.query).items()}
    assert query_flat["origem"] == "analises"

    ctx = ReportContext.from_query(query_flat)
    state_roundtrip = estado_de_report_context(ctx=ctx, referencia=date(2026, 12, 1))

    assert state_roundtrip == state_direto
    for campo, valor_esp in esperado.items():
        assert getattr(state_roundtrip, campo) == valor_esp

    # Verifica to_query preservando view e preset
    q_back = ctx.to_query()
    if "view" in query_flat:
        assert q_back.get("view") == query_flat["view"]
    if "preset" in query_flat:
        assert q_back.get("preset") == query_flat["preset"]


def test_filtro_inicial_suporta_view_mode_e_preset():
    st = estado_de_report_context(
        filtro_inicial={
            "mes": 12,
            "ano": 2026,
            "view": "cartoes_parcelas",
            "preset": "maiores_gastos",
            "cartao_id": CARTAO_NUBANK,
        },
        referencia=date(2026, 12, 16),
    )
    assert st.view_mode == "cartoes_parcelas"
    assert st.preset_ativo == "maiores_gastos"
    assert st.tipo == "despesa"
    assert st.ordenacao == "valor_desc"
    assert st.conta_cartao_id == CARTAO_NUBANK


def test_nav_ir_analises_e_ir_relatorios_drilldown():
    page = MagicMock()
    ir_analises(page)
    page.navigate.assert_called_with("/analises")

    page.reset_mock()
    ir_analises(page, mes=11, ano=2026)
    page.navigate.assert_called_with("/analises?mes=11&ano=2026")

    page.reset_mock()
    url_pronta, _ = construir_drilldown_relatorios("credito_todos", (2026, 12))
    ir_relatorios_drilldown(page, url_pronta)
    page.navigate.assert_called_with(url_pronta)

    page.reset_mock()
    ir_relatorios_drilldown(page, "pote", (2026, 12), pote_id=POTE_METAS)
    chamado = page.navigate.call_args[0][0]
    assert chamado.startswith("/relatorios?")
    assert f"pote={POTE_METAS}" in chamado
