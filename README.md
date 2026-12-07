# Autonomous P2P Energy Sharing and Trading in Decentralized Microgrids

Marmara Üniversitesi CSE4197 bitirme projesi — merkezî bir otorite olmadan,
prosumer'ların (üretici-tüketici haneler) fazla enerjilerini komşularıyla
doğrudan takas edebildiği bir mikrogrid simülasyonu.

**Ekip:** Erol Kahyaoğlu, Kutluay Talay, Yusuf Samet Pek
**Danışman:** Doç. Dr. Ali Haydar Özer

## Faz Durumu

Fazlar PSD 8.1'i izler; ayrıntılar Geliştirme Planı dokümanında.

| Faz | Kapsam | Lider | Durum |
|---|---|---|---|
| 1 | Literatür, gereksinimler, tek kod tabanı, sabit veri yapıları | Tüm ekip | Tamamlandı |
| 2 | Mesa ile ajan mantığı ve enerji profilleri | Erol | Çekirdek + veri hattı hazır (CSV, Ausgrid/PVGIS). Sentetik profiller PVGIS ve EPİAŞ'a kalibre (Aralık 2026, "Kalibrasyon"). SoC payı ve fiyatı Faz 6'da. Davranış çeşitliliği (tüketim ve ticaret tipleri, varsayılan kapalı) |
| 3 | ZeroMQ P2P iletişim altyapısı | Kutluay | Tamamlandı; açık not: Windows'ta 50 düğüm tcp (aşağıda) |
| 4 | CDA piyasa mekanizması (ZeroMQ üzerinden) | Yusuf | `cda_zmq` hazır: her düğümde CDA kopyası, TRADE/NACK onayı, grid fallback |
| 5 | Mesa-SimPy ko-simülasyonu ve performans testleri | Erol + Kutluay | Tamamlandı: SimPy batarya fiziği, grid fallback, KPI'lar (`metrics.py`) ve 10/30/50 ajan performans deneyi |
| 6 | Veri analizi ve final dokümantasyon | Yusuf | Analiz betiği hazır: 8 seed, yaz/kış, on duyarlılık ekseni (üçü davranış ve marj, ikisi ev farkı, biri geri alım fiyatı), CDA eşleşme oranı; sentetik ve Ausgrid+PVGIS; kalibrasyon sonrası yeniden koşuldu |

## Kurulum ve Çalıştırma

**Gereksinim:** Python 3.12 veya üstü (Mesa 3.5 bunu istiyor). Önce
`python --version` ile kontrol edin: macOS'un sistem Python'u 3.9 olabilir ve
onunla kurulan sanal ortama paketler yüklenmez. Bu durumda sanal ortamı
`python3.12 -m venv .venv` ya da `uv venv --python 3.12 .venv` ile kurun.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python run.py          # headless koşu: konsol özeti + results/summary.png
$env:SOLARA_TELEMETRY_MIXPANEL_ENABLE = "False"
solara run app.py      # interactive SolaraViz panel (does not open ZeroMQ)
                       #   Simulation: community totals and the selected household
                       #   Saved analysis: results/analysis/summary.csv (not recomputed)
