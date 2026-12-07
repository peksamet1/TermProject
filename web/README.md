# Simülatör arayüzü

`index.html` tek dosyalık, kurulumsuz bir simülatördür. Tarayıcıda açılır; sunucu, Python ya da ZeroMQ gerektirmez.

Açmak için dosyayı çift tıklayın ya da repo kökünde `python -m http.server 8000` çalıştırıp `http://localhost:8000/web/` adresine gidin.

| Sekme | İçerik |
|---|---|
| Simülasyon | **Model parametreleri:** prosumer/consumer sayısı, PV, batarya, mevsim, gün, tarife, seed, tüketim tipi oranı ve ticaret tipi oranı.<br>**Topluluk haritası:** standart olmayan evlerde tip rozeti.<br>**Ev kartı:** tipler, marjlar, gece satıcısının penceresi.<br>**"Bu an" kartı:** takas fiyatı, şebekeye satış, şimdiye kadarki bağımlılık, adımın eşleşen/uyumlu hacmi, ihlal.<br>**Diğer:** emir defteri, işlemler, güç ve SoC grafikleri. P2P (CDA) ile pazarsız baseline arasında geçiş. |
| Sonuçlar | **Topluluk:** şebeke bağımlılığı, azalma, talep karşılama, tasarruf, enerji dengesi hatası.<br>**Piyasa:** CDA eşleşme oranı (en kötü adım ve kriter 3 eşiği 0.5 ile), işlem başarısı, kural ihlali.<br>**Faturalar:** hane bazında (tiplerle), tip başına ortalama. |
| Veri | Şimdiki ve gelecek senaryolar.<br>**Ev tablosu:** katılım günü; ev başına tüketim ve ticaret tipi.<br>**Parametreler:** tarife, standart evlerin marjları, batarya.<br>**Dosyalar:** CSV profil (`timestamp,household_id,pv_kw,load_kw`), JSON ve sonuç CSV aktarımı. |

## Python modeliyle ilişkisi

Sayfa Python modelini çağırmaz. `microgrid/`'in kurallarını JavaScript'te yeniden uygular (Mimari §7, `web/` istisnası). Kaynak Python'dur: iki taraf ayrışırsa sayfa düzeltilir, model değil.

**Aynı olan kurallar** (`index.html` içindeki `ENGINE BEGIN` / `ENGINE END` bloğu):

| Konu | Python karşılığı |
|---|---|
| Sentetik PV (PVGIS tablosu, kırpılmış bulut ortalaması) ve tüketim eğrileri (EPİAŞ tablosu, ev başına seviye, kayma ve günlük etkinlikler), tüketim tipleri | `profiles/solar.py`, `profiles/consumption.py` (`profile_for`), `model._make_consumption_profile`, `HomeSpreadConfig` |
| Tip tabloları, atama, uygunluk | `config.py` (`BehaviorConfig`), `model.assign_behaviors` |
| Doluluğa göre pay ve fiyat, sabit marjlar, gece satıcısı | `agents/strategy.py` (`battery_target`, `make_order`) |
| CDA: fiyat-zaman önceliği, orta nokta fiyat, defter | `market/cda.py` |
| Settlement, şebeke yedeği, eşik altı artığın tarifeden ödenmesi | `model.py` (`_apply_settlement_cash`, `_apply_battery_fallback`) |
| Batarya slotu: dakika dakika uygulama, kapasite kaybı, ihlal sayımı | `physics.py` |
| KPI'lar: bağımlılık, talep karşılama, işlem başarısı, uyumlu hacim, eşleşme oranı, tip faturası | `metrics.py` (`run_kpis`) |

**Farklı olanlar:**

- **Rastgele sayılar:**
  - Sayfanın kendi üreteci var (mulberry32). Python NumPy ve Mesa'nın üreteçlerini kullanır.
  - Evin kayması ve günlük etkinlikleri sayfada da ayrı bir akıştan gelir (`homeDraws`); PV ve gürültü çekilişlerini kaydırmaz. Etkinliklerin hangi saate düştüğü iki tarafta farklıdır, kuralı aynıdır.
  - Bu yüzden aynı seed burada **başka rakamlar** verir, oranla atanan tipler de başka evlere düşer.
  - Rapora giren her sayı `experiments/` altındaki Python koşularından gelir. Bu sayfa ölçümün kaynağı değildir.
