# Bot platformu

Belgelerden kısa ve kaynaklı cevap veren botlar. Tek sunucuda çalışır, tarayıcıdan kullanılır.

## Neler var

- `db/schema.sql`: botlar, ortak belge kütüphanesi, paylaşım izinleri ve izin filtreli arama
  (kelime + anlam)
- `db/shared_glossary.sql`: bütün botların ortak tekstil sözlüğü (Türkçe terim, İngilizce karşılığı)
- `src/bot/chunking.py`: belgeyi aranabilir küçük parçalara böler
- `src/bot/ingest.py`: PDF'i okur, vektörünü çıkarır ve kütüphaneye yazar
- `src/bot/reading.py`: sayfa okuyucusu; görsel model okuyucusu `PageReader` olarak eklenir
- `tests/`: parçalama, yükleme, izin, sözlük ve arama testleri

## Çalıştırma

```sh
export POSTGRES_PASSWORD=<bir şifre seç>
docker compose up -d
uv sync
DATABASE_URL=postgresql://postgres:$POSTGRES_PASSWORD@localhost/bot uv run pytest
```

`DATABASE_URL` yoksa veritabanı isteyen testler atlanır.

Belge yükleme (`--owner` kullanıcı, `--bot` bot numarasıdır):

```sh
uv run python -m bot.ingest belge.pdf --owner 1 --bot 1
```

İlk yüklemede vektör modeli (yaklaşık 2,3 GB) iner ve bilgisayarda kalır. Model yerelde çalışır,
belge dışarı gitmez. Şimdilik yalnız PDF yüklenir; resim sayfaları okunmaz ve listelenir.

Gerçek şirket belgesi, müşteri adı ve şifre bu repoya konmaz.
