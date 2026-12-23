"""
=============================================================================
DemBase v3 — views/relatorios/lancamentos_report.py  (Flet 1.0.1)
Relatório Geral de Lançamentos (/relatorios/lancamentos):
- Atende o clique nos cards de "Receitas" e "Despesas" do Dashboard
- Herda o período global selecionado no Dashboard
- Troca de período ou filtros recarrega in-place via RPC get_relatorio_lancamentos
=============================================================================
"""
from __future__ import annotations

import calendar
from datetime import date
import uuid

import flet as ft

from core import theme as T
from core.theme import borda, mostrar_feedback, pad
from core.constants import formatar_moeda, formatar_data_br
from core.storage import obter_modo_faturas_relatorio, salvar_modo_faturas_relatorio_sync
from core.responsive import is_mobile
from core.report_context import ReportContext
from core.router import RouteMatch
from core.nav import ir_relatorio_categoria
from views.shell_view import criar_shell, ROTA_RELATORIOS
from views.relatorios_view import (
    formatar_rotulo_filtro_inicial,
    ler_filtro_inicial_relatorio,
    limpar_filtro_inicial_relatorio,
)
from core import security as _sec
from views.widgets.lancamento_sheet import abrir_lancamento
from views.widgets.report import (
    ReportScaffold,
    FilterBar,
    TransactionList,
    criar_report_header,
    criar_kpi_strip,
)
from views.widgets.report.scaffold import (
    construir_card_ranking_categorias,
    construir_card_ranking_potes,
    construir_card_evolucao_diaria,
)
import services.supabase_client as db

LIMITE_PAGINA = 100


