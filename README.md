<img src="assets/logo.svg" alt="VeriKöprü" width="96" align="left" hspace="14"/>

# VeriKöprü

**TR Dizin bibliyometri aracı** — TR Dizin'in açık API'sinden bibliyometrik veri
çeken ve çekilen veriyi **VOSviewer** ile **bibliometrix (R)** araçlarının okuduğu
biçimlere dönüştüren, genel amaçlı ve yeniden-üretilebilir bir Python aracı.

<br clear="left"/>

> **VeriKöprü** bir *veri köprüsü*dür: TR Dizin'in açık verisi ile
> VOSviewer/bibliometrix'in analiz dünyası arasında bağ kurar — ham kayıtları bu
> araçların doğrudan okuyabildiği biçime (WoS) taşır. (Komut/paket adı: `verikopru`.)

Herhangi bir konuya uygulanabilir; arama ve filtreler ayrıntılı biçimde
özelleştirilebilir. İki işi tek programda, **ayrı aşamalar (alt-komutlar)**
hâlinde yapar:

1. **`cek`** — API'den veri toplar (ham JSON + CSV + faset sayımları + çalışma
   üst-verisi + günlük).
2. **`donustur`** — kayıtlı ham JSON'u VOSviewer/bibliometrix biçimlerine çevirir
   (yeniden çekmeden).
3. **`tumu`** — ikisini sırayla çalıştırır.

Çekilen veri; eş-sözcük (anahtar kelime eş-geçişi), eş-yazarlık ağı,
bibliyometrik performans ve (referanslar çekildiğinde) atıf-ağı analizlerinde
kullanılabilir.

---

## Kurulum

Python 3.9 veya üzeri gerekir. Tek dış bağımlılık `requests`'tir.

```bash
# (önerilir) sanal ortam
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

Kimlik doğrulaması **gerekmez**.

İki kullanım biçimi vardır: **grafik arayüz** (pencere) ya da **komut satırı**.

---

## Grafik arayüz (önerilen — kolay kullanım)

Tüm seçenekleri bir pencere üzerinden, komut yazmadan kullanmak için:

```bash
python arayuz.py
# eşdeğer: python verikopru.py arayuz   ya da   python -m verikopru arayuz
```

Açılan pencerede:

- **Sihirbazla başlat…**: çekime başlamadan önce adım adım sorular sorar
  (terimler → arama alanları → filtreler → kayıt yeri → özet), ayarları ana
  forma yazar ve çekimi başlatır. Yeni başlayanlar için önerilen yoldur.
- Üstte **işlemi** seçin: *Veri çek (arama + tüm çıktılar)* ya da *Kayıtlı veriyi
  dönüştür*. "Veri çek" hem ham veriyi hem de VOSviewer/bibliometrix'in okuduğu
  **WoS `.txt`** dosyasını ve atıf kenar listesini birlikte üretir.
- **Arama** sekmesi: terimler (her satıra bir terim), mantık (VE/VEYA), alan kapsamı,
  sıralama, sayfa boyutu; *Dönüştür* için ham JSON dosyası seçimi.
- **Filtreler** sekmesi: yıl aralığı, dil, erişim türü, belge türleri, yayın türü,
  RETRACTED seçeneği, API fasetleri.
- **Çıktı ve Ağ** sekmesi: çıktı klasörü, üretilecek bileşenler (otomatik ya da elle
  seçim), RIS, yazar adı normalizasyonu, referans yenileme, hız/zaman aşımı
  ayarları, deneme modu.
- **Görünüm** menüsü: *Sistem* / *Açık* / *Koyu* tema; tercih sonraki açılışlar
  için saklanır.
- **Çalıştır** ile işlem arka planda başlar; ilerleme ve günlük canlı görünür.
  **Durdur** uzun çekimi nazikçe iptal eder. Bitince **Çıktı klasörünü aç** ile
  dosyalara ulaşırsınız.

Grafik arayüz de ek bağımlılık gerektirmez (Tkinter Python ile birlikte gelir).

---

## Komut satırı

```bash
python verikopru.py <alt-komut> ...
# ya da
python -m verikopru <alt-komut> ...
```

---

## Hızlı başlangıç

```bash
# Tek terimle çek (başlıkta ara), 2015 ve sonrası
python verikopru.py cek deprem --kapsam baslik --yil-min 2015

