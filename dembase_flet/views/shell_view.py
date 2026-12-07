"""

=============================================================================

DemBase v3 - views/shell_view.py  (Flet 1.0.1)

Shell principal da aplicação após o login.

Adaptativo:

- Mobile (<768px): BottomAppBar com FAB + Top AppBar + Drawer + Filtro Global Flexível

- Desktop (>=768px): Sidebar Fixa Retrátil + Header com Filtro Global Flexível

=============================================================================

"""

from __future__ import annotations

import asyncio
import calendar

import flet as ft

from datetime import date, datetime, timedelta

from core import theme as T

from core.theme import pad, borda, borda_bottom

from core.router import navegar, ROTA_AUTH

from core.window_manager import ajustar_janela_login

from core.responsive import is_mobile, is_extra_large, setup_responsive_resize

from core.constants import session_clear, session_get, session_set, formatar_data_br

from core.periodo import (

    calcular_ciclo as _calcular_ciclo,

    obter_estado_periodo_atual,
    avancar_periodo_estado,

    persistir_estado_periodo as _persistir_estado_periodo,

)

from core.nav import ir_voz, voltar

from core import storage

from views.widgets.custom_date_picker import abrir_modal_periodo_mobills
from views.widgets.demo_mode_bar import (
    criar_badge_modo_demo_desktop,
    criar_barra_modo_demo_mobile,
)

from views.widgets.seletor_perfil import criar_seletor_perfil
from core.membro_state import obter_visao_membro_atual, definir_visao_membro_atual
import services.supabase_client as db



ROTA_DASHBOARD   = "/dashboard"

ROTA_CONTAS      = "/contas"

ROTA_CARTOES     = "/cartoes"

ROTA_CAIXINHAS   = "/caixinhas"

ROTA_CATEGORIAS  = "/categorias"

ROTA_LANCAMENTO  = "/lancamento"

ROTA_CALENDARIO  = "/calendario"

ROTA_RELATORIOS  = "/relatorios"

ROTA_CONFIG      = "/configuracoes"
ROTA_INVESTIMENTOS = "/investimentos"
ROTA_ONDAS       = "/ondas"



_NAV_ITEMS = [

    {"rota": ROTA_DASHBOARD,     "icone": ft.Icons.DASHBOARD_ROUNDED,          "label": "Dashboard"},
    {"rota": ROTA_INVESTIMENTOS, "icone": ft.Icons.SAVINGS_ROUNDED,            "label": "Investimentos"},
    {"rota": ROTA_CAIXINHAS,     "icone": ft.Icons.INVENTORY_2_ROUNDED,        "label": "DemBoxes"},
    {"rota": ROTA_ONDAS,         "icone": ft.Icons.WAVES_ROUNDED,              "label": "Plano de Ondas"},
    {"rota": ROTA_CONTAS,        "icone": ft.Icons.ACCOUNT_BALANCE_ROUNDED,    "label": "Contas"},
    {"rota": ROTA_CARTOES,       "icone": ft.Icons.CREDIT_CARD_ROUNDED,        "label": "Cartões"},
    {"rota": ROTA_CALENDARIO,    "icone": ft.Icons.CALENDAR_MONTH_ROUNDED,     "label": "Calendário"},
    {"rota": ROTA_RELATORIOS,    "icone": ft.Icons.BAR_CHART_ROUNDED,          "label": "Relatórios"},

]



_MESES_PT = [

    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",

    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",

]



_MESES_CURTOS = [

    "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",

    "Jul", "Ago", "Set", "Out", "Nov", "Dez",

]



_sidebar_expandida: bool = False





def sincronizar_shell_periodo(page: ft.Page) -> None:

    """Atualiza o texto da pílula de período no Appbar caso as datas tenham mudado externamente."""

    fn = getattr(page, "_shell_atualizar_periodo", None)

    if callable(fn):

        try:

            fn()

        except Exception:

            pass


def sincronizar_shell_inbox_badge(page: ft.Page, qtd: int | None = None) -> None:
    """Atualiza o badge numérico do Sininho (Caixa de Entrada) no header do Shell."""
    fn = getattr(page, "_shell_atualizar_inbox_badge", None)
    if callable(fn):
        try:
            fn(qtd)
        except TypeError:
            try:
                fn()
            except Exception:
                pass
        except Exception:
            pass