pytest                 # test paketi (30/50 düğümlü koşular hariç)
pytest -m slow         # 30/50 düğüm/ajan koşuları (~1-2 dk)
python -m experiments.comm_scale   # iletişim ölçek deneyi -> results/comm_scale.*
python -m experiments.perf_scale   # tüm simülasyon, 10/30/50 ajan -> results/perf_scale.*
python -m experiments.analyze      # Faz 6: seed, mevsim, duyarlılık -> results/analysis/
python -m experiments.validate     # profiller gerçek veriye karşı -> results/validation/ (veri: data/README.md)
```

Kurulumsuz tarayıcı simülatörü: `web/index.html`'i açın (ayrıntılar
[web/README.md](web/README.md)). `tests/test_web.py` onu Node ile Python'a karşı
sınar; Node yoksa bu testler atlanır.

macOS / Linux'ta etkinleştirme `source .venv/bin/activate`, ortam değişkeni
`SOLARA_TELEMETRY_MIXPANEL_ENABLE=False solara run app.py` biçimindedir. Solara
varsayılan olarak kullanım istatistiğini dışarıya (Mixpanel) gönderir; bu
değişken bunu kapatır. Panel ZeroMQ soketi açmaz, yalnızca süreç içi
backend'lerle çalışır.

Gerçek veriyle koşu (indirme adımları: [data/README.md](data/README.md)):

```powershell
python scripts/fetch_pvgis.py                     # İstanbul PV, 1 kWp, saatlik
python scripts/build_profiles.py --ausgrid "data/raw/ausgrid/<dosya>.csv" --pvgis data/raw/pvgis/istanbul_2019.json
python run.py --profiles data/profiles_istanbul.csv --start 2013-01-15 --days 7
python run.py --profiles data/sample/profiles_sample.csv --days 2   # küçük örnek dosya
```

`market_backend`: varsayılan `"cda"` (süreç içi, panel bunu kullanır); asıl merkezsiz
sistem `"cda_zmq"` (`python run.py --backend cda_zmq`); baseline `"logging"`.

## Mimari

```
microgrid/
├── config.py        SimulationConfig (market_backend dahil), BehaviorConfig (davranış tipleri)
├── model.py         MicrogridModel + DataCollector + cash_tl settlement
├── physics.py       PhysicalSimulator: SimPy slotu, batarya planlarını dakikalık uygular
├── metrics.py       KPI'lar (şebeke bağımlılığı, işlem başarı oranı, maliyet, CDA eşleşme oranı,
│                    tip bazlı fatura) + adım süresi ölçümü
├── agents/          HouseholdAgent, Battery, TradingStrategy (Phase 2; 4a'da aynı)
├── profiles/        Sentetik PV + tüketim (İstanbul mevsimleri), CSV profilleri,
│                    Ausgrid + PVGIS dönüştürücü (real_data.py)
├── market/
│   ├── base.py      Order, Trade, MarketInterface (publish_status, trades_at, close), SettlementResult, LoggingMarket
│   ├── cda.py       CDAMarket (submit anında match, settle → grid)
│   └── zmq_market.py ZmqMarket (cda_zmq): ZeroMQ üzerinden CDA kopyaları + TRADE/NACK
└── comm/
    ├── __init__.py  Faz 4 sözleşmesi (docstring)
    ├── protocol.py  JSON wire şeması (STATUS/ORDER/TRADE/SETTLE/NACK), v2, dondurulmuş
    ├── node.py      PeerNode, CommStats
    └── network.py   PeerNetwork: kurulum, el sıkışması, bariyer, REQ-REP turları
experiments/
├── comm_scale.py    3/10/30/50 düğüm iletişim ölçek deneyi
├── perf_scale.py    10/30/50 ajan × 3 backend performans deneyi (Faz 5)
└── analyze.py       Faz 6: çoklu seed, yaz/kış, duyarlılık, PSD 9.1 kanıt tablosu
```

Her 15 dakikalık adım (`MicrogridModel.step()`) dört aşamadan oluşur. Her faz
yalnızca kendi aşamasına yazar, böylece paralel çalışmada çakışma olmaz:

1. `_agents_step()` — ajanlar residual hesaplar, batarya-önce, emir gönderir;
   her `submit` CDA order book'ta anında eşleşmeyi dener (midpoint fiyat). (Faz 2)
2. `_market_settle()` — `settle_step` kalan BUY/SELL'i makro-gride yazar, book
   temizlenir; `cash_tl` local trade + grid fallback ile güncellenir. (Faz 4)
3. `_physics_slot()` — SimPy, ajanların batarya planlarını dakika dakika uygular. (Faz 5)
4. `_collect()` — DataCollector kaydeder.

## Faz 5: SimPy batarya fiziği

Mesa karar verir, SimPy uygular (Mimari 4.5):

- Ajan adımında batarya yalnızca **planlanır** (`plan_charge` / `plan_discharge`,
  durumu değiştirmez); kalan residual piyasaya gider. Ajanın gördüğü ve STATUS'ta
  yayınlanan SoC adım başı SoC'sidir.
- Piyasadan sonra `PhysicalSimulator.run_slot(t)` SimPy'de 15 dakikalık slotu
  çalıştırır: her batarya için bir süreç planı 1 dakikalık alt adımlarla uygular
  (`charge` / `discharge` süre parametresiyle), dakikalık güç sınırını ve SoC
  penceresini zorlar, taşınan enerji kadar kapasite kaybı (`apply_fade`) uygular.
  Kapasite azalınca soc_max üstünde kalan enerji kırpılır ve kayıp olarak yazılır.
- Her adımda iki saat kontrol edilir: slot sonunda `env.now == model.time × 15`;
  tutmazsa ya da bir batarya süreci bitmezse `SyncError`.
- Kısıt ihlali (bir dakikada SoC pencere dışı ya da güç sınırı aşımı) sayılır;
  `ConstraintViolations` 0 olmalı. DataCollector'a `BatteryShortfall`,
  `BatteryFadeLoss`, `ConstraintViolations`, `FallbackImport`, `FallbackExport` ve
  ajan başına `BatteryApplied` eklendi.
- Grid fallback (PSD 6.4): kapasite kaybı yüzünden slot içinde uygulanamayan plan
  (`BatteryShortfall`) makro şebekeye düşer ve ikinci bir nakit geçişiyle ödenir.
  Dolmayan şarj → feed-in fiyatından export (`FallbackExport`), karşılanmayan deşarj
  → perakende fiyatından import (`FallbackImport`). `GridImport` / `GridExport`
  toplamdır (piyasa + fallback); bu yüzden üretim − tüketim − uygulanan batarya
  akışı = export − import her adımda tutar. 30 günlük koşuda fallback ~0.001 kWh.

Kapasite kaybı kapalıyken (`fade_per_cycle=0`) sonuçlar Faz 5 öncesiyle aynı
(fark ≤ 1e-13, kayan nokta). Varsayılan ayarlarla 30 günlük koşu (yaz ve kış
başlangıcı) hatasız bitti, kısıt ihlali 0. SimPy'nin adım süresindeki payı aşağıda.

### Performans testleri

`experiments/perf_scale.py` tüm simülasyonu (Mesa + piyasa + SimPy) 10, 30 ve 50
ajanla, üç backend için aynı seed ve aynı profillerle koşturur. KPI'lar
`microgrid/metrics.py`'de, DataCollector çıktısından hesaplanır (Mimari 8);
Faz 6 aynı fonksiyonları kullanır.

```
python -m experiments.perf_scale                        # results/perf_scale.csv + .png
python -m experiments.perf_scale --profiles data/profiles_istanbul.csv --start 2013-01-15
```

Koşul: 3 gün (288 adım, 21 Haziran'dan), seed 42, kalibre edilmiş sentetik
profiller, %60 prosumer / %40 consumer, perakende 3.24 / geri alım 1.20 TL/kWh;
7 Aralık 2026, `edge-cases` dalı (eb6d016), macOS 27.2.1 arm64 (Apple M3, 8
çekirdek), Python 3.13.1, Mesa 3.5.4, SimPy 4.1.2, pyzmq 27.3.0, libzmq 4.3.5;
her hücre tek koşu. `cda_zmq` 30 ajana kadar tcp, üstünde `inproc` kullanır
(`--transport auto`): Faz 5'teki Linux makinesinde 50 düğüm tcp el sıkışması 5
sn'de bitmedi (bkz. "Bilinen sınırlar"); yalnızca adres değişir, protokol aynıdır.

**Hız: adım süresi ve aşamalara dağılımı (p50, ms)**

| N | backend | adım p50 / p95 | ajan | piyasa | SimPy | veri toplama |
|---|---|---|---|---|---|---|
| 10 | logging | 0.24 / 0.29 | 0.06 | 0.03 | 0.11 | 0.04 |
| 10 | cda | 0.25 / 0.30 | 0.07 | 0.02 | 0.11 | 0.04 |
| 10 | cda_zmq (tcp) | 3.06 / 3.69 | 0.42 | 2.47 | 0.11 | 0.04 |
| 30 | logging | 0.65 / 0.81 | 0.15 | 0.08 | 0.34 | 0.10 |
| 30 | cda | 0.73 / 0.84 | 0.22 | 0.07 | 0.34 | 0.10 |
| 30 | cda_zmq (tcp) | 24.53 / 28.49 | 1.51 | 22.55 | 0.35 | 0.11 |
| 50 | logging | 1.09 / 1.32 | 0.25 | 0.14 | 0.56 | 0.16 |
| 50 | cda | 1.19 / 1.39 | 0.39 | 0.12 | 0.56 | 0.16 |
| 50 | cda_zmq (inproc) | 53.22 / 63.05 | 2.51 | 49.97 | 0.58 | 0.18 |

- `cda_zmq`'da sürenin %81-94'ü piyasa aşamasında: bariyer (STATUS ve ORDER'ların
  herkese ulaşması) ve TRADE/NACK onay turları. Ajan aşaması da yayın yaptığı için
  büyür. SimPy 50 ajanda bile ~0.6 ms; süreç içi backend'lerde adımın yaklaşık
  yarısı, `cda_zmq`'da %4'ün altında.
- 50 ajanda adım p95'i 63 ms: 15 dakikalık bir adım için gerçek zamanın çok
  altında. 3 günlük 50 ajan `cda_zmq` koşusu ~15 sn sürüyor.

**Doğruluk:** dokuz koşunun hepsinde kısıt ihlali 0, adım başına enerji dengesi
hatası ≤ 5.3e-15 kWh (kayan nokta), Mesa-SimPy saati hiç ayrışmadı (`SyncError`
yok). `cda_zmq` her N'de `cda` ile aynı işlem sayısını, aynı yerel hacmi ve aynı
faturaları verdi (`same_as_cda`). İletişimde kayıp, zaman aşımı, NACK ve geç
mesaj 0; önerilen her işlem onaylandı.

**P2P'nin faydası (baseline = `logging`, aynı N)**

| N | şebeke bağımlılığı baseline → P2P | azalma | işlem başarı oranı | talep karşılama | topluluk faturası baseline → P2P (TL) | tasarruf (TL) |
|---|---|---|---|---|---|---|
| 10 | %46.9 → %19.6 | %58.3 | 0.255 | 0.583 | −90.1 → −200.4 | 110.4 |
| 30 | %45.8 → %20.1 | %56.0 | 0.236 | 0.560 | −323.4 → −635.3 | 311.9 |
| 50 | %43.7 → %20.1 | %54.2 | 0.228 | 0.542 | −521.2 → −1006.4 | 485.2 |

Bu tablo tek seed'dir (42). 10 ajan satırı Faz 6'daki aynı koşuyla birebir
aynıdır (%58.27); 8 seed'in ortalaması %54.3 ± 3.1 (aşağıda), seed 42 ikinci en
yüksek değer. Kalibrasyondan önceki Faz 5 ölçümü
(5 Aralık 2026, Linux 6.18 x86_64, 4 çekirdek; eski PV ve tüketim eğrisi,
perakende 3.50, eski batarya kuralı) azalmayı %35-38, 50 ajanda adım p95'ini
159 ms vermişti; süre farkının bir kısmı makine farkıdır.

- Şebeke bağımlılığı = şebekeden alım / toplam tüketim. Fatura negatif: Haziran'da
  topluluk şebekeye sattığından fazla kazanıyor; P2P bu kazancı artırıyor.
- İşlem başarı oranı = yerelde karşılanan emir hacmi / toplam emir hacmi (her
  yerel kWh bir alış ve bir satış emrini doldurur). Yazın satış hacmi alışın
  ~3.6-3.7 katı olduğu için oran düşük; talep karşılama (yerel kWh / alış emri
  hacmi) hanelerin şebekeye kalan talebinin %54-58'inin komşulardan geldiğini
  gösteriyor.
- Gecikme (`cda_zmq`, p50 / p95 ms): PUB-SUB 0.97 / 1.67 (10, tcp), 10.13 / 16.98
  (30, tcp), 19.46 / 37.45 (50, inproc); onay RTT 0.53 / 1.12, 1.69 / 3.42,
  1.94 / 3.79; bariyer 1.53 / 1.75, 17.09 / 19.41, 37.29 / 43.28.
- Fallback ve kapasite kaybı bu koşularda 0 kWh.

Rakamlar tek makinede tek koşudur; mutlak süreler makineye göre değişir,
oranlar ve doğruluk sonuçları değişmez. Gerçek veri geldiğinde aynı deney
`--profiles` ile koşar.

## Faz 6: analiz

`experiments/analyze.py`, Faz 5'teki `run_one` / `compare` ve `microgrid.metrics`
fonksiyonlarını kullanır. Yeni bir KPI tanımı yok. Tek komut:

```powershell
python -m experiments.analyze
python -m experiments.analyze --profiles data/profiles_istanbul.csv --out results/analysis_istanbul
```

Varsayılan koşu `results/analysis/` altına ham satırlar (`runs.csv`), ortalama ve
örneklem sapması (`summary.csv`), `seasons.png`, on `sensitivity_*.png`,
`behavior_bills.png` ve `evidence.md` (PSD 9.1: kriter, ölçülen değer, hangi test) yazar. `results/`
git'e girmez; aşağıdaki tablo bu koşunun metnidir.

Koşul: 10 ajan (%60 prosumer), 3 gün, sentetik profil. Yaz = yılın 172. günü, kış = 355. Ekonomi
karşılaştırması `logging` ve `cda`. Her mevsimde ilk seed ile bir `cda_zmq`
(10 ajan, tcp) faturanın `cda` ile aynı olduğunu doğrular; 50 düğüm tcp
denenmez (Windows'ta bilinen sınır, ölçüm `inproc`). Batarya, adım başındaki
doluluğa göre fazlanın veya açığın bir payını alır; kalan piyasaya gider.
Sentetikte seed hem profil gürültüsünü hem aktivasyon sırasını değiştirir.
CSV profilde enerji serisi dosyadan gelir; seed yalnız aktivasyon sırasını
değiştirir.

Mevsimler, seed 42–49 (n=8). Bağımlılık = şebeke alımı / tüketim.

| Mevsim | Bağımlılık baseline → P2P | Azalma | Talep karşılama | Tasarruf (TL / 3 gün) |
|---|---|---|---|---|
| Yaz | %45.9 → %20.8 | %54.3 ± 3.1 | 0.543 ± 0.031 | 105.5 ± 20.5 |
| Kış | %57.7 → %43.5 | %24.6 ± 2.3 | 0.246 ± 0.023 | 60.1 ± 9.8 |

Yaz azalması sekiz seed'de %54.3, kış %24.6. `cda_zmq` her iki mevsimde `cda`
ile aynı işlemleri ve faturayı verdi, mesaj kaybı 0. Kısıt ihlali 0, en büyük
enerji dengesi hatası 8.9e-16 kWh. Kalibrasyondan önceki model yazın %47.7,
kışın %10.0 veriyordu; neyin ne kadar değiştirdiği "Kalibrasyon" bölümünde.

Duyarlılık yazın, tek faktör, seed 42–46 (n=5). Y ekseni bağımlılık azalması.
Varsayılan nokta (10 kWh, %60, 5 kW, 3.24 / 1.20 TL, seviye CV'si 0.3,
etkinlik payı 0.3) bu beş seed'de %53.7 ± 3.1; sekiz seed'lik mevsim
satırından farkı seed sayısından gelir.

| Faktör | Değerler | Azalma |
|---|---|---|
| Batarya | 2, 5, 10, 20 kWh | %45.3, %51.0, %53.7, %53.7 |
| Prosumer oranı | 0.2, 0.4, 0.6, 0.8, 1.0 | %48.2, %54.1, %53.7, %46.0, %1.9 |
| PV tepe | 2, 5, 8 kW | %41.0, %53.7, %56.3 |
| Perakende fiyat | 2.0, 3.24, 5.0 TL/kWh (feed-in 1.20) | Azalma hep %53.7; tasarruf 37.5, 95.5, 177.9 TL |
| Geri alım fiyatı | 0.494, 1.20 TL/kWh (perakende 3.24) | Azalma hep %53.7; tasarruf 128.5, 95.5 TL |
| Evler arası tüketim yayılımı (seviye CV'si) | 0.17, 0.3, 0.5 | %54.0 ± 2.5, %53.7 ± 3.1, %53.3 ± 4.0 |
| Etkinlik payı | 0, 0.3, 0.5 | %51.9 ± 1.5, %53.7 ± 3.1, %54.7 ± 4.2 |

Oran 1.0 iken her hane üretici olduğu için baseline zaten düşüktür ve azalma
%1.9 ± 0.7 kalır.

Kapasite 0 kabul edilmez (`Battery`). Tarife, sabit marj bandın içinde kaldığı
için eşleşen kWh'yi değiştirmez; değişen, topluluğun TL tasarrufudur. Bu yüzden
iki tarife grafiğinin ikinci paneli tasarruftur. Son iki satır kalibrasyonla
gelen iki varsayımın (bkz. "Kalibrasyon") etkisini ölçer: ikisi de azalmayı
en çok ~2 puan oynatır, seed sapmasının içinde.

Bu koşu: 7 Aralık 2026, `calibration` dalı (0c55e89), macOS 26.6.2 arm64,
Python 3.13.1; 417 koşu hatasız, 40 sn. Mutlak süreler makineye göredir.

Gerçek profil aynı betikle, kalibre edilmiş tarifeyle (3.24 / 1.20) koşuldu
(`results/analysis_istanbul/`): 7 Aralık 2026, `edge-cases` dalı (eb6d016),
macOS 27.2.1 arm64, Python 3.13.1; 417 koşu hatasız, ~2 dk. Girdi: Ausgrid
Solar Home 2012–2013 ve İstanbul PVGIS 2019. Ayarlar
`microgrid/profiles/real_data.py` içinde: yarım saat iki eşit 15 dakikaya
bölünür, tüketim ~6.6 kWh/gün olacak şekilde tek katsayıyla ölçeklenir
(dosyada 6.58), tarihler 182 gün kaydırılır, PV = PVGIS kW/kWp × hanenin
kWp'si (dosyada ortalama 19.7 kWh/gün). Yaz penceresi 2013-06-21, kış
2013-12-21. OPSD ana sonuç değildir. Resmi Ausgrid sayfası dosyayı artık
vermediği için kullanılan kopya
[pierreh.eu](https://pierreh.eu/downloads/Ausgrid_solar_home_data.zip)
üzerindeki arşivdir (`Solar home 2012-2013.csv`). Arşivin README'sine göre
Ausgrid veriyi 2014'te CC BY 3.0 Australia lisansıyla yayımladı. SHA-256
(7 Aralık 2026): zip `5a766f52b6c8b3b72730380f4422e478934bc94640a4b089dd0e0e3c055c5d82`,
CSV `e4be46b3c9991c65735a9545319a2f1c33be8e639c75a17a88e0323a8e5098be`.

Bu profilde her alış fiyatı her satış fiyatının üstündedir, toplam eşleşen
kWh aktivasyon sırasından bağımsızdır. Seed'ler aynı sayıyı verdiği için
sapma 0'dır. `cda_zmq` yine `cda` ile aynı faturayı verdi, kayıp 0, kısıt
ihlali 0.

| Mevsim | Bağımlılık baseline → P2P | Azalma | Talep karşılama | Tasarruf (TL / 3 gün) |
|---|---|---|---|---|
| Yaz (21 Haziran) | %56.0 → %30.8 | %44.9 | 0.449 | 90.8 |
| Kış (21 Aralık) | %68.3 → %57.8 | %15.3 | 0.153 | 69.0 |

Kalibrasyon bu profilde tüketimi ve PV'yi değiştirmez (ikisi de dosyadan
gelir); enerji sütunları önceki koşuyla aynıdır. Yalnızca tasarruf değişti:
perakende 3.50 iken 102.3 / 77.8 TL'ydi. Oran (0.887) fiyat bandının
daralmasına (2.30 → 2.04 TL/kWh) eşittir.

### Yıllık koşu

Yukarıdaki sonuçlar 3 günlük pencerelerden. Kriter 4'ün ölçümü (Mimari §8)
"CSV verisinin tamamıyla koşu hatasız biter" der. Bu yüzden iki profil de
365 gün (35 040 adım) kesintisiz koşuldu. Yeni kod yok; komutlar:

```
python -m experiments.perf_scale --agents 10 --days 365 --profiles data/profiles_istanbul.csv --start "2012-12-30 00:00:00"
python -m experiments.perf_scale --agents 10 --days 365 --seed 42
```

**Koşul:** 10 ajan (6 prosumer + 4 consumer), üç backend, kalibre edilmiş
model. Gerçek profil: Ausgrid + PVGIS dosyasının tamamı (2012-12-30 →
2013-12-29, kaydırılmış takvim). Sentetik: 21 Haziran'dan başlar, yılı sarar.
7 Aralık 2026, `yearly-run` dalı, macOS 27.2.1 arm64 (Apple M3), Python 3.13.1.

**Doğruluk (kriter 4):** Altı koşunun hepsi hatasız bitti. Kısıt ihlali 0,
adım başına enerji dengesi hatası ≤ 1.8e-15 kWh, Mesa-SimPy saati ayrışmadı.
`cda_zmq` iki profilde de `cda` ile aynı işlemleri ve faturayı verdi (gerçek
61 987, sentetik 78 873 işlem). Mesaj kaybı, zaman aşımı, NACK ve geç mesaj 0.
Fallback 0 kWh.

**Sonuç (yıl toplamı, `logging` → `cda`):**

| Profil | Bağımlılık | Azalma | Consumer faturasında azalma | Topluluk tasarrufu (TL / yıl) | Yerel takas (kWh / yıl) |
|---|---|---|---|---|---|
| Gerçek (Ausgrid + PVGIS) | %59.6 → %45.5 | %23.5 | %12.2 | 6987.5 | 3425.2 |
| Sentetik, seed 42 | %49.8 → %29.4 | %40.9 | – | 10019.6 | – |
| Sentetik, seed 42–49 | %48.7 → %29.5 | %39.4 ± 2.6 | %17.8 | 9895.5 | 4850.7 |

Seed 42–49 satırı ve aylık tablo repo dışı bir betikle, aynı config'lerle
koşulup DataCollector çıktısından aya bölündü (`logging` ve `cda`). Betiğin
yıl toplamı gerçek profilde `perf_scale` ile birebir aynı (6987.5 TL, %23.5).
Gerçek profilde seed yalnızca aktivasyon sırasını değiştirir ve sonuç
değişmez (yukarıda), bu yüzden tek koşu.

**Ay ay azalma** (sentetik: seed 42–49 ortalaması; gerçek: tek koşu):

| Ay | Sentetik | Gerçek | | Ay | Sentetik | Gerçek |
|---|---|---|---|---|---|---|
| Ocak | %26.0 | %9.4 | | Temmuz | %54.3 | %38.8 |
| Şubat | %31.6 | %13.5 | | Ağustos | %50.3 | %42.7 |
| Mart | %39.5 | %24.7 | | Eylül | %43.8 | %34.5 |
| Nisan | %44.7 | %30.5 | | Ekim | %36.2 | %24.7 |
| Mayıs | %49.1 | %37.4 | | Kasım | %28.2 | %16.7 |
| Haziran | %54.8 | %41.7 | | Aralık | %24.3 | %12.2 |

- **3 günlük pencereler yılı doğru temsil ediyor.** Sentetik Haziran %54.8
  (3 günlük yaz penceresi %54.3), Aralık %24.3 (kış penceresi %24.6). Yıl
  ortalaması iki pencerenin arasında: %39.4.
- **Gerçek profilde azalma her ay daha düşük.** Yıllık %23.5. Bu profil
  Avustralya hanelerinden gelir ve kış ayları daha zayıf (Ocak %9.4).
- **Consumer faturası yılda %12–18 azalıyor.** Gerçek profilde %12.2,
  sentetikte %17.8. Literatürdeki yıllık ~%12.4 ile aynı mertebede (aşağıda).

**Batarya yıpranması:** Yılda kapasitenin ortalama %0.44'ü (sentetik) ve
%0.49'u (gerçek) gidiyor; evden eve %0.21–0.70. Bu, 41–139 eşdeğer tam döngü
demek (ortalama 88 ve 98). Günde bir tam döngü yılda 365 olurdu; batarya kuralı
fazlanın ve açığın yalnızca bir payını bataryaya verdiği için batarya az
çalışıyor (bkz. "Kısıtlar"). `fade_loss_kwh` KPI'ı 0 çıkar: kapasite kaybını
değil, küçülen kapasiteye sığmayıp kırpılan enerjiyi sayar; SoC üst sınırı
0.95 olduğu için kırpma olmadı. Ölçüm `cda` koşusunun sonunda bataryaların
`capacity_kwh` / `nominal_capacity_kwh` oranından alındı.

**Süre:** Yıllık koşu adım başına p50 8–11 ms (`logging`, `cda`) ve 21–23 ms
(`cda_zmq`) sürdü; 3 günlük koşuda 0.24 ms ve 3.06 ms. Koşu başına 5–14
dakika. Sebebi ölçüldü: `LoggingMarket.orders_at` o adımın emirlerini
bulmak için koşunun bütün emir geçmişini tarıyor ve her adımda birkaç kez
çağrılıyor. Adım süresi koşu uzadıkça büyüyor (10 ajan, `logging`: 3 günde
0.28, 30 günde 0.61 ms). Sonuçları etkilemez. Emirleri adıma göre
indekslemek bunu düzeltir; piyasa koduna dokunduğu için yapılmadı. Yıllık
koşuda bile adım p95'i 43 ms, 15 dakikalık adımın çok altında.

## Kalibrasyon

Testler modelin tutarlı olduğunu gösterir, gerçekçi olduğunu değil. Sentetik
profiller gerçek veriyle karşılaştırıldı (`python -m experiments.validate`,
indirme adımları `data/README.md`'de) ve iki büyük sapma bulundu. Ekip kararıyla
(6 Aralık 2026) model gerçek veriye göre düzeltildi; eski rakamlar yalnızca
aşağıdaki öncesi/sonrası tablosunda kalır.

**Ne değişti:**

| Konu | Önce | Sonra | Kaynak |
|---|---|---|---|
| PV, aylık kWh/kWp/gün | NASA POWER temelli tablo; yazın PVGIS'in %15–22 üstünde (19 yılın her birinde) | PVGIS 5.3 İstanbul, 30° güney, 2005–2023 ortalaması: 2.00 … 5.41 … 1.90; yıllık 1358 kWh/kWp | [PVGIS](https://re.jrc.ec.europa.eu/pvg_tools/en/) |
| Bulut çarpanı ortalaması | 0.9 varsayılıyordu; kırpma yüzünden gerçekte 0.877, model tablosunun %2.5 altındaydı | Kırpılmış normalin ortalaması kapalı formda (`mean_cloud_factor`) | Hesap |
| Tüketim eğrisi | Taban + sabah ve akşam Gauss tepesi; 11–15 arası pay %10 | EPİAŞ mesken profil katsayıları 2021, İstanbul (Boğaziçi + Anadolu Yakası), tek zamanlı, ay ay; 11–15 arası pay %21–24 | EPİAŞ "Ağırlıklandırılmış Profil Katsayıları" |
| Günlük tüketim | 6.55 kWh | 6.89 kWh (2516 kWh/yıl) | ELDER 2023 mesken tüketimi 66.20 TWh / TÜİK 2023 26 309 332 hane |
| Evler arası fark | Ölçek uniform 0.7–1.3 (CV 0.17) | Seviye lognormal (ortalama 1, CV 0.3), ±1 saat kayma, günde 4 bir saatlik etkinlik (günlük enerjinin %30'u) | Varsayım; etkinlik payı OPSD'ye göre ayarlandı (aşağıda) |
| `night_shift` | Gece ×1.75, sabah tepesi 0 | Standart gün 9 saat ileri (uyku 23–07 yerine 08–16) | Varsayım |
| `low_usage` | Ölçek ×0.6, akşam ×0.5 (günlük 0.48) | Ölçek ×0.65 | Almanya/Hollanda tek kişilik hane oranı 0.64–0.66 |
| Perakende fiyat | 3.50 TL/kWh | 3.24 TL/kWh (4 Nisan 2026 tek zamanlı mesken, düşük kademe, vergiler dahil) | EPDK kararı 14461, perakende fiyat sitelerinden; EPDK'nın kendi sayfası bulunamadı |
| Geri alım fiyatı | 1.20 | 1.20 (değişmedi) ve 0.494 duyarlılığı | 2026 kaynağı bulunamadı (aşağıda) |

**Evler arası fark neden böyle.** EPİAŞ eğrisi milyonlarca evin ortalamasıdır:
en yüksek saati günün ortalama saatinin ~1.2 katı. Tek bir gerçek ev ~3 kat
(OPSD, Konstanz, ısı pompasız 4 ev, 2474 gün: ortalama 2.99). Her eve EPİAŞ
eğrisini vermek topluluğu gerçekte olduğundan pürüzsüz yapardı. Bu yüzden her
ev her gün dört bir saatlik etkinlik yaşar; saatleri ayın EPİAŞ payıyla
orantılı çekilir, böylece beklenen gün saat bazında tam EPİAŞ eğrisidir ve her
günün enerjisi korunur. Etkinlik payı 0.3 bu tek ev oranını 3.03 yapar.
Çekilişler ayrı bir akıştan (`HOME_STREAM`) ve ev seed'i ile gün numarasından
gelir; `model.rng`'nin sırası değişmez (Değişmez kural 5).

**Kabul ölçümü** (`validate.py`, 1000 standart ev, seed 42, her ayın ilk günü,
gürültü kapalı): ev ortalamasının EPİAŞ eğrisiyle korelasyonu 0.985–0.990,
11–15 payı farkı −0.20 … +0.04 puan, günlük enerji CV'si 0.295, tek ev
tepe/ortalama 3.01–3.05. PV (5 seed, bir yıl): aylık fark −%0.40 … +%0.24,
yıllık −%0.03. Bu iki uyum bağımsız bir doğrulama değildir, çünkü tablolar
aynı veriden alındı. Bağımsız kontrol OPSD'dir (EPİAŞ'tan bağımsız, Alman
evleri): PV'siz evlerle eğri korelasyonu residential2'de 0.62 → 0.68,
residential5'te 0.63 → 0.78.

**Öncesi ve sonrası.** 10 ajan, 3 gün, seed 42–49 (n=8), `logging` ile `cda`.
Satırlar birikimli: her biri bir öncekine bir değişiklik ekler (ara commit'ler
ayrı worktree'lerde koşuldu).

| Model | Yaz azalma | Kış azalma | Yaz tasarruf (TL) | Kış tasarruf (TL) |
|---|---|---|---|---|
| Öncesi (`main` 2f9da10) | %47.7 ± 1.6 | %10.0 ± 0.6 | 96.0 ± 7.9 | 29.7 ± 2.4 |
| + PV tablosu (32ae48c) | %44.0 ± 1.8 | %11.8 ± 0.6 | 89.8 ± 7.4 | 33.2 ± 2.7 |
| + EPİAŞ tüketimi (7cb34c7) | %54.3 ± 3.1 | %24.6 ± 2.3 | 119.0 ± 23.1 | 67.7 ± 11.1 |
| + 2026 tarifesi = sonrası | **%54.3 ± 3.1** | **%24.6 ± 2.3** | **105.5 ± 20.5** | **60.1 ± 9.8** |

PV düzeltmesi yaz PV'sini azalttı (−3.7 puan) ve kış PV'sini artırdı (+1.8):
eski tablo kışın PVGIS'in altındaydı. En büyük etki tüketim eğrisinden geldi:
Türkiye'de evler gündüz daha çok tüketiyor, güneş enerjisi komşuda daha çok
kullanılıyor (yaz +10.3, kış +12.8 puan). Tarife enerjiye dokunmaz, yalnızca
TL'yi değiştirir. Koşul: 7 Aralık 2026, macOS 26.6.2 arm64, Python 3.13.1.

### Literatürle karşılaştırma

Sonucumuz benzer çalışmalarla aynı büyüklükte mi? (Model Doğrulama Planı,
Aşama 6.) Konut P2P çalışmalarının çoğu bizim ana ölçümüz olan "P2P'siz
duruma göre şebeke bağımlılığındaki azalma"yı değil, maliyet azalmasını
raporluyor. Bu yüzden aynı türden ölçüleri kendi koşularımızdan da çıkardık:
10 ajan, seed 42–49 (n=8), `logging` ile `cda`, 7 Aralık 2026. Yaz ve kış 3
günlük pencere, yıl 365 gün ("Yıllık koşu").

| Ölçü | Yaz | Kış | Yıl |
|---|---|---|---|
| Bağımlılıktaki azalma | %54.3 ± 3.1 | %24.6 ± 2.3 | %39.4 ± 2.6 |
| Öz yeterlilik (1 − bağımlılık), P2P'siz → P2P'li | 0.54 → 0.79 | 0.42 → 0.57 | 0.51 → 0.71 |
| Consumer'ların toplam faturasındaki azalma | %23.3 ± 0.8 | %12.5 ± 0.6 | %17.8 |
| PV üretimi / tüketim | 2.29 | 0.85 | 1.69 (seed 42) |

Gerçek profilde (Ausgrid + PVGIS) yıllık azalma %23.5, consumer faturasındaki
azalma %12.2.

Özetini okuyabildiğimiz kaynaklar:

| Çalışma | Koşul | Sonuç | Karşılaştırma |
|---|---|---|---|
| Long, Wu, Zhou, Jenkins (2018), *Applied Energy* 226:261–276 ([özet](https://ideas.repec.org/a/eee/appene/v226y2018icp261-276.html)) | Konut topluluğu, PV + batarya, optimizasyonla batarya kontrolü; yıllık | Topluluk enerji maliyeti %30 düşük; consumer faturası ~%12.4 düşük | Geleneksel peer-to-grid (P2P'siz) |
| Dwivedi vd. (2022), [arXiv:2212.02318](https://arxiv.org/abs/2212.02318) | IEEE 123 baralı besleyicide bir mikrogrid, evlerin PV ve depolaması, işbirlikçi oyun kuramı; yıllık | Toplam maliyette %5.81 fayda | Özette belirtilmemiş |
| Saxena vd. (2019), [arXiv:1907.12370](https://arxiv.org/abs/1907.12370) | Konut topluluğu, çift taraflı açık artırma, blokzincir | Haftalık %6 tasarruf, tepe talepte %46 azalma | Özette belirtilmemiş |

**Değerlendirme:**
- **Fatura azalması aynı büyüklükte.** Yıllık consumer faturasındaki azalma sentetik profilde %17.8, gerçek profilde %12.2. Long vd.'nin yıllık ~%12.4'üyle aynı mertebede; sentetik profil biraz daha yüksek.
- **Topluluk maliyeti karşılaştırılamıyor.** Yazın topluluk şebekeye sattığından fazla kazanıyor, yani faturası negatif. Bu durumda "%30 düşük" gibi bir yüzde anlamsız.
- **Yaz azalması (%54) bulduğumuz diğer rakamların üstünde.** Sebebi büyük olasılıkla Haziran'da PV'nin tüketimin 2.3 katı olması: satılacak fazla bol, kısıtlayan alıcı tarafı. Kışın PV/tüketim 0.85 ve azalma %25.
- **Bizi iyimser yapan varsayımlar:** Ağ kaybı yok, iletişim kayıpsız. Fatura 15 dakikalık; aylık mahsuplaşma modellenmedi (aşağıda).
- **Karşılaştırmanın sınırı:** Okuyabildiğimiz özetlerin hiçbiri bizim tanımımızla bir "P2P'siz bağımlılık" rakamı vermiyor. Bu yüzden ana sonucumuz için doğrudan bir literatür aralığı veremiyoruz; aralık yalnızca fatura üzerinden kurulabildi.

### Kısıtlar

- **Mahsuplaşma aylık, model 15 dakikalık.** Meskende ihtiyaç fazlası aynı ay
  içinde çekilen enerjiyle mahsup edilir (2 Nisan 2026, RG 33212; mesken dışı
  tesislerde saatlik oldu). Model her adımda fazlayı geri alım fiyatından satar,
  eksiği perakendeden alır. Bu yalnızca TL'yi etkiler, bağımlılık azalmasını
  etkilemez. Aylık mahsuplaşmada şebeke bir tür bedava depo gibi davrandığı
  için P2P'nin parasal faydası muhtemelen daha düşüktür; bu ölçülmedi.
- **Geri alım fiyatının 2026 kaynağı yok.** Kaynaklar mesken için TL/kWh
  vermiyor; biri "tek zamanlı aktif enerji fiyatı" diyor (düşük kademe ~0.494).
  Model 1.20'yi korur, 0.494 duyarlılık olarak koşulur (tasarruf 95.5 → 128.5 TL).
- **Kademeli tarife modellenmedi.** Günde 8 kWh üstü ~4.86 TL/kWh. Ortalama ev
  (6.89) altında kalır; `ev_owner` evleri (+~3.8 kWh) üstüne çıkabilir.
- **EPİAŞ verisi 2021.** Model 2026'yı temsil eder; yük şeklinin beş yılda az
  değiştiği varsayılır. Bölge ortalaması iki şirketin ağırlıksız ortalamasıdır
  (dosyalarda abone sayısı yok); Türkiye geneliyle fark saat başına en çok 0.39 puan.
- **Evler arası fark Alman verisine dayanır.** Seviye CV'si, kayma ve etkinlik
  payı varsayımdır; tek ev ölçüsü 5 Alman evinden gelir. OPSD'de neredeyse
  düz günler de var (tepe/ortalama 10. yüzdelik 1.88), modelde yok (2.56).
  İki duyarlılık (seviye CV'si, etkinlik payı) azalmayı en çok ~2 puan oynatır.
- **Tip parametreleri hâlâ varsayım** (`night_shift` kayması, `home_office`,
  `ev_owner`, fiyat tipleri); yalnızca `low_usage` bir kaynağa dayanır, o da
  Avrupa verisi.
- **Batarya payı göreli doluluğa bakar, büyük bataryada bağımlılık artar.**
  Batarya, açığın "doluluk × açık" kadarını karşılar (`strategy.battery_target`).
  Çok büyük bir batarya orta dolulukta kalır ve içinde bol enerji varken açığın
  yalnızca yarısını karşılar. Baseline bağımlılığı (`logging`, 10 ajan, 3 gün,
  yaz, seed 42–46) kapasiteye göre: 2 kWh %50.4, 5 kWh %45.3, 10 kWh %43.1,
  13.5 kWh %42.9, 20 kWh %43.2, 30 kWh %44.1, 50 kWh %45.6, 100 kWh %47.7,
  200 kWh %49.0. Ev bataryası aralığında (5–20 kWh) etkisi küçüktür; 30
  kWh'nin üstündeki sonuçlar gerçekçi değildir. Kural değiştirilmedi (karar:
  Erol, 7 Aralık 2026). Model Doğrulama Planı, Aşama 4.
- **Bataryasız prosumer yok.** Python modelinde her prosumer'a batarya verilir;
  0 kWh reddedilir. Web sayfası bataryasız prosumer'a izin verir.
- **Gerçek profil Avustralya hanelerinden gelir.** Hat tüketimi 6.6
  kWh/gün'e ölçekler ve tarihleri 182 gün kaydırır; gün içi şekil Türk
  hanesininki değildir. Ana sonuç sentetik (kalibre) profildir.

## Davranış çeşitliliği

Varsayılan koşuda bütün haneler aynı kuralla karar verir: aynı yük eğrisi
(evler arası seviye, kayma ve günlük etkinlik farkıyla), aynı marj. Bu durumda her alış fiyatı her
satış fiyatının üstünde kalır ve CDA'nın fiyat önceliği sonucu belirlemez.
`BehaviorConfig` (`microgrid/config.py`) hanelerin bir kısmına farklı bir
davranış tipi verir. İki bağımsız eksen vardır:

- **Tüketim tipi:** ev nasıl yaşıyor. Yalnızca sentetik profilde uygulanır;
  CSV profilde tüketim dosyadan gelir, tip yok sayılır ve bir uyarı basılır.
- **Ticaret tipi:** ev nasıl fiyat veriyor.

Varsayılan kapalıdır: iki oran da 0 iken çıktı, altın kayıtla bit düzeyinde
aynıdır (`tests/test_model.py::test_behavior_off_matches_golden`). Kayıt ilk
olarak bu özellik eklenmeden önceki `main` (df443f8) üzerinde alındı;
kalibrasyonun her aşamasında bilinçli olarak yeniden kaydedildi (gerekçeleri
testin yorumunda).

```python
from microgrid.config import BehaviorConfig, SimulationConfig

config = SimulationConfig(
    behavior=BehaviorConfig(consumption_share=0.3, trading_share=0.2),
)
# Yalnızca belirli tipler: ağırlığı 0 olan tip atanmaz.
only_night = BehaviorConfig(trading_share=0.34, trading_weights={"night_seller": 1.0})
```

**Atama.** Her eksende `k = ⌊oran × uygun ev sayısı + 0.5⌋` ev tekrarsız
seçilir, her birine o eksenin ağırlıklarıyla bir tip verilir; tip eve uygun
değilse ağırlıklar uygun tipler arasında yeniden normalize edilir. `k = 0`
çıkarsa uyarı basılır. Satıcı fiyat tipleri (`opportunist`, `cheap_seller`)
yalnızca prosumer'a, `night_seller` yalnızca bataryalı prosumer'a verilir;
diğerleri her eve uygundur. Atama ortak `model.rng`'den çekmez: ayrı bir
üretici (`SeedSequence([seed, BEHAVIOR_STREAM])`, eksen başına bir alt akış)
kullanır. Ortak üreticiden çekseydi bütün profil gürültüsü kayar ve aynı seed
farklı sonuç verirdi. Atama yalnızca seed'e bağlı olduğu için baseline
(`logging`) koşusu aynı evlere aynı tipleri verir. Tipler STATUS mesajına
girmez (protokol v2 dondurulmuş); komşular yalnızca teklifleri görür.

### Tipler

Tablodaki sayılar, `low_usage` dışında, **varsayımdır**; ölçülmüş ya da
kaynağa dayanan değerler değildir. Fiyatlar varsayılan tarifededir (bant =
3.24 − 1.20 = 2.04 TL/kWh). Tüketim tipleri EPİAŞ temel eğrisinin ve evin
kendi farkının (seviye, kayma, etkinlikler) üstüne uygulanır.

| Tüketim tipi | Ne değişir | Parametre |
|---|---|---|
| `night_shift` | Gündüz uyur, gece uyanık | Standart gün 9 saat ileri kayar (evin kendi kaymasına eklenir), günlük enerji aynı (varsayım) |
| `home_office` | Mesai saatinde evde | 09:00–17:00 arası yük ×1.5 (varsayım) |
| `ev_owner` | Elektrikli araç akşam şarj olur | Ek tepe 1.5 kW, 21:30, σ 1 saat, ~3.8 kWh/gün (ev ölçeğiyle büyümez; varsayım) |
| `low_usage` | Tek kişilik ya da yaşlı hane | Ölçek ×0.65 (Almanya/Hollanda tek kişilik hane oranı 0.64–0.66) |

| Ticaret tipi | Kime | Fiyat (varsayım) |
|---|---|---|
| `opportunist` | Prosumer | Satış marjı 0.9 → ask ~3.04, doluluktan bağımsız |
| `cheap_seller` | Prosumer | Satış marjı 0.05 → ask ~1.30, doluluktan bağımsız |
| `eager_buyer` | Herkes | Alış marjı 0 → bid 3.24, doluluktan bağımsız |
| `bargain_buyer` | Herkes | Alış marjı 0.9 → bid ~1.40, doluluktan bağımsız |
| `night_seller` | Bataryalı prosumer | 20:00–00:00 penceresinde depodan satar, ask ~2.63, yedek doluluk 0.30 |

Doluluktan bağımsız fiyat (`soc_pricing=False`) yalnızca fiyatı sabitler;
bataryanın fazladan ve açıktan aldığı pay standart evdeki gibi kalır.
`night_seller` pencere dışında fazlanın tamamını depolar. Pencere içinde
bataryadan yalnızca 0.30 yedeğin üstündeki enerjiyi çıkarır: bu enerji önce
evin kendi açığını karşılar, kalanı satılır. Doluluk yedeğe inince açık
piyasadan alınır. Pencere dışında açık varsa standart kural geçerlidir.

Tek yerde toplu varsayımlar tablosu:

| Değer | Nerede | Kaynak |
|---|---|---|
| 9 saat kayma | `night_shift` | Varsayım |
| Gündüz yükü ×1.5 (09–17) | `home_office` | Varsayım |
| 1.5 kW, 21:30, σ 1 saat | `ev_owner` | Varsayım |
| Ölçek ×0.65 | `low_usage` | Almanya/Hollanda verisi (Model Doğrulama Planı, Aşama 2) |
| Seviye CV 0.3, kayma ±1 saat | Bütün evler (`HomeSpreadConfig`) | Varsayım; duyarlılık Faz 6'da |
| Günde 4 etkinlik, enerjinin %30'u | Bütün evler (`HomeSpreadConfig`) | OPSD tek ev tepe/ortalamasına ayarlandı; duyarlılık Faz 6'da |
| Marj 0.9 / 0.05 (satış), 0 / 0.9 (alış) | Fiyat tipleri | Varsayım |
| 20:00–00:00, ask marjı 0.7, yedek 0.30 | `night_seller` | Varsayım, gerekçeli: pencere haziran gün batımından sonra ve EPİAŞ yaz akşam tepesinde (21:00); ask bataryasız tüketicinin bid'inin (2.73) altında. Yedek varsayım |
| Aykırı tipler arasında eşit ağırlık | `*_weights` | Varsayım |

### Eşleşme oranı

`metrics.py` her adımda **uyumlu hacmi** (`CompatibleKwh`) hesaplar: o
adımın emirleriyle, bir alışın fiyatı kendisine eşit ya da düşük her satışla
eşleşebildiği en büyük toplam hacim. Eşleşme oranı = Σ yerel kWh / Σ uyumlu
kWh (`match_rate`); `min_step_match_rate`, uyumlu hacmi olan adımlar
arasındaki en düşük oran (Mimari §8, kriter 3: her adımda > 0.5). Oran 1'i
geçemez. Tip bazlı fatura (`bill_<eksen>_<tip>_tl`) o tipteki evlerin
ortalama faturasıdır; `bill_saving_*` aynı seed'in baseline'ına göre ev
başına tasarruftur.

### Sonuçlar

`python -m experiments.analyze` üç yeni ekseni de koşar: `trading_share`,
`consumption_share` (0, 0.1, 0.2, 0.3, 0.5) ve `margin` (standart tipin iki
marjı, 0.25, 0.5, 0.75, 1.0; tipler kapalı). `trading_share` 0.2 kışın da
koşar. Her eksende ilk seed ve bir değerle bir `cda_zmq` koşusu yapılır.
Grafikler `sensitivity_trading_share.png`, `sensitivity_consumption_share.png`,
`sensitivity_margin.png` (ikinci panel eşleşme oranı) ve `behavior_bills.png`.

**Koşul:** sentetik profil (kalibre edilmiş model), 10 ajan (6 prosumer, 4
tüketici), 3 gün, yaz (gün 172) ve `trading_share` 0.2 için kış (gün 355),
seed 42–46 (n=5), ortalama ± örneklem sapması, `cda` (baseline `logging`).
macOS 27.2.1 arm64, Python 3.13.1, 7 Aralık 2026, `night-seller` dalı
(gece satıcısının yeni penceresi ve fiyatıyla). Tam analiz 417 koşu hatasız;
kısıt ihlali 0, en büyük enerji dengesi hatası 1.8e-15 kWh; `cda_zmq` kontrollerinin hepsi `cda` ile aynı
işlemleri ve faturayı verdi, mesaj kaybı 0. Varsayılan nokta (oranlar 0, marj
0.25) yukarıdaki Faz 6 duyarlılık tablosuyla aynı: %53.7 ± 3.1.

| Eksen | Değer | Bağımlılık baseline → P2P | Azalma | Eşleşme oranı | En kötü adım |
|---|---|---|---|---|---|
| `trading_share` | 0 | %43.1 → %19.9 | %53.7 ± 3.1 | 1.000 | 1.000 |
| | 0.1 | %43.5 → %20.0 | %53.7 ± 3.9 | 1.000 | 1.000 |
| | 0.2 | %44.3 → %20.2 | %54.3 ± 3.6 | 0.999 ± 0.001 | 0.747 |
| | 0.2 (kış) | %56.2 → %41.8 | %25.6 ± 2.2 | 0.998 ± 0.002 | 0.782 |
| | 0.3 | %43.9 → %20.2 | %53.9 ± 3.0 | 0.998 ± 0.003 | 0.605 |
| | 0.5 | %44.0 → %20.5 | %53.2 ± 3.7 | 0.999 ± 0.001 | 0.683 |
| `consumption_share` | 0.1 | %43.1 → %19.7 | %54.1 ± 3.2 | 1.000 | 1.000 |
| | 0.2 | %44.3 → %20.8 | %53.0 ± 6.5 | 1.000 | 1.000 |
| | 0.3 | %45.4 → %21.9 | %51.6 ± 2.5 | 1.000 | 1.000 |
| | 0.5 | %44.1 → %21.6 | %50.9 ± 2.3 | 1.000 | 1.000 |
| `margin` | 0.25, 0.5 | %43.1 → %19.9 | %53.7 ± 3.1 | 1.000 | 1.000 |
| | 0.75 | %43.1 → %21.8 | %49.3 ± 3.4 | 1.000 | 0.805 |
| | 1.0 | %43.1 → %43.1 | %0.2 ± 0.1 | 1.000 | 1.000 |

Kalibrasyondan önceki aynı tablo (5 Aralık 2026, `behaviors` dalı) varsayılan
noktada %47.2 veriyordu; eksenler boyunca eğilim aynı kaldı. Gece satıcısının
ilk tasarımıyla (18:00–23:00, ask ~3.04; `calibration` dalı, 0c55e89)
`trading_share` satırları 0.1 / 0.2 / 0.3 / 0.5 için %52.7 / %51.2 / %52.2 /
%51.5, kış %22.7 idi; tüketim ve marj satırları değişmedi (gece satıcısı yalnızca
ticaret ekseninde).

"En kötü adım", beş seed'in bütün adımları içindeki en düşük oran.
Tüketim tipleri baseline bağımlılığını da değiştirir (ev ne kadar ve ne
zaman tüketiyor), bu yüzden o eksende azalmanın yanında baseline da oynar.

Ne gösteriyor:

- **Fiyat, eşleşebilecek hacmi belirliyor; CDA o hacmi neredeyse tamamen
  eşleştiriyor.** Bütün haneler standartken eşleşme oranı her marjda 1.0.
  Marj 0.5'te en yüksek ask ile en düşük bid 2.22'de buluşur, kitap hâlâ
  kesişir; 0.75'te kesişen hacim azalır (en kötü adım 0.805), 1.0'da
  neredeyse hiç kalmaz ve azalma %0.2'ye iner. Kaybolan şey çoğunlukla
  eşleştirme verimi değil, uyumlu hacmin kendisi.
- **Ticaret tipleri karışınca CDA'nın sıralı eşleştirmesi görünür hale geliyor.**
  Emirler geldikçe eşleştiği için bazı adımlarda uyumlu hacmin bir kısmı
  kaçar: `trading_share` 0.3'te en kötü adım 0.605. Bu koşullarda bütün
  adımlar kriter 3'ün 0.5 eşiğinin üstünde.
- **Çeşitlilik 10 ajanda bağımlılık azalmasını değiştirmedi.** `trading_share`
  0 → 0.5'te %53.7 → %53.2, `consumption_share` 0 → 0.5'te %53.7 → %50.9;
  farklar bir sapmanın içinde, beş seed'le kesin bir eğilim söylenemez. 30
  ajanda ticaret tipleri azalmayı bir sapma kadar artırıyor (aşağıda).

Tip bazlı tasarruf (ev başına, 3 gün, baseline'a göre; yaz, ilgili oran 0.5).
Tipler arasında mutlak fatura değil tasarruf karşılaştırılır, çünkü fatura
evin prosumer ya da tüketici olmasına bağlıdır. Parantez içi sayı, beş seed
boyunca o tipin kaç eve atandığıdır; birkaç tipte örnek çok azdır ve bu
sıralama zayıf bir kanıttır.

| Ticaret tipi | Tasarruf (TL) | | Tüketim tipi | Tasarruf (TL) |
|---|---|---|---|---|
| `night_seller` (2) | 14.95 | | `home_office` (8) | 19.56 |
| `bargain_buyer` (10) | 12.37 | | `standard` (25) | 9.30 |
| `standard` (25) | 9.18 | | `night_shift` (5) | 8.57 |
| `eager_buyer` (10) | 6.39 | | `low_usage` (5) | 7.94 |
| `cheap_seller` (2) | 5.74 | | `ev_owner` (7) | 6.14 |
| `opportunist` (1) | 2.19 | | | |

- **Gece satıcısının akşam stratejisi işliyor.** Yazın standart evden fazla
  tasarruf ediyor (14.95'e karşı 9.18 TL); 3 günde sunduğu 110.8 kWh'nin 40.3
  kWh'ini yerelde sattı (iki ev × beş seed toplamı), bunun 7.4 kWh'i 20:00–00:00
  penceresinde 2.68–2.93 fiyatından, kalanı pencere dışında 1.30–2.22'den.
  Kışın (`trading_share` 0.2, üç atama) 44.7 kWh sunup 19.7 kWh sattı, 15.2
  kWh'i pencerede; tasarrufu 8.86 TL (standart 5.95).
- **İlk tasarım satamıyordu; sebebi fiyat ve zamanlamaydı.** Gece satıcısı
  önce 18:00–23:00 penceresinde ~3.04'ten (marj 0.9) satıyordu. İkisi de
  varsayımdı (Model Doğrulama Planı, Aşama 2). Sonuç: yazın 112.0 kWh sunup
  29.7 kWh sattı, yalnızca 0.3 kWh'i pencerede; tasarruf 8.70 TL. Kışın 51.3
  kWh sunup 4.4 kWh sattı, pencerede 0; tasarruf 1.14 TL. İki sebep ölçüldü
  (deneme betiği, `config.py` değişmeden, aynı koşul):
  - *Fiyat:* ~3.04'lük ask, bataryasız tüketicinin bid'inin (3.24 − 0.25 ×
    2.04 = 2.73) üstünde. Marj tek başına 0.7'ye inince kışın pencerede 15.5
    kWh sattı, yazın yalnızca 0.9.
  - *Zamanlama:* Yazın batarya 18:00–20:00 arasında boşalıyordu (33.7 + 8.7
    kWh sunuldu); güneş henüz batmamıştı ve daha ucuz satıcılar kitaptaydı. 20:00
    sonrası saatte ~20 kWh alış emri vardı, satıcı yoktu. Pencere tek başına
    20:00–00:00'a kayınca (marj 0.9) yazın 0.6 kWh sattı.

  İkisi birlikte değişince strateji iki mevsimde de işledi. Yeni değerler
  sonuca göre değil gerekçeyle seçildi (haziran gün batımı, EPİAŞ yaz akşam
  tepesi 21:00, tüketicinin bid'i); 30 ajanda 21:00–01:00 biraz daha iyi
  sonuç verdi ama seçilmedi. İlk tasarımın sonucu da bir bulgudur: pahalı ve
  erken satan ev, CDA'nın fiyat önceliğinde dışarıda kalır.
- **Fırsatçı satıcı neredeyse hiç satamıyor:** yaz 65.6 kWh sunup 1.1 kWh,
  kış 19.7 kWh sunup 1.1 kWh sattı. Kalan fazla feed-in fiyatından şebekeye gider.
- **Gündüz yükü olan ev en çok kazanıyor (`home_office`).** Olası sebep,
  ölçülmedi: mesai yükü yaz güneşiyle çakışıyor, ev o saatlerde komşu
  fazlasını perakendenin altında alabiliyor.

Tip bazlı satış hacimleri KPI değildir; `cda` koşusunun emir ve işlem
kaydından sayıldı (aynı koşul, seed 42–46). Atama yalnızca seed'e bağlı
olduğu için parantez içi sayılar kalibrasyon öncesiyle aynıdır; tasarruflar
değişti (öncesi: `home_office` 14.55, `bargain_buyer` 10.20, gece satıcısı
ilk tasarımıyla 146.6 kWh sunup 18.9 kWh sattı).

### 30 ajanla kontrol

10 evde oran 0.1 tek bir ev demek ve bazı tipler beş seed boyunca 1–2 kez
atanıyor. Sonuçların ölçeğe dayanıp dayanmadığını görmek için aynı eksenler 30
ajanla koşuldu (Model Doğrulama Planı, Aşama 5). Betik değişmedi; ajan sayısı
koşu anında verildi:

```
python -c "import sys, experiments.analyze as a; a.AGENTS = 30; sys.exit(a.main(['--seeds','42','43','44','45','46','--sweeps','trading_share','consumption_share','--skip-zmq','--out','results/validation/scale30']))"
```

**Koşul:** kalibre edilmiş model, 30 ajan (18 prosumer + 12 consumer) ve 10
ajan (6 + 4), 3 gün, yaz, seed 42–46 (n=5), `cda` (baseline `logging`). 7
Aralık 2026, macOS 26.6.2 arm64, Python 3.13.1. 130 koşu hatasız.

| Ölçü | 10 ajan | 30 ajan |
|---|---|---|
| Azalma, tipler kapalı | %53.7 ± 3.1 | %53.2 ± 2.4 |
| Azalma, `trading_share` 0.2 / 0.5 | %54.3 ± 3.6 / %53.2 ± 3.7 | %54.3 ± 1.8 / %55.7 ± 1.8 |
| Azalma, `consumption_share` 0.2 / 0.5 | %53.0 ± 6.5 / %50.9 ± 2.3 | %51.8 ± 2.1 / %51.4 ± 3.3 |
| Eşleşme oranı / en kötü adım, `trading_share` 0.2 | 0.999 / 0.747 | 0.999 / 0.857 |
| Eşleşme oranı / en kötü adım, `trading_share` 0.5 | 0.999 / 0.683 | 0.997 / 0.819 |

Tip başına tasarruf (ev başına TL, 3 gün, ilgili oran 0.5; parantez içi beş
seed boyunca atanan ev sayısı):

| Ticaret tipi | 10 ajan | 30 ajan | | Tüketim tipi | 10 ajan | 30 ajan |
|---|---|---|---|---|---|---|
| `standard` | 9.18 (25) | 11.95 (75) | | `standard` | 9.30 (25) | 10.30 (75) |
| `bargain_buyer` | 12.37 (10) | 12.92 (18) | | `home_office` | 19.56 (8) | 14.13 (21) |
| `night_seller` | 14.95 (2) | **29.38** (11) | | `low_usage` | 7.94 (5) | **13.67** (21) |
| `eager_buyer` | 6.39 (10) | 7.77 (24) | | `night_shift` | 8.57 (5) | 7.85 (22) |
| `cheap_seller` | 5.74 (2) | 5.41 (9) | | `ev_owner` | 6.14 (7) | 6.42 (11) |
| `opportunist` | 2.19 (1) | 1.19 (13) | | | | |

Tüketim sütunları ve 30 ajanda tipler kapalı satırı gece satıcısı değişikliğinden
etkilenmez; ticaret sütunları ve `trading_share` satırları yeni pencere ve
fiyatla yeniden koşuldu (`night-seller` dalı).

Ne gösteriyor:

- **Ana sonuç ölçekten bağımsız.** Tipler kapalıyken azalma 30 ajanda da %53
  civarında; en kötü adım 0.5 eşiğinin üstünde kalıyor. Tüketim tipleri azalmayı
  artırmıyor. Ticaret tipleri 30 ajanda azalmayı bir sapma kadar artırıyor
  (%53.2 → %55.7, oran 0.5): gece satıcısı akşam talebini yerelde karşılıyor.
  Beş seed'le bu fark kesin değil; ilk tasarımda aynı satır %50.9'du.
- **10 ajandaki tip sıralaması güvenilir değil.** Az atanan tiplerde sıralama
  değişti: `low_usage` 30 ajanda standart evin üstüne çıktı. Değişmeyenler:
  `night_seller` iki ölçekte de en çok kazanan ticaret tipi, `opportunist` en
  az kazanıyor (30 ajanda 648.4 kWh sunup 7.3 kWh sattı), `home_office`
  standart evin üstünde, `ev_owner` ve `night_shift` altında.
- **Gece satıcısının kazancı artık akşam satışından da geliyor.** 30 ajanda
  709.2 kWh sunup 360.4 kWh sattı; bunun 65.1 kWh'i pencerede (2.68–2.93),
  kalanı pencere dışında 1.30–2.24'ten. İlk tasarımda pencerede 2.9 kWh satmış,
  tasarrufu yine de en yüksek tip olmuştu (18.44 TL); o fark pencere dışındaki
  davranıştan geliyordu ve sebebi ayrıca ölçülmedi.

Tip bazlı satış hacimleri KPI değildir; `cda` koşusunun emir ve işlem kaydından
sayıldı (aynı koşul).

**Not: düşük tüketimli ev neden standart evden çok kazanıyor?**

Tablodaki sayı evin faturası değil, **P2P'nin eve getirdiği kazançtır**: aynı
evin P2P'siz faturası eksi P2P'li faturası. Düşük tüketimli bir ev elbette daha
az fatura öder; soru, komşularla takasın ona ne kadar kazandırdığıdır.

Bir ev iki yoldan kazanır:

- **Satarak:** Güneş paneli olan ev (prosumer) fazlasını şebekeye 1.20 TL'ye
  vermek yerine komşuya daha yüksek bir fiyata satar.
- **Alarak:** Ev, şebekeden 3.24 TL'ye almak yerine komşudan daha ucuza alır.

Düşük tüketimli ev kendisi az tükettiği için, panel sahibiyse elinde satacak
daha çok fazla kalır. Bu yüzden kazancı prosumer tarafında büyür. Panel sahibi
değilse daha az alır ve daha az kazanır. Ölçüm (30 ajan, `consumption_share`
0.5, yaz, 3 gün, seed 42–46, ev başına TL):

| Tip | Prosumer | Consumer | Hepsi |
|---|---|---|---|
| `standard` | 6.33 (46 ev; 3 günde 54.3 kWh fazla) | 16.58 (29 ev) | 10.30 (%61'i prosumer) |
| `low_usage` | 13.96 (15 ev; 3 günde 61.4 kWh fazla) | 9.72 (6 ev) | 12.75 (%71'i prosumer) |

- Düşük tüketimli **consumer** standart consumer'dan az kazanıyor (9.72'ye karşı
  16.58): daha az alıyor, komşudan ucuza alacağı enerji de az.
- Düşük tüketimli **prosumer** standart prosumer'ın iki katından fazla kazanıyor
  (13.96'ya karşı 6.33). Ortalamayı yukarı çeken bu.
- Henüz açıklanmayan kısım: fazlası yalnızca %13 büyük, kazancı iki katı. Muhtemel
  sebep fazlasının daha büyük kısmını komşuya satabilmesi ve gece daha az alması;
  bu iki şey ayrıca ölçülmedi.
- 10 ajanda düşük tüketimli prosumer yalnızca 2 ev (7.24'e karşı standart 8.05);
  ayrım yapmaya yetmez.
- "Hepsi" sütunu bütün evlerin ortalamasıdır (12.75). Yukarıdaki tablodaki 13.67
  önce her seed'in tip ortalamasını, sonra seed'lerin ortalamasını alır; sıralama
  aynı, rakam biraz farklı.

### Bulgular ve plandan sapmalar

- **`night_shift` artık bir kayma (kalibrasyon).** Önceki tanım (gece ×1.75,
  sabah tepesi 0) eski eğrinin sabah tepesine bağlıydı; EPİAŞ eğrisinde böyle
  bir tepe yok. Tip, standart günün 9 saat ileri kaymış hâlidir; test her
  adımı standart günle karşılaştırır (`tests/test_profiles.py`).
- **Gece satıcısının yedeği korunur.** Planın formülü (`−(kendi açığı +
  satılabilir)`) evin kendi açığını yedekten de karşılıyordu ve doluluk
  pencere içinde `soc_min`'e iniyordu; bu, planın "doluluk yedeğin altına
  inmez" kuralı ve testiyle çelişiyordu. Ekip kararıyla kural esas alındı:
  pencere içinde boşaltma yalnızca yedeğin üstündeki enerjidir.
- **Uyumlu hacim, tek fiyatlı açık artırma hacmi değil, en büyük eşleşme
  hacmidir.** Planın yöntemi (alışlar azalan, satışlar artan sırada,
  kesiştiği sürece biriktir) daha az sayabilir: alışlar 3.0 / 1.5 ve
  satışlar 1.0 / 2.0 iken 1 kWh bulur, oysa 3.0–2.0 ve 1.5–1.0 ile 2 kWh
  eşleşir. Ölçülen bir koşuda (seed 42, gün 172, 1 gün, `trading_share` 0.5)
  CDA planın tanımından fazla eşleştirdi ve oran 1.0018 çıktı; ekip kararıyla
  en büyük hacim kullanıldı ve oran 1'i geçemez.
- **Kapasite kaybı boşaltma eksiği üretmiyor.** Kapasite azaldıkça
  `soc_min × kapasite` tabanı da iner, boşaltılabilir enerji azalmaz; abartılı
  kapasite kaybıyla yalnızca şarj eksiği oluşur. Boşaltma eksiğinin
  perakendeden ödendiği bu yüzden boşaltmanın yarısını teslim eden yapay bir
  bataryayla test edilir (`tests/test_physics.py`).
- **Yuvarlama yukarı:** `k` için Python'un `round`'u (çifte yuvarlama) yerine
  `⌊x + 0.5⌋`; 10 uygun evde 0.25 oranı 2 değil 3 ev verir, `perf_scale`'deki
  prosumer oranı gibi.
- **Eksen başına ayrı alt akış:** plan tek üretici öneriyordu; iki eksen
  ayrı akıştan çekiyor, böylece bir eksenin oranı diğerinin atamasını değiştirmez.
- **Altın kayıt testi** KPI'ları ve üç ajanın dört sütununu (gün toplamı,
  12:00 ve 20:00 adımları) 1e-12 göreli toleransla karşılaştırır; tam seri
  ayrıca bayt bayt karşılaştırılarak doğrulandı.

## Web simülatörü

`web/index.html` tek dosyalık, kurulumsuz bir tarayıcı simülatörüdür. Python
modelini çağırmaz; kurallarını JavaScript'te yeniden uygular. 5 Aralık 2026'dan
beri şunları içerir: davranış tipleri (oranla ya da ev başına elle), gece
satıcısı, dakikalık batarya slotu, CDA eşleşme oranı ve tip faturaları.
Ölçümün kaynağı değildir; rapordaki sayılar `experiments/` koşularından gelir.

`tests/test_web.py` bir Python koşusunun izini (profiller, aktivasyon sırası,
tipler) sayfanın motoruna verir ve her adımı, ardından `run_kpis`'i karşılaştırır
(tolerans 1e-9). Rastgele sayı üreteçleri farklı olduğu için aynı seed iki
tarafta farklı rakam verir: test kuralın aynı olduğunu kanıtlar, rakamın değil.
Kapsam, ölçüm ve farklar: [web/README.md](web/README.md).

## CDA kuralları

- Bid fiyatı >= ask fiyatı → match; clearing = midpoint.
- Kısmi dolum desteklenir.
- Öncelik: alışta en yüksek / satışta en düşük fiyat; eşitlikte erken arrival.
- `LoggingMarket` silinmedi (`market_backend="logging"`) — Phase 6 baseline.
- Ödeme her backend'de aynı yoldan: yalnızca `trades_at(step)` işlemleri yerel
  fiyattan ödenir, kalan alım perakende, kalan satış feed-in fiyatından.
- **Fiyat ne zaman eşleşmeyi kısıtlar.** Varsayılan senaryoda (bütün haneler
  standart, marj 0.25) en yüksek ask (~1.71) en düşük bid'in (~2.73) altındadır:
  her alış her satışı keser, adım başına eşleşen hacim min(Σ alış, Σ satış)
  olur ve aktivasyon sırası toplamı değiştirmez. Eşleşme oranı 1.0
  (`tests/test_metrics.py::test_match_rate_is_one_with_the_types_off`).
  Fiyat iki durumda bağlayıcı olur: marj büyüyünce (0.75'te kesişen hacim
  azalır, 1.0'da neredeyse sıfırlanır) ve ticaret tipleri karışınca (ör.
  ~3.04'lük ask, ~1.40'lık bid). İkincisinde CDA emirleri geldikçe eşleştirdiği
  için uyumlu hacmin bir kısmını kaçırabilir. Ölçümler "Davranış çeşitliliği"
  bölümünde.

## Faz 4: merkezsiz CDA (`cda_zmq`)

Merkezde piyasa düğümü yoktur; her ajanın bir `PeerNode`'u vardır
(`microgrid/market/zmq_market.py`). Bir adım:

1. `submit` ORDER'ı PUB-SUB ile yayar; `seq` adımın global gönderim sırasıdır
   (Mesa aktivasyon sırası). `publish_status` her ajanın STATUS'unu yayar.
2. `settle_step` adım bariyerini bekler, sonra her düğüm kendi ORDER'larını
   `(seq, agent_id)` sırasıyla kendi `CDAMarket` kopyasına verir. Aynı girdi →
   her kopyada aynı işlem listesi.
3. Alıcı, kopyasındaki her işlemi REQ-REP ile satıcıya önerir (TRADE). Satıcı kendi
   kopyasında aynı işlem varsa TRADE ile onaylar, yoksa NACK döner. Onaylanmayan
   ya da zaman aşımına düşen hacim makro şebekeye gider (güvenli taraf).

Kayıpsız bir koşuda `cda_zmq`, `cda` ile birebir aynı işlemleri ve aynı ajan
bakiyelerini üretir (`test_zmq_market.py`). Bir düğüm ORDER kaçırırsa onun
işlemleri NACK alır, enerji dengesi yine tutar. Model `close()` ile (veya
`with MicrogridModel(...)`) soketleri kapatır; `comm_summary()` iletişim ve
onay sayaçlarını verir.

Ölçüm (Linux konteyner, 1 gün = 96 adım, seed 42, tek koşu):

| Ajan | Taşıma | Süre | Bariyer p50 / p95 | Onay RTT p95 | Onaylanan / NACK / zaman aşımı | Kayıp |
|---|---|---|---|---|---|---|
| 10 | tcp | 0.6 sn | 2.6 / 4.5 ms | 1.7 ms | 175 / 0 / 0 | 0 |
| 50 | inproc | 9.3 sn | 64.9 / 101.4 ms | 3.3 ms | 909 / 0 / 0 | 0 |

Gerçek CDA doğrulamasıyla RTT, varsayılan 1 sn'lik `request_timeout_s`'in çok
altında kalıyor. 50 düğüm tcp'de bu konteynerde el sıkışması 5 sn'de bitmedi
(Windows notuyla aynı belirti); `handshake_timeout_s=60` ile 35.7 sn'de tamamlandı,
yani engel değil yavaşlık.

## Faz 3: iletişim katmanı

Ajanlar arası brokersız P2P iletişim: her ajana bir `PeerNode`, hepsini tam
mesh bağlayan bir `PeerNetwork`. Yalnızca PUB-SUB ve REQ-REP kullanılır
(PSD 5.1); her şey tek Python süreci ve tek iş parçacığında çalışır.

**`PeerNode`** (`microgrid/comm/node.py`), bir ajanın soketleri:

- PUB: kendi STATUS ve ORDER yayınları, multipart `[topic, json]`.
- SUB: diğer tüm düğümlerin PUB'larına bağlı. Kendi PUB'ını duymadığı için
  düğüm kendi mesajını doğrudan kendi gelen kutusuna koyar.
- REP: kendisine gelen istekleri cevaplar.
- REQ: her biri yalnızca tek bir hedefin REP'ine bağlı, hedef başına havuzda
  tutulur ve yeniden kullanılır. Bir REQ birden çok REP'e bağlansaydı istekleri
  sırayla dağıtır, hedef seçilemezdi.
- Gelen kutusu adım bazlıdır; `orders_at(step)` emirleri her düğümde aynı
  `(seq, agent_id)` sırasıyla verir, varış sırasıyla değil.

**`PeerNetwork`** (`microgrid/comm/network.py`), tüm ağ:

- Kurulum: işletim sistemi dosya limitini ve ZeroMQ soket limitini yükseltir,
  önce tüm PUB/REP'leri bağlar (`bind`), sonra SUB'ları bağlar (`connect`).
  tcp'de rastgele boş port kullanılır; `inproc://` aynı soketlerle çalışır.
- **El sıkışması** (`handshake()`): yeni bağlanan bir SUB ilk mesajları
  kaçırır ("slow joiner"). Sabit bekleme yerine her düğüm 10 ms'de bir
  `step = -1` olan bir STATUS yayınlar; herkes herkesten duyunca biter, 5 sn'de
  bitmezse `HandshakeTimeout` verir. El sıkışmadan önce yayın reddedilir.
- **Adım bariyeri** (`await_step(step)`): her düğüm her peer'den bir STATUS ve
  IDLE olmayan her peer'den bir ORDER bekler (STATUS'taki durum, ORDER'ın
  geleceğinin taahhüdüdür). Tüm okumalar `zmq.Poller` ile zaman aşımlıdır;
  bariyer asla asılmaz ve hata fırlatmaz. Süre dolunca eksikler kayıp sayılır
  ve adım "degraded" işaretlenir; sonradan gelen mesaj "geç" sayılır ve
  kutuya eklenmez, yoksa düğümlerin CDA kopyaları ayrışırdı.
