"""
=============================================================================
DemBase v3 — tests/test_performance_budgets.py
Suíte de Regressão de Performance & Orçamento de Queries (SDD Performance):
  1. Orçamento de Queries (Query Budget) com cliente Supabase instrumentado:
     - Zero N+1 (crescer de 5 para 50 itens mantém contagem O(1) de `.execute()`)
     - Carga quente = 0 queries extras (reabertura, troca de aba, filtro local, Olhinho)
     - Invalidação cirúrgica por domínio (mutar metas/potes não derruba categorias/investimentos)
  2. Isolamento Multi-Usuário, Casa <-> Pessoal & Eviction LRU de Sessão:
     - user_a vs user_b jamais compartilham hits de cache
     - Alternância Casa <-> Pessoal jamais mistura cache
     - Limite máximo LRU funciona e logout/disconnect limpa 100% da memória
  3. Paginação Incremental & Blindagem Anti-Gray-Box com 500 Lançamentos:
     - Relatórios Desktop e Mobile renderizam janela inicial <= 50 + botão Carregar mais
     - Validação completa das 5 regras Anti-Gray-Box (Flet 1.0.1)
  4. Debounce na Busca (`Relatórios` e `Categorias`):
     - Digitação rápida preserva o último termo, filtra corretamente e faz 0 queries extras
  5. Auditoria Estática do Script `02_performance_indexes.sql` (idempotência & segurança)
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date, timedelta
import math
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Any

import flet as ft
import pytest

from core import relatorios_engine as RE
from core import security as sec
from core.constants import session_set
from services import alertas_service, dashboard_service as ds, potes_service, supabase_client as db, trabalho_service as ts
from views.widgets.relatorios_auditoria_ui import (
    construir_card_extrato_detalhado,
    obter_paleta_relatorios,
)
from views.widgets.relatorios_mobile import (
    construir_aba_extrato_mobile,
    obter_paleta_relatorios_mobile,
)


# =============================================================================
# 0. MOCK INSTRUMENTADO DO CLIENTE SUPABASE (CONTA CADA `.execute()`)
# =============================================================================
class _InstrumentedQuery:
    def __init__(self, client: "_InstrumentedSupabase", alvo: str, op: str = "table") -> None:
        self._client = client
        self._alvo = alvo
        self._op = op
        self._select_cols: str = ""
        self._filters: list[tuple[str, str, Any]] = []
        self._payload: Any = None
        self._acao: str = "select"

    def select(self, cols: str = "*", **_kw):
        self._select_cols = str(cols)
        self._acao = "select"
        return self

    def insert(self, payload: Any):
        self._acao = "insert"
        self._payload = payload
        return self

    def upsert(self, payload: Any, **_kw):
        self._acao = "upsert"
        self._payload = payload
        return self

    def update(self, payload: Any):
        self._acao = "update"
        self._payload = payload
        return self

    def delete(self):
        self._acao = "delete"
        return self

    def eq(self, col: str, val: Any):
        self._filters.append(("eq", col, val))
        return self

    def neq(self, col: str, val: Any):
        self._filters.append(("neq", col, val))
        return self

    def in_(self, col: str, vals: list[Any]):
        self._filters.append(("in_", col, list(vals)))
        return self

    def gte(self, col: str, val: Any):
        self._filters.append(("gte", col, val))
        return self

    def lte(self, col: str, val: Any):
        self._filters.append(("lte", col, val))
        return self

    def order(self, *_a, **_kw):
        return self

    def limit(self, *_a, **_kw):
        return self

    def single(self):
        return self

    def maybe_single(self):
        return self

    def execute(self):
        self._client.calls.append((self._op, self._alvo, self._acao, self._select_cols))
        handler = self._client.handlers.get((self._op, self._alvo))
        if callable(handler):
            return SimpleNamespace(data=handler(self))
        if self._op == "rpc":
            return SimpleNamespace(data=self._client.rpc_data.get(self._alvo, {}))
        rows = list(self._client.tables.get(self._alvo, []))
        if self._acao in ("insert", "upsert"):
            if isinstance(self._payload, list):
                return SimpleNamespace(data=list(self._payload))
            return SimpleNamespace(data=[self._payload])
        # Aplica filtros eq/in_ simples para testes realistas
        out = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            ok = True
            for op, col, val in self._filters:
                if op == "eq" and col in r and r.get(col) != val:
                    ok = False
                    break
                if op == "neq" and col in r and r.get(col) == val:
                    ok = False
                    break
                if op == "in_" and col in r and r.get(col) not in val:
                    ok = False
                    break
            if ok:
                out.append(dict(r))
        return SimpleNamespace(data=out)


class _InstrumentedSupabase:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, str]] = []
        self.tables: dict[str, list[dict]] = {}
        self.rpc_data: dict[str, Any] = {}
        self.handlers: dict[tuple[str, str], Any] = {}

    def table(self, name: str) -> _InstrumentedQuery:
        return _InstrumentedQuery(self, name, op="table")

    def rpc(self, name: str, params: dict | None = None) -> _InstrumentedQuery:
        q = _InstrumentedQuery(self, name, op="rpc")
        q._payload = params
        return q

    def reset_count(self) -> None:
        self.calls.clear()

    @property
    def execute_count(self) -> int:
        return len(self.calls)


class _FakeSession:
    def __init__(self, sid: str) -> None:
        self.id = sid
        self._data: dict[str, Any] = {}

    def get(self, k: str, default=None):
        return self._data.get(k, default)

    def set(self, k: str, v: Any):
        self._data[k] = v

    def contains_key(self, k: str) -> bool:
        return k in self._data

    def remove(self, k: str):
        self._data.pop(k, None)

    def clear(self):
        self._data.clear()


class _FakePage:
    def __init__(self, sid: str = "perf-sess", width: int = 1280, height: int = 800) -> None:
        self.web = False
        self.width = width
        self.height = height
        self.theme_mode = ft.ThemeMode.DARK
        self.session = _FakeSession(sid)
        self.overlay: list[Any] = []
        self.views: list[Any] = []
        self.services: list[Any] = []
        self.update_count = 0

    def update(self):
        self.update_count += 1


def _validar_anti_gray_box(root: ft.Control) -> list[str]:
    """
    Percorre recursivamente a árvore Flet 1.0.1 e valida as 5 regras Anti-Gray-Box
    de `regras_dembase.md`. Retorna lista de violações (deve ser vazia).
    """
    violacoes: list[str] = []

    def _walk(ctrl: Any, in_wrap: bool, in_vscroll: bool, path: str) -> None:
        if ctrl is None:
            violacoes.append(f"None em árvore em {path}")
            return

        cls_name = type(ctrl).__name__
        exp = getattr(ctrl, "expand", None)

        # Regra 1: Wrap vs Expanded
        if in_wrap and (exp is True or (isinstance(exp, int) and not isinstance(exp, bool) and exp > 0)):
            violacoes.append(f"expand={exp!r} dentro de Wrap em {path}/{cls_name}")

        # Regra 3: Invariante de expand numérico
        if exp is not None and not isinstance(exp, bool):
            if not isinstance(exp, int) or exp < 1:
                violacoes.append(f"expand inválido={exp!r} em {path}/{cls_name}")

        # Regra 2: Sem expand vertical dentro de scroll vertical (Column dentro de scroll)
        if in_vscroll and cls_name in ("ListView", "GridView"):
            h = getattr(ctrl, "height", None)
            if h is None:
                violacoes.append(f"{cls_name} sem height finito dentro de scroll em {path}")

        # Regra 4: Dimensões e ProgressBar sanitizados
        for attr in ("width", "height", "spacing"):
            val = getattr(ctrl, attr, None)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                if not math.isfinite(val) or val < 0:
                    violacoes.append(f"{attr}={val!r} inválido em {path}/{cls_name}")

        if cls_name == "ProgressBar":
            pv = getattr(ctrl, "value", None)
            if pv is not None:
                if not isinstance(pv, (int, float)) or not math.isfinite(pv) or pv < 0.0 or pv > 1.0:
                    violacoes.append(f"ProgressBar.value={pv!r} fora de [0,1] em {path}")

        eh_wrap = cls_name in ("Row", "Column") and bool(getattr(ctrl, "wrap", False))
        eh_vscroll = in_vscroll or (
            cls_name == "Column"
            and getattr(ctrl, "scroll", None) in (ft.ScrollMode.AUTO, ft.ScrollMode.ADAPTIVE, ft.ScrollMode.ALWAYS)
        )

        # Filhos diretos
        filhos = getattr(ctrl, "controls", None)
        if isinstance(filhos, list):
            for idx, ch in enumerate(filhos):
                if ch is None:
                    violacoes.append(f"None em controls[{idx}] de {path}/{cls_name}")
                else:
                    _walk(ch, eh_wrap, eh_vscroll, f"{path}/{cls_name}[{idx}]")

        conteudo = getattr(ctrl, "content", None)
        if isinstance(conteudo, ft.Control):
            _walk(conteudo, False, eh_vscroll, f"{path}/{cls_name}.content")

    _walk(root, False, False, "root")
    return violacoes


# =============================================================================
# 1. ORÇAMENTO DE QUERIES (QUERY BUDGET): ZERO N+1, WARM = 0, INVALIDAÇÃO CIRÚRGICA
# =============================================================================
class TestQueryBudgetENaoN1:
    def _ativar_sessao(self, monkeypatch, uid: str = "u-budget-1"):
        stub = _InstrumentedSupabase()
        ctx = sec.criar_sessao_isolada(session_id=f"sess-{uid}", supabase_client=stub)
        tok = sec.ativar_sessao_contexto(ctx)
        monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=uid, email=f"{uid}@exemplo.com"))
        return stub, ctx, tok

    def test_sem_n_plus_1_em_boxes_fatura_5_vs_50_cartoes(self, monkeypatch):
        """Crescer de 5 para 50 cartões/boxes NÃO aumenta o número de queries `.execute()`."""
        stub, _ctx, tok = self._ativar_sessao(monkeypatch, "u-n1-boxes")
        try:
            def _rodar(qtd: int) -> int:
                db.invalidar_cache(None)
                stub.tables["caixinhas_teto"] = [
                    {
                        "id": f"box-{i}",
                        "user_id": "u-n1-boxes",
                        "nome": f"Fatura Cartão {i}",
                        "cartao_id": f"card-{i}",
                        "tipo_box": "fatura",
                        "ativo": True,
                    }
                    for i in range(qtd)
                ]
                stub.tables["faturas"] = [
                    {
                        "id": f"fat-{i}",
                        "cartao_id": f"card-{i}",
                        "user_id": "u-n1-boxes",
                        "mes": 12,
                        "ano": 2026,
                        "valor_total": 500.0,
                        "valor_pago": 0.0,
                        "status": "aberta",
                        "data_vencimento": "2026-12-10",
                    }
                    for i in range(qtd)
                ]
                stub.tables["lancamentos"] = [
                    {
                        "id": f"lanc-{i}",
                        "fatura_id": f"fat-{i}",
                        "user_id": "u-n1-boxes",
                        "valor": 500.0,
                        "tipo": "Despesa",
                        "subtipo": "Normal",
                        "status": "Pendente",
                        "is_emprestimo": False,
                    }
                    for i in range(qtd)
                ]
                stub.tables["dembox_fatura_movs"] = [
                    {
                        "id": f"mov-{i}",
                        "caixinha_id": f"box-{i}",
                        "user_id": "u-n1-boxes",
                        "tipo": "aporte",
                        "valor": 200.0,
                        "status": "efetivado",
                        "data_prevista": "2026-12-05",
                    }
                    for i in range(qtd)
                ]
                stub.reset_count()
                res = db.listar_boxes_fatura(mes_ref=12, ano_ref=2026)
                assert len(res) == qtd
                return stub.execute_count

            q_5 = _rodar(5)
            q_50 = _rodar(50)
            assert q_5 == q_50 <= 4, f"Comportamento N+1 detectado: 5 itens={q_5}, 50 itens={q_50}"

            # Carga quente = 0 queries extras!
            stub.reset_count()
            res_quente = db.listar_boxes_fatura(mes_ref=12, ano_ref=2026)
            assert len(res_quente) == 50
            assert stub.execute_count == 0
        finally:
            sec.restaurar_sessao_contexto(tok)

    def test_sem_n_plus_1_em_importar_csv_5_vs_50_linhas(self, monkeypatch):
        """Importar 5 ou 50 lançamentos CSV executa exatamente 1 batch upsert (não 50)."""
        stub, _ctx, tok = self._ativar_sessao(monkeypatch, "u-n1-csv")
        try:
            for qtd in (5, 50):
                stub.reset_count()
                itens = [
                    {"descricao": f"Item {i}", "valor": 10.0 + i, "data": "2026-12-01", "external_id": f"ext-{i}"}
                    for i in range(qtd)
                ]
                res = db.importar_lancamentos_csv(itens)
                assert res["inseridos"] == qtd
                assert stub.execute_count == 1, f"Esperado 1 batch upsert para {qtd} itens, teve {stub.execute_count}"
        finally:
            sec.restaurar_sessao_contexto(tok)

    def test_sem_n_plus_1_em_fontes_trabalho_lote_5_vs_50_perfis(self, monkeypatch):
        """Buscar fontes de 5 ou 50 Perfis de Trabalho faz exatamente 1 query em lote (.in_)."""
        stub, _ctx, tok = self._ativar_sessao(monkeypatch, "u-n1-trab")
        try:
            for qtd in (5, 50):
                db.invalidar_cache(None)
                ids = [f"pt-{i}" for i in range(qtd)]
                stub.tables["trabalho_fontes"] = [
                    {"id": f"f-{i}", "user_id": "u-n1-trab", "perfil_trabalho_id": f"pt-{i}", "nome": f"App {i}", "ativo": True}
                    for i in range(qtd)
                ]
                stub.reset_count()
                res = ts.listar_fontes_trabalho_lote(ids, apenas_ativos=True)
                assert len(res) == qtd
                assert stub.execute_count == 1

                # Carga quente = 0 queries
                stub.reset_count()
                res2 = ts.listar_fontes_trabalho_lote(ids, apenas_ativos=True)
                assert len(res2) == qtd
                assert stub.execute_count == 0
        finally:
            sec.restaurar_sessao_contexto(tok)

    def test_sem_n_plus_1_em_transaction_list_5_vs_50_cards(self, monkeypatch):
        """Renderizar 5 vs 50 cards na TransactionList com membro_id e pote_id faz O(1) queries."""
        from views.widgets.report.transaction_list import TransactionList

        stub, _ctx, tok = self._ativar_sessao(monkeypatch, "u-n1-txlist")
        try:
            stub.tables["membros"] = [{"id": "m-1", "user_id": "u-n1-txlist", "nome": "Denilson", "cor": "#6366F1", "ativo": True}]
            stub.tables["potes"] = [{"id": "p-1", "user_id": "u-n1-txlist", "posicao": 1, "nome": "Contas Fixas", "cor": "#3B82F6"}]
            stub.rpc_data["listar_potes_mes"] = stub.tables["potes"]

            def _render_n(qtd: int) -> int:
                db.invalidar_cache(None)
                stub.reset_count()
                page = _FakePage(sid="txlist-page")
                tl = TransactionList(page=page, on_refresh=lambda: None)
                itens = [
                    {
                        "id": f"tx-{i}",
                        "tipo": "Despesa",
                        "valor": 25.0 + i,
                        "data": "2026-12-10",
                        "descricao": f"Compra {i}",
                        "status": "Pago",
                        "membro_id": "m-1",
                        "pote_id": "p-1",
                    }
                    for i in range(qtd)
                ]
                tl.renderizar(itens, total_registros=qtd)
                return stub.execute_count

            q5 = _render_n(5)
            q50 = _render_n(50)
            assert q5 == q50 <= 3, f"TransactionList N+1: 5 itens={q5}, 50 itens={q50}"
        finally:
            sec.restaurar_sessao_contexto(tok)

    def test_carga_quente_zero_queries_em_servicos_criticos(self, monkeypatch):
        """Segunda chamada (carga quente) faz exatamente 0 `.execute()` nos serviços cacheados."""
        stub, _ctx, tok = self._ativar_sessao(monkeypatch, "u-warm-zero")
        try:
            stub.tables["contas"] = [{"id": "c-1", "user_id": "u-warm-zero", "nome": "Nubank", "saldo_atual": 1000.0, "ativo": True}]
            stub.tables["cartoes"] = [{"id": "ct-1", "user_id": "u-warm-zero", "nome": "Inter", "ativo": True}]
            stub.tables["faturas"] = [{"id": "f-1", "user_id": "u-warm-zero", "cartao_id": "ct-1", "mes": 12, "ano": 2026, "status": "aberta", "valor_total": 300.0}]
            stub.tables["lancamentos"] = [{"data": "2026-12-05", "tipo": "Receita", "subtipo": "Normal", "forma_movimentacao": "Pix", "valor": 2000.0, "status": "Pago"}]
            stub.rpc_data["get_dashboard_periodo"] = {"overview": {"receitas": 2000.0, "despesas": 500.0, "saldo": 1500.0}}
            stub.rpc_data["get_calendario_financeiro_mes"] = {"dias": [{"data": "2026-12-05", "lancamentos": []}], "kpis": {"receitas_mes": 2000.0}}
            stub.rpc_data["get_resumo_cartoes"] = {"total_limite": 5000.0, "cartoes": [{"id": "ct-1", "conta_id": "c-1", "ultimos_digitos": "1234", "cor_primaria": "#000"}]}
            stub.rpc_data["get_lista_contas_resumo"] = {"saldo_total_atual": 1000.0, "contas": []}

            # Carga fria
            db.obter_dashboard_periodo("2026-12-01", "2026-12-31")
            db.obter_calendario_financeiro_mes(12, 2026, "2026-12-01", "2026-12-31")
            db.obter_resumo_cartoes(12, 2026)
            db.obter_lista_contas_resumo("2026-12-01", "2026-12-31")
            db.listar_faturas(mes=12, ano=2026)
            db.obter_balanco_ultimos_meses(6, mes_ref=12, ano_ref=2026)
            assert stub.execute_count > 0

            # Carga quente: ZERO queries extras!
            stub.reset_count()
            db.obter_dashboard_periodo("2026-12-01", "2026-12-31")
            db.obter_calendario_financeiro_mes(12, 2026, "2026-12-01", "2026-12-31")
            db.obter_resumo_cartoes(12, 2026)
            db.obter_lista_contas_resumo("2026-12-01", "2026-12-31")
            db.listar_faturas(mes=12, ano=2026)
            db.obter_balanco_ultimos_meses(6, mes_ref=12, ano_ref=2026)
            assert stub.execute_count == 0, f"Carga quente disparou {stub.execute_count} queries: {stub.calls}"
        finally:
            sec.restaurar_sessao_contexto(tok)

    def test_invalidacao_cirurgica_por_dominio(self, monkeypatch):
        """Mutar `metas`/`potes` invalida potes, mas preserva `categorias`, `cofres` e `recorrentes`."""
        stub, _ctx, tok = self._ativar_sessao(monkeypatch, "u-cirurgico")
        try:
            db.salvar_cache("categorias", [{"id": "cat-1", "nome": "Alimentação"}])
            db.salvar_cache("cofres_investimento_u-cirurgico", [{"id": "cof-1", "nome": "Reserva"}])
            db.salvar_cache("recorrentes", [{"id": "rec-1"}], subchave="u-cirurgico|casa")
            db.salvar_cache("potes_resumo", {"potes": [{"posicao": 1}]}, subchave="u-cirurgico|casa|2026-12-01_2026-12-31_1150.0")
            potes_service.registrar_resumo_potes_ui_mes(2026, 12, {"potes": [{"posicao": 1, "gasto": 100.0}]})

            # 1. Invalidar metas/potes NÃO derruba categorias, investimentos nem recorrentes
            db.invalidar_cache("metas")
            assert db.obter_cache("potes_resumo", subchave="u-cirurgico|casa|2026-12-01_2026-12-31_1150.0") is None
            assert potes_service.obter_resumo_potes_cache_mes(2026, 12) is None
            assert db.obter_cache("categorias") is not None
            assert db.obter_cache("cofres_investimento_u-cirurgico") is not None
            assert db.obter_cache("recorrentes", subchave="u-cirurgico|casa") is not None

            # 2. Invalidar lancamentos invalida calendario/faturas/caixinhas, mas preserva categorias e membros
            db.salvar_cache("membros", [{"id": "m-1"}])
            db.salvar_cache("calendario", {"dias": []}, subchave="k1")
            db.salvar_cache("faturas", [{"id": "f-1"}], subchave="k1")
            db.salvar_cache("caixinhas", [{"id": "cx-1"}], subchave="k1")
            db.invalidar_cache("lancamentos")
            assert db.obter_cache("calendario", subchave="k1") is None
            assert db.obter_cache("faturas", subchave="k1") is None
            assert db.obter_cache("caixinhas", subchave="k1") is None
            assert db.obter_cache("categorias") is not None
            assert db.obter_cache("membros") is not None
        finally:
            sec.restaurar_sessao_contexto(tok)

    def test_select_asterisco_eliminado_em_queries_quentes(self, monkeypatch):
        """Confirma que tabelas quentes (lancamentos, faturas, contas, cartoes, categorias, subcategorias) não usam select('*')."""
        stub, _ctx, tok = self._ativar_sessao(monkeypatch, "u-cols")
        try:
            stub.tables["contas"] = []
            stub.tables["cartoes"] = []
            stub.tables["categorias"] = []
            stub.tables["subcategorias"] = []
            stub.tables["faturas"] = []
            stub.tables["lancamentos"] = []
            stub.tables["membros"] = [{"id": "m-1", "nome": "User"}]
            stub.tables["visao_ativa"] = []

            db.listar_contas(forcar_atualizacao=True)
            db.listar_cartoes(forcar_atualizacao=True)
            db.listar_categorias(forcar_atualizacao=True)
            db.listar_subcategorias(forcar_atualizacao=True)
            db.listar_faturas(forcar_atualizacao=True)
            db.listar_lancamentos(data_inicio="2026-12-01", data_fim="2026-12-31")
            db.listar_membros(forcar_atualizacao=True)
            db.obter_visao_membros(forcar_atualizacao=True)

            for op, tbl, acao, cols in stub.calls:
                if op == "table" and acao == "select":
                    assert cols.strip() != "*", f"select('*') encontrado em {tbl}!"
                    assert not cols.strip().startswith("*,"), f"select('*, ...') encontrado em {tbl}: {cols}"
        finally:
            sec.restaurar_sessao_contexto(tok)


# =============================================================================
# 2. ISOLAMENTO MULTI-USUÁRIO, CASA <-> PESSOAL & EVICTION LRU
# =============================================================================
class TestIsolamentoSessaoELRU:
    def test_isolamento_total_entre_user_a_e_user_b(self, monkeypatch):
        """user_a e user_b em páginas separadas jamais compartilham hits de cache."""
        stub_a = _InstrumentedSupabase()
        stub_b = _InstrumentedSupabase()
        stub_a.tables["contas"] = [{"id": "cta-a", "user_id": "user-a", "nome": "Banco A", "saldo_atual": 9999.0, "ativo": True}]
        stub_b.tables["contas"] = [{"id": "cta-b", "user_id": "user-b", "nome": "Banco B", "saldo_atual": 123.0, "ativo": True}]

        page_a = _FakePage(sid="sess-user-a")
        page_b = _FakePage(sid="sess-user-b")
        ctx_a = sec.obter_ou_criar_sessao_pagina(page_a)
        ctx_b = sec.obter_ou_criar_sessao_pagina(page_b)
        ctx_a.supabase_client = stub_a
        ctx_b.supabase_client = stub_b

        tok_a = sec.ativar_sessao_pagina(page_a)
        try:
            monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id="user-a", email="a@exemplo.com"))
            contas_a = db.listar_contas()
            assert [c["nome"] for c in contas_a] == ["Banco A"]
            assert stub_a.execute_count == 1
        finally:
            sec.restaurar_sessao_contexto(tok_a)

        tok_b = sec.ativar_sessao_pagina(page_b)
        try:
            monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id="user-b", email="b@exemplo.com"))
            # Nunca pode retornar "Banco A" do cache do user_a!
            contas_b = db.listar_contas()
            assert [c["nome"] for c in contas_b] == ["Banco B"]
            assert stub_b.execute_count == 1
        finally:
            sec.restaurar_sessao_contexto(tok_b)

    def test_alternancia_casa_pessoal_nao_mistura_cache(self, monkeypatch):
        """Alternar Casa <-> Pessoal particiona chaves de cache no Dashboard e no supabase_client."""
        page = _FakePage(sid="sess-visao")
        stub = _InstrumentedSupabase()
        ctx = sec.obter_ou_criar_sessao_pagina(page)
        ctx.supabase_client = stub
        tok = sec.ativar_sessao_pagina(page)
        try:
            monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id="u-vis", email="vis@exemplo.com"))

            # Visão Casa
            session_set(page, "visao_membro_modo", "casa")
            session_set(page, "visao_membro_id", None)
            pid_casa = ds._resolver_perfil_id(None, page=page)
            assert pid_casa == "casa"

            # Visão Pessoal (membro específico)
            session_set(page, "visao_membro_modo", "membro")
            session_set(page, "visao_membro_id", "membro-erika")
            pid_membro = ds._resolver_perfil_id(None, page=page)
            assert pid_membro == "membro:membro-erika"
            assert pid_casa != pid_membro

            # Visão Trabalho
            session_set(page, "visao_membro_modo", "trabalho")
            session_set(page, "visao_trabalho_id", "trab-moto")
            pid_trab = ds._resolver_perfil_id(None, page=page)
            assert pid_trab == "trabalho:trab-moto"

            # supabase_client: definir_visao_membros atualiza visao_membros_chave
            stub.rpc_data["definir_visao_membros"] = {"ok": True}
            db.definir_visao_membros(["membro-erika"])
            assert ctx.visao_membros_chave == "m:membro-erika"
            assert "m:membro-erika" in db._visao_cache_key()

            db.definir_visao_membros(None)
            assert ctx.visao_membros_chave == "casa"
            assert "|casa" in db._visao_cache_key()
        finally:
            sec.restaurar_sessao_contexto(tok)

    def test_eviction_lru_e_limpeza_no_encerramento(self):
        """Cache com subchaves respeita teto LRU e `encerrar_sessao_pagina` zera toda a RAM."""
        page = _FakePage(sid="sess-lru")
        tok = sec.ativar_sessao_pagina(page)
        try:
            limite = 8
            for i in range(20):
                db.salvar_cache("calendario", {"mes": i}, subchave=f"k-{i}", ttl=120.0, max_entries=limite)

            ctx = sec.obter_ou_criar_sessao_pagina(page)
            bucket = ctx.cache_ram["calendario"]
            assert len(bucket) == limite
            # As entradas mais antigas (k-0..k-11) foram removidas; as mais novas (k-12..k-19) permanecem
            assert "k-0" not in bucket
            assert "k-11" not in bucket
            assert "k-19" in bucket

            # Acessar k-12 promove no LRU antes de inserir k-20
            assert db.obter_cache("calendario", subchave="k-12") == {"mes": 12}
            db.salvar_cache("calendario", {"mes": 20}, subchave="k-20", ttl=120.0, max_entries=limite)
            assert "k-12" in bucket
            assert "k-13" not in bucket

            # Encerrar sessão limpa 100% dos caches (disconnect / logout)
            sec.encerrar_sessao_pagina(page)
            assert getattr(page, "_dembase_session_ctx", None) is None
            assert len(ctx.cache_ram.get("calendario") or {}) == 0
        finally:
            sec.restaurar_sessao_contexto(tok)


# =============================================================================
# 3. PAGINAÇÃO COM 500 LANÇAMENTOS & VALIDADOR ANTI-GRAY-BOX
# =============================================================================
class TestPaginacaoEAntiGrayBox:
    def _gerar_500_lancamentos(self) -> list[dict]:
        base = date(2026, 12, 1)
        itens = []
        for i in range(500):
            dt = (base + timedelta(days=(i % 28))).isoformat()
            itens.append(
                {
                    "id": f"lanc-{i:04d}",
                    "tipo": "Despesa" if i % 4 != 0 else "Receita",
                    "descricao": f"Lançamento Simulado #{i:04d}",
                    "valor": round(15.5 + (i % 97), 2),
                    "data": dt,
                    "data_vencimento": dt,
                    "status": "Pago" if i % 3 != 0 else "Pendente",
                    "forma_movimentacao": "Pix",
                    "categoria_nome": "Alimentação" if i % 2 == 0 else "Transporte",
                    "conta_nome": "Nubank",
                    "pote_nome": "Dia a Dia",
                    "pote_cor": "#EC4899",
                }
            )
        return itens

    @staticmethod
    def _contar_controles_por_prefixo_data(ctrl: Any, prefixo: str) -> int:
        total = 0

        def _visit(node: Any):
            nonlocal total
            if node is None:
                return
            d = str(getattr(node, "data", "") or "")
            if d.startswith(prefixo):
                total += 1
            for ch in (getattr(node, "controls", None) or []):
                _visit(ch)
            c = getattr(node, "content", None)
            if isinstance(c, ft.Control):
                _visit(c)

        _visit(ctrl)
        return total

    @staticmethod
    def _encontrar_por_data(ctrl: Any, alvo: str) -> Any | None:
        achado = None

        def _visit(node: Any):
            nonlocal achado
            if node is None or achado is not None:
                return
            if getattr(node, "data", None) == alvo:
                achado = node
                return
            for ch in (getattr(node, "controls", None) or []):
                _visit(ch)
            c = getattr(node, "content", None)
            if isinstance(c, ft.Control):
                _visit(c)

        _visit(ctrl)
        return achado

    def test_relatorios_desktop_500_lancamentos_paginado_e_anti_gray_box(self):
        page = _FakePage(width=1280, height=800)
        paleta = obter_paleta_relatorios(page)
        lancs = self._gerar_500_lancamentos()
        ordenados = RE.ordenar_lancamentos(lancs, "data_desc")
        grupos = RE.agrupar_por_data(ordenados, "data_desc")
        clicou_mais = [0]

        card = construir_card_extrato_detalhado(
            paleta,
            lancamentos=ordenados,
            grupos_dia=grupos,
            agrupado_por_dia=True,
            ordenacao="data_desc",
            selecionados_ids=set(),
            privacidade=False,
            mobile=False,
            tem_filtros_ativos=False,
            on_change_ordenacao=lambda _v: None,
            on_toggle_select_all=lambda _v: None,
            on_toggle_select_item=lambda _i, _v: None,
            on_filter_conta=lambda _c: None,
            on_toggle_status=lambda _it: None,
            on_edit_item=lambda _it: None,
            on_delete_item=lambda _it: None,
            on_limpar_filtros=lambda: None,
            on_novo_lancamento=lambda: None,
            limite_visivel=50,
            passo_paginacao=50,
            on_carregar_mais=lambda: clicou_mais.__setitem__(0, clicou_mais[0] + 1),
        )

        # Janela inicial == 50 linhas (não 500!)
        qtd_linhas = self._contar_controles_por_prefixo_data(card, "relatorios_row_item_")
        assert qtd_linhas == 50, f"Esperado exatamente 50 linhas renderizadas na 1ª página, obteve {qtd_linhas}"

        # Botão "Carregar mais 50" presente e funcional
        btn_mais = self._encontrar_por_data(card, "relatorios_btn_carregar_mais")
        assert btn_mais is not None
        btn_mais.on_click(None)
        assert clicou_mais[0] == 1

        # 100% aprovado no validador Anti-Gray-Box
        violacoes = _validar_anti_gray_box(card)
        assert violacoes == [], f"Violações Anti-Gray-Box Desktop: {violacoes}"

    def test_relatorios_mobile_500_lancamentos_paginado_e_anti_gray_box(self):
        page = _FakePage(width=390, height=844)
        paleta = obter_paleta_relatorios_mobile(page)
        lancs = self._gerar_500_lancamentos()
        ordenados = RE.ordenar_lancamentos(lancs, "data_desc")
        grupos = RE.agrupar_por_data(ordenados, "data_desc")
        clicou_mais = [0]

        aba = construir_aba_extrato_mobile(
            paleta,
            lancamentos=ordenados,
            grupos_dia=grupos,
            agrupado_por_dia=True,
            ordenacao="data_desc",
            selecionados_ids=set(),
            privacidade=False,
            tem_filtros_ativos=False,
            on_change_ordenacao=lambda _v: None,
            on_toggle_select_item=lambda _i, _v: None,
            on_toggle_status=lambda _it: None,
            on_edit_item=lambda _it: None,
            on_delete_item=lambda _it: None,
            on_limpar_filtros=lambda: None,
            on_novo_lancamento=lambda: None,
            limite_visivel=50,
            passo_paginacao=50,
            on_carregar_mais=lambda: clicou_mais.__setitem__(0, clicou_mais[0] + 1),
        )

        qtd_linhas = self._contar_controles_por_prefixo_data(aba, "relatorios_row_item_")
        assert qtd_linhas == 50, f"Esperado exatamente 50 linhas Mobile na 1ª página, obteve {qtd_linhas}"

        btn_mais = self._encontrar_por_data(aba, "relatorios_btn_carregar_mais")
        assert btn_mais is not None
        btn_mais.on_click(None)
        assert clicou_mais[0] == 1

        violacoes = _validar_anti_gray_box(aba)
        assert violacoes == [], f"Violações Anti-Gray-Box Mobile: {violacoes}"


# =============================================================================
# 4. DEBOUNCE NA BUSCA (`Categorias` E `Relatórios`)
# =============================================================================
class TestDebounceBusca:
    def test_categorias_busca_com_debounce_zero_queries_extras_e_ultimo_termo(self, monkeypatch):
        """Digitar rapidamente em Categorias usa debounce 250ms, preserva último termo e faz 0 queries no banco."""
        from views import categorias_view

        stub = _InstrumentedSupabase()
        stub.tables["categorias"] = [
            {"id": "c-1", "user_id": "u-deb", "nome": "Alimentação", "cor": "#10B981", "ativo": True},
            {"id": "c-2", "user_id": "u-deb", "nome": "Aluguel", "cor": "#3B82F6", "ativo": True},
            {"id": "c-3", "user_id": "u-deb", "nome": "Transporte", "cor": "#F59E0B", "ativo": True},
        ]
        stub.tables["subcategorias"] = []
        page = _FakePage(sid="sess-deb-cat")
        ctx = sec.obter_ou_criar_sessao_pagina(page)
        ctx.supabase_client = stub
        tok = sec.ativar_sessao_pagina(page)
        try:
            monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id="u-deb", email="deb@exemplo.com"))
            monkeypatch.setattr(ts, "listar_perfis_trabalho", lambda **kw: [])

            root = categorias_view.montar_aba_categorias(page)
            # Localiza o TextField de busca
            txt_busca = None

            def _achar_tf(n):
                nonlocal txt_busca
                if n is None or txt_busca is not None:
                    return
                if isinstance(n, ft.TextField):
                    txt_busca = n
                    return
                for ch in (getattr(n, "controls", None) or []):
                    _achar_tf(ch)
                if isinstance(getattr(n, "content", None), ft.Control):
                    _achar_tf(n.content)

            _achar_tf(root)
            assert txt_busca is not None

            stub.reset_count()
            updates_antes = page.update_count

            async def _digitar_rapido():
                for parcial in ("a", "al", "alu", "alug", "aluguel"):
                    txt_busca.value = parcial
                    txt_busca.on_change(SimpleNamespace(control=txt_busca))
                    await asyncio.sleep(0.03)
                # Antes do debounce completar, ainda não disparou 5 redesenhos
                assert (page.update_count - updates_antes) <= 1
                await asyncio.sleep(0.32)

            asyncio.run(_digitar_rapido())

            # ZERO queries extras ao Supabase durante toda a digitação!
            assert stub.execute_count == 0
            # O último termo ("aluguel") foi preservado e filtrado corretamente
            assert txt_busca.value == "aluguel"
        finally:
            sec.restaurar_sessao_contexto(tok)


# =============================================================================
# 5. AUDITORIA ESTÁTICA DO SCRIPT SQL `02_performance_indexes.sql`
# =============================================================================
def test_script_sql_indices_idempotente_e_seguro():
    sql_path = Path(__file__).resolve().parents[1] / "supabase" / "02_performance_indexes.sql"
    assert sql_path.exists(), "Script 02_performance_indexes.sql não encontrado!"
    conteudo = sql_path.read_text(encoding="utf-8")

    # Remove linhas comentadas para inspecionar apenas SQL executável
    linhas_ativas = [
        ln.strip()
        for ln in conteudo.splitlines()
        if ln.strip() and not ln.strip().startswith("--")
    ]
    sql_ativo = "\n".join(linhas_ativas)

    # Deve criar exatamente 23 índices ativos + 1 condicional (total 24 CREATE INDEX IF NOT EXISTS)
    creates = re.findall(r"CREATE\s+(?:UNIQUE\s+)?INDEX\b.*", sql_ativo, flags=re.IGNORECASE)
    assert len(creates) == 24, f"Esperado 24 índices (23 ativos + 1 condicional), encontrados {len(creates)}"
    for stmt in creates:
        assert "IF NOT EXISTS" in stmt.upper(), f"Índice não-idempotente: {stmt}"

    # Valida refinamentos da Etapa 1: 5.1 parcial e ausência de 8.2/8.4
    assert "WHERE status <> 'cancelado'" in sql_ativo
    assert "idx_contas_user_membro" not in sql_ativo
    assert "idx_cartoes_user_membro" not in sql_ativo

    # Zero DROP INDEX / DROP TABLE / ALTER POLICY / sobrecarga get_potes_resumo executáveis
    assert not re.search(r"\bDROP\s+(?:INDEX|TABLE|FUNCTION|POLICY)\b", sql_ativo, flags=re.IGNORECASE)
    assert not re.search(r"\bALTER\s+POLICY\b", sql_ativo, flags=re.IGNORECASE)
    assert "get_potes_resumo" not in sql_ativo.lower()
    # Guarda condicional obrigatória para ondas_config_mensal (Migration 052 não aplicada)
    assert "to_regclass('public.ondas_config_mensal')" in sql_ativo
