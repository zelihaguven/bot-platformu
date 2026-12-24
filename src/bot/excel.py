"""Excel sayfasının başlığını bulur, satırları sütun adlarıyla yazar."""

from bot.document import SECTION_SEPARATOR, Element, ElementKind, SourceLocation
from bot.tables import NUMERIC_TEXT_RE, Grid, labeled_row

_HEADER_SEARCH_ROWS = 15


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
    labels, group = [], ""
    for above, label in zip(grid[header_index - 1], header, strict=True):
        group = above or group
        # Tika birleşik hücreyi yalnız ilk sütununda verir. Aynı ad iki grupta geçiyorsa ("Ön"
        # ve "Arka" altında S, M) sütun grubunun adını taşır, yoksa hangisi olduğu bilinmez.
        named = above or (group if header.count(label) > 1 else "")
        labels.append(f"{named} {label}".strip() if label else label)
    return labels


def _title_rows(grid: Grid, header_index: int) -> list[str]:
    last_title = header_index - 1 if _has_group_row(grid, header_index) else header_index
    return list(dict.fromkeys(cell for row in grid[:last_title] for cell in row if cell))


def sheet_elements(name: str, grid: Grid, *, numbered: bool) -> list[Element]:
    """`numbered` yanlışsa satır numarası yazılmaz: okuyucu boş satırları atlamış olabilir."""
    if not any(any(row) for row in grid):
        return []
    header_index = _find_header(grid)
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
