"""
=============================================================================
DemBase v3 — tests/test_security_hardening.py
Suíte Automatizada de Testes de Segurança & Hardening (AppSec).

Cobre:
  1. Bloqueio de cadastro público (UI + Serviço) quando ALLOW_PUBLIC_SIGNUP=False
  2. Proteção de rotas, URL manipulation e Anti-/admin
  3. Isolamento total multi-sessão Web (Supabase Client, Caches RAM, Storage Web)
  4. Anti-IDOR na camada de serviço (user_id override / filtro de dono)
  5. Rate Limiting (Login + /voz IA) e Anti-Prompt Injection / validação de schema
  6. Auditoria estática de código runtime, SQL/RLS, Dockerfile e fly.toml
=============================================================================
"""
from __future__ import annotations

import asyncio
import glob
import os
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import flet as ft
import pytest

from core import router, security, storage, theme
from services import alertas_service, inbox_service, potes_service, supabase_client as db
from services.voice_ai import VoiceAIError, VoiceUserContext, validar_e_normalizar_lote, validar_e_normalizar_rascunho, verificar_cota_voz


ROOT_REPO = Path(__file__).resolve().parents[2]
DEMBASE_DIR = Path(__file__).resolve().parents[1]


class _FakeSessionStore:
    def __init__(self) -> None:
        self._d: dict = {}

    def get(self, key):
        return self._d.get(key)

    def set(self, key, value):
        self._d[key] = value

    def contains_key(self, key):
        return key in self._d

    def remove(self, key):
        self._d.pop(key, None)

    def clear(self):
        self._d.clear()


class _FakePage:
    def __init__(self, *, web: bool = True, route: str = "/", session_id: str = "sess-1", client_ip: str = "10.0.0.1"):
        self.web = web
        self.route = route
        self.width = 1200
        self.height = 800
        self.views: list[ft.View] = []
        self.overlay: list = []
        self.services: list = []
        self.session = SimpleNamespace(id=session_id, store=_FakeSessionStore())
        self.session_id = session_id
        self.client_ip = client_ip
        self.on_route_change = None
        self.on_view_pop = None
        self.on_resize = None
        self.updates = 0

    def update(self):
        self.updates += 1

    def navigate(self, rota: str):
        self.route = rota
        if callable(self.on_route_change):
            self.on_route_change(None)

    def run_task(self, fn, *args, **kwargs):
        return None

    def show_dialog(self, dlg):
        pass

    def pop_dialog(self):
        pass


def _extrair_textos_flet(ctrl) -> list[str]:
    """Percorre recursivamente uma árvore de controles Flet coletando strings visíveis."""
    textos: list[str] = []
    if ctrl is None:
        return textos
    for attr in ("value", "label", "hint_text"):
        v = getattr(ctrl, attr, None)
        if isinstance(v, str) and v.strip():
            textos.append(v.strip())
    content = getattr(ctrl, "content", None)
    if isinstance(content, str) and content.strip():
        textos.append(content.strip())
    elif content is not None and not isinstance(content, (str, int, float, bool)):
        textos.extend(_extrair_textos_flet(content))
    for lista_attr in ("controls", "actions"):
        lista = getattr(ctrl, lista_attr, None)
        if isinstance(lista, list):
            for item in lista:
                textos.extend(_extrair_textos_flet(item))
    return textos


