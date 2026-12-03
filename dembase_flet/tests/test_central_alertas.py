"""
=============================================================================
DemBase v3 — tests/test_central_alertas.py
Suíte automatizada (pytest, 100% offline/mockada) para o backend da Central
de Alertas no Sininho (Card #4):
  1. Os 5 gatilhos obrigatórios (Despesas Pendentes, Fatura de Cartão,
     DemBoxes provisão + saldo negativo, Repasses Trabalho, Manutenção KM).
  2. Exclusão anti-ruído obrigatória de Salário e receitas fixas comuns.
  3. Ordenação determinística por urgência (Crítico -> Hoje -> Próximos 3 dias).
  4. Persistência híbrida e dispensa por ciclo em `core/storage.py`.
  5. Contagem sincronizada do badge (`Para Aprovar + Avisos ativos`) e
     proteção anti-cache poisoning em `services/alertas_service.py`.
  6. Execução das ações rápidas diretas nos cards de aviso.
=============================================================================
"""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

import pytest

from core import alertas as A
from core import storage
from services import alertas_service


HOJE = date(2026, 4, 15)
UID_USER = "00000000-0000-4000-8000-000000000099"


class _FakePage:
    """Página mínima em memória para testar persistência de sessão/storage sem Flet runtime."""

    def __init__(self):
        self._session_store: dict = {}
        self.services: list = []

        class _Session:
            def __init__(self, store):
                self._store = store

            def get(self, k, default=None):
                return self._store.get(k, default)

            def set(self, k, v):
                self._store[k] = v

            def remove(self, k):
                self._store.pop(k, None)

        self.session = _Session(self._session_store)


@pytest.fixture(autouse=True)
def _isolar_storage_e_cache(tmp_path, monkeypatch):
    """Isola o arquivo JSON local de storage e limpa caches RAM entre testes."""
    monkeypatch.setattr(storage, "_LOCAL_DIR", tmp_path)
    monkeypatch.setattr(storage, "_LOCAL_FILE", tmp_path / "auth_prefs.json")
    monkeypatch.setattr(storage, "_LOCAL_JSON_CACHE", None)
    alertas_service.invalidar_cache_alertas()
    alertas_service._ALERTAS_CACHE["user_id"] = None
    yield
    alertas_service.invalidar_cache_alertas()


# =============================================================================
# 1. GATILHO A — DESPESAS PENDENTES + EXCLUSÃO ANTI-RUÍDO DE SALÁRIO
# =============================================================================
def test_gatilho_despesas_pendentes_e_exclusao_salario():
    lancamentos = [
        # Atrasada (-2 dias) -> critico
        {
            "id": "d-atrasada",
            "tipo": "Despesa",
            "status": "Pendente",
            "descricao": "Aluguel",
            "valor": 1500.0,
            "data": (HOJE - timedelta(days=2)).isoformat(),
            "forma_movimentacao": "Pix",
            "conta_id": "conta-1",
        },
        # Vence hoje -> hoje
        {
            "id": "d-hoje",
            "tipo": "Despesa",
            "status": "Pendente",
            "descricao": "Internet Fibra",
            "valor": 120.0,
            "data": HOJE.isoformat(),
            "forma_movimentacao": "Débito",
        },
        # Vence em 3 dias -> proximo
        {
            "id": "d-3dias",
            "tipo": "Despesa",
            "status": "Pendente",
            "descricao": "Energia",
            "valor": 210.0,
            "data": (HOJE + timedelta(days=3)).isoformat(),
            "forma_movimentacao": "Pix",
        },
        # Vence em 4 dias -> fora da janela (ignorado)
        {
            "id": "d-4dias",
            "tipo": "Despesa",
            "status": "Pendente",
            "descricao": "Água",
            "valor": 90.0,
            "data": (HOJE + timedelta(days=4)).isoformat(),
            "forma_movimentacao": "Pix",
        },
        # Já paga -> ignorada
        {
            "id": "d-paga",
            "tipo": "Despesa",
            "status": "Pago",
            "descricao": "Mercado",
            "valor": 300.0,
            "data": HOJE.isoformat(),
            "forma_movimentacao": "Débito",
        },
        # Provisionamento de DemBox -> ignorado aqui (vai no gatilho DemBox)
        {
            "id": "d-prov",
            "tipo": "Despesa",
            "subtipo": "Provisionamento",
            "status": "Pendente",
            "descricao": "Provisão Moto",
            "valor": 400.0,
            "data": HOJE.isoformat(),
            "forma_movimentacao": "Pix",
            "caixinha_id": "cx-1",
        },
        # Compra no Crédito vinculada à fatura -> ignorada aqui (vai no gatilho Fatura)
        {
            "id": "d-cred",
            "tipo": "Despesa",
            "status": "Pendente",
            "descricao": "Tênis 1/3",
            "valor": 150.0,
            "data": HOJE.isoformat(),
            "forma_movimentacao": "Crédito",
            "fatura_id": "fat-1",
        },
        # EXCLUSÃO OBRIGATÓRIA: Salário / Receita fixa comum pendente
        {
            "id": "rec-salario",
            "tipo": "Receita",
            "status": "Pendente",
            "descricao": "Salário Mensal",
            "valor": 5000.0,
            "data": HOJE.isoformat(),
            "forma_movimentacao": "Pix",
            "perfil_trabalho_id": None,
        },
    ]

    gerados = A.gerar_alertas_despesas_pendentes(lancamentos, hoje=HOJE)
    ids = [a.entidade_id for a in gerados]

    assert ids == ["d-atrasada", "d-hoje", "d-3dias"]
    assert "rec-salario" not in ids
    assert "d-4dias" not in ids
    assert "d-prov" not in ids
    assert "d-cred" not in ids

    por_id = {a.entidade_id: a for a in gerados}
    assert por_id["d-atrasada"].urgencia == "critico"
    assert por_id["d-atrasada"].prioridade_ord == 0
    assert por_id["d-hoje"].urgencia == "hoje"
    assert por_id["d-hoje"].prioridade_ord == 1
    assert por_id["d-3dias"].urgencia == "proximo"
    assert por_id["d-3dias"].prioridade_ord == 2