# Önce tek sayfa çekip özet gör (test)
python verikopru.py cek deprem --dry-run

# Çoklu terim, hepsi geçsin (VE), referanslarla birlikte
python verikopru.py cek "yapay sulak alan" arıtma --mantik VE --referans-cek

# Kayıtlı ham JSON'u dönüştür (yeniden çekmeden)
python verikopru.py donustur cikti/trdizin_ham_20250115.json --ris

# Çek + dönüştür, sosyal bilimler veritabanı ile
python verikopru.py tumu deprem --facet facet-database=SOCIAL --out-dir sonuc
```

---

## Önerilen iş akışı: geniş çekim → eleme → temiz dönüştürme

VOSviewer/bibliometrix'e verilecek **nihai** dosyalar iki aşamada üretilir;
araç bu akış için tasarlanmıştır:

1. **Geniş çekim** — terimlerinizle geniş bir külliyat çekin:
   ```bash
   python verikopru.py cek "iklim değişikliği" kuraklık --kapsam baslik+anahtar_kelime
   ```
   Çıktılar arasındaki **`eleme_listesi_*.xlsx`** (Excel), her kaydın külliyata
   *neden* girdiğini gösterir. Yayın türüne göre bloklanmış (elenmesi muhtemel
   türler üstte, araştırma/derleme en sonda), tür içinde başlığa göre Türkçe
   alfabetik sıralıdır. **`mukerrer_adaylar_*.csv`** olası çifte kayıtları ayrıca
   listeler (bu bilgi eleme Excel'ine de gömülüdür).

2. **Eleme (Excel'de)** — `eleme_listesi_*.xlsx` dosyasını Excel'de açın. Başlık
   satırı ile **`id` ve `karar` sütunları dondurulmuştur** (sağa kaydırırken
   görünür kalır); tüm sütunlar filtrelenebilir. Sütunlar:

   | Sütun | Ne işe yarar |
   |---|---|
   | `id` | Kaydın TR Dizin kimliği (dışlama listesine bunu kopyalayacaksınız) |
   | `karar` | Açılır liste: **ELE** (analiz dışı) / **TUT** (koru). Boş bırakılabilir. |
   | `yayin_turu` | Yayın türü (Türkçe): Araştırma Makalesi, Derleme, Olgu Sunumu, Çeviri, Kitap Tanıtımı… — tür bazlı toplu eleme için |
   | `baslik`, `dergi` | Başlık ve dergi (elemeyi başlığa/anahtar kelimeye bakarak yaparsınız) |
   | `eslesme_turu` | `tam-sozcuk` ya da `turev` (terim başka sözcüğün içinde — olası yanlış-pozitif) |
   | `eslesen_sozcukler`, `eslesme_alanlari` | Terimin hangi sözcükte/alanda eşleştiği |
   | `anahtar_kelimeler` | Kaydın anahtar kelimeleri |
   | `mukerrer_grup`, `mukerrer_onerisi` | Mükerrer aday grubu ve dışlama önerisi (`evet`) |
   | `notlar` | Serbest notunuz |

   **Pratik yol:** Sütun filtrelerini kullanın — `eslesme_turu = turev` (konu
   dışı adaylar), `yayin_turu` (elenecek türler), `mukerrer_onerisi = evet`
   (çifte kayıtlar). Elenecek satırların `karar` hücresine açılır listeden
   **ELE** seçin, gerekirse `notlar` yazın. Sonra `karar = ELE` filtresini
   uygulayıp görünen **`id` sütununu kopyalayın** ve satır başına bir kimlik
   olacak biçimde bir metin dosyasına yapıştırın:
   ```text
   # haric_idler.txt — analiz dışı bırakılanlar
   123456   # konu dışı (türev eşleşme)
   234567   # mükerrer ikiz
   ```
3. **Temiz dönüştürme** — geniş çekimin ham JSON'u + dışlama listesiyle:
   ```bash
   python verikopru.py donustur cikti/.../trdizin_ham_20250115.json --haric-id haric_idler.txt
   ```
   Sonuç, dışlananlar **tüm dosyalardan** (atıf kenarları dahil) düşülmüş
   **temiz sürüm**dür ve `temiz-<tarih>` adlı ayrı bir klasöre yazılır —
   analize bu klasörün dosyaları verilir. Dışlanan kimlikler üst-veriye
   (`dislanan_idler`) işlendiğinden süreç yeniden-üretilebilir kalır.

Grafik arayüzde aynı akış: "Veri çek" → eleme dosyalarını gözden geçir →
"Kayıtlı veriyi dönüştür" + **Dışlanacak kimlikler** alanı.

---

## Aşamalar (alt-komutlar)

### `cek`
API'yi **boş sayfaya kadar** sayfalar, kayıtları `id` ile tekilleştirir,
istemci-tarafı filtreleri uygular ve veriyi tüm çıktı biçimlerine dönüştürür.
Üretilen dosyalar: ham JSON, düz CSV, faset sayımları, **WoS-tarzı etiketli metin
(`.txt`)**, atıf kenar listesi, çalışma üst-verisi ve ayrıntılı günlük.
Referanslar arama yanıtında zaten geldiğinden dönüştürme için ek istek
gerekmez — bu yüzden `cek` doğrudan VOSviewer/bibliometrix'in okuduğu `.txt`'yi de
verir.

### `donustur`
Önceden kaydedilmiş bir **ham JSON** dosyasını girdi alır ve yeniden çekmeden
tüm türev çıktıları üretir. İstemci-tarafı filtreler (yıl/dil/erişim/tür/yayın
türü) burada da uygulanır; böylece mevcut veriden süzülmüş bir külliyat ve onun
tüm çıktıları (WoS metni, CSV, sayımlar, atıf ağı, raporlar, dönüşüm üst-verisi)
yeniden üretilebilir.

```bash
python verikopru.py donustur <ham_json_yolu> [--yayin-turu RESEARCH COMPILATION] \
    [--dil TUR ENG] [--ris] [--de-dili ikisi] [--out-dir ...]
