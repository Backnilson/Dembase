"""
=============================================================================
DemBase v3 — views/widgets/potes_cards.py  (Flet 1.0.1)
Cards do Dashboard dos 6 Potes Financeiros (Novo Motor Dinâmico):
  1. Contas Fixas (1), Metas (3), Evolução (5): Auto-Ajustáveis (+R$ 0,00 retido,
     sem botão 'Liberar Sobra').
  2. Dia a Dia (2): Base Mês Anterior (com colchão retido) + ícone discreto de
     ajuste rápido.
  3. Prazeres (4): Divisão da Sobra + âncora visual discreta do mês anterior +
     sinalização isolada de teto excedido.
  4. Liberdade (6): Divisão da Sobra (meta para guardar no mês).
=============================================================================
"""
from __future__ import annotations

from typing import Callable, Any
import flet as ft
from core import theme as T
from core import theme_tokens as TT
from core.theme import pad, borda
from core.constants import formatar_moeda, MESES_NOMES

COR_EXCEDIDO = "#DC2626"


def _pct_br(valor: float) -> str:
    return f"{valor:.1f}%".replace(".", ",")


def _badge(texto: str, cor: str, bg: str | None = None) -> ft.Container:
    return ft.Container(
        content=ft.Text(texto, color=cor, size=10.5, weight=ft.FontWeight.W_600),
        padding=pad(h=9, v=3),
        border_radius=20,
        bgcolor=bg or T.cor_com_opacidade(cor, 0.13),
        border=borda(color=T.cor_com_opacidade(cor, 0.33)),
    )


def _caixa_valor(rotulo: str, valor: float, cor_valor: str) -> ft.Container:
    return ft.Container(
        expand=True,
        padding=pad(h=11, v=7),
        bgcolor=T.SURFACE_ALT,
        border_radius=10,
        border=borda(),
        content=ft.Column(
            spacing=2,
            controls=[
                ft.Text(rotulo, color=T.TEXT_MUTED, size=9.5, weight=ft.FontWeight.W_600),
                ft.Text(formatar_moeda(valor), color=cor_valor, size=14, weight=ft.FontWeight.BOLD),
            ],
        ),
    )


