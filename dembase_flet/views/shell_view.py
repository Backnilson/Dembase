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
import math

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
from core import security as _sec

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

ROTA_CONTAS_CARTOES = "/contas-cartoes"

ROTA_CAIXINHAS   = "/caixinhas"

ROTA_CATEGORIAS  = "/categorias"

ROTA_LANCAMENTO  = "/lancamento"

ROTA_ANALISES    = "/analises"

ROTA_CALENDARIO  = "/calendario"

ROTA_RELATORIOS  = "/relatorios"

ROTA_CONFIG      = "/configuracoes"
ROTA_POTES       = "/configuracoes?aba=potes"
ROTA_INVESTIMENTOS = "/investimentos"
ROTA_ONDAS       = "/ondas"



_NAV_ITEMS = [

    {"rota": ROTA_DASHBOARD,      "icone": ft.Icons.HOME_OUTLINED,            "icone_ativo": ft.Icons.HOME_ROUNDED,            "label": "Início"},
    {"rota": ROTA_CONTAS_CARTOES, "icone": ft.Icons.CREDIT_CARD_OUTLINED,     "icone_ativo": ft.Icons.CREDIT_CARD_ROUNDED,     "label": "Contas & Cartões"},
    {"rota": ROTA_CAIXINHAS,      "icone": ft.Icons.INVENTORY_2_OUTLINED,     "icone_ativo": ft.Icons.INVENTORY_2_ROUNDED,     "label": "DemBoxes"},
    {"rota": ROTA_INVESTIMENTOS,  "icone": ft.Icons.TRENDING_UP_ROUNDED,      "icone_ativo": ft.Icons.TRENDING_UP_ROUNDED,     "label": "Investimentos"},
    {"rota": ROTA_ONDAS,          "icone": ft.Icons.WAVES_ROUNDED,            "icone_ativo": ft.Icons.WAVES_ROUNDED,           "label": "Plano de Ondas"},
    {"rota": ROTA_ANALISES,       "icone": ft.Icons.CALENDAR_TODAY_OUTLINED,  "icone_ativo": ft.Icons.CALENDAR_TODAY_ROUNDED,  "label": "Análises"},
    {"rota": ROTA_RELATORIOS,     "icone": ft.Icons.BAR_CHART_ROUNDED,        "icone_ativo": ft.Icons.BAR_CHART_ROUNDED,       "label": "Relatórios"},

]

_TITULOS_ROTAS_DESKTOP: dict[str, str] = {
    ROTA_DASHBOARD:      "Início",
    ROTA_CAIXINHAS:      "DemBoxes",
    ROTA_ONDAS:          "Plano de Ondas",
    ROTA_CONTAS_CARTOES: "Contas & Cartões",
    ROTA_CONTAS:         "Contas & Cartões",
    ROTA_CARTOES:        "Contas & Cartões",
    ROTA_ANALISES:       "Análises",
    ROTA_CALENDARIO:     "Análises",
    ROTA_RELATORIOS:     "Relatórios & Auditoria",
    ROTA_CONFIG:         "Configurações",
    ROTA_CATEGORIAS:     "Categorias",
    ROTA_INVESTIMENTOS:  "Investimentos",
    "/cofre":            "Investimentos",
    "/notificacoes":     "Notificações",
    "/voz":              "Lançamento por Voz",
}


def resolver_titulo_topbar_desktop(
    rota_ativa: str,
    titulo: str | None = None,
    nome_curto: str = "Usuário",
) -> str:
    """Resolve dinamicamente o título da Top Bar Desktop conforme a rota ativa."""
    if titulo:
        return str(titulo)
    rota_limpa = str(rota_ativa or ROTA_DASHBOARD).split("?", 1)[0].rstrip("/") or ROTA_DASHBOARD
    if rota_limpa == ROTA_DASHBOARD:
        return f"Olá, {nome_curto}!"
    if rota_limpa in _TITULOS_ROTAS_DESKTOP:
        return _TITULOS_ROTAS_DESKTOP[rota_limpa]
    for prefixo, rotulo in _TITULOS_ROTAS_DESKTOP.items():
        if prefixo != ROTA_DASHBOARD and rota_limpa.startswith(prefixo + "/"):
            return rotulo
    return next((i["label"] for i in _NAV_ITEMS if i["rota"] == rota_limpa), "Início")



_MESES_PT = [

    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",

    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",

]



_MESES_CURTOS = [

    "Jan", "Fev", "Mar", "Abr", "Mai", "Jun",

    "Jul", "Ago", "Set", "Out", "Nov", "Dez",

]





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


def sincronizar_shell_privacidade(page: ft.Page) -> None:
    """Sincroniza o ícone do Olhinho de privacidade na Top Bar Desktop quando alterado externamente."""
    fn = getattr(page, "_shell_atualizar_privacidade", None)
    if callable(fn):
        try:
            fn()
        except Exception:
            pass





def is_mobile_contas_cartoes(page: ft.Page | None) -> bool:
    """
    Retorna True para telas abaixo de 1024px (Mobile/Tablet) na tela unificada
    Contas & Cartões, preservando intacto o Desktop (>= 1024px) e o breakpoint
    global MOBILE_BREAKPOINT = 768 das demais telas.
    """
    if is_mobile(page):
        return True
    raw_w = getattr(page, "width", None)
    if raw_w is None:
        return False
    try:
        largura = float(raw_w)
        return math.isfinite(largura) and 0 < largura < 1024.0
    except (TypeError, ValueError):
        return False