# =============================================================================
# 1. BLOQUEIO TEMPORÁRIO DE CADASTRO PÚBLICO (SIGNUP LOCKOUT)
# =============================================================================
class TestPublicSignupLockout:
    def test_default_feature_flag_is_false(self, monkeypatch):
        monkeypatch.delenv("DEMBASE_ALLOW_PUBLIC_SIGNUP", raising=False)
        assert security.allow_public_signup() is False

        monkeypatch.setenv("DEMBASE_ALLOW_PUBLIC_SIGNUP", "false")
        assert security.allow_public_signup() is False

        monkeypatch.setenv("DEMBASE_ALLOW_PUBLIC_SIGNUP", "true")
        assert security.allow_public_signup() is True

    def test_service_blocks_signup_when_disabled(self, monkeypatch):
        monkeypatch.setenv("DEMBASE_ALLOW_PUBLIC_SIGNUP", "false")
        fake_client = MagicMock()
        ctx = security.criar_sessao_isolada(session_id="signup-test", supabase_client=fake_client)
        tok = security.ativar_sessao_contexto(ctx)
        try:
            with pytest.raises(security.PublicSignupDisabledError, match="Cadastro público desativado temporariamente"):
                db.cadastrar_usuario("novo@exemplo.com", "senha123", "Novo Usuario")
            fake_client.auth.sign_up.assert_not_called()
        finally:
            security.restaurar_sessao_contexto(tok)

    def test_service_allows_private_provisioning_even_when_public_disabled(self, monkeypatch):
        monkeypatch.setenv("DEMBASE_ALLOW_PUBLIC_SIGNUP", "false")
        fake_client = MagicMock()
        fake_client.auth.sign_up.return_value = SimpleNamespace(user=SimpleNamespace(id="u-priv"))
        ctx = security.criar_sessao_isolada(session_id="signup-priv", supabase_client=fake_client)
        tok = security.ativar_sessao_contexto(ctx)
        try:
            resp = db.cadastrar_usuario("dono@exemplo.com", "senha123", "Dono", permitir_privado=True)
            assert resp.user.id == "u-priv"
            fake_client.auth.sign_up.assert_called_once()
        finally:
            security.restaurar_sessao_contexto(tok)

    def test_ui_auth_view_hides_signup_when_disabled(self, monkeypatch):
        monkeypatch.setenv("DEMBASE_ALLOW_PUBLIC_SIGNUP", "false")
        from views.auth_view import criar_view_auth

        page = _FakePage(web=True, route="/auth")
        view = criar_view_auth(page)
        textos = _extrair_textos_flet(view)
        textos_lower = [t.lower() for t in textos]

        assert "entrar" in textos_lower
        assert not any("criar conta" in t for t in textos_lower), f"Botão/link 'Criar conta' vazou na UI: {textos}"
        assert not any("cadastrar" in t for t in textos_lower), f"Botão 'Cadastrar' vazou na UI: {textos}"
        assert not any("não tem uma conta" in t for t in textos_lower)

    def test_ui_auth_view_shows_signup_when_enabled(self, monkeypatch):
        monkeypatch.setenv("DEMBASE_ALLOW_PUBLIC_SIGNUP", "true")
        from views.auth_view import criar_view_auth

        page = _FakePage(web=True, route="/auth")
        view = criar_view_auth(page)
        textos_lower = [t.lower() for t in _extrair_textos_flet(view)]
        assert any("criar conta" in t for t in textos_lower)


# =============================================================================
# 2. PROTEÇÃO DE ROTAS, URL MANIPULATION & ANTI-/admin
# =============================================================================
class TestRouteProtection:
    @pytest.mark.parametrize(
        "rota_ataque",
        [
            "/admin",
            "/admin/users",
            "/ADMIN",
            "/dashboard",
            "/caixinhas",
            "/relatorios",
            "/configuracoes",
            "/voz",
            "/register",
            "/signup",
            "/cadastro",
            "/debug",
            "/../etc/passwd",
            "/rota-inexistente-xyz",
            "/dashboard?admin=true&role=service_role",
        ],
    )
    def test_unauthenticated_routes_redirect_to_auth(self, rota_ataque):
        fake_client = MagicMock()
        fake_client.auth.get_session.return_value = None
        fake_client.auth.get_user.return_value = None

        page = _FakePage(web=True, route=rota_ataque, session_id="anon-sess")
        ctx = security.obter_ou_criar_sessao_pagina(page)
        ctx.supabase_client = fake_client

        router.configurar_rotas(page)
        page.on_route_change(None)

        assert page.route == router.ROTA_AUTH
        assert len(page.views) == 1
        assert page.views[0].route == router.ROTA_AUTH

    def test_admin_and_signup_routes_blocked_even_when_authenticated(self):
        for rota in ("/admin", "/admin/panel", "/register", "/signup", "/debug"):
            assert security.eh_rota_proibida(rota) is True
            defn, match = router.resolver_rota(rota, logado=True)
            assert defn is None
            assert match.path == router.ROTA_DASHBOARD
            assert router.montar_pilha(rota, logado=True) == [router.ROTA_DASHBOARD]


