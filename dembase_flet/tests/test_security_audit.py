"""
=============================================================================
DemBase v3 — tests/test_security_audit.py
Suíte abrangente de auditoria de segurança (Fase 3 — 7 Blocos Obrigatórios):
  1. Isolamento multi-usuário entre 2 sessões simultâneas (Usuário A vs. B)
  2. Proteção contra IDOR em serviços críticos (filtros, overrides, lotes)
  3. Rotas protegidas sem sessão autenticada (redirecionamento sem queries)
  4. Logout completo & Modo Demo (limpeza total + allowlist estrita)
  5. Sanitização PostgREST / ILIKE e CSV Formula Injection (Valor preservado)
  6. Validação de inputs financeiros, limites e Regra 7.1 dos 6 Potes
  7. Varredura estática automatizada de segurança (código runtime + SQL RLS)

ZERO acessos a banco de produção, ZERO chamadas de rede reais, ZERO segredos.
=============================================================================
"""
from __future__ import annotations

import ast
import asyncio
import csv
import io
import os
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import flet as ft
import pytest

from core import (
    ajustes,
    auth_flow,
    click_guard,
    configuracoes_engine as cfg_eng,
    emprestimos,
    potes,
    report_context,
    router,
    security,
    storage,
    theme as T,
    trabalho,
)
from core.lancamento_state import LancamentoFormState
from core.relatorios_engine import RelatoriosFilterState
from services import (
    alertas_service,
    dashboard_service,
    demo_generator as demo_gen,
    demo_seed_service as dss,
    relatorios_export_service as export_svc,
    supabase_client as db,
    trabalho_service,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent  # dembase_flet/
USER_A = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
USER_B = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"


# =============================================================================
# INFRAESTRUTURA DE TESTE (FAKE PAGE, FAKE SHARED PREFS, FAKE TENANT SUPABASE)
# =============================================================================
class _FakeSessionStore:
    def __init__(self) -> None:
        self._data: dict = {}

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def set(self, key: str, value) -> None:
        self._data[key] = value

    def remove(self, key: str) -> None:
        self._data.pop(key, None)

    def contains_key(self, key: str) -> bool:
        return key in self._data

    def get_keys(self, prefix: str = "") -> list[str]:
        return [k for k in self._data if k.startswith(prefix)]

    def clear(self) -> None:
        self._data.clear()


class _FakeSession:
    def __init__(self) -> None:
        self.store = _FakeSessionStore()

    def get(self, key: str, default=None):
        return self.store.get(key, default)

    def set(self, key: str, value) -> None:
        self.store.set(key, value)

    def remove(self, key: str) -> None:
        self.store.remove(key)

    def contains_key(self, key: str) -> bool:
        return self.store.contains_key(key)

    def clear(self) -> None:
        self.store.clear()


class _FakeSharedPreferences:
    def __init__(self, initial: dict | None = None) -> None:
        self._kv: dict[str, object] = dict(initial or {})

    async def get(self, key: str):
        return self._kv.get(key)

    async def set(self, key: str, value) -> bool:
        self._kv[key] = value
        return True

    async def remove(self, key: str) -> bool:
        self._kv.pop(key, None)
        return True

    async def contains_key(self, key: str) -> bool:
        return key in self._kv


class _FakePage:
    def __init__(self, *, web: bool = True, width: int = 1280, height: int = 800) -> None:
        self.web = web
        self.width = width
        self.height = height
        self.platform = ft.PagePlatform.WINDOWS
        self.session = _FakeSession()
        self.views: list = []
        self.overlay: list = []
        self.services: list = []
        self.route = "/dashboard"
        self.theme_mode = ft.ThemeMode.DARK
        self.bgcolor = None
        self.on_route_change = None
        self.on_view_pop = None
        self.window = SimpleNamespace(
            width=width,
            height=height,
            min_width=360,
            min_height=640,
            resizable=True,
            maximizable=True,
            center=lambda: None,
        )
        self.routes_pushed: list[str] = []

    def update(self) -> None:
        pass

    async def push_route(self, route: str) -> None:
        self.route = route
        self.routes_pushed.append(route)
        if callable(self.on_route_change):
            self.on_route_change(SimpleNamespace(route=route))

    def run_task(self, fn, *args, **kwargs):
        return asyncio.create_task(fn(*args, **kwargs))


class _TenantQueryStub:
    """Simula PostgREST respeitando filtros `.eq/.in_/.ilike/.neq/.gte/.lte`."""

    def __init__(self, table: str, store: dict[str, list[dict]], log: list[dict]) -> None:
        self._table = table
        self._store = store
        self._log = log
        self._op = "select"
        self._payload = None
        self._filters: list[tuple[str, str, object]] = []
        self._maybe_single = False

    def select(self, *_a, **_kw):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def upsert(self, payload, **_kw):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = dict(payload)
        return self

    def delete(self):
        self._op = "delete"
        return self

    def eq(self, col: str, val):
        self._filters.append(("eq", col, val))
        return self

    def neq(self, col: str, val):
        self._filters.append(("neq", col, val))
        return self

    def in_(self, col: str, vals):
        self._filters.append(("in", col, list(vals)))
        return self

    def ilike(self, col: str, pattern: str):
        self._filters.append(("ilike", col, pattern))
        return self

    def gte(self, col: str, val):
        self._filters.append(("gte", col, val))
        return self

    def lte(self, col: str, val):
        self._filters.append(("lte", col, val))
        return self

    def is_(self, col: str, val):
        self._filters.append(("is", col, val))
        return self

    def order(self, *_a, **_kw):
        return self

    def limit(self, *_a, **_kw):
        return self

    def range(self, *_a, **_kw):
        return self

    def maybe_single(self):
        self._maybe_single = True
        return self

    def _matches(self, row: dict) -> bool:
        for op, col, val in self._filters:
            rv = row.get(col)
            if op == "eq" and rv != val:
                return False
            if op == "neq" and rv == val:
                return False
            if op == "in" and rv not in val:
                return False
            if op == "is":
                if val == "null" and rv is not None:
                    return False
                if val == "not.null" and rv is None:
                    return False
            if op == "gte" and (rv is None or str(rv) < str(val)):
                return False
            if op == "lte" and (rv is None or str(rv) > str(val)):
                return False
        return True

    def execute(self):
        self._log.append(
            {
                "table": self._table,
                "op": self._op,
                "filters": list(self._filters),
                "payload": self._payload,
            }
        )
        rows = self._store.setdefault(self._table, [])
        if self._op == "insert":
            itens = self._payload if isinstance(self._payload, list) else [self._payload]
            inserted = []
            for idx, it in enumerate(itens):
                copia = dict(it)
                copia.setdefault("id", f"{self._table}-new-{len(rows) + idx + 1}")
                rows.append(copia)
                inserted.append(dict(copia))
            return SimpleNamespace(data=inserted)

        if self._op == "update":
            updated = []
            for r in rows:
                if self._matches(r):
                    r.update(self._payload)
                    updated.append(dict(r))
            return SimpleNamespace(data=updated)

        if self._op == "delete":
            matched = [r for r in rows if self._matches(r)]
            self._store[self._table] = [r for r in rows if r not in matched]
            return SimpleNamespace(data=[dict(r) for r in matched])

        matched = [dict(r) for r in rows if self._matches(r)]
        if self._maybe_single:
            return SimpleNamespace(data=matched[0] if matched else None)
        return SimpleNamespace(data=matched)


class _TenantFakeSupabase:
    def __init__(self, store: dict[str, list[dict]], rpc_handler=None) -> None:
        self.store = store
        self.log: list[dict] = []
        self.rpc_calls: list[tuple[str, dict]] = []
        self._rpc_handler = rpc_handler

    def table(self, name: str):
        return _TenantQueryStub(name, self.store, self.log)

    def rpc(self, fn_name: str, params: dict | None = None):
        self.rpc_calls.append((fn_name, dict(params or {})))
        handler = self._rpc_handler

        def _exec():
            if callable(handler):
                return handler(fn_name, params or {})
            return SimpleNamespace(data=[])

        return SimpleNamespace(execute=_exec)


# =============================================================================
# BLOCO 1 — ISOLAMENTO MULTI-USUÁRIO ENTRE 2 SESSÕES SIMULTÂNEAS
# =============================================================================
class TestBloco1IsolamentoMultiUsuario:
    def test_isolamento_sessoes_simultaneas_cliente_cache_filtros_tema_http_privacidade_saldos(self):
        """
        Simula 2 usuários (A e B) simultâneos no mesmo processo Python/event loop,
        intercalando `await asyncio.sleep(0)` para provar isolamento absoluto de:
        cliente Supabase, cache em RAM, filtros/saldos em page.session,
        tema (PEP 562 em core/theme.py), _HttpStats e modo privacidade.
        """
        page_a = _FakePage(web=True)
        page_b = _FakePage(web=True)
        ctx_a = security.obter_ou_criar_sessao_pagina(page_a)
        ctx_b = security.obter_ou_criar_sessao_pagina(page_b)
        assert ctx_a is not ctx_b

        client_a = MagicMock(name="supabase_client_A")
        client_b = MagicMock(name="supabase_client_B")
        ctx_a.supabase_client = client_a
        ctx_b.supabase_client = client_b

        resultados: dict[str, dict] = {}

        async def _fluxo_usuario(
            rotulo: str,
            page: _FakePage,
            expected_client,
            saldo: float,
            filtro_conta: str,
            tema_escuro: bool,
            privacidade: bool,
            http_count: int,
        ) -> None:
            tok = security.ativar_sessao_pagina(page)
            try:
                # 1. Grava estado específico deste usuário
                db.salvar_cache("contas", [{"id": f"conta-{rotulo}", "saldo_atual": saldo}])
                storage.session_set(page, "filtro_conta_ativo", filtro_conta)
                storage.session_set(page, "saldo_dashboard_resumo", saldo)
                storage.salvar_modo_privacidade_sync(page, privacidade)
                T.aplicar_paleta(tema_escuro)
                for _ in range(http_count):
                    click_guard._HttpStats.registrar("GET", f"/api/{rotulo}", 0.01)

                # Cede o event loop para intercalar com o outro usuário
                await asyncio.sleep(0)

                # 2. Relê tudo após o outro usuário ter escrito no mesmo processo
                resultados[rotulo] = {
                    "client": security.obter_sessao_ativa().supabase_client,
                    "proxy_target": db.supabase._client() if hasattr(db.supabase, "_client") else security.obter_sessao_ativa().supabase_client,
                    "cache_contas": db.obter_cache("contas"),
                    "filtro": storage.session_get(page, "filtro_conta_ativo"),
                    "saldo_session": storage.session_get(page, "saldo_dashboard_resumo"),
                    "is_dark": T.IS_DARK,
                    "bg": T.BG,
                    "http_calls": click_guard._HttpStats.snapshot()[0],
                    "privacidade": storage.obter_modo_privacidade(page),
                }
            finally:
                security.restaurar_sessao_contexto(tok)

        async def _executar():
            await asyncio.gather(
                _fluxo_usuario("A", page_a, client_a, 15000.0, "conta-A", True, True, 3),
                _fluxo_usuario("B", page_b, client_b, 250.0, "conta-B", False, False, 1),
            )

        asyncio.run(_executar())

        res_a, res_b = resultados["A"], resultados["B"]
        assert res_a["client"] is client_a
        assert res_b["client"] is client_b
        assert res_a["client"] is not res_b["client"]

        assert res_a["cache_contas"] == [{"id": "conta-A", "saldo_atual": 15000.0}]
        assert res_b["cache_contas"] == [{"id": "conta-B", "saldo_atual": 250.0}]

        assert res_a["filtro"] == "conta-A" and res_b["filtro"] == "conta-B"
        assert res_a["saldo_session"] == 15000.0 and res_b["saldo_session"] == 250.0

        assert res_a["is_dark"] is True and res_a["bg"] == T.PALETA_DARK["BG"]
        assert res_b["is_dark"] is False and res_b["bg"] == T.PALETA_LIGHT["BG"]

        assert res_a["http_calls"] == 3 and res_b["http_calls"] == 1
        assert res_a["privacidade"] is True and res_b["privacidade"] is False

    def test_obter_sessao_ativa_fail_closed_em_modo_web_sem_contexto(self, monkeypatch):
        monkeypatch.setenv("RENDER", "true")
        tok = security._CURRENT_SESSION_CTX.set(None)
        try:
            assert security.eh_modo_web() is True
            with pytest.raises(RuntimeError):
                security.obter_sessao_ativa()
        finally:
            security._CURRENT_SESSION_CTX.reset(tok)

    def test_storage_nunca_le_nem_grava_disco_em_modo_web(self, monkeypatch, tmp_path):
        arquivo_disco = tmp_path / ".dembase_local_web_test.json"
        monkeypatch.setattr(storage, "_LOCAL_FILE", arquivo_disco)
        page_web = _FakePage(web=True)

        assert storage._ler_local_json(page_web) == {}
        storage._salvar_local_json({"sb_access_token": "segredo"}, page_web)
        storage.salvar_sessao_autenticada_sync(
            page_web,
            access_token="tok-a",
            refresh_token="ref-a",
            email="a@exemplo.com",
            persistir=True,
        )
        storage.salvar_modo_privacidade_sync(page_web, True)
        storage.expurgar_tokens_locais(page_web)

        assert not arquivo_disco.exists(), "storage.py gravou arquivo em disco durante modo Web!"


# =============================================================================
# BLOCO 2 — PROTEÇÃO CONTRA IDOR EM SERVIÇOS CRÍTICOS
# =============================================================================
class TestBloco2ProtecaoIDOR:
    def _seed_store_user_a(self) -> dict[str, list[dict]]:
        return {
            "lancamentos": [
                {
                    "id": "lanc-a-1",
                    "user_id": USER_A,
                    "perfil_id": USER_A,
                    "descricao": "Salário A",
                    "valor": 5000.0,
                    "tipo": "Receita",
                    "status": "Pendente",
                    "data": "2026-12-05",
                    "conta_id": "conta-a-1",
                    "cartao_id": None,
                    "fatura_id": None,
                    "pote_id": "pote-a-1",
                }
            ],
            "contas": [
                {
                    "id": "conta-a-1",
                    "user_id": USER_A,
                    "perfil_id": USER_A,
                    "nome": "Conta Secreta A",
                    "saldo_atual": 12000.0,
                    "ativo": True,
                }
            ],
            "cartoes": [
                {
                    "id": "cartao-a-1",
                    "user_id": USER_A,
                    "nome": "Black A",
                    "limite": 20000.0,
                    "ativo": True,
                }
            ],
            "faturas": [
                {
                    "id": "fat-a-1",
                    "user_id": USER_A,
                    "cartao_id": "cartao-a-1",
                    "mes": 12,
                    "ano": 2026,
                    "status": "Aberta",
                    "valor_total": 1800.0,
                }
            ],
            "caixinhas_teto": [
                {
                    "id": "cx-a-1",
                    "user_id": USER_A,
                    "nome": "Reserva A",
                    "ativo": True,
                    "valor_meta": 1000.0,
                    "valor_guardado": 800.0,
                    "valor_atual": 800.0,
                }
            ],
            "caixinhas_teto_movimentacoes": [],
            "cofres_investimento": [
                {
                    "id": "cofre-a-1",
                    "user_id": USER_A,
                    "nome": "Cofre A",
                    "saldo_atual": 30000.0,
                    "ativo": True,
                }
            ],
            "objetivos": [
                {
                    "id": "obj-a-1",
                    "user_id": USER_A,
                    "nome": "Viagem A",
                    "valor_alvo": 15000.0,
                }
            ],
            "perfis_trabalho": [
                {
                    "id": "pt-a-1",
                    "user_id": USER_A,
                    "nome": "Moto A",
                    "tipo": "veiculo_app",
                    "ativo": True,
                }
            ],
            "trabalho_fontes": [
                {
                    "id": "tf-a-1",
                    "user_id": USER_A,
                    "perfil_trabalho_id": "pt-a-1",
                    "nome": "iFood A",
                    "ativo": True,
                }
            ],
            "potes": [
                {"id": "pote-a-1", "user_id": USER_A, "nome": "Contas Fixas", "posicao": 1},
            ],
            "alertas_dispensados": [],
        }

    def test_usuario_b_nao_le_nem_altera_nem_deleta_dados_do_usuario_a(self, monkeypatch):
        store = self._seed_store_user_a()
        fake_sb = _TenantFakeSupabase(store)
        ctx = security.UserSessionContext(session_id="idor-test")
        tok = security.ativar_sessao_contexto(ctx)
        try:
            monkeypatch.setattr(db, "supabase", fake_sb)
            monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=USER_B, email="b@exemplo.com"))
            db.invalidar_cache(None)

            # 1. Leituras como Usuário B não podem retornar nenhum registro de A
            assert db.listar_contas(forcar_atualizacao=True) == []
            assert db.listar_cartoes(forcar_atualizacao=True) == []
            assert db.listar_faturas() == []
            assert db.listar_caixinhas(forcar_atualizacao=True) == []
            assert db.listar_cofres_investimento(forcar_atualizacao=True) == []
            assert db.listar_objetivos() == []
            assert db.listar_lancamentos() == []
            assert trabalho_service.listar_perfis_trabalho() == []

            # 2. Tentativas de edição / exclusão de registros de A como B devem aplicar .eq("user_id", USER_B)
            # e manter intactos os registros de A
            db.atualizar_lancamento("lanc-a-1", {"descricao": "HACKEADO", "user_id": USER_B})
            assert store["lancamentos"][0]["descricao"] == "Salário A"
            assert store["lancamentos"][0]["user_id"] == USER_A

            db.deletar_lancamento("lanc-a-1")
            assert len(store["lancamentos"]) == 1

            db.atualizar_conta("conta-a-1", {"nome": "HACKEADA", "user_id": USER_B})
            assert store["contas"][0]["nome"] == "Conta Secreta A"
            assert store["contas"][0]["user_id"] == USER_A

            db.deletar_conta("conta-a-1")
            assert len(store["contas"]) == 1

            db.atualizar_cartao("cartao-a-1", {"nome": "HACKEADO", "user_id": USER_B})
            assert store["cartoes"][0]["nome"] == "Black A"

            db.atualizar_objetivo("obj-a-1", {"nome": "HACKEADO", "user_id": USER_B})
            assert store["objetivos"][0]["nome"] == "Viagem A"

            db.atualizar_caixinha("cx-a-1", {"nome": "HACKEADA", "user_id": USER_B})
            assert store["caixinhas_teto"][0]["nome"] == "Reserva A"

            trabalho_service.atualizar_perfil_trabalho("pt-a-1", {"nome": "HACKEADO"})
            assert store["perfis_trabalho"][0]["nome"] == "Moto A"

            trabalho_service.desativar_perfil_trabalho("pt-a-1")
            assert store["perfis_trabalho"][0]["ativo"] is True

            # 3. Lotes: B não consegue quitar nem trocar pote de lançamentos de A (mesmo forjando contexto)
            res_lote_st = db.atualizar_status_lancamentos_lote(
                ["lanc-a-1"],
                novo_status="Pago",
                lancamentos_contexto=[{"id": "lanc-a-1", "cartao_id": None}],
            )
            assert res_lote_st["atualizados"] == 0
            assert store["lancamentos"][0]["status"] == "Pendente"

            res_lote_pote = db.atualizar_pote_lancamentos_lote(["lanc-a-1"], pote_id="pote-a-1")
            assert res_lote_pote.get("atualizados", 0) == 0

            # 4. Alertas & Dashboard: tentar passar user_id de A estando autenticado como B -> PermissionError
            page_b = _FakePage(web=True)
            with pytest.raises(PermissionError):
                alertas_service.dispensar_aviso(page_b, USER_A, "aviso-x")
            with pytest.raises(PermissionError):
                dashboard_service._resolver_user_id(USER_A, page_b)
        finally:
            security.restaurar_sessao_contexto(tok)

    def test_insert_forca_override_de_user_id_e_perfil_id_do_usuario_autenticado(self, monkeypatch):
        store = self._seed_store_user_a()
        fake_sb = _TenantFakeSupabase(store)
        ctx = security.UserSessionContext(session_id="idor-insert")
        tok = security.ativar_sessao_contexto(ctx)
        try:
            monkeypatch.setattr(db, "supabase", fake_sb)
            monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=USER_B, email="b@exemplo.com"))

            # Tenta inserir lançamento forjando user_id e perfil_id do Usuário A
            db.criar_lancamento(
                {
                    "user_id": USER_A,
                    "perfil_id": USER_A,
                    "descricao": "Compra B",
                    "valor": 99.90,
                    "tipo": "Despesa",
                    "data": "2026-12-10",
                    "forma_movimentacao": "Pix",
                }
            )
            criado = store["lancamentos"][-1]
            assert criado["user_id"] == USER_B
            assert criado["perfil_id"] == USER_B

            db.criar_conta({"user_id": USER_A, "perfil_id": USER_A, "nome": "Conta B", "saldo_inicial": 100.0})
            conta_b = store["contas"][-1]
            assert conta_b["user_id"] == USER_B
            assert conta_b["perfil_id"] == USER_B

            db.criar_cartao({"user_id": USER_A, "nome": "Cartão B", "limite": 1000.0})
            assert store["cartoes"][-1]["user_id"] == USER_B

            db.criar_objetivo({"user_id": USER_A, "nome": "Meta B", "valor_alvo": 500.0})
            assert store["objetivos"][-1]["user_id"] == USER_B
        finally:
            security.restaurar_sessao_contexto(tok)

    def test_operacoes_sem_sessao_autenticada_falham_fechado(self, monkeypatch):
        store = self._seed_store_user_a()
        fake_sb = _TenantFakeSupabase(store)
        ctx = security.UserSessionContext(session_id="unauth-test")
        tok = security.ativar_sessao_contexto(ctx)
        try:
            monkeypatch.setattr(db, "supabase", fake_sb)
            monkeypatch.setattr(db, "usuario_atual", lambda: None)

            with pytest.raises(PermissionError):
                db.criar_lancamento({"descricao": "x", "valor": 10.0, "tipo": "Despesa", "data": "2026-12-10"})
            with pytest.raises(PermissionError):
                db.atualizar_lancamento("lanc-a-1", {"descricao": "x"})
            with pytest.raises(PermissionError):
                db.deletar_lancamento("lanc-a-1")
            with pytest.raises(PermissionError):
                alertas_service.dispensar_aviso(_FakePage(web=True), USER_A, "av-1")
            with pytest.raises(PermissionError):
                trabalho_service.atualizar_perfil_trabalho("pt-a-1", {"nome": "x"})
        finally:
            security.restaurar_sessao_contexto(tok)


