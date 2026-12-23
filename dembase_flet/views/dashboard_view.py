"""

=============================================================================

DemBase v3 — views/dashboard_view.py  (Flet 1.0.1)

Dashboard Principal Multiplataforma (Mobile-First PWA + Desktop).

- Filtro Global de Período Flexível no Topo (tempo real, zero reload)

- KPI "Caixa Livre" destaca o valor LIVRE para gastar no card principal;

  Total da Sobra e Guardar/Investir aparecem ao clicar no card.

- Ordem personalizável das Seções, KPIs e Gráficos do Dashboard.

=============================================================================

"""

from __future__ import annotations

import random

import asyncio

from calendar import monthrange
from datetime import date, datetime

import flet as ft
from core import nav_guard
from core import auth_flow
from core import security as _sec
from core.loading import (
    PLACEHOLDER_CARREGANDO,
    construir_card_erro_dashboard,
    finalizar_placeholders,
)

from core import theme as T

from core.theme import pad, borda, mostrar_feedback

from core.constants import session_set, FRASES_MOTIVACIONAIS, formatar_moeda, formatar_data_br, inicio_mes_atual, hoje

from core.responsive import is_mobile

from core.router import ROTA_LANCAMENTO, navegar

from core.nav import (

    ir_contas,

    ir_cartoes,

    ir_cartao,

    ir_hub_relatorios,

    ir_relatorio_lancamentos,

    ir_relatorio_categoria,

)

from core.report_context import ReportContext

from core import storage

from views.widgets.clickable_card import kpi_clicavel

from views.widgets.dashboard_charts import (

    DASHBOARD_CHARTS_CATALOG,

    GRAFICOS_PADRAO_IDS,

    construir_grid_graficos,

)

from views.widgets.lancamento_sheet import abrir_lancamento

from views.widgets.potes_cards import secao_potes

from views.widgets.sobra_card import PainelGestaoSobra

from views.widgets.calendario_dashboard_card import secao_calendario_dashboard

from views.shell_view import criar_shell, ROTA_DASHBOARD, obter_estado_periodo_atual

import services.supabase_client as db





CATALOGO_SECOES_DASHBOARD = [

    {

        "id": "kpis",

        "titulo": "Indicadores & Caixa Livre (Topo)",

        "subtitulo": "Cards de Caixa Livre, Receitas, Despesas e Faturas",

        "icone": ft.Icons.SPEED_ROUNDED,

        "cor": T.PRIMARY,

    },

{

        "id": "potes",

        "titulo": "Orçamento dos 6 Potes",

        "subtitulo": "Distribuição percentual das metas do período",

        "icone": ft.Icons.SAVINGS_ROUNDED,

        "cor": "#10B981",

    },

    {

        "id": "calendario",

        "titulo": "Calendário Financeiro (Mapa de Calor)",

        "subtitulo": "Grade mensal interativa de entradas, saídas e vencimentos",

        "icone": ft.Icons.CALENDAR_MONTH_ROUNDED,

        "cor": "#8B5CF6",

    },

{

        "id": "graficos",

        "titulo": "Análise Visual (Gráficos)",

        "subtitulo": "Gráficos interativos do período selecionado",

        "icone": ft.Icons.ANALYTICS_ROUNDED,

        "cor": "#3B82F6",

    },

    {

        "id": "acoes",

        "titulo": "Ações Rápidas (Desktop)",

        "subtitulo": "Atalhos para lançamentos, contas, cartões e calendário",

        "icone": ft.Icons.FLASH_ON_ROUNDED,

        "cor": "#F59E0B",

    },

]



CATALOGO_KPIS_DASHBOARD = [

    {"id": "caixa_livre", "titulo": "Caixa Livre (Livre p/ Gastar)", "cor": T.PRIMARY, "icone": ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED},

    {"id": "receitas",    "titulo": "Receitas do Período",           "cor": T.RECEITA, "icone": ft.Icons.ARROW_UPWARD_ROUNDED},

    {"id": "despesas",    "titulo": "Despesas do Período",           "cor": T.DESPESA, "icone": ft.Icons.ARROW_DOWNWARD_ROUNDED},

    {"id": "faturas",     "titulo": "Faturas Abertas",               "cor": T.WARNING, "icone": ft.Icons.CREDIT_CARD_ROUNDED},

]


# =============================================================================
# HELPERS PUROS DE MAPEAMENTO DE DADOS REAIS — HOME MOBILE (MODO ESSENCIAL)
# =============================================================================
def _data_no_periodo(
    data_str: str | None,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
) -> bool:
    if not data_str:
        return True
    s = str(data_str)[:10]
    if data_ini and data_fim:
        return str(data_ini)[:10] <= s <= str(data_fim)[:10]
    if mes and ano and len(s) >= 7:
        try:
            a_d, m_d = int(s[:4]), int(s[5:7])
            return a_d == int(ano) and m_d == int(mes)
        except (TypeError, ValueError):
            return True
    return True


def _formatar_prazo_data(data_str: str | None, hoje_dt, prefixo_pago: str | None = None) -> str:
    if not data_str:
        return prefixo_pago or "Pendente"
    s = str(data_str)[:10]
    try:
        from datetime import date as _date
        dt_l = _date.fromisoformat(s)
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
    except Exception:
        return prefixo_pago or f"Vence em {formatar_data_br(s)}"


def calcular_total_faturas_mobile(
    overview: dict | None,
    r_cart_data: dict | list | None,
    pacote_cal_data: dict | None,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
) -> float:
    """
    Resolve o valor real de faturas do período para o mini-card 'Faturas' da Home Mobile,
    evitando zeramento por divergência de nome de chave ou faturas fechadas/pagas do período.
    """
    ov = overview if isinstance(overview, dict) else {}
    faturas_ov = float(ov.get("total_faturas", 0.0) or 0.0)
    if faturas_ov > 0.005:
        return round(faturas_ov, 2)

    if isinstance(r_cart_data, dict):
        tot_rc = float(r_cart_data.get("total_faturas", 0.0) or 0.0)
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
        val_tot = float(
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
            or 0.0
        )
        val_pg = float(c.get("fatura_pago", c.get("valor_pago", 0.0)) or 0.0)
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
            dt_v = str(cf.get("data_vencimento_original") or cf.get("data_vencimento") or "")[:10]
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
            val_tot = float(cf.get("valor_total", cf.get("fatura_valor", 0.0)) or 0.0)
            val_pg = float(cf.get("valor_pago", cf.get("fatura_pago", 0.0)) or 0.0)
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
        desp_cart = float(kpis_cal.get("despesas_cartao_mes", 0.0) or 0.0)
        if desp_cart > 0.005:
            return round(desp_cart, 2)

    return 0.0


def extrair_proximos_vencimentos_mobile(
    r_cart_data,
    pacote_cal_data,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
    on_tap_fatura=None,
    on_tap_conta=None,
) -> list[dict]:
    """
    Extrai os 2 próximos vencimentos reais (faturas abertas/fechadas de cartões e
    contas fixas/pendentes do período), tratando os nomes reais de chaves retornados
    por `get_resumo_cartoes` (`fatura_valor`, `fatura_pago`, `fatura_status`) e
    `get_calendario_financeiro_mes` (`dias` como list[dict] e `cartoes_faturas`).
    """
    itens: list[dict] = []
    hoje_dt = hoje()
    faturas_vistas: set[str] = set()

    def _prazo_cartao(dia_fech: int, dia_venc: int, dt_venc_str: str | None, st_f: str) -> str:
        if st_f == "paga":
            return _formatar_prazo_data(dt_venc_str, hoje_dt, prefixo_pago="Fatura paga")
        if dt_venc_str:
            return _formatar_prazo_data(dt_venc_str, hoje_dt)
        if dia_fech > 0:
            diff = dia_fech - hoje_dt.day
            if diff == 0:
                return "Fecha hoje"
            if diff == 1:
                return "Fecha amanhã"
            if diff > 1:
                return f"Fecha em {diff} dias"
        return f"Vence dia {dia_venc:02d}" if dia_venc > 0 else "Fatura aberta"

    cartoes_lista = []
    if isinstance(r_cart_data, dict):
        cartoes_lista = r_cart_data.get("cartoes") or r_cart_data.get("itens") or []
    elif isinstance(r_cart_data, list):
        cartoes_lista = r_cart_data

    for c in cartoes_lista:
        if not isinstance(c, dict):
            continue
        val_tot = float(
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
            or 0.0
        )
        val_pg = float(c.get("fatura_pago", c.get("valor_pago", 0.0)) or 0.0)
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
        dt_venc_str = str(c.get("data_vencimento") or "")[:10] or None
        prazo = _prazo_cartao(dia_fech, dia_venc, dt_venc_str, st_f)
        itens.append({
            "tipo": "fatura",
            "cartao_id": cid or None,
            "fatura_id": fid or None,
            "titulo": nome_c if "cartão" in nome_c.lower() else f"Cartão {nome_c}",
            "prazo": prazo,
            "valor": round(val_exibir, 2),
            "data_ordenacao": dt_venc_str or "9999-12-31",
            "prioridade": 0 if st_f != "paga" else 2,
            "on_click": (lambda _, _cid=cid: on_tap_fatura(_cid)) if callable(on_tap_fatura) else None,
        })

    if isinstance(pacote_cal_data, dict):
        for cf in (pacote_cal_data.get("cartoes_faturas") or []):
            if not isinstance(cf, dict):
                continue
            dt_v = str(cf.get("data_vencimento_original") or cf.get("data_vencimento") or "")[:10]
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
            val_tot = float(cf.get("valor_total", cf.get("fatura_valor", 0.0)) or 0.0)
            val_pg = float(cf.get("valor_pago", cf.get("fatura_pago", 0.0)) or 0.0)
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
            dia_fech = int(cf.get("dia_fechamento", 0) or 0)
            dia_venc = int(cf.get("dia_vencimento", 0) or 0)
            prazo = _prazo_cartao(dia_fech, dia_venc, dt_v or None, st_f)
            itens.append({
                "tipo": "fatura",
                "cartao_id": cid or None,
                "fatura_id": fid or None,
                "titulo": nome_c if "cartão" in nome_c.lower() else f"Cartão {nome_c}",
                "prazo": prazo,
                "valor": round(val_exibir, 2),
                "data_ordenacao": dt_v or "9999-12-31",
                "prioridade": 0 if st_f != "paga" else 2,
                "on_click": (lambda _, _cid=cid: on_tap_fatura(_cid)) if callable(on_tap_fatura) else None,
            })

    dias_cal = pacote_cal_data.get("dias") if isinstance(pacote_cal_data, dict) else []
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

    contas_pendentes: list[dict] = []
    contas_fixas_pagas: list[dict] = []

    for dia_k, info_dia in sorted(dias_iter, key=lambda pair: pair[0]):
        lancs = info_dia.get("lancamentos") or []
        for l in lancs:
            if not isinstance(l, dict):
                continue
            if str(l.get("tipo") or "").strip().lower() != "despesa":
                continue
            if l.get("neutro_caixinha"):
                continue
            if l.get("cartao_id"):
                continue
            val_l = float(l.get("valor", 0.0) or 0.0)
            if val_l <= 0.005:
                continue
            st_l = str(l.get("status") or "").strip().lower()
            data_str = str(l.get("data_vencimento") or l.get("data") or dia_k or "")[:10]
            titulo_l = str(
                l.get("descricao")
                or l.get("categoria_nome")
                or l.get("categoria")
                or l.get("pote_nome")
                or "Conta"
            ).strip()

            if st_l != "pago":
                contas_pendentes.append({
                    "tipo": "conta",
                    "titulo": titulo_l,
                    "prazo": _formatar_prazo_data(data_str, hoje_dt),
                    "valor": round(val_l, 2),
                    "data_ordenacao": data_str or "9999-12-31",
                    "prioridade": 1,
                    "on_click": on_tap_conta,
                })
            else:
                pote_pos = l.get("pote_posicao")
                regra_l = str(l.get("regra") or "").strip().lower()
                eh_fixa = (pote_pos == 1) or (str(pote_pos) == "1") or (regra_l == "essencial")
                if eh_fixa:
                    contas_fixas_pagas.append({
                        "tipo": "conta",
                        "titulo": titulo_l,
                        "prazo": _formatar_prazo_data(data_str, hoje_dt, prefixo_pago="Conta fixa · Pago"),
                        "valor": round(val_l, 2),
                        "data_ordenacao": data_str or "9999-12-31",
                        "prioridade": 3,
                        "on_click": on_tap_conta,
                    })

    faturas_abertas = sorted([it for it in itens if it["prioridade"] == 0], key=lambda x: (x["data_ordenacao"], -x["valor"]))
    contas_pendentes.sort(key=lambda x: (x["data_ordenacao"], -x["valor"]))
    faturas_pagas = sorted([it for it in itens if it["prioridade"] == 2], key=lambda x: (-x["valor"], x["data_ordenacao"]))
    contas_fixas_pagas.sort(key=lambda x: (-x["valor"], x["data_ordenacao"]))

    selecionados: list[dict] = []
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


def montar_estado_home_mobile(
    *,
    rec: float,
    desp: float,
    overview: dict | None,
    dados_sobra: dict | None,
    r_potes_ui: dict | None,
    ultimo_pacote: dict | None,
    r_cart: dict | list | None,
    pacote_cal: dict | None,
    r_caixinhas: dict | None,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
    on_tap_fatura=None,
    on_tap_conta=None,
    plano_ondas: dict | None = None,
) -> dict:
    """
    Consolida o snapshot de dados reais para a Home Mobile (Modo Essencial),
    mapeando exatamente as chaves oficiais retornadas por Supabase/serviços.
    """
    from views.widgets.home_mobile_cards import calcular_percentual_pote, extrair_lista_categorias

    sobra_d = dados_sobra if isinstance(dados_sobra, dict) else {}
    caix_d = r_caixinhas if isinstance(r_caixinhas, dict) else {}
    cal_d = pacote_cal if isinstance(pacote_cal, dict) else {}
    pac_d = ultimo_pacote if isinstance(ultimo_pacote, dict) else {}
    potes_raw = list((r_potes_ui or {}).get("potes") or []) if isinstance(r_potes_ui, dict) else []

    if sobra_d.get("em_deficit"):
        def_v = float(sobra_d.get("deficit", 0.0) or 0.0)
        livre_m = -abs(def_v) if def_v > 0.005 else round(rec - desp, 2)
    elif "valor_livre_culpa" in sobra_d:
        livre_m = float(sobra_d.get("valor_livre_culpa") or 0.0)
    elif "livre_gastar" in sobra_d:
        livre_m = float(sobra_d.get("livre_gastar") or 0.0)
    else:
        livre_m = round(max(0.0, rec - desp), 2)

    faturas_m = calcular_total_faturas_mobile(
        overview, r_cart, cal_d, mes=mes, ano=ano, data_ini=data_ini, data_fim=data_fim
    )
    proximos_m = extrair_proximos_vencimentos_mobile(
        r_cart,
        cal_d,
        mes=mes,
        ano=ano,
        data_ini=data_ini,
        data_fim=data_fim,
        on_tap_fatura=on_tap_fatura,
        on_tap_conta=on_tap_conta,
    )

    potes_m: list[dict] = []
    gasto_pote6 = 0.0
    prev_pote6 = 0.0
    for p in potes_raw:
        if not isinstance(p, dict):
            continue
        p_copia = dict(p)
        p_copia["percentual_usado"] = calcular_percentual_pote(p_copia)
        potes_m.append(p_copia)
        try:
            if int(p_copia.get("posicao") or 0) == 6:
                gasto_pote6 = float(p_copia.get("gasto", 0.0) or 0.0)
                prev_pote6 = float(p_copia.get("previsto", 0.0) or 0.0)
        except (TypeError, ValueError):
            pass

    desp_cat_m = extrair_lista_categorias(pac_d.get("despesas_por_categoria"))
    if not desp_cat_m:
        desp_cat_m = extrair_lista_categorias(cal_d.get("despesas_por_categoria"))

    rec_cat_m = extrair_lista_categorias(pac_d.get("receitas_por_categoria"))
    if not rec_cat_m:
        rec_cat_m = extrair_lista_categorias(cal_d.get("receitas_por_categoria"))

    gasto_inv_sobra = float(sobra_d.get("gasto_investimento", 0.0) or 0.0)
    inv_cal = float((cal_d.get("kpis") or {}).get("investimentos_mes", 0.0) or 0.0)
    guardado_invest = max(gasto_inv_sobra, inv_cal, gasto_pote6)

    demboxes_tot_m = float(
        caix_d.get("total_saldo")
        if caix_d.get("total_saldo") is not None
        else (
            caix_d.get("total_guardado")
            if caix_d.get("total_guardado") is not None
            else (
                caix_d.get("saldo_total")
                if caix_d.get("saldo_total") is not None
                else caix_d.get("total_acumulado", 0.0)
            )
        )
        or 0.0
    )
    demboxes_guardado_m = float(caix_d.get("total_guardado", max(0.0, demboxes_tot_m)) or 0.0)
    demboxes_meta_m = float(
        caix_d.get("total_meta")
        if caix_d.get("total_meta") is not None
        else caix_d.get("meta_total", 0.0)
        or 0.0
    )
    dividas_tot_m = float(caix_d.get("total_dividas_meta", 0.0) or 0.0)
    dividas_pago_m = float(caix_d.get("total_dividas_guardado", 0.0) or 0.0)

    guardar_m = guardado_invest if guardado_invest > 0.005 else max(0.0, demboxes_guardado_m)

    teto_inv_sobra = float(sobra_d.get("teto_investimento", 0.0) or 0.0)
    alvo_guardar_m = (
        teto_inv_sobra
        if teto_inv_sobra > 0.005
        else (prev_pote6 if prev_pote6 > 0.005 else (round(rec * 0.20, 2) if rec > 0 else 0.0))
    )

    return {
        "carregando": False,
        "livre_gastar": round(livre_m, 2),
        "receitas": round(float(rec or 0.0), 2),
        "despesas": round(float(desp or 0.0), 2),
        "faturas": round(faturas_m, 2),
        "proximos_vencimentos": proximos_m,
        "potes": potes_m,
        "despesas_por_categoria": desp_cat_m,
        "receitas_por_categoria": rec_cat_m,
        "meta_guardar_atual": round(guardar_m, 2),
        "meta_guardar_alvo": round(alvo_guardar_m, 2),
        "demboxes_total": round(demboxes_tot_m, 2),
        "demboxes_meta": round(demboxes_meta_m, 2),
        "dividas_total": round(dividas_tot_m, 2),
        "dividas_pago": round(dividas_pago_m, 2),
        "plano_ondas": plano_ondas if isinstance(plano_ondas, dict) else {},
    }