def aplicar_regra_sidebar_para_rota(page: ft.Page, rota_destino: str) -> bool:
    """
    Regra da Sidebar Principal Desktop:
      - Início (`/dashboard` ou `/`): expande automaticamente (`recolhida = False`)
      - Demais telas do menu: recolhe automaticamente (`recolhida = True`)
    """
    rota_limpa = str(rota_destino or "").split("?", 1)[0].rstrip("/") or ROTA_DASHBOARD
    if rota_limpa in (ROTA_DASHBOARD, "/"):
        return storage.salvar_sidebar_recolhida_sync(page, False)
    if rota_limpa in (ROTA_AUTH, ROTA_LANCAMENTO):
        return storage.obter_sidebar_recolhida(page)
    return storage.salvar_sidebar_recolhida_sync(page, True)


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
    on_privacy_change=None,
    on_refresh=None,
    on_hoje_click=None,
    on_novo_box_click=None,
    on_novo_aporte_click=None,
    subtitulo: str | None = None,
    mostrar_seletor_periodo: bool = True,
    overlay_conteudo: ft.Control | None = None,
    relatorios_periodo_text: ft.Text | None = None,
    on_relatorios_periodo_click=None,
    on_relatorios_export_click=None,
) -> ft.View:

    rota_efetiva = rota_view or rota_ativa

    pode_voltar = (rota_efetiva != ROTA_DASHBOARD and rota_efetiva != ROTA_AUTH) if can_pop is None else can_pop



    setup_responsive_resize(page)

    rota_limpa_shell = str(rota_efetiva or rota_ativa or "").split("?", 1)[0].rstrip("/") or ROTA_DASHBOARD
    eh_rota_cc = (not mostrar_voltar) and (
        rota_limpa_shell in (ROTA_CONTAS_CARTOES, ROTA_CONTAS, ROTA_CARTOES)
    )
    eh_rota_cal = (not mostrar_voltar) and (rota_limpa_shell in (ROTA_ANALISES, ROTA_CALENDARIO))
    eh_rota_caixinhas = (not mostrar_voltar) and (rota_limpa_shell == ROTA_CAIXINHAS)
    eh_rota_inv = (not mostrar_voltar) and (rota_limpa_shell in (ROTA_INVESTIMENTOS, "/cofre"))
    eh_rota_ondas = (not mostrar_voltar) and (rota_limpa_shell == ROTA_ONDAS)
    eh_rota_rel = (not mostrar_voltar) and (rota_limpa_shell == ROTA_RELATORIOS)
    eh_topbar_mobile_limpa = (
        eh_rota_cc or eh_rota_cal or eh_rota_caixinhas or eh_rota_inv or eh_rota_ondas or eh_rota_rel
    )
    mobile = is_mobile_contas_cartoes(page) if eh_topbar_mobile_limpa else is_mobile(page)
    extra_large = is_extra_large(page)
    tokens_m = T.obter_tokens_tema(page) if mobile else None
    tk_desk = T.get_desktop_tokens(page) if not mobile else None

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

    def _formatar_subtitulo_mes_ano() -> str:
        m = estado_p.get("mes") or date.today().month
        a = estado_p.get("ano") or date.today().year
        if isinstance(m, int) and 1 <= m <= 12:
            return f"{_MESES_PT[m - 1]} de {a}"
        return f"{m}/{a}"

    def _formatar_subtitulo_mes_ano_mobile() -> str:
        m = estado_p.get("mes") or date.today().month
        a = estado_p.get("ano") or date.today().year
        if isinstance(m, int) and 1 <= m <= 12:
            return f"{_MESES_PT[m - 1]} {a}"
        return f"{m}/{a}"

    _label_periodo_inicial = _formatar_label_periodo()
    txt_mes_ano = ft.Text(

        _label_periodo_inicial,

        color=tokens_m["TEXT_PRIMARY"] if mobile else tk_desk["on_surface"],

        size=12 if mobile else 12.5,

        weight=ft.FontWeight.W_600 if mobile else ft.FontWeight.W_500,

        max_lines=1,

        overflow=ft.TextOverflow.ELLIPSIS,

        width=(76 if (mobile and len(_label_periodo_inicial) > 9) else None),

    )

    subtitulo_fixo_desktop = str(subtitulo).strip() if subtitulo else None
    txt_subtitulo_desktop = (
        ft.Text(
            subtitulo_fixo_desktop or _formatar_subtitulo_mes_ano(),
            data="desktop_topbar_subtitle",
            color=tk_desk["on_surface_variant"],
            size=12,
            weight=ft.FontWeight.W_400,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
        if not mobile
        else None
    )

    txt_subtitulo_mobile_cc = (
        ft.Text(
            _formatar_subtitulo_mes_ano_mobile(),
            data="mobile_topbar_subtitle",
            color=tokens_m["TEXT_MUTED"],
            size=12,
            weight=ft.FontWeight.W_400,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
        if (mobile and eh_rota_cc)
        else None
    )



    def _atualizar_label_periodo_externo():

        est_atual = obter_estado_periodo_atual(page)

        estado_p.update(est_atual)

        novo_lbl = _formatar_label_periodo()
        txt_mes_ano.value = novo_lbl
        if mobile:
            txt_mes_ano.width = 76 if len(novo_lbl) > 9 else None
            if txt_subtitulo_mobile_cc is not None:
                txt_subtitulo_mobile_cc.value = _formatar_subtitulo_mes_ano_mobile()
        elif txt_subtitulo_desktop is not None and not subtitulo_fixo_desktop:
            txt_subtitulo_desktop.value = _formatar_subtitulo_mes_ano()

        try:

            txt_mes_ano.update()
            if txt_subtitulo_desktop is not None and not subtitulo_fixo_desktop:
                txt_subtitulo_desktop.update()
            if txt_subtitulo_mobile_cc is not None:
                txt_subtitulo_mobile_cc.update()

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
            if txt_subtitulo_mobile_cc is not None:
                txt_subtitulo_mobile_cc.value = _formatar_subtitulo_mes_ano_mobile()
        elif txt_subtitulo_desktop is not None and not subtitulo_fixo_desktop:
            txt_subtitulo_desktop.value = _formatar_subtitulo_mes_ano()

        # Atualiza localmente os labels do cabeçalho sem disparar page.update() global antes do callback
        atualizou_local = False
        for ctrl_lbl in (txt_mes_ano, txt_subtitulo_mobile_cc, txt_subtitulo_desktop):
            if ctrl_lbl is None:
                continue
            try:
                if getattr(ctrl_lbl, "page", None) is not None:
                    ctrl_lbl.update()
                    atualizou_local = True
            except Exception:
                pass
        if not atualizou_local:
            try:
                page.update()
            except Exception:
                pass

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
                print(f"[ShellView] Erro ao sair de /trabalho para dashboard: {_sec.sanitizar_mensagem_log(ex)}")
            return
        if callable(on_perfil_change):
            try:
                on_perfil_change(novo_membro_id)
            except Exception as ex:
                print(f"[ShellView] Erro no on_perfil_change: {_sec.sanitizar_mensagem_log(ex)}")
        elif callable(on_periodo_change):
            try:
                on_periodo_change(
                    estado_p["data_inicio"].isoformat(),
                    estado_p["data_fim"].isoformat(),
                    estado_p["mes"],
                    estado_p["ano"],
                )
            except Exception as ex:
                print(f"[ShellView] Erro ao recarregar periodo apos troca de perfil: {_sec.sanitizar_mensagem_log(ex)}")
        else:
            try:
                navegar(page, rota_efetiva)
            except Exception as ex:
                print(f"[ShellView] Erro ao navegar apos troca de perfil: {_sec.sanitizar_mensagem_log(ex)}")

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
        try:
            from services.dashboard_service import invalidate_dashboard_cache
            invalidate_dashboard_cache(page)
        except Exception:
            pass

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
        color=(
            ("#FFFFFF" if not tokens_m["IS_DARK"] else tokens_m["ON_SECONDARY"])
            if (mobile and eh_topbar_mobile_limpa)
            else (tokens_m["ON_SECONDARY"] if mobile else tk_desk["on_secondary"])
        ),
        text_align=ft.TextAlign.CENTER,
    )
    badge_inbox = ft.Container(
        content=txt_badge_inbox,
        bgcolor=tokens_m["SECONDARY"] if mobile else tk_desk["secondary"],
        border_radius=10,
        padding=pad(h=4, v=1),
        alignment=ft.Alignment(0, 0),
        right=-3,
        top=-3,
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

    icon_bell_desktop = (
        ft.Icon(
            ft.Icons.NOTIFICATIONS_OUTLINED,
            color=tk_desk["on_surface_variant"],
            size=20,
        )
        if not mobile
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
            elif icon_bell_desktop is not None:
                icon_bell_desktop.icon = ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED
                icon_bell_desktop.color = tk_desk["primary"]
        else:
            txt_badge_inbox.value = "0"
            badge_inbox.visible = False
            if mobile and icon_bell_mobile is not None:
                icon_bell_mobile.icon = ft.Icons.NOTIFICATIONS_NONE_ROUNDED
                icon_bell_mobile.color = tokens_m["TEXT_MUTED"]
            elif icon_bell_desktop is not None:
                icon_bell_desktop.icon = ft.Icons.NOTIFICATIONS_OUTLINED
                icon_bell_desktop.color = tk_desk["on_surface_variant"]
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
        try:
            from services.dashboard_service import invalidate_dashboard_cache
            invalidate_dashboard_cache(page)
        except Exception:
            pass
        if callable(on_lancamento_saved):
            try:
                on_lancamento_saved()
            except Exception:
                pass

    async def _abrir_inbox(_=None):
        if mobile or is_mobile(page):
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
        try:
            from services.dashboard_service import invalidate_dashboard_cache
            invalidate_dashboard_cache(page)
        except Exception:
            pass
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
                    est_novo["mes"],
                    est_novo["ano"],
                )
                return
            except Exception as ex_demo:
                print(f"[ShellView] Aviso ao recarregar período após {acao} demo: {_sec.sanitizar_mensagem_log(ex_demo)}")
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
            from core import auth_flow
            await auth_flow.realizar_logout_completo(page)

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

        def _abrir_seletor_perfil_drawer():
            if seletor_perfil_mobile is not None and callable(getattr(seletor_perfil_mobile, "on_click", None)):
                seletor_perfil_mobile.on_click(None)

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
            rota_ativa=rota_efetiva,
            obter_perfil_ativo=lambda: obter_visao_membro_atual(page),
            on_trocar_perfil=_abrir_seletor_perfil_drawer,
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

        if eh_topbar_mobile_limpa:
            # Top Bar Mobile limpa (2 linhas enxutas — Dark & Light Stitch: Contas & Cartões / Calendário / DemBoxes / Investimentos / Plano de Ondas / Relatórios)
            sz_btn_top = 32 if (eh_rota_cal or eh_rota_caixinhas or eh_rota_inv or eh_rota_ondas or eh_rota_rel) else 34
            rad_btn_top = T.RADIUS_MD if (eh_rota_cal or eh_rota_caixinhas or eh_rota_inv or eh_rota_ondas or eh_rota_rel) else T.RADIUS_SM
            eh_dark_m = bool(tokens_m["IS_DARK"])
            cor_btn_top_bg = "#F8FAFC" if ((eh_rota_inv or eh_rota_ondas or eh_rota_rel) and not eh_dark_m) else tokens_m["SURFACE"]
            priv_m_init = storage.obter_modo_privacidade(page)
            icon_priv_mobile = ft.Icon(
                ft.Icons.VISIBILITY_OFF_OUTLINED if priv_m_init else ft.Icons.VISIBILITY_OUTLINED,
                color=tokens_m["PRIMARY"] if priv_m_init else tokens_m["TEXT_MUTED"],
                size=18,
            )

            def _atualizar_icone_privacidade_mobile():
                oculto_atual = storage.obter_modo_privacidade(page)
                icon_priv_mobile.icon = (
                    ft.Icons.VISIBILITY_OFF_OUTLINED
                    if oculto_atual
                    else ft.Icons.VISIBILITY_OUTLINED
                )
                icon_priv_mobile.color = (
                    tokens_m["PRIMARY"] if oculto_atual else tokens_m["TEXT_MUTED"]
                )
                btn_privacidade_mobile.tooltip = (
                    "Exibir valores" if oculto_atual else "Ocultar valores"
                )
                try:
                    btn_privacidade_mobile.update()
                except Exception:
                    try:
                        page.update()
                    except Exception:
                        pass

            page._shell_atualizar_privacidade = _atualizar_icone_privacidade_mobile

            def _ao_clicar_privacidade_mobile(_=None):
                novo_oculto = storage.alternar_modo_privacidade(page)
                _atualizar_icone_privacidade_mobile()
                if callable(on_privacy_change):
                    try:
                        on_privacy_change(novo_oculto)
                        return
                    except TypeError:
                        on_privacy_change()
                        return
                    except Exception as ex_pm:
                        print(f"[ShellView] Erro em on_privacy_change mobile: {_sec.sanitizar_mensagem_log(ex_pm)}")
                hook_m = getattr(page, "_shell_on_privacy_change", None)
                if callable(hook_m):
                    try:
                        hook_m(novo_oculto)
                        return
                    except TypeError:
                        hook_m()
                        return
                    except Exception as ex_hm:
                        print(f"[ShellView] Erro em _shell_on_privacy_change mobile: {_sec.sanitizar_mensagem_log(ex_hm)}")
                from core.router import reconstruir_rota_atual
                reconstruir_rota_atual(page)

            btn_privacidade_mobile = ft.Container(
                data="mobile_btn_privacidade",
                width=sz_btn_top,
                height=sz_btn_top,
                border_radius=rad_btn_top,
                bgcolor=cor_btn_top_bg,
                border=borda(1, tokens_m["BORDER"]),
                alignment=ft.Alignment(0, 0),
                ink=True,
                tooltip="Exibir valores" if priv_m_init else "Ocultar valores",
                on_click=_ao_clicar_privacidade_mobile,
                content=icon_priv_mobile,
            )

            async def _ao_alternar_tema_mobile(_=None):
                await T.alternar_tema_sessao(page)

            btn_tema_mobile = ft.Container(
                data="mobile_btn_tema",
                width=sz_btn_top,
                height=sz_btn_top,
                border_radius=rad_btn_top,
                bgcolor=cor_btn_top_bg,
                border=borda(1, tokens_m["BORDER"]),
                alignment=ft.Alignment(0, 0),
                ink=True,
                tooltip="Alternar para tema claro" if eh_dark_m else "Alternar para tema escuro",
                on_click=_ao_alternar_tema_mobile,
                content=ft.Icon(
                    ft.Icons.LIGHT_MODE_OUTLINED if eh_dark_m else ft.Icons.DARK_MODE_OUTLINED,
                    color=tokens_m["TEXT_MUTED"],
                    size=18,
                ),
            )

            if (eh_rota_cal or eh_rota_caixinhas or eh_rota_inv or eh_rota_ondas or eh_rota_rel) and icon_bell_mobile is not None:
                icon_bell_mobile.size = 18
            btn_sininho_box_mobile.bgcolor = cor_btn_top_bg
            btn_sininho_box_mobile.width = sz_btn_top
            btn_sininho_box_mobile.height = sz_btn_top
            btn_sininho_box_mobile.border_radius = rad_btn_top
            btn_sininho.width = sz_btn_top
            btn_sininho.height = sz_btn_top

            logo_mobile_cc = ft.Container(
                data="mobile_topbar_logo",
                width=32,
                height=32,
                border_radius=rad_btn_top,
                clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                alignment=ft.Alignment(0, 0),
                content=ft.Image(
                    src="icons/icon-192.png",
                    width=32,
                    height=32,
                    fit=ft.BoxFit.CONTAIN,
                    border_radius=rad_btn_top,
                ),
            )

            titulo_padrao_topbar = (
                "Análises"
                if eh_rota_cal
                else (
                    "DemBoxes"
                    if eh_rota_caixinhas
                    else (
                        "Investimentos"
                        if eh_rota_inv
                        else (
                            "Plano de Ondas"
                            if eh_rota_ondas
                            else ("Relatórios" if eh_rota_rel else "Contas & Cartões")
                        )
                    )
                )
            )
            controles_titulo_topbar: list[ft.Control] = [
                ft.Text(
                    titulo or titulo_padrao_topbar,
                    data="mobile_topbar_title",
                    size=16,
                    weight=ft.FontWeight.W_600,
                    color=tokens_m["TEXT_PRIMARY"],
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
            ]
            if txt_subtitulo_mobile_cc is not None:
                controles_titulo_topbar.append(txt_subtitulo_mobile_cc)

            linha1_topbar_cc = ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    ft.Row(
                        spacing=10,
                        expand=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            logo_mobile_cc,
                            ft.Column(
                                spacing=0,
                                tight=True,
                                expand=True,
                                controls=controles_titulo_topbar,
                            ),
                        ],
                    ),
                    ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[btn_privacidade_mobile, btn_tema_mobile, btn_sininho],
                    ),
                ],
            )

            seletor_mes_cc_mobile = ft.Container(
                data="topbar_seletor_mes_mobile_cc",
                height=32,
                bgcolor=cor_btn_top_bg,
                border=borda(1, tokens_m["BORDER"]),
                border_radius=T.RADIUS_FULL,
                padding=pad(h=4, v=0),
                alignment=None if (eh_rota_inv or eh_rota_ondas) else ft.Alignment(0, 0),
                content=ft.Row(
                    height=32 if (eh_rota_inv or eh_rota_ondas) else None,
                    spacing=2,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(
                            data="mobile_mes_anterior",
                            width=24,
                            height=24,
                            border_radius=T.RADIUS_FULL,
                            alignment=ft.Alignment(0, 0),
                            ink=True,
                            tooltip="Mês anterior",
                            on_click=lambda _: _passo_periodo(-1),
                            content=ft.Icon(
                                ft.Icons.CHEVRON_LEFT_ROUNDED,
                                color=tokens_m["TEXT_MUTED"],
                                size=16,
                            ),
                        ),
                        ft.Container(
                            data="mobile_mes_label",
                            padding=pad(h=6, v=2),
                            border_radius=T.RADIUS_FULL,
                            ink=True,
                            tooltip="Selecionar mês ou período",
                            on_click=_abrir_modal_periodo,
                            content=txt_mes_ano,
                        ),
                        ft.Container(
                            data="mobile_mes_proximo",
                            width=24,
                            height=24,
                            border_radius=T.RADIUS_FULL,
                            alignment=ft.Alignment(0, 0),
                            ink=True,
                            tooltip="Próximo mês",
                            on_click=lambda _: _passo_periodo(1),
                            content=ft.Icon(
                                ft.Icons.CHEVRON_RIGHT_ROUNDED,
                                color=tokens_m["TEXT_MUTED"],
                                size=16,
                            ),
                        ),
                    ],
                ),
            )

            if eh_rota_cal:
                def _ao_clicar_hoje_mobile(_=None):
                    hoje_atual = date.today()
                    ult_dia = calendar.monthrange(hoje_atual.year, hoje_atual.month)[1]
                    estado_p["modo"] = "mes"
                    estado_p["mes"] = hoje_atual.month
                    estado_p["ano"] = hoje_atual.year
                    estado_p["data_inicio"] = date(hoje_atual.year, hoje_atual.month, 1)
                    estado_p["data_fim"] = date(hoje_atual.year, hoje_atual.month, ult_dia)
                    _persistir_estado_periodo(page, estado_p)
                    novo_lbl = _formatar_label_periodo()
                    txt_mes_ano.value = novo_lbl
                    txt_mes_ano.width = 76 if len(novo_lbl) > 9 else None
                    try:
                        page.update()
                    except Exception:
                        pass
                    if callable(on_hoje_click):
                        try:
                            on_hoje_click(hoje_atual)
                        except TypeError:
                            on_hoje_click()
                    elif callable(on_periodo_change):
                        on_periodo_change(
                            estado_p["data_inicio"].isoformat(),
                            estado_p["data_fim"].isoformat(),
                            estado_p["mes"],
                            estado_p["ano"],
                        )

                btn_hoje_mobile = ft.Container(
                    data="mobile_btn_hoje",
                    height=32,
                    padding=pad(h=10, v=0),
                    bgcolor=tokens_m["SURFACE"],
                    border=borda(1, tokens_m["BORDER"]),
                    border_radius=T.RADIUS_FULL,
                    alignment=ft.Alignment(0, 0),
                    ink=True,
                    tooltip="Voltar para o mês atual e selecionar hoje",
                    on_click=_ao_clicar_hoje_mobile,
                    content=ft.Text(
                        "Hoje",
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color=tokens_m["PRIMARY"] if eh_dark_m else tokens_m["ON_PRIMARY_CONTAINER"],
                        max_lines=1,
                    ),
                )

                direita_linha2_topbar: ft.Control = ft.Row(
                    spacing=6,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[seletor_mes_cc_mobile, btn_hoje_mobile],
                )
            elif eh_rota_caixinhas:
                btn_novo_box_mobile = ft.Container(
                    data="mobile_btn_novo_box",
                    height=32,
                    padding=pad(h=10, v=0),
                    bgcolor="#10B981" if eh_dark_m else "#047857",
                    border_radius=T.RADIUS_FULL,
                    alignment=ft.Alignment(0, 0),
                    ink=True,
                    tooltip="Criar novo DemBox",
                    on_click=(lambda _: on_novo_box_click()) if callable(on_novo_box_click) else None,
                    content=ft.Text(
                        "+ Novo Box",
                        size=11,
                        weight=ft.FontWeight.W_600,
                        color="#052E1E" if eh_dark_m else "#FFFFFF",
                        max_lines=1,
                    ),
                )
                direita_linha2_topbar = ft.Row(
                    spacing=6,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[seletor_mes_cc_mobile, btn_novo_box_mobile],
                )
            elif eh_rota_inv:
                if isinstance(seletor_perfil_mobile, ft.Container):
                    seletor_perfil_mobile.alignment = None
                    seletor_perfil_mobile.height = 32
                    seletor_perfil_mobile.bgcolor = cor_btn_top_bg
                    if isinstance(seletor_perfil_mobile.content, ft.Row):
                        seletor_perfil_mobile.content.height = 32
                badge_inbox.alignment = None
                cor_fg_aporte = "#052E1E" if eh_dark_m else "#FFFFFF"
                btn_novo_aporte_mobile = ft.Container(
                    data="mobile_btn_novo_aporte",
                    height=32,
                    padding=pad(h=11, v=0),
                    bgcolor="#10B981" if eh_dark_m else "#047857",
                    border_radius=T.RADIUS_FULL,
                    ink=True,
                    tooltip="Registrar novo aporte no cofre",
                    on_click=(lambda _: on_novo_aporte_click()) if callable(on_novo_aporte_click) else None,
                    content=ft.Row(
                        height=32,
                        spacing=4,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(
                                ft.Icons.ADD_ROUNDED,
                                size=15,
                                color=cor_fg_aporte,
                            ),
                            ft.Text(
                                "Aporte",
                                size=12,
                                weight=ft.FontWeight.W_600,
                                color=cor_fg_aporte,
                                no_wrap=True,
                            ),
                        ],
                    ),
                )
                direita_linha2_topbar = ft.Row(
                    spacing=6,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[seletor_mes_cc_mobile, btn_novo_aporte_mobile],
                )
            elif eh_rota_ondas:
                if isinstance(seletor_perfil_mobile, ft.Container):
                    seletor_perfil_mobile.alignment = None
                    seletor_perfil_mobile.height = 32
                    seletor_perfil_mobile.bgcolor = cor_btn_top_bg
                    if isinstance(seletor_perfil_mobile.content, ft.Row):
                        seletor_perfil_mobile.content.height = 32
                badge_inbox.alignment = None
                direita_linha2_topbar = seletor_mes_cc_mobile
            elif eh_rota_rel:
                if isinstance(seletor_perfil_mobile, ft.Container):
                    seletor_perfil_mobile.alignment = None
                    seletor_perfil_mobile.height = 32
                    seletor_perfil_mobile.bgcolor = cor_btn_top_bg
                    if isinstance(seletor_perfil_mobile.content, ft.Row):
                        seletor_perfil_mobile.content.height = 32
                badge_inbox.alignment = None
                cor_acento_rel = "#10B981" if eh_dark_m else "#047857"
                if relatorios_periodo_text is not None:
                    ctrl_periodo_rel = relatorios_periodo_text
                else:
                    d_i_rel = estado_p.get("data_inicio")
                    d_f_rel = estado_p.get("data_fim")
                    if isinstance(d_i_rel, str):
                        try:
                            d_i_rel = date.fromisoformat(d_i_rel[:10])
                        except Exception:
                            d_i_rel = date.today()
                    if isinstance(d_f_rel, str):
                        try:
                            d_f_rel = date.fromisoformat(d_f_rel[:10])
                        except Exception:
                            d_f_rel = date.today()
                    if isinstance(d_i_rel, date) and isinstance(d_f_rel, date):
                        if d_i_rel.year != d_f_rel.year:
                            lbl_rel_fallback = (
                                f"{d_i_rel.day:02d}/{d_i_rel.month:02d}/{d_i_rel.year % 100:02d}"
                                f" – {d_f_rel.day:02d}/{d_f_rel.month:02d}/{d_f_rel.year % 100:02d}"
                            )
                        else:
                            lbl_rel_fallback = (
                                f"{d_i_rel.day:02d}/{d_i_rel.month:02d} – {d_f_rel.day:02d}/{d_f_rel.month:02d}"
                            )
                    else:
                        lbl_rel_fallback = _formatar_label_periodo()
                    ctrl_periodo_rel = ft.Text(
                        lbl_rel_fallback,
                        size=11.5,
                        weight=ft.FontWeight.W_600,
                        color=tokens_m["TEXT_PRIMARY"],
                        no_wrap=True,
                    )

                btn_periodo_rel = ft.Container(
                    data="relatorios_btn_periodo",
                    height=32,
                    padding=pad(h=10, v=0),
                    bgcolor=cor_btn_top_bg,
                    border=borda(1, tokens_m["BORDER"]),
                    border_radius=T.RADIUS_FULL,
                    ink=True,
                    tooltip="Selecionar intervalo personalizado",
                    on_click=(
                        (lambda _: on_relatorios_periodo_click())
                        if callable(on_relatorios_periodo_click)
                        else _abrir_modal_periodo
                    ),
                    content=ft.Row(
                        height=32,
                        spacing=5,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(
                                ft.Icons.CALENDAR_TODAY_ROUNDED,
                                size=13,
                                color=cor_acento_rel,
                            ),
                            ctrl_periodo_rel,
                        ],
                    ),
                )
                btn_exportar_rel = ft.Container(
                    data="relatorios_mobile_btn_exportar",
                    height=32,
                    padding=pad(h=10, v=0),
                    bgcolor=cor_btn_top_bg,
                    border=borda(1, tokens_m["BORDER"]),
                    border_radius=T.RADIUS_FULL,
                    ink=True,
                    tooltip="Exportar relatório filtrado",
                    on_click=(
                        (lambda _: on_relatorios_export_click())
                        if callable(on_relatorios_export_click)
                        else None
                    ),
                    content=ft.Row(
                        height=32,
                        spacing=4,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(
                                ft.Icons.DOWNLOAD_ROUNDED,
                                size=14,
                                color=cor_acento_rel,
                            ),
                            ft.Text(
                                "Exportar",
                                size=11.5,
                                weight=ft.FontWeight.W_600,
                                color=tokens_m["TEXT_PRIMARY"],
                                no_wrap=True,
                            ),
                        ],
                    ),
                )
                direita_linha2_topbar = ft.Row(
                    spacing=6,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[btn_periodo_rel, btn_exportar_rel],
                )
            else:
                direita_linha2_topbar = seletor_mes_cc_mobile

            linha2_topbar_cc = ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=8,
                controls=[
                    seletor_perfil_mobile,
                    direita_linha2_topbar,
                ],
            )

            top_bar_mobile = ft.Container(
                data="topbar_mobile",
                bgcolor="#FFFFFF" if ((eh_rota_inv or eh_rota_ondas or eh_rota_rel) and not eh_dark_m) else tokens_m["BG"],
                border=ft.Border(
                    bottom=ft.BorderSide(
                        1,
                        "#E5E7EB"
                        if ((eh_rota_inv or eh_rota_ondas or eh_rota_rel) and not eh_dark_m)
                        else T.cor_com_opacidade(tokens_m["BORDER"], 0.7),
                    )
                ),
                padding=pad(left=16, right=16, top=12, bottom=8),
                content=ft.Column(
                    spacing=8,
                    tight=True,
                    controls=[linha1_topbar_cc, linha2_topbar_cc],
                ),
            )
        else:
            # Top Bar Mobile compacta: exatamente os 5 elementos em 1 linha sem overflow (360px+)
            controles_topbar_mobile_compacta: list[ft.Control] = [
                ft.Row(
                    spacing=6,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[btn_hamburguer_ou_voltar, seletor_perfil_mobile],
                ),
            ]
            if mostrar_seletor_periodo:
                controles_topbar_mobile_compacta.append(seletor_mes_mobile)
            controles_topbar_mobile_compacta.append(
                ft.Row(
                    spacing=6,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[btn_mic_stitch, btn_sininho],
                )
            )
            top_bar_mobile = ft.Container(
                data="topbar_mobile",
                bgcolor=tokens_m["BG"],
                border=ft.Border(bottom=ft.BorderSide(1, T.cor_com_opacidade(tokens_m["BORDER"], 0.6))),
                padding=pad(h=12, v=10),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=6,
                    controls=controles_topbar_mobile_compacta,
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

        eh_rota_inicio = rota_limpa_shell in (ROTA_DASHBOARD, "/")
        ativo_cartoes_nav = (
            rota_ativa in (ROTA_CARTOES, ROTA_CONTAS, ROTA_CONTAS_CARTOES)
            or rota_limpa_shell in (ROTA_CARTOES, ROTA_CONTAS, ROTA_CONTAS_CARTOES)
            or rota_limpa_shell.startswith("/cartoes/")
            or rota_limpa_shell.startswith("/contas/")
        )
        ativo_calendario_nav = (
            rota_ativa in (ROTA_ANALISES, ROTA_CALENDARIO)
            or rota_limpa_shell in (ROTA_ANALISES, ROTA_CALENDARIO)
            or rota_limpa_shell.startswith(ROTA_ANALISES + "/")
            or rota_limpa_shell.startswith(ROTA_CALENDARIO + "/")
        )
        ativo_mais_nav = (not eh_rota_inicio) and (not ativo_cartoes_nav) and (not ativo_calendario_nav)

        def _tab_bottom(
            rota: str | None,
            icone_ativo,
            icone_inativo,
            label: str,
            *,
            on_click_custom=None,
            ativo_forcado: bool | None = None,
        ) -> ft.Container:
            if ativo_forcado is not None:
                ativo = ativo_forcado
            elif rota == ROTA_DASHBOARD:
                ativo = eh_rota_inicio
            elif rota in (ROTA_CARTOES, ROTA_CONTAS, ROTA_CONTAS_CARTOES):
                ativo = ativo_cartoes_nav
            elif rota in (ROTA_ANALISES, ROTA_CALENDARIO):
                ativo = ativo_calendario_nav
            elif rota is not None:
                ativo = (rota_ativa == rota) or (
                    rota != ROTA_DASHBOARD and rota_limpa_shell.startswith(rota + "/")
                )
            else:
                ativo = False
            cor = tokens_m["PRIMARY"] if ativo else tokens_m["TEXT_MUTED"]
            cor_lbl = (
                tokens_m["ON_PRIMARY_CONTAINER"]
                if (ativo and not tokens_m["IS_DARK"])
                else cor
            )
            click_handler = (
                on_click_custom
                if callable(on_click_custom)
                else (lambda _, r=rota: navegar(page, r) if (r and rota_efetiva != r) else None)
            )
            ctrl_tab = ft.Container(
                data=f"bottom_tab_{label.lower()}",
                expand=1,
                padding=pad(v=4),
                ink=True,
                border_radius=T.RADIUS_SM,
                on_click=click_handler,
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
                            color=cor_lbl,
                            max_lines=1,
                        ),
                    ],
                ),
            )
            if callable(on_click_custom):
                ctrl_tab._dembase_bypass_guard = True
            return ctrl_tab

        # Fonte Única de Verdade da Bottom Nav Mobile:
        # [Início] [Cartões] [+] [Análises] [Relatórios (na Home) | Mais (demais telas)]
        slot_extrema_direita = (
            _tab_bottom(
                ROTA_RELATORIOS,
                ft.Icons.BAR_CHART_ROUNDED,
                ft.Icons.BAR_CHART_OUTLINED,
                "Relatórios",
            )
            if eh_rota_inicio
            else _tab_bottom(
                None,
                ft.Icons.MENU,
                ft.Icons.MENU,
                "Mais",
                on_click_custom=_abrir_drawer_mobile,
                ativo_forcado=ativo_mais_nav,
            )
        )
        bottom_nav_controls = [
            _tab_bottom(ROTA_DASHBOARD, ft.Icons.HOME_ROUNDED, ft.Icons.HOME_OUTLINED, "Início"),
            _tab_bottom(ROTA_CARTOES, ft.Icons.CREDIT_CARD_ROUNDED, ft.Icons.CREDIT_CARD_OUTLINED, "Cartões"),
            ft.Container(width=56),  # Espaço centralizado para o FAB elevado
            _tab_bottom(ROTA_ANALISES, ft.Icons.CALENDAR_TODAY_ROUNDED, ft.Icons.CALENDAR_TODAY_OUTLINED, "Análises"),
            slot_extrema_direita,
        ]

        bottom_appbar = ft.BottomAppBar(
            bgcolor=tokens_m["SURFACE"],
            shape=notch_shape,
            height=64,
            padding=pad(h=6, v=4),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_AROUND,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=bottom_nav_controls,
            ),
        )

        area_conteudo.bgcolor = tokens_m["BG"]
        if eh_rota_caixinhas or eh_rota_inv or eh_rota_ondas or eh_rota_rel:
            # DemBoxes / Investimentos / Plano de Ondas / Relatórios Mobile: oculta barra de rolagem visual (padrão app nativo) e mantém
            # padding horizontal interno ao scroll para jamais sobrepor subtotais à direita.
            area_conteudo.padding = pad(all_=0)
            if isinstance(area_conteudo.content, ft.Column):
                area_conteudo.content.scroll = ft.ScrollMode.HIDDEN
                area_conteudo.content.controls = [
                    ft.Container(
                        data=(
                            "demboxes_mobile_scroll_padding"
                            if eh_rota_caixinhas
                            else (
                                "investimentos_mobile_scroll_padding"
                                if eh_rota_inv
                                else (
                                    "ondas_mobile_scroll_padding"
                                    if eh_rota_ondas
                                    else "relatorios_mobile_scroll_padding"
                                )
                            )
                        ),
                        padding=pad(
                            left=16,
                            right=16,
                            top=10 if (eh_rota_inv or eh_rota_ondas or eh_rota_rel) else 12,
                            bottom=112 if (eh_rota_inv or eh_rota_ondas or eh_rota_rel) else 0,
                        ),
                        content=ctrl_filho,
                    )
                    for ctrl_filho in area_conteudo.content.controls
                ]
        else:
            area_conteudo.padding = pad(left=16, right=16, top=12, bottom=0)
        ptr_mobile = None
        if isinstance(area_conteudo.content, ft.Column):
            if not (eh_rota_inv or eh_rota_ondas or eh_rota_rel):
                area_conteudo.content.controls.append(
                    ft.Container(
                        height=104 if (eh_rota_cal or eh_rota_caixinhas) else 96,
                        data="mobile_bottom_nav_spacer",
                    )
                )
            if callable(on_refresh):
                from views.widgets.mobile_pull_to_refresh import MobilePullToRefresh

                ptr_mobile = MobilePullToRefresh(
                    page=page,
                    on_refresh=on_refresh,
                    is_dark=bool(tokens_m["IS_DARK"]),
                )
                ptr_mobile.attach_to_scroll_column(area_conteudo.content)

        controles_mobile: list[ft.Control] = [top_bar_mobile]
        if barra_demo_mobile is not None:
            controles_mobile.append(barra_demo_mobile)
        if overlay_conteudo is not None:
            area_conteudo.expand = None
            area_conteudo.left = 0
            area_conteudo.right = 0
            area_conteudo.top = 0
            area_conteudo.bottom = 0
            controles_mobile.append(
                ft.Stack(
                    expand=True,
                    controls=[area_conteudo, overlay_conteudo],
                )
            )
        else:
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
        view_mobile._dembase_pull_to_refresh = ptr_mobile
        return view_mobile



    else:

        # ================== LAYOUT DESKTOP (STITCH MODO ESSENCIAL) ==================
        tk = tk_desk or T.get_desktop_tokens(page)
        eh_dark = bool(tk["is_dark"])

        W_EXPANDED = 224
        W_COLLAPSED = 72

        recolhida_init = storage.obter_sidebar_recolhida(page)

        textos_colapsaveis: list[ft.Control] = []
        rows_colapsaveis: list[ft.Row] = []
        nav_containers: list[tuple[ft.Container, str]] = []

        def _rota_esta_ativa(rota_item: str) -> bool:
            efetiva = str(rota_efetiva or "")
            if rota_item == ROTA_POTES:
                return "aba=potes" in efetiva
            if rota_item == ROTA_CONFIG:
                return rota_ativa == ROTA_CONFIG or efetiva.startswith(ROTA_CONFIG)
            if rota_item == ROTA_DASHBOARD:
                return rota_ativa == ROTA_DASHBOARD
            if rota_item == ROTA_CONTAS_CARTOES:
                return (
                    rota_ativa in (ROTA_CONTAS_CARTOES, ROTA_CONTAS, ROTA_CARTOES)
                    or efetiva.startswith("/contas-cartoes")
                    or efetiva.startswith("/contas/")
                    or efetiva.startswith("/cartoes/")
                )
            if rota_item in (ROTA_ANALISES, ROTA_CALENDARIO):
                return (
                    rota_ativa in (ROTA_ANALISES, ROTA_CALENDARIO)
                    or efetiva.startswith(ROTA_ANALISES)
                    or efetiva.startswith(ROTA_CALENDARIO)
                )
            if rota_item == ROTA_INVESTIMENTOS:
                return (
                    rota_ativa in (ROTA_INVESTIMENTOS, "/cofre")
                    or efetiva in (ROTA_INVESTIMENTOS, "/cofre")
                    or efetiva.startswith(ROTA_INVESTIMENTOS + "/")
                )
            return rota_ativa == rota_item or efetiva.startswith(rota_item + "/")

        def _nav_item(
            rota: str,
            icone,
            label: str,
            icone_ativo=None,
            cor_especial: str | None = None,
            data_id: str | None = None,
        ) -> ft.Container:
            ativo = _rota_esta_ativa(rota) and cor_especial is None
            if cor_especial:
                cor_icone = cor_especial
                cor_texto = cor_especial
                cor_bg = ft.Colors.TRANSPARENT
            elif ativo:
                cor_icone = tk["on_primary_container"]
                cor_texto = tk["on_primary_container"]
                cor_bg = tk["primary_container"]
            else:
                cor_icone = tk["on_surface_variant"]
                cor_texto = tk["on_surface_variant"]
                cor_bg = ft.Colors.TRANSPARENT

            async def _on_click(_):
                if rota == ROTA_AUTH:
                    from core import auth_flow
                    await auth_flow.realizar_logout_completo(page)
                    return
                if rota == ROTA_LANCAMENTO:
                    await _abrir_novo_lancamento()
                    return
                aplicar_regra_sidebar_para_rota(page, rota)
                navegar(page, rota)

            txt_item = ft.Text(
                label,
                color=cor_texto,
                size=14,
                weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_400,
                max_lines=1,
                overflow=ft.TextOverflow.ELLIPSIS,
                visible=not recolhida_init,
            )
            textos_colapsaveis.append(txt_item)

            row_item = ft.Row(
                spacing=12,
                alignment=(
                    ft.MainAxisAlignment.CENTER
                    if recolhida_init
                    else ft.MainAxisAlignment.START
                ),
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(
                        (icone_ativo if (ativo and icone_ativo is not None) else icone),
                        color=cor_icone,
                        size=20,
                    ),
                    txt_item,
                ],
            )
            rows_colapsaveis.append(row_item)

            c = ft.Container(
                data=data_id or f"desktop_nav_{label.lower().replace(' ', '_')}",
                content=row_item,
                bgcolor=cor_bg,
                padding=pad(h=10 if recolhida_init else 12, v=10),
                border_radius=T.RADIUS_SUBCARD,
                ink=True,
                on_click=_on_click,
                tooltip=label if recolhida_init else None,
            )
            nav_containers.append((c, label))
            return c

        # Logo DemBase no topo da sidebar
        txt_brand_sidebar = ft.Text(
            "DemBase",
            color=tk["on_surface"],
            size=20,
            weight=ft.FontWeight.W_700,
            max_lines=1,
            visible=not recolhida_init,
        )
        textos_colapsaveis.append(txt_brand_sidebar)

        row_brand_sidebar = ft.Row(
            spacing=12,
            alignment=(
                ft.MainAxisAlignment.CENTER
                if recolhida_init
                else ft.MainAxisAlignment.START
            ),
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    data="desktop_sidebar_logo_box",
                    width=36,
                    height=36,
                    border_radius=10,
                    clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                    alignment=ft.Alignment(0, 0),
                    content=ft.Image(
                        src="icons/icon-192.png",
                        width=36,
                        height=36,
                        fit=ft.BoxFit.CONTAIN,
                        border_radius=10,
                    ),
                ),
                txt_brand_sidebar,
            ],
        )
        rows_colapsaveis.append(row_brand_sidebar)

        brand_sidebar = ft.Container(
            data="desktop_sidebar_brand",
            padding=pad(h=4 if recolhida_init else 8, v=4),
            border_radius=T.RADIUS_SUBCARD,
            ink=True,
            tooltip="DemBase" if recolhida_init else None,
            on_click=lambda _: (
                aplicar_regra_sidebar_para_rota(page, ROTA_DASHBOARD),
                navegar(page, ROTA_DASHBOARD),
            ) if rota_ativa != ROTA_DASHBOARD else None,
            content=row_brand_sidebar,
        )
        nav_containers.append((brand_sidebar, "DemBase"))

        lista_nav = ft.Column(
            spacing=4,
            controls=[
                _nav_item(
                    i["rota"],
                    i["icone"],
                    i["label"],
                    icone_ativo=i.get("icone_ativo"),
                )
                for i in _NAV_ITEMS
            ],
        )

        # Botão "< Recolher menu" no rodapé da sidebar
        icon_collapse = ft.Icon(
            ft.Icons.CHEVRON_RIGHT_ROUNDED if recolhida_init else ft.Icons.CHEVRON_LEFT_ROUNDED,
            color=tk["on_surface_variant"],
            size=20,
        )
        txt_collapse = ft.Text(
            "Recolher menu",
            color=tk["on_surface_variant"],
            size=12.5,
            weight=ft.FontWeight.W_500,
            max_lines=1,
            visible=not recolhida_init,
        )
        textos_colapsaveis.append(txt_collapse)

        row_collapse = ft.Row(
            spacing=12,
            alignment=(
                ft.MainAxisAlignment.CENTER
                if recolhida_init
                else ft.MainAxisAlignment.START
            ),
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[icon_collapse, txt_collapse],
        )
        rows_colapsaveis.append(row_collapse)

        def _toggle_sidebar(_=None):
            nova_recolhida = storage.alternar_sidebar_recolhida(page)

            sidebar.width = W_COLLAPSED if nova_recolhida else W_EXPANDED
            sidebar.padding = pad(h=10 if nova_recolhida else 16, v=16)

            for ctrl in textos_colapsaveis:
                ctrl.visible = not nova_recolhida

            alinhamento = (
                ft.MainAxisAlignment.CENTER
                if nova_recolhida
                else ft.MainAxisAlignment.START
            )
            for row_c in rows_colapsaveis:
                row_c.alignment = alinhamento

            for container, lbl in nav_containers:
                container.tooltip = lbl if nova_recolhida else None
                if container is not brand_sidebar:
                    container.padding = pad(h=10 if nova_recolhida else 12, v=10)
                else:
                    container.padding = pad(h=4 if nova_recolhida else 8, v=4)

            icon_collapse.icon = (
                ft.Icons.CHEVRON_RIGHT_ROUNDED
                if nova_recolhida
                else ft.Icons.CHEVRON_LEFT_ROUNDED
            )
            btn_collapse_sidebar.tooltip = (
                "Expandir menu" if nova_recolhida else "Recolher menu"
            )

            try:
                page.update()
            except Exception:
                pass

        btn_collapse_sidebar = ft.Container(
            data="desktop_sidebar_toggle",
            content=row_collapse,
            padding=pad(h=10 if recolhida_init else 12, v=9),
            border_radius=T.RADIUS_SUBCARD,
            ink=True,
            tooltip="Expandir menu" if recolhida_init else "Recolher menu",
            on_click=_toggle_sidebar,
        )

        rodape_sidebar = ft.Container(
            padding=pad(top=12),
            border=ft.Border(top=ft.BorderSide(1, tk["outline"])),
            content=ft.Column(
                spacing=4,
                controls=[
                    _nav_item(
                        ROTA_CONFIG,
                        ft.Icons.SETTINGS_OUTLINED,
                        "Configurações",
                        icone_ativo=ft.Icons.SETTINGS_ROUNDED,
                        data_id="desktop_nav_configuracoes",
                    ),
                    _nav_item(
                        ROTA_AUTH,
                        ft.Icons.LOGOUT_ROUNDED,
                        "Sair",
                        cor_especial=tk["error"],
                        data_id="desktop_nav_sair",
                    ),
                    btn_collapse_sidebar,
                ],
            ),
        )

        sidebar = ft.Container(
            data="desktop_sidebar",
            width=W_COLLAPSED if recolhida_init else W_EXPANDED,
            bgcolor=tk["surface_container"],
            border=ft.Border(right=ft.BorderSide(1, tk["outline"])),
            padding=pad(h=10 if recolhida_init else 16, v=16),
            animate=ft.Animation(180, ft.AnimationCurve.DECELERATE),
            content=ft.Column(
                expand=True,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Column(
                        spacing=20,
                        controls=[
                            brand_sidebar,
                            lista_nav,
                        ],
                    ),
                    rodape_sidebar,
                ],
            ),
        )

        # ================== TOP BAR DESKTOP (STITCH) ==================
        seletor_mes_desktop = ft.Container(
            data="desktop_seletor_mes",
            height=36,
            bgcolor=tk["surface_container"],
            border=borda(1, tk["outline"]),
            border_radius=T.RADIUS_FULL,
            padding=pad(h=6, v=0),
            alignment=ft.Alignment(0, 0),
            content=ft.Row(
                spacing=2,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        data="desktop_mes_anterior",
                        width=24,
                        height=24,
                        border_radius=T.RADIUS_FULL,
                        alignment=ft.Alignment(0, 0),
                        ink=True,
                        tooltip="Mês anterior",
                        on_click=lambda _: _passo_periodo(-1),
                        content=ft.Icon(
                            ft.Icons.CHEVRON_LEFT_ROUNDED,
                            color=tk["on_surface_variant"],
                            size=16,
                        ),
                    ),
                    ft.Container(
                        data="desktop_mes_label",
                        padding=pad(h=8, v=4),
                        border_radius=T.RADIUS_FULL,
                        ink=True,
                        tooltip="Clique para alterar o período",
                        on_click=_abrir_modal_periodo,
                        content=txt_mes_ano,
                    ),
                    ft.Container(
                        data="desktop_mes_proximo",
                        width=24,
                        height=24,
                        border_radius=T.RADIUS_FULL,
                        alignment=ft.Alignment(0, 0),
                        ink=True,
                        tooltip="Próximo mês",
                        on_click=lambda _: _passo_periodo(1),
                        content=ft.Icon(
                            ft.Icons.CHEVRON_RIGHT_ROUNDED,
                            color=tk["on_surface_variant"],
                            size=16,
                        ),
                    ),
                ],
            ),
        )

        # Olhinho de privacidade global
        priv_inicial = storage.obter_modo_privacidade(page)
        icon_privacidade = ft.Icon(
            ft.Icons.VISIBILITY_OFF_OUTLINED if priv_inicial else ft.Icons.VISIBILITY_OUTLINED,
            color=tk["primary"] if priv_inicial else tk["on_surface_variant"],
            size=20,
        )

        def _atualizar_icone_privacidade():
            oculto_atual = storage.obter_modo_privacidade(page)
            icon_privacidade.icon = (
                ft.Icons.VISIBILITY_OFF_OUTLINED
                if oculto_atual
                else ft.Icons.VISIBILITY_OUTLINED
            )
            icon_privacidade.color = (
                tk["primary"] if oculto_atual else tk["on_surface_variant"]
            )
            btn_privacidade.tooltip = (
                "Exibir valores" if oculto_atual else "Ocultar valores"
            )
            try:
                btn_privacidade.update()
            except Exception:
                try:
                    page.update()
                except Exception:
                    pass

        page._shell_atualizar_privacidade = _atualizar_icone_privacidade

        def _ao_clicar_privacidade(_=None):
            novo_oculto = storage.alternar_modo_privacidade(page)
            _atualizar_icone_privacidade()
            if callable(on_privacy_change):
                try:
                    on_privacy_change(novo_oculto)
                    return
                except TypeError:
                    on_privacy_change()
                    return
                except Exception as ex_p:
                    print(f"[ShellView] Erro em on_privacy_change: {_sec.sanitizar_mensagem_log(ex_p)}")
            hook = getattr(page, "_shell_on_privacy_change", None)
            if callable(hook):
                try:
                    hook(novo_oculto)
                    return
                except TypeError:
                    hook()
                    return
                except Exception as ex_h:
                    print(f"[ShellView] Erro em _shell_on_privacy_change: {_sec.sanitizar_mensagem_log(ex_h)}")
            from core.router import reconstruir_rota_atual
            reconstruir_rota_atual(page)

        btn_privacidade = ft.Container(
            data="desktop_btn_privacidade",
            width=36,
            height=36,
            border_radius=T.RADIUS_SUBCARD,
            bgcolor=tk["surface_container"],
            border=borda(1, tk["outline"]),
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip="Exibir valores" if priv_inicial else "Ocultar valores",
            on_click=_ao_clicar_privacidade,
            content=icon_privacidade,
        )

        # Alternador de Tema (Sol / Lua)
        async def _ao_alternar_tema_desktop(_=None):
            await T.alternar_tema_sessao(page)

        btn_tema_desktop = ft.Container(
            data="desktop_btn_tema",
            width=36,
            height=36,
            border_radius=T.RADIUS_SUBCARD,
            bgcolor=tk["surface_container"],
            border=borda(1, tk["outline"]),
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip="Alternar para tema claro" if eh_dark else "Alternar para tema escuro",
            on_click=_ao_alternar_tema_desktop,
            content=ft.Icon(
                ft.Icons.LIGHT_MODE_OUTLINED if eh_dark else ft.Icons.DARK_MODE_OUTLINED,
                color=tk["on_surface_variant"],
                size=20,
            ),
        )

        # Sininho com badge numérico sincronizado
        btn_sininho_box_desktop = ft.Container(
            data="desktop_btn_sininho",
            width=36,
            height=36,
            border_radius=T.RADIUS_SUBCARD,
            bgcolor=tk["surface_container"],
            border=borda(1, tk["outline"]),
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip="Central de Notificações (Para Aprovar e Avisos)",
            on_click=_abrir_inbox,
            content=icon_bell_desktop,
        )
        btn_sininho.width = 36
        btn_sininho.height = 36
        btn_sininho.clip_behavior = ft.ClipBehavior.NONE
        btn_sininho.controls = [btn_sininho_box_desktop, badge_inbox]

        # Microfone (abre /voz)
        btn_mic_desktop = ft.Container(
            data="desktop_btn_mic",
            width=36,
            height=36,
            border_radius=T.RADIUS_SUBCARD,
            bgcolor=tk["surface_container"],
            border=borda(1, tk["outline"]),
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip="Lançamento por Voz (/voz)",
            on_click=lambda _: ir_voz(page),
            content=ft.Icon(
                ft.Icons.MIC_NONE_ROUNDED,
                color=tk["on_surface_variant"],
                size=20,
            ),
        )

        # Botão primário "+ Novo"
        btn_novo_desktop = ft.Container(
            data="desktop_btn_novo",
            height=36,
            padding=pad(h=16, v=0),
            bgcolor=tk["primary"],
            border_radius=T.RADIUS_SUBCARD,
            alignment=ft.Alignment(0, 0),
            ink=True,
            tooltip="Novo Lançamento",
            on_click=_abrir_novo_lancamento,
            content=ft.Row(
                spacing=6,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(ft.Icons.ADD_ROUNDED, color=tk["on_primary"], size=18),
                    ft.Text(
                        "Novo",
                        color=tk["on_primary"],
                        size=14,
                        weight=ft.FontWeight.W_600,
                    ),
                ],
            ),
        )

        # Esquerda da Top Bar: "Olá, <primeiro_nome>!" na Home ou nome dinâmico da rota ativa
        titulo_header = resolver_titulo_topbar_desktop(rota_efetiva, titulo=titulo, nome_curto=nome_curto)

        controles_esq_header: list[ft.Control] = []
        if mostrar_voltar:
            controles_esq_header.append(
                ft.Container(
                    data="desktop_btn_voltar",
                    width=36,
                    height=36,
                    border_radius=T.RADIUS_SUBCARD,
                    bgcolor=tk["surface_container"],
                    border=borda(1, tk["outline"]),
                    alignment=ft.Alignment(0, 0),
                    ink=True,
                    tooltip="Voltar",
                    on_click=lambda _: voltar(page),
                    content=ft.Icon(
                        ft.Icons.ARROW_BACK_ROUNDED,
                        color=tk["on_surface"],
                        size=18,
                    ),
                )
            )
        controles_esq_header.append(
            ft.Column(
                spacing=2,
                tight=True,
                controls=[
                    ft.Text(
                        titulo_header,
                        data="desktop_topbar_greeting",
                        color=tk["on_surface"],
                        size=20,
                        weight=ft.FontWeight.W_700,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    txt_subtitulo_desktop,
                ],
            )
        )

        controles_dir_header: list[ft.Control] = []
        if badge_demo_desktop is not None:
            controles_dir_header.append(badge_demo_desktop)
        if seletor_perfil is not None:
            controles_dir_header.append(seletor_perfil)
        if mostrar_seletor_periodo:
            controles_dir_header.append(seletor_mes_desktop)
        controles_dir_header.extend([
            btn_privacidade,
            btn_tema_desktop,
            btn_sininho,
            btn_mic_desktop,
            btn_novo_desktop,
        ])

        header = ft.Container(
            data="topbar_desktop",
            bgcolor=tk["surface"],
            border=ft.Border(bottom=ft.BorderSide(1, tk["outline"])),
            padding=pad(h=24, v=14),
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=16,
                controls=[
                    ft.Row(
                        spacing=12,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=controles_esq_header,
                    ),
                    ft.Row(
                        spacing=8,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=controles_dir_header,
                    ),
                ],
            ),
        )

        area_conteudo.bgcolor = tk["surface"]
        area_conteudo.padding = pad(h=24, v=20)

        corpo_desktop: ft.Control = area_conteudo
        if overlay_conteudo is not None:
            area_conteudo.expand = None
            area_conteudo.left = 0
            area_conteudo.right = 0
            area_conteudo.top = 0
            area_conteudo.bottom = 0
            corpo_desktop = ft.Stack(
                expand=True,
                controls=[area_conteudo, overlay_conteudo],
            )

        return ft.View(
            route=rota_efetiva,
            can_pop=pode_voltar,
            bgcolor=tk["surface"],
            padding=0,
            controls=[
                ft.Row(
                    expand=True,
                    spacing=0,
                    controls=[
                        sidebar,
                        ft.Column(
                            expand=True,
                            spacing=0,
                            controls=[
                                header,
                                corpo_desktop,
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

