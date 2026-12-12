# basketelegramst

EuroLeague ve NBA maçları için bugün ve yarın penceresinde çalışan, **MS1/MS2, İY1/İY2, HMS1/HMS2, HİY1/HİY2, İY/MS ve Alt/Üst** pazarlarını tek bir projeksiyon üzerinden puanlayan ve **GitHub Actions** üzerinden **Telegram** butonlu takip ile çalışan maç öncesi analiz botu.

## Kurulum ve GitHub'a Yükleme

1. ZIP dosyasını aç ve `basketelegramst/` klasörünün içeriğini GitHub repona yükle (`git init`, `git add .`, `git commit`, `git push` veya doğrudan GitHub arayüzünden).
2. GitHub repo ayarlarında **Settings → Secrets and variables → Actions** bölümüne şu secret'ları ekle:
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
3. `.github/workflows/pre_match_signals.yml` içindeki **Actions** sekmesinden `workflow_dispatch` ile manuel test çalıştır.
4. `src/adapters/euroleague.py` ve `src/adapters/nba.py` içindeki örnek veri çekme fonksiyonlarını kendi canlı veri/oran kaynaklarınla bağla.
