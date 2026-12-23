"""
=============================================================================
DemBase v3 — services/dashboard_service.py
Fonte Única de Verdade (Single Source of Truth), Pipeline Paralelo, Cache de
Sessão Isolado por Usuário e Proteção Anti-Race-Condition do Dashboard.

Regras invioláveis:
  - ZERO imports de Flet (camada de serviço pura).
  - Isolamento multi-usuário estrito: cache armazenado por sessão (`page.session`
    / `UserSessionContext`) e chaveado obrigatoriamente por
    `(user_id, perfil_id, data_inicio, data_fim, modo_saldo, include_mobile_extras)`.
  - Propagação explícita de `contextvars.copy_context().run` em toda thread do
    `ThreadPoolExecutor` (impede vazamento de JWT/cliente Supabase entre usuários).
  - Anti-cache-poisoning: NUNCA grava no cache snapshots com erro ou falha de
    fontes críticas.
  - Invariante matemática de integridade:
      * `receitas > 0` => `qtd_entradas > 0`
      * `despesas > 0` => `qtd_lancamentos > 0`
      * Calendário vazio / sem movimentos NUNCA trava `Pior Dia / Teto Seguro`
        em `R$ 0,00` quando há receitas/sobra reais no período.
      * Preserva `gasto` e `qtd_transacoes` reais dos 6 Potes (Regra 7.2).
=============================================================================
"""
from __future__ import annotations

import asyncio
import calendar
from concurrent.futures import ThreadPoolExecutor
import contextvars
import copy
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import logging
import math
import threading
import time
from typing import Any, Callable, Optional

from core import potes as P
from core import security as _sec
from core import storage
from core.livre_gastar import calcular_livre_para_gastar
from core.constants import (
    MESES_NOMES,
    formatar_data_br,
    formatar_moeda,
    hoje as _hoje_padrao,
    session_get,
    session_set,
)
from services import supabase_client as db

logger = logging.getLogger(__name__)

# TTL curto de sessão em segundos (padrão: 90s)
DASHBOARD_CACHE_TTL_SECONDS: float = 90.0
_SESSION_CACHE_KEY = "_dembase_dashboard_cache"

_POTES_NOMES_CANONICOS: dict[int, tuple[str, str]] = {
    1: ("Contas Fixas", "#3B82F6"),
    2: ("Dia a Dia", "#EC4899"),
    3: ("Metas", "#A855F7"),
    4: ("Prazeres", "#F59E0B"),
    5: ("Evolução", "#F59E0B"),
    6: ("Liberdade", "#6366F1"),
}
_ROTULOS_POTE_PROIBIDOS = {"", "6 potes", "pote vinculado", "pote", "sem pote"}


# =============================================================================
# EXCEÇÃO EXPLÍCITA & TRACKER ANTI-RACE-CONDITION
# =============================================================================
class DashboardLoadError(RuntimeError):
    """Erro real de rede/Supabase ao carregar o Dashboard (jamais silenciado como R$ 0,00)."""

    def __init__(self, user_message: str, technical_error: Any = None) -> None:
        super().__init__(user_message)
        self.user_message = str(user_message or "Não foi possível carregar o Dashboard. Tente novamente.")
        self.technical_error = technical_error


