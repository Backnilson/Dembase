"""
=============================================================================
DemBase v3 — core/security.py
Núcleo central de AppSec & Hardening:
  1. Feature Flag `ALLOW_PUBLIC_SIGNUP` (controlável via `DEMBASE_ALLOW_PUBLIC_SIGNUP`).
  2. Isolamento total multi-sessão Web (ContextVar + UserSessionContext por page Flet).
  3. Rate Limiting em memória com cooldown progressivo (Login, /voz IA e Modo Demo).
  4. Higiene de erros para UI e sanitização de segredos em logs.
  5. Validação anti-/admin e detecção de modo Web (Fly.io).
=============================================================================
"""
from __future__ import annotations

import contextvars
import os
import re
import threading
import time
import uuid
from typing import Any, Callable, Optional


# =============================================================================
# 1. FEATURE FLAG DE CADASTRO PÚBLICO (SIGNUP LOCKOUT)
# =============================================================================
_TRUTHY = frozenset({"1", "true", "yes", "on", "sim"})


def allow_public_signup() -> bool:
    """
    Retorna True somente se `DEMBASE_ALLOW_PUBLIC_SIGNUP` estiver explicitamente
    habilitada (`true`, `1`, `yes`, `on`). Padrão seguro: `False`.
    """
    raw = (os.environ.get("DEMBASE_ALLOW_PUBLIC_SIGNUP") or "").strip().lower()
    return raw in _TRUTHY


# Constante de conveniência avaliada no carregamento do módulo (use `allow_public_signup()`
# quando precisar refletir alterações dinâmicas da variável de ambiente em runtime/testes).
ALLOW_PUBLIC_SIGNUP: bool = allow_public_signup()


class PublicSignupDisabledError(PermissionError):
    """Lançada quando uma tentativa de autocadastro ocorre com signup público desativado."""

    def __init__(self, message: str = "Cadastro público desativado temporariamente.") -> None:
        super().__init__(message)
        self.message = message


class RateLimitExceededError(RuntimeError):
    """Lançada quando o limite de taxa (login, /voz, demo) é excedido."""

    def __init__(self, message: str, retry_after_seconds: int = 30) -> None:
        super().__init__(message)
        self.message = message
        self.retry_after_seconds = max(1, int(retry_after_seconds))


# =============================================================================
# 2. DETECÇÃO DE MODO WEB (MULTI-USUÁRIO NO SERVIDOR)
# =============================================================================
def eh_modo_web(page: Any = None) -> bool:
    """
    Retorna True quando a aplicação está rodando como servidor web multi-usuário
    (Fly.io / Flet Web Server) ou quando a `page` Flet está conectada via navegador.
    """
    if page is not None and bool(getattr(page, "web", False)):
        return True
    forcar_web = (os.environ.get("FLET_FORCE_WEB_SERVER") or "").strip().lower() in _TRUTHY
    if forcar_web:
        return True
    if (os.environ.get("PORT") or "").strip():
        return True
    if (os.environ.get("FLY_APP_NAME") or "").strip():
        return True
    return False


# =============================================================================
# 3. ISOLAMENTO MULTI-SESSÃO WEB (ContextVar + UserSessionContext)
# =============================================================================
def novo_cache_ram() -> dict[str, Any]:
    """Cria uma estrutura limpa e isolada do cache RAM por sessão de usuário."""
    return {
        "potes": {"dados": None, "expira_em": 0.0},
        "potes_resumo": {},
        "categorias": {"dados": None, "expira_em": 0.0},
        "categorias_por_tipo": {},
        "subcategorias": {},
        "contas": {"dados": None, "expira_em": 0.0},
        "cartoes": {"dados": None, "expira_em": 0.0},
        "caixinhas": {},
        "perfil": {"dados": None, "expira_em": 0.0},
    }


def novo_inbox_cache() -> dict[str, Any]:
    return {
        "pendentes": None,
        "pendentes_expira": 0.0,
        "contagem": None,
        "contagem_expira": 0.0,
        "user_id": None,
    }


def novo_alertas_cache() -> dict[str, Any]:
    return {
        "brutos": None,
        "expira": 0.0,
        "user_id": None,
    }


