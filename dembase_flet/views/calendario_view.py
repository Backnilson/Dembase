"""
=============================================================================
DemBase v3 — views/calendario_view.py  (Flet 1.0.1)
Controller unificado da tela `Análises` (Fase 2 — Desktop & Mobile, Dark & Light),
exportando `criar_view_analises(page)` e o alias retrocompatível
`criar_view_calendario(page)`, além dos helpers históricos (`construir_grafico_rosca`,
`calcular_cor_heatmap_saida`, `calcular_cor_heatmap_entrada`,
`formatar_moeda_curta_cal`, `formatar_moeda_heatmap`, `MESES_NOMES`,
`DIAS_SEMANA_CABECALHO`, `PALETA_ROSCA_FALLBACK`).

Arquitetura:
  - Motor analítico puro: `core/analises_engine.py` (deltas MoM, clamping,
    curva comparativa, Raio-X Categorias/Crédito, Ritmo 6 Potes, drill-downs)
  - Gráficos interativos: `views/widgets/analises_charts.py`
  - Blocos visuais modulares: `views/widgets/analises_ui.py`
  - Blindagem de Fluxo de Caixa: consome integralmente `pacote["protecao_fluxo"]`
    sem alterar fórmulas de `services/supabase_client.py` ou `core/potes.py`.
=============================================================================
"""
from __future__ import annotations

import asyncio
import calendar
from dataclasses import dataclass
from datetime import date, datetime
import math
from typing import Any

import flet as ft
import flet.canvas as cv

from core import nav_guard
from core import theme as T
from core.theme import pad, borda, mostrar_feedback, abrir_dialogo, fechar_dialogo
from core.constants import formatar_moeda, hoje
from core.router import navegar, ROTA_ANALISES, separar_rota
from core.periodo import persistir_estado_periodo
from core.storage import (
    obter_modo_privacidade,
    obter_modo_saldo_calendario,
    salvar_modo_saldo_calendario_sync,
)
from core import security as _sec
from core.analises_engine import (
    AnalisesState,
    MESES_ABREV_PT,
    MESES_NOMES_PT,
    agrupar_categorias_comparativo,
    calcular_checkpoint_dia,
    calcular_kpis_comparativos,
    calcular_raio_x_credito,
    calcular_ritmo_6_potes,
    calcular_rodape_comparativo_calendario,
    clamp_dia_mes,
    construir_curva_acumulada_comparativa,
    construir_drilldown_relatorios,
    construir_faixa_comparativa_dia_mobile,
    criar_estado_analises,
    formatar_mes_curto_ano_pt,
    formatar_mes_de_ano_pt,
    listar_opcoes_mes_comparacao,
    resumir_blindagem_mobile,
)
from core.calendario_mobile_logic import (
    aggregate_calendar_days,
    build_day_detail,
    build_month_grid,
    build_upcoming_expenses,
    compute_hero_summary,
    compute_month_insights,
)
from views.shell_view import (
    criar_shell,
    ROTA_CONTAS_CARTOES,
    ROTA_POTES,
    is_mobile_contas_cartoes,
    obter_estado_periodo_atual,
    sincronizar_shell_periodo,
)
from views.widgets.lancamento_sheet import abrir_lancamento, abrir_lancamento_async
from views.widgets.analises_ui import (
    obter_paleta_analises,
    construir_barra_controle_analises,
    construir_kpis_analises,
    construir_banner_blindagem_analises,
    construir_card_calendario_analises,
    construir_card_raio_x_categorias,
    construir_card_raio_x_credito,
    construir_card_seis_potes_analises,
    abrir_modal_detalhes_dia_analises,
)
from views.widgets.analises_mobile_calendario import (
    construir_aba_calendario_mobile,
    construir_hero_saldo_mobile,
    construir_tabs_mobile_analises,
)
from views.widgets.analises_mobile_graficos import (
    construir_aba_graficos_mobile,
)
import services.supabase_client as db


# =============================================================================
# CONSTANTES E HELPERS EXPORTADOS (RETROCOMPATIBILIDADE 100%)
# =============================================================================

MESES_NOMES = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
]

DIAS_SEMANA_CABECALHO = ["DOM", "SEG", "TER", "QUA", "QUI", "SEX", "SÁB"]

PALETA_ROSCA_FALLBACK = [
    "#10B981", "#F59E0B", "#3B82F6", "#8B5CF6",
    "#EC4899", "#06B6D4", "#EF4444", "#94A3B8",
]


def formatar_moeda_curta_cal(valor: float) -> str:
    """Formata valores de forma compacta para caber nos blocos do calendário."""
    v = abs(float(valor or 0.0))
    if v >= 10000:
        return f"R$ {v / 1000:.1f}mil".replace(".", ",")
    return formatar_moeda(v)


def formatar_moeda_heatmap(valor: float) -> str:
    """Formato enxuto estilo heatmap ('R$ 299', 'R$ 1,3mil')."""
    v = abs(float(valor or 0.0))
    if v < 0.01:
        return "–"
    if v >= 1000:
        return f"R$ {v / 1000:.1f}mil".replace(".0mil", "mil").replace(".", ",")
    return f"R$ {int(round(v))}"


def calcular_cor_heatmap_saida(valor_saida: float, maior_saida: float) -> tuple[str, str]:
    """Retorna (bgcolor_hex, border_color_hex) proporcional à saída do dia (0.0 a 1.0)."""
    if valor_saida <= 0.005 or maior_saida <= 0.005:
        return (T.SURFACE_ALT, T.BORDER)
    ratio = max(0.12, min(1.0, float(valor_saida) / float(maior_saida)))
    if ratio >= 0.75:
        return (T.cor_com_opacidade(T.DESPESA, 0.28), T.cor_com_opacidade(T.DESPESA, 0.60))
    if ratio >= 0.45:
        return (T.cor_com_opacidade(T.DESPESA, 0.19), T.cor_com_opacidade(T.DESPESA, 0.44))
    if ratio >= 0.20:
        return (T.cor_com_opacidade(T.DESPESA, 0.13), T.cor_com_opacidade(T.DESPESA, 0.31))
    return (T.cor_com_opacidade(T.DESPESA, 0.08), T.cor_com_opacidade(T.DESPESA, 0.22))


def calcular_cor_heatmap_entrada(valor_entrada: float, maior_entrada: float) -> tuple[str, str]:
    if valor_entrada <= 0.005 or maior_entrada <= 0.005:
        return (T.SURFACE_ALT, T.BORDER)
    ratio = max(0.15, min(1.0, float(valor_entrada) / float(maior_entrada)))
    if ratio >= 0.65:
        return (T.cor_com_opacidade(T.RECEITA, 0.26), T.cor_com_opacidade(T.RECEITA, 0.56))
    if ratio >= 0.30:
        return (T.cor_com_opacidade(T.RECEITA, 0.16), T.cor_com_opacidade(T.RECEITA, 0.40))
    return (T.cor_com_opacidade(T.RECEITA, 0.09), T.cor_com_opacidade(T.RECEITA, 0.25))


