"""






























DemBase v3 — services/supabase_client.py















ÚNICO ponto de contato com o Supabase. Nenhuma view importa a lib diretamente.















Encapsula: Auth, CRUD de todas as tabelas e chamadas RPC.






























"""















import os















import time















import asyncio















from typing import Any, Callable, Optional, Dict, List, Union















import ssl















import httpx















import httpx._config















import httpx._transports.default















from dotenv import load_dotenv































# Garante compatibilidade SSL nativa do Windows para httpx e Supabase















try:















    def _criar_ssl_context_nativo(*args, **kwargs):















        return ssl.create_default_context()































    httpx.create_ssl_context = _criar_ssl_context_nativo















    if hasattr(httpx, "_config"):















        httpx._config.create_ssl_context = _criar_ssl_context_nativo















    if hasattr(httpx, "_transports") and hasattr(httpx._transports, "default"):















        httpx._transports.default.create_ssl_context = _criar_ssl_context_nativo















except Exception:















    pass































from supabase import create_client, Client































load_dotenv()































from core import security as _sec

_DEFAULT_URL = "https://ieljnrkxxopqzpnlodfk.supabase.co"
_DEFAULT_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImllbGpucmt4eG9wcXpwbmxvZGZrIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTAyMjUzNjQsImV4cCI6MjEwNTgwMTM2NH0.0mAJi0XgEJmjmLu3TrsDoKjVkejHZ3aof8dBhnZIzV0"

_URL_ENV = (os.environ.get("SUPABASE_URL") or "").strip()
_KEY_ENV = (os.environ.get("SUPABASE_KEY") or "").strip()

if _sec.eh_modo_web():
    _URL = _URL_ENV
    _KEY = _KEY_ENV
    if not _URL or not _KEY:
        raise EnvironmentError(
            "SUPABASE_URL e SUPABASE_KEY são obrigatórios em modo Web."
        )
else:
    _URL = _URL_ENV or _DEFAULT_URL
    _KEY = _KEY_ENV or _DEFAULT_KEY
    if not _URL or not _KEY:
        raise EnvironmentError(
            "Credenciais do Supabase não encontradas. "
            "Verifique o arquivo .env (SUPABASE_URL e SUPABASE_KEY)."
        )


def _criar_cliente_supabase_isolado() -> Client:
    """Cria uma instância dedicada de Supabase Client (JWT/GoTrue isolados por sessão)."""
    cliente = create_client(_URL, _KEY)
    _blindar_refresh_token(cliente)
    return cliente


def _blindar_refresh_token(cliente) -> None:
    """
    Serializa `_call_refresh_token` do GoTrue por cliente (= por sessão Flet).
    Expõe `_dembase_reset_refresh()` para limpar o estado de debounce no logout.
    """
    import threading as _th

    try:
        auth = cliente.auth
        original = getattr(auth, "_call_refresh_token", None)
        if original is None or getattr(original, "_dembase_blindado", False):
            return
        trava = _th.RLock()
        ultimo: dict = {"entrada": None, "saida": None}

        def _refresh_serializado(refresh_token):
            with trava:
                if refresh_token and refresh_token == ultimo["entrada"] and ultimo["saida"] is not None:
                    return ultimo["saida"]
                sessao = original(refresh_token)
                ultimo["entrada"], ultimo["saida"] = refresh_token, sessao
                return sessao

        def _reset_debounce():
            with trava:
                ultimo["entrada"] = None
                ultimo["saida"] = None

        _refresh_serializado._dembase_blindado = True  # type: ignore[attr-defined]
        _refresh_serializado._dembase_reset = _reset_debounce  # type: ignore[attr-defined]
        auth._call_refresh_token = _refresh_serializado
    except Exception:
        pass


_sec.registrar_client_factory(_criar_cliente_supabase_isolado)


class _SessionAwareSupabaseProxy:
    """
    Proxy transparente que roteia todas as operações para o `Client` Supabase
    isolado da sessão Flet ativa (`ContextVar`), eliminando compartilhamento
    de JWT/sessão entre usuários simultâneos no modo web.
    """

    def _client(self) -> Client:
        return _sec.obter_sessao_ativa().supabase_client

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client(), name)

    def __repr__(self) -> str:
        return f"<SessionAwareSupabaseProxy session={_sec.obter_sessao_ativa().session_id}>"


class _SessionAwareCacheProxy(dict):
    """
    Proxy de dicionário que roteia o cache em RAM para `obter_sessao_ativa().cache_ram`,
    mantendo 100% de compatibilidade com `isinstance(_CACHE_RAM, dict)` e isolando
    completamente os dados em memória entre sessões simultâneas.
    """

    def _backing(self) -> dict[str, Any]:
        return _sec.obter_sessao_ativa().cache_ram

    def __getitem__(self, key):
        with _sec.obter_sessao_ativa().lock:
            return self._backing()[key]

    def __setitem__(self, key, value):
        with _sec.obter_sessao_ativa().lock:
            self._backing()[key] = value

    def __delitem__(self, key):
        with _sec.obter_sessao_ativa().lock:
            del self._backing()[key]

    def __contains__(self, key):
        with _sec.obter_sessao_ativa().lock:
            return key in self._backing()

    def __iter__(self):
        with _sec.obter_sessao_ativa().lock:
            return iter(list(self._backing().keys()))

    def __len__(self):
        with _sec.obter_sessao_ativa().lock:
            return len(self._backing())

    def __bool__(self):
        with _sec.obter_sessao_ativa().lock:
            return bool(self._backing())

    def get(self, key, default=None):
        with _sec.obter_sessao_ativa().lock:
            return self._backing().get(key, default)

    def pop(self, key, *args):
        with _sec.obter_sessao_ativa().lock:
            return self._backing().pop(key, *args)

    def keys(self):
        with _sec.obter_sessao_ativa().lock:
            return list(self._backing().keys())

    def values(self):
        with _sec.obter_sessao_ativa().lock:
            return list(self._backing().values())

    def items(self):
        with _sec.obter_sessao_ativa().lock:
            return list(self._backing().items())

    def clear(self):
        with _sec.obter_sessao_ativa().lock:
            self._backing().clear()

    def update(self, *args, **kwargs):
        with _sec.obter_sessao_ativa().lock:
            self._backing().update(*args, **kwargs)

    def setdefault(self, key, default=None):
        with _sec.obter_sessao_ativa().lock:
            return self._backing().setdefault(key, default)


def _sanitizar_payload_update(dados: dict) -> dict:
    """Remove chaves de ownership imutáveis (`id`, `user_id`, `perfil_id`) para defesa Anti-IDOR."""
    payload = dict(dados or {})
    payload.pop("user_id", None)
    payload.pop("perfil_id", None)
    payload.pop("id", None)
    return payload


def _exigir_user_id() -> str:
    """Retorna o `user_id` da sessão autenticada no servidor; falha fechado (`PermissionError`) se ausente."""
    user = usuario_atual()
    uid = str(getattr(user, "id", "") or "").strip() if user else ""
    if not uid:
        raise PermissionError("Sessão autenticada obrigatória para esta operação.")
    return uid


def _aplicar_filtro_dono(query):
    """Adiciona `.eq('user_id', uid)` como defesa em profundidade (fail-closed além do RLS)."""
    uid = _exigir_user_id()
    return query.eq("user_id", uid)


def _forcar_owner_payload(payload: dict, *, incluir_perfil_id: bool = False) -> str:
    """Sobrescreve `user_id` (e opcionalmente `perfil_id`) com o usuário autenticado (Anti-IDOR)."""
    uid = _exigir_user_id()
    payload["user_id"] = uid
    if incluir_perfil_id:
        payload["perfil_id"] = uid
    return uid


_FILTROS_LANCAMENTOS_PERMITIDOS = frozenset({
    "tipo",
    "subtipo",
    "status",
    "conta_id",
    "destino_id",
    "cartao_id",
    "fatura_id",
    "categoria_id",
    "subcategoria_id",
    "pote_id",
    "caixinha_id",
    "membro_id",
    "regra",
    "forma_movimentacao",
    "serie_id",
    "recorrente_id",
    "tipo_recorrencia",
    "is_emprestimo",
    "is_reembolso",
    "emprestimo_origem_id",
    "fonte_importacao",
    "perfil_trabalho_id",
})

_MAX_PARCELAS_RECORRENCIA = 240
_MAX_LOTE_LANCAMENTOS = 200
_PROVEDORES_OAUTH_PERMITIDOS = frozenset({"google", "apple", "github", "azure"})


def _validar_url_segura(url: str, *, exigir_https_web: bool = False) -> str:
    """Valida esquema http/https em URLs externas (anti-open-redirect / anti-file://)."""
    from urllib.parse import urlparse
    u = str(url or "").strip()
    if not u or any(ch in u for ch in ("\r", "\n", "\x00")):
        raise ValueError("URL inválida.")
    parsed = urlparse(u)
    esquemas = ("https",) if (exigir_https_web and _sec.eh_modo_web()) else ("https", "http")
    if parsed.scheme.lower() not in esquemas or not parsed.netloc:
        raise ValueError("URL com esquema ou destino não permitido.")
    return u


def _validar_valor_payload(
    valor: Any,
    *,
    permitir_zero: bool = False,
    permitir_negativo: bool = False,
    maximo: float = 1e11,
    nome_campo: str = "Valor",
) -> float:
    return _sec.validar_valor_monetario(
        valor,
        permitir_zero=permitir_zero,
        permitir_negativo=permitir_negativo,
        maximo=maximo,
        nome_campo=nome_campo,
    )


def _validar_payload_lancamento(payload: dict, *, parcial: bool = False) -> None:
    """Valida integridade financeira de payloads de lançamento (valor, datas, auto-transferência)."""
    if not parcial or ("valor" in payload and payload["valor"] is not None):
        if "valor" in payload and payload["valor"] is not None:
            payload["valor"] = _validar_valor_payload(
                payload["valor"],
                permitir_zero=False,
                permitir_negativo=False,
                nome_campo="Valor do lançamento",
            )
    for campo_dt in ("data", "data_vencimento", "data_pagamento"):
        if campo_dt in payload and payload[campo_dt] is not None and str(payload[campo_dt]).strip():
            raw_dt = payload[campo_dt]
            dt_str = raw_dt.isoformat()[:10] if hasattr(raw_dt, "isoformat") else str(raw_dt).strip()[:10]
            payload[campo_dt] = _sec.validar_data_iso(dt_str, obrigatorio=True, nome_campo=campo_dt)
    cta = str(payload.get("conta_id") or "").strip()
    dst = str(payload.get("destino_id") or "").strip()
    if cta and dst and cta == dst:
        raise ValueError("A conta de origem e a conta de destino não podem ser iguais.")


def _log_aviso(prefixo: str, ex: Exception) -> None:
    print(f"{prefixo}: {_sec.sanitizar_mensagem_log(ex)}")


supabase: Client = _SessionAwareSupabaseProxy()  # type: ignore[assignment]































# =============================================================================















# SISTEMA DE CACHE EM MEMÓRIA (RAM) E EXECUÇÃO ASSÍNCRONA SEM UI BLOCKING















# =============================================================================















_CACHE_RAM: dict[str, Any] = _SessionAwareCacheProxy()































TTL_CADASTROS_BASE = 600.0   # 10 minutos para potes, categorias, contas e cartões
TTL_RESUMO_POTES   = 120.0   # 2 minutos para potes do período
TTL_DADOS_VOLATEIS = 90.0    # 90 segundos para calendário, resumos de período e faturas


def _visao_cache_key() -> str:
    """Chave determinística `(user_id|visao_ativa)` isolada por sessão para particionar caches."""
    try:
        ctx = _sec.obter_sessao_ativa()
        visao = getattr(ctx, "visao_membros_chave", "casa") or "casa"
    except Exception:
        visao = "casa"
    try:
        u = usuario_atual()
        uid = str(u.id) if (u and getattr(u, "id", None)) else "anon"
    except Exception:
        uid = "anon"
    return f"{uid}|{visao}"


def _executar_paralelo_sessao(tarefas: dict[str, Callable[[], Any]], max_workers: int = 4) -> dict[str, Any]:
    """Executa consultas independentes em paralelo preservando o ContextVar da sessão."""
    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    if not tarefas:
        return {}
    if len(tarefas) == 1:
        k, fn = next(iter(tarefas.items()))
        try:
            return {k: fn()}
        except Exception:
            return {k: None}
    out: dict[str, Any] = {}
    with ThreadPoolExecutor(
        max_workers=max(1, min(int(max_workers), len(tarefas))),
        thread_name_prefix="dembase-sb",
    ) as pool:
        futs = {
            k: pool.submit(contextvars.copy_context().run, fn)
            for k, fn in tarefas.items()
        }
        for k, fut in futs.items():
            try:
                out[k] = fut.result()
            except Exception:
                out[k] = None
    return out


_COLS_PERFIS = "id, nome, criado_em, renda_referencia"
_COLS_CONTAS = (
    "id, perfil_id, user_id, membro_id, nome, tipo_conta, banco, cor, icone, "
    "saldo_inicial, saldo_atual, saldo_previsto, ativo, criado_em"
)
_COLS_CATEGORIAS = "id, perfil_id, user_id, nome, tipo, cor, icone, ativo, criado_em"
_COLS_SUBCATEGORIAS = "id, categoria_id, user_id, nome, cor, ativo, criado_em, categorias(nome)"
_COLS_CARTOES = (
    "id, user_id, membro_id, nome, bandeira, cor, icone, limite_total, limite_disponivel, "
    "dia_vencimento, dia_fechamento, conta_debito_id, conta_id, ultimos_digitos, "
    "cor_primaria, cor_secundaria, cor_terciaria, ativo, criado_em, atualizado_em"
)
_COLS_FATURAS_COM_CARTAO = (
    "id, cartao_id, user_id, mes, ano, valor_total, valor_pago, data_fechamento, "
    "data_vencimento, status, conta_pagamento_id, data_pagamento, pagamento_lancamento_id, "
    "criado_em, atualizado_em, "
    "cartoes(nome, bandeira, cor, limite_total, limite_disponivel, dia_fechamento, dia_vencimento, conta_debito_id)"
)
_COLS_LANCAMENTOS_BASE = (
    "id, perfil_id, user_id, tipo, subtipo, forma_movimentacao, conta_id, categoria_id, "
    "subcategoria_id, destino_id, cartao_id, fatura_id, pote_id, caixinha_id, membro_id, "
    "valor, data, data_vencimento, data_pagamento, competencia_mes, hora, descricao, status, "
    "parcela_atual, total_parcelas, fatura, regra, serie_id, recorrente_id, tipo_recorrencia, "
    "lancamento_pai_id, external_id, fonte_importacao, perfil_trabalho_id, fonte_trabalho_id, "
    "data_trabalho, abater_ao_confirmar, provisao_origem_id, valor_personalizado, "
    "is_emprestimo, is_reembolso, emprestimo_pessoa, emprestimo_origem_id, criado_em, atualizado_em"
)
_COLS_RECORRENTES = (
    "id, user_id, conta_id, cartao_id, categoria_id, subcategoria_id, tipo, forma_movimentacao, "
    "valor, descricao, regra, frequencia, dia_vencimento, data_inicio, data_fim, ultimo_lancamento, "
    "ativo, criado_em, subtipo, status_padrao, hora, modo, quantidade, pote_id, caixinha_id, "
    "abater_ao_confirmar, contas(nome), categorias(nome,cor), cartoes(nome)"
)
_COLS_MEMBROS = "id, user_id, nome, cor, icone, principal, ativo, ordem, criado_em, atualizado_em"
_COLS_CAIXINHA_MOVS = (
    "id, caixinha_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, "
    "descricao, data, criado_em, lancamento_id"
)
_COLS_DEMBOX_FATURA_MOVS = (
    "id, user_id, caixinha_id, membro_id, tipo, valor, data_prevista, status, "
    "efetivado_em, fatura_id, grupo_id, descricao, criado_em, conta_id, lancamento_id"
)
_COLS_COFRES_MOVS = (
    "id, cofre_id, user_id, tipo, valor, saldo_anterior, saldo_posterior, descricao, "
    "data, conta_origem_id, lancamento_id, criado_em, cofres_investimento(nome, tipo, cor, icone)"
)


def obter_cache(chave: str, subchave: Any = None) -> Any | None:
    """Recupera dados em memória se válidos e dentro do TTL (thread-safe por sessão, LRU)."""
    agora = time.monotonic()
    with _sec.obter_sessao_ativa().lock:
        if subchave is not None:
            subdict = _CACHE_RAM.get(chave)
            if isinstance(subdict, dict) and subchave in subdict:
                item = subdict[subchave]
                if isinstance(item, dict) and agora < item.get("expira_em", 0.0):
                    _sec.touch_lru_key(subdict, subchave)
                    return item.get("dados")
                subdict.pop(subchave, None)
            return None
        item = _CACHE_RAM.get(chave)
        if isinstance(item, dict) and item.get("dados") is not None:
            if agora < item.get("expira_em", 0.0):
                return item.get("dados")
        return None


def salvar_cache(
    chave: str,
    dados: Any,
    subchave: Any = None,
    ttl: float = TTL_CADASTROS_BASE,
    max_entries: int | None = None,
) -> None:
    """Armazena dados em memória com TTL calculado e eviction LRU (thread-safe por sessão)."""
    expira_em = time.monotonic() + ttl
    with _sec.obter_sessao_ativa().lock:
        if subchave is not None:
            if chave not in _CACHE_RAM or not isinstance(_CACHE_RAM[chave], dict):
                _CACHE_RAM[chave] = {}
            subdict = _CACHE_RAM[chave]
            subdict[subchave] = {"dados": dados, "expira_em": expira_em}
            _sec.touch_lru_key(subdict, subchave)
            limite = int(max_entries or _sec.MAX_SESSION_CACHE_ENTRIES_PERIOD)
            _sec.evict_lru_dict(subdict, max_entries=limite)
        else:
            _CACHE_RAM[chave] = {"dados": dados, "expira_em": expira_em}


def invalidar_cache(tipo: str | None = None) -> None:
    """Invalida cirurgicamente por domínio ou totalmente o cache em memória (thread-safe por sessão)."""
    ctx = _sec.obter_sessao_ativa()
    with ctx.lock:
        if tipo in ("potes", "metas"):
            _CACHE_RAM["potes"] = {"dados": None, "expira_em": 0.0}
            _CACHE_RAM["potes_resumo"].clear()
            _CACHE_RAM.pop("caixa_livre_config", None)
            ctx.potes_ui_cache.clear()
        elif tipo == "categorias":
            _CACHE_RAM["categorias"] = {"dados": None, "expira_em": 0.0}
            _CACHE_RAM["categorias_por_tipo"].clear()
            _CACHE_RAM["subcategorias"].clear()
        elif tipo == "contas":
            _CACHE_RAM["contas"] = {"dados": None, "expira_em": 0.0}
            _CACHE_RAM.pop("resumo_contas", None)
            _CACHE_RAM.pop("lista_contas_resumo", None)
            _CACHE_RAM.pop("dashboard_periodo", None)
            _CACHE_RAM.pop("calendario", None)
        elif tipo == "cartoes":
            _CACHE_RAM["cartoes"] = {"dados": None, "expira_em": 0.0}
            _CACHE_RAM.pop("faturas", None)
            _CACHE_RAM.pop("faturas_opcoes", None)
            _CACHE_RAM.pop("boxes_fatura", None)
            _CACHE_RAM.pop("resumo_cartoes", None)
            _CACHE_RAM.pop("trabalho_painel", None)
            _CACHE_RAM.pop("trabalho_dashboard", None)
        elif tipo == "lancamentos":
            _CACHE_RAM["potes_resumo"].clear()
            ctx.potes_ui_cache.clear()
            _CACHE_RAM["contas"] = {"dados": None, "expira_em": 0.0}
            _CACHE_RAM["cartoes"] = {"dados": None, "expira_em": 0.0}
            _CACHE_RAM["caixinhas"] = {}
            _CACHE_RAM.pop("resumo_caixinhas", None)
            _CACHE_RAM.pop("caixinhas_opcoes", None)
            _CACHE_RAM.pop("boxes_fatura", None)
            _CACHE_RAM.pop("faturas", None)
            _CACHE_RAM.pop("faturas_opcoes", None)
            _CACHE_RAM.pop("resumo_cartoes", None)
            _CACHE_RAM.pop("resumo_contas", None)
            _CACHE_RAM.pop("lista_contas_resumo", None)
            _CACHE_RAM.pop("calendario", None)
            _CACHE_RAM.pop("dashboard_periodo", None)
            _CACHE_RAM.pop("balanco_meses", None)
            _CACHE_RAM.pop("lancamentos", None)
            _CACHE_RAM.pop("trabalho_painel", None)
            _CACHE_RAM.pop("trabalho_dashboard", None)
            ctx.alertas_cache["brutos"] = None
            ctx.alertas_cache["expira"] = 0.0
        elif tipo in ("caixinhas", "resumo_caixinhas"):
            _CACHE_RAM["caixinhas"] = {}
            _CACHE_RAM.pop("caixinhas_opcoes", None)
            _CACHE_RAM.pop("resumo_caixinhas", None)
            _CACHE_RAM.pop("boxes_fatura", None)
            _CACHE_RAM["potes_resumo"].clear()
            ctx.potes_ui_cache.clear()
        elif tipo == "faturas":
            _CACHE_RAM.pop("faturas", None)
            _CACHE_RAM.pop("faturas_opcoes", None)
            _CACHE_RAM.pop("boxes_fatura", None)
            _CACHE_RAM.pop("resumo_cartoes", None)
            _CACHE_RAM.pop("calendario", None)
            _CACHE_RAM.pop("dashboard_periodo", None)
        elif tipo == "subcategorias":
            if isinstance(_CACHE_RAM.get("subcategorias"), dict):
                _CACHE_RAM["subcategorias"].clear()
            else:
                _CACHE_RAM["subcategorias"] = {}
        elif tipo == "perfil":
            _CACHE_RAM["perfil"] = {"dados": None, "expira_em": 0.0}
        elif tipo in ("dashboard", "potes_resumo"):
            _CACHE_RAM["potes_resumo"].clear()
            ctx.potes_ui_cache.clear()
            _CACHE_RAM.pop("dashboard_periodo", None)
            _CACHE_RAM.pop("calendario", None)
            _CACHE_RAM.pop("balanco_meses", None)
            _CACHE_RAM.pop("trabalho_dashboard", None)
        elif tipo in ("perfis_trabalho", "trabalho"):
            _CACHE_RAM.pop("perfis_trabalho", None)
            _CACHE_RAM.pop("trabalho_fontes", None)
            _CACHE_RAM.pop("trabalho_painel", None)
            _CACHE_RAM.pop("trabalho_dashboard", None)
        elif tipo == "calendario":
            _CACHE_RAM.pop("calendario", None)
            _CACHE_RAM.pop("trabalho_painel", None)
        elif tipo in ("ondas", "ondas_config"):
            _CACHE_RAM.pop("ondas_config", None)
        elif tipo == "alertas":
            ctx.alertas_cache["brutos"] = None
            ctx.alertas_cache["expira"] = 0.0
        elif tipo == "recorrentes":
            _CACHE_RAM.pop("recorrentes", None)
        elif tipo == "visao_ativa":
            _CACHE_RAM.pop("visao_ativa", None)
        elif tipo in ("cofres", "investimentos") or (tipo and str(tipo).startswith("cofres_investimento")):
            for k_cf in [
                k for k in list(_CACHE_RAM.keys())
                if str(k).startswith("cofres_investimento") or k == "cofres_config"
            ]:
                _CACHE_RAM.pop(k_cf, None)
        elif tipo and tipo in _CACHE_RAM:
            val_c = _CACHE_RAM.get(tipo)
            if isinstance(val_c, dict) and "expira_em" in val_c:
                _CACHE_RAM[tipo] = {"dados": None, "expira_em": 0.0}
            elif isinstance(val_c, dict):
                val_c.clear()
            else:
                _CACHE_RAM.pop(tipo, None)
        elif tipo is None:
            for k_dyn in [
                k for k in list(_CACHE_RAM.keys())
                if str(k).startswith("cofres_investimento")
                or k in (
                    "membros",
                    "caixa_livre_config",
                    "caixinhas_opcoes",
                    "resumo_caixinhas",
                    "boxes_fatura",
                    "faturas",
                    "faturas_opcoes",
                    "resumo_cartoes",
                    "resumo_contas",
                    "lista_contas_resumo",
                    "dashboard_periodo",
                    "balanco_meses",
                    "recorrentes",
                    "cofres_config",
                    "visao_ativa",
                    "lancamentos",
                    "perfis_trabalho",
                    "trabalho_fontes",
                    "trabalho_painel",
                    "trabalho_dashboard",
                    "calendario",
                    "ondas_config",
                )
            ]:
                _CACHE_RAM.pop(k_dyn, None)
            _CACHE_RAM["caixinhas"] = {}
            _CACHE_RAM["potes"] = {"dados": None, "expira_em": 0.0}
            _CACHE_RAM["potes_resumo"].clear()
            _CACHE_RAM["categorias"] = {"dados": None, "expira_em": 0.0}
            _CACHE_RAM["categorias_por_tipo"].clear()
            _CACHE_RAM["subcategorias"].clear()
            _CACHE_RAM["contas"] = {"dados": None, "expira_em": 0.0}
            _CACHE_RAM["cartoes"] = {"dados": None, "expira_em": 0.0}
            _CACHE_RAM["perfil"] = {"dados": None, "expira_em": 0.0}
            ctx.potes_ui_cache.clear()
            ctx.alertas_cache["brutos"] = None
            ctx.alertas_cache["expira"] = 0.0
            ctx.inbox_cache["pendentes"] = None
            ctx.inbox_cache["pendentes_expira"] = 0.0
            ctx.inbox_cache["contagem"] = None
            ctx.inbox_cache["contagem_expira"] = 0.0

        # Invalidação cirúrgica do snapshot do Dashboard (preserva cofres/investimentos/categorias/subcategorias/recorrentes)
        if (
            tipo is None
            or tipo in (
                "dashboard",
                "lancamentos",
                "caixinhas",
                "resumo_caixinhas",
                "potes",
                "metas",
                "potes_resumo",
                "cartoes",
                "faturas",
                "contas",
                "calendario",
                "perfil",
                "membros",
                "perfis_trabalho",
                "trabalho",
                "ondas",
                "ondas_config",
                "alertas",
                "visao_ativa",
            )
        ):
            _snaps_dash = _CACHE_RAM.get("dashboard_snapshots")
            if isinstance(_snaps_dash, dict):
                _snaps_dash.clear()
            _CACHE_RAM["_dashboard_cache_epoch"] = int(_CACHE_RAM.get("_dashboard_cache_epoch") or 0) + 1















































def aquecer_cache() -> None:
    """Pré-carrega todos os cadastros base (incluindo os do modal Novo Lançamento) em paralelo sem travar a interface."""
    import contextvars
    import threading
    from concurrent.futures import ThreadPoolExecutor

    sess_ctx = contextvars.copy_context()

    def _exec(fn):
        try:
            fn()
        except Exception:
            pass

    def _worker():
        # Warmup enxuto: apenas metadados leves (evita disparar listar_caixinhas 5-query
        # e obter_memoria_lancamentos 250-rows competindo com o cold start do Dashboard)
        tarefas = [
            listar_potes,
            listar_categorias,
            listar_contas,
            listar_cartoes,
            ler_perfil,
            listar_membros,
            listar_subcategorias,
        ]
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                futs = [
                    pool.submit(contextvars.copy_context().run, _exec, fn)
                    for fn in tarefas
                ]
                for f in futs:
                    try:
                        f.result(timeout=10)
                    except Exception:
                        pass
        except Exception:
            for fn in tarefas:
                _exec(fn)

    t = threading.Thread(target=sess_ctx.run, args=(_worker,), daemon=True, name="dembase_cache_warmup")
    t.start()















































async def aquecer_cache_async() -> None:















    await asyncio.to_thread(aquecer_cache)















































async def executar_async(func: Callable, *args, **kwargs) -> Any:















    """Executa chamadas do Supabase em background thread sem bloquear o event loop da UI."""















    return await asyncio.to_thread(func, *args, **kwargs)















































async def listar_potes_async(mes: int | None = None, ano: int | None = None) -> list:



    return await asyncio.to_thread(listar_potes, False, mes, ano)















































async def listar_categorias_async(tipo: str = None) -> list:















    return await asyncio.to_thread(listar_categorias, tipo)















































async def obter_resumo_potes_async(data_inicio: str, data_fim: str, piso_custos_fixos: float = 1150.00) -> dict:
    piso_val = _validar_valor_payload(piso_custos_fixos, permitir_zero=True, permitir_negativo=False, nome_campo="Piso custos fixos")
    chave_p = f"{_visao_cache_key()}|{data_inicio}_{data_fim}_{piso_val}"
    cached = obter_cache("potes_resumo", subchave=chave_p)
    if cached is not None:
        return dict(cached)

    padrao = {"renda": 0, "total_gasto": 0, "saldo": 0,
              "percentual_renda_usado": 0, "potes": [],
              "sem_pote": {"qtd": 0, "total": 0}}
    rpc_ok = False
    try:
        resp = await asyncio.to_thread(
            lambda: supabase.rpc(
                "get_potes_resumo",
                {"p_data_inicio": data_inicio, "p_data_fim": data_fim, "p_piso_fixos": piso_val}
            ).execute()
        )
        if resp and resp.data:
            dados = resp.data
            rpc_ok = True
        else:
            dados = padrao
    except Exception:
        try:
            resp = await asyncio.to_thread(
                lambda: supabase.rpc("get_potes_resumo", {"p_data_inicio": data_inicio, "p_data_fim": data_fim}).execute()
            )
            if resp and resp.data:
                dados = resp.data
                rpc_ok = True
            else:
                dados = padrao
        except Exception as ex_rpc:
            _log_aviso("[SupabaseClient] Falha em get_potes_resumo (async, cache não gravado)", ex_rpc)
            dados = padrao

    if not dados.get("potes"):
        try:
            from datetime import date as _dt_d
            d_obj = _dt_d.fromisoformat(str(data_inicio)[:10])
            m_ref, a_ref = d_obj.month, d_obj.year
        except Exception:
            m_ref, a_ref = None, None
        try:
            potes_lista = await asyncio.to_thread(listar_potes, False, m_ref, a_ref)
        except Exception:
            potes_lista = []
        if isinstance(dados, dict):
            dados["potes"] = potes_lista or []
            dados["mes_ref"] = m_ref
            dados["ano_ref"] = a_ref

    # Regra 7.1 (Anti-Cache Poisoning): NUNCA gravar fallback zerado em cache se a RPC falhou.
    if rpc_ok and isinstance(dados, dict) and dados.get("potes"):
        salvar_cache("potes_resumo", dados, subchave=chave_p, ttl=TTL_RESUMO_POTES)
    return dados







async def obter_dashboard_periodo_async(data_inicio: str, data_fim: str) -> dict:















    return await asyncio.to_thread(obter_dashboard_periodo, data_inicio, data_fim)















































async def obter_relatorio_cartao_async(cartao_id: str, data_inicio: str, data_fim: str, filtros: dict = None) -> dict:















    return await asyncio.to_thread(obter_relatorio_cartao, cartao_id, data_inicio, data_fim, filtros)















































async def obter_relatorio_conta_async(conta_id: str, data_inicio: str, data_fim: str, filtros: dict = None) -> dict:















    return await asyncio.to_thread(obter_relatorio_conta, conta_id, data_inicio, data_fim, filtros)















































async def obter_relatorio_lancamentos_async(**kwargs) -> dict:















    return await asyncio.to_thread(obter_relatorio_lancamentos, **kwargs)















































async def obter_balanco_6_meses_async() -> list:















    return await asyncio.to_thread(obter_balanco_6_meses)















































async def obter_overview_dashboard_async(mes: int = None, ano: int = None, data_inicio: str = None, data_fim: str = None) -> dict:















    return await asyncio.to_thread(obter_overview_dashboard, mes, ano, data_inicio=data_inicio, data_fim=data_fim)















































async def obter_despesas_por_categoria_async(mes: int = None, ano: int = None, data_inicio: str = None, data_fim: str = None) -> dict:















    return await asyncio.to_thread(obter_despesas_por_categoria, mes, ano, data_inicio=data_inicio, data_fim=data_fim)















































async def listar_faturas_async(cartao_id: str = None, status: str = None, mes: int = None, ano: int = None) -> list:















    return await asyncio.to_thread(listar_faturas, cartao_id, status, mes, ano)















































async def obter_lista_contas_resumo_async(data_inicio: str = None, data_fim: str = None) -> dict:















    return await asyncio.to_thread(obter_lista_contas_resumo, data_inicio, data_fim)















































def listar_faturas_opcoes_cartao(cartao_id: str) -> list[dict]:















    """















    Retorna opções amigáveis de faturas para seleção no formulário de compra no cartão.















    Inclui faturas abertas existentes e opções calculadas para os próximos 12 meses.















    """















    from core.ajustes import (
        CATEGORIA_AJUSTE_FATURA,
        SUBTIPO_AJUSTE_FATURA,
        construir_plano_ajuste,
    )

    if not cartao_id:















        return []

    eh_mock_fat = hasattr(listar_faturas, "_mock_name") or hasattr(supabase, "_mock_name")
    if not eh_mock_fat:
        cached_opts = obter_cache("faturas_opcoes", subchave=str(cartao_id))
        if cached_opts is not None:
            return list(cached_opts)















    try:















        faturas_db = listar_faturas(cartao_id=cartao_id)















    except Exception:















        faturas_db = []































    faturas_map = {}















    for f in faturas_db:















        m = f.get("mes")















        a = f.get("ano")















        if m and a:















            faturas_map[(int(m), int(a))] = f































    meses_pt = [















        "", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",















        "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"















    ]































    from datetime import date















    hoje = date.today()















    opcoes = []































    # Gera opções cobrindo do mês anterior até os próximos 12 meses















    for offset_mes in range(-3, 9):















        ano_alvo = hoje.year + ((hoje.month + offset_mes - 1) // 12)















        mes_alvo = ((hoje.month + offset_mes - 1) % 12) + 1















        















        fatura_existente = faturas_map.get((mes_alvo, ano_alvo))















        nome_mes = meses_pt[mes_alvo] if 1 <= mes_alvo <= 12 else str(mes_alvo)















        















        status_label = ""















        f_id = None















        if fatura_existente:















            f_id = str(fatura_existente.get("id"))















            st = str(fatura_existente.get("status") or "").lower()















            if st == "aberta":















                status_label = " (Aberta)"















            elif st == "fechada":















                status_label = " (Fechada)"















            elif st == "paga":















                status_label = " (Paga)"















        















        opcoes.append({















            "id": f_id or f"futura_{mes_alvo}_{ano_alvo}",















            "fatura_id_real": f_id,















            "mes": mes_alvo,















            "ano": ano_alvo,















            "label": f"{nome_mes}/{ano_alvo}{status_label}",















        })















    if not eh_mock_fat:
        salvar_cache("faturas_opcoes", opcoes, subchave=str(cartao_id), ttl=TTL_CADASTROS_BASE)
    return opcoes















































def obter_ou_criar_fatura_por_mes_ano(cartao_id: str, mes: int, ano: int) -> dict:















    """Garante que a fatura do mês/ano exista para o cartão selecionado."""















    if not cartao_id or not mes or not ano:















        return {}















    existente = obter_fatura_atual(cartao_id, mes, ano)















    if existente:















        return existente















    















    # Busca dados do cartão para compor vencimento e fechamento















    user = usuario_atual()















    try:















        cartao_resp = _aplicar_filtro_dono(supabase.table("cartoes").select("*").eq("id", cartao_id)).maybe_single().execute()















        cartao = cartao_resp.data or {}















    except Exception:















        cartao = {}















    dia_fech = int(cartao.get("dia_fechamento") or 1)



    dia_venc = int(cartao.get("dia_vencimento") or 10)







    import calendar



    # REGRA DE OURO: mes e ano representam o MÊS e ANO DO VENCIMENTO da fatura



    last_day_venc = calendar.monthrange(ano, mes)[1]



    dv_dia = min(dia_venc, last_day_venc)



    data_venc = f"{ano:04d}-{mes:02d}-{dv_dia:02d}"







    # Se dia_vencimento < dia_fechamento, a fatura fechou no mês anterior



    if dia_venc < dia_fech:



        if mes == 1:



            mes_fech = 12



            ano_fech = ano - 1



        else:



            mes_fech = mes - 1



            ano_fech = ano



    else:



        mes_fech = mes



        ano_fech = ano







    last_day_fech = calendar.monthrange(ano_fech, mes_fech)[1]



    df_dia = min(dia_fech, last_day_fech)



    data_fech = f"{ano_fech:04d}-{mes_fech:02d}-{df_dia:02d}"







    return criar_ou_obter_fatura(



        cartao_id=cartao_id,



        mes=mes,



        ano=ano,



        data_vencimento=data_venc,



        data_fechamento=data_fech,



    )















































# =============================================================================















# AUTH















# =============================================================================















def cadastrar_usuario(email: str, password: str, nome: str, *, permitir_privado: bool = False):
    """
    Cadastra novo usuário. O trigger no banco cria o perfil automaticamente.
    Bloqueado programaticamente quando `ALLOW_PUBLIC_SIGNUP` for False, exceto
    provisionamento privado explícito (`permitir_privado=True` via CLI/admin local).
    """
    if not permitir_privado and not _sec.allow_public_signup():
        raise _sec.PublicSignupDisabledError("Cadastro público desativado temporariamente.")
    return supabase.auth.sign_up({
        "email": (email or "").strip(),
        "password": password,
        "options": {"data": {"full_name": (nome or "").strip()}},
    })


def fazer_login(email: str, password: str, *, client_id: str | None = None):
    """Autentica usuário com proteção anti-força-bruta (rate limit com cooldown progressivo)."""
    em_norm = (email or "").strip().lower()
    chave_email = f"email:{em_norm}" if em_norm else "email:vazio"
    chave_client = f"cli:{client_id}" if client_id else f"cli:{_sec.obter_identificador_cliente()}"

    _sec.LOGIN_RATE_LIMITER.verificar(chave_email)
    _sec.LOGIN_RATE_LIMITER.verificar(chave_client)

    try:
        resp = supabase.auth.sign_in_with_password({"email": (email or "").strip(), "password": password})
    except Exception as ex:
        # Falha transitória (timeout/cold start) NÃO conta como tentativa de força bruta.
        from core import auth_flow as _af
        if not _af.eh_erro_transitorio(ex):
            _sec.LOGIN_RATE_LIMITER.registrar_falha(chave_email)
            _sec.LOGIN_RATE_LIMITER.registrar_falha(chave_client)
        raise

    if not resp or not getattr(resp, "session", None):
        _sec.LOGIN_RATE_LIMITER.registrar_falha(chave_email)
        _sec.LOGIN_RATE_LIMITER.registrar_falha(chave_client)
        return resp

    _sec.LOGIN_RATE_LIMITER.registrar_sucesso(chave_email)
    _sec.LOGIN_RATE_LIMITER.registrar_sucesso(chave_client)
    try:
        sess_ctx = _sec.obter_sessao_ativa()
        sess_ctx.sessao_revogada = False
        sess_ctx.limpar_caches()
    except Exception:
        pass
    try:
        limpar_memoria_evolutiva_lancamentos()
    except Exception:
        pass
    try:
        invalidar_cache(None)
    except Exception:
        pass
    return resp


def fazer_logout():
    """
    Executa logout definitivo no Supabase (tolerante a falhas de rede), limpa
    a sessão local do cliente GoTrue mesmo em erro de rede, reseta o debounce
    de refresh e limpa todos os caches em memória da sessão ativa.
    """
    try:
        supabase.auth.sign_out()
    except Exception:
        pass
    # Garante limpeza local da sessão do GoTrue mesmo quando sign_out() falha por rede
    try:
        auth = supabase.auth
        remover = getattr(auth, "_remove_session", None)
        if callable(remover):
            remover()
    except Exception:
        pass
    # Reseta estado de debounce do refresh serializado
    try:
        fn_ref = getattr(supabase.auth, "_call_refresh_token", None)
        reset_fn = getattr(fn_ref, "_dembase_reset", None)
        if callable(reset_fn):
            reset_fn()
    except Exception:
        pass
    try:
        invalidar_cache(None)
    except Exception:
        pass
    try:
        limpar_memoria_evolutiva_lancamentos()
    except Exception:
        pass
    try:
        sess_ctx = _sec.obter_sessao_ativa()
        sess_ctx.sessao_revogada = False
        sess_ctx.limpar_caches()
    except Exception:
        pass


def recuperar_senha(email: str, *, client_id: str | None = None):
    """Solicita envio de e-mail de recuperação de senha pelo Supabase com rate limiting."""
    em = (email or "").strip().lower()
    if not em or "@" not in em:
        raise ValueError("Informe um e-mail válido para recuperação.")
    chave_em = f"rec_email:{em}"
    chave_cli = f"rec_cli:{client_id or _sec.obter_identificador_cliente()}"
    _sec.RECOVERY_RATE_LIMITER.consumir(chave_em)
    _sec.RECOVERY_RATE_LIMITER.consumir(chave_cli)
    return supabase.auth.reset_password_for_email(em)


def login_social(provider: str, redirect_to: str = None) -> str:
    """
    Inicia autenticação OAuth (Google / Apple) via Supabase signInWithOAuth.
    Valida allowlist de provedores e sanitiza redirect_to contra open redirect.
    """
    prov = str(provider or "").lower().strip()
    if prov not in _PROVEDORES_OAUTH_PERMITIDOS:
        raise ValueError("Provedor de autenticação social não permitido.")
    creds: dict[str, Any] = {"provider": prov}
    if redirect_to:
        url_ok = _validar_url_segura(redirect_to, exigir_https_web=True)
        creds["options"] = {"redirect_to": url_ok}
    resp = supabase.auth.sign_in_with_oauth(creds)
    url_ret = getattr(resp, "url", "") or ""
    if url_ret:
        _validar_url_segura(url_ret, exigir_https_web=False)
    return url_ret


def abrir_url_navegador(url: str) -> bool:
    """Abre uma URL http/https validada no navegador padrão (apenas Desktop)."""
    import webbrowser
    if not url:
        return False
    try:
        url_ok = _validar_url_segura(url, exigir_https_web=False)
    except ValueError:
        return False
    return webbrowser.open(url_ok)















































_AUTH_LISTENER_SUB = None


def _extrair_tokens_sessao(sessao) -> Optional[dict]:
    """Extrai tokens e metadados seguros de um objeto Session do Supabase."""
    if not sessao:
        return None
    acc = getattr(sessao, "access_token", None) or ""
    ref = getattr(sessao, "refresh_token", None) or ""
    if not acc or not ref:
        return None
    user = getattr(sessao, "user", None)
    email = getattr(user, "email", "") or "" if user else ""
    expires_at = getattr(sessao, "expires_at", None)
    return {
        "access_token": acc,
        "refresh_token": ref,
        "email": email,
        "expires_at": expires_at,
    }


def registrar_listener_sessao(callback: Callable[[str, str, str], None]) -> None:
    """
    Registra listener de mudança de estado de autenticação do Supabase isolado na sessão ativa.
    Sempre que o token for renovado (TOKEN_REFRESHED) ou um login ocorrer (SIGNED_IN),
    invoca callback(access_token, refresh_token, email) para persistir os tokens rotacionados.
    """
    sess_ctx = _sec.obter_sessao_ativa()
    if sess_ctx.auth_listener_sub is not None:
        try:
            sess_ctx.auth_listener_sub.unsubscribe()
        except Exception:
            pass
        sess_ctx.auth_listener_sub = None

    def _on_auth_change(event, session):
        try:
            ev = str(event or "").upper()
            if ev in ("TOKEN_REFRESHED", "SIGNED_IN") and session:
                dados = _extrair_tokens_sessao(session)
                if dados:
                    callback(dados["access_token"], dados["refresh_token"], dados["email"])
        except Exception:
            pass

    try:
        sess_ctx.auth_listener_sub = supabase.auth.on_auth_state_change(_on_auth_change)
    except Exception:
        sess_ctx.auth_listener_sub = None


def restaurar_sessao(access_token: str, refresh_token: str) -> Optional[dict]:
    """
    Restaura e/ou renova a sessão ativa a partir dos tokens salvos.
    Retorna dict com os tokens atualizados (pós-rotação do refresh_token) ou None se inválido.
    """
    if not refresh_token:
        return None

    # 1. Tenta restaurar via set_session (se access_token estiver presente)
    if access_token:
        try:
            resp = supabase.auth.set_session(access_token, refresh_token)
            sess = getattr(resp, "session", None) or supabase.auth.get_session()
            user = getattr(resp, "user", None) or (getattr(sess, "user", None) if sess else None)
            if sess and user:
                dados = _extrair_tokens_sessao(sess)
                if dados:
                    return dados
        except Exception:
            pass

    # 2. Fallback: força renovação usando o refresh_token (ex: access_token já expirado)
    try:
        resp = supabase.auth.refresh_session(refresh_token)
        sess = getattr(resp, "session", None) or supabase.auth.get_session()
        user = getattr(resp, "user", None) or (getattr(sess, "user", None) if sess else None)
        if sess and user:
            dados = _extrair_tokens_sessao(sess)
            if dados:
                return dados
    except Exception:
        pass

    return None


def restaurar_sessao_resiliente(access_token: str, refresh_token: str) -> Optional[dict]:
    """
    Como `restaurar_sessao`, mas distingue token inválido de falha transitória:
    retorna None só quando o refresh_token foi realmente rejeitado; propaga a
    exceção de rede/timeout para o chamador NÃO apagar o 'Manter conectado'.
    """
    from core import auth_flow as _af
    if not refresh_token:
        return None
    ultimo_erro = None
    if access_token:
        try:
            resp = supabase.auth.set_session(access_token, refresh_token)
            sess = getattr(resp, "session", None) or supabase.auth.get_session()
            user = getattr(resp, "user", None) or (getattr(sess, "user", None) if sess else None)
            if sess and user:
                dados = _extrair_tokens_sessao(sess)
                if dados:
                    return dados
        except Exception as ex:
            ultimo_erro = ex
    try:
        resp = supabase.auth.refresh_session(refresh_token)
        sess = getattr(resp, "session", None) or supabase.auth.get_session()
        user = getattr(resp, "user", None) or (getattr(sess, "user", None) if sess else None)
        if sess and user:
            dados = _extrair_tokens_sessao(sess)
            if dados:
                return dados
    except Exception as ex:
        ultimo_erro = ex
    if ultimo_erro is not None and _af.eh_erro_transitorio(ultimo_erro):
        raise ultimo_erro
    return None


def sessao_foi_revogada() -> bool:
    """Indica se a sessão ativa foi marcada como revogada/inválida pelo servidor Auth."""
    try:
        return bool(getattr(_sec.obter_sessao_ativa(), "sessao_revogada", False))
    except Exception:
        return False


def renovar_sessao_se_necessario(margem_segundos: int = 600) -> Optional[dict]:
    """
    Verifica se o JWT atual está próximo de expirar (ou já expirou) e renova silenciosamente.
    Retorna o dict com os novos tokens se houve renovação, ou None caso não tenha sido necessário.
    Se o GoTrue rejeitar o refresh token (revogado/inválido), marca `sessao_revogada = True`.
    """
    try:
        sess = supabase.auth.get_session()
        if not sess:
            return None
        expires_at = getattr(sess, "expires_at", None)
        agora = time.time()
        if expires_at is not None and (float(expires_at) - agora) > float(margem_segundos):
            return None
        ref = getattr(sess, "refresh_token", None)
        resp = supabase.auth.refresh_session(ref) if ref else supabase.auth.refresh_session()
        nova_sess = getattr(resp, "session", None) or supabase.auth.get_session()
        dados = _extrair_tokens_sessao(nova_sess)
        if dados:
            try:
                _sec.obter_sessao_ativa().sessao_revogada = False
            except Exception:
                pass
        return dados
    except Exception as ex:
        low = str(ex or "").lower()
        revogada = any(
            tok in low
            for tok in (
                "invalid refresh token",
                "refresh token not found",
                "already used",
                "session_not_found",
                "session from session_id claim in jwt does not exist",
                "jwt expired",
                "user_banned",
                "revoked",
            )
        )
        if revogada:
            try:
                _sec.obter_sessao_ativa().sessao_revogada = True
            except Exception:
                pass
            try:
                remover = getattr(supabase.auth, "_remove_session", None)
                if callable(remover):
                    remover()
            except Exception:
                pass
        return None



def sessao_atual():















    """Retorna a sessão atual ou None se não houver usuário logado."""















    return supabase.auth.get_session()















































def usuario_atual():
    """Retorna o objeto User atual da sessão em RAM (0ms, sem HTTP) ou fallback via Auth."""
    try:
        sess = supabase.auth.get_session()
        if sess is not None and getattr(sess, "user", None) is not None:
            return sess.user
    except Exception:
        pass
    try:
        resp = supabase.auth.get_user()
        return resp.user if resp else None
    except Exception:
        return None















































# =============================================================================















# PERFIS















# =============================================================================















def ler_perfil(forcar_atualizacao: bool = False) -> dict | None:















    if not forcar_atualizacao:















        cached = obter_cache("perfil")















        if cached is not None:















            return cached















    user = usuario_atual()















    if not user:















        return None















    resp = supabase.table("perfis").select(_COLS_PERFIS).eq("id", user.id).single().execute()















    dados = resp.data















    if dados:















        salvar_cache("perfil", dados, ttl=TTL_CADASTROS_BASE)















    return dados















































def atualizar_perfil(dados: dict):
    invalidar_cache('perfil')
    user = usuario_atual()
    if not user:
        return None
    payload = _sanitizar_payload_update(dados)
    return supabase.table("perfis").update(payload).eq("id", user.id).execute()















































# =============================================================================















# CONTAS BANCÁRIAS















# =============================================================================















def listar_contas(forcar_atualizacao: bool = False) -> list:
    if not forcar_atualizacao:
        cached = obter_cache("contas")
        if cached is not None:
            return list(cached)
    q = (
        supabase.table("contas")
        .select(_COLS_CONTAS)
        .eq("ativo", True)
        .order("nome")
    )
    resp = _aplicar_filtro_dono(q).execute()
    dados = resp.data or []
    salvar_cache("contas", dados, ttl=TTL_CADASTROS_BASE)















    return dados















































MAPA_TIPOS_CONTA = {















    "corrente": "corrente",















    "conta corrente": "corrente",















    "poupanca": "poupanca",















    "poupança": "poupanca",















    "conta poupanca": "poupanca",















    "conta poupança": "poupanca",















    "dinheiro": "dinheiro",















    "carteira": "dinheiro",















    "carteira / dinheiro": "dinheiro",















    "investimento": "investimento",















    "investimentos": "investimento",















    "outro": "outro",















    "outros": "outro",















    "outra": "outro",















}















































def normalizar_tipo_conta(tipo: str | None) -> str:















    """Normaliza o tipo de conta para respeitar a constraint contas_tipo_conta_check."""















    if not tipo:















        return "corrente"















    chave = str(tipo).strip().lower()















    return MAPA_TIPOS_CONTA.get(chave, "outro")















































def _normalizar_cor_conta(valor) -> str:
    """Normaliza o campo `cor` da tabela `contas` (NOT NULL): aceita '#RRGGBB' ou 'neutro'."""
    from core.card_styles import normalize_hex_color

    if valor is None:
        return "neutro"
    texto = str(valor).strip()
    if not texto or texto.lower() == "neutro":
        return "neutro"
    return normalize_hex_color(texto) or "neutro"


def criar_conta(dados: dict):
    """
    dados deve conter: nome, tipo_conta, banco (opcional), cor, icone,
    saldo_inicial. user_id é sempre derivado da sessão autenticada.
    """
    payload = _sanitizar_payload_update(dados)
    if "tipo" in payload:
        tipo_legado = payload.pop("tipo")
        payload.setdefault("tipo_conta", tipo_legado)
    payload["tipo_conta"] = normalizar_tipo_conta(payload.get("tipo_conta"))
    if "cor" in payload:
        payload["cor"] = _normalizar_cor_conta(payload.get("cor"))
    saldo_ini = _validar_valor_payload(
        payload.get("saldo_inicial", 0) if payload.get("saldo_inicial") is not None else 0.0,
        permitir_zero=True,
        permitir_negativo=True,
        nome_campo="Saldo inicial",
    )
    payload["saldo_inicial"] = saldo_ini
    payload.setdefault("saldo_atual", saldo_ini)
    payload.setdefault("saldo_previsto", saldo_ini)
    uid = _forcar_owner_payload(payload, incluir_perfil_id=True)
    resp = supabase.table("contas").insert(payload).execute()
    recalcular_saldos_usuario(uid)
    invalidar_cache("contas")
    invalidar_cache("dashboard")
    return resp















































def recalcular_saldos_usuario(user_id: str = None) -> bool:
    """
    Invoca a RPC atômica fn_recalcular_saldos_usuario no PostgreSQL (Anti-IDOR).
    Jamais permite recalcular saldos de um `user_id` diferente do usuário autenticado
    nem aceita `user_id` externo sem sessão ativa.
    """
    u = usuario_atual()
    uid_auth = str(u.id) if (u and getattr(u, "id", None)) else None
    if not uid_auth:
        if user_id:
            raise PermissionError("Acesso negado: sessão autenticada obrigatória.")
        return False
    if user_id and str(user_id).strip() != uid_auth:
        raise PermissionError("Acesso negado: não é permitido recalcular saldos de outro usuário.")
    try:
        supabase.rpc("fn_recalcular_saldos_usuario", {"p_user_id": uid_auth}).execute()
        return True
    except Exception:
        return False















































def atualizar_conta(conta_id: str, dados: dict):
    """
    Atualiza dados de uma conta com sanitização Anti-IDOR, filtro de dono,
    tipagem segura de números e sincronização automática de saldos.
    """
    invalidar_cache('contas')
    payload = _sanitizar_payload_update(dados)
    if "tipo" in payload:
        tipo_legado = payload.pop("tipo")
        payload.setdefault("tipo_conta", tipo_legado)
    if "tipo_conta" in payload:
        payload["tipo_conta"] = normalizar_tipo_conta(payload["tipo_conta"])
    if "cor" in payload:
        payload["cor"] = _normalizar_cor_conta(payload.get("cor"))
    for campo_num in ("saldo_inicial", "saldo_atual", "saldo_previsto"):
        if campo_num in payload and payload[campo_num] is not None:
            payload[campo_num] = _validar_valor_payload(
                payload[campo_num],
                permitir_zero=True,
                permitir_negativo=True,
                nome_campo=campo_num,
            )
    uid = _exigir_user_id()
    q_upd = supabase.table("contas").update(payload).eq("id", conta_id)
    resp = _aplicar_filtro_dono(q_upd).execute()
    recalcular_saldos_usuario(uid)
    invalidar_cache("contas")
    invalidar_cache("dashboard")
    return resp















































def deletar_conta(conta_id: str):
    """Soft delete — preserva histórico de lançamentos (com filtro de dono Anti-IDOR)."""
    q = supabase.table("contas").update({"ativo": False}).eq("id", conta_id)
    resp = _aplicar_filtro_dono(q).execute()
    invalidar_cache("contas")
    invalidar_cache("dashboard")
    return resp















































def atualizar_saldo_conta(conta_id: str, saldo_atual: float, saldo_previsto: float):
    """Atualiza os saldos calculados de uma conta (validados + filtro de dono)."""
    sa = _validar_valor_payload(saldo_atual, permitir_zero=True, permitir_negativo=True, nome_campo="Saldo atual")
    sp = _validar_valor_payload(saldo_previsto, permitir_zero=True, permitir_negativo=True, nome_campo="Saldo previsto")
    q = supabase.table("contas").update({
        "saldo_atual": sa,
        "saldo_previsto": sp,
    }).eq("id", conta_id)
    resp = _aplicar_filtro_dono(q).execute()
    invalidar_cache("contas")
    invalidar_cache("dashboard")
    return resp















































# =============================================================================















# CATEGORIAS















# =============================================================================















def listar_categorias(tipo: str = None, forcar_atualizacao: bool = False) -> list:















    """Lista categorias. Filtra por tipo com suporte a RAM cache instantâneo."""















    if not forcar_atualizacao:















        if tipo:















            cached_sub = obter_cache("categorias_por_tipo", subchave=tipo)















            if cached_sub is not None:















                return list(cached_sub)















        else:















            cached = obter_cache("categorias")















            if cached is not None:















                return list(cached)































    query = _aplicar_filtro_dono(supabase.table("categorias").select(_COLS_CATEGORIAS).eq("ativo", True))















    if tipo:















        query = query.in_("tipo", [tipo, "ambos"])















    resp = query.order("nome").execute()















    dados = resp.data or []















    if tipo:















        salvar_cache("categorias_por_tipo", dados, subchave=tipo, ttl=TTL_CADASTROS_BASE)















    else:















        salvar_cache("categorias", dados, ttl=TTL_CADASTROS_BASE)















    return dados















































def normalizar_tipo_categoria(tipo: str | None) -> str:















    """Normaliza o tipo de categoria para respeitar a constraint categorias_tipo_check."""















    if not tipo:















        return "ambos"















    chave = str(tipo).strip().lower()















    return chave if chave in ("receita", "despesa", "ambos") else "ambos"















































def criar_categoria(dados: dict):
    """dados: nome, tipo, cor, icone"""
    invalidar_cache('categorias')
    payload = _sanitizar_payload_update(dados)
    payload["tipo"] = normalizar_tipo_categoria(payload.get("tipo"))
    _forcar_owner_payload(payload, incluir_perfil_id=True)
    return supabase.table("categorias").insert(payload).execute()















































def atualizar_categoria(categoria_id: str, dados: dict):
    invalidar_cache('categorias')
    payload = _sanitizar_payload_update(dados)
    if "tipo" in payload:
        payload["tipo"] = normalizar_tipo_categoria(payload["tipo"])
    q = supabase.table("categorias").update(payload).eq("id", categoria_id)
    return _aplicar_filtro_dono(q).execute()















































def deletar_categoria(categoria_id: str):
    invalidar_cache('categorias')
    q = supabase.table("categorias").update({"ativo": False}).eq("id", categoria_id)
    return _aplicar_filtro_dono(q).execute()















































# =============================================================================















# SUBCATEGORIAS















# =============================================================================















def listar_subcategorias(categoria_id: str = None, forcar_atualizacao: bool = False) -> list:
    """Lista subcategorias ativas com cache RAM (subchave '__todas__' ou categoria_id)."""
    import uuid as _uuid

    if not categoria_id:
        if not forcar_atualizacao:
            cached_todas = obter_cache("subcategorias", subchave="__todas__")
            if cached_todas is not None:
                return list(cached_todas)
        q_todas = (
            supabase.table("subcategorias")
            .select(_COLS_SUBCATEGORIAS)
            .eq("ativo", True)
            .order("nome")
        )
        resp = _aplicar_filtro_dono(q_todas).execute()
        dados = resp.data or []
        salvar_cache("subcategorias", dados, subchave="__todas__", ttl=TTL_CADASTROS_BASE)
        return list(dados)

    cat_id_str = str(categoria_id).strip()
    is_uuid = False
    try:
        _uuid.UUID(cat_id_str)
        is_uuid = True
    except (ValueError, TypeError, AttributeError):
        is_uuid = False

    if not forcar_atualizacao:
        cached_cat = obter_cache("subcategorias", subchave=cat_id_str)
        if cached_cat is not None:
            return list(cached_cat)
        if is_uuid:
            cached_todas = obter_cache("subcategorias", subchave="__todas__")
            if cached_todas is not None:
                filtradas = [s for s in cached_todas if str(s.get("categoria_id")) == cat_id_str]
                salvar_cache("subcategorias", filtradas, subchave=cat_id_str, ttl=TTL_CADASTROS_BASE)
                return list(filtradas)

    query = _aplicar_filtro_dono(
        supabase.table("subcategorias").select(_COLS_SUBCATEGORIAS).eq("ativo", True)
    )
    if is_uuid:
        query = query.eq("categoria_id", cat_id_str)
    else:
        cat_pat = _sec.escapar_ilike_postgrest(cat_id_str)
        cat_q = (
            supabase.table("categorias")
            .select("id")
            .ilike("nome", cat_pat)
            .eq("ativo", True)
        )
        cat_resp = _aplicar_filtro_dono(cat_q).execute()
        if cat_resp.data:
            query = query.eq("categoria_id", cat_resp.data[0]["id"])
        else:
            return []

    resp = query.order("nome").execute()
    dados = resp.data or []
    salvar_cache("subcategorias", dados, subchave=cat_id_str, ttl=TTL_CADASTROS_BASE)
    return list(dados)















































def criar_subcategoria(categoria_id: str, nome: str, cor: str = "#94A3B8"):
    uid = _exigir_user_id()
    cat_id_str = str(categoria_id).strip()
    try:
        import uuid
        uuid.UUID(cat_id_str)
    except Exception:
        cat_pat = _sec.escapar_ilike_postgrest(cat_id_str)
        c_q = supabase.table("categorias").select("id").ilike("nome", cat_pat).eq("ativo", True)
        c = _aplicar_filtro_dono(c_q).execute()
        if c.data:
            cat_id_str = c.data[0]["id"]
    dados = {"categoria_id": cat_id_str, "nome": str(nome or "").strip(), "cor": cor, "user_id": uid}
    res = supabase.table("subcategorias").insert(dados).execute()
    invalidar_cache("subcategorias")
    return res















































def atualizar_subcategoria(subcategoria_id: str, dados: dict):
    invalidar_cache('categorias')
    payload = _sanitizar_payload_update(dados)
    q = supabase.table("subcategorias").update(payload).eq("id", subcategoria_id)
    return _aplicar_filtro_dono(q).execute()















































def obter_ou_criar_subcategoria(categoria_id: str, nome: str) -> dict:
    """Busca subcategoria pelo nome (case insensitive) na categoria. Se não existir, cria e retorna."""
    if not nome or not nome.strip():
        return None
    nome = nome.strip()
    cat_id_str = str(categoria_id).strip()
    try:
        import uuid
        uuid.UUID(cat_id_str)
    except Exception:
        cat_pat = _sec.escapar_ilike_postgrest(cat_id_str)
        c_q = supabase.table("categorias").select("id").ilike("nome", cat_pat).eq("ativo", True)
        c = _aplicar_filtro_dono(c_q).execute()
        if c.data:
            cat_id_str = c.data[0]["id"]
    nome_pat = _sec.escapar_ilike_postgrest(nome)
    q_sub = (
        supabase.table("subcategorias")
        .select("*")
        .eq("categoria_id", cat_id_str)
        .ilike("nome", nome_pat)
        .eq("ativo", True)
    )
    resp = _aplicar_filtro_dono(q_sub).execute()
    if resp.data:
        return resp.data[0]
    c_resp = criar_subcategoria(cat_id_str, nome)
    return c_resp.data[0] if c_resp.data else None















































def deletar_subcategoria(subcategoria_id: str):
    invalidar_cache('categorias')
    q = supabase.table("subcategorias").update({"ativo": False}).eq("id", subcategoria_id)
    return _aplicar_filtro_dono(q).execute()















































# =============================================================================















# DESTINOS















# =============================================================================















def listar_destinos() -> list:
    q = supabase.table("destinos").select("*").eq("ativo", True).order("nome")
    resp = _aplicar_filtro_dono(q).execute()
    return resp.data or []















































def criar_destino(nome: str):
    uid = _exigir_user_id()
    dados: dict = {"nome": str(nome or "").strip(), "user_id": uid}
    return supabase.table("destinos").insert(dados).execute()















































def atualizar_destino(destino_id: str, dados: dict):
    payload = _sanitizar_payload_update(dados)
    q = supabase.table("destinos").update(payload).eq("id", destino_id)
    return _aplicar_filtro_dono(q).execute()















































def deletar_destino(destino_id: str):
    q = supabase.table("destinos").update({"ativo": False}).eq("id", destino_id)
    return _aplicar_filtro_dono(q).execute()















































# =============================================================================















# CARTÕES DE CRÉDITO















# =============================================================================















def listar_cartoes(forcar_atualizacao: bool = False) -> list:
    if not forcar_atualizacao:
        cached = obter_cache("cartoes")
        if cached is not None:
            return list(cached)
    q = (
        supabase.table("cartoes")
        .select(_COLS_CARTOES)
        .eq("ativo", True)
        .order("nome")
    )
    resp = _aplicar_filtro_dono(q).execute()
    dados = [_normalizar_campos_cartao_dict(item) for item in (resp.data or [])]
    salvar_cache("cartoes", dados, ttl=TTL_CADASTROS_BASE)
    return dados















































MAPA_BANDEIRAS_CARTAO = {















    "mastercard": "mastercard",















    "master": "mastercard",















    "visa": "visa",















    "elo": "elo",















    "amex": "amex",















    "american express": "amex",















    "american_express": "amex",















    "hipercard": "hipercard",















    "hiper": "hipercard",















    "outro": "outro",















    "outra": "outro",















    "outros": "outro",















}















































def normalizar_bandeira_cartao(bandeira: str | None) -> str:















    """Normaliza a bandeira do cartão para respeitar a constraint cartoes_bandeira_check."""















    if not bandeira:















        return "mastercard"















    chave = str(bandeira).strip().lower()















    return MAPA_BANDEIRAS_CARTAO.get(chave, "outro")















































def _normalizar_campos_cartao_dict(row: dict) -> dict:
    """Garante presença dos novos campos visuais/vínculo no dict do cartão sem quebrar dados legados."""
    if not isinstance(row, dict):
        return row
    item = dict(row)
    conta_vinculada = item.get("conta_id") or item.get("conta_debito_id") or None
    item["conta_id"] = str(conta_vinculada) if conta_vinculada else None
    item.setdefault("ultimos_digitos", None)
    if not item.get("bandeira"):
        item["bandeira"] = "outro"
    item.setdefault("cor_primaria", None)
    item.setdefault("cor_secundaria", None)
    item.setdefault("cor_terciaria", None)
    return item


def _preparar_payload_cartao(dados: dict, is_create: bool = False) -> dict:
    """Normaliza e sanitiza os campos de criação/atualização de cartão (incluindo visual e vínculo)."""
    from core.card_styles import normalize_hex_color, sanitize_ultimos_digitos

    payload = dict(dados)

    if is_create or "bandeira" in payload:
        payload["bandeira"] = normalizar_bandeira_cartao(payload.get("bandeira"))

    if "ultimos_digitos" in payload:
        payload["ultimos_digitos"] = sanitize_ultimos_digitos(payload.get("ultimos_digitos"))

    if "conta_id" in payload:
        cid = str(payload["conta_id"]).strip() if payload["conta_id"] else None
        payload["conta_id"] = cid
        if "conta_debito_id" not in payload:
            payload["conta_debito_id"] = cid
    elif "conta_debito_id" in payload:
        cid = str(payload["conta_debito_id"]).strip() if payload["conta_debito_id"] else None
        payload["conta_debito_id"] = cid
        payload["conta_id"] = cid

    for campo_cor in ("cor_primaria", "cor_secundaria", "cor_terciaria"):
        if campo_cor in payload:
            raw_cor = payload.get(campo_cor)
            payload[campo_cor] = normalize_hex_color(raw_cor) if raw_cor else None

    if payload.get("cor_primaria") and (is_create or "cor" not in payload or not payload.get("cor")):
        payload["cor"] = payload["cor_primaria"]

    return payload


def criar_cartao(dados: dict):
    """Cria cartão com validação numérica e ownership forçado no servidor."""
    payload = _preparar_payload_cartao(_sanitizar_payload_update(dados), is_create=True)
    if "limite_total" in payload and payload["limite_total"] is not None:
        payload["limite_total"] = _validar_valor_payload(
            payload["limite_total"], permitir_zero=True, permitir_negativo=False, nome_campo="Limite total"
        )
    if "limite_disponivel" in payload and payload["limite_disponivel"] is not None:
        payload["limite_disponivel"] = _validar_valor_payload(
            payload["limite_disponivel"], permitir_zero=True, permitir_negativo=True, nome_campo="Limite disponível"
        )
    _forcar_owner_payload(payload, incluir_perfil_id=False)
    payload.setdefault("limite_disponivel", payload.get("limite_total", 0))
    resp = supabase.table("cartoes").insert(payload).execute()
    invalidar_cache("cartoes")
    invalidar_cache("contas")
    invalidar_cache("dashboard")
    return resp


def atualizar_cartao(cartao_id: str, dados: dict):
    invalidar_cache("cartoes")
    invalidar_cache("contas")
    invalidar_cache("dashboard")
    payload = _preparar_payload_cartao(_sanitizar_payload_update(dados), is_create=False)
    if "limite_total" in payload and payload["limite_total"] is not None:
        payload["limite_total"] = _validar_valor_payload(
            payload["limite_total"], permitir_zero=True, permitir_negativo=False, nome_campo="Limite total"
        )
    if "limite_disponivel" in payload and payload["limite_disponivel"] is not None:
        payload["limite_disponivel"] = _validar_valor_payload(
            payload["limite_disponivel"], permitir_zero=True, permitir_negativo=True, nome_campo="Limite disponível"
        )
    q = supabase.table("cartoes").update(payload).eq("id", cartao_id)
    resp = _aplicar_filtro_dono(q).execute()
    if "dia_vencimento" in payload or "dia_fechamento" in payload:
        try:
            sincronizar_faturas_do_cartao(cartao_id)
        except Exception as ex:
            _log_aviso("[atualizar_cartao] Falha na cascata de faturas", ex)
            raise
        invalidar_cache()
    else:
        invalidar_cache("cartoes")
        invalidar_cache("contas")
        invalidar_cache("dashboard")
    return resp


def calcular_datas_fatura(mes: int, ano: int, dia_fech: int, dia_venc: int) -> tuple[str, str]:
    """Calcula (data_vencimento, data_fechamento) em formato ISO. mes e ano representam o vencimento."""
    import calendar
    dv = min(dia_venc, calendar.monthrange(ano, mes)[1])
    if dia_venc < dia_fech:
        mf, af = (12, ano - 1) if mes == 1 else (mes - 1, ano)
    else:
        mf, af = mes, ano
    df = min(dia_fech, calendar.monthrange(af, mf)[1])
    return f"{ano:04d}-{mes:02d}-{dv:02d}", f"{af:04d}-{mf:02d}-{df:02d}"


def sincronizar_faturas_do_cartao(cartao_id: str, cliente=None) -> int:
    """
    Recalcula data_vencimento e data_fechamento das faturas NÃO pagas (status 'aberta' ou 'fechada')
    de um cartão de acordo com os dias atuais cadastrados. Preserva faturas pagas/históricas.
    """
    cli = cliente or supabase
    q_c = cli.table("cartoes").select("dia_fechamento,dia_vencimento").eq("id", cartao_id)
    if cliente is None:
        q_c = _aplicar_filtro_dono(q_c)
    c = (q_c.single().execute().data) or {}
    dia_fech = int(c.get("dia_fechamento") or 1)
    dia_venc = int(c.get("dia_vencimento") or 10)
    q_f = (
        cli.table("faturas").select("id,mes,ano,data_vencimento,data_fechamento,status")
        .eq("cartao_id", cartao_id).in_("status", ["aberta", "fechada"])
    )
    if cliente is None:
        q_f = _aplicar_filtro_dono(q_f)
    faturas = (q_f.execute().data) or []
    alteradas = 0
    for f in faturas:
        novo_v, novo_f = calcular_datas_fatura(int(f["mes"]), int(f["ano"]), dia_fech, dia_venc)
        if str(f.get("data_vencimento") or "")[:10] != novo_v or str(f.get("data_fechamento") or "")[:10] != novo_f:
            q_upd = cli.table("faturas").update({"data_vencimento": novo_v, "data_fechamento": novo_f}).eq("id", f["id"])
            if cliente is None:
                q_upd = _aplicar_filtro_dono(q_upd)
            q_upd.execute()
            alteradas += 1
    return alteradas















































def deletar_cartao(cartao_id: str):
    invalidar_cache("cartoes")
    invalidar_cache("contas")
    invalidar_cache("dashboard")
    q = supabase.table("cartoes").update({"ativo": False}).eq("id", cartao_id)
    resp = _aplicar_filtro_dono(q).execute()
    invalidar_cache("cartoes")
    invalidar_cache("contas")
    invalidar_cache("dashboard")
    return resp















































def obter_cartao(cartao_id: str) -> dict | None:















    """Busca um cartão específico pelo seu ID (UUID) com fallback de cache."""















    from core.ajustes import (
        CATEGORIA_AJUSTE_FATURA,
        SUBTIPO_AJUSTE_FATURA,
        construir_plano_ajuste,
    )

    if not cartao_id:















        return None















    try:















        resp = _aplicar_filtro_dono(supabase.table("cartoes").select("*").eq("id", str(cartao_id))).maybe_single().execute()















        if resp and resp.data:
            return _normalizar_campos_cartao_dict(resp.data)















    except Exception:















        pass















    # Fallback: varre listar_cartoes















    try:















        for c in listar_cartoes():















            if str(c.get("id")) == str(cartao_id):















                return c















    except Exception:















        pass















    return None















































def obter_total_em_uso_cartao(cartao_id: str) -> float:
    """
    Calcula o total de compras em aberto no cartão (faturas não pagas).
    Representa o valor real comprometido no limite do cartão de crédito.
    """
    if not cartao_id:
        return 0.0
    try:
        q_l = (
            supabase.table("lancamentos")
            .select("valor, fatura_id, status, tipo")
            .eq("cartao_id", str(cartao_id))
        )
        resp = _aplicar_filtro_dono(q_l).execute()
        itens = resp.data or []
        if not itens:
            return 0.0
        fatura_ids = list({str(it["fatura_id"]) for it in itens if it.get("fatura_id")})
        faturas_pagas = set()
        if fatura_ids:
            try:
                f_resp = _aplicar_filtro_dono(
                    supabase.table("faturas").select("id, status").in_("id", fatura_ids)
                ).execute()















                for f in (f_resp.data or []):















                    if str(f.get("status") or "").lower() == "paga":















                        faturas_pagas.add(str(f["id"]))















            except Exception:















                pass































        total_usado = 0.0















        for it in itens:















            fid = str(it.get("fatura_id") or "")















            if fid in faturas_pagas:















                continue















            tp = str(it.get("tipo") or "").lower()















            val = float(it.get("valor", 0) or 0)















            if tp == "receita":















                total_usado -= val















            else:















                total_usado += val















        return max(0.0, total_usado)















    except Exception as ex:















        print(f"[SupabaseClient] Erro ao obter total em uso do cartão: {_sec.sanitizar_mensagem_log(ex)}")















        return 0.0















































# =============================================================================















# FATURAS















# =============================================================================















def listar_faturas(
    cartao_id: str = None,
    status: str = None,
    mes: int = None,
    ano: int = None,
    forcar_atualizacao: bool = False,
) -> list:
    # Compatibilidade defensiva caso chamado posicionalmente como listar_faturas(None, mes, ano)
    if isinstance(status, int) and isinstance(mes, int) and ano is None:
        ano = mes
        mes = status
        status = None

    subchave = f"{_visao_cache_key()}|{cartao_id or ''}|{status or ''}|{mes or ''}|{ano or ''}"
    if not forcar_atualizacao:
        cached = obter_cache("faturas", subchave=subchave)
        if cached is not None:
            return [dict(item) for item in cached]

    query = _aplicar_filtro_dono(supabase.table("faturas").select(_COLS_FATURAS_COM_CARTAO))
    if cartao_id:
        query = query.eq("cartao_id", cartao_id)
    if status:
        query = query.eq("status", status)
    if mes is not None:
        query = query.eq("mes", mes)
    if ano is not None:
        query = query.eq("ano", ano)
    resp = query.order("data_vencimento", desc=True).execute()
    dados = list(resp.data or [])
    salvar_cache("faturas", dados, subchave=subchave, ttl=TTL_DADOS_VOLATEIS)
    return [dict(item) for item in dados]















































def obter_fatura_por_id(fatura_id: str) -> dict | None:















    """Busca uma fatura específica pelo seu ID (UUID)."""















    if not fatura_id:















        return None















    try:















        resp = _aplicar_filtro_dono(supabase.table("faturas").select("*").eq("id", str(fatura_id))).maybe_single().execute()















        return resp.data if resp else None















    except Exception:















        return None















































def obter_fatura_atual(cartao_id: str, mes: int, ano: int) -> dict | None:
    """Busca a fatura do cartão para o mês/ano especificado de forma segura sem erro PGRST116."""
    try:
        q = (
            supabase.table("faturas")
            .select("*")
            .eq("cartao_id", cartao_id)
            .eq("mes", mes)
            .eq("ano", ano)
        )
        resp = _aplicar_filtro_dono(q).maybe_single().execute()
        return resp.data
    except Exception:
        q2 = (
            supabase.table("faturas")
            .select("*")
            .eq("cartao_id", cartao_id)
            .eq("mes", mes)
            .eq("ano", ano)
            .limit(1)
        )
        resp = _aplicar_filtro_dono(q2).execute()
        return resp.data[0] if (resp and resp.data) else None















































def criar_ou_obter_fatura(cartao_id: str, mes: int, ano: int, data_vencimento: str, data_fechamento: str) -> dict:
    """Cria a fatura se não existir, ou retorna a existente. Padrão upsert seguro."""
    existente = obter_fatura_atual(cartao_id, mes, ano)
    if existente:
        return existente
    uid = _exigir_user_id()
    dv = _sec.validar_data_iso(data_vencimento, obrigatorio=True, nome_campo="Data de vencimento")
    df = _sec.validar_data_iso(data_fechamento, obrigatorio=True, nome_campo="Data de fechamento")
    resp = supabase.table("faturas").insert({
        "cartao_id": cartao_id,
        "user_id": uid,
        "mes": int(mes),
        "ano": int(ano),
        "data_vencimento": dv,
        "data_fechamento": df,
        "status": "aberta",
    }).execute()
    return resp.data[0] if resp.data else {}















































def atualizar_fatura(fatura_id: str, dados: dict):
    payload = _sanitizar_payload_update(dados)
    for campo_num in ("valor_total", "valor_pago"):
        if campo_num in payload and payload[campo_num] is not None:
            payload[campo_num] = _validar_valor_payload(
                payload[campo_num], permitir_zero=True, permitir_negativo=False, nome_campo=campo_num
            )
    q = supabase.table("faturas").update(payload).eq("id", fatura_id)
    resp = _aplicar_filtro_dono(q).execute()
    invalidar_cache("faturas")
    invalidar_cache("cartoes")
    invalidar_cache("dashboard")
    return resp















































def liquidar_pagamento_fatura(
    fatura_id: str,
    conta_id: str,
    data_pagamento: Optional[str] = None,
    valor_pago: Optional[float] = None,
) -> dict:
    """Executa a baixa em lote e liquidação da fatura do cartão via RPC PostgreSQL."""
    vp = (
        _validar_valor_payload(valor_pago, permitir_zero=False, permitir_negativo=False, nome_campo="Valor pago")
        if valor_pago is not None
        else None
    )
    dp = (
        _sec.validar_data_iso(str(data_pagamento)[:10], obrigatorio=True, nome_campo="Data de pagamento")
        if data_pagamento
        else None
    )
    params = {
        "p_fatura_id": str(fatura_id),
        "p_conta_id": str(conta_id),
        "p_data_pagamento": dp,
        "p_valor_pago": vp,
    }
    resp = supabase.rpc("liquidar_pagamento_fatura", params).execute()
    invalidar_cache("contas")
    invalidar_cache("cartoes")
    invalidar_cache("lancamentos")
    invalidar_cache("potes_resumo")
    return resp.data or {}











def estornar_pagamento_fatura(fatura_id: str) -> dict:



    """



    Estorna o pagamento de uma fatura liquidada:



    1. Remove o lançamento de débito na conta bancária.



    2. Devolve o saldo à conta bancária.



    3. Reabre a fatura ('aberta' ou 'fechada') e limpa metadados de pagamento.



    4. Restaura os lançamentos de crédito futuros para 'Pendente'.



    5. Recalibra o limite utilizado do cartão.



    """



    params = {"p_fatura_id": str(fatura_id)}



    resp = supabase.rpc("estornar_pagamento_fatura", params).execute()



    invalidar_cache("contas")



    invalidar_cache("cartoes")



    invalidar_cache("lancamentos")



    invalidar_cache("potes_resumo")



    return resp.data or {}











def pagar_fatura(fatura_id: str, valor_pago: float, conta_id: Optional[str] = None, data_pagamento: Optional[str] = None):
    """Marca fatura como paga. Se conta_id for fornecida, utiliza o fluxo completo de liquidação."""
    vp = _validar_valor_payload(valor_pago, permitir_zero=False, permitir_negativo=False, nome_campo="Valor pago")
    if conta_id:
        return liquidar_pagamento_fatura(fatura_id, conta_id, data_pagamento=data_pagamento, valor_pago=vp)
    q = supabase.table("faturas").update({
        "valor_pago": vp,
        "status": "paga",
    }).eq("id", fatura_id)
    resp = _aplicar_filtro_dono(q).execute()
    invalidar_cache("faturas")
    invalidar_cache("cartoes")
    invalidar_cache("dashboard")
    return resp















































# =============================================================================















# LANÇAMENTOS















# =============================================================================



















def _sanitizar_regra_lancamento(dados: dict) -> None:



    if isinstance(dados, dict) and "regra" in dados and dados["regra"] is not None:



        if dados["regra"] not in ("Essencial", "Estilo de Vida", "Investimento"):



            from core.potes import obter_regra_pote



            dados["regra"] = obter_regra_pote(dados["regra"] or dados.get("pote_id"))







def _sanitizar_dembox_lancamento(dados: dict, subtipo_atual: Optional[str] = None) -> None:
    """Garante que consumo de DemBox nunca mantenha vínculo fantasma com conta bancária ou cartão."""
    if not isinstance(dados, dict):
        return
    cid = dados.get("caixinha_id")
    # Trava anti-"Caixinha orfa": forma Caixinha exige DemBox valido (criar/editar/voz/recorrencia)
    from core.dembox_vinculo import validar_anti_orfao
    validar_anti_orfao(dados)
    subtipo = str(dados.get("subtipo") or subtipo_atual or "").strip().lower()
    forma = str(dados.get("forma_movimentacao") or "").strip().lower()
    eh_consumo = (bool(cid) and subtipo != "provisionamento") or ("caixinha" in forma and subtipo != "provisionamento")
    if eh_consumo:
        dados["conta_id"] = None
        dados["cartao_id"] = None
        dados["fatura_id"] = None
        if not dados.get("subtipo"):
            dados["subtipo"] = "Consumo Caixinha"
        if not dados.get("forma_movimentacao"):
            dados["forma_movimentacao"] = "Caixinha"


def _sanitizar_emprestimo_lancamento(dados: dict) -> tuple[bool, str, Any]:
    """
    Normaliza campos de empréstimo em `dados`, remove a chave auxiliar
    `emprestimo_previsao_retorno` (não é coluna em public.lancamentos) e garante
    que despesas marcadas como `is_emprestimo=True` não sejam vinculadas a Pote/Regra.
    """
    from core.emprestimos import normalizar_pessoa_emprestimo

    previsao = dados.pop("emprestimo_previsao_retorno", None)
    is_emp = bool(dados.get("is_emprestimo"))
    tipo = str(dados.get("tipo") or "").strip().lower()
    if is_emp and (not tipo or tipo.startswith("desp")):
        pessoa = normalizar_pessoa_emprestimo(dados.get("emprestimo_pessoa"))
        dados["is_emprestimo"] = True
        dados["is_reembolso"] = False
        dados["emprestimo_pessoa"] = pessoa or None
        dados["pote_id"] = None
        dados["regra"] = None
        return True, pessoa, previsao
    if "is_emprestimo" in dados:
        dados["is_emprestimo"] = False
    if "emprestimo_pessoa" in dados and not dados.get("is_reembolso"):
        dados["emprestimo_pessoa"] = normalizar_pessoa_emprestimo(dados.get("emprestimo_pessoa")) or None
    return False, "", previsao


def _resolver_conta_reembolso_cartao(cartao_id: str | None) -> str | None:
    from core.ajustes import (
        CATEGORIA_AJUSTE_FATURA,
        SUBTIPO_AJUSTE_FATURA,
        construir_plano_ajuste,
    )

    if not cartao_id:
        return None
    try:
        c = obter_cartao(str(cartao_id))
        if isinstance(c, dict) and (c.get("conta_id") or c.get("conta_debito_id")):
            return str(c.get("conta_id") or c.get("conta_debito_id"))
    except Exception:
        pass
    return None


def _criar_reembolsos_vinculados(
    saidas: list[dict],
    *,
    pessoa: str,
    descricao: str | None,
    previsao_retorno: Any = None,
    conta_id: str | None = None,
    cartao_id: str | None = None,
    forma_movimentacao: str | None = None,
    user_id: str | None = None,
    perfil_id: str | None = None,
    membro_id: str | None = None,
    hora: int = 12,
) -> list[dict]:
    """Gera e insere no Supabase as receitas pendentes de reembolso vinculadas às saídas."""
    from core.emprestimos import gerar_payloads_reembolso

    conta_res = conta_id or _resolver_conta_reembolso_cartao(cartao_id)
    payloads = gerar_payloads_reembolso(
        pessoa=pessoa,
        descricao=descricao,
        saidas=saidas,
        previsao_retorno=previsao_retorno,
        conta_id=conta_res,
        forma_movimentacao=forma_movimentacao,
        user_id=user_id,
        perfil_id=perfil_id,
        membro_id=membro_id,
        hora=hora,
    )
    if not payloads:
        return []
    resp_r = supabase.table("lancamentos").insert(payloads).execute()
    return (resp_r.data or []) if resp_r else []


def criar_lancamento(dados: dict):
    """Insere um lançamento. O trigger no banco define o status automático."""
    invalidar_cache('lancamentos')
    payload = _sanitizar_payload_update(dados)
    _validar_payload_lancamento(payload, parcial=False)
    _forcar_owner_payload(payload, incluir_perfil_id=True)

    is_emp, pessoa_emp, previsao_retorno = _sanitizar_emprestimo_lancamento(payload)
    _sanitizar_regra_lancamento(payload)
    _sanitizar_dembox_lancamento(payload)
    payload.setdefault("fonte_importacao", "manual")

    resp = supabase.table("lancamentos").insert(payload).execute()
    if is_emp and resp and resp.data:
        saidas_criadas = resp.data if isinstance(resp.data, list) else [resp.data]
        try:
            _criar_reembolsos_vinculados(
                saidas_criadas,
                pessoa=pessoa_emp,
                descricao=payload.get("descricao"),
                previsao_retorno=previsao_retorno,
                conta_id=payload.get("conta_id"),
                cartao_id=payload.get("cartao_id"),
                forma_movimentacao=payload.get("forma_movimentacao"),
                user_id=payload.get("user_id"),
                perfil_id=payload.get("perfil_id"),
                membro_id=payload.get("membro_id"),
                hora=int(payload.get("hora") or 12),
            )
            for _k in ("contas", "faturas", "potes_resumo", "dashboard", "calendario"):
                invalidar_cache(_k)
        except Exception as ex_reemb:
            print(f"[SupabaseClient] Aviso ao criar reembolso vinculado: {_sec.sanitizar_mensagem_log(ex_reemb)}")
    return resp















































def listar_lancamentos(















    data_inicio: str = None,















    data_fim: str = None,















    filtros: dict = None,















) -> list:















    """















    Retorna lançamentos com joins para exibir nomes de conta/categoria/destino/cartão.















    Suporta filtros flexíveis de data.















    """















    query = _aplicar_filtro_dono(
        supabase.table("lancamentos").select(
            f"{_COLS_LANCAMENTOS_BASE}, contas(nome,cor,icone), categorias(nome,cor,icone), "
            "cartoes(nome,bandeira,cor), subcategorias(nome), potes(id,nome,cor,posicao), "
            "faturas!fk_lancamentos_fatura(mes,ano,status,data_vencimento,data_pagamento), membros(id, nome, cor, icone)"
        )
    )
    if data_inicio:
        query = query.gte("data_vencimento", data_inicio)
    if data_fim:
        query = query.lte("data_vencimento", data_fim)
    if filtros:
        for chave, valor in filtros.items():
            chave_s = str(chave or "").strip()
            if chave_s not in _FILTROS_LANCAMENTOS_PERMITIDOS:
                raise ValueError(f"Filtro não permitido: {chave_s}")
            query = query.eq(chave_s, valor)
    resp = query.order("data_vencimento", desc=True).order("data", desc=True).order("hora", desc=True).execute()
    itens = resp.data or []
    for it in itens:
        if isinstance(it, dict):
            pt_rel = it.get("potes")
            if isinstance(pt_rel, dict):
                it.setdefault("pote_nome", pt_rel.get("nome"))
                it.setdefault("pote_cor", pt_rel.get("cor"))
            fat_rel = it.get("faturas")
            if isinstance(fat_rel, dict):
                it.setdefault("fatura_status", fat_rel.get("status"))
                it.setdefault("fatura_mes", fat_rel.get("mes"))
                it.setdefault("fatura_ano", fat_rel.get("ano"))
    return itens















































def obter_lancamento(lancamento_id: str) -> dict | None:
    cols_sel = (
        f"{_COLS_LANCAMENTOS_BASE}, contas(nome,cor,icone), categorias(nome,cor,icone), "
        "cartoes(nome,bandeira,cor), subcategorias(nome), faturas!fk_lancamentos_fatura(mes,ano,status), membros(id, nome, cor, icone)"
    )
    try:
        q = (
            supabase.table("lancamentos")
            .select(cols_sel)
            .eq("id", lancamento_id)
        )
        resp = _aplicar_filtro_dono(q).maybe_single().execute()
        return resp.data
    except Exception:
        q2 = (
            supabase.table("lancamentos")
            .select(cols_sel)
            .eq("id", lancamento_id)
            .limit(1)
        )
        resp = _aplicar_filtro_dono(q2).execute()
        return resp.data[0] if (resp and resp.data) else None



def atualizar_lancamento(lancamento_id: str, dados: dict):
    invalidar_cache('lancamentos')
    invalidar_cache('cartoes')
    invalidar_cache('faturas')
    invalidar_cache('contas')
    invalidar_cache('caixinhas')
    invalidar_cache('resumo_caixinhas')
    invalidar_cache('potes_resumo')
    invalidar_cache('dashboard')
    invalidar_cache('calendario')
    payload_in = dict(dados or {})
    _validar_payload_lancamento(payload_in, parcial=True)
    _is_emp_upd, _pessoa_emp_upd, previsao_retorno = _sanitizar_emprestimo_lancamento(payload_in)
    _sanitizar_regra_lancamento(payload_in)
    cid_anterior = None
    subtipo_anterior = None
    if "caixinha_id" in payload_in or "forma_movimentacao" in payload_in or "subtipo" in payload_in:
        try:
            _ant = _aplicar_filtro_dono(supabase.table("lancamentos").select("caixinha_id, subtipo").eq("id", str(lancamento_id))).maybe_single().execute()
            _ant_data = (_ant.data or {}) if _ant else {}
            cid_anterior = _ant_data.get("caixinha_id")
            subtipo_anterior = _ant_data.get("subtipo")
        except Exception:
            cid_anterior = None
            subtipo_anterior = None
    eh_prov_atual = (
        str(subtipo_anterior or "").strip().lower() == "provisionamento"
        or str(payload_in.get("subtipo") or "").strip().lower() == "provisionamento"
    )
    if eh_prov_atual and cid_anterior and "caixinha_id" in payload_in and not str(payload_in.get("caixinha_id") or "").strip():
        # Provisão de DemBox nunca pode perder o caixinha_id ao editar data, conta, forma ou status
        payload_in["caixinha_id"] = cid_anterior
    _sanitizar_dembox_lancamento(payload_in, subtipo_atual=subtipo_anterior)
    payload_upd = _sanitizar_payload_update(payload_in)
    q_upd = supabase.table("lancamentos").update(payload_upd).eq("id", str(lancamento_id))
    resp = _aplicar_filtro_dono(q_upd).execute()

    # Sincroniza receita de reembolso vinculada enquanto estiver Pendente (nunca altera Pago)
    if any(k in payload_in for k in ("valor", "emprestimo_pessoa", "data", "descricao", "is_emprestimo")) or previsao_retorno is not None:
        try:
            from core.emprestimos import montar_descricao_reembolso, normalizar_pessoa_emprestimo

            q_reemb = (
                supabase.table("lancamentos")
                .select("id, descricao, emprestimo_pessoa, parcela_atual, total_parcelas, status")
                .eq("emprestimo_origem_id", str(lancamento_id))
                .eq("is_reembolso", True)
                .eq("status", "Pendente")
            )
            reembs = (_aplicar_filtro_dono(q_reemb).execute().data) or []
            row_atualizada = (resp.data[0] if resp and isinstance(resp.data, list) and resp.data else {})
            for r in reembs:
                upd_reemb: dict[str, Any] = {}
                if "valor" in payload_in and payload_in.get("valor") is not None:
                    upd_reemb["valor"] = round(float(payload_in["valor"]), 2)
                if "emprestimo_pessoa" in payload_in:
                    upd_reemb["emprestimo_pessoa"] = normalizar_pessoa_emprestimo(payload_in.get("emprestimo_pessoa")) or None
                if previsao_retorno is not None:
                    dt_iso = (
                        previsao_retorno.isoformat()
                        if hasattr(previsao_retorno, "isoformat")
                        else str(previsao_retorno)[:10]
                    )
                    if dt_iso:
                        upd_reemb["data"] = dt_iso
                        upd_reemb["data_vencimento"] = dt_iso
                elif "data" in payload_in and payload_in.get("data"):
                    dt_raw = payload_in["data"]
                    dt_iso = dt_raw.isoformat() if hasattr(dt_raw, "isoformat") else str(dt_raw)[:10]
                    if dt_iso:
                        upd_reemb["data"] = dt_iso
                        upd_reemb["data_vencimento"] = dt_iso
                if "emprestimo_pessoa" in payload_in or "descricao" in payload_in:
                    pessoa_ef = (
                        upd_reemb.get("emprestimo_pessoa")
                        if "emprestimo_pessoa" in upd_reemb
                        else (row_atualizada.get("emprestimo_pessoa") or r.get("emprestimo_pessoa") or "")
                    )
                    desc_ef = payload_in.get("descricao") or row_atualizada.get("descricao") or ""
                    upd_reemb["descricao"] = montar_descricao_reembolso(
                        pessoa_ef,
                        desc_ef,
                        parcela_atual=r.get("parcela_atual"),
                        total_parcelas=r.get("total_parcelas"),
                    )
                if upd_reemb:
                    q_u = (
                        supabase.table("lancamentos")
                        .update(upd_reemb)
                        .eq("id", str(r["id"]))
                        .eq("status", "Pendente")
                    )
                    _aplicar_filtro_dono(q_u).execute()
        except Exception as ex_sync:
            print(f"[SupabaseClient] Aviso ao sincronizar reembolso pendente de {lancamento_id}: {_sec.sanitizar_mensagem_log(ex_sync)}")

    if cid_anterior and str(cid_anterior) != str(payload_in.get("caixinha_id") or ""):
        # Desvinculo/troca: estorna o consumo no saldo do DemBox de origem
        try:
            recalcular_saldo_caixinha(str(cid_anterior))
        except Exception:
            pass
    cid_alvo = payload_in.get("caixinha_id")
    if not cid_alvo and resp and resp.data and isinstance(resp.data, list):
        cid_alvo = resp.data[0].get("caixinha_id")
    if cid_alvo:
        try:
            recalcular_saldo_caixinha(str(cid_alvo))
        except Exception:
            pass
    return resp















































def deletar_lancamento(lancamento_id: str):
    cid_alvo = None
    try:
        l_ref = _aplicar_filtro_dono(
            supabase.table("lancamentos")
            .select("caixinha_id")
            .eq("id", str(lancamento_id))
        ).maybe_single().execute()
        if l_ref and l_ref.data:
            cid_alvo = l_ref.data.get("caixinha_id")
    except Exception:
        cid_alvo = None

    # Remove reembolsos vinculados ainda Pendentes (preserva se já estiver Pago)
    try:
        q_reemb_del = (
            supabase.table("lancamentos")
            .delete()
            .eq("emprestimo_origem_id", str(lancamento_id))
            .eq("is_reembolso", True)
            .eq("status", "Pendente")
        )
        _aplicar_filtro_dono(q_reemb_del).execute()
    except Exception as ex_reemb:
        print(f"[SupabaseClient] Aviso ao remover reembolso pendente de {lancamento_id}: {_sec.sanitizar_mensagem_log(ex_reemb)}")

    q_del = supabase.table("lancamentos").delete().eq("id", lancamento_id)
    resp = _aplicar_filtro_dono(q_del).execute()

    if cid_alvo:
        try:
            recalcular_saldo_caixinha(str(cid_alvo))
        except Exception:
            pass

    invalidar_cache('lancamentos')
    invalidar_cache('cartoes')
    invalidar_cache('faturas')
    invalidar_cache('contas')
    invalidar_cache('caixinhas')
    invalidar_cache('resumo_caixinhas')
    invalidar_cache('potes_resumo')
    invalidar_cache('dashboard')
    invalidar_cache('calendario')
    return resp















































def importar_lancamentos_csv(lista: list[dict]) -> dict:















    """















    Importação em lote. Usa upsert com external_id para evitar duplicatas.















    Retorna {'inseridos': N, 'ignorados': M, 'erros': [...]}.















    """















    invalidar_cache("lancamentos")















    user = usuario_atual()















    inseridos, erros = 0, []















    # Upsert em lotes de 100 linhas para eliminar N+1 na importação CSV (fallback por item só em erro)
    preparados: list[dict] = []
    for item in lista:
        it_cp = dict(item)
        if user:
            it_cp["user_id"] = user.id
        it_cp.setdefault("fonte_importacao", "csv_mobills")
        preparados.append(it_cp)

    for inicio_lote in range(0, len(preparados), 100):
        lote = preparados[inicio_lote: inicio_lote + 100]
        try:
            supabase.table("lancamentos").upsert(
                lote,
                on_conflict="user_id,external_id",
                ignore_duplicates=True,
            ).execute()
            inseridos += len(lote)
        except Exception:
            for item in lote:
                try:
                    supabase.table("lancamentos").upsert(
                        item,
                        on_conflict="user_id,external_id",
                        ignore_duplicates=True,
                    ).execute()
                    inseridos += 1
                except Exception as ex:
                    erros.append({"item": item, "erro": _sec.mensagem_erro_amigavel(ex)})

    return {"inseridos": inseridos, "ignorados": len(lista) - inseridos - len(erros), "erros": erros}















































# =============================================================================















# TRANSAÇÕES RECORRENTES















# =============================================================================















def listar_recorrentes(forcar_atualizacao: bool = False) -> list:
    subchave = _visao_cache_key()
    if not forcar_atualizacao:
        cached = obter_cache("recorrentes", subchave=subchave)
        if cached is not None:
            return [dict(item) for item in cached]
    q = (
        supabase.table("transacoes_recorrentes")
        .select(_COLS_RECORRENTES)
        .eq("ativo", True)
        .order("descricao")
    )
    resp = _aplicar_filtro_dono(q).execute()
    dados = list(resp.data or [])
    salvar_cache("recorrentes", dados, subchave=subchave, ttl=300.0)
    return [dict(item) for item in dados]















































def criar_recorrente(dados: dict):
    payload = _sanitizar_payload_update(dados)
    if "valor" in payload and payload["valor"] is not None:
        payload["valor"] = _validar_valor_payload(payload["valor"], permitir_zero=False, permitir_negativo=False, nome_campo="Valor da recorrência")
    _forcar_owner_payload(payload, incluir_perfil_id=False)
    return supabase.table("transacoes_recorrentes").insert(payload).execute()















































def desativar_recorrente(recorrente_id: str):
    q = supabase.table("transacoes_recorrentes").update({"ativo": False}).eq("id", recorrente_id)
    resp = _aplicar_filtro_dono(q).execute()
    invalidar_cache("lancamentos")
    invalidar_cache("dashboard")
    return resp















































def criar_lancamento_recorrente(















    dados: dict,















    modo: str = "unica",















    frequencia: str = "mensal",















    quantidade: int = 1,















    valor_modo: str = "parcelado",















) -> dict:















    """















    Cria lançamentos com regras de recorrência atômicas (RPC).















    Modos: 'unica', 'parcelada', 'repetida', 'fixa'.















    """















    if quantidade is not None:
        try:
            qtd_int = int(quantidade)
        except (TypeError, ValueError) as exc:
            raise ValueError("Quantidade de parcelas/recorrências inválida.") from exc
        if qtd_int < 1 or qtd_int > _MAX_PARCELAS_RECORRENCIA:
            raise ValueError(f"Quantidade deve estar entre 1 e {_MAX_PARCELAS_RECORRENCIA}.")
        quantidade = qtd_int
    payload = _sanitizar_payload_update(dados)
    _validar_payload_lancamento(payload, parcial=False)
    _forcar_owner_payload(payload, incluir_perfil_id=True)

    is_emp, pessoa_emp, previsao_retorno = _sanitizar_emprestimo_lancamento(payload)
    _sanitizar_regra_lancamento(payload)
    _sanitizar_dembox_lancamento(payload)

    params = {
        "p_dados": payload,
        "p_modo": modo,
        "p_frequencia": frequencia,
        "p_quantidade": quantidade,
        "p_valor_modo": valor_modo,
    }

    resp = supabase.rpc("criar_lancamento_com_recorrencia", params).execute()
    res = resp.data if isinstance(resp.data, dict) else (resp.data or {})

    if is_emp and isinstance(res, dict):
        serie_id = res.get("serie_id")
        saidas_criadas: list[dict] = []
        try:
            if serie_id:
                q_mark = (
                    supabase.table("lancamentos")
                    .update({
                        "is_emprestimo": True,
                        "is_reembolso": False,
                        "emprestimo_pessoa": pessoa_emp or None,
                        "pote_id": None,
                        "regra": None,
                    })
                    .eq("serie_id", str(serie_id))
                )
                _aplicar_filtro_dono(q_mark).execute()

                q_sel = (
                    supabase.table("lancamentos")
                    .select(
                        "id, valor, data, data_vencimento, fatura_id, cartao_id, conta_id, "
                        "descricao, parcela_atual, total_parcelas, forma_movimentacao, membro_id, hora, "
                        "faturas(data_vencimento)"
                    )
                    .eq("serie_id", str(serie_id))
                    .order("parcela_atual")
                    .order("data")
                )
                saidas_criadas = (_aplicar_filtro_dono(q_sel).execute().data) or []

            if saidas_criadas:
                reembs = _criar_reembolsos_vinculados(
                    saidas_criadas,
                    pessoa=pessoa_emp,
                    descricao=payload.get("descricao"),
                    previsao_retorno=previsao_retorno,
                    conta_id=payload.get("conta_id"),
                    cartao_id=payload.get("cartao_id"),
                    forma_movimentacao=payload.get("forma_movimentacao"),
                    user_id=payload.get("user_id"),
                    perfil_id=payload.get("perfil_id"),
                    membro_id=payload.get("membro_id"),
                    hora=int(payload.get("hora") or 12),
                )
                res["reembolsos_criados"] = len(reembs)
        except Exception as ex_emp:
            print(f"[SupabaseClient] Aviso ao vincular empréstimo/reembolsos na série {serie_id}: {_sec.sanitizar_mensagem_log(ex_emp)}")

        for _k in ("lancamentos", "cartoes", "faturas", "contas", "potes_resumo", "dashboard", "calendario"):
            invalidar_cache(_k)

    return res















































def sanear_caixinhas_orfas() -> dict:
    """
    Saneamento idempotente de lancamentos 'Caixinha' sem DemBox (mes atual em diante):
    restaura o vinculo pela serie recorrente (ou por irmao inequivoco) e recalcula os DemBoxes.
    """
    try:
        resp = supabase.rpc("fn_sanear_caixinhas_orfas", {}).execute()
        res = resp.data if isinstance(resp.data, dict) else {}
        if res.get("lancamentos_serie") or res.get("lancamentos_inferidos") or res.get("series_corrigidas"):
            for chave in ("lancamentos", "caixinhas", "resumo_caixinhas", "potes_resumo", "dashboard", "calendario"):
                invalidar_cache(chave)
        return res
    except Exception as ex:
        _log_aviso("[SupabaseClient] Aviso no saneamento de DemBox orfaos", ex)
        return {"sucesso": False, "erro": _sec.mensagem_erro_amigavel(ex)}


def listar_caixinhas_orfas(data_inicio: str | None = None) -> list[dict]:
    """Lancamentos 'Caixinha' sem DemBox (a partir de data_inicio) para sinalizar na UI."""
    try:
        q = _aplicar_filtro_dono(
            supabase.table("lancamentos")
            .select("id, descricao, valor, data, status, categoria_id, recorrente_id")
            .is_("caixinha_id", "null")
            .ilike("forma_movimentacao", "%caixinha%")
            .order("data")
        )
        if data_inicio:
            q = q.gte("data", str(data_inicio))
        return q.execute().data or []
    except Exception as ex:
        print(f"[SupabaseClient] Aviso ao listar DemBox orfaos: {_sec.sanitizar_mensagem_log(ex)}")
        return []


def gerar_recorrentes_pendentes(ate: str = None) -> dict:















    """















    Executa a materialização de lançamentos de fixas pendentes até uma data limite.















    Idempotente: chamada automaticamente ao iniciar o app.















    """















    params = {}















    if ate:















        params["p_ate"] = ate















    resp = supabase.rpc("gerar_lancamentos_recorrentes", params).execute()
    # Rede de seguranca: restaura vinculos DemBox orfaos (idempotente) apos materializar a serie
    sanear_caixinhas_orfas()















    return resp.data or {}















































def atualizar_serie(serie_id: str, dados: dict, a_partir_de: str = None) -> dict:
    invalidar_cache('lancamentos')
    invalidar_cache('cartoes')
    invalidar_cache('faturas')
    invalidar_cache('contas')
    invalidar_cache('potes_resumo')
    invalidar_cache('dashboard')
    _sanitizar_regra_lancamento(dados)
    _sanitizar_dembox_lancamento(dados)















    """















    Atualiza lançamentos de uma série. Se a_partir_de for informado,















    atualiza apenas os lançamentos a partir daquela data (ex: 'este e os próximos').















    """















    params = {















        "p_serie_id": serie_id,















        "p_dados": dados,















    }















    if a_partir_de:















        params["p_a_partir_de"] = a_partir_de















    resp = supabase.rpc("atualizar_serie", params).execute()















    return resp.data or {}















































def excluir_serie(serie_id: str, a_partir_de: str = None) -> dict:
    """
    Exclui lançamentos de uma série. Se a_partir_de for informado,
    exclui apenas os lançamentos a partir daquela data (ex: 'este e os próximos').
    Remove automaticamente receitas de reembolso vinculadas que ainda estejam Pendentes.
    """
    try:
        q_ids = supabase.table("lancamentos").select("id").eq("serie_id", str(serie_id))
        if a_partir_de:
            q_ids = q_ids.gte("data", str(a_partir_de))
        rows_ids = (_aplicar_filtro_dono(q_ids).execute().data) or []
        origem_ids = [str(r["id"]) for r in rows_ids if r.get("id")]
        if origem_ids:
            q_del_r = (
                supabase.table("lancamentos")
                .delete()
                .in_("emprestimo_origem_id", origem_ids)
                .eq("is_reembolso", True)
                .eq("status", "Pendente")
            )
            _aplicar_filtro_dono(q_del_r).execute()
    except Exception as ex_reemb:
        print(f"[SupabaseClient] Aviso ao remover reembolsos pendentes da série {serie_id}: {_sec.sanitizar_mensagem_log(ex_reemb)}")

    params = {
        "p_serie_id": serie_id,
    }
    if a_partir_de:
        params["p_a_partir_de"] = a_partir_de

    resp = supabase.rpc("excluir_serie", params).execute()
    for _k in ("lancamentos", "cartoes", "faturas", "contas", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(_k)
    return resp.data or {}











def recalcular_totais_faturas(faturas_ids: list[str]) -> dict:
    """Recalcula atomicamente o valor_total de uma lista de faturas via RPC no Supabase."""
    if not faturas_ids:
        return {"sucesso": True}
    try:
        clean_ids = [str(f) for f in faturas_ids if f]
        resp = supabase.rpc("fn_recalcular_totais_faturas", {"p_faturas_ids": clean_ids}).execute()
        return {"sucesso": True, "data": resp.data}
    except Exception as ex:
        _log_aviso("[Supabase] Erro ao recalcular totais das faturas", ex)
        return {"sucesso": False, "erro": _sec.mensagem_erro_amigavel(ex)}











def deslocar_faturas_parcelamento(lancamento_id: str, nova_fatura_id: str, aplicar_cascata: bool = True) -> dict:
    """Desloca a fatura do lançamento informado e opcionalmente parcelas subsequentes."""
    if not lancamento_id or not nova_fatura_id:
        return {"sucesso": False, "erro": "Parâmetros inválidos"}
    try:
        resp = supabase.rpc("fn_deslocar_faturas_parcelamento", {
            "p_lancamento_id": lancamento_id,
            "p_nova_fatura_id": nova_fatura_id,
            "p_aplicar_cascata": aplicar_cascata,
        }).execute()
        return resp.data or {}
    except Exception as ex:
        _log_aviso("[Supabase] Erro ao deslocar faturas parcelamento", ex)
        return {"sucesso": False, "erro": _sec.mensagem_erro_amigavel(ex)}











def redimensionar_parcelamento(serie_id: str, novo_total: int, novo_valor_parcela: float = None) -> dict:
    """Altera o número total de parcelas de uma compra parcelada (com limites seguros)."""
    if not serie_id or novo_total < 1 or novo_total > _MAX_PARCELAS_RECORRENCIA:
        return {"sucesso": False, "erro": "Parâmetros inválidos"}
    try:
        params: dict[str, Any] = {
            "p_serie_id": serie_id,
            "p_novo_total": int(novo_total),
        }
        if novo_valor_parcela is not None:
            params["p_novo_valor_parcela"] = _validar_valor_payload(
                novo_valor_parcela, permitir_zero=False, permitir_negativo=False, nome_campo="Valor da parcela"
            )
        resp = supabase.rpc("fn_redimensionar_parcelamento", params).execute()
        return resp.data or {}
    except Exception as ex:
        _log_aviso("[Supabase] Erro ao redimensionar parcelamento", ex)
        return {"sucesso": False, "erro": _sec.mensagem_erro_amigavel(ex)}











def obter_resumo_serie_parcelamento(serie_id: str) -> dict:
    """Retorna o resumo detalhado das parcelas de uma compra parcelada pelo serie_id."""
    if not serie_id:
        return {"sucesso": False, "total": 0, "pagas": 0, "parcelas": []}
    try:
        q = (
            supabase.table("lancamentos")
            .select("id, parcela_atual, total_parcelas, fatura_id, status, data, valor, descricao, cartao_id")
            .eq("serie_id", serie_id)
            .order("parcela_atual", desc=False)
        )
        resp = _aplicar_filtro_dono(q).execute()
        parcelas = resp.data or []
        pagas = sum(1 for p in parcelas if p.get("status") == "Pago")
        return {
            "sucesso": True,
            "total": len(parcelas),
            "max_parcela": max((p.get("parcela_atual") or 0) for p in parcelas) if parcelas else 0,
            "pagas": pagas,
            "pendentes": len(parcelas) - pagas,
            "parcelas": parcelas,
        }
    except Exception as ex:
        _log_aviso("[Supabase] Erro ao obter resumo da série", ex)
        return {"sucesso": False, "total": 0, "pagas": 0, "parcelas": []}



































































# =============================================================================















# OBJETIVOS / METAS















# =============================================================================















def listar_objetivos() -> list:
    q = (
        supabase.table("objetivos")
        .select("*")
        .eq("ativo", True)
        .order("data_limite")
    )
    resp = _aplicar_filtro_dono(q).execute()
    return resp.data or []















































def criar_objetivo(dados: dict):
    payload = _sanitizar_payload_update(dados)
    for k in ("valor_alvo", "valor_atual"):
        if k in payload and payload[k] is not None:
            payload[k] = _validar_valor_payload(payload[k], permitir_zero=True, permitir_negativo=False, nome_campo=k)
    _forcar_owner_payload(payload, incluir_perfil_id=False)
    return supabase.table("objetivos").insert(payload).execute()















































def atualizar_objetivo(objetivo_id: str, dados: dict):
    payload = _sanitizar_payload_update(dados)
    for k in ("valor_alvo", "valor_atual"):
        if k in payload and payload[k] is not None:
            payload[k] = _validar_valor_payload(payload[k], permitir_zero=True, permitir_negativo=False, nome_campo=k)
    q = supabase.table("objetivos").update(payload).eq("id", objetivo_id)
    return _aplicar_filtro_dono(q).execute()















































def deletar_objetivo(objetivo_id: str):
    q = supabase.table("objetivos").update({"ativo": False}).eq("id", objetivo_id)
    return _aplicar_filtro_dono(q).execute()















































# =============================================================================















# RPCs DO DASHBOARD E MÓDULOS (processamento no PostgreSQL)















# =============================================================================















def obter_dashboard_periodo(data_inicio: str, data_fim: str) -> dict:















    """















    Chama a RPC consolidada 'get_dashboard_periodo' para qualquer intervalo de datas.















    Retorna: {















      overview: {receitas, despesas, saldo, saldo_contas, total_faturas, periodo_inicio, periodo_fim},















      despesas_por_categoria: {total, categorias: [...]},















      receitas_por_categoria: {total, categorias: [...]},















      frequencia_diaria: [...],















      despesas_por_forma: [...]















    }















    """















    params = {
        "p_data_inicio": str(data_inicio),
        "p_data_fim": str(data_fim),
    }
    subchave = f"{_visao_cache_key()}|{params['p_data_inicio']}|{params['p_data_fim']}"
    cached = obter_cache("dashboard_periodo", subchave=subchave)
    if isinstance(cached, dict):
        import copy as _cp
        return _cp.deepcopy(cached)
    resp = supabase.rpc("get_dashboard_periodo", params).execute()
    dados = resp.data or {}
    if isinstance(dados, dict) and dados:
        import copy as _cp
        salvar_cache("dashboard_periodo", _cp.deepcopy(dados), subchave=subchave, ttl=TTL_DADOS_VOLATEIS)
    return dados















































def obter_overview_dashboard(















    mes: int = None,















    ano: int = None,















    data_inicio: str = None,















    data_fim: str = None,















) -> dict:















    """















    Chama a RPC 'get_dashboard_overview' (ou 'get_dashboard_periodo' quando período livre).















    Retorna: {receitas, despesas, saldo, saldo_contas, total_faturas, periodo_*}















    """















    if data_inicio and data_fim:















        pacote = obter_dashboard_periodo(data_inicio, data_fim)















        if isinstance(pacote, dict) and "overview" in pacote:















            return pacote["overview"] or {}















    params: dict = {}















    if mes:















        params["p_mes"] = mes















    if ano:















        params["p_ano"] = ano















    resp = supabase.rpc("get_dashboard_overview", params).execute()















    return resp.data or {}















































def obter_despesas_por_categoria(















    mes: int = None,















    ano: int = None,















    data_inicio: str = None,















    data_fim: str = None,















) -> dict:















    """Chama 'get_despesas_por_categoria' (ou via período livre). Retorna {total, categorias: [...]}"""















    if data_inicio and data_fim:















        pacote = obter_dashboard_periodo(data_inicio, data_fim)















        if isinstance(pacote, dict) and "despesas_por_categoria" in pacote:















            return pacote["despesas_por_categoria"] or {"total": 0, "categorias": []}















    params: dict = {}















    if mes:















        params["p_mes"] = mes















    if ano:















        params["p_ano"] = ano















    resp = supabase.rpc("get_despesas_por_categoria", params).execute()















    return resp.data or {"total": 0, "categorias": []}















































def obter_receitas_por_categoria(















    mes: int = None,















    ano: int = None,















    data_inicio: str = None,















    data_fim: str = None,















) -> dict:















    """Chama 'get_receitas_por_categoria' (ou via período livre). Retorna {total, categorias: [...]}"""















    if data_inicio and data_fim:















        pacote = obter_dashboard_periodo(data_inicio, data_fim)















        if isinstance(pacote, dict) and "receitas_por_categoria" in pacote:















            return pacote["receitas_por_categoria"] or {"total": 0, "categorias": []}















    params: dict = {}















    if mes:















        params["p_mes"] = mes















    if ano:















        params["p_ano"] = ano















    resp = supabase.rpc("get_receitas_por_categoria", params).execute()















    return resp.data or {"total": 0, "categorias": []}















































def obter_balanco_6_meses() -> list:















    """Chama 'get_balanco_ultimos_6_meses'. Retorna [{mes, ano, label, receitas, despesas, saldo}]"""















    resp = supabase.rpc("get_balanco_ultimos_6_meses", {}).execute()















    return resp.data or []















































def obter_frequencia_gastos(















    mes: int = None,















    ano: int = None,















    data_inicio: str = None,















    data_fim: str = None,















) -> list:















    """Chama 'get_frequencia_gastos_mes' (ou via período livre). Retorna [{data, dia, despesas, receitas}]"""















    if data_inicio and data_fim:















        pacote = obter_dashboard_periodo(data_inicio, data_fim)















        if isinstance(pacote, dict) and "frequencia_diaria" in pacote:















            return pacote["frequencia_diaria"] or []















    params: dict = {}















    if mes:















        params["p_mes"] = mes















    if ano:















        params["p_ano"] = ano















    resp = supabase.rpc("get_frequencia_gastos_mes", params).execute()















    return resp.data or []















































def obter_resumo_contas(forcar_atualizacao: bool = False) -> dict:
    """Chama 'get_resumo_contas'. Retorna {saldo_total_atual, saldo_total_previsto, contas:[...]}"""
    subchave = _visao_cache_key()
    if not forcar_atualizacao:
        cached = obter_cache("resumo_contas", subchave=subchave)
        if isinstance(cached, dict):
            return dict(cached)
    resp = supabase.rpc("get_resumo_contas", {}).execute()
    dados = resp.data or {"saldo_total_atual": 0, "saldo_total_previsto": 0, "contas": []}
    if isinstance(dados, dict):
        salvar_cache("resumo_contas", dict(dados), subchave=subchave, ttl=TTL_RESUMO_POTES)
    return dados


def obter_resumo_cartoes(mes: int = None, ano: int = None, forcar_atualizacao: bool = False) -> dict:
    """Chama 'get_resumo_cartoes'. Retorna {total_limite, total_disponivel, total_faturas, cartoes:[...]}"""
    subchave = f"{_visao_cache_key()}|{mes or ''}|{ano or ''}"
    if not forcar_atualizacao:
        cached = obter_cache("resumo_cartoes", subchave=subchave)
        if isinstance(cached, dict):
            import copy as _cp
            return _cp.deepcopy(cached)

    params: dict = {}
    if mes:
        params["p_mes"] = mes
    if ano:
        params["p_ano"] = ano
    resp = supabase.rpc("get_resumo_cartoes", params).execute()

    data = resp.data or {"total_limite": 0, "total_disponivel": 0, "total_faturas": 0, "cartoes": []}
    if isinstance(data, dict) and isinstance(data.get("cartoes"), list):
        cartoes_res = list(data["cartoes"])
        precisa_enriquecer = any(
            isinstance(c, dict) and (
                "conta_id" not in c
                or "ultimos_digitos" not in c
                or "cor_primaria" not in c
            )
            for c in cartoes_res
        )
        mapa_cartoes: dict[str, dict] = {}
        if precisa_enriquecer:
            try:
                for c_full in listar_cartoes():
                    if isinstance(c_full, dict) and c_full.get("id"):
                        mapa_cartoes[str(c_full["id"])] = c_full
            except Exception:
                mapa_cartoes = {}
        enriquecidos = []
        for c in cartoes_res:
            if not isinstance(c, dict):
                enriquecidos.append(c)
                continue
            item = dict(c)
            extra = mapa_cartoes.get(str(item.get("id") or ""))
            if extra:
                for campo in ("conta_id", "conta_debito_id", "ultimos_digitos", "cor_primaria", "cor_secundaria", "cor_terciaria"):
                    if campo not in item or item.get(campo) is None:
                        if extra.get(campo) is not None:
                            item[campo] = extra.get(campo)
            enriquecidos.append(_normalizar_campos_cartao_dict(item))
        data = {**data, "cartoes": enriquecidos}

    if isinstance(data, dict):
        import copy as _cp
        salvar_cache("resumo_cartoes", _cp.deepcopy(data), subchave=subchave, ttl=TTL_RESUMO_POTES)
    return data















































def obter_lancamentos_calendario(mes: int, ano: int) -> list:















    """Chama 'get_lancamentos_calendario'. Retorna [{data, dia, lancamentos:[...], total_despesas, total_receitas}]"""















    resp = supabase.rpc("get_lancamentos_calendario", {"p_mes": mes, "p_ano": ano}).execute()















    return resp.data or []















































# Mantém compatibilidade com código antigo















def obter_totais_dashboard(data_inicio: str = None, data_fim: str = None) -> dict:















    """Legado - mantido para nao quebrar dashboard_view.py atual."""















    params: dict = {}















    if data_inicio:















        params["p_data_inicio"] = data_inicio















    if data_fim:















        params["p_data_fim"] = data_fim















    resp = supabase.rpc("get_financial_totals", params).execute()















    return resp.data or {"receitas": 0, "despesas": 0, "saldo": 0}















































def obter_resumo_5030(data_inicio: str = None, data_fim: str = None) -> dict:















    """Retorna o resumo da Regra 50/30/20 filtrado por período."""















    params: dict = {}















    if data_inicio:















        params["p_data_inicio"] = str(data_inicio)















    if data_fim:















        params["p_data_fim"] = str(data_fim)















    resp = supabase.rpc("get_regra_50_30_20_summary", params).execute()















    return resp.data or {}















































# =============================================================================















# RELATÓRIOS MODULARES & DRILL-DOWN (RPCs Migração 008)















# =============================================================================















def obter_relatorio_lancamentos(















    data_inicio: str,















    data_fim: str,















    filtros: dict | None = None,















    limite: int = 50,















    offset: int = 0,















) -> dict:















    """















    Chama 'get_relatorio_lancamentos'.















    Retorna {totais, por_categoria, por_subcategoria, por_dia, por_forma, lancamentos, total_registros}.















    """















    vazio = {















        "totais": {















            "receitas": 0.0,















            "despesas": 0.0,















            "transferencias": 0.0,















            "saldo": 0.0,















            "total_filtrado": 0.0,















            "pago": 0.0,















            "pendente": 0.0,















            "qtd": 0,















            "media_diaria": 0.0,















        },















        "por_categoria": [],















        "por_subcategoria": [],















        "por_dia": [],















        "por_forma": [],















        "lancamentos": [],















        "total_registros": 0,















    }















    params = {















        "p_data_inicio": str(data_inicio)[:10],















        "p_data_fim": str(data_fim)[:10],















        "p_filtros": filtros or {},















        "p_limite": int(limite),















        "p_offset": int(offset),















    }















    resp = supabase.rpc("get_relatorio_lancamentos", params).execute()















    if isinstance(resp.data, dict):















        return {**vazio, **resp.data}















    return vazio















































def obter_lista_contas_resumo(















    data_inicio: str | None = None,















    data_fim: str | None = None,















) -> dict:















    """















    Chama 'get_lista_contas_resumo'.















    Retorna {saldo_total_atual, saldo_total_previsto, entradas_periodo_total, saidas_periodo_total, contas: [...]}.















    """















    vazio = {















        "saldo_total_atual": 0.0,















        "saldo_total_previsto": 0.0,















        "entradas_periodo_total": 0.0,















        "saidas_periodo_total": 0.0,















        "contas": [],















    }















    params: dict = {}















    if data_inicio:















        params["p_data_inicio"] = str(data_inicio)[:10]















    if data_fim:
        params["p_data_fim"] = str(data_fim)[:10]

    subchave = f"{_visao_cache_key()}|{params.get('p_data_inicio', '')}|{params.get('p_data_fim', '')}"
    cached = obter_cache("lista_contas_resumo", subchave=subchave)
    if isinstance(cached, dict):
        import copy as _cp
        return _cp.deepcopy(cached)

    resp = supabase.rpc("get_lista_contas_resumo", params).execute()
    if isinstance(resp.data, dict):
        res = {**vazio, **resp.data}
        import copy as _cp
        salvar_cache("lista_contas_resumo", _cp.deepcopy(res), subchave=subchave, ttl=TTL_RESUMO_POTES)
        return res
    return vazio















































def obter_relatorio_conta(















    conta_id: str,















    data_inicio: str,















    data_fim: str,















    filtros: dict | None = None,















    limite: int = 50,















    offset: int = 0,















) -> dict:















    """















    Chama 'get_relatorio_conta'.















    Retorna {conta, saldo_inicial, entradas, saidas, saldo_final, saldo_previsto_fim, evolucao_saldo, por_categoria, lancamentos, total_registros}.















    """















    vazio = {















        "conta": None,















        "saldo_inicial": 0.0,















        "entradas": 0.0,















        "saidas": 0.0,















        "entradas_pendentes": 0.0,















        "saidas_pendentes": 0.0,















        "saldo_final": 0.0,















        "saldo_previsto_fim": 0.0,















        "evolucao_saldo": [],















        "por_categoria": [],















        "lancamentos": [],















        "total_registros": 0,















    }















    params = {















        "p_conta_id": str(conta_id),















        "p_data_inicio": str(data_inicio)[:10],















        "p_data_fim": str(data_fim)[:10],















        "p_filtros": filtros or {},















        "p_limite": int(limite),















        "p_offset": int(offset),















    }















    resp = supabase.rpc("get_relatorio_conta", params).execute()















    if isinstance(resp.data, dict):















        return {**vazio, **resp.data}















    return vazio















































def obter_relatorio_cartao(















    cartao_id: str,















    data_inicio: str,















    data_fim: str,















    filtros: dict | None = None,















    limite: int = 50,















    offset: int = 0,















) -> dict:















    """















    Chama 'get_relatorio_cartao'.















    Retorna {cartao, totais, kpis, faturas, por_categoria, lancamentos, total_registros}.















    """















    vazio = {















        "cartao": None,















        "totais": {















            "gasto_periodo": 0.0,















            "total_gasto_periodo": 0.0,















            "qtd_compras": 0,















            "ticket_medio": 0.0,















            "total_parcelado": 0.0,















            "total_avista": 0.0,















            "total_a_vista": 0.0,















        },















        "kpis": {















            "gasto_periodo": 0.0,















            "total_gasto_periodo": 0.0,















            "qtd_compras": 0,















            "ticket_medio": 0.0,















            "total_parcelado": 0.0,















            "total_avista": 0.0,















            "total_a_vista": 0.0,















            "limite_total": 0.0,















            "limite_disponivel": 0.0,















        },















        "faturas": [],
        "fatura_selecionada": {},
        "por_categoria": [],
        "por_pote": [],
        "lancamentos": [],
        "total_registros": 0,
    }















    params = {















        "p_cartao_id": str(cartao_id),















        "p_data_inicio": str(data_inicio)[:10],















        "p_data_fim": str(data_fim)[:10],















        "p_filtros": filtros or {},















        "p_limite": int(limite),















        "p_offset": int(offset),















    }















    try:















        resp = supabase.rpc("get_relatorio_cartao", params).execute()















        if isinstance(resp.data, dict) and not resp.data.get("erro"):















            d = {**vazio, **resp.data}















        else:















            d = dict(vazio)















    except Exception as ex:















        print(f"[SupabaseClient] Erro ao chamar get_relatorio_cartao: {_sec.sanitizar_mensagem_log(ex)}")















        d = dict(vazio)































    # 1. Hidratação e garantia de integridade do cartão de crédito















    c_obj = d.get("cartao")















    if not c_obj or not isinstance(c_obj, dict) or float(c_obj.get("limite_total", 0) or 0) == 0:















        c_fallback = obter_cartao(cartao_id)















        if c_fallback:















            d["cartao"] = {**(c_obj or {}), **c_fallback}















            c_obj = d["cartao"]































    tot = d.get("totais") or {}















    kpis = d.get("kpis") or {}















    gasto = float(tot.get("gasto_periodo") or kpis.get("total_gasto_periodo") or tot.get("total_gasto_periodo") or 0)















    tot_parc = float(tot.get("total_parcelado") or kpis.get("total_parcelado") or 0)















    tot_av = float(tot.get("total_avista") or kpis.get("total_a_vista") or tot.get("total_a_vista") or 0)















    qtd = int(tot.get("qtd_compras") or kpis.get("qtd_compras") or len(d.get("lancamentos") or []))































    # 2. Recálculo e sincronização de limites e saldo devedor















    lim_tot_card = float((c_obj or {}).get("limite_total") or kpis.get("limite_total") or 0.0)















    saldo_usado = obter_total_em_uso_cartao(cartao_id)















    usado_final = max(saldo_usado, gasto)















    lim_disp_card = max(0.0, lim_tot_card - usado_final) if lim_tot_card > 0 else 0.0































    consolidado = {















        "gasto_periodo": gasto,















        "total_gasto_periodo": gasto,















        "qtd_compras": qtd,















        "total_parcelado": tot_parc,















        "total_avista": tot_av,















        "total_a_vista": tot_av,















        "limite_total": lim_tot_card,















        "limite_disponivel": lim_disp_card,















        "limite_usado": usado_final,















    }















    d["totais"] = {**tot, **consolidado}















    d["kpis"] = {**kpis, **consolidado}















    if isinstance(d.get("cartao"), dict):
        d["cartao"]["limite_total"] = lim_tot_card
        d["cartao"]["limite_disponivel"] = lim_disp_card
        d["cartao"]["limite_usado"] = usado_final

    # 3. Sincronização de categorias e potes nos itens da fatura
    d["por_categoria"] = d.get("por_categoria") or d.get("categorias") or []
    d["por_pote"] = d.get("por_pote") or []

    lancs_cartao = d.get("lancamentos") or []
    precisa_hidratar_pote = any(
        isinstance(it, dict) and (it.get("pote_id") or it.get("regra")) and not it.get("pote_nome")
        for it in lancs_cartao
    )
    mapa_potes: dict[str, dict] = {}
    if precisa_hidratar_pote:
        try:
            for pt in (listar_potes() or []):
                if isinstance(pt, dict) and pt.get("id"):
                    mapa_potes[str(pt["id"])] = pt
        except Exception:
            pass
    from core.potes import POTES_PADRAO
    mapa_por_pos = {int(p["posicao"]): p for p in POTES_PADRAO}
    mapa_por_nome = {str(p["nome"]).strip().lower(): p for p in POTES_PADRAO}

    for it in lancs_cartao:
        if not isinstance(it, dict):
            continue
        pid = str(it.get("pote_id") or "")
        if pid and not it.get("pote_nome") and pid in mapa_potes:
            it["pote_nome"] = mapa_potes[pid].get("nome")
            it["pote_cor"] = mapa_potes[pid].get("cor")
        elif not it.get("pote_nome"):
            pos = it.get("pote_posicao")
            regra_raw = str(it.get("regra") or "").strip().lower()
            p_fb = mapa_por_pos.get(int(pos)) if isinstance(pos, int) else mapa_por_nome.get(regra_raw)
            if p_fb:
                it["pote_nome"] = p_fb.get("nome")
                it["pote_cor"] = p_fb.get("cor")

    return d















































# =============================================================================















# POTES FINANCEIROS (6 potes fixos — migração 009)















# =============================================================================















def garantir_potes() -> None:















    """Auto-cura: cria os 6 potes padrão caso o usuário ainda não os possua."""















    supabase.rpc("garantir_potes", {}).execute()















































def listar_potes(



    forcar_atualizacao: bool = False,



    mes: int | None = None,



    ano: int | None = None,



) -> list:



    """



    Retorna os 6 potes do usuário ordenados por posição para o mês/ano informado



    (ou mês/ano atual caso omitido). Usa `listar_potes_mes` no Supabase com herança inteligente.



    """



    sub_k = f"{int(ano)}_{int(mes)}" if (mes is not None and ano is not None) else None



    if not forcar_atualizacao:



        cached = obter_cache("potes", subchave=sub_k)



        if cached is not None:



            return list(cached)







    dados: list = []



    try:



        params: dict[str, Any] = {}



        if mes is not None:



            params["p_mes"] = int(mes)



        if ano is not None:



            params["p_ano"] = int(ano)



        resp_m = supabase.rpc("listar_potes_mes", params).execute()



        if isinstance(resp_m.data, list) and len(resp_m.data) == 6:



            dados = resp_m.data



    except Exception:



        dados = []







    if not dados:



        resp = _aplicar_filtro_dono(supabase.table("potes").select("*").order("posicao")).execute()



        if not resp.data:



            garantir_potes()



            resp = _aplicar_filtro_dono(supabase.table("potes").select("*").order("posicao")).execute()



        dados = resp.data or []







    salvar_cache("potes", dados, subchave=sub_k, ttl=TTL_CADASTROS_BASE)



    return dados











def salvar_potes(



    itens: list[dict],



    mes: int | None = None,



    ano: int | None = None,



) -> list:



    """



    Atualiza nome/percentual dos 6 potes de forma atômica para o mês/ano específico



    (sem sobrescrever as metas de outros meses).



    itens: [{"id", "nome", "percentual"}]. O banco revalida a soma == 100.



    """



    dados: list = []



    try:



        params: dict[str, Any] = {"p_potes": itens}



        if mes is not None:



            params["p_mes"] = int(mes)



        if ano is not None:



            params["p_ano"] = int(ano)



        resp = supabase.rpc("salvar_potes_mes", params).execute()



        dados = resp.data or []



    except Exception:



        resp = supabase.rpc("salvar_potes", {"p_potes": itens}).execute()



        dados = resp.data or []







    invalidar_cache("potes")



    invalidar_cache("potes_resumo")



    sub_k = f"{int(ano)}_{int(mes)}" if (mes is not None and ano is not None) else None



    salvar_cache("potes", dados, subchave=sub_k, ttl=TTL_CADASTROS_BASE)



    return dados











def obter_config_caixa_livre_mes(



    mes: int | None = None,



    ano: int | None = None,



    forcar_atualizacao: bool = False,



) -> dict:



    """



    Retorna a configuração mensal de retenção do Caixa Livre (Sobra do Período)



    para o mês/ano informado ({mes, ano, pct_investimento, personalizado_no_mes}).



    """



    from datetime import date as _date



    hoje_d = _date.today()



    m = int(mes) if mes is not None else hoje_d.month



    a = int(ano) if ano is not None else hoje_d.year



    sub_k = f"{a}_{m}"







    if not forcar_atualizacao:



        cached = obter_cache("caixa_livre_config", subchave=sub_k)



        if isinstance(cached, dict):



            return dict(cached)







    padrao = {



        "mes": m,



        "ano": a,



        "pct_investimento": 50.0,



        "personalizado_no_mes": False,



        "mes_origem": m,



        "ano_origem": a,



    }



    try:



        resp = supabase.rpc("obter_config_caixa_livre_mes", {"p_mes": m, "p_ano": a}).execute()



        if isinstance(resp.data, dict):



            res = {**padrao, **resp.data}



            salvar_cache("caixa_livre_config", res, subchave=sub_k, ttl=TTL_CADASTROS_BASE)



            return res



    except Exception:



        pass



    return padrao











def salvar_config_caixa_livre_mes(



    mes: int,



    ano: int,



    pct_investimento: float,



) -> dict:



    """



    Salva no Supabase o percentual de retenção (Investimento/Poupança vs Livre)



    do Caixa Livre exclusivamente para o mês/ano informado.



    """



    m = max(1, min(12, int(mes)))



    a = int(ano)



    pct = round(max(0.0, min(100.0, float(pct_investimento))), 1)



    sub_k = f"{a}_{m}"



    res = {



        "mes": m,



        "ano": a,



        "pct_investimento": pct,



        "personalizado_no_mes": True,



        "mes_origem": m,



        "ano_origem": a,



    }



    try:



        resp = supabase.rpc(



            "salvar_config_caixa_livre_mes",



            {"p_mes": m, "p_ano": a, "p_pct_investimento": pct},



        ).execute()



        if isinstance(resp.data, dict):



            res.update(resp.data)



    except Exception as ex:
        invalidar_cache("caixa_livre_config")
        _log_aviso("[Supabase] Erro ao salvar config caixa livre", ex)
        raise RuntimeError(_sec.mensagem_erro_amigavel(ex, "Não foi possível salvar a configuração do mês.")) from ex
    invalidar_cache("caixa_livre_config")
    salvar_cache("caixa_livre_config", res, subchave=sub_k, ttl=TTL_CADASTROS_BASE)
    return res


def salvar_config_dinamica_potes_mes(
    mes: int,
    ano: int,
    *,
    pct_investimento: float | None = None,
    dia_a_dia_teto_manual: float | None = None,
    limpar_dia_a_dia_manual: bool = False,
    modos_potes: dict | None = None,
    pct_renda_extra: float | None = None,
    dias_aporte_preferidos: list[int] | None = None,
    extras_dispensados: list[str] | None = None,
) -> dict:
    """
    Persiste no Supabase as configurações dinâmicas dos 6 Potes, GPS de Aportes
    e Radar de Renda Extra para o mês/ano informado (via RPC dedicada sem sobrecarga).
    """
    m = max(1, min(12, int(mes)))
    a = int(ano)
    sub_k = f"{a}_{m}"
    params: dict = {
        "p_mes": m,
        "p_ano": a,
        "p_pct_investimento": round(max(0.0, min(100.0, float(pct_investimento))), 1) if pct_investimento is not None else None,
        "p_dia_a_dia_teto_manual": round(max(0.0, float(dia_a_dia_teto_manual)), 2) if dia_a_dia_teto_manual is not None else None,
        "p_limpar_dia_a_dia_manual": bool(limpar_dia_a_dia_manual),
        "p_modos_potes": dict(modos_potes) if isinstance(modos_potes, dict) else None,
        "p_pct_renda_extra": round(max(0.0, min(100.0, float(pct_renda_extra))), 1) if pct_renda_extra is not None else None,
        "p_dias_aporte_preferidos": [int(x) for x in dias_aporte_preferidos] if dias_aporte_preferidos is not None else None,
        "p_extras_dispensados": [str(x) for x in extras_dispensados] if extras_dispensados is not None else None,
    }
    res: dict = {"mes": m, "ano": a, "personalizado_no_mes": True}
    try:
        resp = supabase.rpc("salvar_config_dinamica_potes_mes", params).execute()
        if isinstance(resp.data, dict):
            res.update(resp.data)
    except Exception as ex:
        invalidar_cache("caixa_livre_config")
        invalidar_cache("potes_resumo")
        _log_aviso(f"[Supabase] Erro ao salvar config dinamica potes ({m}/{a})", ex)
        raise RuntimeError(_sec.mensagem_erro_amigavel(ex, "Não foi possível salvar a configuração dos potes.")) from ex

    invalidar_cache("caixa_livre_config")
    invalidar_cache("potes_resumo")
    salvar_cache("caixa_livre_config", res, subchave=sub_k, ttl=TTL_CADASTROS_BASE)
    return res















































def ler_renda_referencia() -> float:















    perfil = ler_perfil() or {}















    return float(perfil.get("renda_referencia") or 0)















































def salvar_renda_referencia(valor: float):















    return atualizar_perfil({"renda_referencia": valor})















































def registrar_distribuicao_receita(lancamento_id: str, itens: list[dict]) -> int:















    """Grava a distribuição (1 linha por pote) de uma receita já inserida."""















    resp = supabase.rpc(















        "registrar_distribuicao_receita",















        {"p_lancamento_id": lancamento_id, "p_itens": itens},















    ).execute()
    invalidar_cache("potes")
    invalidar_cache("dashboard")
    return resp.data or 0















































def obter_resumo_potes(
    data_inicio: str,
    data_fim: str,
    forcar_atualizacao: bool = False,
    piso_custos_fixos: float = 1150.00,
) -> dict:
    """Resumo mensal dos 6 Potes via RPC canônica get_potes_resumo (Regra 7.1 anti-cache poisoning)."""
    piso_val = _validar_valor_payload(piso_custos_fixos, permitir_zero=True, permitir_negativo=False, nome_campo="Piso custos fixos")
    chave_p = f"{_visao_cache_key()}|{data_inicio}_{data_fim}_{piso_val}"
    if not forcar_atualizacao:
        cached = obter_cache("potes_resumo", subchave=chave_p)
        if cached is not None:
            return dict(cached)

    padrao = {"renda": 0, "total_gasto": 0, "saldo": 0,
              "percentual_renda_usado": 0, "potes": [],
              "sem_pote": {"qtd": 0, "total": 0}}
    rpc_ok = False
    try:
        resp = supabase.rpc(
            "get_potes_resumo",
            {"p_data_inicio": data_inicio, "p_data_fim": data_fim, "p_piso_fixos": piso_val},
        ).execute()
        if resp and resp.data:
            dados = resp.data
            rpc_ok = True
        else:
            dados = padrao
    except Exception:
        try:
            resp = supabase.rpc(
                "get_potes_resumo",
                {"p_data_inicio": data_inicio, "p_data_fim": data_fim},
            ).execute()
            if resp and resp.data:
                dados = resp.data
                rpc_ok = True
            else:
                dados = padrao
        except Exception as ex_rpc:
            _log_aviso("[SupabaseClient] Falha em get_potes_resumo (cache não gravado)", ex_rpc)
            dados = padrao

    if not dados.get("potes"):
        try:
            from datetime import date as _dt_d
            d_obj = _dt_d.fromisoformat(str(data_inicio)[:10])
            m_ref, a_ref = d_obj.month, d_obj.year
        except Exception:
            m_ref, a_ref = None, None
        try:
            potes_lista = listar_potes(forcar_atualizacao=forcar_atualizacao, mes=m_ref, ano=a_ref)
        except Exception:
            potes_lista = []
        if isinstance(dados, dict):
            dados["potes"] = potes_lista or []
            dados["mes_ref"] = m_ref
            dados["ano_ref"] = a_ref

    # Regra 7.1 (Anti-Cache Poisoning): NUNCA gravar fallback zerado em cache se a RPC falhou.
    if rpc_ok and isinstance(dados, dict) and dados.get("potes"):
        salvar_cache("potes_resumo", dados, subchave=chave_p, ttl=TTL_RESUMO_POTES)
    return dados











def _tratar_erro_caixinha(ex: Exception) -> str:
    """Retorna mensagem amigável sanitizada para UI sem expor tabelas, migrations ou SQL."""
    _log_aviso("[SupabaseClient] Erro em operação DemBox", ex)
    err_str = str(ex or "")
    if "PGRST205" in err_str or "schema cache" in err_str:
        return "Recurso de DemBoxes temporariamente indisponível. Tente novamente em instantes."
    return _sec.mensagem_erro_amigavel(ex, "Não foi possível concluir a operação no DemBox.")











def recalcular_saldo_caixinha(caixinha_id: str) -> dict:



    """



    Recalcula o saldo da caixinha em tempo real:



    Saldo = Valor Provisionado (Injeções/Meta) - Soma das Despesas Vinculadas.



    """



    if not caixinha_id:



        return {}



    cid = str(caixinha_id)



    try:



        resp = supabase.rpc("fn_recalcular_saldo_caixinha", {"p_caixinha_id": cid}).execute()



        if resp and resp.data:



            invalidar_cache("caixinhas")



            return resp.data



    except Exception:



        pass







    # Fallback em Python: calcula diretamente via queries



    try:



        c_resp = _aplicar_filtro_dono(supabase.table("caixinhas_teto").select("*").eq("id", cid)).maybe_single().execute()



        caixinha = c_resp.data if c_resp else None



        if not caixinha:



            return {}







        meta = float(caixinha.get("valor_meta", 0) or 0)







        # Soma das injeções e ajustes (ajustes podem ser positivos ou negativos)
        try:
            mov_resp = _aplicar_filtro_dono(
                supabase.table("caixinhas_teto_movimentacoes")
                .select("tipo, valor")
                .eq("caixinha_id", cid)
                .in_("tipo", ["injecao", "ajuste", "deducao"])
            ).execute()
            injecoes = 0.0
            deducoes = 0.0
            for m in (mov_resp.data or []):
                tp_m = str(m.get("tipo") or "").lower()
                val_m = float(m.get("valor", 0) or 0)
                if tp_m in ("injecao", "ajuste"):
                    injecoes += val_m
                elif tp_m == "deducao":
                    deducoes += val_m
        except Exception:
            injecoes = 0.0
            deducoes = 0.0

        valor_provisionado = round(injecoes, 2)

        # Separa estritamente despesas PAGAS (valor_consumido) vs PENDENTES (valor_previsto)
        try:
            lanc_resp = _aplicar_filtro_dono(
                supabase.table("lancamentos")
                .select("valor, subtipo, status")
                .eq("caixinha_id", cid)
                .eq("tipo", "Despesa")
            ).execute()
            itens_lanc = lanc_resp.data or []
            despesas_pagas = sum(
                float(it.get("valor", 0) or 0)
                for it in itens_lanc
                if str(it.get("subtipo") or "").lower() != "provisionamento"
                and str(it.get("status") or "Pago").strip().lower() == "pago"
            )
            despesas_previstas = sum(
                float(it.get("valor", 0) or 0)
                for it in itens_lanc
                if str(it.get("subtipo") or "").lower() != "provisionamento"
                and str(it.get("status") or "").strip().lower() == "pendente"
            )
        except Exception:
            despesas_pagas = 0.0
            despesas_previstas = 0.0

        valor_consumido = round(deducoes + despesas_pagas, 2)
        valor_previsto = round(despesas_previstas, 2)
        # Saldo disponível pode ser NEGATIVO (sem trava em 0)
        saldo_novo = round(valor_provisionado - valor_consumido, 2)
        cobertura = round(saldo_novo - valor_previsto, 2)
        falta_provisionar = round(
            max(0.0, valor_previsto - max(0.0, saldo_novo)) + abs(min(0.0, saldo_novo)),
            2,
        )

        try:
            _aplicar_filtro_dono(
                supabase.table("caixinhas_teto").update(
                    {
                        "saldo_atual": saldo_novo,
                        "valor_abatido": valor_consumido,
                        "valor_previsto": valor_previsto,
                    }
                ).eq("id", cid)
            ).execute()
        except Exception:
            try:
                _aplicar_filtro_dono(supabase.table("caixinhas_teto").update({"saldo_atual": saldo_novo}).eq("id", cid)).execute()
            except Exception:
                pass

        invalidar_cache("caixinhas")
        invalidar_cache("resumo_caixinhas")

        return {
            "sucesso": True,
            "caixinha_id": cid,
            "valor_provisionado": valor_provisionado,
            "total_despesas_vinculadas": valor_consumido,
            "valor_consumido": valor_consumido,
            "valor_previsto": valor_previsto,
            "saldo_atual": saldo_novo,
            "saldo_disponivel": saldo_novo,
            "cobertura": cobertura,
            "falta_provisionar": falta_provisionar,
        }



    except Exception as ex:



        print(f"[SupabaseClient] Erro ao recalcular saldo da caixinha: {_sec.sanitizar_mensagem_log(ex)}")



        return {}











def listar_caixinhas(forcar_atualizacao: bool = False, data_inicio: str | None = None, data_fim: str | None = None) -> list[dict]:



    """Retorna a lista de caixinhas ativas com dados calculados em tempo real."""







    subchave = f"{_visao_cache_key()}|{data_inicio}_{data_fim}" if (data_inicio or data_fim) else f"{_visao_cache_key()}|padrao"
    if not forcar_atualizacao:
        cached = obter_cache("caixinhas", subchave=subchave)
        if cached is not None:
            return list(cached)



    dados = []



    try:



        resp = _aplicar_filtro_dono(
            supabase.table("caixinhas_teto")
            .select("*, categorias(nome, icone, cor), subcategorias(nome), potes(id, nome, percentual, cor), contas(id, nome, cor, icone)")
            .eq("ativo", True)
            .order("criado_em")
        ).execute()



        dados = resp.data or []



    except Exception as ex_join:



        # Fallback caso subcategorias/potes ainda não tenham mapeamento de FK



        try:



            resp = _aplicar_filtro_dono(
                supabase.table("caixinhas_teto")
                .select("*, categorias(nome, icone, cor)")
                .eq("ativo", True)
                .order("criado_em")
            ).execute()



            dados = resp.data or []



        except Exception as ex:



            msg_erro = _tratar_erro_caixinha(ex)



            print(f"[SupabaseClient] {_sec.sanitizar_mensagem_log(msg_erro)}")



            dados = []







    # DemBox Fatura vive em modulo proprio (listar_boxes_fatura): nunca entra nas listas/KPIs dos DemBoxes atuais
    dados = [c for c in dados if (c.get("tipo_box") or "padrao") != "fatura"]
    # Enriquecimento de Contas e Potes vinculados
    try:
        potes_todos = listar_potes() or []
        mapa_potes = {str(p.get("id")): p for p in potes_todos if p.get("id")}
    except Exception:
        mapa_potes = {}

    _NOMES_CANONICOS = {
        1: ("Contas Fixas", "#007AFF"),
        2: ("Dia a Dia", "#FF69B4"),
        3: ("Metas", "#800080"),
        4: ("Prazeres", "#FF7A00"),
        5: ("Evolução", "#FFD60A"),
        6: ("Liberdade", "#6C5CE7"),
    }

    for c in dados:
        if not c.get("potes") and c.get("pote_id"):
            c["potes"] = mapa_potes.get(str(c.get("pote_id")))

        p_obj = c.get("potes")
        if not p_obj or not isinstance(p_obj, dict) or not p_obj.get("nome") or p_obj.get("nome") in ("6 Potes", "Pote Vinculado"):
            n_c = str(c.get("nome") or "").lower()
            if any(k in n_c for k in ("aluguel", "condom", "luz", "energia", "agua", "água", "internet")):
                p_nome, p_cor = _NOMES_CANONICOS[1]
            elif any(k in n_c for k in ("moto", "carro", "combust", "mercado", "aliment", "feira", "ipva", "manuten", "seguro")):
                p_nome, p_cor = _NOMES_CANONICOS[2]
            elif any(k in n_c for k in ("reserva", "emerg", "invest", "futuro")):
                p_nome, p_cor = _NOMES_CANONICOS[6]
            elif any(k in n_c for k in ("curso", "livro", "faculdade", "estudo")):
                p_nome, p_cor = _NOMES_CANONICOS[5]
            elif any(k in n_c for k in ("viagem", "reforma", "meta")):
                p_nome, p_cor = _NOMES_CANONICOS[3]
            else:
                p_nome, p_cor = _NOMES_CANONICOS[2]
            c["potes"] = {
                "id": str(c.get("pote_id") or "pote-auto"),
                "nome": p_nome,
                "cor": p_cor,
            }

    # Recalcula e sincroniza despesas vinculadas em tempo real para cada caixinha



    if dados:



        try:



            cids = [str(c.get("id")) for c in dados if c.get("id")]



            if cids:
                # Executa as 4 sub-consultas independentes de DemBoxes em paralelo preservando ContextVar
                def _q_rpc_demboxes():
                    if not (data_inicio and data_fim):
                        return {}
                    rpc_out: dict[str, dict] = {}
                    try:
                        rpc_resp = supabase.rpc(
                            "get_resumo_demboxes_periodo",
                            {
                                "p_data_inicio": str(data_inicio)[:10],
                                "p_data_fim": str(data_fim)[:10],
                            },
                        ).execute()
                        rpc_data = rpc_resp.data if rpc_resp else None
                        if isinstance(rpc_data, dict):
                            rpc_rows = rpc_data.get("demboxes") or rpc_data.get("caixinhas") or []
                        elif isinstance(rpc_data, list):
                            rpc_rows = rpc_data
                        else:
                            rpc_rows = []
                        for r_item in rpc_rows:
                            if isinstance(r_item, dict):
                                r_cid = r_item.get("caixinha_id") or r_item.get("id")
                                if r_cid:
                                    rpc_out[str(r_cid)] = r_item
                    except Exception:
                        return {}
                    return rpc_out

                def _q_despesas_cx():
                    l_query = _aplicar_filtro_dono(
                        supabase.table("lancamentos")
                        .select("caixinha_id, valor, subtipo, status")
                        .in_("caixinha_id", cids)
                        .eq("tipo", "Despesa")
                    )
                    if data_inicio:
                        l_query = l_query.gte("data", str(data_inicio)[:10])
                    if data_fim:
                        l_query = l_query.lte("data", str(data_fim)[:10])
                    return (l_query.execute().data) or []

                def _q_prov_cx():
                    prov_query = _aplicar_filtro_dono(
                        supabase.table("lancamentos")
                        .select(
                            "id, caixinha_id, valor, subtipo, status, data, data_vencimento, tipo, "
                            "conta_id, destino_id, descricao, recorrente_id, serie_id, "
                            "tipo_recorrencia, abater_ao_confirmar, parcela_atual, total_parcelas"
                        )
                        .in_("caixinha_id", cids)
                        .eq("subtipo", "Provisionamento")
                        .order("criado_em", desc=True)
                    )
                    if data_inicio:
                        prov_query = prov_query.gte("data", str(data_inicio)[:10])
                    if data_fim:
                        prov_query = prov_query.lte("data", str(data_fim)[:10])
                    return (prov_query.execute().data) or []

                def _q_movs_cx():
                    try:
                        return (
                            _aplicar_filtro_dono(
                                supabase.table("caixinhas_teto_movimentacoes")
                                .select("caixinha_id, tipo, valor, data, lancamento_id")
                                .in_("caixinha_id", cids)
                            ).execute().data
                        ) or []
                    except Exception:
                        return []

                par_cx = _executar_paralelo_sessao(
                    {
                        "rpc": _q_rpc_demboxes,
                        "despesas": _q_despesas_cx,
                        "prov": _q_prov_cx,
                        "movs": _q_movs_cx,
                    },
                    max_workers=4,
                )
                rpc_por_id: dict[str, dict] = par_cx.get("rpc") if isinstance(par_cx.get("rpc"), dict) else {}

                despesas_pagas_por_caixinha: dict[str, float] = {}
                despesas_previstas_por_caixinha: dict[str, float] = {}
                for l_item in (par_cx.get("despesas") or []):
                    cid_it = str(l_item.get("caixinha_id"))
                    subt = str(l_item.get("subtipo") or "").lower()
                    if subt != "provisionamento":
                        val_l = float(l_item.get("valor", 0) or 0)
                        st_l = str(l_item.get("status") or "Pago").strip().lower()
                        if st_l == "pendente":
                            despesas_previstas_por_caixinha[cid_it] = despesas_previstas_por_caixinha.get(cid_it, 0.0) + val_l
                        else:
                            despesas_pagas_por_caixinha[cid_it] = despesas_pagas_por_caixinha.get(cid_it, 0.0) + val_l

                provisao_por_caixinha: dict[str, dict] = {}
                itens_prov = sorted(par_cx.get("prov") or [], key=lambda x: str(x.get("data") or ""))
                for p_item in itens_prov:
                    cid_p = str(p_item.get("caixinha_id"))
                    if cid_p not in provisao_por_caixinha:
                        provisao_por_caixinha[cid_p] = p_item
                    elif provisao_por_caixinha[cid_p].get("status") != "Pendente" and p_item.get("status") == "Pendente":
                        provisao_por_caixinha[cid_p] = p_item

                # Mapa de contas para enriquecer origem e destino
                try:
                    contas_todas = listar_contas()
                    mapa_contas = {str(cta.get("id")): cta for cta in contas_todas if cta.get("id")}
                except Exception:
                    mapa_contas = {}

                # Busca movimentações acumuladas históricas (essencial para o modo Dívida / Quitação, Raio-X e reconciliações)
                injecoes_acum: dict[str, float] = {}
                deducoes_acum: dict[str, float] = {}
                ajustes_periodo: dict[str, float] = {}
                deducoes_avulsas_periodo: dict[str, float] = {}
                di_str = str(data_inicio)[:10] if data_inicio else None
                df_str = str(data_fim)[:10] if data_fim else None
                for m_it in (par_cx.get("movs") or []):
                    m_cid = str(m_it.get("caixinha_id"))
                    m_val = float(m_it.get("valor", 0) or 0)
                    m_tp = str(m_it.get("tipo") or "").lower()
                    m_dt = str(m_it.get("data") or "")[:10]
                    m_lid = m_it.get("lancamento_id")
                    no_periodo = True
                    if di_str and m_dt and m_dt < di_str:
                        no_periodo = False
                    if df_str and m_dt and m_dt > df_str:
                        no_periodo = False
                    if m_tp in ("injecao", "ajuste"):
                        injecoes_acum[m_cid] = injecoes_acum.get(m_cid, 0.0) + m_val
                        if m_tp == "ajuste" and no_periodo:
                            ajustes_periodo[m_cid] = ajustes_periodo.get(m_cid, 0.0) + m_val
                    elif m_tp == "deducao":
                        deducoes_acum[m_cid] = deducoes_acum.get(m_cid, 0.0) + m_val
                        if not m_lid and no_periodo:
                            deducoes_avulsas_periodo[m_cid] = deducoes_avulsas_periodo.get(m_cid, 0.0) + m_val

                for c in dados:
                    cid_c = str(c.get("id"))
                    meta_val = float(c.get("valor_meta", 0) or 0)
                    saldo_banco = float(c.get("saldo_atual", 0) if c.get("saldo_atual") is not None else 0.0)
                    rpc_item = rpc_por_id.get(cid_c)

                    mod_raw = str(c.get("modalidade") or "provisao_mensal").strip().lower()
                    eh_divida = mod_raw in ("divida", "quitacao")
                    c["modalidade"] = "divida" if eh_divida else "provisao_mensal"

                    inj_tot = injecoes_acum.get(cid_c, 0.0)
                    ded_tot = max(float(c.get("valor_abatido", 0) or 0), deducoes_acum.get(cid_c, 0.0))

                    if rpc_item:
                        valor_consumido = round(float(rpc_item.get("valor_consumido", 0) or 0), 2)
                        valor_previsto = round(float(rpc_item.get("valor_previsto", 0) or 0), 2)
                        saldo_disp = round(float(rpc_item.get("saldo_disponivel", 0) or 0), 2)
                        cobertura = round(float(rpc_item.get("cobertura", saldo_disp - valor_previsto) or 0), 2)
                        saldo_anterior = round(float(rpc_item.get("saldo_anterior", 0) or 0), 2)
                        aportes_periodo = round(float(rpc_item.get("aportes_periodo", 0) or 0), 2)
                    else:
                        valor_consumido = round(
                            despesas_pagas_por_caixinha.get(cid_c, 0.0) + deducoes_avulsas_periodo.get(cid_c, 0.0),
                            2,
                        )
                        valor_previsto = round(despesas_previstas_por_caixinha.get(cid_c, 0.0), 2)
                        saldo_anterior = 0.0
                        aportes_periodo = 0.0
                        if eh_divida:
                            saldo_disp = round(saldo_banco, 2)
                        elif data_inicio and data_fim:
                            provisoes_c = [p for p in itens_prov if str(p.get("caixinha_id")) == cid_c]
                            p_pago = sum(float(p.get("valor", 0) or 0) for p in provisoes_c if p.get("status") == "Pago")
                            aj_per = ajustes_periodo.get(cid_c, 0.0)
                            aportes_periodo = round(p_pago + aj_per, 2)
                            # Permite saldo negativo real (sem max(0.0, ...))
                            saldo_disp = round(p_pago + aj_per - valor_consumido, 2)
                        else:
                            saldo_disp = round(saldo_banco, 2)
                        cobertura = round(saldo_disp - valor_previsto, 2)

                    falta_provisionar = round(
                        max(0.0, valor_previsto - max(0.0, saldo_disp)) + abs(min(0.0, saldo_disp)),
                        2,
                    )

                    if eh_divida:
                        # Dívida / Acumulativo: preserva progresso acumulativo em qualquer mês
                        saldo_global_div = (
                            round(float(rpc_item.get("saldo_disponivel_global", saldo_banco) or 0), 2)
                            if rpc_item
                            else round(saldo_banco, 2)
                        )
                        guardado_global_rpc = (
                            round(float(rpc_item.get("total_guardado_global", 0) or 0), 2)
                            if rpc_item
                            else 0.0
                        )
                        abatido_acum = round(max(ded_tot, float(rpc_item.get("valor_consumido_global", 0) or 0) if rpc_item else 0.0), 2)
                        guardado_acum = round(max(0.0, max(inj_tot, guardado_global_rpc, saldo_global_div + abatido_acum)), 2)
                        saldo_disp = round(max(0.0, guardado_acum - abatido_acum), 2) if guardado_acum > 0 else saldo_global_div
                        valor_consumido = abatido_acum
                        c["valor_provisionado_periodo"] = meta_val
                        c["total_guardado"] = guardado_acum
                        c["total_abatido"] = abatido_acum
                        c["falta_guardar"] = round(max(0.0, meta_val - guardado_acum), 2)
                        c["pct_conquista"] = min(1.0, max(0.0, guardado_acum / meta_val)) if meta_val > 0 else 0.0
                    else:
                        if data_inicio and data_fim:
                            provisoes_c = [p for p in itens_prov if str(p.get("caixinha_id")) == cid_c]
                            p_pago = sum(float(p.get("valor", 0) or 0) for p in provisoes_c if p.get("status") == "Pago")
                            p_pendente = sum(float(p.get("valor", 0) or 0) for p in provisoes_c if p.get("status") == "Pendente")
                            prov_tot = (p_pago + p_pendente) if (p_pago + p_pendente) > 0 else meta_val
                            c["valor_provisionado_periodo"] = prov_tot
                        else:
                            c["valor_provisionado_periodo"] = meta_val
                        c["total_guardado"] = max(inj_tot, saldo_disp + valor_consumido)
                        c["total_abatido"] = valor_consumido
                        c["falta_guardar"] = max(0.0, meta_val - saldo_disp)
                        c["pct_conquista"] = min(1.0, max(0.0, saldo_disp / meta_val)) if meta_val > 0 else 0.0

                    # 4 Métricas canônicas + aliases retrocompatíveis + provisões agendadas (estritamente do período)
                    rpc_provs_pend = (
                        rpc_item.get("provisoes_pendentes")
                        if (rpc_item and isinstance(rpc_item.get("provisoes_pendentes"), list))
                        else None
                    )
                    if rpc_provs_pend is not None:
                        provisoes_pend_c = [
                            {
                                "id": str(p.get("id")),
                                "valor": round(float(p.get("valor", 0) or 0), 2),
                                "data": str(p.get("data") or "")[:10],
                                "data_vencimento": str(p.get("data_vencimento") or p.get("data") or "")[:10],
                                "conta_id": str(p.get("conta_id")) if p.get("conta_id") else None,
                                "descricao": str(p.get("descricao") or ""),
                                "recorrente_id": str(p.get("recorrente_id")) if p.get("recorrente_id") else None,
                                "serie_id": str(p.get("serie_id")) if p.get("serie_id") else None,
                                "tipo_recorrencia": str(p.get("tipo_recorrencia") or "unica"),
                                "abater_ao_confirmar": bool(p.get("abater_ao_confirmar", False)),
                                "parcela_atual": p.get("parcela_atual"),
                                "total_parcelas": p.get("total_parcelas"),
                            }
                            for p in rpc_provs_pend
                            if isinstance(p, dict) and p.get("id")
                        ]
                    else:
                        provisoes_pend_c = [
                            {
                                "id": str(p.get("id")),
                                "valor": round(float(p.get("valor", 0) or 0), 2),
                                "data": str(p.get("data") or "")[:10],
                                "data_vencimento": str(p.get("data_vencimento") or p.get("data") or "")[:10],
                                "conta_id": str(p.get("conta_id")) if p.get("conta_id") else None,
                                "descricao": str(p.get("descricao") or ""),
                                "recorrente_id": str(p.get("recorrente_id")) if p.get("recorrente_id") else None,
                                "serie_id": str(p.get("serie_id")) if p.get("serie_id") else None,
                                "tipo_recorrencia": str(p.get("tipo_recorrencia") or "unica"),
                                "abater_ao_confirmar": bool(p.get("abater_ao_confirmar", False)),
                                "parcela_atual": p.get("parcela_atual"),
                                "total_parcelas": p.get("total_parcelas"),
                            }
                            for p in itens_prov
                            if str(p.get("caixinha_id")) == cid_c and str(p.get("status") or "").strip().lower() == "pendente"
                        ]
                    provisoes_pend_c.sort(key=lambda x: str(x.get("data") or ""))
                    proxima_prov = provisoes_pend_c[0] if provisoes_pend_c else None

                    if rpc_item and rpc_item.get("provisao_agendada") is not None:
                        prov_agendada_val = round(float(rpc_item.get("provisao_agendada") or 0), 2)
                    else:
                        prov_agendada_val = round(sum(p["valor"] for p in provisoes_pend_c), 2)

                    c["saldo_atual"] = saldo_disp
                    c["saldo_disponivel"] = saldo_disp
                    c["valor_consumido"] = valor_consumido
                    c["total_gasto"] = valor_consumido
                    c["total_despesas_vinculadas"] = valor_consumido
                    c["valor_previsto"] = valor_previsto
                    c["total_previsto"] = valor_previsto
                    c["cobertura"] = cobertura
                    c["saldo_projetado"] = cobertura
                    c["falta_provisionar"] = falta_provisionar
                    c["saldo_anterior"] = saldo_anterior
                    c["aportes_periodo"] = aportes_periodo
                    c["provisao_agendada"] = prov_agendada_val
                    c["provisoes_pendentes"] = provisoes_pend_c
                    c["proxima_provisao_pendente"] = proxima_prov

                    # Metadados de contas
                    if not c.get("contas") and c.get("conta_id"):
                        c["contas"] = mapa_contas.get(str(c.get("conta_id")))
                    if c.get("conta_destino_id"):
                        c["conta_destino"] = mapa_contas.get(str(c.get("conta_destino_id")))

                    # Metadados de provisão derivados ESTRITAMENTE dos lançamentos do período (jamais do legado data_provisao)
                    prov_info = provisao_por_caixinha.get(cid_c)
                    if proxima_prov:
                        c["tem_provisao"] = True
                        c["provisao_id"] = proxima_prov["id"]
                        c["provisao_lancamento_id"] = proxima_prov["id"]
                        c["provisao_status"] = "Pendente"
                        c["provisao_data"] = proxima_prov["data"]
                        c["data_provisao_periodo"] = proxima_prov["data"]
                        c["provisao_tipo"] = "Despesa"
                        c["provisao_valor"] = proxima_prov["valor"]
                        c["eh_provisao_pendente"] = True
                    elif prov_info:
                        c["tem_provisao"] = True
                        c["provisao_id"] = str(prov_info.get("id"))
                        c["provisao_lancamento_id"] = str(prov_info.get("id"))
                        c["provisao_status"] = str(prov_info.get("status") or "Pago")
                        c["provisao_data"] = str(prov_info.get("data") or "")[:10]
                        c["data_provisao_periodo"] = str(prov_info.get("data") or "")[:10]
                        c["provisao_tipo"] = prov_info.get("tipo")
                        c["provisao_valor"] = float(prov_info.get("valor", 0) or 0)
                        c["eh_provisao_pendente"] = False
                    else:
                        c["tem_provisao"] = False
                        c["provisao_id"] = None
                        c["provisao_lancamento_id"] = None
                        c["provisao_status"] = None
                        c["provisao_data"] = None
                        c["data_provisao_periodo"] = None
                        c["provisao_valor"] = 0.0
                        c["eh_provisao_pendente"] = False



        except Exception as ex_calc:



            print(f"[SupabaseClient] Aviso ao calcular despesas vinculadas das caixinhas: {_sec.sanitizar_mensagem_log(ex_calc)}")







    subchave = f"{data_inicio}_{data_fim}" if (data_inicio or data_fim) else "padrao"
    salvar_cache("caixinhas", dados, subchave=subchave, ttl=TTL_CADASTROS_BASE)



    return dados











def obter_caixinha(caixinha_id: str) -> dict | None:
    """Busca uma caixinha específica pelo ID com seus vínculos (Anti-IDOR)."""
    if not caixinha_id:
        return None
    try:
        q = (
            supabase.table("caixinhas_teto")
            .select("*, categorias(nome, icone, cor), subcategorias(nome), potes(id, nome, percentual, cor), contas(id, nome, cor, icone)")
            .eq("id", str(caixinha_id))
        )
        resp = _aplicar_filtro_dono(q).maybe_single().execute()
        if resp and resp.data:
            return resp.data
    except Exception:
        try:
            q2 = (
                supabase.table("caixinhas_teto")
                .select("*, categorias(nome, icone, cor)")
                .eq("id", str(caixinha_id))
            )
            resp = _aplicar_filtro_dono(q2).maybe_single().execute()
            if resp and resp.data:
                return resp.data
        except Exception:
            pass
    return None



def criar_caixinha(dados: dict) -> dict:



    """



    Cria uma nova caixinha de teto e gera automaticamente o agendamento da provisão PENDENTE:



    - A caixinha nasce com saldo_atual = 0.00.



    - É gerado um lançamento (Despesa ou Transferência) com status 'Pendente' para a data_provisao definida (ex: dia 5).



    - Quando o usuário pagar a provisão (na lista de lançamentos ou no card), o cofrinho enche automaticamente com o valor da meta!



    """



    from datetime import date



    payload = dict(dados)



    user = usuario_atual()



    if user:



        payload["user_id"] = user.id







    aporte_inicial = float(payload.pop("aporte_inicial", 0) or 0)
    modalidade = str(payload.get("modalidade") or "provisao_mensal").strip().lower()
    eh_divida = modalidade in ("divida", "quitacao")
    payload["modalidade"] = "divida" if eh_divida else "provisao_mensal"
    if eh_divida:
        payload["recorrente"] = False

    # O DemBox nasce com saldo_atual = 0.00
    payload["saldo_atual"] = 0.00

    if "conta_id" in payload and not payload["conta_id"]:
        payload["conta_id"] = None

    if "conta_destino_id" in payload and not payload["conta_destino_id"]:
        payload["conta_destino_id"] = None

    if "membro_id" in payload and not payload["membro_id"]:
        payload["membro_id"] = None

    try:
        resp = supabase.table("caixinhas_teto").insert(payload).execute()
    except Exception as ex_ins:
        msg_erro = _tratar_erro_caixinha(ex_ins)
        raise RuntimeError(msg_erro) from ex_ins

    nova_caixinha = resp.data[0] if resp and resp.data else {}
    cid = nova_caixinha.get("id")

    if cid:
        if eh_divida:
            # No modo Dívida / Acumulação, não agenda despesa pendente do valor total;
            # se o usuário informou um aporte inicial para guardar agora, injeta imediatamente!
            if aporte_inicial > 0:
                injetar_saldo_caixinha(
                    caixinha_id=str(cid),
                    valor=aporte_inicial,
                    descricao=f"Aporte DemBox · {payload.get('nome', 'Dívida')}",
                    conta_id=payload.get("conta_id"),
                    pote_id=payload.get("pote_id"),
                    data_aporte=str(payload.get("data_provisao") or date.today().isoformat()),
                    gerar_despesa=True,
                    status_despesa="Pago",
                )
                nova_caixinha = obter_caixinha(str(cid)) or nova_caixinha
        else:
            # No modo Provisão do Mês: se houver aporte imediato pago ou agendamento pendente
            if aporte_inicial > 0:
                injetar_saldo_caixinha(
                    caixinha_id=str(cid),
                    valor=aporte_inicial,
                    descricao=f"Provisão DemBox · {payload.get('nome', 'DemBox')}",
                    conta_id=payload.get("conta_id"),
                    pote_id=payload.get("pote_id"),
                    data_aporte=str(payload.get("data_provisao") or date.today().isoformat()),
                    gerar_despesa=True,
                    status_despesa="Pago",
                )
                nova_caixinha = obter_caixinha(str(cid)) or nova_caixinha
            elif payload.get("conta_id"):
                _sincronizar_lancamento_provisao(cid, payload)







    invalidar_cache("caixinhas")



    invalidar_cache("dashboard")



    return nova_caixinha











def _sincronizar_lancamento_provisao(caixinha_id: str, payload: dict) -> None:



    """



    Sincroniza o lançamento de provisionamento PENDENTE da caixinha em 'lancamentos'.



    - Garante que a provisão exista e entre imediatamente em Despesas Pendentes do mês selecionado.



    - Se já existir lançamento com subtipo='Provisionamento' e status='Pendente', atualiza com os novos dados.



    - Se não existir pendente nem pago, insere um novo lançamento com status='Pendente'.



    """



    from datetime import date



    try:



        cid = str(caixinha_id)



        conta_origem = payload.get("conta_id")



        if not conta_origem:



            return







        meta_val = float(payload.get("valor_meta", 0) or 0)



        dt_prov = str(payload.get("data_provisao") or date.today().isoformat())



        nome_cx = payload.get("nome", "Caixinha")



        pote_id = payload.get("pote_id") or None



        cat_id = payload.get("categoria_id") or None



        subcat_id = payload.get("subcategoria_id") or None



        tipo_prov = payload.get("tipo_provisao") or "despesa"



        conta_dest = payload.get("conta_destino_id") or None







        user_id = _exigir_user_id()







        eh_transf = bool(tipo_prov == "transferencia" and conta_dest and str(conta_dest) != str(conta_origem))







        dados_base = {



            "valor": meta_val,



            "data": dt_prov,



            "subtipo": "Provisionamento",



            "pote_id": pote_id,



            "conta_id": str(conta_origem),



        }







        if eh_transf:



            dados_base.update({



                "tipo": "Transferência",



                "forma_movimentacao": "Transferência",



                "destino_id": str(conta_dest),



                "descricao": f"Transferência Provisão · {nome_cx}",



            })



        else:



            dados_base.update({



                "tipo": "Despesa",



                "forma_movimentacao": "Débito",



                "categoria_id": cat_id,



                "subcategoria_id": subcat_id,



                "descricao": f"Provisão DemBox · {nome_cx}",



            })







        # Verifica se já existe lançamento de provisionamento para esta caixinha



        resp = _aplicar_filtro_dono(
            supabase.table("lancamentos")
            .select("id, status, tipo")
            .eq("caixinha_id", cid)
            .ilike("subtipo", "%provisionamento%")
        ).execute()



        existentes = resp.data or []







        pendente = next((l for l in existentes if l.get("status") == "Pendente"), None)



        if pendente:



            _aplicar_filtro_dono(supabase.table("lancamentos").update(dados_base).eq("id", pendente["id"])).execute()



        elif not any(l.get("status") == "Pago" for l in existentes):



            novo_lanc = dict(dados_base)



            novo_lanc.update({



                "caixinha_id": cid,



                "status": "Pendente",



                "user_id": user_id,



                "perfil_id": user_id,



            })



            supabase.table("lancamentos").insert(novo_lanc).execute()







        invalidar_cache("lancamentos")



        invalidar_cache("contas")



        invalidar_cache("dashboard")



    except Exception as ex_sync:



        print(f"[SupabaseClient] Aviso ao sincronizar provisão da caixinha: {_sec.sanitizar_mensagem_log(ex_sync)}")











def atualizar_caixinha(caixinha_id: str, dados: dict) -> dict:



    """Atualiza dados de uma caixinha existente e sincroniza a provisão pendente."""



    payload = dict(dados)



    payload.pop("id", None)
    payload.pop("user_id", None)
    payload.pop("aporte_inicial", None)
    if "membro_id" in payload and not payload["membro_id"]:
        payload["membro_id"] = None







    # Se houve alteração de saldo manual na edição, registra a movimentação de ajuste



    novo_saldo = payload.get("saldo_atual")



    if novo_saldo is not None:



        try:



            c_ant = obter_caixinha(caixinha_id)



            if c_ant:



                ant_saldo = float(c_ant.get("saldo_atual", 0) or 0)



                diff = float(novo_saldo) - ant_saldo



                if abs(diff) > 0.001:



                    user = usuario_atual()



                    from datetime import date



                    tipo_mov = "injecao" if diff > 0 else "deducao"



                    supabase.table("caixinhas_teto_movimentacoes").insert({



                        "caixinha_id": str(caixinha_id),



                        "user_id": user.id if user else None,



                        "tipo": tipo_mov,



                        "valor": abs(diff),



                        "saldo_anterior": ant_saldo,



                        "saldo_posterior": float(novo_saldo),



                        "descricao": "Ajuste manual de saldo",



                        "data": str(date.today()),



                    }).execute()



        except Exception as ex_mov:



            print(f"[SupabaseClient] Aviso ao registrar ajuste de saldo: {_sec.sanitizar_mensagem_log(ex_mov)}")







    try:



        resp = _aplicar_filtro_dono(supabase.table("caixinhas_teto").update(_sanitizar_payload_update(payload)).eq("id", str(caixinha_id))).execute()



    except Exception as ex_upd:



        msg_erro = _tratar_erro_caixinha(ex_upd)



        raise RuntimeError(msg_erro) from ex_upd







    # Sincroniza o lançamento de provisionamento pendente apenas se for Provisão Mensal
    if str(payload.get("modalidade") or "provisao_mensal").strip().lower() not in ("divida", "quitacao"):
        _sincronizar_lancamento_provisao(caixinha_id, payload)







    invalidar_cache("caixinhas")



    invalidar_cache("dashboard")



    return resp.data[0] if resp and resp.data else {}











def pagar_provisao_caixinha(
    caixinha_id: str | None = None,
    conta_id: str | None = None,
    pote_id: str | None = None,
    valor: float | None = None,
    data_pagamento: str | None = None,
    lancamento_id: str | None = None,
    abater_ao_confirmar: bool | None = None,
) -> dict:
    """
    Efetiva o pagamento (baixa Pendente -> Pago) de uma provisão agendada de DemBox.
    Aceita:
      - `lancamento_id` diretamente (ou como 1º argumento se corresponder a um lançamento Provisionamento)
      - OU `caixinha_id` (busca o próximo lançamento Provisionamento Pendente da caixinha).
    Usa o fluxo unificado de `atualizar_lancamento` para evitar duplicação de movimentações.
    """
    from datetime import date
    dt_pag = str(data_pagamento or date.today().isoformat())[:10]

    try:
        lanc = None
        cid = str(caixinha_id) if caixinha_id else None

        # 1. Se lancamento_id foi passado explicitamente, busca direto
        lid_busca = str(lancamento_id) if lancamento_id else None
        if not lid_busca and cid:
            # Verifica se o 1º argumento já é o lancamento_id de uma provisão
            try:
                l_chk = _aplicar_filtro_dono(
                    supabase.table("lancamentos")
                    .select("id, caixinha_id, valor, data, conta_id, pote_id, tipo, destino_id, subtipo")
                    .eq("id", cid)
                ).maybe_single().execute()
                if l_chk and l_chk.data and str(l_chk.data.get("subtipo") or "").strip().lower() == "provisionamento":
                    lanc = l_chk.data
                    cid = str(lanc.get("caixinha_id")) if lanc.get("caixinha_id") else None
            except Exception:
                pass

        if lid_busca and not lanc:
            l_id_resp = _aplicar_filtro_dono(
                supabase.table("lancamentos")
                .select("id, caixinha_id, valor, data, conta_id, pote_id, tipo, destino_id")
                .eq("id", lid_busca)
            ).maybe_single().execute()
            if l_id_resp and l_id_resp.data:
                lanc = l_id_resp.data
                cid = str(lanc.get("caixinha_id")) if lanc.get("caixinha_id") else cid

        # Atualiza vínculos padrão da caixinha se informados pelo usuário
        if cid:
            upd_cx = {}
            if conta_id:
                upd_cx["conta_id"] = str(conta_id)
            if pote_id:
                upd_cx["pote_id"] = str(pote_id)
            if upd_cx:
                try:
                    _aplicar_filtro_dono(supabase.table("caixinhas_teto").update(upd_cx).eq("id", cid)).execute()
                except Exception:
                    pass

        # 2. Se ainda não encontrou lanc, busca o lançamento de provisionamento pendente mais próximo da caixinha
        if not lanc and cid:
            l_resp = _aplicar_filtro_dono(
                supabase.table("lancamentos")
                .select("id, caixinha_id, valor, data, conta_id, pote_id, tipo, destino_id")
                .eq("caixinha_id", cid)
                .eq("subtipo", "Provisionamento")
                .eq("status", "Pendente")
                .order("data", desc=False)
                .limit(1)
            ).execute()
            lanc = l_resp.data[0] if l_resp and l_resp.data else None

        if lanc:
            lid = str(lanc["id"])
            cid_final = str(lanc.get("caixinha_id") or cid or "")
            val_final = float(valor) if (valor is not None and float(valor) > 0) else float(lanc.get("valor", 0) or 0)
            payload_upd: dict = {
                "status": "Pago",
                "valor": val_final,
                "data": dt_pag,
                "data_pagamento": dt_pag,
            }
            if conta_id:
                payload_upd["conta_id"] = str(conta_id)
            if pote_id:
                payload_upd["pote_id"] = str(pote_id)
            if abater_ao_confirmar is not None:
                payload_upd["abater_ao_confirmar"] = bool(abater_ao_confirmar)

            atualizar_lancamento(lid, payload_upd)
            if cid_final:
                recalcular_saldo_caixinha(cid_final)
            for _k in ("caixinhas", "resumo_caixinhas", "lancamentos", "contas", "potes", "potes_resumo", "dashboard", "calendario"):
                invalidar_cache(_k)
            return {"sucesso": True, "lancamento_id": lid, "caixinha_id": cid_final, "valor": val_final}
        else:
            # Fallback: se não houver lançamento pendente, injeta diretamente como Pago
            c = obter_caixinha(cid) if cid else None
            if c:
                val_final = float(valor) if (valor is not None and float(valor) > 0) else float(c.get("valor_meta", 0) or 0)
                cta = conta_id or c.get("conta_id")
                pot = pote_id or c.get("pote_id")
                return injetar_saldo_caixinha(
                    caixinha_id=str(cid),
                    valor=val_final,
                    descricao=f"Provisão DemBox · {c.get('nome', 'DemBox')}",
                    conta_id=cta,
                    pote_id=pot,
                    data_aporte=dt_pag,
                    gerar_despesa=True,
                    status="Pago",
                )
            return {"erro": "Provisão ou DemBox não encontrado"}
    except Exception as ex:
        msg_erro = _tratar_erro_caixinha(ex)
        raise RuntimeError(msg_erro) from ex


def agendar_provisao_divida(
    caixinha_id: str,
    valor: float,
    data_inicio: str,
    conta_id: str,
    pote_id: str | None = None,
    recorrente: bool = False,
    dia_vencimento: int | None = None,
    abater_ao_confirmar: bool = False,
    substituir_pendentes: bool = False,
    descricao: str | None = None,
) -> dict:
    """
    Agenda provisão única ou recorrente mensal em um DemBox de Dívida / Acumulativo:
      - Trava anti-órfão: valida caixinha_id e conta_id antes de chamar o banco.
      - Teto Inteligente & Auto-Stop: gera parcelas até 100% do saldo restante,
        ajustando a última parcela automaticamente e sem exceder o valor da dívida.
    """
    from core.dembox_divida import validar_vinculo_provisao_divida

    validar_vinculo_provisao_divida({"caixinha_id": caixinha_id, "conta_id": conta_id})
    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor da provisão")

    params = {
        "p_caixinha_id": str(caixinha_id),
        "p_valor": val,
        "p_data_inicio": str(data_inicio)[:10],
        "p_conta_id": str(conta_id),
        "p_pote_id": str(pote_id) if pote_id else None,
        "p_recorrente": bool(recorrente),
        "p_dia_vencimento": int(dia_vencimento) if dia_vencimento is not None else None,
        "p_abater_ao_confirmar": bool(abater_ao_confirmar),
        "p_substituir_pendentes": bool(substituir_pendentes),
        "p_descricao": str(descricao).strip() if descricao else None,
    }
    try:
        resp = supabase.rpc("agendar_provisao_divida", params).execute()
        res = resp.data if isinstance(resp.data, dict) else {"sucesso": True, "dados": resp.data}
    except Exception as ex:
        raise RuntimeError(_tratar_erro_caixinha(ex)) from ex

    for _k in ("caixinhas", "resumo_caixinhas", "lancamentos", "contas", "potes", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(_k)
    return res


def recalcular_provisoes_divida(caixinha_id: str) -> dict:
    """Recalcula o teto das provisões pendentes de um DemBox de Dívida via RPC."""
    if not caixinha_id:
        return {"sucesso": False, "motivo": "id_nulo"}
    try:
        resp = supabase.rpc("fn_recalcular_provisoes_divida", {"p_caixinha_id": str(caixinha_id)}).execute()
        res = resp.data if isinstance(resp.data, dict) else {"sucesso": True}
    except Exception as ex:
        _log_aviso("[SupabaseClient] Aviso ao recalcular provisões de dívida", ex)
        return {"sucesso": False, "erro": _sec.mensagem_erro_amigavel(ex)}
    for _k in ("caixinhas", "resumo_caixinhas", "lancamentos", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(_k)
    return res


def abater_divida_direto_conta(
    caixinha_id: str,
    valor: float,
    conta_id: str,
    descricao: str = "",
    data_pagamento: str | None = None,
    pote_id: str | None = None,
) -> dict:
    """
    Abate uma dívida usando dinheiro direto de uma conta bancária (fora do saldo guardado):
      - Debita a conta bancária exatamente uma vez.
      - Contabiliza uma única vez no pote vinculado.
      - Reduz imediatamente o saldo devedor restante (abater_ao_confirmar=True) e
        recalcula provisões futuras pendentes.
    """
    if not conta_id:
        raise ValueError("Selecione a conta bancária de origem para o pagamento direto.")
    return injetar_saldo_caixinha(
        caixinha_id=str(caixinha_id),
        valor=round(float(valor or 0.0), 2),
        descricao=str(descricao or "").strip(),
        conta_id=str(conta_id),
        pote_id=str(pote_id) if pote_id else None,
        data_aporte=data_pagamento,
        gerar_despesa=True,
        status="Pago",
        abater_ao_confirmar=True,
    )


def editar_provisao_divida(
    lancamento_id: str,
    dados: dict,
    escopo: str = "individual",
) -> dict:
    """
    Edita uma provisão de dívida respeitando escopo explícito:
      - 'individual': aplica somente neste mês/lançamento.
      - 'proximos': aplica neste e em todos os meses futuros pendentes da série
        e atualiza o modelo em `transacoes_recorrentes` + recalcula teto.
    """
    lid = str(lancamento_id or "").strip()
    if not lid:
        raise ValueError("Lançamento de provisão não identificado.")

    l_resp = _aplicar_filtro_dono(
        supabase.table("lancamentos")
        .select("id, caixinha_id, recorrente_id, serie_id, data, data_vencimento, valor, conta_id, status, abater_ao_confirmar")
        .eq("id", lid)
    ).maybe_single().execute()
    lanc = l_resp.data if l_resp else None
    if not lanc:
        raise ValueError("Provisão não encontrada.")

    cid = str(lanc.get("caixinha_id") or "")
    rec_id = lanc.get("recorrente_id") or lanc.get("serie_id")
    dt_orig = str(lanc.get("data_vencimento") or lanc.get("data") or "")[:10]

    upd_unico: dict = {}
    if "valor" in dados and dados["valor"] is not None:
        upd_unico["valor"] = round(float(dados["valor"]), 2)
    if "data" in dados and dados["data"]:
        dt_n = str(dados["data"])[:10]
        upd_unico["data"] = dt_n
        upd_unico["data_vencimento"] = dt_n
    if "conta_id" in dados and dados["conta_id"]:
        upd_unico["conta_id"] = str(dados["conta_id"])
    if "abater_ao_confirmar" in dados and dados["abater_ao_confirmar"] is not None:
        upd_unico["abater_ao_confirmar"] = bool(dados["abater_ao_confirmar"])
    if "descricao" in dados and dados["descricao"]:
        upd_unico["descricao"] = str(dados["descricao"]).strip()

    if escopo == "proximos" and rec_id:
        upd_serie = {k: v for k, v in upd_unico.items() if k not in ("data", "data_vencimento")}
        # Atualiza o lançamento atual (incluindo eventual nova data)
        if upd_unico:
            atualizar_lancamento(lid, upd_unico)
        # Atualiza os futuros pendentes da série
        if upd_serie:
            _aplicar_filtro_dono(
                supabase.table("lancamentos")
                .update(upd_serie)
                .eq("recorrente_id", str(rec_id))
                .eq("status", "Pendente")
                .gt("data", dt_orig)
            ).execute()
            upd_modelo = {k: v for k, v in upd_serie.items() if k in ("valor", "conta_id", "abater_ao_confirmar", "descricao")}
            if upd_modelo:
                _aplicar_filtro_dono(
                    supabase.table("transacoes_recorrentes").update(upd_modelo).eq("id", str(rec_id))
                ).execute()
    else:
        if upd_unico:
            atualizar_lancamento(lid, upd_unico)

    if cid:
        recalcular_provisoes_divida(cid)
    for _k in ("caixinhas", "resumo_caixinhas", "lancamentos", "contas", "potes", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(_k)
    return {"sucesso": True, "lancamento_id": lid, "caixinha_id": cid, "escopo": escopo}


def cancelar_provisao_divida(
    lancamento_id: str,
    escopo: str = "individual",
) -> dict:
    """
    Cancela/exclui ou estorna uma provisão de dívida com escopo explícito:
      - 'individual': remove apenas este mês (se já Paga, o trigger executa estorno atômico:
        devolve saldo à conta bancária, remove injeção e eventual abatimento automático,
        e recompõe saldo restante + provisões futuras).
      - 'proximos': remove este mês e todos os meses futuros Pendentes da série,
        desativando a recorrência em `transacoes_recorrentes`.
    """
    lid = str(lancamento_id or "").strip()
    if not lid:
        raise ValueError("Lançamento de provisão não identificado.")

    l_resp = _aplicar_filtro_dono(
        supabase.table("lancamentos")
        .select("id, caixinha_id, recorrente_id, serie_id, data, data_vencimento, status")
        .eq("id", lid)
    ).maybe_single().execute()
    lanc = l_resp.data if l_resp else None
    if not lanc:
        raise ValueError("Provisão não encontrada.")

    cid = str(lanc.get("caixinha_id") or "")
    rec_id = lanc.get("recorrente_id") or lanc.get("serie_id")
    dt_orig = str(lanc.get("data_vencimento") or lanc.get("data") or "")[:10]

    if escopo == "proximos" and rec_id:
        # Remove primeiro os futuros pendentes da série
        _aplicar_filtro_dono(
            supabase.table("lancamentos")
            .delete()
            .eq("recorrente_id", str(rec_id))
            .eq("status", "Pendente")
            .gt("data", dt_orig)
        ).execute()
        # Desativa o modelo da série antes de excluir o atual (evita re-expansão ao estornar)
        _aplicar_filtro_dono(
            supabase.table("transacoes_recorrentes").update({"ativo": False}).eq("id", str(rec_id))
        ).execute()

    # Remove o lançamento atual (dispara estorno atômico no trigger se status == 'Pago')
    _aplicar_filtro_dono(supabase.table("lancamentos").delete().eq("id", lid)).execute()

    if cid:
        recalcular_saldo_caixinha(cid)
        if escopo != "proximos":
            recalcular_provisoes_divida(cid)
    for _k in ("caixinhas", "resumo_caixinhas", "lancamentos", "contas", "potes", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(_k)
    return {"sucesso": True, "lancamento_id": lid, "caixinha_id": cid, "escopo": escopo}


def obter_cronograma_divida(caixinha_id: str) -> dict:
    """
    Carrega o cronograma completo de um DemBox de Dívida (Pagas + Pendentes + Meses Pulados)
    com resumo dinâmico e previsão de quitação calculada via `core.dembox_divida`.
    """
    from core.dembox_divida import montar_visao_cronograma_divida

    cid = str(caixinha_id or "").strip()
    if not cid:
        return {}

    cx = obter_caixinha(cid)
    if not cx:
        return {}

    prov_resp = _aplicar_filtro_dono(
        supabase.table("lancamentos")
        .select(
            "id, valor, data, data_vencimento, data_pagamento, status, conta_id, pote_id, "
            "recorrente_id, serie_id, abater_ao_confirmar, valor_personalizado, parcela_atual, total_parcelas"
        )
        .eq("caixinha_id", cid)
        .eq("subtipo", "Provisionamento")
        .order("data", desc=False)
    ).execute()
    todos = list(prov_resp.data or [])
    pagas = [l for l in todos if str(l.get("status") or "").strip().lower() == "pago"]
    pendentes = [l for l in todos if str(l.get("status") or "").strip().lower() == "pendente"]

    valor_base = 0.0
    try:
        rec_resp = _aplicar_filtro_dono(
            supabase.table("transacoes_recorrentes")
            .select("id, valor, ativo, data_inicio")
            .eq("caixinha_id", cid)
            .eq("subtipo", "Provisionamento")
            .order("ativo", desc=True)
            .order("criado_em", desc=True)
            .limit(1)
        ).execute()
        if rec_resp and rec_resp.data:
            valor_base = round(float(rec_resp.data[0].get("valor") or 0.0), 2)
    except Exception:
        valor_base = 0.0

    # Total guardado real = soma de injeções/ajustes ou provisões pagas
    total_guardado = round(sum(float(l.get("valor") or 0.0) for l in pagas), 2)
    try:
        mov_resp = _aplicar_filtro_dono(
            supabase.table("caixinhas_teto_movimentacoes")
            .select("tipo, valor")
            .eq("caixinha_id", cid)
            .in_("tipo", ["injecao", "ajuste"])
        ).execute()
        if mov_resp and mov_resp.data:
            total_guardado = round(max(0.0, sum(float(m.get("valor") or 0.0) for m in mov_resp.data)), 2)
    except Exception:
        pass

    meses_pulados = cx.get("meses_pulados") if isinstance(cx.get("meses_pulados"), list) else []
    visao = montar_visao_cronograma_divida(
        valor_total_divida=float(cx.get("valor_meta") or 0.0),
        total_ja_guardado=total_guardado,
        total_abatido=float(cx.get("valor_abatido") or 0.0),
        parcelas_pagas=pagas,
        parcelas_pendentes=pendentes,
        meses_pulados=meses_pulados,
    )
    visao["caixinha"] = cx
    visao["valor_base_mensal"] = valor_base
    visao["meses_pulados"] = list(meses_pulados)
    return visao


def rebalancear_parcela_divida(
    caixinha_id: str,
    lancamento_id: str | None = None,
    novo_valor: float = 0.0,
    mes_referencia: str | None = None,
) -> dict:
    """
    Ajusta o valor de uma parcela pendente (ou zera/pula o mês ou reativa mês pulado)
    e rebalanceia automaticamente as demais parcelas pendentes mantendo 100% exato.
    """
    cid = str(caixinha_id or "").strip()
    if not cid:
        raise ValueError("DemBox de dívida não identificado.")

    params = {
        "p_caixinha_id": cid,
        "p_lancamento_id": str(lancamento_id) if lancamento_id else None,
        "p_novo_valor": _validar_valor_payload(novo_valor if novo_valor is not None else 0.0, permitir_zero=True, permitir_negativo=False, nome_campo="Novo valor da parcela"),
        "p_mes_referencia": str(mes_referencia)[:7] if mes_referencia else None,
    }
    try:
        resp = supabase.rpc("rebalancear_parcela_divida", params).execute()
        res = resp.data if isinstance(resp.data, dict) else {"sucesso": True}
    except Exception as ex:
        raise RuntimeError(_tratar_erro_caixinha(ex)) from ex

    for _k in ("caixinhas", "resumo_caixinhas", "lancamentos", "contas", "potes", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(_k)
    return res


def deslocar_parcela_divida_mes(
    lancamento_id: str,
    nova_data: str,
    modo: str = "cascata",
) -> dict:
    """
    Move uma parcela pendente de dívida para outro mês ('cascata' ou 'acumular')
    ou apenas ajusta o dia dentro do mesmo mês, preservando vínculo e 100% da dívida.
    """
    lid = str(lancamento_id or "").strip()
    if not lid:
        raise ValueError("Parcela de dívida não identificada.")
    modo_ok = "acumular" if str(modo or "").strip().lower() == "acumular" else "cascata"
    params = {
        "p_lancamento_id": lid,
        "p_nova_data": str(nova_data)[:10],
        "p_modo": modo_ok,
    }
    try:
        resp = supabase.rpc("deslocar_parcela_divida_mes", params).execute()
        res = resp.data if isinstance(resp.data, dict) else {"sucesso": True}
    except Exception as ex:
        raise RuntimeError(_tratar_erro_caixinha(ex)) from ex

    for _k in ("caixinhas", "resumo_caixinhas", "lancamentos", "contas", "potes", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(_k)
    return res


def redistribuir_parcelas_divida_padrao(
    caixinha_id: str,
    valor_base: float | None = None,
) -> dict:
    """Limpa personalizações e meses pulados, redistribuindo igualmente o saldo restante."""
    cid = str(caixinha_id or "").strip()
    if not cid:
        raise ValueError("DemBox de dívida não identificado.")
    params = {
        "p_caixinha_id": cid,
        "p_valor_base": _validar_valor_payload(valor_base, permitir_zero=False, permitir_negativo=False, nome_campo="Valor base") if valor_base is not None else None,
    }
    try:
        resp = supabase.rpc("redistribuir_parcelas_divida_padrao", params).execute()
        res = resp.data if isinstance(resp.data, dict) else {"sucesso": True}
    except Exception as ex:
        raise RuntimeError(_tratar_erro_caixinha(ex)) from ex

    for _k in ("caixinhas", "resumo_caixinhas", "lancamentos", "contas", "potes", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(_k)
    return res


def deletar_caixinha(caixinha_id: str) -> bool:
    """Inativa uma caixinha (soft delete) e remove provisões pendentes não pagas."""
    try:
        resp = _aplicar_filtro_dono(
            supabase.table("caixinhas_teto").update({"ativo": False}).eq("id", str(caixinha_id))
        ).execute()
        try:
            _aplicar_filtro_dono(
                supabase.table("lancamentos")
                .delete()
                .eq("caixinha_id", str(caixinha_id))
                .eq("status", "Pendente")
                .ilike("subtipo", "%provisionamento%")
            ).execute()
            invalidar_cache("lancamentos")
        except Exception:
            pass
    except Exception as ex_del:
        msg_erro = _tratar_erro_caixinha(ex_del)
        raise RuntimeError(msg_erro) from ex_del

    invalidar_cache("caixinhas")
    invalidar_cache("resumo_caixinhas")
    invalidar_cache("dashboard")
    return bool(resp and resp.data)


def injetar_saldo_caixinha(
    caixinha_id: str,
    valor: float,
    descricao: str = "",
    conta_id: str | None = None,
    pote_id: str | None = None,
    data_aporte: str | None = None,
    gerar_despesa: bool = True,
    status_despesa: str = "Pago",
    status: str | None = None,
    abater_ao_confirmar: bool = False,
) -> dict:
    """
    Aumenta ou agenda o abastecimento de um DemBox (Etapa A - Provisão / Aporte).
    - `status` ('Pago' | 'Pendente', padrão 'Pago'; retrocompatível com `status_despesa`):
      - Se 'Pago': cria lançamento Provisionamento Pago (trigger SQL injeta na caixinha e debita a conta sem duplicar).
      - Se 'Pendente': cria lançamento Provisionamento Pendente (`data` e `data_vencimento`), SEM injetar saldo na
        caixinha e SEM debitar a conta bancária até que seja marcado como Pago.
    """
    try:
        v = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor do aporte")
    except ValueError as ex_v:
        return {"erro": str(ex_v)}

    from datetime import date
    dt_final = str(data_aporte or date.today().isoformat())[:10]
    status_raw = str(status or status_despesa or "Pago").strip()
    status_lanc = status_raw if status_raw in ("Pago", "Pendente") else "Pago"

    c = obter_caixinha(caixinha_id)
    if not c:
        return {"erro": "Caixinha não encontrada"}

    cid = str(caixinha_id)
    pote_id_alvo = pote_id or c.get("pote_id")
    conta_id_alvo = conta_id or c.get("conta_id")
    cat_id_alvo = c.get("categoria_id")
    subcat_id_alvo = c.get("subcategoria_id")
    nome_caixinha = c.get("nome", "Caixinha")
    ant_saldo = float(c.get("saldo_atual", 0) or 0)

    # Atualiza vínculos padrão da caixinha se informados
    upd_cx = {}
    if conta_id and str(conta_id) != str(c.get("conta_id") or ""):
        upd_cx["conta_id"] = str(conta_id)
    if pote_id and str(pote_id) != str(c.get("pote_id") or ""):
        upd_cx["pote_id"] = str(pote_id)
    if upd_cx:
        try:
            _aplicar_filtro_dono(supabase.table("caixinhas_teto").update(upd_cx).eq("id", cid)).execute()
        except Exception:
            pass

    resultado = {}
    lancamento_criado = False

    if gerar_despesa and v > 0:
        try:
            uid_auth = _exigir_user_id()
            dados_despesa = {
                "tipo": "Despesa",
                "subtipo": "Provisionamento",
                "forma_movimentacao": "Débito",
                "valor": v,
                "data": dt_final,
                "data_vencimento": dt_final,
                "status": status_lanc,
                "descricao": str(descricao or f"Provisão Caixinha · {nome_caixinha}"),
                "caixinha_id": cid,
                "conta_id": str(conta_id_alvo) if conta_id_alvo else None,
                "pote_id": str(pote_id_alvo) if pote_id_alvo else None,
                "categoria_id": cat_id_alvo or None,
                "subcategoria_id": subcat_id_alvo or None,
                "abater_ao_confirmar": bool(abater_ao_confirmar),
            }
            dados_despesa["user_id"] = uid_auth
            dados_despesa["perfil_id"] = uid_auth

            l_ins = supabase.table("lancamentos").insert(dados_despesa).execute()
            lid = l_ins.data[0].get("id") if (l_ins and l_ins.data) else None
            if lid:
                lancamento_criado = True
                if status_lanc == "Pendente":
                    # Provisão agendada: NÃO injeta saldo no DemBox nem altera conta bancária
                    resultado = {
                        "sucesso": True,
                        "agendado": True,
                        "status": "Pendente",
                        "caixinha_id": cid,
                        "lancamento_id": lid,
                        "saldo_anterior": ant_saldo,
                        "saldo_atual": ant_saldo,
                        "valor_agendado": v,
                    }
                else:
                    # O trigger trg_provisionamento_sincronizar_caixinha já inseriu a injeção e recalculou o saldo!
                    resultado = {
                        "sucesso": True,
                        "agendado": False,
                        "status": "Pago",
                        "caixinha_id": cid,
                        "lancamento_id": lid,
                        "saldo_anterior": ant_saldo,
                        "saldo_atual": ant_saldo + v,
                        "valor_injetado": v,
                    }
        except Exception as ex_lanc:
            print(f"[SupabaseClient] Erro ao registrar despesa do aporte na caixinha: {_sec.sanitizar_mensagem_log(ex_lanc)}")

    if not lancamento_criado and status_lanc == "Pago":
        try:
            resp = supabase.rpc("injetar_saldo_caixinha", {
                "p_caixinha_id": cid,
                "p_valor": v,
                "p_descricao": str(descricao or "Aporte de saldo"),
            }).execute()
            resultado = resp.data or {}
        except Exception:
            novo = ant_saldo + v
            atualizar_caixinha(cid, {"saldo_atual": novo})
            try:
                uid_fb = _exigir_user_id()
                supabase.table("caixinhas_teto_movimentacoes").insert({
                    "caixinha_id": cid,
                    "user_id": uid_fb,
                    "tipo": "injecao",
                    "valor": v,
                    "saldo_anterior": ant_saldo,
                    "saldo_posterior": novo,
                    "descricao": descricao or "Aporte de saldo",
                    "data": dt_final,
                }).execute()
            except Exception:
                pass
            resultado = {"sucesso": True, "saldo_anterior": ant_saldo, "saldo_atual": novo, "valor_injetado": v}

    if status_lanc == "Pago":
        recalcular_saldo_caixinha(cid)
    invalidar_cache("caixinhas")
    invalidar_cache("resumo_caixinhas")
    invalidar_cache("lancamentos")
    invalidar_cache("contas")
    invalidar_cache("potes")
    invalidar_cache("potes_resumo")
    invalidar_cache("dashboard")
    invalidar_cache("calendario")
    return resultado


def retirar_saldo_caixinha(
    caixinha_id: str,
    valor: float,
    conta_id: str,
    descricao: str = "",
    data_resgate: str | None = None,
) -> dict:
    """
    Resgata dinheiro guardado em um DemBox (ex: Dívidas & Quitações) de volta para uma Conta Bancária.
    - Diminui o saldo_atual e o total_guardado (via movimentação tipo='ajuste' com valor negativo).
    - Aumenta o saldo da Conta Bancária de destino (lançamento Receita / Resgate DemBox, sem pote_id).
    - Não distorce despesas do mês nem os 6 Potes.
    """
    v = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor da retirada")
    if not conta_id:
        raise ValueError("Selecione a Conta Bancária de destino.")

    from datetime import date
    dt_final = str(data_resgate or date.today().isoformat())[:10]
    cid = str(caixinha_id)

    c = obter_caixinha(cid)
    if not c:
        raise ValueError("DemBox não encontrado.")

    ant_saldo = round(float(c.get("saldo_atual", 0) or 0), 2)
    if v > ant_saldo + 0.005:
        raise ValueError(f"Valor maior que o saldo disponível em caixa ({ant_saldo:.2f}).")

    nome_caixinha = c.get("nome", "DemBox")
    desc_final = str(descricao or f"Resgate DemBox · {nome_caixinha}").strip()
    novo_saldo = round(max(0.0, ant_saldo - v), 2)
    uid_ret = _exigir_user_id()

    # 1. Credita de volta na Conta Bancária escolhida (Receita neutra de resgate, sem pote_id)
    dados_receita = {
        "tipo": "Receita",
        "subtipo": "Resgate DemBox",
        "forma_movimentacao": "Transferência",
        "valor": v,
        "data": dt_final,
        "status": "Pago",
        "descricao": desc_final,
        "caixinha_id": cid,
        "conta_id": str(conta_id),
        "pote_id": None,
        "categoria_id": c.get("categoria_id") or None,
        "subcategoria_id": c.get("subcategoria_id") or None,
    }
    dados_receita["user_id"] = uid_ret
    dados_receita["perfil_id"] = uid_ret

    l_ins = supabase.table("lancamentos").insert(dados_receita).execute()
    lid = l_ins.data[0].get("id") if (l_ins and l_ins.data) else None

    # 2. Registra movimentação negativa ('ajuste') no histórico do DemBox (Raio-X)
    mov_payload = {
        "caixinha_id": cid,
        "user_id": uid_ret,
        "tipo": "ajuste",
        "valor": -v,
        "saldo_anterior": ant_saldo,
        "saldo_posterior": novo_saldo,
        "descricao": desc_final,
        "data": dt_final,
        "lancamento_id": lid,
    }
    supabase.table("caixinhas_teto_movimentacoes").insert(mov_payload).execute()

    # 3. Recalcula e invalida caches
    recalcular_saldo_caixinha(cid)
    for chave in ("caixinhas", "resumo_caixinhas", "lancamentos", "contas", "potes", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(chave)

    return {
        "sucesso": True,
        "caixinha_id": cid,
        "lancamento_id": lid,
        "saldo_anterior": ant_saldo,
        "saldo_atual": novo_saldo,
        "valor_retirado": v,
    }


def ajustar_saldo_caixinha(
    caixinha_id: str,
    novo_saldo: float,
    alterar_banco: bool = False,
    conta_id: str | None = None,
    descricao: str = "",
    data_ajuste: str | None = None,
    saldo_referencia: float | None = None,
    permitir_zerar_negativo: bool = False,
) -> dict:
    """
    Ajusta ou zera o saldo real de um DemBox na competência especificada com duas modalidades seguras:
    - alterar_banco=False (padrão): Reconciliação puramente contábil no DemBox.
      Registra movimentação 'ajuste' com lancamento_id=None em caixinhas_teto_movimentacoes
      na data `data_ajuste` (competência do mês filtrado) e recalcula o saldo SEM alterar contas,
      SEM alterar os 6 Potes e NUNCA removendo/desvinculando lançamentos reais.
      Proteção: não permite zerar silenciosamente um saldo negativo causado por gastos reais
      (a menos que `permitir_zerar_negativo=True` ou `alterar_banco=True`).
    - alterar_banco=True: Transfere a diferença entre o DemBox e a conta bancária escolhida.
    - saldo_referencia: quando informado (ex.: saldo do mês filtrado na UI), calcula a diferença
      estritamente em relação àquela competência em vez do saldo global acumulado.
    """
    from datetime import date as _date

    alvo = _validar_valor_payload(novo_saldo if novo_saldo is not None else 0.0, permitir_zero=True, permitir_negativo=True, nome_campo="Novo saldo")
    cid = str(caixinha_id)
    c = obter_caixinha(cid)
    if not c:
        raise ValueError("DemBox não encontrado.")

    ant_saldo = (
        round(float(saldo_referencia), 2)
        if saldo_referencia is not None
        else round(float(c.get("saldo_atual", 0) or 0), 2)
    )
    if (
        not alterar_banco
        and not permitir_zerar_negativo
        and ant_saldo < -0.005
        and abs(alvo) < 0.005
    ):
        raise ValueError(
            "Não é permitido zerar saldo negativo causado por gastos reais do mês. "
            "Use 'Desfazer ajustes do mês' para limpar reconciliações manuais ou registre a provisão."
        )

    diferenca = round(alvo - ant_saldo, 2)
    nome_cx = c.get("nome", "DemBox")
    dt_final = str(data_ajuste or _date.today().isoformat())[:10]

    if abs(diferenca) < 0.005:
        return {
            "sucesso": True,
            "caixinha_id": cid,
            "saldo_anterior": ant_saldo,
            "saldo_atual": ant_saldo,
            "diferenca": 0.0,
            "alterou_banco": False,
        }

    desc_base = str(descricao or "").strip()

    if alterar_banco:
        if not conta_id:
            raise ValueError("Selecione a Conta Bancária para movimentar a diferença.")
        if diferenca < 0:
            desc_final = desc_base or f"Ajuste/Resgate DemBox · {nome_cx}"
            res = retirar_saldo_caixinha(
                caixinha_id=cid,
                valor=abs(diferenca),
                conta_id=str(conta_id),
                descricao=desc_final,
                data_resgate=dt_final,
            )
            res["diferenca"] = diferenca
            res["alterou_banco"] = True
            return res
        desc_final = desc_base or f"Ajuste/Aporte DemBox · {nome_cx}"
        res = injetar_saldo_caixinha(
            caixinha_id=cid,
            valor=diferenca,
            descricao=desc_final,
            conta_id=str(conta_id),
            data_aporte=dt_final,
        )
        return {
            "sucesso": True,
            "caixinha_id": cid,
            "saldo_anterior": ant_saldo,
            "saldo_atual": alvo,
            "diferenca": diferenca,
            "alterou_banco": True,
            "detalhe": res,
        }

    # Reconciliação neutra (SEM alterar saldo bancário)
    if alvo == 0.0:
        desc_padrao = f"Reconciliação de saldo · {nome_cx} (zerado sem impacto bancário)"
    else:
        desc_padrao = f"Reconciliação de saldo · {nome_cx} (sem impacto bancário)"
    desc_final = desc_base or desc_padrao

    uid_aj = _exigir_user_id()
    mov_payload = {
        "caixinha_id": cid,
        "user_id": uid_aj,
        "tipo": "ajuste",
        "valor": diferenca,
        "saldo_anterior": ant_saldo,
        "saldo_posterior": alvo,
        "descricao": desc_final,
        "data": dt_final,
        "lancamento_id": None,
    }
    supabase.table("caixinhas_teto_movimentacoes").insert(mov_payload).execute()

    recalcular_saldo_caixinha(cid)
    for chave in ("caixinhas", "resumo_caixinhas", "dashboard"):
        invalidar_cache(chave)

    return {
        "sucesso": True,
        "caixinha_id": cid,
        "saldo_anterior": ant_saldo,
        "saldo_atual": alvo,
        "diferenca": diferenca,
        "alterou_banco": False,
        "descricao": desc_final,
    }


def desfazer_ajustes_mes_caixinha(
    caixinha_id: str,
    data_inicio: str,
    data_fim: str,
) -> dict:
    """
    Remove exclusivamente ajustes manuais de reconciliação/zeramento (`tipo='ajuste'`
    e `lancamento_id IS NULL`) de um DemBox dentro da competência `[data_inicio, data_fim]`.
    NUNCA altera, oculta ou remove lançamentos reais em `lancamentos` nem provisões bancárias.
    """
    cid = str(caixinha_id or "").strip()
    if not cid:
        raise ValueError("DemBox obrigatório.")
    di = str(data_inicio)[:10]
    df = str(data_fim)[:10]
    if not di or not df:
        raise ValueError("Informe data_inicio e data_fim do mês.")

    resp_sel = _aplicar_filtro_dono(
        supabase.table("caixinhas_teto_movimentacoes")
        .select("id")
        .eq("caixinha_id", cid)
        .eq("tipo", "ajuste")
        .is_("lancamento_id", "null")
        .gte("data", di)
        .lte("data", df)
    ).execute()
    ids_ajustes = [str(r["id"]) for r in (resp_sel.data or []) if isinstance(r, dict) and r.get("id")]
    if ids_ajustes:
        _aplicar_filtro_dono(
            supabase.table("caixinhas_teto_movimentacoes")
            .delete()
            .in_("id", ids_ajustes)
        ).execute()

    recalcular_saldo_caixinha(cid)
    for chave in ("caixinhas", "resumo_caixinhas", "dashboard", "calendario"):
        invalidar_cache(chave)

    return {
        "sucesso": True,
        "caixinha_id": cid,
        "data_inicio": di,
        "data_fim": df,
        "removidos": len(ids_ajustes),
    }


def deduzir_saldo_caixinha(
    caixinha_id: str,
    valor: float,
    descricao: str = "",
    data_gasto: str | None = None,
    categoria_id: str | None = None,
    subcategoria_id: str | None = None,
    pote_id: str | None = None,
    membro_id: str | None = None,
    forma_movimentacao: str = "Pix",
) -> dict:
    """
    Registra gasto/abatimento direto de um DemBox (Provisão Mensal ou Dívida):
    - Grava lançamento completo em 'lancamentos' (tipo='Despesa', subtipo='Consumo Caixinha',
      conta_id=None) para visibilidade garantida nos Relatórios com neutralidade no Pote/Banco.
    - Grava movimentação vinculada em 'caixinhas_teto_movimentacoes' com lancamento_id.
    - Recalcula o saldo do DemBox e invalida todos os caches relacionados.
    """
    from datetime import date as _date

    v = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor da dedução")

    cid = str(caixinha_id)
    c = obter_caixinha(cid)
    if not c:
        raise ValueError("DemBox não encontrado.")

    nome_cx = c.get("nome", "DemBox")
    eh_divida = str(c.get("modalidade") or "provisao_mensal").strip().lower() in ("divida", "quitacao")
    desc_limpa = str(descricao or "").strip()
    desc_final = desc_limpa or (f"Abatimento · {nome_cx}" if eh_divida else f"Gasto · {nome_cx}")
    dt_final = str(data_gasto or _date.today().isoformat())[:10]
    ant_saldo = round(float(c.get("saldo_atual", 0) or 0), 2)
    novo_saldo = round(max(0.0, ant_saldo - v), 2)

    uid = _exigir_user_id()

    dados_lanc = {
        "tipo": "Despesa",
        "subtipo": "Consumo Caixinha",
        "forma_movimentacao": str(forma_movimentacao or "Pix"),
        "valor": v,
        "data": dt_final,
        "status": "Pago",
        "descricao": desc_final,
        "caixinha_id": cid,
        "conta_id": None,  # Neutro no banco (já descontado no provisionamento/aporte)
        "pote_id": pote_id or c.get("pote_id") or None,
        "categoria_id": categoria_id or c.get("categoria_id") or None,
        "subcategoria_id": subcategoria_id or c.get("subcategoria_id") or None,
        "membro_id": membro_id or c.get("membro_id") or None,
    }
    if uid:
        dados_lanc["user_id"] = uid
        dados_lanc["perfil_id"] = uid

    lid = None
    l_ins = supabase.table("lancamentos").insert(dados_lanc).execute()
    if l_ins and l_ins.data:
        lid = str(l_ins.data[0].get("id"))

    mov_payload = {
        "caixinha_id": cid,
        "user_id": uid,
        "tipo": "deducao",
        "valor": v,
        "saldo_anterior": ant_saldo,
        "saldo_posterior": novo_saldo,
        "descricao": desc_final,
        "data": dt_final,
        "lancamento_id": lid,
    }
    try:
        supabase.table("caixinhas_teto_movimentacoes").insert(mov_payload).execute()
    except Exception:
        pass

    recalcular_saldo_caixinha(cid)
    for chave in ("caixinhas", "resumo_caixinhas", "lancamentos", "contas", "potes", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(chave)

    return {
        "sucesso": True,
        "caixinha_id": cid,
        "lancamento_id": lid,
        "saldo_anterior": ant_saldo,
        "saldo_atual": novo_saldo,
        "valor_deduzido": v,
        "descricao": desc_final,
    }


def excluir_movimentacao_caixinha(
    caixinha_id: str,
    mov_id: str | None = None,
    lancamento_id: str | None = None,
) -> dict:
    """Exclui uma movimentação/lançamento do histórico do Raio-X e recalcula o saldo do DemBox."""
    cid = str(caixinha_id)
    if lancamento_id:
        lid = str(lancamento_id)
        try:
            _aplicar_filtro_dono(
                supabase.table("caixinhas_teto_movimentacoes").delete().eq("lancamento_id", lid)
            ).execute()
        except Exception:
            pass
        _aplicar_filtro_dono(supabase.table("lancamentos").delete().eq("id", lid)).execute()
    elif mov_id:
        _aplicar_filtro_dono(
            supabase.table("caixinhas_teto_movimentacoes").delete().eq("id", str(mov_id))
        ).execute()
    else:
        raise ValueError("Informe mov_id ou lancamento_id para excluir.")

    recalcular_saldo_caixinha(cid)
    for chave in ("caixinhas", "resumo_caixinhas", "lancamentos", "contas", "potes", "potes_resumo", "dashboard", "calendario"):
        invalidar_cache(chave)
    return {"sucesso": True, "caixinha_id": cid}


def listar_caixinhas_opcoes(forcar_atualizacao: bool = False) -> list[dict]:
    """
    Retorna opções simplificadas das caixinhas para formulários de lançamentos com cache RAM:
    [{'id': str, 'nome': str, 'saldo_atual': float, 'cor': str, 'valor_meta': float}]
    """
    if not forcar_atualizacao:
        cached = obter_cache("caixinhas_opcoes")
        if cached is not None:
            return list(cached)
    itens = listar_caixinhas(forcar_atualizacao=forcar_atualizacao)
    opcoes = [
        {
            "id": str(c.get("id")),
            "nome": c.get("nome", "Caixinha"),
            "saldo_atual": float(c.get("saldo_atual", 0) or 0),
            "cor": c.get("cor", "#10B981"),
            "valor_meta": float(c.get("valor_meta", 0) or 0),
            "pote_id": c.get("pote_id"),
            "conta_id": c.get("conta_id"),
            "categoria_id": c.get("categoria_id"),
            "subcategoria_id": c.get("subcategoria_id"),
        }
        for c in itens
    ]
    salvar_cache("caixinhas_opcoes", opcoes, ttl=TTL_CADASTROS_BASE)
    return list(opcoes)











def obter_resumo_caixinhas(
    forcar_atualizacao: bool = False,
    data_inicio: str | None = None,
    data_fim: str | None = None,
) -> dict:
    """Calcula os KPIs consolidados de todos os DemBoxes ativos (Provisões Mensais + Quitação de Dívidas)."""
    subchave = f"{_visao_cache_key()}|{data_inicio}_{data_fim}" if (data_inicio or data_fim) else f"{_visao_cache_key()}|padrao"
    if not forcar_atualizacao:
        cached = obter_cache("resumo_caixinhas", subchave=subchave)
        if cached is not None:
            return dict(cached)

    itens = listar_caixinhas(forcar_atualizacao=forcar_atualizacao, data_inicio=data_inicio, data_fim=data_fim)
    from datetime import date
    hoje = date.today()

    provisoes = [c for c in itens if c.get("modalidade") != "divida"]
    dividas = [c for c in itens if c.get("modalidade") == "divida"]

    tot_meta = sum(float(c.get("valor_provisionado_periodo", c.get("valor_meta", 0)) or 0) for c in itens)
    tot_saldo = round(sum(float(c.get("saldo_disponivel", c.get("saldo_atual", 0)) or 0) for c in itens), 2)
    tot_consumido = round(sum(float(c.get("valor_consumido", c.get("total_gasto", 0)) or 0) for c in itens), 2)
    tot_previsto = round(sum(float(c.get("valor_previsto", c.get("total_previsto", 0)) or 0) for c in itens), 2)
    tot_compromissos = round(tot_consumido + tot_previsto, 2)
    tot_guardado = round(sum(max(0.0, float(c.get("saldo_disponivel", c.get("saldo_atual", 0)) or 0)) for c in itens), 2)
    tot_falta_guardar = round(sum(float(c.get("falta_provisionar", 0) or 0) for c in itens), 2)
    tot_cobertura = round(sum(float(c.get("cobertura", 0) or 0) for c in itens), 2)
    tot_provisao_agendada = round(sum(float(c.get("provisao_agendada", 0) or 0) for c in itens), 2)
    tot_gasto = tot_consumido
    pct_rest = (tot_saldo / tot_meta * 100) if tot_meta > 0 else 0.0

    ritmo_total = 0.0
    for c in provisoes:
        s = float(c.get("saldo_atual", 0) or 0)
        dt_str = c.get("data_alvo")
        if dt_str and s > 0:
            try:
                from datetime import datetime
                d_alvo = datetime.strptime(str(dt_str)[:10], "%Y-%m-%d").date()
                dias = max(1, (d_alvo - hoje).days + 1)
                ritmo_total += (s / dias)
            except Exception:
                pass

    tot_dividas_meta = sum(float(c.get("valor_meta", 0) or 0) for c in dividas)
    tot_dividas_guardado = sum(float(c.get("total_guardado", c.get("saldo_atual", 0)) or 0) for c in dividas)
    tot_dividas_falta = sum(float(c.get("falta_guardar", 0) or 0) for c in dividas)

    res = {
        "total_meta": tot_meta,
        "total_saldo": tot_saldo,
        "total_gasto": tot_gasto,
        "total_consumido": tot_consumido,
        "total_previsto": tot_previsto,
        "total_compromissos": tot_compromissos,
        "total_guardado": tot_guardado,
        "total_falta_guardar": tot_falta_guardar,
        "total_cobertura": tot_cobertura,
        "total_provisao_agendada": tot_provisao_agendada,
        "provisao_agendada": tot_provisao_agendada,
        "percentual_restante": pct_rest,
        "qtd_caixinhas": len(itens),
        "qtd_provisoes": len(provisoes),
        "qtd_dividas": len(dividas),
        "total_dividas_meta": tot_dividas_meta,
        "total_dividas_guardado": tot_dividas_guardado,
        "total_dividas_falta": tot_dividas_falta,
        "ritmo_diario_total": ritmo_total,
        "caixinhas": itens,
        "data_inicio": data_inicio,
        "data_fim": data_fim,
    }
    salvar_cache("resumo_caixinhas", res, subchave=subchave, ttl=TTL_CADASTROS_BASE)
    return res


def obter_extrato_caixinha(
    caixinha_id: str,
    data_inicio: str | None = None,
    data_fim: str | None = None,
) -> dict:
    """
    Retorna o Raio-X completo de um DemBox (Provisão Mensal ou Dívida/Quitação):
    - Recalcula o saldo em tempo real.
    - Quando data_inicio e data_fim são informados, filtra histórico e métricas para o período.
    - Lista o histórico cronológico com lancamento_id e mov_id para edição/exclusão direta.
    """
    if not caixinha_id:
        return {}
    cid = str(caixinha_id)
    dt_ini_f = str(data_inicio)[:10] if data_inicio else None
    dt_fim_f = str(data_fim)[:10] if data_fim else None

    try:
        recalcular_saldo_caixinha(cid)
    except Exception:
        pass

    c = obter_caixinha(cid)
    if not c:
        return {}

    try:
        contas_todas = listar_contas() or []
        mapa_contas = {str(cta.get("id")): cta.get("nome", "Conta") for cta in contas_todas if cta.get("id")}
    except Exception:
        mapa_contas = {}

    movs = []
    try:
        m_q = _aplicar_filtro_dono(
            supabase.table("caixinhas_teto_movimentacoes")
            .select(_COLS_CAIXINHA_MOVS)
            .eq("caixinha_id", cid)
        )
        if dt_ini_f:
            m_q = m_q.gte("data", dt_ini_f)
        if dt_fim_f:
            m_q = m_q.lte("data", dt_fim_f)
        m_resp = m_q.order("data", desc=True).order("criado_em", desc=True).execute()
        movs = m_resp.data or []
    except Exception:
        movs = []

    lancs = []
    try:
        l_q = _aplicar_filtro_dono(
            supabase.table("lancamentos")
            .select("id, valor, data, descricao, subtipo, status, tipo, conta_id, categoria_id, subcategoria_id, pote_id, membro_id, forma_movimentacao, caixinha_id, criado_em")
            .eq("caixinha_id", cid)
        )
        if dt_ini_f:
            l_q = l_q.gte("data", dt_ini_f)
        if dt_fim_f:
            l_q = l_q.lte("data", dt_fim_f)
        l_resp = l_q.order("data", desc=True).order("criado_em", desc=True).execute()
        lancs = l_resp.data or []
    except Exception:
        lancs = []

    mapa_lancs = {str(l.get("id")): l for l in lancs if l.get("id")}
    lanc_ids_vistos = set()
    historico = []

    total_guardado = 0.0
    total_abatido = 0.0
    valor_previsto = 0.0

    for m in movs:
        lid = str(m.get("lancamento_id")) if m.get("lancamento_id") else None
        if lid:
            lanc_ids_vistos.add(lid)
        l_ref = mapa_lancs.get(lid) if lid else None
        tp_mov = str(m.get("tipo") or "").lower()
        val_m = float((l_ref.get("valor") if l_ref else None) or m.get("valor", 0) or 0)
        dt_m = str((l_ref.get("data") if l_ref else None) or m.get("data") or "")[:10]
        desc_m = (l_ref.get("descricao") if l_ref else None) or m.get("descricao") or ("Aporte / Guardado" if tp_mov == "injecao" else "Abatimento / Gasto")
        cta_id = (l_ref.get("conta_id") if l_ref else None) or c.get("conta_id")
        cta_nome = mapa_contas.get(str(cta_id)) if cta_id else None
        st_m = str((l_ref.get("status") if l_ref else None) or "Pago")

        if tp_mov == "injecao":
            natureza = "entrada"
            total_guardado += val_m
        elif tp_mov == "ajuste" and val_m < 0:
            natureza = "resgate"
            total_guardado += val_m
            val_m = abs(val_m)
        elif tp_mov == "ajuste":
            natureza = "entrada"
            total_guardado += val_m
        else:
            if st_m.strip().lower() == "pendente":
                natureza = "previsto"
                valor_previsto += val_m
            else:
                natureza = "saida"
                total_abatido += val_m

        historico.append({
            "id": str(m.get("id")),
            "mov_id": str(m.get("id")),
            "lancamento_id": lid,
            "lancamento": l_ref,
            "data": dt_m,
            "descricao": desc_m,
            "valor": val_m,
            "natureza": natureza,
            "status": st_m,
            "conta_nome": cta_nome,
            "criado_em": str(m.get("criado_em") or ""),
        })

    for l in lancs:
        lid = str(l.get("id"))
        if lid in lanc_ids_vistos:
            continue
        val_l = float(l.get("valor", 0) or 0)
        subt_l = str(l.get("subtipo") or "").strip().lower()
        st_l = str(l.get("status") or "Pago")
        dt_l = str(l.get("data") or "")[:10]
        desc_l = l.get("descricao") or ("Provisão" if subt_l == "provisionamento" else "Consumo / Abatimento")
        cta_id = l.get("conta_id") or c.get("conta_id")
        cta_nome = mapa_contas.get(str(cta_id)) if cta_id else None

        if subt_l == "provisionamento":
            if st_l == "Pago":
                natureza = "entrada"
                total_guardado += val_l
            else:
                natureza = "pendente"
        else:
            if st_l.strip().lower() == "pendente":
                natureza = "previsto"
                valor_previsto += val_l
            else:
                natureza = "saida"
                total_abatido += val_l

        historico.append({
            "id": lid,
            "mov_id": None,
            "lancamento_id": lid,
            "lancamento": l,
            "data": dt_l,
            "descricao": desc_l,
            "valor": val_l,
            "natureza": natureza,
            "status": st_l,
            "conta_nome": cta_nome,
            "criado_em": str(l.get("criado_em") or ""),
        })

    historico.sort(key=lambda x: (str(x.get("data") or ""), str(x.get("criado_em") or "")), reverse=True)

    meta_val = float(c.get("valor_meta", 0) or 0)
    total_guardado = round(total_guardado, 2)
    total_abatido = round(total_abatido, 2)
    valor_previsto = round(valor_previsto, 2)
    # Permite saldo disponível NEGATIVO (sem max(0.0, ...))
    saldo_atual = round(total_guardado - total_abatido, 2)
    cobertura = round(saldo_atual - valor_previsto, 2)
    falta_provisionar = round(
        max(0.0, valor_previsto - max(0.0, saldo_atual)) + abs(min(0.0, saldo_atual)),
        2,
    )
    mod_raw = str(c.get("modalidade") or "provisao_mensal").strip().lower()
    eh_divida = mod_raw in ("divida", "quitacao")
    falta_guardar = max(0.0, meta_val - (total_guardado if eh_divida else saldo_atual))
    base_pct = total_guardado if eh_divida else saldo_atual
    pct_conquista = min(1.0, max(0.0, base_pct / meta_val)) if meta_val > 0 else 0.0

    c["modalidade"] = "divida" if eh_divida else "provisao_mensal"
    c["saldo_atual"] = saldo_atual
    c["saldo_disponivel"] = saldo_atual
    c["total_guardado"] = total_guardado
    c["total_abatido"] = total_abatido
    c["valor_consumido"] = total_abatido
    c["total_gasto"] = total_abatido
    c["valor_previsto"] = valor_previsto
    c["total_previsto"] = valor_previsto
    c["cobertura"] = cobertura
    c["saldo_projetado"] = cobertura
    c["falta_provisionar"] = falta_provisionar
    c["falta_guardar"] = falta_guardar
    c["pct_conquista"] = pct_conquista

    return {
        "caixinha": c,
        "historico": historico,
        "valor_meta": meta_val,
        "total_guardado": total_guardado,
        "total_abatido": total_abatido,
        "valor_consumido": total_abatido,
        "valor_previsto": valor_previsto,
        "total_previsto": valor_previsto,
        "saldo_atual": saldo_atual,
        "saldo_disponivel": saldo_atual,
        "cobertura": cobertura,
        "falta_provisionar": falta_provisionar,
        "falta_guardar": falta_guardar,
        "pct_conquista": pct_conquista,
    }


def transferir_entre_demboxes(
    origem_id: str,
    destino_id: str,
    valor: float,
    data: str | None = None,
    descricao: str | None = None,
) -> dict:
    """Transfere saldo entre dois DemBoxes (100% neutro para Contas e 6 Potes)."""
    from datetime import date as _date

    if not origem_id or not destino_id:
        raise ValueError("Informe o DemBox de origem e o de destino.")
    if str(origem_id) == str(destino_id):
        raise ValueError("Os DemBoxes de origem e destino devem ser diferentes.")
    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor da transferência")

    dt_str = str(data)[:10] if data else _date.today().isoformat()
    desc = str(descricao or "Transferência entre DemBoxes").strip()

    try:
        resp = supabase.rpc(
            "transferir_entre_demboxes",
            {
                "p_origem_id": str(origem_id),
                "p_destino_id": str(destino_id),
                "p_valor": val,
                "p_data": dt_str,
                "p_descricao": desc,
            },
        ).execute()
        invalidar_cache("caixinhas")
        invalidar_cache("resumo_caixinhas")
        invalidar_cache("dashboard")
        if resp and resp.data:
            return resp.data if isinstance(resp.data, dict) else {"sucesso": True, "dados": resp.data}
    except Exception:
        pass

    # Fallback seguro em Python: 2 movimentos de ajuste (-val na origem, +val no destino)
    uid = _exigir_user_id()
    mov_origem = {
        "caixinha_id": str(origem_id),
        "tipo": "ajuste",
        "valor": -val,
        "data": dt_str,
        "descricao": f"{desc} (saída)",
    }
    mov_destino = {
        "caixinha_id": str(destino_id),
        "tipo": "ajuste",
        "valor": val,
        "data": dt_str,
        "descricao": f"{desc} (entrada)",
    }
    if uid:
        mov_origem["user_id"] = uid
        mov_destino["user_id"] = uid

    supabase.table("caixinhas_teto_movimentacoes").insert([mov_origem, mov_destino]).execute()
    recalcular_saldo_caixinha(str(origem_id))
    recalcular_saldo_caixinha(str(destino_id))
    invalidar_cache("caixinhas")
    invalidar_cache("resumo_caixinhas")
    invalidar_cache("dashboard")
    return {
        "sucesso": True,
        "origem_id": str(origem_id),
        "destino_id": str(destino_id),
        "valor": val,
        "data": dt_str,
    }


def transferir_saldo_mes_dembox(
    caixinha_id: str,
    mes_origem: str,
    mes_destino: str,
    valor: float,
    descricao: str | None = None,
) -> dict:
    """Move saldo de um DemBox entre meses (ex: jogar sobra p/ próximo mês ou puxar do mês anterior)."""
    if not caixinha_id:
        raise ValueError("Informe o DemBox.")
    if not mes_origem or not mes_destino:
        raise ValueError("Informe o mês de origem e o mês de destino.")
    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor da transferência")

    def _norm_data_mes(m: str) -> str:
        s = str(m).strip()[:10]
        return f"{s}-01" if len(s) == 7 else s

    dt_orig = _norm_data_mes(mes_origem)
    dt_dest = _norm_data_mes(mes_destino)
    desc = str(descricao or f"Transferência de saldo ({dt_orig[:7]} → {dt_dest[:7]})").strip()

    try:
        resp = supabase.rpc(
            "transferir_saldo_mes_dembox",
            {
                "p_caixinha_id": str(caixinha_id),
                "p_mes_origem": dt_orig,
                "p_mes_destino": dt_dest,
                "p_valor": val,
                "p_descricao": desc,
            },
        ).execute()
        invalidar_cache("caixinhas")
        invalidar_cache("resumo_caixinhas")
        invalidar_cache("dashboard")
        if resp and resp.data:
            return resp.data if isinstance(resp.data, dict) else {"sucesso": True, "dados": resp.data}
    except Exception:
        pass

    # Fallback seguro em Python: 2 ajustes na mesma caixinha nas datas de origem e destino
    uid = _exigir_user_id()
    mov_sai = {
        "caixinha_id": str(caixinha_id),
        "tipo": "ajuste",
        "valor": -val,
        "data": dt_orig,
        "descricao": f"{desc} (saída)",
    }
    mov_ent = {
        "caixinha_id": str(caixinha_id),
        "tipo": "ajuste",
        "valor": val,
        "data": dt_dest,
        "descricao": f"{desc} (entrada)",
    }
    if uid:
        mov_sai["user_id"] = uid
        mov_ent["user_id"] = uid

    supabase.table("caixinhas_teto_movimentacoes").insert([mov_sai, mov_ent]).execute()
    recalcular_saldo_caixinha(str(caixinha_id))
    invalidar_cache("caixinhas")
    invalidar_cache("resumo_caixinhas")
    invalidar_cache("dashboard")
    return {
        "sucesso": True,
        "caixinha_id": str(caixinha_id),
        "mes_origem": dt_orig,
        "mes_destino": dt_dest,
        "valor": val,
    }


def cobrir_saldo_dembox(
    caixinha_id: str,
    valor: float,
    origem_tipo: str,
    conta_id: str | None = None,
    caixinha_origem_id: str | None = None,
    origem_caixinha_id: str | None = None,
    mes_origem: str | None = None,
    data: str | None = None,
    descricao: str | None = None,
) -> dict:
    """
    Cobre saldo negativo (ou reforça saldo) de um DemBox a partir de 3 origens:
      - 'conta': aporta da conta bancária informada (`conta_id`).
      - 'dembox': transfere de outro DemBox (`caixinha_origem_id`).
      - 'mes' / 'mes_anterior': puxa sobra de outro mês (`mes_origem`).
    """
    from datetime import date as _date

    if not caixinha_id:
        raise ValueError("Informe o DemBox a cobrir.")
    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor da cobertura")

    origem = str(origem_tipo or "").strip().lower()
    cx_orig_final = caixinha_origem_id or origem_caixinha_id
    dt_str = str(data)[:10] if data else _date.today().isoformat()
    desc = str(descricao or "Cobertura de saldo DemBox").strip()

    if origem == "conta":
        if not conta_id:
            raise ValueError("Selecione a conta bancária de origem.")
        cx = obter_caixinha(str(caixinha_id)) or {}
        res = injetar_saldo_caixinha(
            caixinha_id=str(caixinha_id),
            valor=val,
            descricao=desc,
            conta_id=str(conta_id),
            pote_id=cx.get("pote_id"),
            data_aporte=dt_str,
            gerar_despesa=True,
            status_despesa="Pago",
        )
        invalidar_cache("caixinhas")
        invalidar_cache("resumo_caixinhas")
        invalidar_cache("contas")
        invalidar_cache("lancamentos")
        invalidar_cache("potes_resumo")
        invalidar_cache("dashboard")
        return {"sucesso": True, "origem_tipo": "conta", "resultado": res}

    if origem == "dembox":
        if not cx_orig_final:
            raise ValueError("Selecione o DemBox de origem.")
        return transferir_entre_demboxes(
            origem_id=str(cx_orig_final),
            destino_id=str(caixinha_id),
            valor=val,
            data=dt_str,
            descricao=desc,
        )

    if origem in ("mes", "mes_anterior"):
        if not mes_origem:
            raise ValueError("Informe o mês de origem do saldo.")
        return transferir_saldo_mes_dembox(
            caixinha_id=str(caixinha_id),
            mes_origem=mes_origem,
            mes_destino=dt_str,
            valor=val,
            descricao=desc,
        )

    raise ValueError(f"Origem inválida para cobertura de saldo: '{origem_tipo}'. Use 'conta', 'dembox' ou 'mes'.")


def converter_lancamento_para_dembox(lancamento_id: str, caixinha_id: str) -> dict:
    """
    Converte uma despesa existente em consumo de DemBox:
    - Define caixinha_id, subtipo='Consumo Caixinha', forma_movimentacao='Caixinha'
    - Remove vínculo fantasma de conta/cartão (conta_id=None, cartao_id=None, fatura_id=None)
    - Preserva integralmente status, valor, data, categoria_id, pote_id e descrição.
    """
    if not lancamento_id or not caixinha_id:
        raise ValueError("Informe o lançamento e o DemBox de destino.")

    payload = {
        "caixinha_id": str(caixinha_id),
        "subtipo": "Consumo Caixinha",
        "forma_movimentacao": "Caixinha",
        "conta_id": None,
        "cartao_id": None,
        "fatura_id": None,
    }
    resp = _aplicar_filtro_dono(
        supabase.table("lancamentos")
        .update(payload)
        .eq("id", str(lancamento_id))
    ).execute()
    recalcular_saldo_caixinha(str(caixinha_id))
    invalidar_cache("lancamentos")
    invalidar_cache("contas")
    invalidar_cache("cartoes")
    invalidar_cache("faturas")
    invalidar_cache("caixinhas")
    invalidar_cache("resumo_caixinhas")
    invalidar_cache("potes_resumo")
    invalidar_cache("dashboard")
    return {
        "sucesso": True,
        "lancamento_id": str(lancamento_id),
        "caixinha_id": str(caixinha_id),
        "dados": (resp.data[0] if resp and resp.data else payload),
    }


# =============================================================================



# CALENDÁRIO FINANCEIRO INTERATIVO (MAPA DE CALOR + ROSCA + FATURAS)



# =============================================================================



def obter_saldo_consolidado_contas(contas_lista: list | None = None) -> float:



    """



    Retorna a soma consolidada do saldo atual das contas bancárias ativas do usuário



    (posição real de liquidez/estoque em caixa).



    """



    if contas_lista is None:



        try:



            contas_lista = listar_contas()



        except Exception:



            contas_lista = []



    total = 0.0



    for c in (contas_lista or []):



        try:



            total += float(c.get("saldo_atual", c.get("saldo_inicial", 0.0)) or 0.0)



        except Exception:



            pass



    return round(total, 2)











def _calcular_saldo_abertura_com_saldo(
    dias_lista: list[dict],
    d_ini_str: str,
    d_fim_str: str,
    saldo_contas_atual: float,
    data_hoje=None,
) -> float:
    """
    Calcula o saldo bancário de abertura no 1º dia do período (`d_ini_str`) para o modo
    'com_saldo', evitando o desconto em dobro de lançamentos JÁ PAGOS no próprio mês.
    Regra matemática:
      - O `saldo_contas_atual` de hoje JÁ reflete todas as receitas e despesas pagas
        no mês corrente até hoje.
      - Logo, no mês corrente (`d_ini <= hoje <= d_fim`):
          saldo_abertura(01/MM) = saldo_contas_atual - receitas_pagas_no_periodo + despesas_pagas_no_periodo
      - Ao percorrer o mês dia a dia a partir de `saldo_abertura`, no dia de hoje o
        saldo acumulado crava exatamente em `saldo_contas_atual` (sem desconto em dobro).
    """
    from datetime import date as _date

    s_atual = round(float(saldo_contas_atual or 0.0), 2)
    try:
        dt_ini = _date.fromisoformat(str(d_ini_str)[:10])
        dt_fim = _date.fromisoformat(str(d_fim_str)[:10])
    except Exception:
        return s_atual

    hoje_ref = data_hoje if isinstance(data_hoje, _date) else _date.today()
    if not (dt_ini <= hoje_ref <= dt_fim):
        return s_atual

    rec_pagas = 0.0
    desp_pagas = 0.0
    for d_it in (dias_lista or []):
        dt_s = str(d_it.get("data") or "")[:10]
        if not dt_s:
            continue
        try:
            dt_d = _date.fromisoformat(dt_s)
        except Exception:
            continue
        if not (dt_ini <= dt_d <= dt_fim):
            continue
        for l_it in (d_it.get("lancamentos") or []):
            if not isinstance(l_it, dict):
                continue
            if l_it.get("neutro_caixinha"):
                continue
            if str(l_it.get("status") or "").strip().lower() != "pago":
                continue
            val = float(l_it.get("valor", 0) or 0)
            if val <= 0:
                continue
            tp = str(l_it.get("tipo") or "").strip().lower()
            if tp.startswith("rec"):
                rec_pagas += val
            elif tp.startswith("desp"):
                desp_pagas += val

    return round(s_atual - rec_pagas + desp_pagas, 2)


def recalcular_modo_calendario(
    pacote: dict,
    modo: str,
    saldo_contas: float | None = None,
) -> dict:
    """
    Recalcula instantaneamente em O(N) client-side o Calendário Financeiro e a Proteção de Fluxo:
    - 'isolado': Começa do R$ 0,00 no primeiro dia do filtro (resultado operacional puro).
    - 'com_saldo': Começa do saldo real de abertura do 1º dia do mês (revertendo itens já
      pagos no mês corrente para não descontar em dobro, cravando hoje no saldo real do banco).
    """
    if not isinstance(pacote, dict) or "dias" not in pacote:
        return pacote

    m_modo = "com_saldo" if modo == "com_saldo" else "isolado"
    s_contas = float(
        saldo_contas
        if saldo_contas is not None
        else (pacote.get("saldo_contas_consolidado") or 0.0)
    )

    dias_lista = pacote.get("dias") or []
    primeiro_d = str(dias_lista[0].get("data") or "")[:10] if dias_lista else ""
    ultimo_d = str(dias_lista[-1].get("data") or "")[:10] if dias_lista else ""
    d_ini_str = str(pacote.get("filtro_inicio") or pacote.get("data_inicio") or primeiro_d)[:10]
    d_fim_str = str(pacote.get("filtro_fim") or pacote.get("data_fim") or ultimo_d)[:10]
    grid_ini_s = str(pacote.get("grid_inicio") or d_ini_str)[:10]
    grid_fim_s = str(pacote.get("grid_fim") or d_fim_str)[:10]

    s_base = (
        _calcular_saldo_abertura_com_saldo(dias_lista, d_ini_str, d_fim_str, s_contas)
        if m_modo == "com_saldo"
        else 0.0
    )

    pacote["modo_saldo"] = m_modo
    pacote["saldo_base_inicial"] = s_base
    pacote["saldo_abertura_mes"] = s_base
    pacote["saldo_contas_consolidado"] = s_contas

    pacote["acumulados_por_dia"] = _calcular_acumulados_calendario(
        dias_lista,
        d_ini_str,
        d_fim_str,
        grid_ini_s,
        grid_fim_s,
        saldo_base_inicial=s_base,
        modo_saldo=m_modo,
    )

    pacote["protecao_fluxo"] = calcular_protecao_fluxo_caixa(
        dias_lista, pacote["acumulados_por_dia"], d_ini_str, d_fim_str
    )

    if isinstance(pacote.get("kpis"), dict):
        pacote["kpis"]["modo_saldo"] = m_modo
        pacote["kpis"]["saldo_base_inicial"] = s_base
        pacote["kpis"]["saldo_abertura_mes"] = s_base
        pacote["kpis"]["saldo_contas_consolidado"] = s_contas
        res_m = float(pacote["kpis"].get("resultado_mes", 0.0) or 0.0)
        pacote["kpis"]["saldo_projetado_com_contas"] = round(s_base + res_m, 2)

    return pacote











def _extrair_metricas_dia_calendario(
    info_c: dict,
    dt_ini_f,
    dt_fim_f,
) -> tuple[float, float, float, float, float, float, float, int]:
    """
    Extrai e normaliza as métricas financeiras de um dia do calendário:
    (receitas, desp_conta, desp_cartao, desp_consumo, investimentos,
     inv_outra_comp, desp_outra_comp, qtd_lancamentos).
    Identifica investimentos/aportes exclusivamente via posicao == 6 ou subtipo
    investimento/aporte (nunca por nome de pote), com fallback seguro a partir de
    `lancamentos` quando os campos agregados não vieram pré-calculados da RPC.
    """
    from datetime import date as _date
    from core.potes import eh_lancamento_investimento

    r_d = float(info_c.get("total_receitas", 0) or 0)
    sc_d = float(info_c.get("despesas_conta", 0) or 0)
    sr_d = float(info_c.get("despesas_cartao", 0) or 0)
    st_d = float(info_c.get("total_despesas", sc_d + sr_d) or 0)
    q_d = int(info_c.get("qtd_lancamentos", 0) or 0)

    tem_campos_rpc = (
        "total_investimentos" in info_c
        and "total_despesas_consumo" in info_c
    )
    if tem_campos_rpc:
        inv_d = float(info_c.get("total_investimentos", 0) or 0)
        desp_cons_d = float(info_c.get("total_despesas_consumo", max(0.0, st_d - inv_d)) or 0)
        inv_outra_d = float(info_c.get("total_investimentos_outra_comp", 0) or 0)
        desp_outra_d = float(info_c.get("total_despesas_outra_comp", 0) or 0)
        return r_d, sc_d, sr_d, desp_cons_d, inv_d, inv_outra_d, desp_outra_d, q_d

    lancs = info_c.get("lancamentos") or []
    if not lancs:
        info_c["total_investimentos"] = 0.0
        info_c["total_despesas_consumo"] = round(st_d, 2)
        info_c["total_investimentos_outra_comp"] = 0.0
        info_c["total_despesas_outra_comp"] = 0.0
        return r_d, sc_d, sr_d, st_d, 0.0, 0.0, 0.0, q_d

    inv_d = 0.0
    desp_cons_d = 0.0
    inv_outra_d = 0.0
    desp_outra_d = 0.0
    for l_it in lancs:
        if not isinstance(l_it, dict):
            continue
        if l_it.get("neutro_caixinha"):
            continue
        tp = str(l_it.get("tipo") or "").strip().lower()
        if not tp.startswith("desp"):
            continue
        val = float(l_it.get("valor", 0) or 0)
        if val <= 0:
            continue
        eh_inv = eh_lancamento_investimento(l_it)
        # Verifica se há competencia_mes explícita fora do período ativo [dt_ini_f, dt_fim_f]
        # (faturas pagas no dia continuam refletindo o movimento real do dia no Movimento Puro)
        fora_comp = bool(l_it.get("competencia_fora_periodo", False))
        if not fora_comp:
            comp_raw = str(l_it.get("competencia_mes") or "")[:10]
            if comp_raw:
                try:
                    dt_comp = _date.fromisoformat(comp_raw)
                    if not (dt_ini_f <= dt_comp <= dt_fim_f):
                        fora_comp = True
                except Exception:
                    pass
        if eh_inv:
            inv_d += val
            if fora_comp:
                inv_outra_d += val
        else:
            desp_cons_d += val
            if fora_comp:
                desp_outra_d += val

    inv_d = round(inv_d, 2)
    desp_cons_d = round(desp_cons_d, 2)
    inv_outra_d = round(inv_outra_d, 2)
    desp_outra_d = round(desp_outra_d, 2)
    info_c["total_investimentos"] = inv_d
    info_c["total_despesas_consumo"] = desp_cons_d
    info_c["total_investimentos_outra_comp"] = inv_outra_d
    info_c["total_despesas_outra_comp"] = desp_outra_d
    return r_d, sc_d, sr_d, desp_cons_d, inv_d, inv_outra_d, desp_outra_d, q_d


def _calcular_acumulados_calendario(
    dias_lista: list[dict],
    d_ini_str: str,
    d_fim_str: str,
    grid_ini_str: str,
    grid_fim_str: str,
    saldo_base_inicial: float = 0.0,
    modo_saldo: str | None = None,
) -> dict[str, dict]:
    """
    Pré-calcula em O(N) a soma contínua acumulada (Running Sum) de receitas,
    despesas de consumo, investimentos/aportes (Pote 6) e saldo líquido desde o
    primeiro dia do filtro ativo (`d_ini_str`) até cada data da grade.
    - No modo 'isolado' (Movimento Puro):
      * Aportes/faturas com competência de outro mês aparecem visualmente no dia,
        mas NÃO são subtraídos do saldo acumulado puro do mês nem derrubam o Teto Seguro.
      * Aportes do próprio mês antes da entrada sinalizam `eh_negativo_por_aporte=True`
        (informativo em roxo) sem disparar falso alarme vermelho (`eh_dia_negativo=False`).
    - No modo 'com_saldo':
      * Parte do saldo real consolidado das contas e reflete toda saída real de caixa.
    """
    from datetime import date as _date, timedelta as _td

    m_modo = (
        modo_saldo
        if modo_saldo in ("isolado", "com_saldo")
        else ("com_saldo" if abs(saldo_base_inicial) > 0.001 else "isolado")
    )
    eh_puro = (m_modo == "isolado")

    mapa_por_data: dict[str, dict] = {}
    for d_it in (dias_lista or []):
        dt_k = str(d_it.get("data") or "")[:10]
        if dt_k:
            mapa_por_data[dt_k] = d_it

    try:
        dt_ini_f = _date.fromisoformat(d_ini_str[:10])
        dt_fim_f = _date.fromisoformat(d_fim_str[:10])
        dt_grid_i = _date.fromisoformat(grid_ini_str[:10])
        dt_grid_f = _date.fromisoformat(grid_fim_str[:10])
    except Exception:
        return {}

    dt_start = min(dt_ini_f, dt_grid_i)
    dt_end = max(dt_fim_f, dt_grid_f)

    acumulados: dict[str, dict] = {}
    rec_acum = 0.0
    desp_cta_acum = 0.0
    desp_crt_acum = 0.0
    desp_cons_acum = 0.0
    inv_acum = 0.0
    desp_tot_acum = 0.0
    qtd_acum = 0

    cur = dt_start
    while cur <= dt_end:
        iso_c = cur.isoformat()
        info_c = mapa_por_data.get(iso_c) or {}
        r_d, sc_d, sr_d, desp_cons_d, inv_d, inv_outra_d, desp_outra_d, q_d = _extrair_metricas_dia_calendario(
            info_c, dt_ini_f, dt_fim_f
        )

        if eh_puro:
            desp_cons_ef = max(0.0, round(desp_cons_d - desp_outra_d, 2))
            inv_ef = max(0.0, round(inv_d - inv_outra_d, 2))
            st_ef = round(desp_cons_ef + inv_ef, 2)
            desp_cta_ef = max(0.0, round(sc_d - inv_outra_d - desp_outra_d, 2))
        else:
            desp_cons_ef = desp_cons_d
            inv_ef = inv_d
            st_ef = round(desp_cons_d + inv_d, 2)
            desp_cta_ef = sc_d

        if dt_ini_f <= cur <= dt_fim_f:
            rec_acum += r_d
            desp_cta_acum += desp_cta_ef
            desp_crt_acum += sr_d
            desp_cons_acum += desp_cons_ef
            inv_acum += inv_ef
            desp_tot_acum += st_ef
            qtd_acum += q_d

            saldo_acum_calc = round(saldo_base_inicial + rec_acum - desp_tot_acum, 2)
            saldo_oper_calc = round(saldo_base_inicial + rec_acum - desp_cons_acum, 2)
            neg_por_aporte = bool(eh_puro and saldo_acum_calc < -0.005 and saldo_oper_calc >= -0.005)
            eh_neg_real = bool(saldo_acum_calc < -0.005 and not neg_por_aporte)

            acum_item = {
                "data_inicio_filtro": d_ini_str[:10],
                "data_ate": iso_c,
                "no_periodo_filtro": True,
                "dias_corridos": (cur - dt_ini_f).days + 1,
                "receitas_acum": round(rec_acum, 2),
                "despesas_conta_acum": round(desp_cta_acum, 2),
                "despesas_cartao_acum": round(desp_crt_acum, 2),
                "despesas_consumo_acum": round(desp_cons_acum, 2),
                "investimentos_acum": round(inv_acum, 2),
                "despesas_total_acum": round(desp_tot_acum, 2),
                "saldo_operacional_acum": saldo_oper_calc,
                "saldo_acum": saldo_acum_calc,
                "saldo_base_inicial": round(saldo_base_inicial, 2),
                "modo_saldo": m_modo,
                "eh_negativo_por_aporte": neg_por_aporte,
                "eh_dia_negativo": eh_neg_real,
                "despesa_efetiva_dia": st_ef,
                "qtd_lancamentos_acum": qtd_acum,
            }
        elif cur < dt_ini_f:
            acum_item = {
                "data_inicio_filtro": d_ini_str[:10],
                "data_ate": iso_c,
                "no_periodo_filtro": False,
                "dias_corridos": 0,
                "receitas_acum": round(r_d, 2),
                "despesas_conta_acum": round(sc_d, 2),
                "despesas_cartao_acum": round(sr_d, 2),
                "despesas_consumo_acum": round(desp_cons_d, 2),
                "investimentos_acum": round(inv_d, 2),
                "despesas_total_acum": round(desp_cons_d + inv_d, 2),
                "saldo_operacional_acum": round(r_d - desp_cons_d, 2),
                "saldo_acum": round(r_d - (desp_cons_d + inv_d), 2),
                "eh_negativo_por_aporte": False,
                "eh_dia_negativo": False,
                "despesa_efetiva_dia": st_ef,
                "qtd_lancamentos_acum": q_d,
            }
        else:
            saldo_acum_calc = round(saldo_base_inicial + rec_acum - desp_tot_acum, 2)
            saldo_oper_calc = round(saldo_base_inicial + rec_acum - desp_cons_acum, 2)
            neg_por_aporte = bool(eh_puro and saldo_acum_calc < -0.005 and saldo_oper_calc >= -0.005)
            eh_neg_real = bool(saldo_acum_calc < -0.005 and not neg_por_aporte)

            acum_item = {
                "data_inicio_filtro": d_ini_str[:10],
                "data_ate": iso_c,
                "no_periodo_filtro": False,
                "dias_corridos": (dt_fim_f - dt_ini_f).days + 1,
                "receitas_acum": round(rec_acum, 2),
                "despesas_conta_acum": round(desp_cta_acum, 2),
                "despesas_cartao_acum": round(desp_crt_acum, 2),
                "despesas_consumo_acum": round(desp_cons_acum, 2),
                "investimentos_acum": round(inv_acum, 2),
                "despesas_total_acum": round(desp_tot_acum, 2),
                "saldo_operacional_acum": saldo_oper_calc,
                "saldo_acum": saldo_acum_calc,
                "saldo_base_inicial": round(saldo_base_inicial, 2),
                "modo_saldo": m_modo,
                "eh_negativo_por_aporte": neg_por_aporte,
                "eh_dia_negativo": eh_neg_real,
                "despesa_efetiva_dia": st_ef,
                "qtd_lancamentos_acum": qtd_acum,
            }

        acumulados[iso_c] = acum_item
        if iso_c in mapa_por_data:
            mapa_por_data[iso_c]["acumulado"] = acum_item

        cur += _td(days=1)

    return acumulados











def calcular_protecao_fluxo_caixa(



    dias_lista: list[dict],



    acumulados_por_dia: dict[str, dict],



    d_ini_str: str,



    d_fim_str: str,



    data_ref_str: str | None = None,



    pct_investimento: float | None = None,



    travar_pelo_pior_dia: bool = True,



) -> dict:



    """



    Calcula em O(N) a Inteligência de Proteção de Fluxo de Caixa (Contra a "Sobra Falsa"):



    - Teto Seguro de Gasto (Baseado no Pior Dia / Gargalo entre a data de referência e o fim do período).



    - Sobra Falsa Travada (Receitas que só entram depois do gargalo e não podem ser gastas antes).



    - Janelas de Sobrevivência entre entradas de receita (dias de pagamento).



    - Anota em cada dia de `dias_lista` e `acumulados_por_dia`:



      `teto_seguro_apos_dia`, `menor_saldo_apos_dia`, `data_gargalo_apos_dia`,



      `eh_gargalo_principal`, `eh_gargalo_janela`, `eh_dia_negativo`.



    """



    from datetime import date as _date, timedelta as _td
    from core.potes import calcular_teto_seguro_gastavel

    # Se pct_investimento nao foi passado, busca da configuracao do mes/ano no banco
    if pct_investimento is None:
        try:
            m_cal = int(d_ini_str[5:7]) if d_ini_str and len(d_ini_str) >= 7 else None
            a_cal = int(d_ini_str[:4]) if d_ini_str and len(d_ini_str) >= 4 else None
            cfg_cl = obter_config_caixa_livre_mes(m_cal, a_cal)
            pct_investimento = float(cfg_cl.get("pct_investimento", 50.0))
        except Exception:
            pct_investimento = 50.0







    vazio_prot = {



        "sobra_projetada": 0.0,



        "menor_saldo_futuro": 0.0,



        "data_gargalo": None,



        "data_inicio_gargalo": None,



        "teto_seguro_gasto": 0.0,



        "sobra_falsa_travada": 0.0,



        "tem_armadilha_fluxo": False,



        "fica_negativo_no_meio": False,



        "proxima_entrada_data": None,



        "proxima_entrada_valor": 0.0,



        "teto_ate_proxima_entrada": 0.0,



        "data_referencia": d_ini_str[:10] if d_ini_str else "",



        "janelas_sobrevivencia": [],



        "dias_criticos": [],

        "sem_movimentos": True,

    }







    try:



        dt_ini = _date.fromisoformat(str(d_ini_str)[:10])



        dt_fim = _date.fromisoformat(str(d_fim_str)[:10])



        if dt_fim < dt_ini:



            dt_ini, dt_fim = dt_fim, dt_ini



    except Exception:



        return vazio_prot







    hoje = _date.today()



    if data_ref_str:



        try:



            dt_ref = _date.fromisoformat(str(data_ref_str)[:10])



        except Exception:



            dt_ref = hoje if (dt_ini <= hoje <= dt_fim) else dt_ini



    else:



        dt_ref = hoje if (dt_ini <= hoje <= dt_fim) else dt_ini







    if dt_ref < dt_ini or dt_ref > dt_fim:



        dt_ref = dt_ini







    mapa_dias: dict[str, dict] = {}



    for d_it in (dias_lista or []):



        dt_k = str(d_it.get("data") or "")[:10]



        if dt_k:



            mapa_dias[dt_k] = d_it



            d_it["eh_gargalo_principal"] = False



            d_it["eh_gargalo_janela"] = False



            d_it["eh_dia_negativo"] = False







    # Constrói série diária ordenada no intervalo [dt_ini, dt_fim]



    serie: list[dict] = []



    cur = dt_ini



    rec_tot = 0.0



    desp_tot = 0.0



    primeiro_mov_dt: _date | None = None







    while cur <= dt_fim:



        iso_c = cur.isoformat()



        d_info = mapa_dias.get(iso_c) or {}



        ac_info = (acumulados_por_dia or {}).get(iso_c) or {}







        r_d = float(d_info.get("total_receitas", 0) or 0)



        sc_d = float(d_info.get("despesas_conta", 0) or 0)



        sr_d = float(d_info.get("despesas_cartao", 0) or 0)



        s_d = float(d_info.get("total_despesas", sc_d + sr_d) or 0)







        rec_tot += r_d



        desp_tot += s_d



        saldo_c = float(ac_info.get("saldo_acum", round(rec_tot - desp_tot, 2)))







        s_d_ef = float(ac_info.get("despesa_efetiva_dia", s_d) or 0)
        if (r_d > 0.005 or s_d_ef > 0.005) and primeiro_mov_dt is None:
            primeiro_mov_dt = cur







        serie.append({



            "date": cur,



            "iso": iso_c,



            "receita": round(r_d, 2),



            "despesa": round(s_d, 2),



            "saldo_acum": round(saldo_c, 2),



        })



        cur += _td(days=1)







    if not serie:



        return vazio_prot







    sobra_projetada = round(serie[-1]["saldo_acum"], 2)







    # Passo reverso O(N): para cada dia d, encontra o menor saldo acumulado em [d, dt_fim].



    # Em caso de empate de saldo mínimo (vale plano entre uma saída e a próxima receita),



    # prioriza o último dia do vale imediatamente anterior a uma entrada (ex: dia 29 antes do dia 30).



    n_dias = len(serie)



    min_val_running = float("inf")



    min_iso_running = serie[-1]["iso"]







    for idx in range(n_dias - 1, -1, -1):



        item = serie[idx]



        s_val = item["saldo_acum"]



        prox_tem_rec = (idx + 1 < n_dias and serie[idx + 1]["receita"] > 0.005)







        if s_val < min_val_running - 0.005:



            min_val_running = s_val



            min_iso_running = item["iso"]



        elif abs(s_val - min_val_running) <= 0.005:



            if prox_tem_rec:



                min_iso_running = item["iso"]







        menor_apos = round(min_val_running, 2)
        res_teto_d = calcular_teto_seguro_gastavel(
            sobra_projetada=sobra_projetada,
            menor_saldo_futuro=menor_apos,
            pct_investimento=pct_investimento,
            travar_pelo_pior_dia=travar_pelo_pior_dia,
        )
        teto_apos = res_teto_d["teto_seguro_gasto"]



        item["menor_saldo_apos_dia"] = menor_apos



        item["teto_seguro_apos_dia"] = teto_apos



        item["data_gargalo_apos_dia"] = min_iso_running







        iso_k = item["iso"]
        ac_k = (acumulados_por_dia or {}).get(iso_k) or {}
        neg_aporte_k = bool(ac_k.get("eh_negativo_por_aporte", False))
        eh_neg_k = bool(s_val < -0.005 and not neg_aporte_k)

        if iso_k in (acumulados_por_dia or {}):
            acumulados_por_dia[iso_k]["menor_saldo_apos_dia"] = menor_apos
            acumulados_por_dia[iso_k]["teto_seguro_apos_dia"] = teto_apos
            acumulados_por_dia[iso_k]["data_gargalo_apos_dia"] = min_iso_running
            acumulados_por_dia[iso_k]["eh_negativo_por_aporte"] = neg_aporte_k
            acumulados_por_dia[iso_k]["eh_dia_negativo"] = eh_neg_k

        if iso_k in mapa_dias:
            mapa_dias[iso_k]["menor_saldo_apos_dia"] = menor_apos
            mapa_dias[iso_k]["teto_seguro_apos_dia"] = teto_apos
            mapa_dias[iso_k]["data_gargalo_apos_dia"] = min_iso_running
            mapa_dias[iso_k]["eh_negativo_por_aporte"] = neg_aporte_k
            mapa_dias[iso_k]["eh_dia_negativo"] = eh_neg_k







    # Determina o início efetivo da análise de gargalo para evitar falso zero



    # em dias vazios no início do mês antes do primeiro lançamento existir.



    if primeiro_mov_dt is None:



        return {



            **vazio_prot,



            "sobra_projetada": sobra_projetada,



            "data_referencia": dt_ref.isoformat(),



        }







    dt_inicio_analise = max(dt_ref, primeiro_mov_dt)



    serie_analise = [x for x in serie if x["date"] >= dt_inicio_analise]



    if not serie_analise:



        serie_analise = serie







    # Menor saldo futuro no intervalo [dt_inicio_analise, dt_fim]



    menor_saldo_futuro = min(x["saldo_acum"] for x in serie_analise)



    menor_saldo_futuro = round(menor_saldo_futuro, 2)







    # Identifica o primeiro dia em que atinge esse piso e a véspera da recuperação (gargalo principal)



    candidatos_min = [



        i for i, x in enumerate(serie_analise)



        if abs(x["saldo_acum"] - menor_saldo_futuro) <= 0.005



    ]



    data_inicio_gargalo = serie_analise[candidatos_min[0]]["iso"] if candidatos_min else serie_analise[0]["iso"]



    data_gargalo = data_inicio_gargalo







    for idx_c in candidatos_min:



        # Se o dia seguinte tem entrada de receita, este candidato é o ápice da pressão (ex: dia 29 antes do dia 30)



        if idx_c + 1 < len(serie_analise) and serie_analise[idx_c + 1]["receita"] > 0.005:



            data_gargalo = serie_analise[idx_c]["iso"]



            break



    else:



        if candidatos_min:



            # Se nenhum tem receita imediatamente no dia seguinte, pega o primeiro dia em que houve saída para chegar ao vale



            escolhido = serie_analise[candidatos_min[0]]["iso"]



            for idx_c in candidatos_min:



                if serie_analise[idx_c]["despesa"] > 0.005:



                    escolhido = serie_analise[idx_c]["iso"]



            data_gargalo = escolhido







    res_total = calcular_teto_seguro_gastavel(
        sobra_projetada=sobra_projetada,
        menor_saldo_futuro=menor_saldo_futuro,
        pct_investimento=pct_investimento,
        travar_pelo_pior_dia=travar_pelo_pior_dia,
    )
    teto_seguro_gasto = res_total["teto_seguro_gasto"]
    sobra_falsa_travada = res_total["sobra_falsa_travada"]
    fica_negativo_no_meio = res_total["fica_negativo_no_meio"]
    tem_armadilha_fluxo = res_total["tem_armadilha_fluxo"]







    # Próxima entrada de receita após dt_ref (ou após dt_inicio_analise)



    proxima_entrada_data: str | None = None



    proxima_entrada_valor: float = 0.0



    for x in serie:



        if x["date"] > dt_ref and x["receita"] > 0.005:



            proxima_entrada_data = x["iso"]



            proxima_entrada_valor = x["receita"]



            break







    if proxima_entrada_data:



        ate_prox = [



            x["saldo_acum"] for x in serie



            if dt_inicio_analise <= x["date"] < _date.fromisoformat(proxima_entrada_data)



        ]



        if ate_prox:



            teto_ate_proxima_entrada = round(max(0.0, min(ate_prox)), 2)



        else:



            teto_ate_proxima_entrada = teto_seguro_gasto



    else:



        teto_ate_proxima_entrada = teto_seguro_gasto







    # Construção das Janelas de Sobrevivência entre entradas de receita



    indices_entradas = [i for i, x in enumerate(serie) if x["receita"] > 0.005]



    pontos_corte: list[int] = []



    idx_primeiro_mov = next((i for i, x in enumerate(serie) if x["date"] >= primeiro_mov_dt), 0)



    if not indices_entradas or indices_entradas[0] > idx_primeiro_mov:



        pontos_corte.append(idx_primeiro_mov)



    for ie in indices_entradas:



        if ie not in pontos_corte:



            pontos_corte.append(ie)







    janelas_sobrevivencia: list[dict] = []



    for w_idx, start_i in enumerate(pontos_corte):



        end_i = (pontos_corte[w_idx + 1] - 1) if (w_idx + 1 < len(pontos_corte)) else (len(serie) - 1)



        if end_i < start_i:



            end_i = start_i



        fatia = serie[start_i : end_i + 1]



        if not fatia:



            continue







        rec_ini = round(fatia[0]["receita"], 2)



        desp_jan = round(sum(f["despesa"] for f in fatia), 2)



        menor_jan = round(min(f["saldo_acum"] for f in fatia), 2)







        # Escolhe a data do gargalo da janela (preferindo o último dia da janela se empatado antes da próxima receita)



        cands_j = [f for f in fatia if abs(f["saldo_acum"] - menor_jan) <= 0.005]



        dt_garg_jan = cands_j[-1]["iso"] if cands_j else fatia[-1]["iso"]







        prox_dt_w = serie[end_i + 1]["iso"] if (end_i + 1 < len(serie)) else None



        prox_val_w = round(serie[end_i + 1]["receita"], 2) if (end_i + 1 < len(serie)) else 0.0



        teto_livre_jan = round(max(0.0, menor_jan), 2)



        eh_atual = bool(fatia[0]["date"] <= dt_ref <= fatia[-1]["date"])







        if menor_jan < -0.005:



            st_jan = "critico"



        elif menor_jan < sobra_projetada - 0.005 or (rec_ini > 0 and menor_jan < rec_ini * 0.25):



            st_jan = "atencao"



        else:



            st_jan = "seguro"







        janelas_sobrevivencia.append({



            "indice": w_idx + 1,



            "data_inicio": fatia[0]["iso"],



            "data_fim": fatia[-1]["iso"],



            "dias_janela": len(fatia),



            "receita_inicio": rec_ini,



            "despesas_janela": desp_jan,



            "menor_saldo_janela": menor_jan,



            "data_gargalo_janela": dt_garg_jan,



            "proxima_entrada_data": prox_dt_w,



            "proxima_entrada_valor": prox_val_w,



            "teto_livre_janela": teto_livre_jan,



            "eh_janela_atual": eh_atual,



            "eh_gargalo_do_mes": bool(abs(menor_jan - menor_saldo_futuro) <= 0.005),



            "status": st_jan,



        })







        # Marca gargalo de janela nos mapas diários



        if dt_garg_jan in mapa_dias and (desp_jan > 0.005 or menor_jan < sobra_projetada - 0.005):



            mapa_dias[dt_garg_jan]["eh_gargalo_janela"] = True



        if dt_garg_jan in (acumulados_por_dia or {}) and (desp_jan > 0.005 or menor_jan < sobra_projetada - 0.005):



            acumulados_por_dia[dt_garg_jan]["eh_gargalo_janela"] = True







    # Marca o gargalo principal do período



    if data_gargalo:



        if data_gargalo in mapa_dias:



            mapa_dias[data_gargalo]["eh_gargalo_principal"] = True



        if data_gargalo in (acumulados_por_dia or {}):



            acumulados_por_dia[data_gargalo]["eh_gargalo_principal"] = True



        # Garante que se o dia do gargalo não tinha lançamento próprio (ex: dia 29 véspera do dia 30),



        # ele também exista ou seja referenciado em dias_criticos



    if data_inicio_gargalo and data_inicio_gargalo != data_gargalo:



        if data_inicio_gargalo in mapa_dias:



            mapa_dias[data_inicio_gargalo]["eh_gargalo_janela"] = True



        if data_inicio_gargalo in (acumulados_por_dia or {}):



            acumulados_por_dia[data_inicio_gargalo]["eh_gargalo_janela"] = True







    dias_criticos = [



        {



            "data": x["iso"],



            "saldo_acum": x["saldo_acum"],



            "despesa_dia": x["despesa"],



            "receita_dia": x["receita"],



            "eh_negativo": bool(x["saldo_acum"] < -0.005),



            "eh_gargalo_principal": bool(x["iso"] == data_gargalo or x["iso"] == data_inicio_gargalo),



        }



        for x in serie_analise



        if x["saldo_acum"] < -0.005 or x["iso"] in (data_gargalo, data_inicio_gargalo)



    ]







    return {



        "sobra_projetada": sobra_projetada,



        "menor_saldo_futuro": menor_saldo_futuro,



        "data_gargalo": data_gargalo,



        "data_inicio_gargalo": data_inicio_gargalo,



        "teto_seguro_gasto": teto_seguro_gasto,
        "pct_investimento": pct_investimento,
        "pct_gastavel": res_total["pct_gastavel"],
        "valor_investir": res_total["valor_investir"],
        "valor_gastavel": res_total["valor_gastavel"],
        "rotulo_teto": res_total["rotulo"],
        "subtexto_teto": res_total["subtexto"],
        "sobra_falsa_travada": sobra_falsa_travada,



        "tem_armadilha_fluxo": tem_armadilha_fluxo,



        "fica_negativo_no_meio": fica_negativo_no_meio,



        "proxima_entrada_data": proxima_entrada_data,



        "proxima_entrada_valor": proxima_entrada_valor,



        "teto_ate_proxima_entrada": teto_ate_proxima_entrada,



        "data_referencia": dt_ref.isoformat(),



        "janelas_sobrevivencia": janelas_sobrevivencia,



        "dias_criticos": dias_criticos,

        "sem_movimentos": False,

    }











def _aplicar_filtro_periodo_ao_calendario(



    dados: dict,



    d_ini_str: str,



    d_fim_str: str,



    saldo_base_inicial: float = 0.0,



) -> dict:



    """



    Sincroniza o pacote do Calendário Financeiro com o intervalo global [d_ini_str, d_fim_str].



    Marca cada dia com 'no_periodo_filtro', calcula o mapa O(1) de saldos acumulativos



    ('acumulados_por_dia') e recalcula KPIs e categorias da rosca estritamente dentro do intervalo filtrado.



    """



    ini_mes = str(dados.get("inicio_mes") or d_ini_str)[:10]



    fim_mes = str(dados.get("fim_mes") or d_fim_str)[:10]



    eh_parcial = (d_ini_str != ini_mes or d_fim_str != fim_mes)



    eh_multi_mes = (d_ini_str[:7] != d_fim_str[:7])







    dados["filtro_inicio"] = d_ini_str



    dados["filtro_fim"] = d_fim_str



    dados["eh_periodo_parcial"] = eh_parcial



    dados["eh_multi_mes"] = eh_multi_mes







    dias_lista = dados.get("dias") or []



    for d_item in dias_lista:



        dt_k = str(d_item.get("data") or "")[:10]



        d_item["no_periodo_filtro"] = bool(dt_k and (d_ini_str <= dt_k <= d_fim_str))







    grid_ini_s = str(dados.get("grid_inicio") or d_ini_str)[:10]



    grid_fim_s = str(dados.get("grid_fim") or d_fim_str)[:10]



    s_contas = float(dados.get("saldo_contas_consolidado") or 0.0)



    m_modo_init = "com_saldo" if abs(saldo_base_inicial) > 0.001 else "isolado"
    s_base_efetivo = (
        _calcular_saldo_abertura_com_saldo(dias_lista, d_ini_str, d_fim_str, saldo_base_inicial)
        if m_modo_init == "com_saldo"
        else 0.0
    )
    dados["saldo_base_inicial"] = round(s_base_efetivo, 2)
    dados["saldo_abertura_mes"] = round(s_base_efetivo, 2)
    dados["modo_saldo"] = m_modo_init

    dados["acumulados_por_dia"] = _calcular_acumulados_calendario(
        dias_lista,
        d_ini_str,
        d_fim_str,
        grid_ini_s,
        grid_fim_s,
        saldo_base_inicial=s_base_efetivo,
        modo_saldo=m_modo_init,
    )



    dados["protecao_fluxo"] = calcular_protecao_fluxo_caixa(



        dias_lista, dados["acumulados_por_dia"], d_ini_str, d_fim_str



    )







    if not eh_parcial:



        return dados







    rec_p = 0.0



    desp_p = 0.0



    desp_cta_p = 0.0



    desp_crt_p = 0.0



    dias_s_set = set()



    dias_e_set = set()



    qtd_p = 0



    maior_s = 0.0



    desp_cat_map: dict[str, dict] = {}



    rec_cat_map: dict[str, dict] = {}







    for d_item in dias_lista:



        if not d_item.get("no_periodo_filtro"):



            continue



        dt_k = str(d_item.get("data") or "")[:10]



        r_d = float(d_item.get("total_receitas", 0) or 0)



        s_d = float(d_item.get("total_despesas", 0) or 0)



        sc_d = float(d_item.get("despesas_conta", 0) or 0)



        sr_d = float(d_item.get("despesas_cartao", 0) or 0)



        q_d = int(d_item.get("qtd_lancamentos", 0) or 0)







        rec_p += r_d



        desp_p += s_d



        desp_cta_p += sc_d



        desp_crt_p += sr_d



        qtd_p += q_d



        if r_d > 0:



            dias_e_set.add(dt_k)



        if s_d > 0:



            dias_s_set.add(dt_k)



            if s_d > maior_s:



                maior_s = s_d







        for l_it in (d_item.get("lancamentos") or []):



            tp_l = str(l_it.get("tipo") or "Despesa")



            val_l = float(l_it.get("valor", 0) or 0)



            cat_id_l = l_it.get("categoria_id")



            cat_nm_l = l_it.get("categoria_nome") or "Sem Categoria"



            cat_cor_l = l_it.get("categoria_cor") or "#64748B"



            ch_c = str(cat_id_l or cat_nm_l)



            if tp_l == "Receita":



                if ch_c not in rec_cat_map:



                    rec_cat_map[ch_c] = {"categoria_id": cat_id_l, "categoria": cat_nm_l, "cor": cat_cor_l, "total": 0.0, "qtd": 0}



                rec_cat_map[ch_c]["total"] += val_l



                rec_cat_map[ch_c]["qtd"] += 1



            elif tp_l == "Despesa":



                if ch_c not in desp_cat_map:



                    desp_cat_map[ch_c] = {"categoria_id": cat_id_l, "categoria": cat_nm_l, "cor": cat_cor_l, "total": 0.0, "qtd": 0}



                desp_cat_map[ch_c]["total"] += val_l



                desp_cat_map[ch_c]["qtd"] += 1







    desp_cats = sorted(desp_cat_map.values(), key=lambda x: x["total"], reverse=True)



    for dc in desp_cats:



        dc["percentual"] = round((dc["total"] / desp_p * 100.0), 1) if desp_p > 0 else 0.0



    rec_cats = sorted(rec_cat_map.values(), key=lambda x: x["total"], reverse=True)



    for rc in rec_cats:



        rc["percentual"] = round((rc["total"] / rec_p * 100.0), 1) if rec_p > 0 else 0.0







    dados["kpis"] = {



        "receitas_mes": rec_p,



        "despesas_mes": desp_p,



        "resultado_mes": rec_p - desp_p,



        "despesas_conta_mes": desp_cta_p,



        "despesas_cartao_mes": desp_crt_p,



        "dias_com_saida": len(dias_s_set),



        "dias_com_entrada": len(dias_e_set),



        "qtd_lancamentos_mes": qtd_p,



        "maior_saida_dia": maior_s,



    }



    dados["despesas_por_categoria"] = desp_cats



    dados["receitas_por_categoria"] = rec_cats



    return dados











def obter_calendario_financeiro_mes(



    mes: int,



    ano: int,



    data_inicio: str | None = None,



    data_fim: str | None = None,



    saldo_base_inicial: float = 0.0,



) -> dict:



    """



    Chama a RPC 'get_calendario_financeiro_mes' (com fallback em Python) e aplica:



    - Regra de Cartão de Crédito: despesas em cartão aparecem exclusivamente na data de vencimento da fatura.



    - Suporte a Multi-Meses: expande a grade quando o filtro cruza meses.



    - Acumulado Contínuo (Running Sum): pré-calcula o saldo acumulado de data_inicio até cada dia.



    """



    import calendar as _cal



    from datetime import date as _date, timedelta as _td







    m = max(1, min(12, int(mes)))



    a = int(ano)



    inicio_mes = _date(a, m, 1)



    ult_dia = _cal.monthrange(a, m)[1]



    fim_mes = _date(a, m, ult_dia)



    d_ini_str = str(data_inicio)[:10] if data_inicio else inicio_mes.isoformat()



    d_fim_str = str(data_fim)[:10] if data_fim else fim_mes.isoformat()







    try:



        dt_ini_obj = _date.fromisoformat(d_ini_str)



        dt_fim_obj = _date.fromisoformat(d_fim_str)



        if dt_fim_obj < dt_ini_obj:



            dt_ini_obj, dt_fim_obj = dt_fim_obj, dt_ini_obj



            d_ini_str, d_fim_str = dt_ini_obj.isoformat(), dt_fim_obj.isoformat()



    except Exception:



        dt_ini_obj, dt_fim_obj = inicio_mes, fim_mes







    eh_multi_mes = (dt_ini_obj.month != dt_fim_obj.month or dt_ini_obj.year != dt_fim_obj.year)



    base_ini = dt_ini_obj if eh_multi_mes else min(inicio_mes, dt_ini_obj)



    base_fim = dt_fim_obj if eh_multi_mes else max(fim_mes, dt_fim_obj)







    # Domingo = 0 na grade visual (em Python weekday(): Seg=0..Dom=6 -> offset = (weekday + 1) % 7)



    offset_dom = (base_ini.weekday() + 1) % 7



    grid_inicio = base_ini - _td(days=offset_dom)



    offset_sab = 6 - ((base_fim.weekday() + 1) % 7)



    fim_sab = base_fim + _td(days=offset_sab)



    grid_fim = fim_sab if eh_multi_mes else max(grid_inicio + _td(days=41), fim_sab)







    try:



        s_consolidado = float(obter_saldo_consolidado_contas())



    except Exception:



        s_consolidado = 0.0







    vazio = {



        "mes": m,



        "ano": a,



        "inicio_mes": inicio_mes.isoformat(),



        "fim_mes": fim_mes.isoformat(),



        "filtro_inicio": d_ini_str,



        "filtro_fim": d_fim_str,



        "eh_periodo_parcial": (d_ini_str != inicio_mes.isoformat() or d_fim_str != fim_mes.isoformat()),



        "eh_multi_mes": eh_multi_mes,



        "grid_inicio": grid_inicio.isoformat(),



        "grid_fim": grid_fim.isoformat(),



        "saldo_contas_consolidado": s_consolidado,



        "saldo_base_inicial": float(saldo_base_inicial),



        "modo_saldo": "com_saldo" if abs(saldo_base_inicial) > 0.001 else "isolado",



        "kpis": {



            "receitas_mes": 0.0,



            "despesas_mes": 0.0,



            "resultado_mes": 0.0,



            "despesas_conta_mes": 0.0,



            "despesas_cartao_mes": 0.0,



            "dias_com_saida": 0,



            "dias_com_entrada": 0,



            "qtd_lancamentos_mes": 0,



            "maior_saida_dia": 0.0,



        },



        "dias": [],



        "acumulados_por_dia": {},



        "cartoes_faturas": [],



        "despesas_por_categoria": [],



        "receitas_por_categoria": [],



    }







    cal_cache_key = f"{_visao_cache_key()}|{m:02d}|{a:04d}|{d_ini_str}|{d_fim_str}|{round(float(saldo_base_inicial), 2)}"
    cached_cal = obter_cache("calendario", subchave=cal_cache_key)
    if isinstance(cached_cal, dict) and cached_cal.get("dias") is not None:
        import copy as _cp
        return _cp.deepcopy(cached_cal)

    try:
        resp = supabase.rpc(
            "get_calendario_financeiro_mes",
            {
                "p_mes": m,
                "p_ano": a,
                "p_data_inicio": d_ini_str,
                "p_data_fim": d_fim_str,
            },
        ).execute()
        if isinstance(resp.data, dict) and "dias" in resp.data:
            dados = {**vazio, **resp.data}
            if isinstance(resp.data.get("kpis"), dict):
                dados["kpis"] = {**vazio["kpis"], **resp.data["kpis"]}
            res_cal = _aplicar_filtro_periodo_ao_calendario(
                dados, d_ini_str, d_fim_str, saldo_base_inicial=saldo_base_inicial
            )
            import copy as _cp
            salvar_cache("calendario", _cp.deepcopy(res_cal), subchave=cal_cache_key, ttl=TTL_DADOS_VOLATEIS)
            return res_cal
    except Exception as ex_cal_rpc1:
        print(f"[SupabaseClient] Aviso get_calendario_financeiro_mes (periodo): {_sec.sanitizar_mensagem_log(ex_cal_rpc1)}")
        # Só tenta a sobrecarga legada (p_mes, p_ano) se o período NÃO cruzar meses (evita round-trip descartado)
        if not eh_multi_mes:
            try:
                resp2 = supabase.rpc("get_calendario_financeiro_mes", {"p_mes": m, "p_ano": a}).execute()
                if isinstance(resp2.data, dict) and "dias" in resp2.data:
                    dados = {**vazio, **resp2.data}
                    if isinstance(resp2.data.get("kpis"), dict):
                        dados["kpis"] = {**vazio["kpis"], **resp2.data["kpis"]}
                    res_cal = _aplicar_filtro_periodo_ao_calendario(
                        dados, d_ini_str, d_fim_str, saldo_base_inicial=saldo_base_inicial
                    )
                    import copy as _cp
                    salvar_cache("calendario", _cp.deepcopy(res_cal), subchave=cal_cache_key, ttl=TTL_DADOS_VOLATEIS)
                    return res_cal
            except Exception as ex_cal_rpc2:
                print(f"[SupabaseClient] Aviso get_calendario_financeiro_mes (mes/ano): {_sec.sanitizar_mensagem_log(ex_cal_rpc2)}")







    # Fallback em Python respeitando a regra de vencimento de fatura de cartão de crédito



    try:



        # Busca janela ampliada (60 dias antes de grid_inicio) para capturar compras de cartão



        # cuja fatura vence dentro da grade atual



        busca_ini = (grid_inicio - _td(days=65)).isoformat()



        busca_fim = (grid_fim + _td(days=5)).isoformat()



        lancs = listar_lancamentos(data_inicio=busca_ini, data_fim=busca_fim)







        # Mapa de faturas (id -> data efetiva no calendário: data_pagamento se paga, senão data_vencimento)
        faturas_map: dict[str, str] = {}
        faturas_venc_orig_map: dict[str, str] = {}
        faturas_dt_pag_map: dict[str, str] = {}
        cartoes_map: dict[str, dict] = {}
        try:
            resp_f = _aplicar_filtro_dono(supabase.table("faturas").select("id,cartao_id,mes,ano,data_vencimento,data_pagamento,valor_total,valor_pago,status")).execute()
            for rf in (resp_f.data or []):
                if rf.get("id"):
                    fid_str = str(rf["id"])
                    dv_orig = str(rf.get("data_vencimento") or "")[:10]
                    dp_real = str(rf.get("data_pagamento") or "")[:10]
                    st_rf = str(rf.get("status") or "").lower()
                    if dv_orig:
                        faturas_venc_orig_map[fid_str] = dv_orig
                    if dp_real:
                        faturas_dt_pag_map[fid_str] = dp_real
                    if st_rf == "paga" and dp_real:
                        faturas_map[fid_str] = dp_real
                    elif dv_orig:
                        faturas_map[fid_str] = dv_orig
        except Exception:
            pass



        try:



            for c_it in listar_cartoes():



                if c_it.get("id"):



                    cartoes_map[str(c_it["id"])] = c_it



        except Exception:



            pass







        dias_map: dict[str, dict] = {}



        desp_cat_map: dict[str, dict] = {}



        rec_cat_map: dict[str, dict] = {}



        rec_mes = 0.0



        desp_mes = 0.0



        desp_conta_mes = 0.0



        desp_cartao_mes = 0.0



        dias_saida_set = set()



        dias_entrada_set = set()



        qtd_mes = 0







        grid_ini_iso = grid_inicio.isoformat()



        grid_fim_iso = grid_fim.isoformat()







        for it in lancs:



            dt_compra_str = str(it.get("data") or "")[:10]



            if not dt_compra_str:



                continue







            tem_cartao = bool(it.get("cartao_id"))



            dt_efetiva_str = dt_compra_str



            if tem_cartao:



                fid = str(it.get("fatura_id") or "")



                if fid and fid in faturas_map:



                    dt_efetiva_str = faturas_map[fid]



                else:



                    cid = str(it.get("cartao_id") or "")



                    c_info = cartoes_map.get(cid) or (it.get("cartoes") or {})



                    dia_v = int(c_info.get("dia_vencimento") or 10)



                    dia_f = int(c_info.get("dia_fechamento") or 1)



                    try:



                        yc, mc, _ = [int(p) for p in dt_compra_str.split("-")]



                        if dia_v < dia_f:



                            mc = 1 if mc == 12 else mc + 1



                            yc = yc + 1 if mc == 1 else yc



                        ult_vc = _cal.monthrange(yc, mc)[1]



                        dt_efetiva_str = _date(yc, mc, min(dia_v, ult_vc)).isoformat()



                    except Exception:



                        dt_efetiva_str = dt_compra_str







            if not (grid_ini_iso <= dt_efetiva_str <= grid_fim_iso):



                continue







            try:



                y_i, m_i, d_i = [int(p) for p in dt_efetiva_str.split("-")]



            except Exception:



                continue



            no_mes = (y_i == a and m_i == m)



            no_periodo = (d_ini_str <= dt_efetiva_str <= d_fim_str)



            tp = str(it.get("tipo") or "Despesa")



            val = float(it.get("valor", 0) or 0)



            cat_obj = it.get("categorias") or {}



            sub_obj = it.get("subcategorias") or {}



            cta_obj = it.get("contas") or {}



            crt_obj = it.get("cartoes") or {}







            cat_nome = cat_obj.get("nome") or "Sem Categoria"



            cat_cor = cat_obj.get("cor") or "#64748B"



            cat_id = it.get("categoria_id")







            if dt_efetiva_str not in dias_map:



                dias_map[dt_efetiva_str] = {



                    "data": dt_efetiva_str,



                    "dia": d_i,



                    "mes": m_i,



                    "ano": y_i,



                    "no_mes_atual": no_mes,



                    "no_periodo_filtro": no_periodo,



                    "total_receitas": 0.0,



                    "total_despesas": 0.0,



                    "despesas_conta": 0.0,



                    "despesas_cartao": 0.0,



                    "qtd_lancamentos": 0,



                    "lancamentos": [],



                }



            bucket = dias_map[dt_efetiva_str]



            bucket["qtd_lancamentos"] += 1



            if tp == "Receita":



                bucket["total_receitas"] += val



            elif tp == "Despesa":



                bucket["total_despesas"] += val



                if tem_cartao:



                    bucket["despesas_cartao"] += val



                else:



                    bucket["despesas_conta"] += val







            bucket["lancamentos"].append({



                "id": it.get("id"),



                "data": dt_efetiva_str,



                "data_compra": dt_compra_str,



                "hora": it.get("hora"),



                "tipo": tp,



                "subtipo": it.get("subtipo"),



                "valor": val,



                "descricao": it.get("descricao"),



                "status": it.get("status"),



                "regra": it.get("regra"),



                "forma_movimentacao": it.get("forma_movimentacao"),



                "parcela_atual": it.get("parcela_atual"),



                "total_parcelas": it.get("total_parcelas"),



                "fatura": it.get("fatura"),



                "fatura_id": it.get("fatura_id"),



                "conta_id": it.get("conta_id"),



                "cartao_id": it.get("cartao_id"),



                "categoria_id": cat_id,



                "subcategoria_id": it.get("subcategoria_id"),



                "categoria_nome": cat_nome,



                "categoria_cor": cat_cor,



                "subcategoria_nome": sub_obj.get("nome"),



                "conta_nome": cta_obj.get("nome"),



                "cartao_nome": crt_obj.get("nome"),



                "cartao_cor": crt_obj.get("cor"),



                "caixinha_id": it.get("caixinha_id"),



                "caixinha_nome": (it.get("caixinhas_teto") or {}).get("nome") if isinstance(it.get("caixinhas_teto"), dict) else it.get("caixinha_nome"),



                "caixinha_cor": (it.get("caixinhas_teto") or {}).get("cor") if isinstance(it.get("caixinhas_teto"), dict) else it.get("caixinha_cor"),



                "caixinha_icone": (it.get("caixinhas_teto") or {}).get("icone") if isinstance(it.get("caixinhas_teto"), dict) else it.get("caixinha_icone"),



            })







            if no_periodo:



                qtd_mes += 1



                if tp == "Receita":



                    rec_mes += val



                    if val > 0:



                        dias_entrada_set.add(dt_efetiva_str)



                    ch_c = str(cat_id or cat_nome)



                    if ch_c not in rec_cat_map:



                        rec_cat_map[ch_c] = {"categoria_id": cat_id, "categoria": cat_nome, "cor": cat_cor, "total": 0.0, "qtd": 0}



                    rec_cat_map[ch_c]["total"] += val



                    rec_cat_map[ch_c]["qtd"] += 1



                elif tp == "Despesa":



                    desp_mes += val



                    if val > 0:



                        dias_saida_set.add(dt_efetiva_str)



                    if tem_cartao:



                        desp_cartao_mes += val



                    else:



                        desp_conta_mes += val



                    ch_c = str(cat_id or cat_nome)



                    if ch_c not in desp_cat_map:



                        desp_cat_map[ch_c] = {"categoria_id": cat_id, "categoria": cat_nome, "cor": cat_cor, "total": 0.0, "qtd": 0}



                    desp_cat_map[ch_c]["total"] += val



                    desp_cat_map[ch_c]["qtd"] += 1







        maior_saida = max(



            (d["total_despesas"] for d in dias_map.values() if d.get("no_periodo_filtro")),



            default=0.0,



        )



        desp_cats = sorted(desp_cat_map.values(), key=lambda x: x["total"], reverse=True)



        for dc in desp_cats:



            dc["percentual"] = round((dc["total"] / desp_mes * 100.0), 1) if desp_mes > 0 else 0.0



        rec_cats = sorted(rec_cat_map.values(), key=lambda x: x["total"], reverse=True)



        for rc in rec_cats:



            rc["percentual"] = round((rc["total"] / rec_mes * 100.0), 1) if rec_mes > 0 else 0.0







        vazio["kpis"] = {



            "receitas_mes": rec_mes,



            "despesas_mes": desp_mes,



            "resultado_mes": rec_mes - desp_mes,



            "despesas_conta_mes": desp_conta_mes,



            "despesas_cartao_mes": desp_cartao_mes,



            "dias_com_saida": len(dias_saida_set),



            "dias_com_entrada": len(dias_entrada_set),



            "qtd_lancamentos_mes": qtd_mes,



            "maior_saida_dia": maior_saida,



        }



        vazio["dias"] = sorted(dias_map.values(), key=lambda x: x["data"])



        vazio["despesas_por_categoria"] = desp_cats



        vazio["receitas_por_categoria"] = rec_cats



        return _aplicar_filtro_periodo_ao_calendario(vazio, d_ini_str, d_fim_str, saldo_base_inicial=saldo_base_inicial)



    except Exception as ex_cal_fb:
        print(f"[SupabaseClient] Erro no fallback do calendário ({d_ini_str}..{d_fim_str}): {_sec.sanitizar_mensagem_log(ex_cal_fb)}")
        vazio["_fallback_erro"] = _sec.sanitizar_mensagem_log(ex_cal_fb)

    return _aplicar_filtro_periodo_ao_calendario(vazio, d_ini_str, d_fim_str, saldo_base_inicial=saldo_base_inicial)











async def obter_calendario_financeiro_mes_async(



    mes: int,



    ano: int,



    data_inicio: str | None = None,



    data_fim: str | None = None,



) -> dict:



    return await asyncio.to_thread(obter_calendario_financeiro_mes, mes, ano, data_inicio, data_fim)











# =============================================================================



# COFRES DE INVESTIMENTO & PATRIMÔNIO ("Meu Cofre")



# =============================================================================







def garantir_cofres_padrao(user_id: str = None) -> None:



    """Garante a existência dos dois cofres padrão: Porquinho e Renda Fixa 102% CDI."""



    try:



        u = usuario_atual()
        uid_auth = str(u.id) if (u and getattr(u, "id", None)) else None
        if not uid_auth:
            if user_id:
                raise PermissionError("Acesso negado: sessão autenticada obrigatória.")
            return
        if user_id and str(user_id).strip() != uid_auth:
            raise PermissionError("Acesso negado: não é permitido inicializar cofres de outro usuário.")
        uid = uid_auth



        # Tenta via RPC



        try:



            supabase.rpc("fn_garantir_cofres_padrao", {"p_user_id": str(uid)}).execute()



            return



        except Exception:



            pass







        # Fallback direto via Python



        resp = supabase.table("cofres_investimento").select("id, tipo").eq("user_id", str(uid)).eq("ativo", True).execute()



        tipos_existentes = {r.get("tipo") for r in (resp.data or [])}







        if "reserva_emergencia" not in tipos_existentes:



            supabase.table("cofres_investimento").insert({



                "user_id": str(uid),



                "nome": "Porquinho (Reserva de Emergência)",



                "tipo": "reserva_emergencia",



                "cor": "#10B981",



                "icone": "savings",



                "meta_valor": 10000.00,



                "percentual_cdi": 100.00,



                "ordem": 1,



            }).execute()







        if "renda_fixa" not in tipos_existentes:



            supabase.table("cofres_investimento").insert({



                "user_id": str(uid),



                "nome": "Renda Fixa (102% CDI)",



                "tipo": "renda_fixa",



                "cor": "#00E676",



                "icone": "trending_up",



                "meta_valor": 50000.00,



                "percentual_cdi": 102.00,



                "ordem": 2,



            }).execute()







        # Config de CDI



        cfg_resp = supabase.table("cofres_config").select("user_id").eq("user_id", str(uid)).maybe_single().execute()



        if not (cfg_resp and cfg_resp.data):



            supabase.table("cofres_config").insert({



                "user_id": str(uid),



                "taxa_cdi_anual": 10.75,



            }).execute()



    except PermissionError:
        raise
    except Exception as ex:



        print(f"[AVISO] garantir_cofres_padrao: {_sec.sanitizar_mensagem_log(ex)}")











def listar_cofres_investimento(forcar_atualizacao: bool = False) -> list[dict]:



    """Retorna a lista de cofres ativos do usuário autenticado."""



    u = usuario_atual()



    if not u:



        return []



    uid = str(u.id)



    cache_k = f"cofres_investimento_{uid}"



    if not forcar_atualizacao:



        cached = obter_cache(cache_k)



        if cached is not None:



            return cached







    garantir_cofres_padrao(uid)



    try:



        resp = (



            supabase.table("cofres_investimento")



            .select("*")



            .eq("user_id", uid)



            .eq("ativo", True)



            .order("ordem")



            .execute()



        )



        itens = resp.data or []



        for it in itens:



            it["saldo_atual"] = float(it.get("saldo_atual", 0.0) or 0.0)



            it["total_aportado"] = float(it.get("total_aportado", 0.0) or 0.0)



            it["total_rendimentos"] = float(it.get("total_rendimentos", 0.0) or 0.0)



            it["total_resgatado"] = float(it.get("total_resgatado", 0.0) or 0.0)



            it["meta_valor"] = float(it.get("meta_valor", 0.0) or 0.0)



            it["percentual_cdi"] = float(it.get("percentual_cdi", 102.0) or 102.0)



        salvar_cache(cache_k, itens, ttl=60)



        return itens



    except Exception as ex:



        print(f"[ERRO] listar_cofres_investimento: {_sec.sanitizar_mensagem_log(ex)}")



        return []











def obter_cofre_por_id(cofre_id: str) -> dict | None:



    """Busca detalhes de um cofre por ID."""



    try:



        resp = _aplicar_filtro_dono(supabase.table("cofres_investimento").select("*").eq("id", str(cofre_id))).maybe_single().execute()



        if resp and resp.data:



            it = resp.data



            it["saldo_atual"] = float(it.get("saldo_atual", 0.0) or 0.0)



            it["total_aportado"] = float(it.get("total_aportado", 0.0) or 0.0)



            it["total_rendimentos"] = float(it.get("total_rendimentos", 0.0) or 0.0)



            it["total_resgatado"] = float(it.get("total_resgatado", 0.0) or 0.0)



            it["meta_valor"] = float(it.get("meta_valor", 0.0) or 0.0)



            it["percentual_cdi"] = float(it.get("percentual_cdi", 102.0) or 102.0)



            return it



    except Exception as ex:



        print(f"[ERRO] obter_cofre_por_id: {_sec.sanitizar_mensagem_log(ex)}")



    return None











def criar_cofre_investimento(dados: dict) -> dict:



    """Cria um novo cofre personalizado."""



    u = usuario_atual()



    if not u:



        raise ValueError("Usuário não autenticado.")



    uid = str(u.id)



    payload = {



        "user_id": uid,



        "nome": str(dados.get("nome", "Novo Cofre")).strip(),



        "tipo": dados.get("tipo", "renda_fixa"),



        "cor": dados.get("cor", "#00E676"),



        "icone": dados.get("icone", "savings"),



        "meta_valor": float(dados.get("meta_valor", 0.0) or 0.0),



        "percentual_cdi": float(dados.get("percentual_cdi", 102.0) or 102.0),



        "ordem": int(dados.get("ordem", 10)),



        "saldo_atual": 0.0,



        "total_aportado": 0.0,



        "total_rendimentos": 0.0,



        "total_resgatado": 0.0,



        "ativo": True,



    }



    resp = supabase.table("cofres_investimento").insert(payload).execute()



    invalidar_cache(f"cofres_investimento_{uid}")



    item = resp.data[0] if resp.data else payload



    return item











def atualizar_cofre_investimento(cofre_id: str, dados: dict) -> dict:



    """Atualiza dados do cofre (nome, meta, taxa, cor, icone)."""



    payload = {}



    if "nome" in dados:



        payload["nome"] = str(dados["nome"]).strip()



    if "meta_valor" in dados:



        payload["meta_valor"] = float(dados["meta_valor"] or 0.0)



    if "percentual_cdi" in dados:



        payload["percentual_cdi"] = float(dados["percentual_cdi"] or 102.0)



    if "cor" in dados:



        payload["cor"] = str(dados["cor"])



    if "icone" in dados:



        payload["icone"] = str(dados["icone"])



    if "ativo" in dados:



        payload["ativo"] = bool(dados["ativo"])







    resp = _aplicar_filtro_dono(supabase.table("cofres_investimento").update(_sanitizar_payload_update(payload)).eq("id", str(cofre_id))).execute()



    u = usuario_atual()



    if u:



        invalidar_cache(f"cofres_investimento_{u.id}")



    return resp.data[0] if resp.data else {}











def excluir_cofre_investimento(cofre_id: str) -> bool:



    """Desativa um cofre."""



    try:



        _aplicar_filtro_dono(supabase.table("cofres_investimento").update({"ativo": False}).eq("id", str(cofre_id))).execute()



        u = usuario_atual()



        if u:



            invalidar_cache(f"cofres_investimento_{u.id}")



        return True



    except Exception as ex:



        print(f"[ERRO] excluir_cofre_investimento: {_sec.sanitizar_mensagem_log(ex)}")



        return False











def registrar_aporte_cofre(
    cofre_id: str,
    valor: float,
    data: str = None,
    descricao: str = "",
    conta_origem_id: str = None,
    lancar_no_extrato: bool = False,
    pote_id: str = None,
    competencia_mes: str | None = None,
) -> dict:
    """Registra um aporte (saiu do bolso) no cofre, opcionalmente debitando a conta e consumindo um Pote Financeiro."""
    from datetime import date
    from core.potes import obter_pote_investimento

    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor do aporte")

    cofre = obter_cofre_por_id(cofre_id)
    if not cofre:
        raise ValueError("Cofre não encontrado.")

    u = usuario_atual()
    if not u:
        raise ValueError("Usuário não autenticado.")
    uid = str(u.id)

    saldo_ant = cofre["saldo_atual"]
    saldo_pos = round(saldo_ant + val, 2)
    tot_aport = round(cofre["total_aportado"] + val, 2)
    dt = (data.isoformat() if hasattr(data, "isoformat") else str(data)[:10]) if data else date.today().isoformat()
    comp_iso = None
    if competencia_mes:
        comp_iso = (
            competencia_mes.isoformat()[:10]
            if hasattr(competencia_mes, "isoformat")
            else str(competencia_mes)[:10]
        )

    lanc_id = None
    if lancar_no_extrato and conta_origem_id:
        try:
            # Resolve pote_id exclusivamente por posicao == 6 (nunca por nome fixo)
            pote_id_efetivo = str(pote_id) if pote_id else None
            if not pote_id_efetivo:
                try:
                    potes_disp = listar_potes() or []
                    if potes_disp:
                        p_inv = obter_pote_investimento(potes_disp) or potes_disp[0]
                        pote_id_efetivo = str(p_inv["id"])
                except Exception:
                    pass

            # Busca categoria "Investimento" para manter o lançamento 100% classificado
            cat_inv_id = None
            try:
                cats = listar_categorias() or []
                cat_inv = next((c for c in cats if "invest" in str(c.get("nome", "")).lower()), None)
                if cat_inv:
                    cat_inv_id = str(cat_inv["id"])
            except Exception:
                pass

            dados_lanc = {
                "tipo": "Despesa",
                "subtipo": "Investimento",
                "forma_movimentacao": "Débito",
                "valor": val,
                "data": dt,
                "competencia_mes": comp_iso,
                "conta_id": str(conta_origem_id),
                "descricao": descricao or f"Aporte: {cofre['nome']}",
                "regra": "Investimento",
                "status": "Pago",
            }
            if pote_id_efetivo:
                dados_lanc["pote_id"] = pote_id_efetivo
            if cat_inv_id:
                dados_lanc["categoria_id"] = cat_inv_id

            lanc = criar_lancamento(dados_lanc)
            if lanc and hasattr(lanc, "data") and lanc.data:
                lanc_id = lanc.data[0].get("id")
            elif isinstance(lanc, dict):
                lanc_id = lanc.get("id")
        except Exception as ex:
            print(f"[AVISO] Falha ao criar lançamento de débito do aporte: {_sec.sanitizar_mensagem_log(ex)}")

    mov_resp = supabase.table("cofres_movimentacoes").insert({
        "cofre_id": str(cofre_id),
        "user_id": uid,
        "tipo": "aporte",
        "valor": val,
        "saldo_anterior": saldo_ant,
        "saldo_posterior": saldo_pos,
        "descricao": descricao or "Aporte",
        "data": dt,
        "conta_origem_id": str(conta_origem_id) if conta_origem_id else None,
        "lancamento_id": lanc_id,
    }).execute()

    _aplicar_filtro_dono(
        supabase.table("cofres_investimento").update({
            "saldo_atual": saldo_pos,
            "total_aportado": tot_aport,
        }).eq("id", str(cofre_id))
    ).execute()

    invalidar_cache(f"cofres_investimento_{uid}")
    invalidar_cache("lancamentos")
    invalidar_cache("contas")
    invalidar_cache("potes")
    invalidar_cache("dashboard")
    return mov_resp.data[0] if mov_resp.data else {}


def registrar_resgate_cofre(
    cofre_id: str,
    valor: float,
    data: str = None,
    descricao: str = "",
    conta_destino_id: str = None,
    lancar_no_extrato: bool = False,
) -> dict:
    """Registra um resgate (voltou pro caixa) do cofre."""
    from datetime import date
    from core.constants import formatar_moeda

    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor do resgate")

    cofre = obter_cofre_por_id(cofre_id)
    if not cofre:
        raise ValueError("Cofre não encontrado.")

    saldo_ant = cofre["saldo_atual"]
    if val > (saldo_ant + 0.005):
        raise ValueError(f"Saldo insuficiente no cofre ({formatar_moeda(saldo_ant)}) para resgate de {formatar_moeda(val)}.")

    u = usuario_atual()
    if not u:
        raise ValueError("Usuário não autenticado.")
    uid = str(u.id)

    saldo_pos = round(max(0.0, saldo_ant - val), 2)
    tot_resg = round(cofre["total_resgatado"] + val, 2)
    dt = (data.isoformat() if hasattr(data, "isoformat") else str(data)[:10]) if data else date.today().isoformat()

    lanc_id = None
    if lancar_no_extrato and conta_destino_id:
        try:
            cat_inv_id = None
            try:
                cats = listar_categorias() or []
                cat_inv = next((c for c in cats if "invest" in str(c.get("nome", "")).lower()), None)
                if cat_inv:
                    cat_inv_id = str(cat_inv["id"])
            except Exception:
                pass

            dados_lanc = {
                "tipo": "Receita",
                "subtipo": "Entrada",
                "forma_movimentacao": "Pix",
                "valor": val,
                "data": dt,
                "conta_id": str(conta_destino_id),
                "descricao": descricao or f"Resgate: {cofre['nome']}",
                "status": "Pago",
            }
            if cat_inv_id:
                dados_lanc["categoria_id"] = cat_inv_id

            lanc = criar_lancamento(dados_lanc)
            if lanc and hasattr(lanc, "data") and lanc.data:
                lanc_id = lanc.data[0].get("id")
            elif isinstance(lanc, dict):
                lanc_id = lanc.get("id")
        except Exception as ex:
            print(f"[AVISO] Falha ao criar lançamento de receita do resgate: {_sec.sanitizar_mensagem_log(ex)}")

    mov_resp = supabase.table("cofres_movimentacoes").insert({
        "cofre_id": str(cofre_id),
        "user_id": uid,
        "tipo": "resgate",
        "valor": val,
        "saldo_anterior": saldo_ant,
        "saldo_posterior": saldo_pos,
        "descricao": descricao or "Resgate",
        "data": dt,
        "conta_origem_id": str(conta_destino_id) if conta_destino_id else None,
        "lancamento_id": lanc_id,
    }).execute()

    _aplicar_filtro_dono(
        supabase.table("cofres_investimento").update({
            "saldo_atual": saldo_pos,
            "total_resgatado": tot_resg,
        }).eq("id", str(cofre_id))
    ).execute()

    invalidar_cache(f"cofres_investimento_{uid}")
    invalidar_cache("lancamentos")
    invalidar_cache("contas")
    invalidar_cache("dashboard")
    return mov_resp.data[0] if mov_resp.data else {}


def registrar_rendimento_direto(



    cofre_id: str,



    valor: float,



    data: str = None,



    descricao: str = "",



) -> dict:



    """Opção A: Informa diretamente o valor que rendeu no dia ou mês (juros ganhos)."""



    from datetime import date



    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor do rendimento")







    cofre = obter_cofre_por_id(cofre_id)



    if not cofre:



        raise ValueError("Cofre não encontrado.")







    u = usuario_atual()



    if not u:



        raise ValueError("Usuário não autenticado.")



    uid = str(u.id)







    saldo_ant = cofre["saldo_atual"]



    saldo_pos = round(saldo_ant + val, 2)



    tot_rend = round(cofre["total_rendimentos"] + val, 2)



    dt = data or date.today().isoformat()







    mov_resp = supabase.table("cofres_movimentacoes").insert({



        "cofre_id": str(cofre_id),



        "user_id": uid,



        "tipo": "rendimento",



        "valor": val,



        "saldo_anterior": saldo_ant,



        "saldo_posterior": saldo_pos,



        "descricao": descricao or "Rendimento Direto",



        "data": dt,



    }).execute()







    _aplicar_filtro_dono(
        supabase.table("cofres_investimento").update({
            "saldo_atual": saldo_pos,
            "total_rendimentos": tot_rend,
        }).eq("id", str(cofre_id))
    ).execute()







    invalidar_cache(f"cofres_investimento_{uid}")



    return mov_resp.data[0] if mov_resp.data else {}











def registrar_ajuste_por_saldo_atual(
    cofre_id: str,
    saldo_digitado: float,
    data: str = None,
    descricao: str = "",
) -> dict:
    """
    Opção B (Ajuste por Saldo Atual - Inteligente):
    Compara o saldo líquido digitado com o saldo anterior do cofre e registra a diferença
    positiva como Rendimento do Período automaticamente!
    """
    from datetime import date
    from core.constants import formatar_moeda

    novo_saldo = _validar_valor_payload(
        saldo_digitado if saldo_digitado is not None else 0.0,
        permitir_zero=True,
        permitir_negativo=False,
        nome_campo="Saldo atual do cofre",
    )
    cofre = obter_cofre_por_id(cofre_id)
    if not cofre:
        raise ValueError("Cofre não encontrado.")

    uid = _exigir_user_id()
    saldo_ant = cofre["saldo_atual"]
    diff = round(novo_saldo - saldo_ant, 2)
    dt = _sec.validar_data_iso(str(data)[:10], obrigatorio=True, nome_campo="Data") if data else date.today().isoformat()

    if abs(diff) < 0.005:
        return {
            "tipo_ajuste": "sem_alteracao",
            "diferenca": 0.0,
            "saldo_anterior": saldo_ant,
            "saldo_novo": novo_saldo,
            "mensagem": "O saldo digitado é idêntico ao saldo atual do cofre.",
        }

    if diff > 0:
        tot_rend = round(cofre["total_rendimentos"] + diff, 2)
        mov_resp = supabase.table("cofres_movimentacoes").insert({
            "cofre_id": str(cofre_id),
            "user_id": uid,
            "tipo": "rendimento",
            "valor": diff,
            "saldo_anterior": saldo_ant,
            "saldo_posterior": novo_saldo,
            "descricao": descricao or f"Rendimento automático por ajuste de saldo ({formatar_moeda(saldo_ant)} → {formatar_moeda(novo_saldo)})",
            "data": dt,
        }).execute()
        _aplicar_filtro_dono(
            supabase.table("cofres_investimento").update({
                "saldo_atual": novo_saldo,
                "total_rendimentos": tot_rend,
            }).eq("id", str(cofre_id))
        ).execute()
        invalidar_cache(f"cofres_investimento_{uid}")
        return {
            "tipo_ajuste": "rendimento",
            "diferenca": diff,
            "saldo_anterior": saldo_ant,
            "saldo_novo": novo_saldo,
            "movimentacao": mov_resp.data[0] if mov_resp.data else {},
            "mensagem": f"Rendimento de +{formatar_moeda(diff)} registrado com sucesso!",
        }
    else:
        val_resg = abs(diff)
        tot_resg = round(cofre["total_resgatado"] + val_resg, 2)
        mov_resp = supabase.table("cofres_movimentacoes").insert({
            "cofre_id": str(cofre_id),
            "user_id": uid,
            "tipo": "resgate",
            "valor": val_resg,
            "saldo_anterior": saldo_ant,
            "saldo_posterior": novo_saldo,
            "descricao": descricao or f"Ajuste de saldo ({formatar_moeda(saldo_ant)} → {formatar_moeda(novo_saldo)})",
            "data": dt,
        }).execute()
        _aplicar_filtro_dono(
            supabase.table("cofres_investimento").update({
                "saldo_atual": novo_saldo,
                "total_resgatado": tot_resg,
            }).eq("id", str(cofre_id))
        ).execute()
        invalidar_cache(f"cofres_investimento_{uid}")
        return {
            "tipo_ajuste": "resgate",
            "diferenca": diff,
            "saldo_anterior": saldo_ant,
            "saldo_novo": novo_saldo,
            "movimentacao": mov_resp.data[0] if mov_resp.data else {},
            "mensagem": f"Ajuste de {formatar_moeda(val_resg)} aplicado ao saldo.",
        }


def obter_movimentacoes_cofres(cofre_id: str = None, limite: int = 50) -> list[dict]:



    """Retorna o histórico recente de movimentações dos cofres."""



    u = usuario_atual()



    if not u:



        return []



    uid = str(u.id)



    try:



        query = (
            supabase.table("cofres_movimentacoes")
            .select(_COLS_COFRES_MOVS)
            .eq("user_id", uid)
        )



        if cofre_id:



            query = query.eq("cofre_id", str(cofre_id))



        resp = query.order("data", desc=True).order("criado_em", desc=True).limit(limite).execute()



        itens = resp.data or []



        for it in itens:



            it["valor"] = float(it.get("valor", 0.0) or 0.0)



            it["saldo_anterior"] = float(it.get("saldo_anterior", 0.0) or 0.0)



            it["saldo_posterior"] = float(it.get("saldo_posterior", 0.0) or 0.0)



            cinfo = it.get("cofres_investimento") or {}



            it["cofre_nome"] = cinfo.get("nome", "Cofre")



            it["cofre_cor"] = cinfo.get("cor", "#00E676")



            it["cofre_icone"] = cinfo.get("icone", "savings")



        return itens



    except Exception as ex:



        print(f"[ERRO] obter_movimentacoes_cofres: {_sec.sanitizar_mensagem_log(ex)}")



        return []











def excluir_movimentacao_cofre(movimentacao_id: str) -> bool:
    """Exclui uma movimentação, estorna o lançamento bancário vinculado (se houver) e recalcula atomicamente os saldos do cofre."""
    try:
        resp = _aplicar_filtro_dono(
            supabase.table("cofres_movimentacoes").select("*").eq("id", str(movimentacao_id))
        ).maybe_single().execute()
        if not (resp and resp.data):
            return False
        mov = resp.data
        cid = mov["cofre_id"]
        lanc_id = mov.get("lancamento_id")

        _aplicar_filtro_dono(
            supabase.table("cofres_movimentacoes").delete().eq("id", str(movimentacao_id))
        ).execute()

        if lanc_id:
            try:
                _aplicar_filtro_dono(supabase.table("lancamentos").delete().eq("id", str(lanc_id))).execute()
                invalidar_cache("lancamentos")
                invalidar_cache("contas")
                invalidar_cache("potes")
                invalidar_cache("dashboard")
            except Exception as ex_l:
                _log_aviso(f"[AVISO] excluir_movimentacao_cofre: falha ao remover lancamento vinculado ({lanc_id})", ex_l)

        todas = _aplicar_filtro_dono(
            supabase.table("cofres_movimentacoes").select("*").eq("cofre_id", cid).order("data").order("criado_em")
        ).execute()
        tot_ap = 0.0
        tot_rend = 0.0
        tot_resg = 0.0
        saldo_corr = 0.0
        for m in (todas.data or []):
            tp = m.get("tipo")
            v = float(m.get("valor", 0.0) or 0.0)
            if tp == "aporte":
                tot_ap += v
                saldo_corr += v
            elif tp == "rendimento":
                tot_rend += v
                saldo_corr += v
            elif tp == "resgate":
                tot_resg += v
                saldo_corr = max(0.0, saldo_corr - v)

        _aplicar_filtro_dono(
            supabase.table("cofres_investimento").update({
                "saldo_atual": round(saldo_corr, 2),
                "total_aportado": round(tot_ap, 2),
                "total_rendimentos": round(tot_rend, 2),
                "total_resgatado": round(tot_resg, 2),
            }).eq("id", str(cid))
        ).execute()

        u = usuario_atual()
        if u:
            invalidar_cache(f"cofres_investimento_{u.id}")
        return True
    except Exception as ex:
        print(f"[ERRO] excluir_movimentacao_cofre: {_sec.sanitizar_mensagem_log(ex)}")
        return False


def obter_config_taxa_cdi(forcar_atualizacao: bool = False) -> float:
    """Retorna a taxa CDI anual configurada (padrão 10.75% a.a.) com cache de sessão."""
    u = usuario_atual()
    if not u:
        return 10.75
    uid = str(u.id)
    if not forcar_atualizacao:
        cached = obter_cache("cofres_config", subchave=uid)
        if cached is not None:
            return float(cached)
    try:
        resp = supabase.table("cofres_config").select("taxa_cdi_anual").eq("user_id", uid).maybe_single().execute()
        if resp and resp.data:
            val = float(resp.data.get("taxa_cdi_anual", 10.75) or 10.75)
            salvar_cache("cofres_config", val, subchave=uid, ttl=300.0)
            return val
    except Exception:
        pass
    return 10.75











def salvar_config_taxa_cdi(taxa: float) -> bool:



    """Salva a taxa CDI anual configurada."""



    u = usuario_atual()



    if not u:



        return False



    uid = str(u.id)



    t = round(float(taxa or 10.75), 2)



    try:



        supabase.table("cofres_config").upsert({



            "user_id": uid,



            "taxa_cdi_anual": t,



        }).execute()



        return True



    except Exception as ex:



        print(f"[ERRO] salvar_config_taxa_cdi: {_sec.sanitizar_mensagem_log(ex)}")



        return False











def obter_resumo_investimentos_patrimonio(forcar_atualizacao: bool = False) -> dict:



    """



    Retorna o pacote consolidado de Wealth Management:



    - Patrimônio Total Acumulado



    - Meu Suor (Total Aportado Líquido) vs Juros (Rendimento Acumulado)



    - Lucro % sobre o capital investido



    - Estimativa da Máquina de Renda Passiva (R$/mês e R$/dia)



    - Cards dos Ativos individuais (Porquinho e 102% CDI)



    - Séries de dados para os Gráficos



    - Badges de gamificação e marcos atingidos



    """



    from datetime import date



    from collections import defaultdict



    from core.constants import MESES_NOMES, formatar_moeda







    cofres = listar_cofres_investimento(forcar_atualizacao=forcar_atualizacao)



    taxa_cdi = obter_config_taxa_cdi()



    movs = obter_movimentacoes_cofres(limite=200)







    patrimonio_total = sum(c["saldo_atual"] for c in cofres)



    total_aportado_bruto = sum(c["total_aportado"] for c in cofres)



    total_resgatado = sum(c["total_resgatado"] for c in cofres)



    total_aportado_liquido = max(0.0, total_aportado_bruto - total_resgatado)



    total_rendimentos = sum(c["total_rendimentos"] for c in cofres)







    lucro_pct = (



        round((total_rendimentos / total_aportado_liquido) * 100.0, 2)



        if total_aportado_liquido > 0.005



        else 0.0



    )







    # Taxa CDI efetiva média (considerando Renda Fixa a 102% CDI)



    taxa_anual_efetiva = (taxa_cdi * 1.02) / 100.0



    # Taxa mensal equivalente: (1 + taxa_anual)^(1/12) - 1



    taxa_mensal_efetiva = ((1.0 + taxa_anual_efetiva) ** (1.0 / 12.0)) - 1.0



    renda_mensal_estimada = round(patrimonio_total * taxa_mensal_efetiva, 2)



    renda_diaria_estimada = round(renda_mensal_estimada / 30.0, 2)







    # Agregação por mês (últimos 6 meses)



    meses_ordem = []



    hoje_dt = date.today()



    for i in range(5, -1, -1):



        m = hoje_dt.month - i



        a = hoje_dt.year



        while m <= 0:



            m += 12



            a -= 1



        meses_ordem.append(f"{a:04d}-{m:02d}")







    aportes_por_mes = defaultdict(float)



    rendimentos_por_mes = defaultdict(float)



    resgates_por_mes = defaultdict(float)







    for mv in movs:



        dt_str = str(mv.get("data", ""))[:7]



        tp = mv.get("tipo")



        v = float(mv.get("valor", 0.0) or 0.0)



        if tp == "aporte":



            aportes_por_mes[dt_str] += v



        elif tp == "rendimento":



            rendimentos_por_mes[dt_str] += v



        elif tp == "resgate":



            resgates_por_mes[dt_str] += v







    historico_mensal = []



    for ym in meses_ordem:



        ano_i, mes_i = int(ym[:4]), int(ym[5:7])



        lbl_mes = f"{MESES_NOMES[mes_i - 1][:3]}/{str(ano_i)[2:]}"



        ap_mes = round(aportes_por_mes[ym], 2)



        rend_mes = round(rendimentos_por_mes[ym], 2)



        resg_mes = round(resgates_por_mes[ym], 2)



        historico_mensal.append({



            "mes_chave": ym,



            "label": lbl_mes,



            "aportes": ap_mes,



            "rendimentos": rend_mes,



            "resgates": resg_mes,



            "saldo_liquido_mes": round(ap_mes + rend_mes - resg_mes, 2),



        })







    # Simulação da curva acumulada retroativa que converge exatamente para os saldos atuais



    saldo_atual_running = patrimonio_total



    aporte_atual_running = total_aportado_liquido



    rendimento_atual_running = total_rendimentos







    evol_reversa = []



    evol_reversa.append({



        "label": historico_mensal[-1]["label"] if historico_mensal else "Atual",



        "mes_chave": meses_ordem[-1] if meses_ordem else "",



        "aporte_acumulado": aporte_atual_running,



        "rendimento_acumulado": rendimento_atual_running,



        "patrimonio_total": saldo_atual_running,



    })







    for i in range(len(historico_mensal) - 2, -1, -1):



        item_prox = historico_mensal[i + 1]



        saldo_atual_running = max(0.0, saldo_atual_running - item_prox["saldo_liquido_mes"])



        liq_ap = item_prox["aportes"] - item_prox["resgates"]



        aporte_atual_running = max(0.0, aporte_atual_running - liq_ap)



        rendimento_atual_running = max(0.0, rendimento_atual_running - item_prox["rendimentos"])



        evol_reversa.append({



            "label": historico_mensal[i]["label"],



            "mes_chave": historico_mensal[i]["mes_chave"],



            "aporte_acumulado": round(aporte_atual_running, 2),



            "rendimento_acumulado": round(rendimento_atual_running, 2),



            "patrimonio_total": round(saldo_atual_running, 2),



        })







    evolucao_patrimonial = list(reversed(evol_reversa))







    # Gamificação: Conquistas e Marcos



    qtd_meses_aportados = sum(1 for hm in historico_mensal if hm["aportes"] > 0)



    badges = [



        {



            "id": "primeiro_passo",



            "titulo": "Primeiro Tijolo",



            "descricao": "Primeiro aporte realizado no cofre.",



            "icone": "emoji_events",



            "atingido": total_aportado_bruto > 0,



            "meta_label": "1º Aporte",



            "progresso": 1.0 if total_aportado_bruto > 0 else 0.0,



        },



        {



            "id": "mil_reais",



            "titulo": "Reserva Inicial",



            "descricao": "Atingiu R$ 1.000,00 de patrimônio.",



            "icone": "military_tech",



            "atingido": patrimonio_total >= 1000.0,



            "meta_label": "R$ 1.000",



            "progresso": min(1.0, patrimonio_total / 1000.0),



        },



        {



            "id": "cinco_mil",



            "titulo": "Clube dos 5K",



            "descricao": "Acumulou R$ 5.000,00 de patrimônio.",



            "icone": "shield",



            "atingido": patrimonio_total >= 5000.0,



            "meta_label": "R$ 5.000",



            "progresso": min(1.0, patrimonio_total / 5000.0),



        },



        {



            "id": "dez_mil",



            "titulo": "Fortaleza 10K",



            "descricao": "Alcançou R$ 10.000,00 no cofre.",



            "icone": "workspace_premium",



            "atingido": patrimonio_total >= 10000.0,



            "meta_label": "R$ 10.000",



            "progresso": min(1.0, patrimonio_total / 10000.0),



        },



        {



            "id": "constancia",



            "titulo": "Constância Lendária",



            "descricao": "Aportou em 3 ou mais meses recentes.",



            "icone": "local_fire_department",



            "atingido": qtd_meses_aportados >= 3,



            "meta_label": f"{qtd_meses_aportados}/3 Meses",



            "progresso": min(1.0, qtd_meses_aportados / 3.0),



        },



        {



            "id": "renda_ativa",



            "titulo": "Máquina Ligada",



            "descricao": "Ganhou mais de R$ 50,00 só com juros.",



            "icone": "auto_awesome",



            "atingido": total_rendimentos >= 50.0,



            "meta_label": f"{formatar_moeda(total_rendimentos)} / R$ 50",



            "progresso": min(1.0, total_rendimentos / 50.0),



        },



    ]







    return {



        "patrimonio_total": patrimonio_total,



        "total_aportado_bruto": total_aportado_bruto,



        "total_resgatado": total_resgatado,



        "total_aportado_liquido": total_aportado_liquido,



        "total_rendimentos": total_rendimentos,



        "lucro_pct": lucro_pct,



        "taxa_cdi_anual": taxa_cdi,



        "renda_mensal_estimada": renda_mensal_estimada,



        "renda_diaria_estimada": renda_diaria_estimada,



        "cofres": cofres,



        "movimentacoes_recentes": movs[:20],



        "historico_mensal": historico_mensal,



        "evolucao_patrimonial": evolucao_patrimonial,



        "badges": badges,



    }











async def listar_cofres_investimento_async(forcar_atualizacao: bool = False) -> list[dict]:



    return await asyncio.to_thread(listar_cofres_investimento, forcar_atualizacao)







async def obter_resumo_investimentos_patrimonio_async(forcar_atualizacao: bool = False) -> dict:



    return await asyncio.to_thread(obter_resumo_investimentos_patrimonio, forcar_atualizacao)







async def registrar_aporte_cofre_async(**kwargs) -> dict:



    return await asyncio.to_thread(registrar_aporte_cofre, **kwargs)







async def registrar_resgate_cofre_async(**kwargs) -> dict:



    return await asyncio.to_thread(registrar_resgate_cofre, **kwargs)







async def registrar_rendimento_direto_async(**kwargs) -> dict:



    return await asyncio.to_thread(registrar_rendimento_direto, **kwargs)







async def registrar_ajuste_por_saldo_atual_async(**kwargs) -> dict:



    return await asyncio.to_thread(registrar_ajuste_por_saldo_atual, **kwargs)









# Alias de conveniência
obter_potes = listar_potes
obter_potes_async = listar_potes_async


# =============================================================================
# MULTI-PERFIS FAMILIARES ("EU, ELA & NOS") - MIGRATION 028
# =============================================================================

def listar_membros(forcar_atualizacao: bool = False) -> list[dict]:
    """Retorna a lista de perfis/membros familiares da conta."""
    if not forcar_atualizacao:
        cached = obter_cache("membros")
        if cached is not None:
            return list(cached)
    try:
        user = usuario_atual()
        resp = _aplicar_filtro_dono(
            supabase.table("membros")
            .select(_COLS_MEMBROS)
            .eq("ativo", True)
            .order("ordem")
            .order("criado_em")
        ).execute()
        dados = resp.data or []
        # Se vazio e ha usuario logado, garante perfil principal
        if not dados and user:
            try:
                supabase.rpc("fn_garantir_membro_principal", {"p_user": str(user.id)}).execute()
                resp2 = _aplicar_filtro_dono(
                    supabase.table("membros")
                    .select(_COLS_MEMBROS)
                    .eq("ativo", True)
                    .order("ordem")
                    .order("criado_em")
                ).execute()
                dados = resp2.data or []
            except Exception:
                pass
        salvar_cache("membros", dados, ttl=TTL_CADASTROS_BASE)
        return dados
    except Exception as ex:
        print(f"[SupabaseClient] Erro ao listar membros: {_sec.sanitizar_mensagem_log(ex)}")
        return []

def obter_membro(membro_id: str) -> dict | None:
    if not membro_id:
        return None
    membros = listar_membros()
    for m in membros:
        if str(m.get("id")) == str(membro_id):
            return m
    try:
        resp = _aplicar_filtro_dono(supabase.table("membros").select(_COLS_MEMBROS).eq("id", str(membro_id)).limit(1)).execute()
        return resp.data[0] if (resp.data and len(resp.data) > 0) else None
    except Exception:
        return None

def obter_membro_principal() -> dict | None:
    membros = listar_membros()
    for m in membros:
        if m.get("principal"):
            return m
    return membros[0] if membros else None

def criar_membro(dados: dict) -> dict:
    invalidar_cache("membros")
    user = usuario_atual()
    payload = dict(dados or {})
    if user and getattr(user, "id", None):
        # Anti-IDOR: sempre força o user_id autenticado (nunca aceita override do caller)
        payload["user_id"] = str(user.id)
    else:
        payload.pop("user_id", None)
    resp = supabase.table("membros").insert(payload).execute()
    return resp.data[0] if resp.data else {}

def atualizar_membro(membro_id: str, dados: dict) -> dict:
    invalidar_cache("membros")
    payload = _sanitizar_payload_update(dados)
    q = supabase.table("membros").update(payload).eq("id", str(membro_id))
    resp = _aplicar_filtro_dono(q).execute()
    return resp.data[0] if resp.data else {}

def deletar_membro(membro_id: str) -> bool:
    invalidar_cache("membros")
    try:
        q = supabase.table("membros").update({"ativo": False}).eq("id", str(membro_id))
        resp = _aplicar_filtro_dono(q).execute()
        return bool(resp.data)
    except Exception as ex:
        print(f"[SupabaseClient] Erro ao deletar membro: {_sec.sanitizar_mensagem_log(ex)}")
        return False

def definir_visao_membros(membro_ids: list[str] | None = None) -> dict:
    """
    Define a visao ativa de membros (RPC no PostgreSQL).
    Se membro_ids for None ou vazio: visao Casa / Todos (consolidado familiar).
    Se membro_ids tiver um ou mais IDs: visao restrita aqueles membros.
    Atualiza a chave de partição da sessão e invalida caches afetados.
    """
    try:
        ids_norm = sorted({str(x).strip() for x in (membro_ids or []) if str(x).strip()})
        nova_visao = "casa" if not ids_norm else ("m:" + ",".join(ids_norm))
        try:
            ctx = _sec.obter_sessao_ativa()
            with ctx.lock:
                ctx.visao_membros_chave = nova_visao
        except Exception:
            pass

        invalidar_cache("visao_ativa")
        invalidar_cache("dashboard")
        invalidar_cache("potes")
        invalidar_cache("contas")
        invalidar_cache("cartoes")
        invalidar_cache("lancamentos")
        invalidar_cache("caixinhas")
        invalidar_cache("alertas")

        params = {"p_membro_ids": membro_ids if membro_ids else None}
        resp = supabase.rpc("definir_visao_membros", params).execute()
        res_visao = {"casa": not bool(ids_norm), "membro_ids": ids_norm or None}
        try:
            u = usuario_atual()
            if u and getattr(u, "id", None):
                salvar_cache("visao_ativa", res_visao, subchave=str(u.id), ttl=300.0)
        except Exception:
            pass
        return resp.data if resp else {"membro_ids": membro_ids, "casa": not bool(membro_ids)}
    except Exception as ex:
        _log_aviso("[SupabaseClient] Erro ao definir visao de membros", ex)
        return {"membro_ids": membro_ids, "casa": not bool(membro_ids), "erro": _sec.mensagem_erro_amigavel(ex)}

def obter_visao_membros(forcar_atualizacao: bool = False) -> dict:
    """Consulta a visao ativa salva no banco para o usuario logado (com cache de sessão)."""
    try:
        user = usuario_atual()
        if not user:
            return {"casa": True, "membro_ids": None}
        uid = str(user.id)
        if not forcar_atualizacao:
            cached = obter_cache("visao_ativa", subchave=uid)
            if isinstance(cached, dict):
                return dict(cached)
        resp = supabase.table("visao_ativa").select("membro_ids").eq("user_id", uid).limit(1).execute()
        if resp.data and len(resp.data) > 0:
            m_ids = resp.data[0].get("membro_ids")
            res = {"casa": not bool(m_ids), "membro_ids": m_ids}
        else:
            res = {"casa": True, "membro_ids": None}
        ids_norm = sorted({str(x).strip() for x in (res.get("membro_ids") or []) if str(x).strip()})
        try:
            ctx = _sec.obter_sessao_ativa()
            with ctx.lock:
                ctx.visao_membros_chave = "casa" if not ids_norm else ("m:" + ",".join(ids_norm))
        except Exception:
            pass
        salvar_cache("visao_ativa", dict(res), subchave=uid, ttl=300.0)
        return res
    except Exception:
        return {"casa": True, "membro_ids": None}

def obter_cobertura_reserva(data_inicio: str = None, data_fim: str = None) -> dict:
    """
    Chama a RPC get_cobertura_reserva para obter a inteligencia da Reserva de Emergencia:
    quantos meses a reserva atual cobre apenas o custo do usuario principal vs o custo
    total da casa (somando Custos Fixos + Semi Fixos de todos os membros ativos).
    """
    try:
        from datetime import date
        import calendar
        if not data_inicio or not data_fim:
            hoje = date.today()
            max_dias = calendar.monthrange(hoje.year, hoje.month)[1]
            data_inicio = date(hoje.year, hoje.month, 1).isoformat()
            data_fim = date(hoje.year, hoje.month, max_dias).isoformat()

        params = {
            "p_data_inicio": str(data_inicio),
            "p_data_fim": str(data_fim),
        }
        resp = supabase.rpc("get_cobertura_reserva", params).execute()
        return resp.data or {}
    except Exception as ex:
        print(f"[SupabaseClient] Erro ao obter cobertura da reserva: {_sec.sanitizar_mensagem_log(ex)}")
        return {}

async def listar_membros_async(forcar_atualizacao: bool = False) -> list[dict]:
    return await asyncio.to_thread(listar_membros, forcar_atualizacao)

async def definir_visao_membros_async(membro_ids: list[str] | None = None) -> dict:
    return await asyncio.to_thread(definir_visao_membros, membro_ids)

async def obter_cobertura_reserva_async(data_inicio: str = None, data_fim: str = None) -> dict:
    return await asyncio.to_thread(obter_cobertura_reserva, data_inicio, data_fim)


# =============================================================================
# REAJUSTE UNIFICADO DE SALDO (CONTA) E FATURA (CARTÃO) COM 6 POTES
# =============================================================================

def _invalidar_caches_ajuste(page=None) -> None:
    """Invalida todos os caches afetados por um ajuste de saldo ou fatura."""
    for _k in (
        "contas",
        "cartoes",
        "faturas",
        "faturas_opcoes",
        "lancamentos",
        "dashboard",
        "potes_resumo",
        "calendario",
        "ondas",
        "alertas",
    ):
        try:
            invalidar_cache(_k)
        except Exception:
            pass
    try:
        import services.potes_service as _ps

        _ps._cache_potes_ui_mes().clear()
    except Exception:
        pass
    try:
        from services.dashboard_service import invalidate_dashboard_cache

        invalidate_dashboard_cache(page)
    except Exception:
        pass


def _obter_ou_criar_categoria_ajuste(nome_categoria: str) -> str | None:
    """
    Obtém ou cria de forma idempotente a categoria dedicada ('Ajuste de Saldo'
    ou 'Ajuste de Fatura'), evitando hardcodes como 'Alimentação' ou 'Outros'.
    """
    import unicodedata as _ud

    def _norm(txt: str) -> str:
        s = " ".join(str(txt or "").strip().split())
        decomp = _ud.normalize("NFD", s)
        return "".join(ch for ch in decomp if _ud.category(ch) != "Mn").casefold()

    alvo_norm = _norm(nome_categoria)
    try:
        cats = listar_categorias() or []
        for c in cats:
            if isinstance(c, dict) and _norm(c.get("nome", "")) == alvo_norm and c.get("id"):
                return str(c["id"])
    except Exception:
        pass

    try:
        resp = criar_categoria(
            {
                "nome": str(nome_categoria).strip(),
                "tipo": "despesa",
                "cor": "#64748B",
                "icone": "tune",
                "ativo": True,
            }
        )
        if resp and getattr(resp, "data", None):
            item = resp.data[0] if isinstance(resp.data, list) else resp.data
            if isinstance(item, dict) and item.get("id"):
                return str(item["id"])
    except Exception:
        pass
    return None


def editar_conta_com_ajuste(
    conta_id: str,
    conta_atual: dict,
    dados_meta: dict | None = None,
    novo_saldo: float | None = None,
    pote_id: str | None = None,
    descricao: str | None = None,
    page=None,
) -> dict:
    """
    Edita uma conta existente com reconciliação automática via lançamento 'Ajuste de Saldo':
      - Se abs(novo_saldo - saldo_atual) < 0.01: atualiza apenas metadados (sem exigir pote).
      - Se abs(novo_saldo - saldo_atual) >= 0.01: exige um dos 6 Potes oficiais, atualiza
        metadados (se houver) SEM alterar saldo_inicial/saldo_atual manualmente (Caso A:
        trigger fn_recalcular_saldos_usuario recalcula pelo extrato), e cria 1 lançamento
        'Ajuste de Saldo' (status='Pago').
      - Em caso de falha na inserção do lançamento, reverte os metadados alterados.
    """
    from core.ajustes import (
        CATEGORIA_AJUSTE_SALDO,
        SUBTIPO_AJUSTE_SALDO,
        construir_plano_ajuste,
        hoje_brasil,
    )

    if not conta_id or not isinstance(conta_atual, dict):
        raise ValueError("Conta não identificada para edição.")

    saldo_atual = float(conta_atual.get("saldo_atual", conta_atual.get("saldo_inicial", 0.0)) or 0.0)
    saldo_alvo = saldo_atual if novo_saldo is None else float(novo_saldo)

    potes_lista = []
    try:
        potes_lista = listar_potes() or []
    except Exception:
        potes_lista = []

    # 1. Valida delta e pote obrigatório ANTES de qualquer escrita no banco
    plano = construir_plano_ajuste(
        "conta",
        saldo_atual,
        saldo_alvo,
        pote_ref=pote_id,
        potes_usuario=potes_lista,
        descricao=descricao,
    )

    # 2. Monta apenas metadados alterados (NUNCA altera saldo_inicial/saldo_atual/saldo_previsto)
    campos_meta = ("nome", "tipo_conta", "banco", "cor", "icone", "ativo")
    meta_update: dict = {}
    meta_anterior: dict = {}
    if isinstance(dados_meta, dict):
        for k in campos_meta:
            if k in dados_meta and dados_meta[k] != conta_atual.get(k):
                meta_update[k] = dados_meta[k]
                meta_anterior[k] = conta_atual.get(k)

    atualizou_meta = False
    if meta_update:
        resp_upd = atualizar_conta(str(conta_id), meta_update)
        if not (resp_upd and getattr(resp_upd, "data", None)):
            raise RuntimeError("O banco de dados não confirmou a atualização da conta.")
        atualizou_meta = True

    lanc_criado = None
    if plano["exige_ajuste"]:
        cat_id_final = _obter_ou_criar_categoria_ajuste(CATEGORIA_AJUSTE_SALDO)
        membro_id_final = conta_atual.get("membro_id")
        if not membro_id_final:
            try:
                m_prin = obter_membro_principal()
                if m_prin and m_prin.get("id"):
                    membro_id_final = str(m_prin["id"])
            except Exception:
                pass

        dados_lanc = {
            "tipo": plano["tipo"],
            "subtipo": SUBTIPO_AJUSTE_SALDO,
            "forma_movimentacao": "Ajuste",
            "conta_id": str(conta_id),
            "cartao_id": None,
            "fatura_id": None,
            "valor": plano["valor_lancamento"],
            "data": hoje_brasil().isoformat(),
            "hora": 12,
            "descricao": plano["descricao"],
            "status": "Pago",
            "categoria_id": cat_id_final,
            "pote_id": plano["pote"]["id"],
            "regra": plano["regra"],
            "membro_id": membro_id_final,
        }
        # Anti-IDOR: user_id/perfil_id atribuídos exclusivamente em criar_lancamento

        try:
            resp_ins = criar_lancamento(dados_lanc)
            if not (resp_ins and getattr(resp_ins, "data", None)):
                raise RuntimeError("O banco de dados não confirmou o lançamento de Ajuste de Saldo.")
            lanc_criado = resp_ins.data[0] if isinstance(resp_ins.data, list) else resp_ins.data
        except Exception:
            if atualizou_meta and meta_anterior:
                try:
                    atualizar_conta(str(conta_id), meta_anterior)
                except Exception:
                    pass
            raise

    _invalidar_caches_ajuste(page=page)

    return {
        "sucesso": True,
        "conta_id": str(conta_id),
        "valor_anterior": plano["valor_anterior"],
        "novo_saldo": plano["novo_valor"],
        "diferenca": plano["diferenca"],
        "efeito": plano["efeito"],
        "criou_lancamento": bool(plano["exige_ajuste"]),
        "pote": plano["pote"],
        "rastro": plano["rastro"],
        "lancamento": lanc_criado,
    }


async def editar_conta_com_ajuste_async(
    conta_id: str,
    conta_atual: dict,
    dados_meta: dict | None = None,
    novo_saldo: float | None = None,
    pote_id: str | None = None,
    descricao: str | None = None,
    page=None,
) -> dict:
    return await asyncio.to_thread(
        editar_conta_com_ajuste,
        conta_id,
        conta_atual,
        dados_meta,
        novo_saldo,
        pote_id,
        descricao,
        page,
    )


def reajustar_valor_fatura(
    cartao_id: str,
    fatura_id: str | None,
    mes: int,
    ano: int,
    valor_atual: float,
    novo_valor_total: float,
    pote_id: str | None = None,
    categoria_id: str | None = None,
    descricao: str | None = None,
    membro_id: str | None = None,
    nova_data_vencimento: str | None = None,
) -> dict:
    """
    Calcula automaticamente a diferença entre o Novo Valor Total Real da Fatura
    (informado pelo usuário conforme o app do banco) e o valor atual apurado na fatura,
    criando um lançamento de ajuste ('Ajuste de Fatura') vinculado à própria fatura,
    e/ou atualiza a data de vencimento daquela fatura específica (e seus lançamentos).
    Bloqueia o reajuste caso a fatura já esteja paga.
    """
    from datetime import date as _date
    import calendar as _cal
    from core.potes import obter_regra_pote

    from core.ajustes import (
        CATEGORIA_AJUSTE_FATURA,
        SUBTIPO_AJUSTE_FATURA,
        construir_plano_ajuste,
    )

    if not cartao_id:
        raise ValueError("Cartão não identificado para reajuste da fatura.")

    v_atual = _validar_valor_payload(valor_atual if valor_atual is not None else 0.0, permitir_zero=True, permitir_negativo=True, nome_campo="Valor atual da fatura")
    v_novo = _validar_valor_payload(novo_valor_total if novo_valor_total is not None else 0.0, permitir_zero=True, permitir_negativo=False, nome_campo="Novo valor total da fatura")

    diferenca = round(v_novo - v_atual, 2)
    m_alvo = int(mes or _date.today().month)
    a_alvo = int(ano or _date.today().year)

    # 1. Garante a fatura real no banco de dados
    fid_real = str(fatura_id or "").strip()
    fat_obj = None
    if not fid_real or fid_real.startswith("futura_") or fid_real.startswith("virtual_"):
        fat_obj = obter_ou_criar_fatura_por_mes_ano(str(cartao_id), m_alvo, a_alvo)
        if fat_obj and fat_obj.get("id"):
            fid_real = str(fat_obj["id"])
    else:
        try:
            fat_obj = obter_fatura_por_id(fid_real)
        except Exception:
            fat_obj = None

    if not fid_real:
        raise RuntimeError("Não foi possível localizar ou criar a fatura para aplicar o reajuste.")

    st_fatura = str((fat_obj or {}).get("status") or "aberta").lower()
    val_pg_fat = float((fat_obj or {}).get("valor_pago", 0) or 0)
    dt_pg_fat = (fat_obj or {}).get("data_pagamento")
    if st_fatura == "paga" and (val_pg_fat > 0.01 or v_atual > 0.01 or bool(dt_pg_fat)):
        raise ValueError("Não é permitido reajustar valor ou vencimento de uma fatura já paga.")

    # Verifica se houve alteração de Data de Vencimento
    dt_venc_anterior = str((fat_obj or {}).get("data_vencimento") or "")[:10]
    nova_dt_venc_str = str(nova_data_vencimento or "").strip()[:10] if nova_data_vencimento else ""
    mudou_vencimento = False
    if nova_dt_venc_str:
        try:
            _date.fromisoformat(nova_dt_venc_str)
        except Exception:
            raise ValueError(f"Data de vencimento inválida: {nova_data_vencimento}")
        if nova_dt_venc_str != dt_venc_anterior:
            mudou_vencimento = True

    mudou_valor = abs(diferenca) >= 0.01
    if not mudou_valor and not mudou_vencimento:
        raise ValueError("Informe um novo valor total ou uma nova data de vencimento diferente da atual.")

    potes_lista = []
    if mudou_valor:
        try:
            potes_lista = listar_potes() or []
        except Exception:
            potes_lista = []

    # Valida pote obrigatório ANTES de qualquer escrita no banco
    plano_ajuste = construir_plano_ajuste(
        "fatura",
        v_atual,
        v_novo,
        pote_ref=pote_id,
        potes_usuario=potes_lista,
        descricao=descricao,
    )

    # Se alterou a data de vencimento da fatura, aplica na fatura e nos lançamentos vinculados
    if mudou_vencimento:
        _aplicar_filtro_dono(
            supabase.table("faturas").update({
                "data_vencimento": nova_dt_venc_str,
            }).eq("id", fid_real)
        ).execute()
        try:
            _aplicar_filtro_dono(
                supabase.table("lancamentos").update({
                    "data_vencimento": nova_dt_venc_str,
                }).eq("fatura_id", fid_real).eq("tipo", "Despesa")
            ).execute()
        except Exception:
            pass
        if isinstance(fat_obj, dict):
            fat_obj["data_vencimento"] = nova_dt_venc_str

    lanc_criado = None
    if mudou_valor:
        pote_sel = plano_ajuste["pote"]
        pote_id_final = pote_sel["id"]
        regra_final = plano_ajuste["regra"]

        # 3. Resolve Categoria dedicada ('Ajuste de Fatura') sem hardcode de Alimentação/Outros
        cat_id_final = str(categoria_id).strip() if categoria_id else _obter_ou_criar_categoria_ajuste(CATEGORIA_AJUSTE_FATURA)

        # 4. Resolve Membro Familiar e escopo do cartão
        c_info = {}
        membro_id_final = str(membro_id).strip() if membro_id else None
        try:
            c_info = obter_cartao(str(cartao_id)) or {}
            if not membro_id_final:
                if c_info.get("membro_id"):
                    membro_id_final = str(c_info["membro_id"])
                else:
                    m_prin = obter_membro_principal()
                    if m_prin and m_prin.get("id"):
                        membro_id_final = str(m_prin["id"])
        except Exception:
            pass

        # 5. Resolve Data e Status do lançamento na fatura
        hoje_d = _date.today()
        if hoje_d.month == m_alvo and hoje_d.year == a_alvo:
            data_lanc = hoje_d.isoformat()
        elif fat_obj and fat_obj.get("data_fechamento"):
            data_lanc = str(fat_obj["data_fechamento"])[:10]
        else:
            ult_d = _cal.monthrange(a_alvo, m_alvo)[1]
            dia_ref = min(hoje_d.day, ult_d)
            data_lanc = _date(a_alvo, m_alvo, dia_ref).isoformat()

        status_lanc = "Pendente"
        desc_limpa = plano_ajuste["descricao"]

        dados_lanc = {
            "tipo": plano_ajuste["tipo"],
            "subtipo": SUBTIPO_AJUSTE_FATURA,
            "forma_movimentacao": "Crédito",
            "cartao_id": str(cartao_id),
            "fatura_id": fid_real,
            "valor": plano_ajuste["valor_lancamento"],
            "data": data_lanc,
            "hora": 12,
            "descricao": desc_limpa,
            "status": status_lanc,
            "categoria_id": cat_id_final,
            "pote_id": pote_id_final,
            "regra": regra_final,
            "membro_id": membro_id_final,
        }
        # Anti-IDOR: user_id/perfil_id atribuídos exclusivamente em criar_lancamento
        if nova_dt_venc_str or dt_venc_anterior:
            dados_lanc["data_vencimento"] = nova_dt_venc_str or dt_venc_anterior

        try:
            resp_ins = criar_lancamento(dados_lanc)
            lanc_criado = (resp_ins.data[0] if (resp_ins and getattr(resp_ins, "data", None)) else dados_lanc)
        except Exception:
            if mudou_vencimento and dt_venc_anterior:
                try:
                    _aplicar_filtro_dono(supabase.table("faturas").update({"data_vencimento": dt_venc_anterior}).eq("id", fid_real)).execute()
                    _aplicar_filtro_dono(supabase.table("lancamentos").update({"data_vencimento": dt_venc_anterior}).eq("fatura_id", fid_real).eq("tipo", "Despesa")).execute()
                except Exception:
                    pass
            raise

        try:
            recalcular_totais_faturas([fid_real])
        except Exception:
            pass
        # Se também alterou data de vencimento, garante que recalcular_totais_faturas não sobrescreva
        if mudou_vencimento:
            try:
                _aplicar_filtro_dono(supabase.table("faturas").update({"data_vencimento": nova_dt_venc_str}).eq("id", fid_real)).execute()
            except Exception:
                pass

    _invalidar_caches_ajuste(page=None)

    return {
        "sucesso": True,
        "fatura_id": fid_real,
        "cartao_id": str(cartao_id),
        "mes": m_alvo,
        "ano": a_alvo,
        "valor_anterior": v_atual,
        "novo_valor_total": v_novo,
        "diferenca": diferenca,
        "mudou_valor": mudou_valor,
        "mudou_vencimento": mudou_vencimento,
        "data_vencimento_anterior": dt_venc_anterior,
        "nova_data_vencimento": nova_dt_venc_str if mudou_vencimento else dt_venc_anterior,
        "pote": plano_ajuste.get("pote"),
        "rastro": plano_ajuste.get("rastro"),
        "lancamento": lanc_criado,
    }


async def reajustar_valor_fatura_async(
    cartao_id: str,
    fatura_id: str | None,
    mes: int,
    ano: int,
    valor_atual: float,
    novo_valor_total: float,
    pote_id: str | None = None,
    categoria_id: str | None = None,
    descricao: str | None = None,
    membro_id: str | None = None,
    nova_data_vencimento: str | None = None,
) -> dict:
    return await asyncio.to_thread(
        reajustar_valor_fatura,
        cartao_id,
        fatura_id,
        mes,
        ano,
        valor_atual,
        novo_valor_total,
        pote_id,
        categoria_id,
        descricao,
        membro_id,
        nova_data_vencimento,
    )


# =============================================================================
# MEMÓRIA EVOLUTIVA DE LANÇAMENTOS (SMART AUTO-FILL & RANKING VIVO)
# =============================================================================
def _memoria_evolutiva_atual() -> list[dict]:
    return _sec.obter_sessao_ativa().memoria_evolutiva


def limpar_memoria_evolutiva_lancamentos() -> None:
    """Limpa a memória evolutiva em RAM da sessão ativa."""
    _memoria_evolutiva_atual().clear()
    sub = _CACHE_RAM.get("lancamentos")
    if isinstance(sub, dict):
        sub.pop("__memoria_autofill__", None)


def _mesclar_e_ordenar_memoria(historico_base: list[dict] | None) -> list[dict]:
    """Mescla os lançamentos recém-salvos na sessão no topo do histórico do banco."""
    resultado: list[dict] = []
    ids_vistos: set[str] = set()
    for item in _memoria_evolutiva_atual():
        if isinstance(item, dict):
            iid = str(item.get("id") or "")
            if iid:
                ids_vistos.add(iid)
            resultado.append(dict(item))
    for item in (historico_base or []):
        if isinstance(item, dict):
            iid = str(item.get("id") or "")
            if iid and iid in ids_vistos:
                continue
            if iid:
                ids_vistos.add(iid)
            resultado.append(dict(item))
    return resultado


def registrar_memoria_evolutiva_lancamento(
    dados: dict,
    modo: str = "unica",
    lancamento_id: str | None = None,
    total_parcelas: int = 1,
) -> None:
    """Registra imediatamente no topo da Memória Evolutiva da sessão ativa."""
    if not isinstance(dados, dict):
        return
    mem = _memoria_evolutiva_atual()
    novo_item = dict(dados)
    novo_item["id"] = str(lancamento_id or dados.get("id") or f"mem-{len(mem) + 1}")
    novo_item["tipo_recorrencia"] = str(modo or dados.get("tipo_recorrencia") or "unica")
    novo_item["total_parcelas"] = int(total_parcelas or dados.get("total_parcelas") or 1)
    mem.insert(0, novo_item)


def obter_memoria_lancamentos(forcar_atualizacao: bool = False) -> list[dict]:
    """Retorna os lançamentos recentes para o motor de Auto-Complete e Ranking Vivo."""
    if not forcar_atualizacao:
        cached = obter_cache("lancamentos", subchave="__memoria_autofill__")
        if cached is not None:
            return _mesclar_e_ordenar_memoria(cached)
    try:
        resp = _aplicar_filtro_dono(
            supabase.table("lancamentos")
            .select(
                "id, descricao, tipo, subtipo, forma_movimentacao, conta_id, cartao_id, "
                "caixinha_id, destino_id, categoria_id, subcategoria_id, pote_id, regra, "
                "membro_id, valor, data, hora, tipo_recorrencia, recorrente_id, serie_id, "
                "parcela_atual, total_parcelas"
            )
            .order("data", desc=True)
            .order("criado_em", desc=True)
            .limit(250)
        ).execute()
        dados = resp.data or []
        salvar_cache("lancamentos", dados, subchave="__memoria_autofill__", ttl=TTL_CADASTROS_BASE)
        return _mesclar_e_ordenar_memoria(dados)
    except Exception:
        return _mesclar_e_ordenar_memoria([])



# =============================================================================
# DEMBOX FATURA (migration 035) — I/O apenas; TODO cálculo vive em core/dembox_fatura.py
# Movimentos NÃO geram Despesa em lancamentos => zero impacto nos 6 Potes.
# =============================================================================
def _msg_erro_rpc(ex: Exception) -> str:
    """Extrai a mensagem amigável de uma exceção de RPC sem vazar SQL/constraints/stack."""
    _log_aviso("[SupabaseClient] Erro RPC", ex)
    txt = str(ex or "")
    extraida = txt
    for chave in ("'message': '", '"message": "'):
        if chave in txt:
            ini = txt.index(chave) + len(chave)
            fim = txt.find(chave[-1], ini)
            extraida = txt[ini:fim if fim > ini else None]
            break
    return _sec.mensagem_erro_amigavel(extraida, "Não foi possível concluir a operação.")


def listar_boxes_fatura(
    mes_ref: int | None = None,
    ano_ref: int | None = None,
    forcar_atualizacao: bool = False,
) -> list[dict]:
    """Boxes de fatura ativos com situação calculada (fonte única: core.dembox_fatura, com cache de sessão e consultas paralelas)."""
    from core import dembox_fatura as DF
    subchave = f"{_visao_cache_key()}|{mes_ref or ''}|{ano_ref or ''}"
    if not forcar_atualizacao:
        cached = obter_cache("boxes_fatura", subchave=subchave)
        if isinstance(cached, list):
            import copy as _cp
            return _cp.deepcopy(cached)
    try:
        boxes = (
            _aplicar_filtro_dono(
                supabase.table("caixinhas_teto")
                .select("id, nome, cor, icone, membro_id, cartao_id, auto_efetivar, ativo, tipo_box, cartoes(id, nome, cor, icone, membro_id, conta_debito_id)")
                .eq("tipo_box", "fatura").eq("ativo", True).order("criado_em")
            ).execute().data
        ) or []
    except Exception as ex:
        print(f"[SupabaseClient] listar_boxes_fatura: {_sec.sanitizar_mensagem_log(ex)}")
        return []
    if not boxes:
        salvar_cache("boxes_fatura", [], subchave=subchave, ttl=TTL_RESUMO_POTES)
        return []
    cartao_ids = [b["cartao_id"] for b in boxes if b.get("cartao_id")]
    box_ids = [b["id"] for b in boxes]

    # Busca faturas e movimentações de DemBox Fatura em paralelo (preservando ContextVar)
    def _q_fats():
        if not cartao_ids:
            return []
        return (
            _aplicar_filtro_dono(
                supabase.table("faturas")
                .select("id, cartao_id, mes, ano, valor_total, valor_pago, status, data_fechamento, data_vencimento, data_pagamento, pagamento_lancamento_id")
                .in_("cartao_id", cartao_ids)
            ).execute().data
        ) or []

    def _q_movs_dfm():
        return (
            _aplicar_filtro_dono(
                supabase.table("dembox_fatura_movs")
                .select(_COLS_DEMBOX_FATURA_MOVS)
                .in_("caixinha_id", box_ids)
                .neq("status", "cancelado")
                .order("data_prevista")
            ).execute().data
        ) or []

    par_bf = _executar_paralelo_sessao({"faturas": _q_fats, "movs": _q_movs_dfm}, max_workers=2)
    faturas = par_bf.get("faturas") or []
    movs = par_bf.get("movs") or []

    fat_ids = [f["id"] for f in faturas if f.get("id")]
    pagos: dict[str, float] = {}
    desp_tot_por_fat: dict[str, int] = {}
    desp_pagas_por_fat: dict[str, int] = {}
    emp_origem_para_fat: dict[str, str] = {}
    reemb_pendente_por_fat: dict[str, float] = {}
    reemb_pessoas_por_fat: dict[str, list[str]] = {}
    if fat_ids:
        pgs = (
            _aplicar_filtro_dono(
                supabase.table("lancamentos")
                .select("id, fatura_id, valor, tipo, subtipo, status, is_emprestimo, emprestimo_pessoa")
                .in_("fatura_id", fat_ids)
            ).execute().data
        ) or []
        for r in pgs:
            fid = r.get("fatura_id")
            if not fid:
                continue
            tp = str(r.get("tipo") or "")
            sub = str(r.get("subtipo") or "")
            st = str(r.get("status") or "")
            if tp in ("Transferência", "Transferencia") and sub == "Pagamento de Fatura" and st == "Pago":
                pagos[fid] = pagos.get(fid, 0.0) + float(r.get("valor") or 0)
            elif tp == "Despesa":
                desp_tot_por_fat[fid] = desp_tot_por_fat.get(fid, 0) + 1
                if st == "Pago":
                    desp_pagas_por_fat[fid] = desp_pagas_por_fat.get(fid, 0) + 1
                if bool(r.get("is_emprestimo")) and r.get("id"):
                    emp_origem_para_fat[str(r["id"])] = str(fid)

        if emp_origem_para_fat:
            try:
                q_reembs = (
                    supabase.table("lancamentos")
                    .select("emprestimo_origem_id, valor, emprestimo_pessoa, status")
                    .in_("emprestimo_origem_id", list(emp_origem_para_fat.keys()))
                    .eq("is_reembolso", True)
                    .eq("status", "Pendente")
                )
                reembs_fat = (_aplicar_filtro_dono(q_reembs).execute().data) or []
                for rb in reembs_fat:
                    orig_id = str(rb.get("emprestimo_origem_id") or "")
                    fid_rb = emp_origem_para_fat.get(orig_id)
                    if not fid_rb:
                        continue
                    reemb_pendente_por_fat[fid_rb] = round(
                        reemb_pendente_por_fat.get(fid_rb, 0.0) + float(rb.get("valor") or 0),
                        2,
                    )
                    p_nome = str(rb.get("emprestimo_pessoa") or "").strip()
                    if p_nome:
                        reemb_pessoas_por_fat.setdefault(fid_rb, []).append(p_nome)
            except Exception as ex_rb:
                print(f"[SupabaseClient] Aviso ao agregar reembolsos pendentes de faturas: {_sec.sanitizar_mensagem_log(ex_rb)}")
    for f in faturas:
        fid = f.get("id")
        f["valor_pago_parcial"] = pagos.get(fid, 0.0)
        tot_d = desp_tot_por_fat.get(fid, 0)
        f["todas_despesas_pagas"] = (tot_d > 0 and desp_pagas_por_fat.get(fid, 0) == tot_d)
        f["reembolso_pendente"] = round(reemb_pendente_por_fat.get(fid, 0.0), 2)
        f["reembolso_pessoas"] = list(dict.fromkeys(reemb_pessoas_por_fat.get(fid, [])))
    resultado = []
    for b in boxes:
        fs = [f for f in faturas if f["cartao_id"] == b.get("cartao_id")]
        ms = [m for m in movs if m["caixinha_id"] == b["id"]]
        b["faturas"], b["movimentos"] = fs, ms
        b["situacao"] = DF.calcular_situacao(fs, ms, mes_ref=mes_ref, ano_ref=ano_ref)
        resultado.append(b)
    import copy as _cp
    salvar_cache("boxes_fatura", _cp.deepcopy(resultado), subchave=subchave, ttl=TTL_RESUMO_POTES)
    return resultado


def listar_cartoes_sem_box_fatura(
    boxes_existentes: list[dict] | None = None,
    forcar_atualizacao: bool = False,
) -> list[dict]:
    """Cartões ativos sem box de fatura (alimenta o banner de sugestão) reutilizando caches da sessão."""
    from core import dembox_fatura as DF
    cartoes = listar_cartoes(forcar_atualizacao=forcar_atualizacao) or []
    boxes = boxes_existentes if boxes_existentes is not None else listar_boxes_fatura(forcar_atualizacao=forcar_atualizacao)
    return DF.cartoes_sem_box(cartoes, boxes)


def criar_box_fatura(cartao_id: str) -> dict:
    """Cria o box vinculado a UM cartão. conta_id/pote_id ficam NULL de propósito:
    com conta_id NULL o trigger de provisões não gera nenhum lançamento."""
    cartao = obter_cartao(cartao_id)
    if not cartao:
        raise ValueError("Cartão não encontrado.")
    uid = _exigir_user_id()
    payload = {
        "user_id": uid,
        "nome": f"Fatura {cartao.get('nome', 'Cartão')}",
        "valor_meta": 0,
        "tipo_box": "fatura",
        "cartao_id": str(cartao_id),
        "membro_id": cartao.get("membro_id"),
        "cor": cartao.get("cor") or "#8B5CF6",
        "icone": "credit_card",
        "tipo_provisao": "despesa",
    }
    try:
        resp = supabase.table("caixinhas_teto").insert(payload).execute()
    except Exception as ex:
        raise ValueError(_msg_erro_rpc(ex))
    invalidar_cache("caixinhas")
    invalidar_cache("resumo_caixinhas")
    return (resp.data or [{}])[0]


def _rpc_box_fatura(nome: str, params: dict) -> dict:
    try:
        resp = supabase.rpc(nome, params).execute()
    except Exception as ex:
        raise ValueError(_msg_erro_rpc(ex))
    return resp.data or {}


def aportar_box_fatura(
    caixinha_id: str,
    valor: float,
    data: str | None = None,
    agendado: bool = False,
    conta_id: str | None = None,
) -> dict:
    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor do aporte")
    dt_ok = _sec.validar_data_iso(str(data)[:10], obrigatorio=True, nome_campo="Data") if data else None
    res = _rpc_box_fatura("dembox_fatura_registrar", {
        "p_caixinha_id": str(caixinha_id),
        "p_tipo": "aporte",
        "p_valor": val,
        "p_data": dt_ok,
        "p_status": "pendente" if agendado else "efetivado",
        "p_descricao": "Aporte agendado" if agendado else "Reserva DemBox Fatura",
        "p_conta_id": str(conta_id) if conta_id else None,
    })
    for tipo in ("contas", "lancamentos", "caixinhas", "resumo_caixinhas", "dashboard"):
        invalidar_cache(tipo)
    return res


def retirar_box_fatura(
    caixinha_id: str,
    valor: float,
    conta_id: str | None = None,
) -> dict:
    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor do resgate")
    res = _rpc_box_fatura("dembox_fatura_registrar", {
        "p_caixinha_id": str(caixinha_id),
        "p_tipo": "retirada",
        "p_valor": val,
        "p_data": None,
        "p_status": "efetivado",
        "p_descricao": "Resgate DemBox Fatura",
        "p_conta_id": str(conta_id) if conta_id else None,
    })
    for tipo in ("contas", "lancamentos", "caixinhas", "resumo_caixinhas", "dashboard"):
        invalidar_cache(tipo)
    return res


def mover_entre_boxes_fatura(origem_id: str, destino_id: str, valor: float) -> dict:
    if not origem_id or not destino_id:
        raise ValueError("Informe o box de origem e o box de destino.")
    if str(origem_id).strip() == str(destino_id).strip():
        raise ValueError("O box de origem e o box de destino não podem ser iguais.")
    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor da transferência")
    res = _rpc_box_fatura("dembox_fatura_transferir", {
        "p_origem": str(origem_id), "p_destino": str(destino_id), "p_valor": val,
    })
    for tipo in ("caixinhas", "resumo_caixinhas", "dashboard"):
        invalidar_cache(tipo)
    return res


def pagar_fatura_box(caixinha_id: str, fatura_id: str, conta_id: str, valor: float, data: str | None = None) -> dict:
    val = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor do pagamento")
    dt_ok = _sec.validar_data_iso(str(data)[:10], obrigatorio=True, nome_campo="Data do pagamento") if data else None
    res = _rpc_box_fatura("dembox_fatura_pagar", {
        "p_caixinha_id": str(caixinha_id), "p_fatura_id": str(fatura_id),
        "p_conta_id": str(conta_id), "p_valor": val, "p_data": dt_ok,
    })
    for tipo in ("contas", "cartoes", "lancamentos", "faturas", "caixinhas", "resumo_caixinhas", "dashboard"):
        invalidar_cache(tipo)
    return res


# =============================================================================
# PERFIS DE TRABALHO (migration 043) — Wrappers de Cache e RPCs (Anti-Cache Poisoning)
# Regra crítica: NUNCA gravar fallback vazio em _CACHE_RAM em caso de exceção.
# =============================================================================

def invalidar_cache_trabalho() -> None:
    """Invalida os caches em RAM de Perfis de Trabalho, Fontes, Painel e Resumo."""
    invalidar_cache("perfis_trabalho")


def listar_perfis_trabalho_cache(
    membro_id: str | None = None,
    apenas_ativos: bool = True,
    forcar_atualizacao: bool = False,
) -> list[dict]:
    """
    Lista perfis de trabalho com cache RAM leve (usado por Seletor, Voz e TrabalhoService).
    Nunca grava cache vazio em caso de exceção (previne cache poisoning).
    """
    subchave = f"{membro_id or 'todos'}|{1 if apenas_ativos else 0}"
    if not forcar_atualizacao:
        cached = obter_cache("perfis_trabalho", subchave=subchave)
        if cached is not None:
            return [dict(item) for item in cached]

    try:
        query = _aplicar_filtro_dono(supabase.table("perfis_trabalho").select("*"))
        if membro_id:
            query = query.eq("membro_id", str(membro_id))
        if apenas_ativos:
            query = query.eq("ativo", True)
        resp = query.order("criado_em").execute()
        dados = list(resp.data or [])
        salvar_cache("perfis_trabalho", dados, subchave=subchave, ttl=TTL_CADASTROS_BASE)
        return [dict(item) for item in dados]
    except Exception as ex:
        print(f"[Supabase] Aviso ao listar perfis_trabalho (cache não gravado): {_sec.sanitizar_mensagem_log(ex)}")
        return []


def obter_painel_trabalho_periodo_rpc(
    perfil_trabalho_id: str,
    data_inicio: str,
    data_fim: str,
    forcar_atualizacao: bool = False,
) -> dict:
    """
    Chama a RPC `get_painel_trabalho_periodo` com cache curto em RAM.
    Em caso de exceção RPC, NÃO grava fallback vazio no cache e propaga o erro.
    """
    subchave = f"{perfil_trabalho_id}|{data_inicio}|{data_fim}"
    if not forcar_atualizacao:
        cached = obter_cache("trabalho_painel", subchave=subchave)
        if cached is not None:
            return dict(cached)

    resp = supabase.rpc(
        "get_painel_trabalho_periodo",
        {
            "p_perfil_trabalho_id": str(perfil_trabalho_id),
            "p_data_inicio": str(data_inicio),
            "p_data_fim": str(data_fim),
        },
    ).execute()
    dados = resp.data if isinstance(resp.data, dict) else {}
    salvar_cache("trabalho_painel", dados, subchave=subchave, ttl=TTL_RESUMO_POTES)
    return dict(dados)


def obter_resumo_trabalho_dashboard_rpc(
    data_inicio: str,
    data_fim: str,
    forcar_atualizacao: bool = False,
) -> dict:
    """
    Chama a RPC `get_resumo_trabalho_dashboard` com cache curto em RAM.
    Em caso de exceção RPC, NÃO grava fallback vazio no cache e propaga o erro.
    """
    subchave = f"{data_inicio}|{data_fim}"
    if not forcar_atualizacao:
        cached = obter_cache("trabalho_dashboard", subchave=subchave)
        if cached is not None:
            return dict(cached)

    resp = supabase.rpc(
        "get_resumo_trabalho_dashboard",
        {
            "p_data_inicio": str(data_inicio),
            "p_data_fim": str(data_fim),
        },
    ).execute()
    dados = resp.data if isinstance(resp.data, dict) else {}
    salvar_cache("trabalho_dashboard", dados, subchave=subchave, ttl=TTL_RESUMO_POTES)
    return dict(dados)


def confirmar_repasse_trabalho_rpc(
    lancamento_id: str,
    data_recebimento: str | None = None,
    conta_id: str | None = None,
) -> dict:
    """
    Efetiva um repasse pendente (Pendente -> Pago) via RPC `confirmar_repasse_trabalho`
    e invalida os caches afetados.
    """
    params: dict[str, Any] = {"p_lancamento_id": str(lancamento_id)}
    if data_recebimento:
        params["p_data_recebimento"] = str(data_recebimento)
    if conta_id:
        params["p_conta_id"] = str(conta_id)

    try:
        resp = supabase.rpc("confirmar_repasse_trabalho", params).execute()
    except Exception as ex:
        raise ValueError(_msg_erro_rpc(ex))

    for tipo_cache in ("lancamentos", "contas", "potes_resumo", "dashboard", "calendario", "perfis_trabalho"):
        invalidar_cache(tipo_cache)
    return resp.data if isinstance(resp.data, dict) else {"lancamento_id": str(lancamento_id), "status": "Pago"}


# =============================================================================
# EMPRÉSTIMO A TERCEIROS & REEMBOLSOS AUTOMÁTICOS (migration 051)
# =============================================================================

def listar_pessoas_emprestimo() -> list[str]:
    """
    Retorna a lista deduplicada de nomes de terceiros já utilizados em empréstimos
    ou reembolsos do usuário atual (ordenados dos mais recentes para os mais antigos).
    """
    from core.emprestimos import normalizar_pessoa_emprestimo

    try:
        q = (
            supabase.table("lancamentos")
            .select("emprestimo_pessoa")
            .not_.is_("emprestimo_pessoa", "null")
            .order("criado_em", desc=True)
            .limit(200)
        )
        rows = (_aplicar_filtro_dono(q).execute().data) or []
    except Exception as ex:
        print(f"[SupabaseClient] Aviso em listar_pessoas_emprestimo: {_sec.sanitizar_mensagem_log(ex)}")
        return []

    vistas: set[str] = set()
    nomes: list[str] = []
    for r in rows:
        nome = normalizar_pessoa_emprestimo(r.get("emprestimo_pessoa"))
        if not nome:
            continue
        chave = nome.casefold()
        if chave not in vistas:
            vistas.add(chave)
            nomes.append(nome)
    return nomes


def obter_resumo_emprestimos_relatorio(
    data_inicio: str | None = None,
    data_fim: str | None = None,
) -> dict:
    """
    Retorna o consolidado de Empréstimos & Reembolsos para a seção de Relatórios,
    agrupado por pessoa (`core.emprestimos.agrupar_emprestimos_por_pessoa`).
    """
    from core.emprestimos import agrupar_emprestimos_por_pessoa

    try:
        q = (
            supabase.table("lancamentos")
            .select(
                "id, descricao, valor, data, data_vencimento, data_pagamento, status, "
                "is_reembolso, emprestimo_pessoa, emprestimo_origem_id, "
                "parcela_atual, total_parcelas, conta_id"
            )
            .eq("is_reembolso", True)
            .order("data_vencimento")
        )
        rows = (_aplicar_filtro_dono(q).execute().data) or []
        return agrupar_emprestimos_por_pessoa(rows, data_inicio=data_inicio, data_fim=data_fim)
    except Exception as ex:
        print(f"[SupabaseClient] Aviso em obter_resumo_emprestimos_relatorio: {_sec.sanitizar_mensagem_log(ex)}")
        return {
            "total_a_receber": 0.0,
            "qtd_pendentes": 0,
            "recebido_no_periodo": 0.0,
            "qtd_recebidos_periodo": 0,
            "pessoas": [],
        }


# =============================================================================
# PLANO DE ONDAS & DEMBOX PONTE DE ONDA (migration 052)
# =============================================================================

def _clamp_dias_ponte_db(dias: int | None, padrao: int = 3) -> int:
    try:
        v = int(dias if dias is not None else padrao)
    except (TypeError, ValueError):
        v = padrao
    return max(1, min(5, v))


def obter_ondas_config_mes(
    ano: int,
    mes: int,
    page=None,
    forcar_atualizacao: bool = False,
) -> dict:
    """
    Lê a configuração mensal do Plano de Ondas (alocações manuais e Ponte da Virada)
    na tabela public.ondas_config_mensal com fallback seguro para storage/page.session.
    """
    from core import storage as _storage

    a = int(ano)
    m = max(1, min(12, int(mes)))
    sub_k = f"{a:04d}_{m:02d}"

    if not forcar_atualizacao:
        cached = obter_cache("ondas_config", subchave=sub_k)
        if isinstance(cached, dict):
            return {
                "ano": a,
                "mes": m,
                "alocacoes_manuais": dict(cached.get("alocacoes_manuais") or {}),
                "ponte_virada_ativa": bool(cached.get("ponte_virada_ativa", False)),
                "ponte_virada_dias": _clamp_dias_ponte_db(cached.get("ponte_virada_dias", 3)),
                "origem": cached.get("origem", "cache"),
            }

    user = usuario_atual()
    uid = str(user.id) if user and getattr(user, "id", None) else None
    local_cfg = _storage.obter_ondas_config_local(page, a, m, user_id=uid)

    try:
        q = (
            supabase.table("ondas_config_mensal")
            .select("alocacoes_manuais, ponte_virada_ativa, ponte_virada_dias")
            .eq("ano", a)
            .eq("mes", m)
            .limit(1)
        )
        rows = (_aplicar_filtro_dono(q).execute().data) or []
        if rows:
            row = rows[0]
            alocs = row.get("alocacoes_manuais")
            res = {
                "ano": a,
                "mes": m,
                "alocacoes_manuais": dict(alocs) if isinstance(alocs, dict) else {},
                "ponte_virada_ativa": bool(row.get("ponte_virada_ativa", False)),
                "ponte_virada_dias": _clamp_dias_ponte_db(row.get("ponte_virada_dias", 3)),
                "origem": "supabase",
            }
            _storage.salvar_ondas_config_local_sync(
                page,
                a,
                m,
                alocacoes_manuais=res["alocacoes_manuais"],
                ponte_virada_ativa=res["ponte_virada_ativa"],
                ponte_virada_dias=res["ponte_virada_dias"],
                user_id=uid,
            )
            salvar_cache("ondas_config", res, subchave=sub_k, ttl=TTL_CADASTROS_BASE)
            return res
    except Exception as ex:
        print(f"[SupabaseClient] Aviso em obter_ondas_config_mes (usando fallback local): {_sec.sanitizar_mensagem_log(ex)}")

    res_local = {
        "ano": a,
        "mes": m,
        "alocacoes_manuais": dict(local_cfg.get("alocacoes_manuais") or {}),
        "ponte_virada_ativa": bool(local_cfg.get("ponte_virada_ativa", False)),
        "ponte_virada_dias": _clamp_dias_ponte_db(local_cfg.get("ponte_virada_dias", 3)),
        "origem": "local",
    }
    salvar_cache("ondas_config", res_local, subchave=sub_k, ttl=TTL_CADASTROS_BASE)
    return res_local


def salvar_ondas_config_mes(
    ano: int,
    mes: int,
    alocacoes_manuais: dict | None = None,
    ponte_virada_ativa: bool | None = None,
    ponte_virada_dias: int | None = None,
    page=None,
) -> dict:
    """
    Salva (upsert idempotente) a configuração mensal do Plano de Ondas em
    public.ondas_config_mensal com fallback seguro para storage/page.session.
    """
    from datetime import datetime, timezone
    from core import storage as _storage

    a = int(ano)
    m = max(1, min(12, int(mes)))
    sub_k = f"{a:04d}_{m:02d}"

    atual = obter_ondas_config_mes(a, m, page=page, forcar_atualizacao=False)
    novas_alocs = (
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
        _clamp_dias_ponte_db(ponte_virada_dias)
        if ponte_virada_dias is not None
        else _clamp_dias_ponte_db(atual.get("ponte_virada_dias", 3))
    )

    user = usuario_atual()
    uid = str(user.id) if user and getattr(user, "id", None) else None

    _storage.salvar_ondas_config_local_sync(
        page,
        a,
        m,
        alocacoes_manuais=novas_alocs,
        ponte_virada_ativa=nova_ativa,
        ponte_virada_dias=novos_dias,
        user_id=uid,
    )

    origem = "local"
    if uid:
        payload = {
            "user_id": uid,
            "ano": a,
            "mes": m,
            "alocacoes_manuais": novas_alocs,
            "ponte_virada_ativa": nova_ativa,
            "ponte_virada_dias": novos_dias,
            "atualizado_em": datetime.now(timezone.utc).isoformat(),
        }
        try:
            supabase.table("ondas_config_mensal").upsert(
                payload, on_conflict="user_id,ano,mes"
            ).execute()
            origem = "supabase"
        except Exception as ex:
            print(f"[SupabaseClient] Aviso em salvar_ondas_config_mes (mantido no fallback local): {_sec.sanitizar_mensagem_log(ex)}")

    res = {
        "ano": a,
        "mes": m,
        "alocacoes_manuais": novas_alocs,
        "ponte_virada_ativa": nova_ativa,
        "ponte_virada_dias": novos_dias,
        "origem": origem,
    }
    invalidar_cache("ondas_config")
    salvar_cache("ondas_config", res, subchave=sub_k, ttl=TTL_CADASTROS_BASE)
    return res


def garantir_dembox_ponte(
    ano: int,
    mes: int,
    onda_destino_id: str,
    label_data: str,
    valor: float,
    conta_id: str | None = None,
    data_aporte: str | None = None,
) -> dict:
    """
    Cria (de forma 100% idempotente) ou reutiliza a DemBox Ponte de Onda para a onda alvo
    e injeta imediatamente o aporte com status='Pago'.

    Identificação canônica:
      origem_sistema = f"ponte_onda:{ano:04d}-{mes:02d}:{onda_destino_id}"
      nome = f"Ponte · Onda {label_data}"
    """
    from datetime import date as _date

    try:
        v = _validar_valor_payload(valor, permitir_zero=False, permitir_negativo=False, nome_campo="Valor da reserva")
    except ValueError as ex_v:
        return {"sucesso": False, "erro": str(ex_v)}

    a = int(ano)
    m = max(1, min(12, int(mes)))
    oid = str(onda_destino_id or "").strip()
    lbl = str(label_data or "").strip() or f"{m:02d}/{a}"
    chave_origem = f"ponte_onda:{a:04d}-{m:02d}:{oid}"
    nome_ponte = f"Ponte · Onda {lbl}"
    dt_aporte = str(data_aporte or _date.today().isoformat())[:10]

    existente = None
    suporta_origem_sistema = True

    # 1. Busca idempotente por origem_sistema
    try:
        q = (
            supabase.table("caixinhas_teto")
            .select("*")
            .eq("ativo", True)
            .eq("origem_sistema", chave_origem)
            .limit(1)
        )
        rows = (_aplicar_filtro_dono(q).execute().data) or []
        if rows:
            existente = rows[0]
    except Exception:
        suporta_origem_sistema = False

    # 2. Fallback de busca por nome canônico
    if not existente:
        try:
            q_nome = (
                supabase.table("caixinhas_teto")
                .select("*")
                .eq("ativo", True)
                .eq("nome", nome_ponte)
                .limit(1)
            )
            rows_n = (_aplicar_filtro_dono(q_nome).execute().data) or []
            if rows_n:
                existente = rows_n[0]
        except Exception as ex_n:
            print(f"[SupabaseClient] Aviso busca fallback DemBox Ponte: {_sec.sanitizar_mensagem_log(ex_n)}")

    criada = False
    if not existente:
        dados_criacao = {
            "nome": nome_ponte,
            "valor_meta": v,
            "modalidade": "provisao_mensal",
            "tipo_box": "padrao",
            "recorrente": False,
            "icone": "savings",
            "cor": "#0EA5E9",
            "conta_id": conta_id or None,
            "data_provisao": dt_aporte,
            "aporte_inicial": 0.0,
        }
        if suporta_origem_sistema:
            dados_criacao["origem_sistema"] = chave_origem

        try:
            existente = criar_caixinha(dados_criacao)
            criada = True
        except Exception:
            if "origem_sistema" in dados_criacao:
                dados_criacao.pop("origem_sistema", None)
                existente = criar_caixinha(dados_criacao)
                criada = True
            else:
                raise
    else:
        cid_ex = str(existente.get("id") or "")
        meta_atual = float(existente.get("valor_meta") or 0.0)
        saldo_atual = float(existente.get("saldo_atual") or 0.0)
        nova_meta = round(max(meta_atual, saldo_atual + v), 2)
        upd = {}
        if nova_meta > meta_atual + 0.005:
            upd["valor_meta"] = nova_meta
        if suporta_origem_sistema and not existente.get("origem_sistema"):
            upd["origem_sistema"] = chave_origem
        if upd and cid_ex:
            try:
                atualizar_caixinha(cid_ex, upd)
            except Exception:
                pass

    cid = str((existente or {}).get("id") or "")
    if not cid:
        return {"sucesso": False, "erro": "Não foi possível criar ou localizar a DemBox Ponte."}

    res_aporte = injetar_saldo_caixinha(
        caixinha_id=cid,
        valor=v,
        descricao=f"Reserva Ponte · Onda {lbl}",
        conta_id=conta_id,
        data_aporte=dt_aporte,
        gerar_despesa=True,
        status="Pago",
    )
    if isinstance(res_aporte, dict) and res_aporte.get("erro"):
        return {
            "sucesso": False,
            "erro": str(res_aporte.get("erro")),
            "caixinha_id": cid,
            "criada": criada,
        }

    for tipo_cache in ("caixinhas", "resumo_caixinhas", "dashboard", "calendario", "potes_resumo", "ondas_config"):
        invalidar_cache(tipo_cache)

    cx_final = obter_caixinha(cid) or existente
    return {
        "sucesso": True,
        "criada": criada,
        "caixinha_id": cid,
        "origem_sistema": chave_origem,
        "nome": nome_ponte,
        "valor_aportado": v,
        "resultado_aporte": res_aporte,
        "caixinha": cx_final,
    }


def obter_balanco_ultimos_meses(
    meses: int = 12,
    mes_ref: int | None = None,
    ano_ref: int | None = None,
) -> list[dict]:
    """
    Retorna o histórico financeiro mensal real (3M, 6M ou 1A/12M) isolado pelo
    usuário e membro ativo (`_aplicar_filtro_dono`).
    Formato compatível com `obter_balanco_6_meses`:
    `[{mes, ano, label, receitas, despesas, saldo}]` ordenado do mais antigo ao mais recente.
    """
    qtd = max(1, min(24, int(meses or 6)))
    import calendar as _calendar
    from datetime import date as _date

    hoje_d = _date.today()
    m_fim = max(1, min(12, int(mes_ref or hoje_d.month)))
    a_fim = int(ano_ref or hoje_d.year)

    subchave_bal = f"{_visao_cache_key()}|{qtd}|{a_fim:04d}-{m_fim:02d}"
    cached_bal = obter_cache("balanco_meses", subchave=subchave_bal)
    if isinstance(cached_bal, list):
        return [dict(item) for item in cached_bal]

    meses_abrev = ("Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")
    slots: list[tuple[int, int]] = []
    a_cur, m_cur = a_fim, m_fim
    for _ in range(qtd):
        slots.append((a_cur, m_cur))
        m_cur -= 1
        if m_cur < 1:
            m_cur = 12
            a_cur -= 1
    slots.reverse()

    a_ini, m_ini = slots[0]
    ult_dia_fim = _calendar.monthrange(a_fim, m_fim)[1]
    dt_ini_iso = f"{a_ini:04d}-{m_ini:02d}-01"
    dt_fim_iso = f"{a_fim:04d}-{m_fim:02d}-{ult_dia_fim:02d}"

    mapa: dict[tuple[int, int], dict] = {
        (a_s, m_s): {
            "mes": m_s,
            "ano": a_s,
            "label": f"{meses_abrev[m_s - 1]}/{str(a_s)[2:]}",
            "receitas": 0.0,
            "despesas": 0.0,
            "saldo": 0.0,
        }
        for a_s, m_s in slots
    }

    try:
        q = (
            supabase.table("lancamentos")
            .select("data, tipo, subtipo, forma_movimentacao, valor, status")
            .gte("data", dt_ini_iso)
            .lte("data", dt_fim_iso)
        )
        rows = (_aplicar_filtro_dono(q).execute().data) or []
        for r in rows:
            if not isinstance(r, dict):
                continue
            dt_s = str(r.get("data") or "")[:10]
            if len(dt_s) < 7:
                continue
            try:
                aa = int(dt_s[:4])
                mm = int(dt_s[5:7])
            except (TypeError, ValueError):
                continue
            item = mapa.get((aa, mm))
            if item is None:
                continue
            forma = str(r.get("forma_movimentacao") or "").strip().lower()
            subtipo = str(r.get("subtipo") or "").strip().lower()
            if "transfer" in forma or subtipo == "consumo caixinha":
                continue
            val = float(r.get("valor") or 0.0)
            if val <= 0.0:
                continue
            tipo = str(r.get("tipo") or "").strip().lower()
            if tipo == "receita":
                item["receitas"] = round(item["receitas"] + val, 2)
            elif tipo == "despesa":
                item["despesas"] = round(item["despesas"] + val, 2)

        for item in mapa.values():
            item["saldo"] = round(item["receitas"] - item["despesas"], 2)
        saida_bal = [mapa[k] for k in slots]
        salvar_cache("balanco_meses", [dict(x) for x in saida_bal], subchave=subchave_bal, ttl=180.0)
        return saida_bal
    except Exception:
        try:
            b6 = obter_balanco_6_meses() or []
            if isinstance(b6, list) and b6:
                return b6[-qtd:]
        except Exception:
            pass
        return [mapa[k] for k in slots]


# =============================================================================
# RELATÓRIOS & AUDITORIA — CONSULTA UNIFICADA E AÇÕES EM LOTE (FASE 1)
# =============================================================================
def _iso_data_relatorio(valor: Any) -> str:
    if hasattr(valor, "isoformat"):
        return str(valor.isoformat())[:10]
    return str(valor or "").strip()[:10]


def obter_lancamentos_auditoria_periodo(
    data_inicio: Any,
    data_fim: Any,
    filtros: dict | None = None,
    incluir_transferencias_demboxes: bool = False,
    limite: int = 500,
) -> list[dict]:
    """
    Consulta lançamentos do período para a tela Relatórios & Auditoria reutilizando
    `obter_relatorio_lancamentos` (preserva joins, competência de fatura e contexto
    de `membro_id` / `fn_membro_visivel`).

    Quando `incluir_transferencias_demboxes=False`:
      - Oculta consumos internos neutros de DemBox (`tratamento_box='ocultar_neutros'`)
      - Retorna apenas Receitas e Despesas (a menos que `filtros['tipo']` peça outro tipo).
    Quando `incluir_transferencias_demboxes=True`:
      - Remove `tratamento_box='ocultar_neutros'` para trazer também consumos de DemBox
      - Faz segunda passagem mesclada para `tipo='Transferência'` (quando `filtros['tipo']`
        não restringir explicitamente a Receita/Despesa), deduplicada por `id`.
    """
    dt_ini = _iso_data_relatorio(data_inicio)
    dt_fim = _iso_data_relatorio(data_fim)
    lim = max(1, min(2000, int(limite or 500)))

    f_base: dict[str, Any] = dict(filtros or {})
    trat_atual = str(f_base.get("tratamento_box") or "").strip().lower()

    if incluir_transferencias_demboxes:
        if trat_atual in ("ocultar_neutros", "mostrar_todos", ""):
            f_base.pop("tratamento_box", None)
    else:
        if not trat_atual:
            f_base["tratamento_box"] = "ocultar_neutros"

    res_principal = obter_relatorio_lancamentos(
        dt_ini,
        dt_fim,
        filtros=f_base,
        limite=lim,
        offset=0,
    )
    itens_principais = list((res_principal or {}).get("lancamentos") or [])

    tipo_solicitado = str(f_base.get("tipo") or "").strip().lower()
    deve_buscar_transf = bool(
        incluir_transferencias_demboxes
        and not tipo_solicitado
    )

    if not deve_buscar_transf:
        return itens_principais

    f_transf = dict(f_base)
    f_transf["tipo"] = "Transferência"
    f_transf.pop("tratamento_box", None)
    res_transf = obter_relatorio_lancamentos(
        dt_ini,
        dt_fim,
        filtros=f_transf,
        limite=lim,
        offset=0,
    )
    itens_transf = list((res_transf or {}).get("lancamentos") or [])

    mesclados: list[dict] = []
    vistos: set[str] = set()
    for item in (*itens_principais, *itens_transf):
        if not isinstance(item, dict):
            continue
        lid = str(item.get("id") or "").strip()
        if lid:
            if lid in vistos:
                continue
            vistos.add(lid)
        mesclados.append(item)

    def _chave_ordem(it: dict) -> tuple[str, str, int]:
        dt_comp = str(
            (it.get("competencia_mes") if str(it.get("tipo") or "").lower().startswith("desp") else None)
            or it.get("data_vencimento")
            or it.get("data")
            or ""
        )[:10]
        dt_raw = str(it.get("data") or "")[:10]
        try:
            hr = int(it.get("hora") or 0)
        except (TypeError, ValueError):
            hr = 0
        return (dt_comp, dt_raw, hr)

    mesclados.sort(key=_chave_ordem, reverse=True)
    return mesclados[:lim]


async def obter_lancamentos_auditoria_periodo_async(
    data_inicio: Any,
    data_fim: Any,
    filtros: dict | None = None,
    incluir_transferencias_demboxes: bool = False,
    limite: int = 500,
) -> list[dict]:
    return await asyncio.to_thread(
        obter_lancamentos_auditoria_periodo,
        data_inicio,
        data_fim,
        filtros,
        incluir_transferencias_demboxes,
        limite,
    )


def atualizar_status_lancamentos_lote(
    lancamento_ids: list[str],
    novo_status: str = "Pago",
    lancamentos_contexto: list[dict] | None = None,
) -> dict:
    """
    Atualiza em lote o status (`'Pago'` | `'Pendente'`) dos lançamentos elegíveis.
    TRAVAS DE SEGURANÇA E CONTABILIDADE OBRIGATÓRIAS:
      - Teto de lote (<= 200 IDs por chamada).
      - Ownership e trava de cartão verificados SEMPRE no banco com `_aplicar_filtro_dono`
        (nunca confia em `lancamentos_contexto` vindo da UI; falha fechado em erro).
      - Compras vinculadas a cartão de crédito / fatura (`cartao_id` ou `fatura_id`)
        NUNCA são marcadas como `Pago` individualmente.
    """
    st_norm = str(novo_status or "Pago").strip().lower()
    if st_norm in ("pago", "pagos"):
        status_canon = "Pago"
    elif st_norm in ("pendente", "pendentes"):
        status_canon = "Pendente"
    else:
        raise ValueError(f"Status inválido para atualização em lote: {novo_status!r}")

    ids_unicos: list[str] = []
    vistos: set[str] = set()
    for raw_id in lancamento_ids or []:
        sid = str(raw_id or "").strip()
        if sid and sid not in vistos:
            vistos.add(sid)
            ids_unicos.append(sid)

    if len(ids_unicos) > _MAX_LOTE_LANCAMENTOS:
        raise ValueError(f"Limite máximo de {_MAX_LOTE_LANCAMENTOS} lançamentos por operação em lote.")

    if not ids_unicos:
        return {
            "sucesso": True,
            "novo_status": status_canon,
            "atualizados": 0,
            "ids_atualizados": [],
            "ignorados_cartao": [],
            "mensagem": "Nenhum lançamento selecionado.",
        }

    # Verificação autoritativa no banco (nunca confia em `lancamentos_contexto` da UI; fail-closed)
    q_chk = (
        supabase.table("lancamentos")
        .select("id, cartao_id, fatura_id, status")
        .in_("id", ids_unicos)
    )
    rows_chk = (_aplicar_filtro_dono(q_chk).execute().data) or []
    mapa_db: dict[str, dict] = {
        str(r["id"]): r for r in rows_chk if isinstance(r, dict) and r.get("id")
    }

    elegiveis: list[str] = []
    ignorados_cartao: list[str] = []
    for sid in ids_unicos:
        info = mapa_db.get(sid)
        if not info:
            continue
        if str(info.get("cartao_id") or "").strip() or str(info.get("fatura_id") or "").strip():
            ignorados_cartao.append(sid)
        else:
            elegiveis.append(sid)

    if not elegiveis:
        msg_vazio = (
            "Compras no cartão só mudam para Pago quando a fatura for liquidada."
            if ignorados_cartao
            else "Nenhum lançamento autorizado encontrado para atualização."
        )
        return {
            "sucesso": True,
            "novo_status": status_canon,
            "atualizados": 0,
            "ids_atualizados": [],
            "ignorados_cartao": ignorados_cartao,
            "mensagem": msg_vazio,
        }

    payload_upd = _sanitizar_payload_update({"status": status_canon})
    q_upd = supabase.table("lancamentos").update(payload_upd).in_("id", elegiveis)
    resp_upd = _aplicar_filtro_dono(q_upd).execute()
    rows_upd = (resp_upd.data if (resp_upd and isinstance(resp_upd.data, list)) else None)
    ids_confirmados = (
        [str(r["id"]) for r in rows_upd if isinstance(r, dict) and r.get("id")]
        if rows_upd is not None
        else list(elegiveis)
    )

    for tipo_cache in (
        "lancamentos",
        "cartoes",
        "faturas",
        "contas",
        "caixinhas",
        "resumo_caixinhas",
        "potes_resumo",
        "dashboard",
        "calendario",
    ):
        invalidar_cache(tipo_cache)

    msg = f"{len(ids_confirmados)} lançamento(s) atualizado(s) para {status_canon}."
    if ignorados_cartao:
        msg += f" {len(ignorados_cartao)} item(ns) de cartão ignorado(s) (liquide pela fatura)."

    return {
        "sucesso": True,
        "novo_status": status_canon,
        "atualizados": len(ids_confirmados),
        "ids_atualizados": ids_confirmados,
        "ignorados_cartao": ignorados_cartao,
        "mensagem": msg,
    }


async def atualizar_status_lancamentos_lote_async(
    lancamento_ids: list[str],
    novo_status: str = "Pago",
    lancamentos_contexto: list[dict] | None = None,
) -> dict:
    return await asyncio.to_thread(
        atualizar_status_lancamentos_lote,
        lancamento_ids,
        novo_status,
        lancamentos_contexto,
    )


def atualizar_pote_lancamentos_lote(
    lancamento_ids: list[str],
    pote_id: str | None,
    potes: list[dict] | None = None,
) -> dict:
    """
    Reclassifica em lote o Pote Financeiro de múltiplos lançamentos,
    sincronizando obrigatoriamente a coluna `regra` via `core.potes.obter_regra_pote`.
    Aplica limite de lote, validação de pertencimento do pote ao usuário e filtro de dono.
    """
    ids_unicos: list[str] = []
    vistos: set[str] = set()
    for raw_id in lancamento_ids or []:
        sid = str(raw_id or "").strip()
        if sid and sid not in vistos:
            vistos.add(sid)
            ids_unicos.append(sid)

    if len(ids_unicos) > _MAX_LOTE_LANCAMENTOS:
        raise ValueError(f"Limite máximo de {_MAX_LOTE_LANCAMENTOS} lançamentos por operação em lote.")

    pid_norm = str(pote_id).strip() if pote_id is not None and str(pote_id).strip() else None

    if not ids_unicos:
        return {
            "sucesso": True,
            "pote_id": pid_norm,
            "regra": None,
            "atualizados": 0,
            "ids_atualizados": [],
            "mensagem": "Nenhum lançamento selecionado.",
        }

    regra_resolvida: str | None = None
    if pid_norm:
        from core.potes import obter_regra_pote

        potes_ref = potes
        if potes_ref is None:
            potes_ref = listar_potes() or []
        ids_potes_validos = {
            str(p.get("id")).strip()
            for p in (potes_ref or [])
            if isinstance(p, dict) and p.get("id")
        }
        if ids_potes_validos and pid_norm not in ids_potes_validos:
            raise PermissionError("Pote selecionado não pertence ao usuário autenticado.")
        regra_resolvida = obter_regra_pote(pid_norm, potes_ref)

    payload_in: dict[str, Any] = {"pote_id": pid_norm, "regra": regra_resolvida}
    _sanitizar_regra_lancamento(payload_in)
    payload_upd = _sanitizar_payload_update(payload_in)

    q_upd = supabase.table("lancamentos").update(payload_upd).in_("id", ids_unicos)
    resp_upd = _aplicar_filtro_dono(q_upd).execute()
    rows_upd = (resp_upd.data if (resp_upd and isinstance(resp_upd.data, list)) else None)
    ids_confirmados = (
        [str(r["id"]) for r in rows_upd if isinstance(r, dict) and r.get("id")]
        if rows_upd is not None
        else list(ids_unicos)
    )

    for tipo_cache in (
        "lancamentos",
        "potes_resumo",
        "dashboard",
        "calendario",
        "caixinhas",
        "resumo_caixinhas",
    ):
        invalidar_cache(tipo_cache)

    return {
        "sucesso": True,
        "pote_id": pid_norm,
        "regra": payload_upd.get("regra"),
        "atualizados": len(ids_confirmados),
        "ids_atualizados": ids_confirmados,
        "mensagem": f"Pote atualizado em {len(ids_confirmados)} lançamento(s).",
    }


async def atualizar_pote_lancamentos_lote_async(
    lancamento_ids: list[str],
    pote_id: str | None,
    potes: list[dict] | None = None,
) -> dict:
    return await asyncio.to_thread(
        atualizar_pote_lancamentos_lote,
        lancamento_ids,
        pote_id,
        potes,
    )
