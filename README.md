# basketelegramst

**basketelegramst**, NBA ve EuroLeague maçlarını analiz eden, 90 günlük geçmiş maç verileriyle hizalanmış projeksiyon ve seçim kurallarını uygulayan ve sonuçları otomatik takip edip Telegram üzerinden bildiren bahis analiz botudur.

## Temel Özellikler

* **Backtest Uyumlu Projeksiyon ve Seçim Motoru:** Takımların son 90 gün içindeki tamamlanmış maçlarından son 15 maç ortalaması, son 5 maç form harmanı (%65 / %35), dinlenme süresi (`rest_conf`) ve ilk yarı geçmişi (`h1_ppg`, `h1_oppg`) dinamik olarak oluşturulur. Maç sonucu (`MS`), handikap (`HMS`), ilk yarı (`IY`), ilk yarı handikap (`HIY`) ve maç toplamı (`ALT / ÜST`) pazarları değerlendirilir. Yüksek güven (`80+` ve `90+`) koşulları önceliklendirilir; koşulu sağlayan seçim çıkmadığında tekli en uygun seçim (79 puan tavanlı) üretilir.
* **Yüzdelik Kasa Takibi:** Kasa payı (`stake_pct`) ve kasa etkisi yüzdelik olarak işlenir; Telegram kartlarında sabit/tahmini oran varsayımları, para birimi tutarları ve zaman etiketi ifadeleri yer almaz.
* **Gerçek İlk Yarı Sonuçlandırma ve Güven Bantları:** Tamamlanan maçların skorları kontrol edilerek açık (`OPEN`) sinyaller `WON` veya `LOST` olarak güncellenir. İlk yarı (`IY`, `HIY`) ve ilk yarı/maç sonu (`IY_MS`) seçimleri, ilgili karşılaşmanın gerçek ilk yarı skorlarına (`home_h1`, `away_h1`) göre değerlendirilir. Başarı oranları `90+`, `80+` ve `70+` güven seviyelerine göre ayrı ayrı takip edilir.
* **Türkçe Telegram Bildirimleri:** Kartlarda tarih ve saat `GG.AA.YYYY SS:DD` (TR) biçiminde gösterilir. Beklenen fark hangi takımın kaç sayı önde beklendiğini açıkça belirtir; beklenen toplam sayı iki takımın toplam sayısı ve tempo bilgisiyle birlikte sunulur.

## Proje Yapısı

├── config/
│   └── settings.yml              # Lig eşikleri, saat dilimi ve kasa ayarları
├── data/
│   └── signals_state.json        # Sinyal kayıtları ve güven bandı başarı istatistikleri
├── src/
│   ├── adapters/                 # EuroLeague ve NBA veri adaptörleri
│   ├── bot/
│   │   └── telegram_sender.py    # Telegram mesaj biçimlendirme ve gönderimi
│   ├── engine/
│   │   ├── filters.py            # Sinyal seçim ve önceliklendirme filtreleri
│   │   ├── live_metrics.py       # 90 günlük geçmiş maç metrikleri
│   │   ├── markets.py            # Pazar olasılık, çizgi ve güven hesapları
│   │   ├── projection.py         # Maç projeksiyon ve olasılık motoru
│   │   └── settlement.py         # Sonuç kontrolü, ilk yarı hesabı ve kasa yüzdesi
│   └── storage/
│       └── state_store.py        # Durum dosyası okuma/yazma işlemleri
├── backtest.py                   # 90 günlük backtest ve pazar test betiği
└── main.py                       # Ana çalışma boru hattı

## Kurulum ve Çalıştırma

Çalıştırmadan önce ortam değişkenlerini ayarlayın:

* `TELEGRAM_BOT_TOKEN`: Telegram bot token değeri
* `TELEGRAM_CHAT_ID`: Sinyallerin gönderileceği hedef sohbet/kanal kimliği

Çalıştırmak için:

python main.py