class UserSessionContext:
    """
    Contexto 100% isolado por conexão/sessão Flet.
    Encapsula cliente Supabase dedicado (JWT/sessão própria) e todos os caches
    em memória daquela sessão, impedindo qualquer vazamento entre usuários
    simultâneos em servidor web único (Fly.io).
    """

    def __init__(
        self,
        session_id: Optional[str] = None,
        client_factory: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.session_id: str = session_id or uuid.uuid4().hex
        self._client_factory = client_factory
        self._supabase_client: Any = None
        self.cache_ram: dict[str, Any] = novo_cache_ram()
        self.memoria_evolutiva: list[dict] = []
        self.auth_listener_sub: Any = None
        self.potes_ui_cache: dict[str, dict] = {}
        self.inbox_cache: dict[str, Any] = novo_inbox_cache()
        self.alertas_cache: dict[str, Any] = novo_alertas_cache()
        self.lock = threading.RLock()

    @property
    def supabase_client(self) -> Any:
        if self._supabase_client is None:
            with self.lock:
                if self._supabase_client is None and self._client_factory is not None:
                    self._supabase_client = self._client_factory()
        return self._supabase_client

    @supabase_client.setter
    def supabase_client(self, value: Any) -> None:
        with self.lock:
            self._supabase_client = value

    def limpar_caches(self) -> None:
        """Zera todos os caches em memória desta sessão (usado no logout/desconexão)."""
        with self.lock:
            self.cache_ram.clear()
            self.cache_ram.update(novo_cache_ram())
            self.memoria_evolutiva.clear()
            self.potes_ui_cache.clear()
            self.inbox_cache.clear()
            self.inbox_cache.update(novo_inbox_cache())
            self.alertas_cache.clear()
            self.alertas_cache.update(novo_alertas_cache())

    def encerrar(self) -> None:
        """Desinscreve listeners e limpa completamente o estado da sessão."""
        with self.lock:
            if self.auth_listener_sub is not None:
                try:
                    self.auth_listener_sub.unsubscribe()
                except Exception:
                    pass
                self.auth_listener_sub = None
            self.limpar_caches()
            self._supabase_client = None


_CLIENT_FACTORY: Optional[Callable[[], Any]] = None
_CURRENT_SESSION_CTX: contextvars.ContextVar[Optional[UserSessionContext]] = contextvars.ContextVar(
    "dembase_user_session_ctx",
    default=None,
)
_FALLBACK_LOCAL_CTX: Optional[UserSessionContext] = None
_FALLBACK_LOCK = threading.Lock()


def registrar_client_factory(factory: Callable[[], Any]) -> None:
    """Registra a fábrica de clientes Supabase isolados (chamado por supabase_client.py)."""
    global _CLIENT_FACTORY
    _CLIENT_FACTORY = factory


def criar_sessao_isolada(
    session_id: Optional[str] = None,
    supabase_client: Any = None,
) -> UserSessionContext:
    """Instancia um novo `UserSessionContext` completamente isolado."""
    ctx = UserSessionContext(session_id=session_id, client_factory=_CLIENT_FACTORY)
    if supabase_client is not None:
        ctx.supabase_client = supabase_client
    return ctx


def obter_ou_criar_sessao_pagina(page: Any) -> UserSessionContext:
    """Recupera ou cria o `UserSessionContext` exclusivo vinculado à `page` Flet."""
    if page is None:
        return obter_sessao_ativa()
    ctx = getattr(page, "_dembase_session_ctx", None)
    if isinstance(ctx, UserSessionContext):
        return ctx
    sid = None
    try:
        sess_obj = getattr(page, "session", None)
        sid = getattr(sess_obj, "id", None) or getattr(page, "session_id", None)
    except Exception:
        sid = None
    ctx = criar_sessao_isolada(session_id=str(sid) if sid else None)
    try:
        page._dembase_session_ctx = ctx
    except Exception:
        pass
    return ctx


def ativar_sessao_contexto(ctx: Optional[UserSessionContext]) -> contextvars.Token:
    """Define explicitamente o `UserSessionContext` ativo no `ContextVar` atual."""
    return _CURRENT_SESSION_CTX.set(ctx)


def restaurar_sessao_contexto(token: contextvars.Token) -> None:
    """Restaura o `ContextVar` anterior usando o token retornado por `ativar_sessao_contexto`."""
    try:
        _CURRENT_SESSION_CTX.reset(token)
    except Exception:
        pass


def ativar_sessao_pagina(page: Any) -> Optional[contextvars.Token]:
    """Vincula o contexto da `page` ao `ContextVar` atual (seguro para chamar em todo handler)."""
    if page is None:
        return None
    ctx = obter_ou_criar_sessao_pagina(page)
    return _CURRENT_SESSION_CTX.set(ctx)


def obter_sessao_ativa() -> UserSessionContext:
    """
    Retorna o `UserSessionContext` ativo no `ContextVar` da requisição/sessão.
    Em execução CLI/Desktop/testes legados sem `page`, usa um fallback local dedicado.
    """
    ctx = _CURRENT_SESSION_CTX.get()
    if ctx is not None:
        return ctx
    global _FALLBACK_LOCAL_CTX
    if _FALLBACK_LOCAL_CTX is None:
        with _FALLBACK_LOCK:
            if _FALLBACK_LOCAL_CTX is None:
                _FALLBACK_LOCAL_CTX = criar_sessao_isolada(session_id="local-default")
    return _FALLBACK_LOCAL_CTX


def encerrar_sessao_pagina(page: Any) -> None:
    """Limpa e descarta o contexto de sessão de uma `page` (logout ou disconnect)."""
    if page is None:
        return
    ctx = getattr(page, "_dembase_session_ctx", None)
    if isinstance(ctx, UserSessionContext):
        ctx.encerrar()
        try:
            page._dembase_session_ctx = None
        except Exception:
            pass
    atual = _CURRENT_SESSION_CTX.get()
    if atual is ctx:
        _CURRENT_SESSION_CTX.set(None)


class SessionDictProxy(dict):
    """
    Proxy de dicionário isolado por sessão Flet (`ContextVar`).
    Permite manter retrocompatibilidade com código/testes que acessam
    dicionários de cache por atributo de módulo (`_ALERTAS_CACHE`, `_INBOX_CACHE`,
    `_CACHE_POTES_UI_MES`) sem compartilhar dados entre usuários simultâneos.
    """

    def __init__(self, attr_name: str) -> None:
        super().__init__()
        self._attr_name = attr_name

    def _backing(self) -> dict[str, Any]:
        return getattr(obter_sessao_ativa(), self._attr_name)

    def __getitem__(self, key):
        return self._backing()[key]

    def __setitem__(self, key, value):
        self._backing()[key] = value

    def __delitem__(self, key):
        del self._backing()[key]

    def __contains__(self, key):
        return key in self._backing()

    def __iter__(self):
        return iter(self._backing())

    def __len__(self):
        return len(self._backing())

    def __bool__(self):
        return bool(self._backing())

    def get(self, key, default=None):
        return self._backing().get(key, default)

    def pop(self, key, *args):
        return self._backing().pop(key, *args)

    def keys(self):
        return self._backing().keys()

    def values(self):
        return self._backing().values()

    def items(self):
        return self._backing().items()

    def clear(self):
        self._backing().clear()

    def update(self, *args, **kwargs):
        self._backing().update(*args, **kwargs)

    def setdefault(self, key, default=None):
        return self._backing().setdefault(key, default)


def obter_identificador_cliente(page: Any = None) -> str:
    """Extrai um identificador estável (IP/session_id) para rate limiting sem vazar segredos."""
    if page is not None:
        ip = getattr(page, "client_ip", None)
        if ip:
            return f"ip:{str(ip).strip()}"
        ctx = getattr(page, "_dembase_session_ctx", None)
        if isinstance(ctx, UserSessionContext):
            return f"sess:{ctx.session_id}"
        sess_obj = getattr(page, "session", None)
        sid = getattr(sess_obj, "id", None) or getattr(page, "session_id", None)
        if sid:
            return f"sess:{sid}"
    ctx_atual = _CURRENT_SESSION_CTX.get()
    if ctx_atual is not None:
        return f"sess:{ctx_atual.session_id}"
    return "local"


# =============================================================================
# 4. RATE LIMITING EM MEMÓRIA (LOGIN, /VOZ IA, MODO DEMO)
# =============================================================================
class LoginRateLimiter:
    """
    Proteção anti-força-bruta em memória com cooldown progressivo.
    Após `max_tentativas` falhas dentro da janela, aplica bloqueio temporário
    crescente (`cooldown_base_s * 2^(excesso)` até `cooldown_max_s`).
    """

    def __init__(
        self,
        *,
        max_tentativas: int = 5,
        janela_segundos: float = 300.0,
        cooldown_base_s: float = 30.0,
        cooldown_max_s: float = 300.0,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.max_tentativas = max(1, int(max_tentativas))
        self.janela_segundos = float(janela_segundos)
        self.cooldown_base_s = float(cooldown_base_s)
        self.cooldown_max_s = float(cooldown_max_s)
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._falhas: dict[str, list[float]] = {}
        self._bloqueado_ate: dict[str, float] = {}
        self._nivel_bloqueio: dict[str, int] = {}

    def _limpar_antigas(self, chave: str, agora: float) -> list[float]:
        lista = self._falhas.get(chave, [])
        limite = agora - self.janela_segundos
        recentes = [t for t in lista if t >= limite]
        if recentes:
            self._falhas[chave] = recentes
        else:
            self._falhas.pop(chave, None)
        return recentes

    def verificar(self, chave: str) -> None:
        """Lança `RateLimitExceededError` se a chave estiver em cooldown ativo."""
        k = (chave or "anon").strip().lower()
        agora = self._clock()
        with self._lock:
            ate = self._bloqueado_ate.get(k, 0.0)
            if agora < ate:
                restante = max(1, int(ate - agora) + 1)
                raise RateLimitExceededError(
                    f"Muitas tentativas de login. Aguarde {restante}s e tente novamente.",
                    retry_after_seconds=restante,
                )

    def registrar_falha(self, chave: str) -> Optional[int]:
        """Registra uma tentativa falha e retorna segundos de bloqueio se disparou cooldown."""
        k = (chave or "anon").strip().lower()
        agora = self._clock()
        with self._lock:
            recentes = self._limpar_antigas(k, agora)
            recentes.append(agora)
            self._falhas[k] = recentes
            if len(recentes) >= self.max_tentativas:
                nivel = self._nivel_bloqueio.get(k, 0)
                duracao = min(self.cooldown_max_s, self.cooldown_base_s * (2 ** nivel))
                self._bloqueado_ate[k] = agora + duracao
                self._nivel_bloqueio[k] = min(nivel + 1, 6)
                return int(duracao)
            return None

    def registrar_sucesso(self, chave: str) -> None:
        """Limpa o histórico de falhas e cooldown após login bem-sucedido."""
        k = (chave or "anon").strip().lower()
        with self._lock:
            self._falhas.pop(k, None)
            self._bloqueado_ate.pop(k, None)
            self._nivel_bloqueio.pop(k, None)

    def resetar(self) -> None:
        with self._lock:
            self._falhas.clear()
            self._bloqueado_ate.clear()
            self._nivel_bloqueio.clear()


class SlidingWindowRateLimiter:
    """Rate limiter de janela deslizante em memória (para /voz IA e ações do Modo Demo)."""

    def __init__(
        self,
        *,
        max_requisicoes: int = 12,
        janela_segundos: float = 60.0,
        mensagem: str = "Muitas requisições em sequência. Aguarde alguns segundos e tente novamente.",
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.max_requisicoes = max(1, int(max_requisicoes))
        self.janela_segundos = float(janela_segundos)
        self.mensagem = mensagem
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._eventos: dict[str, list[float]] = {}

    def consumir(self, chave: str) -> None:
        """Consome 1 cota ou lança `RateLimitExceededError` se exceder o limite."""
        k = (chave or "anon").strip().lower()
        agora = self._clock()
        limite = agora - self.janela_segundos
        with self._lock:
            recentes = [t for t in self._eventos.get(k, []) if t >= limite]
            if len(recentes) >= self.max_requisicoes:
                espera = max(1, int(self.janela_segundos - (agora - recentes[0])) + 1)
                self._eventos[k] = recentes
                raise RateLimitExceededError(
                    f"{self.mensagem} (aguarde {espera}s)",
                    retry_after_seconds=espera,
                )
            recentes.append(agora)
            self._eventos[k] = recentes

    def resetar(self) -> None:
        with self._lock:
            self._eventos.clear()


LOGIN_RATE_LIMITER = LoginRateLimiter(
    max_tentativas=5,
    janela_segundos=300.0,
    cooldown_base_s=30.0,
    cooldown_max_s=300.0,
)

VOICE_RATE_LIMITER = SlidingWindowRateLimiter(
    max_requisicoes=12,
    janela_segundos=60.0,
    mensagem="Limite de comandos por voz/IA atingido. Aguarde um instante para continuar.",
)

DEMO_RATE_LIMITER = SlidingWindowRateLimiter(
    max_requisicoes=3,
    janela_segundos=600.0,
    mensagem="Limite de operações de manutenção do Modo Demo atingido.",
)


# =============================================================================
# 5. HIGIENE DE ERROS E SANITIZAÇÃO DE LOGS (ZERO VAZAMENTO DE SEGREDOS)
# =============================================================================
_PATTERNS_SEGREDOS: tuple[tuple[re.Pattern, str], ...] = (
    # JWTs (header.payload.signature)
    (re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"), "[JWT_OCULTO]"),
    # Google / Gemini API keys
    (re.compile(r"AIza[0-9A-Za-z\-_]{10,}"), "[GEMINI_KEY_OCULTA]"),
    # Groq API keys
    (re.compile(r"gsk_[0-9A-Za-z\-_]{10,}"), "[GROQ_KEY_OCULTA]"),
    # Supabase secret / service keys
    (re.compile(r"sb_secret_[0-9A-Za-z\-_]{10,}"), "[SUPABASE_SECRET_OCULTO]"),
    # Bearer tokens
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[TOKEN_OCULTO]"),
    # Pares chave=valor sensíveis
    (
        re.compile(
            r"(?i)((?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|senha|secret|service_role|authorization)\s*[=:]\s*)([^\s,;\"'&]+)"
        ),
        r"\1[OCULTO]",
    ),
)

_PATTERNS_ERRO_TECNICO = re.compile(
    r"(?i)(traceback|postgrest|pgrst\d+|psycopg|sqlstate|violates\s+\w+\s+constraint|"
    r"duplicate\s+key\s+value|relation\s+\"[^\"]+\"|column\s+\"[^\"]+\"|function\s+public\.|"
    r"permission\s+denied\s+for\s+(?:table|relation|schema|function)|"
    r"httpx\.|sslerror|eof\s+occurred|errno\s+\d+|syntax\s+error\s+at\s+or\s+near|"
    r"invalid\s+input\s+syntax\s+for\s+type|null\s+value\s+in\s+column|"
    r"new\s+row\s+violates\s+row-level\s+security|jwt\s+expired|service_role)"
)


def sanitizar_mensagem_log(texto: Any, limite: int = 300) -> str:
    """Remove tokens, JWTs, API keys e senhas antes de emitir qualquer log no servidor."""
    s = str(texto or "").replace("\r", " ").replace("\n", " ").strip()
    for pat, repl in _PATTERNS_SEGREDOS:
        s = pat.sub(repl, s)
    s = re.sub(r"\s+", " ", s).strip()
    if limite > 0 and len(s) > limite:
        s = s[: limite - 1].rstrip() + "…"
    return s


def mensagem_erro_amigavel(exc_ou_msg: Any, fallback: str = "Não foi possível concluir a operação. Tente novamente.") -> str:
    """
    Garante que mensagens exibidas ao usuário final (SnackBar / AlertDialog / View de erro)
    nunca exponham stack traces, nomes de tabelas/constraints internas ou erros crus do Postgres.
    """
    if isinstance(exc_ou_msg, (PublicSignupDisabledError, RateLimitExceededError)):
        return exc_ou_msg.message

    bruta = str(exc_ou_msg or "").strip()
    if not bruta:
        return fallback

    low = bruta.lower()
    if "cadastro público desativado" in low:
        return "Cadastro público desativado temporariamente."
    if "muitas tentativas" in low or "rate limit" in low or "too many requests" in low:
        return "Muitas tentativas em sequência. Aguarde alguns instantes e tente novamente."
    if "jwt expired" in low or "invalid jwt" in low or "sessao invalida" in low or "sessão inválida" in low:
        return "Sua sessão expirou. Faça login novamente."
    if "row-level security" in low or "permission denied" in low or "acesso negado" in low:
        return "Você não tem permissão para realizar esta ação."
    if any(k in low for k in ("network", "connection", "timeout", "timed out", "dns", "connecterror", "offline")):
        return "Sem conexão com o servidor. Verifique sua internet e tente novamente."

    if _PATTERNS_ERRO_TECNICO.search(bruta) or "\n" in bruta or len(bruta) > 220:
        return fallback

    return sanitizar_mensagem_log(bruta, limite=180)


# =============================================================================
# 6. PROTEÇÃO DE ROTAS (ANTI-/admin E ROTAS BLOQUEADAS)
# =============================================================================
_ROTAS_PROIBIDAS = frozenset({
    "/admin",
    "/administrator",
    "/wp-admin",
    "/phpmyadmin",
    "/debug",
    "/internal",
    "/console",
    "/metrics",
    "/register",
    "/signup",
    "/cadastro",
    "/criar-conta",
})


def eh_rota_proibida(path: str | None) -> bool:
    """Retorna True para rotas administrativas, backdoors ou de autocadastro bloqueadas."""
    p = (path or "").strip().lower().rstrip("/") or "/"
    if ".." in p or "\\" in p or "\x00" in p:
        return True
    if p in _ROTAS_PROIBIDAS:
        return True
    for pref in ("/admin/", "/debug/", "/internal/", "/register/", "/signup/"):
        if p.startswith(pref):
            return True
    return False
