"""
=============================================================================
DemBase v3 — views/widgets/ajuste_pote_panel.py  (Flet 1.0.1)
Painel inline compartilhado (Desktop & Mobile, Dark & Light Mode) para
"Ajuste de Saldo" (Conta) e "Ajuste de Fatura" (Cartão):
  - Oculto enquanto abs(novo_valor - valor_original) < 0.01
  - Preview da diferença com cor semântica (âmbar/coral negativo, esmeralda positivo)
  - Seletor obrigatório dos 6 Potes oficiais (inicia SEM pré-seleção)
  - Blindagem Flet 1.0.1: zero `expand` em `Row(wrap=True)`, zero `Container(alignment=...)`
    sem `width` explícito, zero `None` em `controls`.
=============================================================================
"""
from __future__ import annotations

from typing import Any, Callable, Iterable

import flet as ft

from core import theme as T
from core import theme_tokens as TT
from core.ajustes import (
    TOLERANCIA_DELTA,
    calcular_delta,
    construir_plano_ajuste,
    listar_potes_oficiais_ui,
)
from core.theme import borda, pad


class AjustePotePanel:
    """Componente reutilizável de preview de diferença + seletor obrigatório dos 6 Potes."""

    def __init__(
        self,
        origem: str,
        valor_original: float,
        potes: Iterable | None = None,
        *,
        is_dark: bool | None = None,
        on_change_pote: Callable[[dict | None], None] | None = None,
    ) -> None:
        self.origem = "fatura" if str(origem).strip().lower() == "fatura" else "conta"
        self.valor_original = round(float(valor_original or 0.0), 2)
        self.novo_valor = self.valor_original
        self.potes_oficiais = listar_potes_oficiais_ui(potes)
        self.on_change_pote = on_change_pote

        tk = T.get_desktop_tokens(is_dark if is_dark is not None else T.modo_escuro_ativo())
        self._tk = tk
        self._is_dark = bool(tk["is_dark"])

        self._pote_sel_id: str | None = None
        self._erro_ativo: bool = False

        self.lbl_preview = ft.Text(
            "",
            size=12,
            weight=ft.FontWeight.W_600,
            color=tk["on_surface"],
        )
        self.box_preview = ft.Container(
            data="ajuste_pote_preview",
            padding=pad(h=10, v=8),
            border_radius=8,
            bgcolor=tk["surface_container_high"],
            border=borda(1, tk["outline"]),
            content=self.lbl_preview,
        )

        self.lbl_titulo_pote = ft.Text(
            "Vincular ao pote *",
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=tk["on_surface_variant"],
        )
        self.lbl_erro = ft.Text(
            "Selecione um pote para registrar o ajuste",
            size=11,
            weight=ft.FontWeight.W_600,
            color=tk["error"],
            visible=False,
        )
        self.row_chips = ft.Row(
            data="ajuste_pote_chips",
            spacing=6,
            run_spacing=6,
            wrap=True,
            controls=[],
        )
        self.box_seletor = ft.Container(
            padding=pad(h=8, v=8),
            border_radius=10,
            bgcolor=tk["surface_container"],
            border=borda(1, tk["outline"]),
            content=ft.Column(
                spacing=6,
                tight=True,
                controls=[
                    self.lbl_titulo_pote,
                    self.row_chips,
                    self.lbl_erro,
                ],
            ),
        )

        self.control = ft.Container(
            data="ajuste_pote_panel",
            visible=False,
            padding=pad(v=2),
            content=ft.Column(
                spacing=8,
                tight=True,
                controls=[
                    self.box_preview,
                    self.box_seletor,
                ],
            ),
        )

        self._render_chips(emitir_update=False)

    @property
    def exige_pote(self) -> bool:
        delta = calcular_delta(self.valor_original, self.novo_valor)
        return abs(delta) >= TOLERANCIA_DELTA

    @property
    def pote_selecionado_id(self) -> str | None:
        return self._pote_sel_id

    @property
    def pote_selecionado_dict(self) -> dict[str, Any] | None:
        if not self._pote_sel_id:
            return None
        for p in self.potes_oficiais:
            if str(p["id"]).lower() == str(self._pote_sel_id).lower():
                return dict(p)
        return None

    def _cor_pote_adaptada(self, p: dict[str, Any]) -> str:
        return TT.cor_pote_adaptativa(
            posicao=int(p["posicao"]),
            nome=str(p["nome"]),
            cor_salva=str(p["cor"]),
            is_dark=self._is_dark,
        )

    def _render_chips(self, emitir_update: bool = False) -> None:
        chips: list[ft.Control] = []
        for p in self.potes_oficiais:
            pid = str(p["id"])
            pnome = str(p["nome"])
            pcor = self._cor_pote_adaptada(p)
            ativo = bool(self._pote_sel_id and pid.lower() == self._pote_sel_id.lower())
            chips.append(
                ft.Container(
                    data=f"ajuste_pote_chip_{p['posicao']}",
                    padding=pad(h=10, v=6),
                    border_radius=10,
                    bgcolor=T.blend_hex(self._tk["surface_container"], pcor, 0.20 if self._is_dark else 0.14)
                    if ativo
                    else self._tk["surface_container_high"],
                    border=borda(1.6 if ativo else 1, pcor if ativo else self._tk["outline"]),
                    ink=True,
                    on_click=lambda _, k_id=pid: self.selecionar_pote(k_id, emitir_update=True),
                    content=ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=8,
                                height=8,
                                border_radius=4,
                                bgcolor=pcor,
                            ),
                            ft.Text(
                                pnome,
                                size=11.5,
                                weight=ft.FontWeight.BOLD if ativo else ft.FontWeight.W_500,
                                color=self._tk["on_surface"] if ativo else self._tk["on_surface_variant"],
                            ),
                        ],
                    ),
                )
            )
        self.row_chips.controls = chips
        if emitir_update:
            try:
                self.row_chips.update()
            except Exception:
                pass

    def selecionar_pote(self, pote_id: str | None, emitir_update: bool = True) -> None:
        self._pote_sel_id = str(pote_id).strip() if pote_id else None
        self._erro_ativo = False
        self.lbl_erro.visible = False
        self.box_seletor.border = borda(1, self._tk["outline"])
        self._render_chips(emitir_update=False)
        if emitir_update:
            try:
                self.box_seletor.update()
            except Exception:
                pass
        if callable(self.on_change_pote):
            self.on_change_pote(self.pote_selecionado_dict)

    def atualizar_valor(self, novo_valor: float, emitir_update: bool = True) -> None:
        self.novo_valor = round(float(novo_valor or 0.0), 2)
        if not self.exige_pote:
            self.control.visible = False
            self._erro_ativo = False
            self.lbl_erro.visible = False
            self.box_seletor.border = borda(1, self._tk["outline"])
            if emitir_update:
                try:
                    self.control.update()
                except Exception:
                    pass
            return

        plano = construir_plano_ajuste(
            self.origem,
            self.valor_original,
            self.novo_valor,
            pote_ref=1,  # apenas para calcular sinal/preview sem exigir seleção prévia
            potes_usuario=self.potes_oficiais,
        )
        eh_pos = plano["efeito"] == "positivo"
        cor_sem = self._tk["primary"] if eh_pos else "#F59E0B"
        self.lbl_preview.value = plano["preview_texto"]
        self.lbl_preview.color = cor_sem
        self.box_preview.bgcolor = T.blend_hex(
            self._tk["surface_container"],
            cor_sem,
            0.14 if self._is_dark else 0.10,
        )
        self.box_preview.border = borda(1, T.blend_hex(self._tk["surface_container"], cor_sem, 0.35))
        self.control.visible = True
        if emitir_update:
            try:
                self.control.update()
            except Exception:
                pass

    def validar_selecao(self, emitir_update: bool = True) -> bool:
        if not self.exige_pote:
            return True
        if self._pote_sel_id:
            self._erro_ativo = False
            self.lbl_erro.visible = False
            self.box_seletor.border = borda(1, self._tk["outline"])
            if emitir_update:
                try:
                    self.box_seletor.update()
                except Exception:
                    pass
            return True

        self._erro_ativo = True
        self.lbl_erro.visible = True
        self.box_seletor.border = borda(1.5, self._tk["error"])
        if emitir_update:
            try:
                self.box_seletor.update()
            except Exception:
                pass
        return False