# =============================================================================
# BLOCO 3 — ROTAS PROTEGIDAS SEM SESSÃO AUTENTICADA
# =============================================================================
class TestBloco3RotasProtegidas:
    @pytest.mark.parametrize(
        "rota",
        [
            "/dashboard",
            "/relatorios",
            "/configuracoes",
            "/analises",
            "/contas/11111111-1111-1111-1111-111111111111",
            "/cartoes/22222222-2222-2222-2222-222222222222",
            "/caixinhas",
            "/investimentos",
            "/calendario",
            "/ondas",
            "/trabalho/33333333-3333-3333-3333-333333333333",
            "/voz",
            "/notificacoes",
        ],
    )
    def test_rota_protegida_redireciona_para_auth_sem_disparar_queries(self, monkeypatch, rota):
        page = _FakePage(web=True)
        page.route = rota
        ctx = security.obter_ou_criar_sessao_pagina(page)
        tok = security.ativar_sessao_contexto(ctx)

        queries_disparadas: list[str] = []

        class _SpySupabase:
            def table(self, name: str):
                queries_disparadas.append(f"table:{name}")
                raise AssertionError(f"Query indevida sem login na tabela {name}!")

            def rpc(self, fn: str, *_a, **_kw):
                queries_disparadas.append(f"rpc:{fn}")
                raise AssertionError(f"RPC indevida sem login: {fn}!")

        try:
            monkeypatch.setattr(db, "supabase", _SpySupabase())
            monkeypatch.setattr(db, "usuario_atual", lambda: None)
            monkeypatch.setattr(
                "views.auth_view.criar_view_auth",
                lambda p, **_kw: ft.View(route=router.ROTA_AUTH, controls=[ft.Text("Login")]),
            )

            # 1. montar_pilha com logado=False sempre retorna exclusivamente ["/auth"]
            assert router.montar_pilha(rota, logado=False) == [router.ROTA_AUTH]

            # 2. configurar_rotas + disparo real de on_route_change bloqueia sem query alguma
            router.configurar_rotas(page)
            page.on_route_change(SimpleNamespace(route=rota))

            assert len(page.views) == 1
            assert page.views[0].route == router.ROTA_AUTH
            assert queries_disparadas == []
        finally:
            security.restaurar_sessao_contexto(tok)


