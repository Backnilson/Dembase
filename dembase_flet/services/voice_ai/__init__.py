"""
=============================================================================
DemBase v3 — services/voice_ai/__init__.py
Fachada pública da engine desacoplada de Lançamento por Voz / IA.
=============================================================================
"""
from __future__ import annotations

from typing import Optional

from services.voice_ai.audio_capture import (
    apagar_arquivo_silencioso,
    calcular_nivel_pcm16,
    criar_caminho_audio_temp,
    criar_gravador_flet,
    detectar_mime_audio,
    extrair_chunk_pcm16,
    flet_audio_recorder_disponivel,
    gravador_disponivel,
    ler_e_apagar_audio_temp,
    pcm16_para_wav_bytes,
)
from services.voice_ai.base import (
    VoiceAIError,
    VoiceParseResult,
    VoiceProvider,
    VoiceUserContext,
)
from services.voice_ai.gemini_provider import GeminiVoiceProvider
from services.voice_ai.validator import (
    rascunho_para_prefill,
    validar_e_normalizar_rascunho,
)


class VoiceService:
    """Orquestra provedor de IA + validação determinística anti-alucinação."""

    def __init__(self, provider: Optional[VoiceProvider] = None) -> None:
        self.provider: VoiceProvider = provider or GeminiVoiceProvider()

    def processar_audio(
        self,
        audio_bytes: bytes,
        mime_type: str,
        contexto: VoiceUserContext,
    ) -> VoiceParseResult:
        raw = self.provider.transcrever_e_extrair_audio(audio_bytes, mime_type, contexto)
        provedor_nome = getattr(self.provider, "nome", "gemini")
        return validar_e_normalizar_rascunho(raw, contexto, provedor=provedor_nome)

    def processar_arquivo_temp(
        self,
        path: str,
        contexto: VoiceUserContext,
    ) -> VoiceParseResult:
        """Lê o arquivo temporário de áudio, apaga-o imediatamente e processa em RAM."""
        audio_bytes, mime_type = ler_e_apagar_audio_temp(path)
        return self.processar_audio(audio_bytes, mime_type, contexto)

    def processar_texto(
        self,
        texto: str,
        contexto: VoiceUserContext,
    ) -> VoiceParseResult:
        raw = self.provider.extrair_texto(texto, contexto)
        provedor_nome = getattr(self.provider, "nome", "gemini")
        return validar_e_normalizar_rascunho(
            raw,
            contexto,
            transcricao=raw.get("transcricao") or texto,
            provedor=provedor_nome,
        )


_DEFAULT_VOICE_SERVICE: Optional[VoiceService] = None


def obter_voice_service(provider: Optional[VoiceProvider] = None) -> VoiceService:
    """Retorna o `VoiceService` padrão (singleton) ou uma instância com provedor customizado."""
    global _DEFAULT_VOICE_SERVICE
    if provider is not None:
        return VoiceService(provider=provider)
    if _DEFAULT_VOICE_SERVICE is None:
        _DEFAULT_VOICE_SERVICE = VoiceService()
    return _DEFAULT_VOICE_SERVICE


__all__ = [
    "VoiceService",
    "obter_voice_service",
    "VoiceUserContext",
    "VoiceParseResult",
    "VoiceProvider",
    "VoiceAIError",
    "GeminiVoiceProvider",
    "validar_e_normalizar_rascunho",
    "rascunho_para_prefill",
    "flet_audio_recorder_disponivel",
    "gravador_disponivel",
    "detectar_mime_audio",
    "calcular_nivel_pcm16",
    "extrair_chunk_pcm16",
    "criar_caminho_audio_temp",
    "apagar_arquivo_silencioso",
    "ler_e_apagar_audio_temp",
    "pcm16_para_wav_bytes",
    "criar_gravador_flet",
]
