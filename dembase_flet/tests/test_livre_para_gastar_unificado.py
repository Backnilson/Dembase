"""
=============================================================================
Suíte de Regressão & Domínio — "Livre para gastar" Unificado (PC == Mobile).

Cobre:
1. Domínio puro `core/livre_gastar.py` (`calcular_livre_para_gastar`):
   - Receita pendente futura NUNCA infla `livre_real_hoje` acima de `saldo_contas_real`.
   - Cenário real 15/12 (saldo 386,86, fatura 19/12=110,16, receita pendente 20/12=692,00 -> <= 276,70).
   - Trava pelo planejamento mensal (gargalo futuro derrubando `livre_projetado_mes` para 120,00).
   - Trava por `min_fluxo_real` em despesa futura após a próxima receita.
   - Compromissos vencidos/atrasados e exclusão de receitas pendentes atrasadas.
   - Anti-duplo-desconto de DemBox Fatura (Migration 053: cobertura total e parcial).
   - Preservação de valores negativos reais sem floor artificial (`-R$ X,XX`) + estado zero.
   - Não duplicação de compras individuais de cartão nem consumo neutro de caixinha.
   - Competências: mês atual (`Com pendentes:`), mês passado (`Mês fechado:`), mês futuro (`Projeção Jan/27:`).
2. Pipeline `services/dashboard_service.py`:
   - Paridade absoluta PC (`include_mobile_extras=False`) == Mobile (`include_mobile_extras=True`),
     mesmo com `plano_ondas` retornando `todas_futuras_cobertas=True` no Mobile.
   - Contrato completo em `DashboardSnapshot`, `to_desktop_state()` e `to_mobile_state()`.
   - Preferências de sessão (`potes_liberados`, `pct_investimento`, `travar_teto_seguro`)
     idênticas PC == Mobile e isoladas por usuário/sessão (`regras_dembase.md`).
=============================================================================
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from core import storage
from core.livre_gastar import (
    calcular_livre_para_gastar,
    classificar_competencia,
    formatar_moeda_livre,
)
from services import dashboard_service as ds
from services import ondas_service
from services import supabase_client as db


class _FakeSession:
    def __init__(self) -> None:
        self._data: dict = {}

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self._data[key] = value

    def remove(self, key):
        self._data.pop(key, None)


class _FakePage:
    def __init__(self, *, width: int = 1280) -> None:
        self.web = True
        self.width = width
        self.height = 800
        self.session = _FakeSession()


def _dados_sobra_base(
    *,
    receitas: float = 4057.08,
    despesas: float = 2794.81,
    valor_livre_culpa: float = 609.13,
    valor_livre_projetado: float = 877.67,
    menor_saldo_futuro: float = 609.13,
    valor_aguardando_blindagem: float = 268.54,
    travar_pelo_teto_seguro: bool = True,
    origem_trava: str = "pior_dia",
    data_gargalo: str | None = "2026-12-19",
    em_deficit: bool = False,
    deficit: float = 0.0,
    eh_mes_fechado: bool = False,
) -> dict:
    return {
        "receitas": receitas,
        "despesas": despesas,
        "em_deficit": em_deficit,
        "deficit": deficit,
        "valor_livre_culpa": valor_livre_culpa,
        "valor_livre_projetado": valor_livre_projetado,
        "teto_investimento": 384.60,
        "gasto_livre_culpa": 120.00,
        "menor_saldo_futuro": menor_saldo_futuro,
        "teto_seguro_gasto": valor_livre_culpa,
        "sobra_falsa_travada": valor_aguardando_blindagem,
        "valor_aguardando_blindagem": valor_aguardando_blindagem,
        "tem_armadilha_fluxo": valor_aguardando_blindagem > 0.005,
        "travar_pelo_teto_seguro": travar_pelo_teto_seguro,
        "origem_trava": origem_trava,
        "data_gargalo": data_gargalo,
        "eh_mes_fechado": eh_mes_fechado,
        "potes_atualizados": [
            {"posicao": 1, "nome": "Contas Fixas", "previsto": 1200.0, "gasto": 1200.0},
            {"posicao": 2, "nome": "Dia a Dia", "previsto": 750.0, "gasto": 680.0},
            {"posicao": 3, "nome": "Metas", "previsto": 200.0, "gasto": 200.0},
            {"posicao": 4, "nome": "Prazeres", "previsto": 997.67, "gasto": 120.0},
            {"posicao": 5, "nome": "Evolução", "previsto": 150.0, "gasto": 150.0},
            {"posicao": 6, "nome": "Liberdade", "previsto": 384.60, "gasto": 200.0},
        ],
    }


# =============================================================================
# 1. DOMÍNIO PURO — core/livre_gastar.py
# =============================================================================

def test_cenario_real_15_12_fatura_antes_da_proxima_receita():
    """
    Garantia (b): hoje=15/12, saldo=386,86, fatura 19/12=110,16 e receita pendente
    20/12=692,00 -> `livre_real_hoje <= 276,70` (exatamente 276,70 quando projeção é 609,13).
    """
    res = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=386.86,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=609.13),
        overview={"receitas": 4057.08, "receitas_pagas": 3365.08, "despesas": 2794.81, "saldo_contas": 386.86},
        transacoes_periodo=[
            {
                "id": "rec-fut",
                "tipo": "Receita",
                "valor": 692.00,
                "data": "2026-12-20",
                "status": "Pendente",
                "descricao": "Repasse Trabalho",
            },
        ],
        faturas_abertas=[
            {
                "tipo": "fatura",
                "fatura_id": "fat-mp",
                "cartao_id": "card-mp",
                "titulo": "Cartão Mercado Pago",
                "data_vencimento": "2026-12-19",
                "valor": 110.16,
            }
        ],
    )

    assert res.competencia_tipo == "atual"
    assert res.competencia_label == "Dezembro 2026"
    assert res.competencia_abrev == "Dez/26"
    assert res.subtitulo_prefixo == "Com pendentes:"
    assert res.livre_projetado_mes == pytest.approx(609.13)
    assert res.livre_real_hoje == pytest.approx(276.70)
    assert res.protegido_texto == "Com pendentes: R$ 609,13 ›"

    s1 = res.secao_real_hoje
    assert s1["saldo_contas_real"] == pytest.approx(386.86)
    assert s1["faturas_descobertas_ate_prox_receita"] == pytest.approx(110.16)
    assert s1["compromissos_ate_prox_receita"] == pytest.approx(110.16)
    assert s1["caixa_apos_compromissos"] == pytest.approx(276.70)
    assert s1["proxima_receita_data"] == "2026-12-20"
    assert s1["proxima_receita_valor"] == pytest.approx(692.00)
    assert s1["min_fluxo_real"] == pytest.approx(276.70)
    assert s1["data_pior_dia_real"] == "2026-12-19"
    assert s1["fator_limitante"] == "compromissos_ate_prox_receita"


def test_receita_pendente_futura_nunca_infla_livre_real_acima_saldo():
    """Garantia (a): adicionar receita pendente futura NUNCA faz `livre_real_hoje > saldo_contas_real`."""
    res_sem_pend = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=386.86,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=900.00, valor_livre_projetado=900.00, valor_aguardando_blindagem=0.0),
        transacoes_periodo=[],
        faturas_abertas=[],
    )
    res_com_pend_gigante = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=386.86,
        dados_sobra=_dados_sobra_base(
            receitas=14057.08,
            valor_livre_culpa=5500.00,
            valor_livre_projetado=5500.00,
            valor_aguardando_blindagem=0.0,
        ),
        transacoes_periodo=[
            {
                "id": "rec-big",
                "tipo": "Receita",
                "valor": 10000.00,
                "data": "2026-12-20",
                "status": "Pendente",
                "descricao": "Bônus Pendente",
            },
        ],
        faturas_abertas=[],
    )

    assert res_sem_pend.livre_real_hoje == pytest.approx(386.86)
    assert res_com_pend_gigante.livre_real_hoje == pytest.approx(386.86)
    assert res_com_pend_gigante.livre_real_hoje <= 386.86
    assert res_com_pend_gigante.livre_projetado_mes == pytest.approx(5500.00)


def test_gargalo_futuro_derruba_planejamento_mensal_e_trava_livre_real():
    """Garantia (c): se gargalo futuro derruba `livre_projetado_mes` para 120,00, `livre_real_hoje` trava em 120,00."""
    res = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=386.86,
        dados_sobra=_dados_sobra_base(
            valor_livre_culpa=120.00,
            valor_livre_projetado=877.67,
            menor_saldo_futuro=120.00,
            valor_aguardando_blindagem=757.67,
        ),
        transacoes_periodo=[
            {"id": "r1", "tipo": "Receita", "valor": 692.00, "data": "2026-12-20", "status": "Pendente"},
        ],
        faturas_abertas=[
            {"fatura_id": "f1", "cartao_id": "c1", "titulo": "MP", "data_vencimento": "2026-12-19", "valor": 110.16}
        ],
    )

    assert res.secao_real_hoje["teto_caixa_hoje"] == pytest.approx(276.70)
    assert res.livre_projetado_mes == pytest.approx(120.00)
    assert res.livre_real_hoje == pytest.approx(120.00)
    assert res.secao_real_hoje["fator_limitante"] == "teto_planejamento_mensal"


def test_min_fluxo_real_captura_vale_apos_proxima_receita():
    """Despesa grande após a próxima receita gera `min_fluxo_real` menor que `caixa_apos_compromissos`."""
    res = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=500.00,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=600.00, valor_livre_projetado=600.00, valor_aguardando_blindagem=0.0),
        transacoes_periodo=[
            {"id": "r1", "tipo": "Receita", "valor": 200.00, "data": "2026-12-20", "status": "Pendente", "descricao": "Freela"},
            {"id": "d1", "tipo": "Despesa", "valor": 600.00, "data": "2026-12-25", "status": "Pendente", "descricao": "Aluguel"},
        ],
        faturas_abertas=[],
    )

    s1 = res.secao_real_hoje
    assert s1["compromissos_ate_prox_receita"] == pytest.approx(0.0)
    assert s1["caixa_apos_compromissos"] == pytest.approx(500.00)
    assert s1["min_fluxo_real"] == pytest.approx(100.00)
    assert s1["data_pior_dia_real"] == "2026-12-25"
    assert res.livre_real_hoje == pytest.approx(100.00)
    assert s1["fator_limitante"] == "min_fluxo_real"


def test_compromissos_atrasados_consomem_hoje_e_receita_atrasada_ignorada():
    """
    Compromissos pendentes já vencidos (`d <= hoje`) consomem `saldo_contas_real` imediatamente;
    receitas pendentes atrasadas (`d < hoje`) NÃO entram no saldo real.
    """
    res = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=400.00,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=800.00, valor_livre_projetado=800.00, valor_aguardando_blindagem=0.0),
        transacoes_periodo=[
            # Receita atrasada de 10/12 (NÃO caiu -> ignorada no real!)
            {"id": "rec-atras", "tipo": "Receita", "valor": 1000.00, "data": "2026-12-10", "status": "Pendente"},
            # Conta atrasada de 12/12 (ainda não paga -> consome hoje!)
            {"id": "desp-atras", "tipo": "Despesa", "valor": 150.00, "data": "2026-12-12", "status": "Pendente", "descricao": "Luz"},
        ],
        faturas_abertas=[],
    )

    s1 = res.secao_real_hoje
    assert s1["proxima_receita_data"] is None
    assert s1["compromissos_ate_prox_receita"] == pytest.approx(150.00)
    assert s1["itens_compromissos"][0]["atrasado"] is True
    assert s1["caixa_apos_compromissos"] == pytest.approx(250.00)
    assert res.livre_real_hoje == pytest.approx(250.00)


def test_dembox_fatura_evita_duplo_desconto_migration_053():
    """
    Migration 053: dinheiro guardado em DemBox Fatura já saiu de `contas.saldo_atual`.
    Cobertura total -> R$ 0,00 descontado da fatura; cobertura parcial -> só a diferença.
    """
    # 1) Cobertura total (110,16 guardado para fatura 110,16)
    res_total = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=386.86,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=609.13),
        transacoes_periodo=[
            {"id": "r1", "tipo": "Receita", "valor": 692.00, "data": "2026-12-20", "status": "Pendente"},
        ],
        faturas_abertas=[
            {"fatura_id": "fat-mp", "cartao_id": "card-mp", "titulo": "MP", "data_vencimento": "2026-12-19", "valor": 110.16}
        ],
        demboxes_fatura=[
            {
                "id": "bx-mp",
                "cartao_id": "card-mp",
                "situacao": SimpleNamespace(fatura_id="fat-mp", guardado=110.16),
            }
        ],
    )
    assert res_total.secao_real_hoje["cobertura_dembox_fatura"] == pytest.approx(110.16)
    assert res_total.secao_real_hoje["faturas_descobertas_ate_prox_receita"] == pytest.approx(0.0)
    assert res_total.livre_real_hoje == pytest.approx(386.86)

    # 2) Cobertura parcial (80,00 guardado para fatura 200,00 -> só 120,00 descoberto)
    res_parcial = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=386.86,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=609.13),
        transacoes_periodo=[
            {"id": "r1", "tipo": "Receita", "valor": 692.00, "data": "2026-12-20", "status": "Pendente"},
        ],
        faturas_abertas=[
            {"fatura_id": "fat-itau", "cartao_id": "card-itau", "titulo": "Itaú", "data_vencimento": "2026-12-19", "valor": 200.00}
        ],
        demboxes_fatura=[
            {"id": "bx-itau", "cartao_id": "card-itau", "guardado": 80.00}
        ],
    )
    assert res_parcial.secao_real_hoje["cobertura_dembox_fatura"] == pytest.approx(80.00)
    assert res_parcial.secao_real_hoje["faturas_descobertas_ate_prox_receita"] == pytest.approx(120.00)
    assert res_parcial.livre_real_hoje == pytest.approx(266.86)


def test_preserva_negativos_sem_floor_artificial_e_trata_zero():
    """Mantém o padrão DemBase: déficit real negativo exibido como `-R$ X,XX` (sem floor em 0.0)."""
    res_neg = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=100.00,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=300.00, valor_livre_projetado=300.00, valor_aguardando_blindagem=0.0),
        transacoes_periodo=[
            {"id": "d1", "tipo": "Despesa", "valor": 250.00, "data": "2026-12-18", "status": "Pendente", "descricao": "Condomínio"},
        ],
        faturas_abertas=[],
    )
    assert res_neg.livre_real_hoje == pytest.approx(-150.00)
    assert formatar_moeda_livre(res_neg.livre_real_hoje) == "-R$ 150,00"

    res_zero = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=0.0,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=0.0, valor_livre_projetado=0.0, valor_aguardando_blindagem=0.0),
        transacoes_periodo=[],
        faturas_abertas=[],
    )
    assert res_zero.livre_real_hoje == pytest.approx(0.0)
    assert formatar_moeda_livre(res_zero.livre_real_hoje) == "R$ 0,00"


def test_nao_duplica_compras_cartao_nem_desconta_consumo_neutro_caixinha():
    """Compras no cartão em `transacoes_periodo` e `neutro_caixinha=True` não descontam em dobro."""
    res = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=500.00,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=700.00, valor_livre_projetado=700.00, valor_aguardando_blindagem=0.0),
        transacoes_periodo=[
            # Compra no cartão (já está dentro da fatura aberta -> ignorar avulso)
            {
                "id": "cc-1",
                "tipo": "Despesa",
                "valor": 110.16,
                "data": "2026-12-19",
                "status": "Pendente",
                "cartao_id": "card-mp",
                "fatura_id": "fat-mp",
                "forma_movimentacao": "Crédito",
            },
            # Consumo interno de caixinha (neutro -> não debita conta bancária)
            {
                "id": "cx-1",
                "tipo": "Despesa",
                "valor": 90.00,
                "data": "2026-12-17",
                "status": "Pendente",
                "subtipo": "Consumo Caixinha",
                "neutro_caixinha": True,
            },
            # Transferência interna entre contas (neutra)
            {
                "id": "tr-1",
                "tipo": "Transferência",
                "valor": 200.00,
                "data": "2026-12-16",
                "status": "Pendente",
            },
        ],
        faturas_abertas=[
            {"fatura_id": "fat-mp", "cartao_id": "card-mp", "titulo": "MP", "data_vencimento": "2026-12-19", "valor": 110.16}
        ],
    )

    assert res.secao_real_hoje["despesas_pendentes_ate_prox_receita"] == pytest.approx(0.0)
    assert res.secao_real_hoje["faturas_descobertas_ate_prox_receita"] == pytest.approx(110.16)
    assert res.livre_real_hoje == pytest.approx(389.84)


def test_competencias_passado_e_futuro():
    """Valida rótulos e comportamento de competência fechada (`passado`) e futura (`futuro`)."""
    res_passado = calcular_livre_para_gastar(
        mes=11,
        ano=2026,
        data_inicio="2026-11-01",
        data_fim="2026-11-30",
        hoje=date(2026, 12, 15),
        saldo_contas_real=100.00,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=450.25, valor_aguardando_blindagem=0.0, eh_mes_fechado=True),
        eh_mes_fechado=True,
    )
    assert res_passado.competencia_tipo == "passado"
    assert res_passado.subtitulo_prefixo == "Mês fechado:"
    assert res_passado.livre_real_hoje == pytest.approx(450.25)
    assert res_passado.livre_projetado_mes == pytest.approx(450.25)
    assert res_passado.protegido_texto == "Mês fechado: R$ 450,25 ›"

    res_futuro = calcular_livre_para_gastar(
        mes=1,
        ano=2027,
        data_inicio="2027-01-01",
        data_fim="2027-01-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=386.86,
        dados_sobra=_dados_sobra_base(valor_livre_culpa=912.40, valor_livre_projetado=912.40, valor_aguardando_blindagem=0.0),
    )
    assert res_futuro.competencia_tipo == "futuro"
    assert res_futuro.competencia_abrev == "Jan/27"
    assert res_futuro.subtitulo_prefixo == "Projeção Jan/27:"
    assert res_futuro.livre_real_hoje == pytest.approx(912.40)
    assert res_futuro.livre_projetado_mes == pytest.approx(912.40)
    assert res_futuro.protegido_texto == "Projeção Jan/27: R$ 912,40 ›"

    c_info = classificar_competencia(mes=12, ano=2026, hoje=date(2026, 12, 15))
    assert c_info["competencia_tipo"] == "atual"


# =============================================================================
# 2. PIPELINE DASHBOARD — PARIDADE ABSOLUTA PC == MOBILE & ISOLAMENTO SESSÃO
# =============================================================================

def _instalar_mocks_cenario_divergencia_dez_2026(monkeypatch, *, saldo_contas: float = 386.86):
    """
    Reproduz o cenário real do bug reportado:
    - Casa, Dezembro 2026: Entradas 4.057,08 | Saídas 2.794,81 | Faturas 633,02
    - Proteção de fluxo com Pior Dia em 609,13 (enquanto `disp4_proj` bruto = 877,67)
    - Plano de Ondas no Mobile com `todas_futuras_cobertas=True` (causava R$ 877,67 no Mobile!)
    """
    potes = [
        {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "gasto": 1150.00, "previsto": 1150.00, "percentual": 35.0, "qtd_transacoes": 3},
        {"id": "p2", "posicao": 2, "nome": "Dia a Dia", "gasto": 650.00, "previsto": 650.00, "percentual": 15.0, "qtd_transacoes": 4},
        {"id": "p3", "posicao": 3, "nome": "Metas", "gasto": 200.00, "previsto": 200.00, "percentual": 10.0, "qtd_transacoes": 1},
        {"id": "p4", "posicao": 4, "nome": "Prazeres", "gasto": 150.00, "previsto": 1027.67, "percentual": 20.0, "qtd_transacoes": 2},
        {"id": "p5", "posicao": 5, "nome": "Evolução", "gasto": 100.00, "previsto": 100.00, "percentual": 5.0, "qtd_transacoes": 1},
        {"id": "p6", "posicao": 6, "nome": "Liberdade", "gasto": 544.81, "previsto": 1029.41, "percentual": 15.0, "qtd_transacoes": 1},
    ]

    txs = [
        {"id": "r-paga", "tipo": "Receita", "valor": 3365.08, "data": "2026-12-05", "status": "Pago", "descricao": "Salário"},
        {"id": "r-pend", "tipo": "Receita", "valor": 692.00, "data": "2026-12-20", "status": "Pendente", "descricao": "Repasse"},
        {"id": "d-paga", "tipo": "Despesa", "valor": 2161.79, "data": "2026-12-07", "status": "Pago", "descricao": "Contas pagas", "pote_posicao": 1},
    ]

    def _periodo(di, df):
        return {
            "overview": {
                "receitas": 4057.08,
                "receitas_pagas": 3365.08,
                "despesas": 2794.81,
                "despesas_pagas": 2161.79,
                "saldo": round(4057.08 - 2794.81, 2),
                "saldo_contas": saldo_contas,
                "total_faturas": 633.02,
                "qtd_receitas": 2,
                "qtd_despesas": 12,
            },
            "despesas_por_categoria": {"total": 2794.81, "categorias": []},
            "receitas_por_categoria": {"total": 4057.08, "categorias": []},
            "frequencia_diaria": [],
        }

    def _calendario(m, a, di=None, df=None):
        pac = ds._reconstruir_calendario_de_lancamentos(
            txs,
            mes=m,
            ano=a,
            data_inicio=di or "2026-12-01",
            data_fim=df or "2026-12-31",
            saldo_contas=saldo_contas,
            modo_saldo="isolado",
        )
        pac["protecao_fluxo"] = {
            "menor_saldo_futuro": 609.13,
            "teto_seguro_gasto": 609.13,
            "data_gargalo": "2026-12-19",
            "tem_armadilha_fluxo": True,
            "fica_negativo_no_meio": False,
            "sem_movimentos": False,
        }
        return pac

    # Evita que recalcular_modo_calendario sobrescreva o protecao_fluxo sintético deste teste
    def _recalc_noop(pacote, modo, saldo_contas=None):
        pacote["modo_saldo"] = modo
        return pacote

    def _potes(di, df, forcar_atualizacao=False, piso_custos_fixos=1150.0):
        return {
            "renda": 4057.08,
            "total_gasto": 2794.81,
            "saldo": round(4057.08 - 2794.81, 2),
            "potes": [dict(p) for p in potes],
            "config_dinamica": {"pct_investimento": 50.0},
            "eh_mes_fechado": False,
        }

    def _cartoes(m, a):
        return {
            "total_faturas": 633.02,
            "cartoes": [
                {
                    "id": "card-mp",
                    "fatura_id": "fat-mp",
                    "nome": "Mercado Pago",
                    "fatura_valor": 110.16,
                    "fatura_pago": 0.0,
                    "fatura_status": "aberta",
                    "data_vencimento": "2026-12-19",
                },
                {
                    "id": "card-itau",
                    "fatura_id": "fat-itau",
                    "nome": "Itaú",
                    "fatura_valor": 522.86,
                    "fatura_pago": 0.0,
                    "fatura_status": "aberta",
                    "data_vencimento": "2026-12-23",
                },
            ],
        }

    def _caixinhas(forcar_atualizacao=False, data_inicio=None, data_fim=None):
        return {"total_saldo": 0.0, "total_guardado": 0.0, "total_gasto": 0.0, "total_meta": 0.0, "caixinhas": []}

    def _plano_ondas_coberto(*args, **kwargs):
        return {
            "tem_receitas": True,
            "resumo": {
                "todas_futuras_cobertas": True,
                "retido_proximas_ondas_hoje": 0.0,
                "cobertura_dembox_ponte_total": 0.0,
                "texto_trava_caixa_livre": "✅ Próximas semanas cobertas · sobra 100% livre",
            },
        }

    monkeypatch.setattr(db, "obter_dashboard_periodo", _periodo)
    monkeypatch.setattr(db, "obter_calendario_financeiro_mes", _calendario)
    monkeypatch.setattr(db, "recalcular_modo_calendario", _recalc_noop)
    monkeypatch.setattr(db, "obter_resumo_potes", _potes)
    monkeypatch.setattr(db, "obter_resumo_cartoes", _cartoes)
    monkeypatch.setattr(db, "obter_resumo_caixinhas", _caixinhas)
    monkeypatch.setattr(db, "obter_balanco_ultimos_meses", lambda *a, **kw: [])
    monkeypatch.setattr(db, "obter_balanco_6_meses", lambda: [])
    monkeypatch.setattr(db, "listar_boxes_fatura", lambda *a, **kw: [])
    monkeypatch.setattr(ondas_service, "carregar_plano_ondas_mes", _plano_ondas_coberto)
    monkeypatch.setattr(
        "services.trabalho_service.obter_resumo_trabalho_dashboard",
        lambda di, df: None,
    )


def test_paridade_absoluta_desktop_vs_mobile_no_cenario_dez_2026(monkeypatch):
    """
    Prova que Desktop (`include_mobile_extras=False`) e Mobile (`include_mobile_extras=True`)
    produzem 100% os mesmos `livre_real_hoje`, `livre_projetado_mes`, `protegido_texto`,
    `travado_pior_dia` e `livre_gastar_detalhe`, mesmo quando `plano_ondas` no Mobile
    reporta `todas_futuras_cobertas=True`.
    """
    _instalar_mocks_cenario_divergencia_dez_2026(monkeypatch, saldo_contas=386.86)

    page_pc = _FakePage(width=1280)
    page_mob = _FakePage(width=390)

    snap_pc = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-casa",
        perfil_id="casa",
        page=page_pc,
        include_mobile_extras=False,
        hoje_ref=date(2026, 12, 15),
        force_refresh=True,
    )
    snap_mob = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-casa",
        perfil_id="casa",
        page=page_mob,
        include_mobile_extras=True,
        hoje_ref=date(2026, 12, 15),
        force_refresh=True,
    )

    # 1. Projeção mensal travada igualmente pelo Pior Dia (R$ 609,13) no PC e no Mobile!
    assert snap_pc.livre_projetado_mes == pytest.approx(609.13)
    assert snap_mob.livre_projetado_mes == pytest.approx(609.13)
    assert snap_pc.travado_pior_dia is True
    assert snap_mob.travado_pior_dia is True

    # 2. Livre Real Hoje idêntico (386,86 - 110,16 = 276,70) no PC e no Mobile!
    assert snap_pc.livre_real_hoje == pytest.approx(276.70)
    assert snap_mob.livre_real_hoje == pytest.approx(276.70)
    assert snap_pc.livre_gastar == pytest.approx(snap_pc.livre_real_hoje)
    assert snap_mob.livre_gastar == pytest.approx(snap_mob.livre_real_hoje)

    # 3. Subtítulo e detalhe 100% idênticos!
    assert snap_pc.protegido_texto == "Com pendentes: R$ 609,13 ›"
    assert snap_mob.protegido_texto == snap_pc.protegido_texto
    assert snap_pc.livre_gastar_detalhe == snap_mob.livre_gastar_detalhe

    # 4. Contrato exportado em to_desktop_state() e to_mobile_state() é idêntico!
    est_pc = snap_pc.to_desktop_state()
    est_mob = snap_mob.to_mobile_state()
    for chave in (
        "livre_gastar",
        "livre_real_hoje",
        "livre_projetado_mes",
        "competencia_tipo",
        "competencia_label",
        "competencia_abrev",
        "subtitulo_prefixo",
        "protegido_texto",
        "travado_pior_dia",
        "livre_gastar_detalhe",
    ):
        assert est_pc[chave] == est_mob[chave], f"Divergência PC vs Mobile na chave '{chave}'!"

    # 5. Contrato interno completo de `livre_gastar_detalhe`
    det = est_pc["livre_gastar_detalhe"]
    for k1 in (
        "saldo_contas_real",
        "compromissos_ate_prox_receita",
        "despesas_pendentes_ate_prox_receita",
        "faturas_descobertas_ate_prox_receita",
        "cobertura_dembox_fatura",
        "caixa_apos_compromissos",
        "proxima_receita_data",
        "proxima_receita_valor",
        "proxima_receita_descricao",
        "min_fluxo_real",
        "data_pior_dia_real",
        "teto_caixa_hoje",
        "teto_planejamento_mensal",
        "fator_limitante",
        "livre_real_hoje",
        "itens_compromissos",
        "nota",
    ):
        assert k1 in det["secao_real_hoje"], f"Chave ausente em secao_real_hoje: {k1}"

    for k2 in (
        "receitas_pagas",
        "receitas_pendentes",
        "receitas_totais",
        "despesas_totais",
        "faturas_abertas",
        "reservas_prioritarios",
        "meta_liberdade",
        "prazeres_gasto",
        "livre_projetado_bruto",
        "travado_pior_dia",
        "menor_saldo_futuro",
        "data_gargalo",
        "retido_pior_dia",
        "origem_trava",
        "livre_projetado_mes",
    ):
        assert k2 in det["secao_projecao_mes"], f"Chave ausente em secao_projecao_mes: {k2}"


def test_isolamento_sessao_preferencias_potes_e_trava_pior_dia(monkeypatch):
    """
    Garante isolamento estrito em `page.session` entre Usuário A e Usuário B:
    - Usuário A mantém `travar_teto_seguro=True` -> `livre_projetado_mes == 609.13`.
    - Usuário B desativa `travar_teto_seguro=False` na própria sessão -> `livre_projetado_mes > 609.13`.
    - PC e Mobile do mesmo usuário respeitam exatamente a mesma preferência de sessão.
    """
    _instalar_mocks_cenario_divergencia_dez_2026(monkeypatch, saldo_contas=1200.00)

    page_a = _FakePage(width=1280)
    page_b = _FakePage(width=390)
    storage.session_set(page_a, "sobra_trava_teto_seguro", True)
    storage.session_set(page_b, "sobra_trava_teto_seguro", False)

    snap_a = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-A",
        perfil_id="casa",
        page=page_a,
        include_mobile_extras=False,
        hoje_ref=date(2026, 12, 15),
        force_refresh=True,
    )
    snap_b = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-B",
        perfil_id="casa",
        page=page_b,
        include_mobile_extras=True,
        hoje_ref=date(2026, 12, 15),
        force_refresh=True,
    )

    assert snap_a.livre_projetado_mes == pytest.approx(609.13)
    assert snap_a.travado_pior_dia is True
    assert snap_b.livre_projetado_mes > 609.13
    assert snap_b.travado_pior_dia is False


def test_paridade_e_isolamento_sessao_dia_a_dia_modos_potes_e_pct_explicito(monkeypatch):
    """
    Garante:
    1. `dia_a_dia_teto_manual` e `modos_potes` lidos de `page.session` têm prioridade
       sobre `cfg_din` e produzem resultado 100% idêntico no PC e no Mobile.
    2. Isolamento estrito multi-usuário em `page.session` (User A != User B).
    3. Parâmetro explícito `pct_investimento` não é sobrescrito por `cfg_din["pct_investimento"]`.
    """
    _instalar_mocks_cenario_divergencia_dez_2026(monkeypatch, saldo_contas=2000.00)

    # User A: override manual Dia a Dia = 1100.00 e Pote 1 manual = 1400.00 (reduz a sobra)
    page_a_pc = _FakePage(width=1280)
    page_a_mob = _FakePage(width=390)
    for pg in (page_a_pc, page_a_mob):
        storage.session_set(pg, "sobra_trava_teto_seguro", False)
        storage.session_set(pg, "dia_a_dia_teto_manual_2026-12", 1100.00)
        storage.session_set(pg, "modos_potes_2026-12", {"1": {"modo": "manual", "valor": 1400.00}})

    # User B: sem overrides manuais (sobra maior)
    page_b = _FakePage(width=1280)
    storage.session_set(page_b, "sobra_trava_teto_seguro", False)

    snap_a_pc = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-A-sess",
        perfil_id="casa",
        page=page_a_pc,
        include_mobile_extras=False,
        hoje_ref=date(2026, 12, 15),
        force_refresh=True,
    )
    snap_a_mob = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-A-sess",
        perfil_id="casa",
        page=page_a_mob,
        include_mobile_extras=True,
        hoje_ref=date(2026, 12, 15),
        force_refresh=True,
    )
    snap_b = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-B-sess",
        perfil_id="casa",
        page=page_b,
        include_mobile_extras=False,
        hoje_ref=date(2026, 12, 15),
        force_refresh=True,
    )

    # Paridade PC == Mobile para User A com overrides de sessão
    assert snap_a_pc.livre_projetado_mes == pytest.approx(snap_a_mob.livre_projetado_mes)
    assert snap_a_pc.livre_real_hoje == pytest.approx(snap_a_mob.livre_real_hoje)
    # Isolamento: User A tem teto menor que User B (overrides de A não vazam para B)
    assert snap_a_pc.livre_projetado_mes < snap_b.livre_projetado_mes - 100.0

    # Parâmetro explícito `pct_investimento=80.0` prevalece sobre `cfg_din["pct_investimento"]=50.0`
    snap_pct80 = ds.get_dashboard_snapshot(
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        mes=12,
        ano=2026,
        user_id="user-B-sess",
        perfil_id="casa",
        page=page_b,
        pct_investimento=80.0,
        travar_pelo_teto_seguro=False,
        include_mobile_extras=False,
        hoje_ref=date(2026, 12, 15),
        force_refresh=True,
    )
    assert snap_pct80.sugestao_guardar_pct == pytest.approx(80.0)
    assert snap_pct80.livre_projetado_mes < snap_b.livre_projetado_mes


# =============================================================================
# 3. E2E INTEGRAÇÃO BACKEND + UI (DESKTOP == MOBILE + MODAL + PRIVACIDADE + ANTI-GRAY-BOX)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False], ids=["dark", "light"])
@pytest.mark.parametrize("privacy_hidden", [False, True], ids=["visivel", "oculto"])
@pytest.mark.parametrize(
    "cenario,saldo_real,proj_val",
    [
        ("positivo", 386.86, 609.13),
        ("zero", 0.0, 0.0),
        ("negativo", -120.50, -85.00),
    ],
)
def test_e2e_ui_desktop_mobile_modal_paridade_privacidade_e_anti_gray_box(
    is_dark: bool,
    privacy_hidden: bool,
    cenario: str,
    saldo_real: float,
    proj_val: float,
):
    """
    Valida integração ponta-a-ponta `core/livre_gastar.py` -> Desktop KPI Strip,
    Mobile Hero Card e Modal compartilhado (`livre_gastar_modal.py`):
    - Mesmos valores no PC e no Mobile (Seção 1 + Seção 2);
    - Zero vazamento de valores ou cor de erro em modo privacidade;
    - Zero violação Anti-Gray-Box Flet 1.0.1 em Dark e Light nos 3 extremos (>0, ==0, <0).
    """
    from core import theme as T
    from tests.test_dashboard_pipeline import (
        _auditar_arvore_anti_gray_box,
        _encontrar_por_data,
        _extrair_textos,
        _percorrer_controles,
    )
    from views.widgets.desktop_kpi_strip import build_desktop_kpi_strip
    from views.widgets.desktop_operacional_cards import build_caixa_livre_prazeres_card
    from views.widgets.home_mobile_cards import construir_card_hero_e_resumo
    from views.widgets.livre_gastar_modal import (
        abrir_modal_livre_gastar,
        construir_conteudo_modal_livre_gastar,
    )

    def _contem_cor_erro(ctrl, tokens_ref: dict) -> bool:
        cores_erro = {
            str(tokens_ref.get("ERROR") or "").lower(),
            str(tokens_ref.get("ERROR_CONTAINER") or "").lower(),
            str(tokens_ref.get("ON_ERROR_CONTAINER") or "").lower(),
        } - {""}
        for c in _percorrer_controles(ctrl):
            for attr in ("color", "bgcolor"):
                v = getattr(c, attr, None)
                if isinstance(v, str) and v.strip().lower() in cores_erro:
                    return True
        return False

    em_def = proj_val < -0.005
    res = calcular_livre_para_gastar(
        mes=12,
        ano=2026,
        data_inicio="2026-12-01",
        data_fim="2026-12-31",
        hoje=date(2026, 12, 15),
        saldo_contas_real=saldo_real,
        dados_sobra=_dados_sobra_base(
            valor_livre_culpa=max(0.0, proj_val),
            valor_livre_projetado=max(0.0, proj_val + 100.0) if proj_val > 0 else 0.0,
            valor_aguardando_blindagem=100.0 if proj_val > 0 else 0.0,
            em_deficit=em_def,
            deficit=abs(proj_val) if em_def else 0.0,
        ),
        transacoes_periodo=(
            [{"id": "r-fut", "tipo": "Receita", "valor": 692.00, "data": "2026-12-20", "status": "Pendente"}]
            if saldo_real > 0
            else []
        ),
        faturas_abertas=(
            [{"fatura_id": "fat-mp", "cartao_id": "card-mp", "titulo": "MP", "data_vencimento": "2026-12-19", "valor": 110.16}]
            if saldo_real > 0
            else []
        ),
    )
    det = res.to_dict()
    tk = T.PALETA_DARK if is_dark else T.PALETA_LIGHT

    # 1. Desktop KPI Strip
    cliques_pc: list[str] = []
    kpi_strip = build_desktop_kpi_strip(
        livre_gastar=res.livre_real_hoje,
        livre_projetado_mes=res.livre_projetado_mes,
        subtitulo_prefixo=res.subtitulo_prefixo,
        livre_gastar_detalhe=det,
        protegido_texto=res.protegido_texto,
        receitas=4057.08,
        qtd_entradas=2,
        despesas=2794.81,
        qtd_despesas=12,
        faturas_abertas=633.02,
        qtd_cartoes=2,
        is_dark=is_dark,
        privacy_hidden=privacy_hidden,
        on_click_livre=lambda _: cliques_pc.append("desktop_kpi"),
    )
    _auditar_arvore_anti_gray_box(kpi_strip, f"desktop_kpi[{cenario}|dark={is_dark}|priv={privacy_hidden}]")
    kpi_livre = kpi_strip.controls[0]
    assert callable(getattr(kpi_livre, "on_click", None)), "KPI 1 Desktop precisa abrir o modal ao clicar!"
    txts_pc = " | ".join(_extrair_textos(kpi_livre))

    # Anti-truncation no subtítulo verde Desktop (size <= 11.5 para caber em ~187px sem '...')
    textos_sub_pc = [
        c for c in _percorrer_controles(kpi_livre)
        if hasattr(c, "value") and isinstance(c.value, str) and c.value.startswith("Com pendentes:")
    ]
    assert textos_sub_pc, "Subtítulo verde 'Com pendentes:' ausente no KPI 1 Desktop!"
    assert float(getattr(textos_sub_pc[0], "size", 99) or 99) <= 11.5

    # 1b. Desktop Faixa 4 — Card Caixa Livre / Prazeres
    card_prazeres = build_caixa_livre_prazeres_card(
        caixa_livre_valor=res.livre_real_hoje,
        caixa_livre_teto=max(0.0, res.livre_projetado_mes),
        ja_gasto_valor=120.0,
        travar_pelo_pior_dia=bool(res.secao_projecao_mes["travado_pior_dia"]),
        privacy_hidden=privacy_hidden,
        is_dark=is_dark,
        tokens=tk,
    )
    _auditar_arvore_anti_gray_box(card_prazeres, f"desktop_prazeres[{cenario}|dark={is_dark}|priv={privacy_hidden}]")

    # 2. Mobile Hero Card
    cliques_mob: list[str] = []
    hero_mob = construir_card_hero_e_resumo(
        {
            "carregando": False,
            "privacidade_oculta": privacy_hidden,
            "livre_gastar": res.livre_real_hoje,
            "livre_real_hoje": res.livre_real_hoje,
            "livre_projetado_mes": res.livre_projetado_mes,
            "subtitulo_prefixo": res.subtitulo_prefixo,
            "protegido_texto": res.protegido_texto,
            "livre_gastar_detalhe": det,
            "receitas": 4057.08,
            "despesas": 2794.81,
            "faturas": 633.02,
            "is_dark": is_dark,
            "on_tap_livre": lambda _: cliques_mob.append("mobile_hero"),
        },
        tk,
    )
    _auditar_arvore_anti_gray_box(hero_mob, f"mobile_hero[{cenario}|dark={is_dark}|priv={privacy_hidden}]")
    card_hero_ctrl = _encontrar_por_data(hero_mob, "mobile_card_hero_livre_gastar")
    assert card_hero_ctrl is not None, "Card Hero Mobile precisa ter data='mobile_card_hero_livre_gastar'!"
    assert callable(getattr(card_hero_ctrl, "on_click", None)), "Card Hero Mobile inteiro precisa ser clicável!"
    txts_mob = " | ".join(_extrair_textos(card_hero_ctrl))

    # 3. Modal Compartilhado (Desktop & Mobile)
    for eh_mob in (False, True):
        corpo_modal = construir_conteudo_modal_livre_gastar(
            det,
            privacy_hidden=privacy_hidden,
            is_dark=is_dark,
            tokens=tk,
            mobile=eh_mob,
        )
        _auditar_arvore_anti_gray_box(
            corpo_modal,
            f"modal_livre[mob={eh_mob}|{cenario}|dark={is_dark}|priv={privacy_hidden}]",
        )
        txts_mod = " | ".join(_extrair_textos(corpo_modal))

        # Nota obrigatória da Seção 1 e banner Pior Dia na Seção 2
        assert "Não conta receitas pendentes que ainda não caíram." in txts_mod
        if cenario == "positivo":
            assert "Travado pelo Pior Dia" in txts_mod

        if privacy_hidden:
            assert "276,70" not in txts_pc
            assert "276,70" not in txts_mob
            assert "276,70" not in txts_mod
            assert "609,13" not in txts_pc
            assert "609,13" not in txts_mob
            assert "609,13" not in txts_mod
            assert "120,50" not in txts_pc
            assert "120,50" not in txts_mob
            assert "120,50" not in txts_mod
            assert "Com pendentes: R$ •••• ›" in txts_pc
            assert "Com pendentes: R$ •••• ›" in txts_mob
            # Zero vazamento de cor ERROR / badge 'Em déficit' em modo privacidade
            assert not _contem_cor_erro(kpi_livre, tk), "Vazamento de cor ERROR no KPI 1 Desktop em modo privacidade!"
            assert not _contem_cor_erro(card_hero_ctrl, tk), "Vazamento de cor ERROR no Card Hero Mobile em modo privacidade!"
            assert not _contem_cor_erro(card_prazeres, tk), "Vazamento de cor ERROR no card Caixa Livre/Prazeres em modo privacidade!"
            assert "Em déficit" not in " | ".join(_extrair_textos(card_prazeres))
            assert not _contem_cor_erro(corpo_modal, tk), "Vazamento de cor ERROR no Modal em modo privacidade!"
        else:
            val_real_fmt = formatar_moeda_livre(res.livre_real_hoje)
            val_proj_fmt = formatar_moeda_livre(res.livre_projetado_mes)
            assert val_real_fmt in txts_pc
            assert val_real_fmt in txts_mob
            assert val_real_fmt in txts_mod
            assert f"Com pendentes: {val_proj_fmt} ›" in txts_pc
            assert f"Com pendentes: {val_proj_fmt} ›" in txts_mob
            assert val_proj_fmt in txts_mod

    # 4. Abertura do diálogo Flet 1.0.1 em FakePage
    class _DlgPage(_FakePage):
        def __init__(self) -> None:
            super().__init__(width=1280)
            self.overlay = []
            self.opened = []

        def show_dialog(self, dlg):
            dlg.open = True
            self.opened.append(dlg)

        def pop_dialog(self):
            if self.opened:
                self.opened[-1].open = False

        def update(self):
            pass

    pg = _DlgPage()
    dlg = abrir_modal_livre_gastar(
        pg,
        det,
        privacy_hidden=privacy_hidden,
        is_dark=is_dark,
        tokens=tk,
        mobile=False,
    )
    _auditar_arvore_anti_gray_box(dlg, f"alert_dialog[{cenario}|dark={is_dark}|priv={privacy_hidden}]")

