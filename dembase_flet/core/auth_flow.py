"""
=============================================================================
DemBase v3 — core/auth_flow.py
Fluxo de autenticação resiliente (Flet 1.0.1 Web / Supabase / Fly.io).

Centraliza, sem depender de UI:
  * Constantes do CICLO DE VIDA DA SESSÃO (documentadas);
  * Login com teto de tempo (15 s), 1 retry silencioso em falha transitória
    (cold start do Fly.io) e execução fora do event loop;
  * Mapeamento de erros de login para mensagens claras em português;
  * Validação anti open-redirect da rota a ser restaurada após novo login.
=============================================================================
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

# ── CICLO DE VIDA DA SESSÃO (fonte única da verdade) ─────────────────────────
# JWT (access_token) do Supabase: padrão do projeto = 3600 s (1 h). O valor real
# é definido no painel Supabase (Auth > JWT expiry); o app apenas o respeita.
JWT_TTL_SEGUNDOS = 3600
# Renova o JWT quando faltarem menos que isso para expirar.
REFRESH_MARGEM_SEGUNDOS = 600
# Intervalo do laço de renovação silenciosa enquanto a página está conectada.
REFRESH_LOOP_INTERVALO_SEGUNDOS = 300
# refresh_token do Supabase: uso único com rotação, SEM expiração fixa por tempo
# (salvo "Time-box"/"Inactivity timeout" configurados no painel, planos Pro+).
# O app não impõe limite próprio: a sessão só cai por revogação/logout.
REFRESH_TOKEN_EXPIRA_POR_TEMPO = False
# Após queda do WebSocket, a sessão do servidor (cliente Supabase + caches) é
# mantida por esta janela para permitir reconexão sem perder login; depois disso
# é descartada (protege o teto de 512 MB do Fly.io).
DESCONEXAO_GRACE_SEGUNDOS = 180

# ── LOGIN ─────────────────────────────────────────────────────────────────────
LOGIN_TIMEOUT_TOTAL_S = 15.0       # teto absoluto (tentativa + retry)
LOGIN_TIMEOUT_PRIMEIRA_S = 9.0     # 1ª tentativa; o retry usa o tempo restante
LOGIN_RETRY_MIN_RESTANTE_S = 1.5   # só refaz se ainda houver este tempo

MSG_CONECTANDO = "Conectando ao servidor..."
MSG_SESSAO_EXPIRADA = "Sua sessão expirou por segurança. Entre novamente."
MSG_SERVICO_INDISPONIVEL = (
    "Serviço indisponível no momento. Verifique sua conexão e tente novamente."
)
MSG_RATE_LIMIT = "Muitas tentativas de login. Aguarde alguns instantes e tente novamente."
MSG_CREDENCIAIS = "E-mail ou senha incorretos."
MSG_SENHA_INCORRETA = "Senha incorreta."
MSG_USUARIO_NAO_ENCONTRADO = "Usuário não encontrado."
MSG_EMAIL_NAO_CONFIRMADO = "Confirme seu e-mail antes de entrar."
MSG_LOGIN_GENERICA = "Não foi possível entrar agora. Tente novamente em instantes."


class LoginTimeoutError(TimeoutError):
    """O servidor não respondeu dentro do teto de tempo do login."""


_NOMES_TRANSITORIOS = (
    "timeout", "connecterror", "connecttimeout", "readerror", "readtimeout",
    "writeerror", "remoteprotocolerror", "networkerror", "transporterror",
    "pooltimeout", "authretryableerror", "connectionerror", "protocolerror",
)
_TRECHOS_TRANSITORIOS = (
    "timed out", "timeout", "connection", "temporarily", "service unavailable",
    "bad gateway", "gateway time", "network", "name resolution", "unreachable",
    "502", "503", "504", "server disconnected", "reset by peer",
)


def eh_erro_transitorio(exc: BaseException | None) -> bool:
    """True para falhas de rede/cold start que justificam 1 retry automático."""
    if exc is None:
        return False
    if _eh_rate_limit(exc):
        return False
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, ConnectionError)):
        return True
    for cls in type(exc).__mro__:
        if cls.__name__.lower() in _NOMES_TRANSITORIOS:
            return True
    msg = str(exc).lower()
    if "invalid login credentials" in msg or "invalid_credentials" in msg:
        return False
    return any(t in msg for t in _TRECHOS_TRANSITORIOS)


def _eh_rate_limit(exc: BaseException) -> bool:
    nome = type(exc).__name__.lower()
    msg = str(exc).lower()
    return (
        "ratelimit" in nome
        or "muitas tentativas" in msg
        or "rate limit" in msg
        or "too many requests" in msg
        or "over_request_rate_limit" in msg
        or "429" in msg
    )


def mapear_erro_login(exc: BaseException | str | None) -> str:
    """Converte qualquer falha de login em mensagem amigável (sem stack/erro cru)."""
    if exc is None:
        return MSG_LOGIN_GENERICA
    msg = str(exc).lower()
    if not isinstance(exc, str) and _eh_rate_limit(exc):
        texto = str(exc).strip()
        return texto if "muitas tentativas" in texto.lower() else MSG_RATE_LIMIT
    if isinstance(exc, str) and ("muitas tentativas" in msg or "rate limit" in msg):
        return MSG_RATE_LIMIT
    if "cadastro público desativado" in msg:
        return "Cadastro público desativado temporariamente."
    if "user not found" in msg or "user_not_found" in msg or "usuário não encontrado" in msg:
        return MSG_USUARIO_NAO_ENCONTRADO
    if "wrong password" in msg or "senha incorreta" in msg:
        return MSG_SENHA_INCORRETA
    # O Supabase NÃO diferencia senha errada de e-mail inexistente (anti-enumeração).
    if "invalid login credentials" in msg or "invalid_credentials" in msg:
        return MSG_CREDENCIAIS
    if "email not confirmed" in msg or "email_not_confirmed" in msg:
        return MSG_EMAIL_NAO_CONFIRMADO
    if isinstance(exc, str):
        return MSG_SERVICO_INDISPONIVEL if any(t in msg for t in _TRECHOS_TRANSITORIOS) else MSG_LOGIN_GENERICA
    if eh_erro_transitorio(exc):
        return MSG_SERVICO_INDISPONIVEL
    return MSG_LOGIN_GENERICA


async def executar_com_retry_unico(
    fn: Callable[[], Any],
    *,
    total_s: float = LOGIN_TIMEOUT_TOTAL_S,
    primeira_s: float = LOGIN_TIMEOUT_PRIMEIRA_S,
    min_restante_s: float = LOGIN_RETRY_MIN_RESTANTE_S,
    on_retry: Optional[Callable[[], None]] = None,
) -> Any:
    """
    Executa `fn` (bloqueante) em thread com teto de tempo; em falha transitória
    refaz UMA vez (silencioso) respeitando o teto total. Nunca excede `total_s`
    (a thread órfã não bloqueia o event loop).
    """
    loop = asyncio.get_running_loop()
    inicio = loop.time()
    tentativa = 1
    while True:
        restante = total_s - (loop.time() - inicio)
        limite = min(primeira_s, restante) if tentativa == 1 else restante
        limite = max(0.05, limite)
        try:
            return await asyncio.wait_for(asyncio.to_thread(fn), timeout=limite)
        except asyncio.TimeoutError as exc:
            erro: BaseException = LoginTimeoutError("timeout no login")
            erro.__cause__ = exc
        except Exception as exc:  # noqa: BLE001
            erro = exc
        if tentativa >= 2 or not eh_erro_transitorio(erro):
            raise erro
        restante = total_s - (loop.time() - inicio)
        if restante < min_restante_s:
            raise erro
        tentativa += 1
        if on_retry is not None:
            try:
                on_retry()
            except Exception:
                pass


# ── Rota pós-login segura (R7) ────────────────────────────────────────────────
def rota_pos_login_segura(rota: Any) -> Optional[str]:
    """
    Valida a rota guardada para retorno após novo login. Retorna a rota
    normalizada ou None (nunca URL externa, esquema, '//', '\\', rota de auth
    ou rota inexistente/proibida).
    """
    if not isinstance(rota, str):
        return None
    bruta = rota.strip()
    if not bruta or len(bruta) > 300 or not bruta.startswith("/") or bruta.startswith("//"):
        return None
    if "\\" in bruta or any(ord(c) < 32 for c in bruta):
        return None
    partes = urlsplit(bruta)
    if partes.scheme or partes.netloc:
        return None
    try:
        from core import security
        from core.router import ROTA_AUTH, resolver_rota
        if security.eh_rota_proibida(partes.path):
            return None
        defn, match = resolver_rota(bruta, logado=True)
    except Exception:
        return None
    if defn is None or defn.template in (ROTA_AUTH, "/") or not defn.requer_login:
        return None
    return match.rota_completa


def agora_s() -> float:
    return time.time()
