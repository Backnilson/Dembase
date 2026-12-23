"""
=============================================================================
DemBase v3 — views/config_view.py  (Flet 1.0.1)
Tela `Configurações` (Fase 3):
  - Sub-menu vertical compacto à esquerda (~220px) + card fixo `Resumo`
  - 4 seções consolidadas:
      1. `Metas (6 Potes)` (Motor dinâmico mensal + Donut + Espelho)
      2. `Categorias` (Árvore e subcategorias + busca ao vivo)
      3. `Aparência & Início` (Tema system/dark/light + Widgets da Home)
      4. `Conta & Sistema` (Perfil + Modo Demo com trava de segurança)
  - Remove `DemBoxes` e `Destinos` apenas da UI (backend intacto)
  - Oculta o seletor mensal global no Header
=============================================================================
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
import math

import flet as ft

from core import configuracoes_engine as E
from core import nav_guard
from core import potes as P
from core import storage
from core.constants import session_get, session_set
from core.periodo import obter_estado_periodo_atual
from core.router import ROTA_CONFIG
from core.theme import pad
from services import potes_service as svc
from views.shell_view import criar_shell
from views.widgets.configuracoes_mobile import (
    construir_configuracoes_mobile,
    construir_topbar_config_mobile,
)
from views.widgets.configuracoes_ui import (
    construir_rail_config,
    construir_secao_aparencia,
    construir_secao_categorias,
    construir_secao_conta,
    construir_secao_metas,
    obter_paleta_config,
)

# Mantido por compatibilidade com referências/importações legadas
DESTINOS_PADRAO = ["Eu", "Casa", "Moto", "Carro", "DJ", "Família", "Outros"]

_SESSION_SECAO_KEY = "_config_secao_ativa"
_SESSION_RAIL_KEY = "_config_menu_recolhido"


def _eh_viewport_mobile_config(page: ft.Page) -> bool:
    """Ativa o layout Mobile de Configurações exclusivamente quando `width < 1024px`."""
    largura_vp = getattr(page, "width", None)
    if largura_vp is None:
        return False
    try:
        largura = float(largura_vp)
        return math.isfinite(largura) and largura < 1024.0
    except (TypeError, ValueError):
        return False


def _localizar_area_scroll_shell(raiz: ft.Control | None) -> ft.Container | None:
    """Localiza o container de conteúdo rolável gerado por `criar_shell`."""
    if raiz is None:
        return None
    pilha: list[ft.Control] = [raiz]
    while pilha:
        atual = pilha.pop()
        if isinstance(atual, ft.Container) and isinstance(atual.content, ft.Column):
            if getattr(atual.content, "scroll", None) is not None:
                return atual
        conteudo = getattr(atual, "content", None)
        if isinstance(conteudo, ft.Control):
            pilha.append(conteudo)
        for filho in (getattr(atual, "controls", None) or []):
            if isinstance(filho, ft.Control):
                pilha.append(filho)
    return None


def criar_view_config(page: ft.Page, match=None) -> ft.View:
    rota_atual = str(getattr(page, "route", "") or ROTA_CONFIG)
    secao_query, teve_query = E.extrair_secao_de_rota(rota_atual, match)

    views = getattr(page, "views", None) or []
    topo_rota = str(getattr(views[-1], "route", "") or "") if views else ""
    eh_reconstrucao_local = topo_rota.startswith(ROTA_CONFIG)

    if teve_query:
        secao_inicial = secao_query
    else:
        salva = session_get(page, _SESSION_SECAO_KEY, None)
        if eh_reconstrucao_local and salva in E.SECOES_VALIDAS:
            secao_inicial = str(salva)
        else:
            secao_inicial = E.SECAO_PADRAO

    session_set(page, _SESSION_SECAO_KEY, secao_inicial)

    rail_recolhido_ini = bool(session_get(page, _SESSION_RAIL_KEY, False)) if eh_reconstrucao_local else False
    session_set(page, _SESSION_RAIL_KEY, rail_recolhido_ini)

    est_p = obter_estado_periodo_atual(page)
    ano_ini = int(est_p.get("ano") or date.today().year)
    mes_ini = int(est_p.get("mes") or date.today().month)

    state = E.ConfiguracoesState(
        secao_ativa=secao_inicial,
        mes_metas=(ano_ini, mes_ini),
        menu_interno_recolhido=rail_recolhido_ini,
    )

    pal = obter_paleta_config(page)
    priv_oculto = [bool(storage.obter_modo_privacidade(page))]

    # Carrega contexto inicial de Metas para alimentar o card `Resumo` em qualquer seção
    piso_fixos = storage.obter_piso_custos_fixos(page, 1150.0)
    di_ini, df_ini, _ = E.obter_intervalo_mes_pt(ano_ini, mes_ini)
    potes_ini: list[P.Pote] = P.potes_de_registros([])
    ctx_ini: dict = {
        "renda": 0.0,
        "gastos": {},
        "gastos_mes_anterior": {},
        "media_3m_dia_a_dia": 0.0,
        "qtd": {},
        "config_dinamica": {},
        "eh_mes_fechado": False,
    }
    renda_ref_ini = Decimal("0")

    def _carregar_dados_metas_iniciais() -> None:
        nonlocal potes_ini, ctx_ini, renda_ref_ini
        a_m, m_m = state.mes_metas
        di, df, _ = E.obter_intervalo_mes_pt(a_m, m_m)
        try:
            potes_ini, _ = svc.carregar_potes_com_meta_mes(mes=m_m, ano=a_m)
            ctx_ini = svc.carregar_contexto_mes(di, df, piso_fixos) or ctx_ini
        except Exception:
            pass
        try:
            renda_ref_ini = svc.ler_renda_referencia()
        except Exception:
            renda_ref_ini = Decimal("0")

        cfg_ctx = ctx_ini.get("config_dinamica") if isinstance(ctx_ini.get("config_dinamica"), dict) else {}
        pct_inv = storage.obter_percentual_sobra_investimento(page, 50.0, mes=m_m, ano=a_m)
        if cfg_ctx and "pct_investimento" in cfg_ctx and (cfg_ctx.get("personalizado_no_mes") or pct_inv == 50.0):
            pct_inv = float(cfg_ctx.get("pct_investimento", pct_inv))
        else:
            try:
                pdb, pers = svc.obter_pct_investimento_db(m_m, a_m)
                if pdb is not None and (pers or pct_inv == 50.0):
                    pct_inv = float(pdb)
            except Exception:
                pass

        dia_man = storage.obter_dia_a_dia_teto_manual(page, m_m, a_m)
        if dia_man is None and cfg_ctx.get("dia_a_dia_teto_manual") is not None:
            dia_man = float(cfg_ctx["dia_a_dia_teto_manual"])

        modos = storage.obter_modos_potes_mes(page, m_m, a_m)
        if not modos and isinstance(cfg_ctx.get("modos_potes"), dict) and cfg_ctx["modos_potes"]:
            modos = dict(cfg_ctx["modos_potes"])

        E.sincronizar_estado_dinamico_mes(
            state,
            pct_investimento=pct_inv,
            dia_a_dia_teto_manual=dia_man,
            modos_potes=modos,
        )

    _carregar_dados_metas_iniciais()

    snapshot_atual = [
        E.recalcular_metas_snapshot(
            state,
            potes_ini,
            ctx_ini,
            piso_custos_fixos=piso_fixos,
            renda_referencia=renda_ref_ini,
        )
    ]

    eh_mobile_config = _eh_viewport_mobile_config(page)
    if eh_mobile_config:
        def _ao_mudar_secao_mobile(sec_norm: str) -> None:
            session_set(page, _SESSION_SECAO_KEY, sec_norm)

        mobile_ctrl = construir_configuracoes_mobile(
            page,
            state,
            potes_iniciais=potes_ini,
            contexto_inicial=ctx_ini,
            renda_referencia_inicial=renda_ref_ini,
            privacy_hidden=priv_oculto[0],
            on_secao_change=_ao_mudar_secao_mobile,
            on_snapshot_change=lambda snap: snapshot_atual.__setitem__(0, snap),
        )
        pal_mobile = mobile_ctrl["pal"]

        def _on_privacy_mobile(novo_oculto: bool | None = None) -> None:
            priv_oculto[0] = (
                bool(storage.obter_modo_privacidade(page))
                if novo_oculto is None
                else bool(novo_oculto)
            )
            mobile_ctrl["set_privacy"](priv_oculto[0])

        def _on_perfil_mobile(_=None) -> None:
            # Evita duplo carregamento (antes chamava _carregar_dados_metas_iniciais + recarregar_mes = 7 queries)
            mobile_ctrl["recarregar_mes"]()

        view_mobile = criar_shell(
            page,
            rota_ativa=ROTA_CONFIG,
            rota_view=rota_atual,
            conteudo=mobile_ctrl["control"],
            titulo="Configurações",
            subtitulo="Ajuste seus 6 potes, categorias, aparência e conta em um só lugar",
            mostrar_seletor_periodo=False,
            on_privacy_change=_on_privacy_mobile,
            on_perfil_change=_on_perfil_mobile,
        )

        # Adapta o cabeçalho Mobile (sem duplicar header) e o scroll oculto com respiro >= 104px
        if (
            view_mobile.bottom_appbar is not None
            and view_mobile.controls
            and isinstance(view_mobile.controls[0], ft.Column)
            and view_mobile.controls[0].controls
        ):
            topbar_antiga = view_mobile.controls[0].controls[0]
            if getattr(topbar_antiga, "data", None) == "topbar_mobile":
                view_mobile.controls[0].controls[0] = construir_topbar_config_mobile(
                    page,
                    pal_mobile,
                    on_privacy_change=_on_privacy_mobile,
                    topbar_shell_original=topbar_antiga,
                )

        area_scroll = _localizar_area_scroll_shell(
            view_mobile.controls[0] if view_mobile.controls else None
        )
        if area_scroll is not None and isinstance(area_scroll.content, ft.Column):
            area_scroll.bgcolor = pal_mobile["canvas"]
            area_scroll.padding = pad(all_=0)
            area_scroll.content.scroll = ft.ScrollMode.HIDDEN
            area_scroll.content.controls = [
                ft.Container(
                    data="config_mobile_scroll_body",
                    padding=pad(left=16, right=16, top=12, bottom=112),
                    content=mobile_ctrl["control"],
                )
            ]

        view_mobile.bgcolor = pal_mobile["canvas"]

        # Alternância automática Mobile (<1024px) <-> Desktop (>=1024px) ao redimensionar
        _tok_cfg = nav_guard.capturar(page)
        _prev_on_resize = getattr(page, "on_resize", None)

        def _on_resize_config_mobile(e=None) -> None:
            if callable(_prev_on_resize):
                try:
                    _prev_on_resize(e)
                except Exception:
                    pass
            if nav_guard.vigente(page, _tok_cfg) and (
                _eh_viewport_mobile_config(page) != eh_mobile_config
            ):
                fn_reb = getattr(page, "_reconstruir_rota", None)
                if callable(fn_reb):
                    try:
                        fn_reb(forcar_rebuild=True)
                    except Exception:
                        pass

        try:
            page.on_resize = _on_resize_config_mobile
        except Exception:
            pass

        view_mobile._config_mobile_controller = mobile_ctrl
        return view_mobile

    area_conteudo = ft.Column(spacing=16, controls=[])
    metas_ctrl_ref: list[dict | None] = [None]
    rail_ref: list[dict | None] = [None]
    secoes_cache: dict[str, ft.Control] = {}

    def _ao_atualizar_snapshot(snap: dict) -> None:
        snapshot_atual[0] = snap
        if rail_ref[0]:
            rail_ref[0]["atualizar_resumo"](snap, privacy_hidden=priv_oculto[0])

    def _renderizar_secao(montado: bool = True, forcar_reconstrucao: bool = False) -> None:
        area_conteudo.controls.clear()
        sec = state.secao_ativa
        if forcar_reconstrucao:
            secoes_cache.pop(sec, None)
        if sec == "metas":
            if sec not in secoes_cache or metas_ctrl_ref[0] is None:
                m_ctrl = construir_secao_metas(
                    page,
                    pal,
                    state,
                    potes_iniciais=potes_ini,
                    contexto_inicial=ctx_ini,
                    renda_referencia_inicial=renda_ref_ini,
                    on_snapshot_change=_ao_atualizar_snapshot,
                    privacy_hidden=priv_oculto[0],
                )
                metas_ctrl_ref[0] = m_ctrl
                secoes_cache[sec] = m_ctrl["control"]
            else:
                metas_ctrl_ref[0]["set_privacy"](priv_oculto[0])
            area_conteudo.controls.append(secoes_cache[sec])
        elif sec == "categorias":
            if sec not in secoes_cache:
                secoes_cache[sec] = construir_secao_categorias(page, pal, state)
            area_conteudo.controls.append(secoes_cache[sec])
        elif sec == "aparencia":
            if sec not in secoes_cache:
                secoes_cache[sec] = construir_secao_aparencia(page, pal)
            area_conteudo.controls.append(secoes_cache[sec])
        else:
            if sec not in secoes_cache:
                secoes_cache[sec] = construir_secao_conta(page, pal)
            area_conteudo.controls.append(secoes_cache[sec])

        if montado:
            try:
                if getattr(area_conteudo, "page", None) is not None:
                    area_conteudo.update()
                else:
                    page.update()
            except Exception:
                try:
                    page.update()
                except Exception:
                    pass

    def _definir_rail_recolhido(novo_recolhido: bool, atualizar_pagina: bool = True) -> None:
        state.menu_interno_recolhido = bool(novo_recolhido)
        session_set(page, _SESSION_RAIL_KEY, state.menu_interno_recolhido)
        if rail_ref[0]:
            rail_ref[0]["definir_recolhido"](state.menu_interno_recolhido)
        if atualizar_pagina:
            try:
                page.update()
            except Exception:
                pass

    def _toggle_rail() -> None:
        _definir_rail_recolhido(not state.menu_interno_recolhido, atualizar_pagina=True)

    def _trocar_secao(nova_secao: str) -> None:
        sec_norm = E.resolver_secao_config(nova_secao)
        if state.secao_ativa == sec_norm and area_conteudo.controls:
            return
        state.secao_ativa = sec_norm
        session_set(page, _SESSION_SECAO_KEY, sec_norm)
        if rail_ref[0]:
            rail_ref[0]["atualizar_secao_ativa"](sec_norm)
        _renderizar_secao(montado=True)

    largura_vp = getattr(page, "width", None)
    compacto = bool(largura_vp is not None and float(largura_vp) < 960)

    rail = construir_rail_config(
        pal,
        state.secao_ativa,
        _trocar_secao,
        compacto=compacto,
        recolhido=state.menu_interno_recolhido,
        on_toggle_recolhido=_toggle_rail,
    )
    rail_ref[0] = rail
    rail["atualizar_resumo"](snapshot_atual[0], privacy_hidden=priv_oculto[0])

    _renderizar_secao(montado=False)

    if compacto:
        conteudo_principal: ft.Control = ft.Column(
            spacing=14,
            controls=[
                rail["control"],
                area_conteudo,
                ft.Container(height=24),
            ],
        )
    else:
        conteudo_principal = ft.Row(
            spacing=20,
            vertical_alignment=ft.CrossAxisAlignment.START,
            controls=[
                rail["control"],
                ft.Container(
                    expand=True,
                    content=ft.Column(
                        spacing=0,
                        controls=[area_conteudo, ft.Container(height=24)],
                    ),
                ),
            ],
        )

    def _on_privacy_change(novo_oculto: bool | None = None) -> None:
        priv_oculto[0] = bool(storage.obter_modo_privacidade(page)) if novo_oculto is None else bool(novo_oculto)
        rail["atualizar_resumo"](snapshot_atual[0], privacy_hidden=priv_oculto[0])
        if metas_ctrl_ref[0]:
            metas_ctrl_ref[0]["set_privacy"](priv_oculto[0])
        try:
            page.update()
        except Exception:
            pass

    def _on_perfil_change(_=None) -> None:
        secoes_cache.clear()
        if metas_ctrl_ref[0]:
            # Evita duplo carregamento (recarregar_mes já busca potes/contexto/pct e atualiza snapshot + rail)
            metas_ctrl_ref[0]["recarregar_mes"]()
            if state.secao_ativa != "metas":
                _renderizar_secao(montado=True, forcar_reconstrucao=True)
        else:
            _carregar_dados_metas_iniciais()
            snapshot_atual[0] = E.recalcular_metas_snapshot(
                state,
                potes_ini,
                ctx_ini,
                piso_custos_fixos=piso_fixos,
                renda_referencia=renda_ref_ini,
            )
            rail["atualizar_resumo"](snapshot_atual[0], privacy_hidden=priv_oculto[0])
            _renderizar_secao(montado=True, forcar_reconstrucao=True)

    return criar_shell(
        page,
        rota_ativa=ROTA_CONFIG,
        rota_view=rota_atual,
        conteudo=conteudo_principal,
        titulo="Configurações",
        subtitulo="Metas dos 6 potes, categorias, aparência e preferências da conta",
        mostrar_seletor_periodo=False,
        on_privacy_change=_on_privacy_change,
        on_perfil_change=_on_perfil_change,
    )