# =============================================================================
# 2. GATILHO B — FATURAS DE CARTÃO DE CRÉDITO
# =============================================================================
def test_gatilho_faturas_cartao():
    faturas = [
        {
            "id": "fat-vencida",
            "cartao_id": "c-1",
            "status": "vencida",
            "valor_total": 1200.0,
            "valor_pago": 200.0,
            "data_vencimento": (HOJE - timedelta(days=1)).isoformat(),
            "cartoes": {"nome": "Itaú Click"},
        },
        {
            "id": "fat-hoje",
            "cartao_id": "c-2",
            "status": "fechada",
            "valor_total": 850.0,
            "valor_pago": 0.0,
            "data_vencimento": HOJE.isoformat(),
            "cartoes": {"nome": "Nubank"},
        },
        {
            "id": "fat-paga",
            "cartao_id": "c-1",
            "status": "paga",
            "valor_total": 500.0,
            "valor_pago": 500.0,
            "data_vencimento": HOJE.isoformat(),
            "cartoes": {"nome": "Itaú Click"},
        },
        {
            "id": "fat-longe",
            "cartao_id": "c-2",
            "status": "aberta",
            "valor_total": 400.0,
            "valor_pago": 0.0,
            "data_vencimento": (HOJE + timedelta(days=10)).isoformat(),
            "cartoes": {"nome": "Nubank"},
        },
    ]

    gerados = A.gerar_alertas_faturas(faturas, hoje=HOJE)
    assert [a.entidade_id for a in gerados] == ["fat-vencida", "fat-hoje"]
    assert gerados[0].urgencia == "critico"
    assert gerados[0].valor == 1000.0
    assert gerados[0].acao_tipo == "abrir_fatura"
    assert gerados[1].urgencia == "hoje"
    assert gerados[1].valor == 850.0


