"""Model servisi yerine hazır HTTP cevapları kullanılır; dışarı istek gitmez."""

import json
from typing import Any

import httpx
import pytest

from bot.model import ModelBusy, ModelUnavailable, OpenRouter, OpenRouterClient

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


def test_a_photo_is_not_retried_while_someone_waits() -> None:
    sent: list[httpx.Request] = []

    assert _client([KEEPS_NOTHING, KEEPS_FOR_SAFETY], _reply("{}"), sent).read_photo("k", b"p", {})
    body = json.loads(sent[-1].content)
    assert body["provider"]["only"] == ["google-vertex"]
    assert body["messages"][1]["content"][0]["image_url"]["url"] == "data:image/jpeg;base64,cA=="

    with pytest.raises(ModelUnavailable):
        _in_turn([_busy(503), _reply("{}")]).read_photo("k", b"p", {})


def _busy(status: int, **headers: str) -> httpx.Response:
    named = {name.replace("_", "-"): value for name, value in headers.items()}
    return httpx.Response(status, headers=named, json={"error": {"code": status}})


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    slept: list[float] = []
    monkeypatch.setattr("bot.model.time.sleep", slept.append)
    return slept


def _in_turn(replies: list[httpx.Response | Exception]) -> OpenRouter:
    """Model isteklerine sırayla bu cevapları verir; fazladan istek testi düşürür."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/endpoints/zdr"):
            return httpx.Response(200, json={"data": [KEEPS_NOTHING]})
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    http = httpx.Client(transport=httpx.MockTransport(handle))
    return OpenRouter(OpenRouterClient(http, "anahtar"), "m")


@pytest.mark.parametrize(
    "failure",
    [
        _busy(429),
        _busy(503, retry_after="Wed, 21 Oct 2026 07:28:00 GMT"),
        _busy(402, retry_after="3"),
        httpx.ConnectError("kesildi"),
        httpx.Response(200, json={"error": {"code": 502, "message": "hata"}}),
        _reply("{", finish="error"),
    ],
)
def test_a_page_is_tried_again_after_a_passing_failure(
    waits: list[float], failure: httpx.Response | Exception
) -> None:
    assert _in_turn([failure, failure, _reply("{}")]).read_image("k", b"p", {}) == "{}"
    assert len(waits) == 2


def test_the_wait_the_service_asks_for_is_kept(waits: list[float]) -> None:
    _in_turn([_busy(429, retry_after="20"), _reply("{}")]).read_image("k", b"p", {})

    assert waits[0] >= 20


@pytest.mark.parametrize(
    "failure", [_busy(401), _busy(402), _busy(429, retry_after="3600"), httpx.ReadTimeout("geç")]
)
def test_a_lasting_failure_is_told_at_once(
    waits: list[float], failure: httpx.Response | Exception
) -> None:
    with pytest.raises(ModelUnavailable):
        _in_turn([failure]).read_image("k", b"p", {})

    assert waits == []


def test_a_service_that_stays_busy_is_given_up(waits: list[float]) -> None:
    with pytest.raises(ModelBusy):
        _in_turn([_busy(503)] * 4).read_image("k", b"p", {})


def test_a_waiting_person_gets_the_failure_without_a_second_try(waits: list[float]) -> None:
    with pytest.raises(ModelUnavailable):
        _in_turn([_busy(429)]).complete("kural", "soru", {})

    assert waits == []


def _streamed(*parts: dict[str, Any]) -> httpx.Response:
    lines = [f"data: {json.dumps(part)}" for part in parts]
    return httpx.Response(
        200, text="\n\n".join([": OPENROUTER PROCESSING", *lines, "data: [DONE]"])
    )


def _piece(text: str, finish: str | None = None) -> dict[str, Any]:
    return {"choices": [{"delta": {"content": text}, "finish_reason": finish}]}


def test_streamed_reply_comes_in_pieces_from_the_same_strict_providers() -> None:
    sent: list[httpx.Request] = []
    reply = _streamed(_piece('{"a'), _piece('": 1}'), _piece("", "stop"))

    assert list(_client([KEEPS_NOTHING], reply, sent).stream("kural", "soru", {})) == [
        '{"a',
        '": 1}',
    ]

    body = json.loads(sent[-1].content)
    assert body["stream"] is True
    assert body["provider"] == {"zdr": True, "data_collection": "deny", "only": ["google-vertex"]}


@pytest.mark.parametrize(
    "reply",
    [
        _streamed(_piece("{")),
        _streamed(_piece("{", "length")),
        _streamed(_piece("", "stop")),
        _streamed(_piece("{"), {"error": {"code": 502, "message": "hata"}}),
        httpx.Response(503),
    ],
)
def test_stream_that_breaks_is_an_error(reply: httpx.Response) -> None:
    with pytest.raises(ModelUnavailable):
        list(_client([KEEPS_NOTHING], reply, []).stream("kural", "soru", {}))
