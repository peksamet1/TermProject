# P2P Enerji Ticareti – Durum Raporu

Dec 5, 2026 · @Kutluay Talay

Faz 1 bitti: tüm kod tek ve çalışan bir `main` dalında, 58 testin hepsi geçiyor. Sıradaki büyük iş Faz 3 (ZeroMQ iletişimi) ve paralelde Faz 2'nin kalanı; Kasım'daki M2 kilometre taşına yetişmeleri gerekiyor.

**Güncelleme (22 Kasım 2026).** Faz 1–5 `main`'de. PR #9 performans testlerini ve `microgrid/metrics.py` KPI'larını getirdi. Faz 6 analizi `experiments/analyze.py`: 8 seed, yaz ve kış, dört duyarlılık grafiği, PSD 9.1 kanıt tablosu. Sentetik sonuçlar README'de. Aynı komut Ausgrid + İstanbul PVGIS profiliyle de koşar (`--profiles`). SoC'ye duyarlı strateji hâlâ opsiyonel. Windows'ta 50 düğüm tcp bilinen sınır; raporda `inproc` ile geçiliyor. Uzun tez metni Google Docs'ta kalır.

**Güncelleme (5 Aralık 2026) — davranış çeşitliliği (`behaviors` dalı).** Haneler artık iki bağımsız eksende farklı davranabiliyor: tüketim tipi (`night_shift`, `home_office`, `ev_owner`, `low_usage`) ve ticaret tipi (`opportunist`, `cheap_seller`, `eager_buyer`, `bargain_buyer`, `night_seller`). Varsayılan kapalı; kapalıyken sonuçlar öncekiyle bit düzeyinde aynı. Kriter 3'ün ölçümü (CDA eşleşme oranı) ilk kez hesaplanıyor ve Faz 6 analizine üç yeni eksen eklendi (tüketim tipi oranı, ticaret tipi oranı, marj). Bütün tip parametreleri varsayım; tablolar ve sonuçlar README'nin "Davranış çeşitliliği" bölümünde. Kontrol: 393 test geçiyor, 6 yavaş test `pytest -m slow` ile ayrıca geçiyor.

**Güncelleme (5 Aralık 2026) — web simülatörü (`web-sync` dalı).** `web/index.html` Python'un güncel kurallarına getirildi: davranış tipleri (oranla ya da ev başına elle), gece satıcısı, dakikalık batarya slotu, CDA eşleşme oranı ve tip faturaları. Python kodu değişmedi. Yeni `tests/test_web.py` bir Python koşusunun izini sayfanın motoruna verip her adımı karşılaştırıyor; bu test web'de Faz 6'dan beri duran bir hatayı buldu (eşik altı artık iki kez ödeniyordu, düzeltildi). Aynı seed iki tarafta yine farklı rakam verir (rastgele sayı üreteçleri farklı); rapordaki sayılar Python'dan gelir. Kontrol: 433 test geçiyor, 6 yavaş test ayrıca geçiyor. Ayrıntılar `web/README.md`'de.

