"""
=============================================================================
DemBase v3 — test_motor_dinamico_6_potes_gps.py
Auditoria End-to-End do Novo Motor Dinâmico dos 6 Potes, Faxina Visual
do Caixa Livre, GPS de Aportes (Anti-Negativo) e Radar de Renda Extra.
=============================================================================
"""
from __future__ import annotations

import os
import sys
from decimal import Decimal
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import flet as ft
from core import potes as P
from core import storage
from services import potes_service as svc
from views.widgets.sobra_card import PainelGestaoSobra, calcular_rateio_sobra
from views.widgets.potes_cards import card_pote, secao_potes
from views.widgets import potes_config


def _mock_page():
    page = MagicMock()
    page.width = 1280
    page.height = 800
    page.session = {}
    page.update = MagicMock()
    page.show_dialog = MagicMock()
    page.pop_dialog = MagicMock()
    return page


def _coletar_textos(ctrl) -> list[str]:
    textos = []
    if ctrl is None:
        return textos
    if isinstance(ctrl, ft.Text):
        if ctrl.value:
            textos.append(str(ctrl.value))
        if getattr(ctrl, "spans", None):
            for sp in ctrl.spans:
                if getattr(sp, "text", None):
                    textos.append(str(sp.text))
    for attr in ("content", "title", "subtitle"):
        sub = getattr(ctrl, attr, None)
        if sub is not None and not isinstance(sub, str):
            textos.extend(_coletar_textos(sub))
    for attr in ("controls", "actions"):
        lst = getattr(ctrl, attr, None)
        if isinstance(lst, (list, tuple)):
            for it in lst:
                textos.extend(_coletar_textos(it))
    return textos


def _potes_dezembro_2026(gasto_prazeres: float = 40.86, gasto_liberdade: float = 0.0) -> list[dict]:
    """Cenário real de Dezembro/2026 com histórico real de Novembro/2026."""
    return [
        {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "cor": "#007AFF", "percentual": 39.93, "gasto": 1150.00, "gasto_mes_anterior": 1150.00, "qtd_transacoes": 1},
        {"id": "p2", "posicao": 2, "nome": "Dia a Dia",    "cor": "#FF69B4", "percentual": 28.40, "gasto": 434.18,  "gasto_mes_anterior": 1199.37, "qtd_transacoes": 6},
        {"id": "p3", "posicao": 3, "nome": "Metas",        "cor": "#800080", "percentual": 15.60, "gasto": 582.32,  "gasto_mes_anterior": 1524.88, "qtd_transacoes": 3},
        {"id": "p4", "posicao": 4, "nome": "Prazeres",     "cor": "#FF7A00", "percentual": 9.00,  "gasto": gasto_prazeres, "gasto_mes_anterior": 2318.93, "qtd_transacoes": 3},
        {"id": "p5", "posicao": 5, "nome": "Evolução",     "cor": "#FFD60A", "percentual": 1.00,  "gasto": 23.99,   "gasto_mes_anterior": 65.17,   "qtd_transacoes": 1},
        {"id": "p6", "posicao": 6, "nome": "Liberdade",    "cor": "#6C5CE7", "percentual": 6.07,  "gasto": gasto_liberdade, "gasto_mes_anterior": 889.04, "qtd_transacoes": 0},
    ]


def test_1_dezembro_2026_auto_ajustaveis_e_zero_retencao():
    """Checklist #1: Contas Fixas, Metas e Evolução cravam no gasto real (+R$ 0,00 retido)."""
    res = P.calcular_arquitetura_unificada_potes(
        receitas=3756.59,
        potes=_potes_dezembro_2026(),
        slider_pct_investimento=40.3,
    )
    por_pos = {p["posicao"]: p for p in res["potes"]}

    # P1, P3, P5 em modo Auto -> limite == gasto real e retido == 0,00
    assert por_pos[1]["modo_pote"] == "auto"
    assert por_pos[1]["previsto"] == 1150.00 and por_pos[1]["disponivel_retido"] == 0.0
    assert por_pos[3]["modo_pote"] == "auto"
    assert por_pos[3]["previsto"] == 582.32 and por_pos[3]["disponivel_retido"] == 0.0
    assert por_pos[5]["modo_pote"] == "auto"
    assert por_pos[5]["previsto"] == 23.99 and por_pos[5]["disponivel_retido"] == 0.0

    # Sobra do mês = 3756.59 - (1150.00 + 1199.37 + 582.32 + 23.99) = 800.91
    cl = res["caixa_livre"]
    assert abs(cl["sobra_mes"] - 800.91) < 0.01, cl
    assert abs(cl["liberdade_teto"] - 322.77) < 0.01, cl
    assert abs(cl["prazeres_teto"] - 478.14) < 0.01, cl
    assert abs(res["soma_percentuais"] - 100.0) < 0.02, res["soma_percentuais"]

    # Cards Auto NÃO exibem botão 'Liberar Sobra'
    cb = MagicMock()
    for pos_auto in (1, 3, 5):
        txts = _coletar_textos(card_pote(por_pos[pos_auto], on_liberar=cb))
        assert not any("Liberar Sobra" in t for t in txts), f"Pote {pos_auto} não deve ter Liberar Sobra: {txts}"
        assert any("Auto" in t for t in txts), txts


