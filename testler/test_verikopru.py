"""VeriKöprü birim ve bütünlük testleri (yalnızca standart kütüphane; ağ gerekmez).

Çalıştırma:
    python -m unittest discover -s testler
    # ya da
    python testler/test_verikopru.py

Bu testler aracın çekirdek davranışlarını sabitler: alan kapsamı süzme (iki dilli),
süzülmüş külliyat sayımları, ORCID ile yazar birleştirme, WoS dışa aktarımının
biçim geçerliliği (gömülü satır sonları), çok-terim tekilleştirme, yıl/yapılandırma
normalizasyonu, yazar adı ayrıştırma ve ağ yardımcıları.
"""

import json
import logging
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path

# Proje kökünü içe aktarma yoluna ekle (testler/ alt klasöründen çalıştırılsa da).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from verikopru import cekme, donusturme, filtreleme, servis  # noqa: E402
from verikopru import yapilandirma as Y  # noqa: E402
from verikopru.api import TrDizinIstemci  # noqa: E402
from verikopru.metin import yil_tamsayi  # noqa: E402

_SESSIZ = logging.getLogger("test")
_SESSIZ.addHandler(logging.NullHandler())


def _ayar(**kw):
    a = Y.Ayarlar()
    for k, v in kw.items():
        setattr(a, k, v)
    return a


class KapsamTesti(unittest.TestCase):
    def test_kapsam_ayristirma(self):
        self.assertEqual(Y.kapsam_alanlari("baslik+anahtar_kelime"), {"baslik", "anahtar_kelime"})
        self.assertEqual(Y.kapsam_alanlari("herhangi"), Y.ALAN_BILESENLERI)

    def test_varsayilan_kapsam(self):
        self.assertEqual(Y.Ayarlar().alan_kapsami, "baslik+anahtar_kelime")

    def test_bos_kapsam_hata(self):
        with self.assertRaises(Y.YapilandirmaHatasi):
            _ayar(terimler=["x"], alan_kapsami="  ").dogrula()

    def test_ingilizce_anahtar_kelime_yakalanir(self):
        # Terim yalnızca İNGİLİZCE anahtar kelimede; baslik+anahtar_kelime yakalamalı.
        kayit = {"abstracts": [
            {"language": "TUR", "title": "Bir inceleme", "keywords": ["toplum"]},
            {"language": "ENG", "title": "A study", "keywords": ["flood", "risk"]}]}
        ay = _ayar(terimler=["flood"], mantik="VEYA", alan_kapsami="baslik+anahtar_kelime")
        filt, _ = filtreleme.uygula([kayit], ay, _SESSIZ)
        self.assertEqual(len(filt), 1)

    def test_ozet_kapsam_disinda(self):
        kayit = {"abstracts": [{"language": "TUR", "title": "Başka", "abstract": "burada deprem var",
                                "keywords": ["ekonomi"]}]}
        f1, _ = filtreleme.uygula([kayit], _ayar(terimler=["deprem"], alan_kapsami="baslik+anahtar_kelime"), _SESSIZ)
        self.assertEqual(len(f1), 0)
        f2, _ = filtreleme.uygula([kayit], _ayar(terimler=["deprem"], alan_kapsami="baslik+anahtar_kelime+ozet"), _SESSIZ)
        self.assertEqual(len(f2), 1)

    def test_herhangi_acik_kapsamla_tutarli(self):
        # "herhangi" == açık tüm-alan kombinasyonu (yeniden-üretilebilirlik).
        kayit = {"abstracts": [{"language": "TUR", "title": "heyelan üzerine", "keywords": []}]}
        fh, _ = filtreleme.uygula([kayit], _ayar(terimler=["heyelan"], alan_kapsami="herhangi"), _SESSIZ)
        fa, _ = filtreleme.uygula([kayit], _ayar(terimler=["heyelan"],
                                  alan_kapsami="baslik+anahtar_kelime+ozet+yazar+dergi"), _SESSIZ)
        self.assertEqual(len(fh), len(fa))

    def test_herhangi_veya_eslesmeyeni_eler(self):
        # Terim hiçbir alanda yoksa kayıt elenir.
        kayit = {"abstracts": [{"language": "TUR", "title": "Alakasız", "abstract": "alakasız",
                                "keywords": ["x"]}]}
        f, _ = filtreleme.uygula([kayit], _ayar(terimler=["heyelan"], mantik="VEYA",
                                 alan_kapsami="herhangi"), _SESSIZ)
        self.assertEqual(len(f), 0)


class SayimTesti(unittest.TestCase):
    def test_suzulmus_yazar_dergi(self):
        recs = [
            {"authors": [{"name": "A B"}], "journal": {"name": "D1"}, "publicationYear": 2020, "docType": "PAPER"},
            {"authors": [{"name": "A B"}, {"name": "C D"}], "journal": {"name": "D1"}, "publicationYear": 2021},
        ]
        s = donusturme.sayimlar_hesapla(recs)
        yazar = {r["deger"]: r["sayi"] for r in s if r["kategori"] == "yazar"}
        dergi = {r["deger"]: r["sayi"] for r in s if r["kategori"] == "dergi"}
        self.assertEqual(yazar.get("A B"), 2)
        self.assertEqual(yazar.get("C D"), 1)
        self.assertEqual(dergi.get("D1"), 2)

    def test_orcid_isim_varyanti_birlesir(self):
        r1 = {"authors": [{"name": "Örnek Yazar", "orcid": "0000-0001"}],
              "abstracts": [{"language": "TUR", "title": "K1"}]}
        r2 = {"authors": [{"name": "Ö. Yazar", "orcid": "0000-0001"}],
              "abstracts": [{"language": "TUR", "title": "K2"}]}
        s = donusturme.sayimlar_hesapla([r1, r2])
        yazar = {r["deger"]: r["sayi"] for r in s if r["kategori"] == "yazar"}
        self.assertTrue(any(v == 2 for v in yazar.values()))


class WosTesti(unittest.TestCase):
    GECERLI = re.compile(r"^[A-Z0-9]{2} ")

    def _bozuk_satir(self, metin):
        bozuk = 0
        for satir in metin.split("\n"):
            s = satir.strip()
            if s == "" or satir in ("ER", "EF") or self.GECERLI.match(satir) or satir.startswith("   "):
                continue
            bozuk += 1
        return bozuk

    def test_gomulu_satir_sonu_temizlenir(self):
        kayit = {
            "id": 42, "publicationYear": 2021, "doi": "10.1/x\r\n2",
            "journal": {"name": "Doğa\r\nDergisi"},
            "abstracts": [{"language": "TUR", "title": "Toprak ve\r\nsu", "abstract": "Satır\r\nsonu\tvar",
                           "keywords": ["iklim\r\npolitikası", "afet\työnetimi"]}],
            "authors": [{"name": "Örnek Yazar", "institutionName": ["X Üni\r\nFakülte"],
                         "institution": {"city": ["Ankara\n"], "country": ["Türkiye"]}}],
            "references": [{"order": 1, "context": "Ref\r\nbir", "targetPublication": 9}],
        }
        wos = donusturme.wos_belge([kayit], "ikisi", "TUR")
        self.assertEqual(self._bozuk_satir(wos), 0)
        self.assertNotIn("\r", wos)

    def test_oi_alani_orcid(self):
        kayit = {"id": 1, "publicationYear": 2020,
                 "authors": [{"name": "Örnek Yazar", "orcid": "0000-0002-1234-5678"}],
                 "abstracts": [{"language": "TUR", "title": "T"}]}
        wos = donusturme.wos_belge([kayit], "ikisi", "TUR")
        self.assertIn("OI Yazar, Örnek/0000-0002-1234-5678", wos)

    def test_yapi_fn_vr_ef(self):
        wos = donusturme.wos_belge([], "ikisi", "TUR")
        self.assertTrue(wos.startswith("FN Clarivate Analytics Web of Science\nVR 1.0"))
        self.assertTrue(wos.rstrip().endswith("EF"))


class CokTerimTesti(unittest.TestCase):
    def test_veya_cok_terim_ayri_sorgu(self):
        ay = _ayar(terimler=["iklim değişikliği", "heyelan"], mantik="VEYA")
        self.assertEqual(cekme._sorgu_dizgileri(ay), ["iklim değişikliği", "heyelan"])

    def test_yinelenen_terim_elenir(self):
        ay = _ayar(terimler=["deprem", "deprem"], mantik="VEYA")
        self.assertEqual(cekme._sorgu_dizgileri(ay), ["deprem"])

    def test_ve_tek_sorgu(self):
        ay = _ayar(terimler=["iklim", "değişikliği"], mantik="VE")
        self.assertEqual(cekme._sorgu_dizgileri(ay), ["iklim değişikliği"])


