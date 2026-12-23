"""
=============================================================================
DemBase v3 — services/alertas_service.py
Serviço agregador da Central de Alertas (Sininho / Aba Avisos).

Regras invioláveis:
  - Toda lógica pura de classificação, ordenação e anti-ruído vive em
    `core/alertas.py`.
  - Toda comunicação com o banco ocorre exclusivamente via
    `services/supabase_client.py` e `services/trabalho_service.py`.
  - Degradação segura: falhas de rede/RPC retornam `[]` / `0` sem derrubar
    o header do app e SEM envenenar o cache em RAM (anti-cache poisoning).
  - Isolamento CLT: se não houver Perfis de Trabalho ativos com manutenção KM,
    não faz consulta desnecessária em `trabalho_fechamentos_diarios`.
=============================================================================
"""
from __future__ import annotations

import calendar
import math
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from core import security as _sec
from core import storage
from core.alertas import (
    JANELA_DIAS_PROXIMO,
    LIMIAR_DIAS_ATRASO_ANTIGO,
    AlertaFinanceiro,
    filtrar_avisos_antigos,
    filtrar_e_ordenar_alertas,
    gerar_alertas_demboxes,
    gerar_alertas_despesas_pendentes,
    gerar_alertas_faturas,
    gerar_alertas_manutencao_km,
    gerar_alertas_reembolsos_pendentes,
    gerar_alertas_repasses_trabalho,
)
from services import inbox_service
from services import supabase_client as db
from services import trabalho_service

_ALERTAS_CACHE_TTL = 15.0  # segundos
_ALERTAS_CACHE: dict[str, Any] = _sec.SessionDictProxy("alertas_cache")


def _alertas_cache() -> dict[str, Any]:
    return _ALERTAS_CACHE


def invalidar_cache_alertas() -> None:
    """Invalida o cache local em RAM dos avisos financeiros e dispensados da sessão ativa."""
    with _sec.obter_sessao_ativa().lock:
        c = _alertas_cache()
        c["brutos"] = None
        c["expira"] = 0.0
        c["dispensados_db"] = None
        c["dispensados_expira"] = 0.0


def _obter_dispensados_supabase(uid: str, forcar: bool = False) -> set[str]:
    """Lê chaves dispensadas (permanentes ou snooze ativo) persistidas no Supabase."""
    agora_mono = time.monotonic()
    with _sec.obter_sessao_ativa().lock:
        c = _alertas_cache()
        if (
            not forcar
            and c.get("user_id") == uid
            and c.get("dispensados_db") is not None
            and agora_mono < float(c.get("dispensados_expira") or 0.0)
        ):
            return set(c["dispensados_db"])

    ativos: set[str] = set()
    try:
        resp = (
            db.supabase.table("alertas_dispensados")
            .select("chave_ciclo, modo, expira_em")
            .eq("user_id", uid)
            .execute()
        )
        agora_utc = datetime.now(timezone.utc)
        for row in resp.data or []:
            if not isinstance(row, dict):
                continue
            chave = str(row.get("chave_ciclo") or "").strip()
            if not chave:
                continue
            modo = str(row.get("modo") or "permanente").strip().lower()
            exp_raw = row.get("expira_em")
            if modo == "permanente" or not exp_raw:
                ativos.add(chave)
                continue
            try:
                exp_dt = datetime.fromisoformat(str(exp_raw).replace("Z", "+00:00"))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if exp_dt > agora_utc:
                    ativos.add(chave)
            except Exception:
                ativos.add(chave)
        with _sec.obter_sessao_ativa().lock:
            c = _alertas_cache()
            c["dispensados_db"] = set(ativos)
            c["dispensados_expira"] = agora_mono + _ALERTAS_CACHE_TTL
    except Exception as ex:
        print(f"[AlertasService] Aviso ao ler alertas_dispensados no Supabase: {_sec.sanitizar_mensagem_log(ex)}")
    return ativos