def criar_shell(

    page: ft.Page,

    rota_ativa: str = ROTA_DASHBOARD,

    conteudo: ft.Control | None = None,

    on_mes_ano_change=None,

    on_periodo_change=None,

    on_lancamento_saved=None,

    rota_view: str | None = None,

    titulo: str | None = None,

    mostrar_voltar: bool = False,

    can_pop: bool | None = None,
    on_perfil_change=None,
) -> ft.View:

    global _sidebar_expandida



    rota_efetiva = rota_view or rota_ativa

    pode_voltar = (rota_efetiva != ROTA_DASHBOARD and rota_efetiva != ROTA_AUTH) if can_pop is None else can_pop



    setup_responsive_resize(page)

    mobile = is_mobile(page)
    extra_large = is_extra_large(page)
    tokens_m = T.obter_tokens_tema(page) if mobile else None

    from views.widgets.mobile_drawer import limpar_drawers_mobile_overlay
    limpar_drawers_mobile_overlay(page)



    estado_p = obter_estado_periodo_atual(page)



    try:

        perfil = db.ler_perfil()

        nome_completo = perfil["nome"] if perfil and perfil.get("nome") else "Usuário"

        nome_curto    = nome_completo.split()[0]

    except Exception:

        nome_curto = nome_completo = "Usuário"



    # --- Formatação responsiva do rótulo da Pílula de Período ---

    def _formatar_label_periodo() -> str:

        modo = estado_p["modo"]

        m = estado_p["mes"]

        a = estado_p["ano"]

        d_ini = estado_p["data_inicio"]

        d_fim = estado_p["data_fim"]



        if modo == "mes":

            if 1 <= m <= 12:

                nome_m = _MESES_CURTOS[m - 1] if mobile else _MESES_PT[m - 1]

                return f"{nome_m} {a}"

            return f"{m:02d}/{a}"



        if isinstance(d_ini, str):

            try:

                d_ini = date.fromisoformat(d_ini[:10])

            except Exception:

                d_ini = date.today()

        if isinstance(d_fim, str):

            try:

                d_fim = date.fromisoformat(d_fim[:10])

            except Exception:

                d_fim = date.today()



        if mobile:

            return f"{d_ini.day:02d}/{d_ini.month:02d} – {d_fim.day:02d}/{d_fim.month:02d}"

        return f"{d_ini.day:02d}/{d_ini.month:02d}/{d_ini.year % 100:02d} → {d_fim.day:02d}/{d_fim.month:02d}/{d_fim.year % 100:02d}"

    _label_periodo_inicial = _formatar_label_periodo()
    txt_mes_ano = ft.Text(

        _label_periodo_inicial,

        color=tokens_m["TEXT_PRIMARY"] if mobile else T.TEXT_PRIMARY,

        size=12 if mobile else 14,

        weight=ft.FontWeight.W_600,

        max_lines=1,

        overflow=ft.TextOverflow.ELLIPSIS,

        width=(76 if (mobile and len(_label_periodo_inicial) > 9) else None),

    )



    def _atualizar_label_periodo_externo():

        est_atual = obter_estado_periodo_atual(page)

        estado_p.update(est_atual)

        novo_lbl = _formatar_label_periodo()
        txt_mes_ano.value = novo_lbl
        if mobile:
            txt_mes_ano.width = 76 if len(novo_lbl) > 9 else None

        try:

            txt_mes_ano.update()

        except Exception:

            try:

                page.update()

            except Exception:

                pass



    page._shell_atualizar_periodo = _atualizar_label_periodo_externo



    def _sincronizar_e_emitir():

        _persistir_estado_periodo(page, estado_p)

        novo_lbl = _formatar_label_periodo()
        txt_mes_ano.value = novo_lbl
        if mobile:
            txt_mes_ano.width = 76 if len(novo_lbl) > 9 else None

        page.update()

        if callable(on_periodo_change):

            on_periodo_change(

                estado_p["data_inicio"].isoformat(),

                estado_p["data_fim"].isoformat(),

                estado_p["mes"],

                estado_p["ano"],

            )

        elif callable(on_mes_ano_change):

            on_mes_ano_change(estado_p["mes"], estado_p["ano"])



    def _passo_periodo(direcao: int):
        avancar_periodo_estado(estado_p, direcao)
        _sincronizar_e_emitir()

    def _passo_periodo_legado(direcao: int):

        modo = estado_p["modo"]

        if modo in ("mes", "ciclo"):

            m = estado_p["mes"] + direcao

            a = estado_p["ano"]

            if m < 1:

                m = 12

                a -= 1

            elif m > 12:

                m = 1

                a += 1

            estado_p["mes"] = m

            estado_p["ano"] = a

            if modo == "mes":

                ult = calendar.monthrange(a, m)[1]

                estado_p["data_inicio"] = date(a, m, 1)

                estado_p["data_fim"] = date(a, m, ult)

            else:

                d_ini, d_fim = _calcular_ciclo(m, a, estado_p["dia_ciclo"])

                estado_p["data_inicio"] = d_ini

                estado_p["data_fim"] = d_fim

        else:

            dias = max(1, (estado_p["data_fim"] - estado_p["data_inicio"]).days + 1)

            delta = timedelta(days=dias * direcao)

            estado_p["data_inicio"] = estado_p["data_inicio"] + delta

            estado_p["data_fim"] = estado_p["data_fim"] + delta

            estado_p["mes"] = estado_p["data_fim"].month

            estado_p["ano"] = estado_p["data_fim"].year



        _sincronizar_e_emitir()



    # --- Modal de Filtro de Período Flexível Estilo Mobills (Flet 1.0.1) ---

    def _abrir_modal_periodo(_=None):

        def _ao_confirmar_periodo(novo_estado: dict):

            estado_p["modo"] = novo_estado["modo"]

            estado_p["data_inicio"] = novo_estado["data_inicio"]

            estado_p["data_fim"] = novo_estado["data_fim"]

            estado_p["dia_ciclo"] = novo_estado.get("dia_ciclo", estado_p["dia_ciclo"])

            estado_p["mes"] = novo_estado.get("mes", novo_estado["data_fim"].month)

            estado_p["ano"] = novo_estado.get("ano", novo_estado["data_fim"].year)
            estado_p["ate_fim_mes"] = bool(novo_estado.get("ate_fim_mes", False))
            estado_p["filtro_id"] = novo_estado.get("filtro_id")

            storage.salvar_dia_ciclo_padrao(page, estado_p["dia_ciclo"])

            _sincronizar_e_emitir()



        abrir_modal_periodo_mobills(

            page=page,

            estado_periodo=estado_p,

            on_confirm=_ao_confirmar_periodo,

        )



    seletor_mes = ft.Container(

        content=ft.Row(

            spacing=2 if mobile else 4,

            tight=True,

            controls=[

                ft.IconButton(

                    icon=ft.Icons.CHEVRON_LEFT_ROUNDED,

                    icon_color=T.TEXT_MUTED,

                    icon_size=18 if mobile else 20,

                    tooltip="Período anterior",

                    on_click=lambda _: _passo_periodo(-1),

                ),

                ft.Container(

                    content=ft.Row(

                        spacing=4,

                        tight=True,

                        controls=[

                            ft.Icon(ft.Icons.CALENDAR_TODAY_ROUNDED, color=T.PRIMARY, size=13),

                            txt_mes_ano,

                            ft.Icon(ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED, color=T.TEXT_MUTED, size=15),

                        ],

                    ),

                    padding=pad(h=10 if mobile else 12, v=5 if mobile else 6),

                    bgcolor=T.SURFACE_ALT,

                    border_radius=20,

                    border=borda(),

                    on_click=_abrir_modal_periodo,

                    ink=True,

                    tooltip="Clique para alterar o período (Ex: dia 20 ao dia 10)",

                ),

                ft.IconButton(

                    icon=ft.Icons.CHEVRON_RIGHT_ROUNDED,

                    icon_color=T.TEXT_MUTED,

                    icon_size=18 if mobile else 20,

                    tooltip="Próximo período",

                    on_click=lambda _: _passo_periodo(1),

                ),

            ],

        ),

    )



    # -------------------------------------------------------------------------

    
    def _ao_mudar_perfil(novo_membro_id: str | None):
        if str(rota_efetiva or "").startswith("/trabalho"):
            try:
                navegar(page, ROTA_DASHBOARD)
            except Exception as ex:
                print(f"[ShellView] Erro ao sair de /trabalho para dashboard: {ex}")
            return
        if callable(on_perfil_change):
            try:
                on_perfil_change(novo_membro_id)
            except Exception as ex:
                print(f"[ShellView] Erro no on_perfil_change: {ex}")
        elif callable(on_periodo_change):
            try:
                on_periodo_change(
                    estado_p["data_inicio"].isoformat(),
                    estado_p["data_fim"].isoformat(),
                    estado_p["mes"],
                    estado_p["ano"],
                )
            except Exception as ex:
                print(f"[ShellView] Erro ao recarregar periodo apos troca de perfil: {ex}")
        else:
            try:
                navegar(page, rota_efetiva)
            except Exception as ex:
                print(f"[ShellView] Erro ao navegar apos troca de perfil: {ex}")

    def _ao_selecionar_trabalho(perfil_trabalho: dict):
        from core.nav import ir_trabalho
        pt_id = str((perfil_trabalho or {}).get("id") or "")
        if pt_id:
            ir_trabalho(page, pt_id)

    seletor_perfil = (
        None
        if mobile
        else criar_seletor_perfil(
            page,
            on_change=_ao_mudar_perfil,
            is_mobile=False,
            on_trabalho_select=_ao_selecionar_trabalho,
        )
    )
    seletor_perfil_mobile = (
        criar_seletor_perfil(
            page,
            on_change=_ao_mudar_perfil,
            is_mobile=True,
            on_trabalho_select=_ao_selecionar_trabalho,
        )
        if mobile
        else None
    )


    # AREA DE CONTEUDO

    # -------------------------------------------------------------------------
    conteudo_adaptado = (
        ft.Container(
            content=conteudo,
            width=1540,
            alignment=ft.Alignment(-1, -1),
        )
        if (extra_large and conteudo)
        else conteudo
    )

    area_conteudo = ft.Container(
        expand=True,
        bgcolor=T.BG,
        padding=pad(h=28 if not mobile else 14, v=18 if not mobile else 12),
        content=ft.Column(
            expand=True,
            scroll=ft.ScrollMode.AUTO,
            spacing=0,
            controls=[conteudo_adaptado] if conteudo_adaptado else [],
        ),
    )



    def _ao_salvar_lancamento():

        if callable(on_lancamento_saved):

            on_lancamento_saved()

        else:

            navegar(page, rota_ativa)



    async def _abrir_novo_lancamento(_=None):

        from views.widgets.lancamento_sheet import abrir_lancamento_async

        await abrir_lancamento_async(page, on_saved=_ao_salvar_lancamento)

    # -------------------------------------------------------------------------
    # SININHO (CAIXA DE ENTRADA / INBOX) + BOTÃO DISCRETO DE VOZ (/voz)
    # -------------------------------------------------------------------------
    txt_badge_inbox = ft.Text(
        "0",
        size=9.5,
        weight=ft.FontWeight.BOLD,
        color=tokens_m["ON_SECONDARY"] if mobile else "#FFFFFF",
        text_align=ft.TextAlign.CENTER,
    )
    badge_inbox = ft.Container(
        content=txt_badge_inbox,
        bgcolor=tokens_m["SECONDARY"] if mobile else T.DESPESA,
        border_radius=10,
        padding=pad(h=4, v=1),
        alignment=ft.Alignment(0, 0),
        right=-3 if mobile else 3,
        top=-3 if mobile else 3,
        visible=False,
    )

    icon_bell_mobile = (
        ft.Icon(
            ft.Icons.NOTIFICATIONS_NONE_ROUNDED,
            color=tokens_m["TEXT_MUTED"],
            size=20,
        )
        if mobile
        else None
    )

    def _aplicar_contagem_inbox(qtd: int) -> None:
        qtd_int = max(0, int(qtd or 0))
        if qtd_int > 0:
            txt_badge_inbox.value = "99+" if qtd_int > 99 else str(qtd_int)
            badge_inbox.visible = True
            if mobile and icon_bell_mobile is not None:
                icon_bell_mobile.icon = ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED
                icon_bell_mobile.color = tokens_m["PRIMARY"]
            else:
                btn_bell_icon.icon = ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED
                btn_bell_icon.icon_color = T.PRIMARY
        else:
            txt_badge_inbox.value = "0"
            badge_inbox.visible = False
            if mobile and icon_bell_mobile is not None:
                icon_bell_mobile.icon = ft.Icons.NOTIFICATIONS_NONE_ROUNDED
                icon_bell_mobile.color = tokens_m["TEXT_MUTED"]
            else:
                btn_bell_icon.icon = ft.Icons.NOTIFICATIONS_NONE_ROUNDED
                btn_bell_icon.icon_color = T.TEXT_MUTED
        try:
            btn_sininho.update()
        except Exception:
            try:
                page.update()
            except Exception:
                pass

    async def _carregar_badge_inbox_async():
        try:
            from services.alertas_service import contar_central_notificacoes
            qtd = await asyncio.to_thread(contar_central_notificacoes, page)
            _aplicar_contagem_inbox(qtd)
        except Exception:
            pass

    def _atualizar_inbox_badge(qtd: int | None = None):
        if qtd is not None:
            _aplicar_contagem_inbox(qtd)
            return
        try:
            loop = getattr(page, "loop", None)
            if isinstance(loop, asyncio.AbstractEventLoop) and loop.is_running() and hasattr(page, "run_task"):
                page.run_task(_carregar_badge_inbox_async)
        except Exception:
            pass

    def _ao_mudar_inbox():
        _atualizar_inbox_badge()
        if callable(on_lancamento_saved):
            try:
                on_lancamento_saved()
            except Exception:
                pass

    async def _abrir_inbox(_=None):
        if is_mobile(page):
            from core.nav import ir_notificacoes
            ir_notificacoes(page)
            return
        from views.widgets.inbox_sheet import abrir_inbox_sheet_async
        await abrir_inbox_sheet_async(page, on_changed=_ao_mudar_inbox)

    btn_bell_icon = ft.IconButton(
        icon=ft.Icons.NOTIFICATIONS_NONE_ROUNDED,
        icon_color=T.TEXT_MUTED,
        icon_size=20 if mobile else 21,
        width=34 if mobile else 38,
        height=34 if mobile else 38,
        tooltip="Central de Notificações (Para Aprovar e Avisos)",
        on_click=_abrir_inbox,
        style=ft.ButtonStyle(
            padding=pad(all_=0) if mobile else pad(all_=6),
            bgcolor=ft.Colors.TRANSPARENT if mobile else T.SURFACE_ALT,
            shape=ft.RoundedRectangleBorder(radius=8),
            side=None if mobile else ft.BorderSide(width=1, color=T.BORDER),
        ),
    )
    btn_sininho = ft.Stack(
        width=34 if mobile else 38,
        height=34 if mobile else 38,
        controls=[
            btn_bell_icon,
            badge_inbox,
        ],
    )

    btn_mic_voz = ft.IconButton(
        icon=ft.Icons.MIC_ROUNDED,
        icon_color=T.TEXT_MUTED,
        icon_size=19 if mobile else 20,
        width=32 if mobile else 38,
        height=32 if mobile else 38,
        tooltip="Lançamento por Voz (/voz)",
        on_click=lambda _: ir_voz(page),
        style=ft.ButtonStyle(
            padding=pad(all_=0) if mobile else pad(all_=6),
            bgcolor=ft.Colors.TRANSPARENT if mobile else T.SURFACE_ALT,
            shape=ft.RoundedRectangleBorder(radius=8),
            side=None if mobile else ft.BorderSide(width=1, color=T.BORDER),
        ),
    )

    page._shell_atualizar_inbox_badge = _atualizar_inbox_badge
    _atualizar_inbox_badge()

    def _ao_atualizar_demo(acao: str) -> None:
        _atualizar_label_periodo_externo()
        _atualizar_inbox_badge()
        # Se estava em tela com ID dinâmico (ex: /trabalho/:id, /contas/:id, /cartoes/:id)
        # e houve reset total, redireciona para o Dashboard para evitar ID antigo inexistente.
        if acao == "reset" and any(
            str(rota_ativa or "").startswith(pref)
            for pref in ("/trabalho/", "/contas/", "/cartoes/", "/relatorios/categoria/")
        ):
            navegar(page, ROTA_DASHBOARD)
            return
        est_novo = obter_estado_periodo_atual(page)
        if callable(on_periodo_change):
            try:
                on_periodo_change(
                    est_novo["data_inicio"].isoformat(),
                    est_novo["data_fim"].isoformat(),
                    est_novo,
                )
                return
            except Exception as ex_demo:
                print(f"[ShellView] Aviso ao recarregar período após {acao} demo: {ex_demo}")
        if callable(on_lancamento_saved):
            try:
                on_lancamento_saved()
                return
            except Exception:
                pass
        navegar(page, rota_efetiva or ROTA_DASHBOARD)

    badge_demo_desktop = criar_badge_modo_demo_desktop(page, on_demo_updated=_ao_atualizar_demo)
    barra_demo_mobile = criar_barra_modo_demo_mobile(page, on_demo_updated=_ao_atualizar_demo)



    # -------------------------------------------------------------------------

    # LAYOUT ADAPTATIVO (MOBILE VS DESKTOP)

    # -------------------------------------------------------------------------

    if mobile:

        # ================== LAYOUT MOBILE (STITCH MODO ESSENCIAL) ==================
        from views.widgets.mobile_drawer import criar_drawer_mobile_stitch
        from views.widgets.dashboard_widgets import abrir_gerenciar_home

        # Subtítulo dinâmico do perfil ativo para o cabeçalho do Drawer
        def _obter_subtitulo_perfil_drawer() -> str:
            try:
                visao_m = obter_visao_membro_atual(page)
                nome_p = (
                    str(visao_m.get("nome") or "Casa (Todos)")
                    if isinstance(visao_m, dict)
                    else "Casa (Todos)"
                )
            except Exception:
                nome_p = "Casa (Todos)"
            return f"Perfil: {nome_p}"

        async def _fazer_logout_mobile():
            limpar_drawers_mobile_overlay(page)
            try:
                db.fazer_logout()
                await storage.limpar_sessao_autenticada(page)
                await storage.salvar_ultima_rota(page, ROTA_AUTH)
                session_clear(page)
            except Exception:
                pass
            await ajustar_janela_login(page)
            navegar(page, ROTA_AUTH)

        def _abrir_gerenciar_home_drawer():
            on_saved_cb = (
                getattr(page, "_home_mobile_on_widgets_saved", None)
                if rota_ativa == ROTA_DASHBOARD
                else None
            )
            abrir_gerenciar_home(page, on_saved=on_saved_cb)

        def _ao_navegar_drawer(rota_destino: str):
            if rota_destino == "/trabalho":
                from core.nav import ir_trabalho
                from core.membro_state import obter_trabalho_ativo_id

                pt_id = obter_trabalho_ativo_id(page)
                if not pt_id:
                    try:
                        from services.trabalho_service import listar_perfis_trabalho
                        perfis_t = listar_perfis_trabalho(apenas_ativos=True) or []
                        if perfis_t and isinstance(perfis_t[0], dict):
                            pt_id = str(perfis_t[0].get("id") or "")
                    except Exception:
                        pt_id = ""
                if pt_id:
                    ir_trabalho(page, pt_id)
                    return
                try:
                    from views.widgets.perfil_trabalho_modal import abrir_modal_perfil_trabalho

                    def _ao_salvar_pt(pt_salvo=None):
                        if isinstance(pt_salvo, dict) and pt_salvo.get("id"):
                            ir_trabalho(page, str(pt_salvo["id"]))

                    abrir_modal_perfil_trabalho(page, on_salvo=_ao_salvar_pt)
                    return
                except Exception:
                    T.mostrar_feedback(
                        page,
                        "Nenhum perfil de trabalho ativo. Crie um no seletor de perfis.",
                        "info",
                    )
                    return
            navegar(page, rota_destino)

        drawer = criar_drawer_mobile_stitch(
            page=page,
            nome_usuario=nome_completo,
            subtitulo_perfil=_obter_subtitulo_perfil_drawer(),
            on_toggle_tema=lambda: T.alternar_tema_sessao(page),
            on_navegar_rota=_ao_navegar_drawer,
            on_abrir_gerenciar_home=_abrir_gerenciar_home_drawer,
            on_logout=_fazer_logout_mobile,
            tokens=tokens_m,
            obter_subtitulo_perfil=_obter_subtitulo_perfil_drawer,
        )
        page._dembase_mobile_drawer = drawer

        def _abrir_drawer_mobile(_=None):
            drawer.abrir()

        btn_hamburguer_ou_voltar = (
            ft.Container(
                data="topbar_btn_voltar",
                width=36,
                height=36,
                border_radius=T.RADIUS_MD,
                bgcolor=tokens_m["SURFACE"],
                border=borda(1, tokens_m["BORDER"]),
                alignment=ft.Alignment(0, 0),
                ink=True,
                tooltip="Voltar",
                on_click=lambda _: voltar(page),
                content=ft.Icon(ft.Icons.ARROW_BACK_ROUNDED, size=20, color=tokens_m["TEXT_PRIMARY"]),
            )
            if mostrar_voltar
            else ft.Container(
                data="topbar_btn_menu",
                width=36,
                height=36,
                border_radius=T.RADIUS_MD,
                bgcolor=tokens_m["SURFACE"],
                border=borda(1, tokens_m["BORDER"]),
                alignment=ft.Alignment(0, 0),
                ink=True,
                tooltip="Abrir menu lateral",
                on_click=_abrir_drawer_mobile,
                content=ft.Icon(ft.Icons.MENU_ROUNDED, size=20, color=tokens_m["TEXT_PRIMARY"]),
            )
        )
        btn_hamburguer_ou_voltar._dembase_bypass_guard = True

        # Seletor compacto de mês Mobile (fiel ao Stitch: sem setas < > e sem ícone de calendário)
        seletor_mes_mobile = ft.Container(
            data="topbar_seletor_mes_mobile",
            height=36,
            padding=pad(h=10, v=0),
            alignment=ft.Alignment(0, 0),
            bgcolor=tokens_m["SURFACE"],
            border_radius=T.RADIUS_FULL,
            border=borda(1, tokens_m["BORDER"]),
            on_click=_abrir_modal_periodo,
            ink=True,
            tooltip="Selecionar mês ou período",
            content=ft.Row(
                spacing=3,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    txt_mes_ano,
                    ft.Icon(
                        ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED,
                        color=tokens_m["TEXT_MUTED"],
                        size=15,
                    ),
                ],
            ),
        )

        btn_mic_stitch = ft.Container(
            data="topbar_btn_mic",
            width=36,
            height=36,
            border_radius=T.RADIUS_MD,
            bgcolor=tokens_m["SURFACE"],
            border=borda(1, tokens_m["BORDER"]),
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip="Lançamento por Voz (/voz)",
            on_click=lambda _: ir_voz(page),
            content=ft.Icon(ft.Icons.MIC_NONE_ROUNDED, size=20, color=tokens_m["TEXT_MUTED"]),
        )

        btn_sininho_box_mobile = ft.Container(
            data="topbar_btn_sininho",
            width=36,
            height=36,
            border_radius=T.RADIUS_MD,
            bgcolor=tokens_m["SURFACE"],
            border=borda(1, tokens_m["BORDER"]),
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip="Central de Notificações (Para Aprovar e Avisos)",
            on_click=_abrir_inbox,
            content=icon_bell_mobile,
        )
        btn_sininho.width = 36
        btn_sininho.height = 36
        btn_sininho.clip_behavior = ft.ClipBehavior.NONE
        btn_sininho.controls = [btn_sininho_box_mobile, badge_inbox]

        # Top Bar Mobile compacta: exatamente os 5 elementos em 1 linha sem overflow (360px+)
        top_bar_mobile = ft.Container(
            data="topbar_mobile",
            bgcolor=tokens_m["BG"],
            border=ft.Border(bottom=ft.BorderSide(1, T.cor_com_opacidade(tokens_m["BORDER"], 0.6))),
            padding=pad(h=12, v=10),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[btn_hamburguer_ou_voltar, seletor_perfil_mobile],
                    ),
                    seletor_mes_mobile,
                    ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[btn_mic_stitch, btn_sininho],
                    ),
                ],
            ),
        )

        # 3. Bottom Navigation Bar Stitch (4 abas + FAB central circular verde)
        fab = ft.FloatingActionButton(
            data="bottom_fab_novo_lancamento",
            icon=ft.Icons.ADD_ROUNDED,
            foreground_color=tokens_m["ON_PRIMARY"],
            bgcolor=tokens_m["PRIMARY"],
            shape=ft.CircleBorder(),
            tooltip="Novo Lançamento",
            on_click=_abrir_novo_lancamento,
        )

        notch_shape = ft.CircularRectangleNotchShape()

        def _tab_bottom(rota: str, icone_ativo, icone_inativo, label: str) -> ft.Container:
            ativo = (rota_ativa == rota) or (
                rota != ROTA_DASHBOARD and str(rota_efetiva or "").startswith(rota + "/")
            )
            cor = tokens_m["PRIMARY"] if ativo else tokens_m["TEXT_MUTED"]
            return ft.Container(
                data=f"bottom_tab_{label.lower()}",
                expand=1,
                padding=pad(v=4),
                ink=True,
                border_radius=T.RADIUS_SM,
                on_click=lambda _, r=rota: navegar(page, r) if rota_efetiva != r else None,
                content=ft.Column(
                    spacing=2,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    alignment=ft.MainAxisAlignment.CENTER,
                    tight=True,
                    controls=[
                        ft.Icon(icone_ativo if ativo else icone_inativo, size=20, color=cor),
                        ft.Text(
                            label,
                            size=10.5,
                            weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                            color=cor,
                            max_lines=1,
                        ),
                    ],
                ),
            )

        bottom_appbar = ft.BottomAppBar(
            bgcolor=tokens_m["SURFACE"],
            shape=notch_shape,
            height=64,
            padding=pad(h=6, v=4),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_AROUND,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    _tab_bottom(ROTA_DASHBOARD, ft.Icons.HOME_ROUNDED, ft.Icons.HOME_OUTLINED, "Início"),
                    _tab_bottom(ROTA_CARTOES, ft.Icons.CREDIT_CARD_ROUNDED, ft.Icons.CREDIT_CARD_OUTLINED, "Cartões"),
                    ft.Container(width=56),  # Espaço centralizado para o FAB elevado
                    _tab_bottom(ROTA_CALENDARIO, ft.Icons.CALENDAR_TODAY_ROUNDED, ft.Icons.CALENDAR_TODAY_OUTLINED, "Calendário"),
                    _tab_bottom(ROTA_RELATORIOS, ft.Icons.BAR_CHART_ROUNDED, ft.Icons.BAR_CHART_OUTLINED, "Relatórios"),
                ],
            ),
        )

        area_conteudo.bgcolor = tokens_m["BG"]
        area_conteudo.padding = pad(left=16, right=16, top=12, bottom=0)
        if isinstance(area_conteudo.content, ft.Column):
            area_conteudo.content.controls.append(ft.Container(height=96))

        controles_mobile: list[ft.Control] = [top_bar_mobile]
        if barra_demo_mobile is not None:
            controles_mobile.append(barra_demo_mobile)
        controles_mobile.append(area_conteudo)

        view_mobile = ft.View(
            route=rota_efetiva,
            can_pop=pode_voltar,
            bgcolor=tokens_m["BG"],
            padding=0,
            drawer=None,
            bottom_appbar=bottom_appbar,
            floating_action_button=fab,
            floating_action_button_location=ft.FloatingActionButtonLocation.CENTER_DOCKED,
            controls=[
                ft.Column(
                    expand=True,
                    spacing=0,
                    controls=controles_mobile,
                )
            ],
        )
        view_mobile._dembase_mobile_drawer = drawer
        return view_mobile



    else:

        # ================== LAYOUT DESKTOP ==================

        W_EXPANDED  = 230

        W_COLLAPSED = 68



        textos_colapsaveis: list[ft.Control] = []

        nav_containers: list[tuple[ft.Container, str]] = []



        def _nav_item(rota: str, icone, label: str) -> ft.Container:

            ativo = rota == rota_ativa

            cor_icone = T.PRIMARY if ativo else T.TEXT_MUTED

            cor_bg    = T.cor_com_opacidade(T.PRIMARY, 0.09) if ativo else "transparent"

            cor_texto = T.TEXT_PRIMARY if ativo else T.TEXT_MUTED



            async def _on_click(_):

                if rota == ROTA_AUTH:

                    try:

                        db.fazer_logout()

                        await storage.limpar_sessao_autenticada(page)

                        session_clear(page)

                    except Exception:

                        pass

                    await ajustar_janela_login(page)

                    navegar(page, rota)

                    return

                if rota == ROTA_LANCAMENTO:

                    await _abrir_novo_lancamento()

                    return

                navegar(page, rota)



            txt_item = ft.Text(

                label,

                color=cor_texto,

                size=14,

                weight=ft.FontWeight.W_500 if ativo else ft.FontWeight.NORMAL,

                visible=_sidebar_expandida,

            )

            textos_colapsaveis.append(txt_item)



            c = ft.Container(

                content=ft.Row(

                    spacing=12,

                    controls=[

                        ft.Icon(icone, color=cor_icone, size=20),

                        txt_item,

                    ],

                ),

                bgcolor=cor_bg,

                padding=pad(h=12, v=10),

                border_radius=8,

                on_click=_on_click,

                tooltip=label if not _sidebar_expandida else None,

            )

            nav_containers.append((c, label))

            return c



        lista_nav = ft.Column(

            spacing=4,

            controls=[_nav_item(i["rota"], i["icone"], i["label"]) for i in _NAV_ITEMS],

        )



        sidebar = ft.Container(

            width=W_EXPANDED if _sidebar_expandida else W_COLLAPSED,

            bgcolor=T.SURFACE,

            padding=pad(h=14, v=14),

            animate=ft.Animation(200, "decelerate"),

            content=ft.Column(

                expand=True,

                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,

                controls=[

                    lista_nav,

                    ft.Column(spacing=4, controls=[

                        _nav_item(ROTA_CONFIG, ft.Icons.SETTINGS_ROUNDED, "Configurações"),

                        _nav_item(ROTA_AUTH, ft.Icons.LOGOUT_ROUNDED, "Sair"),

                    ]),

                ],

            ),

        )



        def _toggle_sidebar(_=None):

            global _sidebar_expandida

            _sidebar_expandida = not _sidebar_expandida



            sidebar.width = W_EXPANDED if _sidebar_expandida else W_COLLAPSED



            for ctrl in textos_colapsaveis:

                ctrl.visible = _sidebar_expandida



            for container, label in nav_containers:

                container.tooltip = label if not _sidebar_expandida else None



            btn_toggle.icon = ft.Icons.MENU_OPEN_ROUNDED if _sidebar_expandida else ft.Icons.MENU_ROUNDED

            btn_toggle.icon_color = T.PRIMARY if _sidebar_expandida else T.TEXT_MUTED

            btn_toggle.tooltip = "Recolher menu lateral" if _sidebar_expandida else "Expandir menu lateral"



            page.update()



        btn_toggle = ft.IconButton(

            icon=ft.Icons.MENU_OPEN_ROUNDED if _sidebar_expandida else ft.Icons.MENU_ROUNDED,

            icon_color=T.PRIMARY if _sidebar_expandida else T.TEXT_MUTED,

            icon_size=20,

            tooltip="Recolher menu lateral" if _sidebar_expandida else "Expandir menu lateral",

            on_click=_toggle_sidebar,

        )



        brand_topo = ft.Container(

            padding=pad(h=6, v=4),

            border_radius=10,

            ink=True,

            tooltip="Ir para a Tela Inicial (Dashboard)",

            on_click=lambda _: navegar(page, ROTA_DASHBOARD) if rota_ativa != ROTA_DASHBOARD else None,

            content=ft.Row(

                spacing=10,

                tight=True,

                vertical_alignment=ft.CrossAxisAlignment.CENTER,

                controls=[

                    ft.Container(

                        content=ft.Icon(ft.Icons.AUTO_GRAPH_ROUNDED, color=ft.Colors.WHITE, size=20),

                        bgcolor=T.PRIMARY,

                        border_radius=8,

                        padding=pad(all_=6),

                    ),

                    ft.Text(

                        "DemBase",

                        color=T.TEXT_PRIMARY,

                        size=18,

                        weight=ft.FontWeight.BOLD,

                    ),

                ],

            ),

        )



        titulo_header = titulo or next((i["label"] for i in _NAV_ITEMS if i["rota"] == rota_ativa), "Dashboard")

        controles_esq_header: list[ft.Control] = [

            brand_topo,

            btn_toggle,

            ft.Container(width=1, height=22, bgcolor=T.BORDER),

        ]

        if mostrar_voltar:

            controles_esq_header.append(

                ft.IconButton(

                    icon=ft.Icons.ARROW_BACK_ROUNDED,

                    icon_color=T.PRIMARY,

                    icon_size=20,

                    tooltip="Voltar",

                    on_click=lambda _: voltar(page),

                )

            )

        controles_esq_header.append(

            ft.Text(

                titulo_header,

                color=T.TEXT_PRIMARY,

                size=15.5,

                weight=ft.FontWeight.W_600,

            )

        )



        header = ft.Container(

            height=64,

            bgcolor=T.SURFACE,

            border=borda_bottom(),

            padding=pad(h=20, v=0),

            content=ft.Row(

                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,

                vertical_alignment=ft.CrossAxisAlignment.CENTER,

                controls=[

                    ft.Row(spacing=8, controls=controles_esq_header),

                    ft.Row(spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=[

                        *([badge_demo_desktop] if badge_demo_desktop is not None else []),

                        seletor_perfil,

                        seletor_mes,

                        btn_sininho,

                        btn_mic_voz,

                        ft.FilledButton(

                            content=ft.Row(

                                spacing=6,

                                tight=True,

                                controls=[

                                    ft.Icon(ft.Icons.ADD_ROUNDED, color=T.ON_PRIMARY, size=18),

                                    ft.Text("Novo", color=T.ON_PRIMARY, size=13, weight=ft.FontWeight.W_600),

                                ],

                            ),

                            on_click=_abrir_novo_lancamento,

                            style=ft.ButtonStyle(

                                bgcolor=T.PRIMARY,

                                overlay_color=T.PRIMARY_DARK,

                                shape=ft.RoundedRectangleBorder(radius=8),

                                padding=pad(h=14, v=10),

                            ),

                        ),

                    ]),

                ],

            ),

        )



        return ft.View(

            route=rota_efetiva,

            can_pop=pode_voltar,

            bgcolor=T.BG,

            padding=0,

            controls=[

                ft.Column(

                    expand=True,

                    spacing=0,

                    controls=[

                        header,

                        ft.Row(

                            expand=True,

                            spacing=0,

                            controls=[

                                sidebar,

                                ft.VerticalDivider(width=1, color=T.BORDER),

                                area_conteudo,

                            ],

                        ),

                    ],

                )

            ],

        )





def placeholder_view(titulo: str, descricao: str, icone) -> ft.Column:

    return ft.Column(

        horizontal_alignment=ft.CrossAxisAlignment.CENTER,

        alignment=ft.MainAxisAlignment.CENTER,

        expand=True,

        controls=[

            ft.Container(height=80),

            ft.Icon(icone, color=T.cor_com_opacidade(T.PRIMARY, 0.38), size=72),

            ft.Container(height=20),

            ft.Text(titulo, color=T.TEXT_PRIMARY, size=24, weight=ft.FontWeight.BOLD),

            ft.Container(height=8),

            ft.Text(descricao, color=T.TEXT_MUTED, size=14, text_align=ft.TextAlign.CENTER),

            ft.Container(height=24),

            ft.Container(

                content=ft.Text("Em construção", color=T.WARNING, size=12, weight=ft.FontWeight.W_600),

                bgcolor=T.cor_com_opacidade(T.WARNING, 0.13),

                border_radius=20,

                padding=pad(h=16, v=6),

                border=borda(1, T.cor_com_opacidade(T.WARNING, 0.25)),

            ),

        ],

    )

