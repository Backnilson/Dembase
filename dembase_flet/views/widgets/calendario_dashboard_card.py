"""
=============================================================================
DemBase v3 — views/widgets/calendario_dashboard_card.py  (Flet 1.0.1)
Card Interativo do Calendário Financeiro (Modo Essencial Desktop & Mobile).
- Cabeçalho compacto: título + pill do mês + seletor segmentado
  [Movimento] | [Com Saldo] | [Mapa de Calor] + link 'Ver completo ›'
- Faixa âmbar enxuta com escudo: Teto Seguro (Pior dia) · Retido
- Pílulas legíveis (entradas, saídas, investimentos, DemBox sem dupla contagem)
- Suporte completo a Dark/Light tokens e privacy_hidden ("R$ ••••")
- Blindagem Anti-Gray-Box Flet 1.0.1
=============================================================================
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
import inspect
import flet as ft

from core.storage import (
    obter_modo_saldo_calendario,
    salvar_modo_saldo_calendario_sync,
)
import services.supabase_client as db

from core import theme as T
from core.theme import pad, borda
from core.theme_tokens import (
    cor_investimento_adaptativa,
    cor_trabalho_adaptativa,
    estilo_badge_adaptativo,
)
from core.potes import eh_lancamento_investimento
from core.constants import formatar_moeda, formatar_data_br, hoje
from core.responsive import is_mobile
from core.router import navegar
from core.nav import ir_cartoes, ir_relatorio_lancamentos
from core.report_context import ReportContext
from views.calendario_view import (
    DIAS_SEMANA_CABECALHO,
    MESES_NOMES,
    formatar_moeda_curta_cal,
    formatar_moeda_heatmap,
    calcular_cor_heatmap_saida,
    calcular_cor_heatmap_entrada,
)
from views.widgets.lancamento_sheet import abrir_lancamento
from views.widgets.calendario_raio_x import (
    calcular_raio_x_dia,
    montar_texto_tooltip_raio_x,
    abrir_modal_raio_x_dia,
    resumir_gastos_dembox_visual,
    construir_pilula_dembox_calendario,
)


def _resolver_tokens_calendario(page: ft.Page | None, tokens: dict | None) -> tuple[dict[str, str], bool]:
    """Resolve tokens semânticos Dark/Light com fallback seguro para core.theme."""
    tk = dict(tokens) if isinstance(tokens, dict) else {}
    if not tk and page is not None:
        try:
            tk = dict(T.obter_tokens_tema(page) or {})
        except Exception:
            tk = {}

    if "is_dark" in tk:
        is_dark = bool(tk["is_dark"])
    elif page is not None and getattr(page, "theme_mode", None) is not None:
        is_dark = getattr(page, "theme_mode", ft.ThemeMode.DARK) != ft.ThemeMode.LIGHT
    else:
        is_dark = bool(getattr(T, "IS_DARK", True))

    defaults = (
        {
            "surface": "#0B0F17",
            "surface_container": "#141B26",
            "surface_container_high": "#1C2534",
            "outline": "#222D3D",
            "outline_variant": "#2E3B4E",
            "on_surface": "#F3F4F6",
            "on_surface_variant": "#9CA3AF",
            "primary": "#10B981",
            "on_primary": "#052E1E",
            "primary_container": "#0E2923",
            "on_primary_container": "#34D399",
            "secondary": "#F59E0B",
            "secondary_container": "#2A1F0D",
            "on_secondary_container": "#FBBF24",
            "error": "#EF4444",
            "error_container": "#2B1418",
            "on_error_container": "#F87171",
            "pot_indigo": "#6366F1",
            "pot_pink": "#EC4899",
        }
        if is_dark
        else {
            "surface": "#F4F6F9",
            "surface_container": "#FFFFFF",
            "surface_container_high": "#F1F5F9",
            "outline": "#E5E7EB",
            "outline_variant": "#CBD5E1",
            "on_surface": "#0F172A",
            "on_surface_variant": "#637289",
            "primary": "#059669",
            "on_primary": "#FFFFFF",
            "primary_container": "#ECFDF5",
            "on_primary_container": "#065F46",
            "secondary": "#D97706",
            "secondary_container": "#FEF3C7",
            "on_secondary_container": "#92400E",
            "error": "#DC2626",
            "error_container": "#FEE2E2",
            "on_error_container": "#991B1B",
            "pot_indigo": "#6366F1",
            "pot_pink": "#DB2777",
        }
    )

    aliases = {
        "surface": ("surface", "BG"),
        "surface_container": ("surface_container", "SURFACE"),
        "surface_container_high": ("surface_container_high", "SURFACE_ALT"),
        "outline": ("outline", "BORDER"),
        "outline_variant": ("outline_variant", "BORDER"),
        "on_surface": ("on_surface", "TEXT_PRIMARY"),
        "on_surface_variant": ("on_surface_variant", "TEXT_MUTED"),
        "primary": ("primary", "PRIMARY"),
        "on_primary": ("on_primary", "ON_PRIMARY"),
        "primary_container": ("primary_container",),
        "on_primary_container": ("on_primary_container",),
        "secondary": ("secondary", "WARNING"),
        "secondary_container": ("secondary_container",),
        "on_secondary_container": ("on_secondary_container",),
        "error": ("error", "DESPESA"),
        "error_container": ("error_container",),
        "on_error_container": ("on_error_container",),
        "pot_indigo": ("pot_indigo",),
        "pot_pink": ("pot_pink",),
    }

    resolved: dict[str, str] = {}
    for key, cand_keys in aliases.items():
        val = None
        for ck in cand_keys:
            if ck in tk and tk[ck]:
                val = str(tk[ck])
                break
        resolved[key] = val or defaults[key]
    return resolved, is_dark


def secao_calendario_dashboard(
    page: ft.Page,
    pacote_cal: dict,
    mes: int,
    ano: int,
    on_refresh=None,
    data_inicio: str | None = None,
    data_fim: str | None = None,
    privacy_hidden: bool = False,
    tokens: dict | None = None,
) -> ft.Container:
    """
    Renderiza o Card do Calendário Financeiro no Dashboard, sincronizado com o
    filtro global de datas [data_inicio, data_fim], Dark/Light tokens e privacidade.
    """
    mobile = is_mobile(page)
    tk, is_dark = _resolver_tokens_calendario(page, tokens)

    def _fmt(v: float, formatter=formatar_moeda) -> str:
        if privacy_hidden:
            return "R$ ••••"
        return formatter(v)

    hoje_d = hoje()
    m = max(1, min(12, int(mes or hoje_d.month)))
    a = int(ano or hoje_d.year)
    ult_m = calendar.monthrange(a, m)[1]
    ini_m_iso = date(a, m, 1).isoformat()
    fim_m_iso = date(a, m, ult_m).isoformat()

    d_ini_ef = str(
        data_inicio
        or (pacote_cal or {}).get("data_inicio")
        or (pacote_cal or {}).get("filtro_inicio")
        or ini_m_iso
    )[:10]
    d_fim_ef = str(
        data_fim
        or (pacote_cal or {}).get("filtro_fim")
        or fim_m_iso
    )[:10]
    eh_parcial = bool((pacote_cal or {}).get("eh_periodo_parcial")) or (
        d_ini_ef != ini_m_iso or d_fim_ef != fim_m_iso
    )
    eh_multi_mes = bool((pacote_cal or {}).get("eh_multi_mes")) or (
        d_ini_ef[:7] != d_fim_ef[:7]
    )

    nome_mes_pill = (
        f"{formatar_data_br(d_ini_ef)[:5]}–{formatar_data_br(d_fim_ef)[:5]}"
        if (eh_parcial or eh_multi_mes)
        else f"{MESES_NOMES[m - 1][:3]} {a}"
    )

    modo_cal = ["completo"]  # "completo" ou "saidas"
    modo_saldo_dash = [obter_modo_saldo_calendario(page)]
    s_contas_dash = float((pacote_cal or {}).get("saldo_contas_consolidado") or 0.0)
    if s_contas_dash == 0.0:
        try:
            s_contas_dash = float(db.obter_saldo_consolidado_contas())
        except Exception:
            s_contas_dash = 0.0
    if pacote_cal and isinstance(pacote_cal, dict):
        try:
            db.recalcular_modo_calendario(pacote_cal, modo_saldo_dash[0], saldo_contas=s_contas_dash)
        except Exception:
            pass

    kpis_m = (pacote_cal or {}).get("kpis") or {}
    dias_lista = (pacote_cal or {}).get("dias") or []
    faturas_lista = (pacote_cal or {}).get("cartoes_faturas") or []

    rec_mes = float(kpis_m.get("receitas_mes", 0) or 0)
    desp_mes = float(kpis_m.get("despesas_mes", 0) or 0)
    maior_saida = float(kpis_m.get("maior_saida_dia", 0) or 0)

    mapa_dias: dict[str, dict] = {}
    maior_entrada = 0.0
    for d_item in dias_lista:
        if not isinstance(d_item, dict):
            continue
        dt_k = str(d_item.get("data") or "")[:10]
        if dt_k:
            mapa_dias[dt_k] = d_item
            if d_item.get("no_mes_atual") or d_item.get("no_periodo_filtro"):
                maior_entrada = max(maior_entrada, float(d_item.get("total_receitas", 0) or 0))

    mapa_vencimentos: dict[str, list[dict]] = {}
    for fat in faturas_lista:
        if not isinstance(fat, dict):
            continue
        dv_str = str(fat.get("data_vencimento") or "")[:10]
        if dv_str:
            mapa_vencimentos.setdefault(dv_str, []).append(fat)

    col_grade_semanas = ft.Column(spacing=4 if mobile else 6, controls=[])
    row_seletor_segmentado = ft.Row(spacing=2, tight=True, controls=[])
    faixa_gargalo_dash = ft.Container()

    def _atualizar_faixa_gargalo():
        prot_fluxo = (pacote_cal or {}).get("protecao_fluxo") or {}
        sobra_proj_d = float(prot_fluxo.get("sobra_projetada", rec_mes - desp_mes) or 0.0)
        teto_seg_d = float(prot_fluxo.get("teto_seguro_gasto", max(0.0, sobra_proj_d)) or 0.0)
        sobra_falsa_d = float(
            prot_fluxo.get("sobra_falsa_travada", max(0.0, sobra_proj_d - teto_seg_d)) or 0.0
        )
        dt_garg_d = prot_fluxo.get("data_gargalo")
        fica_neg_d = bool(prot_fluxo.get("fica_negativo_no_meio", False))

        cor_ic = tk["error"] if fica_neg_d else tk["secondary"]
        bg_banner = (
            tk["error_container"]
            if fica_neg_d
            else (
                T.cor_com_opacidade(tk["secondary_container"], 0.72)
                if is_dark
                else tk["secondary_container"]
            )
        )
        fg_banner = tk["on_error_container"] if fica_neg_d else tk["on_secondary_container"]
        bd_banner = T.cor_com_opacidade(cor_ic, 0.32)

        if dt_garg_d:
            txt_banner = (
                f"Teto Seguro: {_fmt(teto_seg_d)} "
                f"(Pior dia: {formatar_data_br(dt_garg_d)[:5]}) · "
                f"Retido: {_fmt(sobra_falsa_d)}"
            )
        else:
            txt_banner = f"Teto Seguro: {_fmt(teto_seg_d)} · Retido: {_fmt(sobra_falsa_d)}"

        faixa_gargalo_dash.padding = pad(h=12, v=8)
        faixa_gargalo_dash.bgcolor = bg_banner
        faixa_gargalo_dash.border_radius = 12
        faixa_gargalo_dash.border = borda(1, bd_banner)
        faixa_gargalo_dash.content = ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(
                    ft.Icons.WARNING_AMBER_ROUNDED if fica_neg_d else ft.Icons.VERIFIED_USER_OUTLINED,
                    color=cor_ic,
                    size=16,
                ),
                ft.Text(
                    txt_banner,
                    size=12,
                    weight=ft.FontWeight.W_500,
                    color=fg_banner,
                    expand=True,
                    max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ],
        )

    _atualizar_faixa_gargalo()

    def _aplicar_modo_segmentado(modo_id: str):
        """Alterna entre 'movimento', 'com_saldo' e 'heatmap'."""
        mudou_saldo = False
        if modo_id == "heatmap":
            modo_cal[0] = "saidas"
        elif modo_id == "com_saldo":
            modo_cal[0] = "completo"
            if modo_saldo_dash[0] != "com_saldo":
                modo_saldo_dash[0] = "com_saldo"
                mudou_saldo = True
        else:
            modo_cal[0] = "completo"
            if modo_saldo_dash[0] != "isolado":
                modo_saldo_dash[0] = "isolado"
                mudou_saldo = True

        if mudou_saldo:
            salvar_modo_saldo_calendario_sync(page, modo_saldo_dash[0])
            if pacote_cal and isinstance(pacote_cal, dict):
                s_c = float(
                    pacote_cal.get("saldo_contas_consolidado")
                    or s_contas_dash
                    or 0.0
                )
                try:
                    db.recalcular_modo_calendario(pacote_cal, modo_saldo_dash[0], saldo_contas=s_c)
                except Exception:
                    pass
            _atualizar_faixa_gargalo()

        _render_grade()

        for ctrl_upd in (row_seletor_segmentado, faixa_gargalo_dash, col_grade_semanas):
            try:
                ctrl_upd.update()
            except Exception:
                pass
        try:
            page.update()
        except Exception:
            pass

        if mudou_saldo and callable(on_refresh):
            try:
                sig = inspect.signature(on_refresh)
                if len(sig.parameters) > 0:
                    on_refresh(modo_saldo_dash[0])
                else:
                    on_refresh()
            except Exception:
                try:
                    on_refresh()
                except Exception:
                    pass

    def _obter_acum_dash(dt_s: str, dia_info: dict) -> dict:
        acum_map = (pacote_cal or {}).get("acumulados_por_dia") or {}
        if dt_s in acum_map:
            return acum_map[dt_s]
        if isinstance(dia_info.get("acumulado"), dict):
            return dia_info["acumulado"]
        rec_d = float(dia_info.get("total_receitas", 0) or 0)
        desp_cta = float(dia_info.get("despesas_conta", 0) or 0)
        desp_crt = float(dia_info.get("despesas_cartao", 0) or 0)
        desp_tot = float(dia_info.get("total_despesas", 0) or 0)
        return {
            "data_inicio_acum": d_ini_ef,
            "data_ate": dt_s,
            "receitas_acum": rec_d,
            "despesas_conta_acum": desp_cta,
            "despesas_cartao_acum": desp_crt,
            "despesas_total_acum": desp_tot,
            "saldo_acum": rec_d - desp_tot,
        }

    def _tooltip_dia(dia_info: dict, vencs: list[dict]) -> str:
        if privacy_hidden:
            dt_s = str(dia_info.get("data") or "")[:10]
            return f"{formatar_data_br(dt_s)} · Valores ocultos (Privacidade)"
        pct_inv_d = (pacote_cal or {}).get("protecao_fluxo", {}).get("pct_investimento")
        sobra_ref_d = float(
            (pacote_cal or {}).get("protecao_fluxo", {}).get("sobra_projetada", rec_mes - desp_mes) or 0.0
        )
        raio_x = calcular_raio_x_dia(
            dia_info=dia_info,
            vencimentos_dia=vencs,
            data_inicio_filtro=d_ini_ef,
            acumulados_por_dia=(pacote_cal or {}).get("acumulados_por_dia") or {},
            pct_investimento=pct_inv_d,
            sobra_projetada_mes=sobra_ref_d,
        )
        return montar_texto_tooltip_raio_x(raio_x)

    def _abrir_modal_dia_dash(dia_info: dict, vencs: list[dict]):
        acum_map = (pacote_cal or {}).get("acumulados_por_dia") or {}
        dias_cal = (pacote_cal or {}).get("dias") or []
        pct_inv_d = (pacote_cal or {}).get("protecao_fluxo", {}).get("pct_investimento")
        sobra_ref_d = float(
            (pacote_cal or {}).get("protecao_fluxo", {}).get("sobra_projetada", rec_mes - desp_mes) or 0.0
        )

        def _ao_extrato(dt_iso: str):
            try:
                dt_obj = datetime.strptime(dt_iso[:10], "%Y-%m-%d").date()
                ctx_d = ReportContext(data_inicio=dt_obj, data_fim=dt_obj, origem="dashboard")
                ir_relatorio_lancamentos(page, ctx=ctx_d, origem="dashboard")
            except Exception:
                navegar(page, "/calendario")

        abrir_modal_raio_x_dia(
            page=page,
            dia_info=dia_info,
            vencimentos_dia=vencs,
            data_inicio_filtro=d_ini_ef,
            acumulados_por_dia=acum_map,
            dias_calendario=dias_cal,
            mobile=mobile,
            pct_investimento=pct_inv_d,
            sobra_projetada_mes=sobra_ref_d,
            on_novo_lancamento=lambda: abrir_lancamento(page, on_saved=on_refresh),
            on_filtrar_lista=lambda _: navegar(page, "/calendario"),
            on_extrato_dia=_ao_extrato,
            on_abrir_cartoes=lambda: ir_cartoes(page),
        )

    def _modo_segmentado_atual() -> str:
        if modo_cal[0] == "saidas":
            return "heatmap"
        if modo_saldo_dash[0] == "com_saldo":
            return "com_saldo"
        return "movimento"

    def _render_grade():
        modo_seg = _modo_segmentado_atual()
        opcoes_seg = [
            ("movimento", "Movimento", "Partindo de R$ 0,00 no 1º dia (resultado operacional puro)"),
            ("com_saldo", "Com Saldo", f"Partindo do saldo em contas ({_fmt(s_contas_dash)})"),
            ("heatmap", "Mapa de Calor", "Intensidade visual de despesas por dia"),
        ]
        row_seletor_segmentado.controls = [
            ft.Container(
                padding=pad(h=10, v=4),
                border_radius=999,
                bgcolor=tk["primary"] if modo_seg == oid else ft.Colors.TRANSPARENT,
                ink=True,
                tooltip=tip,
                on_click=lambda _, _oid=oid: _aplicar_modo_segmentado(_oid),
                content=ft.Text(
                    lbl,
                    size=11,
                    weight=ft.FontWeight.W_600 if modo_seg == oid else ft.FontWeight.W_500,
                    color=tk["on_primary"] if modo_seg == oid else tk["on_surface_variant"],
                ),
            )
            for oid, lbl, tip in opcoes_seg
        ]

        col_grade_semanas.controls.clear()
        col_grade_semanas.controls.append(
            ft.Row(
                spacing=4 if mobile else 6,
                controls=[
                    ft.Container(
                        expand=1,
                        alignment=ft.Alignment(0, 0),
                        padding=pad(v=2),
                        content=ft.Text(
                            ds,
                            size=10.5,
                            weight=ft.FontWeight.W_600,
                            color=tk["on_surface_variant"],
                        ),
                    )
                    for ds in DIAS_SEMANA_CABECALHO
                ],
            )
        )

        primeiro_dia_mes = date(a, m, 1)
        try:
            dt_ini_f = datetime.strptime(d_ini_ef[:10], "%Y-%m-%d").date()
            dt_fim_f = datetime.strptime(d_fim_ef[:10], "%Y-%m-%d").date()
        except Exception:
            dt_ini_f = primeiro_dia_mes
            dt_fim_f = date(a, m, ult_m)

        base_ini_g = dt_ini_f if eh_multi_mes else min(primeiro_dia_mes, dt_ini_f)
        offset_dom = (base_ini_g.weekday() + 1) % 7
        grid_inicio = base_ini_g - timedelta(days=offset_dom)

        if eh_multi_mes:
            offset_sab = (5 - dt_fim_f.weekday()) % 7
            grid_fim = dt_fim_f + timedelta(days=offset_sab)
            num_semanas = max(5, ((grid_fim - grid_inicio).days + 1) // 7)
        else:
            # 5 semanas se o mês couber em 35 células, senão 6
            ult_dia_obj = date(a, m, ult_m)
            dias_vis = (ult_dia_obj - grid_inicio).days + 1
            num_semanas = 5 if dias_vis <= 35 else 6

        linhas_sem_dash: list[ft.Control] = []
        mes_ant_sem: tuple[int, int] | None = None

        cor_inv_suave = cor_investimento_adaptativa(solido=False)

        for sem in range(num_semanas):
            celulas: list[ft.Control] = []
            mes_desta_sem: tuple[int, int] | None = None
            for d_idx in range(7):
                dt_cel = grid_inicio + timedelta(days=sem * 7 + d_idx)
                dt_iso = dt_cel.isoformat()
                if dt_cel.day == 1 or (sem == 0 and d_idx == 0):
                    if d_ini_ef <= dt_iso <= d_fim_ef or sem == 0:
                        mes_desta_sem = (dt_cel.year, dt_cel.month)
                no_mes = (dt_cel.month == m and dt_cel.year == a)
                no_periodo = (d_ini_ef <= dt_iso <= d_fim_ef)
                ativo_visual = no_periodo if (eh_parcial or eh_multi_mes) else no_mes
                eh_hoje = (dt_cel == hoje_d)
                info_d = mapa_dias.get(dt_iso) or {
                    "data": dt_iso,
                    "dia": dt_cel.day,
                    "mes": dt_cel.month,
                    "ano": dt_cel.year,
                    "no_mes_atual": no_mes,
                    "no_periodo_filtro": no_periodo,
                    "total_receitas": 0.0,
                    "total_despesas": 0.0,
                    "despesas_conta": 0.0,
                    "despesas_cartao": 0.0,
                    "qtd_lancamentos": 0,
                    "lancamentos": [],
                }
                vencs_d = mapa_vencimentos.get(dt_iso) or []
                rec_d = float(info_d.get("total_receitas", 0) or 0)
                desp_d = float(info_d.get("total_despesas", 0) or 0)
                inv_d = float(info_d.get("total_investimentos", 0) or 0)
                if inv_d <= 0.0 and "total_investimentos" not in info_d:
                    inv_d = round(
                        sum(
                            float(l.get("valor", 0) or 0)
                            for l in (info_d.get("lancamentos") or [])
                            if eh_lancamento_investimento(l)
                        ),
                        2,
                    )
                desp_cons_d = float(
                    info_d.get("total_despesas_consumo", max(0.0, desp_d - inv_d)) or 0
                )

                # Resumo estritamente VISUAL de gastos de DemBox no dia (zero impacto contábil)
                info_cx_vis = resumir_gastos_dembox_visual(
                    info_d.get("lancamentos") or [],
                    is_dark=is_dark,
                )
                consumo_cx_d = float(info_cx_vis["total"])

                if modo_cal[0] == "saidas":
                    bg_c, bd_c = calcular_cor_heatmap_saida(
                        desp_cons_d if ativo_visual else 0.0, maior_saida
                    )
                    if not ativo_visual:
                        bg_c = T.cor_com_opacidade(tk["surface"], 0.45)
                        bd_c = T.cor_com_opacidade(tk["outline"], 0.45)
                else:
                    if ativo_visual:
                        bg_c = (
                            tk["surface_container_high"]
                            if eh_hoje
                            else (
                                T.cor_com_opacidade(tk["surface_container_high"], 0.55)
                                if is_dark
                                else T.cor_com_opacidade(tk["surface_container_high"], 0.65)
                            )
                        )
                        bd_c = tk["outline"]
                    else:
                        bg_c = T.cor_com_opacidade(tk["surface"], 0.45)
                        bd_c = T.cor_com_opacidade(tk["outline"], 0.45)

                if eh_hoje:
                    bd_c = tk["secondary"]
                borda_norm = borda(1.5 if eh_hoje else 1, bd_c)
                borda_hov = borda(1.5, tk["primary"])

                pilulas: list[ft.Control] = []
                if modo_cal[0] == "saidas":
                    if desp_cons_d > 0:
                        txt_s = (
                            "R$ ••••"
                            if privacy_hidden
                            else (
                                formatar_moeda_heatmap(desp_cons_d)
                                if not mobile
                                else formatar_moeda_heatmap(desp_cons_d).replace("R$ ", "")
                            )
                        )
                        pilulas.append(
                            ft.Text(
                                txt_s,
                                size=9 if mobile else 10.5,
                                weight=ft.FontWeight.BOLD,
                                color=tk["on_surface"],
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            )
                        )
                    elif consumo_cx_d > 0:
                        txt_cx_s = (
                            "R$ ••••"
                            if privacy_hidden
                            else (
                                formatar_moeda_heatmap(consumo_cx_d).replace("R$ ", "")
                                if mobile
                                else formatar_moeda_curta_cal(consumo_cx_d)
                            )
                        )
                        pilulas.append(
                            construir_pilula_dembox_calendario(
                                info_cx_vis,
                                texto_valor=txt_cx_s,
                                pad_h=2.5 if mobile else 4,
                                pad_v=0.8,
                                border_radius=6,
                                font_size=7.8 if mobile else 9.0,
                            )
                        )
                    else:
                        pilulas.append(
                            ft.Text(
                                "–",
                                size=9 if mobile else 10.5,
                                color=tk["on_surface_variant"],
                                max_lines=1,
                            )
                        )
                else:
                    qtd_pil = sum(
                        1 for v_p in (rec_d, desp_cons_d, consumo_cx_d, inv_d) if v_p > 0
                    )
                    tem_3_pil = qtd_pil >= 3
                    p_h = (2.2 if mobile else 3.5) if tem_3_pil else (3 if mobile else 4.5)
                    p_v = 0.5 if tem_3_pil else 1.2
                    sz_p = (7.2 if mobile else 8.5) if tem_3_pil else (8.0 if mobile else 9.5)

                    if rec_d > 0:
                        txt_r = (
                            "R$ ••••"
                            if privacy_hidden
                            else (
                                formatar_moeda_heatmap(rec_d)
                                if mobile
                                else formatar_moeda_curta_cal(rec_d)
                            )
                        )
                        pilulas.append(
                            ft.Container(
                                padding=pad(h=p_h, v=p_v),
                                border_radius=5 if tem_3_pil else 6,
                                bgcolor=tk["primary_container"],
                                alignment=ft.Alignment(0, 0),
                                content=ft.Text(
                                    txt_r,
                                    size=sz_p,
                                    weight=ft.FontWeight.W_600,
                                    color=tk["on_primary_container"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            )
                        )
                    if desp_cons_d > 0:
                        txt_d = (
                            "R$ ••••"
                            if privacy_hidden
                            else (
                                formatar_moeda_heatmap(desp_cons_d)
                                if mobile
                                else formatar_moeda_curta_cal(desp_cons_d)
                            )
                        )
                        pilulas.append(
                            ft.Container(
                                padding=pad(h=p_h, v=p_v),
                                border_radius=5 if tem_3_pil else 6,
                                bgcolor=tk["error_container"],
                                alignment=ft.Alignment(0, 0),
                                content=ft.Text(
                                    txt_d,
                                    size=sz_p,
                                    weight=ft.FontWeight.W_600,
                                    color=tk["on_error_container"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            )
                        )
                    if consumo_cx_d > 0:
                        txt_cx_d = (
                            "R$ ••••"
                            if privacy_hidden
                            else (
                                formatar_moeda_heatmap(consumo_cx_d).replace("R$ ", "")
                                if mobile
                                else formatar_moeda_curta_cal(consumo_cx_d)
                            )
                        )
                        pilulas.append(
                            construir_pilula_dembox_calendario(
                                info_cx_vis,
                                texto_valor=txt_cx_d,
                                pad_h=p_h,
                                pad_v=p_v,
                                border_radius=5 if tem_3_pil else 6,
                                font_size=sz_p,
                            )
                        )
                    if inv_d > 0:
                        txt_i = (
                            "R$ ••••"
                            if privacy_hidden
                            else (
                                formatar_moeda_heatmap(inv_d).replace("R$ ", "")
                                if mobile
                                else formatar_moeda_curta_cal(inv_d)
                            )
                        )
                        bg_inv_pil = (
                            T.cor_com_opacidade(tk["pot_indigo"], 0.25)
                            if is_dark
                            else T.cor_com_opacidade(tk["pot_indigo"], 0.14)
                        )
                        fg_inv_pil = tk["on_surface"] if is_dark else "#3730A3"
                        pilulas.append(
                            ft.Container(
                                padding=pad(h=p_h, v=p_v),
                                border_radius=5 if tem_3_pil else 6,
                                bgcolor=bg_inv_pil,
                                alignment=ft.Alignment(0, 0),
                                content=ft.Text(
                                    txt_i,
                                    size=sz_p,
                                    weight=ft.FontWeight.W_600,
                                    color=fg_inv_pil,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            )
                        )

                ic_venc: list[ft.Control] = []
                if vencs_d:
                    ic_venc.append(
                        ft.Icon(
                            ft.Icons.CREDIT_CARD_ROUNDED,
                            size=10 if mobile else 11,
                            color=tk["secondary"],
                        )
                    )
                l_cel_list = info_d.get("lancamentos") or []
                if any(
                    bool(l.get("eh_repasse_pendente"))
                    or (
                        bool(l.get("perfil_trabalho_id"))
                        and str(l.get("tipo") or "").strip().lower() == "receita"
                        and str(l.get("status") or "").strip().lower() != "pago"
                    )
                    for l in l_cel_list
                ):
                    cor_rep_d = cor_trabalho_adaptativa("pendente_repasse")
                    bg_rep_d, fg_rep_d = estilo_badge_adaptativo(cor_rep_d, solido=False)
                    ic_venc.append(
                        ft.Container(
                            padding=pad(h=3, v=0.5),
                            border_radius=4,
                            bgcolor=bg_rep_d,
                            tooltip="Repasse pendente",
                            content=ft.Text("⏳", size=8.5, color=fg_rep_d, weight=ft.FontWeight.BOLD),
                        )
                    )

                acum_cel = _obter_acum_dash(dt_iso, info_d)
                eh_garg_princ = bool(
                    info_d.get("eh_gargalo_principal") or acum_cel.get("eh_gargalo_principal")
                )
                eh_neg_aporte = bool(
                    info_d.get("eh_negativo_por_aporte") or acum_cel.get("eh_negativo_por_aporte")
                )
                eh_neg_dia = bool(
                    (info_d.get("eh_dia_negativo") or acum_cel.get("eh_dia_negativo"))
                    and not eh_neg_aporte
                )
                if ativo_visual and (eh_neg_dia or (eh_garg_princ and not eh_neg_aporte)):
                    cor_g_cel = tk["error"] if eh_neg_dia else tk["secondary"]
                    borda_norm = borda(1.5, cor_g_cel)
                    ic_venc.append(
                        ft.Icon(
                            ft.Icons.WARNING_AMBER_ROUNDED if eh_neg_dia else ft.Icons.SHIELD_ROUNDED,
                            size=9.5 if mobile else 10.5,
                            color=cor_g_cel,
                        )
                    )
                elif ativo_visual and eh_neg_aporte:
                    borda_norm = borda(1.2, cor_inv_suave)

                rotulo_d = (
                    f"{dt_cel.day} {MESES_NOMES[dt_cel.month - 1][:3]}"
                    if (eh_multi_mes and (dt_cel.day == 1 or dt_iso == d_ini_ef))
                    else str(dt_cel.day)
                )

                cor_num_dia = (
                    tk["secondary"]
                    if eh_hoje
                    else (
                        tk["primary"]
                        if (eh_multi_mes and dt_cel.day == 1)
                        else (
                            tk["on_surface"]
                            if ativo_visual
                            else tk["on_surface_variant"]
                        )
                    )
                )

                cel = ft.Container(
                    expand=1,
                    height=74 if not mobile else 76,
                    padding=pad(h=4 if not mobile else 3, v=4 if not mobile else 2.5),
                    bgcolor=bg_c,
                    border_radius=8,
                    border=borda_norm,
                    opacity=1.0 if ativo_visual else 0.42,
                    ink=True,
                    tooltip=_tooltip_dia(info_d, vencs_d),
                    on_click=lambda _, di=info_d, vf=vencs_d: _abrir_modal_dia_dash(di, vf),
                    content=ft.Column(
                        spacing=2,
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Text(
                                        rotulo_d,
                                        size=10 if mobile else 11,
                                        weight=ft.FontWeight.W_600 if (eh_hoje or dt_cel.day == 1) else ft.FontWeight.W_500,
                                        color=cor_num_dia,
                                    ),
                                    ft.Row(spacing=2, tight=True, controls=ic_venc),
                                ],
                            ),
                            ft.Column(
                                spacing=1.5 if len(pilulas) >= 3 else 2,
                                tight=True,
                                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                                controls=pilulas,
                            ),
                        ],
                    ),
                )

                def _on_hov(e: ft.ControlEvent, c=cel, bn=borda_norm):
                    try:
                        hov = str(e.data).lower() == "true" if e.data is not None else False
                        c.border = borda_hov if hov else bn
                        c.update()
                    except Exception:
                        pass

                cel.on_hover = _on_hov
                celulas.append(cel)

            if eh_multi_mes and mes_desta_sem and mes_desta_sem != mes_ant_sem:
                mes_ant_sem = mes_desta_sem
                linhas_sem_dash.append(
                    ft.Container(
                        padding=pad(h=8, v=3),
                        bgcolor=tk["primary_container"],
                        border_radius=6,
                        content=ft.Text(
                            f"{MESES_NOMES[mes_desta_sem[1] - 1]} de {mes_desta_sem[0]}",
                            size=10.5,
                            weight=ft.FontWeight.W_600,
                            color=tk["on_primary_container"],
                        ),
                    )
                )

            linhas_sem_dash.append(
                ft.Row(spacing=4 if mobile else 6, controls=celulas)
            )

        if eh_multi_mes or num_semanas > 6:
            col_grade_semanas.controls.append(
                ft.Container(
                    height=360 if mobile else 420,
                    content=ft.Column(
                        spacing=4 if mobile else 6,
                        scroll=ft.ScrollMode.AUTO,
                        controls=linhas_sem_dash,
                    ),
                )
            )
        else:
            col_grade_semanas.controls.extend(linhas_sem_dash)

    _render_grade()

    sombra_card = (
        None
        if is_dark
        else ft.BoxShadow(
            spread_radius=0,
            blur_radius=8,
            color=T.cor_com_opacidade("#0F172A", 0.05),
            offset=ft.Offset(0, 2),
        )
    )

    seletor_pill_container = ft.Container(
        padding=pad(all_=2),
        border_radius=999,
        bgcolor=tk["surface_container_high"],
        border=borda(1, tk["outline"]),
        content=row_seletor_segmentado,
    )

    return ft.Container(
        padding=pad(all_=14 if mobile else 16),
        bgcolor=tk["surface_container"],
        border_radius=16,
        border=borda(1, tk["outline"]),
        shadow=sombra_card,
        content=ft.Column(
            spacing=12,
            controls=[
                # Cabeçalho compacto fiel ao Stitch Desktop
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    wrap=True,
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=8,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Text(
                                    "Calendário Financeiro",
                                    size=15 if mobile else 16,
                                    weight=ft.FontWeight.W_600,
                                    color=tk["on_surface"],
                                ),
                                ft.Container(
                                    padding=pad(h=10, v=3),
                                    border_radius=999,
                                    bgcolor=tk["primary_container"],
                                    content=ft.Text(
                                        nome_mes_pill,
                                        size=11,
                                        weight=ft.FontWeight.W_600,
                                        color=tk["on_primary_container"],
                                    ),
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=8,
                            tight=True,
                            wrap=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                seletor_pill_container,
                                ft.Container(
                                    padding=pad(h=4, v=2),
                                    border_radius=6,
                                    ink=True,
                                    on_click=lambda _: navegar(page, "/calendario"),
                                    content=ft.Text(
                                        "Ver completo ›",
                                        size=12,
                                        weight=ft.FontWeight.W_600,
                                        color=tk["primary"] if is_dark else tk["on_primary_container"],
                                    ),
                                ),
                            ],
                        ),
                    ],
                ),
                faixa_gargalo_dash,
                col_grade_semanas,
            ],
        ),
    )