- **REQ-REP** (`negotiation_rounds`): tek iş parçacığında bloklayan bir
  `REQ.recv` süreci kilitler, çünkü hedefin REP'ine hizmet edecek kimse
  kalmaz. Bu yüzden üç tur: tüm isteyenler gönderir, tüm hedefler REP'lerini
  boşaltıp cevaplar, tüm isteyenler cevapları toplar.
- Kapanış: `close()` ya da `with PeerNetwork(...)`. Tüm soketlerde
  `LINGER=0`; context `destroy(linger=0)` ile kapanır, böylece süit asılmaz.

**Zaman aşımı ve kuyruk varsayılanları** (`CommConfig`, `microgrid/config.py`):

| Ayar | Varsayılan |
|---|---|
| `transport` | `tcp` (yedek: `inproc`) |
| `handshake_interval_ms` / `handshake_timeout_s` | 10 ms / 5 s |
| `step_timeout_s` (bariyer) | 2 s |
| `request_timeout_s` (REQ-REP) | 1 s |
| `sndhwm` / `rcvhwm` | 100 000 (sonlu; PUB dolunca sessizce atar) |
| `io_threads` | 1 |

**Faz 4 sözleşmesi:** `ZmqMarket`'in Faz 3'ten neye güvenebileceği, adım
içindeki çağrı sırası ve sorumluluk sınırı `microgrid/comm/__init__.py`
docstring'inde yazılı. Özet: `seq`'i `ZmqMarket.submit` adımın global gönderim
sırasından atar (düğüm başına sayaç asla); `publish_status` kancası STATUS'u
ajanın önbelleğinden doldurur; `await_step` → `orders_at` → `CDAMarket`
kopyası → `negotiation_rounds` ile TRADE/NACK.

