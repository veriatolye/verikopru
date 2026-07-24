"""Çıktı dosyalarını ad/standart kurallarına göre üreten süreç katmanı.

``cli`` modülü kullanıcının seçimini :class:`~verikopru.yapilandirma.Ayarlar`
nesnesine çevirir; bu modül de o ayarlara göre dosyaları doğru ad ve biçimde
diske yazar. Böylece argparse ayrıntıları ile dosya yazımı birbirinden ayrışır.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import cikti, donusturme
from .cekme import CekmeSonucu
from .surum import SURUM
from .yapilandirma import Ayarlar


def tarih_damgasi() -> str:
    """Dosya adlarında kullanılacak ``YYYYAAGG`` biçiminde bugünün tarihi."""
    return datetime.now().strftime("%Y%m%d")


def _yol(ayarlar: Ayarlar, ad: str) -> Path:
    return ayarlar.out_dir / ad


def kulliyat_ciktilari_yaz(
    kayitlar: List[Dict[str, Any]], ayarlar: Ayarlar, tarih: str, gunlukcu: logging.Logger
) -> Dict[str, Path]:
    """Külliyat-temelli çıktılar: ham JSON, düz CSV ve süzülmüş sayımlar.

    Hem 'cek' hem 'donustur' aşamasından çağrılabilir; yalnızca elde kayıt
    listesi gerektirir (API havuzu/faset gerektirmez).
    """
    ad_norm = getattr(ayarlar, "ad_normalizasyonu", True)
    # İsteğe bağlı yazar varyant birleştirme: csv/sayımlar birleşik adlarla yazılır,
    # ham JSON daima ORİJİNAL adlarla kalır (yeniden-üretim kaynağı bozulmaz).
    yazim_kayitlari = kayitlar
    if getattr(ayarlar, "yazar_varyant_birlestir", False):
        yazim_kayitlari, _ = donusturme.yazar_birlestir(kayitlar, ad_norm)
    yazilan: Dict[str, Path] = {}
    if ayarlar.istenir("ham"):
        yol = _yol(ayarlar, f"trdizin_ham_{tarih}.json")
        cikti.ham_json_yaz(kayitlar, yol)
        yazilan["ham"] = yol
        gunlukcu.info("Ham JSON yazıldı: %s (%d kayıt)", yol, len(kayitlar))
    if ayarlar.istenir("csv"):
        yol = _yol(ayarlar, f"trdizin_{tarih}.csv")
        cikti.csv_yaz(
            donusturme.duz_satirlar(yazim_kayitlari, ayarlar.tercih_dili, ad_norm),
            donusturme.CSV_BASLIKLARI, yol,
        )
        yazilan["csv"] = yol
        gunlukcu.info("Düz CSV yazıldı: %s", yol)
    if ayarlar.istenir("sayimlar"):
        # ASIL sayım dosyası: süzülmüş külliyat üzerinden (analizde kullanılacak).
        yol = _yol(ayarlar, f"trdizin_sayimlar_{tarih}.csv")
        cikti.csv_yaz(
            donusturme.sayimlar_hesapla(yazim_kayitlari, ad_norm),
            donusturme.SAYIM_BASLIKLARI, yol,
        )
        yazilan["sayimlar"] = yol
        gunlukcu.info("Süzülmüş külliyat sayımları yazıldı: %s (%d kayıt)", yol, len(kayitlar))
    return yazilan


def cekme_ciktilari_yaz(
    sonuc: CekmeSonucu, ayarlar: Ayarlar, tarih: str, gunlukcu: logging.Logger
) -> Dict[str, Path]:
    """Çekme aşaması çıktıları: ham JSON, düz CSV, sayımlar ve faset bağlamı."""
    yazilan = kulliyat_ciktilari_yaz(sonuc.kayitlar, ayarlar, tarih, gunlukcu)
    if ayarlar.istenir("aggregations"):
        # İKİNCİL/bağlam: API'nin ham sorgu havuzunun faset sayımları (süzülmüş
        # külliyatı DEĞİL, geniş havuzu tarif eder). Analiz için değil, bağlam için.
        yol = _yol(ayarlar, f"ham_havuz_baglam_{tarih}.csv")
        cikti.aggregations_csv_yaz(sonuc.aggregations, yol)
        yazilan["ham_havuz_baglam"] = yol
        gunlukcu.info("Ham havuz bağlam sayımları (ikincil) yazıldı: %s", yol)
    return yazilan


def donusturme_ciktilari_yaz(
    kayitlar: List[Dict[str, Any]], ayarlar: Ayarlar, tarih: str, gunlukcu: logging.Logger
) -> Dict[str, Path]:
    """Dönüştürme çıktıları: WoS metni, (isteğe bağlı) RIS, atıf ağı, raporlar."""
    ad_norm = getattr(ayarlar, "ad_normalizasyonu", True)
    if ad_norm:
        gunlukcu.info(
            "Yazar adları Türkçe başlık durumuna normalize ediliyor "
            "(kapatmak için --ad-normalizasyonu-kapali)."
        )
    # Kanonik CR haritası bir kez hesaplanır; wos/istatistik/varyant paylaşır.
    cr_harita = donusturme.kanonik_cr_haritasi(kayitlar)
    # İsteğe bağlı otomatik birleştirmeler (varsayılan kapalı; şeffaf kayıt).
    yazim_kayitlari = kayitlar
    if getattr(ayarlar, "yazar_varyant_birlestir", False):
        yazim_kayitlari, birlesen_ad = donusturme.yazar_birlestir(kayitlar, ad_norm)
        gunlukcu.info(
            "Yazar varyant birleştirme AÇIK: %d ad varyantı Türkçe-karakterli hedef "
            "yazıma çevrildi (ham JSON orijinal adlarla kalır).", birlesen_ad,
        )
    yazilan: Dict[str, Path] = {}
    if ayarlar.istenir("wos"):
        yol = _yol(ayarlar, f"trdizin_wos_{tarih}.txt")
        cikti.metin_yaz(
            donusturme.wos_belge(yazim_kayitlari, ayarlar.de_dili, ayarlar.tercih_dili,
                                 ad_norm, cr_harita=cr_harita),
            yol, bom=False,
        )
        yazilan["wos"] = yol
        gunlukcu.info("WoS etiketli metin yazıldı: %s (CR biçimi: %s)",
                      yol, donusturme.CR_BICIMI)
        # CR ayrıştırma raporu: kanonik/normalize/dokunulmamış sayı ve yüzdeleri.
        cr_sayim = donusturme.cr_istatistikleri(kayitlar, cr_harita)
        if cr_sayim["toplam"]:
            cr_yol = _yol(ayarlar, f"cr_ayristirma_raporu_{tarih}.txt")
            cikti.metin_yaz(donusturme.cr_raporu_metni(cr_sayim), cr_yol, bom=False)
            yazilan["cr_raporu"] = cr_yol
            gunlukcu.info(
                "CR ayrıştırma raporu yazıldı: %s (toplam %d; kanonik %d, "
                "normalize %d, dokunulmamış %d).",
                cr_yol, cr_sayim["toplam"], cr_sayim["kanonik"],
                cr_sayim["normalize"], cr_sayim["dokunulmamis"],
            )
    if ayarlar.istenir("ris"):
        yol = _yol(ayarlar, f"trdizin_{tarih}.ris")
        cikti.metin_yaz(
            donusturme.ris_belge(yazim_kayitlari, ayarlar.de_dili, ayarlar.tercih_dili, ad_norm),
            yol, bom=False,
        )
        yazilan["ris"] = yol
        gunlukcu.info("RIS yazıldı: %s", yol)
    if ayarlar.istenir("atif"):
        # Dışlanan kimlikler kenarlarda ne kaynak ne hedef/yapan olarak görünür
        # (kayıtlar zaten süzüldü; bu, hedef tarafını da temizler).
        haric = frozenset(str(i) for i in getattr(ayarlar, "haric_idler", []))
        kenarlar = donusturme.atif_kenarlari(kayitlar, haric)
        eslesmeyen = donusturme.eslesmeyen_referanslar(kayitlar)
        gelen = donusturme.gelen_atiflar(kayitlar, haric)
        if kenarlar or eslesmeyen or gelen:
            kenar_yol = _yol(ayarlar, f"trdizin_atif_kenarlari_{tarih}.csv")
            cikti.csv_yaz(kenarlar, ["kaynak_id", "hedef_id"], kenar_yol)
            yazilan["atif_kenarlari"] = kenar_yol
            eslesmeyen_yol = _yol(ayarlar, f"trdizin_eslesmeyen_referanslar_{tarih}.csv")
            cikti.csv_yaz(
                eslesmeyen,
                ["kaynak_id", "sira", "yil", "dergi_kodu", "ham_referans"],
                eslesmeyen_yol,
            )
            yazilan["eslesmeyen_referanslar"] = eslesmeyen_yol
            gunlukcu.info(
                "Atıf kenar listesi (%d kenar; kaynak: %s, öz-döngüsüz, tekil) ve "
                "eşleşmeyen referanslar (%d) yazıldı.",
                len(kenarlar), donusturme.KENAR_KAYNAGI, len(eslesmeyen),
            )
            if gelen:
                gelen_yol = _yol(ayarlar, f"trdizin_gelen_atif_{tarih}.csv")
                cikti.csv_yaz(gelen, ["atif_yapan_id", "atif_alan_id"], gelen_yol)
                yazilan["gelen_atif"] = gelen_yol
                gunlukcu.info(
                    "Gelen atıflar AYRI dosyaya yazıldı: %s (%d çift; kaynak: %s; "
                    "atif_alan_id her zaman külliyat kaydıdır).",
                    gelen_yol, len(gelen), donusturme.GELEN_ATIF_KAYNAGI,
                )
        else:
            gunlukcu.info(
                "Atıf çıktısı atlandı: referans bulunmuyor "
                "(--fetch-references / --referans-cek ile çekilmemiş olabilir)."
            )
        # Referans muhasebesi: toplam = eşleşen + eşleşmeyen + atlanan_boş.
        muhasebe = donusturme.referans_muhasebesi(kayitlar)
        if muhasebe["toplam"]:
            gunlukcu.info(
                "referans_muhasebesi: toplam %d = eşleşen %d + eşleşmeyen %d + "
                "atlanan_boş %d.",
                muhasebe["toplam"], muhasebe["eslesen"],
                muhasebe["eslesmeyen"], muhasebe["atlanan_bos"],
            )
    if ayarlar.istenir("varyant"):
        varyantlar = donusturme.yazar_varyantlari(kayitlar, ad_norm)
        yol = _yol(ayarlar, f"yazar_varyant_adaylari_{tarih}.csv")
        cikti.csv_yaz(varyantlar, donusturme.VARYANT_BASLIKLARI, yol)
        yazilan["varyant"] = yol
        toplam_varyant = sum(len(v["varyantlar"].split(";")) for v in varyantlar)
        gunlukcu.info(
            "Yazar varyant-aday raporu yazıldı: %s (%d grup, %d varyant; "
            "OTOMATİK BİRLEŞTİRME YAPILMAZ).", yol, len(varyantlar), toplam_varyant,
        )
        if varyantlar:
            tez_yol = _yol(ayarlar, f"vosviewer_yazar_esanlamlilari_{tarih}.txt")
            cikti.metin_yaz(donusturme.vosviewer_esanlamlilari(varyantlar), tez_yol, bom=False)
            yazilan["esanlamlilar"] = tez_yol
            gunlukcu.info(
                "VOSviewer eşanlamlılar iskeleti yazıldı: %s (varsayılan hedef: "
                "Türkçe-karakterli biçim; kullanmadan önce gözden geçirin).", tez_yol,
            )
        # Atıf yapılan eser (CR) varyantları: aynı eserin farklı atıf biçimleri
        # haritada ayrı düğüm olmasın diye aday listesi + eşanlamlı iskeleti.
        cr_varyantlar = donusturme.cr_varyantlari(kayitlar, cr_harita)
        if cr_varyantlar:
            cv_yol = _yol(ayarlar, f"cr_varyant_adaylari_{tarih}.csv")
            cikti.csv_yaz(cr_varyantlar, donusturme.CR_VARYANT_BASLIKLARI, cv_yol)
            yazilan["cr_varyant"] = cv_yol
            grup_sayisi = len({s["grup"] for s in cr_varyantlar})
            gunlukcu.info(
                "CR varyant-aday raporu yazıldı: %s (%d grup, %d biçim; toplam atıf "
                "ağırlığına göre sıralı — haritada görünen eserler için üstten "
                "incelemek yeterli; OTOMATİK BİRLEŞTİRME YAPILMAZ).",
                cv_yol, grup_sayisi, len(cr_varyantlar),
            )
            ct_yol = _yol(ayarlar, f"vosviewer_kaynak_esanlamlilari_{tarih}.txt")
            cikti.metin_yaz(
                donusturme.vosviewer_kaynak_esanlamlilari(cr_varyantlar), ct_yol, bom=False
            )
            yazilan["kaynak_esanlamlilar"] = ct_yol
            gunlukcu.info(
                "VOSviewer kaynak (cited reference) eşanlamlıları iskeleti yazıldı: %s "
                "(kullanmadan önce gözden geçirin).", ct_yol,
            )
    if ayarlar.istenir("eleme") and ayarlar.terimler:
        # İki aşamalı iş akışının köprüsü: geniş çekimdeki her kaydın NEDEN
        # külliyata girdiğini gösteren tarama listesi. Araştırmacı yanlış-pozitif
        # bulduğu kayıtların id'lerini bir dışlama dosyasına aktarır ve ikinci
        # aşamada 'donustur --haric-id' ile temiz sürümü üretir.
        satirlar = donusturme.eleme_listesi(
            kayitlar, ayarlar.terimler, ayarlar.alan_kapsami, ayarlar.tercih_dili
        )
        # Excel (.xlsx): başlığı dondurulmuş + otomatik filtreli; süzme/sıralama
        # için CSV'den elverişli. Ek bağımlılık gerektirmez (stdlib zip+XML).
        yol = _yol(ayarlar, f"eleme_listesi_{tarih}.xlsx")
        cikti.xlsx_yaz(
            satirlar, donusturme.ELEME_BASLIKLARI, yol,
            genislikler=donusturme.ELEME_GENISLIKLERI, sayfa_adi="Eleme",
            dondur_sutun=2,  # id + karar sütunları sabit kalır (kaydırırken görünür)
            dogrulamalar={"karar": donusturme.KARAR_SECENEKLERI},
        )
        yazilan["eleme"] = yol
        turev = sum(1 for s in satirlar if s["eslesme_turu"] == "turev")
        gunlukcu.info(
            "Eleme (tarama) listesi yazıldı: %s (%d kayıt; %d'i yalnız TÜREV "
            "eşleşme). Yayın türüne (araştırma/derleme en sonda) ve başlığa göre "
            "sıralı; 'id' ve 'karar' sütunları dondurulmuş, tüm sütunlar "
            "filtrelenebilir. 'karar' sütununda açılır listeden ELE seçtiğiniz "
            "kayıtları süzüp id'lerini bir dosyaya aktarın ve ikinci aşamada "
            "'donustur --haric-id' ile temiz sürümü üretin.",
            yol, len(satirlar), turev,
        )
    if ayarlar.istenir("mukerrer"):
        satirlar = donusturme.mukerrer_adaylar(kayitlar)
        yol = _yol(ayarlar, f"mukerrer_adaylar_{tarih}.csv")
        cikti.csv_yaz(satirlar, donusturme.MUKERRER_BASLIKLARI, yol)
        yazilan["mukerrer"] = yol
        grup_sayisi = len({s["grup"] for s in satirlar})
        gunlukcu.info(
            "Mükerrer aday raporu yazıldı: %s (%d grup, %d kayıt; YALNIZ RAPOR, "
            "otomatik silme yapılmaz).", yol, grup_sayisi, len(satirlar),
        )
    if ayarlar.istenir("kalite"):
        yol = _yol(ayarlar, f"veri_kalite_raporu_{tarih}.txt")
        cikti.metin_yaz(donusturme.veri_kalite_raporu(kayitlar), yol, bom=False)
        yazilan["kalite"] = yol
        gunlukcu.info("Veri kalitesi raporu yazıldı: %s", yol)
    return yazilan


def _esdeger_komut(ayarlar: Ayarlar) -> str:
    """Aramayı birebir tekrarlayan eşdeğer komut satırı (yeniden-üretim için)."""
    parcalar: List[str] = ["verikopru", "cek"]
    for terim in ayarlar.terimler:
        parcalar.append(f'"{terim}"' if " " in str(terim) else str(terim))
    if ayarlar.mantik != "VEYA":
        parcalar += ["--mantik", ayarlar.mantik]
    parcalar += ["--kapsam", ayarlar.alan_kapsami]
    if ayarlar.yil_min is not None:
        parcalar += ["--yil-min", str(ayarlar.yil_min)]
    if ayarlar.yil_max is not None:
        parcalar += ["--yil-max", str(ayarlar.yil_max)]
    for dil in ayarlar.diller:
        parcalar += ["--dil", str(dil)]
    if ayarlar.erisim:
        parcalar += ["--erisim", str(ayarlar.erisim)]
    for tur in ayarlar.turler:
        parcalar.append(f'--tur "{tur}"' if " " in str(tur) else f"--tur {tur}")
    if getattr(ayarlar, "yayin_turleri", []):
        parcalar += ["--yayin-turu"] + [str(t) for t in ayarlar.yayin_turleri]
    if getattr(ayarlar, "retracted_dahil", False):
        parcalar.append("--retracted-dahil")
    if not getattr(ayarlar, "ad_normalizasyonu", True):
        parcalar.append("--ad-normalizasyonu-kapali")
    for anahtar, degerler in (ayarlar.fasetler or {}).items():
        for deger in degerler:
            parcalar += ["--facet", f"{anahtar}={deger}"]
    if ayarlar.referans_cek:
        parcalar.append("--referans-cek")
    if ayarlar.de_dili != "ikisi":
        parcalar += ["--de-dili", ayarlar.de_dili]
    if ayarlar.sirala != "publicationYear-DESC":
        parcalar += ["--sirala", ayarlar.sirala]
    return " ".join(parcalar)


def ustveri_olustur(
    sonuc: CekmeSonucu, ayarlar: Ayarlar, erisim_tarihi_iso: str
) -> Dict[str, Any]:
    """Makalenin yöntem bölümüne kaynak olacak çalışma üst-verisini hazırlar."""
    ustveri: Dict[str, Any] = {
        "arac_surumu": SURUM,
        "erisim_tarihi": erisim_tarihi_iso,
        "yeniden_uretim_komutu": _esdeger_komut(ayarlar),
        "arama": {
            "terimler": ayarlar.terimler,
            "mantik": ayarlar.mantik,
            "alan_kapsami": ayarlar.alan_kapsami,
            # Hangi modun kullanıldığı (sunucu desteklemediğinden daima istemci).
            "alan_arama_yontemi": "istemci",
            "sorgular": sonuc.sorgular,
            "cok_terim_birlestirme": "id ile tekilleştirme" if len(sonuc.sorgular) > 1 else "tek sorgu",
            "siralama": ayarlar.sirala,
            "limit": ayarlar.limit,
            "fasetler": ayarlar.fasetler,
        },
        # Canlı doğrulama (yöntem bölümünde savunulabilirlik için):
        #   alan-önekli sorgu (q=title:...) düz metin gibi işleniyor; yani
        #   SUNUCU-TARAFI ALAN ARAMASI YOK.
        #   iki terimli "a OR b" birleşim değil kesişim/AND veriyor; yani
        #   SUNUCU-TARAFI BOOLE 'OR' YOK (varsayılan operatör AND). Bu yüzden alan
        #   kapsamı istemci-tarafında uygulanır ve çok terim ayrı çekilip
        #   id ile birleştirilir.
        "sunucu_tarafi_alan_aramasi": False,
        "sunucu_tarafi_boole_or": False,
        "istemci_filtreleri": {
            "yil_min": ayarlar.yil_min,
            "yil_max": ayarlar.yil_max,
            "diller": ayarlar.diller,
            # Dil filtresi birincil (yayın) diline bakar; özet dilleri yalnızca
            # üst-düzey dil boşsa yedek olarak kullanılır.
            "dil_semantigi": "birincil_dil",
            "erisim": ayarlar.erisim,
            "belge_turleri": ayarlar.turler,
            "yayin_turleri": getattr(ayarlar, "yayin_turleri", []),
            "retracted_dahil": getattr(ayarlar, "retracted_dahil", False),
        },
        "ad_normalizasyonu": getattr(ayarlar, "ad_normalizasyonu", True),
        "yazar_varyant_birlestirme": getattr(ayarlar, "yazar_varyant_birlestir", False),
        "dislanan_idler": [str(i) for i in getattr(ayarlar, "haric_idler", [])],
        # Atıf kenar dosyasının tek kaynağı giden referanslardır; gelen atıflar
        # ayrı dosyada tutulur (yön karışmaz).
        "kenar_kaynagi": donusturme.KENAR_KAYNAGI,
        "gelen_atif_kaynagi": donusturme.GELEN_ATIF_KAYNAGI,
        "cr_bicimi": donusturme.CR_BICIMI,
        "sunucu_bildirdigi_toplam": sonuc.toplam_bildirilen,
        "sorgu_toplamlari": sonuc.sorgu_toplamlari,
        "cekilen_sayfa": sonuc.cekilen_sayfa,
        "cekilen_benzersiz": sonuc.cekilen_benzersiz,
        "filtre_sonrasi_kayit": len(sonuc.kayitlar),
        "filtre_sayimlari": sonuc.sayimlar,
        # Arama kayıtları zaten 'references' içerir; --referans-cek bunları tekil
        # kayıt uç noktasından yeniler (genelde aynı veriyi döndürür).
        "referans_yenilendi": ayarlar.referans_cek,
        "referans_kaynagi": "tekil_kayit" if ayarlar.referans_cek else "arama",
    }
    eslesme = donusturme.eslesme_orani(sonuc.kayitlar)
    if eslesme["toplam_referans"]:
        ustveri["referans_eslesmesi"] = eslesme
        ustveri["referans_muhasebesi"] = donusturme.referans_muhasebesi(sonuc.kayitlar)
    # Yapılandırma dosyasıyla çalıştırıldıysa dosya adı üst-veriye yazılır
    # (dosyanın kendisi de çıktı klasörüne kopyalanır — yeniden-üretim kaydı).
    config_yolu = getattr(ayarlar, "_config_yolu", None)
    if config_yolu:
        ustveri["yapilandirma_dosyasi"] = Path(config_yolu).name
    return ustveri


def ustveri_yaz(ustveri: Dict[str, Any], ayarlar: Ayarlar, tarih: str,
                gunlukcu: logging.Logger) -> Optional[Path]:
    """Çalışma üst-verisini JSON olarak yazar."""
    if not ayarlar.istenir("ustveri"):
        return None
    yol = _yol(ayarlar, f"calisma_ustverisi_{tarih}.json")
    cikti.json_yaz(ustveri, yol)
    gunlukcu.info("Çalışma üst-verisi yazıldı: %s", yol)
    return yol


def donusum_ustverisi_olustur(
    ayarlar: Ayarlar, girdi: Path, girdi_kayit: int,
    sayimlar: Dict[str, int], erisim_tarihi_iso: str,
    muhasebe: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """'donustur' aşaması için üst-veri: girdi, uygulanan filtreler ve sayımlar.

    Ayrı adla (``donusum_ustverisi``) yazılır; orijinal çekimin
    ``calisma_ustverisi`` dosyasıyla karışmaz.
    """
    ek: Dict[str, Any] = {}
    if muhasebe and muhasebe.get("toplam"):
        ek["referans_muhasebesi"] = muhasebe
    config_yolu = getattr(ayarlar, "_config_yolu", None)
    if config_yolu:
        ek["yapilandirma_dosyasi"] = Path(config_yolu).name
    return {
        **ek,
        "arac_surumu": SURUM,
        "donusum_tarihi": erisim_tarihi_iso,
        "girdi_dosyasi": str(girdi),
        "girdi_kayit": girdi_kayit,
        "istemci_filtreleri": {
            "yil_min": ayarlar.yil_min,
            "yil_max": ayarlar.yil_max,
            "diller": ayarlar.diller,
            "dil_semantigi": "birincil_dil",
            "erisim": ayarlar.erisim,
            "belge_turleri": ayarlar.turler,
            "yayin_turleri": getattr(ayarlar, "yayin_turleri", []),
            "retracted_dahil": getattr(ayarlar, "retracted_dahil", False),
        },
        "filtre_sayimlari": sayimlar,
        "filtre_sonrasi_kayit": sayimlar.get("kalan", girdi_kayit),
        "ad_normalizasyonu": getattr(ayarlar, "ad_normalizasyonu", True),
        "yazar_varyant_birlestirme": getattr(ayarlar, "yazar_varyant_birlestir", False),
        "dislanan_idler": [str(i) for i in getattr(ayarlar, "haric_idler", [])],
        "kenar_kaynagi": donusturme.KENAR_KAYNAGI,
        "gelen_atif_kaynagi": donusturme.GELEN_ATIF_KAYNAGI,
        "cr_bicimi": donusturme.CR_BICIMI,
    }


def donusum_ustverisi_yaz(ustveri: Dict[str, Any], ayarlar: Ayarlar, tarih: str,
                          gunlukcu: logging.Logger) -> Optional[Path]:
    """Dönüşüm üst-verisini JSON olarak yazar."""
    if not ayarlar.istenir("ustveri"):
        return None
    yol = _yol(ayarlar, f"donusum_ustverisi_{tarih}.json")
    cikti.json_yaz(ustveri, yol)
    gunlukcu.info("Dönüşüm üst-verisi yazıldı: %s", yol)
    return yol


def cikti_aciklamasi_yaz(ayarlar: Ayarlar, tarih: str, gunlukcu: logging.Logger,
                         ek_not: str = "") -> Path:
    """Bu klasördeki çıktıların ne işe yaradığını anlatan bir metin yazar.

    ``ek_not`` verilirse (ör. "bu klasör X tarihli çekimin temizlenmiş
    sürümüdür") açıklamanın en başına vurgulu bir blok olarak eklenir.
    """
    not_blogu = f"\n>>> {ek_not}\n" if ek_not else ""
    metin = f"""VeriKöprü — Bu klasördeki dosyalar ne işe yarar?
=================================================
Bu klasör tek bir aramanın çıktılarını içerir (tarih: {tarih}).
{not_blogu}
ÖNERİLEN İKİ AŞAMALI İŞ AKIŞI
Nihai analiz dosyaları iki aşamada üretilir:
1) GENİŞ ÇEKİM ('cek'): terimlerle geniş bir külliyat çekilir. Bu klasördeki
   eleme_listesi dosyası, her kaydın külliyata NEDEN girdiğini gösterir.
