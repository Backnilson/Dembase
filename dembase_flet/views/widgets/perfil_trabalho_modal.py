"""
=============================================================================
DemBase v3 — views/widgets/perfil_trabalho_modal.py  (Flet 1.0.1)
Modal Responsivo (BottomSheet mobile / AlertDialog desktop) para criação e
edição de Perfis de Trabalho:
- 2 tipos: 'veiculo_app' (Veículo / App) e 'servicos' (Renda Extra / Serviços)
- Vínculo obrigatório à pessoa (membro_id)
- Seleção ou criação inline de Categoria/Subcategoria Âncora exclusiva
- Gestão de Fontes / Apps (nome + prazo de repasse em dias)
- Configuração modular de Campos Extras (toggles persistentes sem perder histórico)
=============================================================================
"""
from __future__ import annotations

from typing import Callable, Optional

import flet as ft

from core import theme as T
from core.theme import (
    pad,
    borda,
    campo_estilo,
    dropdown_estilo,
    botao_primario,
    botao_outline,
    mostrar_feedback,
)
from core import security as _sec
from core import theme_tokens as TT
from core.responsive import is_mobile
import services.supabase_client as db


_EMOJIS_TRABALHO = ["🏍️", "🚗", "✂️", "💼", "🎧", "🛠️", "📦", "💻", "📸", "🎸", "🚚", "💈", "🍳"]

_CORES_TRABALHO = [
    "#38BDF8",
    "#C084FC",
    "#2DD4BF",
    "#FB923C",
    "#FBBF24",
    "#34D399",
    "#60A5FA",
    "#F472B6",
]

_CAMPOS_EXTRAS_META: list[dict] = [
    {"chave": "km_rodados", "label": "KM Rodados", "sub": "Calcula R$/KM bruto e líquido", "tipo_num": None},
    {"chave": "horas_trabalhadas", "label": "Horas Trabalhadas", "sub": "Calcula R$/hora e R$/minuto", "tipo_num": None},
    {"chave": "qtd_corridas", "label": "Qtd. Corridas / Serviços", "sub": "Calcula Ticket Médio por atendimento", "tipo_num": None},
    {"chave": "consumo_kml", "label": "Combustível (KM/L)", "sub": "Acompanha eficiência de consumo do veículo", "tipo_num": None},
    {"chave": "meta_diaria", "label": "Meta Diária (R$)", "sub": "Barra de progresso diária no painel", "tipo_num": "meta_diaria_valor", "hint": "Ex: 200,00"},
    {"chave": "meta_semanal", "label": "Meta Semanal (R$)", "sub": "Barra de progresso semanal no painel", "tipo_num": "meta_semanal_valor", "hint": "Ex: 1200,00"},
    {"chave": "manutencao_km", "label": "Reserva Manutenção (R$/KM)", "sub": "Estima custo de desgaste por KM", "tipo_num": "manutencao_custo_por_km", "hint": "Ex: 0,25"},
    {"chave": "aluguel_veiculo", "label": "Aluguel do Veículo (R$/semana)", "sub": "Controle de custo fixo semanal", "tipo_num": "aluguel_veiculo_valor", "hint": "Ex: 350,00"},
]


def _parse_float(txt: str | None) -> float:
    s = str(txt or "").strip().replace("R$", "").replace(" ", "")
    if not s:
        return 0.0
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return max(0.0, float(s))
    except ValueError:
        return 0.0


def _parse_int(txt: str | None, default: int = 0) -> int:
    try:
        return max(0, int(str(txt or "").strip()))
    except ValueError:
        return default


def _campos_padrao_por_tipo(tipo: str) -> dict:
    if tipo == "servicos":
        return {
            "km_rodados": False,
            "horas_trabalhadas": True,
            "qtd_corridas": True,
            "consumo_kml": False,
            "meta_diaria": False,
            "meta_semanal": True,
            "manutencao_km": False,
            "aluguel_veiculo": False,
        }
    return {
        "km_rodados": True,
        "horas_trabalhadas": True,
        "qtd_corridas": True,
        "consumo_kml": True,
        "meta_diaria": True,
        "meta_semanal": False,
        "manutencao_km": True,
        "aluguel_veiculo": False,
    }


