"""Model servisi yerine hazır HTTP cevapları kullanılır; dışarı istek gitmez."""

import json
from typing import Any

import httpx
import pytest

from bot.model import ModelUnavailable, OpenRouter, OpenRouterClient

KEEPS_NOTHING = {"model_id": "m", "tag": "google-vertex/global", "safety_retention": False}
KEEPS_FOR_SAFETY = {"model_id": "m", "tag": "other", "safety_retention": True}


def _client(
    endpoints: list[dict[str, Any]], reply: httpx.Response, sent: list[httpx.Request]
) -> OpenRouter:
    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        if request.url.path.endswith("/endpoints/zdr"):
            return httpx.Response(200, json={"data": endpoints})
        return reply

    http = httpx.Client(transport=httpx.MockTransport(handle))
    return OpenRouter(OpenRouterClient(http, "anahtar"), "m")


def _reply(content: str, finish: str = "stop") -> httpx.Response:
    choice = {"message": {"content": content}, "finish_reason": finish}
    return httpx.Response(200, json={"choices": [choice]})


def test_only_providers_that_keep_nothing_are_used() -> None:
    sent: list[httpx.Request] = []
    model = _client([KEEPS_NOTHING, KEEPS_FOR_SAFETY], _reply("{}"), sent)

    assert model.complete("kural", "soru", {}) == "{}"

    provider = json.loads(sent[-1].content)["provider"]
    assert provider == {"zdr": True, "data_collection": "deny", "only": ["google-vertex"]}


@pytest.mark.parametrize("endpoints", [[], [KEEPS_FOR_SAFETY]])
def test_nothing_is_sent_when_every_provider_keeps_data(endpoints: list[dict[str, Any]]) -> None:
    sent: list[httpx.Request] = []

    with pytest.raises(ModelUnavailable, match="saklamayan"):
        _client(endpoints, _reply("{}"), sent).complete("kural", "soru", {})

    assert [request.method for request in sent] == ["GET"]


@pytest.mark.parametrize(
    "reply",
    [
        _reply("{", finish="length"),
        _reply(""),
        httpx.Response(401, json={"error": {"message": "expired"}}),
        httpx.Response(200, json={"error": {"message": "hata"}}),
        httpx.Response(200, text="html"),
    ],
)
def test_unusable_replies_are_errors(reply: httpx.Response) -> None:
    with pytest.raises(ModelUnavailable):
        _client([KEEPS_NOTHING], reply, []).complete("kural", "soru", {})


def test_a_page_image_goes_only_to_providers_that_keep_nothing() -> None:
    sent: list[httpx.Request] = []

    assert _client([KEEPS_NOTHING, KEEPS_FOR_SAFETY], _reply("{}"), sent).read_image("k", b"p", {})

    body = json.loads(sent[-1].content)
    assert body["provider"]["only"] == ["google-vertex"]
    assert body["messages"][1]["content"] == [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,cA=="}}
    ]