# =============================================================================
# 3. ISOLAMENTO TOTAL MULTI-SESSÃO WEB (USUÁRIO A vs USUÁRIO B)
# =============================================================================
class TestMultiSessionIsolation:
    def test_simultaneous_users_do_not_share_client_or_caches(self):
        client_a = MagicMock()
        client_a.auth.get_session.return_value = SimpleNamespace(
            user=SimpleNamespace(id="user-A", email="a@teste.com"),
            access_token="tok-A",
            refresh_token="ref-A",
        )

        client_b = MagicMock()
        client_b.auth.get_session.return_value = SimpleNamespace(
            user=SimpleNamespace(id="user-B", email="b@teste.com"),
            access_token="tok-B",
            refresh_token="ref-B",
        )

        page_a = _FakePage(web=True, session_id="sess-A")
        page_b = _FakePage(web=True, session_id="sess-B")

        ctx_a = security.obter_ou_criar_sessao_pagina(page_a)
        ctx_b = security.obter_ou_criar_sessao_pagina(page_b)
        ctx_a.supabase_client = client_a
        ctx_b.supabase_client = client_b

        assert ctx_a is not ctx_b

        # Usuário A popula caches e memória evolutiva
        tok_a = security.ativar_sessao_pagina(page_a)
        try:
            assert db.usuario_atual().id == "user-A"
            db.salvar_cache("contas", [{"id": "conta-A", "nome": "Nubank A"}])
            db.salvar_cache("potes_resumo", {"potes": [{"nome": "Pote A"}]}, subchave="2026-12-01_2026-12-31")
            db.registrar_memoria_evolutiva_lancamento({"descricao": "Salário A", "valor": 9999.0})
            potes_service.registrar_resumo_potes_ui_mes(2026, 12, {"potes": [{"nome": "Pote A"}]})
            assert db.obter_cache("contas")[0]["id"] == "conta-A"
            assert potes_service.obter_resumo_potes_cache_mes(2026, 12)["potes"][0]["nome"] == "Pote A"
        finally:
            security.restaurar_sessao_contexto(tok_a)

        # Usuário B acessa simultaneamente: ZERO vazamento de A para B!
        tok_b = security.ativar_sessao_pagina(page_b)
        try:
            assert db.usuario_atual().id == "user-B"
            assert db.obter_cache("contas") is None
            assert potes_service.obter_resumo_potes_cache_mes(2026, 12) is None
            assert db._mesclar_e_ordenar_memoria([]) == []

            # Usuário B salva seus próprios dados
            db.salvar_cache("contas", [{"id": "conta-B", "nome": "Itau B"}])
            assert db.obter_cache("contas")[0]["id"] == "conta-B"
        finally:
            security.restaurar_sessao_contexto(tok_b)

        # Volta para A: dados de A intactos e sem mistura com B
        tok_a2 = security.ativar_sessao_pagina(page_a)
        try:
            assert db.obter_cache("contas")[0]["id"] == "conta-A"
            # Logout de A limpa apenas A
            db.fazer_logout()
            assert db.obter_cache("contas") is None
            assert potes_service.obter_resumo_potes_cache_mes(2026, 12) is None
        finally:
            security.restaurar_sessao_contexto(tok_a2)

        # Dados de B permanecem intactos após logout de A
        tok_b2 = security.ativar_sessao_pagina(page_b)
        try:
            assert db.obter_cache("contas")[0]["id"] == "conta-B"
        finally:
            security.restaurar_sessao_contexto(tok_b2)

    def test_web_mode_never_shares_tokens_via_local_json(self, monkeypatch):
        monkeypatch.setenv("FLET_FORCE_WEB_SERVER", "true")
        storage._LOCAL_JSON_CACHE = {
            "manter_conectado": True,
            "auth_access_token": "TOKEN_VAZADO_DO_SERVIDOR",
            "auth_refresh_token": "REFRESH_VAZADO_DO_SERVIDOR",
            "auth_email": "vitima@teste.com",
        }
        page_b = _FakePage(web=True, session_id="sess-web-b")
        acc, ref, email = asyncio.run(storage.carregar_sessao_autenticada(page_b))
        assert acc == ""
        assert ref == ""
        assert email == ""