def _obter_user_id(user_id: Optional[str] = None) -> Optional[str]:
    """
    Retorna exclusivamente o `user_id` da sessão autenticada (`db.usuario_atual()`).
    Nunca aceita `user_id` externo divergente do autenticado (anti-IDOR).
    """
    auth_uid: Optional[str] = None
    try:
        user = db.usuario_atual()
        if user and getattr(user, "id", None):
            auth_uid = str(user.id).strip() or None
    except Exception:
        auth_uid = None

    solicitado = str(user_id).strip() if user_id is not None and str(user_id).strip() else None
    if not auth_uid:
        if solicitado is not None:
            raise PermissionError("Usuário não autenticado.")
        return None

    if solicitado is not None and solicitado != auth_uid:
        raise PermissionError("Acesso negado: identificador de usuário diverge da sessão autenticada.")
    return auth_uid


def _garantir_cache_do_usuario(uid: Optional[str]) -> None:
    ctx = _sec.obter_sessao_ativa()
    visao_atual = getattr(ctx, "visao_membros_chave", "casa") or "casa"
    with ctx.lock:
        c = _alertas_cache()
        if c.get("user_id") != uid or c.get("visao_chave") != visao_atual:
            invalidar_cache_alertas()
            c["user_id"] = uid
            c["visao_chave"] = visao_atual


# =============================================================================
# COLETORES INDIVIDUAIS (COM DEGRADAÇÃO SEGURA E SINALIZAÇÃO DE ERRO)
# =============================================================================
def _buscar_despesas_pendentes(uid: str, hoje: Optional[date] = None) -> tuple[list[dict], bool]:
    try:
        ref = hoje or date.today()
        # Janela segura até +JANELA_DIAS_PROXIMO dias (evita trazer pendentes de anos futuros)
        limite_iso = (ref + timedelta(days=JANELA_DIAS_PROXIMO + 2)).isoformat()
        q = (
            db.supabase.table("lancamentos")
            .select(
                "id, tipo, subtipo, descricao, valor, data, data_vencimento, "
                "status, forma_movimentacao, conta_id, fatura_id, caixinha_id"
            )
            .eq("user_id", uid)
            .eq("tipo", "Despesa")
            .eq("status", "Pendente")
        )
        if hasattr(q, "lte"):
            q = q.lte("data", limite_iso)
        resp = q.limit(250).execute()
        return list(resp.data or []), False
    except Exception as ex:
        print(f"[AlertasService] Aviso ao buscar despesas pendentes: {_sec.sanitizar_mensagem_log(ex)}")
        return [], True


def _buscar_faturas_abertas() -> tuple[list[dict], bool]:
    try:
        faturas = db.listar_faturas() or []
        return list(faturas), False
    except Exception as ex:
        print(f"[AlertasService] Aviso ao buscar faturas: {_sec.sanitizar_mensagem_log(ex)}")
        return [], True


def _buscar_demboxes_periodo(hoje: date) -> tuple[list[dict], bool]:
    try:
        ini = date(hoje.year, hoje.month, 1)
        ultimo_dia_mes = calendar.monthrange(hoje.year, hoje.month)[1]
        fim_mes = date(hoje.year, hoje.month, ultimo_dia_mes)
        fim_janela = max(fim_mes, hoje + timedelta(days=JANELA_DIAS_PROXIMO))

        resumo = db.obter_resumo_caixinhas(
            data_inicio=ini.isoformat(),
            data_fim=fim_janela.isoformat(),
        )
        if isinstance(resumo, dict):
            lista = resumo.get("demboxes") or resumo.get("caixinhas") or []
            return list(lista), False
        if isinstance(resumo, list):
            return list(resumo), False
        return [], False
    except Exception as ex:
        print(f"[AlertasService] Aviso ao buscar DemBoxes: {_sec.sanitizar_mensagem_log(ex)}")
        return [], True


