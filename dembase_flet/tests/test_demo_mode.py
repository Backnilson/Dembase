"""
=============================================================================
DemBase v3 — tests/test_demo_mode.py
Suíte de testes para o Modo Demo In-App & Motor de Datas Dinâmicas:
  1. Trava de Segurança Absoluta (Regra Zero — recusa fora de demo@dembase.app)
  2. Isolamento de UI (nenhum badge/barra renderizado fora da conta demo)
  3. Proteção contra concorrência / duplo clique
  4. Helpers puros de datas relativas (M-2..M+6, virada de ano, ano bissexto)
  5. Avanço de datas (+1 mês) em ordem segura anti-colisão UNIQUE
=============================================================================
"""
from __future__ import annotations

import os
import sys
from datetime import date
from types import SimpleNamespace
from unittest.mock import MagicMock

import flet as ft
import pytest

DEMBASE_FLET_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if DEMBASE_FLET_DIR not in sys.path:
    sys.path.insert(0, DEMBASE_FLET_DIR)

from core import theme as T
from services import demo_seed_service as dss
from views.widgets import demo_mode_bar


# =============================================================================
# 1. TRAVA DE SEGURANÇA (REGRA ZERO)
# =============================================================================
class TestSegurancaDemo:
    def test_eh_usuario_demo_aceita_somente_demo_oficial(self):
        assert dss.eh_usuario_demo("demo@dembase.app", "11111111-1111-1111-1111-111111111111") is True
        assert dss.eh_usuario_demo("DEMO@DEMBASE.APP", "11111111-1111-1111-1111-111111111111") is True
        # Conta principal protegida: sempre False (mesmo se e-mail fosse forjado)
        assert dss.eh_usuario_demo(dss.PROTECTED_OWNER_EMAIL, dss.PROTECTED_OWNER_UID) is False
        assert dss.eh_usuario_demo("demo@dembase.app", dss.PROTECTED_OWNER_UID) is False
        # Outros usuários reais
        assert dss.eh_usuario_demo("cliente@empresa.com", "22222222-2222-2222-2222-222222222222") is False
        assert dss.eh_usuario_demo("", None) is False
        assert dss.eh_usuario_demo(None, None) is False

    def test_validar_acesso_demo_bloqueia_conta_principal_e_outros(self):
        with pytest.raises(dss.DemoSecurityError):
            dss.validar_acesso_demo(dss.PROTECTED_OWNER_UID, dss.PROTECTED_OWNER_EMAIL)

        with pytest.raises(dss.DemoSecurityError):
            dss.validar_acesso_demo(dss.PROTECTED_OWNER_UID, dss.DEMO_EMAIL)

        with pytest.raises(dss.DemoSecurityError):
            dss.validar_acesso_demo("33333333-3333-3333-3333-333333333333", "outro@email.com")

        with pytest.raises(dss.DemoSecurityError):
            dss.validar_acesso_demo("", dss.DEMO_EMAIL)

    def test_reset_e_avanco_bloqueiam_sessao_real(self, monkeypatch):
        owner_user = SimpleNamespace(id=dss.PROTECTED_OWNER_UID, email=dss.PROTECTED_OWNER_EMAIL)
        monkeypatch.setattr(dss.db, "usuario_atual", lambda: owner_user)

        assert dss.eh_conta_demo_atual() is False

        with pytest.raises(dss.DemoSecurityError):
            dss.resetar_conta_demo()

        with pytest.raises(dss.DemoSecurityError):
            dss.avancar_datas_demo(meses=1)

    def test_reset_bloqueia_user_id_divergente_da_sessao_demo(self, monkeypatch):
        demo_user = SimpleNamespace(id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", email=dss.DEMO_EMAIL)
        monkeypatch.setattr(dss.db, "usuario_atual", lambda: demo_user)

        # Passar o UID da conta principal mesmo logado na conta demo deve falhar
        with pytest.raises(dss.DemoSecurityError):
            dss.resetar_conta_demo(user_id=dss.PROTECTED_OWNER_UID)

        # Passar qualquer outro UID diferente da sessão deve falhar
        with pytest.raises(dss.DemoSecurityError):
            dss.avancar_datas_demo(meses=1, user_id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")

    def test_concorrencia_duplo_clique_bloqueada(self, monkeypatch):
        demo_user = SimpleNamespace(id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", email=dss.DEMO_EMAIL)
        monkeypatch.setattr(dss.db, "usuario_atual", lambda: demo_user)

        assert dss._DEMO_OP_LOCK.acquire(blocking=False) is True
        try:
            assert dss.operacao_demo_em_andamento() is True
            with pytest.raises(dss.DemoOperationInProgressError):
                dss.resetar_conta_demo()
            with pytest.raises(dss.DemoOperationInProgressError):
                dss.avancar_datas_demo(meses=1)
        finally:
            dss._DEMO_OP_LOCK.release()
        assert dss.operacao_demo_em_andamento() is False


# =============================================================================
# 2. ISOLAMENTO DE UI (DESKTOP & MOBILE, DARK & LIGHT)
# =============================================================================
class TestIsolamentoUIDemo:
    def _mock_page(self) -> SimpleNamespace:
        return SimpleNamespace(
            width=1280,
            height=800,
            theme_mode=ft.ThemeMode.DARK,
            overlay=[],
            update=lambda: None,
            show_dialog=lambda d: None,
            pop_dialog=lambda: None,
        )

    def test_badge_inexistente_em_conta_real(self, monkeypatch):
        owner_user = SimpleNamespace(id=dss.PROTECTED_OWNER_UID, email=dss.PROTECTED_OWNER_EMAIL)
        monkeypatch.setattr(dss.db, "usuario_atual", lambda: owner_user)
        p = self._mock_page()

        assert demo_mode_bar.criar_badge_modo_demo_desktop(p) is None
        assert demo_mode_bar.criar_barra_modo_demo_mobile(p) is None

    @pytest.mark.parametrize("is_dark", [True, False])
    def test_badge_renderiza_na_conta_demo_dark_e_light(self, monkeypatch, is_dark):
        demo_user = SimpleNamespace(id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", email=dss.DEMO_EMAIL)
        monkeypatch.setattr(dss.db, "usuario_atual", lambda: demo_user)
        monkeypatch.setattr(T, "IS_DARK", is_dark)
        p = self._mock_page()

        badge_desk = demo_mode_bar.criar_badge_modo_demo_desktop(p)
        barra_mob = demo_mode_bar.criar_barra_modo_demo_mobile(p)

        assert isinstance(badge_desk, ft.Container)
        assert isinstance(barra_mob, ft.Container)


# =============================================================================
# 3. DATAS RELATIVAS & AVANÇO DE DATAS (+1 MÊS)
# =============================================================================
class TestDatasDinamicasDemo:
    def test_meses_janela_demo_cobre_m_minus_2_a_m_plus_6(self):
        meses = dss.meses_janela_demo(date(2026, 12, 4))
        assert len(meses) == 9
        assert meses[0] == (2026, 10)
        assert meses[2] == (2026, 12)
        assert meses[-1] == (2027, 6)

        meses_jan = dss.meses_janela_demo(date(2027, 1, 1))
        assert meses_jan[0] == (2026, 11)
        assert meses_jan[2] == (2027, 1)
        assert meses_jan[-1] == (2027, 7)

    def test_somar_meses_data_clamping_fim_de_mes_e_bissexto(self):
        assert dss.somar_meses_data(date(2027, 1, 31), 1) == date(2027, 2, 28)
        assert dss.somar_meses_data(date(2028, 1, 31), 1) == date(2028, 2, 29)
        assert dss.somar_meses_data(date(2026, 12, 15), 1) == date(2027, 1, 15)
        assert dss.somar_meses_data(date(2027, 1, 10), -2) == date(2026, 11, 10)

    def test_shift_iso_e_fatura_str_virada_de_ano(self):
        assert dss._shift_iso_str("2026-12-31", 1) == "2027-01-31"
        assert dss._shift_iso_str("2026-12", 1) == "2027-01"
        assert dss._shift_fatura_str("12/2026", 1) == "01/2027"
        assert dss._shift_fatura_str("01/2027", -1) == "12/2026"

    def test_avancar_datas_ordem_decrescente_faturas_e_fechamentos(self, monkeypatch):
        demo_uid = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        demo_user = SimpleNamespace(id=demo_uid, email=dss.DEMO_EMAIL)
        monkeypatch.setattr(dss.db, "usuario_atual", lambda: demo_user)

        ordem_updates_faturas: list[tuple[int, int]] = []
        ordem_updates_fech: list[str] = []

        dados_mock = {
            "faturas": [
                {"id": "f1", "ano": 2026, "mes": 11, "data_fechamento": "2026-11-20", "data_vencimento": "2026-11-27", "data_pagamento": "2026-11-27"},
                {"id": "f2", "ano": 2026, "mes": 12, "data_fechamento": "2026-12-20", "data_vencimento": "2026-12-27", "data_pagamento": None},
            ],
            "lancamentos": [
                {"id": "l1", "data": "2026-12-06", "data_vencimento": "2026-12-06", "data_pagamento": None, "competencia_mes": None, "data_trabalho": "2026-11-29", "fatura": "12/2026", "status": "Pendente"},
            ],
            "caixinhas_teto": [
                {"id": "c1", "data_provisao": "2026-10-05", "data_alvo": "2027-05-06", "meses_pulados": ["2027-02"], "tipo_box": "padrao"},
            ],
            "caixinhas_teto_movimentacoes": [],
            "dembox_fatura_movs": [],
            "trabalho_fechamentos_diarios": [
                {"id": "t1", "data_trabalho": "2026-11-29"},
                {"id": "t2", "data_trabalho": "2026-12-03"},
            ],
            "lancamentos_inbox": [
                {"id": "i1", "dados_estruturados": {"data": "2026-12-04", "descricao": "Gasolina"}},
            ],
        }

        class FakeQuery:
            def __init__(self, tabela: str):
                self.tabela = tabela
                self._upd = None

            def select(self, *_):
                return self

            def update(self, payload):
                self._upd = payload
                return self

            def eq(self, *_):
                return self

            def execute(self):
                if self._upd is not None:
                    if self.tabela == "faturas":
                        ordem_updates_faturas.append((self._upd["ano"], self._upd["mes"]))
                    elif self.tabela == "trabalho_fechamentos_diarios":
                        ordem_updates_fech.append(self._upd["data_trabalho"])
                    return SimpleNamespace(data=[self._upd])
                return SimpleNamespace(data=list(dados_mock.get(self.tabela, [])))

        fake_sb = MagicMock()
        fake_sb.table.side_effect = lambda t: FakeQuery(t)
        fake_sb.rpc.return_value.execute.return_value = SimpleNamespace(data={})
        monkeypatch.setattr(dss.db, "supabase", fake_sb)
        monkeypatch.setattr(dss.db, "recalcular_saldo_caixinha", lambda cid: {})
        monkeypatch.setattr(dss, "invalidar_todos_caches_demo", lambda: None)

        res = dss.avancar_datas_demo(meses=1)

        # Faturas devem ser atualizadas da mais nova (2027-01) para a mais antiga (2026-12)
        assert ordem_updates_faturas == [(2027, 1), (2026, 12)]
        # Fechamentos de trabalho devem ser atualizados do mais recente (2027-01-03) para o mais antigo
        assert ordem_updates_fech == ["2027-01-03", "2026-12-29"]
        assert res["contadores"]["faturas"] == 2
        assert res["contadores"]["lancamentos"] == 1
        assert res["contadores"]["inbox"] == 1
