#!/usr/bin/env python3
"""TR Dizin aracı için tek dosyalık başlatıcı.

Kullanım:
    python verikopru.py cek deprem --yil-min 2015
    python verikopru.py donustur cikti/trdizin_ham_20250115.json
    python verikopru.py tumu deprem --out-dir sonuc

Eşdeğer çağrı: ``python -m verikopru ...``
"""

import sys

from verikopru.cli import main

if __name__ == "__main__":
    sys.exit(main())
