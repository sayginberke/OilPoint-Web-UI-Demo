# OilPoint

**A reward system that turns used cooking oil into points.**
*Atık kızartma yağını puana çeviren ödül sistemi.*

[English](#english) · [Türkçe](#türkçe)

---

## English

### Why OilPoint?
Used cooking oil poured down the sink blocks sewers and pollutes water, yet clean waste oil is a valuable raw
material for biodiesel. People rarely recycle it because there is no easy, rewarding way to do so.

OilPoint is the web interface of the smart oil separation machine we are developing: a touch-free collection
point that separates used cooking oil from water and other substances. A household user scans their QR code,
pours their oil, and the machine separates pure oil from water and other substances. **Only the pure oil earns
points** (1 litre = 100 points), so mixing in water to farm points does not work. Points are spent in a rewards
marketplace with sponsor rewards such as shopping vouchers, coffee, transit top-ups or a tree planted in your name.

Municipalities or the operating company use the admin panel to see how full each machine is, when to collect,
which deposits look suspicious and which rewards are popular.

The machine itself runs on an Arduino with an ultrasonic sensor, an IR sensor, pumps and valves. This repository
contains the software layer; a built-in machine simulator stands in for the hardware during development and demos.

### Features
**User panel**
- Sign up / log in, personal QR code, points balance and progress to the next reward
- Rewards marketplace with categories; redeeming asks for confirmation (reward, price, points left) and then creates a coupon code
- Coupons and full deposit history; recent deposits explain how much oil earned no points because of the daily limit
- Machines page: every machine's code, location and status (available / to be emptied soon at 80% full), no map, works offline

**Admin panel**
- Overview: collected oil, active users, points given, coupons used
- Machines: oil and water tank levels, "time to collect" alert at 80%, and each machine's secret key
- Deposits: all or flagged only (mixed liquid, over the daily limit)
- Users: global daily limit, and per user: remove limit, turn it back on, reset today's usage
- Rewards: add, hide or show sponsor rewards

**Machine simulator** (`/makine`, admin only)
- Enter what the machine measures (pure oil and water/other in litres); points are previewed live and saved
- The real machine sends the same data to `POST /api/deposit` with its key (see below)

**AI assistants (Gemini, function calling)**
- Admin assistant: forecasts when machines will be full, finds suspicious users, suggests reward prices, writes a weekly report
- User assistant (chat bubble): points, rewards, rules, machines and history, using only the logged-in user's data
- The agent chooses which data tools to call; each answer shows the data it checked
- Without an API key or internet it falls back to an offline mode that uses the same tools

**Also:** English / Turkish, light / dark theme, works offline (fonts bundled).

### Tech stack
Python · Flask · SQLite · Jinja templates · HTML/CSS/JS · Google Gemini API (`google-genai`) · `qrcode`

**Why these:** Flask keeps the app small and easy to run on any laptop; SQLite needs no server; Python matches the
Arduino side (a `pyserial` bridge can post machine readings to `/api/deposit` without changing the app).

### Getting started
```
pip install -r requirements.txt
python app.py
```
Open http://localhost:5000. On Windows you can double-click `baslat_windows.bat` (on Mac: `baslat_mac.command`).

For an offline install, put the shared `paketler/` folder (all wheels, not in this repo) next to `app.py`;
the start scripts install from it without internet.

**Demo accounts**

| Role | Email | Password |
|---|---|---|
| User | ayse@oilpoint.local | 1234 |
| Admin | admin@oilpoint.local | admin123 |

The database (`oilpoint.db`) is created with demo data on first run. Delete it to reset.

### Machine API (`POST /api/deposit`)
Every machine gets its own random secret key, shown to the admin on the Machines page.
Existing databases get keys automatically on the next start. The machine must send its key in the
`X-Machine-Key` header:

```
curl -X POST http://localhost:5000/api/deposit \
  -H "Content-Type: application/json" -H "X-Machine-Key: <machine key>" \
  -d '{"machine_id": 1, "qr_token": "OP-...", "oil_l": 0.8, "other_l": 0.1}'
```

- No key, a wrong key or another machine's key: `401`, nothing is saved
- Negative, non-numeric or more than 20 L in total: `400`, nothing is saved
- Unknown QR code: `400`

Keep machine keys and `gemini_key.txt` out of git and out of screenshots.

### Turning on Gemini
1. Get a free API key at https://aistudio.google.com/apikey
2. Create `gemini_key.txt` next to `app.py` and paste only the key into it (this file is git-ignored, never commit it)
3. Restart the app; the assistant page should say "Gemini connected"

Default model: `gemini-3.5-flash-lite`. To use another one, put its name in `gemini_model.txt`.

### Project structure
```
app.py            routes, points logic, admin actions
agent.py          AI assistants: tools, Gemini loop, offline mode
i18n.py           Turkish / English texts
schema.sql        database tables
templates/        user pages, admin/ pages, machine simulator
static/           style.css, chat.js, fonts
```

### Team
Elif Kökden · Damla Urcan · Semih Gürcan · Furkan Alkın Selim · Berke Ege Saygın

### Use of AI
Parts of the code and this README were written with the help of an AI assistant (Claude) and reviewed, tested and
adapted by the team. The product itself uses Google Gemini for the assistants, as described above.

Reward and brand names in the demo data are examples; real sponsors would be added after agreements.

---

## Türkçe

### Neden OilPoint?
Lavaboya dökülen kızartma yağı kanalizasyonu tıkıyor ve suyu kirletiyor. Oysa temiz atık yağ, biyodizel için
değerli bir hammadde. İnsanlar yağı genelde geri dönüştürmüyor, çünkü bunu yapmanın kolay ve ödüllendirici bir yolu yok.

OilPoint, geliştirmekte olduğumuz akıllı yağ ayırma makinesinin web arayüzü: atık kızartma yağını sudan ve diğer
maddelerden ayıran, dokunmadan çalışan bir toplama noktası. Kullanıcı QR kodunu okutur, yağını döker,
makine saf yağı sudan ve diğer maddelerden ayırır. **Sadece saf yağ puan kazandırır** (1 litre = 100 puan), yani
suyla karıştırıp puan kasmak işe yaramaz. Puanlar ödül pazarında market kuponu, kahve, ulaşım kartı bakiyesi
ya da senin adına dikilen bir fidan gibi sponsor ödüllerine çevrilir.

Belediyeler ya da makineleri işleten şirket, yönetici paneliyle her makinenin ne kadar dolu olduğunu, ne zaman
toplanması gerektiğini, hangi dökümlerin şüpheli olduğunu ve hangi ödüllerin ilgi gördüğünü takip eder.

Makinenin kendisi Arduino, ultrasonik sensör, IR sensör, pompalar ve vanalarla çalışıyor. Bu depo yazılım
katmanını içeriyor; geliştirme ve demo sırasında donanımın yerini uygulamaya gömülü bir makine simülatörü tutuyor.

### Özellikler
**Kullanıcı paneli**
- Kayıt / giriş, kişisel QR kod, puan bakiyesi ve sıradaki ödüle ilerleme
- Kategorili ödül pazarı; ödül almadan önce onay penceresi (ödül, fiyat, kalan puan) çıkar, onaylanınca kupon kodu üretilir
- Kuponlar ve tüm döküm geçmişi; son dökümlerde günlük sınır yüzünden kaç litrenin puan kazandırmadığı yazar
- Makineler sayfası: her makinenin kodu, konumu ve durumu (uygun / %80 dolunca yakında boşaltılacak); harita yok, internetsiz çalışır

**Yönetici paneli**
- Genel bakış: toplanan yağ, aktif kullanıcı, dağıtılan puan, kullanılan kupon
- Makineler: yağ ve su tankı doluluğu, %80'de "toplama zamanı" uyarısı ve her makinenin gizli anahtarı
- Dökümler: hepsi ya da sadece işaretliler (karışık sıvı, günlük sınır aşımı)
- Kullanıcılar: genel günlük sınır; kullanıcı bazında sınırı kaldırma, tekrar açma, bugünü sıfırlama
- Ödüller: sponsor ödülü ekleme, gizleme, gösterme

**Makine simülatörü** (`/makine`, sadece yönetici)
- Makinenin ölçtüğü saf yağ ve su/diğer miktarı girilir; puan canlı hesaplanır ve kaydedilir
- Gerçek makine aynı veriyi kendi anahtarıyla `POST /api/deposit` adresine gönderir (aşağıya bak)

**AI asistanları (Gemini, function calling)**
- Yönetici asistanı: makinelerin ne zaman dolacağını tahmin eder, şüpheli kullanıcıları bulur, ödül fiyatı önerir, haftalık rapor yazar
- Kullanıcı asistanı (sohbet balonu): puan, ödüller, kurallar, makineler ve geçmiş; sadece giriş yapan kullanıcının verisini görür
- Hangi veri araçlarını çağıracağına agent kendisi karar verir; her cevabın altında baktığı veriler yazar
- API anahtarı ya da internet yoksa aynı araçları kullanan çevrimdışı moda geçer

**Ayrıca:** Türkçe / İngilizce, açık / koyu tema, internetsiz çalışma (yazı tipleri dahil).

### Teknolojiler
Python · Flask · SQLite · Jinja şablonları · HTML/CSS/JS · Google Gemini API (`google-genai`) · `qrcode`

**Neden bunlar:** Flask uygulamayı küçük tutar ve her bilgisayarda kolayca çalışır; SQLite sunucu gerektirmez;
Python, Arduino tarafıyla aynı dil (bir `pyserial` köprüsü makine ölçümlerini uygulamayı değiştirmeden
`/api/deposit` adresine gönderebilir).

### Kurulum
```
pip install -r requirements.txt
python app.py
```
Tarayıcıda http://localhost:5000 adresini aç. Windows'ta `baslat_windows.bat`, Mac'te `baslat_mac.command`
dosyasına çift tıklamak da yeterli.

İnternetsiz kurulum için ekipte paylaşılan `paketler/` klasörünü (tüm paketler; bu depoda yok) `app.py`'nin
yanına koy; başlatma dosyaları paketleri oradan kurar.

**Demo hesapları**

| Rol | E-posta | Şifre |
|---|---|---|
| Kullanıcı | ayse@oilpoint.local | 1234 |
| Yönetici | admin@oilpoint.local | admin123 |

Veritabanı (`oilpoint.db`) ilk çalıştırmada örnek verilerle oluşur. Sıfırlamak için dosyayı sil.

### Makine API'si (`POST /api/deposit`)
Her makinenin rastgele üretilmiş ayrı bir gizli anahtarı var; yönetici bunu Makineler sayfasında görür.
Mevcut veritabanlarındaki makineler de bir sonraki açılışta otomatik olarak anahtar alır. Makine anahtarını
`X-Machine-Key` başlığında gönderir:

```
curl -X POST http://localhost:5000/api/deposit \
  -H "Content-Type: application/json" -H "X-Machine-Key: <makine anahtarı>" \
  -d '{"machine_id": 1, "qr_token": "OP-...", "oil_l": 0.8, "other_l": 0.1}'
```

- Anahtar yok, yanlış ya da başka makineye ait: `401`, hiçbir şey kaydedilmez
- Negatif, sayı olmayan ya da toplamı 20 L'yi geçen ölçüm: `400`, hiçbir şey kaydedilmez
- Tanınmayan QR kod: `400`

Makine anahtarlarını ve `gemini_key.txt` dosyasını git'e koymayın, ekran görüntülerinde göstermeyin.

### Gemini'yi açmak
1. https://aistudio.google.com/apikey adresinden ücretsiz bir API anahtarı al
2. `app.py`'nin yanına `gemini_key.txt` dosyası oluştur, içine sadece anahtarı yapıştır (bu dosya git'e gitmez, asla commit'leme)
3. Uygulamayı yeniden başlat; asistan sayfasında "Gemini bağlı" yazmalı

Varsayılan model: `gemini-3.5-flash-lite`. Başka bir model için adını `gemini_model.txt` dosyasına yaz.

### Dosya yapısı
```
app.py            sayfalar, puan mantığı, yönetici işlemleri
agent.py          AI asistanları: araçlar, Gemini döngüsü, çevrimdışı mod
i18n.py           Türkçe / İngilizce metinler
schema.sql        veritabanı tabloları
templates/        kullanıcı sayfaları, admin/ sayfaları, makine simülatörü
static/           style.css, chat.js, yazı tipleri
```

### Ekip
Elif Kökden · Damla Urcan · Semih Gürcan · Furkan Alkın Selim · Berke Ege Saygın

### Yapay zeka kullanımı
Kodun ve bu README'nin bir kısmı bir yapay zeka asistanı (Claude) yardımıyla yazıldı; ekip tarafından gözden
geçirildi, test edildi ve uyarlandı. Ürünün kendisi asistanlar için yukarıda anlatıldığı gibi Google Gemini kullanıyor.

Demo verilerindeki ödül ve marka adları örnektir; gerçek sponsorlar anlaşma yapıldıktan sonra eklenir.
