"""
=============================================================================
DemBase v3 — tests/test_dembox_faturas.py
Testes automatizados para DemBox Faturas:
  1. Fatura paga via Cartões/Transações com Guardado == 0 -> oculta
     automaticamente e não conta em Em risco / Falta guardar.
  2. Fatura paga pelo botão Pagar Fatura do DemBox -> some imediatamente
     após o pagamento sem exigir F5.
  3. Fatura paga com Guardado > 0 -> estado verde/neutro ('Fatura já paga'),
     sem 'Em risco' nem 'Pagar Fatura', exibindo apenas 'Retirar' e
     'Mover p/ outro Box'; some assim que o saldo reservado zera.
  4. Faturas em aberto de outros cartões (MercadoPago, Itaú, Inter) seguem
     visíveis com vencimentos e valores corretos.
=============================================================================
"""
from __future__ import annotations

import os
import sys
from datetime import date
from unittest.mock import patch

import flet as ft

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core import dembox_fatura as DF
from views.widgets.dembox_fatura_ui import montar_secao_fatura
import services.supabase_client as db


class _FakePageFatura:
    def __init__(self):
        self.width = 400
        self.height = 800
        self.overlay = []
        self.session = {"periodo": {"mes": 12, "ano": 2026}}
        self.loop = None
        self.theme_mode = ft.ThemeMode.DARK

    def update(self):
        pass


def _extrair_textos(ctrl) -> list[str]:
    textos: list[str] = []
    if ctrl is None:
        return textos
    if isinstance(ctrl, ft.Text) and ctrl.value:
        textos.append(str(ctrl.value))
    content = getattr(ctrl, "content", None)
    if content is not None:
        textos.extend(_extrair_textos(content))
    controls = getattr(ctrl, "controls", None)
    if isinstance(controls, list):
        for c in controls:
            textos.extend(_extrair_textos(c))
    return textos


def test_fatura_paga_via_cartoes_ou_transacoes_com_guardado_zero_oculta_automaticamente():
    hoje = date(2026, 12, 7)
    # Santander Master: fatura 12/2026 (R$ 226,84) paga + parcela futura distante em 11/2027
    faturas_santander = [
        {
            "id": "fat-sm-dez26",
            "mes": 12,
            "ano": 2026,
            "valor_total": 226.84,
            "valor_pago": 226.84,
            "status": "paga",
            "data_fechamento": "2026-11-30",
            "data_vencimento": "2026-12-07",
            "data_pagamento": "2026-12-07",
        },
        {
            "id": "fat-sm-nov27",
            "mes": 11,
            "ano": 2027,
            "valor_total": 38.80,
            "valor_pago": 0.0,
            "status": "aberta",
            "data_fechamento": "2027-10-31",
            "data_vencimento": "2027-11-07",
        },
    ]

    sit = DF.calcular_situacao(faturas_santander, [], hoje=hoje, mes_ref=12, ano_ref=2026)
    assert sit.fatura == 0.0
    assert sit.falta == 0.0
    assert sit.fatura_paga is True
    assert sit.ocultar is True
    assert sit.status != DF.STATUS_RISCO

    # Também funciona se todas as despesas da fatura foram marcadas como Pagas (mesmo sem status='paga')
    fatura_desp_pagas = [
        {
            "id": "fat-sm-dez26",
            "mes": 12,
            "ano": 2026,
            "valor_total": 226.84,
            "valor_pago": 0.0,
            "status": "aberta",
            "data_fechamento": "2026-11-30",
            "data_vencimento": "2026-12-07",
            "todas_despesas_pagas": True,
        }
    ]
    sit2 = DF.calcular_situacao(fatura_desp_pagas, [], hoje=hoje, mes_ref=12, ano_ref=2026)
    assert sit2.fatura_paga is True
    assert sit2.ocultar is True

    # Lista visível filtra o box oculto e resumo não contabiliza falta/risco
    boxes = [{"id": "box-sm", "nome": "Fatura Santander Master", "situacao": sit, "movimentos": []}]
    visiveis = DF.filtrar_boxes_visiveis(boxes)
    assert visiveis == []
    resumo = DF.somar_resumo(b["situacao"] for b in visiveis)
    assert resumo == {"guardado": 0.0, "meta": 0.0, "falta": 0.0}


