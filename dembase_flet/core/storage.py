"""
=============================================================================
DemBase v3 — core/storage.py (Flet 1.0.1 compatible)
Armazenamento seguro e resiliente de credenciais e sessão.
Substitui o antigo page.client_storage (que não existe no Flet 1.0.1)
utilizando SharedPreferences + fallback local persistente em JSON.
=============================================================================
"""
import os
import json
import asyncio
from pathlib import Path
from typing import Optional, Tuple
import flet as ft
from core.constants import session_set, session_get, session_clear, session_remove
from core import security as _sec

# Diretório local seguro para fallback de persistência EXCLUSIVAMENTE no modo Desktop
_LOCAL_DIR = Path.home() / ".dembase"
_LOCAL_FILE = _LOCAL_DIR / "auth_prefs.json"
_LOCAL_JSON_CACHE: Optional[dict] = None


def _permitir_arquivo_local(page: Optional[ft.Page] = None) -> bool:
    """
    No modo servidor Web (Fly.io / Flet Web), o filesystem e `_LOCAL_JSON_CACHE`
    são compartilhados entre todos os usuários conectados. Portanto, o fallback em
    arquivo local DEVE ser estritamente proibido no modo Web para evitar vazamento
    de tokens (Account Takeover) e preferências entre sessões.
    """
    return not _sec.eh_modo_web(page)


def _ler_local_json(page: Optional[ft.Page] = None) -> dict:
    global _LOCAL_JSON_CACHE
    if not _permitir_arquivo_local(page):
        return {}
    if isinstance(_LOCAL_JSON_CACHE, dict):
        return dict(_LOCAL_JSON_CACHE)
    try:
        if _LOCAL_FILE.exists():
            with open(_LOCAL_FILE, "r", encoding="utf-8") as f:
                dados = json.load(f)
                if isinstance(dados, dict):
                    _LOCAL_JSON_CACHE = dict(dados)
                    return dict(dados)
    except Exception:
        pass
    _LOCAL_JSON_CACHE = {}
    return {}


def _salvar_local_json(dados: dict, page: Optional[ft.Page] = None) -> None:
    global _LOCAL_JSON_CACHE
    if not _permitir_arquivo_local(page):
        return
    if isinstance(dados, dict):
        _LOCAL_JSON_CACHE = dict(dados)
    try:
        _LOCAL_DIR.mkdir(parents=True, exist_ok=True)
        with open(_LOCAL_FILE, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2)
        if os.name != "nt":
            try:
                os.chmod(_LOCAL_FILE, 0o600)
            except Exception:
                pass
    except Exception:
        pass


def expurgar_tokens_locais(page: Optional[ft.Page] = None) -> None:
    """Remove tokens de sessão salvos em disco (usado apenas no logout explícito ou sessão expirada)."""
    try:
        dados = _ler_local_json(page)
        alterou = False
        for k in ("auth_access_token", "auth_refresh_token", "manter_conectado", "ultima_rota"):
            if k in dados:
                dados.pop(k, None)
                alterou = True
        if alterou:
            _salvar_local_json(dados, page)
    except Exception:
        pass


def _obter_sp(page: ft.Page) -> Optional[ft.SharedPreferences]:
    """Recupera ou registra a instância de SharedPreferences na página."""
    try:
        for s in getattr(page, "services", []):
            if isinstance(s, ft.SharedPreferences):
                return s
        sp = ft.SharedPreferences()
        page.services.append(sp)
        return sp
    except Exception:
        return None


async def salvar_ultimo_email(page: ft.Page, email: str) -> None:
    """Persiste apenas o último e-mail usado (metadado não sensível) para agilizar o próximo login."""
    em = (email or "").strip()
    if not em:
        return
    sp = _obter_sp(page)
    if sp:
        try:
            await sp.set("lembrar_email", em)
        except Exception:
            pass
    dados = _ler_local_json(page)
    dados["lembrar_email"] = em
    _salvar_local_json(dados, page)
    session_set(page, "lembrar_email", em)


async def carregar_ultimo_email(page: ft.Page) -> str:
    """Recupera o último e-mail usado no login."""
    sp = _obter_sp(page)
    if sp:
        try:
            val = await sp.get("lembrar_email")
            if val:
                return str(val).strip()
        except Exception:
            pass
    local = _ler_local_json(page)
    val_local = local.get("lembrar_email") or local.get("auth_email") or ""
    if val_local:
        return str(val_local).strip()
    return str(session_get(page, "lembrar_email", "") or "").strip()


async def salvar_lembrar(page: ft.Page, email: str, access_token: str = "", refresh_token: str = "") -> None:
    """
    Grava o último e-mail usado e, se fornecidos, os tokens de sessão quando 'Manter conectado' está ativo.
    NUNCA armazena senha do usuário.
    """
    await salvar_ultimo_email(page, email)
    if access_token and refresh_token:
        await salvar_sessao_autenticada(page, access_token, refresh_token, email=email, persistir=True)


async def carregar_lembrar(page: ft.Page) -> Tuple[str, str, str, bool]:
    """
    Retorna (email, access_token, refresh_token, manter_conectado).
    """
    email = await carregar_ultimo_email(page)
    acc, ref, em_sess = await carregar_sessao_autenticada(page)
    if not email and em_sess:
        email = em_sess
    ativo = bool(acc and ref)
    return email, acc, ref, ativo


async def limpar_lembrar(page: ft.Page) -> None:
    """Limpa preferência de manter conectado e tokens, preservando o último e-mail se desejado."""
    await limpar_sessao_autenticada(page)


def salvar_sessao_temporaria(page: ft.Page, access_token: str, refresh_token: str) -> None:
    """Salva tokens apenas na sessão volátil do app (quando 'Lembrar de mim' não está marcado)."""
    session_set(page, "auth_access_token", access_token)
    session_set(page, "auth_refresh_token", refresh_token)


def obter_tokens_sessao(page: ft.Page) -> Tuple[str, str]:
    """Recupera tokens da sessão volátil."""
    acc = session_get(page, "auth_access_token", "") or ""
    ref = session_get(page, "auth_refresh_token", "") or ""
    return acc, ref


async def salvar_preferencia_tema(page: ft.Page, tema: str) -> None:
    """
    Salva a preferência de tema do usuário: 'system', 'dark' ou 'light'.
    Persiste em SharedPreferences e em arquivo local.
    """
    tema_valido = tema if tema in ("system", "dark", "light") else "dark"
    sp = _obter_sp(page)
    if sp:
        try:
            await sp.set("preferencia_tema", tema_valido)
        except Exception:
            pass

    dados = _ler_local_json(page)
    dados["preferencia_tema"] = tema_valido
    _salvar_local_json(dados, page)

    session_set(page, "preferencia_tema", tema_valido)


async def carregar_preferencia_tema(page: ft.Page) -> str:
    """
    Recupera a preferência de tema ('system', 'dark' ou 'light').
    Retorna 'dark' por padrão se não configurado.
    """
    sp = _obter_sp(page)
    if sp:
        try:
            val = await sp.get("preferencia_tema")
            if val in ("system", "dark", "light"):
                session_set(page, "preferencia_tema", val)
                return str(val)
        except Exception:
            pass

    local = _ler_local_json(page)
    val = local.get("preferencia_tema")
    if val in ("system", "dark", "light"):
        session_set(page, "preferencia_tema", val)
        return str(val)

    val_sess = session_get(page, "preferencia_tema")
    if val_sess in ("system", "dark", "light"):
        return str(val_sess)

    return "dark"


def obter_preferencia_tema_memoria(page: ft.Page) -> str:
    """Retorna de forma síncrona a preferência atual da sessão ou arquivo local (apenas Desktop)."""
    val = session_get(page, "preferencia_tema")
    if val in ("system", "dark", "light"):
        return str(val)
    local = _ler_local_json(page)
    return local.get("preferencia_tema", "dark")


# =============================================================================
# PREFERÊNCIAS DE GRÁFICOS DO DASHBOARD
# =============================================================================
def _migrar_ids_graficos(ids: list[str]) -> list[str]:
    """Substitui o ID legado 'regra_5030' por 'minhas_caixinhas' preservando a posição."""
    res: list[str] = []
    for gid in ids:
        g_norm = "minhas_caixinhas" if gid == "regra_5030" else gid
        if g_norm not in res:
            res.append(g_norm)
    return res


