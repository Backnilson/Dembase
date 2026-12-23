"""
=============================================================================
DemBase v3 — views/widgets/configuracoes_mobile_tabs.py  (Flet 1.0.1)
Abas 2, 3 e 4 da tela `Configurações` Mobile (`width < 1024px`, Dark & Light):
  - Aba 2: `construir_aba_categorias_mobile` (Busca ao vivo + árvore/lista de
    categorias e subcategorias reais com CRUD completo via modais)
  - Aba 3: `construir_aba_aparencia_mobile` (Tema system/dark/light, Modo
    Essencial da Tela Inicial, Perfil Trabalho / Entregas e Widgets do Início)
  - Aba 4: `construir_aba_conta_mobile` (Perfil do usuário, logout e Modo Demo
    com trava/isolamento de segurança real)

Blindagem Flet 1.0.1 Anti-Gray-Box:
  - ZERO `expand=True` no controle raiz retornado (hospedado em `Column`
    rolável gerenciada por `configuracoes_mobile.py`).
  - ZERO `expand` em filhos diretos de `Row(wrap=True)` ou `Column(wrap=True)`.
  - ZERO `Container(alignment=...)` sem `width` explícito em chips/badges.
  - ZERO `ListView`/`GridView` sem dimensão finita.
  - ZERO `None` em `controls=[...]`, dimensões sempre finitas e não-negativas.
  - ZERO estado global mutável por usuário (100% isolado em `page.session` /
    `storage` / instância do estado).
=============================================================================
"""
from __future__ import annotations

import asyncio
from typing import Any

import flet as ft

from core import configuracoes_engine as E
from core import security as _sec
from core import storage
from core import theme as T
from core import theme_tokens as TT
from core.router import ROTA_AUTH, navegar
from core.theme import abrir_dialogo, borda, fechar_dialogo, mostrar_feedback, pad
from services import demo_generator as demo_gen
from services import supabase_client as db
from views.widgets.configuracoes_ui import obter_paleta_config


# =============================================================================
# HELPERS VISUAIS E PALETA MOBILE (DARK & LIGHT MODE)
# =============================================================================
def _safe_update(page: ft.Page) -> None:
    try:
        page.update()
    except Exception:
        pass


def _normalizar_paleta(page: ft.Page, pal: dict[str, Any] | None) -> dict[str, Any]:
    """
    Garante que todas as chaves de paleta estejam presentes e alinhadas ao
    Design System Mobile Dark & Light, preservando sobrescritas vindas de
    `configuracoes_mobile.py`.
    """
    if isinstance(pal, dict) and "is_dark" in pal:
        is_dark = bool(pal["is_dark"])
    else:
        is_dark = T.obter_tema_sessao(page) != "light"

    base = dict(obter_paleta_config(is_dark))
    if is_dark:
        mobile_defaults: dict[str, Any] = {
            "is_dark": True,
            "canvas": "#0B0F17",
            "card": "#141B26",
            "subcard": "#0B0F17",
            "input_bg": "#0B0F17",
            "border": "#222D3D",
            "border_strong": "#2E3B4E",
            "text": "#F3F4F6",
            "text_sec": "#CBD5E1",
            "muted": "#9CA3AF",
            "primary": "#10B981",
            "on_primary": "#052E1E",
            "nav_active_bg": "#0E2923",
            "nav_active_border": T.cor_com_opacidade("#10B981", 0.30),
            "nav_active_fg": "#34D399",
        }
    else:
        mobile_defaults = {
            "is_dark": False,
            "canvas": "#F4F6F9",
            "card": "#FFFFFF",
            "subcard": "#F8FAFC",
            "input_bg": "#F8FAFC",
            "border": "#E5E7EB",
            "border_strong": "#CBD5E1",
            "text": "#0F172A",
            "text_sec": "#475569",
            "muted": "#64748B",
            "primary": "#047857",
            "on_primary": "#FFFFFF",
            "nav_active_bg": "#ECFDF5",
            "nav_active_border": "#A7F3D0",
            "nav_active_fg": "#047857",
        }

    base.update(mobile_defaults)
    if isinstance(pal, dict):
        for k, v in pal.items():
            if v is not None:
                base[k] = v
    return base


def _card_mobile(
    p: dict[str, Any],
    content: ft.Control,
    *,
    padding_val: int = 14,
    border_color: str | None = None,
    data: str | None = None,
) -> ft.Container:
    return ft.Container(
        data=data,
        padding=pad(all_=max(0, int(padding_val))),
        bgcolor=p["card"],
        border_radius=16,
        border=borda(1, border_color or p["border"]),
        shadow=p.get("shadow"),
        content=content,
    )


def _pill_mobile(
    texto: str,
    bg: str,
    fg: str,
    *,
    border_color: str | None = None,
    data: str | None = None,
    size: float = 11,
) -> ft.Container:
    """
    Chip/badge compacto sem `alignment` (evita erro de largura infinita em
    chips dinâmicos no Flet 1.0.1).
    """
    return ft.Container(
        data=data,
        padding=pad(h=9, v=3),
        bgcolor=bg,
        border_radius=999,
        border=borda(1, border_color) if border_color else None,
        content=ft.Text(
            texto,
            size=size,
            color=fg,
            weight=ft.FontWeight.W_600,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        ),
    )


def _icon_box(
    icone: Any,
    *,
    bg: str,
    fg: str,
    size: int = 36,
    icon_size: int = 18,
    radius: int = 10,
) -> ft.Container:
    """Caixa de ícone com width e height explícitos (alignment 100% seguro)."""
    s = max(20, int(size))
    return ft.Container(
        width=s,
        height=s,
        border_radius=max(0, int(radius)),
        bgcolor=bg,
        alignment=ft.Alignment(0, 0),
        content=ft.Icon(icone, size=icon_size, color=fg),
    )