class DashboardRequestTracker:
    """
    Controle monotônico de geração (`request_id`) para descartar respostas
    assíncronas obsoletas em trocas rápidas de mês, perfil ou refresh.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._current_id: int = 0

    def next_id(self) -> int:
        with self._lock:
            self._current_id += 1
            return self._current_id

    def is_current(self, request_id: int) -> bool:
        with self._lock:
            return int(request_id) == self._current_id and self._current_id > 0

    @property
    def current_id(self) -> int:
        with self._lock:
            return self._current_id

    def invalidate(self) -> int:
        """Avança o contador para invalidar qualquer requisição em voo."""
        return self.next_id()


# =============================================================================
# NORMALIZAÇÃO SEGURA DE DATAS MISTAS & EXTRATORES PUROS
# =============================================================================
def normalizar_data_segura(valor: Any) -> date | None:
    """
    Converte com segurança qualquer representação de data para `datetime.date`:
      - `datetime.datetime` (naive ou timezone-aware, convertendo para data local/UTC sem TypeError)
      - `datetime.date`
      - `str` ISO (`YYYY-MM-DD`, `YYYY-MM-DDTHH:MM:SSZ`, `YYYY-MM-DDTHH:MM:SS-03:00`, `YYYY-MM-DD HH:MM:SS`)
      - `str` BR (`DD/MM/YYYY`)
    Retorna `None` apenas quando o valor for vazio ou realmente inválido.
    """
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, datetime):
        if valor.tzinfo is not None:
            try:
                return valor.astimezone().date()
            except Exception:
                return valor.astimezone(timezone.utc).date()
        return valor.date()
    if isinstance(valor, date):
        return valor

    texto = str(valor).strip()
    if not texto:
        return None

    # 1. ISO completo com hora/timezone (ex: 2026-12-08T14:30:00Z ou +00:00)
    if "T" in texto or " " in texto:
        iso_cand = texto.replace("Z", "+00:00")
        try:
            dt_parsed = datetime.fromisoformat(iso_cand)
            if dt_parsed.tzinfo is not None:
                try:
                    return dt_parsed.astimezone().date()
                except Exception:
                    return dt_parsed.astimezone(timezone.utc).date()
            return dt_parsed.date()
        except ValueError:
            pass

    # 2. ISO date puro (YYYY-MM-DD...)
    if len(texto) >= 10 and texto[4] == "-" and texto[7] == "-":
        try:
            return date.fromisoformat(texto[:10])
        except ValueError:
            pass

    # 3. Formato brasileiro (DD/MM/YYYY)
    if len(texto) >= 10 and texto[2] == "/" and texto[5] == "/":
        try:
            return datetime.strptime(texto[:10], "%d/%m/%Y").date()
        except ValueError:
            pass

    return None


def _num(valor: Any, default: float = 0.0) -> float:
    try:
        v = float(valor if valor is not None else default)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _data_no_periodo(
    data_raw: Any,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
) -> bool:
    dt = normalizar_data_segura(data_raw)
    if dt is None:
        return True
    if data_ini and data_fim:
        dt_i = normalizar_data_segura(data_ini)
        dt_f = normalizar_data_segura(data_fim)
        if dt_i and dt_f:
            return dt_i <= dt <= dt_f
    if mes and ano:
        return dt.year == int(ano) and dt.month == int(mes)
    return True


def _formatar_prazo_data(data_raw: Any, hoje_dt: date, prefixo_pago: str | None = None) -> str:
    dt_l = normalizar_data_segura(data_raw)
    if dt_l is None:
        return prefixo_pago or "Pendente"
    dm = f"{dt_l.day:02d}/{dt_l.month:02d}"
    if prefixo_pago:
        return f"{prefixo_pago} ({dm})"
    diff = (dt_l - hoje_dt).days
    if diff == 0:
        return f"Vence hoje ({dm})"
    if diff == 1:
        return f"Vence amanhã ({dm})"
    if diff > 1:
        return f"Vence em {diff} dias ({dm})"
    return f"Vencida ({dm})"


def _calcular_percentual_pote(pote: dict[str, Any]) -> float:
    gasto = max(0.0, _num(pote.get("gasto", 0.0)))
    prev = max(0.0, _num(pote.get("previsto", pote.get("limite", 0.0))))
    if prev > 0.005:
        return round((gasto / prev) * 100.0, 2)
    return 100.0 if gasto > 0.005 else 0.0


def _extrair_lista_categorias(dados_cat: Any) -> list[dict[str, Any]]:
    if isinstance(dados_cat, dict):
        bruto = dados_cat.get("categorias") or dados_cat.get("itens") or []
    elif isinstance(dados_cat, list):
        bruto = dados_cat
    else:
        bruto = []

    saida: list[dict[str, Any]] = []
    for item in bruto:
        if not isinstance(item, dict):
            continue
        val = max(0.0, _num(item.get("total", item.get("valor", 0.0))))
        if val <= 0.005:
            continue
        copia = dict(item)
        nome = str(copia.get("categoria") or copia.get("nome") or "Outros").strip()
        copia["categoria"] = nome
        copia["nome"] = nome
        copia["total"] = round(val, 2)
        copia["valor"] = round(val, 2)
        copia["qtd"] = max(0, int(copia.get("qtd", copia.get("quantidade", 0)) or 0))
        saida.append(copia)
    saida.sort(key=lambda x: x["total"], reverse=True)
    return saida


def _resolver_badge_pote_dembox(cx: dict[str, Any], mapa_potes_id: dict[str, dict]) -> tuple[str, str]:
    """Resolve nome canônico e cor do Pote vinculado a uma DemBox (nunca '6 Potes' ou 'Pote Vinculado')."""
    pid = str(cx.get("pote_id") or "")
    p_ref = mapa_potes_id.get(pid) if pid else None
    p_inline = cx.get("potes") if isinstance(cx.get("potes"), dict) else {}

    for cand_nome, cand_pos, cand_cor in (
        ((p_ref or {}).get("nome"), (p_ref or {}).get("posicao"), (p_ref or {}).get("cor")),
        (p_inline.get("nome"), p_inline.get("posicao"), p_inline.get("cor")),
        (cx.get("pote_nome"), cx.get("pote_posicao"), cx.get("pote_cor")),
    ):
        nome_s = str(cand_nome or "").strip()
        if nome_s.lower() not in _ROTULOS_POTE_PROIBIDOS:
            cor_s = str(cand_cor or "").strip()
            if not cor_s and cand_pos is not None:
                try:
                    cor_s = _POTES_NOMES_CANONICOS.get(int(cand_pos), ("", "#3B82F6"))[1]
                except (TypeError, ValueError):
                    cor_s = "#3B82F6"
            return nome_s, (cor_s or "#3B82F6")
        if cand_pos is not None:
            try:
                pos_i = int(cand_pos)
                if pos_i in _POTES_NOMES_CANONICOS:
                    return _POTES_NOMES_CANONICOS[pos_i]
            except (TypeError, ValueError):
                pass

    tipo_box = str(cx.get("tipo_box") or cx.get("modalidade") or "").strip().lower()
    if "divid" in tipo_box or "meta" in tipo_box:
        return _POTES_NOMES_CANONICOS[3]
    if "fix" in tipo_box or "provis" in tipo_box:
        return _POTES_NOMES_CANONICOS[1]
    if "liberd" in tipo_box or "invest" in tipo_box or "reserv" in tipo_box:
        return _POTES_NOMES_CANONICOS[6]
    return _POTES_NOMES_CANONICOS[2]


def extrair_transacoes_recentes(
    fonte: list[dict[str, Any]] | dict[str, Any] | None,
    ultimo_pacote: dict[str, Any] | None = None,
    *,
    limite: int = 5,
    hoje_ref: date | datetime | str | None = None,
) -> list[dict[str, Any]]:
    """
    Extrai os `limite` lançamentos mais recentes já ocorridos (`data <= hoje_ref`),
    normalizando com segurança datas mistas (`str` ISO, `datetime.date`,
    `datetime.datetime` com ou sem timezone, `DD/MM/YYYY`), sem jamais silenciar
    bugs de comparação ou zerar a lista por divergência de tipo.
    """
    hoje_d = normalizar_data_segura(hoje_ref) or _hoje_padrao()
    itens: list[dict[str, Any]] = []
    vistos: set[str] = set()

    def _chave_ordem(x: dict[str, Any]) -> tuple[str, str, str]:
        return (
            str(x.get("data") or "")[:10],
            str(x.get("created_at") or x.get("criado_em") or ""),
            str(x.get("id") or ""),
        )

    def _adicionar_bruto(l: dict[str, Any], dt_fallback: Any = None, idx_l: int = 0) -> None:
        if not isinstance(l, dict):
            return
        dt_obj = normalizar_data_segura(l.get("data")) or normalizar_data_segura(dt_fallback)
        if dt_obj is None:
            return
        if dt_obj > hoje_d:
            return
        dt_iso = dt_obj.isoformat()
        val = _num(l.get("valor", 0.0))
        if val <= 0.005:
            return
        lid = str(l.get("id") or f"{dt_iso}-{idx_l}-{l.get('descricao', '')}-{val:.2f}")
        if lid in vistos:
            return
        vistos.add(lid)

        tipo = str(l.get("tipo") or "Despesa").strip()
        cat_rel = l.get("categorias") if isinstance(l.get("categorias"), dict) else {}
        cta_rel = l.get("contas") if isinstance(l.get("contas"), dict) else {}
        crt_rel = l.get("cartoes") if isinstance(l.get("cartoes"), dict) else {}

        cat_nome = str(l.get("categoria_nome") or cat_rel.get("nome") or l.get("categoria") or "").strip()
        cat_cor = str(l.get("categoria_cor") or cat_rel.get("cor") or "").strip()
        conta_nome = str(l.get("conta_nome") or cta_rel.get("nome") or "").strip()
        cartao_nome = str(l.get("cartao_nome") or crt_rel.get("nome") or "").strip()

        titulo = str(
            l.get("descricao")
            or l.get("titulo")
            or cat_nome
            or l.get("caixinha_nome")
            or "Lançamento"
        ).strip()
        origem = str(
            cartao_nome
            or conta_nome
            or l.get("conta_ou_cartao")
            or l.get("forma_movimentacao")
            or ("DemBox" if l.get("caixinha_id") else "Conta")
        ).strip()
        data_br = formatar_data_br(dt_iso)[:5]
        cor = str(
            cat_cor
            or l.get("caixinha_cor")
            or l.get("cor")
            or ("#10B981" if tipo.lower() == "receita" else "#EF4444")
        )
        itens.append({
            "id": lid,
            "titulo": titulo,
            "descricao": titulo,
            "data": dt_iso,
            "data_br": data_br,
            "data_label": data_br,
            "created_at": str(l.get("created_at") or l.get("criado_em") or ""),
            "categoria_nome": cat_nome or titulo,
            "categoria_cor": cor,
            "conta_nome": conta_nome or origem,
            "cartao_nome": cartao_nome,
            "conta_ou_cartao": origem,
            "subtitulo": f"{data_br} · {origem}",
            "valor": round(val, 2),
            "tipo": tipo,
            "subtipo": str(l.get("subtipo") or ""),
            "cor": cor,
            "neutro_caixinha": bool(l.get("neutro_caixinha")),
        })

    if isinstance(ultimo_pacote, dict) and isinstance(ultimo_pacote.get("transacoes_recentes"), list):
        for idx_l, l in enumerate(ultimo_pacote["transacoes_recentes"]):
            _adicionar_bruto(l, idx_l=idx_l)

    if isinstance(fonte, list):
        for idx_l, l in enumerate(fonte):
            _adicionar_bruto(l, idx_l=idx_l)
    elif isinstance(fonte, dict):
        dias_cal = fonte.get("dias") or []
        dias_list = (
            dias_cal
            if isinstance(dias_cal, list)
            else (list(dias_cal.values()) if isinstance(dias_cal, dict) else [])
        )
        for info_dia in dias_list:
            if not isinstance(info_dia, dict):
                continue
            if info_dia.get("no_periodo_filtro") is False:
                continue
            dt_k = info_dia.get("data")
            for idx_l, l in enumerate(info_dia.get("lancamentos") or []):
                _adicionar_bruto(l, dt_fallback=dt_k, idx_l=idx_l)

    itens.sort(key=_chave_ordem, reverse=True)
    return itens[: max(1, int(limite or 5))]


def _calcular_total_faturas(
    overview: dict[str, Any] | None,
    r_cart_data: dict[str, Any] | list | None,
    pacote_cal_data: dict[str, Any] | None,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
) -> float:
    ov = overview if isinstance(overview, dict) else {}
    faturas_ov = _num(ov.get("total_faturas", 0.0))
    if faturas_ov > 0.005:
        return round(faturas_ov, 2)

    if isinstance(r_cart_data, dict):
        tot_rc = _num(r_cart_data.get("total_faturas", 0.0))
        if tot_rc > 0.005:
            return round(tot_rc, 2)

    cartoes_lista = (
        (r_cart_data.get("cartoes") or r_cart_data.get("itens") or [])
        if isinstance(r_cart_data, dict)
        else (r_cart_data if isinstance(r_cart_data, list) else [])
    )

    soma_aberta = 0.0
    soma_total_mes = 0.0
    vistos: set[str] = set()

    for c in cartoes_lista:
        if not isinstance(c, dict):
            continue
        val_tot = _num(
            c.get("fatura_valor")
            if c.get("fatura_valor") is not None
            else (
                c.get("fatura_atual")
                if c.get("fatura_atual") is not None
                else (
                    c.get("valor_fatura")
                    if c.get("valor_fatura") is not None
                    else (c.get("total_fatura") if c.get("total_fatura") is not None else c.get("valor_total", 0))
                )
            )
        )
        val_pg = _num(c.get("fatura_pago", c.get("valor_pago", 0.0)))
        st = str(c.get("fatura_status") or c.get("status") or "").strip().lower()
        chave = str(c.get("fatura_id") or c.get("id") or c.get("nome") or "")
        if chave:
            vistos.add(chave)
        if val_tot > 0.005:
            soma_total_mes += val_tot
            if st != "paga":
                soma_aberta += max(0.0, val_tot - val_pg)

    if isinstance(pacote_cal_data, dict):
        for cf in (pacote_cal_data.get("cartoes_faturas") or []):
            if not isinstance(cf, dict):
                continue
            dt_v = cf.get("data_vencimento_original") or cf.get("data_vencimento")
            f_m = cf.get("fatura_mes")
            f_a = cf.get("fatura_ano")
            no_per = (
                (mes and ano and f_m is not None and f_a is not None and int(f_m) == int(mes) and int(f_a) == int(ano))
                or _data_no_periodo(dt_v, mes=mes, ano=ano, data_ini=data_ini, data_fim=data_fim)
            )
            if not no_per:
                continue
            chave = str(cf.get("fatura_id") or cf.get("cartao_id") or cf.get("cartao_nome") or "")
            if chave and chave in vistos:
                continue
            if chave:
                vistos.add(chave)
            val_tot = _num(cf.get("valor_total", cf.get("fatura_valor", 0.0)))
            val_pg = _num(cf.get("valor_pago", cf.get("fatura_pago", 0.0)))
            st = str(cf.get("status") or "").strip().lower()
            if val_tot > 0.005:
                soma_total_mes += val_tot
                if st != "paga":
                    soma_aberta += max(0.0, val_tot - val_pg)

    if soma_aberta > 0.005:
        return round(soma_aberta, 2)
    if soma_total_mes > 0.005:
        return round(soma_total_mes, 2)

    if isinstance(pacote_cal_data, dict):
        kpis_cal = pacote_cal_data.get("kpis") or {}
        desp_cart = _num(kpis_cal.get("despesas_cartao_mes", 0.0))
        if desp_cart > 0.005:
            return round(desp_cart, 2)

    return 0.0


def _extrair_faturas_contas_desktop(
    r_cart_data: dict[str, Any] | list | None,
    pacote_cal_data: dict[str, Any] | None,
    *,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
    hoje_dt: date | None = None,
    on_tap_fatura: Callable | None = None,
    on_tap_conta: Callable | None = None,
) -> dict[str, Any]:
    hoje_ref = hoje_dt or _hoje_padrao()
    abertas: list[dict[str, Any]] = []
    faturas_vistas: set[str] = set()
    cartoes_ativos: set[str] = set()

    def _fmt_venc_curto(dt_raw: Any, dia_v: int = 0) -> str:
        d_obj = normalizar_data_segura(dt_raw)
        if d_obj is not None:
            return f"Vence {d_obj.day:02d}/{d_obj.month:02d}"
        if dia_v > 0:
            return f"Vence dia {dia_v:02d}"
        return "Em aberto"

    def _eh_urgente(dt_raw: Any) -> bool:
        d_obj = normalizar_data_segura(dt_raw)
        return bool(d_obj is not None and (d_obj - hoje_ref).days <= 15)

    cartoes_lista = (
        (r_cart_data.get("cartoes") or r_cart_data.get("itens") or [])
        if isinstance(r_cart_data, dict)
        else (r_cart_data if isinstance(r_cart_data, list) else [])
    )

    for c in cartoes_lista:
        if not isinstance(c, dict):
            continue
        val_tot = _num(
            c.get("fatura_valor")
            if c.get("fatura_valor") is not None
            else (
                c.get("fatura_atual")
                if c.get("fatura_atual") is not None
                else (
                    c.get("valor_fatura")
                    if c.get("valor_fatura") is not None
                    else (c.get("total_fatura") if c.get("total_fatura") is not None else c.get("valor_total", 0))
                )
            )
        )
        val_pg = _num(c.get("fatura_pago", c.get("valor_pago", 0.0)))
        st_f = str(c.get("fatura_status") or c.get("status") or "").strip().lower()
        cid = str(c.get("id") or c.get("cartao_id") or "")
        fid = str(c.get("fatura_id") or "")
        nome_c = str(c.get("nome") or c.get("cartao_nome") or "Cartão").strip()
        if val_tot > 0.005:
            cartoes_ativos.add(cid or nome_c)
        if st_f == "paga":
            continue
        val_pend = max(0.0, round(val_tot - val_pg, 2))
        if val_pend <= 0.005:
            continue
        chave = fid or cid or nome_c
        if chave in faturas_vistas:
            continue
        faturas_vistas.add(chave)
        if cid:
            faturas_vistas.add(cid)
        dt_obj = normalizar_data_segura(c.get("data_vencimento"))
        dt_v = dt_obj.isoformat() if dt_obj else None
        dia_v = int(c.get("dia_vencimento", 0) or 0)
        abertas.append({
            "tipo": "fatura",
            "cartao_id": cid or None,
            "fatura_id": fid or None,
            "titulo": nome_c if "cartão" in nome_c.lower() else f"Cartão {nome_c}",
            "subtitulo": _fmt_venc_curto(dt_v, dia_v),
            "prazo": _fmt_venc_curto(dt_v, dia_v),
            "data_vencimento": dt_v or "9999-12-31",
            "valor": val_pend,
            "urgente": _eh_urgente(dt_v),
            "on_click": (lambda _, _cid=cid: on_tap_fatura(_cid)) if callable(on_tap_fatura) else None,
        })

    if isinstance(pacote_cal_data, dict):
        for cf in (pacote_cal_data.get("cartoes_faturas") or []):
            if not isinstance(cf, dict):
                continue
            dt_obj = normalizar_data_segura(cf.get("data_vencimento_original") or cf.get("data_vencimento"))
            dt_v = dt_obj.isoformat() if dt_obj else None
            f_m = cf.get("fatura_mes")
            f_a = cf.get("fatura_ano")
            no_per = (
                (mes and ano and f_m is not None and f_a is not None and int(f_m) == int(mes) and int(f_a) == int(ano))
                or _data_no_periodo(dt_v, mes=mes, ano=ano, data_ini=data_ini, data_fim=data_fim)
            )
            if not no_per:
                continue
            cid = str(cf.get("cartao_id") or "")
            fid = str(cf.get("fatura_id") or "")
            nome_c = str(cf.get("cartao_nome") or cf.get("nome") or "Cartão").strip()
            val_tot = _num(cf.get("valor_total", cf.get("fatura_valor", 0.0)))
            val_pg = _num(cf.get("valor_pago", cf.get("fatura_pago", 0.0)))
            st_f = str(cf.get("status") or "").strip().lower()
            if val_tot > 0.005:
                cartoes_ativos.add(cid or nome_c)
            if st_f == "paga":
                continue
            if (fid and fid in faturas_vistas) or (cid and cid in faturas_vistas):
                continue
            val_pend = max(0.0, round(val_tot - val_pg, 2))
            if val_pend <= 0.005:
                continue
            if fid:
                faturas_vistas.add(fid)
            if cid:
                faturas_vistas.add(cid)
            dia_v = int(cf.get("dia_vencimento", 0) or 0)
            abertas.append({
                "tipo": "fatura",
                "cartao_id": cid or None,
                "fatura_id": fid or None,
                "titulo": nome_c if "cartão" in nome_c.lower() else f"Cartão {nome_c}",
                "subtitulo": _fmt_venc_curto(dt_v, dia_v),
                "prazo": _fmt_venc_curto(dt_v, dia_v),
                "data_vencimento": dt_v or "9999-12-31",
                "valor": val_pend,
                "urgente": _eh_urgente(dt_v),
                "on_click": (lambda _, _cid=cid: on_tap_fatura(_cid)) if callable(on_tap_fatura) else None,
            })

        dias_cal = pacote_cal_data.get("dias") or []
        dias_list = (
            dias_cal
            if isinstance(dias_cal, list)
            else (list(dias_cal.values()) if isinstance(dias_cal, dict) else [])
        )
        for info_dia in dias_list:
            if not isinstance(info_dia, dict):
                continue
            dt_k = normalizar_data_segura(info_dia.get("data"))
            if info_dia.get("no_periodo_filtro") is False:
                continue
            if dt_k and not _data_no_periodo(dt_k, mes=mes, ano=ano, data_ini=data_ini, data_fim=data_fim):
                continue
            for l in (info_dia.get("lancamentos") or []):
                if not isinstance(l, dict):
                    continue
                if str(l.get("tipo") or "").strip().lower() != "despesa":
                    continue
                if l.get("neutro_caixinha") or l.get("cartao_id"):
                    continue
                if str(l.get("status") or "").strip().lower() == "pago":
                    continue
                val_l = _num(l.get("valor", 0.0))
                if val_l <= 0.005:
                    continue
                dt_l_obj = normalizar_data_segura(l.get("data_vencimento") or l.get("data") or dt_k)
                dt_l = dt_l_obj.isoformat() if dt_l_obj else None
                titulo_l = str(
                    l.get("descricao") or l.get("categoria_nome") or l.get("categoria") or "Conta pendente"
                ).strip()
                abertas.append({
                    "tipo": "conta",
                    "cartao_id": None,
                    "fatura_id": None,
                    "titulo": titulo_l,
                    "subtitulo": _fmt_venc_curto(dt_l),
                    "prazo": _fmt_venc_curto(dt_l),
                    "data_vencimento": dt_l or "9999-12-31",
                    "valor": round(val_l, 2),
                    "urgente": _eh_urgente(dt_l),
                    "on_click": on_tap_conta,
                })

    abertas.sort(key=lambda x: (x["data_vencimento"], -x["valor"]))
    proximas_15d = [it for it in abertas if it.get("urgente")]
    proximas = proximas_15d if proximas_15d else list(abertas)
    total_pend_15d = round(sum(_num(it.get("valor", 0.0)) for it in proximas_15d), 2)

    return {
        "proximas": proximas,
        "abertas": abertas,
        "qtd_cartoes": len(cartoes_ativos),
        "qtd_pendencias_15d": len(proximas_15d),
        "total_pendencias_15d": total_pend_15d,
    }


def _extrair_proximos_vencimentos_mobile(
    r_cart_data: dict[str, Any] | list | None,
    pacote_cal_data: dict[str, Any] | None,
    *,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
    hoje_dt: date | None = None,
    on_tap_fatura: Callable | None = None,
    on_tap_conta: Callable | None = None,
) -> list[dict[str, Any]]:
    hoje_ref = hoje_dt or _hoje_padrao()
    itens: list[dict[str, Any]] = []
    faturas_vistas: set[str] = set()

    def _prazo_cartao(dia_fech: int, dia_venc: int, dt_venc: Any, st_f: str) -> str:
        if st_f == "paga":
            return _formatar_prazo_data(dt_venc, hoje_ref, prefixo_pago="Fatura paga")
        if dt_venc:
            return _formatar_prazo_data(dt_venc, hoje_ref)
        if dia_fech > 0:
            diff = dia_fech - hoje_ref.day
            if diff == 0:
                return "Fecha hoje"
            if diff == 1:
                return "Fecha amanhã"
            if diff > 1:
                return f"Fecha em {diff} dias"
        return f"Vence dia {dia_venc:02d}" if dia_venc > 0 else "Fatura aberta"

    cartoes_lista = (
        (r_cart_data.get("cartoes") or r_cart_data.get("itens") or [])
        if isinstance(r_cart_data, dict)
        else (r_cart_data if isinstance(r_cart_data, list) else [])
    )

    for c in cartoes_lista:
        if not isinstance(c, dict):
            continue
        val_tot = _num(
            c.get("fatura_valor")
            if c.get("fatura_valor") is not None
            else (
                c.get("fatura_atual")
                if c.get("fatura_atual") is not None
                else (
                    c.get("valor_fatura")
                    if c.get("valor_fatura") is not None
                    else (c.get("total_fatura") if c.get("total_fatura") is not None else c.get("valor_total", 0))
                )
            )
        )
        val_pg = _num(c.get("fatura_pago", c.get("valor_pago", 0.0)))
        st_f = str(c.get("fatura_status") or c.get("status") or "").strip().lower()
        val_pend = max(0.0, val_tot - val_pg) if st_f != "paga" else 0.0
        val_exibir = val_pend if val_pend > 0.005 else (val_tot if val_tot > 0.005 else 0.0)
        if val_exibir <= 0.005:
            continue
        cid = str(c.get("id") or c.get("cartao_id") or "")
        fid = str(c.get("fatura_id") or "")
        chave_f = fid or cid or str(c.get("nome") or "")
        if chave_f:
            faturas_vistas.add(chave_f)
        if cid:
            faturas_vistas.add(cid)
        nome_c = str(c.get("nome") or c.get("cartao_nome") or "Cartão")
        dia_fech = int(c.get("dia_fechamento", 0) or 0)
        dia_venc = int(c.get("dia_vencimento", 0) or 0)
        dt_obj = normalizar_data_segura(c.get("data_vencimento"))
        dt_str = dt_obj.isoformat() if dt_obj else None
        itens.append({
            "tipo": "fatura",
            "cartao_id": cid or None,
            "fatura_id": fid or None,
            "titulo": nome_c if "cartão" in nome_c.lower() else f"Cartão {nome_c}",
            "prazo": _prazo_cartao(dia_fech, dia_venc, dt_str, st_f),
            "valor": round(val_exibir, 2),
            "data_ordenacao": dt_str or "9999-12-31",
            "prioridade": 0 if st_f != "paga" else 2,
            "on_click": (lambda _, _cid=cid: on_tap_fatura(_cid)) if callable(on_tap_fatura) else None,
        })

    contas_pendentes: list[dict[str, Any]] = []
    contas_fixas_pagas: list[dict[str, Any]] = []

    if isinstance(pacote_cal_data, dict):
        for cf in (pacote_cal_data.get("cartoes_faturas") or []):
            if not isinstance(cf, dict):
                continue
            dt_obj = normalizar_data_segura(cf.get("data_vencimento_original") or cf.get("data_vencimento"))
            dt_v = dt_obj.isoformat() if dt_obj else None
            f_m = cf.get("fatura_mes")
            f_a = cf.get("fatura_ano")
            no_per = (
                (mes and ano and f_m is not None and f_a is not None and int(f_m) == int(mes) and int(f_a) == int(ano))
                or _data_no_periodo(dt_v, mes=mes, ano=ano, data_ini=data_ini, data_fim=data_fim)
            )
            if not no_per:
                continue
            cid = str(cf.get("cartao_id") or "")
            fid = str(cf.get("fatura_id") or "")
            if (fid and fid in faturas_vistas) or (cid and cid in faturas_vistas):
                continue
            val_tot = _num(cf.get("valor_total", cf.get("fatura_valor", 0.0)))
            val_pg = _num(cf.get("valor_pago", cf.get("fatura_pago", 0.0)))
            st_f = str(cf.get("status") or "").strip().lower()
            val_pend = max(0.0, val_tot - val_pg) if st_f != "paga" else 0.0
            val_exibir = val_pend if val_pend > 0.005 else (val_tot if val_tot > 0.005 else 0.0)
            if val_exibir <= 0.005:
                continue
            if fid:
                faturas_vistas.add(fid)
            if cid:
                faturas_vistas.add(cid)
            nome_c = str(cf.get("cartao_nome") or cf.get("nome") or "Cartão")
            itens.append({
                "tipo": "fatura",
                "cartao_id": cid or None,
                "fatura_id": fid or None,
                "titulo": nome_c if "cartão" in nome_c.lower() else f"Cartão {nome_c}",
                "prazo": _prazo_cartao(int(cf.get("dia_fechamento", 0) or 0), int(cf.get("dia_vencimento", 0) or 0), dt_v, st_f),
                "valor": round(val_exibir, 2),
                "data_ordenacao": dt_v or "9999-12-31",
                "prioridade": 0 if st_f != "paga" else 2,
                "on_click": (lambda _, _cid=cid: on_tap_fatura(_cid)) if callable(on_tap_fatura) else None,
            })

        dias_cal = pacote_cal_data.get("dias") or []
        dias_iter: list[tuple[str, dict]] = []
        if isinstance(dias_cal, list):
            for info_dia in dias_cal:
                if isinstance(info_dia, dict):
                    dt_k = str(info_dia.get("data") or "")[:10]
                    if info_dia.get("no_periodo_filtro") is False:
                        continue
                    if dt_k and not _data_no_periodo(dt_k, mes=mes, ano=ano, data_ini=data_ini, data_fim=data_fim):
                        continue
                    dias_iter.append((dt_k, info_dia))
        elif isinstance(dias_cal, dict):
            for dia_k, info_dia in sorted(dias_cal.items()):
                if isinstance(info_dia, dict):
                    dias_iter.append((str(dia_k)[:10], info_dia))

        for dia_k, info_dia in sorted(dias_iter, key=lambda pair: pair[0]):
            for l in (info_dia.get("lancamentos") or []):
                if not isinstance(l, dict):
                    continue
                if str(l.get("tipo") or "").strip().lower() != "despesa":
                    continue
                if l.get("neutro_caixinha") or l.get("cartao_id"):
                    continue
                val_l = _num(l.get("valor", 0.0))
                if val_l <= 0.005:
                    continue
                st_l = str(l.get("status") or "").strip().lower()
                dt_obj = normalizar_data_segura(l.get("data_vencimento") or l.get("data") or dia_k)
                dt_s = dt_obj.isoformat() if dt_obj else ""
                titulo_l = str(
                    l.get("descricao") or l.get("categoria_nome") or l.get("categoria") or l.get("pote_nome") or "Conta"
                ).strip()
                if st_l != "pago":
                    contas_pendentes.append({
                        "tipo": "conta",
                        "titulo": titulo_l,
                        "prazo": _formatar_prazo_data(dt_s, hoje_ref),
                        "valor": round(val_l, 2),
                        "data_ordenacao": dt_s or "9999-12-31",
                        "prioridade": 1,
                        "on_click": on_tap_conta,
                    })
                else:
                    pote_pos = l.get("pote_posicao")
                    regra_l = str(l.get("regra") or "").strip().lower()
                    if (pote_pos == 1) or (str(pote_pos) == "1") or (regra_l == "essencial"):
                        contas_fixas_pagas.append({
                            "tipo": "conta",
                            "titulo": titulo_l,
                            "prazo": _formatar_prazo_data(dt_s, hoje_ref, prefixo_pago="Conta fixa · Pago"),
                            "valor": round(val_l, 2),
                            "data_ordenacao": dt_s or "9999-12-31",
                            "prioridade": 3,
                            "on_click": on_tap_conta,
                        })

    faturas_abertas = sorted([it for it in itens if it["prioridade"] == 0], key=lambda x: (x["data_ordenacao"], -x["valor"]))
    contas_pendentes.sort(key=lambda x: (x["data_ordenacao"], -x["valor"]))
    faturas_pagas = sorted([it for it in itens if it["prioridade"] == 2], key=lambda x: (-x["valor"], x["data_ordenacao"]))
    contas_fixas_pagas.sort(key=lambda x: (-x["valor"], x["data_ordenacao"]))

    selecionados: list[dict[str, Any]] = []
    if faturas_abertas and contas_pendentes:
        selecionados.append(faturas_abertas[0])
        selecionados.append(contas_pendentes[0])
    else:
        for grupo in (faturas_abertas, contas_pendentes, faturas_pagas, contas_fixas_pagas):
            for it in grupo:
                if len(selecionados) >= 2:
                    break
                selecionados.append(it)
            if len(selecionados) >= 2:
                break
    return selecionados[:2]


def _extrair_demboxes(r_caixinhas: dict[str, Any] | None, r_potes_ui: dict[str, Any] | None) -> dict[str, Any]:
    caix_d = r_caixinhas if isinstance(r_caixinhas, dict) else {}
    potes_raw = (r_potes_ui or {}).get("potes") or [] if isinstance(r_potes_ui, dict) else []
    mapa_potes_id = {
        str(p.get("id")): p for p in potes_raw if isinstance(p, dict) and p.get("id")
    }
    lista_bruta = caix_d.get("caixinhas") or caix_d.get("itens") or []
    itens: list[dict[str, Any]] = []
    soma_guardado = 0.0
    soma_consumido = 0.0
    soma_compromissos = 0.0

    for cx in lista_bruta:
        if not isinstance(cx, dict) or cx.get("ativo") is False:
            continue
        pote_nome, pote_cor = _resolver_badge_pote_dembox(cx, mapa_potes_id)
        saldo_atual = _num(cx.get("saldo_atual", 0.0))
        valor_meta = _num(cx.get("valor_meta", 0.0))
        total_gasto = _num(cx.get("total_gasto", cx.get("gasto_periodo", 0.0)))
        compromissos_cx = _num(cx.get("compromissos", cx.get("total_compromissos", 0.0)))
        sobra_cx = round(saldo_atual - compromissos_cx, 2)

        if saldo_atual > 0:
            soma_guardado += saldo_atual
        soma_consumido += max(0.0, total_gasto)
        soma_compromissos += max(0.0, compromissos_cx)

        item_norm = dict(cx)
        item_norm.update({
            "id": str(cx.get("id") or ""),
            "nome": str(cx.get("nome") or "DemBox").strip(),
            "saldo_atual": round(saldo_atual, 2),
            "valor_meta": round(valor_meta, 2),
            "total_gasto": round(total_gasto, 2),
            "compromissos": round(compromissos_cx, 2),
            "sobra": sobra_cx,
            "pote_nome": pote_nome,
            "pote_cor": pote_cor,
            "cor": str(cx.get("cor") or pote_cor or "#10B981"),
            "icone": str(cx.get("icone") or "savings"),
        })
        itens.append(item_norm)

    guardado_tot = _num(
        caix_d.get("total_guardado")
        if caix_d.get("total_guardado") is not None
        else (caix_d.get("total_saldo") if caix_d.get("total_saldo") is not None else soma_guardado)
    )
    consumido_tot = _num(
        caix_d.get("total_consumido")
        if caix_d.get("total_consumido") is not None
        else (caix_d.get("total_gasto") if caix_d.get("total_gasto") is not None else soma_consumido)
    )
    compromissos_tot = _num(
        caix_d.get("total_compromissos") if caix_d.get("total_compromissos") is not None else soma_compromissos
    )
    return {
        "guardado": round(guardado_tot, 2),
        "consumido": round(consumido_tot, 2),
        "compromissos": round(compromissos_tot, 2),
        "itens": itens,
    }


def _calcular_dados_sobra_puro(
    *,
    receitas: float,
    despesas: float,
    pct_investimento: float = 50.0,
    protecao_fluxo: dict[str, Any] | None = None,
    travar_pelo_teto_seguro: bool = True,
    potes: list[dict[str, Any]] | None = None,
    piso_custos_fixos: float = 1150.0,
    potes_liberados: set[int] | None = None,
    gastos_mes_anterior: dict | None = None,
    media_3m_dia_a_dia: float = 0.0,
    dia_a_dia_teto_manual: float | None = None,
    modos_potes: dict | None = None,
    eh_mes_fechado: bool = False,
    plano_ondas: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Replica exatamente `calcular_rateio_sobra` (sem importar Flet/UI) usando o
    motor oficial `core.potes.calcular_arquitetura_unificada_potes`.
    """
    rec = round(_num(receitas), 2)
    desp = round(_num(despesas), 2)
    pct_inv = round(max(0.0, min(100.0, _num(pct_investimento, 50.0))), 1)
    pct_livre = round(100.0 - pct_inv, 1)

    # Anti-falso-zero: se protecao_fluxo indicar `sem_movimentos`, trata como ausente
    pf_valido = (
        protecao_fluxo
        if isinstance(protecao_fluxo, dict) and not protecao_fluxo.get("sem_movimentos")
        else None
    )

    if potes and isinstance(potes, list) and len(potes) >= 1:
        res_unif = P.calcular_arquitetura_unificada_potes(
            receitas=rec,
            potes=potes,
            piso_custos_fixos=piso_custos_fixos,
            slider_pct_investimento=pct_inv,
            protecao_fluxo=pf_valido,
            travar_pelo_teto_seguro=travar_pelo_teto_seguro,
            potes_liberados=potes_liberados,
            gastos_mes_anterior=gastos_mes_anterior,
            media_3m_dia_a_dia=media_3m_dia_a_dia,
            dia_a_dia_teto_manual=dia_a_dia_teto_manual,
            modos_potes=modos_potes,
            eh_mes_fechado=eh_mes_fechado,
            plano_ondas=plano_ondas,
        )
        cl = res_unif["caixa_livre"]
        b = res_unif["blindagem"]
        sobra_livre = cl["sobra_livre_disponivel"]
        sobra_proj = cl["sobra_livre_projetada"]
        sobra_mes = cl.get("sobra_mes", cl["teto_orcamento"])

        em_deficit_real = (rec - desp) < -0.005 and sobra_livre <= 0.005
        tem_sobra_real = (sobra_livre > 0.005) or (not eh_mes_fechado and sobra_mes > 0.005 and not em_deficit_real)

        return {
            "receitas": rec,
            "despesas": desp,
            "sobra": sobra_livre,
            "sobra_mes": sobra_mes,
            "sobra_projetada": sobra_proj,
            "teto_caixa_livre": cl["teto_orcamento"],
            "pct_caixa_livre": cl["pct_orcamento"],
            "tem_sobra": tem_sobra_real,
            "zerada": abs(sobra_mes) < 0.005 and abs(sobra_livre) < 0.005 and not em_deficit_real,
            "em_deficit": em_deficit_real,
            "deficit": round(abs(rec - desp), 2) if (rec - desp) < -0.005 else 0.0,
            "pct_investimento": pct_inv,
            "pct_livre": pct_livre,
            "valor_investimento": cl["liberdade_disponivel_hoje"],
            "valor_livre_culpa": cl["prazeres_disponivel_hoje"],
            "valor_investimento_projetado": cl["liberdade_restante_projetado"],
            "valor_livre_projetado": cl["prazeres_restante_projetado"],
            "teto_investimento": cl["liberdade_teto"],
            "teto_livre_culpa": cl["prazeres_teto"],
            "gasto_investimento": cl["liberdade_gasto"],
            "gasto_livre_culpa": cl["prazeres_gasto"],
            "prazeres_excedido": cl.get("prazeres_excedido", 0.0),
            "prazeres_gasto_mes_anterior": cl.get("prazeres_gasto_mes_anterior", 0.0),
            "dia_a_dia_base_anterior": cl.get("dia_a_dia_base_anterior", 0.0),
            "nome_investimento": cl.get("liberdade_nome", "Liberdade"),
            "nome_livre_culpa": cl.get("prazeres_nome", "Prazeres"),
            "retido_outros_potes": res_unif["retido_outros_potes"],
            "menor_saldo_futuro": b["menor_saldo_futuro"],
            "teto_seguro_gasto": b["teto_seguro_gasto"],
            "sobra_falsa_travada": b["sobra_falsa_travada"],
            "valor_aguardando_blindagem": b.get("valor_aguardando_blindagem", b["sobra_falsa_travada"]),
            "tem_armadilha_fluxo": b["tem_armadilha_fluxo"],
            "fica_negativo_no_meio": b["fica_negativo_no_meio"],
            "data_gargalo": b["data_gargalo"],
            "proxima_entrada_data": b["proxima_entrada_data"],
            "proxima_entrada_valor": b["proxima_entrada_valor"],
            "travar_pelo_teto_seguro": bool(travar_pelo_teto_seguro),
            "origem_trava": b.get("origem_trava", "livre"),
            "potes_atualizados": res_unif["potes"],
            "soma_percentuais": res_unif["soma_percentuais"],
            "eh_mes_fechado": res_unif.get("eh_mes_fechado", False),
            "arquitetura_unificada": True,
        }

    # Fallback sem potes cadastrados
    sobra = round(rec - desp, 2)
    val_inv_proj = round(sobra * (pct_inv / 100.0), 2) if sobra > 0 else 0.0
    val_livre_proj = round(sobra - val_inv_proj, 2) if sobra > 0 else 0.0
    deficit = round(abs(sobra), 2) if sobra < 0 else 0.0

    pf = pf_valido if isinstance(pf_valido, dict) else {}
    tem_pf = bool(pf and ("teto_seguro_gasto" in pf or "menor_saldo_futuro" in pf))
    menor_saldo_futuro = round(_num(pf.get("menor_saldo_futuro"), sobra), 2) if tem_pf else sobra
    res_teto = P.calcular_teto_seguro_gastavel(
        sobra_projetada=max(0.0, sobra),
        menor_saldo_futuro=menor_saldo_futuro,
        pct_investimento=pct_inv,
        travar_pelo_pior_dia=travar_pelo_teto_seguro,
    )
    teto_seguro = res_teto["teto_seguro_gasto"]
    return {
        "receitas": rec,
        "despesas": desp,
        "sobra": sobra,
        "sobra_mes": max(0.0, sobra),
        "sobra_projetada": sobra,
        "teto_caixa_livre": max(0.0, sobra),
        "pct_caixa_livre": round((sobra / rec * 100.0), 2) if rec > 0 else 0.0,
        "tem_sobra": sobra > 0,
        "zerada": abs(sobra) < 0.005,
        "em_deficit": sobra < -0.005,
        "deficit": deficit,
        "pct_investimento": pct_inv,
        "pct_livre": pct_livre,
        "valor_investimento": val_inv_proj,
        "valor_livre_culpa": teto_seguro,
        "valor_investimento_projetado": val_inv_proj,
        "valor_livre_projetado": val_livre_proj,
        "teto_investimento": val_inv_proj,
        "teto_livre_culpa": val_livre_proj,
        "gasto_investimento": 0.0,
        "gasto_livre_culpa": 0.0,
        "menor_saldo_futuro": menor_saldo_futuro,
        "teto_seguro_gasto": teto_seguro,
        "sobra_falsa_travada": res_teto["sobra_falsa_travada"],
        "valor_aguardando_blindagem": round(max(0.0, val_livre_proj - teto_seguro), 2),
        "tem_armadilha_fluxo": res_teto["tem_armadilha_fluxo"],
        "fica_negativo_no_meio": res_teto["fica_negativo_no_meio"],
        "data_gargalo": pf.get("data_gargalo") if tem_pf else None,
        "proxima_entrada_data": pf.get("proxima_entrada_data") if tem_pf else None,
        "proxima_entrada_valor": round(_num(pf.get("proxima_entrada_valor")), 2) if tem_pf else 0.0,
        "travar_pelo_teto_seguro": bool(travar_pelo_teto_seguro),
        "eh_mes_fechado": False,
        "arquitetura_unificada": False,
    }


