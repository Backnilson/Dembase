"""
=============================================================================
DemBase v3 — services/inbox_service.py
Serviço de Caixa de Entrada (Sininho / Inbox) e contexto leve para /voz V2.

Regras invioláveis:
  - `carregar_contexto_leve_voz()` carrega APENAS metadados leves em paralelo
    (contas, cartões, categorias, subcategorias, potes, DemBoxes, membros,
    perfis/fontes de trabalho e memória recente).
    NUNCA chama Dashboard, Calendário, Resumo dos 6 Potes ou Relatórios.
  - `salvar_rascunho_inbox()` e `salvar_lote_rascunhos_inbox()` gravam
    EXCLUSIVAMENTE em `public.lancamentos_inbox` com `status='pendente'`,
    sem tocar em `lancamentos`, contas, faturas, DemBoxes ou 6 Potes.
  - Leituras (`listar_inbox_pendentes`, `contar_inbox_pendentes`) degradam com
    segurança (retornam [] / 0) se a tabela ainda não existir ou houver falha
    de rede, nunca derrubando o header do app.
=============================================================================
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextvars
import re
import time
import unicodedata
from datetime import date
from typing import Any, Callable, Optional

from core import security as _sec
from services import supabase_client as db
from services.voice_ai.base import VoiceParseResult, VoiceUserContext

# Cache local leve em RAM (isolado por sessão Flet via core/security.py)
_INBOX_CACHE_TTL = 15.0  # segundos
_INBOX_CACHE: dict[str, Any] = _sec.SessionDictProxy("inbox_cache")


def _inbox_cache() -> dict[str, Any]:
    return _INBOX_CACHE


def invalidar_cache_inbox() -> None:
    """Invalida o cache local da Caixa de Entrada (Sininho) da sessão ativa."""
    with _sec.obter_sessao_ativa().lock:
        c = _inbox_cache()
        c["pendentes"] = None
        c["pendentes_expira"] = 0.0
        c["contagem"] = None
        c["contagem_expira"] = 0.0


def _obter_user_id() -> Optional[str]:
    try:
        user = db.usuario_atual()
        if user and getattr(user, "id", None):
            return str(user.id)
    except Exception:
        pass
    return None


def _garantir_cache_do_usuario(uid: Optional[str]) -> None:
    with _sec.obter_sessao_ativa().lock:
        c = _inbox_cache()
        if c.get("user_id") != uid:
            invalidar_cache_inbox()
            c["user_id"] = uid


def _norm_chave(texto: Any) -> str:
    s = unicodedata.normalize("NFKD", str(texto or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).lower().strip()


def _chamar_seguro(fn: Callable[[], Any], default: Any) -> Any:
    try:
        res = fn()
        return res if res is not None else default
    except Exception:
        return default


def _resumir_historico_recente(bruto: list[dict[str, Any]], limite: int = 25) -> list[dict[str, Any]]:
    """Extrai até `limite` padrões recentes únicos (por descrição normalizada) para memória de voz."""
    vistos: set[str] = set()
    saida: list[dict[str, Any]] = []
    for item in (bruto or []):
        if not isinstance(item, dict):
            continue
        desc = str(item.get("descricao") or "").strip()
        chave = _norm_chave(desc)
        if not chave or chave in vistos:
            continue
        vistos.add(chave)
        saida.append({
            "descricao": desc[:60],
            "tipo": item.get("tipo"),
            "forma_movimentacao": item.get("forma_movimentacao"),
            "categoria_id": item.get("categoria_id"),
            "subcategoria_id": item.get("subcategoria_id"),
            "conta_id": item.get("conta_id"),
            "cartao_id": item.get("cartao_id"),
            "caixinha_id": item.get("caixinha_id"),
            "pote_id": item.get("pote_id"),
            "perfil_trabalho_id": item.get("perfil_trabalho_id"),
            "fonte_trabalho_id": item.get("fonte_trabalho_id"),
        })
        if len(saida) >= limite:
            break
    return saida


def _carregar_fontes_dos_perfis(perfis_trabalho: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Carrega fontes/apps ativas vinculadas aos Perfis de Trabalho ativos em lote (sem N+1)."""
    ids_perfis = [
        str(p["id"]).strip()
        for p in (perfis_trabalho or [])
        if isinstance(p, dict) and p.get("id") and p.get("ativo") is not False
    ]
    if not ids_perfis:
        return []
    try:
        from services import trabalho_service as trab_svc
    except Exception:
        return []

    if len(ids_perfis) == 1:
        return list(_chamar_seguro(lambda: trab_svc.listar_fontes_trabalho(ids_perfis[0], apenas_ativos=True), []))

    # Busca em lote único (.in_) para eliminar N+1 quando há múltiplos perfis de trabalho
    fn_lote = getattr(trab_svc, "listar_fontes_trabalho_lote", None)
    if callable(fn_lote):
        res_lote = _chamar_seguro(lambda: fn_lote(ids_perfis, apenas_ativos=True), None)
        if isinstance(res_lote, list):
            return res_lote

    fontes: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(4, len(ids_perfis))) as pool:
        futs = [
            pool.submit(
                contextvars.copy_context().run,
                _chamar_seguro,
                lambda pid=pid: trab_svc.listar_fontes_trabalho(pid, apenas_ativos=True),
                [],
            )
            for pid in ids_perfis
        ]
        for fut in futs:
            fontes.extend(fut.result() or [])
    return fontes


