"""
=============================================================================
DemBase v3 — views/widgets/trabalho_calendario.py  (Flet 1.0.1)
Calendário Exclusivo do Trabalhador:
- Grade mensal completa (DOM a SÁB) com semântica visual:
  * Verde (T.RECEITA): dia com lucro líquido positivo
  * Vermelho (T.DESPESA): dia com prejuízo líquido negativo
  * Neutro (T.SURFACE_ALT): dia de folga / sem movimento
  * Badge ⏳: dia com repasse pendente a receber
- Clique em qualquer dia exibe resumo detalhado com ganhos por app/fonte,
  despesas da categoria âncora, métricas extras (KM, horas, corridas, R$/KM,
  R$/hora) e atalhos para fechar/editar dia ou confirmar repasse em 1 clique.
=============================================================================
"""
from __future__ import annotations

import calendar
import math
from datetime import date
from typing import Any, Callable, Optional

import flet as ft

from core import theme as T
from core.theme import pad, borda, botao_primario, botao_outline, abrir_dialogo, fechar_dialogo
from core import theme_tokens as TT
from core.constants import formatar_moeda, formatar_data_br, MESES_NOMES
from core.responsive import is_mobile
from core.trabalho import formatar_titulo_perfil_trabalho


_DIAS_SEMANA = ["DOM", "SEG", "TER", "QUA", "QUI", "SEX", "SÁB"]


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def _moeda_curta(valor: float) -> str:
    v = _safe_float(valor, 0.0)
    sinal = "-" if v < -0.005 else ""
    av = abs(v)
    if av >= 1000:
        txt = f"{av / 1000:.1f}k".replace(".0k", "k").replace(".", ",")
        return f"{sinal}R${txt}"
    return f"{sinal}R${int(round(av))}"


def _normalizar_mapa_dias(dias_dados: list[dict] | dict | None) -> dict[str, dict]:
    mapa: dict[str, dict] = {}
    if isinstance(dias_dados, dict):
        for k, v in dias_dados.items():
            if isinstance(v, dict):
                mapa[str(k)[:10]] = v
        return mapa
    if isinstance(dias_dados, list):
        for item in dias_dados:
            if not isinstance(item, dict):
                continue
            dt = str(item.get("data") or item.get("data_trabalho") or "")[:10]
            if dt:
                mapa[dt] = item
    return mapa


def _extrair_valores_dia(info: dict | None) -> dict:
    if not isinstance(info, dict):
        return {
            "bruto": 0.0,
            "recebido": 0.0,
            "pendente": 0.0,
            "despesas": 0.0,
            "lucro": 0.0,
            "km_rodados": 0.0,
            "horas_trabalhadas": 0.0,
            "qtd_corridas": 0,
            "combustivel_litros": 0.0,
            "observacao": "",
            "fontes": [],
            "despesas_lista": [],
            "repasses_pendentes": [],
            "tem_movimento": False,
        }

    bruto = _safe_float(
        info.get("receita_bruta")
        if info.get("receita_bruta") is not None
        else info.get("faturamento_bruto")
        if info.get("faturamento_bruto") is not None
        else info.get("bruto", info.get("receitas", 0.0))
    )
    recebido = _safe_float(
        info.get("receita_recebida")
        if info.get("receita_recebida") is not None
        else info.get("recebido")
        if info.get("recebido") is not None
        else info.get("receitas_pagas", bruto)
    )
    pendente = _safe_float(
        info.get("receita_pendente")
        if info.get("receita_pendente") is not None
        else info.get("a_receber")
        if info.get("a_receber") is not None
        else info.get("a_receber_pendente", info.get("pendente", info.get("receitas_pendentes", 0.0)))
    )
    if bruto <= 0.005 and (recebido > 0 or pendente > 0):
        bruto = recebido + pendente

    despesas = _safe_float(
        info.get("despesas_operacionais")
        if info.get("despesas_operacionais") is not None
        else info.get("despesas", 0.0)
    )
    lucro = _safe_float(
        info.get("lucro_liquido")
        if info.get("lucro_liquido") is not None
        else info.get("lucro", bruto - despesas)
    )

    km = max(0.0, _safe_float(info.get("km_rodados")))
    horas = max(0.0, _safe_float(info.get("horas_trabalhadas")))
    corridas = max(0, int(_safe_float(info.get("qtd_corridas"))))
    litros = max(0.0, _safe_float(info.get("combustivel_litros")))
    obs = str(info.get("observacao") or "").strip()

    fontes = info.get("por_fonte") or info.get("fontes") or info.get("ganhos_por_fonte") or []
    despesas_lista = info.get("despesas_itens") or info.get("despesas_lista") or info.get("despesas_detalhe") or []
    repasses = info.get("repasses_pendentes") or []

    # Deriva fontes, despesas_lista e repasses_pendentes de `lancamentos` (payload real da RPC SQL)
    lancs = info.get("lancamentos")
    if isinstance(lancs, list) and lancs:
        if not fontes:
            fontes = [
                {
                    "lancamento_id": l.get("id") or l.get("lancamento_id"),
                    "fonte_nome": l.get("fonte_nome") or l.get("descricao") or "Geral",
                    "valor": float(l.get("valor") or 0.0),
                    "status": l.get("status") or "Pago",
                }
                for l in lancs
                if isinstance(l, dict) and str(l.get("tipo") or "").strip().lower() == "receita"
            ]
        if not despesas_lista:
            despesas_lista = [
                {
                    "id": l.get("id") or l.get("lancamento_id"),
                    "descricao": l.get("descricao") or l.get("subcategoria_nome") or "Despesa operacional",
                    "subcategoria_nome": l.get("subcategoria_nome") or "",
                    "valor": float(l.get("valor") or 0.0),
                }
                for l in lancs
                if isinstance(l, dict) and str(l.get("tipo") or "").strip().lower() == "despesa"
            ]
        if not repasses:
            repasses = [
                {
                    "id": l.get("id") or l.get("lancamento_id"),
                    "descricao": l.get("fonte_nome") or l.get("descricao") or "Repasse pendente",
                    "valor": float(l.get("valor") or 0.0),
                    "data_prevista": l.get("data_repasse_prevista") or l.get("data") or "",
                }
                for l in lancs
                if isinstance(l, dict)
                and str(l.get("tipo") or "").strip().lower() == "receita"
                and str(l.get("status") or "").strip().lower() == "pendente"
            ]

    tem_mov = (
        abs(bruto) > 0.005
        or abs(despesas) > 0.005
        or pendente > 0.005
        or km > 0
        or horas > 0
        or corridas > 0
        or bool(fontes)
        or bool(despesas_lista)
    )

    return {
        "bruto": bruto,
        "recebido": recebido,
        "pendente": pendente,
        "despesas": despesas,
        "lucro": lucro,
        "km_rodados": km,
        "horas_trabalhadas": horas,
        "qtd_corridas": corridas,
        "combustivel_litros": litros,
        "observacao": obs,
        "fontes": fontes if isinstance(fontes, list) else [],
        "despesas_lista": despesas_lista if isinstance(despesas_lista, list) else [],
        "repasses_pendentes": repasses if isinstance(repasses, list) else [],
        "tem_movimento": tem_mov,
    }


