"""
=============================================================================
DemBase v3 — views/widgets/competencia_pote6_widget.py  (Flet 1.0.1)
Bloco contextual "Descontar de qual mês?" (Competência do Orçamento)
exibido EXCLUSIVAMENTE quando o Pote 6 (posicao == 6) está selecionado.
Reutilizado em:
  - Modal Novo Lançamento / Edição (lancamento_form.py)
  - Modal Novo Aporte na tela de Investimentos (investimentos_view.py)
  - Modal Separar / Investir Sobra do Dashboard (investimentos_view.py)
=============================================================================
"""
from __future__ import annotations

from datetime import date
from typing import Callable, Optional

import flet as ft

from core import theme as T
from core.constants import formatar_moeda
from core.potes import (
    calcular_mes_competencia,
    descrever_competencia_pote6,
    mes_anterior_de,
)
from core.theme import borda, pad
from core.theme_tokens import cor_investimento_adaptativa
import services.potes_service as potes_svc


_MESES_ABREV = ("", "Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")
_MESES_NOMES = (
    "", "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
)


def _obter_sobra_mes_anterior_cache(ano_ant: int, mes_ant: int) -> Optional[float]:
    """
    Consulta em 0ms (somente RAM) a sobra conhecida do mês anterior, se disponível.
    Nunca dispara HTTP para não travar a abertura do modal.
    """
    try:
        res = potes_svc.obter_resumo_potes_cache_mes(ano_ant, mes_ant)
        if not isinstance(res, dict):
            return None
        # Sobra real = receitas - despesas (saldo do mês) ou sobra_livre_disponivel
        renda = float(res.get("renda") or 0.0)
        gasto = float(res.get("total_gasto") or 0.0)
        saldo_mes = round(renda - gasto, 2)
        if saldo_mes > 0.005:
            return saldo_mes
        cl = res.get("caixa_livre") or {}
        sobra_cl = float(cl.get("sobra_livre_disponivel") or 0.0)
        if sobra_cl > 0.005:
            return round(sobra_cl, 2)
        return None
    except Exception:
        return None


def _detectar_modo_inicial(data_ref: date, comp: Optional[date]) -> str:
    if comp is None:
        return "este_mes"
    if comp.year == data_ref.year and comp.month == data_ref.month:
        return "este_mes"
    ano_a, mes_a = mes_anterior_de(data_ref)
    if comp.year == ano_a and comp.month == mes_a:
        return "mes_anterior"
    return "outro_mes"