# =============================================================================
# HELPERS PUROS DE MAPEAMENTO DE DADOS REAIS — MODO ESSENCIAL DESKTOP
# =============================================================================
_POTES_NOMES_CANONICOS: dict[int, tuple[str, str]] = {
    1: ("Contas Fixas", "#3B82F6"),
    2: ("Dia a Dia", "#EC4899"),
    3: ("Metas", "#A855F7"),
    4: ("Prazeres", "#F59E0B"),
    5: ("Evolução", "#F59E0B"),
    6: ("Liberdade", "#6366F1"),
}

_ROTULOS_POTE_PROIBIDOS = {"", "6 potes", "pote vinculado", "pote", "sem pote"}


def _resolver_badge_pote_dembox(
    cx: dict,
    mapa_potes_id: dict[str, dict],
) -> tuple[str, str]:
    """
    Resolve nome canônico e cor do Pote vinculado a uma DemBox.
    Nunca retorna '6 Potes' ou 'Pote Vinculado'.
    """
    pid = str(cx.get("pote_id") or "")
    p_ref = mapa_potes_id.get(pid) if pid else None

    for cand_nome, cand_pos, cand_cor in (
        (
            (p_ref or {}).get("nome"),
            (p_ref or {}).get("posicao"),
            (p_ref or {}).get("cor"),
        ),
        (
            cx.get("pote_nome"),
            cx.get("pote_posicao"),
            cx.get("pote_cor"),
        ),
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


def extrair_faturas_contas_desktop(
    r_cart_data: dict | list | None,
    pacote_cal_data: dict | None,
    *,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
    on_tap_fatura=None,
    on_tap_conta=None,
) -> dict:
    """
    Constrói as listas reais para o card 'Faturas & Contas Próximas' (abas
    'Próximas' e 'Abertas') ordenadas por vencimento, sem forçar cruzamento com DemBox
    e ocultando faturas já pagas.
    """
    from datetime import date as _date

    hoje_dt = hoje()
    abertas: list[dict] = []
    faturas_vistas: set[str] = set()
    cartoes_ativos: set[str] = set()

    def _fmt_venc_curto(dt_s: str | None, dia_v: int = 0) -> str:
        if dt_s and len(dt_s) >= 10:
            try:
                d_obj = _date.fromisoformat(dt_s[:10])
                return f"Vence {d_obj.day:02d}/{d_obj.month:02d}"
            except Exception:
                pass
        if dia_v > 0:
            return f"Vence dia {dia_v:02d}"
        return "Em aberto"

    def _eh_urgente(dt_s: str | None) -> bool:
        if not dt_s or len(dt_s) < 10:
            return False
        try:
            d_obj = _date.fromisoformat(dt_s[:10])
            return (d_obj - hoje_dt).days <= 15
        except Exception:
            return False

    cartoes_lista = []
    if isinstance(r_cart_data, dict):
        cartoes_lista = r_cart_data.get("cartoes") or r_cart_data.get("itens") or []
    elif isinstance(r_cart_data, list):
        cartoes_lista = r_cart_data

    for c in cartoes_lista:
        if not isinstance(c, dict):
            continue
        val_tot = float(
            c.get("fatura_valor")
            if c.get("fatura_valor") is not None
            else (
                c.get("fatura_atual")
                if c.get("fatura_atual") is not None
                else (
                    c.get("valor_fatura")
                    if c.get("valor_fatura") is not None
                    else (
                        c.get("total_fatura")
                        if c.get("total_fatura") is not None
                        else c.get("valor_total", 0)
                    )
                )
            )
            or 0.0
        )
        val_pg = float(c.get("fatura_pago", c.get("valor_pago", 0.0)) or 0.0)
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
        dt_v = str(c.get("data_vencimento") or "")[:10] or None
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
            dt_v = str(cf.get("data_vencimento_original") or cf.get("data_vencimento") or "")[:10] or None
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
            val_tot = float(cf.get("valor_total", cf.get("fatura_valor", 0.0)) or 0.0)
            val_pg = float(cf.get("valor_pago", cf.get("fatura_pago", 0.0)) or 0.0)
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

        # Contas pendentes (despesas sem cartão e não-neutras de DemBox)
        dias_cal = pacote_cal_data.get("dias") or []
        dias_list = dias_cal if isinstance(dias_cal, list) else list(dias_cal.values()) if isinstance(dias_cal, dict) else []
        for info_dia in dias_list:
            if not isinstance(info_dia, dict):
                continue
            dt_k = str(info_dia.get("data") or "")[:10]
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
                val_l = float(l.get("valor", 0.0) or 0.0)
                if val_l <= 0.005:
                    continue
                dt_l = str(l.get("data_vencimento") or l.get("data") or dt_k or "")[:10] or None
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

    # Próximas: prioriza vencimentos dentro de 15 dias (ou os próximos 3 por data)
    proximas_15d = [it for it in abertas if it.get("urgente")]
    proximas = proximas_15d if proximas_15d else list(abertas)

    total_pend_15d = round(sum(float(it.get("valor", 0.0) or 0.0) for it in proximas_15d), 2)
    return {
        "proximas": proximas,
        "abertas": abertas,
        "qtd_cartoes": len(cartoes_ativos),
        "qtd_pendencias_15d": len(proximas_15d),
        "total_pendencias_15d": total_pend_15d,
    }


def _normalizar_data_ui(valor) -> date | None:
    """Normaliza str ISO, DD/MM/YYYY, date ou datetime (com/sem tz) para date puro."""
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    s = str(valor).strip()
    if not s:
        return None
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            return None
    if len(s) >= 10 and s[2] == "/" and s[5] == "/":
        try:
            return datetime.strptime(s[:10], "%d/%m/%Y").date()
        except ValueError:
            return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def extrair_transacoes_recentes_desktop(
    pacote_cal_data: dict | None,
    ultimo_pacote: dict | None = None,
    limite: int = 5,
    hoje_ref: date | None = None,
) -> list[dict]:
    """
    Extrai os `limite` lançamentos mais recentes já ocorridos (`data <= hoje`)
    dentro do período (ordenados por `data DESC`, desempate por `created_at DESC` / `id DESC`),
    normalizando datas mistas (`str` ISO, `date`, `datetime` com/sem tz) sem hardcode e
    excluindo agendamentos/datas futuras.
    """
    hoje_alvo = _normalizar_data_ui(hoje_ref) or hoje()
    itens: list[dict] = []
    vistos: set[str] = set()

    def _chave_ordem(x: dict) -> tuple[str, str, str]:
        return (
            str(x.get("data") or "")[:10],
            str(x.get("created_at") or x.get("criado_em") or ""),
            str(x.get("id") or ""),
        )

    if isinstance(ultimo_pacote, dict) and isinstance(ultimo_pacote.get("transacoes_recentes"), list):
        for l in ultimo_pacote["transacoes_recentes"]:
            if not isinstance(l, dict):
                continue
            dt_obj = _normalizar_data_ui(l.get("data"))
            if dt_obj is None or dt_obj > hoje_alvo:
                continue
            it_cp = dict(l)
            it_cp["data"] = dt_obj.isoformat()
            if not it_cp.get("conta_nome") and it_cp.get("conta_ou_cartao"):
                it_cp["conta_nome"] = it_cp["conta_ou_cartao"]
            itens.append(it_cp)
        if itens:
            itens.sort(key=_chave_ordem, reverse=True)
            return itens[:limite]

    if isinstance(pacote_cal_data, dict):
        dias_cal = pacote_cal_data.get("dias") or []
        dias_list = dias_cal if isinstance(dias_cal, list) else list(dias_cal.values()) if isinstance(dias_cal, dict) else []
        for info_dia in dias_list:
            if not isinstance(info_dia, dict):
                continue
            dt_k = _normalizar_data_ui(info_dia.get("data"))
            dt_k_iso = dt_k.isoformat() if dt_k else ""
            if info_dia.get("no_periodo_filtro") is False:
                continue
            for idx_l, l in enumerate(info_dia.get("lancamentos") or []):
                if not isinstance(l, dict):
                    continue
                dt_obj = _normalizar_data_ui(l.get("data")) or dt_k
                if dt_obj is None or dt_obj > hoje_alvo:
                    continue
                dt_iso = dt_obj.isoformat()
                lid = str(l.get("id") or f"{dt_k_iso or dt_iso}-{idx_l}-{l.get('descricao', '')}-{l.get('valor', 0)}")
                if lid in vistos:
                    continue
                vistos.add(lid)
                val = float(l.get("valor", 0.0) or 0.0)
                if val <= 0.005:
                    continue
                tipo = str(l.get("tipo") or "Despesa").strip()
                titulo = str(
                    l.get("descricao")
                    or l.get("categoria_nome")
                    or l.get("categoria")
                    or l.get("caixinha_nome")
                    or "Lançamento"
                ).strip()
                origem = str(
                    l.get("cartao_nome")
                    or l.get("conta_nome")
                    or l.get("forma_movimentacao")
                    or ("DemBox" if l.get("caixinha_id") else "Conta")
                ).strip()
                data_br = formatar_data_br(dt_iso)[:5] if dt_iso else "--/--"
                cor = str(
                    l.get("categoria_cor")
                    or l.get("caixinha_cor")
                    or ("#10B981" if tipo.lower() == "receita" else "#EF4444")
                )
                itens.append({
                    "id": lid,
                    "titulo": titulo,
                    "descricao": titulo,
                    "data": dt_iso,
                    "data_br": data_br,
                    "created_at": str(l.get("created_at") or l.get("criado_em") or ""),
                    "conta_nome": str(l.get("conta_nome") or "").strip() or origem,
                    "cartao_nome": str(l.get("cartao_nome") or "").strip(),
                    "conta_ou_cartao": origem,
                    "subtitulo": f"{data_br} · {origem}",
                    "valor": round(val, 2),
                    "tipo": tipo,
                    "cor": cor,
                    "neutro_caixinha": bool(l.get("neutro_caixinha")),
                })

    itens.sort(key=_chave_ordem, reverse=True)
    return itens[:limite]


def extrair_demboxes_desktop(
    r_caixinhas: dict | None,
    r_potes_ui: dict | None,
) -> dict:
    """
    Prepara o payload de 'Meus DemBoxes' para Desktop:
    - Preserva saldo negativo real (ex: -R$ 74,00) sem mascarar para 0;
    - Aplica badges canônicas dos 6 Potes (nunca '6 Potes' ou 'Pote Vinculado');
    - Calcula métricas reais: Guardado, Consumido, Compromissos.
    """
    caix_d = r_caixinhas if isinstance(r_caixinhas, dict) else {}
    potes_raw = (r_potes_ui or {}).get("potes") or [] if isinstance(r_potes_ui, dict) else []
    mapa_potes_id = {
        str(p.get("id")): p
        for p in potes_raw
        if isinstance(p, dict) and p.get("id")
    }

    lista_bruta = caix_d.get("caixinhas") or caix_d.get("itens") or []
    itens: list[dict] = []
    soma_guardado = 0.0
    soma_consumido = 0.0
    soma_compromissos = 0.0

    for cx in lista_bruta:
        if not isinstance(cx, dict):
            continue
        if cx.get("ativo") is False:
            continue
        pote_nome, pote_cor = _resolver_badge_pote_dembox(cx, mapa_potes_id)
        saldo_atual = float(cx.get("saldo_atual", 0.0) or 0.0)
        valor_meta = float(cx.get("valor_meta", 0.0) or 0.0)
        total_gasto = float(cx.get("total_gasto", cx.get("gasto_periodo", 0.0)) or 0.0)
        compromissos_cx = float(cx.get("compromissos", cx.get("total_compromissos", 0.0)) or 0.0)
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

    guardado_tot = float(
        caix_d.get("total_guardado")
        if caix_d.get("total_guardado") is not None
        else (
            caix_d.get("total_saldo")
            if caix_d.get("total_saldo") is not None
            else soma_guardado
        )
        or 0.0
    )
    consumido_tot = float(
        caix_d.get("total_consumido")
        if caix_d.get("total_consumido") is not None
        else (
            caix_d.get("total_gasto")
            if caix_d.get("total_gasto") is not None
            else soma_consumido
        )
        or 0.0
    )
    compromissos_tot = float(
        caix_d.get("total_compromissos")
        if caix_d.get("total_compromissos") is not None
        else soma_compromissos
        or 0.0
    )

    return {
        "guardado": round(guardado_tot, 2),
        "consumido": round(consumido_tot, 2),
        "compromissos": round(compromissos_tot, 2),
        "itens": itens,
    }


def montar_estado_dashboard_desktop(
    *,
    rec: float,
    desp: float,
    overview: dict | None,
    dados_sobra: dict | None,
    r_potes_ui: dict | None,
    ultimo_pacote: dict | None,
    r_cart: dict | list | None,
    pacote_cal: dict | None,
    r_caixinhas: dict | None,
    historico_12m: list[dict] | None = None,
    mes: int | None = None,
    ano: int | None = None,
    data_ini: str | None = None,
    data_fim: str | None = None,
    on_tap_fatura=None,
    on_tap_conta=None,
) -> dict:
    """
    Consolida o snapshot 100% real do Dashboard Desktop (Modo Essencial Desktop),
    garantindo zero hardcode e preservando a integridade contábil dos 6 Potes e DemBoxes.
    """
    from views.widgets.home_mobile_cards import calcular_percentual_pote, extrair_lista_categorias
    from views.calendario_view import MESES_NOMES

    ov = overview if isinstance(overview, dict) else {}
    sobra_d = dados_sobra if isinstance(dados_sobra, dict) else {}
    cal_d = pacote_cal if isinstance(pacote_cal, dict) else {}
    pac_d = ultimo_pacote if isinstance(ultimo_pacote, dict) else {}
    potes_raw = list((r_potes_ui or {}).get("potes") or []) if isinstance(r_potes_ui, dict) else []

    if sobra_d.get("em_deficit"):
        def_v = float(sobra_d.get("deficit", 0.0) or 0.0)
        livre_v = -abs(def_v) if def_v > 0.005 else round(rec - desp, 2)
    elif "valor_livre_culpa" in sobra_d:
        livre_v = float(sobra_d.get("valor_livre_culpa") or 0.0)
    elif "livre_gastar" in sobra_d:
        livre_v = float(sobra_d.get("livre_gastar") or 0.0)
    else:
        livre_v = round(rec - desp, 2)

    # Contagens reais de entradas e despesas
    qtd_rec = int(ov.get("qtd_receitas", 0) or 0)
    qtd_desp = int(ov.get("qtd_despesas", 0) or 0)
    if (qtd_rec == 0 and rec > 0.005) or (qtd_desp == 0 and desp > 0.005):
        dias_cal = cal_d.get("dias") or []
        dias_list = dias_cal if isinstance(dias_cal, list) else list(dias_cal.values()) if isinstance(dias_cal, dict) else []
        c_rec, c_desp = 0, 0
        for d_it in dias_list:
            if not isinstance(d_it, dict) or d_it.get("no_periodo_filtro") is False:
                continue
            for l in (d_it.get("lancamentos") or []):
                if not isinstance(l, dict) or l.get("neutro_caixinha"):
                    continue
                tp = str(l.get("tipo") or "").strip().lower()
                if tp == "receita":
                    c_rec += 1
                elif tp == "despesa":
                    c_desp += 1
        if qtd_rec == 0:
            qtd_rec = c_rec
        if qtd_desp == 0:
            qtd_desp = c_desp

    faturas_val = calcular_total_faturas_mobile(
        ov, r_cart, cal_d, mes=mes, ano=ano, data_ini=data_ini, data_fim=data_fim
    )
    faturas_info = extrair_faturas_contas_desktop(
        r_cart,
        cal_d,
        mes=mes,
        ano=ano,
        data_ini=data_ini,
        data_fim=data_fim,
        on_tap_fatura=on_tap_fatura,
        on_tap_conta=on_tap_conta,
    )

    potes_norm: list[dict] = []
    gasto_pote6 = 0.0
    prev_pote6 = 0.0
    gasto_prazeres = 0.0
    prev_prazeres = 0.0
    for p in potes_raw:
        if not isinstance(p, dict):
            continue
        p_cp = dict(p)
        p_cp["percentual_usado"] = calcular_percentual_pote(p_cp)
        potes_norm.append(p_cp)
        try:
            pos_i = int(p_cp.get("posicao") or 0)
            if pos_i == 6:
                gasto_pote6 = float(p_cp.get("gasto", 0.0) or 0.0)
                prev_pote6 = float(p_cp.get("previsto", 0.0) or 0.0)
            elif pos_i == 4:
                gasto_prazeres = float(p_cp.get("gasto", 0.0) or 0.0)
                prev_prazeres = float(p_cp.get("previsto", 0.0) or 0.0)
        except (TypeError, ValueError):
            pass

    desp_cat = extrair_lista_categorias(pac_d.get("despesas_por_categoria"))
    if not desp_cat:
        desp_cat = extrair_lista_categorias(cal_d.get("despesas_por_categoria"))

    rec_cat = extrair_lista_categorias(pac_d.get("receitas_por_categoria"))
    if not rec_cat:
        rec_cat = extrair_lista_categorias(cal_d.get("receitas_por_categoria"))

    gasto_inv_sobra = float(sobra_d.get("gasto_investimento", 0.0) or 0.0)
    inv_cal = float((cal_d.get("kpis") or {}).get("investimentos_mes", 0.0) or 0.0)
    guardado_lib = max(gasto_inv_sobra, inv_cal, gasto_pote6)

    teto_inv_sobra = float(sobra_d.get("teto_investimento", 0.0) or 0.0)
    meta_lib = (
        teto_inv_sobra
        if teto_inv_sobra > 0.005
        else (prev_pote6 if prev_pote6 > 0.005 else (round(rec * 0.10, 2) if rec > 0 else 0.0))
    )

    demboxes_info = extrair_demboxes_desktop(r_caixinhas, r_potes_ui)
    transacoes_rec = extrair_transacoes_recentes_desktop(cal_d, pac_d, limite=15)

    hist_lista = list(historico_12m) if isinstance(historico_12m, list) and historico_12m else list(pac_d.get("balanco_6_meses") or [])

    m_idx = max(1, min(12, int(mes or hoje().month)))
    mes_nome_lower = MESES_NOMES[m_idx - 1].lower()

    tem_armadilha = bool(sobra_d.get("tem_armadilha_fluxo", False))
    travado_pior_dia = bool(sobra_d.get("travar_pelo_teto_seguro", True))
    teto_seguro = float(sobra_d.get("teto_seguro_gasto", max(0.0, livre_v)) or 0.0)
    pct_inv = float(sobra_d.get("pct_investimento", 50.0) or 50.0)

    if livre_v < -0.005:
        protegido_sub = "Déficit no período · revise saídas"
    elif tem_armadilha and travado_pior_dia:
        protegido_sub = f"Travado pelo Pior Dia · Teto {formatar_moeda(teto_seguro)}"
    else:
        protegido_sub = "Protegido · contas fixas reservadas"

    return {
        "carregando": False,
        "mes": m_idx,
        "ano": int(ano or hoje().year),
        "mes_nome_lower": mes_nome_lower,
        "livre_gastar": round(livre_v, 2),
        "protegido_texto": protegido_sub,
        "travado_pior_dia": travado_pior_dia,
        "tem_armadilha_fluxo": tem_armadilha,
        "teto_seguro": round(teto_seguro, 2),
        "sugestao_guardar_pct": round(pct_inv, 1),
        "receitas": round(float(rec or 0.0), 2),
        "qtd_receitas": qtd_rec,
        "despesas": round(float(desp or 0.0), 2),
        "qtd_despesas": qtd_desp,
        "faturas_abertas": round(faturas_val, 2),
        "qtd_cartoes": int(faturas_info["qtd_cartoes"]),
        "faturas_proximas": faturas_info["proximas"],
        "faturas_todas_abertas": faturas_info["abertas"],
        "qtd_pendencias_15d": int(faturas_info["qtd_pendencias_15d"]),
        "total_pendencias_15d": float(faturas_info["total_pendencias_15d"]),
        "meta_liberdade_guardado": round(guardado_lib, 2),
        "meta_liberdade_alvo": round(meta_lib, 2),
        "prazeres_gasto": round(gasto_prazeres, 2),
        "prazeres_limite": round(prev_prazeres if prev_prazeres > 0.005 else max(0.0, livre_v), 2),
        "despesas_por_categoria": desp_cat,
        "receitas_por_categoria": rec_cat,
        "demboxes": demboxes_info,
        "potes": potes_norm,
        "transacoes_recentes": transacoes_rec,
        "historico_mensal": hist_lista,
        "pacote_cal": cal_d,
    }


def construir_dashboard_desktop(
    page: ft.Page,
    estado_desktop: dict,
    *,
    privacy_hidden: bool = False,
    is_dark: bool | None = None,
    tokens: dict | None = None,
    widgets_habilitados: dict[str, bool] | None = None,
    painel_sobra_control: ft.Control | None = None,
    callbacks: dict | None = None,
) -> ft.Container:
    """
    Constrói a árvore completa do Dashboard Desktop ("Modo Essencial Desktop")
    com 100% dos 5 blocos oficiais Stitch (Dark/Light + Privacy + Anti-Gray-Box).
    Exposta como função pura/injetável para facilitar auditoria automatizada.
    """
    from views.widgets.desktop_kpi_strip import build_desktop_kpi_strip
    from views.widgets.desktop_operacional_cards import (
        build_faturas_contas_card,
        build_mini_dashboards_carousel,
        build_caixa_livre_prazeres_card,
        build_desktop_operacional_column,
        build_desktop_controle_estrategico_column,
    )
    from views.widgets.desktop_categorias_demboxes import (
        build_categorias_mes_card,
        build_meus_demboxes_card,
        build_desktop_categorias_demboxes_row,
    )
    from views.widgets.desktop_estrategico_historico import (
        build_seis_potes_card,
        build_transacoes_recentes_card,
        build_historico_financeiro_card,
        build_desktop_footer,
    )
    import inspect as _inspect

    def _filtrar_kwargs(fn, kw: dict) -> dict:
        try:
            params = _inspect.signature(fn).parameters
            if any(p.kind == _inspect.Parameter.VAR_KEYWORD for p in params.values()):
                return kw
            return {k: v for k, v in kw.items() if k in params}
        except Exception:
            return kw

    est = estado_desktop if isinstance(estado_desktop, dict) else {}
    cbs = callbacks if isinstance(callbacks, dict) else {}
    hab = widgets_habilitados if isinstance(widgets_habilitados, dict) else {}

    if isinstance(tokens, dict) and tokens:
        tk = dict(tokens)
    else:
        alvo_tema = is_dark if is_dark is not None else page
        tk = T.get_desktop_tokens(alvo_tema)
    dark_flag = bool(tk.get("is_dark", True)) if is_dark is None else bool(is_dark)
    is_loading = bool(est.get("carregando", False))
    error_msg = str(est.get("error_msg") or "").strip()
    tem_dados = bool(est.get("tem_dados", False))

    pg_w = float(getattr(page, "width", 1280) or 1280)
    largura_max = 1240 if pg_w >= 1520 else None

    # ── ESTADO DE ERRO REAL (nunca finge saldo R$ 0,00) ──────────────────────
    footer_card = build_desktop_footer(
        on_gerenciar_click=cbs.get("on_gerenciar_home"),
        tokens=tk,
        is_dark=dark_flag,
    )
    error_card: ft.Control | None = None
    if error_msg and not is_loading:
        error_card = construir_card_erro_dashboard(
            error_msg,
            on_retry=cbs.get("on_retry"),
            is_dark=dark_flag,
            tokens=tk,
        )
        if not tem_dados:
            wrapper_erro = ft.Container(
                data="desktop_dashboard_root",
                alignment=ft.Alignment(0, -1),
                padding=pad(h=4, v=4),
                content=ft.Container(
                    width=largura_max,
                    content=ft.Column(
                        spacing=20,
                        controls=[error_card, footer_card],
                    ),
                ),
            )
            wrapper_erro.error_card = error_card
            wrapper_erro.kpi_strip = None
            wrapper_erro.faturas_card = None
            wrapper_erro.carousel_card = None
            wrapper_erro.caixa_livre_card = None
            wrapper_erro.calendario_card = None
            wrapper_erro.categorias_card = None
            wrapper_erro.demboxes_card = None
            wrapper_erro.potes_card = None
            wrapper_erro.transacoes_card = None
            wrapper_erro.historico_card = None
            wrapper_erro.footer_card = footer_card
            return wrapper_erro

    # ── FAIXA 1: 4 KPIs (sempre no topo — locked) ─────────────────────────────
    livre_principal_val = float(
        est.get("livre_real_hoje")
        if est.get("livre_real_hoje") is not None
        else (est.get("livre_gastar", 0.0) or 0.0)
    )
    kpi_strip = build_desktop_kpi_strip(
        livre_gastar=livre_principal_val,
        livre_projetado_mes=est.get("livre_projetado_mes"),
        subtitulo_prefixo=est.get("subtitulo_prefixo"),
        livre_gastar_detalhe=est.get("livre_gastar_detalhe"),
        receitas=float(est.get("receitas", 0.0) or 0.0),
        qtd_entradas=int(est.get("qtd_receitas", 0) or 0),
        despesas=float(est.get("despesas", 0.0) or 0.0),
        qtd_despesas=int(est.get("qtd_despesas", 0) or 0),
        faturas_abertas=float(est.get("faturas_abertas", 0.0) or 0.0),
        qtd_cartoes=int(est.get("qtd_cartoes", 0) or 0),
        nome_modo="Modo Essencial",
        protegido_texto=str(est.get("protegido_texto") or "Protegido · contas fixas reservadas"),
        privacy_hidden=privacy_hidden,
        is_dark=dark_flag,
        is_loading=is_loading,
        tokens=tk,
        on_click_livre=cbs.get("on_click_livre"),
        on_click_receitas=cbs.get("on_click_receitas"),
        on_click_despesas=cbs.get("on_click_despesas"),
        on_click_faturas=cbs.get("on_click_faturas"),
        on_toggle_privacy=cbs.get("on_toggle_privacy"),
        on_click_modo=cbs.get("on_click_modo"),
    )

    faixas: list[ft.Control] = []
    if error_card is not None:
        faixas.append(error_card)
    faixas.append(kpi_strip)
    if (not is_loading) and (not error_msg) and painel_sobra_control is not None:
        faixas.append(painel_sobra_control)

    # ── FAIXA 2: Núcleo Operacional (5/12) + Calendário Financeiro (7/12) ────
    # Esquerda (5/12): Faturas & Contas Próximas (topo) + Transações Recentes (abaixo, rolável)
    # Direita  (7/12): Calendário Financeiro
    mostrar_faturas = bool(hab.get("faturas_contas", True))
    mostrar_foco = bool(hab.get("foco_dinamico", True))

    faturas_card = build_faturas_contas_card(
        itens_proximas=list(est.get("faturas_proximas") or []),
        itens_abertas=list(est.get("faturas_todas_abertas") or []),
        aba_inicial="proximas",
        max_itens=3,
        privacy_hidden=privacy_hidden,
        is_dark=dark_flag,
        is_loading=is_loading,
        tokens=tk,
        on_ver_tudo=cbs.get("on_ver_faturas"),
        on_item_click=cbs.get("on_item_fatura_click"),
    )

    transacoes_card = build_transacoes_recentes_card(
        **_filtrar_kwargs(
            build_transacoes_recentes_card,
            {
                "transacoes": list(est.get("transacoes_recentes") or []),
                "max_itens": 15,
                "list_height": 248,
                "privacy_hidden": privacy_hidden,
                "is_dark": dark_flag,
                "is_loading": is_loading,
                "tokens": tk,
                "on_ver_todas": cbs.get("on_ver_transacoes"),
                "on_transacao_click": cbs.get("on_ver_transacoes"),
                "col": None,
            },
        )
    )
    if getattr(transacoes_card, "data", None) is None:
        transacoes_card.data = "desktop_transacoes_recentes_card"

    potes_lista_est = [p for p in (est.get("potes") or []) if isinstance(p, dict)]
    base_mes_calc = round(
        sum(max(0.0, float(p.get("previsto", p.get("limite", 0.0)) or 0.0)) for p in potes_lista_est[:6]),
        2,
    )
    if base_mes_calc <= 0.005:
        base_mes_calc = float(est.get("receitas", 0.0) or 0.0)
    comprometido_calc = round(
        sum(max(0.0, float(p.get("gasto", 0.0) or 0.0)) for p in potes_lista_est[:6]),
        2,
    )
    if comprometido_calc <= 0.005:
        comprometido_calc = float(est.get("despesas", 0.0) or 0.0)

    calendario_card = secao_calendario_dashboard(
        **_filtrar_kwargs(
            secao_calendario_dashboard,
            {
                "page": page,
                "pacote_cal": est.get("pacote_cal") or {},
                "mes": int(est.get("mes") or hoje().month),
                "ano": int(est.get("ano") or hoje().year),
                "on_refresh": cbs.get("on_calendario_refresh"),
                "data_inicio": cbs.get("data_inicio"),
                "data_fim": cbs.get("data_fim"),
                "privacy_hidden": privacy_hidden,
                "tokens": tk,
                "is_loading": is_loading,
                "base_mes": base_mes_calc,
                "comprometido_mes": comprometido_calc,
            },
        )
    )

    controles_faixa2: list[ft.Control] = []
    if mostrar_faturas:
        col_op = build_desktop_operacional_column(
            faturas_card=faturas_card,
            transacoes_card=transacoes_card,
            col={"xs": 12, "lg": 5},
        )
        controles_faixa2.append(col_op)
        controles_faixa2.append(
            ft.Container(col={"xs": 12, "lg": 7}, content=calendario_card)
        )
    else:
        col_so_tx = ft.Column(
            data="desktop_faixa2_operacional_col",
            col={"xs": 12, "lg": 5},
            spacing=16,
            controls=[transacoes_card],
        )
        controles_faixa2.append(col_so_tx)
        controles_faixa2.append(
            ft.Container(col={"xs": 12, "lg": 7}, content=calendario_card)
        )

    faixas.append(
        ft.ResponsiveRow(
            data="desktop_faixa2_row",
            columns=12,
            spacing=16,
            run_spacing=16,
            controls=controles_faixa2,
        )
    )

    # ── FAIXA 3: Categorias do Mês (6/12) + Meus DemBoxes (6/12) ─────────────
    mostrar_cats = bool(hab.get("categorias_mes", True))
    demboxes_data = est.get("demboxes") if isinstance(est.get("demboxes"), dict) else {}

    categorias_card = build_categorias_mes_card(
        **_filtrar_kwargs(
            build_categorias_mes_card,
            {
                "categorias_despesas": list(est.get("despesas_por_categoria") or []),
                "categorias_receitas": list(est.get("receitas_por_categoria") or []),
                "total_despesas": float(est.get("despesas", 0.0) or 0.0),
                "total_receitas": float(est.get("receitas", 0.0) or 0.0),
                "modo_inicial": "despesas",
                "top_n": 5,
                "privacy_hidden": privacy_hidden,
                "is_dark": dark_flag,
                "is_loading": is_loading,
                "tokens": tk,
                "on_categoria_click": cbs.get("on_categoria_click"),
                "page": page,
                "mes": int(est.get("mes") or hoje().month),
                "ano": int(est.get("ano") or hoje().year),
            },
        )
    )

    demboxes_card = build_meus_demboxes_card(
        demboxes=list(demboxes_data.get("itens") or []),
        guardado_total=float(demboxes_data.get("guardado", 0.0) or 0.0),
        consumido_total=float(demboxes_data.get("consumido", 0.0) or 0.0),
        compromissos_total=float(demboxes_data.get("compromissos", 0.0) or 0.0),
        page_size=3,
        pagina_inicial=0,
        privacy_hidden=privacy_hidden,
        is_dark=dark_flag,
        is_loading=is_loading,
        tokens=tk,
        on_gerenciar_demboxes=cbs.get("on_gerenciar_demboxes"),
        on_abastecer=cbs.get("on_abastecer_dembox"),
        on_gastar=cbs.get("on_gastar_dembox"),
        on_box_click=cbs.get("on_gerenciar_demboxes"),
    )

    if mostrar_cats:
        faixas.append(
            build_desktop_categorias_demboxes_row(
                categorias_card=categorias_card,
                demboxes_card=demboxes_card,
            )
        )
    else:
        demboxes_card.col = {"xs": 12, "lg": 12}
        faixas.append(
            ft.ResponsiveRow(
                columns=12,
                spacing=16,
                run_spacing=16,
                controls=[demboxes_card],
            )
        )

    # ── FAIXA 4: Seus 6 Potes (7/12) + Meta: Guardar & Caixa Livre (5/12) ───
    # Ambas as colunas niveladas na mesma altura final (408px: 212 + 16 + 180)
    mostrar_potes = bool(hab.get("seis_potes", True))
    potes_card = build_seis_potes_card(
        **_filtrar_kwargs(
            build_seis_potes_card,
            {
                "potes": list(est.get("potes") or []),
                "mes_label": str(est.get("mes_nome_lower") or "este mês"),
                "privacy_hidden": privacy_hidden,
                "is_dark": dark_flag,
                "is_loading": is_loading,
                "tokens": tk,
                "height": 408,
                "mostrar_rodape": True,
                "on_ajustar_metas": cbs.get("on_ajustar_metas"),
                "on_pote_click": cbs.get("on_pote_click"),
            },
        )
    )

    qtd_p15 = int(est.get("qtd_pendencias_15d", 0) or 0)
    tot_p15 = float(est.get("total_pendencias_15d", 0.0) or 0.0)
    if qtd_p15 == 1:
        resumo_pend = "1 fatura ou conta vence nos próximos 15 dias"
    elif qtd_p15 > 1:
        resumo_pend = f"{qtd_p15} faturas/contas vencem nos próximos 15 dias"
    else:
        resumo_pend = "Nenhuma fatura ou conta próxima do vencimento"

    carousel_card = build_mini_dashboards_carousel(
        guardado_valor=float(est.get("meta_liberdade_guardado", 0.0) or 0.0),
        meta_guardar_valor=float(est.get("meta_liberdade_alvo", 0.0) or 0.0),
        on_separar_agora=cbs.get("on_separar_agora"),
        pendencias_qtd=qtd_p15,
        pendencias_valor=tot_p15,
        pendencias_resumo=resumo_pend,
        on_revisar_faturas=cbs.get("on_ver_faturas"),
        slide_inicial=0,
        privacy_hidden=privacy_hidden,
        is_dark=dark_flag,
        is_loading=is_loading,
        tokens=tk,
        height=212,
    )

    caixa_livre_card = build_caixa_livre_prazeres_card(
        caixa_livre_valor=livre_principal_val,
        caixa_livre_teto=float(est.get("prazeres_limite", 0.0) or 0.0),
        ja_gasto_valor=float(est.get("prazeres_gasto", 0.0) or 0.0),
        travar_pelo_pior_dia=bool(est.get("travado_pior_dia", False)),
        privacy_hidden=privacy_hidden,
        is_dark=dark_flag,
        is_loading=is_loading,
        tokens=tk,
        height=180,
        on_ver_detalhes=cbs.get("on_click_livre"),
    )

    col_controle_f4 = build_desktop_controle_estrategico_column(
        carousel_card=carousel_card if mostrar_foco else None,
        caixa_livre_card=caixa_livre_card,
        col={"xs": 12, "lg": 5},
    )

    if mostrar_potes:
        faixas.append(
            ft.ResponsiveRow(
                data="desktop_faixa4_row",
                columns=12,
                spacing=16,
                run_spacing=16,
                controls=[potes_card, col_controle_f4],
            )
        )
    else:
        col_controle_f4.col = {"xs": 12, "lg": 12}
        faixas.append(
            ft.ResponsiveRow(
                data="desktop_faixa4_row",
                columns=12,
                spacing=16,
                run_spacing=16,
                controls=[col_controle_f4],
            )
        )

    # ── FAIXA 5: Histórico Financeiro (3M | 6M | 1A) ─────────────────────────
    historico_card = build_historico_financeiro_card(
        **_filtrar_kwargs(
            build_historico_financeiro_card,
            {
                "historico_meses": list(est.get("historico_mensal") or []),
                "periodo_inicial": "6M",
                "max_bar_height": 128,
                "privacy_hidden": privacy_hidden,
                "is_dark": dark_flag,
                "is_loading": is_loading,
                "tokens": tk,
                "page": page,
                "on_mes_click": cbs.get("on_mes_historico_click"),
            },
        )
    )
    faixas.append(historico_card)

    # ── RODAPÉ DISCRETO: Gerenciar tela inicial ──────────────────────────────
    faixas.append(footer_card)

    wrapper = ft.Container(
        data="desktop_dashboard_root",
        alignment=ft.Alignment(0, -1),
        padding=pad(h=4, v=4),
        content=ft.Container(
            width=largura_max,
            content=ft.Column(
                spacing=20,
                controls=faixas,
            ),
        ),
    )

    # Referências diretas para testes automatizados
    wrapper.error_card = error_card
    wrapper.kpi_strip = kpi_strip
    wrapper.faturas_card = faturas_card
    wrapper.carousel_card = carousel_card
    wrapper.caixa_livre_card = caixa_livre_card
    wrapper.calendario_card = calendario_card
    wrapper.categorias_card = categorias_card
    wrapper.demboxes_card = demboxes_card
    wrapper.potes_card = potes_card
    wrapper.transacoes_card = transacoes_card
    wrapper.historico_card = historico_card
    wrapper.footer_card = footer_card
    return wrapper





def criar_view_dashboard(

    page: ft.Page,

    match: dict | None = None,

    ctx: ReportContext | None = None,

) -> ft.View:

    mobile = is_mobile(page)

    estado_inicial = obter_estado_periodo_atual(page)



    data_ini_sel = [estado_inicial["data_inicio"].isoformat()]

    data_fim_sel = [estado_inicial["data_fim"].isoformat()]

    mes_sel      = [estado_inicial["mes"]]

    ano_sel      = [estado_inicial["ano"]]



    frase = random.choice(FRASES_MOTIVACIONAIS)



    # ── Saudação Dinâmica (Perfil / Auth) ──────────────────────────────────────
    primeiro_nome = ""
    try:
        perfil = db.ler_perfil()
        if perfil and perfil.get("nome"):
            partes = str(perfil["nome"]).strip().split()
            if partes and partes[0].lower() not in ("usuário", "usuario"):
                primeiro_nome = partes[0].capitalize()
    except Exception:
        pass

    if not primeiro_nome:
        try:
            usr = db.usuario_atual()
            if usr and getattr(usr, "user_metadata", None):
                meta = usr.user_metadata or {}
                raw_n = meta.get("nome") or meta.get("full_name") or meta.get("first_name")
                if raw_n:
                    partes = str(raw_n).strip().split()
                    if partes and partes[0].lower() not in ("usuário", "usuario"):
                        primeiro_nome = partes[0].capitalize()
        except Exception:
            pass

    saudacao_usuario = f"Olá, {primeiro_nome}! 👋" if primeiro_nome else "Olá! 👋"



    # =========================================================================
    # MOTOR MODULAR DA HOME MOBILE (STITCH MODO ESSENCIAL)
    # =========================================================================
    from views.widgets.dashboard_widgets import (
        carregar_config_widgets_usuario,
        renderizar_widgets_home,
        abrir_gerenciar_home,
    )
    from views.widgets.home_mobile_cards import (
        construir_rodape_gerenciar_home,
        obter_focos_disponiveis,
    )

    home_mobile_container = ft.Column(spacing=12, controls=[])
    home_mobile_wrapper = ft.Container(
        padding=pad(bottom=104),
        content=home_mobile_container,
    )
    estado_home_mobile: dict = {
        "carregando": True,
        "error_msg": None,
        "tem_dados": False,
        "livre_gastar": 0.0,
        "livre_real_hoje": 0.0,
        "livre_projetado_mes": 0.0,
        "competencia_tipo": "atual",
        "competencia_label": "",
        "competencia_abrev": "",
        "protegido_texto": "",
        "livre_gastar_detalhe": {},
        "receitas": 0.0,
        "despesas": 0.0,
        "faturas": 0.0,
        "proximos_vencimentos": [],
        "potes": [],
        "despesas_por_categoria": [],
        "receitas_por_categoria": [],
        "categorias_aba": "despesas",
        "foco_indice": 0,
        "meta_guardar_pct": 20,
        "meta_guardar_atual": 0.0,
        "meta_guardar_alvo": 0.0,
        "demboxes_total": 0.0,
        "demboxes_meta": 0.0,
        "dividas_total": 0.0,
        "dividas_pago": 0.0,
        "plano_ondas": {},
    }

    def _abrir_modal_livre_gastar(_=None):
        from views.widgets.livre_gastar_modal import abrir_modal_livre_gastar

        estado_ref = estado_home_mobile if mobile else estado_home_desktop
        if bool(estado_ref.get("carregando", False)):
            return
        dados_modal = estado_ref.get("livre_gastar_detalhe")
        if not isinstance(dados_modal, dict) or not dados_modal:
            dados_modal = estado_ref
        abrir_modal_livre_gastar(
            page,
            dados_modal,
            privacy_hidden=storage.obter_modo_privacidade(page),
            mobile=mobile,
            on_abrir_painel_sobra=(None if mobile else (lambda: painel_sobra.alternar_expansao())),
        )

    def _abrir_fatura_mobile(cartao_id: str | None = None):
        if cartao_id:
            ir_cartao(page, str(cartao_id))
        else:
            ir_cartoes(page)

    def _abrir_categoria_mobile(cat: dict, aba: str):
        tipo_cat = "Receita" if str(aba).lower() == "receitas" else "Despesa"
        cid = cat.get("categoria_id") or cat.get("id") if isinstance(cat, dict) else None
        if cid:
            ctx_cat = ReportContext.from_query(page).com(
                tipo=tipo_cat,
                categoria_id=str(cid),
                origem="dashboard",
            )
            ir_relatorio_categoria(page, str(cid), ctx_cat)
        else:
            ir_relatorio_lancamentos(page, tipo=tipo_cat, origem="dashboard")

    def _abrir_extrato_pote(pote_id):
        session_set(page, "filtro_pote_id", pote_id)
        ir_relatorio_lancamentos(page, filtros={"pote_id": pote_id})

    def _renderizar_home_mobile(atualizar_ui: bool = True):
        if not mobile:
            return
        tokens_m = T.obter_tokens_tema(page)
        priv_oculta = storage.obter_modo_privacidade(page)
        cfg_w = carregar_config_widgets_usuario(page)

        def _toggle_priv(_=None):
            storage.alternar_modo_privacidade(page)
            try:
                from views.shell_view import sincronizar_shell_privacidade
                sincronizar_shell_privacidade(page)
            except Exception:
                pass
            _renderizar_home_mobile()

        def _abrir_mgr(_=None):
            abrir_gerenciar_home(page, on_saved=lambda _cfg: _renderizar_home_mobile())

        def _trocar_aba_cat(nova_aba: str):
            estado_home_mobile["categorias_aba"] = nova_aba
            _renderizar_home_mobile()

        def _alternar_foco(_=None):
            focos = obter_focos_disponiveis(estado_home_mobile)
            estado_home_mobile["foco_indice"] = (estado_home_mobile.get("foco_indice", 0) + 1) % max(1, len(focos))
            _renderizar_home_mobile()

        erro_m = str(estado_home_mobile.get("error_msg") or "").strip()
        if erro_m and not bool(estado_home_mobile.get("carregando", False)):
            card_erro_m = construir_card_erro_dashboard(
                erro_m,
                on_retry=lambda _=None: carregar(inicial=False, force_refresh=True),
                is_dark=bool(tokens_m.get("IS_DARK", True)),
                tokens=tokens_m,
            )
            if not bool(estado_home_mobile.get("tem_dados", False)):
                home_mobile_container.controls = [
                    card_erro_m,
                    construir_rodape_gerenciar_home(_abrir_mgr, tokens_m),
                ]
                if atualizar_ui:
                    try:
                        home_mobile_container.update()
                    except Exception:
                        try:
                            page.update()
                        except Exception:
                            pass
                return

        ctx_home = dict(estado_home_mobile)
        ctx_home.update({
            "privacidade_oculta": priv_oculta,
            "on_toggle_privacidade": _toggle_priv,
            "on_open_manager": _abrir_mgr,
            "on_tap_livre": _abrir_modal_livre_gastar,
            "on_tap_protegido": _abrir_modal_livre_gastar,
            "on_tap_entradas": lambda _: ir_relatorio_lancamentos(page, tipo="Receita", origem="dashboard"),
            "on_tap_saidas": lambda _: ir_relatorio_lancamentos(page, tipo="Despesa", origem="dashboard"),
            "on_tap_faturas": lambda _: ir_cartoes(page),
            "on_ver_faturas_contas": lambda _: navegar(page, "/calendario"),
            "on_ver_potes": lambda _: navegar(page, "/configuracoes?aba=potes"),
            "on_tap_pote": _abrir_extrato_pote,
            "on_change_categorias_aba": _trocar_aba_cat,
            "on_tap_categoria": _abrir_categoria_mobile,
            "on_ver_relatorios": lambda _: ir_hub_relatorios(page),
            "on_toggle_foco": _alternar_foco,
            "on_acao_meta_guardar": lambda _: navegar(page, "/caixinhas"),
            "on_acao_demboxes": lambda _: navegar(page, "/caixinhas"),
            "on_acao_dividas": lambda _: navegar(page, "/caixinhas"),
            "on_abrir_ondas": lambda _: navegar(page, "/ondas"),
        })

        cards = renderizar_widgets_home(cfg_w, ctx_home, tokens_m)
        if erro_m and not bool(estado_home_mobile.get("carregando", False)):
            cards.insert(
                0,
                construir_card_erro_dashboard(
                    erro_m,
                    on_retry=lambda _=None: carregar(inicial=False, force_refresh=True),
                    is_dark=bool(tokens_m.get("IS_DARK", True)),
                    tokens=tokens_m,
                ),
            )
        cards.append(construir_rodape_gerenciar_home(_abrir_mgr, tokens_m))
        home_mobile_container.controls = cards
        if atualizar_ui:
            try:
                home_mobile_container.update()
            except Exception:
                try:
                    page.update()
                except Exception:
                    pass

    if mobile:
        page._home_mobile_on_widgets_saved = lambda _cfg: _renderizar_home_mobile()

    # =========================================================================
    # MOTOR MODULAR DO DASHBOARD DESKTOP (STITCH MODO ESSENCIAL DESKTOP)
    # =========================================================================
    home_desktop_wrapper = ft.Container(padding=pad(bottom=32))
    estado_home_desktop: dict = {
        "carregando": True,
        "error_msg": None,
        "tem_dados": False,
        "mes": mes_sel[0],
        "ano": ano_sel[0],
        "mes_nome_lower": "",
        "livre_gastar": 0.0,
        "livre_real_hoje": 0.0,
        "livre_projetado_mes": 0.0,
        "competencia_tipo": "atual",
        "competencia_label": "",
        "competencia_abrev": "",
        "protegido_texto": "Protegido · contas fixas reservadas",
        "livre_gastar_detalhe": {},
        "travado_pior_dia": False,
        "tem_armadilha_fluxo": False,
        "teto_seguro": 0.0,
        "sugestao_guardar_pct": 50.0,
        "receitas": 0.0,
        "qtd_receitas": 0,
        "despesas": 0.0,
        "qtd_despesas": 0,
        "faturas_abertas": 0.0,
        "qtd_cartoes": 0,
        "faturas_proximas": [],
        "faturas_todas_abertas": [],
        "qtd_pendencias_15d": 0,
        "total_pendencias_15d": 0.0,
        "meta_liberdade_guardado": 0.0,
        "meta_liberdade_alvo": 0.0,
        "prazeres_gasto": 0.0,
        "prazeres_limite": 0.0,
        "despesas_por_categoria": [],
        "receitas_por_categoria": [],
        "demboxes": {"guardado": 0.0, "consumido": 0.0, "compromissos": 0.0, "itens": []},
        "potes": [],
        "transacoes_recentes": [],
        "historico_mensal": [],
        "pacote_cal": {},
    }
    _on_cal_refresh_desktop_ref: list = [None]

    def _abrir_abastecer_dembox_desktop(cx: dict):
        if not isinstance(cx, dict):
            return
        try:
            from views.widgets.dashboard_charts import _abrir_modal_abastecer_rapido
            _abrir_modal_abastecer_rapido(page, cx, ultimo_pacote)
        except Exception:
            navegar(page, "/caixinhas")

    def _abrir_gastar_dembox_desktop(cx: dict):
        if not isinstance(cx, dict):
            return
        try:
            from views.widgets.dashboard_charts import _abrir_modal_gastar_rapido
            _abrir_modal_gastar_rapido(page, cx, ultimo_pacote)
        except Exception:
            navegar(page, "/caixinhas")

    def _toggle_privacidade_desktop(_=None):
        storage.alternar_modo_privacidade(page)
        try:
            from views.shell_view import sincronizar_shell_privacidade
            sincronizar_shell_privacidade(page)
        except Exception:
            pass
        _renderizar_home_desktop()

    def _renderizar_home_desktop(atualizar_ui: bool = True):
        if mobile:
            return
        from views.widgets.dashboard_widgets import obter_mapa_widgets_habilitados

        tk_desk = T.get_desktop_tokens(page)
        priv_oculta = storage.obter_modo_privacidade(page)
        hab_map = obter_mapa_widgets_habilitados(page)

        def _abrir_mgr_desk(_=None):
            abrir_gerenciar_home(page, on_saved=lambda _cfg: _renderizar_home_desktop())

        def _abrir_cat_desk(cat: dict, modo: str = "despesas"):
            try:
                from views.relatorios_view import abrir_relatorios_com_filtro
                tipo_f = "receita" if str(modo).lower().startswith("rec") else "despesa"
                nome_c = (cat.get("nome") or cat.get("categoria")) if isinstance(cat, dict) else None
                cid = (cat.get("categoria_id") or cat.get("id")) if isinstance(cat, dict) else None
                abrir_relatorios_com_filtro(
                    page,
                    tipo=tipo_f,
                    categoria=nome_c or cid,
                    categoria_id=cid,
                    mes=mes_sel[0],
                    ano=ano_sel[0],
                )
                return
            except Exception:
                pass
            _abrir_categoria_mobile(cat, modo)

        def _abrir_item_fatura_desk(item: dict):
            if not isinstance(item, dict):
                ir_cartoes(page)
                return
            if item.get("cartao_id"):
                ir_cartao(page, str(item["cartao_id"]))
            elif item.get("tipo") == "conta":
                navegar(page, "/calendario")
            else:
                ir_cartoes(page)

        def _abrir_pote_desk(pote: dict):
            if isinstance(pote, dict) and pote.get("id"):
                _abrir_extrato_pote(pote["id"])
            else:
                navegar(page, "/configuracoes?aba=potes")

        def _separar_agora_desk(_=None):
            alvo_l = float(estado_home_desktop.get("meta_liberdade_alvo", 0.0) or 0.0)
            guard_l = float(estado_home_desktop.get("meta_liberdade_guardado", 0.0) or 0.0)
            falta_l = max(0.0, round(alvo_l - guard_l, 2))
            _abrir_lancamento_aporte(falta_l if falta_l > 0.005 else max(0.0, float(estado_home_desktop.get("livre_gastar", 0.0) or 0.0)))

        cbs_desk = {
            "on_retry": lambda _=None: carregar(inicial=False, force_refresh=True),
            "on_click_livre": _abrir_modal_livre_gastar,
            "on_click_receitas": lambda _=None: ir_relatorio_lancamentos(page, tipo="Receita", origem="dashboard"),
            "on_click_despesas": lambda _=None: ir_relatorio_lancamentos(page, tipo="Despesa", origem="dashboard"),
            "on_click_faturas": lambda _=None: ir_cartoes(page),
            "on_toggle_privacy": _toggle_privacidade_desktop,
            "on_click_modo": _abrir_mgr_desk,
            "on_ver_faturas": lambda _=None: ir_cartoes(page),
            "on_item_fatura_click": _abrir_item_fatura_desk,
            "on_separar_agora": _separar_agora_desk,
            "on_calendario_refresh": _on_cal_refresh_desktop_ref[0],
            "data_inicio": data_ini_sel[0],
            "data_fim": data_fim_sel[0],
            "on_categoria_click": _abrir_cat_desk,
            "on_gerenciar_demboxes": lambda _=None: navegar(page, "/caixinhas"),
            "on_abastecer_dembox": _abrir_abastecer_dembox_desktop,
            "on_gastar_dembox": _abrir_gastar_dembox_desktop,
            "on_ajustar_metas": lambda _=None: navegar(page, "/configuracoes?aba=potes"),
            "on_pote_click": _abrir_pote_desk,
            "on_ver_transacoes": lambda _=None: ir_relatorio_lancamentos(page, origem="dashboard"),
            "on_gerenciar_home": _abrir_mgr_desk,
        }

        arvore_desk = construir_dashboard_desktop(
            page,
            estado_home_desktop,
            privacy_hidden=priv_oculta,
            is_dark=bool(tk_desk.get("is_dark", True)),
            tokens=tk_desk,
            widgets_habilitados=hab_map,
            painel_sobra_control=painel_sobra.container,
            callbacks=cbs_desk,
        )
        home_desktop_wrapper.content = arvore_desk
        if atualizar_ui:
            try:
                home_desktop_wrapper.update()
            except Exception:
                try:
                    page.update()
                except Exception:
                    pass

    # ── Referências mutáveis para KPIs ────────────────────────────────────────

    # No card "Caixa Livre", o valor grande em destaque é o valor LIVRE (para gastar sem culpa).

    # O Total da Sobra e o valor de Guardar/Investir aparecem apenas ao clicar para expandir!

    tam_fonte_kpi = 16 if mobile else 20

    tam_fonte_kpi_outros = 15 if mobile else 18



    txt_caixa_livre = ft.Text(

        PLACEHOLDER_CARREGANDO,

        color=T.PRIMARY,

        size=tam_fonte_kpi,

        weight=ft.FontWeight.BOLD,

        max_lines=1,

        overflow=ft.TextOverflow.ELLIPSIS,

    )

    txt_sub_caixa_livre = ft.Text(

        "Livre p/ gastar · Toque p/ detalhes",

        color=T.TEXT_MUTED,

        size=9.5 if mobile else 11,

        max_lines=1,

        overflow=ft.TextOverflow.ELLIPSIS,

    )

    txt_receitas = ft.Text(

        PLACEHOLDER_CARREGANDO,

        color=T.RECEITA,

        size=tam_fonte_kpi_outros,

        weight=ft.FontWeight.BOLD,

        max_lines=1,

        overflow=ft.TextOverflow.ELLIPSIS,

    )

    txt_despesas = ft.Text(

        PLACEHOLDER_CARREGANDO,

        color=T.DESPESA,

        size=tam_fonte_kpi_outros,

        weight=ft.FontWeight.BOLD,

        max_lines=1,

        overflow=ft.TextOverflow.ELLIPSIS,

    )

    txt_faturas = ft.Text(

        PLACEHOLDER_CARREGANDO,

        color=T.WARNING,

        size=tam_fonte_kpi_outros,

        weight=ft.FontWeight.BOLD,

        max_lines=1,

        overflow=ft.TextOverflow.ELLIPSIS,

    )

    txt_sub_periodo = ft.Text(

        f"Período: {formatar_data_br(data_ini_sel[0])} a {formatar_data_br(data_fim_sel[0])}",

        color=T.TEXT_MUTED,

        size=11.5,

    )



    spinner = ft.ProgressRing(color=T.PRIMARY, width=20, height=20, stroke_width=2.2, visible=False)

    grid_graficos = ft.ResponsiveRow(spacing=14, run_spacing=14, controls=[])



    area_potes = ft.Column(spacing=0, controls=[])

    area_calendario = ft.Column(spacing=0, controls=[])

    area_trabalho_resumo = ft.Column(spacing=0, visible=False, controls=[])
    area_plano_ondas = ft.Column(spacing=0, visible=False, controls=[])

    card_kpi_caixa_livre_ref: list[ft.Container] = []
    saldo_contas_snap_ref: list[float | None] = [None]



    def _atualizar_subtitulo_kpi_sobra(dados: dict, expandido: bool):

        sobra_val = float(dados.get("sobra", 0.0) or 0.0)

        livre_val = float(dados.get("valor_livre_culpa", 0.0) or 0.0)

        tem_armadilha = bool(dados.get("tem_armadilha_fluxo", False))

        travado = bool(dados.get("travar_pelo_teto_seguro", True))

        teto_seguro = float(dados.get("teto_seguro_gasto", sobra_val) or 0.0)

        livre_proj = float(dados.get("valor_livre_projetado", livre_val) or 0.0)



        eh_fechado = bool(dados.get("eh_mes_fechado", False))

        if dados.get("tem_sobra"):

            # Destaca em tamanho maior o valor Livre no card Caixa Livre (blindado pelo Teto Seguro se ativo)

            txt_caixa_livre.value = formatar_moeda(livre_val)

            if tem_armadilha and travado and not eh_fechado:

                txt_caixa_livre.color = "#06B6D4" if teto_seguro > 0 else T.WARNING

                txt_sub_caixa_livre.value = (

                    f"🛡️ Seguro hoje (Mês: {formatar_moeda(livre_proj)})"

                    if not expandido

                    else f"🛡️ Blindado pelo Pior Dia · Teto {formatar_moeda(teto_seguro)}"

                )

                txt_sub_caixa_livre.color = "#06B6D4" if teto_seguro > 0 else T.WARNING

            elif eh_fechado:
                saldo_em_conta = saldo_contas_snap_ref[0]
                if saldo_em_conta is None:
                    try:
                        saldo_em_conta = float(db.obter_saldo_consolidado_contas() or 0.0)
                    except Exception:
                        saldo_em_conta = 0.0
                saldo_ant_est = round(saldo_em_conta - livre_val, 2)
                txt_caixa_livre.color = T.PRIMARY
                txt_sub_caixa_livre.value = (
                    f"Resultado do mês · Em conta: {formatar_moeda(saldo_em_conta)} · Ocultar"
                    if expandido
                    else f"Resultado do mês · Em conta: {formatar_moeda(saldo_em_conta)}"
                )
                txt_sub_caixa_livre.color = T.TEXT_MUTED
                if card_kpi_caixa_livre_ref:
                    card_kpi_caixa_livre_ref[0].tooltip = (
                        f"Sobra isolada do mês: {formatar_moeda(livre_val)} | "
                        f"Saldo anterior ({formatar_moeda(saldo_ant_est)}) + Resultado ({formatar_moeda(livre_val)}) "
                        f"= {formatar_moeda(saldo_em_conta)} em conta"
                    )

            else:

                txt_caixa_livre.color = T.PRIMARY

                txt_sub_caixa_livre.value = (

                    "Livre p/ gastar · Ocultar total e guardar"

                    if expandido

                    else "Livre p/ gastar · Toque p/ ver total e guardar"

                )

                txt_sub_caixa_livre.color = T.TEXT_MUTED

        elif dados.get("em_deficit"):

            def_val = float(dados.get("deficit", 0.0) or 0.0)

            txt_caixa_livre.value = f"-{formatar_moeda(def_val)}" if def_val > 0.005 else formatar_moeda(sobra_val)

            txt_caixa_livre.color = T.DESPESA

            txt_sub_caixa_livre.value = "Déficit no período · Toque p/ detalhes"

            txt_sub_caixa_livre.color = T.DESPESA

        else:

            txt_caixa_livre.value = "R$ 0,00"

            txt_caixa_livre.color = T.PRIMARY

            txt_sub_caixa_livre.value = "Livre p/ gastar · Toque p/ ratear sobra"

            txt_sub_caixa_livre.color = T.TEXT_MUTED



        if card_kpi_caixa_livre_ref:

            card_kpi_caixa_livre_ref[0].border = (

                borda(1.5, T.PRIMARY) if expandido else borda()

            )

            card_kpi_caixa_livre_ref[0].bgcolor = (

                T.cor_com_opacidade(T.PRIMARY, 0.06) if expandido else T.SURFACE

            )



    def _abrir_lancamento_aporte(valor_sugerido: float, extra_id: str | None = None):

        from views.investimentos_view import abrir_modal_aporte_sobra_dashboard

        def _apos_salvar_aporte():
            if extra_id:
                try:
                    painel_sobra.dispensar_renda_extra(extra_id)
                except Exception:
                    pass
            _recarregar_apos_mutacao()

        abrir_modal_aporte_sobra_dashboard(

            page=page,

            valor_sugerido=valor_sugerido,

            on_saved=_apos_salvar_aporte,

        )



    def _ao_alterar_potes_no_slider(novos_potes: list[dict]):

        if area_potes.controls:

            ctrl_p = getattr(area_potes.controls[0], "atualizar_potes", None)

            if callable(ctrl_p):

                ctrl_p(novos_potes)

            elif hasattr(area_potes.controls[0], "controller"):

                area_potes.controls[0].controller.atualizar_potes_em_tempo_real(novos_potes)



    painel_sobra = PainelGestaoSobra(

        page=page,

        mobile=mobile,

        on_atualizar_kpi_subtitulo=_atualizar_subtitulo_kpi_sobra,

        on_lancar_investimento=_abrir_lancamento_aporte,

        on_potes_alterados=_ao_alterar_potes_no_slider,

    )



    def _ao_liberar_sobra_pote(posicao: int, liberar: bool):

        """Libera/restaura a sobra de um pote manual e atualiza cards + Caixa Livre na hora."""

        try:

            painel_sobra.alternar_liberacao_pote(posicao, liberar)

            mostrar_feedback(

                page,

                "Sobra liberada para o Caixa Livre." if liberar else "Reserva do pote restaurada.",

                "sucesso",

            )

        except Exception as ex:

            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível atualizar o pote. Tente novamente."), "erro")

    def _abrir_ajuste_rapido_dia_a_dia(pote_info: dict):

        """Mini-modal discreto para ajustar o teto de Dia a Dia no mês (ou voltar à base do mês anterior)."""

        val_atual = float(pote_info.get("previsto") or 0.0)
        val_ant = float(pote_info.get("gasto_mes_anterior") or 0.0)
        tf_val = ft.TextField(
            value=f"{val_atual:.2f}".replace(".", ","),
            label="Teto de Dia a Dia neste mês (R$)",
            prefix=ft.Text("R$ ", color=T.TEXT_MUTED, size=13),
            keyboard_type=ft.KeyboardType.NUMBER,
            autofocus=True,
            **T.campo_estilo(),
        )

        def _aplicar_manual(_):
            try:
                txt = str(tf_val.value or "0").replace("R$", "").replace(".", "").replace(",", ".").strip()
                novo_v = max(0.0, round(float(txt or 0.0), 2))
            except ValueError:
                mostrar_feedback(page, "Informe um valor válido em R$.", "alerta")
                return
            try:
                page.pop_dialog()
            except Exception:
                pass
            painel_sobra.atualizar_teto_dia_a_dia(novo_v)
            mostrar_feedback(page, f"Teto de Dia a Dia ajustado para {formatar_moeda(novo_v)}.", "sucesso")

        def _usar_base_anterior(_):
            try:
                page.pop_dialog()
            except Exception:
                pass
            painel_sobra.atualizar_teto_dia_a_dia(None)
            mostrar_feedback(
                page,
                f"Dia a Dia voltou para a base do mês anterior ({formatar_moeda(val_ant)}).",
                "sucesso",
            )

        botoes_extra = []
        if val_ant > 0.005:
            botoes_extra.append(
                ft.OutlinedButton(
                    content=ft.Text(f"Usar mês anterior ({formatar_moeda(val_ant)})", size=12),
                    on_click=_usar_base_anterior,
                    style=ft.ButtonStyle(
                        side=ft.BorderSide(1, T.BORDER),
                        shape=ft.RoundedRectangleBorder(radius=9),
                    ),
                )
            )

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=T.SURFACE,
            title=ft.Text("Ajuste rápido · Dia a Dia", size=15, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
            content=ft.Column(
                tight=True,
                spacing=10,
                width=340,
                controls=[
                    ft.Text(
                        "Defina um teto personalizado apenas para este mês (útil se o mês passado foi fora da curva).",
                        size=11.5,
                        color=T.TEXT_MUTED,
                    ),
                    tf_val,
                    *botoes_extra,
                ],
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: page.pop_dialog()),
                ft.FilledButton(
                    "Salvar",
                    on_click=_aplicar_manual,
                    style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=ft.Colors.WHITE),
                ),
            ],
        )
        page.show_dialog(dlg)



    def _abrir_configurador_metas(_=None):

        """Abre o configurador espelhado (mesmo período/receita/gastos do Dashboard) sem trocar de tela."""

        from views.widgets.potes_config import montar_aba_potes



        def _fechar_e_recarregar():

            try:

                page.pop_dialog()

            except Exception:

                pass

            _recarregar_apos_mutacao()



        conteudo = montar_aba_potes(

            page,

            mes=mes_sel[0],

            ano=ano_sel[0],

            data_ini=data_ini_sel[0],

            data_fim=data_fim_sel[0],

            ao_salvar=_fechar_e_recarregar,

        )

        largura = max(320, min(1120, int((page.width or 1000) - 24)))

        altura = max(420, int((page.height or 800) * 0.82))

        dlg = ft.AlertDialog(

            modal=False,

            bgcolor=T.BG,

            inset_padding=pad(h=8, v=12),

            title=ft.Row(

                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,

                controls=[

                    ft.Text("Ajustar metas do mês", size=17, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),

                    ft.IconButton(icon=ft.Icons.CLOSE_ROUNDED, icon_color=T.TEXT_MUTED,

                                  on_click=lambda _: page.pop_dialog()),

                ],

            ),

            content=ft.Container(

                width=largura,

                height=altura,

                content=ft.Column(scroll=ft.ScrollMode.AUTO, expand=True, controls=[conteudo]),

            ),

        )

        page.show_dialog(dlg)



    # Cache do último pacote de dados para re-renderizar instantaneamente ao ligar/desligar gráficos

    ultimo_pacote: dict = {}



    def _renderizar_graficos_atuais():

        ids_ativos = storage.obter_graficos_dashboard_memoria(page, GRAFICOS_PADRAO_IDS)

        grid_graficos.controls = construir_grid_graficos(page, ultimo_pacote, ids_ativos)



    # ── Loader Unificado via DashboardSnapshot + Cache de Sessão + request_id ─
    from services.dashboard_service import (
        DashboardLoadError,
        DashboardRequestTracker,
        get_dashboard_snapshot,
        get_dashboard_snapshot_async,
        invalidate_dashboard_cache,
        peek_dashboard_snapshot_cache,
    )

    request_tracker = DashboardRequestTracker()

    def _obter_perfil_id_atual() -> str | None:
        try:
            from core.membro_state import obter_visao_membro_atual
            visao = obter_visao_membro_atual(page)
            if isinstance(visao, dict) and visao.get("id"):
                return str(visao["id"])
        except Exception:
            pass
        return None

    def _recarregar_apos_mutacao():
        try:
            invalidate_dashboard_cache(page)
        except Exception:
            pass
        carregar(inicial=False, force_refresh=True)

    def _aplicar_resumo_trabalho(r_trab):
        try:
            tem_perfis = False
            if isinstance(r_trab, dict):
                perfis_l = r_trab.get("perfis") or []
                qtd_p = int(r_trab.get("qtd_perfis") or len(perfis_l) or 0)
                tem_perfis = bool(r_trab.get("possui_perfis") or qtd_p > 0)
            if not tem_perfis:
                area_trabalho_resumo.controls = []
                area_trabalho_resumo.visible = False
                return

            from core.nav import ir_trabalho
            from core.membro_state import definir_visao_trabalho_atual
            from views.widgets.trabalho_dashboard_card import criar_card_resumo_trabalho

            def _abrir_pt(pt_ou_id):
                if isinstance(pt_ou_id, dict):
                    pt_id = str(pt_ou_id.get("id") or "")
                    if pt_id:
                        definir_visao_trabalho_atual(page, pt_ou_id)
                        ir_trabalho(page, pt_id)
                elif pt_ou_id:
                    ir_trabalho(page, str(pt_ou_id))

            card_t = criar_card_resumo_trabalho(page, r_trab, on_abrir_perfil=_abrir_pt)
            area_trabalho_resumo.controls = [card_t, ft.Container(height=12 if mobile else 16)]
            area_trabalho_resumo.visible = True
        except Exception:
            area_trabalho_resumo.controls = []
            area_trabalho_resumo.visible = False

    def _aplicar_erro(mensagem_erro: str, *, atualizar_ui: bool = True):
        msg_final = str(mensagem_erro or "Não foi possível carregar os dados do período.").strip()
        finalizar_placeholders(txt_caixa_livre, txt_receitas, txt_despesas, txt_faturas)
        spinner.visible = False
        if mobile:
            estado_home_mobile["carregando"] = False
            estado_home_mobile["error_msg"] = msg_final
            _renderizar_home_mobile(atualizar_ui=atualizar_ui)
        else:
            estado_home_desktop["carregando"] = False
            estado_home_desktop["error_msg"] = msg_final
            _renderizar_home_desktop(atualizar_ui=atualizar_ui)

    def _aplicar_snapshot(snap, *, atualizar_ui: bool = True):
        if snap is None:
            return
        if getattr(snap, "error_msg", None):
            _aplicar_erro(str(snap.error_msg), atualizar_ui=atualizar_ui)
            return

        di = str(snap.data_inicio or data_ini_sel[0])
        df = str(snap.data_fim or data_fim_sel[0])
        m = int(snap.mes or mes_sel[0])
        a = int(snap.ano or ano_sel[0])

        rec = float(snap.receitas or 0.0)
        desp = float(snap.despesas or 0.0)
        faturas_ab = float(snap.faturas_abertas or 0.0)
        overview = snap.overview if isinstance(snap.overview, dict) else {
            "receitas": rec,
            "despesas": desp,
            "total_faturas": faturas_ab,
            "qtd_receitas": int(snap.qtd_entradas or 0),
            "qtd_despesas": int(snap.qtd_lancamentos or 0),
        }
        pacote_p = snap.pacote_periodo if isinstance(snap.pacote_periodo, dict) else {}
        pacote_cal_efetivo = snap.pacote_cal if isinstance(snap.pacote_cal, dict) else {}
        resumo_potes_efetivo = snap.potes_resumo if isinstance(snap.potes_resumo, dict) else {}
        r_caixinhas = snap.resumo_caixinhas if isinstance(snap.resumo_caixinhas, dict) else {}
        r_cart = snap.resumo_cartoes if isinstance(snap.resumo_cartoes, (dict, list)) else {}
        plano_ondas_efetivo = snap.plano_ondas if isinstance(snap.plano_ondas, dict) else {}
        prot_fluxo = snap.protecao_fluxo if isinstance(snap.protecao_fluxo, dict) else pacote_cal_efetivo.get("protecao_fluxo")

        if mobile:
            _aplicar_resumo_trabalho(snap.resumo_trabalho)
        else:
            area_trabalho_resumo.controls = []
            area_trabalho_resumo.visible = False

        txt_receitas.value = formatar_moeda(rec)
        txt_despesas.value = formatar_moeda(desp)
        txt_faturas.value = formatar_moeda(faturas_ab)
        saldo_contas_snap_ref[0] = float(getattr(snap, "saldo_contas", 0.0) or 0.0)

        piso_fix_local = storage.obter_piso_custos_fixos(page, 1150.0)
        painel_sobra.atualizar_periodo(
            rec,
            desp,
            mes=m,
            ano=a,
            protecao_fluxo=prot_fluxo,
            resumo_potes=resumo_potes_efetivo,
            piso_custos_fixos=piso_fix_local,
            dias_fluxo=pacote_cal_efetivo.get("dias") if isinstance(pacote_cal_efetivo, dict) else None,
            acumulados_por_dia=pacote_cal_efetivo.get("acumulados_por_dia") if isinstance(pacote_cal_efetivo, dict) else None,
            plano_ondas=plano_ondas_efetivo,
            evitar_db=bool(getattr(snap, "from_cache", False)),
        )

        area_plano_ondas.controls = []
        area_plano_ondas.visible = False

        ultimo_pacote.clear()
        ultimo_pacote.update({
            "data_inicio": di,
            "data_fim": df,
            "overview": overview,
            "resumo_caixinhas": r_caixinhas,
            "on_refresh": _recarregar_apos_mutacao,
            "despesas_por_categoria": pacote_p.get("despesas_por_categoria", snap.despesas_por_categoria),
            "receitas_por_categoria": pacote_p.get("receitas_por_categoria", snap.receitas_por_categoria),
            "frequencia_diaria": pacote_p.get("frequencia_diaria") or [],
            "despesas_por_forma": pacote_p.get("despesas_por_forma") or [],
            "balanco_6_meses": list(snap.historico_mensal or [])[-6:],
            "resumo_cartoes": r_cart if isinstance(r_cart, dict) else {},
            "transacoes_recentes": list(snap.transacoes_recentes or []),
        })

        r_potes_ui = dict(resumo_potes_efetivo)
        r_potes_ui["renda"] = rec
        r_potes_ui["base_utilizada"] = rec
        r_potes_ui["mes_referencia"] = m
        r_potes_ui["ano_referencia"] = a
        if snap.potes and not r_potes_ui.get("potes"):
            r_potes_ui["potes"] = list(snap.potes)

        try:
            pot_calc = painel_sobra.obter_dados_atuais().get("potes_atualizados")
            if pot_calc and isinstance(pot_calc, list):
                mapa_efetivo = {
                    p.get("posicao"): p
                    for p in (r_potes_ui.get("potes") or [])
                    if isinstance(p, dict) and p.get("posicao")
                }
                potes_finais = []
                for pc in pot_calc:
                    pos = pc.get("posicao")
                    pef = mapa_efetivo.get(pos, {})
                    p_mesclado = dict(pc)
                    if float(pc.get("gasto", 0) or 0) == 0 and float(pef.get("gasto", 0) or 0) > 0:
                        p_mesclado["gasto"] = float(pef.get("gasto", 0) or 0)
                        p_mesclado["qtd_transacoes"] = int(pef.get("qtd_transacoes", 0) or 0)
                        prev = float(p_mesclado.get("previsto", 0) or 0)
                        p_mesclado["restante"] = round(prev - p_mesclado["gasto"], 2)
                    elif "qtd_transacoes" not in p_mesclado and "qtd_transacoes" in pef:
                        p_mesclado["qtd_transacoes"] = int(pef.get("qtd_transacoes", 0) or 0)
                    gasto_f = float(p_mesclado.get("gasto", 0) or 0)
                    prev_f = float(p_mesclado.get("previsto", 0) or 0)
                    if prev_f > 0.005:
                        p_mesclado["percentual_usado"] = round((gasto_f / prev_f) * 100.0, 2)
                    elif gasto_f > 0.005:
                        p_mesclado["percentual_usado"] = 100.0
                    else:
                        p_mesclado["percentual_usado"] = 0.0
                    potes_finais.append(p_mesclado)
                r_potes_ui["potes"] = potes_finais
        except Exception as ex_pot:
            print(f"[DashboardView] Aviso ao mesclar potes: {_sec.sanitizar_mensagem_log(ex_pot)}")

        try:
            from services import potes_service as _potes_svc_cache
            _potes_svc_cache.registrar_resumo_potes_ui_mes(a, m, r_potes_ui)
        except Exception:
            pass

        # Runtime invariant check: Integridade dos 6 Potes
        tot_desp_efetiva = float(r_potes_ui.get("total_gasto", 0) or desp or 0)
        soma_gastos_potes = sum(float(p.get("gasto", 0) or 0) for p in r_potes_ui.get("potes", []))
        if tot_desp_efetiva > 0.005 and soma_gastos_potes < 0.005:
            print(f"[ALERTA_INTEGRIDADE_POTES] ATENCAO: Despesa total do periodo e R$ {tot_desp_efetiva:.2f}, mas soma dos potes e R$ {soma_gastos_potes:.2f}!")

        def _ao_trocar_modo_saldo_dashboard(novo_modo: str = None):
            m_modo = novo_modo or storage.obter_modo_saldo_calendario(page)
            s_c = float(
                overview.get("saldo_contas")
                if overview.get("saldo_contas") is not None
                else (
                    snap.saldo_contas
                    if getattr(snap, "saldo_contas", None) is not None
                    else (pacote_cal_efetivo.get("saldo_contas_consolidado") or 0.0)
                )
            )
            db.recalcular_modo_calendario(pacote_cal_efetivo, m_modo, saldo_contas=s_c)
            p_flx = pacote_cal_efetivo.get("protecao_fluxo") if isinstance(pacote_cal_efetivo, dict) else None
            painel_sobra.atualizar_periodo(
                rec,
                desp,
                mes=m,
                ano=a,
                protecao_fluxo=p_flx,
                dias_fluxo=pacote_cal_efetivo.get("dias") if isinstance(pacote_cal_efetivo, dict) else None,
                acumulados_por_dia=pacote_cal_efetivo.get("acumulados_por_dia") if isinstance(pacote_cal_efetivo, dict) else None,
                plano_ondas=None,
            )
            if not mobile:
                dados_sobra_upd = {}
                try:
                    dados_sobra_upd = painel_sobra.obter_dados_atuais() or {}
                except Exception:
                    dados_sobra_upd = {}
                est_upd = montar_estado_dashboard_desktop(
                    rec=rec,
                    desp=desp,
                    overview=overview,
                    dados_sobra=dados_sobra_upd,
                    r_potes_ui=r_potes_ui,
                    ultimo_pacote=ultimo_pacote,
                    r_cart=r_cart,
                    pacote_cal=pacote_cal_efetivo,
                    r_caixinhas=r_caixinhas,
                    historico_12m=list(snap.historico_mensal or []),
                    mes=m,
                    ano=a,
                    data_ini=di,
                    data_fim=df,
                    on_tap_fatura=_abrir_fatura_mobile,
                    on_tap_conta=lambda _: navegar(page, "/calendario"),
                )
                try:
                    from core.livre_gastar import calcular_livre_para_gastar

                    demboxes_fat_upd: list[dict] = []
                    if isinstance(r_cart, dict) and isinstance(r_cart.get("demboxes_fatura"), list):
                        demboxes_fat_upd = list(r_cart["demboxes_fatura"])
                    elif est_upd.get("faturas_todas_abertas"):
                        fn_bf = getattr(db, "listar_boxes_fatura", None)
                        if callable(fn_bf) and (
                            getattr(fn_bf, "__module__", "") != "services.supabase_client"
                            or db.usuario_atual() is not None
                        ):
                            try:
                                demboxes_fat_upd = list(fn_bf(mes_ref=m, ano_ref=a) or [])
                            except Exception:
                                demboxes_fat_upd = []

                    res_livre_upd = calcular_livre_para_gastar(
                        mes=m,
                        ano=a,
                        data_inicio=di,
                        data_fim=df,
                        saldo_contas_real=s_c,
                        dados_sobra=dados_sobra_upd,
                        overview=overview,
                        transacoes_periodo=list(getattr(snap, "transacoes_periodo", None) or []),
                        faturas_abertas=list(est_upd.get("faturas_todas_abertas") or []),
                        demboxes_fatura=demboxes_fat_upd,
                        potes=list(est_upd.get("potes") or []),
                        faturas_total_mes=float(est_upd.get("faturas_abertas", 0.0) or 0.0),
                        eh_mes_fechado=bool(dados_sobra_upd.get("eh_mes_fechado", False)),
                    )
                    est_upd["livre_gastar"] = res_livre_upd.livre_real_hoje
                    est_upd["livre_real_hoje"] = res_livre_upd.livre_real_hoje
                    est_upd["livre_projetado_mes"] = res_livre_upd.livre_projetado_mes
                    est_upd["competencia_tipo"] = res_livre_upd.competencia_tipo
                    est_upd["competencia_label"] = res_livre_upd.competencia_label
                    est_upd["competencia_abrev"] = res_livre_upd.competencia_abrev
                    est_upd["subtitulo_prefixo"] = res_livre_upd.subtitulo_prefixo
                    est_upd["protegido_texto"] = res_livre_upd.protegido_texto
                    est_upd["travado_pior_dia"] = bool(
                        res_livre_upd.secao_projecao_mes.get("travado_pior_dia", False)
                    )
                    est_upd["livre_gastar_detalhe"] = res_livre_upd.to_dict()
                except Exception as ex_lg:
                    print(f"[DashboardView] Aviso ao recalcular livre_para_gastar: {_sec.sanitizar_mensagem_log(ex_lg)}")
                est_upd["carregando"] = False
                est_upd["error_msg"] = None
                est_upd["tem_dados"] = True
                estado_home_desktop.update(est_upd)
                _renderizar_home_desktop(atualizar_ui=True)

        _on_cal_refresh_desktop_ref[0] = _ao_trocar_modo_saldo_dashboard
        spinner.visible = False

        if mobile:
            novo_estado_m = snap.to_mobile_state(
                on_tap_fatura=_abrir_fatura_mobile,
                on_tap_conta=lambda _: navegar(page, "/calendario"),
            )
            if r_potes_ui.get("potes"):
                novo_estado_m["potes"] = list(r_potes_ui["potes"])
            novo_estado_m["carregando"] = False
            novo_estado_m["error_msg"] = None
            novo_estado_m["tem_dados"] = True
            estado_home_mobile.update(novo_estado_m)
            _renderizar_home_mobile(atualizar_ui=atualizar_ui)
        else:
            novo_estado_d = snap.to_desktop_state(
                on_tap_fatura=_abrir_fatura_mobile,
                on_tap_conta=lambda _: navegar(page, "/calendario"),
            )
            if r_potes_ui.get("potes"):
                novo_estado_d["potes"] = list(r_potes_ui["potes"])
            novo_estado_d["carregando"] = False
            novo_estado_d["error_msg"] = None
            novo_estado_d["tem_dados"] = True
            estado_home_desktop.update(novo_estado_d)
            _renderizar_home_desktop(atualizar_ui=atualizar_ui)

    def carregar(
        d_ini: str | None = None,
        d_fim: str | None = None,
        mes: int | None = None,
        ano: int | None = None,
        inicial: bool = False,
        force_refresh: bool = False,
    ):
        try:
            from core import security as _sec_dash
            _sec_dash.ativar_sessao_pagina(page)
        except Exception:
            pass

        m = mes or mes_sel[0]
        a = ano or ano_sel[0]
        if d_ini and d_fim:
            di = d_ini
            df = d_fim
        elif mes or ano:
            ult_dia = monthrange(a, m)[1]
            di = f"{a:04d}-{m:02d}-01"
            df = f"{a:04d}-{m:02d}-{ult_dia:02d}"
        else:
            di = d_ini or data_ini_sel[0]
            df = d_fim or data_fim_sel[0]

        data_ini_sel[0] = di
        data_fim_sel[0] = df
        mes_sel[0] = m
        ano_sel[0] = a

        txt_sub_periodo.value = f"Período: {formatar_data_br(di)} a {formatar_data_br(df)}"

        req_id = request_tracker.next_id()
        perfil_id_atual = _obter_perfil_id_atual()
        modo_s_dash = storage.obter_modo_saldo_calendario(page)
        piso_f = storage.obter_piso_custos_fixos(page, 1150.0)

        # Fast-path O(1): cache hit na sessão renderiza instantaneamente (0 queries, 0 skeleton)
        if not force_refresh:
            try:
                snap_cache = peek_dashboard_snapshot_cache(
                    data_inicio=di,
                    data_fim=df,
                    mes=m,
                    ano=a,
                    perfil_id=perfil_id_atual,
                    page=page,
                    modo_saldo=modo_s_dash,
                    include_mobile_extras=mobile,
                )
            except Exception:
                snap_cache = None
            if snap_cache is not None and not getattr(snap_cache, "error_msg", None):
                _aplicar_snapshot(snap_cache, atualizar_ui=(not inicial))
                return

        # Cache miss ou force_refresh: exibe skeletons dentro dos cards (nunca R$ 0,00!)
        spinner.visible = True
        if mobile:
            estado_home_mobile["carregando"] = True
            estado_home_mobile["error_msg"] = None
            estado_home_mobile["tem_dados"] = False
            _renderizar_home_mobile(atualizar_ui=(not inicial))
        else:
            estado_home_desktop["carregando"] = True
            estado_home_desktop["error_msg"] = None
            estado_home_desktop["tem_dados"] = False
            estado_home_desktop["mes"] = m
            estado_home_desktop["ano"] = a
            _renderizar_home_desktop(atualizar_ui=(not inicial))

        loop_check = getattr(page, "loop", None)
        eh_loop_ativo = (
            isinstance(loop_check, asyncio.AbstractEventLoop)
            and loop_check.is_running()
            and hasattr(page, "run_task")
        )

        if not eh_loop_ativo:
            try:
                snap = get_dashboard_snapshot(
                    data_inicio=di,
                    data_fim=df,
                    mes=m,
                    ano=a,
                    perfil_id=perfil_id_atual,
                    page=page,
                    force_refresh=force_refresh,
                    modo_saldo=modo_s_dash,
                    piso_custos_fixos=piso_f,
                    include_mobile_extras=mobile,
                    request_id=req_id,
                    raise_on_error=True,
                )
                if not request_tracker.is_current(req_id):
                    return
                _aplicar_snapshot(snap, atualizar_ui=(not inicial))
            except DashboardLoadError as ex_load:
                if not request_tracker.is_current(req_id):
                    return
                _aplicar_erro(getattr(ex_load, "user_message", str(ex_load)), atualizar_ui=(not inicial))
            except Exception as ex:
                if not request_tracker.is_current(req_id):
                    return
                _aplicar_erro(f"Não foi possível carregar os dados do período: {ex}", atualizar_ui=(not inicial))
            finally:
                spinner.visible = False
            return

        _tok_nav = nav_guard.capturar(page)

        async def _executar_async():
            try:
                try:
                    from core import security as _sec_dash
                    _sec_dash.ativar_sessao_pagina(page)
                except Exception:
                    pass

                if inicial:
                    # Aguarda 1 tick do event loop para garantir que `page.views.append(v)`
                    # no router já montou `home_desktop_wrapper` antes do update.
                    await asyncio.sleep(0)

                snap = await get_dashboard_snapshot_async(
                    data_inicio=di,
                    data_fim=df,
                    mes=m,
                    ano=a,
                    perfil_id=perfil_id_atual,
                    page=page,
                    force_refresh=force_refresh,
                    modo_saldo=modo_s_dash,
                    piso_custos_fixos=piso_f,
                    include_mobile_extras=mobile,
                    request_id=req_id,
                    raise_on_error=True,
                )

                if not nav_guard.vigente(page, _tok_nav) or not request_tracker.is_current(req_id):
                    return  # Resposta obsoleta descartada (navegação ou troca rápida de mês)

                _aplicar_snapshot(snap, atualizar_ui=True)

            except DashboardLoadError as ex_load:
                if not nav_guard.vigente(page, _tok_nav) or not request_tracker.is_current(req_id):
                    return
                _aplicar_erro(getattr(ex_load, "user_message", str(ex_load)), atualizar_ui=True)
            except Exception as ex:
                if not nav_guard.vigente(page, _tok_nav) or not request_tracker.is_current(req_id):
                    return
                _aplicar_erro(f"Não foi possível carregar os dados do período: {ex}", atualizar_ui=True)

        try:
            page.run_task(_executar_async)
        except Exception as ex:
            if request_tracker.is_current(req_id):
                _aplicar_erro(f"Não foi possível iniciar o carregamento: {ex}", atualizar_ui=(not inicial))



    # ── Callbacks do Filtro Global do Shell ───────────────────────────────────

    def on_periodo(d_ini: str, d_fim: str, m: int, a: int):

        carregar(d_ini=d_ini, d_fim=d_fim, mes=m, ano=a, inicial=False)



    def on_mes_ano(m: int, a: int):

        carregar(mes=m, ano=a, inicial=False)

    def on_perfil_change(_novo_membro_id=None):

        carregar(inicial=False)



    # =========================================================================

    # KPI CARDS CLICÁVEIS — Com suporte a reordenação dinâmica

    # =========================================================================

    card_caixa_livre = kpi_clicavel(

        titulo="Caixa Livre",

        valor_control=txt_caixa_livre,

        subtitulo=txt_sub_caixa_livre,

        icone=ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED,

        cor=T.PRIMARY,

        col={"xs": 6, "sm": 6, "md": 3},

        mobile=mobile,

        compacto=mobile,

        ativo=painel_sobra.expandido,

        tooltip="Clique para ver o Total da Sobra e o valor para Guardar/Investir",

        on_click=lambda _: painel_sobra.alternar_expansao(),

    )

    card_kpi_caixa_livre_ref.append(card_caixa_livre)



    mapa_cards_kpis = {

        "caixa_livre": card_caixa_livre,

        "receitas": kpi_clicavel(

            titulo="Receitas",

            valor_control=txt_receitas,

            subtitulo="Ver receitas do período",

            icone=ft.Icons.ARROW_UPWARD_ROUNDED,

            cor=T.RECEITA,

            col={"xs": 6, "sm": 6, "md": 3},

            mobile=mobile,

            compacto=mobile,

            on_click=lambda _: ir_relatorio_lancamentos(page, tipo="Receita", origem="dashboard"),

        ),

        "despesas": kpi_clicavel(

            titulo="Despesas",

            valor_control=txt_despesas,

            subtitulo="Ver despesas do período",

            icone=ft.Icons.ARROW_DOWNWARD_ROUNDED,

            cor=T.DESPESA,

            col={"xs": 6, "sm": 6, "md": 3},

            mobile=mobile,

            compacto=mobile,

            on_click=lambda _: ir_relatorio_lancamentos(page, tipo="Despesa", origem="dashboard"),

        ),

        "faturas": kpi_clicavel(

            titulo="Faturas Abertas",

            valor_control=txt_faturas,

            subtitulo="Ver cartões e faturas",

            icone=ft.Icons.CREDIT_CARD_ROUNDED,

            cor=T.WARNING,

            col={"xs": 6, "sm": 6, "md": 3},

            mobile=mobile,

            compacto=mobile,

            on_click=lambda _: ir_cartoes(page),

        ),

    }



    kpis = ft.ResponsiveRow(

        spacing=8 if mobile else 12,

        run_spacing=8 if mobile else 12,

        controls=[],

    )



    def _montar_kpis_ordenados():

        ordem_kpis = storage.obter_ordem_kpis_dashboard(page)

        kpis.controls = [

            mapa_cards_kpis[kid]

            for kid in ordem_kpis

            if kid in mapa_cards_kpis

        ]



    _montar_kpis_ordenados()



    bloco_kpis_e_sobra = ft.Column(

        spacing=0,

        controls=[

            kpis,

            ft.Container(height=12 if mobile else 14),

            painel_sobra.container,

        ],

    )



    # =========================================================================

    # MODAL DE PERSONALIZAÇÃO: ORDEM DAS SEÇÕES, ORDEM DOS KPIS E GRÁFICOS

    # =========================================================================

    corpo_secoes_dinamicas = ft.Column(spacing=16 if mobile else 20, controls=[])



    def _abrir_seletor_graficos(_=None):

        ordem_secoes_atual = list(storage.obter_ordem_secoes_dashboard(page))

        for s_item in CATALOGO_SECOES_DASHBOARD:

            if s_item["id"] not in ordem_secoes_atual:

                ordem_secoes_atual.append(s_item["id"])

        secoes_visiveis_set = set(storage.obter_ordem_secoes_dashboard(page))



        ordem_kpis_atual = list(storage.obter_ordem_kpis_dashboard(page))



        ativos_graf_lista = list(storage.obter_graficos_dashboard_memoria(page, GRAFICOS_PADRAO_IDS))

        ativos_graf_set = set(ativos_graf_lista)

        ordem_graf_catalogo = list(ativos_graf_lista) + [

            g["id"] for g in DASHBOARD_CHARTS_CATALOG if g["id"] not in ativos_graf_set

        ]



        aba_modal = [0]  # 0: Ordem das Seções, 1: Ordem dos Cards Topo, 2: Gráficos

        col_conteudo_modal = ft.Column(tight=True, spacing=8, scroll=ft.ScrollMode.AUTO, controls=[])

        row_abas_modal = ft.Row(spacing=6, wrap=True, controls=[])



        def _mover_item(lista: list, idx: int, delta: int):

            novo_idx = idx + delta

            if 0 <= novo_idx < len(lista):

                lista[idx], lista[novo_idx] = lista[novo_idx], lista[idx]

                _render_modal_body()

                page.update()



        def _render_modal_body():

            # Atualiza abas do modal

            opcoes_abas = [

                (0, "1. Ordem das Seções", ft.Icons.VIEW_AGENDA_ROUNDED),

                (1, "2. Ordem dos Cards", ft.Icons.VIEW_COLUMN_ROUNDED),

                (2, "3. Gráficos", ft.Icons.DONUT_LARGE_ROUNDED),

            ]

            row_abas_modal.controls = [

                ft.Container(

                    padding=pad(h=10, v=6),

                    border_radius=10,

                    bgcolor=T.PRIMARY if aba_modal[0] == i else T.SURFACE_ALT,

                    ink=True,

                    on_click=lambda _, ix=i: (aba_modal.__setitem__(0, ix), _render_modal_body(), page.update()),

                    content=ft.Row(

                        spacing=5,

                        tight=True,

                        controls=[

                            ft.Icon(ic, size=14, color="#FFFFFF" if aba_modal[0] == i else T.TEXT_MUTED),

                            ft.Text(

                                lbl,

                                size=11.5,

                                weight=ft.FontWeight.BOLD if aba_modal[0] == i else ft.FontWeight.W_500,

                                color="#FFFFFF" if aba_modal[0] == i else T.TEXT_MUTED,

                            ),

                        ],

                    ),

                )

                for i, lbl, ic in opcoes_abas

            ]



            col_conteudo_modal.controls.clear()



            if aba_modal[0] == 0:

                col_conteudo_modal.controls.append(

                    ft.Text(

                        "Defina a ordem de exibição dos blocos no Dashboard (use ↑ e ↓):",

                        size=12,

                        color=T.TEXT_MUTED,

                    )

                )

                mapa_sec = {s["id"]: s for s in CATALOGO_SECOES_DASHBOARD}

                for idx, sid in enumerate(ordem_secoes_atual):

                    info = mapa_sec.get(sid)

                    if not info:

                        continue

                    visivel = sid in secoes_visiveis_set



                    def _toggle_sec(e, s_id=sid):

                        if e.control.value:

                            secoes_visiveis_set.add(s_id)

                        elif len(secoes_visiveis_set) > 1:

                            secoes_visiveis_set.discard(s_id)

                        else:

                            e.control.value = True

                        page.update()



                    col_conteudo_modal.controls.append(

                        ft.Container(

                            padding=pad(h=10, v=8),

                            bgcolor=T.SURFACE_ALT,

                            border_radius=10,

                            border=borda(1, T.cor_com_opacidade(info['cor'], 0.25) if visivel else T.BORDER),

                            content=ft.Row(

                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,

                                controls=[

                                    ft.Row(

                                        spacing=8,

                                        expand=True,

                                        controls=[

                                            ft.Container(

                                                padding=pad(h=7, v=3),

                                                border_radius=6,

                                                bgcolor=T.cor_com_opacidade(info['cor'], 0.13),

                                                content=ft.Text(f"{idx + 1}º", size=11, weight=ft.FontWeight.BOLD, color=info["cor"]),

                                            ),

                                            ft.Icon(info["icone"], color=info["cor"], size=18),

                                            ft.Column(

                                                spacing=1,

                                                expand=True,

                                                controls=[

                                                    ft.Text(info["titulo"], size=12.5, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),

                                                    ft.Text(info["subtitulo"], size=10.5, color=T.TEXT_MUTED, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),

                                                ],

                                            ),

                                        ],

                                    ),

                                    ft.Row(

                                        spacing=2,

                                        tight=True,

                                        controls=[

                                            ft.IconButton(

                                                icon=ft.Icons.ARROW_UPWARD_ROUNDED,

                                                icon_size=16,

                                                icon_color=T.TEXT_PRIMARY if idx > 0 else T.TEXT_MUTED,

                                                disabled=(idx == 0),

                                                tooltip="Mover para cima",

                                                on_click=lambda _, i=idx: _mover_item(ordem_secoes_atual, i, -1),

                                            ),

                                            ft.IconButton(

                                                icon=ft.Icons.ARROW_DOWNWARD_ROUNDED,

                                                icon_size=16,

                                                icon_color=T.TEXT_PRIMARY if idx < len(ordem_secoes_atual) - 1 else T.TEXT_MUTED,

                                                disabled=(idx == len(ordem_secoes_atual) - 1),

                                                tooltip="Mover para baixo",

                                                on_click=lambda _, i=idx: _mover_item(ordem_secoes_atual, i, 1),

                                            ),

                                            ft.Switch(

                                                value=visivel,

                                                active_color=T.PRIMARY,

                                                on_change=_toggle_sec,

                                            ),

                                        ],

                                    ),

                                ],

                            ),

                        )

                    )



            elif aba_modal[0] == 1:

                col_conteudo_modal.controls.append(

                    ft.Text(

                        "Escolha a ordem da esquerda para a direita dos 4 Cards Superiores:",

                        size=12,

                        color=T.TEXT_MUTED,

                    )

                )

                mapa_k = {k["id"]: k for k in CATALOGO_KPIS_DASHBOARD}

                for idx, kid in enumerate(ordem_kpis_atual):

                    info = mapa_k.get(kid)

                    if not info:

                        continue

                    col_conteudo_modal.controls.append(

                        ft.Container(

                            padding=pad(h=10, v=8),

                            bgcolor=T.SURFACE_ALT,

                            border_radius=10,

                            border=borda(),

                            content=ft.Row(

                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,

                                controls=[

                                    ft.Row(

                                        spacing=8,

                                        expand=True,

                                        controls=[

                                            ft.Container(

                                                padding=pad(h=7, v=3),

                                                border_radius=6,

                                                bgcolor=T.cor_com_opacidade(info['cor'], 0.13),

                                                content=ft.Text(f"{idx + 1}º", size=11, weight=ft.FontWeight.BOLD, color=info["cor"]),

                                            ),

                                            ft.Icon(info["icone"], color=info["cor"], size=18),

                                            ft.Text(info["titulo"], size=13, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY),

                                        ],

                                    ),

                                    ft.Row(

                                        spacing=2,

                                        tight=True,

                                        controls=[

                                            ft.IconButton(

                                                icon=ft.Icons.ARROW_UPWARD_ROUNDED,

                                                icon_size=16,

                                                icon_color=T.TEXT_PRIMARY if idx > 0 else T.TEXT_MUTED,

                                                disabled=(idx == 0),

                                                on_click=lambda _, i=idx: _mover_item(ordem_kpis_atual, i, -1),

                                            ),

                                            ft.IconButton(

                                                icon=ft.Icons.ARROW_DOWNWARD_ROUNDED,

                                                icon_size=16,

                                                icon_color=T.TEXT_PRIMARY if idx < len(ordem_kpis_atual) - 1 else T.TEXT_MUTED,

                                                disabled=(idx == len(ordem_kpis_atual) - 1),

                                                on_click=lambda _, i=idx: _mover_item(ordem_kpis_atual, i, 1),

                                            ),

                                        ],

                                    ),

                                ],

                            ),

                        )

                    )



            else:

                col_conteudo_modal.controls.append(

                    ft.Text(

                        "Ordene e escolha quais gráficos aparecem no Dashboard:",

                        size=12,

                        color=T.TEXT_MUTED,

                    )

                )

                mapa_g = {g["id"]: g for g in DASHBOARD_CHARTS_CATALOG}

                for idx, gid in enumerate(ordem_graf_catalogo):

                    item = mapa_g.get(gid)

                    if not item:

                        continue

                    ativo_g = gid in ativos_graf_set



                    def _toggle_g(e, g_id=gid):

                        if e.control.value:

                            ativos_graf_set.add(g_id)

                        elif len(ativos_graf_set) > 1:

                            ativos_graf_set.discard(g_id)

                        else:

                            e.control.value = True

                        page.update()



                    col_conteudo_modal.controls.append(

                        ft.Container(

                            padding=pad(h=10, v=8),

                            bgcolor=T.SURFACE_ALT,

                            border_radius=10,

                            border=borda(),

                            content=ft.Row(

                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,

                                controls=[

                                    ft.Row(

                                        spacing=8,

                                        expand=True,

                                        controls=[

                                            ft.Icon(item["icone"], color=item["cor"], size=18),

                                            ft.Column(

                                                spacing=1,

                                                expand=True,

                                                controls=[

                                                    ft.Text(item["titulo"].strip(), color=T.TEXT_PRIMARY, size=12.5, weight=ft.FontWeight.W_600),

                                                    ft.Text(item["subtitulo"], color=T.TEXT_MUTED, size=10.5, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),

                                                ],

                                            ),

                                        ],

                                    ),

                                    ft.Row(

                                        spacing=2,

                                        tight=True,

                                        controls=[

                                            ft.IconButton(

                                                icon=ft.Icons.ARROW_UPWARD_ROUNDED,

                                                icon_size=16,

                                                disabled=(idx == 0),

                                                on_click=lambda _, i=idx: _mover_item(ordem_graf_catalogo, i, -1),

                                            ),

                                            ft.IconButton(

                                                icon=ft.Icons.ARROW_DOWNWARD_ROUNDED,

                                                icon_size=16,

                                                disabled=(idx == len(ordem_graf_catalogo) - 1),

                                                on_click=lambda _, i=idx: _mover_item(ordem_graf_catalogo, i, 1),

                                            ),

                                            ft.Switch(

                                                value=ativo_g,

                                                active_color=T.PRIMARY,

                                                on_change=_toggle_g,

                                            ),

                                        ],

                                    ),

                                ],

                            ),

                        )

                    )



        _render_modal_body()



        def _salvar_escolha(_):

            secoes_finais = [s for s in ordem_secoes_atual if s in secoes_visiveis_set]

            if not secoes_finais:

                secoes_finais = ["kpis"]

            storage.salvar_ordem_secoes_dashboard_sync(page, secoes_finais)

            storage.salvar_ordem_kpis_dashboard_sync(page, ordem_kpis_atual)



            graficos_finais = [g for g in ordem_graf_catalogo if g in ativos_graf_set]

            if not graficos_finais:

                graficos_finais = [GRAFICOS_PADRAO_IDS[0]]

            storage.salvar_graficos_dashboard_sync(page, graficos_finais)



            page.pop_dialog()

            _montar_kpis_ordenados()

            try:
                _renderizar_graficos_atuais()
            except Exception as ex_gr:
                print(f"[DashboardView] Aviso ao renderizar gráficos legados: {_sec.sanitizar_mensagem_log(ex_gr)}")

            _montar_secoes_ordenadas()

            mostrar_feedback(page, "Ordem e layout do Dashboard atualizados!", "sucesso")

            page.update()



        dlg_graf = ft.AlertDialog(

            modal=False,

            bgcolor=T.SURFACE,

            shape=ft.RoundedRectangleBorder(radius=18),

            title=ft.Column(

                spacing=10,

                tight=True,

                controls=[

                    ft.Row(

                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,

                        controls=[

                            ft.Row(

                                spacing=8,

                                controls=[

                                    ft.Icon(ft.Icons.DASHBOARD_CUSTOMIZE_ROUNDED, color=T.PRIMARY, size=20),

                                    ft.Text("Ordenar e Personalizar Dashboard", color=T.TEXT_PRIMARY, size=15.5, weight=ft.FontWeight.BOLD),

                                ],

                            ),

                            ft.IconButton(

                                icon=ft.Icons.CLOSE_ROUNDED,

                                icon_color=T.TEXT_MUTED,

                                icon_size=18,

                                on_click=lambda _: page.pop_dialog(),

                            ),

                        ],

                    ),

                    row_abas_modal,

                ],

            ),

            content=ft.Container(

                width=460,

                height=370,

                content=col_conteudo_modal,

            ),

            actions=[

                ft.TextButton("Cancelar", on_click=lambda _: page.pop_dialog()),

                ft.FilledButton(

                    content=ft.Text("Salvar Ordem", color=ft.Colors.WHITE, weight=ft.FontWeight.BOLD),

                    style=ft.ButtonStyle(

                        bgcolor=T.PRIMARY,

                        shape=ft.RoundedRectangleBorder(radius=10),

                    ),

                    on_click=_salvar_escolha,

                ),

            ],

        )

        page.show_dialog(dlg_graf)



    # =========================================================================

    # BOAS-VINDAS + SUBTÍTULO DO PERÍODO + PERSONALIZAR ORDEM/GRÁFICOS

    # =========================================================================

    boas_vindas = ft.Row(

        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,

        vertical_alignment=ft.CrossAxisAlignment.CENTER,

        controls=[

            ft.Column(

                spacing=3,

                expand=True,

                controls=[

                    ft.Row(

                        spacing=8,

                        vertical_alignment=ft.CrossAxisAlignment.CENTER,

                        controls=[

                            ft.Text(

                                saudacao_usuario,

                                color=T.TEXT_PRIMARY,

                                size=20 if mobile else 24,

                                weight=ft.FontWeight.BOLD,

                            ),

                            spinner,

                        ],

                    ),

                    txt_sub_periodo,

                    ft.Text(

                        f'"{frase}"',

                        color=T.TEXT_MUTED,

                        size=11.5,

                        italic=True,

                        max_lines=1 if mobile else 2,

                        overflow=ft.TextOverflow.ELLIPSIS,

                    ),

                ],

            ),

            ft.Container(

                padding=pad(h=10, v=7),

                border_radius=10,

                bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.09),

                border=borda(1, T.cor_com_opacidade(T.PRIMARY, 0.25)),

                ink=True,

                tooltip="Escolher a ordem das seções, cards e gráficos do Dashboard",

                on_click=_abrir_seletor_graficos,

                content=ft.Row(

                    spacing=6,

                    tight=True,

                    controls=[

                        ft.Icon(ft.Icons.DASHBOARD_CUSTOMIZE_ROUNDED, color=T.PRIMARY, size=16),

                        ft.Text(

                            "Ordenar Tela" if not mobile else "Ordem",

                            color=T.PRIMARY,

                            size=12,

                            weight=ft.FontWeight.W_600,

                        ),

                    ],

                ),

            ),

        ],

    )



    # =========================================================================

    # CABEÇALHO DA SEÇÃO DE GRÁFICOS

    # =========================================================================

    barra_titulo_graficos = ft.Row(

        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,

        vertical_alignment=ft.CrossAxisAlignment.CENTER,

        wrap=True if mobile else False,

        spacing=8,

        controls=[

            ft.Row(

                spacing=8,

                tight=True,

                controls=[

                    ft.Icon(ft.Icons.ANALYTICS_ROUNDED, color=T.PRIMARY, size=18),

                    ft.Text(

                        "Análise Visual do Período",

                        color=T.TEXT_PRIMARY,

                        size=15,

                        weight=ft.FontWeight.BOLD,

                    ),

                ],

            ),

            ft.Row(

                spacing=4,

                wrap=True,

                controls=[

                    ft.TextButton(

                        content=ft.Row(

                            spacing=4,

                            tight=True,

                            controls=[

                                ft.Icon(ft.Icons.ASSESSMENT_ROUNDED, color=T.TEXT_MUTED, size=14),

                                ft.Text("Central de Relatórios", color=T.TEXT_MUTED, size=12, weight=ft.FontWeight.W_500),

                            ],

                        ),

                        on_click=lambda _: ir_hub_relatorios(page),

                    ),

                    ft.TextButton(

                        content=ft.Row(

                            spacing=4,

                            tight=True,

                            controls=[

                                ft.Icon(ft.Icons.TUNE_ROUNDED, color=T.PRIMARY, size=14),

                                ft.Text("Ordenar / Configurar", color=T.PRIMARY, size=12, weight=ft.FontWeight.W_600),

                            ],

                        ),

                        on_click=_abrir_seletor_graficos,

                    ),

                ],

            ),

        ],

    )



    bloco_graficos = ft.Column(

        spacing=8,

        controls=[

            barra_titulo_graficos,

            grid_graficos,

        ],

    )



    # =========================================================================

    # AÇÕES RÁPIDAS (Apenas no Desktop — no Mobile já estão na BottomAppBar/FAB)

    # =========================================================================

    acoes_desktop = ft.Container(

        visible=not mobile,

        padding=pad(all_=20),

        bgcolor=T.SURFACE,

        border_radius=14,

        border=borda(),

        content=ft.Column(

            spacing=0,

            controls=[

                ft.Text("Ações Rápidas", color=T.TEXT_PRIMARY, size=15, weight=ft.FontWeight.BOLD),

                ft.Container(height=14),

                ft.ResponsiveRow(

                    spacing=10,

                    run_spacing=10,

                    controls=[

                        ft.Container(

                            col={"xs": 12, "sm": 4},

                            content=ft.FilledButton(

                                content=ft.Row(

                                    spacing=6,

                                    tight=True,

                                    controls=[

                                        ft.Icon(ft.Icons.ADD_ROUNDED, color=T.ON_PRIMARY, size=18),

                                        ft.Text("Novo Lançamento", color=T.ON_PRIMARY, size=13, weight=ft.FontWeight.W_600),

                                    ],

                                ),

                                on_click=lambda _: abrir_lancamento(page, on_saved=_recarregar_apos_mutacao),

                                expand=True,

                                style=ft.ButtonStyle(

                                    bgcolor=T.PRIMARY,

                                    overlay_color=T.PRIMARY_DARK,

                                    shape=ft.RoundedRectangleBorder(radius=10),

                                    padding=pad(h=20, v=14),

                                ),

                            ),

                        ),

                        ft.Container(

                            col={"xs": 6, "sm": 2},

                            content=T.botao_outline("Contas", icone=ft.Icons.ACCOUNT_BALANCE_ROUNDED, on_click=lambda _: ir_contas(page)),

                        ),

                        ft.Container(

                            col={"xs": 6, "sm": 2},

                            content=T.botao_outline("Cartões", icone=ft.Icons.CREDIT_CARD_ROUNDED, on_click=lambda _: ir_cartoes(page)),

                        ),

                        ft.Container(

                            col={"xs": 6, "sm": 2},

                            content=T.botao_outline("Calendário", icone=ft.Icons.CALENDAR_MONTH_ROUNDED, on_click=lambda _: navegar(page, "/calendario")),

                        ),

                        ft.Container(

                            col={"xs": 6, "sm": 2},

                            content=T.botao_outline("Relatórios", icone=ft.Icons.BAR_CHART_ROUNDED, on_click=lambda _: ir_hub_relatorios(page)),

                        ),

                    ],

                ),

            ],

        ),

    )



    mapa_secoes_widgets = {

        "kpis": bloco_kpis_e_sobra,

        "potes": area_potes,

        "calendario": area_calendario,

        "graficos": bloco_graficos,

        "acoes": acoes_desktop,

    }



    def _montar_secoes_ordenadas():

        ordem = list(storage.obter_ordem_secoes_dashboard(page))

        corpo_secoes_dinamicas.controls = [

            mapa_secoes_widgets[sid]

            for sid in ordem

            if sid in mapa_secoes_widgets

        ]



    _montar_secoes_ordenadas()



    # =========================================================================

    # CORPO PRINCIPAL

    # =========================================================================

    conteudo = ft.Column(

        spacing=0,

        controls=[

            boas_vindas,

            ft.Container(height=14 if mobile else 18),

            corpo_secoes_dinamicas,

            ft.Container(height=28),

        ],

    )



    def _ao_mudar_privacidade_shell(_oculto=None):
        if mobile:
            _renderizar_home_mobile()
        else:
            _renderizar_home_desktop()

    def _on_pull_refresh_dashboard():
        for tipo_cache in ("dashboard", "lancamentos", "contas", "cartoes", "faturas", "potes_resumo", "caixinhas"):
            try:
                db.invalidar_cache(tipo_cache)
            except Exception:
                pass
        _recarregar_apos_mutacao()

    v = criar_shell(

        page,

        rota_ativa=ROTA_DASHBOARD,

        conteudo=home_mobile_wrapper if mobile else home_desktop_wrapper,

        on_mes_ano_change=on_mes_ano,

        on_periodo_change=on_periodo,

        on_lancamento_saved=_recarregar_apos_mutacao,

        on_perfil_change=on_perfil_change,

        on_privacy_change=_ao_mudar_privacidade_shell,

        on_refresh=_on_pull_refresh_dashboard,

    )

    v._dembase_refresh = lambda: carregar(inicial=False, force_refresh=False)
    v._dembase_request_tracker = request_tracker

    # Carrega dados iniciais APÓS construir o shell (sessão/perfil/período já hidratados).
    # Em cache hit, hidrata instantaneamente sem skeleton; em cache miss, renderiza skeletons e dispara carga.
    carregar(inicial=True)

    return v

