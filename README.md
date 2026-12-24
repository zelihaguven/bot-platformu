# Bot platformu

Belgelerden kısa ve kaynaklı cevap veren botlar. Tek sunucuda çalışır, tarayıcıdan kullanılır.
Devralan ekip için: [teslim notu](docs/teslim-notu.md).

## Neler var

- `db/schema.sql`: botlar, ortak belge kütüphanesi, paylaşım izinleri ve izin filtreli arama
  (kelime + anlam)
- `db/shared_glossary.sql`: bütün botların ortak tekstil sözlüğü (Türkçe terim, İngilizce karşılığı)
- `src/bot/chunking.py`: belgeyi aranabilir küçük parçalara böler
- `src/bot/ingest.py`: belgeyi okur, vektörünü çıkarır ve kütüphaneye yazar
- `src/bot/reading.py`: sayfa okuyucusu; hangi sayfanın görsel modele gideceğine de burada bakılır
- `src/bot/embedding.py`: arama modeli; metni anlam vektörüne çevirir
- `src/bot/excel.py`, `src/bot/word.py`: Excel ve Word okuma
- `src/bot/plain.py`: metin ve Markdown okuma
- `src/bot/tika.py`: eski Office dosyalarını ve sunumları Tika'ya okutur
- `src/bot/answering.py`: soru akışı; kaynaklı cevap, "Belgelerde bulamadım", tek soru
- `src/bot/model.py`: dil modeli; yalnız veri saklamayan sağlayıcılara gider
- `src/bot/voice.py`: sesi yazıya, yazıyı sese çevirir; ses yalnız bellekte tutulur
- `src/bot/spoken.py`: cevabı okunacak metne çevirir ("42 cm" yerine "kırk iki santimetre")
- `src/bot/web/`: soru sorma ekranı; kural içermez, veritabanı fonksiyonlarını ve `answering.py`'yi
  çağırır
- `frontend/`: ekranlar, React ile; derlenmiş hali `src/bot/web/built/` içinde durur
- `src/bot/building.py`: bot kurma, düzenleme, bota belge bağlama; şirket botunu yönetici düzenler
- `src/bot/stand_in.py`: anahtar yokken ekranı denemek için kurallı deneme modeli
- `src/bot/update.py`, `db/updates/`: eski veritabanını verisi silinmeden günceller, önce yedek alır
- `src/bot/demo.py`, `examples/`: uydurma kullanıcı, bot ve belgeler
- `tests/`: parçalama, yükleme, izin, sözlük, arama ve ekran testleri

## Çalıştırma