def _reconstruir_calendario_de_lancamentos(
    lancamentos: list[dict[str, Any]],
    *,
    mes: int,
    ano: int,
    data_inicio: str,
    data_fim: str,
    saldo_contas: float = 0.0,
    modo_saldo: str = "isolado",
) -> dict[str, Any]:
    """
    Reconstrói o pacote de calendário (`dias`, `kpis`, `acumulados_por_dia`,
    `protecao_fluxo`) a partir de uma lista unificada de lançamentos quando a RPC
    do calendário vier vazia/inconsistente frente às receitas/despesas do período.
    """
    m = max(1, min(12, int(mes)))
    a = int(ano)
    ult_dia = calendar.monthrange(a, m)[1]
    ini_mes = date(a, m, 1)
    fim_mes = date(a, m, ult_dia)
    di = normalizar_data_segura(data_inicio) or ini_mes
    df = normalizar_data_segura(data_fim) or fim_mes
    if df < di:
        di, df = df, di
    di_iso, df_iso = di.isoformat(), df.isoformat()

    dias_map: dict[str, dict[str, Any]] = {}
    rec_tot = 0.0
    desp_tot = 0.0
    desp_cta = 0.0
    desp_crt = 0.0
    dias_ent: set[str] = set()
    dias_sai: set[str] = set()
    qtd_mes = 0

    for idx_l, it in enumerate(lancamentos or []):
        if not isinstance(it, dict):
            continue
        dt_obj = (
            normalizar_data_segura(it.get("data_vencimento"))
            or normalizar_data_segura(it.get("data"))
        )
        if dt_obj is None:
            continue
        dt_iso = dt_obj.isoformat()
        if not (di <= dt_obj <= df):
            continue
        tp = str(it.get("tipo") or "Despesa").strip()
        tp_low = tp.lower()
        subt = str(it.get("subtipo") or "").strip().lower()
        forma = str(it.get("forma_movimentacao") or "").strip().lower()
        if "transfer" in tp_low or "transfer" in forma:
            continue
        val = _num(it.get("valor", 0.0))
        if val <= 0.005:
            continue
        neutro_cx = bool(it.get("neutro_caixinha")) or (subt == "consumo caixinha")
        tem_cartao = bool(it.get("cartao_id") or it.get("fatura_id"))

        cat_rel = it.get("categorias") if isinstance(it.get("categorias"), dict) else {}
        cta_rel = it.get("contas") if isinstance(it.get("contas"), dict) else {}
        crt_rel = it.get("cartoes") if isinstance(it.get("cartoes"), dict) else {}

        bucket = dias_map.setdefault(
            dt_iso,
            {
                "data": dt_iso,
                "dia": dt_obj.day,
                "mes": dt_obj.month,
                "ano": dt_obj.year,
                "no_mes_atual": (dt_obj.year == a and dt_obj.month == m),
                "no_periodo_filtro": True,
                "total_receitas": 0.0,
                "total_despesas": 0.0,
                "despesas_conta": 0.0,
                "despesas_cartao": 0.0,
                "qtd_lancamentos": 0,
                "lancamentos": [],
            },
        )
        bucket["qtd_lancamentos"] += 1
        qtd_mes += 1
        if tp_low == "receita":
            bucket["total_receitas"] = round(bucket["total_receitas"] + val, 2)
            rec_tot += val
            dias_ent.add(dt_iso)
        elif tp_low == "despesa" and not neutro_cx:
            bucket["total_despesas"] = round(bucket["total_despesas"] + val, 2)
            desp_tot += val
            dias_sai.add(dt_iso)
            if tem_cartao:
                bucket["despesas_cartao"] = round(bucket["despesas_cartao"] + val, 2)
                desp_crt += val
            else:
                bucket["despesas_conta"] = round(bucket["despesas_conta"] + val, 2)
                desp_cta += val

        bucket["lancamentos"].append({
            "id": str(it.get("id") or f"fb-{dt_iso}-{idx_l}"),
            "data": dt_iso,
            "data_compra": (normalizar_data_segura(it.get("data")) or dt_obj).isoformat(),
            "data_vencimento": dt_iso,
            "tipo": tp,
            "subtipo": it.get("subtipo"),
            "valor": round(val, 2),
            "descricao": it.get("descricao"),
            "status": it.get("status"),
            "regra": it.get("regra"),
            "forma_movimentacao": it.get("forma_movimentacao"),
            "conta_id": it.get("conta_id"),
            "cartao_id": it.get("cartao_id"),
            "fatura_id": it.get("fatura_id"),
            "caixinha_id": it.get("caixinha_id"),
            "pote_id": it.get("pote_id"),
            "pote_posicao": (it.get("potes") or {}).get("posicao") if isinstance(it.get("potes"), dict) else it.get("pote_posicao"),
            "categoria_id": it.get("categoria_id"),
            "categoria_nome": it.get("categoria_nome") or cat_rel.get("nome") or "Sem Categoria",
            "categoria_cor": it.get("categoria_cor") or cat_rel.get("cor") or "#64748B",
            "conta_nome": it.get("conta_nome") or cta_rel.get("nome") or "",
            "cartao_nome": it.get("cartao_nome") or crt_rel.get("nome") or "",
            "created_at": str(it.get("created_at") or it.get("criado_em") or ""),
            "neutro_caixinha": neutro_cx,
        })

    dias_ord = sorted(dias_map.values(), key=lambda x: x["data"])
    maior_saida = max((d["total_despesas"] for d in dias_ord), default=0.0)
    pacote = {
        "mes": m,
        "ano": a,
        "inicio_mes": ini_mes.isoformat(),
        "fim_mes": fim_mes.isoformat(),
        "filtro_inicio": di_iso,
        "filtro_fim": df_iso,
        "eh_periodo_parcial": (di_iso != ini_mes.isoformat() or df_iso != fim_mes.isoformat()),
        "eh_multi_mes": (di.year != df.year or di.month != df.month),
        "grid_inicio": di_iso,
        "grid_fim": df_iso,
        "saldo_contas_consolidado": round(_num(saldo_contas), 2),
        "saldo_base_inicial": 0.0,
        "modo_saldo": modo_saldo,
        "kpis": {
            "receitas_mes": round(rec_tot, 2),
            "despesas_mes": round(desp_tot, 2),
            "resultado_mes": round(rec_tot - desp_tot, 2),
            "despesas_conta_mes": round(desp_cta, 2),
            "despesas_cartao_mes": round(desp_crt, 2),
            "dias_com_saida": len(dias_sai),
            "dias_com_entrada": len(dias_ent),
            "qtd_lancamentos_mes": qtd_mes,
            "maior_saida_dia": round(maior_saida, 2),
        },
        "dias": dias_ord,
        "acumulados_por_dia": {},
        "cartoes_faturas": [],
        "despesas_por_categoria": [],
        "receitas_por_categoria": [],
        "_reconstruido_de_lancamentos": True,
    }
    if dias_ord:
        try:
            db.recalcular_modo_calendario(pacote, modo_saldo, saldo_contas=saldo_contas)
        except Exception as ex_rec:
            logger.warning(
                "[DashboardService] Aviso ao recalcular calendário reconstruído: %s",
                _sec.sanitizar_mensagem_log(ex_rec),
            )
    return pacote