def card_pote(
    pote: dict,
    on_click=None,
    on_liberar: Callable[[int, bool], None] | None = None,
    on_editar_rapido: Callable[[dict], None] | None = None,
) -> ft.Container:
    gasto = float(pote.get("gasto") or 0)
    previsto = float(pote.get("previsto") or 0)
    gasto_ant = float(pote.get("gasto_mes_anterior") or 0)
    restante = round(previsto - gasto, 2)
    qtd = int(pote.get("qtd_transacoes") or 0)
    posicao = int(pote.get("posicao") or 0)
    nome_pote = pote.get("nome") or "Pote"
    cor_pote = TT.cor_pote_adaptativa(posicao, nome_pote, pote.get("cor"))
    perc_pote = float(pote.get("percentual") or 0)
    tipo_comp = pote.get("tipo_comportamento") or ""
    modo_pote = pote.get("modo_pote") or ""

    eh_auto = (modo_pote == "auto" or tipo_comp == "auto_ajustavel") and posicao in (1, 2, 3, 5)
    eh_dia_a_dia = (posicao == 2 or tipo_comp == "base_mes_anterior") and not eh_auto
    eh_prazeres = (posicao == 4 or tipo_comp == "caixa_livre_prazeres")
    eh_liberdade = (posicao == 6 or tipo_comp == "caixa_livre_investimento")

    # Regra unificada: apenas Prazeres pode ficar vermelho ("Excedido")
    excedido = eh_prazeres and (gasto - previsto) > 0.005
    sem_receita = previsto <= 0 and gasto <= 0 and not eh_auto

    ancora_extra: list[ft.Control] = []

    if eh_auto:
        # Potes Auto-Ajustáveis (Contas Fixas, Metas, Evolução): Zero Retenção!
        pct = 100.0 if gasto > 0 else 0.0
        cor_barra, cor_valor = cor_pote, T.TEXT_PRIMARY
        bg_b, txt_b = TT.estilo_badge_adaptativo(cor_pote, solido=False)
        badge = _badge(f"Auto · {_pct_br(perc_pote)}", txt_b, bg=bg_b)
        borda_card = borda()
        txt_restante = ft.Text(
            "Auto-ajustado (+R$ 0,00 retido)" if gasto > 0 else "Sem lançamentos no mês",
            color=T.TEXT_MUTED,
            size=11,
        )
    elif eh_prazeres:
        # Prazeres (Pote 4): Divisão da Sobra + Âncora Mês Anterior + Isolamento Absoluto
        deficit_coberto = float(pote.get("deficit_coberto_por_prazeres") or 0)
        auto_ajuste = bool(pote.get("auto_ajuste_ativo")) or (deficit_coberto > 0.005)
        if excedido or restante < -0.005:
            pct = 100.0
            cor_barra, cor_valor = COR_EXCEDIDO, COR_EXCEDIDO
            badge = _badge("Auto-Ajuste · Excedido" if auto_ajuste else "Excedido", COR_EXCEDIDO)
            borda_card = borda(color=T.cor_com_opacidade(COR_EXCEDIDO, 0.52))
            txt_restante = ft.Text(
                f"{formatar_moeda(abs(restante))} acima do limite",
                color=COR_EXCEDIDO,
                size=11,
                weight=ft.FontWeight.W_600,
            )
        else:
            pct = (gasto / previsto * 100) if previsto > 0 else 0.0
            cor_barra, cor_valor = cor_pote, T.TEXT_PRIMARY
            bg_b, txt_b = TT.estilo_badge_adaptativo(cor_pote, solido=False)
            badge = _badge(f"{_pct_br(perc_pote)} · Sobra", txt_b, bg=bg_b)
            borda_card = borda(color=T.cor_com_opacidade(cor_pote, 0.25))
            txt_restante = ft.Text(
                f"+{formatar_moeda(max(0.0, restante))} disponível",
                color=cor_pote,
                size=11,
                weight=ft.FontWeight.W_600,
            )
        if deficit_coberto > 0.005:
            bg_aa, fg_aa = TT.estilo_badge_adaptativo(T.WARNING, solido=False)
            ancora_extra.append(
                ft.Container(
                    padding=pad(h=7, v=2),
                    border_radius=6,
                    bgcolor=bg_aa,
                    content=ft.Text(
                        f"⚖️ Cobriu {formatar_moeda(deficit_coberto)} dos potes prioritários",
                        color=fg_aa,
                        size=10,
                        weight=ft.FontWeight.W_600,
                    ),
                )
            )
        if gasto_ant > 0.005:
            ancora_extra.append(
                ft.Text(f"Mês passado: {formatar_moeda(gasto_ant)}", color=T.TEXT_MUTED, size=10.5)
            )
    elif eh_liberdade:
        # Liberdade (Pote 6): Divisão da Sobra (Meta para Guardar) ou Guardado no mês fechado
        pct = (gasto / previsto * 100) if previsto > 0 else (100.0 if gasto > 0 else 0.0)
        cor_barra, cor_valor = cor_pote, T.TEXT_PRIMARY
        bg_b, txt_b = TT.estilo_badge_adaptativo(cor_pote, solido=True)
        eh_fech_lib = (modo_pote == "fechado")
        badge = _badge(
            f"{_pct_br(perc_pote)} · {'Guardado' if eh_fech_lib else 'Guardar'}",
            txt_b,
            bg=bg_b,
        )
        borda_card = borda(color=T.cor_com_opacidade(cor_pote, 0.25))
        if eh_fech_lib:
            txt_restante = ft.Text(
                "Guardado no mês! 🎉" if gasto > 0.005 else "Sem aportes no mês",
                color=T.RECEITA if gasto > 0.005 else T.TEXT_MUTED,
                size=11,
                weight=ft.FontWeight.W_600 if gasto > 0.005 else ft.FontWeight.NORMAL,
            )
        elif previsto > 0 and restante <= 0.005:
            txt_restante = ft.Text("Meta do mês atingida! 🎉", color=T.RECEITA, size=11, weight=ft.FontWeight.W_600)
        else:
            txt_restante = ft.Text(
                f"+{formatar_moeda(max(0.0, restante))} p/ guardar",
                color=cor_pote,
                size=11,
                weight=ft.FontWeight.W_600,
            )
    elif eh_dia_a_dia:
        # Dia a Dia (Pote 2): Base Mês Anterior (com Colchão) + Ajuste Rápido
        pct = (gasto / previsto * 100) if previsto > 0 else (100.0 if gasto > 0 else 0.0)
        if excedido:
            cor_barra, cor_valor = COR_EXCEDIDO, COR_EXCEDIDO
            badge = _badge("Excedido", COR_EXCEDIDO)
            borda_card = borda(color=T.cor_com_opacidade(COR_EXCEDIDO, 0.50))
            txt_restante = ft.Text(f"{formatar_moeda(abs(restante))} acima do limite", color=COR_EXCEDIDO, size=11)
        else:
            cor_barra, cor_valor = cor_pote, T.TEXT_PRIMARY
            bg_b, txt_b = TT.estilo_badge_adaptativo(cor_pote, solido=False)
            rot_modo = (
                "Manual" if modo_pote == "manual"
                else ("Média 3m" if modo_pote == "media_3m" else ("Histórico" if modo_pote == "historico" else "Base mês ant."))
            )
            badge = _badge(f"{rot_modo} · {_pct_br(perc_pote)}", txt_b, bg=bg_b)
            borda_card = borda()
            if pote.get("liberado"):
                txt_restante = ft.Text(
                    f"Sobra liberada: +{formatar_moeda(float(pote.get('liberado_valor') or 0))}",
                    color="#06B6D4", size=11, weight=ft.FontWeight.W_600,
                )
            else:
                txt_restante = ft.Text(f"+{formatar_moeda(max(0.0, restante))} retido (colchão)", color=T.RECEITA, size=11)
        if gasto_ant > 0.005 and modo_pote == "manual":
            ancora_extra.append(
                ft.Text(f"Mês passado: {formatar_moeda(gasto_ant)}", color=T.TEXT_MUTED, size=10.5)
            )
    elif sem_receita:
        pct = 0.0
        cor_barra, cor_valor = cor_pote, T.TEXT_PRIMARY
        badge = _badge("Sem receita", T.TEXT_MUTED, bg=T.SURFACE_ALT)
        borda_card = borda()
        txt_restante = ft.Text("Sem movimentação", color=T.TEXT_MUTED, size=11)
    elif excedido:
        pct = (gasto / previsto * 100) if previsto > 0 else 100.0
        cor_barra, cor_valor = COR_EXCEDIDO, COR_EXCEDIDO
        badge = _badge("Excedido", COR_EXCEDIDO)
        borda_card = borda(color=T.cor_com_opacidade(COR_EXCEDIDO, 0.50))
        txt_restante = ft.Text(f"{formatar_moeda(abs(restante))} acima do limite", color=COR_EXCEDIDO, size=11)
    else:
        # Pote manual ou mês histórico fechado
        pct = (gasto / previsto * 100) if previsto > 0 else 0.0
        cor_barra, cor_valor = cor_pote, T.TEXT_PRIMARY
        bg_b, txt_b = TT.estilo_badge_adaptativo(cor_pote, solido=False)
        pref = "Manual · " if modo_pote == "manual" else ""
        badge = _badge(f"{pref}{_pct_br(perc_pote)}", txt_b, bg=bg_b)
        borda_card = borda()
        txt_restante = ft.Text(f"+{formatar_moeda(max(0.0, restante))} retido no pote", color=T.RECEITA, size=11)

    rotulo_qtd = "transação" if qtd == 1 else "transações"

    # Botão discreto de ajuste rápido no card de Dia a Dia (pos 2)
    btn_edit_rapido: list[ft.Control] = []
    if eh_dia_a_dia and on_editar_rapido and modo_pote != "historico":
        btn_edit_rapido.append(
            ft.Container(
                padding=pad(all_=4),
                border_radius=7,
                bgcolor=T.SURFACE_ALT,
                border=borda(1, T.BORDER),
                ink=True,
                tooltip="Ajuste rápido do teto de Dia a Dia",
                on_click=lambda _, pt=dict(pote): on_editar_rapido(pt),
                content=ft.Icon(ft.Icons.EDIT_ROUNDED, size=13, color=T.TEXT_MUTED),
            )
        )

    # Ação 'Liberar Sobra' APENAS para potes explicitamente em modo manual (nunca nos potes Auto!)
    acao_liberar: list[ft.Control] = []
    if on_liberar and not eh_auto and modo_pote == "manual" and posicao in (1, 3, 5):
        if pote.get("liberado"):
            acao_liberar.append(
                ft.OutlinedButton(
                    content=ft.Row(
                        spacing=6, tight=True, alignment=ft.MainAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.UNDO_ROUNDED, size=14, color=T.TEXT_MUTED),
                            ft.Text("Restaurar reserva", size=11.5, color=T.TEXT_MUTED, weight=ft.FontWeight.W_600),
                        ],
                    ),
                    on_click=lambda _, pos=posicao: on_liberar(pos, False),
                    style=ft.ButtonStyle(
                        side=ft.BorderSide(1, T.BORDER),
                        shape=ft.RoundedRectangleBorder(radius=9),
                        padding=pad(h=10, v=6),
                    ),
                )
            )
        elif restante > 0.005 and previsto > 0:
            acao_liberar.append(
                ft.FilledTonalButton(
                    content=ft.Row(
                        spacing=6, tight=True, alignment=ft.MainAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.LOCK_OPEN_ROUNDED, size=14, color="#06B6D4"),
                            ft.Text("Liberar Sobra", size=11.5, color="#06B6D4", weight=ft.FontWeight.W_700),
                        ],
                    ),
                    tooltip=f"Libera {formatar_moeda(restante)} para o Caixa Livre",
                    on_click=lambda _, pos=posicao: on_liberar(pos, True),
                    style=ft.ButtonStyle(
                        bgcolor=T.cor_com_opacidade("#06B6D4", 0.10),
                        shape=ft.RoundedRectangleBorder(radius=9),
                        padding=pad(h=10, v=6),
                    ),
                )
            )

    rotulo_gasto = "JÁ GUARDADO" if eh_liberdade else "GASTO REAL"
    rotulo_limite = (
        f"META ({_pct_br(perc_pote)})"
        if eh_liberdade
        else f"LIMITE ({_pct_br(perc_pote)})"
    )

    return ft.Container(
        col={"xs": 12, "sm": 6, "md": 4},
        padding=pad(all_=15),
        bgcolor=T.SURFACE,
        border_radius=14,
        border=borda_card,
        on_click=on_click,
        ink=bool(on_click),
        content=ft.Column(
            spacing=10,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(
                            spacing=8,
                            expand=True,
                            controls=[
                                ft.Container(width=10, height=10, bgcolor=cor_pote, border_radius=5),
                                ft.Text(
                                    nome_pote,
                                    color=T.TEXT_PRIMARY,
                                    size=14,
                                    weight=ft.FontWeight.BOLD,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                    expand=True,
                                ),
                            ],
                        ),
                        ft.Row(
                            spacing=5,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[badge, *btn_edit_rapido],
                        ),
                    ],
                ),
                ft.ProgressBar(
                    value=min(max(pct / 100.0, 0.0), 1.0),
                    bar_height=7,
                    color=cor_barra,
                    bgcolor=T.SURFACE_ALT,
                    border_radius=4,
                ),
                ft.Row(
                    spacing=10,
                    controls=[
                        _caixa_valor(rotulo_gasto, gasto, cor_valor),
                        _caixa_valor(rotulo_limite, previsto, T.TEXT_PRIMARY),
                    ],
                ),
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Column(spacing=1, expand=True, controls=[txt_restante, *ancora_extra]),
                        ft.Row(
                            spacing=4,
                            tight=True,
                            controls=[
                                ft.Icon(ft.Icons.RECEIPT_LONG_OUTLINED, color=T.TEXT_MUTED, size=13),
                                ft.Text(f"{qtd} {rotulo_qtd}", color=T.TEXT_MUTED, size=11),
                            ],
                        ),
                    ],
                ),
                *acao_liberar,
            ],
        ),
    )


