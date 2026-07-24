"""Çekme (harvest) aşaması.

API'den veriyi sayfalayarak toplar, ``id`` ile tekilleştirir, istemci-tarafı
filtreleri uygular ve (istenirse) tekil-kayıt uç noktasından referansları ekler.
Uzun çekimlerin kesintiye dayanması için isteğe bağlı bir denetim noktası
(checkpoint) dosyası tutulur.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import filtreleme
from .api import TrDizinIstemci
from .metin import ic_alan, ilk_dolu, listeye_cevir, metni_al, normallestir
from .yapilandirma import Ayarlar

# Büyük çekimlerde denetim noktası iki dosyaya bölünür:
#  - Kabul edilen (filtreden geçen) kayıtlar, geldikçe bir JSONL dosyasına EKLENİR
#    (her satır bir kayıt). Ekleme O(1) olduğundan sayfa başına maliyet sabit kalır
#    ve elenen kayıtların gövdeleri bellekte hiç birikmez (yalnızca id'leri tutulur).
#  - İlerleme üst-verisi (imza, tamamlanan sayfalar, sayımlar, fasetler) küçük bir
#    JSON dosyasına her sayfadan sonra atomik olarak yazılır; kesintide en çok bir
#    sayfa yeniden çekilir.


class IptalEdildi(RuntimeError):
    """Çekme, dışarıdan (örn. arayüzden) iptal edildiğinde yükseltilir."""


@dataclass
class CekmeSonucu:
    """Bir çekme çalıştırmasının ürünleri."""

    kayitlar: List[Dict[str, Any]]  # filtre sonrası nihai kayıtlar (referanslar eklenmiş olabilir)
    cekilen_benzersiz: int  # filtre öncesi benzersiz kayıt sayısı
    aggregations: Dict[str, Any] = field(default_factory=dict)
    sayimlar: Dict[str, int] = field(default_factory=dict)
    toplam_bildirilen: Optional[int] = None  # tek sorguluysa sunucunun bildirdiği toplam
    sorgu_toplamlari: Dict[str, Optional[int]] = field(default_factory=dict)  # sorgu -> toplam
    sorgular: List[str] = field(default_factory=list)
    cekilen_sayfa: int = 0


def _sorgu_dizgileri(ayarlar: Ayarlar) -> List[str]:
    """Çekim için API'ye gönderilecek ``q`` dizgilerini üretir.

    İstemci yönteminde VEYA + birden çok terim varsa, geniş geri çağırma için her
    terim ayrı sorgu olarak çekilir; kesin VE/VEYA + alan kapsamı kararı
    istemci-tarafı filtrelemede verilir.
    """
    terimler = [t.strip() for t in ayarlar.terimler if metni_al(t)]
    if not terimler:
        return [""]
    # Çok terim + VEYA: sunucu boole 'OR' desteklemediğinden (canlı doğrulandı —
    # "a OR b" birleşim değil kesişim/AND döndürüyor), her terim AYRI çekilir ve
    # sonradan id ile birleştirilip tekilleştirilir. Yinelenen terimler elenir.
    if ayarlar.mantik == "VEYA" and len(terimler) > 1:
        return list(dict.fromkeys(terimler))
    # VE ya da tek terim: tek sorgu (sunucu varsayılan operatörü zaten AND).
    return [" ".join(terimler)]


def _imza(ayarlar: Ayarlar, sorgular: List[str]) -> str:
    """Checkpoint'in aynı çekime ait olduğunu doğrulamak için parametre imzası.

    Kayıtlar geldikçe süzüldüğünden denetim noktası SÜZÜLMÜŞ kayıtları içerir;
    bu yüzden imza, külliyatı belirleyen TÜM istemci filtrelerini de kapsar.
    Aksi hâlde farklı filtre bayraklarıyla ``--devam``, eski rejimle kabul
    edilmiş kayıtları yeni külliyata sessizce sızdırırdı. Filtre değişince imza
    uyuşmaz ve çekim (uyarıyla) sıfırdan başlar — güvenli davranış budur.
    """
    veri = {
        "sorgular": sorgular,
        "sirala": ayarlar.sirala,
        "limit": ayarlar.limit,
        "fasetler": ayarlar.fasetler,
        "filtreler": {
            "terimler": [str(t) for t in ayarlar.terimler],
            "mantik": ayarlar.mantik,
            "kapsam": ayarlar.alan_kapsami,
            "yil_min": ayarlar.yil_min,
            "yil_max": ayarlar.yil_max,
            "diller": sorted(str(d).upper() for d in ayarlar.diller),
            "erisim": ayarlar.erisim,
            "turler": sorted(str(t) for t in ayarlar.turler),
            "yayin_turleri": sorted(
                str(t).upper() for t in getattr(ayarlar, "yayin_turleri", [])
            ),
            "retracted_dahil": bool(getattr(ayarlar, "retracted_dahil", False)),
            "haric_idler": sorted(str(i) for i in getattr(ayarlar, "haric_idler", [])),
        },
    }
    ham = json.dumps(veri, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(ham.encode("utf-8")).hexdigest()[:16]


def _jsonl_yolu(ilerleme_yolu: Path) -> Path:
    """İlerleme JSON'unun yanında, kabul edilen kayıtların akıtıldığı JSONL yolu."""
    return ilerleme_yolu.with_name(".checkpoint_kayitlar.jsonl")


