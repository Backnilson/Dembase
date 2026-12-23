"""
=============================================================================
DemBase v3 — views/trabalho_view.py  (Flet 1.0.1)
Painel do Trabalhador (/trabalho/:perfil_trabalho_id):
- Envolto por criar_shell(...) herdando período global e seletor no topo.
- Presets rápidos de período (Hoje, Semana, Mês, 2 Meses, Personalizado)
  sincronizados com o período global.
- Aba Visão Geral: Faturamento Bruto (Recebido vs A Receber Pendente),
  Despesas Operacionais, Lucro Real (+/-), métricas dos campos extras ativos
  (R$/KM bruto/líquido, R$/hora, R$/min, Ticket Médio, metas, manutenção/KM,
  KM/L), Repasses Pendentes com confirmação em 1 clique, breakdown por
  App/Fonte e por Subcategoria/Despesa.
- Aba Calendário do Trabalhador (trabalho_calendario.py): grade mensal
  verde/vermelho/neutro + badge ⏳ + resumo detalhado do dia.
=============================================================================
"""
from __future__ import annotations

import calendar
import math
from datetime import date, timedelta
from typing import Any

import flet as ft

from core import theme as T
from core.theme import (
    pad,
    borda,
    botao_primario,
    botao_outline,
    mostrar_feedback,
)
from core import security as _sec
from core import theme_tokens as TT
from core.constants import formatar_moeda, formatar_data_br
from core.router import navegar as navegar_rota
from core.responsive import is_mobile
from core.periodo import (
    obter_estado_periodo_atual,
    atualizar_datas_periodo_global,
)
from core.trabalho import CAMPOS_EXTRAS_PADRAO, formatar_titulo_perfil_trabalho
from views.shell_view import criar_shell, sincronizar_shell_periodo
from views.widgets.custom_date_picker import abrir_modal_periodo_mobills
from views.widgets.trabalho_calendario import construir_calendario_trabalho
from views.widgets.fechamento_dia_sheet import abrir_fechamento_dia_sheet
from views.widgets.perfil_trabalho_modal import abrir_modal_perfil_trabalho
import services.trabalho_service as trabalho_svc


_CAMPOS_TOGGLE_RAPIDO: list[tuple[str, str, str]] = [
    ("km_rodados", "KM Rodados", "Exibe R$/KM bruto e líquido"),
    ("horas_trabalhadas", "Horas Trabalhadas", "Exibe R$/hora e R$/minuto"),
    ("qtd_corridas", "Qtd. Corridas / Serviços", "Exibe Ticket Médio"),
    ("consumo_kml", "Consumo KM/L", "Eficiência de combustível"),
    ("meta_diaria", "Meta Diária", "Barra de progresso diária"),
    ("meta_semanal", "Meta Semanal", "Barra de progresso semanal"),
    ("manutencao_km", "Manutenção por KM", "Reserva estimada de manutenção"),
    ("aluguel_veiculo", "Aluguel do Veículo", "Custo fixo proporcional"),
]


def _safe_float(val: Any, default: float = 0.0) -> float:
    """Converte valor arbitrário para float finito, protegendo contra None/NaN/inf."""
    if val is None:
        return default
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def _opt_float(val: Any) -> float | None:
    """Converte valor opcional para float finito ou None."""
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _clamp_progress(val: Any) -> float:
    """Garante valor finito no intervalo [0.0, 1.0] para ft.ProgressBar."""
    f = _safe_float(val, 0.0)
    if f < 0.0:
        return 0.0
    if f > 1.0:
        return 1.0
    return f


def _normalizar_metricas_extras(
    extras_raw: dict | None,
    kpis: dict,
    historico: dict | None = None,
) -> dict[str, Any]:
    """
    Normaliza `metricas_extras` aceitando tanto chaves planas quanto a estrutura
    aninhada retornada por `core.trabalho.calcular_metricas_trabalho`.
    """
    ex = extras_raw if isinstance(extras_raw, dict) else {}
    hist = historico if isinstance(historico, dict) else {}

    km_blk = ex.get("km_rodados") if isinstance(ex.get("km_rodados"), dict) else {}
    hr_blk = ex.get("horas_trabalhadas") if isinstance(ex.get("horas_trabalhadas"), dict) else {}
    cr_blk = ex.get("qtd_corridas") if isinstance(ex.get("qtd_corridas"), dict) else {}
    md_blk = ex.get("meta_diaria") if isinstance(ex.get("meta_diaria"), dict) else {}
    ms_blk = ex.get("meta_semanal") if isinstance(ex.get("meta_semanal"), dict) else {}
    al_blk = ex.get("aluguel_veiculo") if isinstance(ex.get("aluguel_veiculo"), dict) else {}
    mn_blk = ex.get("manutencao_km") if isinstance(ex.get("manutencao_km"), dict) else {}
    km_l_blk = ex.get("consumo_kml") if isinstance(ex.get("consumo_kml"), dict) else {}

    rec_bruta = _safe_float(kpis.get("receita_bruta", 0.0))
    dias_trab = max(1, int(_safe_float(kpis.get("dias_trabalhados", 1), 1.0)))

    meta_d_val = _safe_float(md_blk.get("meta_diaria_valor", md_blk.get("meta", 0.0)))
    meta_s_val = _safe_float(ms_blk.get("meta_semanal_valor", ms_blk.get("meta", 0.0)))

    return {
        "km_rodados_total": _safe_float(km_blk.get("km_rodados", ex.get("km_rodados_total", hist.get("km_rodados", 0.0)))),
        "r_por_km_bruto": km_blk.get("r_por_km_bruto", ex.get("r_por_km_bruto")),
        "r_por_km_liquido": km_blk.get("r_por_km_liquido", ex.get("r_por_km_liquido")),
        "horas_trabalhadas_total": _safe_float(hr_blk.get("horas_trabalhadas", ex.get("horas_trabalhadas_total", hist.get("horas_trabalhadas", 0.0)))),
        "r_por_hora": hr_blk.get("r_por_hora", hr_blk.get("r_por_hora_liquido", ex.get("r_por_hora"))),
        "r_por_minuto": hr_blk.get("r_por_minuto", hr_blk.get("r_por_minuto_liquido", ex.get("r_por_minuto"))),
        "qtd_corridas_total": int(_safe_float(cr_blk.get("qtd_corridas", ex.get("qtd_corridas_total", hist.get("qtd_corridas", 0))))),
        "ticket_medio": cr_blk.get("ticket_medio", ex.get("ticket_medio")),
        "reserva_manutencao_km": mn_blk.get("reserva_manutencao_km", ex.get("reserva_manutencao_km")),
        "alerta_manutencao": bool(mn_blk.get("alerta_manutencao", ex.get("alerta_manutencao", False))),
        "consumo_kml": km_l_blk.get("consumo_kml", ex.get("consumo_kml") if not isinstance(ex.get("consumo_kml"), dict) else None),
        "aluguel_rateado": al_blk.get("rateado_periodo", ex.get("aluguel_rateado")),
        "lucro_apos_aluguel": al_blk.get("lucro_apos_aluguel", ex.get("lucro_apos_aluguel")),
        "meta_diaria": {
            "meta": meta_d_val,
            "realizado_medio": _safe_float(md_blk.get("realizado_medio", round(rec_bruta / dias_trab, 2))),
            "progresso_pct": _safe_float(md_blk.get("progresso_pct", 0.0)),
        } if meta_d_val > 0 else None,
        "meta_semanal": {
            "meta": meta_s_val,
            "realizado": _safe_float(ms_blk.get("realizado", rec_bruta)),
            "progresso_pct": _safe_float(ms_blk.get("progresso_pct", 0.0)),
        } if meta_s_val > 0 else None,
    }


