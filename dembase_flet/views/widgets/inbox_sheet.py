"""
=============================================================================
DemBase v3 — views/widgets/inbox_sheet.py  (Flet 1.0.1)
Central de Notificações (Sininho) com 2 Abas + Responsivo:
  - Aba 1 "Para Aprovar": rascunhos capturados por Voz (/voz), aprovação
    individual, aprovação em lote ("Aprovar todos prontos"), complementação
    via formulário pré-preenchido, conversão para DemBox e descarte.
  - Aba 2 "Avisos": alertas financeiros inteligentes ordenados por urgência
    (Atrasado/Crítico -> Vence Hoje -> Próximos 3 dias), com ações rápidas
    diretas e botão Dispensar (silencia naquele ciclo).

Reutilização:
  - `criar_conteudo_central_notificacoes(...)`: motor visual de 2 abas usado
    tanto na tela dedicada Mobile (`/notificacoes`) quanto no modal compacto
    Desktop (`abrir_inbox_sheet_async`).
  - Mantém Dark & Light Mode 100% adaptativo via `core.theme` (`T.*`) e
    `core.theme_tokens`.
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import datetime
import inspect
from typing import Any, Callable, Optional

import flet as ft

from core.alertas import (
    AlertaFinanceiro,
    LIMIAR_DIAS_ATRASO_ANTIGO,
    ROTULO_URGENCIA,
    filtrar_avisos_antigos,
)
from core import security as _sec
from core.constants import MESES_NOMES, formatar_data_br, formatar_moeda_input
from core.nav import ir_caixinhas, ir_cartao, ir_cartoes, navegar
from core.responsive import is_mobile
import core.theme as T
from core.theme import (
    abrir_dialogo,
    borda,
    borda_bottom,
    fechar_dialogo,
    mostrar_feedback,
    pad,
)
from core.theme_tokens import (
    cor_categoria_adaptativa,
    cor_pote_adaptativa,
    cor_trabalho_adaptativa,
    emoji_categoria,
    emoji_pote,
    estilo_badge_adaptativo,
    nome_pote_padrao,
)
from services.alertas_service import (
    dispensar_aviso,
    executar_acao_rapida_alerta,
    invalidar_cache_alertas,
    listar_avisos_ativos,
    silenciar_avisos_em_lote,
)
from services.inbox_service import (
    descartar_inbox,
    listar_inbox_pendentes,
    marcar_inbox_aprovado,
)
from services.lancamento_approval_service import aprovar_rascunho_inbox
from services.voice_ai import rascunho_para_prefill


# =============================================================================
# HELPERS DE FORMATAÇÃO VISUAL E MAPEAMENTO DE ALERTAS
# =============================================================================
_MAPA_ICONES_ALERTA: dict[str, ft.IconData] = {
    "receipt_long": ft.Icons.RECEIPT_LONG_ROUNDED,
    "credit_card": ft.Icons.CREDIT_CARD_ROUNDED,
    "inventory_2": ft.Icons.INVENTORY_2_ROUNDED,
    "warning_amber": ft.Icons.WARNING_AMBER_ROUNDED,
    "account_balance_wallet": ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED,
    "build": ft.Icons.BUILD_ROUNDED,
    "payments": ft.Icons.PAYMENTS_ROUNDED,
    "notifications_active": ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED,
}

_ROTULO_ACAO_RAPIDA: dict[str, str] = {
    "dar_baixa_despesa": "✓ Marcar Pago",
    "abrir_fatura": "💳 Abrir Fatura",
    "pagar_provisao_dembox": "✓ Abastecer",
    "cobrir_dembox": "🛡️ Cobrir Saldo",
    "confirmar_repasse": "✓ Confirmar Repasse",
    "confirmar_reembolso": "✓ Confirmar Recebimento",
    "registrar_manutencao_km": "🔧 Manutenção Feita",
}


def _obter_priv_inbox(page: Any) -> bool:
    try:
        from core import storage as _st
        return _st.obter_modo_privacidade(page)
    except Exception:
        return False


def _fmt_brl(valor: Any, *, privacidade: bool = False) -> str:
    try:
        v = float(valor)
        if v <= 0:
            return ""
        if privacidade:
            return "R$ •••"
        return f"R$ {formatar_moeda_input(v)}"
    except (TypeError, ValueError):
        return ""


def _fmt_competencia(comp_iso: Optional[str]) -> str:
    if not comp_iso:
        return ""
    try:
        dt = datetime.strptime(str(comp_iso)[:10], "%Y-%m-%d")
        mes_nome = MESES_NOMES[dt.month - 1][:3]
        return f"{mes_nome}/{dt.year}"
    except Exception:
        return str(comp_iso)[:7]


def _fmt_data_segura(data_iso: Optional[str]) -> str:
    if not data_iso:
        return ""
    try:
        return formatar_data_br(str(data_iso)[:10])
    except Exception:
        return str(data_iso)[:10]


def _cor_urgencia(urgencia: str) -> str:
    u = str(urgencia or "").strip().lower()
    if u == "critico":
        return T.ERROR
    if u == "hoje":
        return T.WARNING
    return T.INFO


def _pill(texto: str, cor_hex: str, solido: bool = False) -> ft.Container:
    bg, fg = estilo_badge_adaptativo(cor_hex, solido=solido)
    return ft.Container(
        content=ft.Text(
            texto,
            size=11.5,
            weight=ft.FontWeight.W_600,
            color=fg,
            no_wrap=True,
        ),
        bgcolor=bg,
        padding=pad(h=9, v=4),
        border_radius=999,
    )


def _chip_meta(icone: ft.IconData, texto: str, cor_texto: Optional[str] = None) -> ft.Container:
    cor = cor_texto or T.TEXT_MUTED
    return ft.Container(
        content=ft.Row(
            controls=[
                ft.Icon(icone, size=13, color=cor),
                ft.Text(texto, size=11.5, color=cor, weight=ft.FontWeight.W_500),
            ],
            spacing=5,
            tight=True,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        border_radius=8,
        padding=pad(h=8, v=4),
    )


def _disparar_callback(page: ft.Page, cb: Optional[Callable]) -> None:
    if not callable(cb):
        return
    try:
        res = cb()
        if inspect.isawaitable(res):
            page.run_task(lambda: res)
    except Exception:
        pass


def _notificar_badge_shell(
    page: ft.Page,
    on_changed: Optional[Callable] = None,
    qtd_total: Optional[int] = None,
) -> None:
    _disparar_callback(page, on_changed)
    shell_cb = getattr(page, "_shell_atualizar_inbox_badge", None)
    if callable(shell_cb):
        try:
            if qtd_total is not None:
                res = shell_cb(qtd_total)
            else:
                res = shell_cb()
            if inspect.isawaitable(res):
                page.run_task(lambda: res)
        except TypeError:
            _disparar_callback(page, shell_cb)
        except Exception:
            pass


def _executar_aprovacao_em_lote(itens: list[dict]) -> dict[str, Any]:
    """
    Chama `aprovar_rascunhos_em_lote` de `services.lancamento_approval_service`
    (Card #4) com fallback seguro caso ainda não esteja exportado.
    """
    from services import lancamento_approval_service as approval_svc

    fn_lote = getattr(approval_svc, "aprovar_rascunhos_em_lote", None)
    if callable(fn_lote):
        return dict(fn_lote(itens) or {})

    aprovados = 0
    ignorados_incompletos = 0
    falhas: list[dict[str, Any]] = []
    for item in itens or []:
        if not bool(item.get("completo")) or list(item.get("campos_faltantes") or []):
            ignorados_incompletos += 1
            continue
        try:
            aprovar_rascunho_inbox(item)
            aprovados += 1
        except Exception as ex:
            falhas.append({"id": item.get("id"), "erro": str(ex)})
    return {
        "aprovados": aprovados,
        "falhas": falhas,
        "ignorados_incompletos": ignorados_incompletos,
    }


# =============================================================================
# CONSTRUÇÃO DO CARD DE CADA RASCUNHO PENDENTE (ABA "PARA APROVAR")
# =============================================================================
def _montar_card_rascunho(
    item: dict,
    on_aprovar: Callable[[dict], Any],
    on_editar: Callable[[dict], Any],
    on_descartar: Callable[[dict], Any],
    on_dembox: Optional[Callable[[dict], Any]] = None,
    ocupado: bool = False,
    privacidade: bool = False,
) -> ft.Container:
    dados = item.get("dados_estruturados") or {}
    labels = dados.get("_labels") if isinstance(dados.get("_labels"), dict) else {}
    transcricao = str(item.get("transcricao") or "").strip()
    campos_faltantes: list[str] = list(item.get("campos_faltantes") or [])
    avisos: list[str] = list(item.get("avisos") or [])
    completo: bool = bool(item.get("completo")) and len(campos_faltantes) == 0

    tipo = str(dados.get("tipo") or "Despesa")
    eh_receita = tipo.lower() == "receita"
    descricao = str(dados.get("descricao") or "").strip()
    valor_raw = dados.get("valor")
    valor_fmt = _fmt_brl(valor_raw, privacidade=privacidade)
    data_fmt = _fmt_data_segura(dados.get("data"))
    forma = str(dados.get("forma_movimentacao") or "").strip()
    total_parcelas = int(dados.get("total_parcelas") or 1)
    competencia_fmt = _fmt_competencia(dados.get("competencia_mes"))

    conta_nome = str(labels.get("conta_nome") or "").strip()
    cartao_nome = str(labels.get("cartao_nome") or "").strip()
    caixinha_nome = str(labels.get("caixinha_nome") or "").strip()
    categoria_nome = str(labels.get("categoria_nome") or "").strip()
    subcategoria_nome = str(labels.get("subcategoria_nome") or "").strip()
    pote_nome = str(labels.get("pote_nome") or "").strip()
    pote_pos_raw = labels.get("pote_posicao")
    try:
        pote_pos = int(pote_pos_raw) if pote_pos_raw is not None else None
    except (TypeError, ValueError):
        pote_pos = None

    if completo:
        status_pill = _pill("✓ Pronto para aprovar", T.PRIMARY)
    else:
        status_pill = _pill("⚠ Faltam informações", T.WARNING)

    tipo_cor = T.RECEITA if eh_receita else T.DESPESA
    tipo_pill = _pill(tipo, tipo_cor)

    valor_ctrl = ft.Text(
        valor_fmt if valor_fmt else "Valor não definido",
        size=16,
        weight=ft.FontWeight.W_700,
        color=tipo_cor if valor_fmt else T.WARNING,
    )

    topo_row = ft.Row(
        controls=[
            ft.Row(controls=[tipo_pill, status_pill], spacing=6, wrap=True, expand=True),
            valor_ctrl,
        ],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
    )

    desc_ctrl = ft.Text(
        descricao if descricao else "Descrição não identificada",
        size=14.5,
        weight=ft.FontWeight.W_600,
        color=T.TEXT_PRIMARY if descricao else T.WARNING,
    )

    bloco_transcricao = ft.Container(
        content=ft.Row(
            controls=[
                ft.Icon(ft.Icons.RECORD_VOICE_OVER_ROUNDED, size=15, color=T.TEXT_MUTED),
                ft.Text(
                    f'Você disse: "{transcricao}"' if transcricao else "Transcrição indisponível",
                    size=12,
                    italic=True,
                    color=T.TEXT_MUTED,
                    expand=True,
                ),
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.START,
        ),
        bgcolor=T.SURFACE_ALT,
        border=ft.Border(left=ft.BorderSide(3, T.PRIMARY if completo else T.WARNING)),
        border_radius=8,
        padding=pad(h=10, v=8),
    )

    chips: list[ft.Control] = []

    if data_fmt:
        chips.append(_chip_meta(ft.Icons.CALENDAR_TODAY_ROUNDED, data_fmt))

    meio_partes: list[str] = []
    if forma:
        meio_partes.append("DemBox" if forma == "Caixinha" else forma)
    if forma == "Caixinha":
        if caixinha_nome:
            meio_partes.append(caixinha_nome)
    elif forma == "Crédito" and cartao_nome:
        meio_partes.append(cartao_nome)
    elif conta_nome:
        meio_partes.append(conta_nome)
    elif cartao_nome:
        meio_partes.append(cartao_nome)
    elif caixinha_nome:
        meio_partes.append(f"DemBox {caixinha_nome}")

    if meio_partes:
        chips.append(_chip_meta(ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED, " · ".join(meio_partes)))

    if total_parcelas > 1:
        parc_txt = f"{total_parcelas}x"
        try:
            v_num = float(valor_raw or 0)
            if v_num > 0:
                parc_txt = f"{total_parcelas}x de R$ {formatar_moeda_input(v_num / total_parcelas)}"
        except (TypeError, ValueError):
            pass
        chips.append(_chip_meta(ft.Icons.CREDIT_CARD_ROUNDED, parc_txt, cor_texto=T.INFO))

    if categoria_nome:
        cat_txt = f"{emoji_categoria(categoria_nome)} {categoria_nome}"
        if subcategoria_nome:
            cat_txt += f" › {subcategoria_nome}"
        cat_cor = cor_categoria_adaptativa(categoria_nome)
        chips.append(_pill(cat_txt, cat_cor))

    pt_nome_i = str(labels.get("perfil_trabalho_nome") or dados.get("perfil_trabalho_nome") or "").strip()
    pt_tipo_i = str(labels.get("perfil_trabalho_tipo") or dados.get("perfil_trabalho_tipo") or "veiculo_app")
    pt_cor_i = labels.get("perfil_trabalho_cor") or dados.get("perfil_trabalho_cor")
    if not pt_nome_i and (dados.get("categoria_id") or dados.get("subcategoria_id")):
        try:
            from services.trabalho_service import listar_perfis_trabalho
            cid_i = str(dados.get("categoria_id") or "")
            sid_i = str(dados.get("subcategoria_id") or "")
            for pt_item in (listar_perfis_trabalho(apenas_ativos=True) or []):
                c_a = str(pt_item.get("categoria_ancora_id") or "")
                s_a = str(pt_item.get("subcategoria_ancora_id") or "")
                if (s_a and sid_i and s_a == sid_i) or (not s_a and c_a and cid_i and c_a == cid_i):
                    pt_nome_i = str(pt_item.get("nome") or "").strip()
                    pt_tipo_i = str(pt_item.get("tipo") or pt_tipo_i)
                    pt_cor_i = pt_item.get("cor") or pt_cor_i
                    break
        except Exception:
            pass
    if pt_nome_i:
        chips.append(_pill(f"💼 {pt_nome_i}", cor_trabalho_adaptativa(pt_tipo_i, pt_cor_i)))

    if not eh_receita and (pote_pos is not None or pote_nome):
        p_nome_exib = pote_nome or (nome_pote_padrao(pote_pos) if pote_pos else "")
        if p_nome_exib:
            p_emoji = emoji_pote(pote_pos, p_nome_exib)
            p_cor = cor_pote_adaptativa(pote_pos, p_nome_exib)
            chips.append(_pill(f"{p_emoji} {p_nome_exib}", p_cor))

    if competencia_fmt:
        chips.append(_pill(f"📅 Comp. {competencia_fmt}", cor_pote_adaptativa(6)))

    chips_wrap = ft.Row(controls=chips, spacing=6, run_spacing=6, wrap=True)

    controles_card: list[ft.Control] = [
        topo_row,
        desc_ctrl,
        bloco_transcricao,
    ]
    if chips:
        controles_card.append(chips_wrap)

    if avisos:
        bg_info, fg_info = estilo_badge_adaptativo(T.INFO)
        controles_card.append(
            ft.Container(
                content=ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.INFO_OUTLINE_ROUNDED, size=15, color=fg_info),
                        ft.Text(" • ".join(avisos), size=11.5, color=fg_info, expand=True),
                    ],
                    spacing=6,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                bgcolor=bg_info,
                border_radius=8,
                padding=pad(h=10, v=7),
            )
        )

    if not completo and campos_faltantes:
        bg_warn, fg_warn = estilo_badge_adaptativo(T.WARNING)
        linhas_faltantes = "\n".join(f"• {c}" for c in campos_faltantes)
        controles_card.append(
            ft.Container(
                content=ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=16, color=fg_warn),
                        ft.Column(
                            controls=[
                                ft.Text(
                                    "Complete antes de aprovar:",
                                    size=12,
                                    weight=ft.FontWeight.W_600,
                                    color=fg_warn,
                                ),
                                ft.Text(linhas_faltantes, size=11.5, color=fg_warn),
                            ],
                            spacing=2,
                            expand=True,
                        ),
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                bgcolor=bg_warn,
                border=borda(1, T.WARNING),
                border_radius=10,
                padding=pad(h=10, v=8),
            )
        )

    if completo:
        btn_aprovar = ft.FilledButton(
            content="✓ Aprovar",
            disabled=ocupado,
            on_click=lambda _: on_aprovar(item),
            style=ft.ButtonStyle(
                bgcolor=T.NEON,
                color=T.ON_NEON,
                overlay_color=T.NEON_HOVER,
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=pad(h=14, v=10),
                text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_700),
            ),
        )
        btn_editar = ft.OutlinedButton(
            content="✏️ Editar",
            disabled=ocupado,
            on_click=lambda _: on_editar(item),
            style=ft.ButtonStyle(
                color=T.TEXT_PRIMARY,
                side=ft.BorderSide(1, T.BORDER),
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=pad(h=12, v=10),
                text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_600),
            ),
        )
    else:
        btn_aprovar = ft.OutlinedButton(
            content="✓ Aprovar",
            disabled=True,
            tooltip="Complete as informações faltantes antes de aprovar",
            style=ft.ButtonStyle(
                color=T.TEXT_MUTED,
                side=ft.BorderSide(1, T.BORDER),
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=pad(h=12, v=10),
                text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_500),
            ),
        )
        btn_editar = ft.FilledButton(
            content="✏️ Completar e Aprovar",
            disabled=ocupado,
            on_click=lambda _: on_editar(item),
            style=ft.ButtonStyle(
                bgcolor=T.NEON,
                color=T.ON_NEON,
                overlay_color=T.NEON_HOVER,
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=pad(h=14, v=10),
                text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_700),
            ),
        )

    btn_descartar = ft.TextButton(
        content="🗑️ Descartar",
        disabled=ocupado,
        on_click=lambda _: on_descartar(item),
        style=ft.ButtonStyle(
            color=T.ERROR,
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(h=10, v=10),
            text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_600),
        ),
    )

    acoes_controles: list[ft.Control] = [btn_aprovar, btn_editar]
    if not eh_receita and callable(on_dembox) and forma != "Caixinha":
        acoes_controles.append(
            ft.OutlinedButton(
                content="📦 DemBox",
                disabled=ocupado,
                tooltip="Converter para DemBox (escolher existente ou criar + Novo DemBox)",
                on_click=lambda _: on_dembox(item),
                style=ft.ButtonStyle(
                    color=T.PRIMARY,
                    side=ft.BorderSide(1, T.PRIMARY),
                    shape=ft.RoundedRectangleBorder(radius=10),
                    padding=pad(h=10, v=10),
                    text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_600),
                ),
            )
        )
    acoes_controles.append(btn_descartar)

    acoes_row = ft.Row(
        controls=acoes_controles,
        spacing=8,
        run_spacing=8,
        wrap=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )
    controles_card.append(acoes_row)

    return ft.Container(
        content=ft.Column(controls=controles_card, spacing=10, tight=True),
        bgcolor=T.SURFACE,
        border=borda(1, T.BORDER if completo else T.WARNING),
        border_radius=14,
        padding=pad(all_=14),
    )


# =============================================================================
# CONSTRUÇÃO DO CARD DE CADA AVISO FINANCEIRO (ABA "AVISOS")
# =============================================================================
def _montar_card_aviso(
    alerta: AlertaFinanceiro,
    on_acao_rapida: Callable[[AlertaFinanceiro], Any],
    on_dispensar: Optional[Callable[[AlertaFinanceiro], Any]] = None,
    ocupado: bool = False,
    on_adiar: Optional[Callable[[AlertaFinanceiro], Any]] = None,
    on_silenciar_permanente: Optional[Callable[[AlertaFinanceiro], Any]] = None,
    privacidade: bool = False,
) -> ft.Container:
    cor_urg = _cor_urgencia(alerta.urgencia)
    bg_ic, fg_ic = estilo_badge_adaptativo(cor_urg)
    icone_data = _MAPA_ICONES_ALERTA.get(alerta.icone, ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED)
    rotulo_urg = ROTULO_URGENCIA.get(alerta.urgencia, "Aviso")
    rotulo_acao = _ROTULO_ACAO_RAPIDA.get(alerta.acao_tipo, "Resolver")
    valor_fmt = _fmt_brl(alerta.valor, privacidade=privacidade) if alerta.valor is not None else ""

    icone_box = ft.Container(
        content=ft.Icon(icone_data, size=18, color=fg_ic),
        bgcolor=bg_ic,
        width=36,
        height=36,
        border_radius=10,
        alignment=T.centro(),
    )

    topo_row = ft.Row(
        controls=[
            icone_box,
            ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            _pill(rotulo_urg, cor_urg),
                            ft.Text(
                                valor_fmt,
                                size=13.5,
                                weight=ft.FontWeight.W_700,
                                color=cor_urg if alerta.urgencia == "critico" else T.TEXT_PRIMARY,
                                visible=bool(valor_fmt),
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Text(
                        alerta.titulo,
                        size=14,
                        weight=ft.FontWeight.W_600,
                        color=T.TEXT_PRIMARY,
                    ),
                    ft.Text(
                        alerta.subtitulo,
                        size=12,
                        color=T.TEXT_MUTED,
                    ),
                ],
                spacing=3,
                expand=True,
            ),
        ],
        spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.START,
    )

    btn_acao = ft.FilledButton(
        content=rotulo_acao,
        disabled=ocupado,
        on_click=lambda _: on_acao_rapida(alerta),
        style=ft.ButtonStyle(
            bgcolor=T.NEON if alerta.urgencia != "critico" else T.ERROR,
            color=T.ON_NEON if alerta.urgencia != "critico" else "#FFFFFF",
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(h=13, v=9),
            text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_700),
        ),
    )

    acoes_aviso: list[ft.Control] = [btn_acao]

    if callable(on_adiar) or callable(on_silenciar_permanente):
        if callable(on_adiar):
            acoes_aviso.append(
                ft.OutlinedButton(
                    content="Adiar (3d)",
                    disabled=ocupado,
                    tooltip="Lembrar novamente em 3 dias",
                    on_click=lambda _: on_adiar(alerta),
                    style=ft.ButtonStyle(
                        color=T.TEXT_MUTED,
                        side=ft.BorderSide(1, T.BORDER),
                        shape=ft.RoundedRectangleBorder(radius=10),
                        padding=pad(h=10, v=9),
                        text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_600),
                    ),
                )
            )
        if callable(on_silenciar_permanente):
            acoes_aviso.append(
                ft.TextButton(
                    content="Não avisar mais",
                    icon=ft.Icons.NOTIFICATIONS_OFF_OUTLINED,
                    disabled=ocupado,
                    tooltip="Silenciar definitivamente este aviso (não altera o lançamento)",
                    on_click=lambda _: on_silenciar_permanente(alerta),
                    style=ft.ButtonStyle(
                        color=T.TEXT_MUTED,
                        icon_color=T.TEXT_MUTED,
                        shape=ft.RoundedRectangleBorder(radius=10),
                        padding=pad(h=10, v=9),
                        text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_600),
                    ),
                )
            )
    elif callable(on_dispensar):
        acoes_aviso.append(
            ft.TextButton(
                content="Dispensar",
                disabled=ocupado,
                on_click=lambda _: on_dispensar(alerta),
                style=ft.ButtonStyle(
                    color=T.TEXT_MUTED,
                    shape=ft.RoundedRectangleBorder(radius=10),
                    padding=pad(h=10, v=9),
                    text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_600),
                ),
            )
        )

    acoes_row = ft.Row(
        controls=acoes_aviso,
        spacing=8,
        run_spacing=6,
        wrap=True,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )

    return ft.Container(
        content=ft.Column(controls=[topo_row, acoes_row], spacing=10, tight=True),
        bgcolor=T.SURFACE,
        border=ft.Border(
            left=ft.BorderSide(3.5, cor_urg),
            top=ft.BorderSide(1, T.BORDER),
            right=ft.BorderSide(1, T.BORDER),
            bottom=ft.BorderSide(1, T.BORDER),
        ),
        border_radius=12,
        padding=pad(all_=13),
    )


# =============================================================================
# MOTOR REUTILIZÁVEL DE 2 ABAS ("PARA APROVAR" + "AVISOS")
# =============================================================================
def criar_conteudo_central_notificacoes(
    page: ft.Page,
    *,
    on_changed: Optional[Callable[[], None]] = None,
    on_fechar: Optional[Callable[[], None]] = None,
    aba_inicial: str = "para_aprovar",
    modo_tela_cheia: bool = False,
    habilitar_swipe: bool = False,
) -> dict[str, Any]:
    """
    Constrói o conteúdo completo de 2 abas da Central de Notificações:
      - Aba "Para Aprovar" (rascunhos `/voz`, aprovação individual e em lote)
      - Aba "Avisos" (5 gatilhos ordenados por urgência, ações rápidas e Dispensar)

    Retorna um dicionário com `conteudo`, `recarregar`, `selecionar_aba`, `estado`,
    `badge_total_pill` e `badge_total_texto`.
    """
    aba_init = "avisos" if str(aba_inicial or "").strip().lower() == "avisos" else "para_aprovar"
    estado: dict[str, Any] = {
        "aba": aba_init,
        "itens": [],
        "avisos": [],
        "carregando": True,
        "ocupado_id": None,
        "ocupado_lote": False,
        "fechado": False,
    }

    badge_total_texto = ft.Text("0", size=11.5, weight=ft.FontWeight.W_700, color=T.ON_NEON)
    badge_total_pill = ft.Container(
        content=badge_total_texto,
        bgcolor=T.NEON,
        border_radius=999,
        padding=pad(h=8, v=2),
        visible=False,
    )

    txt_cnt_aprovar = ft.Text("0", size=11, weight=ft.FontWeight.W_700, color=T.TEXT_MUTED)
    pill_cnt_aprovar = ft.Container(
        content=txt_cnt_aprovar,
        bgcolor=T.SURFACE_ALT,
        border_radius=999,
        padding=pad(h=7, v=2),
    )

    txt_cnt_avisos = ft.Text("0", size=11, weight=ft.FontWeight.W_700, color=T.TEXT_MUTED)
    pill_cnt_avisos = ft.Container(
        content=txt_cnt_avisos,
        bgcolor=T.SURFACE_ALT,
        border_radius=999,
        padding=pad(h=7, v=2),
    )

    txt_lbl_aprovar = ft.Text("Para Aprovar", size=13, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY)
    txt_lbl_avisos = ft.Text("Avisos", size=13, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED)

    lista_container = ft.Column(
        controls=[],
        spacing=12,
        scroll=ft.ScrollMode.AUTO,
        expand=True,
    )

    def _ir_gravar_voz(_=None):
        if callable(on_fechar):
            on_fechar()
        navegar(page, "/voz")

    def _atualizar_visual_abas():
        em_aprovar = estado["aba"] == "para_aprovar"
        qtd_apr = len(estado["itens"])
        qtd_avs = len(estado["avisos"])
        qtd_total = qtd_apr + qtd_avs

        badge_total_texto.value = str(qtd_total)
        badge_total_pill.visible = qtd_total > 0

        txt_cnt_aprovar.value = str(qtd_apr)
        txt_cnt_avisos.value = str(qtd_avs)

        bg_apr_ativo, fg_apr_ativo = estilo_badge_adaptativo(T.PRIMARY)
        bg_avs_ativo, fg_avs_ativo = estilo_badge_adaptativo(T.ERROR if qtd_avs > 0 else T.PRIMARY)

        tab_aprovar_btn.bgcolor = T.SURFACE if em_aprovar else ft.Colors.TRANSPARENT
        tab_aprovar_btn.border = borda(1, T.BORDER) if em_aprovar else None
        txt_lbl_aprovar.color = T.TEXT_PRIMARY if em_aprovar else T.TEXT_MUTED
        txt_lbl_aprovar.weight = ft.FontWeight.W_700 if em_aprovar else ft.FontWeight.W_500
        pill_cnt_aprovar.bgcolor = bg_apr_ativo if qtd_apr > 0 else T.SURFACE_ALT
        txt_cnt_aprovar.color = fg_apr_ativo if qtd_apr > 0 else T.TEXT_MUTED

        tab_avisos_btn.bgcolor = T.SURFACE if not em_aprovar else ft.Colors.TRANSPARENT
        tab_avisos_btn.border = borda(1, T.BORDER) if not em_aprovar else None
        txt_lbl_avisos.color = T.TEXT_PRIMARY if not em_aprovar else T.TEXT_MUTED
        txt_lbl_avisos.weight = ft.FontWeight.W_700 if not em_aprovar else ft.FontWeight.W_500
        pill_cnt_avisos.bgcolor = bg_avs_ativo if qtd_avs > 0 else T.SURFACE_ALT
        txt_cnt_avisos.color = fg_avs_ativo if qtd_avs > 0 else T.TEXT_MUTED

    def _renderizar_lista():
        _atualizar_visual_abas()
        lista_container.controls.clear()

        if estado["carregando"]:
            lista_container.controls.append(
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.ProgressRing(width=28, height=28, stroke_width=3, color=T.PRIMARY),
                            ft.Text("Carregando central de notificações...", size=13, color=T.TEXT_MUTED),
                        ],
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=12,
                    ),
                    alignment=T.centro(),
                    padding=pad(v=40),
                )
            )
        elif estado["aba"] == "para_aprovar":
            itens = estado["itens"]
            if not itens:
                bg_soft, fg_soft = estilo_badge_adaptativo(T.PRIMARY)
                lista_container.controls.append(
                    ft.Container(
                        content=ft.Column(
                            controls=[
                                ft.Container(
                                    content=ft.Icon(
                                        ft.Icons.NOTIFICATIONS_NONE_ROUNDED,
                                        size=36,
                                        color=fg_soft,
                                    ),
                                    bgcolor=bg_soft,
                                    width=68,
                                    height=68,
                                    border_radius=999,
                                    alignment=T.centro(),
                                ),
                                ft.Text(
                                    "Nenhum lançamento aguardando revisão",
                                    size=15,
                                    weight=ft.FontWeight.W_600,
                                    color=T.TEXT_PRIMARY,
                                    text_align=ft.TextAlign.CENTER,
                                ),
                                ft.Text(
                                    "Grave um lançamento por voz para revisar e aprovar com 1 clique aqui.",
                                    size=12.5,
                                    color=T.TEXT_MUTED,
                                    text_align=ft.TextAlign.CENTER,
                                ),
                                ft.Container(height=4),
                                T.botao_primario(
                                    "Gravar por Voz",
                                    icone=ft.Icons.MIC_ROUNDED,
                                    on_click=_ir_gravar_voz,
                                ),
                            ],
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=10,
                        ),
                        alignment=T.centro(),
                        padding=pad(h=16, v=32),
                    )
                )
            else:
                prontos = [
                    it for it in itens
                    if bool(it.get("completo")) and len(list(it.get("campos_faltantes") or [])) == 0
                ]
                if len(prontos) >= 1:
                    lista_container.controls.append(
                        ft.Container(
                            content=ft.Row(
                                controls=[
                                    ft.Text(
                                        f"{len(prontos)} pronto(s) para aprovação rápida",
                                        size=12,
                                        color=T.TEXT_MUTED,
                                        weight=ft.FontWeight.W_500,
                                        expand=True,
                                    ),
                                    ft.FilledButton(
                                        content=f"✓ Aprovar todos prontos ({len(prontos)})",
                                        disabled=bool(estado["ocupado_lote"] or estado["ocupado_id"]),
                                        on_click=lambda _: page.run_task(_acao_aprovar_lote),
                                        style=ft.ButtonStyle(
                                            bgcolor=T.NEON,
                                            color=T.ON_NEON,
                                            overlay_color=T.NEON_HOVER,
                                            shape=ft.RoundedRectangleBorder(radius=10),
                                            padding=pad(h=12, v=8),
                                            text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_700),
                                        ),
                                    ),
                                ],
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                spacing=8,
                            ),
                            bgcolor=T.SURFACE_ALT,
                            border=borda(1, T.BORDER),
                            border_radius=12,
                            padding=pad(h=12, v=8),
                        )
                    )

                for item in itens:
                    item_id = str(item.get("id") or "")
                    lista_container.controls.append(
                        _montar_card_rascunho(
                            item=item,
                            on_aprovar=lambda it: page.run_task(_acao_aprovar, it),
                            on_editar=lambda it: page.run_task(_acao_editar, it),
                            on_descartar=lambda it: page.run_task(_acao_descartar, it),
                            on_dembox=lambda it: page.run_task(_acao_editar, it, True),
                            ocupado=(estado["ocupado_lote"] or estado["ocupado_id"] == item_id),
                            privacidade=_obter_priv_inbox(page),
                        )
                    )
        else:
            avisos = estado["avisos"]
            if not avisos:
                bg_ok, fg_ok = estilo_badge_adaptativo(T.PRIMARY)
                lista_container.controls.append(
                    ft.Container(
                        content=ft.Column(
                            controls=[
                                ft.Container(
                                    content=ft.Icon(
                                        ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                                        size=36,
                                        color=fg_ok,
                                    ),
                                    bgcolor=bg_ok,
                                    width=68,
                                    height=68,
                                    border_radius=999,
                                    alignment=T.centro(),
                                ),
                                ft.Text(
                                    "Tudo em dia por aqui!",
                                    size=15,
                                    weight=ft.FontWeight.W_600,
                                    color=T.TEXT_PRIMARY,
                                    text_align=ft.TextAlign.CENTER,
                                ),
                                ft.Text(
                                    "Nenhum vencimento crítico, fatura em aberto, DemBox negativo, repasse ou manutenção pendente.",
                                    size=12.5,
                                    color=T.TEXT_MUTED,
                                    text_align=ft.TextAlign.CENTER,
                                ),
                            ],
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=10,
                        ),
                        alignment=T.centro(),
                        padding=pad(h=16, v=32),
                    )
                )
            else:
                avisos_antigos = filtrar_avisos_antigos(avisos, limiar_dias=LIMIAR_DIAS_ATRASO_ANTIGO)
                ultima_urgencia: Optional[str] = None
                for alerta in avisos:
                    if alerta.urgencia != ultima_urgencia:
                        ultima_urgencia = alerta.urgencia
                        cor_secao = _cor_urgencia(alerta.urgencia)
                        lista_container.controls.append(
                            ft.Row(
                                controls=[
                                    ft.Container(
                                        width=8,
                                        height=8,
                                        border_radius=999,
                                        bgcolor=cor_secao,
                                    ),
                                    ft.Text(
                                        ROTULO_URGENCIA.get(alerta.urgencia, "Avisos"),
                                        size=12,
                                        weight=ft.FontWeight.W_700,
                                        color=T.TEXT_MUTED,
                                    ),
                                ],
                                spacing=6,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            )
                        )
                        if alerta.urgencia == "critico" and avisos_antigos:
                            qtd_ant = len(avisos_antigos)
                            txt_ant = (
                                "1 aviso com mais de 2 meses de atraso"
                                if qtd_ant == 1
                                else f"{qtd_ant} avisos com mais de 2 meses de atraso"
                            )
                            bg_ant, fg_ant = estilo_badge_adaptativo(T.WARNING)
                            lista_container.controls.append(
                                ft.Container(
                                    content=ft.Row(
                                        controls=[
                                            ft.Icon(
                                                ft.Icons.HISTORY_TOGGLE_OFF_ROUNDED,
                                                size=16,
                                                color=fg_ant,
                                            ),
                                            ft.Text(
                                                txt_ant,
                                                size=11.5,
                                                weight=ft.FontWeight.W_600,
                                                color=T.TEXT_PRIMARY,
                                                expand=True,
                                            ),
                                            ft.OutlinedButton(
                                                content="Silenciar antigos (+60d)",
                                                disabled=bool(estado["ocupado_lote"] or estado["ocupado_id"]),
                                                tooltip="Silenciar permanentemente todos os avisos com mais de 60 dias de atraso (sem alterar transações)",
                                                on_click=lambda _, alvo=list(avisos_antigos): page.run_task(
                                                    _acao_silenciar_antigos, alvo
                                                ),
                                                style=ft.ButtonStyle(
                                                    color=fg_ant,
                                                    side=ft.BorderSide(1, T.cor_com_opacidade(T.WARNING, 0.45)),
                                                    shape=ft.RoundedRectangleBorder(radius=9),
                                                    padding=pad(h=10, v=6),
                                                    text_style=ft.TextStyle(size=11.5, weight=ft.FontWeight.W_700),
                                                ),
                                            ),
                                        ],
                                        spacing=8,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    ),
                                    bgcolor=bg_ant,
                                    border=borda(1, T.cor_com_opacidade(T.WARNING, 0.30)),
                                    border_radius=10,
                                    padding=pad(h=10, v=7),
                                )
                            )
                    lista_container.controls.append(
                        _montar_card_aviso(
                            alerta=alerta,
                            on_acao_rapida=lambda al: page.run_task(_acao_rapida_aviso, al),
                            on_dispensar=lambda al: page.run_task(_acao_dispensar_aviso, al),
                            on_adiar=lambda al: page.run_task(_executar_dispensa_aviso, al, "adiado"),
                            on_silenciar_permanente=lambda al: page.run_task(_executar_dispensa_aviso, al, "permanente"),
                            ocupado=(estado["ocupado_lote"] or estado["ocupado_id"] == alerta.chave_ciclo),
                            privacidade=_obter_priv_inbox(page),
                        )
                    )

        if not estado["fechado"]:
            try:
                page.update()
            except Exception:
                pass

    def selecionar_aba(nova_aba: str):
        alvo = "avisos" if str(nova_aba or "").strip().lower() == "avisos" else "para_aprovar"
        if estado["aba"] == alvo:
            return
        estado["aba"] = alvo
        _renderizar_lista()

    async def recarregar(forcar: bool = True):
        estado["carregando"] = True
        _renderizar_lista()
        try:
            itens, avisos = await asyncio.gather(
                asyncio.to_thread(listar_inbox_pendentes, forcar),
                asyncio.to_thread(listar_avisos_ativos, page, None, forcar),
            )
            estado["itens"] = list(itens or [])
            estado["avisos"] = list(avisos or [])
            _notificar_badge_shell(page, None, len(estado["itens"]) + len(estado["avisos"]))
        except Exception as ex:
            estado["itens"] = []
            estado["avisos"] = []
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Não foi possível carregar o Sininho. Tente novamente."), "erro")
        finally:
            estado["carregando"] = False
            _renderizar_lista()

    async def _acao_aprovar(item: dict):
        if not item.get("completo"):
            mostrar_feedback(
                page,
                "Este rascunho ainda tem informações faltantes. Clique em 'Completar e Aprovar'.",
                "alerta",
            )
            return

        item_id = str(item.get("id") or "")
        estado["ocupado_id"] = item_id
        _renderizar_lista()
        try:
            await asyncio.to_thread(aprovar_rascunho_inbox, item)
            invalidar_cache_alertas()
            mostrar_feedback(page, "Lançamento aprovado e salvo com sucesso!", "sucesso")
            _notificar_badge_shell(page, on_changed)
            await recarregar(forcar=True)
        except ValueError as ve:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ve, fallback="Não foi possível concluir a operação. Tente novamente."), "alerta")
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao aprovar lançamento. Tente novamente."), "erro")
        finally:
            estado["ocupado_id"] = None
            _renderizar_lista()

    async def _acao_aprovar_lote():
        itens_prontos = [
            it for it in estado["itens"]
            if bool(it.get("completo")) and len(list(it.get("campos_faltantes") or [])) == 0
        ]
        if not itens_prontos:
            mostrar_feedback(page, "Nenhum rascunho pronto para aprovação em lote.", "info")
            return

        estado["ocupado_lote"] = True
        _renderizar_lista()
        try:
            res = await asyncio.to_thread(_executar_aprovacao_em_lote, itens_prontos)
            aprovados = int(res.get("aprovados") or 0)
            falhas = list(res.get("falhas") or [])
            invalidar_cache_alertas()
            if aprovados > 0 and not falhas:
                mostrar_feedback(page, f"{aprovados} lançamento(s) aprovado(s) com sucesso!", "sucesso")
            elif aprovados > 0 and falhas:
                mostrar_feedback(
                    page,
                    f"{aprovados} aprovado(s), mas {len(falhas)} falharam. Revise os pendentes.",
                    "alerta",
                )
            else:
                mostrar_feedback(page, "Nenhum lançamento pôde ser aprovado em lote.", "erro")
            _notificar_badge_shell(page, on_changed)
            await recarregar(forcar=True)
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro na aprovação em lote. Tente novamente."), "erro")
        finally:
            estado["ocupado_lote"] = False
            _renderizar_lista()

    async def _acao_editar(item: dict, forcar_dembox: bool = False):
        from views.widgets.lancamento_sheet import abrir_lancamento_async

        item_id = str(item.get("id") or "")
        dados = item.get("dados_estruturados") or {}
        transcricao = str(item.get("transcricao") or "").strip()
        prefill = rascunho_para_prefill(dados)
        if forcar_dembox or prefill.get("forma_movimentacao") == "Caixinha" or prefill.get("caixinha_id"):
            prefill["forma_movimentacao"] = "Caixinha"
            prefill["conta_id"] = None
            prefill["cartao_id"] = None

        async def _finalizar_aprovacao_editada(lanc_id: Optional[str]):
            try:
                await asyncio.to_thread(marcar_inbox_aprovado, item_id, lanc_id)
            except Exception:
                pass
            invalidar_cache_alertas()
            _notificar_badge_shell(page, on_changed)
            mostrar_feedback(page, "Rascunho completado e aprovado!", "sucesso")

        def _on_saved_id(lanc_id: Optional[str]):
            page.run_task(_finalizar_aprovacao_editada, lanc_id)

        if callable(on_fechar):
            on_fechar()
            await asyncio.sleep(0.08)
        await abrir_lancamento_async(
            page,
            prefill=prefill,
            referencia_transcricao=transcricao,
            on_saved_id=_on_saved_id,
        )

    async def _acao_descartar(item: dict):
        item_id = str(item.get("id") or "")
        estado["ocupado_id"] = item_id
        _renderizar_lista()
        try:
            await asyncio.to_thread(descartar_inbox, item_id)
            mostrar_feedback(page, "Rascunho descartado da Caixa de Entrada.", "info")
            _notificar_badge_shell(page, on_changed)
            await recarregar(forcar=True)
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao descartar rascunho. Tente novamente."), "erro")
        finally:
            estado["ocupado_id"] = None
            _renderizar_lista()

    async def _acao_rapida_aviso(alerta: AlertaFinanceiro):
        payload = dict(alerta.acao_payload or {})

        if alerta.acao_tipo == "abrir_fatura":
            if callable(on_fechar):
                on_fechar()
            cartao_id = str(payload.get("cartao_id") or "").strip()
            fatura_id = str(payload.get("fatura_id") or "").strip() or None
            if cartao_id:
                ir_cartao(page, cartao_id, fatura_id=fatura_id)
            else:
                ir_cartoes(page)
            return

        if alerta.acao_tipo == "cobrir_dembox":
            cx_dict = payload.get("dembox")
            if isinstance(cx_dict, dict):
                try:
                    from services import supabase_client as db
                    from views.widgets.dembox_abastecer_modal import abrir_modal_abastecer_dembox

                    if callable(on_fechar):
                        on_fechar()

                    def _pos_cobertura():
                        invalidar_cache_alertas()
                        _notificar_badge_shell(page, on_changed)
                        if not estado["fechado"]:
                            page.run_task(recarregar, True)

                    abrir_modal_abastecer_dembox(
                        page=page,
                        db=db,
                        cx=cx_dict,
                        on_sucesso=_pos_cobertura,
                        status_inicial="Pago",
                    )
                    return
                except Exception:
                    pass
            if callable(on_fechar):
                on_fechar()
            ir_caixinhas(page)
            return

        estado["ocupado_id"] = alerta.chave_ciclo
        _renderizar_lista()
        try:
            ok, msg = await asyncio.to_thread(executar_acao_rapida_alerta, alerta)
            if ok:
                invalidar_cache_alertas()
                mostrar_feedback(page, msg, "sucesso")
                _notificar_badge_shell(page, on_changed)
                await recarregar(forcar=True)
            else:
                mostrar_feedback(page, msg, "erro")
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao executar ação rápida. Tente novamente."), "erro")
        finally:
            estado["ocupado_id"] = None
            _renderizar_lista()

    async def _executar_dispensa_aviso(alerta: AlertaFinanceiro, modo: str):
        try:
            dias = 3 if modo == "adiado" else 3650
            await asyncio.to_thread(
                dispensar_aviso,
                page,
                None,
                alerta.chave_ciclo,
                dias,
                modo,
            )
            estado["avisos"] = [a for a in estado["avisos"] if a.chave_ciclo != alerta.chave_ciclo]
            invalidar_cache_alertas()
            qtd_total = len(estado["itens"]) + len(estado["avisos"])
            _notificar_badge_shell(page, on_changed, qtd_total)
            msg = (
                "Aviso adiado — vamos lembrar você novamente em 3 dias."
                if modo == "adiado"
                else "Aviso silenciado definitivamente (o lançamento não foi alterado)."
            )
            mostrar_feedback(page, msg, "info")
            _renderizar_lista()
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao dispensar aviso. Tente novamente."), "erro")

    async def _acao_silenciar_antigos(avisos_antigos: list[AlertaFinanceiro]):
        chaves = [a.chave_ciclo for a in (avisos_antigos or []) if a.chave_ciclo]
        if not chaves:
            return
        estado["ocupado_lote"] = True
        _renderizar_lista()
        try:
            qtd = await asyncio.to_thread(
                silenciar_avisos_em_lote,
                page,
                None,
                chaves,
                "permanente",
            )
            chaves_set = set(chaves)
            estado["avisos"] = [a for a in estado["avisos"] if a.chave_ciclo not in chaves_set]
            invalidar_cache_alertas()
            qtd_total = len(estado["itens"]) + len(estado["avisos"])
            _notificar_badge_shell(page, on_changed, qtd_total)
            mostrar_feedback(
                page,
                f"{qtd} aviso(s) antigo(s) (+60d) silenciado(s) definitivamente.",
                "info",
            )
        except Exception as ex:
            mostrar_feedback(page, _sec.mensagem_erro_amigavel(ex, fallback="Erro ao silenciar avisos antigos. Tente novamente."), "erro")
        finally:
            estado["ocupado_lote"] = False
            _renderizar_lista()

    async def _acao_dispensar_aviso(alerta: AlertaFinanceiro):
        dlg_disp: dict[str, Optional[ft.AlertDialog]] = {"ref": None}

        def _fechar_dlg(_=None):
            if dlg_disp["ref"] is not None:
                fechar_dialogo(page, dlg_disp["ref"])

        async def _escolher(modo: str):
            _fechar_dlg()
            await _executar_dispensa_aviso(alerta, modo)

        dialogo = ft.AlertDialog(
            modal=True,
            bgcolor=T.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=16),
            title=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.NOTIFICATIONS_OFF_ROUNDED, color=T.WARNING, size=20),
                    ft.Text(
                        "Dispensar notificação",
                        size=15.5,
                        weight=ft.FontWeight.BOLD,
                        color=T.TEXT_PRIMARY,
                        expand=True,
                    ),
                ],
            ),
            content=ft.Container(
                width=340,
                content=ft.Column(
                    tight=True,
                    spacing=10,
                    controls=[
                        ft.Text(
                            f'Como deseja tratar "{alerta.titulo}"?',
                            size=12.5,
                            color=T.TEXT_MUTED,
                        ),
                        ft.Container(
                            padding=pad(h=12, v=10),
                            border_radius=12,
                            bgcolor=T.SURFACE_ALT,
                            border=borda(1, T.BORDER),
                            ink=True,
                            on_click=lambda _: page.run_task(_escolher, "adiado"),
                            content=ft.Row(
                                spacing=10,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Icon(ft.Icons.SNOOZE_ROUNDED, size=19, color=T.INFO),
                                    ft.Column(
                                        spacing=1,
                                        expand=True,
                                        controls=[
                                            ft.Text("Perguntar novamente depois", size=12.5, weight=ft.FontWeight.W_700, color=T.TEXT_PRIMARY),
                                            ft.Text("Adia este aviso temporariamente (3 dias).", size=11, color=T.TEXT_MUTED),
                                        ],
                                    ),
                                ],
                            ),
                        ),
                        ft.Container(
                            padding=pad(h=12, v=10),
                            border_radius=12,
                            bgcolor=T.cor_com_opacidade(T.DESPESA, 0.08),
                            border=borda(1, T.cor_com_opacidade(T.DESPESA, 0.35)),
                            ink=True,
                            on_click=lambda _: page.run_task(_escolher, "permanente"),
                            content=ft.Row(
                                spacing=10,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    ft.Icon(ft.Icons.DO_NOT_DISTURB_ON_ROUNDED, size=19, color=T.DESPESA),
                                    ft.Column(
                                        spacing=1,
                                        expand=True,
                                        controls=[
                                            ft.Text("Não perguntar mais sobre esta pendência", size=12.5, weight=ft.FontWeight.W_700, color=T.DESPESA),
                                            ft.Text("Dispensa definitiva salva na sua conta.", size=11, color=T.TEXT_MUTED),
                                        ],
                                    ),
                                ],
                            ),
                        ),
                    ],
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=_fechar_dlg),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        dlg_disp["ref"] = dialogo
        abrir_dialogo(page, dialogo)

    # Barra segmentada de 2 abas
    tab_aprovar_btn = ft.Container(
        content=ft.Row(
            controls=[txt_lbl_aprovar, pill_cnt_aprovar],
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=6,
        ),
        border_radius=10,
        padding=pad(h=10, v=9),
        expand=True,
        ink=True,
        on_click=lambda _: selecionar_aba("para_aprovar"),
    )
    tab_avisos_btn = ft.Container(
        content=ft.Row(
            controls=[txt_lbl_avisos, pill_cnt_avisos],
            alignment=ft.MainAxisAlignment.CENTER,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=6,
        ),
        border_radius=10,
        padding=pad(h=10, v=9),
        expand=True,
        ink=True,
        on_click=lambda _: selecionar_aba("avisos"),
    )

    barra_abas = ft.Container(
        content=ft.Row(
            controls=[tab_aprovar_btn, tab_avisos_btn],
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=T.SURFACE_ALT,
        border=borda(1, T.BORDER),
        border_radius=12,
        padding=pad(all_=4),
    )

    area_lista: ft.Control = ft.Container(
        content=lista_container,
        padding=pad(h=14, v=10) if modo_tela_cheia else pad(all_=14),
        expand=True,
    )

    if habilitar_swipe:
        def _ao_deslizar_horizontal(e):
            vel = getattr(e, "primary_velocity", None)
            if vel is None:
                return
            if vel < -150:
                selecionar_aba("avisos")
            elif vel > 150:
                selecionar_aba("para_aprovar")

        area_lista = ft.GestureDetector(
            content=area_lista,
            on_horizontal_drag_end=_ao_deslizar_horizontal,
            expand=True,
        )

    conteudo = ft.Column(
        controls=[
            ft.Container(
                content=barra_abas,
                padding=pad(h=14, top=10, bottom=4),
            ),
            area_lista,
        ],
        spacing=0,
        expand=True,
    )

    _renderizar_lista()

    return {
        "conteudo": conteudo,
        "recarregar": recarregar,
        "selecionar_aba": selecionar_aba,
        "estado": estado,
        "badge_total_pill": badge_total_pill,
        "badge_total_texto": badge_total_texto,
        "ir_gravar_voz": _ir_gravar_voz,
    }


# =============================================================================
# ABERTURA DO MODAL / BOTTOMSHEET (API PÚBLICA — DESKTOP & FALLBACK)
# =============================================================================
async def abrir_inbox_sheet_async(
    page: ft.Page,
    on_changed: Optional[Callable[[], None]] = None,
    aba_inicial: str = "para_aprovar",
) -> None:
    """
    Abre a Central de Notificações (Sininho) em painel modal compacto no Desktop
    (AlertDialog) ou BottomSheet caso chamado diretamente no Mobile.
    """
    mobile = is_mobile(page)
    dlg_ref: dict[str, Optional[ft.Control]] = {"dlg": None}
    central_ref: dict[str, Any] = {}

    def _fechar(_=None):
        est = central_ref.get("estado")
        if isinstance(est, dict):
            if est.get("fechado"):
                return
            est["fechado"] = True
        fechar_dialogo(page, dlg_ref["dlg"])

    central = criar_conteudo_central_notificacoes(
        page,
        on_changed=on_changed,
        on_fechar=_fechar,
        aba_inicial=aba_inicial,
        modo_tela_cheia=False,
        habilitar_swipe=mobile,
    )
    central_ref.update(central)

    btn_gravar_header = ft.FilledButton(
        content="+ Gravar" if mobile else "+ Gravar por Voz",
        icon=ft.Icons.MIC_ROUNDED,
        on_click=central["ir_gravar_voz"],
        style=ft.ButtonStyle(
            bgcolor=T.NEON,
            color=T.ON_NEON,
            icon_color=T.ON_NEON,
            overlay_color=T.NEON_HOVER,
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(h=12, v=8),
            text_style=ft.TextStyle(size=12, weight=ft.FontWeight.W_700),
        ),
    )

    header = ft.Container(
        content=ft.Row(
            controls=[
                ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE_ROUNDED, color=T.PRIMARY, size=22),
                        ft.Text(
                            "Notificações" if mobile else "Central de Notificações",
                            size=16 if mobile else 17,
                            weight=ft.FontWeight.W_700,
                            color=T.TEXT_PRIMARY,
                        ),
                        central["badge_total_pill"],
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    expand=True,
                ),
                btn_gravar_header,
                ft.IconButton(
                    icon=ft.Icons.CLOSE_ROUNDED,
                    icon_color=T.TEXT_MUTED,
                    tooltip="Fechar",
                    on_click=_fechar,
                ),
            ],
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        padding=pad(left=16, right=8, top=10, bottom=10),
        border=borda_bottom(1, T.BORDER),
    )

    corpo_altura = min(580, max(360, int((getattr(page, "height", None) or 760) * 0.74)))
    corpo_largura = min(660, max(320, int((getattr(page, "width", None) or 900) - 48)))

    conteudo_interno = ft.Column(
        controls=[
            header,
            central["conteudo"],
        ],
        spacing=0,
        expand=True,
    )

    def _on_dismiss(_=None):
        central["estado"]["fechado"] = True

    if mobile:
        dlg = ft.BottomSheet(
            content=ft.Container(
                content=conteudo_interno,
                height=corpo_altura,
                bgcolor=T.SURFACE,
                border_radius=ft.BorderRadius(top_left=20, top_right=20, bottom_left=0, bottom_right=0),
            ),
            bgcolor=T.SURFACE,
            show_drag_handle=True,
            scrollable=True,
            on_dismiss=_on_dismiss,
        )
    else:
        dlg = ft.AlertDialog(
            modal=False,
            bgcolor=T.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=18),
            content_padding=pad(all_=0),
            content=ft.Container(
                content=conteudo_interno,
                width=corpo_largura,
                height=corpo_altura,
                bgcolor=T.SURFACE,
                border_radius=18,
            ),
            on_dismiss=_on_dismiss,
        )

    dlg_ref["dlg"] = dlg
    abrir_dialogo(page, dlg)
    await central["recarregar"](forcar=True)


def abrir_inbox_sheet(
    page: ft.Page,
    on_changed: Optional[Callable[[], None]] = None,
    aba_inicial: str = "para_aprovar",
) -> None:
    """Wrapper síncrono conveniente que agenda abrir_inbox_sheet_async no event loop."""
    page.run_task(abrir_inbox_sheet_async, page, on_changed, aba_inicial)
