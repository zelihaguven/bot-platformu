"""Cevabı yazan ve sayfa resmini okuyan model.

OpenRouter üzerinden, yalnız veri saklamayan sağlayıcılarla."""

import base64
from collections.abc import Mapping
from typing import Any, Protocol

import httpx

_BASE_URL = "https://openrouter.ai/api/v1"
_ANSWER_LIMITS = (4_000, 60.0)
_PAGE_LIMITS = (32_000, 600.0)
"""En çok token ve saniye. Düşünme payı da token'a dahildir; dar tutulursa cevap yarım kalır."""


class ModelUnavailable(RuntimeError):
    """Modelden kullanılabilir cevap alınamadı."""


class ReplyIncomplete(ModelUnavailable):
    """Model cevap verdi ama cevap yarım ya da boş."""


class ImageModel(Protocol):
    def read_image(self, system: str, png: bytes, schema: Mapping[str, Any]) -> str:
        """Resme bakar, şemaya uyan JSON metni döndürür."""
        ...


class Model(Protocol):
    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        """Şemaya uyan JSON metni döndürür."""
        ...


class OpenRouterClient:
    """İsteği yalnız veri saklamayan sağlayıcılara yollar; metin, resim ve ses aynı yoldan gider."""

    def __init__(self, http: httpx.Client, api_key: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._providers: dict[str, list[str]] = {}

    def post(
        self, path: str, model: str, seconds: float, body: Mapping[str, Any]
    ) -> httpx.Response:
        # İstekteki "zdr" hesap ayarına göre güvenlik için saklayanlara da izin verebiliyor;
        # bu yüzden izinli sağlayıcılar listeden seçilip tek tek yazılır.
        if model not in self._providers:
            self._providers[model] = self._strict_providers(model)
        provider = {"zdr": True, "data_collection": "deny", "only": self._providers[model]}
        return self._send("POST", path, seconds, {"model": model, **body, "provider": provider})

    def _strict_providers(self, model: str) -> list[str]:
        endpoints = read_json(self._send("GET", "/endpoints/zdr", 60.0)).get("data", [])
        mine = [endpoint for endpoint in endpoints if endpoint.get("model_id") == model]
        retaining = {_provider(e) for e in mine if e.get("safety_retention") is not False}
        providers = sorted({_provider(e) for e in mine} - retaining)
        if not providers:
            raise ModelUnavailable(f"{model} için veri saklamayan sağlayıcı yok")
        return providers

    def _send(self, method: str, path: str, seconds: float, body: Any = None) -> httpx.Response:
        try:
            response = self._http.request(
                method, _BASE_URL + path, json=body, headers=self._headers, timeout=seconds
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            raise ModelUnavailable(f"Model servisine ulaşılamadı: {error}") from error
        return response


def read_json(response: httpx.Response) -> dict[str, Any]:
    try:
        result: dict[str, Any] = response.json()
    except ValueError as error:
        raise ModelUnavailable("Model servisi JSON döndürmedi") from error
    if "error" in result:
        raise ModelUnavailable(f"Model servisi hata verdi: {result['error']}")
    return result


class OpenRouter:
    def __init__(self, client: OpenRouterClient, model: str) -> None:
        self._client = client
        self._model = model

    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        return self._reply(system, user, schema, *_ANSWER_LIMITS)

    def read_image(self, system: str, png: bytes, schema: Mapping[str, Any]) -> str:
        url = "data:image/png;base64," + base64.b64encode(png).decode()
        content = [{"type": "image_url", "image_url": {"url": url}}]
        return self._reply(system, content, schema, *_PAGE_LIMITS)

    def _reply(
        self, system: str, user: Any, schema: Mapping[str, Any], max_tokens: int, seconds: float
    ) -> str:
        body = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": max_tokens,
            "reasoning": {"effort": "low"},
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
        }
        reply = read_json(self._client.post("/chat/completions", self._model, seconds, body))
        choice = reply.get("choices", [{}])[0]
        content = choice.get("message", {}).get("content")
        if choice.get("finish_reason") != "stop" or not content:
            raise ReplyIncomplete(f"Cevap yarım kaldı: {choice.get('finish_reason')}")
        return str(content)


def _provider(endpoint: Mapping[str, Any]) -> str:
    return str(endpoint.get("tag", "")).split("/")[0]
