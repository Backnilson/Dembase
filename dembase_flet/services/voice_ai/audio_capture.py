"""
=============================================================================
DemBase v3 — services/voice_ai/audio_capture.py
Helper desacoplado de captura de áudio para Flet 1.0.1.
Garante limpeza imediata de arquivos temporários (zero persistência de áudio).
=============================================================================
"""
from __future__ import annotations

from array import array
import io
import math
import os
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any, Callable, Optional

from services.voice_ai.base import VoiceAIError

_MIME_POR_EXTENSAO: dict[str, str] = {
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".aac": "audio/aac",
    ".wav": "audio/wav",
    ".webm": "audio/webm",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
}


def flet_audio_recorder_disponivel() -> bool:
    """Retorna True se o pacote `flet_audio_recorder` estiver instalado e importável."""
    try:
        import flet_audio_recorder  # noqa: F401
        return True
    except Exception:
        return False


gravador_disponivel = flet_audio_recorder_disponivel


def detectar_mime_audio(path_ou_nome: str) -> str:
    """Detecta o MIME type adequado a partir da extensão do arquivo de áudio."""
    ext = Path(str(path_ou_nome or "")).suffix.lower().strip()
    return _MIME_POR_EXTENSAO.get(ext, "audio/wav")


def criar_caminho_audio_temp(extensao: str = ".wav") -> str:
    """
    Cria um caminho temporário exclusivo para gravação efêmera de áudio.
    O chamador (ou `ler_e_apagar_audio_temp`) deve garantir a remoção após o uso.
    """
    ext = extensao if extensao.startswith(".") else f".{extensao}"
    fd, temp_path = tempfile.mkstemp(prefix="dembase_voz_", suffix=ext)
    try:
        os.close(fd)
    except OSError:
        pass
    return temp_path


def apagar_arquivo_silencioso(path: Optional[str]) -> bool:
    """Remove um arquivo temporário sem propagar erro caso já não exista."""
    if not path:
        return False
    try:
        if os.path.exists(path):
            os.remove(path)
            return True
    except OSError:
        return False
    return False


def ler_e_apagar_audio_temp(path: str) -> tuple[bytes, str]:
    """
    Lê os bytes de um arquivo temporário de áudio e SEMPRE o apaga em seguida.
    Retorna `(audio_bytes, mime_type)`.
    """
    if not path:
        raise VoiceAIError(
            "Nenhum arquivo de áudio foi gerado pela gravação.",
            codigo="audio_vazio",
        )

    mime_type = detectar_mime_audio(path)
    try:
        if not os.path.exists(path):
            raise VoiceAIError(
                "O áudio gravado não foi encontrado. Tente gravar novamente.",
                codigo="audio_vazio",
            )
        with open(path, "rb") as f:
            audio_bytes = f.read()
    except VoiceAIError:
        raise
    except OSError as exc:
        raise VoiceAIError(
            "Não foi possível ler o áudio gravado. Tente novamente.",
            codigo="erro_leitura_audio",
        ) from exc
    finally:
        apagar_arquivo_silencioso(path)

    if not audio_bytes:
        raise VoiceAIError(
            "Áudio vazio ou inaudível. Tente gravar novamente falando perto do microfone.",
            codigo="audio_vazio",
        )
    return audio_bytes, mime_type


