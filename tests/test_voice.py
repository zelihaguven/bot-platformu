"""Ses servisi yerine hazır HTTP cevapları kullanılır; dışarı istek gitmez."""

import json

import httpx
import pytest

from bot.model import ModelUnavailable, OpenRouterClient
from bot.voice import OpenRouterVoice


def _voice(
    reply: httpx.Response, sent: list[httpx.Request], *, keeps: bool = False
) -> OpenRouterVoice:
    models = ("elevenlabs/scribe-v2", "elevenlabs/eleven-flash-v2.5")
    listed = [{"model_id": m, "tag": "elevenlabs", "safety_retention": keeps} for m in models]

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/endpoints/zdr"):
            return httpx.Response(200, json={"data": listed})
        sent.append(request)
        return reply

    http = httpx.Client(transport=httpx.MockTransport(handle))
    return OpenRouterVoice(OpenRouterClient(http, "anahtar"))


def test_recording_goes_only_to_providers_that_keep_nothing() -> None:
    sent: list[httpx.Request] = []

    assert _voice(httpx.Response(200, json={"text": " Bel kaç? "}), sent).transcribe(
        b"ses", "webm", "en"
    ) == ("Bel kaç?")

    body = json.loads(sent[0].content)
    assert body["language"] == "en"
    assert body["input_audio"] == {"data": "c2Vz", "format": "webm"}
    assert body["provider"] == {"zdr": True, "data_collection": "deny", "only": ["elevenlabs"]}


def test_nothing_is_sent_when_the_provider_keeps_data() -> None:
    sent: list[httpx.Request] = []
    voice = _voice(httpx.Response(200), sent, keeps=True)

    with pytest.raises(ModelUnavailable):
        voice.transcribe(b"ses", "webm", "tr")
    with pytest.raises(ModelUnavailable):
        voice.speak("Merhaba")
    assert sent == []


def test_only_sound_is_accepted_as_speech() -> None:
    sound = httpx.Response(200, content=b"mp3", headers={"content-type": "audio/mpeg"})
    assert _voice(sound, []).speak("Merhaba") == b"mp3"
    with pytest.raises(ModelUnavailable):
        _voice(httpx.Response(200, json={"error": "hata"}), []).speak("Merhaba")