class YilKonfigTesti(unittest.TestCase):
    def test_float_yil(self):
        self.assertEqual(yil_tamsayi(2015.0), 2015)
        self.assertEqual(yil_tamsayi("2015"), 2015)
        self.assertIsNone(yil_tamsayi(True))

    def test_config_tip_normalize(self):
        veri = Y.tip_normalize({"terimler": "deprem", "diller": "TUR", "yil_min": "2015",
                                "fasetler": {"facet-database": "SOCIAL"}})
        self.assertEqual(veri["terimler"], ["deprem"])
        self.assertEqual(veri["diller"], ["TUR"])
        self.assertEqual(veri["yil_min"], 2015)
        self.assertEqual(veri["fasetler"], {"facet-database": ["SOCIAL"]})

    def test_gecersiz_zaman_asimi(self):
        with self.assertRaises(Y.YapilandirmaHatasi):
            _ayar(terimler=["x"], zaman_asimi=-5).dogrula()


class YazarAdiTesti(unittest.TestCase):
    def test_virgullu_ad(self):
        self.assertEqual(donusturme._au_af("Yazar, Örnek"), ("Yazar, Ö", "Yazar, Örnek"))

    def test_noktali_ad_tutarli(self):
        au, af = donusturme._au_af("A. Yilmaz")
        self.assertEqual(au, "Yilmaz, A")
        self.assertEqual(af, "Yilmaz, A")


class AgYardimcilariTesti(unittest.TestCase):
    def test_retry_after_negatif_clamp(self):
        ist = TrDizinIstemci(_SESSIZ)
        self.assertEqual(ist._geri_cekilme_suresi(1, "-10"), 0.0)
        ist.kapat()

    def test_retry_after_http_date(self):
        ist = TrDizinIstemci(_SESSIZ)
        self.assertIsNotNone(ist._retry_after_saniye("Wed, 21 Oct 2026 07:28:00 GMT"))
        ist.kapat()

    def test_aggregations_birlestir(self):
        m = cekme._aggregations_birlestir([
            {"facet-database": {"buckets": [{"key": "S", "doc_count": 3}]}},
            {"facet-database": {"buckets": [{"key": "S", "doc_count": 2}, {"key": "T", "doc_count": 5}]}},
        ])
        sayim = {b["key"]: b["doc_count"] for b in m["facet-database"]["buckets"]}
        self.assertEqual(sayim, {"S": 5, "T": 5})


class KlasorTesti(unittest.TestCase):
    def test_ayni_saniye_farkli_klasor(self):
        import tempfile
        taban = Path(tempfile.mkdtemp())
        k1 = servis.kosu_klasoru_hazirla(_ayar(terimler=["deprem"], out_dir=taban))
        k2 = servis.kosu_klasoru_hazirla(_ayar(terimler=["deprem"], out_dir=taban))
        self.assertNotEqual(k1, k2)
        self.assertTrue(k1.exists() and k2.exists())


def _kayitlar_uret(n):
    """Test için n kayıt üretir: çift id'liler 'deprem' içerir, tekler içermez."""
    recs = []
    for i in range(n):
        baslik = f"deprem ve toplum {i}" if i % 2 == 0 else f"alakasiz konu {i}"
        recs.append({"id": i, "abstracts": [{"language": "TUR", "title": baslik, "keywords": []}]})
    return recs


class _SahteIstemci:
    """Ağsız sahte API istemcisi: sabit kayıt listesini sayfalar.

    ``hata_sayfasi`` verilirse o (1-tabanlı) sayfada RuntimeError yükselterek
    çökme; ``iptal_sayfasi``+``olay`` verilirse o sayfa servis edildikten sonra
    olayı kurarak iptal simüle eder.
    """

    def __init__(self, kayitlar, limit=10, hata_sayfasi=None, iptal_sayfasi=None,
                 olay=None, fasetler=None):
        self.kayitlar = kayitlar
        self.limit = limit
        self.hata_sayfasi = hata_sayfasi
        self.iptal_sayfasi = iptal_sayfasi
        self.olay = olay
        self.fasetler = fasetler or {}
        self.cagrilan_sayfalar = []

    def arama_sayfasi(self, q, sirala, sayfa, limit, fasetler):
        self.cagrilan_sayfalar.append(sayfa)
        if self.hata_sayfasi is not None and sayfa == self.hata_sayfasi:
            raise RuntimeError("simüle edilmiş ağ kesintisi")
        bas = (sayfa - 1) * self.limit
        dilim = self.kayitlar[bas:bas + self.limit]
        yanit = {"aggregations": self.fasetler, "_kayitlar": dilim, "_toplam": len(self.kayitlar)}
        if self.iptal_sayfasi is not None and sayfa == self.iptal_sayfasi and self.olay is not None:
            self.olay.set()
        return yanit

    def sayfa_kayitlari(self, yanit):
        return yanit["_kayitlar"]

    def toplam_sayi(self, yanit):
        return yanit["_toplam"]

    def kapat(self):
        pass


