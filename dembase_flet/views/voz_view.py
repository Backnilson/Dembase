"""
=============================================================================
DemBase v3 — views/voz_view.py  (Flet 1.0.1)
Tela dedicada e ultraleve de Lançamento por Voz (/voz).
- Carregamento instantâneo: consulta apenas metadados leves em background
  (nunca carrega Dashboard, Calendário, resumo de 6 Potes ou Relatórios).
- Fluxo de 2 toques: 1º toque inicia gravação (pulso + timer 00:00),
  2º toque finaliza, lê bytes, apaga arquivo temporário e processa via IA.
- Fallback gracioso Web/HTTP/sem microfone: upload de áudio (FilePicker)
  ou digitação/ditado rápido pelo teclado (mesmo pipeline IA + Preview).
- Preview obrigatório antes de enviar para a Caixa de Entrada (Sininho).
=============================================================================
"""
from __future__ import annotations

import asyncio
from datetime import datetime
import inspect
import os
from pathlib import Path
import tempfile
import time
import uuid
from typing import Any, Optional

import flet as ft

from core.constants import MESES_NOMES, formatar_data_br, formatar_moeda_input
from core.nav import navegar
from core.responsive import is_mobile
from core.router import ROTA_DASHBOARD
import core.theme as T
from core.theme import (
    borda,
    borda_bottom,
    botao_outline,
    botao_primario,
    campo_estilo,
    centro,
    mostrar_feedback,
    pad,
)
from core.theme_tokens import (
    cor_categoria_adaptativa,
    cor_pote_adaptativa,
    emoji_categoria,
    emoji_pote,
    estilo_badge_adaptativo,
    nome_pote_padrao,
)
from services.inbox_service import (
    carregar_contexto_leve_voz,
    contar_inbox_pendentes,
    salvar_rascunho_inbox,
)
from services.voice_ai import VoiceAIError, obter_voice_service
try:
    from services.voice_ai.audio_capture import (
        calcular_nivel_pcm16,
        criar_gravador_flet,
        detectar_mime_audio,
        extrair_chunk_pcm16,
        gravador_disponivel,
        ler_e_apagar_audio_temp,
        pcm16_para_wav_bytes,
    )
except ImportError:
    from services.voice_ai.audio_capture import (
        calcular_nivel_pcm16,
        criar_gravador_flet,
        detectar_mime_audio,
        extrair_chunk_pcm16,
        flet_audio_recorder_disponivel as gravador_disponivel,
        ler_e_apagar_audio_temp,
        pcm16_para_wav_bytes,
    )
from views.widgets.inbox_sheet import abrir_inbox_sheet_async


_EXEMPLOS_VOZ: list[tuple[str, str]] = [
    ("💳", '"Comprei 3 bonecos de R$ 85 no mercado no Itaú crédito"'),
    ("📦", '"50 de gasolina na caixinha Moto no Pix"'),
    ("💰", '"Recebi 200 de evento no Santander"'),
]


# =============================================================================
# HELPERS LOCAIS
# =============================================================================
def _fmt_brl(valor: Any) -> str:
    try:
        v = float(valor)
        if v <= 0:
            return ""
        return f"R$ {formatar_moeda_input(v)}"
    except (TypeError, ValueError):
        return ""


def _fmt_data_segura(data_iso: Optional[str]) -> str:
    if not data_iso:
        return ""
    try:
        return formatar_data_br(str(data_iso)[:10])
    except Exception:
        return str(data_iso)[:10]


def _fmt_competencia(comp_iso: Optional[str]) -> str:
    if not comp_iso:
        return ""
    try:
        dt = datetime.strptime(str(comp_iso)[:10], "%Y-%m-%d")
        return f"{MESES_NOMES[dt.month - 1][:3]}/{dt.year}"
    except Exception:
        return str(comp_iso)[:7]


def _fmt_timer(segundos: int) -> str:
    mins = max(0, segundos) // 60
    segs = max(0, segundos) % 60
    return f"{mins:02d}:{segs:02d}"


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
        border_radius=999,
        padding=pad(h=10, v=4),
    )


async def _chamar_talvez_async(fn, *args, **kwargs):
    res = fn(*args, **kwargs)
    if inspect.isawaitable(res):
        return await res
    return res


def _registrar_servico(page: ft.Page, ctrl: Any) -> None:
    """Registra um Service/Control Flet 1.0.1 em page.services ou page.overlay."""
    if ctrl is None:
        return
    try:
        if isinstance(ctrl, ft.Service) and hasattr(page, "services") and page.services is not None:
            if ctrl not in page.services:
                page.services.append(ctrl)
            return
    except Exception:
        pass
    try:
        if ctrl not in page.overlay:
            page.overlay.append(ctrl)
    except Exception:
        pass


def _notificar_badge_shell(page: ft.Page) -> None:
    shell_cb = getattr(page, "_shell_atualizar_inbox_badge", None)
    if not callable(shell_cb):
        return
    try:
        res = shell_cb()
        if inspect.isawaitable(res):
            page.run_task(lambda: res)
    except Exception:
        pass


_MAX_PCM_BYTES = 10 * 1024 * 1024  # ~5 min de áudio mono 16kHz PCM16 (~32 KB/s)


def _eh_erro_permissao_mic(exc: BaseException) -> bool:
    """Identifica erros explícitos de permissão de microfone negada no navegador/SO."""
    msg = str(exc or "").lower()
    return any(
        termo in msg
        for termo in (
            "notallowederror",
            "permissiondenied",
            "permission denied",
            "permiss",
            "denied",
            "negad",
        )
    )


def _mensagem_permissao_negada() -> str:
    return (
        "Permissão de microfone bloqueada no navegador. "
        "Toque no ícone de cadeado (ou ajustes do site) ao lado do endereço, "
        "libere o Microfone e tente novamente — ou use 'Enviar áudio gravado' ou 'Digitar / ditar rápido' abaixo."
    )


def _apagar_temp_silencioso(path: Optional[str]) -> None:
    if not path:
        return
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


