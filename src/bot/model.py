"""Cevabı yazan ve sayfa resmini okuyan model.

OpenRouter üzerinden, yalnız veri saklamayan sağlayıcılarla."""

import base64
import json
import random
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any, Protocol

import httpx

_BASE_URL = "https://openrouter.ai/api/v1"
_ANSWER_LIMITS = (4_000, 60.0)
_PAGE_LIMITS = (32_000, 600.0)
"""En çok token ve saniye. Düşünme payı da token'a dahildir; dar tutulursa cevap yarım kalır."""
_BUSY_CODES = {408, 429, 500, 502, 503, 504}
_WAITS = (2.0, 8.0, 30.0)
_LONGEST_WAIT = 60.0
"""Saniye. Servis bundan uzun beklememizi isterse beklenmez, hata verilir."""


class ModelUnavailable(RuntimeError):
    """Modelden kullanılabilir cevap alınamadı."""


class ReplyIncomplete(ModelUnavailable):
    """Model cevap verdi ama cevap yarım ya da boş."""


class ModelBusy(ModelUnavailable):
    """Geçici hata: aynı istek biraz sonra tutabilir."""

    def __init__(self, message: str, retry_after: float = 0.0) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class NoInternet(ModelBusy):
    """Servisin adresine hiç bağlanılamadı."""


class ImageModel(Protocol):
    def read_image(self, system: str, png: bytes, schema: Mapping[str, Any]) -> str:
        """Resme bakar, şemaya uyan JSON metni döndürür."""
        ...


class Model(Protocol):
    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        """Şemaya uyan JSON metni döndürür."""
        ...

    def stream(self, system: str, user: str, schema: Mapping[str, Any]) -> Iterator[str]:
        """Aynı metni yazıldıkça, parça parça verir. Akıtamayan model tek parça verir."""
        yield self.complete(system, user, schema)


class OpenRouterClient:
    """İsteği yalnız veri saklamayan sağlayıcılara yollar; metin, resim ve ses aynı yoldan gider."""

    def __init__(self, http: httpx.Client, api_key: str) -> None:
        self._http = http
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._providers: dict[str, list[str]] = {}
        self._choosing = threading.Lock()

    def post(
        self, path: str, model: str, seconds: float, body: Mapping[str, Any]
    ) -> httpx.Response:
        return self._send("POST", path, seconds, self._request(model, body))

    def _request(self, model: str, body: Mapping[str, Any]) -> dict[str, Any]:
        # İstekteki "zdr" hesap ayarına göre güvenlik için saklayanlara da izin verebiliyor;
        # bu yüzden izinli sağlayıcılar listeden seçilip tek tek yazılır.
        with self._choosing:
            if model not in self._providers:
                self._providers[model] = self._strict_providers(model)
        provider = {"zdr": True, "data_collection": "deny", "only": self._providers[model]}
        return {"model": model, **body, "provider": provider}

    def _strict_providers(self, model: str) -> list[str]:
        endpoints = read_json(self._send("GET", "/endpoints/zdr", 60.0)).get("data", [])
        mine = [endpoint for endpoint in endpoints if endpoint.get("model_id") == model]
        retaining = {_provider(e) for e in mine if e.get("safety_retention") is not False}
        providers = sorted({_provider(e) for e in mine} - retaining)
        if not providers:
            raise ModelUnavailable(f"{model} için veri saklamayan sağlayıcı yok")
        return providers

    def stream(
        self, path: str, model: str, seconds: float, body: Mapping[str, Any]
    ) -> Iterator[dict[str, Any]]:
        """Cevabın geldikçe okunan parçaları. Okuyan bırakırsa bağlantı kapanır, model de durur."""
        request = {**self._request(model, body), "stream": True}
        with (
            _our_errors(),
            self._http.stream(
                "POST", _BASE_URL + path, json=request, headers=self._headers, timeout=seconds
            ) as response,
        ):
            response.raise_for_status()
            for line in response.iter_lines():
                data = line.removeprefix("data: ")
                if data != line and data != "[DONE]":
                    yield _checked(json.loads(data))

    def _send(self, method: str, path: str, seconds: float, body: Any = None) -> httpx.Response:
        with _our_errors():
            response = self._http.request(
                method, _BASE_URL + path, json=body, headers=self._headers, timeout=seconds
            )
            response.raise_for_status()
        return response