def obter_graficos_dashboard_memoria(page: ft.Page, padrao: list[str]) -> list[str]:
    """Retorna a lista ordenada de IDs de gráficos ativos para o Dashboard."""
    val_sess = session_get(page, "graficos_dashboard")
    if isinstance(val_sess, list) and val_sess:
        migrados = _migrar_ids_graficos(list(val_sess))
        if migrados != val_sess:
            session_set(page, "graficos_dashboard", migrados)
        return migrados
    local = _ler_local_json(page)
    val_local = local.get("graficos_dashboard")
    if isinstance(val_local, list) and val_local:
        migrados = _migrar_ids_graficos(list(val_local))
        if migrados != val_local:
            local["graficos_dashboard"] = migrados
            _salvar_local_json(local, page)
        session_set(page, "graficos_dashboard", migrados)
        return migrados
    return _migrar_ids_graficos(list(padrao))


def salvar_graficos_dashboard_sync(page: ft.Page, ids: list[str]) -> None:
    """Salva de forma síncrona a lista de IDs de gráficos ativos na sessão e em disco."""
    lista = _migrar_ids_graficos(list(ids))
    session_set(page, "graficos_dashboard", lista)
    dados = _ler_local_json(page)
    dados["graficos_dashboard"] = lista
    _salvar_local_json(dados, page)


async def salvar_graficos_dashboard(page: ft.Page, ids: list[str]) -> None:
    """Salva também no SharedPreferences quando disponível."""
    salvar_graficos_dashboard_sync(page, ids)
    sp = _obter_sp(page)
    if sp:
        try:
            await sp.set("graficos_dashboard", json.dumps(list(ids)))
        except Exception:
            pass


# =============================================================================
# ESTADO GLOBAL DO FILTRO DE PERÍODO FLEXÍVEL
# =============================================================================
def obter_dia_ciclo_padrao(page: ft.Page) -> int:
    """Retorna o dia inicial do ciclo financeiro personalizado (ex: dia 20)."""
    val = session_get(page, "dia_ciclo_financeiro")
    if isinstance(val, int) and 1 <= val <= 28:
        return val
    local = _ler_local_json(page)
    dia_local = local.get("dia_ciclo_financeiro")
    if isinstance(dia_local, int) and 1 <= dia_local <= 28:
        session_set(page, "dia_ciclo_financeiro", dia_local)
        return dia_local
    return 20


def salvar_dia_ciclo_padrao(page: ft.Page, dia: int) -> None:
    """Persiste o dia inicial do ciclo financeiro (1 a 28)."""
    d = max(1, min(28, int(dia)))
    session_set(page, "dia_ciclo_financeiro", d)
    dados = _ler_local_json(page)
    dados["dia_ciclo_financeiro"] = d
    _salvar_local_json(dados, page)



# =============================================================================
# PERSISTÊNCIA DE SESSÃO AUTENTICADA (LOGIN PERSISTENTE AUTOMÁTICO)
# =============================================================================
def manter_conectado_ativo(page: ft.Page) -> bool:
    """Retorna True se o usuário optou por 'Manter conectado' na sessão atual."""
    val_sess = session_get(page, "manter_conectado", None)
    if isinstance(val_sess, bool):
        return val_sess
    local = _ler_local_json(page)
    return bool(local.get("manter_conectado", False))


async def salvar_sessao_autenticada(
    page: ft.Page,
    access_token: str,
    refresh_token: str,
    email: str = "",
    persistir: bool = True,
) -> None:
    """
    Grava os tokens da sessão autenticada ativa (NUNCA a senha).
    - persistir=True: salva em SharedPreferences (Web/Mobile/Desktop) + JSON local + sessão volátil.
    - persistir=False: mantém apenas na sessão volátil em memória e remove tokens do storage persistente.
    """
    if not access_token or not refresh_token:
        return

    em = (email or "").strip()
    session_set(page, "auth_access_token", access_token)
    session_set(page, "auth_refresh_token", refresh_token)
    session_set(page, "manter_conectado", bool(persistir))
    if em:
        session_set(page, "auth_email", em)
        session_set(page, "lembrar_email", em)

    sp = _obter_sp(page)
    dados = _ler_local_json(page)
    if em:
        dados["lembrar_email"] = em

    if persistir:
        dados["manter_conectado"] = True
        dados["auth_access_token"] = access_token
        dados["auth_refresh_token"] = refresh_token
        if em:
            dados["auth_email"] = em
        _salvar_local_json(dados, page)

        if sp:
            try:
                await sp.set("manter_conectado", True)
                await sp.set("auth_access_token", access_token)
                await sp.set("auth_refresh_token", refresh_token)
                if em:
                    await sp.set("auth_email", em)
                    await sp.set("lembrar_email", em)
            except Exception:
                pass
    else:
        dados["manter_conectado"] = False
        dados.pop("auth_access_token", None)
        dados.pop("auth_refresh_token", None)
        _salvar_local_json(dados, page)

        if sp:
            try:
                await sp.set("manter_conectado", False)
                await sp.remove("auth_access_token")
                await sp.remove("auth_refresh_token")
                if em:
                    await sp.set("lembrar_email", em)
            except Exception:
                pass


def salvar_sessao_autenticada_sync(
    page: ft.Page,
    access_token: str,
    refresh_token: str,
    email: str = "",
    persistir: Optional[bool] = None,
) -> None:
    """
    Versão síncrona (ideal para hooks/listeners de rotação de token).
    Se persistir=None, respeita a escolha atual de 'Manter conectado'.
    """
    if not access_token or not refresh_token:
        return

    deve_persistir = manter_conectado_ativo(page) if persistir is None else bool(persistir)
    em = (email or "").strip()

    session_set(page, "auth_access_token", access_token)
    session_set(page, "auth_refresh_token", refresh_token)
    session_set(page, "manter_conectado", deve_persistir)
    if em:
        session_set(page, "auth_email", em)
        session_set(page, "lembrar_email", em)

    if deve_persistir:
        dados = _ler_local_json(page)
        dados["manter_conectado"] = True
        dados["auth_access_token"] = access_token
        dados["auth_refresh_token"] = refresh_token
        if em:
            dados["auth_email"] = em
            dados["lembrar_email"] = em
        _salvar_local_json(dados, page)

        # Agenda gravação assíncrona no SharedPreferences (Web/Mobile/Desktop)
        async def _sync_sp():
            sp = _obter_sp(page)
            if sp:
                try:
                    await sp.set("manter_conectado", True)
                    await sp.set("auth_access_token", access_token)
                    await sp.set("auth_refresh_token", refresh_token)
                    if em:
                        await sp.set("auth_email", em)
                        await sp.set("lembrar_email", em)
                except Exception:
                    pass

        try:
            page.run_task(_sync_sp)
        except Exception:
            pass


async def carregar_sessao_autenticada(page: ft.Page) -> Tuple[str, str, str]:
    """
    Recupera (access_token, refresh_token, email) do storage persistente
    (SharedPreferences -> fallback local JSON -> sessão volátil).
    """
    acc = ""
    ref = ""
    email = ""

    # 1. Tenta SharedPreferences (funciona em Web, Mobile e Desktop)
    sp = _obter_sp(page)
    if sp:
        try:
            manter = await sp.get("manter_conectado")
            if manter is not False:
                acc = str(await sp.get("auth_access_token") or "")
                ref = str(await sp.get("auth_refresh_token") or "")
                email = str(await sp.get("auth_email") or await sp.get("lembrar_email") or "")
        except Exception:
            pass

    # 2. Fallback local JSON (Desktop/IDE)
    if not acc or not ref:
        local = _ler_local_json(page)
        if local.get("manter_conectado", False):
            acc = str(local.get("auth_access_token") or "")
            ref = str(local.get("auth_refresh_token") or "")
            if not email:
                email = str(local.get("auth_email") or local.get("lembrar_email") or "")

    # 3. Fallback sessão volátil em memória
    if not acc or not ref:
        acc = session_get(page, "auth_access_token", "") or ""
        ref = session_get(page, "auth_refresh_token", "") or ""
        if not email:
            email = session_get(page, "auth_email", "") or ""

    return acc, ref, email