def abrir_modal_perfil_trabalho(
    page: ft.Page,
    perfil_existente: dict | None = None,
    membro_padrao_id: str | None = None,
    on_salvo: Optional[Callable[[dict | None], None]] = None,
) -> None:
    """
    Abre o modal responsivo para criar ou editar um Perfil de Trabalho.
    """
    import services.trabalho_service as trabalho_svc

    is_edicao = bool(isinstance(perfil_existente, dict) and perfil_existente.get("id"))
    perfil_id = str(perfil_existente.get("id")) if is_edicao else None
    mobile = is_mobile(page)

    # Carrega dados auxiliares
    membros = db.listar_membros() or []
    categorias = db.listar_categorias() or []
    contas = db.listar_contas() or []

    fontes_iniciais: list[dict] = []
    if is_edicao and perfil_id:
        try:
            fontes_iniciais = trabalho_svc.listar_fontes_trabalho(perfil_id) or []
        except Exception:
            fontes_iniciais = []

    tipo_inicial = str((perfil_existente or {}).get("tipo") or "veiculo_app")
    if tipo_inicial not in ("veiculo_app", "servicos"):
        tipo_inicial = "veiculo_app"

    cor_inicial = str(
        (perfil_existente or {}).get("cor")
        or ("#C084FC" if tipo_inicial == "servicos" else "#38BDF8")
    )
    icone_inicial = str(
        (perfil_existente or {}).get("icone")
        or ("💼" if tipo_inicial == "servicos" else "🏍️")
    )

    membro_sel = str(
        (perfil_existente or {}).get("membro_id")
        or membro_padrao_id
        or (membros[0].get("id") if membros else "")
    )
    cat_sel = str((perfil_existente or {}).get("categoria_ancora_id") or "")
    subcat_sel = str((perfil_existente or {}).get("subcategoria_ancora_id") or "")
    conta_sel = str((perfil_existente or {}).get("conta_padrao_id") or "")

    campos_cfg_init = dict(_campos_padrao_por_tipo(tipo_inicial))
    if isinstance((perfil_existente or {}).get("campos_extras_config"), dict):
        campos_cfg_init.update(perfil_existente["campos_extras_config"])

    estado = {
        "tipo": tipo_inicial,
        "cor": cor_inicial,
        "icone": icone_inicial,
        "salvando": False,
        "fontes": [
            {
                "id": str(f.get("id") or ""),
                "nome": str(f.get("nome") or ""),
                "prazo_repasse_dias": int(f.get("prazo_repasse_dias") or 0),
                "cor": str(f.get("cor") or cor_inicial),
                "ativo": True,
            }
            for f in fontes_iniciais
            if isinstance(f, dict) and f.get("ativo", True)
        ],
        "fontes_removidas_ids": [],
        "mostrar_nova_cat": False,
        "mostrar_nova_subcat": False,
    }

    # Dialogo holder
    dialog_ref: list[Optional[ft.Control]] = [None]
    ja_fechado = [False]

    def _fechar(_=None) -> None:
        if ja_fechado[0]:
            return
        ja_fechado[0] = True
        try:
            page.pop_dialog()
        except Exception:
            pass
        if dialog_ref[0] is not None:
            dialog_ref[0].open = False
        try:
            page.update()
        except Exception:
            pass

    # --- Campos principais ---
    tf_nome = ft.TextField(
        label="Nome do Perfil de Trabalho *",
        hint_text="Ex: Moto Entregas, Uber, DJ Eventos...",
        value=str((perfil_existente or {}).get("nome") or ""),
        **campo_estilo(),
    )

    dd_membro = ft.Dropdown(
        label="Pessoa Vinculada *",
        value=membro_sel if any(str(m.get("id")) == membro_sel for m in membros) else None,
        options=[
            ft.dropdown.Option(
                key=str(m.get("id")),
                text=f"{m.get('icone') if TT._eh_emoji_real(m.get('icone')) else '👤'} {m.get('nome') or 'Membro'}",
            )
            for m in membros
        ],
        **dropdown_estilo(),
    )

    dd_conta = ft.Dropdown(
        label="Conta Bancária Padrão (opcional)",
        value=conta_sel if any(str(c.get("id")) == conta_sel for c in contas) else "",
        options=[
            ft.dropdown.Option(key="", text="Nenhuma (escolher no fechamento)"),
            *[
                ft.dropdown.Option(key=str(c.get("id")), text=str(c.get("nome") or "Conta"))
                for c in contas
            ],
        ],
        **dropdown_estilo(),
    )

    # --- Categoria e Subcategoria Âncora + Criação Inline ---
    dd_categoria = ft.Dropdown(
        label="Categoria Âncora Exclusiva *",
        value=cat_sel if any(str(c.get("id")) == cat_sel for c in categorias) else None,
        options=[
            ft.dropdown.Option(
                key=str(c.get("id")),
                text=f"{TT.emoji_categoria(c.get('nome'), c.get('icone'))} {c.get('nome')}",
            )
            for c in categorias
        ],
        expand=True,
        **dropdown_estilo(),
    )

    dd_subcategoria = ft.Dropdown(
        label="Subcategoria Âncora (opcional — vazio = categoria inteira)",
        value=subcat_sel or "",
        options=[ft.dropdown.Option(key="", text="Toda a categoria (sem subcategoria específica)")],
        expand=True,
        **dropdown_estilo(),
    )

    def _carregar_subcategorias(cid: str | None, manter_valor: str = "") -> None:
        subs = db.listar_subcategorias(cid) if cid else []
        opts = [ft.dropdown.Option(key="", text="Toda a categoria (sem subcategoria específica)")]
        for s in subs or []:
            opts.append(ft.dropdown.Option(key=str(s.get("id")), text=str(s.get("nome") or "Subcategoria")))
        dd_subcategoria.options = opts
        dd_subcategoria.value = manter_valor if any(o.key == manter_valor for o in opts) else ""

    _carregar_subcategorias(dd_categoria.value, subcat_sel)

    def _ao_mudar_categoria(e) -> None:
        _carregar_subcategorias(dd_categoria.value, "")
        try:
            page.update()
        except Exception:
            pass

    dd_categoria.on_select = _ao_mudar_categoria

    tf_nova_cat = ft.TextField(
        label="Nome da nova Categoria",
        hint_text="Ex: Trabalho Moto, DJ...",
        expand=True,
        **campo_estilo(),
    )
    box_nova_cat = ft.Container(visible=False)

    def _criar_cat_inline(_) -> None:
        nome_c = (tf_nova_cat.value or "").strip()
        if not nome_c:
            mostrar_feedback(page, "Digite o nome da nova categoria.", "alerta")
            return
        try:
            res = db.criar_categoria({"nome": nome_c, "cor": estado["cor"], "icone": estado["icone"]})
            novo_id = None
            if isinstance(res, dict):
                novo_id = str(res.get("id") or "")
            elif isinstance(res, list) and res and isinstance(res[0], dict):
                novo_id = str(res[0].get("id") or "")
            cats_atual = db.listar_categorias(forcar_atualizacao=True) or []
            dd_categoria.options = [
                ft.dropdown.Option(
                    key=str(c.get("id")),
                    text=f"{TT.emoji_categoria(c.get('nome'), c.get('icone'))} {c.get('nome')}",
                )
                for c in cats_atual
            ]
            if novo_id:
                dd_categoria.value = novo_id
                _carregar_subcategorias(novo_id, "")
            tf_nova_cat.value = ""
            box_nova_cat.visible = False
            mostrar_feedback(page, f"Categoria '{nome_c}' criada!", "sucesso")
            page.update()
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao criar categoria. Tente novamente."), "erro")

    box_nova_cat.content = ft.Container(
        padding=pad(all_=10),
        border_radius=10,
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        content=ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                tf_nova_cat,
                botao_primario("Criar", on_click=_criar_cat_inline),
            ],
        ),
    )

    tf_nova_subcat = ft.TextField(
        label="Nome da nova Subcategoria",
        hint_text="Ex: Combustível, Manutenção, Equipamento...",
        expand=True,
        **campo_estilo(),
    )
    box_nova_subcat = ft.Container(visible=False)

    def _criar_subcat_inline(_) -> None:
        cid = dd_categoria.value
        if not cid:
            mostrar_feedback(page, "Selecione uma Categoria Âncora primeiro.", "alerta")
            return
        nome_s = (tf_nova_subcat.value or "").strip()
        if not nome_s:
            mostrar_feedback(page, "Digite o nome da nova subcategoria.", "alerta")
            return
        try:
            res = db.criar_subcategoria(cid, nome_s, estado["cor"])
            novo_sid = ""
            if isinstance(res, dict):
                novo_sid = str(res.get("id") or "")
            elif isinstance(res, list) and res and isinstance(res[0], dict):
                novo_sid = str(res[0].get("id") or "")
            _carregar_subcategorias(cid, novo_sid)
            tf_nova_subcat.value = ""
            box_nova_subcat.visible = False
            mostrar_feedback(page, f"Subcategoria '{nome_s}' criada!", "sucesso")
            page.update()
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao criar subcategoria. Tente novamente."), "erro")

    box_nova_subcat.content = ft.Container(
        padding=pad(all_=10),
        border_radius=10,
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        content=ft.Row(
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                tf_nova_subcat,
                botao_primario("Criar", on_click=_criar_subcat_inline),
            ],
        ),
    )

    # --- Seletor de Tipo (Veículo/App vs Serviços) ---
    row_tipos = ft.Row(spacing=10)
    row_emojis = ft.Row(wrap=True, spacing=6, run_spacing=6)
    row_cores = ft.Row(wrap=True, spacing=8, run_spacing=8)

    # --- Switches e Inputs de Campos Extras ---
    switches_extras: dict[str, ft.Switch] = {}
    inputs_num_extras: dict[str, ft.TextField] = {}
    col_campos_extras = ft.Column(spacing=8)

    for meta in _CAMPOS_EXTRAS_META:
        ch = meta["chave"]
        sw = ft.Switch(value=bool(campos_cfg_init.get(ch, False)), active_color=T.PRIMARY)
        switches_extras[ch] = sw

        num_key = meta.get("tipo_num")
        tf_num = None
        if num_key:
            val_num = campos_cfg_init.get(num_key)
            tf_num = ft.TextField(
                label=meta["label"],
                hint_text=meta.get("hint", ""),
                value=(f"{float(val_num):.2f}".replace(".", ",") if val_num not in (None, "", 0, 0.0) else ""),
                visible=bool(sw.value),
                keyboard_type=ft.KeyboardType.NUMBER,
                **campo_estilo(),
            )
            inputs_num_extras[num_key] = tf_num

            def _toggle_num(e, _tf=tf_num):
                _tf.visible = bool(e.control.value)
                try:
                    page.update()
                except Exception:
                    pass

            sw.on_change = _toggle_num

        linha_extra: list[ft.Control] = [
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Column(
                        spacing=1,
                        tight=True,
                        expand=True,
                        controls=[
                            ft.Text(meta["label"], size=13, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY),
                            ft.Text(meta["sub"], size=11, color=T.TEXT_MUTED),
                        ],
                    ),
                    sw,
                ],
            )
        ]
        if tf_num is not None:
            linha_extra.append(tf_num)

        col_campos_extras.controls.append(
            ft.Container(
                padding=pad(h=12, v=8),
                border_radius=10,
                bgcolor=T.SURFACE_ALT,
                border=borda(1, T.BORDER),
                content=ft.Column(spacing=6, tight=True, controls=linha_extra),
            )
        )

    def _renderizar_tipos() -> None:
        opcoes = [
            ("veiculo_app", "🏍️", "Veículo / App", "Entregas, moto, Uber, 99, iFood"),
            ("servicos", "🎧", "Renda Extra / Serviços", "DJ, freela, estética, eventos"),
        ]
        cards: list[ft.Control] = []
        for val, emo, tit, sub in opcoes:
            sel = estado["tipo"] == val
            cor_op = TT.adaptar_cor("#C084FC" if val == "servicos" else "#38BDF8")
            bg_op = TT.estilo_badge_adaptativo(cor_op)[0] if sel else T.SURFACE_ALT
            cards.append(
                ft.Container(
                    expand=True,
                    padding=pad(h=12, v=10),
                    border_radius=12,
                    bgcolor=bg_op,
                    border=borda(2 if sel else 1, cor_op if sel else T.BORDER),
                    ink=True,
                    on_click=lambda _, v=val, e=emo, c=cor_op: _selecionar_tipo(v, e, c),
                    content=ft.Column(
                        spacing=3,
                        tight=True,
                        controls=[
                            ft.Row(
                                spacing=6,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Text(emo, size=18),
                                    ft.Text(
                                        tit,
                                        size=13,
                                        weight=ft.FontWeight.W_700,
                                        color=cor_op if sel else T.TEXT_PRIMARY,
                                    ),
                                ],
                            ),
                            ft.Text(sub, size=11, color=T.TEXT_MUTED),
                        ],
                    ),
                )
            )
        row_tipos.controls = cards

    def _selecionar_tipo(novo_tipo: str, emo_pad: str, cor_pad: str) -> None:
        estado["tipo"] = novo_tipo
        if not is_edicao:
            estado["icone"] = emo_pad
            estado["cor"] = cor_pad
            padroes = _campos_padrao_por_tipo(novo_tipo)
            for ch, val in padroes.items():
                if ch in switches_extras:
                    switches_extras[ch].value = val
            for meta in _CAMPOS_EXTRAS_META:
                nk = meta.get("tipo_num")
                if nk and nk in inputs_num_extras:
                    inputs_num_extras[nk].visible = bool(switches_extras[meta["chave"]].value)
        _renderizar_tipos()
        _renderizar_emojis()
        _renderizar_cores()
        try:
            page.update()
        except Exception:
            pass

    def _renderizar_emojis() -> None:
        ctrls: list[ft.Control] = []
        for em in _EMOJIS_TRABALHO:
            sel = estado["icone"] == em or TT.emoji_trabalho(estado["tipo"], estado["icone"]) == em
            ctrls.append(
                ft.Container(
                    width=36,
                    height=36,
                    border_radius=10,
                    bgcolor=TT.estilo_badge_adaptativo(estado["cor"])[0] if sel else T.SURFACE_ALT,
                    border=borda(2 if sel else 1, estado["cor"] if sel else T.BORDER),
                    alignment=ft.Alignment(0, 0),
                    ink=True,
                    on_click=lambda _, _e=em: _set_emoji(_e),
                    content=ft.Text(em, size=17),
                )
            )
        row_emojis.controls = ctrls

    def _set_emoji(em: str) -> None:
        estado["icone"] = em
        _renderizar_emojis()
        try:
            page.update()
        except Exception:
            pass

    def _renderizar_cores() -> None:
        ctrls: list[ft.Control] = []
        for cor_raw in _CORES_TRABALHO:
            c_ad = TT.adaptar_cor(cor_raw)
            sel = estado["cor"].lower() in (cor_raw.lower(), c_ad.lower())
            ctrls.append(
                ft.Container(
                    width=28,
                    height=28,
                    border_radius=999,
                    bgcolor=c_ad,
                    border=borda(2.5 if sel else 1, T.TEXT_PRIMARY if sel else T.BORDER),
                    ink=True,
                    on_click=lambda _, _c=cor_raw: _set_cor(_c),
                )
            )
        row_cores.controls = ctrls

    def _set_cor(cor_raw: str) -> None:
        estado["cor"] = cor_raw
        _renderizar_cores()
        _renderizar_emojis()
        try:
            page.update()
        except Exception:
            pass

    # --- Gestão de Fontes / Apps ---
    tf_fonte_nome = ft.TextField(
        label="Nome do App / Fonte",
        hint_text="Ex: iFood, Uber, 99, Particular",
        expand=True,
        **campo_estilo(),
    )
    tf_fonte_prazo = ft.TextField(
        label="Prazo repasse (dias)",
        hint_text="0",
        value="0",
        width=130,
        keyboard_type=ft.KeyboardType.NUMBER,
        **campo_estilo(),
    )
    col_fontes = ft.Column(spacing=6)

    def _renderizar_fontes() -> None:
        itens: list[ft.Control] = []
        for idx, f in enumerate(estado["fontes"]):
            prazo = int(f.get("prazo_repasse_dias") or 0)
            prazo_txt = "Repasse no dia" if prazo == 0 else f"Repasse em {prazo} dia(s)"
            itens.append(
                ft.Container(
                    padding=pad(h=10, v=7),
                    border_radius=10,
                    bgcolor=T.SURFACE_ALT,
                    border=borda(1, T.BORDER),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Column(
                                spacing=1,
                                tight=True,
                                expand=True,
                                controls=[
                                    ft.Text(
                                        str(f.get("nome") or ""),
                                        size=13,
                                        weight=ft.FontWeight.W_600,
                                        color=T.TEXT_PRIMARY,
                                    ),
                                    ft.Text(prazo_txt, size=11, color=T.TEXT_MUTED),
                                ],
                            ),
                            ft.IconButton(
                                icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                                icon_size=18,
                                icon_color=T.DESPESA,
                                tooltip="Remover fonte",
                                on_click=lambda _, i=idx: _remover_fonte(i),
                            ),
                        ],
                    ),
                )
            )
        if not itens:
            itens.append(
                ft.Text(
                    "Nenhuma fonte adicionada ainda (ex: iFood, Uber, Particular). Opcional, mas facilita o fechamento.",
                    size=11.5,
                    color=T.TEXT_MUTED,
                    italic=True,
                )
            )
        col_fontes.controls = itens

    def _adicionar_fonte(_=None, nome_preset: str | None = None, prazo_preset: int | None = None) -> None:
        nome_f = (nome_preset if nome_preset is not None else (tf_fonte_nome.value or "")).strip()
        if not nome_f:
            mostrar_feedback(page, "Informe o nome da fonte ou app.", "alerta")
            return
        if any(f["nome"].lower() == nome_f.lower() for f in estado["fontes"]):
            mostrar_feedback(page, f"A fonte '{nome_f}' já está na lista.", "alerta")
            return
        prazo_f = prazo_preset if prazo_preset is not None else _parse_int(tf_fonte_prazo.value, 0)
        estado["fontes"].append(
            {
                "id": "",
                "nome": nome_f,
                "prazo_repasse_dias": prazo_f,
                "cor": estado["cor"],
                "ativo": True,
            }
        )
        if nome_preset is None:
            tf_fonte_nome.value = ""
            tf_fonte_prazo.value = "0"
        _renderizar_fontes()
        try:
            page.update()
        except Exception:
            pass

    def _remover_fonte(idx: int) -> None:
        if 0 <= idx < len(estado["fontes"]):
            removida = estado["fontes"].pop(idx)
            if removida.get("id"):
                estado["fontes_removidas_ids"].append(removida["id"])
            _renderizar_fontes()
            try:
                page.update()
            except Exception:
                pass

    # --- Ação Salvar ---
    btn_salvar = botao_primario(
        "Salvar Alterações" if is_edicao else "Criar Perfil de Trabalho",
        icone=ft.Icons.CHECK_ROUNDED,
    )

    def _montar_campos_extras_payload() -> dict:
        cfg: dict = {}
        for meta in _CAMPOS_EXTRAS_META:
            ch = meta["chave"]
            cfg[ch] = bool(switches_extras[ch].value)
            nk = meta.get("tipo_num")
            if nk and nk in inputs_num_extras:
                cfg[nk] = _parse_float(inputs_num_extras[nk].value)
        return cfg

    def _salvar(_) -> None:
        if estado["salvando"]:
            return
        nome = (tf_nome.value or "").strip()
        if not nome:
            mostrar_feedback(page, "Informe o nome do Perfil de Trabalho.", "alerta")
            return
        if not dd_membro.value:
            mostrar_feedback(page, "Selecione a pessoa vinculada ao perfil.", "alerta")
            return
        if not dd_categoria.value:
            mostrar_feedback(page, "Selecione ou crie a Categoria Âncora exclusiva.", "alerta")
            return

        estado["salvando"] = True
        btn_salvar.disabled = True
        try:
            page.update()
        except Exception:
            pass

        campos_extras = _montar_campos_extras_payload()
        dados_perfil = {
            "nome": nome,
            "tipo": estado["tipo"],
            "membro_id": dd_membro.value,
            "categoria_ancora_id": dd_categoria.value,
            "subcategoria_ancora_id": dd_subcategoria.value or None,
            "conta_padrao_id": dd_conta.value or None,
            "cor": estado["cor"],
            "icone": estado["icone"],
            "campos_extras_config": campos_extras,
        }

        try:
            if is_edicao and perfil_id:
                perfil_salvo = trabalho_svc.atualizar_perfil_trabalho(perfil_id, dados_perfil)
                pid_final = perfil_id
                # Sincroniza fontes na edição
                for fid_rem in estado["fontes_removidas_ids"]:
                    try:
                        trabalho_svc.desativar_fonte_trabalho(fid_rem)
                    except Exception:
                        pass
                for ordem, f in enumerate(estado["fontes"]):
                    trabalho_svc.salvar_fonte_trabalho(
                        perfil_trabalho_id=pid_final,
                        nome=f["nome"],
                        fonte_id=f.get("id") or None,
                        cor=f.get("cor") or estado["cor"],
                        prazo_repasse_dias=int(f.get("prazo_repasse_dias") or 0),
                        ordem=ordem,
                    )
            else:
                fontes_payload = [
                    {
                        "nome": f["nome"],
                        "prazo_repasse_dias": int(f.get("prazo_repasse_dias") or 0),
                        "cor": f.get("cor") or estado["cor"],
                        "ordem": ordem,
                    }
                    for ordem, f in enumerate(estado["fontes"])
                ]
                perfil_salvo = trabalho_svc.criar_perfil_trabalho(
                    membro_id=dados_perfil["membro_id"],
                    nome=dados_perfil["nome"],
                    tipo=dados_perfil["tipo"],
                    categoria_ancora_id=dados_perfil["categoria_ancora_id"],
                    subcategoria_ancora_id=dados_perfil["subcategoria_ancora_id"],
                    cor=dados_perfil["cor"],
                    icone=dados_perfil["icone"],
                    conta_padrao_id=dados_perfil["conta_padrao_id"],
                    campos_extras_config=dados_perfil["campos_extras_config"],
                    fontes_iniciais=fontes_payload or None,
                )

            mostrar_feedback(
                page,
                "Perfil de Trabalho atualizado!" if is_edicao else "Perfil de Trabalho criado!",
                "sucesso",
            )
            _fechar()
            if callable(on_salvo):
                on_salvo(perfil_salvo)
        except Exception as ex:
            estado["salvando"] = False
            btn_salvar.disabled = False
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível salvar. Tente novamente."), "erro")
            try:
                page.update()
            except Exception:
                pass

    btn_salvar.on_click = _salvar

    def _arquivar_perfil(_) -> None:
        if not (is_edicao and perfil_id):
            return
        try:
            trabalho_svc.desativar_perfil_trabalho(perfil_id)
            mostrar_feedback(page, "Perfil de Trabalho desativado. Histórico preservado.", "sucesso")
            _fechar()
            if callable(on_salvo):
                on_salvo(None)
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao desativar perfil. Tente novamente."), "erro")

    _renderizar_tipos()
    _renderizar_emojis()
    _renderizar_cores()
    _renderizar_fontes()

    # Chips de sugestões rápidas de fontes
    presets_fontes = (
        [("iFood", 7), ("Uber", 0), ("99", 0), ("Particular", 0)]
        if estado["tipo"] == "veiculo_app"
        else [("Particular", 0), ("Eventos", 0), ("Freela", 7)]
    )
    chips_preset = ft.Row(
        wrap=True,
        spacing=6,
        run_spacing=6,
        controls=[
            ft.Container(
                padding=pad(h=9, v=4),
                border_radius=999,
                bgcolor=T.SURFACE_ALT,
                border=borda(1, T.BORDER),
                ink=True,
                on_click=lambda _, n=n, p=p: _adicionar_fonte(nome_preset=n, prazo_preset=p),
                content=ft.Text(f"+ {n}", size=11.5, color=T.TEXT_PRIMARY, weight=ft.FontWeight.W_600),
            )
            for n, p in presets_fontes
        ],
    )

    bg_info, bd_info, txt_info = TT.estilo_banner_adaptativo(T.INFO)
    banner_ancora = ft.Container(
        padding=pad(h=10, v=8),
        border_radius=10,
        bgcolor=bg_info,
        border=borda(1, bd_info),
        content=ft.Text(
            "🔗 A Categoria Âncora é exclusiva deste perfil: toda receita ou despesa lançada nela (inclusive por voz ou modal normal) será vinculada automaticamente a este trabalho.",
            size=11.5,
            color=txt_info,
        ),
    )

    corpo_form = ft.Column(
        spacing=12,
        scroll=ft.ScrollMode.AUTO,
        controls=[
            ft.Text("Tipo de Atividade", size=12.5, weight=ft.FontWeight.W_700, color=T.TEXT_MUTED),
            row_tipos,
            tf_nome,
            dd_membro,
            ft.Text("Ícone e Cor", size=12.5, weight=ft.FontWeight.W_700, color=T.TEXT_MUTED),
            row_emojis,
            row_cores,
            ft.Divider(height=1, color=T.BORDER),
            ft.Text("Categoria Âncora Exclusiva", size=12.5, weight=ft.FontWeight.W_700, color=T.TEXT_MUTED),
            banner_ancora,
            ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    dd_categoria,
                    ft.IconButton(
                        icon=ft.Icons.ADD_CIRCLE_OUTLINE_ROUNDED,
                        icon_color=T.PRIMARY,
                        tooltip="Criar nova categoria inline",
                        on_click=lambda _: (
                            setattr(box_nova_cat, "visible", not box_nova_cat.visible),
                            page.update(),
                        ),
                    ),
                ],
            ),
            box_nova_cat,
            ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    dd_subcategoria,
                    ft.IconButton(
                        icon=ft.Icons.ADD_CIRCLE_OUTLINE_ROUNDED,
                        icon_color=T.PRIMARY,
                        tooltip="Criar nova subcategoria inline",
                        on_click=lambda _: (
                            setattr(box_nova_subcat, "visible", not box_nova_subcat.visible),
                            page.update(),
                        ),
                    ),
                ],
            ),
            box_nova_subcat,
            dd_conta,
            ft.Divider(height=1, color=T.BORDER),
            ft.Text("Apps / Fontes de Ganho", size=12.5, weight=ft.FontWeight.W_700, color=T.TEXT_MUTED),
            chips_preset,
            ft.Row(
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    tf_fonte_nome,
                    tf_fonte_prazo,
                    ft.IconButton(
                        icon=ft.Icons.ADD_BOX_ROUNDED,
                        icon_color=T.PRIMARY,
                        tooltip="Adicionar fonte",
                        on_click=_adicionar_fonte,
                    ),
                ],
            ),
            col_fontes,
            ft.Divider(height=1, color=T.BORDER),
            ft.Text(
                "Campos Extras Modulares (opcional — desativar não apaga histórico)",
                size=12.5,
                weight=ft.FontWeight.W_700,
                color=T.TEXT_MUTED,
            ),
            col_campos_extras,
            *(
                [
                    ft.Divider(height=1, color=T.BORDER),
                    botao_outline(
                        "Desativar / Arquivar Perfil",
                        icone=ft.Icons.ARCHIVE_OUTLINED,
                        cor=T.DESPESA,
                        on_click=_arquivar_perfil,
                    ),
                ]
                if is_edicao
                else []
            ),
        ],
    )

    header = ft.Row(
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[
            ft.Row(
                spacing=8,
                controls=[
                    ft.Text("💼", size=20),
                    ft.Text(
                        "Editar Perfil de Trabalho" if is_edicao else "Novo Perfil de Trabalho",
                        size=16,
                        weight=ft.FontWeight.W_700,
                        color=T.TEXT_PRIMARY,
                    ),
                ],
            ),
            ft.IconButton(
                icon=ft.Icons.CLOSE_ROUNDED,
                icon_color=T.TEXT_MUTED,
                on_click=_fechar,
            ),
        ],
    )

    btn_cancelar = botao_outline("Cancelar", on_click=_fechar)

    if mobile:
        altura = int((page.height or 760) * 0.90)
        dlg = ft.BottomSheet(
            show_drag_handle=True,
            scrollable=True,
            dismissible=True,
            bgcolor=T.SURFACE,
            content=ft.Container(
                height=altura,
                padding=pad(h=16, v=10),
                bgcolor=T.SURFACE,
                content=ft.Column(
                    spacing=10,
                    expand=True,
                    controls=[
                        header,
                        ft.Divider(height=1, color=T.BORDER),
                        ft.Container(content=corpo_form, expand=True),
                        ft.Divider(height=1, color=T.BORDER),
                        ft.Row(
                            spacing=10,
                            controls=[btn_cancelar, ft.Container(content=btn_salvar, expand=True)],
                        ),
                    ],
                ),
            ),
        )
    else:
        altura = max(480, min(620, int((page.height or 800) * 0.78)))
        dlg = ft.AlertDialog(
            modal=False,
            bgcolor=T.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=16),
            inset_padding=pad(h=20, v=14),
            title_padding=pad(left=20, right=12, top=12, bottom=0),
            content_padding=pad(left=20, right=20, top=8, bottom=8),
            actions_padding=pad(left=20, right=20, top=6, bottom=14),
            actions_alignment=ft.MainAxisAlignment.END,
            title=ft.Column(spacing=6, tight=True, controls=[header, ft.Divider(height=1, color=T.BORDER)]),
            content=ft.Container(width=560, height=altura, content=corpo_form),
            actions=[btn_cancelar, btn_salvar],
        )

    dialog_ref[0] = dlg
    page.show_dialog(dlg)