**Güncelleme (7 Aralık 2026) — model doğrulama ve kalibrasyon (`validation` PR #15, `calibration` dalı).** Sentetik profiller gerçek veriyle karşılaştırıldı (`experiments/validate.py`): PV yazın PVGIS'in %15–22 üstündeydi, tüketim eğrisi EPİAŞ mesken profilinden çok daha sivriydi (öğle payı %10'a karşı %21–24). Ekip kararıyla (Erol, Kutluay; 6 Aralık) model düzeltildi: PV tablosu PVGIS İstanbul 2005–2023, tüketim EPİAŞ İstanbul eğrisi × 6.89 kWh/gün, evler arası seviye/kayma/günlük etkinlik farkı, perakende 3.24 TL/kWh. Faz 6 yeniden koşuldu: bağımlılık azalması yazın %47.7 → %54.3 ± 3.1, kışın %10.0 → %24.6 ± 2.3 (10 ajan, 3 gün, seed 42–49). Öncesi/sonrası tablosu, kaynaklar ve kısıtlar README'nin "Kalibrasyon" bölümünde. Kontrol: 461 test geçiyor, 6 yavaş test ayrıca geçiyor.

**Güncelleme (7 Aralık 2026) — yıllık koşu (`yearly-run` dalı).** Kriter 4'ün "tüm dönem" ölçümü ilk kez yapıldı: gerçek profilin tamamı ve 365 günlük sentetik koşu, üç backend'de, hatasız (kısıt ihlali 0, `cda_zmq` = `cda`, kayıp 0). Yıllık azalma gerçek profilde %23.5, sentetikte %39.4 ± 2.6; consumer faturası yılda %12.2 / %17.8 azalıyor (Long 2018: ~%12.4). Batarya yılda kapasitesinin ~%0.5'ini kaybediyor (88–98 eşdeğer döngü). Yeni bulgu: adım süresi koşu uzadıkça büyüyor (yıllık koşuda adım p50 ~9 ms, 3 günde 0.24 ms); sebep `LoggingMarket.orders_at`'in bütün emir geçmişini taraması. Sonucu etkilemiyor, düzeltme piyasa koduna dokunduğu için onay bekliyor. Ayrıntılar README "Yıllık koşu"da.

Final rapor için cümle (koşul: sentetik, kalibre edilmiş model, 10 ajan, 3 gün, yaz, seed 42–46): "Varsayılan senaryoda fiyat eşleşmeyi kısıtlamıyor (eşleşme oranı 1.0). Hanelerin %20'si farklı ticaret davranışı gösterdiğinde en kötü adımda eşleşme oranı 0.747'ye düşüyor. CDA'nın fiyat önceliği pahalı satanları dışarıda bırakıyor: hanelerin yarısı tip aldığında fırsatçı satıcı sunduğu 65.6 kWh'nin yalnızca 1.1 kWh'ini yerelde satabildi. Gece satıcısı ilk tasarımında (18:00–23:00, 3.04 TL) akşam penceresinde neredeyse hiç satamadı; pencere talep tepesine (20:00–00:00), fiyat alıcıların altına (2.63 TL) çekilince standart evden fazla kazandı (14.95'e karşı 9.18 TL)."

## Fazların durumu

| Faz | Ne yapıyor | Lider | Durum |
| --- | --- | --- | --- |
| 1 | Gereksinimler, tek kod tabanı, ortak veri yapıları | Tüm ekip | Bitti |
| 2 | Ajanlar ve enerji profilleri (Mesa) | Erol | Çekirdek, veri hattı, SoC'ye duyarlı pay/fiyat ve davranış çeşitliliği bitti; profiller PVGIS ve EPİAŞ'a kalibre (`calibration` dalı) |
| 3 | Ajanlar arası mesajlaşma (ZeroMQ) | Kutluay | Bitti; açık not: Windows'ta 50 düğüm tcp (aşağıda) |
| 4 | Alım-satım eşleştirmesi (CDA) | Yusuf | Bitti: `cda_zmq`, TRADE/NACK, grid fallback |
| 5 | Batarya fiziği (SimPy) ve performans testleri | Erol + Kutluay | Bitti (PR #8 fizik, PR #9 performans) |
| 6 | Sonuç analizi ve final rapor | Yusuf | Analiz betiği ve çoklu seed sonuçları hazır; final rapor metni Docs'ta |

## Bugüne kadar yapılanlar

Faz 1 iki PR ile `main`'e girdi; ikisi de 16 Ekim'de birleştirildi.

1. **Tek kod tabanı ([PR #2](https://github.com/peksamet1/TermProject/pull/2)).** Yusuf'un `yusuf` dalındaki kod `main`'e alındı. Mesa 3'te çalışmayan eski iskelet (`core/`, `main.py`) silindi.
2. **Ortak veri yapıları sabitlendi ([PR #4](https://github.com/peksamet1/TermProject/pull/4)).** Mesaj protokolü sürüm 2'ye çıktı:
   - her mesajda gönderim zamanı (`sent_at`) var, gecikme ölçümü için;
   - emirlerde gönderim sırası (`seq`) var, böylece her düğüm aynı eşleşmeyi bulur;
   - TRADE ve NACK mesajlarını artık merkezi bir "market" değil, gönderen ajan imzalıyor.
3. **Simülasyon adımı dört aşamaya bölündü:** ajan kararları → piyasa ve ödeme → batarya fiziği (şimdilik boş) → kayıt. Her faz yalnızca kendi aşamasına yazacağı için paralel çalışırken kod çakışmaz. Sonuçlar eskisiyle birebir aynı.
4. **Kurulum hazır:** `pyzmq`, `simpy` ve `plotly` gereksinimlere eklendi; README Faz 1–6 planına göre güncellendi. Python 3.12 veya üstü gerekiyor.

Kontrol: 58 testin 58'i geçiyor ve `python run.py` özet grafiğini (`results/summary.png`) üretiyor.

**Güncelleme (2 Kasım 2026) — Faz 3 bitti.** C1–C10 sağlandı; `faz3` dalı `main`'e PR ile giriyor. C9: 3 ve 10 düğümlü deneme üç ekip üyesinin makinesinde (iki macOS, bir Windows 11) kayıpsız ve zaman aşımsız geçti. Ayrıntılı tablo README'de. Tek açık not Windows'ta 50 düğüm tcp; aşağıda "Dikkat edilecekler"de.

1. **Ağ katmanı:** her ajana bir `PeerNode`, hepsini bağlayan `PeerNetwork`. Kayıpsız başlangıç için el sıkışması, her adımda tüm mesajları bekleyen ve asla asılmayan bir bariyer, tek iş parçacığında kilitlenmeyen üç turlu REQ-REP.
2. **Ölçek ölçümü repoda:** `experiments/comm_scale.py`, 3/10/30/50 düğüm, tcp ve `inproc`, 192 adım. Hiçbir koşuda mesaj kaybı ya da zaman aşımı yok. Adım süresi p50: N = 10'da 2.25 ms, N = 50'de 57.09 ms (sentetik emir akışı, her düğüm her adım yayın yapıyor, macOS arm64). Tablolar README'de ve Mimari 4.7'de.
3. **`publish_status` kancası:** her ajan her adım, IDLE olsa bile, durumunu piyasaya bildiriyor. Şimdilik boş; Faz 4 ZeroMQ'ya bağlayacak. Sonuçlar kanca öncesiyle birebir aynı.
4. **Faz 4'e yazılı sözleşme:** `microgrid/comm/__init__.py` docstring'inde.

Kontrol: 198 test geçiyor, 30/50 düğümlü 4 ağır test `pytest -m slow` ile ayrıca geçiyor.

## Sıradaki adımlar

Faz 2 ve Faz 3 aynı anda yürüyebilir; Faz 4 ikisini birleştirir. Faz 5'in batarya kısmı Faz 2 biter bitmez başlayabilir.

1. **Faz 3 – ZeroMQ iletişimi (bitti, 2 Kasım).** Açık kalan tek iş, Windows'taki 50 düğüm tcp durumunun tanısı (aşağıda). Faz 4'ü bloklamıyor.
2. **Faz 2'nin kalanı (paralelde).** Gerçekçi tüketim ve güneş verisi CSV'den okunacak, İstanbul'a göre ölçeklenecek. Ajanlar batarya doluluk oranına (SoC) göre fiyat vermeye başlayacak.
3. **Faz 4 – CDA'nın ZeroMQ'ya taşınması.** Her düğüm aynı eşleştirmeyi kendi kopyasında yapacak, işlemi karşı tarafa onaylatacak (TRADE ya da NACK). Onaylanmayan hacim şebekeye düşecek.
4. **Faz 5 – Batarya fiziği ve performans.** SimPy ile dakikalık batarya simülasyonu, kapasite kaybı ve ajan sayısı artarken hız testleri.
5. **Faz 6 – Analiz ve rapor.** P2P ticaretli ve ticaretsiz (baseline) koşular karşılaştırılacak; asıl sonuç şebekeye bağımlılığın ne kadar azaldığı olacak.

## Kim ne yapacak

Görev dağılımı PSD'deki paylara göre; her fazın lideri o fazın %40–60'sını üstleniyor.

| Kişi | Şimdi | Sonra |
| --- | --- | --- |
| Kutluay Talay | Faz 3: `PeerNode`, `PeerNetwork`, el sıkışması, 3 düğümlü prototip | Faz 5: SimPy ve performans testleri (Erol ile) |
| Erol Kahyaoğlu | Faz 2: CSV veri hattı, SoC'ye duyarlı strateji | Faz 5: batarya fiziği (Kutluay ile) |
| Yusuf Samet Pek | Faz 4 hazırlığı: ödemenin backend'den bağımsız hale getirilmesi | Faz 4: `cda_zmq`; Faz 6: analiz ve rapor |

## Dikkat edilecekler

En büyük risk zaman: M2 için Faz 3 ve Faz 4'ün Kasım 2026'da bitmiş olması gerekiyor.

- **Takvim:** M2 (Kasım 2026) için Faz 3 ve 4'ün kabul kriterleri sağlanmalı; M3 (Ocak 2027) final sonuçlar. Kritik yol Faz 3.
- **"Merkezsizlik" sorusu:** Her şey tek bir Python sürecinde çalışıyor. Jüri bunu sorabilir; raporda bunun bir simülasyon varsayımı olduğu ve REQ-REP onayının hata toleransı için yapıldığı açıkça yazılmalı.
- **Ortam:** Mesa 3.5, Python 3.12 veya üstünü istiyor; macOS'un sistem Python'u 3.9 olabilir, sanal ortamı kurmadan önce `python --version` kontrol edilmeli. 3 düğümlü prototip üç makinede de denendi ve geçti.
- **Açık not — Windows'ta 50 düğüm tcp (sebebi henüz araştırılmadı).** Yusuf'un Windows 11 makinesinde (Python 3.13.5, pyzmq 27.2.0, libzmq 4.3.5) 50 düğümlü tcp ağının el sıkışması 5 sn'lik süre içinde tamamlanmadı. İki koşuda da böyle oldu ve her seferinde farklı düğümler eksik kaldı. Aynı makinede 30 düğüm tcp ve 50 düğüm `inproc` geçti; macOS'ta 50 düğüm tcp de geçiyor. Eksik kümenin her seferinde değişmesi bir kilitlenmeden çok yavaşlığa işaret ediyor, ama bu doğrulanmadı. **Henüz yapılmadı, ileride yapılacak:** Windows makinesinde şu komut 3 kez çalıştırılacak; el sıkışmaya 60 sn verir ve süresini yazar:

  ```
  python -c "from microgrid.comm.network import PeerNetwork; from microgrid.config import CommConfig; net=PeerNetwork(range(50), CommConfig(handshake_timeout_s=60)); net.handshake(); s=net.stats(); print('el sikisma', round(s.handshake_ms), 'ms,', s.handshake_rounds, 'tur'); net.close()"
  ```

  60 sn içinde tamamlanırsa sorun yalnızca yavaşlıktır; Windows için süre ya da `inproc` önerisi yazılır. Tamamlanmazsa Windows'a özgü bir engel vardır ve cevap `inproc` olur. O zamana kadar Windows'ta 30 düğümün üstünde `transport="inproc"` kullanılır. İlgili test (`test_large_mesh_is_lossless[50-tcp]`) yalnızca Windows'ta `xfail` olarak işaretli; sonuç gelince bu işaret de güncellenir. Faz 4'ü etkilemez: simülasyon varsayılan olarak 10 ajanla koşuyor.
- ~~**Doğrulanmamış rakamlar:**~~ **Kapandı (25 Ekim 2026).** İletişim katmanının rakamları (50 düğüm, mesaj kaybı 0) artık repodaki `experiments/comm_scale.py` ile üretiliyor ve koşuluyla README ile Mimari 4.7'de yazılı. Prototipin adım süresi rakamları (\~5 / \~150 ms) ölçülenden yüksekti; ölçülen esas alındı. Mimari 4.7'deki CDA kopyaları ve SimPy iddiaları Faz 4 ve 5'te yeniden üretilecek; onlar hâlâ doğrulanmamış.
- **Davranış çeşitliliğinin bulguları (7 Aralık 2026, kalibre edilmiş model, sentetik, 10 ajan, 3 gün, seed 42–46; ilk ölçüm 5 Aralık'ta eski modelle yapılmıştı, eğilimler aynı kaldı).**
  - Eşleşme oranı düşük değil: ticaret tipleri açıkken de her adım 0.5 eşiğinin üstünde (en kötü adım 0.605, `trading_share` 0.3). Jüri "CDA neden" diye sorarsa cevap: fiyat eşleşebilecek hacmi belirliyor (marj 0.75'te azalma %53.7 → %49.3, 1.0'da %0.2); CDA'nın sıralı eşleştirmesi yalnızca karışık tiplerde ve az bir hacim kaçırıyor.
  - Fırsatçı satıcı kazanmıyor (10 ajanda 2.19, 30 ajanda 1.19 TL; standart 9.18 / 11.95).
  - ~~Gece satıcısının akşam stratejisi işlemiyor (pencerede 10 ajanda 0.3, 30 ajanda 2.9 kWh).~~ **Kapandı (7 Aralık 2026, `night-seller` dalı).** Sebep ölçüldü: fiyat (ask 3.04, tüketicinin bid'i 2.73) ve zamanlama (yazın batarya güneş batmadan boşalıyordu). İkisi de varsayımdı. Pencere 20:00–00:00, marj 0.7 (2.63 TL) yapıldı; gerekçe EPİAŞ yaz akşam tepesi (21:00), haziran gün batımı ve tüketicinin bid'i. Pencerede 10 ajanda 7.4, 30 ajanda 65.1 kWh satıyor; tasarruf 14.95 / 29.38 TL (standart 9.18 / 11.95), kışın 8.86 (standart 5.95).
  - Çeşitlilik 10 ajanda bağımlılık azalmasını değiştirmedi (oran 0 → 0.5'te ticaret %53.7 → %53.2, tüketim %50.9); 30 ajanda ticaret tipleri %53.2 → %55.7, yaklaşık bir sapma; beş seed'le eğilim kesin değil.
  - ~~Küçük örnek, 30 ajanla kontrol yapılmalı.~~ **Yapıldı (7 Aralık 2026, Model Doğrulama Planı Aşama 5).** Bağımlılık azalması 30 ajanda da %53 civarında (%53.2 ± 2.4), çeşitlilik yine artırmıyor, en kötü adım eşiğin üstünde. Ama 10 ajandaki tip sıralaması güvenilir değildi: `low_usage` 30 ajanda standart evin üstüne çıktı (gece satıcısının ilk tasarımında `night_seller` da öyleydi). Final raporda tip sıralaması 30 ajanlık tablodan verilmeli. Tablo README "30 ajanla kontrol"de.
  - Bütün tip parametreleri varsayım; jüride kaynak sorulabilir. Kaynak bulunursa README'deki varsayımlar tablosuna yazılır.
  - ~~`night_shift`'in gece yükü standart evin ~1.57 katı.~~ **Kapandı (7 Aralık 2026, kalibrasyon).** Tip artık standart günün 9 saat kaymış hâli; eski tanım kaldırılan sabah tepesine bağlıydı.
  - `low_usage` artık bir kaynağa dayanıyor (Almanya/Hollanda tek kişilik hane oranı, ×0.65); diğer tip parametreleri hâlâ varsayım.
- **Kalibrasyonun açık kısıtları (7 Aralık 2026).** Ayrıntılar README "Kalibrasyon → Kısıtlar".
  - Meskende mahsuplaşma aylık, model 15 dakikalık; yalnızca TL'yi etkiler, ölçülmedi.
  - Geri alım fiyatının 2026 kaynağı bulunamadı; 1.20 korunuyor, 0.494 duyarlılık olarak koşuldu (azalma aynı, tasarruf 95.5 → 128.5 TL).
  - Evler arası fark (seviye CV 0.3, ±1 saat, günde 4 etkinlik) varsayım; etkinlik payı 5 Alman evine göre ayarlandı. İki duyarlılık azalmayı en çok ~2 puan oynatıyor.
  - ~~Faz 5 performans tablosu kalibrasyondan önce alındı.~~ **Kapandı (7 Aralık 2026).** Kalibre modelle yeniden koşuldu: kısıt ihlali 0, `cda_zmq` = `cda`, azalma %54-58 (seed 42), 50 ajanda adım p95'i 63 ms.
  - ~~Gerçek profil koşusu (`--profiles`) kalibrasyondan önce alındı.~~ **Kapandı (7 Aralık 2026).** Yeniden koşuldu: enerji aynı (yaz %44.9, kış %15.3 azalma), tasarruf banda göre düştü (102.3 → 90.8, 77.8 → 69.0 TL). Ausgrid lisansı CC BY 3.0 AU olarak düzeltildi.
- **Uç durum testleri (7 Aralık 2026, Model Doğrulama Planı Aşama 4).** Güneş yokken, bant 0'da ve yalnızca consumer'lı toplulukta model beklenen sonucu veriyor; üçü kalıcı test oldu. Bir bulgu: batarya payı göreli doluluğa baktığı için büyük bataryada baseline bağımlılığı artıyor (ölçülen noktalar içinde en düşüğü 13.5 kWh'de %42.9, 200 kWh'de %49.0). Ev bataryası aralığında etkisi küçük; kural değişmedi (karar: Erol), README "Kısıtlar"da yazılı. Jüri "100 kWh batarya neden işe yaramıyor" diye sorarsa cevap bu.
  - ~~`web/index.html` davranış tiplerini içermiyor.~~ **Kapandı (5 Aralık 2026, `web-sync`).** Sayfa tipleri içeriyor; kural eşdeğerliğini `tests/test_web.py` sınıyor. Kalan fark: aynı seed farklı rakam verir, sayfa ölçüm kaynağı değildir.
- **Faz 4 için zaman aşımı payı:** 50 düğümde herkesin herkese istek attığı turda yanıt süresi p95 472 ms (5 tur), bağlantıların henüz kurulmadığı ilk turda 525 ms ve tur süresi 692 ms; varsayılan zaman aşımı 1 sn. Handler gerçek CDA doğrulaması yaptığında yeniden ölçülmeli.