### Ölçek ölçümü

`experiments/comm_scale.py`, iletişim katmanını Mesa'dan, profillerden ve
CDA'dan **bağımsız** olarak ölçer: sabit seed'li bir `numpy` üreticisi
deterministik bir emir akışı kurar. Kayıp ve gecikme adım başına mesaj
sayısına bağlıdır, enerji değerlerine değil. `active_ratio` o adımda IDLE
olmayan (ORDER da yayınlayan) düğüm oranıdır; `1.0` adım başına mümkün olan
en fazla mesajdır, bu yüzden manşet rakamdır ve gerçek veri bu tavanı aşamaz.

```
python -m experiments.comm_scale        # results/comm_scale.csv + .png
```

Koşul: sentetik emir akışı, Mesa profillerinden bağımsız; 192 adım (2 gün),
seed 42, her adımın sonunda bariyer; ardından 5 müzakere turu (aktif düğümler
birbirine istek atar, `1.0`'da N(N−1) istek/tur). macOS (Darwin 25.6.0
arm64), Python 3.13.1, pyzmq 27.2.0, libzmq 4.3.5; her hücre tek koşu.
"Adım süresi" bir adımın ilk yayınından bariyerin kapanmasına kadardır. RTT
5 turun hepsini kapsar; ilk tur bağlantı kurulumunu da içerdiği için tek
turluk ölçümden düşük çıkar. Bu makinede her taşıma 50 düğümde çalıştı;
`inproc`'a geçmek hiçbir N'de gerekmedi. Windows'ta durum farklı, bkz.
"Bilinen sınırlar".

