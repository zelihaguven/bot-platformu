-- Uygulandıysa: EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'chunks'::regclass AND attname = 'band')
-- Resimden okunan tablo satırının sayfadaki üst ve alt kenarı. Eski belgede boş kalır; işaret için
-- belge yeniden okunur ya da yeniden yüklenir.
ALTER TABLE chunks ADD COLUMN band float8[];
