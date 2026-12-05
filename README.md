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
| 2 | Mesa ile ajan mantığı ve enerji profilleri | Erol | Çekirdek + veri hattı hazır (kalibre mock, CSV, Ausgrid/PVGIS). SoC payı ve fiyatı Faz 6'da. Davranış çeşitliliği (tüketim ve ticaret tipleri, varsayılan kapalı) |
| 3 | ZeroMQ P2P iletişim altyapısı | Kutluay | Tamamlandı; açık not: Windows'ta 50 düğüm tcp (aşağıda) |
| 4 | CDA piyasa mekanizması (ZeroMQ üzerinden) | Yusuf | `cda_zmq` hazır: her düğümde CDA kopyası, TRADE/NACK onayı, grid fallback |
| 5 | Mesa-SimPy ko-simülasyonu ve performans testleri | Erol + Kutluay | Tamamlandı: SimPy batarya fiziği, grid fallback, KPI'lar (`metrics.py`) ve 10/30/50 ajan performans deneyi |
| 6 | Veri analizi ve final dokümantasyon | Yusuf | Analiz betiği hazır: 8 seed, yaz/kış, yedi duyarlılık ekseni (üçü davranış ve marj), CDA eşleşme oranı; sentetik ve Ausgrid+PVGIS |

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