```

### `tumu`
`cek` komutunun eşdeğer bir takma adıdır; aynı çıktıları üretir (çek + dönüştür).

---

## Özelleştirme seçenekleri

Aşağıdaki ayarların tümü hem **yapılandırma dosyası** (`--config dosya.json`) hem
de **komut satırı** ile verilebilir. Öncelik sırası: varsayılanlar → yapılandırma
dosyası → komut satırı (sonraki öncekini geçersiz kılar). Örnek dosya:
[`ornek_yapilandirma.json`](ornek_yapilandirma.json).

### Arama
| Seçenek | Açıklama | Varsayılan |
|---|---|---|
| `terimler` (konumsal) | Bir veya birden çok arama terimi | — |
| `--mantik {VE,VEYA}` | Çok terimde birleşim mantığı | `VEYA` |
| `--kapsam` | Aramanın yapılacağı alan(lar). Tek alan (`baslik`/`anahtar_kelime`/`ozet`/`yazar`/`dergi`), `+` ile birleşim (ör. `baslik+anahtar_kelime`) ya da `herhangi`. Bir kayıt, terimlerden (mantığa göre) seçili alanlardan **herhangi birinde** geçerse dâhil edilir; iki dilli (TR+EN) alanlara birlikte bakılır. | `baslik+anahtar_kelime` |
| `--sirala` | API sıralaması (ör. `publicationYear-DESC`, `relevance-DESC`, `orderCitationCount-DESC`) | `publicationYear-DESC` |
| `--limit` | Sayfa boyutu | `100` |
| `--facet ANAHTAR=DEGER` | API faset filtresi (tekrarlanabilir) | — |

**Sunucu-tarafı arama hakkında önemli not (canlı sınandı):** TR Dizin API'sinin
`q` parametresi **alan-kısıtlı arama** (alan-öneki `title:...` düz metin gibi işlenir ve alanla sınırlamaz) ve
**boole `OR`** (iki terimli `a OR b` sorgusu birleşim değil kesişim/AND verir)
**desteklemez**; varsayılan operatör AND'dir. Bu yüzden:
- Alan kapsamı **istemci-tarafında** uygulanır (veri geniş `q` ile çekilir,
  seçilen alan(lar) kayıt içeriği üzerinde süzülür).
- Çok terim için her terim **ayrı çekilir** ve `id` ile birleştirilip
  tekilleştirilir.
- Kullanılan mod çalışma üst-verisine `alan_arama_yontemi: "istemci"`,
  `sunucu_tarafi_alan_aramasi: false`, `sunucu_tarafi_boole_or: false` olarak yazılır.

> Çok terimli geniş bir külliyatta bu, yüz binlerce kayıt çekmek anlamına
> gelebilir (sunucu süzemediği için); bu kabul edilen bir maliyettir. `--max-pages`
> yalnızca testte sayfa sınırlar; **varsayılan çekim sınırsızdır**.

### Filtreler (istemci-tarafı, her adım günlüğe ve üst-veriye işlenir)
| Seçenek | Açıklama |
|---|---|
| `--yil-min`, `--yil-max` | Yayın yılı aralığı |
| `--dil TUR ENG` | Dil filtresi — kaydın **birincil (yayın) diline** göre süzer; başka dildeki bir makale İngilizce özeti var diye İngilizce sayılmaz |
| `--erisim {OPEN,CLOSED}` | Erişim türü |
| `--tur ...` | Belge türü (`docType`; ör. `PAPER`, `PROJECT`) |
| `--yayin-turu RESEARCH COMPILATION` | **Yayın türü** (`publicationType`) filtresi — araştırma makalesi / derleme / olgu sunumu / çeviri vb. ayrımı bu alandadır (docType'tan farklıdır) |
| `--retracted-dahil` | Geri çekilmiş (`RETRACTED`) kayıtları da dâhil et — varsayılan olarak **dışlanır** ve dışlanan sayı günlüğe yazılır |
| `--haric-id dosya.txt` | Dışlama listesi: satır başına bir kayıt kimliği (`#` yorumları ve boş satırlar yok sayılır). Kimlikler **tüm çıktılardan** düşülür; kenar dosyalarında hedef/atıf-yapan olarak da görünmezler. Dışlananlar üst-veriye (`dislanan_idler`) ve filtre sayımına (`haric_id`) işlenir. |