def _normalizar_painel(raw: dict | None, perfil_fallback: dict | None) -> dict[str, Any]:
    """Normaliza resposta da RPC ou fallback local em um contrato uniforme."""
    dados = raw if isinstance(raw, dict) else {}
    perfil = dados.get("perfil") if isinstance(dados.get("perfil"), dict) else (perfil_fallback or {})
    kpis_raw = dados.get("kpis") if isinstance(dados.get("kpis"), dict) else dados

    receita_bruta = _safe_float(
        kpis_raw.get("receita_bruta", kpis_raw.get("faturamento_bruto", 0.0))
    )
    receita_recebida = _safe_float(
        kpis_raw.get("receita_recebida", kpis_raw.get("recebido", 0.0))
    )
    receita_pendente = _safe_float(
        kpis_raw.get("receita_pendente", kpis_raw.get("a_receber_pendente", kpis_raw.get("pendente", 0.0)))
    )
    if receita_bruta <= 0.005 and (receita_recebida > 0 or receita_pendente > 0):
        receita_bruta = receita_recebida + receita_pendente

    despesas = _safe_float(
        kpis_raw.get("despesas_operacionais", kpis_raw.get("despesas", 0.0))
    )
    lucro = _safe_float(
        kpis_raw.get("lucro_liquido")
        if kpis_raw.get("lucro_liquido") is not None
        else kpis_raw.get("lucro", receita_bruta - despesas)
    )
    margem = _safe_float(
        kpis_raw.get("margem_liquida_pct")
        if kpis_raw.get("margem_liquida_pct") is not None
        else ((lucro / receita_bruta * 100.0) if receita_bruta > 0.005 else 0.0)
    )
    dias_trab = max(0, int(_safe_float(kpis_raw.get("dias_trabalhados", 0))))

    kpis_norm = {
        "receita_bruta": receita_bruta,
        "receita_recebida": receita_recebida,
        "receita_pendente": receita_pendente,
        "despesas_operacionais": despesas,
        "lucro_liquido": lucro,
        "margem_liquida_pct": margem,
        "dias_trabalhados": dias_trab,
    }

    extras_raw = dados.get("metricas_extras") if isinstance(dados.get("metricas_extras"), dict) else {}
    historico_raw = dados.get("historico_extras") if isinstance(dados.get("historico_extras"), dict) else {}
    extras = _normalizar_metricas_extras(extras_raw, kpis_norm, historico_raw)
    modulos_ativos = dados.get("modulos_ativos") if isinstance(dados.get("modulos_ativos"), dict) else {}
    por_fonte_raw = dados.get("por_fonte") if isinstance(dados.get("por_fonte"), list) else []
    por_sub = dados.get("por_subcategoria") if isinstance(dados.get("por_subcategoria"), list) else []
    repasses = dados.get("repasses_pendentes") if isinstance(dados.get("repasses_pendentes"), list) else []
    serie_raw = dados.get("serie_diaria")
    if not isinstance(serie_raw, list) or not serie_raw:
        serie_raw = dados.get("dias")
    serie = serie_raw if isinstance(serie_raw, list) else []

    # Normaliza por_fonte aceitando tanto `total` (RPC SQL) quanto `receita_bruta` / `valor`
    por_fonte: list[dict[str, Any]] = []
    for item in por_fonte_raw:
        if not isinstance(item, dict):
            continue
        val_f = _safe_float(
            item.get("total")
            if item.get("total") is not None
            else item.get("receita_bruta")
            if item.get("receita_bruta") is not None
            else item.get("valor", 0.0)
        )
        norm_item = dict(item)
        norm_item["nome"] = str(item.get("nome") or item.get("fonte_nome") or "Geral / Sem fonte")
        norm_item["total"] = round(val_f, 2)
        norm_item["receita_bruta"] = round(val_f, 2)
        por_fonte.append(norm_item)

    # Fallback defensivo: se a RPC/mock retornar receita_bruta > 0 mas por_fonte vazio,
    # deriva o breakdown a partir da mesma série diária do período
    if not por_fonte and receita_bruta > 0.005 and serie:
        acum_f: dict[str, dict[str, Any]] = {}
        for d_item in serie:
            if not isinstance(d_item, dict):
                continue
            for lanc in (d_item.get("lancamentos") or []):
                if not isinstance(lanc, dict):
                    continue
                if str(lanc.get("tipo") or "").strip().lower() != "receita":
                    continue
                fn = str(lanc.get("fonte_nome") or lanc.get("descricao") or "Geral / Sem fonte").strip()
                fv = _safe_float(lanc.get("valor", 0.0))
                if fv <= 0.005:
                    continue
                bucket = acum_f.setdefault(fn, {"nome": fn, "total": 0.0, "receita_bruta": 0.0, "cor": lanc.get("fonte_cor") or T.RECEITA})
                bucket["total"] = round(bucket["total"] + fv, 2)
                bucket["receita_bruta"] = bucket["total"]
        por_fonte = sorted(acum_f.values(), key=lambda x: x["total"], reverse=True)

    return {
        "perfil": perfil,
        "kpis": kpis_norm,
        "metricas_extras": extras,
        "modulos_ativos": modulos_ativos,
        "por_fonte": por_fonte,
        "por_subcategoria": por_sub,
        "repasses_pendentes": repasses,
        "serie_diaria": serie,
    }


