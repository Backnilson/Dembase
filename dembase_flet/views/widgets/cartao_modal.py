"""
=============================================================================
DemBase v3 — views/widgets/cartao_modal.py (Flet 1.0.1)
Modal "+ Novo Cartão" / "Editar Cartão" com:
- Preview do Cartão Físico ao Vivo no topo (reutilizando `physical_card.py`).
- Seletor de Estilo Visual em 2 abas limpas:
    1) Estilos Prontos (8 gradientes de `CARD_STYLE_PRESETS` + auto-sugestão
       inteligente via `suggest_card_preset(nome)` enquanto não personalizado).
    2) Personalizar (2 a 3 cores: Cor 1, Cor 2 e Cor 3 opcional, paleta curada
       + campo HEX opcional, com trava automática de contraste WCAG).
- Dropdown opcional "Conta Bancária Vinculada" ("Nenhuma / Independente" + contas).
- Contraste Light Mode WCAG AA+: botão primário #059669 com texto branco #FFFFFF.
- 100% blindado contra Gray Box (Flet 1.0.1).
=============================================================================
"""
from __future__ import annotations

from typing import Callable

import flet as ft

from core import theme as T
from core.card_styles import (
    BANDEIRAS_CARTAO,
    CARD_STYLE_PRESETS,
    CURATED_CUSTOM_COLORS,
    DEFAULT_CARD_PRESET,
    get_card_foreground_colors,
    normalize_hex_color,
    resolve_card_gradient_colors,
    sanitize_ultimos_digitos,
    suggest_card_preset,
)
from core import security as _sec
from core.guard import proteger_clique
from views.widgets.physical_card import build_physical_card
import services.supabase_client as db


def _parse_float_br(raw: str | None, default: float = 0.0) -> float:
    if not raw:
        return default
    texto = str(raw).replace("R$", "").strip()
    if "," in texto and "." in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif "," in texto:
        texto = texto.replace(",", ".")
    try:
        return float(texto)
    except ValueError:
        return default


def _parse_int_day(raw: str | None, default: int = 10) -> int:
    try:
        val = int(str(raw or "").strip())
        return max(1, min(31, val))
    except ValueError:
        return default


def _find_matching_preset_id(c1: str, c2: str, c3: str | None) -> str | None:
    if c3:
        return None
    n1 = normalize_hex_color(c1)
    n2 = normalize_hex_color(c2)
    for preset in CARD_STYLE_PRESETS:
        if preset["cor_primaria"] == n1 and preset["cor_secundaria"] == n2:
            return preset["id"]
    return None