def test_fatura_paga_com_guardado_positivo_exibe_estado_neutro_e_some_ao_zerar():
    hoje = date(2026, 12, 7)
    fatura_paga = [
        {
            "id": "fat-sm-dez26",
            "mes": 12,
            "ano": 2026,
            "valor_total": 226.84,
            "valor_pago": 226.84,
            "status": "paga",
            "data_fechamento": "2026-11-30",
            "data_vencimento": "2026-12-07",
            "data_pagamento": "2026-12-07",
        }
    ]
    movs_com_saldo = [{"tipo": "aporte", "valor": 100.00, "status": "efetivado"}]
    sit_sobra = DF.calcular_situacao(fatura_paga, movs_com_saldo, hoje=hoje, mes_ref=12, ano_ref=2026)

    assert sit_sobra.ocultar is False
    assert sit_sobra.fatura_paga is True
    assert sit_sobra.status == DF.STATUS_PAGA_COM_SALDO
    assert sit_sobra.guardado == 100.00
    assert sit_sobra.falta == 0.0

    # Renderização real na UI: NÃO exibe 'Em risco', '+ Guardar' nem 'Pagar Fatura'; exibe 'Retirar' e 'Mover'
    page = _FakePageFatura()
    box_sobra = {
        "id": "box-sm",
        "nome": "Fatura Santander Master",
        "cor": "#EF4444",
        "cartoes": {"nome": "Santander Master"},
        "situacao": sit_sobra,
        "movimentos": movs_com_saldo,
    }
    raiz, recarregar, obter_totais, _buscar = montar_secao_fatura(page)
    recarregar(([box_sobra], []))

    textos = _extrair_textos(raiz)
    assert any("Fatura já paga" in t for t in textos)
    assert not any("Em risco" in t for t in textos)
    assert not any("Pagar Fatura" in t for t in textos)
    assert "Guardar" not in textos
    assert "Retirar" in textos
    assert "Mover p/ outro Box" in textos
    assert obter_totais()["falta"] == 0.0
    assert obter_totais()["guardado"] == 100.00

    # Assim que o usuário retira os R$ 100,00 -> saldo zera e card some automaticamente
    movs_zerados = movs_com_saldo + [{"tipo": "retirada", "valor": 100.00, "status": "efetivado"}]
    sit_zerada = DF.calcular_situacao(fatura_paga, movs_zerados, hoje=hoje, mes_ref=12, ano_ref=2026)
    assert sit_zerada.ocultar is True
    box_zerado = dict(box_sobra, situacao=sit_zerada, movimentos=movs_zerados)
    recarregar(([box_zerado], []))
    assert obter_totais()["qtd"] == 0
    assert obter_totais()["guardado"] == 0.0


def test_pagar_fatura_pelo_dembox_some_imediatamente_e_mantem_outros_cartoes_abertos():
    hoje = date(2026, 12, 7)
    estado_sm = {
        "id": "fat-sm-dez26",
        "mes": 12,
        "ano": 2026,
        "valor_total": 226.84,
        "valor_pago": 0.0,
        "status": "aberta",
        "data_fechamento": "2026-11-30",
        "data_vencimento": "2026-12-07",
        "data_pagamento": None,
    }
    outros_cartoes = [
        ("box-mp", "MercadoPago", "fat-mp-dez26", 110.16, "2026-12-12", "2026-12-19"),
        ("box-itau", "Itaú", "fat-itau-dez26", 383.89, "2026-12-16", "2026-12-23"),
        ("box-inter", "Inter", "fat-inter-dez26", 120.90, "2026-12-24", "2026-12-30"),
    ]

    def _montar_boxes_atuais():
        boxes = [
            {
                "id": "box-sm",
                "nome": "Fatura Santander Master",
                "cor": "#EF4444",
                "cartoes": {"nome": "Santander Master"},
                "faturas": [dict(estado_sm)],
                "movimentos": [],
                "situacao": DF.calcular_situacao([estado_sm], [], hoje=hoje, mes_ref=12, ano_ref=2026),
            }
        ]
        for bid, cnome, fid, vtot, dfech, dvenc in outros_cartoes:
            fat = {
                "id": fid,
                "mes": 12,
                "ano": 2026,
                "valor_total": vtot,
                "valor_pago": 0.0,
                "status": "aberta",
                "data_fechamento": dfech,
                "data_vencimento": dvenc,
            }
            boxes.append({
                "id": bid,
                "nome": f"Fatura {cnome}",
                "cor": "#8B5CF6",
                "cartoes": {"nome": cnome},
                "faturas": [fat],
                "movimentos": [],
                "situacao": DF.calcular_situacao([fat], [], hoje=hoje, mes_ref=12, ano_ref=2026),
            })
        return boxes

    page = _FakePageFatura()
    with (
        patch.object(db, "listar_boxes_fatura", side_effect=lambda **_kw: _montar_boxes_atuais()),
        patch.object(db, "listar_cartoes_sem_box_fatura", return_value=[]),
    ):
        raiz, recarregar, obter_totais, _buscar = montar_secao_fatura(page)

        # Antes do pagamento: 4 cartões visíveis (Santander Master + MercadoPago + Itaú + Inter)
        recarregar()
        assert obter_totais()["qtd"] == 4
        assert round(obter_totais()["falta"], 2) == round(226.84 + 110.16 + 383.89 + 120.90, 2)

        # Simula pagamento integral da Santander Master (via DemBox Pagar Fatura ou Cartões)
        estado_sm["status"] = "paga"
        estado_sm["valor_pago"] = 226.84
        estado_sm["data_pagamento"] = "2026-12-07"

        # Recarrega imediatamente (mesmo fluxo de _executar após pagar_fatura_box)
        recarregar()
        tot_pos = obter_totais()
        assert tot_pos["qtd"] == 3
        assert round(tot_pos["falta"], 2) == round(110.16 + 383.89 + 120.90, 2)

        textos_pos = _extrair_textos(raiz)
        assert "Santander Master" not in textos_pos
        assert "MercadoPago" in textos_pos
        assert "Itaú" in textos_pos
        assert "Inter" in textos_pos
