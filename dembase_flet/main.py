"""
=============================================================================
DemBase v3 — main.py  (Flet 1.0.1 — async)
Ponto de entrada principal com Login Persistente Automático (estilo Mobills),
Splash Screen de inicialização e renovação silenciosa de sessão.
=============================================================================
"""
import asyncio
import flet as ft
from core import theme as T
from core.constants import ROTA_VOZ, session_set
from core.router import configurar_rotas, navegar, separar_rota, ROTA_AUTH, ROTA_DASHBOARD
from core.window_manager import ajustar_janela_login, ajustar_janela_principal
from core import storage
from core import click_guard
from core import auth_flow
from core import security
from views.widgets.auth.logo import criar_logo
import services.supabase_client as db


def _criar_view_splash() -> ft.View:
    """Tela de transição/splash limpa com a identidade do DemBase (evita piscar Login)."""
    return ft.View(
        route="/splash",
        bgcolor=T.BG,
        padding=0,
        controls=[
            ft.Container(
                expand=True,
                bgcolor=T.BG,
                alignment=ft.Alignment(0, 0),
                content=ft.Column(
                    tight=True,
                    spacing=22,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=[
                        criar_logo(size=72, com_texto=True, centralizado=True),
                        ft.ProgressRing(
                            width=28,
                            height=28,
                            stroke_width=2.8,
                            color=T.NEON,
                        ),
                    ],
                ),
            )
        ],
    )