# =============================================================================
# DATACLASS CANÔNICA: DashboardSnapshot
# =============================================================================
@dataclass
class DashboardSnapshot:
    """Snapshot unificado, consistente e pronto para consumo Desktop e Mobile."""

    user_id: str
    perfil_id: str | None
    data_inicio: str
    data_fim: str
    mes: int
    ano: int
    mes_nome_lower: str
    fetched_at: float = field(default_factory=time.monotonic)
    from_cache: bool = False
    request_id: int = 0
    error_msg: str | None = None
    degraded_blocks: list[str] = field(default_factory=list)
    query_count: int = 0

    # KPIs principais (invariante garantida)
    receitas: float = 0.0
    despesas: float = 0.0
    saldo: float = 0.0
    saldo_contas: float = 0.0
    qtd_entradas: int = 0
    qtd_lancamentos: int = 0
    faturas_abertas: float = 0.0
    qtd_cartoes: int = 0

    # Caixa Livre / Pior Dia / Teto Seguro / Sobra (Fonte Única PC == Mobile)
    livre_gastar: float = 0.0
    livre_real_hoje: float = 0.0
    livre_projetado_mes: float = 0.0
    competencia_tipo: str = "atual"
    competencia_label: str = ""
    competencia_abrev: str = ""
    subtitulo_prefixo: str = "Com pendentes:"
    teto_seguro: float = 0.0
    menor_saldo_futuro: float = 0.0
    sobra_falsa_travada: float = 0.0
    tem_armadilha_fluxo: bool = False
    travado_pior_dia: bool = False
    protegido_texto: str = "Com pendentes: R$ 0,00 ›"
    livre_gastar_detalhe: dict[str, Any] = field(default_factory=dict)
    sugestao_guardar_pct: float = 50.0
    meta_liberdade_guardado: float = 0.0
    meta_liberdade_alvo: float = 0.0
    prazeres_gasto: float = 0.0
    prazeres_limite: float = 0.0
    dados_sobra: dict[str, Any] = field(default_factory=dict)
    protecao_fluxo: dict[str, Any] = field(default_factory=dict)

    # Blocos estruturais
    overview: dict[str, Any] = field(default_factory=dict)
    pacote_periodo: dict[str, Any] = field(default_factory=dict)
    pacote_cal: dict[str, Any] = field(default_factory=dict)
    potes_resumo: dict[str, Any] = field(default_factory=dict)
    potes: list[dict[str, Any]] = field(default_factory=list)
    despesas_por_categoria: list[dict[str, Any]] = field(default_factory=list)
    receitas_por_categoria: list[dict[str, Any]] = field(default_factory=list)
    resumo_caixinhas: dict[str, Any] = field(default_factory=dict)
    demboxes: dict[str, Any] = field(default_factory=lambda: {"guardado": 0.0, "consumido": 0.0, "compromissos": 0.0, "itens": []})
    resumo_cartoes: dict[str, Any] = field(default_factory=dict)
    faturas_proximas: list[dict[str, Any]] = field(default_factory=list)
    faturas_todas_abertas: list[dict[str, Any]] = field(default_factory=list)
    qtd_pendencias_15d: int = 0
    total_pendencias_15d: float = 0.0
    transacoes_periodo: list[dict[str, Any]] = field(default_factory=list)
    transacoes_recentes: list[dict[str, Any]] = field(default_factory=list)
    historico_mensal: list[dict[str, Any]] = field(default_factory=list)
    plano_ondas: dict[str, Any] = field(default_factory=dict)
    resumo_trabalho: dict[str, Any] | None = None

    @property
    def qtd_receitas(self) -> int:
        return self.qtd_entradas

    @property
    def qtd_despesas(self) -> int:
        return self.qtd_lancamentos

    def clone(self, *, from_cache: bool | None = None, request_id: int | None = None, query_count: int | None = None) -> "DashboardSnapshot":
        """Retorna cópia isolada para que mutações na UI jamais envenenem o cache da sessão."""
        copia = copy.deepcopy(self)
        if from_cache is not None:
            copia.from_cache = from_cache
        if request_id is not None:
            copia.request_id = request_id
        if query_count is not None:
            copia.query_count = query_count
        return copia

    def to_desktop_state(
        self,
        *,
        on_tap_fatura: Callable | None = None,
        on_tap_conta: Callable | None = None,
    ) -> dict[str, Any]:
        """Converte o snapshot no dicionário oficial esperado por `construir_dashboard_desktop`."""
        def _bind(itens: list[dict[str, Any]]) -> list[dict[str, Any]]:
            saida: list[dict[str, Any]] = []
            for it in itens:
                c = dict(it)
                if c.get("tipo") == "fatura" and callable(on_tap_fatura):
                    cid = c.get("cartao_id")
                    c["on_click"] = lambda _, _cid=cid: on_tap_fatura(_cid)
                elif c.get("tipo") == "conta" and callable(on_tap_conta):
                    c["on_click"] = on_tap_conta
                saida.append(c)
            return saida

        return {
            "carregando": False,
            "is_loading": False,
            "error_msg": self.error_msg,
            "mes": self.mes,
            "ano": self.ano,
            "mes_nome_lower": self.mes_nome_lower,
            "livre_gastar": self.livre_gastar,
            "livre_real_hoje": self.livre_real_hoje,
            "livre_projetado_mes": self.livre_projetado_mes,
            "competencia_tipo": self.competencia_tipo,
            "competencia_label": self.competencia_label,
            "competencia_abrev": self.competencia_abrev,
            "subtitulo_prefixo": self.subtitulo_prefixo,
            "protegido_texto": self.protegido_texto,
            "travado_pior_dia": self.travado_pior_dia,
            "tem_armadilha_fluxo": self.tem_armadilha_fluxo,
            "teto_seguro": self.teto_seguro,
            "livre_gastar_detalhe": copy.deepcopy(self.livre_gastar_detalhe),
            "sugestao_guardar_pct": self.sugestao_guardar_pct,
            "receitas": self.receitas,
            "qtd_receitas": self.qtd_entradas,
            "qtd_entradas": self.qtd_entradas,
            "despesas": self.despesas,
            "qtd_despesas": self.qtd_lancamentos,
            "qtd_lancamentos": self.qtd_lancamentos,
            "faturas_abertas": self.faturas_abertas,
            "qtd_cartoes": self.qtd_cartoes,
            "faturas_proximas": _bind(self.faturas_proximas),
            "faturas_todas_abertas": _bind(self.faturas_todas_abertas),
            "qtd_pendencias_15d": self.qtd_pendencias_15d,
            "total_pendencias_15d": self.total_pendencias_15d,
            "meta_liberdade_guardado": self.meta_liberdade_guardado,
            "meta_liberdade_alvo": self.meta_liberdade_alvo,
            "prazeres_gasto": self.prazeres_gasto,
            "prazeres_limite": self.prazeres_limite,
            "despesas_por_categoria": list(self.despesas_por_categoria),
            "receitas_por_categoria": list(self.receitas_por_categoria),
            "demboxes": copy.deepcopy(self.demboxes),
            "potes": [dict(p) for p in self.potes],
            "transacoes_recentes": [dict(t) for t in self.transacoes_recentes],
            "historico_mensal": [dict(h) for h in self.historico_mensal],
            "pacote_cal": copy.deepcopy(self.pacote_cal),
        }

    def to_mobile_state(
        self,
        *,
        on_tap_fatura: Callable | None = None,
        on_tap_conta: Callable | None = None,
    ) -> dict[str, Any]:
        """Converte o snapshot no dicionário oficial esperado pela Home Mobile."""
        caix_d = self.resumo_caixinhas if isinstance(self.resumo_caixinhas, dict) else {}
        demboxes_tot = _num(
            caix_d.get("total_saldo")
            if caix_d.get("total_saldo") is not None
            else (
                caix_d.get("total_guardado")
                if caix_d.get("total_guardado") is not None
                else caix_d.get("saldo_total", self.demboxes.get("guardado", 0.0))
            )
        )
        demboxes_guardado = _num(caix_d.get("total_guardado", max(0.0, demboxes_tot)))
        demboxes_meta = _num(
            caix_d.get("total_meta")
            if caix_d.get("total_meta") is not None
            else caix_d.get("meta_total", 0.0)
        )
        dividas_tot = _num(caix_d.get("total_dividas_meta", 0.0))
        dividas_pago = _num(caix_d.get("total_dividas_guardado", 0.0))
        guardar_m = self.meta_liberdade_guardado if self.meta_liberdade_guardado > 0.005 else max(0.0, demboxes_guardado)

        proximos_m = _extrair_proximos_vencimentos_mobile(
            self.resumo_cartoes,
            self.pacote_cal,
            mes=self.mes,
            ano=self.ano,
            data_ini=self.data_inicio,
            data_fim=self.data_fim,
            on_tap_fatura=on_tap_fatura,
            on_tap_conta=on_tap_conta,
        )

        return {
            "carregando": False,
            "is_loading": False,
            "error_msg": self.error_msg,
            "livre_gastar": self.livre_gastar,
            "livre_real_hoje": self.livre_real_hoje,
            "livre_projetado_mes": self.livre_projetado_mes,
            "competencia_tipo": self.competencia_tipo,
            "competencia_label": self.competencia_label,
            "competencia_abrev": self.competencia_abrev,
            "subtitulo_prefixo": self.subtitulo_prefixo,
            "protegido_texto": self.protegido_texto,
            "travado_pior_dia": self.travado_pior_dia,
            "tem_armadilha_fluxo": self.tem_armadilha_fluxo,
            "teto_seguro": self.teto_seguro,
            "livre_gastar_detalhe": copy.deepcopy(self.livre_gastar_detalhe),
            "receitas": self.receitas,
            "despesas": self.despesas,
            "faturas": self.faturas_abertas,
            "proximos_vencimentos": proximos_m,
            "potes": [dict(p) for p in self.potes],
            "despesas_por_categoria": list(self.despesas_por_categoria),
            "receitas_por_categoria": list(self.receitas_por_categoria),
            "meta_guardar_atual": round(guardar_m, 2),
            "meta_guardar_alvo": self.meta_liberdade_alvo,
            "demboxes_total": round(demboxes_tot, 2),
            "demboxes_meta": round(demboxes_meta, 2),
            "dividas_total": round(dividas_tot, 2),
            "dividas_pago": round(dividas_pago, 2),
            "plano_ondas": copy.deepcopy(self.plano_ondas),
        }


