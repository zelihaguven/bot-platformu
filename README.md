# Bot platformu

Belgelerden kısa ve kaynaklı cevap veren botlar. Tek sunucuda çalışır, tarayıcıdan kullanılır.

## Neler var

- `db/schema.sql`: botlar, ortak belge kütüphanesi, paylaşım izinleri ve izin filtreli arama
  (kelime + anlam)
- `db/shared_glossary.sql`: bütün botların ortak tekstil sözlüğü (Türkçe terim, İngilizce karşılığı)
- `src/bot/chunking.py`: belgeyi aranabilir küçük parçalara böler
- `tests/`: parçalama, izin ve arama testleri

## Çalıştırma

```sh
export POSTGRES_PASSWORD=<bir şifre seç>
docker compose up -d
uv sync
DATABASE_URL=postgresql://postgres:$POSTGRES_PASSWORD@localhost/bot uv run pytest
```

`DATABASE_URL` yoksa izin ve arama testleri atlanır.

Gerçek şirket belgesi, müşteri adı ve şifre bu repoya konmaz.
