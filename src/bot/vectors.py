"""Vektörü olmayan parçaları tamamlar: arama modeli değişince ya da belge anahtarsız yüklenince.
Belge yeniden okunmaz, saklanan parçalar kullanılır.

    python -m bot.vectors"""

import os

import psycopg

from bot.chunking import document_identity
from bot.document import text_to_search
from bot.embedding import Embed, embedder
from bot.model import ModelUnavailable


def fill_vectors(db: psycopg.Connection, embed: Embed) -> int:
    """Tamamlanan belge sayısı. Her belge ayrı yazılır: yarıda kalırsa kaldığı yerden sürer."""
    waiting = db.execute(
        "SELECT id, title FROM documents d WHERE EXISTS "
        "(SELECT FROM chunks WHERE document_id = d.id AND embedding IS NULL) ORDER BY id"
    ).fetchall()
    for document_id, title in waiting:
        rows = db.execute(
            "SELECT id, page, section, content FROM chunks WHERE document_id = %s ORDER BY id",
            (document_id,),
        ).fetchall()
        # Parçanın tablo satırı olduğu saklanmıyor; hücre ayracından anlaşılır.
        identity = document_identity((page, text, " | " in text) for _, page, _, text in rows)
        texts = [text_to_search(title, section, identity, text) for _, _, section, text in rows]
        vectors = embed(texts, "search_document")
        with db.transaction(), db.cursor() as cursor:
            for (chunk_id, *_), vector in zip(rows, vectors, strict=True):
                cursor.execute(
                    "UPDATE chunks SET embedding = %s WHERE id = %s",
                    (vector and str(vector), chunk_id),
                )
    return len(waiting)


def main() -> None:
    if "OPENROUTER_API_KEY" not in os.environ:
        raise SystemExit("OPENROUTER_API_KEY yok; belgeler yalnız kelimeyle aranır.")
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as db:
        try:
            print(f"{fill_vectors(db, embedder())} belgenin arama vektörleri tamamlandı.")
        except ModelUnavailable as error:
            raise SystemExit(f"Yarıda kaldı, yeniden çalıştırınca sürer. {error}") from error


if __name__ == "__main__":
    main()
