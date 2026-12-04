# core/interface_manager.py
from datetime import datetime


def _fiyat_formatla(deger):
    """
    [YENİ] Fiyata göre uygun ondalık basamak sayısını seçer.
    Eskiden her yerde sabit :.2f kullanılıyordu; DOT, DOGE gibi $1 altı/civarı
    coinlerde SL/TP1/giriş fiyatı ekranda hep aynı görünüyordu (yuvarlama
    yüzünden), oysa aslında birbirinden farklıydılar. Artık:
      - fiyat >= 100  -> 2 ondalık
      - fiyat >= 1    -> 3 ondalık
      - fiyat <  1    -> 5 ondalık
    """
    try:
        deger = float(deger)
    except (TypeError, ValueError):
        return str(deger)

    if deger >= 100:
        return f"{deger:.2f}"
    elif deger >= 1:
        return f"{deger:.3f}"
    else:
        return f"{deger:.5f}"


class InterfaceManager:
    """
    Arayüz ve Bildirim Yöneticisi:
    Kralın belirlediği o net, sade, emojisiz ve tamamen bilgi odaklı
    askeri nizam terminal dilini tek elden yönetir.

    [DÜZELTME NOTU] Eskiden pozisyon açılış (POZ_ACILDI) ve kapanış
    (POZ_KAPANDI) mesajlarında HANGİ COİN olduğu hiç yazmıyordu - sadece yön,
    fiyat, bakiye vardı. 10 pariteyi aynı anda takip eden bir botta bu, konsolu
    takip edilemez hale getiriyordu. Artık her mesajda parite adı var.
    """

    def __init__(self):
        pass

    def dashboard_ciz(self, btc_fiyat, tp_sayisi, sl_sayisi, be_sayisi, acik_olan_coinler, cpu, ram, ping,
                       durum_saglik, eleme_sayaclari=None, ws_kopma_sayisi=0, ortalama_r=None):
        """
        [TEXT 2] 10 dakikada bir gelen, hacimsiz, parite zekalı net rapor.

        [YENİ] be_sayisi: TP1 alıp basabas/trailing'de kapanan işlemler artık
        "sl" değil ayrı bir "be" (basabas) sayacında tutuluyor - aksi halde
        aslında kısmen kârlı kapanan bir işlem skor tablosunda zarar gibi görünüyordu.

        [YENİ] eleme_sayaclari ve ws_kopma_sayisi: sadece dolu geldiklerinde
        (biri > 0 ise) tek satır ek bilgi basılır - "neden az işlem açıldı"
        sorusuna, tanı raporu geri getirmeden, bağlantı mı yoksa filtreler mi
        diye ayırt edilebilir bir cevap verir.

        [KÖKTEN DÜZELTME] ortalama_r: kazanma oranı yerine R-katsayısı bazlı
        risk-ayarlı gerçek performans (bkz. memory/long_term.py). En az 5
        kapanmış işlem birikmeden gösterilmez - az veriyle "0.00" göstermek
        "kötü gidiyor" izlenimi verir, oysa gerçek anlamı "henüz kanıt yok"tur.
        """
        su_an = datetime.now().strftime("%H:%M:%S")

        if acik_olan_coinler:
            parite_satiri = f"parite: {', '.join(acik_olan_coinler).upper()}"
            poz_durumu = f"islemde ({len(acik_olan_coinler)} coinde)"
        else:
            parite_satiri = "parite: "
            poz_durumu = "islemde degil"

        print("\n" + "=" * 60)
        print("performans raporu")
        print(f"rapor saati: {su_an} | durum: {poz_durumu}")
        print(parite_satiri)
        print(f"skor tablosu: {tp_sayisi} tp / {sl_sayisi} sl / {be_sayisi} be (basabas)")

        toplam_kapanan = tp_sayisi + sl_sayisi + be_sayisi
        if ortalama_r is not None and toplam_kapanan >= 5:
            durum_yorumu = "kârlı" if ortalama_r > 0 else ("zararlı" if ortalama_r < 0 else "başabaş")
            print(f"ortalama R (risk-ayarlı performans): {ortalama_r:+.3f}  ({durum_yorumu})")

        print(f"borsa pingi: {ping}ms")
        print(f"cpu yuku: %{cpu} | ram kullanimi: %{ram} | donanim sagligi: {durum_saglik}")

        if ws_kopma_sayisi:
            print(f"websocket kopma sayisi (bu periyotta): {ws_kopma_sayisi}")

        if eleme_sayaclari:
            parcalar = " | ".join(f"{k.lower()}:{v}" for k, v in eleme_sayaclari.items() if v)
            if parcalar:
                print(f"sinyal elemeleri (bu periyotta): {parcalar}")

        print("=" * 60 + "\n")

    def anlik_islem_bildirimi(self, mesaj_tipi, detaylar):
        """[TEXT 3, TEXT 4, TEXT 5] Anlık işlem bildirim periyodu."""
        su_an = datetime.now().strftime("%H:%M:%S")
        parite = detaylar.get("parite", "?").upper()

        if mesaj_tipi == "POZ_ACILDI":
            print("\n" + "-" * 60)
            print(f"pozisyon acildi | parite: {parite} | saat: {su_an}")
            print(
                f"yon: {detaylar['yon']} | kaldirac: {detaylar['kalidirac']}x | "
                f"giris fiyati: {_fiyat_formatla(detaylar['fiyat'])}$")
            print(f"miktar: {detaylar['miktar']}$ | bakiye: {detaylar['bakiye']:.2f}$")
            print(
                f"sl: {_fiyat_formatla(detaylar['sl'])}$ | tp1: {_fiyat_formatla(detaylar['tp1'])}$ | "
                f"tp2: {_fiyat_formatla(detaylar['tp2'])}$")
            print("-" * 60 + "\n")

        elif mesaj_tipi == "KADEMELI_TP":
            print("\n" + "-" * 60)
            print(f"kademeli kar alindi (tp1) | parite: {parite} | saat: {su_an}")
            print(f"pozisyonun yarisi satildi | guncel bakiye: {detaylar['bakiye']:.2f}$")
            print(f"yeni sl: {_fiyat_formatla(detaylar['sl'])}$  |  pnl: +{detaylar['pnl']:.2f}$")
            print("-" * 60 + "\n")

        elif mesaj_tipi == "POZ_KAPANDI":
            # [YENİ] "BE" (basabas), TP1'de kâr alınmış ama TP2'ye ulaşmadan
            # basabas/trailing seviyesinden kapanan işlemi ifade eder - saf bir
            # "SL" (zarar) değildir, bu yüzden ayrı yazılır.
            sonuc_metni = {"TP": "TP", "SL": "SL", "BE": "BE (kismi kar sonrasi basabas)"}.get(
                detaylar['sonuc'], detaylar['sonuc'])
            print("\n" + "===============" * 4)
            print(f"anlik islem bildirimi: pozisyon kapandi | parite: {parite} | saat: {su_an}")
            print(
                f"islem sonucu: {sonuc_metni} | pnl: {detaylar['pnl']:.2f} | "
                f"kapanis fiyati: {_fiyat_formatla(detaylar['fiyat'])}$ | guncel bakiye: {detaylar['bakiye']:.2f}$")
            print("===============" * 4 + "\n")

    def olağanüstü_durum_ikazi(self, parite=None):
        """[TEXT 6] Üst üste 3 zarar kriz kalkanı satırları (artık parite bazlı fren ile birlikte kullanılabilir)."""
        hedef = parite.upper() if parite else "BOT"
        print(f"\nUYARI: {hedef} - üst üste 3 işlem zarar oldu, yeni işlem açılmayacak.\n")

    def kritik_hata_mesaji(self, hata_metni):
        """[TEXT 7] Beklenmedik büyük çökme ikaz satırı."""
        print(f"\nUYARI: '{str(hata_metni).upper()}'\n")