Gerekenler: [uv](https://docs.astral.sh/uv/) ve Docker. Windows'ta Docker Desktop, WSL ve kurulum için
yönetici yetkisi ister. Komutlar bash içindir; PowerShell'de `export A=b` yerine `$env:A = "b"` yazılır.

```sh
export POSTGRES_PASSWORD=<bir şifre seç>
docker compose up -d db
uv sync
export DATABASE_URL=postgresql://postgres:$POSTGRES_PASSWORD@localhost/bot
```

Aşağıdaki komutların hepsi (`bot.ingest`, `bot.demo`, `bot.web`, `bot.ask`, `bot.update`)
`DATABASE_URL` ister.

Ekran da container'da çalışır; o zaman bilgisayarda `uv` gerekmez:

```sh
docker compose up -d --build                         # http://localhost:8000
docker compose exec app python -m bot.demo           # yalnız ilk seferde, örnek veri
```

GPU gerekmez. Container yalnız çalıştığı
bilgisayardan açılır: giriş eklenmeden `ports` satırı değiştirilmemelidir.

Testler ayrı ve boş bir veritabanında çalışır; tabloları kendileri kurar ve sonunda geri alır:

```sh
docker compose exec db createdb -U postgres bot_test   # yalnız ilk seferde
DATABASE_URL=postgresql://postgres:$POSTGRES_PASSWORD@localhost/bot_test uv run pytest
uv run ruff check && uv run ruff format --check && uv run mypy
```

`DATABASE_URL` yoksa veritabanı isteyen testler atlanır.

Docker yerine başka bir PostgreSQL (16 ya da sonrası, pgvector eklentili) kullanılırsa `bot`
veritabanına `db/schema.sql` ve `db/shared_glossary.sql` elle yüklenir. Veritabanı `C` yerel
ayarıyla kurulmamalıdır: o ayarda "İ" küçük harfe çevrilmez ve büyük harfle yazılan terimler bulunmaz.

Kod güncellendikten sonra veritabanı da veri silinmeden bugünkü tablolara geçirilir. Önce bot ekranı
kapatılır, veritabanı açık kalır:

```sh
uv run python -m bot.update
```

Komut `DATABASE_URL`'deki veritabanının yedeğini ev klasöründeki `bot-yedekleri` içine alır, eksik
güncellemeleri sırayla uygular ve ne yaptığını yazar. Biri hata verirse hiçbiri kalmaz. Veritabanı
Docker'da çalışıyorsa bilgisayarda ayrıca `pg_dump` kurulu olmalıdır. Yedek,
`pg_restore --no-owner -d <boş veritabanı> <dosya>` ile geri yüklenir.

Tablo değiştiren her iş, `db/schema.sql` ile birlikte `db/updates/` içine sıradaki numarayla bir dosya
ekler. İlk satırı `-- Uygulandıysa: <koşul>` olur; koşul, güncelleme yapılmışsa ve yeni kurulan
veritabanında doğru çıkmalıdır. Dosyada `BEGIN` ve `COMMIT` yazılmaz.

Belge yükleme (`--owner` kullanıcı, `--bot` bot numarasıdır):

```sh
uv run python -m bot.ingest belge.pdf --owner 1 --bot 1
```

`OPENROUTER_API_KEY` tanımlıysa belgenin metni, anlamca aranabilsin diye arama modeline
(`src/bot/embedding.py`) gider; yalnız veri saklamayan sağlayıcı kullanılır. Anahtar yoksa ya da servis
cevap vermiyorsa yalnız kelimeyle aranır. Anahtarsız yüklenen belgeleri ekran açılırken kendisi
tamamlar; elle: `uv run python -m bot.vectors`. Soru sorulunca bulunan parçalar dil modeline gider.

PDF, Excel (.xlsx) ve Word (.docx) her kurulumda yüklenir. Eski Office dosyaları (.doc, .xls, .ppt),
.pptx ve .odt için Tika container'ı gerekir (`src/bot/tika.py`): `docker compose` onu kendisi açar.
Başka bir Tika 4 kullanılacaksa adresi `TIKA_URL` ile verilir ve Tika Türkçe bölge ayarıyla
çalışmalıdır (`compose.yml`), yoksa .xls dosyasındaki sayılar 1,234.50 biçiminde gelir. Tika yoksa ekran
açılır ve çalışır, yalnız bu türler yüklenemez. Okunamayan yerler (resim sayfası, sonucu kayıtlı
olmayan formül) yüklemede yazılır.

PDF'te düz metin sayfasını metin katmanından kod okur. `OPENROUTER_API_KEY` tanımlıysa resimli,
taranmış ve çizgili tablosu olan sayfaları görsel model okur: yalnız onların resmi, veri saklamayan
sağlayıcıya gider. Anahtar yoksa bu sayfalar eksik diye yazılır ve yüklemede hiçbir şey dışarı gitmez.

Dosyanın aslı DB'de saklanır. Okuyucu değişince `uv run python -m bot.reread`, tam okunamamış
belgeleri yeniden yüklemeden okur.

Gerçek şirket belgesi, müşteri adı ve şifre bu repoya konmaz.

Soru sorma (`OPENROUTER_API_KEY` ister):

```sh
uv run python -m bot.ask "Metal dedektörünün hassasiyeti kaç mm?" --user 1 --bot 1
```

Soru sorma ekranı:

```sh
uv run python -m bot.demo   # yalnız ilk seferde ve boş veritabanında
uv run python -m bot.web    # http://localhost:8000
```

Ekran yalnız bu bilgisayardan açılır. Giriş yoktur, deneme kullanıcısı ekranda seçilir. Soru ve
cevap sunucuda kaydedilmez. Botun eski sohbeti yalnız o tarayıcıda, kişi ve bot başına son 30 soruyla
durur; üstteki çöp kutusu siler (`frontend/src/chats.ts`). `OPENROUTER_API_KEY` yoksa cevapları deneme modeli verir ve ekranda bu yazar.

Ekranlar React ile yazılıdır. Derlenmiş hali repoda durduğu için ekranı açmaya Node
gerekmez; yalnız `frontend/` değiştirilince gerekir (Node 22 ya da yenisi):

```sh
cd frontend
npm ci
npm run dev     # http://localhost:5173, sunucu 8000'de açıkken; kaydedince ekran yenilenir
npm run check   # biçim, testler ve derleme; derlenen dosyalar da commit edilir
```

Ekrandaki yazılar `frontend/src/turkish.ts` ve `english.ts` içindedir; sunucunun Türkçe hazır
cümlelerinin İngilizcesi de `english.ts` sonundadır. Dili kişi sol altta seçer, seçim tarayıcıda durur.
Sunucuyla konuşma biçimi `docs/ekran-sunucu.md` içinde yazar.

Ana ekranda bot seçilmez: soru, belgesi en çok uyan botun sohbetinde açılır (`src/bot/routing.py`).
Birkaç bot uyuyorsa ya da hiçbiri uymuyorsa kişi listeden seçer. Sorunun altındaki "Başka bota sor"
aynı soruyu başka bota götürür. Belgesiz bot aramada çıkmaz; ona listeden ya da bu düğmeyle sorulur.

Bot kurmak için sol üstteki + kullanılır: ad, ikon, talimat ve isteğe bağlı sözlük. Talimat
değişince eski hali saklanır, düzenleme sayfasından geri getirilir. Belgeler bot kurulunca
yüklenir ya da kütüphaneden eklenir. Yeni bot yalnız sahibine açıktır.

Botlar iki türlüdür. Kişisel botu yalnız sahibi kullanır ve düzenler; paylaşınca alıcıya ayrı bir
kopyası gider ve sonraki değişiklikler ona ulaşmaz. Şirket botunu herkes kullanır, yalnız yönetici
(`users.is_admin`) düzenler. Belgeler kopyalanmaz: yenilenen ya da silinen belge bütün kopyalarda
değişir. Kod: `src/bot/sharing.py`.

Kişisel botta "Paylaş", şirket botunda "Kopyasını al" düğmesi vardır. Şirket botu kurma seçeneğini
yalnız yönetici görür. Belgeyi herkese kapatma ve silme, botu silme düğmeleri bot düzenleme
sayfasındadır ve onay ister. Paylaşılan bot, alıcının listesinde "Seninle paylaşılanlar" altında gönderenin adıyla
durur; açılana kadar yanında nokta vardır.

Marketplace'te şirket botları ile yöneticinin onayladığı kişisel botlar durur; alan kendi kopyasını
alır. Botun sayfasındaki "Marketplace'e koy" botun o anki halini onaya gönderir; bot sonradan
değişirse yayındaki hal, yenisi önerilip onaylanana kadar kalır. Belge izni kimseye geçmez: herkes
yalnız zaten görebildiği belgeleri görür. Kurallar `src/bot/marketplace.py`, ekranlar
`frontend/src/MarketScreen.tsx`, ekranda görünen ad `frontend/src/turkish.ts` içindedir.

Cevabın altındaki kaynağa basınca belgenin o yeri sağda açılır. PDF'te önce sayfanın resmi görünür;
dayanılan cümle resmin üstünde işaretlidir. Metin katmanı olmayan sayfa işaretsiz açılır. Resme basınca büyür, üstteki düğme okunmuş metne geçer. Resim dosyanın saklanan
aslından o an üretilir, tarayıcıda saklanmaz. Excel ve Word okunmuş metin ya da tablo olarak açılır.

Renk ve ölçüler `style.css` başındaki tek blokta durur. Yazı tipi ve ikonların lisansları
`static/licenses.txt` içindedir.

Mikrofon düğmesi dikte içindir: söylenen yazıya döner, düzeltilip gönderilir. "Sesli konuş" ise soruyu
dinler, cevabı ekrana yazar ve yalnız ekrandaki cümleleri okur. Yalnız sayfanın resminden okunan sayı
sesli okunmaz, "Değer ekranda gösteriliyor" denir. Söz bitince ya da bota dokununca soru gider;
"kapat" demek, Esc ya da çarpı konuşmayı bitirir. Bot konuşurken mikrofon dinlenmez. İkisi de
`OPENROUTER_API_KEY` ister; ses kaydı veri saklamayan sağlayıcıya gider.

Fotoğraf düğmesi etiket, föy ya da makine ekranındaki yazıyı soru kutusuna getirir; soran kişi düzeltip
gönderir, cevap yine belgelerden gelir. Fotoğraf tarayıcıda küçültülür, konum bilgisi düşer, sunucuda
saklanmaz. Fotoğrafta görünen kusuru yorumlamaz. Kod: `src/bot/photo.py`, `frontend/src/photo.ts`.