def _cor_tipo(tipo: str | None) -> tuple[str, str, str]:
    t = str(tipo or "").strip().lower()
    if t == "servicos":
        return TT.adaptar_cor("#C084FC"), "💼", "Renda Extra / Serviços"
    return TT.adaptar_cor("#38BDF8"), "🏍️", "Veículo / App"


def criar_trabalho_view(page: ft.Page, perfil_trabalho_id: str) -> ft.View:
    """
    Constrói a View completa do Painel do Trabalhador (/trabalho/:perfil_trabalho_id).
    """
    mobile = is_mobile(page)
    hoje_d = date.today()
    estado_p = obter_estado_periodo_atual(page)

    _df_init = estado_p.get("data_fim") if isinstance(estado_p, dict) else None
    _cal_ano_init = _df_init.year if isinstance(_df_init, date) and 1900 <= _df_init.year <= 2200 else hoje_d.year
    _cal_mes_init = _df_init.month if isinstance(_df_init, date) and 1 <= _df_init.month <= 12 else hoje_d.month

    estado = {
        "preset_ativo": "mes",
        "cal_ano": _cal_ano_init,
        "cal_mes": _cal_mes_init,
        "perfil": None,
        "painel": None,
        "painel_calendario": None,
    }

    conteudo_principal = ft.Column(spacing=16)

    def _carregar_dados_perfil() -> dict | None:
        try:
            perfis = trabalho_svc.listar_perfis_trabalho(apenas_ativos=False) or []
            for p in perfis:
                if str(p.get("id") or "") == str(perfil_trabalho_id):
                    return p
        except Exception:
            pass
        return None

    def _carregar_painel_periodo() -> dict:
        ep = obter_estado_periodo_atual(page)
        di = ep["data_inicio"].isoformat()
        df = ep["data_fim"].isoformat()
        try:
            raw = trabalho_svc.obter_painel_trabalho_periodo(perfil_trabalho_id, di, df)
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar painel. Tente novamente."), "erro")
            raw = None
        return _normalizar_painel(raw, estado["perfil"])

    def _carregar_painel_mes_calendario(ano: int, mes: int) -> dict:
        ult = calendar.monthrange(ano, mes)[1]
        di = date(ano, mes, 1).isoformat()
        df = date(ano, mes, ult).isoformat()
        try:
            raw = trabalho_svc.obter_painel_trabalho_periodo(perfil_trabalho_id, di, df)
        except Exception:
            raw = None
        return _normalizar_painel(raw, estado["perfil"])

    def _aplicar_preset(preset_id: str) -> None:
        estado["preset_ativo"] = preset_id
        if preset_id == "hoje":
            atualizar_datas_periodo_global(page, hoje_d, hoje_d)
        elif preset_id == "semana":
            ini = hoje_d - timedelta(days=hoje_d.weekday())
            fim = ini + timedelta(days=6)
            atualizar_datas_periodo_global(page, ini, fim)
        elif preset_id == "mes":
            ult = calendar.monthrange(hoje_d.year, hoje_d.month)[1]
            atualizar_datas_periodo_global(page, date(hoje_d.year, hoje_d.month, 1), date(hoje_d.year, hoje_d.month, ult))
        elif preset_id == "2meses":
            m_ant = hoje_d.month - 1
            a_ant = hoje_d.year
            if m_ant < 1:
                m_ant = 12
                a_ant -= 1
            ult = calendar.monthrange(hoje_d.year, hoje_d.month)[1]
            atualizar_datas_periodo_global(page, date(a_ant, m_ant, 1), date(hoje_d.year, hoje_d.month, ult))
        elif preset_id == "personalizado":
            def _ao_escolher_periodo(novo_estado: dict):
                sincronizar_shell_periodo(page)
                _recarregar_tudo()

            abrir_modal_periodo_mobills(page, on_apply=_ao_escolher_periodo)
            return

        sincronizar_shell_periodo(page)
        ep = obter_estado_periodo_atual(page)
        estado["cal_ano"] = ep["data_fim"].year
        estado["cal_mes"] = ep["data_fim"].month
        _recarregar_tudo()

    def _confirmar_repasse(lancamento_id: str) -> None:
        if not lancamento_id:
            return
        try:
            trabalho_svc.confirmar_repasse_trabalho(lancamento_id)
            mostrar_feedback(page, "Recebimento confirmado e creditado no saldo!", "sucesso")
            _recarregar_tudo()
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao confirmar repasse. Tente novamente."), "erro")

    def _abrir_fechamento(data_iso: str | None = None) -> None:
        perfil = estado["perfil"] or {}
        if not perfil.get("id"):
            mostrar_feedback(page, "Perfil de Trabalho não encontrado.", "erro")
            return
        abrir_fechamento_dia_sheet(
            page,
            perfil_trabalho=perfil,
            data_inicial=data_iso,
            on_salvo=lambda _: _recarregar_tudo(),
        )

    def _abrir_config_perfil(_) -> None:
        perfil = estado["perfil"]
        if not perfil:
            return
        abrir_modal_perfil_trabalho(
            page,
            perfil_existente=perfil,
            on_salvo=lambda res: _pos_editar_perfil(res),
        )

    def _pos_editar_perfil(res: dict | None) -> None:
        if res is None:
            # Perfil foi desativado — volta para o Dashboard
            try:
                from core.router import navegar
                navegar(page, "/dashboard")
            except Exception:
                pass
            return
        _recarregar_tudo()

    def _abrir_modal_campos_extras(_) -> None:
        perfil = estado["perfil"] or {}
        pid = str(perfil.get("id") or "")
        if not pid:
            return
        cfg_atual = dict(CAMPOS_EXTRAS_PADRAO)
        if isinstance(perfil.get("campos_extras_config"), dict):
            cfg_atual.update(perfil["campos_extras_config"])

        switches_ui: list[ft.Control] = []

        def _mudar_flag(ch: str, val: bool) -> None:
            cfg_atual[ch] = bool(val)
            try:
                trabalho_svc.salvar_campos_extras_perfil(pid, dict(cfg_atual))
                perfil["campos_extras_config"] = dict(cfg_atual)
                _recarregar_tudo()
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar preferência. Tente novamente."), "erro")

        for ch, lbl, sub in _CAMPOS_TOGGLE_RAPIDO:
            switches_ui.append(
                ft.Container(
                    padding=pad(h=10, v=7),
                    border_radius=10,
                    bgcolor=T.SURFACE_ALT,
                    border=borda(1, T.BORDER),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Column(
                                spacing=1,
                                tight=True,
                                expand=True,
                                controls=[
                                    ft.Text(lbl, size=13, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY),
                                    ft.Text(sub, size=11, color=T.TEXT_MUTED),
                                ],
                            ),
                            ft.Switch(
                                value=bool(cfg_atual.get(ch, False)),
                                active_color=T.PRIMARY,
                                on_change=lambda e, c=ch: _mudar_flag(c, bool(e.control.value)),
                            ),
                        ],
                    ),
                )
            )

        def _fechar_dlg(_=None):
            try:
                page.pop_dialog()
            except Exception:
                pass
            page.update()

        dlg = ft.AlertDialog(
            modal=False,
            bgcolor=T.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=16),
            title=ft.Text("⚡ Campos Extras Modulares", size=16, weight=ft.FontWeight.W_700, color=T.TEXT_PRIMARY),
            content=ft.Container(
                width=460,
                height=420,
                content=ft.Column(
                    spacing=8,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        ft.Text(
                            "Ligue ou desligue qualquer módulo a qualquer momento. Desativar nunca apaga seus dados históricos.",
                            size=12,
                            color=T.TEXT_MUTED,
                        ),
                        *switches_ui,
                    ],
                ),
            ),
            actions=[botao_primario("Concluir", on_click=_fechar_dlg)],
        )
        page.show_dialog(dlg)

    def _card_kpi(titulo: str, valor_txt: str, cor: str, sub_ctrl: ft.Control | None = None, icone=None) -> ft.Control:
        bg_ic, txt_ic = TT.estilo_badge_adaptativo(cor)
        topo = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=6,
            controls=[
                ft.Text(
                    titulo,
                    size=12,
                    color=T.TEXT_MUTED,
                    weight=ft.FontWeight.W_600,
                    expand=True,
                    max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                *(
                    [
                        ft.Container(
                            width=30,
                            height=30,
                            border_radius=8,
                            bgcolor=bg_ic,
                            alignment=ft.Alignment(0, 0),
                            content=ft.Icon(icone, size=16, color=txt_ic),
                        )
                    ]
                    if icone
                    else []
                ),
            ],
        )
        ctrls: list[ft.Control] = [
            topo,
            ft.Text(
                valor_txt,
                size=20 if not mobile else 18,
                weight=ft.FontWeight.W_800,
                color=cor,
            ),
        ]
        if sub_ctrl is not None:
            ctrls.append(sub_ctrl)
        return ft.Container(
            expand=True,
            padding=pad(all_=14),
            bgcolor=T.SURFACE,
            border_radius=14,
            border=borda(1, T.BORDER),
            content=ft.Column(spacing=6, tight=True, controls=ctrls),
        )

    def _construir_barra_proporcional(
        titulo: str,
        itens: list[dict],
        chave_nome: str,
        chave_val: str,
        cor_padrao: str,
        vazio_msg: str,
        expand: bool = False,
    ) -> ft.Control:
        linhas: list[ft.Control] = [
            ft.Text(titulo, size=14, weight=ft.FontWeight.W_700, color=T.TEXT_PRIMARY)
        ]
        total_soma = sum(_safe_float(i.get(chave_val, 0)) for i in itens if isinstance(i, dict))
        if not itens or total_soma <= 0.005:
            linhas.append(
                ft.Text(vazio_msg, size=12, color=T.TEXT_MUTED, italic=True)
            )
        else:
            for item in itens:
                if not isinstance(item, dict):
                    continue
                nome = str(item.get(chave_nome) or "Geral")
                val = _safe_float(item.get(chave_val, 0))
                if val <= 0.005:
                    continue
                pct = _clamp_progress(val / total_soma) if total_soma > 0 else 0.0
                cor_it = TT.adaptar_cor(item.get("cor") or cor_padrao)
                linhas.append(
                    ft.Column(
                        spacing=4,
                        tight=True,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        nome,
                                        size=12.5,
                                        weight=ft.FontWeight.W_600,
                                        color=T.TEXT_PRIMARY,
                                        expand=True,
                                        max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    ft.Text(
                                        f"{formatar_moeda(val)} ({pct * 100:.0f}%)",
                                        size=12.5,
                                        weight=ft.FontWeight.W_700,
                                        color=cor_it,
                                    ),
                                ],
                            ),
                            ft.ProgressBar(
                                value=pct,
                                color=cor_it,
                                bgcolor=T.SURFACE_ALT,
                                bar_height=7,
                                border_radius=999,
                            ),
                        ],
                    )
                )
        return ft.Container(
            expand=expand,
            padding=pad(all_=16),
            bgcolor=T.SURFACE,
            border_radius=16,
            border=borda(1, T.BORDER),
            content=ft.Column(spacing=10, tight=True, controls=linhas),
        )

    def _fmt_val(v: float) -> str:
        from core import storage as _st
        return "R$ •••••" if _st.obter_modo_privacidade(page) else formatar_moeda(v)

    def _construir_visao_geral(painel: dict) -> ft.Control:
        k = painel["kpis"]
        extras = painel["metricas_extras"] or {}
        perfil = painel["perfil"] or {}
        cfg_extras = dict(CAMPOS_EXTRAS_PADRAO)
        if isinstance(perfil.get("campos_extras_config"), dict):
            cfg_extras.update(perfil["campos_extras_config"])

        cor_lucro = T.RECEITA if k["lucro_liquido"] >= 0 else T.DESPESA

        # Sub-badges de Recebido vs Pendente no card Faturamento Bruto
        bg_rec, txt_rec = TT.estilo_badge_adaptativo(T.RECEITA)
        sub_bruto_ctrls: list[ft.Control] = [
            ft.Container(
                padding=pad(h=7, v=2),
                border_radius=999,
                bgcolor=bg_rec,
                content=ft.Text(
                    f"Recebido {_fmt_val(k['receita_recebida'])}",
                    size=10.5,
                    weight=ft.FontWeight.W_600,
                    color=txt_rec,
                ),
            )
        ]
        if k["receita_pendente"] > 0.005:
            bg_p, txt_p = TT.estilo_badge_adaptativo(T.WARNING)
            sub_bruto_ctrls.append(
                ft.Container(
                    padding=pad(h=7, v=2),
                    border_radius=999,
                    bgcolor=bg_p,
                    content=ft.Text(
                        f"⏳ A receber {_fmt_val(k['receita_pendente'])}",
                        size=10.5,
                        weight=ft.FontWeight.W_600,
                        color=txt_p,
                    ),
                )
            )

        media_dia = (
            k["lucro_liquido"] / k["dias_trabalhados"]
            if k["dias_trabalhados"] > 0
            else 0.0
        )

        kpi_cards = [
            _card_kpi(
                "Faturamento Bruto",
                _fmt_val(k["receita_bruta"]),
                T.RECEITA,
                sub_ctrl=ft.Row(controls=sub_bruto_ctrls, wrap=True, spacing=6, run_spacing=4),
                icone=ft.Icons.TRENDING_UP_ROUNDED,
            ),
            _card_kpi(
                "Despesas Operacionais",
                _fmt_val(k["despesas_operacionais"]),
                T.DESPESA,
                sub_ctrl=ft.Text("Categoria âncora no período", size=11, color=T.TEXT_MUTED),
                icone=ft.Icons.TRENDING_DOWN_ROUNDED,
            ),
            _card_kpi(
                "Lucro Real",
                _fmt_val(k["lucro_liquido"]),
                cor_lucro,
                sub_ctrl=ft.Text(
                    f"Margem líquida: {k['margem_liquida_pct']:.1f}%".replace(".", ","),
                    size=11.5,
                    weight=ft.FontWeight.W_600,
                    color=cor_lucro,
                ),
                icone=ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED,
            ),
            _card_kpi(
                "Dias Trabalhados",
                str(k["dias_trabalhados"]),
                T.INFO,
                sub_ctrl=ft.Text(
                    f"Média {_fmt_val(media_dia)}/dia",
                    size=11.5,
                    color=T.TEXT_MUTED,
                ),
                icone=ft.Icons.CALENDAR_TODAY_ROUNDED,
            ),
        ]

        if mobile:
            grid_kpis = ft.Column(
                spacing=10,
                controls=[
                    ft.Row(spacing=10, controls=kpi_cards[:2]),
                    ft.Row(spacing=10, controls=kpi_cards[2:]),
                ],
            )
        else:
            grid_kpis = ft.Row(spacing=12, controls=kpi_cards)

        secoes: list[ft.Control] = [grid_kpis]

        # --- Progresso de Metas (Diária / Semanal) ---
        metas_ctrls: list[ft.Control] = []
        if cfg_extras.get("meta_diaria") and extras.get("meta_diaria"):
            md = extras["meta_diaria"]
            if isinstance(md, dict) and _safe_float(md.get("meta", 0)) > 0:
                prog_md = _safe_float(md.get("progresso_pct", 0))
                pct_m = _clamp_progress(prog_md / 100.0)
                metas_ctrls.append(
                    ft.Column(
                        spacing=4,
                        tight=True,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text("🎯 Meta Diária (média/dia)", size=12.5, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY),
                                    ft.Text(
                                        f"{formatar_moeda(_safe_float(md.get('realizado_medio', 0)))} / {formatar_moeda(_safe_float(md.get('meta', 0)))} ({max(0.0, prog_md):.0f}%)",
                                        size=12,
                                        weight=ft.FontWeight.W_700,
                                        color=T.RECEITA if pct_m >= 1.0 else T.INFO,
                                    ),
                                ],
                            ),
                            ft.ProgressBar(value=pct_m, color=T.RECEITA if pct_m >= 1.0 else T.INFO, bgcolor=T.SURFACE_ALT, bar_height=8, border_radius=999),
                        ],
                    )
                )
        if cfg_extras.get("meta_semanal") and extras.get("meta_semanal"):
            ms = extras["meta_semanal"]
            if isinstance(ms, dict) and _safe_float(ms.get("meta", 0)) > 0:
                prog_ms = _safe_float(ms.get("progresso_pct", 0))
                pct_ms = _clamp_progress(prog_ms / 100.0)
                metas_ctrls.append(
                    ft.Column(
                        spacing=4,
                        tight=True,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text("🏆 Meta Semanal", size=12.5, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY),
                                    ft.Text(
                                        f"{formatar_moeda(_safe_float(ms.get('realizado', 0)))} / {formatar_moeda(_safe_float(ms.get('meta', 0)))} ({max(0.0, prog_ms):.0f}%)",
                                        size=12,
                                        weight=ft.FontWeight.W_700,
                                        color=T.RECEITA if pct_ms >= 1.0 else T.PRIMARY,
                                    ),
                                ],
                            ),
                            ft.ProgressBar(value=pct_ms, color=T.RECEITA if pct_ms >= 1.0 else T.PRIMARY, bgcolor=T.SURFACE_ALT, bar_height=8, border_radius=999),
                        ],
                    )
                )
        if metas_ctrls:
            secoes.append(
                ft.Container(
                    padding=pad(all_=16),
                    bgcolor=T.SURFACE,
                    border_radius=16,
                    border=borda(1, T.BORDER),
                    content=ft.Column(spacing=10, controls=metas_ctrls),
                )
            )

        # --- Métricas Extras Ativas ---
        chips_extras: list[ft.Control] = []

        def _chip_extra(titulo: str, valor: str, sub: str, cor: str) -> ft.Control:
            cor_norm = TT.adaptar_cor(cor)
            bg_c, txt_c = TT.estilo_badge_adaptativo(cor_norm)
            return ft.Container(
                width=165 if mobile else 190,
                padding=pad(h=12, v=10),
                border_radius=12,
                bgcolor=bg_c,
                border=borda(1, T.cor_com_opacidade(cor_norm, 0.25)),
                content=ft.Column(
                    spacing=2,
                    tight=True,
                    controls=[
                        ft.Text(titulo, size=11, color=T.TEXT_MUTED, weight=ft.FontWeight.W_600),
                        ft.Text(valor, size=15.5, color=txt_c, weight=ft.FontWeight.W_800),
                        ft.Text(sub, size=10.5, color=T.TEXT_MUTED),
                    ],
                ),
            )

        if cfg_extras.get("km_rodados"):
            r_km_b = _opt_float(extras.get("r_por_km_bruto"))
            r_km_l = _opt_float(extras.get("r_por_km_liquido"))
            km_tot = _safe_float(extras.get("km_rodados_total", 0))
            chips_extras.append(
                _chip_extra(
                    "R$ / KM Bruto",
                    formatar_moeda(r_km_b) if r_km_b is not None else "–",
                    f"{km_tot:.1f} km no período".replace(".", ","),
                    "#38BDF8",
                )
            )
            chips_extras.append(
                _chip_extra(
                    "R$ / KM Líquido",
                    formatar_moeda(r_km_l) if r_km_l is not None else "–",
                    "Lucro real por KM",
                    T.RECEITA if (r_km_l is None or r_km_l >= 0) else T.DESPESA,
                )
            )
        if cfg_extras.get("horas_trabalhadas"):
            r_h = _opt_float(extras.get("r_por_hora"))
            r_m = _opt_float(extras.get("r_por_minuto"))
            h_tot = _safe_float(extras.get("horas_trabalhadas_total", 0))
            chips_extras.append(
                _chip_extra(
                    "R$ / Hora",
                    formatar_moeda(r_h) if r_h is not None else "–",
                    f"{h_tot:.1f}h trabalhadas".replace(".", ","),
                    "#A78BFA",
                )
            )
            chips_extras.append(
                _chip_extra(
                    "R$ / Minuto",
                    formatar_moeda(r_m) if r_m is not None else "–",
                    "Rentabilidade por minuto",
                    "#818CF8",
                )
            )
        if cfg_extras.get("qtd_corridas"):
            tk = _opt_float(extras.get("ticket_medio"))
            qc = int(_safe_float(extras.get("qtd_corridas_total", 0)))
            chips_extras.append(
                _chip_extra(
                    "Ticket Médio",
                    formatar_moeda(tk) if tk is not None else "–",
                    f"{qc} corridas / serviços",
                    "#2DD4BF",
                )
            )
        if cfg_extras.get("manutencao_km"):
            res_m = _opt_float(extras.get("reserva_manutencao_km"))
            chips_extras.append(
                _chip_extra(
                    "Manutenção / KM",
                    formatar_moeda(res_m) if res_m is not None else "–",
                    "Reserva estimada no período",
                    "#FBBF24",
                )
            )
        if cfg_extras.get("consumo_kml"):
            kml = _opt_float(extras.get("consumo_kml"))
            chips_extras.append(
                _chip_extra(
                    "Consumo Médio",
                    f"{kml:.1f} km/L".replace(".", ",") if kml is not None else "–",
                    "Eficiência do veículo",
                    "#FB923C",
                )
            )

        secoes.append(
            ft.Container(
                padding=pad(all_=16),
                bgcolor=T.SURFACE,
                border_radius=16,
                border=borda(1, T.BORDER),
                content=ft.Column(
                    spacing=10,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            wrap=True,
                            spacing=8,
                            controls=[
                                ft.Text(
                                    "Métricas Operacionais Ativas",
                                    size=14,
                                    weight=ft.FontWeight.W_700,
                                    color=T.TEXT_PRIMARY,
                                ),
                                ft.TextButton(
                                    content="⚡ Ligar / Desligar Campos",
                                    on_click=_abrir_modal_campos_extras,
                                ),
                            ],
                        ),
                        (
                            ft.Row(controls=chips_extras, wrap=True, spacing=10, run_spacing=10)
                            if chips_extras
                            else ft.Text(
                                "Nenhum campo extra ativo (Modo Preguiça). Clique em 'Ligar / Desligar Campos' para ativar KM, Horas, Ticket Médio ou Metas.",
                                size=12,
                                color=T.TEXT_MUTED,
                                italic=True,
                            )
                        ),
                    ],
                ),
            )
        )

        # --- Repasses Pendentes (1 clique para confirmar) ---
        repasses = painel["repasses_pendentes"] or []
        if repasses:
            bg_w, bd_w, txt_w = TT.estilo_banner_adaptativo(T.WARNING)
            linhas_rep: list[ft.Control] = [
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text("⏳", size=16),
                        ft.Text(
                            f"Repasses Pendentes ({len(repasses)})",
                            size=14,
                            weight=ft.FontWeight.W_700,
                            color=txt_w,
                        ),
                    ],
                )
            ]
            for rep in repasses:
                if not isinstance(rep, dict):
                    continue
                rid = str(rep.get("id") or rep.get("lancamento_id") or "")
                r_nome = str(rep.get("fonte_nome") or rep.get("descricao") or "Repasse")
                r_val = float(rep.get("valor", 0) or 0)
                r_dt_trab = str(rep.get("data_trabalho") or "")[:10]
                r_dt_prev = str(rep.get("data_repasse_prevista") or rep.get("data") or "")[:10]
                sub_r = []
                if r_dt_trab:
                    sub_r.append(f"Trabalhado {formatar_data_br(r_dt_trab)}")
                if r_dt_prev:
                    sub_r.append(f"Previsto {formatar_data_br(r_dt_prev)}")
                linhas_rep.append(
                    ft.Container(
                        padding=pad(h=12, v=9),
                        border_radius=12,
                        bgcolor=T.SURFACE,
                        border=borda(1, T.BORDER),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            wrap=True,
                            spacing=10,
                            controls=[
                                ft.Column(
                                    spacing=2,
                                    tight=True,
                                    controls=[
                                        ft.Text(r_nome, size=13, weight=ft.FontWeight.W_700, color=T.TEXT_PRIMARY),
                                        ft.Text(" · ".join(sub_r), size=11.5, color=T.TEXT_MUTED),
                                    ],
                                ),
                                ft.Row(
                                    spacing=10,
                                    tight=True,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Text(
                                            _fmt_val(r_val),
                                            size=14,
                                            weight=ft.FontWeight.W_800,
                                            color=txt_w,
                                        ),
                                        botao_primario(
                                            "Confirmar Recebimento",
                                            icone=ft.Icons.CHECK_ROUNDED,
                                            on_click=lambda _, lid=rid: _confirmar_repasse(lid),
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    )
                )
            secoes.append(
                ft.Container(
                    padding=pad(all_=16),
                    bgcolor=bg_w,
                    border_radius=16,
                    border=borda(1.2, bd_w),
                    content=ft.Column(spacing=10, controls=linhas_rep),
                )
            )

        # --- Breakdown por App/Fonte e por Subcategoria/Despesa ---
        card_fontes = _construir_barra_proporcional(
            "Ganhos por App / Fonte",
            painel["por_fonte"],
            chave_nome="nome",
            chave_val="total",
            cor_padrao=T.RECEITA,
            vazio_msg="Nenhum ganho registrado neste período.",
            expand=not mobile,
        )
        card_subs = _construir_barra_proporcional(
            "Despesas por Subcategoria",
            painel["por_subcategoria"],
            chave_nome="nome",
            chave_val="total",
            cor_padrao=T.DESPESA,
            vazio_msg="Nenhuma despesa operacional neste período.",
            expand=not mobile,
        )
        if mobile:
            secoes.extend([card_fontes, card_subs])
        else:
            secoes.append(ft.Row(spacing=14, vertical_alignment=ft.CrossAxisAlignment.START, controls=[card_fontes, card_subs]))

        return ft.Column(spacing=14, tight=True, controls=secoes)

    def _renderizar() -> None:
        perfil = estado["perfil"]
        if not perfil:
            conteudo_principal.controls = [
                ft.Container(
                    padding=pad(all_=24),
                    bgcolor=T.SURFACE,
                    border_radius=16,
                    border=borda(1, T.BORDER),
                    content=ft.Column(
                        spacing=12,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.WORK_OFF_OUTLINED, size=42, color=T.TEXT_MUTED),
                            ft.Text("Perfil de Trabalho não encontrado.", size=16, weight=ft.FontWeight.W_700, color=T.TEXT_PRIMARY),
                            botao_outline(
                                "Voltar ao Dashboard",
                                on_click=lambda _: navegar_rota(page, "/dashboard"),
                            ),
                        ],
                    ),
                )
            ]
            return

        cor_t, _emo_t, label_t = _cor_tipo(perfil.get("tipo"))
        cor_perfil = TT.adaptar_cor(perfil.get("cor") or cor_t)
        titulo_perfil = formatar_titulo_perfil_trabalho(perfil.get("nome"), perfil.get("membro_nome"))
        icone_perfil_ctrl = TT.criar_icone_perfil_trabalho(
            icone_salvo=perfil.get("icone"),
            tipo=perfil.get("tipo"),
            nome=titulo_perfil,
            cor=cor_perfil,
            size=22,
        )
        bg_badge, txt_badge = TT.estilo_badge_adaptativo(cor_perfil)

        # Header do Perfil + CTAs
        bloco_identidade = ft.Row(
            spacing=12,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    width=44,
                    height=44,
                    border_radius=12,
                    bgcolor=bg_badge,
                    alignment=ft.Alignment(0, 0),
                    content=icone_perfil_ctrl,
                ),
                ft.Column(
                    spacing=3,
                    tight=True,
                    controls=[
                        ft.Row(
                            spacing=8,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Text(
                                    titulo_perfil,
                                    size=18 if not mobile else 16,
                                    weight=ft.FontWeight.W_800,
                                    color=T.TEXT_PRIMARY,
                                ),
                                ft.Container(
                                    padding=pad(h=8, v=2),
                                    border_radius=999,
                                    bgcolor=bg_badge,
                                    content=ft.Text(label_t, size=11, weight=ft.FontWeight.W_600, color=txt_badge),
                                ),
                            ],
                        ),
                        ft.Text(
                            f"Período: {formatar_data_br(obter_estado_periodo_atual(page)['data_inicio'])} a {formatar_data_br(obter_estado_periodo_atual(page)['data_fim'])}",
                            size=12,
                            color=T.TEXT_MUTED,
                        ),
                    ],
                ),
            ],
        )
        acoes_header = [
            botao_primario(
                "+ Fechar Dia / Lançar",
                icone=ft.Icons.ADD_TASK_ROUNDED,
                on_click=lambda _: _abrir_fechamento(None),
            ),
            botao_outline(
                "Campos Extras",
                icone=ft.Icons.TUNE_ROUNDED,
                on_click=_abrir_modal_campos_extras,
            ),
            botao_outline(
                "Configurar Perfil",
                icone=ft.Icons.SETTINGS_OUTLINED,
                on_click=_abrir_config_perfil,
            ),
        ]
        header_empilhado = mobile or (getattr(page, "width", None) or 1280) < 1050
        header_perfil = ft.Container(
            padding=pad(h=16, v=14),
            bgcolor=T.SURFACE,
            border_radius=16,
            border=borda(1, T.BORDER),
            content=(
                ft.Column(
                    spacing=12,
                    tight=True,
                    controls=[
                        bloco_identidade,
                        ft.Row(spacing=8, run_spacing=8, wrap=True, controls=acoes_header),
                    ],
                )
                if header_empilhado
                else ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=12,
                    controls=[
                        bloco_identidade,
                        ft.Row(spacing=8, tight=True, controls=acoes_header),
                    ],
                )
            ),
        )

        # Barra de Presets Rápidos de Período
        presets_def = [
            ("hoje", "Hoje"),
            ("semana", "Semana"),
            ("mes", "Mês"),
            ("2meses", "2 Meses"),
            ("personalizado", "Personalizado"),
        ]
        chips_presets: list[ft.Control] = []
        for pid_p, lbl_p in presets_def:
            ativo_p = estado["preset_ativo"] == pid_p
            bg_p = TT.estilo_badge_adaptativo(T.PRIMARY)[0] if ativo_p else T.SURFACE
            chips_presets.append(
                ft.Container(
                    padding=pad(h=12, v=6),
                    border_radius=999,
                    bgcolor=bg_p,
                    border=borda(1.5 if ativo_p else 1, T.PRIMARY if ativo_p else T.BORDER),
                    ink=True,
                    on_click=lambda _, p=pid_p: _aplicar_preset(p),
                    content=ft.Text(
                        lbl_p,
                        size=12,
                        weight=ft.FontWeight.W_700 if ativo_p else ft.FontWeight.W_500,
                        color=T.PRIMARY if ativo_p else T.TEXT_PRIMARY,
                    ),
                )
            )
        barra_presets = ft.Row(controls=chips_presets, wrap=True, spacing=8, run_spacing=8)

        # Tela unificada: Visão Geral + Calendário do Trabalhador no mesmo fluxo vertical
        painel_atual = estado["painel"] or _normalizar_painel(None, perfil)
        painel_cal = estado["painel_calendario"] or painel_atual
        bloco_visao_geral = _construir_visao_geral(painel_atual)
        bloco_calendario = construir_calendario_trabalho(
            page=page,
            perfil_trabalho=perfil,
            dias_dados=painel_cal.get("serie_diaria") or [],
            ano=estado["cal_ano"],
            mes=estado["cal_mes"],
            on_mudar_mes=_mudar_mes_calendario,
            on_fechar_dia=lambda dt_iso: _abrir_fechamento(dt_iso),
            on_confirmar_repasse=_confirmar_repasse,
            repasses_pendentes=painel_cal.get("repasses_pendentes") or painel_atual.get("repasses_pendentes") or [],
        )

        conteudo_principal.controls = [
            header_perfil,
            barra_presets,
            bloco_visao_geral,
            bloco_calendario,
        ]

    def _carregar_calendario_sincronizado() -> dict:
        ep = obter_estado_periodo_atual(page)
        ano_c = estado["cal_ano"]
        mes_c = estado["cal_mes"]
        ult_c = calendar.monthrange(ano_c, mes_c)[1]
        if (
            estado["painel"] is not None
            and ep["data_inicio"] == date(ano_c, mes_c, 1)
            and ep["data_fim"] == date(ano_c, mes_c, ult_c)
        ):
            return estado["painel"]
        return _carregar_painel_mes_calendario(ano_c, mes_c)

    def _mudar_mes_calendario(novo_ano: int, novo_mes: int) -> None:
        estado["cal_ano"] = novo_ano
        estado["cal_mes"] = novo_mes
        estado["painel_calendario"] = _carregar_painel_mes_calendario(novo_ano, novo_mes)
        _renderizar()
        try:
            page.update()
        except Exception:
            pass

    def _recarregar_tudo() -> None:
        estado["perfil"] = _carregar_dados_perfil()
        estado["painel"] = _carregar_painel_periodo()
        estado["painel_calendario"] = _carregar_calendario_sincronizado()
        _renderizar()
        try:
            page.update()
        except Exception:
            pass

    def _ao_mudar_periodo_shell(*_args, **_kwargs) -> None:
        ep = obter_estado_periodo_atual(page)
        estado["cal_ano"] = ep["data_fim"].year
        estado["cal_mes"] = ep["data_fim"].month
        _recarregar_tudo()

    # Carregamento inicial
    estado["perfil"] = _carregar_dados_perfil()
    estado["painel"] = _carregar_painel_periodo()
    estado["painel_calendario"] = _carregar_calendario_sincronizado()
    _renderizar()

    titulo_view = formatar_titulo_perfil_trabalho(
        (estado["perfil"] or {}).get("nome"),
        (estado["perfil"] or {}).get("membro_nome"),
    ) if estado["perfil"] else "Painel do Trabalhador"
    view = criar_shell(
        page=page,
        rota_ativa=f"/trabalho/{perfil_trabalho_id}",
        rota_view=f"/trabalho/{perfil_trabalho_id}",
        titulo=titulo_view,
        mostrar_voltar=True,
        conteudo=ft.Container(
            padding=pad(bottom=24 if mobile else 16),
            content=conteudo_principal,
        ),
        on_periodo_change=_ao_mudar_periodo_shell,
        on_lancamento_saved=lambda *_: _recarregar_tudo(),
        on_perfil_change=lambda *_: _recarregar_tudo(),
    )
    view._dembase_refresh = _recarregar_tudo
    return view
