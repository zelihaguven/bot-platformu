"""Excel: sayfa, başlık ve satır yapısını koruyarak okur; sayılar gösterildiği biçimde yazılır."""

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from bot.document import SECTION_SEPARATOR, Element, ElementKind, SourceLocation
from bot.tables import NUMERIC_TEXT_RE, Grid, labeled_row

_HEADER_SEARCH_ROWS = 15
_DECIMAL = ","
_THOUSANDS = "."
"""Excel sayıyı açan bilgisayarın bölge ayarıyla gösterir; dosyada bölge yazmaz. Belgeler Türkçe
bölge ayarıyla açılıyor sayılır: ondalık virgül, binlik nokta."""
_GENERAL = "general"
_SEGMENT_RE = re.compile(
    r'"(?P<quoted>[^"]*)"|\\(?P<escaped>.)|\[\$(?P<currency>[^\]-]*)(?:-[0-9A-Fa-f]+)?\]'
    r'|(?P<skip>_.|\*.|\[[^\]]*\])|(?P<code>[^"\\_*\[]+)'
)
"""Köşeli parantezli para birimi ("[$₺-41F]", "[$TL-41F]") görünen yazıdır; öbür köşeli
parantezler (renk, koşul, dil) görünmez."""
_CURRENCY_WORD_RE = re.compile(r"(?<![A-Za-z])(?!AM|PM)[A-Z]{2,3}(?![A-Za-z])")
"""Tırnaksız para birimi kodu ("TL", "USD"): yazıdır, biçim kodu değil. "AM/PM" ve bilimsel
gösterimin "E"si biçim kodudur."""
_DIGITS_RE = re.compile(r"[0#?][0#?,.]*")
_UNSUPPORTED_CODE_RE = re.compile(r"[A-Za-z/@]")


@dataclass(frozen=True)
class _Pattern:
    prefix: str
    suffix: str
    decimals: int
    min_integer: int
    thousands: bool
    percent: bool


def _general(value: float) -> str:
    text = str(value) if isinstance(value, int) else format(value, ".15g")
    return text.replace(".", _DECIMAL)


def _code_and_visible(section: str) -> tuple[str, str] | None:
    """Biçim bölümünün kod kısmı ve görünen yazısı; desteklenmeyen kodda None.

    Tırnaklı ve kaçışlı karakterler yazıdır; renk, dil, hizalama boşluğu ve dolgu kodları
    görünmez. Kod kısmında yazı karakterleri boşlukla tutulur, konumlar iki tarafta aynıdır.
    """
    code, visible = "", ""
    for match in _SEGMENT_RE.finditer(section):
        if match.group("code"):
            text = match.group("code")
            masked = _CURRENCY_WORD_RE.sub(lambda word: " " * len(word.group()), text)
            if _UNSUPPORTED_CODE_RE.search(masked):
                return None
            code += masked
            visible += text
        elif match.group("skip") is None:
            literal = (
                match.group("quoted") or match.group("escaped") or match.group("currency") or ""
            )
            code += " " * len(literal)
            visible += literal
    return code, visible


def _pattern(number_format: str) -> _Pattern | None:
    """Biçimin ilk bölümü; tarih, kesir, bilimsel gösterim gibi desteklenmeyen biçimde None."""
    section = number_format.split(";")[0]
    if not section or section.lower() == _GENERAL:
        return None
    parts = _code_and_visible(section)
    match = _DIGITS_RE.search(parts[0]) if parts else None
    if parts is None or match is None or match.group().endswith(","):
        return None
    code, visible = parts
    integer, _, fraction = match.group().partition(".")
    return _Pattern(
        prefix=visible[: match.start()],
        suffix=visible[match.end() :],
        decimals=len(fraction),
        min_integer=integer.count("0"),
        thousands="," in integer,
        percent="%" in code,
    )


def display_number(value: float, number_format: str) -> str:
    """Sayının Excel'de gösterilen yazılışı.

    Eksi değer her zaman eksi işaretiyle yazılır: biçimin eksi bölümü (parantez, yalnız renk)
    kullanılmaz, işaret kaybolup değer değişmesin diye.
    """
    pattern = _pattern(number_format)
    if pattern is None:
        return _general(value)
    scaled = value * 100 if pattern.percent else value
    rounded = f"{abs(scaled):.{pattern.decimals}f}"
    integer, _, fraction = rounded.partition(".")
    if pattern.thousands:
        integer = f"{int(integer):,}".replace(",", _THOUSANDS)
    integer = integer.zfill(pattern.min_integer)
    sign = "-" if scaled < 0 and float(rounded) != 0 else ""
    number = f"{integer}{_DECIMAL}{fraction}" if fraction else integer
    return f"{sign}{pattern.prefix}{number}{pattern.suffix}".strip()


def _cell_text(cell: Any) -> str:
    value = cell.value
    if value is None:
        return ""
    if isinstance(value, datetime) and value.time() == time.min:
        value = value.date()
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, int | float) and not isinstance(value, bool):
        return display_number(value, str(cell.number_format))
    return str(value).strip()


