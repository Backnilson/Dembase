"""
=============================================================================
DemBase v3 — services/inbox_service.py
Serviço de Caixa de Entrada (Sininho / Inbox) e contexto leve para /voz.

Regras invioláveis:
  - `carregar_contexto_leve_voz()` carrega APENAS metadados leves em cache RAM
    (contas, cartões, categorias, subcategorias, potes, DemBoxes, membros).
    NUNCA chama Dashboard, Calendário, Resumo dos 6 Potes ou Relatórios.
  - `salvar_rascunho_inbox()` grava EXCLUSIVAMENTE em `public.lancamentos_inbox`
    com `status='pendente'`, sem tocar em `lancamentos`, contas, faturas,
    DemBoxes ou 6 Potes.
  - Leituras (`listar_inbox_pendentes`, `contar_inbox_pendentes`) degradam com
    segurança (retornam [] / 0) se a tabela ainda não existir ou houver falha
    de rede, nunca derrubando o header do app.
=============================================================================
"""
from __future__ import annotations

import time
from datetime import date
from typing import Any, Optional

from services import supabase_client as db
from services.voice_ai.base import VoiceParseResult, VoiceUserContext

# Cache local leve em RAM (evita poluir supabase_client.py)
_INBOX_CACHE_TTL = 15.0  # segundos
_INBOX_CACHE: dict[str, Any] = {
    "pendentes": None,
    "pendentes_expira": 0.0,
    "contagem": None,
    "contagem_expira": 0.0,
    "user_id": None,
}


def invalidar_cache_inbox() -> None:
    """Invalida o cache local da Caixa de Entrada (Sininho)."""
    _INBOX_CACHE["pendentes"] = None
    _INBOX_CACHE["pendentes_expira"] = 0.0
    _INBOX_CACHE["contagem"] = None
    _INBOX_CACHE["contagem_expira"] = 0.0


def _obter_user_id() -> Optional[str]:
    try:
        user = db.usuario_atual()
        if user and getattr(user, "id", None):
            return str(user.id)
    except Exception:
        pass
    return None


def _garantir_cache_do_usuario(uid: Optional[str]) -> None:
    if _INBOX_CACHE.get("user_id") != uid:
        invalidar_cache_inbox()
        _INBOX_CACHE["user_id"] = uid


def carregar_contexto_leve_voz() -> VoiceUserContext:
    """
    Carrega exclusivamente os cadastros leves (já cacheados em RAM) necessários
    para o motor de voz/IA interpretar o áudio sem alucinar IDs.
    NUNCA aciona Dashboard, Calendário, Resumo de 6 Potes ou Relatórios.
    """
    contas = db.listar_contas() or []
    cartoes = db.listar_cartoes() or []
    categorias = db.listar_categorias() or []
    subcategorias = db.listar_subcategorias() or []
    potes = db.listar_potes() or []
    caixinhas = db.listar_caixinhas_opcoes() or []
    membros = db.listar_membros() or []

    return VoiceUserContext(
        contas=list(contas),
        cartoes=list(cartoes),
        categorias=list(categorias),
        subcategorias=list(subcategorias),
        potes=list(potes),
        caixinhas=list(caixinhas),
        membros=list(membros),
        data_referencia=date.today().isoformat(),
    )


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

    transcricao = str(getattr(resultado, "transcricao", "") or "").strip()
    if not transcricao:
        raise ValueError("Transcrição vazia não pode ser salva na Caixa de Entrada.")

    dados_estruturados = dict(getattr(resultado, "dados_estruturados", None) or {})
    campos_faltantes = [str(c) for c in (getattr(resultado, "campos_faltantes", None) or []) if str(c).strip()]
    avisos = [str(a) for a in (getattr(resultado, "avisos", None) or []) if str(a).strip()]
    completo = bool(getattr(resultado, "completo", False)) and len(campos_faltantes) == 0

    payload = {
        "user_id": uid,
        "transcricao": transcricao,
        "origem": str(origem or "voz").strip() or "voz",
        "status": "pendente",
        "dados_estruturados": dados_estruturados,
        "campos_faltantes": campos_faltantes,
        "avisos": avisos,
        "completo": completo,
    }

    resp = db.supabase.table("lancamentos_inbox").insert(payload).execute()
    invalidar_cache_inbox()

    if resp.data and isinstance(resp.data, list) and len(resp.data) > 0:
        return dict(resp.data[0])
    return dict(payload)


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
    if (
        not forcar_atualizacao
        and _INBOX_CACHE["pendentes"] is not None
        and agora < _INBOX_CACHE["pendentes_expira"]
    ):
        return [dict(item) for item in _INBOX_CACHE["pendentes"]]

    try:
        resp = (
            db.supabase.table("lancamentos_inbox")
            .select("*")
            .eq("user_id", uid)
            .eq("status", "pendente")
            .order("criado_em", desc=True)
            .execute()
        )
        itens = list(resp.data or [])
        _INBOX_CACHE["pendentes"] = itens
        _INBOX_CACHE["pendentes_expira"] = agora + _INBOX_CACHE_TTL
        _INBOX_CACHE["contagem"] = len(itens)
        _INBOX_CACHE["contagem_expira"] = agora + _INBOX_CACHE_TTL
        return [dict(item) for item in itens]
    except Exception as ex:
        print(f"[InboxService] Aviso ao listar inbox pendente: {ex}")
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
    if (
        not forcar_atualizacao
        and _INBOX_CACHE["contagem"] is not None
        and agora < _INBOX_CACHE["contagem_expira"]
    ):
        return int(_INBOX_CACHE["contagem"])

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
        _INBOX_CACHE["contagem"] = total_int
        _INBOX_CACHE["contagem_expira"] = agora + _INBOX_CACHE_TTL
        return total_int
    except Exception as ex:
        print(f"[InboxService] Aviso ao contar inbox pendente: {ex}")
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
        return True
    except Exception as ex:
        print(f"[InboxService] Erro ao marcar inbox aprovado ({inbox_id}): {ex}")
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
        return True
    except Exception as ex:
        print(f"[InboxService] Erro ao descartar inbox ({inbox_id}): {ex}")
        return False