# =============================================================================
# 3. GATILHO C — DEMBOXES (PROVISÃO AGENDADA + SALDO NEGATIVO)
# =============================================================================
def test_gatilho_demboxes_provisao_e_saldo_negativo():
    demboxes = [
        {
            "id": "cx-moto",
            "nome": "Moto",
            "conta_id": "conta-1",
            "pote_id": "pote-2",
            "saldo_disponivel": -180.50,
            "provisoes_pendentes": [
                {
                    "id": "prov-hoje",
                    "valor": 300.0,
                    "data_vencimento": HOJE.isoformat(),
                    "conta_id": "conta-1",
                },
                {
                    "id": "prov-distante",
                    "valor": 300.0,
                    "data_vencimento": (HOJE + timedelta(days=8)).isoformat(),
                },
            ],
        },
        {
            "id": "cx-ok",
            "nome": "Mercado",
            "saldo_disponivel": 250.0,
            "provisoes_pendentes": [],
        },
    ]

    gerados = A.gerar_alertas_demboxes(demboxes, hoje=HOJE)
    tipos = {a.tipo for a in gerados}
    assert tipos == {"dembox_provisao", "dembox_negativo"}

    prov = next(a for a in gerados if a.tipo == "dembox_provisao")
    neg = next(a for a in gerados if a.tipo == "dembox_negativo")

    assert prov.entidade_id == "prov-hoje"
    assert prov.urgencia == "hoje"
    assert prov.acao_tipo == "pagar_provisao_dembox"

    assert neg.entidade_id == "cx-moto"
    assert neg.urgencia == "critico"
    assert neg.valor == 180.50
    assert neg.acao_tipo == "cobrir_dembox"


# =============================================================================
# 4. GATILHO D — REPASSES PENDENTES DE APPS / TRABALHO (CARD #3) + ANTI-SALÁRIO
# =============================================================================
def test_gatilho_repasses_trabalho_exclui_salario_e_receitas_comuns():
    lancamentos = [
        # Repasse iFood vencendo hoje -> DEVE aparecer
        {
            "id": "rep-ifood",
            "tipo": "Receita",
            "status": "Pendente",
            "valor": 320.0,
            "data": HOJE.isoformat(),
            "perfil_trabalho_id": "pt-moto",
            "fonte_trabalho_id": "f-ifood",
            "conta_id": "conta-1",
            "trabalho_fontes": {"nome": "iFood"},
            "perfis_trabalho": {"nome": "Moto Entregas"},
        },
        # Salário pendente sem perfil_trabalho_id -> NUNCA deve aparecer
        {
            "id": "rec-salario",
            "tipo": "Receita",
            "status": "Pendente",
            "descricao": "Salário",
            "valor": 4500.0,
            "data": HOJE.isoformat(),
            "perfil_trabalho_id": None,
        },
        # Freelance comum sem perfil_trabalho_id -> NUNCA deve aparecer
        {
            "id": "rec-comum",
            "tipo": "Receita",
            "status": "Pendente",
            "descricao": "Aluguel recebido",
            "valor": 1200.0,
            "data": (HOJE - timedelta(days=1)).isoformat(),
        },
    ]

    gerados = A.gerar_alertas_repasses_trabalho(lancamentos, hoje=HOJE)
    assert len(gerados) == 1
    assert gerados[0].entidade_id == "rep-ifood"
    assert gerados[0].tipo == "repasse_trabalho"
    assert gerados[0].urgencia == "hoje"
    assert gerados[0].acao_tipo == "confirmar_repasse"
    assert "iFood" in gerados[0].titulo


# =============================================================================
# 5. GATILHO E — MANUTENÇÃO PREVENTIVA POR KM (CARD #3)
# =============================================================================
def test_gatilho_manutencao_km():
    perfis = [
        # Ultrapassou intervalo (1050 / 1000 km) -> critico
        {
            "id": "pt-1",
            "nome": "Moto Entregas",
            "ativo": True,
            "campos_extras_config": {
                "manutencao_km": True,
                "manutencao_intervalo_km": 1000.0,
                "manutencao_ultimo_km": 5000.0,
            },
        },
        # Próximo (920 / 1000 km -> faltam 80 km, 92%) -> proximo
        {
            "id": "pt-2",
            "nome": "Carro Uber",
            "ativo": True,
            "campos_extras_config": {
                "manutencao_km": True,
                "manutencao_intervalo_km": 1000.0,
                "manutencao_ultimo_km": 0.0,
            },
        },
        # Longe do limite (400 / 1000 km) -> ignorado
        {
            "id": "pt-3",
            "nome": "Moto Reserva",
            "ativo": True,
            "campos_extras_config": {
                "manutencao_km": True,
                "manutencao_intervalo_km": 1000.0,
                "manutencao_ultimo_km": 0.0,
            },
        },
        # Módulo desativado -> ignorado
        {
            "id": "pt-4",
            "nome": "DJ Eventos",
            "ativo": True,
            "campos_extras_config": {
                "manutencao_km": False,
                "manutencao_intervalo_km": 1000.0,
                "manutencao_ultimo_km": 0.0,
            },
        },
    ]
    km_por_perfil = {
        "pt-1": 6050.0,
        "pt-2": 920.0,
        "pt-3": 400.0,
        "pt-4": 5000.0,
    }

    gerados = A.gerar_alertas_manutencao_km(perfis, km_por_perfil, hoje=HOJE)
    assert [a.entidade_id for a in gerados] == ["pt-1", "pt-2"]
    assert gerados[0].urgencia == "critico"
    assert gerados[0].acao_tipo == "registrar_manutencao_km"
    assert gerados[1].urgencia == "proximo"