def carregar_contexto_leve_voz() -> VoiceUserContext:
    """
    Carrega em paralelo exclusivamente os cadastros leves (já cacheados em RAM)
    + Perfis/Fontes de Trabalho + memória histórica recente para o motor de voz/IA.
    NUNCA aciona Dashboard, Calendário, Resumo de 6 Potes ou Relatórios.
    """
    tarefas: dict[str, Callable[[], Any]] = {
        "contas": lambda: db.listar_contas() or [],
        "cartoes": lambda: db.listar_cartoes() or [],
        "categorias": lambda: db.listar_categorias() or [],
        "subcategorias": lambda: db.listar_subcategorias() or [],
        "potes": lambda: db.listar_potes() or [],
        "caixinhas": lambda: db.listar_caixinhas_opcoes() or [],
        "membros": lambda: db.listar_membros() or [],
        "perfis_trabalho": lambda: db.listar_perfis_trabalho_cache(apenas_ativos=True) or [],
        "memoria_bruta": lambda: (
            db.obter_memoria_lancamentos() if hasattr(db, "obter_memoria_lancamentos") else []
        ),
    }

    resultados: dict[str, list[dict[str, Any]]] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futuros = {
            nome: pool.submit(contextvars.copy_context().run, _chamar_seguro, fn, [])
            for nome, fn in tarefas.items()
        }
        for nome, fut in futuros.items():
            resultados[nome] = list(fut.result() or [])

    perfis_trabalho = resultados.get("perfis_trabalho", [])
    fontes_trabalho = _carregar_fontes_dos_perfis(perfis_trabalho)
    historico_recente = _resumir_historico_recente(resultados.get("memoria_bruta", []), limite=25)

    return VoiceUserContext(
        contas=resultados.get("contas", []),
        cartoes=resultados.get("cartoes", []),
        categorias=resultados.get("categorias", []),
        subcategorias=resultados.get("subcategorias", []),
        potes=resultados.get("potes", []),
        caixinhas=resultados.get("caixinhas", []),
        membros=resultados.get("membros", []),
        perfis_trabalho=perfis_trabalho,
        fontes_trabalho=fontes_trabalho,
        historico_recente=historico_recente,
        data_referencia=date.today().isoformat(),
    )


