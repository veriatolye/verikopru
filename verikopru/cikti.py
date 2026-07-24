"""Çıktı dosyalarının yazımı.

Tüm metin UTF-8 kodlanır. Excel ile sorunsuz açılması için CSV dosyaları
``utf-8-sig`` (BOM'lu) yazılır. WoS düz metin dosyası ise BOM **içermez**;
çünkü bibliometrix/VOSviewer ilk satırda ``FN`` etiketini bekler ve baştaki bir
BOM ayrıştırmayı bozabilir.
"""

from __future__ import annotations

import csv
import json
import math
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape

from .metin import metni_al


def _klasor_hazirla(yol: Path) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)


def ham_json_yaz(kayitlar: List[Dict[str, Any]], yol: Path) -> None:
    """Tam kayıtların ham JSON'unu yazar (açık depo / yeniden-üretim için)."""
    _klasor_hazirla(yol)
    with yol.open("w", encoding="utf-8") as hedef:
        json.dump(kayitlar, hedef, ensure_ascii=False, indent=2)


def csv_yaz(satirlar: List[Dict[str, Any]], basliklar: List[str], yol: Path) -> None:
    """Sözlük satırlarını Excel-uyumlu (utf-8-sig) CSV olarak yazar."""
    _klasor_hazirla(yol)
    with yol.open("w", encoding="utf-8-sig", newline="") as hedef:
        yazici = csv.DictWriter(hedef, fieldnames=basliklar, extrasaction="ignore")
        yazici.writeheader()
        for satir in satirlar:
            yazici.writerow(satir)


def _faset_buckets(faset: Any) -> List[Dict[str, Any]]:
    """Bir faset bloğundan bucket listesini çıkarır.

    İki yerleşim de desteklenir: doğrudan ``{"buckets": [...]}`` ya da iç içe
    ``{"values": {"buckets": [...]}}`` (ör. ``facet-authorName``).
    """
    if not isinstance(faset, dict):
        return []
    if isinstance(faset.get("buckets"), list):
        return faset["buckets"]
    ic = faset.get("values")
    if isinstance(ic, dict) and isinstance(ic.get("buckets"), list):
        return ic["buckets"]
    return []


def aggregations_csv_yaz(aggregations: Dict[str, Any], yol: Path) -> None:
    """Faset sayımlarını ``faset, deger, sayi`` sütunlu tek bir CSV'ye düzleştirir."""
    satirlar: List[Dict[str, Any]] = []
    for faset_adi, faset in (aggregations or {}).items():
        for bucket in _faset_buckets(faset):
            if not isinstance(bucket, dict):
                continue
            satirlar.append(
                {
                    "faset": faset_adi,
                    "deger": metni_al(bucket.get("key")),
                    "sayi": bucket.get("doc_count", ""),
                }
            )
    csv_yaz(satirlar, ["faset", "deger", "sayi"], yol)


# --- Excel (.xlsx) yazımı -------------------------------------------------------
# xlsx, XML dosyalarından oluşan bir zip arşividir; asgari geçerli bir çalışma
# kitabı standart kütüphaneyle üretilebilir (ek bağımlılık gerekmez). Hücreler
# satır-içi dizge (inlineStr) ya da sayı olarak yazılır; başlık satırı kalın,
# dondurulmuş ve otomatik filtreli olur — eleme/tarama dosyaları için uygundur.

_XLSX_KONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _sutun_adi(indeks: int) -> str:
    """0-tabanlı sütun indeksini Excel harfine çevirir (0→A, 26→AA)."""
    ad = ""
    indeks += 1
    while indeks:
        indeks, kalan = divmod(indeks - 1, 26)
        ad = chr(65 + kalan) + ad
    return ad


def _xlsx_hucre(ref: str, deger: Any, stil: int = 0) -> str:
    """Tek bir hücrenin XML gösterimini üretir (sayı ya da satır-içi dizge)."""
    s = f' s="{stil}"' if stil else ""
    if isinstance(deger, bool):
        deger = "evet" if deger else "hayir"
    elif isinstance(deger, float) and (math.isnan(deger) or math.isinf(deger)):
        # NaN/Inf geçerli bir XSD sayısı değildir; Excel dosyayı bozuk gösterir.
        return f'<c r="{ref}"{s}/>'
    if isinstance(deger, (int, float)):
        return f'<c r="{ref}"{s} t="n"><v>{deger}</v></c>'
    metin = _XLSX_KONTROL.sub("", str(deger if deger is not None else ""))
    if not metin:
        return f'<c r="{ref}"{s}/>'
    korunan = ' xml:space="preserve"' if metin != metin.strip() else ""
    return f'<c r="{ref}"{s} t="inlineStr"><is><t{korunan}>{escape(metin)}</t></is></c>'


def _pane_xml(dondur_sutun: int) -> str:
    """Başlık satırını (+ isteğe bağlı ilk N sütunu) donduran ``pane`` XML'i."""
    if dondur_sutun > 0:
        kose = f"{_sutun_adi(dondur_sutun)}2"
        return (f'<pane xSplit="{dondur_sutun}" ySplit="1" topLeftCell="{kose}" '
                'activePane="bottomRight" state="frozen"/>')
    return '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'


