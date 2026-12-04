"""
=============================================================================
DemBase v3 — views/widgets/trabalho_dashboard_card.py  (Flet 1.0.1)
Card Resumo Discreto de Perfis de Trabalho para o Dashboard Principal.
- Isolamento CLT: retorna ft.Container(visible=False) se não houver perfis ativos.
- Exibe Receita x Despesa / Lucro do período filtrado e atalho de 1 toque
  para abrir o Painel do Trabalhador (/trabalho/:perfil_trabalho_id).
- 100% compatível com Dark & Light Mode (WCAG AA via core/theme_tokens.py).
=============================================================================
"""
from __future__ import annotations

import math
from typing import Any, Callable, Optional

import flet as ft

from core import theme as T
from core.theme import pad, borda
from core import theme_tokens as TT
from core.constants import formatar_moeda
from core.responsive import is_mobile
from core.trabalho import formatar_titulo_perfil_trabalho


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def _cor_tipo_trabalho(tipo: str | None) -> tuple[str, str]:
    """Retorna (cor_hex_adaptativa, emoji) para o tipo de perfil de trabalho."""
    t = str(tipo or "").strip().lower()
    if t == "servicos":
        cor = "#C084FC" if T.IS_DARK else "#7C3AED"
        return cor, "💼"
    cor = "#38BDF8" if T.IS_DARK else "#0284C7"
    return cor, "🏍️"


def _extrair_perfis_resumo(resumo: dict | None) -> list[dict]:
    """Extrai de forma resiliente a lista de perfis ativos do payload de resumo."""
    if not isinstance(resumo, dict):
        return []
    perfis = resumo.get("perfis")
    if isinstance(perfis, list) and perfis:
        return [p for p in perfis if isinstance(p, dict)]
    if resumo.get("perfil_trabalho_id") or resumo.get("id"):
        return [resumo]
    return []


def _navegar_perfil(page: ft.Page, perfil_id: str, on_abrir_perfil: Optional[Callable] = None) -> None:
    if not perfil_id:
        return
    if callable(on_abrir_perfil):
        on_abrir_perfil(perfil_id)
        return
    try:
        from core.nav import ir_trabalho
        ir_trabalho(page, perfil_id)
    except Exception:
        try:
            from core.router import navegar
            navegar(page, f"/trabalho/{perfil_id}")
        except Exception:
            pass


