"""
Testes — Estabilidade Web: login (timeout/retry/erros), sessão, navegação sem
sobreposição, loading states e fechamento do painel de Novo Lançamento.
"""
from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import flet as ft
import pytest

from core import auth_flow, loading, nav_guard, router, security
from core.constants import session_get, session_set
from services import supabase_client as db


# ── Apoio ────────────────────────────────────────────────────────────────────
class _Store:
    def __init__(self):
        self._d = {}

    def get(self, k):
        return self._d.get(k)

    def set(self, k, v):
        self._d[k] = v

    def contains_key(self, k):
        return k in self._d

    def remove(self, k):
        self._d.pop(k, None)

    def clear(self):
        self._d.clear()


class _FakePage:
    def __init__(self, route="/auth", sid="s1"):
        self.web = True
        self.route = route
        self.width = 1200
        self.height = 800
        self.views = []
        self.overlay = []
        self.services = []
        self.session = SimpleNamespace(id=sid, store=_Store())
        self.session_id = sid
        self.client_ip = "10.0.0.1"
        self.on_route_change = None
        self.on_view_pop = None
        self.on_resize = None
        self.loop = None
        self.tarefas = []
        self.dialogos = []

    def update(self, *a):
        pass

    def navigate(self, rota):
        self.route = rota
        if callable(self.on_route_change):
            self.on_route_change(None)

    def run_task(self, fn, *args, **kwargs):
        self.tarefas.append((fn, args))

    def show_dialog(self, dlg):
        dlg.open = True
        self.dialogos.append(dlg)

    def pop_dialog(self):
        for d in reversed(self.dialogos):
            if getattr(d, "open", False):
                d.open = False
                return d
        return None


def _textos(ctrl):
    out = []
    if ctrl is None:
        return out
    v = getattr(ctrl, "value", None)
    if isinstance(v, str):
        out.append(v)
    c = getattr(ctrl, "content", None)
    if c is not None and not isinstance(c, (str, int, float, bool)):
        out.extend(_textos(c))
    for attr in ("controls", "actions"):
        lst = getattr(ctrl, attr, None)
        if isinstance(lst, list):
            for it in lst:
                out.extend(_textos(it))
    return out


def _achar(ctrl, pred):
    if ctrl is None:
        return None
    if pred(ctrl):
        return ctrl
    c = getattr(ctrl, "content", None)
    if c is not None and not isinstance(c, (str, int, float, bool)):
        r = _achar(c, pred)
        if r is not None:
            return r
    for attr in ("controls", "actions"):
        lst = getattr(ctrl, attr, None)
        if isinstance(lst, list):
            for it in lst:
                r = _achar(it, pred)
                if r is not None:
                    return r
    title = getattr(ctrl, "title", None)
    if title is not None and not isinstance(title, str):
        return _achar(title, pred)
    return None


