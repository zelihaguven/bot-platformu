-- Bot platformu: ilk tablolar (PostgreSQL + pgvector)
-- Belgeler ortak kütüphanede bir kez durur, botlar onlara bağlanır.

CREATE EXTENSION IF NOT EXISTS vector;

-- Giriş gelene kadar deneme kullanıcıları burada durur.
CREATE TABLE users (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       text NOT NULL,
    department text,
    is_admin   boolean NOT NULL DEFAULT false  -- şirket botlarını ve belgelerini düzenler
);

-- owner_id dolu: kişinin kendi botu, yalnız o kullanır ve düzenler. Paylaşınca alıcıya kopyası gider.
-- owner_id boş: şirket botu. Herkes, department doluysa o departman kullanır; yönetici düzenler.
CREATE TABLE bots (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id     bigint REFERENCES users,
    name         text NOT NULL,
    description  text NOT NULL DEFAULT '',  -- ne işe yaradığı, marketplace'te görünür
    instructions text NOT NULL,
    icon         text NOT NULL DEFAULT 'drop',  -- building.ICONS'taki ad
    department   text,
    -- Bir kez belge bağlanınca doğru olur ve öyle kalır: son belgesi çıkarılan ya da silinen bot
    -- genel bilgiyle cevap vermeye başlamasın. Kopyaya da geçer.
    uses_documents boolean NOT NULL DEFAULT false,
    shared_by    bigint REFERENCES users ON DELETE SET NULL,  -- botu paylaşarak gönderen kişi
    unopened     boolean NOT NULL DEFAULT false,  -- paylaşıldı, sahibi henüz açmadı
    -- Marketplace'ten alınırken asıl halinde kişinin göremediği belge vardı; adı söylenmez.
    documents_withheld boolean NOT NULL DEFAULT false,
    CHECK (owner_id IS NULL OR department IS NULL)
);

