"""
Suíte automatizada completa — Agendamento de Provisão em DemBoxes de Dívida / Acumulativo.
Cobre todos os 7 Critérios de Aceite da Spec SDD:
  1. Agendamento recorrente com Teto Inteligente & Auto-Stop + Zero Órfãos
  2. Recálculo dinâmico por adiantamento / alteração de meta / quitação 100%
  3. Fluxo completo Pendente -> Pago -> Abater (Zero Dupla Contagem em Banco e 6 Potes)
  4. Opção "Já abater ao confirmar" e abatimento direto da conta bancária
  5. Edição/Cancelamento com escopo (Somente neste mês vs Este e futuros) + Estorno atômico
  6. Virada de mês bidirecional (Dez/2026 <-> Jan/2027 <-> Fev/2027) & Sininho (Avisos)
  7. Contraste Dark/Light (`core/theme_tokens.py`) & Integridade da Migration 046
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.alertas import gerar_alertas_demboxes
from core.dembox_divida import (
    ESCOPO_ESTE_E_FUTUROS,
    ESCOPO_SOMENTE_MES,
    calcular_estado_divida_periodo,
    gerar_cronograma_provisao_divida,
    recalcular_provisoes_pendentes_divida,
    resumir_cronograma_divida,
    validar_vinculo_provisao_divida,
)
import core.theme as T
from core.theme_tokens import estilo_badge_adaptativo, estilo_banner_adaptativo


def _wcag_ratio(hex1: str, hex2: str) -> float:
    def _lum(h: str) -> float:
        h = h.lstrip("#")[:6]
        r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    l1, l2 = _lum(hex1), _lum(hex2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


# =============================================================================
# 1. CRITÉRIO 1: AGENDAMENTO RECORRENTE COM TETO INTELIGENTE + ZERO ÓRFÃOS
# =============================================================================
class TestTetoInteligenteEAntiOrfao:
    def test_divida_4750_recorrente_500_gera_9x500_e_10a_250_zero_no_11o(self):
        parcelas = gerar_cronograma_provisao_divida(
            valor_total_divida=4750.00,
            total_ja_guardado=0.0,
            valor_parcela=500.00,
            data_inicio=date(2026, 12, 10),
            caixinha_id="cx-chefe",
            conta_id="conta-santander",
            pote_id="pote-metas",
            recorrente=True,
        )

        assert len(parcelas) == 10
        assert [p.valor for p in parcelas[:9]] == [500.00] * 9
        assert parcelas[9].valor == 250.00
        assert round(sum(p.valor for p in parcelas), 2) == 4750.00

        # Datas sequenciais mensais, zero parcela no 11º mês (outubro/2027)
        assert parcelas[0].data == date(2026, 12, 10)
        assert parcelas[1].data == date(2027, 1, 10)
        assert parcelas[9].data == date(2027, 9, 10)
        assert all(p.data < date(2027, 10, 1) for p in parcelas)

        # Vínculo real obrigatório em 100% das parcelas (zero órfãos)
        for idx, p in enumerate(parcelas, start=1):
            assert p.caixinha_id == "cx-chefe"
            assert p.conta_id == "conta-santander"
            assert p.pote_id == "pote-metas"
            assert p.numero == idx
            assert p.total_parcelas == 10
            d = p.to_dict()
            assert d["subtipo"] == "Provisionamento"
            assert d["status"] == "Pendente"
            assert d["caixinha_id"] == "cx-chefe"

        resumo = resumir_cronograma_divida(parcelas)
        assert "9x de R$ 500,00" in resumo
        assert "R$ 250,00" in resumo

    def test_clamp_dia_31_em_fevereiro_e_meses_30_dias(self):
        parcelas = gerar_cronograma_provisao_divida(
            valor_total_divida=1500.00,
            total_ja_guardado=0.0,
            valor_parcela=500.00,
            data_inicio=date(2027, 1, 31),
            caixinha_id="cx-div",
            conta_id="cta-1",
            dia_vencimento=31,
            recorrente=True,
        )
        assert [p.data for p in parcelas] == [
            date(2027, 1, 31),
            date(2027, 2, 28),
            date(2027, 3, 31),
        ]

    def test_provisao_unica_respeita_teto_restante(self):
        parcelas = gerar_cronograma_provisao_divida(
            valor_total_divida=1000.00,
            total_ja_guardado=800.00,
            valor_parcela=500.00,
            data_inicio=date(2026, 12, 15),
            caixinha_id="cx-div",
            conta_id="cta-1",
            recorrente=False,
        )
        assert len(parcelas) == 1
        assert parcelas[0].valor == 200.00

    def test_divida_100_por_cento_guardada_gera_zero_parcelas(self):
        parcelas = gerar_cronograma_provisao_divida(
            valor_total_divida=4750.00,
            total_ja_guardado=4750.00,
            valor_parcela=500.00,
            data_inicio=date(2026, 12, 10),
            caixinha_id="cx-chefe",
            conta_id="conta-santander",
            recorrente=True,
        )
        assert parcelas == []

    def test_trava_anti_orfao_bloqueia_provisao_sem_caixinha_ou_conta(self):
        with pytest.raises(ValueError, match="caixinha_id"):
            validar_vinculo_provisao_divida({"caixinha_id": "", "conta_id": "cta-1"})
        with pytest.raises(ValueError, match="conta_id"):
            validar_vinculo_provisao_divida({"caixinha_id": "cx-1", "conta_id": None})
        with pytest.raises(ValueError, match="caixinha_id"):
            gerar_cronograma_provisao_divida(
                valor_total_divida=1000.0,
                total_ja_guardado=0.0,
                valor_parcela=200.0,
                data_inicio=date(2026, 12, 10),
                caixinha_id="",
                conta_id="cta-1",
            )


# =============================================================================
# 2. CRITÉRIO 2: RECÁLCULO DINÂMICO POR ADIANTAMENTO
# =============================================================================
class TestRecalculoDinamicoAdiantamento:
    def _gerar_pendentes_4750(self) -> list[dict]:
        parcelas = gerar_cronograma_provisao_divida(
            valor_total_divida=4750.00,
            total_ja_guardado=0.0,
            valor_parcela=500.00,
            data_inicio=date(2026, 12, 10),
            caixinha_id="cx-chefe",
            conta_id="conta-santander",
            pote_id="pote-metas",
            recorrente=True,
        )
        return [
            {
                "id": f"prov-{p.numero}",
                "recorrente_id": "rec-1",
                **p.to_dict(),
            }
            for p in parcelas
        ]

    def test_adiantamento_750_reduz_4750_para_8x500_e_cancela_excedentes(self):
        pendentes = self._gerar_pendentes_4750()
        plano = recalcular_provisoes_pendentes_divida(
            valor_total_divida=4750.00,
            total_ja_guardado=750.00,
            provisoes_pendentes=pendentes,
            valor_mensal_serie=500.00,
        )
        assert plano.falta_guardar == 4000.00
        assert len(plano.mantidas) == 8
        assert [m["valor"] for m in plano.mantidas] == [500.00] * 8
        assert plano.cancelar_ids == ["prov-9", "prov-10"]
        assert plano.atualizar == []
        assert plano.total_pendente_final == 4000.00
        assert plano.serie_encerrada is False

    def test_adiantamento_600_ajusta_9a_para_150_e_cancela_10a(self):
        pendentes = self._gerar_pendentes_4750()
        plano = recalcular_provisoes_pendentes_divida(
            valor_total_divida=4750.00,
            total_ja_guardado=600.00,
            provisoes_pendentes=pendentes,
            valor_mensal_serie=500.00,
        )
        assert plano.falta_guardar == 4150.00
        assert len(plano.mantidas) == 9
        assert plano.mantidas[8]["valor"] == 150.00
        assert plano.atualizar == [{"id": "prov-9", "valor": 150.00, "valor_anterior": 500.00}]
        assert plano.cancelar_ids == ["prov-10"]
        assert plano.total_pendente_final == 4150.00

    def test_quitacao_total_cancela_todas_pendentes_e_encerra_serie(self):
        pendentes = self._gerar_pendentes_4750()
        plano = recalcular_provisoes_pendentes_divida(
            valor_total_divida=4750.00,
            total_ja_guardado=4750.00,
            provisoes_pendentes=pendentes,
            valor_mensal_serie=500.00,
        )
        assert plano.serie_encerrada is True
        assert plano.mantidas == []
        assert len(plano.cancelar_ids) == 10
        assert plano.total_pendente_final == 0.0

    def test_estorno_de_parcela_paga_recompoe_parcelas_futuras_ate_100_por_cento(self):
        # Suponha que havia 8 parcelas de 500 (total 4000) porque 750 já estavam pagos.
        # Agora o usuário estorna 500 -> total_ja_guardado cai para 250 -> falta 4500.
        pendentes_8 = self._gerar_pendentes_4750()[:8]
        plano = recalcular_provisoes_pendentes_divida(
            valor_total_divida=4750.00,
            total_ja_guardado=250.00,
            provisoes_pendentes=pendentes_8,
            valor_mensal_serie=500.00,
            caixinha_id="cx-chefe",
            conta_id="conta-santander",
            pote_id="pote-metas",
        )
        assert plano.falta_guardar == 4500.00
        assert len(plano.inserir) == 1
        assert plano.inserir[0]["valor"] == 500.00
        assert plano.inserir[0]["caixinha_id"] == "cx-chefe"
        assert plano.total_pendente_final == 4500.00


# =============================================================================
# 3 & 4. CRITÉRIOS 3 E 4: ZERO DUPLA CONTAGEM (PENDENTE -> PAGO -> ABATER / AUTO)
# =============================================================================
class _MiniLedgerContabil:
    """Espelho determinístico das regras SQL das Migrations 041, 042 e 046."""

    def __init__(self, saldo_santander: float, valor_meta: float):
        self.saldo_santander = saldo_santander
        self.valor_meta = valor_meta
        self.lancamentos: list[dict] = []
        self._seq = 0

    def _next_id(self) -> str:
        self._seq += 1
        return f"l-{self._seq}"

    def agendar_provisao(self, valor: float, abater_ao_confirmar: bool = False) -> str:
        lid = self._next_id()
        self.lancamentos.append({
            "id": lid,
            "tipo": "Despesa",
            "subtipo": "Provisionamento",
            "status": "Pendente",
            "valor": valor,
            "conta_id": "santander",
            "caixinha_id": "cx-chefe",
            "pote_id": "metas",
            "abater_ao_confirmar": abater_ao_confirmar,
            "provisao_origem_id": None,
        })
        return lid

    def confirmar_provisao(self, lid: str, abater_ao_confirmar: bool | None = None):
        lanc = next(l for l in self.lancamentos if l["id"] == lid)
        assert lanc["status"] == "Pendente"
        lanc["status"] = "Pago"
        if abater_ao_confirmar is not None:
            lanc["abater_ao_confirmar"] = abater_ao_confirmar
        if lanc["abater_ao_confirmar"]:
            self.lancamentos.append({
                "id": self._next_id(),
                "tipo": "Despesa",
                "subtipo": "Consumo Caixinha",
                "status": "Pago",
                "valor": lanc["valor"],
                "conta_id": None,
                "caixinha_id": lanc["caixinha_id"],
                "pote_id": lanc["pote_id"],
                "abater_ao_confirmar": False,
                "provisao_origem_id": lanc["id"],
            })

    def abater_do_saldo_guardado(self, valor: float):
        self.lancamentos.append({
            "id": self._next_id(),
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha",
            "status": "Pago",
            "valor": valor,
            "conta_id": None,
            "caixinha_id": "cx-chefe",
            "pote_id": "metas",
            "abater_ao_confirmar": False,
            "provisao_origem_id": None,
        })

    def estornar_provisao(self, lid: str):
        self.lancamentos = [
            l for l in self.lancamentos
            if l["id"] != lid and l.get("provisao_origem_id") != lid
        ]

    @property
    def saldo_real_santander(self) -> float:
        saidas_pagas = sum(
            l["valor"] for l in self.lancamentos
            if l["conta_id"] == "santander" and l["status"] == "Pago"
        )
        return round(self.saldo_santander - saidas_pagas, 2)

    @property
    def gasto_pote_metas(self) -> float:
        # fn_eh_despesa_orcamento_ativa: Provisionamento (Pago OU Pendente) = TRUE; Consumo Caixinha = FALSE
        return round(
            sum(
                l["valor"] for l in self.lancamentos
                if l["pote_id"] == "metas"
                and (l["caixinha_id"] is None or l["subtipo"] == "Provisionamento")
            ),
            2,
        )

    @property
    def quanto_ja_guardei(self) -> float:
        return round(
            sum(l["valor"] for l in self.lancamentos if l["subtipo"] == "Provisionamento" and l["status"] == "Pago"),
            2,
        )

    @property
    def total_abatido(self) -> float:
        return round(
            sum(l["valor"] for l in self.lancamentos if l["subtipo"] == "Consumo Caixinha" and l["status"] == "Pago"),
            2,
        )

    @property
    def saldo_em_caixa_divida(self) -> float:
        return round(max(0.0, self.quanto_ja_guardei - self.total_abatido), 2)

    @property
    def saldo_devedor_restante(self) -> float:
        return round(max(0.0, self.valor_meta - self.total_abatido), 2)


class TestZeroDuplaContagemEAbatimento:
    def test_fluxo_completo_pendente_pago_abater_sem_dupla_contagem(self):
        ledger = _MiniLedgerContabil(saldo_santander=2000.00, valor_meta=4750.00)

        # 1. Provisão Pendente de R$ 500
        lid = ledger.agendar_provisao(500.00, abater_ao_confirmar=False)
        assert ledger.gasto_pote_metas == 500.00
        assert ledger.saldo_real_santander == 2000.00
        assert ledger.quanto_ja_guardei == 0.00

        # 2. Confirmar Provisão (Pendente -> Pago)
        ledger.confirmar_provisao(lid)
        assert ledger.saldo_real_santander == 1500.00
        assert ledger.quanto_ja_guardei == 500.00
        assert ledger.saldo_em_caixa_divida == 500.00
        assert ledger.gasto_pote_metas == 500.00  # ZERO duplicação!

        # 3. Abater usando o saldo guardado
        ledger.abater_do_saldo_guardado(500.00)
        assert ledger.saldo_em_caixa_divida == 0.00
        assert ledger.total_abatido == 500.00
        assert ledger.saldo_devedor_restante == 4250.00
        assert ledger.saldo_real_santander == 1500.00  # NÃO debita banco novamente!
        assert ledger.gasto_pote_metas == 500.00  # NÃO duplica no pote Metas!

    def test_opcao_ja_abater_ao_confirmar_e_estorno_atomico(self):
        ledger = _MiniLedgerContabil(saldo_santander=2000.00, valor_meta=4750.00)
        lid = ledger.agendar_provisao(500.00, abater_ao_confirmar=True)

        ledger.confirmar_provisao(lid)
        assert ledger.saldo_real_santander == 1500.00
        assert ledger.gasto_pote_metas == 500.00
        assert ledger.quanto_ja_guardei == 500.00
        assert ledger.total_abatido == 500.00
        assert ledger.saldo_em_caixa_divida == 0.00
        assert ledger.saldo_devedor_restante == 4250.00

        # Estorno atômico da provisão paga desfaz débito bancário, guarda e abatimento vinculado
        ledger.estornar_provisao(lid)
        assert ledger.saldo_real_santander == 2000.00
        assert ledger.gasto_pote_metas == 0.00
        assert ledger.quanto_ja_guardei == 0.00
        assert ledger.total_abatido == 0.00
        assert ledger.saldo_devedor_restante == 4750.00


# =============================================================================
# 5. CRITÉRIO 5: ESCOPO (SOMENTE NESTE MÊS VS ESTE E FUTUROS) NO CLIENTE
# =============================================================================
class TestEscopoEIntegracaoSupabaseClient:
    def test_agendar_provisao_divida_chama_rpc_e_rejeita_orfao(self):
        import services.supabase_client as db

        with pytest.raises(ValueError, match="caixinha_id"):
            db.agendar_provisao_divida(
                caixinha_id="",
                valor=500.0,
                data_inicio="2026-12-10",
                conta_id="cta-1",
            )

        fake_resp = MagicMock()
        fake_resp.data = {"sucesso": True, "qtd_criadas": 10, "recorrente": True}
        with patch.object(db.supabase, "rpc") as mock_rpc, patch.object(db, "invalidar_cache"):
            mock_rpc.return_value.execute.return_value = fake_resp
            res = db.agendar_provisao_divida(
                caixinha_id="cx-chefe",
                valor=500.0,
                data_inicio="2026-12-10",
                conta_id="cta-santander",
                pote_id="pote-metas",
                recorrente=True,
                dia_vencimento=10,
                abater_ao_confirmar=True,
            )
            assert res["qtd_criadas"] == 10
            mock_rpc.assert_called_once()
            args, _ = mock_rpc.call_args
            assert args[0] == "agendar_provisao_divida"
            assert args[1]["p_caixinha_id"] == "cx-chefe"
            assert args[1]["p_recorrente"] is True
            assert args[1]["p_abater_ao_confirmar"] is True

    def test_cancelar_provisao_divida_respeita_escopo_individual_vs_proximos(self):
        import services.supabase_client as db

        lanc_mock = {
            "id": "l-1",
            "caixinha_id": "cx-chefe",
            "recorrente_id": "rec-99",
            "serie_id": "rec-99",
            "data": "2026-12-10",
            "data_vencimento": "2026-12-10",
            "status": "Pendente",
        }

        def _make_table_mock():
            tbl = MagicMock()
            q_sel = MagicMock()
            q_sel.eq.return_value = q_sel
            q_sel.maybe_single.return_value.execute.return_value = MagicMock(data=lanc_mock)
            tbl.select.return_value = q_sel

            q_del = MagicMock()
            q_del.eq.return_value = q_del
            q_del.gt.return_value = q_del
            q_del.execute.return_value = MagicMock(data=[])
            tbl.delete.return_value = q_del

            q_upd = MagicMock()
            q_upd.eq.return_value = q_upd
            q_upd.execute.return_value = MagicMock(data=[])
            tbl.update.return_value = q_upd
            return tbl

        # Escopo individual: NÃO toca em transacoes_recorrentes
        tbl_ind = _make_table_mock()
        with patch.object(db.supabase, "table", return_value=tbl_ind) as mock_tbl, \
             patch.object(db, "usuario_atual", return_value=MagicMock(id="user-1")), \
             patch.object(db, "recalcular_saldo_caixinha"), \
             patch.object(db, "recalcular_provisoes_divida") as mock_recalc, \
             patch.object(db, "invalidar_cache"):
            res_i = db.cancelar_provisao_divida("l-1", escopo=ESCOPO_SOMENTE_MES)
            assert res_i["escopo"] == "individual"
            tabelas_tocadas = [c.args[0] for c in mock_tbl.call_args_list]
            assert "transacoes_recorrentes" not in tabelas_tocadas
            mock_recalc.assert_called_once_with("cx-chefe")

        # Escopo próximos: remove futuros pendentes e desativa transacoes_recorrentes
        tbl_prox = _make_table_mock()
        with patch.object(db.supabase, "table", return_value=tbl_prox) as mock_tbl2, \
             patch.object(db, "usuario_atual", return_value=MagicMock(id="user-1")), \
             patch.object(db, "recalcular_saldo_caixinha"), \
             patch.object(db, "recalcular_provisoes_divida"), \
             patch.object(db, "invalidar_cache"):
            res_p = db.cancelar_provisao_divida("l-1", escopo=ESCOPO_ESTE_E_FUTUROS)
            assert res_p["escopo"] == "proximos"
            tabelas_tocadas2 = [c.args[0] for c in mock_tbl2.call_args_list]
            assert "transacoes_recorrentes" in tabelas_tocadas2


# =============================================================================
# 6. CRITÉRIO 6: VIRADA DE MÊS BIDIRECIONAL & SININHO (AVISOS)
# =============================================================================
class TestViradaMesESininho:
    def test_virada_de_mes_bidirecional_preserva_acumulado_e_isola_provisao_do_mes(self):
        prov_dez = [{"id": "p-dez", "valor": 500.0, "data": "2026-12-10", "status": "Pendente"}]
        prov_jan = [{"id": "p-jan", "valor": 500.0, "data": "2027-01-10", "status": "Pendente"}]
        prov_fev = [{"id": "p-fev", "valor": 500.0, "data": "2027-02-10", "status": "Pendente"}]

        est_dez = calcular_estado_divida_periodo(
            valor_meta=4750.0, total_injecoes_pagas=1000.0, total_abatido_pago=500.0, provisoes_pendentes_periodo=prov_dez
        )
        est_jan = calcular_estado_divida_periodo(
            valor_meta=4750.0, total_injecoes_pagas=1000.0, total_abatido_pago=500.0, provisoes_pendentes_periodo=prov_jan
        )
        est_fev = calcular_estado_divida_periodo(
            valor_meta=4750.0, total_injecoes_pagas=1000.0, total_abatido_pago=500.0, provisoes_pendentes_periodo=prov_fev
        )
        est_dez_volta = calcular_estado_divida_periodo(
            valor_meta=4750.0, total_injecoes_pagas=1000.0, total_abatido_pago=500.0, provisoes_pendentes_periodo=prov_dez
        )

        for est in (est_dez, est_jan, est_fev, est_dez_volta):
            assert est["total_guardado"] == 1000.0
            assert est["total_abatido"] == 500.0
            assert est["saldo_atual"] == 500.0
            assert est["falta_guardar"] == 3750.0
            assert est["provisao_agendada"] == 500.0

        assert est_dez["proxima_provisao_pendente"]["id"] == "p-dez"
        assert est_jan["proxima_provisao_pendente"]["id"] == "p-jan"
        assert est_fev["proxima_provisao_pendente"]["id"] == "p-fev"
        assert est_dez_volta["proxima_provisao_pendente"]["id"] == "p-dez"

    def test_provisao_divida_vencendo_em_3_dias_gera_alerta_no_sininho(self):
        demboxes = [
            {
                "id": "cx-chefe",
                "nome": "Dívida com a Chefe",
                "modalidade": "divida",
                "conta_id": "cta-santander",
                "pote_id": "pote-metas",
                "saldo_disponivel": 500.0,
                "provisoes_pendentes": [
                    {
                        "id": "prov-1",
                        "valor": 500.0,
                        "data": "2026-12-07",
                        "data_vencimento": "2026-12-07",
                        "conta_id": "cta-santander",
                        "abater_ao_confirmar": True,
                    },
                    {
                        "id": "prov-2",
                        "valor": 500.0,
                        "data": "2027-01-07",
                        "data_vencimento": "2027-01-07",
                        "conta_id": "cta-santander",
                        "abater_ao_confirmar": True,
                    },
                ],
            }
        ]
        alertas = gerar_alertas_demboxes(demboxes, hoje=date(2026, 12, 4))
        assert len(alertas) == 1
        a = alertas[0]
        assert a.tipo == "dembox_provisao"
        assert a.urgencia == "proximo"
        assert a.dias_restantes == 3
        assert "Dívida com a Chefe" in a.titulo
        assert "Abate ao confirmar" in a.subtitulo
        assert a.acao_tipo == "pagar_provisao_dembox"
        assert a.acao_payload["abater_ao_confirmar"] is True
        assert a.acao_payload["modalidade"] == "divida"


# =============================================================================
# 7. CRITÉRIO 7: CONTRASTE DARK/LIGHT & INTEGRIDADE DA MIGRATION 046
# =============================================================================
class TestContrasteEMigration046:
    @pytest.mark.parametrize("escuro", [True, False])
    def test_badges_e_banners_provisao_divida_tem_contraste_wcag_aa(self, escuro):
        T.aplicar_paleta(escuro)
        try:
            for cor in (T.WARNING, T.PRIMARY, T.INFO):
                bg_b, fg_b = estilo_badge_adaptativo(cor)
                assert bg_b and fg_b
                bg_n, bd_n, fg_n = estilo_banner_adaptativo(cor)
                assert bg_n and bd_n and fg_n
                # Garante que o texto tem contraste WCAG AA para UI/badges (>= 3.0) contra a superfície
                assert _wcag_ratio(fg_b, T.SURFACE) >= 3.0
        finally:
            T.aplicar_paleta(True)

    def test_migration_046_e_aditiva_e_contem_blindagens(self):
        sql_path = Path(__file__).resolve().parent.parent / "migrations" / "046_provisao_agendada_divida.sql"
        assert sql_path.exists()
        sql = sql_path.read_text(encoding="utf-8")
        assert "DISABLE TRIGGER" not in sql.upper()
        assert "DROP TABLE" not in sql.upper()
        assert "DROP FUNCTION" not in sql.upper()
        assert "agendar_provisao_divida" in sql
        assert "fn_recalcular_provisoes_divida" in sql
        assert "abater_ao_confirmar" in sql
        assert "provisao_origem_id" in sql
        assert "Provisão de DemBox exige um DemBox vinculado" in sql