# =============================================================================
# CACHE EM SESSÃO (ISOLADO POR SESSÃO + USER_ID, ANTI-CACHE-POISONING)
# =============================================================================
def _obter_session_ctx(page: Any = None) -> _sec.UserSessionContext:
    if page is not None:
        return _sec.obter_ou_criar_sessao_pagina(page)
    return _sec.obter_sessao_ativa()


def _obter_epoch_invalidacao(ctx: _sec.UserSessionContext) -> int:
    try:
        return int(ctx.cache_ram.get("_dashboard_cache_epoch") or 0)
    except Exception:
        return 0


def _obter_store_cache(
    *,
    page: Any = None,
    session: Any = None,
) -> tuple[dict[tuple, dict[str, Any]], _sec.UserSessionContext]:
    """
    Resolve o dicionário de cache estritamente isolado para a sessão atual.
    Prioriza `session` explícito (ex: dict/`page.session` em testes), depois
    `page.session` espelhado com `UserSessionContext.cache_ram["dashboard_snapshots"]`.
    """
    ctx = _obter_session_ctx(page)

    # 1. Se um objeto `session` foi passado explicitamente (ex: dict isolado por sessão)
    if session is not None:
        if isinstance(session, dict):
            store = session.get(_SESSION_CACHE_KEY)
            if not isinstance(store, dict):
                store = {}
                session[_SESSION_CACHE_KEY] = store
            return store, ctx
        # Flet Session com .store ou .get/.set
        store_attr = getattr(session, "store", None)
        if store_attr is not None:
            try:
                store = store_attr.get(_SESSION_CACHE_KEY)
                if not isinstance(store, dict):
                    store = {}
                    store_attr.set(_SESSION_CACHE_KEY, store)
                return store, ctx
            except Exception:
                pass
        if hasattr(session, "get") and hasattr(session, "set"):
            try:
                store = session.get(_SESSION_CACHE_KEY)
                if not isinstance(store, dict):
                    store = {}
                    session.set(_SESSION_CACHE_KEY, store)
                return store, ctx
            except Exception:
                pass

    # 2. Usa `UserSessionContext.cache_ram["dashboard_snapshots"]` (100% isolado por page)
    #    e espelha a referência em `page.session` quando `page` existir.
    with ctx.lock:
        store = ctx.cache_ram.get("dashboard_snapshots")
        if not isinstance(store, dict):
            store = {}
            ctx.cache_ram["dashboard_snapshots"] = store

    if page is not None:
        try:
            sess_store = session_get(page, _SESSION_CACHE_KEY)
            if sess_store is not store:
                session_set(page, _SESSION_CACHE_KEY, store)
        except Exception:
            pass

    return store, ctx


def _resolver_user_id(user_id: str | None = None, page: Any = None) -> str:
    """
    Resolve o identificador do usuário priorizando sempre a sessão autenticada
    (`db.usuario_atual().id`). Quando há sessão autenticada, `user_id` externo
    divergente é rejeitado com `PermissionError` e `session_get` divergente é
    ignorado em favor do uid autenticado. Em modo Web sem sessão autenticada,
    retorna sempre `'anon'`.
    """
    auth_uid: str | None = None
    try:
        u = db.usuario_atual()
        if u and getattr(u, "id", None):
            auth_uid = str(u.id).strip() or None
    except Exception:
        auth_uid = None

    if auth_uid:
        if user_id is not None and str(user_id).strip() and str(user_id).strip() != auth_uid:
            raise PermissionError("Acesso negado: identificador de usuário diverge da sessão autenticada.")
        return auth_uid

    if _sec.eh_modo_web(page):
        return "anon"

    if user_id is not None and str(user_id).strip():
        return str(user_id).strip()
    if page is not None:
        uid_sess = session_get(page, "user_id")
        if uid_sess:
            return str(uid_sess).strip()
    return "anon"


def _resolver_perfil_id(perfil_id: str | None = None, page: Any = None) -> str:
    if perfil_id is not None and str(perfil_id).strip():
        return str(perfil_id).strip()
    if page is not None:
        # Prioriza chaves reais de core/membro_state.py (Casa <-> Membro <-> Trabalho)
        modo = session_get(page, "visao_membro_modo", None)
        m_id = session_get(page, "visao_membro_id", None)
        t_id = session_get(page, "visao_trabalho_id", None)
        if modo == "trabalho" and t_id:
            return f"trabalho:{t_id}"
        if modo == "membro" and m_id:
            return f"membro:{m_id}"
        if modo == "casa":
            return "casa"
        for k in ("perfil_ativo_id", "membro_ativo_id", "visao_membros_chave"):
            v = session_get(page, k)
            if v:
                return str(v).strip()
    try:
        ctx = _sec.obter_sessao_ativa()
        v_ctx = getattr(ctx, "visao_membros_chave", None)
        if v_ctx:
            return str(v_ctx)
    except Exception:
        pass
    return "default"


