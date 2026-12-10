"""
=============================================================================
DemBase v3 — views/relatorios/hub_view.py  (Flet 1.0.1)
Central de Relatórios (/relatorios).
- Exibe os 4 KPIs consolidados do período (100% clicáveis)
- Renderiza dinamicamente o Catálogo de Relatórios (RELATORIOS_CATALOGO)
- Exibe painéis interativos de Categorias, Regra 50/30/20 e Balanço 6 Meses
=============================================================================
"""
from __future__ import annotations
import asyncio
import calendar
from datetime import date
import unicodedata
import flet as ft
from core import theme as T
from core.theme import pad, borda, mostrar_feedback
from core.constants import formatar_moeda, formatar_data_br
from core.responsive import is_mobile
from core.periodo import obter_estado_periodo_atual, atualizar_datas_periodo_global
from core.report_context import ReportContext
from core.nav import (
    ir_contas,
    ir_cartoes,
    ir_relatorio_lancamentos,
    ir_relatorio_categoria,
    ir_relatorio_regra,
    ir_relatorio_fluxo,
)
from views.shell_view import criar_shell, ROTA_RELATORIOS
from views.relatorios_view import (
    formatar_rotulo_filtro_inicial,
    ler_filtro_inicial_relatorio,
    limpar_filtro_inicial_relatorio,
)
from views.widgets.clickable_card import clickable_card, kpi_clicavel
from views.relatorios.registry import RELATORIOS_CATALOGO
import services.supabase_client as db


def _norm_texto_filtro(valor: str | None) -> str:
    s = str(valor or "").strip().lower()
    return "".join(
        ch for ch in unicodedata.normalize("NFD", s)
        if unicodedata.category(ch) != "Mn"
    )


