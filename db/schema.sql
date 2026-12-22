-- Bot platformu: ilk tablolar (PostgreSQL + pgvector)
-- Belgeler ortak kütüphanede bir kez durur, botlar onlara bağlanır.

CREATE EXTENSION IF NOT EXISTS vector;

-- Giriş gelene kadar deneme kullanıcıları burada durur.
CREATE TABLE users (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       text NOT NULL,
    department text
);

CREATE TABLE bots (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id     bigint NOT NULL REFERENCES users,
    name         text NOT NULL,
    instructions text NOT NULL
);

-- Kütüphane. visibility: private = yalnız sahibi, department = o departman, company = herkes.
CREATE TABLE documents (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id   bigint NOT NULL REFERENCES users,
    title      text NOT NULL,
    visibility text NOT NULL DEFAULT 'private'
               CHECK (visibility IN ('private', 'department', 'company')),
    department text,
    language   regconfig NOT NULL DEFAULT 'turkish',  -- kelime araması ekleri buna göre atar
    CHECK (visibility <> 'department' OR department IS NOT NULL)
);

-- "Hangi bot hangi belgeyi kullanıyor" tablosu.
CREATE TABLE bot_documents (
    bot_id      bigint NOT NULL REFERENCES bots ON DELETE CASCADE,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    PRIMARY KEY (bot_id, document_id)
);

-- Bot belgeleriyle paylaşılınca kişilere verilen belge izni.
-- Belge bottan çıkarılırsa ya da bot silinirse o paylaşımın izni de düşer.
CREATE TABLE document_permissions (
    bot_id      bigint NOT NULL,
    document_id bigint NOT NULL,
    user_id     bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    PRIMARY KEY (user_id, document_id, bot_id),
    FOREIGN KEY (bot_id, document_id) REFERENCES bot_documents ON DELETE CASCADE
);
CREATE INDEX ON document_permissions (bot_id, document_id);

-- Belgenin aranabilir küçük parçaları. embedding metnin anlamını sayılarla, terms ise
-- eklerinden arındırılmış kelimelerini tutar: search_terms(belgenin dili, metin).
CREATE TABLE chunks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    page        int,
    content     text NOT NULL,
    embedding   vector(1024) NOT NULL,
    terms       tsvector NOT NULL
);
CREATE INDEX ON chunks (document_id);

-- Bir kişinin görebildiği belgeler. Tanınmayan kişi hiçbir şey görmez.
CREATE FUNCTION visible_documents(p_user_id bigint) RETURNS SETOF bigint
LANGUAGE sql STABLE AS $$
    SELECT d.id
    FROM documents d JOIN users u ON u.id = p_user_id
    WHERE d.visibility = 'company'
       OR d.owner_id = u.id
       OR (d.visibility = 'department' AND d.department = u.department)
       OR EXISTS (SELECT FROM document_permissions p
                  WHERE p.document_id = d.id AND p.user_id = u.id)
$$;

-- Botun belgelerini bir kişiye açar. Bot sahibi yalnız kendi belgesini açabilir;
-- kişinin göremediği, geride kalan belgelerin adı döner.
CREATE FUNCTION share_bot_documents(p_owner_id bigint, p_bot_id bigint, p_user_id bigint)
RETURNS TABLE (left_behind text)
LANGUAGE sql VOLATILE AS $$
    INSERT INTO document_permissions (bot_id, document_id, user_id)
    SELECT b.id, d.id, p_user_id
    FROM bots b
    JOIN bot_documents bd ON bd.bot_id = b.id
    JOIN documents d ON d.id = bd.document_id
    WHERE b.id = p_bot_id AND b.owner_id = p_owner_id AND d.owner_id = p_owner_id
    ON CONFLICT DO NOTHING;

    SELECT d.title
    FROM bots b
    JOIN bot_documents bd ON bd.bot_id = b.id
    JOIN documents d ON d.id = bd.document_id
    WHERE b.id = p_bot_id AND b.owner_id = p_owner_id
      AND d.id NOT IN (SELECT visible_documents(p_user_id))
    ORDER BY d.title
$$;

-- Bir kişinin bu botta arayabildiği belgeler. İki arama da yalnız buradan geçer.
CREATE FUNCTION searchable_documents(p_user_id bigint, p_bot_id bigint) RETURNS SETOF bigint
LANGUAGE sql STABLE ROWS 20 AS $$
    SELECT bd.document_id
    FROM bot_documents bd
    WHERE bd.bot_id = p_bot_id
      AND bd.document_id IN (SELECT visible_documents(p_user_id))
$$;

-- Anlam araması: soruya anlamca en yakın parçalar.
CREATE FUNCTION search_meaning(p_user_id bigint, p_bot_id bigint,
                               p_query vector(1024), p_limit int)
RETURNS TABLE (chunk_id bigint, rank bigint)
LANGUAGE sql STABLE AS $$
    SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> p_query, c.id)
    FROM chunks c
    WHERE c.document_id IN (SELECT searchable_documents(p_user_id, p_bot_id))
    ORDER BY 2
    LIMIT p_limit
$$;

-- Metnin aranacak kelimeleri. Tireden sonra rakam gelirse tire boşluk sayılır; yoksa
-- PostgreSQL "KNT-4417" kodunu eksi 4417 diye saklar ve "4417" ya da "KNT 4417" bulunmaz.
CREATE FUNCTION search_terms(p_language regconfig, p_text text) RETURNS tsvector
LANGUAGE sql IMMUTABLE AS $$
    SELECT to_tsvector(p_language, regexp_replace(p_text, '-(?=[0-9])', ' ', 'g'))
$$;

-- Kelime araması (BM25): az parçada geçen kelime daha çok puan alır. Sayımlar da yalnız
-- kişinin görebildiği belgelerden yapılır.
CREATE FUNCTION search_words(p_user_id bigint, p_bot_id bigint, p_words text, p_limit int)
RETURNS TABLE (chunk_id bigint, rank bigint)
LANGUAGE sql STABLE AS $$
    WITH allowed AS MATERIALIZED (
        SELECT d.id, d.language
        FROM documents d
        WHERE d.id IN (SELECT searchable_documents(p_user_id, p_bot_id))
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
-- 30 aday ve 2 sabiti eski projeden geldi. p_words sorunun kelimeleridir; soru belgeden
-- farklı dildeyse çevirisi verilir.
CREATE FUNCTION search_chunks(p_user_id bigint, p_bot_id bigint, p_query vector(1024),
                              p_words text, p_limit int DEFAULT 10)
RETURNS TABLE (chunk_id bigint, document_id bigint, title text, page int, content text)
LANGUAGE sql STABLE AS $$
    WITH fused AS (
        SELECT chunk_id, sum(1.0 / (1 + rank)) AS score, min(meaning) AS meaning
        FROM (
            SELECT chunk_id, rank, rank AS meaning
            FROM search_meaning(p_user_id, p_bot_id, p_query, 30)
            UNION ALL
            SELECT chunk_id, rank, NULL
            FROM search_words(p_user_id, p_bot_id, p_words, 30)
        ) lists
        GROUP BY chunk_id
    )
    SELECT c.id, d.id, d.title, c.page, c.content
    FROM fused f
    JOIN chunks c ON c.id = f.chunk_id
    JOIN documents d ON d.id = c.document_id
    ORDER BY f.score DESC, f.meaning NULLS LAST, c.id
    LIMIT p_limit
$$;
