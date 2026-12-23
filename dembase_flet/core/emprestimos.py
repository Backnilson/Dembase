"""
=============================================================================
DemBase v3 — core/emprestimos.py
Lógica pura (sem I/O e sem Flet) para Empréstimo a Terceiros & Reembolsos.

Responsabilidades:
  - Normalizar nomes de terceiros (`normalizar_pessoa_emprestimo`)
  - Montar descrição legível de receitas de reembolso (`montar_descricao_reembolso`)
  - Gerar payloads de receitas pendentes de reembolso para Pix/Débito à vista,
    Cartão à vista e Cartão parcelado N vezes (`gerar_payloads_reembolso`)
  - Agrupar empréstimos/reembolsos por pessoa para Relatórios (`agrupar_emprestimos_por_pessoa`)
=============================================================================
"""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Iterable, Optional

from core.recorrencia import calcular_proxima_data

_RE_SUFIXO_PARCELA = re.compile(r"\s*\(\s*\d+\s*/\s*\d+\s*\)\s*$")
_FORMAS_CREDITO = {"crédito", "credito", "cartão de crédito", "cartao de credito"}


def _parse_date(valor) -> Optional[date]:
    if valor is None or valor == "":
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    txt = str(valor).strip()
    if not txt:
        return None
    try:
        return datetime.strptime(txt[:10], "%Y-%m-%d").date()
    except ValueError:
        try:
            return datetime.strptime(txt[:10], "%d/%m/%Y").date()
        except ValueError:
            return None


def _to_float(valor) -> float:
    if valor is None or isinstance(valor, bool):
        return 0.0
    try:
        import math as _math
        f = float(valor or 0)
        return f if _math.isfinite(f) else 0.0
    except (TypeError, ValueError):
        return 0.0


def normalizar_pessoa_emprestimo(nome: Optional[str]) -> str:
    """Remove espaços excedentes preservando a grafia do usuário."""
    if not nome:
        return ""
    return " ".join(str(nome).strip().split())


def montar_descricao_reembolso(
    pessoa: str,
    descricao: Optional[str] = None,
    parcela_atual: Optional[int] = None,
    total_parcelas: Optional[int] = None,
) -> str:
    """
    Monta descrição padronizada da receita pendente de reembolso.
    Remove sufixos duplicados `(i/N)` da descrição original antes de anexar o novo.
    """
    pessoa_norm = normalizar_pessoa_emprestimo(pessoa)
    desc_raw = " ".join(str(descricao or "").strip().split())
    desc_limpa = _RE_SUFIXO_PARCELA.sub("", desc_raw).strip()

    if pessoa_norm:
        base = f"Reembolso · {pessoa_norm}"
    else:
        base = "Reembolso"

    if desc_limpa and desc_limpa.lower() not in (
        "empréstimo",
        "emprestimo",
        "reembolso",
        base.lower(),
        pessoa_norm.lower(),
    ):
        texto = f"{base} — {desc_limpa}"
    else:
        texto = base

    if (
        total_parcelas is not None
        and parcela_atual is not None
        and int(total_parcelas) > 1
    ):
        texto = f"{texto} ({int(parcela_atual)}/{int(total_parcelas)})"

    return texto


def _extrair_data_fatura(saida: dict) -> Optional[date]:
    dt = _parse_date(saida.get("fatura_data_vencimento"))
    if dt:
        return dt
    fat = saida.get("faturas") or saida.get("fatura_obj")
    if isinstance(fat, dict):
        dt = _parse_date(fat.get("data_vencimento"))
        if dt:
            return dt
    return None


def _forma_reembolso_segura(forma_origem: Optional[str]) -> str:
    f = str(forma_origem or "").strip()
    if not f or f.lower() in _FORMAS_CREDITO or f.lower() == "caixinha":
        return "Pix"
    return f