def build_cartao_modal(
    page: ft.Page | None,
    *,
    cartao_edicao: dict | None = None,
    contas: list[dict] | None = None,
    contas_disponiveis: list[dict] | None = None,
    is_dark: bool | None = None,
    on_saved: Callable[[dict], None] | None = None,
    on_close: Callable | None = None,
) -> ft.AlertDialog:
    """
    Constrói o `ft.AlertDialog` do modal de criação/edição de cartão com preview ao vivo.
    Pode ser instanciado também em testes unitários (com `page=None`) para validação
    da árvore Flet (Anti-Gray-Box e contraste Dark/Light).
    """
    eh_edicao = isinstance(cartao_edicao, dict) and bool(cartao_edicao.get("id"))
    dados_ini = cartao_edicao if isinstance(cartao_edicao, dict) else {}

    tokens = T.get_desktop_tokens(is_dark if is_dark is not None else page)
    escuro = bool(tokens["is_dark"])

    # Botão primário com contraste garantido (#059669 + #FFFFFF no Light Mode)
    btn_primary_bg = tokens["primary"] if escuro else "#059669"
    btn_primary_fg = tokens["on_primary"] if escuro else "#FFFFFF"

    # Carrega contas se não foram fornecidas
    contas_src = contas if contas is not None else contas_disponiveis
    if contas_src is not None:
        lista_contas = [c for c in contas_src if isinstance(c, dict)]
    elif page is not None:
        try:
            lista_contas = db.listar_contas() or []
        except Exception:
            lista_contas = []
    else:
        lista_contas = []

    contas_por_id = {
        str(c.get("id")): str(c.get("nome") or "")
        for c in lista_contas
        if c.get("id") is not None
    }

    # Cores iniciais do cartão
    if eh_edicao:
        cores_ini = resolve_card_gradient_colors(dados_ini)
        c1_ini = cores_ini[0]
        c2_ini = cores_ini[1] if len(cores_ini) > 1 else cores_ini[0]
        c3_ini = cores_ini[2] if len(cores_ini) > 2 else None
    else:
        c1_ini = DEFAULT_CARD_PRESET["cor_primaria"]
        c2_ini = DEFAULT_CARD_PRESET["cor_secundaria"]
        c3_ini = None

    preset_ini_id = _find_matching_preset_id(c1_ini, c2_ini, c3_ini)
    aba_estilo_ini = "custom" if (eh_edicao and preset_ini_id is None) else "presets"

    state = {
        "cor_primaria": c1_ini,
        "cor_secundaria": c2_ini,
        "cor_terciaria": c3_ini,
        "preset_id": preset_ini_id,
        "aba_estilo": aba_estilo_ini,     # "presets" | "custom"
        "slot_ativo": 1,                  # 1 | 2 | 3
        "manual_style": eh_edicao,        # Se True, auto-sugestão não sobrescreve
        "auto_sugerido": False,
    }

    # Helpers de estilo de campo isolados nos tokens do tema atual
    def _field_kwargs(**extra) -> dict:
        base = dict(
            border_color=tokens["outline"],
            focused_border_color=tokens["primary"],
            border_radius=12,
            filled=True,
            fill_color=tokens["surface_container_high"],
            cursor_color=tokens["primary"],
            text_size=13.5,
            color=tokens["on_surface"],
            label_style=ft.TextStyle(color=tokens["on_surface_variant"], size=12.5),
            hint_style=ft.TextStyle(color=tokens["on_surface_variant"], size=12),
            content_padding=T.pad(h=14, v=12),
        )
        base.update(extra)
        return base

    def _dropdown_kwargs(**extra) -> dict:
        base = dict(
            border_color=tokens["outline"],
            focused_border_color=tokens["primary"],
            border_radius=12,
            filled=True,
            fill_color=tokens["surface_container_high"],
            text_size=13.5,
            color=tokens["on_surface"],
            label_style=ft.TextStyle(color=tokens["on_surface_variant"], size=12.5),
            hint_style=ft.TextStyle(color=tokens["on_surface_variant"], size=12),
            content_padding=T.pad(h=14, v=12),
        )
        base.update(extra)
        return base

    def _safe_update(ctrl: ft.Control | None = None):
        try:
            if ctrl is not None:
                ctrl.update()
            elif page is not None:
                page.update()
        except Exception:
            pass

    # ── Preview ao vivo ──────────────────────────────────────────────────────
    page_w = getattr(page, "width", None) if page is not None else None
    largura_modal = min(520, int(page_w - 32)) if (page_w and page_w < 580) else 520
    preview_w = float(min(320, max(260, largura_modal - 24)))
    preview_h = 172.0

    preview_holder = ft.Container(
        alignment=T.centro(),
        padding=T.pad(bottom=4),
    )

    # ── Campos do formulário ─────────────────────────────────────────────────
    bandeira_ini = str(dados_ini.get("bandeira") or "mastercard").strip().lower()
    ids_bandeiras = {b["id"] for b in BANDEIRAS_CARTAO}
    if bandeira_ini not in ids_bandeiras:
        bandeira_ini = "outro"

    conta_ini = str(dados_ini.get("conta_id") or dados_ini.get("conta_debito_id") or "")
    if conta_ini and conta_ini not in contas_por_id:
        conta_ini = ""

    txt_nome = ft.TextField(
        label="Nome do Cartão *",
        hint_text="Ex: Nubank, Santander Master, Itaú",
        value=str(dados_ini.get("nome") or ""),
        **_field_kwargs(),
    )

    txt_ultimos = ft.TextField(
        label="Últimos 4 dígitos",
        hint_text="Ex: 0362",
        max_length=4,
        keyboard_type=ft.KeyboardType.NUMBER,
        value=sanitize_ultimos_digitos(dados_ini.get("ultimos_digitos")) or "",
        **_field_kwargs(),
    )

    dd_bandeira = ft.Dropdown(
        label="Bandeira",
        options=[ft.dropdown.Option(key=b["id"], text=b["label"]) for b in BANDEIRAS_CARTAO],
        value=bandeira_ini,
        **_dropdown_kwargs(),
    )

    limite_ini_val = dados_ini.get("limite_total")
    txt_limite = ft.TextField(
        label="Limite Total (R$) *",
        hint_text="Ex: 5000,00",
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix="R$ ",
        value=(f"{float(limite_ini_val):.2f}".replace(".", ",") if eh_edicao and limite_ini_val is not None else ""),
        **_field_kwargs(),
    )

    txt_fechamento = ft.TextField(
        label="Dia Fechamento *",
        hint_text="1 a 31",
        keyboard_type=ft.KeyboardType.NUMBER,
        value=str(dados_ini.get("dia_fechamento") or 1),
        **_field_kwargs(),
    )

    txt_vencimento = ft.TextField(
        label="Dia Vencimento *",
        hint_text="1 a 31",
        keyboard_type=ft.KeyboardType.NUMBER,
        value=str(dados_ini.get("dia_vencimento") or 10),
        **_field_kwargs(),
    )

    opts_contas = [ft.dropdown.Option(key="", text="Nenhuma / Independente")] + [
        ft.dropdown.Option(key=str(c["id"]), text=str(c.get("nome") or "Conta"))
        for c in lista_contas
        if c.get("id") is not None
    ]
    dd_conta = ft.Dropdown(
        label="Conta Bancária Vinculada (Opcional)",
        options=opts_contas,
        value=conta_ini,
        **_dropdown_kwargs(),
    )

    # ── Montagem do dict de preview em tempo real ────────────────────────────
    def _build_preview_data() -> dict:
        lim_total = max(0.0, _parse_float_br(txt_limite.value, 0.0))
        if eh_edicao:
            old_total = max(0.0, _parse_float_br(str(dados_ini.get("limite_total") or 0), 0.0))
            old_disp = _parse_float_br(str(dados_ini.get("limite_disponivel") or old_total), old_total)
            usado = max(0.0, old_total - old_disp)
            lim_disp = max(0.0, lim_total - usado) if lim_total > 0 else 0.0
            fatura_prev = _parse_float_br(str(dados_ini.get("fatura_atual") or 0), 0.0)
        else:
            lim_disp = lim_total
            fatura_prev = 0.0

        cid = str(dd_conta.value or "").strip()
        return {
            "nome": (txt_nome.value or "").strip() or "Novo Cartão",
            "bandeira": dd_bandeira.value or "mastercard",
            "ultimos_digitos": sanitize_ultimos_digitos(txt_ultimos.value),
            "limite_total": lim_total,
            "limite_disponivel": lim_disp,
            "fatura_atual": fatura_prev,
            "dia_fechamento": _parse_int_day(txt_fechamento.value, 1),
            "dia_vencimento": _parse_int_day(txt_vencimento.value, 10),
            "conta_id": cid or None,
            "conta_nome": contas_por_id.get(cid) if cid else None,
            "cor_primaria": state["cor_primaria"],
            "cor_secundaria": state["cor_secundaria"],
            "cor_terciaria": state["cor_terciaria"],
        }

    def _atualizar_preview(atualizar_ui: bool = True):
        prev_data = _build_preview_data()
        preview_holder.content = build_physical_card(
            prev_data,
            fatura_atual=prev_data["fatura_atual"],
            conta_nome=prev_data["conta_nome"],
            is_dark=escuro,
            width=preview_w,
            height=preview_h,
            preview_mode=True,
            show_menu=False,
        )
        if atualizar_ui:
            _safe_update(preview_holder)

    # ── Seletor de Estilo Visual (2 abas: Estilos Prontos | Personalizar) ────
    txt_preset_legenda = ft.Text(
        "",
        size=11.5,
        color=tokens["on_surface_variant"],
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
    )
    row_presets = ft.Row(wrap=True, spacing=10, run_spacing=10, controls=[])

    txt_hex_custom = ft.TextField(
        label="Cor HEX",
        hint_text="#0F172A",
        width=140,
        max_length=7,
        **_field_kwargs(content_padding=T.pad(h=12, v=10), text_size=12.5),
    )
    badge_contraste = ft.Container(
        border_radius=999,
        padding=T.pad(h=10, v=4),
        bgcolor=tokens["surface_container_high"],
        border=T.borda(1, tokens["outline"]),
    )
    row_slots = ft.Row(spacing=8, wrap=True, controls=[])
    row_paleta_curada = ft.Row(wrap=True, spacing=8, run_spacing=8, controls=[])

    def _slot_key(slot_num: int) -> str:
        return {1: "cor_primaria", 2: "cor_secundaria", 3: "cor_terciaria"}[slot_num]

    def _get_active_colors() -> list[str]:
        cols = [state["cor_primaria"], state["cor_secundaria"]]
        if state["cor_terciaria"]:
            cols.append(state["cor_terciaria"])
        return cols

    def _render_presets_tab():
        swatches: list[ft.Control] = []
        nome_ativo = "Personalizado"
        for preset in CARD_STYLE_PRESETS:
            pid = preset["id"]
            selecionado = state["preset_id"] == pid
            if selecionado:
                nome_ativo = preset["nome"]
            swatches.append(
                ft.Container(
                    width=36,
                    height=36,
                    border_radius=18,
                    tooltip=preset["nome"],
                    ink=True,
                    gradient=ft.LinearGradient(
                        begin=ft.Alignment(-1.0, -1.0),
                        end=ft.Alignment(1.0, 1.0),
                        colors=list(preset["colors"]),
                    ),
                    border=T.borda(2.5, tokens["primary"] if selecionado else tokens["outline"]),
                    alignment=T.centro(),
                    content=(
                        ft.Icon(ft.Icons.CHECK_ROUNDED, size=16, color="#FFFFFF")
                        if selecionado
                        else None
                    ),
                    on_click=lambda _, p=preset: _selecionar_preset(p, manual=True),
                )
            )
        row_presets.controls = swatches
        sufixo = " · Sugerido automaticamente" if state["auto_sugerido"] else ""
        txt_preset_legenda.value = f"Estilo selecionado: {nome_ativo}{sufixo}"

    def _render_custom_tab():
        # Slots Cor 1, Cor 2 e Cor 3 (opcional)
        slots_controls: list[ft.Control] = []
        for slot_num, rotulo in ((1, "Cor 1"), (2, "Cor 2")):
            hex_val = state[_slot_key(slot_num)]
            ativo = state["slot_ativo"] == slot_num
            slots_controls.append(
                ft.Container(
                    border_radius=10,
                    padding=T.pad(h=10, v=6),
                    bgcolor=tokens["primary_container"] if ativo else tokens["surface_container_high"],
                    border=T.borda(1.5 if ativo else 1, tokens["primary"] if ativo else tokens["outline"]),
                    ink=True,
                    on_click=lambda _, sn=slot_num: _selecionar_slot(sn),
                    content=ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=14,
                                height=14,
                                border_radius=7,
                                bgcolor=hex_val,
                                border=T.borda(1, tokens["outline_variant"]),
                            ),
                            ft.Text(
                                rotulo,
                                size=12,
                                weight=ft.FontWeight.W_600 if ativo else ft.FontWeight.W_500,
                                color=tokens["on_primary_container"] if ativo else tokens["on_surface"],
                            ),
                        ],
                    ),
                )
            )

        # Slot 3 (Opcional)
        c3 = state["cor_terciaria"]
        if c3:
            ativo3 = state["slot_ativo"] == 3
            slots_controls.append(
                ft.Container(
                    border_radius=10,
                    padding=T.pad(h=10, v=6),
                    bgcolor=tokens["primary_container"] if ativo3 else tokens["surface_container_high"],
                    border=T.borda(1.5 if ativo3 else 1, tokens["primary"] if ativo3 else tokens["outline"]),
                    ink=True,
                    on_click=lambda _: _selecionar_slot(3),
                    content=ft.Row(
                        spacing=6,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Container(
                                width=14,
                                height=14,
                                border_radius=7,
                                bgcolor=c3,
                                border=T.borda(1, tokens["outline_variant"]),
                            ),
                            ft.Text(
                                "Cor 3",
                                size=12,
                                weight=ft.FontWeight.W_600 if ativo3 else ft.FontWeight.W_500,
                                color=tokens["on_primary_container"] if ativo3 else tokens["on_surface"],
                            ),
                            ft.Container(
                                width=18,
                                height=18,
                                border_radius=9,
                                alignment=T.centro(),
                                tooltip="Remover 3ª cor",
                                on_click=lambda _: _remover_cor_3(),
                                content=ft.Icon(
                                    ft.Icons.CLOSE_ROUNDED,
                                    size=13,
                                    color=tokens["on_surface_variant"],
                                ),
                            ),
                        ],
                    ),
                )
            )
        else:
            slots_controls.append(
                ft.Container(
                    border_radius=10,
                    padding=T.pad(h=10, v=6),
                    bgcolor=tokens["surface_container"],
                    border=T.borda(1, tokens["outline"]),
                    ink=True,
                    on_click=lambda _: _ativar_cor_3(),
                    content=ft.Row(
                        spacing=4,
                        tight=True,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Icon(ft.Icons.ADD_ROUNDED, size=14, color=tokens["primary"]),
                            ft.Text("+ 3ª cor", size=12, weight=ft.FontWeight.W_600, color=tokens["primary"]),
                        ],
                    ),
                )
            )

        row_slots.controls = slots_controls

        cor_atual_slot = state[_slot_key(state["slot_ativo"])] or state["cor_primaria"]
        txt_hex_custom.value = cor_atual_slot

        # Paleta curada
        row_paleta_curada.controls = [
            ft.Container(
                width=26,
                height=26,
                border_radius=13,
                bgcolor=hex_c,
                tooltip=hex_c,
                ink=True,
                border=T.borda(
                    2.5 if hex_c == cor_atual_slot else 1,
                    tokens["primary"] if hex_c == cor_atual_slot else tokens["outline_variant"],
                ),
                on_click=lambda _, hc=hex_c: _aplicar_cor_custom(hc),
            )
            for hex_c in CURATED_CUSTOM_COLORS
        ]

        # Indicador de contraste automático WCAG
        fg = get_card_foreground_colors(_get_active_colors())
        modo_txt = "Texto escuro (fundo claro)" if fg["is_light"] else "Texto claro (fundo escuro)"
        badge_contraste.content = ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    width=10,
                    height=10,
                    border_radius=5,
                    bgcolor=fg["primary"],
                    border=T.borda(1, tokens["outline_variant"]),
                ),
                ft.Text(
                    f"Contraste automático: {modo_txt}",
                    size=11,
                    weight=ft.FontWeight.W_600,
                    color=tokens["on_surface_variant"],
                ),
            ],
        )

    def _selecionar_preset(preset: dict, manual: bool = True):
        state["cor_primaria"] = preset["cor_primaria"]
        state["cor_secundaria"] = preset["cor_secundaria"]
        state["cor_terciaria"] = preset.get("cor_terciaria")
        state["preset_id"] = preset["id"]
        if manual:
            state["manual_style"] = True
            state["auto_sugerido"] = False
        else:
            state["auto_sugerido"] = True
        _render_presets_tab()
        _render_custom_tab()
        _atualizar_preview(atualizar_ui=True)
        _safe_update(container_estilo_conteudo)

    def _selecionar_slot(slot_num: int):
        state["slot_ativo"] = slot_num
        _render_custom_tab()
        _safe_update(container_estilo_conteudo)

    def _ativar_cor_3():
        state["cor_terciaria"] = state["cor_terciaria"] or "#064E3B"
        state["slot_ativo"] = 3
        state["preset_id"] = None
        state["manual_style"] = True
        state["auto_sugerido"] = False
        _render_custom_tab()
        _atualizar_preview(atualizar_ui=True)
        _safe_update(container_estilo_conteudo)

    def _remover_cor_3():
        state["cor_terciaria"] = None
        if state["slot_ativo"] == 3:
            state["slot_ativo"] = 2
        state["preset_id"] = _find_matching_preset_id(state["cor_primaria"], state["cor_secundaria"], None)
        state["manual_style"] = True
        _render_presets_tab()
        _render_custom_tab()
        _atualizar_preview(atualizar_ui=True)
        _safe_update(container_estilo_conteudo)

    def _aplicar_cor_custom(hex_raw: str):
        norm = normalize_hex_color(hex_raw)
        if not norm:
            return
        state[_slot_key(state["slot_ativo"])] = norm
        state["preset_id"] = _find_matching_preset_id(
            state["cor_primaria"], state["cor_secundaria"], state["cor_terciaria"]
        )
        state["manual_style"] = True
        state["auto_sugerido"] = False
        _render_presets_tab()
        _render_custom_tab()
        _atualizar_preview(atualizar_ui=True)
        _safe_update(container_estilo_conteudo)

    def _on_hex_change(e):
        norm = normalize_hex_color(e.control.value)
        if norm:
            state[_slot_key(state["slot_ativo"])] = norm
            state["preset_id"] = _find_matching_preset_id(
                state["cor_primaria"], state["cor_secundaria"], state["cor_terciaria"]
            )
            state["manual_style"] = True
            state["auto_sugerido"] = False
            _render_presets_tab()
            _render_custom_tab()
            _atualizar_preview(atualizar_ui=True)
            _safe_update(container_estilo_conteudo)

    txt_hex_custom.on_change = _on_hex_change

    # Abas do seletor de estilo
    painel_presets = ft.Column(
        spacing=8,
        tight=True,
        controls=[row_presets, txt_preset_legenda],
    )
    painel_custom = ft.Column(
        spacing=10,
        tight=True,
        controls=[
            row_slots,
            row_paleta_curada,
            ft.Row(
                spacing=10,
                wrap=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[txt_hex_custom, badge_contraste],
            ),
        ],
    )

    container_estilo_conteudo = ft.Container(
        padding=T.pad(top=8),
        content=painel_presets if state["aba_estilo"] == "presets" else painel_custom,
    )

    btn_tab_presets = ft.Container(
        border_radius=999,
        padding=T.pad(h=12, v=6),
        ink=True,
    )
    btn_tab_custom = ft.Container(
        border_radius=999,
        padding=T.pad(h=12, v=6),
        ink=True,
    )

    def _sync_style_tabs():
        is_presets = state["aba_estilo"] == "presets"
        btn_tab_presets.bgcolor = btn_primary_bg if is_presets else "transparent"
        btn_tab_presets.content = ft.Text(
            "Estilos Prontos",
            size=12,
            weight=ft.FontWeight.W_600,
            color=btn_primary_fg if is_presets else tokens["on_surface_variant"],
        )
        btn_tab_custom.bgcolor = btn_primary_bg if not is_presets else "transparent"
        btn_tab_custom.content = ft.Text(
            "Personalizar (2 a 3 cores)",
            size=12,
            weight=ft.FontWeight.W_600,
            color=btn_primary_fg if not is_presets else tokens["on_surface_variant"],
        )
        container_estilo_conteudo.content = painel_presets if is_presets else painel_custom

    def _mudar_aba_estilo(aba: str):
        state["aba_estilo"] = aba
        _sync_style_tabs()
        _safe_update(barra_abas_estilo)
        _safe_update(container_estilo_conteudo)

    btn_tab_presets.on_click = lambda _: _mudar_aba_estilo("presets")
    btn_tab_custom.on_click = lambda _: _mudar_aba_estilo("custom")

    barra_abas_estilo = ft.Container(
        border_radius=999,
        padding=T.pad(all_=3),
        bgcolor=tokens["surface_container_high"],
        border=T.borda(1, tokens["outline"]),
        content=ft.Row(
            spacing=4,
            tight=True,
            controls=[btn_tab_presets, btn_tab_custom],
        ),
    )

    # ── Eventos reativos dos campos -> Preview + Auto-sugestão ───────────────
    def _on_nome_change(_):
        if not state["manual_style"]:
            sugerido = suggest_card_preset(txt_nome.value)
            if sugerido is not None:
                _selecionar_preset(sugerido, manual=False)
                return
        _atualizar_preview(atualizar_ui=True)

    txt_nome.on_change = _on_nome_change
    txt_ultimos.on_change = lambda _: _atualizar_preview(atualizar_ui=True)
    dd_bandeira.on_change = lambda _: _atualizar_preview(atualizar_ui=True)
    txt_limite.on_change = lambda _: _atualizar_preview(atualizar_ui=True)
    txt_vencimento.on_change = lambda _: _atualizar_preview(atualizar_ui=True)
    dd_conta.on_change = lambda _: _atualizar_preview(atualizar_ui=True)

    # Renderização inicial dos painéis e preview
    _render_presets_tab()
    _render_custom_tab()
    _sync_style_tabs()
    _atualizar_preview(atualizar_ui=False)

    # ── Persistência (Criar / Atualizar Cartão) ──────────────────────────────
    def _fechar(_=None):
        if page is not None:
            T.fechar_dialogo(page, modal)
        if on_close is not None:
            try:
                on_close()
            except Exception:
                pass

    @proteger_clique
    def _salvar(_):
        nome = (txt_nome.value or "").strip()
        if not nome:
            if page is not None:
                T.mostrar_feedback(page, "Informe o nome do cartão.", "alerta")
            return

        limite_num = _parse_float_br(txt_limite.value, 0.0)
        if limite_num <= 0:
            if page is not None:
                T.mostrar_feedback(page, "Informe um limite válido maior que zero.", "alerta")
            return

        try:
            fech = int(str(txt_fechamento.value or "").strip() or 1)
            venc = int(str(txt_vencimento.value or "").strip() or 10)
            if not (1 <= fech <= 31 and 1 <= venc <= 31):
                raise ValueError
        except ValueError:
            if page is not None:
                T.mostrar_feedback(page, "Dias de fechamento e vencimento devem ser entre 1 e 31.", "alerta")
            return

        conta_sel = str(dd_conta.value or "").strip() or None
        ultimos_limpos = sanitize_ultimos_digitos(txt_ultimos.value)

        dados = {
            "nome": nome,
            "bandeira": db.normalizar_bandeira_cartao(dd_bandeira.value),
            "ultimos_digitos": ultimos_limpos,
            "cor": state["cor_primaria"],
            "cor_primaria": state["cor_primaria"],
            "cor_secundaria": state["cor_secundaria"],
            "cor_terciaria": state["cor_terciaria"],
            "icone": "credit_card",
            "limite_total": limite_num,
            "dia_fechamento": fech,
            "dia_vencimento": venc,
            "conta_id": conta_sel,
            "conta_debito_id": conta_sel,
            "ativo": True,
        }

        try:
            if eh_edicao:
                old_total = _parse_float_br(str(dados_ini.get("limite_total") or 0), 0.0)
                old_disp = _parse_float_br(str(dados_ini.get("limite_disponivel") or old_total), old_total)
                usado = max(0.0, old_total - old_disp)
                dados["limite_disponivel"] = max(0.0, limite_num - usado)
                resp = db.atualizar_cartao(dados_ini["id"], dados)
                if not (resp and resp.data):
                    raise RuntimeError("O banco de dados não confirmou a atualização do cartão.")
                msg_ok = "Cartão atualizado com sucesso!"
            else:
                dados["limite_disponivel"] = limite_num
                resp = db.criar_cartao(dados)
                if not (resp and resp.data):
                    raise RuntimeError("O banco de dados não confirmou a criação do cartão.")
                msg_ok = "Cartão criado com sucesso!"

            _fechar()
            if page is not None:
                T.mostrar_feedback(page, msg_ok, "sucesso")
            if on_saved is not None:
                on_saved(dados)
        except Exception as ex:
            if page is not None:
                T.mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao salvar cartão. Tente novamente."), "erro")

    # ── Layout final do modal ────────────────────────────────────────────────
    grid_campos = ft.ResponsiveRow(
        columns=12,
        spacing=10,
        run_spacing=10,
        controls=[
            ft.Container(content=txt_nome, col={"xs": 12, "sm": 8}),
            ft.Container(content=txt_ultimos, col={"xs": 12, "sm": 4}),
            ft.Container(content=dd_bandeira, col={"xs": 12, "sm": 6}),
            ft.Container(content=txt_limite, col={"xs": 12, "sm": 6}),
            ft.Container(content=txt_fechamento, col={"xs": 6, "sm": 6}),
            ft.Container(content=txt_vencimento, col={"xs": 6, "sm": 6}),
            ft.Container(content=dd_conta, col={"xs": 12}),
        ],
    )

    secao_estilo = ft.Column(
        spacing=6,
        tight=True,
        controls=[
            ft.Text(
                "Estilo Visual do Cartão",
                size=12.5,
                weight=ft.FontWeight.W_600,
                color=tokens["on_surface"],
            ),
            barra_abas_estilo,
            container_estilo_conteudo,
        ],
    )

    titulo_modal = "Editar Cartão" if eh_edicao else "Novo Cartão"
    modal = ft.AlertDialog(
        bgcolor=tokens["surface_container"],
        title=ft.Text(
            titulo_modal,
            color=tokens["on_surface"],
            size=18,
            weight=ft.FontWeight.W_700,
        ),
        content=ft.Container(
            width=largura_modal,
            content=ft.Column(
                spacing=14,
                tight=True,
                scroll=ft.ScrollMode.AUTO,
                controls=[
                    preview_holder,
                    grid_campos,
                    ft.Divider(height=1, color=tokens["outline"]),
                    secao_estilo,
                ],
            ),
        ),
        actions=[
            ft.TextButton(
                content=ft.Text("Cancelar", color=tokens["on_surface_variant"]),
                on_click=_fechar,
            ),
            ft.FilledButton(
                content=ft.Text(
                    "Salvar Cartão",
                    color=btn_primary_fg,
                    weight=ft.FontWeight.W_600,
                ),
                style=ft.ButtonStyle(
                    bgcolor=btn_primary_bg,
                    color=btn_primary_fg,
                    shape=ft.RoundedRectangleBorder(radius=10),
                    padding=T.pad(h=18, v=12),
                ),
                on_click=_salvar,
            ),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    return modal


def abrir_modal_cartao(
    page: ft.Page,
    *,
    cartao_edicao: dict | None = None,
    contas: list[dict] | None = None,
    contas_disponiveis: list[dict] | None = None,
    is_dark: bool | None = None,
    on_saved: Callable[[dict], None] | None = None,
) -> ft.AlertDialog:
    """Abre o modal de cadastro/edição de cartão na página ativa (Flet 1.0.1)."""
    modal = build_cartao_modal(
        page,
        cartao_edicao=cartao_edicao,
        contas=contas,
        contas_disponiveis=contas_disponiveis,
        is_dark=is_dark,
        on_saved=on_saved,
    )
    T.abrir_dialogo(page, modal)
    return modal
