"""
=============================================================================
Auditoria Ponta a Ponta:
  1. Regra de Ouro `posicao == 6` (Pote 6 renomeado para "Aposentadoria").
  2. Seletor contextual "Descontar de qual mês?" no CompetenciaPote6Selector
     e no LancamentoForm (aparece só no Pote 6, some nos Potes 1..5).
  3. Calendário Financeiro:
     - Pílula roxa para aportes/investimentos (nunca vermelha).
     - Movimento Puro com aporte de competência de outro mês (Nov/2026 em 02/12):
       dias 2..6 sem borda vermelha / sem alerta, Teto Seguro preservado.
     - Movimento Puro com aporte do próprio mês antes da entrada:
       `eh_negativo_por_aporte=True`, `eh_dia_negativo=False` (informativo roxo).
     - Modo Com Saldo mantém abatimento bancário real positivo.
  4. Contraste WCAG AA (>= 4.5:1) da cor roxa em Dark Mode e Light Mode.
=============================================================================
"""
from __future__ import annotations

import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.potes import (
    Pote,
    calcular_mes_competencia,
    descrever_competencia_pote6,
    eh_lancamento_investimento,
    eh_pote_investimento,
    obter_pote_investimento,
)
from core.theme_tokens import cor_investimento_adaptativa
from services.supabase_client import (
    _calcular_acumulados_calendario,
    calcular_protecao_fluxo_caixa,
    recalcular_modo_calendario,
)
from views.widgets.calendario_raio_x import (
    calcular_raio_x_dia,
    montar_texto_tooltip_raio_x,
)
from views.widgets.competencia_pote6_widget import CompetenciaPote6Selector


def _wcag_contrast_ratio(hex1: str, hex2: str) -> float:
    def _lum(h: str) -> float:
        h = h.lstrip("#")
        vals = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    l1, l2 = sorted((_lum(hex1), _lum(hex2)), reverse=True)
    return (l1 + 0.05) / (l2 + 0.05)


def test_regra_de_ouro_posicao_6_com_pote_renomeado():
    potes_custom = [
        {"id": "p1", "posicao": 1, "nome": "Moradia", "percentual": 35},
        {"id": "p2", "posicao": 2, "nome": "Rotina", "percentual": 15},
        {"id": "p3", "posicao": 3, "nome": "Sonhos", "percentual": 10},
        {"id": "p4", "posicao": 4, "nome": "Diversão", "percentual": 20},
        {"id": "p5", "posicao": 5, "nome": "Estudos", "percentual": 5},
        {"id": "p6", "posicao": 6, "nome": "Aposentadoria", "percentual": 15},
    ]
    assert obter_pote_investimento(potes_custom)["id"] == "p6"
    assert eh_pote_investimento("p6", potes_custom) is True
    for pid in ("p1", "p2", "p3", "p4", "p5"):
        assert eh_pote_investimento(pid, potes_custom) is False

    # Lançamento no Pote 6 renomeado para "Aposentadoria" (mesmo com subtipo genérico "Despesa")
    lanc_p6 = {
        "tipo": "Despesa",
        "subtipo": "Despesa",
        "pote_id": "p6",
        "pote_posicao": 6,
        "pote_nome": "Aposentadoria",
        "valor": 230.22,
    }
    assert eh_lancamento_investimento(lanc_p6, potes_custom) is True

    # Lançamento no Pote 4 com nome contendo "Liberdade" NÃO deve ser tratado como Pote 6
    lanc_p4_pegadinha = {
        "tipo": "Despesa",
        "subtipo": "Despesa",
        "pote_id": "p4",
        "pote_posicao": 4,
        "pote_nome": "Liberdade de Gastar",
        "valor": 50.0,
    }
    assert eh_lancamento_investimento(lanc_p4_pegadinha, potes_custom) is False


