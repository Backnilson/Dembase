"""
=============================================================================
DemBase v3 — services/lancamento_approval_service.py
Motor oficial de aprovação de rascunhos da Caixa de Entrada (Sininho / Voz).

Regras invioláveis:
  1. Revalida o rascunho estritamente contra os cadastros reais do usuário
     (`validar_e_normalizar_rascunho`) antes de qualquer escrita. Se incompleto,
     bloqueia com ValueError listando os `campos_faltantes`.
  2. Monta o payload canônico idêntico ao `LancamentoSheet` para todos os
     cenários (Despesa comum, Parcelado, DemBox, Receita, Investimento Pote 6
     e Perfis de Trabalho Card #3).
  3. Persiste exclusivamente pelo motor oficial `criar_lancamento_recorrente`
     e executa TODOS os pós-hooks obrigatórios (memória evolutiva, distribuição
     de receita nos 6 Potes, recálculo de saldo DemBox, invalidação completa de
     caches) antes de marcar o item da inbox como aprovado.
=============================================================================
"""
from __future__ import annotations

import inspect
import uuid
from datetime import date, datetime
from typing import Any, Optional

from core import security as _sec
from core.lancamento_state import (
    LancamentoFormState,
    is_caixinha_str,
    is_credito_str,
    is_receita_str,
)
from core.potes import eh_pote_investimento, obter_regra_pote
from services import potes_service as potes_svc
from services import supabase_client as db
from services.inbox_service import carregar_contexto_leve_voz, marcar_inbox_aprovado
from services.voice_ai.base import VoiceParseResult, VoiceUserContext
from services.voice_ai.validator import validar_e_normalizar_rascunho


def _eh_uuid_valido(valor: Any) -> bool:
    if not valor:
        return False
    try:
        uuid.UUID(str(valor).strip())
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def _parse_data_iso(valor: Any, fallback: Optional[date] = None) -> date:
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return valor
    if isinstance(valor, datetime):
        return valor.date()
    texto = str(valor or "").strip()[:10]
    if texto:
        try:
            return date.fromisoformat(texto)
        except ValueError:
            pass
    return fallback or date.today()


def _parse_competencia_iso(valor: Any) -> Optional[date]:
    if not valor:
        return None
    if isinstance(valor, date) and not isinstance(valor, datetime):
        return date(valor.year, valor.month, 1)
    if isinstance(valor, datetime):
        return date(valor.year, valor.month, 1)
    texto = str(valor or "").strip()[:10]
    if not texto:
        return None
    if len(texto) == 7:  # YYYY-MM
        texto = f"{texto}-01"
    try:
        dt = date.fromisoformat(texto)
        return date(dt.year, dt.month, 1)
    except ValueError:
        return None


def _revalidar_rascunho(
    dados_brutos: dict,
    contexto: VoiceUserContext,
    transcricao: str = "",
) -> VoiceParseResult:
    """Chama `validar_e_normalizar_rascunho` respeitando sua assinatura exata."""
    sig = inspect.signature(validar_e_normalizar_rascunho)
    kwargs: dict[str, Any] = {}
    if "transcricao" in sig.parameters:
        kwargs["transcricao"] = transcricao
    return validar_e_normalizar_rascunho(dados_brutos, contexto, **kwargs)


def _extrair_lancamento_id(res: Any) -> Optional[str]:
    if isinstance(res, dict):
        if res.get("id"):
            return str(res["id"])
        lanc = res.get("lancamento")
        if isinstance(lanc, dict) and lanc.get("id"):
            return str(lanc["id"])
        ids = res.get("ids")
        if isinstance(ids, list) and ids:
            return str(ids[0])
    elif isinstance(res, list) and res and isinstance(res[0], dict) and res[0].get("id"):
        return str(res[0]["id"])
    return None


