"""
=============================================================================
DemBase v3 — views/widgets/inbox_sheet.py  (Flet 1.0.1)
Caixa de Entrada (Sininho / Inbox) para revisão, aprovação em 1 clique,
complementação via formulário pré-preenchido ou descarte de rascunhos
capturados por Voz (/voz).
- Mobile (<768px): BottomSheet rolável com drag handle.
- Desktop (>=768px): AlertDialog responsivo com Dark & Light Mode (T.*).
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import datetime
import inspect
from typing import Any, Callable, Optional

import flet as ft

from core.constants import MESES_NOMES, formatar_data_br, formatar_moeda_input
from core.nav import navegar
from core.responsive import is_mobile
import core.theme as T
from core.theme import (
    abrir_dialogo,
    borda,
    borda_bottom,
    fechar_dialogo,
    mostrar_feedback,
    pad,
)
from core.theme_tokens import (
    cor_categoria_adaptativa,
    cor_pote_adaptativa,
    emoji_categoria,
    emoji_pote,
    estilo_badge_adaptativo,
    nome_pote_padrao,
)
from services.inbox_service import (
    descartar_inbox,
    listar_inbox_pendentes,
    marcar_inbox_aprovado,
)
from services.lancamento_approval_service import aprovar_rascunho_inbox
from services.voice_ai import rascunho_para_prefill


# =============================================================================
# HELPERS DE FORMATAÇÃO VISUAL
# =============================================================================
def _fmt_brl(valor: Any) -> str:
    try:
        v = float(valor)
        if v <= 0:
            return ""
        return f"R$ {formatar_moeda_input(v)}"
    except (TypeError, ValueError):
        return ""


def _fmt_competencia(comp_iso: Optional[str]) -> str:
    if not comp_iso:
        return ""
    try:
        dt = datetime.strptime(str(comp_iso)[:10], "%Y-%m-%d")
        mes_nome = MESES_NOMES[dt.month - 1][:3]
        return f"{mes_nome}/{dt.year}"
    except Exception:
        return str(comp_iso)[:7]


def _fmt_data_segura(data_iso: Optional[str]) -> str:
    if not data_iso:
        return ""
    try:
        return formatar_data_br(str(data_iso)[:10])
    except Exception:
        return str(data_iso)[:10]


def _pill(texto: str, cor_hex: str, solido: bool = False) -> ft.Container:
    bg, fg = estilo_badge_adaptativo(cor_hex, solido=solido)
    return ft.Container(
        content=ft.Text(
            texto,
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=fg,
            no_wrap=True,
        ),
        bgcolor=bg,
        padding=pad(h=9, v=4),
        border_radius=999,
    )


def _chip_meta(icone: ft.IconData, texto: str, cor_texto: Optional[str] = None) -> ft.Container:
    cor = cor_texto or T.TEXT_MUTED
    return ft.Container(
        content=ft.Row(
            controls=[
                ft.Icon(icone, size=13, color=cor),
                ft.Text(texto, size=11.5, color=cor, weight=ft.FontWeight.W_500),
            ],
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        border_radius=8,
        padding=pad(h=8, v=4),
    )


def _disparar_callback(page: ft.Page, cb: Optional[Callable]) -> None:
    if not callable(cb):
        return
    try:
        res = cb()
        if inspect.isawaitable(res):
            page.run_task(lambda: res)
    except Exception:
        pass


def _notificar_badge_shell(page: ft.Page, on_changed: Optional[Callable] = None) -> None:
    _disparar_callback(page, on_changed)
    shell_cb = getattr(page, "_shell_atualizar_inbox_badge", None)
    _disparar_callback(page, shell_cb)


# =============================================================================
# CONSTRUÇÃO DO CARD DE CADA RASCUNHO PENDENTE
# =============================================================================
def _montar_card_rascunho(
    item: dict,
    on_aprovar: Callable[[dict], Any],
    on_editar: Callable[[dict], Any],
    on_descartar: Callable[[dict], Any],
    on_dembox: Optional[Callable[[dict], Any]] = None,
    ocupado: bool = False,
) -> ft.Container:
    dados = item.get("dados_estruturados") or {}
    labels = dados.get("_labels") if isinstance(dados.get("_labels"), dict) else {}
    transcricao = str(item.get("transcricao") or "").strip()
    campos_faltantes: list[str] = list(item.get("campos_faltantes") or [])
    avisos: list[str] = list(item.get("avisos") or [])
    completo: bool = bool(item.get("completo")) and len(campos_faltantes) == 0

    tipo = str(dados.get("tipo") or "Despesa")
    eh_receita = tipo.lower() == "receita"
    descricao = str(dados.get("descricao") or "").strip()
    valor_raw = dados.get("valor")
    valor_fmt = _fmt_brl(valor_raw)
    data_fmt = _fmt_data_segura(dados.get("data"))
    forma = str(dados.get("forma_movimentacao") or "").strip()
    total_parcelas = int(dados.get("total_parcelas") or 1)
    competencia_fmt = _fmt_competencia(dados.get("competencia_mes"))

    conta_nome = str(labels.get("conta_nome") or "").strip()
    cartao_nome = str(labels.get("cartao_nome") or "").strip()
    caixinha_nome = str(labels.get("caixinha_nome") or "").strip()
    categoria_nome = str(labels.get("categoria_nome") or "").strip()
    subcategoria_nome = str(labels.get("subcategoria_nome") or "").strip()
    pote_nome = str(labels.get("pote_nome") or "").strip()
    pote_pos_raw = labels.get("pote_posicao")
    try:
        pote_pos = int(pote_pos_raw) if pote_pos_raw is not None else None
    except (TypeError, ValueError):
        pote_pos = None

    # Status pill
    if completo:
        status_pill = _pill("✓ Pronto para aprovar", T.PRIMARY)
    else:
        status_pill = _pill("⚠ Faltam informações", T.WARNING)

    tipo_cor = T.RECEITA if eh_receita else T.DESPESA
    tipo_pill = _pill(tipo, tipo_cor)

    # Linha topo: Tipo + Status + Valor
    valor_ctrl = ft.Text(
        valor_fmt if valor_fmt else "Valor não definido",
        size=16,
        weight=ft.FontWeight.W_700,
        color=tipo_cor if valor_fmt else T.WARNING,
    )

    topo_row = ft.Row(
        controls=[
            ft.Row(controls=[tipo_pill, status_pill], spacing=6, wrap=True, expand=True),
            valor_ctrl,
        ],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
    )

    # Descrição
    desc_ctrl = ft.Text(
        descricao if descricao else "Descrição não identificada",
        size=14.5,
        weight=ft.FontWeight.W_600,
        color=T.TEXT_PRIMARY if descricao else T.WARNING,
    )

    # Transcrição literal ("Você disse: ...")
    bloco_transcricao = ft.Container(
        content=ft.Row(
            controls=[
                ft.Icon(ft.Icons.RECORD_VOICE_OVER_ROUNDED, size=15, color=T.TEXT_MUTED),
                ft.Text(
                    f'Você disse: "{transcricao}"' if transcricao else "Transcrição indisponível",
                    size=12,
                    italic=True,
                    color=T.TEXT_MUTED,
                    expand=True,
                ),
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.START,
        ),
        bgcolor=T.SURFACE_ALT,
        border=ft.Border(left=ft.BorderSide(3, T.PRIMARY if completo else T.WARNING)),
        border_radius=8,
        padding=pad(h=10, v=8),
    )

    # Chips estruturados
    chips: list[ft.Control] = []

    if data_fmt:
        chips.append(_chip_meta(ft.Icons.CALENDAR_TODAY_ROUNDED, data_fmt))

    # Forma + Conta / Cartão / DemBox
    meio_partes: list[str] = []
    if forma:
        meio_partes.append("DemBox" if forma == "Caixinha" else forma)
    if forma == "Caixinha":
        if caixinha_nome:
            meio_partes.append(caixinha_nome)
    elif forma == "Crédito" and cartao_nome:
        meio_partes.append(cartao_nome)
    elif conta_nome:
        meio_partes.append(conta_nome)
    elif cartao_nome:
        meio_partes.append(cartao_nome)
    elif caixinha_nome:
        meio_partes.append(f"DemBox {caixinha_nome}")

    if meio_partes:
        chips.append(_chip_meta(ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED, " · ".join(meio_partes)))

    # Parcelas
    if total_parcelas > 1:
        parc_txt = f"{total_parcelas}x"
        try:
            v_num = float(valor_raw or 0)
            if v_num > 0:
                parc_txt = f"{total_parcelas}x de R$ {formatar_moeda_input(v_num / total_parcelas)}"
        except (TypeError, ValueError):
            pass
        chips.append(_chip_meta(ft.Icons.CREDIT_CARD_ROUNDED, parc_txt, cor_texto=T.INFO))

    # Categoria / Subcategoria
    if categoria_nome:
        cat_txt = f"{emoji_categoria(categoria_nome)} {categoria_nome}"
        if subcategoria_nome:
            cat_txt += f" › {subcategoria_nome}"
        cat_cor = cor_categoria_adaptativa(categoria_nome)
        chips.append(_pill(cat_txt, cat_cor))

    # Pote canônico (apenas Despesa, nunca "6 Potes" genérico)
    if not eh_receita and (pote_pos is not None or pote_nome):
        p_nome_exib = pote_nome or (nome_pote_padrao(pote_pos) if pote_pos else "")
        if p_nome_exib:
            p_emoji = emoji_pote(pote_pos, p_nome_exib)
            p_cor = cor_pote_adaptativa(pote_pos, p_nome_exib)
            chips.append(_pill(f"{p_emoji} {p_nome_exib}", p_cor))

    # Competência Pote 6
    if competencia_fmt:
        chips.append(_pill(f"📅 Comp. {competencia_fmt}", cor_pote_adaptativa(6)))

    chips_wrap = ft.Row(controls=chips, spacing=6, run_spacing=6, wrap=True)

    # Avisos amigáveis (ex: múltiplos lançamentos falados)
    controles_card: list[ft.Control] = [
        topo_row,
        desc_ctrl,
        bloco_transcricao,
    ]
    if chips:
        controles_card.append(chips_wrap)

    if avisos:
        bg_info, fg_info = estilo_badge_adaptativo(T.INFO)
        controles_card.append(
            ft.Container(
                content=ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.INFO_OUTLINE_ROUNDED, size=15, color=fg_info),
                        ft.Text(" • ".join(avisos), size=11.5, color=fg_info, expand=True),
                    ],
                    spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                bgcolor=bg_info,
                border_radius=8,
                padding=pad(h=10, v=7),
            )
        )

    # Caixa de aviso para campos faltantes
    if not completo and campos_faltantes:
        bg_warn, fg_warn = estilo_badge_adaptativo(T.WARNING)
        linhas_faltantes = "\n".join(f"• {c}" for c in campos_faltantes)
        controles_card.append(
            ft.Container(
                content=ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=16, color=fg_warn),
                        ft.Column(
                            controls=[
                                ft.Text(
                                    "Complete antes de aprovar:",
                                    size=12,
                                    weight=ft.FontWeight.W_600,
                                    color=fg_warn,
                                ),
                                ft.Text(linhas_faltantes, size=11.5, color=fg_warn),
                            ],
                            spacing=2,
                            expand=True,
                        ),
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                bgcolor=bg_warn,
                border=borda(1, T.WARNING),
                border_radius=10,
                padding=pad(h=10, v=8),
            )
        )

    # Botões de ação
    if completo:
        btn_aprovar = ft.FilledButton(
            content="✓ Aprovar",
            disabled=ocupado,
            on_click=lambda _: on_aprovar(item),
            style=ft.ButtonStyle(
                bgcolor=T.NEON,
                color=T.ON_NEON,
                overlay_color=T.NEON_HOVER,
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=pad(h=14, v=10),
                text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_700),
            ),
        )
        btn_editar = ft.OutlinedButton(
            content="✏️ Editar",
            disabled=ocupado,
            on_click=lambda _: on_editar(item),
            style=ft.ButtonStyle(
                color=T.TEXT_PRIMARY,
                side=ft.BorderSide(1, T.BORDER),
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=pad(h=12, v=10),
                text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_600),
            ),
        )
    else:
        # Incompleto: botão Aprovar SEMPRE desabilitado (disabled=True)!
        btn_aprovar = ft.OutlinedButton(
            content="✓ Aprovar",
            disabled=True,
            tooltip="Complete as informações faltantes antes de aprovar",
            style=ft.ButtonStyle(
                color=T.TEXT_MUTED,
                side=ft.BorderSide(1, T.BORDER),
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=pad(h=12, v=10),
                text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_500),
            ),
        )
        btn_editar = ft.FilledButton(
            content="✏️ Completar e Aprovar",
            disabled=ocupado,
            on_click=lambda _: on_editar(item),
            style=ft.ButtonStyle(
                bgcolor=T.NEON,
                color=T.ON_NEON,
                overlay_color=T.NEON_HOVER,
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=pad(h=14, v=10),
                text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_700),
            ),
        )

    btn_descartar = ft.TextButton(
        content="🗑️ Descartar",
        disabled=ocupado,
        on_click=lambda _: on_descartar(item),
        style=ft.ButtonStyle(
            color=T.ERROR,
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(h=10, v=10),
            text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_600),
        ),
    )

    acoes_controles: list[ft.Control] = [btn_aprovar, btn_editar]
    if not eh_receita and callable(on_dembox) and forma != "Caixinha":
        acoes_controles.append(
            ft.OutlinedButton(
                content="📦 DemBox",
                disabled=ocupado,
                tooltip="Converter para DemBox (escolher existente ou criar + Novo DemBox)",
                on_click=lambda _: on_dembox(item),
                style=ft.ButtonStyle(
                    color=T.PRIMARY,
                    side=ft.BorderSide(1, T.PRIMARY),
                    shape=ft.RoundedRectangleBorder(radius=10),
                    padding=pad(h=10, v=10),
                    text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_600),
                ),
            )
        )
    acoes_controles.append(btn_descartar)

    acoes_row = ft.Row(
        controls=acoes_controles,
        spacing=8,
        run_spacing=8,
        wrap=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )
    controles_card.append(acoes_row)

    return ft.Container(
        content=ft.Column(controls=controles_card, spacing=10, tight=True),
        bgcolor=T.SURFACE,
        border=borda(1, T.BORDER if completo else T.WARNING),
        border_radius=14,
        padding=pad(all_=14),
    )


# =============================================================================
# ABERTURA DO MODAL / BOTTOMSHEET (API PÚBLICA)
# =============================================================================
async def abrir_inbox_sheet_async(
    page: ft.Page,
    on_changed: Optional[Callable[[], None]] = None,
) -> None:
    """
    Abre a Caixa de Entrada (Sininho) em diálogo responsivo (Flet 1.0.1).
    Carrega os rascunhos pendentes em background thread sem travar a UI.
    """
    mobile = is_mobile(page)
    estado = {"itens": [], "carregando": True, "ocupado_id": None, "fechado": False}
    dlg_ref: dict[str, Optional[ft.Control]] = {"dlg": None}

    badge_texto = ft.Text("0", size=11.5, weight=ft.FontWeight.W_700, color=T.ON_NEON)
    badge_pill = ft.Container(
        content=badge_texto,
        bgcolor=T.NEON,
        border_radius=999,
        padding=pad(h=8, v=2),
        visible=False,
    )

    lista_container = ft.Column(
        controls=[],
        spacing=12,
        scroll=ft.ScrollMode.AUTO,
        expand=True,
    )

    def _fechar(_=None):
        if estado["fechado"]:
            return
        estado["fechado"] = True
        fechar_dialogo(page, dlg_ref["dlg"])

    def _ir_gravar_voz(_=None):
        _fechar()
        navegar(page, "/voz")

    def _renderizar_lista():
        itens = estado["itens"]
        qtd = len(itens)
        badge_texto.value = str(qtd)
        badge_pill.visible = qtd > 0

        lista_container.controls.clear()

        if estado["carregando"]:
            lista_container.controls.append(
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.ProgressRing(width=28, height=28, stroke_width=3, color=T.PRIMARY),
                            ft.Text("Carregando caixa de entrada...", size=13, color=T.TEXT_MUTED),
                        ],
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=12,
                    ),
                    alignment=T.centro(),
                    padding=pad(v=40),
                )
            )
        elif not itens:
            bg_soft, fg_soft = estilo_badge_adaptativo(T.PRIMARY)
            lista_container.controls.append(
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.Container(
                                content=ft.Icon(
                                    ft.Icons.NOTIFICATIONS_NONE_ROUNDED,
                                    size=36,
                                    color=fg_soft,
                                ),
                                bgcolor=bg_soft,
                                width=68,
                                height=68,
                                border_radius=999,
                                alignment=T.centro(),
                            ),
                            ft.Text(
                                "Nenhum lançamento aguardando revisão",
                                size=15,
                                weight=ft.FontWeight.W_600,
                                color=T.TEXT_PRIMARY,
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.Text(
                                "Grave um lançamento por voz para revisar e aprovar com 1 clique aqui.",
                                size=12.5,
                                color=T.TEXT_MUTED,
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.Container(height=4),
                            T.botao_primario(
                                "Gravar por Voz",
                                icone=ft.Icons.MIC_ROUNDED,
                                on_click=_ir_gravar_voz,
                            ),
                        ],
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=10,
                    ),
                    alignment=T.centro(),
                    padding=pad(h=16, v=32),
                )
            )
        else:
            for item in itens:
                item_id = str(item.get("id") or "")
                lista_container.controls.append(
                    _montar_card_rascunho(
                        item=item,
                        on_aprovar=lambda it: page.run_task(_acao_aprovar, it),
                        on_editar=lambda it: page.run_task(_acao_editar, it),
                        on_descartar=lambda it: page.run_task(_acao_descartar, it),
                        on_dembox=lambda it: page.run_task(_acao_editar, it, True),
                        ocupado=(estado["ocupado_id"] == item_id),
                    )
                )

        if not estado["fechado"]:
            try:
                page.update()
            except Exception:
                pass

    async def _recarregar(forcar: bool = True):
        estado["carregando"] = True
        _renderizar_lista()
        try:
            itens = await asyncio.to_thread(listar_inbox_pendentes, forcar)
            estado["itens"] = list(itens or [])
        except Exception as ex:
            estado["itens"] = []
            mostrar_feedback(page, f"Não foi possível carregar o Sininho: {ex}", "erro")
        finally:
            estado["carregando"] = False
            _renderizar_lista()

    async def _acao_aprovar(item: dict):
        if not item.get("completo"):
            mostrar_feedback(
                page,
                "Este rascunho ainda tem informações faltantes. Clique em 'Completar e Aprovar'.",
                "alerta",
            )
            return

        item_id = str(item.get("id") or "")
        estado["ocupado_id"] = item_id
        _renderizar_lista()
        try:
            await asyncio.to_thread(aprovar_rascunho_inbox, item)
            mostrar_feedback(page, "Lançamento aprovado e salvo com sucesso!", "sucesso")
            _notificar_badge_shell(page, on_changed)
            await _recarregar(forcar=True)
        except ValueError as ve:
            mostrar_feedback(page, str(ve), "alerta")
        except Exception as ex:
            mostrar_feedback(page, f"Erro ao aprovar lançamento: {ex}", "erro")
        finally:
            estado["ocupado_id"] = None
            _renderizar_lista()

    async def _acao_editar(item: dict, forcar_dembox: bool = False):
        from views.widgets.lancamento_sheet import abrir_lancamento_async

        item_id = str(item.get("id") or "")
        dados = item.get("dados_estruturados") or {}
        transcricao = str(item.get("transcricao") or "").strip()
        prefill = rascunho_para_prefill(dados)
        if forcar_dembox or prefill.get("forma_movimentacao") == "Caixinha" or prefill.get("caixinha_id"):
            prefill["forma_movimentacao"] = "Caixinha"
            prefill["conta_id"] = None
            prefill["cartao_id"] = None

        async def _finalizar_aprovacao_editada(lanc_id: Optional[str]):
            try:
                await asyncio.to_thread(marcar_inbox_aprovado, item_id, lanc_id)
            except Exception:
                pass
            _notificar_badge_shell(page, on_changed)
            mostrar_feedback(page, "Rascunho completado e aprovado!", "sucesso")

        def _on_saved_id(lanc_id: Optional[str]):
            page.run_task(_finalizar_aprovacao_editada, lanc_id)

        _fechar()
        await asyncio.sleep(0.08)
        await abrir_lancamento_async(
            page,
            prefill=prefill,
            referencia_transcricao=transcricao,
            on_saved_id=_on_saved_id,
        )

    async def _acao_descartar(item: dict):
        item_id = str(item.get("id") or "")
        estado["ocupado_id"] = item_id
        _renderizar_lista()
        try:
            await asyncio.to_thread(descartar_inbox, item_id)
            mostrar_feedback(page, "Rascunho descartado da Caixa de Entrada.", "info")
            _notificar_badge_shell(page, on_changed)
            await _recarregar(forcar=True)
        except Exception as ex:
            mostrar_feedback(page, f"Erro ao descartar rascunho: {ex}", "erro")
        finally:
            estado["ocupado_id"] = None
            _renderizar_lista()

    # Header do modal
    btn_gravar_header = ft.FilledButton(
        content="+ Gravar" if mobile else "+ Gravar por Voz",
        icon=ft.Icons.MIC_ROUNDED,
        on_click=_ir_gravar_voz,
        style=ft.ButtonStyle(
            bgcolor=T.NEON,
            color=T.ON_NEON,
            icon_color=T.ON_NEON,
            overlay_color=T.NEON_HOVER,
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(h=12, v=8),
            text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_700),
        ),
    )

    header = ft.Container(
        content=ft.Row(
            controls=[
                ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED, color=T.PRIMARY, size=22),
                        ft.Text(
                            "Caixa de Entrada" if mobile else "Caixa de Entrada (Sininho)",
                            size=16 if mobile else 17,
                            weight=ft.FontWeight.W_700,
                            color=T.TEXT_PRIMARY,
                        ),
                        badge_pill,
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    expand=True,
                ),
                btn_gravar_header,
                ft.IconButton(
                    icon=ft.Icons.CLOSE_ROUNDED,
                    icon_color=T.TEXT_MUTED,
                    tooltip="Fechar",
                    on_click=_fechar,
                ),
            ],
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        padding=pad(left=16, right=8, top=10, bottom=12),
        border=borda_bottom(1, T.BORDER),
    )

    corpo_altura = min(540, max(320, int((getattr(page, "height", None) or 760) * 0.68)))
    corpo_largura = min(660, max(320, int((getattr(page, "width", None) or 900) - 48)))

    conteudo_interno = ft.Column(
        controls=[
            header,
            ft.Container(
                content=lista_container,
                padding=pad(all_=14),
                expand=True,
            ),
        ],
        spacing=0,
        expand=True,
    )

    if mobile:
        dlg = ft.BottomSheet(
            content=ft.Container(
                content=conteudo_interno,
                height=corpo_altura,
                bgcolor=T.SURFACE,
                border_radius=ft.BorderRadius(top_left=20, top_right=20, bottom_left=0, bottom_right=0),
            ),
            bgcolor=T.SURFACE,
            show_drag_handle=True,
            scrollable=True,
            on_dismiss=lambda _: estado.__setitem__("fechado", True),
        )
    else:
        dlg = ft.AlertDialog(
            modal=False,
            bgcolor=T.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=18),
            content_padding=pad(all_=0),
            content=ft.Container(
                content=conteudo_interno,
                width=corpo_largura,
                height=corpo_altura,
                bgcolor=T.SURFACE,
                border_radius=18,
            ),
            on_dismiss=lambda _: estado.__setitem__("fechado", True),
        )

    dlg_ref["dlg"] = dlg
    _renderizar_lista()
    abrir_dialogo(page, dlg)
    await _recarregar(forcar=True)


def abrir_inbox_sheet(
    page: ft.Page,
    on_changed: Optional[Callable[[], None]] = None,
) -> None:
    """Wrapper síncrono conveniente que agenda abrir_inbox_sheet_async no event loop."""
    page.run_task(abrir_inbox_sheet_async, page, on_changed)