def carregar_sessao_autenticada_sync(page: ft.Page) -> Tuple[str, str, str]:
    """Consulta síncrona dos tokens da sessão (memória -> JSON local)."""
    acc = session_get(page, "auth_access_token", "") or ""
    ref = session_get(page, "auth_refresh_token", "") or ""
    email = session_get(page, "auth_email", "") or ""
    if not acc or not ref:
        local = _ler_local_json(page)
        if local.get("manter_conectado", False):
            acc = str(local.get("auth_access_token") or "")
            ref = str(local.get("auth_refresh_token") or "")
            email = str(local.get("auth_email") or local.get("lembrar_email") or "")
    return acc, ref, email


async def limpar_sessao_autenticada(page: ft.Page) -> None:
    """
    Limpa tokens de sessão autenticada em todos os níveis (usado no logout explícito ou token expirado).
    Preserva 'lembrar_email' para que o campo de e-mail venha pré-preenchido no próximo login.
    """
    uid_sess = str(
        session_get(page, "auth_user_id", "") or session_get(page, "auth_email", "") or ""
    ).strip()
    sp = _obter_sp(page)
    if sp:
        try:
            for sp_key in (
                "auth_access_token",
                "auth_refresh_token",
                "auth_email",
                "manter_conectado",
                "ultima_rota",
                "graficos_dashboard",
            ):
                await sp.remove(sp_key)
            if uid_sess:
                await sp.remove(f"alertas_dispensados_{uid_sess}")
                await sp.remove(f"home_widgets_cfg_{uid_sess}")
            await sp.remove("home_widgets_cfg_default")
        except Exception:
            pass

    dados = _ler_local_json(page)
    dados.pop("auth_access_token", None)
    dados.pop("auth_refresh_token", None)
    dados.pop("auth_email", None)
    dados.pop("manter_conectado", None)
    dados.pop("ultima_rota", None)
    _salvar_local_json(dados, page)

    session_remove(page, "auth_access_token")
    session_remove(page, "auth_refresh_token")
    session_remove(page, "auth_email")
    session_remove(page, "auth_user_id")
    session_remove(page, "manter_conectado")
    session_remove(page, "ultima_rota")


# =============================================================================
# RESTAURAÇÃO DA ÚLTIMA TELA / ROTA
# =============================================================================
def salvar_ultima_rota_sync(page: ft.Page, rota: str) -> None:
    """Salva a última rota ativa para restauração automática após backgrounding."""
    if not rota or str(rota).strip() in ("", "/auth", "auth", "/login", "login"):
        return
    r_limpa = str(rota).strip()
    session_set(page, "ultima_rota", r_limpa)
    dados = _ler_local_json(page)
    dados["ultima_rota"] = r_limpa
    _salvar_local_json(dados, page)


async def salvar_ultima_rota(page: ft.Page, rota: str) -> None:
    salvar_ultima_rota_sync(page, rota)
    if not rota or str(rota).strip() in ("", "/auth", "auth", "/login", "login"):
        return
    sp = _obter_sp(page)
    if sp:
        try:
            await sp.set("ultima_rota", str(rota).strip())
        except Exception:
            pass


async def carregar_ultima_rota(page: ft.Page) -> str:
    """Recupera a última tela visitada pelo usuário, com fallback para /dashboard."""
    sp = _obter_sp(page)
    if sp:
        try:
            val = await sp.get("ultima_rota")
            if val and str(val).strip() not in ("", "/auth", "auth", "/login", "login"):
                return str(val).strip()
        except Exception:
            pass

    local = _ler_local_json(page)
    val_local = local.get("ultima_rota")
    if val_local and str(val_local).strip() not in ("", "/auth", "auth", "/login", "login"):
        return str(val_local).strip()

    val_sess = session_get(page, "ultima_rota")
    if val_sess and str(val_sess).strip() not in ("", "/auth", "auth", "/login", "login"):
        return str(val_sess).strip()

    return "/dashboard"


def carregar_ultima_rota_sync(page: ft.Page) -> str:
    """Versão síncrona para recuperação da última rota."""
    local = _ler_local_json(page)
    val_local = local.get("ultima_rota")
    if val_local and str(val_local).strip() not in ("", "/auth", "auth", "/login", "login"):
        return str(val_local).strip()

    val_sess = session_get(page, "ultima_rota")
    if val_sess and str(val_sess).strip() not in ("", "/auth", "auth", "/login", "login"):
        return str(val_sess).strip()

    return "/dashboard"


# =============================================================================
# GESTÃO DE SOBRA / CAIXA LIVRE DO PERÍODO (SEPARADA DOS 6 POTES)
# =============================================================================
def _chave_mes_sobra(mes: int | None, ano: int | None) -> str | None:
    if mes is not None and ano is not None:
        try:
            m = max(1, min(12, int(mes)))
            a = int(ano)
            return f"{a:04d}-{m:02d}"
        except Exception:
            return None
    return None


def obter_percentual_sobra_investimento(
    page: ft.Page,
    padrao: float = 50.0,
    mes: int | None = None,
    ano: int | None = None,
) -> float:
    """
    Retorna o percentual (0.0 a 100.0) da sobra destinado para Investimento/Poupança
    para o mês/ano específico. Se aquele mês ainda não tiver configuração própria,
    herda do mês anterior mais recente configurado ou do padrão (50%).
    """
    chave_m = _chave_mes_sobra(mes, ano)
    local = _ler_local_json(page)
    mapa_mensal = local.get("sobra_pct_por_mes")
    if not isinstance(mapa_mensal, dict):
        mapa_mensal = {}

    if chave_m:
        sess_k = f"sobra_pct_{chave_m}"
        val_s = session_get(page, sess_k)
        if isinstance(val_s, (int, float)):
            return max(0.0, min(100.0, float(val_s)))

        if chave_m in mapa_mensal and isinstance(mapa_mensal[chave_m], (int, float)):
            pct = max(0.0, min(100.0, float(mapa_mensal[chave_m])))
            session_set(page, sess_k, pct)
            return pct

        anteriores = sorted([k for k in mapa_mensal.keys() if k < chave_m], reverse=True)
        for k_ant in anteriores:
            if isinstance(mapa_mensal.get(k_ant), (int, float)):
                return max(0.0, min(100.0, float(mapa_mensal[k_ant])))

    val_sess = session_get(page, "sobra_pct_investimento")
    if isinstance(val_sess, (int, float)):
        return max(0.0, min(100.0, float(val_sess)))
    val_local = local.get("sobra_pct_investimento")
    if isinstance(val_local, (int, float)):
        pct = max(0.0, min(100.0, float(val_local)))
        session_set(page, "sobra_pct_investimento", pct)
        return pct
    return max(0.0, min(100.0, float(padrao)))


def salvar_percentual_sobra_investimento_sync(
    page: ft.Page,
    percentual: float,
    mes: int | None = None,
    ano: int | None = None,
) -> None:
    """
    Persiste de forma síncrona o percentual da sobra destinado para Investimento/Poupança
    exclusivamente para o mês/ano informado (sem sobrescrever outros meses).
    """
    pct = round(max(0.0, min(100.0, float(percentual))), 1)
    chave_m = _chave_mes_sobra(mes, ano)
    dados = _ler_local_json(page)
    mapa_mensal = dados.get("sobra_pct_por_mes")
    if not isinstance(mapa_mensal, dict):
        mapa_mensal = {}

    if chave_m:
        session_set(page, f"sobra_pct_{chave_m}", pct)
        mapa_mensal[chave_m] = pct
        dados["sobra_pct_por_mes"] = mapa_mensal
    else:
        session_set(page, "sobra_pct_investimento", pct)
        dados["sobra_pct_investimento"] = pct

    _salvar_local_json(dados, page)


