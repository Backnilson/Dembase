"""
=============================================================================
DemBase v3 — services/voice_ai/__init__.py
Fachada pública da engine desacoplada de Lançamento por Voz / IA (V2).
Suporta seleção de provedor via env var `VOICE_AI_PROVIDER=gemini|groq`
e extração unitária ou em lote (`VoiceBatchParseResult`).
=============================================================================
"""
from __future__ import annotations

import os
import time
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
    VoiceBatchParseResult,
    VoiceParseResult,
    VoiceProvider,
    VoiceUserContext,
)
from services.voice_ai.gemini_provider import GeminiVoiceProvider
from services.voice_ai.groq_provider import GroqVoiceProvider
from services.voice_ai.validator import (
    rascunho_para_prefill,
    validar_e_normalizar_lote,
    validar_e_normalizar_rascunho,
)


def _exigir_uid_voz(user_id: Optional[str] = None) -> str:
    """
    Deriva o identificador do usuário exclusivamente da sessão autenticada
    (`services.supabase_client.usuario_atual()`). Falha fechado com `PermissionError`
    se não houver sessão autenticada ou se `user_id` explícito divergir.
    """
    from services import supabase_client as _db

    usuario = _db.usuario_atual()
    uid_auth = str(getattr(usuario, "id", None) or "").strip()
    if not uid_auth:
        raise PermissionError("Faça login para utilizar o lançamento por voz.")

    if user_id is not None:
        uid_informado = str(user_id).strip()
        if uid_informado and uid_informado != uid_auth:
            raise PermissionError("Usuário informado diverge da sessão autenticada.")

    return uid_auth


def verificar_cota_voz(user_id: Optional[str] = None) -> str:
    """
    Exige usuário autenticado (derivado da sessão ativa) e aplica rate limiting
    por minuto antes de invocar provedores de IA (Gemini / Groq), protegendo
    contra abuso de cota e bypass via `user_id` externo.
    """
    from core import security as _sec

    try:
        uid_auth = _exigir_uid_voz(user_id)
    except PermissionError as exc:
        raise VoiceAIError(str(exc), codigo="nao_autenticado") from exc
    try:
        _sec.VOICE_RATE_LIMITER.consumir(f"voz:{uid_auth}")
    except _sec.RateLimitExceededError as exc:
        raise VoiceAIError(exc.message, codigo="rate_limit") from exc
    return uid_auth


def criar_provedor_voz(nome_provedor: Optional[str] = None) -> VoiceProvider:
    """Instancia o provedor de Voz/IA a partir de `VOICE_AI_PROVIDER` (default: gemini)."""
    escolha = (nome_provedor or os.getenv("VOICE_AI_PROVIDER") or "gemini").strip().lower()
    if escolha == "groq":
        return GroqVoiceProvider()
    return GeminiVoiceProvider()