def temizle(checkpoint_yolu: Optional[Path]) -> None:
    """Çekme başarıyla bittiğinde denetim noktası dosyalarını (json + jsonl) siler."""
    if checkpoint_yolu is None:
        return
    for yol in (checkpoint_yolu, _jsonl_yolu(checkpoint_yolu)):
        try:
            yol.unlink(missing_ok=True)
        except OSError:
            pass


def _ilerleme_yaz(yol: Path, veri: Dict[str, Any]) -> None:
    """Küçük ilerleme üst-verisini atomik olarak diske yazar (kayıt gövdeleri JSONL'de).

    Yalnızca imza, tamamlanan sayfalar, eleme sayımları ve faset özetleri tutulduğundan
    dosya küçüktür; bu yüzden her sayfadan sonra yazmak ucuzdur.
    """
    yol.parent.mkdir(parents=True, exist_ok=True)
    gecici = yol.with_suffix(yol.suffix + ".gecici")
    with gecici.open("w", encoding="utf-8") as hedef:
        json.dump(veri, hedef, ensure_ascii=False)
    gecici.replace(yol)  # atomik değiştirme


def _ilerleme_yukle(yol: Path, imza: str, gunlukcu: logging.Logger) -> Optional[Dict[str, Any]]:
    """Varsa ve imza eşleşiyorsa ilerleme üst-verisini yükler."""
    if not yol.exists():
        return None
    try:
        with yol.open("r", encoding="utf-8") as kaynak:
            veri = json.load(kaynak)
    except (json.JSONDecodeError, OSError) as hata:
        gunlukcu.warning("Denetim noktası okunamadı (%s); sıfırdan başlanıyor.", hata)
        return None
    if veri.get("imza") != imza:
        gunlukcu.warning("Denetim noktası imzası uyuşmuyor; sıfırdan başlanıyor.")
        return None
    return veri


def _kabul_jsonl_yaz(yol: Path, kayitlar: List[Dict[str, Any]]) -> None:
    """Kabul edilen kayıtları JSONL dosyasına EKLER (her kayıt bir satır)."""
    if not kayitlar:
        return
    yol.parent.mkdir(parents=True, exist_ok=True)
    with yol.open("a", encoding="utf-8") as hedef:
        for kayit in kayitlar:
            hedef.write(json.dumps(kayit, ensure_ascii=False))
            hedef.write("\n")


