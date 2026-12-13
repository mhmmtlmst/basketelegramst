# basketelegramst

EuroLeague ve NBA maçları için bugün ve yarın penceresinde çalışan, **MS1/MS2, İY1/İY2, HMS1/HMS2, HİY1/HİY2, İY/MS ve Alt/Üst** pazarlarını tek bir projeksiyon üzerinden puanlayan ve **GitHub Actions** üzerinden **Telegram** butonlu takip ile çalışan maç öncesi analiz botu.

## Canlı Veri Mimarisi

- **NBA Verileri (`src/adapters/nba.py`):** `nba_api` üzerinden güncel sezon takım verimlilik metriklerini (`PACE`, `OFF_RATING`, `DEF_RATING`, `EFG_PCT`, `TM_TOV_PCT`, `OREB_PCT`, `FTA_RATE`) ve ilk yarı net verimliliğini çeker.
- **EuroLeague Verileri (`src/adapters/euroleague.py`):** Resmi EuroLeague istatistik/fikstür uç noktalarından takım tempo ve verimlilik metriklerini hesaplar.
- **Oranlar (`src/adapters/odds_provider.py`):** `ODDS_API_KEY` (The Odds API) tanımlıysa gerçek `h2h` (MS1/MS2), `spreads` (HMS1/HMS2), `totals` (ALT/UST) ve ilk yarı oranlarını çeker; anahtar tanımlı değilse veya oran bulunamazsa maçı sessizce atlar (sahte sinyal üretmez).

## Kurulum ve GitHub Secrets

GitHub repo ayarlarında **Settings → Secrets and variables → Actions** altına şu gizli değişkenleri ekle:

- `TELEGRAM_BOT_TOKEN`: Telegram bot token'ı
- `TELEGRAM_CHAT_ID`: Mesajların gideceği sohbet/kanal ID'si
- `ODDS_API_KEY`: The Odds API ücretsiz/ücretli API anahtarı (`https://the-odds-api.com`)
