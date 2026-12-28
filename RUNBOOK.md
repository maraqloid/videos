# Maraqloid — günlük video üretim talimatı

Bu depo @maraqloid (YouTube Shorts + Instagram Reels) için günlük videoları ve onları üreten kodu tutar.

## Klasörler
- `engine/engine.py` — JSON senaryo → 1080x1920, 30 fps MP4 (Azerbaycanca seslendirme + altyazı + müzik).
- `engine/tts_gemini.py` — ana seslendirme: Google AI Studio / Gemini TTS.
- `engine/tts_espeak.py` — yedek (robotik) ses; Gemini ve ElevenLabs çalışmazsa kullanılır.
- `specs/YYYY-MM-DD-konu.json` — her videonun senaryosu.
- `videos/YYYY-MM-DD-konu.mp4` — yayınlanan videolar (Buffer buradan indirir).
- `topics.md` — işlenmiş konular. Aynı konuyu tekrar kullanma.

## Senaryo formatı
```json
{"title": "...", "series": "Əslində?", "palette": [[r,g,b],[r,g,b]],
 "scenes": [{"text": "Seslendirilen ve altyazı olan cümle.", "emoji": ["🐙","❤️"], "big": "3 ÜRƏK",
             "palette": [[r,g,b],[r,g,b]]}]}
```