> API faset filtreleri (`--facet`) sunucu tarafında daraltma yapar; yukarıdaki
> filtreler ise çekilen kayıtlar üzerinde istemci-tarafında uygulanır. Her filtre
> adımının kaç kaydı elediği günlüğe ve çalışma üst-verisine yazılır. Hiçbir
> istemci filtresi verilmezse araç tek satırlık bir uyarı basar (külliyat yalnız
> terim/kapsam ile sınırlanmıştır).

### Referans / atıf
| Seçenek | Açıklama | Varsayılan |
|---|---|---|
| `--referans-cek` / `--fetch-references` | Referansları tekil-kayıt uç noktasından yenile (yavaştır) | kapalı |

> **Not:** TR Dizin arama yanıtı kayıt başına `references` listesini **zaten
> içerir**. Bu yüzden atıf kenar listesi (`trdizin_atif_kenarlari_*.csv`) çekilen
> veriden doğrudan, ek istek olmadan üretilir. `--referans-cek` yalnızca
> referansları tekil-kayıt uç noktasından (kayıt başına bir istek) yeniden çeker;
> uç noktalar genelde aynı veriyi döndürdüğünden bu seçenek çoğu durumda
> gereksizdir ve yavaştır — yalnızca arama listesinin eksik olabileceğinden
> şüpheleniyorsanız kullanın.

### Dönüştürme
| Seçenek | Açıklama | Varsayılan |
|---|---|---|
| `--de-dili {TUR,ENG,ikisi}` | WoS `DE` anahtar kelime dili (`ikisi` = tüm diller birleşik) | `ikisi` |
| `--tercih-dili` | Başlık/özet için tercih edilen dil kodu | `TUR` |
| `--ris` | RIS çıktısı da üret | kapalı |
| `--ad-normalizasyonu-kapali` | Yazar adlarını Türkçe-duyarlı başlık durumuna normalize ETME. Varsayılan davranış normalize eder (ör. "ADI SOYADI" → "Adı Soyadı"): aynı adın BÜYÜK-HARF ve karışık yazımları eş-yazarlık ağında tek düğümde birleşir; kimlik (ORCID) birleştirmesi değişmez. | normalizasyon açık |
| `--yazar-varyant-birlestir` | Yalnızca Türkçe karakter (ç/ğ/ı/ö/ş/ü) farkıyla ayrılan yazım ikizi yazar adlarını çıktılarda **otomatik birleştir** (hedef: Türkçe-karakterli biçim). Ham JSON orijinal adlarla kalır; birleştirme günlüğe ve üst-veriye yazılır. Kapalıyken yalnızca aday raporu üretilir. | kapalı |

