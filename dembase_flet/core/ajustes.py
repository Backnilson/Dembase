"""
=============================================================================
DemBase v3 — core/ajustes.py
Domínio puro (ZERO Flet e ZERO I/O) para reconciliação unificada de:
  - "Ajuste de Saldo" (Contas bancárias / carteiras)
  - "Ajuste de Fatura" (Cartões de crédito)

Regras de negócio:
  1. Precisão decimal exata (Decimal, quantize 0.01).
  2. Tolerância de ruído: abs(delta) < 0.01 não exige pote nem cria lançamento.
  3. Toda alteração com abs(delta) >= 0.01 exige obrigatoriamente um dos 6 Potes
     oficiais de `core.potes.POTES_PADRAO`.
  4. Sinais invertidos entre Conta (ativo) e Fatura (passivo):
     - Conta:
         delta < 0 -> efeito negativo -> Despesa, valor=abs(delta), soma no pote
         delta > 0 -> efeito positivo -> Receita, valor=abs(delta), abate no pote
     - Fatura:
         delta > 0 -> efeito negativo -> Despesa, valor=+abs(delta), soma no pote
         delta < 0 -> efeito positivo -> Despesa, valor=-abs(delta), abate no pote
=============================================================================
"""
from __future__ import annotations

import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Iterable

from core.constants import formatar_moeda
from core.potes import (
    POTES_PADRAO,
    REGRA_POR_POSICAO,
    obter_regra_pote,
)

TOLERANCIA_DELTA = Decimal("0.01")
CENTAVO = Decimal("0.01")

SUBTIPO_AJUSTE_SALDO = "Ajuste de Saldo"
SUBTIPO_AJUSTE_FATURA = "Ajuste de Fatura"
CATEGORIA_AJUSTE_SALDO = "Ajuste de Saldo"
CATEGORIA_AJUSTE_FATURA = "Ajuste de Fatura"

_MAPA_PADRAO_POR_POS = {int(d["posicao"]): d for d in POTES_PADRAO}


def hoje_brasil() -> date:
    """Retorna a data atual no fuso America/Sao_Paulo com fallback seguro (-03:00)."""
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    except Exception:
        return datetime.now(timezone(timedelta(hours=-3))).date()


def _norm_texto(valor: Any) -> str:
    s = " ".join(str(valor or "").strip().split())
    if not s:
        return ""
    decomp = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in decomp if unicodedata.category(ch) != "Mn").casefold()


