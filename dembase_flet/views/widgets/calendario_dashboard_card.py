"""
=============================================================================
DemBase v3 — views/widgets/calendario_dashboard_card.py  (Flet 1.0.1)
Card Interativo do Calendário Financeiro (Desktop & Mobile).
- Cabeçalho em 1 única linha no Desktop: título + pill do mês à esquerda;
  4 filtros toggle independentes (Entradas, Saídas, Investimentos, Cofrinhos)
  + link 'Ver completo ›' à direita
- Filtros em memória (zero nova consulta ao banco)
- Pílulas legíveis (entradas, saídas, investimentos, DemBox sem dupla contagem)
- Rodapé consolidado: 'Base do mês: R$ X · Comprometido: R$ Y (Z%)' à esquerda
  + seletor compacto 'Movimento | Com Saldo' à direita
- Suporte completo a Dark/Light tokens e privacy_hidden ("R$ ••••")
- Blindagem Anti-Gray-Box Flet 1.0.1
=============================================================================
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
import inspect
import math
import flet as ft

from core.storage import (
    obter_modo_saldo_calendario,
    salvar_modo_saldo_calendario_sync,
)
import services.supabase_client as db

from core import theme as T
from core.loading import skeleton_box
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
)
from views.widgets.lancamento_sheet import abrir_lancamento
from views.widgets.calendario_raio_x import (
    calcular_raio_x_dia,
    montar_texto_tooltip_raio_x,
    abrir_modal_raio_x_dia,
    resumir_gastos_dembox_visual,
    construir_pilula_dembox_calendario,
)


FILTROS_CALENDARIO_SPEC: tuple[tuple[str, str, str], ...] = (
    ("entradas", "Entradas", "#10B981"),
    ("saidas", "Saídas", "#EF4444"),
    ("investimentos", "Investimentos", "#6366F1"),
    ("cofrinhos", "Cofrinhos", "#EC4899"),
)


def _safe_float(val, default: float = 0.0) -> float:
    try:
        num = float(val if val is not None else default)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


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
    is_loading: bool = False,
    base_mes: float | None = None,
    comprometido_mes: float | None = None,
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
        return formatter(_safe_float(v))

    def _fmt_saldo_cel(v: float) -> str:
        if privacy_hidden:
            return "R$ ••••"
        num = _safe_float(v)
        sinal = "-" if num < -0.005 else ""
        abs_v = abs(num)
        if abs_v < 0.005:
            return "R$ 0"
        if mobile:
            txt_c = formatar_moeda_heatmap(abs_v).replace("R$ ", "")
            return f"{sinal}{txt_c}"
        return f"{sinal}{formatar_moeda_curta_cal(abs_v)}"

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

    # 4 filtros independentes em memória (todos ativos por padrão)
    filtros_ativos: dict[str, bool] = {
        "entradas": True,
        "saidas": True,
        "investimentos": True,
        "cofrinhos": True,
    }

    modo_saldo_dash = [obter_modo_saldo_calendario(page)]
    tem_saldo_em_pacote = isinstance(pacote_cal, dict) and ("saldo_contas_consolidado" in pacote_cal)
    s_contas_dash = _safe_float((pacote_cal or {}).get("saldo_contas_consolidado"))
    if (not is_loading) and (not tem_saldo_em_pacote) and s_contas_dash == 0.0:
        try:
            s_contas_dash = _safe_float(db.obter_saldo_consolidado_contas())
        except Exception:
            s_contas_dash = 0.0
    if (not is_loading) and pacote_cal and isinstance(pacote_cal, dict):
        if pacote_cal.get("modo_saldo") != modo_saldo_dash[0] or "protecao_fluxo" not in pacote_cal:
            try:
                db.recalcular_modo_calendario(pacote_cal, modo_saldo_dash[0], saldo_contas=s_contas_dash)
            except Exception:
                pass

    kpis_m = (pacote_cal or {}).get("kpis") or {}
    dias_lista = (pacote_cal or {}).get("dias") or []
    faturas_lista = (pacote_cal or {}).get("cartoes_faturas") or []

    mapa_dias: dict[str, dict] = {}
    soma_rec_dias = 0.0
    soma_desp_dias = 0.0
    for d_item in dias_lista:
        if not isinstance(d_item, dict):
            continue
        dt_k = str(d_item.get("data") or "")[:10]
        if dt_k:
            mapa_dias[dt_k] = d_item
            if d_item.get("no_mes_atual") or d_item.get("no_periodo_filtro"):
                soma_rec_dias += _safe_float(d_item.get("total_receitas"))
                soma_desp_dias += _safe_float(d_item.get("total_despesas"))

    rec_mes = (
        _safe_float(kpis_m.get("receitas_mes"))
        if ("receitas_mes" in kpis_m and kpis_m.get("receitas_mes") is not None)
        else round(soma_rec_dias, 2)
    )
    desp_mes = (
        _safe_float(kpis_m.get("despesas_mes"))
        if ("despesas_mes" in kpis_m and kpis_m.get("despesas_mes") is not None)
        else round(soma_desp_dias, 2)
    )

    base_val = _safe_float(base_mes) if base_mes is not None else rec_mes
    comp_val = _safe_float(comprometido_mes) if comprometido_mes is not None else desp_mes
    pct_comp = (comp_val / base_val * 100.0) if base_val > 0.005 else 0.0
    if not math.isfinite(pct_comp):
        pct_comp = 0.0

    mapa_vencimentos: dict[str, list[dict]] = {}
    for fat in faturas_lista:
        if not isinstance(fat, dict):
            continue
        dv_str = str(fat.get("data_vencimento") or "")[:10]
        if dv_str:
            mapa_vencimentos.setdefault(dv_str, []).append(fat)

    col_grade_semanas = ft.Column(spacing=4 if mobile else 6, controls=[])
    row_filtros_chips = ft.Row(
        spacing=3 if not mobile else 5,
        run_spacing=4,
        tight=True,
        wrap=mobile,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[],
    )
    row_seletor_saldo = ft.Row(spacing=2, tight=True, controls=[])

    def _render_filtros():
        chips: list[ft.Control] = []
        for chave, rotulo, cor_ind in FILTROS_CALENDARIO_SPEC:
            ativo = bool(filtros_ativos.get(chave, True))
            bg_chip = (
                T.cor_com_opacidade(cor_ind, 0.16 if is_dark else 0.12)
                if ativo
                else tk["surface_container_high"]
            )
            bd_chip = (
                T.cor_com_opacidade(cor_ind, 0.45 if is_dark else 0.40)
                if ativo
                else tk["outline"]
            )
            cor_dot = cor_ind if ativo else T.cor_com_opacidade(cor_ind, 0.35)
            chips.append(
                ft.Container(
                    data={"filtro_calendario": chave, "ativo": ativo},
                    padding=pad(h=5.5 if not mobile else 7, v=2.5 if not mobile else 3.5),
                    border_radius=999,
                    bgcolor=bg_chip,
                    border=borda(1, bd_chip),
                    opacity=1.0 if ativo else 0.55,
                    ink=True,
                    tooltip=f"{'Ocultar' if ativo else 'Mostrar'} {rotulo} no calendário",
                    on_click=lambda _, _k=chave: _alternar_filtro(_k),
                    content=ft.Row(
                        spacing=3,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=6,
                                height=6,
                                border_radius=999,
                                bgcolor=cor_dot,
                            ),
                            ft.Text(
                                rotulo,
                                size=9.5 if not mobile else 10.5,
                                weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                                color=tk["on_surface"] if ativo else tk["on_surface_variant"],
                                max_lines=1,
                            ),
                        ],
                    ),
                )
            )
        row_filtros_chips.controls = chips

    def _alternar_filtro(chave: str):
        """Liga/desliga um filtro visual em memória sem consultar o banco."""
        if is_loading or chave not in filtros_ativos:
            return
        filtros_ativos[chave] = not filtros_ativos[chave]
        _render_filtros()
        _render_grade()
        for ctrl_upd in (row_filtros_chips, col_grade_semanas):
            try:
                ctrl_upd.update()
            except Exception:
                pass
        try:
            page.update()
        except Exception:
            pass

    def _aplicar_modo_saldo(modo_id: str):
        """Alterna entre 'movimento' (isolado) e 'com_saldo' (saldo acumulado)."""
        if is_loading:
            return
        alvo = "com_saldo" if modo_id == "com_saldo" else "isolado"
        mudou_saldo = modo_saldo_dash[0] != alvo
        modo_saldo_dash[0] = alvo

        if mudou_saldo:
            salvar_modo_saldo_calendario_sync(page, modo_saldo_dash[0])
            if pacote_cal and isinstance(pacote_cal, dict):
                s_c = _safe_float(
                    pacote_cal.get("saldo_contas_consolidado")
                    or s_contas_dash
                )
                try:
                    db.recalcular_modo_calendario(pacote_cal, modo_saldo_dash[0], saldo_contas=s_c)
                except Exception:
                    pass

        _render_seletor_saldo()
        _render_grade()

        for ctrl_upd in (row_seletor_saldo, col_grade_semanas):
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

    def _render_seletor_saldo():
        modo_seg = "com_saldo" if modo_saldo_dash[0] == "com_saldo" else "movimento"
        opcoes_seg = (
            ("movimento", "Movimento", "Movimento puro do dia (partindo de R$ 0,00 no 1º dia)"),
            ("com_saldo", "Com Saldo", f"Saldo acumulado nas células (partindo de {_fmt(s_contas_dash)})"),
        )
        row_seletor_saldo.controls = [
            ft.Container(
                data={"modo_saldo_calendario": oid, "ativo": modo_seg == oid},
                padding=pad(h=8, v=3),
                border_radius=999,
                bgcolor=tk["primary"] if modo_seg == oid else ft.Colors.TRANSPARENT,
                ink=True,
                tooltip=tip,
                on_click=lambda _, _oid=oid: _aplicar_modo_saldo(_oid),
                content=ft.Text(
                    lbl,
                    size=10.5,
                    weight=ft.FontWeight.W_600 if modo_seg == oid else ft.FontWeight.W_500,
                    color=tk["on_primary"] if modo_seg == oid else tk["on_surface_variant"],
                    max_lines=1,
                ),
            )
            for oid, lbl, tip in opcoes_seg
        ]

    def _obter_acum_dash(dt_s: str, dia_info: dict) -> dict:
        acum_map = (pacote_cal or {}).get("acumulados_por_dia") or {}
        if dt_s in acum_map:
            return acum_map[dt_s]
        if isinstance(dia_info.get("acumulado"), dict):
            return dia_info["acumulado"]
        rec_d = _safe_float(dia_info.get("total_receitas"))
        desp_cta = _safe_float(dia_info.get("despesas_conta"))
        desp_crt = _safe_float(dia_info.get("despesas_cartao"))
        desp_tot = _safe_float(dia_info.get("total_despesas"))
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
        sobra_ref_d = _safe_float(
            (pacote_cal or {}).get("protecao_fluxo", {}).get("sobra_projetada", rec_mes - desp_mes)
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
        sobra_ref_d = _safe_float(
            (pacote_cal or {}).get("protecao_fluxo", {}).get("sobra_projetada", rec_mes - desp_mes)
        )

        def _ao_extrato(dt_iso: str):
            try:
                dt_obj = datetime.strptime(dt_iso[:10], "%Y-%m-%d").date()
                ctx_d = ReportContext(data_inicio=dt_obj, data_fim=dt_obj, origem="dashboard")
                ir_relatorio_lancamentos(page, ctx=ctx_d, origem="dashboard")
            except Exception:
                navegar(page, "/analises")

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
            on_filtrar_lista=lambda _: navegar(page, "/analises"),
            on_extrato_dia=_ao_extrato,
            on_abrir_cartoes=lambda: ir_cartoes(page),
        )

    def _render_grade():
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

        if is_loading:
            alt_cel_sk = 74 if not mobile else 76
            for _ in range(5):
                col_grade_semanas.controls.append(
                    ft.Row(
                        spacing=4 if mobile else 6,
                        controls=[
                            ft.Container(
                                expand=1,
                                height=alt_cel_sk,
                                padding=pad(h=4 if not mobile else 3, v=6),
                                bgcolor=T.cor_com_opacidade(tk["surface_container_high"], 0.45),
                                border_radius=8,
                                border=borda(1, tk["outline"]),
                                content=ft.Column(
                                    spacing=6,
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        skeleton_box(tk, width=18, height=10, border_radius=4, is_dark=is_dark),
                                        skeleton_box(tk, height=14, border_radius=5, is_dark=is_dark),
                                    ],
                                ),
                            )
                            for _ in range(7)
                        ],
                    )
                )
            return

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
            ult_dia_obj = date(a, m, ult_m)
            dias_vis = (ult_dia_obj - grid_inicio).days + 1
            num_semanas = 5 if dias_vis <= 35 else 6

        linhas_sem_dash: list[ft.Control] = []
        mes_ant_sem: tuple[int, int] | None = None

        cor_inv_suave = cor_investimento_adaptativa(solido=False)
        acum_map_atual = (pacote_cal or {}).get("acumulados_por_dia") or {}
        em_com_saldo = modo_saldo_dash[0] == "com_saldo"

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
                rec_d = _safe_float(info_d.get("total_receitas"))
                desp_d = _safe_float(info_d.get("total_despesas"))
                inv_d = _safe_float(info_d.get("total_investimentos"))
                if inv_d <= 0.0 and "total_investimentos" not in info_d:
                    inv_d = round(
                        sum(
                            _safe_float(l.get("valor"))
                            for l in (info_d.get("lancamentos") or [])
                            if eh_lancamento_investimento(l)
                        ),
                        2,
                    )
                desp_cons_d = _safe_float(
                    info_d.get("total_despesas_consumo", max(0.0, desp_d - inv_d))
                )

                # Resumo estritamente VISUAL de gastos de DemBox no dia (zero impacto contábil)
                info_cx_vis = resumir_gastos_dembox_visual(
                    info_d.get("lancamentos") or [],
                    is_dark=is_dark,
                )
                consumo_cx_d = _safe_float(info_cx_vis.get("total"))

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

                # Aplica os 4 filtros toggle independentes em memória
                mostrar_rec = bool(filtros_ativos.get("entradas", True)) and rec_d > 0.0
                mostrar_desp = bool(filtros_ativos.get("saidas", True)) and desp_cons_d > 0.0
                mostrar_cx = bool(filtros_ativos.get("cofrinhos", True)) and consumo_cx_d > 0.0
                mostrar_inv = bool(filtros_ativos.get("investimentos", True)) and inv_d > 0.0

                acum_cel = _obter_acum_dash(dt_iso, info_d)
                saldo_ac = _safe_float(acum_cel.get("saldo_acum"))
                mostrar_saldo_ac = (
                    em_com_saldo
                    and ativo_visual
                    and (
                        dt_iso in acum_map_atual
                        or abs(saldo_ac) > 0.005
                        or mostrar_rec
                        or mostrar_desp
                        or mostrar_cx
                        or mostrar_inv
                        or eh_hoje
                    )
                )

                qtd_pil = sum(
                    1
                    for flag in (mostrar_rec, mostrar_desp, mostrar_cx, mostrar_inv, mostrar_saldo_ac)
                    if flag
                )
                tem_3_pil = qtd_pil >= 3
                p_h = (2.2 if mobile else 3.5) if tem_3_pil else (3 if mobile else 4.5)
                p_v = 0.5 if tem_3_pil else 1.2
                sz_p = (7.2 if mobile else 8.5) if tem_3_pil else (8.0 if mobile else 9.5)

                pilulas: list[ft.Control] = []
                if mostrar_rec:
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
                            data={"tipo_pilula": "entradas"},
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
                if mostrar_desp:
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
                            data={"tipo_pilula": "saidas"},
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
                if mostrar_cx:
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
                if mostrar_inv:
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
                            data={"tipo_pilula": "investimentos"},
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
                if mostrar_saldo_ac:
                    cor_saldo_ac = (
                        tk["on_primary_container"]
                        if saldo_ac > 0.005
                        else (
                            tk["on_error_container"]
                            if saldo_ac < -0.005
                            else tk["on_surface_variant"]
                        )
                    )
                    pilulas.append(
                        ft.Container(
                            data={"tipo_pilula": "saldo_acum"},
                            padding=pad(h=2, v=0.5),
                            alignment=ft.Alignment(0, 0),
                            content=ft.Text(
                                f"= {_fmt_saldo_cel(saldo_ac)}",
                                size=7.2 if mobile else 8.2,
                                weight=ft.FontWeight.W_600,
                                color=cor_saldo_ac,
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

    _render_filtros()
    _render_seletor_saldo()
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

    seletor_saldo_container = ft.Container(
        padding=pad(all_=2),
        border_radius=999,
        bgcolor=tk["surface_container_high"],
        border=borda(1, tk["outline"]),
        content=row_seletor_saldo,
    )

    # Cabeçalho em UMA única linha no Desktop (proibido quebrar para baixo do título)
    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        wrap=mobile,
        spacing=6,
        run_spacing=6,
        controls=[
            ft.Row(
                spacing=5 if not mobile else 8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(
                        "Calendário Financeiro",
                        size=14 if not mobile else 15,
                        weight=ft.FontWeight.W_600,
                        color=tk["on_surface"],
                        max_lines=1,
                    ),
                    ft.Container(
                        padding=pad(h=7 if not mobile else 9, v=2 if not mobile else 3),
                        border_radius=999,
                        bgcolor=tk["primary_container"],
                        content=ft.Text(
                            nome_mes_pill,
                            size=10 if not mobile else 11,
                            weight=ft.FontWeight.W_600,
                            color=tk["on_primary_container"],
                            max_lines=1,
                        ),
                    ),
                ],
            ),
            ft.Row(
                spacing=5 if not mobile else 6,
                tight=True,
                wrap=mobile,
                run_spacing=4,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    row_filtros_chips,
                    ft.Container(
                        data="dash_calendario_ver_completo",
                        padding=pad(h=3, v=2),
                        border_radius=6,
                        ink=True,
                        on_click=lambda _: navegar(page, "/analises"),
                        content=ft.Text(
                            "Ver completo ›",
                            size=10.5 if not mobile else 11.5,
                            weight=ft.FontWeight.W_600,
                            color=tk["primary"] if is_dark else tk["on_primary_container"],
                            max_lines=1,
                        ),
                    ),
                ],
            ),
        ],
    )

    # Novo Rodapé consolidado do Calendário (abaixo da última linha de dias)
    rodape_resumo_esq: ft.Control = (
        ft.Row(
            spacing=10,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                skeleton_box(tk, width=116, height=12, border_radius=4, is_dark=is_dark),
                skeleton_box(tk, width=132, height=12, border_radius=4, is_dark=is_dark),
            ],
        )
        if is_loading
        else ft.Row(
            spacing=8,
            tight=True,
            wrap=mobile,
            run_spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    f"Base do mês: {_fmt(base_val)}",
                    size=11.5,
                    weight=ft.FontWeight.W_500,
                    color=tk["on_surface_variant"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                ft.Text(
                    "·",
                    size=11.5,
                    color=tk["outline_variant"],
                ),
                ft.Text(
                    f"Comprometido: {_fmt(comp_val)} ({pct_comp:.0f}%)",
                    size=11.5,
                    weight=ft.FontWeight.W_600,
                    color=tk["error"] if pct_comp > 100.5 else tk["on_surface"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ],
        )
    )

    rodape_calendario = ft.Column(
        spacing=10,
        controls=[
            ft.Divider(height=1, thickness=1, color=tk["outline"]),
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                wrap=mobile,
                spacing=8,
                run_spacing=6,
                controls=[
                    rodape_resumo_esq,
                    seletor_saldo_container,
                ],
            ),
        ],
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
                cabecalho,
                col_grade_semanas,
                rodape_calendario,
            ],
        ),
    )