def _buscar_repasses_trabalho_pendentes(uid: str, hoje: date) -> tuple[list[dict], bool]:
    try:
        limite_iso = (hoje + timedelta(days=JANELA_DIAS_PROXIMO)).isoformat()
        resp = (
            db.supabase.table("lancamentos")
            .select(
                "id, tipo, descricao, valor, data, data_trabalho, status, "
                "conta_id, perfil_trabalho_id, fonte_trabalho_id, "
                "perfis_trabalho(nome), trabalho_fontes(nome)"
            )
            .eq("user_id", uid)
            .eq("tipo", "Receita")
            .eq("status", "Pendente")
            .not_.is_("perfil_trabalho_id", "null")
            .lte("data", limite_iso)
            .limit(100)
            .execute()
        )
        return list(resp.data or []), False
    except Exception as ex:
        print(f"[AlertasService] Aviso ao buscar repasses pendentes de trabalho: {_sec.sanitizar_mensagem_log(ex)}")
        return [], True


def _buscar_reembolsos_pendentes(uid: str, hoje: date) -> tuple[list[dict], bool]:
    try:
        limite_iso = (hoje + timedelta(days=JANELA_DIAS_PROXIMO)).isoformat()
        resp = (
            db.supabase.table("lancamentos")
            .select(
                "id, tipo, descricao, valor, data, data_vencimento, status, "
                "conta_id, is_reembolso, emprestimo_pessoa, emprestimo_origem_id"
            )
            .eq("user_id", uid)
            .eq("tipo", "Receita")
            .eq("status", "Pendente")
            .eq("is_reembolso", True)
            .lte("data", limite_iso)
            .limit(100)
            .execute()
        )
        return list(resp.data or []), False
    except Exception as ex:
        print(f"[AlertasService] Aviso ao buscar reembolsos pendentes: {_sec.sanitizar_mensagem_log(ex)}")
        return [], True


def _buscar_manutencao_km(uid: str) -> tuple[list[dict], dict[str, float], bool]:
    try:
        perfis = trabalho_service.listar_perfis_trabalho(apenas_ativos=True) or []
    except Exception as ex:
        print(f"[AlertasService] Aviso ao listar perfis de trabalho: {_sec.sanitizar_mensagem_log(ex)}")
        return [], {}, True

    perfis_com_manut = [
        p for p in perfis
        if isinstance(p, dict)
        and isinstance(p.get("campos_extras_config"), dict)
        and p["campos_extras_config"].get("manutencao_km")
    ]
    if not perfis_com_manut:
        return [], {}, False

    ids_perfis = [str(p["id"]) for p in perfis_com_manut if p.get("id")]
    if not ids_perfis:
        return [], {}, False

    km_por_perfil: dict[str, float] = {pid: 0.0 for pid in ids_perfis}
    try:
        resp = (
            db.supabase.table("trabalho_fechamentos_diarios")
            .select("perfil_trabalho_id, km_rodados")
            .eq("user_id", uid)
            .in_("perfil_trabalho_id", ids_perfis)
            .execute()
        )
        for row in resp.data or []:
            if not isinstance(row, dict):
                continue
            pid = str(row.get("perfil_trabalho_id") or "")
            if pid in km_por_perfil and row.get("km_rodados") is not None:
                try:
                    km_v = float(row["km_rodados"] or 0.0)
                    if math.isfinite(km_v) and km_v >= 0.0:
                        km_por_perfil[pid] += km_v
                except (TypeError, ValueError):
                    pass
        return perfis_com_manut, km_por_perfil, False
    except Exception as ex:
        print(f"[AlertasService] Aviso ao somar KM de manutenção: {_sec.sanitizar_mensagem_log(ex)}")
        return perfis_com_manut, km_por_perfil, True