| N | taşıma | oran | mesaj/adım | kayıp | zaman aşımı | adım p50 / p95 (ms) | PUB-SUB gecikme p50 / p95 (ms) | RTT p50 / p95 (ms) | el sıkışma (ms) |
|---|---|---|---|---|---|---|---|---|---|
| 3 | tcp | 0.5 | 5 | 0 | 0 | 0.31 / 0.37 | 0.16 / 0.27 | 0.23 / 0.65 | 11.9 |
| 3 | tcp | 1.0 | 6 | 0 | 0 | 0.35 / 0.77 | 0.17 / 0.39 | 0.47 / 1.70 | 12.0 |
| 3 | inproc | 0.5 | 5 | 0 | 0 | 0.22 / 0.25 | 0.11 / 0.17 | 0.19 / 0.29 | 0.4 |
| 3 | inproc | 1.0 | 6 | 0 | 0 | 0.26 / 0.35 | 0.13 / 0.22 | 0.33 / 0.58 | 0.4 |
| 10 | tcp | 0.5 | 15 | 0 | 0 | 1.95 / 2.28 | 1.09 / 1.69 | 1.00 / 2.78 | 14.1 |
| 10 | tcp | 1.0 | 20 | 0 | 0 | 2.25 / 2.39 | 1.24 / 1.91 | 2.77 / 14.27 | 13.6 |
| 10 | inproc | 0.5 | 15 | 0 | 0 | 1.47 / 1.53 | 0.70 / 1.23 | 0.74 / 1.19 | 1.4 |
| 10 | inproc | 1.0 | 20 | 0 | 0 | 1.87 / 1.96 | 0.90 / 1.58 | 2.32 / 3.62 | 1.4 |
| 30 | tcp | 0.5 | 45 | 0 | 0 | 15.27 / 16.04 | 9.07 / 13.57 | 7.72 / 28.18 | 58.1 |
| 30 | tcp | 1.0 | 60 | 0 | 0 | 19.08 / 20.72 | 10.91 / 17.05 | 41.70 / 148.45 | 65.0 |
| 30 | inproc | 0.5 | 45 | 0 | 0 | 11.16 / 12.00 | 5.49 / 9.99 | 5.97 / 8.82 | 9.2 |
| 30 | inproc | 1.0 | 60 | 0 | 0 | 15.02 / 15.45 | 7.34 / 13.38 | 21.83 / 36.08 | 8.9 |
| 50 | tcp | 0.5 | 75 | 0 | 0 | 47.76 / 48.98 | 29.50 / 42.90 | 33.24 / 94.86 | 337.0 |
| 50 | tcp | 1.0 | 100 | 0 | 0 | 57.09 / 60.87 | 34.44 / 51.85 | 179.13 / 472.02 | 250.1 |
| 50 | inproc | 0.5 | 75 | 0 | 0 | 30.47 / 31.29 | 14.86 / 27.48 | 15.14 / 26.46 | 21.4 |
| 50 | inproc | 1.0 | 100 | 0 | 0 | 40.71 / 41.89 | 20.01 / 36.96 | 72.98 / 111.61 | 22.0 |

