"""
=============================================================================
DemBase v3 — views/widgets/seletor_perfil.py (Flet 1.0.1)
Seletor global de Visão Familiar ("Eu, Ela & Nós") no cabeçalho.
Permite alternar entre perfis individuais (ex: Denilson, Erika) e a visão
consolidada da família (Casa / Todos), com recálculo reativo instantâneo.
=============================================================================
"""
from __future__ import annotations

import asyncio

from typing import Callable, Optional
import flet as ft

from core import theme as T
from core import theme_tokens as TT
from core.theme import pad, borda, abrir_dialogo, fechar_dialogo, mostrar_feedback
from core.membro_state import (
    obter_visao_membro_atual,
    definir_visao_membro_atual,
    definir_visao_trabalho_atual,
)
from core import security as _sec
from core.nav import ir_trabalho
import services.supabase_client as db

CORES_MEMBROS = [
    ("#6366F1", "Índigo"),
    ("#EC4899", "Rosa"),
    ("#10B981", "Esmeralda"),
    ("#F59E0B", "Âmbar"),
    ("#8B5CF6", "Roxo"),
    ("#06B6D4", "Ciano"),
    ("#EF4444", "Vermelho"),
    ("#3B82F6", "Azul"),
]


def _formatar_rotulo_mobile(vis: dict) -> str:
    """
    Rótulo curto fiel ao Stitch para a Top Bar Mobile (360px sem overflow):
    - Casa (Todos) -> 'Casa' (remove '(Todos)')
    - Trabalho -> nome curto da atividade (remove prefixo 'Pessoa · ')
    - Individual -> primeiro nome
    """
    if not isinstance(vis, dict):
        return "Casa"
    if vis.get("eh_casa"):
        return "Casa"
    if vis.get("eh_trabalho"):
        bruto = str(vis.get("trabalho_nome") or vis.get("nome") or "Trabalho").strip()
        if "·" in bruto:
            bruto = bruto.split("·")[-1].strip() or bruto
        return bruto.split()[0] if len(bruto) > 12 else bruto
    nome = str(vis.get("nome") or "Casa").strip()
    if nome.lower().startswith("casa"):
        return "Casa"
    partes = nome.split()
    return partes[0] if partes else "Casa"


