-- Uygulandıysa: EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'chunks'::regclass AND attname = 'area')
-- Yalnız resimde duran parçanın yeri: sol, üst, en, boy.
ALTER TABLE chunks ADD COLUMN area float8[];
