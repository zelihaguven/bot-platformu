# Bot platformu

Belgelerden kısa ve kaynaklı cevap veren botlar. Tek sunucuda çalışır, tarayıcıdan kullanılır.

## Neler var

- `db/schema.sql`: botlar, ortak belge kütüphanesi, belge parçaları ve izin filtreli arama
- `src/bot/chunking.py`: belgeyi aranabilir küçük parçalara böler
- `tests/`: parçalama ve izin testleri

## Çalıştırma

```sh
export POSTGRES_PASSWORD=<bir şifre seç>
docker compose up -d
uv sync
DATABASE_URL=postgresql://postgres:$POSTGRES_PASSWORD@localhost/bot uv run pytest
```

`DATABASE_URL` yoksa izin testleri atlanır.

Gerçek şirket belgesi, müşteri adı ve şifre bu repoya konmaz.