-- Talimatın değiştirilmeden önceki halleri. Yalnız botu düzenleyebilen görür, kopyaya geçmez.
CREATE TABLE old_instructions (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    bot_id       bigint NOT NULL REFERENCES bots ON DELETE CASCADE,
    instructions text NOT NULL,
    replaced_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON old_instructions (bot_id);

-- Kişinin sabitlediği botlar. Erişimi kalkan bot burada kalabilir; liste usable_bots'tan geçer.
CREATE TABLE pinned_bots (
    user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    bot_id  bigint NOT NULL REFERENCES bots ON DELETE CASCADE,
    PRIMARY KEY (user_id, bot_id)
);

-- Kütüphane. owner_id boşsa belge şirketindir. visibility: private = sahibi ve belgeyi paylaştığı
-- kişiler, department = o departman, company = herkes.
CREATE TABLE documents (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id   bigint REFERENCES users,
    title      text NOT NULL,
    visibility text NOT NULL DEFAULT 'private'
               CHECK (visibility IN ('private', 'department', 'company')),
    department text,
    language   regconfig NOT NULL DEFAULT 'turkish',  -- kelime araması ekleri buna göre atar
    unread     text[] NOT NULL DEFAULT '{}',          -- yüklemede okunamayan yerler
    CHECK (visibility <> 'department' OR department IS NOT NULL),
    CHECK (visibility <> 'private' OR owner_id IS NOT NULL)
);

-- Yüklenen dosyanın aslı: okuyucu değişince belge yeniden yüklenmeden okunur.
CREATE TABLE document_files (
    document_id bigint PRIMARY KEY REFERENCES documents ON DELETE CASCADE,
    name        text NOT NULL,
    content     bytea NOT NULL
);

-- "Hangi bot hangi belgeyi kullanıyor" tablosu.
CREATE TABLE bot_documents (
    bot_id      bigint NOT NULL REFERENCES bots ON DELETE CASCADE,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    PRIMARY KEY (bot_id, document_id)
);

-- Yüklenen ama henüz belgeye dönüşmemiş dosyalar; arkada sırayla okunur (uploads.py). failure dolu:
-- okunamadı. started_at dolu: okunuyor. İkisi de boş: bekliyor.
CREATE TABLE uploads (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    bot_id     bigint NOT NULL REFERENCES bots ON DELETE CASCADE,
    user_id    bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    name       text NOT NULL,
    content    bytea NOT NULL,
    visibility text NOT NULL,
    department text,
    started_at timestamptz,
    tries      int NOT NULL DEFAULT 0,
    failure    text
);
CREATE INDEX ON uploads (bot_id);

CREATE FUNCTION mark_uses_documents() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE bots SET uses_documents = true WHERE id = NEW.bot_id AND NOT uses_documents;
    RETURN NULL;
END $$;

CREATE TRIGGER uses_documents AFTER INSERT ON bot_documents
FOR EACH ROW EXECUTE FUNCTION mark_uses_documents();

-- Botu belgeleriyle paylaşan kişinin alıcıya verdiği izin. Bota değil belgeye bağlıdır:
-- alıcının kopyası ayrı bir bottur.
CREATE TABLE document_permissions (
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    user_id     bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    PRIMARY KEY (user_id, document_id)
);
CREATE INDEX ON document_permissions (document_id);

-- Marketplace: botun önerildiği andaki halinin ayrı kaydı. Sahibi botunu değiştirince onaylı hali
-- değişmez; yeniden önerir, onaylanınca eskisinin yerine geçer.
-- approved_at dolu: yayında. rejection dolu: geri çevrildi. İkisi de boş: onay bekliyor.
CREATE TABLE bot_listings (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_bot_id  bigint REFERENCES bots ON DELETE SET NULL,
    submitted_by   bigint NOT NULL REFERENCES users,
    submitted_at   timestamptz NOT NULL DEFAULT now(),
    name           text NOT NULL,
    description    text NOT NULL,
    instructions   text NOT NULL,
    icon           text NOT NULL,
    glossary       jsonb NOT NULL,  -- [[terim, karşılık], ...]
    uses_documents boolean NOT NULL,
    approved_by    bigint REFERENCES users,
    approved_at    timestamptz,
    rejection      text,
    CHECK (approved_at IS NULL OR rejection IS NULL)
);
-- Bir botun en çok bir yayındaki, bir de bekleyen ya da geri çevrilen kaydı olur.
CREATE UNIQUE INDEX ON bot_listings (source_bot_id, (approved_at IS NULL));

-- Botla birlikte önerilen belgeler. Kimseye izin vermez: herkes yalnız zaten görebildiğini görür.
CREATE TABLE listing_documents (
    listing_id  bigint NOT NULL REFERENCES bot_listings ON DELETE CASCADE,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    PRIMARY KEY (listing_id, document_id)
);

-- Sözlük: Türkçe terimin belgelerdeki İngilizce karşılığı. bot_id boşsa terim ortaktır ve
-- her botta geçer; doluysa yalnız o botta geçer.
CREATE TABLE glossary_terms (
    bot_id     bigint REFERENCES bots ON DELETE CASCADE,
    term       text NOT NULL CHECK (term ~ '\S'),
    equivalent text NOT NULL CHECK (equivalent ~ '\S'),
    UNIQUE NULLS NOT DISTINCT (bot_id, term, equivalent)
);

-- Belgenin aranabilir küçük parçaları. embedding metnin anlamını sayılarla, terms ise
-- eklerinden arındırılmış kelimelerini tutar: search_terms(belgenin dili, metin).
CREATE TABLE chunks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    page        int,
    band        float8[],                  -- resimden okunan satırın üst ve alt kenarı, sayfaya oranla
    section     text NOT NULL DEFAULT '',  -- başlık yolu; Excel'de sayfa adıyla başlar
    sheet_row   int,                       -- Excel satırı
    content     text NOT NULL,
    numbers_unconfirmed boolean NOT NULL DEFAULT false,  -- sayısı sayfanın metin katmanında yok
    embedding   vector(1024),              -- boşsa parça yalnız kelimeyle aranır (bot.vectors)
    terms       tsvector NOT NULL
);
CREATE INDEX ON chunks (document_id);