def _coletar_alertas_brutos(
    uid: str,
    *,
    hoje: Optional[date] = None,
    forcar: bool = False,
) -> list[AlertaFinanceiro]:
    _garantir_cache_do_usuario(uid)
    agora = time.monotonic()
    with _sec.obter_sessao_ativa().lock:
        c = _alertas_cache()
        if (
            not forcar
            and hoje is None
            and c["brutos"] is not None
            and agora < c["expira"]
        ):
            return list(c["brutos"])

    ref = hoje or date.today()
    houve_erro = False
    todos: list[AlertaFinanceiro] = []

    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    tarefas = {
        "despesas": lambda: _buscar_despesas_pendentes(uid, ref),
        "faturas": _buscar_faturas_abertas,
        "demboxes": lambda: _buscar_demboxes_periodo(ref),
        "repasses": lambda: _buscar_repasses_trabalho_pendentes(uid, ref),
        "manut": lambda: _buscar_manutencao_km(uid),
        "reembolsos": lambda: _buscar_reembolsos_pendentes(uid, ref),
    }
    res_coleta: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=6, thread_name_prefix="dembase-alertas") as pool:
        futs = {
            nome: pool.submit(contextvars.copy_context().run, fn)
            for nome, fn in tarefas.items()
        }
        for nome, fut in futs.items():
            try:
                res_coleta[nome] = fut.result()
            except Exception as ex:
                print(f"[AlertasService] Falha no coletor {nome}: {_sec.sanitizar_mensagem_log(ex)}")
                houve_erro = True
                res_coleta[nome] = None

    desp_r = res_coleta.get("despesas")
    if isinstance(desp_r, tuple) and len(desp_r) == 2:
        despesas, err1 = desp_r
        houve_erro = houve_erro or err1
        todos.extend(gerar_alertas_despesas_pendentes(despesas, hoje=ref))

    fat_r = res_coleta.get("faturas")
    if isinstance(fat_r, tuple) and len(fat_r) == 2:
        faturas, err2 = fat_r
        houve_erro = houve_erro or err2
        todos.extend(gerar_alertas_faturas(faturas, hoje=ref))

    dbx_r = res_coleta.get("demboxes")
    if isinstance(dbx_r, tuple) and len(dbx_r) == 2:
        demboxes, err3 = dbx_r
        houve_erro = houve_erro or err3
        todos.extend(gerar_alertas_demboxes(demboxes, hoje=ref))

    rep_r = res_coleta.get("repasses")
    if isinstance(rep_r, tuple) and len(rep_r) == 2:
        repasses, err4 = rep_r
        houve_erro = houve_erro or err4
        todos.extend(gerar_alertas_repasses_trabalho(repasses, hoje=ref))

    man_r = res_coleta.get("manut")
    if isinstance(man_r, tuple) and len(man_r) == 3:
        perfis_manut, km_mapa, err5 = man_r
        houve_erro = houve_erro or err5
        todos.extend(gerar_alertas_manutencao_km(perfis_manut, km_mapa, hoje=ref))

    reemb_r = res_coleta.get("reembolsos")
    if isinstance(reemb_r, tuple) and len(reemb_r) == 2:
        reembolsos, err6 = reemb_r
        houve_erro = houve_erro or err6
        todos.extend(gerar_alertas_reembolsos_pendentes(reembolsos, hoje=ref))

    # Anti-cache poisoning: só grava em RAM se todas as fontes responderam sem exceção
    if not houve_erro and hoje is None:
        ctx = _sec.obter_sessao_ativa()
        with ctx.lock:
            c = _alertas_cache()
            c["brutos"] = list(todos)
            c["expira"] = agora + _ALERTAS_CACHE_TTL
            c["visao_chave"] = getattr(ctx, "visao_membros_chave", "casa") or "casa"

    return todos


# =============================================================================
# API PÚBLICA (CONSUMIDA PELA UI E PELO BADGE DO SHELL)
# =============================================================================
def listar_avisos_ativos(
    page: Any = None,
    user_id: Optional[str] = None,
    forcar: bool = False,
    hoje: Optional[date] = None,
) -> list[AlertaFinanceiro]:
    """
    Retorna a lista consolidada de avisos financeiros ativos (não dispensados),
    ordenada deterministicamente por urgência (Atrasado/Crítico -> Hoje -> Próximos 3 dias).
    """
    uid = _obter_user_id(user_id)
    if not uid:
        return []

    brutos = _coletar_alertas_brutos(uid, hoje=hoje, forcar=forcar)
    dispensados_local = set(storage.obter_alertas_dispensados(page, uid) or ())
    dispensados_db = _obter_dispensados_supabase(uid, forcar=forcar)
    dispensados = dispensados_local | dispensados_db
    return filtrar_e_ordenar_alertas(brutos, chaves_dispensadas=dispensados)