class CheckpointTesti(unittest.TestCase):
    """JSONL denetim noktası: tam çekim, sayım tutarlılığı, devam ve tekilleştirme."""

    def _ayarlar(self, taban, **kw):
        a = _ayar(terimler=["deprem"], mantik="VEYA", alan_kapsami="baslik+anahtar_kelime",
                  limit=10, out_dir=taban)
        for k, v in kw.items():
            setattr(a, k, v)
        return a

    def test_tam_calisma_sayim_ve_kabul(self):
        taban = Path(tempfile.mkdtemp())
        cp = taban / "ck.json"
        ist = _SahteIstemci(_kayitlar_uret(30), limit=10)
        sonuc = cekme.calistir(self._ayarlar(taban), ist, _SESSIZ, checkpoint_yolu=cp)
        self.assertEqual(sonuc.cekilen_benzersiz, 30)
        self.assertEqual(len(sonuc.kayitlar), 15)
        self.assertEqual(sonuc.sayimlar["baslangic"], 30)
        self.assertEqual(sonuc.sayimlar["terim_kapsam"], 15)
        self.assertEqual(sonuc.sayimlar["kalan"], 15)
        # baslangic == kalan + tüm eleme adımları (sayım tutarlılığı).
        adim_top = sum(sonuc.sayimlar[a] for a in filtreleme.FILTRE_ADIMLARI)
        self.assertEqual(sonuc.sayimlar["baslangic"], sonuc.sayimlar["kalan"] + adim_top)
        idler = sorted(int(k["id"]) for k in sonuc.kayitlar)
        self.assertEqual(idler, list(range(0, 30, 2)))
        # temizle her iki denetim dosyasını da kaldırır.
        cekme.temizle(cp)
        self.assertFalse(cp.exists())
        self.assertFalse(cekme._jsonl_yolu(cp).exists())

    def test_kesinti_ve_devam_veri_kaybetmez(self):
        taban = Path(tempfile.mkdtemp())
        cp = taban / "ck.json"
        recs = _kayitlar_uret(30)
        ist1 = _SahteIstemci(recs, limit=10, hata_sayfasi=3)  # 3. sayfada çök
        with self.assertRaises(RuntimeError):
            cekme.calistir(self._ayarlar(taban), ist1, _SESSIZ, checkpoint_yolu=cp)
        # Denetim noktası dosyaları (çökme sonrası) korunur.
        self.assertTrue(cp.exists())
        self.assertTrue(cekme._jsonl_yolu(cp).exists())
        # Devam: sağlam istemci ile.
        ist2 = _SahteIstemci(recs, limit=10)
        sonuc = cekme.calistir(self._ayarlar(taban), ist2, _SESSIZ, checkpoint_yolu=cp, devam=True)
        idler = sorted(int(k["id"]) for k in sonuc.kayitlar)
        self.assertEqual(idler, list(range(0, 30, 2)))  # tam koşuyla aynı külliyat
        self.assertEqual(sonuc.cekilen_benzersiz, 30)
        self.assertEqual(sonuc.sayimlar["kalan"], 15)
        # Devam tamamlanmış sayfaları yeniden çekmez (3. sayfadan başlar).
        self.assertEqual(min(ist2.cagrilan_sayfalar), 3)

    def test_iptal_denetim_noktasini_korur_ve_devam(self):
        taban = Path(tempfile.mkdtemp())
        cp = taban / "ck.json"
        recs = _kayitlar_uret(30)
        olay = threading.Event()
        ist1 = _SahteIstemci(recs, limit=10, iptal_sayfasi=2, olay=olay)  # 2. sayfadan sonra iptal
        with self.assertRaises(cekme.IptalEdildi):
            cekme.calistir(self._ayarlar(taban), ist1, _SESSIZ, checkpoint_yolu=cp, iptal_olayi=olay)
        self.assertTrue(cp.exists())
        ist2 = _SahteIstemci(recs, limit=10)
        sonuc = cekme.calistir(self._ayarlar(taban), ist2, _SESSIZ, checkpoint_yolu=cp, devam=True)
        idler = sorted(int(k["id"]) for k in sonuc.kayitlar)
        self.assertEqual(idler, list(range(0, 30, 2)))
        self.assertEqual(min(ist2.cagrilan_sayfalar), 3)

    def test_jsonl_okuma_tekillestirir(self):
        taban = Path(tempfile.mkdtemp())
        jl = taban / "k.jsonl"
        with jl.open("w", encoding="utf-8") as f:
            f.write(json.dumps({"id": 5, "abstracts": []}) + "\n")
            f.write(json.dumps({"id": 5, "abstracts": []}) + "\n")  # çökme-yeniden-ekleme
            f.write(json.dumps({"id": 7, "abstracts": []}) + "\n")
            f.write("\n")          # boş satır
            f.write("{yarim")      # yarım yazılmış son satır
        kabul, gorulen = cekme._kabul_jsonl_oku(jl)
        self.assertEqual(len(kabul), 2)
        self.assertEqual(gorulen, {"5", "7"})

    def test_jsonl_tek_yarim_satir_sessiz(self):
        # Tek yarım yazılmış son satır (çökmenin normal artığı) uyarı üretmemeli.
        taban = Path(tempfile.mkdtemp())
        jl = taban / "k.jsonl"
        with jl.open("w", encoding="utf-8") as f:
            f.write(json.dumps({"id": 1, "abstracts": []}) + "\n")
            f.write("{yarim")  # tek bozuk satır
        log = logging.getLogger("jsonl_sessiz_test")
        log.addHandler(logging.NullHandler())
        with self.assertRaises(AssertionError):  # hiç log kaydı yoksa assertLogs hata verir
            with self.assertLogs(log, level="WARNING"):
                cekme._kabul_jsonl_oku(jl, log)

    def test_jsonl_coklu_bozuk_satir_uyarir(self):
        # Birden çok bozuk satır gerçek bütünlük şüphesidir → uyarı.
        taban = Path(tempfile.mkdtemp())
        jl = taban / "k.jsonl"
        with jl.open("w", encoding="utf-8") as f:
            f.write(json.dumps({"id": 1, "abstracts": []}) + "\n")
            f.write("{bozuk1\n")
            f.write("{bozuk2\n")
        log = logging.getLogger("jsonl_uyari_test")
        with self.assertLogs(log, level="WARNING") as kayit:
            kabul, _ = cekme._kabul_jsonl_oku(jl, log)
        self.assertEqual(len(kabul), 1)  # sağlam kayıt yine de yüklenir
        self.assertTrue(any("bozuk" in m.lower() for m in kayit.output))

    def test_uyumsuz_imza_bayat_jsonl_temizlenir(self):
        # Farklı bir çekimden kalan JSONL, yeni çalıştırmaya sızmamalı.
        taban = Path(tempfile.mkdtemp())
        cp = taban / "ck.json"
        cekme._kabul_jsonl_yaz(cekme._jsonl_yolu(cp), [{"id": 999, "abstracts": []}])
        ist = _SahteIstemci(_kayitlar_uret(10), limit=10)
        sonuc = cekme.calistir(self._ayarlar(taban), ist, _SESSIZ, checkpoint_yolu=cp)
        # 999 sızmadı; yalnızca yeni çekimin çift id'lileri.
        self.assertNotIn(999, [int(k["id"]) for k in sonuc.kayitlar])
        self.assertEqual(sorted(int(k["id"]) for k in sonuc.kayitlar), [0, 2, 4, 6, 8])


class AtifYonuTesti(unittest.TestCase):
    """Atıf kenarları yalnız GİDEN referanslardan; gelen atıflar ayrı dosyada."""

    def _fikstur(self):
        # A(2020) → B(2018) giden referansı; C(2022) → A gelen atıfı (citedReferences).
        a = {"id": 1, "publicationYear": 2020,
             "references": [{"order": 1, "context": "B ref", "targetPublication": 2}],
             "citedReferences": [{"sourceId": 3, "id": 999001, "year": "2022"}]}
        b = {"id": 2, "publicationYear": 2018, "references": []}
        c = {"id": 3, "publicationYear": 2022,
             "references": [{"order": 1, "context": "A ref", "targetPublication": 1}]}
        return [a, b, c]

    def test_kenar_yalniz_giden(self):
        kayitlar = self._fikstur()
        kenarlar = {(k["kaynak_id"], k["hedef_id"]) for k in donusturme.atif_kenarlari(kayitlar)}
        self.assertIn(("1", "2"), kenarlar)   # A → B (giden referans)
        self.assertIn(("3", "1"), kenarlar)   # C → A (C'nin kendi referansı)
        self.assertNotIn(("1", "3"), kenarlar)  # gelen atıf kenar dosyasına SIZMAZ

    def test_gelen_ayri_dosya(self):
        kayitlar = self._fikstur()
        gelen = {(g["atif_yapan_id"], g["atif_alan_id"])
                 for g in donusturme.gelen_atiflar(kayitlar)}
        self.assertEqual(gelen, {("3", "1")})  # yalnız C → A; atif_alan külliyat kaydı

    def test_oz_dongu_ve_tekillestirme(self):
        kayit = {"id": 7, "references": [
            {"targetPublication": 7},   # öz-döngü → atılır
            {"targetPublication": 9},
            {"targetPublication": 9},   # yinelenen → tekilleştirilir
        ]}
        kenarlar = donusturme.atif_kenarlari([kayit])
        self.assertEqual(kenarlar, [{"kaynak_id": "7", "hedef_id": "9"}])

    def test_gelen_sourceid_kullanir(self):
        # 'id' alanı referans satırının kimliğidir; yayın kimliği DEĞİLDİR.
        kayit = {"id": 5, "citedReferences": [{"id": 999002}]}  # sourceId yok
        self.assertEqual(donusturme.gelen_atiflar([kayit]), [])


class YayinTuruTesti(unittest.TestCase):
    """publicationType filtresi + RETRACTED varsayılan dışlama."""

    def _kayitlar(self):
        return [
            {"id": 1, "publicationType": "RESEARCH"},
            {"id": 2, "publicationType": "COMPILATION"},
            {"id": 3, "publicationType": "OTHER"},
            {"id": 4, "publicationType": "TRANSLATION"},
            {"id": 5, "publicationType": "RETRACTED"},
        ]

    def test_varsayilan_yalniz_retracted_duser(self):
        filt, sayim = filtreleme.uygula(self._kayitlar(), _ayar(), _SESSIZ)
        self.assertEqual([k["id"] for k in filt], [1, 2, 3, 4])
        self.assertEqual(sayim["retracted"], 1)

    def test_retracted_dahil_bayragi(self):
        filt, _ = filtreleme.uygula(self._kayitlar(), _ayar(retracted_dahil=True), _SESSIZ)
        self.assertEqual(len(filt), 5)

    def test_yayin_turu_filtresi(self):
        ay = _ayar(yayin_turleri=["RESEARCH", "COMPILATION"])
        filt, sayim = filtreleme.uygula(self._kayitlar(), ay, _SESSIZ)
        self.assertEqual([k["id"] for k in filt], [1, 2])
        # RETRACTED önce 'retracted' adımında sayılır; kalan 2'si 'yayin_turu'nda.
        self.assertEqual(sayim["retracted"], 1)
        self.assertEqual(sayim["yayin_turu"], 2)

    def test_filtre_uyarisi(self):
        log = logging.getLogger("uyari_test")
        with self.assertLogs(log, level="WARNING") as kayit:
            filtreleme.filtre_uyari_logla(log, _ayar(terimler=["x"]))
        self.assertTrue(any("istemci filtresi tanımlı değil" in m for m in kayit.output))
        # Filtre tanımlıysa uyarı YOK.
        with self.assertRaises(AssertionError):
            with self.assertLogs(log, level="WARNING"):
                filtreleme.filtre_uyari_logla(log, _ayar(yayin_turleri=["RESEARCH"]))