2) TEMİZLEME ('donustur --haric-id'): eleme listesini (ve mükerrer raporunu)
   gözden geçirin; kavramsal çerçevenize uymayan (yanlış-pozitif) kayıtların
   id'lerini satır başına bir kimlik olacak biçimde bir metin dosyasına yazın
   (ör. haric_idler.txt; '#' ile yorum ekleyebilirsiniz). Sonra:
       verikopru donustur trdizin_ham_{tarih}.json --haric-id haric_idler.txt
   Bu komut, dışlananlar TÜM dosyalardan (kenarlar dahil) düşülmüş TEMİZ
   sürümü ayrı bir klasöre üretir; VOSviewer/bibliometrix'e o klasörün
   dosyaları verilir. Dışlananlar üst-veriye yazılır (yeniden-üretilebilir).

ANALİZE GİRECEK ASIL DOSYALAR
- trdizin_wos_{tarih}.txt
    WoS-tarzı etiketli metin. VOSviewer ve bibliometrix (R) doğrudan bunu okur.
    Eş-sözcük (anahtar kelime), eş-yazarlık ve atıf analizlerinin girdisidir.
    VOSviewer: Create > Map based on bibliographic data > Web of Science.
    bibliometrix: convert2df(dosya, dbsource="wos", format="plaintext").