def contar_avisos_ativos(
    page: Any = None,
    user_id: Optional[str] = None,
    forcar: bool = False,
) -> int:
    """Retorna a quantidade de avisos ativos não dispensados."""
    try:
        return len(listar_avisos_ativos(page=page, user_id=user_id, forcar=forcar))
    except PermissionError:
        raise
    except Exception as ex:
        print(f"[AlertasService] Aviso ao contar avisos ativos: {_sec.sanitizar_mensagem_log(ex)}")
        return 0


def contar_central_notificacoes(
    page: Any = None,
    user_id: Optional[str] = None,
    forcar: bool = False,
) -> int:
    """
    Retorna a contagem total sincronizada para o badge do Sininho:
      `Para Aprovar (inbox pendente) + Avisos ativos não dispensados`.
    """
    qtd_inbox = 0
    qtd_avisos = 0
    try:
        qtd_inbox = int(inbox_service.contar_inbox_pendentes(forcar_atualizacao=forcar) or 0)
    except Exception as ex:
        print(f"[AlertasService] Aviso ao contar inbox pendente: {_sec.sanitizar_mensagem_log(ex)}")
    try:
        qtd_avisos = contar_avisos_ativos(page=page, user_id=user_id, forcar=forcar)
    except PermissionError:
        raise
    except Exception as ex:
        print(f"[AlertasService] Aviso ao contar avisos: {_sec.sanitizar_mensagem_log(ex)}")
    return max(0, qtd_inbox) + max(0, qtd_avisos)


def dispensar_aviso(
    page: Any,
    user_id: Optional[str],
    chave_ciclo: str,
    dias_validade: int = 35,
    modo: str = "permanente",
) -> dict[str, str]:
    """
    Persiste a dispensa de um aviso no Supabase (por usuário e chave_ciclo) e no storage local:
      - modo='adiado': adia temporariamente por `dias_validade` dias (ex.: 3 dias).
      - modo='permanente': silencia definitivamente esta pendência (`expira_em = NULL`).
    """
    uid = _obter_user_id(user_id)
    if not uid:
        raise PermissionError("Usuário não autenticado.")
    chave = str(chave_ciclo or "").strip()
    modo_norm = "adiado" if str(modo or "").strip().lower() == "adiado" else "permanente"
    dias_efetivos = max(1, int(dias_validade or 3)) if modo_norm == "adiado" else 3650

    if uid and chave:
        expira_iso: Optional[str] = None
        if modo_norm == "adiado":
            expira_iso = (datetime.now(timezone.utc) + timedelta(days=dias_efetivos)).isoformat()
        payload = {
            "user_id": uid,
            "chave_ciclo": chave,
            "modo": modo_norm,
            "expira_em": expira_iso,
            "atualizado_em": datetime.now(timezone.utc).isoformat(),
        }
        try:
            db.supabase.table("alertas_dispensados").upsert(
                payload,
                on_conflict="user_id,chave_ciclo",
            ).execute()
        except Exception as ex:
            print(f"[AlertasService] Aviso ao persistir alerta dispensado no Supabase: {_sec.sanitizar_mensagem_log(ex)}")

    invalidar_cache_alertas()
    try:
        db.invalidar_cache("alertas")
    except Exception:
        pass
    return storage.dispensar_alerta_ciclo(
        page=page,
        user_id=uid,
        chave_ciclo=chave,
        dias_validade=dias_efetivos,
    )


