basketelegramst
​basketelegramst, NBA ve EuroLeague karşılaşmalarını analiz eden, 90 günlük geçmiş maç verileriyle hizalanmış projeksiyon ve seçim kurallarını uygulayan ve sonuçları otomatik takip edip Telegram üzerinden bildiren bahis analiz botudur.
​Temel Özellikler
​Backtest Uyumlu Projeksiyon ve Seçim Motoru:
​Takımların son 90 gün içindeki tamamlanmış maçlarından son 15 maç ortalaması, son 5 maç form harmanı (%65 / %35), dinlenme süresi (rest_conf) ve ilk yarı geçmişi (h1_ppg, h1_oppg) dinamik olarak oluşturulur.
​Maç sonucu (MS), handikap (HMS), ilk yarı (IY), ilk yarı handikap (HIY) ve maç toplamı (ALT / UST) pazarları değerlendirilir.
​Yüksek güven (80+ ve 90+) koşulları önceliklendirilir; koşulu sağlayan seçim çıkmadığında tekli en uygun seçim (79 puan tavanlı) üretilir.
​Yüzdelik Kasa Takibi:
​Kasa payı (stake_pct) ve kasa etkisi yüzdelik olarak işlenir; Telegram kartlarında sabit/tahmini oran varsayımları, para birimi tutarları ve zaman etiketi ifadeleri yer almaz.
​Gerçek İlk Yarı Sonuçlandırma ve Güven Bantları:
​Tamamlanan maçların skorları kontrol edilerek açık (OPEN) sinyaller WON veya LOST olarak güncellenir.
​İlk yarı (IY, HIY) ve ilk yarı/maç sonu (IY_MS) seçimleri, ilgili karşılaşmanın gerçek ilk yarı skorlarına (home_h1, away_h1) göre değerlendirilir.
​Başarı oranları 90+, 80+ ve 70+ güven seviyelerine göre ayrı ayrı takip edilir.
​Türkçe Telegram Bildirimleri:
​Kartlarda tarih ve saat GG.AA.YYYY SS:DD (TR) biçiminde gösterilir.
​Beklenen fark hangi takımın kaç sayı önde beklendiğini açıkça belirtir; beklenen toplam sayı iki takımın toplam sayısı ve tempo bilgisiyle birlikte sunulur.
​Proje Yapısı
