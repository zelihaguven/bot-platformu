-- Uygulandıysa: EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'chunks'::regclass AND (attname = 'area' OR attname = 'embedding' AND NOT attnotnull))
-- Yalnız resimde duran parçanın yeri: sol, üst, en, boy. 011 bu sütunu kaldırır.
ALTER TABLE chunks ADD COLUMN area float8[];