- trdizin_sayimlar_{tarih}.csv
    SÜZÜLMÜŞ külliyat sayımları (yazar, kurum, dergi, yıl, belge türü).
    Bibliyometrik performansın asıl sayım dosyasıdır; bibliometrix sonuçlarıyla
    çapraz-kontrol için kullanılır. (Yalnızca filtreden geçen kayıtları sayar.)
- trdizin_{tarih}.csv
    Düzleştirilmiş tablo (Excel ile açılır): id, yıl, başlık, dergi, yazarlar,
    anahtar kelimeler (TUR/ENG), atıf sayısı, doi vb. Hızlı gözden geçirme için.

DESTEK / BAĞLAM DOSYALARI
- ham_havuz_baglam_{tarih}.csv
    İKİNCİL. API'nin ham sorgu havuzunun (süzme ÖNCESİ geniş küme) faset
    sayımları. Süzülmüş külliyatı TARİF ETMEZ; yalnızca bağlam içindir.
    Performans analizinde trdizin_sayimlar dosyasını kullanın, bunu değil.
- trdizin_ham_{tarih}.json
    Süzülmüş kayıtların tam ham JSON'u. Yeniden-üretim ve açık depo (OSF/Zenodo).
- calisma_ustverisi_{tarih}.json
    Sorgu, alan kapsamı, filtreler, erişim tarih-saati, sayfa/kayıt sayıları,
    arama yöntemi (istemci/sunucu) vb. Makalenin yöntem bölümünün kaynağıdır.