# =============================================================================
# 4. ANTI-IDOR NA CAMADA DE SERVIÇO
# =============================================================================
class TestAntiIDOR:
    def _ctx_autenticado(self, uid: str = "user-real-111"):
        fake_client = MagicMock()
        fake_client.auth.get_session.return_value = SimpleNamespace(
            user=SimpleNamespace(id=uid, email="real@teste.com")
        )
        # Encadeamento fluido de query builder mockado
        tbl = MagicMock()
        tbl.insert.return_value = tbl
        tbl.update.return_value = tbl
        tbl.delete.return_value = tbl
        tbl.select.return_value = tbl
        tbl.eq.return_value = tbl
        tbl.maybe_single.return_value = tbl
        tbl.execute.return_value = SimpleNamespace(data=[{"id": "rec-1"}])
        fake_client.table.return_value = tbl
        ctx = security.criar_sessao_isolada(session_id="idor-test", supabase_client=fake_client)
        return ctx, fake_client, tbl

    def test_recalcular_saldos_blocks_other_user_id(self):
        ctx, fake_client, _ = self._ctx_autenticado("user-A")
        tok = security.ativar_sessao_contexto(ctx)
        try:
            with pytest.raises(PermissionError, match="Acesso negado"):
                db.recalcular_saldos_usuario("user-VITIMA")
            fake_client.rpc.assert_not_called()
        finally:
            security.restaurar_sessao_contexto(tok)

    def test_criar_membro_forces_authenticated_user_id(self):
        ctx, _, tbl = self._ctx_autenticado("user-A")
        tok = security.ativar_sessao_contexto(ctx)
        try:
            db.criar_membro({"nome": "Invasor", "user_id": "user-VITIMA"})
            payload_enviado = tbl.insert.call_args[0][0]
            assert payload_enviado["user_id"] == "user-A"
        finally:
            security.restaurar_sessao_contexto(tok)

    def test_atualizar_perfil_strips_id_and_user_id(self):
        ctx, _, tbl = self._ctx_autenticado("user-A")
        tok = security.ativar_sessao_contexto(ctx)
        try:
            db.atualizar_perfil({"nome": "Ok", "id": "user-VITIMA", "user_id": "user-VITIMA"})
            payload_enviado = tbl.update.call_args[0][0]
            assert "id" not in payload_enviado
            assert "user_id" not in payload_enviado
            tbl.eq.assert_called_with("id", "user-A")
        finally:
            security.restaurar_sessao_contexto(tok)

    def test_atualizar_e_deletar_lancamento_strip_user_id_and_filter_owner(self):
        ctx, _, tbl = self._ctx_autenticado("user-A")
        tok = security.ativar_sessao_contexto(ctx)
        try:
            db.atualizar_lancamento("lanc-99", {"descricao": "Teste", "user_id": "user-VITIMA"})
            payload_enviado = tbl.update.call_args[0][0]
            assert "user_id" not in payload_enviado
            eq_calls = [c.args for c in tbl.eq.call_args_list]
            assert ("user_id", "user-A") in eq_calls

            tbl.eq.reset_mock()
            db.deletar_lancamento("lanc-99")
            eq_calls_del = [c.args for c in tbl.eq.call_args_list]
            assert ("user_id", "user-A") in eq_calls_del
        finally:
            security.restaurar_sessao_contexto(tok)


