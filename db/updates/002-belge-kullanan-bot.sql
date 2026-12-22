-- Uygulandıysa: EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'bots'::regclass AND attname = 'uses_documents')
-- Son belgesi çıkarılan bot genel bilgiyle cevap vermeye başlamasın.
ALTER TABLE bots ADD COLUMN uses_documents boolean NOT NULL DEFAULT false;
UPDATE bots SET uses_documents = true WHERE id IN (SELECT bot_id FROM bot_documents);

CREATE FUNCTION mark_uses_documents() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE bots SET uses_documents = true WHERE id = NEW.bot_id AND NOT uses_documents;
    RETURN NULL;
END $$;

CREATE TRIGGER uses_documents AFTER INSERT ON bot_documents
FOR EACH ROW EXECUTE FUNCTION mark_uses_documents();