### Çalıştırma denetimi
| Seçenek | Açıklama |
|---|---|
| `--out-dir` | Çıktı klasörü (varsayılan `cikti`) |
| `--config` / `--yapilandirma` | JSON yapılandırma dosyası — külliyat tanımını (terimler, kapsam, tüm filtreler) tek dosyada sabitler. Kullanılan dosya çıktı klasörüne **olduğu gibi kopyalanır** ve üst-veriye yazılır; komut bayrakları dosyayı geçersiz kılabilir (geçersiz kılmalar günlüğe yazılır). |
| `--uret a,b,c` | Üretilecek bileşenler: `ham,csv,sayimlar,aggregations,wos,ris,atif,mukerrer,kalite,varyant,eleme,ustveri` |
| `--max-pages` | Sorgu başına azami sayfa (test için) |
| `--dry-run` | Yalnızca ilk sayfayı çekip özet bas |
| `--devam` | Önceki checkpoint'ten devam et |
| `--istek-bekleme` | İstekler arası bekleme (sn, varsayılan `1.0`) |
| `--azami-deneme` | Azami yeniden deneme (varsayılan `5`) |
| `--zaman-asimi` | İstek zaman aşımı (sn, varsayılan `30`) |
| `-v, --ayrintili` | Ayrıntılı (DEBUG) günlük |

---

## Çıktılar

Her arama, kayıt (temel) klasörünün altında **tarih-saat ve arama sözcüğüyle
adlandırılmış ayrı bir alt-klasöre** yazılır (ör. `cikti/20250115-103000_deprem/`).
Dosya adlarında tarih (`YYYYAAGG`) bulunur.