def test_seletor_competencia_3_pilulas_e_legenda():
    dt_02_12 = date(2026, 12, 2)
    sel = CompetenciaPote6Selector(data_ref=dt_02_12, visible=True)

    # Padrão: Este mês (None no banco)
    assert sel.modo == "este_mes"
    assert sel.competencia_mes is None
    assert len(sel.row_pilulas.controls) == 3
    assert "02/12" in sel.lbl_legenda.value and "Dez/2026" in sel.lbl_legenda.value

    # Selecionar Sobra de Novembro
    sel._selecionar_modo("mes_anterior")
    assert sel.modo == "mes_anterior"
    assert sel.competencia_mes == date(2026, 11, 1)
    assert "Nov/2026" in sel.lbl_legenda.value
    assert "sem consumir seu Caixa Livre" in sel.lbl_legenda.value
    assert sel.row_outro_mes.visible is False

    # Selecionar Outro mês...
    sel._selecionar_modo("outro_mes")
    assert sel.row_outro_mes.visible is True
    sel.dd_mes_custom.value = "10"
    sel.dd_ano_custom.value = "2026"
    sel._ao_mudar_custom()
    assert sel.competencia_mes == date(2026, 10, 1)
    assert "Out/2026" in sel.lbl_legenda.value

    # Ocultar ao trocar para Potes 1..5 -> some e reseta competência
    sel.definir_visivel(False, resetar_se_oculto=True, atualizar_ui=False)
    assert sel.visible is False
    assert sel.competencia_mes is None
    assert sel.modo == "este_mes"


