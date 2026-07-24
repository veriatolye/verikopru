"""Küçük yardımcı işlevler: güvenli alan erişimi ve Türkçe-duyarlı metin işleme.

API yanıtındaki tüm alanlar ``null`` ya da eksik olabilir; bu modüldeki
işlevler her durumda savunmacı davranır ve çökme yerine boş/varsayılan değer
döndürür.
"""

from typing import Any, List, Optional

# Türkçe küçük harfe çevirme için özel eşleme (I -> ı, İ -> i, vb.).
# str.lower() Türkçe'de "I" harfini yanlış çevirdiğinden bu tablo gerekir.
_BUYUK_KUCUK = str.maketrans(
    {
        "I": "ı",
        "İ": "i",
        "Ş": "ş",
        "Ğ": "ğ",
        "Ü": "ü",
        "Ö": "ö",
        "Ç": "ç",
    }
)


def metni_al(deger: Any) -> str:
    """``None``/sayı/başka türden bir değeri kırpılmış metne çevirir.

    Boş ya da ``None`` değerler için boş dizge döner.
    """
    if deger is None:
        return ""
    if isinstance(deger, str):
        return deger.strip()
    return str(deger).strip()


def listeye_cevir(deger: Any) -> List[Any]:
    """``None`` ya da liste-olmayan bir değeri güvenle listeye çevirir.

    Zaten liste ise olduğu gibi döner; ``None`` ise boş liste döner; tekil bir
    değer ise tek öğeli listeye sarar.
    """
    if deger is None:
        return []
    if isinstance(deger, list):
        return deger
    return [deger]


def ic_alan(kaynak: Any, *anahtarlar: Any, varsayilan: Any = None) -> Any:
    """İç içe sözlük/listeden güvenle değer okur.

    Anahtar bir tamsayı ise listeden indeksle okur, dizge ise sözlükten okur.
    Yol üzerindeki herhangi bir ara değer beklenenden farklı türdeyse
    ``varsayilan`` döner.
    """
    gecerli = kaynak
    for anahtar in anahtarlar:
        if isinstance(anahtar, int):
            if not isinstance(gecerli, list) or not (-len(gecerli) <= anahtar < len(gecerli)):
                return varsayilan
            gecerli = gecerli[anahtar]
        else:
            if not isinstance(gecerli, dict):
                return varsayilan
            gecerli = gecerli.get(anahtar)
        if gecerli is None:
            return varsayilan
    return gecerli


def ilk_dolu(*degerler: Any) -> str:
    """Verilen değerlerden ilk boş-olmayan metni döndürür."""
    for deger in degerler:
        metin = metni_al(deger)
        if metin:
            return metin
    return ""


def turkce_kucult(metin: str) -> str:
    """Türkçe harf kurallarına uygun küçük harfe çevirir (I→ı, İ→i)."""
    if not metin:
        return ""
    return metin.translate(_BUYUK_KUCUK).lower()


def normallestir(metin: str) -> str:
    """Karşılaştırma için metni sadeleştirir: Türkçe küçült + fazla boşluk at."""
    return " ".join(turkce_kucult(metni_al(metin)).split())


# Türkçe büyük harfe çevirme için özel eşleme (i -> İ; ı -> I zaten doğru ama
# tabloda açıkça tutulur). str.upper() "i" harfini "I" yaptığından gerekir.
_KUCUK_BUYUK = str.maketrans({"i": "İ", "ı": "I"})


def turkce_buyut(metin: str) -> str:
    """Türkçe harf kurallarına uygun BÜYÜK harfe çevirir (i→İ, ı→I)."""
    if not metin:
        return ""
    return metin.translate(_KUCUK_BUYUK).upper()


def _turkce_ilk_buyut(parca: str) -> str:
    """Bir sözcük parçasının ilk harfini Türkçe kuralla büyütür, gerisini küçültür."""
    if not parca:
        return ""
    ilk = parca[0].translate(_KUCUK_BUYUK).upper()
    return ilk + turkce_kucult(parca[1:])


def baslik_durumu(metin: str) -> str:
    """Bir adı Türkçe-duyarlı başlık durumuna çevirir (yazar adı normalizasyonu).

    Her sözcüğün ilk harfi büyük (i→İ, ı→I kuralıyla), gerisi Türkçe küçük
    (I→ı, İ→i) yazılır. Tire ("-") ve kesme (" ' ") işaretli sözcükler parça
    parça işlenir, işaretler korunur. Böylece "ADI SOYADI" ile "Adı Soyadı"
    aynı yazıma iner ve eş-yazarlık ağında tek düğüm oluşturur.
    """
    metin = metni_al(metin)
    if not metin:
        return ""

    def _isaretli(kelime: str, isaret: str, islev) -> str:
        return isaret.join(islev(p) for p in kelime.split(isaret))

    def _kelime(kelime: str) -> str:
        return _isaretli(kelime, "-", lambda k: _isaretli(k, "'", _turkce_ilk_buyut))

    return " ".join(_kelime(k) for k in metin.split())


def tek_satir(metin: str) -> str:
    """Çok satırlı bir metni tek satıra indirger (etiketli çıktı için)."""
    return " ".join(metni_al(metin).split())


# Türkçe alfabe sırası (küçük harf). Sıralama anahtarı üretmek için her harf,
# bu dizideki konumuna göre ağırlıklandırılır; böylece ç/ğ/ı/ö/ş/ü doğru yerde
# sıralanır (ör. "çam" < "dam", "ışık" < "iyi" DEĞİL — ı, i'den önce gelir).
_TR_ALFABE = "0123456789 abcçdefgğhıijklmnoöprsştuüvwxyz"
_TR_SIRA = {ch: i for i, ch in enumerate(_TR_ALFABE)}


def turkce_sira_anahtari(metin: str):
    """Bir metni Türkçe alfabe sırasına göre sıralanabilir bir anahtara çevirir.

    Metin Türkçe kurallarıyla küçültülür; her karakter Türk alfabesindeki
    konumuna eşlenir (alfabede olmayanlar sona atılır). ``sorted(..., key=...)``
    ile kullanılır.
    """
    kucuk = turkce_kucult(metni_al(metin))
    return [_TR_SIRA.get(ch, len(_TR_ALFABE)) for ch in kucuk]


def yil_tamsayi(deger: Any) -> Optional[int]:
    """Bir yıl değerini güvenle tamsayıya çevirir.

    ``int``, ``float`` (ör. ``2015.0``) ve ``"2015"`` / ``"2015.0"`` gibi metin
    biçimlerini kabul eder. Çevrilemezse ``None`` döner. ``bool`` değerler
    (``True``/``False``) yıl sayılmaz.
    """
    if isinstance(deger, bool):
        return None
    if isinstance(deger, int):
        return deger
    if isinstance(deger, float):
        return int(deger)
    metin = metni_al(deger)
    if not metin:
        return None
    if metin.isdigit():
        return int(metin)
    try:
        return int(float(metin))
    except (TypeError, ValueError):
        return None