| Dosya | İçerik |
|---|---|
| `trdizin_wos_<tarih>.txt` | **WoS-tarzı etiketli metin** (VOSviewer + bibliometrix girdisi — **asıl analiz dosyası**). `CR` alanı kanonikleştirilir: TR Dizin'de eşleşen hedeflerin CR'ı hedef üst-verisinden üretilir (aynı esere atıflar bit-özdeş, `DOI TRDIZIN:id` anahtarıyla), eşleşmeyenler en-iyi-çaba `SOYAD H, YYYY, ...` biçimine normalize edilir. `C1` satırları ülkeyle biter. |
| `cr_ayristirma_raporu_<tarih>.txt` | CR satırlarının ayrıştırma dökümü: kaç satır kanonik, kaç satır normalize, kaç satır dokunulmamış (sayı + yüzde) |
| `yazar_varyant_adaylari_<tarih>.csv` | Türkçe-karakter katlaması altında çakışan yazar adı grupları (ASCII/Türkçe yazım ikizleri). **Yalnız rapor** — otomatik birleştirme yapılmaz. |
| `vosviewer_yazar_esanlamlilari_<tarih>.txt` | Varyant gruplarından üretilen VOSviewer eşanlamlılar (thesaurus) iskeleti — kullanmadan önce gözden geçirin |
| `cr_varyant_adaylari_<tarih>.csv` | Aynı esere ait olması muhtemel atıf (CR) yazım varyantları — TR Dizin'de bulunmayan kitapların stil farkları ve kısmen eşleşmiş eserlerin ikizleri. Toplam atıf ağırlığına göre sıralı; **yalnız rapor**. |
| `vosviewer_kaynak_esanlamlilari_<tarih>.txt` | CR varyant gruplarından üretilen VOSviewer eşanlamlılar iskeleti (atıf haritasında biçim varyantlarını tek düğümde birleştirmek için) |
| `trdizin_sayimlar_<tarih>.csv` | **Süzülmüş külliyat sayımları** (`kategori, deger, sayi`): yazar/kurum/dergi/yıl/belge-türü. Bibliyometrik performansın asıl sayımı; bibliometrix ile çapraz-kontrol için. |
| `trdizin_<tarih>.csv` | Düzleştirilmiş tablo (`id, yil, dil, baslik, dergi, issn, yazarlar, kurumlar, anahtar_TUR, anahtar_ENG, atif_sayisi, doi, erisim, dokuman_turu`) |
| `ham_havuz_baglam_<tarih>.csv` | **İkincil/bağlam:** API'nin ham sorgu havuzunun (süzme öncesi geniş küme) faset sayımları. Süzülmüş külliyatı **tarif etmez**; analizde `trdizin_sayimlar` kullanılır. |
| `trdizin_ham_<tarih>.json` | Filtre sonrası kayıtların tam ham JSON'u (açık depo için) |
| `trdizin_<tarih>.ris` | (isteğe bağlı) RIS çıktısı |
| `trdizin_atif_kenarlari_<tarih>.csv` | (referans verisi varsa) `kaynak_id, hedef_id` atıf kenar listesi. Atıf kenarları yalnız **giden referanslardan** (`references.targetPublication`) üretilir; gelen atıflar ayrı dosyadadır. Öz-döngüler atılır, çiftler tekildir. |
| `trdizin_gelen_atif_<tarih>.csv` | (varsa) `atif_yapan_id, atif_alan_id` — **gelen** atıflar (`citedReferences` kaynaklı); `atif_alan_id` her zaman külliyat kaydıdır |
| `trdizin_eslesmeyen_referanslar_<tarih>.csv` | (referans verisi varsa) eşleşmeyen referansların ham metni |
| `mukerrer_adaylar_<tarih>.csv` | Aynı normalize başlık + yıl kombinasyonuna düşen olası ikizler. `haric_onerisi` sütunu, her grupta en eksiksiz kayıt dışındakileri dışlama **adayı** olarak işaretler (karar araştırmacınındır). **Yalnız rapor** — otomatik silme yapılmaz. |
| `eleme_listesi_<tarih>.xlsx` | İki aşamalı iş akışının tarama dosyası (**Excel**; başlık dondurulmuş + otomatik filtreli). Her kaydın külliyata neden girdiği: eşleşen sözcükler/alanlar, eşleşme türü (`tam-sozcuk`/`turev`), **yayın türü**, **mükerrer grup/öneri**, boş `karar` sütunu. Elenmesi muhtemel yayın türleri üstte (araştırma/derleme en sonda), tür içinde **başlığa göre alfabetik** (benzer başlıklı mükerrerler art arda). |
| `veri_kalite_raporu_<tarih>.txt` | Alan doluluk oranları (özet/anahtar kelime/DOI/ORCID/kurum/referans), anahtar kelime kapsamasının yıl dilimlerine dökümü, dil/yayın türü/erişim dağılımları, referans istatistikleri |
| `calisma_ustverisi_<tarih>.json` | Sorgu, alan kapsamı, arama yöntemi, filtreler, erişim tarih-saati, çekilen/filtre-sonrası sayılar, eşleşen-referans oranı, kenar kaynağı, araç sürümü |
| `donusum_ustverisi_<tarih>.json` | (`donustur` çalıştırmalarında) girdi dosyası, uygulanan filtreler ve eleme sayıları |
| `BENIOKU_ciktilar.txt` | Bu klasördeki çıktıların ne işe yaradığını anlatan açıklama |
| `calistirma.log` | Ayrıntılı günlük |

> **Sayımlar neden süzülmüş külliyattan?** API'nin ham havuzu (geniş tek bir sorgu
> için on binlerce kayıt) analiz edilecek külliyatı (başlık/anahtar-kelime süzmesinden geçen
> kayıtlar) tarif etmez ve yanlış popülasyon yansıtır. Bu yüzden performans sayımları
> **`trdizin_sayimlar`** dosyasında, yalnızca süzülmüş kayıtlardan üretilir. Ham havuz
> yalnızca bağlam için `ham_havuz_baglam` dosyasında saklanır.

### VOSviewer ve bibliometrix ile kullanım

Asıl çıktı **WoS-tarzı etiketli düz metin**tir; tek dosya her iki aracı da besler.

- **VOSviewer:** *Create → Map based on bibliographic data → Read data from
  bibliographic database files → Web of Science* ile `trdizin_wos_<tarih>.txt`
  dosyasını seçin.
- **bibliometrix (R):**
  ```r
  library(bibliometrix)
  M <- convert2df("trdizin_wos_20250115.txt", dbsource = "wos", format = "plaintext")
  ```

### WoS alan eşlemesi (kayıt başına)

