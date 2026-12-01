"""
Testes E2E: Seletor de 6 Potes com R$ Disponível/Excedido, Auto-Ajustável,
Faixa de Resumo, Simulação ao Vivo com Debounce, Zero HTTP e Dark/Light Mode.
"""
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import flet as ft
import core.theme as T
from core.lancamento_state import LancamentoFormState
from core.potes import Pote
from decimal import Decimal
import services.potes_service as potes_svc
import services.supabase_client as db
from views.widgets.lancamento_form import LancamentoForm, _fmt_pct_br


def _extrair_textos(ctrl) -> list[str]:
    out = []
    if isinstance(ctrl, ft.Text) and ctrl.value is not None:
        out.append(str(ctrl.value))
    content = getattr(ctrl, "content", None)
    if content is not None:
        out.extend(_extrair_textos(content))
    for c in getattr(ctrl, "controls", None) or []:
        out.extend(_extrair_textos(c))
    return out


def run_tests():
    potes_mock = [
        Pote(id="p1", posicao=1, nome="Contas Fixas", percentual=Decimal("34.49"), cor="#007AFF"),
        Pote(id="p2", posicao=2, nome="Dia a Dia", percentual=Decimal("15.76"), cor="#FF69B4"),
        Pote(id="p3", posicao=3, nome="Metas", percentual=Decimal("10.00"), cor="#800080"),
        Pote(id="p4", posicao=4, nome="Prazeres", percentual=Decimal("20.00"), cor="#FF7A00"),
        Pote(id="p5", posicao=5, nome="Evolução", percentual=Decimal("4.75"), cor="#FFD60A"),
        Pote(id="p6", posicao=6, nome="Liberdade", percentual=Decimal("15.00"), cor="#6C5CE7"),
    ]

    resumo_nov_2026 = {
        "renda": 5000.0,
        "mes_referencia": 11,
        "ano_referencia": 2026,
        "potes": [
            {"id": "p1", "posicao": 1, "nome": "Contas Fixas", "percentual": 34.49, "previsto": 1524.88, "gasto": 1524.88, "restante": 0.0, "modo_pote": "auto", "tipo_comportamento": "auto_ajustavel"},
            {"id": "p2", "posicao": 2, "nome": "Dia a Dia", "percentual": 15.76, "previsto": 400.00, "gasto": 445.00, "restante": -45.00, "modo_pote": "manual", "tipo_comportamento": "base_mes_anterior"},
            {"id": "p3", "posicao": 3, "nome": "Metas", "percentual": 10.0, "previsto": 200.00, "gasto": 200.00, "restante": 0.0, "modo_pote": "auto", "tipo_comportamento": "auto_ajustavel"},
            {"id": "p4", "posicao": 4, "nome": "Prazeres", "percentual": 20.0, "previsto": 500.00, "gasto": 202.77, "restante": 297.23, "modo_pote": "caixa_livre", "tipo_comportamento": "caixa_livre_prazeres"},
            {"id": "p5", "posicao": 5, "nome": "Evolução", "percentual": 4.75, "previsto": 0.0, "gasto": 0.0, "restante": 0.0, "modo_pote": "auto", "tipo_comportamento": "auto_ajustavel"},
            {"id": "p6", "posicao": 6, "nome": "Liberdade", "percentual": 15.0, "previsto": 750.00, "gasto": 150.00, "restante": 600.00, "modo_pote": "caixa_livre", "tipo_comportamento": "caixa_livre_investimento"},
        ],
    }

    # 1. Formatação brasileira de porcentagens
    assert _fmt_pct_br(34.49) == "34,5%", _fmt_pct_br(34.49)
    assert _fmt_pct_br(15.0) == "15%", _fmt_pct_br(15.0)
    print("[OK] 1. Formatação brasileira de porcentagens validada.")

    # Prepara cache quente (simulando Dashboard já carregado)
    db._CACHE_RAM["potes_resumo"]["2026-11-01_2026-11-30_1150.0"] = {"dados": resumo_nov_2026, "expira_em": 9999999999.0}
    potes_svc.registrar_resumo_potes_ui_mes(2026, 11, resumo_nov_2026)

    http_calls = []

    def _fail_http(*args, **kwargs):
        http_calls.append((args, kwargs))
        raise AssertionError("HTTP extra não permitido ao abrir modal com cache quente!")

    page_mock = SimpleNamespace(width=1200, overlay=[], theme_mode=ft.ThemeMode.DARK)

    with patch.object(db, "listar_contas", return_value=[]), \
         patch.object(db, "listar_cartoes", return_value=[]), \
         patch.object(db, "listar_categorias", return_value=[]), \
         patch.object(db, "listar_membros", return_value=[]), \
         patch.object(db, "listar_caixinhas_opcoes", return_value=[]), \
         patch.object(db, "listar_subcategorias", return_value=[]), \
         patch.object(db, "obter_memoria_lancamentos", return_value=[]), \
         patch.object(potes_svc, "carregar_potes", return_value=potes_mock), \
         patch.object(db, "obter_resumo_potes", side_effect=_fail_http):

        T.aplicar_paleta(True)
        st = LancamentoFormState()
        st.mudar_tipo("Despesa")
        st.data_selecionada = date(2026, 11, 15)
        st.pote_id = "p4"  # Prazeres

        form = LancamentoForm(page=page_mock, state=st)
        assert len(http_calls) == 0, f"Esperava 0 chamadas HTTP, obteve {len(http_calls)}"
        print("[OK] 2. Abertura com cache quente executou 0 requisições HTTP extras.")

        # Verifica textos dos 6 chips
        todos_textos_chips = " | ".join(_extrair_textos(form.wrap_chips_potes))
        assert "Auto · R$ 1.524,88" in todos_textos_chips, todos_textos_chips
        assert "-R$ 45,00" in todos_textos_chips, todos_textos_chips
        assert "+R$ 297,23" in todos_textos_chips, todos_textos_chips
        assert "34,5%" in todos_textos_chips, todos_textos_chips
        assert "34.49%" not in todos_textos_chips, todos_textos_chips
        print("[OK] 3. Chips dos 6 Potes exibem +R$, -R$, Auto · R$ e porcentagens com vírgula.")

        # Seleciona Prazeres (p4) e verifica faixa de resumo
        form._selecionar_pote_chip("p4", manual=True)
        assert form.box_resumo_pote.visible is True
        assert "Nov/2026" in form.lbl_resumo_pote_base.value, form.lbl_resumo_pote_base.value
        assert "+R$ 297,23" in form.lbl_resumo_pote_base.value, form.lbl_resumo_pote_base.value

        # Simulação ao vivo: digita 50,00 sem mutar txt_valor.value
        form.txt_valor.value = "50,00"
        ev = SimpleNamespace(control=form.txt_valor, data="50,00")
        form._ao_mudar_valor(ev)
        assert form.txt_valor.value == "50,00", "txt_valor.value foi mutado no on_change!"
        assert form.lbl_resumo_pote_simulacao.visible is True
        assert "+R$ 247,23" in form.lbl_resumo_pote_simulacao.value, form.lbl_resumo_pote_simulacao.value
        assert form.lbl_resumo_pote_simulacao.color == T.RECEITA

        # Simulação ao vivo estourando limite: digita 309,73 (restante 297,23 -> passará 12,50)
        form.txt_valor.value = "309,73"
        ev2 = SimpleNamespace(control=form.txt_valor, data="309,73")
        form._ao_mudar_valor(ev2)
        assert form.txt_valor.value == "309,73"
        assert "passará R$ 12,50 do limite" in form.lbl_resumo_pote_simulacao.value, form.lbl_resumo_pote_simulacao.value
        assert form.lbl_resumo_pote_simulacao.color == T.ERROR
        print("[OK] 4. Simulação ao vivo (disponível e estouro) validada sem mutar txt_valor.value.")

        # Exceção DemBox (Caixinha) -> neutro no pote
        form._selecionar_forma_chip("Caixinha")
        assert "Neutro no pote" in form.lbl_resumo_pote_simulacao.value, form.lbl_resumo_pote_simulacao.value
        print("[OK] 5. Exceção DemBox (consumo neutro) validada.")

        # Validação Light Mode
        T.aplicar_paleta(False)
        form._selecionar_forma_chip("Pix")
        form._construir_chips_potes()
        assert T.RECEITA == "#00A152"
        assert T.ERROR == "#DC2626"
        assert form.lbl_resumo_pote_simulacao.color == "#DC2626"
        T.aplicar_paleta(True)
        print("[OK] 6. Contraste Dark & Light Mode validado com sucesso.")

    print("\nTODOS OS TESTES DO SELETOR DE 6 POTES E SIMULAÇÃO AO VIVO PASSARAM 100%!")


if __name__ == "__main__":
    run_tests()
