"""Çalışma ayarları: varsayılanlar, yapılandırma dosyası ve doğrulama.

Tüm özelleştirilebilir parametreler :class:`Ayarlar` veri sınıfında toplanır.
Ayarlar üç katmandan gelebilir (sonraki öncekini geçersiz kılar):

1. Veri sınıfındaki varsayılanlar,
2. ``--config`` ile verilen JSON yapılandırma dosyası,
3. Komut satırı seçenekleri.

Birleştirme komut satırı katmanında (``cli`` modülü) yapılır; bu modül
varsayılanları, dosya okumayı ve doğrulamayı sağlar.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Dict, List, Optional

# --- Geçerli seçenek kümeleri (doğrulama için) --------------------------------

# Tekil arama alanları (kapsam bunların kombinasyonu olabilir).
ALAN_BILESENLERI = {"baslik", "anahtar_kelime", "ozet", "yazar", "dergi"}
# Yaygın hazır kapsamlar (arayüz/yardım için); kapsam ayrıca "alan1+alan2" biçiminde
# serbest kombinasyon olabilir, ya da tüm alanlar için "herhangi".
ALAN_KAPSAMLARI = {
    "baslik", "anahtar_kelime", "baslik+anahtar_kelime", "ozet", "yazar", "dergi", "herhangi",
}


def kapsam_alanlari(alan_kapsami: str) -> set:
    """Bir kapsam dizgisini ('baslik+anahtar_kelime', 'herhangi'...) alan kümesine çevirir.

    "herhangi" tüm alanları kapsar. "+" ile ayrılan birden çok alan birleşir
    (aralarında VEYA: terim, alanlardan herhangi birinde geçerse eşleşir).
    """
    metin = (alan_kapsami or "").strip()
    if not metin or metin == "herhangi":
        return set(ALAN_BILESENLERI)
    return {p.strip() for p in metin.split("+") if p.strip()}


def kapsam_dogrula(alan_kapsami: str) -> None:
    """Kapsam dizgisinin geçerli alan(lar) içerdiğini denetler."""
    metin = (alan_kapsami or "").strip()
    if metin == "herhangi":
        return
    if not metin:
        raise YapilandirmaHatasi(
            "alan_kapsami boş olamaz; bir alan, '+' ile birleşim (ör. "
            "baslik+anahtar_kelime) ya da 'herhangi' verin."
        )
    alanlar = kapsam_alanlari(alan_kapsami)
    if not alanlar:
        raise YapilandirmaHatasi("alan_kapsami boş olamaz.")
    bilinmeyen = alanlar - ALAN_BILESENLERI
    if bilinmeyen:
        raise YapilandirmaHatasi(
            f"alan_kapsami içinde bilinmeyen alan(lar): {sorted(bilinmeyen)}; "
            f"geçerli alanlar: {sorted(ALAN_BILESENLERI)} (ya da 'herhangi'). "
            f"Birden çok alan için '+' kullanın, ör. baslik+anahtar_kelime."
        )
MANTIK_SECENEKLERI = {"VE", "VEYA"}
DE_DILLERI = {"TUR", "ENG", "ikisi"}
# Üretilebilecek çıktı bileşenleri.
# 'sayimlar' = süzülmüş külliyat sayımları (asıl); 'aggregations' = ham API havuzu
# bağlam sayımları (ikincil, ham_havuz_baglam dosyası); 'mukerrer' = mükerrer aday
# raporu (yalnız rapor, silme yapmaz); 'kalite' = veri kalitesi (doluluk) raporu.
CIKTI_BILESENLERI = {
    "ham", "csv", "sayimlar", "aggregations", "wos", "ris", "atif",
    "mukerrer", "kalite", "varyant", "eleme", "ustveri",
}

# Yapılandırma dosyasında liste beklenen alanlar (yanlışlıkla string verilirse sarılır).
LISTE_ALANLARI = {"terimler", "diller", "turler", "yayin_turleri", "haric_idler",
                  "uretilecek"}
# Mantıksal (bool) beklenen alanlar ("true"/"false" dizgileri bool'a çevrilir;
# aksi hâlde "false" dizgisi Python'da doğru sayılıp sessizce yanlış davranırdı).
BOOL_ALANLARI = {"retracted_dahil", "ad_normalizasyonu", "yazar_varyant_birlestir",
                 "referans_cek", "dry_run", "ayrintili_log"}
# Tamsayı beklenen alanlar (string "2015" -> 2015 olarak çevrilir).
TAMSAYI_ALANLARI = {"yil_min", "yil_max", "limit", "azami_deneme", "zaman_asimi", "max_pages"}


class YapilandirmaHatasi(ValueError):
    """Geçersiz ayar verildiğinde yükseltilir."""


@dataclass
class Ayarlar:
    """Bir çalıştırmanın tüm parametrelerini tutar."""

    # --- Arama ---
    terimler: List[str] = field(default_factory=list)
    mantik: str = "VEYA"  # VE / VEYA
    alan_kapsami: str = "baslik+anahtar_kelime"  # alan(lar) ya da "herhangi"; "+" ile birleşir
    sirala: str = "publicationYear-DESC"
    limit: int = 100  # sunucu üst sınırı 100'dür (canlı doğrulandı)
    fasetler: Dict[str, List[str]] = field(default_factory=dict)  # API faset filtreleri

    # --- İstemci-tarafı filtreler ---
    yil_min: Optional[int] = None
    yil_max: Optional[int] = None
    diller: List[str] = field(default_factory=list)  # ör. ["TUR", "ENG"]; boş = hepsi
    erisim: Optional[str] = None  # OPEN / CLOSED
    turler: List[str] = field(default_factory=list)  # belge türleri (docType); boş = hepsi
    # Yayın türü filtresi: TR Dizin'in publicationType alanı üzerinde çalışır
    # (RESEARCH, COMPILATION, OTHER, FACT_PRESENTATION, TRANSLATION...). docType
    # (PAPER/PROJECT) düzeyindeki 'turler'den farklıdır; külliyat tanımı için budur.
    yayin_turleri: List[str] = field(default_factory=list)  # boş = hepsi
    # Geri çekilmiş (publicationType=RETRACTED) kayıtlar VARSAYILAN olarak dışlanır;
    # bu bayrak açıkça True yapılırsa dâhil edilirler.
    retracted_dahil: bool = False
    # Dışlama listesi: bu kimlikler TÜM çıktılardan düşülür (mükerrer kararları
    # gibi kayıt-düzeyi dışlamaların dosyalar arasında tutarlı kalması için).
    haric_idler: List[str] = field(default_factory=list)

    # --- Referans / atıf ---
    referans_cek: bool = False

    # --- Dönüştürme ---
    de_dili: str = "ikisi"  # DE alanına yazılacak anahtar kelime dili
    tercih_dili: str = "TUR"  # TI/AB için tercih edilen dil
    # Yazar adlarını çıktılara yazarken Türkçe-duyarlı başlık durumuna normalize et
    # (ör. "ADI SOYADI" → "Adı Soyadı"); kimlik birleştirme davranışını DEĞİŞTİRMEZ,
    # yalnızca yazımı birleştirir (eş-yazarlık ağında düğüm bölünmesini önler).
    ad_normalizasyonu: bool = True
    # İSTEĞE BAĞLI otomatik birleştirmeler (varsayılan KAPALI; açılınca günlüğe ve
    # üst-veriye yazılır — yöntem şeffaflığı):
    # Türkçe/ASCII yazım ikizi yazar adlarını çıktı kopyalarında birleştir
    # (yalnızca Türkçe karakter farkı taşıyan yazımları); ham JSON değişmez.
    yazar_varyant_birlestir: bool = False

    # --- Ağ / sağlamlık ---
    istek_bekleme: float = 1.0  # istekler arası nazik bekleme (sn)
    azami_deneme: int = 5
    zaman_asimi: int = 30

    # --- Çalıştırma denetimi ---
    max_pages: Optional[int] = None  # sorgu başına azami sayfa
    dry_run: bool = False
    out_dir: Path = field(default_factory=lambda: Path("cikti"))
    uretilecek: List[str] = field(
        default_factory=lambda: ["ham", "csv", "sayimlar", "aggregations", "wos", "atif", "ustveri"]
    )
    ayrintili_log: bool = False

    # --- Doğrulama ---------------------------------------------------------

    def dogrula(self) -> None:
        """Ayarların tutarlılığını kontrol eder; hata varsa yükseltir."""
        if self.mantik not in MANTIK_SECENEKLERI:
            raise YapilandirmaHatasi(
                f"mantik '{self.mantik}' geçersiz; {sorted(MANTIK_SECENEKLERI)} olmalı."
            )
        kapsam_dogrula(self.alan_kapsami)
        if self.de_dili not in DE_DILLERI:
            raise YapilandirmaHatasi(
                f"de_dili '{self.de_dili}' geçersiz; {sorted(DE_DILLERI)} olmalı."
            )
        if not isinstance(self.limit, int) or self.limit < 1:
            raise YapilandirmaHatasi("limit en az 1 (tamsayı) olmalı.")
        if not isinstance(self.azami_deneme, int) or self.azami_deneme < 1:
            raise YapilandirmaHatasi("azami_deneme en az 1 (tamsayı) olmalı.")
        if self.istek_bekleme < 0:
            raise YapilandirmaHatasi("istek_bekleme negatif olamaz.")
        if not isinstance(self.zaman_asimi, (int, float)) or self.zaman_asimi <= 0:
            raise YapilandirmaHatasi("zaman_asimi pozitif olmalı.")
        if self.max_pages is not None and (not isinstance(self.max_pages, int) or self.max_pages < 1):
            raise YapilandirmaHatasi("max_pages verildiyse en az 1 (tamsayı) olmalı.")
        for ad, deger in (("yil_min", self.yil_min), ("yil_max", self.yil_max)):
            if deger is not None and not isinstance(deger, int):
                raise YapilandirmaHatasi(f"{ad} bir tamsayı (yıl) olmalı.")
        if self.yil_min is not None and self.yil_max is not None and self.yil_min > self.yil_max:
            raise YapilandirmaHatasi("yil_min, yil_max'tan büyük olamaz.")
        if self.erisim is not None and (
            not isinstance(self.erisim, str) or self.erisim.upper() not in {"OPEN", "CLOSED"}
        ):
            raise YapilandirmaHatasi("erisim yalnızca OPEN ya da CLOSED olabilir.")
        # Dil kodları 2-4 harfli olmalı (TUR, ENG, GER...). Bu denetim, çok-değerli
        # seçeneklerin (--dil TUR ENG) yanlışlıkla bir arama terimini yutmasını
        # sessiz veri hatası yerine açık hataya çevirir.
        for dil in self.diller:
            d = str(dil).strip()
            if not (2 <= len(d) <= 4 and d.isalpha()):
                raise YapilandirmaHatasi(
                    f"dil '{dil}' geçerli bir dil kodu görünmüyor (örn. TUR, ENG). "
                    "Çok-değerli bir seçenek bir arama terimini yutmuş olabilir; "
                    "arama terimlerini seçeneklerden ÖNCE yazın."
                )
        for tur in self.yayin_turleri:
            t = str(tur).strip()
            if not t or not all(ch.isalpha() or ch == "_" for ch in t):
                raise YapilandirmaHatasi(
                    f"yayin_turleri '{tur}' geçersiz (örn. RESEARCH, COMPILATION, "
                    "FACT_PRESENTATION). Boşluk/noktalama içeremez."
                )
        bilinmeyen = set(self.uretilecek) - CIKTI_BILESENLERI
        if bilinmeyen:
            raise YapilandirmaHatasi(
                f"uretilecek içinde bilinmeyen bileşen(ler): {sorted(bilinmeyen)}; "
                f"geçerli olanlar: {sorted(CIKTI_BILESENLERI)}."
            )

    def istenir(self, bilesen: str) -> bool:
        """Belirli bir çıktı bileşeninin üretilmesi isteniyor mu?"""
        return bilesen in self.uretilecek


def haric_idleri_oku(yol: Path) -> List[str]:
    """Dışlama listesi dosyasını okur: satır başına bir kayıt kimliği.

    Boş satırlar ve ``#`` ile başlayan yorumlar yok sayılır; satır içi ``#``
    sonrası da yorumdur (ör. ``12345  # mükerrer ikiz``). Baştaki BOM atılır.
    """
    if not yol.exists():
        raise YapilandirmaHatasi(f"Dışlama listesi dosyası bulunamadı: {yol}")
    idler: List[str] = []
    for satir in yol.read_text(encoding="utf-8-sig").splitlines():
        deger = satir.split("#", 1)[0].strip()
        if deger:
            idler.append(deger)
    return idler


def dosyadan_yukle(yol: Path) -> Dict[str, Any]:
    """JSON yapılandırma dosyasını okuyup ham sözlük döndürür.

    Yalnızca :class:`Ayarlar` alanlarıyla eşleşen anahtarlar kabul edilir;
    bilinmeyen anahtar varsa hata yükseltilir (yazım hatalarını yakalamak için).
    """
    if not yol.exists():
        raise YapilandirmaHatasi(f"Yapılandırma dosyası bulunamadı: {yol}")
    try:
        with yol.open("r", encoding="utf-8") as kaynak:
            veri = json.load(kaynak)
    except json.JSONDecodeError as hata:
        raise YapilandirmaHatasi(f"Yapılandırma dosyası geçerli JSON değil: {hata}") from hata
    if not isinstance(veri, dict):
        raise YapilandirmaHatasi("Yapılandırma dosyası bir JSON nesnesi (sözlük) olmalı.")

    gecerli_alanlar = {alan.name for alan in fields(Ayarlar)}
    bilinmeyen = set(veri) - gecerli_alanlar
    if bilinmeyen:
        raise YapilandirmaHatasi(
            f"Yapılandırmada bilinmeyen anahtar(lar): {sorted(bilinmeyen)}; "
            f"geçerli anahtarlar: {sorted(gecerli_alanlar)}."
        )
    return tip_normalize(veri)


def tip_normalize(veri: Dict[str, Any]) -> Dict[str, Any]:
    """Yapılandırma değerlerinin türlerini düzeltir (yaygın yazım hatalarını önler).

    * Liste beklenen bir alana tek string verilirse tek öğeli listeye sarılır.
    * Tamsayı beklenen bir alana "2015" gibi metin/float verilirse int'e çevrilir.
    * ``fasetler`` bir sözlük olmalı; değerleri listeye normalize edilir.

    Bu sayede ``"terimler": "deprem"`` gibi bir hata sessizce karakterlere
    bölünmek yerine düzeltilir, ``"yil_min": "2015"`` ise çalışma zamanında
    çökmek yerine sayıya çevrilir.
    """
    for alan in LISTE_ALANLARI:
        if alan not in veri or veri[alan] is None:
            continue
        deger = veri[alan]
        if isinstance(deger, str):
            veri[alan] = [deger]
        elif not isinstance(deger, list):
            raise YapilandirmaHatasi(
                f"'{alan}' bir liste olmalı (ör. [\"a\", \"b\"]); verilen: {type(deger).__name__}."
            )

    for alan in BOOL_ALANLARI:
        if alan not in veri or veri[alan] is None or isinstance(veri[alan], bool):
            continue
        metin = str(veri[alan]).strip().lower()
        if metin in ("true", "1", "evet"):
            veri[alan] = True
        elif metin in ("false", "0", "hayir", "hayır"):
            veri[alan] = False
        else:
            raise YapilandirmaHatasi(
                f"'{alan}' mantıksal (true/false) olmalı; '{veri[alan]}' geçersiz."
            )

    for alan in ("yil_min", "yil_max", "limit", "azami_deneme", "zaman_asimi", "max_pages"):
        if alan not in veri or veri[alan] is None or isinstance(veri[alan], bool):
            continue
        deger = veri[alan]
        if isinstance(deger, int):
            continue
        if isinstance(deger, float):
            veri[alan] = int(deger)
            continue
        metin = str(deger).strip()
        if metin.lstrip("-").isdigit():
            veri[alan] = int(metin)
        else:
            raise YapilandirmaHatasi(f"'{alan}' tamsayı olmalı; '{deger}' geçersiz.")

    if "fasetler" in veri and veri["fasetler"] is not None:
        fasetler = veri["fasetler"]
        if not isinstance(fasetler, dict):
            raise YapilandirmaHatasi("'fasetler' bir nesne (sözlük) olmalı.")
        duzenli: Dict[str, List[str]] = {}
        for anahtar, deger in fasetler.items():
            if isinstance(deger, list):
                duzenli[str(anahtar)] = [str(d) for d in deger]
            elif deger is None:
                duzenli[str(anahtar)] = []
            else:
                duzenli[str(anahtar)] = [str(deger)]
        veri["fasetler"] = duzenli

    return veri
