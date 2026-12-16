"""
=============================================================================
Suíte de QA & Verificação — Mobile "DemBoxes" (Dark & Light, Flet 1.0.1)
=============================================================================
Cobre integralmente todos os requisitos obrigatórios:
1. Bottom Nav Lock & Clean Top Bar Mobile:
   - Ordem exata ["Início", "Cartões", "+", "Calendário", "Mais"], `Mais` ativo
     em `/caixinhas`, clique em `Mais` abre o drawer, ZERO Bottom Nav paralela
     ou duplicada dentro de `demboxes_mobile.py`.
   - Top Bar limpa sem hambúrguer, logo real `ft.Image` (`icon-192.png`),
     título `DemBoxes`, botões 32x32 (`border_radius=12`) Olhinho/Tema/Sino,
     perfil, seletor de mês e `+ Novo Box` (`#FFFFFF` no Light Mode).
   - Pull-to-Refresh nativo (`MobilePullToRefresh`) com invalidação de cache
     e ZERO `on_vertical_drag_update`.
2. Hero Card & Subtotals:
   - Soma exata `Total Guardado`, subtotais (`Faturas`, `Mensais`, `Metas`),
     contagem de faturas cobertas e texto/tom da pílula (todas cobertas vs
     parcial vs sem faturas), barra segmentada com `total == 0` sem
     `ZeroDivisionError` e `expand` inteiro >= 1, além dos estados extremos
     (`saldo == 0.0`, `saldo < 0.0`, `saldo > 0.0`) em Dark & Light Mode.
3. Filtro de 4 Abas (`Todos`, `Faturas`, `Mensais`, `Metas`) & Seções:
   - Em `Todos`, renderiza os 3 cabeçalhos com contagens e subtotais exatos e
     oculta automaticamente seções vazias EXCETO `Faturas de Cartão` quando
     existem cartões elegíveis para `"Criar p/ fatura:"`.
   - Filtrar para `Mensais`, `Faturas` ou `Metas` exibe estritamente aquela
     seção e oculta as demais; cores ativas exatas em Dark & Light.
4. CTA Primário Dinâmico no Card Fatura:
   - Renderiza `Pagar Fatura` quando `guardado >= fatura > 0` e `+ Guardar`
     quando `guardado < fatura` ou `fatura == 0`.
5. Menu Rápido `Movimentar ⌄` & Preservação de Todas as Ações Legadas:
   - `Movimentar ⌄` expõe `+ Guardar`, `↩ Retirar`, `⇄ Mover p/ outro Box`,
     `Pagar Fatura` (Fatura) e `✓ Abater`, `↩ Retirar`, `⇄ Mover p/ outro Box`
     (Dívida) / `↩ Retirar`, `⇄ Mover p/ outro Box` (Meta).
   - Todas as ações legadas (`+ Abastecer`, `- Gastar`, `Raio-X`, `Parcelas`,
     `Criar DemBox Fatura`, `Editar`, `Excluir`, `Histórico`, `+ Novo Box`,
     `Mover`, `Retirar`, `Pagar Fatura`, `Abater`) existem e acionam seus
     callbacks reais na camada mobile e na view integrada `caixinhas_view`.
   - Nomes canônicos dos 6 Potes (NUNCA `"6 Potes"` ou `"Pote Vinculado"`),
     máximo 2 botões de ação por card (`height=38`, `border_radius=12`), ZERO
     `"Ciclo mensal ativo"`.
6. Modo Privacidade (Olhinho):
   - Mascara TODOS os valores monetários como `R$ •••` no Hero, subtotais,
     cards, badges e BottomSheet `Movimentar ⌄`, inclusive via toggle no botão
     Olhinho da Top Bar Mobile integrada.
7. Validador Recursivo Anti-Gray-Box (Flet 1.0.1 / Flutter):
   - Percorre a árvore COMPLETA em Dark & Light Mode para dataset rico,
     vazio, skeleton e valores extremos (`0.0`, negativo, positivo, >100%
     clamping), validando as 5 regras Anti-Gray-Box + `height` finito em `Row`
     horizontal rolável + `padding_bottom >= 100` + ZERO `on_vertical_drag_update`
     + ZERO literais hex de 8 dígitos.
8. Não-Regressão Desktop:
   - `width >= 1024px` (`1024px` e `1280px`) em `caixinhas_view.py` continua
     renderizando Desktop DemBoxes sem acionar o redesign Mobile.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace as _dc_replace
from datetime import date, timedelta
import math
import pathlib
import re
from typing import Any

import flet as ft
import pytest

from core import dembox_fatura as DF
from core import demboxes_mobile_logic as dml
from core import router
from core import storage
from core import theme as T
from views import caixinhas_view as cx_view
from views.widgets import demboxes_mobile as dm
from views.widgets.mobile_pull_to_refresh import MobilePullToRefresh


# =============================================================================
# INFRAESTRUTURA DE TESTE (DUMMY PAGE / SESSION, TRAVESSIA & ANTI-GRAY-BOX)
# =============================================================================

class _DummySession:
    def __init__(self) -> None:
        self._store: dict[str, Any] = {}

    @property
    def store(self):
        return self

    def get(self, key: str, default=None):
        return self._store.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value

    def remove(self, key: str) -> None:
        self._store.pop(key, None)


class _DummyPage:
    def __init__(
        self,
        *,
        width: float = 390.0,
        height: float = 844.0,
        is_dark: bool = True,
        route: str = "/caixinhas",
    ) -> None:
        self.web = True
        self.width = width
        self.height = height
        self.platform = ft.PagePlatform.ANDROID if width < 768 else ft.PagePlatform.WINDOWS
        self.route = route
        self.theme_mode = ft.ThemeMode.DARK if is_dark else ft.ThemeMode.LIGHT
        self.session = _DummySession()
        self.session.set("preferencia_tema", "dark" if is_dark else "light")
        self.overlay: list[Any] = []
        self.views: list[Any] = []
        self.services: list[Any] = []
        self.loop = None
        self.on_resize = None
        self.update_calls = 0

    def update(self) -> None:
        self.update_calls += 1

    def show_dialog(self, dlg: Any) -> None:
        dlg.open = True
        self.overlay.append(dlg)

    def pop_dialog(self) -> None:
        if self.overlay:
            dlg = self.overlay.pop()
            try:
                dlg.open = False
            except Exception:
                pass


def _percorrer(ctrl: Any):
    if ctrl is None:
        return
    yield ctrl
    for attr in (
        "content",
        "title",
        "subtitle",
        "leading",
        "trailing",
        "bottom_appbar",
        "floating_action_button",
    ):
        filho = getattr(ctrl, attr, None)
        if isinstance(filho, ft.Control):
            yield from _percorrer(filho)
    for attr_list in ("controls", "actions", "items"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    yield from _percorrer(c)


def _extrair_textos(ctrl: Any) -> list[str]:
    achados: list[str] = []
    if ctrl is None:
        return achados
    if isinstance(ctrl, ft.Text) and ctrl.value is not None:
        achados.append(str(ctrl.value))
    content = getattr(ctrl, "content", None)
    if content is not None:
        if isinstance(content, str):
            achados.append(content)
        elif isinstance(content, ft.Control):
            achados.extend(_extrair_textos(content))
    for attr in ("title", "subtitle"):
        sub = getattr(ctrl, attr, None)
        if isinstance(sub, ft.Control):
            achados.extend(_extrair_textos(sub))
    for attr_list in ("controls", "actions", "items"):
        lista = getattr(ctrl, attr_list, None)
        if isinstance(lista, (list, tuple)):
            for c in lista:
                if isinstance(c, ft.Control):
                    achados.extend(_extrair_textos(c))
    return achados


def _encontrar_por_data(raiz: Any, data_id: str):
    for c in _percorrer(raiz):
        if getattr(c, "data", None) == data_id:
            return c
    return None


def _disparar_click(ctrl: Any, evento: Any = None):
    assert ctrl is not None, "Controle alvo é None!"
    handler = getattr(ctrl, "on_click", None)
    assert callable(handler), (
        f"Controle {type(ctrl).__name__}(data={getattr(ctrl, 'data', None)!r}) não tem on_click!"
    )
    res = handler(evento)
    if asyncio.iscoroutine(res):
        return asyncio.run(res)
    return res


def _extrair_slots_bottom_nav(view: ft.View) -> list[str]:
    assert view.bottom_appbar is not None
    row = view.bottom_appbar.content
    assert isinstance(row, ft.Row)
    slots: list[str] = []
    for ctrl in row.controls:
        data = getattr(ctrl, "data", None)
        if data is None and isinstance(ctrl, ft.Container) and getattr(ctrl, "width", None) == 56:
            slots.append("+")
        else:
            txts = [c.value for c in _percorrer(ctrl) if isinstance(c, ft.Text) and c.value]
            slots.append(str(txts[0]) if txts else str(data))
    return slots


def _aba_esta_ativa(tab_ctrl: ft.Control, *, is_dark: bool) -> bool:
    tk = T.obter_tokens_tema("dark" if is_dark else "light")
    icones = [c for c in _percorrer(tab_ctrl) if isinstance(c, ft.Icon)]
    assert len(icones) == 1
    return str(icones[0].color).upper() == str(tk["PRIMARY"]).upper()


_SCROLL_MODES_ATIVOS = (
    ft.ScrollMode.AUTO,
    ft.ScrollMode.ADAPTIVE,
    ft.ScrollMode.ALWAYS,
    ft.ScrollMode.HIDDEN,
    "auto",
    "adaptive",
    "always",
    "hidden",
)


def _expand_esta_ativo(ctrl: Any) -> bool:
    exp = getattr(ctrl, "expand", None)
    if isinstance(exp, bool):
        return exp
    if isinstance(exp, (int, float)):
        return True
    return False


def _validar_padding(pad_val: Any, caminho: str) -> None:
    if pad_val is None:
        return
    if isinstance(pad_val, (int, float)) and not isinstance(pad_val, bool):
        if not math.isfinite(pad_val) or pad_val < 0:
            raise AssertionError(f"padding inválido ({pad_val!r}) em {caminho}")
        return
    for lado in ("left", "right", "top", "bottom"):
        v = getattr(pad_val, lado, None)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            if not math.isfinite(v) or v < 0:
                raise AssertionError(f"padding.{lado} inválido ({v!r}) em {caminho}")


def _auditar_anti_gray_box(
    root: ft.Control,
    caminho: str = "root",
    *,
    ancestral_scroll_vertical: bool = False,
) -> None:
    """
    Validador recursivo estrito Flet 1.0.1 / Flutter baseado em regras_dembase.md:
    1) ZERO `expand` dentro de `Row(wrap=True)` / `Column(wrap=True)`.
    2) ZERO `expand` em filhos diretos de `Row`/`Column` com `scroll` ativo e
       ZERO `expand=True` vertical em `Column` dentro de ancestral rolável.
    3) `height` finito e positivo obrigatório em `Row` horizontal rolável e em
       `ListView`/`GridView` dentro de ancestral com scroll vertical.
    4) `expand` numérico estritamente `int >= 1` (nunca `0`, negativo ou `float`).
    5) Dimensões (`width`, `height`, `spacing`, `run_spacing`, `border_radius`,
       `padding`) sempre finitas e não-negativas (`>= 0`).
    6) `ProgressBar.value` estritamente em `[0.0, 1.0]` e finito (ou `None`).
    7) ZERO `None` dentro de `.controls`, `.actions` ou `.items`.
    8) ZERO `on_vertical_drag_update` em toda a árvore.
    """
    if root is None:
        raise AssertionError(f"Controle None em {caminho}")

    nome_cls = type(root).__name__
    caminho_atual = f"{caminho}/{nome_cls}"

    if getattr(root, "on_vertical_drag_update", None) is not None:
        raise AssertionError(f"on_vertical_drag_update proibido em {caminho_atual}")

    exp = getattr(root, "expand", None)
    if exp is not None and not isinstance(exp, bool):
        if isinstance(exp, float):
            raise AssertionError(f"expand float proibido ({exp!r}) em {caminho_atual}")
        if isinstance(exp, int) and exp <= 0:
            raise AssertionError(f"expand numérico <= 0 proibido ({exp!r}) em {caminho_atual}")

    for attr_dim in ("width", "height", "spacing", "run_spacing"):
        val_dim = getattr(root, attr_dim, None)
        if isinstance(val_dim, (int, float)) and not isinstance(val_dim, bool):
            if not math.isfinite(val_dim) or val_dim < 0:
                raise AssertionError(f"{attr_dim} inválido ({val_dim!r}) em {caminho_atual}")

    _validar_padding(getattr(root, "padding", None), caminho_atual)

    br = getattr(root, "border_radius", None)
    if isinstance(br, (int, float)) and not isinstance(br, bool):
        if not math.isfinite(br) or br < 0:
            raise AssertionError(f"border_radius inválido ({br!r}) em {caminho_atual}")

    if isinstance(root, ft.ProgressBar):
        val_pb = getattr(root, "value", None)
        if val_pb is not None:
            if not isinstance(val_pb, (int, float)) or isinstance(val_pb, bool):
                raise AssertionError(f"ProgressBar.value não-numérico ({val_pb!r}) em {caminho_atual}")
            if not math.isfinite(val_pb) or not (0.0 <= float(val_pb) <= 1.0):
                raise AssertionError(f"ProgressBar.value fora de [0.0, 1.0] ({val_pb!r}) em {caminho_atual}")

    if isinstance(root, (ft.ListView, ft.GridView)):
        dim_h = getattr(root, "height", None)
        if ancestral_scroll_vertical:
            if not isinstance(dim_h, (int, float)) or isinstance(dim_h, bool) or not math.isfinite(dim_h) or dim_h <= 0:
                raise AssertionError(
                    f"Unbounded {nome_cls} sem height finito/positivo ({dim_h!r}) dentro de scroll vertical em {caminho_atual}"
                )
        elif dim_h is not None:
            if not isinstance(dim_h, (int, float)) or isinstance(dim_h, bool) or not math.isfinite(dim_h) or dim_h <= 0:
                raise AssertionError(f"{nome_cls}.height inválido ({dim_h!r}) em {caminho_atual}")

    scroll_mode = getattr(root, "scroll", None)
    eh_scroll_ativo = isinstance(root, (ft.Row, ft.Column)) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_row_scroll = isinstance(root, ft.Row) and scroll_mode in _SCROLL_MODES_ATIVOS
    eh_col_scroll = isinstance(root, ft.Column) and scroll_mode in _SCROLL_MODES_ATIVOS
    proximo_scroll_vertical = ancestral_scroll_vertical or eh_col_scroll

    if eh_row_scroll:
        dim_h = getattr(root, "height", None)
        if not isinstance(dim_h, (int, float)) or isinstance(dim_h, bool) or not math.isfinite(dim_h) or dim_h <= 0:
            raise AssertionError(
                f"Row horizontal rolável sem height finito/positivo ({dim_h!r}) em {caminho_atual}"
            )

    filhos = getattr(root, "controls", None)
    if filhos is not None:
        eh_wrap = isinstance(root, (ft.Row, ft.Column)) and bool(getattr(root, "wrap", False))
        for idx, filho in enumerate(filhos):
            if filho is None:
                raise AssertionError(f"None encontrado em .controls[{idx}] de {caminho_atual}")
            exp_filho = getattr(filho, "expand", None)
            exp_ativo = _expand_esta_ativo(filho)
            if eh_wrap and exp_ativo:
                raise AssertionError(
                    f"ParentDataWidget inválido: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(wrap=True) em {caminho_atual}[{idx}]"
                )
            if eh_scroll_ativo and exp_ativo:
                raise AssertionError(
                    f"Unbounded BoxConstraints: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"dentro de {nome_cls}(scroll={scroll_mode!r}) em {caminho_atual}[{idx}]"
                )
            if isinstance(root, ft.Column) and ancestral_scroll_vertical and exp_ativo:
                raise AssertionError(
                    f"Unbounded BoxConstraints vertical: {type(filho).__name__}(expand={exp_filho!r}) "
                    f"em Column filha de ancestral rolável em {caminho_atual}[{idx}]"
                )
            if isinstance(filho, ft.Control):
                _auditar_anti_gray_box(
                    filho,
                    f"{caminho_atual}[{idx}]",
                    ancestral_scroll_vertical=proximo_scroll_vertical,
                )

    for attr_single in (
        "content",
        "title",
        "subtitle",
        "leading",
        "trailing",
        "bottom_appbar",
        "floating_action_button",
    ):
        sub = getattr(root, attr_single, None)
        if isinstance(sub, ft.Control):
            _auditar_anti_gray_box(
                sub,
                f"{caminho_atual}.{attr_single}",
                ancestral_scroll_vertical=proximo_scroll_vertical,
            )

    for attr_list in ("actions", "items"):
        lista_extra = getattr(root, attr_list, None)
        if isinstance(lista_extra, (list, tuple)):
            for idx, item in enumerate(lista_extra):
                if item is None:
                    raise AssertionError(f"None encontrado em .{attr_list}[{idx}] de {caminho_atual}")
                if isinstance(item, ft.Control):
                    _auditar_anti_gray_box(
                        item,
                        f"{caminho_atual}.{attr_list}[{idx}]",
                        ancestral_scroll_vertical=proximo_scroll_vertical,
                    )


# =============================================================================
# FIXTURES REALISTAS (DADOS COMPATÍVEIS COM SUPABASE + STITCH)
# =============================================================================

_REF_HOJE = date(2026, 12, 10)


def _make_potes() -> list[dict[str, Any]]:
    return [
        {"id": "pote-1", "nome": "Contas Fixas", "posicao": 1, "percentual": 55, "cor": "#007AFF"},
        {"id": "pote-2", "nome": "Dia a Dia", "posicao": 2, "percentual": 10, "cor": "#FF69B4"},
        {"id": "pote-3", "nome": "Metas", "posicao": 3, "percentual": 10, "cor": "#800080"},
        {"id": "pote-4", "nome": "Prazeres", "posicao": 4, "percentual": 10, "cor": "#FF7A00"},
        {"id": "pote-5", "nome": "Evolução", "posicao": 5, "percentual": 5, "cor": "#FFD60A"},
        {"id": "pote-6", "nome": "Liberdade", "posicao": 6, "percentual": 10, "cor": "#6C5CE7"},
    ]


def _make_contas() -> list[dict[str, Any]]:
    return [
        {"id": "cta-santander", "nome": "Santander", "saldo_atual": 2500.0, "cor": "#EF4444"},
        {"id": "cta-inter", "nome": "Inter", "saldo_atual": 1200.0, "cor": "#F59E0B"},
    ]


def _make_fatura_box(
    box_id: str,
    cartao_id: str,
    nome: str,
    *,
    fatura_valor: float,
    guardado: float,
    dias_venc: int = 8,
    cor: str = "#3B82F6",
    hoje: date = _REF_HOJE,
    fatura_status: str = "aberta",
    reembolso_pendente: float = 0.0,
) -> dict[str, Any]:
    faturas = []
    if fatura_valor > 0 or fatura_status == "paga":
        faturas.append(
            {
                "id": f"fat-{box_id}",
                "cartao_id": cartao_id,
                "valor_total": fatura_valor,
                "status": fatura_status,
                "data_fechamento": str(hoje - timedelta(days=5)),
                "data_vencimento": str(hoje + timedelta(days=dias_venc)),
                "valor_pago_parcial": 0.0,
            }
        )
    movs = []
    if guardado > 0:
        movs.append(
            {
                "id": f"mov-{box_id}",
                "tipo": "aporte",
                "valor": guardado,
                "status": "efetivado",
                "caixinha_id": box_id,
                "conta_id": "cta-santander",
                "data": str(hoje),
                "descricao": f"Reserva {nome}",
            }
        )
    sit = DF.calcular_situacao(faturas, movs, hoje=hoje)
    if reembolso_pendente > 0:
        sit = _dc_replace(
            sit,
            reembolso_pendente=reembolso_pendente,
            reembolso_pessoas=("Esposa",),
            sua_parte=max(0.0, sit.fatura - reembolso_pendente),
        )
    return {
        "id": box_id,
        "nome": f"Fatura {nome}",
        "tipo_box": "fatura",
        "cartao_id": cartao_id,
        "cor": cor,
        "icone": "credit_card",
        "ativo": True,
        "cartoes": {"id": cartao_id, "nome": nome, "cor": cor, "conta_debito_id": "cta-santander"},
        "faturas": faturas,
        "movimentos": movs,
        "situacao": sit,
    }


def _make_rich_dataset() -> dict[str, Any]:
    """
    Dataset completo realista cobrindo as 3 seções, cartões elegíveis,
    faturas coberta/parcial, caixinhas mensais (com previsto e livre),
    dívida com parcelas e meta acumulativa pura.
    """
    potes = _make_potes()
    contas = _make_contas()

    boxes_fatura = [
        _make_fatura_box(
            "bf-mp",
            "card-mp",
            "Mercado Pago",
            fatura_valor=415.00,
            guardado=415.00,
            dias_venc=8,
            cor="#3B82F6",
        ),
        _make_fatura_box(
            "bf-sant",
            "card-sant",
            "Santander SX",
            fatura_valor=500.00,
            guardado=200.00,
            dias_venc=12,
            cor="#EF4444",
            reembolso_pendente=140.00,
        ),
    ]

    caixinhas = [
        {
            "id": "cx-moto",
            "nome": "Moto",
            "modalidade": "provisao_mensal",
            "icone": "two_wheeler",
            "cor": "#10B981",
            "ativo": True,
            "recorrente": True,
            "pote_id": "pote-2",
            "conta_id": "cta-santander",
            "valor_meta": 400.00,
            "valor_provisionado_periodo": 400.00,
            "saldo_disponivel": 253.79,
            "saldo_atual": 253.79,
            "valor_previsto": 167.54,
            "valor_consumido": 146.21,
            "cobertura": 86.25,
        },
        {
            "id": "cx-aluguel",
            "nome": "Aluguel",
            "modalidade": "provisao_mensal",
            "icone": "home",
            "cor": "#3B82F6",
            "ativo": True,
            "recorrente": True,
            "pote_id": "pote-1",
            "conta_id": "cta-santander",
            "valor_meta": 1150.00,
            "valor_provisionado_periodo": 1150.00,
            "saldo_disponivel": 1150.00,
            "saldo_atual": 1150.00,
            "valor_previsto": 0.0,
            "valor_consumido": 0.0,
        },
        {
            "id": "cx-divida-chefe",
            "nome": "Dívida com a Chefe",
            "modalidade": "divida",
            "icone": "person",
            "cor": "#F59E0B",
            "ativo": True,
            "pote_id": "pote-3",
            "conta_id": "cta-santander",
            "valor_meta": 4750.00,
            "saldo_atual": 350.00,
            "total_guardado": 350.00,
            "total_abatido": 0.0,
            "total_parcelas": 10,
        },
        {
            "id": "cx-meta-viagem",
            "nome": "Viagem Férias",
            "modalidade": "meta",
            "icone": "flag",
            "cor": "#8B5CF6",
            "ativo": True,
            "pote_id": "pote-4",
            "conta_id": "cta-inter",
            "valor_meta": 2000.00,
            "saldo_atual": 500.00,
            "total_guardado": 500.00,
            "total_abatido": 0.0,
        },
    ]

    cartoes_sem_box = [
        {"id": "card-nubank", "nome": "Nubank", "cor": "#8B5CF6", "ativo": True},
        {"id": "card-picpay", "nome": "PicPay", "cor": "#10B981", "ativo": True},
    ]

    # Totais esperados:
    # Faturas = 415.00 + 200.00 = 615.00
    # Mensais = 253.79 + 1150.00 = 1403.79
    # Metas/Dívidas = 350.00 + 500.00 = 850.00
    # Total Guardado = 615.00 + 1403.79 + 850.00 = 2868.79
    return {
        "potes": potes,
        "contas": contas,
        "boxes_fatura": boxes_fatura,
        "caixinhas": caixinhas,
        "cartoes_sem_box": cartoes_sem_box,
    }


def _mock_db_for_caixinhas(monkeypatch, dataset: dict[str, Any]) -> dict[str, Any]:
    """Mocka todas as chamadas de banco/shell para testar `criar_view_caixinhas` sem rede."""
    import services.supabase_client as db
    from services import dashboard_service as dsvc

    calls: dict[str, Any] = {
        "invalidar": [],
        "invalidate_dash": 0,
        "criar_box_fatura": [],
        "obter_resumo": 0,
        "listar_boxes_fatura": 0,
    }

    monkeypatch.setattr(db, "listar_membros", lambda *_a, **_kw: [])
    if hasattr(db, "listar_membros_familia"):
        monkeypatch.setattr(db, "listar_membros_familia", lambda *_a, **_kw: [])
    if hasattr(db, "obter_extrato_caixinha"):
        monkeypatch.setattr(
            db,
            "obter_extrato_caixinha",
            lambda *_a, **_kw: {"lancamentos": [], "resumo": {"entradas": 0.0, "saidas": 0.0, "saldo": 0.0}},
        )
    if hasattr(db, "listar_categorias"):
        monkeypatch.setattr(db, "listar_categorias", lambda *_a, **_kw: [])
    if hasattr(db, "ler_perfil"):
        monkeypatch.setattr(db, "ler_perfil", lambda *_a, **_kw: {"nome": "Denilson"})
    if hasattr(db, "contar_notificacoes_nao_lidas"):
        monkeypatch.setattr(db, "contar_notificacoes_nao_lidas", lambda *_a, **_kw: 3)
    if hasattr(db, "contar_inbox_pendentes"):
        monkeypatch.setattr(db, "contar_inbox_pendentes", lambda *_a, **_kw: 1)

    def _obter_resumo(*_a, **_kw):
        calls["obter_resumo"] += 1
        return {"caixinhas": list(dataset.get("caixinhas") or [])}

    def _listar_bf(*_a, **_kw):
        calls["listar_boxes_fatura"] += 1
        return list(dataset.get("boxes_fatura") or [])

    monkeypatch.setattr(db, "obter_resumo_caixinhas", _obter_resumo)
    monkeypatch.setattr(db, "listar_boxes_fatura", _listar_bf)
    monkeypatch.setattr(
        db,
        "listar_cartoes_sem_box_fatura",
        lambda *_a, **_kw: list(dataset.get("cartoes_sem_box") or []),
    )
    monkeypatch.setattr(db, "listar_potes", lambda *_a, **_kw: list(dataset.get("potes") or []))
    monkeypatch.setattr(db, "listar_contas", lambda *_a, **_kw: list(dataset.get("contas") or []))
    monkeypatch.setattr(db, "invalidar_cache", lambda tipo=None: calls["invalidar"].append(tipo))
    monkeypatch.setattr(
        dsvc,
        "invalidate_dashboard_cache",
        lambda *_a, **_kw: calls.__setitem__("invalidate_dash", calls["invalidate_dash"] + 1),
    )
    monkeypatch.setattr(
        db,
        "criar_box_fatura",
        lambda cartao_id: (calls["criar_box_fatura"].append(cartao_id), {"id": f"bf-{cartao_id}"})[1],
    )
    if hasattr(db, "listar_lancamentos_caixinha"):
        monkeypatch.setattr(db, "listar_lancamentos_caixinha", lambda *_a, **_kw: [])
    if hasattr(db, "obter_cronograma_divida"):
        monkeypatch.setattr(db, "obter_cronograma_divida", lambda *_a, **_kw: {"parcelas": []})

    return calls


# =============================================================================
# 1. BOTTOM NAV LOCK, CLEAN TOP BAR MOBILE & PULL-TO-REFRESH
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_bottom_nav_lock_mais_ativo_e_zero_bottom_nav_paralela(monkeypatch, is_dark):
    ds = _make_rich_dataset()
    calls = _mock_db_for_caixinhas(monkeypatch, ds)

    page = _DummyPage(width=390.0, is_dark=is_dark, route=router.ROTA_CAIXINHAS)
    view = cx_view.criar_view_caixinhas(page)

    # 1) Bottom Nav unificada com ordem EXATA ["Início", "Cartões", "+", "Calendário", "Mais"]
    assert view.bottom_appbar is not None
    assert _extrair_slots_bottom_nav(view) == ["Início", "Cartões", "+", "Calendário", "Mais"]
    assert view.floating_action_button is not None
    assert getattr(view.floating_action_button, "data", None) == "bottom_fab_novo_lancamento"

    # 2) Apenas "Mais" destacado como ativo
    abas = {
        tid: _encontrar_por_data(view.bottom_appbar, tid)
        for tid in ("bottom_tab_início", "bottom_tab_cartões", "bottom_tab_calendário", "bottom_tab_mais")
    }
    assert all(ctrl is not None for ctrl in abas.values())
    assert _aba_esta_ativa(abas["bottom_tab_mais"], is_dark=is_dark) is True
    assert _aba_esta_ativa(abas["bottom_tab_início"], is_dark=is_dark) is False
    assert _aba_esta_ativa(abas["bottom_tab_cartões"], is_dark=is_dark) is False
    assert _aba_esta_ativa(abas["bottom_tab_calendário"], is_dark=is_dark) is False

    # Tocar em "Mais" abre o drawer
    drawer = getattr(view, "_dembase_mobile_drawer", None)
    assert drawer is not None
    abriu = [0]
    drawer.abrir = lambda: abriu.__setitem__(0, abriu[0] + 1)
    _disparar_click(abas["bottom_tab_mais"])
    assert abriu[0] == 1

    # 3) ZERO Bottom Nav paralela/duplicada dentro do corpo de DemBoxes Mobile
    ctrl = getattr(view, "_demboxes_mobile_controller", None)
    assert ctrl is not None
    for c in _percorrer(ctrl.root):
        assert not isinstance(c, ft.BottomAppBar), "BottomAppBar duplicado em demboxes_mobile!"
        assert not isinstance(c, ft.NavigationBar), "NavigationBar paralelo em demboxes_mobile!"
        data_c = str(getattr(c, "data", "") or "")
        assert not data_c.startswith("bottom_tab_"), f"Tab de Bottom Nav duplicada em demboxes_mobile: {data_c}"

    # 4) Top Bar Mobile limpa (sem hambúrguer, logo ft.Image real, DemBoxes, 32x32 radius=12, + Novo Box)
    assert _encontrar_por_data(view, "topbar_btn_menu") is None
    logo = _encontrar_por_data(view, "mobile_topbar_logo")
    assert logo is not None
    logo_img = logo if isinstance(logo, ft.Image) else getattr(logo, "content", None)
    assert isinstance(logo_img, ft.Image)
    assert "icon-192.png" in str(logo_img.src)

    titulo = _encontrar_por_data(view, "mobile_topbar_title")
    assert titulo is not None and titulo.value == "DemBoxes"

    for btn_id in ("mobile_btn_privacidade", "mobile_btn_tema", "topbar_btn_sininho"):
        b = _encontrar_por_data(view, btn_id)
        assert b is not None, f"Botão {btn_id} ausente na Top Bar Mobile"
        assert b.width == 32 and b.height == 32
        assert b.border_radius == 12

    btn_novo = _encontrar_por_data(view, "mobile_btn_novo_box")
    assert btn_novo is not None
    assert "+ Novo Box" in _extrair_textos(btn_novo)
    if not is_dark:
        txt_novo = next(c for c in _percorrer(btn_novo) if isinstance(c, ft.Text))
        assert str(txt_novo.color).upper() == "#FFFFFF"

    # 5) Pull-to-Refresh nativo ativo + invalidação de cache + ZERO on_vertical_drag_update
    ptr = getattr(view, "_dembase_pull_to_refresh", None)
    assert isinstance(ptr, MobilePullToRefresh)
    assert ptr.handle_scroll(
        type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -50.0})()
    ) is True
    assert "caixinhas" in calls["invalidar"]
    assert "faturas" in calls["invalidar"]
    assert calls["invalidate_dash"] >= 1


# =============================================================================
# 2. HERO CARD & SUBTOTAIS (COBERTURA, BARRA SEGMENTADA & ESTADOS EXTREMOS)
# =============================================================================

def test_hero_card_soma_subtotais_pilula_cobertura_e_barra_segmentada():
    ds = _make_rich_dataset()
    snap = dml.build_demboxes_mobile_snapshot(
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        contas=ds["contas"],
        hoje=_REF_HOJE,
    )
    hero = snap.hero

    # Somas exatas
    assert hero.subtotal_faturas == pytest.approx(615.00)
    assert hero.subtotal_mensais == pytest.approx(1403.79)
    assert hero.subtotal_metas == pytest.approx(850.00)
    assert hero.total_guardado == pytest.approx(2868.79)
    assert hero.total_guardado_text == "R$ 2.868,79"
    assert hero.subtotal_faturas_text == "R$ 615"
    assert hero.subtotal_mensais_text == "R$ 1.404"
    assert hero.subtotal_metas_text == "R$ 850"
    assert hero.ativos_count == 6
    assert hero.ativos_label == "6 boxes ativos"

    # 1 de 2 faturas cobertas -> tone warning
    assert hero.faturas_cobertas_count == 1
    assert hero.faturas_total_count == 2
    assert hero.coverage_pill_text == "1 de 2 faturas cobertas"
    assert hero.coverage_pill_tone == "warning"

    # Segmentos proporcionais com flex inteiro >= 1
    assert [s.key for s in hero.segments] == ["faturas", "mensais", "metas"]
    for seg in hero.segments:
        assert isinstance(seg.flex, int) and seg.flex >= 1
        assert 0.0 < seg.ratio <= 1.0
    assert hero.ratio_faturas + hero.ratio_mensais + hero.ratio_metas == pytest.approx(1.0, abs=1e-6)

    # Todas faturas cobertas (plural e singular) -> tone success
    bf_all = [
        _make_fatura_box("f1", "c1", "MP", fatura_valor=300, guardado=300),
        _make_fatura_box("f2", "c2", "SX", fatura_valor=200, guardado=250),
    ]
    snap_all = dml.build_demboxes_mobile_snapshot(boxes_fatura=bf_all, hoje=_REF_HOJE)
    assert snap_all.hero.faturas_cobertas_count == 2
    assert snap_all.hero.faturas_total_count == 2
    assert snap_all.hero.coverage_pill_text == "2 faturas cobertas ✓"
    assert snap_all.hero.coverage_pill_tone == "success"

    snap_one = dml.build_demboxes_mobile_snapshot(boxes_fatura=[bf_all[0]], hoje=_REF_HOJE)
    assert snap_one.hero.coverage_pill_text == "1 fatura coberta ✓"
    assert snap_one.hero.coverage_pill_tone == "success"
    assert snap_one.hero.ativos_label == "1 box ativo"

    # Sem faturas -> fallback neutral
    snap_none = dml.build_demboxes_mobile_snapshot(caixinhas=[ds["caixinhas"][0]], hoje=_REF_HOJE)
    assert snap_none.hero.faturas_total_count == 0
    assert snap_none.hero.coverage_pill_text == "Sem faturas ativas"
    assert snap_none.hero.coverage_pill_tone == "neutral"
    # Somente segmento 'mensais' presente (segmentos zerados omitidos)
    assert [s.key for s in snap_none.hero.segments] == ["mensais"]


@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("estado", ["zero", "negativo", "positivo"])
def test_hero_estados_extremos_e_total_zero_sem_zero_division(is_dark, estado):
    if estado == "zero":
        caixinhas = [
            {
                "id": "m-zero",
                "nome": "Mercado",
                "modalidade": "provisao_mensal",
                "saldo_disponivel": 0.0,
                "valor_meta": 300.0,
            }
        ]
    elif estado == "negativo":
        caixinhas = [
            {
                "id": "m-neg",
                "nome": "Mercado",
                "modalidade": "provisao_mensal",
                "saldo_disponivel": -250.50,
                "valor_meta": 300.0,
            }
        ]
    else:
        caixinhas = [
            {
                "id": "m-pos",
                "nome": "Mercado",
                "modalidade": "provisao_mensal",
                "saldo_disponivel": 420.00,
                "valor_meta": 300.0,
            }
        ]

    snap = dml.build_demboxes_mobile_snapshot(caixinhas=caixinhas, hoje=_REF_HOJE)
    hero = snap.hero

    if estado == "zero":
        assert hero.total_guardado == 0.0
        assert hero.eh_zerado is True
        assert hero.eh_negativo is False
        assert hero.segments == ()
        assert hero.total_guardado_text == "R$ 0,00"
    elif estado == "negativo":
        assert hero.total_guardado == pytest.approx(-250.50)
        assert hero.eh_negativo is True
        assert hero.segments == ()
        assert hero.total_guardado_text == "-R$ 250,50"
    else:
        assert hero.total_guardado == pytest.approx(420.00)
        assert hero.eh_negativo is False
        assert hero.eh_zerado is False
        assert len(hero.segments) == 1
        assert isinstance(hero.segments[0].flex, int) and hero.segments[0].flex >= 1

    card = dm.build_hero_card(hero, is_dark=is_dark)
    _auditar_anti_gray_box(card, f"hero_extremo[dark={is_dark}|estado={estado}]")
    bar = _encontrar_por_data(card, "demboxes_mobile_hero_bar")
    assert bar is not None
    for seg_ctrl in bar.content.controls:
        assert isinstance(seg_ctrl.expand, int) and seg_ctrl.expand >= 1


# =============================================================================
# 3. FILTRO DE 4 ABAS (TODOS, FATURAS, MENSAIS, METAS) & VISIBILIDADE SEÇÕES
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
def test_quatro_abas_filtro_secoes_contagens_subtotais_e_auto_hide(is_dark):
    ds = _make_rich_dataset()
    tabs_trocadas: list[str] = []
    ctrl = dm.construir_demboxes_mobile(
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        contas=ds["contas"],
        is_dark=is_dark,
        reference_date=_REF_HOJE,
        on_tab_change=lambda t: tabs_trocadas.append(t),
    )

    # Em "Todos": 3 seções visíveis com contagens e subtotais exatos
    assert ctrl.state.tab_ativa == "todos"
    assert [s.key for s in ctrl.last_snapshot.visible_sections] == ["faturas", "mensais", "metas"]
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_faturas") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_mensais") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_metas") is not None

    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_count_faturas").content.value == "2"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_subtotal_faturas").value == "R$ 615"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_count_mensais").content.value == "2"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_subtotal_mensais").value == "R$ 1.404"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_count_metas").content.value == "2"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_subtotal_metas").value == "R$ 850"

    # Cor ativa exata na aba "Todos"
    tab_todos = _encontrar_por_data(ctrl.root, "demboxes_mobile_tab_todos")
    expected_bg = "#10B981" if is_dark else "#047857"
    expected_fg = "#052E1E" if is_dark else "#FFFFFF"
    assert str(tab_todos.bgcolor).upper() == expected_bg
    assert str(tab_todos.content.color).upper() == expected_fg

    # Filtrar para "Mensais" -> oculta Faturas e Metas
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_tab_mensais"))
    assert ctrl.state.tab_ativa == "mensais"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_mensais") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_faturas") is None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_metas") is None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_eligible_strip") is None

    # Filtrar para "Faturas" -> exibe apenas Faturas (+ strip elegíveis)
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_tab_faturas"))
    assert ctrl.state.tab_ativa == "faturas"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_faturas") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_eligible_strip") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_mensais") is None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_metas") is None

    # Filtrar para "Metas" -> exibe apenas Metas & Dívidas
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_tab_metas"))
    assert ctrl.state.tab_ativa == "metas"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_metas") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_faturas") is None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_mensais") is None

    assert tabs_trocadas == ["mensais", "faturas", "metas"]


def test_todos_auto_oculta_secoes_vazias_exceto_faturas_com_cartoes_elegiveis():
    # 0 boxes de fatura, 0 metas, 1 mensal, MAS 2 cartões elegíveis para "Criar p/ fatura:"
    ds = _make_rich_dataset()
    ctrl = dm.construir_demboxes_mobile(
        caixinhas=[ds["caixinhas"][0]],  # apenas Moto (mensal)
        boxes_fatura=[],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        contas=ds["contas"],
        reference_date=_REF_HOJE,
    )
    assert [s.key for s in ctrl.last_snapshot.visible_sections] == ["faturas", "mensais"]
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_faturas") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_eligible_strip") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_mensais") is not None
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_section_header_metas") is None

    # Sem boxes de fatura E sem cartões elegíveis -> seção Faturas também é ocultada
    ctrl2 = dm.construir_demboxes_mobile(
        caixinhas=[ds["caixinhas"][0]],
        boxes_fatura=[],
        cartoes_sem_box=[],
        potes=ds["potes"],
        contas=ds["contas"],
        reference_date=_REF_HOJE,
    )
    assert [s.key for s in ctrl2.last_snapshot.visible_sections] == ["mensais"]
    assert _encontrar_por_data(ctrl2.root, "demboxes_mobile_section_header_faturas") is None
    assert _encontrar_por_data(ctrl2.root, "demboxes_mobile_section_header_metas") is None


# =============================================================================
# 4. CTA PRIMÁRIO DINÂMICO NO CARD FATURA (PAGAR FATURA VS + GUARDAR)
# =============================================================================

@pytest.mark.parametrize(
    "fatura_val,guardado_val,esperado_action,esperado_label,esperado_badge",
    [
        (415.00, 415.00, "pagar_fatura", "Pagar Fatura", "● Coberto"),
        (415.00, 600.00, "pagar_fatura", "Pagar Fatura", "● Coberto"),
        (500.00, 200.00, "guardar", "+ Guardar", "Falta R$ 300,00"),
        (500.00, 0.00, "guardar", "+ Guardar", "Falta R$ 500,00"),
        (0.00, 150.00, "guardar", "+ Guardar", "Sem fatura"),
    ],
)
def test_cta_primario_dinamico_card_fatura(
    fatura_val, guardado_val, esperado_action, esperado_label, esperado_badge
):
    box = _make_fatura_box(
        "bf-dyn",
        "card-dyn",
        "Cartão Teste",
        fatura_valor=fatura_val,
        guardado=guardado_val,
    )
    vm = dml.build_fatura_card_vm(box, hoje=_REF_HOJE)
    assert vm.primary_action == esperado_action
    assert vm.primary_label == esperado_label
    assert vm.status_badge_text == esperado_badge
    assert 0.0 <= vm.progress <= 1.0

    emitidas: list[tuple[str, str]] = []
    card = dm.build_fatura_card(
        vm,
        is_dark=True,
        on_action=lambda act, raw: emitidas.append((act, raw["id"])),
    )
    btn_prim = _encontrar_por_data(card, "demboxes_mobile_fatura_primary_bf-dyn")
    assert btn_prim is not None
    assert esperado_label in _extrair_textos(btn_prim)
    _disparar_click(btn_prim)
    assert emitidas == [(esperado_action, "bf-dyn")]


# =============================================================================
# 5. MENU "MOVIMENTAR ⌄", PRESERVAÇÃO DE AÇÕES LEGADAS, POTES CANÔNICOS & MAX 2 BTNS
# =============================================================================

def test_movimentar_bottom_sheet_e_todas_acoes_legadas_no_controller():
    ds = _make_rich_dataset()
    page = _DummyPage(width=390.0, is_dark=True)

    log: list[tuple[str, str, Any]] = []
    ctrl = dm.construir_demboxes_mobile(
        page=page,
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        contas=ds["contas"],
        is_dark=True,
        reference_date=_REF_HOJE,
        on_novo_box=lambda: log.append(("novo_box", "novo_box", None)),
        on_criar_fatura_cartao=lambda c: log.append(("criar_fatura", "criar_fatura", c["id"])),
        on_fatura_action=lambda a, b: log.append(("fatura", a, b["id"])),
        on_mensal_action=lambda a, b: log.append(("mensal", a, b["id"])),
        on_meta_action=lambda a, b: log.append(("meta", a, b["id"])),
    )

    # 1) Tirinha "Criar p/ fatura:" -> clique em "+ Nubank" dispara criar_fatura_cartao
    chip_nu = _encontrar_por_data(ctrl.root, "demboxes_mobile_eligible_chip_card-nubank")
    assert chip_nu is not None
    assert "+ Nubank" in _extrair_textos(chip_nu)
    _disparar_click(chip_nu)
    assert ("criar_fatura", "criar_fatura", "card-nubank") in log

    # 2) Card Fatura -> Movimentar ⌄ abre BottomSheet com as 4 ações (+ Guardar, Retirar, Mover, Pagar Fatura)
    btn_mov_fat = _encontrar_por_data(ctrl.root, "demboxes_mobile_fatura_movimentar_bf-mp")
    _disparar_click(btn_mov_fat)
    sheet_fat = ctrl.last_bottom_sheet
    assert isinstance(sheet_fat, ft.BottomSheet)
    _auditar_anti_gray_box(sheet_fat, "movimentar_sheet_fatura")
    sheet_fat_txts = " | ".join(_extrair_textos(sheet_fat))
    for esperado in ("+ Guardar", "Retirar", "Mover p/ outro Box", "Pagar Fatura"):
        assert esperado in sheet_fat_txts

    for act_k in ("guardar", "retirar", "mover", "pagar_fatura"):
        item = _encontrar_por_data(sheet_fat, f"demboxes_movimentar_action_{act_k}")
        assert item is not None
        _disparar_click(item)
        assert ("fatura", act_k, "bf-mp") in log

    # Menu ••• Fatura -> Editar, Histórico, Excluir
    menu_fat = _encontrar_por_data(ctrl.root, "demboxes_mobile_fatura_menu_bf-mp")
    assert isinstance(menu_fat, ft.PopupMenuButton)
    for act_k in ("editar", "historico", "excluir"):
        mi = _encontrar_por_data(menu_fat, f"demboxes_mobile_fatura_menu_bf-mp_item_{act_k}")
        assert mi is not None
        _disparar_click(mi)
        assert ("fatura", act_k, "bf-mp") in log

    # 3) Card Mensal -> + Abastecer, - Gastar, Raio-X › e Menu ••• (Mover, Editar, Excluir)
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_mensal_abastecer_cx-moto"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_mensal_gastar_cx-moto"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_mensal_raiox_cx-moto"))
    assert ("mensal", "abastecer", "cx-moto") in log
    assert ("mensal", "gastar", "cx-moto") in log
    assert ("mensal", "raio_x", "cx-moto") in log

    menu_men = _encontrar_por_data(ctrl.root, "demboxes_mobile_mensal_menu_cx-moto")
    for act_k in ("mover", "editar", "excluir"):
        mi = _encontrar_por_data(menu_men, f"demboxes_mobile_mensal_menu_cx-moto_item_{act_k}")
        assert mi is not None
        _disparar_click(mi)
        assert ("mensal", act_k, "cx-moto") in log

    # 4) Card Dívida -> + Guardar, Raio-X, Parcelas ›, Movimentar ⌄ (Abater, Retirar, Mover), Menu ••• (Editar, Excluir)
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_meta_guardar_cx-divida-chefe"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_meta_raiox_cx-divida-chefe"))
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_meta_parcelas_cx-divida-chefe"))
    assert ("meta", "guardar", "cx-divida-chefe") in log
    assert ("meta", "raio_x", "cx-divida-chefe") in log
    assert ("meta", "parcelas", "cx-divida-chefe") in log

    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_meta_movimentar_cx-divida-chefe"))
    sheet_div = ctrl.last_bottom_sheet
    assert isinstance(sheet_div, ft.BottomSheet)
    _auditar_anti_gray_box(sheet_div, "movimentar_sheet_divida")
    sheet_div_txts = " | ".join(_extrair_textos(sheet_div))
    for esperado in ("Abater", "Retirar", "Mover p/ outro Box"):
        assert esperado in sheet_div_txts
    for act_k in ("abater", "retirar", "mover"):
        _disparar_click(_encontrar_por_data(sheet_div, f"demboxes_movimentar_action_{act_k}"))
        assert ("meta", act_k, "cx-divida-chefe") in log

    menu_div = _encontrar_por_data(ctrl.root, "demboxes_mobile_meta_menu_cx-divida-chefe")
    for act_k in ("editar", "excluir"):
        _disparar_click(_encontrar_por_data(menu_div, f"demboxes_mobile_meta_menu_cx-divida-chefe_item_{act_k}"))
        assert ("meta", act_k, "cx-divida-chefe") in log

    # 5) Card Meta pura (não dívida) -> Movimentar ⌄ tem Retirar e Mover, SEM Abater; Cancelar fecha limpo
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_meta_movimentar_cx-meta-viagem"))
    sheet_meta = ctrl.last_bottom_sheet
    assert _encontrar_por_data(sheet_meta, "demboxes_movimentar_action_abater") is None
    assert _encontrar_por_data(sheet_meta, "demboxes_movimentar_action_retirar") is not None
    assert _encontrar_por_data(sheet_meta, "demboxes_movimentar_action_mover") is not None
    btn_cancelar = _encontrar_por_data(sheet_meta, "demboxes_movimentar_close")
    assert btn_cancelar is not None
    _disparar_click(btn_cancelar)
    assert sheet_meta.open is False

    # 6) Máximo 2 botões por card (height=38, border_radius=12) e ZERO "Ciclo mensal ativo"
    for row_id in (
        "demboxes_mobile_fatura_actions_bf-mp",
        "demboxes_mobile_fatura_actions_bf-sant",
        "demboxes_mobile_mensal_actions_cx-moto",
        "demboxes_mobile_mensal_actions_cx-aluguel",
        "demboxes_mobile_meta_actions_cx-divida-chefe",
        "demboxes_mobile_meta_actions_cx-meta-viagem",
    ):
        act_row = _encontrar_por_data(ctrl.root, row_id)
        assert isinstance(act_row, ft.Row)
        assert len(act_row.controls) <= 2 and len(act_row.controls) == 2
        for btn in act_row.controls:
            assert btn.height == 38
            assert btn.border_radius == 12

    todos_textos = " | ".join(_extrair_textos(ctrl.root))
    assert "Ciclo mensal ativo" not in todos_textos


def test_potes_canonicos_nunca_exibem_rotulos_proibidos():
    # Mesmo quando o payload traz rótulos proibidos ("6 Potes", "Pote Vinculado") ou pote ausente
    caixinhas_sujas = [
        {
            "id": "m1",
            "nome": "Aluguel",
            "modalidade": "provisao_mensal",
            "pote_nome": "6 Potes",
            "potes": {"nome": "Pote Vinculado"},
            "saldo_disponivel": 500.0,
        },
        {
            "id": "m2",
            "nome": "Moto",
            "modalidade": "provisao_mensal",
            "pote_nome": "Pote Vinculado",
            "saldo_disponivel": 200.0,
        },
        {
            "id": "d1",
            "nome": "Dívida Acordo",
            "modalidade": "divida",
            "pote_nome": "6 Potes",
            "saldo_atual": 100.0,
            "valor_meta": 1000.0,
        },
    ]
    ctrl = dm.construir_demboxes_mobile(caixinhas=caixinhas_sujas, reference_date=_REF_HOJE)
    textos = " | ".join(_extrair_textos(ctrl.root))
    assert "6 Potes" not in textos
    assert "Pote Vinculado" not in textos

    nomes_validos = {v[0] for v in dml.CANONICAL_POTES_BY_POS.values()}
    for c_vm in ctrl.last_snapshot.mensal_cards:
        assert c_vm.pote_nome in nomes_validos
    for c_vm in ctrl.last_snapshot.meta_cards:
        assert c_vm.pote_nome in nomes_validos


def test_acoes_legadas_reais_integradas_em_caixinhas_view_mobile(monkeypatch):
    """
    Valida que clicar em cada ação na view real `criar_view_caixinhas(page)` Mobile
    invoca os modais/handlers reais de `caixinhas_view.py` e invalida caches no DB.
    """
    ds = _make_rich_dataset()
    calls = _mock_db_for_caixinhas(monkeypatch, ds)

    abertos: list[str] = []
    orig_abrir = T.abrir_dialogo

    def _spy_abrir(page, dlg):
        titulo_txt = " ".join(_extrair_textos(getattr(dlg, "title", None)))
        abertos.append(titulo_txt or type(dlg).__name__)
        return orig_abrir(page, dlg)

    monkeypatch.setattr(cx_view, "abrir_dialogo", _spy_abrir)
    monkeypatch.setattr(T, "abrir_dialogo", _spy_abrir)

    # Espiona modais externos delegados (abastecer / cronograma)
    abastecer_calls: list[str] = []
    crono_calls: list[str] = []
    import views.widgets.dembox_abastecer_modal as mod_abast
    import views.widgets.dembox_cronograma_modal as mod_crono

    monkeypatch.setattr(
        mod_abast,
        "abrir_modal_abastecer_dembox",
        lambda *, page, db, cx, on_sucesso=None, data_inicial=None: abastecer_calls.append(cx["id"]),
    )
    monkeypatch.setattr(
        mod_crono,
        "abrir_modal_cronograma_divida",
        lambda *, page, db, cx, on_sucesso=None: crono_calls.append(cx["id"]),
    )

    page = _DummyPage(width=390.0, is_dark=True, route=router.ROTA_CAIXINHAS)
    view = cx_view.criar_view_caixinhas(page)
    actions = view._demboxes_mobile_actions
    ctrl = view._demboxes_mobile_controller

    # 1) "+ Novo Box" na Top Bar abre modal real de criação
    _disparar_click(_encontrar_por_data(view, "mobile_btn_novo_box"))
    assert len(abertos) >= 1

    # 2) Criar DemBox Fatura pela tirinha dispara db.criar_box_fatura + invalida caches
    _disparar_click(_encontrar_por_data(view, "demboxes_mobile_eligible_chip_card-nubank"))
    assert calls["criar_box_fatura"] == ["card-nubank"]
    assert "faturas" in calls["invalidar"] and "caixinhas" in calls["invalidar"]

    # 3) Ações reais de Fatura: guardar, retirar, mover, pagar_fatura, editar, historico, excluir
    bf_mp = ds["boxes_fatura"][0]
    for acao_f in ("guardar", "retirar", "mover", "pagar_fatura", "editar", "historico", "excluir"):
        antes = len(abertos)
        actions["fatura"](acao_f, bf_mp)
        assert len(abertos) > antes, f"Ação de Fatura '{acao_f}' não abriu seu diálogo real!"

    # 4) Ações reais de Mensal: abastecer, gastar, raio_x, mover, editar, excluir
    cx_moto = ds["caixinhas"][0]
    actions["mensal"]("abastecer", cx_moto)
    assert "cx-moto" in abastecer_calls
    for acao_m in ("gastar", "raio_x", "mover", "editar", "excluir"):
        antes = len(abertos)
        actions["mensal"](acao_m, cx_moto)
        assert len(abertos) > antes, f"Ação Mensal '{acao_m}' não abriu seu diálogo real!"

    # 5) Ações reais de Dívida/Meta: guardar, abater, retirar, mover, raio_x, parcelas, editar, excluir
    cx_div = ds["caixinhas"][2]
    actions["meta"]("guardar", cx_div)
    assert "cx-divida-chefe" in abastecer_calls
    actions["meta"]("parcelas", cx_div)
    assert "cx-divida-chefe" in crono_calls
    for acao_d in ("abater", "retirar", "mover", "raio_x", "editar", "excluir"):
        antes = len(abertos)
        actions["meta"](acao_d, cx_div)
        assert len(abertos) > antes, f"Ação Dívida/Meta '{acao_d}' não abriu seu diálogo real!"

    # Confirma que controller continua intacto após todas as interações
    assert ctrl.last_snapshot is not None


# =============================================================================
# 6. MODO PRIVACIDADE (OLHINHO)
# =============================================================================

def test_modo_privacidade_mascara_todos_valores_e_toggle_olhinho(monkeypatch):
    ds = _make_rich_dataset()
    valores_sensiveis = (
        "2.868,79",
        "615",
        "1.404",
        "850",
        "415,00",
        "500,00",
        "200,00",
        "300,00",
        "140,00",
        "253,79",
        "167,54",
        "146,21",
        "86",
        "1.150,00",
        "350,00",
        "4.750,00",
        "4.400,00",
        "2.000,00",
        "1.500,00",
    )

    page_unit = _DummyPage(width=390.0, is_dark=True)
    ctrl = dm.construir_demboxes_mobile(
        page=page_unit,
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        contas=ds["contas"],
        privacidade=True,
        is_dark=True,
        reference_date=_REF_HOJE,
    )

    # Hero e subtotais mascarados
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_hero_total").value == "R$ •••"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_hero_sub_faturas").value == "R$ •••"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_hero_sub_mensais").value == "R$ •••"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_hero_sub_metas").value == "R$ •••"

    # Subtotais de seções mascarados
    for sec_k in ("faturas", "mensais", "metas"):
        assert _encontrar_por_data(ctrl.root, f"demboxes_mobile_section_subtotal_{sec_k}").value == "R$ •••"

    # Cards e badges mascarados
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_fatura_guardado_bf-mp").value == "R$ •••"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_fatura_total_bf-mp").value == "de R$ •••"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_fatura_badge_bf-sant").content.value == "Falta R$ •••"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_mensal_valor_cx-moto").value == "R$ •••"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_mensal_badge_cx-moto").content.value == "Sobra R$ •••"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_meta_guardado_cx-divida-chefe").value == "R$ •••"
    assert _encontrar_por_data(ctrl.root, "demboxes_mobile_meta_alvo_cx-divida-chefe").value == "R$ •••"
    assert "R$ •••" in _encontrar_por_data(ctrl.root, "demboxes_mobile_meta_subtitle_cx-divida-chefe").value

    # BottomSheet Movimentar também respeita privacidade no subtítulo
    _disparar_click(_encontrar_por_data(ctrl.root, "demboxes_mobile_fatura_movimentar_bf-mp"))
    sheet_txts = " | ".join(_extrair_textos(ctrl.last_bottom_sheet))
    assert "R$ •••" in sheet_txts
    assert "415,00" not in sheet_txts

    # ZERO vazamento de valores monetários em toda a árvore
    todos_textos = " | ".join(_extrair_textos(ctrl.root))
    for sens in valores_sensiveis:
        assert sens not in todos_textos, f"Valor sensível {sens!r} vazou com privacidade=True!"

    # Toggle real pelo botão Olhinho na Top Bar Mobile integrada
    _mock_db_for_caixinhas(monkeypatch, ds)
    page_int = _DummyPage(width=390.0, is_dark=True, route=router.ROTA_CAIXINHAS)
    view = cx_view.criar_view_caixinhas(page_int)
    assert storage.obter_modo_privacidade(page_int) is False
    assert _encontrar_por_data(view, "demboxes_mobile_hero_total").value == "R$ 2.868,79"

    btn_olho = _encontrar_por_data(view, "mobile_btn_privacidade")
    assert btn_olho is not None
    _disparar_click(btn_olho)
    assert storage.obter_modo_privacidade(page_int) is True
    assert _encontrar_por_data(view, "demboxes_mobile_hero_total").value == "R$ •••"

    _disparar_click(btn_olho)
    assert storage.obter_modo_privacidade(page_int) is False
    assert _encontrar_por_data(view, "demboxes_mobile_hero_total").value == "R$ 2.868,79"


# =============================================================================
# 7. VALIDADOR RECURSIVO ANTI-GRAY-BOX (DARK & LIGHT, RICO, VAZIO, EXTREMOS)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("tab", ["todos", "faturas", "mensais", "metas"])
@pytest.mark.parametrize("cenario", ["rico", "vazio", "zero", "negativo", "over_budget"])
def test_auditoria_recursiva_anti_gray_box_body_dark_e_light(is_dark, tab, cenario):
    if cenario == "vazio":
        kwargs: dict[str, Any] = {"caixinhas": [], "boxes_fatura": [], "cartoes_sem_box": []}
    elif cenario == "zero":
        kwargs = {
            "caixinhas": [
                {"id": "z1", "nome": "Mercado", "modalidade": "provisao_mensal", "saldo_disponivel": 0.0, "valor_meta": 0.0},
                {"id": "z2", "nome": "Meta Zero", "modalidade": "meta", "saldo_atual": 0.0, "valor_meta": 0.0},
            ],
            "boxes_fatura": [_make_fatura_box("fz", "cz", "ZeroCard", fatura_valor=0.0, guardado=0.0)],
            "cartoes_sem_box": [],
        }
    elif cenario == "negativo":
        kwargs = {
            "caixinhas": [
                {
                    "id": "n1",
                    "nome": "Mercado Estourado",
                    "modalidade": "provisao_mensal",
                    "saldo_disponivel": -320.45,
                    "valor_meta": 300.0,
                    "valor_consumido": 620.45,
                },
                {
                    "id": "n2",
                    "nome": "Dívida Negativa",
                    "modalidade": "divida",
                    "saldo_atual": -100.0,
                    "total_guardado": -100.0,
                    "valor_meta": 1000.0,
                },
            ],
            "boxes_fatura": [
                _make_fatura_box("fn", "cn", "Cartão Risco", fatura_valor=800.0, guardado=0.0, dias_venc=1)
            ],
            "cartoes_sem_box": [{"id": "c-el", "nome": "Inter", "cor": "#F59E0B", "ativo": True}],
        }
    elif cenario == "over_budget":
        kwargs = {
            "caixinhas": [
                {
                    "id": "ov1",
                    "nome": "Moto Turbo",
                    "modalidade": "provisao_mensal",
                    "saldo_disponivel": 1500.0,
                    "valor_meta": 400.0,
                    "valor_provisionado_periodo": 400.0,
                },
                {
                    "id": "ov2",
                    "nome": "Meta Superada",
                    "modalidade": "meta",
                    "saldo_atual": 5000.0,
                    "total_guardado": 5000.0,
                    "valor_meta": 1000.0,
                },
            ],
            "boxes_fatura": [
                _make_fatura_box("fov", "cov", "OverCard", fatura_valor=200.0, guardado=900.0, dias_venc=15)
            ],
            "cartoes_sem_box": [],
        }
    else:
        ds = _make_rich_dataset()
        kwargs = {
            "caixinhas": ds["caixinhas"],
            "boxes_fatura": ds["boxes_fatura"],
            "cartoes_sem_box": ds["cartoes_sem_box"],
            "potes": ds["potes"],
            "contas": ds["contas"],
        }

    body = dm.build_demboxes_mobile_body(
        **kwargs,
        tab_ativa=tab,
        is_dark=is_dark,
        reference_date=_REF_HOJE,
    )

    # Envolve em Column rolável simulando o container real do shell_view
    wrapper_scroll = ft.Column(scroll=ft.ScrollMode.AUTO, controls=[body])
    _auditar_anti_gray_box(
        wrapper_scroll,
        f"demboxes_mobile[dark={is_dark}|tab={tab}|cenario={cenario}]",
    )

    # Garante ProgressBars estritamente clamped em [0.0, 1.0] mesmo em over_budget (>100%)
    for pb in (c for c in _percorrer(body) if isinstance(c, ft.ProgressBar)):
        assert pb.value is None or (0.0 <= float(pb.value) <= 1.0)


@pytest.mark.parametrize("is_dark", [True, False])
def test_auditoria_anti_gray_box_view_completa_padding_bottom_skeleton_e_zero_hex8(
    monkeypatch, is_dark
):
    ds = _make_rich_dataset()
    _mock_db_for_caixinhas(monkeypatch, ds)

    page = _DummyPage(width=390.0, is_dark=is_dark, route=router.ROTA_CAIXINHAS)
    view = cx_view.criar_view_caixinhas(page)

    # 1) Árvore completa da ft.View (controles + bottom_appbar + FAB)
    for rc in view.controls:
        _auditar_anti_gray_box(rc, f"view_demboxes_mobile[dark={is_dark}]")
    assert view.bottom_appbar is not None
    _auditar_anti_gray_box(view.bottom_appbar, f"view_demboxes_mobile_nav[dark={is_dark}]")
    if view.floating_action_button is not None:
        _auditar_anti_gray_box(view.floating_action_button, f"view_demboxes_mobile_fab[dark={is_dark}]")

    # 2) padding_bottom >= 100px (garante último card acima da Bottom Nav / FAB)
    alturas_spacer = [
        float(c.height)
        for c in _percorrer(view)
        if isinstance(c, ft.Container)
        and getattr(c, "height", None) is not None
        and getattr(c, "content", None) is None
        and getattr(c, "bgcolor", None) is None
    ]
    assert sum(h for h in alturas_spacer if h >= 16) >= 100.0

    # 3) Skeleton loading também passa 100% no Anti-Gray-Box
    ctrl_skel = dm.construir_demboxes_mobile(is_dark=is_dark)
    ctrl_skel.set_loading(True, atualizar_ui=False)
    _auditar_anti_gray_box(
        ft.Column(scroll=ft.ScrollMode.AUTO, controls=[ctrl_skel.root]),
        f"demboxes_mobile_skeleton[dark={is_dark}]",
    )

    # 4) ZERO literais hex de 8 dígitos nos módulos novos
    root_dir = pathlib.Path(__file__).resolve().parent.parent
    pat_hex8 = re.compile(r'["\']#[0-9a-fA-F]{8}["\']')
    for arq in (
        root_dir / "core" / "demboxes_mobile_logic.py",
        root_dir / "views" / "widgets" / "demboxes_mobile.py",
    ):
        for lineno, line in enumerate(arq.read_text(encoding="utf-8").splitlines(), 1):
            assert not pat_hex8.search(line), f"Hex 8 dígitos em {arq.name}:{lineno}: {line.strip()}"


# =============================================================================
# 8. NÃO-REGRESSÃO DESKTOP (WIDTH >= 1024PX) E BREAKPOINT MOBILE (< 1024PX)
# =============================================================================

@pytest.mark.parametrize("is_dark", [True, False])
@pytest.mark.parametrize("width", [1024.0, 1280.0])
def test_desktop_width_1024_ou_mais_nao_invoca_redesign_mobile(monkeypatch, is_dark, width):
    ds = _make_rich_dataset()
    _mock_db_for_caixinhas(monkeypatch, ds)

    page_d = _DummyPage(width=width, height=800.0, is_dark=is_dark, route=router.ROTA_CAIXINHAS)
    view_d = cx_view.criar_view_caixinhas(page_d)

    # Desktop NÃO usa controller mobile, NÃO tem bottom_appbar, NÃO tem PTR mobile
    assert getattr(view_d, "_demboxes_mobile_controller", None) is None
    assert _encontrar_por_data(view_d, "demboxes_mobile_root") is None
    assert view_d.bottom_appbar is None
    assert getattr(view_d, "_dembase_pull_to_refresh", None) is None

    # Desktop usa o novo controller dedicado Desktop (sem cabeçalho duplicado "Meus DemBoxes")
    assert getattr(view_d, "_demboxes_desktop_controller", None) is not None
    assert _encontrar_por_data(view_d, "demboxes_desktop_root") is not None
    textos_d = " | ".join(_extrair_textos(view_d))
    assert "Meus DemBoxes" not in textos_d
    assert "DemBoxes" in textos_d
    assert "DemBase" in textos_d
    for rc in view_d.controls:
        _auditar_anti_gray_box(rc, f"view_demboxes_desktop[dark={is_dark}|w={width}]")


@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_polish_chips_escuros_padding_simetrico_e_datas_sem_truncamento(is_dark):
    """
    Valida os 3 micro-ajustes cirúrgicos do DemBoxes Mobile:
    1) Chip escuro (ex.: Samsung #000000 / #111827) com contraste WCAG >= 4.5 e
       respiro direito na Row rolável de altura finita 36px.
    2) Padding horizontal simétrico (left == right > 0) nos 3 cabeçalhos de seção
       para impedir corte do subtotal `R$ 0` em `Metas & Dívidas`.
    3) Subtítulo compacto de vencimento (`Vence DD/MM · em Xd`) e metadados em 1 linha
       com largura total disponível sem corte.
    """
    ds = _make_rich_dataset()
    ds["cartoes_sem_box"] = [
        {"id": "card-nubank", "nome": "Nubank", "cor": "#8B5CF6", "ativo": True},
        {"id": "card-samsung", "nome": "Samsung", "cor": "#000000", "ativo": True},
        {"id": "card-sant-visa", "nome": "Santander Visa", "cor": "#EF4444", "ativo": True},
    ]

    ctrl = dm.construir_demboxes_mobile(
        caixinhas=ds["caixinhas"],
        boxes_fatura=ds["boxes_fatura"],
        cartoes_sem_box=ds["cartoes_sem_box"],
        potes=ds["potes"],
        contas=ds["contas"],
        is_dark=is_dark,
        reference_date=_REF_HOJE,
    )

    # 1) Contraste seguro no chip Samsung (#000000) e respiro direito na trilha horizontal
    chip_samsung = _encontrar_por_data(ctrl.root, "demboxes_mobile_eligible_chip_card-samsung")
    assert chip_samsung is not None
    txt_samsung = next(c for c in _percorrer(chip_samsung) if isinstance(c, ft.Text))
    superficie = "#141B26" if is_dark else "#FFFFFF"
    assert dml.contrast_ratio(str(txt_samsung.color), superficie) >= 4.5
    if is_dark:
        assert str(txt_samsung.color).upper() != "#000000"

    scroll_row = _encontrar_por_data(ctrl.root, "demboxes_mobile_eligible_scroll_row")
    assert scroll_row is not None and scroll_row.height == 36
    assert scroll_row.scroll == ft.ScrollMode.HIDDEN
    # Último filho é o spacer de respiro direito
    assert isinstance(scroll_row.controls[-1], ft.Container) and scroll_row.controls[-1].width == 8

    # 2) Padding simétrico idêntico nos 3 cabeçalhos de seção (Faturas, Mensais, Metas)
    paddings_h = []
    for sec_key in ("faturas", "mensais", "metas"):
        hdr = _encontrar_por_data(ctrl.root, f"demboxes_mobile_section_header_{sec_key}")
        assert hdr is not None
        assert hdr.padding.left == hdr.padding.right and hdr.padding.right >= 4
        paddings_h.append((hdr.padding.left, hdr.padding.right))
    assert len(set(paddings_h)) == 1

    # 3) Formato completo de data sem truncamento em Faturas ("Vence DD/MM · em Xd")
    sub_mp = _encontrar_por_data(ctrl.root, "demboxes_mobile_fatura_subtitle_bf-mp")
    assert sub_mp is not None
    assert sub_mp.value == "Vence 18/12 · em 8d"
    assert sub_mp.size <= 11.5

    meta_moto = _encontrar_por_data(ctrl.root, "demboxes_mobile_mensal_meta_cx-moto")
    assert meta_moto is not None
    assert meta_moto.value == "Mensal · Dia a Dia · Santander"
    assert meta_moto.size <= 11.5

    _auditar_anti_gray_box(
        ft.Column(scroll=ft.ScrollMode.AUTO, controls=[ctrl.root]),
        f"mobile_polish[dark={is_dark}]",
    )


@pytest.mark.parametrize("is_dark", [True, False])
def test_mobile_scroll_hidden_padding_interno_e_bottom_nav_intacta(monkeypatch, is_dark):
    """
    Valida a correção da barra de rolagem sobreposta no DemBoxes Mobile (Dark & Light):
    - O container rolável principal usa `ft.ScrollMode.HIDDEN` (sem barra cinza por cima
      dos subtotais `R$ 1.404` / `R$ 0`) com Pull-to-Refresh ainda ativo.
    - O padding horizontal (`left=16, right=16`) está DENTRO do conteúdo rolável
      (`demboxes_mobile_scroll_padding`) e não no container externo (`padding=0`).
    - Os 3 cabeçalhos de seção mantêm respiro lateral simétrico (`horizontal=4`)
      e a Bottom Nav preserva a ordem exata `["Início", "Cartões", "+", "Calendário", "Mais"]`.
    """
    ds = _make_rich_dataset()
    calls = _mock_db_for_caixinhas(monkeypatch, ds)

    page = _DummyPage(width=390.0, height=844.0, is_dark=is_dark, route=router.ROTA_CAIXINHAS)
    view = cx_view.criar_view_caixinhas(page)

    # 1) Trava da Bottom Nav intacta
    assert _extrair_slots_bottom_nav(view) == ["Início", "Cartões", "+", "Calendário", "Mais"]

    # 2) Container rolável principal com ScrollMode.HIDDEN + Pull-to-Refresh intacto
    col_raiz = view.controls[0]
    assert isinstance(col_raiz, ft.Column)
    area_conteudo = col_raiz.controls[-1]
    assert isinstance(area_conteudo, ft.Container)
    assert area_conteudo.padding == ft.Padding(0, 0, 0, 0)

    scroll_col = area_conteudo.content
    assert isinstance(scroll_col, ft.Column)
    assert scroll_col.scroll == ft.ScrollMode.HIDDEN

    # Padding horizontal (16px) aplicado DENTRO do controle rolável
    inner_pad = _encontrar_por_data(scroll_col, "demboxes_mobile_scroll_padding")
    assert isinstance(inner_pad, ft.Container)
    assert inner_pad.padding.left == 16 and inner_pad.padding.right == 16

    # Pull-to-Refresh continua conectado sem reativar ScrollMode.AUTO
    ptr = getattr(view, "_dembase_pull_to_refresh", None)
    assert isinstance(ptr, MobilePullToRefresh)
    assert scroll_col.on_scroll is not None
    assert scroll_col.scroll == ft.ScrollMode.HIDDEN
    assert ptr.handle_scroll(
        type("SE", (), {"event_type": "overscroll", "pixels": 0.0, "overscroll": -50.0})()
    ) is True
    assert "caixinhas" in calls["invalidar"]

    # 3) Respiro lateral simétrico nos 3 cabeçalhos de seção + Anti-Gray-Box completo
    for sec_key in ("faturas", "mensais", "metas"):
        hdr = _encontrar_por_data(view, f"demboxes_mobile_section_header_{sec_key}")
        assert hdr is not None
        assert hdr.padding.left == 4 and hdr.padding.right == 4
        sub_txt = _encontrar_por_data(hdr, f"demboxes_mobile_section_subtotal_{sec_key}")
        assert isinstance(sub_txt, ft.Text) and sub_txt.no_wrap is True

    for rc in view.controls:
        _auditar_anti_gray_box(rc, f"mobile_scroll_hidden[dark={is_dark}]")


def test_mobile_breakpoint_1023px_ativa_redesign_mobile(monkeypatch):
    ds = _make_rich_dataset()
    _mock_db_for_caixinhas(monkeypatch, ds)

    page_t = _DummyPage(width=1023.0, height=844.0, is_dark=True, route=router.ROTA_CAIXINHAS)
    view_t = cx_view.criar_view_caixinhas(page_t)
    assert getattr(view_t, "_demboxes_mobile_controller", None) is not None
    assert _encontrar_por_data(view_t, "demboxes_mobile_root") is not None
    assert _extrair_slots_bottom_nav(view_t) == ["Início", "Cartões", "+", "Calendário", "Mais"]


def test_resiliencia_nan_inf_e_sem_perda_de_boxes_misto():
    """Garante clamping seguro para NaN/Inf e classificação sem perda de caixinhas mistas."""
    caixinhas_mistas = [
        {"id": "mix-1", "nome": "Fatura Inter", "tipo_box": "fatura", "cartao_id": "c-i", "guardado": float("nan"), "fatura": float("inf")},
        {"id": "mix-2", "nome": "Mercado", "modalidade": "provisao_mensal", "saldo_disponivel": float("nan"), "valor_meta": -50.0},
        {"id": "mix-3", "nome": "Objetivo Casa", "modalidade": "meta", "saldo_atual": float("inf"), "valor_meta": 1000.0},
    ]
    snap = dml.build_demboxes_mobile_snapshot(caixinhas=caixinhas_mistas, hoje=_REF_HOJE)
    assert snap.hero.ativos_count == 3
    assert math.isfinite(snap.hero.total_guardado)
    for is_dark in (True, False):
        body = dm.build_demboxes_mobile_body(caixinhas=caixinhas_mistas, is_dark=is_dark, reference_date=_REF_HOJE)
        _auditar_anti_gray_box(ft.Column(scroll=ft.ScrollMode.AUTO, controls=[body]), f"nan_inf[dark={is_dark}]")

