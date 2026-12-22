-- Uygulandıysa: to_regclass('old_instructions') IS NOT NULL
-- Talimat değişince eski hali saklanır. Bu güncellemeden önceki haller bilinmez.
CREATE TABLE old_instructions (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    bot_id       bigint NOT NULL REFERENCES bots ON DELETE CASCADE,
    instructions text NOT NULL,
    replaced_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON old_instructions (bot_id);
