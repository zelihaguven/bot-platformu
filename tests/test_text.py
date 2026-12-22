import pytest

from bot.text import guess_language


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Dikişte iğne kırılırsa ve parça bulunamazsa", "turkish"),
        ("Change the needle and record it in the log", "english"),
        ("KNT-4417 | 12 1/2", "english"),
    ],
)
def test_language_is_guessed_from_the_text(text: str, language: str) -> None:
    assert guess_language([text]) == language