def _montar_payload_inbox(
    uid: str,
    resultado: VoiceParseResult,
    origem: str = "voz",
) -> dict[str, Any]:
    transcricao = str(getattr(resultado, "transcricao", "") or "").strip()
    if not transcricao:
        dados_tmp = getattr(resultado, "dados_estruturados", None) or {}
        transcricao = str(dados_tmp.get("descricao") or "").strip()
    if not transcricao:
        raise ValueError("Transcrição vazia não pode ser salva na Caixa de Entrada.")

    dados_estruturados = dict(getattr(resultado, "dados_estruturados", None) or {})
    campos_faltantes = [
        str(c) for c in (getattr(resultado, "campos_faltantes", None) or []) if str(c).strip()
    ]
    avisos = [str(a) for a in (getattr(resultado, "avisos", None) or []) if str(a).strip()]
    completo = bool(getattr(resultado, "completo", False)) and len(campos_faltantes) == 0

    return {
        "user_id": uid,
        "transcricao": transcricao,
        "origem": str(origem or "voz").strip() or "voz",
        "status": "pendente",
        "dados_estruturados": dados_estruturados,
        "campos_faltantes": campos_faltantes,
        "avisos": avisos,
        "completo": completo,
    }


def salvar_rascunho_inbox(
    resultado: VoiceParseResult,
    origem: str = "voz",
) -> dict:
    """
    Persiste um rascunho validado na tabela `public.lancamentos_inbox` com
    `status='pendente'`. Não altera saldos, faturas, DemBoxes ou 6 Potes.
    """
    uid = _obter_user_id()
    if not uid:
        raise RuntimeError("Usuário não autenticado. Faça login para salvar na Caixa de Entrada.")

    payload = _montar_payload_inbox(uid, resultado, origem=origem)
    resp = db.supabase.table("lancamentos_inbox").insert(payload).execute()
    invalidar_cache_inbox()

    if resp.data and isinstance(resp.data, list) and len(resp.data) > 0:
        return dict(resp.data[0])
    return dict(payload)


def salvar_lote_rascunhos_inbox(
    itens: list[VoiceParseResult],
    origem: str = "voz",
) -> list[dict]:
    """
    Persiste 1 ou múltiplos rascunhos validados em lote na tabela `public.lancamentos_inbox`
    com `status='pendente'`, preservando 100% do isolamento contábil (zero escrita em
    `lancamentos`, contas, cartões, DemBoxes ou 6 Potes).
    """
    uid = _obter_user_id()
    if not uid:
        raise RuntimeError("Usuário não autenticado. Faça login para salvar na Caixa de Entrada.")

    lista = [it for it in (itens or []) if it is not None]
    if not lista:
        raise ValueError("Nenhum rascunho válido para enviar à Caixa de Entrada.")

    payloads = [_montar_payload_inbox(uid, item, origem=origem) for item in lista]
    resp = db.supabase.table("lancamentos_inbox").insert(payloads).execute()
    invalidar_cache_inbox()

    if resp.data and isinstance(resp.data, list):
        return [dict(r) for r in resp.data]
    return [dict(p) for p in payloads]


