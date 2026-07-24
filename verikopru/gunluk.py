"""Günlükleme (log) kurulumu: hem konsola hem de dosyaya yazar.

Ayrıntılı log dosyası, makalenin yöntem bölümü için çekim sürecinin izini
tutar (kaç sayfa çekildi, hangi filtre kaç kayıt eledi, hangi hatalar oluştu).
"""

import logging
from pathlib import Path
from typing import Optional

GUNLUKCU_ADI = "verikopru"


def gunlukcu_kur(log_dosyasi: Optional[Path] = None, ayrintili: bool = False) -> logging.Logger:
    """Konsola (ve verildiyse dosyaya) yazan bir günlükçü hazırlar.

    Args:
        log_dosyasi: Verilirse tüm DEBUG kayıtları bu dosyaya da yazılır.
        ayrintili: ``True`` ise konsola DEBUG düzeyinde ayrıntı basılır.

    Returns:
        Yapılandırılmış :class:`logging.Logger` örneği.
    """
    gunlukcu = logging.getLogger(GUNLUKCU_ADI)
    gunlukcu.setLevel(logging.DEBUG)
    # Birden çok kez çağrılırsa eski işleyiciler birikmesin; dosya tanımlayıcısı
    # sızmaması için kaldırmadan önce kapatılırlar (özellikle Windows dosya kilidi).
    for eski in list(gunlukcu.handlers):
        try:
            eski.close()
        finally:
            gunlukcu.removeHandler(eski)
    gunlukcu.propagate = False

    bicim = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    konsol = logging.StreamHandler()
    konsol.setFormatter(bicim)
    konsol.setLevel(logging.DEBUG if ayrintili else logging.INFO)
    gunlukcu.addHandler(konsol)

    if log_dosyasi is not None:
        log_dosyasi.parent.mkdir(parents=True, exist_ok=True)
        dosya = logging.FileHandler(log_dosyasi, encoding="utf-8")
        dosya.setFormatter(bicim)
        dosya.setLevel(logging.DEBUG)
        gunlukcu.addHandler(dosya)

    return gunlukcu
