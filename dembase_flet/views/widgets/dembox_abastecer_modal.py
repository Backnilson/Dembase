"""
=============================================================================
DemBase v3 — views/widgets/dembox_abastecer_modal.py (Flet 1.0.1)
Modal Universal de Abastecimento / Agendamento de DemBoxes:
- Único ponto de entrada para abastecer/guardar em qualquer DemBox
  (provisão mensal, dívida/objetivo ou recém-criado), tanto na tela
  de DemBoxes quanto no Dashboard.
- Chips modernos de 1 clique para Status (Pago vs Pendente), Data
  (Ontem / Hoje / Escolher data com ft.DatePicker Flet 1.0.1),
  Conta Bancária de Origem e Pote Financeiro.
=============================================================================
"""
from __future__ import annotations

import inspect
import re
from datetime import date, datetime, timedelta
from typing import Any, Callable, Optional

import flet as ft

from core.constants import formatar_moeda, formatar_moeda_input
from core.responsive import is_mobile
import core.theme as T
from core.theme import abrir_dialogo, borda, fechar_dialogo, mostrar_feedback, pad
from core.theme_tokens import (
    cor_pote_adaptativa,
    emoji_pote,
    estilo_badge_adaptativo,
    estilo_banner_adaptativo,
)


def _parse_valor_br(raw: str) -> float:
    """Interpreta valor monetário BR/US (ex: '1.250,50', '50,9', '100')."""
    if not raw:
        return 0.0
    limpo = re.sub(r"[^0-9.,]", "", str(raw).strip())
    if not limpo:
        return 0.0
    tem_virg = "," in limpo
    tem_ponto = "." in limpo
    if tem_virg and tem_ponto:
        idx = max(limpo.rfind(","), limpo.rfind("."))
        inteiro = re.sub(r"\D", "", limpo[:idx]) or "0"
        decimal = re.sub(r"\D", "", limpo[idx + 1 :])[:2]
        num_str = f"{inteiro}.{decimal}" if decimal else inteiro
    elif tem_virg:
        idx = limpo.rfind(",")
        inteiro = re.sub(r"\D", "", limpo[:idx]) or "0"
        decimal = re.sub(r"\D", "", limpo[idx + 1 :])[:2]
        num_str = f"{inteiro}.{decimal}" if decimal else inteiro
    elif tem_ponto:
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


def _normalizar_pote_dict(p: Any) -> dict:
    if isinstance(p, dict):
        return p
    return {
        "id": getattr(p, "id", None),
        "nome": getattr(p, "nome", ""),
        "posicao": getattr(p, "posicao", None),
        "cor": getattr(p, "cor", None),
    }


def _sugerir_valor_inicial(cx: dict) -> float:
    """Sugestão inteligente: falta_provisionar > provisao_agendada > valor_meta > 0."""
    for chave in ("falta_provisionar", "provisao_agendada", "valor_meta"):
        try:
            v = float(cx.get(chave) or 0.0)
            if v > 0:
                return round(v, 2)
        except (TypeError, ValueError):
            continue
    return 0.0


def _disparar_on_sucesso(page: ft.Page, on_sucesso: Optional[Callable]) -> None:
    if not callable(on_sucesso):
        return
    try:
        res = on_sucesso()
        if inspect.isawaitable(res):
            page.run_task(lambda: res)
    except Exception:
        pass


