"""
=============================================================================
DemBase v3 — tests/test_emprestimos.py
Suíte completa de QA (100% offline/mockada) para a feature:
  "Empréstimo a Terceiros & Reembolsos Automáticos (V1)"

Cobertura:
  1. Caso 1: Empréstimo Pix/Conta à vista -> 1 receita pendente vinculada.
  2. Caso 2: Empréstimo Cartão de Crédito à vista -> fatura + 1 reembolso
     alinhado ao vencimento da fatura.
  3. Caso 3: Empréstimo Cartão de Crédito PARCELADO (3x R$ 100) -> 3 parcelas
     + 3 reembolsos pendentes (1/3, 2/3, 3/3) em 3 meses consecutivos.
  4. Integridade Editar/Excluir: sincronização de reembolso Pendente e
     preservação absoluta de reembolso já Pago.
  5. DemBox Fatura (Regra Híbrida Conservadora — Core + UI + listar_boxes_fatura):
     meta/falta cheias, badge `↩ +R$ 140,00 a voltar (Esposa)` + `Sua parte`,
     parcelamento 3x por mês e sumiço do indicador quando reembolso vira Pago.
  6. Isolamento 6 Potes & Meta de Guardar (SQL migration 051 + payload/serviço).
  7. Sininho (Alertas): geração `Receber / Cobrar R$ X de {pessoa}`, regra
     anti-ruído e ação rápida `confirmar_reembolso`.
  8. Relatórios (`agrupar_emprestimos_por_pessoa` + estado vazio) e Calendário
     (badge `Reembolso · {pessoa}` no Raio-X).
  9. Modal real (`LancamentoForm` + `LancamentoFormState`): switch de empréstimo,
     exigência de `Para quem?`, dispensa de Pote/Categoria, sem NameError/AttributeError.
=============================================================================
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import flet as ft
import pytest

from core import alertas as A
from core import dembox_fatura as DF
from core import emprestimos as EMP
from core.lancamento_state import LancamentoFormState
from services import alertas_service
import services.supabase_client as db


HOJE = date(2026, 12, 7)


# =============================================================================
# HELPERS DE MOCK SUPABASE EM MEMÓRIA
# =============================================================================
class _FakeQuery:
    """Query builder fluente em memória compatível com supabase-py."""

    def __init__(self, store: dict[str, list[dict]], table: str, log: list[dict]):
        self._store = store
        self._table = table
        self._log = log
        self._op = "select"
        self._payload = None
        self._filters: list[tuple[str, str, object]] = []
        self._single = False
        self._order_col = None
        self._order_desc = False
        self._limit_n = None

    def select(self, *_a, **_kw):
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

    def delete(self):
        self._op = "delete"
        return self

    def eq(self, col, val):
        self._filters.append(("eq", col, val))
        return self

    def neq(self, col, val):
        self._filters.append(("neq", col, val))
        return self

    def in_(self, col, vals):
        self._filters.append(("in", col, set(vals)))
        return self

    def gte(self, col, val):
        self._filters.append(("gte", col, val))
        return self

    def lte(self, col, val):
        self._filters.append(("lte", col, val))
        return self

    def order(self, col, desc=False):
        self._order_col = col
        self._order_desc = desc
        return self

    def limit(self, n):
        self._limit_n = n
        return self

    def single(self):
        self._single = True
        return self

    @property
    def not_(self):
        return self

    def is_(self, col, val):
        self._filters.append(("not_is", col, val))
        return self

    def _matches(self, row: dict) -> bool:
        for op, col, val in self._filters:
            rv = row.get(col)
            if op == "eq":
                if rv != val and str(rv) != str(val):
                    return False
            elif op == "neq":
                if rv == val or str(rv) == str(val):
                    return False
            elif op == "in":
                if rv not in val and str(rv) not in {str(x) for x in val}:
                    return False
            elif op == "gte":
                if rv is None or str(rv) < str(val):
                    return False
            elif op == "lte":
                if rv is None or str(rv) > str(val):
                    return False
            elif op == "not_is":
                if val == "null" and rv is None:
                    return False
        return True

    def execute(self):
        rows = self._store.setdefault(self._table, [])
        self._log.append({"table": self._table, "op": self._op, "payload": self._payload, "filters": list(self._filters)})

        if self._op == "insert":
            items = self._payload if isinstance(self._payload, list) else [self._payload]
            inserted = []
            for item in items:
                novo = dict(item)
                novo.setdefault("id", f"{self._table}-{len(rows) + 1}")
                rows.append(novo)
                inserted.append(dict(novo))
            return SimpleNamespace(data=inserted)

        if self._op == "update":
            updated = []
            for row in rows:
                if self._matches(row):
                    row.update(self._payload)
                    updated.append(dict(row))
            return SimpleNamespace(data=updated)

        if self._op == "delete":
            kept, deleted = [], []
            for row in rows:
                if self._matches(row):
                    deleted.append(dict(row))
                else:
                    kept.append(row)
            self._store[self._table] = kept
            return SimpleNamespace(data=deleted)

        # select
        matched = [dict(r) for r in rows if self._matches(r)]
        if self._order_col:
            matched.sort(key=lambda r: str(r.get(self._order_col) or ""), reverse=self._order_desc)
        if self._limit_n is not None:
            matched = matched[: self._limit_n]
        if self._single:
            return SimpleNamespace(data=matched[0] if matched else None)
        return SimpleNamespace(data=matched)


class _FakeSupabase:
    def __init__(self, store: dict[str, list[dict]] | None = None):
        self.store: dict[str, list[dict]] = store if store is not None else {}
        self.log: list[dict] = []

    def table(self, name: str) -> _FakeQuery:
        return _FakeQuery(self.store, name, self.log)


def _coletar_textos(ctrl) -> list[str]:
    textos: list[str] = []
    if ctrl is None:
        return textos
    if isinstance(ctrl, ft.Text) and ctrl.value is not None:
        textos.append(str(ctrl.value))
    for attr in ("content", "controls", "leading", "title", "subtitle", "trailing"):
        val = getattr(ctrl, attr, None)
        if val is None:
            continue
        if isinstance(val, list):
            for ch in val:
                if isinstance(ch, ft.Control):
                    textos.extend(_coletar_textos(ch))
        elif isinstance(val, ft.Control):
            textos.extend(_coletar_textos(val))
    return textos


# =============================================================================
# 1. CASO 1 — EMPRÉSTIMO PIX / CONTA À VISTA
# =============================================================================
def test_caso1_emprestimo_pix_gera_receita_pendente_vinculada():
    fake_sb = _FakeSupabase({"lancamentos": []})
    fake_user = SimpleNamespace(id="user-1")

    with mock.patch.object(db, "supabase", fake_sb), \
         mock.patch.object(db, "usuario_atual", return_value=fake_user), \
         mock.patch.object(db, "_aplicar_filtro_dono", side_effect=lambda q: q), \
         mock.patch.object(db, "invalidar_cache"):
        criado = db.criar_lancamento(
            {
                "tipo": "Despesa",
                "forma_movimentacao": "Pix",
                "valor": 250.0,
                "data": "2026-12-07",
                "descricao": "Empréstimo remédio",
                "conta_id": "conta-nubank",
                "pote_id": "pote-essenciais",
                "regra": "Essencial",
                "is_emprestimo": True,
                "emprestimo_pessoa": "  João   Silva ",
                "emprestimo_previsao_retorno": "2026-12-20",
            }
        )

    assert len(fake_sb.store["lancamentos"]) == 2
    despesa, reembolso = fake_sb.store["lancamentos"]

    # Despesa de saída: marcada como empréstimo e sem pote/regra; campo auxiliar removido
    assert despesa["tipo"] == "Despesa"
    assert despesa["is_emprestimo"] is True
    assert despesa["is_reembolso"] is False
    assert despesa["emprestimo_pessoa"] == "João Silva"
    assert despesa["pote_id"] is None
    assert despesa["regra"] is None
    assert "emprestimo_previsao_retorno" not in despesa

    # Receita pendente de reembolso vinculada
    assert reembolso["tipo"] == "Receita"
    assert reembolso["status"] == "Pendente"
    assert reembolso["is_reembolso"] is True
    assert reembolso["is_emprestimo"] is False
    assert reembolso["emprestimo_origem_id"] == despesa["id"]
    assert reembolso["emprestimo_pessoa"] == "João Silva"
    assert reembolso["valor"] == 250.0
    assert reembolso["data"] == "2026-12-20"
    assert reembolso["conta_id"] == "conta-nubank"
    assert reembolso["pote_id"] is None
    assert reembolso["categoria_id"] is None
    assert "Reembolso · João Silva" in reembolso["descricao"]


# =============================================================================
# 2. CASO 2 — EMPRÉSTIMO CARTÃO DE CRÉDITO À VISTA
# =============================================================================
def test_caso2_emprestimo_cartao_avista_alinhado_vencimento_fatura():
    payloads = EMP.gerar_payloads_reembolso(
        pessoa="Esposa",
        descricao="Farmácia",
        saidas=[
            {
                "id": "lanc-card-1",
                "valor": 140.0,
                "data": "2026-12-05",
                "fatura_data_vencimento": "2026-12-23",
                "forma_movimentacao": "Crédito",
            }
        ],
        conta_id="conta-principal",
        user_id="user-1",
    )

    assert len(payloads) == 1
    rb = payloads[0]
    assert rb["tipo"] == "Receita"
    assert rb["status"] == "Pendente"
    assert rb["is_reembolso"] is True
    assert rb["emprestimo_origem_id"] == "lanc-card-1"
    assert rb["emprestimo_pessoa"] == "Esposa"
    assert rb["valor"] == 140.0
    assert rb["data"] == "2026-12-23"
    assert rb["data_vencimento"] == "2026-12-23"
    assert rb["forma_movimentacao"] == "Pix"  # Cartão nunca é forma de receita
    assert rb["conta_id"] == "conta-principal"
    assert rb["descricao"] == "Reembolso · Esposa — Farmácia"


# =============================================================================
# 3. CASO 3 — EMPRÉSTIMO CARTÃO DE CRÉDITO PARCELADO (3x R$ 100)
# =============================================================================
def test_caso3_emprestimo_cartao_parcelado_3x_gera_3_reembolsos_consecutivos():
    saidas_3x = [
        {
            "id": "parc-1",
            "valor": 100.0,
            "data": "2026-12-07",
            "fatura_data_vencimento": "2026-12-23",
            "parcela_atual": 1,
            "total_parcelas": 3,
            "descricao": "Tênis Esposa (1/3)",
            "forma_movimentacao": "Crédito",
        },
        {
            "id": "parc-2",
            "valor": 100.0,
            "data": "2027-01-07",
            "fatura_data_vencimento": "2027-01-23",
            "parcela_atual": 2,
            "total_parcelas": 3,
            "descricao": "Tênis Esposa (2/3)",
            "forma_movimentacao": "Crédito",
        },
        {
            "id": "parc-3",
            "valor": 100.0,
            "data": "2027-02-07",
            "fatura_data_vencimento": "2027-02-23",
            "parcela_atual": 3,
            "total_parcelas": 3,
            "descricao": "Tênis Esposa (3/3)",
            "forma_movimentacao": "Crédito",
        },
    ]

    payloads = EMP.gerar_payloads_reembolso(
        pessoa="Esposa",
        descricao="Tênis Esposa",
        saidas=saidas_3x,
        conta_id="conta-1",
        user_id="user-1",
    )

    assert len(payloads) == 3
    assert [p["data"] for p in payloads] == ["2026-12-23", "2027-01-23", "2027-02-23"]
    assert [p["emprestimo_origem_id"] for p in payloads] == ["parc-1", "parc-2", "parc-3"]
    assert [p["parcela_atual"] for p in payloads] == [1, 2, 3]
    assert all(p["total_parcelas"] == 3 and p["valor"] == 100.0 for p in payloads)
    assert payloads[0]["descricao"] == "Reembolso · Esposa — Tênis Esposa (1/3)"
    assert payloads[1]["descricao"] == "Reembolso · Esposa — Tênis Esposa (2/3)"
    assert payloads[2]["descricao"] == "Reembolso · Esposa — Tênis Esposa (3/3)"


def test_caso3_parcelado_com_previsao_manual_projeta_meses_consecutivos():
    saidas_3x = [
        {"id": f"p-{i}", "valor": 100.0, "data": "2026-12-07", "parcela_atual": i, "total_parcelas": 3}
        for i in (1, 2, 3)
    ]
    payloads = EMP.gerar_payloads_reembolso(
        pessoa="Mãe",
        descricao="Mercado",
        saidas=saidas_3x,
        previsao_retorno=date(2026, 12, 31),
    )
    # Clamping de fim de mês em Fevereiro (31/12 -> 31/01 -> 28/02)
    assert [p["data"] for p in payloads] == ["2026-12-31", "2027-01-31", "2027-02-28"]
    assert [p["descricao"] for p in payloads] == [
        "Reembolso · Mãe — Mercado (1/3)",
        "Reembolso · Mãe — Mercado (2/3)",
        "Reembolso · Mãe — Mercado (3/3)",
    ]


# =============================================================================
# 4. INTEGRIDADE EDITAR / EXCLUIR
# =============================================================================
def test_editar_emprestimo_sincroniza_reembolso_pendente_e_preserva_pago():
    fake_sb = _FakeSupabase(
        {
            "lancamentos": [
                {
                    "id": "emp-1",
                    "tipo": "Despesa",
                    "valor": 100.0,
                    "data": "2026-12-07",
                    "descricao": "Almoço",
                    "is_emprestimo": True,
                    "is_reembolso": False,
                    "emprestimo_pessoa": "Carlos",
                    "status": "Pago",
                },
                {
                    "id": "reemb-pend",
                    "tipo": "Receita",
                    "valor": 100.0,
                    "data": "2026-12-15",
                    "data_vencimento": "2026-12-15",
                    "descricao": "Reembolso · Carlos — Almoço",
                    "is_emprestimo": False,
                    "is_reembolso": True,
                    "emprestimo_pessoa": "Carlos",
                    "emprestimo_origem_id": "emp-1",
                    "status": "Pendente",
                },
                {
                    "id": "reemb-pago",
                    "tipo": "Receita",
                    "valor": 100.0,
                    "data": "2026-12-10",
                    "data_vencimento": "2026-12-10",
                    "descricao": "Reembolso · Carlos — Almoço",
                    "is_emprestimo": False,
                    "is_reembolso": True,
                    "emprestimo_pessoa": "Carlos",
                    "emprestimo_origem_id": "emp-1",
                    "status": "Pago",
                },
            ]
        }
    )

    with mock.patch.object(db, "supabase", fake_sb), \
         mock.patch.object(db, "_aplicar_filtro_dono", side_effect=lambda q: q), \
         mock.patch.object(db, "invalidar_cache"):
        db.atualizar_lancamento(
            "emp-1",
            {
                "valor": 145.5,
                "emprestimo_pessoa": "Carlos Eduardo",
                "emprestimo_previsao_retorno": "2026-12-22",
                "descricao": "Almoço + Café",
            },
        )

    por_id = {r["id"]: r for r in fake_sb.store["lancamentos"]}
    # Reembolso Pendente foi sincronizado
    assert por_id["reemb-pend"]["valor"] == 145.5
    assert por_id["reemb-pend"]["emprestimo_pessoa"] == "Carlos Eduardo"
    assert por_id["reemb-pend"]["data"] == "2026-12-22"
    assert por_id["reemb-pend"]["data_vencimento"] == "2026-12-22"
    assert "Carlos Eduardo" in por_id["reemb-pend"]["descricao"]
    assert "Almoço + Café" in por_id["reemb-pend"]["descricao"]

    # Reembolso já Pago permaneceu INTACTO
    assert por_id["reemb-pago"]["valor"] == 100.0
    assert por_id["reemb-pago"]["emprestimo_pessoa"] == "Carlos"
    assert por_id["reemb-pago"]["data"] == "2026-12-10"


def test_excluir_emprestimo_remove_reembolso_pendente_e_preserva_pago():
    fake_sb = _FakeSupabase(
        {
            "lancamentos": [
                {"id": "emp-a", "tipo": "Despesa", "is_emprestimo": True, "status": "Pago"},
                {
                    "id": "reemb-a-pend",
                    "tipo": "Receita",
                    "is_reembolso": True,
                    "emprestimo_origem_id": "emp-a",
                    "status": "Pendente",
                },
                {"id": "emp-b", "tipo": "Despesa", "is_emprestimo": True, "status": "Pago"},
                {
                    "id": "reemb-b-pago",
                    "tipo": "Receita",
                    "is_reembolso": True,
                    "emprestimo_origem_id": "emp-b",
                    "status": "Pago",
                },
            ]
        }
    )

    with mock.patch.object(db, "supabase", fake_sb), \
         mock.patch.object(db, "_aplicar_filtro_dono", side_effect=lambda q: q), \
         mock.patch.object(db, "invalidar_cache"):
        db.deletar_lancamento("emp-a")
        db.deletar_lancamento("emp-b")

    restantes = {r["id"] for r in fake_sb.store["lancamentos"]}
    assert "emp-a" not in restantes
    assert "reemb-a-pend" not in restantes  # Pendente foi removido automaticamente
    assert "emp-b" not in restantes
    assert "reemb-b-pago" in restantes  # Pago foi preservado


# =============================================================================
# 5. DEMBOX FATURA — REGRA HÍBRIDA CONSERVADORA (CORE + SERVICE + UI)
# =============================================================================
def test_dembox_fatura_regra_hibrida_conservadora_core_e_ui():
    from views.widgets import dembox_fatura_ui as UI

    faturas = [
        {
            "id": "fat-dez",
            "cartao_id": "c1",
            "mes": 12,
            "ano": 2026,
            "data_fechamento": "2026-12-16",
            "data_vencimento": "2026-12-23",
            "valor_total": 383.0,
            "status": "aberta",
            "valor_pago_parcial": 0.0,
            "reembolso_pendente": 140.0,
            "reembolso_pessoas": ["Esposa"],
        }
    ]
    sit = DF.calcular_situacao(faturas, [], hoje=HOJE, mes_ref=12, ano_ref=2026)

    # Meta e falta permanecem CHEIAS (Regra Híbrida Conservadora)
    assert sit.fatura == 383.0
    assert sit.falta == 383.0
    assert sit.reembolso_pendente == 140.0
    assert sit.reembolso_pessoas == ("Esposa",)
    assert sit.sua_parte == 243.0

    # Formatação UI
    ind = UI.formatar_indicador_reembolso(sit)
    assert ind is not None
    linha_reemb, linha_sua_parte = ind
    assert linha_reemb == "↩ +R$ 140,00 a voltar (Esposa)"
    assert linha_sua_parte == "Sua parte: R$ 243,00"

    # Renderização real do card na seção de fatura
    box = {
        "id": "box-1",
        "nome": "Fatura Nubank",
        "cartao_id": "c1",
        "cartoes": {"nome": "Nubank"},
        "faturas": faturas,
        "movimentos": [],
        "situacao": sit,
    }
    page = mock.MagicMock()
    with mock.patch.object(UI.db, "listar_boxes_fatura", return_value=[box]), \
         mock.patch.object(UI.db, "listar_cartoes_sem_box_fatura", return_value=[]):
        raiz, recarregar, totais, _ = UI.montar_secao_fatura(page)
        recarregar()

    t = totais()
    assert t["meta"] == 383.0
    assert t["falta"] == 383.0
    textos = _coletar_textos(raiz)
    assert "↩ +R$ 140,00 a voltar (Esposa)" in textos
    assert "Sua parte: R$ 243,00" in textos


def test_dembox_fatura_parcelado_3x_cada_mes_exibe_seu_reembolso_e_some_quando_pago():
    from views.widgets import dembox_fatura_ui as UI

    faturas_3m = [
        {
            "id": f"fat-{m}",
            "cartao_id": "c1",
            "mes": m,
            "ano": ano,
            "data_fechamento": f"{ano}-{m:02d}-16",
            "data_vencimento": f"{ano}-{m:02d}-23",
            "valor_total": 300.0,
            "status": "aberta",
            "reembolso_pendente": 100.0,
            "reembolso_pessoas": ["Esposa"],
        }
        for ano, m in ((2026, 12), (2027, 1), (2027, 2))
    ]

    for ano, m in ((2026, 12), (2027, 1), (2027, 2)):
        sit = DF.calcular_situacao(faturas_3m, [], hoje=HOJE, mes_ref=m, ano_ref=ano)
        assert sit.fatura == 300.0
        assert sit.reembolso_pendente == 100.0
        assert sit.sua_parte == 200.0
        assert UI.formatar_indicador_reembolso(sit) == (
            "↩ +R$ 100,00 a voltar (Esposa)",
            "Sua parte: R$ 200,00",
        )

    # Quando o reembolso vira Pago, `listar_boxes_fatura` não soma mais em `reembolso_pendente`
    fake_sb = _FakeSupabase(
        {
            "caixinhas_teto": [
                {"id": "box-1", "nome": "Fatura Nubank", "tipo_box": "fatura", "ativo": True, "cartao_id": "c1"}
            ],
            "faturas": [
                {
                    "id": "fat-12",
                    "cartao_id": "c1",
                    "mes": 12,
                    "ano": 2026,
                    "data_fechamento": "2026-12-16",
                    "data_vencimento": "2026-12-23",
                    "valor_total": 383.0,
                    "status": "aberta",
                }
            ],
            "lancamentos": [
                {
                    "id": "emp-card",
                    "fatura_id": "fat-12",
                    "tipo": "Despesa",
                    "valor": 140.0,
                    "status": "Pendente",
                    "is_emprestimo": True,
                    "emprestimo_pessoa": "Esposa",
                },
                {
                    "id": "reemb-card",
                    "tipo": "Receita",
                    "valor": 140.0,
                    "status": "Pago",  # Já recebido!
                    "is_reembolso": True,
                    "emprestimo_origem_id": "emp-card",
                    "emprestimo_pessoa": "Esposa",
                },
            ],
            "dembox_fatura_movs": [],
        }
    )

    with mock.patch.object(db, "supabase", fake_sb), \
         mock.patch.object(db, "_aplicar_filtro_dono", side_effect=lambda q: q):
        boxes = db.listar_boxes_fatura(mes_ref=12, ano_ref=2026)

    assert len(boxes) == 1
    sit_pago = boxes[0]["situacao"]
    assert sit_pago.fatura == 383.0
    assert sit_pago.reembolso_pendente == 0.0
    assert UI.formatar_indicador_reembolso(sit_pago) is None


# =============================================================================
# 6. ISOLAMENTO 6 POTES & META DE GUARDAR (MIGRATION 051 + PYTHON)
# =============================================================================
def test_isolamento_6_potes_e_meta_guardar_na_migration_051():
    sql_path = Path(__file__).resolve().parent.parent / "migrations" / "051_emprestimos_reembolsos.sql"
    assert sql_path.exists(), "Migration 051_emprestimos_reembolsos.sql deve existir"
    sql = sql_path.read_text(encoding="utf-8")

    # Colunas idempotentes obrigatórias
    for col in ("is_emprestimo", "is_reembolso", "emprestimo_pessoa", "emprestimo_origem_id"):
        assert f"ADD COLUMN IF NOT EXISTS {col}" in sql

    # Assinatura canônica de 3 args em get_potes_resumo e fn_eh_despesa_orcamento_ativa
    assert "CREATE OR REPLACE FUNCTION public.fn_eh_despesa_orcamento_ativa(" in sql
    assert "CREATE OR REPLACE FUNCTION public.get_potes_resumo(" in sql
    assert "p_piso_fixos numeric DEFAULT 1150.00" in sql

    # Isolamento explícito nas RPCs
    for fn_name in (
        "public.get_potes_resumo",
        "public.get_dashboard_periodo",
        "public.get_relatorio_lancamentos",
        "public.get_financial_totals",
        "public.get_regra_50_30_20_summary",
        "public.get_calendario_financeiro_mes",
    ):
        assert fn_name in sql

    assert "COALESCE(l.is_emprestimo, FALSE) = FALSE" in sql or "COALESCE(is_emprestimo, FALSE) = FALSE" in sql
    assert "COALESCE(l.is_reembolso, FALSE) = FALSE" in sql or "COALESCE(is_reembolso, FALSE) = FALSE" in sql


# =============================================================================
# 7. SININHO (ALERTAS) — GERAÇÃO, ANTI-RUÍDO E AÇÃO RÁPIDA
# =============================================================================
def test_sininho_alerta_reembolso_pendente_e_acao_confirmar():
    lancamentos = [
        # Atrasado -> critico
        {
            "id": "r-atrasado",
            "tipo": "Receita",
            "status": "Pendente",
            "is_reembolso": True,
            "emprestimo_pessoa": "Esposa",
            "emprestimo_origem_id": "e-1",
            "descricao": "Reembolso · Esposa — Farmácia",
            "valor": 140.0,
            "data": (HOJE - timedelta(days=2)).isoformat(),
            "conta_id": "conta-1",
        },
        # Vence hoje -> hoje
        {
            "id": "r-hoje",
            "tipo": "Receita",
            "status": "Pendente",
            "is_reembolso": True,
            "emprestimo_pessoa": "João",
            "emprestimo_origem_id": "e-2",
            "descricao": "Reembolso · João",
            "valor": 80.0,
            "data": HOJE.isoformat(),
            "conta_id": "conta-1",
        },
        # Receita comum (Salário) -> DEVE ser ignorada (regra anti-ruído)
        {
            "id": "rec-salario",
            "tipo": "Receita",
            "status": "Pendente",
            "is_reembolso": False,
            "descricao": "Salário",
            "valor": 5000.0,
            "data": HOJE.isoformat(),
        },
        # Reembolso já Pago -> ignorado
        {
            "id": "r-pago",
            "tipo": "Receita",
            "status": "Pago",
            "is_reembolso": True,
            "emprestimo_pessoa": "Maria",
            "valor": 50.0,
            "data": HOJE.isoformat(),
        },
    ]

    alertas = A.gerar_alertas_reembolsos_pendentes(lancamentos, hoje=HOJE)
    assert len(alertas) == 2
    assert all(a.tipo == "reembolso_pendente" and a.acao_tipo == "confirmar_reembolso" for a in alertas)

    por_id = {a.entidade_id: a for a in alertas}
    assert por_id["r-atrasado"].urgencia == "critico"
    assert por_id["r-atrasado"].titulo == "Receber / Cobrar R$ 140,00 de Esposa"
    assert "Atrasado há 2 dias" in por_id["r-atrasado"].subtitulo

    assert por_id["r-hoje"].urgencia == "hoje"
    assert por_id["r-hoje"].titulo == "Receber / Cobrar R$ 80,00 de João"
    assert "Previsto para hoje" in por_id["r-hoje"].subtitulo

    # Ação rápida: confirmar_reembolso dá baixa como Pago na conta
    with mock.patch.object(alertas_service.db, "atualizar_lancamento") as m_upd, \
         mock.patch.object(alertas_service, "invalidar_cache_alertas") as m_inv:
        ok, msg = alertas_service.executar_acao_rapida_alerta(por_id["r-hoje"])

    assert ok is True
    assert "João" in msg
    m_upd.assert_called_once()
    call_id, call_dados = m_upd.call_args[0]
    assert call_id == "r-hoje"
    assert call_dados["status"] == "Pago"
    assert call_dados["conta_id"] == "conta-1"
    assert "data_pagamento" in call_dados
    m_inv.assert_called_once()


# =============================================================================
# 8. RELATÓRIOS (AGRUPAMENTO POR PESSOA + ESTADO VAZIO) & CALENDÁRIO
# =============================================================================
def test_relatorios_agrupar_emprestimos_por_pessoa_e_estado_vazio():
    vazio = EMP.agrupar_emprestimos_por_pessoa([])
    assert vazio["total_a_receber"] == 0.0
    assert vazio["recebido_no_periodo"] == 0.0
    assert vazio["pessoas"] == []

    lancs = [
        {
            "id": "r1",
            "is_reembolso": True,
            "emprestimo_pessoa": "Esposa",
            "valor": 140.0,
            "status": "Pendente",
            "data_vencimento": "2026-12-23",
            "descricao": "Reembolso · Esposa — Farmácia",
        },
        {
            "id": "r2",
            "is_reembolso": True,
            "emprestimo_pessoa": "esposa",  # Mesmo nome com case diferente -> agrupa
            "valor": 60.0,
            "status": "Pago",
            "data_pagamento": "2026-12-05",
            "descricao": "Reembolso · Esposa — Padaria",
        },
        {
            "id": "r3",
            "is_reembolso": True,
            "emprestimo_pessoa": "João",
            "valor": 100.0,
            "status": "Pendente",
            "data_vencimento": "2026-12-15",
            "descricao": "Reembolso · João",
        },
        {
            "id": "r-normal",
            "is_reembolso": False,
            "valor": 999.0,
            "status": "Pendente",
        },
    ]

    res = EMP.agrupar_emprestimos_por_pessoa(lancs, data_inicio="2026-12-01", data_fim="2026-12-31")
    assert res["total_a_receber"] == 240.0
    assert res["qtd_pendentes"] == 2
    assert res["recebido_no_periodo"] == 60.0
    assert res["qtd_recebidos_periodo"] == 1
    assert len(res["pessoas"]) == 2
    # Ordenado por maior total pendente
    assert res["pessoas"][0]["pessoa"] == "Esposa"
    assert res["pessoas"][0]["total_pendente"] == 140.0
    assert res["pessoas"][0]["proxima_data_br"] == "23/12"
    assert res["pessoas"][1]["pessoa"] == "João"
    assert res["pessoas"][1]["total_pendente"] == 100.0


def test_calendario_raio_x_exibe_badge_reembolso():
    from views.widgets import calendario_raio_x as RX

    capturado = []
    page = mock.MagicMock()
    page.width = 1200

    dia_obj = {
        "data": "2026-12-23",
        "dia": 23,
        "mes": 12,
        "ano": 2026,
        "no_mes_atual": True,
        "no_periodo_filtro": True,
        "total_receitas": 140.0,
        "total_despesas": 0.0,
        "total_despesas_consumo": 0.0,
        "total_investimentos": 0.0,
        "despesas_conta": 0.0,
        "despesas_cartao": 0.0,
        "qtd_lancamentos": 1,
        "lancamentos": [
            {
                "id": "reemb-cal-1",
                "data": "2026-12-23",
                "tipo": "Receita",
                "subtipo": "Reembolso",
                "valor": 140.0,
                "descricao": "Reembolso · Esposa — Farmácia",
                "status": "Pendente",
                "is_reembolso": True,
                "emprestimo_pessoa": "Esposa",
            }
        ],
    }

    with mock.patch.object(RX, "abrir_dialogo", side_effect=lambda _p, dlg: capturado.append(dlg)):
        RX.abrir_modal_raio_x_dia(
            page=page,
            dia_info=dia_obj,
            vencimentos_dia=[],
            data_inicio_filtro="2026-12-01",
            acumulados_por_dia={},
            dias_calendario=[dia_obj],
        )

    assert len(capturado) == 1
    textos = _coletar_textos(capturado[0].content)
    assert "Reembolso · Esposa" in textos


# =============================================================================
# 9. MODAL REAL — LancamentoFormState + LancamentoForm
# =============================================================================
def test_lancamento_state_validacao_emprestimo():
    # Empréstimo Pix sem pessoa -> bloqueado
    st = LancamentoFormState(
        tipo="Despesa",
        valor=120.0,
        forma_movimentacao="Pix",
        conta_id="c1",
        categoria_id=None,
        pote_id=None,
        regra=None,
    )
    st.alternar_emprestimo(True)
    ok, err = st.validar()
    assert not ok
    assert "para quem" in (err or "").lower()

    # Com pessoa -> válido MESMO sem categoria/pote/regra!
    st.emprestimo_pessoa = "Esposa"
    ok, err = st.validar()
    assert ok is True and err is None

    # Empréstimo no Cartão sem categoria/pote -> válido
    st_card = LancamentoFormState(
        tipo="Despesa",
        valor=300.0,
        forma_movimentacao="Crédito",
        cartao_id="card-1",
        quantidade=3,
        categoria_id=None,
        pote_id=None,
        regra=None,
        is_emprestimo=True,
        emprestimo_pessoa="Esposa",
    )
    assert st_card.validar() == (True, None)

    # Mudar para Receita reseta empréstimo
    st.mudar_tipo("Receita")
    assert st.is_emprestimo is False
    assert st.emprestimo_pessoa == ""


def test_lancamento_form_real_switch_emprestimo_sem_erros():
    from views.widgets.lancamento_form import LancamentoForm

    page = mock.MagicMock()
    page.overlay = []
    page.controls = []
    page.width = 1200

    st = LancamentoFormState(
        tipo="Despesa",
        valor=140.0,
        forma_movimentacao="Pix",
        conta_id="c1",
    )

    with mock.patch("views.widgets.lancamento_form.db.listar_contas", return_value=[{"id": "c1", "nome": "Nubank"}]), \
         mock.patch("views.widgets.lancamento_form.db.listar_cartoes", return_value=[]), \
         mock.patch("views.widgets.lancamento_form.db.listar_categorias", return_value=[]), \
         mock.patch("views.widgets.lancamento_form.db.listar_caixinhas", return_value=[]), \
         mock.patch("views.widgets.lancamento_form.db.listar_membros", return_value=[]), \
         mock.patch("views.widgets.lancamento_form.db.listar_pessoas_emprestimo", return_value=["Esposa", "João"]), \
         mock.patch("views.widgets.lancamento_form.db.listar_lancamentos", return_value=[]), \
         mock.patch("views.widgets.lancamento_form.preaquecer_seletor_data_modal"):
        form = LancamentoForm(page=page, state=st)

        # Ativar o switch real de empréstimo
        form.switch_emprestimo.value = True
        form._ao_mudar_switch_emprestimo(SimpleNamespace(control=form.switch_emprestimo))

        assert form.state.is_emprestimo is True
        assert form.pessoas_emprestimo == ["Esposa", "João"]

        # Informar pessoa via campo real
        form.txt_emprestimo_pessoa.value = "Esposa"
        form._ao_mudar_emprestimo_pessoa(SimpleNamespace(control=form.txt_emprestimo_pessoa))
        assert form.state.emprestimo_pessoa == "Esposa"

        # Validação passa sem categoria nem pote
        form.state.categoria_id = None
        form.state.pote_id = None
        form.state.regra = None
        assert form.state.validar() == (True, None)
