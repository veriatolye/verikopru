"""TR Dizin bibliyometrik veri çekme ve dönüştürme aracı.

Paket; TR Dizin açık API'sinden veri toplayan (``cek``) ve toplanan veriyi
VOSviewer/bibliometrix biçimlerine çeviren (``donustur``) iki aşamayı tek
programda, ayrı alt-komutlar hâlinde sunar.
"""

from .surum import SURUM

__all__ = ["SURUM"]
__version__ = SURUM