def test_2_dia_a_dia_base_novembro_colchao_e_edicao_rapida():
    """Checklist #2: Dia a Dia puxa Nov/2026 (R$ 1.199,37), retém colchão e permite edição rápida."""
    res = P.calcular_arquitetura_unificada_potes(
        receitas=3756.59,
        potes=_potes_dezembro_2026(),
        slider_pct_investimento=40.0,
    )
    p2 = next(p for p in res["potes"] if p["posicao"] == 2)
    assert p2["modo_pote"] == "base_anterior"
    assert p2["previsto"] == 1199.37
    assert p2["disponivel_retido"] == 765.19  # 1199.37 - 434.18
    assert res["retido_outros_potes"] == 765.19

    # Fallback para média 3m quando mês anterior == 0
    potes_sem_ant = _potes_dezembro_2026()
    potes_sem_ant[1]["gasto_mes_anterior"] = 0.0
    res_m3 = P.calcular_arquitetura_unificada_potes(
        receitas=3756.59,
        potes=potes_sem_ant,
        media_3m_dia_a_dia=950.00,
        slider_pct_investimento=40.0,
    )
    p2_m3 = next(p for p in res_m3["potes"] if p["posicao"] == 2)
    assert p2_m3["modo_pote"] == "media_3m" and p2_m3["previsto"] == 950.00

    # Edição rápida no PainelGestaoSobra (ex: ajustar para R$ 900 e depois restaurar p/ mês anterior)
    page = _mock_page()
    with patch("services.supabase_client.obter_config_caixa_livre_mes", return_value={}), \
         patch("services.supabase_client.salvar_config_dinamica_potes_mes", return_value={}):
        painel = PainelGestaoSobra(page=page, mobile=False)
        painel.atualizar_periodo(
            receitas=3756.59,
            despesas=2231.35,
            mes=12,
            ano=2098,
            resumo_potes={"potes": _potes_dezembro_2026(), "eh_mes_fechado": False},
        )
        painel.atualizar_teto_dia_a_dia(900.00)
        d_edit = painel.obter_dados_atuais()
        p2_edit = next(p for p in d_edit["potes_atualizados"] if p["posicao"] == 2)
        assert p2_edit["modo_pote"] == "manual" and p2_edit["previsto"] == 900.00
        # Sobra aumentou em R$ 299,37 (1199.37 - 900.00)!
        assert abs(d_edit["sobra_mes"] - (800.91 + 299.37)) < 0.01

        # Restaura base do mês anterior
        painel.atualizar_teto_dia_a_dia(None)
        d_rest = painel.obter_dados_atuais()
        p2_rest = next(p for p in d_rest["potes_atualizados"] if p["posicao"] == 2)
        assert p2_rest["modo_pote"] == "base_anterior" and p2_rest["previsto"] == 1199.37


def test_3_isolamento_absoluto_estouro_prazeres():
    """Checklist #3: Estouro em Prazeres JAMAIS altera Liberdade ou qualquer outro pote."""
    base = P.calcular_arquitetura_unificada_potes(
        receitas=3756.59,
        potes=_potes_dezembro_2026(gasto_prazeres=40.86),
        slider_pct_investimento=40.3,
    )
    estouro = P.calcular_arquitetura_unificada_potes(
        receitas=3756.59,
        potes=_potes_dezembro_2026(gasto_prazeres=900.00),  # Estoura R$ 478,14 em R$ 421,86!
        slider_pct_investimento=40.3,
    )

    p_base = {p["posicao"]: p for p in base["potes"]}
    p_est = {p["posicao"]: p for p in estouro["potes"]}

    # Potes 1, 2, 3, 5 e ESPECIALMENTE 6 (Liberdade) devem permanecer 100% IDÊNTICOS!
    for pos in (1, 2, 3, 5, 6):
        assert p_est[pos]["previsto"] == p_base[pos]["previsto"], f"Pote {pos} previsto mudou!"
        assert p_est[pos]["restante"] == p_base[pos]["restante"], f"Pote {pos} restante mudou!"
        assert p_est[pos]["percentual"] == p_base[pos]["percentual"], f"Pote {pos} % mudou!"

    assert estouro["caixa_livre"]["liberdade_teto"] == base["caixa_livre"]["liberdade_teto"]
    assert estouro["caixa_livre"]["liberdade_disponivel_hoje"] == base["caixa_livre"]["liberdade_disponivel_hoje"]

    # Apenas Prazeres sinaliza excedente e preserva âncora visual do mês anterior
    assert p_est[4]["excedido"] is True
    assert abs(p_est[4]["excedido_valor"] - 421.86) < 0.01
    assert estouro["caixa_livre"]["prazeres_disponivel_hoje"] == 0.0
    assert estouro["caixa_livre"]["prazeres_gasto_mes_anterior"] == 2318.93

    txts_p4 = _coletar_textos(card_pote(p_est[4]))
    assert any("acima do limite" in t for t in txts_p4), txts_p4
    assert any("2.318,93" in t for t in txts_p4), txts_p4


