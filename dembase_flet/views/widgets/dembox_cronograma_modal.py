"""
=============================================================================
DemBase v3 — views/widgets/dembox_cronograma_modal.py (Flet 1.0.1)
Painel Interativo de Parcelas (Cronograma Flexível) para DemBoxes de Dívida:
  - Exibe Pagas (histórico travado), Pendentes (Automáticas vs Personalizadas)
    e Puladas (R$ 0,00 sem pendência fantasma nas Despesas/Calendário/Sininho).
  - Permite aumentar, abaixar, pular mês, reativar mês pulado e redistribuir
    igualmente com rebalanceamento automático em tempo real mantendo 100% exato.
  - Contraste validado em Modo Dark e Light via core/theme_tokens.py.
=============================================================================
"""
from __future__ import annotations

import inspect
import re
from datetime import datetime
from typing import Any, Callable, Optional

import flet as ft

from core.constants import formatar_moeda, formatar_moeda_input
from core.responsive import is_mobile
import core.theme as T
from core.theme import abrir_dialogo, borda, fechar_dialogo, mostrar_feedback, pad
from core.theme_tokens import estilo_badge_adaptativo, estilo_banner_adaptativo
from core import security as _sec


def _parse_valor_br(raw: str) -> float:
    if not raw:
        return 0.0
    limpo = re.sub(r"[^0-9.,]", "", str(raw).strip())
    if not limpo:
        return 0.0
    if "," in limpo:
        idx = limpo.rfind(",")
        inteiro = re.sub(r"\D", "", limpo[:idx]) or "0"
        decimal = re.sub(r"\D", "", limpo[idx + 1 :])[:2]
        num_str = f"{inteiro}.{decimal}" if decimal else inteiro
    elif "." in limpo:
        partes = limpo.split(".")
        if len(partes) == 2 and len(partes[1]) in (1, 2):
            num_str = f"{partes[0] or '0'}.{partes[1]}"
        else:
            num_str = re.sub(r"\D", "", limpo) or "0"
    else:
        num_str = limpo
    try:
        return round(max(0.0, float(num_str)), 2)
    except ValueError:
        return 0.0


def _disparar_callback(page: ft.Page, cb: Optional[Callable]) -> None:
    if not callable(cb):
        return
    try:
        res = cb()
        if inspect.isawaitable(res):
            page.run_task(lambda: res)
    except Exception:
        pass