"Kayıp" STATUS ve ORDER kaybının toplamıdır; "zaman aşımı" REQ-REP zaman
aşımıdır. 16 hücrenin hepsinde ayrıca degraded adım, geç mesaj, protokol hatası
ve düğümler arası `orders_at` farkı da 0'dır. Tek süreçte PUB-SUB gecikmesi
büyük ölçüde döngünün sırasını bekleme süresidir; bu yüzden adım süresiyle
birlikte okunmalıdır.

**REQ havuzu.** REQ'ler istek başına açılıp kapanmak yerine hedef başına
havuzda tutulur. Gerekçe, `--req-mode per-request` ile yeniden ölçüldü (tcp,
`active_ratio = 1.0`, aynı koşul; her hücre TIME_WAIT'te 0 bağlantıyla
başladı):

| N | mod | istek | açılan REQ | TIME_WAIT (ağ açıkken) | tur süresi p50 (ms) |
|---|---|---|---|---|---|
| 10 | havuzlu | 450 | 90 | 0 | 3.96 |
| 10 | istek başına | 450 | 450 | 450 | 13.89 |
| 50 | havuzlu | 12250 | 2450 | 0 | 282.61 |
| 50 | istek başına | 12250 | 12250 | 12250 | 900.85 |

İstek başına REQ, her istekte yeni bir tcp bağlantısı açar ve her biri
kapanınca bir geçici portu 30 sn TIME_WAIT'te tutar (macOS'ta 16384 port).
N = 50'de bir tur 1 sn'lik `request_timeout_s` sınırına yaklaşır. Havuzlu
REQ'ler bağlantılarını ağ kapanana kadar tutar; kapanışta açık çift başına
yaklaşık bir TIME_WAIT bırakır.