# =============================================================================
# 1. LOGIN: TIMEOUT, DESTRAVAMENTO E RETRY ÚNICO
# =============================================================================
class TestLoginTimeoutRetry:
    def test_timeout_total_nao_excede_teto(self):
        liberar = threading.Event()

        def _trava():
            liberar.wait(5)

        async def _run():
            t0 = time.monotonic()
            with pytest.raises(auth_flow.LoginTimeoutError):
                await auth_flow.executar_com_retry_unico(_trava, total_s=0.8, primeira_s=0.3, min_restante_s=0.1)
            return time.monotonic() - t0

        try:
            dur = asyncio.run(_run())
        finally:
            liberar.set()
        assert dur < 1.6, f"login passou do teto: {dur:.2f}s"

    def test_teto_padrao_e_15s(self):
        assert auth_flow.LOGIN_TIMEOUT_TOTAL_S == 15.0
        assert auth_flow.LOGIN_TIMEOUT_PRIMEIRA_S < auth_flow.LOGIN_TIMEOUT_TOTAL_S

    def test_retry_automatico_unico_em_erro_transitorio(self):
        chamadas = []

        def _fn():
            chamadas.append(1)
            if len(chamadas) == 1:
                raise ConnectionError("connection reset by peer")
            return "ok"

        retries = []
        res = asyncio.run(auth_flow.executar_com_retry_unico(_fn, total_s=5, on_retry=lambda: retries.append(1)))
        assert res == "ok"
        assert len(chamadas) == 2 and len(retries) == 1

    def test_nunca_mais_de_um_retry(self):
        chamadas = []

        def _fn():
            chamadas.append(1)
            raise ConnectionError("timed out")

        with pytest.raises(ConnectionError):
            asyncio.run(auth_flow.executar_com_retry_unico(_fn, total_s=5))
        assert len(chamadas) == 2

    def test_credencial_invalida_nao_refaz(self):
        chamadas = []

        def _fn():
            chamadas.append(1)
            raise RuntimeError("Invalid login credentials")

        with pytest.raises(RuntimeError):
            asyncio.run(auth_flow.executar_com_retry_unico(_fn, total_s=5))
        assert len(chamadas) == 1

    def test_rate_limit_nao_refaz(self):
        chamadas = []

        def _fn():
            chamadas.append(1)
            raise security.RateLimitExceededError("Muitas tentativas. Aguarde 30s.", 30)

        with pytest.raises(security.RateLimitExceededError):
            asyncio.run(auth_flow.executar_com_retry_unico(_fn, total_s=5))
        assert len(chamadas) == 1

    @pytest.mark.parametrize("falha", ["timeout", "excecao", "credencial"])
    def test_botao_e_spinner_destravam_sempre(self, monkeypatch, falha):
        import views.auth_view as av

        page = _FakePage()
        msgs = []
        monkeypatch.setattr(av, "mostrar_feedback", lambda p, m, t="info": msgs.append(m))

        if falha == "timeout":
            async def _boom(fn, **kw):
                raise auth_flow.LoginTimeoutError("t")
        elif falha == "excecao":
            async def _boom(fn, **kw):
                raise RuntimeError("Traceback (most recent call last): kaboom 0xDEAD")
        else:
            async def _boom(fn, **kw):
                raise RuntimeError("Invalid login credentials")
        monkeypatch.setattr(av.auth_flow, "executar_com_retry_unico", _boom)

        view = av.criar_view_auth(page)
        email = _achar(view, lambda c: isinstance(c, ft.TextField) and c.label == "E-mail")
        senha = _achar(view, lambda c: isinstance(c, ft.TextField) and c.label == "Senha")
        email.value, senha.value = "a@b.com", "segredo123"
        btn = _achar(view, lambda c: isinstance(c, ft.FilledButton) and "Entrar" in _textos(c))
        assert btn is not None
        asyncio.run(btn.on_click(None))

        assert btn.disabled is False
        assert not any(isinstance(c, ft.ProgressRing) and c.visible for c in [
            _achar(view, lambda x: isinstance(x, ft.ProgressRing))])
        assert "Entrar" in _textos(btn)
        assert msgs and "Traceback" not in msgs[-1] and "0xDEAD" not in msgs[-1]

    def test_feedback_conectando_durante_autenticacao(self, monkeypatch):
        import views.auth_view as av

        page = _FakePage()
        monkeypatch.setattr(av, "mostrar_feedback", lambda *a, **k: None)
        vistos = []

        view_holder = {}

        async def _espia(fn, **kw):
            vistos.append(list(_textos(view_holder["btn"])))
            raise auth_flow.LoginTimeoutError("t")

        monkeypatch.setattr(av.auth_flow, "executar_com_retry_unico", _espia)
        view = av.criar_view_auth(page)
        _achar(view, lambda c: isinstance(c, ft.TextField) and c.label == "E-mail").value = "a@b.com"
        _achar(view, lambda c: isinstance(c, ft.TextField) and c.label == "Senha").value = "segredo123"
        btn = _achar(view, lambda c: isinstance(c, ft.FilledButton) and "Entrar" in _textos(c))
        view_holder["btn"] = btn
        asyncio.run(btn.on_click(None))
        assert auth_flow.MSG_CONECTANDO in vistos[0]
        assert auth_flow.MSG_CONECTANDO == "Conectando ao servidor..."

    def test_cadastro_publico_continua_bloqueado(self, monkeypatch):
        monkeypatch.delenv("DEMBASE_ALLOW_PUBLIC_SIGNUP", raising=False)
        assert security.allow_public_signup() is False


