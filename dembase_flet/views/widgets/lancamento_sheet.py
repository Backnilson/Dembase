"""
=============================================================================
DemBase v3 — views/widgets/lancamento_sheet.py (Flet 1.0.1)
Hospedeiro responsivo para o formulário de lançamentos:
- Mobile (<768px): BottomSheet rolável (scrollable=True) com drag handle.
- Desktop (>=768px): AlertDialog compacto com title, content e actions nativos.
Gerencia ciclo de vida via page.show_dialog / page.pop_dialog (Flet 1.0.1),
suporte à tecla ESC, persistência e edição de séries/recorrências.
=============================================================================
"""
from __future__ import annotations

import asyncio
import time
from datetime import date, datetime
from typing import Callable, Optional

import flet as ft

from core.lancamento_state import LancamentoFormState
from core.potes import obter_regra_pote, eh_pote_investimento
from core.responsive import is_mobile
import core.theme as T
from core.theme import pad, borda, mostrar_feedback
import services.supabase_client as db
import services.potes_service as potes_svc
from views.widgets.lancamento_form import LancamentoForm
from core import security as _sec


def _cache_formulario_quente(lancamento: Optional[dict] = None) -> bool:
    """Retorna True se todos os cadastros usados pelo formulário já estão em RAM."""
    try:
        if any(
            db.obter_cache(k) is None
            for k in ("contas", "cartoes", "categorias", "membros", "caixinhas_opcoes")
        ):
            return False
        if db.obter_cache("subcategorias", subchave="__todas__") is None:
            return False
        if db.obter_cache("lancamentos", subchave="__memoria_autofill__") is None:
            return False
        if isinstance(lancamento, dict) and lancamento.get("categoria_id"):
            cat = str(lancamento["categoria_id"]).strip()
            if db.obter_cache("subcategorias", subchave=cat) is None:
                return False
        return True
    except Exception:
        return False


def _preaquecer_formulario(lancamento: Optional[dict] = None) -> None:
    """
    Pré-carrega (em paralelo fora do event loop) tudo que o formulário consulta
    ao abrir. Com o cache RAM aquecido, abrir_lancamento() monta o modal em 0ms.
    """
    from concurrent.futures import ThreadPoolExecutor

    funcoes = [
        db.listar_contas,
        db.listar_cartoes,
        db.listar_categorias,
        db.listar_membros,
        db.listar_caixinhas_opcoes,
        db.listar_subcategorias,
        potes_svc.carregar_potes,
    ]
    if hasattr(db, "obter_memoria_lancamentos"):
        funcoes.append(db.obter_memoria_lancamentos)
    if hasattr(db, "listar_pessoas_emprestimo"):
        funcoes.append(db.listar_pessoas_emprestimo)
    if isinstance(lancamento, dict) and lancamento.get("categoria_id"):
        cat = str(lancamento["categoria_id"])
        funcoes.append(lambda: db.listar_subcategorias(cat))
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(fn) for fn in funcoes]
        for f in futs:
            try:
                f.result(timeout=8)
            except Exception:
                pass


async def abrir_lancamento_async(page: ft.Page, **kwargs) -> None:
    """
    Versão não bloqueante de abrir_lancamento: se o cache RAM já estiver quente,
    abre instantaneamente em 0ms; caso contrário pré-aquece em paralelo em thread.
    """
    alvo_cache = kwargs.get("lancamento") or kwargs.get("prefill")
    if not _cache_formulario_quente(alvo_cache):
        await asyncio.to_thread(_preaquecer_formulario, alvo_cache)
    abrir_lancamento(page, **kwargs)


