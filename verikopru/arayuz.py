"""Grafik arayüz (Tkinter): tüm seçenekleri form üzerinden sunar.

Standart kütüphanedeki Tkinter kullanılır; ek bağımlılık gerekmez ve hem macOS
hem Windows'ta çalışır. Çekme/dönüştürme işi arka planda bir iş parçacığında
yürütülür; günlük satırları bir kuyruk üzerinden canlı olarak metin kutusuna
yazılır. Uzun çekimler "Durdur" ile nazikçe iptal edilebilir.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from . import servis, yapilandirma
from .cekme import IptalEdildi
from .api import TrDizinHata
from .gunluk import gunlukcu_kur
from .surum import SURUM
from .yapilandirma import Ayarlar, YapilandirmaHatasi

CIKTI_SIRA = ["ham", "csv", "sayimlar", "aggregations", "wos", "ris", "atif",
              "mukerrer", "kalite", "varyant", "ustveri"]
CIKTI_ETIKET = {
    "ham": "Ham JSON",
    "csv": "Düz CSV",
    "sayimlar": "Sayımlar (süzülmüş külliyat)",
    "aggregations": "Ham havuz bağlamı (ikincil)",
    "wos": "WoS metni (VOSviewer/bibliometrix)",
    "ris": "RIS",
    "atif": "Atıf ağı (kenar + gelen atıf)",
    "mukerrer": "Mükerrer aday raporu",
    "kalite": "Veri kalitesi raporu",
    "varyant": "Yazar varyant raporu",
    "ustveri": "Çalışma üst-verisi",
}

# Arama alan kapsamı bileşenleri (çoklu seçim).
KAPSAM_ALANLARI = [
    ("baslik", "Başlık"),
    ("anahtar_kelime", "Anahtar kelimeler"),
    ("ozet", "Özet"),
    ("yazar", "Yazar"),
    ("dergi", "Dergi"),
]

# Görünüm modları ve renk paletleri. "sistem" işletim sisteminin temasına uyar;
# "acik"/"koyu" clam teması üzerine özel palet uygular (her platformda aynı görünür).
GORUNUM_MODLARI = [("sistem", "Sistem"), ("acik", "Açık"), ("koyu", "Koyu")]
PALETLER = {
    "acik": {"bg": "#F2F2F0", "fg": "#1B1B1B", "alan": "#FFFFFF", "vurgu": "#E3E3E0",
             "secim": "#BFD7EA", "kenar": "#C9C9C5"},
    "koyu": {"bg": "#2B2B2B", "fg": "#E8E8E8", "alan": "#3C3C3C", "vurgu": "#454545",
             "secim": "#264F78", "kenar": "#5A5A5A"},
}
# Görünüm tercihinin saklandığı küçük dosya (yalnızca "sistem"/"acik"/"koyu" yazar).
GORUNUM_DOSYASI = Path.home() / ".verikopru_gorunum"

# Yayın türü (publicationType) filtresi için yaygın değerler (çoklu seçim).
YAYIN_TURLERI = [
    ("RESEARCH", "Araştırma"),
    ("COMPILATION", "Derleme"),
    ("FACT_PRESENTATION", "Olgu sunumu"),
    ("TRANSLATION", "Çeviri"),
    ("LETTER_TO_EDITOR", "Editöre mektup"),
    ("BOOK_PRESENTATION", "Kitap tanıtımı"),
    ("OTHER", "Diğer (OTHER)"),
]

YARDIM_METNI = """VeriKöprü — Kullanım Kılavuzu
============================================

NE İŞE YARAR
VeriKöprü, TR Dizin'in açık API'sinden bibliyometrik veri çeker ve bu veriyi
VOSviewer ile bibliometrix (R) araçlarının okuduğu WoS biçimine dönüştürür.
Böylece eş-sözcük (anahtar kelime), eş-yazarlık ve atıf-ağı analizleri yapabilirsiniz.

ÖNERİLEN İKİ AŞAMALI İŞ AKIŞI (nihai analiz dosyaları için)
   VOSviewer/bibliometrix'e verilecek NİHAİ dosyalar iki aşamada üretilir:
   1) GENİŞ ÇEKİM — "Veri çek" ile terimlerinizle geniş bir külliyat çekin.
      Çıktılar arasındaki eleme_listesi_*.xlsx (Excel) her kaydın külliyata
      NEDEN girdiğini gösterir. Onu Excel'de açın:
        • 'id' ve 'karar' sütunları ile başlık satırı DONDURULMUŞTUR (sağa
          kaydırırken görünür kalır); tüm sütunlar filtrelenebilir.
        • Sütunlar: id · karar (açılır liste: ELE=analiz dışı / TUT=koru) ·
          yıl · yayın türü (Türkçe) · başlık · dergi · eşleşme türü
          (tam-sozcuk/turev) · eşleşen sözcükler/alanlar · anahtar kelimeler ·
          mükerrer grup/öneri · atıf · doi · notlar.
        • Sıralama: elenmesi muhtemel yayın türleri üstte (araştırma/derleme
          en sonda), tür içinde başlığa göre Türkçe alfabetik.
      Pratik: 'eslesme_turu=turev', 'yayin_turu' ve 'mukerrer_onerisi=evet'
      filtreleriyle elenecekleri bulun; 'karar' hücresine ELE seçin; sonra
      'karar=ELE' süzüp 'id' sütununu kopyalayarak dışlama dosyanızı oluşturun.
   2) TEMİZLEME — bu iki dosyayı gözden geçirin; kavramsal çerçevenize uymayan
      kayıtların id'lerini satır başına bir kimlik olacak biçimde bir metin
      dosyasına yazın (ör. haric_idler.txt; '#' ile yorum eklenebilir). Sonra
      "Kayıtlı veriyi dönüştür" işlemini seçin: geniş çekimin trdizin_ham_*.json
      dosyasını ve "Dışlanacak kimlikler" alanında bu dosyayı verin. Program,
      dışlananlar TÜM dosyalardan düşülmüş TEMİZ sürümü "temiz-<tarih>" adlı
      ayrı bir klasöre üretir — analize O klasörün dosyaları verilir.

HIZLI BAŞLANGIÇ — SİHİRBAZ
   Üst çubuktaki "Sihirbazla başlat…" düğmesi (ya da Dosya menüsü), çekime
   başlamadan önce adım adım sorular sorar: terimler → arama alanları →
   filtreler → kayıt yeri → özet. Onayladığınızda ayarlar ana forma yazılır ve
   çekim başlar. Yeni başlayanlar için önerilen yoldur.

GÖRÜNÜM
   Görünüm menüsünden Sistem / Açık / Koyu seçilebilir. "Sistem" işletim
   sisteminin temasını izler; Açık/Koyu her platformda aynı görünür. Tercih
   sonraki açılışlar için saklanır.

ADIM ADIM
1) Üstte işlemi seçin:
   • Veri çek  : Arama yapıp tüm çıktıları (WoS metni dahil) üretir. ASIL kullanım.
   • Dönüştür  : Daha önce kaydedilmiş ham JSON'u yeniden çekmeden dönüştürür.
     Filtreler burada da uygulanır; mevcut veriden süzülmüş külliyat üretilebilir.
2) "Arama" sekmesi: Terimleri her satıra bir tane yazın. Çok terim verirseniz her
   biri ayrı çekilip birleştirilir (id ile tekilleştirilir). Mantık VEYA = terimlerden
   herhangi biri; VE = hepsi.
3) Alan kapsamı: Terimlerin NEREDE aranacağını seçin (birden çok kutu işaretlenebilir).
   Varsayılan: Başlık + Anahtar kelimeler. İki dilli (TR+EN) alanlara birlikte bakılır.
4) "Filtreler" sekmesi (isteğe bağlı): yıl, dil (birincil/yayın dili), erişim türü,
   belge türü (docType), yayın türü (publicationType; araştırma/derleme ayrımı burada),
   API fasetleri. Geri çekilmiş (RETRACTED) kayıtlar varsayılan olarak dışlanır.
5) "Çıktı ve Ağ" sekmesi: Kayıt klasörünü seçin (boşsa çalıştırırken sorulur). Her arama,
   bu klasörde tarih-saat ve arama sözcüğüyle adlandırılmış AYRI bir alt-klasöre yazılır.
6) "Çalıştır": İşlem arka planda başlar; günlük canlı görünür. "Durdur" ile iptal edilir.
   Bitince "Çıktı klasörünü aç" ile dosyalara ulaşın.

ALAN KAPSAMI SEÇENEKLERİ
   Başlık · Anahtar kelimeler · Özet · Yazar · Dergi (çoklu seçim) ya da Herhangi (tümü).
   Bir kayıt, terimlerden (mantığa göre) seçili alanlardan HERHANGİ BİRİNDE geçiyorsa dâhil edilir.

ÇIKTI DOSYALARI (her arama klasöründe)
   • trdizin_wos_*.txt        : WoS metni — VOSviewer/bibliometrix girdisi (ASIL analiz dosyası).
   • trdizin_sayimlar_*.csv   : SÜZÜLMÜŞ külliyat sayımları (yazar/kurum/dergi/yıl/tür) — performans.
   • trdizin_*.csv            : Düzleştirilmiş tablo (Excel) — hızlı gözden geçirme.
   • ham_havuz_baglam_*.csv   : İKİNCİL — API ham havuzu sayımları (süzülmüş külliyatı tarif ETMEZ).
   • trdizin_ham_*.json       : Tam ham kayıtlar — yeniden-üretim / açık depo.
   • calisma_ustverisi_*.json : Sorgu, kapsam, filtreler, erişim tarihi — makale yöntemi.
   • trdizin_atif_kenarlari_*.csv : atıf kenarları (yalnız GİDEN referanslardan; kaynak→hedef).
   • trdizin_gelen_atif_*.csv : GELEN atıflar (ayrı dosya; kenarlarla karıştırılmaz).
   • trdizin_eslesmeyen_referanslar_*.csv : TR Dizin'de eşleşmeyen ham referanslar.
   • eleme_listesi_*.xlsx     : Tarama dosyası (Excel) — her kaydın külliyata neden girdiği; türev
                                eşleşenler (olası yanlış-pozitifler) başta. 2. aşamanın girdisi.
   • mukerrer_adaylar_*.csv   : Olası çifte dizinlenmiş ikizler + dışlama önerisi (YALNIZ RAPOR).
   • veri_kalite_raporu_*.txt : Alan doluluk oranları ve dağılımlar (yöntem/doğrulama).
   • cr_ayristirma_raporu_*.txt : WoS CR satırlarının ayrıştırma dökümü (kanonik/normalize/ham).
   • yazar_varyant_adaylari_*.csv : ASCII/Türkçe yazım ikizi yazar adları (YALNIZ RAPOR).
   • vosviewer_yazar_esanlamlilari_*.txt : VOSviewer eşanlamlılar dosyası iskeleti.
   • BENIOKU_ciktilar.txt     : Bu dosyaların açıklaması. · calistirma.log : ayrıntılı günlük.

