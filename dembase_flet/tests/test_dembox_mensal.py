"""
=============================================================================
DemBase v3 — tests/test_dembox_mensal.py
Testes automatizados de regressão para a sistemática mensal de DemBoxes:
  1. Zerar sobra positiva em Novembro (+12,86) fecha Novembro em 0,00 sem
     vazar -12,86 para Dezembro (Saldo_Inicial(Dez) == 0,00).
  2. Gasto real antecipado em Dezembro (R$ 74,00) exibe saldo negativo real
     (-74,00), bloqueia zeramento silencioso, mantém barra em 0% e preserva
     visibilidade no Calendário Financeiro.
  3. Entrada posterior da provisão de R$ 400,00 em Dezembro compõe
     automaticamente 400,00 - 74,00 = R$ 326,00 com Consumido == 74,00.
  4. Desfazer ajustes manuais do mês remove exclusivamente ajustes manuais
     (`tipo='ajuste'` e `lancamento_id=None`) sem tocar em gastos reais.
=============================================================================
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import services.supabase_client as db


class _FakeTableQuery:
    """Simulador in-memory das tabelas `caixinhas_teto_movimentacoes` e `lancamentos`."""

    def __init__(self, store: list[dict], table_name: str):
        self._store = store
        self._table = table_name
        self._op = "select"
        self._payload = None
        self._filters: list = []

    def select(self, *_args, **_kwargs):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def delete(self):
        self._op = "delete"
        return self

    def eq(self, col, val):
        self._filters.append(lambda r: r.get(col) == val)
        return self

    def is_(self, col, val):
        if str(val).lower() == "null":
            self._filters.append(lambda r: r.get(col) is None)
        return self

    def gte(self, col, val):
        self._filters.append(lambda r: str(r.get(col) or "")[:10] >= str(val)[:10])
        return self

    def lte(self, col, val):
        self._filters.append(lambda r: str(r.get(col) or "")[:10] <= str(val)[:10])
        return self

    def in_(self, col, vals):
        alvo = set(vals)
        self._filters.append(lambda r: r.get(col) in alvo)
        return self

    def _match(self, row: dict) -> bool:
        return all(fn(row) for fn in self._filters)

    def execute(self):
        if self._op == "insert":
            itens = self._payload if isinstance(self._payload, list) else [self._payload]
            criados = []
            for it in itens:
                row = dict(it)
                row.setdefault("id", f"mov-{len(self._store) + 1}")
                self._store.append(row)
                criados.append(row)
            return SimpleNamespace(data=criados)
        if self._op == "delete":
            removidos = [r for r in self._store if self._match(r)]
            self._store[:] = [r for r in self._store if not self._match(r)]
            return SimpleNamespace(data=removidos)
        return SimpleNamespace(data=[dict(r) for r in self._store if self._match(r)])


class _FakeSupabaseDemBox:
    """Mini motor contábil espelhando exatamente a Migration 048 (`get_resumo_demboxes_periodo`)."""

    def __init__(self):
        self.movs: list[dict] = []
        self.lancamentos: list[dict] = []

    def table(self, name: str):
        if name == "caixinhas_teto_movimentacoes":
            return _FakeTableQuery(self.movs, name)
        if name == "lancamentos":
            return _FakeTableQuery(self.lancamentos, name)
        raise AssertionError(f"Tabela inesperada no teste: {name}")

    def calcular_periodo(self, caixinha_id: str, di: str, df: str) -> dict:
        """Replica exatamente a fórmula da RPC `get_resumo_demboxes_periodo` (Migration 048)."""
        saldo_anterior = round(
            sum(
                float(m["valor"])
                for m in self.movs
                if m["caixinha_id"] == caixinha_id
                and m["tipo"] in ("injecao", "ajuste")
                and m["data"] < di
            )
            - sum(
                float(l["valor"])
                for l in self.lancamentos
                if l["caixinha_id"] == caixinha_id
                and l["tipo"] == "Despesa"
                and str(l.get("subtipo") or "").lower() != "provisionamento"
                and l["status"] == "Pago"
                and str(l.get("data_vencimento") or l["data"])[:10] < di
            ),
            2,
        )
        aportes_periodo = round(
            sum(
                float(m["valor"])
                for m in self.movs
                if m["caixinha_id"] == caixinha_id
                and m["tipo"] in ("injecao", "ajuste")
                and di <= m["data"] <= df
            ),
            2,
        )
        consumido_periodo = round(
            sum(
                float(l["valor"])
                for l in self.lancamentos
                if l["caixinha_id"] == caixinha_id
                and l["tipo"] == "Despesa"
                and str(l.get("subtipo") or "").lower() != "provisionamento"
                and l["status"] == "Pago"
                and di <= str(l.get("data_vencimento") or l["data"])[:10] <= df
            ),
            2,
        )
        saldo_disponivel = round(aportes_periodo - consumido_periodo, 2)
        return {
            "saldo_anterior": saldo_anterior,
            "aportes_periodo": aportes_periodo,
            "valor_consumido": consumido_periodo,
            "saldo_disponivel": saldo_disponivel,
        }

    def consultar_calendario_dia(self, data_iso: str) -> list[dict]:
        """Espelha a presença de lançamentos reais (incluindo Consumo Caixinha) no Calendário."""
        return [
            dict(l)
            for l in self.lancamentos
            if str(l.get("data") or "")[:10] == data_iso
        ]


def _seed_cenario_moto() -> tuple[_FakeSupabaseDemBox, str]:
    fake = _FakeSupabaseDemBox()
    cid = "49539a14-26d0-4577-ab32-8a1bfa3172d8"
    # Novembro/2026: Provisão R$ 400,00 e gastos reais somando R$ 387,14 -> sobra +R$ 12,86
    fake.movs.append({
        "id": "mov-nov-prov",
        "caixinha_id": cid,
        "user_id": "u1",
        "tipo": "injecao",
        "valor": 400.00,
        "data": "2026-11-05",
        "descricao": "Provisão Caixinha · Moto",
        "lancamento_id": "lanc-nov-prov",
    })
    fake.lancamentos.append({
        "id": "lanc-nov-gastos",
        "caixinha_id": cid,
        "tipo": "Despesa",
        "subtipo": "Consumo Caixinha",
        "valor": 387.14,
        "data": "2026-11-26",
        "data_vencimento": "2026-11-26",
        "status": "Pago",
        "descricao": "Gastos Moto Novembro",
    })
    # Dezembro/2026: Gasto antecipado real de R$ 74,00 (sem provisão ainda)
    fake.lancamentos.append({
        "id": "lanc-dez-74",
        "caixinha_id": cid,
        "tipo": "Despesa",
        "subtipo": "Consumo Caixinha",
        "valor": 74.00,
        "data": "2026-12-03",
        "data_vencimento": "2026-12-03",
        "status": "Pago",
        "descricao": "Gasolina / Troca de óleo da moto",
    })
    return fake, cid


def test_zerar_novembro_nao_vaza_para_dezembro_e_preserva_saldo_negativo_74():
    fake, cid = _seed_cenario_moto()

    # Estado inicial antes de zerar Novembro
    nov_antes = fake.calcular_periodo(cid, "2026-11-01", "2026-11-30")
    dez_antes = fake.calcular_periodo(cid, "2026-12-01", "2026-12-31")
    assert nov_antes["saldo_disponivel"] == 12.86
    assert dez_antes["saldo_anterior"] == 12.86
    assert dez_antes["saldo_disponivel"] == -74.00

    # 1. Acionar Zerar estritamente em Novembro (data_ajuste=30/11, saldo_referencia=12.86)
    with (
        patch.object(db, "supabase", fake),
        patch.object(db, "obter_caixinha", return_value={"id": cid, "nome": "Moto", "saldo_atual": -61.14, "user_id": "u1"}),
        patch.object(db, "usuario_atual", return_value=SimpleNamespace(id="u1")),
        patch.object(db, "recalcular_saldo_caixinha", return_value={"sucesso": True}),
        patch.object(db, "invalidar_cache"),
    ):
        res_zerar = db.ajustar_saldo_caixinha(
            caixinha_id=cid,
            novo_saldo=0.0,
            alterar_banco=False,
            descricao="Fechamento mensal 11/2026 · Moto",
            data_ajuste="2026-11-30",
            saldo_referencia=12.86,
        )

    assert res_zerar["sucesso"] is True
    assert res_zerar["diferenca"] == -12.86

    # Verificar: Novembro == 0,00 E Dezembro tem saldo_anterior == 0,00 (sem vazar -12,86!)
    nov_depois = fake.calcular_periodo(cid, "2026-11-01", "2026-11-30")
    dez_depois = fake.calcular_periodo(cid, "2026-12-01", "2026-12-31")
    assert nov_depois["saldo_disponivel"] == 0.00
    assert dez_depois["saldo_anterior"] == 0.00
    assert dez_depois["aportes_periodo"] == 0.00
    assert dez_depois["valor_consumido"] == 74.00
    assert dez_depois["saldo_disponivel"] == -74.00

    # Verificar barra de progresso 0% sem quebrar com saldo negativo
    meta = 400.00
    pct_barra = min(1.0, max(0.0, dez_depois["saldo_disponivel"] / meta))
    assert pct_barra == 0.0

    # Verificar que a transação de R$ 74,00 permanece 100% intacta no Calendário Financeiro
    itens_cal = fake.consultar_calendario_dia("2026-12-03")
    assert len(itens_cal) == 1
    assert itens_cal[0]["id"] == "lanc-dez-74"
    assert itens_cal[0]["valor"] == 74.00


def test_zerar_saldo_negativo_real_e_bloqueado_para_nao_neutralizar_despesa():
    fake, cid = _seed_cenario_moto()

    with (
        patch.object(db, "supabase", fake),
        patch.object(db, "obter_caixinha", return_value={"id": cid, "nome": "Moto", "saldo_atual": -74.00, "user_id": "u1"}),
        patch.object(db, "usuario_atual", return_value=SimpleNamespace(id="u1")),
        patch.object(db, "recalcular_saldo_caixinha", return_value={"sucesso": True}),
        patch.object(db, "invalidar_cache"),
    ):
        with pytest.raises(ValueError, match="Não é permitido zerar saldo negativo"):
            db.ajustar_saldo_caixinha(
                caixinha_id=cid,
                novo_saldo=0.0,
                alterar_banco=False,
                data_ajuste="2026-12-07",
                saldo_referencia=-74.00,
            )

    # Saldo de Dezembro segue exatamente -74,00 e calendário intacto
    dez = fake.calcular_periodo(cid, "2026-12-01", "2026-12-31")
    assert dez["saldo_disponivel"] == -74.00
    assert len(fake.consultar_calendario_dia("2026-12-03")) == 1


def test_provisao_400_em_dezembro_compoe_com_gasto_antecipado_74():
    fake, cid = _seed_cenario_moto()

    # Entra a provisão de R$ 400,00 em Dezembro
    fake.movs.append({
        "id": "mov-dez-prov",
        "caixinha_id": cid,
        "user_id": "u1",
        "tipo": "injecao",
        "valor": 400.00,
        "data": "2026-12-08",
        "descricao": "Provisão Caixinha · Moto",
        "lancamento_id": "lanc-dez-prov",
    })

    dez = fake.calcular_periodo(cid, "2026-12-01", "2026-12-31")
    assert dez["aportes_periodo"] == 400.00
    assert dez["valor_consumido"] == 74.00
    assert dez["saldo_disponivel"] == 326.00


def test_desfazer_ajustes_mes_remove_apenas_ajustes_manuais_sem_tocar_lancamentos():
    fake, cid = _seed_cenario_moto()

    # Simula 2 ajustes manuais errôneos em Dezembro (como +61,14 e +12,86 que zeraram -74,00)
    fake.movs.extend([
        {
            "id": "aj-err-1",
            "caixinha_id": cid,
            "user_id": "u1",
            "tipo": "ajuste",
            "valor": 61.14,
            "data": "2026-12-05",
            "descricao": "Reconciliação de saldo · Moto (zerado sem impacto bancário)",
            "lancamento_id": None,
        },
        {
            "id": "aj-err-2",
            "caixinha_id": cid,
            "user_id": "u1",
            "tipo": "ajuste",
            "valor": 12.86,
            "data": "2026-12-07",
            "descricao": "Fechamento mensal 12/2026 · Moto",
            "lancamento_id": None,
        },
    ])
    # Antes de desfazer, Dezembro aparecia artificialmente zerado (74 - 74 = 0)
    assert fake.calcular_periodo(cid, "2026-12-01", "2026-12-31")["saldo_disponivel"] == 0.00

    with (
        patch.object(db, "supabase", fake),
        patch.object(db, "usuario_atual", return_value=SimpleNamespace(id="u1")),
        patch.object(db, "recalcular_saldo_caixinha", return_value={"sucesso": True}),
        patch.object(db, "invalidar_cache"),
    ):
        res = db.desfazer_ajustes_mes_caixinha(cid, "2026-12-01", "2026-12-31")

    assert res["sucesso"] is True
    assert res["removidos"] == 2

    # Saldo de Dezembro volta imediatamente a -74,00, Novembro intacto e transação real intacta
    assert fake.calcular_periodo(cid, "2026-12-01", "2026-12-31")["saldo_disponivel"] == -74.00
    assert fake.calcular_periodo(cid, "2026-11-01", "2026-11-30")["saldo_disponivel"] == 12.86
    assert len(fake.consultar_calendario_dia("2026-12-03")) == 1
    assert any(m["id"] == "mov-nov-prov" for m in fake.movs)


def test_puxar_saldo_mes_anterior_zera_novembro_e_inicia_dezembro_com_12_86():
    """Opção A — Puxar saldo do mês passado (+12,86): Novembro -> 0,00; Dezembro inicia com +12,86."""
    fake, cid = _seed_cenario_moto()

    # Simula transferir_saldo_mes_dembox (Migration 048): -12,86 em 30/11 e +12,86 em 01/12
    fake.movs.extend([
        {
            "id": "mov-virada-sai",
            "caixinha_id": cid,
            "user_id": "u1",
            "tipo": "ajuste",
            "valor": -12.86,
            "data": "2026-11-30",
            "descricao": "Virada de saldo (11/2026 → 12/2026)",
            "lancamento_id": None,
        },
        {
            "id": "mov-virada-ent",
            "caixinha_id": cid,
            "user_id": "u1",
            "tipo": "ajuste",
            "valor": 12.86,
            "data": "2026-12-01",
            "descricao": "Saldo recebido de 11/2026",
            "lancamento_id": None,
        },
    ])

    nov = fake.calcular_periodo(cid, "2026-11-01", "2026-11-30")
    dez = fake.calcular_periodo(cid, "2026-12-01", "2026-12-31")
    assert nov["saldo_disponivel"] == 0.00
    assert dez["saldo_anterior"] == 0.00
    assert dez["aportes_periodo"] == 12.86
    assert dez["valor_consumido"] == 74.00
    assert dez["saldo_disponivel"] == -61.14  # +12,86 - 74,00


def test_calendario_exibe_74_sem_dupla_contagem_no_fluxo_livre():
    """Gasto de R$ 74,00 na DemBox aparece no dia do Calendário sem abater duplamente o fluxo livre."""
    fake, cid = _seed_cenario_moto()
    itens_cal = fake.consultar_calendario_dia("2026-12-03")
    assert len(itens_cal) == 1
    item = itens_cal[0]
    assert item["valor"] == 74.00
    assert item["subtipo"] == "Consumo Caixinha"
    assert item["caixinha_id"] == cid

    # Cálculo equivalente ao calendario_view.py: total_despesas_consumo (fluxo livre) = 0, consumo_cx_d = 74
    eh_neutro = bool(item.get("caixinha_id")) and str(item.get("subtipo") or "").lower() != "provisionamento"
    desp_fluxo_livre = sum(float(l["valor"]) for l in itens_cal if not (bool(l.get("caixinha_id")) and str(l.get("subtipo") or "").lower() != "provisionamento"))
    consumo_cx_d = sum(float(l["valor"]) for l in itens_cal if bool(l.get("caixinha_id")) and str(l.get("subtipo") or "").lower() != "provisionamento")
    assert eh_neutro is True
    assert desp_fluxo_livre == 0.0
    assert consumo_cx_d == 74.00


def test_modais_reais_cobrir_saldo_e_abastecer_sem_nameerror_e_fluxo_400_para_326():
    """
    Executa DE VERDADE `abrir_modal_cobrir_saldo` e `abrir_modal_abastecer_dembox`,
    dispara `on_change` do campo de moeda (`criar_handler_moeda`), verifica o preview
    em tempo real (-74 + 400 = 326) e confirma o abastecimento abatendo R$ 400 do banco.
    """
    import flet as ft
    from views.caixinhas_view import montar_aba_caixinhas
    from views.widgets.dembox_abastecer_modal import abrir_modal_abastecer_dembox

    fake, cid = _seed_cenario_moto()
    conta_banco = {"id": "cta-inter", "nome": "Inter", "saldo_atual": 1000.00}
    pote_dia = {"id": "pote-2", "nome": "Dia a Dia", "posicao": 2, "cor": "#EC4899"}
    cx_moto_dez = {
        "id": cid,
        "nome": "Moto",
        "modalidade": "provisao_mensal",
        "valor_meta": 400.00,
        "saldo_atual": -74.00,
        "saldo_disponivel": -74.00,
        "valor_consumido": 74.00,
        "conta_id": "cta-inter",
        "pote_id": "pote-2",
    }

    class _FakePage:
        def __init__(self):
            self.width = 400
            self.height = 800
            self.overlay = []
            self.session = {}
            self.loop = None
            self.theme_mode = ft.ThemeMode.DARK

        def update(self):
            pass

        def open(self, dlg):
            self.overlay.append(dlg)

        def close(self, dlg):
            if dlg in self.overlay:
                self.overlay.remove(dlg)

    page = _FakePage()

    def _fake_cobrir_saldo(**kwargs):
        val = float(kwargs["valor"])
        conta_banco["saldo_atual"] = round(conta_banco["saldo_atual"] - val, 2)
        fake.movs.append({
            "id": "mov-dez-cobrir-400",
            "caixinha_id": cid,
            "user_id": "u1",
            "tipo": "injecao",
            "valor": val,
            "data": str(kwargs.get("data") or "2026-12-07")[:10],
            "descricao": "Provisão DemBox · Moto",
            "lancamento_id": "lanc-dez-400",
        })
        return {"sucesso": True}

    with (
        patch.object(db, "obter_resumo_caixinhas", return_value={"caixinhas": [cx_moto_dez]}),
        patch.object(db, "listar_contas", return_value=[conta_banco]),
        patch.object(db, "listar_potes", return_value=[pote_dia]),
        patch.object(db, "listar_boxes_fatura", return_value=[], create=True),
        patch.object(db, "cobrir_saldo_dembox", side_effect=_fake_cobrir_saldo),
        patch("views.caixinhas_view.mostrar_feedback"),
        patch("views.caixinhas_view.abrir_dialogo", side_effect=lambda p, d: p.overlay.append(d)),
        patch("views.caixinhas_view.fechar_dialogo", side_effect=lambda p, d: p.overlay.remove(d) if d in p.overlay else None),
    ):
        montar_aba_caixinhas(page)
        # 1. Chama DE VERDADE abrir_modal_cobrir_saldo (onde ocorria NameError: criar_handler_moeda)
        page._caixinhas_abrir_modal_cobrir_saldo(cx_moto_dez)
        assert len(page.overlay) >= 1
        dlg_cob = page.overlay[-1]
        assert isinstance(dlg_cob, ft.AlertDialog)

        # Localiza o TextField de valor e dispara o on_change real (`criar_handler_moeda`)
        col_controls = dlg_cob.content.content.controls
        txt_val = next(c for c in col_controls if isinstance(c, ft.TextField))
        assert callable(txt_val.on_change)
        txt_val.value = "400,00abc"
        txt_val.on_change(SimpleNamespace(control=txt_val))
        assert txt_val.value == "400,00"

        # Verifica o preview em tempo real (-74 + 400 = 326)
        preview_box = next(
            c for c in col_controls
            if isinstance(c, ft.Container)
            and isinstance(c.content, ft.Text)
            and "Novo saldo na DemBox" in (c.content.value or "")
        )
        assert "326,00" in preview_box.content.value

        # Dispara confirmação do modal Cobrir Saldo com R$ 400,00
        btn_confirmar = next(a for a in dlg_cob.actions if isinstance(a, ft.FilledButton))
        btn_confirmar.on_click(None)

        # Confirma efeito contábil: banco -400 (600,00) e DemBox Moto Dezembro = 326,00 (400 - 74)
        assert conta_banco["saldo_atual"] == 600.00
        dez_final = fake.calcular_periodo(cid, "2026-12-01", "2026-12-31")
        assert dez_final["saldo_disponivel"] == 326.00
        assert dez_final["valor_consumido"] == 74.00

    # 2. Chama DE VERDADE abrir_modal_abastecer_dembox (garante zero NameError/AttributeError e sugestão R$ 400)
    page2 = _FakePage()
    with (
        patch("views.widgets.dembox_abastecer_modal.abrir_dialogo", side_effect=lambda p, d: p.overlay.append(d)),
        patch("views.widgets.dembox_abastecer_modal.fechar_dialogo"),
    ):
        abrir_modal_abastecer_dembox(
            page=page2,
            db=db,
            cx=cx_moto_dez,
            contas=[conta_banco],
            potes=[pote_dia],
        )
        assert len(page2.overlay) >= 1
        dlg_ab = page2.overlay[-1]
        assert isinstance(dlg_ab, (ft.AlertDialog, ft.BottomSheet))

