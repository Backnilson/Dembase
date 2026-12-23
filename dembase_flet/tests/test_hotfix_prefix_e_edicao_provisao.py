"""
Testes de regressão do Hotfix:
1. Flet 1.0.1: zero ocorrências de prefix_text=/suffix_text= em ft.TextField no projeto
   e compatibilidade de ft.TextField(prefix=ft.Text("R$ ")).
2. Edição de Provisão de DemBox: preservação obrigatória de caixinha_id (sem erro 23514)
   no estado (LancamentoFormState), na UI (lancamento_sheet) e no serviço (supabase_client).
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import flet as ft
import pytest

ROOT_FLET = Path(__file__).resolve().parents[1]
if str(ROOT_FLET) not in sys.path:
    sys.path.insert(0, str(ROOT_FLET))

from core.lancamento_state import LancamentoFormState
import services.supabase_client as db
import views.widgets.lancamento_sheet as lancamento_sheet


# =============================================================================
# 1. Flet 1.0.1 — Zero prefix_text= / suffix_text= em ft.TextField
# =============================================================================

def test_zero_ocorrencias_prefix_text_ou_suffix_text_no_projeto():
    """Varre todo o código-fonte em dembase_flet/ garantindo zero kwargs legados."""
    padrao = re.compile(r"\b(?:prefix_text|suffix_text)\s*=")
    violacoes: list[str] = []

    for arq in ROOT_FLET.rglob("*.py"):
        # Ignora a própria pasta de testes e eventuais ambientes virtuais
        partes = set(arq.relative_to(ROOT_FLET).parts)
        if "tests" in partes or "__pycache__" in partes or ".venv" in partes:
            continue
        conteudo = arq.read_text(encoding="utf-8", errors="ignore")
        for idx, linha in enumerate(conteudo.splitlines(), start=1):
            if padrao.search(linha):
                violacoes.append(f"{arq.relative_to(ROOT_FLET)}:{idx}: {linha.strip()}")

    assert not violacoes, "Encontrados kwargs incompatíveis com Flet 1.0.1:\n" + "\n".join(violacoes)


def test_textfield_flet_1_0_1_aceita_prefix_control():
    """Garante que a assinatura adotada no modal de ajustar saldo funciona no Flet 1.0.1."""
    campo = ft.TextField(
        label="Novo Saldo Real (R$) *",
        value="400,00",
        prefix=ft.Text("R$ "),
        keyboard_type=ft.KeyboardType.NUMBER,
    )
    assert isinstance(campo.prefix, ft.Text)
    assert campo.prefix.value == "R$ "


# =============================================================================
# 2. LancamentoFormState — Preservação de caixinha_id em Provisão de DemBox
# =============================================================================

def test_state_provisao_preserva_caixinha_id_ao_trocar_forma():
    """Trocar forma (Débito/Pix/Dinheiro/Crédito) em uma Provisão nunca zera caixinha_id."""
    st = LancamentoFormState(
        lancamento_id="lanc-prov-moto",
        tipo="Despesa",
        subtipo="Provisionamento",
        forma_movimentacao="Débito",
        conta_id="conta-santander",
        caixinha_id="cx-moto",
        valor=400.0,
        data_selecionada=date(2026, 12, 5),
        status_pago=False,
        status_manual=True,
    )
    assert st.eh_provisionamento is True
    assert st.eh_caixinha is False
    assert st.caixinha_id == "cx-moto"

    for nova_forma in ("Pix", "Dinheiro", "Débito", "Crédito"):
        st.mudar_forma(nova_forma)
        assert st.caixinha_id == "cx-moto", f"caixinha_id perdido ao mudar forma para {nova_forma}"
        assert st.eh_provisionamento is True


# =============================================================================
# 3. Fluxo de Edição na UI (lancamento_sheet) — Provisão Caixinha · Moto
# =============================================================================

def test_editar_provisao_no_lancamento_sheet_preserva_caixinha_id_e_conta():
    """
    Cenário real: abrir Editar Lançamento de 'Provisão Caixinha · Moto' (Débito Santander,
    R$ 400,00), alterar a data e clicar em Salvar Alterações.
    Deve preservar caixinha_id='cx-moto', subtipo='Provisionamento' e conta_id='conta-santander'.
    """
    uuid_conta = "11111111-1111-1111-1111-111111111111"
    uuid_cat = "22222222-2222-2222-2222-222222222222"
    uuid_pote = "33333333-3333-3333-3333-333333333333"
    uuid_cx = "44444444-4444-4444-4444-444444444444"
    uuid_lanc = "55555555-5555-5555-5555-555555555555"

    provisao_original = {
        "id": uuid_lanc,
        "tipo": "Despesa",
        "subtipo": "Provisionamento",
        "forma_movimentacao": "Débito",
        "descricao": "Provisão Caixinha · Moto",
        "valor": 400.0,
        "data": "2026-12-05",
        "status": "Pendente",
        "conta_id": uuid_conta,
        "categoria_id": uuid_cat,
        "pote_id": uuid_pote,
        "regra": "Essencial",
        "caixinha_id": uuid_cx,
    }

    page = MagicMock()
    page.width = 1280
    page.height = 800
    page.overlay = []
    page.on_keyboard_event = None
    page._dembase_lanc_ts = 0.0

    dialogo_capturado = {}

    def _capturar_show_dialog(dlg):
        dialogo_capturado["dlg"] = dlg

    page.show_dialog.side_effect = _capturar_show_dialog

    # Executa a coroutine agendada por page.run_task de forma síncrona no teste
    def _run_task_sync(coro_fn, *args, **kwargs):
        import asyncio
        asyncio.run(coro_fn(*args, **kwargs))

    page.run_task.side_effect = _run_task_sync

    fake_form_ref = {}

    class _FakeLancamentoForm(ft.Column):
        def __init__(self, page, state, **kwargs):
            super().__init__()
            self.state = state
            self._potes_cache = [{"id": uuid_pote, "nome": "Contas Fixas", "regra": "Essencial"}]
            self.dd_conta = MagicMock(value=state.conta_id)
            self.dd_caixinha = MagicMock(value=state.caixinha_id)
            self.dd_destino = MagicMock(value=state.destino_id)
            self.dd_categoria = MagicMock(value=state.categoria_id)
            self.dd_subcategoria = MagicMock(value=state.subcategoria_id)
            fake_form_ref["form"] = self

        def sincronizar_texto_com_estado(self):
            pass

        def _obter_conta_id(self, val):
            return str(val) if val else None

        def _obter_cartao_id(self, val):
            return str(val) if val else None

        def _obter_caixinha_id(self, val):
            return str(val) if val else None

        def _obter_cat_id(self, val):
            return str(val) if val else None

        def _obter_subcat_id(self, val):
            return str(val) if val else None

        def obter_aviso_desvinculo_invalido(self):
            return None

    atualizado_payload = {}

    def _fake_atualizar(lid, dados):
        atualizado_payload["id"] = lid
        atualizado_payload["dados"] = dict(dados)
        return MagicMock(data=[{"id": lid, **dados}])

    with (
        patch.object(lancamento_sheet, "LancamentoForm", _FakeLancamentoForm),
        patch.object(lancamento_sheet.db, "atualizar_lancamento", side_effect=_fake_atualizar) as m_upd,
        patch.object(lancamento_sheet.db, "recalcular_saldo_caixinha") as m_recalc,
        patch.object(lancamento_sheet.db, "invalidar_cache") as m_inv,
        patch.object(lancamento_sheet.db, "aquecer_cache"),
        patch.object(lancamento_sheet.db, "registrar_memoria_evolutiva_lancamento"),
        patch.object(lancamento_sheet, "mostrar_feedback"),
    ):
        lancamento_sheet.abrir_lancamento(page, lancamento=provisao_original)
        form = fake_form_ref["form"]
        # Usuário altera apenas a data da provisão
        form.state.atualizar_data(date(2026, 12, 12))

        dlg = dialogo_capturado["dlg"]
        btn_salvar = dlg.actions[-1]
        btn_salvar.on_click(None)

    assert m_upd.called, "db.atualizar_lancamento deveria ter sido chamado"
    assert atualizado_payload["id"] == uuid_lanc
    dados_enviados = atualizado_payload["dados"]
    assert dados_enviados["caixinha_id"] == uuid_cx
    assert dados_enviados["subtipo"] == "Provisionamento"
    assert dados_enviados["conta_id"] == uuid_conta
    assert dados_enviados["forma_movimentacao"] == "Débito"
    assert dados_enviados["data"] == "2026-12-12"

    m_recalc.assert_called_with(uuid_cx)
    caches_invalidados = {c.args[0] for c in m_inv.call_args_list}
    assert {"caixinhas", "resumo_caixinhas", "dashboard", "calendario", "potes_resumo", "lancamentos"}.issubset(
        caches_invalidados
    )


# =============================================================================
# 4. Camada de Serviço (supabase_client.atualizar_lancamento) — Blindagem 23514
# =============================================================================

class _Resp:
    def __init__(self, data):
        self.data = data


class _TabelaStub:
    def __init__(self, rows: list[dict]):
        self.rows = rows
        self._op = "select"
        self._payload = None
        self._eq_id = None
        self._single = False

    def select(self, *_args, **_kwargs):
        self._op = "select"
        return self

    def update(self, payload: dict):
        self._op = "update"
        self._payload = dict(payload)
        return self

    def eq(self, col, val):
        if col == "id":
            self._eq_id = str(val)
        return self

    def maybe_single(self):
        self._single = True
        return self

    def execute(self):
        alvo = next((r for r in self.rows if str(r["id"]) == self._eq_id), None)
        if self._op == "select":
            return _Resp(dict(alvo) if alvo else None)
        if self._op == "update" and alvo is not None:
            # Simula a trava Postgres 23514 da migration 046
            novo_sub = str(self._payload.get("subtipo", alvo.get("subtipo")) or "").strip().lower()
            novo_cid = self._payload.get("caixinha_id", alvo.get("caixinha_id"))
            if novo_sub == "provisionamento" and not novo_cid:
                raise RuntimeError("{'message': 'Provisão de DemBox exige um DemBox vinculado (caixinha_id)', 'code': '23514'}")
            alvo.update(self._payload)
            return _Resp([dict(alvo)])
        return _Resp([])


class _SupabaseStub:
    def __init__(self, rows: list[dict]):
        self.rows = rows

    def table(self, _nome: str):
        return _TabelaStub(self.rows)


def test_atualizar_lancamento_preserva_caixinha_id_em_provisao_mesmo_com_none_no_payload():
    """
    Mesmo se um payload parcial/legado enviar caixinha_id=None para uma Provisão de DemBox,
    db.atualizar_lancamento preserva caixinha_id e conta_id sem disparar erro 23514.
    """
    rows = [
        {
            "id": "prov-1",
            "subtipo": "Provisionamento",
            "caixinha_id": "cx-moto",
            "conta_id": "conta-santander",
            "forma_movimentacao": "Débito",
            "data": "2026-12-05",
            "status": "Pendente",
        }
    ]
    stub = _SupabaseStub(rows)
    payload_com_none = {
        "data": "2026-12-10",
        "forma_movimentacao": "Débito",
        "conta_id": "conta-santander",
        "caixinha_id": None,
    }

    with (
        patch.object(db, "supabase", stub),
        patch.object(db, "usuario_atual", return_value=MagicMock(id="u-test")),
        patch.object(db, "invalidar_cache"),
        patch.object(db, "recalcular_saldo_caixinha") as m_recalc,
    ):
        db.atualizar_lancamento("prov-1", payload_com_none)

    assert rows[0]["caixinha_id"] == "cx-moto"
    assert rows[0]["conta_id"] == "conta-santander"
    assert rows[0]["data"] == "2026-12-10"
    m_recalc.assert_called_once_with("cx-moto")