def silenciar_avisos_em_lote(
    page: Any,
    user_id: Optional[str],
    chaves_ciclo: list[str] | tuple[str, ...] | set[str],
    modo: str = "permanente",
    dias_validade: int = 3650,
) -> int:
    """
    Silencia vários avisos de uma só vez, persistindo no Supabase (`alertas_dispensados`)
    por `(user_id, chave_ciclo)` e no storage local. Não altera transações nem saldos.
    Retorna a quantidade de chaves silenciadas.
    """
    uid = _obter_user_id(user_id)
    if not uid:
        raise PermissionError("Usuário não autenticado.")
    chaves_unicas = list(dict.fromkeys(
        str(ch or "").strip() for ch in (chaves_ciclo or []) if str(ch or "").strip()
    ))
    if not chaves_unicas:
        return 0

    modo_norm = "adiado" if str(modo or "").strip().lower() == "adiado" else "permanente"
    dias_efetivos = max(1, int(dias_validade or 3)) if modo_norm == "adiado" else 3650
    agora_iso = datetime.now(timezone.utc).isoformat()
    expira_iso: Optional[str] = None
    if modo_norm == "adiado":
        expira_iso = (datetime.now(timezone.utc) + timedelta(days=dias_efetivos)).isoformat()

    if uid:
        linhas = [
            {
                "user_id": uid,
                "chave_ciclo": chave,
                "modo": modo_norm,
                "expira_em": expira_iso,
                "atualizado_em": agora_iso,
            }
            for chave in chaves_unicas
        ]
        try:
            db.supabase.table("alertas_dispensados").upsert(
                linhas,
                on_conflict="user_id,chave_ciclo",
            ).execute()
        except Exception as ex:
            print(f"[AlertasService] Aviso ao persistir lote de alertas dispensados no Supabase: {_sec.sanitizar_mensagem_log(ex)}")

    for chave in chaves_unicas:
        storage.dispensar_alerta_ciclo(
            page=page,
            user_id=uid,
            chave_ciclo=chave,
            dias_validade=dias_efetivos,
        )

    invalidar_cache_alertas()
    try:
        db.invalidar_cache("alertas")
    except Exception:
        pass
    return len(chaves_unicas)


def silenciar_avisos_antigos(
    page: Any = None,
    user_id: Optional[str] = None,
    alertas: Optional[list[AlertaFinanceiro]] = None,
    limiar_dias: int = LIMIAR_DIAS_ATRASO_ANTIGO,
) -> int:
    """
    Silencia permanentemente todos os avisos com atraso superior a `limiar_dias`
    (padrão > 60 dias), sem alterar ou quitar lançamentos nem saldos bancários.
    """
    lista = list(alertas) if alertas is not None else listar_avisos_ativos(page=page, user_id=user_id, forcar=True)
    antigos = filtrar_avisos_antigos(lista, limiar_dias=limiar_dias)
    if not antigos:
        return 0
    return silenciar_avisos_em_lote(
        page=page,
        user_id=user_id,
        chaves_ciclo=[a.chave_ciclo for a in antigos],
        modo="permanente",
    )