def construir_grafico_rosca(
    fatias: list[dict],
    total: float,
    cor_vazia: str = "#334155",
    tamanho: int = 176,
    espessura: int = 22,
) -> ft.Control:
    """
    Constrói um Gráfico de Rosca (Donut Chart) vetorial usando flet.canvas.Canvas + cv.Arc,
    com o valor total centralizado no meio do anel (Flet 1.0.1).
    """
    margem = espessura // 2 + 6
    diametro = tamanho - (margem * 2)
    shapes: list = [
        cv.Arc(
            x=margem,
            y=margem,
            width=diametro,
            height=diametro,
            start_angle=0,
            sweep_angle=2 * math.pi,
            use_center=False,
            paint=ft.Paint(
                color=T.cor_com_opacidade(cor_vazia, 0.25),
                style=ft.PaintingStyle.STROKE,
                stroke_width=espessura,
            ),
        )
    ]

    if total > 0 and fatias:
        angulo_atual = -math.pi / 2
        gap = 0.03 if len(fatias) > 1 else 0.0
        for idx, item in enumerate(fatias):
            val = float(item.get("total", 0) or 0)
            if val <= 0:
                continue
            proporcao = max(0.0, min(1.0, val / total))
            sweep = max(0.02, (proporcao * 2 * math.pi) - gap)
            cor_fatia = item.get("cor") or PALETA_ROSCA_FALLBACK[idx % len(PALETA_ROSCA_FALLBACK)]
            shapes.append(
                cv.Arc(
                    x=margem,
                    y=margem,
                    width=diametro,
                    height=diametro,
                    start_angle=angulo_atual,
                    sweep_angle=sweep,
                    use_center=False,
                    paint=ft.Paint(
                        color=cor_fatia,
                        style=ft.PaintingStyle.STROKE,
                        stroke_width=espessura,
                        stroke_cap=ft.StrokeCap.BUTT,
                    ),
                )
            )
            angulo_atual += proporcao * 2 * math.pi

    canvas_rosca = cv.Canvas(shapes=shapes, width=tamanho, height=tamanho)
    centro_texto = ft.Container(
        width=tamanho,
        height=tamanho,
        alignment=ft.Alignment(0, 0),
        content=ft.Column(
            spacing=2,
            tight=True,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    formatar_moeda(total),
                    size=14.5,
                    weight=ft.FontWeight.BOLD,
                    color=T.TEXT_PRIMARY,
                ),
                ft.Text("total no mês", size=10.5, color=T.TEXT_MUTED),
            ],
        ),
    )
    return ft.Stack(width=tamanho, height=tamanho, controls=[canvas_rosca, centro_texto])


# =============================================================================
# ADAPTADORES INTERNOS (MODO SALDO / CALENDÁRIO / DADOS)
# =============================================================================

_MAP_ENGINE_TO_UI_CAL_MODO = {
    "entradas_saidas": "fluxo",
    "mapa_calor": "calor",
    "entradas_dia": "entradas",
    "curva_comparativa": "curva",
}

_MAP_UI_TO_ENGINE_CAL_MODO = {
    "fluxo": "entradas_saidas",
    "calor": "mapa_calor",
    "entradas": "entradas_dia",
    "curva": "curva_comparativa",
}


def _modo_storage_para_engine(modo_st: str) -> str:
    return "com_saldo" if str(modo_st or "").strip().lower() == "com_saldo" else "movimento_puro"


def _modo_engine_para_storage(modo_eng: str) -> str:
    return "com_saldo" if str(modo_eng or "").strip().lower() == "com_saldo" else "isolado"


def _limites_mes(ano: int, mes: int) -> tuple[str, str]:
    ult = calendar.monthrange(int(ano), int(mes))[1]
    return date(int(ano), int(mes), 1).isoformat(), date(int(ano), int(mes), ult).isoformat()


def _extrair_lancamentos_de_pacote(pacote: dict | None, ano: int, mes: int) -> list[dict]:
    if not isinstance(pacote, dict):
        return []
    out: list[dict] = []
    vistos: set[str] = set()
    for d_it in pacote.get("dias") or []:
        if not isinstance(d_it, dict):
            continue
        dt_s = str(d_it.get("data") or "")[:10]
        if len(dt_s) >= 7:
            try:
                y_d, m_d = int(dt_s[:4]), int(dt_s[5:7])
                if (y_d, m_d) != (ano, mes):
                    continue
            except Exception:
                pass
        for l_it in d_it.get("lancamentos") or []:
            if not isinstance(l_it, dict):
                continue
            lid = str(l_it.get("id") or "")
            if lid and lid in vistos:
                continue
            if lid:
                vistos.add(lid)
            out.append(l_it)
    return out


def _eh_item_cartao_fatura(item: dict) -> bool:
    if not isinstance(item, dict):
        return False
    forma = str(item.get("forma_movimentacao") or "").strip().lower()
    if forma in ("crédito", "credito", "cartão de crédito", "cartao de credito"):
        return True
    if item.get("cartao_id") or item.get("fatura_id"):
        return True
    return False


@dataclass
class _MobileControllerProxy:
    """Proxy leve de inspeção de estado para Mobile Análises (testabilidade & resize)."""

    state_ref: list[AnalisesState]
    aba_ref: list[str]
    privacy_ref: list[bool]
    root: ft.Control

    @property
    def state(self) -> Any:
        st = self.state_ref[0]
        ano_p, mes_p = st.mes_principal
        sel_d = date(ano_p, mes_p, clamp_dia_mes(st.dia_selecionado, ano_p, mes_p))
        return type(
            "_MobState",
            (),
            {
                "ano": ano_p,
                "mes": mes_p,
                "selected_date": sel_d,
                "modo_saldo": "com_saldo" if st.modo_calculo == "com_saldo" else "movimento",
                "privacidade": self.privacy_ref[0],
                "aba_ativa": self.aba_ref[0],
                "mes_comparacao": st.mes_comparacao,
                "blindagem_expandida": st.blindagem_expandida,
            },
        )()


# =============================================================================
# VIEW PRINCIPAL UNIFICADA: ANÁLISES (DESKTOP & MOBILE)
# =============================================================================