class DilBirincilTesti(unittest.TestCase):
    """Dil filtresi birincil (yayın) diline bakar; özet dili külliyata sokmaz."""

    def test_fransizca_ingilizce_ozetle_gecmez(self):
        kayit = {"language": "FRE",
                 "abstracts": [{"language": "ENG", "title": "An abstract"}]}
        self.assertFalse(filtreleme.dil_uygun(kayit, ["TUR", "ENG"]))

    def test_ust_duzey_bossa_ozet_diline_dusulur(self):
        kayit = {"abstracts": [{"language": "TUR", "title": "Başlık"}]}
        self.assertTrue(filtreleme.dil_uygun(kayit, ["TUR", "ENG"]))

    def test_bos_filtre_hepsi_gecer(self):
        self.assertTrue(filtreleme.dil_uygun({"language": "GER"}, []))


class AdNormalizasyonTesti(unittest.TestCase):
    """Türkçe-duyarlı başlık durumu (İ/ı kuralları, tire/kesme, kapatma bayrağı)."""

    def test_ornek_ciftler(self):
        from verikopru.metin import baslik_durumu
        ciftler = [
            ("İLK ÖRNEK IŞIK YOLU", "İlk Örnek Işık Yolu"),
            ("KISA ADI", "Kısa Adı"),
            ("ADI SOYADI", "Adı Soyadı"),
            ("İLGİLİ IŞIN", "İlgili Işın"),   # İ→i küçülür, I→ı; başta i→İ, ı→I
            ("ÇIĞ IŞIĞI", "Çığ Işığı"),
            ("İKİ-KAT A'BC", "İki-Kat A'Bc"),  # tire ve kesme parçaları korunur
            ("Örnek Sabit Ad", "Örnek Sabit Ad"),  # değişmeden kalır
        ]
        for ham, beklenen in ciftler:
            self.assertEqual(baslik_durumu(ham), beklenen)

    def test_au_birlesmesi(self):
        # Aynı kişinin BÜYÜK ve karışık yazımı aynı AU değerine inmeli.
        k1 = {"id": 1, "publicationYear": 2020,
              "authors": [{"name": "ADI SOYADI"}],
              "abstracts": [{"language": "TUR", "title": "K1"}]}
        k2 = {"id": 2, "publicationYear": 2021,
              "authors": [{"name": "Adı Soyadı"}],
              "abstracts": [{"language": "TUR", "title": "K2"}]}
        wos = donusturme.wos_belge([k1, k2], "ikisi", "TUR")
        self.assertEqual(wos.count("AU Soyadı, A"), 2)
        self.assertNotIn("SOYADI", wos)

    def test_ad_norm_kapali_ham_yazimi_korur(self):
        k = {"id": 1, "publicationYear": 2020,
             "authors": [{"name": "ADI SOYADI"}],
             "abstracts": [{"language": "TUR", "title": "K"}]}
        wos = donusturme.wos_belge([k], "ikisi", "TUR", ad_norm=False)
        self.assertIn("SOYADI", wos)

    def test_kimlik_birlestirme_degismez(self):
        # Normalizasyon yalnız yazımı değiştirir; ORCID'siz sayım anahtarı zaten
        # küçük-harf normalize olduğundan iki varyant tek yazar sayılır.
        r1 = {"authors": [{"name": "KISA ADI"}], "abstracts": []}
        r2 = {"authors": [{"name": "Kısa Adı"}], "abstracts": []}
        s = donusturme.sayimlar_hesapla([r1, r2])
        yazar = {r["deger"]: r["sayi"] for r in s if r["kategori"] == "yazar"}
        self.assertEqual(yazar.get("Kısa Adı"), 2)


class MukerrerTesti(unittest.TestCase):
    """Mükerrer aday raporu: normalize başlık + yıl grupları (yalnız rapor)."""

    def test_grup_bulma(self):
        k1 = {"id": 10, "publicationYear": 2020,
              "abstracts": [{"language": "TUR", "title": "Deprem ve Toplum: Bir İnceleme"}],
              "journal": {"name": "D1"}, "doi": "10.1/a"}
        k2 = {"id": 11, "publicationYear": 2020,
              "abstracts": [{"language": "TUR", "title": "DEPREM VE TOPLUM BİR İNCELEME"}],
              "journal": {"name": "D2"}}  # noktalama/büyük-küçük farkı → aynı grup
        k3 = {"id": 12, "publicationYear": 2021,
              "abstracts": [{"language": "TUR", "title": "Deprem ve Toplum: Bir İnceleme"}]}
        satirlar = donusturme.mukerrer_adaylar([k1, k2, k3])  # k3 yılı farklı → grup dışı
        self.assertEqual(len(satirlar), 2)
        self.assertEqual({s["id"] for s in satirlar}, {"10", "11"})
        self.assertEqual(len({s["grup"] for s in satirlar}), 1)

    def test_tekil_kayit_rapora_girmez(self):
        k = {"id": 1, "publicationYear": 2020,
             "abstracts": [{"language": "TUR", "title": "Benzersiz başlık"}]}
        self.assertEqual(donusturme.mukerrer_adaylar([k]), [])


class ImzaVeDogrulamaTesti(unittest.TestCase):
    """Filtreye duyarlı checkpoint imzası ve girdi doğrulama."""

    def test_imza_filtre_degisince_degisir(self):
        # Farklı filtre bayraklarıyla --devam eski rejim kayıtlarını sızdırmasın.
        temel = _ayar(terimler=["deprem"])
        self.assertNotEqual(cekme._imza(temel, ["deprem"]),
                            cekme._imza(_ayar(terimler=["deprem"], retracted_dahil=True), ["deprem"]))
        self.assertNotEqual(cekme._imza(temel, ["deprem"]),
                            cekme._imza(_ayar(terimler=["deprem"],
                                              yayin_turleri=["RESEARCH"]), ["deprem"]))
        self.assertNotEqual(cekme._imza(temel, ["deprem"]),
                            cekme._imza(_ayar(terimler=["deprem"], diller=["TUR"]), ["deprem"]))
        # Aynı ayarlar → aynı imza (dil sırasından bağımsız).
        self.assertEqual(cekme._imza(_ayar(terimler=["deprem"], diller=["TUR", "ENG"]), ["deprem"]),
                         cekme._imza(_ayar(terimler=["deprem"], diller=["ENG", "TUR"]), ["deprem"]))

    def test_gecersiz_dil_kodu_hata(self):
        # "--dil TUR deprem" gibi yutulan terim sessiz kalmasın.
        with self.assertRaises(Y.YapilandirmaHatasi):
            _ayar(terimler=["x"], diller=["TUR", "deprem"]).dogrula()

    def test_gecersiz_yayin_turu_hata(self):
        with self.assertRaises(Y.YapilandirmaHatasi):
            _ayar(terimler=["x"], yayin_turleri=["iklim değişikliği"]).dogrula()

    def test_bool_konfig_dizgisi_cevrilir(self):
        veri = Y.tip_normalize({"retracted_dahil": "false", "ad_normalizasyonu": "true"})
        self.assertIs(veri["retracted_dahil"], False)
        self.assertIs(veri["ad_normalizasyonu"], True)
        with self.assertRaises(Y.YapilandirmaHatasi):
            Y.tip_normalize({"retracted_dahil": "belki"})

    def test_kimliksiz_kayit_eslesmeyen_raporuna_girmez(self):
        kayit = {"references": [{"context": "Ham referans", "targetPublication": 0}]}
        self.assertEqual(donusturme.eslesmeyen_referanslar([kayit]), [])


class KaliteRaporuTesti(unittest.TestCase):
    def test_rapor_icerigi(self):
        kayitlar = [
            {"id": 1, "publicationYear": 2020, "language": "TUR", "doi": "10.1/x",
             "publicationType": "RESEARCH", "accessType": "OPEN",
             "authors": [{"name": "A B", "orcid": "0000-1"}],
             "abstracts": [{"language": "TUR", "abstract": "Özet", "keywords": ["k"]}],
             "references": [{"targetPublication": 0}]},
            {"id": 2, "publicationYear": 2021, "language": "ENG",
             "publicationType": "COMPILATION", "accessType": "CLOSED",
             "authors": [{"name": "C D"}],
             "abstracts": [{"language": "ENG"}], "references": []},
        ]
        rapor = donusturme.veri_kalite_raporu(kayitlar)
        self.assertIn("Kayıt sayısı: 2", rapor)
        self.assertIn("%50,0", rapor)                    # özet/AK/DOI/ORCID yüzdeleri
        self.assertIn("Sıfır-referanslı kayıt: 1", rapor)
        self.assertIn("RESEARCH", rapor)
        self.assertIn("2020–2024", rapor)                # yıl dilimi dökümü


