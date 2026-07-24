"""Hizmet katmanı: çekme/dönüştürme akışlarını yürüten ortak orkestrasyon.

Hem komut satırı arayüzü (``cli``) hem de grafik arayüz (``arayuz``) bu
modüldeki işlevleri kullanır; böylece iş mantığı tek yerde toplanır. Günlükleme
kurulumu çağırana bırakılır (CLI dosya+konsola, arayüz metin kutusuna yazar).
"""

from __future__ import annotations

import json
import logging
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple

from . import cekme, donusturme, filtreleme, surec
from .api import TrDizinIstemci
from .cekme import CekmeSonucu
from .surum import SURUM
from .yapilandirma import Ayarlar, CIKTI_BILESENLERI, YapilandirmaHatasi

CHECKPOINT_ADI = ".checkpoint_cek.json"

# Her alt-komutun gerçekten üretebildiği çıktı bileşenleri.
# Not: Referanslar arama yanıtında zaten geldiğinden dönüştürme (WoS metni, atıf)
# ek istek gerektirmez; bu yüzden 'cek' de WoS/atıf çıktılarını üretir. Böylece
# çekme her zaman VOSviewer/bibliometrix'in okuduğu .txt dosyasını verir.
# 'donustur' da istemci filtrelerini uygulayıp temiz külliyatın TÜM türev
# çıktılarını üretebilir (yalnızca API havuzu gerektiren 'aggregations' hariç);
# böylece mevcut ham JSON'dan yeniden çekim yapmadan düzeltilmiş çıktı alınır.
DESTEKLENEN_CIKTILAR = {
    "cek": {"ham", "csv", "sayimlar", "aggregations", "wos", "ris", "atif",
            "mukerrer", "kalite", "varyant", "eleme", "ustveri"},
    "donustur": {"ham", "csv", "sayimlar", "wos", "ris", "atif",
                 "mukerrer", "kalite", "varyant", "ustveri"},
    "tumu": set(CIKTI_BILESENLERI),
}
# Kullanıcı çıktı kümesini belirtmediğinde alt-komuta özgü varsayılan.
VARSAYILAN_CIKTILAR = {
    "cek": ["ham", "csv", "sayimlar", "aggregations", "wos", "atif",
            "mukerrer", "kalite", "varyant", "eleme", "ustveri"],
    "donustur": ["ham", "csv", "sayimlar", "wos", "atif",
                 "mukerrer", "kalite", "varyant", "ustveri"],
    "tumu": ["ham", "csv", "sayimlar", "aggregations", "wos", "atif",
             "mukerrer", "kalite", "varyant", "ustveri"],
}


def uretilecek_sonlandir(ayarlar: Ayarlar, komut: str, gunlukcu: logging.Logger) -> None:
    """Alt-komuta göre etkin çıktı kümesini belirler ve desteklenmeyenleri uyarır.

    Kullanıcı çıktı kümesini açıkça vermediyse alt-komutun doğal varsayılanı
    kullanılır. Açıkça verdiyse, o alt-komutun üretemeyeceği bileşenler uyarı ile
    atlanır. ``--ris`` bayrağı en sonda, yalnızca destekleniyorsa eklenir.
    """
    destekli = DESTEKLENEN_CIKTILAR[komut]
    if not getattr(ayarlar, "uretilecek_acik", False):
        ayarlar.uretilecek = list(VARSAYILAN_CIKTILAR[komut])
    else:
        istenmeyen = [b for b in ayarlar.uretilecek if b not in destekli]
        if istenmeyen:
            gunlukcu.warning(
                "'%s' aşaması şu bileşen(ler)i üretmez, atlanıyor: %s "
                "(bunlar için 'tumu' ya da 'donustur' kullanın).",
                komut, ", ".join(istenmeyen),
            )
        ayarlar.uretilecek = [b for b in ayarlar.uretilecek if b in destekli]
    if getattr(ayarlar, "ris_iste", False):
        if "ris" in destekli:
            if "ris" not in ayarlar.uretilecek:
                ayarlar.uretilecek.append("ris")
        else:
            gunlukcu.warning(
                "'%s' aşaması RIS üretmez; --ris yok sayılıyor "
                "('donustur' ya da 'tumu' kullanın).", komut,
            )


_ASCII_TR = str.maketrans("çÇşŞğĞıİöÖüÜ", "cCsSgGiIoOuU")


def _slug(terimler, varsayilan: str = "arama") -> str:
    """Arama terimlerinden klasör adı için ASCII-güvenli, kısa bir etiket üretir."""
    metin = "_".join(str(t).strip() for t in terimler if str(t).strip()) or varsayilan
    metin = metin.translate(_ASCII_TR)
    parcalar = []
    for ch in metin:
        parcalar.append(ch if ch.isalnum() else "-")
    s = "-".join(p for p in "".join(parcalar).split("-") if p)
    return s[:48].strip("-") or varsayilan