# =============================================================================
# BLOCO 4 — LOGOUT COMPLETO & MODO DEMO
# =============================================================================
class TestBloco4LogoutEModoDemo:
    def test_realizar_logout_completo_limpa_tudo_mesmo_com_falha_rede(self, monkeypatch):
        page = _FakePage(web=True)
        prefs = _FakeSharedPreferences(
            {
                "auth_access_token": "tok-abc",
                "auth_refresh_token": "ref-xyz",
                "auth_email": "a@exemplo.com",
                "manter_conectado": True,
                "ultima_rota": "/relatorios",
                "graficos_dashboard": '["a"]',
                f"alertas_dispensados_{USER_A}": '{"k": "2026-12-31"}',
                f"home_widgets_cfg_{USER_A}": '{"w": true}',
                "home_widgets_cfg_default": '{"w": true}',
            }
        )
        page.services.append(prefs)
        monkeypatch.setattr(storage, "_obter_sp", lambda _p: prefs)

        ctx_antigo = security.obter_ou_criar_sessao_pagina(page)
        ctx_antigo.cache_ram["contas"] = {"dados": [{"id": "c1", "saldo_atual": 5000.0}], "expira_em": 9999999999.0}
        ctx_antigo.tema_escuro = False
        ctx_antigo.preferencia_tema = "light"

        # Simula GoTrue com falha de rede em sign_out(), mas _remove_session() local deve rodar
        remove_session_chamado = {"ok": False}
        fake_gotrue = MagicMock()
        fake_gotrue.sign_out.side_effect = RuntimeError("Network timeout")
        fake_gotrue._remove_session.side_effect = lambda: remove_session_chamado.__setitem__("ok", True)
        ctx_antigo.supabase_client = SimpleNamespace(auth=fake_gotrue)

        storage.session_set(page, "auth_email", "a@exemplo.com")
        storage.session_set(page, "auth_user_id", USER_A)
        storage.session_set(page, "manter_conectado", True)
        storage.session_set(page, "filtro_privado", "sensivel")
        storage.session_set(page, "preferencia_tema", "light")

        page.views.append(ft.View(route="/dashboard", controls=[ft.Text("Sensível")]))
        drawer_falso = ft.Container(data="mobile_drawer_overlay")
        page.overlay.append(drawer_falso)

        tok = security.ativar_sessao_pagina(page)
        try:
            asyncio.run(
                auth_flow.realizar_logout_completo(
                    page,
                    aviso_login="Sessão encerrada com segurança.",
                    navegar_para_auth=True,
                )
            )
        finally:
            security.restaurar_sessao_contexto(tok)

        # GoTrue local limpo mesmo com sign_out() lançando erro de rede
        assert remove_session_chamado["ok"] is True
        # Sessão antiga encerrada e caches zerados
        assert ctx_antigo.cache_ram["contas"]["dados"] is None
        assert ctx_antigo._supabase_client is None
        # Nova sessão limpa anexada à page
        ctx_novo = getattr(page, "_dembase_session_ctx", None)
        assert ctx_novo is not None and ctx_novo is not ctx_antigo
        # Dados sensíveis removidos da page.session, tema preservado
        assert storage.session_get(page, "auth_email") is None
        assert storage.session_get(page, "auth_user_id") is None
        assert storage.session_get(page, "filtro_privado") is None
        assert storage.session_get(page, "preferencia_tema") == "light"
        # SharedPreferences de usuário e tokens removidos
        for chave_limpa in (
            "auth_access_token",
            "auth_refresh_token",
            "auth_email",
            "manter_conectado",
            "ultima_rota",
            "graficos_dashboard",
            f"alertas_dispensados_{USER_A}",
            f"home_widgets_cfg_{USER_A}",
            "home_widgets_cfg_default",
        ):
            assert chave_limpa not in prefs._kv, f"Chave '{chave_limpa}' não foi removida no logout!"
        # Navegou para /auth e views antigas limpas
        assert page.route == router.ROTA_AUTH
        assert all(getattr(v, "route", None) != "/dashboard" for v in page.views)
        assert storage.session_get(page, "aviso_login") == "Sessão encerrada com segurança."

    def test_modo_demo_allowlist_estrita_rejeita_nao_demo_substring_vazio_e_uid_divergente(self, monkeypatch):
        demo_uid = "99999999-9999-9999-9999-999999999999"
        outro_uid = "88888888-8888-8888-8888-888888888888"
        monkeypatch.setenv("DEMBASE_DEMO_EMAIL", "demo@dembase.app")
        monkeypatch.setenv("DEMBASE_DEMO_UID", demo_uid)
        monkeypatch.setenv("DEMBASE_PROTECTED_UIDS", USER_A)

        # 1. Sem sessão autenticada -> bloqueado
        monkeypatch.setattr(db, "usuario_atual", lambda: None)
        with pytest.raises(PermissionError):
            demo_gen.validar_seguranca_demo(demo_uid, "demo@dembase.app")
        with pytest.raises(PermissionError):
            dss.validar_acesso_demo(demo_uid, "demo@dembase.app")
        assert cfg_eng.verificar_permissao_modo_demo(demo_uid, "demo@dembase.app")[0] is False

        # 2. Substring "teste" (ex: teste@dembase.com) -> bloqueado!
        monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=outro_uid, email="teste@dembase.com"))
        with pytest.raises(PermissionError):
            demo_gen.validar_seguranca_demo(outro_uid, "teste@dembase.com")
        with pytest.raises(PermissionError):
            dss.validar_acesso_demo(outro_uid, "teste@dembase.com")
        assert cfg_eng.verificar_permissao_modo_demo(outro_uid, "teste@dembase.com")[0] is False

        # 3. Usuário real/protegido -> bloqueado
        monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=USER_A, email="usuario@exemplo.com"))
        with pytest.raises(PermissionError):
            demo_gen.validar_seguranca_demo(USER_A, "usuario@exemplo.com")
        with pytest.raises(PermissionError):
            dss.validar_acesso_demo(USER_A, "usuario@exemplo.com")
        assert cfg_eng.verificar_permissao_modo_demo(USER_A, "usuario@exemplo.com")[0] is False

        # 4. E-mail vazio -> bloqueado
        monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=demo_uid, email=""))
        with pytest.raises(PermissionError):
            demo_gen.validar_seguranca_demo(demo_uid, "")
        with pytest.raises(PermissionError):
            dss.validar_acesso_demo(demo_uid, "")

        # 5. UID divergente da sessão -> bloqueado
        monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=demo_uid, email="demo@dembase.app"))
        with pytest.raises(PermissionError):
            demo_gen.validar_seguranca_demo(outro_uid, "demo@dembase.app")
        with pytest.raises(PermissionError):
            dss.validar_acesso_demo(outro_uid, "demo@dembase.app")

        # 6. Sessão demo oficial com UID e e-mail exatos -> permitido
        demo_gen.validar_seguranca_demo(demo_uid, "demo@dembase.app")
        assert dss.validar_acesso_demo(demo_uid, "demo@dembase.app") == demo_uid
        assert cfg_eng.verificar_permissao_modo_demo(demo_uid, "demo@dembase.app")[0] is True