class CrKanonikTesti(unittest.TestCase):
    """CR kanonikleştirme: eşleşmiş hedefler bit-özdeş, eşleşmeyenler en-iyi-çaba."""

    def test_ayni_hedefe_uc_bicim_ozdes_cr(self):
        hedef = {"id": 9, "publicationYear": 2018,
                 "authors": [{"name": "Ad Yazan"}],
                 "journal": {"name": "Toprak Dergisi"},
                 "abstracts": [{"language": "TUR", "title": "Hedef"}]}
        atif_yapanlar = [
            {"id": i, "publicationYear": 2020 + i,
             "abstracts": [{"language": "TUR", "title": f"K{i}"}],
             "references": [{"order": 1, "context": ctx, "targetPublication": 9}]}
            for i, ctx in enumerate([
                "Yazan, Ad, Toprak Bilimi, Beta, İstanbul, 2018.",
                "YAZAN A. (2018) Toprak bilimi üzerine",
                "• Yazan, A. Toprak Bilimi. 2018",
            ], start=1)
        ]
        kayitlar = [hedef] + atif_yapanlar
        wos = donusturme.wos_belge(kayitlar, "ikisi", "TUR")
        cr_satirlari = [s[3:] for s in wos.split("\n") if s.startswith("CR ")]
        atif_cr = [c for c in cr_satirlari if "TRDIZIN:9" in c]
        self.assertEqual(len(atif_cr), 3)
        self.assertEqual(len(set(atif_cr)), 1)  # bit-düzeyinde ÖZDEŞ
        self.assertEqual(atif_cr[0], "YAZAN A, 2018, TOPRAK DERGİSİ, DOI TRDIZIN:9")

    def test_kulliyat_disi_hedef_deterministik(self):
        # Hedef külliyatta yok; referans satırının yapısal alanlarından kurulur.
        k = {"id": 1, "publicationYear": 2021,
             "abstracts": [{"language": "TUR", "title": "K"}],
             "references": [{"order": 1, "context": "Herhangi bir metin 2016",
                             "targetPublication": 777,
                             "authors": [{"name": "Ad Yazan"}], "year": "2016"}]}
        harita = donusturme.kanonik_cr_haritasi([k])
        self.assertEqual(harita["777"], "YAZAN A, 2016, DOI TRDIZIN:777")

    def test_eslesmeyen_normalizasyon(self):
        # (i) virgüllü: "Soyad, Ad, ..." → SOYAD H, YYYY, kalan
        self.assertTrue(donusturme.cr_normallestir(
            "Yazan, Ad; İkinci, Konuk, Toprak Bilimi, Beta, İstanbul, 2017."
        ).startswith("YAZAN A, 2017, "))
        # (ii) "Soyad A" deseni + parantezli yıl
        self.assertTrue(donusturme.cr_normallestir(
            "Yazan A, İkinci B, Üçüncü C (2009) Su kullanımı ve çevre"
        ).startswith("YAZAN A, 2009, "))
        # (iii) madde imli satır öncü karakterden arınır
        self.assertTrue(donusturme.cr_normallestir(
            "• Yazan, Ad, Toprak Bilimi, 2018."
        ).startswith("YAZAN A, 2018, "))
        # (iv) yılsız satır dokunulmadan kalır
        yilsiz = "Yazan, Ad, Toprak Bilimi, Beta, İstanbul."
        self.assertEqual(donusturme.cr_normallestir(yilsiz), yilsiz)

    def test_yil_yinelenmez(self):
        # Başa yazılan yıl kalan metinden silinir (bir kez görünür).
        sonuc = donusturme.cr_normallestir("Yazan A, İkinci B (2009) Su kullanımı")
        self.assertEqual(sonuc.count("2009"), 1, sonuc)
        sonuc2 = donusturme.cr_normallestir("Yazan, Ad, Toprak Bilimi, Beta, 2017.")
        self.assertEqual(sonuc2.count("2017"), 1, sonuc2)
        # Kalandaki FARKLI yıl (kapsanan dönem vb.) korunur.
        sonuc3 = donusturme.cr_normallestir("Yazan, Ad, 1990-2000 dönemi verileri, 2017.")
        self.assertEqual(sonuc3.count("2017"), 1, sonuc3)
        self.assertIn("1990", sonuc3)

    def test_cr_istatistikleri(self):
        hedef = {"id": 5, "publicationYear": 2019, "authors": [{"name": "A B"}],
                 "journal": {"name": "D"}, "abstracts": []}
        k = {"id": 1, "publicationYear": 2021, "abstracts": [],
             "references": [
                 {"context": "x", "targetPublication": 5},
                 {"context": "Yazan A (2009) Bir çalışma", "targetPublication": 0},
                 {"context": "yılsız ve yazarsız metin", "targetPublication": 0},
                 {"context": "", "targetPublication": 0},  # boş → sayılmaz
             ]}
        s = donusturme.cr_istatistikleri([hedef, k])
        self.assertEqual(s, {"toplam": 3, "kanonik": 1, "normalize": 1, "dokunulmamis": 1})


class C1DuzeniTesti(unittest.TestCase):
    def test_yinelenen_sehir_eklenmez(self):
        yazar = {"name": "Ad Yazan",
                 "institutionName": ["Örnek Üniversitesi, Bilgi Bölümü, İstanbul, Türkiye"],
                 "institution": {"city": ["İSTANBUL"], "country": [""]}}
        satir = donusturme._yazar_kurum_satiri(yazar)
        self.assertTrue(satir.endswith("Türkiye"), satir)
        self.assertNotIn("İSTANBUL", satir)

    def test_normal_durumda_sehir_ulke_sonda(self):
        yazar = {"name": "Ad Yazan",
                 "institutionName": ["Örnek Üniversitesi"],
                 "institution": {"city": ["Ankara"], "country": ["Türkiye"]}}
        satir = donusturme._yazar_kurum_satiri(yazar)
        self.assertTrue(satir.endswith("Örnek Üniversitesi, Ankara, Türkiye"), satir)

    def test_ulkesiz_sehir_eklenmez(self):
        # Ülke verisi boşsa şehir de eklenmez (satır büyük-harf şehirle bitmesin;
        # şehir bilgisi ham JSON/CSV'de zaten korunur).
        yazar = {"name": "Ad Yazan",
                 "institutionName": ["Örnek Üniversitesi"],
                 "institution": {"city": ["ANKARA"], "country": [""]}}
        satir = donusturme._yazar_kurum_satiri(yazar)
        self.assertTrue(satir.endswith("Örnek Üniversitesi"), satir)
        self.assertNotIn("ANKARA", satir)

    def test_sozcuk_siniri_alt_dizgi_degil(self):
        # "Van" şehri "Vanadyum" kurumunda GEÇİYOR sayılmaz (sözcük sınırı).
        yazar = {"name": "Ad Yazan",
                 "institutionName": ["Vanadyum Enstitüsü"],
                 "institution": {"city": ["Van"], "country": ["Türkiye"]}}
        satir = donusturme._yazar_kurum_satiri(yazar)
        self.assertTrue(satir.endswith("Vanadyum Enstitüsü, Van, Türkiye"), satir)