def _resolver_periodo(
    *,
    data_inicio: str | date | datetime | None = None,
    data_fim: str | date | datetime | None = None,
    mes: int | None = None,
    ano: int | None = None,
) -> tuple[str, str, int, int]:
    hoje_d = _hoje_padrao()
    di_obj = normalizar_data_segura(data_inicio)
    df_obj = normalizar_data_segura(data_fim)

    if di_obj and df_obj:
        if df_obj < di_obj:
            di_obj, df_obj = df_obj, di_obj
        m = max(1, min(12, int(mes or df_obj.month)))
        a = int(ano or df_obj.year)
        return di_obj.isoformat(), df_obj.isoformat(), m, a

    m = max(1, min(12, int(mes or (di_obj.month if di_obj else hoje_d.month))))
    a = int(ano or (di_obj.year if di_obj else hoje_d.year))
    ult = calendar.monthrange(a, m)[1]
    return f"{a:04d}-{m:02d}-01", f"{a:04d}-{m:02d}-{ult:02d}", m, a


def _chave_cache(
    user_id: str,
    perfil_id: str,
    data_inicio: str,
    data_fim: str,
    modo_saldo: str,
    include_mobile_extras: bool,
) -> tuple[str, str, str, str, str, bool]:
    return (
        str(user_id or "anon"),
        str(perfil_id or "default"),
        str(data_inicio)[:10],
        str(data_fim)[:10],
        "com_saldo" if modo_saldo == "com_saldo" else "isolado",
        bool(include_mobile_extras),
    )


def invalidate_dashboard_cache(
    session_or_page: Any = None,
    *,
    user_id: str | None = None,
) -> int:
    """
    Invalida de forma determinística o cache de snapshots do Dashboard na sessão.
    Aceita `page`, `page.session` (dict ou Flet Session), `UserSessionContext`, ou `None`
    (invalida a sessão ativa no `ContextVar`).
    Quando `user_id` é informado, remove apenas as chaves daquele usuário.
    Retorna a quantidade de entradas removidas.
    """
    removidos = 0
    uid_alvo = str(user_id).strip() if user_id else None

    def _limpar_dict(d: Any) -> int:
        if not isinstance(d, dict):
            return 0
        if uid_alvo is None:
            n = len(d)
            d.clear()
            return n
        chaves = [k for k in list(d.keys()) if isinstance(k, tuple) and len(k) >= 1 and str(k[0]) == uid_alvo]
        for k in chaves:
            d.pop(k, None)
        return len(chaves)

    ctx: _sec.UserSessionContext
    if isinstance(session_or_page, _sec.UserSessionContext):
        ctx = session_or_page
    elif session_or_page is not None and (hasattr(session_or_page, "session") or hasattr(session_or_page, "_dembase_session_ctx")):
        ctx = _sec.obter_ou_criar_sessao_pagina(session_or_page)
        try:
            sess_store = session_get(session_or_page, _SESSION_CACHE_KEY)
            removidos += _limpar_dict(sess_store)
        except Exception:
            pass
    elif isinstance(session_or_page, dict):
        ctx = _sec.obter_sessao_ativa()
        removidos += _limpar_dict(session_or_page.get(_SESSION_CACHE_KEY))
    elif session_or_page is not None:
        ctx = _sec.obter_sessao_ativa()
        store_attr = getattr(session_or_page, "store", None)
        if store_attr is not None:
            try:
                removidos += _limpar_dict(store_attr.get(_SESSION_CACHE_KEY))
            except Exception:
                pass
        elif hasattr(session_or_page, "get"):
            try:
                removidos += _limpar_dict(session_or_page.get(_SESSION_CACHE_KEY))
            except Exception:
                pass
    else:
        ctx = _sec.obter_sessao_ativa()

    with ctx.lock:
        store_ctx = ctx.cache_ram.get("dashboard_snapshots")
        removidos += _limpar_dict(store_ctx)
        if uid_alvo is None:
            ctx.cache_ram["_dashboard_cache_epoch"] = int(ctx.cache_ram.get("_dashboard_cache_epoch") or 0) + 1

    return removidos


def peek_dashboard_snapshot_cache(
    *,
    data_inicio: str | date | datetime | None = None,
    data_fim: str | date | datetime | None = None,
    mes: int | None = None,
    ano: int | None = None,
    user_id: str | None = None,
    perfil_id: str | None = None,
    page: Any = None,
    session: Any = None,
    modo_saldo: str | None = None,
    include_mobile_extras: bool = False,
) -> DashboardSnapshot | None:
    """
    Leitura síncrona O(1) do cache de sessão (0 queries ao banco).
    Retorna o `DashboardSnapshot` válido se estiver dentro do TTL e da mesma época,
    ou `None` em caso de cache miss/expirado.
    """
    di, df, _m, _a = _resolver_periodo(data_inicio=data_inicio, data_fim=data_fim, mes=mes, ano=ano)
    uid = _resolver_user_id(user_id, page=page)
    pid = _resolver_perfil_id(perfil_id, page=page)
    modo = modo_saldo or (storage.obter_modo_saldo_calendario(page) if page is not None else "isolado")
    chave = _chave_cache(uid, pid, di, df, modo, include_mobile_extras)

    store, ctx = _obter_store_cache(page=page, session=session)
    with ctx.lock:
        epoch_atual = _obter_epoch_invalidacao(ctx)
        entrada = store.get(chave)
        if not isinstance(entrada, dict):
            return None
        if int(entrada.get("epoch", -1)) != epoch_atual:
            store.pop(chave, None)
            return None
        if time.monotonic() >= float(entrada.get("expira_em") or 0.0):
            store.pop(chave, None)
            return None
        snap = entrada.get("snapshot")
        if not isinstance(snap, DashboardSnapshot) or snap.error_msg:
            store.pop(chave, None)
            return None
        _sec.touch_lru_key(store, chave)
        return snap.clone(from_cache=True, query_count=0)


# =============================================================================
# PIPELINE PARALELO & ORQUESTRADOR PRINCIPAL (FONTE ÚNICA DE VERDADE)
# =============================================================================
def _executar_em_paralelo(
    tarefas: dict[str, Callable[[], Any]],
    *,
    max_workers: int = 6,
) -> tuple[dict[str, Any], dict[str, Exception]]:
    """
    Executa consultas independentes em paralelo preservando o `ContextVar`
    da sessão ativa (`contextvars.copy_context().run`) em cada worker thread.
    """
    if not tarefas:
        return {}, {}

    resultados: dict[str, Any] = {}
    erros: dict[str, Exception] = {}

    if len(tarefas) == 1:
        nome, fn = next(iter(tarefas.items()))
        try:
            resultados[nome] = fn()
        except Exception as ex:
            erros[nome] = ex
        return resultados, erros

    n_workers = max(1, min(int(max_workers), len(tarefas)))
    with ThreadPoolExecutor(max_workers=n_workers, thread_name_prefix="dembase-dash") as pool:
        futuros = {
            nome: pool.submit(contextvars.copy_context().run, fn)
            for nome, fn in tarefas.items()
        }
        for nome, fut in futuros.items():
            try:
                resultados[nome] = fut.result()
            except Exception as ex:
                erros[nome] = ex
    return resultados, erros


def _eh_erro_transitorio_rede(ex: Exception) -> bool:
    txt = str(ex or "").lower()
    return any(
        tok in txt
        for tok in (
            "timeout",
            "timed out",
            "connection",
            "remoteprotocolerror",
            "readerror",
            "connecterror",
            "temporarily unavailable",
            "502",
            "503",
            "504",
            "eof",
            "reset by peer",
        )
    )