def _kabul_jsonl_oku(
    yol: Path, gunlukcu: Optional[logging.Logger] = None
) -> Tuple[List[Dict[str, Any]], set]:
    """JSONL'den kabul edilen kayıtları okur; ``id`` ile tekilleştirir.

    Kesinti sonrası devam halinde, son ilerleme yazımıyla çökme arasındaki bir
    sayfa yeniden çekilip JSONL'e ikinci kez eklenmiş olabilir; bu yüzden okuma
    sırasında :func:`_kayit_kimligi` ile tekilleştirilir (ilk görülen tutulur).
    Döndürür: ``(kabul_listesi, gorulen_id_kumesi)``.

    Gözlemlenebilirlik: tek bir yarım yazılmış son satır (çökmenin normal artığı)
    sessizce atlanır; BİRDEN ÇOK bozuk satır gerçek bir bütünlük şüphesi
    olduğundan ``gunlukcu`` verilmişse uyarı yazılır. Dosya var ama okunamıyorsa
    (OSError) sessizce veri kaybetmek yerine açıkça uyarılır.
    """
    kabul: List[Dict[str, Any]] = []
    gorulen: set = set()
    if not yol.exists():
        return kabul, gorulen
    atlanan = 0  # bozuk/dict-olmayan satır sayısı
    try:
        with yol.open("r", encoding="utf-8") as kaynak:
            for satir in kaynak:
                satir = satir.strip()
                if not satir:
                    continue
                try:
                    kayit = json.loads(satir)
                except json.JSONDecodeError:
                    atlanan += 1
                    continue  # yarım yazılmış / bozuk satır
                if not isinstance(kayit, dict):
                    atlanan += 1
                    continue
                kimlik = _kayit_kimligi(kayit)
                if kimlik in gorulen:
                    continue  # çökme-yeniden-ekleme yinelemesi
                gorulen.add(kimlik)
                kabul.append(kayit)
    except OSError as hata:
        if gunlukcu is not None:
            gunlukcu.warning(
                "Denetim noktası kayıt dosyası okunamadı (%s); kabul edilen kayıtlar "
                "yüklenemedi, devam EKSİK olabilir. Sıfırdan çalıştırmayı düşünün.", hata,
            )
        return [], set()
    if gunlukcu is not None and atlanan > 1:
        gunlukcu.warning(
            "Denetim noktasında %d bozuk/eksik satır atlandı; veri bütünlüğünü "
            "doğrulayın (tek yarım satır normaldir, fazlası şüphelidir).", atlanan,
        )
    return kabul, gorulen


def _kayit_kimligi(kayit: Dict[str, Any]) -> str:
    """Kayıt için tekilleştirme anahtarı üretir.

    ``id``/``_id`` varsa onu kullanır. Yoksa başlık + yazarlar + yıldan kararlı
    bir içerik karması üretir; böylece id'siz aynı kayıt sayfalar arasında da
    tekilleştirilir.
    """
    kimlik = metni_al(ilk_dolu(kayit.get("id"), kayit.get("_id")))
    if kimlik:
        return kimlik
    basliklar = [ic_alan(o, "title") for o in listeye_cevir(kayit.get("abstracts"))]
    yazarlar = [ic_alan(y, "name") for y in listeye_cevir(kayit.get("authors"))]
    imza_metni = "|".join(
        [
            normallestir(" ".join(metni_al(b) for b in basliklar)),
            normallestir(" ".join(metni_al(y) for y in yazarlar)),
            metni_al(kayit.get("publicationYear")),
        ]
    )
    return "_icerik_" + hashlib.sha256(imza_metni.encode("utf-8")).hexdigest()[:16]


def _bucket_oku(govde: Any) -> List[Dict[str, Any]]:
    """Bir faset bloğundan bucket listesini çıkarır (.buckets ya da .values.buckets)."""
    if not isinstance(govde, dict):
        return []
    if isinstance(govde.get("buckets"), list):
        return govde["buckets"]
    ic = govde.get("values")
    if isinstance(ic, dict) and isinstance(ic.get("buckets"), list):
        return ic["buckets"]
    return []