@contextmanager
def _our_errors() -> Iterator[None]:
    try:
        yield
    except httpx.HTTPStatusError as error:
        message = f"Model servisi hata verdi: {error}"
        # 402, aynı anda çok istek gidince de gelir; o zaman ne kadar bekleneceği yazar.
        retry_after = _seconds(error.response.headers.get("retry-after"))
        if error.response.status_code in _BUSY_CODES or retry_after:
            raise ModelBusy(message, retry_after) from error
        raise ModelUnavailable(message) from error
    except httpx.ReadTimeout as error:
        # Sürenin tamamı zaten beklendi; yeniden denemek yüklemeyi dakikalarca uzatır.
        raise ModelUnavailable("Model servisi süresinde cevap vermedi") from error
    except httpx.ConnectError as error:
        raise NoInternet("İnternet bağlantısı yok") from error
    except httpx.HTTPError as error:
        raise ModelBusy(f"Model servisine ulaşılamadı: {error}") from error


def retried[T](ask: Callable[[], T]) -> T:
    """Yalnız belge yüklerken: soran kişi beklemesin, yükleme tek hatayla düşmesin."""
    for wait in _WAITS:
        try:
            return ask()
        except ModelBusy as busy:
            if busy.retry_after > _LONGEST_WAIT:
                raise
            # Birlikte geri çevrilen istekler yeniden aynı anda gitmesin.
            time.sleep(max(wait, busy.retry_after) * random.uniform(1, 1.5))
    return ask()


def read_json(response: httpx.Response) -> dict[str, Any]:
    try:
        result: dict[str, Any] = response.json()
    except ValueError as error:
        raise ModelUnavailable("Model servisi JSON döndürmedi") from error
    return _checked(result)


def _checked(result: dict[str, Any]) -> dict[str, Any]:
    if "error" in result:
        failure = result["error"]
        busy = isinstance(failure, dict) and failure.get("code") in _BUSY_CODES
        raise (ModelBusy if busy else ModelUnavailable)(f"Model servisi hata verdi: {failure}")
    return result


class OpenRouter(Model):
    def __init__(self, client: OpenRouterClient, model: str) -> None:
        self._client = client
        self._model = model

    def complete(self, system: str, user: str, schema: Mapping[str, Any]) -> str:
        return self._reply(system, user, schema, *_ANSWER_LIMITS)

    def stream(self, system: str, user: str, schema: Mapping[str, Any]) -> Iterator[str]:
        tokens, seconds = _ANSWER_LIMITS
        body = _body(system, user, schema, tokens)
        finish, empty = None, True
        for part in self._client.stream("/chat/completions", self._model, seconds, body):
            choice = (part.get("choices") or [{}])[0]
            finish = choice.get("finish_reason") or finish
            if text := choice.get("delta", {}).get("content"):
                empty = False
                yield text
        _check_finish(finish, empty)

    def read_image(self, system: str, png: bytes) -> str:
        """Şemasız: sayfanın yazısını olduğu gibi döndürür."""
        content = _picture("png", png)
        return retried(lambda: self._reply(system, content, None, *_PAGE_LIMITS))

    def read_photo(self, system: str, jpeg: bytes, schema: Mapping[str, Any]) -> str:
        return self._reply(system, _picture("jpeg", jpeg), schema, *_ANSWER_LIMITS)

    def _reply(
        self,
        system: str,
        user: Any,
        schema: Mapping[str, Any] | None,
        max_tokens: int,
        seconds: float,
    ) -> str:
        body = _body(system, user, schema, max_tokens)
        reply = read_json(self._client.post("/chat/completions", self._model, seconds, body))
        choice = reply.get("choices", [{}])[0]
        content = choice.get("message", {}).get("content")
        _check_finish(choice.get("finish_reason"), not content)
        return str(content)


def _body(
    system: str, user: Any, schema: Mapping[str, Any] | None, max_tokens: int
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "max_tokens": max_tokens,
        "reasoning": {"effort": "low"},
    }
    if schema:
        shape = {"name": "answer", "strict": True, "schema": schema}
        body["response_format"] = {"type": "json_schema", "json_schema": shape}
    return body


def _check_finish(finish: str | None, empty: bool) -> None:
    if finish == "error":
        raise ModelBusy("Model servisi cevabın ortasında hata verdi")
    if finish != "stop" or empty:
        raise ReplyIncomplete(f"Cevap yarım kaldı: {finish}")


def _picture(kind: str, image: bytes) -> list[dict[str, Any]]:
    url = f"data:image/{kind};base64," + base64.b64encode(image).decode()
    return [{"type": "image_url", "image_url": {"url": url}}]


def _seconds(retry_after: str | None) -> float:
    try:
        return max(float(retry_after or 0), 0.0)
    except ValueError:  # Tarih de yazılabilir; o zaman kendi süremiz beklenir.
        return 0.0


def _provider(endpoint: Mapping[str, Any]) -> str:
    return str(endpoint.get("tag", "")).split("/")[0]
