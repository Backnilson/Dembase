"""
=============================================================================
DemBase v3 — views/widgets/demo_mode_bar.py  (Flet 1.0.1)
Indicador visual discreto "Modo Demo" + Modal de Controle Rápido In-App:
  - Renderiza EXCLUSIVAMENTE quando autenticado em `demo@dembase.app`.
  - Em qualquer outra conta (incluindo a conta principal), retorna `None`.
  - Cores suaves adaptativas (Dark & Light Mode via `core/theme_tokens.py`).
  - Execução 100% assíncrona (`asyncio.to_thread`) sem travar a UI do Flet,
    com confirmação rápida, estado de carregamento e trava anti-duplo clique.
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date
from typing import Callable, Optional

import flet as ft

from core import theme as T
from core import theme_tokens as TT
from core.periodo import (
    avancar_periodo_estado,
    calcular_ciclo,
    obter_estado_periodo_atual,
    persistir_estado_periodo,
)
from core.theme import borda, pad
import os as _os


def eh_conta_demo_atual() -> bool:
    """
    Checagem leve de conta demo sem importar `demo_seed_service` (84 KB + voice_ai)
    no startup de usuários reais. Delega para `demo_seed_service` apenas se houver
    chance de ser a conta demo configurada.
    """
    try:
        from services import supabase_client as _db
        user = _db.usuario_atual()
        email = (getattr(user, "email", None) or "").strip().lower() if user else ""
        if not email:
            return False
        demo_env = (_os.environ.get("DEMBASE_DEMO_EMAIL") or "demo@dembase.app").strip().lower()
        if email != demo_env:
            return False
        from services.demo_seed_service import eh_conta_demo_atual as _eh_demo_real
        return bool(_eh_demo_real())
    except Exception:
        return False


def _carregar_demo_seed():
    from services import demo_seed_service as _dss
    return _dss


def __getattr__(name: str):
    """Compatibilidade retroativa lazy para símbolos de `demo_seed_service`."""
    if name in (
        "DEMO_EMAIL",
        "DemoOperationInProgressError",
        "DemoSecurityError",
        "avancar_datas_demo",
        "operacao_demo_em_andamento",
        "resetar_conta_demo",
    ):
        return getattr(_carregar_demo_seed(), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _cores_badge_demo() -> tuple[str, str, str]:
    """
    Retorna `(cor_accent, cor_bg, cor_borda)` com contraste suave (WCAG AA)
    para Dark e Light Mode respeitando `core/theme_tokens.py`.
    """
    accent = TT.adaptar_cor("#D97706", is_dark=T.IS_DARK)  # Âmbar suave (#FBBF24 dark | #D97706 light)
    bg = T.cor_com_opacidade(accent, 0.09) if T.IS_DARK else T.cor_com_opacidade(accent, 0.08)
    border = T.cor_com_opacidade(accent, 0.25) if T.IS_DARK else T.cor_com_opacidade(accent, 0.27)
    return accent, bg, border


def _mostrar_toast(page: ft.Page, mensagem: str, *, erro: bool = False) -> None:
    try:
        sb = ft.SnackBar(
            content=ft.Text(
                mensagem,
                color=ft.Colors.WHITE,
                size=13,
                weight=ft.FontWeight.W_500,
            ),
            bgcolor=T.ERROR if erro else T.PRIMARY,
            duration=3500,
        )
        page.show_dialog(sb)
    except Exception:
        try:
            page.overlay.append(
                ft.SnackBar(content=ft.Text(mensagem), open=True)
            )
            page.update()
        except Exception:
            pass


def abrir_modal_controle_demo(
    page: ft.Page,
    on_demo_updated: Optional[Callable[[str], None]] = None,
) -> None:
    """
    Abre o modal discreto de controle do ambiente demonstrativo.
    Dupla verificação de segurança: aborta silenciosamente se não for conta demo.
    """
    if not eh_conta_demo_atual():
        return

    _dss = _carregar_demo_seed()
    DEMO_EMAIL = _dss.DEMO_EMAIL
    DemoOperationInProgressError = _dss.DemoOperationInProgressError
    DemoSecurityError = _dss.DemoSecurityError
    avancar_datas_demo = _dss.avancar_datas_demo
    operacao_demo_em_andamento = _dss.operacao_demo_em_andamento
    resetar_conta_demo = _dss.resetar_conta_demo

    accent, bg_pill, border_pill = _cores_badge_demo()
    confirmacao_ativa: dict[str, Optional[str]] = {"acao": None}
    em_execucao = {"ativo": operacao_demo_em_andamento()}

    txt_status = ft.Text(
        "",
        color=T.TEXT_MUTED,
        size=12.5,
        text_align=ft.TextAlign.CENTER,
    )
    box_loading = ft.Container(
        visible=False,
        padding=pad(v=14, h=10),
        content=ft.Column(
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
            controls=[
                ft.ProgressRing(width=26, height=26, stroke_width=3, color=accent),
                txt_status,
            ],
        ),
    )

    txt_confirm = ft.Text("", color=T.TEXT_PRIMARY, size=13)
    btn_confirmar_exec = ft.FilledButton(
        content=ft.Text("Confirmar", color=T.ON_PRIMARY, size=13, weight=ft.FontWeight.W_600),
        style=ft.ButtonStyle(
            bgcolor=T.PRIMARY,
            shape=ft.RoundedRectangleBorder(radius=8),
            padding=pad(h=14, v=9),
        ),
    )
    btn_voltar_confirm = ft.TextButton(
        content=ft.Text("Voltar", color=T.TEXT_MUTED, size=13),
    )

    box_confirmacao = ft.Container(
        visible=False,
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        border_radius=10,
        padding=pad(all_=12),
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=[
                txt_confirm,
                ft.Row(
                    alignment=ft.MainAxisAlignment.END,
                    spacing=8,
                    controls=[btn_voltar_confirm, btn_confirmar_exec],
                ),
            ],
        ),
    )

    def _fechar_modal(_=None):
        if em_execucao["ativo"]:
            return
        try:
            page.pop_dialog()
        except Exception:
            try:
                dlg.open = False
                page.update()
            except Exception:
                pass

    def _preparar_confirmacao(acao: str):
        if em_execucao["ativo"] or operacao_demo_em_andamento():
            return
        confirmacao_ativa["acao"] = acao
        if acao == "reset":
            txt_confirm.value = (
                "Restaurar toda a conta demo para a data de hoje? "
                "Alterações feitas durante a demonstração serão substituídas pelo cenário padrão."
            )
            btn_confirmar_exec.content = ft.Text(
                "Sim, resetar agora", color=T.ON_PRIMARY, size=13, weight=ft.FontWeight.W_600
            )
        else:
            txt_confirm.value = (
                "Avançar lançamentos, provisões, faturas, parcelas da dívida e turnos "
                "da conta demo em +1 mês?"
            )
            btn_confirmar_exec.content = ft.Text(
                "Sim, avançar +1 mês", color=T.ON_PRIMARY, size=13, weight=ft.FontWeight.W_600
            )
        box_acoes.visible = False
        box_confirmacao.visible = True
        page.update()

    def _cancelar_confirmacao(_=None):
        if em_execucao["ativo"]:
            return
        confirmacao_ativa["acao"] = None
        box_confirmacao.visible = False
        box_acoes.visible = True
        page.update()

    btn_voltar_confirm.on_click = _cancelar_confirmacao

    def _atualizar_progresso(msg: str) -> None:
        txt_status.value = msg
        try:
            page.update()
        except Exception:
            pass

    async def _executar_acao_confirmada(_=None):
        acao = confirmacao_ativa["acao"]
        if not acao or em_execucao["ativo"] or operacao_demo_em_andamento():
            return
        if not eh_conta_demo_atual():
            _fechar_modal()
            return

        em_execucao["ativo"] = True
        box_confirmacao.visible = False
        box_acoes.visible = False
        btn_fechar.disabled = True
        txt_status.value = (
            "Restaurando ambiente demo..."
            if acao == "reset"
            else "Avançando datas (+1 mês)..."
        )
        box_loading.visible = True
        page.update()

        try:
            if acao == "reset":
                await asyncio.to_thread(
                    resetar_conta_demo,
                    reference_date=date.today(),
                    progress_cb=_atualizar_progresso,
                )
                # Alinha o período global para o mês atual (hoje)
                hoje = date.today()
                di_m, df_m = calcular_ciclo(hoje.month, hoje.year, 1)
                novo_estado = {
                    "modo": "mes",
                    "mes": hoje.month,
                    "ano": hoje.year,
                    "dia_inicio": 1,
                    "data_inicio": di_m,
                    "data_fim": df_m,
                }
                persistir_estado_periodo(page, novo_estado)
                msg_ok = "Conta demo restaurada!"
            else:
                await asyncio.to_thread(
                    avancar_datas_demo,
                    meses=1,
                    progress_cb=_atualizar_progresso,
                )
                # Avança o período global +1 mês para acompanhar imediatamente os dados
                est_atual = obter_estado_periodo_atual(page)
                avancar_periodo_estado(est_atual, 1)
                persistir_estado_periodo(page, est_atual)
                msg_ok = "Datas da conta demo avançadas em +1 mês!"

            em_execucao["ativo"] = False
            _fechar_modal()

            # Sincroniza pílula de período e badge do Sininho no shell
            try:
                from views.shell_view import (
                    sincronizar_shell_inbox_badge,
                    sincronizar_shell_periodo,
                )
                sincronizar_shell_periodo(page)
                sincronizar_shell_inbox_badge(page)
            except Exception:
                pass

            if callable(on_demo_updated):
                try:
                    on_demo_updated(acao)
                except Exception as ex_cb:
                    from core import security as _sec
                    print(f"[DemoModeBar] Aviso ao recarregar tela após {acao}: {_sec.sanitizar_mensagem_log(ex_cb)}")

            _mostrar_toast(page, msg_ok, erro=False)

        except (DemoSecurityError, DemoOperationInProgressError) as ex_sec:
            from core import security as _sec
            em_execucao["ativo"] = False
            btn_fechar.disabled = False
            box_loading.visible = False
            box_acoes.visible = True
            page.update()
            _mostrar_toast(
                page,
                _sec.mensagem_erro_amigavel(ex_sec, fallback="Operação restrita à conta de demonstração."),
                erro=True,
            )
        except Exception as ex:
            from core import security as _sec
            em_execucao["ativo"] = False
            btn_fechar.disabled = False
            box_loading.visible = False
            box_acoes.visible = True
            page.update()
            _mostrar_toast(
                page,
                _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível atualizar a conta demo. Tente novamente."),
                erro=True,
            )

    btn_confirmar_exec.on_click = _executar_acao_confirmada

    card_reset = ft.Container(
        bgcolor=T.SURFACE_ALT,
        border=borda(1, border_pill),
        border_radius=10,
        padding=pad(h=14, v=12),
        ink=True,
        on_click=lambda _: _preparar_confirmacao("reset"),
        content=ft.Row(
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    width=36,
                    height=36,
                    border_radius=8,
                    bgcolor=bg_pill,
                    alignment=ft.Alignment(0, 0),
                    content=ft.Icon(ft.Icons.RESTART_ALT_ROUNDED, color=accent, size=20),
                ),
                ft.Column(
                    expand=True,
                    spacing=2,
                    tight=True,
                    controls=[
                        ft.Text(
                            "Resetar Demo (Atualizar p/ Hoje)",
                            color=T.TEXT_PRIMARY,
                            size=13.5,
                            weight=ft.FontWeight.W_600,
                        ),
                        ft.Text(
                            "Recria o Casal Lucas & Camila ancorado na data de hoje (M-2 a M+6 + Sininho).",
                            color=T.TEXT_MUTED,
                            size=11.5,
                        ),
                    ],
                ),
                ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, color=T.TEXT_MUTED, size=18),
            ],
        ),
    )

    card_avancar = ft.Container(
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        border_radius=10,
        padding=pad(h=14, v=12),
        ink=True,
        on_click=lambda _: _preparar_confirmacao("advance"),
        content=ft.Row(
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    width=36,
                    height=36,
                    border_radius=8,
                    bgcolor=T.cor_com_opacidade(T.PRIMARY, 0.09),
                    alignment=ft.Alignment(0, 0),
                    content=ft.Icon(ft.Icons.FAST_FORWARD_ROUNDED, color=T.PRIMARY, size=20),
                ),
                ft.Column(
                    expand=True,
                    spacing=2,
                    tight=True,
                    controls=[
                        ft.Text(
                            "Avançar Datas (+1 Mês)",
                            color=T.TEXT_PRIMARY,
                            size=13.5,
                            weight=ft.FontWeight.W_600,
                        ),
                        ft.Text(
                            "Desloca lançamentos, provisões, faturas, dívida e turnos +1 mês mantendo alterações.",
                            color=T.TEXT_MUTED,
                            size=11.5,
                        ),
                    ],
                ),
                ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, color=T.TEXT_MUTED, size=18),
            ],
        ),
    )

    box_acoes = ft.Column(
        spacing=10,
        tight=True,
        controls=[card_reset, card_avancar],
    )

    btn_fechar = ft.TextButton(
        content=ft.Text("Fechar", color=T.TEXT_MUTED, size=13),
        on_click=_fechar_modal,
    )

    dlg = ft.AlertDialog(
        modal=True,
        bgcolor=T.SURFACE,
        shape=ft.RoundedRectangleBorder(radius=14),
        title=ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    padding=pad(h=8, v=3),
                    border_radius=20,
                    bgcolor=bg_pill,
                    border=borda(1, border_pill),
                    content=ft.Text(
                        "MODO DEMO",
                        color=accent,
                        size=10.5,
                        weight=ft.FontWeight.W_700,
                    ),
                ),
                ft.Text(
                    "Controle de Demonstração",
                    color=T.TEXT_PRIMARY,
                    size=16,
                    weight=ft.FontWeight.W_700,
                ),
            ],
        ),
        content=ft.Container(
            width=400,
            content=ft.Column(
                spacing=12,
                tight=True,
                controls=[
                    ft.Text(
                        f"Conta ativa: {DEMO_EMAIL} (dados fictícios isolados).",
                        color=T.TEXT_MUTED,
                        size=12,
                    ),
                    box_acoes,
                    box_confirmacao,
                    box_loading,
                ],
            ),
        ),
        actions=[btn_fechar],
        actions_alignment=ft.MainAxisAlignment.END,
    )

    try:
        page.show_dialog(dlg)
    except Exception:
        page.overlay.append(dlg)
        dlg.open = True
        page.update()


def criar_badge_modo_demo_desktop(
    page: ft.Page,
    on_demo_updated: Optional[Callable[[str], None]] = None,
) -> Optional[ft.Control]:
    """
    Retorna a pílula discreta 'Modo Demo' para o header Desktop.
    Retorna `None` em qualquer conta que não seja estritamente `demo@dembase.app`.
    """
    if not eh_conta_demo_atual():
        return None

    accent, bg_pill, border_pill = _cores_badge_demo()

    return ft.Container(
        bgcolor=bg_pill,
        border=borda(1, border_pill),
        border_radius=20,
        padding=pad(h=10, v=5),
        ink=True,
        tooltip="Ambiente demonstrativo · Clique para resetar ou avançar datas",
        on_click=lambda _: abrir_modal_controle_demo(page, on_demo_updated=on_demo_updated),
        content=ft.Row(
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(width=6, height=6, border_radius=3, bgcolor=accent),
                ft.Text(
                    "Modo Demo",
                    color=accent,
                    size=11.5,
                    weight=ft.FontWeight.W_600,
                ),
                ft.Icon(ft.Icons.REFRESH_ROUNDED, color=accent, size=14),
            ],
        ),
    )


def criar_barra_modo_demo_mobile(
    page: ft.Page,
    on_demo_updated: Optional[Callable[[str], None]] = None,
) -> Optional[ft.Control]:
    """
    Retorna uma barrinha fina compacta (28px) para o topo do conteúdo no Mobile,
    mantendo o AppBar limpo sem overflow.
    Retorna `None` em qualquer conta que não seja estritamente `demo@dembase.app`.
    """
    if not eh_conta_demo_atual():
        return None

    accent, bg_pill, border_pill = _cores_badge_demo()

    return ft.Container(
        height=30,
        bgcolor=bg_pill,
        border=ft.Border(bottom=ft.BorderSide(width=1, color=border_pill)),
        padding=pad(h=14, v=0),
        ink=True,
        on_click=lambda _: abrir_modal_controle_demo(page, on_demo_updated=on_demo_updated),
        content=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Row(
                    spacing=6,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Container(width=6, height=6, border_radius=3, bgcolor=accent),
                        ft.Text(
                            "Modo Demo",
                            color=accent,
                            size=11.5,
                            weight=ft.FontWeight.W_600,
                        ),
                    ],
                ),
                ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.REFRESH_ROUNDED, color=accent, size=13),
                        ft.Text(
                            "Resetar / Datas",
                            color=accent,
                            size=11,
                            weight=ft.FontWeight.W_600,
                        ),
                    ],
                ),
            ],
        ),
    )