class SecaoPotesController:
    """
    Controlador da Seção dos 6 Potes com sincronização instantânea via .update()
    quando o usuário arrasta o Slider '% Guardar' ou faz ajuste rápido em Dia a Dia.
    """

    def __init__(
        self,
        page: ft.Page | None,
        resumo: dict,
        nav_func: Callable[[str], None] | None = None,
        on_ajustar: Callable[[Any], None] | None = None,
        on_liberar: Callable[[int, bool], None] | None = None,
        on_editar_rapido: Callable[[dict], None] | None = None,
    ):
        self.page = page
        self.on_liberar = on_liberar
        self.on_editar_rapido = on_editar_rapido
        self.resumo = resumo
        self.nav_func = nav_func
        self.on_ajustar = on_ajustar
        self.potes = resumo.get("potes") or []

        self.row_cards = ft.ResponsiveRow(
            spacing=14,
            run_spacing=14,
            controls=self._montar_cards(),
        )

        self.column = self._construir_coluna()

    def _montar_cards(self) -> list[ft.Control]:
        return [
            card_pote(
                p,
                (lambda _, pid=p.get("id"): self.nav_func(pid)) if self.nav_func else None,
                on_liberar=self.on_liberar,
                on_editar_rapido=self.on_editar_rapido,
            )
            for p in self.potes
        ]

    def _construir_coluna(self) -> ft.Column:
        sem_pote = self.resumo.get("sem_pote") or {}
        renda = float(self.resumo.get("renda") or 0)
        mes_ref = self.resumo.get("mes_referencia") or self.resumo.get("mes_ref")
        ano_ref = self.resumo.get("ano_referencia") or self.resumo.get("ano_ref")
        eh_fechado = bool(self.resumo.get("eh_mes_fechado", False))

        rot_mes = ""
        if mes_ref and ano_ref:
            try:
                m_idx = int(mes_ref)
                nm = MESES_NOMES[m_idx - 1][:3] if 1 <= m_idx <= 12 else str(mes_ref)
                rot_mes = f"Encerrado · {nm}/{ano_ref}" if eh_fechado else f"Dinâmico · {nm}/{ano_ref}"
            except Exception:
                pass

        if renda > 0:
            subtitulo = (
                f"Receita do período: {formatar_moeda(renda)} · "
                + (
                    "Mês encerrado · Potes auto-ajustados · Sobra/estouro real em Prazeres"
                    if eh_fechado
                    else "Fixos/Metas/Evolução auto-ajustáveis · Sobra dividida entre Prazeres e Liberdade"
                )
            )
            badge_header = _badge(f"Receita: {formatar_moeda(renda)}", T.PRIMARY)
        else:
            subtitulo = "Sem receitas registradas no período selecionado — sobra zerada"
            badge_header = _badge("0 Receitas", T.WARNING)

        badges_row = [
            ft.Text("Metas Financeiras (6 Potes)", color=T.TEXT_PRIMARY, size=16, weight=ft.FontWeight.BOLD),
            badge_header,
        ]
        if rot_mes:
            badges_row.append(_badge(rot_mes, T.TEXT_MUTED if eh_fechado else T.RECEITA))
        deficit_global = float(self.resumo.get("deficit_coberto_por_prazeres") or 0)
        if deficit_global > 0.005 or bool(self.resumo.get("auto_ajuste_ativo")):
            bg_aa_h, fg_aa_h = TT.estilo_badge_adaptativo(T.WARNING, solido=False)
            rot_aa = (
                f"⚖️ Auto-Ajuste: {formatar_moeda(deficit_global)} → Prazeres"
                if deficit_global > 0.005
                else "⚖️ Auto-Ajuste Ativo"
            )
            badges_row.append(_badge(rot_aa, fg_aa_h, bg=bg_aa_h))

        cabecalho = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.END,
            controls=[
                ft.Column(
                    spacing=3,
                    expand=True,
                    controls=[
                        ft.Row(spacing=8, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER, controls=badges_row),
                        ft.Text(subtitulo, color=T.TEXT_MUTED, size=11.5),
                    ],
                ),
                ft.TextButton(
                    content=ft.Text("Ajustar metas do mês ›", color=T.WARNING, size=12, weight=ft.FontWeight.W_600),
                    on_click=self.on_ajustar,
                ) if self.on_ajustar else ft.Container(),
            ],
        )

        controles: list[ft.Control] = [cabecalho, ft.Container(height=12), self.row_cards]

        qtd_sem = int(sem_pote.get("qtd") or 0)
        if qtd_sem > 0:
            controles += [
                ft.Container(height=12),
                ft.Container(
                    padding=pad(h=16, v=12),
                    bgcolor=T.SURFACE,
                    border_radius=12,
                    border=borda(color=T.cor_com_opacidade(T.WARNING, 0.40)),
                    content=ft.Row(
                        spacing=10,
                        controls=[
                            ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, color=T.WARNING, size=18),
                            ft.Text(
                                f"{qtd_sem} despesa(s) sem pote no período — {formatar_moeda(float(sem_pote.get('total') or 0))}",
                                color=T.TEXT_PRIMARY,
                                size=12,
                                expand=True,
                            ),
                        ],
                    ),
                ),
            ]

        return ft.Column(spacing=0, controls=controles)

    def atualizar_potes_em_tempo_real(self, novos_potes: list[dict]):
        """Atualiza imediatamente os cards dos 6 potes na tela via .update()."""
        if not novos_potes:
            return
        self.potes = novos_potes
        self.row_cards.controls = self._montar_cards()
        if self.page:
            try:
                self.page.update()
            except Exception:
                pass


def secao_potes(
    resumo: dict,
    nav_func=None,
    on_ajustar=None,
    page: ft.Page | None = None,
    on_liberar=None,
    on_editar_rapido=None,
) -> ft.Column | SecaoPotesController:
    """Constrói a seção visual dos 6 Potes do período filtrado."""
    ctrl = SecaoPotesController(
        page=page,
        resumo=resumo,
        nav_func=nav_func,
        on_ajustar=on_ajustar,
        on_liberar=on_liberar,
        on_editar_rapido=on_editar_rapido,
    )
    col = ctrl.column
    col.controller = ctrl
    col.atualizar_potes = ctrl.atualizar_potes_em_tempo_real
    return col