- **ZeroMQ ve SimPy çalışmaz.** CDA süreç içinde koşar. Python'da `cda_zmq`'nun `cda` ile aynı sonucu verdiği `tests/test_zmq_market.py` ile doğrulanıyor. SimPy'nin batarya slotunun dakika döngüsü JavaScript'e taşındı; SimPy'nin kendisi yok.
- **Yalnızca sayfada olanlar:**
  - evin sonraki bir günde katılması (`joinDay`);
  - senaryo kaydı;
  - ev başına elle tip seçimi.
- **CSV profili:**
  - Python, CSV profili kullanılınca tüketim tipi oranını bütün topluluk için yok sayar.
  - Sayfada CSV eşleşmesi ev başınadır. Yalnızca profili CSV'den gelen evler tüketim ekseninde standart kalır.

## Davranış tipleri

- **Oranlar:** Model kartındaki iki oran, tipi "Otomatik" bırakılmış uygun evlerin payıdır.
  - Kural Python'la aynı: round(oran × uygun ev), yarım yukarı yuvarlanır.
  - Evler tekrarsız seçilir, tip eşit ağırlıkla atanır.
  - Satıcı tipleri (`opportunist`, `cheap_seller`) PV ister; gece satıcısı PV ve batarya ister.
- **Elle seçim:** Veri sekmesinde bir eve elle tip seçilebilir.
  - Elle seçilen ev tipini korur ve oranın sayımına girmez.
  - Eve uymayan tip listede çıkmaz.
  - Ev consumer'a çevrilir, bataryası sıfırlanır ya da içe aktarılan JSON uymayan bir tip taşırsa tip otomatiğe döner ve sayfa bunu söyler.
- **Standart marj:** Standart evlerin marjı Veri sekmesindeki "Satış/Alış marjı" alanlarıdır. Python'da bu, `trading_types["standard"]`'ın marjıdır; analizdeki marj ekseni de bunu değiştirir.
- **Tip parametreleri:** Hepsi varsayımdır. Değerler ve gerekçeleri README'nin "Davranış çeşitliliği" bölümünde.

## Testler

`tests/test_web.py`, sayfanın motorunu Node ile çalıştırır. Node yoksa testler atlanır ve test takımının geri kalanı etkilenmez. Testler Node v24.7.0 ile koşuldu.

```
.venv/bin/python -m pytest tests/test_web.py
```

- **İz testi:**
  1. Bir Python koşusu "iz" olarak kaydedilir: her evin adım adım üretimi ve tüketimi, her adımın aktivasyon sırası, her evin tipleri.
  2. Sayfanın motoru bu izi yeniden oynatır. Profilleri ve sırayı kendi üretmez, izden okur.
  3. Her adımda karşılaştırılanlar: emirler, işlemler, her evin kasası ve SoC'si, artık, batarya planı ve uygulanan miktar, şebeke alım ve satışı, yedek, kapasite kaybı, ihlal, uyumlu hacim. Koşu sonunda `run_kpis`'in sayfada karşılığı olan bütün değerleri ve tip faturaları karşılaştırılır. Tolerans 1e-9.
  4. Koşulan durumlar: tipler kapalı (yaz ve kış, `cda` ve `logging`), karışık tipler (seed 42–44), bütün prosumer'lar gece satıcısı, birbirini ıskalayan fiyat tipleri, standart marj 0.75, ağır kapasite kaybıyla şebeke yedeği.
- **Profil testi:**
  - Her tüketim tipinin gürültüsüz ve etkinliksiz eğrisi, modelin kendi kurduğu profille (evin seviyesi ve kayması dahil) karşılaştırılır: 31 Aralık'tan iki gün (ay değişir), tolerans 1e-12.
  - Etkinlikler kuralıyla sınanır: her gün enerjisini korur, en çok 4 saate düşer, 2000 günün ortalaması eğriye yakındır, tek gün sivridir.
  - Adım başına tek gürültü çekilişi, etkinlikler açıkken de sayılır.
  - PV eğrisi, bulut çarpanı merkezde sabitken `SolarProfile` ile karşılaştırılır (iki gün, 1e-12). İz testi PV'yi Python'dan okuduğu için bu farkı ancak bu test yakalar.