def test_4_gps_aportes_anti_negativo_e_radar_renda_extra():
    """Checklist #4: GPS de Aportes anti-negativo + Radar de Renda Extra (R$ 200 -> R$ 40)."""
    receitas_dez = [
        {"id": "r1", "data": "2026-12-06", "descricao": "Salario", "valor": 2580.59, "tipo_recorrencia": "fixa", "recorrente_id": "rec1"},
        {"id": "r2", "data": "2026-12-20", "descricao": "Salario(Adiantamento)", "valor": 692.00, "tipo_recorrencia": "fixa", "recorrente_id": "rec2"},
        {"id": "r3", "data": "2026-12-30", "descricao": "Vale Transporte - VT", "valor": 484.00, "tipo_recorrencia": "fixa", "recorrente_id": "rec3"},
    ]
    # Fluxo com gargalo no dia 15/12 (saldo cai para apenas R$ 50,00 antes da entrada de 20/12!)
    acumulados = {
        "2026-12-06": {"saldo_acum": 2580.59},
        "2026-12-10": {"saldo_acum": 800.00},
        "2026-12-15": {"saldo_acum": 50.00},   # Gargalo: não pode tirar R$ 100 no dia 06!
        "2026-12-20": {"saldo_acum": 742.00},
        "2026-12-25": {"saldo_acum": 400.00},
        "2026-12-30": {"saldo_acum": 884.00},
    }

    cron = P.calcular_cronograma_aportes(
        falta_guardar=300.00,
        receitas_periodo=receitas_dez,
        acumulados_por_dia=acumulados,
        mes=12,
        ano=2026,
        data_referencia="2026-12-01",
    )
    assert cron["deslocado_por_fluxo"] is True
    assert abs(cron["total_alocado"] - 300.00) < 0.01
    parcelas_map = {p["data"]: p["valor"] for p in cron["parcelas"]}
    # Dia 06/12 limitado a no máximo R$ 50,00 (para saldo no dia 15 ficar >= R$ 0,00!)
    assert parcelas_map["2026-12-06"] <= 50.00 + 0.001, parcelas_map

    # Simula dia a dia que nenhum dia do mês fica negativo após executar os aportes!
    aportes_ate = 0.0
    for dt_k in sorted(acumulados.keys()):
        aportes_ate += parcelas_map.get(dt_k, 0.0)
        saldo_pos = round(acumulados[dt_k]["saldo_acum"] - aportes_ate, 2)
        assert saldo_pos >= -0.001, f"Conta negativou em {dt_k}: saldo {saldo_pos}"

    # Simula aporte de R$ 100 já feito -> falta R$ 200 -> datas recalculam automaticamente
    cron2 = P.calcular_cronograma_aportes(
        falta_guardar=200.00,
        receitas_periodo=receitas_dez,
        acumulados_por_dia=acumulados,
        mes=12,
        ano=2026,
        data_referencia="2026-12-16",
    )
    assert abs(cron2["total_alocado"] - 200.00) < 0.01
    assert all(p["data"] >= "2026-12-16" for p in cron2["parcelas"])

    # Radar de Renda Extra: apenas receitas fixas -> lista vazia
    assert P.detectar_rendas_extras(receitas_dez, pct_sugestao=20.0) == []

    # Lança receita extra avulsa de R$ 200,00 em 15/12 -> sugere guardar R$ 40,00 (20%)
    receitas_com_extra = list(receitas_dez) + [
        {"id": "extra-200", "data": "2026-12-15", "descricao": "Freelance DJ", "valor": 200.00, "tipo_recorrencia": "unica", "recorrente_id": None}
    ]
    extras = P.detectar_rendas_extras(receitas_com_extra, pct_sugestao=20.0)
    assert len(extras) == 1
    assert extras[0]["valor"] == 200.00
    assert extras[0]["valor_sugerido"] == 40.00
    assert extras[0]["data_curta"] == "15/12"

    # Valida na UI do PainelGestaoSobra: aparece e desaparece ao dispensar!
    # Garante estado limpo para o ano sintético de teste (2097-12)
    d_loc = storage._ler_local_json()
    mapa_disp = d_loc.get("extras_dispensados_por_mes")
    if isinstance(mapa_disp, dict):
        mapa_disp.pop("2097-12", None)
        storage._salvar_local_json(d_loc)

    try:
        with patch("services.supabase_client.obter_config_caixa_livre_mes", return_value={}), \
             patch("services.supabase_client.salvar_config_dinamica_potes_mes", return_value={}):
            page = _mock_page()
            painel = PainelGestaoSobra(page=page, mobile=False)
            painel.pct_renda_extra = 20.0
            painel.atualizar_periodo(
                receitas=3956.59,
                despesas=2231.35,
                mes=12,
                ano=2097,
                resumo_potes={
                    "potes": _potes_dezembro_2026(),
                    "receitas_periodo": receitas_com_extra,
                    "eh_mes_fechado": False,
                },
                acumulados_por_dia=acumulados,
            )
            assert painel.box_radar_extra.visible is True
            txts_radar = _coletar_textos(painel.box_radar_extra)
            assert any("200,00" in t and "40,00" in t for t in txts_radar), txts_radar

            # Ao dispensar, desaparece imediatamente
            painel.dispensar_renda_extra("extra-200")
            assert painel.box_radar_extra.visible is False
    finally:
        d_clean = storage._ler_local_json()
        if isinstance(d_clean.get("extras_dispensados_por_mes"), dict):
            d_clean["extras_dispensados_por_mes"].pop("2097-12", None)
        if isinstance(d_clean.get("dia_a_dia_teto_manual_por_mes"), dict):
            d_clean["dia_a_dia_teto_manual_por_mes"].pop("2098-12", None)
        storage._salvar_local_json(d_clean)