class XlsxTesti(unittest.TestCase):
    """Standart kütüphaneyle üretilen .xlsx geçerli bir zip/OOXML olmalı."""

    def test_xlsx_gecerli_ve_okunabilir(self):
        import tempfile, zipfile
        from verikopru import cikti
        yol = Path(tempfile.mkdtemp()) / "t.xlsx"
        satirlar = [{"ad": "Zebra", "sayi": 3}, {"ad": "Aslan & Kaplan <x>", "sayi": 10},
                    {"ad": "  boşluklu  ", "sayi": ""}]
        cikti.xlsx_yaz(satirlar, ["ad", "sayi"], yol, genislikler={"ad": 30})
        self.assertTrue(zipfile.is_zipfile(yol))
        with zipfile.ZipFile(yol) as z:
            self.assertIsNone(z.testzip())  # bozuk üye yok
            adlar = set(z.namelist())
            for gerekli in ("[Content_Types].xml", "xl/workbook.xml",
                            "xl/worksheets/sheet1.xml", "xl/styles.xml"):
                self.assertIn(gerekli, adlar)
            sayfa = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn('state="frozen"', sayfa)          # başlık dondurulmuş
        self.assertIn("<autoFilter", sayfa)             # otomatik filtre
        self.assertIn("Aslan &amp; Kaplan &lt;x&gt;", sayfa)  # XML kaçışları
        self.assertIn('xml:space="preserve"', sayfa)    # baştaki/sondaki boşluk korunur
        self.assertIn("<v>10</v>", sayfa)               # sayı hücresi

    def test_sutun_adi(self):
        from verikopru.cikti import _sutun_adi
        self.assertEqual([_sutun_adi(i) for i in (0, 25, 26, 27)], ["A", "Z", "AA", "AB"])

    def test_nan_inf_bos_hucre(self):
        # NaN/Inf geçerli XSD sayısı değildir; boş hücreye çevrilmeli (Excel bozmasın).
        from verikopru.cikti import _xlsx_hucre
        for deger in (float("nan"), float("inf"), float("-inf")):
            self.assertEqual(_xlsx_hucre("A2", deger), '<c r="A2"/>')
        self.assertIn("<v>42</v>", _xlsx_hucre("A2", 42))

    def test_gecersiz_sayfa_adi_temizlenir(self):
        import tempfile, zipfile
        from verikopru import cikti
        yol = Path(tempfile.mkdtemp()) / "t.xlsx"
        cikti.xlsx_yaz([{"a": 1}], ["a"], yol, sayfa_adi="Ra*por[2024]/eski:çokuzunbiradxxxxxxxxxxxx")
        with zipfile.ZipFile(yol) as z:
            kitap = z.read("xl/workbook.xml").decode("utf-8")
        import re as _re
        ad = _re.search(r'name="([^"]*)"', kitap).group(1)
        self.assertLessEqual(len(ad), 31)
        self.assertFalse(any(ch in ad for ch in "\\/?*[]:"))


class TurkceSiraTesti(unittest.TestCase):
    def test_turkce_alfabe_sirasi(self):
        from verikopru.metin import turkce_sira_anahtari as k
        adlar = ["Ördek", "Adalet", "Çınar", "İyilik", "Işık", "Şahin", "iğne"]
        self.assertEqual(sorted(adlar, key=k),
                         ["Adalet", "Çınar", "Işık", "iğne", "İyilik", "Ördek", "Şahin"])

    def test_eleme_baslik_turkce_sirali(self):
        kayitlar = [
            {"id": 1, "publicationType": "OTHER",
             "abstracts": [{"language": "TUR", "title": "Zeytin", "keywords": ["kaya"]}]},
            {"id": 2, "publicationType": "OTHER",
             "abstracts": [{"language": "TUR", "title": "Çınar", "keywords": ["kaya"]}]},
            {"id": 3, "publicationType": "OTHER",
             "abstracts": [{"language": "TUR", "title": "Adalet", "keywords": ["kaya"]}]},
        ]
        s = donusturme.eleme_listesi(kayitlar, ["kaya"], "baslik+anahtar_kelime")
        self.assertEqual([r["baslik"] for r in s], ["Adalet", "Çınar", "Zeytin"])


class BeniokuTesti(unittest.TestCase):
    def test_benioku_uretimi_ve_icerik(self):
        import tempfile
        from verikopru import surec
        ay = _ayar(out_dir=Path(tempfile.mkdtemp()))
        yol = surec.cikti_aciklamasi_yaz(ay, "20990101", _SESSIZ)
        self.assertEqual(yol.name, "BENIOKU_ciktilar.txt")
        icerik = yol.read_text(encoding="utf-8")
        for beklenen in ("ATIF AĞI", "KALİTE / DENETİM RAPORLARI",
                         "ÖNERİLEN İKİ AŞAMALI İŞ AKIŞI",
                         "trdizin_gelen_atif_20990101.csv",
                         "cr_ayristirma_raporu_20990101.txt",
                         "eleme_listesi_20990101.xlsx",
                         "yazar_varyant_adaylari_20990101.csv"):
            self.assertIn(beklenen, icerik)

    def test_ek_not_basta_gorunur(self):
        import tempfile
        from verikopru import surec
        ay = _ayar(out_dir=Path(tempfile.mkdtemp()))
        yol = surec.cikti_aciklamasi_yaz(ay, "20990101", _SESSIZ,
                                         ek_not="BU KLASÖR temizlenmiş sürümdür.")
        icerik = yol.read_text(encoding="utf-8")
        self.assertIn(">>> BU KLASÖR temizlenmiş sürümdür.", icerik.split("ÖNERİLEN")[0])


class VaryantTesti(unittest.TestCase):
    def test_ascii_katlama_grubu(self):
        r1 = {"authors": [{"name": "Örnek Gol"}], "abstracts": []}
        r2 = {"authors": [{"name": "Örnek Göl", "orcid": "0000-1"}], "abstracts": []}
        r3 = {"authors": [{"name": "Başka Yazar"}], "abstracts": []}
        satirlar = donusturme.yazar_varyantlari([r1, r2, r3])
        self.assertEqual(len(satirlar), 1)
        self.assertEqual(satirlar[0]["katlanmis_anahtar"], "ornek gol")
        self.assertEqual(satirlar[0]["varyantlar"], "Örnek Gol; Örnek Göl")
        self.assertEqual(satirlar[0]["ORCID_var_mi"], "hayir; evet")

    def test_esanlamli_iskeleti_turkce_hedef(self):
        satirlar = donusturme.yazar_varyantlari([
            {"authors": [{"name": "Örnek Gol"}], "abstracts": []},
            {"authors": [{"name": "Örnek Göl"}], "abstracts": []},
        ])
        tez = donusturme.vosviewer_esanlamlilari(satirlar)
        self.assertIn("label\treplace by", tez)
        self.assertIn("gol, ö\tgöl, ö", tez)  # hedef Türkçe-karakterli biçim


class CrVaryantTesti(unittest.TestCase):
    """Aynı eserin atıf-biçimi varyantları aday olarak gruplanır (yalnız rapor)."""

    def _kayit(self, i, ctx):
        return {"id": i, "publicationYear": 2022,
                "abstracts": [{"language": "TUR", "title": f"K{i}"}],
                "references": [{"order": 1, "context": ctx, "targetPublication": 0}]}

    def test_ayni_eser_farkli_bicimler_gruplanir(self):
        kayitlar = [
            self._kayit(1, "Yazan, Ad, Toprak Bilimi Dersleri, İstanbul, 1992."),
            self._kayit(2, "Yazan, Ad, Toprak Bilimi Dersleri, Filiz Kitabevi, İstanbul, 1992."),
            self._kayit(3, "Yazan, Ad, Toprak Bilimi Dersleri. İstanbul: Filiz Kitabevi, 1992."),
            # Aynı yazar+yıl ama FARKLI eser → gruba girmemeli.
            self._kayit(4, "Yazan, Ad, Kırsal Kalkınma ve Göç, Ankara, 1992."),
        ]
        satirlar = donusturme.cr_varyantlari(kayitlar)
        self.assertEqual(len({s["grup"] for s in satirlar}), 1)
        self.assertEqual(len(satirlar), 3)  # yalnız üç biçim; farklı eser dışarıda
        self.assertTrue(all("TOPRAK" in s["cr"].upper() or "Toprak" in s["cr"]
                            for s in satirlar))
        # Önerilen hedef en çok atıf alan (eşitlikte deterministik) üyedir.
        self.assertEqual(len({s["onerilen_hedef"] for s in satirlar}), 1)

    def test_kanonik_uye_hedef_olur(self):
        hedef = {"id": 9, "publicationYear": 1992, "authors": [{"name": "Ad Yazan"}],
                 "journal": {"name": "Toprak Bilimi Dersleri"}, "abstracts": []}
        kayitlar = [hedef,
                    self._kayit(1, "Yazan, Ad, Toprak Bilimi Dersleri, İstanbul, 1992."),
                    {"id": 2, "publicationYear": 2022, "abstracts": [],
                     "references": [{"order": 1, "context": "x", "targetPublication": 9}]}]
        satirlar = donusturme.cr_varyantlari(kayitlar)
        self.assertTrue(satirlar)
        self.assertIn("TRDIZIN:9", satirlar[0]["onerilen_hedef"])

    def test_kaynak_esanlamli_iskeleti(self):
        kayitlar = [
            self._kayit(1, "Yazan, Ad, Toprak Bilimi Dersleri, İstanbul, 1992."),
            self._kayit(2, "Yazan, Ad, Toprak Bilimi Dersleri, Filiz Kitabevi, 1992."),
        ]
        satirlar = donusturme.cr_varyantlari(kayitlar)
        tez = donusturme.vosviewer_kaynak_esanlamlilari(satirlar)
        self.assertIn("label\treplace by", tez)
        self.assertEqual(tez.count("\t"), 2)  # başlık + tek yönlendirme satırı
        self.assertEqual(tez, tez.lower())  # etiketler küçük harf


