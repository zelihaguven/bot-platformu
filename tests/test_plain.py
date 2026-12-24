"""Metin ve Markdown dosyası okuma."""

from pathlib import Path

import pytest

from bot.document import ElementKind
from bot.plain import parse_plain

MARKDOWN = """\
# Bakım
Her gün **temizle**.

## 2. Hat #
| Makine | Yağ | Süre |
|---|:---:|---|
| A \\| B | ince | 8 saat |
| C |  | 4 saat |

```
# yorum
| kod |
```
![şema](sema.png)
"""


def _read(tmp_path: Path, content: bytes) -> tuple[list[tuple[str, str]], list[str]]:
    path = tmp_path / "not.md"
    path.write_bytes(content)
    elements, warnings = parse_plain(path)
    return [(element.kind, element.text) for element in elements], warnings


def test_markdown_keeps_headings_table_rows_and_code(tmp_path: Path) -> None:
    elements, warnings = _read(tmp_path, MARKDOWN.encode())

    assert elements == [
        (ElementKind.HEADING, "Bakım"),
        (ElementKind.TEXT, "Her gün **temizle**."),
        (ElementKind.HEADING, "2. Hat"),
        (ElementKind.TEXT, "2. Hat"),
        (ElementKind.TABLE_ROW, "Makine: A | B | Yağ: ince | Süre: 8 saat"),
        (ElementKind.TABLE_ROW, "Makine: C | Süre: 4 saat"),
        (ElementKind.TEXT, "# yorum"),
        (ElementKind.TEXT, "| kod |"),
        (ElementKind.TEXT, "![şema](sema.png)"),
    ]
    assert warnings == ["1 resim okunamadı."]


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1254", "utf-16"])
def test_turkish_letters_survive_every_notepad(tmp_path: Path, encoding: str) -> None:
    elements, _ = _read(tmp_path, "İğne değişimi şöyle yapılır".encode(encoding))
    assert elements == [(ElementKind.TEXT, "İğne değişimi şöyle yapılır")]


def test_a_program_renamed_as_text_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="metin dosyası değil"):
        _read(tmp_path, b"MZ\x90\0\x03\0")