def obter_potes_liberados(page: ft.Page, mes: int | None, ano: int | None) -> set[int]:
    """
    Posições dos potes manuais (2 Semi Fixos, 3 Metas, 5 Conhecimento) cuja sobra +Disponível
    foi liberada para o Caixa Livre no mês/ano informado. Isolado por mês.
    """
    chave_m = _chave_mes_sobra(mes, ano)
    if not chave_m:
        return set()
    sess_k = f"potes_liberados_{chave_m}"
    val_s = session_get(page, sess_k)
    if isinstance(val_s, (list, tuple, set)):
        return {int(x) for x in val_s}
    mapa = _ler_local_json(page).get("potes_liberados_por_mes")
    if isinstance(mapa, dict) and isinstance(mapa.get(chave_m), list):
        res = {int(x) for x in mapa[chave_m] if str(x).isdigit()}
        session_set(page, sess_k, sorted(res))
        return res
    return set()


def salvar_pote_liberado_sync(
    page: ft.Page, posicao: int, liberado: bool, mes: int | None, ano: int | None,
) -> set[int]:
    """Liga/desliga a liberação de sobra de um pote manual apenas no mês/ano informado."""
    chave_m = _chave_mes_sobra(mes, ano)
    if not chave_m:
        return set()
    atual = obter_potes_liberados(page, mes, ano)
    if liberado:
        atual.add(int(posicao))
    else:
        atual.discard(int(posicao))
    session_set(page, f"potes_liberados_{chave_m}", sorted(atual))
    dados = _ler_local_json(page)
    mapa = dados.get("potes_liberados_por_mes")
    if not isinstance(mapa, dict):
        mapa = {}
    mapa[chave_m] = sorted(atual)
    dados["potes_liberados_por_mes"] = mapa
    _salvar_local_json(dados, page)
    return atual


def obter_trava_teto_seguro_sobra(page: ft.Page, padrao: bool = True) -> bool:
    """Retorna se a trava de Teto Seguro (Pior Dia) está ativa no módulo de Caixa Livre."""
    val_sess = session_get(page, "sobra_trava_teto_seguro")
    if isinstance(val_sess, bool):
        return val_sess
    local = _ler_local_json(page)
    val_local = local.get("sobra_trava_teto_seguro")
    if isinstance(val_local, bool):
        session_set(page, "sobra_trava_teto_seguro", val_local)
        return val_local
    return bool(padrao)


def salvar_trava_teto_seguro_sobra_sync(page: ft.Page, travado: bool) -> None:
    """Salva o estado da trava de Teto Seguro (Pior Dia) no módulo de Caixa Livre."""
    trv = bool(travado)
    session_set(page, "sobra_trava_teto_seguro", trv)
    dados = _ler_local_json(page)
    dados["sobra_trava_teto_seguro"] = trv
    _salvar_local_json(dados, page)



def obter_piso_custos_fixos(page, padrao: float = 1150.0) -> float:
    """Retorna o piso configuravel de Custos Fixos (default R$ 1.150,00)."""
    val_sess = session_get(page, "piso_custos_fixos")
    if isinstance(val_sess, (int, float)):
        return max(0.0, float(val_sess))
    local = _ler_local_json(page)
    val_local = local.get("piso_custos_fixos")
    if isinstance(val_local, (int, float)):
        v = max(0.0, float(val_local))
        session_set(page, "piso_custos_fixos", v)
        return v
    return float(padrao)


def salvar_piso_custos_fixos_sync(page, valor: float) -> None:
    """Salva o piso configuravel de Custos Fixos."""
    val = round(max(0.0, float(valor or 0.0)), 2)
    session_set(page, "piso_custos_fixos", val)
    dados = _ler_local_json(page)
    dados["piso_custos_fixos"] = val
    _salvar_local_json(dados, page)


def obter_painel_sobra_expandido(page: ft.Page, padrao: bool = False) -> bool:
    """Retorna se o painel inline de Destinação da Sobra está expandido."""
    val_sess = session_get(page, "sobra_painel_expandido")
    if isinstance(val_sess, bool):
        return val_sess
    local = _ler_local_json(page)
    val_local = local.get("sobra_painel_expandido")
    if isinstance(val_local, bool):
        session_set(page, "sobra_painel_expandido", val_local)
        return val_local
    return bool(padrao)


def salvar_painel_sobra_expandido_sync(page: ft.Page, expandido: bool) -> None:
    """Salva o estado de expansão do painel de Destinação da Sobra."""
    exp = bool(expandido)
    session_set(page, "sobra_painel_expandido", exp)
    dados = _ler_local_json(page)
    dados["sobra_painel_expandido"] = exp
    _salvar_local_json(dados, page)


def obter_modo_saldo_calendario(page: ft.Page, padrao: str = "isolado") -> str:
    """
    Retorna o modo de visualização matemática do Calendário e Dashboard:
    - 'isolado': Apenas Movimento do Período (partindo de R$ 0,00)
    - 'com_saldo': Fluxo Real Acumulado (considerando o saldo consolidado atual das contas)
    """
    val_sess = session_get(page, "modo_saldo_calendario")
    if val_sess in ("isolado", "com_saldo"):
        return val_sess
    local = _ler_local_json(page)
    val_local = local.get("modo_saldo_calendario")
    if val_local in ("isolado", "com_saldo"):
        session_set(page, "modo_saldo_calendario", val_local)
        return val_local
    return padrao


def salvar_modo_saldo_calendario_sync(page: ft.Page, modo: str) -> None:
    """Salva a escolha do modo de saldo do Calendário/Dashboard ('isolado' ou 'com_saldo')."""
    m = "com_saldo" if modo == "com_saldo" else "isolado"
    session_set(page, "modo_saldo_calendario", m)
    dados = _ler_local_json(page)
    dados["modo_saldo_calendario"] = m
    _salvar_local_json(dados, page)


def obter_modo_faturas_relatorio(page: ft.Page, padrao: str = "agrupar_faturas") -> str:
    """
    Retorna a preferência de exibição de compras no cartão nos Relatórios:
    - 'agrupar_faturas': Consolida compras de cartão por fatura em cards expansíveis (accordion)
    - 'itens_separados': Exibe cada compra individualmente com tag da fatura e datas
    """
    val_sess = session_get(page, "relatorio_modo_faturas")
    if val_sess in ("agrupar_faturas", "itens_separados"):
        return str(val_sess)
    local = _ler_local_json(page)
    val_local = local.get("relatorio_modo_faturas")
    if val_local in ("agrupar_faturas", "itens_separados"):
        session_set(page, "relatorio_modo_faturas", val_local)
        return str(val_local)
    return padrao if padrao in ("agrupar_faturas", "itens_separados") else "agrupar_faturas"


def salvar_modo_faturas_relatorio_sync(page: ft.Page, modo: str) -> None:
    """Persiste a preferência de visualização de faturas nos Relatórios."""
    m = "itens_separados" if modo == "itens_separados" else "agrupar_faturas"
    session_set(page, "relatorio_modo_faturas", m)
    dados = _ler_local_json(page)
    dados["relatorio_modo_faturas"] = m
    _salvar_local_json(dados, page)



# =============================================================================
# ORDEM PERSONALIZÁVEL DAS SEÇÕES E KPIS DO DASHBOARD
# =============================================================================
SECOES_DASHBOARD_PADRAO = ["kpis", "potes", "calendario", "trabalho", "graficos", "acoes"]
KPIS_DASHBOARD_PADRAO = ["caixa_livre", "receitas", "despesas", "faturas"]


def obter_ordem_secoes_dashboard(page: ft.Page, padrao: list[str] | None = None) -> list[str]:
    """Retorna a lista ordenada de seções visíveis no Dashboard."""
    base = list(padrao or SECOES_DASHBOARD_PADRAO)
    val_sess = session_get(page, "ordem_secoes_dashboard")
    if isinstance(val_sess, list) and val_sess:
        validos = [s for s in val_sess if s in SECOES_DASHBOARD_PADRAO]
        if validos:
            return validos
    local = _ler_local_json(page)
    val_local = local.get("ordem_secoes_dashboard")
    if isinstance(val_local, list) and val_local:
        validos = [s for s in val_local if s in SECOES_DASHBOARD_PADRAO]
        # Migração automática única: inclui 'calendario' em instalações existentes
        if "calendario" not in validos and not local.get("calendario_migrado_dashboard"):
            idx = validos.index("potes") + 1 if "potes" in validos else len(validos)
            validos.insert(idx, "calendario")
            local["ordem_secoes_dashboard"] = validos
            local["calendario_migrado_dashboard"] = True
            _salvar_local_json(local, page)
        # Migração automática única: posiciona 'trabalho' imediatamente abaixo de 'calendario'
        if "trabalho" not in validos and not local.get("trabalho_migrado_dashboard"):
            idx = validos.index("calendario") + 1 if "calendario" in validos else len(validos)
            validos.insert(idx, "trabalho")
            local["ordem_secoes_dashboard"] = validos
            local["trabalho_migrado_dashboard"] = True
            _salvar_local_json(local, page)
        if validos:
            session_set(page, "ordem_secoes_dashboard", validos)
            return validos
    return base


