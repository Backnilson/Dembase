"""
=============================================================================
DemBase v3 — tests/test_calendario_pilula_dembox.py
Testes unitários e de regressão para a pílula visual de DemBox (Cofrinho)
nas células do Calendário Financeiro (Dashboard + Calendário Completo):
  1. Dia com 1 gasto de DemBox (03/12/2026 · Moto · R$ 74,00 · #EC4899):
     gera a pílula visual com a cor da própria DemBox, ícone de cofrinho
     e o valor 'R$ 74,00'.
  2. Dia com 2+ DemBoxes diferentes: soma os valores e usa a cor dedicada
     de DemBox (#EC4899 Dark / #DB2777 Light).
  3. Garantia anti-regressão contábil: entradas_dia, saidas_dia, saldo_dia,
     despesas_acum, saldo_acumulado e teto_seguro permanecem 0,00.
=============================================================================
"""
from __future__ import annotations

import os
import sys

import flet as ft

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from views.widgets.calendario_raio_x import (
    calcular_raio_x_dia,
    construir_pilula_dembox_calendario,
    resumir_gastos_dembox_visual,
)
from views.widgets.calendario_dashboard_card import secao_calendario_dashboard


def _dia_03_dez_moto_74() -> dict:
    return {
        "data": "2026-12-03",
        "dia": 3,
        "mes": 12,
        "ano": 2026,
        "no_mes_atual": True,
        "no_periodo_filtro": True,
        "total_receitas": 0.0,
        "total_despesas": 0.0,
        "total_despesas_consumo": 0.0,
        "total_investimentos": 0.0,
        "despesas_conta": 0.0,
        "despesas_cartao": 0.0,
        "qtd_lancamentos": 1,
        "lancamentos": [
            {
                "id": "dd0fe19f-8a47-4680-98cf-90756ef38409",
                "data": "2026-12-03",
                "tipo": "Despesa",
                "subtipo": "Consumo Caixinha",
                "valor": 74.00,
                "descricao": "Troca de óleo da moto",
                "status": "Pago",
                "caixinha_id": "49539a14-26d0-4577-ab32-8a1bfa3172d8",
                "caixinha_nome": "Moto",
                "caixinha_cor": "#EC4899",
                "neutro_caixinha": True,
            }
        ],
    }


def _extrair_pilulas_dembox(ctrl) -> list[ft.Container]:
    achados: list[ft.Container] = []
    if ctrl is None:
        return achados
    if isinstance(ctrl, ft.Container) and isinstance(ctrl.content, ft.Row):
        tem_ic = any(
            isinstance(ch, ft.Icon) and ch.icon == ft.Icons.SAVINGS_ROUNDED
            for ch in (ctrl.content.controls or [])
        )
        if tem_ic:
            achados.append(ctrl)
    content = getattr(ctrl, "content", None)
    if content is not None:
        achados.extend(_extrair_pilulas_dembox(content))
    controls = getattr(ctrl, "controls", None)
    if isinstance(controls, list):
        for c in controls:
            achados.extend(_extrair_pilulas_dembox(c))
    return achados


def test_pilula_visual_dembox_unica_usa_cor_propria_e_valor_74():
    dia = _dia_03_dez_moto_74()
    info = resumir_gastos_dembox_visual(dia["lancamentos"], is_dark=True)
    assert info["total"] == 74.00
    assert info["qtd_boxes"] == 1
    assert info["cor_pilula"] == "#EC4899"
    assert info["cor_texto"] == "#FFFFFF"
    assert info["nome_box"] == "Moto"

    pilula = construir_pilula_dembox_calendario(info, texto_valor="R$ 74,00")
    assert pilula.bgcolor == "#EC4899"
    row = pilula.content
    assert isinstance(row, ft.Row)
    assert any(isinstance(c, ft.Icon) and c.icon == ft.Icons.SAVINGS_ROUNDED for c in row.controls)
    assert any(isinstance(c, ft.Text) and c.value == "R$ 74,00" for c in row.controls)