Koşul: 3 gün (288 adım, 21 Haziran'dan), seed 42, sentetik profiller, %60
prosumer / %40 consumer; Linux 6.18 x86_64 (4 çekirdek), Python 3.13.18, Mesa
3.5.2, SimPy 4.1.2, pyzmq 27.3.0, libzmq 4.3.5; her hücre tek koşu. `cda_zmq`
30 ajana kadar tcp, üstünde `inproc` kullanır (`--transport auto`): bu makinede
50 düğüm tcp el sıkışması 5 sn'de bitmedi (bkz. "Bilinen sınırlar"); yalnızca
adres değişir, protokol aynıdır.

**Hız: adım süresi ve aşamalara dağılımı (p50, ms)**

| N | backend | adım p50 / p95 | ajan | piyasa | SimPy | veri toplama |
|---|---|---|---|---|---|---|
| 10 | logging | 0.38 / 0.50 | 0.09 | 0.05 | 0.19 | 0.04 |
| 10 | cda | 0.38 / 0.51 | 0.11 | 0.04 | 0.19 | 0.04 |
| 10 | cda_zmq (tcp) | 5.32 / 8.65 | 0.91 | 3.65 | 0.24 | 0.07 |
| 30 | logging | 1.12 / 1.86 | 0.24 | 0.15 | 0.61 | 0.11 |
| 30 | cda | 1.50 / 2.03 | 0.41 | 0.15 | 0.76 | 0.15 |
| 30 | cda_zmq (tcp) | 44.26 / 65.06 | 3.22 | 40.16 | 0.75 | 0.15 |
| 50 | logging | 1.71 / 2.49 | 0.37 | 0.26 | 0.96 | 0.15 |
| 50 | cda | 1.98 / 2.78 | 0.61 | 0.21 | 0.99 | 0.15 |
| 50 | cda_zmq (inproc) | 98.00 / 158.80 | 5.78 | 90.19 | 1.15 | 0.20 |

- `cda_zmq`'da sürenin %70-92'si piyasa aşamasında: bariyer (STATUS ve ORDER'ların
  herkese ulaşması) ve TRADE/NACK onay turları. Ajan aşaması da yayın yaptığı için
  büyür. SimPy 50 ajanda bile ~1 ms; süreç içi backend'lerde adımın yaklaşık
  yarısı, `cda_zmq`'da %5'in altında.
- 50 ajanda adım p95'i 159 ms: 15 dakikalık bir adım için gerçek zamanın çok
  altında. 3 günlük 50 ajan koşusu ~30 sn sürüyor.

**Doğruluk:** dokuz koşunun hepsinde kısıt ihlali 0, adım başına enerji dengesi
hatası ≤ 7e-15 kWh (kayan nokta), Mesa-SimPy saati hiç ayrışmadı (`SyncError`
yok). `cda_zmq` her N'de `cda` ile aynı işlem sayısını, aynı yerel hacmi ve aynı
faturaları verdi (`same_as_cda`). İletişimde kayıp, zaman aşımı, NACK ve geç
mesaj 0; önerilen her işlem onaylandı.

**P2P'nin faydası (baseline = `logging`, aynı N)**

| N | şebeke bağımlılığı baseline → P2P | azalma | işlem başarı oranı | talep karşılama | topluluk faturası baseline → P2P (TL) | tasarruf (TL) |
|---|---|---|---|---|---|---|
| 10 | %37.5 → %24.3 | %35.3 | 0.116 | 0.353 | −209.1 → −274.0 | 64.8 |
| 30 | %39.5 → %24.7 | %37.5 | 0.116 | 0.375 | −721.3 → −925.3 | 204.0 |
| 50 | %39.3 → %24.5 | %37.6 | 0.115 | 0.376 | −1217.7 → −1550.1 | 332.5 |

Bu tablo Faz 5 ölçümüdür. Batarya, netin güç ve pencere sınırına kadar olan kısmını alıyordu. Aşağıdaki Faz 6 tabloları doluluk payıyla yeniden koşuldu.

- Şebeke bağımlılığı = şebekeden alım / toplam tüketim. Fatura negatif: Haziran'da
  topluluk şebekeye sattığından fazla kazanıyor; P2P bu kazancı artırıyor.
- İşlem başarı oranı = yerelde karşılanan emir hacmi / toplam emir hacmi (her
  yerel kWh bir alış ve bir satış emrini doldurur). Yazın satış hacmi alışın ~5
  katı olduğu için oran düşük; talep karşılama (yerel kWh / alış emri hacmi)
  hanelerin şebekeye kalan talebinin ~%37'sinin komşulardan geldiğini gösteriyor.
- Gecikme (`cda_zmq`, p50 / p95 ms): PUB-SUB 1.81 / 3.70 (10, tcp), 20.89 / 38.21
  (30, tcp), 38.82 / 87.61 (50, inproc); onay RTT 0.62 / 1.38, 1.83 / 3.49,
  1.58 / 3.65; bariyer 2.77 / 4.28, 33.47 / 48.25, 73.33 / 113.51.
- Fallback 3 günde ≤ 0.0006 kWh (hepsi export), kapasite kaybı ≤ 4e-5 kWh.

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
örneklem sapması (`summary.csv`), `seasons.png`, yedi `sensitivity_*.png`,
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
| Yaz | %43.4 ± 1.9 → %22.7 ± 1.2 | %47.7 ± 1.6 | 0.477 ± 0.016 | 96.0 ± 7.9 |
| Kış | %64.4 ± 1.2 → %58.0 ± 1.2 | %10.0 ± 0.6 | 0.100 ± 0.006 | 29.7 ± 2.4 |

Kış azalması %10.0. Yaz, sekiz seed'de %47.7. `cda_zmq` her iki mevsimde `cda`
ile aynı faturayı verdi, mesaj kaybı 0. Kısıt ihlali 0, en büyük enerji dengesi
hatası 1.8e-15 kWh.

Duyarlılık yazın, tek faktör, seed 42–46 (n=5). Y ekseni bağımlılık azalması.
Varsayılan nokta (10 kWh, %60, 5 kW, 3.50 TL) bu beş seed'de %47.2 ± 1.9;
sekiz seed'lik mevsim satırından yarım puan farklı olması seed sayısından gelir.

| Faktör | Değerler | Azalma |
|---|---|---|
| Batarya | 2, 5, 10, 20 kWh | %38.1, %44.0, %47.2, %47.6 (sapma ~2 puan) |
| Prosumer oranı | 0.2, 0.4, 0.6, 0.8, 1.0 | %34.3, %43.8, %47.2, %44.5, %0.3 |
| PV tepe | 2, 5, 8 kW | %26.1, %47.2, %53.3 |
| Perakende fiyat | 2.0, 3.5, 5.0 TL/kWh (feed-in 1.20) | Azalma hep %47.2; tasarruf 33.2, 95.5, 157.7 TL |

Oran 1.0 iken topluluk yine yaklaşık %5.8 şebeke alır; her hane üretici olduğu
için azalma %0.3 ± 0.2 kalır.

Kapasite 0 kabul edilmez (`Battery`). Tarife, sabit marj bandın içinde kaldığı
için eşleşen kWh'yi değiştirmez; değişen, topluluğun TL tasarrufudur. Bu yüzden
tarife grafiğinin ikinci paneli tasarruftur.

Bu koşu: Windows 11 AMD64, Python 3.14.5. Mutlak süreler makineye göredir.

Gerçek profil aynı betikle üretildi (`results/analysis_istanbul/`). Girdi:
Ausgrid Solar Home 2012–2013 (CC BY 4.0) ve İstanbul PVGIS 2019. Ayarlar
`microgrid/profiles/real_data.py` içinde: yarım saat iki eşit 15 dakikaya
bölünür, tüketim ~6.6 kWh/gün olacak şekilde tek katsayıyla ölçeklenir
(dosyada 6.58), tarihler 182 gün kaydırılır, PV = PVGIS kW/kWp × hanenin
kWp'si (dosyada ortalama 19.7 kWh/gün). Yaz penceresi 2013-06-21, kış
2013-12-21. OPSD ana sonuç değildir. Resmi Ausgrid sayfası dosyayı artık
vermediği için kullanılan kopya
[pierreh.eu](https://pierreh.eu/downloads/Ausgrid_solar_home_data.zip)
üzerindeki CC BY 4.0 arşividir (`Solar home 2012-2013.csv`).

Bu profilde her alış fiyatı her satış fiyatının üstündedir, toplam eşleşen
kWh aktivasyon sırasından bağımsızdır. Seed'ler aynı sayıyı verdiği için
sapma 0'dır. `cda_zmq` yine `cda` ile aynı faturayı verdi, kayıp 0, kısıt
ihlali 0.

| Mevsim | Bağımlılık baseline → P2P | Azalma | Talep karşılama | Tasarruf (TL / 3 gün) |
|---|---|---|---|---|
| Yaz (21 Haziran) | %56.0 → %30.8 | %44.9 | 0.449 | 102.3 |
| Kış (21 Aralık) | %68.3 → %57.8 | %15.3 | 0.153 | 77.8 |

## Davranış çeşitliliği

Varsayılan koşuda bütün haneler aynı kuralla karar verir: aynı yük eğrisi
(yalnızca 0.7–1.3 ölçek farkı), aynı marj. Bu durumda her alış fiyatı her
satış fiyatının üstünde kalır ve CDA'nın fiyat önceliği sonucu belirlemez.
`BehaviorConfig` (`microgrid/config.py`) hanelerin bir kısmına farklı bir
davranış tipi verir. İki bağımsız eksen vardır:

- **Tüketim tipi:** ev nasıl yaşıyor. Yalnızca sentetik profilde uygulanır;
  CSV profilde tüketim dosyadan gelir, tip yok sayılır ve bir uyarı basılır.
- **Ticaret tipi:** ev nasıl fiyat veriyor.

Varsayılan kapalıdır: iki oran da 0 iken çıktı, bu özellik eklenmeden önceki
`main` (df443f8) ile bit düzeyinde aynıdır (`tests/test_model.py::test_behavior_off_matches_golden`).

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

Tablodaki bütün sayılar **varsayımdır**, ölçülmüş ya da kaynağa dayanan
değerler değildir. Fiyatlar varsayılan tarifededir (bant = 3.50 − 1.20 = 2.30 TL/kWh).

| Tüketim tipi | Ne değişir | Parametre (varsayım) |
|---|---|---|
| `night_shift` | Gece yükü yüksek, sabah zirvesi yok | 22:00–06:00 arası yük ×1.75, sabah zirvesi 0 |
| `home_office` | Mesai saatinde evde | 09:00–17:00 arası yük ×1.5 |
| `ev_owner` | Elektrikli araç akşam şarj olur | Ek tepe 1.5 kW, 21:30, σ 1 saat (ev ölçeğiyle büyümez) |
| `low_usage` | Tek kişilik ya da yaşlı hane | Ölçek ×0.6, akşam zirvesi ×0.5 |

| Ticaret tipi | Kime | Fiyat (varsayım) |
|---|---|---|
| `opportunist` | Prosumer | Satış marjı 0.9 → ask 3.27, doluluktan bağımsız |
| `cheap_seller` | Prosumer | Satış marjı 0.05 → ask ~1.32, doluluktan bağımsız |
| `eager_buyer` | Herkes | Alış marjı 0 → bid 3.50, doluluktan bağımsız |
| `bargain_buyer` | Herkes | Alış marjı 0.9 → bid ~1.43, doluluktan bağımsız |
| `night_seller` | Bataryalı prosumer | 18:00–23:00 penceresinde depodan satar, ask 3.27, yedek doluluk 0.30 |

Doluluktan bağımsız fiyat (`soc_pricing=False`) yalnızca fiyatı sabitler;
bataryanın fazladan ve açıktan aldığı pay standart evdeki gibi kalır.
`night_seller` pencere dışında fazlanın tamamını depolar. Pencere içinde
bataryadan yalnızca 0.30 yedeğin üstündeki enerjiyi çıkarır: bu enerji önce
evin kendi açığını karşılar, kalanı satılır. Doluluk yedeğe inince açık
piyasadan alınır. Pencere dışında açık varsa standart kural geçerlidir.

Tek yerde toplu varsayımlar tablosu:

| Değer | Nerede | Kaynak |
|---|---|---|
| Gece yükü ×1.75, sabah zirvesi 0 | `night_shift` | Varsayım |
| Gündüz yükü ×1.5 (09–17) | `home_office` | Varsayım |
| 1.5 kW, 21:30, σ 1 saat | `ev_owner` | Varsayım |
| Ölçek ×0.6, akşam ×0.5 | `low_usage` | Varsayım |
| Marj 0.9 / 0.05 (satış), 0 / 0.9 (alış) | Fiyat tipleri | Varsayım |
| 18:00–23:00, ask marjı 0.9, yedek 0.30 | `night_seller` | Varsayım |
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

**Koşul:** sentetik profil, 10 ajan (6 prosumer, 4 tüketici), 3 gün, yaz
(gün 172) ve `trading_share` 0.2 için kış (gün 355), seed 42–46 (n=5),
ortalama ± örneklem sapması, `cda` (baseline `logging`). macOS (Darwin
25.6.0 arm64), Python 3.13.1, 5 Aralık 2026, `behaviors` dalı. 337 koşu
hatasız; kısıt ihlali 0, en büyük enerji dengesi hatası 1.8e-15 kWh; beş
`cda_zmq` kontrolünün beşi de `cda` ile aynı işlemleri ve faturayı verdi,
mesaj kaybı 0. Varsayılan nokta (oranlar 0, marj 0.25) yukarıdaki Faz 6
duyarlılık tablosuyla aynı: %47.2 ± 1.9.

| Eksen | Değer | Bağımlılık baseline → P2P | Azalma | Eşleşme oranı | En kötü adım |
|---|---|---|---|---|---|
| `trading_share` | 0 | %43.1 → %22.8 | %47.2 ± 1.9 | 1.000 | 1.000 |
| | 0.1 | %43.7 → %23.7 | %45.8 ± 2.8 | 1.000 | 1.000 |
| | 0.2 | %44.9 → %25.1 | %44.2 ± 3.2 | 0.999 ± 0.001 | 0.917 |
| | 0.2 (kış) | %65.5 → %59.7 | %8.9 ± 1.2 | 0.998 ± 0.003 | 0.703 |
| | 0.3 | %44.1 → %24.3 | %44.9 ± 2.6 | 0.996 ± 0.005 | 0.617 |
| | 0.5 | %44.4 → %24.6 | %44.7 ± 2.4 | 0.994 ± 0.005 | 0.625 |
| `consumption_share` | 0.1 | %43.6 → %22.7 | %48.1 ± 1.3 | 1.000 | 1.000 |
| | 0.2 | %45.4 → %23.9 | %47.3 ± 4.7 | 1.000 | 1.000 |
| | 0.3 | %46.9 → %25.0 | %46.6 ± 4.0 | 1.000 | 1.000 |
| | 0.5 | %43.4 → %24.4 | %43.9 ± 6.2 | 1.000 | 1.000 |
| `margin` | 0.25, 0.5 | %43.1 → %22.8 | %47.2 ± 1.9 | 1.000 | 1.000 |
| | 0.75 | %43.1 → %25.1 | %41.8 ± 1.9 | 1.000 | 1.000 |
| | 1.0 | %43.1 → %43.1 | %0.0 | 1.000 | 1.000 |

"En kötü adım", beş seed'in bütün adımları içindeki en düşük oran.
Tüketim tipleri baseline bağımlılığını da değiştirir (ev ne kadar ve ne
zaman tüketiyor), bu yüzden o eksende azalmanın yanında baseline da oynar.

Ne gösteriyor:

- **Fiyat, eşleşebilecek hacmi belirliyor; CDA o hacmi neredeyse tamamen
  eşleştiriyor.** Bütün haneler standartken eşleşme oranı her marjda 1.0.
  Marj 0.5'te en yüksek ask ile en düşük bid 2.35'te buluşur, kitap hâlâ
  kesişir; 0.75'te kesişen hacim azalır, 1.0'da neredeyse hiç kalmaz ve
  azalma %0'a iner. Kaybolan şey eşleştirme verimi değil, uyumlu hacmin kendisi.
- **Ticaret tipleri karışınca CDA'nın sıralı eşleştirmesi görünür hale geliyor.**
  Emirler geldikçe eşleştiği için bazı adımlarda uyumlu hacmin bir kısmı
  kaçar: `trading_share` 0.3'te en kötü adım 0.617. Bu koşullarda bütün
  adımlar kriter 3'ün 0.5 eşiğinin üstünde.
- **Çeşitlilik bağımlılık azalmasını artırmadı.** `trading_share` 0 → 0.5'te
  %47.2 → %44.7, `consumption_share` 0 → 0.5'te %47.2 → %43.9; farklar
  yaklaşık 1–2 sapma, beş seed'le kesin bir eğilim söylenemez.

Tip bazlı tasarruf (ev başına, 3 gün, baseline'a göre; yaz, ilgili oran 0.5).
Tipler arasında mutlak fatura değil tasarruf karşılaştırılır, çünkü fatura
evin prosumer ya da tüketici olmasına bağlıdır. Parantez içi sayı, beş seed
boyunca o tipin kaç eve atandığıdır; birkaç tipte örnek çok azdır ve bu
sıralama zayıf bir kanıttır.

| Ticaret tipi | Tasarruf (TL) | | Tüketim tipi | Tasarruf (TL) |
|---|---|---|---|---|
| `bargain_buyer` (10) | 10.20 | | `home_office` (8) | 14.55 |
| `standard` (25) | 9.22 | | `standard` (25) | 8.99 |
| `cheap_seller` (2) | 8.09 | | `night_shift` (5) | 8.89 |
| `eager_buyer` (10) | 7.49 | | `low_usage` (5) | 7.39 |
| `night_seller` (2) | 7.15 | | `ev_owner` (7) | 5.51 |
| `opportunist` (1) | 6.20 | | | |

- **Gece satıcısı kâr etmiyor.** Yazın standart evden az tasarruf ediyor;
  3 günde sunduğu 146.6 kWh'nin 18.9 kWh'ini yerelde satabildi (iki ev ×
  beş seed toplamı). Seed 42'nin tek günlük koşusunda görülen sebep:
  akşam penceresindeki 3.27'lik ask'ı karşılayan alıcı yoktu; bataryasız
  tüketiciler 2.925 teklif etti, standart prosumer'ların bataryası doluydu. Kışın (`trading_share` 0.2, üç atama) tasarrufu 0.01 TL.
- **Fırsatçı satıcı neredeyse hiç satamıyor:** yaz 87.6 kWh sunup 2.8 kWh,
  kış 13.9 kWh sunup 0.3 kWh sattı. Kalan fazla feed-in fiyatından şebekeye gider.
- **Gündüz yükü olan ev en çok kazanıyor (`home_office`).** Olası sebep,
  ölçülmedi: mesai yükü yaz güneşiyle çakışıyor, ev o saatlerde komşu
  fazlasını perakendenin altında alabiliyor.

Tip bazlı satış hacimleri KPI değildir; `cda` koşusunun işlem kaydından
sayıldı (aynı koşul, seed 42–46).

### Bulgular ve plandan sapmalar

- **`night_shift` gece yükü standart evin ~1.57 katı, 1.75 değil.** Koşul:
  gürültü 0, tek gün, 22:00–06:00 penceresi (`tests/test_profiles.py`).
  Pencere çarpanı 1.75'tir; fark, standart evin 07:30 sabah zirvesinin
  (σ 1.5 saat) 04:00–06:00'ı da yüklemesinden ve gece çalışanında bu zirvenin
  olmamasından gelir. Test, sabah zirvesi olmayan eve göre tam 1.75'i ölçer.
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
  standart, marj 0.25) en yüksek ask (~1.78) en düşük bid'in (~2.93) altındadır:
  her alış her satışı keser, adım başına eşleşen hacim min(Σ alış, Σ satış)
  olur ve aktivasyon sırası toplamı değiştirmez. Eşleşme oranı 1.0
  (`tests/test_metrics.py::test_match_rate_is_one_with_the_types_off`).
  Fiyat iki durumda bağlayıcı olur: marj büyüyünce (0.75'te kesişen hacim
  azalır, 1.0'da neredeyse sıfırlanır) ve ticaret tipleri karışınca (ör.
  3.27'lik ask, 1.43'lük bid). İkincisinde CDA emirleri geldikçe eşleştirdiği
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
| Fiyat | TL/kWh | feed-in 1.20, perakende 3.50 |
| Tüketim | kWh/gün | ~6.6 (≈200 kWh/ay, Türkiye ortalaması) |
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
  eğrileri; tip tablolarının `config.py` ile aynılığı; atama ve elle seçim; sahte
  DOM'la sayfanın duman testi

İletişim testlerinde her bekleme bir son tarihe bağlı poll'dur; doğruluk hiçbir
yerde "yeterince uzun" bir `sleep`'e bırakılmaz. Bozuk bir uygulama testi asmaz,
kırar.

Enerji korunumu: yerel trade'ler birbirini götürür; grid yalnızca unmatched hacimdir.