def abrir_modal_cronograma_divida(
    page: ft.Page,
    db,
    cx: dict,
    *,
    on_sucesso: Optional[Callable] = None,
) -> None:
    """Abre o Painel Interativo de Parcelas (Plano de Parcelas) de um DemBox de Dívida."""
    cx_id = str(cx.get("id") or "").strip()
    nome_cx = str(cx.get("nome") or "Dívida").strip()
    if not cx_id:
        return

    estado = {"fechado": False, "ocupado": False}
    dlg_ref: dict[str, Optional[ft.Control]] = {"dlg": None}
    corpo_lista = ft.Column(spacing=8, tight=True, scroll=ft.ScrollMode.AUTO)
    box_resumo = ft.Column(spacing=8, tight=True)

    def _safe_update():
        if estado["fechado"]:
            return
        try:
            page.update()
        except Exception:
            pass

    def _fechar(_=None):
        if estado["fechado"]:
            return
        estado["fechado"] = True
        fechar_dialogo(page, dlg_ref["dlg"])

    def _executar_ajuste(
        *,
        lancamento_id: Optional[str] = None,
        mes_ref: Optional[str] = None,
        novo_valor: float = 0.0,
        msg_ok: str = "Cronograma rebalanceado!",
    ):
        if estado["ocupado"]:
            return
        estado["ocupado"] = True
        try:
            db.rebalancear_parcela_divida(
                caixinha_id=cx_id,
                lancamento_id=lancamento_id,
                novo_valor=novo_valor,
                mes_referencia=mes_ref,
            )
            mostrar_feedback(page, msg_ok, "sucesso")
            _recarregar()
            _disparar_callback(page, on_sucesso)
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao rebalancear parcela. Tente novamente."), "erro")
        finally:
            estado["ocupado"] = False
            _safe_update()

    def _abrir_editor_parcela(linha: dict, valor_base: float):
        tipo_l = linha.get("tipo_linha")
        lid = linha.get("id")
        mes_ref = linha.get("mes_ref")
        mes_lbl = linha.get("mes_label") or mes_ref or "Mês"
        val_atual = float(linha.get("valor") or 0.0)
        val_init = val_atual if val_atual > 0 else (valor_base if valor_base > 0 else 0.0)

        txt_v = ft.TextField(
            label=f"Valor para {mes_lbl} (R$)",
            hint_text="0,00 para pular o mês",
            value=formatar_moeda_input(val_init) if val_init > 0 else "",
            prefix=ft.Text("R$ ", weight=ft.FontWeight.BOLD, color=T.PRIMARY),
            keyboard_type=ft.KeyboardType.NUMBER,
            input_filter=ft.InputFilter(regex_string=r"[0-9.,]", allow=True, replacement_string=""),
            autofocus=True,
            border_radius=10,
            border_color=T.BORDER,
            focused_border_color=T.PRIMARY,
        )

        def _delta_val(delta: float):
            atual = _parse_valor_br(txt_v.value or "")
            novo = round(max(0.0, atual + delta), 2)
            txt_v.value = formatar_moeda_input(novo) if novo > 0 else "0,00"
            try:
                txt_v.update()
            except Exception:
                pass

        row_atalhos = ft.Row(
            spacing=6,
            wrap=True,
            controls=[
                ft.OutlinedButton(
                    "- R$ 100",
                    on_click=lambda _: _delta_val(-100.0),
                    style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=8, v=4)),
                ),
                ft.OutlinedButton(
                    "+ R$ 100",
                    on_click=lambda _: _delta_val(100.0),
                    style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=8, v=4)),
                ),
                ft.OutlinedButton(
                    "+ R$ 500",
                    on_click=lambda _: _delta_val(500.0),
                    style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=8), padding=pad(h=8, v=4)),
                ),
            ],
        )

        dlg_ed = None

        def _salvar_ed(_):
            novo_v = _parse_valor_br(txt_v.value or "")
            fechar_dialogo(page, dlg_ed)
            if novo_v <= 0:
                _executar_ajuste(
                    lancamento_id=lid,
                    mes_ref=mes_ref,
                    novo_valor=0.0,
                    msg_ok=f"{mes_lbl} marcado como pulado! Saldo redistribuído no fim do cronograma.",
                )
            else:
                _executar_ajuste(
                    lancamento_id=lid,
                    mes_ref=mes_ref,
                    novo_valor=novo_v,
                    msg_ok=f"{mes_lbl} ajustado para {formatar_moeda(novo_v)} e parcelas futuras rebalanceadas!",
                )

        dlg_ed = ft.AlertDialog(
            modal=False,
            bgcolor=T.SURFACE,
            title=ft.Text(
                f"{'Reativar' if tipo_l == 'pulado' else 'Ajustar'} Parcela · {mes_lbl}",
                size=15,
                weight=ft.FontWeight.BOLD,
                color=T.TEXT_PRIMARY,
            ),
            content=ft.Container(
                width=360,
                content=ft.Column(
                    spacing=10,
                    tight=True,
                    controls=[
                        txt_v,
                        row_atalhos,
                        ft.Text(
                            "Aumentar reduz as últimas parcelas automáticas. Abaixar ou zerar empurra a diferença para o fim mantendo 100% exato.",
                            size=11,
                            color=T.TEXT_MUTED,
                        ),
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg_ed)),
                ft.FilledButton(
                    "Aplicar e Rebalancear",
                    on_click=_salvar_ed,
                    style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=T.ON_PRIMARY, shape=ft.RoundedRectangleBorder(radius=8)),
                ),
            ],
        )
        abrir_dialogo(page, dlg_ed)

    def _confirmar_redistribuir(_):
        dlg_rst = None

        def _exec_rst(_):
            fechar_dialogo(page, dlg_rst)
            try:
                db.redistribuir_parcelas_divida_padrao(cx_id)
                mostrar_feedback(page, "Parcelas futuras redistribuídas igualmente!", "sucesso")
                _recarregar()
                _disparar_callback(page, on_sucesso)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao redistribuir. Tente novamente."), "erro")

        dlg_rst = ft.AlertDialog(
            modal=False,
            bgcolor=T.SURFACE,
            title=ft.Text("Redistribuir Igualmente", size=15, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
            content=ft.Text(
                "Limpa personalizações e meses pulados nas parcelas futuras pendentes e redistribui o saldo restante pelo valor mensal padrão. Parcelas já Pagas permanecem intactas.",
                size=12.5,
                color=T.TEXT_PRIMARY,
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dlg_rst)),
                ft.FilledButton(
                    "Redistribuir",
                    on_click=_exec_rst,
                    style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=T.ON_PRIMARY, shape=ft.RoundedRectangleBorder(radius=8)),
                ),
            ],
        )
        abrir_dialogo(page, dlg_rst)

    def _recarregar():
        try:
            visao = db.obter_cronograma_divida(cx_id) or {}
        except Exception as ex:
            visao = {}
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao carregar cronograma. Tente novamente."), "erro")

        meta = float(visao.get("valor_total_divida") or cx.get("valor_meta") or 0.0)
        guardado = float(visao.get("total_guardado") or 0.0)
        restante = float(visao.get("saldo_restante") or max(0.0, meta - guardado))
        valor_base = float(visao.get("valor_base_mensal") or 0.0)
        previsao_txt = str(visao.get("previsao_quitacao_str") or "")
        linhas = list(visao.get("linhas") or [])

        bg_prev, bd_prev, fg_prev = estilo_banner_adaptativo(T.PRIMARY if restante <= 0.005 else T.INFO)

        def _kpi(lbl: str, val_str: str, cor_v: str) -> ft.Container:
            return ft.Container(
                expand=True,
                padding=pad(h=10, v=8),
                bgcolor=T.SURFACE_ALT,
                border_radius=10,
                border=borda(1, T.BORDER),
                content=ft.Column(
                    spacing=2,
                    tight=True,
                    controls=[
                        ft.Text(lbl, size=10, color=T.TEXT_MUTED, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                        ft.Text(val_str, size=13.5, weight=ft.FontWeight.BOLD, color=cor_v, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                    ],
                ),
            )

        box_resumo.controls = [
            ft.Row(
                spacing=8,
                controls=[
                    _kpi("Valor Total", formatar_moeda(meta), T.TEXT_PRIMARY),
                    _kpi("Já Guardado", formatar_moeda(guardado), T.PRIMARY),
                    _kpi("Restante", formatar_moeda(restante), T.WARNING if restante > 0 else T.PRIMARY),
                ],
            ),
            ft.Container(
                padding=pad(h=12, v=8),
                bgcolor=bg_prev,
                border=borda(1, bd_prev),
                border_radius=10,
                content=ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.CALENDAR_MONTH_ROUNDED, size=16, color=fg_prev),
                        ft.Text(previsao_txt, size=12, weight=ft.FontWeight.W_700, color=fg_prev, expand=True),
                    ],
                ),
            ),
        ]

        corpo_lista.controls.clear()
        if not linhas:
            corpo_lista.controls.append(
                ft.Container(
                    padding=pad(all_=18),
                    bgcolor=T.SURFACE_ALT,
                    border_radius=10,
                    border=borda(1, T.BORDER),
                    content=ft.Text(
                        "Nenhuma parcela agendada ainda. Use '+ Guardar / Agendar' no card da dívida para criar um plano mensal.",
                        size=12,
                        color=T.TEXT_MUTED,
                        text_align=ft.TextAlign.CENTER,
                    ),
                )
            )
        else:
            bg_pago, fg_pago = estilo_badge_adaptativo(T.PRIMARY)
            bg_pers, fg_pers = estilo_badge_adaptativo(T.INFO)
            bg_pul, fg_pul = estilo_badge_adaptativo(T.WARNING)

            for item in linhas:
                tp = item.get("tipo_linha")
                mes_lbl = str(item.get("mes_label") or item.get("mes_ref") or "")
                val_i = float(item.get("valor") or 0.0)
                dt_iso = str(item.get("data") or "")[:10]
                dt_curta = ""
                if len(dt_iso) == 10 and tp != "pulado":
                    try:
                        dt_curta = f" · dia {datetime.strptime(dt_iso, '%Y-%m-%d').strftime('%d/%m')}"
                    except Exception:
                        dt_curta = ""

                if tp == "pago":
                    badge = ft.Container(
                        padding=pad(h=7, v=2),
                        bgcolor=bg_pago,
                        border=borda(1, T.PRIMARY),
                        border_radius=6,
                        content=ft.Text("Pago", size=10, weight=ft.FontWeight.BOLD, color=fg_pago),
                    )
                    acoes_row = [
                        ft.Icon(ft.Icons.LOCK_ROUNDED, size=15, color=T.TEXT_MUTED, tooltip="Parcela paga (travada)"),
                    ]
                    borda_row = borda(1, T.BORDER)
                elif tp == "pulado":
                    badge = ft.Container(
                        padding=pad(h=7, v=2),
                        bgcolor=bg_pul,
                        border=borda(1, T.WARNING),
                        border_radius=6,
                        content=ft.Text("Pulado · R$ 0,00", size=10, weight=ft.FontWeight.BOLD, color=fg_pul),
                    )
                    acoes_row = [
                        ft.OutlinedButton(
                            "Reativar",
                            on_click=lambda _, it=item, vb=valor_base: _abrir_editor_parcela(it, vb),
                            style=ft.ButtonStyle(
                                side=ft.BorderSide(1, T.PRIMARY),
                                color=T.PRIMARY,
                                shape=ft.RoundedRectangleBorder(radius=8),
                                padding=pad(h=10, v=4),
                            ),
                        ),
                    ]
                    borda_row = borda(1, T.WARNING)
                else:
                    eh_pers = bool(item.get("valor_personalizado"))
                    badge = ft.Container(
                        padding=pad(h=7, v=2),
                        bgcolor=bg_pers if eh_pers else T.SURFACE,
                        border=borda(1, T.INFO if eh_pers else T.BORDER),
                        border_radius=6,
                        content=ft.Text(
                            "Personalizada" if eh_pers else "Automática",
                            size=10,
                            weight=ft.FontWeight.W_700 if eh_pers else ft.FontWeight.W_500,
                            color=fg_pers if eh_pers else T.TEXT_MUTED,
                        ),
                    )
                    acoes_row = [
                        ft.IconButton(
                            icon=ft.Icons.EDIT_ROUNDED,
                            icon_size=17,
                            icon_color=T.PRIMARY,
                            tooltip="Ajustar valor desta parcela",
                            on_click=lambda _, it=item, vb=valor_base: _abrir_editor_parcela(it, vb),
                        ),
                        ft.IconButton(
                            icon=ft.Icons.SKIP_NEXT_ROUNDED,
                            icon_size=18,
                            icon_color=T.WARNING,
                            tooltip="Pular este mês (empurra para o final)",
                            on_click=lambda _, it=item: _executar_ajuste(
                                lancamento_id=it.get("id"),
                                mes_ref=it.get("mes_ref"),
                                novo_valor=0.0,
                                msg_ok=f"{it.get('mes_label', 'Mês')} pulado! Valor empurrado para o fim do cronograma.",
                            ),
                        ),
                    ]
                    borda_row = borda(1, T.INFO if eh_pers else T.BORDER)

                corpo_lista.controls.append(
                    ft.Container(
                        padding=pad(h=12, v=8),
                        bgcolor=T.SURFACE_ALT,
                        border_radius=10,
                        border=borda_row,
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Column(
                                    spacing=3,
                                    expand=True,
                                    controls=[
                                        ft.Row(
                                            spacing=6,
                                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                            controls=[
                                                ft.Text(f"{mes_lbl}{dt_curta}", size=13, weight=ft.FontWeight.W_700, color=T.TEXT_PRIMARY),
                                                badge,
                                            ],
                                        ),
                                        ft.Text(
                                            formatar_moeda(val_i) if tp != "pulado" else "Sem cobrança neste mês",
                                            size=12.5,
                                            weight=ft.FontWeight.BOLD if tp != "pulado" else ft.FontWeight.W_400,
                                            color=T.PRIMARY if tp == "pago" else (T.TEXT_MUTED if tp == "pulado" else T.TEXT_PRIMARY),
                                        ),
                                    ],
                                ),
                                ft.Row(spacing=2, tight=True, controls=acoes_row),
                            ],
                        ),
                    )
                )

    _recarregar()

    header_ctrl = ft.Row(
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Container(
                padding=pad(all_=7),
                bgcolor=T.cor_com_opacidade(T.INFO, 0.12),
                border_radius=9,
                content=ft.Icon(ft.Icons.VIEW_TIMELINE_ROUNDED, color=T.INFO, size=18),
            ),
            ft.Column(
                spacing=1,
                expand=True,
                controls=[
                    ft.Text(
                        f"Plano de Parcelas · {nome_cx}",
                        size=15.5,
                        weight=ft.FontWeight.BOLD,
                        color=T.TEXT_PRIMARY,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        "Ajuste qualquer mês ou pule parcelas — o restante se rebalanceia automaticamente em 100%.",
                        size=11,
                        color=T.TEXT_MUTED,
                    ),
                ],
            ),
        ],
    )

    btn_redistribuir = ft.TextButton(
        content=ft.Row(
            spacing=4,
            tight=True,
            controls=[
                ft.Icon(ft.Icons.BALANCE_ROUNDED, size=15, color=T.TEXT_MUTED),
                ft.Text("Redistribuir igualmente", size=12, color=T.TEXT_MUTED),
            ],
        ),
        on_click=_confirmar_redistribuir,
    )
    btn_fechar = ft.FilledButton(
        "Concluir",
        on_click=_fechar,
        style=ft.ButtonStyle(bgcolor=T.PRIMARY, color=T.ON_PRIMARY, shape=ft.RoundedRectangleBorder(radius=8)),
    )

    if is_mobile(page):
        dlg = ft.BottomSheet(
            content=ft.Container(
                padding=pad(h=14, v=14),
                bgcolor=T.SURFACE,
                border_radius=ft.BorderRadius(top_left=20, top_right=20, bottom_left=0, bottom_right=0),
                content=ft.Column(
                    spacing=10,
                    tight=True,
                    controls=[
                        header_ctrl,
                        box_resumo,
                        ft.Divider(height=1, color=T.BORDER),
                        ft.Container(content=corpo_lista, height=340),
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            controls=[btn_redistribuir, btn_fechar],
                        ),
                    ],
                ),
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
            title=header_ctrl,
            content=ft.Container(
                width=520,
                content=ft.Column(
                    spacing=10,
                    tight=True,
                    controls=[
                        box_resumo,
                        ft.Divider(height=1, color=T.BORDER),
                        ft.Container(content=corpo_lista, height=340),
                    ],
                ),
            ),
            actions=[btn_redistribuir, btn_fechar],
            actions_alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            on_dismiss=lambda _: estado.__setitem__("fechado", True),
        )

    dlg_ref["dlg"] = dlg
    abrir_dialogo(page, dlg)