def test_pilula_visual_multiplas_demboxes_usa_cor_dedicada_dark_e_light():
    lancs = [
        {
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha",
            "valor": 74.00,
            "caixinha_id": "cx-moto",
            "caixinha_nome": "Moto",
            "caixinha_cor": "#10B981",
            "neutro_caixinha": True,
        },
        {
            "tipo": "Despesa",
            "subtipo": "Consumo Caixinha",
            "valor": 26.00,
            "caixinha_id": "cx-casa",
            "caixinha_nome": "Casa",
            "caixinha_cor": "#3B82F6",
            "neutro_caixinha": True,
        },
    ]
    info_dark = resumir_gastos_dembox_visual(lancs, is_dark=True)
    info_light = resumir_gastos_dembox_visual(lancs, is_dark=False)
    assert info_dark["total"] == 100.00
    assert info_dark["qtd_boxes"] == 2
    assert info_dark["cor_pilula"] == "#EC4899"
    assert info_light["cor_pilula"] == "#DB2777"


def test_calendario_dashboard_renderiza_pilula_dembox_e_preserva_contabilidade_zero():
    """
    Garante que o widget do Dashboard renderiza a pílula rosa de R$ 74,00 em 03/12/2026
    E que todos os totalizadores contábeis (entradas, saídas, saldo, acumulados e teto seguro)
    permanecem estritamente 0,00 (sem dupla contagem).
    """
    dia = _dia_03_dez_moto_74()

    # 1. Anti-regressão contábil no Raio-X do dia
    raio_x = calcular_raio_x_dia(
        dia_info=dia,
        vencimentos_dia=[],
        data_inicio_filtro="2026-12-01",
        acumulados_por_dia={
            "2026-12-03": {
                "data_inicio_acum": "2026-12-01",
                "receitas_acum": 0.0,
                "despesas_total_acum": 0.0,
                "despesas_consumo_acum": 0.0,
                "despesas_cartao_acum": 0.0,
                "saldo_acum": 0.0,
                "teto_seguro_apos_dia": 0.0,
                "menor_saldo_apos_dia": 0.0,
            }
        },
    )
    assert raio_x["receita_dia"] == 0.0
    assert raio_x["despesa_dia"] == 0.0
    assert raio_x["despesa_consumo_dia"] == 0.0
    assert raio_x["saldo_dia"] == 0.0
    assert raio_x["despesas_total_acum"] == 0.0
    assert raio_x["saldo_acum"] == 0.0
    assert raio_x["teto_seguro"] == 0.0

    # 2. Renderização real do widget do Calendário no Dashboard
    class _FakePageCal:
        def __init__(self):
            self.width = 1280
            self.height = 800
            self.overlay = []
            self.session = {}
            self.loop = None
            self.theme_mode = ft.ThemeMode.DARK

        def update(self):
            pass

    pacote_cal = {
        "mes": 12,
        "ano": 2026,
        "data_inicio": "2026-12-01",
        "data_fim": "2026-12-31",
        "kpis": {
            "receitas_mes": 0.0,
            "despesas_mes": 0.0,
            "despesas_consumo_mes": 0.0,
            "investimentos_mes": 0.0,
            "resultado_mes": 0.0,
        },
        "dias": [dia],
        "faturas_vencimentos": [],
        "acumulados_por_dia": {
            "2026-12-03": {
                "data_inicio_acum": "2026-12-01",
                "receitas_acum": 0.0,
                "despesas_total_acum": 0.0,
                "saldo_acum": 0.0,
                "teto_seguro_apos_dia": 0.0,
            }
        },
    }

    card = secao_calendario_dashboard(
        page=_FakePageCal(),
        pacote_cal=pacote_cal,
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
    )
    pilulas_cx = _extrair_pilulas_dembox(card)
    assert len(pilulas_cx) == 1
    assert pilulas_cx[0].bgcolor == "#EC4899"
    textos_pil = [c.value for c in pilulas_cx[0].content.controls if isinstance(c, ft.Text)]
    assert any("74" in t for t in textos_pil)