def _aggregations_birlestir(agg_listesi: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Birden çok sorgunun faset sayımlarını anahtar bazında toplayarak birleştirir.

    Çıktı, her faset için ``{"buckets": [{"key", "doc_count"}]}`` biçiminde
    normalize edilir (doc_count'a göre azalan sıralı). Tek sorguda sonuç,
    yeniden sıralanmış aynı sayımlardır.
    """
    birikim: Dict[str, Dict[Any, int]] = {}
    for agg in agg_listesi:
        if not isinstance(agg, dict):
            continue
        for faset, govde in agg.items():
            hedef = birikim.setdefault(faset, {})
            for bucket in _bucket_oku(govde):
                if not isinstance(bucket, dict):
                    continue
                anahtar = bucket.get("key")
                if anahtar is None:
                    continue
                sayi = bucket.get("doc_count")
                hedef[anahtar] = hedef.get(anahtar, 0) + (sayi if isinstance(sayi, int) else 0)
    cikti: Dict[str, Any] = {}
    for faset, sayimlar in birikim.items():
        sirali = sorted(sayimlar.items(), key=lambda kv: kv[1], reverse=True)
        cikti[faset] = {"buckets": [{"key": k, "doc_count": v} for k, v in sirali]}
    return cikti


def _referanslari_ekle(
    istemci: TrDizinIstemci,
    kayitlar: List[Dict[str, Any]],
    gunlukcu: logging.Logger,
    iptal_mi=None,
) -> None:
    """Her kayıt için tekil-kayıt uç noktasından referansları yeniler (yerinde).

    Arama kayıtları zaten ``references`` içerdiğinden bu adım çoğunlukla aynı
    veriyi getirir; yalnızca arama listesinin eksik olabileceği durumlarda
    tamamlama amaçlıdır ve yavaştır (kayıt başına bir istek).
    """
    toplam = len(kayitlar)
    gunlukcu.info("Referanslar tekil-kayıt uç noktasından yenileniyor (%d kayıt; yavaştır)...", toplam)
    for sira, kayit in enumerate(kayitlar, start=1):
        if iptal_mi is not None and iptal_mi():
            raise IptalEdildi("Referans çekme kullanıcı tarafından iptal edildi.")
        kimlik = metni_al(ilk_dolu(kayit.get("id"), kayit.get("_id")))
        if not kimlik:
            continue
        tam = istemci.kayit(kimlik)
        if tam is None:
            gunlukcu.warning("  Kayıt %s için tam kayıt alınamadı; atlanıyor.", kimlik)
            continue
        kayit["references"] = tam.get("references") or []
        kayit["citedReferences"] = tam.get("citedReferences") or []
        if sira % 25 == 0 or sira == toplam:
            gunlukcu.info("  Referans ilerlemesi: %d/%d", sira, toplam)


def calistir(
    ayarlar: Ayarlar,
    istemci: TrDizinIstemci,
    gunlukcu: logging.Logger,
    checkpoint_yolu: Optional[Path] = None,
    devam: bool = False,
    iptal_olayi: Optional["object"] = None,
) -> CekmeSonucu:
    """Çekme aşamasını yürütür ve :class:`CekmeSonucu` döndürür.

    ``iptal_olayi`` verilirse (``is_set()`` olan bir nesne, ör. ``threading.Event``),
    her sayfa/kayıt öncesi kontrol edilir; ayarlandığında çekme nazikçe durur ve
    :class:`IptalEdildi` yükseltilir (denetim noktası korunur, sonradan ``--devam``).
    """

    def _iptal_mi() -> bool:
        return iptal_olayi is not None and iptal_olayi.is_set()
    sorgular = _sorgu_dizgileri(ayarlar)
    imza = _imza(ayarlar, sorgular)

    ilerleme_yolu = checkpoint_yolu
    jsonl_yolu = _jsonl_yolu(checkpoint_yolu) if checkpoint_yolu is not None else None

    # Filtre-geldikçe modeli: ham kayıtlar bellekte BİRİKTİRİLMEZ. Her kayıt
    # geldiğinde id ile tekilleştirilir ve hemen süzülür; yalnızca KABUL edilenlerin
    # gövdeleri bellekte (kabul) ve diskte (JSONL) tutulur, elenenlerin yalnızca
    # id'si (gorulen) tutulur. Böylece bellek, süzülmüş külliyat boyutuyla sınırlıdır.
    kabul: List[Dict[str, Any]] = []  # filtreden geçen kayıtlar (geliş sırasıyla)
    gorulen: set = set()  # görülen tüm benzersiz ham id'ler (tekilleştirme)
    sayim: Dict[str, int] = filtreleme.bos_sayimlar(0)  # artımlı eleme sayımları
    tamamlanan: Dict[str, int] = {}  # sorgu_indeksi(str) -> tamamlanan son sayfa
    tum_aggregations: List[Dict[str, Any]] = []  # her sorgunun ilk-sayfa fasetleri
    sorgu_toplamlari: Dict[str, Optional[int]] = {}  # sorgu -> sunucunun bildirdiği toplam
    cekilen_sayfa = 0

    if devam and checkpoint_yolu is not None:
        onceki = _ilerleme_yukle(ilerleme_yolu, imza, gunlukcu)
        if onceki:
            tamamlanan.update(onceki.get("tamamlanan", {}))
            sayim.update(onceki.get("sayim", {}))
            tum_aggregations = list(onceki.get("aggregations") or [])
            sorgu_toplamlari.update(onceki.get("sorgu_toplamlari", {}))
            cekilen_sayfa = int(onceki.get("cekilen_sayfa", 0) or 0)
            kabul, gorulen = _kabul_jsonl_oku(jsonl_yolu, gunlukcu)
            gunlukcu.info(
                "Denetim noktası bulundu: %d kabul edilen kayıt yüklendi, çekime devam ediliyor.",
                len(kabul),
            )
        else:
            # Geçersiz/uyumsuz denetim noktası: bayat JSONL'i temizle ki kayıtlar
            # yeni çalıştırmaya sızmasın.
            temizle(checkpoint_yolu)
    elif checkpoint_yolu is not None:
        # Yeni çalıştırma (devam değil): önceki çalıştırmadan kalan bayat denetim
        # noktasını temizle.
        temizle(checkpoint_yolu)

    def _ilerleme_kaydet() -> None:
        if checkpoint_yolu is None:
            return
        _ilerleme_yaz(ilerleme_yolu, {
            "imza": imza,
            "tamamlanan": tamamlanan,
            "sayim": sayim,
            "aggregations": tum_aggregations,
            "sorgu_toplamlari": sorgu_toplamlari,
            "cekilen_sayfa": cekilen_sayfa,
        })

    for idx, q in enumerate(sorgular):
        gunlukcu.info("Sorgu %d/%d: q=%r", idx + 1, len(sorgular), q)
        baslangic = tamamlanan.get(str(idx), 0) + 1
        sayfa = baslangic
        bu_sorgu_ilk_sayfa = True
        # Devam halinde bu sorgunun ilk sayfası zaten çekilmişse fasetleri/toplamı
        # yeniden ekleme (tum_aggregations ve sorgu_toplamlari denetim noktasından
        # geri yüklendi).
        faset_alindi = str(idx) in tamamlanan
        while True:
            if _iptal_mi():
                raise IptalEdildi("Çekme kullanıcı tarafından iptal edildi.")
            if ayarlar.max_pages is not None and sayfa > ayarlar.max_pages:
                gunlukcu.info("  max_pages sınırına ulaşıldı (%d).", ayarlar.max_pages)
                break
            yanit = istemci.arama_sayfasi(
                q, ayarlar.sirala, sayfa, ayarlar.limit, ayarlar.fasetler
            )
            cekilen_sayfa += 1
            kayitlar = istemci.sayfa_kayitlari(yanit)
            if bu_sorgu_ilk_sayfa:
                # Faset ve toplam, her sorgunun ilk çekilen sayfasından alınır.
                toplam = istemci.toplam_sayi(yanit)
                if not faset_alindi:
                    tum_aggregations.append(yanit.get("aggregations") or {})
                    sorgu_toplamlari[q] = toplam
                if toplam is not None:
                    gunlukcu.info("  Sunucunun bildirdiği toplam (bilgi amaçlı): %d", toplam)
                bu_sorgu_ilk_sayfa = False
            if not kayitlar:
                gunlukcu.info("  Sayfa %d boş; bu sorgu tamamlandı.", sayfa)
                break
            sayfa_kabul: List[Dict[str, Any]] = []  # bu sayfada kabul edilenler (JSONL toplu ekleme)
            yeni = 0
            for kayit in kayitlar:
                kimlik = _kayit_kimligi(kayit)
                if kimlik in gorulen:
                    continue  # daha önce görüldü (sayfa/sorgu örtüşmesi)
                gorulen.add(kimlik)
                yeni += 1
                sayim["baslangic"] += 1
                adim = filtreleme.elenme_adimi(kayit, ayarlar)
                if adim is None:
                    kabul.append(kayit)
                    sayfa_kabul.append(kayit)
                else:
                    sayim[adim] += 1
            # Önce kabul edilenleri kalıcı kıl (kesintide kaybolmasın), SONRA
            # ilerlemeyi işaretle — bu sıra, çökme halinde en fazla "bir sayfa
            # JSONL'e yazıldı ama ilerleme güncellenmedi" durumunu bırakır; o sayfa
            # devamda yeniden çekilir ve okuma sırasında tekilleştirilir (veri kaybı yok).
            if jsonl_yolu is not None:
                _kabul_jsonl_yaz(jsonl_yolu, sayfa_kabul)
            gunlukcu.info(
                "  Sayfa %d: %d kayıt (%d yeni); kabul %d / benzersiz %d.",
                sayfa, len(kayitlar), yeni, len(kabul), sayim["baslangic"],
            )
            tamamlanan[str(idx)] = sayfa
            _ilerleme_kaydet()
            if ayarlar.dry_run:
                gunlukcu.info("  --dry-run: yalnızca ilk sayfa çekildi.")
                break
            sayfa += 1
        if ayarlar.dry_run:
            break  # dry-run yalnızca ilk sorgunun ilk sayfasını çeker

    # Benzersiz sayım, kalıcı (devama dayanıklı) sayaçtan alınır. ``gorulen`` kümesi
    # devam halinde yalnızca KABUL edilen kayıtların id'lerinden yeniden kurulur
    # (elenenlerin gövdeleri JSONL'de tutulmaz), bu yüzden ``len(gorulen)`` devam
    # sonrası eksik kalabilir; ``sayim["baslangic"]`` ise diske yazıldığından doğru
    # benzersiz toplamı verir.
    cekilen_benzersiz = sayim["baslangic"]
    sayim["kalan"] = len(kabul)
    gunlukcu.info("Çekim tamamlandı: %d benzersiz kayıt (%d sayfa).", cekilen_benzersiz, cekilen_sayfa)
    filtreleme.sayim_logla(gunlukcu, ayarlar, sayim)

    aggregations = _aggregations_birlestir(tum_aggregations)
    # Tek sorguluysa toplam doğrudan anlamlıdır; çok sorguluysa (VEYA) örtüşme
    # nedeniyle toplamların basit toplamı yanıltıcı olur, bu yüzden None bırakılır.
    if len(sorgu_toplamlari) == 1:
        toplam_bildirilen = next(iter(sorgu_toplamlari.values()))
    else:
        toplam_bildirilen = None

    # Referanslar (kabul edilenler üzerinde; elenmiş kayıt için referans çekilmez —
    # zaten süzme geldikçe yapıldığından kabul yalnızca tutulacak kayıtları içerir).
    if ayarlar.referans_cek:
        _referanslari_ekle(istemci, kabul, gunlukcu, _iptal_mi)

    return CekmeSonucu(
        kayitlar=kabul,
        cekilen_benzersiz=cekilen_benzersiz,
        aggregations=aggregations,
        sayimlar=sayim,
        toplam_bildirilen=toplam_bildirilen,
        sorgu_toplamlari=sorgu_toplamlari,
        sorgular=sorgular,
        cekilen_sayfa=cekilen_sayfa,
    )