def abrir_modal_abastecer_dembox(
    page: ft.Page,
    db,
    cx: dict,
    *,
    contas: list[dict] | None = None,
    potes: list[dict] | None = None,
    on_sucesso=None,
    data_inicial: date | None = None,
    status_inicial: str | None = None,
):
    """
    Abre o Modal Universal de Abastecimento / Agendamento de DemBox (Flet 1.0.1).
    Funciona de forma 100% idêntica para qualquer modalidade de DemBox
    (provisao_mensal, divida/objetivo ou recém-criado).
    """
    hoje = date.today()
    ontem = hoje - timedelta(days=1)

    nome_cx = str(cx.get("nome") or "DemBox").strip()
    cx_id = str(cx.get("id") or "").strip()
    saldo_disp = float(
        cx.get("saldo_disponivel")
        if cx.get("saldo_disponivel") is not None
        else (cx.get("saldo_atual") or 0.0)
    )
    valor_meta = float(cx.get("valor_meta") or 0.0)
    falta_prov = float(cx.get("falta_provisionar") or 0.0)

    # Carrega contas e potes se não fornecidos
    lista_contas: list[dict] = list(contas) if contas is not None else []
    if contas is None:
        try:
            lista_contas = list(db.listar_contas() or [])
        except Exception:
            lista_contas = []

    lista_potes_raw: list[Any] = list(potes) if potes is not None else []
    if potes is None:
        try:
            if hasattr(db, "listar_potes"):
                lista_potes_raw = list(db.listar_potes() or [])
            else:
                import services.potes_service as potes_svc
                lista_potes_raw = list(potes_svc.carregar_potes() or [])
        except Exception:
            lista_potes_raw = []
    lista_potes: list[dict] = [_normalizar_pote_dict(p) for p in lista_potes_raw if _normalizar_pote_dict(p).get("id")]

    # Estado local do modal
    data_sel_init = data_inicial if isinstance(data_inicial, date) else hoje
    if status_inicial and str(status_inicial).strip().lower() in ("pago", "pendente"):
        status_init = "Pago" if str(status_inicial).strip().lower() == "pago" else "Pendente"
    else:
        status_init = "Pendente" if data_sel_init > hoje else "Pago"

    ids_contas = {str(c["id"]) for c in lista_contas if c.get("id")}
    conta_cx = str(cx.get("conta_id")) if cx.get("conta_id") else None
    conta_init = conta_cx if (conta_cx in ids_contas) else (str(lista_contas[0]["id"]) if lista_contas else None)

    ids_potes = {str(p["id"]) for p in lista_potes if p.get("id")}
    pote_cx = str(cx.get("pote_id")) if cx.get("pote_id") else None
    pote_init = pote_cx if (pote_cx in ids_potes) else (str(lista_potes[0]["id"]) if lista_potes else None)

    estado: dict[str, Any] = {
        "data": data_sel_init,
        "status": status_init,
        "conta_id": conta_init,
        "pote_id": pote_init,
        "salvando": False,
        "fechado": False,
    }
    dlg_ref: dict[str, Optional[ft.Control]] = {"dlg": None}

    # 1. Campo de Valor pré-preenchido com sugestão inteligente
    val_sug = _sugerir_valor_inicial(cx)
    txt_valor = ft.TextField(
        label="Valor a Guardar (R$) *",
        hint_text="0,00",
        value=formatar_moeda_input(val_sug) if val_sug > 0 else "",
        prefix=ft.Text("R$ ", size=18, weight=ft.FontWeight.BOLD, color=T.PRIMARY),
        text_size=20,
        text_align=ft.TextAlign.CENTER,
        keyboard_type=ft.KeyboardType.NUMBER,
        input_filter=ft.InputFilter(regex_string=r"[0-9.,]", allow=True, replacement_string=""),
        autofocus=(val_sug <= 0),
        color=T.PRIMARY,
        text_style=ft.TextStyle(weight=ft.FontWeight.BOLD),
        border_radius=12,
        border_color=T.BORDER,
        focused_border_color=T.PRIMARY,
        content_padding=pad(h=14, v=10),
    )

    # Containers dinâmicos
    # IMPORTANTE (Flutter/Flet 1.0.1): Row com filhos expand=True NÃO pode usar wrap=True
    # (Wrap não aceita Expanded/ParentDataWidget e gera bloco cinza de erro no Flutter).
    row_status = ft.Row(spacing=8)
    row_data = ft.Row(spacing=8, wrap=True)
    row_contas = ft.Row(spacing=6, run_spacing=6, wrap=True)
    row_potes = ft.Row(spacing=6, run_spacing=6, wrap=True)
    box_info = ft.Container(border_radius=10, padding=pad(h=12, v=9))
    btn_confirmar = ft.FilledButton(
        height=44,
    )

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

    # 2. Seletor de Status (Pago vs Pendente)
    def _selecionar_status(novo_status: str):
        estado["status"] = novo_status
        _renderizar_controles_dinamicos()
        _safe_update()

    def _construir_chips_status():
        eh_pago = estado["status"] == "Pago"
        cor_pago = T.PRIMARY
        cor_pend = T.WARNING
        bg_pago, fg_pago = estilo_badge_adaptativo(cor_pago)
        bg_pend, fg_pend = estilo_badge_adaptativo(cor_pend)

        chip_pago = ft.Container(
            content=ft.Row(
                controls=[
                    ft.Icon(
                        ft.Icons.CHECK_CIRCLE_ROUNDED if eh_pago else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                        size=16,
                        color=fg_pago if eh_pago else T.TEXT_MUTED,
                    ),
                    ft.Text(
                        "Já guardei (Pago)",
                        size=12.5,
                        weight=ft.FontWeight.W_700 if eh_pago else ft.FontWeight.W_500,
                        color=fg_pago if eh_pago else T.TEXT_MUTED,
                    ),
                ],
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=pad(h=12, v=9),
            bgcolor=bg_pago if eh_pago else T.SURFACE_ALT,
            border=borda(1.5 if eh_pago else 1, cor_pago if eh_pago else T.BORDER),
            border_radius=10,
            ink=True,
            expand=True,
            alignment=T.centro(),
            on_click=lambda _: _selecionar_status("Pago"),
        )

        chip_pend = ft.Container(
            content=ft.Row(
                controls=[
                    ft.Icon(
                        ft.Icons.SCHEDULE_ROUNDED if not eh_pago else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                        size=16,
                        color=fg_pend if not eh_pago else T.TEXT_MUTED,
                    ),
                    ft.Text(
                        "Agendar (Pendente)",
                        size=12.5,
                        weight=ft.FontWeight.W_700 if not eh_pago else ft.FontWeight.W_500,
                        color=fg_pend if not eh_pago else T.TEXT_MUTED,
                    ),
                ],
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=pad(h=12, v=9),
            bgcolor=bg_pend if not eh_pago else T.SURFACE_ALT,
            border=borda(1.5 if not eh_pago else 1, cor_pend if not eh_pago else T.BORDER),
            border_radius=10,
            ink=True,
            expand=True,
            alignment=T.centro(),
            on_click=lambda _: _selecionar_status("Pendente"),
        )
        row_status.controls = [chip_pago, chip_pend]

    # 3. Seletor de Data (Ontem · Hoje · Escolher data com ft.DatePicker Flet 1.0.1)
    def _selecionar_data(nova_data: date):
        estado["data"] = nova_data
        # Inteligência automática: data futura -> Pendente; Hoje/Ontem -> Pago (usuário pode trocar manualmente)
        if nova_data > hoje:
            estado["status"] = "Pendente"
        else:
            estado["status"] = "Pago"
        _renderizar_controles_dinamicos()
        _safe_update()

    def _ao_escolher_data_picker(e):
        val = getattr(e.control, "value", None)
        if isinstance(val, datetime):
            _selecionar_data(val.date())
        elif isinstance(val, date):
            _selecionar_data(val)

    def _abrir_date_picker(_=None):
        dp = ft.DatePicker(
            value=datetime(estado["data"].year, estado["data"].month, estado["data"].day),
            first_date=datetime(2020, 1, 1),
            last_date=datetime(2035, 12, 31),
            on_change=_ao_escolher_data_picker,
        )
        page.show_dialog(dp)

    def _construir_chips_data():
        d_sel = estado["data"]
        eh_ontem = d_sel == ontem
        eh_hoje = d_sel == hoje
        eh_outra = not (eh_ontem or eh_hoje)

        def _chip_dt(label: str, ativo: bool, on_click, icone=None):
            bg, fg = estilo_badge_adaptativo(T.PRIMARY)
            ctrls = []
            if icone:
                ctrls.append(ft.Icon(icone, size=14, color=fg if ativo else T.TEXT_MUTED))
            ctrls.append(
                ft.Text(
                    label,
                    size=12,
                    weight=ft.FontWeight.W_700 if ativo else ft.FontWeight.W_500,
                    color=fg if ativo else T.TEXT_MUTED,
                )
            )
            return ft.Container(
                content=ft.Row(
                    controls=ctrls,
                    spacing=5,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                padding=pad(h=11, v=7),
                bgcolor=bg if ativo else T.SURFACE_ALT,
                border=borda(1.3 if ativo else 1, T.PRIMARY if ativo else T.BORDER),
                border_radius=9,
                ink=True,
                on_click=on_click,
            )

        lbl_escolher = d_sel.strftime("%d/%m/%Y") if eh_outra else "Escolher data"
        row_data.controls = [
            _chip_dt("Ontem", eh_ontem, lambda _: _selecionar_data(ontem)),
            _chip_dt("Hoje", eh_hoje, lambda _: _selecionar_data(hoje)),
            _chip_dt(lbl_escolher, eh_outra, _abrir_date_picker, icone=ft.Icons.CALENDAR_MONTH_ROUNDED),
        ]

    # 4. Conta Bancária de Origem (chips de 1 clique)
    def _selecionar_conta(cid: str):
        estado["conta_id"] = cid
        _construir_chips_contas()
        _safe_update()

    def _construir_chips_contas():
        if not lista_contas:
            row_contas.controls = [
                ft.Text("Nenhuma conta bancária cadastrada.", size=12, color=T.TEXT_MUTED, italic=True)
            ]
            return
        bg_sel, fg_sel = estilo_badge_adaptativo(T.PRIMARY)
        ctrls: list[ft.Control] = []
        for c in lista_contas:
            cid = str(c.get("id") or "")
            cnome = str(c.get("nome") or "Conta").strip()
            ativo = cid == str(estado["conta_id"] or "")
            ctrls.append(
                ft.Container(
                    content=ft.Row(
                        controls=[
                            ft.Icon(
                                ft.Icons.ACCOUNT_BALANCE_ROUNDED,
                                size=14,
                                color=fg_sel if ativo else T.TEXT_MUTED,
                            ),
                            ft.Text(
                                cnome,
                                size=12,
                                weight=ft.FontWeight.W_700 if ativo else ft.FontWeight.W_500,
                                color=fg_sel if ativo else T.TEXT_PRIMARY,
                            ),
                        ],
                        spacing=5,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    padding=pad(h=10, v=7),
                    bgcolor=bg_sel if ativo else T.SURFACE_ALT,
                    border=borda(1.3 if ativo else 1, T.PRIMARY if ativo else T.BORDER),
                    border_radius=9,
                    ink=True,
                    on_click=lambda _, _cid=cid: _selecionar_conta(_cid),
                )
            )
        row_contas.controls = ctrls

    # 5. Pote Financeiro (chips de 1 clique com tokens WCAG AA)
    def _selecionar_pote(pid: str):
        estado["pote_id"] = pid
        _construir_chips_potes()
        _safe_update()

    def _construir_chips_potes():
        if not lista_potes:
            row_potes.controls = [
                ft.Text("Nenhum pote disponível.", size=12, color=T.TEXT_MUTED, italic=True)
            ]
            return
        ctrls: list[ft.Control] = []
        for p in lista_potes:
            pid = str(p.get("id") or "")
            pnome = str(p.get("nome") or "Pote").strip()
            ppos = p.get("posicao")
            cor_p = cor_pote_adaptativa(ppos, pnome, p.get("cor"))
            bg_p, fg_p = estilo_badge_adaptativo(cor_p)
            ativo = pid == str(estado["pote_id"] or "")
            ctrls.append(
                ft.Container(
                    content=ft.Text(
                        f"{emoji_pote(ppos, pnome)} {pnome}",
                        size=12,
                        weight=ft.FontWeight.W_700 if ativo else ft.FontWeight.W_500,
                        color=fg_p if ativo else T.TEXT_MUTED,
                    ),
                    padding=pad(h=10, v=7),
                    bgcolor=bg_p if ativo else T.SURFACE_ALT,
                    border=borda(1.4 if ativo else 1, cor_p if ativo else T.BORDER),
                    border_radius=9,
                    ink=True,
                    on_click=lambda _, _pid=pid: _selecionar_pote(_pid),
                )
            )
        row_potes.controls = ctrls

    # 6. Caixa informativa dinâmica + Botão principal dinâmico
    def _atualizar_box_e_botao():
        eh_pago = estado["status"] == "Pago"
        data_br = estado["data"].strftime("%d/%m/%Y")
        if eh_pago:
            bg_i, bd_i, fg_i = estilo_banner_adaptativo(T.PRIMARY)
            msg = "O valor sai imediatamente da Conta Bancária escolhida e abastece o saldo disponível deste DemBox."
            icone_i = ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED
            btn_texto = "Confirmar e Guardar"
            btn_icone = ft.Icons.SAVINGS_ROUNDED
            btn_bg = T.PRIMARY
            btn_fg = T.ON_PRIMARY
        else:
            bg_i, bd_i, fg_i = estilo_banner_adaptativo(T.WARNING)
            msg = (
                f"Entra em Despesas Pendentes em {data_br}. "
                "Não altera seu saldo bancário nem o DemBox até você marcar como Pago."
            )
            icone_i = ft.Icons.EVENT_NOTE_ROUNDED
            btn_texto = "Agendar Provisão"
            btn_icone = ft.Icons.SCHEDULE_SEND_ROUNDED
            btn_bg = T.WARNING
            btn_fg = "#0F172A"

        box_info.bgcolor = bg_i
        box_info.border = borda(1, bd_i)
        box_info.content = ft.Row(
            controls=[
                ft.Icon(icone_i, size=16, color=fg_i),
                ft.Text(msg, size=11.5, color=fg_i, weight=ft.FontWeight.W_500, expand=True),
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )

        btn_confirmar.disabled = estado["salvando"]
        if estado["salvando"]:
            btn_confirmar.content = ft.Row(
                controls=[
                    ft.ProgressRing(width=16, height=16, stroke_width=2, color=btn_fg),
                    ft.Text("Salvando...", size=13.5, weight=ft.FontWeight.BOLD, color=btn_fg),
                ],
                spacing=8,
                tight=True,
                alignment=ft.MainAxisAlignment.CENTER,
            )
        else:
            btn_confirmar.content = ft.Row(
                controls=[
                    ft.Icon(btn_icone, size=17, color=btn_fg),
                    ft.Text(btn_texto, size=13.5, weight=ft.FontWeight.BOLD, color=btn_fg),
                ],
                spacing=7,
                tight=True,
                alignment=ft.MainAxisAlignment.CENTER,
            )
        btn_confirmar.style = ft.ButtonStyle(
            bgcolor=btn_bg,
            color=btn_fg,
            padding=pad(h=18, v=10),
            shape=ft.RoundedRectangleBorder(radius=10),
        )

    def _renderizar_controles_dinamicos():
        _construir_chips_status()
        _construir_chips_data()
        _construir_chips_contas()
        _construir_chips_potes()
        _atualizar_box_e_botao()

    # 7. Ação de confirmação
    def _confirmar(_=None):
        if estado["salvando"]:
            return
        valor = _parse_valor_br(txt_valor.value or "")
        if valor <= 0:
            mostrar_feedback(page, "Informe um valor maior que zero.", "alerta")
            return
        if not estado["conta_id"]:
            mostrar_feedback(page, "Selecione a Conta Bancária de origem.", "alerta")
            return

        estado["salvando"] = True
        _atualizar_box_e_botao()
        _safe_update()

        status_sel = estado["status"]
        data_sel = estado["data"]
        conta_sel = estado["conta_id"]
        pote_sel = estado["pote_id"]

        try:
            db.injetar_saldo_caixinha(
                caixinha_id=cx_id,
                valor=valor,
                conta_id=conta_sel,
                pote_id=pote_sel,
                data_aporte=data_sel.isoformat(),
                status=status_sel,
                status_despesa=status_sel,
            )
            _fechar()
            if status_sel == "Pago":
                mostrar_feedback(
                    page,
                    f"{formatar_moeda(valor)} guardado em '{nome_cx}'!",
                    "sucesso",
                )
            else:
                mostrar_feedback(
                    page,
                    f"Provisão de {formatar_moeda(valor)} agendada para {data_sel.strftime('%d/%m/%Y')}!",
                    "sucesso",
                )
            _disparar_on_sucesso(page, on_sucesso)
        except Exception as ex:
            estado["salvando"] = False
            _atualizar_box_e_botao()
            _safe_update()
            mostrar_feedback(page, f"Erro ao salvar abastecimento: {ex}", "erro")

    btn_confirmar.on_click = _confirmar
    btn_cancelar = ft.TextButton(
        content=ft.Text("Cancelar", size=13.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
        height=44,
        on_click=_fechar,
    )

    # Renderização inicial dos controles
    _renderizar_controles_dinamicos()

    # Subtítulo com saldo disponível atual e meta/falta
    partes_sub = [f"Disponível: {formatar_moeda(saldo_disp)}"]
    if valor_meta > 0:
        partes_sub.append(f"Meta: {formatar_moeda(valor_meta)}")
    if falta_prov > 0:
        partes_sub.append(f"Falta: {formatar_moeda(falta_prov)}")
    subtitulo_txt = " · ".join(partes_sub)

    corpo = ft.Column(
        controls=[
            ft.Container(content=txt_valor, padding=pad(top=8)),
            ft.Column(
                controls=[
                    ft.Text("Status do Abastecimento", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                    row_status,
                ],
                spacing=5,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            ft.Column(
                controls=[
                    ft.Text("Data do Abastecimento", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                    row_data,
                ],
                spacing=5,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            ft.Column(
                controls=[
                    ft.Text("Conta Bancária de Origem", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                    row_contas,
                ],
                spacing=5,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            ft.Column(
                controls=[
                    ft.Text("Pote Financeiro", size=11.5, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                    row_potes,
                ],
                spacing=5,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            box_info,
        ],
        spacing=12,
        tight=True,
        horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        scroll=ft.ScrollMode.AUTO,
    )

    header_ctrl = ft.Column(
        controls=[
            ft.Row(
                controls=[
                    ft.Container(
                        content=ft.Icon(ft.Icons.INVENTORY_2_ROUNDED, color=T.PRIMARY, size=18),
                        padding=pad(all_=7),
                        bgcolor=f"{T.PRIMARY}1A",
                        border_radius=9,
                    ),
                    ft.Column(
                        controls=[
                            ft.Text(
                                f"Abastecer / Agendar · {nome_cx}",
                                size=15.5,
                                weight=ft.FontWeight.W_700,
                                color=T.TEXT_PRIMARY,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                subtitulo_txt,
                                size=11.5,
                                color=T.ERROR if saldo_disp < 0 else T.TEXT_MUTED,
                                weight=ft.FontWeight.W_600 if saldo_disp < 0 else ft.FontWeight.W_400,
                            ),
                        ],
                        spacing=1,
                        expand=True,
                    ),
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        ],
        tight=True,
    )

    mobile = is_mobile(page)
    if mobile:
        btn_confirmar.expand = True
        dlg = ft.BottomSheet(
            content=ft.Container(
                content=ft.Column(
                    controls=[
                        header_ctrl,
                        ft.Divider(height=1, color=T.BORDER),
                        ft.Container(content=corpo, expand=True),
                        ft.Row(controls=[btn_cancelar, btn_confirmar], spacing=8),
                    ],
                    spacing=12,
                    tight=True,
                ),
                padding=pad(h=16, v=14),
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
            title=header_ctrl,
            content=ft.Container(
                content=corpo,
                width=480,
                padding=pad(top=2, bottom=2),
            ),
            actions=[btn_cancelar, btn_confirmar],
            actions_alignment=ft.MainAxisAlignment.END,
            on_dismiss=lambda _: estado.__setitem__("fechado", True),
        )

    dlg_ref["dlg"] = dlg
    abrir_dialogo(page, dlg)
