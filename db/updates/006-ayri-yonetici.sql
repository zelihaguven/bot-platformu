-- Uygulandıysa: (SELECT array_agg(name) FROM users WHERE is_admin) IS DISTINCT FROM ARRAY['Deneme 1']
-- Yalnız deneme kişileri için: yöneticiliği Deneme 1'den ayrı bir deneme kişisine verir.
-- Botlar, belgeler ve sahipleri değişmez.
INSERT INTO users (name, department, is_admin)
SELECT 'Yönetici', department, true FROM users WHERE is_admin;
UPDATE users SET is_admin = false WHERE name = 'Deneme 1';
