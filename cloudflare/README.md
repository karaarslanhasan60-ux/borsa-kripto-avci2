# Cloudflare kurulum — Piyasa Radarı

Bu klasör, mevcut GitHub Pages arayüzünü bozmadan ayrı bir Cloudflare Worker piyasa tarama motoru ekler.

## 1. KV alanı oluştur
Cloudflare Dashboard → Workers & Pages → KV → Create namespace.
Adı: `RADAR_KV`

## 2. Worker oluştur
Workers & Pages → Create → Worker. Worker adı: `piyasa-radari-motor`.
Deploy edilen örnek Worker'ın kodunu düzenleyin ve bu depodaki `cloudflare/worker.js` içeriğini yapıştırın.

## 3. KV binding ekle
Worker → Settings → Bindings → Add → KV Namespace.
Variable name: `RADAR_KV`
Namespace: 1. adımda oluşturduğunuz `RADAR_KV`.

## 4. Zamanlanmış tetikleyici ekle
Worker → Settings → Triggers → Cron Triggers → Add.
Cron: `* * * * *` (dakikada bir).
Cloudflare Cron saatleri UTC'dir. Bu Worker her tetiklemede Binance USDT piyasalarını alır ve hacim taraması için ilk 15 yüksek hacimli pariteyi kontrol eder.

## 5. Uç noktaları kontrol et
Deploy sonrasında:
- `https://WORKER-ADIN.workers.dev/api/health`
- `https://WORKER-ADIN.workers.dev/api/state`

İlk Cron çalışması tamamlanmadan /api/state geçici olarak 503 döndürebilir.

## Mevcut kapsam ve güvenlik
- Bu ilk aşama yalnızca herkese açık Binance piyasa verisini okur.
- Binance API anahtarı, gizli anahtar veya gerçek emir gönderme kodu yoktur.
- Sanal bakiye / paper trading henüz bu Worker'a taşınmadı.
- Bu ilk tarama tüm coinlerin arzını çözmez; maksimum arz verisi sonraki aşamada ayrı sağlayıcı ve eşleştirme katmanıyla eklenecek.
- İlk tarama, en yüksek 24 saatlik USDT hacmine sahip 15 paritede 1 dakikalık mumları kontrol eder. Bu, tüm piyasada her saniye çalışan erken-hareket taraması değildir.
- Worker endpoint URL'si oluşturulduktan sonra mevcut `index.html` arayüzüne bağlanacaktır.