def _montar_payload_canonico(
    dados_validados: dict,
    contexto: VoiceUserContext,
    origem: str = "voz",
) -> tuple[dict, str, str, int, bool, bool, Optional[str]]:
    """
    Constrói o payload canônico idêntico ao `LancamentoSheet` e valida via
    `LancamentoFormState`.
    Retorna: (dados_db, modo, valor_modo, quantidade, eh_credito, eh_receita, caixinha_id_final)
    """
    tipo_raw = dados_validados.get("tipo") or "Despesa"
    tipo_db = "Receita" if is_receita_str(tipo_raw) else "Despesa"
    eh_despesa = tipo_db == "Despesa"
    eh_receita = tipo_db == "Receita"

    valor = _sec.validar_valor_monetario(
        dados_validados.get("valor"),
        permitir_zero=False,
        permitir_negativo=False,
        nome_campo="Valor",
    )
    data_lanc = _parse_data_iso(dados_validados.get("data"))
    descricao = str(dados_validados.get("descricao") or "").strip()

    caixinha_id_raw = dados_validados.get("caixinha_id")
    forma_raw = str(dados_validados.get("forma_movimentacao") or "").strip()
    if eh_receita and not forma_raw:
        forma_raw = "Pix"

    eh_cx = eh_despesa and (is_caixinha_str(forma_raw) or bool(caixinha_id_raw))
    eh_credito = eh_despesa and not eh_cx and is_credito_str(forma_raw)

    conta_id_final = None if (eh_credito or eh_cx) else (
        str(dados_validados["conta_id"]).strip() if dados_validados.get("conta_id") else None
    )
    cartao_id_final = (
        str(dados_validados["cartao_id"]).strip()
        if (eh_credito and dados_validados.get("cartao_id"))
        else None
    )
    caixinha_id_final = (
        str(caixinha_id_raw).strip() if (eh_cx and caixinha_id_raw) else None
    )
    if eh_cx and not caixinha_id_final:
        # Trava anti-"Caixinha orfa" tambem na aprovacao via /voz + Sininho
        raise ValueError("Lancamento na forma Caixinha exige um DemBox vinculado.")
    cat_id_final = (
        str(dados_validados["categoria_id"]).strip()
        if dados_validados.get("categoria_id")
        else None
    )
    subcat_id_final = (
        str(dados_validados["subcategoria_id"]).strip()
        if dados_validados.get("subcategoria_id")
        else None
    )
    membro_id_final = (
        str(dados_validados["membro_id"]).strip()
        if dados_validados.get("membro_id")
        else None
    )

    # Vínculos de Perfil de Trabalho (Card #3)
    perfil_trabalho_id_final = (
        str(dados_validados["perfil_trabalho_id"]).strip()
        if _eh_uuid_valido(dados_validados.get("perfil_trabalho_id"))
        else None
    )
    fonte_trabalho_id_final = (
        str(dados_validados["fonte_trabalho_id"]).strip()
        if (eh_receita and _eh_uuid_valido(dados_validados.get("fonte_trabalho_id")))
        else None
    )
    data_trabalho_final: Optional[str] = None
    if perfil_trabalho_id_final:
        data_trabalho_final = _parse_data_iso(
            dados_validados.get("data_trabalho"), fallback=data_lanc
        ).isoformat()

    potes_disp = list(contexto.potes or [])
    pote_id_final: Optional[str] = None
    regra_final: Optional[str] = None

    if eh_despesa:
        ids_reais = {
            str(p.get("id")).strip().lower(): str(p.get("id")).strip()
            for p in potes_disp
            if isinstance(p, dict) and p.get("id") and _eh_uuid_valido(p.get("id"))
        }
        cand_pote = str(dados_validados.get("pote_id") or "").strip()
        if cand_pote and _eh_uuid_valido(cand_pote):
            # Aceita apenas pote_id real pertencente ao usuário (nunca ecoa UUID externo)
            pote_id_final = ids_reais.get(cand_pote.lower())
        if not pote_id_final and potes_disp:
            regra_alvo = str(dados_validados.get("regra") or "").strip().lower()
            for p in potes_disp:
                p_id_cand = str(p.get("id") or "").strip() if isinstance(p, dict) else ""
                if _eh_uuid_valido(p_id_cand) and obter_regra_pote(p_id_cand, potes_disp).lower() == regra_alvo:
                    pote_id_final = p_id_cand
                    break
            if not pote_id_final and isinstance(potes_disp[0], dict):
                primeiro_id = str(potes_disp[0].get("id") or "").strip()
                if _eh_uuid_valido(primeiro_id):
                    pote_id_final = primeiro_id

        regra_final = obter_regra_pote(
            pote_id_final or dados_validados.get("regra"),
            potes_disp,
        )

    # Competência orçamentária — exclusivamente para Pote 6 (posicao == 6, nunca por nome)
    comp_mes_final: Optional[str] = None
    comp_dt = _parse_competencia_iso(dados_validados.get("competencia_mes"))
    if eh_despesa and comp_dt and pote_id_final and eh_pote_investimento(pote_id_final, potes_disp):
        if (comp_dt.year, comp_dt.month) != (data_lanc.year, data_lanc.month):
            comp_mes_final = date(comp_dt.year, comp_dt.month, 1).isoformat()

    # Status canônico (espelha LancamentoSheet — respeita status explícito ou data para DemBox)
    if eh_credito:
        status_final = "Pendente"
    else:
        status_raw = str(dados_validados.get("status") or "").strip()
        if status_raw in ("Pago", "Pendente"):
            status_final = status_raw
        else:
            status_final = "Pago" if data_lanc <= date.today() else "Pendente"

    total_parcelas = 1
    if eh_credito:
        try:
            total_parcelas = min(240, max(1, int(dados_validados.get("total_parcelas") or 1)))
        except (ValueError, TypeError):
            total_parcelas = 1

    forma_final = "Caixinha" if eh_cx else (forma_raw or "Pix")
    subtipo_final = "Consumo Caixinha" if eh_cx else tipo_db

    # Validação final via máquina de estado oficial (LancamentoFormState)
    state = LancamentoFormState(
        tipo=tipo_db,
        valor=valor,
        data_selecionada=data_lanc,
        hora=int(dados_validados.get("hora") or 12),
        status_pago=(status_final == "Pago"),
        status_manual=True,
        descricao=descricao,
        forma_movimentacao=forma_final,
        conta_id=conta_id_final,
        cartao_id=cartao_id_final,
        categoria_id=cat_id_final,
        subcategoria_id=subcat_id_final,
        subtipo=subtipo_final,
        regra=regra_final,
        pote_id=pote_id_final,
        caixinha_id=caixinha_id_final,
        membro_id=membro_id_final,
        quantidade=total_parcelas,
        competencia_mes=comp_dt if comp_mes_final else None,
    )
    valido, erro_val = state.validar()
    if not valido:
        raise ValueError(erro_val or "Rascunho inválido para aprovação.")

    modo = state.modo_recorrencia()
    valor_modo = "parcelado" if (eh_credito and modo == "parcelada") else "repetido"

    dados_db: dict[str, Any] = {
        "tipo": tipo_db,
        "subtipo": subtipo_final,
        "forma_movimentacao": forma_final,
        "valor": state.valor,
        "data": state.data_selecionada.isoformat(),
        "competencia_mes": comp_mes_final,
        "hora": state.hora,
        "descricao": descricao,
        "status": status_final,
        "conta_id": conta_id_final,
        "cartao_id": cartao_id_final,
        "fatura_id": None,
        "categoria_id": cat_id_final,
        "subcategoria_id": subcat_id_final,
        "destino_id": None,
        "regra": regra_final,
        "pote_id": pote_id_final,
        "caixinha_id": caixinha_id_final,
        "membro_id": membro_id_final,
        "perfil_trabalho_id": perfil_trabalho_id_final,
        "fonte_trabalho_id": fonte_trabalho_id_final,
        "data_trabalho": data_trabalho_final,
        "fonte_importacao": str(origem or "voz").strip() or "voz",
    }

    return (
        dados_db,
        modo,
        valor_modo,
        state.quantidade,
        eh_credito,
        eh_receita,
        caixinha_id_final,
    )


