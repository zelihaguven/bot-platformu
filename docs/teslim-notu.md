# Teslim notu

Bu platformu devralacak ekip için: ne çalışıyor, ne denenmedi, Entra ile giriş nasıl eklenir.
Kurulum ve komutlar [README](../README.md) içindedir, burada tekrarlanmaz.

## Ne yapar

Bot, bir ad ve talimattan oluşur; istenirse belge ve sözlük eklenir. Bot yalnız cevap verir: kısa ve
kaynağıyla. Belgede cevap yoksa "Belgelerde bulamadım" der. Hiç belge bağlanmamış bot genel bilgiyle
cevap verir ve bunu yazar. Bot soru ve cevapları kaydetmez; kayıt istenirse ekip `answering.answer`
çağrısının çevresine ekler.

Bot bir önceki soruyu hatırlar ("peki 40 beden?"). Önceki soru ve cevap yeni soruyla birlikte
gider, sunucuda saklanmaz; sayfa yenilenince unutulur. Önceki cevap kaynak sayılmaz.

Eski sohbet yalnız o tarayıcıda şifresiz durur: kişi ve bot başına son 30 soru, silme düğmesiyle.
Yalnız gösterilir, yeni soruyla gitmez. Bilgisayar hesabını paylaşan kişiler birbirinin sohbetini
görebilir. Bota erişim bitince sohbeti sonraki açılışta silinir; belgeye erişim bitince eski cevap
kalır ama kaynağı açılmaz.

Ana ekranda bot seçmeden sorulan sorunun botunu arama bulur (`routing.py`): kişinin kullanabildiği
botların, görebildiği belgelerinde aranır, en yakın parçanın botu seçilir, iki bot yakınsa kişiye sorulur.
Belgesiz bot böyle bulunmaz; onu bir modele seçtirmek denenmedi.

## Durum

| Parça | Ne kadar kanıtlandı |
|---|---|
| İzinli arama ve ortak sözlük | Gerçek belgelerle ölçüldü: 23 sorunun 20'sinde doğru sayfa ilk 3'te |
| PDF, Excel, Word yükleme | Gerçek PDF'lerle, örnek Excel ve Word dosyalarıyla denendi |
| Soru ekranı, bot kurma ve paylaşma, kaynağı sayfa resminde gösterme | Çalışıyor |
| Bot kopyalama ve belge izinleri | Testlerle ve ekranda denendi |
| Marketplace | Testlerle denendi |
| Eski veritabanını güncelleme (`bot.update`) | Tabloların her eski haliyle denendi, Windows'ta iki kez çalıştı |
| Cevap akışı, resim sayfası okuma | Gerçek modelle ölçüldü: cevabı bilinen 23 sorunun 22'si doğru, belgelerde olmayan 5 sorunun 5'ine "bulamadım" dedi. İstem sonradan iki kez değişti, o hali 5-8 soruyla denendi |
| Fotoğraftan yazı okuma, ses, sesli konuşma | Gerçek modelle, örnek belgelerle ve yapay sesle denendi |
| `compose.yml` | Veritabanı ve ekran Linux'ta denendi: örnek veri, soru ve belge yükleme çalıştı |

Model ya da istem değişince soru listesi `python -m bot.measuring` ile yeniden ölçülür. Yeterli
sayılması için cevabı bilinen 23 soruda en az 16 doğru olmalı. "Doğrulanamadı" yalnız kaynağında
okunamayan yer olan cevapta çıktığı için yanlış satırdan gelen cevap uyarı taşımaz; cevap değiştikçe
yanlışlar elle okunmalıdır. Hakem (cevaba bakan ikinci model) hiç denenmedi: en az 2 yanlışı
durduruyorsa ve durdurduğu yanlış, gizlediği doğrudan fazlaysa kalır; ölçüm sonunda yazar. Aynı özet,
bulunamayan cevapların nerede kaybolduğunu ve hakemin ne kadar beklettiğini de sayar.

## Bozulmaması gereken kurallar

- **İzin aramada uygulanır.** Kişinin göremediği parça modele hiç gitmez. Arama, kaynak paneli ve
  sayfa resmi aynı SQL işlevinden geçer: `searchable_documents(kişi, bot)`.
