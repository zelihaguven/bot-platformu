-- Uygulandıysa: to_regclass('uploads') IS NOT NULL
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