def criar_card_resumo_trabalho(
    page: ft.Page,
    resumo: dict | None,
    on_abrir_perfil: Optional[Callable[[str], None]] = None,
) -> ft.Control:
    """
    Cria o Card Resumo Discreto dos Perfis de Trabalho no Dashboard.
    Retorna `ft.Container(visible=False)` se não houver perfis ativos (Isolamento CLT).
    """
    if not isinstance(resumo, dict):
        return ft.Container(visible=False)

    if resumo.get("tem_perfis") is False:
        return ft.Container(visible=False)

    perfis = _extrair_perfis_resumo(resumo)
    qtd_ativos = int(resumo.get("qtd_perfis_ativos", len(perfis)) or 0)
    if qtd_ativos <= 0 or not perfis:
        return ft.Container(visible=False)

    mobile = is_mobile(page)

    # Totais consolidados (com fallback para soma dos perfis)
    bruto = _safe_float(
        resumo.get("total_receita")
        if resumo.get("total_receita") is not None
        else resumo.get("faturamento_bruto")
        if resumo.get("faturamento_bruto") is not None
        else resumo.get("total_receitas")
        if resumo.get("total_receitas") is not None
        else sum(
            _safe_float(p.get("receita_bruta", p.get("faturamento_bruto", p.get("total_receitas", p.get("receitas", 0)))))
            for p in perfis
        )
    )
    despesas = _safe_float(
        resumo.get("total_despesa")
        if resumo.get("total_despesa") is not None
        else resumo.get("despesas_operacionais")
        if resumo.get("despesas_operacionais") is not None
        else resumo.get("total_despesas")
        if resumo.get("total_despesas") is not None
        else sum(
            _safe_float(p.get("despesas_operacionais", p.get("total_despesas", p.get("despesas", 0))))
            for p in perfis
        )
    )
    lucro = _safe_float(
        resumo.get("total_lucro")
        if resumo.get("total_lucro") is not None
        else resumo.get("lucro_liquido")
        if resumo.get("lucro_liquido") is not None
        else resumo.get("lucro")
        if resumo.get("lucro") is not None
        else (bruto - despesas)
    )
    a_receber = _safe_float(
        resumo.get("total_pendente")
        if resumo.get("total_pendente") is not None
        else resumo.get("a_receber_pendente")
        if resumo.get("a_receber_pendente") is not None
        else sum(
            _safe_float(p.get("receita_pendente", p.get("a_receber_pendente", p.get("total_pendente", 0))))
            for p in perfis
        )
    )

    cor_lucro = T.RECEITA if lucro >= 0 else T.DESPESA
    bg_lucro, txt_lucro = TT.estilo_badge_adaptativo(cor_lucro)

    primeiro = perfis[0]
    primeiro_id = str(primeiro.get("id") or primeiro.get("perfil_trabalho_id") or "")
    cor_tipo, _ = _cor_tipo_trabalho(primeiro.get("tipo"))
    cor_destaque = TT.adaptar_cor(primeiro.get("cor") or cor_tipo)
    primeiro_titulo = formatar_titulo_perfil_trabalho(primeiro.get("nome"), primeiro.get("membro_nome"))
    icone_header_ctrl = (
        TT.criar_icone_perfil_trabalho(
            icone_salvo=primeiro.get("icone"),
            tipo=primeiro.get("tipo"),
            nome=primeiro_titulo,
            cor=cor_destaque,
            size=19,
        )
        if len(perfis) == 1
        else ft.Icon(ft.Icons.WORK_ROUNDED, color=cor_destaque, size=19)
    )

    titulo_card = (
        primeiro_titulo
        if len(perfis) == 1
        else f"Perfis de Trabalho ({len(perfis)})"
    )
    subtitulo_card = (
        "Atividade autônoma no período"
        if len(perfis) == 1
        else "Resumo consolidado das atividades no período"
    )

    badges_topo: list[ft.Control] = []
    if a_receber > 0.005:
        bg_pend, txt_pend = TT.estilo_badge_adaptativo(T.WARNING)
        badges_topo.append(
            ft.Container(
                padding=pad(h=8, v=3),
                border_radius=999,
                bgcolor=bg_pend,
                content=ft.Text(
                    f"⏳ {formatar_moeda(a_receber)}",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=txt_pend,
                ),
                tooltip="Repasses pendentes a receber no período",
            )
        )

    def _bloco_metrica(label: str, valor: float, cor: str, destaque: bool = False) -> ft.Control:
        return ft.Column(
            spacing=2,
            tight=True,
            controls=[
                ft.Text(label, size=11, color=T.TEXT_MUTED, weight=ft.FontWeight.W_500),
                ft.Text(
                    formatar_moeda(valor),
                    size=15 if (destaque and not mobile) else 13.5,
                    weight=ft.FontWeight.W_700 if destaque else ft.FontWeight.W_600,
                    color=cor,
                    no_wrap=True,
                ),
            ],
        )

    # Chips de atalho rápido (quando há múltiplos perfis) ou botão único (quando há 1 perfil)
    if len(perfis) == 1:
        atalho_ctrl: ft.Control = ft.Container(
            padding=pad(h=10, v=6),
            border_radius=10,
            bgcolor=TT.estilo_badge_adaptativo(cor_destaque)[0],
            border=borda(1, T.cor_com_opacidade(cor_destaque, 0.27)),
            ink=True,
            on_click=lambda _, pid=primeiro_id: _navegar_perfil(page, pid, on_abrir_perfil),
            content=ft.Row(
                spacing=4,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text(
                        "Abrir Painel",
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color=cor_destaque,
                    ),
                    ft.Icon(ft.Icons.ARROW_FORWARD_IOS_ROUNDED, size=12, color=cor_destaque),
                ],
            ),
        )
        linha_perfis: ft.Control | None = None
    else:
        atalho_ctrl = ft.Container(
            padding=pad(h=8, v=4),
            border_radius=999,
            bgcolor=bg_lucro,
            content=ft.Text(
                f"Lucro {formatar_moeda(lucro)}",
                size=11.5,
                weight=ft.FontWeight.W_700,
                color=txt_lucro,
            ),
        )
        chips_perfis: list[ft.Control] = []
        for p in perfis:
            pid = str(p.get("id") or p.get("perfil_trabalho_id") or "")
            p_nome = formatar_titulo_perfil_trabalho(p.get("nome"), p.get("membro_nome"))
            p_cor_base, _ = _cor_tipo_trabalho(p.get("tipo"))
            p_cor = TT.adaptar_cor(p.get("cor") or p_cor_base)
            p_icone_ctrl = TT.criar_icone_perfil_trabalho(
                icone_salvo=p.get("icone"),
                tipo=p.get("tipo"),
                nome=p_nome,
                cor=p_cor,
                size=15,
            )
            p_lucro = _safe_float(
                p.get("lucro_liquido")
                if p.get("lucro_liquido") is not None
                else (
                    _safe_float(p.get("faturamento_bruto", p.get("total_receitas", 0)))
                    - _safe_float(p.get("despesas_operacionais", p.get("total_despesas", 0)))
                )
            )
            p_bg, p_txt = TT.estilo_badge_adaptativo(p_cor)
            chips_perfis.append(
                ft.Container(
                    padding=pad(h=10, v=5),
                    border_radius=10,
                    bgcolor=p_bg,
                    border=borda(1, T.cor_com_opacidade(p_cor, 0.25)),
                    ink=True,
                    on_click=lambda _, _pid=pid: _navegar_perfil(page, _pid, on_abrir_perfil),
                    content=ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            p_icone_ctrl,
                            ft.Text(p_nome, size=12, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY),
                            ft.Text(
                                formatar_moeda(p_lucro),
                                size=11.5,
                                weight=ft.FontWeight.W_700,
                                color=T.RECEITA if p_lucro >= 0 else T.DESPESA,
                            ),
                            ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, size=14, color=p_txt),
                        ],
                    ),
                )
            )
        linha_perfis = ft.Row(controls=chips_perfis, wrap=True, spacing=8, run_spacing=8)

    header = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Row(
                spacing=10,
                expand=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Container(
                        width=36,
                        height=36,
                        border_radius=10,
                        bgcolor=TT.estilo_badge_adaptativo(cor_destaque)[0],
                        alignment=ft.Alignment(0, 0),
                        content=icone_header_ctrl,
                    ),
                    ft.Column(
                        spacing=1,
                        tight=True,
                        expand=True,
                        controls=[
                            ft.Text(
                                titulo_card,
                                size=14,
                                weight=ft.FontWeight.W_700,
                                color=T.TEXT_PRIMARY,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                            ft.Text(
                                subtitulo_card,
                                size=11.5,
                                color=T.TEXT_MUTED,
                                max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS,
                            ),
                        ],
                    ),
                ],
            ),
            ft.Row(
                spacing=8,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[*badges_topo, atalho_ctrl],
            ),
        ],
    )

    metricas_row = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        wrap=mobile,
        spacing=14,
        run_spacing=8,
        controls=[
            _bloco_metrica("Receita Bruta", bruto, T.RECEITA),
            _bloco_metrica("Despesas", despesas, T.DESPESA),
            _bloco_metrica("Lucro Real", lucro, cor_lucro, destaque=True),
        ],
    )

    conteudo_col: list[ft.Control] = [
        header,
        ft.Divider(height=1, color=T.BORDER),
        metricas_row,
    ]
    if linha_perfis is not None:
        conteudo_col.append(linha_perfis)

    return ft.Container(
        padding=pad(h=16, v=14),
        bgcolor=T.SURFACE,
        border_radius=16,
        border=borda(1, T.BORDER),
        ink=(len(perfis) == 1),
        on_click=(
            (lambda _, pid=primeiro_id: _navegar_perfil(page, pid, on_abrir_perfil))
            if len(perfis) == 1
            else None
        ),
        content=ft.Column(
            spacing=10,
            tight=True,
            controls=conteudo_col,
        ),
    )