def salvar_ordem_secoes_dashboard_sync(page: ft.Page, secoes: list[str]) -> None:
    """Salva a ordem personalizada das seções do Dashboard."""
    validos = [s for s in secoes if s in SECOES_DASHBOARD_PADRAO]
    if not validos:
        validos = list(SECOES_DASHBOARD_PADRAO)
    session_set(page, "ordem_secoes_dashboard", validos)
    dados = _ler_local_json(page)
    dados["ordem_secoes_dashboard"] = validos
    dados["calendario_migrado_dashboard"] = True
    dados["trabalho_migrado_dashboard"] = True
    _salvar_local_json(dados, page)


def obter_ordem_kpis_dashboard(page: ft.Page, padrao: list[str] | None = None) -> list[str]:
    """Retorna a ordem dos 4 cards de KPI no topo do Dashboard."""
    base = list(padrao or KPIS_DASHBOARD_PADRAO)
    val_sess = session_get(page, "ordem_kpis_dashboard")
    if isinstance(val_sess, list) and val_sess:
        validos = [k for k in val_sess if k in KPIS_DASHBOARD_PADRAO]
        for k in KPIS_DASHBOARD_PADRAO:
            if k not in validos:
                validos.append(k)
        return validos
    local = _ler_local_json(page)
    val_local = local.get("ordem_kpis_dashboard")
    if isinstance(val_local, list) and val_local:
        validos = [k for k in val_local if k in KPIS_DASHBOARD_PADRAO]
        for k in KPIS_DASHBOARD_PADRAO:
            if k not in validos:
                validos.append(k)
        session_set(page, "ordem_kpis_dashboard", validos)
        return validos
    return base


def salvar_ordem_kpis_dashboard_sync(page: ft.Page, kpis_ids: list[str]) -> None:
    """Salva a ordem personalizada dos cards de KPI no topo do Dashboard."""
    validos = [k for k in kpis_ids if k in KPIS_DASHBOARD_PADRAO]
    for k in KPIS_DASHBOARD_PADRAO:
        if k not in validos:
            validos.append(k)
    session_set(page, "ordem_kpis_dashboard", validos)
    dados = _ler_local_json(page)
    dados["ordem_kpis_dashboard"] = validos
    _salvar_local_json(dados, page)


# =============================================================================
# FILTROS DE PERÍODO SALVOS / FAVORITOS (EX: 1ª QUINZENA, 2ª QUINZENA, MÊS INTEIRO)
# =============================================================================
FILTROS_PERIODO_FAVORITOS_PADRAO: list[dict] = [
    {
        "id": "dia_01_15",
        "nome": "1ª Quinzena (01 a 15)",
        "dia_ini": 1,
        "dia_fim": 15,
        "ate_fim_mes": False,
        "fixo": True,
    },
    {
        "id": "dia_16_fim",
        "nome": "2ª Quinzena (16 a 30/31)",
        "dia_ini": 16,
        "dia_fim": 31,
        "ate_fim_mes": True,
        "fixo": True,
    },
    {
        "id": "mes_inteiro",
        "nome": "Mês Inteiro (01 a 30/31)",
        "dia_ini": 1,
        "dia_fim": 31,
        "ate_fim_mes": True,
        "fixo": True,
    },
]

_IDS_FILTROS_LEGADOS_REMOVIDOS = {"dia_05_20", "dia_20_fim"}


def obter_filtros_periodo_favoritos(page: ft.Page | None = None) -> list[dict]:
    """
    Retorna a lista de filtros de período salvos (incluindo '1ª Quinzena', '2ª Quinzena'
    e 'Mês Inteiro' por padrão, mais quaisquer filtros personalizados salvos pelo usuário).
    Remove automaticamente atalhos legados redundantes ('dia_05_20' e 'dia_20_fim').
    """
    base = [dict(f) for f in FILTROS_PERIODO_FAVORITOS_PADRAO]
    ids_base = {f["id"] for f in base}

    custom: list[dict] = []
    sess_carregada = False
    if page is not None:
        val_sess = session_get(page, "filtros_periodo_favoritos_custom")
        if isinstance(val_sess, list):
            custom = [dict(x) for x in val_sess if isinstance(x, dict)]
            sess_carregada = True

    if not sess_carregada:
        local = _ler_local_json(page)
        val_local = local.get("filtros_periodo_favoritos_custom")
        if isinstance(val_local, list):
            custom = [dict(x) for x in val_local if isinstance(x, dict)]
        if page is not None:
            session_set(page, "filtros_periodo_favoritos_custom", custom)

    for item in custom:
        fid = str(item.get("id") or "")
        if fid and fid not in ids_base and fid not in _IDS_FILTROS_LEGADOS_REMOVIDOS:
            base.append(item)
            ids_base.add(fid)

    return base


def salvar_filtro_periodo_favorito_sync(
    page: ft.Page | None,
    nome: str,
    dia_ini: int,
    dia_fim: int,
    ate_fim_mes: bool = False,
) -> list[dict]:
    """
    Salva um novo filtro de período personalizado (ex: Dia 10 a 25) nos favoritos.
    """
    d_i = max(1, min(31, int(dia_ini)))
    d_f = max(d_i, min(31, int(dia_fim)))
    fid = f"custom_{d_i:02d}_{'fim' if ate_fim_mes else f'{d_f:02d}'}"
    rotulo = (nome or "").strip() or (
        f"Dia {d_i:02d} a 30/31" if ate_fim_mes else f"Dia {d_i:02d} a {d_f:02d}"
    )

    local = _ler_local_json(page)
    atuais = local.get("filtros_periodo_favoritos_custom")
    if not isinstance(atuais, list) and page is not None:
        atuais = session_get(page, "filtros_periodo_favoritos_custom")
    lista_custom = [dict(x) for x in atuais if isinstance(x, dict)] if isinstance(atuais, list) else []

    novo_obj = {
        "id": fid,
        "nome": rotulo,
        "dia_ini": d_i,
        "dia_fim": d_f,
        "ate_fim_mes": bool(ate_fim_mes),
        "fixo": False,
    }
    lista_custom = [x for x in lista_custom if x.get("id") != fid]
    lista_custom.append(novo_obj)

    local["filtros_periodo_favoritos_custom"] = lista_custom
    _salvar_local_json(local, page)
    if page is not None:
        session_set(page, "filtros_periodo_favoritos_custom", lista_custom)

    return obter_filtros_periodo_favoritos(page)


def remover_filtro_periodo_favorito_sync(page: ft.Page | None, filtro_id: str) -> list[dict]:
    """Remove um filtro personalizado salvo pelo usuário."""
    local = _ler_local_json(page)
    atuais = local.get("filtros_periodo_favoritos_custom")
    if not isinstance(atuais, list) and page is not None:
        atuais = session_get(page, "filtros_periodo_favoritos_custom")
    if isinstance(atuais, list):
        lista_custom = [dict(x) for x in atuais if isinstance(x, dict) and x.get("id") != filtro_id]
        local["filtros_periodo_favoritos_custom"] = lista_custom
        _salvar_local_json(local, page)
        if page is not None:
            session_set(page, "filtros_periodo_favoritos_custom", lista_custom)
    return obter_filtros_periodo_favoritos(page)


