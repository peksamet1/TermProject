# Veri

Simülasyonun ortak profil formatı (her satır = bir hane, bir 15 dakikalık adım):

```
timestamp,household_id,pv_kw,load_kw
2012-12-30 00:00:00,H01,0.0,0.21
```

`pv_kw` ve `load_kw` o 15 dakikanın ortalama gücüdür (kW). Okuyucu:
`microgrid/profiles/timeseries.py`.

| Dosya | Ne | Git'e girer mi |
|---|---|---|
| `sample/profiles_sample.csv` | 4 hane, 2 gün, sentetik (testler ve deneme için) | Evet |
| `raw/` | İndirilen ham veri | Hayır (`.gitignore`) |
| `profiles_*.csv` | Üretilen büyük profil dosyaları | Hayır (`.gitignore`) |

## 1. Tüketim: Ausgrid Solar Home Electricity Data

- Sayfa: https://www.ausgrid.com.au/Industry/Our-Research/Data-to-share/Solar-home-electricity-data
- İndir: "Solar home half-hour data - 1 July 2012 to 30 June 2013" (zip).
- Zip'i aç, içindeki CSV'yi `data/raw/ausgrid/` içine koy.
- Lisans: CC BY 3.0 Australia (arşivin README'sine göre; raporda kaynak gösterilmeli).
- Sayfa dosyayı artık vermezse aynı arşivin kopyası:
  https://pierreh.eu/downloads/Ausgrid_solar_home_data.zip
  İçindeki `Solar home 2012-2013.csv` bu hattın girdisidir.
- Biçim: başta bir başlık satırı, sonra `Customer, Generator Capacity, Postcode,
  Consumption Category, date, 0:30 ... 0:00, Row Quality`. Değerler yarım
  saatlik kWh. Tüketim = `GC` + `CL`; `GG` (Avustralya PV'si) kullanılmaz.

## 2. Güneş: PVGIS (İstanbul)

Kolay yol: `python scripts/fetch_pvgis.py` (dosya `data/raw/pvgis/istanbul_2019.json`).

Script çalışmazsa site üzerinden:

1. https://re.jrc.ec.europa.eu/pvg_tools/en/ aç, "HOURLY DATA" sekmesi.
2. Konum: 41.01, 28.98 (İstanbul). Veritabanı PVGIS-SARAH3, yıl 2019 – 2019.
3. "PV power" işaretle: installed peak power **1** kWp, system loss 14 %,
   slope 30°, azimuth 0°.
4. CSV indir, `data/raw/pvgis/istanbul_2019.csv` olarak kaydet.

## 3. Profil dosyasını üret ve çalıştır

```
python scripts/build_profiles.py --ausgrid "data/raw/ausgrid/<dosya>.csv" --pvgis data/raw/pvgis/istanbul_2019.json
python run.py --profiles data/profiles_istanbul.csv --start 2013-01-15 --days 7
```

Dönüşüm (`microgrid/profiles/real_data.py`): yarım saat → iki eşit 15 dk,
ortalama hane ~2.400 kWh/yıl olacak şekilde tek katsayıyla ölçek, tarihler
182 gün kaydırılır (Avustralya kışı → İstanbul yazı), PV = PVGIS kW/kWp ×
hanenin kWp'si (5 kW ±%20). Script sonunda günlük ortalama tüketim ve PV'yi
yazar; tüketim ~6.6 kWh/gün çıkmalı.

## Doğrulama: PVGIS ve OPSD Household Data

`python -m experiments.validate` sentetik profilleri gerçek veriyle karşılaştırır
(`results/validation/`). Dosyalar `data/raw/` altında, git dışı.

- **PVGIS, 2005–2023 (19 yıl):** iki seri, aynı ayarlar (İstanbul 41.01/28.98, 1 kWp,
  %14 kayıp, güney). Tek yılın havası karşılaştırmayı bozmasın diye çok yıllı.
  `ANGLE=30` ve `ANGLE=0` (yatay, isteğe bağlı) için:

  ```
  curl -o data/raw/pvgis/istanbul_2005_2023_angle$ANGLE.json \
    "https://re.jrc.ec.europa.eu/api/v5_3/seriescalc?lat=41.01&lon=28.98&pvcalculation=1&peakpower=1&loss=14&angle=$ANGLE&aspect=0&startyear=2005&endyear=2023&outputformat=json"
  ```

- **OPSD Household Data** (Konstanz, Almanya; 15 dakika; CC BY 4.0), 2020-04-15 sürümü:
  https://data.open-power-system-data.org/household_data/2020-04-15/household_data_15min_singleindex.csv
  → `data/raw/opsd/household_data_15min_singleindex.csv`. Ana hatta (`run.py`,
  `analyze.py`) kullanılmaz; yalnızca karşılaştırma içindir.

6 Aralık 2026'da indirilen dosyaların SHA-256'sı (aynı dosya olduğunu doğrulamak için
`shasum -a 256 <dosya>`; PVGIS aynı ayarlarla sonradan farklı bir sürüm verirse bu
değerler değişir ve karşılaştırma yeniden koşulmalıdır):

| Dosya | Boyut (bayt) | SHA-256 |
|---|---|---|
| `pvgis/istanbul_2005_2023_angle30.json` | 15 640 545 | `a1b61efd5838ca9ff4e13398cf1231a6415d7dc89b1b87982786da9d67461e5a` |
| `pvgis/istanbul_2005_2023_angle0.json` | 15 590 028 | `3c6a0bf873d45512a1baa27238c8e671e78c045a4191c1104c6febf0baf7c068` |
| `opsd/household_data_15min_singleindex.csv` | 60 485 116 | `eca7dee5ac6e53373cd0209bc05ba3383cd860bfa5d5e995f74fa78db8857c58` |

- **EPİAŞ Ağırlıklandırılmış Profil Katsayıları, 2021** (12 aylık Excel; resmi duyuru:
  https://www.epias.com.tr/en/announcements/market/electricity/profile-coefficients-for-2021/).
  Ay `MM` için `https://www.epias.com.tr/wp-content/uploads/2020/12/MM-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx`
  → `data/raw/epias/`. Betik çalışma kitabını Excel'de açmaz; zip içindeki XML'i standart
  kütüphaneyle okur, yalnızca `Mesken - AG` / tek zamanlı satırları alır. İndirirken zip
  içeriği listelendi: makro, gömülü nesne, dış bağlantı yok (Haziran'da yalnızca yazıcı
  ayarı parçası var, dosya içi bağlantılı).

| Dosya | Boyut (bayt) | SHA-256 |
|---|---|---|
| `epias/01-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 18 330 190 | `c7ad49f9e799c29ee553b41cbe1458f16f79fcddc64076c1ba585327cc080c7b` |
| `epias/02-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 16 544 632 | `3ecc7c6059fa81d7661598c755c842181b909bad5c8532dda45c9cfb8a8f2ebf` |
| `epias/03-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 18 289 978 | `583355058968700d4c0c6a4eada4f5dd6652a02eaa35a1ca00927b4b83265c77` |
| `epias/04-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 17 703 917 | `b3402da8c5bbd6b393076e57b6b8a4b1ac65394172a089c748cb89bc2e78e94b` |
| `epias/05-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 18 154 596 | `fd18f358a705dfd3434a9c88e77766a8233e0a37f4a140ea519864b179f05384` |
| `epias/06-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 17 701 425 | `07f97e64ecb8f1c2d7954d34a92a7c156b07512feaf4619efd3d92a79e76f74b` |
| `epias/07-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 18 107 086 | `9f24665871fd5f625db3ac40ec5482854f66684b43891511b8894d6fecc0cf76` |
| `epias/08-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 18 353 167 | `a7218c9cfec9b068a98a867b827d76563d6f12de0692958dd93ecedcb4c61373` |
| `epias/09-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 17 727 489 | `e7fd16898f158c72676d18d06f8e9fc40893efca562ece0c502be444950f95e6` |
| `epias/10-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 18 321 673 | `cb4e963b9a1f0e30c3d6104ec66c268df723c0ce70a4bc42e840ef22c57ce620` |
| `epias/11-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 17 695 046 | `7a83c5f7a57c92cfd9eeb36389322429d52183d4fdeef2cc1fc5a3a436d793e9` |
| `epias/12-2021_Agirliklandirilmis_Profil_Katsayilari.xlsx` | 18 256 356 | `3f1709cae217bc205623a299b89ae7d20bc14217c3804a74f271a23a0e5f391a` |

OPSD'de 6 konut var. residential1'de PV var ama şebekeye verme sayacı yok, tam
tüketimi çıkarılamaz; karşılaştırmaya girmez. PV'li konutların tüketimi
alım + PV − verme diye türetilir.