def gerar_payloads_reembolso(
    *,
    pessoa: str,
    descricao: Optional[str] = None,
    saidas: Iterable[dict],
    previsao_retorno: Optional[date | str] = None,
    conta_id: Optional[str] = None,
    forma_movimentacao: Optional[str] = None,
    user_id: Optional[str] = None,
    perfil_id: Optional[str] = None,
    membro_id: Optional[str] = None,
    hora: int = 12,
) -> list[dict]:
    """
    Gera 1 ou N payloads de receitas pendentes de reembolso vinculadas às saídas de empréstimo.

    Regras de alinhamento de data:
      - À vista (1 item): usa `previsao_retorno` se informada; senão vencimento da fatura
        (cartão), `data_vencimento` ou `data` da saída.
      - Parcelado (N itens): se a parcela tiver vencimento de fatura explícito e o usuário
        não sobrescreveu `previsao_retorno`, usa o vencimento de cada fatura; caso contrário
        (ou quando `previsao_retorno` é informada como data da 1ª parcela), projeta
        mensalmente com `calcular_proxima_data(base, "mensal", i)` (com clamping de fim de mês).
    """
    pessoa_norm = normalizar_pessoa_emprestimo(pessoa)
    lista_saidas = [s for s in (saidas or []) if isinstance(s, dict)]
    if not lista_saidas:
        return []

    total_itens = len(lista_saidas)
    dt_previsao_base = _parse_date(previsao_retorno)
    payloads: list[dict] = []

    for idx, saida in enumerate(lista_saidas):
        valor = round(_to_float(saida.get("valor")), 2)
        if valor <= 0:
            continue

        p_atual = int(saida.get("parcela_atual") or (idx + 1))
        total_p = int(saida.get("total_parcelas") or total_itens)
        if total_itens > 1 and total_p < total_itens:
            total_p = total_itens

        dt_fatura = _extrair_data_fatura(saida)
        dt_venc_item = _parse_date(saida.get("data_vencimento"))
        dt_saida = _parse_date(saida.get("data")) or date.today()

        if total_itens == 1:
            dt_prevista = dt_previsao_base or dt_fatura or dt_venc_item or dt_saida
        else:
            if dt_previsao_base is not None:
                dt_prevista = calcular_proxima_data(dt_previsao_base, "mensal", idx)
            elif dt_fatura is not None:
                dt_prevista = dt_fatura
            elif dt_venc_item is not None:
                dt_prevista = dt_venc_item
            else:
                dt_prevista = calcular_proxima_data(dt_saida, "mensal", idx)

        dt_iso = dt_prevista.isoformat()
        desc_item = saida.get("descricao") or descricao or ""
        forma_res = _forma_reembolso_segura(forma_movimentacao or saida.get("forma_movimentacao"))
        conta_res = conta_id or saida.get("conta_id")
        membro_res = membro_id or saida.get("membro_id")
        origem_id = saida.get("id")

        item_payload: dict = {
            "tipo": "Receita",
            "subtipo": "Reembolso",
            "forma_movimentacao": forma_res,
            "valor": valor,
            "data": dt_iso,
            "data_vencimento": dt_iso,
            "hora": int(saida.get("hora") or hora or 12),
            "descricao": montar_descricao_reembolso(
                pessoa_norm,
                desc_item,
                parcela_atual=p_atual if total_p > 1 else None,
                total_parcelas=total_p if total_p > 1 else None,
            ),
            "status": "Pendente",
            "is_emprestimo": False,
            "is_reembolso": True,
            "emprestimo_pessoa": pessoa_norm or None,
            "emprestimo_origem_id": str(origem_id) if origem_id else None,
            "pote_id": None,
            "categoria_id": None,
            "subcategoria_id": None,
            "regra": None,
            "parcela_atual": p_atual,
            "total_parcelas": total_p,
            "tipo_recorrencia": "parcelada" if total_p > 1 else "unica",
            "fonte_importacao": "manual",
        }
        if conta_res:
            item_payload["conta_id"] = str(conta_res)
        if user_id:
            item_payload["user_id"] = str(user_id)
        if perfil_id or user_id:
            item_payload["perfil_id"] = str(perfil_id or user_id)
        if membro_res:
            item_payload["membro_id"] = str(membro_res)

        payloads.append(item_payload)

    return payloads