YAZAR ADI NORMALİZASYONU
   Yazar adları çıktılara Türkçe-duyarlı başlık durumuyla yazılır (ör. tümüyle
   büyük harfli "ADI SOYADI" → "Adı Soyadı"); böylece aynı adın yazım
   varyantları eş-yazarlık ağında tek düğümde birleşir.
   "Çıktı ve Ağ" sekmesinden kapatılabilir. Kimlik (ORCID) birleştirmesi değişmez.

VOSviewer / bibliometrix
   VOSviewer: Create > Map based on bibliographic data > Web of Science > trdizin_wos_*.txt
   bibliometrix (R): convert2df("trdizin_wos_*.txt", dbsource="wos", format="plaintext")

NOTLAR
   • Sayfa sınırı yoktur (tüm sonuçlar çekilir). "Azami sayfa" yalnızca test içindir.
   • TR Dizin API'si sunucu-tarafı alan/boole araması desteklemediğinden kapsam istemci-
     tarafında uygulanır (kanıt çalışma üst-verisine yazılır).
   • Çıktı adlarındaki "trdizin" öneki verinin kaynağını (TR Dizin) belirtir.
"""


class Ipucu:
    """Bir '?' rozetine fareyle gelince (ya da tıklayınca) açılan açıklama balonu."""

    def __init__(self, widget: tk.Widget, metin: str) -> None:
        self.widget = widget
        self.metin = metin
        self.pencere = None
        widget.bind("<Enter>", self._goster)
        widget.bind("<Leave>", self._gizle)
        widget.bind("<Button-1>", self._degistir)

    def _goster(self, _=None) -> None:
        if self.pencere is not None or not self.metin:
            return
        try:
            x = self.widget.winfo_rootx() + 18
            y = self.widget.winfo_rooty() + 20
            self.pencere = tk.Toplevel(self.widget)
            self.pencere.wm_overrideredirect(True)
            self.pencere.wm_geometry(f"+{x}+{y}")
            tk.Label(self.pencere, text=self.metin, justify="left", background="#fffbe6",
                     foreground="#1a1a1a", relief="solid", borderwidth=1,
                     wraplength=340, padx=8, pady=6).pack()
        except tk.TclError:
            self.pencere = None

    def _gizle(self, _=None) -> None:
        if self.pencere is not None:
            try:
                self.pencere.destroy()
            except tk.TclError:
                pass
            self.pencere = None

    def _degistir(self, _=None) -> None:
        if self.pencere is not None:
            self._gizle()
        else:
            self._goster()


class KuyrukGunlukIsleyici(logging.Handler):
    """Günlük kayıtlarını arayüze iletmek için bir kuyruğa yazan işleyici."""

    def __init__(self, kuyruk: "queue.Queue") -> None:
        super().__init__()
        self.kuyruk = kuyruk

    def emit(self, kayit: logging.LogRecord) -> None:
        try:
            self.kuyruk.put(("log", self.format(kayit)))
        except Exception:  # arayüz kapanırken sessiz geç
            pass


class Uygulama:
    """Ana pencere ve form mantığı."""

    def __init__(self, kok: tk.Tk) -> None:
        self.kok = kok
        kok.title(f"VeriKöprü · TR Dizin bibliyometri — {SURUM}")
        kok.minsize(820, 700)

        self.kuyruk: "queue.Queue" = queue.Queue()
        self.iptal_olayi: "threading.Event | None" = None
        self.calisiyor = False
        self._calisan_komut: "str | None" = None
        self._son_cikti: "Path | None" = None
        self._kapaniyor = False
        self._after_id: "str | None" = None

        self._degiskenleri_kur()
        self._arayuzu_kur()
        kok.protocol("WM_DELETE_WINDOW", self._kapat)
        self._after_id = kok.after(100, self._kuyrugu_isle)

    # --- Değişkenler -------------------------------------------------------

    def _degiskenleri_kur(self) -> None:
        v = Ayarlar()  # varsayılanlar
        self.komut = tk.StringVar(value="cek")
        self.mantik = tk.StringVar(value=v.mantik)
        # Alan kapsamı: çoklu seçim (varsayılan başlık + anahtar kelime).
        varsayilan_alanlar = set(yapilandirma.kapsam_alanlari(v.alan_kapsami))
        self.kapsam_var = {a: tk.BooleanVar(value=(a in varsayilan_alanlar))
                           for a, _ in KAPSAM_ALANLARI}
        self.kapsam_herhangi = tk.BooleanVar(value=(v.alan_kapsami == "herhangi"))
        self.sirala = tk.StringVar(value=v.sirala)
        self.limit = tk.StringVar(value=str(v.limit))
        self.ham_json = tk.StringVar(value="")
        self.haric_dosya = tk.StringVar(value="")

        self.yil_min = tk.StringVar(value="")
        self.yil_max = tk.StringVar(value="")
        self.dil_tur = tk.BooleanVar(value=False)
        self.dil_eng = tk.BooleanVar(value=False)
        self.dil_diger = tk.StringVar(value="")
        self.erisim = tk.StringVar(value="")
        self.turler = tk.StringVar(value="")
        # Yayın türü (publicationType) çoklu seçimi + serbest ekleme.
        self.yayin_turu_var = {deger: tk.BooleanVar(value=False) for deger, _ in YAYIN_TURLERI}
        self.yayin_diger = tk.StringVar(value="")
        self.retracted_dahil = tk.BooleanVar(value=False)
        self.ad_norm = tk.BooleanVar(value=True)
        self.yazar_birlestir = tk.BooleanVar(value=False)

        self.out_dir = tk.StringVar(value="")  # temel klasör; ilk çalıştırmada sorulur
        self.kayit_yeri_secildi = False
        self.otomatik_cikti = tk.BooleanVar(value=True)
        self.cikti_var = {b: tk.BooleanVar(value=(b in servis.VARSAYILAN_CIKTILAR["tumu"]))
                          for b in CIKTI_SIRA}
        self.de_dili = tk.StringVar(value=v.de_dili)
        self.tercih_dili = tk.StringVar(value=v.tercih_dili)
        self.ris = tk.BooleanVar(value=False)
        self.referans_cek = tk.BooleanVar(value=False)
        self.max_pages = tk.StringVar(value="")
        self.dry_run = tk.BooleanVar(value=False)
        self.istek_bekleme = tk.StringVar(value=str(v.istek_bekleme))
        self.azami_deneme = tk.StringVar(value=str(v.azami_deneme))
        self.zaman_asimi = tk.StringVar(value=str(v.zaman_asimi))
        self.devam = tk.BooleanVar(value=False)
        self.ayrintili = tk.BooleanVar(value=False)

        # Görünüm modu (sistem/açık/koyu): tercih küçük bir dosyada saklanır.
        kayitli = ""
        try:
            kayitli = GORUNUM_DOSYASI.read_text(encoding="utf-8").strip()
        except OSError:
            pass
        self.gorunum = tk.StringVar(value=kayitli if kayitli in PALETLER or
                                    kayitli == "sistem" else "sistem")
        self._metin_kutulari = []  # görünüm değişiminde yeniden renklendirilecek tk.Text'ler
        self._metin_varsayilanlari = {}  # widget -> (bg, fg, insert) sistem değerleri

    # --- Arayüz kurulumu ---------------------------------------------------

    def _arayuzu_kur(self) -> None:
        try:
            stil = ttk.Style()
            if sys.platform == "darwin" and "aqua" in stil.theme_names():
                stil.theme_use("aqua")
        except Exception:
            pass

        ust = ttk.Frame(self.kok, padding=(10, 8))
        ust.pack(fill="x")
        ttk.Label(ust, text="İşlem:").pack(side="left")
        for deger, etiket in (("cek", "Veri çek (arama + tüm çıktılar)"),
                              ("donustur", "Kayıtlı veriyi dönüştür")):
            ttk.Radiobutton(ust, text=etiket, value=deger, variable=self.komut,
                            command=self._komut_degisti).pack(side="left", padx=8)
        self._yardim(ust,
                     "Veri çek: TR Dizin'den arama yapıp tüm çıktıları (WoS metni dahil) üretir — "
                     "asıl kullanım.\nKayıtlı veriyi dönüştür: daha önce çekilmiş bir ham JSON'u "
                     "yeniden çekmeden WoS/atıf biçimlerine çevirir ('Arama' sekmesinde dosyayı seçin).").pack(side="left", padx=6)
        # Ayar profili (kaydet/yükle) — sağda.
        self._yardim(ust, "Tüm arama ayarlarını bir profil dosyasına kaydedip sonra yükleyebilirsiniz "
                     "(yöntem şeffaflığı + kolaylık). Kaydedilen dosya komut satırında '--config' ile "
                     "de kullanılır.").pack(side="right", padx=(4, 6))
        ttk.Button(ust, text="Ayarları yükle…", command=self._ayarlari_yukle).pack(side="right", padx=2)
        ttk.Button(ust, text="Ayarları kaydet…", command=self._ayarlari_kaydet).pack(side="right", padx=2)
        ttk.Button(ust, text="Sihirbazla başlat…",
                   command=self._sihirbaz_baslat).pack(side="right", padx=(2, 10))
        self._yardim(ust, "Sihirbaz: çekime başlamadan önce adım adım sorularla (terimler → "
                     "arama alanları → filtreler → kayıt yeri → özet) ayarları kurar ve çekimi "
                     "başlatır. Yeni başlayanlar için önerilen yoldur.").pack(side="right")

        self.defter = defter = ttk.Notebook(self.kok)
        defter.pack(fill="both", expand=False, padx=10)
        self._arama_sekmesi(defter)
        self._filtre_sekmesi(defter)
        self._cikti_sekmesi(defter)
        self._yardim_sekmesi(defter)
        self._menu_kur()

        # Düğmeler + ilerleme
        alt = ttk.Frame(self.kok, padding=(10, 6))
        alt.pack(fill="x")
        self.calistir_dugme = ttk.Button(alt, text="Çalıştır", command=self._calistir)
        self.calistir_dugme.pack(side="left")
        self.durdur_dugme = ttk.Button(alt, text="Durdur", command=self._durdur, state="disabled")
        self.durdur_dugme.pack(side="left", padx=6)
        self.ac_dugme = ttk.Button(alt, text="Çıktı klasörünü aç", command=self._ciktiyi_ac,
                                   state="disabled")
        self.ac_dugme.pack(side="left", padx=6)
        self.ilerleme = ttk.Progressbar(alt, mode="indeterminate", length=180)
        self.ilerleme.pack(side="right")

        # Günlük
        gunluk_cer = ttk.LabelFrame(self.kok, text="Günlük", padding=(8, 4))
        gunluk_cer.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.gunluk_kutusu = scrolledtext.ScrolledText(gunluk_cer, height=12, wrap="word",
                                                       state="disabled")
        self.gunluk_kutusu.pack(fill="both", expand=True)

        self._komut_degisti()
        self._otomatik_degisti()
        self._herhangi_degisti()

        # Görünüm: yeniden renklendirilecek metin kutuları + kayıtlı modu uygula.
        self._metin_kutulari = [self.terimler_kutusu, self.faset_kutusu,
                                self.gunluk_kutusu, self._yardim_kutusu]
        for kutu in self._metin_kutulari:
            self._metin_varsayilanlari[kutu] = (
                kutu.cget("background"), kutu.cget("foreground"),
                kutu.cget("insertbackground"),
            )
        self._varsayilan_kok_bg = self.kok.cget("background")
        try:
            self._varsayilan_tema = ttk.Style().theme_use()
        except tk.TclError:
            self._varsayilan_tema = "default"
        if self.gorunum.get() != "sistem":
            self._gorunumu_uygula()

    def _yardim(self, ana: tk.Widget, metin: str) -> ttk.Label:
        """Tooltip'li bir '?' yardım rozeti oluşturur (yerleştirme çağırana ait)."""
        rozet = ttk.Label(ana, text="?", foreground="#0a58ca", cursor="question_arrow",
                          font=("", 11, "bold"))
        Ipucu(rozet, metin)
        return rozet

    def _satir(self, ana: ttk.Frame, satir: int, etiket: str, widget: tk.Widget,
               ipucu: str = "") -> None:
        ttk.Label(ana, text=etiket).grid(row=satir, column=0, sticky="w", padx=4, pady=3)
        widget.grid(row=satir, column=1, sticky="w", padx=4, pady=3)
        if ipucu:
            self._yardim(ana, ipucu).grid(row=satir, column=2, sticky="w", padx=4)

    def _arama_sekmesi(self, defter: ttk.Notebook) -> None:
        cer = ttk.Frame(defter, padding=10)
        defter.add(cer, text="Arama")

        terim_bas = ttk.Frame(cer)
        terim_bas.grid(row=0, column=0, columnspan=3, sticky="w", padx=4)
        ttk.Label(terim_bas, text="Arama terimleri (her satıra bir terim):").pack(side="left")
        self._yardim(terim_bas,
                     "Aramak istediğiniz konuyu/terimleri her satıra bir tane yazın. Çok kelimeli "
                     "terimler tamlama olarak aranır (ör. 'iklim değişikliği'). Birden çok terim verirseniz "
                     "her biri ayrı çekilip id ile birleştirilir (tekilleştirilir).").pack(side="left", padx=4)
        self.terimler_kutusu = tk.Text(cer, height=4, width=60)
        self.terimler_kutusu.grid(row=1, column=0, columnspan=3, sticky="we", padx=4, pady=(0, 6))

        ttk.Label(cer, text="(Her terimi ayrı satıra yazın; her biri ayrı çekilip birleştirilir.)",
                  foreground="#666").grid(row=2, column=0, columnspan=3, sticky="w", padx=4)

        self._satir(cer, 3, "Birleşim mantığı:",
                    ttk.Combobox(cer, textvariable=self.mantik, width=12, state="readonly",
                                 values=sorted(yapilandirma.MANTIK_SECENEKLERI)),
                    "VEYA: terimlerden herhangi biri · VE: hepsi")

        # Alan kapsamı — çoklu seçim (hangi alanlarda aransın).
        kapsam_bas = ttk.Frame(cer)
        kapsam_bas.grid(row=4, column=0, sticky="nw", padx=4, pady=(8, 2))
        ttk.Label(kapsam_bas, text="Alan kapsamı:").pack(side="left")
        self._yardim(kapsam_bas,
                     "Terimlerin kaydın HANGİ alanlarında aranacağı. Birden çok kutu işaretleyebilirsiniz; "
                     "bir kayıt, terimi seçili alanlardan herhangi birinde taşıyorsa dâhil edilir. "
                     "İki dilli (TR+EN) alanlara birlikte bakılır. 'Herhangi' tüm alanları kapsar. "
                     "Varsayılan: Başlık + Anahtar kelimeler.\n\n"
                     "• Başlık: yayın başlığı\n• Anahtar kelimeler: yazar anahtar kelimeleri\n"
                     "• Özet: özet metni\n• Yazar: yazar adları\n• Dergi: dergi adı").pack(side="left", padx=4)
        kapsam_cer = ttk.Frame(cer)
        kapsam_cer.grid(row=4, column=1, columnspan=2, sticky="w", pady=(8, 2))
        self.kapsam_kutulari = {}
        for i, (alan, etiket) in enumerate(KAPSAM_ALANLARI):
            cb = ttk.Checkbutton(kapsam_cer, text=etiket, variable=self.kapsam_var[alan],
                                 command=self._kapsam_degisti)
            cb.grid(row=i // 3, column=i % 3, sticky="w", padx=4)
            self.kapsam_kutulari[alan] = cb
        ttk.Checkbutton(kapsam_cer, text="Herhangi (tüm alanlar)", variable=self.kapsam_herhangi,
                        command=self._herhangi_degisti).grid(
            row=2, column=0, columnspan=3, sticky="w", padx=4, pady=(2, 0))
        ttk.Label(cer, text="Birden çok seçilebilir. İki dilli (TR+EN) alanlara birlikte bakılır. "
                            "Varsayılan: Başlık + Anahtar kelimeler.",
                  foreground="#666", wraplength=460, justify="left").grid(
            row=5, column=0, columnspan=3, sticky="w", padx=4)

        self._satir(cer, 6, "Sıralama:",
                    ttk.Combobox(cer, textvariable=self.sirala, width=26,
                                 values=["publicationYear-DESC", "publicationYear-ASC",
                                         "relevance-DESC", "orderCitationCount-DESC"]),
                    "API'den gelen kayıtların sırası. publicationYear-DESC: en yeni önce. "
                    "relevance-DESC: ilgiye göre. orderCitationCount-DESC: en çok atıf alan önce. "
                    "Tüm kayıtlar çekildiğinden sıra yalnızca işlenme düzenini etkiler.")
        self._satir(cer, 7, "Sayfa boyutu (limit):",
                    ttk.Entry(cer, textvariable=self.limit, width=8),
                    "Her API isteğinde kaç kayıt çekileceği. Sunucu üst sınırı 100'dür; "
                    "normalde değiştirmenize gerek yoktur.")

        ham_bas = ttk.Frame(cer)
        ham_bas.grid(row=8, column=0, sticky="w", padx=4, pady=(10, 3))
        self.ham_etiket = ttk.Label(ham_bas, text="Ham JSON (Dönüştür için):")
        self.ham_etiket.pack(side="left")
        self._yardim(ham_bas, "Yalnızca 'Kayıtlı veriyi dönüştür' işleminde kullanılır: daha önce "
                     "kaydedilmiş bir trdizin_ham_*.json dosyasını seçin; yeniden çekmeden WoS/atıf "
                     "çıktıları üretilir.").pack(side="left", padx=4)
        ham_cer = ttk.Frame(cer)
        ham_cer.grid(row=8, column=1, columnspan=2, sticky="we", pady=(10, 3))
        self.ham_giris = ttk.Entry(ham_cer, textvariable=self.ham_json, width=40)
        self.ham_giris.pack(side="left", fill="x", expand=True)
        self.ham_gozat = ttk.Button(ham_cer, text="Gözat…", command=self._ham_sec)
        self.ham_gozat.pack(side="left", padx=4)

        # İki aşamalı iş akışının 2. aşaması: dışlama listesi (isteğe bağlı).
        haric_bas = ttk.Frame(cer)
        haric_bas.grid(row=9, column=0, sticky="w", padx=4, pady=3)
        ttk.Label(haric_bas, text="Dışlanacak kimlikler (isteğe bağlı):").pack(side="left")
        self._yardim(haric_bas,
                     "İki aşamalı iş akışının temizleme adımı: geniş çekimden sonra "
                     "eleme_listesi ve mukerrer_adaylar dosyalarını gözden geçirin; "
                     "analize girmeyecek (yanlış-pozitif / mükerrer) kayıtların id'lerini "
                     "satır başına bir kimlik olacak biçimde bir metin dosyasına yazın "
                     "('#' ile yorum eklenebilir) ve burada seçin. Dışlananlar TÜM "
                     "çıktılardan (kenar dosyaları dahil) düşülür, üst-veriye yazılır ve "
                     "klasör 'temiz-<tarih>' olarak adlandırılır.").pack(side="left", padx=4)
        haric_cer = ttk.Frame(cer)
        haric_cer.grid(row=9, column=1, columnspan=2, sticky="we", pady=3)
        self.haric_giris = ttk.Entry(haric_cer, textvariable=self.haric_dosya, width=40)
        self.haric_giris.pack(side="left", fill="x", expand=True)
        self.haric_gozat = ttk.Button(haric_cer, text="Gözat…", command=self._haric_sec)
        self.haric_gozat.pack(side="left", padx=4)

    def _haric_sec(self) -> None:
        yol = filedialog.askopenfilename(
            title="Dışlanacak kimlikler dosyasını seçin (satır başına bir id)",
            filetypes=[("Metin", "*.txt"), ("Tümü", "*.*")])
        if yol:
            self.haric_dosya.set(yol)

    def _filtre_sekmesi(self, defter: ttk.Notebook) -> None:
        cer = ttk.Frame(defter, padding=10)
        defter.add(cer, text="Filtreler")

        ttk.Label(cer, text="(Filtreler isteğe bağlıdır; boş bırakılanlar uygulanmaz.)",
                  foreground="#666").grid(row=0, column=0, columnspan=3, sticky="w", padx=4, pady=(0, 4))
        self._satir(cer, 1, "Yıl (en küçük):", ttk.Entry(cer, textvariable=self.yil_min, width=8),
                    "Yalnızca bu yıl ve sonrası dâhil edilir. Boş = sınır yok.")
        self._satir(cer, 2, "Yıl (en büyük):", ttk.Entry(cer, textvariable=self.yil_max, width=8),
                    "Yalnızca bu yıl ve öncesi dâhil edilir. Boş = sınır yok.")

        ttk.Label(cer, text="Dil:").grid(row=3, column=0, sticky="w", padx=4, pady=3)
        dil_cer = ttk.Frame(cer)
        dil_cer.grid(row=3, column=1, columnspan=2, sticky="w")
        ttk.Checkbutton(dil_cer, text="Türkçe (TUR)", variable=self.dil_tur).pack(side="left")
        ttk.Checkbutton(dil_cer, text="İngilizce (ENG)", variable=self.dil_eng).pack(side="left", padx=6)
        ttk.Label(dil_cer, text="diğer:").pack(side="left")
        ttk.Entry(dil_cer, textvariable=self.dil_diger, width=12).pack(side="left", padx=4)
        self._yardim(dil_cer, "Yayın dilini süzer (birincil dile göre: Fransızca bir makale "
                     "İngilizce özeti olsa da İngilizce sayılmaz). Hiçbiri seçili değilse tüm "
                     "diller dâhildir. 'diğer' kutusuna virgülle ek dil kodları (ör. GER) "
                     "yazılabilir.").pack(side="left", padx=6)

        self._satir(cer, 4, "Erişim türü:",
                    ttk.Combobox(cer, textvariable=self.erisim, width=12, state="readonly",
                                 values=["", "OPEN", "CLOSED"]),
                    "OPEN: açık erişim · CLOSED: kapalı · boş: hepsi.")
        self._satir(cer, 5, "Belge türleri:",
                    ttk.Entry(cer, textvariable=self.turler, width=30),
                    "Virgülle ayrılmış belge türleri (docType; ör. PAPER, PROJECT). Boş = tüm türler. "
                    "Gerçek tür değerleri ham havuz bağlam dosyasından görülebilir.")

        # Yayın türü (publicationType) — külliyat tanımı için asıl tür ayrımı.
        yt_bas = ttk.Frame(cer)
        yt_bas.grid(row=6, column=0, sticky="nw", padx=4, pady=(6, 0))
        ttk.Label(yt_bas, text="Yayın türü:").pack(side="left")
        yt_cer = ttk.Frame(cer)
        yt_cer.grid(row=6, column=1, columnspan=2, sticky="w", pady=(6, 0))
        for i, (deger, etiket) in enumerate(YAYIN_TURLERI):
            ttk.Checkbutton(yt_cer, text=etiket, variable=self.yayin_turu_var[deger]).grid(
                row=i // 3, column=i % 3, sticky="w", padx=4, pady=1)
        yt_alt = ttk.Frame(cer)
        yt_alt.grid(row=7, column=1, columnspan=2, sticky="w")
        ttk.Label(yt_alt, text="diğer:").pack(side="left")
        ttk.Entry(yt_alt, textvariable=self.yayin_diger, width=24).pack(side="left", padx=4)
        self._yardim(yt_alt, "Yayın türünü (publicationType) süzer; araştırma makalesi/derleme "
                     "ayrımı bu alandadır ve 'Belge türleri'nden (docType) farklıdır. Hiçbiri "
                     "seçili değilse tüm türler dâhildir. Külliyat tanımı için genellikle "
                     "Araştırma + Derleme seçilir. 'diğer' kutusuna virgülle ek değerler "
                     "(ör. REPORT) yazılabilir.").pack(side="left", padx=6)
        retracted_cer = ttk.Frame(cer)
        retracted_cer.grid(row=8, column=0, columnspan=3, sticky="w", padx=4, pady=(2, 0))
        ttk.Checkbutton(retracted_cer, text="Geri çekilmiş (RETRACTED) kayıtları dahil et",
                        variable=self.retracted_dahil).pack(side="left")
        self._yardim(retracted_cer, "Geri çekilmiş yayınlar varsayılan olarak DIŞLANIR ve "
                     "dışlanan sayı günlüğe yazılır. Bu kutu işaretlenirse külliyatta "
                     "tutulurlar.").pack(side="left", padx=6)

        faset_bas = ttk.Frame(cer)
        faset_bas.grid(row=9, column=0, columnspan=3, sticky="w", padx=4, pady=(10, 0))
        ttk.Label(faset_bas, text="API fasetleri (her satıra ANAHTAR=DEGER):").pack(side="left")
        self._yardim(faset_bas, "Sunucu-tarafı daraltma: API'ye gönderilen faset filtreleri. "
                     "Yukarıdaki istemci filtrelerinden farklı olarak çekmeyi en baştan daraltır. "
                     "Örnek: facet-database=SOCIAL (sosyal bilimler), facet-database=SCIENCE.").pack(side="left", padx=4)
        self.faset_kutusu = tk.Text(cer, height=4, width=50)
        self.faset_kutusu.grid(row=10, column=0, columnspan=3, sticky="we", padx=4)
        ttk.Label(cer, text="örn. facet-database=SOCIAL", foreground="#666").grid(
            row=11, column=0, columnspan=3, sticky="w", padx=4)

    def _cikti_sekmesi(self, defter: ttk.Notebook) -> None:
        cer = ttk.Frame(defter, padding=10)
        defter.add(cer, text="Çıktı ve Ağ")

        def _onay(satir, metin, degisken, yardim, komut=None, span=2):
            """Bir onay kutusu + yanına '?' yardım rozeti yerleştirir."""
            ttk.Checkbutton(cer, text=metin, variable=degisken, command=komut).grid(
                row=satir, column=0, columnspan=span, sticky="w", padx=4)
            self._yardim(cer, yardim).grid(row=satir, column=2, sticky="w", padx=4)

        cikti_yol = ttk.Frame(cer)
        cikti_yol.grid(row=0, column=0, columnspan=3, sticky="we", pady=(0, 2))
        ttk.Label(cikti_yol, text="Kayıt (temel) klasörü:").pack(side="left")
        ttk.Entry(cikti_yol, textvariable=self.out_dir, width=30).pack(side="left", padx=4)
        ttk.Button(cikti_yol, text="Gözat…", command=self._klasor_sec).pack(side="left")
        self._yardim(cikti_yol,
                     "Sonuçların kaydedileceği temel klasör. Boş bırakılırsa çalıştırırken sorulur. "
                     "Her arama, bu klasörde tarih-saat ve arama sözcüğüyle adlandırılmış AYRI bir "
                     "alt-klasöre yazılır (ör. .../20250115-103000_deprem/). Böylece aramalar "
                     "birbirine karışmaz.").pack(side="left", padx=6)
        ttk.Label(cer, text="Her arama ayrı bir alt-klasöre yazılır (tarih-saat_sözcük).",
                  foreground="#666").grid(row=1, column=0, columnspan=3, sticky="w", padx=4, pady=(0, 6))

        _onay(2, "Çıktıları otomatik seç (aşamaya göre — önerilen)", self.otomatik_cikti,
              "İşaretliyken her aşama kendi standart çıktılarını üretir (önerilen). Kapatırsanız "
              "üretilecek bileşenleri aşağıdan elle seçersiniz.", komut=self._otomatik_degisti)
        bilesen_cer = ttk.Frame(cer)
        bilesen_cer.grid(row=3, column=0, columnspan=2, sticky="w", padx=20)
        self.cikti_kutulari = {}
        for i, b in enumerate(CIKTI_SIRA):
            cb = ttk.Checkbutton(bilesen_cer, text=CIKTI_ETIKET[b], variable=self.cikti_var[b])
            cb.grid(row=i // 2, column=i % 2, sticky="w", padx=4, pady=1)
            self.cikti_kutulari[b] = cb
        self._yardim(cer,
                     "Üretilecek dosyalar:\n"
                     "• WoS metni: VOSviewer/bibliometrix girdisi (asıl analiz dosyası).\n"
                     "• Sayımlar: SÜZÜLMÜŞ külliyat sayımları (yazar/kurum/dergi/yıl/tür) — performans.\n"
                     "• Düz CSV: Excel tablosu (hızlı gözden geçirme).\n"
                     "• Ham havuz bağlamı: İKİNCİL — API ham havuz sayımları (süzülmüşü tarif etmez).\n"
                     "• Ham JSON: tam kayıtlar (yeniden-üretim).\n"
                     "• Atıf ağı: giden kenarlar (kaynak→hedef) + AYRI gelen atıf dosyası.\n"
                     "• Mükerrer aday raporu: olası çifte dizinlenmiş ikizler (yalnız rapor).\n"
                     "• Veri kalitesi raporu: alan doluluk oranları ve dağılımlar.\n"
                     "• Çalışma üst-verisi: sorgu/filtre/erişim tarihi (makale yöntemi).").grid(
            row=3, column=2, sticky="w", padx=4)

        ttk.Separator(cer, orient="horizontal").grid(row=4, column=0, columnspan=3, sticky="we", pady=8)

        self._satir(cer, 5, "Anahtar kelime dili (DE):",
                    ttk.Combobox(cer, textvariable=self.de_dili, width=10, state="readonly",
                                 values=sorted(yapilandirma.DE_DILLERI)),
                    "WoS DE alanına yazılacak anahtar kelimelerin dili. 'ikisi' = tüm diller birleşik "
                    "(eş-sözcük analizi için önerilir).")
        self._satir(cer, 6, "Başlık/özet tercih dili:",
                    ttk.Combobox(cer, textvariable=self.tercih_dili, width=10,
                                 values=["TUR", "ENG"]),
                    "İki dilli kayıtlarda WoS başlığı (TI) ve özeti (AB) için tercih edilen dil; "
                    "o dil yoksa diğeri kullanılır.")
        _onay(7, "RIS de üret", self.ris,
              "WoS metnine ek olarak RIS dosyası da üretir (Zotero/EndNote/Mendeley içe aktarımı için).")
        _onay(8, "Yazar adlarını normalize et (önerilen)", self.ad_norm,
              "Yazar adlarını Türkçe-duyarlı başlık durumuna çevirir (ör. tümüyle büyük "
              "harfli \"ADI SOYADI\" → \"Adı Soyadı\"); aynı adın BÜYÜK-HARF ve karışık "
              "yazımları eş-yazarlık "
              "ağında tek düğümde birleşir. Yalnız yazımı değiştirir; kimlik (ORCID) "
              "birleştirmesini etkilemez.", span=3)
        _onay(9, "Yazar varyantlarını otomatik birleştir (Türkçe/ASCII ikizler)",
              self.yazar_birlestir,
              "Türkçe/ASCII yazım ikizi yazar adlarını çıktılarda otomatik birleştirir "
              "(yalnızca Türkçe karakter farkı taşıyan yazım ikizlerini; hedef Türkçe-karakterli "
              "biçim). Ham JSON "
              "orijinal adlarla kalır; yapılan birleştirme günlüğe ve üst-veriye yazılır. "
              "Kapalıyken yalnızca aday raporu üretilir.", span=3)
        _onay(10, "Referansları yeniden çek (yavaş; genelde gereksiz)", self.referans_cek,
              "Atıf ağı için referansları tekil-kayıt uç noktasından yeniler. Arama yanıtı zaten "
              "referans içerdiğinden çoğu durumda GEREKSİZDİR ve yavaştır (kayıt başına bir istek).", span=3)

        self._satir(cer, 11, "Azami sayfa (test):",
                    ttk.Entry(cer, textvariable=self.max_pages, width=8),
                    "YALNIZCA test için: sorgu başına çekilecek sayfa sayısını sınırlar. "
                    "Boş = SINIRSIZ (tüm sonuçlar). Gerçek analizde boş bırakın.")
        self._satir(cer, 12, "İstek arası bekleme (sn):",
                    ttk.Entry(cer, textvariable=self.istek_bekleme, width=8),
                    "API'ye nazik davranmak için istekler arası bekleme. Varsayılan 1.0 sn; "
                    "düşürmek sunucuya yük bindirir.")
        self._satir(cer, 13, "Azami yeniden deneme:",
                    ttk.Entry(cer, textvariable=self.azami_deneme, width=8),
                    "Ağ hatası/zaman aşımı/5xx durumunda üstel geri çekilmeyle kaç kez yeniden denensin.")
        self._satir(cer, 14, "Zaman aşımı (sn):",
                    ttk.Entry(cer, textvariable=self.zaman_asimi, width=8),
                    "Tek bir API isteğinin azami süresi.")
        _onay(15, "Yalnızca ilk sayfa (deneme)", self.dry_run,
              "Hızlı deneme: yalnızca ilk sayfayı çekip özet üretir; tam çekim yapmaz.")
        _onay(16, "Önceki yarım çekimden devam et", self.devam,
              "Kesintiye uğramış bir çekimi kaldığı yerden sürdürür (denetim noktası temel klasörde tutulur).")
        _onay(17, "Ayrıntılı günlük", self.ayrintili,
              "Günlüğe DEBUG düzeyinde ek ayrıntı yazar (sorun çözme için).")

    def _yardim_sekmesi(self, defter: ttk.Notebook) -> None:
        cer = ttk.Frame(defter, padding=8)
        defter.add(cer, text="Yardım")
        self._yardim_sekme = cer  # menüden "Yardım" buraya getirir
        kutu = scrolledtext.ScrolledText(cer, height=16, wrap="word")
        kutu.pack(fill="both", expand=True)
        kutu.insert("1.0", YARDIM_METNI)
        kutu.configure(state="disabled")
        self._yardim_kutusu = kutu  # görünüm değişiminde renklendirilir

    # --- Menü çubuğu -------------------------------------------------------

    def _menu_kur(self) -> None:
        """Türkçe menü çubuğunu kurar (Dosya / Düzen / Pencere / Yardım).

        macOS'ta ilk menü uygulama menüsü olur; 'Hakkında' ve 'Yardım' öğeleri
        uygulama içeriğine bağlanır. Windows/Linux'ta da aynı Türkçe menüler
        gösterilir (uygun kısayol etiketleriyle).
        """
        mac = sys.platform == "darwin"
        menu = tk.Menu(self.kok)

        # Uygulama menüsü (yalnızca macOS): "VeriKöprü Hakkında" + sistemin
        # standart Hizmetler/Gizle/Çık öğeleri. Kendi 'Hakkında'mızı verince
        # sistemin sürüm gösteren varsayılan paneli devreden çıkar.
        if mac:
            uyg = tk.Menu(menu, name="apple")
            menu.add_cascade(menu=uyg)
            uyg.add_command(label="VeriKöprü Hakkında", command=self._hakkinda_goster)
            # Not: 'tk::mac::showHelp' KAYDEDİLMEZ ve Yardım menüsü name="help"
            # YAPILMAZ — aksi hâlde macOS, kendi eklediği "<Uygulama> Help" öğesiyle
            # bizim öğemizi Yardım menüsünde MÜKERRER gösterir.
            for ad, islev in (("tk::mac::standardAboutPanel", self._hakkinda_goster),
                              ("tk::mac::Quit", self._kapat)):
                try:
                    self.kok.createcommand(ad, islev)
                except tk.TclError:
                    pass

        # Dosya
        dosya = tk.Menu(menu, tearoff=0)
        dosya.add_command(label="Sihirbazla Başlat…", command=self._sihirbaz_baslat)
        dosya.add_separator()
        dosya.add_command(label="Ayarları Kaydet…", command=self._ayarlari_kaydet)
        dosya.add_command(label="Ayarları Yükle…", command=self._ayarlari_yukle)
        dosya.add_separator()
        dosya.add_command(label="Çıktı Klasörünü Aç", command=self._ciktiyi_ac)
        if not mac:  # macOS'ta Çıkış uygulama menüsündedir
            dosya.add_separator()
            dosya.add_command(label="Çıkış", accelerator="Ctrl+Q", command=self._kapat)
        menu.add_cascade(label="Dosya", menu=dosya)

        # Görünüm (sistem / açık / koyu)
        gorunum = tk.Menu(menu, tearoff=0)
        for deger, etiket in GORUNUM_MODLARI:
            gorunum.add_radiobutton(label=etiket, value=deger, variable=self.gorunum,
                                    command=self._gorunum_secildi)
        menu.add_cascade(label="Görünüm", menu=gorunum)

        # Düzen (odaktaki girdi/metin alanına standart düzenleme olayları)
        k = (lambda s: f"Command-{s}") if mac else (lambda s: f"Ctrl+{s}")
        duzen = tk.Menu(menu, tearoff=0)
        duzen.add_command(label="Geri Al", accelerator=k("Z"),
                          command=lambda: self._duzen_olayi("<<Undo>>"))
        duzen.add_command(label="Yinele", accelerator=("Shift-Command-Z" if mac else "Ctrl+Y"),
                          command=lambda: self._duzen_olayi("<<Redo>>"))
        duzen.add_separator()
        duzen.add_command(label="Kes", accelerator=k("X"),
                          command=lambda: self._duzen_olayi("<<Cut>>"))
        duzen.add_command(label="Kopyala", accelerator=k("C"),
                          command=lambda: self._duzen_olayi("<<Copy>>"))
        duzen.add_command(label="Yapıştır", accelerator=k("V"),
                          command=lambda: self._duzen_olayi("<<Paste>>"))
        duzen.add_separator()
        duzen.add_command(label="Tümünü Seç", accelerator=k("A"),
                          command=lambda: self._duzen_olayi("<<SelectAll>>"))
        menu.add_cascade(label="Düzen", menu=duzen)

        # Pencere (macOS'ta standart pencere listesi otomatik eklenir)
        if mac:
            pencere = tk.Menu(menu, name="window", tearoff=0)
            menu.add_cascade(label="Pencere", menu=pencere)

        # Yardım
        # Düz cascade (name="help" DEĞİL): macOS'un otomatik "Help" öğesi eklenmez.
        yardim = tk.Menu(menu, tearoff=0)
        yardim.add_command(label="Kullanım Kılavuzu", command=self._yardim_goster)
        if not mac:  # macOS'ta Hakkında uygulama menüsünde
            yardim.add_command(label="VeriKöprü Hakkında", command=self._hakkinda_goster)
        menu.add_cascade(label="Yardım", menu=yardim)

        self.kok.config(menu=menu)

    # --- Sihirbaz -----------------------------------------------------------

    def _sihirbaz_baslat(self) -> None:
        """Adım adım sorularla çekim kuran sihirbazı açar.

        Sorular: 1) arama terimleri, 2) arama alanları + mantık, 3) filtreler
        (yıl/dil/yayın türü), 4) kayıt yeri, 5) özet. "Çekimi Başlat" ana formu
        doldurur (ayarlar orada da görünür/düzenlenebilir kalır) ve çekimi başlatır.
        """
        if self.calisiyor:
            messagebox.showinfo("Sihirbaz", "Bir işlem sürerken sihirbaz açılamaz.")
            return
        sb = tk.Toplevel(self.kok)
        sb.title("VeriKöprü Sihirbazı")
        sb.transient(self.kok)
        sb.grab_set()
        sb.minsize(620, 480)
        p = PALETLER.get(self.gorunum.get())
        if p:
            sb.configure(bg=p["bg"])

        baslik = ttk.Label(sb, font=("", 14, "bold"))
        baslik.pack(anchor="w", padx=14, pady=(12, 2))
        aciklama = ttk.Label(sb, foreground="#888", wraplength=580, justify="left")
        aciklama.pack(anchor="w", padx=14)
        govde = ttk.Frame(sb, padding=14)
        govde.pack(fill="both", expand=True)

        # --- Sihirbaz durumu (yerel değişkenler) ---
        s_mantik = tk.StringVar(value="VEYA")
        s_kapsam = {a: tk.BooleanVar(value=(a in ("baslik", "anahtar_kelime")))
                    for a, _ in KAPSAM_ALANLARI}
        s_yil_min = tk.StringVar(value="")
        s_yil_max = tk.StringVar(value="")
        s_dil_tur = tk.BooleanVar(value=False)
        s_dil_eng = tk.BooleanVar(value=False)
        s_yayin = tk.StringVar(value="onerilen")  # onerilen / hepsi
        s_klasor = tk.StringVar(value=self.out_dir.get().strip())

        adimlar: list = []

        # Adım 1 — terimler
        a1 = ttk.Frame(govde)
        ttk.Label(a1, text="Hangi konuyu arayacaksınız? Her satıra bir terim yazın.\n"
                           "Çok kelimeli terimler tamlama olarak aranır.").pack(anchor="w")
        s_terim_kutusu = tk.Text(a1, height=8, width=60)
        s_terim_kutusu.pack(fill="both", expand=True, pady=6)
        if p:
            s_terim_kutusu.configure(bg=p["alan"], fg=p["fg"], insertbackground=p["fg"])
        mantik_cer = ttk.Frame(a1)
        mantik_cer.pack(anchor="w")
        ttk.Label(mantik_cer, text="Birden çok terim verdiyseniz:").pack(side="left")
        ttk.Radiobutton(mantik_cer, text="Herhangi biri geçsin (VEYA — önerilen)",
                        value="VEYA", variable=s_mantik).pack(side="left", padx=6)
        ttk.Radiobutton(mantik_cer, text="Hepsi geçsin (VE)",
                        value="VE", variable=s_mantik).pack(side="left")
        adimlar.append(("Arama terimleri",
                        "Külliyatınızı tanımlayan sözcük ya da tamlamalar.", a1))

        # Adım 2 — kapsam
        a2 = ttk.Frame(govde)
        ttk.Label(a2, text="Terimler kaydın NERESİNDE aransın? (birden çok seçilebilir)").pack(anchor="w")
        for alan, etiket in KAPSAM_ALANLARI:
            ttk.Checkbutton(a2, text=etiket, variable=s_kapsam[alan]).pack(anchor="w", padx=12, pady=2)
        ttk.Label(a2, foreground="#888",
                  text="Önerilen: Başlık + Anahtar kelimeler (konu odaklı, dar ve savunulabilir "
                       "bir külliyat verir).\nÖzet eklemek külliyatı genişletir.").pack(anchor="w", pady=6)
        adimlar.append(("Arama alanları", "Terimlerin denetleneceği alanlar.", a2))

        # Adım 3 — filtreler
        a3 = ttk.Frame(govde)
        yil_cer = ttk.Frame(a3)
        yil_cer.pack(anchor="w", pady=4)
        ttk.Label(yil_cer, text="Yıl aralığı (boş = sınırsız):").pack(side="left")
        ttk.Entry(yil_cer, textvariable=s_yil_min, width=7).pack(side="left", padx=4)
        ttk.Label(yil_cer, text="—").pack(side="left")
        ttk.Entry(yil_cer, textvariable=s_yil_max, width=7).pack(side="left", padx=4)
        dil_cer = ttk.Frame(a3)
        dil_cer.pack(anchor="w", pady=4)
        ttk.Label(dil_cer, text="Yayın dili:").pack(side="left")
        ttk.Checkbutton(dil_cer, text="Türkçe", variable=s_dil_tur).pack(side="left", padx=6)
        ttk.Checkbutton(dil_cer, text="İngilizce", variable=s_dil_eng).pack(side="left")
        ttk.Label(dil_cer, text="(hiçbiri seçilmezse tüm diller)",
                  foreground="#888").pack(side="left", padx=6)
        ttk.Label(a3, text="Yayın türü:").pack(anchor="w", pady=(8, 0))
        ttk.Radiobutton(a3, text="Yalnız araştırma makalesi + derleme (önerilen)",
                        value="onerilen", variable=s_yayin).pack(anchor="w", padx=12)
        ttk.Radiobutton(a3, text="Tüm yayın türleri (olgu sunumu, çeviri, mektup... dahil)",
                        value="hepsi", variable=s_yayin).pack(anchor="w", padx=12)
        ttk.Label(a3, foreground="#888",
                  text="Geri çekilmiş (RETRACTED) kayıtlar her durumda dışlanır; sayısı günlüğe "
                       "yazılır.").pack(anchor="w", pady=6)
        adimlar.append(("Filtreler", "Külliyatı sınırlandıran isteğe bağlı ölçütler.", a3))

        # Adım 4 — kayıt yeri
        a4 = ttk.Frame(govde)
        ttk.Label(a4, text="Sonuçlar nereye kaydedilsin? Her arama, bu klasörde tarih-saat ve "
                           "arama sözcüğüyle adlandırılmış AYRI bir alt-klasöre yazılır.").pack(anchor="w")
        yol_cer = ttk.Frame(a4)
        yol_cer.pack(anchor="w", fill="x", pady=8)
        ttk.Entry(yol_cer, textvariable=s_klasor, width=44).pack(side="left")

        def _klasor_sec_sb() -> None:
            yol = filedialog.askdirectory(parent=sb, title="Kayıt klasörü seçin",
                                          initialdir=s_klasor.get() or str(Path.home()))
            if yol:
                s_klasor.set(yol)
        ttk.Button(yol_cer, text="Gözat…", command=_klasor_sec_sb).pack(side="left", padx=6)
        adimlar.append(("Kayıt yeri", "Çıktıların yazılacağı temel klasör.", a4))

        # Adım 5 — özet
        a5 = ttk.Frame(govde)
        ozet_kutu = tk.Text(a5, height=12, width=70, state="disabled")
        ozet_kutu.pack(fill="both", expand=True)
        if p:
            ozet_kutu.configure(bg=p["alan"], fg=p["fg"])
        adimlar.append(("Özet", "Aşağıdaki ayarlarla çekim başlatılacak.", a5))

        # Sihirbaz metin kutuları da görünüm değişiminde renklensin; pencere
        # kapanınca listeden çıkarılır (yok edilmiş widget'a erişilmesin).
        for kutu in (s_terim_kutusu, ozet_kutu):
            self._metin_varsayilanlari.setdefault(kutu, (
                kutu.cget("background"), kutu.cget("foreground"),
                kutu.cget("insertbackground"),
            ))
            self._metin_kutulari.append(kutu)

        def _sihirbaz_kapandi(olay) -> None:
            if olay.widget is not sb:
                return  # <Destroy> her alt widget için de tetiklenir
            for kutu in (s_terim_kutusu, ozet_kutu):
                if kutu in self._metin_kutulari:
                    self._metin_kutulari.remove(kutu)
                self._metin_varsayilanlari.pop(kutu, None)
        sb.bind("<Destroy>", _sihirbaz_kapandi)

        # --- Gezinme ---
        nav = ttk.Frame(sb, padding=(14, 8))
        nav.pack(fill="x")
        geri_dugme = ttk.Button(nav, text="← Geri")
        geri_dugme.pack(side="left")
        ttk.Button(nav, text="İptal", command=sb.destroy).pack(side="left", padx=8)
        ileri_dugme = ttk.Button(nav, text="İleri →")
        ileri_dugme.pack(side="right")
        durum = {"adim": 0}

        def _terimler() -> list:
            return [s.strip() for s in s_terim_kutusu.get("1.0", "end").splitlines() if s.strip()]

        def _secili_kapsam() -> list:
            return [a for a, _ in KAPSAM_ALANLARI if s_kapsam[a].get()]

        def _ozeti_yaz() -> None:
            diller = [d for d, v in (("TUR", s_dil_tur), ("ENG", s_dil_eng)) if v.get()]
            satirlar = [
                "Terimler   : " + ", ".join(_terimler()),
                "Mantık     : " + ("herhangi biri (VEYA)" if s_mantik.get() == "VEYA" else "hepsi (VE)"),
                "Alanlar    : " + " + ".join(_secili_kapsam()),
                "Yıl aralığı: " + ((s_yil_min.get() or "—") + " ile " + (s_yil_max.get() or "—")),
                "Dil        : " + (", ".join(diller) if diller else "tümü"),
                "Yayın türü : " + ("araştırma + derleme" if s_yayin.get() == "onerilen"
                                   else "tümü"),
                "Kayıt yeri : " + s_klasor.get(),
                "",
                "Çekim boş sayfaya kadar sürer; ilerleme canlı günlükte görünür ve",
                "'Durdur' ile nazikçe iptal edilebilir (denetim noktasından sürdürülür).",
                "",
                "İpucu: Bu GENİŞ çekimdir. Bitince eleme_listesi dosyasını gözden",
                "geçirip dışlanacak id'lerle 'Dönüştür' aşamasını çalıştırarak",
                "analize verilecek TEMİZ sürümü üretin (Yardım: iki aşamalı iş akışı).",
            ]
            ozet_kutu.configure(state="normal")
            ozet_kutu.delete("1.0", "end")
            ozet_kutu.insert("1.0", "\n".join(satirlar))
            ozet_kutu.configure(state="disabled")

        def _dogrula(adim: int) -> bool:
            if adim == 0 and not _terimler():
                messagebox.showwarning("Sihirbaz", "En az bir arama terimi yazın.", parent=sb)
                return False
            if adim == 1 and not _secili_kapsam():
                messagebox.showwarning("Sihirbaz", "En az bir arama alanı seçin.", parent=sb)
                return False
            if adim == 2:
                for ad, deger in (("Yıl (en küçük)", s_yil_min.get()),
                                  ("Yıl (en büyük)", s_yil_max.get())):
                    if deger.strip() and not deger.strip().isdigit():
                        messagebox.showwarning("Sihirbaz", f"{ad} bir sayı olmalı.", parent=sb)
                        return False
            if adim == 3 and not s_klasor.get().strip():
                messagebox.showwarning("Sihirbaz", "Bir kayıt klasörü seçin.", parent=sb)
                return False
            return True

        def _goster(adim: int) -> None:
            durum["adim"] = adim
            ad, alt, cerceve = adimlar[adim]
            baslik.configure(text=f"Adım {adim + 1}/{len(adimlar)} — {ad}")
            aciklama.configure(text=alt)
            for _, _, c in adimlar:
                c.pack_forget()
            cerceve.pack(fill="both", expand=True)
            geri_dugme.configure(state=("normal" if adim > 0 else "disabled"))
            ileri_dugme.configure(text=("Çekimi Başlat" if adim == len(adimlar) - 1 else "İleri →"))
            if adim == len(adimlar) - 1:
                _ozeti_yaz()

        def _ileri() -> None:
            adim = durum["adim"]
            if not _dogrula(adim):
                return
            if adim < len(adimlar) - 1:
                _goster(adim + 1)
                return
            # Son adım: ana formu doldur ve çekimi başlat.
            veri = {
                "terimler": _terimler(),
                "mantik": s_mantik.get(),
                "alan_kapsami": "+".join(_secili_kapsam()),
                "yil_min": int(s_yil_min.get()) if s_yil_min.get().strip() else None,
                "yil_max": int(s_yil_max.get()) if s_yil_max.get().strip() else None,
                "diller": [d for d, v in (("TUR", s_dil_tur), ("ENG", s_dil_eng)) if v.get()],
                "yayin_turleri": (["RESEARCH", "COMPILATION"]
                                  if s_yayin.get() == "onerilen" else []),
                "retracted_dahil": False,
            }
            self._profili_forma_uygula(veri)
            self.out_dir.set(s_klasor.get().strip())
            self.kayit_yeri_secildi = True
            self.komut.set("cek")
            self._komut_degisti()
            sb.destroy()
            self._calistir()

        geri_dugme.configure(command=lambda: _goster(max(0, durum["adim"] - 1)))
        ileri_dugme.configure(command=_ileri)
        _goster(0)

    # --- Görünüm (açık/koyu) -----------------------------------------------

    def _gorunum_secildi(self) -> None:
        """Menüden görünüm değişince uygular ve tercihi saklar."""
        self._gorunumu_uygula()
        try:
            GORUNUM_DOSYASI.write_text(self.gorunum.get(), encoding="utf-8")
        except OSError:
            pass  # tercih saklanamadıysa görünüm yine de uygulanır

    def _gorunumu_uygula(self) -> None:
        """Seçili görünüm modunu tüm pencereye uygular.

        "sistem": platformun kendi teması (macOS'ta aqua — sistem açık/koyu
        ayarını izler). "acik"/"koyu": clam teması + özel palet; böylece mod,
        işletim sistemi ayarından bağımsız olarak her platformda aynı görünür.
        """
        mod = self.gorunum.get()
        stil = ttk.Style()
        if mod == "sistem":
            try:
                stil.theme_use(self._varsayilan_tema)
            except tk.TclError:
                pass
            # Açık/Koyu modun eklediği seçenek-veritabanı girdilerini temizle
            # (bu uygulamadaki tek option_add çağrıları Combobox listesi içindir).
            self.kok.option_clear()
            self.kok.configure(bg=self._varsayilan_kok_bg)
            for kutu in self._metin_kutulari:
                bg, fg, ins = self._metin_varsayilanlari.get(kutu, ("white", "black", "black"))
                try:
                    kutu.configure(bg=bg, fg=fg, insertbackground=ins)
                except tk.TclError:
                    pass
            return
        p = PALETLER[mod]
        try:
            stil.theme_use("clam")
        except tk.TclError:
            return
        stil.configure(".", background=p["bg"], foreground=p["fg"],
                       fieldbackground=p["alan"], bordercolor=p["kenar"],
                       lightcolor=p["bg"], darkcolor=p["bg"], troughcolor=p["vurgu"])
        for ad in ("TFrame", "TLabel", "TCheckbutton", "TRadiobutton", "TLabelframe",
                   "TLabelframe.Label"):
            stil.configure(ad, background=p["bg"], foreground=p["fg"])
        stil.configure("TButton", background=p["vurgu"], foreground=p["fg"])
        stil.map("TButton", background=[("active", p["secim"])])
        stil.map("TCheckbutton", background=[("active", p["bg"])])
        stil.map("TRadiobutton", background=[("active", p["bg"])])
        stil.configure("TNotebook", background=p["bg"])
        stil.configure("TNotebook.Tab", background=p["vurgu"], foreground=p["fg"])
        stil.map("TNotebook.Tab", background=[("selected", p["bg"])])
        for ad in ("TEntry", "TCombobox", "TSpinbox"):
            stil.configure(ad, fieldbackground=p["alan"], foreground=p["fg"],
                           insertcolor=p["fg"])
            stil.map(ad, fieldbackground=[("readonly", p["alan"])],
                     foreground=[("readonly", p["fg"])])
        stil.configure("Horizontal.TProgressbar", background=p["secim"],
                       troughcolor=p["vurgu"])
        # Combobox açılır listesi ttk stiline değil tk seçenek veritabanına bakar.
        self.kok.option_add("*TCombobox*Listbox*Background", p["alan"])
        self.kok.option_add("*TCombobox*Listbox*Foreground", p["fg"])
        self.kok.configure(bg=p["bg"])
        for kutu in self._metin_kutulari:
            try:
                kutu.configure(bg=p["alan"], fg=p["fg"], insertbackground=p["fg"],
                               selectbackground=p["secim"])
            except tk.TclError:
                pass

    def _duzen_olayi(self, olay: str) -> None:
        """Odaktaki widget'a standart bir düzenleme olayı (<<Cut>> vb.) gönderir."""
        w = self.kok.focus_get()
        if w is not None:
            try:
                w.event_generate(olay)
            except tk.TclError:
                pass

    def _yardim_goster(self) -> None:
        """'Yardım' sekmesini öne getirir (menüden ve macOS Yardım'ından çağrılır)."""
        try:
            if getattr(self, "_yardim_sekme", None) is not None:
                self.defter.select(self._yardim_sekme)
        except tk.TclError:
            pass

    def _hakkinda_goster(self) -> None:
        """'VeriKöprü Hakkında' diyaloğu — doğru sürümü gösterir."""
        messagebox.showinfo(
            "VeriKöprü Hakkında",
            f"VeriKöprü {SURUM}\n\n"
            "TR Dizin açık API'sinden bibliyometrik veri toplayıp Web of Science (WoS) "
            "biçimine dönüştüren araç.\n\n"
            "Çıktılar VOSviewer ve bibliometrix (R) ile ortak-kelime, ortak-yazarlık "
            "ve atıf ağı analizleri için kullanılabilir.",
            parent=self.kok,
        )

    # --- Etkileşim ---------------------------------------------------------

    def _komut_degisti(self) -> None:
        donustur = self.komut.get() == "donustur"
        durum = "normal" if donustur else "disabled"
        for w in (self.ham_giris, self.ham_gozat):
            w.configure(state=durum)

    def _herhangi_degisti(self) -> None:
        """'Herhangi' seçilince tekil kutular pasifleşir ve işaretleri kalkar."""
        herhangi = self.kapsam_herhangi.get()
        if herhangi:
            # Görsel çelişki olmasın: tekil seçimi sakla, kutuları temizle.
            self._onceki_kapsam = {a: v.get() for a, v in self.kapsam_var.items()}
            for v in self.kapsam_var.values():
                v.set(False)
        else:
            onceki = getattr(self, "_onceki_kapsam", None)
            if onceki and any(onceki.values()):
                for a, v in self.kapsam_var.items():
                    v.set(onceki.get(a, False))
            elif not any(v.get() for v in self.kapsam_var.values()):
                self.kapsam_var["baslik"].set(True)
                self.kapsam_var["anahtar_kelime"].set(True)
        for cb in self.kapsam_kutulari.values():
            cb.configure(state="disabled" if herhangi else "normal")

    def _kapsam_degisti(self) -> None:
        """Bir tekil alan seçilince 'Herhangi' işareti kalkar."""
        if any(v.get() for v in self.kapsam_var.values()):
            self.kapsam_herhangi.set(False)

    def _otomatik_degisti(self) -> None:
        durum = "disabled" if self.otomatik_cikti.get() else "normal"
        for cb in self.cikti_kutulari.values():
            cb.configure(state=durum)

    def _ham_sec(self) -> None:
        yol = filedialog.askopenfilename(
            title="Ham JSON seç", filetypes=[("JSON", "*.json"), ("Tümü", "*.*")])
        if yol:
            self.ham_json.set(yol)

    def _klasor_sec(self) -> None:
        yol = filedialog.askdirectory(title="Sonuçların kaydedileceği temel klasörü seçin")
        if yol:
            self.out_dir.set(yol)
            self.kayit_yeri_secildi = True

    # --- Form -> Ayarlar ---------------------------------------------------

    @staticmethod
    def _int(metin: str, ad: str, varsayilan: int) -> int:
        metin = metin.strip()
        if not metin:
            return varsayilan
        try:
            return int(metin)
        except ValueError:
            raise YapilandirmaHatasi(f"{ad} bir tam sayı olmalı: '{metin}'")

    @staticmethod
    def _int_opt(metin: str, ad: str):
        metin = metin.strip()
        if not metin:
            return None
        try:
            return int(metin)
        except ValueError:
            raise YapilandirmaHatasi(f"{ad} bir tam sayı olmalı: '{metin}'")

    @staticmethod
    def _float(metin: str, ad: str, varsayilan: float) -> float:
        metin = metin.strip()
        if not metin:
            return varsayilan
        try:
            return float(metin)
        except ValueError:
            raise YapilandirmaHatasi(f"{ad} bir sayı olmalı: '{metin}'")

    def _ayarlari_topla(self):
        ayarlar = Ayarlar()
        ayarlar.terimler = [s.strip() for s in
                            self.terimler_kutusu.get("1.0", "end").splitlines() if s.strip()]
        ayarlar.mantik = self.mantik.get()
        if self.kapsam_herhangi.get():
            ayarlar.alan_kapsami = "herhangi"
        else:
            secili = [a for a, _ in KAPSAM_ALANLARI if self.kapsam_var[a].get()]
            if not secili:
                raise YapilandirmaHatasi(
                    "En az bir alan kapsamı seçin (ör. Başlık, Anahtar kelimeler) "
                    "ya da 'Herhangi'.")
            ayarlar.alan_kapsami = "+".join(secili)
        ayarlar.sirala = self.sirala.get().strip() or "publicationYear-DESC"
        ayarlar.limit = self._int(self.limit.get(), "Sayfa boyutu", 100)

        ayarlar.yil_min = self._int_opt(self.yil_min.get(), "Yıl (en küçük)")
        ayarlar.yil_max = self._int_opt(self.yil_max.get(), "Yıl (en büyük)")
        diller = []
        if self.dil_tur.get():
            diller.append("TUR")
        if self.dil_eng.get():
            diller.append("ENG")
        diller += [d.strip().upper() for d in self.dil_diger.get().split(",") if d.strip()]
        ayarlar.diller = diller
        ayarlar.erisim = self.erisim.get() or None
        ayarlar.turler = [t.strip() for t in self.turler.get().split(",") if t.strip()]
        yayin_turleri = [d for d, _ in YAYIN_TURLERI if self.yayin_turu_var[d].get()]
        yayin_turleri += [t.strip().upper() for t in self.yayin_diger.get().split(",") if t.strip()]
        ayarlar.yayin_turleri = yayin_turleri
        ayarlar.retracted_dahil = self.retracted_dahil.get()
        ayarlar.ad_normalizasyonu = self.ad_norm.get()
        ayarlar.yazar_varyant_birlestir = self.yazar_birlestir.get()
        haric_yolu = self.haric_dosya.get().strip()
        if haric_yolu:
            ayarlar.haric_idler = yapilandirma.haric_idleri_oku(Path(haric_yolu))

        fasetler = {}
        for satir in self.faset_kutusu.get("1.0", "end").splitlines():
            satir = satir.strip()
            if not satir:
                continue
            if "=" not in satir:
                raise YapilandirmaHatasi(f"Faset satırı 'ANAHTAR=DEGER' olmalı: {satir}")
            anahtar, _, deger = satir.partition("=")
            anahtar, deger = anahtar.strip(), deger.strip()
            if not anahtar or not deger:
                raise YapilandirmaHatasi(f"Faset satırı boş anahtar/değer içeremez: {satir}")
            fasetler.setdefault(anahtar, []).append(deger)
        ayarlar.fasetler = fasetler

        ayarlar.referans_cek = self.referans_cek.get()
        ayarlar.de_dili = self.de_dili.get()
        ayarlar.tercih_dili = self.tercih_dili.get().strip() or "TUR"
        ayarlar.out_dir = Path(self.out_dir.get().strip() or "cikti")

        if self.otomatik_cikti.get():
            ayarlar.uretilecek_acik = False
        else:
            secili = [b for b in CIKTI_SIRA if self.cikti_var[b].get()]
            if not secili:
                raise YapilandirmaHatasi("En az bir çıktı bileşeni seçin ya da otomatik moda dönün.")
            ayarlar.uretilecek = secili
            ayarlar.uretilecek_acik = True
        ayarlar.ris_iste = self.ris.get()

        ayarlar.max_pages = self._int_opt(self.max_pages.get(), "Azami sayfa")
        ayarlar.dry_run = self.dry_run.get()
        ayarlar.istek_bekleme = self._float(self.istek_bekleme.get(), "Bekleme", 1.0)
        ayarlar.azami_deneme = self._int(self.azami_deneme.get(), "Deneme", 5)
        ayarlar.zaman_asimi = self._int(self.zaman_asimi.get(), "Zaman aşımı", 30)
        ayarlar._devam = self.devam.get()
        ayarlar.ayrintili_log = self.ayrintili.get()

        komut = self.komut.get()
        ham_json = None
        if komut == "donustur":
            yol = self.ham_json.get().strip()
            if not yol:
                raise YapilandirmaHatasi("'Dönüştür' için bir ham JSON dosyası seçin.")
            ham_json = Path(yol)
        ayarlar.dogrula()
        return ayarlar, komut, ham_json

    # --- Ayar profili kaydet / yükle --------------------------------------

    _PROFIL_ALANLARI = ("terimler", "mantik", "alan_kapsami", "sirala", "limit", "fasetler",
                        "yil_min", "yil_max", "diller", "erisim", "turler", "yayin_turleri",
                        "retracted_dahil", "ad_normalizasyonu", "yazar_varyant_birlestir",
                        "referans_cek",
                        "de_dili", "tercih_dili", "istek_bekleme", "azami_deneme", "zaman_asimi")

    def _ayarlari_kaydet(self) -> None:
        """Mevcut arama ayarlarını bir JSON profile kaydeder (--config uyumlu)."""
        try:
            ayarlar, _, _ = self._ayarlari_topla()
        except YapilandirmaHatasi as hata:
            messagebox.showerror("Geçersiz ayar", str(hata))
            return
        yol = filedialog.asksaveasfilename(
            title="Ayarları profil olarak kaydet", defaultextension=".json",
            filetypes=[("JSON", "*.json")], initialfile="arama_profili.json")
        if not yol:
            return
        config = {alan: getattr(ayarlar, alan) for alan in self._PROFIL_ALANLARI}
        try:
            with open(yol, "w", encoding="utf-8") as hedef:
                json.dump(config, hedef, ensure_ascii=False, indent=2)
        except OSError as hata:
            messagebox.showerror("Kaydedilemedi", str(hata))
            return
        messagebox.showinfo("Kaydedildi", f"Ayarlar kaydedildi:\n{yol}\n\n"
                            "Komut satırında '--config <dosya>' ile de kullanılabilir.")

    def _ayarlari_yukle(self) -> None:
        """Bir JSON profilden ayarları forma yükler."""
        yol = filedialog.askopenfilename(
            title="Ayar profili yükle", filetypes=[("JSON", "*.json"), ("Tümü", "*.*")])
        if not yol:
            return
        try:
            veri = yapilandirma.dosyadan_yukle(Path(yol))  # doğrular + tip normalize
        except YapilandirmaHatasi as hata:
            messagebox.showerror("Yüklenemedi", str(hata))
            return
        self._profili_forma_uygula(veri)
        messagebox.showinfo("Yüklendi", "Ayarlar forma yüklendi.")

    def _profili_forma_uygula(self, veri: dict) -> None:
        """Bir config sözlüğündeki değerleri form bileşenlerine yazar."""
        if "terimler" in veri:
            self.terimler_kutusu.delete("1.0", "end")
            self.terimler_kutusu.insert("1.0", "\n".join(str(t) for t in veri["terimler"]))
        if "mantik" in veri:
            self.mantik.set(veri["mantik"])
        if "alan_kapsami" in veri:
            herhangi = str(veri["alan_kapsami"]).strip() == "herhangi"
            alanlar = yapilandirma.kapsam_alanlari(veri["alan_kapsami"])
            self.kapsam_herhangi.set(herhangi)
            for alan, degisken in self.kapsam_var.items():
                degisken.set((alan in alanlar) and not herhangi)
            self._onceki_kapsam = {a: v.get() for a, v in self.kapsam_var.items()}
            self._herhangi_degisti()
        for alan, degisken in (("sirala", self.sirala), ("de_dili", self.de_dili),
                               ("tercih_dili", self.tercih_dili)):
            if alan in veri and veri[alan] is not None:
                degisken.set(str(veri[alan]))
        for alan, degisken in (("limit", self.limit), ("yil_min", self.yil_min),
                               ("yil_max", self.yil_max), ("istek_bekleme", self.istek_bekleme),
                               ("azami_deneme", self.azami_deneme), ("zaman_asimi", self.zaman_asimi)):
            if alan in veri:
                degisken.set("" if veri[alan] is None else str(veri[alan]))
        if "erisim" in veri:
            self.erisim.set(veri["erisim"] or "")
        if "diller" in veri:
            diller = [str(d).upper() for d in (veri["diller"] or [])]
            self.dil_tur.set("TUR" in diller)
            self.dil_eng.set("ENG" in diller)
            self.dil_diger.set(", ".join(d for d in diller if d not in ("TUR", "ENG")))
        if "turler" in veri:
            self.turler.set(", ".join(str(t) for t in (veri["turler"] or [])))
        if "yayin_turleri" in veri:
            secili = [str(t).upper() for t in (veri["yayin_turleri"] or [])]
            bilinen = {d for d, _ in YAYIN_TURLERI}
            for deger, degisken in self.yayin_turu_var.items():
                degisken.set(deger in secili)
            self.yayin_diger.set(", ".join(t for t in secili if t not in bilinen))
        if "retracted_dahil" in veri:
            self.retracted_dahil.set(bool(veri["retracted_dahil"]))
        if "ad_normalizasyonu" in veri:
            self.ad_norm.set(bool(veri["ad_normalizasyonu"]))
        if "yazar_varyant_birlestir" in veri:
            self.yazar_birlestir.set(bool(veri["yazar_varyant_birlestir"]))
        if "referans_cek" in veri:
            self.referans_cek.set(bool(veri["referans_cek"]))
        if "fasetler" in veri and isinstance(veri["fasetler"], dict):
            satirlar = [f"{k}={v}" for k, vs in veri["fasetler"].items() for v in vs]
            self.faset_kutusu.delete("1.0", "end")
            self.faset_kutusu.insert("1.0", "\n".join(satirlar))

    # --- Çalıştırma --------------------------------------------------------

    def _gunlukcu_hazirla(self, ayarlar: Ayarlar) -> logging.Logger:
        ayarlar.out_dir.mkdir(parents=True, exist_ok=True)
        gunlukcu = gunlukcu_kur(ayarlar.out_dir / "calistirma.log", ayrintili=ayarlar.ayrintili_log)
        isleyici = KuyrukGunlukIsleyici(self.kuyruk)
        isleyici.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s",
                                                 "%H:%M:%S"))
        gunlukcu.addHandler(isleyici)
        return gunlukcu

    def _kayit_yeri_sor(self) -> bool:
        """Sonuçların kaydedileceği temel klasörü belirler (gerekirse sorar)."""
        mevcut = self.out_dir.get().strip()
        # Elle yazılmış ya da daha önce seçilmiş bir yol varsa onu kabul et (tekrar sorma).
        if mevcut:
            self.kayit_yeri_secildi = True
            return True
        yol = filedialog.askdirectory(
            title="Sonuçlar nereye kaydedilsin? (her arama burada ayrı bir alt-klasöre yazılır)",
            initialdir=str(Path.home()))
        if not yol:
            return False
        self.out_dir.set(yol)
        self.kayit_yeri_secildi = True
        return True

    def _calistir(self) -> None:
        if self.calisiyor:
            return
        # Analiz başlatılırken kayıt yerini sor (henüz seçilmediyse).
        if not self._kayit_yeri_sor():
            messagebox.showinfo("İptal", "Kayıt yeri seçilmedi; işlem başlatılmadı.")
            return
        try:
            ayarlar, komut, ham_json = self._ayarlari_topla()
        except YapilandirmaHatasi as hata:
            messagebox.showerror("Geçersiz ayar", str(hata))
            return
        except Exception as hata:  # beklenmeyen form hatası
            messagebox.showerror("Hata", str(hata))
            return

        # Bu aramaya özel zaman-damgalı alt-klasör oluştur (log + tüm çıktılar oraya).
        etiket = None
        if komut == "donustur":
            etiket = servis.donustur_etiketi(ham_json, bool(ayarlar.haric_idler))
        servis.kosu_klasoru_hazirla(ayarlar, etiket=etiket)

        self.iptal_olayi = threading.Event()
        self.calisiyor = True
        self._calisan_komut = komut
        self._son_cikti = ayarlar.out_dir
        self._dugmeleri_guncelle()
        self.ilerleme.start(12)
        self.gunluk_kutusu.configure(state="normal")
        self.gunluk_kutusu.delete("1.0", "end")
        self.gunluk_kutusu.configure(state="disabled")

        gunlukcu = self._gunlukcu_hazirla(ayarlar)
        is_parcacigi = threading.Thread(
            target=self._arka_plan, args=(komut, ayarlar, ham_json, gunlukcu), daemon=True)
        is_parcacigi.start()

    def _arka_plan(self, komut: str, ayarlar: Ayarlar, ham_json, gunlukcu: logging.Logger) -> None:
        try:
            if komut == "cek":
                servis.cek(ayarlar, gunlukcu, self.iptal_olayi)
            elif komut == "tumu":
                servis.cek(ayarlar, gunlukcu, self.iptal_olayi)
            else:
                servis.donustur(ayarlar, ham_json, gunlukcu)
            self.kuyruk.put(("son", ("ok", "İşlem başarıyla tamamlandı.")))
        except IptalEdildi as hata:
            self.kuyruk.put(("son", ("iptal", str(hata))))
        except (YapilandirmaHatasi, TrDizinHata) as hata:
            self.kuyruk.put(("son", ("hata", str(hata))))
        except Exception as hata:  # son çare: arayüz çökmesin
            self.kuyruk.put(("son", ("hata", f"Beklenmeyen hata: {hata}")))

    def _durdur(self) -> None:
        if self.iptal_olayi is not None and self.calisiyor:
            self.iptal_olayi.set()
            self._log_ekle("İptal isteniyor; mevcut istek tamamlanınca durulacak…")
            self.durdur_dugme.configure(state="disabled")

    # --- Kuyruk / geri bildirim -------------------------------------------

    def _kuyrugu_isle(self) -> None:
        if self._kapaniyor or not self.kok.winfo_exists():
            return
        try:
            while True:
                tur, veri = self.kuyruk.get_nowait()
                if tur == "log":
                    self._log_ekle(veri)
                elif tur == "son":
                    self._bitti(veri)
        except queue.Empty:
            pass
        except tk.TclError:
            return  # pencere yok edilmiş olabilir; sessizce çık
        if not self._kapaniyor:
            self._after_id = self.kok.after(100, self._kuyrugu_isle)

    def _log_ekle(self, satir: str) -> None:
        if self._kapaniyor or not self.gunluk_kutusu.winfo_exists():
            return
        self.gunluk_kutusu.configure(state="normal")
        self.gunluk_kutusu.insert("end", satir + "\n")
        self.gunluk_kutusu.see("end")
        self.gunluk_kutusu.configure(state="disabled")

    def _bitti(self, veri) -> None:
        durum, mesaj = veri
        self.calisiyor = False
        self.iptal_olayi = None
        self.ilerleme.stop()
        self._dugmeleri_guncelle()
        # "Çıktı klasörünü aç" yalnızca başarılı çalıştırmada anlamlıdır.
        self.ac_dugme.configure(state="normal" if (durum == "ok" and self._son_cikti) else "disabled")
        if durum == "ok":
            messagebox.showinfo("Tamamlandı", f"{mesaj}\n\nÇıktı klasörü:\n{self._son_cikti}")
        elif durum == "iptal":
            messagebox.showwarning(
                "İptal edildi",
                f"{mesaj}\n\nBu çalıştırmadan çıktı yazılmadı; klasörde varsa dosyalar "
                "önceki bir çalıştırmadan kalmış olabilir.")
        else:
            messagebox.showerror("Hata", mesaj)
        self._calisan_komut = None

    def _dugmeleri_guncelle(self) -> None:
        self.calistir_dugme.configure(state="disabled" if self.calisiyor else "normal")
        # 'donustur' tek dosya dönüşümüdür ve iptal edilemez; Durdur'u pasif tut.
        durdurulabilir = self.calisiyor and self._calisan_komut in ("cek", "tumu")
        self.durdur_dugme.configure(state="normal" if durdurulabilir else "disabled")

    def _ciktiyi_ac(self) -> None:
        if self._son_cikti is None:
            return
        yol = str(self._son_cikti)
        try:
            if sys.platform == "darwin":
                subprocess.run(["open", yol], check=False)
            elif os.name == "nt":
                os.startfile(yol)  # type: ignore[attr-defined]
            else:
                subprocess.run(["xdg-open", yol], check=False)
        except Exception as hata:
            messagebox.showwarning("Açılamadı", f"Klasör açılamadı: {hata}")

    def _kapat(self) -> None:
        if self.calisiyor and self.iptal_olayi is not None:
            if not messagebox.askyesno("Çıkış", "Bir işlem sürüyor. İptal edip çıkılsın mı?"):
                return
            self.iptal_olayi.set()
        # Kuyruk yoklama döngüsünü durdur ki yok edilen widget'lara erişilmesin.
        self._kapaniyor = True
        if self._after_id is not None:
            try:
                self.kok.after_cancel(self._after_id)
            except tk.TclError:
                pass
        self.kok.destroy()


def main() -> int:
    """Grafik arayüzü başlatır."""
    kok = tk.Tk()
    Uygulama(kok)
    kok.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
