-- Uygulandıysa: EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'bots'::regclass AND attname = 'documents_withheld')
-- Marketplace'ten alınan bot, asıl halinde kişinin göremediği belge olduğunu söyler. Bu
-- güncellemeden önce alınan kopyalarda bilinmez.
ALTER TABLE bots ADD COLUMN documents_withheld boolean NOT NULL DEFAULT false;