```
PT J
AU  <yazar soyadı, ad baş harfi>      AF  <tam yazar adı>
TI  <başlık>                          SO  <dergi adı>
LA  <dil>                             DE  <yazar anahtar kelimeleri; ile ayrık>
AB  <özet>                            C1  <[Soyad, H] kurum, şehir, ülke>
CR  <ham referans metni>              TC  <iç atıf sayısı>
PY  <yayın yılı>                      DI  <doi>
UT  TRDIZIN:<id>
```

**Güvenilirlik notları:**

- **Eş-sözcük (`DE`) ve eş-yazarlık (`AU`/`AF`/`C1`) eşlemesi güvenilirdir.**
  İki dilli anahtar kelime bulunduğundan `DE`'ye yazılacak dil `--de-dili` ile
  seçilir (`TUR`/`ENG`/`ikisi`). `ikisi` seçeneği kaydın **tüm dillerindeki**
  anahtar kelimeleri (önce Türkçe, sonra İngilizce, sonra varsa diğer diller)
  birleştirir; böylece üç+ dilli kayıtlarda hiçbir anahtar kelime düşmez.
- Yazar adları TR Dizin'de "ad soyad" sırasında gelir; `AU` için son kelime soyad
  kabul edilir (sezgisel). Ad çakışmalarını azaltmak isteyen kullanıcılar
  bibliometrix'te tam ad alanı `AF`'yi kullanabilir.
- **Atıf/eş-atıf için ham `CR` dizgileri** VOSviewer'da (Türkçe serbest metin)
  güvenilir ayrışmayabilir. Bu yüzden ağ araçları için, `targetPublication > 0`
  bağlantılarından üretilen **temiz atıf kenar listesi**
  (`trdizin_atif_kenarlari_<tarih>.csv`) tercih edilmelidir; yönü daima
  "atıf yapan → atıf alan"dır. Gelen atıflar (`trdizin_gelen_atif_<tarih>.csv`)
  ile eşleşmeyen referansların ham metni ayrı dosyalarda saklanır.

---

## Sağlamlık

- Zaman aşımı, 5xx ve 429 durumlarında **yeniden deneme + üstel geri çekilme**
  (`Retry-After` başlığına saygı duyar).
- **Nazik hız sınırlama:** istekler arası yapılandırılabilir bekleme (varsayılan
  ~1 sn); paralel/agresif istek yapılmaz.
- **Checkpoint/sürdürülebilirlik (büyük çekimler için):** kabul edilen (filtreden
  geçen) kayıtlar geldikçe bir JSONL dosyasına eklenir, küçük bir ilerleme dosyası
  ise her sayfadan sonra atomik olarak yazılır. Böylece bellek süzülmüş külliyat
  boyutuyla sınırlı kalır ve kesinti olursa `--devam` (arayüzde "devam et") ile en
  çok bir sayfa yeniden çekilerek kalınan yerden sürdürülür. Grafik arayüzde
  **Durdur** uzun çekimi nazikçe iptal eder (denetim noktası korunur).
- Sayfa boyutu üst sınırı otomatik sınırlanır; tüm alanlar savunmacı okunur
  (`null`/eksik toleransı); metin UTF-8'dir; kayıtlar `id` ile tekildir.

---

## Hazır uygulamalar (Mac / Windows)

Python kurmak istemeyen kullanıcılar için bağımsız masaüstü uygulamaları
deponun **Releases (Sürümler)** sayfasından indirilebilir:

- **macOS:** `VeriKopru-macos.zip` → açın, `VeriKopru.app`'i çalıştırın.
- **Windows:** `VeriKopru-windows.zip` → açın, `VeriKopru.exe`'yi çalıştırın.

> İlk açılışta işletim sistemi "tanınmayan geliştirici" uyarısı verebilir
> (uygulama imzalı olmadığından). macOS'ta uygulamaya sağ tıklayıp **Aç**, Windows'ta
> **Daha fazla bilgi → Yine de çalıştır** ile açabilirsiniz.

## Kendiniz paketleme

Uygulamalar [PyInstaller](https://pyinstaller.org) ile üretilir (yalnızca derleme
sırasında gerekir; çalışma bağımlılığı değildir):

```bash
pip install pyinstaller
```

**macOS** (`.app` üretir):

```bash
pyinstaller --noconfirm --windowed --name VeriKopru --icon assets/icon.icns arayuz.py
# çıktı: dist/VeriKopru.app
```