def aprovar_rascunho_inbox(
    item_inbox: dict,
    contexto: VoiceUserContext | None = None,
) -> dict:
    """
    Aprova 1-click um rascunho da Caixa de Entrada (Sininho), passando pelo
    motor oficial de criação (`criar_lancamento_recorrente`) e executando todos
    os pós-hooks contábeis e de cache.
    """
    if not isinstance(item_inbox, dict):
        raise ValueError("Item da Caixa de Entrada inválido.")

    item_id = item_inbox.get("id")
    transcricao = str(item_inbox.get("transcricao") or "").strip()
    origem = str(item_inbox.get("origem") or "voz").strip() or "voz"
    dados_brutos = dict(item_inbox.get("dados_estruturados") or {})

    ctx = contexto or carregar_contexto_leve_voz()
    res_validacao = _revalidar_rascunho(dados_brutos, ctx, transcricao=transcricao)

    if not res_validacao.completo:
        faltantes = ", ".join(res_validacao.campos_faltantes or ["campos obrigatórios"])
        raise ValueError(f"Rascunho incompleto: {faltantes}")

    (
        dados_db,
        modo,
        valor_modo,
        quantidade,
        eh_credito,
        eh_receita,
        caixinha_id_final,
    ) = _montar_payload_canonico(res_validacao.dados_estruturados, ctx, origem=origem)

    res_db = db.criar_lancamento_recorrente(
        dados=dados_db,
        modo=modo,
        frequencia="mensal",
        quantidade=quantidade,
        valor_modo=valor_modo,
    )
    if isinstance(res_db, dict) and not res_db.get("sucesso", True):
        raise RuntimeError(
            _sec.mensagem_erro_amigavel(
                res_db.get("erro"),
                fallback="Falha ao gravar lançamento.",
            )
        )

    lanc_id = _extrair_lancamento_id(res_db)

    # 1. Memória evolutiva (auto-complete / ranking vivo)
    if hasattr(db, "registrar_memoria_evolutiva_lancamento"):
        try:
            db.registrar_memoria_evolutiva_lancamento(
                dados_db,
                modo=modo,
                lancamento_id=lanc_id,
                total_parcelas=quantidade,
            )
        except Exception:
            pass

    # 2. Pós-hook Receita -> distribuição nos 6 Potes
    if eh_receita and lanc_id:
        try:
            potes = potes_svc.carregar_potes()
            dist = potes_svc.P.distribuir_valor(dados_db["valor"], potes)
            db.registrar_distribuicao_receita(lanc_id, dist)
        except Exception as ex_rec:
            print(f"[ApprovalService] Aviso ao distribuir receita nos potes: {_sec.sanitizar_mensagem_log(ex_rec)}")

    # 3. Pós-hook DemBox -> recálculo de saldo da caixinha
    if caixinha_id_final:
        try:
            db.recalcular_saldo_caixinha(caixinha_id_final)
        except Exception as ex_cx:
            print(f"[ApprovalService] Aviso ao recalcular saldo do DemBox: {_sec.sanitizar_mensagem_log(ex_cx)}")

    # 4. Invalidação completa de caches em RAM
    db.invalidar_cache("lancamentos")
    if eh_credito:
        db.invalidar_cache("cartoes")
        db.invalidar_cache("faturas")
    else:
        db.invalidar_cache("contas")
    if caixinha_id_final:
        db.invalidar_cache("caixinhas")
    if dados_db.get("perfil_trabalho_id"):
        db.invalidar_cache("perfis_trabalho")
    db.invalidar_cache("potes_resumo")
    db.invalidar_cache("dashboard")

    # 5. Marca item da Caixa de Entrada como aprovado
    if item_id:
        marcar_inbox_aprovado(str(item_id), lanc_id)

    return {
        "lancamento_id": lanc_id,
        "item_id": str(item_id) if item_id else None,
    }