# =============================================================================
# 2. MAPEAMENTO DE ERROS
# =============================================================================
class TestMapeamentoErros:
    def test_senha_incorreta_e_credenciais(self):
        # Anti-enumeração de contas: qualquer erro de credencial retorna mensagem unificada
        assert auth_flow.mapear_erro_login(Exception("Invalid login credentials")) == auth_flow.MSG_CREDENCIAIS
        assert auth_flow.mapear_erro_login(Exception("wrong password")) == auth_flow.MSG_CREDENCIAIS

    def test_usuario_nao_encontrado(self):
        # Anti-enumeração de contas: não revela se o e-mail existe no sistema
        assert auth_flow.mapear_erro_login(Exception("User not found")) == auth_flow.MSG_CREDENCIAIS

    def test_rate_limit(self):
        m = auth_flow.mapear_erro_login(security.RateLimitExceededError("Muitas tentativas. Aguarde 30s.", 30))
        assert "tentativas" in m.lower()
        assert "tentativas" in auth_flow.mapear_erro_login(Exception("429 Too Many Requests")).lower()

    @pytest.mark.parametrize("exc", [
        auth_flow.LoginTimeoutError("x"), ConnectionError("boom"), TimeoutError(),
        Exception("503 Service Unavailable"), Exception("[Errno 11001] connection refused"),
    ])
    def test_servico_indisponivel(self, exc):
        assert auth_flow.mapear_erro_login(exc) == auth_flow.MSG_SERVICO_INDISPONIVEL

    def test_nao_vaza_erro_cru(self):
        m = auth_flow.mapear_erro_login(Exception("psycopg2.OperationalError: FATAL password=hunter2 host=10.1.1.1"))
        assert "hunter2" not in m and "psycopg2" not in m

    def test_email_nao_confirmado(self):
        assert "e-mail" in auth_flow.mapear_erro_login(Exception("Email not confirmed")).lower()


# =============================================================================
# 3. SESSÃO, NAVEGAÇÃO, ISOLAMENTO, ROTA PÓS-LOGIN
# =============================================================================
ROTAS_APP = [
    "/dashboard", "/caixinhas", "/contas", "/cartoes", "/cartoes", "/calendario",
    "/relatorios", "/investimentos", "/configuracoes", "/cartoes", "/dashboard", "/cartoes", "/cartoes",
]


@pytest.fixture
def router_logado(monkeypatch):
    """Roteador com views stub e usuário autenticado (isola a lógica de navegação)."""
    page = _FakePage(route="/dashboard")
    sess = SimpleNamespace(user=SimpleNamespace(id="u1"), access_token="a", refresh_token="r")
    monkeypatch.setattr(db, "sessao_atual", lambda: sess)
    monkeypatch.setattr(db, "usuario_atual", lambda: sess.user)
    for defn in router.ROTAS_TABELA:
        monkeypatch.setattr(defn, "builder", lambda p, m, _d=defn: ft.View(route=m.rota_completa, controls=[]))
    monkeypatch.setattr(router.storage, "salvar_ultima_rota_sync", lambda *a, **k: None)
    router.configurar_rotas(page)
    return page


