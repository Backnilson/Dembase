"""
Testes do card: Blindagem de Vinculo DemBox em Recorrencias, Saneamento de Meses Futuros
e Vincular/Desvincular Caixinha.

Cobertura:
  1. Regras puras (core/dembox_vinculo): trava anti-orfao, classificacao, desvinculo, escopo.
  2. LancamentoFormState: recorrencia fixa com DemBox, mudanca de vinculo.
  3. Trava anti-orfao nos pontos de entrada (criar, editar, serie, /voz + Sininho).
  4. Desvinculo/troca recalcula o DemBox de origem (estorno no saldo).
  5. Saneamento idempotente + rede de seguranca no gerador de recorrencias.
  6. Meses futuros: despesa vinculada nao soma por cima da Provisao DemBox.
  7. Migrations 044/045: propagacao do vinculo na serie, saneamento e trava no banco.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core import dembox_vinculo as dv
from core.lancamento_state import LancamentoFormState
from services import lancamento_approval_service as approval_svc
from services import supabase_client as db
from services.voice_ai.base import VoiceUserContext

from test_dembox_motor_contabil import _Resp, _SupabaseStub, _TEST_STUB_UID


@pytest.fixture(autouse=True)
def _mock_usuario_atual_vinculo(monkeypatch):
    monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=_TEST_STUB_UID, email="stub@exemplo.com"))

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


# -----------------------------------------------------------------------------
# 1. Regras puras
# -----------------------------------------------------------------------------

def test_anti_orfao_bloqueia_caixinha_sem_dembox():
    with pytest.raises(ValueError):
        dv.validar_anti_orfao({"forma_movimentacao": "Caixinha", "caixinha_id": None})
    with pytest.raises(ValueError):
        dv.validar_anti_orfao({"forma_movimentacao": "Caixinha", "caixinha_id": "  "})


def test_anti_orfao_permite_vinculado_comum_e_provisionamento():
    dv.validar_anti_orfao({"forma_movimentacao": "Caixinha", "caixinha_id": "cx-1"})
    dv.validar_anti_orfao({"forma_movimentacao": "Pix", "caixinha_id": None})
    dv.validar_anti_orfao({"forma_movimentacao": "Caixinha", "subtipo": "Provisionamento"})
    dv.validar_anti_orfao({"descricao": "edicao parcial sem forma"})


def test_classificar_mudanca_vinculo():
    assert dv.classificar_mudanca_vinculo(None, "cx-1") == dv.VINCULAR
    assert dv.classificar_mudanca_vinculo("cx-1", "cx-2") == dv.TROCAR
    assert dv.classificar_mudanca_vinculo("cx-1", None) == dv.DESVINCULAR
    assert dv.classificar_mudanca_vinculo("cx-1", "cx-1") is None
    assert dv.classificar_mudanca_vinculo(None, None) is None
    assert dv.classificar_mudanca_vinculo("", "cx-1") == dv.VINCULAR


def test_desvinculo_exige_forma_e_conta_ou_cartao():
    assert dv.validar_desvinculo("Caixinha", "c1", None)[0] is False
    assert dv.validar_desvinculo(None, "c1", None)[0] is False
    assert dv.validar_desvinculo("Pix", None, None)[0] is False
    assert dv.validar_desvinculo("Débito", "c1", None) == (True, None)
    assert dv.validar_desvinculo("Crédito", "c1", None)[0] is False
    assert dv.validar_desvinculo("Crédito", None, "k1") == (True, None)


def test_escopo_rotulos_exatos_do_card():
    assert dv.rotulo_escopo(dv.ESCOPO_SOMENTE_ESTE) == "Aplicar somente neste mês"
    assert dv.rotulo_escopo(dv.ESCOPO_ESTE_E_FUTUROS) == "Aplicar neste e em todos os meses futuros"
    assert dv.exige_confirmacao_escopo(True, dv.DESVINCULAR) is True
    assert dv.exige_confirmacao_escopo(True, None) is False
    assert dv.exige_confirmacao_escopo(False, dv.VINCULAR) is False


# -----------------------------------------------------------------------------
# 2. Estado do formulario
# -----------------------------------------------------------------------------

def test_state_recorrencia_fixa_com_dembox_gera_modo_fixa():
    st = LancamentoFormState(tipo="Despesa", valor=57.54)
    st.mudar_forma("Caixinha")
    st.caixinha_id = "cx-moto"
    st.alternar_fixa(True)
    assert st.eh_caixinha and st.is_fixa
    assert st.modo_recorrencia() == "fixa"
    # Repetir/parcelar nao se aplica a DemBox
    st.alternar_fixa(False)
    assert st.modo_recorrencia() == "unica"


def test_state_mudar_forma_para_caixinha_preserva_fixa():
    st = LancamentoFormState(tipo="Despesa", valor=10)
    st.alternar_fixa(True)
    st.mudar_forma("Caixinha")
    assert st.is_fixa is True
    assert st.is_repetir is False


def test_state_mudanca_vinculo_vincular_trocar_desvincular():
    st = LancamentoFormState(tipo="Despesa", valor=10)
    st.caixinha_id_original = "cx-a"
    st.mudar_forma("Caixinha")
    st.caixinha_id = "cx-a"
    assert st.mudanca_vinculo is None
    st.caixinha_id = "cx-b"
    assert st.mudanca_vinculo == dv.TROCAR
    st.mudar_forma("Pix")  # desvincula
    assert st.caixinha_id is None
    assert st.mudanca_vinculo == dv.DESVINCULAR

    novo = LancamentoFormState(tipo="Despesa", valor=10)
    novo.mudar_forma("Caixinha")
    novo.caixinha_id = "cx-a"
    assert novo.mudanca_vinculo == dv.VINCULAR


def test_state_desvinculo_exige_conta():
    st = LancamentoFormState(tipo="Despesa", valor=10, categoria_id="cat", regra="Essencial")
    st.caixinha_id_original = "cx-a"
    st.mudar_forma("Pix")
    ok, msg = st.validar()
    assert ok is False and "conta" in msg.lower()
    st.conta_id = "conta-santander"
    assert st.validar()[0] is True


# -----------------------------------------------------------------------------
# 3. Trava anti-orfao nos pontos de entrada
# -----------------------------------------------------------------------------

def test_sanitizar_dembox_rejeita_orfao():
    with pytest.raises(ValueError):
        db._sanitizar_dembox_lancamento({"forma_movimentacao": "Caixinha", "caixinha_id": None})


def test_criar_lancamento_e_recorrente_rejeitam_orfao():
    dados = {"tipo": "Despesa", "forma_movimentacao": "Caixinha", "valor": 10, "descricao": "x"}
    with patch.object(db, "supabase", MagicMock()), patch.object(
        db, "usuario_atual", return_value=SimpleNamespace(id=_TEST_STUB_UID)
    ):
        with pytest.raises(ValueError):
            db.criar_lancamento(dict(dados))
        with pytest.raises(ValueError):
            db.criar_lancamento_recorrente(dict(dados), modo="fixa")


def test_atualizar_lancamento_e_serie_rejeitam_orfao():
    dados = {"forma_movimentacao": "Caixinha", "caixinha_id": None}
    with patch.object(db, "supabase", MagicMock()):
        with pytest.raises(ValueError):
            db.atualizar_lancamento("l1", dict(dados))
        with pytest.raises(ValueError):
            db.atualizar_serie("s1", dict(dados), a_partir_de="2027-01-01")


def test_aprovacao_voz_sininho_rejeita_caixinha_sem_dembox():
    dados = {
        "tipo": "Despesa",
        "valor": 25.0,
        "data": "2026-12-10",
        "descricao": "Garagem",
        "forma_movimentacao": "Caixinha",
        "caixinha_id": None,
        "categoria_id": "cat",
    }
    ctx = VoiceUserContext(categorias=[{"id": "cat", "nome": "Moto", "tipo": "Despesa"}])
    with pytest.raises(ValueError):
        approval_svc._montar_payload_canonico(dados, ctx)

# -----------------------------------------------------------------------------
# 4. Desvinculo / troca recalcula o DemBox de origem
# -----------------------------------------------------------------------------

def _stub_com_lancamento(cid_atual):
    store = {"lancamentos": [{"id": "l1", "caixinha_id": cid_atual, "status": "Pago"}]}
    return _SupabaseStub(store)


def test_desvincular_pago_recalcula_dembox_de_origem_e_grava_conta_real():
    stub = _stub_com_lancamento("cx-moto")
    dados = {"caixinha_id": None, "forma_movimentacao": "Pix", "conta_id": "conta-santander", "subtipo": "Despesa"}
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache"), \
            patch.object(db, "recalcular_saldo_caixinha") as recalc:
        db.atualizar_lancamento("l1", dados)
    recalc.assert_called_once_with("cx-moto")
    row = stub.store["lancamentos"][0]
    assert row["caixinha_id"] is None
    assert row["conta_id"] == "conta-santander"
    assert row["forma_movimentacao"] == "Pix"


def test_desvincular_pendente_recalcula_e_nao_toca_status():
    stub = _stub_com_lancamento("cx-moto")
    stub.store["lancamentos"][0]["status"] = "Pendente"
    dados = {"caixinha_id": None, "forma_movimentacao": "Débito", "conta_id": "conta-inter", "subtipo": "Despesa"}
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache"), \
            patch.object(db, "recalcular_saldo_caixinha") as recalc:
        db.atualizar_lancamento("l1", dados)
    recalc.assert_called_once_with("cx-moto")
    assert stub.store["lancamentos"][0]["status"] == "Pendente"


def test_trocar_dembox_recalcula_origem_e_destino():
    stub = _stub_com_lancamento("cx-a")
    dados = {"caixinha_id": "cx-b", "forma_movimentacao": "Caixinha", "subtipo": "Consumo Caixinha"}
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache"), \
            patch.object(db, "recalcular_saldo_caixinha") as recalc:
        db.atualizar_lancamento("l1", dados)
    chamados = {c.args[0] for c in recalc.call_args_list}
    assert chamados == {"cx-a", "cx-b"}


def test_vincular_pago_a_dembox_neutraliza_conta():
    stub = _stub_com_lancamento(None)
    stub.store["lancamentos"][0]["conta_id"] = "conta-santander"
    dados = {"caixinha_id": "cx-moto", "forma_movimentacao": "Caixinha", "conta_id": "conta-santander"}
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache"), \
            patch.object(db, "recalcular_saldo_caixinha") as recalc:
        db.atualizar_lancamento("l1", dados)
    row = stub.store["lancamentos"][0]
    assert row["caixinha_id"] == "cx-moto"
    assert row["conta_id"] is None and row["cartao_id"] is None
    assert row["subtipo"] == "Consumo Caixinha"
    recalc.assert_any_call("cx-moto")


# -----------------------------------------------------------------------------
# 5. Saneamento idempotente e rede de seguranca
# -----------------------------------------------------------------------------

def _stub_rpc(respostas: dict):
    stub = _SupabaseStub({}, rpc_handler=lambda fn, p: _Resp(respostas[fn]))

    def rpc(fn_name, params=None):
        stub.rpc_calls.append((fn_name, params or {}))
        return MagicMock(execute=lambda: _Resp(respostas[fn_name]))

    stub.rpc = rpc
    return stub


def test_sanear_orfaos_invalida_caches_quando_corrige():
    stub = _stub_rpc({"fn_sanear_caixinhas_orfas": {"sucesso": True, "lancamentos_serie": 22, "series_corrigidas": 2, "orfaos_restantes": 0}})
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache") as inv:
        res = db.sanear_caixinhas_orfas()
    assert res["lancamentos_serie"] == 22
    assert stub.rpc_calls[0][0] == "fn_sanear_caixinhas_orfas"
    assert any(c.args[0] == "caixinhas" for c in inv.call_args_list)


def test_sanear_orfaos_idempotente_segunda_rodada_nao_invalida():
    stub = _stub_rpc({"fn_sanear_caixinhas_orfas": {"sucesso": True, "lancamentos_serie": 0, "series_corrigidas": 0, "lancamentos_inferidos": 0, "orfaos_restantes": 0}})
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache") as inv:
        res = db.sanear_caixinhas_orfas()
    assert res["orfaos_restantes"] == 0
    inv.assert_not_called()


def test_sanear_orfaos_nunca_quebra_o_app():
    stub = MagicMock()
    stub.rpc.side_effect = RuntimeError("rede")
    with patch.object(db, "supabase", stub):
        assert db.sanear_caixinhas_orfas()["sucesso"] is False


def test_gerador_de_recorrentes_dispara_saneamento():
    stub = _stub_rpc({"gerar_lancamentos_recorrentes": {"sucesso": True, "total_gerados": 3}})
    with patch.object(db, "supabase", stub), patch.object(db, "sanear_caixinhas_orfas") as sanear:
        res = db.gerar_recorrentes_pendentes()
    assert res["total_gerados"] == 3
    sanear.assert_called_once()


# -----------------------------------------------------------------------------
# 6. Meses futuros: sem dupla contagem com a Provisao DemBox
# -----------------------------------------------------------------------------

def _store_mes(mes_prov: str, dia_a: str, dia_b: str, vinculado: bool):
    cid = "cx-moto"
    cons = lambda i, v, d, desc: {  # noqa: E731
        "id": i, "caixinha_id": cid if vinculado else None, "tipo": "Despesa",
        "subtipo": "Consumo Caixinha", "status": "Pendente", "valor": v, "data": d,
        "data_vencimento": d, "conta_id": None, "descricao": desc,
    }
    return cid, {
        "caixinhas_teto": [{
            "id": cid, "nome": "Moto", "ativo": True, "valor_meta": 400.0, "valor_guardado": 0.0,
            "valor_atual": 0.0, "valor_previsto": 0.0, "modalidade": "provisao_mensal",
        }],
        "caixinhas_teto_movimentacoes": [],
        "lancamentos": [
            {
                "id": f"prov-{mes_prov}", "caixinha_id": cid, "tipo": "Despesa", "subtipo": "Provisionamento",
                "status": "Pendente", "valor": 400.0, "data": f"{mes_prov}-05", "data_vencimento": f"{mes_prov}-05",
                "conta_id": "conta-santander", "descricao": "Provisão DemBox · Moto",
            },
            cons("c1", 57.54, dia_a, "Seguro - Moto"),
            cons("c2", 110.0, dia_b, "Garagem Moto"),
        ],
    }


@pytest.mark.parametrize("mes", ["2026-12", "2027-01", "2027-02"])
def test_meses_futuros_vinculados_tem_mesmo_comportamento_de_dezembro(mes):
    cid, store = _store_mes(mes, f"{mes}-26", f"{mes}-10", vinculado=True)
    with patch.object(db, "supabase", _SupabaseStub(store)), patch.object(db, "invalidar_cache"):
        item = db.listar_caixinhas(forcar_atualizacao=True)[0]
    assert item["provisao_agendada"] == pytest.approx(400.0)
    assert item["valor_previsto"] == pytest.approx(167.54)  # 57,54 + 110,00 absorvidos pela provisao
    assert item["valor_consumido"] == pytest.approx(0.0)


def test_orfaos_nao_sao_atribuidos_ao_dembox_motivo_do_saneamento():
    """Documenta o defeito: sem vinculo real o motor nao enxerga os consumos no DemBox."""
    cid, store = _store_mes("2027-01", "2027-01-26", "2027-01-10", vinculado=False)
    with patch.object(db, "supabase", _SupabaseStub(store)), patch.object(db, "invalidar_cache"):
        item = db.listar_caixinhas(forcar_atualizacao=True)[0]
    assert item["valor_previsto"] == pytest.approx(0.0)


# -----------------------------------------------------------------------------
# 7. Migrations (contrato do banco)
# -----------------------------------------------------------------------------

def _sql(nome: str) -> str:
    return (MIGRATIONS / nome).read_text(encoding="utf-8")


def test_migration_044_propaga_vinculo_na_serie_e_gerador():
    sql = _sql("044_blindagem_vinculo_dembox_recorrencias.sql")
    assert "ADD COLUMN IF NOT EXISTS caixinha_id" in sql
    gerador = sql.split("gerar_lancamentos_recorrentes", 1)[1].split("$function$;", 1)[0]
    assert "rec.caixinha_id" in gerador
    assert "'Consumo Caixinha'" in gerador and "'Caixinha'" in gerador
    assert "hora, quantidade, caixinha_id" in sql  # criar_lancamento_com_recorrencia grava no modelo


def test_migration_044_saneamento_idempotente_e_trava():
    sql = _sql("044_blindagem_vinculo_dembox_recorrencias.sql")
    assert "fn_sanear_caixinhas_orfas" in sql
    assert "t.caixinha_id IS NULL" in sql and "l.caixinha_id IS NULL" in sql  # so toca orfaos/series sem vinculo
    assert "HAVING count(DISTINCT r.caixinha_id) = 1" in sql  # nunca infere de forma ambigua
    assert "trg_bloquear_caixinha_orfa" in sql and "check_violation" in sql
    assert not re.search(r"DISABLE TRIGGER|DROP TABLE", sql)


def test_migration_045_atualizar_serie_suporta_vinculo_e_escopo():
    sql = _sql("045_atualizar_serie_vinculo_dembox.sql")
    assert "p_dados ? 'caixinha_id'" in sql
    assert "p_a_partir_de IS NULL OR data >= p_a_partir_de" in sql
    assert "caixinha_id = CASE WHEN v_tem_cx THEN v_cx ELSE caixinha_id END" in sql  # modelo recorrente
    assert "check_violation" in sql
    assert "OLD.caixinha_id IS DISTINCT FROM NEW.caixinha_id" in sql  # trigger dispara no desvinculo para NULL


# -----------------------------------------------------------------------------
# 8. UI: escopo, botao Desvincular, sinalizacao de orfao e contraste (Dark/Light)
# -----------------------------------------------------------------------------

def test_ui_formulario_tem_desvincular_e_usa_tokens_do_tema():
    src = (Path(__file__).resolve().parent.parent / "views" / "widgets" / "lancamento_form.py").read_text(encoding="utf-8")
    assert "Desvincular da Caixinha" in src
    bloco = src.split("self.btn_desvincular_caixinha = ft.TextButton(", 1)[1].split("self.row_caixinha = ft.Column(", 1)[0]
    assert "T.ERROR" in bloco and "T.TEXT_PRIMARY" in bloco
    assert not re.search(r"#[0-9a-fA-F]{6}", bloco)  # sem cores hardcoded: segue Dark/Light


def test_ui_lista_sinaliza_caixinha_orfa_com_token_adaptativo():
    src = (Path(__file__).resolve().parent.parent / "views" / "widgets" / "report" / "transaction_list.py").read_text(encoding="utf-8")
    assert "Sem DemBox · Vincular" in src
    assert "Sem DemBox" in src
    assert "Caixinha sem DemBox vinculado" in src


def test_ui_dialogo_de_serie_usa_rotulos_de_escopo_do_card():
    src = (Path(__file__).resolve().parent.parent / "views" / "widgets" / "lancamento_sheet.py").read_text(encoding="utf-8")
    assert "rotulo_escopo(ESCOPO_SOMENTE_ESTE)" in src
    assert "rotulo_escopo(ESCOPO_ESTE_E_FUTUROS)" in src
    assert "state.mudanca_vinculo" in src
    assert "caixinha_id_original" in src


