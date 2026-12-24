-- Uygulandıysa: (SELECT NOT attnotnull FROM pg_attribute WHERE attrelid = 'chunks'::regclass AND attname = 'embedding')
-- Arama modeli değişti: eski vektörler yenileriyle karşılaştırılamaz. Boşaltılanları ekran açılınca
-- ya da `python -m bot.vectors` doldurur; o ana kadar belgeler yalnız kelimeyle aranır.
ALTER TABLE chunks ALTER COLUMN embedding DROP NOT NULL;
UPDATE chunks SET embedding = NULL;
-- Resim sayfasında satırın yeri artık aranmıyor.
ALTER TABLE chunks DROP COLUMN area;

CREATE OR REPLACE FUNCTION search_meaning(p_user_id bigint, p_bot_id bigint,
                                          p_query vector(1024), p_limit int)
RETURNS TABLE (chunk_id bigint, rank bigint)
LANGUAGE sql STABLE AS $$
    SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> p_query, c.id)
    FROM chunks c
    WHERE c.document_id IN (SELECT searchable_documents(p_user_id, p_bot_id))
      AND c.embedding <=> p_query IS NOT NULL
    ORDER BY 2
    LIMIT p_limit
$$;