-- Bot ya da belgenin yönetimi: kendisininkini kişi, şirketinkini (sahibi boş) yönetici değiştirir.
CREATE FUNCTION manages(p_user_id bigint, p_owner_id bigint) RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT FROM users
                   WHERE id = p_user_id AND (id = p_owner_id OR (p_owner_id IS NULL AND is_admin)))
$$;

-- Bir kişinin kullanabildiği botlar. Tanınmayan kişi hiçbirini kullanamaz.
CREATE FUNCTION usable_bots(p_user_id bigint) RETURNS SETOF bigint
LANGUAGE sql STABLE AS $$
    SELECT b.id
    FROM bots b JOIN users u ON u.id = p_user_id
    WHERE manages(u.id, b.owner_id)
       OR (b.owner_id IS NULL AND (b.department IS NULL OR b.department = u.department))
$$;

-- Bir kişinin görebildiği belgeler. Tanınmayan kişi hiçbir şey görmez.
CREATE FUNCTION visible_documents(p_user_id bigint) RETURNS SETOF bigint
LANGUAGE sql STABLE AS $$
    SELECT d.id
    FROM documents d JOIN users u ON u.id = p_user_id
    WHERE d.visibility = 'company'
       OR manages(u.id, d.owner_id)
       OR (d.visibility = 'department' AND d.department = u.department)
       OR EXISTS (SELECT FROM document_permissions p
                  WHERE p.document_id = d.id AND p.user_id = u.id)
$$;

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

-- Metnin aranacak kelimeleri. Tireden sonra rakam gelirse tire boşluk sayılır; yoksa
-- PostgreSQL "KNT-4417" kodunu eksi 4417 diye saklar ve "4417" ya da "KNT 4417" bulunmaz.
CREATE FUNCTION search_terms(p_language regconfig, p_text text) RETURNS tsvector
LANGUAGE sql IMMUTABLE AS $$
    SELECT to_tsvector(p_language, regexp_replace(p_text, '-(?=[0-9])', ' ', 'g'))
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

-- Büyük İ ve I'yı Türkçeye göre küçültür.
CREATE FUNCTION turkish_lower(p_text text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT lower(translate(p_text, 'Iİ', 'ıi'))
$$;

-- Terimi ekli halleriyle de tanıyan kalıp: "iplik", "ipliği"; "paça ağzı", "paçanın ağzı".
-- Üç harfe kadar olan kelimede yalnız bilinen ekler kabul edilir, yoksa "bel" "belge"yi tutar.
CREATE FUNCTION term_pattern(p_term text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT '(?<!\w)' || string_agg(
        regexp_replace(left(word, -1), '(\W)', '\\\1', 'g')
        || CASE right(word, 1)
               WHEN 'k' THEN '[kğg]'
               WHEN 'ç' THEN '[çc]'
               WHEN 'p' THEN '[pb]'
               WHEN 't' THEN '[td]'
               ELSE regexp_replace(right(word, 1), '(\W)', '\\\1')
           END
        || CASE WHEN length(word) > 3 THEN '\w*'
                ELSE '(l[ae]r)?(s?[ıiuü])?(n?[ıiuü]n|n?[dt][ae]n?|n?[ae]|y[ıiuüae])?(?!\w)'
           END,
        '\s+' ORDER BY position)
    FROM regexp_split_to_table(turkish_lower(trim(p_term)), '\s+')
         WITH ORDINALITY AS words(word, position)
$$;

-- Sorunun kelimelerine, içinde geçen sözlük terimlerinin karşılıklarını ekler.
CREATE FUNCTION add_glossary(p_bot_id bigint, p_words text) RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT concat_ws(' ', p_words, string_agg(DISTINCT equivalent, ' '))
    FROM glossary_terms
    WHERE (bot_id IS NULL OR bot_id = p_bot_id)
      AND turkish_lower(p_words) ~ term_pattern(term)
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
