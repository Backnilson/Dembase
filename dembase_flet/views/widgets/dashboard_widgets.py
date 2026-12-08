"""
=============================================================================
DemBase v3 — views/widgets/dashboard_widgets.py (Flet 1.0.1)
Motor Modular de Cards da Home (`DASHBOARD_WIDGET_REGISTRY`) + Modal
`Gerenciar tela inicial` (visibilidade, reordenação ↑/↓ e restaurar padrão).
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable
import flet as ft

from core import theme as T
from core import storage
from core.theme import pad, borda, RADIUS_SM, RADIUS_MD, RADIUS_LG, RADIUS_FULL
from views.widgets.home_mobile_cards import (
    construir_card_hero_e_resumo,
    construir_card_faturas_contas,
    construir_card_seis_potes,
    construir_card_categorias_mes,
    construir_card_foco_dinamico,
)


@dataclass(frozen=True)
class DashboardWidgetDef:
    """Definição declarativa de um card modular da Tela Inicial."""
    widget_id: str
    titulo: str
    descricao: str
    default_enabled: bool
    locked: bool
    renderer: Callable[[dict[str, Any], dict[str, Any]], ft.Control]


# IDs reservados para futuros cards desenhados no Stitch (extensibilidade zero-rewrite)
FUTURE_WIDGET_IDS: tuple[str, ...] = (
    "atalhos_rapidos",
    "resumo_contas",
    "pendencias_mes",
    "plano_dividas",
    "painel_trabalho",
    "graficos_rapidos",
)


DASHBOARD_WIDGET_REGISTRY: dict[str, DashboardWidgetDef] = {
    "hero_livre_gastar": DashboardWidgetDef(
        widget_id="hero_livre_gastar",
        titulo="Livre para gastar & Resumo",
        descricao="Saldo livre do mês, entradas, saídas e faturas (sempre no topo)",
        default_enabled=True,
        locked=True,
        renderer=construir_card_hero_e_resumo,
    ),
    "faturas_contas": DashboardWidgetDef(
        widget_id="faturas_contas",
        titulo="Faturas & Contas Próximas",
        descricao="Os 2 próximos vencimentos de cartões e contas fixas",
        default_enabled=True,
        locked=False,
        renderer=construir_card_faturas_contas,
    ),
    "seis_potes": DashboardWidgetDef(
        widget_id="seis_potes",
        titulo="Seus 6 Potes",
        descricao="Grade compacta 2×3 com o progresso de cada pote",
        default_enabled=True,
        locked=False,
        renderer=construir_card_seis_potes,
    ),
    "categorias_mes": DashboardWidgetDef(
        widget_id="categorias_mes",
        titulo="Categorias do Mês",
        descricao="Top 3 categorias com alternância Despesas | Receitas",
        default_enabled=True,
        locked=False,
        renderer=construir_card_categorias_mes,
    ),
    "foco_dinamico": DashboardWidgetDef(
        widget_id="foco_dinamico",
        titulo="Card de Foco Dinâmico",
        descricao="Meta Guardar 20%, DemBoxes / Investimentos e Dívidas",
        default_enabled=True,
        locked=False,
        renderer=construir_card_foco_dinamico,
    ),
    # `plano_ondas` e `Entregador / Trabalho` NÃO fazem parte da Home enquanto os
    # módulos estão em construção; `/ondas` segue acessível pelo menu lateral.
}


def registrar_widget(definicao: DashboardWidgetDef) -> None:
    """Permite plugar novos cards do Stitch no registro sem reescrever a Home."""
    DASHBOARD_WIDGET_REGISTRY[definicao.widget_id] = definicao


def obter_config_padrao_widgets() -> list[dict[str, Any]]:
    """Retorna a configuração padrão (Modo Essencial) na ordem oficial."""
    return [
        {"id": w.widget_id, "enabled": bool(w.default_enabled or w.locked)}
        for w in DASHBOARD_WIDGET_REGISTRY.values()
    ]


def normalizar_config_widgets(config: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """
    Garante que:
    - Todos os widgets registrados estejam presentes (sem duplicatas);
    - Widgets locked (ex: hero_livre_gastar) fiquem sempre no topo e enabled=True;
    - IDs desconhecidos sejam descartados com segurança.
    """
    vistos: set[str] = set()
    locked_items: list[dict[str, Any]] = []
    outros_items: list[dict[str, Any]] = []

    for wid, wdef in DASHBOARD_WIDGET_REGISTRY.items():
        if wdef.locked:
            locked_items.append({"id": wid, "enabled": True})
            vistos.add(wid)

    for item in (config or []):
        if not isinstance(item, dict):
            continue
        wid = str(item.get("id") or "")
        if wid not in DASHBOARD_WIDGET_REGISTRY or wid in vistos:
            continue
        wdef = DASHBOARD_WIDGET_REGISTRY[wid]
        outros_items.append({"id": wid, "enabled": True if wdef.locked else bool(item.get("enabled", True))})
        vistos.add(wid)

    for wid, wdef in DASHBOARD_WIDGET_REGISTRY.items():
        if wid not in vistos:
            outros_items.append({"id": wid, "enabled": bool(wdef.default_enabled)})
            vistos.add(wid)

    return locked_items + outros_items


def carregar_config_widgets_usuario(
    page: ft.Page | None,
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    """Carrega e normaliza a configuração modular da Home isolada para o usuário/sessão."""
    padrao = obter_config_padrao_widgets()
    bruto = storage.obter_config_home_widgets(page, padrao, user_id=user_id)
    return normalizar_config_widgets(bruto)


def salvar_config_widgets_usuario(
    page: ft.Page | None,
    config: list[dict[str, Any]],
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    """Normaliza e persiste a configuração modular da Home para o usuário/sessão."""
    norm = normalizar_config_widgets(config)
    return storage.salvar_config_home_widgets_sync(page, norm, user_id=user_id)


def alternar_widget_visivel(
    config: list[dict[str, Any]],
    widget_id: str,
    enabled: bool,
) -> list[dict[str, Any]]:
    """Liga ou desliga um card (ignorando alteração se o card for locked)."""
    norm = normalizar_config_widgets(config)
    for item in norm:
        if item["id"] == widget_id:
            wdef = DASHBOARD_WIDGET_REGISTRY.get(widget_id)
            if wdef and not wdef.locked:
                item["enabled"] = bool(enabled)
            break
    return norm


def mover_widget(
    config: list[dict[str, Any]],
    widget_id: str,
    direcao: int,
) -> list[dict[str, Any]]:
    """
    Move um card não-locked para cima (direcao=-1) ou para baixo (direcao=+1),
    nunca ultrapassando os cards locked no topo.
    """
    norm = normalizar_config_widgets(config)
    wdef = DASHBOARD_WIDGET_REGISTRY.get(widget_id)
    if not wdef or wdef.locked:
        return norm

    idx = next((i for i, it in enumerate(norm) if it["id"] == widget_id), -1)
    if idx < 0:
        return norm

    novo_idx = idx + (-1 if direcao < 0 else 1)
    if novo_idx < 0 or novo_idx >= len(norm):
        return norm

    alvo_def = DASHBOARD_WIDGET_REGISTRY.get(norm[novo_idx]["id"])
    if alvo_def and alvo_def.locked:
        return norm

    norm[idx], norm[novo_idx] = norm[novo_idx], norm[idx]
    return norm


def restaurar_padrao_widgets(
    page: ft.Page | None = None,
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    """Restaura a configuração padrão do Modo Essencial e persiste se page for informada."""
    padrao = obter_config_padrao_widgets()
    if page is not None:
        return salvar_config_widgets_usuario(page, padrao, user_id=user_id)
    return padrao


def renderizar_widgets_home(
    config: list[dict[str, Any]],
    ctx: dict[str, Any],
    tokens: dict[str, Any],
) -> list[ft.Control]:
    """Renderiza a lista ordenada de controles dos cards habilitados."""
    norm = normalizar_config_widgets(config)
    controles: list[ft.Control] = []
    for item in norm:
        if not item.get("enabled", True):
            continue
        wdef = DASHBOARD_WIDGET_REGISTRY.get(item["id"])
        if wdef is None:
            continue
        controles.append(wdef.renderer(ctx, tokens))
    return controles


def obter_mapa_widgets_habilitados(
    page: ft.Page | None,
    user_id: str | None = None,
) -> dict[str, bool]:
    """
    Retorna um mapa `{widget_id: enabled}` normalizado a partir do
    `DASHBOARD_WIDGET_REGISTRY` para sincronizar a visibilidade de cards
    tanto na Home Mobile quanto no Dashboard Desktop.
    """
    cfg = carregar_config_widgets_usuario(page, user_id=user_id)
    return {
        str(item["id"]): bool(item.get("enabled", True))
        for item in cfg
        if isinstance(item, dict) and item.get("id")
    }


# =============================================================================
# MODAL / SHEET — GERENCIAR TELA INICIAL
# =============================================================================
def abrir_gerenciar_home(
    page: ft.Page,
    on_saved: Callable[[list[dict[str, Any]]], None] | None = None,
    user_id: str | None = None,
) -> ft.AlertDialog:
    """
    Abre o modal 'Gerenciar tela inicial' permitindo:
    - Ligar/desligar cada card configurável com Switch
    - Reordenar a posição dos cards (↑ / ↓)
    - Restaurar padrão (Modo Essencial)
    Atualiza a Home imediatamente ao salvar.
    """
    tokens = T.obter_tokens_tema(page)
    estado = [carregar_config_widgets_usuario(page, user_id=user_id)]
    lista_col = ft.Column(spacing=8, tight=True)

    def _atualizar_ui_modal():
        try:
            lista_col.update()
        except Exception:
            pass
        try:
            page.update()
        except Exception:
            pass

    def _reconstruir_lista():
        itens_editaveis = [
            it for it in estado[0]
            if not DASHBOARD_WIDGET_REGISTRY[it["id"]].locked
        ]
        controles: list[ft.Control] = []
        for pos, item in enumerate(itens_editaveis):
            wid = item["id"]
            wdef = DASHBOARD_WIDGET_REGISTRY[wid]

            def _on_switch(e, _wid=wid):
                estado[0] = alternar_widget_visivel(estado[0], _wid, bool(e.control.value))
                _reconstruir_lista()
                _atualizar_ui_modal()

            def _on_up(_, _wid=wid):
                estado[0] = mover_widget(estado[0], _wid, -1)
                _reconstruir_lista()
                _atualizar_ui_modal()

            def _on_down(_, _wid=wid):
                estado[0] = mover_widget(estado[0], _wid, +1)
                _reconstruir_lista()
                _atualizar_ui_modal()

            controles.append(
                ft.Container(
                    bgcolor=tokens["SURFACE_ALT"],
                    border_radius=RADIUS_MD,
                    border=borda(1, tokens["BORDER"]),
                    padding=pad(h=12, v=10),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Column(
                                spacing=2,
                                expand=True,
                                controls=[
                                    ft.Text(
                                        wdef.titulo,
                                        size=13.5,
                                        weight=ft.FontWeight.W_600,
                                        color=tokens["TEXT_PRIMARY"],
                                    ),
                                    ft.Text(
                                        wdef.descricao,
                                        size=11.5,
                                        color=tokens["TEXT_MUTED"],
                                        max_lines=2,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                ],
                            ),
                            ft.Row(
                                spacing=2,
                                tight=True,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.IconButton(
                                        icon=ft.Icons.ARROW_UPWARD_ROUNDED,
                                        icon_size=16,
                                        icon_color=tokens["TEXT_MUTED"] if pos > 0 else tokens["BORDER"],
                                        disabled=pos == 0,
                                        tooltip="Mover para cima",
                                        on_click=_on_up,
                                    ),
                                    ft.IconButton(
                                        icon=ft.Icons.ARROW_DOWNWARD_ROUNDED,
                                        icon_size=16,
                                        icon_color=tokens["TEXT_MUTED"] if pos < len(itens_editaveis) - 1 else tokens["BORDER"],
                                        disabled=pos == len(itens_editaveis) - 1,
                                        tooltip="Mover para baixo",
                                        on_click=_on_down,
                                    ),
                                    ft.Switch(
                                        value=bool(item.get("enabled", True)),
                                        active_color=tokens["PRIMARY"],
                                        on_change=_on_switch,
                                    ),
                                ],
                            ),
                        ],
                    ),
                )
            )
        lista_col.controls = controles

    _reconstruir_lista()

    def _fechar(_=None):
        T.fechar_dialogo(page, dlg)

    def _restaurar(_=None):
        salvo = restaurar_padrao_widgets(page, user_id=user_id)
        estado[0] = list(salvo)
        _reconstruir_lista()
        if callable(on_saved):
            try:
                on_saved(salvo)
            except Exception:
                pass
        _atualizar_ui_modal()

    def _salvar(_=None):
        salvo = salvar_config_widgets_usuario(page, estado[0], user_id=user_id)
        T.fechar_dialogo(page, dlg)
        if callable(on_saved):
            try:
                on_saved(salvo)
            except Exception:
                pass
        else:
            from core.router import reconstruir_rota_atual
            reconstruir_rota_atual(page)

    pg_w = int(getattr(page, "width", 390) or 390)
    max_modal_w = 460 if pg_w >= 1024 else 360
    largura_modal = min(max_modal_w, max(280, pg_w - 48))

    dlg = ft.AlertDialog(
        modal=True,
        bgcolor=tokens["SURFACE"],
        shape=ft.RoundedRectangleBorder(radius=RADIUS_LG),
        title=ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Text(
                    "Gerenciar tela inicial",
                    size=17,
                    weight=ft.FontWeight.W_700,
                    color=tokens["TEXT_PRIMARY"],
                ),
                ft.IconButton(
                    icon=ft.Icons.CLOSE_ROUNDED,
                    icon_size=18,
                    icon_color=tokens["TEXT_MUTED"],
                    on_click=_fechar,
                ),
            ],
        ),
        content=ft.Container(
            width=largura_modal,
            content=ft.Column(
                tight=True,
                spacing=12,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    ft.Text(
                        "Escolha quais cards aparecem na sua Home e a ordem de exibição.",
                        size=12,
                        color=tokens["TEXT_MUTED"],
                    ),
                    lista_col,
                    ft.Container(
                        alignment=ft.Alignment(-1, 0),
                        content=ft.TextButton(
                            content=ft.Text(
                                "Restaurar padrão (Modo Essencial)",
                                size=12.5,
                                weight=ft.FontWeight.W_600,
                                color=tokens["PRIMARY"],
                            ),
                            on_click=_restaurar,
                        ),
                    ),
                ],
            ),
        ),
        actions=[
            ft.TextButton(
                content=ft.Text("Cancelar", color=tokens["TEXT_MUTED"]),
                on_click=_fechar,
            ),
            ft.FilledButton(
                content=ft.Text("Salvar", color="#FFFFFF", weight=ft.FontWeight.W_600),
                on_click=_salvar,
                style=ft.ButtonStyle(
                    bgcolor=tokens["PRIMARY"],
                    shape=ft.RoundedRectangleBorder(radius=RADIUS_MD),
                    padding=pad(h=18, v=10),
                ),
            ),
        ],
    )

    T.abrir_dialogo(page, dlg)
    return dlg
