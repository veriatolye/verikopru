"""Komut satırı arayüzü: ``cek``, ``donustur`` ve ``tumu`` alt-komutları.

Ayarlar üç katmandan birleşir (sonraki öncekini geçersiz kılar): veri sınıfı
varsayılanları → ``--config`` JSON dosyası → komut satırı seçenekleri.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import servis, yapilandirma
from .api import TrDizinHata
from .gunluk import gunlukcu_kur
from .surum import SURUM
from .yapilandirma import Ayarlar, YapilandirmaHatasi


# --- Argüman ayrıştırma yardımcıları -----------------------------------------


def _faset_ayristir(degerler: Optional[List[str]]) -> Dict[str, List[str]]:
    """``ANAHTAR=DEGER`` biçimli faset argümanlarını sözlüğe çevirir (tekrarlanabilir)."""
    fasetler: Dict[str, List[str]] = {}
    for oge in degerler or []:
        if "=" not in oge:
            raise YapilandirmaHatasi(
                f"Faset '{oge}' geçersiz; 'facet-database=SOCIAL' biçiminde olmalı."
            )
        anahtar, _, deger = oge.partition("=")
        anahtar, deger = anahtar.strip(), deger.strip()
        if not anahtar or not deger:
            raise YapilandirmaHatasi(f"Faset '{oge}' boş anahtar/değer içeremez.")
        fasetler.setdefault(anahtar, []).append(deger)
    return fasetler


# Dışlama listesi okuyucu paylaşılandır (arayüz de kullanır).
_haric_idleri_oku = yapilandirma.haric_idleri_oku


def _ayarlar_olustur(args: argparse.Namespace) -> Ayarlar:
    """Yapılandırma dosyası ve komut satırını birleştirerek :class:`Ayarlar` üretir."""
    ayarlar = Ayarlar()
    config_anahtarlari: set = set()

    # 1) Yapılandırma dosyası katmanı.
    if getattr(args, "config", None):
        ham = yapilandirma.dosyadan_yukle(Path(args.config))
        config_anahtarlari = set(ham.keys())
        for anahtar, deger in ham.items():
            setattr(ayarlar, anahtar, deger)
        # Kullanılan dosya çıktı klasörüne kopyalanır ve üst-veriye yazılır.
        ayarlar._config_yolu = str(Path(args.config))
    if isinstance(ayarlar.out_dir, str):
        ayarlar.out_dir = Path(ayarlar.out_dir)
    # Geçersiz-kılma izleme: komut satırı, dosyadaki bir değeri değiştirirse
    # günlüğe yazılmak üzere kaydedilir (tanım kayması görünür olsun).
    config_degerleri = {a: getattr(ayarlar, a) for a in config_anahtarlari
                        if hasattr(ayarlar, a)}

    # 2) Komut satırı katmanı (yalnızca açıkça verilen seçenekler geçersiz kılar).
    def belirli(ad: str) -> Any:
        return getattr(args, ad, None)

    if belirli("terimler"):
        ayarlar.terimler = list(args.terimler)
    if belirli("mantik") is not None:
        ayarlar.mantik = args.mantik
    if belirli("kapsam") is not None:
        ayarlar.alan_kapsami = args.kapsam
    if belirli("sirala") is not None:
        ayarlar.sirala = args.sirala
    if belirli("limit") is not None:
        ayarlar.limit = args.limit
    if belirli("facet"):
        ayarlar.fasetler = _faset_ayristir(args.facet)
    if belirli("yil_min") is not None:
        ayarlar.yil_min = args.yil_min
    if belirli("yil_max") is not None:
        ayarlar.yil_max = args.yil_max
    if belirli("dil"):
        ayarlar.diller = list(args.dil)
    if belirli("erisim") is not None:
        ayarlar.erisim = args.erisim
    if belirli("tur"):
        ayarlar.turler = list(args.tur)
    if belirli("yayin_turu"):
        ayarlar.yayin_turleri = list(args.yayin_turu)
    if getattr(args, "retracted_dahil", False):
        ayarlar.retracted_dahil = True
    if belirli("haric_id") is not None:
        ayarlar.haric_idler = _haric_idleri_oku(Path(args.haric_id))
    if getattr(args, "ad_normalizasyonu_kapali", False):
        ayarlar.ad_normalizasyonu = False
    if getattr(args, "yazar_varyant_birlestir", False):
        ayarlar.yazar_varyant_birlestir = True
    if getattr(args, "referans_cek", False):
        ayarlar.referans_cek = True
    if belirli("de_dili") is not None:
        ayarlar.de_dili = args.de_dili
    if belirli("tercih_dili") is not None:
        ayarlar.tercih_dili = args.tercih_dili
    if belirli("istek_bekleme") is not None:
        ayarlar.istek_bekleme = args.istek_bekleme
    if belirli("azami_deneme") is not None:
        ayarlar.azami_deneme = args.azami_deneme
    if belirli("zaman_asimi") is not None:
        ayarlar.zaman_asimi = args.zaman_asimi
    if belirli("max_pages") is not None:
        ayarlar.max_pages = args.max_pages
    if getattr(args, "dry_run", False):
        ayarlar.dry_run = True
    if getattr(args, "ayrintili", False):
        ayarlar.ayrintili_log = True
    if belirli("out_dir") is not None:
        ayarlar.out_dir = Path(args.out_dir)
    if belirli("uret") is not None:
        ayarlar.uretilecek = [p.strip() for p in args.uret.split(",") if p.strip()]
    # Kullanıcı çıktı kümesini açıkça belirtti mi? (alt-komuta özgü varsayılan için)
    ayarlar.uretilecek_acik = belirli("uret") is not None or "uretilecek" in config_anahtarlari
    # --ris yalnızca bir bayraktır; etkin çıktı kümesi belirlendikten SONRA
    # (_uretilecek_sonlandir içinde) eklenir; böylece global varsayılan sızmaz.
    ayarlar.ris_iste = getattr(args, "ris", False)

    # Komut satırının dosyadaki değeri değiştirdiği alanları kaydet (günlük için).
    ayarlar._gecersiz_kilmalar = [
        f"{alan}: {eski!r} → {getattr(ayarlar, alan)!r}"
        for alan, eski in config_degerleri.items()
        if getattr(ayarlar, alan) != eski
    ]

    ayarlar.dogrula()
    return ayarlar


# --- Alt-komut yürütücüleri ---------------------------------------------------


def _logu_kur(ayarlar: Ayarlar):
    ayarlar.out_dir.mkdir(parents=True, exist_ok=True)
    return gunlukcu_kur(ayarlar.out_dir / "calistirma.log", ayrintili=ayarlar.ayrintili_log)


def komut_cek(ayarlar: Ayarlar) -> int:
    # Bu aramaya özel zaman-damgalı alt-klasör (log + tüm çıktılar oraya gider).
    servis.kosu_klasoru_hazirla(ayarlar)
    servis.cek(ayarlar, _logu_kur(ayarlar))
    return 0


def komut_tumu(ayarlar: Ayarlar) -> int:
    # 'tumu', 'cek' ile eşdeğer bir takma addır (cek zaten tüm çıktıları üretir).
    servis.kosu_klasoru_hazirla(ayarlar)
    servis.cek(ayarlar, _logu_kur(ayarlar))
    return 0


def komut_donustur(ayarlar: Ayarlar, ham_json: Path) -> int:
    etiket = servis.donustur_etiketi(ham_json, bool(ayarlar.haric_idler))
    servis.kosu_klasoru_hazirla(ayarlar, etiket=etiket)
    servis.donustur(ayarlar, ham_json, _logu_kur(ayarlar))
    return 0


# --- Argüman ayrıştırıcı kurulumu --------------------------------------------


def _ortak_cikti_argumanlari(alt: argparse.ArgumentParser) -> None:
    alt.add_argument("--config", "--yapilandirma", dest="config",
                     help="JSON yapılandırma dosyası yolu. Külliyat tanımını tek dosyada "
                          "sabitler; kullanılan dosya çıktı klasörüne kopyalanır ve "
                          "üst-veriye yazılır. Komut bayrakları dosyayı geçersiz "
                          "kılabilir (geçersiz kılmalar günlüğe yazılır).")
    alt.add_argument("--out-dir", dest="out_dir", help="Çıktı klasörü (varsayılan: cikti).")
    alt.add_argument("--uret", help="Üretilecek bileşenler, virgülle: "
                     "ham,csv,sayimlar,aggregations,wos,ris,atif,mukerrer,kalite,varyant,ustveri")
    alt.add_argument("-v", "--ayrintili", action="store_true", help="Ayrıntılı (DEBUG) günlük.")


def _donusturme_argumanlari(alt: argparse.ArgumentParser) -> None:
    alt.add_argument("--de-dili", dest="de_dili", choices=sorted(yapilandirma.DE_DILLERI),
                     help="DE (anahtar kelime) alanına yazılacak dil (varsayılan: ikisi).")
    alt.add_argument("--tercih-dili", dest="tercih_dili",
                     help="TI/AB için tercih edilen dil kodu (varsayılan: TUR).")
    alt.add_argument("--ris", action="store_true", help="RIS çıktısı da üret.")
    alt.add_argument("--ad-normalizasyonu-kapali", dest="ad_normalizasyonu_kapali",
                     action="store_true",
                     help="Yazar adlarını Türkçe başlık durumuna normalize ETME "
                          "(varsayılan: normalize edilir; yalnız yazımı birleştirir, "
                          "kimlik birleştirmeyi değiştirmez).")
    alt.add_argument("--yazar-varyant-birlestir", dest="yazar_varyant_birlestir",
                     action="store_true",
                     help="Türkçe/ASCII yazım ikizi yazar adlarını çıktılarda otomatik "
                          "birleştir (hedef: Türkçe-karakterli biçim). Varsayılan kapalı; "
                          "açılınca günlüğe ve üst-veriye yazılır. Ham JSON değişmez.")


def _istemci_filtre_argumanlari(alt: argparse.ArgumentParser) -> None:
    """İstemci-tarafı filtre seçenekleri (hem 'cek' hem 'donustur' kullanır)."""
    alt.add_argument("--yil-min", dest="yil_min", type=int, help="En küçük yayın yılı.")
    alt.add_argument("--yil-max", dest="yil_max", type=int, help="En büyük yayın yılı.")
    alt.add_argument("--dil", action="extend", nargs="+", metavar="DIL",
                     help="Dil filtresi (birincil/yayın diline göre), örn. --dil TUR ENG. "
                          "Arama terimlerini bu tür çok-değerli seçeneklerden ÖNCE yazın.")
    alt.add_argument("--erisim", choices=["OPEN", "CLOSED"], help="Erişim türü filtresi.")
    alt.add_argument("--tur", action="extend", nargs="+", metavar="TUR",
                     help="Belge türü (docType) filtresi, örn. --tur PAPER. "
                          "Arama terimlerini bu seçenekten ÖNCE yazın.")
    alt.add_argument("--yayin-turu", dest="yayin_turu", action="extend", nargs="+",
                     metavar="YAYIN_TURU",
                     help="Yayın türü (publicationType) filtresi, örn. "
                          "--yayin-turu RESEARCH COMPILATION. docType'tan farklıdır; "
                          "araştırma/derleme ayrımı bu alandadır. Arama terimlerini "
                          "bu seçenekten ÖNCE yazın.")
    alt.add_argument("--retracted-dahil", dest="retracted_dahil", action="store_true",
                     help="Geri çekilmiş (RETRACTED) kayıtları da dâhil et "
                          "(varsayılan: dışlanır ve sayısı günlüğe yazılır).")
    alt.add_argument("--haric-id", dest="haric_id", metavar="DOSYA",
                     help="Dışlama listesi dosyası: satır başına bir kayıt kimliği "
                          "(boş satırlar ve '#' yorumları yok sayılır). Listelenen "
                          "kimlikler TÜM çıktılardan düşülür — kenar dosyalarında "
                          "hedef/atıf-yapan olarak da görünmezler. Mükerrer kararlarını "
                          "dosyalar arasında tutarlı uygulamak içindir.")


def _arama_argumanlari(alt: argparse.ArgumentParser) -> None:
    alt.add_argument("terimler", nargs="*", help="Arama terim(ler)i.")
    alt.add_argument("--mantik", choices=sorted(yapilandirma.MANTIK_SECENEKLERI),
                     help="Çok terim için birleşim mantığı (varsayılan: VEYA).")
    alt.add_argument("--kapsam", metavar="KAPSAM",
                     help="Arama alan kapsamı. Tek alan (baslik/anahtar_kelime/ozet/yazar/dergi), "
                          "'+' ile birleşim (ör. baslik+anahtar_kelime) ya da 'herhangi'. "
                          "Varsayılan: baslik+anahtar_kelime.")
    alt.add_argument("--sirala", help="API sıralaması (örn. publicationYear-DESC).")
    alt.add_argument("--limit", type=int, help="Sayfa boyutu (sunucu üst sınırı 100).")
    alt.add_argument("--facet", action="append",
                     help="API faset filtresi ANAHTAR=DEGER (tekrarlanabilir), örn. facet-database=SOCIAL.")
    _istemci_filtre_argumanlari(alt)
    alt.add_argument("--referans-cek", "--fetch-references", dest="referans_cek",
                     action="store_true",
                     help="Referansları tekil-kayıt uç noktasından yenile (arama kayıtları "
                          "zaten referans içerir; genelde gerekmez, yavaştır).")
    alt.add_argument("--istek-bekleme", dest="istek_bekleme", type=float,
                     help="İstekler arası bekleme (sn, varsayılan 1.0).")
    alt.add_argument("--azami-deneme", dest="azami_deneme", type=int, help="Azami yeniden deneme.")
    alt.add_argument("--zaman-asimi", dest="zaman_asimi", type=int, help="İstek zaman aşımı (sn).")
    alt.add_argument("--max-pages", dest="max_pages", type=int, help="Sorgu başına azami sayfa (test).")
    alt.add_argument("--dry-run", dest="dry_run", action="store_true",
                     help="Yalnızca ilk sayfayı çekip özet bas.")
    alt.add_argument("--devam", action="store_true", help="Önceki checkpoint'ten devam et.")


def ayristirici_olustur() -> argparse.ArgumentParser:
    """Tüm alt-komutları içeren argparse ayrıştırıcısını kurar."""
    ana = argparse.ArgumentParser(
        prog="verikopru",
        description="TR Dizin açık API'sinden bibliyometrik veri çekme ve "
                    "VOSviewer/bibliometrix biçimlerine dönüştürme aracı.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Örnekler (arama terimlerini seçeneklerden ÖNCE yazın):\n"
            "  verikopru cek deprem --yil-min 2015 --kapsam baslik\n"
            "  verikopru cek \"yapay sulak alan\" arıtma --mantik VE --referans-cek\n"
            "  verikopru cek deprem heyelan --dil TUR ENG --yayin-turu RESEARCH COMPILATION\n"
            "  verikopru donustur cikti/trdizin_ham_20250115.json --yayin-turu RESEARCH COMPILATION --dil TUR ENG\n"
            "  verikopru tumu deprem --facet facet-database=SOCIAL --out-dir sonuc\n"
        ),
    )
    ana.add_argument("--surum", action="version", version=f"verikopru {SURUM}")
    altlar = ana.add_subparsers(dest="komut", required=True)

    p_cek = altlar.add_parser("cek", help="API'den veri çek ve tüm çıktıları üret "
                              "(ham JSON + CSV + faset + WoS metni + atıf + üst-veri).",
                              formatter_class=argparse.RawDescriptionHelpFormatter)
    _arama_argumanlari(p_cek)
    _donusturme_argumanlari(p_cek)  # cek de CSV için tercih-dili kullanır
    _ortak_cikti_argumanlari(p_cek)

    p_don = altlar.add_parser("donustur",
                              help="Kayıtlı ham JSON'u süz ve tüm türev çıktılara çevir "
                                   "(yeniden çekim gerektirmez).",
                              formatter_class=argparse.RawDescriptionHelpFormatter)
    p_don.add_argument("ham_json", help="cek aşamasının ürettiği ham JSON dosyası.")
    _istemci_filtre_argumanlari(p_don)  # donustur da istemci filtrelerini uygular
    _donusturme_argumanlari(p_don)
    _ortak_cikti_argumanlari(p_don)

    p_tum = altlar.add_parser("tumu", help="Önce çek sonra dönüştür (tüm çıktılar).",
                              formatter_class=argparse.RawDescriptionHelpFormatter)
    _arama_argumanlari(p_tum)
    _donusturme_argumanlari(p_tum)
    _ortak_cikti_argumanlari(p_tum)

    altlar.add_parser("arayuz", help="Grafik arayüzü (pencere) başlat.")
    return ana


def main(argv: Optional[List[str]] = None) -> int:
    """Giriş noktası. İşlem çıkış kodunu döndürür."""
    ana = ayristirici_olustur()
    args = ana.parse_args(argv)
    if args.komut == "arayuz":
        from .arayuz import main as arayuz_main
        return arayuz_main()
    try:
        ayarlar = _ayarlar_olustur(args)
        # 'devam' bayrağını ayarlar üzerinden çekme aşamasına taşı.
        setattr(ayarlar, "_devam", getattr(args, "devam", False))
        if args.komut == "cek":
            return komut_cek(ayarlar)
        if args.komut == "tumu":
            return komut_tumu(ayarlar)
        if args.komut == "donustur":
            return komut_donustur(ayarlar, Path(args.ham_json))
    except YapilandirmaHatasi as hata:
        print(f"Yapılandırma hatası: {hata}", file=sys.stderr)
        return 2
    except TrDizinHata as hata:
        print(f"API hatası: {hata}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nKullanıcı tarafından durduruldu.", file=sys.stderr)
        return 130
    return 0
