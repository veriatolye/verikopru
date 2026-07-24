"""Dönüştürme aşaması: kayıtları VOSviewer/bibliometrix biçimlerine çevirir.

Asıl çıktı **WoS-tarzı etiketli düz metin**tir; hem VOSviewer ("Map based on
bibliographic data → Web of Science") hem de bibliometrix
(``convert2df(dbsource="wos", format="plaintext")``) bunu doğrudan okur.

Atıf/eş-atıf analizi için ham referans dizgileri (CR) Türkçe serbest metinde
güvenilir ayrışmadığından, ayrıca ``targetPublication > 0`` bağlantılarından
temiz bir **atıf kenar listesi** üretilir; eşleşmeyen referanslar ayrı dosyada
saklanır.
"""

from __future__ import annotations

import collections
import re
import statistics
from typing import Any, Dict, Iterable, List, Tuple

from .metin import (
    baslik_durumu, ic_alan, ilk_dolu, listeye_cevir, metni_al, normallestir,
    tek_satir, turkce_buyut, turkce_sira_anahtari, yil_tamsayi,
)

# Dil kodu → WoS dil adı (LA alanı tam ad bekler).
DIL_ADI = {
    "TUR": "Turkish",
    "ENG": "English",
    "GER": "German",
    "FRE": "French",
    "FRA": "French",
    "SPA": "Spanish",
    "ITA": "Italian",
    "RUS": "Russian",
    "ARA": "Arabic",
}


# --- Alan seçiciler -----------------------------------------------------------


def _abstract_secimi(kayit: Dict[str, Any], tercih_dili: str) -> Dict[str, Any]:
    """Tercih edilen dildeki ``abstracts`` öğesini döndürür; yoksa ilk öğeyi.

    Hiç ``abstracts`` yoksa boş sözlük döner.
    """
    ogeler = [o for o in listeye_cevir(kayit.get("abstracts")) if isinstance(o, dict)]
    if not ogeler:
        return {}
    hedef = metni_al(tercih_dili).upper()
    for oge in ogeler:
        if metni_al(oge.get("language")).upper() == hedef:
            return oge
    return ogeler[0]


def baslik(kayit: Dict[str, Any], tercih_dili: str) -> str:
    """Tercih edilen dilde başlık; yoksa herhangi bir dilde dolu olan ilk başlık."""
    secim = _abstract_secimi(kayit, tercih_dili)
    if metni_al(secim.get("title")):
        return tek_satir(secim.get("title"))
    for oge in listeye_cevir(kayit.get("abstracts")):
        if metni_al(ic_alan(oge, "title")):
            return tek_satir(ic_alan(oge, "title"))
    return ""


def ozet(kayit: Dict[str, Any], tercih_dili: str) -> str:
    """Tercih edilen dilde özet; yoksa dolu olan ilk özet."""
    secim = _abstract_secimi(kayit, tercih_dili)
    if metni_al(secim.get("abstract")):
        return tek_satir(secim.get("abstract"))
    for oge in listeye_cevir(kayit.get("abstracts")):
        if metni_al(ic_alan(oge, "abstract")):
            return tek_satir(ic_alan(oge, "abstract"))
    return ""


def _dildeki_anahtarlar(kayit: Dict[str, Any], dil_kodu: str) -> List[str]:
    """Belirli bir dildeki anahtar kelimeleri döndürür."""
    hedef = dil_kodu.upper()
    for oge in listeye_cevir(kayit.get("abstracts")):
        if metni_al(ic_alan(oge, "language")).upper() == hedef:
            return [metni_al(k) for k in listeye_cevir(ic_alan(oge, "keywords")) if metni_al(k)]
    return []


def anahtar_kelimeler(kayit: Dict[str, Any], de_dili: str) -> List[str]:
    """Seçilen dile göre anahtar kelimeleri döndürür (sırayı koruyarak tekilleştirir).

    ``de_dili`` "TUR"/"ENG" ise yalnızca o dil. "ikisi" ise **tüm dillerdeki**
    anahtar kelimeler birleştirilir (önce Türkçe, sonra İngilizce, sonra varsa
    diğer diller); böylece üç+ dilli kayıtlarda hiçbir anahtar kelime kaybolmaz.
    """
    if de_dili == "ikisi":
        ogeler = listeye_cevir(kayit.get("abstracts"))

        def _kelimeler(oge: Any) -> List[str]:
            return [metni_al(k) for k in listeye_cevir(ic_alan(oge, "keywords")) if metni_al(k)]

        ham: List[str] = []
        # Önce TUR, sonra ENG, sonra diğer/etiketsiz diller — kayıp olmasın.
        for hedef in ("TUR", "ENG"):
            for oge in ogeler:
                if metni_al(ic_alan(oge, "language")).upper() == hedef:
                    ham.extend(_kelimeler(oge))
        for oge in ogeler:
            if metni_al(ic_alan(oge, "language")).upper() not in ("TUR", "ENG"):
                ham.extend(_kelimeler(oge))
    else:
        ham = _dildeki_anahtarlar(kayit, de_dili)
    # Sırayı koruyarak (büyük/küçük harf duyarsız) tekilleştir.
    gorulen = set()
    sonuc: List[str] = []
    for kelime in ham:
        anahtar = kelime.casefold()
        if kelime and anahtar not in gorulen:
            gorulen.add(anahtar)
            sonuc.append(kelime)
    return sonuc


# --- Yazar adı biçimleme ------------------------------------------------------


def _gorunen_ad(ad: str, ad_norm: bool) -> str:
    """Çıktılara yazılacak yazar adını üretir.

    ``ad_norm`` açıkken ad Türkçe-duyarlı başlık durumuna çevrilir ("SUDE
    harfli "ADI SOYADI" → "Adı Soyadı"); böylece aynı adın BÜYÜK-HARF ve karışık yazım
    varyantları eş-yazarlık ağında tek düğümde birleşir. Bu YALNIZ yazım
    normalizasyonudur; kimlik birleştirme (ORCID) davranışı değişmez.
    """
    ad = metni_al(ad)
    return baslik_durumu(ad) if ad_norm else ad


def _buyuk_bas(kelime: str) -> str:
    """Bir kelimenin ilk harfini büyütür (Türkçe i/ı korunur)."""
    if not kelime:
        return ""
    return kelime[:1].upper() + kelime[1:]


def _ad_bilesenleri(ad: str) -> Tuple[str, List[str]]:
    """Bir yazar adını (soyad, [ad parçaları]) bileşenlerine ayırır.

    İki biçim desteklenir:

    * "Soyad, Ad ..." (virgüllü): virgülden önceki kısım soyad, sonraki adlar.
    * "Ad ... Soyad" (boşluklu): son kelime soyad, öncekiler ad kabul edilir.

    TR Dizin adları genelde "ad soyad" sırasındadır; bu sezgisel olduğundan
    README'de belirtilir.
    """
    ad = metni_al(ad)
    if "," in ad:
        soyad_str, _, kalan = ad.partition(",")
        soyad = soyad_str.strip()
        adlar = [p for p in kalan.replace(".", " ").split() if p]
        return (soyad, adlar)
    parcalar = [p for p in ad.replace(".", " ").split() if p]
    if not parcalar:
        return ("", [])
    return (parcalar[-1], parcalar[:-1])


def yazar_parcala(ad: str) -> Tuple[str, str]:
    """Bir yazar adını (soyad, baş-harfler) ikilisine ayırır (WoS AU için)."""
    soyad, adlar = _ad_bilesenleri(ad)
    if not soyad:
        return ("", "")
    bas_harfler = "".join(p[0] for p in adlar).upper()
    return (_buyuk_bas(soyad), bas_harfler)


def _au_af(ad: str) -> Tuple[str, str]:
    """Tek bir yazar adından tutarlı AU ("Soyad, BH") ve AF ("Soyad, Adlar") üretir."""
    soyad, adlar = _ad_bilesenleri(ad)
    if not soyad:
        return ("", "")
    soyad_b = _buyuk_bas(soyad)
    harfler = "".join(p[0] for p in adlar).upper()
    au = f"{soyad_b}, {harfler}".strip().rstrip(",").strip() if harfler else soyad_b
    af = f"{soyad_b}, {' '.join(_buyuk_bas(p) for p in adlar)}" if adlar else soyad_b
    return (au, af)


def _yazar_au_af(kayit: Dict[str, Any], ad_norm: bool = True) -> Tuple[List[str], List[str]]:
    """AU (kısa) ve AF (tam) yazar listelerini üretir."""
    au: List[str] = []
    af: List[str] = []
    for yazar in listeye_cevir(kayit.get("authors")):
        ad = _gorunen_ad(ic_alan(yazar, "name"), ad_norm)
        if not ad:
            continue
        au_oge, af_oge = _au_af(ad)
        if au_oge:
            au.append(au_oge)
            af.append(af_oge)
    return au, af


def _yazar_oi(kayit: Dict[str, Any], ad_norm: bool = True) -> List[str]:
    """WoS OI (ORCID) alanı için 'Tam Ad/ORCID' öğeleri üretir.

    bibliometrix bu alanı yazar ayrıştırması (disambiguation) için kullanır;
    isim varyantlarının aynı yazara bağlanmasını sağlar. Yalnızca ORCID'i olan
    yazarlar dâhil edilir.
    """
    ogeler: List[str] = []
    for yazar in listeye_cevir(kayit.get("authors")):
        ad = _gorunen_ad(ic_alan(yazar, "name"), ad_norm)
        orcid = metni_al(ic_alan(yazar, "orcid"))
        if not ad or not orcid:
            continue
        _, af = _au_af(ad)
        if af:
            ogeler.append(f"{af}/{orcid}")
    return ogeler


def _sozcuk_gecer(parca: str, metin: str) -> bool:
    """``parca`` metinde SÖZCÜK olarak geçiyor mu? (alt-dizgi değil)."""
    if not parca:
        return False
    return bool(re.search(r"(?<!\w)" + re.escape(parca) + r"(?!\w)", metin))


