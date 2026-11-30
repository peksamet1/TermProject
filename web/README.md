# Web arayüzü

`index.html` tek dosyalık, kurulumsuz bir arayüzdür. Python modelinin (Mesa + CDA + batarya) kurallarını tarayıcıda JavaScript ile yeniden koşar; sunucu, Python ya da ZeroMQ gerektirmez.

## Açmak

- Dosyayı çift tıklayıp tarayıcıda açmak yeterli.
- Ya da repo kökünde: `python -m http.server 8000` ve tarayıcıda `http://localhost:8000/web/`.

## Bölümler

| Sekme | Ne gösterir |
|---|---|
| Nasıl çalışır | Bir 15 dakikalık adımın dört aşaması (ajan kararı, CDA, SimPy batarya, ödeme), simülasyondan gerçek rakamlarla. Fiyat bandı ve merkezsiz ZeroMQ yapısı. |
| Canlı simülasyon | Topluluk haritası, emir defteri, adımdaki işlemler, güç ve SoC grafikleri. P2P (CDA) ile pazarsız baseline arasında geçiş. Eve tıklayınca o evin kararı. |
| Sonuçlar | `microgrid/metrics.py` ile aynı KPI'lar: şebeke bağımlılığı, azalma, talep karşılama, tasarruf, enerji dengesi hatası. Hane bazında fatura. |
| Veri yönetimi | Şimdiki ve gelecek senaryolar: evler (PV, tüketim ölçeği, batarya, katılım günü), tarife, mevsim, batarya parametreleri. Ortak formatta CSV profil (`timestamp,household_id,pv_kw,load_kw`). JSON ve sonuç CSV dışa/içe aktarımı. |

## Modelle ilişkisi

Kurallar `faz6` dalındaki koddan alındı: doluluğa göre batarya payı ve fiyat (`strategy.py`), CDA eşleştirmesi ve orta nokta fiyatı (`cda.py`), plan/uygula ayrımı, kapasite kaybı ve yedek şebeke (`battery.py`, `model.py`), sentetik profiller (`profiles/`). Rastgele sayı üreteci numpy'den farklı olduğu için sonuçlar Python koşusuna yakındır, birebir aynı değildir (yaz varsayılanında bağımlılık azalması ~%45, Python'da %47.7 ± 1.6).

Senaryolar dosya olarak açıldığında tarayıcının yerel deposunda tutulur; kalıcı saklamak için JSON olarak dışa aktarın.