def criar_seletor_perfil(
    page: ft.Page,
    on_change: Optional[Callable[[str | None], None]] = None,
    is_mobile: bool = False,
    on_trabalho_select: Optional[Callable[[dict], None]] = None,
) -> ft.Control:
    """
    Cria a pílula interativa do seletor unificado de perfis para o cabeçalho.
    Suporta dois grupos claros no modal:
      1. Perfis Pessoais (Casa/Todos + pessoas)
      2. Perfis de Trabalho vinculados à pessoa (ex: Denilson · Motoboy)
    """
    estado_vis = obter_visao_membro_atual(page)
    tk_sessao = T.obter_tokens_tema(page)
    _trocando = False

    def _resolver_icone_e_cor(vis: dict) -> tuple:
        if vis.get("eh_trabalho"):
            cor_t = TT.cor_trabalho_adaptativa(vis.get("trabalho_tipo"), vis.get("cor"))
            ic_t = TT.resolver_icone_material_trabalho(
                icone_salvo=vis.get("trabalho_icone"),
                tipo=vis.get("trabalho_tipo"),
                nome=vis.get("trabalho_nome") or vis.get("nome"),
            )
            return ic_t, cor_t
        if vis.get("eh_casa"):
            return ft.Icons.HOME_ROUNDED, TT.adaptar_cor(vis.get("cor") or "#818CF8")
        return ft.Icons.PERSON_ROUNDED, TT.adaptar_cor(vis.get("cor") or "#6366F1")

    ic_init, cor_init = _resolver_icone_e_cor(estado_vis)
    rotulo_inicial = _formatar_rotulo_mobile(estado_vis) if is_mobile else estado_vis["nome"]

    txt_nome = ft.Text(
        rotulo_inicial,
        color=tk_sessao["TEXT_PRIMARY"] if is_mobile else T.TEXT_PRIMARY,
        size=12 if is_mobile else 13.5,
        weight=ft.FontWeight.W_600,
        max_lines=1,
        overflow=ft.TextOverflow.ELLIPSIS,
        width=(60 if (is_mobile and len(rotulo_inicial) > 8) else None),
    )

    icone_vis = ft.Icon(
        ic_init,
        color=cor_init,
        size=14 if is_mobile else 16,
    )

    def _atualizar_rotulo():
        vis = obter_visao_membro_atual(page)
        ic_v, cor_v = _resolver_icone_e_cor(vis)
        if is_mobile:
            rot_m = _formatar_rotulo_mobile(vis)
            txt_nome.value = rot_m
            txt_nome.width = 60 if len(rot_m) > 8 else None
        else:
            txt_nome.value = vis["nome"]
            icone_vis.icon = ic_v
            icone_vis.color = cor_v
        try:
            txt_nome.update()
            if not is_mobile:
                icone_vis.update()
        except Exception:
            try:
                page.update()
            except Exception:
                pass

    page._shell_atualizar_rotulo_perfil = _atualizar_rotulo

    def _abrir_modal_perfis(_=None):
        nonlocal _trocando
        if _trocando:
            return

        dialog_perfis = None

        def _selecionar_perfil(membro_id: str | None, membro_info: dict | None = None):
            nonlocal _trocando
            if _trocando:
                return
            _trocando = True

            try:
                fechar_dialogo(page, dialog_perfis)
            except Exception:
                pass
            try:
                page.update()
            except Exception:
                pass

            def _aplicar_pos_troca(novo_est: dict):
                _atualizar_rotulo()
                if callable(on_change):
                    try:
                        on_change(novo_est.get("membro_id"))
                    except Exception as ex:
                        print(f"[SeletorPerfil] Erro no callback on_change: {_sec.sanitizar_mensagem_log(ex)}")

            loop_check = getattr(page, "loop", None)
            eh_loop_ativo = (
                isinstance(loop_check, asyncio.AbstractEventLoop)
                and loop_check.is_running()
                and hasattr(page, "run_task")
            )

            if eh_loop_ativo:
                async def _trocar_perfil_async():
                    nonlocal _trocando
                    try:
                        novo_est = await asyncio.to_thread(
                            definir_visao_membro_atual, page, membro_id, membro_info
                        )
                        _aplicar_pos_troca(novo_est)
                    except Exception as ex:
                        print(f"[SeletorPerfil] Erro ao trocar perfil: {_sec.sanitizar_mensagem_log(ex)}")
                    finally:
                        _trocando = False
                page.run_task(_trocar_perfil_async)
            else:
                try:
                    novo_est = definir_visao_membro_atual(page, membro_id, membro_info)
                    _aplicar_pos_troca(novo_est)
                finally:
                    _trocando = False

        # Modal de Adicionar Novo Membro
        def _abrir_modal_novo_membro(_=None):
            try:
                fechar_dialogo(page, dialog_perfis)
            except Exception:
                pass

            txt_novo_nome = ft.TextField(
                label="Nome do Perfil",
                hint_text="Ex: Esposa, Erika, Filho...",
                border_color=T.BORDER,
                focused_border_color=T.PRIMARY,
                text_size=14,
                autofocus=True,
            )

            cor_selecionada = ["#EC4899"]

            def _criar_chip_cor(hex_cor: str, nome_cor: str) -> ft.Container:
                def _escolher(_):
                    cor_selecionada[0] = hex_cor
                    for c_ctrl in row_cores.controls:
                        sel = (c_ctrl.data == hex_cor)
                        c_ctrl.border = borda(2.5, T.TEXT_PRIMARY if sel else "transparent")
                    page.update()

                return ft.Container(
                    data=hex_cor,
                    width=28,
                    height=28,
                    border_radius=14,
                    bgcolor=hex_cor,
                    border=borda(2.5, T.TEXT_PRIMARY if hex_cor == cor_selecionada[0] else "transparent"),
                    on_click=_escolher,
                    tooltip=nome_cor,
                    ink=True,
                )

            row_cores = ft.Row(
                spacing=8,
                wrap=True,
                controls=[_criar_chip_cor(c, n) for c, n in CORES_MEMBROS],
            )

            dialog_novo = None

            def _salvar_novo(_):
                nome_m = (txt_novo_nome.value or "").strip()
                if not nome_m:
                    mostrar_feedback(page, "Digite um nome para o perfil.", "alerta")
                    return
                try:
                    novo = db.criar_membro({
                        "nome": nome_m,
                        "cor": cor_selecionada[0],
                        "icone": "person",
                        "principal": False,
                    })
                    fechar_dialogo(page, dialog_novo)
                    mostrar_feedback(page, f"Perfil '{nome_m}' criado!", "sucesso")
                    # Seleciona o novo perfil imediatamente
                    _selecionar_perfil(novo.get("id"), novo)
                except Exception as ex:
                    mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao criar perfil. Tente novamente."), "erro")

            dialog_novo = ft.AlertDialog(
                title=ft.Text("Novo Perfil Familiar", size=17, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
                content=ft.Container(
                    width=380,
                    content=ft.Column(
                        tight=True,
                        spacing=16,
                        controls=[
                            txt_novo_nome,
                            ft.Text("Cor de identificação:", size=12, color=T.TEXT_MUTED, weight=ft.FontWeight.W_500),
                            row_cores,
                        ],
                    ),
                ),
                actions=[
                    ft.TextButton("Cancelar", on_click=lambda _: fechar_dialogo(page, dialog_novo)),
                    ft.FilledButton("Criar Perfil", on_click=_salvar_novo, style=ft.ButtonStyle(bgcolor=T.PRIMARY)),
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
            abrir_dialogo(page, dialog_novo)

        # Monta a lista de opções de perfis (Pessoais + Trabalho)
        membros = db.listar_membros()
        mapa_membros_nome = {str(m["id"]): str(m.get("nome") or "Membro") for m in membros if m.get("id")}
        vis_atual = obter_visao_membro_atual(page)

        perfis_trabalho: list[dict] = []
        try:
            from services.trabalho_service import listar_perfis_trabalho
            perfis_trabalho = listar_perfis_trabalho(apenas_ativos=True) or []
        except Exception:
            perfis_trabalho = []

        def _selecionar_trabalho(pt: dict, dono_nome: str):
            nonlocal _trocando
            if _trocando:
                return
            _trocando = True
            try:
                fechar_dialogo(page, dialog_perfis)
            except Exception:
                pass
            try:
                definir_visao_trabalho_atual(page, pt, membro_nome=dono_nome)
                _atualizar_rotulo()
                if callable(on_trabalho_select):
                    on_trabalho_select(pt)
                else:
                    pt_id = str(pt.get("id") or "")
                    if pt_id:
                        ir_trabalho(page, pt_id)
            except Exception as ex:
                print(f"[SeletorPerfil] Erro ao selecionar perfil de trabalho: {_sec.sanitizar_mensagem_log(ex)}")
            finally:
                _trocando = False

        def _abrir_modal_trabalho(perfil_existente: dict | None = None):
            try:
                fechar_dialogo(page, dialog_perfis)
            except Exception:
                pass
            try:
                from views.widgets.perfil_trabalho_modal import abrir_modal_perfil_trabalho

                membro_padrao = vis_atual.get("membro_id")
                if not membro_padrao and membros:
                    prin = next((m for m in membros if m.get("principal")), membros[0])
                    membro_padrao = str(prin["id"])

                def _ao_salvar_pt(pt_salvo=None):
                    if isinstance(pt_salvo, dict) and pt_salvo.get("id"):
                        dono = mapa_membros_nome.get(str(pt_salvo.get("membro_id") or ""), "")
                        _selecionar_trabalho(pt_salvo, dono)
                    else:
                        _atualizar_rotulo()

                abrir_modal_perfil_trabalho(
                    page,
                    perfil_existente=perfil_existente,
                    membro_padrao_id=membro_padrao,
                    on_salvo=_ao_salvar_pt,
                )
            except Exception as ex:
                mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível abrir o cadastro de trabalho. Tente novamente."), "erro")

        def _item_opcao(
            titulo: str,
            subtitulo: str,
            icone: str | None,
            cor: str,
            selecionado: bool,
            on_click_fn,
            badge_txt: Optional[str] = None,
            emoji_txt: Optional[str] = None,
            avatar_custom: Optional[ft.Control] = None,
            acao_extra: Optional[ft.Control] = None,
        ) -> ft.Container:
            cor_ad = TT.adaptar_cor(cor)
            bg_b, fg_b = TT.estilo_badge_adaptativo(cor_ad, solido=False)
            if avatar_custom is not None:
                avatar_ctrl = avatar_custom
            elif emoji_txt:
                avatar_ctrl = ft.Text(emoji_txt, size=17)
            else:
                avatar_ctrl = ft.Icon(icone or ft.Icons.PERSON_ROUNDED, color=cor_ad, size=18)
            controles_dir: list[ft.Control] = []
            if acao_extra is not None:
                controles_dir.append(acao_extra)
            controles_dir.append(
                ft.Icon(
                    ft.Icons.CHECK_CIRCLE_ROUNDED if selecionado else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                    color=cor_ad if selecionado else T.TEXT_MUTED,
                    size=18,
                )
            )
            return ft.Container(
                padding=pad(h=14, v=10),
                border_radius=10,
                bgcolor=T.cor_com_opacidade(cor_ad, 0.09) if selecionado else T.SURFACE_ALT,
                border=borda(1.5 if selecionado else 1, cor_ad if selecionado else T.BORDER),
                on_click=on_click_fn,
                ink=True,
                content=ft.Row(
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    controls=[
                        ft.Row(
                            spacing=12,
                            expand=True,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Container(
                                    width=34,
                                    height=34,
                                    border_radius=17,
                                    bgcolor=T.cor_com_opacidade(cor_ad, 0.14),
                                    alignment=ft.Alignment(0, 0),
                                    content=avatar_ctrl,
                                ),
                                ft.Column(
                                    spacing=2,
                                    expand=True,
                                    tight=True,
                                    controls=[
                                        ft.Row(
                                            spacing=6,
                                            tight=True,
                                            wrap=True,
                                            controls=[
                                                ft.Text(
                                                    titulo,
                                                    size=13.5,
                                                    weight=ft.FontWeight.BOLD,
                                                    color=T.TEXT_PRIMARY,
                                                    max_lines=1,
                                                    overflow=ft.TextOverflow.ELLIPSIS,
                                                ),
                                                *(
                                                    [
                                                        ft.Container(
                                                            padding=pad(h=6, v=1.5),
                                                            bgcolor=bg_b,
                                                            border_radius=6,
                                                            content=ft.Text(
                                                                badge_txt,
                                                                size=10,
                                                                color=fg_b,
                                                                weight=ft.FontWeight.BOLD,
                                                            ),
                                                        )
                                                    ]
                                                    if badge_txt
                                                    else []
                                                ),
                                            ],
                                        ),
                                        ft.Text(
                                            subtitulo,
                                            size=11,
                                            color=T.TEXT_MUTED,
                                            max_lines=1,
                                            overflow=ft.TextOverflow.ELLIPSIS,
                                        ),
                                    ],
                                ),
                            ],
                        ),
                        ft.Row(spacing=2, tight=True, controls=controles_dir),
                    ],
                ),
            )

        controles_modal: list[ft.Control] = [
            ft.Text("Seletor de Perfis", size=16, weight=ft.FontWeight.BOLD, color=T.TEXT_PRIMARY),
            ft.Text(
                "Alterne entre Perfis Pessoais (Casa/Pessoas) e Perfis de Trabalho.",
                size=12,
                color=T.TEXT_MUTED,
            ),
            ft.Container(height=4),
            ft.Text("1. PERFIS PESSOAIS", size=11, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED),
            # Opção 1: Casa / Todos
            _item_opcao(
                titulo="Casa / Todos (Familiar)",
                subtitulo="Soma consolidada de todos os membros",
                icone=ft.Icons.HOME_ROUNDED,
                cor="#818CF8",
                selecionado=(vis_atual["eh_casa"] and not vis_atual.get("eh_trabalho")),
                on_click_fn=lambda _: _selecionar_perfil(None),
                badge_txt="Consolidado",
            ),
        ]

        # Membros cadastrados
        for m in membros:
            m_id = str(m["id"])
            m_nome = m.get("nome", "Membro")
            m_cor = m.get("cor") or "#6366F1"
            m_prin = bool(m.get("principal"))
            sel = (
                not vis_atual["eh_casa"]
                and not vis_atual.get("eh_trabalho")
                and vis_atual["membro_id"] == m_id
            )

            controles_modal.append(
                _item_opcao(
                    titulo=m_nome,
                    subtitulo="Contas, cartões e despesas deste perfil",
                    icone=ft.Icons.PERSON_ROUNDED,
                    cor=m_cor,
                    selecionado=sel,
                    on_click_fn=lambda _, mid=m_id, minf=m: _selecionar_perfil(mid, minf),
                    badge_txt="Principal" if m_prin else None,
                )
            )

        # Grupo 2: Perfis de Trabalho vinculados à pessoa
        controles_modal.append(ft.Divider(color=T.BORDER, height=16))
        controles_modal.append(
            ft.Row(
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    ft.Text("2. PERFIS DE TRABALHO", size=11, weight=ft.FontWeight.BOLD, color=T.TEXT_MUTED),
                    ft.Text(
                        f"{len(perfis_trabalho)} ativo(s)" if perfis_trabalho else "Opcional",
                        size=10.5,
                        color=T.TEXT_MUTED,
                    ),
                ],
            )
        )

        if perfis_trabalho:
            from core.trabalho import formatar_titulo_perfil_trabalho

            for pt in perfis_trabalho:
                pt_id = str(pt.get("id") or "")
                pt_nome = str(pt.get("nome") or "Trabalho")
                pt_tipo = str(pt.get("tipo") or "veiculo_app")
                pt_membro_id = str(pt.get("membro_id") or "")
                dono_nome = mapa_membros_nome.get(pt_membro_id, str(pt.get("membro_nome") or "")).strip()
                titulo_pt = formatar_titulo_perfil_trabalho(pt_nome, dono_nome)
                tipo_label = "Veículo / App" if pt_tipo == "veiculo_app" else "Renda Extra / Serviços"
                cat_anc = str(pt.get("categoria_ancora_nome") or "").strip()
                sub_pt = f"{tipo_label} · Âncora: {cat_anc}" if cat_anc else tipo_label
                cor_pt = TT.cor_trabalho_adaptativa(pt_tipo, pt.get("cor"))
                icone_pt_ctrl = TT.criar_icone_perfil_trabalho(
                    icone_salvo=pt.get("icone"),
                    tipo=pt_tipo,
                    nome=titulo_pt,
                    cor=cor_pt,
                    size=18,
                )
                sel_pt = bool(vis_atual.get("eh_trabalho") and vis_atual.get("trabalho_id") == pt_id)

                btn_editar_pt = ft.IconButton(
                    icon=ft.Icons.SETTINGS_OUTLINED,
                    icon_size=16,
                    icon_color=T.TEXT_MUTED,
                    tooltip="Editar perfil de trabalho",
                    on_click=lambda _, p=pt: _abrir_modal_trabalho(perfil_existente=p),
                )

                controles_modal.append(
                    _item_opcao(
                        titulo=titulo_pt,
                        subtitulo=sub_pt,
                        icone=None,
                        avatar_custom=icone_pt_ctrl,
                        cor=cor_pt,
                        selecionado=sel_pt,
                        on_click_fn=lambda _, p=pt, dn=dono_nome: _selecionar_trabalho(p, dn),
                        badge_txt="Trabalho",
                        acao_extra=btn_editar_pt,
                    )
                )
        else:
            controles_modal.append(
                ft.Container(
                    padding=pad(h=12, v=10),
                    border_radius=10,
                    bgcolor=T.SURFACE_ALT,
                    border=borda(1, T.BORDER),
                    content=ft.Text(
                        "Ative apenas se quiser separar ganhos e despesas operacionais (Motoboy, Uber, DJ, Freela...).",
                        size=11.5,
                        color=T.TEXT_MUTED,
                    ),
                )
            )

        # Botões de ação (Novo Perfil de Trabalho + Novo Membro Familiar)
        controles_modal.append(ft.Container(height=6))
        controles_modal.append(
            ft.FilledButton(
                content=ft.Row(
                    spacing=6,
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.WORK_OUTLINE_ROUNDED, size=15, color=T.ON_PRIMARY),
                        ft.Text("+ Novo Perfil de Trabalho", size=12.5, color=T.ON_PRIMARY, weight=ft.FontWeight.W_700),
                    ],
                ),
                style=ft.ButtonStyle(
                    bgcolor=T.PRIMARY,
                    overlay_color=T.PRIMARY_DARK,
                    shape=ft.RoundedRectangleBorder(radius=8),
                    padding=pad(h=12, v=10),
                ),
                on_click=lambda _: _abrir_modal_trabalho(perfil_existente=None),
            )
        )
        controles_modal.append(
            ft.OutlinedButton(
                content=ft.Row(
                    spacing=6,
                    alignment=ft.MainAxisAlignment.CENTER,
                    controls=[
                        ft.Icon(ft.Icons.PERSON_ADD_ROUNDED, size=15, color=T.TEXT_PRIMARY),
                        ft.Text("Adicionar Membro Familiar", size=12.5, color=T.TEXT_PRIMARY, weight=ft.FontWeight.W_600),
                    ],
                ),
                style=ft.ButtonStyle(
                    side=ft.BorderSide(1, T.BORDER),
                    shape=ft.RoundedRectangleBorder(radius=8),
                    padding=pad(h=12, v=10),
                ),
                on_click=_abrir_modal_novo_membro,
            )
        )

        dialog_perfis = ft.AlertDialog(
            content=ft.Container(
                width=400,
                content=ft.Column(
                    tight=True,
                    spacing=8,
                    scroll=ft.ScrollMode.AUTO,
                    controls=controles_modal,
                ),
            ),
            actions=[
                ft.TextButton("Fechar", on_click=lambda _: fechar_dialogo(page, dialog_perfis)),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        abrir_dialogo(page, dialog_perfis)

    # Botão visual do seletor
    if is_mobile:
        return ft.Container(
            data="topbar_seletor_perfil_mobile",
            content=ft.Row(
                spacing=3,
                tight=True,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[
                    txt_nome,
                    ft.Icon(
                        ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED,
                        color=tk_sessao["TEXT_MUTED"],
                        size=15,
                    ),
                ],
            ),
            height=36,
            padding=pad(h=10, v=0),
            alignment=ft.Alignment(0, 0),
            bgcolor=tk_sessao["SURFACE"],
            border_radius=T.RADIUS_FULL,
            border=borda(1, tk_sessao["BORDER"]),
            on_click=_abrir_modal_perfis,
            ink=True,
            tooltip="Selecionar perfil financeiro",
        )

    # Layout Desktop: pílula elegante padronizada com o seletor de mês
    return ft.Container(
        content=ft.Row(
            spacing=6,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                icone_vis,
                txt_nome,
                ft.Icon(ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED, color=T.TEXT_MUTED, size=15),
            ],
        ),
        padding=pad(h=12, v=6),
        bgcolor=T.SURFACE_ALT,
        border_radius=20,
        border=borda(1, T.cor_com_opacidade(estado_vis['cor'], 0.25)),
        on_click=_abrir_modal_perfis,
        ink=True,
        tooltip="Alternar entre Eu, Ela ou Casa (Consolidado)",
    )
