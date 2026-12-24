"""İndirme ağ olmadan, küçük bir arşivle denenir."""

import hashlib
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import httpx
import pytest

from bot import tika_install


def test_half_finished_install_is_done_again_and_a_finished_one_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    packed = BytesIO()
    with ZipFile(packed, "w") as archive:
        archive.writestr("bin/tika.jar", "bütün")
    asked: list[str] = []

    def get(url: str, **options: object) -> httpx.Response:
        asked.append(url)
        return httpx.Response(200, content=packed.getvalue(), request=httpx.Request("GET", url))

    monkeypatch.setattr("httpx.get", get)
    monkeypatch.setattr(tika_install, "_FOLDER", tmp_path)
    (tmp_path / "tika/bin").mkdir(parents=True)
    (tmp_path / "tika/bin/tika.jar").write_text("yarım")
    digest = hashlib.sha256(packed.getvalue()).hexdigest()

    with pytest.raises(ValueError, match="beklenen dosya değil"):
        tika_install._unpacked("tika", "https://x/a.zip", "sha256", "0")
    for _ in range(2):
        folder = tika_install._unpacked("tika", "https://x/a.zip", "sha256", digest)
        assert (folder / "bin/tika.jar").read_text(encoding="utf-8") == "bütün"

    assert len(asked) == 2