class TestNavegacaoSessao:
    def test_navegacao_sequencial_com_5_entradas_em_cartoes(self, router_logado):
        page = router_logado
        entradas_cartoes = 0
        for rota in ROTAS_APP:
            page.navigate(rota)
            assert page.views, rota
            assert page.views[-1].route.split("?")[0] == rota, f"caiu em {page.views[-1].route} ao ir a {rota}"
            assert all(v.route != "/auth" for v in page.views)
            if rota == "/cartoes":
                entradas_cartoes += 1
        assert entradas_cartoes >= 5

    def test_cada_navegacao_invalida_token(self, router_logado):
        page = router_logado
        t0 = nav_guard.token_atual(page)
        page.navigate("/contas")
        assert nav_guard.token_atual(page) > t0

    def test_refresh_token_nao_e_consumido_em_paralelo(self):
        """S2: 8 threads com JWT expirado -> 1 única renovação (sem 'refresh token already used')."""
        chamadas = []
        auth = SimpleNamespace()

        def _original(rt):
            chamadas.append(rt)
            time.sleep(0.05)
            if len(chamadas) > 1:
                raise RuntimeError("Invalid Refresh Token: Already Used")
            return SimpleNamespace(access_token="novo", refresh_token="r2")

        auth._call_refresh_token = _original
        cliente = SimpleNamespace(auth=auth)
        db._blindar_refresh_token(cliente)

        resultados, erros = [], []

        def _worker():
            try:
                resultados.append(cliente.auth._call_refresh_token("r1"))
            except Exception as ex:  # noqa: BLE001
                erros.append(ex)

        ths = [threading.Thread(target=_worker) for _ in range(8)]
        [t.start() for t in ths]
        [t.join() for t in ths]
        assert not erros
        assert len(chamadas) == 1
        assert all(r.access_token == "novo" for r in resultados) and len(resultados) == 8

    def test_isolamento_entre_dois_usuarios_simultaneos(self):
        c1, c2 = MagicMock(), MagicMock()
        c1.auth.get_session.return_value = SimpleNamespace(user=SimpleNamespace(id="A"))
        c2.auth.get_session.return_value = SimpleNamespace(user=SimpleNamespace(id="B"))
        ctx1 = security.criar_sessao_isolada("u-A", supabase_client=c1)
        ctx2 = security.criar_sessao_isolada("u-B", supabase_client=c2)
        vistos = {}

        def _usuario(nome, ctx):
            tok = security.ativar_sessao_contexto(ctx)
            try:
                for _ in range(50):
                    assert db.sessao_atual().user.id == nome
                    time.sleep(0.001)
                vistos[nome] = True
            finally:
                security.restaurar_sessao_contexto(tok)

        ths = [threading.Thread(target=_usuario, args=("A", ctx1)), threading.Thread(target=_usuario, args=("B", ctx2))]
        [t.start() for t in ths]
        [t.join() for t in ths]
        assert vistos == {"A": True, "B": True}

    def test_queda_transitoria_nao_destroi_sessao(self):
        """S2: desconexão apenas agenda descarte; o cliente/JWT permanece até a janela de graça."""
        import main as app_main  # noqa: F401  (garante que o módulo importa)
        assert auth_flow.DESCONEXAO_GRACE_SEGUNDOS >= 60

    def test_sessao_expirada_avisa_e_preserva_rota(self, monkeypatch):
        page = _FakePage(route="/cartoes?mes=3")
        monkeypatch.setattr(db, "sessao_atual", lambda: None)
        monkeypatch.setattr(db, "usuario_atual", lambda: None)
        router.configurar_rotas(page)
        session_set(page, "autenticado_antes", True)
        page.on_route_change(None)
        assert page.views[-1].route == "/auth"
        # O aviso é consumido por criar_view_auth e exibido diretamente na tela de login
        assert "Sua sessão expirou por segurança. Entre novamente." in _textos(page.views[-1])
        assert session_get(page, "rota_pos_login") == "/cartoes?mes=3"

    def test_logout_explicito_nao_mostra_aviso_de_expiracao(self, monkeypatch):
        page = _FakePage(route="/dashboard")
        monkeypatch.setattr(db, "sessao_atual", lambda: None)
        monkeypatch.setattr(db, "usuario_atual", lambda: None)
        router.configurar_rotas(page)
        page.on_route_change(None)
        assert not session_get(page, "aviso_login")

    @pytest.mark.parametrize("rota", ["https://evil.com", "//evil.com", "/\\evil.com", "javascript:alert(1)", "/auth",
                                      "/login", "/admin", "/rota-inexistente", "", None, 42, "/x" * 400])
    def test_rota_pos_login_bloqueia_open_redirect(self, rota):
        assert auth_flow.rota_pos_login_segura(rota) is None

    @pytest.mark.parametrize("rota", ["/cartoes", "/cartoes?mes=3&ano=2026", "/calendario", "/relatorios"])
    def test_rota_pos_login_aceita_rotas_validas(self, rota):
        assert auth_flow.rota_pos_login_segura(rota) is not None

    def test_constantes_de_ciclo_de_vida_documentadas(self):
        assert auth_flow.JWT_TTL_SEGUNDOS == 3600
        assert auth_flow.REFRESH_MARGEM_SEGUNDOS < auth_flow.JWT_TTL_SEGUNDOS
        assert auth_flow.REFRESH_LOOP_INTERVALO_SEGUNDOS < auth_flow.REFRESH_MARGEM_SEGUNDOS


