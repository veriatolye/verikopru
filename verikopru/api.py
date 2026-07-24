"""TR Dizin açık API istemcisi.

Yalnızca canlı doğrulanmış iki uç nokta kullanılır; başka uç nokta UYDURULMAZ:

* Arama:  ``GET https://search.trdizin.gov.tr/api/defaultSearch/publication/``
* Tekil kayıt: ``GET https://search.trdizin.gov.tr/api/publicationById/{id}``

Kimlik doğrulaması gerekmez. İstemci; yeniden deneme + üstel geri çekilme,
nazik hız sınırlama ve savunmacı JSON ayrıştırma sağlar.
"""

from __future__ import annotations

import email.utils
import logging
import random
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from .surum import SURUM

ARAMA_URL = "https://search.trdizin.gov.tr/api/defaultSearch/publication/"
KAYIT_URL = "https://search.trdizin.gov.tr/api/publicationById/{}"

# Sunucunun kabul ettiği azami sayfa boyutu (canlı doğrulandı: 100'ün üzeri 100'e iner).
AZAMI_LIMIT = 100


class TrDizinHata(RuntimeError):
    """API ile iletişimde kurtarılamayan bir hata oluştuğunda yükseltilir."""


class TrDizinIstemci:
    """TR Dizin arama ve tekil-kayıt uç noktaları için ince bir sarmalayıcı."""

    def __init__(
        self,
        gunlukcu: logging.Logger,
        istek_bekleme: float = 1.0,
        azami_deneme: int = 5,
        zaman_asimi: int = 30,
    ) -> None:
        self.gunlukcu = gunlukcu
        self.istek_bekleme = max(0.0, istek_bekleme)
        self.azami_deneme = max(1, azami_deneme)
        self.zaman_asimi = zaman_asimi
        self.oturum = requests.Session()
        self.oturum.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": f"verikopru/{SURUM}",
            }
        )
        self._son_istek_zamani = 0.0

    # --- Düşük düzey istek -------------------------------------------------

    def _nazik_bekle(self) -> None:
        """Ardışık istekler arasında yapılandırılmış bekleme süresini uygular."""
        if self.istek_bekleme <= 0:
            return
        gecen = time.monotonic() - self._son_istek_zamani
        kalan = self.istek_bekleme - gecen
        if kalan > 0:
            time.sleep(kalan)

    @staticmethod
    def _retry_after_saniye(retry_after: str) -> Optional[float]:
        """``Retry-After`` başlığını saniyeye çevirir (delta-saniye ya da HTTP-date).

        RFC 7231 iki biçime izin verir: tamsayı saniye ("120") veya HTTP-date
        ("Wed, 21 Oct 2026 07:28:00 GMT"). İkisi de denenir; çözülemezse ``None``.
        """
        try:
            return float(retry_after)
        except (TypeError, ValueError):
            pass
        try:
            hedef = email.utils.parsedate_to_datetime(retry_after)
        except (TypeError, ValueError):
            return None
        if hedef is None:
            return None
        if hedef.tzinfo is None:
            hedef = hedef.replace(tzinfo=timezone.utc)
        return (hedef - datetime.now(timezone.utc)).total_seconds()

    def _geri_cekilme_suresi(self, deneme: int, retry_after: Optional[str]) -> float:
        """Üstel geri çekilme süresini (saniye) hesaplar; ``Retry-After``'a saygı duyar."""
        if retry_after:
            saniye = self._retry_after_saniye(retry_after)
            if saniye is not None:
                # 0 ile 60 sn arasına sıkıştır (bozuk/negatif başlığa karşı koruma).
                return min(60.0, max(0.0, saniye))
        # 1, 2, 4, 8 ... saniye + küçük rastgele sapma (gürültü/çakışma azaltır).
        taban = min(30.0, 2.0 ** (deneme - 1))
        return taban + random.uniform(0.0, 0.5)

    def _istek(self, url: str, parametreler: Optional[List[Tuple[str, Any]]] = None) -> Dict[str, Any]:
        """Bir GET isteği yapar; yeniden dener ve JSON sözlüğü döndürür.

        Zaman aşımı, bağlantı hatası, 429 ve 5xx durumlarında üstel geri
        çekilmeyle yeniden dener. Diğer 4xx hataları kalıcı sayılıp yükseltilir.
        """
        son_hata: Optional[str] = None
        for deneme in range(1, self.azami_deneme + 1):
            self._nazik_bekle()
            try:
                yanit = self.oturum.get(url, params=parametreler, timeout=self.zaman_asimi)
            except (requests.Timeout, requests.ConnectionError) as hata:
                son_hata = f"{type(hata).__name__}: {hata}"
                sure = self._geri_cekilme_suresi(deneme, None)
                self.gunlukcu.warning(
                    "Ağ hatası (deneme %d/%d): %s — %.1f sn sonra yeniden denenecek.",
                    deneme, self.azami_deneme, son_hata, sure,
                )
                time.sleep(sure)
                self._son_istek_zamani = time.monotonic()
                continue

            # İstek tamamlandı; bir sonraki nazik bekleme bu ana göre hesaplanır.
            self._son_istek_zamani = time.monotonic()

            if yanit.status_code == 429 or 500 <= yanit.status_code < 600:
                son_hata = f"HTTP {yanit.status_code}"
                sure = self._geri_cekilme_suresi(deneme, yanit.headers.get("Retry-After"))
                self.gunlukcu.warning(
                    "Sunucu hatası %s (deneme %d/%d) — %.1f sn sonra yeniden denenecek.",
                    son_hata, deneme, self.azami_deneme, sure,
                )
                time.sleep(sure)
                self._son_istek_zamani = time.monotonic()
                continue

            if yanit.status_code != 200:
                raise TrDizinHata(
                    f"Beklenmeyen HTTP {yanit.status_code} ({url}). "
                    f"Yanıt: {yanit.text[:200]}"
                )

            try:
                return yanit.json()
            except ValueError as hata:
                raise TrDizinHata(f"Yanıt JSON olarak ayrıştırılamadı: {hata}") from hata

        raise TrDizinHata(
            f"{self.azami_deneme} denemenin tümü başarısız oldu ({url}). Son hata: {son_hata}"
        )

    def kapat(self) -> None:
        """Altta yatan HTTP oturumunu kapatır (kaynakları serbest bırakır)."""
        self.oturum.close()

    # --- Yüksek düzey çağrılar --------------------------------------------

    def arama_sayfasi(
        self,
        q: str,
        sirala: str,
        sayfa: int,
        limit: int,
        fasetler: Optional[Dict[str, List[str]]] = None,
    ) -> Dict[str, Any]:
        """Arama uç noktasından tek bir sayfayı çeker ve ham JSON sözlüğünü döndürür.

        Faset filtreleri çoklu seçim için tekrarlanabilir parametreler olarak
        gönderilir (ör. iki ``facet-database`` değeri).
        """
        parametreler: List[Tuple[str, Any]] = [
            ("q", q),
            ("order", sirala),
            ("page", sayfa),
            ("limit", min(limit, AZAMI_LIMIT)),
        ]
        for anahtar, degerler in (fasetler or {}).items():
            for deger in degerler:
                parametreler.append((anahtar, deger))
        return self._istek(ARAMA_URL, parametreler)

    @staticmethod
    def sayfa_kayitlari(yanit: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Arama yanıtından ``_source`` kayıtlarının listesini güvenle çıkarır."""
        hits = yanit.get("hits") if isinstance(yanit, dict) else None
        ic_hits = hits.get("hits") if isinstance(hits, dict) else None
        if not isinstance(ic_hits, list):
            return []
        kayitlar: List[Dict[str, Any]] = []
        for oge in ic_hits:
            if isinstance(oge, dict) and isinstance(oge.get("_source"), dict):
                kayitlar.append(oge["_source"])
        return kayitlar

    @staticmethod
    def toplam_sayi(yanit: Dict[str, Any]) -> Optional[int]:
        """Yanıttaki bildirilen toplam kayıt sayısını döndürür (yalnızca bilgi amaçlı).

        NOT: Bu değere güvenilmez; çekim boş sayfaya kadar sürdürülür.
        """
        toplam = yanit.get("hits", {}).get("total") if isinstance(yanit, dict) else None
        if isinstance(toplam, dict):
            deger = toplam.get("value")
            return deger if isinstance(deger, int) else None
        if isinstance(toplam, int):
            return toplam
        return None

    def kayit(self, kayit_id: Any) -> Optional[Dict[str, Any]]:
        """Tekil kayıt uç noktasından tam ``_source`` kaydını çeker.

        Bu kayıt, arama sonucundan farklı olarak tam ``references`` listesini
        içerir. Kayıt bulunamazsa ``None`` döner.
        """
        yanit = self._istek(KAYIT_URL.format(kayit_id))
        kayitlar = self.sayfa_kayitlari(yanit)
        return kayitlar[0] if kayitlar else None