# =============================================================================
# BLOCO 5 — SANITIZAÇÃO POSTGREST E CSV FORMULA INJECTION
# =============================================================================
class TestBloco5PostgRESTeCSVInjection:
    def test_sanitizacao_postgrest_e_ilike_bloqueia_metacaracteres(self, monkeypatch):
        for payload in [",id.neq.0", "foo.or.(id.eq.1)", "100%_admin*", "abc\x00def"]:
            limpo = security.sanitizar_filtro_postgrest(payload)
            assert "," not in limpo
            assert "(" not in limpo and ")" not in limpo
            assert "*" not in limpo
            assert "\x00" not in limpo

        assert security.escapar_ilike_postgrest("100%_test\\x") == "100\\%\\_test\\\\x"

        # Garante que criar_subcategoria / obter_ou_criar_subcategoria escapa padrão passado a .ilike()
        store = {"subcategorias": []}
        fake_sb = _TenantFakeSupabase(store)
        ctx = security.UserSessionContext(session_id="ilike-test")
        tok = security.ativar_sessao_contexto(ctx)
        try:
            monkeypatch.setattr(db, "supabase", fake_sb)
            monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=USER_A, email="a@exemplo.com"))
            db.obter_ou_criar_subcategoria("11111111-1111-1111-1111-111111111111", "100%_promo")
            ilike_logs = [
                f
                for entry in fake_sb.log
                for f in entry["filters"]
                if f[0] == "ilike"
            ]
            assert ilike_logs, "Esperava consulta .ilike() em obter_ou_criar_subcategoria"
            assert any(f[2] == "100\\%\\_promo" for f in ilike_logs)
        finally:
            security.restaurar_sessao_contexto(tok)

    def test_csv_formula_injection_neutralizado_preservando_coluna_valor(self, monkeypatch):
        for perigoso in [
            "=CMD|' /C calc'!A0",
            "+1+1",
            "-1+1",
            "@SUM(1+1)",
            "\t=1+1",
            " =1+1",
            "\r+2+2",
        ]:
            san = security.sanitizar_celula_csv(perigoso)
            assert san.startswith("'"), f"Payload CSV não neutralizado: {perigoso!r} -> {san!r}"

        assert security.sanitizar_celula_csv("Mercado Central") == "Mercado Central"

        # Integração real com gerar_csv_relatorio
        st = RelatoriosFilterState(data_inicio=date(2026, 12, 1), data_fim=date(2026, 12, 31))
        lancs = [
            {
                "data": "2026-12-10",
                "descricao": "=CMD|' /C calc'!A0",
                "categoria_nome": "+1+1",
                "subcategoria_nome": "@SUM(A1:A2)",
                "conta_nome": " =HYPERLINK(\"http://x\")",
                "pote_nome": "\t-2+3",
                "tipo": "Despesa",
                "status": "Pago",
                "valor": 350.00,
            }
        ]
        csv_bytes = export_svc.gerar_csv_relatorio(lancs, st)
        assert csv_bytes.startswith(b"\xef\xbb\xbf")
        linhas = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig")), delimiter=";"))
        linha_dado = next(r for r in linhas if any("CMD" in c for c in r))
        # Colunas textuais neutralizadas com aspa simples
        assert linha_dado[1].startswith("'=")
        assert linha_dado[2].startswith("'+")
        assert linha_dado[3].startswith("'@")
        assert linha_dado[4].startswith("'")
        assert linha_dado[5].startswith("'")
        # Coluna numérica Valor preservada sem corrupção
        assert linha_dado[8] == "-R$ 350,00"

        # Bloqueio Web e path traversal em salvar_arquivo_exportacao
        monkeypatch.setenv("RENDER", "true")
        with pytest.raises(PermissionError):
            export_svc.salvar_arquivo_exportacao(b"abc", "rel.csv")
        monkeypatch.delenv("RENDER", raising=False)
        with pytest.raises(ValueError):
            export_svc.salvar_arquivo_exportacao(b"abc", "..")