# =============================================================================
# MOTOR DINÂMICO DOS 6 POTES · GPS DE APORTES · RADAR RENDA EXTRA (CACHE LOCAL)
# =============================================================================
def obter_dia_a_dia_teto_manual(page: ft.Page | None, mes: int | None, ano: int | None) -> float | None:
    """Retorna override manual (R$) do pote Dia a Dia no mês/ano, ou None para usar base do mês anterior."""
    chave_m = _chave_mes_sobra(mes, ano)
    if not chave_m:
        return None
    sess_k = f"dia_a_dia_teto_manual_{chave_m}"
    if page is not None:
        val_s = session_get(page, sess_k, "__MISS__")
        if val_s is None:
            return None
        if isinstance(val_s, (int, float)) and not isinstance(val_s, bool):
            return round(max(0.0, float(val_s)), 2)
    mapa = _ler_local_json(page).get("dia_a_dia_teto_manual_por_mes")
    if isinstance(mapa, dict) and chave_m in mapa:
        raw = mapa[chave_m]
        res = None if raw is None else (
            round(max(0.0, float(raw)), 2) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
        )
        if page is not None:
            session_set(page, sess_k, res)
        return res
    return None


def salvar_dia_a_dia_teto_manual_sync(
    page: ft.Page | None, valor: float | None, mes: int | None, ano: int | None
) -> None:
    """Salva (ou limpa quando valor=None) o teto manual de Dia a Dia para o mês/ano."""
    chave_m = _chave_mes_sobra(mes, ano)
    if not chave_m:
        return
    val_norm = None if valor is None else round(max(0.0, float(valor)), 2)
    if page is not None:
        session_set(page, f"dia_a_dia_teto_manual_{chave_m}", val_norm)
    dados = _ler_local_json(page)
    mapa = dados.get("dia_a_dia_teto_manual_por_mes")
    if not isinstance(mapa, dict):
        mapa = {}
    if val_norm is None:
        mapa.pop(chave_m, None)
    else:
        mapa[chave_m] = val_norm
    dados["dia_a_dia_teto_manual_por_mes"] = mapa
    _salvar_local_json(dados, page)


def obter_modos_potes_mes(page: ft.Page | None, mes: int | None, ano: int | None) -> dict:
    """Retorna overrides manuais de potes auto-ajustáveis (ex: {'1': {'modo': 'manual', 'valor': 1200}})."""
    chave_m = _chave_mes_sobra(mes, ano)
    if not chave_m:
        return {}
    sess_k = f"modos_potes_{chave_m}"
    if page is not None:
        val_s = session_get(page, sess_k)
        if isinstance(val_s, dict):
            return dict(val_s)
    mapa = _ler_local_json(page).get("modos_potes_por_mes")
    if isinstance(mapa, dict) and isinstance(mapa.get(chave_m), dict):
        res = dict(mapa[chave_m])
        if page is not None:
            session_set(page, sess_k, res)
        return res
    return {}


def salvar_modos_potes_mes_sync(
    page: ft.Page | None, modos: dict, mes: int | None, ano: int | None
) -> None:
    """Persiste overrides manuais de potes para o mês/ano."""
    chave_m = _chave_mes_sobra(mes, ano)
    if not chave_m:
        return
    limpo = dict(modos) if isinstance(modos, dict) else {}
    if page is not None:
        session_set(page, f"modos_potes_{chave_m}", limpo)
    dados = _ler_local_json(page)
    mapa = dados.get("modos_potes_por_mes")
    if not isinstance(mapa, dict):
        mapa = {}
    mapa[chave_m] = limpo
    dados["modos_potes_por_mes"] = mapa
    _salvar_local_json(dados, page)


def obter_pct_renda_extra(page: ft.Page | None, padrao: float | None = None) -> float | None:
    """Retorna % preferida para sugestões de Renda Extra (ou None para seguir slider / 20%)."""
    if page is not None:
        val_s = session_get(page, "pct_renda_extra", "__MISS__")
        if val_s is None:
            return None
        if isinstance(val_s, (int, float)) and not isinstance(val_s, bool):
            return round(max(0.0, min(100.0, float(val_s))), 1)
    local = _ler_local_json(page)
    if "pct_renda_extra" in local:
        raw = local["pct_renda_extra"]
        res = None if raw is None else (
            round(max(0.0, min(100.0, float(raw))), 1) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
        )
        if page is not None:
            session_set(page, "pct_renda_extra", res)
        return res
    return padrao


def salvar_pct_renda_extra_sync(page: ft.Page | None, pct: float | None) -> None:
    val = None if pct is None else round(max(0.0, min(100.0, float(pct))), 1)
    if page is not None:
        session_set(page, "pct_renda_extra", val)
    dados = _ler_local_json(page)
    dados["pct_renda_extra"] = val
    _salvar_local_json(dados, page)


def obter_dias_aporte_preferidos(page: ft.Page | None, padrao: list[int] | None = None) -> list[int]:
    """Retorna dias preferidos do mês para GPS de Aportes (fallback quando sem receitas no mês)."""
    default_list = list(padrao) if padrao else [5, 20, 30]
    if page is not None:
        val_s = session_get(page, "dias_aporte_preferidos")
        if isinstance(val_s, list) and val_s:
            return sorted({max(1, min(31, int(x))) for x in val_s if str(x).isdigit()}) or default_list
    local = _ler_local_json(page)
    val_l = local.get("dias_aporte_preferidos")
    if isinstance(val_l, list) and val_l:
        res = sorted({max(1, min(31, int(x))) for x in val_l if str(x).isdigit()}) or default_list
        if page is not None:
            session_set(page, "dias_aporte_preferidos", res)
        return res
    return default_list


def salvar_dias_aporte_preferidos_sync(page: ft.Page | None, dias: list[int]) -> list[int]:
    limpos = sorted({max(1, min(31, int(x))) for x in (dias or []) if str(x).strip().isdigit()})
    if not limpos:
        limpos = [5, 20, 30]
    if page is not None:
        session_set(page, "dias_aporte_preferidos", limpos)
    dados = _ler_local_json(page)
    dados["dias_aporte_preferidos"] = limpos
    _salvar_local_json(dados, page)
    return limpos


def obter_extras_dispensados(page: ft.Page | None, mes: int | None, ano: int | None) -> set[str]:
    """IDs de receitas extras já dispensadas ou aportadas no mês/ano."""
    chave_m = _chave_mes_sobra(mes, ano)
    if not chave_m:
        return set()
    sess_k = f"extras_dispensados_{chave_m}"
    if page is not None:
        val_s = session_get(page, sess_k)
        if isinstance(val_s, (list, tuple, set)):
            return {str(x) for x in val_s if str(x).strip()}
    mapa = _ler_local_json(page).get("extras_dispensados_por_mes")
    if isinstance(mapa, dict) and isinstance(mapa.get(chave_m), list):
        res = {str(x) for x in mapa[chave_m] if str(x).strip()}
        if page is not None:
            session_set(page, sess_k, sorted(res))
        return res
    return set()


def dispensar_renda_extra_sync(
    page: ft.Page | None, receita_id: str, mes: int | None, ano: int | None
) -> set[str]:
    """Marca uma receita extra como dispensada/tratada no mês/ano."""
    chave_m = _chave_mes_sobra(mes, ano)
    rid = str(receita_id or "").strip()
    if not chave_m or not rid:
        return obter_extras_dispensados(page, mes, ano)
    atual = obter_extras_dispensados(page, mes, ano)
    atual.add(rid)
    lista = sorted(atual)
    if page is not None:
        session_set(page, f"extras_dispensados_{chave_m}", lista)
    dados = _ler_local_json(page)
    mapa = dados.get("extras_dispensados_por_mes")
    if not isinstance(mapa, dict):
        mapa = {}
    mapa[chave_m] = lista
    dados["extras_dispensados_por_mes"] = mapa
    _salvar_local_json(dados, page)
    return atual


# =============================================================================
# CENTRAL DE ALERTAS (SININHO) — AVISOS DISPENSADOS / SILENCIADOS POR CICLO
# =============================================================================
def limpar_alertas_dispensados_expirados(
    mapa: Optional[dict[str, str]],
    referencia=None,
) -> dict[str, str]:
    """
    Remove chaves de alertas dispensados cuja data de expiração ISO (YYYY-MM-DD)
    já passou em relação à data de referência (padrão: hoje).
    """
    from datetime import date, datetime

    if not isinstance(mapa, dict):
        return {}

    if isinstance(referencia, datetime):
        hoje_ref = referencia.date()
    elif isinstance(referencia, date):
        hoje_ref = referencia
    else:
        hoje_ref = date.today()

    limpo: dict[str, str] = {}
    for chave, exp_raw in mapa.items():
        k = str(chave or "").strip()
        if not k:
            continue
        exp_str = str(exp_raw or "").strip()[:10]
        if not exp_str:
            continue
        try:
            exp_dt = date.fromisoformat(exp_str)
        except ValueError:
            continue
        if exp_dt >= hoje_ref:
            limpo[k] = exp_dt.isoformat()
    return limpo