def _yazar_kurum_satiri(yazar: Dict[str, Any], ad_norm: bool = True) -> str:
    """Bir yazar için WoS C1 girdisi: ``[Soyad, H] Kurum, Şehir, Ülke``."""
    ad = _gorunen_ad(ic_alan(yazar, "name"), ad_norm)
    soyad, harf = yazar_parcala(ad)
    etiket = f"[{soyad}, {harf}]".replace(", ]", "]")
    kurum = ilk_dolu(
        ic_alan(yazar, "institutionName", 0),
        ic_alan(yazar, "institution", "fullTitle", 0),
        ic_alan(yazar, "institution", "title", 0),
    )
    sehir = metni_al(ic_alan(yazar, "institution", "city", 0))
    ulke = metni_al(ic_alan(yazar, "institution", "country", 0))
    # WoS düzeni: [Yazar] Kurum, Birim, Şehir, Ülke — bibliometrix ülke çıkarımını
    # SON öğeden yapar. Kurum metni şehir/ülkeyi çoğu zaman zaten içerdiğinden,
    # yinelenen öğe eklenmez; şehir YALNIZCA arkasından ülke de eklenecekse yazılır
    # (aksi hâlde satır büyük harfli şehirle biter ve ülke istatistikleri bozulur;
    # şehir bilgisi her durumda ham JSON ve CSV'de korunur). Karşılaştırma
    # sözcük-sınırlıdır: "Van" şehri "Vanadyum" kurumunda GEÇİYOR sayılmaz.
    kurum_norm = normallestir(kurum)
    ulke_ekle = bool(ulke) and not _sozcuk_gecer(normallestir(ulke), kurum_norm)
    sehir_ekle = ulke_ekle and bool(sehir) and not _sozcuk_gecer(
        normallestir(sehir), kurum_norm)
    parcalar = [kurum]
    if sehir_ekle:
        parcalar.append(sehir)
    if ulke_ekle:
        parcalar.append(ulke)
    parcalar = [p for p in parcalar if p]
    if not parcalar:
        return ""
    return f"{etiket} " + ", ".join(parcalar)


# --- CR (atıf yapılan eser) kanonikleştirme -------------------------------------

# WoS CR alanına yazılan biçimin sürümü; üst-veriye kaydedilir.
CR_BICIMI = "kanonik-v1"

# Yıl desenleri: önce parantez içi (19xx/20xx), yoksa satır sonuna en yakın geçiş.
_CR_YIL_PARANTEZ = re.compile(r"\((19|20)\d{2}[a-zA-Z]?\)")
_CR_YIL = re.compile(r"\b(19|20)\d{2}\b")
# Satır başındaki madde imi / tırnak / numara gibi öncü karakterler.
_CR_ONCU = re.compile(r"^[^A-Za-zÇĞİÖŞÜÂÎÛçğıöşüâîû]+")
# "Soyad A" deseni (virgülsüz satır başında): sözcük + tek büyük baş harf.
_CR_SOYAD_HARF = re.compile(
    r"^([A-Za-zÇĞİÖŞÜÂÎÛçğıöşüâîû'\-]{2,})\s+([A-ZÇĞİÖŞÜ])\.?(?=[\s,.;])"
)


def _cr_yazar_bas(ad: str) -> str:
    """Bir yazar adından WoS CR baş öğesini üretir: ``SOYAD H`` (Türkçe büyütme)."""
    soyad, adlar = _ad_bilesenleri(ad)
    if not soyad:
        return ""
    harf = adlar[0][0].upper() if adlar and adlar[0] else ""
    bas = turkce_buyut(soyad)
    return f"{bas} {harf}".strip()


def kanonik_cr_haritasi(kayitlar: List[Dict[str, Any]]) -> Dict[str, str]:
    """Eşleşmiş her hedef için TEK bir kanonik CR dizgesi üretir.

    Amaç: aynı hedefe atıf yapan tüm kayıtlarda CR'ın bit-düzeyinde özdeş
    olması (VOSviewer/bibliometrix aynı eseri tek düğüm saysın). Biçim:
    ``SOYAD H, YYYY, DERGİ ADI, DOI TRDIZIN:hedef_id``.

    Bileşenler hedef KAYNAKLI verilerden gelir: hedef külliyat içindeyse kendi
    kaydının üst-verisinden; değilse referans satırlarının yapısal
    ``authors``/``year`` alanlarından (aynı hedefe ait adaylar arasından
    deterministik seçim yapılır; atıf yapan kayda göre değişmez).
    """
    korpus = {_kimlik(k): k for k in kayitlar}
    adaylar: Dict[str, set] = {}  # hedef_id -> {(yazar_adi, yil)}
    for kayit in kayitlar:
        for ref in listeye_cevir(kayit.get("references")):
            hedef = ic_alan(ref, "targetPublication")
            if not (isinstance(hedef, int) and hedef > 0):
                continue
            ad = metni_al(ic_alan(ref, "authors", 0, "name"))
            yil = metni_al(ic_alan(ref, "year"))
            adaylar.setdefault(str(hedef), set()).add((ad, yil))

    harita: Dict[str, str] = {}
    for hedef, kume in adaylar.items():
        ad = yil = dergi = ""
        kayit = korpus.get(hedef)
        if kayit is not None:
            ad = metni_al(ic_alan(kayit, "authors", 0, "name"))
            y = yil_tamsayi(kayit.get("publicationYear"))
            yil = str(y) if y is not None else ""
            dergi = metni_al(ic_alan(kayit, "journal", "name"))
        if not ad or not yil:
            # Deterministik seçim: adaylar sıralanır, dolu ad öncelikli ilk aday.
            for aday_ad, aday_yil in sorted(kume, key=lambda c: (c[0] == "", c[0], c[1])):
                ad = ad or aday_ad
                yil = yil or aday_yil
                if ad and yil:
                    break
        parcalar = [
            _cr_yazar_bas(ad),
            metni_al(yil),
            turkce_buyut(tek_satir(dergi)),
            f"DOI TRDIZIN:{hedef}",
        ]
        harita[hedef] = ", ".join(p for p in parcalar if p)
    return harita


def _yil_gecisini_sil(metin: str, yil: str) -> str:
    """Metinden seçilen yılın tek geçişini kaldırır (parantezli biçim öncelikli).

    Kanonik başa ``YYYY`` zaten yazıldığından, kalan metinde aynı yılın bir kez
    daha görünmesi CR anahtarını gereksiz uzatır; seçilen geçiş silinir.
    """
    esle = _CR_YIL_PARANTEZ.search(metin)
    if esle and yil in esle.group(0):
        return metin[:esle.start()] + " " + metin[esle.end():]
    son = None
    for esle in _CR_YIL.finditer(metin):
        if esle.group(0) == yil:
            son = esle  # sona en yakın geçiş (yıl seçimiyle aynı kural)
    if son is not None:
        return metin[:son.start()] + " " + metin[son.end():]
    return metin


def cr_normallestir(satir: str) -> str:
    """Eşleşmeyen bir ham referansı en-iyi-çaba ile kanonik başa yaklaştırır.

    (a) İlk yazar soyadı: öndeki ilk virgüle kadar olan tek sözcükten ya da
    "Soyad A" deseninden çıkarılır (öncü madde imi/tırnak temizlenir);
    (b) yıl: parantez içi 19xx/20xx öncelikli, yoksa satır sonuna en yakın;
    (c) satır ``SOYAD H, YYYY, kalan-metin`` biçiminde yeniden kurulur.
    Soyad ya da yıl çıkarılamazsa satır OLDUĞU GİBİ döndürülür.
    """
    ham = tek_satir(satir)
    if not ham:
        return ham
    temiz = _CR_ONCU.sub("", ham)

    # Yıl
    esle = _CR_YIL_PARANTEZ.search(temiz)
    if esle:
        yil = esle.group(0).strip("()")[:4]
    else:
        tumu = list(_CR_YIL.finditer(temiz))
        yil = tumu[-1].group(0) if tumu else ""
    if not yil:
        return ham

    # Soyad + baş harf
    soyad = harf = ""
    kalan = temiz
    virgul = temiz.find(",")
    esle = _CR_SOYAD_HARF.match(temiz)
    if esle and (virgul < 0 or esle.end() <= virgul + 2):
        soyad, harf = esle.group(1), esle.group(2)
        kalan = temiz[esle.end():]
    elif 0 < virgul <= 60:
        seg = temiz[:virgul].strip()
        parcalar = seg.split()
        if len(parcalar) == 1 and len(seg) >= 2 and all(
            ch.isalpha() or ch in "'-" for ch in seg
        ):
            soyad = seg
            kalan = temiz[virgul + 1:]
            ilk = kalan.strip().split(" ", 1)[0].strip(".,;")
            if ilk and ilk[0].isalpha():
                harf = ilk[0].upper()
                kalan = kalan.strip()[len(ilk):]
    if not soyad:
        return ham

    kalan = _yil_gecisini_sil(kalan, yil)  # yıl başa yazılır; yinelenmesin
    kalan = tek_satir(kalan).strip(" ,;.")
    # Başlık KORUNUR: kalan metin kırpılmaz; yalnızca aşırı uzun (kaçak) satırlar
    # için teknik bir üst sınır uygulanır.
    if len(kalan) > 300:
        kalan = kalan[:300].rstrip()
    parcalar = [f"{turkce_buyut(soyad)} {turkce_buyut(harf)}".strip(), yil, kalan]
    return ", ".join(p for p in parcalar if p)


