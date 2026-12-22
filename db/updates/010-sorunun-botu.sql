-- Uygulandıysa: to_regprocedure('find_bots(bigint, vector, text)') IS NOT NULL
-- Ana ekranda bot seçmeden sorulan soru, belgesi en uygun bota gider.
-- Bir kişinin bu botta arayabildiği belgeler. İki arama da yalnız buradan geçer. Bot verilmezse
-- (NULL) kişinin kullanabildiği bütün botların belgeleri: ana ekrandaki sorunun botu böyle bulunur.
CREATE OR REPLACE FUNCTION searchable_documents(p_user_id bigint, p_bot_id bigint) RETURNS SETOF bigint
LANGUAGE sql STABLE ROWS 20 AS $$
    SELECT bd.document_id
    FROM bot_documents bd
    WHERE (bd.bot_id = p_bot_id
           OR (p_bot_id IS NULL AND bd.bot_id IN (SELECT usable_bots(p_user_id))))
      AND bd.document_id IN (SELECT visible_documents(p_user_id))
$$;

-- İki aramanın birleşimi (RRF): parça her listede ne kadar üstteyse o kadar puan alır.
-- 30 aday ve 2 sabiti eski projeden geldi. Kelime aramasına sorunun
-- sözlükteki karşılıkları da girer; anlam araması zaten iki dili de anlar.
CREATE FUNCTION fused_search(p_user_id bigint, p_bot_id bigint, p_query vector(1024), p_words text)
RETURNS TABLE (chunk_id bigint, score numeric, meaning bigint)
LANGUAGE sql STABLE AS $$
    SELECT chunk_id, sum(1.0 / (1 + rank)), min(meaning)
    FROM (
        SELECT chunk_id, rank, rank AS meaning
        FROM search_meaning(p_user_id, p_bot_id, p_query, 30)
        UNION ALL
        SELECT chunk_id, rank, NULL
        FROM search_words(p_user_id, p_bot_id, add_glossary(p_bot_id, p_words), 30)
    ) lists
    GROUP BY chunk_id
$$;

CREATE OR REPLACE FUNCTION search_chunks(p_user_id bigint, p_bot_id bigint, p_query vector(1024),
                              p_words text, p_limit int DEFAULT 10)
RETURNS TABLE (chunk_id bigint, document_id bigint, title text, page int, section text,
               sheet_row int, content text, numbers_unconfirmed boolean)
LANGUAGE sql STABLE AS $$
    SELECT c.id, d.id, d.title, c.page, c.section, c.sheet_row, c.content, c.numbers_unconfirmed
    FROM fused_search(p_user_id, p_bot_id, p_query, p_words) f
    JOIN chunks c ON c.id = f.chunk_id
    JOIN documents d ON d.id = c.document_id
    ORDER BY f.score DESC, f.meaning NULLS LAST, c.id
    LIMIT p_limit
$$;

-- Soruya en yakın parçası olan botlar, en uygunu önce. Kullanılamayan bot ve görülemeyen belge
-- hesaba katılmaz; belgesi olmayan bot hiç çıkmaz.
CREATE FUNCTION find_bots(p_user_id bigint, p_query vector(1024), p_words text)
RETURNS TABLE (bot_id bigint, score numeric)
LANGUAGE sql STABLE AS $$
    SELECT bd.bot_id, max(f.score)
    FROM fused_search(p_user_id, NULL, p_query, p_words) f
    JOIN chunks c ON c.id = f.chunk_id
    JOIN bot_documents bd ON bd.document_id = c.document_id
    WHERE bd.bot_id IN (SELECT usable_bots(p_user_id))
    GROUP BY bd.bot_id
    ORDER BY 2 DESC, 1
$$;
