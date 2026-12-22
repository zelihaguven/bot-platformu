"""Fotoğraftaki yazıyı okur. Fotoğraf yalnız bellekte tutulur, diske yazılmaz."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

from bot.model import ReplyIncomplete

_PROMPT = Path(__file__).parent / "prompts" / "photo.md"


class PhotoModel(Protocol):
    def read_photo(self, system: str, jpeg: bytes, schema: Mapping[str, Any]) -> str:
        """Şemaya uyan JSON metni döndürür. Soran kişi beklediği için yeniden denenmez."""
        ...


class _PhotoReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str


def photo_text(model: PhotoModel, jpeg: bytes) -> str:
    """Okunur yazı yoksa boş döner."""
    prompt = _PROMPT.read_text(encoding="utf-8")
    reply = model.read_photo(prompt, jpeg, _PhotoReply.model_json_schema())
    try:
        return _PhotoReply.model_validate_json(reply).text.strip()
    except ValidationError as error:
        raise ReplyIncomplete("Fotoğraf cevabı beklenen biçimde değil") from error