# =============================================================================
# 6. ORDENAÇÃO DETERMINÍSTICA POR URGÊNCIA + FILTRO DE DISPENSADOS
# =============================================================================
def test_ordenacao_urgencia_e_filtro_dispensados():
    a_prox = A.AlertaFinanceiro(
        chave_ciclo="despesa:3:2026-04-17",
        tipo="despesa_pendente",
        urgencia="proximo",
        prioridade_ord=2,
        titulo="Conta Luz",
        subtitulo="Vence em 2 dias",
        valor=200.0,
        data_ref="2026-04-17",
        dias_restantes=2,
        entidade_id="3",
        acao_tipo="dar_baixa_despesa",
    )
    a_hoje_menor = A.AlertaFinanceiro(
        chave_ciclo="despesa:2:2026-04-15",
        tipo="despesa_pendente",
        urgencia="hoje",
        prioridade_ord=1,
        titulo="Internet",
        subtitulo="Vence hoje",
        valor=100.0,
        data_ref="2026-04-15",
        dias_restantes=0,
        entidade_id="2",
        acao_tipo="dar_baixa_despesa",
    )
    a_hoje_maior = A.AlertaFinanceiro(
        chave_ciclo="fatura:9:2026-04-15",
        tipo="fatura",
        urgencia="hoje",
        prioridade_ord=1,
        titulo="Fatura Nubank",
        subtitulo="Vence hoje",
        valor=950.0,
        data_ref="2026-04-15",
        dias_restantes=0,
        entidade_id="9",
        acao_tipo="abrir_fatura",
    )
    a_critico = A.AlertaFinanceiro(
        chave_ciclo="dembox_neg:cx1:2026-04",
        tipo="dembox_negativo",
        urgencia="critico",
        prioridade_ord=0,
        titulo="DemBox Moto no negativo",
        subtitulo="Saldo negativo",
        valor=150.0,
        data_ref="2026-04-15",
        dias_restantes=-1,
        entidade_id="cx1",
        acao_tipo="cobrir_dembox",
    )
    # Alerta dispensado
    a_disp = A.AlertaFinanceiro(
        chave_ciclo="despesa:99:2026-04-14",
        tipo="despesa_pendente",
        urgencia="critico",
        prioridade_ord=0,
        titulo="Dispensado",
        subtitulo="Atrasado",
        valor=50.0,
        data_ref="2026-04-14",
        dias_restantes=-1,
        entidade_id="99",
        acao_tipo="dar_baixa_despesa",
    )

    ordenados = A.filtrar_e_ordenar_alertas(
        [a_prox, a_hoje_menor, a_disp, a_hoje_maior, a_critico],
        chaves_dispensadas={"despesa:99:2026-04-14": "2026-05-20"},
    )
    assert [a.chave_ciclo for a in ordenados] == [
        "dembox_neg:cx1:2026-04",
        "fatura:9:2026-04-15",
        "despesa:2:2026-04-15",
        "despesa:3:2026-04-17",
    ]


# =============================================================================
# 7. PERSISTÊNCIA DE DISPENSADOS EM core/storage.py
# =============================================================================
def test_storage_dispensar_e_limpar_expirados():
    page = _FakePage()

    # Limpeza de chaves expiradas
    bruto = {
        "expirada": (HOJE - timedelta(days=1)).isoformat(),
        "ativa": (HOJE + timedelta(days=10)).isoformat(),
        "invalida": "nao-e-data",
    }
    limpo = storage.limpar_alertas_dispensados_expirados(bruto, referencia=HOJE)
    assert list(limpo.keys()) == ["ativa"]

    # Dispensar e recuperar em sessão + disco (mesmo sem page)
    mapa = storage.dispensar_alerta_ciclo(page, UID_USER, "despesa:1:2026-04-15", dias_validade=30)
    assert "despesa:1:2026-04-15" in mapa
    assert "despesa:1:2026-04-15" in storage.obter_alertas_dispensados(page, UID_USER)
    assert "despesa:1:2026-04-15" in storage.obter_alertas_dispensados(None, UID_USER)
    # Isolamento por usuário
    assert storage.obter_alertas_dispensados(page, "outro-user") == {}