# =============================================================================
# CONSTRUTOR PRINCIPAL DA VIEW /voz
# =============================================================================
def construir_view_voz(page: ft.Page) -> ft.View:
    """
    Constrói a tela dedicada /voz (standalone, sem Shell, carregamento instantâneo).
    """
    mobile = is_mobile(page)
    modo_web = bool(getattr(page, "web", False))

    estado: dict[str, Any] = {
        "fase": "idle",              # idle | recording | processing | preview | error
        "segundos": 0,
        "pulso_ativo": False,
        "timer_task": None,
        "recorder": None,
        "temp_audio_path": None,
        "modo_web_stream": modo_web,
        "capturando_stream": False,
        "pcm_chunks": [],
        "pcm_bytes_total": 0,
        "stream_sample_rate": 16000,
        "stream_channels": 1,
        "nivel_voz": 0.0,
        "voz_detectada": False,
        "ultimo_update_viz": 0.0,
        "ultimo_chunk_ts": 0.0,
        "contexto": None,
        "contexto_carregando": False,
        "resultado": None,
        "origem_atual": "voz",       # voz | texto
        "erro_msg": "",
        "aviso_mic": "",
        "mostrar_texto_rapido": False,
        "salvando": False,
        "inbox_count": 0,
        "desmontado": False,
    }

    # ── FilePicker (Flet 1.0.1 Service) para fallback de upload de áudio ──────
    audio_picker = ft.FilePicker()
    _registrar_servico(page, audio_picker)

    # ── Controles dinâmicos do Header (Sininho com badge numérico) ────────────
    badge_txt = ft.Text("0", size=10, weight=ft.FontWeight.W_700, color="#FFFFFF")
    badge_dot = ft.Container(
        content=badge_txt,
        bgcolor=T.ERROR,
        border_radius=999,
        padding=pad(h=5, v=1),
        right=2,
        top=2,
        visible=False,
    )

    def _safe_update():
        if estado["desmontado"]:
            return
        try:
            page.update()
        except Exception:
            pass

    def _aplicar_badge(qtd: int):
        estado["inbox_count"] = max(0, int(qtd or 0))
        badge_txt.value = "99+" if estado["inbox_count"] > 99 else str(estado["inbox_count"])
        badge_dot.visible = estado["inbox_count"] > 0
        _safe_update()

    async def _atualizar_badge_inbox():
        try:
            qtd = await asyncio.to_thread(contar_inbox_pendentes, True)
            _aplicar_badge(qtd)
        except Exception:
            pass

    async def _carregar_contexto_background():
        if estado["contexto"] is not None or estado["contexto_carregando"]:
            return
        estado["contexto_carregando"] = True
        try:
            ctx = await asyncio.to_thread(carregar_contexto_leve_voz)
            estado["contexto"] = ctx
        except Exception:
            estado["contexto"] = None
        finally:
            estado["contexto_carregando"] = False

    async def _garantir_contexto():
        if estado["contexto"] is not None:
            return estado["contexto"]
        try:
            ctx = await asyncio.to_thread(carregar_contexto_leve_voz)
            estado["contexto"] = ctx
            return ctx
        except Exception as exc:
            raise VoiceAIError(
                "Não foi possível carregar suas contas e categorias para entender o lançamento. "
                "Verifique sua conexão e tente novamente."
            ) from exc

    async def _abrir_sininho(_=None):
        await abrir_inbox_sheet_async(
            page,
            on_changed=lambda: page.run_task(_atualizar_badge_inbox),
        )

    btn_sininho = ft.Stack(
        controls=[
            ft.IconButton(
                icon=ft.Icons.NOTIFICATIONS_OUTLINED,
                icon_color=T.TEXT_PRIMARY,
                icon_size=23,
                tooltip="Caixa de Entrada (Sininho)",
                on_click=_abrir_sininho,
            ),
            badge_dot,
        ],
        width=44,
        height=44,
    )

    btn_dashboard = ft.OutlinedButton(
        content="Dashboard",
        icon=ft.Icons.DASHBOARD_OUTLINED,
        on_click=lambda _: navegar(page, ROTA_DASHBOARD),
        style=ft.ButtonStyle(
            color=T.TEXT_MUTED,
            icon_color=T.TEXT_MUTED,
            side=ft.BorderSide(1, T.BORDER),
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=pad(h=12 if mobile else 14, v=8),
            text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_600),
        ),
    )

    bg_mic_logo, fg_mic_logo = estilo_badge_adaptativo(T.PRIMARY)
    header = ft.Container(
        content=ft.Row(
            controls=[
                ft.Row(
                    controls=[
                        ft.Container(
                            content=ft.Icon(ft.Icons.MIC_ROUNDED, size=18, color=fg_mic_logo),
                            bgcolor=bg_mic_logo,
                            width=34,
                            height=34,
                            border_radius=10,
                            alignment=centro(),
                        ),
                        ft.Text(
                            "DemBase Voz",
                            size=16 if mobile else 18,
                            weight=ft.FontWeight.W_700,
                            color=T.TEXT_PRIMARY,
                        ),
                    ],
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    expand=True,
                ),
                btn_sininho,
                btn_dashboard,
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=T.SURFACE,
        border=borda_bottom(1, T.BORDER),
        padding=pad(h=16 if mobile else 24, v=10),
    )

    # ── Controles reativos do palco central ───────────────────────────────────
    timer_text = ft.Text(
        "00:00",
        size=28,
        weight=ft.FontWeight.W_700,
        color=T.ERROR,
    )
    pulse_ring = ft.Container(
        width=140,
        height=140,
        border_radius=999,
        bgcolor=T.ERROR,
        opacity=0.22,
        scale=ft.Scale(1.0),
        animate_scale=ft.Animation(600, ft.AnimationCurve.EASE_IN_OUT),
        animate_opacity=ft.Animation(600, ft.AnimationCurve.EASE_IN_OUT),
    )

    # ── Visualizador de ondas sonoras em tempo real (7 barras reativas) ───────
    _BARRAS_PESOS = (0.42, 0.72, 0.94, 1.0, 0.90, 0.68, 0.40)
    _INTERVALO_VIZ_SEG = 0.10
    _cor_viz_ativa = T.NEON if T.IS_DARK else T.PRIMARY
    viz_barras: list[ft.Container] = [
        ft.Container(
            width=6,
            height=8,
            border_radius=999,
            bgcolor=T.BORDER,
            animate=ft.Animation(110, ft.AnimationCurve.EASE_OUT),
        )
        for _ in _BARRAS_PESOS
    ]
    viz_status_text = ft.Text(
        "Aguardando som do microfone...",
        size=11.5,
        weight=ft.FontWeight.W_600,
        color=T.TEXT_MUTED,
        text_align=ft.TextAlign.CENTER,
    )
    viz_container = ft.Container(
        content=ft.Column(
            controls=[
                ft.Row(
                    controls=viz_barras,
                    alignment=ft.MainAxisAlignment.CENTER,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=6,
                    height=38,
                ),
                viz_status_text,
            ],
            spacing=4,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=T.SURFACE,
        border=borda(1, T.BORDER),
        border_radius=14,
        padding=pad(h=18, v=8),
    )

    def _atualizar_visualizador(nivel: float, *, forcar: bool = False) -> None:
        agora = time.monotonic()
        if not forcar and (agora - estado["ultimo_update_viz"]) < _INTERVALO_VIZ_SEG:
            return
        estado["ultimo_update_viz"] = agora
        n = max(0.0, min(1.0, float(nivel)))
        estado["nivel_voz"] = n
        ativo = n >= 0.04
        if ativo:
            estado["voz_detectada"] = True

        cor_barra = _cor_viz_ativa if ativo else T.BORDER
        fase_onda = (agora * 8.0) % 6.28
        for idx, (barra, peso) in enumerate(zip(viz_barras, _BARRAS_PESOS)):
            # Leve variação orgânica entre barras enquanto há voz ativa
            fator_org = 0.86 + 0.14 * ((idx + int(fase_onda)) % 3) / 2.0 if ativo else 1.0
            altura = int(8 + (30 * n * peso * fator_org))
            barra.height = max(8, min(38, altura))
            barra.bgcolor = cor_barra

        if ativo:
            viz_status_text.value = "Ouvindo sua voz..."
            viz_status_text.color = _cor_viz_ativa
        elif estado["voz_detectada"]:
            viz_status_text.value = "Microfone ativo"
            viz_status_text.color = T.TEXT_MUTED
        else:
            viz_status_text.value = "Aguardando som do microfone..."
            viz_status_text.color = T.TEXT_MUTED

        if estado["fase"] == "recording":
            _safe_update()

    campo_texto_rapido = ft.TextField(
        **campo_estilo(
            hint_text='Ex: "50 de gasolina na caixinha Moto no Pix"',
            multiline=True,
            min_lines=2,
            max_lines=4,
        )
    )

    palco_container = ft.Container(expand=False)

    # ── Controle de timer e gravação ──────────────────────────────────────────
    def _parar_timer():
        task = estado.get("timer_task")
        if task is not None and not task.done():
            task.cancel()
        estado["timer_task"] = None

    async def _loop_timer():
        try:
            while estado["fase"] == "recording" and not estado["desmontado"]:
                await asyncio.sleep(1.0)
                if estado["fase"] != "recording":
                    break
                estado["segundos"] += 1
                estado["pulso_ativo"] = not estado["pulso_ativo"]
                timer_text.value = _fmt_timer(estado["segundos"])
                pulse_ring.scale = ft.Scale(1.20 if estado["pulso_ativo"] else 1.0)
                pulse_ring.opacity = 0.12 if estado["pulso_ativo"] else 0.28
                if estado["modo_web_stream"]:
                    # Se não chegou chunk recente (>0.4s), retorna barras ao repouso
                    if (time.monotonic() - estado["ultimo_chunk_ts"]) > 0.40:
                        _atualizar_visualizador(0.0, forcar=True)
                    else:
                        _safe_update()
                else:
                    # Desktop: feedback suave do equalizador durante a gravação
                    _atualizar_visualizador(0.45 if estado["pulso_ativo"] else 0.22, forcar=True)
        except asyncio.CancelledError:
            pass

    def _on_audio_stream(e: Any) -> None:
        """Recebe chunks PCM16 em tempo real via WebSocket no modo Web/PWA."""
        if estado["desmontado"] or not estado["capturando_stream"]:
            return
        chunk = extrair_chunk_pcm16(e)
        if not chunk:
            return
        estado["ultimo_chunk_ts"] = time.monotonic()
        if estado["pcm_bytes_total"] + len(chunk) <= _MAX_PCM_BYTES:
            estado["pcm_chunks"].append(chunk)
            estado["pcm_bytes_total"] += len(chunk)
        nivel = calcular_nivel_pcm16(chunk)
        _atualizar_visualizador(nivel)

    def _obter_ou_criar_recorder() -> tuple[Any, bool]:
        if estado["recorder"] is not None:
            return estado["recorder"], False
        if not gravador_disponivel():
            return None, False
        try:
            if estado["modo_web_stream"]:
                rec = criar_gravador_flet(
                    on_stream=_on_audio_stream,
                    encoder_pcm=True,
                    sample_rate=estado["stream_sample_rate"],
                    channels=estado["stream_channels"],
                )
            else:
                rec = criar_gravador_flet(
                    encoder_pcm=False,
                    sample_rate=estado["stream_sample_rate"],
                    channels=estado["stream_channels"],
                )
        except Exception as exc:
            print(f"[DemBase Voz] Falha ao inicializar AudioRecorder: {exc}")
            rec = None
        if rec is not None:
            _registrar_servico(page, rec)
            estado["recorder"] = rec
            return rec, True
        return None, False

    # Registro antecipado do AudioRecorder na montagem da view para que o cliente
    # Web/Mobile já tenha o serviço montado antes do 1º toque no microfone.
    _obter_ou_criar_recorder()

    # ── Pipeline IA (Áudio ou Texto) -> Preview Obrigatório ──────────────────
    async def _processar_bytes_audio(audio_bytes: bytes, mime_type: str):
        estado["fase"] = "processing"
        estado["origem_atual"] = "voz"
        estado["erro_msg"] = ""
        _renderizar_palco()
        try:
            contexto = await _garantir_contexto()
            svc = obter_voice_service()
            resultado = await asyncio.to_thread(
                svc.processar_audio, audio_bytes, mime_type, contexto
            )
            estado["resultado"] = resultado
            estado["fase"] = "preview"
        except VoiceAIError as exc:
            estado["erro_msg"] = str(exc)
            estado["fase"] = "error"
        except Exception as exc:
            estado["erro_msg"] = (
                f"Não consegui entender o áudio agora ({exc}). "
                "Verifique sua conexão e tente novamente."
            )
            estado["fase"] = "error"
        _renderizar_palco()

    async def _processar_texto_rapido(_=None):
        texto = str(campo_texto_rapido.value or "").strip()
        if not texto:
            mostrar_feedback(page, "Digite ou dite o lançamento antes de enviar.", "alerta")
            return

        estado["fase"] = "processing"
        estado["origem_atual"] = "texto"
        estado["erro_msg"] = ""
        _renderizar_palco()
        try:
            contexto = await _garantir_contexto()
            svc = obter_voice_service()
            resultado = await asyncio.to_thread(svc.processar_texto, texto, contexto)
            campo_texto_rapido.value = ""
            estado["resultado"] = resultado
            estado["fase"] = "preview"
        except VoiceAIError as exc:
            estado["erro_msg"] = str(exc)
            estado["fase"] = "error"
        except Exception as exc:
            estado["erro_msg"] = (
                f"Não foi possível processar o texto agora ({exc}). Tente novamente."
            )
            estado["fase"] = "error"
        _renderizar_palco()

    # ── Ação 1º toque: iniciar gravação ───────────────────────────────────────
    async def _iniciar_gravacao(_=None):
        estado["aviso_mic"] = ""
        estado["erro_msg"] = ""
        rec, recem_criado = _obter_ou_criar_recorder()
        if rec is None:
            estado["aviso_mic"] = (
                "O gravador de microfone ao vivo não está disponível neste ambiente. "
                "Use 'Enviar áudio gravado' ou 'Digitar / ditar rápido' abaixo."
            )
            estado["mostrar_texto_rapido"] = True
            _renderizar_palco()
            return

        # Se o serviço foi anexado agora, sincroniza com o cliente antes de invocar métodos.
        if recem_criado:
            _safe_update()

        try:
            if hasattr(rec, "has_permission"):
                tem_perm = await _chamar_talvez_async(rec.has_permission)
                if tem_perm is False:
                    estado["aviso_mic"] = _mensagem_permissao_negada()
                    estado["mostrar_texto_rapido"] = True
                    _renderizar_palco()
                    return

            if estado["modo_web_stream"]:
                estado["pcm_chunks"] = []
                estado["pcm_bytes_total"] = 0
                estado["capturando_stream"] = True
                iniciado = await _chamar_talvez_async(rec.start_recording)
                if iniciado is False:
                    estado["capturando_stream"] = False
                    estado["aviso_mic"] = _mensagem_permissao_negada()
                    estado["mostrar_texto_rapido"] = True
                    _renderizar_palco()
                    return
            else:
                temp_path = os.path.join(
                    tempfile.gettempdir(),
                    f"dembase_voz_{uuid.uuid4().hex}.wav",
                )
                estado["temp_audio_path"] = temp_path
                iniciado = await _chamar_talvez_async(rec.start_recording, temp_path)
                if iniciado is False:
                    _apagar_temp_silencioso(temp_path)
                    estado["temp_audio_path"] = None
                    estado["aviso_mic"] = _mensagem_permissao_negada()
                    estado["mostrar_texto_rapido"] = True
                    _renderizar_palco()
                    return

            estado["fase"] = "recording"
            estado["segundos"] = 0
            estado["pulso_ativo"] = True
            estado["voz_detectada"] = False
            estado["ultimo_chunk_ts"] = time.monotonic()
            timer_text.value = "00:00"
            pulse_ring.scale = ft.Scale(1.15)
            pulse_ring.opacity = 0.24
            _atualizar_visualizador(0.0, forcar=True)
            estado["ultimo_update_viz"] = 0.0
            _renderizar_palco()

            _parar_timer()
            estado["timer_task"] = asyncio.create_task(_loop_timer())
        except Exception as exc:
            estado["capturando_stream"] = False
            estado["pcm_chunks"] = []
            estado["pcm_bytes_total"] = 0
            _apagar_temp_silencioso(estado.get("temp_audio_path"))
            estado["temp_audio_path"] = None
            if _eh_erro_permissao_mic(exc):
                estado["aviso_mic"] = _mensagem_permissao_negada()
            else:
                print(f"[DemBase Voz] Erro ao iniciar gravação: {exc}")
                estado["aviso_mic"] = (
                    "Não foi possível acessar o microfone neste dispositivo/navegador. "
                    "Verifique se o microfone está liberado no navegador ou use "
                    "'Enviar áudio gravado' ou 'Digitar / ditar rápido' abaixo."
                )
            estado["mostrar_texto_rapido"] = True
            estado["fase"] = "idle"
            _renderizar_palco()

    # ── Ação 2º toque: parar gravação e enviar para IA ────────────────────────
    async def _finalizar_gravacao(_=None):
        _parar_timer()
        rec = estado.get("recorder")
        temp_path = estado.get("temp_audio_path")
        estado["temp_audio_path"] = None

        output_path = None
        if rec is not None:
            try:
                output_path = await _chamar_talvez_async(rec.stop_recording)
            except Exception as exc:
                estado["capturando_stream"] = False
                estado["pcm_chunks"] = []
                estado["pcm_bytes_total"] = 0
                _apagar_temp_silencioso(temp_path)
                estado["erro_msg"] = f"Erro ao finalizar a gravação: {exc}"
                estado["fase"] = "error"
                _renderizar_palco()
                return

        # ── Modo Web/PWA: áudio capturado via streaming PCM16 em RAM ──────────
        if estado["modo_web_stream"]:
            # Pequena margem para chegada do último frame WebSocket em rede móvel
            if not estado["pcm_chunks"]:
                await asyncio.sleep(0.15)
            estado["capturando_stream"] = False
            chunks = list(estado["pcm_chunks"])
            estado["pcm_chunks"] = []
            estado["pcm_bytes_total"] = 0
            _apagar_temp_silencioso(temp_path)

            try:
                audio_bytes = pcm16_para_wav_bytes(
                    chunks,
                    sample_rate=estado["stream_sample_rate"],
                    channels=estado["stream_channels"],
                    validar_silencio=True,
                )
            except VoiceAIError as exc:
                estado["erro_msg"] = str(exc)
                estado["fase"] = "error"
                _renderizar_palco()
                return
            except Exception as exc:
                estado["erro_msg"] = f"Não foi possível montar o áudio gravado ({exc})."
                estado["fase"] = "error"
                _renderizar_palco()
                return

            await _processar_bytes_audio(audio_bytes, "audio/wav")
            return

        # ── Modo Desktop / Nativo: leitura efêmera de arquivo temporário ──────
        caminho_final = str(output_path or temp_path or "").strip()

        if not caminho_final or caminho_final.startswith("blob:") or caminho_final.startswith("http"):
            _apagar_temp_silencioso(temp_path)
            estado["aviso_mic"] = (
                "Neste navegador Web, o áudio do microfone não pôde ser lido diretamente. "
                "Use 'Enviar áudio gravado' ou 'Digitar / ditar rápido' abaixo."
            )
            estado["mostrar_texto_rapido"] = True
            estado["fase"] = "idle"
            _renderizar_palco()
            return

        try:
            audio_bytes, mime_type = ler_e_apagar_audio_temp(caminho_final)
            if temp_path and temp_path != caminho_final:
                _apagar_temp_silencioso(temp_path)
        except VoiceAIError as exc:
            _apagar_temp_silencioso(temp_path)
            estado["erro_msg"] = str(exc)
            estado["fase"] = "error"
            _renderizar_palco()
            return
        except Exception as exc:
            _apagar_temp_silencioso(temp_path)
            estado["erro_msg"] = f"Não foi possível ler o áudio gravado ({exc})."
            estado["fase"] = "error"
            _renderizar_palco()
            return

        await _processar_bytes_audio(audio_bytes, mime_type)

    async def _cancelar_gravacao(_=None):
        _parar_timer()
        estado["capturando_stream"] = False
        estado["pcm_chunks"] = []
        estado["pcm_bytes_total"] = 0
        rec = estado.get("recorder")
        temp_path = estado.get("temp_audio_path")
        estado["temp_audio_path"] = None
        if rec is not None:
            try:
                if hasattr(rec, "cancel_recording"):
                    await _chamar_talvez_async(rec.cancel_recording)
                else:
                    await _chamar_talvez_async(rec.stop_recording)
            except Exception:
                pass
        _apagar_temp_silencioso(temp_path)
        estado["fase"] = "idle"
        _renderizar_palco()

    # ── Fallback: Upload de arquivo de áudio via FilePicker (Flet 1.0.1) ──────
    async def _enviar_arquivo_audio(_=None):
        try:
            arquivos = await audio_picker.pick_files(
                dialog_title="Selecione um áudio gravado",
                file_type=ft.FilePickerFileType.AUDIO,
                allow_multiple=False,
                with_data=True,
            )
        except Exception as exc:
            mostrar_feedback(page, f"Não foi possível abrir o seletor de áudio: {exc}", "erro")
            return

        if not arquivos:
            return

        arq = arquivos[0]
        nome = str(getattr(arq, "name", "") or "audio.wav")
        mime = detectar_mime_audio(nome)
        audio_bytes = getattr(arq, "bytes", None)

        if not audio_bytes:
            caminho = getattr(arq, "path", None)
            if caminho and os.path.exists(caminho):
                try:
                    audio_bytes = Path(caminho).read_bytes()
                except OSError as exc:
                    mostrar_feedback(page, f"Erro ao ler arquivo de áudio: {exc}", "erro")
                    return

        if not audio_bytes:
            mostrar_feedback(
                page,
                "Não foi possível ler o conteúdo do arquivo selecionado.",
                "alerta",
            )
            return

        await _processar_bytes_audio(bytes(audio_bytes), mime)

    def _alternar_texto_rapido(_=None):
        estado["mostrar_texto_rapido"] = not estado["mostrar_texto_rapido"]
        _renderizar_palco()

    def _voltar_para_mic(_=None):
        estado["resultado"] = None
        estado["erro_msg"] = ""
        estado["fase"] = "idle"
        _renderizar_palco()

    # ── Ação Preview: Enviar p/ Sininho ───────────────────────────────────────
    async def _enviar_para_sininho(_=None):
        resultado = estado.get("resultado")
        if resultado is None or estado["salvando"]:
            return
        estado["salvando"] = True
        _renderizar_palco()
        try:
            await asyncio.to_thread(
                salvar_rascunho_inbox,
                resultado,
                estado.get("origem_atual") or "voz",
            )
            estado["resultado"] = None
            estado["fase"] = "idle"
            mostrar_feedback(
                page,
                "Enviado para o Sininho! Revise e aprove quando quiser.",
                "sucesso",
            )
            await _atualizar_badge_inbox()
            _notificar_badge_shell(page)
        except Exception as exc:
            mostrar_feedback(page, f"Não foi possível enviar para o Sininho: {exc}", "erro")
        finally:
            estado["salvando"] = False
            _renderizar_palco()

    # ── Blocos visuais de cada fase ───────────────────────────────────────────
    def _montar_barra_fallbacks() -> ft.Control:
        controles: list[ft.Control] = []

        if estado["aviso_mic"]:
            bg_warn, fg_warn = estilo_badge_adaptativo(T.WARNING)
            controles.append(
                ft.Container(
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.MIC_OFF_ROUNDED, size=16, color=fg_warn),
                            ft.Text(estado["aviso_mic"], size=12, color=fg_warn, expand=True),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                    bgcolor=bg_warn,
                    border=borda(1, T.WARNING),
                    border_radius=12,
                    padding=pad(h=12, v=10),
                )
            )

        botoes_alt = ft.Row(
            controls=[
                ft.TextButton(
                    content="Enviar áudio gravado",
                    icon=ft.Icons.UPLOAD_FILE_ROUNDED,
                    on_click=_enviar_arquivo_audio,
                    style=ft.ButtonStyle(
                        color=T.TEXT_MUTED,
                        icon_color=T.TEXT_MUTED,
                        text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_600),
                    ),
                ),
                ft.Text("·", color=T.BORDER, size=14),
                ft.TextButton(
                    content="Digitar / ditar rápido",
                    icon=ft.Icons.KEYBOARD_ALT_OUTLINED,
                    on_click=_alternar_texto_rapido,
                    style=ft.ButtonStyle(
                        color=T.PRIMARY if estado["mostrar_texto_rapido"] else T.TEXT_MUTED,
                        icon_color=T.PRIMARY if estado["mostrar_texto_rapido"] else T.TEXT_MUTED,
                        text_style=ft.TextStyle(size=12.5, weight=ft.FontWeight.W_600),
                    ),
                ),
            ],
            alignment=ft.MainAxisAlignment.CENTER,
            spacing=4,
            wrap=True,
        )
        controles.append(botoes_alt)

        if estado["mostrar_texto_rapido"]:
            controles.append(
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.Text(
                                "Digitar ou usar o ditado do teclado",
                                size=12.5,
                                weight=ft.FontWeight.W_600,
                                color=T.TEXT_PRIMARY,
                            ),
                            campo_texto_rapido,
                            ft.Row(
                                controls=[
                                    botao_primario(
                                        "Entender lançamento",
                                        icone=ft.Icons.AUTO_AWESOME_ROUNDED,
                                        on_click=_processar_texto_rapido,
                                        expand=True,
                                    )
                                ]
                            ),
                        ],
                        spacing=10,
                    ),
                    bgcolor=T.SURFACE,
                    border=borda(1, T.BORDER),
                    border_radius=14,
                    padding=pad(all_=14),
                )
            )

        return ft.Column(controls=controles, spacing=10, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)

    def _montar_palco_idle() -> ft.Control:
        cor_mic_bg = T.NEON if T.IS_DARK else T.PRIMARY
        cor_mic_fg = T.ON_NEON if T.IS_DARK else T.ON_PRIMARY
        bg_halo, _ = estilo_badge_adaptativo(cor_mic_bg)

        botao_mic = ft.Container(
            content=ft.Stack(
                controls=[
                    ft.Container(
                        width=140,
                        height=140,
                        border_radius=999,
                        bgcolor=bg_halo,
                    ),
                    ft.Container(
                        content=ft.Icon(ft.Icons.MIC_ROUNDED, size=48, color=cor_mic_fg),
                        width=112,
                        height=112,
                        border_radius=999,
                        bgcolor=cor_mic_bg,
                        alignment=centro(),
                        left=14,
                        top=14,
                        ink=True,
                        on_click=_iniciar_gravacao,
                        tooltip="Toque para iniciar gravação",
                    ),
                ],
                width=140,
                height=140,
            ),
            alignment=centro(),
        )

        # Cheat-sheet com os 3 exemplos naturais
        itens_exemplos = [
            ft.Container(
                content=ft.Row(
                    controls=[
                        ft.Text(em, size=14),
                        ft.Text(txt, size=12, color=T.TEXT_MUTED, italic=True, expand=True),
                    ],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                bgcolor=T.SURFACE_ALT,
                border=borda(1, T.BORDER),
                border_radius=10,
                padding=pad(h=12, v=8),
            )
            for em, txt in _EXEMPLOS_VOZ
        ]

        cheat_sheet = ft.Container(
            content=ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.TIPS_AND_UPDATES_OUTLINED, size=15, color=T.PRIMARY),
                            ft.Text(
                                "Fale naturalmente — exemplos:",
                                size=12.5,
                                weight=ft.FontWeight.W_600,
                                color=T.TEXT_PRIMARY,
                            ),
                        ],
                        spacing=6,
                    ),
                    *itens_exemplos,
                ],
                spacing=8,
            ),
            bgcolor=T.SURFACE,
            border=borda(1, T.BORDER),
            border_radius=14,
            padding=pad(all_=14),
        )

        return ft.Column(
            controls=[
                ft.Container(height=4),
                ft.Row(
                    controls=[_pill("🎙️ 1 lançamento por vez", T.INFO)],
                    alignment=ft.MainAxisAlignment.CENTER,
                ),
                ft.Container(height=8),
                botao_mic,
                ft.Text(
                    "Toque para começar a falar",
                    size=15,
                    weight=ft.FontWeight.W_600,
                    color=T.TEXT_PRIMARY,
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Text(
                    "Toque novamente quando terminar. Você revisa antes de salvar.",
                    size=12,
                    color=T.TEXT_MUTED,
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Container(height=4),
                _montar_barra_fallbacks(),
                ft.Container(height=4),
                cheat_sheet,
            ],
            spacing=10,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _montar_palco_recording() -> ft.Control:
        botao_stop = ft.Container(
            content=ft.Stack(
                controls=[
                    pulse_ring,
                    ft.Container(
                        content=ft.Icon(ft.Icons.STOP_ROUNDED, size=48, color="#FFFFFF"),
                        width=112,
                        height=112,
                        border_radius=999,
                        bgcolor=T.ERROR,
                        alignment=centro(),
                        left=14,
                        top=14,
                        ink=True,
                        on_click=_finalizar_gravacao,
                        tooltip="Toque novamente para finalizar",
                    ),
                ],
                width=140,
                height=140,
            ),
            alignment=centro(),
        )

        return ft.Column(
            controls=[
                ft.Container(height=10),
                ft.Row(
                    controls=[_pill("● Gravando · 1 lançamento por vez", T.ERROR)],
                    alignment=ft.MainAxisAlignment.CENTER,
                ),
                ft.Container(height=14),
                botao_stop,
                viz_container,
                timer_text,
                ft.Text(
                    "Toque novamente para finalizar",
                    size=15,
                    weight=ft.FontWeight.W_600,
                    color=T.TEXT_PRIMARY,
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Text(
                    "Diga o valor, o que foi, a forma de pagamento e a conta/cartão.",
                    size=12,
                    color=T.TEXT_MUTED,
                    text_align=ft.TextAlign.CENTER,
                ),
                ft.Container(height=8),
                ft.TextButton(
                    content="Cancelar gravação",
                    icon=ft.Icons.CLOSE_ROUNDED,
                    on_click=_cancelar_gravacao,
                    style=ft.ButtonStyle(color=T.TEXT_MUTED),
                ),
            ],
            spacing=10,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _montar_palco_processing() -> ft.Control:
        return ft.Container(
            content=ft.Column(
                controls=[
                    ft.ProgressRing(width=44, height=44, stroke_width=4, color=T.PRIMARY),
                    ft.Container(height=6),
                    ft.Text(
                        "Entendendo seu lançamento...",
                        size=16,
                        weight=ft.FontWeight.W_700,
                        color=T.TEXT_PRIMARY,
                        text_align=ft.TextAlign.CENTER,
                    ),
                    ft.Text(
                        "Transcrevendo e identificando conta, cartão, categoria e pote.",
                        size=12.5,
                        color=T.TEXT_MUTED,
                        text_align=ft.TextAlign.CENTER,
                    ),
                ],
                spacing=8,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            bgcolor=T.SURFACE,
            border=borda(1, T.BORDER),
            border_radius=16,
            padding=pad(h=24, v=44),
            alignment=centro(),
        )

    def _linha_campo(rotulo: str, valor_ctrl: ft.Control) -> ft.Row:
        return ft.Row(
            controls=[
                ft.Text(rotulo, size=12, color=T.TEXT_MUTED, width=116),
                ft.Container(content=valor_ctrl, expand=True),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
        )

    def _valor_ou_faltante(texto: str, texto_faltante: str = "Não identificado") -> ft.Control:
        if texto:
            return ft.Text(texto, size=13.5, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY)
        return _pill(f"⚠ {texto_faltante}", T.WARNING)

    def _montar_palco_preview() -> ft.Control:
        res = estado["resultado"]
        transcricao = str(getattr(res, "transcricao", "") or "").strip()
        dados = getattr(res, "dados_estruturados", None) or {}
        labels = dados.get("_labels") if isinstance(dados.get("_labels"), dict) else {}
        campos_faltantes: list[str] = list(getattr(res, "campos_faltantes", None) or [])
        avisos: list[str] = list(getattr(res, "avisos", None) or [])
        completo = bool(getattr(res, "completo", False)) and len(campos_faltantes) == 0

        tipo = str(dados.get("tipo") or "Despesa")
        eh_receita = tipo.lower() == "receita"
        tipo_cor = T.RECEITA if eh_receita else T.DESPESA
        descricao = str(dados.get("descricao") or "").strip()
        valor_raw = dados.get("valor")
        valor_fmt = _fmt_brl(valor_raw)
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

        # Bloco transcrição literal
        bloco_transcricao = ft.Container(
            content=ft.Row(
                controls=[
                    ft.Icon(ft.Icons.RECORD_VOICE_OVER_ROUNDED, size=18, color=T.PRIMARY),
                    ft.Column(
                        controls=[
                            ft.Text("Você disse:", size=11, weight=ft.FontWeight.W_600, color=T.TEXT_MUTED),
                            ft.Text(
                                f'"{transcricao}"' if transcricao else "(sem transcrição)",
                                size=13.5,
                                italic=True,
                                color=T.TEXT_PRIMARY,
                            ),
                        ],
                        spacing=2,
                        expand=True,
                    ),
                ],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.START,
            ),
            bgcolor=T.SURFACE_ALT,
            border=ft.Border(left=ft.BorderSide(3, T.PRIMARY)),
            border_radius=10,
            padding=pad(h=12, v=10),
        )

        # Montagem das linhas estruturadas
        linhas_campos: list[ft.Control] = [
            _linha_campo("Tipo", _pill(tipo, tipo_cor)),
            _linha_campo("Descrição", _valor_ou_faltante(descricao, "Falta descrição")),
            _linha_campo(
                "Valor",
                ft.Text(valor_fmt, size=16, weight=ft.FontWeight.W_700, color=tipo_cor)
                if valor_fmt
                else _pill("⚠ Falta valor", T.WARNING),
            ),
        ]

        if data_fmt:
            linhas_campos.append(_linha_campo("Data", ft.Text(data_fmt, size=13, color=T.TEXT_PRIMARY)))

        # Forma + Conta / Cartão / DemBox
        meio_ctrl: ft.Control
        if forma == "Caixinha":
            if caixinha_nome:
                meio_ctrl = ft.Text(
                    f"DemBox · {caixinha_nome}",
                    size=13.5,
                    weight=ft.FontWeight.W_600,
                    color=T.TEXT_PRIMARY,
                )
            else:
                meio_ctrl = _pill("⚠ Falta definir o DemBox", T.WARNING)
        elif forma == "Crédito":
            if cartao_nome:
                meio_ctrl = ft.Text(
                    f"Crédito · {cartao_nome}",
                    size=13.5,
                    weight=ft.FontWeight.W_600,
                    color=T.TEXT_PRIMARY,
                )
            else:
                meio_ctrl = _pill("⚠ Falta definir o cartão", T.WARNING)
        elif forma:
            if conta_nome:
                meio_ctrl = ft.Text(
                    f"{forma} · {conta_nome}",
                    size=13.5,
                    weight=ft.FontWeight.W_600,
                    color=T.TEXT_PRIMARY,
                )
            else:
                meio_ctrl = ft.Row(
                    controls=[
                        ft.Text(forma, size=13.5, weight=ft.FontWeight.W_600, color=T.TEXT_PRIMARY),
                        _pill("⚠ Falta definir a conta", T.WARNING),
                    ],
                    spacing=6,
                    wrap=True,
                )
        else:
            meio_ctrl = _pill("⚠ Falta forma / conta", T.WARNING)
        linhas_campos.append(_linha_campo("Pagamento", meio_ctrl))

        # Parcelas (somente se > 1)
        if total_parcelas > 1:
            parc_txt = f"{total_parcelas}x"
            try:
                v_num = float(valor_raw or 0)
                if v_num > 0:
                    parc_txt = f"{total_parcelas}x de R$ {formatar_moeda_input(v_num / total_parcelas)}"
            except (TypeError, ValueError):
                pass
            linhas_campos.append(_linha_campo("Parcelas", _pill(parc_txt, T.INFO)))

        # Categoria / Subcategoria
        if categoria_nome:
            cat_txt = f"{emoji_categoria(categoria_nome)} {categoria_nome}"
            if subcategoria_nome:
                cat_txt += f" › {subcategoria_nome}"
            cat_ctrl = _pill(cat_txt, cor_categoria_adaptativa(categoria_nome))
        else:
            cat_ctrl = _pill("⚠ Falta definir a categoria", T.WARNING)
        linhas_campos.append(_linha_campo("Categoria", cat_ctrl))

        # Pote canônico (somente para Despesa, nunca "6 Potes" genérico)
        if not eh_receita:
            p_nome_exib = pote_nome or (nome_pote_padrao(pote_pos) if pote_pos else "")
            if p_nome_exib:
                p_emoji = emoji_pote(pote_pos, p_nome_exib)
                p_cor = cor_pote_adaptativa(pote_pos, p_nome_exib)
                pote_ctrl = _pill(f"{p_emoji} {p_nome_exib}", p_cor)
            else:
                pote_ctrl = _pill("⚠ Falta definir o pote", T.WARNING)
            linhas_campos.append(_linha_campo("Pote", pote_ctrl))

        # Competência Pote 6 (quando presente)
        if competencia_fmt:
            linhas_campos.append(
                _linha_campo(
                    "Competência",
                    _pill(f"📅 {competencia_fmt}", cor_pote_adaptativa(6)),
                )
            )

        blocos_preview: list[ft.Control] = [
            ft.Row(
                controls=[
                    ft.Text(
                        "Confira antes de enviar",
                        size=15.5,
                        weight=ft.FontWeight.W_700,
                        color=T.TEXT_PRIMARY,
                        expand=True,
                    ),
                    _pill(
                        "✓ Pronto p/ aprovar" if completo else "⚠ Faltam dados",
                        T.PRIMARY if completo else T.WARNING,
                    ),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            bloco_transcricao,
        ]

        # Banner amigável de avisos (ex: falou mais de 1 lançamento)
        if avisos:
            bg_info, fg_info = estilo_badge_adaptativo(T.INFO)
            blocos_preview.append(
                ft.Container(
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.INFO_OUTLINE_ROUNDED, size=16, color=fg_info),
                            ft.Text(" • ".join(avisos), size=12, color=fg_info, expand=True),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                    bgcolor=bg_info,
                    border_radius=10,
                    padding=pad(h=12, v=8),
                )
            )

        # Card dos campos estruturados
        blocos_preview.append(
            ft.Container(
                content=ft.Column(controls=linhas_campos, spacing=10),
                bgcolor=T.SURFACE_ALT,
                border=borda(1, T.BORDER),
                border_radius=12,
                padding=pad(all_=14),
            )
        )

        # Caixa de destaque se houver campos faltantes
        if campos_faltantes:
            bg_warn, fg_warn = estilo_badge_adaptativo(T.WARNING)
            blocos_preview.append(
                ft.Container(
                    content=ft.Row(
                        controls=[
                            ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, size=18, color=fg_warn),
                            ft.Column(
                                controls=[
                                    ft.Text(
                                        "Você pode enviar mesmo assim e completar no Sininho:",
                                        size=12,
                                        weight=ft.FontWeight.W_600,
                                        color=fg_warn,
                                    ),
                                    ft.Text(
                                        "\n".join(f"• {c}" for c in campos_faltantes),
                                        size=11.5,
                                        color=fg_warn,
                                    ),
                                ],
                                spacing=3,
                                expand=True,
                            ),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                    ),
                    bgcolor=bg_warn,
                    border=borda(1, T.WARNING),
                    border_radius=10,
                    padding=pad(h=12, v=10),
                )
            )

        # Ações obrigatórias do Preview
        btn_enviar = botao_primario(
            "Enviando..." if estado["salvando"] else "✓ Enviar p/ Sininho",
            on_click=None if estado["salvando"] else _enviar_para_sininho,
            expand=True,
        )
        btn_regravar = botao_outline(
            "🎙️ Regravar",
            on_click=None if estado["salvando"] else _voltar_para_mic,
        )

        blocos_preview.append(
            ft.Row(
                controls=[btn_regravar, btn_enviar],
                spacing=10,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            )
        )

        return ft.Container(
            content=ft.Column(controls=blocos_preview, spacing=12),
            bgcolor=T.SURFACE,
            border=borda(1, T.BORDER if completo else T.WARNING),
            border_radius=16,
            padding=pad(all_=16),
        )

    def _montar_palco_erro() -> ft.Control:
        bg_err, fg_err = estilo_badge_adaptativo(T.ERROR)
        return ft.Column(
            controls=[
                ft.Container(
                    content=ft.Column(
                        controls=[
                            ft.Container(
                                content=ft.Icon(ft.Icons.MIC_OFF_ROUNDED, size=32, color=fg_err),
                                bgcolor=bg_err,
                                width=60,
                                height=60,
                                border_radius=999,
                                alignment=centro(),
                            ),
                            ft.Text(
                                "Não conseguimos entender este lançamento",
                                size=15.5,
                                weight=ft.FontWeight.W_700,
                                color=T.TEXT_PRIMARY,
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.Text(
                                estado["erro_msg"] or "Ocorreu um problema ao processar o áudio.",
                                size=13,
                                color=T.TEXT_MUTED,
                                text_align=ft.TextAlign.CENTER,
                            ),
                            ft.Container(height=4),
                            botao_primario(
                                "🎙️ Tentar falar novamente",
                                on_click=_voltar_para_mic,
                            ),
                        ],
                        spacing=10,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    bgcolor=T.SURFACE,
                    border=borda(1, T.ERROR),
                    border_radius=16,
                    padding=pad(all_=22),
                    alignment=centro(),
                ),
                _montar_barra_fallbacks(),
            ],
            spacing=12,
        )

    def _renderizar_palco():
        fase = estado["fase"]
        if fase == "recording":
            palco_container.content = _montar_palco_recording()
        elif fase == "processing":
            palco_container.content = _montar_palco_processing()
        elif fase == "preview":
            palco_container.content = _montar_palco_preview()
        elif fase == "error":
            palco_container.content = _montar_palco_erro()
        else:
            palco_container.content = _montar_palco_idle()
        _safe_update()

    # Renderização inicial síncrona (0ms)
    _renderizar_palco()

    # Dispara carregamento leve em background sem travar a abertura da tela
    page.run_task(_carregar_contexto_background)
    page.run_task(_atualizar_badge_inbox)

    corpo_central = ft.Container(
        content=ft.Column(
            controls=[palco_container],
            spacing=0,
            scroll=ft.ScrollMode.AUTO,
            horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        ),
        width=None if mobile else 560,
        padding=pad(h=16 if mobile else 20, v=16),
        expand=True,
    )

    root_container = ft.Container(
        content=ft.Column(
            controls=[
                header,
                ft.Container(
                    content=corpo_central,
                    alignment=ft.Alignment(0, -1),
                    expand=True,
                ),
            ],
            spacing=0,
            expand=True,
        ),
        bgcolor=T.BG,
        expand=True,
    )

    return ft.View(
        route="/voz",
        bgcolor=T.BG,
        padding=0,
        controls=[root_container],
    )