# =============================================================================
# 5. RATE LIMITING (LOGIN E /VOZ) + ANTI-PROMPT INJECTION
# =============================================================================
class TestRateLimitingAndVoiceHardening:
    def test_login_rate_limiter_blocks_brute_force_and_resets_on_success(self):
        security.LOGIN_RATE_LIMITER.resetar()
        fake_client = MagicMock()
        fake_client.auth.sign_in_with_password.side_effect = RuntimeError("Invalid login credentials")

        ctx = security.criar_sessao_isolada(session_id="rl-login", supabase_client=fake_client)
        tok = security.ativar_sessao_contexto(ctx)
        try:
            for _ in range(5):
                with pytest.raises(RuntimeError):
                    db.fazer_login("alvo@teste.com", "errada", client_id="ip:1.2.3.4")

            # 6ª tentativa deve ser barrada pelo Rate Limiter antes de bater no Supabase
            chamadas_antes = fake_client.auth.sign_in_with_password.call_count
            with pytest.raises(security.RateLimitExceededError, match="Muitas tentativas de login"):
                db.fazer_login("alvo@teste.com", "errada", client_id="ip:1.2.3.4")
            assert fake_client.auth.sign_in_with_password.call_count == chamadas_antes
        finally:
            security.restaurar_sessao_contexto(tok)
            security.LOGIN_RATE_LIMITER.resetar()

    def test_voice_rate_limit_and_auth_requirement(self, monkeypatch):
        security.VOICE_RATE_LIMITER.resetar()
        try:
            monkeypatch.setattr(db, "usuario_atual", lambda: None)
            with pytest.raises(VoiceAIError) as exc_info:
                verificar_cota_voz(None)
            assert exc_info.value.codigo == "nao_autenticado"

            monkeypatch.setattr(db, "usuario_atual", lambda: SimpleNamespace(id="user-voz-1", email="voz@exemplo.com"))
            for _ in range(security.VOICE_RATE_LIMITER.max_requisicoes):
                verificar_cota_voz("user-voz-1")

            with pytest.raises(VoiceAIError) as exc_rl:
                verificar_cota_voz("user-voz-1")
            assert exc_rl.value.codigo == "rate_limit"
        finally:
            security.VOICE_RATE_LIMITER.resetar()

    def test_voice_validator_anti_prompt_injection_bounds(self):
        ctx = VoiceUserContext(
            contas=[{"id": "11111111-1111-1111-1111-111111111111", "nome": "Nubank"}],
            categorias=[{"id": "22222222-2222-2222-2222-222222222222", "nome": "Alimentação", "tipo": "Despesa"}],
            potes=[{"id": "33333333-3333-3333-3333-333333333333", "nome": "Dia a Dia", "posicao": 2}],
        )
        # Tentativa de injetar valor absurdo, parcelas infinitas, UUID falso e descrição gigante
        res = validar_e_normalizar_rascunho(
            {
                "tipo": "Despesa",
                "descricao": "A" * 500 + "\x00\x07",
                "valor": float("inf"),
                "total_parcelas": 999999,
                "conta_id": "99999999-9999-9999-9999-999999999999",
            },
            ctx,
        )
        assert res.dados_estruturados["valor"] is None
        assert res.dados_estruturados["total_parcelas"] <= 240
        assert len(res.dados_estruturados["descricao"]) <= 180
        assert "\x00" not in res.dados_estruturados["descricao"]
        assert res.dados_estruturados["conta_id"] is None

        # Lote gigante gerado por prompt injection deve ser truncado em 25 itens
        lote = validar_e_normalizar_lote(
            {"lancamentos": [{"tipo": "Despesa", "descricao": f"Item {i}", "valor": 10.0} for i in range(100)]},
            ctx,
        )
        assert len(lote.itens) <= 25

    def test_error_hygiene_and_secret_sanitization(self):
        jwt_fake = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        log_limpo = security.sanitizar_mensagem_log(
            f"Erro auth Bearer {jwt_fake} AIzaSyDummyKey1234567890 gsk_DummyGroqKey123456"
        )
        assert jwt_fake not in log_limpo
        assert "AIzaSyDummyKey" not in log_limpo
        assert "gsk_DummyGroqKey" not in log_limpo

        msg_pg = theme.traduzir_erro_auth(
            'duplicate key value violates unique constraint "perfis_pkey" on relation "public.perfis"'
        )
        assert "perfis_pkey" not in msg_pg
        assert "relation" not in msg_pg