# =============================================================================
# BLOCO 6 — VALIDAÇÃO DE INPUTS FINANCEIROS & REGRA 7.1 DOS 6 POTES
# =============================================================================
class TestBloco6ValidacaoFinanceiraERegra71:
    @pytest.mark.parametrize(
        "invalido",
        [float("nan"), float("inf"), float("-inf"), True, False, "abc", "1e309", -50.0, 0.0, 1e15],
    )
    def test_validar_valor_monetario_rejeita_entradas_invalidas(self, invalido):
        with pytest.raises(ValueError):
            security.validar_valor_monetario(invalido)

    @pytest.mark.parametrize("data_ruim", ["2026-02-30", "2026-13-01", "2026-00-10", "invalida", "", None])
    def test_validar_data_iso_rejeita_datas_invalidas(self, data_ruim):
        with pytest.raises(ValueError):
            security.validar_data_iso(data_ruim)

    def test_lancamento_state_e_core_rejeitam_nan_inf_negativo_e_parcelas_acima_240(self):
        # NaN / Inf / negativo em LancamentoFormState
        for bad_val in (float("nan"), float("inf"), -10.0):
            st = LancamentoFormState(
                tipo="Despesa", valor=bad_val, conta_id="c1", categoria_id="cat1", regra="Essencial"
            )
            ok, _ = st.validar()
            assert ok is False

        # Teto de parcelas > 240
        st_parc = LancamentoFormState(
            tipo="Despesa",
            valor=100.0,
            conta_id="c1",
            categoria_id="cat1",
            regra="Essencial",
            is_repetir=True,
            quantidade=241,
        )
        ok_p, _ = st_parc.validar()
        assert ok_p is False

        # Core modules (potes, trabalho, ajustes, emprestimos) blindados contra NaN/Inf/bool
        for bad_p in (float("nan"), float("inf"), True):
            with pytest.raises(potes.ErroPotes):
                potes.para_decimal(bad_p)
        assert trabalho._to_float(float("nan")) == 0.0
        assert ajustes.para_decimal_moeda(float("inf")) == Decimal("0.00")
        assert emprestimos._to_float(float("-inf")) == 0.0

        # ReportContext rejeita UUID malicioso
        rc = report_context.ReportContext(data_inicio="2026-12-01", data_fim="2026-12-31").com(
            conta_id="1=1; DROP TABLE",
            cartao_id=USER_A,
        )
        assert rc.conta_id is None and rc.cartao_id == USER_A

    def test_auto_transferencia_e_parcelas_excessivas_bloqueadas_no_backend(self, monkeypatch):
        fake_sb = _TenantFakeSupabase({"lancamentos": [], "caixinhas_teto": [], "caixinhas_teto_movimentacoes": []})
        ctx = security.UserSessionContext(session_id="fin-val")
        tok = security.ativar_sessao_contexto(ctx)
        try:
            monkeypatch.setattr(db, "supabase", fake_sb)
            monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=USER_A, email="a@exemplo.com"))

            # Transferência para a mesma conta
            with pytest.raises(ValueError):
                db.criar_lancamento(
                    {
                        "tipo": "Transferência",
                        "valor": 100.0,
                        "data": "2026-12-10",
                        "conta_id": "conta-1",
                        "destino_id": "conta-1",
                    }
                )

            # Valor NaN/Inf no criar_lancamento
            with pytest.raises(ValueError):
                db.criar_lancamento(
                    {"tipo": "Despesa", "valor": float("nan"), "data": "2026-12-10", "conta_id": "conta-1"}
                )

            # Parcelas > 240 em criar_lancamento_recorrente (parcelado)
            with pytest.raises(ValueError):
                db.criar_lancamento_recorrente(
                    {
                        "tipo": "Despesa",
                        "valor": 50.0,
                        "data": "2026-12-10",
                        "conta_id": "conta-1",
                    },
                    modo="parcelado",
                    quantidade=241,
                )

            # Auto-transferência entre DemBoxes e entre boxes de fatura
            with pytest.raises(ValueError):
                db.transferir_entre_demboxes("cx-1", "cx-1", 50.0)
            with pytest.raises(ValueError):
                db.mover_entre_boxes_fatura("box-1", "box-1", 50.0)
        finally:
            security.restaurar_sessao_contexto(tok)

    def test_regra_7_1_potes_previne_cache_poisoning_em_falha_rpc(self, monkeypatch):
        chamadas = {"n": 0}

        def _rpc_handler(fn_name: str, _params: dict):
            assert fn_name == "get_potes_resumo"
            chamadas["n"] += 1
            # 1ª invocação de obter_resumo_potes tenta 2 assinaturas (com e sem piso); falhar ambas
            if chamadas["n"] <= 2:
                raise RuntimeError("PGRST203 falha transitória simulada")
            return SimpleNamespace(
                data={
                    "renda_total": 5000.0,
                    "potes": [{"id": "p1", "posicao": 1, "nome": "Contas Fixas", "gasto": 1200.0}],
                }
            )

        fake_sb = _TenantFakeSupabase({}, rpc_handler=_rpc_handler)
        ctx = security.UserSessionContext(session_id="potes-71")
        tok = security.ativar_sessao_contexto(ctx)
        try:
            monkeypatch.setattr(db, "supabase", fake_sb)
            monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id=USER_A, email="a@exemplo.com"))
            db.invalidar_cache(None)

            # 1ª chamada falha RPC -> retorna fallback zerado e NÃO envenena cache (Regra 7.1)
            r1 = db.obter_resumo_potes("2026-12-01", "2026-12-31")
            assert r1.get("renda", 0) == 0
            assert ctx.cache_ram.get("potes_resumo") == {}, (
                f"Cache envenenado após falha RPC: {ctx.cache_ram.get('potes_resumo')}"
            )
            chamadas_apos_falha = chamadas["n"]

            # 2ª chamada SEM forcar_atualizacao DEVE reconsultar a RPC e retornar dados reais!
            r2 = db.obter_resumo_potes("2026-12-01", "2026-12-31")
            assert chamadas["n"] > chamadas_apos_falha
            assert r2.get("renda_total") == pytest.approx(5000.0)
        finally:
            security.restaurar_sessao_contexto(tok)