**Windows** (`.exe` üretir — **Windows üzerinde** çalıştırılmalıdır):

```bash
pyinstaller --noconfirm --windowed --onefile --name VeriKopru --icon assets/icon.ico arayuz.py
# çıktı: dist\VeriKopru.exe
```

> PyInstaller çapraz derleme yapmaz (Mac'te Windows `.exe` üretilemez). Depodaki
> `.github/workflows/build.yml` iş akışı, `v1.0.0` gibi bir sürüm etiketi
> atıldığında her iki uygulamayı **GitHub üzerinde otomatik** derleyip Releases'e
> yükler:
>
> ```bash
> git tag v1.0.0
> git push origin v1.0.0
> ```

---

## Yeniden-üretilebilirlik için öneriler

- **Betiği, ham JSON'u ve çalışma üst-verisini açık depoya** (OSF/Zenodo)
  yatırın; böylece veri kümesi ve toplama yöntemi şeffaf ve yeniden-üretilebilir
  olur.
- Makalenizin yöntem bölümünde **erişim tarihini** (çalışma üst-verisindeki
  `erisim_tarihi`) ve kullanılan sorgu/filtreleri belirtin; bu bilgiler
  `calisma_ustverisi_<tarih>.json` dosyasından doğrudan alınabilir.
- Dahil etme/dışlama ölçütleri **kullanıcının kararıdır**; araç yalnızca veriyi
  çeker ve uyguladığı her filtre adımını şeffaf biçimde kaydeder.

---

## Proje yapısı

```
verikopru/
├── README.md
├── requirements.txt
├── ornek_yapilandirma.json
├── LICENSE                       # MIT lisansı
├── .gitignore
├── .github/workflows/build.yml   # otomatik mac+win derleme
├── assets/                       # logo.svg, favicon.svg, icon.icns, icon.ico
├── testler/                      # birim + bütünlük testleri (unittest)
├── verikopru.py                     # komut satırı başlatıcısı
├── arayuz.py                     # grafik arayüz başlatıcısı
└── verikopru/                       # paket
    ├── __init__.py
    ├── __main__.py            # python -m verikopru
    ├── cli.py                 # alt-komutlu argparse arayüzü
    ├── arayuz.py              # grafik arayüz (Tkinter)
    ├── servis.py              # ortak orkestrasyon (CLI + arayüz)
    ├── yapilandirma.py        # ayarlar, varsayılanlar, doğrulama
    ├── api.py                 # TR Dizin API istemcisi (yeniden deneme, hız sınırı)
    ├── cekme.py               # çekme aşaması (sayfalama, tekilleştirme, referanslar)
    ├── filtreleme.py          # istemci-tarafı filtreler
    ├── donusturme.py          # WoS/RIS/atıf kenar listesi üretimi
    ├── cikti.py               # dosya yazıcıları
    ├── surec.py               # çıktı adlandırma ve üst-veri üretimi
    ├── metin.py               # güvenli alan erişimi, Türkçe metin işleme
    └── gunluk.py              # günlükleme kurulumu
```

## Kullanılan API uç noktaları

- Arama: `GET https://search.trdizin.gov.tr/api/defaultSearch/publication/`
- Tekil kayıt (tam referanslar için):
  `GET https://search.trdizin.gov.tr/api/publicationById/{id}`

---

## Testler

Çekirdek davranışlar (alan kapsamı süzme, süzülmüş külliyat sayımları, ORCID ile
yazar birleştirme, WoS biçim geçerliliği, çok-terim tekilleştirme, yıl/yapılandırma
normalizasyonu) `testler/` altında **birim testleriyle** sabitlenmiştir. Ağ gerekmez:

```bash
python -m unittest discover -s testler
```

Bu testler ayrıca her sürüm derlemesinde GitHub Actions tarafından çalıştırılır.

---

## Lisans

Bu proje [MIT Lisansı](LICENSE) ile sunulur; serbestçe kullanılabilir,
değiştirilebilir ve dağıtılabilir.

## Katkı

Hata bildirimi ve katkılar için depodaki *Issues* ve *Pull Request* bölümleri
kullanılabilir. Araç TR Dizin'in açık API'sine nazik davranacak biçimde
(hız sınırlama, yeniden deneme) tasarlanmıştır; katkılarda bu yaklaşımın
korunması beklenir.
