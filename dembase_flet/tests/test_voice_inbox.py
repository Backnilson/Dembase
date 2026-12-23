"""
=============================================================================
DemBase v3 — tests/test_voice_inbox.py
Suíte abrangente de testes automatizados (pytest, 100% offline/mockado) para o
Card #1: Lançamento por Voz (/voz) + Caixa de Entrada (Sininho / Inbox).

Cobre todos os 7 critérios de aceite:
  1. Anti-alucinação (UUIDs inventados descartados; IDs reais e nomes exatos/fuzzy resolvidos)
  2. Todos os 5 cenários da V1 (Despesa comum, Parcelado cartão, DemBox, Receita, Investimento Pote 6)
  3. Rascunhos incompletos (campos_faltantes em PT-BR + gate estrito em aprovar_rascunho_inbox)
  4. 1 lançamento por áudio (avisos preservados quando múltiplos itens são falados)
  5. Tratamento de erros de rede/API (GeminiVoiceProvider -> VoiceAIError, zero escrita no banco)
  6. Isolamento contábil (salvar_rascunho_inbox escreve APENAS em lancamentos_inbox)
  7. Privacidade / limpeza de áudio temporário + Isolamento de rota /voz + Smoke UI Dark/Light + SQL 040
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import date
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import flet as ft
import pytest

from core import router
from core.constants import ROTA_VOZ
import core.theme as T
from services import inbox_service
from services import lancamento_approval_service as approval_svc
from services.voice_ai import (
    GeminiVoiceProvider,
    VoiceAIError,
    VoiceParseResult,
    VoiceService,
    VoiceUserContext,
    criar_caminho_audio_temp,
    ler_e_apagar_audio_temp,
    pcm16_para_wav_bytes,
    rascunho_para_prefill,
    validar_e_normalizar_rascunho,
)


# =============================================================================
# FIXTURES & UUIDS CANÔNICOS DE TESTE
# =============================================================================
UID_USER = "00000000-0000-4000-8000-000000000001"
UID_CONTA_SANTANDER = "11111111-1111-4111-8111-111111111111"
UID_CONTA_NUBANK = "11111111-1111-4111-8111-111111111112"
UID_CARTAO_ITAU = "22222222-2222-4222-8222-222222222221"
UID_CARTAO_NUBANK = "22222222-2222-4222-8222-222222222222"
UID_CAT_ALIMENTACAO = "33333333-3333-4333-8333-333333333331"
UID_CAT_TRANSPORTE = "33333333-3333-4333-8333-333333333332"
UID_CAT_INVEST = "33333333-3333-4333-8333-333333333333"
UID_CAT_SALARIO = "33333333-3333-4333-8333-333333333334"
UID_SUB_MERCADO = "44444444-4444-4444-8444-444444444441"
UID_SUB_COMBUSTIVEL = "44444444-4444-4444-8444-444444444442"
UID_POTE_1 = "55555555-5555-4555-8555-555555555551"
UID_POTE_2 = "55555555-5555-4555-8555-555555555552"
UID_POTE_3 = "55555555-5555-4555-8555-555555555553"
UID_POTE_4 = "55555555-5555-4555-8555-555555555554"
UID_POTE_5 = "55555555-5555-4555-8555-555555555555"
UID_POTE_6 = "55555555-5555-4555-8555-555555555556"
UID_DEMBOX_MOTO = "66666666-6666-4666-8666-666666666661"
UID_MEMBRO_EU = "77777777-7777-4777-8777-777777777771"
UID_ALUCINADO = "99999999-9999-4999-8999-999999999999"


@pytest.fixture
def contexto_real() -> VoiceUserContext:
    """Contexto real completo do usuário — note o Pote 6 renomeado para 'Futuro XYZ'."""
    return VoiceUserContext(
        contas=[
            {"id": UID_CONTA_SANTANDER, "nome": "Santander"},
            {"id": UID_CONTA_NUBANK, "nome": "Nubank Conta"},
        ],
        cartoes=[
            {"id": UID_CARTAO_ITAU, "nome": "Itaú Click"},
            {"id": UID_CARTAO_NUBANK, "nome": "Nubank Ultravioleta"},
        ],
        categorias=[
            {"id": UID_CAT_ALIMENTACAO, "nome": "Alimentação", "tipo": "Despesa"},
            {"id": UID_CAT_TRANSPORTE, "nome": "Transporte", "tipo": "Despesa"},
            {"id": UID_CAT_INVEST, "nome": "Aportes", "tipo": "Despesa"},
            {"id": UID_CAT_SALARIO, "nome": "Renda Extra", "tipo": "Receita"},
        ],
        subcategorias=[
            {"id": UID_SUB_MERCADO, "nome": "Mercado", "categoria_id": UID_CAT_ALIMENTACAO},
            {"id": UID_SUB_COMBUSTIVEL, "nome": "Combustível", "categoria_id": UID_CAT_TRANSPORTE},
        ],
        potes=[
            {"id": UID_POTE_1, "nome": "Contas Fixas", "posicao": 1, "percentual": 40},
            {"id": UID_POTE_2, "nome": "Dia a Dia", "posicao": 2, "percentual": 20},
            # Propositalmente nomeado "Investimentos" na posição 3 para provar que Pote 6 nunca usa nome!
            {"id": UID_POTE_3, "nome": "Investimentos", "posicao": 3, "percentual": 10},
            {"id": UID_POTE_4, "nome": "Prazeres", "posicao": 4, "percentual": 10},
            {"id": UID_POTE_5, "nome": "Evolução", "posicao": 5, "percentual": 10},
            # Pote 6 renomeado arbitrariamente — DEVE ser reconhecido por posicao == 6
            {"id": UID_POTE_6, "nome": "Futuro XYZ", "posicao": 6, "percentual": 10},
        ],
        caixinhas=[
            {
                "id": UID_DEMBOX_MOTO,
                "nome": "Moto",
                "pote_id": UID_POTE_2,
                "categoria_id": UID_CAT_TRANSPORTE,
                "subcategoria_id": UID_SUB_COMBUSTIVEL,
                "conta_id": UID_CONTA_SANTANDER,
                "membro_id": UID_MEMBRO_EU,
            },
        ],
        membros=[
            {"id": UID_MEMBRO_EU, "nome": "Denilson"},
        ],
        data_referencia="2026-04-15",
    )


def _mock_page(width: int = 1280, height: int = 800) -> mock.MagicMock:
    page = mock.MagicMock()
    page.width = width
    page.height = height
    page.overlay = []
    page.services = []
    page.views = []
    page.run_task = mock.MagicMock()
    page.update = mock.MagicMock()
    page.open = mock.MagicMock()
    page.close = mock.MagicMock()
    return page


# =============================================================================
# 1. ANTI-ALUCINAÇÃO
# =============================================================================
class TestAntiAlucinacao:
    def test_uuids_inventados_sao_descartados(self, contexto_real: VoiceUserContext):
        raw = {
            "transcricao": "Gastei 50 reais no mercado",
            "tipo": "Despesa",
            "descricao": "Mercado",
            "valor": 50.0,
            "data": "2026-04-15",
            "forma_movimentacao": "Pix",
            "conta_id": UID_ALUCINADO,
            "cartao_id": UID_ALUCINADO,
            "caixinha_id": UID_ALUCINADO,
            "categoria_id": UID_ALUCINADO,
            "subcategoria_id": UID_ALUCINADO,
            "pote_id": UID_ALUCINADO,
            "membro_id": UID_ALUCINADO,
        }
        res = validar_e_normalizar_rascunho(raw, contexto_real)
        d = res.dados_estruturados
        assert d["conta_id"] is None
        assert d["cartao_id"] is None
        assert d["caixinha_id"] is None
        assert d["categoria_id"] is None
        assert d["subcategoria_id"] is None
        assert d["pote_id"] is None
        assert d["membro_id"] is None
        assert res.completo is False
        assert "Falta definir a categoria" in res.campos_faltantes
        assert "Falta definir a conta" in res.campos_faltantes
        assert "Falta definir o pote" in res.campos_faltantes

    def test_resolucao_por_ids_reais_e_nomes_exatos_e_fuzzy(self, contexto_real: VoiceUserContext):
        # Nomes exatos, sem acento e substring fuzzy ("ultravioleta" -> Nubank Ultravioleta)
        raw = {
            "transcricao": "Comprei no mercado 120 no Nubank Ultravioleta",
            "tipo": "Despesa",
            "descricao": "Compras no mercado",
            "valor": "120,50",
            "data": "15/04/2026",
            "forma_movimentacao": "credito",
            "cartao_nome": "ultravioleta",
            "categoria_nome": "alimentacao",
            "subcategoria_nome": "Mercado",
            "pote_nome": "Dia a Dia",
            "membro_nome": "Denilson",
        }
        res = validar_e_normalizar_rascunho(raw, contexto_real)
        d = res.dados_estruturados
        assert res.completo is True
        assert d["valor"] == 120.50
        assert d["data"] == "2026-04-15"
        assert d["cartao_id"] == UID_CARTAO_NUBANK
        assert d["categoria_id"] == UID_CAT_ALIMENTACAO
        assert d["subcategoria_id"] == UID_SUB_MERCADO
        assert d["pote_id"] == UID_POTE_2
        assert d["membro_id"] == UID_MEMBRO_EU
        assert d["regra"] == "Essencial"

    def test_categoria_tipo_oposto_e_subcategoria_incompativel_descartadas(
        self, contexto_real: VoiceUserContext
    ):
        # Categoria de Receita enviada em uma Despesa -> descartada
        raw = {
            "transcricao": "Paguei 80 de almoço",
            "tipo": "Despesa",
            "descricao": "Almoço",
            "valor": 80.0,
            "forma_movimentacao": "Pix",
            "conta_id": UID_CONTA_SANTANDER,
            "categoria_id": UID_CAT_SALARIO,  # Receita!
            "pote_id": UID_POTE_2,
        }
        res = validar_e_normalizar_rascunho(raw, contexto_real)
        assert res.dados_estruturados["categoria_id"] is None
        assert res.completo is False

        # Subcategoria de Transporte enviada com categoria Alimentação -> subcategoria descartada
        raw2 = {
            "transcricao": "Mercado 80",
            "tipo": "Despesa",
            "descricao": "Mercado",
            "valor": 80.0,
            "forma_movimentacao": "Pix",
            "conta_id": UID_CONTA_SANTANDER,
            "categoria_id": UID_CAT_ALIMENTACAO,
            "subcategoria_id": UID_SUB_COMBUSTIVEL,  # pertence a Transporte!
            "pote_id": UID_POTE_2,
        }
        res2 = validar_e_normalizar_rascunho(raw2, contexto_real)
        assert res2.dados_estruturados["categoria_id"] == UID_CAT_ALIMENTACAO
        assert res2.dados_estruturados["subcategoria_id"] is None


# =============================================================================
# 2. TODOS OS 5 CENÁRIOS DA V1 (VALIDATOR + PREFILL + APPROVAL MOCKADO E2E)
# =============================================================================
class TestCincoCenariosV1:
    @pytest.mark.parametrize("forma", ["Pix", "Débito", "Crédito", "Dinheiro"])
    def test_cenario_1_despesa_comum(self, contexto_real: VoiceUserContext, forma: str):
        raw = {
            "transcricao": f"Gastei 45 reais de almoço no {forma}",
            "tipo": "Despesa",
            "descricao": "Almoço",
            "valor": 45.0,
            "data": "2026-04-15",
            "forma_movimentacao": forma,
            "conta_id": None if forma == "Crédito" else UID_CONTA_SANTANDER,
            "cartao_id": UID_CARTAO_ITAU if forma == "Crédito" else None,
            "categoria_id": UID_CAT_ALIMENTACAO,
            "pote_id": UID_POTE_2,
        }
        res = validar_e_normalizar_rascunho(raw, contexto_real)
        assert res.completo is True
        assert res.campos_faltantes == []
        d = res.dados_estruturados
        assert d["forma_movimentacao"] == forma
        assert d["total_parcelas"] == 1
        assert d["regra"] == "Essencial"

        prefill = rascunho_para_prefill(d)
        assert prefill["tipo"] == "Despesa"
        assert prefill["forma_movimentacao"] == forma
        assert prefill["valor"] == 45.0

        item_inbox = {
            "id": "inbox-c1",
            "transcricao": res.transcricao,
            "origem": "voz",
            "dados_estruturados": d,
            "completo": True,
        }
        with mock.patch.object(
            approval_svc.db, "criar_lancamento_recorrente", return_value={"sucesso": True, "id": "lanc-1"}
        ) as m_criar, \
             mock.patch.object(approval_svc.db, "registrar_memoria_evolutiva_lancamento", create=True), \
             mock.patch.object(approval_svc.db, "invalidar_cache") as m_inv, \
             mock.patch.object(approval_svc, "marcar_inbox_aprovado", return_value=True) as m_aprov:
            out = approval_svc.aprovar_rascunho_inbox(item_inbox, contexto=contexto_real)

        assert out == {"lancamento_id": "lanc-1", "item_id": "inbox-c1"}
        m_criar.assert_called_once()
        kwargs = m_criar.call_args.kwargs
        assert kwargs["modo"] == "unica"
        assert kwargs["quantidade"] == 1
        assert kwargs["dados"]["forma_movimentacao"] == forma
        if forma == "Crédito":
            assert kwargs["dados"]["cartao_id"] == UID_CARTAO_ITAU
            assert kwargs["dados"]["conta_id"] is None
            assert kwargs["dados"]["status"] == "Pendente"
        else:
            assert kwargs["dados"]["conta_id"] == UID_CONTA_SANTANDER
            assert kwargs["dados"]["cartao_id"] is None
        m_aprov.assert_called_once_with("inbox-c1", "lanc-1")
        assert m_inv.call_count >= 3

    def test_cenario_2_compra_parcelada_cartao(self, contexto_real: VoiceUserContext):
        raw = {
            "transcricao": "Comprei 3 bonecos de R$ 85 no mercado no Itaú crédito em 3 vezes",
            "tipo": "Despesa",
            "descricao": "3 bonecos",
            "valor": 255.0,
            "data": "2026-04-15",
            "forma_movimentacao": "Crédito",
            "cartao_id": UID_CARTAO_ITAU,
            "categoria_id": UID_CAT_ALIMENTACAO,
            "pote_id": UID_POTE_4,
            "total_parcelas": 3,
        }
        res = validar_e_normalizar_rascunho(raw, contexto_real)
        assert res.completo is True
        d = res.dados_estruturados
        assert d["total_parcelas"] == 3
        assert d["forma_movimentacao"] == "Crédito"
        assert d["status"] == "Pendente"
        assert d["regra"] == "Estilo de Vida"

        prefill = rascunho_para_prefill(d)
        assert prefill["total_parcelas"] == 3
        assert prefill["cartao_id"] == UID_CARTAO_ITAU

        item_inbox = {
            "id": "inbox-c2",
            "transcricao": res.transcricao,
            "origem": "voz",
            "dados_estruturados": d,
            "completo": True,
        }
        with mock.patch.object(
            approval_svc.db, "criar_lancamento_recorrente", return_value={"sucesso": True, "ids": ["lanc-p1", "lanc-p2", "lanc-p3"]}
        ) as m_criar, \
             mock.patch.object(approval_svc.db, "registrar_memoria_evolutiva_lancamento", create=True), \
             mock.patch.object(approval_svc.db, "invalidar_cache") as m_inv, \
             mock.patch.object(approval_svc, "marcar_inbox_aprovado", return_value=True) as m_aprov:
            out = approval_svc.aprovar_rascunho_inbox(item_inbox, contexto=contexto_real)

        assert out["lancamento_id"] == "lanc-p1"
        kwargs = m_criar.call_args.kwargs
        assert kwargs["modo"] == "parcelada"
        assert kwargs["valor_modo"] == "parcelado"
        assert kwargs["quantidade"] == 3
        assert kwargs["dados"]["cartao_id"] == UID_CARTAO_ITAU
        assert kwargs["dados"]["conta_id"] is None
        caches_invalidados = {c.args[0] for c in m_inv.call_args_list}
        assert {"lancamentos", "cartoes", "faturas", "potes_resumo", "dashboard"}.issubset(caches_invalidados)
        m_aprov.assert_called_once_with("inbox-c2", "lanc-p1")

    def test_cenario_3_dembox_heranca_e_recalculo_saldo(self, contexto_real: VoiceUserContext):
        # IA informa APENAS caixinha_nome="Moto" — validator DEVE herdar pote, categoria, subcategoria, conta, membro!
        raw = {
            "transcricao": "50 de gasolina na caixinha Moto",
            "tipo": "Despesa",
            "descricao": "Gasolina",
            "valor": 50.0,
            "data": "2026-04-15",
            "forma_movimentacao": "Caixinha",
            "caixinha_nome": "Moto",
        }
        res = validar_e_normalizar_rascunho(raw, contexto_real)
        assert res.completo is True
        d = res.dados_estruturados
        assert d["forma_movimentacao"] == "Caixinha"
        assert d["caixinha_id"] == UID_DEMBOX_MOTO
        assert d["pote_id"] == UID_POTE_2
        assert d["categoria_id"] == UID_CAT_TRANSPORTE
        assert d["subcategoria_id"] == UID_SUB_COMBUSTIVEL
        assert d["conta_id"] == UID_CONTA_SANTANDER
        assert d["membro_id"] == UID_MEMBRO_EU
        assert d["status"] == "Pago"

        prefill = rascunho_para_prefill(d)
        assert prefill["caixinha_id"] == UID_DEMBOX_MOTO
        assert prefill["forma_movimentacao"] == "Caixinha"

        item_inbox = {
            "id": "inbox-c3",
            "transcricao": res.transcricao,
            "origem": "voz",
            "dados_estruturados": d,
            "completo": True,
        }
        with mock.patch.object(
            approval_svc.db, "criar_lancamento_recorrente", return_value={"sucesso": True, "id": "lanc-box"}
        ) as m_criar, \
             mock.patch.object(approval_svc.db, "registrar_memoria_evolutiva_lancamento", create=True), \
             mock.patch.object(approval_svc.db, "recalcular_saldo_caixinha") as m_recalc, \
             mock.patch.object(approval_svc.db, "invalidar_cache") as m_inv, \
             mock.patch.object(approval_svc, "marcar_inbox_aprovado", return_value=True):
            out = approval_svc.aprovar_rascunho_inbox(item_inbox, contexto=contexto_real)

        assert out["lancamento_id"] == "lanc-box"
        dados_db = m_criar.call_args.kwargs["dados"]
        assert dados_db["forma_movimentacao"] == "Caixinha"
        assert dados_db["subtipo"] == "Consumo Caixinha"
        assert dados_db["caixinha_id"] == UID_DEMBOX_MOTO
        assert dados_db["conta_id"] is None
        m_recalc.assert_called_once_with(UID_DEMBOX_MOTO)
        caches_invalidados = {c.args[0] for c in m_inv.call_args_list}
        assert "caixinhas" in caches_invalidados

    def test_cenario_4_receita_distribuicao_6_potes(self, contexto_real: VoiceUserContext):
        raw = {
            "transcricao": "Recebi 200 de evento no Santander",
            "tipo": "Receita",
            "descricao": "Evento",
            "valor": 200.0,
            "data": "2026-04-15",
            "conta_nome": "Santander",
            "categoria_nome": "Renda Extra",
            # Mesmo se a IA tentar mandar pote/regra em Receita, devem ser zerados!
            "pote_id": UID_POTE_1,
            "regra": "Essencial",
        }
        res = validar_e_normalizar_rascunho(raw, contexto_real)
        assert res.completo is True
        d = res.dados_estruturados
        assert d["tipo"] == "Receita"
        assert d["regra"] is None
        assert d["pote_id"] is None
        assert d["cartao_id"] is None
        assert d["caixinha_id"] is None
        assert d["conta_id"] == UID_CONTA_SANTANDER

        prefill = rascunho_para_prefill(d)
        assert prefill["tipo"] == "Receita"
        assert prefill["regra"] is None
        assert prefill["pote_id"] is None

        item_inbox = {
            "id": "inbox-c4",
            "transcricao": res.transcricao,
            "origem": "voz",
            "dados_estruturados": d,
            "completo": True,
        }
        dist_fake = [{"pote_id": UID_POTE_1, "valor": 80.0}]
        with mock.patch.object(
            approval_svc.db, "criar_lancamento_recorrente", return_value={"sucesso": True, "id": "lanc-rec"}
        ) as m_criar, \
             mock.patch.object(approval_svc.db, "registrar_memoria_evolutiva_lancamento", create=True), \
             mock.patch.object(approval_svc.potes_svc, "carregar_potes", return_value=contexto_real.potes), \
             mock.patch.object(approval_svc.potes_svc.P, "distribuir_valor", return_value=dist_fake) as m_dist, \
             mock.patch.object(approval_svc.db, "registrar_distribuicao_receita") as m_reg_dist, \
             mock.patch.object(approval_svc.db, "invalidar_cache"), \
             mock.patch.object(approval_svc, "marcar_inbox_aprovado", return_value=True):
            out = approval_svc.aprovar_rascunho_inbox(item_inbox, contexto=contexto_real)

        assert out["lancamento_id"] == "lanc-rec"
        dados_db = m_criar.call_args.kwargs["dados"]
        assert dados_db["tipo"] == "Receita"
        assert dados_db["regra"] is None
        assert dados_db["pote_id"] is None
        m_dist.assert_called_once_with(200.0, contexto_real.potes)
        m_reg_dist.assert_called_once_with("lanc-rec", dist_fake)

    def test_cenario_5_investimento_pote_6_por_posicao_e_sobra_mes_passado(
        self, contexto_real: VoiceUserContext
    ):
        # 5a: Pote 6 renomeado para "Futuro XYZ" (posicao == 6) + "sobra do mês passado"
        raw = {
            "transcricao": "Apliquei 500 da sobra do mês passado no Futuro XYZ via Pix Santander",
            "tipo": "Despesa",
            "descricao": "Aporte Tesouro",
            "valor": 500.0,
            "data": "2026-04-15",
            "forma_movimentacao": "Pix",
            "conta_id": UID_CONTA_SANTANDER,
            "categoria_id": UID_CAT_INVEST,
            "pote_id": UID_POTE_6,  # nome="Futuro XYZ", posicao=6
        }
        res = validar_e_normalizar_rascunho(raw, contexto_real)
        assert res.completo is True
        d = res.dados_estruturados
        assert d["pote_id"] == UID_POTE_6
        assert d["regra"] == "Investimento"
        assert d["competencia_mes"] == "2026-03-01"
        assert d["_labels"]["pote_posicao"] == 6

        prefill = rascunho_para_prefill(d)
        assert prefill["competencia_mes"] == "2026-03-01"

        item_inbox = {
            "id": "inbox-c5",
            "transcricao": res.transcricao,
            "origem": "voz",
            "dados_estruturados": d,
            "completo": True,
        }
        with mock.patch.object(
            approval_svc.db, "criar_lancamento_recorrente", return_value={"sucesso": True, "id": "lanc-inv"}
        ) as m_criar, \
             mock.patch.object(approval_svc.db, "registrar_memoria_evolutiva_lancamento", create=True), \
             mock.patch.object(approval_svc.db, "invalidar_cache"), \
             mock.patch.object(approval_svc, "marcar_inbox_aprovado", return_value=True):
            out = approval_svc.aprovar_rascunho_inbox(item_inbox, contexto=contexto_real)

        assert out["lancamento_id"] == "lanc-inv"
        dados_db = m_criar.call_args.kwargs["dados"]
        assert dados_db["pote_id"] == UID_POTE_6
        assert dados_db["competencia_mes"] == "2026-03-01"

        # 5b: Pote 3 chamado "Investimentos" (posicao == 3 != 6) NUNCA deve receber competencia_mes!
        raw_pote3 = dict(raw, pote_id=UID_POTE_3)
        res_p3 = validar_e_normalizar_rascunho(raw_pote3, contexto_real)
        assert res_p3.dados_estruturados["pote_id"] == UID_POTE_3
        assert res_p3.dados_estruturados["competencia_mes"] is None

        # 5c: Virada de ano (janeiro -> dezembro do ano anterior)
        ctx_jan = VoiceUserContext(
            contas=contexto_real.contas,
            categorias=contexto_real.categorias,
            potes=contexto_real.potes,
            data_referencia="2026-01-05",
        )
        raw_jan = dict(raw, data="2026-01-05")
        res_jan = validar_e_normalizar_rascunho(raw_jan, ctx_jan)
        assert res_jan.dados_estruturados["competencia_mes"] == "2025-12-01"


# =============================================================================
# 3. RASCUNHOS INCOMPLETOS & GATE ESTRITO DE APROVAÇÃO
# =============================================================================
class TestRascunhoIncompleto:
    def test_campos_faltantes_em_portugues_e_gate_aprovar(self, contexto_real: VoiceUserContext):
        # Faltando valor, descrição, categoria, forma de pagamento e pote
        raw = {
            "transcricao": "comprei um negócio aí",
            "tipo": "Despesa",
        }
        res = validar_e_normalizar_rascunho(raw, contexto_real)
        assert res.completo is False
        assert "Falta definir o valor" in res.campos_faltantes
        assert "Falta definir a descrição" in res.campos_faltantes
        assert "Falta definir a categoria" in res.campos_faltantes
        assert "Falta definir a forma de pagamento" in res.campos_faltantes
        assert "Falta definir o pote" in res.campos_faltantes

        # Gate estrito: aprovar_rascunho_inbox DEVE levantar ValueError e NUNCA chamar criar_lancamento_recorrente
        item_incompleto = {
            "id": "inbox-inc",
            "transcricao": res.transcricao,
            "dados_estruturados": res.dados_estruturados,
            "completo": True,  # Mesmo adulterado no payload, revalidação bloqueia!
        }
        with mock.patch.object(approval_svc.db, "criar_lancamento_recorrente") as m_criar:
            with pytest.raises(ValueError, match="Rascunho incompleto"):
                approval_svc.aprovar_rascunho_inbox(item_incompleto, contexto=contexto_real)
        m_criar.assert_not_called()

    def test_faltantes_especificos_cartao_e_dembox(self, contexto_real: VoiceUserContext):
        res_cred = validar_e_normalizar_rascunho(
            {
                "tipo": "Despesa",
                "descricao": "Livro",
                "valor": 60,
                "forma_movimentacao": "Crédito",
                "categoria_id": UID_CAT_ALIMENTACAO,
                "pote_id": UID_POTE_5,
            },
            contexto_real,
        )
        assert res_cred.completo is False
        assert "Falta definir o cartão de crédito" in res_cred.campos_faltantes

        res_box = validar_e_normalizar_rascunho(
            {
                "tipo": "Despesa",
                "descricao": "Óleo",
                "valor": 40,
                "forma_movimentacao": "Caixinha",
                "categoria_id": UID_CAT_TRANSPORTE,
                "pote_id": UID_POTE_2,
            },
            contexto_real,
        )
        assert res_box.completo is False
        assert "Falta definir o DemBox" in res_box.campos_faltantes


# =============================================================================
# 4. 1 LANÇAMENTO POR ÁUDIO (AVISOS PRESERVADOS)
# =============================================================================
def test_multiplos_lancamentos_preserva_avisos(contexto_real: VoiceUserContext):
    raw = {
        "transcricao": "Gastei 30 no café e 50 na farmácia no Pix Santander",
        "multiplos_lancamentos": True,
        "avisos": ["Fale apenas um lançamento por áudio."],
        "tipo": "Despesa",
        "descricao": "Café",
        "valor": 30.0,
        "forma_movimentacao": "Pix",
        "conta_id": UID_CONTA_SANTANDER,
        "categoria_id": UID_CAT_ALIMENTACAO,
        "pote_id": UID_POTE_2,
    }
    res = validar_e_normalizar_rascunho(raw, contexto_real)
    assert res.completo is True
    assert len(res.avisos) >= 1
    assert any("um lançamento" in a.lower() for a in res.avisos)


# =============================================================================
# 5. ERROS DE REDE/API NO GEMINI PROVIDER (SEM ESCRITA NO BANCO)
# =============================================================================
class TestGeminiErrorHandling:
    def test_chave_ausente_gera_voice_ai_error(self, contexto_real: VoiceUserContext, monkeypatch):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        prov = GeminiVoiceProvider(api_key=None)
        with pytest.raises(VoiceAIError) as exc_info:
            prov.extrair_texto("Almoço 30 reais", contexto_real)
        assert exc_info.value.codigo == "chave_ausente"

    @pytest.mark.parametrize(
        "erro_bruto,codigo_esperado",
        [
            (RuntimeError("429 RESOURCE_EXHAUSTED quota"), "cota_excedida"),
            (RuntimeError("401 PERMISSION_DENIED invalid api_key"), "chave_invalida"),
            (TimeoutError("Connection timed out"), "erro_rede"),
            (RuntimeError("unexpected failure"), "erro_api"),
        ],
    )
    def test_erros_api_mapeados_para_voice_ai_error_sem_escrita_db(
        self,
        contexto_real: VoiceUserContext,
        erro_bruto: Exception,
        codigo_esperado: str,
    ):
        prov = GeminiVoiceProvider(api_key="fake-key-for-test")
        fake_client = mock.MagicMock()
        fake_client.models.generate_content.side_effect = erro_bruto

        with mock.patch("google.genai.Client", return_value=fake_client), \
             mock.patch.object(inbox_service.db, "supabase") as m_supa:
            svc = VoiceService(provider=prov)
            with pytest.raises(VoiceAIError) as exc_info:
                svc.processar_audio(b"RIFF....WAVE", "audio/wav", contexto_real)

        assert exc_info.value.codigo == codigo_esperado
        m_supa.table.assert_not_called()

    def test_audio_vazio_e_inaudivel_geram_voice_ai_error(self, contexto_real: VoiceUserContext):
        prov = GeminiVoiceProvider(api_key="fake-key")
        with pytest.raises(VoiceAIError) as exc_vazio:
            prov.transcrever_e_extrair_audio(b"", "audio/wav", contexto_real)
        assert exc_vazio.value.codigo == "audio_vazio"

        fake_client = mock.MagicMock()
        fake_client.models.generate_content.return_value = SimpleNamespace(
            text='{"inaudivel": true, "transcricao": ""}'
        )
        with mock.patch("google.genai.Client", return_value=fake_client):
            with pytest.raises(VoiceAIError) as exc_inaud:
                prov.transcrever_e_extrair_audio(b"1234", "audio/wav", contexto_real)
        assert exc_inaud.value.codigo == "inaudivel"


# =============================================================================
# 6. ISOLAMENTO CONTÁBIL (INBOX SERVICE)
# =============================================================================
class TestIsolamentoContabil:
    def test_salvar_rascunho_inbox_escreve_apenas_em_lancamentos_inbox(self):
        inbox_service.invalidar_cache_inbox()
        resultado = VoiceParseResult(
            transcricao="Café 15 reais no Pix",
            dados_estruturados={"tipo": "Despesa", "valor": 15.0, "descricao": "Café"},
            campos_faltantes=["Falta definir a conta"],
            avisos=[],
            completo=False,
        )

        mock_table = mock.MagicMock()
        mock_table.insert.return_value.execute.return_value = SimpleNamespace(
            data=[{"id": "inbox-99", "status": "pendente", "transcricao": "Café 15 reais no Pix"}]
        )
        mock_supa = mock.MagicMock()
        mock_supa.table.return_value = mock_table

        with mock.patch.object(inbox_service.db, "usuario_atual", return_value=SimpleNamespace(id=UID_USER)), \
             mock.patch.object(inbox_service.db, "supabase", mock_supa), \
             mock.patch.object(inbox_service.db, "criar_lancamento_recorrente") as m_lanc, \
             mock.patch.object(inbox_service.db, "recalcular_saldo_caixinha") as m_box, \
             mock.patch.object(inbox_service.db, "registrar_distribuicao_receita") as m_potes:
            salvo = inbox_service.salvar_rascunho_inbox(resultado, origem="voz")

        assert salvo["id"] == "inbox-99"
        mock_supa.table.assert_called_once_with("lancamentos_inbox")
        inserted_payload = mock_table.insert.call_args.args[0]
        assert inserted_payload["status"] == "pendente"
        assert inserted_payload["user_id"] == UID_USER
        assert inserted_payload["completo"] is False
        m_lanc.assert_not_called()
        m_box.assert_not_called()
        m_potes.assert_not_called()

    def test_carregar_contexto_leve_voz_nao_toca_modulos_pesados(self):
        with mock.patch.object(inbox_service.db, "listar_contas", return_value=[]), \
             mock.patch.object(inbox_service.db, "listar_cartoes", return_value=[]), \
             mock.patch.object(inbox_service.db, "listar_categorias", return_value=[]), \
             mock.patch.object(inbox_service.db, "listar_subcategorias", return_value=[]), \
             mock.patch.object(inbox_service.db, "listar_potes", return_value=[]), \
             mock.patch.object(inbox_service.db, "listar_caixinhas_opcoes", return_value=[]), \
             mock.patch.object(inbox_service.db, "listar_membros", return_value=[]), \
             mock.patch.object(inbox_service.db, "aquecer_cache") as m_aquecer, \
             mock.patch.object(inbox_service.db, "gerar_recorrentes_pendentes") as m_rec:
            ctx = inbox_service.carregar_contexto_leve_voz()

        assert isinstance(ctx, VoiceUserContext)
        assert ctx.data_referencia == date.today().isoformat()
        m_aquecer.assert_not_called()
        m_rec.assert_not_called()

    def test_leitura_inbox_degrada_graciosamente_em_erro(self):
        inbox_service.invalidar_cache_inbox()
        mock_supa = mock.MagicMock()
        mock_supa.table.side_effect = RuntimeError("relation lancamentos_inbox does not exist")

        with mock.patch.object(inbox_service.db, "usuario_atual", return_value=SimpleNamespace(id=UID_USER)), \
             mock.patch.object(inbox_service.db, "supabase", mock_supa):
            assert inbox_service.listar_inbox_pendentes(forcar_atualizacao=True) == []
            assert inbox_service.contar_inbox_pendentes(forcar_atualizacao=True) == 0


# =============================================================================
# 7. PRIVACIDADE / LIMPEZA DE ÁUDIO TEMPORÁRIO
# =============================================================================
class TestPrivacidadeAudioTemp:
    def test_ler_e_apagar_audio_temp_remove_arquivo_imediatamente(self):
        tmp = criar_caminho_audio_temp(".wav")
        Path(tmp).write_bytes(b"RIFF_FAKE_WAV_DATA")
        assert os.path.exists(tmp)

        dados, mime = ler_e_apagar_audio_temp(tmp)
        assert dados == b"RIFF_FAKE_WAV_DATA"
        assert mime == "audio/wav"
        assert not os.path.exists(tmp)

    def test_ler_e_apagar_audio_temp_remove_arquivo_mesmo_em_erro(self):
        tmp = criar_caminho_audio_temp(".m4a")
        Path(tmp).write_bytes(b"")  # vazio -> deve levantar VoiceAIError E ainda apagar!
        assert os.path.exists(tmp)

        with pytest.raises(VoiceAIError) as exc_info:
            ler_e_apagar_audio_temp(tmp)
        assert exc_info.value.codigo == "audio_vazio"
        assert not os.path.exists(tmp)

    def test_pcm16_para_wav_bytes_em_ram(self):
        wav = pcm16_para_wav_bytes([b"\x00\x00" * 160], sample_rate=16000, channels=1)
        assert wav[:4] == b"RIFF"
        assert b"WAVE" in wav[:16]


# =============================================================================
# 8. ISOLAMENTO DE ROTA /voz
# =============================================================================
class TestIsolamentoRotaVoz:
    def test_rota_voz_isolada_sem_shell_e_sem_pilha_ancestral(self):
        assert ROTA_VOZ == "/voz"
        assert ROTA_VOZ in router._ROTAS_SEM_SHELL
        assert router.montar_pilha("/voz", logado=True) == ["/voz"]
        assert router.montar_pilha("/voz", logado=False) == [router.ROTA_AUTH]


# =============================================================================
# 9. MIGRAÇÃO SQL 040 (RLS ESTRITO, IDEMPOTÊNCIA, ZERO COLUNAS DE ÁUDIO)
# =============================================================================
def test_migracao_040_sql_rls_idempotente_e_sem_audio():
    sql_path = Path(__file__).resolve().parent.parent / "migrations" / "040_inbox_voz.sql"
    assert sql_path.exists()
    sql = sql_path.read_text(encoding="utf-8")
    sql_low = sql.lower()

    assert "create table if not exists public.lancamentos_inbox" in sql_low
    assert "create index if not exists" in sql_low
    assert "enable row level security" in sql_low
    assert "drop policy if exists" in sql_low
    assert "auth.uid()" in sql_low
    assert "create or replace function" in sql_low
    assert "drop trigger if exists" in sql_low

    # Garante zero colunas de áudio bruto na definição da tabela
    bloco_create = sql_low.split("create table if not exists public.lancamentos_inbox")[1].split(");")[0]
    for proibido in ("audio_bytes", "audio_url", "audio_blob", "audio_path", "bytea"):
        assert proibido not in bloco_create


# =============================================================================
# 10. SMOKE TEST DE RENDERIZAÇÃO UI (DARK & LIGHT MODE, MOBILE & DESKTOP)
# =============================================================================
class TestRenderUIDarkLight:
    @pytest.mark.parametrize("dark_mode", [True, False])
    @pytest.mark.parametrize("largura", [390, 1280])
    def test_voz_view_renderiza_sem_erro_dark_e_light(self, dark_mode: bool, largura: int):
        from views.voz_view import construir_view_voz

        T.aplicar_paleta(dark_mode)
        page = _mock_page(width=largura, height=844)
        view = construir_view_voz(page)
        assert isinstance(view, ft.View)
        assert view.route == ROTA_VOZ
        assert len(view.controls) >= 1

    @pytest.mark.parametrize("dark_mode", [True, False])
    @pytest.mark.parametrize("largura", [390, 1280])
    def test_inbox_sheet_renderiza_completo_incompleto_e_vazio_dark_e_light(
        self, dark_mode: bool, largura: int
    ):
        from views.widgets import inbox_sheet

        T.aplicar_paleta(dark_mode)
        item_completo = {
            "id": "it-1",
            "transcricao": "Paguei 45 de almoço no Pix Santander",
            "completo": True,
            "campos_faltantes": [],
            "avisos": [],
            "dados_estruturados": {
                "tipo": "Despesa",
                "descricao": "Almoço",
                "valor": 45.0,
                "data": "2026-04-15",
                "forma_movimentacao": "Pix",
                "total_parcelas": 1,
                "_labels": {
                    "conta_nome": "Santander",
                    "categoria_nome": "Alimentação",
                    "pote_nome": "Dia a Dia",
                    "pote_posicao": 2,
                },
            },
        }
        item_incompleto = {
            "id": "it-2",
            "transcricao": "Comprei um negócio de 90 reais",
            "completo": False,
            "campos_faltantes": ["Falta definir a categoria", "Falta definir a conta"],
            "avisos": ["Fale apenas um lançamento por áudio."],
            "dados_estruturados": {
                "tipo": "Despesa",
                "descricao": "Compra",
                "valor": 90.0,
                "data": "2026-04-15",
                "total_parcelas": 1,
                "_labels": {},
            },
        }

        card_ok = inbox_sheet._montar_card_rascunho(
            item_completo, lambda _: None, lambda _: None, lambda _: None
        )
        card_inc = inbox_sheet._montar_card_rascunho(
            item_incompleto, lambda _: None, lambda _: None, lambda _: None
        )
        assert isinstance(card_ok, ft.Container)
        assert isinstance(card_inc, ft.Container)

        # Verifica botão Aprovar estritamente desabilitado em rascunho incompleto
        botoes_inc: list[ft.Control] = []

        def _coletar_botoes(ctrl):
            if isinstance(ctrl, (ft.FilledButton, ft.OutlinedButton, ft.TextButton)):
                botoes_inc.append(ctrl)
            for attr in ("content", "controls"):
                v = getattr(ctrl, attr, None)
                if v is None:
                    continue
                for filho in (v if isinstance(v, list) else [v]):
                    if isinstance(filho, ft.Control):
                        _coletar_botoes(filho)

        _coletar_botoes(card_inc)
        btns_aprovar = [b for b in botoes_inc if getattr(b, "content", None) == "✓ Aprovar"]
        assert len(btns_aprovar) == 1
        assert btns_aprovar[0].disabled is True

        # Smoke test completo de abrir_inbox_sheet_async (com itens e vazio)
        page = _mock_page(width=largura, height=844)
        with mock.patch.object(inbox_sheet, "listar_inbox_pendentes", return_value=[item_completo, item_incompleto]), \
             mock.patch.object(inbox_sheet, "abrir_dialogo") as m_abrir:
            asyncio.run(inbox_sheet.abrir_inbox_sheet_async(page))
        m_abrir.assert_called_once()
        dlg = m_abrir.call_args.args[1]
        if largura < 768:
            assert isinstance(dlg, ft.BottomSheet)
        else:
            assert isinstance(dlg, ft.AlertDialog)

        # Estado vazio
        page_vazio = _mock_page(width=largura, height=844)
        with mock.patch.object(inbox_sheet, "listar_inbox_pendentes", return_value=[]), \
             mock.patch.object(inbox_sheet, "abrir_dialogo") as m_abrir_v:
            asyncio.run(inbox_sheet.abrir_inbox_sheet_async(page_vazio))
        m_abrir_v.assert_called_once()


# =============================================================================
# 11. CAPTURA DE MICROFONE AO VIVO (WEB/PWA PCM16 STREAMING + DESKTOP WAV)
# =============================================================================
class TestCapturaMicrofoneWebEDesktop:
    def _coletar_controles(self, ctrl) -> list:
        out = []

        def _walk(c):
            if c is None:
                return
            out.append(c)
            for attr in ("content", "controls"):
                v = getattr(c, attr, None)
                if v is None:
                    continue
                for filho in (v if isinstance(v, list) else [v]):
                    if isinstance(filho, ft.Control):
                        _walk(filho)

        _walk(ctrl)
        return out

    def _encontrar_por_tooltip(self, view: ft.View, tooltip: str):
        for c in self._coletar_controles(view):
            if getattr(c, "tooltip", None) == tooltip:
                return c
        return None

    def _coletar_textos(self, view: ft.View) -> list[str]:
        return [
            str(getattr(c, "value", "") or "")
            for c in self._coletar_controles(view)
            if isinstance(c, ft.Text)
        ]

    def test_criar_gravador_flet_instancia_sem_typeerror_web_e_desktop(self):
        import flet_audio_recorder as far
        from services.voice_ai.audio_capture import criar_gravador_flet, extrair_chunk_pcm16

        # Desktop (WAV)
        rec_desk = criar_gravador_flet(encoder_pcm=False, sample_rate=16000, channels=1)
        assert isinstance(rec_desk, far.AudioRecorder)
        assert rec_desk.configuration.encoder == far.AudioEncoder.WAV
        assert rec_desk.configuration.channels == 1
        assert rec_desk.configuration.sample_rate == 16000

        # Web/PWA (PCM16 streaming)
        cb = lambda e: None
        rec_web = criar_gravador_flet(on_stream=cb, encoder_pcm=True, sample_rate=16000, channels=1)
        assert isinstance(rec_web, far.AudioRecorder)
        assert rec_web.configuration.encoder == far.AudioEncoder.PCM16BITS
        assert rec_web.configuration.channels == 1
        assert rec_web.on_stream is cb

        # Extração robusta de chunks PCM16
        assert extrair_chunk_pcm16(SimpleNamespace(chunk=b"\x01\x02")) == b"\x01\x02"
        assert extrair_chunk_pcm16(bytearray(b"\x03\x04")) == b"\x03\x04"
        assert extrair_chunk_pcm16([10, 20, 30]) == bytes([10, 20, 30])
        assert extrair_chunk_pcm16("AQID") == b"\x01\x02\x03"
        assert extrair_chunk_pcm16(None) == b""

    def test_fluxo_web_pwa_dois_toques_pcm16_streaming_ate_preview(self, contexto_real: VoiceUserContext):
        import flet_audio_recorder as far
        from views import voz_view

        T.aplicar_paleta(True)
        page = _mock_page(width=390, height=844)
        page.web = True

        resultado_fake = VoiceParseResult(
            transcricao="Paguei 50 de gasolina no Pix Santander",
            dados_estruturados={
                "tipo": "Despesa",
                "descricao": "Gasolina",
                "valor": 50.0,
                "data": "2026-04-15",
                "forma_movimentacao": "Pix",
                "total_parcelas": 1,
                "_labels": {
                    "conta_nome": "Santander",
                    "categoria_nome": "Transporte",
                    "pote_nome": "Dia a Dia",
                    "pote_posicao": 2,
                },
            },
            campos_faltantes=[],
            avisos=[],
            completo=True,
        )
        from services.voice_ai import VoiceBatchParseResult

        lote_fake = VoiceBatchParseResult(
            transcricao="Paguei 50 de gasolina no Pix Santander",
            itens=[resultado_fake],
            avisos=[],
            provedor="gemini",
            latencia_ms=320,
        )
        svc_mock = mock.MagicMock()
        svc_mock.processar_audio_lote.return_value = lote_fake

        view = voz_view.construir_view_voz(page)

        # 1. AudioRecorder já registrado antecipadamente em page.services com PCM16BITS e on_stream
        recorders = [s for s in page.services if isinstance(s, far.AudioRecorder)]
        assert len(recorders) == 1
        rec = recorders[0]
        assert rec.configuration.encoder == far.AudioEncoder.PCM16BITS
        assert callable(rec.on_stream)

        async def _cenario():
            with mock.patch.object(rec, "has_permission", new=mock.AsyncMock(return_value=True)) as m_perm, \
                 mock.patch.object(rec, "start_recording", new=mock.AsyncMock(return_value=True)) as m_start, \
                 mock.patch.object(rec, "stop_recording", new=mock.AsyncMock(return_value=None)) as m_stop, \
                 mock.patch.object(voz_view, "carregar_contexto_leve_voz", return_value=contexto_real), \
                 mock.patch.object(voz_view, "obter_voice_service", return_value=svc_mock), \
                 mock.patch("services.supabase_client.usuario_atual", return_value=SimpleNamespace(id="user-voz-test")):
                # 1º toque: inicia gravação via streaming (sem output_path)
                btn_mic = self._encontrar_por_tooltip(view, "Toque para iniciar gravação")
                assert btn_mic is not None
                await btn_mic.on_click(None)

                m_perm.assert_awaited_once()
                m_start.assert_awaited_once_with()

                # Simula chunks PCM16 audíveis (~0.3s a 16kHz mono) chegando via WebSocket
                chunk_voz = (b"\x00\x20\x00\xe0" * 1200)  # 4800 bytes (~0.15s cada)
                rec.on_stream(SimpleNamespace(chunk=chunk_voz))
                rec.on_stream(SimpleNamespace(chunk=chunk_voz))

                # Verifica que o visualizador reagiu à voz em tempo real
                textos_gravando = " ".join(self._coletar_textos(view))
                assert "Ouvindo sua voz..." in textos_gravando

                # 2º toque: encerra gravação, empacota WAV em RAM e processa via Gemini
                btn_stop = self._encontrar_por_tooltip(view, "Toque novamente para finalizar")
                assert btn_stop is not None
                await btn_stop.on_click(None)
                m_stop.assert_awaited_once()

        asyncio.run(_cenario())

        # Verifica que Gemini recebeu WAV válido gerado em RAM e a prévia foi renderizada
        svc_mock.processar_audio_lote.assert_called_once()
        wav_enviado, mime_enviado, _ = svc_mock.processar_audio_lote.call_args.args
        assert wav_enviado[:4] == b"RIFF"
        assert b"WAVE" in wav_enviado[:16]
        assert mime_enviado == "audio/wav"

        textos = " ".join(self._coletar_textos(view))
        assert "Paguei 50 de gasolina no Pix Santander" in textos
        assert "gravador de microfone ao vivo não está disponível" not in textos.lower()

    def test_web_permissao_negada_exibe_orientacao_especifica(self):
        import flet_audio_recorder as far
        from views import voz_view

        T.aplicar_paleta(False)
        page = _mock_page(width=390, height=844)
        page.web = True
        view = voz_view.construir_view_voz(page)
        rec = [s for s in page.services if isinstance(s, far.AudioRecorder)][0]

        async def _cenario():
            with mock.patch.object(rec, "has_permission", new=mock.AsyncMock(return_value=False)):
                btn_mic = self._encontrar_por_tooltip(view, "Toque para iniciar gravação")
                assert btn_mic is not None
                await btn_mic.on_click(None)

        asyncio.run(_cenario())
        textos = " ".join(self._coletar_textos(view)).lower()
        assert "permissão de microfone bloqueada" in textos
        assert "cadeado" in textos
        assert "não está disponível neste ambiente" not in textos

    def test_desktop_preserva_gravacao_wav_em_arquivo_temporario(self):
        import flet_audio_recorder as far
        from views import voz_view

        T.aplicar_paleta(True)
        page = _mock_page(width=1280, height=800)
        page.web = False
        view = voz_view.construir_view_voz(page)
        recorders = [s for s in page.services if isinstance(s, far.AudioRecorder)]
        assert len(recorders) == 1
        rec = recorders[0]
        assert rec.configuration.encoder == far.AudioEncoder.WAV
        assert rec.on_stream is None

    def test_calcular_nivel_e_validacao_silencio_pcm16(self):
        from services.voice_ai.audio_capture import calcular_nivel_pcm16

        silencio = b"\x00\x00" * 4000  # 0.25s de silêncio puro
        assert calcular_nivel_pcm16(silencio) == 0.0
        with pytest.raises(VoiceAIError) as exc_sil:
            pcm16_para_wav_bytes([silencio], sample_rate=16000, channels=1, validar_silencio=True)
        assert exc_sil.value.codigo == "audio_silencioso"

        curto = b"\x00\x20" * 200  # < 0.20s
        with pytest.raises(VoiceAIError) as exc_curto:
            pcm16_para_wav_bytes([curto], sample_rate=16000, channels=1, validar_silencio=True)
        assert exc_curto.value.codigo == "audio_vazio"

        voz_audivel = b"\x00\x20\x00\xe0" * 2000  # 0.25s audível
        assert calcular_nivel_pcm16(voz_audivel) > 0.2
        wav = pcm16_para_wav_bytes([voz_audivel], sample_rate=16000, channels=1, validar_silencio=True)
        assert wav[:4] == b"RIFF"

    def test_gemini_fallback_automatico_em_404_e_sanitizacao_erro(self, contexto_real: VoiceUserContext, capsys):
        prov = GeminiVoiceProvider(api_key="AIzaSyFakeSecretKey1234567890", model="modelo-inexistente-xyz")
        fake_client = mock.MagicMock()
        # 1ª chamada (modelo custom) falha com 404; 2ª chamada (fallback gemini-2.5-flash) sucede!
        fake_client.models.generate_content.side_effect = [
            RuntimeError("404 NOT_FOUND: models/modelo-inexistente-xyz is not found"),
            SimpleNamespace(
                text='{"inaudivel": false, "transcricao": "Almoço 40 reais", "tipo": "Despesa", "descricao": "Almoço", "valor": 40.0}'
            ),
        ]
        with mock.patch("google.genai.Client", return_value=fake_client):
            dados = prov.extrair_texto("Almoço 40 reais", contexto_real)
        assert dados["descricao"] == "Almoço"
        assert fake_client.models.generate_content.call_count == 2

        # Erro genérico sanitiza chave de API no log e exibe mensagem genérica amigável na UI
        fake_client_err = mock.MagicMock()
        fake_client_err.models.generate_content.side_effect = RuntimeError(
            "Falha inesperada com AIzaSyFakeSecretKey1234567890 no payload"
        )
        with mock.patch("google.genai.Client", return_value=fake_client_err):
            with pytest.raises(VoiceAIError) as exc_info:
                prov.extrair_texto("Almoço 40 reais", contexto_real)
        assert exc_info.value.codigo == "erro_api"
        assert "AIzaSyFakeSecretKey" not in str(exc_info.value)
        assert "Não foi possível processar seu comando agora" in str(exc_info.value)
        stdout_log = capsys.readouterr().out
        assert "AIzaSyFakeSecretKey" not in stdout_log
        assert "[GEMINI_KEY_OCULTA]" in stdout_log

    def test_normalizacao_mime_mobile_e_nao_mascarar_erros(self):
        from services.voice_ai.gemini_provider import (
            _eh_erro_modelo_indisponivel,
            _normalizar_mime_audio,
        )

        assert _normalizar_mime_audio("audio/webm;codecs=opus") == "audio/webm"
        assert _normalizar_mime_audio("AUDIO/OGG; codecs=opus") == "audio/ogg"
        assert _normalizar_mime_audio("") == "audio/wav"

        # 400 / 403 nunca devem ser confundidos com 404 mesmo que contenham "not found"
        assert not _eh_erro_modelo_indisponivel(RuntimeError("400 INVALID_ARGUMENT: resource not found"))
        assert not _eh_erro_modelo_indisponivel(RuntimeError("403 PERMISSION_DENIED: key not found"))
        assert _eh_erro_modelo_indisponivel(RuntimeError("404 NOT_FOUND: models/gemini-2.0-flash is not found"))

    def test_descoberta_dinamica_modelos_flash_apos_404(self, contexto_real: VoiceUserContext):
        prov = GeminiVoiceProvider(api_key="AIzaSyFakeSecretKey1234567890", model="gemini-2.0-flash")
        fake_client = mock.MagicMock()

        # Todos os modelos estáticos falham com 404; depois descobre gemini-3.8-flash via list()
        erro_404 = RuntimeError("404 NOT_FOUND: model is not found")
        ok_resp = SimpleNamespace(
            text='{"inaudivel": false, "transcricao": "Café 12 reais", "tipo": "Despesa", "descricao": "Café", "valor": 12.0}'
        )
        fake_client.models.generate_content.side_effect = [
            erro_404,  # gemini-2.0-flash
            erro_404,  # gemini-2.5-flash
            erro_404,  # gemini-2.5-flash-lite
            erro_404,  # gemini-flash-latest
            ok_resp,   # gemini-3.8-flash (descoberto via list)
        ]
        fake_client.models.list.return_value = [
            SimpleNamespace(name="models/gemini-2.5-flash-image", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/gemini-3.8-flash", supported_actions=["generateContent"]),
        ]

        with mock.patch("google.genai.Client", return_value=fake_client):
            dados = prov.transcrever_e_extrair_audio(b"WEBM_BYTES", "audio/webm;codecs=opus", contexto_real)

        assert dados["descricao"] == "Café"
        assert fake_client.models.list.call_count == 1
        ultima_chamada = fake_client.models.generate_content.call_args_list[-1]
        assert ultima_chamada.kwargs["model"] == "gemini-3.8-flash"


# =============================================================================
# 9. CARD #4 — /VOZ V2 (THINKING_BUDGET=0, GROQ, LOTE, MEMÓRIA, SUBCATEGORIA, TRABALHO)
# =============================================================================

UID_PERFIL_MOTO = "88888888-8888-4888-8888-888888888881"
UID_FONTE_IFOOD = "99999999-9999-4999-8999-999999999991"
UID_FONTE_UBER = "99999999-9999-4999-8999-999999999992"
UID_CAT_SAUDE = "33333333-3333-4333-8333-333333333339"
UID_SUB_FARMACIA = "44444444-4444-4444-8444-444444444449"
UID_CAT_ALIM = UID_CAT_ALIMENTACAO
UID_CAT_TRANSP = UID_CAT_TRANSPORTE
UID_CONTA_INTER = UID_CONTA_NUBANK


@pytest.fixture
def contexto_v2(contexto_real: VoiceUserContext) -> VoiceUserContext:
    """Contexto completo V2 com Perfis de Trabalho, Fontes/Apps, Saúde e Memória Recente."""
    cats = list(contexto_real.categorias) + [
        {"id": UID_CAT_SAUDE, "nome": "Saúde", "tipo": "Despesa", "pote_id": UID_POTE_2},
    ]
    subs = list(contexto_real.subcategorias) + [
        {"id": UID_SUB_FARMACIA, "nome": "Farmácia", "categoria_id": UID_CAT_SAUDE},
    ]
    return VoiceUserContext(
        contas=list(contexto_real.contas),
        cartoes=list(contexto_real.cartoes),
        categorias=cats,
        subcategorias=subs,
        potes=list(contexto_real.potes),
        caixinhas=list(contexto_real.caixinhas),
        membros=list(contexto_real.membros),
        perfis_trabalho=[
            {
                "id": UID_PERFIL_MOTO,
                "nome": "Entregas Moto",
                "tipo": "veiculo_app",
                "cor": "#0284C7",
                "membro_id": contexto_real.membros[0]["id"],
                "categoria_ancora_id": UID_CAT_TRANSP,
                "subcategoria_ancora_id": None,
                "conta_padrao_id": UID_CONTA_SANTANDER,
                "ativo": True,
            }
        ],
        fontes_trabalho=[
            {
                "id": UID_FONTE_IFOOD,
                "perfil_trabalho_id": UID_PERFIL_MOTO,
                "nome": "iFood",
                "cor": "#EA1D2C",
                "prazo_repasse_dias": 7,
                "conta_padrao_id": UID_CONTA_INTER,
                "ativo": True,
            },
            {
                "id": UID_FONTE_UBER,
                "perfil_trabalho_id": UID_PERFIL_MOTO,
                "nome": "Uber",
                "cor": "#111827",
                "prazo_repasse_dias": 0,
                "conta_padrao_id": UID_CONTA_SANTANDER,
                "ativo": True,
            },
        ],
        historico_recente=[
            {
                "descricao": "Padaria do Zé",
                "tipo": "Despesa",
                "forma_movimentacao": "Pix",
                "categoria_id": UID_CAT_ALIM,
                "subcategoria_id": None,
                "conta_id": UID_CONTA_SANTANDER,
                "pote_id": UID_POTE_2,
            }
        ],
        data_referencia="2026-04-15",
    )


class TestVozV2Card4:
    def test_gemini_configura_thinking_budget_zero_e_decodifica_aliases(self, contexto_v2: VoiceUserContext):
        from services.voice_ai.gemini_provider import _compactar_contexto_com_aliases

        resumo, alias_map = _compactar_contexto_com_aliases(contexto_v2)
        assert "perfis_trabalho" in resumo
        assert "fontes_trabalho" in resumo
        assert "memoria_recente" in resumo
        assert any(v == UID_CONTA_SANTANDER for v in alias_map.values())
        assert any(v == UID_FONTE_IFOOD for v in alias_map.values())

        # Descobre aliases gerados para testar decodificação na resposta
        al_conta = next(k for k, v in alias_map.items() if v == UID_CONTA_SANTANDER)
        al_cat = next(k for k, v in alias_map.items() if v == UID_CAT_ALIM)
        al_pote = next(k for k, v in alias_map.items() if v == UID_POTE_2)

        prov = GeminiVoiceProvider(api_key="AIzaSyFakeKeyV2", model="gemini-2.5-flash")
        fake_client = mock.MagicMock()
        fake_client.models.generate_content.return_value = SimpleNamespace(
            text=(
                '{"inaudivel": false, "transcricao": "Almoço 35 no Santander", "avisos": [], '
                f'"lancamentos": [{{"tipo": "Despesa", "descricao": "Almoço", "valor": 35.0, '
                f'"forma_movimentacao": "Pix", "conta_id": "{al_conta}", "categoria_id": "{al_cat}", '
                f'"pote_id": "{al_pote}"}}]}}'
            )
        )

        with mock.patch("google.genai.Client", return_value=fake_client) as m_cls:
            dados1 = prov.extrair_texto("Almoço 35 no Santander", contexto_v2)
            dados2 = prov.extrair_texto("Almoço 35 no Santander", contexto_v2)

        # Reuso de client cacheado na mesma instância
        assert m_cls.call_count == 1
        assert dados1["lancamentos"][0]["conta_id"] == UID_CONTA_SANTANDER
        assert dados1["lancamentos"][0]["categoria_id"] == UID_CAT_ALIM
        assert dados1["lancamentos"][0]["pote_id"] == UID_POTE_2
        assert dados2["lancamentos"][0]["conta_id"] == UID_CONTA_SANTANDER

        # Verifica thinking_budget == 0 na configuração enviada ao Gemini 2.5 Flash
        cfg_enviada = fake_client.models.generate_content.call_args_list[0].kwargs["config"]
        tc = getattr(cfg_enviada, "thinking_config", None)
        assert tc is not None
        assert getattr(tc, "thinking_budget", None) == 0

    def test_groq_provider_mock_e_selecao_por_env_var(self, contexto_v2: VoiceUserContext, monkeypatch):
        from services.voice_ai import GroqVoiceProvider, obter_voice_service

        monkeypatch.setenv("VOICE_AI_PROVIDER", "groq")
        monkeypatch.setenv("GROQ_API_KEY", "gsk_fake_test_key_123456")

        svc = obter_voice_service()
        assert isinstance(svc.provider, GroqVoiceProvider)
        assert svc.provider.nome == "groq"

        # Mock das 2 chamadas HTTP do Groq (Whisper STT + Chat Completions JSON)
        resp_stt = mock.MagicMock(status_code=200)
        resp_stt.json.return_value = {"text": "Gastei 25 na padaria no Santander"}

        resp_llm = mock.MagicMock(status_code=200)
        resp_llm.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": (
                            '{"inaudivel": false, "transcricao": "Gastei 25 na padaria no Santander", '
                            '"avisos": [], "lancamentos": ['
                            f'{{"tipo": "Despesa", "descricao": "Padaria do Zé", "valor": 25.0, '
                            f'"forma_movimentacao": "Pix", "conta_id": "{UID_CONTA_SANTANDER}", '
                            f'"pote_id": "{UID_POTE_2}"}}'
                            "]}"
                        )
                    }
                }
            ]
        }

        fake_http = mock.MagicMock()
        fake_http.post.side_effect = [resp_stt, resp_llm]

        with mock.patch("httpx.Client", return_value=fake_http), mock.patch(
            "services.supabase_client.usuario_atual",
            return_value=SimpleNamespace(id="user-groq-test", email="groq@exemplo.com"),
        ):
            lote = svc.processar_audio_lote(b"RIFF_WAV_FAKE", "audio/wav", contexto_v2)

        assert lote.provedor == "groq"
        assert len(lote.itens) == 1
        assert lote.itens[0].completo is True
        # Categoria inferida pela memória recente ("Padaria do Zé" -> Alimentação)
        assert lote.itens[0].dados_estruturados["categoria_id"] == UID_CAT_ALIM
        assert fake_http.post.call_count == 2
        assert "/audio/transcriptions" in fake_http.post.call_args_list[0].args[0]
        assert "/chat/completions" in fake_http.post.call_args_list[1].args[0]

    def test_lote_multiplos_lancamentos_3_itens(self, contexto_v2: VoiceUserContext):
        from services.voice_ai import VoiceBatchParseResult, validar_e_normalizar_lote

        raw_lote = {
            "transcricao": "Fiz 180 no iFood, gastei 45 de gasolina na moto no Pix Santander e comprei 200 de mercado no Itaú crédito",
            "avisos": [],
            "lancamentos": [
                {
                    "tipo": "Receita",
                    "descricao": "Entregas iFood",
                    "valor": 180.0,
                    "fonte_trabalho_id": UID_FONTE_IFOOD,
                    "perfil_trabalho_id": UID_PERFIL_MOTO,
                },
                {
                    "tipo": "Despesa",
                    "descricao": "Gasolina moto",
                    "valor": 45.0,
                    "forma_movimentacao": "Pix",
                    "conta_id": UID_CONTA_SANTANDER,
                    "categoria_id": UID_CAT_TRANSP,
                    "pote_id": UID_POTE_2,
                },
                {
                    "tipo": "Despesa",
                    "descricao": "Mercado",
                    "valor": 200.0,
                    "forma_movimentacao": "Crédito",
                    "cartao_id": UID_CARTAO_ITAU,
                    "categoria_id": UID_CAT_ALIM,
                    "subcategoria_id": UID_SUB_MERCADO,
                    "pote_id": UID_POTE_2,
                    "total_parcelas": 2,
                },
            ],
        }

        lote = validar_e_normalizar_lote(raw_lote, contexto_v2, provedor="gemini", latencia_ms=420)
        assert isinstance(lote, VoiceBatchParseResult)
        assert len(lote.itens) == 3
        assert lote.latencia_ms == 420
        assert all(it.completo for it in lote.itens)

        # Item 1: Receita iFood (Card #3) -> herda conta padrão Inter, âncora Transporte e repasse +7d
        d1 = lote.itens[0].dados_estruturados
        assert d1["tipo"] == "Receita"
        assert d1["perfil_trabalho_id"] == UID_PERFIL_MOTO
        assert d1["fonte_trabalho_id"] == UID_FONTE_IFOOD
        assert d1["categoria_id"] == UID_CAT_TRANSP
        assert d1["conta_id"] == UID_CONTA_INTER
        assert d1["status"] == "Pendente"
        assert d1["data_trabalho"] == "2026-04-15"
        assert d1["data"] == "2026-04-22"

        # Item 2: Despesa operacional na âncora -> auto-vincula perfil_trabalho_id
        d2 = lote.itens[1].dados_estruturados
        assert d2["tipo"] == "Despesa"
        assert d2["perfil_trabalho_id"] == UID_PERFIL_MOTO
        assert d2["fonte_trabalho_id"] is None
        assert d2["data_trabalho"] == "2026-04-15"

        # Item 3: Parcelado cartão
        d3 = lote.itens[2].dados_estruturados
        assert d3["forma_movimentacao"] == "Crédito"
        assert d3["total_parcelas"] == 2
        assert d3["subcategoria_id"] == UID_SUB_MERCADO

    def test_regra_de_ouro_subcategoria_desconhecida_fica_em_branco(self, contexto_v2: VoiceUserContext):
        # "Drogaria" NÃO existe no catálogo (só existe "Farmácia"): jamais inventar ou casar fuzzy fraco
        res = validar_e_normalizar_rascunho(
            {
                "transcricao": "Gastei 60 na drogaria no Pix Santander",
                "tipo": "Despesa",
                "descricao": "Compra na drogaria",
                "valor": 60.0,
                "forma_movimentacao": "Pix",
                "conta_id": UID_CONTA_SANTANDER,
                "categoria_id": UID_CAT_SAUDE,
                "subcategoria_nome": "Drogaria",
                "pote_id": UID_POTE_2,
            },
            contexto_v2,
        )
        assert res.completo is True
        assert res.dados_estruturados["categoria_id"] == UID_CAT_SAUDE
        assert res.dados_estruturados["subcategoria_id"] is None
        assert res.dados_estruturados["_labels"]["subcategoria_nome"] is None

        # Quando existe claramente no catálogo ("Farmácia"), vincula corretamente
        res_ok = validar_e_normalizar_rascunho(
            {
                "transcricao": "Gastei 60 na farmácia no Pix Santander",
                "tipo": "Despesa",
                "descricao": "Farmácia",
                "valor": 60.0,
                "forma_movimentacao": "Pix",
                "conta_id": UID_CONTA_SANTANDER,
                "categoria_id": UID_CAT_SAUDE,
                "subcategoria_nome": "Farmácia",
                "pote_id": UID_POTE_2,
            },
            contexto_v2,
        )
        assert res_ok.dados_estruturados["subcategoria_id"] == UID_SUB_FARMACIA

    def test_salvar_lote_rascunhos_inbox_isolamento_contabil(self, contexto_v2: VoiceUserContext):
        inbox_service.invalidar_cache_inbox()
        itens = [
            validar_e_normalizar_rascunho(
                {
                    "transcricao": "Lote 2 itens",
                    "tipo": "Despesa",
                    "descricao": f"Item {i}",
                    "valor": 10.0 * i,
                    "forma_movimentacao": "Pix",
                    "conta_id": UID_CONTA_SANTANDER,
                    "categoria_id": UID_CAT_ALIM,
                    "pote_id": UID_POTE_2,
                },
                contexto_v2,
            )
            for i in (1, 2)
        ]

        tabelas_tocadas: list[str] = []
        payloads_inseridos: list[Any] = []

        def _fake_table(nome: str):
            tabelas_tocadas.append(nome)
            tbl = mock.MagicMock()

            def _insert(payload):
                payloads_inseridos.append(payload)
                ex = mock.MagicMock()
                ex.execute.return_value = SimpleNamespace(
                    data=[{"id": f"inbox-lote-{idx}", **p} for idx, p in enumerate(payload)]
                )
                return ex

            tbl.insert.side_effect = _insert
            return tbl

        mock_supa = mock.MagicMock()
        mock_supa.table.side_effect = _fake_table

        with mock.patch.object(inbox_service.db, "usuario_atual", return_value=SimpleNamespace(id=UID_USER)), \
             mock.patch.object(inbox_service.db, "supabase", mock_supa), \
             mock.patch.object(inbox_service.db, "criar_lancamento_recorrente") as m_lanc, \
             mock.patch.object(inbox_service.db, "recalcular_saldo_caixinha") as m_box, \
             mock.patch.object(inbox_service.db, "registrar_distribuicao_receita") as m_potes:
            salvos = inbox_service.salvar_lote_rascunhos_inbox(itens, origem="voz")

        assert len(salvos) == 2
        assert tabelas_tocadas == ["lancamentos_inbox"]
        assert isinstance(payloads_inseridos[0], list) and len(payloads_inseridos[0]) == 2
        assert all(p["status"] == "pendente" for p in payloads_inseridos[0])
        m_lanc.assert_not_called()
        m_box.assert_not_called()
        m_potes.assert_not_called()

    def test_aprovar_rascunhos_em_lote_e_campos_trabalho_card3(self, contexto_v2: VoiceUserContext):
        # Item 1: Receita iFood completa (Card #3)
        res_ifood = validar_e_normalizar_rascunho(
            {
                "transcricao": "Fiz 180 no iFood",
                "tipo": "Receita",
                "descricao": "iFood",
                "valor": 180.0,
                "fonte_trabalho_id": UID_FONTE_IFOOD,
                "perfil_trabalho_id": UID_PERFIL_MOTO,
            },
            contexto_v2,
        )
        item_ok = {
            "id": "inbox-ok-1",
            "transcricao": res_ifood.transcricao,
            "origem": "voz",
            "dados_estruturados": res_ifood.dados_estruturados,
            "campos_faltantes": [],
            "completo": True,
        }
        # Item 2: Incompleto (deve ser ignorado sem erro)
        item_incompleto = {
            "id": "inbox-inc-2",
            "transcricao": "Gastei 30",
            "origem": "voz",
            "dados_estruturados": {"tipo": "Despesa", "valor": 30.0},
            "campos_faltantes": ["Falta definir a categoria"],
            "completo": False,
        }

        with mock.patch.object(
            approval_svc.db,
            "criar_lancamento_recorrente",
            return_value={"sucesso": True, "id": "lanc-ifood-1"},
        ) as m_criar, mock.patch.object(
            approval_svc.db, "registrar_memoria_evolutiva_lancamento"
        ), mock.patch.object(
            approval_svc.potes_svc, "carregar_potes", return_value=contexto_v2.potes
        ), mock.patch.object(
            approval_svc.db, "registrar_distribuicao_receita"
        ), mock.patch.object(
            approval_svc.db, "invalidar_cache"
        ), mock.patch.object(
            approval_svc, "marcar_inbox_aprovado", return_value=True
        ) as m_marcar:
            resumo = approval_svc.aprovar_rascunhos_em_lote([item_ok, item_incompleto], contexto=contexto_v2)

        assert resumo["aprovados"] == 1
        assert resumo["ignorados_incompletos"] == 1
        assert resumo["falhas"] == []
        m_criar.assert_called_once()
        dados_db = m_criar.call_args.kwargs["dados"]
        assert dados_db["perfil_trabalho_id"] == UID_PERFIL_MOTO
        assert dados_db["fonte_trabalho_id"] == UID_FONTE_IFOOD
        assert dados_db["data_trabalho"] == "2026-04-15"
        assert dados_db["data"] == "2026-04-22"
        m_marcar.assert_called_once_with("inbox-ok-1", "lanc-ifood-1")


# =============================================================================
# 10. CARD #4 — PWA 1-TOQUE (/voz) & SMOKE UI MULTI-LANÇAMENTO DARK/LIGHT
# =============================================================================

class TestPwa1ToqueEUIMultiLancamento:
    def test_manifest_principal_possui_shortcut_voz(self):
        import json
        manifest_path = Path(__file__).resolve().parents[1] / "assets" / "manifest.json"
        assert manifest_path.exists()
        dados = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert dados.get("display") == "standalone"
        shortcuts = dados.get("shortcuts")
        assert isinstance(shortcuts, list) and len(shortcuts) >= 1
        urls = [s.get("url") for s in shortcuts if isinstance(s, dict)]
        assert "/voz" in urls

    def test_manifest_voz_standalone_1_toque(self):
        import json
        manifest_voz_path = Path(__file__).resolve().parents[1] / "assets" / "manifest-voz.json"
        assert manifest_voz_path.exists()
        dados = json.loads(manifest_voz_path.read_text(encoding="utf-8"))
        assert dados.get("name") == "DemBase Voz"
        assert dados.get("start_url") == "/voz"
        assert dados.get("display") == "standalone"
        assert isinstance(dados.get("icons"), list) and len(dados["icons"]) >= 2

    def test_build_pwa_pos_processamento_gera_atalho_voz_android_ios(self, tmp_path):
        import json
        import build_pwa

        dist_dir = tmp_path / "dist"
        dist_dir.mkdir()
        # Simula index.html gerado pelo flet publish com manifest genérico
        (dist_dir / "index.html").write_text(
            '<!DOCTYPE html><html><head>'
            '<title>DemBase Finanças</title>'
            '<link rel="manifest" href="manifest.json">'
            '<meta name="apple-mobile-web-app-title" content="DemBase Finanças">'
            '</head><body></body></html>',
            encoding="utf-8",
        )
        # Simula manifest genérico sobrescrito pelo flet publish
        (dist_dir / "manifest.json").write_text('{"name": "generico"}', encoding="utf-8")

        assets_dir = Path(__file__).resolve().parents[1] / "assets"
        saida = build_pwa.aplicar_pos_processamento_pwa(str(dist_dir), str(assets_dir))

        assert Path(saida["manifest"]).exists()
        assert Path(saida["manifest_voz"]).exists()
        assert Path(saida["voz_index"]).exists()
        assert (dist_dir / "200.html").exists()
        assert (dist_dir / "404.html").exists()

        # manifest.json oficial com shortcuts /voz foi preservado
        m_main = json.loads((dist_dir / "manifest.json").read_text(encoding="utf-8"))
        assert any(s.get("url") == "/voz" for s in m_main.get("shortcuts", []))

        # dist/voz/index.html aponta para /manifest-voz.json e título iOS DemBase Voz
        html_voz = (dist_dir / "voz" / "index.html").read_text(encoding="utf-8")
        assert 'href="/manifest-voz.json"' in html_voz
        assert 'content="DemBase Voz"' in html_voz
        assert "<title>DemBase Voz</title>" in html_voz

    @pytest.mark.parametrize("dark_mode", [True, False])
    def test_cards_preview_multi_lancamento_dark_e_light(
        self,
        contexto_v2: VoiceUserContext,
        dark_mode: bool,
    ):
        import core.theme as T
        from views.voz_view import (
            _obter_perfis_trabalho_do_contexto,
            _rotulo_botao_enviar_lote,
            montar_card_preview_item,
        )

        T.aplicar_paleta(dark_mode)

        # Valida correção do bug: lê perfis_trabalho diretamente da dataclass VoiceUserContext
        pts = _obter_perfis_trabalho_do_contexto(contexto_v2)
        assert len(pts) == 1 and pts[0]["id"] == UID_PERFIL_MOTO

        # Rótulos singular/plural do botão 1-clique
        assert _rotulo_botao_enviar_lote(1) == "✓ Enviar 1 lançamento para o Sininho"
        assert _rotulo_botao_enviar_lote(3) == "✓ Enviar 3 lançamentos para o Sininho"
        assert _rotulo_botao_enviar_lote(2, salvando=True) == "Enviando..."

        # Renderiza cards compactos de um lote com Receita Trabalho (Card #3) + Despesa sem subcategoria
        item_trabalho = validar_e_normalizar_rascunho(
            {
                "transcricao": "Fiz 180 no iFood e 60 na drogaria",
                "tipo": "Receita",
                "descricao": "Entregas iFood",
                "valor": 180.0,
                "fonte_trabalho_id": UID_FONTE_IFOOD,
                "perfil_trabalho_id": UID_PERFIL_MOTO,
            },
            contexto_v2,
        )
        item_drogaria = validar_e_normalizar_rascunho(
            {
                "transcricao": "Fiz 180 no iFood e 60 na drogaria",
                "tipo": "Despesa",
                "descricao": "Compra na drogaria",
                "valor": 60.0,
                "forma_movimentacao": "Pix",
                "conta_id": UID_CONTA_SANTANDER,
                "categoria_id": UID_CAT_SAUDE,
                "subcategoria_nome": "Drogaria",
                "pote_id": UID_POTE_2,
            },
            contexto_v2,
        )

        card_1 = montar_card_preview_item(0, item_trabalho, contexto=contexto_v2, on_editar=lambda _: None, on_excluir=lambda _: None)
        card_2 = montar_card_preview_item(1, item_drogaria, contexto=contexto_v2, on_editar=lambda _: None, on_excluir=lambda _: None)
        assert card_1 is not None
        assert card_2 is not None