def calcular_nivel_pcm16(pcm_bytes: bytes) -> float:
    """
    Calcula o nível de volume normalizado (`0.0` a `1.0`) de um bloco PCM16 little-endian.
    Usa curva perceptual (raiz quadrada do RMS) para resposta visual natural à fala.
    """
    if not pcm_bytes or len(pcm_bytes) < 2:
        return 0.0
    n_bytes = len(pcm_bytes) - (len(pcm_bytes) % 2)
    amostras = array("h")
    amostras.frombytes(pcm_bytes[:n_bytes])
    if sys.byteorder != "little":
        amostras.byteswap()
    if not amostras:
        return 0.0
    # Amostragem leve (stride) para manter custo mínimo em chunks maiores no mobile
    passo = max(1, len(amostras) // 256)
    soma_quad = 0.0
    cont = 0
    for i in range(0, len(amostras), passo):
        v = amostras[i]
        soma_quad += v * v
        cont += 1
    if cont == 0:
        return 0.0
    rms = math.sqrt(soma_quad / cont) / 32768.0
    # Ganho suave para voz normal (RMS típico de fala fica entre 0.02 e 0.25)
    nivel = min(1.0, math.sqrt(min(1.0, rms * 6.0)))
    return round(nivel, 4)


def pcm16_para_wav_bytes(
    pcm_chunks: bytes | bytearray | list[bytes],
    sample_rate: int = 16000,
    channels: int = 1,
    validar_silencio: bool = False,
) -> bytes:
    """
    Empacota chunks brutos PCM16 (streaming do `flet_audio_recorder`) em WAV na RAM,
    sem gravar nenhum arquivo em disco.
    """
    if isinstance(pcm_chunks, list):
        raw_pcm = b"".join(pcm_chunks)
    else:
        raw_pcm = bytes(pcm_chunks or b"")

    # Garante alinhamento exato de 2 bytes por amostra (PCM 16-bit)
    if len(raw_pcm) % 2 != 0:
        raw_pcm = raw_pcm[:-1]

    if not raw_pcm:
        raise VoiceAIError(
            "Nenhum som foi captado pelo microfone. Fale mais perto do aparelho e tente novamente.",
            codigo="audio_vazio",
        )

    sr = max(8000, int(sample_rate))
    ch = max(1, int(channels))

    if validar_silencio:
        duracao_seg = len(raw_pcm) / float(sr * ch * 2)
        if duracao_seg < 0.20:
            raise VoiceAIError(
                "Áudio muito curto ou nenhum som foi captado pelo microfone. "
                "Toque para gravar, fale o lançamento e depois toque para parar.",
                codigo="audio_vazio",
            )
        if calcular_nivel_pcm16(raw_pcm) < 0.015:
            raise VoiceAIError(
                "Nenhum som foi captado pelo microfone (áudio em silêncio). "
                "Verifique se o microfone do aparelho não está mudo ou bloqueado e tente novamente.",
                codigo="audio_silencioso",
            )

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(ch)
        wf.setsampwidth(2)  # PCM 16-bit = 2 bytes
        wf.setframerate(sr)
        wf.writeframes(raw_pcm)
    return buf.getvalue()


def extrair_chunk_pcm16(evento_ou_chunk: Any) -> bytes:
    """
    Extrai bytes PCM16 brutos de um `AudioRecorderStreamEvent` (ou payload direto).
    Suporta `bytes`, `bytearray`, `memoryview`, `list[int]` e string base64.
    """
    import base64

    bruto = getattr(evento_ou_chunk, "chunk", evento_ou_chunk)
    if bruto is None:
        return b""
    if isinstance(bruto, bytes):
        return bruto
    if isinstance(bruto, (bytearray, memoryview)):
        return bytes(bruto)
    if isinstance(bruto, str):
        texto = bruto.strip()
        if not texto:
            return b""
        try:
            return base64.b64decode(texto)
        except Exception:
            return b""
    if isinstance(bruto, (list, tuple)):
        try:
            return bytes(bruto)
        except (ValueError, TypeError):
            return b""
    return b""


def criar_gravador_flet(
    *,
    on_state_change: Optional[Callable[[Any], Any]] = None,
    on_stream: Optional[Callable[[Any], Any]] = None,
    encoder_pcm: bool = False,
    sample_rate: int = 16000,
    channels: int = 1,
) -> Any:
    """
    Instancia `flet_audio_recorder.AudioRecorder` se disponível no ambiente.
    Retorna `None` de forma segura caso o pacote não esteja instalado.

    Observação Flet 1.0.1+: `AudioRecorderConfiguration` usa `channels` (não `channels_num`).
    Quando `on_stream` é fornecido ou `encoder_pcm=True`, usa `AudioEncoder.PCM16BITS`
    (obrigatório para streaming em tempo real no modo Web/PWA).
    """
    try:
        import flet_audio_recorder as far
    except Exception:
        return None

    usar_pcm = bool(encoder_pcm or on_stream is not None)
    encoder = far.AudioEncoder.PCM16BITS if usar_pcm else far.AudioEncoder.WAV
    config = far.AudioRecorderConfiguration(
        encoder=encoder,
        sample_rate=sample_rate,
        channels=max(1, int(channels)),
    )
    return far.AudioRecorder(
        configuration=config,
        on_state_change=on_state_change,
        on_stream=on_stream,
    )