def test_5_modal_metas_dinamico_e_mes_fechado_intacto():
    """Checklist #5: Regra unificada em meses fechados (Out/Nov 2026) + Modal Ajustar Metas."""
    # 1) Outubro/2026 (Mês fechado em déficit: Receitas 4.842,81 | Despesas 6.336,80)
    res_out = P.calcular_arquitetura_unificada_potes(
        receitas=4842.81,
        potes=[
            {"posicao": 1, "nome": "Contas Fixas", "percentual": 35.0, "gasto": 2070.88},
            {"posicao": 2, "nome": "Dia a Dia",    "percentual": 22.0, "gasto": 697.96, "gasto_mes_anterior": 201.67},
            {"posicao": 3, "nome": "Metas",        "percentual": 10.0, "gasto": 675.14},
            {"posicao": 4, "nome": "Prazeres",     "percentual": 7.0,  "gasto": 2182.39},
            {"posicao": 5, "nome": "Evolução",     "percentual": 1.0,  "gasto": 0.0},
            {"posicao": 6, "nome": "Liberdade",    "percentual": 25.0, "gasto": 710.43},
        ],
        eh_mes_fechado=True,
    )
    pm_out = {p["posicao"]: p for p in res_out["potes"]}
    assert pm_out[1]["previsto"] == 2070.88 and pm_out[1]["disponivel_retido"] == 0.0
    assert pm_out[2]["previsto"] == 697.96 and pm_out[2]["disponivel_retido"] == 0.0
    assert pm_out[3]["previsto"] == 675.14 and pm_out[3]["disponivel_retido"] == 0.0
    assert pm_out[5]["previsto"] == 0.0 and pm_out[5]["disponivel_retido"] == 0.0
    assert pm_out[6]["previsto"] == 710.43 and pm_out[6]["restante"] == 0.0
    assert pm_out[4]["previsto"] == 688.40
    assert pm_out[4]["excedido"] is True and pm_out[4]["excedido_valor"] == 1493.99

    # 2) Novembro/2026 (Mês fechado positivo: Receitas 7.634,63 | Despesas 7.303,14 -> Sobra real R$ 331,49)
    res_nov = P.calcular_arquitetura_unificada_potes(
        receitas=7634.63,
        potes=[
            {"posicao": 1, "nome": "Contas Fixas", "percentual": 35.0, "gasto": 1156.40},
            {"posicao": 2, "nome": "Dia a Dia",    "percentual": 15.0, "gasto": 1332.72},
            {"posicao": 3, "nome": "Metas",        "percentual": 10.0, "gasto": 1524.88},
            {"posicao": 4, "nome": "Prazeres",     "percentual": 20.0, "gasto": 2334.93},
            {"posicao": 5, "nome": "Evolução",     "percentual": 5.0,  "gasto": 65.17},
            {"posicao": 6, "nome": "Liberdade",    "percentual": 15.0, "gasto": 889.04},
        ],
        slider_pct_investimento=0.0,
        protecao_fluxo={"menor_saldo_futuro": 0.0, "teto_seguro_gasto": 0.0},
        travar_pelo_teto_seguro=True,
        eh_mes_fechado=True,
    )
    pm_nov = {p["posicao"]: p for p in res_nov["potes"]}
    assert pm_nov[1]["previsto"] == 1156.40 and pm_nov[1]["disponivel_retido"] == 0.0
    assert pm_nov[2]["previsto"] == 1332.72 and pm_nov[2]["disponivel_retido"] == 0.0
    assert pm_nov[3]["previsto"] == 1524.88 and pm_nov[3]["disponivel_retido"] == 0.0
    assert pm_nov[5]["previsto"] == 65.17 and pm_nov[5]["disponivel_retido"] == 0.0
    assert pm_nov[6]["previsto"] == 889.04 and pm_nov[6]["restante"] == 0.0
    assert pm_nov[4]["previsto"] == 2666.42
    assert pm_nov[4]["restante"] == 331.49 and pm_nov[4]["excedido"] is False
    assert res_nov["caixa_livre"]["prazeres_disponivel_hoje"] == 331.49
    assert res_nov["caixa_livre"]["sobra_livre_disponivel"] == 331.49
    assert res_nov["blindagem"]["tem_armadilha_fluxo"] is False

    # Modal 'Ajustar metas do mês' monta com modos Auto, botão 'Usar mês anterior' e slider '% Guardar'
    registros = [
        P.Pote(id=f"id{d['posicao']}", posicao=d["posicao"], nome=d["nome"], percentual=d["percentual"], cor=d["cor"])
        for d in P.POTES_PADRAO
    ]
    orig_load = svc.carregar_potes_com_meta_mes
    orig_ctx = svc.carregar_contexto_mes
    orig_pct = svc.obter_pct_investimento_db
    try:
        svc.carregar_potes_com_meta_mes = lambda mes=None, ano=None: (registros, False)
        svc.carregar_contexto_mes = lambda di, df, piso=1150.0: {
            "renda": 3756.59,
            "gastos": {1: 1150.0, 2: 434.18, 3: 582.32, 4: 40.86, 5: 23.99, 6: 0.0},
            "gastos_mes_anterior": {1: 1150.0, 2: 1199.37, 3: 1524.88, 4: 2318.93, 5: 65.17, 6: 889.04},
            "media_3m_dia_a_dia": 0.0,
            "qtd": {1: 1, 2: 6, 3: 3, 4: 3, 5: 1, 6: 0},
            "tem_receita": True,
            "config_dinamica": {"pct_investimento": 40.3, "personalizado_no_mes": True},
            "eh_mes_fechado": False,
        }
        svc.obter_pct_investimento_db = lambda m, a: (40.3, True)

        page = _mock_page()
        ctrl = potes_config.montar_aba_potes(page, mes=12, ano=2026, data_ini="2026-12-01", data_fim="2026-12-31")
        txts = _coletar_textos(ctrl)
        assert any("Auto" in t for t in txts), txts
        assert any("Usar mês anterior" in t and "1.199,37" in t for t in txts), txts
        assert any("Sobra do mês: R$ 800,91" in t for t in txts), txts
    finally:
        svc.carregar_potes_com_meta_mes = orig_load
        svc.carregar_contexto_mes = orig_ctx
        svc.obter_pct_investimento_db = orig_pct


if __name__ == "__main__":
    test_1_dezembro_2026_auto_ajustaveis_e_zero_retencao()
    test_2_dia_a_dia_base_novembro_colchao_e_edicao_rapida()
    test_3_isolamento_absoluto_estouro_prazeres()
    test_4_gps_aportes_anti_negativo_e_radar_renda_extra()
    test_5_modal_metas_dinamico_e_mes_fechado_intacto()
    print("[OK] TODOS OS 5 TESTES DA AUDITORIA DO NOVO MOTOR DINAMICO PASSARAM 100%!")