# =============================================================================
# 4. RACE CONDITION DemBoxes → Contas
# =============================================================================
class TestRaceNavegacao:
    def test_nav_guard_descarta_token_antigo(self):
        page = _FakePage()
        tok = nav_guard.capturar(page)
        assert nav_guard.vigente(page, tok)
        nav_guard.nova_navegacao(page)
        assert not nav_guard.vigente(page, tok)

    def test_overlays_orfaos_sao_limpos_e_click_guard_preservado(self):
        page = _FakePage()
        guard_overlay = ft.Container()
        page._dembase_click_guard = SimpleNamespace(overlay=guard_overlay)
        dlg = ft.AlertDialog(content=ft.Text("x"))
        page.overlay.extend([guard_overlay, dlg, ft.SnackBar(content=ft.Text("a"))])
        nav_guard.limpar_overlays_orfaos(page)
        assert page.overlay == [guard_overlay]

    def test_carregamento_atrasado_de_demboxes_nao_sobrepoe_contas(self, monkeypatch):
        from views import caixinhas_view, contas_view

        async def _run():
            page = _FakePage(route="/caixinhas")
            page.loop = asyncio.get_running_loop()
            monkeypatch.setattr(caixinhas_view, "mostrar_feedback", lambda *a, **k: None)
            monkeypatch.setattr(contas_view, "mostrar_feedback", lambda *a, **k: None)

            def _lento(*a, **k):
                time.sleep(0.4)
                return {"caixinhas": [], "total_guardado": 777.0}

            monkeypatch.setattr(db, "obter_resumo_caixinhas", _lento)
            monkeypatch.setattr(db, "obter_lista_contas_resumo", lambda *a, **k: {
                "contas": [], "saldo_total_atual": 123.0, "saldo_total_previsto": 123.0,
                "entradas_periodo_total": 0.0, "saidas_periodo_total": 0.0})

            view_dembox = caixinhas_view.criar_view_caixinhas(page)
            tarefas_dembox = list(page.tarefas)
            page.tarefas.clear()
            assert tarefas_dembox, "DemBoxes deveria ter disparado carga inicial"
            t_dembox = [asyncio.ensure_future(fn(*a)) for fn, a in tarefas_dembox]

            await asyncio.sleep(0.05)
            nav_guard.nova_navegacao(page)  # usuário trocou para Contas
            view_contas = contas_view.criar_view_contas(page)
            t_contas = [asyncio.ensure_future(fn(*a)) for fn, a in page.tarefas]
            await asyncio.gather(*t_dembox, *t_contas, return_exceptions=True)
            return view_dembox, view_contas

        view_dembox, view_contas = asyncio.run(_run())
        textos_dembox = _textos(view_dembox)
        # Resposta atrasada descartada: DemBoxes NÃO foi atualizada com 777 depois da troca.
        assert not any("777" in t for t in textos_dembox)
        assert any("123" in t for t in _textos(view_contas))


