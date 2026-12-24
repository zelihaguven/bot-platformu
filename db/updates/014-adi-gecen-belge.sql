-- Uygulandıysa: to_regprocedure('search_chunks(bigint, bigint, vector, text, integer, bigint[])') IS NOT NULL
-- Soruda numarası geçen belge ayrıca aranır; satırları benzer föylerin arkasında kalmasın.
DROP FUNCTION search_chunks(bigint, bigint, vector, text, int);
DROP FUNCTION fused_search(bigint, bigint, vector, text);
DROP FUNCTION search_words(bigint, bigint, text, int);
DROP FUNCTION search_meaning(bigint, bigint, vector, int);
DROP FUNCTION searchable_documents(bigint, bigint);

-- Bir kişinin bu botta arayabildiği belgeler. İki arama da yalnız buradan geçer. Bot verilmezse
-- (NULL) kişinin kullanabildiği bütün botların belgeleri: ana ekrandaki sorunun botu böyle bulunur.
-- `p_named` verilirse yalnız onlar: sorunun numarasıyla andığı belgeler ayrıca aranır.
CREATE FUNCTION searchable_documents(p_user_id bigint, p_bot_id bigint,
                                     p_named bigint[] DEFAULT NULL) RETURNS SETOF bigint
LANGUAGE sql STABLE ROWS 20 AS $$
    SELECT bd.document_id
    FROM bot_documents bd
    WHERE (bd.bot_id = p_bot_id
           OR (p_bot_id IS NULL AND bd.bot_id IN (SELECT usable_bots(p_user_id))))
      AND bd.document_id IN (SELECT visible_documents(p_user_id))
      AND (p_named IS NULL OR bd.document_id = ANY (p_named))
$$;

-- Anlam araması: soruya anlamca en yakın parçalar. Sorunun ya da parçanın vektörü yoksa boş.
CREATE FUNCTION search_meaning(p_user_id bigint, p_bot_id bigint,
                               p_query vector(1024), p_limit int, p_named bigint[] DEFAULT NULL)
RETURNS TABLE (chunk_id bigint, rank bigint)
LANGUAGE sql STABLE AS $$
    SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> p_query, c.id)
    FROM chunks c
    WHERE c.document_id IN (SELECT searchable_documents(p_user_id, p_bot_id, p_named))
      AND c.embedding <=> p_query IS NOT NULL
    ORDER BY 2
    LIMIT p_limit
$$;

-- Kelime araması (BM25): az parçada geçen kelime daha çok puan alır. Sayımlar da yalnız
-- kişinin görebildiği belgelerden yapılır.
CREATE FUNCTION search_words(p_user_id bigint, p_bot_id bigint, p_words text, p_limit int,
                             p_named bigint[] DEFAULT NULL)
RETURNS TABLE (chunk_id bigint, rank bigint)
LANGUAGE sql STABLE AS $$
    WITH allowed AS MATERIALIZED (
        SELECT d.id, d.language
        FROM documents d
        WHERE d.id IN (SELECT searchable_documents(p_user_id, p_bot_id, p_named))
    ),
    total AS (
        SELECT count(*) AS chunks, avg(length(c.content))::float8 AS size
        FROM chunks c JOIN allowed a ON a.id = c.document_id
    ),
    wanted AS (
        SELECT l.language, w.words, string_agg(quote_literal(word), ' | ')::tsquery AS any_word
        FROM (SELECT DISTINCT language FROM allowed) l
        CROSS JOIN LATERAL tsvector_to_array(search_terms(l.language, p_words)) AS w(words)
        CROSS JOIN LATERAL unnest(w.words) AS word
        GROUP BY l.language, w.words
    ),
    found AS MATERIALIZED (
        SELECT c.id, length(c.content) AS size, t.lexeme AS word, cardinality(t.positions) AS times
        FROM allowed a
        JOIN wanted w ON w.language = a.language
        JOIN chunks c ON c.document_id = a.id AND c.terms @@ w.any_word
        CROSS JOIN LATERAL unnest(c.terms) AS t
        WHERE t.lexeme = ANY (w.words)
    ),
    rarity AS (
        SELECT f.word, ln(1 + (t.chunks - count(*) + 0.5) / (count(*) + 0.5)) AS weight
        FROM found f, total t
        GROUP BY f.word, t.chunks
    ),
    scored AS (
        SELECT f.id, sum(r.weight * f.times * 2.2
                         / (f.times + 1.2 * (0.25 + 0.75 * f.size / t.size))) AS score
        FROM found f JOIN rarity r USING (word), total t
        GROUP BY f.id
    )
    SELECT id, row_number() OVER (ORDER BY score DESC, id)
    FROM scored
    ORDER BY 2
    LIMIT p_limit
$$;

-- İki aramanın birleşimi (RRF): parça her listede ne kadar üstteyse o kadar puan alır.
-- 30 aday ve 2 sabiti eski projeden geldi. Kelime aramasına sorunun
-- sözlükteki karşılıkları da girer; anlam araması zaten iki dili de anlar.
CREATE FUNCTION fused_search(p_user_id bigint, p_bot_id bigint, p_query vector(1024), p_words text,
                             p_named bigint[] DEFAULT NULL)
RETURNS TABLE (chunk_id bigint, score numeric, meaning bigint)
LANGUAGE sql STABLE AS $$
    SELECT chunk_id, sum(1.0 / (1 + rank)), min(meaning)
    FROM (
        SELECT chunk_id, rank, rank AS meaning
        FROM search_meaning(p_user_id, p_bot_id, p_query, 30, p_named)
        UNION ALL
        SELECT chunk_id, rank, NULL
        FROM search_words(p_user_id, p_bot_id, add_glossary(p_bot_id, p_words), 30, p_named)
    ) lists
    GROUP BY chunk_id
$$;

CREATE FUNCTION search_chunks(p_user_id bigint, p_bot_id bigint, p_query vector(1024),
                              p_words text, p_limit int DEFAULT 10,
                              p_named bigint[] DEFAULT NULL)
RETURNS TABLE (chunk_id bigint, document_id bigint, title text, page int, section text,
               sheet_row int, content text, numbers_unconfirmed boolean)
LANGUAGE sql STABLE AS $$
    SELECT c.id, d.id, d.title, c.page, c.section, c.sheet_row, c.content, c.numbers_unconfirmed
    FROM fused_search(p_user_id, p_bot_id, p_query, p_words, p_named) f
    JOIN chunks c ON c.id = f.chunk_id
    JOIN documents d ON d.id = c.document_id
    ORDER BY f.score DESC, f.meaning NULLS LAST, c.id
    LIMIT p_limit
$$;
