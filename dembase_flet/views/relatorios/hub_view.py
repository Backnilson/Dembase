"""
=============================================================================
DemBase v3 — views/relatorios/hub_view.py  (Flet 1.0.1)
Tela Unificada `Relatórios & Auditoria` (/relatorios) — Fase 1.

Arquitetura:
- Estado & motor de filtragem/ordenação/agrupamento/métricas: `core/relatorios_engine.py`
- Exportação CSV/PDF do recorte atual: `services/relatorios_export_service.py`
- Acesso ao banco / lotes: `services/supabase_client.py`
- Componentes visuais Stitch (Dark & Light, Desktop & Mobile): `views/widgets/relatorios_auditoria_ui.py`
- Contrato preservado: `relatorio_filtro_inicial`, `ReportContext` (ponte Fase 2 Análises),
  `view.filtro_inicial_ativo`, `view.limpar_filtro_inicial()`.
=============================================================================
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date
from typing import Any

import flet as ft

from core import nav_guard, security as _sec, storage
from core import theme as T
from core import theme_tokens as TT
from core.constants import formatar_data_br, formatar_moeda
from core.periodo import obter_estado_periodo_atual, atualizar_datas_periodo_global
from core.potes import POTES_PADRAO
from core.relatorios_engine import (
    RelatoriosFilterState,
    agrupar_por_data,
    alternar_preset,
    aplicar_preset_periodo,
    calcular_metricas_recorte,
    calcular_resumo_selecao,
    contar_filtros_avancados_ativos,
    contar_pendentes_periodo,
    eh_cartao_fatura,
    estado_de_report_context,
    filtrar_lancamentos,
    limpar_filtros,
    ordenar_lancamentos,
    resumo_cartoes_parcelas,
)
from core.report_context import ReportContext
from services import supabase_client as db
from services.relatorios_export_service import (
    gerar_csv_relatorio,
    gerar_pdf_relatorio,
    nome_arquivo_exportacao,
    salvar_arquivo_exportacao,
)
from views.relatorios_view import (
    formatar_rotulo_filtro_inicial,
    ler_filtro_inicial_relatorio,
    limpar_filtro_inicial_relatorio,
)
from views.shell_view import ROTA_RELATORIOS, criar_shell, is_mobile_contas_cartoes
from views.widgets.custom_date_picker import abrir_modal_periodo_mobills
from views.widgets.lancamento_sheet import abrir_lancamento_async
from views.widgets.relatorios_auditoria_ui import (
    abrir_bottom_sheet_filtros_mobile,
    construir_banner_filtro_inicial,
    construir_card_extrato_detalhado,
    construir_command_card_desktop,
    construir_floating_bulk_bar,
    construir_metric_cards_strip,
    construir_visao_cartoes_parcelas,
    construir_visao_saldo_por_banco,
    obter_paleta_relatorios,
)
from views.widgets.relatorios_mobile import (
    abrir_bottom_sheet_exportar_mobile,
    construir_aba_cartoes_parcelas_mobile,
    construir_aba_extrato_mobile,
    construir_aba_saldo_banco_mobile,
    construir_barra_lote_mobile,
    construir_card_resumo_mobile,
    construir_hub_comando_mobile,
    formatar_intervalo_mobile,
    obter_paleta_relatorios_mobile,
)


def _registrar_file_picker(page: ft.Page) -> ft.FilePicker | None:
    """Registra um ft.FilePicker em `page.services` (Flet 1.0.1) com segurança."""
    try:
        picker = ft.FilePicker()
        servicos = getattr(page, "services", None)
        if isinstance(servicos, list):
            # Reutiliza se já houver um picker registrado para evitar acúmulo
            existente = next((s for s in servicos if isinstance(s, ft.FilePicker)), None)
            if existente is not None:
                return existente
            servicos.append(picker)
        return picker
    except Exception:
        return None


def _executar_async(page: ft.Page, coro_fn, *args):
    """Agenda coroutine de forma segura no Flet 1.0.1 (inclusive em testes síncronos)."""
    run_task = getattr(page, "run_task", None)
    if callable(run_task):
        try:
            return run_task(coro_fn, *args)
        except Exception:
            pass
    try:
        loop = asyncio.get_running_loop()
        return loop.create_task(coro_fn(*args))
    except RuntimeError:
        return None


def criar_view_hub_relatorios(
    page: ft.Page,
    match: dict | None = None,
    ctx: ReportContext | None = None,
) -> ft.View:
    """
    Constrói a tela unificada `Relatórios & Auditoria` (/relatorios).
    Substitui o antigo hub de 7 cards + widgets analíticos mantendo 100% do
    backend compartilhado e a ponte de filtros (`ReportContext` + `relatorio_filtro_inicial`).
    """
    mobile = is_mobile_contas_cartoes(page)
    paleta = obter_paleta_relatorios_mobile(page) if mobile else obter_paleta_relatorios(page)
    est_p = obter_estado_periodo_atual(page)

    # ── 1. Estado Inicial (ReportContext URL + relatorio_filtro_inicial sessão) ──
    filtro_inicial_sessao = ler_filtro_inicial_relatorio(page, consumir=True)
    filtro_ativo_ref: list[dict[str, Any] | None] = [
        dict(filtro_inicial_sessao) if filtro_inicial_sessao else None
    ]

    ref_data = est_p.get("data_inicio") or date.today()
    if isinstance(ref_data, str):
        try:
            ref_data = date.fromisoformat(ref_data[:10])
        except Exception:
            ref_data = date.today()

    # Se não veio ctx explícito mas há período na sessão, respeita o período da sessão
    ctx_efetivo = ctx
    if ctx_efetivo is None and match is not None and hasattr(match, "query") and getattr(match, "query"):
        ctx_efetivo = ReportContext.from_query(match.query, page)

    estado_inicial = estado_de_report_context(
        ctx=ctx_efetivo,
        filtro_inicial=filtro_inicial_sessao,
        referencia=ref_data,
    )
    if ctx_efetivo is None and not (filtro_inicial_sessao and (filtro_inicial_sessao.get("mes") or filtro_inicial_sessao.get("ano"))):
        d_ini_s = est_p.get("data_inicio")
        d_fim_s = est_p.get("data_fim")
        if isinstance(d_ini_s, date) and isinstance(d_fim_s, date):
            estado_inicial = replace(
                estado_inicial,
                data_inicio=d_ini_s,
                data_fim=d_fim_s,
            )

    estado_ref: list[RelatoriosFilterState] = [estado_inicial]
    privacidade_ref: list[bool] = [bool(storage.obter_modo_privacidade(page))]

    # ── 2. Caches de dados em memória da sessão da tela ──────────────────────
    dados: dict[str, Any] = {
        "lancamentos_brutos": [],
        "contas": [],
        "contas_resumo": [],
        "relatorio_conta": None,
        "cartoes": [],
        "faturas": [],
        "categorias": [],
        "potes": list(POTES_PADRAO),
        "carregando": False,
        "ultima_carga_key": None,
        "ultima_carga_cartoes_key": None,
        "ultima_carga_banco_key": None,
    }
    _PASSO_PAGINACAO = 50
    limite_visivel_ref: list[int] = [_PASSO_PAGINACAO]
    busca_seq_ref: list[int] = [0]
    busca_timer_task: list[Any] = [None]
    view_ref: list[ft.View | None] = [None]
    file_picker = _registrar_file_picker(page)

    def _safe_update():
        try:
            page.update()
        except Exception:
            pass

    def _update_hosts(*hosts: ft.Control):
        """Atualiza apenas os containers alterados no WebSocket (evita page.update global)."""
        algum_ok = False
        for h in hosts:
            if h is None:
                continue
            try:
                if getattr(h, "page", None) is not None:
                    h.update()
                    algum_ok = True
            except Exception:
                pass
        if not algum_ok:
            _safe_update()

    def _invalidar_caches_sessao():
        for tipo_cache in ("dashboard", "lancamentos", "contas", "cartoes", "faturas"):
            try:
                db.invalidar_cache(tipo_cache)
            except Exception:
                pass
        try:
            from services.dashboard_service import invalidate_dashboard_cache
            invalidate_dashboard_cache(page)
        except Exception:
            pass

    def _obter_contas_e_cartoes_para_chips() -> list[dict]:
        combinados: list[dict] = []
        vistos: set[str] = set()
        for fonte in (dados.get("contas") or [], dados.get("cartoes") or []):
            for item in fonte:
                if not isinstance(item, dict):
                    continue
                cid = str(item.get("id") or "").strip()
                if not cid or cid in vistos:
                    continue
                vistos.add(cid)
                combinados.append(item)
        return combinados

    txt_periodo_mobile = (
        ft.Text(
            formatar_intervalo_mobile(estado_ref[0].data_inicio, estado_ref[0].data_fim),
            data="relatorios_periodo_label_mobile",
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=paleta["text_primary"],
            no_wrap=True,
        )
        if mobile
        else None
    )

    # ── 3. Campo de busca persistente (debounce 250ms + preserva foco e último termo) ─
    def _aplicar_busca_imediata(novo_txt: str):
        estado_ref[0] = replace(estado_ref[0], busca_texto=novo_txt, selecionados_ids=set())
        limite_visivel_ref[0] = _PASSO_PAGINACAO
        _renderizar_resultados()

    def _ao_digitar_busca(e):
        novo_txt = str(e.control.value or "") if (e and e.control) else ""
        if novo_txt == estado_ref[0].busca_texto:
            return
        # Atualiza estado do termo imediatamente para nunca perder o último texto digitado
        estado_ref[0] = replace(estado_ref[0], busca_texto=novo_txt, selecionados_ids=set())
        limite_visivel_ref[0] = _PASSO_PAGINACAO
        busca_seq_ref[0] += 1
        seq_atual = busca_seq_ref[0]

        anterior = busca_timer_task[0]
        if anterior is not None and hasattr(anterior, "cancel"):
            try:
                anterior.cancel()
            except Exception:
                pass

        async def _debounced_render(seq_esperada: int):
            try:
                await asyncio.sleep(0.25)
            except asyncio.CancelledError:
                return
            if busca_seq_ref[0] != seq_esperada:
                return
            _renderizar_resultados()

        # Em runtime assíncrono (Flet WebSocket) aplica debounce de 250ms;
        # em testes unitários síncronos sem event loop, renderiza imediatamente.
        try:
            loop = asyncio.get_running_loop()
            busca_timer_task[0] = loop.create_task(_debounced_render(seq_atual))
        except RuntimeError:
            _renderizar_resultados()

    txt_busca = ft.TextField(
        data="relatorios_busca_input",
        value=estado_ref[0].busca_texto,
        hint_text="Buscar lançamento..." if mobile else "Buscar por descrição, tag ou observação...",
        prefix_icon=ft.Icons.SEARCH_ROUNDED,
        expand=1 if mobile else True,
        height=42 if mobile else 40,
        border_radius=14 if mobile else T.RADIUS_MD,
        filled=True,
        fill_color=paleta["input_bg"],
        border_color=paleta["input_border"],
        focused_border_color=paleta["primary_accent"],
        cursor_color=paleta["primary_accent"],
        text_size=13,
        color=paleta["text_primary"],
        hint_style=ft.TextStyle(color=paleta["text_hint"], size=12.5),
        content_padding=T.pad(h=12, v=8),
        on_change=_ao_digitar_busca,
    )

    # ── 4. Hosts reativos da tela ────────────────────────────────────────────
    host_banner_filtro = ft.Container(visible=False)
    host_command = ft.Container()
    host_metrics = ft.Container()
    host_body = ft.Container()
    host_bulk = ft.Container(
        data="relatorios_floating_bulk_host",
        visible=False,
        left=12 if mobile else 16,
        right=12 if mobile else 16,
        bottom=42 if mobile else 16,
        alignment=None if mobile else ft.Alignment(0, 1),
    )

    # ── 5. Pipeline de filtragem/ordenação/métricas (100% puro) ──────────────
    def _computar_recorte() -> dict[str, Any]:
        st = estado_ref[0]
        brutos = list(dados["lancamentos_brutos"] or [])
        filtrados = filtrar_lancamentos(brutos, st)
        ordenados = ordenar_lancamentos(filtrados, st.ordenacao)
        grupos = agrupar_por_data(ordenados, st.ordenacao)
        agrupado = bool(grupos and grupos[0].get("agrupado"))
        metricas = calcular_metricas_recorte(
            ordenados,
            incluir_transferencias_demboxes=st.incluir_transferencias_demboxes,
        )
        qtd_pendentes = contar_pendentes_periodo(brutos, st)
        resumo_sel = calcular_resumo_selecao(
            ordenados,
            st.selecionados_ids,
            conta_id_filtro=st.conta_cartao_id,
        )
        # Mantém apenas IDs válidos presentes no recorte filtrado atual
        if resumo_sel["ids_validos"] != st.selecionados_ids:
            estado_ref[0] = replace(st, selecionados_ids=set(resumo_sel["ids_validos"]))
        return {
            "filtrados": ordenados,
            "grupos": grupos,
            "agrupado": agrupado,
            "metricas": metricas,
            "qtd_pendentes": qtd_pendentes,
            "resumo_sel": resumo_sel,
        }

    # ── 6. Ações de Exportação CSV / PDF ─────────────────────────────────────
    async def _exportar_async(extensao: str):
        recorte = _computar_recorte()
        st = estado_ref[0]
        lancs = recorte["filtrados"]
        metricas = recorte["metricas"]
        nome_arq = nome_arquivo_exportacao(st, extensao)

        try:
            if extensao == "csv":
                conteudo_bytes = gerar_csv_relatorio(lancs, st, metricas=metricas)
            else:
                conteudo_bytes = gerar_pdf_relatorio(
                    lancs,
                    st,
                    metricas=metricas,
                    titulo="Relatórios & Auditoria",
                )
        except Exception as ex:
            T.mostrar_feedback(
                page,
                _sec.mensagem_erro_amigavel(ex, fallback=f"Não foi possível gerar o arquivo {extensao.upper()}."),
                "erro",
            )
            return

        eh_web = _sec.eh_modo_web(page)

        # Tenta salvar/baixar via FilePicker nativo do Flet 1.0.1 (Desktop e Web)
        salvo_picker = False
        if file_picker is not None:
            try:
                caminho_escolhido = await file_picker.save_file(
                    dialog_title=f"Exportar {extensao.upper()} — Relatórios & Auditoria",
                    file_name=nome_arq,
                    allowed_extensions=[extensao],
                    src_bytes=conteudo_bytes,
                )
                if eh_web:
                    # Na Web o save_file dispara o download direto com src_bytes no navegador.
                    # NUNCA gravar em caminho enviado pelo cliente no filesystem do servidor.
                    T.mostrar_feedback(
                        page,
                        f"Download de {nome_arq} iniciado ({len(lancs)} lançamento(s)).",
                        "sucesso",
                    )
                    salvo_picker = True
                elif caminho_escolhido:
                    with open(caminho_escolhido, "wb") as fh:
                        fh.write(conteudo_bytes)
                    T.mostrar_feedback(
                        page,
                        f"{extensao.upper()} exportado ({len(lancs)} lançamento(s)).",
                        "sucesso",
                    )
                    salvo_picker = True
            except Exception:
                salvo_picker = False

        if not salvo_picker:
            if eh_web:
                T.mostrar_feedback(
                    page,
                    f"Não foi possível iniciar o download do {extensao.upper()} no navegador. Tente novamente.",
                    "erro",
                )
                return
            try:
                caminho_local = salvar_arquivo_exportacao(conteudo_bytes, nome_arq)
                T.mostrar_feedback(
                    page,
                    f"{extensao.upper()} salvo em {caminho_local} ({len(lancs)} lançamento(s)).",
                    "sucesso",
                )
            except Exception as ex_save:
                T.mostrar_feedback(
                    page,
                    _sec.mensagem_erro_amigavel(ex_save, fallback=f"Não foi possível salvar o arquivo {extensao.upper()}."),
                    "erro",
                )

    def _on_export_csv():
        _executar_async(page, _exportar_async, "csv")

    def _on_export_pdf():
        _executar_async(page, _exportar_async, "pdf")

    def _on_open_exportar_mobile():
        recorte = _computar_recorte()
        abrir_bottom_sheet_exportar_mobile(
            page,
            paleta,
            qtd_itens=len(recorte["filtrados"]),
            on_export_csv=_on_export_csv,
            on_export_pdf=_on_export_pdf,
        )

    # ── 7. Ações de Filtro, Período e Visões ─────────────────────────────────
    def _abrir_modal_periodo():
        st = estado_ref[0]
        estado_modal = {
            "modo": "mes" if st.periodo_preset == "mes" else "personalizado",
            "data_inicio": st.data_inicio,
            "data_fim": st.data_fim,
            "mes": st.data_fim.month,
            "ano": st.data_fim.year,
            "dia_ciclo": est_p.get("dia_ciclo", 1),
        }

        def _ao_confirmar(novo_est: dict):
            d_i = novo_est["data_inicio"]
            d_f = novo_est["data_fim"]
            if isinstance(d_i, str):
                d_i = date.fromisoformat(d_i[:10])
            if isinstance(d_f, str):
                d_f = date.fromisoformat(d_f[:10])
            modo_res = "mes" if novo_est.get("modo") == "mes" else "custom"
            estado_ref[0] = replace(
                estado_ref[0],
                data_inicio=d_i,
                data_fim=d_f,
                periodo_preset=modo_res,
                selecionados_ids=set(),
            )
            atualizar_datas_periodo_global(page, d_i, d_f, d_f.month, d_f.year)
            _renderizar_tudo()
            _carregar_dados(forcar=True)

        abrir_modal_periodo_mobills(page=page, estado_periodo=estado_modal, on_confirm=_ao_confirmar)

    def _on_select_periodo_preset(preset: str):
        estado_ref[0] = aplicar_preset_periodo(estado_ref[0], preset)
        st_novo = estado_ref[0]
        atualizar_datas_periodo_global(
            page,
            st_novo.data_inicio,
            st_novo.data_fim,
            st_novo.data_fim.month,
            st_novo.data_fim.year,
        )
        _renderizar_tudo()
        _carregar_dados(forcar=True)

    def _on_select_banco(banco_id: str | None):
        atual = estado_ref[0].conta_cartao_id
        novo_id = None if (not banco_id or banco_id == atual) else banco_id
        estado_ref[0] = replace(estado_ref[0], conta_cartao_id=novo_id, selecionados_ids=set())
        _renderizar_tudo()
        if estado_ref[0].view_mode == "saldo_por_banco":
            _executar_async(page, _carregar_relatorio_conta_async)

    def _on_select_view(nova_visao: str):
        st = estado_ref[0]
        if nova_visao == "extrato_geral":
            # Clicar em Extrato Geral limpa preset se desejar voltar ao extrato completo
            estado_ref[0] = replace(st, view_mode="extrato_geral", preset_ativo=None, tipo=None, status="todos", ordenacao="data_desc", selecionados_ids=set())
        else:
            estado_ref[0] = replace(st, view_mode=nova_visao, selecionados_ids=set())
        _renderizar_tudo()
        if nova_visao == "saldo_por_banco":
            _executar_async(page, _carregar_visao_banco_async)
        elif nova_visao == "cartoes_parcelas":
            _executar_async(page, _carregar_visao_cartoes_async)

    def _on_toggle_preset(preset: str):
        estado_ref[0] = alternar_preset(estado_ref[0], preset)
        _renderizar_tudo()

    def _on_select_categoria(cat_id: str | None):
        estado_ref[0] = replace(
            estado_ref[0],
            categoria_id=cat_id or None,
            categoria_nome_filtro=None if cat_id else estado_ref[0].categoria_nome_filtro,
            selecionados_ids=set(),
        )
        _renderizar_tudo()

    def _on_select_pote(pote_id: str | None):
        estado_ref[0] = replace(estado_ref[0], pote_id=pote_id or None, selecionados_ids=set())
        _renderizar_tudo()

    def _on_select_status(novo_status: str):
        st_norm = (novo_status or "todos").strip().lower()
        if st_norm not in ("todos", "pago", "pendente"):
            st_norm = "todos"
        preset = estado_ref[0].preset_ativo
        if preset == "pendentes" and st_norm != "pendente":
            preset = None
        estado_ref[0] = replace(estado_ref[0], status=st_norm, preset_ativo=preset, selecionados_ids=set())
        _renderizar_tudo()

    def _on_change_ordenacao(nova_ord: str):
        preset = estado_ref[0].preset_ativo
        if preset == "maiores_gastos" and nova_ord != "valor_desc":
            preset = None
        estado_ref[0] = replace(estado_ref[0], ordenacao=nova_ord, preset_ativo=preset)
        _renderizar_resultados()

    def _on_toggle_internos(ativado: bool):
        estado_ref[0] = replace(
            estado_ref[0],
            incluir_transferencias_demboxes=bool(ativado),
            selecionados_ids=set(),
        )
        _renderizar_tudo()
        _carregar_dados(forcar=True)

    def _limpar_filtro_inicial(_=None):
        filtro_ativo_ref[0] = None
        limpar_filtro_inicial_relatorio(page)
        if view_ref[0] is not None:
            view_ref[0].filtro_inicial_ativo = None
        estado_ref[0] = limpar_filtros(estado_ref[0], referencia=ref_data, preservar_view_mode=False)
        txt_busca.value = ""
        _renderizar_tudo()
        _carregar_dados(forcar=True)

    def _on_limpar_filtros():
        _limpar_filtro_inicial()

    def _on_aplicar_filtros_mobile(valores: dict[str, Any]):
        ant_int = estado_ref[0].incluir_transferencias_demboxes
        novo_int = bool(valores.get("incluir_transferencias_demboxes", False))
        estado_ref[0] = replace(
            estado_ref[0],
            categoria_id=valores.get("categoria_id") or None,
            pote_id=valores.get("pote_id") or None,
            status=str(valores.get("status") or "todos"),
            ordenacao=str(valores.get("ordenacao") or "data_desc"),
            incluir_transferencias_demboxes=novo_int,
            selecionados_ids=set(),
        )
        _renderizar_tudo()
        if novo_int != ant_int:
            _carregar_dados(forcar=True)

    def _on_open_filtros_sheet():
        abrir_bottom_sheet_filtros_mobile(
            page,
            paleta,
            state=estado_ref[0],
            categorias=dados["categorias"],
            potes=dados["potes"],
            on_aplicar=_on_aplicar_filtros_mobile,
            on_limpar=_on_limpar_filtros,
            on_open_periodo=_abrir_modal_periodo,
            on_select_periodo_preset=_on_select_periodo_preset,
            on_export_csv=_on_export_csv,
            on_export_pdf=_on_export_pdf,
        )

    # ── 8. Seleção Múltipla e Ações em Lote ──────────────────────────────────
    def _on_toggle_select_item(item_id: str, marcado: bool):
        novos = set(estado_ref[0].selecionados_ids)
        if marcado:
            novos.add(item_id)
        else:
            novos.discard(item_id)
        estado_ref[0] = replace(estado_ref[0], selecionados_ids=novos)
        _renderizar_resultados()

    def _on_toggle_select_all(marcado: bool):
        if marcado:
            recorte = _computar_recorte()
            novos = {str(it.get("id")) for it in recorte["filtrados"] if it.get("id")}
        else:
            novos = set()
        estado_ref[0] = replace(estado_ref[0], selecionados_ids=novos)
        _renderizar_resultados()

    def _on_limpar_selecao():
        estado_ref[0] = replace(estado_ref[0], selecionados_ids=set())
        _renderizar_resultados()

    async def _marcar_selecionados_pago_async():
        recorte = _computar_recorte()
        ids_sel = list(recorte["resumo_sel"]["ids_validos"])
        if not ids_sel:
            return
        try:
            res = await db.atualizar_status_lancamentos_lote_async(
                ids_sel,
                novo_status="Pago",
                lancamentos_contexto=recorte["filtrados"],
            )
            atualizados = int((res or {}).get("atualizados", 0) or 0)
            ignorados = list((res or {}).get("ignorados_cartao") or [])
            if atualizados > 0 and ignorados:
                T.mostrar_feedback(
                    page,
                    f"{atualizados} lançamento(s) marcado(s) como Pago. {len(ignorados)} compra(s) de cartão ignorada(s) (quitadas via fatura).",
                    "alerta",
                )
            elif atualizados > 0:
                T.mostrar_feedback(page, f"{atualizados} lançamento(s) marcado(s) como Pago!", "sucesso")
            elif ignorados:
                T.mostrar_feedback(
                    page,
                    "Compras no cartão não podem ser marcadas como Pago individualmente; quite a fatura correspondente.",
                    "alerta",
                )
            else:
                T.mostrar_feedback(page, (res or {}).get("mensagem") or "Nenhum lançamento atualizado.", "info")

            # Atualiza em memória imediatamente e sincroniza em seguida
            ids_upd = set(str(x) for x in ((res or {}).get("ids_atualizados") or []))
            if ids_upd:
                for it in dados["lancamentos_brutos"]:
                    if str(it.get("id") or "") in ids_upd:
                        it["status"] = "Pago"

            _invalidar_caches_sessao()
            estado_ref[0] = replace(estado_ref[0], selecionados_ids=set())
            _renderizar_tudo()
            await _carregar_dados_async(forcar=True)
        except Exception as ex:
            T.mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao atualizar status em lote. Tente novamente."), "erro")

    def _on_bulk_marcar_pago():
        _executar_async(page, _marcar_selecionados_pago_async)

    async def _excluir_selecionados_lote_async():
        recorte = _computar_recorte()
        ids_sel = list(recorte["resumo_sel"]["ids_validos"])
        if not ids_sel:
            return
        excluidos: set[str] = set()
        erros = 0

        async def _del_um(lid: str):
            await asyncio.to_thread(db.deletar_lancamento, lid)
            return lid

        # Executa exclusões em lotes paralelos (evita gargalo sequencial 1-a-1)
        for i_ini in range(0, len(ids_sel), 6):
            fatia = ids_sel[i_ini: i_ini + 6]
            res_lote = await asyncio.gather(*(_del_um(lid) for lid in fatia), return_exceptions=True)
            for item_r in res_lote:
                if isinstance(item_r, Exception):
                    erros += 1
                else:
                    excluidos.add(str(item_r))
        if excluidos:
            dados["lancamentos_brutos"] = [
                it for it in dados["lancamentos_brutos"]
                if str(it.get("id") or "") not in excluidos
            ]
            _invalidar_caches_sessao()
        estado_ref[0] = replace(estado_ref[0], selecionados_ids=set())
        if excluidos and erros == 0:
            T.mostrar_feedback(page, f"{len(excluidos)} lançamento(s) excluído(s)!", "sucesso")
        elif excluidos and erros > 0:
            T.mostrar_feedback(
                page,
                f"{len(excluidos)} excluído(s); {erros} erro(s) ao excluir.",
                "alerta",
            )
        else:
            T.mostrar_feedback(page, "Não foi possível excluir os lançamentos selecionados.", "erro")
        _renderizar_tudo()
        if excluidos:
            await _carregar_dados_async(forcar=True)

    def _on_bulk_excluir():
        recorte = _computar_recorte()
        ids_sel = list(recorte["resumo_sel"]["ids_validos"])
        if not ids_sel:
            return
        dlg_ref: list[ft.AlertDialog | None] = [None]

        def _confirmar_lote(_=None):
            T.fechar_dialogo(page, dlg_ref[0])
            _executar_async(page, _excluir_selecionados_lote_async)

        dlg = ft.AlertDialog(
            bgcolor=paleta["surface"],
            title=ft.Text(
                "Confirmar Exclusão em Lote",
                size=16,
                weight=ft.FontWeight.W_700,
                color=paleta["text_primary"],
            ),
            content=ft.Text(
                f"Deseja excluir permanentemente {len(ids_sel)} lançamento(s) selecionado(s)?",
                size=13,
                color=paleta["text_muted"],
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: T.fechar_dialogo(page, dlg_ref[0])),
                ft.FilledButton(
                    "Excluir selecionados",
                    style=ft.ButtonStyle(bgcolor=paleta["despesa"], color=ft.Colors.WHITE),
                    on_click=_confirmar_lote,
                ),
            ],
        )
        dlg_ref[0] = dlg
        T.abrir_dialogo(page, dlg)

    def _on_bulk_alterar_pote():
        recorte = _computar_recorte()
        ids_sel = list(recorte["resumo_sel"]["ids_validos"])
        if not ids_sel:
            return
        potes_lista = list(dados["potes"] or POTES_PADRAO)
        dlg_ref: list[ft.AlertDialog | None] = [None]

        async def _aplicar_pote_lote_async(pote_id: str, pote_nome: str, pote_pos: int | None):
            try:
                res = await db.atualizar_pote_lancamentos_lote_async(
                    ids_sel,
                    pote_id=pote_id,
                    potes=potes_lista,
                )
                qtd_ok = int((res or {}).get("atualizados", len(ids_sel)) or 0)
                for it in dados["lancamentos_brutos"]:
                    if str(it.get("id") or "") in set(ids_sel):
                        it["pote_id"] = pote_id
                        it["pote_nome"] = pote_nome
                        if pote_pos is not None:
                            it["pote_posicao"] = pote_pos
                estado_ref[0] = replace(estado_ref[0], selecionados_ids=set())
                _invalidar_caches_sessao()
                T.mostrar_feedback(
                    page,
                    f"Pote '{pote_nome}' aplicado a {qtd_ok} lançamento(s)!",
                    "sucesso",
                )
                _renderizar_tudo()
                await _carregar_dados_async(forcar=True)
            except Exception as ex:
                T.mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao alterar pote em lote. Tente novamente."), "erro")

        linhas_potes: list[ft.Control] = []
        for p in potes_lista:
            pid = str(p.get("id") or "")
            pnome = str(p.get("nome") or "Pote")
            ppos = p.get("posicao")
            cor_p = TT.cor_pote_adaptativa(
                posicao=int(ppos) if ppos is not None else None,
                nome=pnome,
                cor_salva=p.get("cor"),
                is_dark=paleta["is_dark"],
            )
            bg_p, bd_p, txt_p = TT.estilo_banner_adaptativo(cor_p, is_dark=paleta["is_dark"])
            emoji = TT.emoji_pote(int(ppos) if ppos is not None else None, pnome)

            def _escolher(_=None, _pid=pid, _pnome=pnome, _ppos=ppos):
                T.fechar_dialogo(page, dlg_ref[0])
                _executar_async(page, _aplicar_pote_lote_async, _pid, _pnome, _ppos)

            linhas_potes.append(
                ft.Container(
                    data=f"relatorios_modal_pote_{pid}",
                    padding=T.pad(h=12, v=10),
                    border_radius=T.RADIUS_MD,
                    bgcolor=bg_p,
                    border=T.borda(1, bd_p),
                    ink=True,
                    on_click=_escolher,
                    content=ft.Row(
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text(emoji, size=16),
                            ft.Text(pnome, size=13, weight=ft.FontWeight.W_600, color=txt_p, expand=True),
                            ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, size=16, color=txt_p),
                        ],
                    ),
                )
            )

        dlg = ft.AlertDialog(
            bgcolor=paleta["surface"],
            title=ft.Text(
                f"Alterar Pote ({len(ids_sel)} selecionado(s))",
                size=16,
                weight=ft.FontWeight.W_700,
                color=paleta["text_primary"],
            ),
            content=ft.Container(
                width=340,
                content=ft.Column(spacing=8, tight=True, controls=linhas_potes),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: T.fechar_dialogo(page, dlg_ref[0])),
            ],
        )
        dlg_ref[0] = dlg
        T.abrir_dialogo(page, dlg)

    # ── 9. Ações Individuais de Linha (Status, Editar, Excluir) ──────────────
    def _on_toggle_status_item(item: dict):
        if eh_cartao_fatura(item):
            T.mostrar_feedback(
                page,
                "Compras no cartão só mudam para Pago quando a fatura for efetivamente paga.",
                "alerta",
            )
            return
        lid = str(item.get("id") or "")
        if not lid:
            return
        novo_status = "Pendente" if str(item.get("status") or "").lower() == "pago" else "Pago"
        try:
            db.atualizar_lancamento(lid, {"status": novo_status})
            item["status"] = novo_status
            _invalidar_caches_sessao()
            T.mostrar_feedback(page, f"Status alterado para {novo_status}.", "sucesso")
            _renderizar_tudo()
        except Exception as ex:
            T.mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao alterar status. Tente novamente."), "erro")

    def _on_edit_item(item: dict):
        async def _abrir_edicao():
            await abrir_lancamento_async(
                page,
                lancamento=item,
                on_saved=lambda: (_invalidar_caches_sessao(), _carregar_dados(forcar=True)),
            )

        _executar_async(page, _abrir_edicao)

    def _on_novo_lancamento():
        async def _abrir_novo():
            await abrir_lancamento_async(
                page,
                on_saved=lambda: (_invalidar_caches_sessao(), _carregar_dados(forcar=True)),
            )

        _executar_async(page, _abrir_novo)

    def _on_delete_item(item: dict):
        lid = str(item.get("id") or "")
        if not lid:
            return
        tem_serie = bool(item.get("serie_id") or item.get("recorrente_id"))
        dlg_ref: list[ft.AlertDialog | None] = [None]

        def _confirmar_unico(_=None):
            T.fechar_dialogo(page, dlg_ref[0])
            try:
                db.deletar_lancamento(lid)
                dados["lancamentos_brutos"] = [
                    it for it in dados["lancamentos_brutos"] if str(it.get("id") or "") != lid
                ]
                novos_sel = set(estado_ref[0].selecionados_ids)
                novos_sel.discard(lid)
                estado_ref[0] = replace(estado_ref[0], selecionados_ids=novos_sel)
                _invalidar_caches_sessao()
                T.mostrar_feedback(page, "Lançamento excluído!", "sucesso")
                _renderizar_tudo()
            except Exception as ex:
                T.mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir lançamento. Tente novamente."), "erro")

        def _confirmar_serie(_=None):
            T.fechar_dialogo(page, dlg_ref[0])
            try:
                sid = str(item.get("serie_id") or item.get("recorrente_id"))
                db.excluir_serie(sid, a_partir_de=str(item.get("data") or "")[:10])
                _invalidar_caches_sessao()
                T.mostrar_feedback(page, "Série excluída a partir desta data!", "sucesso")
                _carregar_dados(forcar=True)
            except Exception as ex:
                T.mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir série. Tente novamente."), "erro")

        acoes: list[ft.Control] = [
            ft.TextButton("Cancelar", on_click=lambda _: T.fechar_dialogo(page, dlg_ref[0])),
            ft.FilledButton(
                "Excluir este",
                style=ft.ButtonStyle(bgcolor=paleta["despesa"], color=ft.Colors.WHITE),
                on_click=_confirmar_unico,
            ),
        ]
        if tem_serie:
            acoes.append(
                ft.FilledButton(
                    "Este e próximos",
                    style=ft.ButtonStyle(bgcolor=paleta["amber"], color=ft.Colors.WHITE),
                    on_click=_confirmar_serie,
                )
            )

        dlg = ft.AlertDialog(
            bgcolor=paleta["surface"],
            title=ft.Text("Confirmar Exclusão", size=16, weight=ft.FontWeight.W_700, color=paleta["text_primary"]),
            content=ft.Text(
                f"Deseja excluir '{item.get('descricao') or 'Lançamento'}' ({formatar_moeda(float(item.get('valor') or 0))})?",
                size=13,
                color=paleta["text_muted"],
            ),
            actions=acoes,
        )
        dlg_ref[0] = dlg
        T.abrir_dialogo(page, dlg)

    # ── 10. Renderização Modular dos Hosts ───────────────────────────────────
    def _renderizar_banner_filtro():
        f_at = filtro_ativo_ref[0]
        if not f_at:
            host_banner_filtro.visible = False
            host_banner_filtro.content = None
            return
        st = estado_ref[0]
        rotulo = formatar_rotulo_filtro_inicial(f_at)
        periodo_br = f"{formatar_data_br(st.data_inicio.isoformat())} a {formatar_data_br(st.data_fim.isoformat())}"
        host_banner_filtro.visible = bool(rotulo)
        host_banner_filtro.content = construir_banner_filtro_inicial(
            paleta,
            rotulo=rotulo,
            periodo_completo=periodo_br,
            on_limpar=_limpar_filtro_inicial,
            visivel=bool(rotulo),
        )

    def _renderizar_command(qtd_pendentes: int):
        st = estado_ref[0]
        if mobile:
            host_command.content = construir_hub_comando_mobile(
                paleta,
                state=st,
                contas=_obter_contas_e_cartoes_para_chips(),
                qtd_filtros_avancados=contar_filtros_avancados_ativos(st),
                txt_busca_control=txt_busca,
                on_open_filtros_sheet=_on_open_filtros_sheet,
                on_select_banco=_on_select_banco,
                on_select_view=_on_select_view,
            )
        else:
            host_command.content = construir_command_card_desktop(
                paleta,
                state=st,
                contas=dados["contas"],
                categorias=dados["categorias"],
                potes=dados["potes"],
                qtd_pendentes=qtd_pendentes,
                txt_busca_control=txt_busca,
                on_export_csv=_on_export_csv,
                on_export_pdf=_on_export_pdf,
                on_select_banco=_on_select_banco,
                on_select_view=_on_select_view,
                on_toggle_preset=_on_toggle_preset,
                on_open_periodo=_abrir_modal_periodo,
                on_select_periodo_preset=_on_select_periodo_preset,
                on_select_categoria=_on_select_categoria,
                on_select_pote=_on_select_pote,
                on_select_status=_on_select_status,
                on_toggle_internos=_on_toggle_internos,
                on_limpar_filtros=_on_limpar_filtros,
            )

    def _renderizar_resultados(recorte: dict[str, Any] | None = None, atualizar: bool = True):
        rec = recorte if recorte is not None else _computar_recorte()
        st = estado_ref[0]
        priv = privacidade_ref[0]

        if mobile:
            host_metrics.content = construir_card_resumo_mobile(
                paleta,
                metricas=rec["metricas"],
                preset_ativo=st.preset_ativo,
                privacidade=priv,
                on_click_entradas=lambda: _on_toggle_preset("receitas"),
                on_click_saidas=lambda: _on_toggle_preset("despesas"),
            )
        else:
            host_metrics.content = construir_metric_cards_strip(
                paleta,
                metricas=rec["metricas"],
                preset_ativo=st.preset_ativo,
                privacidade=priv,
                mobile=False,
                on_click_entradas=lambda: _on_toggle_preset("receitas"),
                on_click_saidas=lambda: _on_toggle_preset("despesas"),
            )

        tem_filtros = bool(
            st.busca_texto.strip()
            or st.conta_cartao_id
            or st.preset_ativo
            or contar_filtros_avancados_ativos(st) > 0
            or filtro_ativo_ref[0]
        )

        if st.view_mode == "saldo_por_banco":
            contas_res = dados["contas_resumo"] or dados["contas"]
            if mobile:
                host_body.content = construir_aba_saldo_banco_mobile(
                    paleta,
                    contas_resumo=contas_res,
                    conta_selecionada_id=st.conta_cartao_id,
                    relatorio_conta=dados["relatorio_conta"],
                    privacidade=priv,
                    on_select_banco=lambda cid: _on_select_banco(cid),
                )
            else:
                host_body.content = construir_visao_saldo_por_banco(
                    paleta,
                    contas_resumo=contas_res,
                    conta_selecionada_id=st.conta_cartao_id,
                    relatorio_conta=dados["relatorio_conta"],
                    privacidade=priv,
                    mobile=False,
                    on_select_banco=lambda cid: _on_select_banco(cid),
                )
        elif st.view_mode == "cartoes_parcelas":
            faturas_para_resumo = list(dados["faturas"] or [])
            alvo_cc = str(st.conta_cartao_id or "").strip()
            if alvo_cc:
                ids_cartoes = {
                    str(c.get("id") or "").strip()
                    for c in (dados["cartoes"] or [])
                    if isinstance(c, dict) and c.get("id")
                } | {
                    str(f.get("cartao_id") or "").strip()
                    for f in faturas_para_resumo
                    if isinstance(f, dict) and f.get("cartao_id")
                }
                if alvo_cc in ids_cartoes:
                    faturas_para_resumo = [
                        f for f in faturas_para_resumo
                        if isinstance(f, dict) and str(f.get("cartao_id") or "").strip() == alvo_cc
                    ]
            resumo_c = resumo_cartoes_parcelas(
                cartoes=dados["cartoes"],
                faturas=faturas_para_resumo,
                lancamentos=rec["filtrados"],
            )
            if mobile:
                host_body.content = construir_aba_cartoes_parcelas_mobile(
                    paleta,
                    resumo_cartoes=resumo_c,
                    cartao_selecionado_id=st.conta_cartao_id,
                    privacidade=priv,
                    on_select_cartao=lambda cid: _on_select_banco(cid),
                )
            else:
                host_body.content = construir_visao_cartoes_parcelas(
                    paleta,
                    resumo_cartoes=resumo_c,
                    cartao_selecionado_id=st.conta_cartao_id,
                    privacidade=priv,
                    mobile=False,
                    on_select_cartao=lambda cid: _on_select_banco(cid),
                )
        else:
            def _on_carregar_mais():
                limite_visivel_ref[0] += _PASSO_PAGINACAO
                _renderizar_resultados()

            if mobile:
                host_body.content = construir_aba_extrato_mobile(
                    paleta,
                    lancamentos=rec["filtrados"],
                    grupos_dia=rec["grupos"],
                    agrupado_por_dia=rec["agrupado"],
                    ordenacao=st.ordenacao,
                    selecionados_ids=st.selecionados_ids,
                    privacidade=priv,
                    tem_filtros_ativos=tem_filtros,
                    on_change_ordenacao=_on_change_ordenacao,
                    on_toggle_select_item=_on_toggle_select_item,
                    on_toggle_status=_on_toggle_status_item,
                    on_edit_item=_on_edit_item,
                    on_delete_item=_on_delete_item,
                    on_limpar_filtros=_on_limpar_filtros,
                    on_novo_lancamento=_on_novo_lancamento,
                    limite_visivel=limite_visivel_ref[0],
                    passo_paginacao=_PASSO_PAGINACAO,
                    on_carregar_mais=_on_carregar_mais,
                )
            else:
                host_body.content = construir_card_extrato_detalhado(
                    paleta,
                    lancamentos=rec["filtrados"],
                    grupos_dia=rec["grupos"],
                    agrupado_por_dia=rec["agrupado"],
                    ordenacao=st.ordenacao,
                    selecionados_ids=st.selecionados_ids,
                    privacidade=priv,
                    mobile=False,
                    tem_filtros_ativos=tem_filtros,
                    on_change_ordenacao=_on_change_ordenacao,
                    on_toggle_select_all=_on_toggle_select_all,
                    on_toggle_select_item=_on_toggle_select_item,
                    on_filter_conta=lambda cid: _on_select_banco(cid),
                    on_toggle_status=_on_toggle_status_item,
                    on_edit_item=_on_edit_item,
                    on_delete_item=_on_delete_item,
                    on_limpar_filtros=_on_limpar_filtros,
                    on_novo_lancamento=_on_novo_lancamento,
                    limite_visivel=limite_visivel_ref[0],
                    passo_paginacao=_PASSO_PAGINACAO,
                    on_carregar_mais=_on_carregar_mais,
                )

        resumo_sel = rec["resumo_sel"]
        qtd_sel = int(resumo_sel.get("quantidade", 0) or 0)
        if mobile:
            bulk_ctrl = construir_barra_lote_mobile(
                paleta,
                quantidade=qtd_sel,
                soma_liquida=float(resumo_sel.get("soma_liquida", 0.0) or 0.0),
                privacidade=priv,
                on_marcar_pago=_on_bulk_marcar_pago,
                on_excluir_lote=_on_bulk_excluir,
                on_alterar_pote=_on_bulk_alterar_pote,
                on_limpar_selecao=_on_limpar_selecao,
            )
        else:
            bulk_ctrl = construir_floating_bulk_bar(
                paleta,
                quantidade=qtd_sel,
                soma_liquida=float(resumo_sel.get("soma_liquida", 0.0) or 0.0),
                privacidade=priv,
                mobile=False,
                on_marcar_pago=_on_bulk_marcar_pago,
                on_alterar_pote=_on_bulk_alterar_pote,
                on_limpar_selecao=_on_limpar_selecao,
            )
        host_bulk.visible = (qtd_sel >= 1)
        host_bulk.content = bulk_ctrl.content

        if atualizar:
            _update_hosts(host_metrics, host_body, host_bulk)

    def _renderizar_tudo(atualizar: bool = True):
        if txt_periodo_mobile is not None:
            st_p = estado_ref[0]
            txt_periodo_mobile.value = formatar_intervalo_mobile(st_p.data_inicio, st_p.data_fim)
        rec = _computar_recorte()
        _renderizar_banner_filtro()
        _renderizar_command(rec["qtd_pendentes"])
        _renderizar_resultados(recorte=rec, atualizar=False)
        if atualizar:
            _update_hosts(host_banner_filtro, host_command, host_metrics, host_body, host_bulk)

    # ── 11. Carregamento Assíncrono (Supabase Client) ────────────────────────
    async def _carregar_relatorio_conta_async():
        st = estado_ref[0]
        contas_base = dados["contas_resumo"] or dados["contas"]
        alvo_id = st.conta_cartao_id or (str(contas_base[0].get("id")) if contas_base else None)
        if not alvo_id:
            dados["relatorio_conta"] = None
            _renderizar_resultados()
            return
        try:
            fn_rel = getattr(db, "obter_relatorio_conta_async", None)
            if callable(fn_rel):
                dados["relatorio_conta"] = await fn_rel(
                    alvo_id,
                    st.data_inicio.isoformat(),
                    st.data_fim.isoformat(),
                )
        except Exception:
            dados["relatorio_conta"] = None
        _renderizar_resultados()

    async def _carregar_visao_banco_async(forcar: bool = False):
        st = estado_ref[0]
        b_key = (st.data_inicio.isoformat(), st.data_fim.isoformat(), st.conta_cartao_id)
        if not forcar and dados.get("ultima_carga_banco_key") == b_key and dados.get("contas_resumo"):
            _renderizar_resultados()
            return
        try:
            fn_res = getattr(db, "obter_lista_contas_resumo_async", None)
            if callable(fn_res):
                res = await fn_res(st.data_inicio.isoformat(), st.data_fim.isoformat())
                if isinstance(res, dict) and isinstance(res.get("contas"), list):
                    dados["contas_resumo"] = res["contas"]
                elif isinstance(res, list):
                    dados["contas_resumo"] = res
        except Exception:
            pass
        dados["ultima_carga_banco_key"] = b_key
        await _carregar_relatorio_conta_async()

    async def _carregar_visao_cartoes_async(forcar: bool = False):
        st = estado_ref[0]
        c_key = (st.data_fim.month, st.data_fim.year)
        if not forcar and dados.get("ultima_carga_cartoes_key") == c_key and dados.get("faturas"):
            _renderizar_resultados()
            return

        async def _f_cartoes():
            fn_cartoes = getattr(db, "listar_cartoes", None)
            if callable(fn_cartoes):
                return await asyncio.to_thread(fn_cartoes)
            return None

        async def _f_faturas():
            fn_fat = getattr(db, "listar_faturas_async", None)
            if callable(fn_fat):
                return await fn_fat(mes=st.data_fim.month, ano=st.data_fim.year)
            return None

        res_c, res_f = await asyncio.gather(_f_cartoes(), _f_faturas(), return_exceptions=True)
        if isinstance(res_c, list):
            dados["cartoes"] = res_c
        if isinstance(res_f, list):
            dados["faturas"] = res_f
        dados["ultima_carga_cartoes_key"] = c_key
        _renderizar_resultados()

    async def _carregar_dados_async(forcar: bool = False):
        st = estado_ref[0]
        d_ini = st.data_inicio.isoformat()
        d_fim = st.data_fim.isoformat()
        carga_key = (d_ini, d_fim, st.incluir_transferencias_demboxes)
        if not forcar and dados["ultima_carga_key"] == carga_key and dados["lancamentos_brutos"]:
            _renderizar_tudo()
            return

        dados["carregando"] = True
        try:
            async def _fetch_lancamentos():
                fn_aud = getattr(db, "obter_lancamentos_auditoria_periodo_async", None)
                if callable(fn_aud):
                    return await fn_aud(
                        d_ini,
                        d_fim,
                        incluir_transferencias_demboxes=st.incluir_transferencias_demboxes,
                        limite=500,
                    )
                fn_sync = getattr(db, "obter_lancamentos_auditoria_periodo", None)
                if callable(fn_sync):
                    return await asyncio.to_thread(
                        fn_sync,
                        d_ini,
                        d_fim,
                        None,
                        st.incluir_transferencias_demboxes,
                        500,
                    )
                return []

            async def _fetch_contas():
                fn_c = getattr(db, "listar_contas", None)
                if callable(fn_c):
                    return await asyncio.to_thread(fn_c)
                return []

            async def _fetch_categorias():
                fn_cat = getattr(db, "listar_categorias_async", None)
                if callable(fn_cat):
                    return await fn_cat()
                fn_cat_s = getattr(db, "listar_categorias", None)
                if callable(fn_cat_s):
                    return await asyncio.to_thread(fn_cat_s)
                return []

            async def _fetch_potes():
                fn_p = getattr(db, "listar_potes_async", None)
                if callable(fn_p):
                    return await fn_p()
                fn_p_s = getattr(db, "listar_potes", None)
                if callable(fn_p_s):
                    return await asyncio.to_thread(fn_p_s)
                return list(POTES_PADRAO)

            async def _fetch_cartoes():
                fn_cartoes = getattr(db, "listar_cartoes", None)
                if callable(fn_cartoes):
                    return await asyncio.to_thread(fn_cartoes)
                return []

            res_lancs, res_contas, res_cats, res_potes, res_cartoes = await asyncio.gather(
                _fetch_lancamentos(),
                _fetch_contas(),
                _fetch_categorias(),
                _fetch_potes(),
                _fetch_cartoes(),
                return_exceptions=True,
            )

            if isinstance(res_lancs, list):
                dados["lancamentos_brutos"] = res_lancs
            if isinstance(res_contas, list):
                dados["contas"] = res_contas
            if isinstance(res_cats, list):
                dados["categorias"] = res_cats
            if isinstance(res_potes, list) and res_potes:
                dados["potes"] = res_potes
            if isinstance(res_cartoes, list):
                dados["cartoes"] = res_cartoes

            dados["ultima_carga_key"] = carga_key

            if st.view_mode == "saldo_por_banco":
                await _carregar_visao_banco_async()
            elif st.view_mode == "cartoes_parcelas":
                await _carregar_visao_cartoes_async()
        finally:
            dados["carregando"] = False
            _renderizar_tudo()

    def _carregar_dados(forcar: bool = False):
        _executar_async(page, _carregar_dados_async, forcar)

    def _on_pull_refresh():
        for tipo_cache in ("dashboard", "lancamentos", "contas", "cartoes", "faturas", "categorias", "potes"):
            try:
                db.invalidar_cache(tipo_cache)
            except Exception:
                pass
        try:
            from services.dashboard_service import invalidate_dashboard_cache
            invalidate_dashboard_cache(page)
        except Exception:
            pass
        _carregar_dados(forcar=True)

    def _ao_mudar_privacidade(oculto: bool | None = None):
        if oculto is None:
            privacidade_ref[0] = bool(storage.obter_modo_privacidade(page))
        else:
            privacidade_ref[0] = bool(oculto)
        _renderizar_resultados()

    # Renderização inicial síncrona (garante árvore completa e hidratável desde o 1º frame)
    _renderizar_tudo(atualizar=False)

    # Dispara carga assíncrona inicial reutilizando caches de sessão frescos
    _carregar_dados(forcar=False)

    # ── 12. Montagem do Conteúdo + Shell com Header Global Refatorado ────────
    conteudo_interno = ft.Column(
        data="relatorios_auditoria_root",
        spacing=12 if mobile else 16,
        controls=[
            host_banner_filtro,
            host_command,
            host_metrics,
            host_body,
            ft.Container(
                height=16 if mobile else 64,
                data="relatorios_mobile_bottom_spacer" if mobile else None,
            ),
        ],
    )

    raw_w = getattr(page, "width", None)
    largura_tela = float(raw_w) if isinstance(raw_w, (int, float)) and raw_w > 0 else 1280.0
    conteudo_final: ft.Control = (
        ft.Container(
            alignment=ft.Alignment(0, -1),
            content=ft.Container(
                width=1260,
                content=conteudo_interno,
            ),
        )
        if (not mobile and largura_tela >= 1520)
        else conteudo_interno
    )

    view = criar_shell(
        page,
        rota_ativa=ROTA_RELATORIOS,
        conteudo=conteudo_final,
        titulo="Relatórios" if mobile else "Relatórios & Auditoria",
        subtitulo="Filtros avançados, extratos detalhados e auditoria",
        mostrar_seletor_periodo=False,
        overlay_conteudo=host_bulk,
        relatorios_periodo_text=txt_periodo_mobile,
        on_relatorios_periodo_click=_abrir_modal_periodo,
        on_relatorios_export_click=_on_open_exportar_mobile,
        on_perfil_change=lambda _: (_invalidar_caches_sessao(), _carregar_dados(forcar=True)),
        on_privacy_change=_ao_mudar_privacidade,
        on_lancamento_saved=lambda: (_invalidar_caches_sessao(), _carregar_dados(forcar=True)),
        on_refresh=_on_pull_refresh,
    )
    view_ref[0] = view

    # Alternância limpa Mobile (<1024px) <-> Desktop (>=1024px) em resize
    _tok_view = nav_guard.capturar(page)
    _prev_on_resize = getattr(page, "on_resize", None)

    def _on_resize_relatorios(e=None) -> None:
        if callable(_prev_on_resize):
            try:
                _prev_on_resize(e)
            except Exception:
                pass
        if nav_guard.vigente(page, _tok_view) and (is_mobile_contas_cartoes(page) != mobile):
            fn_reb = getattr(page, "_reconstruir_rota", None)
            if callable(fn_reb):
                try:
                    fn_reb(forcar_rebuild=True)
                except Exception:
                    pass

    try:
        page.on_resize = _on_resize_relatorios
    except Exception:
        pass

    # Contrato obrigatório preservado (`tests/test_dashboard_desktop.py:1481-1551`)
    view.filtro_inicial_ativo = dict(filtro_inicial_sessao) if filtro_inicial_sessao else None
    view.limpar_filtro_inicial = _limpar_filtro_inicial

    # Hooks limpos para testes de integração de UI (sem quebrar Flet)
    view._relatorios_debug = {
        "estado_ref": estado_ref,
        "dados": dados,
        "privacidade_ref": privacidade_ref,
        "renderizar_tudo": _renderizar_tudo,
        "carregar_async": _carregar_dados_async,
        "carregar_visao_banco_async": _carregar_visao_banco_async,
        "exportar_async": _exportar_async,
        "marcar_pago_lote_async": _marcar_selecionados_pago_async,
        "excluir_lote_async": _excluir_selecionados_lote_async,
        "ao_mudar_privacidade": _ao_mudar_privacidade,
    }
    return view