# =============================================================================
# 6. AUDITORIA ESTÁTICA DE CÓDIGO RUNTIME, SQL/RLS E INFRA (DOCKER / FLY.IO)
# =============================================================================
class TestStaticSecurityAudit:
    def _runtime_py_files(self) -> list[Path]:
        arquivos: list[Path] = []
        for sub in ("core", "services", "views"):
            arquivos.extend((DEMBASE_DIR / sub).rglob("*.py"))
        arquivos.append(DEMBASE_DIR / "main.py")
        return [p for p in arquivos if "__pycache__" not in p.parts]

    def test_zero_service_role_in_runtime_code(self):
        pat = re.compile(r"service_role|SUPABASE_SECRET|SUPABASE_SERVICE", re.I)
        violacoes: list[str] = []
        for path in self._runtime_py_files():
            if path.name == "security.py":
                continue  # contém regex de sanitização
            txt = path.read_text(encoding="utf-8", errors="ignore")
            for idx, line in enumerate(txt.splitlines(), 1):
                if pat.search(line):
                    violacoes.append(f"{path.name}:{idx}: {line.strip()}")
        assert not violacoes, f"Referência a service_role/secret encontrada no runtime: {violacoes}"

    def test_zero_secret_prints_in_runtime_code(self):
        pat = re.compile(
            r"(print|logging\.\w+|logger\.\w+)\s*\(.*(SUPABASE_KEY|GEMINI_API_KEY|GROQ_API_KEY|access_token|refresh_token|password)",
            re.I,
        )
        violacoes: list[str] = []
        for path in self._runtime_py_files():
            txt = path.read_text(encoding="utf-8", errors="ignore")
            for idx, line in enumerate(txt.splitlines(), 1):
                if pat.search(line):
                    violacoes.append(f"{path.name}:{idx}: {line.strip()}")
        assert not violacoes, f"Log/print de segredo encontrado no runtime: {violacoes}"

    def test_sql_migrations_have_no_permissive_policies_and_include_hardening_048(self):
        sql_files = sorted(glob.glob(str(DEMBASE_DIR / "migrations" / "*.sql")))
        assert len(sql_files) >= 48

        permissivas: list[str] = []
        for path in sql_files:
            txt = Path(path).read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(r"CREATE\s+POLICY\s+(.+?);", txt, re.I | re.S):
                stmt = re.sub(r"\s+", " ", m.group(1)).strip()
                if re.search(r"(USING|WITH\s+CHECK)\s*\(\s*true\s*\)", stmt, re.I):
                    permissivas.append(f"{os.path.basename(path)}: {stmt}")
        assert not permissivas, f"Policies permissivas encontradas: {permissivas}"

        mig_048 = DEMBASE_DIR / "migrations" / "048_security_hardening_rls_anti_idor.sql"
        assert mig_048.exists()
        txt_048 = mig_048.read_text(encoding="utf-8")
        assert "ENABLE ROW LEVEL SECURITY" in txt_048
        assert "fn_recalcular_saldos_usuario" in txt_048
        assert "fn_garantir_cofres_padrao" in txt_048
        assert "seed_potes_usuario" in txt_048
        assert "bkp_faxina" in txt_048

    def test_dockerfile_and_fly_toml_hardening(self):
        dockerfile = (ROOT_REPO / "Dockerfile").read_text(encoding="utf-8")
        assert "USER appuser" in dockerfile
        assert "adduser" in dockerfile

        fly_toml = (ROOT_REPO / "fly.toml").read_text(encoding="utf-8")
        assert "force_https = true" in fly_toml
        assert 'DEMBASE_ALLOW_PUBLIC_SIGNUP = "false"' in fly_toml