def criar_view_hub_relatorios(
    page: ft.Page,
    match: dict | None = None,
    ctx: ReportContext | None = None,
) -> ft.View:
    mobile = is_mobile(page)
    est_p = obter_estado_periodo_atual(page)

    periodo_original = {
        "mes": est_p["mes"],
        "ano": est_p["ano"],
        "data_inicio": est_p["data_inicio"].isoformat(),
        "data_fim": est_p["data_fim"].isoformat(),
    }

    filtro_inicial_sessao = ler_filtro_inicial_relatorio(page, consumir=True)
    filtro_ativo: list[dict | None] = [filtro_inicial_sessao]

    mes_ini = est_p["mes"]
    ano_ini = est_p["ano"]
    d_ini_ini = est_p["data_inicio"].isoformat()
    d_fim_ini = est_p["data_fim"].isoformat()
    if filtro_inicial_sessao and filtro_inicial_sessao.get("mes") and filtro_inicial_sessao.get("ano"):
        m_f = int(filtro_inicial_sessao["mes"])
        a_f = int(filtro_inicial_sessao["ano"])
        ult_f = calendar.monthrange(a_f, m_f)[1]
        mes_ini = m_f
        ano_ini = a_f
        d_ini_ini = date(a_f, m_f, 1).isoformat()
        d_fim_ini = date(a_f, m_f, ult_f).isoformat()

    mes_sel = [mes_ini]
    ano_sel = [ano_ini]
    data_ini_sel = [d_ini_ini]
    data_fim_sel = [d_fim_ini]

    spinner = ft.ProgressRing(color=T.PRIMARY, width=20, height=20, stroke_width=2.2, visible=False)

    tam_kpi = 15 if mobile else 18
    txt_rec_mes       = ft.Text("R$ 0,00", color=T.RECEITA, size=tam_kpi, weight=ft.FontWeight.BOLD, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    txt_desp_mes      = ft.Text("R$ 0,00", color=T.DESPESA, size=tam_kpi, weight=ft.FontWeight.BOLD, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    txt_saldo_mes     = ft.Text("R$ 0,00", color=T.SALDO,   size=tam_kpi, weight=ft.FontWeight.BOLD, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    txt_taxa_poupanca = ft.Text("0.0%",   color=T.PRIMARY, size=tam_kpi, weight=ft.FontWeight.BOLD, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    txt_sub_periodo   = ft.Text(
        f"Período analisado: {formatar_data_br(data_ini_sel[0])} a {formatar_data_br(data_fim_sel[0])}",
        color=T.TEXT_MUTED,
        size=12,
    )
    txt_titulo_cat = ft.Text(
        "Receitas por Categoria"
        if (filtro_inicial_sessao and filtro_inicial_sessao.get("tipo") == "receita")
        else "Despesas por Categoria",
        color=T.TEXT_PRIMARY,
        size=14.5,
        weight=ft.FontWeight.BOLD,
    )
    txt_pilula_filtro = ft.Text(
        f"Filtro: {formatar_rotulo_filtro_inicial(filtro_inicial_sessao)}" if filtro_inicial_sessao else "",
        color=T.TEXT_PRIMARY,
        size=12,
        weight=ft.FontWeight.W_600,
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    view_ref: list[ft.View | None] = [None]

    col_categorias  = ft.Column(spacing=8, controls=[])
    col_regra5030   = ft.Column(spacing=10, controls=[])
    col_emprestimos = ft.Column(spacing=10, controls=[])
    col_balanco     = ft.Column(spacing=8, controls=[])

    def _safe_update():
        try:
            page.update()
        except Exception:
            pass

    def _acionar_card_catalogo(item_cat: dict):
        cid = item_cat["id"]
        if cid == "lancamentos_gerais":
            ir_relatorio_lancamentos(page, origem="relatorios")
        elif cid == "receitas_periodo":
            ir_relatorio_lancamentos(page, tipo="Receita", origem="relatorios")
        elif cid == "despesas_periodo":
            ir_relatorio_lancamentos(page, tipo="Despesa", origem="relatorios")
        elif cid == "extrato_contas":
            ir_contas(page)
        elif cid == "faturas_cartoes":
            ir_cartoes(page)
        elif cid in ("potes_financeiros", "regra_5030"):
            ir_relatorio_lancamentos(page, tipo="Despesa", origem="relatorios")
        elif cid == "fluxo_mensal":
            ir_relatorio_fluxo(page)
        else:
            ir_relatorio_lancamentos(page, origem="relatorios")

    # ── Catálogo Modular de Relatórios (Grid Clicável) ────────────────────────
    cards_catalogo = []
    for item in RELATORIOS_CATALOGO:
        cor_item = item["cor"]
        cards_catalogo.append(
            clickable_card(
                col=item.get("col", {"xs": 12, "sm": 6, "md": 4}),
                cor_hover=cor_item,
                padding=pad(all_=14 if mobile else 16),
                on_click=lambda _, it=item: _acionar_card_catalogo(it),
                content=ft.Row(
                    spacing=12,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            content=ft.Icon(item["icone"], color=cor_item, size=22),
                            bgcolor=T.cor_com_opacidade(cor_item, 0.12),
                            border_radius=12,
                            padding=pad(all_=10),
                        ),
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    item["titulo"],
                                    color=T.TEXT_PRIMARY,
                                    size=13.5,
                                    weight=ft.FontWeight.BOLD,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    item["subtitulo"],
                                    color=T.TEXT_MUTED,
                                    size=11,
                                    max_lines=2,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                        ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, color=cor_item, size=18),
                    ],
                ),
            )
        )

    grid_catalogo = ft.ResponsiveRow(spacing=12, run_spacing=12, controls=cards_catalogo)

    async def _carregar_async(
        d_ini: str | None = None,
        d_fim: str | None = None,
        mes: int | None = None,
        ano: int | None = None,
        inicial: bool = False,
    ):
        di = d_ini or data_ini_sel[0]
        df = d_fim or data_fim_sel[0]
        m = mes or mes_sel[0]
        a = ano or ano_sel[0]

        data_ini_sel[0] = di
        data_fim_sel[0] = df
        mes_sel[0] = m
        ano_sel[0] = a

        txt_sub_periodo.value = f"Período analisado: {formatar_data_br(di)} a {formatar_data_br(df)}"

        if not inicial:
            spinner.visible = True
            _safe_update()

        try:
            pacote = await db.obter_dashboard_periodo_async(di, df)
            overview = pacote.get("overview") if isinstance(pacote, dict) else None
            if not overview:
                overview = await db.obter_overview_dashboard_async(m, a, data_inicio=di, data_fim=df)

            rec  = float(overview.get("receitas", 0) or 0)
            desp = float(overview.get("despesas", 0) or 0)
            saldo = rec - desp
            taxa_poup = ((saldo / rec) * 100) if rec > 0 else 0.0

            txt_rec_mes.value       = formatar_moeda(rec)
            txt_desp_mes.value      = formatar_moeda(desp)
            txt_saldo_mes.value     = formatar_moeda(saldo)
            txt_saldo_mes.color     = T.RECEITA if saldo >= 0 else T.DESPESA
            txt_taxa_poupanca.value = f"{taxa_poup:.1f}%"
            txt_taxa_poupanca.color = T.RECEITA if taxa_poup >= 20 else (T.WARNING if taxa_poup >= 0 else T.DESPESA)

            f_at = filtro_ativo[0]
            eh_rec_filtro = bool(f_at and f_at.get("tipo") == "receita")
            txt_titulo_cat.value = "Receitas por Categoria" if eh_rec_filtro else "Despesas por Categoria"
            if eh_rec_filtro:
                bloco_cat = (
                    pacote.get("receitas_por_categoria")
                    if isinstance(pacote, dict) and "receitas_por_categoria" in pacote
                    else []
                )
                _popular_categorias(bloco_cat, rec)
            else:
                bloco_cat = (
                    pacote.get("despesas_por_categoria")
                    if isinstance(pacote, dict) and "despesas_por_categoria" in pacote
                    else await db.obter_despesas_por_categoria_async(m, a, data_inicio=di, data_fim=df)
                )
                _popular_categorias(bloco_cat, desp)

            resumo_potes = await db.obter_resumo_potes_async(di, df)
            _popular_potes(resumo_potes)

            try:
                fn_emp_async = getattr(db, "obter_resumo_emprestimos_relatorio_async", None)
                fn_emp_sync = getattr(db, "obter_resumo_emprestimos_relatorio", None)
                if callable(fn_emp_async):
                    dados_emp = await fn_emp_async(di, df)
                elif callable(fn_emp_sync):
                    dados_emp = await asyncio.to_thread(fn_emp_sync, di, df)
                else:
                    dados_emp = {}
            except Exception:
                dados_emp = {}
            _popular_emprestimos(dados_emp)

            dados_bal = await db.obter_balanco_6_meses_async()
            _popular_balanco_semestral(dados_bal)

            secao_analitica_loading.visible = False
            secao_analitica_conteudo.visible = True

        except Exception as ex:
            secao_analitica_loading.visible = False
            secao_analitica_conteudo.visible = True
            if not inicial:
                mostrar_feedback(page, f"Erro ao atualizar relatórios: {ex}", "erro")
        finally:
            spinner.visible = False
            _safe_update()

    def carregar(
        d_ini: str | None = None,
        d_fim: str | None = None,
        mes: int | None = None,
        ano: int | None = None,
        inicial: bool = False,
    ):
        try:
            page.run_task(_carregar_async, d_ini, d_fim, mes, ano, inicial)
        except Exception:
            import asyncio
            asyncio.create_task(_carregar_async(d_ini, d_fim, mes, ano, inicial))

    def _popular_categorias(dados_cat: dict | list, total_desp: float):
        col_categorias.controls.clear()
        lista = dados_cat.get("categorias", []) if isinstance(dados_cat, dict) else (dados_cat or [])
        f_at = filtro_ativo[0]
        tipo_label = "Receita" if (f_at and f_at.get("tipo") == "receita") else "Despesa"
        cat_filtro_nome = str(f_at.get("categoria") or "").strip() if f_at else ""
        cat_filtro_id = str(f_at.get("categoria_id") or "").strip() if f_at else ""

        if cat_filtro_nome or cat_filtro_id:
            alvo_norm = _norm_texto_filtro(cat_filtro_nome)
            filtrada = [
                it for it in lista
                if isinstance(it, dict) and (
                    (cat_filtro_id and str(it.get("categoria_id") or it.get("id") or "").strip() == cat_filtro_id)
                    or (alvo_norm and _norm_texto_filtro(it.get("categoria") or it.get("nome")) == alvo_norm)
                )
            ]
            if not filtrada and alvo_norm:
                filtrada = [
                    it for it in lista
                    if isinstance(it, dict) and alvo_norm in _norm_texto_filtro(it.get("categoria") or it.get("nome"))
                ]
            lista = filtrada

        if not lista:
            msg_vazio = (
                f"Nenhum lançamento encontrado para {cat_filtro_nome} neste período."
                if cat_filtro_nome
                else (
                    "Nenhuma receita registrada neste período."
                    if tipo_label == "Receita"
                    else "Nenhuma despesa registrada neste período."
                )
            )
            col_categorias.controls.append(
                ft.Container(
                    padding=pad(all_=20),
                    alignment=ft.Alignment(0, 0),
                    content=ft.Text(msg_vazio, color=T.TEXT_MUTED, size=12.5, text_align=ft.TextAlign.CENTER),
                )
            )
            return

        for item in lista[:8]:
            cid = item.get("categoria_id") or item.get("id")
            nome_cat = item.get("categoria") or item.get("nome", "Outros")
            total_cat = float(item.get("valor") or item.get("total") or 0)
            cor_cat   = item.get("cor") or T.PRIMARY
            perc = (total_cat / total_desp) if total_desp > 0 else 0.0
            progresso = min(1.0, max(0.0, perc))

            def _abrir_cat(_=None, cat_id=cid, tp=tipo_label):
                if cat_id:
                    ctx_cat = ReportContext.from_query(page).com(
                        data_inicio=data_ini_sel[0],
                        data_fim=data_fim_sel[0],
                        tipo=tp,
                        categoria_id=str(cat_id),
                        origem="relatorios",
                    )
                    ir_relatorio_categoria(page, str(cat_id), ctx_cat)
                else:
                    ir_relatorio_lancamentos(
                        page,
                        tipo=tp,
                        data_inicio=data_ini_sel[0],
                        data_fim=data_fim_sel[0],
                        origem="relatorios",
                    )

            col_categorias.controls.append(
                ft.Container(
                    padding=pad(h=12, v=8),
                    bgcolor=T.SURFACE_ALT,
                    border_radius=10,
                    on_click=_abrir_cat,
                    ink=True,
                    content=ft.Column(
                        spacing=5,
                        controls=[
                            ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                controls=[
                                    ft.Row(
                                        spacing=8,
                                        controls=[
                                            ft.Container(width=10, height=10, bgcolor=cor_cat, border_radius=5),
                                            ft.Text(nome_cat, color=T.TEXT_PRIMARY, size=13, weight=ft.FontWeight.W_600),
                                        ],
                                    ),
                                    ft.Row(
                                        spacing=8,
                                        controls=[
                                            ft.Text(f"{perc * 100:.1f}%", color=T.TEXT_MUTED, size=11.5),
                                            ft.Text(formatar_moeda(total_cat), color=T.TEXT_PRIMARY, size=13, weight=ft.FontWeight.BOLD),
                                            ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, color=T.TEXT_MUTED, size=15),
                                        ],
                                    ),
                                ],
                            ),
                            ft.ProgressBar(value=progresso, color=cor_cat, bgcolor=T.cor_com_opacidade(T.BORDER, 0.31), height=5, border_radius=3),
                        ],
                    ),
                )
            )

    def _popular_potes(resumo_dados: dict | None = None, di: str | None = None, df: str | None = None):
        col_regra5030.controls.clear()
        try:
            resumo = resumo_dados if isinstance(resumo_dados, dict) else db.obter_resumo_potes(di or data_ini_sel[0], df or data_fim_sel[0])
            potes = resumo.get("potes") or []
            if not potes:
                col_regra5030.controls.append(
                    ft.Text("Nenhum pote configurado.", color=T.TEXT_MUTED, size=12.5)
                )
                return

            for p in potes:
                nome = p.get("nome", "Pote")
                cor = p.get("cor") or T.PRIMARY
                gasto = float(p.get("gasto", 0) or 0)
                previsto = float(p.get("previsto", 0) or 0)
                pid = p.get("id")
                pct_meta = float(p.get("percentual", 0) or 0)
                progresso = min(1.0, max(0.0, gasto / previsto)) if previsto > 0 else (1.0 if gasto > 0 else 0.0)

                col_regra5030.controls.append(
                    ft.Container(
                        padding=pad(h=12, v=10),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=12,
                        on_click=(lambda _, pt_id=pid: ir_relatorio_lancamentos(page, tipo="Despesa", pote=pt_id, origem="relatorios")) if pid else None,
                        ink=bool(pid),
                        tooltip=f"Ver lançamentos do pote {nome}",
                        content=ft.Column(
                            spacing=5,
                            controls=[
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Row(
                                            spacing=8,
                                            controls=[
                                                ft.Container(width=10, height=10, bgcolor=cor, border_radius=5),
                                                ft.Text(f"{nome} ({pct_meta:.0f}%)", color=T.TEXT_PRIMARY, size=13, weight=ft.FontWeight.W_600),
                                            ],
                                        ),
                                        ft.Row(
                                            spacing=4,
                                            controls=[
                                                ft.Text(formatar_moeda(gasto), color=cor, size=12, weight=ft.FontWeight.BOLD),
                                                ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, color=T.TEXT_MUTED, size=16),
                                            ],
                                        ),
                                    ],
                                ),
                                ft.ProgressBar(value=progresso, color=cor, bgcolor=T.cor_com_opacidade(T.BORDER, 0.31), height=5, border_radius=3),
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Text(f"Gasto: {formatar_moeda(gasto)}", color=T.TEXT_MUTED, size=10.5),
                                        ft.Text(f"Previsto: {formatar_moeda(previsto)}", color=T.TEXT_MUTED, size=10.5),
                                    ],
                                ),
                            ],
                        ),
                    )
                )
        except Exception:
            col_regra5030.controls.append(
                ft.Text("Potes financeiros indisponíveis no momento.", color=T.TEXT_MUTED, size=12.5)
            )

    def _popular_emprestimos(dados_emp: dict | None = None):
        col_emprestimos.controls.clear()
        dados = dados_emp if isinstance(dados_emp, dict) else {}
        total_a_receber = float(
            dados.get("total_a_receber")
            if dados.get("total_a_receber") is not None
            else (dados.get("total_pendente") or 0.0)
        )
        total_recebido = float(
            dados.get("recebido_no_periodo")
            if dados.get("recebido_no_periodo") is not None
            else (
                dados.get("total_recebido_periodo")
                if dados.get("total_recebido_periodo") is not None
                else (dados.get("recebido_periodo") or dados.get("total_recebido") or 0.0)
            )
        )
        grupos = list(dados.get("pessoas") or dados.get("por_pessoa") or [])

        if not grupos and total_a_receber <= 0.005 and total_recebido <= 0.005:
            col_emprestimos.controls.append(
                ft.Container(
                    padding=pad(h=16, v=24),
                    alignment=ft.Alignment(0, 0),
                    bgcolor=T.SURFACE_ALT,
                    border_radius=12,
                    border=borda(1, T.BORDER),
                    content=ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=6,
                        controls=[
                            ft.Icon(ft.Icons.SWAP_HORIZ_ROUNDED, color=T.TEXT_MUTED, size=28),
                            ft.Text(
                                "Nenhum empréstimo a terceiros registrado",
                                color=T.TEXT_PRIMARY,
                                size=13,
                                weight=ft.FontWeight.W_600,
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.Text(
                                "Quando você marcar uma despesa como empréstimo, o saldo a receber e os reembolsos por pessoa aparecerão aqui.",
                                color=T.TEXT_MUTED,
                                size=11.5,
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ],
                    ),
                )
            )
            return

        # Resumo no topo: Total a Receber (em aberto) + Recebido no período
        resumo_row = ft.ResponsiveRow(
            spacing=10,
            run_spacing=10,
            controls=[
                ft.Container(
                    col={"xs": 12, "sm": 6},
                    padding=pad(h=12, v=10),
                    bgcolor=T.cor_com_opacidade(T.INFO, 0.08),
                    border_radius=10,
                    border=borda(1, T.cor_com_opacidade(T.INFO, 0.25)),
                    content=ft.Column(
                        spacing=2,
                        controls=[
                            ft.Text("Total a Receber (em aberto)", color=T.TEXT_MUTED, size=11, weight=ft.FontWeight.W_600),
                            ft.Text(formatar_moeda(total_a_receber), color=T.INFO, size=16, weight=ft.FontWeight.BOLD),
                        ],
                    ),
                ),
                ft.Container(
                    col={"xs": 12, "sm": 6},
                    padding=pad(h=12, v=10),
                    bgcolor=T.cor_com_opacidade(T.RECEITA, 0.08),
                    border_radius=10,
                    border=borda(1, T.cor_com_opacidade(T.RECEITA, 0.25)),
                    content=ft.Column(
                        spacing=2,
                        controls=[
                            ft.Text("Recebido no período", color=T.TEXT_MUTED, size=11, weight=ft.FontWeight.W_600),
                            ft.Text(formatar_moeda(total_recebido), color=T.RECEITA, size=16, weight=ft.FontWeight.BOLD),
                        ],
                    ),
                ),
            ],
        )
        col_emprestimos.controls.append(resumo_row)

        if not grupos:
            col_emprestimos.controls.append(
                ft.Text("Nenhum reembolso pendente em aberto no momento.", color=T.TEXT_MUTED, size=12)
            )
            return

        for grupo in grupos:
            if not isinstance(grupo, dict):
                continue
            pessoa = str(grupo.get("pessoa") or grupo.get("emprestimo_pessoa") or "Terceiro").strip() or "Terceiro"
            pend_val = float(
                grupo.get("total_pendente")
                if grupo.get("total_pendente") is not None
                else (grupo.get("pendente") or 0.0)
            )
            prox_raw = str(grupo.get("proxima_data") or grupo.get("proximo_vencimento") or "")[:10]
            prox_br_raw = str(grupo.get("proxima_data_br") or "").strip()
            prox_curta = prox_br_raw[:5] if len(prox_br_raw) >= 5 else (formatar_data_br(prox_raw)[:5] if len(prox_raw) == 10 else "")
            itens_abertos = list(
                grupo.get("itens_abertos")
                or grupo.get("itens_em_aberto")
                or grupo.get("pendentes")
                or grupo.get("itens")
                or []
            )

            sub_txt = f"{formatar_moeda(pend_val)} pendente" + (f" · Próx.: {prox_curta}" if prox_curta else "")

            icone_expand = ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, color=T.TEXT_MUTED, size=18)
            linhas_itens: list[ft.Control] = []
            for it in itens_abertos:
                if not isinstance(it, dict):
                    continue
                desc_it = str(it.get("descricao") or f"Reembolso · {pessoa}").strip()
                dt_it_raw = str(it.get("data_vencimento") or it.get("data") or "")[:10]
                dt_it_br = formatar_data_br(dt_it_raw) if len(dt_it_raw) == 10 else "—"
                val_it = float(it.get("valor") or 0.0)
                linhas_itens.append(
                    ft.Container(
                        padding=pad(h=10, v=7),
                        bgcolor=T.SURFACE,
                        border_radius=8,
                        border=borda(1, T.BORDER),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=8,
                            controls=[
                                ft.Column(
                                    spacing=1,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            desc_it,
                                            color=T.TEXT_PRIMARY,
                                            size=12,
                                            weight=ft.FontWeight.W_600,
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Text(f"Previsto: {dt_it_br}", color=T.TEXT_MUTED, size=10.5),
                                    ],
                                ),
                                ft.Text(
                                    formatar_moeda(val_it),
                                    color=T.INFO,
                                    size=12.5,
                                    weight=ft.FontWeight.BOLD,
                                ),
                            ],
                        ),
                    )
                )

            col_detalhes = ft.Column(
                spacing=6,
                visible=False,
                controls=linhas_itens or [
                    ft.Text("Sem lançamentos detalhados em aberto.", color=T.TEXT_MUTED, size=11)
                ],
            )

            def _toggle_pessoa(_=None, det=col_detalhes, ic=icone_expand):
                det.visible = not det.visible
                ic.icon = ft.Icons.EXPAND_MORE_ROUNDED if det.visible else ft.Icons.CHEVRON_RIGHT_ROUNDED
                _safe_update()

            col_emprestimos.controls.append(
                ft.Container(
                    padding=pad(h=12, v=10),
                    bgcolor=T.SURFACE_ALT,
                    border_radius=12,
                    border=borda(1, T.BORDER),
                    content=ft.Column(
                        spacing=8,
                        controls=[
                            ft.Container(
                                ink=True,
                                on_click=_toggle_pessoa,
                                content=ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    spacing=8,
                                    controls=[
                                        ft.Row(
                                            spacing=8,
                                            expand=True,
                                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                            controls=[
                                                ft.Container(
                                                    width=30,
                                                    height=30,
                                                    border_radius=8,
                                                    bgcolor=T.cor_com_opacidade(T.INFO, 0.12),
                                                    alignment=ft.Alignment(0, 0),
                                                    content=ft.Icon(ft.Icons.PERSON_ROUNDED, color=T.INFO, size=16),
                                                ),
                                                ft.Column(
                                                    spacing=1,
                                                    expand=True,
                                                    controls=[
                                                        ft.Text(
                                                            f"{pessoa} — {sub_txt}",
                                                            color=T.TEXT_PRIMARY,
                                                            size=12.5,
                                                            weight=ft.FontWeight.W_600,
                                                            max_lines=2,
                                                            overflow=ft.TextOverflow.ELLIPSIS,
                                                        ),
                                                        ft.Text(
                                                            f"{len(itens_abertos)} lançamento(s) em aberto · toque para ver",
                                                            color=T.TEXT_MUTED,
                                                            size=10.5,
                                                        ),
                                                    ],
                                                ),
                                            ],
                                        ),
                                        icone_expand,
                                    ],
                                ),
                            ),
                            col_detalhes,
                        ],
                    ),
                )
            )

    def _popular_balanco_semestral(dados_bal: list | None = None):
        col_balanco.controls.clear()
        try:
            itens_bal = dados_bal if isinstance(dados_bal, list) else db.obter_balanco_6_meses()
            if not itens_bal:
                col_balanco.controls.append(
                    ft.Text("Sem histórico de 6 meses no momento.", color=T.TEXT_MUTED, size=12.5)
                )
                return

            for item in dados_bal:
                mm = int(item.get("mes", 0) or 0)
                aa = int(item.get("ano", 0) or 0)
                label_mes = item.get("label") or f"{mm:02d}/{aa}"
                r = float(item.get("receitas", 0) or 0)
                d = float(item.get("despesas", 0) or 0)
                s = float(item.get("saldo", r - d) or 0)

                maior_valor = max(r, d, 1.0)
                prop_rec  = min(1.0, r / maior_valor)
                prop_desp = min(1.0, d / maior_valor)

                def _abrir_mes(_=None, mes_i=mm, ano_i=aa):
                    if 1 <= mes_i <= 12 and ano_i >= 2000:
                        d1 = date(ano_i, mes_i, 1)
                        d2 = date(ano_i, mes_i, calendar.monthrange(ano_i, mes_i)[1])
                        ir_relatorio_lancamentos(
                            page,
                            ctx=ReportContext(data_inicio=d1, data_fim=d2, origem="relatorios"),
                        )
                    else:
                        ir_relatorio_fluxo(page)

                col_balanco.controls.append(
                    ft.Container(
                        padding=pad(all_=12),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=10,
                        on_click=_abrir_mes,
                        ink=True,
                        content=ft.Column(
                            spacing=6,
                            controls=[
                                ft.Row(
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    controls=[
                                        ft.Row(
                                            spacing=4,
                                            controls=[
                                                ft.Text(label_mes, color=T.TEXT_PRIMARY, size=13, weight=ft.FontWeight.BOLD),
                                                ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, color=T.TEXT_MUTED, size=15),
                                            ],
                                        ),
                                        ft.Text(
                                            f"Saldo: {formatar_moeda(s)}",
                                            color=T.RECEITA if s >= 0 else T.DESPESA,
                                            size=12.5,
                                            weight=ft.FontWeight.BOLD,
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=8,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Text("Receitas", size=11, color=T.TEXT_MUTED, width=62),
                                        ft.ProgressBar(value=prop_rec, color=T.RECEITA, bgcolor=T.cor_com_opacidade(T.BORDER, 0.31), height=5, expand=True),
                                        ft.Text(formatar_moeda(r), size=11, color=T.RECEITA, width=90, text_align=ft.TextAlign.RIGHT),
                                    ],
                                ),
                                ft.Row(
                                    spacing=8,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Text("Despesas", size=11, color=T.TEXT_MUTED, width=62),
                                        ft.ProgressBar(value=prop_desp, color=T.DESPESA, bgcolor=T.cor_com_opacidade(T.BORDER, 0.31), height=5, expand=True),
                                        ft.Text(formatar_moeda(d), size=11, color=T.DESPESA, width=90, text_align=ft.TextAlign.RIGHT),
                                    ],
                                ),
                            ],
                        ),
                    )
                )
        except Exception:
            col_balanco.controls.append(
                ft.Text("Sem histórico de 6 meses no momento.", color=T.TEXT_MUTED, size=12.5)
            )

    # ── KPIs Topo Clicáveis (2x2 no Mobile, 1x4 no Desktop) ───────────────────
    kpis_topo = ft.ResponsiveRow(
        spacing=8 if mobile else 12,
        run_spacing=8 if mobile else 12,
        controls=[
            kpi_clicavel(
                titulo="Receitas no Período",
                valor_control=txt_rec_mes,
                subtitulo="Extrato de receitas",
                icone=ft.Icons.ARROW_UPWARD_ROUNDED,
                cor=T.RECEITA,
                col={"xs": 6, "sm": 6, "md": 3},
                mobile=mobile,
                compacto=mobile,
                on_click=lambda _: ir_relatorio_lancamentos(page, tipo="Receita", origem="relatorios"),
            ),
            kpi_clicavel(
                titulo="Despesas no Período",
                valor_control=txt_desp_mes,
                subtitulo="Extrato de despesas",
                icone=ft.Icons.ARROW_DOWNWARD_ROUNDED,
                cor=T.DESPESA,
                col={"xs": 6, "sm": 6, "md": 3},
                mobile=mobile,
                compacto=mobile,
                on_click=lambda _: ir_relatorio_lancamentos(page, tipo="Despesa", origem="relatorios"),
            ),
            kpi_clicavel(
                titulo="Resultado Líquido",
                valor_control=txt_saldo_mes,
                subtitulo="Extrato completo",
                icone=ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED,
                cor=T.SALDO,
                col={"xs": 6, "sm": 6, "md": 3},
                mobile=mobile,
                compacto=mobile,
                on_click=lambda _: ir_relatorio_lancamentos(page, origem="relatorios"),
            ),
            kpi_clicavel(
                titulo="Taxa de Poupança",
                valor_control=txt_taxa_poupanca,
                subtitulo="Pilar Investimento",
                icone=ft.Icons.SAVINGS_ROUNDED,
                cor=T.PRIMARY,
                col={"xs": 6, "sm": 6, "md": 3},
                mobile=mobile,
                compacto=mobile,
                on_click=lambda _: ir_relatorio_regra(page, "Investimento"),
            ),
        ],
    )

    # ── Painéis Analíticos Clicáveis ──────────────────────────────────────────
    secao_cat = ft.Container(
        col={"xs": 12, "md": 6},
        padding=pad(all_=18),
        bgcolor=T.SURFACE,
        border_radius=16,
        border=borda(),
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        txt_titulo_cat,
                        ft.TextButton(
                            content=ft.Text("Ver todas →", color=T.PRIMARY, size=11.5, weight=ft.FontWeight.W_600),
                            on_click=lambda _: ir_relatorio_lancamentos(
                                page,
                                tipo="Receita" if (filtro_ativo[0] and filtro_ativo[0].get("tipo") == "receita") else "Despesa",
                                data_inicio=data_ini_sel[0],
                                data_fim=data_fim_sel[0],
                                origem="relatorios",
                            ),
                        ),
                    ],
                ),
                ft.Divider(color=T.BORDER, height=1),
                col_categorias,
            ],
        ),
    )

    secao_regra = ft.Container(
        col={"xs": 12, "md": 6},
        padding=pad(all_=18),
        bgcolor=T.SURFACE,
        border_radius=16,
        border=borda(),
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Row(
                            spacing=8,
                            controls=[
                                ft.Icon(ft.Icons.ALL_INBOX_ROUNDED, color="#6C5CE7", size=18),
                                ft.Text("6 Potes Financeiros", color=T.TEXT_PRIMARY, size=14.5, weight=ft.FontWeight.BOLD),
                            ],
                        ),
                        ft.TextButton(
                            content=ft.Text("Ver despesas →", color=T.PRIMARY, size=11.5, weight=ft.FontWeight.W_600),
                            on_click=lambda _: ir_relatorio_lancamentos(page, tipo="Despesa", origem="relatorios"),
                        ),
                    ],
                ),
                ft.Divider(color=T.BORDER, height=1),
                col_regra5030,
            ],
        ),
    )

    secao_emprestimos = ft.Container(
        col={"xs": 12},
        padding=pad(all_=18),
        bgcolor=T.SURFACE,
        border_radius=16,
        border=borda(),
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(
                            spacing=8,
                            controls=[
                                ft.Icon(ft.Icons.SWAP_HORIZ_ROUNDED, color=T.INFO, size=18),
                                ft.Text(
                                    "Empréstimos & Reembolsos",
                                    color=T.TEXT_PRIMARY,
                                    size=14.5,
                                    weight=ft.FontWeight.BOLD,
                                ),
                            ],
                        ),
                        ft.Text("Valores a receber de terceiros", color=T.TEXT_MUTED, size=11),
                    ],
                ),
                ft.Divider(color=T.BORDER, height=1),
                col_emprestimos,
            ],
        ),
    )

    secao_balanco = ft.Container(
        col={"xs": 12},
        padding=pad(all_=18),
        bgcolor=T.SURFACE,
        border_radius=16,
        border=borda(),
        content=ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    controls=[
                        ft.Text("Balanço dos Últimos 6 Meses", color=T.TEXT_PRIMARY, size=14.5, weight=ft.FontWeight.BOLD),
                        ft.TextButton(
                            content=ft.Text("Ver relatório mensal →", color=T.PRIMARY, size=11.5, weight=ft.FontWeight.W_600),
                            on_click=lambda _: ir_relatorio_fluxo(page),
                        ),
                    ],
                ),
                ft.Divider(color=T.BORDER, height=1),
                col_balanco,
            ],
        ),
    )

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Column(
                spacing=2,
                expand=True,
                controls=[
                    ft.Row(
                        spacing=8,
                        controls=[
                            ft.Text(
                                "Central de Relatórios",
                                color=T.TEXT_PRIMARY,
                                size=20 if mobile else 24,
                                weight=ft.FontWeight.BOLD,
                            ),
                            spinner,
                        ],
                    ),
                    txt_sub_periodo,
                ],
            ),
            ft.FilledButton(
                content=ft.Row(
                    spacing=6,
                    tight=True,
                    controls=[
                        ft.Icon(ft.Icons.RECEIPT_LONG_ROUNDED, color=ft.Colors.WHITE, size=16),
                        ft.Text(
                            "Extrato Geral",
                            color=ft.Colors.WHITE,
                            size=12.5,
                            weight=ft.FontWeight.W_600,
                        ),
                    ],
                ),
                style=ft.ButtonStyle(
                    bgcolor=T.PRIMARY,
                    shape=ft.RoundedRectangleBorder(radius=10),
                    padding=pad(h=14, v=10),
                ),
                on_click=lambda _: ir_relatorio_lancamentos(page, origem="relatorios"),
            ),
        ],
    )

    def on_periodo(d_ini: str, d_fim: str, m: int, a: int):
        atualizar_datas_periodo_global(page, d_ini, d_fim, m, a)
        carregar(d_ini=d_ini, d_fim=d_fim, mes=m, ano=a, inicial=False)

    def on_mes_ano(m: int, a: int):
        est = obter_estado_periodo_atual(page)
        carregar(
            d_ini=est["data_inicio"].isoformat(),
            d_fim=est["data_fim"].isoformat(),
            mes=m,
            ano=a,
            inicial=False,
        )

    secao_analitica_loading = ft.Container(
        alignment=ft.Alignment(0, 0),
        padding=pad(all_=50),
        content=ft.Column(
            spacing=12,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            alignment=ft.MainAxisAlignment.CENTER,
            controls=[
                ft.ProgressRing(color=T.PRIMARY, width=32, height=32, stroke_width=3),
                ft.Text("Carregando indicadores financeiros...", color=T.TEXT_MUTED, size=13, weight=ft.FontWeight.W_500),
            ],
        ),
        visible=True,
    )

    secao_analitica_conteudo = ft.Column(
        spacing=16,
        visible=False,
        controls=[
            kpis_topo,
            ft.ResponsiveRow(spacing=14, run_spacing=14, controls=[secao_cat, secao_regra]),
            secao_emprestimos,
            secao_balanco,
        ],
    )

    def _limpar_filtro_inicial(_=None):
        filtro_ativo[0] = None
        limpar_filtro_inicial_relatorio(page)
        pilula_filtro_host.visible = False
        txt_pilula_filtro.value = ""
        txt_titulo_cat.value = "Despesas por Categoria"
        if view_ref[0] is not None:
            view_ref[0].filtro_inicial_ativo = None
        carregar(
            d_ini=periodo_original["data_inicio"],
            d_fim=periodo_original["data_fim"],
            mes=periodo_original["mes"],
            ano=periodo_original["ano"],
            inicial=False,
        )

    def _abrir_extrato_filtrado(_=None):
        f_at = filtro_ativo[0] or {}
        tp = "Receita" if f_at.get("tipo") == "receita" else ("Despesa" if f_at.get("tipo") == "despesa" else None)
        cid = f_at.get("categoria_id")
        if cid:
            ctx_cat = ReportContext.from_query(page).com(
                data_inicio=data_ini_sel[0],
                data_fim=data_fim_sel[0],
                tipo=tp or "Despesa",
                categoria_id=str(cid),
                origem="relatorios",
            )
            ir_relatorio_categoria(page, str(cid), ctx_cat)
            return
        ir_relatorio_lancamentos(
            page,
            tipo=tp,
            data_inicio=data_ini_sel[0],
            data_fim=data_fim_sel[0],
            origem="relatorios",
        )

    btn_limpar_filtro = ft.GestureDetector(
        mouse_cursor=ft.MouseCursor.CLICK,
        content=ft.Container(
            padding=pad(h=8, v=3),
            border_radius=999,
            bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.14),
            ink=True,
            on_click=_limpar_filtro_inicial,
            content=ft.Text(
                "× Limpar",
                color=T.PRIMARY,
                size=11.5,
                weight=ft.FontWeight.W_600,
            ),
        ),
    )

    btn_ver_extrato_filtro = ft.GestureDetector(
        mouse_cursor=ft.MouseCursor.CLICK,
        content=ft.Container(
            padding=pad(h=8, v=3),
            border_radius=999,
            border=borda(1, T.BORDER),
            bgcolor=T.SURFACE,
            ink=True,
            on_click=_abrir_extrato_filtrado,
            content=ft.Text(
                "Ver lançamentos ›",
                color=T.TEXT_MUTED,
                size=11.5,
                weight=ft.FontWeight.W_500,
            ),
        ),
    )

    pilula_filtro_host = ft.Container(
        visible=bool(filtro_inicial_sessao),
        padding=pad(h=12, v=8),
        border_radius=999,
        bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.08),
        border=borda(1, T.cor_com_opacidade(T.PRIMARY, 0.30)),
        content=ft.Row(
            spacing=8,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.FILTER_ALT_ROUNDED, color=T.PRIMARY, size=15),
                txt_pilula_filtro,
                btn_limpar_filtro,
                btn_ver_extrato_filtro,
            ],
        ),
    )

    conteudo = ft.Column(
        spacing=16,
        controls=[
            cabecalho,
            pilula_filtro_host,
            ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        spacing=6,
                        controls=[
                            ft.Icon(ft.Icons.GRID_VIEW_ROUNDED, color=T.PRIMARY, size=16),
                            ft.Text("Relatórios Especializados", color=T.TEXT_PRIMARY, size=14.5, weight=ft.FontWeight.BOLD),
                        ],
                    ),
                    grid_catalogo,
                ],
            ),
            secao_analitica_loading,
            secao_analitica_conteudo,
            ft.Container(height=28),
        ],
    )

    carregar(inicial=True)

    def _on_pull_refresh_relatorios():
        import services.supabase_client as _db_rel

        for tipo_cache in ("dashboard", "lancamentos", "contas", "cartoes", "faturas", "categorias"):
            try:
                _db_rel.invalidar_cache(tipo_cache)
            except Exception:
                pass
        try:
            from services.dashboard_service import invalidate_dashboard_cache
            invalidate_dashboard_cache(page)
        except Exception:
            pass
        carregar(inicial=False)

    view = criar_shell(
        page,
        rota_ativa=ROTA_RELATORIOS,
        conteudo=conteudo,
        on_mes_ano_change=on_mes_ano,
        on_periodo_change=on_periodo,
        on_lancamento_saved=lambda: carregar(inicial=False),
        on_refresh=_on_pull_refresh_relatorios,
    )
    view_ref[0] = view
    view.filtro_inicial_ativo = dict(filtro_inicial_sessao) if filtro_inicial_sessao else None
    view.limpar_filtro_inicial = _limpar_filtro_inicial
    return view
