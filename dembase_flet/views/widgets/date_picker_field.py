"""
=============================================================================
DemBase v3 — views/widgets/date_picker_field.py (Flet 1.0.1)
Componente unificado e reutilizável de seletor de data no padrão brasileiro:
- Exibição SEMPRE em formato DD/MM/YYYY (nunca YYYY-MM-DD cru para o usuário).
- Área inteira clicável abrindo instantaneamente o calendário do DemBase
  (abrir_seletor_data_modal, Flet 1.0.1 nativo via page.show_dialog, sem lag).
- Atalhos rápidos opcionais em pílulas (ex: Ontem | Hoje | Calendário).
- Contraste calibrado para Modo Dark e Modo Light (core/theme.py).
=============================================================================
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Callable, Iterable

import flet as ft

from core import theme as T
from core.theme import pad, borda
from views.widgets.custom_date_picker import (
    abrir_seletor_data_modal,
    converter_para_date,
    DIAS_SEMANA_COMPLETO,
)


def _rotulo_relativo(d: date) -> str:
    hoje = date.today()
    if d == hoje:
        return "Hoje"
    if d == hoje - timedelta(days=1):
        return "Ontem"
    if d == hoje + timedelta(days=1):
        return "Amanhã"
    return DIAS_SEMANA_COMPLETO[d.weekday()]


class DatePickerField(ft.Column):
    """
    Seletor de data oficial do DemBase (padrão DD/MM/YYYY).

    Propriedades úteis:
      - `field.data_selecionada` -> `datetime.date`
      - `field.iso_value` -> `"YYYY-MM-DD"` (para persistência no Supabase)
      - `field.br_value` -> `"DD/MM/YYYY"` (para exibição em textos/feedbacks)
      - `field.value` -> alias de `iso_value` (compatibilidade com código que lê `.value`)
    """

    def __init__(
        self,
        page: ft.Page,
        label: str = "Data",
        data_inicial: date | datetime | str | None = None,
        on_change: Callable[[date], None] | None = None,
        mostrar_atalhos: bool = True,
        atalhos: Iterable[str] = ("ontem", "hoje"),
        titulo_modal: str | None = None,
        subtexto_auto: bool = True,
        cor_destaque: str | None = None,
        compacto: bool = False,
    ):
        super().__init__(spacing=6, tight=True)
        self._page = page
        self.label = label
        self._titulo_modal = titulo_modal or label
        self._cb = on_change
        self._mostrar_atalhos = mostrar_atalhos
        self._atalhos = tuple(str(a).strip().lower() for a in atalhos)
        self._subtexto_auto = subtexto_auto
        self._cor_destaque = cor_destaque or T.PRIMARY
        self._compacto = compacto
        self._data: date = converter_para_date(data_inicial, permitir_none=False)

        self.txt_data_br = ft.Text(
            self._data.strftime("%d/%m/%Y"),
            size=14 if not compacto else 13,
            weight=ft.FontWeight.BOLD,
            color=T.TEXT_PRIMARY,
        )
        self.txt_subtexto = ft.Text(
            _rotulo_relativo(self._data),
            size=11,
            color=T.TEXT_MUTED,
            visible=subtexto_auto,
        )

        self.card_campo = ft.Container(
            content=ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Row(
                        spacing=10,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                content=ft.Icon(
                                    ft.Icons.CALENDAR_MONTH_ROUNDED,
                                    color=self._cor_destaque,
                                    size=18 if not compacto else 16,
                                ),
                                padding=pad(all_=7 if not compacto else 6),
                                bgcolor=ft.Colors.with_opacity(0.14, self._cor_destaque),
                                border_radius=8,
                            ),
                            ft.Column(
                                spacing=1,
                                tight=True,
                                controls=[
                                    ft.Text(
                                        self.label,
                                        size=10.5,
                                        color=T.TEXT_MUTED,
                                        weight=ft.FontWeight.W_600,
                                    ),
                                    ft.Row(
                                        spacing=6,
                                        tight=True,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        controls=[
                                            self.txt_data_br,
                                            ft.Text("·", size=11, color=T.TEXT_MUTED, visible=subtexto_auto),
                                            self.txt_subtexto,
                                        ],
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Icon(
                        ft.Icons.EDIT_CALENDAR_ROUNDED,
                        color=T.TEXT_MUTED,
                        size=18,
                    ),
                ],
            ),
            padding=pad(h=12, v=9 if not compacto else 7),
            bgcolor=T.SURFACE,
            border_radius=12,
            border=borda(1, T.BORDER),
            ink=True,
            tooltip=f"Clique para alterar {self.label.lower()}",
            on_click=self.abrir_calendario,
        )

        self.row_atalhos = ft.Row(spacing=6, wrap=True, visible=mostrar_atalhos)
        if mostrar_atalhos:
            self._reconstruir_atalhos()

        self.controls = [self.card_campo]
        if mostrar_atalhos:
            self.controls.append(self.row_atalhos)

    def _reconstruir_atalhos(self):
        hoje = date.today()
        mapa_datas = {
            "ontem": ("Ontem", hoje - timedelta(days=1)),
            "hoje": ("Hoje", hoje),
            "amanha": ("Amanhã", hoje + timedelta(days=1)),
        }
        self.row_atalhos.controls.clear()
        for chave in self._atalhos:
            if chave not in mapa_datas:
                continue
            lbl, dt_val = mapa_datas[chave]
            ativo = (self._data == dt_val)
            self.row_atalhos.controls.append(
                ft.Container(
                    content=ft.Text(
                        lbl,
                        size=11,
                        weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                        color=T.ON_PRIMARY if ativo else T.TEXT_PRIMARY,
                    ),
                    padding=pad(h=10, v=4),
                    bgcolor=self._cor_destaque if ativo else T.SURFACE_ALT,
                    border_radius=12,
                    border=borda(1, self._cor_destaque if ativo else T.BORDER),
                    ink=True,
                    on_click=lambda _, dt=dt_val: self.definir_data(dt, emitir=True),
                )
            )

        # Pílula de acesso direto ao calendário completo
        self.row_atalhos.controls.append(
            ft.Container(
                content=ft.Row(
                    spacing=4,
                    tight=True,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.CALENDAR_TODAY_ROUNDED, size=12, color=self._cor_destaque),
                        ft.Text(
                            "Escolher data",
                            size=11,
                            weight=ft.FontWeight.W_600,
                            color=self._cor_destaque,
                        ),
                    ],
                ),
                padding=pad(h=10, v=4),
                bgcolor=ft.Colors.with_opacity(0.10, self._cor_destaque),
                border_radius=12,
                border=borda(1, ft.Colors.with_opacity(0.35, self._cor_destaque)),
                ink=True,
                on_click=self.abrir_calendario,
            )
        )

    def abrir_calendario(self, _=None):
        abrir_seletor_data_modal(
            page=self._page,
            data_inicial=self._data,
            on_select=lambda nova_dt: self.definir_data(nova_dt, emitir=True),
            titulo=self._titulo_modal,
        )

    def definir_data(self, nova_data: date | datetime | str, emitir: bool = False):
        self._data = converter_para_date(nova_data, permitir_none=False)
        self.txt_data_br.value = self._data.strftime("%d/%m/%Y")
        if self._subtexto_auto:
            self.txt_subtexto.value = _rotulo_relativo(self._data)
        if self._mostrar_atalhos:
            self._reconstruir_atalhos()
        try:
            if self.page:
                self.update()
        except Exception:
            pass
        if emitir and callable(self._cb):
            self._cb(self._data)

    @property
    def data_selecionada(self) -> date:
        return self._data

    @property
    def iso_value(self) -> str:
        return self._data.isoformat()

    @property
    def br_value(self) -> str:
        return self._data.strftime("%d/%m/%Y")

    @property
    def value(self) -> str:
        return self._data.isoformat()