- **Sabit testi:** Sayfadaki tip tabloları, sıra, değer ve ağırlıklarıyla `BehaviorConfig()` ile; EPİAŞ tablosu, `DAILY_KWH`, `HOME_SPREAD`, PV tablosu, bulut ortalaması ve varsayılan tarife Python'daki karşılıklarıyla birebir aynı olmalıdır. `config.py` ya da profil kodunda bir değer değişip sayfa güncellenmezse bu test kırılır.
- **Atama testleri:**
  - oran ve yarım yukarı yuvarlama;
  - uygunluk;
  - eksenlerin bağımsızlığı;
  - elle seçim;
  - uygunsuz ya da bilinmeyen tipin reddi.
- **Duman testi:** Sayfanın bütün script'i sahte bir DOM ile çalıştırılır. Tipler açıkken harita, ev kartı, Sonuçlar ve Veri sekmeleri, hata durumu ve JSON içe aktarma çizdirilir, ekrana yazılan metin kontrol edilir. Sayfanın nasıl göründüğü bu testle değil, tarayıcıda kontrol edilir.

**Neyi kanıtlar, neyi kanıtlamaz:**
- İz testi, rastgelelik dışarıdan verildiğinde sayfanın Python ile **aynı kuralları** uyguladığını kanıtlar.
- Aynı seed'le iki tarafın aynı rakamı vereceğini kanıtlamaz; vermezler, çünkü üreteçler farklı.
- `joinDay`, senaryo kaydı ve sayfanın kendi üreteci iz testinin dışındadır.

## Ölçüm

**Koşul:** 5 Aralık 2026, Node v24.7.0, macOS 26.6.2 arm64, 30 prosumer + 30 consumer, 7 gün, yaz. Ölçülen iş: `cda` ve `logging` koşusu ile KPI hesabı birlikte. Rakam 5 tekrarın medyanıdır. Tarayıcıda ölçülmedi.

| Senaryo | Süre |
|---|---|
| Tipler kapalı | 87 ms |
| Tüketim ve ticaret oranı 0.5 | 69 ms |

## Değişiklik notu (5 Aralık 2026, `web-sync` dalı)

- **Batarya:** Önceden plan adım başına tek seferde uygulanıyordu. Artık Python'daki gibi dakika dakika uygulanıyor, kapasite kaybı her dakika hesaplanıyor ve ihlaller sayılıyor.
- **CDA defteri:** Eşleşmeden sonra 1e-12 kWh altındaki kalıntılar defterden düşüyor. Şebeke hacmi `CDAMarket` gibi defterden okunuyor.
- **Eşik altı artık:** 0.01 kWh'nin altındaki artık ("dust") önceden iki kez ödeniyordu. Artık bir kez ödeniyor. Bu hatayı iz testi buldu.
- **Davranış tipleri ve ölçümler:** Tipler, gece satıcısı, uyumlu hacim, eşleşme oranı ve tip faturaları eklendi.

## Değişiklik notu (7 Aralık 2026, `calibration` dalı)

- **PV:** Aylık tablo PVGIS İstanbul 2005–2023 (30°) ortalaması; tepe gücü 0.9 yerine kırpılmış bulut çarpanının gerçek ortalamasına (0.8773) bölünür.
- **Tüketim:** EPİAŞ İstanbul mesken eğrisi × 6.89 kWh/gün; ev başına lognormal seviye (CV 0.3, Veri sekmesindeki "Tüketim ölçeği"), ±1 saat kayma ve günde 4 bir saatlik etkinlik. `night_shift` 9 saat kayma, `low_usage` ×0.65.
- **Tarife:** Varsayılan perakende 3.24. Perakende kaydırıcısının adımı 0.01 (0.1 adımla 3.24 seçilemiyordu). Tarayıcıda kaydedilmiş senaryolar kendi tarifelerini korur.
- Gerekçeler ve kaynaklar: ana README, "Kalibrasyon". Yukarıdaki süre ölçümü (5 Aralık) kalibrasyondan önce alındı.

## Değişiklik notu (7 Aralık 2026, `night-seller` dalı)

- **Gece satıcısı:** Pencere 18:00–23:00 yerine 20:00–00:00, ask marjı 0.9 yerine 0.7 (~2.63 TL). Python ile aynı değerler; gerekçe ana README, "Davranış çeşitliliği".