class VoiceService:
    """Orquestra provedor de IA + validação determinística anti-alucinação (unitária e em lote)."""

    def __init__(self, provider: Optional[VoiceProvider] = None) -> None:
        self.provider: VoiceProvider = provider or criar_provedor_voz()

    def processar_audio_lote(
        self,
        audio_bytes: bytes,
        mime_type: str,
        contexto: VoiceUserContext,
    ) -> VoiceBatchParseResult:
        verificar_cota_voz()
        t0 = time.perf_counter()
        raw = self.provider.transcrever_e_extrair_audio(audio_bytes, mime_type, contexto)
        latencia_ms = int((time.perf_counter() - t0) * 1000)
        provedor_nome = getattr(self.provider, "nome", "gemini")
        return validar_e_normalizar_lote(
            raw,
            contexto,
            provedor=provedor_nome,
            latencia_ms=latencia_ms,
        )

    def processar_arquivo_temp_lote(
        self,
        path: str,
        contexto: VoiceUserContext,
    ) -> VoiceBatchParseResult:
        """Lê o arquivo temporário de áudio, apaga-o imediatamente e processa em lote na RAM."""
        _exigir_uid_voz()
        audio_bytes, mime_type = ler_e_apagar_audio_temp(path)
        return self.processar_audio_lote(audio_bytes, mime_type, contexto)

    def processar_texto_lote(
        self,
        texto: str,
        contexto: VoiceUserContext,
    ) -> VoiceBatchParseResult:
        verificar_cota_voz()
        t0 = time.perf_counter()
        raw = self.provider.extrair_texto(texto, contexto)
        latencia_ms = int((time.perf_counter() - t0) * 1000)
        provedor_nome = getattr(self.provider, "nome", "gemini")
        return validar_e_normalizar_lote(
            raw,
            contexto,
            transcricao=raw.get("transcricao") or texto,
            provedor=provedor_nome,
            latencia_ms=latencia_ms,
        )

    # --- Métodos unitários legados (retrocompatibilidade V1) ---
    def processar_audio(
        self,
        audio_bytes: bytes,
        mime_type: str,
        contexto: VoiceUserContext,
    ) -> VoiceParseResult:
        lote = self.processar_audio_lote(audio_bytes, mime_type, contexto)
        if lote.itens:
            res = lote.itens[0]
            if lote.avisos:
                for a in lote.avisos:
                    if a not in res.avisos:
                        res.avisos.append(a)
            return res
        return validar_e_normalizar_rascunho({}, contexto, transcricao=lote.transcricao, provedor=lote.provedor)

    def processar_arquivo_temp(
        self,
        path: str,
        contexto: VoiceUserContext,
    ) -> VoiceParseResult:
        """Lê o arquivo temporário de áudio, apaga-o imediatamente e processa em RAM."""
        _exigir_uid_voz()
        audio_bytes, mime_type = ler_e_apagar_audio_temp(path)
        return self.processar_audio(audio_bytes, mime_type, contexto)

    def processar_texto(
        self,
        texto: str,
        contexto: VoiceUserContext,
    ) -> VoiceParseResult:
        lote = self.processar_texto_lote(texto, contexto)
        if lote.itens:
            res = lote.itens[0]
            if lote.avisos:
                for a in lote.avisos:
                    if a not in res.avisos:
                        res.avisos.append(a)
            return res
        return validar_e_normalizar_rascunho({}, contexto, transcricao=lote.transcricao or texto, provedor=lote.provedor)


_DEFAULT_VOICE_SERVICE: Optional[VoiceService] = None
_DEFAULT_PROVIDER_ENV: Optional[str] = None


def obter_voice_service(provider: Optional[VoiceProvider] = None) -> VoiceService:
    """
    Retorna o `VoiceService` padrão (singleton, respeitando `VOICE_AI_PROVIDER`)
    ou uma instância com provedor customizado.
    """
    global _DEFAULT_VOICE_SERVICE, _DEFAULT_PROVIDER_ENV
    if provider is not None:
        return VoiceService(provider=provider)
    env_atual = (os.getenv("VOICE_AI_PROVIDER") or "gemini").strip().lower()
    if _DEFAULT_VOICE_SERVICE is None or _DEFAULT_PROVIDER_ENV != env_atual:
        _DEFAULT_VOICE_SERVICE = VoiceService(provider=criar_provedor_voz(env_atual))
        _DEFAULT_PROVIDER_ENV = env_atual
    return _DEFAULT_VOICE_SERVICE


__all__ = [
    "VoiceService",
    "verificar_cota_voz",
    "criar_provedor_voz",
    "obter_voice_service",
    "VoiceUserContext",
    "VoiceParseResult",
    "VoiceBatchParseResult",
    "VoiceProvider",
    "VoiceAIError",
    "GeminiVoiceProvider",
    "GroqVoiceProvider",
    "validar_e_normalizar_rascunho",
    "validar_e_normalizar_lote",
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