def criar_view_analises(page: ft.Page, match: Any = None) -> ft.View:
    """
    Constrói a tela unificada `Análises` (Fase 2) para Desktop (`>= 1024px`)
    e Mobile (`< 1024px`), com Dark & Light parity, comparação Mês vs Mês,
    Blindagem recolhida por padrão, Raio-X Categorias/Crédito, Ritmo 6 Potes
    e drill-downs para `Relatórios & Auditoria`.
    """
    mobile = is_mobile_contas_cartoes(page)
    hoje_d = hoje()
    estado_global = obter_estado_periodo_atual(page)

    query_params: dict[str, Any] = {}
    if match is not None and isinstance(getattr(match, "query", None), dict):
        query_params = dict(match.query)
    else:
        rota_pg = str(getattr(page, "route", "") or "")
        if "?" in rota_pg:
            _, query_params = separar_rota(rota_pg)

    q_mes_raw = query_params.get("mes")
    q_ano_raw = query_params.get("ano")
    mes_q: int | None = None
    ano_q: int | None = None
    try:
        if q_mes_raw is not None:
            m_cand = int(str(q_mes_raw).strip())
            if 1 <= m_cand <= 12:
                mes_q = m_cand
        if q_ano_raw is not None:
            a_cand = int(str(q_ano_raw).strip())
            if 1900 <= a_cand <= 2200:
                ano_q = a_cand
    except (TypeError, ValueError):
        mes_q = None
        ano_q = None

    if mes_q is not None or ano_q is not None:
        ano_init = ano_q if ano_q is not None else int(estado_global.get("ano") or hoje_d.year)
        mes_init = mes_q if mes_q is not None else max(1, min(12, int(estado_global.get("mes") or hoje_d.month)))
        ult_q = calendar.monthrange(ano_init, mes_init)[1]
        estado_global = dict(estado_global)
        estado_global.update(
            {
                "modo": "mes",
                "mes": mes_init,
                "ano": ano_init,
                "data_inicio": date(ano_init, mes_init, 1),
                "data_fim": date(ano_init, mes_init, ult_q),
            }
        )
        persistir_estado_periodo(page, estado_global)
    else:
        ano_init = int(estado_global.get("ano") or hoje_d.year)
        mes_init = max(1, min(12, int(estado_global.get("mes") or hoje_d.month)))
    modo_init_eng = _modo_storage_para_engine(obter_modo_saldo_calendario(page))

    state_ref: list[AnalisesState] = [
        criar_estado_analises(
            ano_init,
            mes_init,
            hoje=hoje_d,
            modo_calculo=modo_init_eng,
        )
    ]
    aba_mobile_ref: list[str] = ["calendario"]  # "calendario" | "graficos"
    mostrar_todas_cats: list[bool] = [False]
    mostrar_todas_proximas: list[bool] = [False]
    privacy_ref: list[bool] = [bool(obter_modo_privacidade(page))]

    # Armazenamento de dados carregados
    dados: dict[str, Any] = {
        "pacote_atual": {},
        "pacote_comp": None,
        "lancamentos_atual": [],
        "lancamentos_comp": None,
        "cartoes": [],
        "faturas": [],
        "potes_resumo": {"potes": []},
        "carregando": False,
    }

    container_raiz = ft.Column(
        data="analises_mobile_root" if mobile else "analises_desktop_root",
        spacing=16 if not mobile else 12,
        controls=[],
    )

    def _invalidar_caches() -> None:
        for tipo_c in (
            "calendario",
            "lancamentos",
            "faturas",
            "cartoes",
            "contas",
            "caixinhas",
            "potes",
            "dashboard",
        ):
            try:
                db.invalidar_cache(tipo_c)
            except Exception:
                pass
        try:
            from services.dashboard_service import invalidate_dashboard_cache
            invalidate_dashboard_cache(page)
        except Exception:
            pass

    def _abrir_lancamento_com_prefill(
        *,
        prefill: dict[str, Any] | None = None,
        lancamento: dict[str, Any] | None = None,
    ) -> None:
        loop_c = getattr(page, "loop", None)
        eh_loop = (
            isinstance(loop_c, asyncio.AbstractEventLoop)
            and loop_c.is_running()
            and hasattr(page, "run_task")
        )
        if eh_loop:
            page.run_task(
                abrir_lancamento_async,
                page,
                lancamento=lancamento,
                prefill=prefill,
                on_saved=_ao_mutar_dados,
            )
        else:
            abrir_lancamento(
                page,
                lancamento=lancamento,
                prefill=prefill,
                on_saved=_ao_mutar_dados,
            )

    def _buscar_mes_comparacao_sync(
        mes_comp: tuple[int, int] | None,
        modo_st: str,
        saldo_contas_ref: float | None,
    ) -> tuple[dict | None, list[dict] | None]:
        if mes_comp is None:
            return None, None
        import contextvars
        from concurrent.futures import ThreadPoolExecutor

        a_c, m_c = mes_comp
        di_c, df_c = _limites_mes(a_c, m_c)

        def _f_pac_c():
            return db.obter_calendario_financeiro_mes(m_c, a_c, data_inicio=di_c, data_fim=df_c)

        def _f_lancs_c():
            res_l = db.listar_lancamentos(data_inicio=di_c, data_fim=df_c)
            return res_l if isinstance(res_l, list) else []

        pac_c: dict | None = None
        lancs_c: list[dict] = []
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="dembase-anl-comp") as pool:
            f_p = pool.submit(contextvars.copy_context().run, _f_pac_c)
            f_l = pool.submit(contextvars.copy_context().run, _f_lancs_c)
            try:
                pac_c = f_p.result()
            except Exception:
                pac_c = None
            try:
                lancs_c = f_l.result() or []
            except Exception:
                lancs_c = []

        if isinstance(pac_c, dict):
            s_c = (
                pac_c.get("saldo_contas_consolidado")
                if pac_c.get("saldo_contas_consolidado") is not None
                else saldo_contas_ref
            )
            try:
                db.recalcular_modo_calendario(pac_c, modo_st, saldo_contas=s_c)
            except Exception:
                pass

        if not lancs_c and isinstance(pac_c, dict):
            lancs_c = _extrair_lancamentos_de_pacote(pac_c, a_c, m_c)
        return pac_c, lancs_c

    def _buscar_dados_completos_sync(st: AnalisesState) -> dict[str, Any]:
        import contextvars
        from concurrent.futures import ThreadPoolExecutor

        a_p, m_p = st.mes_principal
        di_p, df_p = _limites_mes(a_p, m_p)
        modo_st = _modo_engine_para_storage(st.modo_calculo)

        # Onda paralela única (reduz até 8 chamadas sequenciais para 1 RTT efetivo)
        tarefas_anl: dict[str, Any] = {
            "pac_p": lambda: db.obter_calendario_financeiro_mes(m_p, a_p, data_inicio=di_p, data_fim=df_p) or {},
            "lancs_p": lambda: db.listar_lancamentos(data_inicio=di_p, data_fim=df_p),
            "cartoes": lambda: db.listar_cartoes(),
            "faturas": lambda: db.listar_faturas(mes=m_p, ano=a_p),
            "potes": lambda: db.obter_resumo_potes(di_p, df_p),
        }
        if st.mes_comparacao is not None:
            a_c, m_c = st.mes_comparacao
            di_c, df_c = _limites_mes(a_c, m_c)
            tarefas_anl["pac_c"] = lambda: db.obter_calendario_financeiro_mes(m_c, a_c, data_inicio=di_c, data_fim=df_c)
            tarefas_anl["lancs_c"] = lambda: db.listar_lancamentos(data_inicio=di_c, data_fim=df_c)

        res_anl: dict[str, Any] = {}
        with ThreadPoolExecutor(
            max_workers=min(6, len(tarefas_anl)),
            thread_name_prefix="dembase-analises",
        ) as pool:
            futs = {
                k: pool.submit(contextvars.copy_context().run, fn)
                for k, fn in tarefas_anl.items()
            }
            for k, fut in futs.items():
                try:
                    res_anl[k] = fut.result()
                except Exception:
                    res_anl[k] = None

        pac_p: dict = res_anl.get("pac_p") if isinstance(res_anl.get("pac_p"), dict) else {}

        s_contas = pac_p.get("saldo_contas_consolidado")
        if s_contas is None:
            try:
                s_contas = db.obter_saldo_consolidado_contas()
            except Exception:
                s_contas = 0.0
        if isinstance(pac_p, dict):
            try:
                db.recalcular_modo_calendario(pac_p, modo_st, saldo_contas=s_contas)
            except Exception:
                pass

        res_lp = res_anl.get("lancs_p")
        lancs_p: list[dict] = list(res_lp) if isinstance(res_lp, list) else []
        if not lancs_p:
            lancs_p = _extrair_lancamentos_de_pacote(pac_p, a_p, m_p)

        res_c = res_anl.get("cartoes")
        cartoes: list[dict] = list(res_c) if isinstance(res_c, list) else []

        res_f = res_anl.get("faturas")
        faturas: list[dict] = list(res_f) if isinstance(res_f, list) else []
        if not faturas and isinstance(pac_p, dict):
            faturas = list(pac_p.get("cartoes_faturas") or [])

        pr = res_anl.get("potes")
        potes_resumo: Any = pr if isinstance(pr, (dict, list)) else {"potes": []}

        pac_c: dict | None = None
        lancs_c: list[dict] | None = None
        if st.mes_comparacao is not None:
            a_c, m_c = st.mes_comparacao
            raw_pc = res_anl.get("pac_c")
            pac_c = raw_pc if isinstance(raw_pc, dict) else None
            if isinstance(pac_c, dict):
                s_c = (
                    pac_c.get("saldo_contas_consolidado")
                    if pac_c.get("saldo_contas_consolidado") is not None
                    else s_contas
                )
                try:
                    db.recalcular_modo_calendario(pac_c, modo_st, saldo_contas=s_c)
                except Exception:
                    pass
            raw_lc = res_anl.get("lancs_c")
            lancs_c = list(raw_lc) if isinstance(raw_lc, list) else []
            if not lancs_c and isinstance(pac_c, dict):
                lancs_c = _extrair_lancamentos_de_pacote(pac_c, a_c, m_c)

        return {
            "pacote_atual": pac_p,
            "pacote_comp": pac_c,
            "lancamentos_atual": lancs_p,
            "lancamentos_comp": lancs_c,
            "cartoes": cartoes,
            "faturas": faturas,
            "potes_resumo": potes_resumo,
        }

    # ── Handlers de Ações do Modal de Dia (Toggle Pago / Editar / Excluir) ──
    def _on_toggle_pago_item(item: dict[str, Any]) -> None:
        if _eh_item_cartao_fatura(item):
            mostrar_feedback(
                page,
                "Compras no cartão só mudam para Pago quando a fatura for efetivamente paga.",
                "aviso",
            )
            return
        lid = item.get("id")
        if not lid:
            return
        novo_st = "Pendente" if str(item.get("status") or "").lower() == "pago" else "Pago"
        try:
            db.atualizar_lancamento(lid, {"status": novo_st})
            item["status"] = novo_st
            mostrar_feedback(page, f"Status alterado para {novo_st}!", "sucesso")
            _ao_mutar_dados()
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao atualizar status. Tente novamente."), "erro")

    def _on_edit_item(item: dict[str, Any]) -> None:
        if isinstance(item, dict) and item.get("id"):
            _abrir_lancamento_com_prefill(lancamento=item)

    def _on_delete_item(item: dict[str, Any]) -> None:
        lid = item.get("id")
        if not lid:
            return
        pal = obter_paleta_analises(page)

        def _confirmar(_):
            fechar_dialogo(page, dlg)
            try:
                db.deletar_lancamento(lid)
                mostrar_feedback(page, "Lançamento excluído com sucesso!", "sucesso")
                _ao_mutar_dados()
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=pal["surface"],
            title=ft.Text("Excluir Lançamento", size=16, weight=ft.FontWeight.W_700, color=pal["text_primary"]),
            content=ft.Text(
                f"Deseja excluir '{item.get('descricao') or 'Lançamento'}' "
                f"({formatar_moeda(float(item.get('valor') or 0.0))})?",
                size=13,
                color=pal["text_muted"],
            ),
            actions=[
                ft.TextButton(
                    content=ft.Text("Cancelar", color=pal["text_muted"]),
                    on_click=lambda _: fechar_dialogo(page, dlg),
                ),
                ft.FilledButton(
                    content=ft.Text("Excluir", color="#FFFFFF"),
                    style=ft.ButtonStyle(bgcolor=pal["error"]),
                    on_click=_confirmar,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dlg)

    # ── Drill-Down Helper (Fase 1 Bridge) ──
    def _navegar_drilldown(origem_acao: str, **kwargs: Any) -> None:
        url, _estado_rel = construir_drilldown_relatorios(
            origem_acao,
            state_ref[0].mes_principal,
            **kwargs,
        )
        navegar(page, url)

    def _abrir_modal_dia_atual() -> None:
        st = state_ref[0]
        a_p, m_p = st.mes_principal
        dia_n = clamp_dia_mes(st.dia_selecionado, a_p, m_p)
        dt_iso = date(a_p, m_p, dia_n).isoformat()
        pac_p = dados.get("pacote_atual") or {}
        pac_c = dados.get("pacote_comp")

        dia_info: dict[str, Any] = {
            "data": dt_iso,
            "dia": dia_n,
            "mes": m_p,
            "ano": a_p,
            "total_receitas": 0.0,
            "total_despesas": 0.0,
            "lancamentos": [],
        }
        for d_it in pac_p.get("dias") or []:
            if isinstance(d_it, dict) and str(d_it.get("data") or "")[:10] == dt_iso:
                dia_info = d_it
                break

        vencs: list[dict[str, Any]] = []
        for fat in pac_p.get("cartoes_faturas") or []:
            if not isinstance(fat, dict):
                continue
            st_f = str(fat.get("status") or "").lower()
            dt_pg = str(fat.get("data_pagamento") or "")[:10]
            dv = dt_pg if (st_f == "paga" and dt_pg) else str(fat.get("data_vencimento") or "")[:10]
            if dv == dt_iso:
                vencs.append(fat)

        cp = calcular_checkpoint_dia(
            pac_p, pac_c, dia_n, st.mes_principal, st.mes_comparacao
        )
        rot_comp_curto = (
            formatar_mes_curto_ano_pt(*st.mes_comparacao)
            if st.mes_comparacao is not None
            else None
        )

        abrir_modal_detalhes_dia_analises(
            page,
            dia_iso=dt_iso,
            dia_info=dia_info,
            vencimentos_dia=vencs,
            checkpoint_info=cp,
            rotulo_comp_curto=rot_comp_curto,
            on_toggle_pago=_on_toggle_pago_item,
            on_edit_item=_on_edit_item,
            on_delete_item=_on_delete_item,
            on_ver_extrato=lambda iso_d: _navegar_drilldown("dia", data_iso=iso_d),
            on_novo_lancamento=lambda iso_d: _abrir_lancamento_com_prefill(prefill={"data": iso_d}),
            privacy_hidden=privacy_ref[0],
            mobile=mobile,
        )

    def _abrir_picker_comparacao_mobile() -> None:
        pal = obter_paleta_analises(page)
        st = state_ref[0]
        opcoes = listar_opcoes_mes_comparacao(st.mes_principal, quantidade=12)
        bs_ref: list[Any] = [None]

        def _selecionar(chave: str):
            if bs_ref[0] is not None:
                fechar_dialogo(page, bs_ref[0])
            _on_comparacao_change(None if chave in ("nenhum", "none") else chave)

        chave_atual = (
            f"{st.mes_comparacao[0]:04d}-{st.mes_comparacao[1]:02d}"
            if st.mes_comparacao is not None
            else "nenhum"
        )
        itens_sheet: list[ft.Control] = []
        for op in opcoes:
            ch = str(op["chave"])
            ativo = ch == chave_atual
            itens_sheet.append(
                ft.Container(
                    data=f"analises_mobile_comp_opt_{ch}",
                    padding=pad(h=14, v=11),
                    border_radius=10,
                    bgcolor=pal["cyan_pill_bg"] if ativo else pal["surface_subtle"],
                    border=borda(1, pal["cyan_pill_border"] if ativo else pal["outline"]),
                    ink=True,
                    on_click=lambda _, _c=ch: _selecionar(_c),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(
                                str(op["label"]),
                                size=13,
                                weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                                color=pal["cyan_pill_fg"] if ativo else pal["text_primary"],
                            ),
                            *(
                                [ft.Icon(ft.Icons.CHECK_ROUNDED, size=16, color=pal["cyan_pill_fg"])]
                                if ativo
                                else []
                            ),
                        ],
                    ),
                )
            )

        bs = ft.BottomSheet(
            bgcolor=pal["surface"],
            scrollable=True,
            show_drag_handle=True,
            content=ft.Container(
                padding=pad(all_=16),
                content=ft.Column(
                    spacing=10,
                    tight=True,
                    controls=[
                        ft.Text(
                            "Comparar com qual mês?",
                            size=15,
                            weight=ft.FontWeight.W_700,
                            color=pal["text_primary"],
                        ),
                        ft.Container(
                            height=320,
                            content=ft.Column(
                                spacing=6,
                                scroll=ft.ScrollMode.AUTO,
                                controls=itens_sheet,
                            ),
                        ),
                    ],
                ),
            ),
        )
        bs_ref[0] = bs
        abrir_dialogo(page, bs)

    # ── Callbacks de Interação da Tela ──
    def _on_modo_saldo_change(novo_modo_ui: str) -> None:
        st = state_ref[0]
        novo_eng = _modo_storage_para_engine(novo_modo_ui)
        if st.modo_calculo == novo_eng:
            return
        st.modo_calculo = novo_eng
        modo_st = _modo_engine_para_storage(novo_eng)
        salvar_modo_saldo_calendario_sync(page, modo_st)
        pac_p = dados.get("pacote_atual")
        if isinstance(pac_p, dict) and pac_p:
            s_c = pac_p.get("saldo_contas_consolidado")
            if s_c is None:
                try:
                    s_c = db.obter_saldo_consolidado_contas()
                except Exception:
                    s_c = 0.0
            try:
                db.recalcular_modo_calendario(pac_p, modo_st, saldo_contas=s_c)
            except Exception:
                pass
            pac_c = dados.get("pacote_comp")
            if isinstance(pac_c, dict) and pac_c:
                try:
                    db.recalcular_modo_calendario(
                        pac_c,
                        modo_st,
                        saldo_contas=pac_c.get("saldo_contas_consolidado") or s_c,
                    )
                except Exception:
                    pass
        _renderizar(atualizar_ui=True)

    def _on_comparacao_change(nova_chave: str | None) -> None:
        st = state_ref[0]
        if not nova_chave or str(nova_chave) in ("none", "nenhum"):
            st.mes_comparacao = None
            if st.calendario_modo == "curva_comparativa":
                st.calendario_modo = "entradas_saidas"
            dados["pacote_comp"] = None
            dados["lancamentos_comp"] = None
            _renderizar(atualizar_ui=True)
            return

        try:
            partes = str(nova_chave).split("-")
            a_c, m_c = int(partes[0]), int(partes[1])
            st.mes_comparacao = (a_c, max(1, min(12, m_c)))
        except Exception:
            return

        modo_st = _modo_engine_para_storage(st.modo_calculo)
        s_ref = (dados.get("pacote_atual") or {}).get("saldo_contas_consolidado")

        loop_c = getattr(page, "loop", None)
        eh_loop = (
            isinstance(loop_c, asyncio.AbstractEventLoop)
            and loop_c.is_running()
            and hasattr(page, "run_task")
        )
        if eh_loop:
            tok = nav_guard.capturar(page)

            async def _fetch_comp_async():
                pac_c, lancs_c = await asyncio.to_thread(
                    _buscar_mes_comparacao_sync, st.mes_comparacao, modo_st, s_ref
                )
                if not nav_guard.vigente(page, tok):
                    return
                dados["pacote_comp"] = pac_c
                dados["lancamentos_comp"] = lancs_c
                _renderizar(atualizar_ui=True)

            page.run_task(_fetch_comp_async)
            return

        pac_c, lancs_c = _buscar_mes_comparacao_sync(st.mes_comparacao, modo_st, s_ref)
        dados["pacote_comp"] = pac_c
        dados["lancamentos_comp"] = lancs_c
        _renderizar(atualizar_ui=True)

    def _on_toggle_blindagem() -> None:
        state_ref[0].blindagem_expandida = not state_ref[0].blindagem_expandida
        _renderizar(atualizar_ui=True)

    def _on_cal_modo_change(modo_ui: str) -> None:
        st = state_ref[0]
        novo_eng = _MAP_UI_TO_ENGINE_CAL_MODO.get(modo_ui, "entradas_saidas")
        if not mobile and novo_eng == "curva_comparativa" and st.mes_comparacao is None:
            novo_eng = "entradas_saidas"
        st.calendario_modo = novo_eng
        _renderizar(atualizar_ui=True)

    def _on_layer_toggle(camada: str) -> None:
        st = state_ref[0]
        if camada in st.camadas_ativas:
            st.camadas_ativas.remove(camada)
        else:
            st.camadas_ativas.add(camada)
        _renderizar(atualizar_ui=True)

    def _on_hoje_click(dt_hoje: date | None = None) -> None:
        alvo = dt_hoje if isinstance(dt_hoje, date) else hoje()
        st = state_ref[0]
        mes_mudou = st.mes_principal != (alvo.year, alvo.month)
        est = obter_estado_periodo_atual(page)
        ult_d = calendar.monthrange(alvo.year, alvo.month)[1]
        est["modo"] = "mes"
        est["mes"] = alvo.month
        est["ano"] = alvo.year
        est["data_inicio"] = date(alvo.year, alvo.month, 1)
        est["data_fim"] = date(alvo.year, alvo.month, ult_d)
        persistir_estado_periodo(page, est)
        sincronizar_shell_periodo(page)

        if mes_mudou:
            state_ref[0] = criar_estado_analises(
                alvo.year,
                alvo.month,
                hoje=alvo,
                modo_calculo=st.modo_calculo,
            )
            mostrar_todas_cats[0] = False
            mostrar_todas_proximas[0] = False
            carregar_dados(inicial=False)
        else:
            st.dia_selecionado = clamp_dia_mes(alvo.day, alvo.year, alvo.month)
            _renderizar(atualizar_ui=True)

    def _on_day_click(dt_iso: str, _dia_info: dict | None = None, _vencs: list | None = None) -> None:
        st = state_ref[0]
        try:
            d_obj = date.fromisoformat(str(dt_iso)[:10])
        except Exception:
            return
        if (d_obj.year, d_obj.month) != st.mes_principal:
            return
        ja_selecionado = st.dia_selecionado == d_obj.day
        st.dia_selecionado = d_obj.day
        _renderizar(atualizar_ui=True)
        if not mobile and ja_selecionado:
            _abrir_modal_dia_atual()

    def _on_mobile_day_click(dt_iso: str) -> None:
        st = state_ref[0]
        try:
            d_obj = date.fromisoformat(str(dt_iso)[:10])
        except Exception:
            return
        if (d_obj.year, d_obj.month) != st.mes_principal:
            return
        st.dia_selecionado = d_obj.day
        _renderizar(atualizar_ui=True)

    def _on_toggle_mostrar_todas_proximas() -> None:
        mostrar_todas_proximas[0] = not mostrar_todas_proximas[0]
        _renderizar(atualizar_ui=True)

    def _on_cat_tipo_change(novo_tipo: str) -> None:
        st = state_ref[0]
        st.categorias_tipo = "receitas" if novo_tipo == "receitas" else "despesas"
        st.categoria_expandida_id = None
        mostrar_todas_cats[0] = False
        _renderizar(atualizar_ui=True)

    def _on_cat_modo_change(novo_modo: str) -> None:
        st = state_ref[0]
        st.categorias_visao = "subcategorias" if novo_modo == "subcategorias" else "categorias"
        _renderizar(atualizar_ui=True)

    def _on_toggle_cat_accordion(cat_id: str) -> None:
        st = state_ref[0]
        st.categoria_expandida_id = None if st.categoria_expandida_id == cat_id else cat_id
        _renderizar(atualizar_ui=True)

    def _on_toggle_mostrar_todas_cats() -> None:
        mostrar_todas_cats[0] = not mostrar_todas_cats[0]
        _renderizar(atualizar_ui=True)

    def _on_mobile_tab_change(nova_aba: str) -> None:
        aba_mobile_ref[0] = "graficos" if nova_aba == "graficos" else "calendario"
        _renderizar(atualizar_ui=True)

    # ── Renderização Modular (Desktop & Mobile) ──
    def _renderizar(*, atualizar_ui: bool = True) -> None:
        st = state_ref[0]
        a_p, m_p = st.mes_principal
        pac_p = dados.get("pacote_atual") or {}
        pac_c = dados.get("pacote_comp")
        lancs_p = dados.get("lancamentos_atual") or []
        lancs_c = dados.get("lancamentos_comp")
        cartoes = dados.get("cartoes") or []
        faturas = dados.get("faturas") or []
        potes_resumo = dados.get("potes_resumo") or {"potes": []}
        priv = privacy_ref[0]

        tem_comp = st.mes_comparacao is not None
        rot_atual_curto = formatar_mes_curto_ano_pt(a_p, m_p)
        rot_comp_curto = (
            formatar_mes_curto_ano_pt(*st.mes_comparacao) if tem_comp else None
        )
        rot_comp_abrev = (
            MESES_ABREV_PT[st.mes_comparacao[1]] if tem_comp else None
        )

        # 1. Engine Computations
        kpis_res = calcular_kpis_comparativos(pac_p, pac_c, modo_calculo=st.modo_calculo)
        cp_res = calcular_checkpoint_dia(
            pac_p, pac_c, st.dia_selecionado, st.mes_principal, st.mes_comparacao
        )
        curva_res = construir_curva_acumulada_comparativa(
            pac_p, pac_c, st.mes_principal, st.mes_comparacao
        )
        rodape_res = calcular_rodape_comparativo_calendario(
            pac_p, pac_c, st.mes_comparacao
        )
        cats_res = agrupar_categorias_comparativo(
            lancs_p,
            lancs_c if tem_comp else None,
            tipo=st.categorias_tipo,
            visao=st.categorias_visao,
        )
        cred_res = calcular_raio_x_credito(cartoes, faturas, lancs_p)
        potes_ritmo = calcular_ritmo_6_potes(
            potes_resumo,
            lancs_p,
            lancs_c if tem_comp else None,
            st.mes_principal,
            hoje=hoje_d,
        )

        # Adaptação de séries para o gráfico `Curva vs [MêsComp]`
        serie_curva_atual = [
            {"dia": pt["dia"], "saldo_acum": pt["valor_atual"]}
            for pt in curva_res.get("pontos") or []
        ]
        serie_curva_comp = [
            {"dia": pt["dia"], "saldo_acum": pt["valor_comp"]}
            for pt in curva_res.get("pontos") or []
            if pt.get("valor_comp") is not None
        ]

        dia_sel_iso = date(a_p, m_p, clamp_dia_mes(st.dia_selecionado, a_p, m_p)).isoformat()
        camadas_dict = {
            c: (c in st.camadas_ativas)
            for c in ("entradas", "saidas", "investimentos", "cofrinhos")
        }
        modo_cal_ui = _MAP_ENGINE_TO_UI_CAL_MODO.get(st.calendario_modo, "fluxo")
        modo_saldo_ui = _modo_engine_para_storage(st.modo_calculo)
        saldo_contas = float(
            pac_p.get("saldo_contas_consolidado")
            if pac_p.get("saldo_contas_consolidado") is not None
            else kpis_res.get("saldo_base", 0.0)
        )

        if mobile:
            is_dark_m = bool(T.obter_tokens_tema(page)["IS_DARK"])
            modo_saldo_mob = "com_saldo" if st.modo_calculo == "com_saldo" else "movimento"
            hero_summary = compute_hero_summary(
                pac_p,
                modo_saldo=modo_saldo_mob,
                ano=a_p,
                mes=m_p,
            )
            hero_mobile = construir_hero_saldo_mobile(
                saldo_mes=float(kpis_res["resultado_liquido"]["valor"]),
                entradas=float(kpis_res["receitas"]["valor"]),
                saidas=float(kpis_res["despesas"]["valor"]),
                guardado=float(hero_summary.guardado),
                comprometimento_pct=float(kpis_res["comprometimento"]["pct"]),
                modo_saldo=modo_saldo_ui,
                rotulo_comp_abrev=rot_comp_abrev,
                on_modo_saldo_change=_on_modo_saldo_change,
                on_abrir_comparacao=_abrir_picker_comparacao_mobile,
                is_dark=is_dark_m,
                privacy_hidden=priv,
            )
            seg_tabs = construir_tabs_mobile_analises(
                aba_mobile_ref[0],
                on_change=_on_mobile_tab_change,
                is_dark=is_dark_m,
            )
            if aba_mobile_ref[0] == "graficos":
                aba_controls: list[ft.Control] = construir_aba_graficos_mobile(
                    categorias_data=cats_res,
                    tipo_ativo=st.categorias_tipo,
                    visao_ativa=st.categorias_visao,
                    categoria_expandida_id=st.categoria_expandida_id,
                    mostrar_todas_cats=mostrar_todas_cats[0],
                    rotulo_comp_curto=rot_comp_curto,
                    rotulo_comp_abrev=rot_comp_abrev,
                    potes_ritmo=potes_ritmo,
                    credito_data=cred_res,
                    on_tipo_change=_on_cat_tipo_change,
                    on_visao_change=_on_cat_modo_change,
                    on_abrir_comparacao=_abrir_picker_comparacao_mobile,
                    on_toggle_categoria=_on_toggle_cat_accordion,
                    on_toggle_mostrar_todas=_on_toggle_mostrar_todas_cats,
                    on_ver_relatorios_cats=lambda: _navegar_drilldown(
                        "kpi_despesas" if st.categorias_tipo == "despesas" else "kpi_receitas"
                    ),
                    on_ver_categoria_relatorio=lambda cid, tp: _navegar_drilldown(
                        "categoria", categoria_id=cid, tipo=tp
                    ),
                    on_ajustar_metas=lambda: navegar(page, ROTA_POTES),
                    on_click_pote=lambda pid: _navegar_drilldown("pote", pote_id=pid),
                    on_ver_todos_cartoes=lambda: navegar(page, ROTA_CONTAS_CARTOES),
                    on_click_cartao=lambda cid: _navegar_drilldown("cartao", cartao_id=cid),
                    is_dark=is_dark_m,
                    privacy_hidden=priv,
                )
            else:
                weeks_m = build_month_grid(a_p, m_p)
                cells_by_iso_m, daily_spend_m = aggregate_calendar_days(
                    pac_p,
                    a_p,
                    m_p,
                    filtros_ativos=st.camadas_ativas,
                    privacidade=priv,
                )
                insights_m = compute_month_insights(
                    daily_spend_m,
                    a_p,
                    m_p,
                    privacidade=priv,
                )
                selected_day_m = build_day_detail(
                    pac_p,
                    dia_sel_iso,
                    filtros_ativos=st.camadas_ativas,
                    privacidade=priv,
                )
                ref_upcoming_dt = (
                    hoje_d
                    if (a_p, m_p) == (hoje_d.year, hoje_d.month)
                    else date(a_p, m_p, 1)
                )
                upcoming_m = build_upcoming_expenses(
                    pac_p,
                    ano=a_p,
                    mes=m_p,
                    reference_date=ref_upcoming_dt,
                    privacidade=priv,
                )
                faixa_comp_m = construir_faixa_comparativa_dia_mobile(
                    cp_res,
                    rot_comp_abrev,
                    privacidade=priv,
                )
                blindagem_m = resumir_blindagem_mobile(pac_p.get("protecao_fluxo"))

                aba_controls = construir_aba_calendario_mobile(
                    ano=a_p,
                    mes=m_p,
                    weeks=weeks_m,
                    cells_by_iso=cells_by_iso_m,
                    insights=insights_m,
                    selected_day=selected_day_m,
                    upcoming=upcoming_m,
                    modo_calendario=modo_cal_ui,
                    camadas_ativas=st.camadas_ativas,
                    faixa_comparativa=faixa_comp_m,
                    rotulo_comp_abrev=rot_comp_abrev,
                    serie_curva_atual=serie_curva_atual,
                    serie_curva_comp=serie_curva_comp,
                    rotulo_atual_curto=rot_atual_curto,
                    rotulo_comp_curto=rot_comp_curto,
                    blindagem_resumo=blindagem_m,
                    blindagem_expandida=st.blindagem_expandida,
                    mostrar_todas_proximas=mostrar_todas_proximas[0],
                    hoje_ref=hoje_d,
                    on_modo_change=_on_cal_modo_change,
                    on_layer_toggle=_on_layer_toggle,
                    on_abrir_comparacao=_abrir_picker_comparacao_mobile,
                    on_day_click=_on_mobile_day_click,
                    on_lancar_dia=lambda iso_d: _abrir_lancamento_com_prefill(prefill={"data": iso_d}),
                    on_ver_relatorios_dia=lambda iso_d: _navegar_drilldown("dia", data_iso=iso_d),
                    on_toggle_blindagem=_on_toggle_blindagem,
                    on_upcoming_click=_on_mobile_day_click,
                    on_ver_todas_proximas=_on_toggle_mostrar_todas_proximas,
                    is_dark=is_dark_m,
                    privacy_hidden=priv,
                )

            container_raiz.controls = [hero_mobile, seg_tabs, *aba_controls]
        else:
            # Componentes Desktop (inalterados)
            banner_blindagem = construir_banner_blindagem_analises(
                pac_p.get("protecao_fluxo"),
                expanded=st.blindagem_expandida,
                on_toggle=_on_toggle_blindagem,
                page_ou_dark=page,
                privacy_hidden=priv,
                mobile=False,
            )

            card_calendario = construir_card_calendario_analises(
                mes=m_p,
                ano=a_p,
                dias_lista=pac_p.get("dias") or [],
                faturas_lista=pac_p.get("cartoes_faturas") or faturas,
                dia_selecionado=dia_sel_iso,
                modo_calendario=modo_cal_ui,
                camadas_ativas=camadas_dict,
                checkpoint_info=cp_res,
                rodape_comparativo=rodape_res,
                serie_curva_atual=serie_curva_atual,
                serie_curva_comp=serie_curva_comp,
                rotulo_atual_curto=rot_atual_curto,
                rotulo_comp_curto=rot_comp_curto,
                on_modo_change=_on_cal_modo_change,
                on_layer_toggle=_on_layer_toggle,
                on_hoje_click=_on_hoje_click,
                on_day_click=_on_day_click,
                on_ver_detalhes=_abrir_modal_dia_atual,
                on_lancar_dia=lambda iso_d: _abrir_lancamento_com_prefill(prefill={"data": iso_d}),
                hoje_ref=hoje_d,
                page_ou_dark=page,
                privacy_hidden=priv,
                mobile=False,
            )

            card_categorias = construir_card_raio_x_categorias(
                categorias=cats_res.get("categorias") or [],
                total=float(cats_res.get("total_geral") or 0.0),
                tipo_ativo=st.categorias_tipo,
                modo_lista=st.categorias_visao,
                categoria_expandida_id=st.categoria_expandida_id,
                mostrar_todas=mostrar_todas_cats[0],
                rotulo_comp_curto=rot_comp_curto,
                on_tipo_change=_on_cat_tipo_change,
                on_modo_change=_on_cat_modo_change,
                on_toggle_categoria=_on_toggle_cat_accordion,
                on_ver_tudo_categoria=lambda cid, tp: _navegar_drilldown("categoria", categoria_id=cid, tipo=tp),
                on_toggle_mostrar_todas=_on_toggle_mostrar_todas_cats,
                page_ou_dark=page,
                privacy_hidden=priv,
            )

            card_credito = construir_card_raio_x_credito(
                total_a_vista=float(cred_res.get("total_a_vista") or 0.0),
                total_parcelado=float(cred_res.get("total_parcelado") or 0.0),
                pct_a_vista=float(cred_res.get("pct_a_vista") or 0.0),
                pct_parcelado=float(cred_res.get("pct_parcelado") or 0.0),
                cartoes_faturas=cred_res.get("cartoes_ativos") or [],
                on_ver_todos=lambda: _navegar_drilldown("credito_todos"),
                on_click_cartao=lambda cid: _navegar_drilldown("cartao", cartao_id=cid),
                page_ou_dark=page,
                privacy_hidden=priv,
                max_cartoes=4,
            )

            card_potes = construir_card_seis_potes_analises(
                potes=potes_ritmo.get("potes") or [],
                subtitulo_ritmo=str(potes_ritmo.get("subtitulo") or ""),
                pct_mes_decorrido=potes_ritmo.get("pct_mes_decorrido"),
                mostrar_marcador_hoje=bool(potes_ritmo.get("mostrar_marcador_hoje")),
                dia_hoje_label=potes_ritmo.get("dia_hoje"),
                rotulo_comp_curto=rot_comp_abrev,
                on_ajustar_metas=lambda: navegar(page, ROTA_POTES),
                on_click_pote=lambda pid: _navegar_drilldown("pote", pote_id=pid),
                page_ou_dark=page,
                privacy_hidden=priv,
                mobile=False,
            )

            opcoes_comp_raw = listar_opcoes_mes_comparacao(st.mes_principal, quantidade=12)
            opcoes_dd = [(str(o["chave"]), str(o["label"])) for o in opcoes_comp_raw]
            chave_comp_atual = (
                f"{st.mes_comparacao[0]:04d}-{st.mes_comparacao[1]:02d}"
                if tem_comp
                else None
            )

            control_bar = construir_barra_controle_analises(
                modo_saldo=modo_saldo_ui,
                saldo_contas=saldo_contas,
                mes_comparacao=chave_comp_atual,
                opcoes_comparacao=opcoes_dd,
                on_modo_saldo_change=_on_modo_saldo_change,
                on_comparacao_change=_on_comparacao_change,
                page_ou_dark=page,
                privacy_hidden=priv,
            )

            kpis_row = construir_kpis_analises(
                receitas=float(kpis_res["receitas"]["valor"]),
                despesas=float(kpis_res["despesas"]["valor"]),
                resultado_liquido=float(kpis_res["resultado_liquido"]["valor"]),
                comprometimento_pct=float(kpis_res["comprometimento"]["pct"]),
                dias_entrada=int(kpis_res["receitas"]["dias"]),
                dias_saida=int(kpis_res["despesas"]["dias"]),
                modo_saldo=modo_saldo_ui,
                saldo_contas=saldo_contas,
                delta_receitas_pct=kpis_res["receitas"]["delta"],
                delta_despesas_pct=kpis_res["despesas"]["delta"],
                delta_resultado_pct=kpis_res["resultado_liquido"]["delta"],
                delta_comprometimento_pp=kpis_res["comprometimento"]["delta_pp"],
                rotulo_comp_curto=rot_comp_abrev,
                on_click_receitas=lambda: _navegar_drilldown("kpi_receitas"),
                on_click_despesas=lambda: _navegar_drilldown("kpi_despesas"),
                on_click_resultado=lambda: _navegar_drilldown("kpi_resultado"),
                page_ou_dark=page,
                privacy_hidden=priv,
            )

            # Grade Assimétrica Principal (~65% Esquerda / ~35% Direita)
            grade_assimetrica = ft.ResponsiveRow(
                data="analises_main_grid",
                columns=12,
                spacing=16,
                run_spacing=16,
                controls=[
                    ft.Container(
                        col={"xs": 12, "lg": 8},
                        content=card_calendario,
                    ),
                    ft.Container(
                        col={"xs": 12, "lg": 4},
                        content=ft.Column(
                            spacing=16,
                            tight=True,
                            controls=[card_categorias, card_credito],
                        ),
                    ),
                ],
            )

            container_raiz.controls = [
                control_bar,
                kpis_row,
                banner_blindagem,
                grade_assimetrica,
                card_potes,
            ]

        if atualizar_ui:
            try:
                container_raiz.update()
            except Exception:
                try:
                    page.update()
                except Exception:
                    pass

    def carregar_dados(inicial: bool = False) -> None:
        st = state_ref[0]
        loop_c = getattr(page, "loop", None)
        eh_loop = (
            isinstance(loop_c, asyncio.AbstractEventLoop)
            and loop_c.is_running()
            and hasattr(page, "run_task")
        )
        if eh_loop:
            if inicial and not dados.get("pacote_atual"):
                _renderizar(atualizar_ui=False)
            tok = nav_guard.capturar(page)

            async def _carregar_async():
                try:
                    res = await asyncio.to_thread(_buscar_dados_completos_sync, st)
                    if not nav_guard.vigente(page, tok):
                        return
                    dados.update(res)
                    _renderizar(atualizar_ui=True)
                except Exception as ex:
                    if not nav_guard.vigente(page, tok):
                        return
                    mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar análises. Tente novamente."), "erro")

            page.run_task(_carregar_async)
            return

        try:
            res = _buscar_dados_completos_sync(st)
            dados.update(res)
            _renderizar(atualizar_ui=not inicial)
        except Exception as ex:
            _renderizar(atualizar_ui=not inicial)
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar análises. Tente novamente."), "erro")

    def _ao_mutar_dados() -> None:
        _invalidar_caches()
        carregar_dados(inicial=False)

    def _on_mes_ano_change(m: int, a: int) -> None:
        st_ant = state_ref[0]
        state_ref[0] = criar_estado_analises(
            int(a),
            int(m),
            hoje=hoje_d,
            modo_calculo=st_ant.modo_calculo,
        )
        mostrar_todas_cats[0] = False
        mostrar_todas_proximas[0] = False
        carregar_dados(inicial=False)

    def _on_periodo_change(_d_ini: str, _d_fim: str, m: int, a: int) -> None:
        _on_mes_ano_change(m, a)

    def _on_perfil_change(_novo_membro_id=None) -> None:
        _invalidar_caches()
        carregar_dados(inicial=False)

    def _on_privacy_change(novo_oculto: bool | None = None) -> None:
        privacy_ref[0] = (
            bool(obter_modo_privacidade(page))
            if novo_oculto is None
            else bool(novo_oculto)
        )
        _renderizar(atualizar_ui=True)

    def _on_pull_refresh() -> None:
        _invalidar_caches()
        carregar_dados(inicial=False)

    carregar_dados(inicial=True)

    conteudo_final: ft.Control = (
        ft.Container(
            data="analises_mobile_body_padding",
            padding=pad(bottom=104),
            content=container_raiz,
        )
        if mobile
        else ft.Container(
            alignment=ft.Alignment(0, -1),
            content=ft.Container(
                width=1260,
                content=container_raiz,
            ),
        )
    )

    view = criar_shell(
        page,
        rota_ativa=ROTA_ANALISES,
        titulo="Análises",
        conteudo=conteudo_final,
        on_mes_ano_change=_on_mes_ano_change,
        on_periodo_change=_on_periodo_change,
        on_perfil_change=_on_perfil_change,
        on_privacy_change=_on_privacy_change,
        on_lancamento_saved=_ao_mutar_dados,
        on_refresh=_on_pull_refresh if mobile else None,
        on_hoje_click=_on_hoje_click if mobile else None,
    )

    if mobile:
        # Oculta barra de rolagem cinza lateral no Mobile (ScrollMode.HIDDEN) mantendo PTR e spacer >= 104
        def _aplicar_scroll_hidden(ctrl: Any) -> bool:
            if isinstance(ctrl, ft.Column) and getattr(ctrl, "scroll", None) is not None:
                ctrl.scroll = ft.ScrollMode.HIDDEN
                return True
            sub = getattr(ctrl, "content", None)
            if isinstance(sub, ft.Control) and _aplicar_scroll_hidden(sub):
                return True
            for ch in (getattr(ctrl, "controls", None) or []):
                if isinstance(ch, ft.Control) and _aplicar_scroll_hidden(ch):
                    return True
            return False

        for vc in (view.controls or []):
            if _aplicar_scroll_hidden(vc):
                break

    # Alternância limpa Mobile (<1024px) <-> Desktop (>=1024px) em resize
    _tok_view = nav_guard.capturar(page)
    _prev_on_resize = getattr(page, "on_resize", None)

    def _on_resize_analises(e=None) -> None:
        if callable(_prev_on_resize):
            try:
                _prev_on_resize(e)
            except Exception:
                pass
        if nav_guard.vigente(page, _tok_view):
            agora_mobile = is_mobile_contas_cartoes(page)
            if agora_mobile != mobile:
                fn_reb = getattr(page, "_reconstruir_rota", None)
                if callable(fn_reb):
                    try:
                        fn_reb(forcar_rebuild=True)
                    except Exception:
                        pass

    try:
        page.on_resize = _on_resize_analises
    except Exception:
        pass

    view._dembase_refresh = carregar_dados
    view._analises_state_ref = state_ref
    if mobile:
        ctrl_proxy = _MobileControllerProxy(
            state_ref=state_ref,
            aba_ref=aba_mobile_ref,
            privacy_ref=privacy_ref,
            root=container_raiz,
        )
        view._analises_mobile_controller = ctrl_proxy
        view._calendario_mobile_controller = ctrl_proxy
    else:
        view._analises_mobile_controller = None
        view._calendario_mobile_controller = None
    return view


def criar_view_calendario(page: ft.Page, match: Any = None) -> ft.View:
    """Alias retrocompatível da rota `/calendario` delegando para `Análises`."""
    return criar_view_analises(page, match=match)