class CompetenciaPote6Selector(ft.Container):
    """
    Seletor contextual de 3 pílulas de 1 clique para competência orçamentária
    de aportes/investimentos (Pote 6):
      1. 📅 Este mês ({Mmm/Ano})
      2. ⏪ Sobra de {Mês Anterior} (com dica de sobra em cache)
      3. 🗓️ Outro mês... (abre seletor compacto Mês / Ano)
    """

    def __init__(
        self,
        data_ref: Optional[date] = None,
        competencia_inicial: Optional[date] = None,
        on_change: Optional[Callable[[Optional[date]], None]] = None,
        visible: bool = False,
    ):
        self._data_ref: date = data_ref or date.today()
        self._competencia_mes: Optional[date] = (
            date(competencia_inicial.year, competencia_inicial.month, 1)
            if isinstance(competencia_inicial, date)
            else None
        )
        self._on_change = on_change
        self._modo: str = _detectar_modo_inicial(self._data_ref, self._competencia_mes)

        ano_ant, mes_ant = mes_anterior_de(self._data_ref)
        self._custom_mes: int = (
            self._competencia_mes.month
            if self._modo == "outro_mes" and self._competencia_mes
            else mes_ant
        )
        self._custom_ano: int = (
            self._competencia_mes.year
            if self._modo == "outro_mes" and self._competencia_mes
            else ano_ant
        )

        cor_inv = cor_investimento_adaptativa(solido=False)

        self.row_pilulas = ft.Row(spacing=6, run_spacing=6, wrap=True)

        self.dd_mes_custom = ft.Dropdown(
            label="Mês",
            value=str(self._custom_mes),
            options=[
                ft.dropdown.Option(str(m), _MESES_NOMES[m])
                for m in range(1, 13)
            ],
            expand=True,
            on_select=self._ao_mudar_custom,
            **T.dropdown_estilo(content_padding=pad(h=10, v=7), text_size=12),
        )
        ano_base = self._data_ref.year
        anos_op = sorted({ano_base - 2, ano_base - 1, ano_base, ano_base + 1, self._custom_ano})
        self.dd_ano_custom = ft.Dropdown(
            label="Ano",
            value=str(self._custom_ano),
            options=[ft.dropdown.Option(str(a), str(a)) for a in anos_op],
            width=105,
            on_select=self._ao_mudar_custom,
            **T.dropdown_estilo(content_padding=pad(h=10, v=7), text_size=12),
        )
        self.row_outro_mes = ft.Row(
            spacing=8,
            visible=(self._modo == "outro_mes"),
            controls=[self.dd_mes_custom, self.dd_ano_custom],
        )

        self.lbl_legenda = ft.Text(
            descrever_competencia_pote6(self._data_ref, self._competencia_mes),
            size=11,
            color=T.TEXT_MUTED,
            italic=False,
        )

        self._render_pilulas()

        conteudo = ft.Column(
            spacing=7,
            tight=True,
            controls=[
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(
                            spacing=6,
                            tight=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Icon(ft.Icons.CALENDAR_MONTH_ROUNDED, size=14, color=cor_inv),
                                ft.Text(
                                    "Descontar de qual mês?",
                                    size=11.5,
                                    weight=ft.FontWeight.W_700,
                                    color=T.TEXT_PRIMARY,
                                ),
                            ],
                        ),
                        ft.Container(
                            padding=pad(h=6, v=2),
                            border_radius=6,
                            bgcolor=T.cor_com_opacidade(cor_inv, 0.13),
                            content=ft.Text(
                                "Competência do Orçamento",
                                size=9.5,
                                weight=ft.FontWeight.W_600,
                                color=cor_inv,
                            ),
                        ),
                    ],
                ),
                self.row_pilulas,
                self.row_outro_mes,
                self.lbl_legenda,
            ],
        )

        super().__init__(
            visible=visible,
            padding=pad(h=11, v=9),
            border_radius=12,
            bgcolor=T.cor_com_opacidade(cor_inv, 0.07),
            border=borda(1, T.cor_com_opacidade(cor_inv, 0.27)),
            content=conteudo,
        )

    @property
    def competencia_mes(self) -> Optional[date]:
        return self._competencia_mes

    @property
    def modo(self) -> str:
        return self._modo

    def _safe_update(self):
        try:
            self.update()
        except Exception:
            pass

    def _render_pilulas(self):
        cor_inv = cor_investimento_adaptativa(solido=False)
        cor_inv_solido = cor_investimento_adaptativa(solido=True)
        ano_ant, mes_ant = mes_anterior_de(self._data_ref)
        mes_atual_abrev = f"{_MESES_ABREV[self._data_ref.month]}/{self._data_ref.year}"
        mes_ant_nome = _MESES_NOMES[mes_ant]
        sobra_ant = _obter_sobra_mes_anterior_cache(ano_ant, mes_ant)

        def _criar_pilula(chave: str, titulo: str, subtitulo: Optional[str] = None) -> ft.Container:
            ativo = (self._modo == chave)
            controles_txt: list[ft.Control] = [
                ft.Text(
                    titulo,
                    size=11.5,
                    weight=ft.FontWeight.W_700 if ativo else ft.FontWeight.W_600,
                    color="#FFFFFF" if ativo else T.TEXT_PRIMARY,
                    max_lines=1,
                )
            ]
            if subtitulo:
                controles_txt.append(
                    ft.Text(
                        subtitulo,
                        size=9.5,
                        weight=ft.FontWeight.W_600,
                        color="#E0E7FF" if ativo else cor_inv,
                        max_lines=1,
                    )
                )
            return ft.Container(
                padding=pad(h=10, v=6),
                border_radius=10,
                bgcolor=cor_inv_solido if ativo else T.SURFACE,
                border=borda(1.2 if ativo else 1, cor_inv if ativo else T.BORDER),
                ink=True,
                on_click=lambda _, m=chave: self._selecionar_modo(m),
                content=ft.Column(
                    spacing=1,
                    tight=True,
                    controls=controles_txt,
                ),
            )

        sub_ant = f"Sobra: {formatar_moeda(sobra_ant)}" if (sobra_ant and sobra_ant > 0.005) else None
        sub_outro = (
            f"{_MESES_ABREV[self._custom_mes]}/{self._custom_ano}"
            if self._modo == "outro_mes"
            else None
        )

        self.row_pilulas.controls = [
            _criar_pilula("este_mes", f"📅 Este mês ({mes_atual_abrev})"),
            _criar_pilula("mes_anterior", f"⏪ Sobra de {mes_ant_nome}", sub_ant),
            _criar_pilula("outro_mes", "🗓️ Outro mês...", sub_outro),
        ]

    def _selecionar_modo(self, novo_modo: str):
        self._modo = novo_modo
        self._competencia_mes = calcular_mes_competencia(
            self._data_ref,
            novo_modo,
            mes_custom=self._custom_mes,
            ano_custom=self._custom_ano,
        )
        self.row_outro_mes.visible = (novo_modo == "outro_mes")
        self.lbl_legenda.value = descrever_competencia_pote6(self._data_ref, self._competencia_mes)
        self._render_pilulas()
        self._safe_update()
        if callable(self._on_change):
            self._on_change(self._competencia_mes)

    def _ao_mudar_custom(self, _=None):
        try:
            self._custom_mes = int(self.dd_mes_custom.value or self._custom_mes)
        except (TypeError, ValueError):
            pass
        try:
            self._custom_ano = int(self.dd_ano_custom.value or self._custom_ano)
        except (TypeError, ValueError):
            pass
        self._modo = "outro_mes"
        self._competencia_mes = calcular_mes_competencia(
            self._data_ref,
            "outro_mes",
            mes_custom=self._custom_mes,
            ano_custom=self._custom_ano,
        )
        self.lbl_legenda.value = descrever_competencia_pote6(self._data_ref, self._competencia_mes)
        self._render_pilulas()
        self._safe_update()
        if callable(self._on_change):
            self._on_change(self._competencia_mes)

    def atualizar_data_ref(self, nova_data: date, atualizar_ui: bool = True):
        """Atualiza a data bancária de referência mantendo coerência das pílulas e da legenda."""
        if not isinstance(nova_data, date):
            return
        self._data_ref = nova_data
        if self._modo == "mes_anterior":
            self._competencia_mes = calcular_mes_competencia(self._data_ref, "mes_anterior")
        elif self._modo == "este_mes":
            self._competencia_mes = None
        else:
            self._competencia_mes = calcular_mes_competencia(
                self._data_ref,
                "outro_mes",
                mes_custom=self._custom_mes,
                ano_custom=self._custom_ano,
            )
        self.lbl_legenda.value = descrever_competencia_pote6(self._data_ref, self._competencia_mes)
        self._render_pilulas()
        if atualizar_ui:
            self._safe_update()
        if callable(self._on_change):
            self._on_change(self._competencia_mes)

    def definir_visivel(self, visivel: bool, resetar_se_oculto: bool = True, atualizar_ui: bool = True):
        mudou = (self.visible != bool(visivel))
        self.visible = bool(visivel)
        if not self.visible and resetar_se_oculto and self._competencia_mes is not None:
            self._modo = "este_mes"
            self._competencia_mes = None
            self.row_outro_mes.visible = False
            self.lbl_legenda.value = descrever_competencia_pote6(self._data_ref, None)
            self._render_pilulas()
            if callable(self._on_change):
                self._on_change(None)
        elif self.visible and mudou:
            self._render_pilulas()
        if atualizar_ui:
            self._safe_update()