def _kayit_cr_listesi(
    kayit: Dict[str, Any], cr_harita: Dict[str, str]
) -> List[Tuple[str, str]]:
    """Bir kaydın CR satırlarını (metin, kategori) olarak üretir.

    Kategoriler: ``kanonik`` (eşleşmiş hedef, haritadan), ``normalize``
    (eşleşmeyen, soyad+yıl çıkarımı başarılı), ``dokunulmamis`` (çıkarım
    başarısız, ham hâliyle). Varyantlara hiçbir yeniden yazım uygulanmaz; her
    referansın kendi (kanonik ya da normalize) biçimi korunur. Kayıt içinde
    yinelenen CR'lar sıra korunarak tekilleştirilir.
    """
    sonuc: List[Tuple[str, str]] = []
    gorulen = set()
    for ref in listeye_cevir(kayit.get("references")):
        hedef = ic_alan(ref, "targetPublication")
        baglam = tek_satir(ic_alan(ref, "context"))
        if isinstance(hedef, int) and hedef > 0 and str(hedef) in cr_harita:
            cr, kategori = cr_harita[str(hedef)], "kanonik"
        elif baglam:
            cr = cr_normallestir(baglam)
            kategori = "dokunulmamis" if cr == baglam else "normalize"
        else:
            continue  # boş/dejenere referans (muhasebede 'atlanan_bos')
        if cr not in gorulen:
            gorulen.add(cr)
            sonuc.append((cr, kategori))
    return sonuc


def cr_istatistikleri(kayitlar: List[Dict[str, Any]],
                      cr_harita: "Dict[str, str] | None" = None) -> Dict[str, int]:
    """WoS CR alanına yazılan satırların ayrıştırma istatistiklerini üretir."""
    harita = kanonik_cr_haritasi(kayitlar) if cr_harita is None else cr_harita
    sayim = {"toplam": 0, "kanonik": 0, "normalize": 0, "dokunulmamis": 0}
    for kayit in kayitlar:
        for _, kategori in _kayit_cr_listesi(kayit, harita):
            sayim["toplam"] += 1
            sayim[kategori] += 1
    return sayim


def cr_raporu_metni(sayim: Dict[str, int]) -> str:
    """CR ayrıştırma raporunun metnini üretir (``cr_ayristirma_raporu_*.txt``)."""
    toplam = sayim.get("toplam", 0)

    def yuzde(x: int) -> str:
        if not toplam:
            return "%0,0"
        return ("%" + f"{100.0 * x / toplam:.1f}").replace(".", ",")

    satirlar = [
        "VeriKöprü — CR (atıf yapılan eser) Ayrıştırma Raporu",
        "=" * 52,
        f"CR biçimi: {CR_BICIMI}",
        "",
        f"Toplam CR satırı          : {toplam}",
        f"- Kanonik (eşleşmiş hedef): {sayim.get('kanonik', 0)} ({yuzde(sayim.get('kanonik', 0))})",
        f"- Normalize (soyad+yıl)   : {sayim.get('normalize', 0)} ({yuzde(sayim.get('normalize', 0))})",
        f"- Dokunulmamış (ham)      : {sayim.get('dokunulmamis', 0)} ({yuzde(sayim.get('dokunulmamis', 0))})",
        "",
        "Kanonik biçim: SOYAD H, YYYY, DERGİ ADI, DOI TRDIZIN:hedef_id",
        "Aynı hedefe atıf yapan tüm kayıtlarda CR dizgesi bit-düzeyinde özdeştir;",
        "ham referans metni ham JSON'da değişmeden korunur.",
    ]
    return "\n".join(satirlar) + "\n"


# --- WoS etiketli metin -------------------------------------------------------


def _wos_temizle(deger: Any) -> str:
    """Bir alan değerini tek satıra indirger (WoS/RIS dışa aktarımı için).

    Kaynak veriden gelen gömülü satır başı (``\\r``), satır sonu (``\\n``) ve
    sekme (``\\t``) karakterlerini ve fazla boşlukları tek boşluğa çevirir;
    baştaki/sondaki boşlukları kırpar. WoS biçiminde her satır iki harfli etiket
    + boşlukla ya da üç boşluk girintiyle başlamak zorunda olduğundan, alan-içi
    bir satır sonu girintisiz bir satır yaratıp VOSviewer ayrıştırıcısını
    "file is invalid" hatasıyla durdururdu. Bu işlev her değere yazılmadan ÖNCE
    uygulanır (etiket yapısı ve üç-boşluk girintisi korunur, yalnızca değer
    temizlenir).
    """
    return tek_satir(deger)


def _tekli(tag: str, deger: Any) -> List[str]:
    """Tek değerli bir WoS alanını satıra çevirir (boşsa hiç satır üretmez)."""
    metin = _wos_temizle(deger)
    return [f"{tag} {metin}"] if metin else []


def _coklu(tag: str, degerler: Iterable[Any]) -> List[str]:
    """Çok değerli bir WoS alanını satırlara döker.

    İlk değer etiketli satırda, sonrakiler üç boşlukla girintili devam
    satırlarında yer alır (WoS düz metin sözleşmesi). Her öğe yazılmadan önce
    :func:`_wos_temizle`'den geçirilir (gömülü satır sonları temizlenir).
    """
    temiz = [s for s in (_wos_temizle(d) for d in degerler) if s]
    if not temiz:
        return []
    satirlar = [f"{tag} {temiz[0]}"]
    satirlar.extend(f"   {d}" for d in temiz[1:])
    return satirlar


def _dil_adi(kayit: Dict[str, Any], tercih_dili: str) -> str:
    """WoS LA alanı için tam dil adını döndürür."""
    kod = metni_al(kayit.get("language")).upper()
    if not kod:
        secim = _abstract_secimi(kayit, tercih_dili)
        kod = metni_al(secim.get("language")).upper()
    return DIL_ADI.get(kod, kod.capitalize() if kod else "")


def wos_kaydi(kayit: Dict[str, Any], de_dili: str, tercih_dili: str,
              ad_norm: bool = True,
              cr_harita: "Dict[str, str] | None" = None) -> str:
    """Tek bir kaydı WoS etiketli metin bloğuna çevirir (``ER`` ile biter).

    ``cr_harita`` verilirse CR satırları kanonikleştirilir (eşleşmiş hedefler
    haritadan, eşleşmeyenler en-iyi-çaba normalizasyonuyla); verilmezse ham
    referans metinleri yazılır.
    """
    au, af = _yazar_au_af(kayit, ad_norm)
    c1 = [s for s in (_yazar_kurum_satiri(y, ad_norm)
                      for y in listeye_cevir(kayit.get("authors"))) if s]
    anahtarlar = anahtar_kelimeler(kayit, de_dili)
    if cr_harita is not None:
        cr = [metin for metin, _ in _kayit_cr_listesi(kayit, cr_harita)]
    else:
        cr = [tek_satir(ic_alan(r, "context")) for r in listeye_cevir(kayit.get("references"))]
        cr = [c for c in cr if c]

    satirlar: List[str] = []
    satirlar += _tekli("PT", "J")
    satirlar += _coklu("AU", au)
    satirlar += _coklu("AF", af)
    satirlar += _tekli("TI", baslik(kayit, tercih_dili))
    satirlar += _tekli("SO", ic_alan(kayit, "journal", "name"))
    satirlar += _tekli("LA", _dil_adi(kayit, tercih_dili))
    if anahtarlar:
        satirlar += _tekli("DE", "; ".join(anahtarlar))
    satirlar += _tekli("AB", ozet(kayit, tercih_dili))
    satirlar += _coklu("C1", c1)
    satirlar += _coklu("OI", _yazar_oi(kayit, ad_norm))  # ORCID (bibliometrix yazar ayrıştırması)
    if cr:
        satirlar += _coklu("CR", cr)
    atif = kayit.get("orderCitationCount")
    if isinstance(atif, int):
        satirlar += _tekli("TC", str(atif))
    yil = yil_tamsayi(kayit.get("publicationYear"))
    if yil is not None:
        satirlar += _tekli("PY", str(yil))
    satirlar += _tekli("DI", kayit.get("doi"))
    kimlik = ilk_dolu(kayit.get("id"), kayit.get("_id"))
    if kimlik:
        satirlar += _tekli("UT", f"TRDIZIN:{kimlik}")
    satirlar.append("ER")
    return "\n".join(satirlar)


def wos_belge(kayitlar: List[Dict[str, Any]], de_dili: str, tercih_dili: str,
              ad_norm: bool = True,
              cr_harita: "Dict[str, str] | None" = None) -> str:
    """Tüm kayıtlar için tam WoS etiketli metin belgesini üretir.

    CR alanı kanonikleştirilir: eşleşmiş hedeflerin CR'ı hedef üst-verisinden
    üretilir (aynı hedefe atıflar bit-özdeş), eşleşmeyenler en-iyi-çaba
    ``SOYAD H, YYYY, ...`` biçimine normalize edilir (bkz. :data:`CR_BICIMI`).
    """
    if cr_harita is None:
        cr_harita = kanonik_cr_haritasi(kayitlar)
    bloklar = [wos_kaydi(k, de_dili, tercih_dili, ad_norm, cr_harita)
               for k in kayitlar]
    govde = "\n\n".join(bloklar)
    bas = "FN Clarivate Analytics Web of Science\nVR 1.0"
    if govde:
        return f"{bas}\n{govde}\n\nEF\n"
    return f"{bas}\n\nEF\n"


# --- RIS ----------------------------------------------------------------------