class OtomatikBirlestirmeTesti(unittest.TestCase):
    """İsteğe bağlı otomatik birleştirme: yazar (ASCII-katlama) + CR (sıkı kural)."""

    def test_yazar_birlestir_kopyalarda(self):
        k1 = {"id": 1, "authors": [{"name": "Örnek Gol"}], "abstracts": []}
        k2 = {"id": 2, "authors": [{"name": "Örnek Göl"}], "abstracts": []}
        yeni, birlesen = donusturme.yazar_birlestir([k1, k2])
        self.assertEqual(birlesen, 1)
        adlar = {y["name"] for k in yeni for y in k["authors"]}
        self.assertEqual(adlar, {"Örnek Göl"})  # hedef: Türkçe-karakterli biçim
        self.assertEqual(k1["authors"][0]["name"], "Örnek Gol")  # HAM veri değişmedi

    def test_yazar_birlestir_sayimlara_yansir(self):
        k1 = {"id": 1, "authors": [{"name": "Örnek Gol"}], "abstracts": []}
        k2 = {"id": 2, "authors": [{"name": "Örnek Göl"}], "abstracts": []}
        yeni, _ = donusturme.yazar_birlestir([k1, k2])
        s = donusturme.sayimlar_hesapla(yeni)
        yazar = {r["deger"]: r["sayi"] for r in s if r["kategori"] == "yazar"}
        self.assertEqual(yazar.get("Örnek Göl"), 2)

    def test_varsayilan_kapali(self):
        a = Y.Ayarlar()
        self.assertFalse(a.yazar_varyant_birlestir)
        self.assertEqual(a.haric_idler, [])


class VeriKatmaniDegismezTesti(unittest.TestCase):
    """CR'da yeniden yazım YOK: her referans kendi biçimiyle veri dosyasında durur."""

    def _kayit(self, i, ctx):
        return {"id": i, "publicationYear": 2022,
                "abstracts": [{"language": "TUR", "title": f"K{i}"}],
                "references": [{"context": ctx, "targetPublication": 0}]}

    def test_ayni_yazar_yil_farkli_eserler_ayri_kalir(self):
        kayitlar = [
            self._kayit(1, "Yazan, Ad, Toprak Bilimine Giriş, 10. Bası, İstanbul, 2017."),
            self._kayit(2, "Yazan, Ad, Toprak Bilimine Giriş, Beta Yayınevi, İstanbul, 2017."),
            self._kayit(3, "Yazan, Ad, Sulara Karşı Yapılar, 4. Bası, Beta, 2017."),
            self._kayit(4, "Yazan, Ad, Sulara Karşı Yapılar, Beta Yayınevi, 2017."),
        ]
        wos = donusturme.wos_belge(kayitlar, "ikisi", "TUR")
        cr = [s[3:] for s in wos.split("\n") if s.startswith("CR ")]
        # WoS'ta DÖRT biçim de kendi hâliyle durur (yeniden yazım yok).
        self.assertEqual(len(set(cr)), 4)
        self.assertTrue(any("Toprak" in c for c in cr))
        self.assertTrue(any("Sulara" in c for c in cr))
        # Rapor iki AYRI grup verir; iki eser tek gruba inmez.
        rapor = donusturme.cr_varyantlari(kayitlar)
        gruplar = {}
        for s in rapor:
            gruplar.setdefault(s["grup"], []).append(s["cr"])
        self.assertEqual(len(gruplar), 2)
        for uyeler in gruplar.values():
            icerik = " ".join(uyeler)
            self.assertFalse("Toprak" in icerik and "Sulara" in icerik)

    def test_uc_stil_varyanti_wosta_ayri_iskelette_tek_grup(self):
        kayitlar = [
            self._kayit(1, "Yazan, Ad, Toprak Bilimi Dersleri, İstanbul, 1992."),
            self._kayit(2, "Yazan, Ad, Toprak Bilimi Dersleri, Filiz Kitabevi, İstanbul, 1992."),
            self._kayit(3, "YAZAN A. (1992) Toprak Bilimi Dersleri. İstanbul: Filiz Kitabevi"),
        ]
        wos = donusturme.wos_belge(kayitlar, "ikisi", "TUR")
        cr = [s[3:] for s in wos.split("\n") if s.startswith("CR ")]
        self.assertEqual(len(set(cr)), 3)  # üçü de kendi normalize hâliyle AYRI
        rapor = donusturme.cr_varyantlari(kayitlar)
        self.assertEqual(len({s["grup"] for s in rapor}), 1)
        # Hedef en eksiksiz dizgedir (en çok belirteç taşıyan biçim).
        hedef = rapor[0]["onerilen_hedef"]
        self.assertIn("Filiz", hedef)
        tez = donusturme.vosviewer_kaynak_esanlamlilari(rapor)
        self.assertEqual(tez.count("\t"), 3)  # başlık + 2 yönlendirme

    def test_cilt_isaretli_varyant_gruba_girmez(self):
        kayitlar = [
            self._kayit(1, "Yazan, Ad, Toprak Bilimi Dersleri, C. 5, İstanbul, 1992."),
            self._kayit(2, "Yazan, Ad, Toprak Bilimi Dersleri, Cilt 6, İstanbul, 1992."),
            self._kayit(3, "Yazan, Ad, Toprak Bilimi Dersleri, İstanbul, 1992."),
        ]
        rapor = donusturme.cr_varyantlari(kayitlar)
        self.assertEqual(rapor, [])  # ciltliler ayrı tutulur; tek üye grup olmaz

    def test_baslik_kirpilmaz(self):
        uzun = "Çok uzun bir başlık " + "sözcük " * 25  # ~190 karakter
        sonuc = donusturme.cr_normallestir(f"Yazan, Ad, {uzun}, 2017.")
        self.assertIn("sözcük sözcük", sonuc)
        self.assertGreater(len(sonuc), 150)  # 100-karakter kırpması yok