def agrupar_emprestimos_por_pessoa(
    lancamentos: Iterable[dict],
    data_inicio: Optional[date | str] = None,
    data_fim: Optional[date | str] = None,
) -> dict:
    """
    Agrupa reembolsos (`is_reembolso=True`) por `emprestimo_pessoa` para a seção
    Empréstimos & Reembolsos em Relatórios.

    Retorna:
      {
        "total_a_receber": float,
        "qtd_pendentes": int,
        "recebido_no_periodo": float,
        "qtd_recebidos_periodo": int,
        "pessoas": [
          {
            "pessoa": str,
            "total_pendente": float,
            "qtd_pendentes": int,
            "total_recebido_periodo": float,
            "qtd_recebidos_periodo": int,
            "proxima_data": Optional[str],      # YYYY-MM-DD
            "proxima_data_br": str,             # DD/MM ou ""
            "itens_abertos": list[dict],
            "itens_recebidos": list[dict],
          },
          ...
        ],
      }
    """
    dt_ini = _parse_date(data_inicio)
    dt_fim = _parse_date(data_fim)

    grupos: dict[str, dict] = {}
    total_a_receber = 0.0
    qtd_pendentes = 0
    recebido_no_periodo = 0.0
    qtd_recebidos_periodo = 0

    for lanc in lancamentos or []:
        if not isinstance(lanc, dict):
            continue
        if not bool(lanc.get("is_reembolso")):
            continue

        pessoa = normalizar_pessoa_emprestimo(lanc.get("emprestimo_pessoa")) or "Sem nome"
        chave = pessoa.casefold()
        valor = round(_to_float(lanc.get("valor")), 2)
        status = str(lanc.get("status") or "Pendente").strip()
        eh_pago = status.lower() == "pago"

        dt_ref = (
            _parse_date(lanc.get("data_pagamento"))
            if eh_pago
            else None
        ) or _parse_date(lanc.get("data_vencimento")) or _parse_date(lanc.get("data"))

        item_norm = {
            "id": lanc.get("id"),
            "descricao": str(lanc.get("descricao") or f"Reembolso · {pessoa}"),
            "valor": valor,
            "data": (dt_ref.isoformat() if dt_ref else str(lanc.get("data") or "")[:10]),
            "data_vencimento": str(lanc.get("data_vencimento") or lanc.get("data") or "")[:10],
            "status": status,
            "emprestimo_pessoa": pessoa,
            "emprestimo_origem_id": lanc.get("emprestimo_origem_id"),
            "parcela_atual": lanc.get("parcela_atual"),
            "total_parcelas": lanc.get("total_parcelas"),
            "conta_id": lanc.get("conta_id"),
        }

        if eh_pago:
            dentro_periodo = True
            if dt_ini is not None and dt_ref is not None and dt_ref < dt_ini:
                dentro_periodo = False
            if dt_fim is not None and dt_ref is not None and dt_ref > dt_fim:
                dentro_periodo = False
            if not dentro_periodo:
                continue

            if chave not in grupos:
                grupos[chave] = {
                    "pessoa": pessoa,
                    "total_pendente": 0.0,
                    "qtd_pendentes": 0,
                    "total_recebido_periodo": 0.0,
                    "qtd_recebidos_periodo": 0,
                    "_datas_abertas": [],
                    "itens_abertos": [],
                    "itens_recebidos": [],
                }
            g = grupos[chave]
            g["total_recebido_periodo"] = round(g["total_recebido_periodo"] + valor, 2)
            g["qtd_recebidos_periodo"] += 1
            g["itens_recebidos"].append(item_norm)
            recebido_no_periodo = round(recebido_no_periodo + valor, 2)
            qtd_recebidos_periodo += 1
        else:
            if chave not in grupos:
                grupos[chave] = {
                    "pessoa": pessoa,
                    "total_pendente": 0.0,
                    "qtd_pendentes": 0,
                    "total_recebido_periodo": 0.0,
                    "qtd_recebidos_periodo": 0,
                    "_datas_abertas": [],
                    "itens_abertos": [],
                    "itens_recebidos": [],
                }
            g = grupos[chave]
            g["total_pendente"] = round(g["total_pendente"] + valor, 2)
            g["qtd_pendentes"] += 1
            g["itens_abertos"].append(item_norm)
            if dt_ref is not None:
                g["_datas_abertas"].append(dt_ref)
            total_a_receber = round(total_a_receber + valor, 2)
            qtd_pendentes += 1

    pessoas_ordenadas: list[dict] = []
    for g in grupos.values():
        g["itens_abertos"].sort(key=lambda it: (it.get("data") or "9999-12-31", -(it.get("valor") or 0)))
        g["itens_recebidos"].sort(key=lambda it: (it.get("data") or "", -(it.get("valor") or 0)), reverse=True)
        datas_ab = sorted(g.pop("_datas_abertas"))
        prox = datas_ab[0] if datas_ab else None
        g["proxima_data"] = prox.isoformat() if prox else None
        g["proxima_data_br"] = prox.strftime("%d/%m") if prox else ""
        pessoas_ordenadas.append(g)

    pessoas_ordenadas.sort(
        key=lambda p: (
            -float(p["total_pendente"]),
            p["proxima_data"] or "9999-12-31",
            p["pessoa"].casefold(),
        )
    )

    return {
        "total_a_receber": round(total_a_receber, 2),
        "qtd_pendentes": qtd_pendentes,
        "recebido_no_periodo": round(recebido_no_periodo, 2),
        "qtd_recebidos_periodo": qtd_recebidos_periodo,
        "pessoas": pessoas_ordenadas,
    }