def abrir_lancamento(
    page: ft.Page,
    tipo_inicial: Optional[str] = None,
    lancamento: Optional[dict] = None,
    on_saved: Optional[Callable[[], None]] = None,
    conta_inicial: Optional[str] = None,
    cartao_inicial: Optional[str] = None,
    categoria_inicial: Optional[str] = None,
    regra_inicial: Optional[str] = None,
    pote_inicial: Optional[str] = None,
    prefill: Optional[dict] = None,
    referencia_transcricao: Optional[str] = None,
    on_saved_id: Optional[Callable[[Optional[str]], None]] = None,
    conta_origem_id: Optional[str] = None,
):
    """
    Abre o modal/bottom sheet de criação ou edição de lançamento financeiro.
    Usa a pilha nativa de diálogos do Flet 1.0.1 (page.show_dialog / page.pop_dialog).
    """
    _agora = time.monotonic()
    if _agora - getattr(page, "_dembase_lanc_ts", 0.0) < 1.5:
        return
    page._dembase_lanc_ts = _agora

    raw_id = None
    if lancamento is not None and isinstance(lancamento, dict):
        raw_id = lancamento.get("id") or lancamento.get("lancamento_id") or lancamento.get("id_lancamento")
    is_edicao = bool(raw_id)

    # 1. Montagem do Estado
    state = LancamentoFormState()
    if is_edicao:
        state.lancamento_id = str(raw_id)
        state.serie_id = str(lancamento.get("serie_id")) if lancamento.get("serie_id") else None
        state.recorrente_id = str(lancamento.get("recorrente_id")) if lancamento.get("recorrente_id") else None
        state.mudar_tipo(lancamento.get("tipo", "Despesa"))
        state.subtipo = lancamento.get("subtipo") or state.tipo
        state.forma_movimentacao = lancamento.get("forma_movimentacao", "Pix")
        state.descricao = lancamento.get("descricao") or ""
        state.valor = float(lancamento.get("valor", 0.0))
        state.conta_id = str(lancamento.get("conta_id")) if lancamento.get("conta_id") else None
        state.cartao_id = str(lancamento.get("cartao_id")) if lancamento.get("cartao_id") else None
        state.caixinha_id = str(lancamento.get("caixinha_id")) if lancamento.get("caixinha_id") else None
        state.caixinha_id_original = state.caixinha_id if str(lancamento.get("subtipo") or "").strip().lower() != "provisionamento" else None
        if state.caixinha_id and str(state.subtipo or "").strip().lower() != "provisionamento":
            state.forma_movimentacao = "Caixinha"
            state.conta_id = None
        state.categoria_id = str(lancamento.get("categoria_id")) if lancamento.get("categoria_id") else None
        state.subcategoria_id = str(lancamento.get("subcategoria_id")) if lancamento.get("subcategoria_id") else None
        state.destino_id = str(lancamento.get("destino_id")) if lancamento.get("destino_id") else None
        state.membro_id = str(lancamento.get("membro_id")) if lancamento.get("membro_id") else None
        regra_salva = lancamento.get("regra")
        pote_salvo = lancamento.get("pote_id")
        state.pote_id = str(pote_salvo) if pote_salvo else None
        state.regra = obter_regra_pote(regra_salva or pote_salvo)
        state.fatura_id = str(lancamento.get("fatura_id")) if lancamento.get("fatura_id") else None
        faturas_rel = lancamento.get("faturas") if isinstance(lancamento.get("faturas"), dict) else {}
        state.fatura_status = (
            lancamento.get("fatura_status")
            or faturas_rel.get("status")
            or ("paga" if (state.eh_credito and lancamento.get("status") == "Pago") else None)
        )
        state.hora = int(lancamento.get("hora", 12)) if lancamento.get("hora") is not None else 12
        if state.eh_credito:
            state.status_pago = (str(state.fatura_status or "").lower() == "paga")
        else:
            state.status_pago = (lancamento.get("status") == "Pago")
        state.status_manual = True  # Em edição, status gravado tem prioridade absoluta

        # Inicializa dados específicos de compras parceladas
        p_atual = lancamento.get("parcela_atual")
        if p_atual is not None:
            try:
                state.parcela_atual = int(p_atual)
            except Exception:
                pass

        t_parc = lancamento.get("total_parcelas")
        if t_parc is not None:
            try:
                tot_int = int(t_parc)
                if tot_int > 0:
                    state.total_parcelas_original = tot_int
                    state.quantidade = tot_int
            except Exception:
                pass

        # Se tiver serie_id mas os campos de parcela vieram nulos, busca resumo da série
        if state.serie_id and (state.parcela_atual is None or state.total_parcelas_original is None):
            try:
                resumo_s = db.obter_resumo_serie_parcelamento(state.serie_id)
                if resumo_s.get("sucesso") and resumo_s.get("parcelas"):
                    parcs = resumo_s["parcelas"]
                    curr = next((p for p in parcs if str(p.get("id")) == str(state.lancamento_id)), None)
                    if curr:
                        if state.parcela_atual is None:
                            state.parcela_atual = curr.get("parcela_atual") or 1
                        if state.total_parcelas_original is None:
                            tot_orig = curr.get("total_parcelas") or resumo_s.get("max_parcela") or len(parcs)
                            state.total_parcelas_original = int(tot_orig)
                            state.quantidade = int(tot_orig)
                        if not state.fatura_id and curr.get("fatura_id"):
                            state.fatura_id = str(curr.get("fatura_id"))
            except Exception as ex_load_serie:
                print(f"[LancamentoSheet] Aviso ao carregar detalhes da série: {_sec.sanitizar_mensagem_log(ex_load_serie)}")

        state.fatura_id_original = state.fatura_id

        # Se for compra parcelada no cartão, ajusta cálculo para modo parcela
        if state.is_compra_parcelada and state.quantidade > 1:
            state.modo_calculo_parcela = "parcela"
            state.definir_valor_parcela(state.valor)

        d_raw = lancamento.get("data_compra") or lancamento.get("data")
        if isinstance(d_raw, str):
            try:
                state.data_selecionada = datetime.fromisoformat(d_raw[:10]).date()
            except Exception:
                state.data_selecionada = date.today()
        elif isinstance(d_raw, (date, datetime)):
            state.data_selecionada = d_raw if isinstance(d_raw, date) else d_raw.date()

        dv_raw = lancamento.get("data_vencimento")
        if isinstance(dv_raw, str) and dv_raw[:10]:
            try:
                state.data_vencimento = datetime.fromisoformat(dv_raw[:10]).date()
            except Exception:
                state.data_vencimento = None
        elif isinstance(dv_raw, (date, datetime)):
            state.data_vencimento = dv_raw if isinstance(dv_raw, date) else dv_raw.date()

        dp_raw = lancamento.get("data_pagamento")
        if isinstance(dp_raw, str) and dp_raw[:10]:
            try:
                state.data_pagamento = datetime.fromisoformat(dp_raw[:10]).date()
            except Exception:
                state.data_pagamento = None
        elif isinstance(dp_raw, (date, datetime)):
            state.data_pagamento = dp_raw if isinstance(dp_raw, date) else dp_raw.date()

        cm_raw = lancamento.get("competencia_mes")
        if isinstance(cm_raw, str) and cm_raw[:10]:
            try:
                cm_dt = datetime.fromisoformat(cm_raw[:10]).date()
                state.competencia_mes = date(cm_dt.year, cm_dt.month, 1)
            except Exception:
                state.competencia_mes = None
        elif isinstance(cm_raw, (date, datetime)):
            cm_dt = cm_raw if isinstance(cm_raw, date) else cm_raw.date()
            state.competencia_mes = date(cm_dt.year, cm_dt.month, 1)

        if lancamento.get("tipo_recorrencia") == "fixa" or bool(lancamento.get("recorrente_id")):
            state.is_fixa = True

        state.is_emprestimo = bool(lancamento.get("is_emprestimo", False)) and state.eh_despesa
        state.emprestimo_pessoa = str(lancamento.get("emprestimo_pessoa") or "").strip()
        pr_raw = lancamento.get("emprestimo_previsao_retorno")
        if isinstance(pr_raw, str) and pr_raw[:10]:
            try:
                state.emprestimo_previsao_retorno = datetime.fromisoformat(pr_raw[:10]).date()
            except Exception:
                state.emprestimo_previsao_retorno = None
        elif isinstance(pr_raw, (date, datetime)):
            state.emprestimo_previsao_retorno = pr_raw if isinstance(pr_raw, date) else pr_raw.date()

        state.mais_detalhes_aberto = True
    else:
        from core.membro_state import obter_membro_padrao_para_lancamento
        pf = prefill if isinstance(prefill, dict) else {}
        conta_ref = pf.get("conta_id") or pf.get("conta_origem_id") or conta_inicial or conta_origem_id
        cartao_ref = pf.get("cartao_id") or cartao_inicial
        state.membro_id = (
            str(pf["membro_id"])
            if pf.get("membro_id")
            else obter_membro_padrao_para_lancamento(
                page,
                conta_id=conta_ref,
                cartao_id=cartao_ref,
            )
        )

        tipo_pf = pf.get("tipo") or tipo_inicial
        if tipo_pf:
            state.mudar_tipo(str(tipo_pf))

        if pf.get("forma_movimentacao"):
            state.mudar_forma(str(pf["forma_movimentacao"]))
        elif pf.get("cartao_id") or cartao_inicial:
            state.mudar_tipo("Despesa")
            state.mudar_forma("Crédito")

        if pf.get("caixinha_id") and state.eh_despesa:
            state.mudar_forma("Caixinha")
            state.caixinha_id = str(pf["caixinha_id"])
            state.conta_id = None
        elif pf.get("cartao_id") or cartao_inicial:
            state.cartao_id = str(pf.get("cartao_id") or cartao_inicial)
        elif conta_ref:
            state.conta_id = str(conta_ref)

        if pf.get("destino_id") and state.eh_transferencia:
            state.destino_id = str(pf["destino_id"])

        if pf.get("descricao") is not None:
            state.descricao = str(pf.get("descricao") or "")

        if pf.get("valor") is not None:
            try:
                val_pf = float(pf["valor"] or 0.0)
                if val_pf > 0:
                    state.valor = round(val_pf, 2)
            except (TypeError, ValueError):
                pass

        d_pf = pf.get("data") or pf.get("data_compra")
        if isinstance(d_pf, str) and d_pf[:10]:
            try:
                state.atualizar_data(datetime.fromisoformat(d_pf[:10]).date())
            except Exception:
                pass
        elif isinstance(d_pf, (date, datetime)):
            state.atualizar_data(d_pf if isinstance(d_pf, date) else d_pf.date())

        if pf.get("hora") is not None:
            try:
                state.hora = max(0, min(23, int(pf["hora"])))
            except (TypeError, ValueError):
                pass

        cat_pf = pf.get("categoria_id") or categoria_inicial
        if cat_pf:
            state.categoria_id = str(cat_pf)
        if pf.get("subcategoria_id"):
            state.subcategoria_id = str(pf["subcategoria_id"])

        regra_pf = pf.get("regra") or regra_inicial
        pote_pf = pf.get("pote_id") or pote_inicial
        if regra_pf and state.eh_despesa:
            state.regra = obter_regra_pote(regra_pf)
        if pote_pf and state.eh_despesa:
            state.pote_id = str(pote_pf)
            state.regra = obter_regra_pote(pote_pf)

        cm_pf = pf.get("competencia_mes")
        if isinstance(cm_pf, str) and cm_pf[:10]:
            try:
                cm_dt = datetime.fromisoformat(cm_pf[:10]).date()
                state.competencia_mes = date(cm_dt.year, cm_dt.month, 1)
            except Exception:
                state.competencia_mes = None
        elif isinstance(cm_pf, (date, datetime)):
            cm_dt = cm_pf if isinstance(cm_pf, date) else cm_pf.date()
            state.competencia_mes = date(cm_dt.year, cm_dt.month, 1)

        tot_parc_pf = pf.get("total_parcelas") or pf.get("quantidade")
        if tot_parc_pf is not None and state.eh_credito:
            try:
                qtd_pf = int(tot_parc_pf)
                if qtd_pf > 1:
                    state.quantidade = qtd_pf
                    state.modo_calculo_parcela = "total"
                    if state.valor > 0:
                        state.definir_valor_total(state.valor)
            except (TypeError, ValueError):
                pass

        if state.eh_credito:
            # Compras no crédito (inclusive rascunhos /voz editados) NUNCA nascem como pagas;
            # a fatura aberta é recalculada automaticamente por data_compra + dia_fechamento.
            state.status_pago = False
            state.status_manual = False
        elif pf.get("status"):
            st_pf = str(pf["status"]).strip().lower()
            if st_pf in ("pago", "pendente"):
                state.status_pago = (st_pf == "pago")
                state.status_manual = True

        if pf.get("is_emprestimo") and state.eh_despesa:
            state.is_emprestimo = True
            state.emprestimo_pessoa = str(pf.get("emprestimo_pessoa") or "").strip()
            pr_pf = pf.get("emprestimo_previsao_retorno")
            if isinstance(pr_pf, str) and pr_pf[:10]:
                try:
                    state.emprestimo_previsao_retorno = datetime.fromisoformat(pr_pf[:10]).date()
                except Exception:
                    state.emprestimo_previsao_retorno = None
            elif isinstance(pr_pf, (date, datetime)):
                state.emprestimo_previsao_retorno = pr_pf if isinstance(pr_pf, date) else pr_pf.date()

    # 2. Instanciação do formulário
    form = LancamentoForm(page, state)
    if pote_inicial or regra_inicial or (isinstance(prefill, dict) and (prefill.get("pote_id") or prefill.get("regra"))):
        form._pote_escolhido_manualmente = True

    # 3. Controle de Fechamento e Tecla ESC (Flet 1.0.1)
    mobile = is_mobile(page)
    container_dialog: Optional[ft.DialogControl] = None
    prev_keyboard_handler = getattr(page, "on_keyboard_event", None)
    ja_fechado = [False]

    def _restaurar_teclado():
        try:
            page.on_keyboard_event = prev_keyboard_handler
        except Exception:
            pass

    def fechar_dialog(_=None):
        """
        Fecha ESTE painel por referência explícita (S5). `page.pop_dialog()` fecha o "último
        diálogo aberto" da pilha, que pode ser outro (ex.: seletor de data/modal interno),
        deixando o painel aberto. Usa pop_dialog apenas como fallback.
        """
        nonlocal container_dialog
        ainda_aberto = container_dialog is not None and bool(getattr(container_dialog, "open", False))
        if ja_fechado[0] and not ainda_aberto:
            return
        ja_fechado[0] = True
        _restaurar_teclado()

        fechou = False
        if container_dialog is not None:
            try:
                container_dialog.open = False
                container_dialog.update()
                fechou = True
            except Exception:
                fechou = False
        if not fechou:
            try:
                page.pop_dialog()
            except Exception:
                pass

        try:
            page.update()
        except Exception:
            pass

    async def fechar_dialog_async(_=None):
        fechar_dialog()

    def _ao_dispensar_dialog(_=None):
        ja_fechado[0] = True
        _restaurar_teclado()

    def _ao_pressionar_tecla(e: ft.KeyboardEvent):
        if e.key == "Escape":
            fechar_dialog()
        elif callable(prev_keyboard_handler):
            prev_keyboard_handler(e)

    page.on_keyboard_event = _ao_pressionar_tecla

    # 4. Botões de Ação
    texto_botao_acao = "Salvar Alterações" if is_edicao else "Confirmar Lançamento"

    def _conteudo_padrao_btn_salvar() -> ft.Control:
        return ft.Row(
            controls=[
                ft.Icon(ft.Icons.CHECK_ROUNDED, size=18, color=T.ON_PRIMARY),
                ft.Text(
                    texto_botao_acao,
                    size=14,
                    weight=ft.FontWeight.BOLD,
                    color=T.ON_PRIMARY,
                ),
            ],
            spacing=8,
            tight=True,
            alignment=ft.MainAxisAlignment.CENTER,
        )

    btn_salvar = ft.FilledButton(
        content=_conteudo_padrao_btn_salvar(),
        height=44,
        style=ft.ButtonStyle(
            bgcolor=T.PRIMARY,
            color=T.ON_PRIMARY,
            padding=pad(h=22, v=10),
            shape=ft.RoundedRectangleBorder(radius=10),
        ),
    )

    btn_cancelar = ft.TextButton(
        content=ft.Text("Cancelar", size=14, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
        height=44,
        style=ft.ButtonStyle(
            padding=pad(h=16, v=10),
            shape=ft.RoundedRectangleBorder(radius=10),
        ),
        on_click=fechar_dialog_async,
    )
    btn_cancelar._dembase_bypass_guard = True  # S5: nunca descartar clique de fechar

    salvando_lock = [False]


    def executar_salvamento(modo_serie: str = "individual", aplicar_cascata: bool = False, redimensionar: bool = False):
        if salvando_lock[0]:
            return
        salvando_lock[0] = True
        btn_salvar.disabled = True
        btn_salvar.content = ft.Row(
            controls=[
                ft.ProgressRing(width=16, height=16, stroke_width=2, color=T.ON_PRIMARY),
                ft.Text("Salvando...", size=14, weight=ft.FontWeight.BOLD, color=T.ON_PRIMARY),
            ],
            spacing=8,
            tight=True,
            alignment=ft.MainAxisAlignment.CENTER,
        )
        try:
            btn_salvar.update()
        except Exception:
            try:
                page.update()
            except Exception:
                pass

        def _gravar_no_banco_sync() -> tuple[str, Optional[str]]:
            tipo_db = (
                "Transferência"
                if state.eh_transferencia
                else ("Receita" if state.eh_receita else "Despesa")
            )
            desc_final = (state.descricao or "").strip()
            if not desc_final:
                desc_final = "Transferência" if state.eh_transferencia else tipo_db

            eh_cx = state.eh_caixinha
            eh_prov = (
                state.eh_provisionamento
                or (
                    is_edicao
                    and isinstance(lancamento, dict)
                    and str(lancamento.get("subtipo") or "").strip().lower() == "provisionamento"
                )
            )
            conta_id_final = (
                form._obter_conta_id(state.conta_id)
                if (not state.eh_credito and not eh_cx)
                else None
            )
            cartao_id_final = form._obter_cartao_id(state.cartao_id) if state.eh_credito else None
            if state.eh_despesa and eh_cx:
                caixinha_id_final = form._obter_caixinha_id(state.caixinha_id)
            elif eh_prov:
                cid_prov = state.caixinha_id or (
                    lancamento.get("caixinha_id") if isinstance(lancamento, dict) else None
                )
                caixinha_id_final = (
                    form._obter_caixinha_id(cid_prov)
                    or (str(cid_prov).strip() if cid_prov else None)
                )
            else:
                caixinha_id_final = None
            eh_emprestimo = bool(state.is_emprestimo and state.eh_despesa and not eh_cx)
            cat_id_final = (
                form._obter_cat_id(state.categoria_id)
                if (not state.eh_transferencia and not eh_emprestimo)
                else None
            )
            subcat_id_final = (
                form._obter_subcat_id(state.subcategoria_id)
                if (not state.eh_transferencia and not eh_emprestimo)
                else None
            )
            destino_id_final = form._obter_conta_id(state.destino_id) if state.eh_transferencia else None

            subtipo_final = (
                "Provisionamento"
                if eh_prov
                else (
                    "Consumo Caixinha"
                    if eh_cx
                    else (state.subtipo if (is_edicao and state.subtipo) else tipo_db)
                )
            )

            # Resolução da Fatura Manual (se selecionada pelo usuário)
            fatura_id_final = None
            fatura_destino_obj = None
            if state.eh_credito and cartao_id_final and state.fatura_id:
                fat_str = str(state.fatura_id).strip()
                if fat_str.startswith("futura_"):
                    try:
                        fat_obj = db.obter_ou_criar_fatura_por_mes_ano(
                            cartao_id_final,
                            state.fatura_manual_mes,
                            state.fatura_manual_ano,
                        )
                        if fat_obj and fat_obj.get("id"):
                            fatura_id_final = str(fat_obj["id"])
                            fatura_destino_obj = fat_obj
                    except Exception as ex_fat:
                        print(f"[LancamentoSheet] Aviso ao criar fatura futura: {_sec.sanitizar_mensagem_log(ex_fat)}")
                else:
                    fatura_id_final = fat_str
                    try:
                        fatura_destino_obj = db.obter_fatura_por_id(fatura_id_final)
                    except Exception:
                        fatura_destino_obj = None

            if state.eh_credito:
                st_fat_dest = str((fatura_destino_obj or {}).get("status") or "").lower()
                fat_dest_liquidada = (
                    st_fat_dest == "paga"
                    and (
                        float((fatura_destino_obj or {}).get("valor_pago") or 0) > 0
                        or bool((fatura_destino_obj or {}).get("data_pagamento"))
                    )
                )
                if fat_dest_liquidada:
                    status_final = "Pago"
                elif is_edicao and str(state.fatura_status or "").lower() == "paga" and not state.fatura_foi_alterada:
                    status_final = "Pago"
                else:
                    status_final = "Pendente"
            else:
                status_final = "Pago" if (state.status_pago or state.eh_transferencia) else "Pendente"

            pote_id_final = None
            potes_disp = []
            if state.eh_despesa and not eh_emprestimo:
                import uuid as _uuid_mod

                def _eh_uuid_valido(val) -> bool:
                    if not val:
                        return False
                    try:
                        _uuid_mod.UUID(str(val).strip())
                        return True
                    except (ValueError, TypeError, AttributeError):
                        return False

                potes_disp = getattr(form, "_potes_cache", None) or []
                if not potes_disp:
                    try:
                        potes_disp = potes_svc.carregar_potes() or []
                    except Exception:
                        potes_disp = []

                cand_pote = str(state.pote_id).strip() if state.pote_id else ""
                if cand_pote and _eh_uuid_valido(cand_pote):
                    ids_reais = {
                        str(getattr(p, "id", None) or (p.get("id") if isinstance(p, dict) else "")).strip().lower():
                        str(getattr(p, "id", None) or (p.get("id") if isinstance(p, dict) else "")).strip()
                        for p in potes_disp
                    }
                    if ids_reais and cand_pote.lower() in ids_reais:
                        pote_id_final = ids_reais[cand_pote.lower()]
                    else:
                        pote_id_final = cand_pote
                elif potes_disp:
                    regra_alvo = str(state.regra or "").strip().lower()
                    for p in potes_disp:
                        p_id_cand = str(getattr(p, "id", None) or (p.get("id") if isinstance(p, dict) else "")).strip()
                        if _eh_uuid_valido(p_id_cand) and obter_regra_pote(p_id_cand, potes_disp).lower() == regra_alvo:
                            pote_id_final = p_id_cand
                            break
                    if not pote_id_final:
                        primeiro_id = str(getattr(potes_disp[0], "id", None) or (potes_disp[0].get("id") if isinstance(potes_disp[0], dict) else "")).strip()
                        if _eh_uuid_valido(primeiro_id):
                            pote_id_final = primeiro_id

            comp_mes_final = None
            if state.eh_despesa and not eh_emprestimo and state.competencia_mes and eh_pote_investimento(pote_id_final, potes_disp):
                if (state.competencia_mes.year, state.competencia_mes.month) != (
                    state.data_selecionada.year,
                    state.data_selecionada.month,
                ):
                    comp_mes_final = date(state.competencia_mes.year, state.competencia_mes.month, 1).isoformat()

            regra_final = (
                obter_regra_pote(pote_id_final or state.regra or state.pote_id, getattr(form, "_potes_cache", None))
                if (state.eh_despesa and not eh_emprestimo)
                else None
            )

            dados = {
                "tipo": tipo_db,
                "subtipo": subtipo_final,
                "forma_movimentacao": "Caixinha" if eh_cx else state.forma_movimentacao,
                "valor": state.valor,
                "data": str(state.data_selecionada),
                "competencia_mes": comp_mes_final,
                "hora": state.hora,
                "descricao": desc_final,
                "status": status_final,
                "conta_id": conta_id_final,
                "cartao_id": cartao_id_final,
                "fatura_id": fatura_id_final,
                "categoria_id": cat_id_final,
                "subcategoria_id": subcat_id_final,
                "destino_id": destino_id_final,
                "regra": regra_final,
                "pote_id": pote_id_final,
                "caixinha_id": caixinha_id_final,
                "membro_id": state.membro_id if state.membro_id else None,
                "is_emprestimo": eh_emprestimo,
                "emprestimo_pessoa": (state.emprestimo_pessoa or "").strip() if eh_emprestimo else None,
                "emprestimo_previsao_retorno": (
                    state.emprestimo_previsao_retorno.isoformat()
                    if (eh_emprestimo and state.emprestimo_previsao_retorno)
                    else None
                ),
            }
            if state.eh_credito and fatura_destino_obj and fatura_destino_obj.get("data_vencimento"):
                dados["data_vencimento"] = str(fatura_destino_obj["data_vencimento"])[:10]

            if is_edicao:
                if not state.lancamento_id:
                    raise ValueError("ID da transação não encontrado para atualização.")

                # 1. Redimensionamento de Parcelas (se alterado)
                if redimensionar and state.quantidade_parcelas_alterada and state.serie_id:
                    novo_val_parc = (
                        round(state.obter_valor_parcela(), 2)
                        if (state.eh_credito and not state.is_fixa and state.quantidade > 1)
                        else None
                    )
                    res_redim = db.redimensionar_parcelamento(
                        state.serie_id,
                        state.quantidade,
                        novo_valor_parcela=novo_val_parc,
                    )
                    if not res_redim.get("sucesso", True):
                        raise RuntimeError(res_redim.get("erro", "Erro ao redimensionar parcelas."))

                # 2. Deslocamento de Fatura (se alterada)
                faturas_para_recalcular: list[str] = []
                if state.fatura_foi_alterada:
                    if fatura_id_final and state.is_compra_parcelada and state.serie_id and not state.is_fixa and not state.recorrente_id:
                        res_desloc = db.deslocar_faturas_parcelamento(
                            state.lancamento_id,
                            fatura_id_final,
                            aplicar_cascata=aplicar_cascata,
                        )
                        if not res_desloc.get("sucesso", True):
                            raise RuntimeError(res_desloc.get("erro", "Erro ao deslocar faturas."))
                        delta = res_desloc.get("delta", 0)
                        if delta and aplicar_cascata:
                            d = state.data_selecionada
                            total_m = (d.year * 12 + d.month - 1) + delta
                            n_ano = total_m // 12
                            n_mes = (total_m % 12) + 1
                            import calendar
                            max_d = calendar.monthrange(n_ano, n_mes)[1]
                            dados["data"] = str(date(n_ano, n_mes, min(d.day, max_d)))
                    else:
                        # Lançamento único (inclui Ajuste de Fatura): garante UUID real resolvido
                        dados["fatura_id"] = fatura_id_final
                        faturas_para_recalcular = [
                            str(f) for f in [state.fatura_id_original, fatura_id_final]
                            if f and not str(f).startswith("futura_")
                        ]

                # 3. Atualização do registro corrente
                if state.eh_credito and not state.is_fixa and state.quantidade > 1:
                    dados["valor"] = round(state.obter_valor_parcela(), 2)
                    dados["total_parcelas"] = state.quantidade
                    if state.parcela_atual:
                        dados["parcela_atual"] = state.parcela_atual

                db.atualizar_lancamento(state.lancamento_id, dados)

                # Recalcula totais das faturas envolvidas (origem e destino) APÓS persistir o update
                if faturas_para_recalcular:
                    try:
                        db.recalcular_totais_faturas(list(dict.fromkeys(faturas_para_recalcular)))
                    except Exception:
                        pass
                if hasattr(db, "registrar_memoria_evolutiva_lancamento"):
                    try:
                        db.registrar_memoria_evolutiva_lancamento(
                            dados,
                            modo="fixa" if state.is_fixa else "unica",
                            lancamento_id=str(state.lancamento_id),
                            total_parcelas=state.quantidade,
                        )
                    except Exception:
                        pass

                if modo_serie == "proximos" and (state.serie_id or state.recorrente_id):
                    try:
                        db.atualizar_serie(
                            state.serie_id or state.recorrente_id,
                            dados,
                            a_partir_de=str(state.data_selecionada),
                        )
                    except Exception as ex_serie:
                        print(f"[LancamentoSheet] Aviso ao atualizar série: {_sec.sanitizar_mensagem_log(ex_serie)}")

                if state.eh_receita:
                    try:
                        potes_svc.redistribuir_receita(state.lancamento_id, dados["valor"])
                    except Exception:
                        pass

                if caixinha_id_final:
                    try:
                        db.recalcular_saldo_caixinha(caixinha_id_final)
                    except Exception:
                        pass

                if state.eh_credito:
                    db.invalidar_cache("faturas")
                    db.invalidar_cache("cartoes")
                else:
                    db.invalidar_cache("contas")
                if caixinha_id_final or (isinstance(lancamento, dict) and lancamento.get("caixinha_id")):
                    db.invalidar_cache("caixinhas")
                    db.invalidar_cache("resumo_caixinhas")
                db.invalidar_cache("potes_resumo")
                db.invalidar_cache("dashboard")
                if eh_emprestimo:
                    db.invalidar_cache("calendario")
                    db.invalidar_cache("pessoas_emprestimo")
                db.invalidar_cache("calendario")
                db.invalidar_cache("lancamentos")
                db.aquecer_cache()
                return "Lançamento atualizado com sucesso!", str(state.lancamento_id) if state.lancamento_id else None
            else:
                modo = state.modo_recorrencia()
                valor_modo = "parcelado" if (state.eh_credito and modo == "parcelada") else "repetido"
                res = db.criar_lancamento_recorrente(
                    dados=dados,
                    modo=modo,
                    frequencia=state.frequencia,
                    quantidade=state.quantidade,
                    valor_modo=valor_modo,
                )
                if not res.get("sucesso", True):
                    raise RuntimeError(res.get("erro", "Falha ao gravar lançamento."))

                if hasattr(db, "registrar_memoria_evolutiva_lancamento"):
                    try:
                        lid_novo = res.get("id") if isinstance(res, dict) else None
                        db.registrar_memoria_evolutiva_lancamento(
                            dados,
                            modo=modo,
                            lancamento_id=str(lid_novo) if lid_novo else None,
                            total_parcelas=state.quantidade,
                        )
                    except Exception:
                        pass

                db.invalidar_cache("lancamentos")
                if state.eh_credito:
                    db.invalidar_cache("cartoes")
                    db.invalidar_cache("faturas")
                else:
                    db.invalidar_cache("contas")
                if caixinha_id_final:
                    db.invalidar_cache("caixinhas")
                db.invalidar_cache("potes_resumo")
                db.invalidar_cache("dashboard")
                if eh_emprestimo:
                    db.invalidar_cache("calendario")
                    db.invalidar_cache("pessoas_emprestimo")

                if state.eh_receita:
                    try:
                        lanc_id = res.get("id") or (res.get("lancamento", {}).get("id") if isinstance(res.get("lancamento"), dict) else None)
                        if lanc_id:
                            potes = potes_svc.carregar_potes()
                            dist = potes_svc.P.distribuir_valor(dados["valor"], potes)
                            db.registrar_distribuicao_receita(lanc_id, dist)
                    except Exception:
                        pass

                if caixinha_id_final:
                    try:
                        db.recalcular_saldo_caixinha(caixinha_id_final)
                        db.invalidar_cache("caixinhas")
                    except Exception as ex_cx:
                        print(f"[LancamentoSheet] Aviso ao atualizar saldo da caixinha: {_sec.sanitizar_mensagem_log(ex_cx)}")

                db.aquecer_cache()
                lanc_id_final = (
                    res.get("id")
                    or (res.get("lancamento", {}).get("id") if isinstance(res.get("lancamento"), dict) else None)
                    if isinstance(res, dict)
                    else None
                )
                return "Lançamento salvo com sucesso!", (str(lanc_id_final) if lanc_id_final else None)

        loop_check = getattr(page, "loop", None)
        eh_loop_ativo = (
            isinstance(loop_check, asyncio.AbstractEventLoop)
            and loop_check.is_running()
            and hasattr(page, "run_task")
        )

        if eh_loop_ativo:
            async def _executar_salvamento_async():
                try:
                    msg_sucesso, lanc_id_salvo = await asyncio.to_thread(_gravar_no_banco_sync)
                    fechar_dialog()
                    mostrar_feedback(page, msg_sucesso, "sucesso")
                    if on_saved_id:
                        try:
                            on_saved_id(lanc_id_salvo)
                        except Exception:
                            pass
                    if on_saved:
                        try:
                            on_saved()
                        except Exception:
                            pass
                except Exception as ex:
                    btn_salvar.disabled = False
                    btn_salvar.content = _conteudo_padrao_btn_salvar()
                    try:
                        page.update()
                    except Exception:
                        pass
                    mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar. Tente novamente."), "erro")
                finally:
                    salvando_lock[0] = False

            page.run_task(_executar_salvamento_async)
        else:
            try:
                msg_sucesso, lanc_id_salvo = _gravar_no_banco_sync()
                fechar_dialog()
                mostrar_feedback(page, msg_sucesso, "sucesso")
                if on_saved_id:
                    try:
                        on_saved_id(lanc_id_salvo)
                    except Exception:
                        pass
                if on_saved:
                    try:
                        on_saved()
                    except Exception:
                        pass
            except Exception as ex:
                btn_salvar.disabled = False
                btn_salvar.content = _conteudo_padrao_btn_salvar()
                try:
                    page.update()
                except Exception:
                    pass
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar. Tente novamente."), "erro")
            finally:
                salvando_lock[0] = False
    def ao_clicar_salvar(_):
        # Garante que o valor digitado no TextField e os IDs no state estejam sincronizados antes de validar
        if hasattr(form, "sincronizar_valor_digitado"):
            form.sincronizar_valor_digitado()

        if hasattr(form, "txt_emprestimo_pessoa") and state.is_emprestimo:
            state.emprestimo_pessoa = (form.txt_emprestimo_pessoa.value or "").strip()

        if state.eh_credito:
            state.cartao_id = form._obter_cartao_id(state.cartao_id or form.dd_conta.value)
        elif state.eh_caixinha:
            state.caixinha_id = form._obter_caixinha_id(state.caixinha_id or form.dd_caixinha.value)
        else:
            state.conta_id = form._obter_conta_id(state.conta_id or form.dd_conta.value)

        if state.eh_transferencia:
            state.destino_id = form._obter_conta_id(state.destino_id or form.dd_destino.value)
        else:
            state.categoria_id = form._obter_cat_id(state.categoria_id or form.dd_categoria.value)
            state.subcategoria_id = form._obter_subcat_id(state.subcategoria_id or form.dd_subcategoria.value)
            if not state.eh_caixinha:
                state.caixinha_id = form._obter_caixinha_id(state.caixinha_id) if (state.eh_despesa and state.caixinha_id) else None

        # Sync Bidirecional de Provisão Pendente de Dívida (valor 0 = Pular mês; troca de mês = Cascata vs Acumular)
        eh_prov_divida_pend = False
        cid_div_edit = None
        dt_orig_div = None
        if (
            is_edicao
            and isinstance(lancamento, dict)
            and lancamento.get("caixinha_id")
            and str(lancamento.get("subtipo") or "").strip().lower() == "provisionamento"
            and str(lancamento.get("status") or "").strip().lower() == "pendente"
        ):
            try:
                from core.dembox_divida import eh_modalidade_divida
                cx_chk = db.obter_caixinha(str(lancamento.get("caixinha_id")))
                if cx_chk and eh_modalidade_divida(cx_chk.get("modalidade")):
                    eh_prov_divida_pend = True
                    cid_div_edit = str(lancamento.get("caixinha_id"))
                    dt_raw_o = str(lancamento.get("data_vencimento") or lancamento.get("data") or "")[:10]
                    if len(dt_raw_o) == 10:
                        dt_orig_div = datetime.fromisoformat(dt_raw_o).date()
            except Exception:
                eh_prov_divida_pend = False

        if eh_prov_divida_pend and state.valor <= 0.005 and cid_div_edit and state.lancamento_id:
            try:
                db.rebalancear_parcela_divida(
                    caixinha_id=cid_div_edit,
                    lancamento_id=str(state.lancamento_id),
                    novo_valor=0.0,
                )
                fechar()
                mostrar_feedback(
                    page,
                    "Mês marcado como pulado na dívida! Saldo redistribuído automaticamente nos meses finais.",
                    "sucesso",
                )
                if callable(on_saved):
                    on_saved()
            except Exception as ex_pul:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex_pul, fallback="Erro ao pular mês da dívida. Tente novamente."), "erro")
            return

        valido, erro_msg = state.validar()
        if not valido:
            mostrar_feedback(page, erro_msg or "Verifique os campos obrigatórios.", "alerta")
            return

        def _fechar_modal(dlg):
            try:
                page.pop_dialog()
            except Exception:
                pass
            if dlg is not None:
                dlg.open = False
                try:
                    dlg.update()
                except Exception:
                    pass
            try:
                page.update()
            except Exception:
                pass

        # Sync Bidirecional: mudança de mês de provisão pendente de dívida
        if (
            eh_prov_divida_pend
            and dt_orig_div is not None
            and state.data_selecionada is not None
            and state.data_selecionada.strftime("%Y-%m") != dt_orig_div.strftime("%Y-%m")
            and state.lancamento_id
        ):
            dlg_desloc_div = None

            def _exec_desloc_div(modo_desl: str):
                _fechar_modal(dlg_desloc_div)
                try:
                    db.deslocar_parcela_divida_mes(
                        lancamento_id=str(state.lancamento_id),
                        nova_data=state.data_selecionada.isoformat(),
                        modo=modo_desl,
                    )
                    fechar()
                    msg_d = (
                        "Cronograma da dívida deslocado em cascata com sucesso!"
                        if modo_desl == "cascata"
                        else "Parcela acumulada no mês escolhido e cronograma rebalanceado!"
                    )
                    mostrar_feedback(page, msg_d, "sucesso")
                    if callable(on_saved):
                        on_saved()
                except Exception as ex_desl:
                    mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex_desl, fallback="Erro ao mover parcela da dívida. Tente novamente."), "erro")

            dlg_desloc_div = ft.AlertDialog(
                modal=False,
                bgcolor=T.SURFACE,
                title=ft.Row([
                    ft.Icon(ft.Icons.EVENT_REPEAT_ROUNDED, color=T.PRIMARY, size=20),
                    ft.Text("Mover Parcela da Dívida", size=15.5, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                ], spacing=8),
                content=ft.Text(
                    f"Você moveu esta provisão de {dt_orig_div.strftime('%m/%Y')} para {state.data_selecionada.strftime('%m/%Y')}.\n\n"
                    "Como deseja ajustar o cronograma da dívida?",
                    size=13,
                    color=T.TEXT_PRIMARY,
                ),
                actions=[
                    ft.TextButton("Cancelar", on_click=lambda _: _fechar_modal(dlg_desloc_div)),
                    ft.OutlinedButton(
                        "Acumular no mês escolhido",
                        on_click=lambda _: _exec_desloc_div("acumular"),
                        style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8)),
                    ),
                    ft.FilledButton(
                        "Empurrar próximas parcelas +1 mês",
                        on_click=lambda _: _exec_desloc_div("cascata"),
                        style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=T.ON_PRIMARY, shape=ft.RoundedRectangleBorder(radius=8)),
                    ),
                ],
            )
            page.show_dialog(dlg_desloc_div)
            return

        # CENÁRIO 1: Edição de Compra Parcelada com Shift de Fatura ou Mudança de Parcelas
        if is_edicao and state.is_compra_parcelada and state.serie_id and not state.is_fixa and not state.recorrente_id:
            mudou_fatura = state.fatura_foi_alterada
            mudou_qtd = state.quantidade_parcelas_alterada

            if mudou_qtd and state.quantidade < (state.total_parcelas_original or 1):
                try:
                    resumo_chk = db.obter_resumo_serie_parcelamento(state.serie_id)
                    pagas_cnt = resumo_chk.get("pagas", 0)
                    if state.quantidade < pagas_cnt:
                        mostrar_feedback(
                            page,
                            f"Não é possível reduzir para {state.quantidade}x pois já existem {pagas_cnt} parcelas pagas no histórico.",
                            "alerta",
                        )
                        return
                except Exception:
                    pass

            def _abrir_dialogo_redimensionamento(aplicar_cascata_val: bool):
                orig = state.total_parcelas_original or 1
                novo = state.quantidade
                modal_redim = None

                def _confirmar_redim():
                    _fechar_modal(modal_redim)
                    executar_salvamento(modo_serie="individual", aplicar_cascata=aplicar_cascata_val, redimensionar=True)

                if novo < orig:
                    msg = (
                        f"Você está reduzindo o total de parcelas de {orig}x para {novo}x.\n\n"
                        f"As {orig - novo} parcelas finais pendentes serão canceladas e excluídas do cartão.\n\n"
                        "Deseja confirmar a alteração?"
                    )
                    btn_text = "Confirmar Redução"
                else:
                    msg = (
                        f"Você está expandindo o total de parcelas de {orig}x para {novo}x.\n\n"
                        f"Serão geradas automaticamente {novo - orig} novas parcelas nos meses seguintes.\n\n"
                        "Deseja confirmar a alteração?"
                    )
                    btn_text = "Confirmar Expansão"

                modal_redim = ft.AlertDialog(
                    title=ft.Row([
                        ft.Icon(ft.Icons.LAYERS_CLEAR_ROUNDED if novo < orig else ft.Icons.LAYERS_ROUNDED, color=T.PRIMARY, size=22),
                        ft.Text("Redimensionar Compra", weight=ft.FontWeight.BOLD),
                    ], spacing=8),
                    content=ft.Text(msg, size=14, color=T.TEXT_MUTED),
                    actions=[
                        ft.TextButton("Cancelar", on_click=lambda _: _fechar_modal(modal_redim)),
                        ft.FilledButton(
                            btn_text,
                            style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=T.ON_PRIMARY),
                            on_click=lambda _: _confirmar_redim(),
                        ),
                    ],
                )
                page.show_dialog(modal_redim)

            if mudou_fatura:
                modal_cascata = None

                def _escolher_cascata(aplicar: bool):
                    _fechar_modal(modal_cascata)
                    if mudou_qtd:
                        _abrir_dialogo_redimensionamento(aplicar_cascata_val=aplicar)
                    else:
                        executar_salvamento(modo_serie="individual", aplicar_cascata=aplicar, redimensionar=False)

                modal_cascata = ft.AlertDialog(
                    title=ft.Row([
                        ft.Icon(ft.Icons.MOVE_UP_ROUNDED, color=T.PRIMARY, size=22),
                        ft.Text("Deslocamento de Fatura", weight=ft.FontWeight.BOLD),
                    ], spacing=8),
                    content=ft.Text(
                        f"Você alterou a fatura da Parcela {state.parcela_atual or 1}.\n\n"
                        "Deseja aplicar esse mesmo deslocamento em efeito cascata nas parcelas seguintes desta compra?",
                        size=14,
                        color=T.TEXT_MUTED,
                    ),
                    actions=[
                        ft.TextButton("Cancelar", on_click=lambda _: _fechar_modal(modal_cascata)),
                        ft.OutlinedButton("Apenas esta parcela", on_click=lambda _: _escolher_cascata(False)),
                        ft.FilledButton(
                            "Sim, em cascata",
                            style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=T.ON_PRIMARY),
                            on_click=lambda _: _escolher_cascata(True),
                        ),
                    ],
                )
                page.show_dialog(modal_cascata)
                return

            if mudou_qtd:
                _abrir_dialogo_redimensionamento(aplicar_cascata_val=False)
                return

        # CENÁRIO 2: Edição geral de série existente
        total_parc = int(lancamento.get("total_parcelas", 1) or 1) if (lancamento and isinstance(lancamento, dict)) else 1
        tem_serie_real = bool(state.recorrente_id) or (bool(state.serie_id) and (total_parc > 1 or state.is_fixa))

        if is_edicao and tem_serie_real:
            modal_serie = None

            def escolher_escopo(escopo: str):
                _fechar_modal(modal_serie)
                executar_salvamento(escopo)

            from core.dembox_vinculo import ESCOPO_ESTE_E_FUTUROS, ESCOPO_SOMENTE_ESTE, rotulo_escopo
            _muda_vinculo = bool(state.mudanca_vinculo)
            _rot_individual = rotulo_escopo(ESCOPO_SOMENTE_ESTE) if _muda_vinculo else "Somente este"
            _rot_proximos = rotulo_escopo(ESCOPO_ESTE_E_FUTUROS) if _muda_vinculo else "Este e os pr\u00f3ximos"
            modal_serie = ft.AlertDialog(
                title=ft.Row([
                    ft.Icon(ft.Icons.UPDATE_ROUNDED, color=T.PRIMARY, size=22),
                    ft.Text("Atualizar Recorrência", weight=ft.FontWeight.BOLD),
                ], spacing=8),
                content=ft.Text(
                    "Este lançamento faz parte de uma série ou agendamento recorrente. "
                    "Como você deseja aplicar as alterações?",
                    size=14,
                    color=T.TEXT_MUTED,
                ),
                actions=[
                    ft.TextButton("Cancelar", on_click=lambda _: _fechar_modal(modal_serie)),
                    ft.FilledButton(_rot_individual, on_click=lambda _: escolher_escopo("individual")),
                    ft.FilledButton(
                        _rot_proximos,
                        style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=T.ON_PRIMARY),
                        on_click=lambda _: escolher_escopo("proximos"),
                    ),
                ],
            )
            page.show_dialog(modal_serie)
            return

        executar_salvamento("individual")

    btn_salvar.on_click = ao_clicar_salvar

    # 5. Construção da Janela (Header + Corpo + Rodapé Fixo)
    titulo_texto = "Editar Lançamento" if is_edicao else "Novo Lançamento"
    icone_titulo = ft.Icons.EDIT_ROUNDED if is_edicao else ft.Icons.ADD_CIRCLE_OUTLINE_ROUNDED

    btn_fechar_x = ft.IconButton(
        icon=ft.Icons.CLOSE_ROUNDED,
        icon_color=T.TEXT_MUTED,
        tooltip="Fechar (ESC)",
        on_click=fechar_dialog_async,
    )
    btn_fechar_x._dembase_bypass_guard = True  # S5

    header_row = ft.Row(
        controls=[
            ft.Row(
                controls=[
                    ft.Icon(icone_titulo, color=T.PRIMARY, size=22),
                    ft.Text(titulo_texto, size=18, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                ],
                spacing=8,
                tight=True,
            ),
            btn_fechar_x,
        ],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )

    banner_transcricao: Optional[ft.Control] = None
    texto_ref = str(referencia_transcricao or "").strip()
    if texto_ref:
        banner_transcricao = ft.Container(
            padding=pad(h=10, v=7),
            bgcolor=T.SURFACE_ALT,
            border_radius=10,
            border=borda(1, T.BORDER),
            content=ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.START,
                controls=[
                    ft.Text("🎙️", size=13),
                    ft.Text(
                        f'Você disse: "{texto_ref}"',
                        size=12,
                        italic=True,
                        color=T.TEXT_MUTED,
                        max_lines=3,
                        overflow=ft.TextOverflow.ELLIPSIS,
                        expand=True,
                    ),
                ],
            ),
        )

    if mobile:
        altura_sheet = int((page.height or 760) * 0.90)
        controles_mobile: list[ft.Control] = [
            header_row,
            ft.Divider(height=1, color=T.BORDER),
        ]
        if banner_transcricao is not None:
            controles_mobile.append(banner_transcricao)
        controles_mobile.extend([
            ft.Container(content=form, expand=True),
            ft.Divider(height=1, color=T.BORDER),
            ft.Row(
                controls=[btn_cancelar, ft.Container(content=btn_salvar, expand=True)],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
            ),
        ])
        conteudo_sheet = ft.Container(
            content=ft.Column(
                controls=controles_mobile,
                spacing=8,
                expand=True,
            ),
            padding=pad(h=16, v=10),
            height=altura_sheet,
            bgcolor=T.SURFACE,
        )
        container_dialog = ft.BottomSheet(
            content=conteudo_sheet,
            show_drag_handle=True,
            scrollable=True,
            dismissible=True,
            bgcolor=T.SURFACE,
            on_dismiss=_ao_dispensar_dialog,
        )
    else:
        altura_disp = int((page.height or 800) * 0.74)
        altura_corpo = max(460, min(580, altura_disp))

        conteudo_desktop: ft.Control = (
            ft.Column(
                controls=[
                    banner_transcricao,
                    ft.Container(content=form, expand=True),
                ],
                spacing=8,
                expand=True,
            )
            if banner_transcricao is not None
            else form
        )

        container_dialog = ft.AlertDialog(
            modal=False,
            bgcolor=T.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=16),
            inset_padding=pad(h=20, v=14),
            title_padding=pad(left=20, right=12, top=12, bottom=0),
            content_padding=pad(left=20, right=20, top=6, bottom=6),
            actions_padding=pad(left=20, right=20, top=6, bottom=14),
            actions_alignment=ft.MainAxisAlignment.END,
            title=ft.Column(
                controls=[
                    header_row,
                    ft.Divider(height=1, color=T.BORDER),
                ],
                spacing=6,
                tight=True,
            ),
            content=ft.Container(
                content=conteudo_desktop,
                width=520,
                height=altura_corpo,
            ),
            actions=[
                btn_cancelar,
                btn_salvar,
            ],
            on_dismiss=_ao_dispensar_dialog,
        )

    page.show_dialog(container_dialog)
    page._dembase_lanc_ts = time.monotonic()