class IkiAsamaTesti(unittest.TestCase):
    """İki aşamalı iş akışı: eleme listesi, mükerrer önerisi, temiz-sürüm etiketi."""

    def test_eleme_listesi_tam_ve_turev(self):
        kayitlar = [
            {"id": 1, "publicationYear": 2022, "journal": {"name": "D1"},
             "abstracts": [{"language": "TUR", "title": "Kaya düşmesi olayları",
                            "keywords": ["kaya"]}]},
            {"id": 2, "publicationYear": 2023, "journal": {"name": "D2"},
             "abstracts": [{"language": "TUR", "title": "Kayaç türleri üzerine",
                            "keywords": ["jeoloji"]}]},
        ]
        satirlar = donusturme.eleme_listesi(kayitlar, ["kaya"], "baslik+anahtar_kelime")
        self.assertEqual(len(satirlar), 2)
        # Eşleşme türü sınıflaması (Excel'de filtrelenebilir sütun): türev vs tam.
        sat = {r["id"]: r for r in satirlar}
        self.assertEqual(sat["2"]["eslesme_turu"], "turev")   # "kayaç" — türev
        self.assertIn("kayaç", sat["2"]["eslesen_sozcukler"])
        self.assertEqual(sat["1"]["eslesme_turu"], "tam-sozcuk")  # "kaya" tam sözcük
        self.assertIn("baslik", sat["1"]["eslesme_alanlari"])
        self.assertEqual(sat["1"]["karar"], "")  # araştırmacı için boş sütun

    def test_eleme_sirala_tur_ve_baslik(self):
        kayitlar = [
            {"id": 1, "publicationYear": 2020, "publicationType": "RESEARCH",
             "abstracts": [{"language": "TUR", "title": "Zebra", "keywords": ["kaya"]}]},
            {"id": 2, "publicationYear": 2021, "publicationType": "OTHER",
             "abstracts": [{"language": "TUR", "title": "Aslan", "keywords": ["kaya"]}]},
            {"id": 3, "publicationYear": 2021, "publicationType": "RESEARCH",
             "abstracts": [{"language": "TUR", "title": "Antilop", "keywords": ["kaya"]}]},
        ]
        s = donusturme.eleme_listesi(kayitlar, ["kaya"], "baslik+anahtar_kelime")
        # OTHER (elenmesi muhtemel) üstte; RESEARCH altta, içinde başlık alfabetik.
        self.assertEqual([r["id"] for r in s], ["2", "3", "1"])
        self.assertEqual(s[0]["yayin_turu"], "Diğer")

    def test_eleme_mukerrer_sutunlari(self):
        kayitlar = [
            {"id": 10, "publicationYear": 2020, "publicationType": "RESEARCH", "doi": "10.1/a",
             "references": [{"targetPublication": 0, "context": "r"}],
             "abstracts": [{"language": "TUR", "title": "Aynı Başlık", "keywords": ["kaya"]}]},
            {"id": 11, "publicationYear": 2020, "publicationType": "RESEARCH",
             "abstracts": [{"language": "TUR", "title": "AYNI BAŞLIK", "keywords": ["kaya"]}]},
        ]
        s = donusturme.eleme_listesi(kayitlar, ["kaya"], "baslik+anahtar_kelime")
        oneri = {r["id"]: (r["mukerrer_grup"], r["mukerrer_onerisi"]) for r in s}
        self.assertEqual(oneri["10"][0], oneri["11"][0])   # aynı grup
        self.assertEqual(oneri["10"][1], "")               # DOI'li tutulur
        self.assertEqual(oneri["11"][1], "evet")           # diğeri dışlama adayı

    def test_eleme_cok_kelimeli_terim(self):
        kayitlar = [
            {"id": 1, "publicationYear": 2022, "journal": {"name": "D"},
             "abstracts": [{"language": "TUR",
                            "title": "İklim değişikliği ve tarım", "keywords": []}]},
        ]
        satirlar = donusturme.eleme_listesi(kayitlar, ["iklim değişikliği"],
                                            "baslik+anahtar_kelime")
        self.assertEqual(satirlar[0]["eslesme_turu"], "tam-sozcuk")
        self.assertIn("iklim değişikliği", satirlar[0]["eslesen_sozcukler"])

    def test_mukerrer_haric_onerisi(self):
        k1 = {"id": 10, "publicationYear": 2020, "doi": "10.1/a",
              "references": [{"targetPublication": 0, "context": "r"}],
              "abstracts": [{"language": "TUR", "title": "Aynı Başlık"}]}
        k2 = {"id": 11, "publicationYear": 2020,
              "abstracts": [{"language": "TUR", "title": "AYNI BAŞLIK"}]}
        satirlar = donusturme.mukerrer_adaylar([k1, k2])
        oneri = {s["id"]: s["haric_onerisi"] for s in satirlar}
        self.assertEqual(oneri["10"], "")      # DOI'li + referanslı olan tutulur
        self.assertEqual(oneri["11"], "evet")  # diğeri dışlama ADAYI

    def test_donustur_etiketi(self):
        self.assertEqual(servis.donustur_etiketi(Path("trdizin_ham_20250115.json"), True),
                         "temiz-20250115")
        self.assertEqual(servis.donustur_etiketi(Path("trdizin_ham_20250115.json"), False),
                         "donustur-20250115")
        self.assertEqual(servis.donustur_etiketi(Path("veri.json"), True), "temiz")
        # Yeniden adlandırılmış dosyada standart desen öncelikli (ilk 8 hane değil).
        self.assertEqual(
            servis.donustur_etiketi(Path("analiz_20240101 trdizin_ham_20250116.json"), True),
            "temiz-20250116")


class HaricIdTesti(unittest.TestCase):
    """--haric-id: dışlanan kimlikler tüm çıktılardan ve kenarlardan düşer."""

    def _kayitlar(self):
        recs = []
        for i in range(1, 6):
            recs.append({
                "id": i, "publicationYear": 2020 + i,
                "publicationType": "RESEARCH", "language": "TUR",
                "authors": [{"name": f"Yazar {i}"}],
                "abstracts": [{"language": "TUR", "title": f"Deprem çalışması {i}"}],
                "references": [{"context": f"Ref {i}", "targetPublication": (i % 5) + 1}],
                "citedReferences": [{"sourceId": ((i + 1) % 5) + 1}],
            })
        return recs

    def test_filtre_ve_sayim(self):
        ay = _ayar(haric_idler=["2", "4"])
        filt, sayim = filtreleme.uygula(self._kayitlar(), ay, _SESSIZ)
        self.assertEqual([k["id"] for k in filt], [1, 3, 5])
        self.assertEqual(sayim["haric_id"], 2)
        adim_top = sum(sayim[a] for a in filtreleme.FILTRE_ADIMLARI)
        self.assertEqual(sayim["baslangic"], sayim["kalan"] + adim_top)  # aritmetik kapanır

    def test_kenarlarda_gorunmez(self):
        ay = _ayar(haric_idler=["2", "4"])
        filt, _ = filtreleme.uygula(self._kayitlar(), ay, _SESSIZ)
        haric = frozenset(ay.haric_idler)
        kenarlar = donusturme.atif_kenarlari(filt, haric)
        gelen = donusturme.gelen_atiflar(filt, haric)
        for k in kenarlar:
            self.assertNotIn(k["kaynak_id"], haric)
            self.assertNotIn(k["hedef_id"], haric)
        for g in gelen:
            self.assertNotIn(g["atif_yapan_id"], haric)
            self.assertNotIn(g["atif_alan_id"], haric)

    def test_dosya_okuma_yorum_ve_bos_satir(self):
        import tempfile
        from verikopru import cli
        yol = Path(tempfile.mkdtemp()) / "haric.txt"
        yol.write_text("# mükerrer kararları\n12345\n\n67890  # ikiz kayıt\n", encoding="utf-8")
        self.assertEqual(cli._haric_idleri_oku(yol), ["12345", "67890"])
        with self.assertRaises(Y.YapilandirmaHatasi):
            cli._haric_idleri_oku(yol.parent / "yok.txt")

    def test_dosya_okuma_bom_ve_crlf(self):
        # Windows düzenleyicileri: baştaki BOM ve CRLF satır sonları sorun çıkarmasın.
        import tempfile
        from verikopru import cli
        yol = Path(tempfile.mkdtemp()) / "haric_bom.txt"
        yol.write_bytes("12345\r\n67890\r\n".encode("utf-8-sig"))
        self.assertEqual(cli._haric_idleri_oku(yol), ["12345", "67890"])

    def test_imza_haric_ile_degisir(self):
        self.assertNotEqual(
            cekme._imza(_ayar(terimler=["deprem"]), ["deprem"]),
            cekme._imza(_ayar(terimler=["deprem"], haric_idler=["7"]), ["deprem"]),
        )


class MuhasebeVeConfigTesti(unittest.TestCase):
    def test_referans_muhasebesi_kapanir(self):
        k = {"id": 1, "references": [
            {"context": "x", "targetPublication": 5},
            {"context": "ham metin", "targetPublication": 0},
            {"context": "  ", "targetPublication": 0},
        ]}
        m = donusturme.referans_muhasebesi([k])
        self.assertEqual(m, {"toplam": 3, "eslesen": 1, "eslesmeyen": 1, "atlanan_bos": 1})
        self.assertEqual(m["toplam"], m["eslesen"] + m["eslesmeyen"] + m["atlanan_bos"])

    def test_yapilandirma_gecersiz_kilma_izlenir(self):
        import tempfile
        from verikopru import cli
        cfg = Path(tempfile.mkdtemp()) / "kulliyat.json"
        cfg.write_text(json.dumps({"terimler": ["deprem"], "yil_min": 2015,
                                   "diller": ["TUR", "ENG"]}), encoding="utf-8")
        ana = cli.ayristirici_olustur()
        args = ana.parse_args(["cek", "--yapilandirma", str(cfg), "--yil-min", "2020"])
        ayarlar = cli._ayarlar_olustur(args)
        self.assertEqual(ayarlar.yil_min, 2020)
        self.assertEqual(ayarlar.diller, ["TUR", "ENG"])  # dosyadan geldi
        self.assertEqual(getattr(ayarlar, "_config_yolu", None), str(cfg))
        self.assertTrue(any("yil_min" in s for s in ayarlar._gecersiz_kilmalar))


if __name__ == "__main__":
    unittest.main(verbosity=2)