- calistirma.log
    Ayrıntılı işlem günlüğü (her filtre adımının kaç kaydı elediği dahil).

ATIF AĞI (referans verisi varsa)
- trdizin_atif_kenarlari_{tarih}.csv : kaynak_id, hedef_id — atıf kenarları.
    Yalnızca GİDEN referanslardan (references.targetPublication) üretilir;
    yön daima "atıf yapan → atıf alan"dır, öz-döngüler atılmış, çiftler tekildir.
- trdizin_gelen_atif_{tarih}.csv : atif_yapan_id, atif_alan_id — GELEN atıflar
    (citedReferences kaynaklı). atif_alan_id her zaman bu külliyattaki kayıttır.
    Kenar dosyasıyla KARIŞTIRILMAZ; ayrı tutulur ki ağ yönü bozulmasın.
- trdizin_eslesmeyen_referanslar_{tarih}.csv : TR Dizin'de eşleşmeyen ham referanslar.

KALİTE / DENETİM RAPORLARI
- mukerrer_adaylar_{tarih}.csv
    Aynı normalize başlık + yıl kombinasyonuna düşen kayıt grupları (TR Dizin'in
    çifte dizinlediği olası ikizler). YALNIZ RAPORDUR: hiçbir kayıt otomatik
    silinmez; inceleyip karar vermek araştırmacıya aittir. haric_onerisi
    sütunu, her grupta EN EKSİKSİZ kayıt (DOI'li / referansı çok) dışındakileri
    dışlama ADAYI olarak işaretler — onaylarsanız bu id'leri haric_idler.txt'ye
    aktarıp ikinci aşamada 'donustur --haric-id' ile uygulayın.
- veri_kalite_raporu_{tarih}.txt
    Alan doluluk oranları (özet, anahtar kelime, DOI, ORCID, kurum, referans),
    anahtar kelime kapsamasının yıl dilimlerine dökümü ve dil/tür/erişim
    dağılımları. Yöntem bölümü ve veri doğrulama içindir.
- cr_ayristirma_raporu_{tarih}.txt
    WoS CR (atıf yapılan eser) satırlarının ayrıştırma dökümü: kaç satır kanonik
    (eşleşmiş hedef üst-verisinden, aynı hedefe atıflar bit-özdeş), kaçı en-iyi-
    çaba normalize (SOYAD H, YYYY, ...), kaçı dokunulmamış. Ham referans metni
    ham JSON'da değişmeden durur; kanonikleştirme yalnız WoS CR alanını etkiler.
- yazar_varyant_adaylari_{tarih}.csv
    Türkçe-karakter katlaması altında çakışan yazar adı grupları (ör. ASCII ve
    Türkçe yazım ikizleri). OTOMATİK BİRLEŞTİRME YAPILMAZ; eş-yazarlık analizi
    öncesi incelemek araştırmacıya aittir.
- vosviewer_yazar_esanlamlilari_{tarih}.txt
    Varyant gruplarından üretilen VOSviewer eşanlamlılar (thesaurus) İSKELETİ
    (label / replace by). Kullanmadan önce gözden geçirip düzenleyin.
- cr_varyant_adaylari_{tarih}.csv
    Aynı esere ait olması muhtemel CR (atıf) yazım varyantları: TR Dizin'de
    bulunmayan kitap/monografilerin farklı atıf stilleri ve kısmen eşleşmiş
    eserlerin kanonik+normalize ikizleri. Toplam atıf ağırlığına göre sıralıdır;
    haritada görünen eserler için listeyi YUKARIDAN incelemek yeterlidir.
    VERİ DOSYALARINDA BİRLEŞTİRME YAPILMAZ: her referans kendi biçimiyle durur;
    birleştirme yalnız analiz aşamasında, araştırmacının gözden geçirdiği
    eşanlamlılar dosyası (VOSviewer thesaurus) ile yapılır.
- vosviewer_kaynak_esanlamlilari_{tarih}.txt
    CR varyant gruplarından üretilen VOSviewer eşanlamlılar İSKELETİ (atıf
    haritasında aynı eserin biçim varyantlarını tek düğümde birleştirmek için;
    VOSviewer'da "thesaurus file" alanına verilir). Gözden geçirip kullanın.
- eleme_listesi_{tarih}.xlsx
    İki aşamalı iş akışının tarama dosyası (Excel; başlık satırı dondurulmuş,
    tüm sütunlar filtrelenebilir). Her kaydın külliyata NEDEN girdiği: eşleşen
    sözcükler ve alanlar; eşleşme türü tam-sozcuk/turev; yayın türü; mükerrer
    grup/öneri. SIRALAMA: elenmesi muhtemel yayın türleri üstte (araştırma/
    derleme EN SONDA), tür içinde BAŞLIĞA GÖRE ALFABETİK — böylece benzer
    başlıklı mükerrer adaylar art arda gelir. 'karar' sütununa not düşüp
    dışlayacağınız id'leri haric_idler.txt'ye aktarın; ikinci aşamada
    'donustur --haric-id' ile temiz sürümü üretin.

NOT: Dosya adlarındaki "trdizin" öneki verinin KAYNAĞINI (TR Dizin) belirtir.
"""
    yol = _yol(ayarlar, "BENIOKU_ciktilar.txt")
    cikti.metin_yaz(metin, yol, bom=False)
    gunlukcu.info("Çıktı açıklaması yazıldı: %s", yol)
    return yol