def _dogrulama_xml(basliklar: List[str], dogrulamalar: Dict[str, List[str]],
                   son_satir: int) -> str:
    """Belirtilen sütunlar için açılır liste (veri doğrulama) XML'i üretir."""
    parcalar = []
    for baslik, secenekler in dogrulamalar.items():
        if baslik not in basliklar or not secenekler:
            continue
        sutun = _sutun_adi(basliklar.index(baslik))
        aralik = f"{sutun}2:{sutun}{max(son_satir, 2)}"
        liste = escape(",".join(secenekler))
        parcalar.append(
            f'<dataValidation type="list" allowBlank="1" showInputMessage="1" '
            f'showErrorMessage="1" sqref="{aralik}"><formula1>"{liste}"</formula1>'
            "</dataValidation>"
        )
    if not parcalar:
        return ""
    return f'<dataValidations count="{len(parcalar)}">{"".join(parcalar)}</dataValidations>'


def xlsx_yaz(satirlar: List[Dict[str, Any]], basliklar: List[str], yol: Path,
             genislikler: Optional[Dict[str, int]] = None,
             sayfa_adi: str = "Liste", dondur_sutun: int = 0,
             dogrulamalar: Optional[Dict[str, List[str]]] = None) -> None:
    """Sözlük satırlarını tek sayfalık bir Excel (.xlsx) dosyasına yazar.

    Başlık satırı kalın ve DONDURULMUŞ, tüm sütunlara OTOMATİK FİLTRE eklidir —
    tarama/eleme dosyaları Excel'de doğrudan süzülüp sıralanabilir.

    * ``genislikler``: sütun adı → karakter genişliği (isteğe bağlı).
    * ``dondur_sutun``: soldan kaç sütun dondurulsun (0 = yalnız başlık satırı).
    * ``dogrulamalar``: sütun adı → izinli değerler listesi; o sütuna açılır
      liste (veri doğrulama) eklenir (ör. karar sütunu için ELE/TUT).
    """
    _klasor_hazirla(yol)
    # Sayfa adı kısıtları: en çok 31 karakter, \ / ? * [ ] yasak, apostrofla
    # başlayıp bitemez; boş kalırsa varsayılan verilir.
    sayfa_adi = re.sub(r"[\\/?*\[\]:]", " ", sayfa_adi or "").strip().strip("'")[:31]
    if not sayfa_adi:
        sayfa_adi = "Liste"
    son_sutun = _sutun_adi(len(basliklar) - 1)
    son_satir = len(satirlar) + 1

    kolonlar = ""
    if genislikler:
        parcalar = []
        for i, baslik in enumerate(basliklar):
            gen = genislikler.get(baslik)
            if gen:
                parcalar.append(
                    f'<col min="{i + 1}" max="{i + 1}" width="{gen}" customWidth="1"/>'
                )
        if parcalar:
            kolonlar = "<cols>" + "".join(parcalar) + "</cols>"

    govde = []
    hucreler = "".join(
        _xlsx_hucre(f"{_sutun_adi(i)}1", b, stil=1) for i, b in enumerate(basliklar)
    )
    govde.append(f'<row r="1">{hucreler}</row>')
    for r, satir in enumerate(satirlar, start=2):
        hucreler = "".join(
            _xlsx_hucre(f"{_sutun_adi(i)}{r}", satir.get(b, ""))
            for i, b in enumerate(basliklar)
        )
        govde.append(f'<row r="{r}">{hucreler}</row>')

    dogrulama = _dogrulama_xml(basliklar, dogrulamalar or {}, son_satir)
    # dataValidations, worksheet şemasında autoFilter'dan SONRA gelmelidir.
    sayfa = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetViews><sheetView workbookViewId="0">'
        f"{_pane_xml(dondur_sutun)}"
        "</sheetView></sheetViews>"
        f"{kolonlar}<sheetData>{''.join(govde)}</sheetData>"
        f'<autoFilter ref="A1:{son_sutun}{son_satir}"/>{dogrulama}</worksheet>'
    )
    stiller = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        '<borders count="1"><border/></borders>'
        '<cellStyleXfs count="1"><xf/></cellStyleXfs>'
        '<cellXfs count="2"><xf/><xf fontId="1" applyFont="1"/></cellXfs>'
        "</styleSheet>"
    )
    kitap = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{escape(sayfa_adi)}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )
    kitap_iliskileri = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships/styles" Target="styles.xml"/></Relationships>'
    )
    kok_iliskileri = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'
    )
    icerik_turleri = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.'
        'openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.'
        'openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.'
        'openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>'
    )
    with zipfile.ZipFile(yol, "w", zipfile.ZIP_DEFLATED) as arsiv:
        arsiv.writestr("[Content_Types].xml", icerik_turleri)
        arsiv.writestr("_rels/.rels", kok_iliskileri)
        arsiv.writestr("xl/workbook.xml", kitap)
        arsiv.writestr("xl/_rels/workbook.xml.rels", kitap_iliskileri)
        arsiv.writestr("xl/styles.xml", stiller)
        arsiv.writestr("xl/worksheets/sheet1.xml", sayfa)


def metin_yaz(metin: str, yol: Path, bom: bool = False) -> None:
    """Düz metin dosyası yazar. ``bom=False`` (varsayılan) BOM eklemez."""
    _klasor_hazirla(yol)
    kodlama = "utf-8-sig" if bom else "utf-8"
    with yol.open("w", encoding=kodlama, newline="") as hedef:
        hedef.write(metin)


def json_yaz(veri: Any, yol: Path) -> None:
    """Herhangi bir veriyi okunabilir (girintili) JSON olarak yazar."""
    _klasor_hazirla(yol)
    with yol.open("w", encoding="utf-8") as hedef:
        json.dump(veri, hedef, ensure_ascii=False, indent=2)