def _chamar_com_retry_leve(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except Exception as ex:
        if _eh_erro_transitorio_rede(ex):
            time.sleep(0.15)
            return fn()
        raise


def get_dashboard_snapshot(
    *,
    data_inicio: str | date | datetime | None = None,
    data_fim: str | date | datetime | None = None,
    mes: int | None = None,
    ano: int | None = None,
    user_id: str | None = None,
    perfil_id: str | None = None,
    page: Any = None,
    session: Any = None,
    force_refresh: bool = False,
    modo_saldo: str | None = None,
    piso_custos_fixos: float | None = None,
    pct_investimento: float | None = None,
    travar_pelo_teto_seguro: bool | None = None,
    include_mobile_extras: bool = False,
    request_id: int = 0,
    hoje_ref: date | datetime | str | None = None,
    ttl_seconds: float = DASHBOARD_CACHE_TTL_SECONDS,
    raise_on_error: bool = True,
) -> DashboardSnapshot:
    """
    Fonte Única de Verdade do Dashboard DemBase.
    Busca os dados base em paralelo UMA única vez, deriva TODOS os blocos de forma
    consistente, aplica cache isolado por `(user_id, perfil_id, data_inicio, data_fim)`
    na sessão e garante as invariantes contábeis obrigatórias.
    """
    tok_ctx = None
    if page is not None:
        try:
            tok_ctx = _sec.ativar_sessao_pagina(page)
        except Exception:
            tok_ctx = None

    try:
        di, df, m, a = _resolver_periodo(data_inicio=data_inicio, data_fim=data_fim, mes=mes, ano=ano)
        uid = _resolver_user_id(user_id, page=page)
        pid = _resolver_perfil_id(perfil_id, page=page)
        modo = modo_saldo or (storage.obter_modo_saldo_calendario(page) if page is not None else "isolado")
        modo = "com_saldo" if modo == "com_saldo" else "isolado"

        piso_f = (
            float(piso_custos_fixos)
            if piso_custos_fixos is not None
            else (storage.obter_piso_custos_fixos(page, 1150.0) if page is not None else 1150.0)
        )
        travar_pior = (
            bool(travar_pelo_teto_seguro)
            if travar_pelo_teto_seguro is not None
            else (storage.obter_trava_teto_seguro_sobra(page, True) if page is not None else True)
        )
        pct_inv_pref = (
            float(pct_investimento)
            if pct_investimento is not None
            else (storage.obter_percentual_sobra_investimento(page, 50.0, mes=m, ano=a) if page is not None else 50.0)
        )
        potes_lib_sess: set[int] | None = (
            storage.obter_potes_liberados(page, m, a) if page is not None else None
        )
        dia_a_dia_teto_sess: float | None = (
            storage.obter_dia_a_dia_teto_manual(page, m, a) if page is not None else None
        )
        modos_potes_sess: dict[str, Any] = (
            storage.obter_modos_potes_mes(page, m, a) if page is not None else {}
        )

        # 1. Cache Hit instantâneo (0 queries ao banco)
        if not force_refresh:
            cached = peek_dashboard_snapshot_cache(
                data_inicio=di,
                data_fim=df,
                mes=m,
                ano=a,
                user_id=uid,
                perfil_id=pid,
                page=page,
                session=session,
                modo_saldo=modo,
                include_mobile_extras=include_mobile_extras,
            )
            if cached is not None:
                cached.request_id = int(request_id or 0)
                return cached

        # 2. Fan-out paralelo único (1 onda de consultas independentes)
        def _fetch_historico() -> list[dict[str, Any]]:
            fn_12m = getattr(db, "obter_balanco_ultimos_meses", None)
            if callable(fn_12m):
                res_12 = fn_12m(12, mes_ref=m, ano_ref=a)
                if isinstance(res_12, list) and res_12:
                    return res_12
            return db.obter_balanco_6_meses() or []

        def _fetch_trabalho() -> dict[str, Any] | None:
            from services.trabalho_service import obter_resumo_trabalho_dashboard
            return obter_resumo_trabalho_dashboard(di, df)

        tarefas: dict[str, Callable[[], Any]] = {
            "periodo": lambda: _chamar_com_retry_leve(lambda: db.obter_dashboard_periodo(di, df)),
            "calendario": lambda: _chamar_com_retry_leve(lambda: db.obter_calendario_financeiro_mes(m, a, di, df)),
            "potes": lambda: _chamar_com_retry_leve(
                lambda: db.obter_resumo_potes(di, df, forcar_atualizacao=bool(force_refresh), piso_custos_fixos=piso_f)
            ),
            "cartoes": lambda: _chamar_com_retry_leve(lambda: db.obter_resumo_cartoes(m, a)),
            "caixinhas": lambda: _chamar_com_retry_leve(
                lambda: db.obter_resumo_caixinhas(forcar_atualizacao=bool(force_refresh), data_inicio=di, data_fim=df)
            ),
            "historico": lambda: _chamar_com_retry_leve(_fetch_historico),
        }
        if include_mobile_extras:
            tarefas["trabalho"] = lambda: _chamar_com_retry_leve(_fetch_trabalho)

        query_count = len(tarefas)
        res_map, erros = _executar_em_paralelo(tarefas, max_workers=6)

        for bloco, ex in erros.items():
            logger.warning(
                "[DashboardService] Falha ao buscar bloco '%s' (%s..%s): %s",
                bloco,
                di,
                df,
                _sec.sanitizar_mensagem_log(ex),
            )

        degraded_blocks = sorted(erros.keys())

        # Falha crítica (outage de rede / Supabase): NUNCA fingir R$ 0,00 nem envenenar cache!
        pacote_p = res_map.get("periodo") if isinstance(res_map.get("periodo"), dict) else {}
        pacote_cal = res_map.get("calendario") if isinstance(res_map.get("calendario"), dict) else {}
        cal_falhou_interno = bool(isinstance(pacote_cal, dict) and pacote_cal.get("_fallback_erro"))

        if ("periodo" in erros and ("calendario" in erros or cal_falhou_interno)) or (
            "periodo" in erros and not pacote_cal.get("kpis") and not pacote_cal.get("dias")
        ):
            ex_ref = erros.get("periodo") or erros.get("calendario") or RuntimeError("Falha ao consultar o servidor.")
            msg_amigavel = _sec.mensagem_erro_amigavel(
                ex_ref,
                fallback="Não foi possível carregar os dados do Dashboard. Verifique sua conexão e tente novamente.",
            )
            if raise_on_error:
                raise DashboardLoadError(msg_amigavel, technical_error=ex_ref) from ex_ref
            return DashboardSnapshot(
                user_id=uid,
                perfil_id=pid,
                data_inicio=di,
                data_fim=df,
                mes=m,
                ano=a,
                mes_nome_lower=MESES_NOMES[m - 1].lower(),
                from_cache=False,
                request_id=int(request_id or 0),
                error_msg=msg_amigavel,
                degraded_blocks=degraded_blocks,
                query_count=query_count,
            )

        r_caixinhas = res_map.get("caixinhas") if isinstance(res_map.get("caixinhas"), dict) else {}
        r_cart = res_map.get("cartoes") if isinstance(res_map.get("cartoes"), (dict, list)) else {}
        r_potes = res_map.get("potes") if isinstance(res_map.get("potes"), dict) else {}
        hist_lista = res_map.get("historico") if isinstance(res_map.get("historico"), list) else []
        r_trab = res_map.get("trabalho") if include_mobile_extras else None

        # 3. Overview & Totais base
        overview = dict(pacote_p.get("overview") or {}) if isinstance(pacote_p.get("overview"), dict) else {}
        if not overview and isinstance(pacote_cal.get("kpis"), dict):
            k_c = pacote_cal["kpis"]
            overview = {
                "receitas": _num(k_c.get("receitas_mes")),
                "despesas": _num(k_c.get("despesas_mes")),
                "saldo": _num(k_c.get("resultado_mes")),
                "saldo_contas": _num(pacote_cal.get("saldo_contas_consolidado")),
                "total_faturas": _num(k_c.get("despesas_cartao_mes")),
            }

        rec = round(_num(overview.get("receitas")), 2)
        desp = round(_num(overview.get("despesas")), 2)
        saldo = round(rec - desp, 2)
        saldo_contas_raw = overview.get("saldo_contas")
        if saldo_contas_raw is None:
            saldo_contas_raw = pacote_cal.get("saldo_contas_consolidado")
        if saldo_contas_raw is None:
            try:
                fn_sc = getattr(db, "obter_saldo_consolidado_contas", None)
                if callable(fn_sc) and (
                    getattr(fn_sc, "__module__", "") != "services.supabase_client"
                    or db.usuario_atual() is not None
                ):
                    saldo_contas_raw = fn_sc()
            except Exception:
                saldo_contas_raw = 0.0
        saldo_contas = round(_num(saldo_contas_raw, 0.0), 2)

        # 4. CONSISTÊNCIA ÚNICA: se há receitas/despesas mas o calendário veio vazio/falhou,
        #    reconstrói o calendário e transações a partir de UMA busca em `listar_lancamentos`.
        dias_cal_raw = pacote_cal.get("dias") if isinstance(pacote_cal, dict) else None
        cal_tem_dias = bool(
            isinstance(dias_cal_raw, list)
            and any(
                isinstance(d, dict)
                and (
                    bool(d.get("lancamentos"))
                    or _num(d.get("total_receitas")) > 0.005
                    or _num(d.get("total_despesas")) > 0.005
                )
                for d in dias_cal_raw
            )
        )

        lancamentos_fallback: list[dict[str, Any]] = []
        if (rec > 0.005 or desp > 0.005) and not cal_tem_dias:
            logger.warning(
                "[DashboardService] Inconsistência detectada: receitas=%.2f despesas=%.2f com calendário vazio/falho; "
                "reconstruindo a partir de listar_lancamentos(%s..%s).",
                rec,
                desp,
                di,
                df,
            )
            try:
                query_count += 1
                lancamentos_fallback = list(db.listar_lancamentos(data_inicio=di, data_fim=df) or [])
            except Exception as ex_fb:
                logger.warning(
                    "[DashboardService] Fallback listar_lancamentos falhou: %s",
                    _sec.sanitizar_mensagem_log(ex_fb),
                )
                degraded_blocks.append("calendario_fallback")
                lancamentos_fallback = []

            if lancamentos_fallback:
                pacote_cal = _reconstruir_calendario_de_lancamentos(
                    lancamentos_fallback,
                    mes=m,
                    ano=a,
                    data_inicio=di,
                    data_fim=df,
                    saldo_contas=saldo_contas,
                    modo_saldo=modo,
                )
                cal_tem_dias = bool(pacote_cal.get("dias"))

        if isinstance(pacote_cal, dict) and pacote_cal.get("dias"):
            try:
                db.recalcular_modo_calendario(pacote_cal, modo, saldo_contas=saldo_contas)
            except Exception as ex_rm:
                logger.warning(
                    "[DashboardService] Aviso em recalcular_modo_calendario: %s",
                    _sec.sanitizar_mensagem_log(ex_rm),
                )

        # 5. Extração unificada de transações do período (1 única fonte -> KPIs, Calendário, Recentes)
        transacoes_periodo: list[dict[str, Any]] = []
        vistos_tx: set[str] = set()
        if isinstance(pacote_cal, dict):
            dias_iter = pacote_cal.get("dias") or []
            if isinstance(dias_iter, dict):
                dias_iter = list(dias_iter.values())
            for d_it in dias_iter:
                if not isinstance(d_it, dict) or d_it.get("no_periodo_filtro") is False:
                    continue
                dt_dia = d_it.get("data")
                for idx_l, l_it in enumerate(d_it.get("lancamentos") or []):
                    if not isinstance(l_it, dict):
                        continue
                    item_cp = dict(l_it)
                    if not item_cp.get("data") and dt_dia:
                        item_cp["data"] = dt_dia
                    lid = str(item_cp.get("id") or f"{dt_dia}-{idx_l}-{item_cp.get('valor', 0)}")
                    if lid not in vistos_tx:
                        vistos_tx.add(lid)
                        transacoes_periodo.append(item_cp)

        if not transacoes_periodo and lancamentos_fallback:
            for l_it in lancamentos_fallback:
                if isinstance(l_it, dict):
                    transacoes_periodo.append(dict(l_it))

        # 6. Categorias
        desp_cat = _extrair_lista_categorias(pacote_p.get("despesas_por_categoria"))
        if not desp_cat:
            desp_cat = _extrair_lista_categorias(pacote_cal.get("despesas_por_categoria"))

        rec_cat = _extrair_lista_categorias(pacote_p.get("receitas_por_categoria"))
        if not rec_cat:
            rec_cat = _extrair_lista_categorias(pacote_cal.get("receitas_por_categoria"))

        # 7. Proteção de Fluxo (ANTI-FALSO-ZERO: calendário vazio nunca trava teto em R$ 0,00)
        prot_fluxo_raw = pacote_cal.get("protecao_fluxo") if isinstance(pacote_cal, dict) else None
        if cal_tem_dias and isinstance(prot_fluxo_raw, dict) and not prot_fluxo_raw.get("sem_movimentos"):
            prot_fluxo_efetivo: dict[str, Any] | None = dict(prot_fluxo_raw)
        else:
            prot_fluxo_efetivo = None

        # 8. 6 Potes + Motor de Sobra / Pior Dia (preservando Regra 7.2)
        resumo_potes_efetivo = dict(r_potes) if (isinstance(r_potes, dict) and r_potes.get("potes")) else {}
        if not resumo_potes_efetivo.get("potes"):
            try:
                potes_base = db.listar_potes(mes=m, ano=a) or []
            except Exception:
                potes_base = []
            resumo_potes_efetivo = {
                "renda": rec,
                "base_utilizada": rec,
                "total_gasto": desp,
                "saldo": saldo,
                "mes_ref": m,
                "ano_ref": a,
                "potes": potes_base,
                "sem_pote": {"qtd": 0, "total": 0},
            }

        cfg_din = resumo_potes_efetivo.get("config_dinamica") if isinstance(resumo_potes_efetivo.get("config_dinamica"), dict) else {}
        if pct_investimento is not None:
            pct_inv_ef = _num(pct_investimento, 50.0)
        elif cfg_din.get("pct_investimento") is not None:
            pct_inv_ef = _num(cfg_din.get("pct_investimento"), 50.0)
        else:
            pct_inv_ef = _num(pct_inv_pref, 50.0)

        dia_a_dia_teto_ef = (
            dia_a_dia_teto_sess
            if dia_a_dia_teto_sess is not None
            else cfg_din.get("dia_a_dia_teto_manual")
        )
        modos_potes_ef = (
            dict(modos_potes_sess)
            if isinstance(modos_potes_sess, dict) and modos_potes_sess
            else (
                dict(cfg_din.get("modos_potes"))
                if isinstance(cfg_din.get("modos_potes"), dict)
                else None
            )
        )
        eh_mes_fechado = bool(resumo_potes_efetivo.get("eh_mes_fechado", False))

        # DemBoxes de Fatura (busca única reutilizada no Plano de Ondas Mobile e no Livre para Gastar)
        demboxes_fatura_pre_carregado: list[dict[str, Any]] | None = None
        if isinstance(r_caixinhas, dict) and isinstance(r_caixinhas.get("demboxes_fatura"), list):
            demboxes_fatura_pre_carregado = list(r_caixinhas["demboxes_fatura"])
        elif isinstance(r_cart, dict) and isinstance(r_cart.get("demboxes_fatura"), list):
            demboxes_fatura_pre_carregado = list(r_cart["demboxes_fatura"])

        # Plano de ondas: só calcula se `include_mobile_extras` estiver ativo (no Desktop fica oculto na Home)
        plano_ondas_efetivo: dict[str, Any] = {}
        if include_mobile_extras:
            if demboxes_fatura_pre_carregado is None:
                try:
                    fn_bf_m = getattr(db, "listar_boxes_fatura", None)
                    if callable(fn_bf_m) and (
                        getattr(fn_bf_m, "__module__", "") != "services.supabase_client"
                        or db.usuario_atual() is not None
                    ):
                        demboxes_fatura_pre_carregado = list(fn_bf_m(mes_ref=m, ano_ref=a) or [])
                except Exception:
                    demboxes_fatura_pre_carregado = []
            try:
                from services import ondas_service as _ondas_svc
                plano_ondas_efetivo = _ondas_svc.carregar_plano_ondas_mes(
                    db,
                    a,
                    m,
                    page=page,
                    dados_calendario=pacote_cal if cal_tem_dias else None,
                    resumo_potes=resumo_potes_efetivo,
                    resumo_caixinhas=r_caixinhas,
                    demboxes_fatura_pre=demboxes_fatura_pre_carregado,
                ) or {}
            except Exception as ex_ond:
                logger.warning(
                    "[DashboardService] Aviso ao calcular plano de ondas: %s",
                    _sec.sanitizar_mensagem_log(ex_ond),
                )
                plano_ondas_efetivo = {}

        # Paridade absoluta PC == Mobile: `dados_sobra` NUNCA varia por `include_mobile_extras`
        # (nunca permite que `plano_ondas` do Mobile desbloqueie silenciosamente o Pior Dia).
        dados_sobra = _calcular_dados_sobra_puro(
            receitas=rec,
            despesas=desp,
            pct_investimento=pct_inv_ef,
            protecao_fluxo=prot_fluxo_efetivo,
            travar_pelo_teto_seguro=travar_pior,
            potes=resumo_potes_efetivo.get("potes"),
            piso_custos_fixos=piso_f,
            potes_liberados=potes_lib_sess,
            gastos_mes_anterior=resumo_potes_efetivo.get("gastos_mes_anterior"),
            media_3m_dia_a_dia=_num(resumo_potes_efetivo.get("media_3m_dia_a_dia", 0.0)),
            dia_a_dia_teto_manual=dia_a_dia_teto_ef,
            modos_potes=modos_potes_ef,
            eh_mes_fechado=eh_mes_fechado,
            plano_ondas=None,
        )

        # Mescla 6 Potes preservando gasto real e qtd_transacoes (Regra 7.2)
        potes_resumo_ui = dict(resumo_potes_efetivo)
        potes_resumo_ui["renda"] = rec
        potes_resumo_ui["base_utilizada"] = rec
        potes_resumo_ui["mes_referencia"] = m
        potes_resumo_ui["ano_referencia"] = a

        pot_calc = dados_sobra.get("potes_atualizados")
        if isinstance(pot_calc, list) and pot_calc:
            mapa_efetivo = {
                int(p.get("posicao")): p
                for p in (resumo_potes_efetivo.get("potes") or [])
                if isinstance(p, dict) and p.get("posicao") is not None
            }
            potes_finais: list[dict[str, Any]] = []
            for pc in pot_calc:
                pos = int(pc.get("posicao") or 0)
                pef = mapa_efetivo.get(pos, {})
                p_m = dict(pc)
                if _num(pc.get("gasto")) == 0.0 and _num(pef.get("gasto")) > 0.0:
                    p_m["gasto"] = round(_num(pef.get("gasto")), 2)
                    p_m["qtd_transacoes"] = int(pef.get("qtd_transacoes", 0) or 0)
                    p_m["restante"] = round(_num(p_m.get("previsto")) - p_m["gasto"], 2)
                elif "qtd_transacoes" not in p_m and "qtd_transacoes" in pef:
                    p_m["qtd_transacoes"] = int(pef.get("qtd_transacoes", 0) or 0)
                p_m["percentual_usado"] = _calcular_percentual_pote(p_m)
                potes_finais.append(p_m)
            potes_resumo_ui["potes"] = potes_finais
        else:
            potes_norm_list: list[dict[str, Any]] = []
            for p in (potes_resumo_ui.get("potes") or []):
                if isinstance(p, dict):
                    pc = dict(p)
                    pc["percentual_usado"] = _calcular_percentual_pote(pc)
                    potes_norm_list.append(pc)
            potes_resumo_ui["potes"] = potes_norm_list

        # Invariante 7.2: alerta explícito se despesa > 0 e soma dos potes == 0
        tot_desp_ef = _num(potes_resumo_ui.get("total_gasto") or desp)
        soma_gastos_potes = sum(_num(p.get("gasto")) for p in (potes_resumo_ui.get("potes") or []))
        if tot_desp_ef > 0.005 and soma_gastos_potes < 0.005:
            logger.warning(
                "[ALERTA_INTEGRIDADE_POTES] ATENCAO: Despesa total do periodo e R$ %.2f, mas soma dos potes e R$ %.2f!",
                tot_desp_ef,
                soma_gastos_potes,
            )

        try:
            from services import potes_service as _potes_svc
            _potes_svc.registrar_resumo_potes_ui_mes(a, m, potes_resumo_ui)
        except Exception:
            pass

        # 9. INVARIANTE OBRIGATÓRIA DE CONTAGEM (qtd_entradas / qtd_lancamentos)
        qtd_rec = int(overview.get("qtd_receitas", overview.get("qtd_entradas", 0)) or 0)
        qtd_desp = int(overview.get("qtd_despesas", overview.get("qtd_lancamentos", 0)) or 0)

        if qtd_rec == 0 or qtd_desp == 0:
            c_rec, c_desp = 0, 0
            for tx in transacoes_periodo:
                if not isinstance(tx, dict) or tx.get("neutro_caixinha"):
                    continue
                tp_l = str(tx.get("tipo") or "").strip().lower()
                if tp_l == "receita":
                    c_rec += 1
                elif tp_l == "despesa":
                    c_desp += 1
            if qtd_rec == 0:
                qtd_rec = c_rec
            if qtd_desp == 0:
                qtd_desp = c_desp

        if qtd_rec == 0 and rec_cat:
            qtd_rec = sum(int(c.get("qtd", 0) or 0) for c in rec_cat)
        if qtd_desp == 0 and desp_cat:
            qtd_desp = sum(int(c.get("qtd", 0) or 0) for c in desp_cat)
        if qtd_desp == 0:
            qtd_desp = sum(int(p.get("qtd_transacoes", 0) or 0) for p in (potes_resumo_ui.get("potes") or []))

        # Garantia matemática final (jamais exibir R$ > 0 com 0 entradas/lançamentos)
        if rec > 0.005 and qtd_rec <= 0:
            logger.warning(
                "[ALERTA_INTEGRIDADE_DASHBOARD] Receitas=%.2f sem contagem explícita nas fontes; aplicando mínimo=1.",
                rec,
            )
            qtd_rec = 1
        if desp > 0.005 and qtd_desp <= 0:
            logger.warning(
                "[ALERTA_INTEGRIDADE_DASHBOARD] Despesas=%.2f sem contagem explícita nas fontes; aplicando mínimo=1.",
                desp,
            )
            qtd_desp = 1

        # 10. Derivação final de todos os cards (Faturas, DemBoxes, Livre Unificado PC == Mobile, Recentes)
        hoje_d = normalizar_data_segura(hoje_ref) or _hoje_padrao()
        faturas_val = _calcular_total_faturas(
            overview, r_cart, pacote_cal, mes=m, ano=a, data_ini=di, data_fim=df
        )
        faturas_info = _extrair_faturas_contas_desktop(
            r_cart,
            pacote_cal,
            mes=m,
            ano=a,
            data_ini=di,
            data_fim=df,
            hoje_dt=hoje_d,
        )

        # DemBoxes de Fatura (Migration 053: evita descontar 2x valor já reservado no Box Fatura)
        demboxes_fatura_efetivo: list[dict[str, Any]] = []
        if demboxes_fatura_pre_carregado is not None:
            demboxes_fatura_efetivo = list(demboxes_fatura_pre_carregado)
        elif faturas_info["abertas"]:
            try:
                fn_bf = getattr(db, "listar_boxes_fatura", None)
                if callable(fn_bf) and (
                    getattr(fn_bf, "__module__", "") != "services.supabase_client"
                    or db.usuario_atual() is not None
                ):
                    demboxes_fatura_efetivo = list(fn_bf(mes_ref=m, ano_ref=a) or [])
            except Exception as ex_bf:
                logger.warning(
                    "[DashboardService] Aviso ao carregar DemBoxes de Fatura: %s",
                    _sec.sanitizar_mensagem_log(ex_bf),
                )
                demboxes_fatura_efetivo = []

        potes_lista = potes_resumo_ui.get("potes") or []
        res_livre = calcular_livre_para_gastar(
            mes=m,
            ano=a,
            data_inicio=di,
            data_fim=df,
            saldo_contas_real=saldo_contas,
            dados_sobra=dados_sobra,
            overview=overview,
            transacoes_periodo=transacoes_periodo,
            faturas_abertas=faturas_info["abertas"],
            demboxes_fatura=demboxes_fatura_efetivo,
            potes=potes_lista,
            faturas_total_mes=faturas_val,
            hoje=hoje_d,
            eh_mes_fechado=eh_mes_fechado,
        )

        livre_real_v = res_livre.livre_real_hoje
        livre_proj_v = res_livre.livre_projetado_mes
        livre_v = livre_real_v
        protegido_sub = res_livre.protegido_texto
        livre_detalhe_dict = res_livre.to_dict()

        tem_armadilha = bool(dados_sobra.get("tem_armadilha_fluxo", False))
        travado_pd = bool(res_livre.secao_projecao_mes.get("travado_pior_dia", False))
        teto_seg = round(_num(dados_sobra.get("teto_seguro_gasto", max(0.0, livre_proj_v))), 2)
        menor_saldo_f = round(_num(dados_sobra.get("menor_saldo_futuro", livre_proj_v)), 2)
        sobra_falsa_tr = round(_num(dados_sobra.get("sobra_falsa_travada", 0.0)), 2)

        gasto_p6 = prev_p6 = gasto_p4 = prev_p4 = 0.0
        for p in potes_lista:
            try:
                pos_i = int(p.get("posicao") or 0)
            except (TypeError, ValueError):
                continue
            if pos_i == 6:
                gasto_p6 = _num(p.get("gasto"))
                prev_p6 = _num(p.get("previsto"))
            elif pos_i == 4:
                gasto_p4 = _num(p.get("gasto"))
                prev_p4 = _num(p.get("previsto"))

        gasto_inv_sobra = _num(dados_sobra.get("gasto_investimento"))
        inv_cal = _num((pacote_cal.get("kpis") or {}).get("investimentos_mes")) if isinstance(pacote_cal, dict) else 0.0
        guardado_lib = round(max(gasto_inv_sobra, inv_cal, gasto_p6), 2)
        teto_inv_sobra = _num(dados_sobra.get("teto_investimento"))
        meta_lib = round(
            teto_inv_sobra
            if teto_inv_sobra > 0.005
            else (prev_p6 if prev_p6 > 0.005 else (rec * 0.10 if rec > 0 else 0.0)),
            2,
        )

        demboxes_info = _extrair_demboxes(r_caixinhas, potes_resumo_ui)
        transacoes_rec = extrair_transacoes_recentes(
            transacoes_periodo,
            pacote_p,
            limite=5,
            hoje_ref=hoje_d,
        )

        overview_norm = {
            **overview,
            "receitas": rec,
            "despesas": desp,
            "saldo": saldo,
            "saldo_contas": saldo_contas,
            "total_faturas": faturas_val,
            "qtd_receitas": qtd_rec,
            "qtd_despesas": qtd_desp,
        }

        snapshot = DashboardSnapshot(
            user_id=uid,
            perfil_id=pid,
            data_inicio=di,
            data_fim=df,
            mes=m,
            ano=a,
            mes_nome_lower=MESES_NOMES[m - 1].lower(),
            fetched_at=time.monotonic(),
            from_cache=False,
            request_id=int(request_id or 0),
            error_msg=None,
            degraded_blocks=degraded_blocks,
            query_count=query_count,
            receitas=rec,
            despesas=desp,
            saldo=saldo,
            saldo_contas=saldo_contas,
            qtd_entradas=qtd_rec,
            qtd_lancamentos=qtd_desp,
            faturas_abertas=faturas_val,
            qtd_cartoes=int(faturas_info["qtd_cartoes"]),
            livre_gastar=livre_v,
            livre_real_hoje=livre_real_v,
            livre_projetado_mes=livre_proj_v,
            competencia_tipo=res_livre.competencia_tipo,
            competencia_label=res_livre.competencia_label,
            competencia_abrev=res_livre.competencia_abrev,
            subtitulo_prefixo=res_livre.subtitulo_prefixo,
            teto_seguro=teto_seg,
            menor_saldo_futuro=menor_saldo_f,
            sobra_falsa_travada=sobra_falsa_tr,
            tem_armadilha_fluxo=tem_armadilha,
            travado_pior_dia=travado_pd,
            protegido_texto=protegido_sub,
            livre_gastar_detalhe=livre_detalhe_dict,
            sugestao_guardar_pct=round(_num(dados_sobra.get("pct_investimento", 50.0)), 1),
            meta_liberdade_guardado=guardado_lib,
            meta_liberdade_alvo=meta_lib,
            prazeres_gasto=round(gasto_p4, 2),
            prazeres_limite=round(prev_p4 if prev_p4 > 0.005 else max(0.0, livre_proj_v), 2),
            dados_sobra=dados_sobra,
            protecao_fluxo=prot_fluxo_efetivo or {},
            overview=overview_norm,
            pacote_periodo=pacote_p,
            pacote_cal=pacote_cal,
            potes_resumo=potes_resumo_ui,
            potes=potes_lista,
            despesas_por_categoria=desp_cat,
            receitas_por_categoria=rec_cat,
            resumo_caixinhas=r_caixinhas,
            demboxes=demboxes_info,
            resumo_cartoes=r_cart if isinstance(r_cart, dict) else {"cartoes": r_cart},
            faturas_proximas=faturas_info["proximas"],
            faturas_todas_abertas=faturas_info["abertas"],
            qtd_pendencias_15d=int(faturas_info["qtd_pendencias_15d"]),
            total_pendencias_15d=float(faturas_info["total_pendencias_15d"]),
            transacoes_periodo=transacoes_periodo,
            transacoes_recentes=transacoes_rec,
            historico_mensal=list(hist_lista),
            plano_ondas=plano_ondas_efetivo,
            resumo_trabalho=r_trab if isinstance(r_trab, dict) else None,
        )

        # 11. Anti-cache-poisoning: só grava no cache quando os blocos críticos vieram íntegros
        criticos_falhos = any(b in erros for b in ("periodo", "calendario", "potes")) or cal_falhou_interno
        if snapshot.error_msg is None and not criticos_falhos and ttl_seconds > 0:
            store, ctx = _obter_store_cache(page=page, session=session)
            chave = _chave_cache(uid, pid, di, df, modo, include_mobile_extras)
            with ctx.lock:
                store[chave] = {
                    "snapshot": snapshot.clone(from_cache=True, query_count=0),
                    "expira_em": time.monotonic() + float(ttl_seconds),
                    "epoch": _obter_epoch_invalidacao(ctx),
                }
                _sec.touch_lru_key(store, chave)
                _sec.evict_lru_dict(store, max_entries=16)

        return snapshot
    finally:
        if tok_ctx is not None:
            _sec.restaurar_sessao_contexto(tok_ctx)


async def get_dashboard_snapshot_async(
    *,
    data_inicio: str | date | datetime | None = None,
    data_fim: str | date | datetime | None = None,
    mes: int | None = None,
    ano: int | None = None,
    user_id: str | None = None,
    perfil_id: str | None = None,
    page: Any = None,
    session: Any = None,
    force_refresh: bool = False,
    modo_saldo: str | None = None,
    piso_custos_fixos: float | None = None,
    pct_investimento: float | None = None,
    travar_pelo_teto_seguro: bool | None = None,
    include_mobile_extras: bool = False,
    request_id: int = 0,
    hoje_ref: date | datetime | str | None = None,
    ttl_seconds: float = DASHBOARD_CACHE_TTL_SECONDS,
    raise_on_error: bool = True,
    refresh_margin_seconds: int = 600,
) -> DashboardSnapshot:
    """
    Versão assíncrona segura para Flet 1.0.1:
      1. Verifica cache da sessão imediatamente em O(1) antes de tocar em rede.
      2. Renova o JWT UMA única vez antes do fan-out paralelo (evita corrida GoTrue).
      3. Executa `get_dashboard_snapshot` em thread dedicada propagando `ContextVar`.
    """
    if page is not None:
        try:
            _sec.ativar_sessao_pagina(page)
        except Exception:
            pass

    if not force_refresh:
        cached = peek_dashboard_snapshot_cache(
            data_inicio=data_inicio,
            data_fim=data_fim,
            mes=mes,
            ano=ano,
            user_id=user_id,
            perfil_id=perfil_id,
            page=page,
            session=session,
            modo_saldo=modo_saldo,
            include_mobile_extras=include_mobile_extras,
        )
        if cached is not None:
            cached.request_id = int(request_id or 0)
            return cached

    try:
        await asyncio.wait_for(
            asyncio.to_thread(db.renovar_sessao_se_necessario, int(refresh_margin_seconds)),
            timeout=10,
        )
    except Exception:
        pass

    return await asyncio.to_thread(
        get_dashboard_snapshot,
        data_inicio=data_inicio,
        data_fim=data_fim,
        mes=mes,
        ano=ano,
        user_id=user_id,
        perfil_id=perfil_id,
        page=page,
        session=session,
        force_refresh=force_refresh,
        modo_saldo=modo_saldo,
        piso_custos_fixos=piso_custos_fixos,
        pct_investimento=pct_investimento,
        travar_pelo_teto_seguro=travar_pelo_teto_seguro,
        include_mobile_extras=include_mobile_extras,
        request_id=request_id,
        hoje_ref=hoje_ref,
        ttl_seconds=ttl_seconds,
        raise_on_error=raise_on_error,
    )
