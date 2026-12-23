"""
Testes unitários e de integração mockada do CARD #2: Motor Contábil de DemBoxes.

Cobertura:
  1. Bug 1 — Pendente preservado em DemBox (LancamentoFormState + LancamentoApprovalService)
  2. Bug 2 — 4 Métricas, separação Previsto vs Consumido e Saldo Negativo permitido
  3. Bug 3 — Sanitização contra vínculo fantasma com Conta Bancária/Cartão
  4. Bug 4 — Subtotal do dia nos Relatórios incluindo consumo de DemBox
  5. Gestão de Saldo & Virada Bidirecional de Mês (transferir, virar mês, cobrir)
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from core.lancamento_state import LancamentoFormState
from services import lancamento_approval_service as approval_svc
from services import supabase_client as db
from services.voice_ai.base import VoiceUserContext


# =============================================================================
# Helpers de Stub para o cliente Supabase
# =============================================================================

class _Resp:
    def __init__(self, data):
        self.data = data


class _QueryStub:
    """Simula encadeamento PostgREST (.select/.eq/.in_/.order/.maybe_single/.insert/.update/.execute)."""

    def __init__(self, table_name: str, store: dict, inserts: list, updates: list):
        self._table = table_name
        self._store = store
        self._inserts = inserts
        self._updates = updates
        self._filters: list[tuple[str, str, object]] = []
        self._maybe_single = False
        self._op = "select"
        self._payload = None

    def select(self, *_args, **_kwargs):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def eq(self, col, val):
        self._filters.append(("eq", col, val))
        return self

    def neq(self, col, val):
        self._filters.append(("neq", col, val))
        return self

    def in_(self, col, vals):
        self._filters.append(("in", col, list(vals)))
        return self

    def gte(self, col, val):
        self._filters.append(("gte", col, val))
        return self

    def lte(self, col, val):
        self._filters.append(("lte", col, val))
        return self

    def lt(self, col, val):
        self._filters.append(("lt", col, val))
        return self

    def order(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def delete(self):
        self._op = "delete"
        return self

    def maybe_single(self):
        self._maybe_single = True
        return self

    def execute(self):
        if self._op == "insert":
            self._inserts.append((self._table, self._payload))
            rows = self._payload if isinstance(self._payload, list) else [self._payload]
            inserted = []
            for idx, r in enumerate(rows):
                item = dict(r) if isinstance(r, dict) else r
                if isinstance(item, dict) and not item.get("id"):
                    item["id"] = f"{self._table}-auto-{len(self._store.get(self._table, [])) + idx + 1}"
                inserted.append(item)
            self._store.setdefault(self._table, []).extend(inserted)
            return _Resp(inserted)

        if self._op == "delete":
            rows = self._store.get(self._table, [])
            matched = self._apply_filters(rows)
            self._store[self._table] = [r for r in rows if r not in matched]
            return _Resp(matched)

        if self._op == "update":
            self._updates.append((self._table, self._payload, list(self._filters)))
            matched = self._apply_filters(self._store.get(self._table, []))
            for row in matched:
                if isinstance(self._payload, dict):
                    row.update(self._payload)
            return _Resp(matched)

        rows = self._apply_filters(self._store.get(self._table, []))
        if self._maybe_single:
            return _Resp(rows[0] if rows else None)
        return _Resp(rows)

    def _apply_filters(self, rows: list[dict]) -> list[dict]:
        out = []
        for r in rows:
            ok = True
            for op, col, val in self._filters:
                rv = r.get(col)
                if op == "eq" and rv != val:
                    ok = False
                    break
                if op == "neq" and rv == val:
                    ok = False
                    break
                if op == "in" and rv not in val:
                    ok = False
                    break
                if op == "gte" and (rv is None or str(rv) < str(val)):
                    ok = False
                    break
                if op == "lte" and (rv is None or str(rv) > str(val)):
                    ok = False
                    break
                if op == "lt" and (rv is None or str(rv) >= str(val)):
                    ok = False
                    break
            if ok:
                out.append(r)
        return out


_TEST_STUB_UID = "u-test-stub"


@pytest.fixture(autouse=True)
def _mock_usuario_atual_dembox(monkeypatch):
    monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=_TEST_STUB_UID, email="stub@exemplo.com"))


class _SupabaseStub:
    def __init__(self, store: dict, rpc_handler=None):
        for _rows in store.values():
            if isinstance(_rows, list):
                for _r in _rows:
                    if isinstance(_r, dict):
                        _r.setdefault("user_id", _TEST_STUB_UID)
        self.store = store
        self.inserts: list = []
        self.updates: list = []
        self.rpc_calls: list = []
        self._rpc_handler = rpc_handler

    def table(self, name: str):
        return _QueryStub(name, self.store, self.inserts, self.updates)

    def rpc(self, fn_name: str, params: dict | None = None):
        self.rpc_calls.append((fn_name, params or {}))
        handler = self._rpc_handler

        class _RpcExec:
            def execute(self_inner):
                if handler is not None:
                    return handler(fn_name, params or {})
                raise RuntimeError(f"RPC {fn_name} indisponível no stub (força fallback Python)")

        return _RpcExec()


# =============================================================================
# 1. BUG 1 — Pendente preservado em DemBox
# =============================================================================

def test_bug1_lancamento_state_mudar_forma_dembox_data_futura_preserva_pendente():
    futuro = date(2026, 12, 26)
    st = LancamentoFormState(
        tipo="Despesa",
        valor=57.54,
        data_selecionada=futuro,
        conta_id="conta-santander",
        cartao_id="cartao-1",
    )
    st.mudar_forma("Caixinha")

    assert st.eh_caixinha is True
    assert st.status_pago is False
    assert st.conta_id is None
    assert st.cartao_id is None
    assert st.subtipo == "Consumo Caixinha"


def test_bug1_lancamento_state_status_manual_pendente_preservado_em_dembox():
    st = LancamentoFormState(
        tipo="Despesa",
        valor=110.00,
        data_selecionada=date.today(),
        conta_id="conta-santander",
    )
    st.tocar_switch_status(False)
    st.mudar_forma("Caixinha")

    assert st.status_pago is False
    assert st.status_manual is True
    assert st.conta_id is None


def test_bug1_approval_service_preserva_pendente_em_dembox():
    pote_id = "2df4dd2f-4353-42cc-a5c9-8983085a5301"
    cat_id = "11111111-1111-1111-1111-111111111111"
    cx_id = "22222222-2222-2222-2222-222222222222"
    ctx = VoiceUserContext(
        potes=[{"id": pote_id, "nome": "Contas Fixas", "posicao": 1, "regra": "Essencial"}],
        categorias=[{"id": cat_id, "nome": "Moradia", "tipo": "Despesa"}],
        caixinhas=[{"id": cx_id, "nome": "Energia"}],
    )

    dados = {
        "tipo": "Despesa",
        "valor": 57.54,
        "data": "2026-12-26",
        "descricao": "Conta de luz",
        "forma_movimentacao": "Caixinha",
        "caixinha_id": cx_id,
        "conta_id": "conta-fantasma-santander",
        "categoria_id": cat_id,
        "pote_id": pote_id,
        "status": "Pendente",
    }

    dados_db, _modo, _valor_modo, _qtd, eh_cred, eh_rec, cx_final = approval_svc._montar_payload_canonico(
        dados, ctx, origem="voz"
    )

    assert eh_cred is False
    assert eh_rec is False
    assert cx_final == cx_id
    assert dados_db["status"] == "Pendente"
    assert dados_db["conta_id"] is None
    assert dados_db["cartao_id"] is None
    assert dados_db["forma_movimentacao"] == "Caixinha"
    assert dados_db["subtipo"] == "Consumo Caixinha"


# =============================================================================
# 2. BUG 2 — 4 Métricas + Separação Previsto vs Consumido + Saldo Negativo
# =============================================================================

def _rodar_recalculo_com_stub(movimentacoes: list[dict], lancamentos: list[dict], meta: float = 400.0):
    cid = "cx-energia"
    store = {
        "caixinhas_teto": [
            {
                "id": cid,
                "nome": "Energia",
                "ativo": True,
                "valor_meta": meta,
                "valor_guardado": 0.0,
                "valor_atual": 0.0,
                "valor_previsto": 0.0,
                "modalidade": "provisao_mensal",
            }
        ],
        "caixinhas_teto_movimentacoes": list(movimentacoes),
        "lancamentos": list(lancamentos),
    }
    stub = _SupabaseStub(store)
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache"):
        res = db.recalcular_saldo_caixinha(cid)
        lista = db.listar_caixinhas(forcar_atualizacao=True)
        resumo = db.obter_resumo_caixinhas(forcar_atualizacao=True)
    return res, lista, resumo


def test_bug2_cenario_positivo_provisionar_e_pagar():
    res, lista, resumo = _rodar_recalculo_com_stub(
        movimentacoes=[{"caixinha_id": "cx-energia", "tipo": "injecao", "valor": 400.0, "data": "2026-12-01"}],
        lancamentos=[
            {
                "caixinha_id": "cx-energia",
                "tipo": "Despesa",
                "subtipo": "Consumo Caixinha",
                "status": "Pago",
                "valor": 57.54,
                "data": "2026-12-10",
            }
        ],
    )

    assert res["saldo_atual"] == pytest.approx(342.46)
    assert res["saldo_disponivel"] == pytest.approx(342.46)
    assert res["valor_consumido"] == pytest.approx(57.54)
    assert res["valor_previsto"] == pytest.approx(0.0)

    item = lista[0]
    assert item["saldo_disponivel"] == pytest.approx(342.46)
    assert item["valor_consumido"] == pytest.approx(57.54)
    assert item["valor_previsto"] == pytest.approx(0.0)
    assert resumo["total_consumido"] == pytest.approx(57.54)
    assert resumo["total_previsto"] == pytest.approx(0.0)


def test_bug2_cenario_pendente_separa_previsto_de_consumido():
    res, lista, resumo = _rodar_recalculo_com_stub(
        movimentacoes=[],
        lancamentos=[
            {
                "caixinha_id": "cx-energia",
                "tipo": "Despesa",
                "subtipo": "Consumo Caixinha",
                "status": "Pendente",
                "valor": 57.54,
                "data": "2026-12-26",
            },
            {
                "caixinha_id": "cx-energia",
                "tipo": "Despesa",
                "subtipo": "Consumo Caixinha",
                "status": "Pendente",
                "valor": 110.00,
                "data": "2026-12-28",
            },
        ],
    )

    assert res["valor_previsto"] == pytest.approx(167.54)
    assert res["valor_consumido"] == pytest.approx(0.0)
    assert res["saldo_disponivel"] == pytest.approx(0.0)

    item = lista[0]
    assert item["valor_previsto"] == pytest.approx(167.54)
    assert item["valor_consumido"] == pytest.approx(0.0)
    assert item["saldo_disponivel"] == pytest.approx(0.0)
    assert resumo["total_previsto"] == pytest.approx(167.54)
    assert resumo["total_consumido"] == pytest.approx(0.0)


def test_bug2_cenario_negativo_permite_saldo_negativo():
    res, lista, _resumo = _rodar_recalculo_com_stub(
        movimentacoes=[],
        lancamentos=[
            {
                "caixinha_id": "cx-energia",
                "tipo": "Despesa",
                "subtipo": "Consumo Caixinha",
                "status": "Pago",
                "valor": 57.54,
                "data": "2026-12-26",
            }
        ],
    )

    assert res["saldo_disponivel"] == pytest.approx(-57.54)
    assert res["saldo_atual"] == pytest.approx(-57.54)
    assert res["valor_consumido"] == pytest.approx(57.54)
    assert res["valor_previsto"] == pytest.approx(0.0)

    item = lista[0]
    assert item["saldo_disponivel"] == pytest.approx(-57.54)
    assert item["valor_consumido"] == pytest.approx(57.54)


# =============================================================================
# 3. BUG 3 — Vínculo Fantasma com Conta Bancária
# =============================================================================

def test_bug3_sanitizar_limpa_conta_em_consumo_e_preserva_em_provisionamento():
    consumo = {
        "tipo": "Despesa",
        "caixinha_id": "cx-1",
        "forma_movimentacao": "Caixinha",
        "subtipo": "Consumo Caixinha",
        "conta_id": "conta-santander",
        "cartao_id": "cartao-xp",
        "fatura_id": "fatura-12",
    }
    db._sanitizar_dembox_lancamento(consumo)
    assert consumo["conta_id"] is None
    assert consumo["cartao_id"] is None
    assert consumo["fatura_id"] is None

    provisionamento = {
        "tipo": "Despesa",
        "caixinha_id": "cx-1",
        "forma_movimentacao": "Pix",
        "subtipo": "Provisionamento",
        "conta_id": "conta-santander",
    }
    db._sanitizar_dembox_lancamento(provisionamento)
    assert provisionamento["conta_id"] == "conta-santander"


def test_bug3_converter_lancamento_para_dembox_limpa_vinculos_fantasmas():
    store = {
        "lancamentos": [
            {
                "id": "lanc-1",
                "tipo": "Despesa",
                "valor": 57.54,
                "status": "Pendente",
                "conta_id": "conta-santander",
                "cartao_id": "cartao-xp",
                "fatura_id": "fat-1",
            }
        ],
        "caixinhas_teto": [{"id": "cx-1", "valor_meta": 200.0}],
        "caixinhas_teto_movimentacoes": [],
    }
    stub = _SupabaseStub(store)
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache"):
        res = db.converter_lancamento_para_dembox("lanc-1", "cx-1")

    assert res["sucesso"] is True
    lanc = store["lancamentos"][0]
    assert lanc["caixinha_id"] == "cx-1"
    assert lanc["subtipo"] == "Consumo Caixinha"
    assert lanc["forma_movimentacao"] == "Caixinha"
    assert lanc["conta_id"] is None
    assert lanc["cartao_id"] is None
    assert lanc["fatura_id"] is None
    # Preserva status original
    assert lanc["status"] == "Pendente"


# =============================================================================
# 4. BUG 4 — Subtotal do dia nos Relatórios
# =============================================================================

def test_bug4_subtotal_dia_relatorio_inclui_consumo_dembox():
    from views.widgets.report import transaction_list as tl_mod

    fake_page = SimpleNamespace(width=1280, overlay=[], update=lambda: None)
    capturados: list[tuple[str, float]] = []

    orig_cabecalho = tl_mod._cabecalho_dia

    def _spy_cabecalho(data_iso: str, total_dia: float):
        capturados.append((data_iso, total_dia))
        return orig_cabecalho(data_iso, total_dia)

    item_dembox = {
        "id": "l-dembox-1",
        "tipo": "Despesa",
        "subtipo": "Consumo Caixinha",
        "forma_movimentacao": "Caixinha",
        "caixinha_id": "cx-energia",
        "caixinhas_teto": {"nome": "Energia"},
        "valor": 57.54,
        "status": "Pendente",
        "data": "2026-12-26",
        "data_vencimento": "2026-12-26",
        "descricao": "Conta de Energia",
    }

    with patch.object(tl_mod, "_cabecalho_dia", side_effect=_spy_cabecalho):
        for modo in ("itens_separados", "agrupar_faturas"):
            capturados.clear()
            lista = tl_mod.TransactionList(
                page=fake_page,
                on_refresh=lambda: None,
                modo_faturas=modo,
            )
            lista._criar_card_lancamento = MagicMock(return_value=tl_mod.ft.Container())
            lista._atualizar_ui = MagicMock()
            lista.renderizar([item_dembox], total_registros=1)

            assert len(capturados) == 1, f"Esperado 1 cabeçalho de dia no modo {modo}"
            dt_key, saldo_dia = capturados[0]
            assert dt_key == "2026-12-26"
            assert saldo_dia == pytest.approx(-57.54)


# =============================================================================
# 5. Gestão de Saldo & Virada Bidirecional de Mês
# =============================================================================

def test_gestao_saldo_transferir_entre_demboxes():
    store = {
        "caixinhas_teto": [
            {"id": "cx-a", "valor_meta": 300.0},
            {"id": "cx-b", "valor_meta": 300.0},
        ],
        "caixinhas_teto_movimentacoes": [],
        "lancamentos": [],
    }
    stub = _SupabaseStub(store)
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache"):
        with pytest.raises(ValueError):
            db.transferir_entre_demboxes("cx-a", "cx-a", 50.0)
        with pytest.raises(ValueError):
            db.transferir_entre_demboxes("cx-a", "cx-b", 0.0)

        res = db.transferir_entre_demboxes("cx-a", "cx-b", 75.50, data="2026-12-15", descricao="Reforço")

    assert res["sucesso"] is True
    movs = store["caixinhas_teto_movimentacoes"]
    assert len(movs) == 2
    assert movs[0]["caixinha_id"] == "cx-a" and movs[0]["valor"] == pytest.approx(-75.50)
    assert movs[1]["caixinha_id"] == "cx-b" and movs[1]["valor"] == pytest.approx(75.50)


def test_gestao_saldo_virada_bidirecional_mes_dembox():
    store = {
        "caixinhas_teto": [{"id": "cx-a", "valor_meta": 300.0}],
        "caixinhas_teto_movimentacoes": [],
        "lancamentos": [],
    }
    stub = _SupabaseStub(store)
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache"):
        # Jogar sobra para o próximo mês
        r_ida = db.transferir_saldo_mes_dembox("cx-a", "2026-11", "2026-12", 120.0)
        # Puxar sobra de volta do mês anterior
        r_volta = db.transferir_saldo_mes_dembox("cx-a", "2026-12", "2026-11", 40.0)

    assert r_ida["sucesso"] is True
    assert r_ida["mes_origem"] == "2026-11-01"
    assert r_ida["mes_destino"] == "2026-12-01"
    assert r_volta["sucesso"] is True
    assert r_volta["mes_origem"] == "2026-12-01"
    assert r_volta["mes_destino"] == "2026-11-01"
    assert len(store["caixinhas_teto_movimentacoes"]) == 4


def test_gestao_saldo_cobrir_saldo_dembox_tres_origens():
    with (
        patch.object(db, "obter_caixinha", return_value={"id": "cx-dest", "pote_id": "pote-1"}),
        patch.object(db, "injetar_saldo_caixinha", return_value={"ok": True}) as mock_inj,
        patch.object(db, "transferir_entre_demboxes", return_value={"sucesso": True, "via": "dembox"}) as mock_trf,
        patch.object(db, "transferir_saldo_mes_dembox", return_value={"sucesso": True, "via": "mes"}) as mock_mes,
        patch.object(db, "invalidar_cache"),
    ):
        r_conta = db.cobrir_saldo_dembox("cx-dest", 57.54, origem_tipo="conta", conta_id="conta-1", data="2026-12-26")
        assert r_conta["sucesso"] is True
        assert r_conta["origem_tipo"] == "conta"
        mock_inj.assert_called_once()

        r_dembox = db.cobrir_saldo_dembox("cx-dest", 57.54, origem_tipo="dembox", caixinha_origem_id="cx-orig", data="2026-12-26")
        assert r_dembox["via"] == "dembox"
        mock_trf.assert_called_once()

        r_mes = db.cobrir_saldo_dembox("cx-dest", 57.54, origem_tipo="mes", mes_origem="2026-11", data="2026-12-26")
        assert r_mes["via"] == "mes"
        mock_mes.assert_called_once()

        with pytest.raises(ValueError):
            db.cobrir_saldo_dembox("cx-dest", 57.54, origem_tipo="invalida")


# =============================================================================
# 6. CARD #2.1 — Provisão Agendada (Pendente → Pago) em DemBoxes
# =============================================================================

def test_card21_agendamento_provisao_pendente_nao_injeta_nem_altera_saldos():
    store = {
        "caixinhas_teto": [
            {
                "id": "cx-moto",
                "nome": "Seguro - Moto",
                "ativo": True,
                "valor_meta": 400.0,
                "saldo_atual": 0.0,
                "valor_guardado": 0.0,
                "valor_atual": 0.0,
                "valor_previsto": 0.0,
                "conta_id": "conta-santander",
                "pote_id": "pote-fixos",
            }
        ],
        "contas": [{"id": "conta-santander", "nome": "Santander", "saldo_atual": 1000.0}],
        "caixinhas_teto_movimentacoes": [],
        "lancamentos": [],
    }
    stub = _SupabaseStub(store)
    with (
        patch.object(db, "supabase", stub),
        patch.object(db, "obter_caixinha", return_value=store["caixinhas_teto"][0]),
        patch.object(db, "invalidar_cache"),
    ):
        res = db.injetar_saldo_caixinha(
            caixinha_id="cx-moto",
            valor=400.0,
            conta_id="conta-santander",
            pote_id="pote-fixos",
            data_aporte="2026-12-05",
            status="Pendente",
        )

    assert res["sucesso"] is True
    assert res["agendado"] is True
    assert res["status"] == "Pendente"
    assert res["valor_agendado"] == pytest.approx(400.0)
    assert res["saldo_atual"] == pytest.approx(0.0)

    # Lançamento criado como Provisionamento Pendente
    assert len(store["lancamentos"]) == 1
    lanc = store["lancamentos"][0]
    assert lanc["subtipo"] == "Provisionamento"
    assert lanc["status"] == "Pendente"
    assert lanc["caixinha_id"] == "cx-moto"
    assert lanc["conta_id"] == "conta-santander"
    assert lanc["data_vencimento"] == "2026-12-05"

    # NÃO inseriu injeção em caixinhas_teto_movimentacoes e NÃO alterou saldo da conta nem do DemBox
    assert len(store["caixinhas_teto_movimentacoes"]) == 0
    assert store["caixinhas_teto"][0]["saldo_atual"] == pytest.approx(0.0)
    assert store["contas"][0]["saldo_atual"] == pytest.approx(1000.0)


def test_card21_pagar_provisao_caixinha_baixa_unificada_sem_duplicar():
    store = {
        "lancamentos": [
            {
                "id": "lanc-prov-1",
                "tipo": "Despesa",
                "subtipo": "Provisionamento",
                "status": "Pendente",
                "valor": 400.0,
                "data": "2026-12-05",
                "data_vencimento": "2026-12-05",
                "caixinha_id": "cx-moto",
                "conta_id": "conta-santander",
                "pote_id": "pote-fixos",
            }
        ],
        "caixinhas_teto": [{"id": "cx-moto", "nome": "Seguro - Moto", "valor_meta": 400.0}],
        "caixinhas_teto_movimentacoes": [],
    }
    stub = _SupabaseStub(store)
    with (
        patch.object(db, "supabase", stub),
        patch.object(db, "atualizar_lancamento", return_value={"id": "lanc-prov-1", "status": "Pago"}) as mock_upd,
        patch.object(db, "recalcular_saldo_caixinha", return_value={"saldo_disponivel": 400.0}) as mock_recalc,
        patch.object(db, "invalidar_cache"),
    ):
        res = db.pagar_provisao_caixinha(lancamento_id="lanc-prov-1", data_pagamento="2026-12-05")

    assert res["sucesso"] is True
    assert res["lancamento_id"] == "lanc-prov-1"
    assert res["caixinha_id"] == "cx-moto"
    assert res["valor"] == pytest.approx(400.0)
    mock_upd.assert_called_once()
    args_upd = mock_upd.call_args[0]
    assert args_upd[0] == "lanc-prov-1"
    assert args_upd[1]["status"] == "Pago"
    mock_recalc.assert_called_once_with("cx-moto")
    # Não criou nenhum lançamento duplicado
    assert len(store["lancamentos"]) == 1


def test_card21_estorno_e_exclusao_recalculam_saldo_e_invalidam_caches():
    store = {
        "lancamentos": [
            {
                "id": "lanc-prov-2",
                "tipo": "Despesa",
                "subtipo": "Provisionamento",
                "status": "Pago",
                "valor": 400.0,
                "data": "2026-12-05",
                "caixinha_id": "cx-moto",
                "conta_id": "conta-santander",
                "pote_id": "pote-fixos",
            }
        ],
        "caixinhas_teto": [{"id": "cx-moto", "nome": "Seguro - Moto", "valor_meta": 400.0}],
        "caixinhas_teto_movimentacoes": [],
    }
    stub = _SupabaseStub(store)
    with (
        patch.object(db, "supabase", stub),
        patch.object(db, "recalcular_saldo_caixinha", return_value={"saldo_disponivel": 0.0}) as mock_recalc,
        patch.object(db, "invalidar_cache") as mock_inv,
    ):
        # Estorno: Pago -> Pendente
        db.atualizar_lancamento("lanc-prov-2", {"status": "Pendente"})
        assert mock_recalc.call_count >= 1
        assert mock_inv.call_count >= 1

        mock_recalc.reset_mock()
        mock_inv.reset_mock()

        # Exclusão do lançamento de provisão
        db.deletar_lancamento("lanc-prov-2")
        assert mock_recalc.call_count >= 1
        assert mock_inv.call_count >= 1


def test_card21_provisao_agendada_e_pendentes_sem_dupla_contagem():
    cid = "cx-moto"
    store = {
        "caixinhas_teto": [
            {
                "id": cid,
                "nome": "Seguro - Moto",
                "ativo": True,
                "valor_meta": 400.0,
                "valor_guardado": 0.0,
                "valor_atual": 0.0,
                "valor_previsto": 0.0,
                "modalidade": "provisao_mensal",
            }
        ],
        "caixinhas_teto_movimentacoes": [],
        "lancamentos": [
            {
                "id": "prov-400",
                "caixinha_id": cid,
                "tipo": "Despesa",
                "subtipo": "Provisionamento",
                "status": "Pendente",
                "valor": 400.0,
                "data": "2026-12-05",
                "data_vencimento": "2026-12-05",
                "conta_id": "conta-santander",
                "descricao": "Provisão Caixinha · Seguro - Moto",
            },
            {
                "id": "cons-5754",
                "caixinha_id": cid,
                "tipo": "Despesa",
                "subtipo": "Consumo Caixinha",
                "status": "Pendente",
                "valor": 57.54,
                "data": "2026-12-26",
                "data_vencimento": "2026-12-26",
                "conta_id": None,
                "descricao": "Seguro - Moto",
            },
        ],
    }

    # 1) Fallback Python (sem RPC)
    stub_fallback = _SupabaseStub(store)
    with patch.object(db, "supabase", stub_fallback), patch.object(db, "invalidar_cache"):
        lista = db.listar_caixinhas(forcar_atualizacao=True)
        resumo = db.obter_resumo_caixinhas(forcar_atualizacao=True)

    item = lista[0]
    assert item["provisao_agendada"] == pytest.approx(400.0)
    assert len(item["provisoes_pendentes"]) == 1
    assert item["provisoes_pendentes"][0]["id"] == "prov-400"
    # Despesa pendente do DemBox (57,54) não se soma em dobro com a provisão agendada (400,00)
    assert item["valor_previsto"] == pytest.approx(57.54)
    assert item["valor_consumido"] == pytest.approx(0.0)
    assert item["saldo_disponivel"] == pytest.approx(0.0)
    assert resumo["total_provisao_agendada"] == pytest.approx(400.0)
    assert resumo["total_previsto"] == pytest.approx(57.54)

    # 2) Caminho via RPC get_resumo_demboxes_periodo
    def _rpc_handler(fn_name: str, _params: dict):
        if fn_name == "get_resumo_demboxes_periodo":
            return _Resp(
                {
                    "caixinhas": [
                        {
                            "id": cid,
                            "saldo_disponivel": 0.0,
                            "valor_consumido": 0.0,
                            "valor_previsto": 57.54,
                            "cobertura": -57.54,
                            "falta_provisionar": 57.54,
                            "saldo_anterior": 0.0,
                            "aportes_periodo": 0.0,
                            "provisao_agendada": 400.0,
                            "provisoes_pendentes": [
                                {
                                    "id": "prov-400",
                                    "valor": 400.0,
                                    "data": "2026-12-05",
                                    "data_vencimento": "2026-12-05",
                                    "conta_id": "conta-santander",
                                    "descricao": "Provisão Caixinha · Seguro - Moto",
                                }
                            ],
                        }
                    ]
                }
            )
        raise RuntimeError(f"RPC {fn_name} não mockada")

    stub_rpc = _SupabaseStub(store, rpc_handler=_rpc_handler)
    with patch.object(db, "supabase", stub_rpc), patch.object(db, "invalidar_cache"):
        lista_rpc = db.listar_caixinhas(
            forcar_atualizacao=True, data_inicio="2026-12-01", data_fim="2026-12-31"
        )

    item_rpc = lista_rpc[0]
    assert item_rpc["provisao_agendada"] == pytest.approx(400.0)
    assert len(item_rpc["provisoes_pendentes"]) == 1
    assert item_rpc["valor_previsto"] == pytest.approx(57.54)


# =============================================================================
# 7. CARD #2.2 — Modal Universal, Fim de Data Fantasma & Contraste WCAG AA
# =============================================================================

def test_card22_sem_provisao_no_periodo_ignora_data_provisao_legada():
    cid = "cx-moto-legado"
    store = {
        "caixinhas_teto": [
            {
                "id": cid,
                "nome": "Seguro - Moto",
                "ativo": True,
                "valor_meta": 400.0,
                "valor_guardado": 0.0,
                "valor_atual": 0.0,
                "valor_previsto": 0.0,
                "modalidade": "provisao_mensal",
                "data_provisao": "2026-11-06",  # Campo legado/estático de outro mês
            }
        ],
        "caixinhas_teto_movimentacoes": [],
        "lancamentos": [],  # Nenhuma provisão em Dez/2026
    }
    stub = _SupabaseStub(store)
    with patch.object(db, "supabase", stub), patch.object(db, "invalidar_cache"):
        lista = db.listar_caixinhas(
            forcar_atualizacao=True, data_inicio="2026-12-01", data_fim="2026-12-31"
        )

    item = lista[0]
    assert item["eh_provisao_pendente"] is False
    assert item["provisao_data"] is None
    assert item["proxima_provisao_pendente"] is None
    assert item["provisoes_pendentes"] == []
    assert item["provisao_agendada"] == pytest.approx(0.0)


def test_card22_universalidade_injetar_pendente_para_divida_e_novo_dembox():
    for cid, nome, modalidade in (
        ("cx-chefe", "Dívida com a Chefe", "divida"),
        ("cx-novo", "DemBox Novo", "provisao_mensal"),
    ):
        cx = {
            "id": cid,
            "nome": nome,
            "ativo": True,
            "valor_meta": 500.0,
            "saldo_atual": 0.0,
            "modalidade": modalidade,
            "conta_id": "conta-1",
            "pote_id": "pote-1",
        }
        store = {
            "caixinhas_teto": [cx],
            "caixinhas_teto_movimentacoes": [],
            "lancamentos": [],
        }
        stub = _SupabaseStub(store)
        with (
            patch.object(db, "supabase", stub),
            patch.object(db, "obter_caixinha", return_value=cx),
            patch.object(db, "invalidar_cache"),
        ):
            res = db.injetar_saldo_caixinha(
                caixinha_id=cid,
                valor=250.0,
                conta_id="conta-1",
                pote_id="pote-1",
                data_aporte="2026-12-20",
                status="Pendente",
            )

        assert res["sucesso"] is True
        assert res["agendado"] is True
        assert res["status"] == "Pendente"
        assert len(store["lancamentos"]) == 1
        assert store["lancamentos"][0]["subtipo"] == "Provisionamento"
        assert store["lancamentos"][0]["status"] == "Pendente"
        assert len(store["caixinhas_teto_movimentacoes"]) == 0


def test_card22_modal_universal_import_e_assinatura():
    import inspect
    from views.widgets.dembox_abastecer_modal import abrir_modal_abastecer_dembox

    sig = inspect.signature(abrir_modal_abastecer_dembox)
    params = set(sig.parameters.keys())
    for esperado in ("page", "db", "cx", "contas", "potes", "on_sucesso", "data_inicial", "status_inicial"):
        assert esperado in params, f"Parâmetro '{esperado}' ausente em abrir_modal_abastecer_dembox"


def test_card22_theme_tokens_badge_e_banner_adaptativos():
    from core.theme_tokens import estilo_badge_adaptativo, estilo_banner_adaptativo

    for is_dark in (True, False):
        bg_b, text_b = estilo_badge_adaptativo("#007AFF", is_dark=is_dark)
        assert isinstance(bg_b, str) and bg_b.startswith("#")
        assert isinstance(text_b, str) and text_b.startswith("#")

        bg_bn, border_bn, text_bn = estilo_banner_adaptativo("#F59E0B", is_dark=is_dark)
        assert isinstance(bg_bn, str) and bg_bn.startswith("#")
        assert isinstance(border_bn, str) and border_bn.startswith("#")
        assert isinstance(text_bn, str) and text_bn.startswith("#")


def test_card22_modal_universal_sem_erro_layout_flutter_desktop_e_mobile():
    """Regressão: nenhum ft.Row(wrap=True) ou AlertDialog.actions pode conter filho com expand=True."""
    import flet as ft
    from views.widgets.dembox_abastecer_modal import abrir_modal_abastecer_dembox

    def _walk(ctrl):
        if ctrl is None:
            return
        yield ctrl
        for attr in ("content", "title"):
            sub = getattr(ctrl, attr, None)
            if sub is not None and not isinstance(sub, (str, int, float, bool)):
                yield from _walk(sub)
        for attr in ("controls", "actions"):
            subs = getattr(ctrl, attr, None)
            if isinstance(subs, (list, tuple)):
                for s in subs:
                    yield from _walk(s)

    cx = {
        "id": "cx-moto",
        "nome": "Seguro - Moto",
        "valor_meta": 400.0,
        "saldo_disponivel": 0.0,
        "saldo_atual": 0.0,
        "falta_provisionar": 400.0,
        "conta_id": "cta-1",
        "pote_id": "pote-1",
    }
    contas = [{"id": "cta-1", "nome": "Santander", "cor": "#E11D48"}]
    potes = [{"id": "pote-1", "nome": "Contas Fixas", "cor": "#007AFF"}]
    db_mock = MagicMock()

    for width, esperado_tipo in ((1280, ft.AlertDialog), (390, ft.BottomSheet)):
        abertos = []
        fake_page = SimpleNamespace(
            width=width,
            overlay=[],
            show_dialog=lambda d: abertos.append(d),
            pop_dialog=lambda: None,
            update=lambda: None,
        )
        abrir_modal_abastecer_dembox(
            page=fake_page,
            db=db_mock,
            cx=cx,
            contas=contas,
            potes=potes,
        )
        assert len(abertos) == 1
        dlg = abertos[0]
        assert isinstance(dlg, esperado_tipo)

        if isinstance(dlg, ft.AlertDialog):
            assert dlg.content.width and dlg.content.width >= 400
            for act in (dlg.actions or []):
                assert not getattr(act, "expand", False), "AlertDialog.actions não pode ter expand=True"

        for node in _walk(dlg):
            if isinstance(node, ft.Row) and getattr(node, "wrap", False):
                for child in (node.controls or []):
                    assert not getattr(child, "expand", False), (
                        f"ft.Row(wrap=True) não pode conter filho com expand=True (width={width})"
                    )