# =============================================================================
# 8. SERVIÇO AGREGADOR, BADGE SINCRONIZADO E ANTI-CACHE POISONING
# =============================================================================
def test_servico_badge_sincronizado_e_dispensa_atualiza_imediato():
    page = _FakePage()

    despesa_mock = [
        {
            "id": "d1",
            "tipo": "Despesa",
            "status": "Pendente",
            "descricao": "Aluguel",
            "valor": 1200.0,
            "data": date.today().isoformat(),
            "forma_movimentacao": "Pix",
        }
    ]
    fatura_mock = [
        {
            "id": "f1",
            "cartao_id": "c1",
            "status": "fechada",
            "valor_total": 500.0,
            "valor_pago": 0.0,
            "data_vencimento": (date.today() + timedelta(days=1)).isoformat(),
            "cartoes": {"nome": "Nubank"},
        }
    ]

    with (
        mock.patch.object(alertas_service, "_obter_user_id", return_value=UID_USER),
        mock.patch.object(alertas_service, "_buscar_despesas_pendentes", return_value=(despesa_mock, False)),
        mock.patch.object(alertas_service, "_buscar_faturas_abertas", return_value=(fatura_mock, False)),
        mock.patch.object(alertas_service, "_buscar_demboxes_periodo", return_value=([], False)),
        mock.patch.object(alertas_service, "_buscar_repasses_trabalho_pendentes", return_value=([], False)),
        mock.patch.object(alertas_service, "_buscar_manutencao_km", return_value=([], {}, False)),
        mock.patch.object(alertas_service.inbox_service, "contar_inbox_pendentes", return_value=3),
    ):
        # 3 rascunhos Para Aprovar + 2 Avisos ativos = 5 no badge
        assert alertas_service.contar_avisos_ativos(page=page, user_id=UID_USER) == 2
        assert alertas_service.contar_central_notificacoes(page=page, user_id=UID_USER) == 5

        avisos = alertas_service.listar_avisos_ativos(page=page, user_id=UID_USER)
        chave_primeiro = avisos[0].chave_ciclo

        # Dispensar 1 aviso reduz badge imediatamente para 4 (3 + 1)
        alertas_service.dispensar_aviso(page, UID_USER, chave_primeiro)
        assert alertas_service.contar_avisos_ativos(page=page, user_id=UID_USER) == 1
        assert alertas_service.contar_central_notificacoes(page=page, user_id=UID_USER) == 4


def test_servico_anti_cache_poisoning_em_erro_de_fonte():
    with (
        mock.patch.object(alertas_service, "_obter_user_id", return_value=UID_USER),
        mock.patch.object(alertas_service, "_buscar_despesas_pendentes", return_value=([], True)),
        mock.patch.object(alertas_service, "_buscar_faturas_abertas", return_value=([], False)),
        mock.patch.object(alertas_service, "_buscar_demboxes_periodo", return_value=([], False)),
        mock.patch.object(alertas_service, "_buscar_repasses_trabalho_pendentes", return_value=([], False)),
        mock.patch.object(alertas_service, "_buscar_manutencao_km", return_value=([], {}, False)),
    ):
        res = alertas_service.listar_avisos_ativos(user_id=UID_USER)
        assert res == []
        # Cache NÃO pode ter sido salvo com lista vazia após erro
        assert alertas_service._ALERTAS_CACHE["brutos"] is None