def kosu_klasoru_hazirla(ayarlar: Ayarlar, etiket: Optional[str] = None) -> Path:
    """Her çalıştırma için ``<temel>/<tarih-saat>_<terim>`` alt-klasörü oluşturur.

    ``ayarlar.out_dir`` (kullanıcının verdiği temel klasör) PARENT olur; çıktılar
    bu temel altında zaman-damgalı bir alt-klasöre yazılır. Böylece her arama ayrı
    bir klasörde, tarih-saat ve arama sözcüğüyle saklanır.
    """
    taban = Path(ayarlar.out_dir)
    ayarlar._taban_out_dir = taban  # checkpoint (--devam) bunu kullanır
    damga = datetime.now().strftime("%Y%m%d-%H%M%S")
    ad = etiket if etiket else _slug(ayarlar.terimler)
    temel_ad = f"{damga}_{ad}"
    klasor = taban / temel_ad
    # Aynı saniyede iki çalıştırma çakışmasın diye (üzerine yazma olmasın) gerekirse
    # ardışık sonek (_2, _3 ...) eklenir.
    sayac = 2
    while True:
        try:
            klasor.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            klasor = taban / f"{temel_ad}_{sayac}"
            sayac += 1
    ayarlar.out_dir = klasor
    return klasor


def _kaynak_tarihi(ham_json: Path) -> str:
    """Ham JSON adından kaynak çekim tarihini (YYYYAAGG) çıkarır.

    Önce standart ``trdizin_ham_YYYYAAGG`` deseni denenir; dosya yeniden
    adlandırılmışsa addaki ilk 8 haneye geri düşülür (bulunamazsa boş).
    """
    esle = re.search(r"trdizin_ham_(\d{8})", ham_json.name)
    if not esle:
        esle = re.search(r"(\d{8})", ham_json.name)
    return esle.group(1) if esle else ""


def donustur_etiketi(ham_json: Path, haric_var: bool) -> str:
    """Dönüştürme çalıştırması için klasör etiketi üretir.

    Kaynak çekimin tarihi ham JSON adından alınır; dışlama listesi verildiyse
    klasör "temiz-<tarih>" olarak adlandırılır — yani "şu tarihli çekimin
    temizlenmiş sürümü".
    """
    kaynak = _kaynak_tarihi(ham_json)
    taban = "temiz" if haric_var else "donustur"
    return f"{taban}-{kaynak}" if kaynak else taban


def cekimi_yurut(
    ayarlar: Ayarlar, gunlukcu: logging.Logger, iptal_olayi: Optional[object] = None
) -> Tuple[CekmeSonucu, str]:
    """Çekme aşamasını çalıştırır; (sonuç, erişim_tarihi_iso) döndürür."""
    if not [t for t in ayarlar.terimler if str(t).strip()]:
        raise YapilandirmaHatasi(
            "En az bir arama terimi gerekir (örn. 'deprem')."
        )
    istemci = TrDizinIstemci(
        gunlukcu,
        istek_bekleme=ayarlar.istek_bekleme,
        azami_deneme=ayarlar.azami_deneme,
        zaman_asimi=ayarlar.zaman_asimi,
    )
    # Checkpoint, temel klasörde tutulur ki yeni alt-klasörlü çalıştırmada bile
    # --devam ile bulunabilsin.
    taban = Path(getattr(ayarlar, "_taban_out_dir", ayarlar.out_dir))
    taban.mkdir(parents=True, exist_ok=True)
    checkpoint = taban / CHECKPOINT_ADI
    erisim_tarihi = datetime.now().isoformat(timespec="seconds")
    try:
        sonuc = cekme.calistir(
            ayarlar, istemci, gunlukcu,
            checkpoint_yolu=checkpoint,
            devam=getattr(ayarlar, "_devam", False),
            iptal_olayi=iptal_olayi,
        )
    finally:
        istemci.kapat()
    # Başarıyla biten çekimde denetim noktası dosyalarını (ilerleme json + kayıt
    # jsonl) temizle.
    cekme.temizle(checkpoint)
    return sonuc, erisim_tarihi


def _yapilandirmayi_kaydet(ayarlar: Ayarlar, gunlukcu: logging.Logger) -> None:
    """Kullanılan yapılandırma dosyasını çıktı klasörüne OLDUĞU GİBİ kopyalar.

    Külliyat tanımının kayması, bayrakların elle yeniden kurulmasından doğar;
    kullanılan yapılandırmanın çıktıyla birlikte arşivlenmesi yeniden-üretimi
    tek dosyaya bağlar. Komut satırının yapılandırmayı geçersiz kıldığı alanlar
    da tek tek günlüğe yazılır.
    """
    yol = getattr(ayarlar, "_config_yolu", None)
    if yol:
        try:
            hedef = ayarlar.out_dir / Path(yol).name
            shutil.copy2(yol, hedef)
            gunlukcu.info("Yapılandırma dosyası çıktı klasörüne kopyalandı: %s", hedef)
        except OSError as hata:
            gunlukcu.warning("Yapılandırma dosyası kopyalanamadı: %s", hata)
    for satir in getattr(ayarlar, "_gecersiz_kilmalar", []):
        gunlukcu.info("Komut satırı yapılandırmayı geçersiz kıldı: %s", satir)