def _chave_user_alertas(user_id: Optional[str]) -> str:
    uid = str(user_id or "").strip()
    return uid if uid else "_anon"


def obter_alertas_dispensados(
    page: Optional[ft.Page],
    user_id: Optional[str],
) -> dict[str, str]:
    """
    Retorna o mapa `{chave_ciclo: iso_expiracao}` de avisos dispensados ativos
    para o usuário (sessão -> JSON local), já higienizado contra chaves expiradas.
    """
    uid = _chave_user_alertas(user_id)
    sess_k = f"alertas_dispensados_{uid}"

    if page is not None:
        val_s = session_get(page, sess_k)
        if isinstance(val_s, dict):
            limpo = limpar_alertas_dispensados_expirados(val_s)
            if limpo != val_s:
                session_set(page, sess_k, limpo)
            return dict(limpo)

    dados = _ler_local_json(page)
    mapa_users = dados.get("alertas_dispensados_por_user")
    if isinstance(mapa_users, dict) and isinstance(mapa_users.get(uid), dict):
        bruto = mapa_users[uid]
        limpo = limpar_alertas_dispensados_expirados(bruto)
        if limpo != bruto:
            mapa_users[uid] = limpo
            dados["alertas_dispensados_por_user"] = mapa_users
            _salvar_local_json(dados, page)
        if page is not None:
            session_set(page, sess_k, limpo)
        return dict(limpo)

    return {}


def dispensar_alerta_ciclo(
    page: Optional[ft.Page],
    user_id: Optional[str],
    chave_ciclo: str,
    dias_validade: int = 35,
) -> dict[str, str]:
    """
    Registra um aviso como dispensado/silenciado naquele ciclo (por padrão 35 dias),
    persistindo em sessão, arquivo JSON local e SharedPreferences quando disponível.
    """
    from datetime import date, timedelta

    uid = _chave_user_alertas(user_id)
    chave = str(chave_ciclo or "").strip()
    atual = obter_alertas_dispensados(page, user_id)
    if not chave:
        return atual

    dias = max(1, int(dias_validade or 35))
    exp_iso = (date.today() + timedelta(days=dias)).isoformat()
    atual[chave] = exp_iso
    atual = limpar_alertas_dispensados_expirados(atual)

    sess_k = f"alertas_dispensados_{uid}"
    if page is not None:
        session_set(page, sess_k, dict(atual))

    dados = _ler_local_json(page)
    mapa_users = dados.get("alertas_dispensados_por_user")
    if not isinstance(mapa_users, dict):
        mapa_users = {}
    mapa_users[uid] = dict(atual)
    dados["alertas_dispensados_por_user"] = mapa_users
    _salvar_local_json(dados, page)

    if page is not None:
        async def _sync_sp():
            sp = _obter_sp(page)
            if sp:
                try:
                    await sp.set(sess_k, json.dumps(atual))
                except Exception:
                    pass

        try:
            loop = getattr(page, "loop", None)
            if isinstance(loop, asyncio.AbstractEventLoop) and loop.is_running() and hasattr(page, "run_task"):
                page.run_task(_sync_sp)
        except Exception:
            pass

    return dict(atual)


# =============================================================================
# MODO PRIVACIDADE DA HOME (OLHINHO) — ISOLADO POR SESSÃO
# =============================================================================
KEY_PRIVACY_MODE: str = "home_privacidade_oculta"
KEY_SIDEBAR_COLLAPSED: str = "sidebar_collapsed"


def obter_modo_privacidade(page: Optional[ft.Page]) -> bool:
    """Retorna True se o modo privacidade (mascarar valores monetários) está ativo na sessão."""
    if page is None:
        return False
    return bool(session_get(page, KEY_PRIVACY_MODE, False))


def salvar_modo_privacidade_sync(page: Optional[ft.Page], oculto: bool) -> bool:
    """Define o estado do modo privacidade isoladamente na sessão do usuário."""
    val = bool(oculto)
    if page is not None:
        session_set(page, KEY_PRIVACY_MODE, val)
    return val


def alternar_modo_privacidade(page: Optional[ft.Page]) -> bool:
    """Alterna o modo privacidade (olhinho) na sessão atual e retorna o novo estado."""
    novo = not obter_modo_privacidade(page)
    return salvar_modo_privacidade_sync(page, novo)


# =============================================================================
# SIDEBAR DESKTOP RECOLHIDA — ISOLADO POR SESSÃO (+ JSON LOCAL NO DESKTOP)
# =============================================================================
def obter_sidebar_recolhida(page: Optional[ft.Page]) -> bool:
    """
    Retorna True se a sidebar desktop está recolhida (~72px), False se expandida (~224px).
    Isolado por sessão (`page.session`), sempre iniciando expandido (`False`) ao abrir o app.
    """
    if page is None:
        return False
    val_sess = session_get(page, KEY_SIDEBAR_COLLAPSED, None)
    if isinstance(val_sess, bool):
        return val_sess
    return False


def salvar_sidebar_recolhida_sync(page: Optional[ft.Page], recolhida: bool) -> bool:
    """Persiste o estado recolhido da sidebar isoladamente na sessão ativa."""
    val = bool(recolhida)
    if page is not None:
        session_set(page, KEY_SIDEBAR_COLLAPSED, val)
    return val


def alternar_sidebar_recolhida(page: Optional[ft.Page]) -> bool:
    """Alterna o estado recolhido da sidebar desktop na sessão atual e retorna o novo estado."""
    novo = not obter_sidebar_recolhida(page)
    return salvar_sidebar_recolhida_sync(page, novo)


# =============================================================================
# CONFIGURAÇÃO MODULAR DA TELA INICIAL (DASHBOARD_WIDGET_REGISTRY)
# Persistida por usuário em page.session + SharedPreferences (+ JSON local no Desktop).
# =============================================================================
def _chave_user_home_widgets(page: Optional[ft.Page], user_id: Optional[str] = None) -> str:
    uid = str(user_id or "").strip()
    if not uid and page is not None:
        uid = str(session_get(page, "auth_user_id", "") or session_get(page, "auth_email", "") or "").strip()
    return uid or "default"


def obter_config_home_widgets(
    page: Optional[ft.Page],
    padrao: list[dict],
    user_id: Optional[str] = None,
) -> list[dict]:
    """
    Recupera a lista ordenada e visibilidade dos cards da Home para o usuário/sessão.
    Cada item tem formato {'id': str, 'enabled': bool}.
    """
    uid = _chave_user_home_widgets(page, user_id)
    sess_k = f"home_widgets_cfg_{uid}"

    if page is not None:
        val_s = session_get(page, sess_k)
        if isinstance(val_s, list) and val_s:
            return [dict(item) for item in val_s if isinstance(item, dict) and item.get("id")]

    local = _ler_local_json(page)
    mapa = local.get("home_widgets_por_user")
    if isinstance(mapa, dict) and isinstance(mapa.get(uid), list) and mapa[uid]:
        res = [dict(item) for item in mapa[uid] if isinstance(item, dict) and item.get("id")]
        if page is not None and res:
            session_set(page, sess_k, res)
        if res:
            return res

    return [dict(item) for item in padrao]