# =============================================================================
# 9. AÇÕES RÁPIDAS DIRETAS NOS CARDS DE AVISO
# =============================================================================
def test_executar_acoes_rapidas_diretas():
    # 1) Dar baixa em despesa pendente
    alerta_desp = A.AlertaFinanceiro(
        chave_ciclo="despesa:d1:2026-04-15",
        tipo="despesa_pendente",
        urgencia="hoje",
        prioridade_ord=1,
        titulo="Aluguel",
        subtitulo="Vence hoje",
        valor=1200.0,
        data_ref="2026-04-15",
        dias_restantes=0,
        entidade_id="d1",
        acao_tipo="dar_baixa_despesa",
        acao_payload={"lancamento_id": "d1"},
    )
    with mock.patch.object(alertas_service.db, "atualizar_lancamento") as m_upd:
        ok, msg = alertas_service.executar_acao_rapida_alerta(alerta_desp)
        assert ok is True
        assert "paga" in msg.lower()
        m_upd.assert_called_once()
        args, _ = m_upd.call_args
        assert args[0] == "d1"
        assert args[1]["status"] == "Pago"

    # 2) Pagar provisão de DemBox
    alerta_prov = A.AlertaFinanceiro(
        chave_ciclo="dembox_prov:p1:2026-04-15",
        tipo="dembox_provisao",
        urgencia="hoje",
        prioridade_ord=1,
        titulo="Abastecer Moto",
        subtitulo="Hoje",
        valor=300.0,
        data_ref="2026-04-15",
        dias_restantes=0,
        entidade_id="p1",
        acao_tipo="pagar_provisao_dembox",
        acao_payload={"lancamento_id": "p1", "caixinha_id": "cx-1", "valor": 300.0},
    )
    with mock.patch.object(alertas_service.db, "pagar_provisao_caixinha", return_value={"sucesso": True}) as m_prov:
        ok, _ = alertas_service.executar_acao_rapida_alerta(alerta_prov)
        assert ok is True
        m_prov.assert_called_once()

    # 3) Confirmar repasse de trabalho (Card #3)
    alerta_rep = A.AlertaFinanceiro(
        chave_ciclo="repasse:r1:2026-04-15",
        tipo="repasse_trabalho",
        urgencia="hoje",
        prioridade_ord=1,
        titulo="Repasse iFood",
        subtitulo="Hoje",
        valor=280.0,
        data_ref="2026-04-15",
        dias_restantes=0,
        entidade_id="r1",
        acao_tipo="confirmar_repasse",
        acao_payload={"lancamento_id": "r1", "perfil_trabalho_id": "pt-1", "conta_id": "cta-1"},
    )
    with mock.patch.object(alertas_service.trabalho_service, "confirmar_repasse_trabalho", return_value={"ok": True}) as m_rep:
        ok, _ = alertas_service.executar_acao_rapida_alerta(alerta_rep)
        assert ok is True
        m_rep.assert_called_once()

    # 4) Registrar manutenção preventiva por KM
    alerta_km = A.AlertaFinanceiro(
        chave_ciclo="manut_km:pt-1:5000:1000",
        tipo="manutencao_km",
        urgencia="critico",
        prioridade_ord=0,
        titulo="Manutenção · Moto",
        subtitulo="Limite atingido",
        valor=None,
        data_ref="2026-04-15",
        dias_restantes=-1,
        entidade_id="pt-1",
        acao_tipo="registrar_manutencao_km",
        acao_payload={"perfil_trabalho_id": "pt-1", "km_atual": 6050.0},
    )
    with mock.patch.object(alertas_service.trabalho_service, "salvar_campos_extras_perfil", return_value={}) as m_km:
        ok, _ = alertas_service.executar_acao_rapida_alerta(alerta_km)
        assert ok is True
        m_km.assert_called_once_with("pt-1", {"manutencao_ultimo_km": 6050.0})

    # 5) Cobrir DemBox negativo via conta
    alerta_neg = A.AlertaFinanceiro(
        chave_ciclo="dembox_neg:cx-1:2026-04",
        tipo="dembox_negativo",
        urgencia="critico",
        prioridade_ord=0,
        titulo="DemBox Moto no negativo",
        subtitulo="Saldo negativo",
        valor=180.0,
        data_ref="2026-04-15",
        dias_restantes=-1,
        entidade_id="cx-1",
        acao_tipo="cobrir_dembox",
        acao_payload={"caixinha_id": "cx-1", "valor_deficit": 180.0, "origem_tipo": "conta", "conta_id": "cta-1"},
    )
    with mock.patch.object(alertas_service.db, "cobrir_saldo_dembox", return_value={"sucesso": True}) as m_cob:
        ok, _ = alertas_service.executar_acao_rapida_alerta(alerta_neg)
        assert ok is True
        m_cob.assert_called_once()