def ris_kaydi(kayit: Dict[str, Any], de_dili: str, tercih_dili: str,
              ad_norm: bool = True) -> str:
    """Tek bir kaydı RIS biçimine çevirir."""
    # RIS de satır-temellidir; her değer yazılmadan önce gömülü satır sonlarından
    # temizlenir (etiketsiz satır oluşmasın diye).
    satirlar = ["TY  - JOUR"]
    for yazar in listeye_cevir(kayit.get("authors")):
        ad = _gorunen_ad(ic_alan(yazar, "name"), ad_norm)
        if not ad:
            continue
        _, af = _au_af(ad)  # RIS için tam ad biçimi ("Soyad, Adlar")
        if _wos_temizle(af):
            satirlar.append(f"AU  - {_wos_temizle(af)}")
    bas = _wos_temizle(baslik(kayit, tercih_dili))
    if bas:
        satirlar.append(f"TI  - {bas}")
    dergi = _wos_temizle(ic_alan(kayit, "journal", "name"))
    if dergi:
        satirlar.append(f"T2  - {dergi}")
    for kelime in anahtar_kelimeler(kayit, de_dili):
        kelime = _wos_temizle(kelime)
        if kelime:
            satirlar.append(f"KW  - {kelime}")
    oz = _wos_temizle(ozet(kayit, tercih_dili))
    if oz:
        satirlar.append(f"AB  - {oz}")
    yil = yil_tamsayi(kayit.get("publicationYear"))
    if yil is not None:
        satirlar.append(f"PY  - {yil}")
    cilt = _wos_temizle(ic_alan(kayit, "issue", "volume"))
    if cilt:
        satirlar.append(f"VL  - {cilt}")
    sayi = _wos_temizle(ic_alan(kayit, "issue", "number"))
    if sayi:
        satirlar.append(f"IS  - {sayi}")
    issn = _wos_temizle(ilk_dolu(ic_alan(kayit, "journal", "issn"), ic_alan(kayit, "journal", "eissn")))
    if issn:
        satirlar.append(f"SN  - {issn}")
    doi = _wos_temizle(kayit.get("doi"))
    if doi:
        satirlar.append(f"DO  - {doi}")
    satirlar.append("ER  - ")
    return "\n".join(satirlar)


def ris_belge(kayitlar: List[Dict[str, Any]], de_dili: str, tercih_dili: str,
              ad_norm: bool = True) -> str:
    """Tüm kayıtlar için RIS belgesini üretir."""
    return "\n".join(ris_kaydi(k, de_dili, tercih_dili, ad_norm) for k in kayitlar) + "\n"


# --- Atıf kenar listesi -------------------------------------------------------


def _kimlik(kayit: Dict[str, Any]) -> str:
    return metni_al(ilk_dolu(kayit.get("id"), kayit.get("_id")))


# Atıf kenarlarının tek kaynağı: giden referansların eşleşmiş hedefi. citedReferences
# (kayda ATIF YAPAN yayınlar) buraya KARIŞTIRILMAZ; yönü ters olduğundan aynı listeye
# eklenmesi kenarları çiftler ve "geleceğe atıf" görünümü yaratır. Gelen atıflar için
# ayrı dosya üreten :func:`gelen_atiflar` kullanılır.
KENAR_KAYNAGI = "references.targetPublication"
GELEN_ATIF_KAYNAGI = "citedReferences.sourceId"


def atif_kenarlari(kayitlar: List[Dict[str, Any]],
                   haric: "frozenset | set | None" = None) -> List[Dict[str, Any]]:
    """``references[].targetPublication > 0`` bağlantılarından kaynak→hedef kenarları üretir.

    Yalnızca GİDEN referanslar taranır (yön: atıf yapan → atıf alan). Öz-döngüler
    (kaynak == hedef) atılır; aynı kenar birden çok kez gelirse tekilleştirilir.
    ``haric`` verilirse bu kimlikler ne kaynak ne hedef olarak görünür.
    """
    haric = haric or frozenset()
    gorulen = set()
    kenarlar: List[Dict[str, Any]] = []
    for kayit in kayitlar:
        kaynak = _kimlik(kayit)
        if not kaynak or kaynak in haric:
            continue
        for ref in listeye_cevir(kayit.get("references")):
            hedef = ic_alan(ref, "targetPublication")
            if isinstance(hedef, int) and hedef > 0:
                hedef_id = str(hedef)
                if hedef_id == kaynak or hedef_id in haric:
                    continue  # öz-döngü ya da dışlanan hedef
                anahtar = (kaynak, hedef_id)
                if anahtar not in gorulen:
                    gorulen.add(anahtar)
                    kenarlar.append({"kaynak_id": kaynak, "hedef_id": hedef_id})
    return kenarlar


def gelen_atiflar(kayitlar: List[Dict[str, Any]],
                  haric: "frozenset | set | None" = None) -> List[Dict[str, Any]]:
    """``citedReferences``'tan GELEN atıf çiftlerini üretir (ayrı dosya için).

    Her satır ``atif_yapan_id → atif_alan_id`` biçimindedir ve ``atif_alan_id``
    her zaman külliyat kaydıdır. Atıf yapanın kimliği ``sourceId`` alanından
    okunur (``id`` alanı referans satırının kimliğidir, yayın kimliği DEĞİLDİR).
    Öz-döngüler atılır, çiftler tekilleştirilir. ``haric`` verilirse bu
    kimlikler ne atıf yapan ne atıf alan olarak görünür.
    """
    haric = haric or frozenset()
    gorulen = set()
    ciftler: List[Dict[str, Any]] = []
    for kayit in kayitlar:
        alan = _kimlik(kayit)
        if not alan or alan in haric:
            continue
        for ref in listeye_cevir(kayit.get("citedReferences")):
            yapan = metni_al(ic_alan(ref, "sourceId"))
            if not yapan or yapan == "0" or yapan == alan or yapan in haric:
                continue
            anahtar = (yapan, alan)
            if anahtar not in gorulen:
                gorulen.add(anahtar)
                ciftler.append({"atif_yapan_id": yapan, "atif_alan_id": alan})
    return ciftler


