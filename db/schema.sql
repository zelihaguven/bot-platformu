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
    CHECK (visibility <> 'department' OR department IS NOT NULL)
);

-- "Hangi bot hangi belgeyi kullanıyor" tablosu.
CREATE TABLE bot_documents (
    bot_id      bigint NOT NULL REFERENCES bots ON DELETE CASCADE,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    PRIMARY KEY (bot_id, document_id)
);

-- Belgenin aranabilir küçük parçaları. Vektör, metnin anlamını sayılarla tutar.
CREATE TABLE chunks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    page        int,
    content     text NOT NULL,
    embedding   vector(1024) NOT NULL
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
$$;

-- Arama: yalnız botun belgeleri içinde ve yalnız kişinin görebildikleri.
CREATE FUNCTION search_chunks(p_user_id bigint, p_bot_id bigint,
                              p_query vector(1024), p_limit int DEFAULT 10)
RETURNS TABLE (chunk_id bigint, document_id bigint, title text, page int,
               content text, distance float8)
LANGUAGE sql STABLE AS $$
    SELECT c.id, d.id, d.title, c.page, c.content, c.embedding <=> p_query
    FROM bot_documents bd
    JOIN documents d ON d.id = bd.document_id
    JOIN chunks c ON c.document_id = d.id
    WHERE bd.bot_id = p_bot_id
      AND d.id IN (SELECT visible_documents(p_user_id))
    ORDER BY c.embedding <=> p_query
    LIMIT p_limit
$$;