def aprovar_rascunhos_em_lote(
    itens: list[dict],
    contexto: VoiceUserContext | None = None,
) -> dict[str, Any]:
    """
    Aprova em lote apenas os rascunhos da Caixa de Entrada marcados como `completo=True`
    (sem `campos_faltantes`). Itens incompletos são ignorados com segurança.
    Retorna `{"aprovados": int, "falhas": list[dict], "ignorados_incompletos": int}`.
    """
    aprovados = 0
    ignorados_incompletos = 0
    falhas: list[dict[str, Any]] = []

    lista = [it for it in (itens or []) if isinstance(it, dict)]
    if not lista:
        return {
            "aprovados": 0,
            "falhas": [],
            "ignorados_incompletos": 0,
        }

    ctx = contexto or carregar_contexto_leve_voz()

    for item in lista:
        faltantes = item.get("campos_faltantes") or []
        if not bool(item.get("completo")) or len(faltantes) > 0:
            ignorados_incompletos += 1
            continue
        try:
            aprovar_rascunho_inbox(item, contexto=ctx)
            aprovados += 1
        except Exception as exc:
            falhas.append({
                "item_id": str(item.get("id") or ""),
                "descricao": str((item.get("dados_estruturados") or {}).get("descricao") or ""),
                "erro": _sec.mensagem_erro_amigavel(
                    exc,
                    fallback="Não foi possível aprovar este rascunho.",
                ),
            })

    return {
        "aprovados": aprovados,
        "falhas": falhas,
        "ignorados_incompletos": ignorados_incompletos,
    }
