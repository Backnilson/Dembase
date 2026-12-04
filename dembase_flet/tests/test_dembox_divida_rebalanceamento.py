"""
Suíte automatizada completa — Painel Interativo de Parcelas em Dívidas
+ Rebalanceamento Automático Bidirecional (Spec SDD).
Cobre todos os 6 Critérios de Aceite:
  1. Brincar com parcelas no painel (aumentar, abaixar, pular R$ 0,00, reativar)
  2. Sincronia bidirecional via Tela de Despesas (Valor)
  3. Sincronia bidirecional via Tela de Despesas (Passar para o próximo mês: cascata, acumular, mesmo mês)
  4. Preservação de mês personalizado (ex: Dezembro R$ 1.000 preservado ao baixar Janeiro)
  5. Confirmação com valor diferente + Imutabilidade de parcelas Pagas
  6. Integração RPCs no supabase_client, contraste Dark/Light e integridade da Migration 047
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.dembox_divida import (
    MODO_DESLOCAMENTO_ACUMULAR,
    MODO_DESLOCAMENTO_CASCATA,
    aplicar_ajuste_parcela_divida,
    aplicar_deslocamento_mes_parcela,
    gerar_cronograma_provisao_divida,
    montar_visao_cronograma_divida,
    rebalancear_cronograma_divida,
)
import core.theme as T
from core.theme_tokens import estilo_badge_adaptativo, estilo_banner_adaptativo


def _criar_pendentes_base(total: float, parcela: float, inicio: date = date(2027, 1, 10)) -> list[dict]:
    ps = gerar_cronograma_provisao_divida(
        valor_total_divida=total,
        total_ja_guardado=0.0,
        valor_parcela=parcela,
        data_inicio=inicio,
        caixinha_id="cx-chefe",
        conta_id="cta-santander",
        pote_id="pote-metas",
        recorrente=True,
    )
    return [
        {
            "id": f"p-{p.numero}",
            "recorrente_id": "rec-div-1",
            "valor_personalizado": False,
            **p.to_dict(),
        }
        for p in ps
    ]


# =============================================================================
# 1. CRITÉRIO 1: BRINCAR COM PARCELAS NO PAINEL (DÍVIDA R$ 2.000, BASE R$ 500)
# =============================================================================
class TestPainelInterativoParcelas:
    def test_aumentar_abaixar_e_pular_mes_mantem_100_por_cento_exato(self):
        # Início: 4 parcelas de R$ 500 (Jan, Fev, Mar, Abr/2027) = R$ 2.000
        pendentes = _criar_pendentes_base(2000.00, 500.00, date(2027, 1, 10))
        assert len(pendentes) == 4

        # 1) Aumentar Mês 1 (Jan) para R$ 1.000 -> encolhe para 3 meses (1000 + 500 + 500)
        plano1, pulados1 = aplicar_ajuste_parcela_divida(
            valor_total_divida=2000.00,
            total_ja_guardado=0.0,
            provisoes_pendentes=pendentes,
            valor_base_mensal=500.00,
            lancamento_id="p-1",
            novo_valor=1000.00,
        )
        assert [m["valor"] for m in plano1.mantidas] == [1000.00, 500.00, 500.00]
        assert plano1.cancelar_ids == ["p-4"]
        assert plano1.total_pendente_final == 2000.00
        assert pulados1 == []

        # 2) Abaixar Mês 2 (Fev) para R$ 200 -> estende adicionando R$ 300 no fim (1000 + 200 + 500 + 300)
        plano2, pulados2 = aplicar_ajuste_parcela_divida(
            valor_total_divida=2000.00,
            total_ja_guardado=0.0,
            provisoes_pendentes=plano1.mantidas,
            valor_base_mensal=500.00,
            meses_pulados=pulados1,
            lancamento_id="p-2",
            novo_valor=200.00,
            caixinha_id="cx-chefe",
            conta_id="cta-santander",
            pote_id="pote-metas",
        )
        assert [m["valor"] for m in plano2.mantidas] == [1000.00, 200.00, 500.00, 300.00]
        assert plano2.total_pendente_final == 2000.00
        # Nova parcela criada no fim possui vínculo real (zero órfãos)
        assert len(plano2.inserir) == 1
        assert plano2.inserir[0]["caixinha_id"] == "cx-chefe"
        assert plano2.inserir[0]["conta_id"] == "cta-santander"
        assert plano2.inserir[0]["data"] == "2027-04-10"

        # Atribui id sintético à nova parcela inserida para continuar a simulação
        estado_p2 = []
        for idx, it in enumerate(plano2.mantidas, start=1):
            c = dict(it)
            if not c.get("id"):
                c["id"] = f"p-novo-{idx}"
            estado_p2.append(c)

        # 3) Zerar / Pular Mês 2 (Fev = R$ 0,00) -> Fev fica em meses_pulados, ZERO pendência R$ 0,00
        plano3, pulados3 = aplicar_ajuste_parcela_divida(
            valor_total_divida=2000.00,
            total_ja_guardado=0.0,
            provisoes_pendentes=estado_p2,
            valor_base_mensal=500.00,
            meses_pulados=pulados2,
            lancamento_id="p-2",
            novo_valor=0.0,
            caixinha_id="cx-chefe",
            conta_id="cta-santander",
            pote_id="pote-metas",
        )
        assert pulados3 == ["2027-02"]
        assert "p-2" in plano3.cancelar_ids
        assert all(m["valor"] > 0 for m in plano3.mantidas)
        assert all(not m["data"].startswith("2027-02") for m in plano3.mantidas)
        assert [m["valor"] for m in plano3.mantidas] == [1000.00, 500.00, 500.00]
        assert plano3.total_pendente_final == 2000.00

        # Visão consolidada do Painel exibe Fev/2027 como 'pulado' e previsão correta
        visao = montar_visao_cronograma_divida(
            valor_total_divida=2000.00,
            total_ja_guardado=0.0,
            total_abatido=0.0,
            parcelas_pagas=[],
            parcelas_pendentes=plano3.mantidas,
            meses_pulados=pulados3,
        )
        tipos_por_mes = {l["mes_ref"]: l["tipo_linha"] for l in visao["linhas"]}
        assert tipos_por_mes["2027-01"] == "pendente"
        assert tipos_por_mes["2027-02"] == "pulado"
        assert tipos_por_mes["2027-03"] == "pendente"
        assert tipos_por_mes["2027-04"] == "pendente"
        assert "Abr/2027" in visao["previsao_quitacao_str"]
        assert "3 meses restantes" in visao["previsao_quitacao_str"]


# =============================================================================
# 2. CRITÉRIO 2: SINCRONIA BIDIRECIONAL VIA DESPESAS (AJUSTE DE VALOR)
# =============================================================================
class TestSyncBidirecionalDespesasValor:
    def test_reduzir_jan_2027_de_500_para_250_adiciona_250_no_fim_sem_orfaos(self):
        pendentes = _criar_pendentes_base(2000.00, 500.00, date(2027, 1, 10))
        plano, _ = aplicar_ajuste_parcela_divida(
            valor_total_divida=2000.00,
            total_ja_guardado=0.0,
            provisoes_pendentes=pendentes,
            valor_base_mensal=500.00,
            lancamento_id="p-1",
            novo_valor=250.00,
            caixinha_id="cx-chefe",
            conta_id="cta-santander",
            pote_id="pote-metas",
        )
        assert [m["valor"] for m in plano.mantidas] == [250.00, 500.00, 500.00, 500.00, 250.00]
        assert plano.total_pendente_final == 2000.00
        assert len(plano.inserir) == 1
        assert plano.inserir[0]["data"] == "2027-05-10"
        assert plano.inserir[0]["caixinha_id"] == "cx-chefe"
        assert plano.inserir[0]["conta_id"] == "cta-santander"


# =============================================================================
# 3. CRITÉRIO 3: SINCRONIA BIDIRECIONAL VIA DESPESAS (MUDAR DE MÊS)
# =============================================================================
class TestSyncBidirecionalDespesasData:
    def test_mover_jan_para_fev_em_cascata_pula_jan_e_desloca_todas_mais_1_mes(self):
        pendentes = _criar_pendentes_base(2000.00, 500.00, date(2027, 1, 10))
        res = aplicar_deslocamento_mes_parcela(
            provisoes_pendentes=pendentes,
            lancamento_id="p-1",
            nova_data=date(2027, 2, 10),
            modo=MODO_DESLOCAMENTO_CASCATA,
        )
        assert res["acao"] == "cascata"
        assert res["delta_meses"] == 1
        assert res["meses_pulados"] == ["2027-01"]
        datas = [p["data"] for p in res["parcelas"]]
        assert datas == ["2027-02-10", "2027-03-10", "2027-04-10", "2027-05-10"]
        assert round(sum(p["valor"] for p in res["parcelas"]), 2) == 2000.00
        assert all(p["caixinha_id"] == "cx-chefe" for p in res["parcelas"])

    def test_mover_jan_para_fev_modo_acumular_soma_em_fev_e_mantem_100_por_cento(self):
        pendentes = _criar_pendentes_base(2000.00, 500.00, date(2027, 1, 10))
        res = aplicar_deslocamento_mes_parcela(
            provisoes_pendentes=pendentes,
            lancamento_id="p-1",
            nova_data=date(2027, 2, 10),
            modo=MODO_DESLOCAMENTO_ACUMULAR,
            valor_total_divida=2000.00,
            total_ja_guardado=0.0,
            valor_base_mensal=500.00,
        )
        assert res["acao"] == "acumular"
        assert res["meses_pulados"] == ["2027-01"]
        assert "p-1" in res["removidas_ids"]
        assert [p["valor"] for p in res["parcelas"]] == [1000.00, 500.00, 500.00]
        assert res["parcelas"][0]["valor_personalizado"] is True
        assert round(sum(p["valor"] for p in res["parcelas"]), 2) == 2000.00

    def test_mudar_apenas_dia_no_mesmo_mes_nao_pula_nem_altera_valores(self):
        pendentes = _criar_pendentes_base(2000.00, 500.00, date(2027, 1, 6))
        res = aplicar_deslocamento_mes_parcela(
            provisoes_pendentes=pendentes,
            lancamento_id="p-1",
            nova_data=date(2027, 1, 15),
            modo=MODO_DESLOCAMENTO_CASCATA,
        )
        assert res["acao"] == "apenas_dia"
        assert res["meses_pulados"] == []
        assert res["parcelas"][0]["data"] == "2027-01-15"
        assert [p["valor"] for p in res["parcelas"]] == [500.00, 500.00, 500.00, 500.00]


# =============================================================================
# 4. CRITÉRIO 4: PRESERVAÇÃO DE MÊS PERSONALIZADO (EX: DEZEMBRO R$ 1.000)
# =============================================================================
class TestPreservacaoPersonalizados:
    def test_personalizar_dezembro_1000_e_baixar_janeiro_preserva_dezembro(self):
        # Dívida de R$ 6.000, base R$ 500/mês (Jan..Dez/2027 = 12 meses)
        pendentes = _criar_pendentes_base(6000.00, 500.00, date(2027, 1, 10))
        # Personaliza Dez/2027 (p-12) para R$ 1.000 (13º salário)
        plano_dez, _ = aplicar_ajuste_parcela_divida(
            valor_total_divida=6000.00,
            total_ja_guardado=0.0,
            provisoes_pendentes=pendentes,
            valor_base_mensal=500.00,
            lancamento_id="p-12",
            novo_valor=1000.00,
        )
        dez_item = next(m for m in plano_dez.mantidas if m["id"] == "p-12")
        assert dez_item["valor"] == 1000.00
        assert dez_item["valor_personalizado"] is True
        assert plano_dez.total_pendente_final == 6000.00

        # Agora baixa Jan/2027 (p-1) de R$ 500 para R$ 300 (-R$ 200)
        plano_jan, _ = aplicar_ajuste_parcela_divida(
            valor_total_divida=6000.00,
            total_ja_guardado=0.0,
            provisoes_pendentes=plano_dez.mantidas,
            valor_base_mensal=500.00,
            lancamento_id="p-1",
            novo_valor=300.00,
            caixinha_id="cx-chefe",
            conta_id="cta-santander",
            pote_id="pote-metas",
        )
        # Dez/2027 CONTINUA exatamente R$ 1.000,00!
        dez_final = next(m for m in plano_jan.mantidas if m["id"] == "p-12")
        jan_final = next(m for m in plano_jan.mantidas if m["id"] == "p-1")
        assert dez_final["valor"] == 1000.00
        assert jan_final["valor"] == 300.00
        assert plano_jan.total_pendente_final == 6000.00


# =============================================================================
# 5. CRITÉRIO 5: CONFIRMAÇÃO COM VALOR DIFERENTE + PROTEÇÃO DE PAGOS
# =============================================================================
class TestConfirmacaoValorDiferenteEImutabilidadePagos:
    def test_confirmar_menor_350_ou_maior_700_trava_pago_e_rebalanceia_futuros(self):
        # Dívida R$ 2.000, base R$ 500/mês (4 parcelas)
        pendentes = _criar_pendentes_base(2000.00, 500.00, date(2027, 1, 10))

        # Cenário A: usuário confirma Mês 1 com R$ 350 (menor que R$ 500) -> p-1 vira Pago (travado)
        # Restam 3 pendentes (p-2, p-3, p-4) e falta R$ 1.650 -> gera 500 + 500 + 500 + 150 = 1.650!
        plano_menor = rebalancear_cronograma_divida(
            valor_total_divida=2000.00,
            total_ja_guardado=350.00,
            provisoes_pendentes=pendentes[1:],
            valor_base_mensal=500.00,
            caixinha_id="cx-chefe",
            conta_id="cta-santander",
            pote_id="pote-metas",
        )
        assert [m["valor"] for m in plano_menor.mantidas] == [500.00, 500.00, 500.00, 150.00]
        assert round(350.00 + plano_menor.total_pendente_final, 2) == 2000.00

        # Cenário B: usuário confirma Mês 1 com R$ 700 (maior que R$ 500) -> falta R$ 1.300 -> 500 + 500 + 300 = 1.300!
        plano_maior = rebalancear_cronograma_divida(
            valor_total_divida=2000.00,
            total_ja_guardado=700.00,
            provisoes_pendentes=pendentes[1:],
            valor_base_mensal=500.00,
            caixinha_id="cx-chefe",
            conta_id="cta-santander",
            pote_id="pote-metas",
        )
        assert [m["valor"] for m in plano_maior.mantidas] == [500.00, 500.00, 300.00]
        assert round(700.00 + plano_maior.total_pendente_final, 2) == 2000.00

        # Visão consolidada mostra p-1 como Pago (editavel=False)
        visao = montar_visao_cronograma_divida(
            valor_total_divida=2000.00,
            total_ja_guardado=700.00,
            total_abatido=0.0,
            parcelas_pagas=[{"id": "p-1", "valor": 700.00, "data": "2027-01-10", "status": "Pago"}],
            parcelas_pendentes=plano_maior.mantidas,
        )
        linha_paga = next(l for l in visao["linhas"] if l["id"] == "p-1")
        assert linha_paga["tipo_linha"] == "pago"
        assert linha_paga["editavel"] is False


# =============================================================================
# 6. CRITÉRIO 6: CLIENTE SUPABASE, CONTRASTE DARK/LIGHT & MIGRATION 047
# =============================================================================
class TestIntegracaoClientContrasteEMigration047:
    def test_rpcs_rebalanceamento_no_supabase_client(self):
        import services.supabase_client as db

        fake = MagicMock(data={"sucesso": True})
        with patch.object(db.supabase, "rpc") as mock_rpc, patch.object(db, "invalidar_cache"):
            mock_rpc.return_value.execute.return_value = fake

            r1 = db.rebalancear_parcela_divida("cx-1", lancamento_id="l-1", novo_valor=1200.0)
            assert r1["sucesso"] is True
            assert mock_rpc.call_args_list[0].args[0] == "rebalancear_parcela_divida"

            r2 = db.deslocar_parcela_divida_mes("l-1", "2027-02-10", modo="cascata")
            assert r2["sucesso"] is True
            assert mock_rpc.call_args_list[1].args[0] == "deslocar_parcela_divida_mes"

            r3 = db.redistribuir_parcelas_divida_padrao("cx-1", valor_base=500.0)
            assert r3["sucesso"] is True
            assert mock_rpc.call_args_list[2].args[0] == "redistribuir_parcelas_divida_padrao"

    @pytest.mark.parametrize("escuro", [True, False])
    def test_tokens_painel_parcelas_dark_e_light(self, escuro):
        T.aplicar_paleta(escuro)
        try:
            for cor in (T.PRIMARY, T.INFO, T.WARNING):
                bg_b, fg_b = estilo_badge_adaptativo(cor)
                bg_n, bd_n, fg_n = estilo_banner_adaptativo(cor)
                assert bg_b and fg_b and bg_n and bd_n and fg_n
        finally:
            T.aplicar_paleta(True)

    def test_migration_047_aditiva_e_completa(self):
        sql_path = Path(__file__).resolve().parent.parent / "migrations" / "047_cronograma_flexivel_divida.sql"
        assert sql_path.exists()
        sql = sql_path.read_text(encoding="utf-8")
        assert "DISABLE TRIGGER" not in sql.upper()
        assert "DROP TABLE" not in sql.upper()
        assert "DROP FUNCTION" not in sql.upper()
        assert "valor_personalizado" in sql
        assert "meses_pulados" in sql
        assert "rebalancear_parcela_divida" in sql
        assert "deslocar_parcela_divida_mes" in sql
        assert "redistribuir_parcelas_divida_padrao" in sql
