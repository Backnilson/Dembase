"""
=============================================================================
DemBase v3 — views/widgets/fechamento_dia_sheet.py  (Flet 1.0.1)
Sheet/Modal Responsivo de Fechamento Rápido do Dia (Painel do Trabalhador):
- Mobile (<768px): BottomSheet rolável | Desktop (>=768px): AlertDialog
- Valor bruto (Total Rápido ou dividido por App/Fonte)
- Status 'Já recebi (Pago)' vs 'A receber (Pendente)' com data prevista + conta
- Auto-detecção das despesas já lançadas na data na Categoria Âncora
- Formulário rápido para adicionar novas despesas operacionais do dia
- Alerta Anti-Duplicidade (TT.estilo_banner_adaptativo(T.WARNING)) com
  confirmação explícita obrigatória antes de salvar
- Campos extras habilitados + atalho persistente de Modo Preguiça
- Preview em tempo real do Lucro Real do Dia (+/-)
=============================================================================
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Callable, Optional

import flet as ft

from core import theme as T
from core.theme import (
    pad,
    borda,
    campo_estilo,
    dropdown_estilo,
    botao_primario,
    botao_outline,
    mostrar_feedback,
)
from core import security as _sec
from core import theme_tokens as TT
from core.constants import formatar_moeda, formatar_data_br
from core.responsive import is_mobile
from core.trabalho import (
    CAMPOS_EXTRAS_PADRAO,
    calcular_data_repasse_prevista,
    detectar_duplicidade_despesa_ancora,
)
import services.supabase_client as db


def _parse_float(txt: str | None) -> float:
    s = str(txt or "").strip().replace("R$", "").replace(" ", "")
    if not s:
        return 0.0
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return max(0.0, float(s))
    except ValueError:
        return 0.0


def _parse_int(txt: str | None) -> int:
    try:
        return max(0, int(str(txt or "").strip()))
    except ValueError:
        return 0


def _parse_data_iso(txt: str | None, fallback: date) -> str:
    s = str(txt or "").strip()
    if not s:
        return fallback.isoformat()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:10], fmt).date().isoformat()
        except ValueError:
            continue
    return fallback.isoformat()


def abrir_fechamento_dia_sheet(
    page: ft.Page,
    perfil_trabalho: dict,
    data_inicial: str | None = None,
    on_salvo: Optional[Callable[[dict | None], None]] = None,
) -> None:
    """
    Abre o sheet/modal responsivo de Fechamento do Dia para o Perfil de Trabalho.
    """
    import services.trabalho_service as trabalho_svc

    if not isinstance(perfil_trabalho, dict) or not perfil_trabalho.get("id"):
        mostrar_feedback(page, "Perfil de Trabalho inválido.", "erro")
        return

    perfil_id = str(perfil_trabalho["id"])
    perfil_nome = str(perfil_trabalho.get("nome") or "Trabalho")
    cat_ancora_id = str(perfil_trabalho.get("categoria_ancora_id") or "")
    conta_padrao_id = str(perfil_trabalho.get("conta_padrao_id") or "")
    mobile = is_mobile(page)

    hoje_d = date.today()
    dt_ini_iso = _parse_data_iso(data_inicial, hoje_d)

    # Carrega fontes, contas e subcategorias da âncora
    try:
        fontes = trabalho_svc.listar_fontes_trabalho(perfil_id) or []
    except Exception:
        fontes = []
    fontes_ativas = [f for f in fontes if isinstance(f, dict) and f.get("ativo", True)]

    contas = db.listar_contas() or []
    subcats = db.listar_subcategorias(cat_ancora_id) if cat_ancora_id else []

    campos_cfg = dict(CAMPOS_EXTRAS_PADRAO)
    if isinstance(perfil_trabalho.get("campos_extras_config"), dict):
        campos_cfg.update(perfil_trabalho["campos_extras_config"])

    estado = {
        "data_iso": dt_ini_iso,
        "modo_bruto": "por_fonte" if len(fontes_ativas) >= 2 else "total",
        "status": "Pago",  # "Pago" | "Pendente"
        "despesas_existentes": [],
        "total_despesas_existentes": 0.0,
        "novas_despesas": [],
        "alertas_duplicidade": [],
        "confirmou_duplicidade": False,
        "mostrar_modo_preguica": False,
        "salvando": False,
    }

    dialog_ref: list[Optional[ft.Control]] = [None]
    ja_fechado = [False]

    def _fechar(_=None) -> None:
        if ja_fechado[0]:
            return
        ja_fechado[0] = True
        try:
            page.pop_dialog()
        except Exception:
            pass
        if dialog_ref[0] is not None:
            dialog_ref[0].open = False
        try:
            page.update()
        except Exception:
            pass

    # --- Data do trabalho ---
    tf_data = ft.TextField(
        label="Data trabalhada",
        value=formatar_data_br(dt_ini_iso),
        width=155,
        **campo_estilo(),
    )

    # --- Receitas: modo total rápido vs por fonte ---
    tf_bruto_total = ft.TextField(
        label="Faturamento Bruto do Dia (R$)",
        hint_text="Ex: 240,00",
        keyboard_type=ft.KeyboardType.NUMBER,
        expand=True,
        **campo_estilo(),
    )
    dd_fonte_unica = ft.Dropdown(
        label="App / Fonte (opcional)",
        value="",
        options=[
            ft.dropdown.Option(key="", text="Geral / Sem fonte específica"),
            *[
                ft.dropdown.Option(key=str(f.get("id")), text=str(f.get("nome") or "Fonte"))
                for f in fontes_ativas
            ],
        ],
        expand=True,
        **dropdown_estilo(),
    )

    inputs_por_fonte: dict[str, ft.TextField] = {}
    for f in fontes_ativas:
        fid = str(f.get("id") or "")
        if not fid:
            continue
        prazo = int(f.get("prazo_repasse_dias") or 0)
        hint_p = f"Repasse +{prazo}d" if prazo > 0 else "Ex: 0,00"
        inputs_por_fonte[fid] = ft.TextField(
            label=f"{f.get('nome')} (R$)",
            hint_text=hint_p,
            keyboard_type=ft.KeyboardType.NUMBER,
            **campo_estilo(),
        )

    box_modo_bruto = ft.Container()
    row_toggle_modo = ft.Row(spacing=8)

    # --- Status Pago vs Pendente + Data Prevista + Conta ---
    row_status = ft.Row(spacing=8)
    tf_data_repasse = ft.TextField(
        label="Data prevista do repasse",
        value=formatar_data_br(calcular_data_repasse_prevista(dt_ini_iso, 7)),
        visible=False,
        **campo_estilo(),
    )

    conta_init_val = (
        conta_padrao_id
        if any(str(c.get("id")) == conta_padrao_id for c in contas)
        else (str(contas[0].get("id")) if contas else "")
    )
    dd_conta = ft.Dropdown(
        label="Conta Bancária de Destino",
        value=conta_init_val or None,
        options=[
            ft.dropdown.Option(key=str(c.get("id")), text=str(c.get("nome") or "Conta"))
            for c in contas
        ],
        **dropdown_estilo(),
    )

    # --- Auto-detecção de despesas na Categoria Âncora ---
    box_despesas_detectadas = ft.Container()

    # --- Adição rápida de nova despesa operacional ---
    tf_nova_desp_val = ft.TextField(
        label="Valor (R$)",
        hint_text="Ex: 35,00",
        keyboard_type=ft.KeyboardType.NUMBER,
        width=130,
        **campo_estilo(),
    )
    tf_nova_desp_desc = ft.TextField(
        label="Descrição da despesa",
        hint_text="Ex: Gasolina, Óleo, Pedágio...",
        expand=True,
        **campo_estilo(),
    )
    dd_nova_desp_sub = ft.Dropdown(
        label="Subcategoria (opcional)",
        value="",
        options=[
            ft.dropdown.Option(key="", text="Sem subcategoria"),
            *[
                ft.dropdown.Option(key=str(s.get("id")), text=str(s.get("nome") or "Sub"))
                for s in (subcats or [])
            ],
        ],
        expand=True,
        **dropdown_estilo(),
    )
    dd_nova_desp_forma = ft.Dropdown(
        label="Forma",
        value="Pix",
        options=[
            ft.dropdown.Option(key=fm, text=fm)
            for fm in ("Pix", "Débito", "Dinheiro", "Crédito")
        ],
        width=130,
        **dropdown_estilo(),
    )
    col_novas_despesas = ft.Column(spacing=6)

    # --- Banner Anti-Duplicidade ---
    cb_confirmar_dup = ft.Checkbox(
        label="Confirmo que não é duplicidade e desejo lançar mesmo assim",
        value=False,
        active_color=T.WARNING,
    )
    box_duplicidade = ft.Container(visible=False)

    # --- Campos Extras do Dia + Modo Preguiça ---
    tf_km = ft.TextField(
        label="KM Rodados",
        hint_text="Ex: 120",
        keyboard_type=ft.KeyboardType.NUMBER,
        expand=True,
        **campo_estilo(),
    )
    tf_horas = ft.TextField(
        label="Horas Trabalhadas",
        hint_text="Ex: 6,5",
        keyboard_type=ft.KeyboardType.NUMBER,
        expand=True,
        **campo_estilo(),
    )
    tf_corridas = ft.TextField(
        label="Qtd. Corridas / Serviços",
        hint_text="Ex: 18",
        keyboard_type=ft.KeyboardType.NUMBER,
        expand=True,
        **campo_estilo(),
    )
    tf_litros = ft.TextField(
        label="Combustível (Litros)",
        hint_text="Ex: 4,2",
        keyboard_type=ft.KeyboardType.NUMBER,
        expand=True,
        **campo_estilo(),
    )
    tf_obs = ft.TextField(
        label="Observação do dia (opcional)",
        hint_text="Ex: Chuva forte, taxa dinâmica boa...",
        **campo_estilo(),
    )

    box_campos_extras_ativos = ft.Container()
    box_modo_preguica = ft.Container(visible=False)

    # --- Preview ao vivo do Lucro ---
    box_preview_lucro = ft.Container()

    def _calcular_bruto_atual() -> float:
        if estado["modo_bruto"] == "por_fonte" and inputs_por_fonte:
            return sum(_parse_float(tf.value) for tf in inputs_por_fonte.values())
        return _parse_float(tf_bruto_total.value)

    def _atualizar_preview(_=None) -> None:
        bruto = _calcular_bruto_atual()
        desp_exist = float(estado["total_despesas_existentes"] or 0.0)
        desp_novas = sum(float(d.get("valor") or 0.0) for d in estado["novas_despesas"])
        desp_total = desp_exist + desp_novas
        lucro = bruto - desp_total

        cor_l = T.RECEITA if lucro >= 0 else T.DESPESA
        bg_l, bd_l, txt_l = TT.estilo_banner_adaptativo(cor_l)
        box_preview_lucro.content = ft.Container(
            padding=pad(h=14, v=10),
            border_radius=12,
            bgcolor=bg_l,
            border=borda(1, bd_l),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                wrap=True,
                spacing=10,
                controls=[
                    ft.Column(
                        spacing=1,
                        tight=True,
                        controls=[
                            ft.Text("Prévia do Lucro Real do Dia", size=11.5, color=T.TEXT_MUTED),
                            ft.Text(
                                f"Bruto {formatar_moeda(bruto)}  −  Despesas {formatar_moeda(desp_total)}",
                                size=12,
                                color=T.TEXT_PRIMARY,
                                weight=ft.FontWeight.W_500,
                            ),
                        ],
                    ),
                    ft.Text(
                        formatar_moeda(lucro),
                        size=18,
                        weight=ft.FontWeight.W_800,
                        color=txt_l,
                    ),
                ],
            ),
        )
        try:
            page.update()
        except Exception:
            pass

    tf_bruto_total.on_change = _atualizar_preview
    for tf_f in inputs_por_fonte.values():
        tf_f.on_change = _atualizar_preview

    def _reavaliar_duplicidade() -> None:
        if not estado["novas_despesas"]:
            estado["alertas_duplicidade"] = []
            estado["confirmou_duplicidade"] = False
            cb_confirmar_dup.value = False
            box_duplicidade.visible = False
            return

        alertas: list = []
        try:
            res_loc = detectar_duplicidade_despesa_ancora(
                estado["novas_despesas"],
                estado["despesas_existentes"],
            )
            if isinstance(res_loc, dict):
                alertas = res_loc.get("alertas") or []
            elif isinstance(res_loc, list):
                alertas = res_loc
        except Exception:
            alertas = []

        if not alertas:
            for nd in estado["novas_despesas"]:
                try:
                    res_v = trabalho_svc.verificar_duplicidade_despesa_dia(
                        perfil_trabalho_id=perfil_id,
                        data_trabalho=estado["data_iso"],
                        valor=float(nd.get("valor") or 0.0),
                        descricao=str(nd.get("descricao") or ""),
                    )
                    if isinstance(res_v, dict) and res_v.get("tem_alerta"):
                        alertas.extend(res_v.get("alertas") or [])
                except Exception:
                    pass

        estado["alertas_duplicidade"] = alertas
        if not alertas:
            estado["confirmou_duplicidade"] = False
            cb_confirmar_dup.value = False
            box_duplicidade.visible = False
            return

        bg_w, bd_w, txt_w = TT.estilo_banner_adaptativo(T.WARNING)
        linhas_alerta: list[ft.Control] = [
            ft.Row(
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=18, color=txt_w),
                    ft.Text(
                        "Alerta Anti-Duplicidade na Categoria Âncora",
                        size=13,
                        weight=ft.FontWeight.W_700,
                        color=txt_w,
                    ),
                ],
            )
        ]
        for al in alertas:
            msg = (
                al.get("mensagem") or al.get("motivo") or str(al)
                if isinstance(al, dict)
                else str(al)
            )
            linhas_alerta.append(
                ft.Text(f"• {msg}", size=12, color=T.TEXT_PRIMARY)
            )
        linhas_alerta.append(cb_confirmar_dup)

        box_duplicidade.content = ft.Container(
            padding=pad(all_=12),
            border_radius=12,
            bgcolor=bg_w,
            border=borda(1.5, bd_w),
            content=ft.Column(spacing=6, tight=True, controls=linhas_alerta),
        )
        box_duplicidade.visible = True

    def _on_cb_dup_change(e) -> None:
        estado["confirmou_duplicidade"] = bool(e.control.value)

    cb_confirmar_dup.on_change = _on_cb_dup_change

    def _carregar_despesas_dia() -> None:
        try:
            res = trabalho_svc.obter_despesas_ancora_dia(perfil_id, estado["data_iso"])
        except Exception:
            res = None

        itens: list[dict] = []
        total = 0.0
        if isinstance(res, dict):
            itens = res.get("itens") or res.get("despesas") or []
            total = float(res.get("total", 0.0) or 0.0)
        elif isinstance(res, list):
            itens = res
            total = sum(float(i.get("valor", 0.0) or 0.0) for i in itens if isinstance(i, dict))

        if total <= 0.005 and itens:
            total = sum(float(i.get("valor", 0.0) or 0.0) for i in itens if isinstance(i, dict))

        estado["despesas_existentes"] = itens
        estado["total_despesas_existentes"] = total

        if total > 0.005 or itens:
            bg_i, bd_i, txt_i = TT.estilo_banner_adaptativo(T.INFO)
            lista_itens: list[ft.Control] = []
            for it in itens[:6]:
                if not isinstance(it, dict):
                    continue
                d_nome = str(it.get("descricao") or it.get("subcategoria_nome") or "Despesa operacional")
                d_val = float(it.get("valor", 0.0) or 0.0)
                lista_itens.append(
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text(f"• {d_nome}", size=11.5, color=T.TEXT_PRIMARY, expand=True),
                            ft.Text(
                                formatar_moeda(d_val),
                                size=11.5,
                                weight=ft.FontWeight.W_600,
                                color=T.DESPESA,
                            ),
                        ],
                    )
                )
            box_despesas_detectadas.content = ft.Container(
                padding=pad(all_=12),
                border_radius=12,
                bgcolor=bg_i,
                border=borda(1, bd_i),
                content=ft.Column(
                    spacing=6,
                    tight=True,
                    controls=[
                        ft.Text(
                            f"Já encontramos {formatar_moeda(total)} lançados hoje nesta atividade. Há alguma outra despesa de hoje ainda não lançada?",
                            size=12.5,
                            weight=ft.FontWeight.W_600,
                            color=txt_i,
                        ),
                        *lista_itens,
                    ],
                ),
            )
        else:
            box_despesas_detectadas.content = ft.Container(
                padding=pad(h=12, v=9),
                border_radius=10,
                bgcolor=T.SURFACE_ALT,
                border=borda(1, T.BORDER),
                content=ft.Text(
                    "Nenhuma despesa lançada nesta atividade para esta data ainda. Você pode adicionar abaixo se teve algum gasto hoje.",
                    size=12,
                    color=T.TEXT_MUTED,
                ),
            )

        _reavaliar_duplicidade()
        _atualizar_preview()

    def _definir_data(nova_data: date) -> None:
        estado["data_iso"] = nova_data.isoformat()
        tf_data.value = formatar_data_br(nova_data)
        _carregar_despesas_dia()

    def _ao_mudar_data_manual(e) -> None:
        iso = _parse_data_iso(tf_data.value, hoje_d)
        if iso != estado["data_iso"]:
            estado["data_iso"] = iso
            _carregar_despesas_dia()

    tf_data.on_blur = _ao_mudar_data_manual

    def _renderizar_modo_bruto() -> None:
        if fontes_ativas:
            row_toggle_modo.visible = True
            btn_m_total = ft.Container(
                padding=pad(h=10, v=6),
                border_radius=10,
                bgcolor=TT.estilo_badge_adaptativo(T.PRIMARY)[0] if estado["modo_bruto"] == "total" else T.SURFACE_ALT,
                border=borda(1.5 if estado["modo_bruto"] == "total" else 1, T.PRIMARY if estado["modo_bruto"] == "total" else T.BORDER),
                ink=True,
                on_click=lambda _: _set_modo_bruto("total"),
                content=ft.Text(
                    "Total Rápido",
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=T.PRIMARY if estado["modo_bruto"] == "total" else T.TEXT_MUTED,
                ),
            )
            btn_m_fonte = ft.Container(
                padding=pad(h=10, v=6),
                border_radius=10,
                bgcolor=TT.estilo_badge_adaptativo(T.PRIMARY)[0] if estado["modo_bruto"] == "por_fonte" else T.SURFACE_ALT,
                border=borda(1.5 if estado["modo_bruto"] == "por_fonte" else 1, T.PRIMARY if estado["modo_bruto"] == "por_fonte" else T.BORDER),
                ink=True,
                on_click=lambda _: _set_modo_bruto("por_fonte"),
                content=ft.Text(
                    "Dividir por App / Fonte",
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=T.PRIMARY if estado["modo_bruto"] == "por_fonte" else T.TEXT_MUTED,
                ),
            )
            row_toggle_modo.controls = [btn_m_total, btn_m_fonte]
        else:
            row_toggle_modo.visible = False

        if estado["modo_bruto"] == "por_fonte" and inputs_por_fonte:
            box_modo_bruto.content = ft.Column(
                spacing=8,
                controls=list(inputs_por_fonte.values()),
            )
        else:
            box_modo_bruto.content = ft.Column(
                spacing=8,
                controls=[
                    tf_bruto_total,
                    *(
                        [dd_fonte_unica]
                        if fontes_ativas
                        else []
                    ),
                ],
            )

    def _set_modo_bruto(novo: str) -> None:
        estado["modo_bruto"] = novo
        _renderizar_modo_bruto()
        _atualizar_preview()

    def _renderizar_status() -> None:
        opcoes_st = [
            ("Pago", "✅ Já recebi (Pago)", T.RECEITA),
            ("Pendente", "⏳ A receber (Pendente)", T.WARNING),
        ]
        ctrls: list[ft.Control] = []
        for val, lbl, cor in opcoes_st:
            sel = estado["status"] == val
            bg = TT.estilo_badge_adaptativo(cor)[0] if sel else T.SURFACE_ALT
            ctrls.append(
                ft.Container(
                    expand=True,
                    padding=pad(h=10, v=9),
                    border_radius=10,
                    bgcolor=bg,
                    border=borda(1.8 if sel else 1, cor if sel else T.BORDER),
                    alignment=ft.Alignment(0, 0),
                    ink=True,
                    on_click=lambda _, v=val: _set_status(v),
                    content=ft.Text(
                        lbl,
                        size=12.5,
                        weight=ft.FontWeight.W_700 if sel else ft.FontWeight.W_500,
                        color=cor if sel else T.TEXT_PRIMARY,
                    ),
                )
            )
        row_status.controls = ctrls
        tf_data_repasse.visible = estado["status"] == "Pendente"

    def _set_status(novo_st: str) -> None:
        estado["status"] = novo_st
        _renderizar_status()
        try:
            page.update()
        except Exception:
            pass

    def _renderizar_novas_despesas() -> None:
        itens_ui: list[ft.Control] = []
        for idx, d in enumerate(estado["novas_despesas"]):
            sub_txt = f" · {d['subcategoria_nome']}" if d.get("subcategoria_nome") else ""
            itens_ui.append(
                ft.Container(
                    padding=pad(h=10, v=7),
                    border_radius=10,
                    bgcolor=T.SURFACE_ALT,
                    border=borda(1, T.BORDER),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Column(
                                spacing=1,
                                tight=True,
                                expand=True,
                                controls=[
                                    ft.Text(
                                        d.get("descricao") or "Nova despesa",
                                        size=12.5,
                                        weight=ft.FontWeight.W_600,
                                        color=T.TEXT_PRIMARY,
                                    ),
                                    ft.Text(
                                        f"{d.get('forma_movimentacao', 'Pix')}{sub_txt}",
                                        size=11,
                                        color=T.TEXT_MUTED,
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=4,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(
                                        f"- {formatar_moeda(d['valor'])}",
                                        size=12.5,
                                        weight=ft.FontWeight.W_700,
                                        color=T.DESPESA,
                                    ),
                                    ft.IconButton(
                                        icon=ft.Icons.CLOSE_ROUNDED,
                                        icon_size=16,
                                        icon_color=T.TEXT_MUTED,
                                        on_click=lambda _, i=idx: _remover_nova_despesa(i),
                                    ),
                                ],
                            ),
                        ],
                    ),
                )
            )
        col_novas_despesas.controls = itens_ui

    def _adicionar_nova_despesa(_) -> None:
        val = _parse_float(tf_nova_desp_val.value)
        if val <= 0.005:
            mostrar_feedback(page, "Informe um valor maior que zero para a despesa.", "alerta")
            return
        desc = (tf_nova_desp_desc.value or "").strip() or f"Despesa {perfil_nome}"
        sub_id = dd_nova_desp_sub.value or None
        sub_nome = ""
        if sub_id:
            for s in subcats or []:
                if str(s.get("id")) == sub_id:
                    sub_nome = str(s.get("nome") or "")
                    break
        estado["novas_despesas"].append(
            {
                "valor": val,
                "descricao": desc,
                "subcategoria_id": sub_id,
                "subcategoria_nome": sub_nome,
                "forma_movimentacao": dd_nova_desp_forma.value or "Pix",
                "conta_id": dd_conta.value or None,
                "data": estado["data_iso"],
            }
        )
        tf_nova_desp_val.value = ""
        tf_nova_desp_desc.value = ""
        estado["confirmou_duplicidade"] = False
        cb_confirmar_dup.value = False
        _renderizar_novas_despesas()
        _reavaliar_duplicidade()
        _atualizar_preview()

    def _remover_nova_despesa(idx: int) -> None:
        if 0 <= idx < len(estado["novas_despesas"]):
            estado["novas_despesas"].pop(idx)
            _renderizar_novas_despesas()
            _reavaliar_duplicidade()
            _atualizar_preview()

    # --- Campos Extras + Modo Preguiça persistente ---
    def _renderizar_campos_extras() -> None:
        campos_ativos: list[ft.Control] = []
        if campos_cfg.get("km_rodados"):
            campos_ativos.append(tf_km)
        if campos_cfg.get("horas_trabalhadas"):
            campos_ativos.append(tf_horas)
        if campos_cfg.get("qtd_corridas"):
            campos_ativos.append(tf_corridas)
        if campos_cfg.get("consumo_kml"):
            campos_ativos.append(tf_litros)

        if not campos_ativos:
            box_campos_extras_ativos.content = ft.Text(
                "Modo Preguiça ativo: apenas valores financeiros. Ative KM, Horas ou Corridas acima quando quiser.",
                size=11.5,
                color=T.TEXT_MUTED,
                italic=True,
            )
            return

        linhas: list[ft.Control] = []
        for i in range(0, len(campos_ativos), 2):
            par = campos_ativos[i : i + 2]
            linhas.append(ft.Row(spacing=8, controls=par))
        box_campos_extras_ativos.content = ft.Column(spacing=8, controls=linhas)

    def _alternar_campo_extra(chave: str, novo_val: bool) -> None:
        campos_cfg[chave] = bool(novo_val)
        _renderizar_campos_extras()
        try:
            trabalho_svc.salvar_campos_extras_perfil(perfil_id, dict(campos_cfg))
        except Exception:
            pass
        try:
            page.update()
        except Exception:
            pass

    toggles_preguica: list[ft.Control] = []
    for ch, lbl in (
        ("km_rodados", "KM Rodados"),
        ("horas_trabalhadas", "Horas Trabalhadas"),
        ("qtd_corridas", "Qtd. Corridas / Serviços"),
        ("consumo_kml", "Combustível (Litros / KM/L)"),
    ):
        sw = ft.Switch(
            label=lbl,
            value=bool(campos_cfg.get(ch, False)),
            active_color=T.PRIMARY,
            on_change=lambda e, c=ch: _alternar_campo_extra(c, bool(e.control.value)),
        )
        toggles_preguica.append(sw)

    box_modo_preguica.content = ft.Container(
        padding=pad(h=12, v=8),
        border_radius=10,
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        content=ft.Column(
            spacing=2,
            tight=True,
            controls=[
                ft.Text(
                    "Desativar um campo apenas oculta da tela — seu histórico nunca é apagado.",
                    size=11,
                    color=T.TEXT_MUTED,
                ),
                *toggles_preguica,
            ],
        ),
    )

    # --- Ação Salvar Fechamento ---
    btn_salvar = botao_primario("Salvar Fechamento do Dia", icone=ft.Icons.CHECK_ROUNDED)

    def _salvar(_) -> None:
        if estado["salvando"]:
            return

        # Revalida duplicidade se houver novas despesas
        _reavaliar_duplicidade()
        if estado["alertas_duplicidade"] and not estado["confirmou_duplicidade"]:
            mostrar_feedback(
                page,
                "Confirme o alerta anti-duplicidade antes de salvar.",
                "alerta",
            )
            try:
                page.update()
            except Exception:
                pass
            return

        dt_trabalho = _parse_data_iso(tf_data.value, hoje_d)
        dt_repasse_iso = (
            _parse_data_iso(tf_data_repasse.value, date.fromisoformat(dt_trabalho) + timedelta(days=7))
            if estado["status"] == "Pendente"
            else dt_trabalho
        )
        conta_id = dd_conta.value or None

        # Monta receitas
        receitas_payload: list[dict] = []
        if estado["modo_bruto"] == "por_fonte" and inputs_por_fonte:
            for f in fontes_ativas:
                fid = str(f.get("id") or "")
                tf_f = inputs_por_fonte.get(fid)
                if tf_f is None:
                    continue
                val_f = _parse_float(tf_f.value)
                if val_f <= 0.005:
                    continue
                prazo_f = int(f.get("prazo_repasse_dias") or 0)
                dt_rep_f = (
                    calcular_data_repasse_prevista(dt_trabalho, prazo_f, dt_repasse_iso)
                    if estado["status"] == "Pendente"
                    else dt_trabalho
                )
                receitas_payload.append(
                    {
                        "valor": val_f,
                        "fonte_trabalho_id": fid,
                        "fonte_nome": str(f.get("nome") or ""),
                        "status": estado["status"],
                        "data_repasse_prevista": dt_rep_f,
                        "conta_id": f.get("conta_padrao_id") or conta_id,
                        "descricao": f"Ganhos {f.get('nome') or perfil_nome}",
                    }
                )
        else:
            val_tot = _parse_float(tf_bruto_total.value)
            if val_tot > 0.005:
                fid_u = dd_fonte_unica.value or None
                fnome_u = ""
                if fid_u:
                    for f in fontes_ativas:
                        if str(f.get("id")) == fid_u:
                            fnome_u = str(f.get("nome") or "")
                            break
                receitas_payload.append(
                    {
                        "valor": val_tot,
                        "fonte_trabalho_id": fid_u,
                        "fonte_nome": fnome_u,
                        "status": estado["status"],
                        "data_repasse_prevista": dt_repasse_iso,
                        "conta_id": conta_id,
                        "descricao": f"Ganhos {fnome_u or perfil_nome}",
                    }
                )

        metricas_extras = {
            "km_rodados": _parse_float(tf_km.value) if campos_cfg.get("km_rodados") and (tf_km.value or "").strip() else None,
            "horas_trabalhadas": _parse_float(tf_horas.value) if campos_cfg.get("horas_trabalhadas") and (tf_horas.value or "").strip() else None,
            "qtd_corridas": _parse_int(tf_corridas.value) if campos_cfg.get("qtd_corridas") and (tf_corridas.value or "").strip() else None,
            "combustivel_litros": _parse_float(tf_litros.value) if campos_cfg.get("consumo_kml") and (tf_litros.value or "").strip() else None,
        }
        obs = (tf_obs.value or "").strip() or None

        tem_alguma_metrica = any(v is not None and v > 0 for v in metricas_extras.values())
        if not receitas_payload and not estado["novas_despesas"] and not tem_alguma_metrica and not obs:
            mostrar_feedback(
                page,
                "Informe ao menos um ganho, despesa ou métrica operacional para salvar o fechamento.",
                "alerta",
            )
            return

        estado["salvando"] = True
        btn_salvar.disabled = True
        try:
            page.update()
        except Exception:
            pass

        try:
            res = trabalho_svc.registrar_fechamento_dia(
                perfil_trabalho_id=perfil_id,
                data_trabalho=dt_trabalho,
                receitas=receitas_payload,
                novas_despesas=list(estado["novas_despesas"]) or None,
                metricas_extras=metricas_extras,
                observacao=obs,
                ignorar_alerta_duplicidade=bool(estado["confirmou_duplicidade"]),
            )
            if isinstance(res, dict) and res.get("bloqueado_por_duplicidade"):
                estado["salvando"] = False
                btn_salvar.disabled = False
                _reavaliar_duplicidade()
                mostrar_feedback(
                    page,
                    "Possível duplicidade detectada. Confirme o alerta para salvar mesmo assim.",
                    "alerta",
                )
                page.update()
                return
            mostrar_feedback(page, f"Fechamento de {formatar_data_br(dt_trabalho)} salvo!", "sucesso")
            _fechar()
            if callable(on_salvo):
                on_salvo(res)
        except Exception as ex:
            estado["salvando"] = False
            btn_salvar.disabled = False
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar fechamento. Tente novamente."), "erro")
            try:
                page.update()
            except Exception:
                pass

    btn_salvar.on_click = _salvar

    # Inicializa renderizações
    _renderizar_modo_bruto()
    _renderizar_status()
    _renderizar_novas_despesas()
    _renderizar_campos_extras()
    _carregar_despesas_dia()

    corpo_form = ft.Column(
        spacing=12,
        scroll=ft.ScrollMode.AUTO,
        controls=[
            # Data + atalhos Ontem/Hoje
            ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                wrap=True,
                controls=[
                    tf_data,
                    botao_outline("Ontem", on_click=lambda _: _definir_data(hoje_d - timedelta(days=1))),
                    botao_outline("Hoje", on_click=lambda _: _definir_data(hoje_d)),
                ],
            ),
            ft.Divider(height=1, color=T.BORDER),
            # Ganhos Brutos
            ft.Text("1. Faturamento Bruto", size=13, weight=ft.FontWeight.W_700, color=T.TEXT_PRIMARY),
            row_toggle_modo,
            box_modo_bruto,
            row_status,
            tf_data_repasse,
            dd_conta,
            ft.Divider(height=1, color=T.BORDER),
            # Despesas do Dia (Auto-detecção + Adição rápida)
            ft.Text("2. Despesas Operacionais do Dia", size=13, weight=ft.FontWeight.W_700, color=T.TEXT_PRIMARY),
            box_despesas_detectadas,
            ft.Container(
                padding=pad(all_=10),
                border_radius=12,
                bgcolor=T.SURFACE_ALT,
                border=borda(1, T.BORDER),
                content=ft.Column(
                    spacing=8,
                    controls=[
                        ft.Text(
                            "+ Adicionar outra despesa de hoje (opcional)",
                            size=12,
                            weight=ft.FontWeight.W_600,
                            color=T.TEXT_MUTED,
                        ),
                        ft.Row(spacing=8, controls=[tf_nova_desp_val, tf_nova_desp_desc]),
                        ft.Row(spacing=8, controls=[dd_nova_desp_sub, dd_nova_desp_forma]),
                        botao_outline(
                            "Adicionar Despesa ao Fechamento",
                            icone=ft.Icons.ADD_ROUNDED,
                            on_click=_adicionar_nova_despesa,
                        ),
                    ],
                ),
            ),
            col_novas_despesas,
            box_duplicidade,
            ft.Divider(height=1, color=T.BORDER),
            # Campos Extras + Modo Preguiça
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text("3. Métricas Extras do Dia", size=13, weight=ft.FontWeight.W_700, color=T.TEXT_PRIMARY),
                    ft.TextButton(
                        content="⚡ Personalizar (Modo Preguiça)",
                        on_click=lambda _: (
                            setattr(box_modo_preguica, "visible", not box_modo_preguica.visible),
                            page.update(),
                        ),
                    ),
                ],
            ),
            box_modo_preguica,
            box_campos_extras_ativos,
            tf_obs,
            ft.Divider(height=1, color=T.BORDER),
            box_preview_lucro,
        ],
    )

    header = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Row(
                spacing=8,
                controls=[
                    ft.Text(str(perfil_trabalho.get("icone") or "💼"), size=20),
                    ft.Column(
                        spacing=1,
                        tight=True,
                        controls=[
                            ft.Text(
                                "Fechar Dia / Lançar",
                                size=16,
                                weight=ft.FontWeight.W_700,
                                color=T.TEXT_PRIMARY,
                            ),
                            ft.Text(perfil_nome, size=11.5, color=T.TEXT_MUTED),
                        ],
                    ),
                ],
            ),
            ft.IconButton(icon=ft.Icons.CLOSE_ROUNDED, icon_color=T.TEXT_MUTED, on_click=_fechar),
        ],
    )

    btn_cancelar = botao_outline("Cancelar", on_click=_fechar)

    if mobile:
        altura = int((page.height or 760) * 0.90)
        dlg = ft.BottomSheet(
            show_drag_handle=True,
            scrollable=True,
            dismissible=True,
            bgcolor=T.SURFACE,
            content=ft.Container(
                height=altura,
                padding=pad(h=16, v=10),
                bgcolor=T.SURFACE,
                content=ft.Column(
                    spacing=10,
                    expand=True,
                    controls=[
                        header,
                        ft.Divider(height=1, color=T.BORDER),
                        ft.Container(content=corpo_form, expand=True),
                        ft.Divider(height=1, color=T.BORDER),
                        ft.Row(
                            spacing=10,
                            controls=[btn_cancelar, ft.Container(content=btn_salvar, expand=True)],
                        ),
                    ],
                ),
            ),
        )
    else:
        altura = max(500, min(640, int((page.height or 800) * 0.80)))
        dlg = ft.AlertDialog(
            modal=False,
            bgcolor=T.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=16),
            inset_padding=pad(h=20, v=14),
            title_padding=pad(left=20, right=12, top=12, bottom=0),
            content_padding=pad(left=20, right=20, top=8, bottom=8),
            actions_padding=pad(left=20, right=20, top=6, bottom=14),
            actions_alignment=ft.MainAxisAlignment.END,
            title=ft.Column(spacing=6, tight=True, controls=[header, ft.Divider(height=1, color=T.BORDER)]),
            content=ft.Container(width=580, height=altura, content=corpo_form),
            actions=[btn_cancelar, btn_salvar],
        )

    dialog_ref[0] = dlg
    page.show_dialog(dlg)
