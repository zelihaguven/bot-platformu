# Teslim notu

Bu platformu devralacak ekip için: ne çalışıyor, ne denenmedi, girişle marketplace nasıl eklenir.
Kurulum ve komutlar [README](../README.md) içindedir, burada tekrarlanmaz.

## Ne yapar

Bot, bir ad ve talimattan oluşur; istenirse belge ve sözlük eklenir. Bot yalnız cevap verir: kısa ve
kaynağıyla. Belgede cevap yoksa "Belgelerde bulamadım" der. Hiç belge bağlanmamış bot genel bilgiyle
cevap verir ve bunu yazar. Bot soru ve cevapları kaydetmez; kayıt istenirse ekip `answering.answer`
çağrısının çevresine ekler.

## Durum

| Parça | Ne kadar kanıtlandı |
|---|---|
| İzinli arama ve ortak sözlük | Gerçek belgelerle ölçüldü: 23 sorunun 20'sinde doğru sayfa ilk 3'te |
| PDF, Excel, Word yükleme | Gerçek PDF'lerle, örnek Excel ve Word dosyalarıyla denendi |
| Soru ekranı, bot kurma ve paylaşma, kaynağı sayfa resminde gösterme | Çalışıyor |
| Bot kopyalama ve belge izinleri | Testlerle ve ekranda denendi |
| Cevap akışı, resim sayfası okuma, ses, ölçüm betiği | **Gerçek modelle denenmedi**, yalnız hazır cevaplarla |
| `compose.yml` | Hiç çalıştırılmadı |

Gerçek model bağlanınca sıra: modelin veri saklamadığını doğrula, birkaç resim sayfasını oku ve
ölçüleri elle karşılaştır, soru listesini `python -m bot.measuring` ile ölç. Hakem en fazla bir yanlışı
durduruyorsa çıkarılır.

## Bozulmaması gereken kurallar

- **İzin aramada uygulanır.** Kişinin göremediği parça modele hiç gitmez. Arama, kaynak paneli ve
  sayfa resmi aynı SQL işlevinden geçer: `searchable_documents(kişi, bot)`.
- **Değiştirme yetkisi tek yerdedir:** `manages(kişi, sahip)`. Sahibi boş olan bot ve belge şirketindir,
  onu yönetici değiştirir.
- **Belge kopyalanmaz.** Bot kopyaları aynı belgeye bağlanır; belge yenilenir, kapatılır ya da
  silinirse hepsinde değişir.
- **Model isteği yalnız veri saklamayan sağlayıcıya gider.** Seçim `model.OpenRouterClient` içindedir;
  uygun sağlayıcı yoksa istek gönderilmez.
- **Kaynakta olmayan cümle gösterilmez.** Alıntısı kaynakta ya da sayısı alıntıda bulunmayan cümle
  gizlenir.

## Sunucuya almadan önce

Bugün ekran yalnız çalıştığı bilgisayardan açılır ve kişi listeden seçilir. **Giriş eklenmeden ağa
açılmamalıdır:** isteyen herkes başka birinin yerine geçebilir.

- `web/app.py` içindeki `HOST` ve izinli adresler sunucunun adına göre değişir.
- HTTPS gerekir: tarayıcılar mikrofonu güvenli olmayan adreste açmaz.
- Sunucunun OpenRouter'a dışarı çıkış izni olmalıdır.
- Belge asılları veritabanındadır; veritabanının yedeği belgelerin de yedeğidir.

## Tasarım: Entra ile giriş

Yazılmadı. Tablolar buna göre ayrıldı, arama ve izin kodu değişmez.