### Bilinen sınırlar

- **Zaman aşımı payı:** N = 50, tcp, herkes herkese istekte RTT p95 472 ms
  (5 tur); bağlantıların henüz kurulmadığı ilk turda tek başına 525 ms ve tur
  süresi 692 ms (`rounds=1` satırı). Varsayılan `request_timeout_s` 1 sn. Faz 4'te handler gerçek CDA doğrulaması
  yapınca bu pay daralır, tekrar ölçülmeli.
- **libzmq 4.3.5'te nadir fd sızıntısı:** ağ, bağlantıları henüz kurulurken
  (el sıkışmadan önce) kapatılırsa libzmq bazen bir tcp fd'sini kalıcı olarak
  tutar; ölçümde 300–500 kurulum-kapanışta bir (saf pyzmq 1500'de 5, bizim
  ağımız 1000'de 2). Bizim kodumuz olmadan,
  yalnızca pyzmq ile de yeniden üretildi (tek seferlik ölçüm, macOS arm64,
  betik repoda değil). Bizim katmanımızda sızıntı yok. El sıkışmadan sonraki
  kapanışta görülmedi; bu yüzden fd testi ağı el sıkışmadan sonra kapatır.
- **Arka arkaya tcp koşuları:** tam matris kapanışta binlerce bağlantıyı
  TIME_WAIT'te bırakır. 30 sn içinde arka arkaya koşulursa geçici portlar
  tükenebilir; bu tek ve temiz başlatılmış koşularda görülmedi.
- **Windows'ta 50 düğüm tcp: açık, sebebi henüz araştırılmadı.** Windows 11'de
  el sıkışma 5 sn'lik `handshake_timeout_s` içinde tamamlanmadı (iki koşu, her
  seferinde farklı düğümler eksik). Aynı makinede 30 düğüm tcp ve 50 düğüm
  `inproc` geçti. Yavaşlık mı, Windows'a özgü bir engel mi olduğu, Durum
  Raporu'nda yazılı tanı komutuyla ileride netleşecek. O zamana kadar
  Windows'ta 30 düğümün üstünde `transport="inproc"` kullanın. Faz 5 performans
  deneyinde (Linux x86_64, 4 çekirdek) 50 düğüm tcp el sıkışması da 5 sn'de
  bitmedi; `perf_scale` bu yüzden 30'un üstünde `inproc` kullanır. İlgili test
  (`test_large_mesh_is_lossless[50-tcp]`) yalnızca Windows'ta `xfail` olarak
  işaretli; macOS ve Linux'ta normal koşar.