## Görünüm: "native" tarz (VARSAYILAN, 22 Ara 2026'dan itibaren)
Kullanıcı kararı: videolar izlenmiyor → büyük fakt sayfalarının (Factsdailyy ~14M takipçi, Reels ort. ~2,2M; Zack D. Films 26M'ye varan Reels; Explain, Upworthy) tarzına geçildi. Bu sayfaların ortak noktaları: şablon/logo görünümü yok, tam parlak ve çarpıcı tek görüntü, ilk karede okunan TEK cümlelik beyaz kutulu iddia metni, büyük "creator" altyazı, konuşma 0. saniyede, "göster, anlatma" (izleyici iddiayı görüntüde görür).
- Spec'in en üstüne `"style": "native"`, `"hook"` ve `"hook_emoji"` yaz. Bu artık HER videoda zorunlu (eski şablon görünümü yalnızca `style` yazılmazsa çıkar).
- `"hook"`: Instagram'ın beyaz kutulu yazısı gibi videonun başından sonuna üstte sabit duran tek cümle (≤ ~50 karakter, cümle düzeni, BÜYÜK HARF DEĞİL). Sessiz izleyen bile bu cümleyle durmalı: somut iddia/sayı + merak ("Filmdə Hedviqi əslində erkək bayquşlar oynayıb", "Səhraların yalnız 20%-i qumdur"). `hook_emoji` tek bir yüz/konu emojisi (😳 🦉 🤯).
- Native tarzda MARAQLOID başlığı, seri rozeti, sarı `big` başlık ve 3D metin ÇIKMAZ; `big`/`model3d` yazma (gerekirse `big_native: true`). Seri yine spec'e ve açıklamadaki hashtag'e yazılır.
- 5–6 kısa sahne (sahne başına 1 cümle, ~5–9 kelime, ~2–3 sn) → her 2–3 sn'de görüntü değişir; toplam 14–18 sn.
- Görüntüleri Pixabay API ile önizleyip `pixabay_id` ile elle seç (thumbnail ızgarası çıkar, bak). İlk sahne: en komik/çarpıcı yakın çekim (göz, hareket, yüz). Yapay zekâ görünümlü (fazla kusursuz, dikey poster gibi) klipleri alma.
- Anlatım hikâye gibi: iddia → "Problem budur:/Səbəb:" → kanıt → en şaşırtıcı son bilgi. **Videonun sonunda izleyiciye SORU SORMA, yorum/abunə/paylaşım çağrısı YAPMA** (kullanıcı kararı 22 Ara: etkileşim avcılığı gibi görünüyor, 58 gönderide 0 yorum). Son cümle güçlü bir kapanış ya da ilk cümleye bağlanan döngüdür.
- Sessiz önizleme ile düzeni kontrol et (`engine.py preview`), sonra sesli render.
- Instagram'da trend müzik eklemek için Buffer `search_instagram_audio` + `metadata.instagram.audio` (audioVolume ~15, videoVolume 100) kullanılabilir; ŞU AN kanal Facebook Login ile bağlı olmadığı için hata veriyor. Hata verirse müziksiz gönder.

## Tam 3D sahneler (Blender, teknoloji / mühendislik / uzay konuları)
Kullanıcı kararı (22 Ara 2026): teknoloji ve benzeri konularda gerçekçi, tam 3D animasyon. Ücretsiz yol: Blender (bpy) + Cycles, CPU'da.
- Kurulum (her oturumda bir kez, ~430 MB): `pip install --break-system-packages -q bpy` (Python 3.13 → bpy 5.3). Kontrol: `python3 -c "import bpy"`.
- Sahneye `"b3d": {"template": "<şablon>", "shot": "<çekim>"}` yaz. Motor o sahneyi Blender'da 540x960/24 fps render edip 1080x1920'ye büyütür ve görüntü olarak kullanır (önbellek: `<çıktı>_work/b3d_*`). `query` yedek olarak kalsın.
- Mevcut şablonlar (`engine/b3d/`):
  - `chip` — devre kartı + işlemci. Çekimler: `flyin` (karta yaklaşma), `reveal` (ısı kapağı kalkar, çekirdek görünür), `die` (çekirdeğin logic bloklarına yakın çekim, parlayan aralıklar), `pulses` (yollarda akan elektrik sinyalleri), `pullback` (yukarı uzaklaşma).
  - `planets` — gerçek dokulu gezegenler + yıldız alanı (dokular `engine/assets/planets`, Solar System Scope CC BY 4.0 → açıklamaya kredi yaz). Çekimler: `neptune` (yakın plan, yavaş dönüş), `crescent` (arkadan aydınlatılmış hilal), `jupiter` (Jüpiter + 4 Galile uydusu + uzakta mavi nokta), `dot` (Jüpiter'in yanından uzaktaki noktaya uçuş), `telescope` (eski pirinç teleskop, gece), `pullback` (gezegenden uzaklaşma). Kare başına ~7–19 sn (en yavaşı `crescent`); 18 sn'lik video ≈ 95 dk → render'ı en geç 09:30'da başlat.
- Süre: kare başına ~5–6 sn (2 çekirdek). 14 sn'lik tam 3D video ≈ 30–35 dk. Render'ı arka planda (nohup) başlat, 10 dk'lık aralarla kontrol et. Önce sessiz `preview` yerine tek kare test: `python3 engine/b3d/chip.py <çekim> 1 /tmp/x`.
- Işık haritaları `engine/b3d/hdr/` (Poly Haven, CC0; kredi gerekmez).
- Model indirme siteleri bu ortamdan kapalı: şablonlar tamamen koddan (prosedürel) kurulur. Geometrik konular (çip, dişli, motor, gezegen, molekül, bina) iyi çıkar; insan/hayvan/karakter çıkmaz → o konularda gerçek video kullan.
- Uygun teknoloji konusu varsa şablonu olan bir konu seç; yeni şablon gerekiyorsa `engine/b3d/chip.py` yapısını örnek alarak yeni bir şablon yaz (aynı argümanlar: `<çekim> <kare> <klasör>`), tek kare testlerle bak, sonra kullan.

## Gerçek görüntüler (Pixabay / NASA / Wikimedia Commons)
Her sahneye `"query"` alanı ekle: o sahnede anlatılanı birebir gösteren, İngilizce, somut ve görsel bir arama ifadesi (2–4 kelime).
- Sorgunun **ilk kelimesi ana konu** olmalı (motor, etiketlerinde bu kelime geçmeyen görüntüleri eler). Yeşil perde, animasyon ve yapay zekâ ile üretilmiş klipler otomatik elenir.
- İyi: `"mud volcano eruption"`, `"octopus swimming"`, `"venus planet"`, `"baku old city"`. Kötü: `"interesting fact"`, `"history"`, `"amazing"`.
- Belirli, önizlenip seçilmiş bir Pixabay klibi için sahneye `"pixabay_id": <id>` ve isteğe bağlı `"offset": <sn>` ekle (ör. şimşek gibi anlık olaylarda parlak anı yakalamak için). `query` yedek olarak kalır.
- **Önce video:** Motor önce tüm kaynaklarda etiketi tam eşleşen videoyu, sonra daha gevşek eşleşen videoyu arar; fotoğrafa (yavaş yakınlaşma efektiyle) ancak hiç uygun video yoksa düşer. Hedef: sahnelerin en az 4/5'i video. Sadece fotoğraf istersen `"media": "photo"` ekle (ör. tarihi kişi, harita, belirli bir yapı).
- **Kaynaklar:** Pixabay (genel stok), NASA Görüntü ve Video Kütüphanesi (uzay, Dünya'nın uzaydan görüntüsü, roketler; kamu malı) ve Wikimedia Commons (belirli yerler, olaylar, tarihi kayıtlar; yalnızca kamu malı / CC0 / CC BY, "SA" lisanslar elenir). Bir sahnede belirli bir kaynağı öne almak için `"source": "nasa"` ya da `"source": "wikimedia"` ekle (ör. Mars sahnesi → nasa; Bakü Alov Qüllələri → wikimedia).
- **Kaynak gösterme:** Render çıktısındaki `"credits"` listesi boş değilse (CC BY klipler), bu satırları YouTube ve Instagram açıklamasının sonuna "Görüntü: ..." diye ekle. Lisans gereği zorunlu.
- `query` verilmeyen ya da hiçbir görüntü bulunamayan sahne eski emoji tarzına döner. Yorum sorusu sahnesi için de bir `query` ver (ör. konuyla ilgili genel bir çekim).
- `emoji` alanını yine de doldur (yedek olarak kullanılır).
- Render çıktısındaki `"real_media_scenes"` değeri en az sahnelerin çoğunluğu, `"video_scenes"` ideal olarak sahnelerin 4/5'i olmalı. Fotoğrafa düşen sahnenin sorgusunu daha genel/hareketli bir çekime çevirip (ör. "polar bear walking snow") ya da `source` ekleyip yeniden dene. Log'da `lookup failed` görürsen sorgu kelimelerini değiştir.
- **Görüntü doğruluğu:** Render sonrası her sahneden bir kare çıkarıp bak. Görüntü anlatılanla örtüşmüyorsa (ör. palçıq vulkanı yerine lav püskürten volkan, Venera yerine Ay) sorguyu değiştir ve yeniden render et. Yanlış ya da yanıltıcı görüntü kullanma; tanınabilir kişileri, anlatılan olayla ilgisiz bir bağlamda gösterme.

## 3D animasyon (her videoda en az 1–2 sahne)
Motor GPU olmadan sinematik, fiziksel tabanlı (PBR) 3D çizer (`engine/three_d.py` + `engine/r3d.c`; ilk çalıştırmada gcc ile derlenir): gerçek gezegen dokuları, stüdyo yansımaları, gölgeler, bloom ve film tonlaması. Görünüm "profesyonel yayın" tarzında olmalı; çizgi film/oyuncak görünümü YOK.

Bir sahneye 3D nesne koymak için `"model3d"` ekle. Görüntü (video) varsa nesne onun üstünde, arkasında hafif karartmayla durur; yoksa otomatik sinematik zemin (gezegen/atom → uzay, diğerleri → koyu stüdyo) kullanılır:
```json
"model3d": {"type": "planet", "kind": "earth"}
```
- `text` → metal 3D rakam/kelime: `{"type": "text", "text": "8848 M", "material": "gold"}` (`gold`, `silver`, `chrome`, `copper`, `white`, `dark`). Kancadaki çarpıcı sayı için ilk tercih; en fazla ~10 karakter.
- `planet` → `kind`: earth, moon, sun, mars, jupiter, saturn, venus, neptune, mercury, uranus. `"turn"` (derece) gezegenin hangi yüzünün göründüğünü değiştirir. Dünya varsayılan olarak Kafkasya/Orta Doğu tarafını gösterir.
- `dna`, `atom`, `gem` (elmas), `obj` (`"path"` + `"material"` ile kendi .obj modelin).
- İsteğe bağlı: `"size"` (px, varsayılan 700), `"x"`, `"y"` (merkez, varsayılan 540 / 830), `"spin"`, `"sway"`, `"tilt"`, `"scrim"` (görüntü üstünde karartma 0–255, varsayılan 150). Sahneye `"bg3d": "space"|"studio"` ile zemin seçilebilir.
- `emoji` tipi (şişkin 3D emoji) oyuncak gibi görünür, KULLANMA.

Kurallar (yalnızca eski tarz; native tarzda 3D kullanma): Her videoda 1–2 sahneye `model3d` koy, tercihen ana sayının ya da ana nesnenin geçtiği sahne. 3D sahnede `big` kısa tut (sayı zaten 3D'de görünüyorsa `big` farklı bir şey söylesin). Yüzlerin ya da önemli bir görüntünün üstüne gelmesin. Gezegen kullanınca render çıktısındaki `credits` satırını (Solar System Scope, CC BY 4.0) açıklamaya ekle; Dünya dokusu NASA'dır, kredi gerekmez.
Sessiz önizleme (TTS kotası harcamaz): `python3 engine/engine.py preview specs/<dosya>.json /tmp/render/<dosya>-onizleme.mp4`
3D'yi kapatmak için `MQ_3D=0`.

## Kısaltmalar ve yabancı adlar (seslendirme / altyazı)
Seslendirmenin yanlış okuyabileceği kısaltma ve yabancı adları `text` içinde okunuşuyla, tek parça (tireyle) yaz ve spec'in en üstüne `display_map` ekle; altyazıda doğru yazım görünür:
```json
"display_map": {"Ci-Ti-Ey-altı": "GTA 6", "Vays-Siti": "VICE CITY", "Nasa": "NASA"}
```
Değerleri BÜYÜK HARFLE yaz (Latin I/İ karışmasın). Telif hakkıyla korunan oyun/film görüntüsü, logo veya fragman kullanma; Pixabay'den konuyu çağrıştıran genel görüntüler kullan.

## Kullanıcının verdiği görseller
Bir sahneye kullanıcının yüklediği bir görseli koymak için `"image": "/yerel/yol.jpg"` kullan (Pixabay araması yapılmaz). `"focus_x"` (0–1) dikey kırpmanın yatay merkezini, `"big_y"` (piksel, varsayılan 340) büyük başlığın yüksekliğini ayarlar. Yüzler üstteyse başlığı `"big_y": 1110` ile altyazının üstüne indir. Telifli görselleri herkese açık depoya koyma; yalnızca bitmiş video yüklenir.

## Erişim ve etkileşim kuralları (her videoda uygula)
Shorts/Reels algoritması önce "izlendi mi, geçildi mi"ye, sonra izlenme oranına bakar. Her şey buna göre:

1. **İlk saniye kanca:** İlk sahnenin `query`'si videonun EN HAREKETLİ, en çarpıcı çekimi olsun (motor ilk 0,5 sn'de hızlı yakınlaşma ve vuruş sesi ekler, ses 0. saniyede başlar). 1. sahnenin cümlesi doğrudan en şaşırtıcı bilgiyle başlar (en fazla ~8 kelime). "Bilirdinizmi?", "Salam", "Bu gün" gibi dolgu girişler YASAK. Native tarzda ilk karedeki `hook` kutusu kancayı yazıyla verir (sessiz izleyen de anlar).
2. **Kısa ve tek fikir:** native tarzda 5–6 kısa sahne (bkz. yukarı), toplam 14–18 sn (ses 1.25x). İzleyicilerimiz ortalama 5–8 sn'de çıkıyor; kısa video daha yüksek izlenme oranı = daha çok dağıtım. Sahne metinleri kısa (sahne başına ~8–14 kelime). Tek bir konu; her sahne bir öncekinden daha şaşırtıcı ya da somut olsun. Gereksiz tekrar cümlesi yok.
3. **Merak boşluğu:** Mümkünse 1. ya da 2. sahnede açık bir soru bırak, cevabı sonda ver ("Ama asıl ilginci başka..." gibi). Vaat ettiğini mutlaka ver, yanıltıcı kanca yok.
4. **Seri:** Her videonun spec'ine bir `"series"` yaz; üstte sarı rozet olarak görünür ve kanalı tanınır kılar. Sabit seriler: `"Əslində?"` (inkâr + gerçek kancası: "X əslində Y deyil!"), `"Gündəm"` (trends.md'den gelen güncel konu), `"Azərbaycan"` (yerel konu), `"Bunu bilirdin?"` (diğer şaşırtıcı faktlar). Seri adını YouTube başlığının sonuna değil, açıklamaya hashtag olarak ekle: #ƏslindəSeriyası, #Gündəm, #AzərbaycanFaktları, #BunuBilirdin.
5. **Ayrı "abunə ol" sahnesi YOK, videoda soru/çağrı YOK:** Son sahne = en şaşırtıcı son bilgi ya da güçlü bir kapanış cümlesi. "Sən bunu bilirdin?", "Şərhdə yaz", "Sənin fikrin nədir?" gibi soru ve çağrılar videoda KULLANILMAZ (kullanıcı kararı 22 Ara 2026).
5. **Senkron:** Senaryoda üç nokta (...) ve uzun dramatik duraklamalar kullanma; motor uzun sessizlikleri zaten kısaltır.
6. **Döngü (loop):** Son cümle doğal olarak ilk cümleye bağlanacak şekilde yaz, böylece video başa döndüğünde akış kopmaz (tekrar izlenme sayısını artırır). AMA son cümle kendi başına **tam ve anlamlı** olmalı: "Amma unutma:", "Axı...", "Çünki" gibi yarım kalan, devamı gelmeyen bir ifadeyle BİTİRME (izleyici videoyu eksik sanıyor). Render sonrası timing.json'daki son chunk'ı okuyup cümlenin tamamlandığını kontrol et.
7. **Konu seçimi:** Geniş kitlenin "vay!" diyeceği, gündelik hayata dokunan konular. Haftada 1–2 kez Azerbaycan'a özgü bir konu (tarih, coğrafya, doğa, bilim insanları, rekorlar). Yerel açı hem yeni bilgi sunar hem de yerel kitlenin paylaşımını artırır.
8. Dil: Azerbaycan Türkçesi (Latin alfabesi), doğru dilbilgisi, konuşma dili gibi akıcı. Sayıları seslendirme metninde yazıyla yaz ("iki yüz qırx üç"); `big` alanında rakam kullanılabilir.
9. `big` en fazla ~16 karakter, BÜYÜK HARF (Azerbaycanca İ/I kurallarıyla).
10. `emoji`: ilk emoji büyük ana görsel, diğerleri etrafında döner. Üzerinde yazı olan emojileri kullanma (📅 "July 17" gösterir; 🆒 🆕 gibi İngilizce yazılılar da olmaz).
11. Doğruluk şart: yalnızca iyi bilinen, doğrulanabilir bilgiler. Emin değilsen web'de doğrula; şüpheli "internet efsanelerini" kullanma.

## Üretim
```bash
pip install --break-system-packages -q espeakng-loader numpy pillow cairosvg opencv-python-headless
MQ_GEMINI_KEY=<gemini-anahtar> MQ_PIXABAY_KEY=<anahtar> \
  python3 engine/engine.py specs/<dosya>.json /tmp/render/<dosya>.mp4
```
Ses: Google AI Studio / Gemini TTS (`engine/tts_gemini.py`, ücretsiz katman). Ücretsiz katmanda günlük istek sınırı çok düşük (~10/gün): motor tüm metni TEK istekte seslendirir, sahnelere duraklamalardan böler ve sesi `<çıktı>_work/tts_cache/` içinde saklar. Kota harcamamak için aynı videoyu yeniden render ederken aynı çıktı yolunu kullan; metni değiştirmeden gereksiz yeniden render yapma. İsteğe bağlı: `MQ_GEMINI_VOICE` (varsayılan Charon), `MQ_GEMINI_SPEED` (varsayılan 1.25), `MQ_GEMINI_STYLE`, `MQ_GEMINI_MODEL` (varsayılan gemini-3.1-flash-tts-preview).
Gemini hata verirse (kota/ağ) motor kendiliğinden ElevenLabs'e (MQ_ELEVEN_KEY verildiyse) ya da edge-tts/espeak'e düşer; log'da `gemini failed` yazar. `MQ_TTS=elevenlabs` ile ElevenLabs zorlanabilir.
Çıktı JSON'unda `"tts": ["gemini"]` (ya da yedek olarak `["elevenlabs"]`) olmalı. `espeak` çıktıysa (robotik ses) YAYINLAMA; kullanıcıya bildir.
Render ~4 dk sürer; arka planda çalıştırıp bitmesini bekle.
Emojiler vektör Noto setinden (npm @svgmoji/noto, ilk çalıştırmada indirilir) keskin çizilir. Log'da `WARNING: no vector emoji` görürsen o emojiyi başka bir emojiyle değiştirip yeniden render et (düşük çözünürlüklü görünür).

## Yayın (Buffer)
- Organizasyon: "My organization" `6af8c4c7bfa2116d7effa63d`
- YouTube kanalı: `6af8cd6f62b70b94b03324c1` — metadata.youtube: title (≤100 karakter, sonunda `#shorts`), categoryId "27", privacy "public", madeForKids false
- Instagram: `6af8d23a62b70b94b0336e70` — metadata.instagram: type "reel", shouldShareToFeed true
- schedulingType "automatic", mode "customScheduled", dueAt `YYYY-MM-DDT12:00:00+04:00` (Bakü)
- Video URL: `https://raw.githubusercontent.com/maraqloid/videos/main/videos/<dosya>.mp4`
- Açıklamalarda "her gün 12:00" gibi saat/periyot ifadesi KULLANMA.

## Başlık ve açıklama (arama + etkileşim)
- **YouTube başlığı:** ≤60 karakter, insanların arayacağı anahtar kelime başta (konu adı), merak uyandıran iddia ya da soru, sonda 1 emoji + `#shorts`. Örn: "Venerada gün ildən uzundur?! 🪐 #shorts"
- **YouTube açıklaması:** 1–2 cümle anahtar kelimeleri içeren özet (videodaki bilgi + kısa ek bilgi); sonra 3–4 hashtag (#maraqlıfaktlar #bilirdinizmi + konu + seri hashtag'i + #shorts). Soru, "şərhdə yaz", "abunə olun" gibi çağrılar YOK (kullanıcı kararı 22 Ara 2026).
- **Instagram ilk yorum:** KULLANMA (ücretsiz planda 400 hatası; ayrıca soru/çağrı kullanılmıyor).
- **Instagram açıklaması:** 1. satır kanca (videodaki iddia, anahtar kelimeli) + 1 emoji; 1–2 cümle ek bilgi; 3–5 hashtag (#maraqlıfaktlar #bilirdinizmi #azərbaycan + konu + seri hashtag'i). Soru, paylaşım/takip çağrısı YOK.
- Haftalık öğrenimler varsa (`insights.md`), konu ve kanca seçiminde onları uygula.

## Trendler (`trends.md`)
"Maraqloid trend taraması" görevi her sabah `trends.md` dosyasını günceller: Azerbaycan, Türkiye ve dünyada o gün konuşulan konular ve her biri için doğrulanabilir bir "maraqlı fakt" açısı. Konu seçerken önce buraya bak: kullanılmamış, uygun bir trend adayı varsa onu seç (trend + şaşırtıcı fakt), yoksa kalıcı (evergreen) bir konuya dön. Siyaset, savaş, felaket/ölüm haberleri, dedikodu ve tek başına maç sonucu ASLA konu olmaz; spor/sinema/oyun trendinden ancak kalıcı ve doğrulanabilir bir bilgi çıkarılıyorsa yararlan (ör. maç trendindeyse oyuncu değil stadyum/kural/tarihî rekor gerçeği). Kullandığın adayın satırına `KULLANILDI <tarih>` yaz.
