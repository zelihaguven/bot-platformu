# Ekranla sunucu arasındaki biçim

React ekranı sunucuyla yalnız buradaki uçlardan konuşur. Kod: `src/bot/web/api.py`. Cevapların alan
adları koddaki dataclass'larla aynıdır; adı verilen sınıfa bak.

- Kişi her istekte adreste durur: `?user=1`. Giriş gelince oradan kalkar.
- Gövde JSON'dur. Soru, alıntı ve metin adrese yazılmaz.
- Hata: `{"detail": "...", "code": "..."}`. 403 izin yok (`not_allowed`), 422 kural
  (`detail` bir cümleyse kişiye gösterilir, liste ise ekranın yolladığı biçim yanlıştır).
- Gövdesi olmayan başarı 204, yeni kayıt 201 ve `{"id": 5}`.

## Soru sorma

| Uç | Gövde | Cevap |
|---|---|---|
| `GET /api/home?bot=` | | `Home`: sol sütun, departmanlar, sınırlar, ikonlar. `bot` verilirse o bot açılmış sayılır |
| `POST /api/find-bot` | `{question}` | `{bots: [id]}`: biri tek seçenek, birkaçı kişi seçer, boşsa bulunamadı |
| `POST /api/ask` | `{bot, question, earlier?: {question, reply, clarifying}}` | satır satır, aşağıda |
| `POST /api/source` | `{bot, chunk, quotes, cited?}` | `Part` |
| `GET /page-image?user=&bot=&chunk=` | | PNG |
| `GET /listing-file?user=&listing=&document=` | | bekleyen önerinin belgesi, yalnız yöneticiye |
| `POST /transcribe?language=` | ses kaydı; dil `tr` ya da `en` | `{text}` |
| `POST /speak` | form: `text` | MP3 |
| `POST /read-photo` | resim | `{text}` |

`/api/ask` `application/x-ndjson` döner, her satır bir JSON'dur:

```
{"type": "text", "text": "eklenen parça"}      hiç gelmeyebilir ya da çok kez gelir
{"type": "done", "answer": {...}}              en sonda bir kez; akan metnin yerine geçer
{"type": "error", "detail": "...", "code": "...", "places": [...]}    done yerine
```

Hata kodları: `no_internet`, `no_service`, `failed`. Durdurmak için bağlantı kesilir.

`answer` alanları: `kind` (`AnswerKind`), `text`, `sentences` (`text`, `unconfirmed`: kaynağında okunamayan
yer var, uyarı; `from_picture`: sayısı sayfanın resminden okundu, not), `places` ve
`nearby` (`CitedPlace`), `understood`, `question`, `absent_codes`, `documents_withheld`, `speech`,
`documents`. `nearby` yalnız `not_found`ta, `documents` (belge adları) yalnız `about`ta doludur.
Sonraki soruda `earlier.question` = `answer.question`, `earlier.reply` = `answer.text`; `kind`
`unclear` ya da `about` ise yollanmaz.
`marks` içindeki yer `[sol, üst, en, boy]`dur, sayfanın boyuna oranla.

## Bot kurma, belge ve paylaşma

| Uç | Gövde | Cevap |
|---|---|---|
| `POST /api/bots` | `{name, instructions, icon, description, glossary, company, department}` | `{id}` |
| `GET /api/bots/{id}` | | `BotForm`: metin, eski talimatlar, belgeler, eklenebilir belgeler, ilanlar |
| `PUT /api/bots/{id}` | `{name, instructions, icon, description, glossary}` | |
| `DELETE /api/bots/{id}` | | |
| `PUT /api/bots/{id}/pin` | `{pinned}` | |
| `POST /api/bots/{id}/copy` | | `{id}` |
| `GET /api/bots/{id}/share?to=` | | `SharePreview` |
| `POST /api/bots/{id}/share` | `{to, documents}` | |
| `POST /api/bots/{id}/uploads` | form: `files` (birden çok), `visibility` | 202 ve `Upload` listesi |
| `GET /api/bots/{id}/uploads` | | `Upload` listesi: `id`, `name`, `state`, `message` |
| `DELETE /api/uploads/{dosya}` | | bekleyen ya da okunamayan dosyayı kaldırır |
| `POST /api/bots/{id}/documents` | `{documents}` | kütüphaneden bota ekler |
| `DELETE /api/bots/{id}/documents/{belge}` | | bottan çıkarır |
| `POST /api/documents/{belge}/close` | | belge yalnız sahibine kalır |
| `DELETE /api/documents/{belge}` | | kütüphaneden siler |

Yükleme hemen döner, dosyalar arkada sırayla okunur; sayfadan çıkmak ya da programı kapatmak sırayı
bozmaz. `state`: `waiting`, `reading`, `failed` (`message` nedenidir). Okunan dosya listeden düşer ve
`BotForm.documents` içinde belge olarak görünür, yani hazırdır. Ekran liste boşalana kadar birkaç
saniyede bir sorar, liste kısalınca `BotForm`u yeniler. Aynı adlı dosya eski belgenin yerine geçer; yenisi
okunurken eskisi cevap vermeye devam eder.

`glossary` isteğe bağlıdır: `[["terim", "karşılık"], ...]`. `PUT` verilen listeyi eskisinin yerine
yazar; ekran sözlüğü göstermiyorsa okuduğunu geri yollamalıdır.

## Marketplace

| Uç | Gövde | Cevap |
|---|---|---|
| `GET /api/marketplace` | | yayındaki `Listing`ler; şirket botları `Home.side.bots` içindedir |
| `GET /api/marketplace/{ilan}` | | `Listing` |
| `POST /api/marketplace/{ilan}/take` | | `{id}`: kişinin yeni botu |
| `DELETE /api/marketplace/{ilan}` | | |
| `POST /api/bots/{id}/submit` | `{description, documents}` | `{id}` |
| `GET /api/marketplace/waiting` | | yöneticiye `Waiting` listesi |
| `POST /api/marketplace/{ilan}/approve` | | |
| `POST /api/marketplace/{ilan}/reject` | `{reason}` | |