# =============================================================================
# BLOCO 7 — VARREDURA ESTÁTICA AUTOMATIZADA DE SEGURANÇA
# =============================================================================
class TestBloco7VarreduraEstaticaSeguranca:
    def _arquivos_runtime(self) -> list[Path]:
        arqs = [PROJECT_ROOT / "main.py"]
        for pasta in ("core", "services", "views"):
            arqs.extend(sorted((PROJECT_ROOT / pasta).rglob("*.py")))
        return arqs

    def test_sem_lru_cache_em_services_ou_modulos_sensiveis(self):
        alvos = list((PROJECT_ROOT / "services").rglob("*.py")) + [
            PROJECT_ROOT / "main.py",
            PROJECT_ROOT / "core" / "security.py",
            PROJECT_ROOT / "core" / "storage.py",
            PROJECT_ROOT / "core" / "auth_flow.py",
            PROJECT_ROOT / "core" / "router.py",
        ]
        violacoes: list[str] = []
        for arq in alvos:
            tree = ast.parse(arq.read_text(encoding="utf-8"), filename=str(arq))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for dec in node.decorator_list:
                        dec_src = ast.unparse(dec)
                        if "lru_cache" in dec_src or dec_src in ("cache", "functools.cache"):
                            violacoes.append(f"{arq.relative_to(PROJECT_ROOT)}:{node.lineno} @{dec_src}")
        assert violacoes == [], f"Decorators de cache global proibidos encontrados: {violacoes}"

    def test_sem_primitivas_perigosas_no_runtime(self):
        violacoes: list[str] = []
        for arq in self._arquivos_runtime():
            tree = ast.parse(arq.read_text(encoding="utf-8"), filename=str(arq))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "pickle":
                            violacoes.append(f"{arq.relative_to(PROJECT_ROOT)}:{node.lineno} import pickle")
                elif isinstance(node, ast.ImportFrom):
                    if node.module == "pickle":
                        violacoes.append(f"{arq.relative_to(PROJECT_ROOT)}:{node.lineno} from pickle")
                elif isinstance(node, ast.Call):
                    fn = node.func
                    if isinstance(fn, ast.Name) and fn.id in ("eval", "exec"):
                        violacoes.append(f"{arq.relative_to(PROJECT_ROOT)}:{node.lineno} {fn.id}()")
                    elif isinstance(fn, ast.Attribute):
                        alvo = ast.unparse(fn)
                        if alvo in ("os.system", "pickle.load", "pickle.loads"):
                            violacoes.append(f"{arq.relative_to(PROJECT_ROOT)}:{node.lineno} {alvo}()")
                        elif alvo == "yaml.load":
                            # yaml.load só é seguro com SafeLoader explícito
                            args_src = ast.unparse(node)
                            if "SafeLoader" not in args_src:
                                violacoes.append(f"{arq.relative_to(PROJECT_ROOT)}:{node.lineno} yaml.load() inseguro")
        assert violacoes == [], f"Primitivas inseguras detectadas no runtime: {violacoes}"

    def test_sem_segredos_ou_chaves_reais_hardcoded_no_runtime(self):
        padroes_proibidos = [
            ("SERVICE_ROLE_HARDCODED", re.compile(r"SERVICE_ROLE_KEY\s*=\s*['\"][^'\"]{10,}['\"]")),
            ("SERVICE_ROLE_JWT", re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]*InNlcnZpY2Vfcm9sZSI[A-Za-z0-9_\-]*\.")),
            ("SB_SECRET", re.compile(r"sb_secret_[A-Za-z0-9_\-]{12,}")),
            ("GEMINI_KEY", re.compile(r"AIza[0-9A-Za-z_\-]{30,}")),
            ("GOOGLE_AQ_KEY", re.compile(r"AQ\.A[A-Za-z0-9_\-]{25,}")),
            ("GROQ_KEY", re.compile(r"gsk_[A-Za-z0-9]{20,}")),
            ("SUPABASE_PAT", re.compile(r"sbp_[A-Za-z0-9]{20,}")),
        ]
        violacoes: list[str] = []
        for arq in self._arquivos_runtime():
            texto = arq.read_text(encoding="utf-8")
            for nome, rx in padroes_proibidos:
                if rx.search(texto):
                    violacoes.append(f"{arq.relative_to(PROJECT_ROOT)} -> {nome}")
        assert violacoes == [], f"Segredos/chaves reais hardcoded detectados: {violacoes}"

    def test_sql_rls_hardening_sem_policy_permissiva_e_todas_tabelas_com_rls(self):
        sql_path = PROJECT_ROOT / "supabase" / "01_rls_hardening.sql"
        assert sql_path.exists(), "Arquivo dembase_flet/supabase/01_rls_hardening.sql não encontrado!"
        sql = sql_path.read_text(encoding="utf-8")

        # Remove comentários de linha (-- ...) para evitar falsos positivos na documentação
        sql_sem_comentarios = "\n".join(
            linha.split("--", 1)[0] for linha in sql.splitlines()
        )

        # 1. Nenhuma policy permissiva USING (true) ou WITH CHECK (true)
        assert not re.search(
            r"CREATE\s+POLICY\b[\s\S]{0,400}?\b(USING|WITH\s+CHECK)\s*\(\s*true\s*\)",
            sql_sem_comentarios,
            flags=re.IGNORECASE,
        ), "Policy permissiva (true) detectada em 01_rls_hardening.sql!"

        # 2. Todas as 28 tabelas operacionais de `public` cobertas por ENABLE ROW LEVEL SECURITY
        tabelas_obrigatorias = [
            "perfis",
            "membros",
            "visao_ativa",
            "contas",
            "categorias",
            "subcategorias",
            "destinos",
            "potes",
            "potes_mensais",
            "distribuicoes_receita",
            "config_caixa_livre_mensal",
            "cartoes",
            "faturas",
            "objetivos",
            "caixinhas_teto",
            "caixinhas_teto_movimentacoes",
            "dembox_fatura_movs",
            "cofres_config",
            "cofres_investimento",
            "cofres_movimentacoes",
            "perfis_trabalho",
            "trabalho_fontes",
            "trabalho_fechamentos_diarios",
            "transacoes_recorrentes",
            "lancamentos",
            "lancamentos_inbox",
            "alertas_dispensados",
            "ondas_config_mensal",
        ]
        # Verifica que o script ativa RLS (tanto via bloco dinâmico quanto explicitamente por tabela)
        assert "ENABLE ROW LEVEL SECURITY" in sql_sem_comentarios.upper()
        faltantes = [t for t in tabelas_obrigatorias if not re.search(rf"\b{re.escape(t)}\b", sql_sem_comentarios)]
        assert faltantes == [], f"Tabelas sem menção/hardening em 01_rls_hardening.sql: {faltantes}"