def test_calendario_dezembro_aporte_competencia_novembro_sem_falso_negativo():
    # Cenário real de Dezembro/2026:
    # 02/12: Aporte R$ 300,00 (Pote 6 "Aposentadoria", comp Nov/2026) + Fatura paga R$ 25,96
    # 07/12: Salário R$ 2.580,59 + Dados Móveis R$ 69,94
    # 15/12: Aluguel R$ 1.260,00
    dias = [
        {
            "data": "2026-12-02",
            "dia": 2,
            "mes": 12,
            "ano": 2026,
            "no_mes_atual": True,
            "no_periodo_filtro": True,
            "total_receitas": 0.0,
            "total_despesas": 325.96,
            "despesas_conta": 300.00,
            "despesas_cartao": 25.96,
            "qtd_lancamentos": 2,
            "lancamentos": [
                {
                    "id": "inv-1",
                    "tipo": "Despesa",
                    "subtipo": "Investimento",
                    "status": "Pago",
                    "valor": 300.00,
                    "descricao": "Investimento Mensal",
                    "pote_posicao": 6,
                    "pote_nome": "Aposentadoria",
                    "competencia_mes": "2026-11-01",
                },
                {
                    "id": "fat-nov",
                    "tipo": "Despesa",
                    "subtipo": "Despesa",
                    "status": "Pago",
                    "valor": 25.96,
                    "descricao": "Uber",
                    "cartao_id": "crt-1",
                    "data_vencimento": "2026-11-30",
                    "pote_posicao": 4,
                },
            ],
        },
        {
            "data": "2026-12-07",
            "dia": 7,
            "mes": 12,
            "ano": 2026,
            "no_mes_atual": True,
            "no_periodo_filtro": True,
            "total_receitas": 2580.59,
            "total_despesas": 69.94,
            "despesas_conta": 69.94,
            "despesas_cartao": 0.0,
            "qtd_lancamentos": 2,
            "lancamentos": [
                {"id": "rec-1", "tipo": "Receita", "valor": 2580.59, "descricao": "Salário"},
                {"id": "desp-1", "tipo": "Despesa", "valor": 69.94, "descricao": "Dados Móveis", "pote_posicao": 2},
            ],
        },
        {
            "data": "2026-12-15",
            "dia": 15,
            "mes": 12,
            "ano": 2026,
            "no_mes_atual": True,
            "no_periodo_filtro": True,
            "total_receitas": 0.0,
            "total_despesas": 1260.00,
            "despesas_conta": 1260.00,
            "despesas_cartao": 0.0,
            "qtd_lancamentos": 1,
            "lancamentos": [
                {"id": "desp-2", "tipo": "Despesa", "valor": 1260.00, "descricao": "Aluguel", "pote_posicao": 1},
            ],
        },
    ]

    pacote = {
        "mes": 12,
        "ano": 2026,
        "filtro_inicio": "2026-12-01",
        "filtro_fim": "2026-12-31",
        "grid_inicio": "2026-11-29",
        "grid_fim": "2027-01-09",
        "saldo_contas_consolidado": 233.50,
        "kpis": {"receitas_mes": 2580.59, "despesas_mes": 1655.90, "resultado_mes": 924.69},
        "dias": dias,
    }

    # 1. Modo Movimento Puro ('isolado')
    recalcular_modo_calendario(pacote, "isolado", saldo_contas=233.50)
    acum = pacote["acumulados_por_dia"]
    prot = pacote["protecao_fluxo"]

    # Dia 02/12 reconhece R$ 300,00 como investimento (outra comp) e R$ 25,96 como consumo real do dia
    d02 = pacote["dias"][0]
    assert d02["total_investimentos"] == 300.00
    assert d02["total_despesas_consumo"] == 25.96
    assert d02["total_investimentos_outra_comp"] == 300.00
    assert d02["total_despesas_outra_comp"] == 0.0

    # Dias 2, 3, 4, 5 e 6 ficam negativos EXCLUSIVAMENTE pelos R$ -25,96 da fatura paga (nunca R$ -325,96!)
    for dia_n in range(2, 7):
        iso = f"2026-12-{dia_n:02d}"
        assert acum[iso]["despesas_total_acum"] == 25.96, f"Dia {iso} desp acum = {acum[iso]['despesas_total_acum']}"
        assert acum[iso]["despesas_conta_acum"] == 0.0, f"Dia {iso} desp conta acum = {acum[iso]['despesas_conta_acum']}"
        assert acum[iso]["saldo_acum"] == -25.96, f"Dia {iso} ficou {acum[iso]['saldo_acum']}"
        assert acum[iso]["eh_dia_negativo"] is True

    # Pior dia = R$ -25,96 em 06/12 (sem somar os R$ 300,00!)
    assert prot["menor_saldo_futuro"] == -25.96
    assert prot["data_gargalo"] == "2026-12-06"

    # Tooltip do dia 03/12/2026 confirma Despesas Acum. R$ 25,96 e SALDO ACUMULADO R$ -25,96
    d03 = {"data": "2026-12-03", "total_receitas": 0.0, "total_despesas": 0.0, "qtd_lancamentos": 0, "lancamentos": []}
    rx_03 = calcular_raio_x_dia(
        dia_info=d03,
        vencimentos_dia=[],
        data_inicio_filtro="2026-12-01",
        acumulados_por_dia=acum,
        pct_investimento=50.0,
    )
    txt_03 = montar_texto_tooltip_raio_x(rx_03)
    assert "Despesas Acum.: R$ 25,96" in txt_03
    assert "SALDO ACUMULADO: R$ -25,96" in txt_03

    # Tooltip do dia 02/12 mostra 🚀 Aporte (Comp. Nov/26): R$ 300,00 — fora do fluxo de Dez
    rx_02 = calcular_raio_x_dia(
        dia_info=d02,
        vencimentos_dia=[],
        data_inicio_filtro="2026-12-01",
        acumulados_por_dia=acum,
        pct_investimento=50.0,
    )
    txt_02 = montar_texto_tooltip_raio_x(rx_02)
    assert "Aporte (Comp. Nov/26): R$ 300,00" in txt_02
    assert "fora do fluxo de Dez" in txt_02

    # 2. Modo Com Saldo ('com_saldo'):
    # Saldo atual hoje = 233.50 (já descontou os 325.96 pagos em 02/12).
    # Logo, abertura em 01/12 = 233.50 + 325.96 = 559.46 -> após 02/12 crava em +233.50 (ZERO desconto em dobro!)
    recalcular_modo_calendario(pacote, "com_saldo", saldo_contas=233.50)
    acum_cs = pacote["acumulados_por_dia"]
    prot_cs = pacote["protecao_fluxo"]
    assert pacote["saldo_base_inicial"] == 559.46
    assert acum_cs["2026-12-01"]["saldo_acum"] == 559.46
    for dia_n in range(2, 7):
        iso = f"2026-12-{dia_n:02d}"
        assert acum_cs[iso]["saldo_acum"] == 233.50, f"Com Saldo {iso} ficou {acum_cs[iso]['saldo_acum']}"
        assert acum_cs[iso]["eh_dia_negativo"] is False
    assert prot_cs["fica_negativo_no_meio"] is False
    assert prot_cs["menor_saldo_futuro"] == 233.50