def _estilo_campo_mobile(p: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    """Estilização de TextField 100% isolada por sessão/paleta (sem globais)."""
    base: dict[str, Any] = {
        "border_color": p["border"],
        "focused_border_color": p["primary"],
        "border_radius": 12,
        "filled": True,
        "fill_color": p["input_bg"],
        "cursor_color": p["primary"],
        "text_size": 13.5,
        "color": p["text"],
        "label_style": ft.TextStyle(color=p["muted"], size=12.5),
        "hint_style": ft.TextStyle(color=p["muted"], size=12.5),
        "content_padding": pad(h=12, v=11),
    }
    base.update(kwargs)
    return base


def _botao_cheio_mobile(
    texto: str,
    *,
    icone: Any | None = None,
    bg: str,
    fg: str,
    on_click: Any,
    data: str | None = None,
    height: int = 40,
    expand: bool = True,
) -> ft.FilledButton:
    inner: list[ft.Control] = []
    if icone is not None:
        inner.append(ft.Icon(icone, size=16, color=fg))
    inner.append(
        ft.Text(
            texto,
            size=12.5,
            weight=ft.FontWeight.W_600,
            color=fg,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
    )
    return ft.FilledButton(
        data=data,
        height=max(32, int(height)),
        expand=expand,
        content=ft.Row(
            spacing=6,
            tight=True,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=inner,
        ),
        style=ft.ButtonStyle(
            bgcolor=bg,
            color=fg,
            padding=pad(h=12, v=0),
            shape=ft.RoundedRectangleBorder(radius=12),
        ),
        on_click=on_click,
    )


def _botao_outline_mobile(
    texto: str,
    *,
    icone: Any | None = None,
    fg: str,
    border_color: str,
    on_click: Any,
    data: str | None = None,
    height: int = 40,
    expand: bool = True,
) -> ft.OutlinedButton:
    inner: list[ft.Control] = []
    if icone is not None:
        inner.append(ft.Icon(icone, size=16, color=fg))
    inner.append(
        ft.Text(
            texto,
            size=12.5,
            weight=ft.FontWeight.W_600,
            color=fg,
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
    )
    return ft.OutlinedButton(
        data=data,
        height=max(32, int(height)),
        expand=expand,
        content=ft.Row(
            spacing=6,
            tight=True,
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=inner,
        ),
        style=ft.ButtonStyle(
            color=fg,
            padding=pad(h=12, v=0),
            side=ft.BorderSide(1, border_color),
            shape=ft.RoundedRectangleBorder(radius=12),
        ),
        on_click=on_click,
    )


# =============================================================================
# ABA 2: CATEGORIAS & SUBCATEGORIAS (MOBILE)
# =============================================================================
def construir_aba_categorias_mobile(
    page: ft.Page,
    pal: dict[str, Any],
    state: E.ConfiguracoesState,
) -> ft.Control:
    """
    Aba `Categorias` otimizada para Mobile (`width < 1024px`, Dark & Light):
      - Busca compacta ao vivo (`config_input_busca_categoria`)
      - Contador dinâmico (`config_badge_contador_categorias`)
      - Lista empilhada de categorias e subcategorias reais com ações de
        adicionar, editar, excluir e carregar padrão, reutilizando 100% dos
        serviços de `supabase_client` e `configuracoes_engine`.
    """
    from views.categorias_view import CATEGORIAS_PADRAO

    p = _normalizar_paleta(page, pal)
    is_dark = bool(p["is_dark"])

    categorias_cache: list[list[dict]] = [[]]
    subcategorias_cache: list[list[dict]] = [[]]
    mapa_ancora_cat: dict[str, dict] = {}
    mapa_ancora_sub: dict[str, dict] = {}

    txt_busca = ft.TextField(
        data="config_input_busca_categoria",
        value=state.busca_categoria,
        hint_text="Buscar categoria ou subcategoria...",
        prefix_icon=ft.Icons.SEARCH_ROUNDED,
        **_estilo_campo_mobile(p, content_padding=pad(h=12, v=10)),
    )

    txt_contador = ft.Text(
        "0 categorias · 0 subcategorias",
        size=11.5,
        weight=ft.FontWeight.W_600,
        color=p["text_sec"],
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    badge_contador = ft.Container(
        data="config_badge_contador_categorias",
        padding=pad(h=10, v=5),
        bgcolor=p["subcard"],
        border_radius=999,
        border=borda(1, p["border"]),
        content=txt_contador,
    )

    btn_limpar_busca_inline = ft.Container(
        data="config_btn_limpar_busca",
        visible=bool((state.busca_categoria or "").strip()),
        padding=pad(h=8, v=4),
        border_radius=8,
        ink=True,
        on_click=lambda _: _limpar_busca(),
        content=ft.Text(
            "Limpar",
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=p["nav_active_fg"],
            max_lines=1,
        ),
    )

    area_lista = ft.Column(spacing=10)

    def _carregar_do_banco() -> None:
        try:
            categorias_cache[0] = db.listar_categorias() or []
            subcategorias_cache[0] = db.listar_subcategorias() or []
            mapa_ancora_cat.clear()
            mapa_ancora_sub.clear()
            try:
                from services.trabalho_service import listar_perfis_trabalho

                for pt in (listar_perfis_trabalho(apenas_ativos=True) or []):
                    c_anc = str(pt.get("categoria_ancora_id") or "")
                    s_anc = str(pt.get("subcategoria_ancora_id") or "")
                    if s_anc:
                        mapa_ancora_sub[s_anc] = pt
                    elif c_anc:
                        mapa_ancora_cat[c_anc] = pt
            except Exception:
                pass
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao listar categorias. Tente novamente."), "erro")

    def _limpar_busca() -> None:
        state.busca_categoria = ""
        txt_busca.value = ""
        btn_limpar_busca_inline.visible = False
        _renderizar_lista(montado=True)

    def _carregar_padrao(_: Any = None) -> None:
        inseridos = 0
        for c in CATEGORIAS_PADRAO:
            try:
                db.criar_categoria(c)
                inseridos += 1
            except Exception:
                pass
        mostrar_feedback(page, f"{inseridos} categorias padrão carregadas!", "sucesso")
        _carregar_do_banco()
        _renderizar_lista(montado=True)

    def _confirmar_exclusao_cat(cat_id: str, cat_nome: str) -> None:
        def _executar(_: Any) -> None:
            try:
                db.deletar_categoria(cat_id)
                fechar_dialogo(page, dlg)
                mostrar_feedback(page, f"Categoria '{cat_nome}' inativada!", "sucesso")
                _carregar_do_banco()
                _renderizar_lista(montado=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao excluir categoria. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Text("Excluir Categoria?", size=16.5, weight=ft.FontWeight.BOLD, color=p["text"]),
            content=ft.Text(
                f"Deseja inativar a categoria '{cat_nome}'? Lançamentos existentes permanecem protegidos.",
                size=13,
                color=p["text_sec"],
            ),
            actions=[
                ft.TextButton(
                    content=ft.Text("Cancelar", color=p["muted"]),
                    on_click=lambda _: fechar_dialogo(page, dlg),
                ),
                ft.FilledButton(
                    content=ft.Text("Excluir", color="#FFFFFF"),
                    style=ft.ButtonStyle(bgcolor=p["error"], color="#FFFFFF"),
                    on_click=_executar,
                ),
            ],
        )
        abrir_dialogo(page, dlg)

    def _confirmar_exclusao_sub(sub_id: str, sub_nome: str) -> None:
        def _executar(_: Any) -> None:
            try:
                db.deletar_subcategoria(sub_id)
                fechar_dialogo(page, dlg)
                mostrar_feedback(page, f"Subcategoria '{sub_nome}' removida!", "sucesso")
                _carregar_do_banco()
                _renderizar_lista(montado=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao remover subcategoria. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Text("Remover Subcategoria?", size=16.5, weight=ft.FontWeight.BOLD, color=p["text"]),
            content=ft.Text(f"Deseja remover '{sub_nome}'?", size=13, color=p["text_sec"]),
            actions=[
                ft.TextButton(
                    content=ft.Text("Cancelar", color=p["muted"]),
                    on_click=lambda _: fechar_dialogo(page, dlg),
                ),
                ft.FilledButton(
                    content=ft.Text("Remover", color="#FFFFFF"),
                    style=ft.ButtonStyle(bgcolor=p["error"], color="#FFFFFF"),
                    on_click=_executar,
                ),
            ],
        )
        abrir_dialogo(page, dlg)

    def _abrir_modal_categoria(cat_id_edicao: str | None = None, nome_atual: str = "") -> None:
        txt_nome = ft.TextField(
            label="Nome da Categoria *",
            value=nome_atual,
            hint_text="Ex: Alimentação, Moradia, Investimentos",
            autofocus=True,
            **_estilo_campo_mobile(p),
        )

        def _salvar(_: Any) -> None:
            nome = (txt_nome.value or "").strip()
            if not nome:
                mostrar_feedback(page, "Informe o nome da categoria.", "alerta")
                return
            try:
                if cat_id_edicao:
                    db.atualizar_categoria(cat_id_edicao, {"nome": nome})
                    msg = "Categoria atualizada com sucesso!"
                else:
                    db.criar_categoria({"nome": nome, "tipo": "ambos", "cor": p["primary"], "icone": "category"})
                    msg = "Categoria criada com sucesso!"
                fechar_dialogo(page, dlg)
                mostrar_feedback(page, msg, "sucesso")
                _carregar_do_banco()
                _renderizar_lista(montado=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Text(
                "Editar Categoria" if cat_id_edicao else "Nova Categoria",
                size=16.5,
                weight=ft.FontWeight.BOLD,
                color=p["text"],
            ),
            content=ft.Column(spacing=10, tight=True, controls=[txt_nome]),
            actions=[
                ft.TextButton(
                    content=ft.Text("Cancelar", color=p["muted"]),
                    on_click=lambda _: fechar_dialogo(page, dlg),
                ),
                ft.FilledButton(
                    content=ft.Text("Salvar", color=p["on_primary"]),
                    style=ft.ButtonStyle(bgcolor=p["primary"], color=p["on_primary"]),
                    on_click=_salvar,
                ),
            ],
        )
        abrir_dialogo(page, dlg)

    def _abrir_modal_subcategoria(
        categoria_id: str,
        categoria_nome: str,
        sub_id_edicao: str | None = None,
        nome_atual: str = "",
    ) -> None:
        txt_nome = ft.TextField(
            label="Nome da Subcategoria *",
            value=nome_atual,
            hint_text="Ex: Supermercado, Combustível",
            autofocus=True,
            **_estilo_campo_mobile(p),
        )

        def _salvar(_: Any) -> None:
            nome = (txt_nome.value or "").strip()
            if not nome:
                mostrar_feedback(page, "Informe o nome da subcategoria.", "alerta")
                return
            try:
                if sub_id_edicao:
                    db.atualizar_subcategoria(sub_id_edicao, {"nome": nome})
                    msg = "Subcategoria atualizada com sucesso!"
                else:
                    db.criar_subcategoria(categoria_id=categoria_id, nome=nome)
                    msg = f"Subcategoria vinculada a '{categoria_nome}'!"
                fechar_dialogo(page, dlg)
                mostrar_feedback(page, msg, "sucesso")
                _carregar_do_banco()
                _renderizar_lista(montado=True)
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar. Tente novamente."), "erro")

        dlg = ft.AlertDialog(
            title=ft.Text(
                "Editar Subcategoria" if sub_id_edicao else "Nova Subcategoria",
                size=16.5,
                weight=ft.FontWeight.BOLD,
                color=p["text"],
            ),
            content=ft.Column(
                spacing=10,
                tight=True,
                controls=[
                    ft.Text(
                        f"Categoria pai: {categoria_nome}",
                        size=12,
                        color=p["nav_active_fg"],
                        weight=ft.FontWeight.W_600,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    txt_nome,
                ],
            ),
            actions=[
                ft.TextButton(
                    content=ft.Text("Cancelar", color=p["muted"]),
                    on_click=lambda _: fechar_dialogo(page, dlg),
                ),
                ft.FilledButton(
                    content=ft.Text("Salvar", color=p["on_primary"]),
                    style=ft.ButtonStyle(bgcolor=p["primary"], color=p["on_primary"]),
                    on_click=_salvar,
                ),
            ],
        )
        abrir_dialogo(page, dlg)

    def _renderizar_lista(montado: bool = True) -> None:
        res = E.filtrar_categorias_e_subcategorias(
            categorias_cache[0],
            subcategorias_cache[0],
            state.busca_categoria,
        )
        txt_contador.value = res["badge_texto"]
        btn_limpar_busca_inline.visible = bool((state.busca_categoria or "").strip())
        area_lista.controls.clear()

        if not categorias_cache[0]:
            area_lista.controls.append(
                _card_mobile(
                    p,
                    ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=10,
                        controls=[
                            ft.Icon(ft.Icons.CATEGORY_OUTLINED, size=40, color=p["muted"]),
                            ft.Text(
                                "Nenhuma categoria cadastrada",
                                size=14.5,
                                weight=ft.FontWeight.BOLD,
                                color=p["text"],
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.Text(
                                "Crie sua primeira categoria ou carregue o pacote padrão.",
                                size=12,
                                color=p["muted"],
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.Row(
                                spacing=8,
                                controls=[
                                    _botao_outline_mobile(
                                        "Carregar Padrão",
                                        fg=p["text"],
                                        border_color=p["border"],
                                        on_click=_carregar_padrao,
                                        height=38,
                                    ),
                                    _botao_cheio_mobile(
                                        "+ Nova",
                                        bg=p["primary"],
                                        fg=p["on_primary"],
                                        on_click=lambda _: _abrir_modal_categoria(),
                                        height=38,
                                    ),
                                ],
                            ),
                        ],
                    ),
                    padding_val=20,
                )
            )
            if montado:
                _safe_update(page)
            return

        if not res["itens"]:
            area_lista.controls.append(
                _card_mobile(
                    p,
                    ft.Column(
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=8,
                        controls=[
                            ft.Icon(ft.Icons.SEARCH_OFF_ROUNDED, size=36, color=p["muted"]),
                            ft.Text(
                                "Nenhum resultado encontrado",
                                size=14,
                                weight=ft.FontWeight.BOLD,
                                color=p["text"],
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.Text(
                                f"Sem categorias ou subcategorias para '{state.busca_categoria}'.",
                                size=12,
                                color=p["muted"],
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.TextButton(
                                content=ft.Text("Limpar busca", color=p["nav_active_fg"], weight=ft.FontWeight.W_600),
                                on_click=lambda _: _limpar_busca(),
                            ),
                        ],
                    ),
                    padding_val=20,
                )
            )
            if montado:
                _safe_update(page)
            return

        tem_busca = bool((state.busca_categoria or "").strip())
        for entry in res["itens"]:
            cat = entry["categoria"]
            subs = entry["subcategorias"]
            cat_id = str(cat.get("id") or "")
            cat_nome = str(cat.get("nome") or "Sem Nome")
            cat_cor = TT.cor_categoria_adaptativa(cat_nome, cat.get("cor"), is_dark=is_dark)

            expandida = cat_id in state.categorias_expandidas
            subs_visiveis, qtd_ocultas = E.particionar_subcategorias_visiveis(
                subs,
                expandida=expandida,
                tem_busca=tem_busca,
                limite=4,
                max_linhas=2,
                max_unidades_linha=36,
            )
            precisa_paginar = (len(subs_visiveis) < len(subs)) or (
                (not tem_busca)
                and expandida
                and (
                    E.particionar_subcategorias_visiveis(
                        subs,
                        expandida=False,
                        tem_busca=False,
                        limite=4,
                        max_linhas=2,
                        max_unidades_linha=36,
                    )[1]
                    > 0
                )
            )

            def _toggle_expandir_cat(cid: str = cat_id) -> None:
                E.alternar_categoria_expandida(state, cid)
                _renderizar_lista(montado=True)

            # Badges da categoria (Row(wrap=True) sem expand em nenhum filho)
            n_subs = len(subs)
            badges_controls: list[ft.Control] = [
                _pill_mobile(
                    "Universal",
                    p["nav_active_bg"],
                    p["nav_active_fg"],
                    border_color=p["nav_active_border"],
                    size=10,
                ),
                _pill_mobile(
                    f"{n_subs} sub" if n_subs == 1 else f"{n_subs} subs",
                    p["subcard"],
                    p["muted"],
                    border_color=p["border"],
                    size=10,
                ),
            ]
            pt_cat = mapa_ancora_cat.get(cat_id)
            if pt_cat:
                cor_pt = TT.cor_trabalho_adaptativa(pt_cat.get("tipo"), pt_cat.get("cor"), is_dark=is_dark)
                bg_pt, fg_pt = TT.estilo_badge_adaptativo(cor_pt, is_dark=is_dark, solido=False)
                badges_controls.append(
                    _pill_mobile(f"💼 {pt_cat.get('nome') or 'Trabalho'}", bg_pt, fg_pt, size=10)
                )

            # Botões de ação da categoria
            btn_add_sub = ft.Container(
                data=f"config_cat_add_sub_{cat_id}",
                padding=pad(h=8, v=4),
                border_radius=8,
                bgcolor=p["nav_active_bg"],
                border=borda(1, p["nav_active_border"]),
                ink=True,
                tooltip="Adicionar subcategoria",
                on_click=lambda _, cid=cat_id, cn=cat_nome: _abrir_modal_subcategoria(cid, cn),
                content=ft.Text(
                    "+ Sub",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=p["nav_active_fg"],
                    max_lines=1,
                ),
            )
            btn_edit_cat = ft.Container(
                data=f"config_cat_edit_{cat_id}",
                width=28,
                height=28,
                border_radius=8,
                bgcolor=p["subcard"],
                border=borda(1, p["border"]),
                alignment=ft.Alignment(0, 0),
                ink=True,
                tooltip="Editar categoria",
                on_click=lambda _, cid=cat_id, cn=cat_nome: _abrir_modal_categoria(cid, cn),
                content=ft.Icon(ft.Icons.EDIT_OUTLINED, size=15, color=p["text_sec"]),
            )
            btn_del_cat = ft.Container(
                data=f"config_cat_del_{cat_id}",
                width=28,
                height=28,
                border_radius=8,
                bgcolor=p["subcard"],
                border=borda(1, p["border"]),
                alignment=ft.Alignment(0, 0),
                ink=True,
                tooltip="Excluir categoria",
                on_click=lambda _, cid=cat_id, cn=cat_nome: _confirmar_exclusao_cat(cid, cn),
                content=ft.Icon(ft.Icons.DELETE_OUTLINE_ROUNDED, size=15, color=p["error_fg"]),
            )

            # Lista empilhada de subcategorias (zero overflow em 360px)
            lista_subs_controls: list[ft.Control] = []
            if subs_visiveis:
                for sub in subs_visiveis:
                    sub_id = str(sub.get("id") or "")
                    sub_nome = str(sub.get("nome") or "")
                    pt_sub = mapa_ancora_sub.get(sub_id)
                    rotulo_sub = f"↳ {sub_nome}" + (f" · 💼 {pt_sub.get('nome')}" if pt_sub else "")

                    btn_edit_sub = ft.Container(
                        data=f"config_sub_edit_{sub_id}",
                        width=26,
                        height=26,
                        border_radius=6,
                        alignment=ft.Alignment(0, 0),
                        ink=True,
                        tooltip="Editar subcategoria",
                        on_click=lambda _, sid=sub_id, sn=sub_nome, cid=cat_id, cn=cat_nome: _abrir_modal_subcategoria(
                            cid, cn, sid, sn
                        ),
                        content=ft.Icon(ft.Icons.EDIT_ROUNDED, size=14, color=p["muted"]),
                    )
                    btn_del_sub = ft.Container(
                        data=f"config_sub_del_{sub_id}",
                        width=26,
                        height=26,
                        border_radius=6,
                        alignment=ft.Alignment(0, 0),
                        ink=True,
                        tooltip="Remover subcategoria",
                        on_click=lambda _, sid=sub_id, sn=sub_nome: _confirmar_exclusao_sub(sid, sn),
                        content=ft.Icon(ft.Icons.CLOSE_ROUNDED, size=14, color=p["error_fg"]),
                    )
                    lista_subs_controls.append(
                        ft.Container(
                            data=f"config_sub_item_{sub_id}",
                            padding=pad(h=10, v=6),
                            bgcolor=p["subcard"],
                            border_radius=10,
                            border=borda(1, p["border"]),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                spacing=8,
                                controls=[
                                    ft.Container(
                                        expand=True,
                                        content=ft.Text(
                                            rotulo_sub,
                                            size=12.5,
                                            color=p["text"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                    ),
                                    ft.Row(
                                        spacing=2,
                                        tight=True,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        controls=[btn_edit_sub, btn_del_sub],
                                    ),
                                ],
                            ),
                        )
                    )

                if qtd_ocultas > 0:
                    lista_subs_controls.append(
                        ft.Container(
                            data=f"config_cat_ver_mais_{cat_id}",
                            padding=pad(h=10, v=6),
                            bgcolor=p["nav_active_bg"],
                            border_radius=10,
                            border=borda(1, p["nav_active_border"]),
                            ink=True,
                            on_click=lambda _, cid=cat_id: _toggle_expandir_cat(cid),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.CENTER,
                                spacing=4,
                                controls=[
                                    ft.Icon(ft.Icons.EXPAND_MORE_ROUNDED, size=15, color=p["nav_active_fg"]),
                                    ft.Text(
                                        f"+{qtd_ocultas} ver mais",
                                        size=11.5,
                                        weight=ft.FontWeight.W_600,
                                        color=p["nav_active_fg"],
                                        max_lines=1,
                                    ),
                                ],
                            ),
                        )
                    )
                elif (not tem_busca) and expandida and precisa_paginar:
                    lista_subs_controls.append(
                        ft.Container(
                            data=f"config_cat_ver_menos_{cat_id}",
                            padding=pad(h=10, v=6),
                            bgcolor=p["subcard"],
                            border_radius=10,
                            border=borda(1, p["border_strong"]),
                            ink=True,
                            on_click=lambda _, cid=cat_id: _toggle_expandir_cat(cid),
                            content=ft.Row(
                                alignment=ft.MainAxisAlignment.CENTER,
                                spacing=4,
                                controls=[
                                    ft.Icon(ft.Icons.EXPAND_LESS_ROUNDED, size=15, color=p["text_sec"]),
                                    ft.Text(
                                        "Ver menos",
                                        size=11.5,
                                        weight=ft.FontWeight.W_600,
                                        color=p["text_sec"],
                                        max_lines=1,
                                    ),
                                ],
                            ),
                        )
                    )
            else:
                lista_subs_controls.append(
                    ft.Text(
                        "Nenhuma subcategoria vinculada.",
                        size=11.5,
                        color=p["muted"],
                        italic=True,
                    )
                )

            card_cat = _card_mobile(
                p,
                ft.Column(
                    spacing=10,
                    controls=[
                        ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=8,
                            controls=[
                                ft.Row(
                                    spacing=8,
                                    expand=True,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Container(width=10, height=10, border_radius=5, bgcolor=cat_cor),
                                        ft.Container(
                                            expand=True,
                                            content=ft.Text(
                                                cat_nome,
                                                size=14,
                                                weight=ft.FontWeight.BOLD,
                                                color=p["text"],
                                                max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS,
                                            ),
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=4,
                                    tight=True,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[btn_add_sub, btn_edit_cat, btn_del_cat],
                                ),
                            ],
                        ),
                        ft.Row(wrap=True, spacing=6, run_spacing=6, controls=badges_controls),
                        ft.Column(spacing=6, controls=lista_subs_controls),
                    ],
                ),
                padding_val=14,
                data=f"config_cat_card_{cat_id}",
            )
            area_lista.controls.append(card_cat)

        if montado:
            _safe_update(page)

    _busca_seq_mob = [0]
    _busca_task_mob = [None]

    def _on_busca_change(e: Any) -> None:
        import asyncio as _aio
        state.busca_categoria = str(e.control.value or "") if (e and e.control) else ""
        _busca_seq_mob[0] += 1
        seq = _busca_seq_mob[0]
        ant = _busca_task_mob[0]
        if ant is not None and hasattr(ant, "cancel"):
            try:
                ant.cancel()
            except Exception:
                pass

        async def _debounced(seq_esp: int):
            try:
                await _aio.sleep(0.25)
            except _aio.CancelledError:
                return
            if _busca_seq_mob[0] != seq_esp:
                return
            _renderizar_lista(montado=True)

        try:
            loop = _aio.get_running_loop()
            _busca_task_mob[0] = loop.create_task(_debounced(seq))
        except RuntimeError:
            _renderizar_lista(montado=True)

    txt_busca.on_change = _on_busca_change

    card_header = _card_mobile(
        p,
        ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        _icon_box(
                            ft.Icons.ACCOUNT_TREE_ROUNDED,
                            bg=p["nav_active_bg"],
                            fg=p["nav_active_fg"],
                        ),
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    "Categorias & Subcategorias",
                                    size=15,
                                    weight=ft.FontWeight.BOLD,
                                    color=p["text"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    "Árvore universal para filtros e relatórios",
                                    size=11.5,
                                    color=p["muted"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                txt_busca,
                ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[badge_contador, btn_limpar_busca_inline],
                ),
                ft.Row(
                    spacing=8,
                    controls=[
                        _botao_outline_mobile(
                            "Padrão",
                            icone=ft.Icons.RESTART_ALT_ROUNDED,
                            fg=p["text"],
                            border_color=p["border"],
                            on_click=_carregar_padrao,
                            data="config_btn_carregar_padrao",
                            height=38,
                        ),
                        _botao_cheio_mobile(
                            "Nova Categoria",
                            icone=ft.Icons.ADD_ROUNDED,
                            bg=p["primary"],
                            fg=p["on_primary"],
                            on_click=lambda _: _abrir_modal_categoria(),
                            data="config_btn_nova_categoria",
                            height=38,
                        ),
                    ],
                ),
            ],
        ),
        padding_val=14,
    )

    _carregar_do_banco()
    _renderizar_lista(montado=False)

    return ft.Column(
        data="config_mobile_aba_categorias",
        spacing=12,
        controls=[card_header, area_lista],
    )


# =============================================================================
# ABA 3: APARÊNCIA & INÍCIO (MOBILE)
# =============================================================================
def construir_aba_aparencia_mobile(
    page: ft.Page,
    pal: dict[str, Any],
) -> ft.Control:
    """
    Aba `Aparência` (`Aparência & Início`) para Mobile (`width < 1024px`, Dark & Light):
      1. Seletor de Tema (`system` / `dark` / `light`) com persistência real
      2. `Modo Essencial` (personalização e restauração dos cards da Home Mobile)
      3. `Perfil Trabalho / Entregas` (listagem, criação/edição via modal real)
      4. Widgets da Tela Inicial (toggles persistentes + invalidação de cache)
    """
    from views.widgets.dashboard_charts import DASHBOARD_CHARTS_CATALOG, GRAFICOS_PADRAO_IDS
    from views.widgets.dashboard_widgets import (
        abrir_gerenciar_home,
        carregar_config_widgets_usuario,
        obter_config_padrao_widgets,
        restaurar_padrao_widgets,
    )

    p = _normalizar_paleta(page, pal)
    is_dark = bool(p["is_dark"])

    # -------------------------------------------------------------------------
    # 1. CARD TEMA DO APLICATIVO
    # -------------------------------------------------------------------------
    pref_atual = storage.obter_preferencia_tema_memoria(page) or "dark"
    txt_badge_tema = ft.Text(
        E.obter_badge_tema_ativo(pref_atual),
        size=11,
        weight=ft.FontWeight.W_600,
        color=p["nav_active_fg"],
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    badge_tema = ft.Container(
        data="config_badge_tema_ativo",
        padding=pad(h=9, v=3),
        bgcolor=p["nav_active_bg"],
        border_radius=999,
        border=borda(1, p["nav_active_border"]),
        content=txt_badge_tema,
    )

    _icones_tema = {
        "system": ft.Icons.BRIGHTNESS_AUTO_ROUNDED,
        "dark": ft.Icons.DARK_MODE_ROUNDED,
        "light": ft.Icons.LIGHT_MODE_ROUNDED,
    }

    opcoes_tema_controls: list[ft.Control] = []
    for op in E.TEMAS_OPCOES:
        chave = op["chave"]
        ativo = pref_atual == chave

        async def _selecionar_tema(_: Any, c: str = chave, tit: str = op["titulo"]) -> None:
            txt_badge_tema.value = E.obter_badge_tema_ativo(c)
            await storage.salvar_preferencia_tema(page, c)
            T.aplicar_tema_app(page, c)
            mostrar_feedback(page, f"Tema configurado para: {tit}!", "sucesso")

        opcoes_tema_controls.append(
            ft.Container(
                data=f"config_tema_{chave}",
                padding=pad(h=12, v=11),
                bgcolor=p["nav_active_bg"] if ativo else p["subcard"],
                border_radius=12,
                border=borda(1.5 if ativo else 1, p["primary"] if ativo else p["border"]),
                ink=True,
                on_click=_selecionar_tema,
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=10,
                    controls=[
                        ft.Row(
                            spacing=10,
                            expand=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                _icon_box(
                                    _icones_tema[chave],
                                    bg=p["card"],
                                    fg=p["nav_active_fg"] if ativo else p["muted"],
                                    size=34,
                                    icon_size=18,
                                    radius=9,
                                ),
                                ft.Column(
                                    spacing=1,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            op["titulo"],
                                            size=13.5,
                                            weight=ft.FontWeight.BOLD,
                                            color=p["text"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Text(
                                            op["subtitulo"],
                                            size=11.5,
                                            color=p["nav_active_fg"] if ativo else p["muted"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        ft.Icon(
                            ft.Icons.CHECK_CIRCLE_ROUNDED if ativo else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                            size=20,
                            color=p["primary"] if ativo else p["border_strong"],
                        ),
                    ],
                ),
            )
        )

    card_tema = _card_mobile(
        p,
        ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        _icon_box(
                            ft.Icons.PALETTE_OUTLINED,
                            bg=p["nav_active_bg"],
                            fg=p["nav_active_fg"],
                        ),
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    "Aparência & Tema",
                                    size=15,
                                    weight=ft.FontWeight.BOLD,
                                    color=p["text"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    "Escolha como o DemBase se apresenta",
                                    size=11.5,
                                    color=p["muted"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Row(wrap=True, spacing=6, run_spacing=6, controls=[badge_tema]),
                ft.Column(spacing=8, controls=opcoes_tema_controls),
            ],
        ),
        padding_val=14,
        data="config_mobile_card_tema",
    )

    # -------------------------------------------------------------------------
    # 2. CARD MODO ESSENCIAL (TELA INICIAL MOBILE)
    # -------------------------------------------------------------------------
    def _resumo_modo_essencial(cfg_lista: list[dict[str, Any]]) -> str:
        total_h = len(cfg_lista)
        ativos_h = sum(1 for item in cfg_lista if item.get("enabled", True))
        return f"{ativos_h} de {total_h} cards ativos"

    try:
        cfg_home_ini = carregar_config_widgets_usuario(page)
    except Exception:
        cfg_home_ini = obter_config_padrao_widgets()

    txt_badge_essencial = ft.Text(
        _resumo_modo_essencial(cfg_home_ini),
        size=11,
        weight=ft.FontWeight.W_600,
        color=p["nav_active_fg"],
        max_lines=1,
    )
    badge_essencial = ft.Container(
        data="config_badge_modo_essencial",
        padding=pad(h=9, v=3),
        bgcolor=p["nav_active_bg"],
        border_radius=999,
        border=borda(1, p["nav_active_border"]),
        content=txt_badge_essencial,
    )

    def _invalidar_cache_home() -> None:
        try:
            from services.dashboard_service import invalidate_dashboard_cache

            invalidate_dashboard_cache(page)
        except Exception:
            pass

    def _ao_salvar_home(nova_cfg: list[dict[str, Any]]) -> None:
        txt_badge_essencial.value = _resumo_modo_essencial(nova_cfg)
        _invalidar_cache_home()
        _safe_update(page)

    def _abrir_modo_essencial(_: Any = None) -> None:
        try:
            abrir_gerenciar_home(page, on_saved=_ao_salvar_home)
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao abrir personalização. Tente novamente."), "erro")

    def _restaurar_essencial(_: Any = None) -> None:
        try:
            padrao_salvo = restaurar_padrao_widgets(page)
            txt_badge_essencial.value = _resumo_modo_essencial(padrao_salvo)
            _invalidar_cache_home()
            _safe_update(page)
            mostrar_feedback(page, "Modo Essencial restaurado!", "sucesso")
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao restaurar padrão. Tente novamente."), "erro")

    card_modo_essencial = _card_mobile(
        p,
        ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        _icon_box(
                            ft.Icons.AUTO_AWESOME_ROUNDED,
                            bg=p["nav_active_bg"],
                            fg=p["nav_active_fg"],
                        ),
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    "Modo Essencial",
                                    size=15,
                                    weight=ft.FontWeight.BOLD,
                                    color=p["text"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    "Organize e reordene os cards da sua Home",
                                    size=11.5,
                                    color=p["muted"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Row(wrap=True, spacing=6, run_spacing=6, controls=[badge_essencial]),
                ft.Row(
                    spacing=8,
                    controls=[
                        _botao_cheio_mobile(
                            "Personalizar Início",
                            icone=ft.Icons.TUNE_ROUNDED,
                            bg=p["primary"],
                            fg=p["on_primary"],
                            on_click=_abrir_modo_essencial,
                            data="config_btn_gerenciar_home",
                            height=38,
                        ),
                        _botao_outline_mobile(
                            "Restaurar",
                            icone=ft.Icons.RESTART_ALT_ROUNDED,
                            fg=p["text"],
                            border_color=p["border"],
                            on_click=_restaurar_essencial,
                            data="config_btn_restaurar_essencial",
                            height=38,
                        ),
                    ],
                ),
            ],
        ),
        padding_val=14,
        data="config_mobile_card_modo_essencial",
    )

    # -------------------------------------------------------------------------
    # 3. CARD PERFIL TRABALHO / ENTREGAS
    # -------------------------------------------------------------------------
    col_perfis_trabalho = ft.Column(spacing=8)
    txt_badge_trabalho = ft.Text(
        "Opcional",
        size=11,
        weight=ft.FontWeight.W_600,
        color=p["text_sec"],
        max_lines=1,
    )
    badge_trabalho = ft.Container(
        data="config_badge_perfil_trabalho",
        padding=pad(h=9, v=3),
        bgcolor=p["subcard"],
        border_radius=999,
        border=borda(1, p["border"]),
        content=txt_badge_trabalho,
    )

    def _abrir_modal_trabalho(perfil_existente: dict | None = None) -> None:
        try:
            from views.widgets.perfil_trabalho_modal import abrir_modal_perfil_trabalho

            def _ao_salvar_pt(_pt: dict | None = None) -> None:
                _renderizar_perfis_trabalho(montado=True)

            abrir_modal_perfil_trabalho(
                page,
                perfil_existente=perfil_existente,
                on_salvo=_ao_salvar_pt,
            )
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível abrir o Perfil Trabalho. Tente novamente."), "erro")

    def _abrir_painel_trabalho(pt_id: str) -> None:
        try:
            from core.nav import ir_trabalho

            if pt_id:
                ir_trabalho(page, pt_id)
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao abrir painel de trabalho. Tente novamente."), "erro")

    def _renderizar_perfis_trabalho(montado: bool = True) -> None:
        perfis: list[dict] = []
        try:
            from services.trabalho_service import listar_perfis_trabalho

            perfis = list(listar_perfis_trabalho(apenas_ativos=True) or [])
        except Exception:
            perfis = []

        col_perfis_trabalho.controls.clear()
        if perfis:
            n_pt = len(perfis)
            txt_badge_trabalho.value = f"{n_pt} ativo" if n_pt == 1 else f"{n_pt} ativos"
            txt_badge_trabalho.color = p["nav_active_fg"]
            badge_trabalho.bgcolor = p["nav_active_bg"]
            badge_trabalho.border = borda(1, p["nav_active_border"])

            for pt in perfis:
                pt_id = str(pt.get("id") or "")
                pt_nome = str(pt.get("nome") or "Perfil Trabalho")
                pt_tipo = str(pt.get("tipo") or "veiculo_app")
                pt_emoji = str(pt.get("icone") or ("🏍️" if pt_tipo == "veiculo_app" else "💼"))
                pt_tipo_lbl = "Veículo / App" if pt_tipo == "veiculo_app" else "Renda Extra / Serviços"
                cor_pt = TT.cor_trabalho_adaptativa(pt_tipo, pt.get("cor"), is_dark=is_dark)

                col_perfis_trabalho.controls.append(
                    ft.Container(
                        data=f"config_trabalho_item_{pt_id}",
                        padding=pad(h=12, v=10),
                        bgcolor=p["subcard"],
                        border_radius=12,
                        border=borda(1, p["border"]),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=8,
                            controls=[
                                ft.Row(
                                    spacing=10,
                                    expand=True,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    controls=[
                                        ft.Container(
                                            width=34,
                                            height=34,
                                            border_radius=9,
                                            bgcolor=T.cor_com_opacidade(cor_pt, 0.16),
                                            alignment=ft.Alignment(0, 0),
                                            content=ft.Text(pt_emoji, size=16),
                                        ),
                                        ft.Column(
                                            spacing=1,
                                            expand=True,
                                            controls=[
                                                ft.Text(
                                                    pt_nome,
                                                    size=13,
                                                    weight=ft.FontWeight.W_600,
                                                    color=p["text"],
                                                    max_lines=1,
                                                    overflow=ft.TextOverflow.ELLIPSIS,
                                                ),
                                                ft.Text(
                                                    pt_tipo_lbl,
                                                    size=11,
                                                    color=p["muted"],
                                                    max_lines=1,
                                                    overflow=ft.TextOverflow.ELLIPSIS,
                                                ),
                                            ],
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=4,
                                    tight=True,
                                    controls=[
                                        ft.Container(
                                            width=30,
                                            height=30,
                                            border_radius=8,
                                            bgcolor=p["card"],
                                            border=borda(1, p["border"]),
                                            alignment=ft.Alignment(0, 0),
                                            ink=True,
                                            tooltip="Editar perfil trabalho",
                                            on_click=lambda _, item=pt: _abrir_modal_trabalho(item),
                                            content=ft.Icon(ft.Icons.EDIT_OUTLINED, size=15, color=p["text_sec"]),
                                        ),
                                        ft.Container(
                                            width=30,
                                            height=30,
                                            border_radius=8,
                                            bgcolor=p["nav_active_bg"],
                                            border=borda(1, p["nav_active_border"]),
                                            alignment=ft.Alignment(0, 0),
                                            ink=True,
                                            tooltip="Abrir painel",
                                            on_click=lambda _, pid=pt_id: _abrir_painel_trabalho(pid),
                                            content=ft.Icon(
                                                ft.Icons.OPEN_IN_NEW_ROUNDED,
                                                size=15,
                                                color=p["nav_active_fg"],
                                            ),
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    )
                )
        else:
            txt_badge_trabalho.value = "Não configurado"
            txt_badge_trabalho.color = p["muted"]
            badge_trabalho.bgcolor = p["subcard"]
            badge_trabalho.border = borda(1, p["border"])
            col_perfis_trabalho.controls.append(
                ft.Text(
                    "Controle ganhos por KM, horas trabalhadas, repasses de apps e metas de entregas ou renda extra.",
                    size=12,
                    color=p["muted"],
                )
            )

        if montado:
            _safe_update(page)

    _renderizar_perfis_trabalho(montado=False)

    card_trabalho = _card_mobile(
        p,
        ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        _icon_box(
                            ft.Icons.TWO_WHEELER_ROUNDED,
                            bg=T.cor_com_opacidade(p["cyan"], 0.14),
                            fg=p["cyan"],
                        ),
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    "Perfil Trabalho / Entregas",
                                    size=15,
                                    weight=ft.FontWeight.BOLD,
                                    color=p["text"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    "Apps de entrega, corridas ou renda extra",
                                    size=11.5,
                                    color=p["muted"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Row(wrap=True, spacing=6, run_spacing=6, controls=[badge_trabalho]),
                col_perfis_trabalho,
                ft.Row(
                    controls=[
                        _botao_outline_mobile(
                            "Configurar Perfil Trabalho",
                            icone=ft.Icons.ADD_BUSINESS_ROUNDED,
                            fg=p["nav_active_fg"],
                            border_color=p["nav_active_border"],
                            on_click=lambda _: _abrir_modal_trabalho(None),
                            data="config_btn_perfil_trabalho",
                            height=38,
                        )
                    ]
                ),
            ],
        ),
        padding_val=14,
        data="config_mobile_card_trabalho",
    )

    # -------------------------------------------------------------------------
    # 4. CARD WIDGETS DA TELA INICIAL (GRÁFICOS & BLOCOS)
    # -------------------------------------------------------------------------
    ativos = set(storage.obter_graficos_dashboard_memoria(page, GRAFICOS_PADRAO_IDS))
    _, _, txt_badge_w_ini = E.contar_widgets_ativos(DASHBOARD_CHARTS_CATALOG, ativos)
    txt_badge_widgets = ft.Text(
        txt_badge_w_ini,
        size=11,
        weight=ft.FontWeight.W_600,
        color=p["text_sec"],
        max_lines=1,
    )
    pill_widgets = ft.Container(
        data="config_badge_widgets_ativos",
        padding=pad(h=9, v=3),
        bgcolor=p["subcard"],
        border_radius=999,
        border=borda(1, p["border"]),
        content=txt_badge_widgets,
    )

    switches: dict[str, ft.Switch] = {}

    def _ao_alternar_widget(_: Any, cid_alvo: str) -> None:
        selecionados = [item["id"] for item in DASHBOARD_CHARTS_CATALOG if switches[item["id"]].value]
        if not selecionados:
            switches[cid_alvo].value = True
            _safe_update(page)
            mostrar_feedback(page, "Mantenha ao menos 1 widget ativo na Tela Inicial.", "alerta")
            return
        storage.salvar_graficos_dashboard_sync(page, selecionados)
        _invalidar_cache_home()
        _, _, novo_txt = E.contar_widgets_ativos(DASHBOARD_CHARTS_CATALOG, selecionados)
        txt_badge_widgets.value = novo_txt
        _safe_update(page)
        mostrar_feedback(page, "Widgets da Tela Inicial atualizados!", "sucesso")

    itens_widgets: list[ft.Control] = []
    for item in DASHBOARD_CHARTS_CATALOG:
        cid = item["id"]
        sw = ft.Switch(
            data=f"config_sw_widget_{cid}",
            value=(cid in ativos),
            active_color=p["primary"],
            on_change=lambda e, c=cid: _ao_alternar_widget(e, c),
        )
        switches[cid] = sw
        itens_widgets.append(
            ft.Container(
                padding=pad(h=12, v=10),
                bgcolor=p["subcard"],
                border_radius=12,
                border=borda(1, p["border"]),
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=10,
                            expand=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                _icon_box(
                                    item["icone"],
                                    bg=T.cor_com_opacidade(item["cor"], 0.14),
                                    fg=item["cor"],
                                    size=34,
                                    icon_size=17,
                                    radius=9,
                                ),
                                ft.Column(
                                    spacing=1,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            str(item["titulo"]).strip(),
                                            size=13,
                                            weight=ft.FontWeight.W_600,
                                            color=p["text"],
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                        ft.Text(
                                            str(item["subtitulo"]),
                                            size=11,
                                            color=p["muted"],
                                            max_lines=2,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        sw,
                    ],
                ),
            )
        )

    card_widgets = _card_mobile(
        p,
        ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        _icon_box(
                            ft.Icons.DASHBOARD_CUSTOMIZE_ROUNDED,
                            bg=p["nav_active_bg"],
                            fg=p["nav_active_fg"],
                        ),
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    "Widgets da Tela Inicial",
                                    size=15,
                                    weight=ft.FontWeight.BOLD,
                                    color=p["text"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    "Escolha quais blocos aparecem no Início",
                                    size=11.5,
                                    color=p["muted"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Row(wrap=True, spacing=6, run_spacing=6, controls=[pill_widgets]),
                ft.Column(spacing=8, controls=itens_widgets),
            ],
        ),
        padding_val=14,
        data="config_mobile_card_widgets",
    )

    return ft.Column(
        data="config_mobile_aba_aparencia",
        spacing=12,
        controls=[card_tema, card_modo_essencial, card_trabalho, card_widgets],
    )


# =============================================================================
# ABA 4: CONTA & SISTEMA (MOBILE)
# =============================================================================
def construir_aba_conta_mobile(
    page: ft.Page,
    pal: dict[str, Any],
) -> ft.Control:
    """
    Aba `Conta` (`Conta & Sistema`) para Mobile (`width < 1024px`, Dark & Light):
      - Dados reais do perfil do usuário (edição e salvamento via `supabase_client`)
      - Desconexão segura (limpeza de sessão + redirecionamento para Auth)
      - Modo Demo / Vitrine com trava/isolamento de segurança real
        (`E.verificar_permissao_modo_demo`, restrito a `teste@dembase.com`).
    """
    p = _normalizar_paleta(page, pal)

    user = db.usuario_atual()
    user_id = getattr(user, "id", None) if user else None
    email_str = getattr(user, "email", None) or "E-mail não informado"

    perfil_db: dict = {}
    try:
        perfil_db = db.ler_perfil() or {}
    except Exception:
        pass

    nome_atual = str(perfil_db.get("nome") or "")
    if not nome_atual and user and hasattr(user, "user_metadata") and isinstance(user.user_metadata, dict):
        nome_atual = str(user.user_metadata.get("full_name") or "")

    txt_avatar = ft.Text(
        nome_atual[0].upper() if nome_atual else "U",
        size=17,
        weight=ft.FontWeight.BOLD,
        color=p["on_primary"],
    )
    txt_nome_header = ft.Text(
        nome_atual or "Usuário DemBase",
        size=14.5,
        weight=ft.FontWeight.BOLD,
        color=p["text"],
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    txt_email_header = ft.Text(
        email_str,
        size=11.5,
        color=p["muted"],
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )

    tf_nome = ft.TextField(
        data="config_input_nome",
        label="Nome Completo",
        value=nome_atual,
        **_estilo_campo_mobile(p),
    )
    tf_email = ft.TextField(
        data="config_input_email",
        label="E-mail de Acesso",
        value=email_str,
        read_only=True,
        disabled=True,
        **_estilo_campo_mobile(p),
    )

    def _salvar_perfil(_: Any = None) -> None:
        nome_novo = (tf_nome.value or "").strip()
        if not nome_novo:
            mostrar_feedback(page, "Informe o nome.", "alerta")
            return
        try:
            db.atualizar_perfil({"nome": nome_novo})
            txt_nome_header.value = nome_novo
            txt_avatar.value = nome_novo[0].upper()
            _safe_update(page)
            mostrar_feedback(page, "Perfil atualizado com sucesso!", "sucesso")
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao atualizar perfil. Tente novamente."), "erro")

    async def _sair_app(_: Any = None) -> None:
        from core import auth_flow
        await auth_flow.realizar_logout_completo(page)

    card_perfil = _card_mobile(
        p,
        ft.Column(
            spacing=14,
            controls=[
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.CircleAvatar(radius=22, bgcolor=p["primary"], content=txt_avatar),
                        ft.Column(
                            spacing=1,
                            expand=True,
                            controls=[txt_nome_header, txt_email_header],
                        ),
                        _pill_mobile(
                            "Ativa",
                            p["nav_active_bg"],
                            p["nav_active_fg"],
                            border_color=p["nav_active_border"],
                            size=10.5,
                        ),
                    ],
                ),
                ft.Divider(height=1, color=p["border"]),
                ft.Column(spacing=10, controls=[tf_nome, tf_email]),
                ft.Column(
                    spacing=8,
                    controls=[
                        ft.Row(
                            controls=[
                                _botao_cheio_mobile(
                                    "Salvar Perfil",
                                    icone=ft.Icons.CHECK_ROUNDED,
                                    bg=p["primary"],
                                    fg=p["on_primary"],
                                    on_click=_salvar_perfil,
                                    data="config_btn_salvar_perfil",
                                    height=40,
                                )
                            ]
                        ),
                        ft.Row(
                            controls=[
                                _botao_outline_mobile(
                                    "Desconectar Conta",
                                    icone=ft.Icons.LOGOUT_ROUNDED,
                                    fg=p["error_fg"],
                                    border_color=T.cor_com_opacidade(p["error"], 0.45),
                                    on_click=_sair_app,
                                    data="config_btn_logout",
                                    height=40,
                                )
                            ]
                        ),
                    ],
                ),
            ],
        ),
        padding_val=14,
        data="config_mobile_card_perfil",
    )

    # -------------------------------------------------------------------------
    # CARD MODO DEMO / VITRINE (TRAVA DE SEGURANÇA REAL)
    # -------------------------------------------------------------------------
    txt_status_demo = ft.Text("", size=11.5, color=p["muted"])
    spinner_demo = ft.ProgressRing(width=16, height=16, stroke_width=2, color=p["primary"], visible=False)
    permitido_demo, motivo_demo = E.verificar_permissao_modo_demo(user_id, email_str)

    async def _executar_geracao() -> None:
        spinner_demo.visible = True
        txt_status_demo.value = "Gerando 15 meses de dados demo..."
        _safe_update(page)
        try:
            await asyncio.to_thread(demo_gen.gerar_perfil_vitrine, user_id, None)
            txt_status_demo.value = "Perfil Vitrine gerado com sucesso!"
            mostrar_feedback(page, "Base de demonstração gerada com sucesso!", "sucesso")
        except Exception as ex:
            msg_seg = _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível gerar os dados de demonstração.")
            txt_status_demo.value = msg_seg
            mostrar_feedback(page, msg_seg, "erro")
        finally:
            spinner_demo.visible = False
            _safe_update(page)

    async def _executar_reset() -> None:
        spinner_demo.visible = True
        txt_status_demo.value = "Limpando registros do perfil demo..."
        _safe_update(page)
        try:
            await asyncio.to_thread(demo_gen.resetar_perfil_vitrine, user_id, None)
            txt_status_demo.value = "Perfil demo resetado com sucesso!"
            mostrar_feedback(page, "Perfil demo limpo com sucesso!", "sucesso")
        except Exception as ex:
            msg_seg = _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível resetar o perfil demo.")
            txt_status_demo.value = msg_seg
            mostrar_feedback(page, msg_seg, "erro")
        finally:
            spinner_demo.visible = False
            _safe_update(page)

    def _confirmar_geracao(_: Any = None) -> None:
        ok, msg = E.verificar_permissao_modo_demo(user_id, email_str)
        if not ok:
            mostrar_feedback(page, msg, "erro")
            return
        dlg = ft.AlertDialog(
            title=ft.Text("Gerar Perfil Vitrine?", size=16.5, weight=ft.FontWeight.BOLD, color=p["text"]),
            content=ft.Text(
                "Popula 15 meses de histórico realista exclusivamente na conta de testes (teste@dembase.com).",
                size=13,
                color=p["text_sec"],
            ),
            actions=[
                ft.TextButton(
                    content=ft.Text("Cancelar", color=p["muted"]),
                    on_click=lambda _: fechar_dialogo(page, dlg),
                ),
                ft.FilledButton(
                    content=ft.Text("Confirmar e Gerar", color=p["on_primary"]),
                    style=ft.ButtonStyle(bgcolor=p["primary"], color=p["on_primary"]),
                    on_click=lambda _: (fechar_dialogo(page, dlg), page.run_task(_executar_geracao)),
                ),
            ],
        )
        abrir_dialogo(page, dlg)

    def _confirmar_reset(_: Any = None) -> None:
        ok, msg = E.verificar_permissao_modo_demo(user_id, email_str)
        if not ok:
            mostrar_feedback(page, msg, "erro")
            return
        dlg = ft.AlertDialog(
            title=ft.Text("Resetar Perfil Demo?", size=16.5, weight=ft.FontWeight.BOLD, color=p["text"]),
            content=ft.Text(
                "Limpa lançamentos, contas e cartões apenas da conta de testes (teste@dembase.com).",
                size=13,
                color=p["text_sec"],
            ),
            actions=[
                ft.TextButton(
                    content=ft.Text("Cancelar", color=p["muted"]),
                    on_click=lambda _: fechar_dialogo(page, dlg),
                ),
                ft.FilledButton(
                    content=ft.Text("Confirmar Limpeza", color="#FFFFFF"),
                    style=ft.ButtonStyle(bgcolor=p["error"], color="#FFFFFF"),
                    on_click=lambda _: (fechar_dialogo(page, dlg), page.run_task(_executar_reset)),
                ),
            ],
        )
        abrir_dialogo(page, dlg)

    def _tile_recurso_demo(icone: Any, titulo: str, cor_ico: str) -> ft.Container:
        return ft.Container(
            expand=True,
            padding=pad(h=10, v=9),
            bgcolor=p["subcard"],
            border_radius=10,
            border=borda(1, p["border"]),
            content=ft.Row(
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Icon(icone, size=15, color=cor_ico),
                    ft.Container(
                        expand=True,
                        content=ft.Text(
                            titulo,
                            size=11.5,
                            weight=ft.FontWeight.W_600,
                            color=p["text"],
                            max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS,
                        ),
                    ),
                ],
            ),
        )

    status_demo_ctrl: ft.Control = (
        ft.Container(expand=True, content=txt_status_demo)
        if permitido_demo
        else ft.Container(
            expand=True,
            tooltip=motivo_demo,
            content=ft.Text(
                "Bloqueado fora da conta de testes",
                size=11.5,
                color=p["muted"],
                max_lines=2,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
        )
    )

    card_demo = _card_mobile(
        p,
        ft.Column(
            spacing=12,
            controls=[
                ft.Row(
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        _icon_box(
                            ft.Icons.AUTO_FIX_HIGH_ROUNDED,
                            bg=p["demo_badge_bg"],
                            fg=p["demo_badge_fg"],
                        ),
                        ft.Column(
                            spacing=2,
                            expand=True,
                            controls=[
                                ft.Text(
                                    "Modo Demo / Vitrine",
                                    size=15,
                                    weight=ft.FontWeight.BOLD,
                                    color=p["text"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.Text(
                                    "15 meses narrativos em conta isolada",
                                    size=11.5,
                                    color=p["muted"],
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                            ],
                        ),
                    ],
                ),
                ft.Row(
                    wrap=True,
                    spacing=6,
                    run_spacing=6,
                    controls=[
                        _pill_mobile(
                            "15 Meses Narrativos",
                            p["nav_active_bg"],
                            p["nav_active_fg"],
                            border_color=p["nav_active_border"],
                            size=10.5,
                        ),
                        _pill_mobile(
                            "Ambiente Isolado",
                            p["demo_badge_bg"],
                            p["demo_badge_fg"],
                            border_color=p["demo_border"],
                            size=10.5,
                        ),
                    ],
                ),
                ft.Container(
                    padding=pad(h=12, v=10),
                    bgcolor=p["shield_bg"],
                    border_radius=12,
                    border=borda(1, p["shield_border"]),
                    content=ft.Row(
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        controls=[
                            ft.Icon(ft.Icons.VERIFIED_USER_OUTLINED, size=17, color=p["shield_fg"]),
                            ft.Container(
                                expand=True,
                                content=ft.Text(
                                    "Isolamento Absoluto de Dados — Esta rotina atua exclusivamente na conta de testes (teste@dembase.com). Seus dados reais ficam 100% protegidos.",
                                    size=12,
                                    color=p["text"],
                                ),
                            ),
                        ],
                    ),
                ),
                ft.Column(
                    spacing=8,
                    controls=[
                        ft.Row(
                            spacing=8,
                            controls=[
                                _tile_recurso_demo(ft.Icons.GROUP_OUTLINED, "Multi-Perfis", "#3B82F6"),
                                _tile_recurso_demo(ft.Icons.SHOW_CHART_ROUNDED, "Curva Narrativa", p["primary"]),
                            ],
                        ),
                        ft.Row(
                            spacing=8,
                            controls=[
                                _tile_recurso_demo(ft.Icons.CREDIT_CARD_ROUNDED, "Cartões & Parcelas", "#A855F7"),
                                _tile_recurso_demo(ft.Icons.SAVINGS_OUTLINED, "Investimentos", p["cyan"]),
                            ],
                        ),
                    ],
                ),
                ft.Column(
                    spacing=8,
                    controls=[
                        ft.Row(
                            controls=[
                                _botao_cheio_mobile(
                                    "Gerar Dados Demo (15 Meses)",
                                    icone=ft.Icons.BOLT_ROUNDED,
                                    bg=p["primary"],
                                    fg=p["on_primary"],
                                    on_click=_confirmar_geracao,
                                    data="config_btn_demo_gerar",
                                    height=40,
                                )
                            ]
                        ),
                        ft.Row(
                            controls=[
                                _botao_outline_mobile(
                                    "Resetar Perfil Demo",
                                    icone=ft.Icons.DELETE_SWEEP_OUTLINED,
                                    fg=p["error_fg"],
                                    border_color=T.cor_com_opacidade(p["error"], 0.45),
                                    on_click=_confirmar_reset,
                                    data="config_btn_demo_resetar",
                                    height=40,
                                )
                            ]
                        ),
                    ],
                ),
                ft.Row(
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[spinner_demo, status_demo_ctrl],
                ),
            ],
        ),
        padding_val=14,
        border_color=p["demo_border"],
        data="config_mobile_card_demo",
    )

    card_demo.visible = bool(permitido_demo)
    return ft.Column(
        data="config_mobile_aba_conta",
        spacing=12,
        controls=[card_perfil, card_demo],
    )
