# Basket Telegram Bot (`basketelegramst`)

NBA ve EuroLeague maçları için maç öncesi projeksiyon, piyasa puanlama, filtreleme, Telegram bildirim ve sonuç takip boru hattı.

## Mimari ve Temel Bileşenler

* **Veri Adaptörleri (`src/adapters/nba.py`, `src/adapters/euroleague.py`):** NBA ve EuroLeague maç programlarını çeker, yerel saat dilimine (`Europe/Istanbul`) çevirir ve standart `ScheduledMatch` / `MatchTeam` yapılarına dönüştürür.
* **Canlı Metrikler (`src/engine/live_metrics.py`):** Geçmiş maç serilerinden form, dinlenme ve lig tempo sınırlarına (`min_pace`–`max_pace`) bağlı pozisyon/tempo tahminleri üretir.
* **Projeksiyon (`src/engine/projection.py`):** Takım hücum/savunma verimlilikleri, form/dinlenme farkları ve kontrollü `missing_impact` etkisiyle maç ve ilk yarı beklentilerini hesaplar.
* **Piyasa Değerlendirme ve Filtreleme (`src/engine/markets.py`, `src/engine/filters.py`):** Seçimleri puanlar ve olasılık/edge kurallarına göre süzer; maçta `80+` koşulunu sağlayan seçim varsa uygun olanları listeler, `80+` çıkmazsa en iyi tek fallback seçeneği döndürür.
* **Sonuçlandırma ve Kasa Etkisi (`src/engine/settlement.py`):** Açık sinyalleri tamamlanan maç sonuçlarına göre değerlendirir, her seçimi bağımsız inceler, eksik ilk yarı verisinde (`IY`, `HIY`, `IY_MS`) erken kapanmayı engeller ve sonucu kasa yüzdesi (`bankroll_delta_pct`) üzerinden işler.
* **Durum Kaydı ve Telegram (`src/storage/state_store.py`, `src/bot/telegram_sender.py`, `main.py`):** Durumu `data/signals_state.json` dosyasına güvenli şekilde yazar, mevcut `WON`/`LOST` kayıtlarını korur ve mükerrer Telegram mesajlarını engeller.

## Yapılandırma (`config/settings.yml`)

Kasa tutarı yerine yüzde bazlı bahis oranı (`base_stake_pct`) ve lig bazlı filtre eşikleri kullanılır:

timezone: "Europe/Istanbul"

bankroll:
  base_stake_pct: 0.02

leagues:
  NBA:
    min_score: 80
    min_prob: 0.78
    max_signals_per_match: 2
  EUROLEAGUE:
    min_score: 80
    min_prob: 0.78
    max_signals_per_match: 2

## Çalıştırma ve Backtest

PYTHONPATH=. python main.py
PYTHONPATH=. python backtest.py

Otomatik zamanlanmış çalışma ve durum kaydı için `.github/workflows/prematchsignals.yml` iş akışı kullanılır.