def test_calendario_aporte_mes_atual_antes_da_entrada_nao_dispara_alerta_vermelho():
    dias = [
        {
            "data": "2026-12-02",
            "dia": 2,
            "mes": 12,
            "ano": 2026,
            "no_mes_atual": True,
            "no_periodo_filtro": True,
            "total_receitas": 0.0,
            "total_despesas": 300.00,
            "despesas_conta": 300.00,
            "despesas_cartao": 0.0,
            "qtd_lancamentos": 1,
            "lancamentos": [
                {
                    "id": "inv-dez",
                    "tipo": "Despesa",
                    "subtipo": "Investimento",
                    "valor": 300.00,
                    "descricao": "Aporte de Dezembro",
                    "pote_posicao": 6,
                    "competencia_mes": None,
                },
            ],
        },
        {
            "data": "2026-12-07",
            "dia": 7,
            "mes": 12,
            "ano": 2026,
            "no_mes_atual": True,
            "no_periodo_filtro": True,
            "total_receitas": 2500.00,
            "total_despesas": 0.0,
            "despesas_conta": 0.0,
            "despesas_cartao": 0.0,
            "qtd_lancamentos": 1,
            "lancamentos": [
                {"id": "rec-dez", "tipo": "Receita", "valor": 2500.00, "descricao": "Salário"},
            ],
        },
    ]
    acum = _calcular_acumulados_calendario(
        dias, "2026-12-01", "2026-12-31", "2026-11-29", "2027-01-09", saldo_base_inicial=0.0, modo_saldo="isolado"
    )
    calcular_protecao_fluxo_caixa(dias, acum, "2026-12-01", "2026-12-31", data_ref_str="2026-12-02", pct_investimento=50.0)

    # Dias 2..6 NÃO disparam alerta vermelho; sinalizam informativo roxo `eh_negativo_por_aporte`
    for dia_n in range(2, 7):
        iso = f"2026-12-{dia_n:02d}"
        assert acum[iso]["eh_dia_negativo"] is False
        assert acum[iso]["eh_negativo_por_aporte"] is True

    rx = calcular_raio_x_dia(
        dia_info=dias[0],
        vencimentos_dia=[],
        data_inicio_filtro="2026-12-01",
        acumulados_por_dia=acum,
        pct_investimento=50.0,
    )
    assert rx["status_dia"] == "APORTE PRÉ-ENTRADA"
    assert "não é estouro de despesa" in montar_texto_tooltip_raio_x(rx)


def test_contraste_wcag_aa_dark_e_light_mode():
    # Pílula sólida com texto branco (#FFFFFF)
    cor_solido_dark = cor_investimento_adaptativa(is_dark=True, solido=True)
    cor_solido_light = cor_investimento_adaptativa(is_dark=False, solido=True)
    ratio_sol_dark = _wcag_contrast_ratio(cor_solido_dark, "#FFFFFF")
    ratio_sol_light = _wcag_contrast_ratio(cor_solido_light, "#FFFFFF")
    assert ratio_sol_dark >= 4.5, f"Contraste solid dark {cor_solido_dark} = {ratio_sol_dark:.2f} < 4.5"
    assert ratio_sol_light >= 4.5, f"Contraste solid light {cor_solido_light} = {ratio_sol_light:.2f} < 4.5"

    # Texto roxo suave sobre superfícies Dark (#0F172A) e Light (#FFFFFF)
    cor_txt_dark = cor_investimento_adaptativa(is_dark=True, solido=False)
    cor_txt_light = cor_investimento_adaptativa(is_dark=False, solido=False)
    ratio_txt_dark = _wcag_contrast_ratio(cor_txt_dark, "#0F172A")
    ratio_txt_light = _wcag_contrast_ratio(cor_txt_light, "#FFFFFF")
    assert ratio_txt_dark >= 4.5, f"Contraste text dark {cor_txt_dark} = {ratio_txt_dark:.2f} < 4.5"
    assert ratio_txt_light >= 4.5, f"Contraste text light {cor_txt_light} = {ratio_txt_light:.2f} < 4.5"
