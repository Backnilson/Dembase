"""
=============================================================================
DemBase v3 — services/voice_ai/groq_provider.py
Provedor alternativo gratuito de baixa latência via Groq API (httpx):
  - STT: Whisper (`whisper-large-v3-turbo`, configurável via GROQ_STT_MODEL)
  - Extração JSON: LLM (`llama-3.3-70b-versatile`, via GROQ_VOICE_MODEL)
Ativado via env var `VOICE_AI_PROVIDER=groq` + `GROQ_API_KEY`.
=============================================================================
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from services.voice_ai.base import VoiceAIError, VoiceUserContext
from services.voice_ai.gemini_provider import (
    _MAX_AUDIO_ENTRADA_BYTES,
    _MAX_TEXTO_ENTRADA_CHARS,
    _construir_prompt,
    _decodificar_aliases_resposta,
    _extrair_json_resposta,
    _normalizar_mime_audio,
    _sanitizar_detalhe_erro,
)

try:
    from dotenv import load_dotenv as _load_dotenv

    _load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    _load_dotenv(override=False)
except Exception:
    pass

_GROQ_BASE_URL = "https://api.groq.com/openai/v1"
_GROQ_STT_MODEL_PADRAO = "whisper-large-v3-turbo"
_GROQ_LLM_MODEL_PADRAO = "llama-3.3-70b-versatile"

_EXT_POR_MIME: dict[str, str] = {
    "audio/wav": "audio.wav",
    "audio/webm": "audio.webm",
    "audio/ogg": "audio.ogg",
    "audio/mp4": "audio.m4a",
    "audio/mpeg": "audio.mp3",
    "audio/flac": "audio.flac",
    "audio/aac": "audio.aac",
}


def _traduzir_erro_groq(status_code: Optional[int], exc_ou_texto: Any) -> VoiceAIError:
    msg = str(exc_ou_texto or "").lower()
    if status_code == 429 or any(k in msg for k in ("429", "rate limit", "quota", "too many requests")):
        return VoiceAIError(
            "Limite temporário da IA (Groq) atingido. Aguarde alguns instantes e tente novamente.",
            codigo="cota_excedida",
        )
    if status_code in (401, 403) or any(k in msg for k in ("invalid api key", "unauthorized", "authentication")):
        return VoiceAIError(
            "Falha de autenticação com o serviço de IA (Groq). Contate o suporte ou verifique a configuração do servidor.",
            codigo="chave_invalida",
        )
    if status_code == 400:
        return VoiceAIError(
            "Não foi possível processar o áudio/texto na IA (Groq). Tente gravar novamente.",
            codigo="audio_invalido",
        )
    if status_code and status_code >= 500:
        return VoiceAIError(
            "O serviço de IA (Groq) está temporariamente instável. Tente novamente em alguns segundos.",
            codigo="servico_indisponivel",
        )
    if any(k in msg for k in ("timeout", "timed out", "connect", "network", "dns")):
        return VoiceAIError(
            "Sem conexão com o serviço de IA (Groq). Verifique sua internet e tente novamente.",
            codigo="erro_rede",
        )
    detalhe_log = _sanitizar_detalhe_erro(exc_ou_texto, 240)
    print(f"[DemBase Voz] Erro Groq ({status_code or 'rede'}): {detalhe_log}")
    return VoiceAIError(
        "Não foi possível processar seu comando agora. Tente novamente em instantes.",
        codigo="erro_api",
    )


class GroqVoiceProvider:
    """Implementação do `VoiceProvider` usando Groq Whisper + Groq Chat Completions JSON."""

    nome: str = "groq"

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        llm_model: Optional[str] = None,
        stt_model: Optional[str] = None,
        base_url: str = _GROQ_BASE_URL,
        timeout: float = 25.0,
    ) -> None:
        self._api_key_override = api_key
        self._llm_model_override = llm_model
        self._stt_model_override = stt_model
        self._base_url = base_url.rstrip("/")
        self._timeout = float(timeout)
        self._cached_client: Any = None

    def _obter_api_key(self) -> str:
        chave = (self._api_key_override or os.getenv("GROQ_API_KEY") or "").strip()
        if not chave:
            raise VoiceAIError(
                "Chave da IA (GROQ_API_KEY) não configurada. Adicione-a ao arquivo .env ou use VOICE_AI_PROVIDER=gemini.",
                codigo="chave_ausente",
            )
        return chave

    def _obter_stt_model(self) -> str:
        return (self._stt_model_override or os.getenv("GROQ_STT_MODEL") or _GROQ_STT_MODEL_PADRAO).strip()

    def _obter_llm_model(self) -> str:
        return (self._llm_model_override or os.getenv("GROQ_VOICE_MODEL") or _GROQ_LLM_MODEL_PADRAO).strip()

    def _obter_http_client(self) -> Any:
        try:
            import httpx
        except ImportError as exc:
            raise VoiceAIError(
                "Dependência `httpx` não instalada no ambiente Python.",
                codigo="dependencia_ausente",
            ) from exc
        if self._cached_client is None:
            self._cached_client = httpx.Client(timeout=self._timeout)
        return self._cached_client

    def _transcrever_audio(self, audio_bytes: bytes, mime_type: str, api_key: str) -> str:
        mime_norm = _normalizar_mime_audio(mime_type)
        filename = _EXT_POR_MIME.get(mime_norm, "audio.wav")
        client = self._obter_http_client()
        url = f"{self._base_url}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {api_key}"}

        try:
            resp = client.post(
                url,
                headers=headers,
                data={
                    "model": self._obter_stt_model(),
                    "language": "pt",
                    "response_format": "json",
                    "temperature": "0",
                },
                files={"file": (filename, audio_bytes, mime_norm)},
            )
        except Exception as exc:
            raise _traduzir_erro_groq(None, exc) from exc

        if resp.status_code >= 400:
            raise _traduzir_erro_groq(resp.status_code, resp.text)

        try:
            payload = resp.json()
        except Exception as exc:
            raise VoiceAIError(
                "Resposta inválida na transcrição de áudio (Groq). Tente novamente.",
                codigo="resposta_invalida",
            ) from exc

        texto = str(payload.get("text") or "").strip()
        if not texto:
            raise VoiceAIError(
                "Não consegui entender o áudio. Tente gravar novamente falando mais perto do microfone.",
                codigo="inaudivel",
            )
        return texto

    def _chamar_llm_json(
        self,
        prompt: str,
        api_key: str,
        alias_map: Optional[dict[str, str]] = None,
    ) -> dict[str, Any]:
        client = self._obter_http_client()
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": self._obter_llm_model(),
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": "Você responde EXCLUSIVAMENTE com um objeto JSON válido conforme especificado.",
                },
                {"role": "user", "content": prompt},
            ],
        }

        try:
            resp = client.post(url, headers=headers, json=body)
        except Exception as exc:
            raise _traduzir_erro_groq(None, exc) from exc

        if resp.status_code >= 400:
            raise _traduzir_erro_groq(resp.status_code, resp.text)

        try:
            payload = resp.json()
            conteudo = payload["choices"][0]["message"]["content"]
        except Exception as exc:
            raise VoiceAIError(
                "A IA (Groq) retornou uma resposta inesperada. Tente novamente.",
                codigo="resposta_invalida",
            ) from exc

        dados = _extrair_json_resposta(conteudo)
        if dados.get("inaudivel") is True:
            raise VoiceAIError(
                "Não consegui entender o áudio. Tente gravar novamente falando mais perto do microfone.",
                codigo="inaudivel",
            )
        if alias_map:
            dados = _decodificar_aliases_resposta(dados, alias_map)
        return dados

    def transcrever_e_extrair_audio(
        self,
        audio_bytes: bytes,
        mime_type: str,
        contexto: VoiceUserContext,
    ) -> dict[str, Any]:
        if not audio_bytes:
            raise VoiceAIError(
                "Áudio vazio ou inaudível. Tente gravar novamente.",
                codigo="audio_vazio",
            )
        if len(audio_bytes) > _MAX_AUDIO_ENTRADA_BYTES:
            raise VoiceAIError(
                "O áudio excede o tamanho máximo permitido (10 MB). Grave um comando mais curto.",
                codigo="audio_grande",
            )
        api_key = self._obter_api_key()
        transcricao = self._transcrever_audio(audio_bytes, mime_type, api_key)
        if len(transcricao) > _MAX_TEXTO_ENTRADA_CHARS:
            transcricao = transcricao[:_MAX_TEXTO_ENTRADA_CHARS]
        prompt, alias_map = _construir_prompt(contexto, modo_texto=transcricao)
        dados = self._chamar_llm_json(prompt, api_key, alias_map=alias_map)
        if not dados.get("transcricao"):
            dados["transcricao"] = transcricao
        return dados

    def extrair_texto(
        self,
        texto: str,
        contexto: VoiceUserContext,
    ) -> dict[str, Any]:
        texto_limpo = str(texto or "").strip()
        if not texto_limpo:
            raise VoiceAIError(
                "Digite ou fale um lançamento antes de enviar.",
                codigo="texto_vazio",
            )
        if len(texto_limpo) > _MAX_TEXTO_ENTRADA_CHARS:
            texto_limpo = texto_limpo[:_MAX_TEXTO_ENTRADA_CHARS]
        api_key = self._obter_api_key()
        prompt, alias_map = _construir_prompt(contexto, modo_texto=texto_limpo)
        dados = self._chamar_llm_json(prompt, api_key, alias_map=alias_map)
        if not dados.get("transcricao"):
            dados["transcricao"] = texto_limpo
        return dados
