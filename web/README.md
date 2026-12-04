# Simülatör arayüzü

`index.html` tek dosyalık, kurulumsuz bir simülatördür. Tarayıcıda açılır; sunucu, Python ya da ZeroMQ gerektirmez.

Açmak için dosyayı çift tıklayın ya da repo kökünde `python -m http.server 8000` çalıştırıp `http://localhost:8000/web/` adresine gidin.

| Sekme | İçerik |
|---|---|
| Simülasyon | Model parametreleri (prosumer/consumer sayısı, PV, batarya, mevsim, gün, tarife, seed), topluluk haritası, emir defteri, işlemler, güç ve SoC grafikleri. P2P (CDA) ve pazarsız baseline arasında geçiş. |
| Sonuçlar | Şebeke bağımlılığı, azalma, talep karşılama, tasarruf, enerji dengesi hatası; hane bazında fatura. |
| Veri | Şimdiki ve gelecek senaryolar, ev tablosu (katılım günüyle), tarife ve batarya parametreleri, CSV profil (`timestamp,household_id,pv_kw,load_kw`), JSON ve sonuç CSV aktarımı. |

Simülasyon kuralları `microgrid/` ile aynıdır; rastgele sayı üreteci farklı olduğu için sonuçlar Python koşusuna yakın çıkar, birebir aynı çıkmaz.
