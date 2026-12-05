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
- Lisans: CC BY 4.0 (raporda kaynak gösterilmeli).
- Sayfa dosyayı artık vermezse aynı CC BY 4.0 arşivin kopyası:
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
(`results/validation/`). İki dosya ister; ikisi de `data/raw/` altında, git dışı.

- **PVGIS:** `python scripts/fetch_pvgis.py` (yukarıdaki 2. bölüm) →
  `data/raw/pvgis/istanbul_2019.json`.
- **OPSD Household Data** (Konstanz, Almanya; 15 dakika; CC BY 4.0), 2020-04-15 sürümü:
  https://data.open-power-system-data.org/household_data/2020-04-15/household_data_15min_singleindex.csv
  → `data/raw/opsd/household_data_15min_singleindex.csv`. Ana hatta (`run.py`,
  `analyze.py`) kullanılmaz; yalnızca karşılaştırma içindir.

6 Aralık 2026'da indirilen dosyaların SHA-256'sı (aynı dosya olduğunu doğrulamak için
`shasum -a 256 <dosya>`):

| Dosya | Boyut (bayt) | SHA-256 |
|---|---|---|
| `pvgis/istanbul_2019.json` | 825 182 | `0605439734165fd8d62803570689baab21c60bc135f5e0e626cabea78aec99e4` |
| `opsd/household_data_15min_singleindex.csv` | 60 485 116 | `eca7dee5ac6e53373cd0209bc05ba3383cd860bfa5d5e995f74fa78db8857c58` |

OPSD'de 6 konut var. residential1'de PV var ama şebekeye verme sayacı yok, tam
tüketimi çıkarılamaz; karşılaştırmaya girmez. PV'li konutların tüketimi
alım + PV − verme diye türetilir.