def cek(ayarlar: Ayarlar, gunlukcu: logging.Logger,
        iptal_olayi: Optional[object] = None) -> CekmeSonucu:
    """'cek' aşaması: çek + ham/csv/faset/(atıf)/üst-veri yaz."""
    uretilecek_sonlandir(ayarlar, "cek", gunlukcu)
    gunlukcu.info("VeriKöprü %s — 'cek' aşaması başlıyor.", SURUM)
    _yapilandirmayi_kaydet(ayarlar, gunlukcu)
    filtreleme.filtre_uyari_logla(gunlukcu, ayarlar)
    sonuc, erisim_tarihi = cekimi_yurut(ayarlar, gunlukcu, iptal_olayi)
    tarih = surec.tarih_damgasi()
    surec.cekme_ciktilari_yaz(sonuc, ayarlar, tarih, gunlukcu)
    # Referans verisi varsa atıf kenar listesi de burada üretilir (yalnızca 'atif').
    surec.donusturme_ciktilari_yaz(sonuc.kayitlar, ayarlar, tarih, gunlukcu)
    ustveri = surec.ustveri_olustur(sonuc, ayarlar, erisim_tarihi)
    surec.ustveri_yaz(ustveri, ayarlar, tarih, gunlukcu)
    surec.cikti_aciklamasi_yaz(ayarlar, tarih, gunlukcu)
    gunlukcu.info("'cek' tamamlandı. Çıktı klasörü: %s", ayarlar.out_dir)
    return sonuc


def donustur(ayarlar: Ayarlar, ham_json: Path, gunlukcu: logging.Logger) -> None:
    """'donustur' aşaması: kayıtlı ham JSON'u süzüp tüm türev çıktılara çevirir.

    İstemci filtreleri (yıl/dil/erişim/tür/yayın türü/RETRACTED) burada da
    uygulanır; böylece mevcut ham JSON'dan yeniden çekim yapmadan düzeltilmiş
    ve süzülmüş çıktılar üretilebilir. Uygulanan filtreler ve eleme sayıları
    hem günlüğe hem dönüşüm üst-verisine yazılır.
    """
    uretilecek_sonlandir(ayarlar, "donustur", gunlukcu)
    gunlukcu.info("VeriKöprü %s — 'donustur' aşaması başlıyor.", SURUM)
    _yapilandirmayi_kaydet(ayarlar, gunlukcu)
    filtreleme.filtre_uyari_logla(gunlukcu, ayarlar)
    if not ham_json.exists():
        raise YapilandirmaHatasi(f"Ham JSON dosyası bulunamadı: {ham_json}")
    try:
        with ham_json.open("r", encoding="utf-8") as kaynak:
            ham = json.load(kaynak)
    except json.JSONDecodeError as hata:
        raise YapilandirmaHatasi(f"Ham JSON ayrıştırılamadı: {hata}") from hata
    if not isinstance(ham, list):
        raise YapilandirmaHatasi(
            "Ham JSON bir kayıt listesi olmalı (cek aşamasının ürettiği biçim)."
        )
    kayitlar = [k for k in ham if isinstance(k, dict)]
    atlanan = len(ham) - len(kayitlar)
    if atlanan:
        gunlukcu.warning("%d dict-olmayan öğe yok sayıldı (geçersiz kayıt).", atlanan)
    gunlukcu.info("%d kayıt yüklendi: %s", len(kayitlar), ham_json)
    girdi_kayit = len(kayitlar)
    # İstemci filtreleri (donustur'da terim/kapsam uygulanmaz; terimler boştur).
    kayitlar, sayimlar = filtreleme.uygula(kayitlar, ayarlar, gunlukcu)
    erisim_tarihi = datetime.now().isoformat(timespec="seconds")
    tarih = surec.tarih_damgasi()
    surec.kulliyat_ciktilari_yaz(kayitlar, ayarlar, tarih, gunlukcu)
    surec.donusturme_ciktilari_yaz(kayitlar, ayarlar, tarih, gunlukcu)
    ustveri = surec.donusum_ustverisi_olustur(
        ayarlar, ham_json, girdi_kayit, sayimlar, erisim_tarihi,
        muhasebe=donusturme.referans_muhasebesi(kayitlar),
    )
    surec.donusum_ustverisi_yaz(ustveri, ayarlar, tarih, gunlukcu)
    ek_not = ""
    if getattr(ayarlar, "haric_idler", []):
        kaynak = _kaynak_tarihi(ham_json) or "kaynak"
        ek_not = (f"BU KLASÖR, {kaynak} tarihli çekimin DIŞLAMA LİSTESİ uygulanmış "
                  f"(TEMİZLENMİŞ) sürümüdür: {len(ayarlar.haric_idler)} kimlik dışlandı "
                  "(kimlikler üst-veride 'dislanan_idler' altındadır). VOSviewer/"
                  "bibliometrix analizine BU klasörün dosyaları verilir.")
    surec.cikti_aciklamasi_yaz(ayarlar, tarih, gunlukcu, ek_not=ek_not)
    gunlukcu.info("'donustur' tamamlandı. Çıktı klasörü: %s", ayarlar.out_dir)
