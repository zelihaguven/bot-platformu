-- Uygulandıysa: EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'users'::regclass AND attname = 'is_admin')
-- Eski veritabanını verisi silinmeden paylaşmanın kopya modeline geçirir.
-- Birden çok kişiye açık botlar şirket botu olur, en eski kullanıcı yönetici olur.
DO $$ BEGIN
    IF EXISTS (SELECT FROM bot_users) THEN
        RAISE EXCEPTION 'Tek tek kişilere açılmış bot var; bu betik onları taşımaz';
    END IF;
END $$;

DROP FUNCTION share_bot_documents, usable_bots;
DROP TABLE document_permissions, bot_users;

ALTER TABLE users ADD COLUMN is_admin boolean NOT NULL DEFAULT false;
UPDATE users SET is_admin = true WHERE id = (SELECT min(id) FROM users);

ALTER TABLE documents ALTER COLUMN owner_id DROP NOT NULL;
ALTER TABLE documents ADD CHECK (visibility <> 'private' OR owner_id IS NOT NULL);
UPDATE documents d SET owner_id = NULL
WHERE d.visibility <> 'private' AND EXISTS (
    SELECT FROM bot_documents l JOIN bots b ON b.id = l.bot_id
    WHERE l.document_id = d.id AND b.owner_id = d.owner_id AND b.visibility <> 'private');

ALTER TABLE bots ALTER COLUMN owner_id DROP NOT NULL;
UPDATE bots SET department = NULL WHERE visibility <> 'department';
UPDATE bots SET owner_id = NULL WHERE visibility <> 'private';
ALTER TABLE bots DROP COLUMN visibility;
ALTER TABLE bots ADD CHECK (owner_id IS NULL OR department IS NULL);

CREATE TABLE document_permissions (
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    user_id     bigint NOT NULL REFERENCES users ON DELETE CASCADE,
    PRIMARY KEY (user_id, document_id)
);
CREATE INDEX ON document_permissions (document_id);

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
