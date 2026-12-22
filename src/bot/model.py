"""Cevabı yazan dil modeli. OpenRouter üzerinden, yalnız veri saklamayan sağlayıcılarla."""

from collections.abc import Mapping
from typing import Any, Protocol

import httpx

_BASE_URL = "https://openrouter.ai/api/v1"
_TIMEOUT_SECONDS = 60.0
_MAX_TOKENS = 4000
"""Düşünme payı da buna dahildir; dar tutulursa cevap yarım kalır."""


class ModelUnavailable(RuntimeError):
    """Modelden kullanılabilir cevap alınamadı."""


class Model(Protocol):
    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        """Şemaya uyan JSON metni döndürür."""
        ...


class OpenRouter:
    def __init__(self, http: httpx.Client, api_key: str, model: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._model = model
        self._providers: list[str] = []

    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        # İstekteki "zdr" hesap ayarına göre güvenlik için saklayanlara da izin verebiliyor;
        # bu yüzden izinli sağlayıcılar listeden seçilip tek tek yazılır.
        self._providers = self._providers or self._strict_providers()
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": _MAX_TOKENS,
            "reasoning": {"effort": "low"},
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
            "provider": {"zdr": True, "data_collection": "deny", "only": self._providers},
        }
        choice = self._send("POST", "/chat/completions", body).get("choices", [{}])[0]
        content = choice.get("message", {}).get("content")
        if choice.get("finish_reason") != "stop" or not content:
            raise ModelUnavailable(f"Cevap yarım kaldı: {choice.get('finish_reason')}")
        return str(content)

    def _strict_providers(self) -> list[str]:
        endpoints = self._send("GET", "/endpoints/zdr").get("data", [])
        mine = [endpoint for endpoint in endpoints if endpoint.get("model_id") == self._model]
        retaining = {_provider(e) for e in mine if e.get("safety_retention") is not False}
        providers = sorted({_provider(e) for e in mine} - retaining)
        if not providers:
            raise ModelUnavailable(f"{self._model} için veri saklamayan sağlayıcı yok")
        return providers

    def _send(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        try:
            response = self._http.request(
                method,
                _BASE_URL + path,
                json=body,
                headers=self._headers,
                timeout=_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            result: dict[str, Any] = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ModelUnavailable(f"Model servisine ulaşılamadı: {error}") from error
        if "error" in result:
            raise ModelUnavailable(f"Model servisi hata verdi: {result['error']}")
        return result


def _provider(endpoint: Mapping[str, Any]) -> str:
    return str(endpoint.get("tag", "")).split("/")[0]