- **Değiştirme yetkisi tek yerdedir:** `manages(kişi, sahip)`. Sahibi boş olan bot ve belge şirketindir,
  onu yönetici görür ve değiştirir. Kişilerin belgeleri, izni yoksa yöneticiye de
  kapalıdır; yalnız sahibi botuyla marketplace'e önerince, öneri beklerken açılır.
- **Belge kopyalanmaz.** Bot kopyaları aynı belgeye bağlanır; belge yenilenir, kapatılır ya da
  silinirse hepsinde değişir.
- **Model isteği yalnız veri saklamayan sağlayıcıya gider.** Seçim `model.OpenRouterClient` içindedir;
  uygun sağlayıcı yoksa istek gönderilmez.
- **Her cümle kaynağıyla gösterilir, içeriği denetlenmez.** Alıntı ve sayıyı kaynakla karşılaştıran
  kod, gerçek modelle ölçülünce doğru cevapların çoğunu da gizlediği için şimdilik kaldırıldı (git
  geçmişinde `verifying.py`, `cell_bond.py`). Yerine hakem, yani cevaba bakan ikinci bir model
  gelebilir; `bot.measuring` hakemin etkisini ölçer.
- **Sorulan ürün kodu kaynakta yazmıyorsa cevap uyarıyla gösterilir.**
- **Modele ulaşılamazsa bulunan yerler yine gösterilir.** O sırada yalnız kelimeyle aranır.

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

## Marketplace

Kişinin kendine bot aldığı yerdir ve iki tür bot gösterir: kullanabildiği şirket botları ve
kişilerin önerip yöneticinin onayladığı botlar. İkisinden de kopya alınır. Kod:
`src/bot/marketplace.py`.

- **İlan, botun önerildiği andaki halidir.** Sahibi botunu değiştirince ilan değişmez; yeniden önerir,
  onaylanınca eskisinin yerine geçer. Böylece onaylanmamış metin yayılmaz.
- **Yeniden öneri yeni kayıttır.** Yönetici bir öneriyi incelerken sahibi yenisini yollarsa eski
  sayfadan verilen onay geçmez.
- **İlan kimseye belge izni vermez.** Öneren, belgeler de gelsin mi diye seçer. Bakan da alan da yalnız
  zaten görebildiği belgeleri görür; göremediği kaç belgenin gelmediği yazar, adları yazmaz. Bu, bir kişiyle paylaşmaktan farklıdır: orada alıcı izin de alır.
- **Yönetici önerilen belgeleri açar.** Öneri beklerken önerenin özel belgeleri de yöneticiye
  açılır, sonuçlanınca kapanır. Başkasının önerene açtığı özel belge gösterilmez. Kişisel
  belgelerin denetimi böylece paylaşınca başlar; ekip başka bir yol seçerse kural
  `marketplace.py` içindeki `_REVIEWED` satırlarıdır.
- **Kaldırma:** öneren ya da yönetici kaldırır, alınmış kopyalar kalır.

## Bilinen sınırlar

- PDF'te çizgisiz tablo fark edilmez; o sayfa düz metin gibi okunur ve sütunları karışabilir.
- Word ve Excel içine yapıştırılmış resimler okunmaz, yalnız yüklemede haber verilir.
- Aynı anda okunan sayfa sayısı (6) tahmindir, servisin sınırına göre ayarlanmalıdır.
- Vektör indeksi yoktur. 100 bin parçada 20 belgeli bot 0,03 saniyede, bütün belgelere bağlı bot
  yaklaşık 2 saniyede arar.
- Yüklenen dosyalar arkada, sırayla birer birer okunur (`uploads.py`). GPU'suz, 2 işlemcili
  container'da 44 sayfalık bir kılavuz 89 saniye sürdü.
- Ekranın container'ında `pg_dump` yoktur: `bot.update` orada yedek alamaz, bilgisayardan çalıştırılır.
- Aynı konuda farklı belgeler farklı şey söyleyebilir; cevap bu yüzden belgenin adını gösterir.