def para_decimal_moeda(valor: Any, default: Decimal = Decimal("0.00")) -> Decimal:
    """Converte número ou string monetária para Decimal finito com 2 casas decimais."""
    if valor is None or valor == "" or isinstance(valor, bool):
        return default.quantize(CENTAVO)
    if isinstance(valor, Decimal):
        if not valor.is_finite():
            return default.quantize(CENTAVO)
        return valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    if isinstance(valor, (int, float)):
        import math as _math
        if isinstance(valor, float) and not _math.isfinite(valor):
            return default.quantize(CENTAVO)
        return Decimal(str(valor)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    txt = str(valor).replace("R$", "").strip()
    if not txt:
        return default.quantize(CENTAVO)
    if "," in txt and "." in txt:
        txt = txt.replace(".", "").replace(",", ".")
    elif "," in txt:
        txt = txt.replace(",", ".")
    try:
        dec = Decimal(txt)
        if not dec.is_finite():
            return default.quantize(CENTAVO)
        return dec.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        return default.quantize(CENTAVO)


def calcular_delta(valor_atual: Any, novo_valor: Any) -> Decimal:
    """Retorna `novo_valor - valor_atual` com precisão de centavos."""
    v_at = para_decimal_moeda(valor_atual)
    v_nv = para_decimal_moeda(novo_valor)
    return (v_nv - v_at).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def exige_ajuste(valor_atual: Any, novo_valor: Any) -> bool:
    """Retorna True quando `abs(novo_valor - valor_atual) >= 0.01`."""
    return abs(calcular_delta(valor_atual, novo_valor)) >= TOLERANCIA_DELTA


def eh_ajuste_positivo_pote(item: dict | None) -> bool:
    """
    Identifica lançamentos de ajuste com efeito positivo vinculados a um dos 6 Potes:
      - Conta: `tipo == 'Receita'` com `subtipo == 'Ajuste de Saldo'` e `pote_id`/`pote_posicao`
      - Fatura: `tipo == 'Despesa'` com `valor < 0` (ex.: `Ajuste de Fatura (Desconto)`)
    """
    if not isinstance(item, dict):
        return False
    tipo_n = _norm_texto(item.get("tipo"))
    sub_n = _norm_texto(item.get("subtipo"))
    tem_pote = bool(str(item.get("pote_id") or "").strip() or item.get("pote_posicao") is not None)
    if tipo_n.startswith("rec") and sub_n == "ajuste de saldo" and tem_pote:
        return True
    if tipo_n.startswith("desp") and tem_pote:
        try:
            if float(item.get("valor") or 0.0) < -0.005:
                return True
        except (TypeError, ValueError):
            pass
    return False


def listar_potes_oficiais_ui(potes_usuario: Iterable | None = None) -> list[dict[str, Any]]:
    """
    Retorna sempre os 6 potes oficiais em ordem 1..6 a partir de `core.potes.POTES_PADRAO`,
    enriquecendo com `id`, `nome` e `cor` reais do usuário quando fornecidos.
    """
    por_pos_user: dict[int, dict[str, Any]] = {}
    for p in potes_usuario or []:
        if isinstance(p, dict):
            pid = str(p.get("id") or "").strip()
            pos_raw = p.get("posicao")
            nome = str(p.get("nome") or "").strip()
            cor = str(p.get("cor") or "").strip()
        else:
            pid = str(getattr(p, "id", "") or "").strip()
            pos_raw = getattr(p, "posicao", None)
            nome = str(getattr(p, "nome", "") or "").strip()
            cor = str(getattr(p, "cor", "") or "").strip()
        try:
            pos = int(pos_raw) if pos_raw is not None else None
        except (TypeError, ValueError):
            pos = None
        if pos is not None and 1 <= pos <= 6:
            por_pos_user[pos] = {"id": pid, "nome": nome, "cor": cor}

    resultado: list[dict[str, Any]] = []
    for base in POTES_PADRAO:
        pos = int(base["posicao"])
        usr = por_pos_user.get(pos, {})
        cor_final = usr.get("cor") or str(base["cor"])
        if cor_final.upper() == "#800080":
            cor_final = "#A855F7"
        resultado.append(
            {
                "id": usr.get("id") or f"pote-padrao-{pos}",
                "posicao": pos,
                "nome": usr.get("nome") or str(base["nome"]),
                "cor": cor_final,
                "regra": REGRA_POR_POSICAO.get(pos, "Essencial"),
            }
        )
    return resultado


def resolver_pote_obrigatorio(
    pote_ref: Any,
    potes_usuario: Iterable | None = None,
) -> dict[str, Any]:
    """
    Valida que `pote_ref` não é vazio e corresponde a um dos 6 potes oficiais
    (por `id`, `posicao` 1..6 ou `nome` normalizado).
    Levanta `ValueError` caso ausente ou inválido.
    """
    if pote_ref is None or (isinstance(pote_ref, str) and not pote_ref.strip()):
        raise ValueError("Selecione um dos 6 Potes oficiais para registrar o ajuste.")

    potes_oficiais = listar_potes_oficiais_ui(potes_usuario)

    if isinstance(pote_ref, dict):
        cand = pote_ref.get("id") or pote_ref.get("posicao") or pote_ref.get("nome")
        return resolver_pote_obrigatorio(cand, potes_usuario)

    ref_str = str(pote_ref).strip()
    ref_norm = _norm_texto(ref_str)

    # 1. Match por posição numérica 1..6
    if ref_str.isdigit():
        pos_num = int(ref_str)
        for p in potes_oficiais:
            if p["posicao"] == pos_num:
                return dict(p)

    # 2. Match por ID exato (case-insensitive)
    for p in potes_oficiais:
        if p["id"] and p["id"].lower() == ref_str.lower():
            return dict(p)

    # 3. Match por nome normalizado (usuário ou padrão oficial)
    for p in potes_oficiais:
        padrao_nome = _MAPA_PADRAO_POR_POS[p["posicao"]]["nome"]
        if ref_norm in (_norm_texto(p["nome"]), _norm_texto(padrao_nome)):
            return dict(p)

    raise ValueError("Selecione um dos 6 Potes oficiais para registrar o ajuste.")


def construir_plano_ajuste(
    origem: str,
    valor_atual: Any,
    novo_valor: Any,
    *,
    pote_ref: Any = None,
    potes_usuario: Iterable | None = None,
    descricao: str | None = None,
) -> dict[str, Any]:
    """
    Constrói o plano completo de ajuste para `origem` ('conta' | 'fatura').
    Centraliza cálculo de delta, validação obrigatória do pote e tabela de sinais.
    """
    origem_n = _norm_texto(origem)
    if origem_n not in ("conta", "fatura"):
        raise ValueError(f"Origem de ajuste inválida: {origem!r}")

    v_at = para_decimal_moeda(valor_atual)
    v_nv = para_decimal_moeda(novo_valor)
    delta = (v_nv - v_at).quantize(CENTAVO, rounding=ROUND_HALF_UP)

    if abs(delta) < TOLERANCIA_DELTA:
        return {
            "exige_ajuste": False,
            "origem": origem_n,
            "valor_anterior": float(v_at),
            "novo_valor": float(v_nv),
            "delta": Decimal("0.00"),
            "diferenca": 0.0,
            "efeito": "neutro",
            "tipo": None,
            "subtipo": None,
            "valor_lancamento": 0.0,
            "impacto_pote": 0.0,
            "pote": None,
            "regra": None,
            "descricao": None,
            "rastro": None,
            "preview_texto": "",
        }

    pote = resolver_pote_obrigatorio(pote_ref, potes_usuario)
    abs_delta = abs(delta).quantize(CENTAVO)
    abs_float = float(abs_delta)
    desc_custom = str(descricao or "").strip()

    if origem_n == "conta":
        subtipo = SUBTIPO_AJUSTE_SALDO
        if delta < Decimal("0"):
            efeito = "negativo"
            tipo = "Despesa"
            valor_lanc = abs_float
            impacto_pote = abs_float
            regra = obter_regra_pote(pote["posicao"])
            preview_texto = f"Ajuste de Saldo: -{formatar_moeda(abs_float)} · entra como saída no pote"
        else:
            efeito = "positivo"
            tipo = "Receita"
            valor_lanc = abs_float
            impacto_pote = -abs_float
            regra = None
            preview_texto = f"Ajuste de Saldo: +{formatar_moeda(abs_float)} · entra como crédito no pote"
        desc_final = desc_custom or SUBTIPO_AJUSTE_SALDO
    else:
        subtipo = SUBTIPO_AJUSTE_FATURA
        regra = obter_regra_pote(pote["posicao"])
        if delta > Decimal("0"):
            efeito = "negativo"
            tipo = "Despesa"
            valor_lanc = abs_float
            impacto_pote = abs_float
            desc_final = desc_custom or SUBTIPO_AJUSTE_FATURA
            preview_texto = f"Ajuste de Fatura: -{formatar_moeda(abs_float)} · entra como saída no pote"
        else:
            efeito = "positivo"
            tipo = "Despesa"
            valor_lanc = -abs_float
            impacto_pote = -abs_float
            desc_final = desc_custom or f"{SUBTIPO_AJUSTE_FATURA} (Desconto)"
            preview_texto = f"Ajuste de Fatura: +{formatar_moeda(abs_float)} · entra como crédito no pote"

    rastro = (
        f"Ajuste automático: {formatar_moeda(float(v_at))} → "
        f"{formatar_moeda(float(v_nv))} (Pote: {pote['nome']})"
    )

    return {
        "exige_ajuste": True,
        "origem": origem_n,
        "valor_anterior": float(v_at),
        "novo_valor": float(v_nv),
        "delta": delta,
        "diferenca": float(delta),
        "efeito": efeito,
        "tipo": tipo,
        "subtipo": subtipo,
        "valor_lancamento": valor_lanc,
        "impacto_pote": impacto_pote,
        "pote": pote,
        "regra": regra,
        "descricao": desc_final,
        "rastro": rastro,
        "preview_texto": preview_texto,
    }