- **Windows'ta `resource` modülü yok**, bu yüzden dosya limiti yükseltilemez ve
  bir uyarı basılır; dosya limitiyle ilgili 2 test Windows'ta atlanır.

### Platform denemesi (C9)

Aynı `faz3` commit'i (`d679d49`), üç ekip üyesinin makinesinde. Ölçüm
satırları her makinede tek koşudur; ekip arkadaşlarının satırları kendi
bildirdikleri çıktılardır.

| Makine | İşletim sistemi | Python | `pytest` | `pytest -m slow` | 3 ve 10 düğüm deneyi | Adım p50, N=10 tcp, oran 1.0 |
|---|---|---|---|---|---|---|
| Erol | macOS (Darwin 25.6.0, arm64) | 3.13.1 | 198 geçti | 4/4 | kayıp 0, zaman aşımı 0 | 2.25 ms |
| Kutluay | macOS (Darwin 25.3.0, Apple Silicon) | 3.12.14 | 198 geçti | 4/4 | kayıp 0, zaman aşımı 0 | 2.02 ms |
| Yusuf | Windows 11 Pro (10.0.26200) | 3.13.5 (Anaconda) | 196 geçti, 6 atlandı | 3/4 (50 düğüm tcp, yukarıda) | kayıp 0, zaman aşımı 0 | 4.43 ms |

### Wire protokolü (v2, dondurulmuş)

Taşıma birimi: UTF-8 JSON string. ZeroMQ'ya Python object verilmez.

Zarf (her mesaj): `type`, `v`, `msg_id`, `sender_id`, `step`, `corr_id?`, `topic?`, `sent_at`

Protokol sürümü 2 (`PROTOCOL_VERSION = 2`):

- `sent_at`: gönderenin Unix zamanı (sn); gecikme ölçümü için her mesajda.
- `seq`: ORDER'ın o adımdaki gönderim sırası; her düğüm CDA kopyasını
  (seq, agent_id) sırasıyla besler, böylece tüm kopyalar aynı işlemleri bulur.
- TRADE ve NACK'te `sender_id` gönderen ajanın id'sidir (zorunlu); merkezi
  "market" düğümü yoktur.
- Sürüm 1 mesajları reddedilir.

| type | Taşıma | Rol |
|---|---|---|
| `STATUS` | PUB-SUB topic `status` (Faz 3) | Enerji durumu yayını; `step = -1` el sıkışması |
| `ORDER` | PUB-SUB topic `order` (Faz 3) | Bid/ask, `seq` ile |
| `TRADE` | REQ-REP gövdesi (Faz 4 doldurur) | Eşleşme önerisi ve onayı (`corr_id` korunur) |
| `NACK` | REP cevabı (Faz 4 doldurur) | Emir reddi |
| `SETTLE` | Faz 3'te taşınmıyor | Period sonu grid/local özet |

Framing: PUB-SUB multipart `[topic, json]`; REQ-REP tek frame. Topic'ler
yalnızca `status` ve `order`: ZeroMQ abonelikte önek eşleşmesi yaptığı için
bunlardan biriyle başlayan yeni bir topic tüm abonelere sızar.

API: `encode_message` / `decode_message` — `microgrid.comm.protocol`.

## Kritik Tasarım Kararları

**Rol ≠ tip.** Al/sat o adımdaki net enerjiden gelir; sınıflar yapısal farkı taşır.

**Doluluğa göre pay.** Adım başındaki doluluk `s`, fazlanın `(1 − s)` kadarını ve açığın `s` kadarını bataryaya ayırır; kalan piyasaya çıkar. Güç sınırı ve doluluk penceresi bu hedefi kırpar. Fiyat aynı `s` ile bandın içinde kayar: dolu batarya ucuza satar, boş batarya perakendeye kadar çıkar. Bataryasız hane netin tamamını sabit marjla sunar. Varsayılan marj 0,25 olduğu için en yüksek satış fiyatı en düşük alışın altında kalır ve kitap miktara göre temizlenir. Pay, piyasaya kalan kWh'yi ve şebeke bağımlılığını değiştirir.

**Pazar arayüzü.** Ajanlar yalnızca `market.submit(order)` ve adım sonunda,
IDLE olsalar bile, `market.publish_status(self)` çağırır; CDA veya Logging
arkada. Kanca bu iki backend'de boştur; Faz 4'te ZeroMQ backend'i STATUS'u
ajanın o adımda önbelleklediği değerlerden yayınlar. Raporlanan `soc` batarya
planı uygulandıktan sonraki değerdir, stratejinin kullandığı adım başındaki
SoC değil.

**Keyword-only model kurucusu.** SolaraViz uyumu.

**Battery framework-bağımsız.** Phase 5 SimPy için hazır.

## Birim Konvansiyonları ve Varsayılanlar

| Büyüklük | Birim | Varsayılan |
|---|---|---|
| Zaman adımı | 15 dk (96 adım/gün) | `steps_per_day=96` |
| Enerji | kWh/adım | — |
| Güç | kW | PV tepe 5 kW, batarya 5 kW |
| SoC | [0, 1] | [0.10, 0.95], başlangıç 0.50 |
| Kapasite kaybı | döngü başına, nominalin oranı | `fade_per_cycle=5e-5` (~4.000 döngüde %20, varsayım) |
| Fiyat | TL/kWh | feed-in 1.20 (2026 kaynağı yok, varsayım), perakende 3.24 (EPDK, Nisan 2026) |
| Tüketim | kWh/gün | 6.89 (2516 kWh/yıl, ELDER/TÜİK 2023); eğri EPİAŞ İstanbul, ay ay |
| Evler arası fark | — | `home_spread=HomeSpreadConfig()`: seviye CV 0.3, kayma ±1 saat, günde 4 etkinlik (%30); varsayım |
| PV | kWh/kWp/gün | PVGIS İstanbul 2005–2023, 30° (yıllık 1358 kWh/kWp) |
| Başlangıç günü | yılın günü | `start_day_of_year=172` (21 Haziran) |
| Profil kaynağı | — | `profile_source=synthetic` (veya `csv`) |
| Pazar | — | `market_backend=cda` |
| Davranış | oran [0, 1] | `behavior=BehaviorConfig()`: `consumption_share=0`, `trading_share=0` (kapalı); tipler ve parametreler varsayım |

## Test Stratejisi

- `test_battery.py`, `test_profiles.py`, `test_agents.py` — Phase 2 (+ Faz 5: plan/uygula, süre, kapasite kaybı)
- `test_physics.py` — dakikalık slot, sınırlar, kısıt ihlali 0, fiziksel enerji dengesi ve batarya defteri
  (çift uygulamayı yakalar), Mesa-SimPy saat kontrolü; üç backend'de
- `test_timeseries.py` — CSV okuma, i mod k eşleme, başa sarma, hatalı veri, iki kaynakla enerji korunumu
- `test_real_data.py` — sahte Ausgrid/PVGIS dosyalarıyla dönüşüm (30→15 dk enerji korunur, ölçek, mevsim kaydırma)
- Uç durumlar (`test_model.py`): güneş yokken yerel ticaret 0 ve bağımlılık
  baseline'a eşit; bant 0'da enerji aynı, tasarruf 0; yalnızca consumer'lı
  toplulukta ticaret 0; 0 kWh batarya reddedilir
- Kalibrasyon (`test_profiles.py`, `test_model.py`, `test_analyze.py`): EPİAŞ tablosu (12 × 24, ay toplamı 1)
  ve `validate.py`'nin ürettiği metinle aynılığı; günlük enerji her ay ve kaymada 6.89; etkinlikler günün
  enerjisini korur, ortalaması eğridir, çağrı sırasına ve ortak `model.rng`'ye bağlı değildir; ev başına
  çekilişler PV'yi ve tipleri kaydırmaz; kırpılmış bulut ortalaması; 300 evin ortalaması EPİAŞ eğrisinde
- `test_protocol.py` — JSON round-trip, zarf, bozuk mesaj, sürüm, v2 alanları (`sent_at`, `seq`, `sender_id`)
- `test_cda.py` — match, midpoint, partial fill, priority, grid fallback, baseline karşılaştırma
- `test_model.py` — enerji korunumu (`sum(residual) == export - import`), SoC, DataCollector
- `test_agents.py` ayrıca: her ajan her adım `publish_status` çağırır (IDLE dahil);
  önbellekten STATUS üreten bir kanca koşu sonucunu tek değer bile değiştirmez ve
  profiller adım başına tam bir kez okunur
- `test_comm_node.py` — soket yaşam döngüsü, kapanış, fd sızıntısı
- `test_comm_network.py` — el sıkışması, bariyer, kayıp/geç sayımı, `orders_at` sırası
- `test_comm_reqrep.py` — REQ-REP, üç tur, zaman aşımı, REQ havuzu
- `test_comm_scale.py` — `CommStats` toplaması, p50/p95, 3/10 düğüm kayıpsızlık;
  30/50 düğüm `@pytest.mark.slow`
- `test_zmq_market.py` — `cda_zmq` = `cda` (işlemler, bakiyeler), enerji dengesi,
  STATUS içeriği, kaybolan ORDER → NACK + grid fallback, tekrarlanabilirlik, soket kapanışı
- `test_metrics.py` — KPI'lar bilinen tablolarda, eşik altı residual'lı enerji dengesi,
  fatura = − Σ bakiye, P2P < baseline bağımlılık, aşama zamanlayıcısı sonucu değiştirmez
- `test_perf_scale.py` — 10 ajan × 3 backend (1 gün) temiz, `cda_zmq` = `cda`, hata satırı,
  CSV + grafik; 30/50 ajan 3 günlük tam matris `@pytest.mark.slow`
- `test_analyze.py` — ortalama ± örneklem sapması, NaN KPI'nın dışlanması, mevsim
  penceresi, tarife grafiği; 1 seed / 1 gün duman koşusu (`--skip-sensitivity`);
  davranış ve marj eksenleri: oran 0 = varsayılan nokta, baseline aynı tipleri alır,
  `cda_zmq` kontrolü ve kış noktası, duman koşusu (`--sweeps`)
- Davranış çeşitliliği (`test_model.py`, `test_profiles.py`, `test_agents.py`,
  `test_cda.py`, `test_physics.py`, `test_metrics.py`, `test_zmq_market.py`):
  oranlar 0 iken altın kayıtla birebir aynı sonuç; atama tekrarlanabilir ve ortak
  `model.rng`'ye dokunmuyor; uygunluk; her tüketim tipinin eğrisi ve çağrı başına
  tek gürültü çekilişi; fiyat tipleri ve CDA'da fiyatın belirleyici olması; gece
  satıcısının penceresi, yedeği ve fallback'i; tipler açıkken `cda_zmq` = `cda`;
  uyumlu hacim küçük kitaplarda, oran ≤ 1, tip faturalarının toplamı = topluluk
  maliyeti
- `test_web.py` — `web/index.html` motoru Python'a karşı (Node gerekir, yoksa atlanır):
  Python koşusunun izinin adım adım yeniden oynatılması (tipler kapalı/açık, gece
  satıcısı, fiyat tipleri, marj, şebeke yedeği) ve `run_kpis` eşitliği; tüketim
  eğrileri (EPİAŞ tablosu, kayma, etkinlikler) ve PV eğrisi; tip tabloları, EPİAŞ ve PV
  tabloları ve varsayılan tarifenin Python ile aynılığı; atama ve elle seçim; sahte
  DOM'la sayfanın duman testi

İletişim testlerinde her bekleme bir son tarihe bağlı poll'dur; doğruluk hiçbir
yerde "yeterince uzun" bir `sleep`'e bırakılmaz. Bozuk bir uygulama testi asmaz,
kırar.

Enerji korunumu: yerel trade'ler birbirini götürür; grid yalnızca unmatched hacimdir.