def listar_inbox_pendentes(forcar_atualizacao: bool = False) -> list[dict]:
    """
    Retorna os rascunhos pendentes do usuário autenticado, mais recentes primeiro.
    Degrada graciosamente para [] em caso de falha de rede ou tabela ausente.
    """
    uid = _obter_user_id()
    if not uid:
        return []

    _garantir_cache_do_usuario(uid)
    agora = time.monotonic()
    with _sec.obter_sessao_ativa().lock:
        c = _inbox_cache()
        if (
            not forcar_atualizacao
            and c["pendentes"] is not None
            and agora < c["pendentes_expira"]
        ):
            return [dict(item) for item in c["pendentes"]]

    try:
        q_inbox = (
            db.supabase.table("lancamentos_inbox")
            .select(
                "id, user_id, transcricao, origem, status, dados_estruturados, "
                "campos_faltantes, avisos, completo, lancamento_id, criado_em, atualizado_em"
            )
            .eq("user_id", uid)
            .eq("status", "pendente")
            .order("criado_em", desc=True)
        )
        if hasattr(q_inbox, "limit"):
            q_inbox = q_inbox.limit(100)
        resp = q_inbox.execute()
        itens = list(resp.data or [])
        with _sec.obter_sessao_ativa().lock:
            c = _inbox_cache()
            c["pendentes"] = itens
            c["pendentes_expira"] = agora + _INBOX_CACHE_TTL
            c["contagem"] = len(itens)
            c["contagem_expira"] = agora + _INBOX_CACHE_TTL
        return [dict(item) for item in itens]
    except Exception as ex:
        print(f"[InboxService] Aviso ao listar inbox pendente: {_sec.sanitizar_mensagem_log(ex)}")
        return []


def contar_inbox_pendentes(forcar_atualizacao: bool = False) -> int:
    """
    Retorna a contagem leve de rascunhos pendentes para o badge do Sininho.
    Degrada graciosamente para 0 em caso de falha de rede ou tabela ausente.
    """
    uid = _obter_user_id()
    if not uid:
        return 0

    _garantir_cache_do_usuario(uid)
    agora = time.monotonic()
    with _sec.obter_sessao_ativa().lock:
        c = _inbox_cache()
        if (
            not forcar_atualizacao
            and c["contagem"] is not None
            and agora < c["contagem_expira"]
        ):
            return int(c["contagem"])

    try:
        resp = (
            db.supabase.table("lancamentos_inbox")
            .select("id", count="exact")
            .eq("user_id", uid)
            .eq("status", "pendente")
            .execute()
        )
        total = resp.count if getattr(resp, "count", None) is not None else len(resp.data or [])
        total_int = max(0, int(total or 0))
        with _sec.obter_sessao_ativa().lock:
            c = _inbox_cache()
            c["contagem"] = total_int
            c["contagem_expira"] = agora + _INBOX_CACHE_TTL
        return total_int
    except Exception as ex:
        print(f"[InboxService] Aviso ao contar inbox pendente: {_sec.sanitizar_mensagem_log(ex)}")
        return 0


def marcar_inbox_aprovado(
    inbox_id: str,
    lancamento_id: str | None = None,
) -> bool:
    """Marca um item da Caixa de Entrada como aprovado e vincula o lancamento_id."""
    uid = _obter_user_id()
    if not uid or not inbox_id:
        return False

    payload: dict[str, Any] = {"status": "aprovado"}
    if lancamento_id:
        payload["lancamento_id"] = str(lancamento_id)

    try:
        (
            db.supabase.table("lancamentos_inbox")
            .update(payload)
            .eq("id", str(inbox_id))
            .eq("user_id", uid)
            .execute()
        )
        invalidar_cache_inbox()
        try:
            db.invalidar_cache("dashboard")
        except Exception:
            pass
        return True
    except Exception as ex:
        print(f"[InboxService] Erro ao marcar inbox aprovado ({inbox_id}): {_sec.sanitizar_mensagem_log(ex)}")
        return False


def descartar_inbox(inbox_id: str) -> bool:
    """Marca um item da Caixa de Entrada como descartado (nunca cria lançamento)."""
    uid = _obter_user_id()
    if not uid or not inbox_id:
        return False

    try:
        (
            db.supabase.table("lancamentos_inbox")
            .update({"status": "descartado"})
            .eq("id", str(inbox_id))
            .eq("user_id", uid)
            .execute()
        )
        invalidar_cache_inbox()
        try:
            db.invalidar_cache("dashboard")
        except Exception:
            pass
        return True
    except Exception as ex:
        print(f"[InboxService] Erro ao descartar inbox ({inbox_id}): {_sec.sanitizar_mensagem_log(ex)}")
        return False