# =============================================================================
# EXECUTOR DE AÇÕES RÁPIDAS DIRETAS DOS CARDS DE AVISO
# =============================================================================
def executar_acao_rapida_alerta(alerta: AlertaFinanceiro) -> tuple[bool, str]:
    """
    Executa a ação rápida direta associada a um `AlertaFinanceiro`.
    Retorna `(sucesso: bool, mensagem: str)`.
    """
    if not isinstance(alerta, AlertaFinanceiro):
        return False, "Alerta inválido."

    acao = str(alerta.acao_tipo or "").strip()
    payload = dict(alerta.acao_payload or {})
    hoje_iso = date.today().isoformat()

    try:
        if acao == "dar_baixa_despesa":
            lanc_id = str(payload.get("lancamento_id") or alerta.entidade_id or "").strip()
            if not lanc_id:
                return False, "Lançamento não identificado."
            db.atualizar_lancamento(
                lanc_id,
                {"status": "Pago", "data_pagamento": hoje_iso},
            )
            invalidar_cache_alertas()
            return True, "Despesa marcada como paga!"

        if acao == "pagar_provisao_dembox":
            lanc_id = str(payload.get("lancamento_id") or alerta.entidade_id or "").strip()
            cx_id = str(payload.get("caixinha_id") or "").strip() or None
            if not lanc_id and not cx_id:
                return False, "Provisão de DemBox não identificada."
            valor_prov = payload.get("valor")
            if valor_prov is not None:
                valor_prov = _sec.validar_valor_monetario(
                    valor_prov,
                    permitir_zero=False,
                    permitir_negativo=False,
                    nome_campo="Valor da provisão",
                )
            kwargs_pag = {
                "caixinha_id": cx_id,
                "conta_id": payload.get("conta_id"),
                "pote_id": payload.get("pote_id"),
                "valor": valor_prov,
                "data_pagamento": hoje_iso,
                "lancamento_id": lanc_id or None,
            }
            if payload.get("abater_ao_confirmar") is not None:
                kwargs_pag["abater_ao_confirmar"] = bool(payload.get("abater_ao_confirmar"))
            try:
                db.pagar_provisao_caixinha(**kwargs_pag)
            except TypeError:
                kwargs_pag.pop("abater_ao_confirmar", None)
                db.pagar_provisao_caixinha(**kwargs_pag)
            invalidar_cache_alertas()
            return True, "Provisão do DemBox efetivada!"

        if acao == "confirmar_repasse":
            lanc_id = str(payload.get("lancamento_id") or alerta.entidade_id or "").strip()
            if not lanc_id:
                return False, "Repasse não identificado."
            trabalho_service.confirmar_repasse_trabalho(
                lancamento_id=lanc_id,
                data_recebimento=hoje_iso,
                conta_id=payload.get("conta_id"),
            )
            invalidar_cache_alertas()
            return True, "Repasse confirmado na conta!"

        if acao == "confirmar_reembolso":
            lanc_id = str(payload.get("lancamento_id") or alerta.entidade_id or "").strip()
            if not lanc_id:
                return False, "Reembolso não identificado."
            dados_upd: dict[str, Any] = {"status": "Pago", "data_pagamento": hoje_iso}
            if payload.get("conta_id"):
                dados_upd["conta_id"] = payload.get("conta_id")
            db.atualizar_lancamento(lanc_id, dados_upd)
            invalidar_cache_alertas()
            pessoa = str(payload.get("emprestimo_pessoa") or "").strip()
            msg = f"Reembolso de {pessoa} confirmado na conta!" if pessoa else "Reembolso confirmado na conta!"
            return True, msg

        if acao == "registrar_manutencao_km":
            pt_id = str(payload.get("perfil_trabalho_id") or alerta.entidade_id or "").strip()
            if not pt_id:
                return False, "Perfil de trabalho não identificado."
            km_raw = payload.get("km_atual")
            km_atual = _sec.validar_valor_monetario(
                0.0 if km_raw is None else km_raw,
                permitir_zero=True,
                permitir_negativo=False,
                nome_campo="Quilometragem",
            )
            trabalho_service.salvar_campos_extras_perfil(
                pt_id,
                {"manutencao_ultimo_km": km_atual},
            )
            invalidar_cache_alertas()
            return True, f"Manutenção registrada em {km_atual:.0f} km!"

        if acao == "cobrir_dembox":
            cx_id = str(payload.get("caixinha_id") or alerta.entidade_id or "").strip()
            origem_tipo = str(payload.get("origem_tipo") or "").strip().lower()
            if cx_id and origem_tipo in ("conta", "dembox", "mes"):
                valor_raw = payload.get("valor_deficit")
                if valor_raw is None:
                    valor_raw = alerta.valor
                valor_cob = _sec.validar_valor_monetario(
                    valor_raw,
                    permitir_zero=False,
                    permitir_negativo=False,
                    nome_campo="Valor de cobertura",
                )
                db.cobrir_saldo_dembox(
                    caixinha_id=cx_id,
                    valor=valor_cob,
                    origem_tipo=origem_tipo,
                    conta_id=payload.get("conta_id"),
                    caixinha_origem_id=payload.get("caixinha_origem_id"),
                    mes_origem=payload.get("mes_origem"),
                    data=hoje_iso,
                )
                invalidar_cache_alertas()
                return True, "Saldo negativo do DemBox coberto!"
            return True, "Abra o modal de cobertura/abastecimento do DemBox."

        if acao == "abrir_fatura":
            return True, "Abrindo fatura do cartão."

        return False, "Ação rápida não suportada."
    except ValueError as ex_val:
        return False, _sec.mensagem_erro_amigavel(
            ex_val,
            fallback="Dados inválidos para executar a ação.",
        )
    except Exception as ex:
        print(f"[AlertasService] Erro ao executar ação rápida ({acao}): {_sec.sanitizar_mensagem_log(ex)}")
        return False, _sec.mensagem_erro_amigavel(
            ex,
            fallback="Não foi possível executar a ação. Tente novamente.",
        )
