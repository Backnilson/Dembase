"""
Testes automatizados para:
1. DatePickerField (formato brasileiro DD/MM/YYYY, abertura do calendário, atalhos Ontem/Hoje, atualização).
2. Auditoria estática em views/: nenhum TextField exibindo isoformat() / YYYY-MM-DD cru.
3. Troca de fatura na edição de lançamento de cartão (incluindo Ajuste de Fatura):
   - Resolve UUID real quando fatura é futura_M_A;
   - Atualiza fatura_id + data_vencimento + status;
   - Chama recalcular_totais_faturas APÓS atualizar_lancamento (origem e destino);
   - listar_faturas_opcoes_cartao não duplica nomes de meses de anos diferentes.
"""
from __future__ import annotations

import pathlib
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import pytest


def test_date_picker_field_formato_br_e_selecao():
    from views.widgets.date_picker_field import DatePickerField

    page = MagicMock()
    page.show_dialog = MagicMock()
    recebidas: list[date] = []

    campo = DatePickerField(
        page=page,
        label="Data do Pagamento",
        data_inicial=date(2026, 12, 1),
        on_change=lambda d: recebidas.append(d),
        mostrar_atalhos=True,
        atalhos=("ontem", "hoje"),
    )

    # Deve exibir 01/12/2026 e NUNCA 2026-12-01
    assert campo.txt_data_br.value == "01/12/2026"
    assert campo.br_value == "01/12/2026"
    assert campo.iso_value == "2026-12-01"
    assert campo.value == "2026-12-01"

    # Clique no card abre o seletor modal de calendário
    with patch("views.widgets.date_picker_field.abrir_seletor_data_modal") as mock_modal:
        campo.card_campo.on_click(None)
        mock_modal.assert_called_once()
        cb = mock_modal.call_args.kwargs["on_select"]
        cb(date(2026, 11, 30))

    assert campo.txt_data_br.value == "30/11/2026"
    assert campo.br_value == "30/11/2026"
    assert campo.iso_value == "2026-11-30"
    assert recebidas == [date(2026, 11, 30)]

    # Atalhos rápidos (Ontem | Hoje | Escolher data)
    assert len(campo.row_atalhos.controls) == 3
    campo.definir_data(date.today() - timedelta(days=1), emitir=True)
    assert campo.data_selecionada == date.today() - timedelta(days=1)


def test_auditoria_nenhum_textfield_com_isoformat_em_views():
    """Garante que nenhum TextField em views/ exibe data ISO (YYYY-MM-DD) crua."""
    import ast

    raiz = pathlib.Path(__file__).parent / "views"
    violacoes = []
    for arq in sorted(raiz.rglob("*.py")):
        src = arq.read_text(encoding="utf-8", errors="ignore")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                nome = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                if nome == "TextField":
                    seg = ast.get_source_segment(src, node) or ""
                    if ".isoformat()" in seg:
                        violacoes.append(f"{arq.relative_to(raiz)}:{node.lineno}")
    assert violacoes == [], f"TextFields exibindo ISO cru encontrados: {violacoes}"


def test_listar_faturas_opcoes_cartao_sem_meses_duplicados():
    import services.supabase_client as db

    with patch.object(db, "listar_faturas", return_value=[]):
        opcoes = db.listar_faturas_opcoes_cartao("cartao-inter-test")

    assert len(opcoes) == 12
    meses_unicos = {opt["mes"] for opt in opcoes}
    assert len(meses_unicos) == 12, f"Meses duplicados no dropdown de faturas: {opcoes}"


def test_troca_fatura_edicao_recalcula_apos_update_e_atualiza_vencimento():
    """Verifica ordem atômica: atualizar_lancamento -> recalcular_totais_faturas(origem, destino)."""
    from core.lancamento_state import LancamentoFormState
    import views.widgets.lancamento_sheet as ls

    ordem_chamadas: list[tuple[str, object]] = []

    def fake_atualizar(lid, dados):
        ordem_chamadas.append(("atualizar", dict(dados)))
        return MagicMock(data=[dados])

    def fake_recalcular(fats):
        ordem_chamadas.append(("recalcular", list(fats)))
        return {"sucesso": True}

    def fake_obter_fatura(fid):
        if fid == "fat-nov-2026":
            return {"id": "fat-nov-2026", "mes": 11, "ano": 2026, "data_vencimento": "2026-11-30", "status": "aberta"}
        return {"id": "fat-dez-2026", "mes": 12, "ano": 2026, "data_vencimento": "2026-12-30", "status": "aberta"}

    page = MagicMock()
    page.width = 1200
    page.loop = None
    page._dembase_lanc_ts = 0.0
    page.show_dialog = MagicMock()
    page.pop_dialog = MagicMock()
    page.update = MagicMock()

    lanc = {
        "id": "lanc-ajuste-1",
        "tipo": "Despesa",
        "subtipo": "Ajuste de Fatura",
        "forma_movimentacao": "Crédito",
        "descricao": "Ajuste de Fatura",
        "valor": 127.95,
        "data": "2026-12-01",
        "cartao_id": "cartao-inter",
        "fatura_id": "fat-dez-2026",
        "categoria_id": "cat-outros",
        "regra": "Essencial",
        "pote_id": "pote-1",
        "status": "Pendente",
    }

    with (
        patch.object(ls, "LancamentoForm") as mock_form_cls,
        patch.object(ls.db, "obter_fatura_por_id", side_effect=fake_obter_fatura),
        patch.object(ls.db, "atualizar_lancamento", side_effect=fake_atualizar),
        patch.object(ls.db, "recalcular_totais_faturas", side_effect=fake_recalcular),
        patch.object(ls.db, "invalidar_cache"),
        patch.object(ls.db, "aquecer_cache"),
        patch.object(ls.db, "registrar_memoria_evolutiva_lancamento", create=True),
        patch.object(ls, "mostrar_feedback"),
    ):
        form_inst = MagicMock()
        form_inst._obter_conta_id.return_value = None
        form_inst._obter_cartao_id.return_value = "cartao-inter"
        form_inst._obter_caixinha_id.return_value = None
        form_inst._obter_cat_id.return_value = "cat-outros"
        form_inst._obter_subcat_id.return_value = None
        form_inst._potes_cache = []
        form_inst.validar_e_destacar.return_value = True
        mock_form_cls.return_value = form_inst

        ls.abrir_lancamento(page, lancamento=lanc)
        # Captura o state passado ao LancamentoForm e simula o usuário trocando para Nov/2026
        state_usado: LancamentoFormState = mock_form_cls.call_args.args[1]
        assert state_usado.fatura_id_original == "fat-dez-2026"
        state_usado.fatura_id = "fat-nov-2026"
        state_usado.fatura_manual_mes = 11
        state_usado.fatura_manual_ano = 2026

        # Dispara o clique no botão salvar do dialog aberto
        dialog = page.show_dialog.call_args.args[0]
        btn_salvar = dialog.actions[-1]
        btn_salvar.on_click(None)

    assert len(ordem_chamadas) == 2
    assert ordem_chamadas[0][0] == "atualizar"
    dados_salvos = ordem_chamadas[0][1]
    assert dados_salvos["fatura_id"] == "fat-nov-2026"
    assert dados_salvos["data_vencimento"] == "2026-11-30"
    assert dados_salvos["status"] == "Pendente"
    assert ordem_chamadas[1] == ("recalcular", ["fat-dez-2026", "fat-nov-2026"])