def eslesmeyen_referanslar(kayitlar: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """``targetPublication == 0`` olan referansların ham ``context`` metnini toplar."""
    satirlar: List[Dict[str, Any]] = []
    for kayit in kayitlar:
        kaynak = _kimlik(kayit)
        if not kaynak:
            continue  # kimliksiz kayıt (kardeş işlevlerle aynı koruma)
        for ref in listeye_cevir(kayit.get("references")):
            hedef = ic_alan(ref, "targetPublication")
            if not (isinstance(hedef, int) and hedef > 0):
                baglam = tek_satir(ic_alan(ref, "context"))
                if baglam:
                    satirlar.append(
                        {
                            "kaynak_id": kaynak,
                            "sira": ic_alan(ref, "order", varsayilan=""),
                            "yil": metni_al(ic_alan(ref, "year")),
                            "dergi_kodu": metni_al(ic_alan(ref, "journalCode")),
                            "ham_referans": baglam,
                        }
                    )
    return satirlar


def referans_muhasebesi(kayitlar: List[Dict[str, Any]]) -> Dict[str, int]:
    """Referans sayımlarının kapanan muhasebesi.

    ``toplam = eslesen + eslesmeyen + atlanan_bos`` daima sağlanır; böylece
    eşleşmeyen-dosya satır sayısı ile toplam arasındaki fark (boş/dejenere
    referansların sessizce atlanması) açıkça raporlanır.

    Not: kimliksiz (id'siz) bir kaydın referansları burada sayılır ama tanı
    amaçlı eşleşmeyen-dosyada satırı olmaz (kaynak kimliği yazılamaz); TR Dizin
    kayıtları pratikte daima kimlik taşıdığından bu ayrım kuramsaldır.
    """
    toplam = eslesen = atlanan_bos = 0
    for kayit in kayitlar:
        for ref in listeye_cevir(kayit.get("references")):
            toplam += 1
            hedef = ic_alan(ref, "targetPublication")
            if isinstance(hedef, int) and hedef > 0:
                eslesen += 1
            elif not tek_satir(ic_alan(ref, "context")):
                atlanan_bos += 1
    return {
        "toplam": toplam,
        "eslesen": eslesen,
        "eslesmeyen": toplam - eslesen - atlanan_bos,
        "atlanan_bos": atlanan_bos,
    }


def eslesme_orani(kayitlar: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Referansların ne kadarının TR Dizin'de eşleştiğini özetler (üst-veri için)."""
    toplam = 0
    eslesen = 0
    for kayit in kayitlar:
        for ref in listeye_cevir(kayit.get("references")):
            toplam += 1
            hedef = ic_alan(ref, "targetPublication")
            if isinstance(hedef, int) and hedef > 0:
                eslesen += 1
    oran = (eslesen / toplam) if toplam else None
    return {"toplam_referans": toplam, "eslesen_referans": eslesen, "eslesme_orani": oran}


# --- Düzleştirilmiş tablo (CSV) ----------------------------------------------

CSV_BASLIKLARI = [
    "id",
    "yil",
    "dil",
    "baslik",
    "dergi",
    "issn",
    "yazarlar",
    "kurumlar",
    "anahtar_TUR",
    "anahtar_ENG",
    "atif_sayisi",
    "doi",
    "erisim",
    "dokuman_turu",
]


def _kurumlar(kayit: Dict[str, Any]) -> str:
    """Kayıttaki benzersiz kurum adlarını ``;`` ile birleştirir."""
    gorulen = set()
    adlar: List[str] = []
    for yazar in listeye_cevir(kayit.get("authors")):
        ad = ilk_dolu(
            ic_alan(yazar, "institutionName", 0),
            ic_alan(yazar, "institution", "fullTitle", 0),
            ic_alan(yazar, "institution", "title", 0),
        )
        if ad and ad.casefold() not in gorulen:
            gorulen.add(ad.casefold())
            adlar.append(ad)
    return "; ".join(adlar)


def duz_satir(kayit: Dict[str, Any], tercih_dili: str, ad_norm: bool = True) -> Dict[str, Any]:
    """Bir kaydı düz CSV satırına (sözlük) çevirir."""
    yazarlar = [
        _gorunen_ad(ic_alan(y, "name"), ad_norm)
        for y in listeye_cevir(kayit.get("authors"))
        if metni_al(ic_alan(y, "name"))
    ]
    yil = yil_tamsayi(kayit.get("publicationYear"))
    # Dil: önce üst-düzey alan; boşsa ilk özetin dil kodu (filtreleme ile tutarlı).
    dil = metni_al(kayit.get("language"))
    if not dil:
        for oge in listeye_cevir(kayit.get("abstracts")):
            dil = metni_al(ic_alan(oge, "language"))
            if dil:
                break
    return {
        "id": _kimlik(kayit),
        "yil": yil if yil is not None else "",
        "dil": dil,
        "baslik": baslik(kayit, tercih_dili),
        "dergi": metni_al(ic_alan(kayit, "journal", "name")),
        "issn": ilk_dolu(ic_alan(kayit, "journal", "issn"), ic_alan(kayit, "journal", "eissn")),
        "yazarlar": "; ".join(yazarlar),
        "kurumlar": _kurumlar(kayit),
        "anahtar_TUR": "; ".join(_dildeki_anahtarlar(kayit, "TUR")),
        "anahtar_ENG": "; ".join(_dildeki_anahtarlar(kayit, "ENG")),
        "atif_sayisi": kayit.get("orderCitationCount")
        if isinstance(kayit.get("orderCitationCount"), int) else "",
        "doi": metni_al(kayit.get("doi")),
        "erisim": metni_al(kayit.get("accessType")),
        "dokuman_turu": ilk_dolu(
            kayit.get("docType"), kayit.get("documentType"), kayit.get("publicationType")
        ),
    }


def duz_satirlar(kayitlar: List[Dict[str, Any]], tercih_dili: str,
                 ad_norm: bool = True) -> List[Dict[str, Any]]:
    """Tüm kayıtlar için düz CSV satırlarını üretir."""
    return [duz_satir(k, tercih_dili, ad_norm) for k in kayitlar]


# --- Süzülmüş külliyat sayımları ----------------------------------------------

SAYIM_BASLIKLARI = ["kategori", "deger", "sayi"]


def _kayit_kurumlari(kayit: Dict[str, Any]) -> set:
    """Bir kayıttaki benzersiz kurum adlarını döndürür."""
    kurumlar = set()
    for yazar in listeye_cevir(kayit.get("authors")):
        ad = ilk_dolu(
            ic_alan(yazar, "institutionName", 0),
            ic_alan(yazar, "institution", "fullTitle", 0),
            ic_alan(yazar, "institution", "title", 0),
        )
        if ad:
            kurumlar.add(ad)
    return kurumlar


def sayimlar_hesapla(kayitlar: List[Dict[str, Any]],
                     ad_norm: bool = True) -> List[Dict[str, Any]]:
    """Süzülmüş kayıtlardan yazar/kurum/dergi/yıl/belge-türü sayımlarını üretir.

    Bu, asıl bibliyometrik performans sayımıdır: ham API havuzu değil, analiz
    edilecek **süzülmüş külliyat** üzerinden hesaplanır. Yazar/kurum sayımı kayıt
    başına benzersizdir (bir yazar bir kayıtta birden çok kez sayılmaz).
    """
    sayac = {k: collections.Counter() for k in ("yazar", "kurum", "dergi", "belge_turu", "yil")}
    yazar_ad: Dict[str, str] = {}  # yazar anahtarı (orcid/ad) -> görünen ad
    for kayit in kayitlar:
        # Yazar kimliği: ORCID varsa onunla (isim varyantları birleşir), yoksa
        # normalize edilmiş adla. Kayıt içinde tekilleştirilir. Görünen ad, yazım
        # normalizasyonundan geçirilir (kimlik anahtarı zaten küçük-harf
        # normalize olduğundan kimlik davranışı DEĞİŞMEZ).
        gorulen: Dict[str, str] = {}
        for y in listeye_cevir(kayit.get("authors")):
            ad = metni_al(ic_alan(y, "name"))
            if not ad:
                continue
            orcid = metni_al(ic_alan(y, "orcid"))
            anahtar = f"orcid:{orcid}" if orcid else f"ad:{normallestir(ad)}"
            gorulen.setdefault(anahtar, _gorunen_ad(ad, ad_norm))
        for anahtar, ad in gorulen.items():
            sayac["yazar"][anahtar] += 1
            yazar_ad.setdefault(anahtar, ad)
        for kurum in _kayit_kurumlari(kayit):
            sayac["kurum"][kurum] += 1
        dergi = metni_al(ic_alan(kayit, "journal", "name"))
        if dergi:
            sayac["dergi"][dergi] += 1
        belge = ilk_dolu(kayit.get("docType"), kayit.get("documentType"), kayit.get("publicationType"))
        if belge:
            sayac["belge_turu"][belge] += 1
        yil = yil_tamsayi(kayit.get("publicationYear"))
        if yil is not None:
            sayac["yil"][str(yil)] += 1

    satirlar: List[Dict[str, Any]] = []
    for kategori in ("yazar", "kurum", "dergi", "belge_turu", "yil"):
        for deger, sayi in sayac[kategori].most_common():
            # Yazar kategorisinde anahtar (orcid/ad) yerine görünen adı yaz.
            gorunen = yazar_ad.get(deger, deger) if kategori == "yazar" else deger
            satirlar.append({"kategori": kategori, "deger": gorunen, "sayi": sayi})
    return satirlar


# --- Yazar adı varyant-aday raporu (ASCII katlama) ------------------------------

VARYANT_BASLIKLARI = ["katlanmis_anahtar", "varyantlar", "ORCID_var_mi", "kayit_sayilari"]

# Türkçe karakterleri ASCII'ye katlayan eşleme (varyant gruplama için).
_ASCII_KATLA = str.maketrans("çğıöşüÇĞİÖŞÜâîû", "cgiosuCGIOSUaiu")


def _ascii_katla(ad: str) -> str:
    """Bir adı Türkçe-karakter katlaması altında karşılaştırma anahtarına indirger."""
    return " ".join(metni_al(ad).translate(_ASCII_KATLA).lower().split())


def yazar_varyantlari(kayitlar: List[Dict[str, Any]],
                      ad_norm: bool = True) -> List[Dict[str, Any]]:
    """Türkçe-katlama altında çakışan yazar adı gruplarını raporlar.

    Yalnızca Türkçe karakter (ç/ğ/ı/ö/ş/ü) farkıyla ayrılan yazım çiftleri, başlık-durumu
    normalizasyonunun ÇÖZMEDİĞİ varyantlardır; ORCID'siz olanlar eş-yazarlık
    ağında ayrı düğüm kalır. Bu rapor onları İNCELEME için listeler: OTOMATİK
    BİRLEŞTİRME YAPILMAZ, karar araştırmacıya aittir.
    """
    bilgi: Dict[str, Dict[str, Any]] = {}  # görünen ad -> {kayit, orcid}
    for kayit in kayitlar:
        gorulen = set()
        for y in listeye_cevir(kayit.get("authors")):
            ad = _gorunen_ad(ic_alan(y, "name"), ad_norm)
            if not ad or ad in gorulen:
                continue
            gorulen.add(ad)
            b = bilgi.setdefault(ad, {"kayit": 0, "orcid": False})
            b["kayit"] += 1
            if metni_al(ic_alan(y, "orcid")):
                b["orcid"] = True

    gruplar: Dict[str, List[str]] = {}
    for ad in bilgi:
        gruplar.setdefault(_ascii_katla(ad), []).append(ad)

    satirlar: List[Dict[str, Any]] = []
    for anahtar in sorted(gruplar):
        varyantlar = sorted(gruplar[anahtar])
        if len(varyantlar) < 2:
            continue
        satirlar.append({
            "katlanmis_anahtar": anahtar,
            "varyantlar": "; ".join(varyantlar),
            "ORCID_var_mi": "; ".join(
                "evet" if bilgi[v]["orcid"] else "hayir" for v in varyantlar
            ),
            "kayit_sayilari": "; ".join(str(bilgi[v]["kayit"]) for v in varyantlar),
        })
    return satirlar


def _turkce_harf_sayisi(ad: str) -> int:
    """Addaki Türkçe özel karakter sayısı (varyant hedef seçimi için)."""
    return sum(1 for ch in ad if ch in "çğıöşüÇĞİÖŞÜ")


def yazar_birlestirme_haritasi(kayitlar: List[Dict[str, Any]],
                               ad_norm: bool = True) -> Dict[str, str]:
    """ASCII-katlama varyantları için görünen-ad → hedef-ad haritası üretir.

    Hedef, Türkçe karakter içeriği en zengin (eşitlikte alfabetik ilk) varyanttır
    — eşanlamlılar iskeletiyle aynı kural. Harita yalnızca çok-üyeli gruplar için
    girdi içerir.
    """
    adlar = set()
    for kayit in kayitlar:
        for y in listeye_cevir(kayit.get("authors")):
            ad = _gorunen_ad(ic_alan(y, "name"), ad_norm)
            if ad:
                adlar.add(ad)
    gruplar: Dict[str, List[str]] = {}
    for ad in adlar:
        gruplar.setdefault(_ascii_katla(ad), []).append(ad)
    harita: Dict[str, str] = {}
    for grup in gruplar.values():
        if len(grup) < 2:
            continue
        hedef = max(grup, key=lambda v: (_turkce_harf_sayisi(v), v))
        for varyant in grup:
            if varyant != hedef:
                harita[varyant] = hedef
    return harita


def yazar_birlestir(kayitlar: List[Dict[str, Any]],
                    ad_norm: bool = True) -> Tuple[List[Dict[str, Any]], int]:
    """Yazar adı varyantlarını çıktı KOPYALARINDA birleştirir.

    Ham kayıtlar DEĞİŞTİRİLMEZ: yalnızca ``authors[].name`` alanı hedef yazıma
    çevrilmiş sığ kopyalar döndürülür (ham JSON orijinal adlarla yazılmaya devam
    eder). Döndürür: ``(kayit_kopyalari, birlesen_varyant_sayisi)``.
    """
    harita = yazar_birlestirme_haritasi(kayitlar, ad_norm)
    if not harita:
        return kayitlar, 0
    yeni_kayitlar: List[Dict[str, Any]] = []
    for kayit in kayitlar:
        yazarlar = listeye_cevir(kayit.get("authors"))
        degisti = False
        yeni_yazarlar = []
        for y in yazarlar:
            if isinstance(y, dict):
                ad = _gorunen_ad(ic_alan(y, "name"), ad_norm)
                hedef = harita.get(ad)
                if hedef:
                    y = {**y, "name": hedef}
                    degisti = True
            yeni_yazarlar.append(y)
        yeni_kayitlar.append({**kayit, "authors": yeni_yazarlar} if degisti else kayit)
    return yeni_kayitlar, len(harita)


def vosviewer_esanlamlilari(varyant_satirlari: List[Dict[str, Any]]) -> str:
    """Varyant gruplarından VOSviewer eşanlamlılar (thesaurus) dosyası iskeleti üretir.

    Biçim: sekmeyle ayrılmış ``label`` / ``replace by`` sütunları; etiketler
    VOSviewer'ın eş-yazarlık haritasında kullandığı kısa AU biçimindedir
    ("soyad, h", küçük harf). Varsayılan hedef, Türkçe karakter içeriği en
    zengin varyanttır; araştırmacı satırları gözden geçirip düzenler.
    """
    satirlar = ["label\treplace by"]
    for grup in varyant_satirlari:
        varyantlar = [v.strip() for v in grup["varyantlar"].split(";") if v.strip()]
        if len(varyantlar) < 2:
            continue
        # Hedef: en çok Türkçe karakter taşıyan (eşitse alfabetik ilk) varyant.
        hedef = max(varyantlar, key=lambda v: (_turkce_harf_sayisi(v), v))
        hedef_au = _au_af(hedef)[0].lower()
        for varyant in varyantlar:
            if varyant == hedef:
                continue
            varyant_au = _au_af(varyant)[0].lower()
            if varyant_au and hedef_au and varyant_au != hedef_au:
                satirlar.append(f"{varyant_au}\t{hedef_au}")
    return "\n".join(satirlar) + "\n"


# --- CR (atıf yapılan eser) varyant-aday raporu ---------------------------------

CR_VARYANT_BASLIKLARI = ["grup", "toplam_atif", "onerilen_hedef", "cr",
                         "atif_sayisi", "kanonik_mi"]

_CR_BAS_DESENI = re.compile(r"^([^,]+), ((19|20)\d{2}), (.*)$")


def _cr_belirtec_kumesi(kalan: str) -> frozenset:
    """CR kalan-metnini karşılaştırma için belirteç kümesine indirger.

    Türkçe-katlama + noktalama/rakam temizliği; 3 harften kısa belirteçler ve
    kanonik kuyruk ("doi trdizin") atılır. Böylece aynı eserin farklı atıf
    biçimleri (yayınevi/baskı/şehir eklentileri) büyük ölçüde aynı kümeye iner.
    """
    metin = _ascii_katla(kalan)
    belirtecler = {
        b for b in re.sub(r"[^a-z ]", " ", metin).split()
        if len(b) >= 3 and b not in ("doi", "trdizin")
    }
    return frozenset(belirtecler)


# Çok ciltli eser işareti: "cilt", "c. 6", "vol", "volume" içeren varyantlar
# farklı ciltlere işaret edebileceğinden hiçbir grupla birleştirilmez.
_CILT_DESENI = re.compile(r"\b(cilt|vol|volume)\b|\bc\.\s*[ivxl0-9]", re.IGNORECASE)


def _cr_kumeleri(kayitlar: List[Dict[str, Any]],
                 cr_harita: "Dict[str, str] | None" = None,
                 ) -> Tuple[collections.Counter, List[List[str]]]:
    """CR biçimlerini (yazar, yıl) altında TOHUM-temelli benzerlikle kümeler.

    Yalnızca RAPOR içindir; veri dosyalarına hiçbir yeniden yazım uygulanmaz.
    Kurallar (aynı yazar-yılın FARKLI eserleri ayrılsın diye kasıtlı sıkı):

    * Üyeler en eksiksizden başlanarak işlenir; her üye yalnızca TOHUMLA
      (kümenin en eksiksiz dizgesi) karşılaştırılır — üyeden üyeye zincirleme
      köprüleme yoktur (başlıksız kısa bir varyant iki farklı kitabı birbirine
      bağlayamaz).
    * Benzerlik: Jaccard >= 0.5 ya da üyenin (>=3 belirteçli) tohuma altküme
      olması.
    * Birden çok kümenin tohumuna uyan (belirsiz) üye HİÇBİR gruba konmaz.
    * "cilt"/"c. N"/"vol" işaretli varyantlar ayrı tutulur (gruba girmez).

    Döndürür: ``(sayac, kumeler)`` — sayac her benzersiz CR'ın kaç kayıtta
    geçtiği; kumeler yalnızca çok-üyeli gruplar. Deterministiktir.
    """
    harita = kanonik_cr_haritasi(kayitlar) if cr_harita is None else cr_harita
    sayac: collections.Counter = collections.Counter()
    for kayit in kayitlar:
        for cr, _ in _kayit_cr_listesi(kayit, harita):
            sayac[cr] += 1

    gruplar: Dict[Tuple[str, str], List[str]] = {}
    for cr in sayac:
        esle = _CR_BAS_DESENI.match(cr)
        if esle:
            anahtar = (_ascii_katla(esle.group(1)), esle.group(2))
            gruplar.setdefault(anahtar, []).append(cr)

    bilesenler: List[List[str]] = []
    for anahtar in sorted(gruplar):
        uyeler = gruplar[anahtar]
        if len(uyeler) < 2:
            continue
        adaylar = []
        for cr in uyeler:
            kalan = _CR_BAS_DESENI.match(cr).group(4)
            if _CILT_DESENI.search(kalan):
                continue  # cilt işaretli varyantlar ayrı tutulur
            belirtecler = _cr_belirtec_kumesi(kalan)
            if belirtecler:
                adaylar.append((cr, belirtecler))
        # En eksiksizden (belirteç sayısı, uzunluk) başla — tohumlar tam başlıklı olur.
        adaylar.sort(key=lambda cb: (-len(cb[1]), -len(cb[0]), cb[0]))
        kumeler: List[Tuple[frozenset, List[str]]] = []  # (tohum, üyeler)
        for cr, belirtecler in adaylar:
            eslesenler = []
            for indeks, (tohum, _) in enumerate(kumeler):
                jaccard = len(belirtecler & tohum) / len(belirtecler | tohum)
                altkume = len(belirtecler) >= 3 and belirtecler <= tohum
                if jaccard >= 0.5 or altkume:
                    eslesenler.append(indeks)
            if len(eslesenler) == 1:
                kumeler[eslesenler[0]][1].append(cr)
            elif not eslesenler:
                kumeler.append((belirtecler, [cr]))
            # Birden çok tohuma uyan üye BELİRSİZDİR; hiçbir gruba konmaz.
        for _, kume_uyeleri in kumeler:
            if len(kume_uyeleri) >= 2:
                bilesenler.append(kume_uyeleri)
    return sayac, bilesenler


def _cr_hedef_sec(uyeler: List[str]) -> str:
    """Küme için önerilen hedef: kanonik üye; yoksa EN EKSİKSİZ dizge.

    Eksiksizlik ölçüsü belirteç sayısı, ardından dizge uzunluğu; eşitlikte
    alfabetik ilk (deterministik).
    """
    kanonikler = [c for c in uyeler if "DOI TRDIZIN:" in c]
    havuz = kanonikler or uyeler

    def _eksiksizlik(cr: str):
        esle = _CR_BAS_DESENI.match(cr)
        belirtec = len(_cr_belirtec_kumesi(esle.group(4))) if esle else 0
        return (belirtec, len(cr), [-ord(ch) for ch in cr])

    return max(havuz, key=_eksiksizlik)


def cr_varyantlari(kayitlar: List[Dict[str, Any]],
                   cr_harita: "Dict[str, str] | None" = None) -> List[Dict[str, Any]]:
    """Aynı esere ait olması muhtemel CR (atıf) yazım varyantlarını raporlar.

    TR Dizin'de hiç bulunmayan eserler (kitap/monografi) farklı atıf stilleriyle
    farklı CR dizgeleri üretir ve haritada ayrı düğüm olur; TR Dizin'in kısmen
    eşleştirdiği eserlerde de kanonik + normalize biçimler yan yana yaşar. Bu
    rapor YALNIZCA ADAY listeler: veri dosyalarında hiçbir birleştirme yapılmaz;
    birleştirme analiz aşamasında, araştırmacının gözden geçirdiği eşanlamlılar
    dosyasıyla (VOSviewer thesaurus) yapılır. Gruplar toplam atıf ağırlığına
    göre sıralanır: haritada görünen eserler için üstten incelemek yeterlidir.
    """
    sayac, aday_gruplar = _cr_kumeleri(kayitlar, cr_harita=cr_harita)
    satirlar: List[Dict[str, Any]] = []
    grup_no = 0

    # Toplam atıf ağırlığına göre sırala (haritada görünenler üstte).
    aday_gruplar.sort(key=lambda g: (-sum(sayac[c] for c in g), g[0]))
    for uyeler in aday_gruplar:
        grup_no += 1
        hedef = _cr_hedef_sec(uyeler)
        toplam = sum(sayac[c] for c in uyeler)
        for cr in sorted(uyeler, key=lambda c: (-sayac[c], c)):
            satirlar.append({
                "grup": grup_no,
                "toplam_atif": toplam,
                "onerilen_hedef": hedef,
                "cr": cr,
                "atif_sayisi": sayac[cr],
                "kanonik_mi": "evet" if "DOI TRDIZIN:" in cr else "hayir",
            })
    return satirlar


def vosviewer_kaynak_esanlamlilari(varyant_satirlari: List[Dict[str, Any]]) -> str:
    """CR varyant gruplarından VOSviewer eşanlamlılar dosyası iskeleti üretir.

    Biçim: sekmeyle ayrılmış ``label`` / ``replace by``; etiketler CR satırının
    küçük-harf hâlidir (VOSviewer atıf öğelerini küçük harfle gösterir).
    Kullanmadan önce gruplar gözden geçirilmelidir; VOSviewer'daki görünen
    etiketle birebir eşleşmeyen satırlar etkisiz kalır (zarar vermez).
    """
    satirlar = ["label\treplace by"]
    for satir in varyant_satirlari:
        if satir["cr"] != satir["onerilen_hedef"]:
            satirlar.append(f"{satir['cr'].lower()}\t{satir['onerilen_hedef'].lower()}")
    return "\n".join(satirlar) + "\n"


# --- Eleme (tarama) listesi -----------------------------------------------------

# Sütun düzeni: 'id' ve hemen ardından 'karar' (ikisi de Excel'de dondurulur —
# başlık/anahtar kelimeye kaydırırken görünür kalır); 'notlar' en sonda.
ELEME_BASLIKLARI = ["id", "karar", "yil", "yayin_turu", "baslik", "dergi",
                    "eslesme_turu", "eslesen_sozcukler", "eslesme_alanlari",
                    "anahtar_kelimeler", "mukerrer_grup", "mukerrer_onerisi",
                    "atif_sayisi", "doi", "notlar"]

# 'karar' sütunu Excel'de açılır liste (veri doğrulama) olur: ELE = analiz
# dışı bırak, TUT = koru. Boş bırakılabilir. Filtreleyip ELE'lerin id'leri
# haric_idler.txt'ye aktarılır.
KARAR_SECENEKLERI = ["ELE", "TUT"]

# Eleme dosyası Excel'de açıldığında rahat okunsun diye sütun genişlikleri.
ELEME_GENISLIKLERI = {
    "id": 10, "karar": 8, "yil": 7, "yayin_turu": 20, "baslik": 64, "dergi": 32,
    "eslesme_turu": 13, "eslesen_sozcukler": 26, "eslesme_alanlari": 20,
    "anahtar_kelimeler": 42, "mukerrer_grup": 13, "mukerrer_onerisi": 15,
    "atif_sayisi": 10, "doi": 24, "notlar": 30,
}

# publicationType (İngilizce API kodu) → Türkçe görünen ad. Eleme listesi bu
# Türkçe adı gösterir; sıralama ise İngilizce kod üzerinden yapılır (kararlılık).
YAYIN_TURU_TR = {
    "RESEARCH": "Araştırma Makalesi",
    "COMPILATION": "Derleme",
    "OTHER": "Diğer",
    "FACT_PRESENTATION": "Olgu Sunumu",
    "CASE_REPORT": "Olgu Raporu",
    "TRANSLATION": "Çeviri",
    "BOOK_PRESENTATION": "Kitap Tanıtımı",
    "BOOK_REVIEW": "Kitap Değerlendirmesi",
    "LETTER_TO_EDITOR": "Editöre Mektup",
    "LETTER": "Mektup",
    "EDITORIAL": "Editöryal",
    "REPORT": "Rapor",
    "SHORT_REPORT": "Kısa Rapor",
    "SHORT_COMMUNICATION": "Kısa Bildiri",
    "MEETING_SUMMARY": "Toplantı Özeti",
    "MEETING_ABSTRACT": "Bildiri Özeti",
    "ABSTRACT": "Özet",
    "CORRECTION": "Düzeltme",
    "ERRATUM": "Düzeltme",
    "RETRACTED": "Geri Çekilmiş",
    "REVIEW": "İnceleme",
    "DISCUSSION": "Tartışma",
    "INTERVIEW": "Söyleşi",
    "NOTE": "Not",
}


def yayin_turu_tr(kod: str) -> str:
    """publicationType kodunu Türkçe görünen ada çevirir (bilinmiyorsa kodu döndürür)."""
    kod = metni_al(kod).upper()
    if not kod:
        return ""
    return YAYIN_TURU_TR.get(kod, kod.replace("_", " ").capitalize())


def eleme_listesi(kayitlar: List[Dict[str, Any]], terimler: List[str],
                  kapsam: str, tercih_dili: str = "TUR") -> List[Dict[str, Any]]:
    """Yanlış-pozitif taraması için kayıt-başına eleme (inceleme) listesi üretir.

    Geniş çekimden sonra araştırmacı, kavramsal/kuramsal çerçevesine uymayan
    kayıtları ayıklarken her kaydın NEDEN külliyata girdiğini görmelidir. Bu
    liste her kayıt için eşleşmenin türünü ve yerini gösterir:

    * ``eslesme_turu``: ``tam-sozcuk`` (terim, bir alanda bağımsız sözcük olarak
      geçiyor — çekim ekleri ayrı sözcük sayılmaz) ya da ``turev`` (terim yalnız
      başka bir sözcüğün içinde geçiyor, ör. terim "kaya" → "kayaç"). TÜREV
      satırlar en olası yanlış-pozitif adayları olduğundan liste başına konur.
    * ``eslesen_sozcukler`` / ``eslesme_alanlari``: eşleşen sözcükler ve
      geçtikleri alanlar (baslik/anahtar_kelime/...).
    * ``yayin_turu``: yayın türü (Türkçe görünen ad) — tür bazlı toplu eleme için.
    * ``mukerrer_grup`` / ``mukerrer_onerisi``: kayıt bir mükerrer-aday
      grubundaysa grup numarası ve dışlama önerisi (bkz.
      :func:`mukerrer_adaylar`) — tüm eleme kararları TEK listede verilebilsin.
    * ``karar``: ``id``'den hemen sonra gelir; Excel'de açılır listeden ELE
      (analiz dışı) / TUT (koru) seçilir. Filtreleyip ELE'lerin ``id`` değerleri
      satır başına bir kimlik olacak biçimde ``haric_idler.txt``'ye aktarılır ve
      ikinci aşamada ``donustur --haric-id`` ile verilir.
    * ``notlar``: en son sütun; serbest not için boştur.

    Sıralama: önce yayın türü (araştırma/derleme EN SONDA — elenmesi muhtemel
    türler üstte, blok hâlinde işaretlenebilir), tür içinde başlığa göre Türkçe
    alfabetik (aynı/benzer başlıklı mükerrer adaylar alt alta düşer).
    """
    from . import filtreleme as _f  # döngüsel içe aktarmayı önlemek için yerel

    # Mükerrer grupları önceden hesapla: kayıt kimliği → (grup no, öneri). Böylece
    # aynı toplu listede yanlış-pozitif VE mükerrer adayları birlikte görünür.
    mukerrer_grup: Dict[str, int] = {}
    mukerrer_oneri: Dict[str, str] = {}
    for satir in mukerrer_adaylar(kayitlar):
        mukerrer_grup[str(satir["id"])] = satir["grup"]
        mukerrer_oneri[str(satir["id"])] = satir["haric_onerisi"]

    temiz_terimler = [normallestir(t) for t in terimler if metni_al(t)]
    satirlar: List[Dict[str, Any]] = []
    for kayit in kayitlar:
        alanlar = _f.alan_metinleri(kayit, kapsam)
        sozcukler: List[str] = []
        eslesen_alanlar: List[str] = []
        tam = False
        for alan, metin in alanlar.items():
            kelimeler = metin.split()
            alan_eslesti = False
            for terim in temiz_terimler:
                if " " in terim:
                    # Çok kelimeli terim (tamlama): alan metninin bütününde aranır;
                    # sözcük sınırlarında geçiyorsa tam eşleşme sayılır.
                    if terim in metin:
                        alan_eslesti = True
                        if _sozcuk_gecer(terim, metin):
                            tam = True
                        if terim not in sozcukler:
                            sozcukler.append(terim)
                    continue
                for kelime in kelimeler:
                    if terim in kelime:
                        alan_eslesti = True
                        if kelime == terim:
                            tam = True
                        if kelime not in sozcukler:
                            sozcukler.append(kelime)
            if alan_eslesti:
                eslesen_alanlar.append(alan)
        anahtarlar = anahtar_kelimeler(kayit, "ikisi")
        kimlik = _kimlik(kayit)
        ham_tur = metni_al(kayit.get("publicationType")).upper()
        satirlar.append({
            "id": kimlik,
            "karar": "",
            "yil": yil_tamsayi(kayit.get("publicationYear")) or "",
            "yayin_turu": yayin_turu_tr(ham_tur),
            "baslik": baslik(kayit, tercih_dili),
            "dergi": tek_satir(ic_alan(kayit, "journal", "name")),
            "eslesme_turu": "tam-sozcuk" if tam else "turev",
            "eslesen_sozcukler": "; ".join(sozcukler),
            "eslesme_alanlari": "; ".join(eslesen_alanlar),
            "anahtar_kelimeler": "; ".join(anahtarlar[:12]),
            "mukerrer_grup": mukerrer_grup.get(kimlik, ""),
            "mukerrer_onerisi": mukerrer_oneri.get(kimlik, ""),
            "atif_sayisi": kayit.get("orderCitationCount")
            if isinstance(kayit.get("orderCitationCount"), int) else "",
            "doi": metni_al(kayit.get("doi")),
            "notlar": "",
            "_ham_tur": ham_tur,  # yalnız sıralama için; ELEME_BASLIKLARI'nda yok, yazılmaz
        })
    # Sıralama: elenmesi muhtemel yayın türleri (araştırma/derleme en sonda) blok
    # hâlinde üstte; her tür içinde BAŞLIĞA GÖRE (Türkçe alfabe) — böylece benzer
    # başlıklı mükerrer adaylar art arda gelir ve toplu incelenebilir. Sıralama
    # İngilizce kod (_ham_tur) üzerinden yapılır; görünen değer Türkçe olsa da
    # kararlı kalır.
    tur_oncelik = {"RESEARCH": 2, "COMPILATION": 1}  # yüksek öncelik = daha aşağıda

    def _sirala(s: Dict[str, Any]):
        return (tur_oncelik.get(s["_ham_tur"], 0), s["_ham_tur"],
                turkce_sira_anahtari(s["baslik"]), str(s["id"]))

    satirlar.sort(key=_sirala)
    return satirlar


# --- Mükerrer aday raporu -------------------------------------------------------

MUKERRER_BASLIKLARI = ["grup", "id", "yil", "baslik", "dergi", "doi", "haric_onerisi"]

# Noktalama ve simgeleri boşluğa çeviren desen (başlık normalizasyonu için).
_NOKTALAMA = re.compile(r"[^\w\s]", re.UNICODE)


def _normalize_baslik(kayit: Dict[str, Any]) -> str:
    """Mükerrer karşılaştırması için başlığı normalize eder.

    İlk dolu başlık alınır; noktalama atılır, Türkçe küçük harfe çevrilir ve
    fazla boşluklar sadeleştirilir. Böylece yalnızca noktalama/büyük-küçük harf
    farkı taşıyan ikizler aynı anahtara düşer.
    """
    ilk = ""
    for oge in listeye_cevir(kayit.get("abstracts")):
        ilk = metni_al(ic_alan(oge, "title"))
        if ilk:
            break
    return normallestir(_NOKTALAMA.sub(" ", ilk))


def mukerrer_adaylar(kayitlar: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Aynı normalize başlık + yıl kombinasyonundaki kayıt gruplarını raporlar.

    Kimlik-temelli tekilleştirme, TR Dizin'in çifte dizinlediği (farklı id'li)
    ikizleri yakalayamaz; bu rapor onları İNCELEME için listeler. YALNIZ
    RAPORDUR: hiçbir kayıt otomatik silinmez, karar araştırmacınındır.
    """
    gruplar: Dict[Tuple[str, Any], List[Dict[str, Any]]] = {}
    for kayit in kayitlar:
        anahtar_baslik = _normalize_baslik(kayit)
        if not anahtar_baslik:
            continue
        yil = yil_tamsayi(kayit.get("publicationYear"))
        gruplar.setdefault((anahtar_baslik, yil), []).append(kayit)

    satirlar: List[Dict[str, Any]] = []
    grup_no = 0
    # Kararlı sıra: (yıl, normalize başlık) — çalıştırmalar arası aynı çıktı.
    for (anahtar_baslik, yil), grup in sorted(
        gruplar.items(), key=lambda kv: (str(kv[0][1]), kv[0][0])
    ):
        if len(grup) < 2:
            continue
        grup_no += 1
        # Danışma amaçlı öneri: grup içinde EN EKSİKSİZ kayıt (DOI'si olan, sonra
        # referansı çok olan, eşitlikte küçük id) tutulur; diğerleri "evet" ile
        # dışlama ADAYI olarak işaretlenir. Karar araştırmacınındır; bu sütun
        # yalnızca id'lerin dışlama listesine aktarılmasını kolaylaştırır.
        def _eksiksizlik(k: Dict[str, Any]):
            return (bool(metni_al(k.get("doi"))),
                    len(listeye_cevir(k.get("references"))),
                    -int(_kimlik(k)) if _kimlik(k).isdigit() else 0)

        tutulan = max(grup, key=_eksiksizlik)
        for kayit in sorted(grup, key=_kimlik):
            ilk_baslik = ""
            for oge in listeye_cevir(kayit.get("abstracts")):
                ilk_baslik = metni_al(ic_alan(oge, "title"))
                if ilk_baslik:
                    break
            satirlar.append({
                "grup": grup_no,
                "id": _kimlik(kayit),
                "yil": yil if yil is not None else "",
                "baslik": tek_satir(ilk_baslik),
                "dergi": tek_satir(ic_alan(kayit, "journal", "name")),
                "doi": metni_al(kayit.get("doi")),
                "haric_onerisi": "" if kayit is tutulan else "evet",
            })
    return satirlar


# --- Veri kalitesi raporu -------------------------------------------------------


def _yuzde(pay: int, payda: int) -> str:
    """Türkçe biçimli yüzde metni üretir (ör. '%42,8')."""
    if not payda:
        return "%0,0"
    return ("%" + f"{100.0 * pay / payda:.1f}").replace(".", ",")


def veri_kalite_raporu(kayitlar: List[Dict[str, Any]]) -> str:
    """Külliyatın alan doluluk oranlarını ve dağılımlarını özetleyen metin üretir.

    Yöntem bölümü ve doğrulama için elle hesaplanan doluluk yüzdelerini araç
    kendisi raporlar: özet/anahtar kelime/DOI/ORCID/kurum/referans dolulukları,
    anahtar kelime kapsamasının yıl dilimlerine dökümü, dil/yayın türü/erişim
    dağılımları ve referans istatistikleri.
    """
    n = len(kayitlar)
    ozetli = anahtarli = anahtar_tur = anahtar_eng = doi = kurum = refli = orcid_kayit = 0
    yazar_toplam = yazar_orcidli = 0
    ref_sayilari: List[int] = []
    dil_dagilim: collections.Counter = collections.Counter()
    tur_dagilim: collections.Counter = collections.Counter()
    erisim_dagilim: collections.Counter = collections.Counter()
    yil_toplam: collections.Counter = collections.Counter()
    yil_anahtarli: collections.Counter = collections.Counter()

    for kayit in kayitlar:
        abstracts = listeye_cevir(kayit.get("abstracts"))
        if any(metni_al(ic_alan(o, "abstract")) for o in abstracts):
            ozetli += 1
        tur_var = bool(_dildeki_anahtarlar(kayit, "TUR"))
        eng_var = bool(_dildeki_anahtarlar(kayit, "ENG"))
        herhangi_anahtar = any(
            listeye_cevir(ic_alan(o, "keywords")) for o in abstracts
        )
        if tur_var:
            anahtar_tur += 1
        if eng_var:
            anahtar_eng += 1
        if herhangi_anahtar:
            anahtarli += 1
        if metni_al(kayit.get("doi")):
            doi += 1
        if _kayit_kurumlari(kayit):
            kurum += 1
        kayit_orcidli = False
        for y in listeye_cevir(kayit.get("authors")):
            if not metni_al(ic_alan(y, "name")):
                continue
            yazar_toplam += 1
            if metni_al(ic_alan(y, "orcid")):
                yazar_orcidli += 1
                kayit_orcidli = True
        if kayit_orcidli:
            orcid_kayit += 1
        refler = listeye_cevir(kayit.get("references"))
        ref_sayilari.append(len(refler))
        if refler:
            refli += 1

        # Dağılımlar
        dil = metni_al(kayit.get("language")).upper()
        if not dil:
            for o in abstracts:
                dil = metni_al(ic_alan(o, "language")).upper()
                if dil:
                    break
        dil_dagilim[dil or "(boş)"] += 1
        tur_dagilim[metni_al(kayit.get("publicationType")).upper() or "(boş)"] += 1
        erisim_dagilim[metni_al(kayit.get("accessType")).upper() or "(boş)"] += 1
        yil = yil_tamsayi(kayit.get("publicationYear"))
        if yil is not None:
            yil_toplam[yil] += 1
            if herhangi_anahtar:
                yil_anahtarli[yil] += 1

    sifir_ref = sum(1 for s in ref_sayilari if s == 0)
    ref_ort = (sum(ref_sayilari) / n) if n else 0.0
    ref_medyan = statistics.median(ref_sayilari) if ref_sayilari else 0

    satirlar: List[str] = []
    satirlar.append("VeriKöprü — Veri Kalitesi Raporu")
    satirlar.append("=" * 40)
    satirlar.append(f"Kayıt sayısı: {n}")
    satirlar.append("")
    satirlar.append("ALAN DOLULUK ORANLARI")
    satirlar.append(f"- Özet               : {_yuzde(ozetli, n)} ({ozetli}/{n})")
    satirlar.append(f"- Anahtar kelime     : {_yuzde(anahtarli, n)} ({anahtarli}/{n})")
    satirlar.append(f"    - Türkçe (TUR)   : {_yuzde(anahtar_tur, n)} ({anahtar_tur}/{n})")
    satirlar.append(f"    - İngilizce (ENG): {_yuzde(anahtar_eng, n)} ({anahtar_eng}/{n})")
    satirlar.append(f"- DOI                : {_yuzde(doi, n)} ({doi}/{n})")
    satirlar.append(f"- ORCID (kayıt)      : {_yuzde(orcid_kayit, n)} ({orcid_kayit}/{n})")
    satirlar.append(f"- ORCID (yazar)      : {_yuzde(yazar_orcidli, yazar_toplam)} "
                    f"({yazar_orcidli}/{yazar_toplam})")
    satirlar.append(f"- Kurum              : {_yuzde(kurum, n)} ({kurum}/{n})")
    satirlar.append(f"- Referans           : {_yuzde(refli, n)} ({refli}/{n})")
    satirlar.append("")
    satirlar.append("REFERANS İSTATİSTİKLERİ")
    satirlar.append(f"- Kayıt başına referans: ortalama {ref_ort:.1f}".replace(".", ",")
                    + f" / medyan {ref_medyan}")
    satirlar.append(f"- Sıfır-referanslı kayıt: {sifir_ref}")
    satirlar.append("")
    satirlar.append("ANAHTAR KELİME KAPSAMASI (yıl dilimlerine göre)")
    if yil_toplam:
        en_kucuk = min(yil_toplam)
        en_buyuk = max(yil_toplam)
        dilim_bas = en_kucuk - (en_kucuk % 5)
        while dilim_bas <= en_buyuk:
            dilim_son = dilim_bas + 4
            toplam = sum(s for y, s in yil_toplam.items() if dilim_bas <= y <= dilim_son)
            varli = sum(s for y, s in yil_anahtarli.items() if dilim_bas <= y <= dilim_son)
            if toplam:
                satirlar.append(
                    f"- {dilim_bas}–{dilim_son}: {_yuzde(varli, toplam)} ({varli}/{toplam})"
                )
            dilim_bas += 5
    else:
        satirlar.append("- (yıl bilgisi yok)")
    satirlar.append("")
    for baslik_metni, dagilim in (
        ("DİL DAĞILIMI", dil_dagilim),
        ("YAYIN TÜRÜ (publicationType) DAĞILIMI", tur_dagilim),
        ("ERİŞİM DAĞILIMI", erisim_dagilim),
    ):
        satirlar.append(baslik_metni)
        for deger, sayi in dagilim.most_common():
            satirlar.append(f"- {deger}: {sayi} ({_yuzde(sayi, n)})")
        satirlar.append("")
    return "\n".join(satirlar) + "\n"