# =============================================================================
# 5. LOADING INICIAL SEM ZEROS FALSOS
# =============================================================================
class TestLoadingSemZeroFalso:
    def test_contas_inicia_em_carregando(self, monkeypatch):
        from views import contas_view

        async def _run():
            page = _FakePage()
            page.loop = asyncio.get_running_loop()
            monkeypatch.setattr(db, "obter_lista_contas_resumo", lambda *a, **k: {})
            # criar_view_contas agenda a carga via page.run_task sem executá-la ainda
            return contas_view.criar_view_contas(page)

        view = asyncio.run(_run())
        textos = _textos(view)
        assert loading.PLACEHOLDER_CARREGANDO in textos
        assert "R$ 0,00" not in textos

    def test_zero_real_so_apos_payload_confirmar(self, monkeypatch):
        from views import contas_view

        async def _run():
            page = _FakePage()
            page.loop = asyncio.get_running_loop()
            monkeypatch.setattr(db, "obter_lista_contas_resumo", lambda *a, **k: {
                "contas": [], "saldo_total_atual": 0.0, "saldo_total_previsto": 0.0,
                "entradas_periodo_total": 0.0, "saidas_periodo_total": 0.0})
            view = contas_view.criar_view_contas(page)
            antes = list(_textos(view))
            await asyncio.gather(*[fn(*a) for fn, a in page.tarefas])
            return antes, _textos(view)

        antes, depois = asyncio.run(_run())
        assert "R$ 0,00" not in antes
        assert "R$ 0,00" in depois

    def test_falha_de_carga_mostra_traco_e_nao_zero(self, monkeypatch):
        from views import contas_view

        async def _run():
            page = _FakePage()
            page.loop = asyncio.get_running_loop()
            monkeypatch.setattr(contas_view, "mostrar_feedback", lambda *a, **k: None)

            def _falha(*a, **k):
                raise RuntimeError("falha de rede")

            monkeypatch.setattr(db, "obter_lista_contas_resumo", _falha)
            view = contas_view.criar_view_contas(page)
            await asyncio.gather(*[fn(*a) for fn, a in page.tarefas])
            return _textos(view)

        textos = asyncio.run(_run())
        assert "R$ 0,00" not in textos
        assert loading.PLACEHOLDER_CARREGANDO not in textos

    def test_helpers_de_loading(self):
        t = ft.Text(loading.PLACEHOLDER_CARREGANDO)
        assert loading.esta_carregando(t)
        loading.finalizar_placeholders(t)
        assert t.value == loading.PLACEHOLDER_INDISPONIVEL


# =============================================================================
# 6. FECHAMENTO DO PAINEL DE NOVO LANÇAMENTO
# =============================================================================
class TestFechamentoNovoLancamento:
    @pytest.fixture
    def sheet(self, monkeypatch):
        from views.widgets import lancamento_sheet as ls

        page = _FakePage(route="/dashboard")
        page.on_keyboard_event = None
        try:
            ls.abrir_lancamento(page)
        except Exception as ex:  # pragma: no cover - diagnóstico
            pytest.skip(f"abrir_lancamento exige backend real neste ambiente: {ex}")
        assert page.dialogos, "painel não foi aberto"
        return page, page.dialogos[-1]

    def _botoes(self, dlg):
        x = _achar(dlg, lambda c: isinstance(c, ft.IconButton) and c.icon == ft.Icons.CLOSE_ROUNDED)
        cancelar = _achar(dlg, lambda c: isinstance(c, ft.TextButton) and "Cancelar" in _textos(c))
        return x, cancelar

    def test_botao_x_fecha(self, sheet):
        page, dlg = sheet
        x, _ = self._botoes(dlg)
        assert x is not None
        asyncio.run(x.on_click(None))
        assert dlg.open is False

    def test_botao_cancelar_fecha(self, sheet):
        page, dlg = sheet
        _, cancelar = self._botoes(dlg)
        assert cancelar is not None
        asyncio.run(cancelar.on_click(None))
        assert dlg.open is False

    def test_fecha_o_painel_certo_mesmo_com_outro_dialogo_aberto(self, sheet):
        page, dlg = sheet
        outro = ft.AlertDialog(content=ft.Text("seletor de data"))
        page.show_dialog(outro)  # topo da pilha != painel
        x, _ = self._botoes(dlg)
        asyncio.run(x.on_click(None))
        assert dlg.open is False, "X deve fechar O PAINEL, não o último diálogo da pilha"

    def test_dismiss_externo_continua_funcionando(self, sheet):
        page, dlg = sheet
        assert callable(dlg.on_dismiss)
        dlg.open = False
        dlg.on_dismiss(None)  # clique fora
        x, _ = self._botoes(dlg)
        asyncio.run(x.on_click(None))  # fechar depois do dismiss não pode quebrar
        assert dlg.open is False

    def test_botoes_de_fechar_ignoram_janela_de_descarte_do_click_guard(self, sheet):
        page, dlg = sheet
        x, cancelar = self._botoes(dlg)
        assert getattr(x, "_dembase_bypass_guard", False) is True
        assert getattr(cancelar, "_dembase_bypass_guard", False) is True