async def main(page: ft.Page):
    # 0. Isolamento multi-sessão Web: cria e ativa contexto dedicado desta conexão Flet
    security.ativar_sessao_pagina(page)

    def _cancelar_descarte():
        timer = getattr(page, "_dembase_timer_descarte", None)
        if timer is not None:
            try:
                timer.cancel()
            except Exception:
                pass
        try:
            page._dembase_timer_descarte = None
            page._dembase_desconectado = False
        except Exception:
            pass

    def _on_disconnect(_=None):
        # S2: uma queda transitória do WebSocket (rede, cold start, heartbeat) NÃO pode
        # destruir o cliente Supabase/JWT. Mantém a sessão por uma janela de graça e só
        # a descarta se não houver reconexão (libera memória no Fly.io 512 MB).
        try:
            page._dembase_desconectado = True
        except Exception:
            pass
        _cancelar_descarte()
        try:
            page._dembase_desconectado = True
        except Exception:
            pass

        def _descartar():
            if getattr(page, "_dembase_desconectado", False):
                try:
                    security.encerrar_sessao_pagina(page)
                except Exception:
                    pass

        import threading
        t = threading.Timer(auth_flow.DESCONEXAO_GRACE_SEGUNDOS, _descartar)
        t.daemon = True
        try:
            page._dembase_timer_descarte = t
        except Exception:
            pass
        t.start()

    def _on_connect(_=None):
        _cancelar_descarte()
        try:
            security.ativar_sessao_pagina(page)
        except Exception:
            pass

    try:
        page.on_disconnect = _on_disconnect
        page.on_connect = _on_connect
    except Exception:
        pass

    page.title   = "DemBase Finanças"
    page.padding = 0

    # Ícone oficial do DemBase na barra de título da janela (modo desktop)
    if not getattr(page, "web", False) and getattr(page, "platform", None) not in (
        ft.PagePlatform.ANDROID,
        ft.PagePlatform.IOS,
    ):
        try:
            import os as _os
            _icon_path = _os.path.join(
                _os.path.dirname(_os.path.abspath(__file__)),
                "assets",
                "icons",
                "icon-192.png",
            )
            page.window.icon = _icon_path if _os.path.exists(_icon_path) else "icons/icon-192.png"
        except Exception:
            pass

    # Captura a rota inicial (ex.: atalho PWA/web para /voz) antes da Splash Screen
    _rota_inicial_raw = getattr(page, "route", None) or "/"
    _path_inicial, _ = separar_rota(_rota_inicial_raw)
    _eh_rota_voz_inicial = (_path_inicial == ROTA_VOZ)

    # 1. Configuração do Tema - Modo Escuro Padrão Absoluto DemBase (evita flash claro)
    page.theme_mode = ft.ThemeMode.DARK
    T.aplicar_paleta(True)
    page.bgcolor = "#0B0F17"

    # 2. Inicializa SharedPreferences e carrega tema
    storage._obter_sp(page)
    pref_tema = await storage.carregar_preferencia_tema(page)
    T.aplicar_tema_app(page, pref_tema)

    # 3. Exibe imediatamente a Splash Screen antes de qualquer operação de rede
    page.views.clear()
    page.views.append(_criar_view_splash())
    page.update()

    # 4. Proteção global de cliques e configuração das rotas
    click_guard.instalar(page)
    configurar_rotas(page)

    # 5. Registra listener de rotação de tokens do Supabase (TOKEN_REFRESHED / SIGNED_IN)
    auth_flow.registrar_listener_tokens_pagina(page)

    # 6. Fluxo de Auto-Login Persistente (Restauração + Rotação de Refresh Token)
    #    R4: falha TRANSITÓRIA (cold start/rede) não apaga o "Manter conectado".
    sessao_restaurada = False
    aviso_login = None
    try:
        acc_salvo, ref_salvo, email_salvo = await storage.carregar_sessao_autenticada(page)
        if ref_salvo:
            novos_tokens = None
            transitorio = False
            for tentativa in (1, 2):
                try:
                    novos_tokens = await asyncio.wait_for(
                        asyncio.to_thread(db.restaurar_sessao_resiliente, acc_salvo, ref_salvo),
                        timeout=auth_flow.LOGIN_TIMEOUT_PRIMEIRA_S,
                    )
                    transitorio = False
                    break
                except Exception as ex_rest:
                    transitorio = auth_flow.eh_erro_transitorio(ex_rest)
                    if not transitorio:
                        break
                    await asyncio.sleep(1.0)
            if novos_tokens and novos_tokens.get("access_token") and novos_tokens.get("refresh_token"):
                # Regra Obrigatória de Rotação: salva imediatamente os novos tokens rotacionados
                await storage.salvar_sessao_autenticada(
                    page,
                    novos_tokens["access_token"],
                    novos_tokens["refresh_token"],
                    email=novos_tokens.get("email") or email_salvo,
                    persistir=True,
                )
                session_set(page, "autenticado_antes", True)
                sessao_restaurada = True
            elif transitorio:
                # Servidor indisponível: preserva tokens salvos e pede nova tentativa.
                aviso_login = auth_flow.MSG_SERVICO_INDISPONIVEL
            else:
                # Refresh token realmente inválido/revogado: limpa e avisa.
                await storage.limpar_sessao_autenticada(page)
                aviso_login = auth_flow.MSG_SESSAO_EXPIRADA
    except Exception:
        pass

    if sessao_restaurada:
        await ajustar_janela_principal(page)
        if _eh_rota_voz_inicial:
            # Caminho crítico instantâneo para /voz: não aquece Dashboard/Relatórios/Recorrentes
            page.route = ROTA_VOZ
            if hasattr(page, "_reconstruir_rota") and callable(page._reconstruir_rota):
                page._reconstruir_rota(forcar_rebuild=True)
            else:
                navegar(page, ROTA_VOZ)
        else:
            # Cold-start instantâneo: aquecer_cache() já roda em thread daemon leve;
            # gerar_recorrentes_pendentes() vai em background após abrir o Dashboard.
            try:
                db.aquecer_cache()
            except Exception:
                pass
            page.route = ROTA_DASHBOARD
            if hasattr(page, "_reconstruir_rota") and callable(page._reconstruir_rota):
                page._reconstruir_rota(forcar_rebuild=True)
            else:
                navegar(page, ROTA_DASHBOARD)

            async def _gerar_recorrentes_bg():
                security.ativar_sessao_pagina(page)
                try:
                    await asyncio.to_thread(db.gerar_recorrentes_pendentes)
                except Exception:
                    pass

            try:
                page.run_task(_gerar_recorrentes_bg)
            except Exception:
                pass
    else:
        if aviso_login:
            session_set(page, "aviso_login", aviso_login)
        if _eh_rota_voz_inicial:
            session_set(page, "rota_pos_login", ROTA_VOZ)
        await ajustar_janela_login(page)
        page.route = ROTA_AUTH
        if hasattr(page, "_reconstruir_rota") and callable(page._reconstruir_rota):
            page._reconstruir_rota(forcar_rebuild=True)
        else:
            navegar(page, ROTA_AUTH)

    # 7. Renovação Silenciosa de Sessão Durante Uso Prolongado (> 1 hora)
    async def _loop_renovacao_silenciosa():
        security.ativar_sessao_pagina(page)
        while True:
            await asyncio.sleep(auth_flow.REFRESH_LOOP_INTERVALO_SEGUNDOS)
            try:
                # Página desconectada/encerrada: NÃO renova (evita rotacionar o refresh_token
                # que o navegador já usou após F5 e causar revogação por reuso).
                if getattr(page, "_dembase_desconectado", False):
                    if getattr(page, "_dembase_session_ctx", None) is None:
                        break
                    continue
                if getattr(page, "_dembase_session_ctx", None) is None:
                    # Permite re-login na mesma aba conectada sem matar o loop permanentemente
                    continue
                security.ativar_sessao_pagina(page)
                sess = db.sessao_atual()
                if not sess or not getattr(sess, "user", None):
                    continue
                novos = await asyncio.to_thread(
                    db.renovar_sessao_se_necessario, auth_flow.REFRESH_MARGEM_SEGUNDOS
                )
                revogada_fn = getattr(db, "sessao_foi_revogada", None)
                if callable(revogada_fn) and revogada_fn():
                    await auth_flow.realizar_logout_completo(
                        page, aviso_login=auth_flow.MSG_SESSAO_EXPIRADA
                    )
                    continue
                if novos and novos.get("access_token") and novos.get("refresh_token"):
                    persistir = storage.manter_conectado_ativo(page)
                    await storage.salvar_sessao_autenticada(
                        page,
                        novos["access_token"],
                        novos["refresh_token"],
                        email=novos.get("email") or "",
                        persistir=persistir,
                    )
            except asyncio.CancelledError:
                break
            except Exception:
                pass

    page.run_task(_loop_renovacao_silenciosa)

    # 8. Gerenciamento de Ciclo de Vida (Mobile Background / Foreground)
    async def on_app_lifecycle(e: ft.AppLifecycleStateChangeEvent):
        security.ativar_sessao_pagina(page)
        estado = str(getattr(e, "state", "") or "").lower()
        if estado in ("resume", "show"):
            sess = db.sessao_atual()
            if sess and getattr(sess, "user", None):
                # Garante JWT válido ao voltar do background antes de atualizar a tela
                try:
                    novos = await asyncio.to_thread(db.renovar_sessao_se_necessario, 600)
                    revogada_fn = getattr(db, "sessao_foi_revogada", None)
                    if callable(revogada_fn) and revogada_fn():
                        await auth_flow.realizar_logout_completo(
                            page, aviso_login=auth_flow.MSG_SESSAO_EXPIRADA
                        )
                        return
                    if novos and novos.get("access_token") and novos.get("refresh_token"):
                        persistir = storage.manter_conectado_ativo(page)
                        await storage.salvar_sessao_autenticada(
                            page,
                            novos["access_token"],
                            novos["refresh_token"],
                            email=novos.get("email") or "",
                            persistir=persistir,
                        )
                except Exception:
                    pass
                if page.views:
                    refresh_fn = getattr(page.views[-1], "_dembase_refresh", None)
                    if callable(refresh_fn):
                        try:
                            refresh_fn()
                        except Exception:
                            pass

    page.on_app_lifecycle_state_change = on_app_lifecycle


if __name__ == "__main__":
    import os

    _porta_raw = (os.environ.get("PORT") or "").strip()
    _forcar_web = (os.environ.get("FLET_FORCE_WEB_SERVER") or "").strip().lower() in ("1", "true", "yes")
    _assets = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
    if _porta_raw or _forcar_web:
        os.environ.setdefault("FLET_FORCE_WEB_SERVER", "true")
        _porta = int(_porta_raw) if _porta_raw else 8080
        ft.run(
            main,
            host="0.0.0.0",
            port=_porta,
            view=ft.AppView.WEB_BROWSER,
            assets_dir=_assets,
        )
    else:
        ft.run(main, assets_dir=_assets)
