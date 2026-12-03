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
        svc_mock = mock.MagicMock()
        svc_mock.processar_audio.return_value = resultado_fake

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
                 mock.patch.object(voz_view, "obter_voice_service", return_value=svc_mock):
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
        svc_mock.processar_audio.assert_called_once()
        wav_enviado, mime_enviado, _ = svc_mock.processar_audio.call_args.args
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

    def test_gemini_fallback_automatico_em_404_e_sanitizacao_erro(self, contexto_real: VoiceUserContext):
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

        # Erro genérico sanitiza chave de API e não vaza segredo
        fake_client_err = mock.MagicMock()
        fake_client_err.models.generate_content.side_effect = RuntimeError(
            "Falha inesperada com AIzaSyFakeSecretKey1234567890 no payload"
        )
        with mock.patch("google.genai.Client", return_value=fake_client_err):
            with pytest.raises(VoiceAIError) as exc_info:
                prov.extrair_texto("Almoço 40 reais", contexto_real)
        assert exc_info.value.codigo == "erro_api"
        assert "AIzaSyFakeSecretKey" not in str(exc_info.value)
        assert "[CHAVE_OCULTA]" in str(exc_info.value)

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