def construir_calendario_trabalho(
    page: ft.Page,
    perfil_trabalho: dict,
    dias_dados: list[dict] | dict | None,
    ano: int,
    mes: int,
    on_mudar_mes: Optional[Callable[[int, int], None]] = None,
    on_fechar_dia: Optional[Callable[[str], None]] = None,
    on_confirmar_repasse: Optional[Callable[[str], None]] = None,
    repasses_pendentes: list[dict] | None = None,
) -> ft.Control:
    """
    Constrói o Calendário Exclusivo do Trabalhador no mesmo padrão visual/UX
    do Calendário Financeiro Principal, com grade mensal interativa, painel
    resumo inline e modal de Relatório Detalhado ao clicar em qualquer dia.
    """
    mobile = is_mobile(page)
    hoje_d = date.today()
    try:
        ano = int(ano)
    except (TypeError, ValueError):
        ano = hoje_d.year
    if ano < 1900 or ano > 2200:
        ano = hoje_d.year
    try:
        mes = int(mes)
    except (TypeError, ValueError):
        mes = hoje_d.month
    if mes < 1 or mes > 12:
        mes = hoje_d.month
    mapa_dias = _normalizar_mapa_dias(dias_dados)

    # Indexa repasses previstos por data de recebimento para exibir no relatório do dia
    mapa_repasses_previstos: dict[str, list[dict]] = {}
    for rep in (repasses_pendentes or []):
        if not isinstance(rep, dict):
            continue
        dt_prev = str(rep.get("data_repasse_prevista") or rep.get("data") or "")[:10]
        if dt_prev:
            mapa_repasses_previstos.setdefault(dt_prev, []).append(rep)

    # Totais do mês para o cabeçalho (padrão Calendário Financeiro do Dashboard)
    tot_bruto_mes = 0.0
    tot_desp_mes = 0.0
    tot_lucro_mes = 0.0
    dias_trab_mes = 0
    prefixo_mes = f"{ano:04d}-{mes:02d}-"
    for dt_k, raw_d in mapa_dias.items():
        if not dt_k.startswith(prefixo_mes):
            continue
        inf_m = _extrair_valores_dia(raw_d)
        if inf_m["tem_movimento"]:
            dias_trab_mes += 1
            tot_bruto_mes += inf_m["bruto"]
            tot_desp_mes += inf_m["despesas"]
            tot_lucro_mes += inf_m["lucro"]

    # Dia inicial selecionado: hoje (se no mesmo mês) ou último dia com movimento ou dia 1
    dia_sel_inicial = hoje_d.isoformat() if (hoje_d.year == ano and hoje_d.month == mes) else None
    if dia_sel_inicial is None:
        datas_mes = sorted(
            dt for dt in mapa_dias.keys()
            if dt.startswith(f"{ano:04d}-{mes:02d}-")
        )
        dia_sel_inicial = datas_mes[-1] if datas_mes else date(ano, mes, 1).isoformat()

    estado_sel = {"data_iso": dia_sel_inicial}

    detalhe_container = ft.Container()
    grade_container = ft.Container()

    def _pill_resumo(label: str, valor_txt: str, cor: str) -> ft.Control:
        cor_norm = TT.adaptar_cor(cor)
        bg, txt = TT.estilo_badge_adaptativo(cor_norm)
        return ft.Container(
            padding=pad(h=10, v=6),
            border_radius=10,
            bgcolor=bg,
            border=borda(1, T.cor_com_opacidade(cor_norm, 0.25)),
            content=ft.Column(
                spacing=1,
                tight=True,
                controls=[
                    ft.Text(label, size=10.5, color=T.TEXT_MUTED, weight=ft.FontWeight.W_500),
                    ft.Text(valor_txt, size=13, color=txt, weight=ft.FontWeight.W_700),
                ],
            ),
        )

    def _construir_controles_detalhe_dia(
        dt_iso: str,
        incluir_cabecalho: bool = True,
        ao_confirmar_rep: Optional[Callable[[str], None]] = None,
    ) -> list[ft.Control]:
        info = _extrair_valores_dia(mapa_dias.get(dt_iso))
        dt_br = formatar_data_br(dt_iso)
        cb_confirmar = ao_confirmar_rep if ao_confirmar_rep is not None else on_confirmar_repasse

        cor_lucro = T.RECEITA if info["lucro"] >= 0 else T.DESPESA
        status_dia = (
            "Dia de Folga / Sem registros"
            if not info["tem_movimento"]
            else ("Lucro no dia" if info["lucro"] >= 0 else "Prejuízo no dia")
        )

        controles_detalhe: list[ft.Control] = []
        if incluir_cabecalho:
            controles_detalhe.extend([
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                    controls=[
                        ft.Column(
                            spacing=2,
                            tight=True,
                            controls=[
                                ft.Text(
                                    f"Relatório de {dt_br}",
                                    size=15,
                                    weight=ft.FontWeight.W_700,
                                    color=T.TEXT_PRIMARY,
                                ),
                                ft.Text(
                                    status_dia,
                                    size=12,
                                    color=T.TEXT_MUTED if not info["tem_movimento"] else cor_lucro,
                                    weight=ft.FontWeight.W_600 if info["tem_movimento"] else ft.FontWeight.W_400,
                                ),
                            ],
                        ),
                        botao_primario(
                            "Lançar / Editar Turno",
                            icone=ft.Icons.EDIT_CALENDAR_ROUNDED,
                            on_click=(lambda _, d=dt_iso: on_fechar_dia(d)) if callable(on_fechar_dia) else None,
                        ),
                    ],
                ),
                ft.Divider(height=1, color=T.BORDER),
            ])

        if not info["tem_movimento"]:
            controles_detalhe.append(
                ft.Container(
                    padding=pad(h=14, v=14),
                    border_radius=12,
                    bgcolor=T.SURFACE_ALT,
                    border=borda(1, T.BORDER),
                    content=ft.Row(
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.WEEKEND_ROUNDED, size=20, color=T.TEXT_MUTED),
                            ft.Text(
                                "Nenhum ganho ou despesa operacional registrado nesta data. Clique em 'Fechar / Editar Dia' para lançar.",
                                size=12.5,
                                color=T.TEXT_MUTED,
                                expand=True,
                            ),
                        ],
                    ),
                )
            )
        else:
            # KPIs do dia
            pills_dia: list[ft.Control] = [
                _pill_resumo("Faturamento Bruto", formatar_moeda(info["bruto"]), T.RECEITA),
                _pill_resumo("Despesas Âncora", formatar_moeda(info["despesas"]), T.DESPESA),
                _pill_resumo("Lucro Real", formatar_moeda(info["lucro"]), cor_lucro),
            ]
            if info["pendente"] > 0.005:
                pills_dia.append(
                    _pill_resumo("⏳ A Receber", formatar_moeda(info["pendente"]), T.WARNING)
                )
            controles_detalhe.append(
                ft.Row(controls=pills_dia, wrap=True, spacing=8, run_spacing=8)
            )

            # Métricas extras do dia (se houver dados)
            extras_chips: list[ft.Control] = []
            if info["km_rodados"] > 0:
                r_km_liq = info["lucro"] / info["km_rodados"]
                extras_chips.append(
                    _pill_resumo(
                        "KM Rodados",
                        f"{info['km_rodados']:.1f} km ({formatar_moeda(r_km_liq)}/km)".replace(".", ","),
                        "#38BDF8",
                    )
                )
            if info["horas_trabalhadas"] > 0:
                r_hora = info["lucro"] / info["horas_trabalhadas"]
                extras_chips.append(
                    _pill_resumo(
                        "Horas Trabalhadas",
                        f"{info['horas_trabalhadas']:.1f}h ({formatar_moeda(r_hora)}/h)".replace(".", ","),
                        "#A78BFA",
                    )
                )
            if info["qtd_corridas"] > 0:
                ticket = info["bruto"] / info["qtd_corridas"] if info["bruto"] > 0 else 0.0
                extras_chips.append(
                    _pill_resumo(
                        "Corridas / Serviços",
                        f"{info['qtd_corridas']} (Ticket {formatar_moeda(ticket)})",
                        "#2DD4BF",
                    )
                )
            if info["combustivel_litros"] > 0 and info["km_rodados"] > 0:
                kml = info["km_rodados"] / info["combustivel_litros"]
                extras_chips.append(
                    _pill_resumo(
                        "Consumo",
                        f"{kml:.1f} km/L".replace(".", ","),
                        "#FB923C",
                    )
                )
            if extras_chips:
                controles_detalhe.append(
                    ft.Column(
                        spacing=6,
                        tight=True,
                        controls=[
                            ft.Text(
                                "Métricas Extras do Dia",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=T.TEXT_MUTED,
                            ),
                            ft.Row(controls=extras_chips, wrap=True, spacing=8, run_spacing=8),
                        ],
                    )
                )

            # Ganhos por App / Fonte
            if info["fontes"]:
                linhas_fontes: list[ft.Control] = []
                for f_item in info["fontes"]:
                    if not isinstance(f_item, dict):
                        continue
                    f_nome = str(f_item.get("fonte_nome") or f_item.get("nome") or "Geral")
                    f_val = float(f_item.get("valor", f_item.get("total", 0)) or 0)
                    f_st = str(f_item.get("status") or "Pago")
                    eh_pend = f_st.lower() == "pendente"
                    f_id = str(f_item.get("lancamento_id") or f_item.get("id") or "")
                    bg_st, fg_st = TT.estilo_badge_adaptativo(T.WARNING if eh_pend else T.RECEITA)
                    acoes_f: list[ft.Control] = [
                        ft.Container(
                            padding=pad(h=6, v=2),
                            border_radius=999,
                            bgcolor=bg_st,
                            content=ft.Text(
                                "Pendente" if eh_pend else "Pago",
                                size=10,
                                weight=ft.FontWeight.W_700,
                                color=fg_st,
                            ),
                        ),
                        ft.Text(
                            formatar_moeda(f_val),
                            size=13,
                            weight=ft.FontWeight.W_700,
                            color=T.WARNING if eh_pend else T.RECEITA,
                        ),
                    ]
                    if eh_pend and f_id and callable(cb_confirmar):
                        acoes_f.append(
                            ft.TextButton(
                                content="Confirmar",
                                icon=ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                                on_click=lambda _, lid=f_id: cb_confirmar(lid),
                            )
                        )
                    linhas_fontes.append(
                        ft.Container(
                            padding=pad(h=10, v=7),
                            border_radius=10,
                            bgcolor=T.SURFACE_ALT,
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Row(
                                        spacing=6,
                                        controls=[
                                            ft.Text("⏳" if eh_pend else "💵", size=13),
                                            ft.Text(
                                                f_nome,
                                                size=12.5,
                                                weight=ft.FontWeight.W_600,
                                                color=T.TEXT_PRIMARY,
                                            ),
                                        ],
                                    ),
                                    ft.Row(spacing=6, tight=True, controls=acoes_f),
                                ],
                            ),
                        )
                    )
                if linhas_fontes:
                    controles_detalhe.append(
                        ft.Column(
                            spacing=6,
                            tight=True,
                            controls=[
                                ft.Text(
                                    "Ganhos por App / Fonte",
                                    size=12,
                                    weight=ft.FontWeight.W_600,
                                    color=T.TEXT_MUTED,
                                ),
                                *linhas_fontes,
                            ],
                        )
                    )

            # Despesas da categoria âncora no dia
            if info["despesas_lista"]:
                linhas_desp: list[ft.Control] = []
                for d_item in info["despesas_lista"]:
                    if not isinstance(d_item, dict):
                        continue
                    d_desc = str(
                        d_item.get("descricao")
                        or d_item.get("subcategoria_nome")
                        or "Despesa operacional"
                    )
                    d_sub = str(d_item.get("subcategoria_nome") or "")
                    d_val = float(d_item.get("valor", 0) or 0)
                    linhas_desp.append(
                        ft.Container(
                            padding=pad(h=10, v=7),
                            border_radius=10,
                            bgcolor=T.SURFACE_ALT,
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Column(
                                        spacing=1,
                                        tight=True,
                                        expand=True,
                                        controls=[
                                            ft.Text(
                                                d_desc,
                                                size=12.5,
                                                weight=ft.FontWeight.W_600,
                                                color=T.TEXT_PRIMARY,
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                            *(
                                                [ft.Text(d_sub, size=11, color=T.TEXT_MUTED)]
                                                if d_sub and d_sub != d_desc
                                                else []
                                            ),
                                        ],
                                    ),
                                    ft.Text(
                                        f"- {formatar_moeda(d_val)}",
                                        size=13,
                                        weight=ft.FontWeight.W_700,
                                        color=T.DESPESA,
                                    ),
                                ],
                            ),
                        )
                    )
                if linhas_desp:
                    controles_detalhe.append(
                        ft.Column(
                            spacing=6,
                            tight=True,
                            controls=[
                                ft.Text(
                                    "Despesas da Categoria Âncora",
                                    size=12,
                                    weight=ft.FontWeight.W_600,
                                    color=T.TEXT_MUTED,
                                ),
                                *linhas_desp,
                            ],
                        )
                    )

            # Repasses pendentes do dia (trabalhados na data ou previstos para cair nesta data)
            repasses_dia_todos: list[dict] = list(info["repasses_pendentes"])
            ids_vistos = {str(r.get("id") or r.get("lancamento_id") or "") for r in repasses_dia_todos if isinstance(r, dict)}
            for rp_prev in mapa_repasses_previstos.get(dt_iso, []):
                rid_p = str(rp_prev.get("id") or rp_prev.get("lancamento_id") or "")
                if not rid_p or rid_p not in ids_vistos:
                    repasses_dia_todos.append(rp_prev)
                    if rid_p:
                        ids_vistos.add(rid_p)

            if repasses_dia_todos:
                linhas_rep: list[ft.Control] = []
                for r_item in repasses_dia_todos:
                    if not isinstance(r_item, dict):
                        continue
                    r_id = str(r_item.get("id") or r_item.get("lancamento_id") or "")
                    r_desc = str(r_item.get("descricao") or r_item.get("fonte_nome") or "Repasse pendente")
                    r_val = float(r_item.get("valor", 0) or 0)
                    r_dt_prev = str(r_item.get("data_repasse_prevista") or r_item.get("data") or r_item.get("data_prevista") or "")[:10]
                    bg_w, bd_w, txt_w = TT.estilo_banner_adaptativo(T.WARNING)
                    linhas_rep.append(
                        ft.Container(
                            padding=pad(h=10, v=8),
                            border_radius=10,
                            bgcolor=bg_w,
                            border=borda(1, bd_w),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                wrap=True,
                                spacing=8,
                                controls=[
                                    ft.Column(
                                        spacing=1,
                                        tight=True,
                                        controls=[
                                            ft.Text(
                                                f"⏳ {r_desc}",
                                                size=12.5,
                                                weight=ft.FontWeight.W_700,
                                                color=txt_w,
                                            ),
                                            ft.Text(
                                                f"{formatar_moeda(r_val)}"
                                                + (f" · Previsão {formatar_data_br(r_dt_prev)}" if r_dt_prev else ""),
                                                size=11.5,
                                                color=T.TEXT_PRIMARY,
                                            ),
                                        ],
                                    ),
                                    *(
                                        [
                                            botao_outline(
                                                "Confirmar Recebimento",
                                                icone=ft.Icons.CHECK_ROUNDED,
                                                cor=T.RECEITA,
                                                on_click=lambda _, lid=r_id: cb_confirmar(lid),
                                            )
                                        ]
                                        if r_id and callable(cb_confirmar)
                                        else []
                                    ),
                                ],
                            ),
                        )
                    )
                if linhas_rep:
                    controles_detalhe.append(
                        ft.Column(
                            spacing=6,
                            tight=True,
                            controls=[
                                ft.Text(
                                    "Repasses Previstos / Pendentes",
                                    size=12,
                                    weight=ft.FontWeight.W_600,
                                    color=T.TEXT_MUTED,
                                ),
                                *linhas_rep,
                            ],
                        )
                    )

            if info["observacao"]:
                controles_detalhe.append(
                    ft.Container(
                        padding=pad(h=10, v=8),
                        border_radius=10,
                        bgcolor=T.SURFACE_ALT,
                        content=ft.Text(
                            f"📝 {info['observacao']}",
                            size=12,
                            color=T.TEXT_MUTED,
                            italic=True,
                        ),
                    )
                )

        # Se dia de folga mas houver repasse previsto caindo naquela data, exibe-o também
        if not info["tem_movimento"] and mapa_repasses_previstos.get(dt_iso):
            bg_w, bd_w, txt_w = TT.estilo_banner_adaptativo(T.WARNING)
            for r_item in mapa_repasses_previstos[dt_iso]:
                r_id = str(r_item.get("id") or r_item.get("lancamento_id") or "")
                r_desc = str(r_item.get("fonte_nome") or r_item.get("descricao") or "Repasse previsto")
                r_val = float(r_item.get("valor", 0) or 0)
                controles_detalhe.append(
                    ft.Container(
                        padding=pad(h=10, v=8),
                        border_radius=10,
                        bgcolor=bg_w,
                        border=borda(1, bd_w),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            wrap=True,
                            spacing=8,
                            controls=[
                                ft.Text(
                                    f"⏳ Repasse previsto: {r_desc} · {formatar_moeda(r_val)}",
                                    size=12,
                                    weight=ft.FontWeight.W_700,
                                    color=txt_w,
                                ),
                                *(
                                    [
                                        botao_outline(
                                            "Confirmar Recebimento",
                                            icone=ft.Icons.CHECK_ROUNDED,
                                            cor=T.RECEITA,
                                            on_click=lambda _, lid=r_id: cb_confirmar(lid),
                                        )
                                    ]
                                    if r_id and callable(cb_confirmar)
                                    else []
                                ),
                            ],
                        ),
                    )
                )

        return controles_detalhe

    def _renderizar_detalhe() -> None:
        dt_iso = estado_sel["data_iso"]
        controles_detalhe = _construir_controles_detalhe_dia(dt_iso, incluir_cabecalho=True)
        detalhe_container.content = ft.Container(
            padding=pad(all_=16),
            bgcolor=T.SURFACE,
            border_radius=16,
            border=borda(1, T.BORDER),
            content=ft.Column(spacing=10, tight=True, controls=controles_detalhe),
        )

    def _abrir_modal_relatorio_dia(dt_iso: str) -> None:
        info = _extrair_valores_dia(mapa_dias.get(dt_iso))
        dt_br = formatar_data_br(dt_iso)
        cor_lucro = T.RECEITA if info["lucro"] >= 0 else T.DESPESA
        cor_perfil = TT.cor_trabalho_adaptativa(
            (perfil_trabalho or {}).get("tipo"),
            (perfil_trabalho or {}).get("cor"),
        )
        titulo_perfil = formatar_titulo_perfil_trabalho(
            (perfil_trabalho or {}).get("nome"),
            (perfil_trabalho or {}).get("membro_nome"),
        )
        status_txt = (
            "Dia de Folga"
            if not info["tem_movimento"]
            else ("Lucro no dia" if info["lucro"] >= 0 else "Prejuízo no dia")
        )
        bg_st, fg_st = TT.estilo_badge_adaptativo(T.TEXT_MUTED if not info["tem_movimento"] else cor_lucro)

        dialog_ref: list[ft.AlertDialog | None] = [None]

        def _fechar_e_confirmar(lid: str):
            if dialog_ref[0] is not None:
                fechar_dialogo(page, dialog_ref[0])
            if callable(on_confirmar_repasse):
                on_confirmar_repasse(lid)

        def _fechar_e_lancar(_):
            if dialog_ref[0] is not None:
                fechar_dialogo(page, dialog_ref[0])
            if callable(on_fechar_dia):
                on_fechar_dia(dt_iso)

        corpo_modal = _construir_controles_detalhe_dia(
            dt_iso,
            incluir_cabecalho=False,
            ao_confirmar_rep=_fechar_e_confirmar,
        )

        dlg = ft.AlertDialog(
            title=ft.Row(
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=36,
                        height=36,
                        border_radius=10,
                        bgcolor=TT.estilo_badge_adaptativo(cor_perfil)[0],
                        alignment=ft.Alignment(0, 0),
                        content=TT.criar_icone_perfil_trabalho(
                            icone_salvo=(perfil_trabalho or {}).get("icone"),
                            tipo=(perfil_trabalho or {}).get("tipo"),
                            nome=titulo_perfil,
                            cor=cor_perfil,
                            size=18,
                        ),
                    ),
                    ft.Column(
                        spacing=2,
                        tight=True,
                        expand=True,
                        controls=[
                            ft.Row(
                                spacing=8,
                                wrap=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        f"Relatório · {dt_br}",
                                        size=15.5,
                                        weight=ft.FontWeight.BOLD,
                                        color=T.TEXT_PRIMARY,
                                    ),
                                    ft.Container(
                                        padding=pad(h=7, v=2),
                                        border_radius=999,
                                        bgcolor=bg_st,
                                        content=ft.Text(status_txt, size=10.5, weight=ft.FontWeight.W_700, color=fg_st),
                                    ),
                                ],
                            ),
                            ft.Text(titulo_perfil, size=11.5, color=T.TEXT_MUTED),
                        ],
                    ),
                ],
            ),
            content=ft.Container(
                width=520 if not mobile else 340,
                content=ft.Column(
                    tight=True,
                    spacing=10,
                    scroll=ft.ScrollMode.AUTO,
                    controls=corpo_modal,
                ),
            ),
            actions=[
                ft.TextButton("Fechar", on_click=lambda _: fechar_dialogo(page, dlg)),
                *(
                    [
                        botao_primario(
                            "Lançar / Editar Turno",
                            icone=ft.Icons.EDIT_CALENDAR_ROUNDED,
                            on_click=_fechar_e_lancar,
                        )
                    ]
                    if callable(on_fechar_dia)
                    else []
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        dialog_ref[0] = dlg
        abrir_dialogo(page, dlg)

    def _selecionar_dia(dt_iso: str, abrir_modal: bool = True) -> None:
        estado_sel["data_iso"] = dt_iso
        _renderizar_grade()
        _renderizar_detalhe()
        try:
            page.update()
        except Exception:
            pass
        if abrir_modal:
            try:
                _abrir_modal_relatorio_dia(dt_iso)
            except Exception:
                pass

    def _renderizar_grade() -> None:
        cal = calendar.Calendar(firstweekday=6)  # Domingo primeiro
        semanas = cal.monthdatescalendar(ano, mes)

        # Cabeçalho dos dias da semana
        row_cab = ft.Row(
            spacing=4 if mobile else 6,
            controls=[
                ft.Container(
                    expand=True,
                    alignment=ft.Alignment(0, 0),
                    padding=pad(v=4),
                    content=ft.Text(
                        d_lbl,
                        size=10.5 if mobile else 11.5,
                        weight=ft.FontWeight.W_700,
                        color=T.TEXT_MUTED,
                    ),
                )
                for d_lbl in _DIAS_SEMANA
            ],
        )

        linhas_sem: list[ft.Control] = [row_cab]
        for semana in semanas:
            celulas: list[ft.Control] = []
            for dt in semana:
                dt_iso = dt.isoformat()
                no_mes = dt.month == mes
                eh_hoje = dt == hoje_d
                selecionado = dt_iso == estado_sel["data_iso"]
                info = _extrair_valores_dia(mapa_dias.get(dt_iso)) if no_mes else None

                if not no_mes:
                    celulas.append(
                        ft.Container(
                            expand=True,
                            height=58 if mobile else 72,
                            border_radius=10,
                            bgcolor=T.cor_com_opacidade(T.SURFACE_ALT, 0.33),
                            padding=pad(all_=4),
                            content=ft.Text(
                                str(dt.day),
                                size=10.5,
                                color=T.cor_com_opacidade(T.TEXT_MUTED, 0.40),
                            ),
                        )
                    )
                    continue

                # Semântica visual do dia
                if info and info["tem_movimento"]:
                    if info["lucro"] >= 0:
                        cor_sem = T.RECEITA
                        bg_cel = T.cor_com_opacidade(T.RECEITA, 0.13) if T.IS_DARK else T.cor_com_opacidade(T.RECEITA, 0.09)
                        bd_cel = T.cor_com_opacidade(T.RECEITA, 0.40)
                    else:
                        cor_sem = T.DESPESA
                        bg_cel = T.cor_com_opacidade(T.DESPESA, 0.13) if T.IS_DARK else T.cor_com_opacidade(T.DESPESA, 0.09)
                        bd_cel = T.cor_com_opacidade(T.DESPESA, 0.40)
                else:
                    cor_sem = T.TEXT_MUTED
                    bg_cel = T.SURFACE_ALT
                    bd_cel = T.BORDER

                if selecionado:
                    bd_cel = T.PRIMARY
                    larg_borda = 2
                elif eh_hoje:
                    bd_cel = T.INFO
                    larg_borda = 1.6
                else:
                    larg_borda = 1

                topo_cel = ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            str(dt.day),
                            size=11 if mobile else 12,
                            weight=ft.FontWeight.W_700 if (eh_hoje or selecionado) else ft.FontWeight.W_600,
                            color=T.PRIMARY if selecionado else (T.INFO if eh_hoje else T.TEXT_PRIMARY),
                        ),
                        *(
                            [ft.Text("⏳", size=10 if mobile else 11, tooltip="Repasse pendente")]
                            if (info and info["pendente"] > 0.005)
                            else []
                        ),
                    ],
                )

                corpo_cel: list[ft.Control] = [topo_cel]
                if info and info["tem_movimento"]:
                    corpo_cel.append(
                        ft.Text(
                            _moeda_curta(info["lucro"]),
                            size=10 if mobile else 11.5,
                            weight=ft.FontWeight.W_700,
                            color=cor_sem,
                            no_wrap=True,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        )
                    )
                    if not mobile and info["despesas"] > 0.005:
                        corpo_cel.append(
                            ft.Text(
                                f"-{_moeda_curta(info['despesas'])}",
                                size=9.5,
                                color=T.TEXT_MUTED,
                                no_wrap=True,
                            )
                        )
                else:
                    corpo_cel.append(
                        ft.Text(
                            "Folga" if not mobile else "–",
                            size=9.5,
                            color=T.cor_com_opacidade(T.TEXT_MUTED, 0.60),
                        )
                    )

                celulas.append(
                    ft.Container(
                        expand=True,
                        height=58 if mobile else 74,
                        border_radius=10,
                        bgcolor=bg_cel,
                        border=borda(larg_borda, bd_cel),
                        padding=pad(h=5 if mobile else 7, v=4 if mobile else 6),
                        ink=True,
                        on_click=lambda _, d=dt_iso: _selecionar_dia(d),
                        content=ft.Column(
                            spacing=2,
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=corpo_cel,
                        ),
                    )
                )
            linhas_sem.append(ft.Row(spacing=4 if mobile else 6, controls=celulas))

        grade_container.content = ft.Column(spacing=4 if mobile else 6, controls=linhas_sem)

    def _ir_mes(delta: int) -> None:
        m = mes + delta
        a = ano
        if m < 1:
            m = 12
            a -= 1
        elif m > 12:
            m = 1
            a += 1
        if callable(on_mudar_mes):
            on_mudar_mes(a, m)

    def _ir_hoje(_) -> None:
        if callable(on_mudar_mes):
            on_mudar_mes(hoje_d.year, hoje_d.month)

    nome_mes = MESES_NOMES[max(0, min(11, mes - 1))]

    # Legenda compacta
    def _item_legenda(cor: str, texto: str, icone_txt: str = "") -> ft.Control:
        if icone_txt:
            marcador = ft.Text(icone_txt, size=11)
        else:
            marcador = ft.Container(width=10, height=10, border_radius=3, bgcolor=cor)
        return ft.Row(
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[marcador, ft.Text(texto, size=11, color=T.TEXT_MUTED)],
        )

    nav_mes = ft.Row(
        spacing=4,
        tight=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.IconButton(
                icon=ft.Icons.CHEVRON_LEFT_ROUNDED,
                icon_color=T.TEXT_PRIMARY,
                icon_size=18,
                tooltip="Mês anterior",
                on_click=lambda _: _ir_mes(-1),
            ),
            ft.TextButton(
                content="Hoje",
                on_click=_ir_hoje,
            ),
            ft.IconButton(
                icon=ft.Icons.CHEVRON_RIGHT_ROUNDED,
                icon_color=T.TEXT_PRIMARY,
                icon_size=18,
                tooltip="Próximo mês",
                on_click=lambda _: _ir_mes(1),
            ),
        ],
    )
    bloco_titulo_cal = ft.Row(
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Container(
                padding=pad(all_=8),
                border_radius=10,
                bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.12),
                content=ft.Icon(ft.Icons.CALENDAR_MONTH_ROUNDED, color=T.PRIMARY, size=18),
            ),
            ft.Column(
                spacing=1,
                tight=True,
                controls=[
                    ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(
                                "Calendário do Trabalhador",
                                size=15 if mobile else 16,
                                weight=ft.FontWeight.BOLD,
                                color=T.TEXT_PRIMARY,
                            ),
                            ft.Container(
                                padding=pad(h=8, v=2),
                                border_radius=8,
                                bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.09),
                                content=ft.Text(
                                    f"{nome_mes} {ano}",
                                    size=11,
                                    weight=ft.FontWeight.BOLD,
                                    color=T.PRIMARY,
                                ),
                            ),
                        ],
                    ),
                    ft.Text(
                        f"Lucro: {formatar_moeda(tot_lucro_mes)} · Entradas: {formatar_moeda(tot_bruto_mes)} · Despesas: {formatar_moeda(tot_desp_mes)} ({dias_trab_mes} dias)",
                        size=11.5,
                        color=T.TEXT_MUTED,
                    ),
                ],
            ),
        ],
    )
    itens_legenda = [
        _item_legenda(T.RECEITA, "Lucro"),
        _item_legenda(T.DESPESA, "Prejuízo"),
        _item_legenda(T.SURFACE_ALT, "Folga"),
        _item_legenda(T.WARNING, "Repasse Pendente", icone_txt="⏳"),
    ]
    topo_empilhado = mobile or (getattr(page, "width", None) or 1280) < 960
    barra_topo = (
        ft.Column(
            spacing=8,
            tight=True,
            controls=[
                bloco_titulo_cal,
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=8,
                    run_spacing=6,
                    controls=[nav_mes, *itens_legenda],
                ),
            ],
        )
        if topo_empilhado
        else ft.Column(
            spacing=8,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[bloco_titulo_cal, nav_mes],
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Text(
                            "Clique em qualquer dia para abrir o relatório detalhado do turno",
                            size=11.5,
                            color=T.TEXT_MUTED,
                        ),
                        ft.Row(spacing=12, tight=True, controls=itens_legenda),
                    ],
                ),
            ],
        )
    )

    _renderizar_grade()
    _renderizar_detalhe()

    return ft.Column(
        spacing=14,
        controls=[
            ft.Container(
                padding=pad(all_=14 if mobile else 18),
                bgcolor=T.SURFACE,
                border_radius=16,
                border=borda(1, T.BORDER),
                content=ft.Column(
                    spacing=12,
                    controls=[
                        barra_topo,
                        grade_container,
                    ],
                ),
            ),
            detalhe_container,
        ],
    )