def _read_grid(sheet: Worksheet) -> Grid:
    """Birleşik hücrelerin değerini kapladıkları bütün hücrelere yayar."""
    grid = [[_cell_text(cell) for cell in row] for row in sheet.iter_rows()]
    for merged in sheet.merged_cells.ranges:
        value = _cell_text(sheet.cell(merged.min_row, merged.min_col))
        for row in range(merged.min_row - 1, merged.max_row):
            for column in range(merged.min_col - 1, merged.max_col):
                grid[row][column] = value
    return grid


def _label_score(row: list[str]) -> int:
    return len({cell for cell in row if cell and not NUMERIC_TEXT_RE.match(cell)})


def _find_header(grid: Grid) -> int:
    scores = [_label_score(row) for row in grid[:_HEADER_SEARCH_ROWS]]
    return scores.index(max(scores))


def _has_group_row(grid: Grid, header_index: int) -> bool:
    """Başlığın üstündeki satır sütun gruplarını adlandırıyor mu ("Beden" altında S, M, L)?
    İlk sütundan başlayan tek yazı grup değil, tablonun adıdır."""
    if header_index == 0:
        return False
    above = grid[header_index - 1]
    is_title = bool(above[0]) and len({cell for cell in above if cell}) == 1
    return not is_title and 0 < _label_score(above) < _label_score(grid[header_index])


def _labels(grid: Grid, header_index: int) -> list[str]:
    header = grid[header_index]
    if not _has_group_row(grid, header_index):
        return header
    above = grid[header_index - 1]
    return [
        f"{group} {label}".strip() if label else label
        for group, label in zip(above, header, strict=True)
    ]


def _title_rows(grid: Grid, header_index: int) -> list[str]:
    last_title = header_index - 1 if _has_group_row(grid, header_index) else header_index
    # Birleşik hücre değerini yayar; yinelenen yazı bir kez alınır.
    return list(dict.fromkeys(cell for row in grid[:last_title] for cell in row if cell))


def sheet_elements(name: str, grid: Grid, *, numbered: bool = True) -> list[Element]:
    """`numbered` yanlışsa satır numarası yazılmaz: okuyucu boş satırları atlamış olabilir."""
    if not any(any(row) for row in grid):
        return []
    header_index = _find_header(grid)
    # Birleşik hücre değerini kapladığı sütunlara yayar (_read_grid): farklı değerler sayılır.
    single_column = max(len({cell for cell in row if cell}) for row in grid) <= 1
    if single_column or not any(any(row) for row in grid[header_index + 1 :]):
        # Altında satır olmayan başlık başlık değildir (ör. yalnız A1'de bir not); tek sütunlu
        # sayfa (not listesi) da başlıksızdır: ilk not ikincinin etiketi olmaz ("Not 1: Not 2").
        # Satırlar etiketsiz yazılır, hücre metni kaybolmaz.
        header_index = -1
    labels = _labels(grid, header_index) if header_index >= 0 else []
    titles = _title_rows(grid, header_index) if header_index >= 0 else []
    section = SECTION_SEPARATOR.join([name, *titles])
    # Her sayfa en üst düzey başlıktır: önceki sayfanın adı bu sayfanın bölüm yoluna girmez.
    heading = Element(ElementKind.HEADING, section, SourceLocation(sheet=name), level=1)
    elements = [heading]
    for offset, row in enumerate(grid[header_index + 1 :], start=header_index + 2):
        # Tek sütunlu sayfada hücre olduğu gibi yazılır (boş sütun "(boş)" işareti almaz).
        text = (
            next((cell for cell in row if cell), "") if single_column else labeled_row(labels, row)
        )
        if text:
            location = SourceLocation(sheet=name, row=offset if numbered else None)
            elements.append(Element(ElementKind.TABLE_ROW, text, location))
    return elements


def _formulas_without_value(path: Path, values: Any) -> list[str]:
    """Kayıtlı sonucu olmayan formül hücreleri: değer okunamaz, uyarı olarak bildirilir."""
    formulas = load_workbook(path, data_only=False)
    try:
        return [
            f"{sheet.title} sayfası {cell.coordinate}: formülün kayıtlı değeri yok, okunamadı."
            for sheet in formulas.worksheets
            for row in sheet.iter_rows()
            for cell in row
            if cell.data_type == "f" and values[sheet.title][cell.coordinate].value is None
        ]
    finally:
        formulas.close()


def parse_workbook(path: Path) -> tuple[list[Element], list[str]]:
    """Öğeler ve uyarılar; uyarı, okunamayan hücrenin yerini söyler."""
    workbook = load_workbook(path, data_only=True)
    try:
        elements = [
            element
            for sheet in workbook.worksheets
            for element in sheet_elements(sheet.title, _read_grid(sheet))
        ]
        images = [
            f"{sheet.title} sayfası: {len(found)} resim okunamadı."
            for sheet in workbook.worksheets
            if (found := getattr(sheet, "_images", []))
        ]
        return elements, _formulas_without_value(path, workbook) + images
    finally:
        workbook.close()
