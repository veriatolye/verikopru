#!/usr/bin/env python3
"""TR Dizin aracı grafik arayüzünü başlatan tek dosyalık başlatıcı.

Kullanım:
    python arayuz.py

Eşdeğer çağrılar:
    python verikopru.py arayuz
    python -m verikopru arayuz
"""

import sys

from verikopru.arayuz import main

if __name__ == "__main__":
    sys.exit(main())