def criar_view_relatorio_lancamentos(
    page: ft.Page,
    match: RouteMatch,
    ctx_inicial: ReportContext,
) -> ft.View:
    mobile = is_mobile(page)
    ctx_base_original = ctx_inicial
    filtro_inicial_sessao = ler_filtro_inicial_relatorio(page, consumir=True)
    ctx_efetivo = ctx_inicial
    if filtro_inicial_sessao:
        alteracoes: dict = {}
        if filtro_inicial_sessao.get("mes") and filtro_inicial_sessao.get("ano"):
            m_f = int(filtro_inicial_sessao["mes"])
            a_f = int(filtro_inicial_sessao["ano"])
            ult_f = calendar.monthrange(a_f, m_f)[1]
            alteracoes["data_inicio"] = date(a_f, m_f, 1)
            alteracoes["data_fim"] = date(a_f, m_f, ult_f)
        if filtro_inicial_sessao.get("tipo") == "receita":
            alteracoes["tipo"] = "Receita"
        elif filtro_inicial_sessao.get("tipo") == "despesa":
            alteracoes["tipo"] = "Despesa"
        cid_raw = filtro_inicial_sessao.get("categoria_id")
        if cid_raw:
            try:
                alteracoes["categoria_id"] = str(uuid.UUID(str(cid_raw)))
            except Exception:
                if filtro_inicial_sessao.get("categoria"):
                    alteracoes["busca"] = str(filtro_inicial_sessao["categoria"])
        elif filtro_inicial_sessao.get("categoria"):
            alteracoes["busca"] = str(filtro_inicial_sessao["categoria"])
        if alteracoes:
            ctx_efetivo = ctx_inicial.com(**alteracoes)

    ctx_atual = [ctx_efetivo]
    filtro_ativo_sessao = [filtro_inicial_sessao]
    limite_atual = [LIMITE_PAGINA]
    modo_faturas_atual = [obter_modo_faturas_relatorio(page, padrao="agrupar_faturas")]

    spinner = ft.ProgressRing(color=T.PRIMARY, width=18, height=18, stroke_width=2, visible=False)
    tam_kpi = 17 if mobile else 20

    txt_titulo = ft.Text("Relatório de Lançamentos", color=T.TEXT_PRIMARY, size=20 if mobile else 22, weight=ft.FontWeight.BOLD)
    txt_subtitulo = ft.Text("", color=T.TEXT_MUTED, size=12)

    txt_kpi_total    = ft.Text("R$ 0,00", color=T.PRIMARY, size=tam_kpi, weight=ft.FontWeight.BOLD)
    txt_kpi_pago     = ft.Text("R$ 0,00", color=T.RECEITA, size=tam_kpi, weight=ft.FontWeight.BOLD)
    txt_kpi_pendente = ft.Text("R$ 0,00", color=T.WARNING, size=tam_kpi, weight=ft.FontWeight.BOLD)
    txt_kpi_media    = ft.Text("R$ 0,00", color=T.INFO,    size=tam_kpi, weight=ft.FontWeight.BOLD)

    kpi_container = ft.Container()
    graficos_row = ft.ResponsiveRow(spacing=14, run_spacing=14, controls=[])

    def _titulo_por_tipo(tipo: str | None) -> tuple[str, str, ft.IconData]:
        if tipo == "Receita":
            return "Relatório de Receitas", T.RECEITA, ft.Icons.ARROW_UPWARD_ROUNDED
        if tipo == "Despesa":
            return "Relatório de Despesas", T.DESPESA, ft.Icons.ARROW_DOWNWARD_ROUNDED
        if tipo == "Transferência":
            return "Relatório de Transferências", T.INFO, ft.Icons.SWAP_HORIZ_ROUNDED
        return "Relatório Geral de Lançamentos", T.PRIMARY, ft.Icons.ASSESSMENT_ROUNDED

    def _ao_clicar_categoria(cat: dict):
        cat_id = cat.get("categoria_id") or cat.get("id")
        if cat_id:
            ir_relatorio_categoria(
                page,
                categoria_id=str(cat_id),
                tipo=ctx_atual[0].tipo or "Despesa",
                ctx=ctx_atual[0],
            )

    def _ao_clicar_pote(pt: dict):
        pid = pt.get("pote_id") or pt.get("id")
        if pid:
            novo_pid = None if str(ctx_atual[0].pote_id or "") == str(pid) else str(pid)
            filter_bar.atualizar_contexto(ctx_atual[0].com(pote_id=novo_pid), emitir=True)

    def _ao_clicar_dia(dt_iso: str):
        novo = ctx_atual[0].com(data_inicio=dt_iso, data_fim=dt_iso)
        filter_bar.atualizar_contexto(novo, emitir=True)

    async def _carregar_async(inicial: bool = False):
        from core import nav_guard
        tok_nav = nav_guard.capturar(page)
        c = ctx_atual[0]
        tit, cor_t, _ = _titulo_por_tipo(c.tipo)
        txt_titulo.value = tit
        txt_subtitulo.value = f"Período: {formatar_data_br(c.data_inicio)} a {formatar_data_br(c.data_fim)}"
        txt_kpi_total.color = cor_t

        if not inicial:
            spinner.visible = True
            try:
                page.update()
            except Exception:
                pass

        try:
            pacote = await db.obter_relatorio_lancamentos_async(
                data_inicio=c.data_inicio.isoformat(),
                data_fim=c.data_fim.isoformat(),
                filtros=c.to_rpc_filtros(),
                limite=limite_atual[0],
                offset=0,
            )
            if not nav_guard.vigente(page, tok_nav):
                return
            totais = pacote.get("totais") or {}
            tot_val = float(totais.get("total_filtrado", 0) or 0)
            pago_val = float(totais.get("pago", 0) or 0)
            pend_val = float(totais.get("pendente", 0) or 0)
            med_val = float(totais.get("media_diaria", 0) or 0)
            qtd_reg = int(pacote.get("total_registros", 0) or 0)

            from core import storage as _st
            _priv = _st.obter_modo_privacidade(page)
            txt_kpi_total.value    = "R$ •••••" if _priv else formatar_moeda(tot_val)
            txt_kpi_pago.value     = "R$ •••••" if _priv else formatar_moeda(pago_val)
            txt_kpi_pendente.value = "R$ •••••" if _priv else formatar_moeda(pend_val)
            txt_kpi_media.value    = "R$ •••••" if _priv else formatar_moeda(med_val)

            lbl_pago = "Recebido" if c.tipo == "Receita" else "Pago / Realizado"
            kpi_container.content = criar_kpi_strip(
                [
                    {
                        "titulo": "Total no Período",
                        "valor_ctrl": txt_kpi_total,
                        "cor": cor_t,
                        "icone": ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED,
                        "subtitulo": f"{qtd_reg} lançamento(s)",
                        "ativo": c.status is None,
                        "on_click": lambda _: filter_bar.atualizar_contexto(c.com(status=None)),
                    },
                    {
                        "titulo": lbl_pago,
                        "valor_ctrl": txt_kpi_pago,
                        "cor": T.RECEITA,
                        "icone": ft.Icons.CHECK_CIRCLE_ROUNDED,
                        "subtitulo": "Clique para filtrar pagos",
                        "ativo": c.status == "Pago",
                        "on_click": lambda _: filter_bar.atualizar_contexto(
                            c.com(status=None if c.status == "Pago" else "Pago")
                        ),
                    },
                    {
                        "titulo": "Pendente / Previsto",
                        "valor_ctrl": txt_kpi_pendente,
                        "cor": T.WARNING,
                        "icone": ft.Icons.SCHEDULE_ROUNDED,
                        "subtitulo": "Clique para filtrar pendentes",
                        "ativo": c.status == "Pendente",
                        "on_click": lambda _: filter_bar.atualizar_contexto(
                            c.com(status=None if c.status == "Pendente" else "Pendente")
                        ),
                    },
                    {
                        "titulo": "Média Diária",
                        "valor_ctrl": txt_kpi_media,
                        "cor": T.INFO,
                        "icone": ft.Icons.TIMELINE_ROUNDED,
                        "subtitulo": "No intervalo filtrado",
                    },
                ],
                mobile=mobile,
            )

            por_cat = pacote.get("por_categoria") or []
            por_pote = pacote.get("por_pote") or []
            por_dia = pacote.get("por_dia") or []

            cards_graficos = []
            # Se houver dados de potes e não for filtro de apenas Receita
            potes_com_dados = [p for p in por_pote if p.get("pote_id") is not None]
            if potes_com_dados and c.tipo != "Receita":
                cards_graficos.append(
                    construir_card_ranking_potes(
                        potes=potes_com_dados,
                        titulo="Participação por Pote Financeiro",
                        subtitulo="Toque em um pote para filtrar os lançamentos dele",
                        cor_padrao=T.PRIMARY,
                        on_click_pote=_ao_clicar_pote,
                        pote_selecionado_id=c.pote_id,
                        col={"xs": 12, "md": 6 if not por_cat else 4},
                    )
                )

            cards_graficos.append(
                construir_card_ranking_categorias(
                    categorias=por_cat,
                    titulo="Participação por Categoria",
                    subtitulo="Toque em uma categoria para abrir o relatório exclusivo dela",
                    cor_padrao=cor_t,
                    on_click_categoria=_ao_clicar_categoria,
                    col={"xs": 12, "md": 6 if not potes_com_dados or c.tipo == "Receita" else 4},
                )
            )
            cards_graficos.append(
                construir_card_evolucao_diaria(
                    por_dia=por_dia,
                    titulo="Movimentação Dia a Dia",
                    subtitulo="Toque em uma coluna para focar naquele dia",
                    modo_saldo=False,
                    on_click_dia=_ao_clicar_dia,
                    col={"xs": 12, "md": 6 if not potes_com_dados or c.tipo == "Receita" else 4},
                )
            )
            graficos_row.controls = cards_graficos

            lista_tx.renderizar(
                lancamentos=pacote.get("lancamentos") or [],
                total_registros=qtd_reg,
                modo_faturas=modo_faturas_atual[0],
            )

        except Exception as ex:
            if not inicial:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar relatório. Tente novamente."), "erro")
        finally:
            scaffold.set_loading(False, page)
            spinner.visible = False
            try:
                page.update()
            except Exception:
                pass

    def carregar(inicial: bool = False):
        try:
            page.run_task(_carregar_async, inicial)
        except Exception:
            import asyncio
            asyncio.create_task(_carregar_async(inicial))

    def _ao_mudar_filtro(novo_ctx: ReportContext):
        ctx_atual[0] = novo_ctx
        limite_atual[0] = LIMITE_PAGINA
        carregar(inicial=False)

    def _carregar_mais():
        limite_atual[0] += LIMITE_PAGINA
        carregar(inicial=False)

    def _abrir_novo(_=None):
        abrir_lancamento(
            page,
            tipo_inicial=ctx_atual[0].tipo or "Despesa",
            conta_inicial=ctx_atual[0].conta_id,
            cartao_inicial=ctx_atual[0].cartao_id,
            categoria_inicial=ctx_atual[0].categoria_id,
            regra_inicial=ctx_atual[0].regra,
            pote_inicial=ctx_atual[0].pote_id,
            on_saved=lambda: carregar(inicial=False),
        )

    def _ao_mudar_modo_faturas(novo_modo: str):
        modo_faturas_atual[0] = novo_modo
        salvar_modo_faturas_relatorio_sync(page, novo_modo)
        lista_tx.set_modo_faturas(novo_modo)

    filter_bar = FilterBar(
        page=page,
        ctx=ctx_atual[0],
        on_change=_ao_mudar_filtro,
        mostrar_chips_tipo=True,
        mostrar_seletor_faturas=True,
        modo_faturas=modo_faturas_atual[0],
        on_change_modo_faturas=_ao_mudar_modo_faturas,
    )

    lista_tx = TransactionList(
        page=page,
        on_refresh=lambda: carregar(inicial=False),
        on_carregar_mais=_carregar_mais,
        on_novo_lancamento=_abrir_novo,
        modo_faturas=modo_faturas_atual[0],
    )

    tit_ini, cor_ini, ic_ini = _titulo_por_tipo(ctx_atual[0].tipo)
    txt_titulo.value = tit_ini

    breadcrumbs = [
        ("Dashboard", "/dashboard"),
        ("Relatórios", "/relatorios"),
        (tit_ini, None),
    ]

    btn_novo_header = ft.FilledButton(
        content=ft.Row(
            spacing=6,
            tight=True,
            controls=[
                ft.Icon(ft.Icons.ADD_ROUNDED, color=ft.Colors.WHITE, size=16),
                ft.Text("Lançar", color=ft.Colors.WHITE, size=12.5, weight=ft.FontWeight.W_600),
            ],
        ),
        on_click=_abrir_novo,
        style=ft.ButtonStyle(
            bgcolor=T.PRIMARY,
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=T.pad(h=14, v=10),
        ),
    )

    header = criar_report_header(
        page=page,
        titulo_ctrl=txt_titulo,
        subtitulo_ctrl=txt_subtitulo,
        spinner=spinner,
        breadcrumbs=breadcrumbs,
        icone=ic_ini,
        cor_icone=cor_ini,
        acoes_header=[btn_novo_header],
        mobile=mobile,
    )

    view_ref: list[ft.View | None] = [None]
    txt_pilula_filtro = ft.Text(
        f"Filtro: {formatar_rotulo_filtro_inicial(filtro_inicial_sessao)}" if filtro_inicial_sessao else "",
        color=T.TEXT_PRIMARY,
        size=12,
        weight=ft.FontWeight.W_600,
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )

    def _limpar_filtro_inicial(_=None):
        filtro_ativo_sessao[0] = None
        limpar_filtro_inicial_relatorio(page)
        pilula_filtro_host.visible = False
        txt_pilula_filtro.value = ""
        if view_ref[0] is not None:
            view_ref[0].filtro_inicial_ativo = None
        filter_bar.atualizar_contexto(ctx_base_original, emitir=True)

    pilula_filtro_host = ft.Container(
        visible=bool(filtro_inicial_sessao),
        padding=pad(h=12, v=7),
        border_radius=999,
        bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.08),
        border=borda(1, T.cor_com_opacidade(T.PRIMARY, 0.30)),
        content=ft.Row(
            spacing=8,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Icon(ft.Icons.FILTER_ALT_ROUNDED, color=T.PRIMARY, size=14),
                txt_pilula_filtro,
                ft.GestureDetector(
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
                ),
            ],
        ),
    )

    header_wrapper = ft.Column(
        spacing=10,
        controls=[header, pilula_filtro_host],
    )

    scaffold = ReportScaffold(
        header=header_wrapper,
        filter_bar=filter_bar,
        kpi_strip=kpi_container,
        graficos_row=graficos_row,
        transaction_list=lista_tx,
        loading=True,
        loading_text="Carregando lançamentos...",
    )

    def _on_periodo_shell(d_ini: str, d_fim: str, _m: int, _a: int):
        ctx_atual[0] = ctx_atual[0].com(data_inicio=d_ini, data_fim=d_fim)
        filter_bar.ctx = ctx_atual[0]
        carregar(inicial=False)

    carregar(inicial=True)

    view = criar_shell(
        page=page,
        rota_ativa=ROTA_RELATORIOS,
        rota_view=match.rota_completa,
        titulo=tit_ini,
        mostrar_voltar=True,
        conteudo=scaffold,
        on_periodo_change=_on_periodo_shell,
        on_lancamento_saved=lambda: carregar(inicial=False),
    )
    view_ref[0] = view
    view.filtro_inicial_ativo = dict(filtro_inicial_sessao) if filtro_inicial_sessao else None
    view.limpar_filtro_inicial = _limpar_filtro_inicial
    return view