1. **Kişi kaydı.** `users` tablosuna `entra_tid` ve `entra_oid` eklenir, ikisi birlikte tekildir. Kişi
   bunlarla tanınır; ad ve e-posta değişebildiği için yetkide kullanılmaz
   ([Microsoft](https://learn.microsoft.com/en-us/entra/identity-platform/access-token-claims-reference)).
2. **Giriş.** Microsoft'un Python kitaplığı MSAL ile yapılır: `initiate_auth_code_flow` ve
   `acquire_token_by_auth_code_flow`
   ([belge](https://msal-python.readthedocs.io/)). Girişten sonra kişi kaydı oluşur ya da güncellenir,
   tarayıcıya oturum çerezi verilir.
3. **Kişi oturumdan okunur.** Bugün bütün adresler kişiyi `user` alanından alıyor. `web/app.py` ve
   `web/building.py` içindeki bu alanların hepsi kalkar, yerine oturumdaki kişi gelir. Biri unutulursa
   başkasının yerine geçilebilir; testi yazılmalıdır.
4. **Yönetici.** Entra'da bir uygulama rolü açılır. Rol, giriş bilgisindeki `roles` alanında gelir
   ([Microsoft](https://learn.microsoft.com/en-us/entra/identity-platform/howto-add-app-roles-in-apps))
   ve `users.is_admin` her girişte buna göre yazılır.
5. **Departman.** `users.department` her girişte güncellenir. Departmanın giriş bilgisine eklenmesini
   Entra yöneticisi ayarlar
   ([Microsoft](https://learn.microsoft.com/en-us/entra/identity-platform/reference-claims-customization)).
   Adlar botlarda ve belgelerde yazılanla birebir aynı olmalıdır.

Dikkat: `web/app.py` başka siteden gelen POST isteklerini reddeder. MSAL'ın `form_post` seçeneği
kullanılırsa Microsoft'tan dönüş de böyle bir istektir; yalnız dönüş adresine izin verilmelidir.

Ekipten gerekenler: uygulama kaydı, dönüş adresi, yönetici rolüne atanacak kişiler, departman bilgisi.

## Tasarım: marketplace

Yazılmadı. Kişinin kendine bot aldığı sayfadır ve iki tür bot gösterir:

- **Şirket botları.** Zaten var: kişi doğrudan kullanır ya da `sharing.take_copy` ile kopyasını alır.
- **Kişilerin önerdiği botlar.** Sahibi önerir, yönetici onaylar, isteyen kopyasını alır.

Öneri, botun o anki halinin ayrı bir kaydı olmalıdır. Canlı bota bağlanırsa sahibi onaydan sonra
talimatı değiştirebilir ve onaylanmamış metin yayılır.

```sql
bot_templates(id, name, instructions, icon, glossary, description,
              submitted_by, approved_by, approved_at)   -- approved_at boşsa onay bekliyor
template_documents(template_id, document_id)            -- boşsa belgesiz önerilmiştir
```

İşlevler: `submit(kişi, bot, belgeler)`, `approve(yönetici, şablon)`, `take_template(kişi, şablon)`.
Sonuncusu `take_copy` gibi kişiye ait yeni bir bot açar.

**Belgeler (karar, 22 Aralık):** öneren, belgeler de gelsin mi diye seçer. Gelsin derse belgeyi yalnız
yetkisi olanlar görür.

- Marketplace kimseye yeni belge izni vermez. Botu alanın kopyasına yalnız zaten görebildiği belgeler
  bağlanır. Bu, bir kişiyle paylaşmaktan farklıdır: orada alıcı izin de alır.
- Öneri ekranı her belgenin adını ve kimin görebildiğini yazar. Sahibi isterse belgeyi önce şirkete
  açar.
- Botu alan, göremediği belgelerin adını ya da sayısını görmez.

## Bilinen sınırlar

- Word ve Excel içine yapıştırılmış resimler okunmaz, yalnız yüklemede haber verilir.
- Aynı anda okunan sayfa sayısı (6) tahmindir, servisin sınırına göre ayarlanmalıdır.
- Vektör indeksi yoktur. 100 bin parçada 20 belgeli bot 0,03 saniyede, bütün belgelere bağlı bot
  yaklaşık 2 saniyede arar.
- Büyük belge yüklemesi, sayfa açık beklerken yapılır; arka plan kuyruğu yoktur.
- Aynı konuda farklı belgeler farklı şey söyleyebilir; cevap bu yüzden belgenin adını gösterir.
