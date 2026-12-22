"""
=============================================================================
DemBase v3 — views/ondas_view.py (Flet 1.0.1)
Tela "Plano de Ondas" + Card Modular Compacto para Dashboard Desktop & Home Mobile.
Totalmente compatível com Dark Mode e Light Mode via `T.obter_tokens_tema(page)`.
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date
from typing import Any, Callable

import flet as ft

from core import nav_guard
from core import security
from core import theme as T
from core.constants import (
    MESES_NOMES,
    ROTA_ONDAS,
    criar_handler_moeda,
    formatar_data_curta_br,
    formatar_moeda,
    formatar_moeda_input,
    parse_moeda_seguro,
    session_get,
)
from core.periodo import obter_estado_periodo_atual
from core.responsive import is_mobile
from core.storage import obter_modo_privacidade
from core.theme import (
    GUTTER_LG,
    GUTTER_MD,
    GUTTER_SM,
    GUTTER_XS,
    RADIUS_FULL,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    borda,
    pad,
)
from services import supabase_client as db
from views.shell_view import criar_shell, is_mobile_contas_cartoes
from views.widgets.ondas_desktop import construir_plano_ondas_desktop
from views.widgets.ondas_mobile import construir_plano_ondas_mobile


def _eh_tema_escuro_ondas(page: ft.Page | None) -> bool:
    """Resolve Dark/Light Mode de forma segura para a sessão (e mocks com theme_mode)."""
    if page is not None:
        pref_sess = session_get(page, "preferencia_tema", None)
        if pref_sess == "light":
            return False
        if pref_sess == "dark":
            return True
        tm = getattr(page, "theme_mode", None)
        if tm == ft.ThemeMode.LIGHT or str(tm).strip().lower() == "light":
            return False
        if tm == ft.ThemeMode.DARK or str(tm).strip().lower() == "dark":
            return True
    return bool(T.obter_tokens_tema(page).get("IS_DARK", True))


def _obter_ondas_service():
    from services import ondas_service
    return ondas_service


# =============================================================================
# HELPERS VISUAIS ISOLADOS POR TEMA (DARK / LIGHT)
# =============================================================================
def _cores_status_onda(status: str, tk: dict[str, Any]) -> tuple[str, str, str]:
    """Retorna (bg_badge, fg_badge, cor_destaque) conforme o status da onda."""
    st = str(status or "").strip().lower()
    if st == "coberta":
        return (
            tk["PRIMARY_CONTAINER"],
            tk["ON_PRIMARY_CONTAINER"],
            tk["PRIMARY"],
        )
    if st == "deficit":
        return (
            tk["ERROR_CONTAINER"],
            tk["ON_ERROR_CONTAINER"],
            tk["DESPESA"],
        )
    return (
        tk["SECONDARY_CONTAINER"],
        tk["ON_SECONDARY_CONTAINER"],
        tk["WARNING"],
    )


def _mascarar(valor_fmt: str, oculto: bool) -> str:
    return "R$ •••••" if oculto else valor_fmt


def _invalidar_caches_pos_reserva() -> None:
    """Invalida caches em memória de dashboard e caixinhas após aporte/reserva."""
    for nome_fn in (
        "invalidar_cache_dashboard",
        "invalidar_cache_caixinhas",
        "invalidar_cache_calendario",
        "invalidar_cache_potes",
    ):
        fn = getattr(db, nome_fn, None)
        if callable(fn):
            try:
                fn()
            except Exception:
                pass


def _rotulo_status_item(item: dict[str, Any], tk: dict[str, Any]) -> tuple[str, str, str]:
    """Retorna (texto_pill, bg, fg) para um item da semana."""
    lbl_svc = str(item.get("status_label") or "").strip().lower()
    if lbl_svc in ("parcialmente coberto", "parcial"):
        return ("Parcialmente coberto", tk["SECONDARY_CONTAINER"], tk["ON_SECONDARY_CONTAINER"])
    if lbl_svc in ("já guardado no dembox", "ja guardado no dembox"):
        return ("Já guardado no DemBox", tk["PRIMARY_CONTAINER"], tk["ON_PRIMARY_CONTAINER"])
    if lbl_svc in ("pago", "paga", "quitado", "quitada"):
        return ("Pago", tk["PRIMARY_CONTAINER"], tk["ON_PRIMARY_CONTAINER"])

    st_cob = str(item.get("status_cobertura") or "").strip().lower()
    if bool(item.get("coberto_dembox")) or st_cob in ("coberto", "dembox", "coberto_dembox", "guardado"):
        return ("Já guardado no DemBox", tk["PRIMARY_CONTAINER"], tk["ON_PRIMARY_CONTAINER"])
    status_raw = st_cob or str(item.get("status") or item.get("status_item") or "").strip().lower()
    if status_raw in ("pago", "paga", "quitado", "quitada"):
        return ("Pago", tk["PRIMARY_CONTAINER"], tk["ON_PRIMARY_CONTAINER"])
    if status_raw in ("parcial", "parcialmente_coberto", "parcialmente coberto"):
        return ("Parcialmente coberto", tk["SECONDARY_CONTAINER"], tk["ON_SECONDARY_CONTAINER"])
    val_cob = float(item.get("valor_coberto", 0.0) or 0.0)
    val_falt = float(item.get("valor_faltando", 0.0) or 0.0)
    if val_cob > 0.005 and val_falt > 0.005:
        return ("Parcialmente coberto", tk["SECONDARY_CONTAINER"], tk["ON_SECONDARY_CONTAINER"])
    return ("Pendente", tk["SECONDARY_CONTAINER"], tk["ON_SECONDARY_CONTAINER"])


_ROTULOS_STATUS_REDUNDANTES = frozenset({
    "pago", "paga", "pendente", "coberto", "quitado", "quitada",
    "já guardado no dembox", "ja guardado no dembox",
    "parcialmente coberto", "parcial", "guardado",
})


def _texto_secundario_item(
    item: dict[str, Any],
    st_txt: str,
    sub_svc: str,
    dt_it: str,
    cat_it: str,
    alocado_manual: bool,
) -> str:
    """
    Texto secundário do item: SOMENTE informação nova (nunca repete o badge de status).
    Ex.: `Vence em 19/12`, `Guardado na Sem. 1`, `Ponte da Virada`.
    """
    vistos: set[str] = {st_txt.strip().lower()}
    partes: list[str] = []

    def _add(txt: str) -> None:
        for seg in str(txt or "").split("·"):
            t = seg.strip()
            chave = t.lower()
            if not t or chave in vistos or chave in _ROTULOS_STATUS_REDUNDANTES:
                continue
            vistos.add(chave)
            partes.append(t)

    if sub_svc:
        _add(sub_svc)
    if not partes and dt_it and st_txt in ("Pendente", "Parcialmente coberto"):
        _add(f"Vence em {dt_it}")
    _add(cat_it)
    if bool(item.get("ponte_virada")):
        _add("Ponte da Virada")
    if alocado_manual:
        _add("Manual")
    return " · ".join(partes)


# =============================================================================
# CARD MODULAR COMPACTO (HOME MOBILE + DASHBOARD DESKTOP)
# =============================================================================
def construir_card_plano_ondas(
    ctx: dict[str, Any],
    tokens: dict[str, Any],
    desktop: bool = False,
) -> ft.Container:
    """
    Card modular compacto de Plano de Ondas para:
    - Home Mobile (`DASHBOARD_WIDGET_REGISTRY["plano_ondas"]`)
    - Dashboard Desktop (`CATALOGO_SECOES_DASHBOARD["plano_ondas"]`)
    """
    tk = tokens
    oculto = bool(ctx.get("privacidade_oculta", False))
    carregando = bool(ctx.get("carregando", False))
    plano = ctx.get("plano_ondas") if isinstance(ctx.get("plano_ondas"), dict) else {}
    on_abrir: Callable | None = ctx.get("on_abrir_ondas")

    def _ir_ondas(_=None):
        if callable(on_abrir):
            on_abrir(_)

    tem_receitas = bool(plano.get("tem_receitas", False))
    ondas = list(plano.get("ondas") or [])
    resumo = plano.get("resumo") if isinstance(plano.get("resumo"), dict) else {}
    texto_veredito = str(resumo.get("texto_veredito_home") or "").strip()

    # Cabeçalho compacto com link "Abrir ondas ›"
    link_abrir = ft.Container(
        padding=pad(h=8, v=4),
        border_radius=RADIUS_FULL,
        ink=True,
        on_click=_ir_ondas,
        content=ft.Row(
            spacing=2,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    "Abrir ondas ›",
                    size=12,
                    weight=ft.FontWeight.W_600,
                    color=tk["PRIMARY"],
                ),
            ],
        ),
    )

    cabecalho = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=28,
                        height=28,
                        border_radius=RADIUS_SM,
                        bgcolor=tk["PRIMARY_CONTAINER"],
                        alignment=ft.Alignment(0, 0),
                        content=ft.Icon(
                            ft.Icons.WAVES_ROUNDED,
                            size=16,
                            color=tk["ON_PRIMARY_CONTAINER"],
                        ),
                    ),
                    ft.Text(
                        "Plano de Ondas",
                        size=14 if desktop else 13.5,
                        weight=ft.FontWeight.W_700,
                        color=tk["TEXT_PRIMARY"],
                    ),
                ],
            ),
            link_abrir,
        ],
    )

    corpo_controls: list[ft.Control] = [cabecalho]

    if carregando and not plano:
        corpo_controls.append(
            ft.Container(
                padding=pad(v=6),
                content=ft.Text(
                    "Calculando ondas do mês...",
                    size=12,
                    color=tk["TEXT_MUTED"],
                ),
            )
        )
    elif not tem_receitas or not ondas:
        corpo_controls.append(
            ft.Text(
                "Lance suas receitas previstas do mês para organizar suas contas por onda de entrada.",
                size=12,
                color=tk["TEXT_MUTED"],
            )
        )
    else:
        # Mini-pílulas das ondas do mês (ex: 05/12, 20/12, 30/12)
        pilulas: list[ft.Control] = []
        for idx, onda in enumerate(ondas[:6]):
            status_o = str(onda.get("status_onda") or "atencao")
            bg_st, fg_st, cor_dot = _cores_status_onda(status_o, tk)
            lbl_dt = str(onda.get("label_data") or f"Onda {idx + 1}")
            eh_atual = bool(onda.get("eh_onda_atual", False))
            deficit_o = float(onda.get("deficit_liquido", 0.0) or 0.0)
            sobra_o = float(onda.get("sobra_projetada", 0.0) or 0.0)

            sub_pill = (
                f"-{_mascarar(formatar_moeda(deficit_o), oculto)}"
                if deficit_o > 0.005
                else (
                    f"+{_mascarar(formatar_moeda(sobra_o), oculto)}"
                    if sobra_o > 0.005
                    else "OK"
                )
            )

            pilulas.append(
                ft.Container(
                    padding=pad(h=10, v=6),
                    border_radius=RADIUS_MD,
                    bgcolor=bg_st,
                    border=borda(
                        1.4 if eh_atual else 1,
                        cor_dot if eh_atual else T.cor_com_opacidade(cor_dot, 0.35),
                    ),
                    ink=True,
                    on_click=_ir_ondas,
                    content=ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=7,
                                height=7,
                                border_radius=RADIUS_FULL,
                                bgcolor=cor_dot,
                            ),
                            ft.Text(
                                lbl_dt,
                                size=12,
                                weight=ft.FontWeight.W_700,
                                color=fg_st,
                            ),
                            ft.Text(
                                sub_pill,
                                size=11,
                                weight=ft.FontWeight.W_600,
                                color=fg_st,
                            ),
                        ],
                    ),
                )
            )

        corpo_controls.append(
            ft.Row(
                spacing=8,
                run_spacing=8,
                wrap=True,
                controls=pilulas,
            )
        )

        if texto_veredito:
            texto_exib = (
                "Veredito oculto no modo privacidade."
                if oculto
                else texto_veredito
            )
            corpo_controls.append(
                ft.Text(
                    texto_exib,
                    size=12.5,
                    weight=ft.FontWeight.W_500,
                    color=tk["TEXT_SECONDARY"],
                    max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                )
            )

    return ft.Container(
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        padding=pad(h=16 if desktop else 14, v=14 if desktop else 12),
        on_click=_ir_ondas if not desktop else None,
        ink=not desktop,
        content=ft.Column(
            spacing=10,
            controls=corpo_controls,
        ),
    )


# =============================================================================
# VIEW PRINCIPAL: /ondas ("Plano de Ondas")
# =============================================================================
def criar_view_ondas(page: ft.Page, match: Any = None) -> ft.View:
    """
    Constrói a tela completa do Plano de Ondas (/ondas), sincronizada com
    o período global do Shell e com suporte total a Dark/Light Mode.
    """
    mobile = is_mobile(page)
    eh_desktop = not is_mobile_contas_cartoes(page)
    is_dark_inicial = _eh_tema_escuro_ondas(page)
    tk = T.obter_tokens_tema(page)
    if bool(tk.get("IS_DARK", True)) != is_dark_inicial:
        tk = T.obter_tokens_tema("dark" if is_dark_inicial else "light")

    est_p = obter_estado_periodo_atual(page)
    mes_sel = [int(est_p.get("mes") or date.today().month)]
    ano_sel = [int(est_p.get("ano") or date.today().year)]

    # Estado reativo em memória (escopo desta instância da view)
    estado: dict[str, Any] = {
        "plano": {},
        "contas": [],
        "expandidas": set(),
        "carregando": True,
    }

    spinner = ft.ProgressRing(
        width=18,
        height=18,
        stroke_width=2.2,
        color=tk["PRIMARY"],
        visible=True,
    )

    txt_periodo_sub = ft.Text(
        f"{MESES_NOMES[mes_sel[0] - 1]} de {ano_sel[0]}",
        size=12.5,
        color=tk["TEXT_MUTED"],
    )

    # Controles do bloco Ponte da Virada
    sw_ponte = ft.Switch(
        value=False,
        active_color=tk["PRIMARY"],
        scale=0.85,
        tooltip="Antecipa contas dos primeiros dias do mês seguinte para a última onda deste mês.",
    )
    row_dias_ponte = ft.Row(spacing=4, tight=True, visible=False, wrap=True)
    container_corpo = ft.Column(spacing=14 if mobile else 16, controls=[])

    def _safe_update(*controles: ft.Control) -> None:
        for c in controles:
            try:
                c.update()
            except Exception:
                pass
        try:
            page.update()
        except Exception:
            pass

    # ── Persistência da Ponte da Virada ───────────────────────────────────────
    def _salvar_ponte_async(ativa: bool, dias: int):
        tok = nav_guard.capturar(page)

        async def _run():
            try:
                _ondas_svc = _obter_ondas_service()
                await asyncio.to_thread(
                    _ondas_svc.salvar_config_ponte_virada,
                    db,
                    ano_sel[0],
                    mes_sel[0],
                    ativa,
                    dias,
                    page,
                )
                if not nav_guard.vigente(page, tok):
                    return
                _invalidar_caches_pos_reserva()
                try:
                    from services.dashboard_service import invalidate_dashboard_cache
                    invalidate_dashboard_cache(page)
                except Exception:
                    pass
                await _carregar_async()
            except Exception as ex:
                if not nav_guard.vigente(page, tok):
                    return
                T.mostrar_feedback(page, security.mensagem_erro_amigavel(ex), "erro")

        page.run_task(_run)

    def _on_toggle_ponte(e: ft.ControlEvent):
        ativa = bool(e.control.value)
        dias_atuais = int((estado["plano"] or {}).get("ponte_virada_dias") or 3)
        _atualizar_controles_ponte(ativa, dias_atuais)
        _safe_update(row_dias_ponte)
        _salvar_ponte_async(ativa, dias_atuais)

    sw_ponte.on_change = _on_toggle_ponte

    def _atualizar_controles_ponte(ativa: bool, dias_sel: int) -> None:
        sw_ponte.value = bool(ativa)
        row_dias_ponte.visible = bool(ativa)
        chips: list[ft.Control] = [
            ft.Text("Janela:", size=11.5, color=tk["TEXT_MUTED"], weight=ft.FontWeight.W_500),
        ]
        for d in range(1, 6):
            selecionado = (d == int(dias_sel or 3))
            chips.append(
                ft.Container(
                    padding=pad(h=9, v=4),
                    border_radius=RADIUS_FULL,
                    bgcolor=tk["PRIMARY"] if selecionado else tk["SURFACE_ALT"],
                    border=borda(1, tk["PRIMARY"] if selecionado else tk["BORDER"]),
                    ink=True,
                    on_click=lambda _, _d=d: _salvar_ponte_async(True, _d),
                    content=ft.Text(
                        f"{d}d",
                        size=11.5,
                        weight=ft.FontWeight.W_700 if selecionado else ft.FontWeight.W_500,
                        color=tk["ON_PRIMARY"] if selecionado else tk["TEXT_PRIMARY"],
                    ),
                )
            )
        row_dias_ponte.controls = chips

    # ── Ação: Mover item para outra onda ──────────────────────────────────────
    def _mover_item_onda(item_chave: str, nova_onda_id: str | None):
        if not item_chave:
            return
        tok = nav_guard.capturar(page)

        async def _run():
            try:
                _ondas_svc = _obter_ondas_service()
                await asyncio.to_thread(
                    _ondas_svc.salvar_alocacao_manual_onda,
                    db,
                    ano_sel[0],
                    mes_sel[0],
                    item_chave,
                    nova_onda_id,
                    page,
                )
                if not nav_guard.vigente(page, tok):
                    return
                _invalidar_caches_pos_reserva()
                try:
                    from services.dashboard_service import invalidate_dashboard_cache
                    invalidate_dashboard_cache(page)
                except Exception:
                    pass
                msg = (
                    "Item restaurado para a onda padrão."
                    if not nova_onda_id
                    else "Item movido para a nova onda."
                )
                T.mostrar_feedback(page, msg, "sucesso")
                await _carregar_async()
            except Exception as ex:
                if not nav_guard.vigente(page, tok):
                    return
                T.mostrar_feedback(page, security.mensagem_erro_amigavel(ex), "erro")

        page.run_task(_run)

    # ── Modal: Reservar déficit em DemBox (Opção A direta / Opção B Ponte) ───
    def _abrir_modal_reservar_dembox(onda: dict[str, Any]):
        deficit = round(float(onda.get("deficit_liquido", onda.get("falta_cobrir", 0.0)) or 0.0), 2)
        if deficit <= 0.005:
            return

        onda_id = str(onda.get("onda_id") or "")
        label_data = str(onda.get("label_data") or "")
        candidatos = [
            c for c in (onda.get("candidatos_abastecimento_direto") or [])
            if isinstance(c, dict) and c.get("caixinha_id")
        ]
        contas = list(estado.get("contas") or [])

        modo_sel = ["direto" if candidatos else "ponte"]
        cand_sel = [str(candidatos[0]["caixinha_id"]) if candidatos else ""]
        conta_padrao = str(contas[0]["id"]) if contas and contas[0].get("id") else ""

        tf_valor = ft.TextField(
            label="Valor a reservar (R$)",
            value=formatar_moeda_input(deficit),
            keyboard_type=ft.KeyboardType.NUMBER,
            prefix=ft.Text("R$ ", color=tk["TEXT_MUTED"], size=13),
            border_color=tk["BORDER"],
            focused_border_color=tk["PRIMARY"],
            bgcolor=tk["SURFACE_ALT"],
            color=tk["TEXT_PRIMARY"],
            border_radius=RADIUS_MD,
            on_change=criar_handler_moeda(),
        )

        opcoes_contas = [
            ft.DropdownOption(
                key=str(c.get("id") or ""),
                text=str(c.get("nome") or "Conta"),
            )
            for c in contas
            if c.get("id")
        ]
        dd_conta = ft.Dropdown(
            label="Conta bancária de origem",
            value=conta_padrao or None,
            options=opcoes_contas,
            border_color=tk["BORDER"],
            focused_border_color=tk["PRIMARY"],
            bgcolor=tk["SURFACE_ALT"],
            color=tk["TEXT_PRIMARY"],
            border_radius=RADIUS_MD,
        )

        dd_candidato = ft.Dropdown(
            label="DemBox / Fatura da onda",
            value=cand_sel[0] or None,
            options=[
                ft.DropdownOption(
                    key=str(c["caixinha_id"]),
                    text=(
                        f"{c.get('titulo') or c.get('nome') or 'DemBox'}"
                        + (
                            f" (falta {formatar_moeda(float(c.get('valor_faltando') or c.get('valor_faltante') or c.get('valor') or 0))})"
                            if float(c.get("valor_faltando") or c.get("valor_faltante") or c.get("valor") or 0) > 0.005
                            else ""
                        )
                    ),
                )
                for c in candidatos
            ],
            border_color=tk["BORDER"],
            focused_border_color=tk["PRIMARY"],
            bgcolor=tk["SURFACE_ALT"],
            color=tk["TEXT_PRIMARY"],
            border_radius=RADIUS_MD,
            visible=bool(candidatos and modo_sel[0] == "direto"),
        )

        box_info_ponte = ft.Container(
            visible=(modo_sel[0] == "ponte"),
            padding=pad(h=12, v=10),
            border_radius=RADIUS_MD,
            bgcolor=tk["PRIMARY_CONTAINER"],
            border=borda(1, T.cor_com_opacidade(tk["PRIMARY"], 0.35)),
            content=ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.SAVINGS_ROUNDED, size=18, color=tk["ON_PRIMARY_CONTAINER"]),
                    ft.Text(
                        f"Cria ou abastece o DemBox \"Ponte · Onda {label_data}\" para blindar essa onda.",
                        size=12,
                        color=tk["ON_PRIMARY_CONTAINER"],
                        expand=True,
                    ),
                ],
            ),
        )

        row_opcoes_modo = ft.Row(spacing=8)

        def _atualizar_botoes_modo():
            botoes: list[ft.Control] = []
            if candidatos:
                ativo_a = (modo_sel[0] == "direto")
                botoes.append(
                    ft.Container(
                        expand=True,
                        padding=pad(h=10, v=10),
                        border_radius=RADIUS_MD,
                        bgcolor=tk["PRIMARY_CONTAINER"] if ativo_a else tk["SURFACE_ALT"],
                        border=borda(1.5 if ativo_a else 1, tk["PRIMARY"] if ativo_a else tk["BORDER"]),
                        ink=True,
                        on_click=lambda _: _trocar_modo("direto"),
                        content=ft.Column(
                            spacing=2,
                            controls=[
                                ft.Text(
                                    "Opção A · Direto",
                                    size=12,
                                    weight=ft.FontWeight.W_700,
                                    color=tk["ON_PRIMARY_CONTAINER"] if ativo_a else tk["TEXT_PRIMARY"],
                                ),
                                ft.Text(
                                    "Abastecer DemBox/Fatura da onda",
                                    size=10.5,
                                    color=tk["ON_PRIMARY_CONTAINER"] if ativo_a else tk["TEXT_MUTED"],
                                ),
                            ],
                        ),
                    )
                )
            ativo_b = (modo_sel[0] == "ponte")
            botoes.append(
                ft.Container(
                    expand=True,
                    padding=pad(h=10, v=10),
                    border_radius=RADIUS_MD,
                    bgcolor=tk["PRIMARY_CONTAINER"] if ativo_b else tk["SURFACE_ALT"],
                    border=borda(1.5 if ativo_b else 1, tk["PRIMARY"] if ativo_b else tk["BORDER"]),
                    ink=True,
                    on_click=lambda _: _trocar_modo("ponte"),
                    content=ft.Column(
                        spacing=2,
                        controls=[
                            ft.Text(
                                "Opção B · DemBox Ponte" if candidatos else "DemBox Ponte de Onda",
                                size=12,
                                weight=ft.FontWeight.W_700,
                                color=tk["ON_PRIMARY_CONTAINER"] if ativo_b else tk["TEXT_PRIMARY"],
                            ),
                            ft.Text(
                                f"Ponte · Onda {label_data}",
                                size=10.5,
                                color=tk["ON_PRIMARY_CONTAINER"] if ativo_b else tk["TEXT_MUTED"],
                            ),
                        ],
                    ),
                )
            )
            row_opcoes_modo.controls = botoes

        def _trocar_modo(novo: str):
            modo_sel[0] = novo
            dd_candidato.visible = (novo == "direto" and bool(candidatos))
            box_info_ponte.visible = (novo == "ponte")
            _atualizar_botoes_modo()
            _safe_update(row_opcoes_modo, dd_candidato, box_info_ponte)

        _atualizar_botoes_modo()

        btn_confirmar_ref: list[ft.FilledButton] = []

        def _fechar(_=None):
            T.fechar_dialogo(page, dlg)

        def _confirmar(_=None):
            valor_num = parse_moeda_seguro(tf_valor.value)
            if valor_num <= 0.005:
                T.mostrar_feedback(page, "Informe um valor maior que zero.", "aviso")
                return
            conta_escolhida = dd_conta.value or None
            if btn_confirmar_ref:
                btn_confirmar_ref[0].disabled = True
                _safe_update(btn_confirmar_ref[0])

            tok = nav_guard.capturar(page)

            async def _executar():
                try:
                    _ondas_svc = _obter_ondas_service()
                    if modo_sel[0] == "direto" and dd_candidato.value:
                        await asyncio.to_thread(
                            _ondas_svc.abastecer_dembox_direto,
                            db,
                            str(dd_candidato.value),
                            valor_num,
                            conta_escolhida,
                            date.today().isoformat(),
                        )
                    else:
                        await asyncio.to_thread(
                            _ondas_svc.reservar_em_dembox_ponte,
                            db,
                            ano_sel[0],
                            mes_sel[0],
                            onda_id,
                            label_data,
                            valor_num,
                            conta_escolhida,
                            date.today().isoformat(),
                        )
                    if not nav_guard.vigente(page, tok):
                        return
                    T.fechar_dialogo(page, dlg)
                    _invalidar_caches_pos_reserva()
                    try:
                        from services.dashboard_service import invalidate_dashboard_cache
                        invalidate_dashboard_cache(page)
                    except Exception:
                        pass
                    T.mostrar_feedback(
                        page,
                        f"Reserva de {formatar_moeda(valor_num)} registrada com sucesso!",
                        "sucesso",
                    )
                    await _carregar_async()
                except Exception as ex:
                    if not nav_guard.vigente(page, tok):
                        return
                    if btn_confirmar_ref:
                        btn_confirmar_ref[0].disabled = False
                        _safe_update(btn_confirmar_ref[0])
                    T.mostrar_feedback(page, security.mensagem_erro_amigavel(ex), "erro")

            page.run_task(_executar)

        btn_confirmar = ft.FilledButton(
            content=ft.Text("Confirmar reserva", color="#FFFFFF", weight=ft.FontWeight.W_600),
            on_click=_confirmar,
            style=ft.ButtonStyle(
                bgcolor=tk["PRIMARY"],
                shape=ft.RoundedRectangleBorder(radius=RADIUS_MD),
                padding=pad(h=16, v=10),
            ),
        )
        btn_confirmar_ref.append(btn_confirmar)

        largura_dlg = min(440, max(290, int((getattr(page, "width", 420) or 420) - 44)))
        dlg = ft.AlertDialog(
            modal=True,
            bgcolor=tk["SURFACE"],
            shape=ft.RoundedRectangleBorder(radius=RADIUS_LG),
            title=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(
                        f"Reservar p/ Onda {label_data}",
                        size=16.5,
                        weight=ft.FontWeight.W_700,
                        color=tk["TEXT_PRIMARY"],
                    ),
                    ft.IconButton(
                        icon=ft.Icons.CLOSE_ROUNDED,
                        icon_size=18,
                        icon_color=tk["TEXT_MUTED"],
                        on_click=_fechar,
                    ),
                ],
            ),
            content=ft.Container(
                width=largura_dlg,
                content=ft.Column(
                    tight=True,
                    spacing=12,
                    scroll=ft.ScrollMode.AUTO,
                    controls=[
                        ft.Text(
                            f"Falta cobrir {formatar_moeda(deficit)} nesta onda. Escolha como reservar:",
                            size=12.5,
                            color=tk["TEXT_MUTED"],
                        ),
                        row_opcoes_modo,
                        dd_candidato,
                        box_info_ponte,
                        tf_valor,
                        dd_conta if opcoes_contas else ft.Text(
                            "Nenhuma conta cadastrada; será usada a conta padrão.",
                            size=11.5,
                            color=tk["TEXT_MUTED"],
                        ),
                    ],
                ),
            ),
            actions=[
                ft.TextButton(
                    content=ft.Text("Cancelar", color=tk["TEXT_MUTED"]),
                    on_click=_fechar,
                ),
                btn_confirmar,
            ],
        )
        T.abrir_dialogo(page, dlg)

    # ── Renderização do Bloco Superior (Salário Puro + Veredito de Hoje) ─────
    def _construir_bloco_resumo(resumo: dict[str, Any]) -> ft.ResponsiveRow:
        sal_puro = float(resumo.get("salario_puro_projetado", 0.0) or 0.0)
        tot_ent = float(resumo.get("total_entradas", 0.0) or 0.0)
        tot_comp = float(resumo.get("total_compromissos", 0.0) or 0.0)
        tot_cob = float(resumo.get("total_coberto", 0.0) or 0.0)
        tot_pend = float(resumo.get("total_pendente", 0.0) or 0.0)

        livre_hoje = float(resumo.get("sobra_real_hoje", 0.0) or 0.0)
        retido_hoje = float(resumo.get("retido_proximas_ondas_hoje", 0.0) or 0.0)
        detalhes_ret = list(resumo.get("detalhes_retencao_hoje") or [])
        sug_lib = float(resumo.get("sugestao_liberdade_hoje", 0.0) or 0.0)
        sug_praz = float(resumo.get("sugestao_prazeres_hoje", 0.0) or 0.0)
        perc_lib = int(round(float(resumo.get("perc_liberdade", 50.0) or 0.0)))
        perc_praz = int(round(float(resumo.get("perc_prazeres", 50.0) or 0.0)))
        todas_cobertas = bool(resumo.get("todas_futuras_cobertas", False))

        def _mini_metrica(label: str, valor: float, cor_v: str | None = None) -> ft.Container:
            return ft.Container(
                padding=pad(h=10, v=7),
                border_radius=RADIUS_SM,
                bgcolor=tk["SURFACE_ALT"],
                border=borda(1, tk["BORDER"]),
                content=ft.Column(
                    spacing=2,
                    controls=[
                        ft.Text(label, size=10.5, color=tk["TEXT_MUTED"]),
                        ft.Text(
                            formatar_moeda(valor),
                            size=12.5,
                            weight=ft.FontWeight.W_700,
                            color=cor_v or tk["TEXT_PRIMARY"],
                        ),
                    ],
                ),
            )

        card_salario = ft.Container(
            col={"xs": 12, "md": 5},
            bgcolor=tk["SURFACE"],
            border_radius=RADIUS_LG,
            border=borda(1, tk["BORDER"]),
            padding=pad(all_=16),
            content=ft.Column(
                spacing=10,
                controls=[
                    ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED, size=18, color=tk["PRIMARY"]),
                            ft.Text(
                                "Salário Puro Projetado do Mês",
                                size=13,
                                weight=ft.FontWeight.W_600,
                                color=tk["TEXT_MUTED"],
                            ),
                        ],
                    ),
                    ft.Text(
                        formatar_moeda(sal_puro),
                        size=26 if not mobile else 23,
                        weight=ft.FontWeight.BOLD,
                        color=tk["PRIMARY"] if sal_puro >= -0.005 else tk["DESPESA"],
                    ),
                    ft.Row(
                        spacing=8,
                        run_spacing=8,
                        wrap=True,
                        controls=[
                            _mini_metrica("Entradas", tot_ent, tk["RECEITA"]),
                            _mini_metrica("Compromissos", tot_comp, tk["TEXT_PRIMARY"]),
                            _mini_metrica("Já coberto/Alocado", tot_cob, tk["PRIMARY"]),
                            _mini_metrica("Pendente", tot_pend, tk["WARNING"] if tot_pend > 0.005 else tk["TEXT_MUTED"]),
                        ],
                    ),
                ],
            ),
        )

        # Detalhes de retenção de hoje (se houver)
        pills_ret: list[ft.Control] = []
        for det in detalhes_ret:
            if not isinstance(det, dict):
                continue
            lbl_d = str(det.get("label_data") or det.get("onda_destino_id") or "")
            val_d = float(det.get("valor", 0.0) or 0.0)
            if val_d > 0.005:
                pills_ret.append(
                    ft.Container(
                        padding=pad(h=8, v=3),
                        border_radius=RADIUS_FULL,
                        bgcolor=tk["SECONDARY_CONTAINER"],
                        content=ft.Text(
                            f"🔒 {formatar_moeda(val_d)} → Onda {lbl_d}",
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=tk["ON_SECONDARY_CONTAINER"],
                        ),
                    )
                )

        bloco_retencao = (
            ft.Container(
                padding=pad(h=10, v=8),
                border_radius=RADIUS_MD,
                bgcolor=tk["SECONDARY_CONTAINER"] if retido_hoje > 0.005 else tk["PRIMARY_CONTAINER"],
                content=ft.Column(
                    spacing=6,
                    controls=[
                        ft.Row(
                            spacing=6,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(
                                    ft.Icons.LOCK_CLOCK_ROUNDED if retido_hoje > 0.005 else ft.Icons.VERIFIED_ROUNDED,
                                    size=15,
                                    color=tk["ON_SECONDARY_CONTAINER"] if retido_hoje > 0.005 else tk["ON_PRIMARY_CONTAINER"],
                                ),
                                ft.Text(
                                    f"Retido p/ próximas ondas: {formatar_moeda(retido_hoje)}"
                                    if retido_hoje > 0.005
                                    else (
                                        "Todas as próximas ondas estão cobertas!"
                                        if todas_cobertas
                                        else "Sem retenção necessária hoje."
                                    ),
                                    size=12,
                                    weight=ft.FontWeight.W_600,
                                    color=tk["ON_SECONDARY_CONTAINER"] if retido_hoje > 0.005 else tk["ON_PRIMARY_CONTAINER"],
                                    expand=True,
                                ),
                            ],
                        ),
                        *(
                            [ft.Row(spacing=6, run_spacing=6, wrap=True, controls=pills_ret)]
                            if pills_ret
                            else []
                        ),
                    ],
                ),
            )
        )

        # Guia "O que fazer com a sobra de hoje"
        guia_sobra = ft.Container(
            padding=pad(h=12, v=10),
            border_radius=RADIUS_MD,
            bgcolor=tk["SURFACE_ALT"],
            border=borda(1, tk["BORDER"]),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Text(
                        "O que fazer com a sobra de hoje",
                        size=11.5,
                        weight=ft.FontWeight.W_600,
                        color=tk["TEXT_MUTED"],
                    ),
                    ft.ResponsiveRow(
                        columns=12,
                        spacing=10,
                        run_spacing=8,
                        controls=[
                            ft.Container(
                                col={"xs": 12, "sm": 6},
                                padding=pad(h=10, v=8),
                                border_radius=RADIUS_SM,
                                bgcolor=tk["PRIMARY_CONTAINER"],
                                content=ft.Column(
                                    spacing=2,
                                    controls=[
                                        ft.Text(
                                            f"Sugestão Liberdade ({perc_lib}%)",
                                            size=11,
                                            weight=ft.FontWeight.W_600,
                                            color=tk["ON_PRIMARY_CONTAINER"],
                                        ),
                                        ft.Text(
                                            formatar_moeda(sug_lib),
                                            size=15,
                                            weight=ft.FontWeight.BOLD,
                                            color=tk["ON_PRIMARY_CONTAINER"],
                                        ),
                                    ],
                                ),
                            ),
                            ft.Container(
                                col={"xs": 12, "sm": 6},
                                padding=pad(h=10, v=8),
                                border_radius=RADIUS_SM,
                                bgcolor=tk["SURFACE"],
                                border=borda(1, tk["BORDER"]),
                                content=ft.Column(
                                    spacing=2,
                                    controls=[
                                        ft.Text(
                                            f"Prazeres sem culpa ({perc_praz}%)",
                                            size=11,
                                            weight=ft.FontWeight.W_600,
                                            color=tk["TEXT_MUTED"],
                                        ),
                                        ft.Text(
                                            formatar_moeda(sug_praz),
                                            size=15,
                                            weight=ft.FontWeight.BOLD,
                                            color=tk["TEXT_PRIMARY"],
                                        ),
                                    ],
                                ),
                            ),
                        ],
                    ),
                ],
            ),
        )

        card_veredito = ft.Container(
            col={"xs": 12, "md": 7},
            bgcolor=tk["SURFACE"],
            border_radius=RADIUS_LG,
            border=borda(1.2, T.cor_com_opacidade(tk["PRIMARY"], 0.35)),
            padding=pad(all_=16),
            content=ft.Column(
                spacing=10,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Row(
                                spacing=8,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Icon(ft.Icons.SHIELD_ROUNDED, size=18, color=tk["PRIMARY"]),
                                    ft.Text(
                                        "Veredito de Hoje",
                                        size=13,
                                        weight=ft.FontWeight.W_600,
                                        color=tk["TEXT_MUTED"],
                                    ),
                                ],
                            ),
                            ft.Text(
                                f"Livre hoje: {formatar_moeda(livre_hoje)}",
                                size=15 if mobile else 17,
                                weight=ft.FontWeight.BOLD,
                                color=tk["PRIMARY"] if livre_hoje > 0.005 else tk["WARNING"],
                            ),
                        ],
                    ),
                    bloco_retencao,
                    guia_sobra,
                ],
            ),
        )

        return ft.ResponsiveRow(
            spacing=12,
            run_spacing=12,
            controls=[card_salario, card_veredito],
        )

    # ── Renderização de cada Card de Onda ─────────────────────────────────────
    def _construir_card_onda(onda: dict[str, Any], todas_ondas: list[dict[str, Any]]) -> ft.Container:
        onda_id = str(onda.get("onda_id") or "")
        ordem = int(onda.get("ordem") or 1)
        label_data = str(onda.get("label_data") or "")
        titulo = str(onda.get("titulo") or f"Semana {ordem}")
        status_ent = str(onda.get("status_entrada") or "").strip().lower()
        eh_atual = bool(onda.get("eh_onda_atual", False))
        status_o = str(onda.get("status_onda") or "atencao")
        badge_txt = str(onda.get("badge_texto") or ("Coberta / No azul" if status_o == "coberta" else "Atenção"))

        entrada = float(onda.get("entrada_total", 0.0) or 0.0)
        coberto = float(onda.get("total_coberto_dembox_ou_pago", 0.0) or 0.0)
        saldo_ant = float(onda.get("saldo_anterior", 0.0) or 0.0)
        _sf_raw = onda.get("saldo_final", onda.get("saldo_fim", onda.get("sobra_projetada", 0.0)))
        saldo_final = float(_sf_raw or 0.0)
        ponte_cob = float(onda.get("cobertura_dembox_ponte", 0.0) or 0.0)
        pendente = float(onda.get("total_pendente", 0.0) or 0.0)
        deficit = float(onda.get("deficit_liquido", 0.0) or 0.0)
        retido = float(onda.get("retido_para_proximas_ondas", 0.0) or 0.0)
        det_ret = list(onda.get("detalhes_retencao") or [])
        sobra_proj = float(onda.get("sobra_projetada", 0.0) or 0.0)

        itens = list(onda.get("itens") or [])
        if not itens:
            itens = list(onda.get("itens_pendentes") or []) + list(onda.get("itens_cobertos") or [])

        bg_b, fg_b, cor_st = _cores_status_onda(status_o, tk)

        # Tag de estado da entrada (somente quando há entradas na semana)
        tags_titulo: list[ft.Control] = [
            ft.Text(
                titulo,
                size=14.5 if mobile else 15.5,
                weight=ft.FontWeight.W_700,
                color=tk["TEXT_PRIMARY"],
            ),
        ]
        if entrada > 0.005:
            tag_entrada = (
                "Recebida"
                if status_ent in ("recebida", "pago", "recebido")
                else ("Parcial" if status_ent == "parcial" else "Prevista")
            )
            tags_titulo.append(
                ft.Container(
                    padding=pad(h=8, v=2),
                    border_radius=RADIUS_FULL,
                    bgcolor=tk["SURFACE_ALT"],
                    border=borda(1, tk["BORDER"]),
                    content=ft.Text(tag_entrada, size=10.5, weight=ft.FontWeight.W_600, color=tk["TEXT_MUTED"]),
                )
            )
        if eh_atual:
            tags_titulo.append(
                ft.Container(
                    padding=pad(h=8, v=2),
                    border_radius=RADIUS_FULL,
                    bgcolor=tk["PRIMARY_CONTAINER"],
                    content=ft.Text(
                        "Semana atual",
                        size=10.5,
                        weight=ft.FontWeight.W_700,
                        color=tk["ON_PRIMARY_CONTAINER"],
                    ),
                )
            )

        badge_status = ft.Container(
            padding=pad(h=10, v=4),
            border_radius=RADIUS_FULL,
            bgcolor=bg_b,
            border=borda(1, T.cor_com_opacidade(cor_st, 0.35)),
            content=ft.Text(
                badge_txt,
                size=11.5,
                weight=ft.FontWeight.W_700,
                color=fg_b,
            ),
        )

        def _celula_metrica(lbl: str, val: float, cor_v: str | None = None, sub: str | None = None) -> ft.Container:
            cols_c: list[ft.Control] = [
                ft.Text(lbl, size=10.5, color=tk["TEXT_MUTED"]),
                ft.Text(
                    formatar_moeda(val),
                    size=13,
                    weight=ft.FontWeight.W_700,
                    color=cor_v or tk["TEXT_PRIMARY"],
                ),
            ]
            if sub:
                cols_c.append(ft.Text(sub, size=10, color=tk["TEXT_MUTED"]))
            return ft.Container(
                padding=pad(h=10, v=7),
                border_radius=RADIUS_SM,
                bgcolor=tk["SURFACE_ALT"],
                border=borda(1, tk["BORDER"]),
                content=ft.Column(spacing=1, controls=cols_c),
            )

        metricas: list[ft.Control] = [
            _celula_metrica("Saldo anterior", saldo_ant, tk["TEXT_PRIMARY"] if saldo_ant >= -0.005 else tk["DESPESA"]),
            _celula_metrica("Entradas", entrada, tk["RECEITA"]),
            _celula_metrica(
                "Já coberto/Alocado",
                coberto,
                tk["PRIMARY"],
                sub=f"Inclui {formatar_moeda(ponte_cob)} Ponte" if ponte_cob > 0.005 else None,
            ),
            _celula_metrica(
                "Pendente",
                pendente,
                tk["WARNING"] if pendente > 0.005 else tk["TEXT_MUTED"],
                sub=f"Falta cobrir {formatar_moeda(deficit)}" if deficit > 0.005 else None,
            ),
        ]
        if retido > 0.005:
            alvos = ", ".join(
                str(d.get("label_data") or "")
                for d in det_ret
                if isinstance(d, dict) and d.get("label_data")
            )
            metricas.append(
                _celula_metrica(
                    "Retido p/ próximas",
                    retido,
                    tk["WARNING"],
                    sub=f"p/ {alvos}" if alvos else None,
                )
            )
        metricas.append(
            _celula_metrica(
                "Saldo final da semana",
                saldo_final,
                tk["PRIMARY"] if saldo_final >= -0.005 else tk["DESPESA"],
            )
        )

        # Lista expansível de itens da onda
        esta_aberta = onda_id in estado["expandidas"]
        col_itens = ft.Column(spacing=6, visible=esta_aberta)

        def _construir_linhas_itens() -> list[ft.Control]:
            if not itens:
                return [
                    ft.Text(
                        "Nenhum compromisso alocado nesta semana.",
                        size=12,
                        color=tk["TEXT_MUTED"],
                    )
                ]
            linhas: list[ft.Control] = []
            for it in itens:
                if not isinstance(it, dict):
                    continue
                item_chave = str(it.get("item_chave") or it.get("chave") or it.get("id") or "")
                desc = str(it.get("titulo") or it.get("descricao") or it.get("nome") or "Compromisso")
                val_raw = (
                    it.get("valor_total")
                    if it.get("valor_total") is not None
                    else (it.get("valor") if it.get("valor") is not None else it.get("valor_faltando"))
                )
                val_it = float(val_raw or 0.0)
                dt_it = formatar_data_curta_br(it.get("data") or it.get("data_vencimento"))
                sub_svc = str(it.get("subtitulo") or "").strip()
                cat_it = str(it.get("categoria") or "").strip()
                alocado_manual = bool(it.get("alocado_manualmente", it.get("alocacao_manual", False)))

                st_txt, st_bg, st_fg = _rotulo_status_item(it, tk)

                sub_txt = _texto_secundario_item(it, st_txt, sub_svc, dt_it, cat_it, alocado_manual)
                eh_pendente_it = st_txt in ("Pendente", "Parcialmente coberto")

                # Menu rápido "Mover p/ outra onda"
                menu_items: list[ft.PopupMenuItem] = []
                for outra in todas_ondas:
                    oid_dest = str(outra.get("onda_id") or "")
                    if not oid_dest or oid_dest == onda_id:
                        continue
                    lbl_dest = str(outra.get("titulo") or f"Semana {outra.get('label_data') or oid_dest}")
                    menu_items.append(
                        ft.PopupMenuItem(
                            content=ft.Text(f"Mover para {lbl_dest}", size=12.5, color=tk["TEXT_PRIMARY"]),
                            on_click=lambda _, _k=item_chave, _o=oid_dest: _mover_item_onda(_k, _o),
                        )
                    )
                if alocado_manual or menu_items:
                    menu_items.append(
                        ft.PopupMenuItem(
                            content=ft.Text("Restaurar semana padrão", size=12.5, color=tk["PRIMARY"]),
                            on_click=lambda _, _k=item_chave: _mover_item_onda(_k, None),
                        )
                    )

                btn_mover = (
                    ft.PopupMenuButton(
                        content=ft.Container(
                            width=30,
                            height=30,
                            border_radius=RADIUS_FULL,
                            bgcolor=tk["SURFACE"],
                            border=borda(1, tk["BORDER"]),
                            alignment=ft.Alignment(0, 0),
                            content=ft.Text("⇄", size=15, weight=ft.FontWeight.W_700, color=tk["PRIMARY"]),
                        ),
                        tooltip="Mover para outra semana",
                        items=menu_items,
                    )
                    if (item_chave and menu_items and eh_pendente_it)
                    else ft.Container(width=4)
                )

                linhas.append(
                    ft.Container(
                        padding=pad(h=10, v=8),
                        border_radius=RADIUS_SM,
                        bgcolor=tk["SURFACE_ALT"],
                        border=borda(1, tk["BORDER"]),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=8,
                            controls=[
                                ft.Column(
                                    spacing=2,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            desc,
                                            size=13,
                                            weight=ft.FontWeight.W_600,
                                            color=tk["TEXT_PRIMARY"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Row(
                                            spacing=6,
                                            wrap=True,
                                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                            controls=[
                                                ft.Container(
                                                    padding=pad(h=6, v=2),
                                                    border_radius=RADIUS_FULL,
                                                    bgcolor=st_bg,
                                                    content=ft.Text(
                                                        st_txt,
                                                        size=10,
                                                        weight=ft.FontWeight.W_600,
                                                        color=st_fg,
                                                    ),
                                                ),
                                                *(
                                                    [ft.Text(sub_txt, size=11, color=tk["TEXT_MUTED"])]
                                                    if sub_txt
                                                    else []
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=4,
                                    tight=True,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Text(
                                            formatar_moeda(val_it),
                                            size=13,
                                            weight=ft.FontWeight.W_700,
                                            color=tk["TEXT_PRIMARY"],
                                        ),
                                        btn_mover,
                                    ],
                                ),
                            ],
                        ),
                    )
                )
            return linhas

        col_itens.controls = _construir_linhas_itens()

        txt_toggle_itens = ft.Text(
            f"Ocultar itens ({len(itens)})" if esta_aberta else f"Ver itens ({len(itens)})",
            size=12,
            weight=ft.FontWeight.W_600,
            color=tk["PRIMARY"],
        )
        ico_toggle_itens = ft.Icon(
            ft.Icons.EXPAND_LESS_ROUNDED if esta_aberta else ft.Icons.EXPAND_MORE_ROUNDED,
            size=18,
            color=tk["PRIMARY"],
        )

        def _alternar_itens(_=None):
            if onda_id in estado["expandidas"]:
                estado["expandidas"].discard(onda_id)
                aberto = False
            else:
                estado["expandidas"].add(onda_id)
                aberto = True
            col_itens.visible = aberto
            txt_toggle_itens.value = f"Ocultar itens ({len(itens)})" if aberto else f"Ver itens ({len(itens)})"
            ico_toggle_itens.name = ft.Icons.EXPAND_LESS_ROUNDED if aberto else ft.Icons.EXPAND_MORE_ROUNDED
            _safe_update(col_itens, txt_toggle_itens, ico_toggle_itens)

        acoes_rodape: list[ft.Control] = [
            ft.Container(
                padding=pad(h=8, v=6),
                border_radius=RADIUS_SM,
                ink=True,
                on_click=_alternar_itens,
                content=ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[ico_toggle_itens, txt_toggle_itens],
                ),
            )
        ]

        # Botão de destaque "Reservar R$ X em DemBox" quando houver déficit líquido em onda futura
        if deficit > 0.005 and not eh_atual:
            acoes_rodape.append(
                ft.FilledButton(
                    content=ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.SAVINGS_ROUNDED, size=16, color="#FFFFFF"),
                            ft.Text(
                                f"Reservar {formatar_moeda(deficit)} em DemBox",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color="#FFFFFF",
                            ),
                        ],
                    ),
                    on_click=lambda _, _o=onda: _abrir_modal_reservar_dembox(_o),
                    style=ft.ButtonStyle(
                        bgcolor=tk["PRIMARY"],
                        shape=ft.RoundedRectangleBorder(radius=RADIUS_MD),
                        padding=pad(h=14, v=9),
                    ),
                )
            )

        return ft.Container(
            bgcolor=tk["SURFACE"],
            border_radius=RADIUS_LG,
            border=borda(
                1.5 if eh_atual else 1,
                tk["PRIMARY"] if eh_atual else tk["BORDER"],
            ),
            padding=pad(all_=14 if mobile else 16),
            content=ft.Column(
                spacing=12,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        wrap=True,
                        spacing=8,
                        controls=[
                            ft.Row(
                                spacing=8,
                                wrap=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=tags_titulo,
                            ),
                            badge_status,
                        ],
                    ),
                    ft.Row(
                        spacing=8,
                        run_spacing=8,
                        wrap=True,
                        controls=metricas,
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        wrap=True,
                        spacing=8,
                        controls=acoes_rodape,
                    ),
                    col_itens,
                ],
            ),
        )

    # ── Estado Vazio Orientativo ──────────────────────────────────────────────
    def _construir_estado_vazio() -> ft.Container:
        async def _abrir_lancamento(_=None):
            from views.widgets.lancamento_sheet import abrir_lancamento_async
            await abrir_lancamento_async(page, on_saved=lambda: _disparar_carregamento())

        return ft.Container(
            bgcolor=tk["SURFACE"],
            border_radius=RADIUS_LG,
            border=borda(1, tk["BORDER"]),
            padding=pad(h=24, v=32),
            alignment=ft.Alignment(0, 0),
            content=ft.Column(
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=12,
                controls=[
                    ft.Container(
                        width=56,
                        height=56,
                        border_radius=RADIUS_FULL,
                        bgcolor=tk["PRIMARY_CONTAINER"],
                        alignment=ft.Alignment(0, 0),
                        content=ft.Icon(
                            ft.Icons.WAVES_ROUNDED,
                            size=28,
                            color=tk["ON_PRIMARY_CONTAINER"],
                        ),
                    ),
                    ft.Text(
                        "Nenhuma semana com entradas encontrada neste mês",
                        size=16,
                        weight=ft.FontWeight.W_700,
                        color=tk["TEXT_PRIMARY"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Text(
                        "O Plano de Ondas agrupa suas contas e faturas ao redor de cada data de pagamento "
                        "(ex: dia 05, dia 20, dia 30). Lance suas receitas previstas para começar.",
                        size=13,
                        color=tk["TEXT_MUTED"],
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.CENTER,
                        spacing=10,
                        wrap=True,
                        controls=[
                            ft.FilledButton(
                                content=ft.Text("Lançar receita", color="#FFFFFF", weight=ft.FontWeight.W_600),
                                on_click=_abrir_lancamento,
                                style=ft.ButtonStyle(
                                    bgcolor=tk["PRIMARY"],
                                    shape=ft.RoundedRectangleBorder(radius=RADIUS_MD),
                                    padding=pad(h=16, v=10),
                                ),
                            ),
                            ft.OutlinedButton(
                                content=ft.Text("Ver Calendário", color=tk["TEXT_PRIMARY"], weight=ft.FontWeight.W_600),
                                on_click=lambda _: page.navigate("/calendario"),
                                style=ft.ButtonStyle(
                                    side=ft.BorderSide(1, tk["BORDER"]),
                                    shape=ft.RoundedRectangleBorder(radius=RADIUS_MD),
                                    padding=pad(h=16, v=10),
                                ),
                            ),
                        ],
                    ),
                ],
            ),
        )

    # ── Controlador Desktop Dedicado (width >= 1024px) ───────────────────────
    def _abrir_lancamento_receita_desktop():
        async def _run_lanc():
            from views.widgets.lancamento_sheet import abrir_lancamento_async
            await abrir_lancamento_async(page, on_saved=lambda: _disparar_carregamento())

        try:
            page.run_task(_run_lanc)
        except Exception:
            pass

    def _on_toggle_ponte_desktop(ativa: bool):
        dias_atuais = int((estado["plano"] or {}).get("ponte_virada_dias") or 3)
        if isinstance(estado.get("plano"), dict):
            estado["plano"] = dict(estado["plano"], ponte_virada_ativa=bool(ativa))
            if desktop_ctrl is not None:
                desktop_ctrl.set_data(
                    estado["plano"],
                    is_dark=_eh_tema_escuro_ondas(page),
                    ocultar_valores=bool(obter_modo_privacidade(page)),
                    carregando=False,
                    atualizar_ui=True,
                )
        _salvar_ponte_async(bool(ativa), dias_atuais)

    def _on_select_ponte_dias_desktop(dias: int):
        if isinstance(estado.get("plano"), dict):
            estado["plano"] = dict(estado["plano"], ponte_virada_ativa=True, ponte_virada_dias=int(dias))
            if desktop_ctrl is not None:
                desktop_ctrl.set_data(
                    estado["plano"],
                    is_dark=_eh_tema_escuro_ondas(page),
                    ocultar_valores=bool(obter_modo_privacidade(page)),
                    carregando=False,
                    atualizar_ui=True,
                )
        _salvar_ponte_async(True, int(dias))

    desktop_ctrl = (
        construir_plano_ondas_desktop(
            page,
            is_dark=_eh_tema_escuro_ondas(page),
            ocultar_valores=bool(obter_modo_privacidade(page)),
            on_toggle_ponte=_on_toggle_ponte_desktop,
            on_select_ponte_dias=_on_select_ponte_dias_desktop,
            on_reservar_dembox=_abrir_modal_reservar_dembox,
            on_mover_item=_mover_item_onda,
            on_lancar_receita=_abrir_lancamento_receita_desktop,
            on_ver_calendario=lambda: page.navigate("/calendario"),
        )
        if eh_desktop
        else None
    )

    # ── Controlador Mobile Dedicado (width < 1024px) ─────────────────────────
    def _on_toggle_ponte_mobile(ativa: bool):
        dias_atuais = int((estado["plano"] or {}).get("ponte_virada_dias") or 3)
        if isinstance(estado.get("plano"), dict):
            estado["plano"] = dict(estado["plano"], ponte_virada_ativa=bool(ativa))
            if mobile_ctrl is not None:
                mobile_ctrl.set_data(
                    estado["plano"],
                    is_dark=_eh_tema_escuro_ondas(page),
                    ocultar_valores=bool(obter_modo_privacidade(page)),
                    carregando=False,
                    atualizar_ui=True,
                )
        _salvar_ponte_async(bool(ativa), dias_atuais)

    def _on_select_ponte_dias_mobile(dias: int):
        if isinstance(estado.get("plano"), dict):
            estado["plano"] = dict(estado["plano"], ponte_virada_ativa=True, ponte_virada_dias=int(dias))
            if mobile_ctrl is not None:
                mobile_ctrl.set_data(
                    estado["plano"],
                    is_dark=_eh_tema_escuro_ondas(page),
                    ocultar_valores=bool(obter_modo_privacidade(page)),
                    carregando=False,
                    atualizar_ui=True,
                )
        _salvar_ponte_async(True, int(dias))

    mobile_ctrl = (
        construir_plano_ondas_mobile(
            page,
            is_dark=_eh_tema_escuro_ondas(page),
            ocultar_valores=bool(obter_modo_privacidade(page)),
            on_toggle_ponte=_on_toggle_ponte_mobile,
            on_select_ponte_dias=_on_select_ponte_dias_mobile,
            on_reservar_dembox=_abrir_modal_reservar_dembox,
            on_mover_item=_mover_item_onda,
            on_lancar_receita=_abrir_lancamento_receita_desktop,
            on_ver_calendario=lambda: page.navigate("/calendario"),
        )
        if not eh_desktop
        else None
    )

    # ── Renderização Geral da Tela ────────────────────────────────────────────
    def _renderizar_plano():
        plano = estado.get("plano") if isinstance(estado.get("plano"), dict) else {}
        if eh_desktop and desktop_ctrl is not None:
            desktop_ctrl.set_data(
                plano,
                is_dark=_eh_tema_escuro_ondas(page),
                ocultar_valores=bool(obter_modo_privacidade(page)),
                carregando=False,
                atualizar_ui=False,
            )
            return
        if not eh_desktop and mobile_ctrl is not None:
            mobile_ctrl.set_data(
                plano,
                is_dark=_eh_tema_escuro_ondas(page),
                ocultar_valores=bool(obter_modo_privacidade(page)),
                carregando=False,
                atualizar_ui=False,
            )
            return

        tem_receitas = bool(plano.get("tem_receitas", False))
        ponte_ativa = bool(plano.get("ponte_virada_ativa", False))
        ponte_dias = int(plano.get("ponte_virada_dias") or 3)
        ondas = list(plano.get("ondas") or [])
        resumo = plano.get("resumo") if isinstance(plano.get("resumo"), dict) else {}

        _atualizar_controles_ponte(ponte_ativa, ponte_dias)

        if not tem_receitas or not ondas:
            container_corpo.controls = [_construir_estado_vazio()]
        else:
            controles_tela: list[ft.Control] = [
                _construir_bloco_resumo(resumo),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Text(
                            f"Semanas do mês ({len(ondas)})",
                            size=15,
                            weight=ft.FontWeight.W_700,
                            color=tk["TEXT_PRIMARY"],
                        ),
                        ft.Text(
                            "Toque em 'Ver itens' e use ⇄ para mover contas entre semanas",
                            size=11.5,
                            color=tk["TEXT_MUTED"],
                        )
                        if not mobile
                        else ft.Container(),
                    ],
                ),
            ]
            for onda in ondas:
                controles_tela.append(_construir_card_onda(onda, ondas))
            container_corpo.controls = controles_tela

    # ── Carregamento Assíncrono Protegido por nav_guard ───────────────────────
    async def _carregar_async():
        tok = nav_guard.capturar(page)
        if eh_desktop and desktop_ctrl is not None:
            desktop_ctrl.set_loading(True, atualizar_ui=True)
        elif not eh_desktop and mobile_ctrl is not None:
            mobile_ctrl.set_loading(True, atualizar_ui=True)
        else:
            spinner.visible = True
            txt_periodo_sub.value = f"{MESES_NOMES[mes_sel[0] - 1]} de {ano_sel[0]}"
            _safe_update(spinner, txt_periodo_sub)

        try:
            _ondas_svc = _obter_ondas_service()
            plano, contas = await asyncio.gather(
                asyncio.to_thread(
                    _ondas_svc.carregar_plano_ondas_mes,
                    db,
                    ano_sel[0],
                    mes_sel[0],
                    page,
                ),
                asyncio.to_thread(db.listar_contas),
            )
            if not nav_guard.vigente(page, tok):
                return
            estado["plano"] = plano if isinstance(plano, dict) else {}
            estado["contas"] = contas if isinstance(contas, list) else []
            estado["carregando"] = False
            _renderizar_plano()
        except Exception as ex:
            if not nav_guard.vigente(page, tok):
                return
            estado["carregando"] = False
            T.mostrar_feedback(page, security.mensagem_erro_amigavel(ex), "erro")
            if eh_desktop and desktop_ctrl is not None:
                desktop_ctrl.set_data(
                    {},
                    is_dark=_eh_tema_escuro_ondas(page),
                    ocultar_valores=bool(obter_modo_privacidade(page)),
                    carregando=False,
                    atualizar_ui=False,
                )
            elif not eh_desktop and mobile_ctrl is not None:
                mobile_ctrl.set_data(
                    {},
                    is_dark=_eh_tema_escuro_ondas(page),
                    ocultar_valores=bool(obter_modo_privacidade(page)),
                    carregando=False,
                    atualizar_ui=False,
                )
            else:
                container_corpo.controls = [_construir_estado_vazio()]
        finally:
            if nav_guard.vigente(page, tok):
                if eh_desktop and desktop_ctrl is not None:
                    _safe_update(desktop_ctrl.root)
                elif not eh_desktop and mobile_ctrl is not None:
                    _safe_update(mobile_ctrl.root)
                else:
                    spinner.visible = False
                    _safe_update(spinner, container_corpo, row_dias_ponte, sw_ponte)

    def _disparar_carregamento():
        try:
            page.run_task(_carregar_async)
        except Exception:
            pass

    def _on_periodo_change(di: str, df: str, m: int, a: int):
        if desktop_ctrl is not None:
            desktop_ctrl.resetar_selecao_competencia(ano_sel[0], mes_sel[0])
        if mobile_ctrl is not None:
            mobile_ctrl.resetar_selecao_competencia(ano_sel[0], mes_sel[0])
        mes_sel[0] = int(m)
        ano_sel[0] = int(a)
        _disparar_carregamento()

    def _on_mes_ano_change(m: int, a: int):
        if desktop_ctrl is not None:
            desktop_ctrl.resetar_selecao_competencia(ano_sel[0], mes_sel[0])
        if mobile_ctrl is not None:
            mobile_ctrl.resetar_selecao_competencia(ano_sel[0], mes_sel[0])
        mes_sel[0] = int(m)
        ano_sel[0] = int(a)
        _disparar_carregamento()

    def _on_perfil_change(_=None):
        if desktop_ctrl is not None:
            desktop_ctrl.resetar_selecao_competencia(ano_sel[0], mes_sel[0])
        if mobile_ctrl is not None:
            mobile_ctrl.resetar_selecao_competencia(ano_sel[0], mes_sel[0])
        _disparar_carregamento()

    def _on_privacy_change(novo_oculto: bool | None = None):
        oculto_val = (
            bool(obter_modo_privacidade(page))
            if novo_oculto is None
            else bool(novo_oculto)
        )
        if desktop_ctrl is not None:
            desktop_ctrl.set_privacidade(oculto_val, atualizar_ui=True)
        if mobile_ctrl is not None:
            mobile_ctrl.set_privacidade(oculto_val, atualizar_ui=True)

    # ── Cabeçalho Interno + Switch Ponte da Virada ────────────────────────────
    cabecalho_pagina = ft.Container(
        bgcolor=tk["SURFACE"],
        border_radius=RADIUS_LG,
        border=borda(1, tk["BORDER"]),
        padding=pad(h=16, v=14),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            wrap=True,
            spacing=12,
            controls=[
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            width=38,
                            height=38,
                            border_radius=RADIUS_MD,
                            bgcolor=tk["PRIMARY_CONTAINER"],
                            alignment=ft.Alignment(0, 0),
                            content=ft.Icon(
                                ft.Icons.WAVES_ROUNDED,
                                size=22,
                                color=tk["ON_PRIMARY_CONTAINER"],
                            ),
                        ),
                        ft.Column(
                            spacing=2,
                            controls=[
                                ft.Row(
                                    spacing=8,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Text(
                                            "Plano de Ondas",
                                            size=18 if not mobile else 16.5,
                                            weight=ft.FontWeight.BOLD,
                                            color=tk["TEXT_PRIMARY"],
                                        ),
                                        spinner,
                                    ],
                                ),
                                txt_periodo_sub,
                            ],
                        ),
                    ],
                ),
                ft.Container(
                    padding=pad(h=12, v=8),
                    border_radius=RADIUS_MD,
                    bgcolor=tk["SURFACE_ALT"],
                    border=borda(1, tk["BORDER"]),
                    content=ft.Column(
                        spacing=6,
                        controls=[
                            ft.Row(
                                spacing=8,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Icon(ft.Icons.CALENDAR_TODAY_ROUNDED, size=15, color=tk["PRIMARY"]),
                                    ft.Text(
                                        "Ponte da Virada",
                                        size=12.5,
                                        weight=ft.FontWeight.W_600,
                                        color=tk["TEXT_PRIMARY"],
                                    ),
                                    sw_ponte,
                                ],
                            ),
                            row_dias_ponte,
                        ],
                    ),
                ),
            ],
        ),
    )

    conteudo = (
        desktop_ctrl.root
        if (eh_desktop and desktop_ctrl is not None)
        else (
            mobile_ctrl.root
            if mobile_ctrl is not None
            else ft.Column(
                spacing=14 if mobile else 16,
                controls=[
                    cabecalho_pagina,
                    container_corpo,
                    ft.Container(height=24),
                ],
            )
        )
    )

    _disparar_carregamento()

    def _on_pull_refresh_ondas():
        _invalidar_caches_pos_reserva()
        for tipo_cache in ("lancamentos", "contas", "cartoes", "faturas", "dashboard", "calendario", "caixinhas"):
            try:
                db.invalidar_cache(tipo_cache)
            except Exception:
                pass
        try:
            from services.dashboard_service import invalidate_dashboard_cache
            invalidate_dashboard_cache(page)
        except Exception:
            pass
        _disparar_carregamento()

    view = criar_shell(
        page,
        rota_ativa=ROTA_ONDAS,
        conteudo=conteudo,
        on_mes_ano_change=_on_mes_ano_change,
        on_periodo_change=_on_periodo_change,
        on_lancamento_saved=_disparar_carregamento,
        on_perfil_change=_on_perfil_change,
        on_privacy_change=_on_privacy_change,
        on_refresh=_on_pull_refresh_ondas,
        titulo="Plano de Ondas",
    )

    # Alternância limpa Mobile (<1024px) <-> Desktop (>=1024px) em resize
    _tok_view = nav_guard.capturar(page)
    _prev_on_resize = getattr(page, "on_resize", None)

    def _on_resize_ondas(e=None) -> None:
        if callable(_prev_on_resize):
            try:
                _prev_on_resize(e)
            except Exception:
                pass
        if nav_guard.vigente(page, _tok_view) and ((not is_mobile_contas_cartoes(page)) != eh_desktop):
            fn_reb = getattr(page, "_reconstruir_rota", None)
            if callable(fn_reb):
                try:
                    fn_reb(forcar_rebuild=True)
                except Exception:
                    pass

    try:
        page.on_resize = _on_resize_ondas
    except Exception:
        pass

    if eh_desktop and desktop_ctrl is not None:
        view._ondas_desktop_controller = desktop_ctrl
        view._ondas_desktop_actions = {
            "toggle_ponte": _on_toggle_ponte_desktop,
            "select_ponte_dias": _on_select_ponte_dias_desktop,
            "reservar_dembox": _abrir_modal_reservar_dembox,
            "mover_item": _mover_item_onda,
            "privacy": _on_privacy_change,
        }
    elif mobile_ctrl is not None:
        view._ondas_mobile_controller = mobile_ctrl
        view._ondas_mobile_actions = {
            "toggle_ponte": _on_toggle_ponte_mobile,
            "select_ponte_dias": _on_select_ponte_dias_mobile,
            "reservar_dembox": _abrir_modal_reservar_dembox,
            "mover_item": _mover_item_onda,
            "privacy": _on_privacy_change,
        }
    return view
