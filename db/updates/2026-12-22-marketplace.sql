-- Marketplace tabloları. Bir kez, 2026-12-22-paylasan-kisi.sql'den sonra çalıştırılır.
BEGIN;
ALTER TABLE bots ADD COLUMN description text NOT NULL DEFAULT '';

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

COMMIT;
