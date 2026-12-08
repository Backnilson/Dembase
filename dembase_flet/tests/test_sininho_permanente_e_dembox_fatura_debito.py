"""
=============================================================================
DemBase v3 — tests/test_sininho_permanente_e_dembox_fatura_debito.py
Suíte automatizada (pytest, 100% offline/mockada) cobrindo:

PARTE 1 — Central de Notificações (Sininho):
  1. Silenciamento permanente individual ("Não avisar mais") persiste no
     Supabase (`alertas_dispensados`, `modo='permanente'`, `expira_em=None`)
     e remove do contador/lista mesmo após limpar cache/sessão, sem alterar
     a transação nem o saldo bancário.
  2. Atalho em lote "Silenciar antigos (+60d)" silencia contas atrasadas há
     107 dias sem alterar a transação e mantém intactos avisos recentes (5 dias).
  3. UI (Dark & Light Mode) exibe `Adiar (3d)`, `Não avisar mais` e a faixa
     compacta `Silenciar antigos (+60d)` sem violações Flet 1.0.1.

PARTE 2 — DemBox Fatura (Ciclo Contábil Completo ao Centavo):
  4. Conta Santander inicia em R$ 1.013,77; guardar R$ 110,16 (MercadoPago) +
     R$ 383,89 (Itaú) + R$ 120,90 (Inter) = R$ 614,95 reduz Santander para
     EXATAMENTE R$ 398,82 (consolidado R$ 398,85) com 0,00 nos 6 Potes/Categorias.
  5. Pagar Fatura do MercadoPago (R$ 110,16) usando o DemBox zera o guardado
     (0,00), quita a fatura e mantém Santander EXATAMENTE em R$ 398,82 (zero duplo débito).
  6. Retirar R$ 50,00 de uma DemBox Fatura devolve +R$ 50,00 ao Santander (R$ 448,82).
  7. Pagamento com cobertura parcial (fatura R$ 200,00, guardado R$ 120,00)
     debita exatamente R$ 80,00 extras da conta bancária.
  8. `Mover p/ outro Box` não altera o saldo bancário.
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

import flet as ft
import pytest

from core import dembox_fatura as DF
from core import storage as _storage
from core import theme as T
from core.alertas import (
    AlertaFinanceiro,
    LIMIAR_DIAS_ATRASO_ANTIGO,
    eh_aviso_antigo,
    filtrar_avisos_antigos,
    gerar_alertas_despesas_pendentes,
)
from services import alertas_service
from views.widgets import inbox_sheet


# =============================================================================
# HELPERS DE MOCK
# =============================================================================
def _mock_page(width: int = 1280, height: int = 800) -> SimpleNamespace:
    store: dict = {}
    badge_updates: list = []

    class _Session:
        def get(self, k, default=None):
            return store.get(k, default)

        def set(self, k, v):
            store[k] = v

        def remove(self, k):
            store.pop(k, None)

        def clear(self):
            store.clear()

    return SimpleNamespace(
        width=width,
        height=height,
        session=_Session(),
        services=[],
        overlay=[],
        views=[],
        loop=None,
        navigate=lambda r: None,
        update=lambda: None,
        run_task=lambda fn, *a, **kw: None,
        show_dialog=lambda d: None,
        pop_dialog=lambda: None,
        _badge_updates=badge_updates,
        _shell_atualizar_inbox_badge=lambda qtd=None: badge_updates.append(qtd),
    )


def _coletar_textos_e_botoes(ctrl: ft.Control) -> list[str]:
    out: list[str] = []

    def _walk(c):
        if isinstance(c, ft.Text) and c.value:
            out.append(str(c.value))
        elif isinstance(c, (ft.FilledButton, ft.OutlinedButton, ft.TextButton)):
            if isinstance(c.content, str):
                out.append(c.content)
        for attr in ("content", "controls"):
            v = getattr(c, attr, None)
            if v is None:
                continue
            for x in (v if isinstance(v, list) else [v]):
                if isinstance(x, ft.Control):
                    _walk(x)

    _walk(ctrl)
    return out


class _FakeAlertasDB:
    """Simula a tabela `alertas_dispensados` do Supabase em memória."""

    def __init__(self):
        self.rows: dict[tuple[str, str], dict] = {}

    def table(self, name: str):
        assert name == "alertas_dispensados"
        db = self

        class _Query:
            def __init__(self):
                self._uid = None
                self._upsert_data = None

            def select(self, *_):
                return self

            def eq(self, col, val):
                if col == "user_id":
                    self._uid = str(val)
                return self

            def upsert(self, payload, on_conflict=None):
                self._upsert_data = payload if isinstance(payload, list) else [payload]
                return self

            def execute(self):
                if self._upsert_data is not None:
                    for item in self._upsert_data:
                        key = (str(item["user_id"]), str(item["chave_ciclo"]))
                        db.rows[key] = dict(item)
                    return SimpleNamespace(data=list(self._upsert_data))
                dados = [
                    dict(r)
                    for (uid, _), r in db.rows.items()
                    if self._uid is None or uid == self._uid
                ]
                return SimpleNamespace(data=dados)

        return _Query()


# =============================================================================
# PARTE 1 — TESTES DO SININHO (SILENCIAMENTO PERMANENTE & +60 DIAS)
# =============================================================================
def test_sininho_nao_avisar_mais_persiste_e_sobrevive_recarregamento(tmp_path):
    """
    Silenciar permanentemente um aviso individual ('Não avisar mais') grava em
    `alertas_dispensados` com modo='permanente' e expira_em=None, e mesmo após
    limpar sessão, arquivo local e cache em RAM o aviso não volta mais e o lançamento fica intacto.
    """
    uid = "user-test-1"
    hoje = date(2026, 12, 8)
    fake_db = _FakeAlertasDB()
    despesa_antiga = {
        "id": "lanc-antigo-1",
        "tipo": "Despesa",
        "subtipo": "Comum",
        "descricao": "Conta Importada Agosto",
        "valor": 199.90,
        "data": (hoje - timedelta(days=107)).isoformat(),  # 23/08/2026
        "status": "Pendente",
        "forma_movimentacao": "Pix",
        "conta_id": "cta-santander",
    }
    alertas_brutos = gerar_alertas_despesas_pendentes([despesa_antiga], hoje=hoje)
    assert len(alertas_brutos) == 1
    alerta = alertas_brutos[0]
    assert alerta.dias_restantes == -107
    assert eh_aviso_antigo(alerta, LIMIAR_DIAS_ATRASO_ANTIGO) is True

    page = _mock_page()
    prefs_file = tmp_path / "prefs_1.json"

    with mock.patch.object(_storage, "_LOCAL_FILE", prefs_file), \
         mock.patch.object(alertas_service, "db", SimpleNamespace(supabase=fake_db, usuario_atual=lambda: SimpleNamespace(id=uid))), \
         mock.patch.object(alertas_service, "_coletar_alertas_brutos", return_value=list(alertas_brutos)):
        alertas_service.invalidar_cache_alertas()
        assert len(alertas_service.listar_avisos_ativos(page=page, user_id=uid, forcar=True)) == 1

        # Silenciamento permanente individual
        alertas_service.dispensar_aviso(
            page=page,
            user_id=uid,
            chave_ciclo=alerta.chave_ciclo,
            dias_validade=3650,
            modo="permanente",
        )

        # Persiste no banco com modo='permanente' e expira_em=None
        registro = fake_db.rows[(uid, alerta.chave_ciclo)]
        assert registro["modo"] == "permanente"
        assert registro["expira_em"] is None

        # Simula novo login / outro dispositivo (sessão vazia + prefs locais vazias + cache limpo)
        if prefs_file.exists():
            prefs_file.unlink()
        nova_page = _mock_page()
        alertas_service.invalidar_cache_alertas()
        ativos_apos_reload = alertas_service.listar_avisos_ativos(page=nova_page, user_id=uid, forcar=True)
        assert ativos_apos_reload == []
        assert alertas_service.contar_avisos_ativos(page=nova_page, user_id=uid, forcar=True) == 0

    # Transação original jamais foi alterada ou paga
    assert despesa_antiga["status"] == "Pendente"


def test_sininho_silenciar_antigos_60d_mantem_recentes_e_nao_altera_transacoes(tmp_path):
    """
    `silenciar_avisos_antigos` silencia contas atrasadas há 107 dias (> 60d),
    mantém intactos avisos recentes (atrasado há 5 dias) e não altera lançamentos.
    """
    uid = "user-test-2"
    hoje = date(2026, 12, 8)
    fake_db = _FakeAlertasDB()

    lanc_107d = {
        "id": "lanc-107d",
        "tipo": "Despesa",
        "subtipo": "Comum",
        "descricao": "Internet Antiga Importada",
        "valor": 120.00,
        "data": (hoje - timedelta(days=107)).isoformat(),
        "status": "Pendente",
        "forma_movimentacao": "Pix",
    }
    lanc_75d = {
        "id": "lanc-75d",
        "tipo": "Despesa",
        "subtipo": "Comum",
        "descricao": "Luz Antiga Importada",
        "valor": 210.00,
        "data": (hoje - timedelta(days=75)).isoformat(),
        "status": "Pendente",
        "forma_movimentacao": "Pix",
    }
    lanc_5d = {
        "id": "lanc-5d",
        "tipo": "Despesa",
        "subtipo": "Comum",
        "descricao": "Água Recente",
        "valor": 85.00,
        "data": (hoje - timedelta(days=5)).isoformat(),
        "status": "Pendente",
        "forma_movimentacao": "Pix",
    }
    todos_alertas = gerar_alertas_despesas_pendentes([lanc_107d, lanc_75d, lanc_5d], hoje=hoje)
    assert len(todos_alertas) == 3
    antigos = filtrar_avisos_antigos(todos_alertas, limiar_dias=60)
    assert {a.entidade_id for a in antigos} == {"lanc-107d", "lanc-75d"}

    page = _mock_page()
    prefs_file = tmp_path / "prefs_2.json"
    with mock.patch.object(_storage, "_LOCAL_FILE", prefs_file), \
         mock.patch.object(alertas_service, "db", SimpleNamespace(supabase=fake_db, usuario_atual=lambda: SimpleNamespace(id=uid))), \
         mock.patch.object(alertas_service, "_coletar_alertas_brutos", return_value=list(todos_alertas)):
        alertas_service.invalidar_cache_alertas()
        qtd = alertas_service.silenciar_avisos_antigos(page=page, user_id=uid, alertas=todos_alertas, limiar_dias=60)
        assert qtd == 2

        # Após reload com sessão e arquivo local limpos, sobra apenas o aviso recente de 5 dias
        if prefs_file.exists():
            prefs_file.unlink()
        nova_page = _mock_page()
        alertas_service.invalidar_cache_alertas()
        restantes = alertas_service.listar_avisos_ativos(page=nova_page, user_id=uid, forcar=True)
        assert len(restantes) == 1
        assert restantes[0].entidade_id == "lanc-5d"

    # Nenhuma transação foi paga ou excluída
    assert lanc_107d["status"] == "Pendente"
    assert lanc_75d["status"] == "Pendente"
    assert lanc_5d["status"] == "Pendente"


@pytest.mark.parametrize("modo_tema", ["dark", "light"])
def test_sininho_ui_botoes_e_faixa_antigos_dark_e_light(modo_tema: str):
    """
    Valida que a UI da aba Avisos renderiza `✓ Marcar Pago`, `Adiar (3d)`,
    `Não avisar mais` e a faixa `Silenciar antigos (+60d)` em Dark e Light Mode.
    """
    T.aplicar_paleta(modo_tema)
    hoje = date(2026, 12, 8)
    avisos = gerar_alertas_despesas_pendentes(
        [
            {
                "id": "l-old",
                "tipo": "Despesa",
                "subtipo": "Comum",
                "descricao": "Conta Antiga 107d",
                "valor": 150.0,
                "data": (hoje - timedelta(days=107)).isoformat(),
                "status": "Pendente",
                "forma_movimentacao": "Pix",
            },
            {
                "id": "l-new",
                "tipo": "Despesa",
                "subtipo": "Comum",
                "descricao": "Conta Recente 5d",
                "valor": 90.0,
                "data": (hoje - timedelta(days=5)).isoformat(),
                "status": "Pendente",
                "forma_movimentacao": "Pix",
            },
        ],
        hoje=hoje,
    )
    page = _mock_page()
    with mock.patch.object(inbox_sheet, "listar_inbox_pendentes", return_value=[]), \
         mock.patch.object(inbox_sheet, "listar_avisos_ativos", return_value=avisos):
        central = inbox_sheet.criar_conteudo_central_notificacoes(
            page,
            aba_inicial="avisos",
        )
        asyncio.run(central["recarregar"](forcar=True))

    textos = _coletar_textos_e_botoes(central["conteudo"])
    assert any("Marcar Pago" in t for t in textos)
    assert "Adiar (3d)" in textos
    assert "Não avisar mais" in textos
    assert "Silenciar antigos (+60d)" in textos
    assert any("mais de 2 meses de atraso" in t for t in textos)


# =============================================================================
# PARTE 2 — SIMULADOR CONTÁBIL FIEL À MIGRATION 053 (PROVA AO CENTAVO)
# =============================================================================
class _MotorContabilDemBoxFatura:
    """
    Espelho determinístico exato da lógica SQL de `053_dembox_fatura_debito_conta.sql`
    + `fn_recalcular_saldos_usuario` + isolamento dos 6 Potes / Categorias.
    """

    def __init__(self, contas_iniciais: dict[str, float]):
        self.contas_saldo_inicial: dict[str, float] = {k: round(v, 2) for k, v in contas_iniciais.items()}
        self.lancamentos: list[dict] = []
        self.movs: list[dict] = []
        self.faturas: dict[str, dict] = {}

    def adicionar_fatura(self, fatura_id: str, cartao_id: str, valor_total: float):
        self.faturas[fatura_id] = {
            "id": fatura_id,
            "cartao_id": cartao_id,
            "valor_total": round(valor_total, 2),
            "valor_pago": 0.0,
            "status": "aberta",
            "data_fechamento": "2026-12-05",
            "data_vencimento": "2026-12-19",
        }

    def saldo_conta(self, conta_id: str) -> float:
        saldo = self.contas_saldo_inicial[conta_id]
        for l in self.lancamentos:
            if l["status"] != "Pago":
                continue
            if l["tipo"] == "Receita" and l.get("conta_id") == conta_id:
                saldo += l["valor"]
            elif l["tipo"] == "Despesa" and l.get("conta_id") == conta_id and l.get("cartao_id") is None:
                saldo -= l["valor"]
            elif l["tipo"] == "Transferência":
                if l.get("conta_id") == conta_id:
                    saldo -= l["valor"]
                if l.get("destino_id") == conta_id:
                    saldo += l["valor"]
        return round(saldo, 2)

    def saldo_consolidado(self) -> float:
        return round(sum(self.saldo_conta(cid) for cid in self.contas_saldo_inicial), 2)

    def total_despesas_potes_e_categorias(self) -> float:
        return round(
            sum(l["valor"] for l in self.lancamentos if l["tipo"] == "Despesa"),
            2,
        )

    def saldo_box(self, box_id: str) -> float:
        return DF.calcular_saldo_guardado([m for m in self.movs if m["caixinha_id"] == box_id])

    def guardar(self, box_id: str, valor: float, conta_id: str):
        v = round(valor, 2)
        self.lancamentos.append({
            "tipo": "Transferência",
            "subtipo": "Reserva DemBox Fatura",
            "forma_movimentacao": "DemBox",
            "conta_id": conta_id,
            "destino_id": None,
            "caixinha_id": None,
            "valor": v,
            "status": "Pago",
        })
        self.movs.append({
            "caixinha_id": box_id,
            "tipo": "aporte",
            "valor": v,
            "status": "efetivado",
            "conta_id": conta_id,
        })

    def retirar(self, box_id: str, valor: float, conta_id: str):
        v = round(valor, 2)
        ok, err = DF.validar_retirada(self.saldo_box(box_id), v)
        assert ok, err
        self.lancamentos.append({
            "tipo": "Transferência",
            "subtipo": "Resgate DemBox Fatura",
            "forma_movimentacao": "DemBox",
            "conta_id": None,
            "destino_id": conta_id,
            "caixinha_id": None,
            "valor": v,
            "status": "Pago",
        })
        self.movs.append({
            "caixinha_id": box_id,
            "tipo": "retirada",
            "valor": v,
            "status": "efetivado",
            "conta_id": conta_id,
        })

    def mover(self, origem_id: str, destino_id: str, valor: float):
        v = round(valor, 2)
        ok, err = DF.validar_retirada(self.saldo_box(origem_id), v)
        assert ok, err
        self.movs.append({"caixinha_id": origem_id, "tipo": "transf_saida", "valor": v, "status": "efetivado"})
        self.movs.append({"caixinha_id": destino_id, "tipo": "transf_entrada", "valor": v, "status": "efetivado"})

    def pagar_fatura(self, box_id: str, fatura_id: str, conta_id: str, valor: float) -> dict:
        v = round(valor, 2)
        fat = self.faturas[fatura_id]
        sit = DF.calcular_situacao(
            [fat],
            [m for m in self.movs if m["caixinha_id"] == box_id],
            hoje=date(2026, 12, 8),
        )
        sim = DF.calcular_pagamento(sit, v)
        assert sim["ok"], sim.get("erro")

        debito_box = sim["debito_box"]
        debito_conta = sim["debito_conta"]

        if debito_box > 0:
            self.lancamentos.append({
                "tipo": "Transferência",
                "subtipo": "Pagamento de Fatura",
                "forma_movimentacao": "DemBox",
                "conta_id": None,  # ZERO novo débito na conta bancária
                "destino_id": None,
                "caixinha_id": None,
                "fatura_id": fatura_id,
                "valor": debito_box,
                "status": "Pago",
            })
            self.movs.append({
                "caixinha_id": box_id,
                "tipo": "pagamento",
                "valor": debito_box,
                "status": "efetivado",
                "fatura_id": fatura_id,
            })

        if debito_conta > 0:
            self.lancamentos.append({
                "tipo": "Transferência",
                "subtipo": "Pagamento de Fatura",
                "forma_movimentacao": "Pix",
                "conta_id": conta_id,  # Debita APENAS a diferença descoberta
                "destino_id": None,
                "caixinha_id": None,
                "fatura_id": fatura_id,
                "valor": debito_conta,
                "status": "Pago",
            })

        fat["valor_pago"] = round(fat["valor_pago"] + v, 2)
        if sim["quitada"]:
            fat["status"] = "paga"

        return {
            "quitada": sim["quitada"],
            "debitado_do_box": debito_box,
            "debitado_da_conta": debito_conta,
            "saldo_box": self.saldo_box(box_id),
        }


def test_dembox_fatura_ciclo_completo_santander_ao_centavo():
    """
    Prova ao centavo do cenário real do usuário:
      - Santander inicia com R$ 1.013,77 (Itaú R$ 0,03, MercadoPago R$ 0,00)
      - Guardar R$ 110,16 (MP) + R$ 383,89 (Itaú) + R$ 120,90 (Inter) = R$ 614,95
        -> Santander = R$ 398,82 | Consolidado = R$ 398,85 | 6 Potes/Categorias = R$ 0,00
      - Pagar Fatura MercadoPago (R$ 110,16) usando o DemBox:
        -> guardado MP = R$ 0,00, fatura = paga, Santander PERMANECE R$ 398,82 (zero duplo débito!)
      - Retirar R$ 50,00 do DemBox Itaú -> Santander sobe para R$ 448,82
      - Mover R$ 20,00 entre boxes -> Santander permanece R$ 448,82
    """
    motor = _MotorContabilDemBoxFatura({
        "santander": 1013.77,
        "itau": 0.03,
        "mercadopago": 0.00,
    })
    motor.adicionar_fatura("fat-mp", "card-mp", 110.16)
    motor.adicionar_fatura("fat-itau", "card-itau", 383.89)
    motor.adicionar_fatura("fat-inter", "card-inter", 120.90)

    # 1) Guardar R$ 614,95 nas 3 DemBoxes de Fatura saindo do Santander
    motor.guardar("box-mp", 110.16, "santander")
    motor.guardar("box-itau", 383.89, "santander")
    motor.guardar("box-inter", 120.90, "santander")

    assert motor.saldo_conta("santander") == 398.82
    assert motor.saldo_consolidado() == 398.85
    assert motor.total_despesas_potes_e_categorias() == 0.00
    assert motor.saldo_box("box-mp") == 110.16
    assert motor.saldo_box("box-itau") == 383.89
    assert motor.saldo_box("box-inter") == 120.90

    # 2) Pagar Fatura MercadoPago (R$ 110,16) usando saldo do DemBox -> ZERO duplo débito!
    res_pag = motor.pagar_fatura("box-mp", "fat-mp", "santander", 110.16)
    assert res_pag["quitada"] is True
    assert res_pag["debitado_do_box"] == 110.16
    assert res_pag["debitado_da_conta"] == 0.00
    assert res_pag["saldo_box"] == 0.00
    assert motor.faturas["fat-mp"]["status"] == "paga"
    assert motor.saldo_conta("santander") == 398.82  # INTACTO!
    assert motor.total_despesas_potes_e_categorias() == 0.00

    # 3) Retirar R$ 50,00 da DemBox Itaú devolve +R$ 50,00 para o Santander
    motor.retirar("box-itau", 50.00, "santander")
    assert motor.saldo_box("box-itau") == 333.89
    assert motor.saldo_conta("santander") == 448.82

    # 4) Mover R$ 20,00 entre boxes não altera saldo bancário
    motor.mover("box-itau", "box-inter", 20.00)
    assert motor.saldo_box("box-itau") == 313.89
    assert motor.saldo_box("box-inter") == 140.90
    assert motor.saldo_conta("santander") == 448.82


def test_dembox_fatura_pagamento_parcial_debita_apenas_diferenca_descoberta():
    """
    Fatura R$ 200,00 com R$ 120,00 guardados na DemBox Fatura:
    - Guardar R$ 120,00 debita R$ 120,00 da conta (1.000,00 -> 880,00)
    - Pagar Fatura R$ 200,00 consome R$ 120,00 da DemBox e debita APENAS
      R$ 80,00 extras da conta (880,00 -> 800,00). Total debitado = R$ 200,00 exatos!
    """
    motor = _MotorContabilDemBoxFatura({"santander": 1000.00})
    motor.adicionar_fatura("fat-1", "card-1", 200.00)

    motor.guardar("box-1", 120.00, "santander")
    assert motor.saldo_conta("santander") == 880.00
    assert motor.saldo_box("box-1") == 120.00

    res = motor.pagar_fatura("box-1", "fat-1", "santander", 200.00)
    assert res["quitada"] is True
    assert res["debitado_do_box"] == 120.00
    assert res["debitado_da_conta"] == 80.00
    assert res["saldo_box"] == 0.00
    assert motor.saldo_conta("santander") == 800.00
    assert motor.total_despesas_potes_e_categorias() == 0.00


def test_calcular_pagamento_core_expoe_debito_box_e_debito_conta():
    """Valida que `core.dembox_fatura.calcular_pagamento` retorna `debito_conta` exato."""
    sit_coberto = DF.SituacaoBox(
        guardado=110.16, fatura=110.16, falta=0.0, pct=1.0,
        vencimento=date(2026, 12, 19), dias_ate_vencimento=11,
        status=DF.STATUS_COBERTO, rotulo=DF.ROTULOS_STATUS[DF.STATUS_COBERTO],
        agendado_pendente=0.0, fatura_id="f1", neutro=False,
    )
    sim1 = DF.calcular_pagamento(sit_coberto, 110.16)
    assert sim1["ok"] is True
    assert sim1["debito_box"] == 110.16
    assert sim1["debito_conta"] == 0.0
    assert sim1["saldo_box"] == 0.0

    sit_parcial = DF.SituacaoBox(
        guardado=120.0, fatura=200.0, falta=80.0, pct=0.6,
        vencimento=date(2026, 12, 19), dias_ate_vencimento=11,
        status=DF.STATUS_PARCIAL, rotulo=DF.ROTULOS_STATUS[DF.STATUS_PARCIAL],
        agendado_pendente=0.0, fatura_id="f2", neutro=False,
    )
    sim2 = DF.calcular_pagamento(sit_parcial, 200.0)
    assert sim2["ok"] is True
    assert sim2["debito_box"] == 120.0
    assert sim2["debito_conta"] == 80.0
    assert sim2["saldo_box"] == 0.0
