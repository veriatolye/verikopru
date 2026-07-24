"""İstemci-tarafı filtreleme.

API'nin ``q`` parametresi alan-kısıtlı arama (ör. yalnızca başlıkta ara)
desteklemediğinden, alan kapsamı ve mantık (VE/VEYA) burada kayıt içeriğine
göre uygulanır. Ayrıca yıl, dil, erişim ve belge türü filtreleri de burada
çalışır. Her adımda kaç kaydın elendiği sayılır ve günlüğe/üst-veriye yazılır;
böylece dahil etme/dışlama kararları şeffaf biçimde belgelenir.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Tuple

from .metin import ic_alan, listeye_cevir, metni_al, normallestir, yil_tamsayi
from .yapilandirma import Ayarlar, kapsam_alanlari


def _alan_parcalari(kayit: Dict[str, Any], alan: str) -> List[Any]:
    """Tek bir alanın (baslik/anahtar_kelime/ozet/yazar/dergi) metin parçaları.

    İki dilli alanlarda (başlık, özet, anahtar kelime) tüm dillerdeki (TUR+ENG ve
    varsa diğer) değerlere bakılır.
    """
    abstracts = listeye_cevir(kayit.get("abstracts"))
    if alan == "baslik":
        return [ic_alan(o, "title") for o in abstracts]
    if alan == "ozet":
        return [ic_alan(o, "abstract") for o in abstracts]
    if alan == "anahtar_kelime":
        parcalar: List[Any] = []
        for o in abstracts:
            parcalar.extend(listeye_cevir(ic_alan(o, "keywords")))
        return parcalar
    if alan == "yazar":
        return [ic_alan(y, "name") for y in listeye_cevir(kayit.get("authors"))]
    if alan == "dergi":
        return [ic_alan(kayit, "journal", "name")]
    return []


def _kapsam_metni(kayit: Dict[str, Any], kapsam: str) -> str:
    """Seçilen alan(lar)ın birleşik aranabilir metnini üretir (alanlar arası VEYA).

    ``kapsam`` "baslik+anahtar_kelime" gibi birden çok alan ya da "herhangi"
    olabilir; seçili tüm alanların metni birleştirilir.
    """
    alanlar = kapsam_alanlari(kapsam)
    parcalar: List[Any] = []
    for alan in alanlar:
        parcalar.extend(_alan_parcalari(kayit, alan))
    return normallestir(" ".join(metni_al(p) for p in parcalar))


def alan_metinleri(kayit: Dict[str, Any], kapsam: str) -> Dict[str, str]:
    """Kapsamdaki her alan için normalize edilmiş aranabilir metni döndürür.

    Eleme (tarama) listesi gibi raporlar, bir terimin HANGİ alanda ve HANGİ
    sözcük içinde eşleştiğini gösterebilsin diye alan-alan metin verir.
    """
    return {
        alan: normallestir(" ".join(metni_al(p) for p in _alan_parcalari(kayit, alan)))
        for alan in sorted(kapsam_alanlari(kapsam))
    }


def terim_eslesir(kayit: Dict[str, Any], terimler: List[str], mantik: str, kapsam: str) -> bool:
    """Kaydın, terimlere ve mantığa göre seçilen alan kapsamında eşleşip eşleşmediği.

    Bir kayıt, arama terimlerinden (mantığa göre herhangi biri/hepsi) seçili
    alanlardan **herhangi birinde** geçtiğinde eşleşir.
    """
    temiz_terimler = [normallestir(t) for t in terimler if metni_al(t)]
    if not temiz_terimler:
        return True
    metin = _kapsam_metni(kayit, kapsam)
    eslesmeler = [t in metin for t in temiz_terimler]
    if mantik == "VE":
        return all(eslesmeler)
    return any(eslesmeler)


def _yil(kayit: Dict[str, Any]) -> Any:
    """Kaydın yayın yılını tamsayı olarak döndürür (yoksa ``None``).

    ``publicationYear`` int/float/metin olabilir; çevrilemezse ``issue.year``
    alanına düşülür.
    """
    yil = yil_tamsayi(kayit.get("publicationYear"))
    if yil is not None:
        return yil
    return yil_tamsayi(ic_alan(kayit, "issue", "year"))


def yil_uygun(kayit: Dict[str, Any], yil_min: Any, yil_max: Any) -> bool:
    if yil_min is None and yil_max is None:
        return True
    yil = _yil(kayit)
    if yil is None:
        return False
    if yil_min is not None and yil < yil_min:
        return False
    if yil_max is not None and yil > yil_max:
        return False
    return True


def birincil_dil(kayit: Dict[str, Any]) -> str:
    """Kaydın birincil (yayın) dil kodunu döndürür (büyük harf).

    Üst-düzey ``language`` alanı esastır; boşsa ilk dolu özet diline düşülür.
    Dil filtresi kasıtlı olarak YAYIN diline bakar: Fransızca bir makalenin
    İngilizce özeti olması onu İngilizce külliyata sokmaz (aksi yorum, dil
    filtresini fiilen etkisiz kılıyordu).
    """
    ust = metni_al(kayit.get("language")).upper()
    if ust:
        return ust
    for o in listeye_cevir(kayit.get("abstracts")):
        kod = metni_al(ic_alan(o, "language")).upper()
        if kod:
            return kod
    return ""


def dil_uygun(kayit: Dict[str, Any], diller: List[str]) -> bool:
    if not diller:
        return True
    istenen = {metni_al(d).upper() for d in diller if metni_al(d)}
    return birincil_dil(kayit) in istenen


def erisim_uygun(kayit: Dict[str, Any], erisim: Any) -> bool:
    if not erisim:
        return True
    return metni_al(kayit.get("accessType")).upper() == metni_al(erisim).upper()


def _kayit_turleri(kayit: Dict[str, Any]) -> set:
    """Kaydın belge/yayın türü etiketlerini (küçük harfe normalize) toplar."""
    turler = set()
    for anahtar in ("docType", "documentType", "publicationType"):
        deger = normallestir(kayit.get(anahtar))
        if deger:
            turler.add(deger)
    return turler


def tur_uygun(kayit: Dict[str, Any], turler: List[str]) -> bool:
    if not turler:
        return True
    istenen = {normallestir(t) for t in turler if metni_al(t)}
    return bool(istenen & _kayit_turleri(kayit))


def yayin_turu(kayit: Dict[str, Any]) -> str:
    """Kaydın ``publicationType`` değerini (büyük harf) döndürür."""
    return metni_al(kayit.get("publicationType")).upper()


def yayin_turu_uygun(kayit: Dict[str, Any], yayin_turleri: List[str]) -> bool:
    """Yayın türü filtresi: yalnızca ``publicationType`` alanına bakar.

    ``docType`` (PAPER/PROJECT) düzeyindeki 'tur' filtresinden farklıdır;
    külliyat tanımındaki araştırma makalesi / derleme ayrımı bu alandadır
    (RESEARCH, COMPILATION, OTHER, FACT_PRESENTATION, TRANSLATION...).
    """
    if not yayin_turleri:
        return True
    istenen = {metni_al(t).upper() for t in yayin_turleri if metni_al(t)}
    return yayin_turu(kayit) in istenen


def retracted_mi(kayit: Dict[str, Any]) -> bool:
    """Kayıt geri çekilmiş (publicationType=RETRACTED) mi?"""
    return yayin_turu(kayit) == "RETRACTED"


# Filtre adımları (sıra önemlidir; eleme bu sırada İLK başarısız adıma yazılır —
# böylece adım sayımları sıralı uygulamayla birebir aynıdır). 'haric_id' en
# baştadır: açıkça dışlanan kayıt, diğer filtrelerden bağımsız olarak o kalemde
# sayılır. 'retracted' adımı 'yayin_turu'ndan öncedir ki varsayılan dışlama
# sayısı her zaman ayrı görünsün.
FILTRE_ADIMLARI = ("haric_id", "terim_kapsam", "yil", "dil", "erisim", "tur",
                   "retracted", "yayin_turu")


def _kayit_id(kayit: Dict[str, Any]) -> str:
    """Kaydın kimliğini metin olarak döndürür (id ya da _id; yoksa boş)."""
    kimlik = kayit.get("id")
    if kimlik is None:
        kimlik = kayit.get("_id")
    return metni_al(kimlik)


def haric_kumesi(ayarlar: Ayarlar) -> frozenset:
    """Dışlama listesini hızlı üyelik denetimi için (önbellekli) kümeye çevirir."""
    idler = tuple(str(i).strip() for i in getattr(ayarlar, "haric_idler", []) or [])
    onbellek = getattr(ayarlar, "_haric_kume", None)
    if onbellek is not None and getattr(ayarlar, "_haric_kaynak", None) == idler:
        return onbellek
    kume = frozenset(i for i in idler if i)
    ayarlar._haric_kume = kume
    ayarlar._haric_kaynak = idler
    return kume


def elenme_adimi(kayit: Dict[str, Any], ayarlar: Ayarlar):
    """Kayıt elenirse hangi adımda elendiğini, geçerse ``None`` döndürür.

    Kapsam DAİMA istemci-tarafında uygulanır (sunucu alan/boole araması
    desteklemediğinden); böylece süzülmüş külliyat iyi tanımlı ve
    yeniden-üretilebilirdir.
    """
    haric = haric_kumesi(ayarlar)
    if haric and _kayit_id(kayit) in haric:
        return "haric_id"
    if ayarlar.terimler and not terim_eslesir(
        kayit, ayarlar.terimler, ayarlar.mantik, ayarlar.alan_kapsami
    ):
        return "terim_kapsam"
    if not yil_uygun(kayit, ayarlar.yil_min, ayarlar.yil_max):
        return "yil"
    if not dil_uygun(kayit, ayarlar.diller):
        return "dil"
    if not erisim_uygun(kayit, ayarlar.erisim):
        return "erisim"
    if not tur_uygun(kayit, ayarlar.turler):
        return "tur"
    if not getattr(ayarlar, "retracted_dahil", False) and retracted_mi(kayit):
        return "retracted"
    if not yayin_turu_uygun(kayit, getattr(ayarlar, "yayin_turleri", [])):
        return "yayin_turu"
    return None


def istemci_filtresi_var(ayarlar: Ayarlar) -> bool:
    """Kullanıcının tanımladığı en az bir istemci filtresi (terim/kapsam dışı) var mı?"""
    return bool(
        ayarlar.yil_min is not None
        or ayarlar.yil_max is not None
        or ayarlar.diller
        or ayarlar.erisim
        or ayarlar.turler
        or getattr(ayarlar, "yayin_turleri", [])
        or getattr(ayarlar, "haric_idler", [])
    )


def filtre_uyari_logla(gunlukcu: logging.Logger, ayarlar: Ayarlar) -> None:
    """Hiçbir istemci filtresi tanımlı değilse tek satırlık uyarı basar."""
    if not istemci_filtresi_var(ayarlar):
        gunlukcu.warning(
            "Uyarı: istemci filtresi tanımlı değil; külliyat yalnız terim/kapsam ile sınırlandı."
        )


def bos_sayimlar(baslangic: int = 0) -> Dict[str, int]:
    """Sıfırlanmış bir filtre sayım sözlüğü üretir (artımlı toplama için)."""
    sayim = {"baslangic": baslangic}
    for adim in FILTRE_ADIMLARI:
        sayim[adim] = 0
    sayim["kalan"] = 0
    return sayim


def sayim_logla(gunlukcu: logging.Logger, ayarlar: Ayarlar, sayimlar: Dict[str, int]) -> None:
    """Yalnızca etkin filtrelerin eleme sayılarını günlüğe özet olarak yazar."""
    if getattr(ayarlar, "haric_idler", []):
        gunlukcu.info("Dışlama listesi (haric_id): %d kayıt düşüldü (%d kimlik verildi).",
                      sayimlar.get("haric_id", 0), len(ayarlar.haric_idler))
    if ayarlar.terimler:
        gunlukcu.info("Terim/kapsam filtresi (%s, %s): %d kayıt elendi.",
                      ayarlar.alan_kapsami, ayarlar.mantik, sayimlar.get("terim_kapsam", 0))
    if ayarlar.yil_min is not None or ayarlar.yil_max is not None:
        gunlukcu.info("Yıl filtresi [%s, %s]: %d kayıt elendi.",
                      ayarlar.yil_min, ayarlar.yil_max, sayimlar.get("yil", 0))
    if ayarlar.diller:
        gunlukcu.info("Dil filtresi %s: %d kayıt elendi.", ayarlar.diller, sayimlar.get("dil", 0))
    if ayarlar.erisim:
        gunlukcu.info("Erişim filtresi (%s): %d kayıt elendi.", ayarlar.erisim, sayimlar.get("erisim", 0))
    if ayarlar.turler:
        gunlukcu.info("Tür filtresi %s: %d kayıt elendi.", ayarlar.turler, sayimlar.get("tur", 0))
    if not getattr(ayarlar, "retracted_dahil", False):
        gunlukcu.info(
            "Geri çekilmiş (RETRACTED) kayıtlar: %d dışlandı (varsayılan; "
            "--retracted-dahil ile geri alınabilir).", sayimlar.get("retracted", 0),
        )
    if getattr(ayarlar, "yayin_turleri", []):
        gunlukcu.info("Yayın türü filtresi (publicationType) %s: %d kayıt elendi.",
                      ayarlar.yayin_turleri, sayimlar.get("yayin_turu", 0))
    gunlukcu.info("Filtre: %d → %d (kalan).", sayimlar.get("baslangic", 0), sayimlar.get("kalan", 0))


def uygula(
    kayitlar: List[Dict[str, Any]], ayarlar: Ayarlar, gunlukcu: logging.Logger
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Tüm istemci-tarafı filtreleri uygular ve (filtrelenmiş, sayımlar) döndürür.

    :func:`elenme_adimi` ile aynı mantığı kullanır (tek kaynak); ``sayimlar`` her
    filtre adımının kaç kaydı elediğini ve başlangıç/kalan sayısını içerir.
    """
    sayimlar = bos_sayimlar(len(kayitlar))
    gecerli: List[Dict[str, Any]] = []
    for kayit in kayitlar:
        adim = elenme_adimi(kayit, ayarlar)
        if adim is None:
            gecerli.append(kayit)
        else:
            sayimlar[adim] += 1
    sayimlar["kalan"] = len(gecerli)
    sayim_logla(gunlukcu, ayarlar, sayimlar)
    return gecerli, sayimlar