def salvar_config_home_widgets_sync(
    page: Optional[ft.Page],
    config: list[dict],
    user_id: Optional[str] = None,
) -> list[dict]:
    """Salva de forma síncrona a configuração modular dos cards da Home isolada por usuário."""
    uid = _chave_user_home_widgets(page, user_id)
    sess_k = f"home_widgets_cfg_{uid}"
    limpo = [
        {"id": str(item["id"]), "enabled": bool(item.get("enabled", True))}
        for item in (config or [])
        if isinstance(item, dict) and item.get("id")
    ]
    if page is not None:
        session_set(page, sess_k, limpo)

    dados = _ler_local_json(page)
    mapa = dados.get("home_widgets_por_user")
    if not isinstance(mapa, dict):
        mapa = {}
    mapa[uid] = limpo
    dados["home_widgets_por_user"] = mapa
    _salvar_local_json(dados, page)

    if page is not None:
        async def _sync_sp():
            sp = _obter_sp(page)
            if sp:
                try:
                    await sp.set(sess_k, json.dumps(limpo))
                except Exception:
                    pass

        try:
            loop = getattr(page, "loop", None)
            if isinstance(loop, asyncio.AbstractEventLoop) and loop.is_running() and hasattr(page, "run_task"):
                page.run_task(_sync_sp)
        except Exception:
            pass

    return limpo


async def salvar_config_home_widgets(
    page: Optional[ft.Page],
    config: list[dict],
    user_id: Optional[str] = None,
) -> list[dict]:
    """Salva a configuração modular dos cards da Home também de forma assíncrona no SharedPreferences."""
    limpo = salvar_config_home_widgets_sync(page, config, user_id=user_id)
    if page is not None:
        uid = _chave_user_home_widgets(page, user_id)
        sess_k = f"home_widgets_cfg_{uid}"
        sp = _obter_sp(page)
        if sp:
            try:
                await sp.set(sess_k, json.dumps(limpo))
            except Exception:
                pass
    return limpo


# =============================================================================
# PLANO DE ONDAS — FALLBACK LOCAL & SESSÃO ISOLADA POR USUÁRIO
# =============================================================================

def _clamp_dias_ponte_virada(dias: int | None, padrao: int = 3) -> int:
    try:
        v = int(dias if dias is not None else padrao)
    except (TypeError, ValueError):
        v = padrao
    return max(1, min(5, v))


def obter_ondas_config_local(
    page: Optional[ft.Page],
    ano: int,
    mes: int,
    user_id: Optional[str] = None,
) -> dict:
    """
    Lê a configuração local/sessão do Plano de Ondas para (user_id, ano, mes):
    {
        "alocacoes_manuais": dict[str, str],
        "ponte_virada_ativa": bool,
        "ponte_virada_dias": int (1..5),
    }
    Isolado por usuário e por sessão (multi-usuário Web seguro).
    """
    uid = _chave_user_home_widgets(page, user_id)
    chave_m = f"{int(ano):04d}-{int(mes):02d}"
    sess_k = f"ondas_cfg_{uid}_{chave_m}"
    padrao = {
        "alocacoes_manuais": {},
        "ponte_virada_ativa": False,
        "ponte_virada_dias": 3,
    }

    if page is not None:
        val_sess = session_get(page, sess_k)
        if isinstance(val_sess, dict):
            alocs = val_sess.get("alocacoes_manuais")
            return {
                "alocacoes_manuais": dict(alocs) if isinstance(alocs, dict) else {},
                "ponte_virada_ativa": bool(val_sess.get("ponte_virada_ativa", False)),
                "ponte_virada_dias": _clamp_dias_ponte_virada(val_sess.get("ponte_virada_dias", 3)),
            }

    local = _ler_local_json(page)
    mapa_users = local.get("ondas_config_por_user")
    if isinstance(mapa_users, dict):
        mapa_mes = mapa_users.get(uid)
        if isinstance(mapa_mes, dict) and isinstance(mapa_mes.get(chave_m), dict):
            raw = mapa_mes[chave_m]
            alocs = raw.get("alocacoes_manuais")
            cfg = {
                "alocacoes_manuais": dict(alocs) if isinstance(alocs, dict) else {},
                "ponte_virada_ativa": bool(raw.get("ponte_virada_ativa", False)),
                "ponte_virada_dias": _clamp_dias_ponte_virada(raw.get("ponte_virada_dias", 3)),
            }
            if page is not None:
                session_set(page, sess_k, cfg)
            return cfg

    return padrao


def salvar_ondas_config_local_sync(
    page: Optional[ft.Page],
    ano: int,
    mes: int,
    alocacoes_manuais: Optional[dict] = None,
    ponte_virada_ativa: Optional[bool] = None,
    ponte_virada_dias: Optional[int] = None,
    user_id: Optional[str] = None,
) -> dict:
    """
    Salva de forma síncrona a configuração do Plano de Ondas (alocações manuais e
    Ponte da Virada) isolada por usuário e mês/ano na sessão e no JSON local.
    """
    atual = obter_ondas_config_local(page, ano, mes, user_id=user_id)
    novo_alocs = (
        {str(k): str(v) for k, v in alocacoes_manuais.items() if k and v}
        if isinstance(alocacoes_manuais, dict)
        else dict(atual.get("alocacoes_manuais") or {})
    )
    nova_ativa = (
        bool(ponte_virada_ativa)
        if ponte_virada_ativa is not None
        else bool(atual.get("ponte_virada_ativa", False))
    )
    novos_dias = (
        _clamp_dias_ponte_virada(ponte_virada_dias)
        if ponte_virada_dias is not None
        else _clamp_dias_ponte_virada(atual.get("ponte_virada_dias", 3))
    )
    cfg = {
        "alocacoes_manuais": novo_alocs,
        "ponte_virada_ativa": nova_ativa,
        "ponte_virada_dias": novos_dias,
    }

    uid = _chave_user_home_widgets(page, user_id)
    chave_m = f"{int(ano):04d}-{int(mes):02d}"
    sess_k = f"ondas_cfg_{uid}_{chave_m}"
    if page is not None:
        session_set(page, sess_k, cfg)

    dados = _ler_local_json(page)
    mapa_users = dados.get("ondas_config_por_user")
    if not isinstance(mapa_users, dict):
        mapa_users = {}
    mapa_mes = mapa_users.get(uid)
    if not isinstance(mapa_mes, dict):
        mapa_mes = {}
    mapa_mes[chave_m] = cfg
    mapa_users[uid] = mapa_mes
    dados["ondas_config_por_user"] = mapa_users
    _salvar_local_json(dados, page)
    return cfg


def obter_ondas_alocacoes(
    page: Optional[ft.Page],
    ano: int,
    mes: int,
    user_id: Optional[str] = None,
) -> dict[str, str]:
    """Retorna o mapa item_chave -> onda_id salvo localmente/na sessão para o mês."""
    return dict(obter_ondas_config_local(page, ano, mes, user_id=user_id).get("alocacoes_manuais") or {})


def salvar_ondas_alocacoes_sync(
    page: Optional[ft.Page],
    ano: int,
    mes: int,
    alocacoes: dict,
    user_id: Optional[str] = None,
) -> dict[str, str]:
    """Salva o mapa item_chave -> onda_id localmente/na sessão para o mês."""
    cfg = salvar_ondas_config_local_sync(page, ano, mes, alocacoes_manuais=alocacoes, user_id=user_id)
    return dict(cfg.get("alocacoes_manuais") or {})


def obter_ponte_virada_config(
    page: Optional[ft.Page],
    ano: int,
    mes: int,
    user_id: Optional[str] = None,
) -> dict:
    """Retorna {'ativa': bool, 'dias': int} da Ponte da Virada para o mês."""
    cfg = obter_ondas_config_local(page, ano, mes, user_id=user_id)
    return {
        "ativa": bool(cfg.get("ponte_virada_ativa", False)),
        "dias": _clamp_dias_ponte_virada(cfg.get("ponte_virada_dias", 3)),
    }


def salvar_ponte_virada_config_sync(
    page: Optional[ft.Page],
    ano: int,
    mes: int,
    ativa: bool,
    dias: int = 3,
    user_id: Optional[str] = None,
) -> dict:
    """Salva {'ativa': bool, 'dias': int} da Ponte da Virada para o mês."""
    cfg = salvar_ondas_config_local_sync(
        page,
        ano,
        mes,
        ponte_virada_ativa=bool(ativa),
        ponte_virada_dias=_clamp_dias_ponte_virada(dias),
        user_id=user_id,
    )
    return {
        "ativa": bool(cfg.get("ponte_virada_ativa", False)),
        "dias": _clamp_dias_ponte_virada(cfg.get("ponte_virada_dias", 3)),
    }
