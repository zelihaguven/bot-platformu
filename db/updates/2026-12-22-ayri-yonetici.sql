-- Yalnız deneme veritabanı için: yöneticiliği Deneme 1'den ayrı bir deneme kişisine verir.
-- Bir kez çalıştırılır. Botlar, belgeler ve sahipleri değişmez; şirket botlarını artık
-- "Yönetici" düzenler.
BEGIN;
DO $$ BEGIN
    IF (SELECT array_agg(name) FROM users WHERE is_admin) IS DISTINCT FROM ARRAY['Deneme 1'] THEN
        RAISE EXCEPTION 'Tek yönetici Deneme 1 değil; bu betik çalışmış ya da burası başka bir kurulum';
    END IF;
END $$;
INSERT INTO users (name, department, is_admin)
SELECT 'Yönetici', department, true FROM users WHERE is_admin;
UPDATE users SET is_admin = false WHERE name = 'Deneme 1';
COMMIT;
