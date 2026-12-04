# execution/exit_manager.py
from config.settings import (
    DYNAMIC_SETTINGS, MIN_STOP_MESAFESI_YUZDE, LIKIDASYON_GUVENLIK_KATSAYISI, TRAILING_ATR_CARPAN,
    CIKISTA_DESTEK_DIRENC_FARKINDALIGI, BREAKEVEN_TAMPON_YUZDE, TRAILING_MIN_MESAFESI_YUZDE
)


class ExitManager:
    """
    Cikis Yoneticisi (Ajan Exit):
    Pozisyona girildigi andan cikana kadar tum sureci asenkron yonetir.
    [TELSIZ BAGLANTILI ZIRH] Fiyat TP1'e ulastigi an pozisyonun yarisini karla kapatir
    ve kalan kismin stop seviyesini milisaniyeler icinde GIRIS FIYATINA (Breakeven) ceker.

    [YENİ] TP1'den sonra artık sadece breakeven'da sabit kalmıyor; fiyat lehe
    gittikçe SL, ATR biriminin bir katı kadar geriden takip ediyor (trailing
    stop) - böylece TP2'ye ulaşmadan geri dönüş olursa kâr korunmuş oluyor.

    [YENİ] SL mesafesi artık likidasyon mesafesinin belirli bir güvenlik
    payının üzerine çıkamıyor (bkz. _likidasyon_tavanini_uygula).
    """

    def __init__(self, parite=None):
        self.parite = parite
        self.aktif_pozisyon = None
        self.giris_fiyati = 0.0
        self.sl = 0.0
        self.tp1 = 0.0
        self.tp2 = 0.0
        self.kademeli_tp_durumu = 0  # 0: Beklemede, 1: TP1 Alindi (Risk Sifir), 2: Tam Kapandi
        self.en_iyi_fiyat = None      # TP1 sonrası görülen en iyi (lehte) fiyat - trailing icin
        self.kaldirac = 5

    def hesapla_stop_mesafesi(self, giris_fiyati, guncel_atr):
        """
        ATR tabanlı stop mesafesini, minimum taban ile birlikte hesaplar.
        Hem ilk_cikis_haritasi_ciz hem de dışarıdan (komisyon ön-kontrolü gibi)
        aynı mesafe mantığını kullanabilsin diye ayrı bir metoda çıkarıldı.

        [KÖKTEN DÜZELTME - KRİTİK] Eskiden burada `DYNAMIC_SETTINGS["ATR_STOP_CARPAN"]`
        okunuyordu - bu, DYNAMIC_SETTINGS sözlüğünün en üst seviyesinde duran,
        parite-özel olmayan, ESKİ (refactor öncesinden kalma) BİR DEĞER, hiçbir
        zaman 1.5'ten değişmiyordu. Müfettiş'in mutasyonu ise `DYNAMIC_SETTINGS
        [parite]["ATR_STOP_CARPAN"]`'ı (tamamen farklı, iç içe bir anahtarı)
        büküyordu. Yani ADX rejimine göre stop mesafesini ayarlama mantığı,
        bu kod yazıldığından beri HİÇBİR işleme HİÇ etki etmemişti - her parite,
        her zaman, mutasyon ne derse desin, sabit 1.5 çarpanıyla çalışıyordu.
        Artık ExitManager kendi paritesini bildiği için doğru (parite-özel,
        gerçekten mutasyona uğrayan) değeri okuyor.
        """
        varsayilan = DYNAMIC_SETTINGS.get(self.parite, {}) if self.parite else {}
        stop_carpani = varsayilan.get("ATR_STOP_CARPAN", 1.5)
        atr_mesafesi = guncel_atr * stop_carpani

        min_mesafe = giris_fiyati * MIN_STOP_MESAFESI_YUZDE
        if atr_mesafesi < min_mesafe:
            atr_mesafesi = min_mesafe

        return atr_mesafesi

    def _likidasyon_tavanini_uygula(self, giris_fiyati, atr_mesafesi, kaldirac):
        """
        [YENİ] SL mesafesi, teorik likidasyon mesafesinin LIKIDASYON_GUVENLIK_KATSAYISI
        kadarını geçemez. Örn. 5x kaldıraçta teorik likidasyon ~%20 harekettir;
        güvenlik katsayısı 0.8 ise SL en fazla %16 mesafede olabilir. Bu, ATR çok
        büyük çıktığında (aşırı volatil anlarda) SL'in likidasyon fiyatının
        ötesine geçmesini engelleyen bir son çare freni.
        """
        if kaldirac <= 0:
            return atr_mesafesi
        teorik_likidasyon_mesafesi = giris_fiyati * (1.0 / kaldirac)
        izin_verilen_max_mesafe = teorik_likidasyon_mesafesi * LIKIDASYON_GUVENLIK_KATSAYISI
        return min(atr_mesafesi, izin_verilen_max_mesafe)

    def ilk_cikis_haritasi_ciz(self, yon, giris_fiyati, guncel_atr, kaldirac=5, destek=None, direnc=None):
        """
        Giris yapilmadan once EntryManager icin ilk esnek ATR haritasini uretir.

        [YENİ] destek/direnc verilirse ve CIKISTA_DESTEK_DIRENC_FARKINDALIGI
        açıksa: TP1 ve TP2, bilinen bir direnç (LONG) ya da destek (SHORT)
        varsa o seviyenin gerisinde tutulur. Direnç/destek araya giriyorsa,
        giriş ile o seviye arasındaki mesafe TP1/TP2'ye ORANTILI olarak
        paylaştırılır (%50 / %95) - böylece direnç ne kadar yakın olursa
        olsun TP1 < TP2 sıralaması bozulmadan, hiçbiri seviyeyi aşmadan kalır.

        [YENİ] Artık `tp_sinirlandi_mi` (bool) da dönüyor: TP2'nin ATR bazlı
        hedefin mi yoksa yakın bir destek/direnç tarafından mı belirlendiğini
        işlem kaydına yazabilmek için - "TP2 neden hiç vurulmuyor" sorusunu
        tahminle değil ölçerek cevaplayabilmek için eklendi.
        """
        self.kaldirac = kaldirac
        atr_mesafesi = self.hesapla_stop_mesafesi(giris_fiyati, guncel_atr)
        atr_mesafesi = self._likidasyon_tavanini_uygula(giris_fiyati, atr_mesafesi, kaldirac)
        tp_sinirlandi_mi = False

        if yon == "LONG":
            sl = giris_fiyati - atr_mesafesi
            tp1 = giris_fiyati + (atr_mesafesi * 1.2)
            tp2 = giris_fiyati + (atr_mesafesi * 2.5)

            if CIKISTA_DESTEK_DIRENC_FARKINDALIGI and direnc is not None and direnc > giris_fiyati:
                sinir = max(direnc * 0.999, giris_fiyati * (1 + MIN_STOP_MESAFESI_YUZDE))
                if tp2 > sinir:
                    tp_sinirlandi_mi = True
                    mevcut_mesafe = sinir - giris_fiyati
                    tp1 = giris_fiyati + mevcut_mesafe * 0.5
                    tp2 = giris_fiyati + mevcut_mesafe * 0.95
        else:  # SHORT
            sl = giris_fiyati + atr_mesafesi
            tp1 = giris_fiyati - (atr_mesafesi * 1.2)
            tp2 = giris_fiyati - (atr_mesafesi * 2.5)

            if CIKISTA_DESTEK_DIRENC_FARKINDALIGI and destek is not None and destek < giris_fiyati:
                sinir = min(destek * 1.001, giris_fiyati * (1 - MIN_STOP_MESAFESI_YUZDE))
                if tp2 < sinir:
                    tp_sinirlandi_mi = True
                    mevcut_mesafe = giris_fiyati - sinir
                    tp1 = giris_fiyati - mevcut_mesafe * 0.5
                    tp2 = giris_fiyati - mevcut_mesafe * 0.95

        return sl, tp1, tp2, tp_sinirlandi_mi

    def pozisyonu_teslim_al(self, yon, giris_fiyati, sl, tp1, tp2):
        """EntryManager emri borsaya ilettigi an pozisyonun kontrolunu devralir."""
        self.aktif_pozisyon = yon
        self.giris_fiyati = giris_fiyati
        self.sl = sl
        self.tp1 = tp1
        self.tp2 = tp2
        self.kademeli_tp_durumu = 0  # Sayac sifirlandi
        self.en_iyi_fiyat = None

    def piyasaya_göre_seviyeleri_esnet(self, anlik_fiyat, guncel_atr, piyasa_tipi):
        """
        [ESNEK DUZENLEME VE GERCEK IZ SURME MOTORU]
        Fiyat adim adim hedefe giderken telsiz emirlerini koordine eder.
        TP1 alindigi an stopu canli olarak girise kitler, sonrasında ise
        trailing stop devreye girer.
        """
        if not self.aktif_pozisyon:
            return

        # 1. Piyasa asiri volatil olduysa ilk asamada stop mesafesini korur
        if "VOLATİL" in piyasa_tipi and self.kademeli_tp_durumu == 0:
            genisleme_miktari = guncel_atr * 0.3
            if self.aktif_pozisyon == "LONG":
                self.sl -= genisleme_miktari
            else:
                self.sl += genisleme_miktari

        # 2. [KADEMELİ KÂR ALMA VE RISK SIFIRLAMA TETIKLEYICISI]
        # [DÜZELTME] SL, TAM olarak giriş fiyatına değil, girişin biraz LEHİNE
        # (küçük bir tampon kadar) çekiliyor. Eskiden SL tam giriş fiyatındaydı;
        # TP1 alınır alınmaz fiyattaki normal, anlamsız bir küçük geri çekilme
        # (spread/gürültü seviyesinde) bile pozisyonu saniyeler içinde
        # kapatıyordu - "kademeli TP aldı, TP2'yi beklemeden hemen satıldı"
        # şikayeti buradan geliyordu. Artık tampon, komisyonu karşılayacak
        # kadar küçük bir kâr kilitliyor; anlık gürültüde tetiklenme ihtimali
        # düşüyor ama pozisyon hâlâ hızla güvene alınmış oluyor.
        if self.aktif_pozisyon == "LONG":
            if self.kademeli_tp_durumu == 0 and anlik_fiyat >= self.tp1:
                self.kademeli_tp_durumu = 1
                tampon = self.giris_fiyati * BREAKEVEN_TAMPON_YUZDE
                self.sl = self.giris_fiyati + tampon
                self.en_iyi_fiyat = anlik_fiyat

        elif self.aktif_pozisyon == "SHORT":
            if self.kademeli_tp_durumu == 0 and anlik_fiyat <= self.tp1:
                self.kademeli_tp_durumu = 1
                tampon = self.giris_fiyati * BREAKEVEN_TAMPON_YUZDE
                self.sl = self.giris_fiyati - tampon
                self.en_iyi_fiyat = anlik_fiyat

        # 3. [YENİ] TRAILING STOP: TP1 sonrası fiyat lehe gittikçe SL'i geriden takip ettir
        # [KÖKTEN DÜZELTME] Eskiden trailing mesafesinin tabanı giris_fiyati*0.001
        # (%0.1) idi - girişteki SL tabanını (MIN_STOP_MESAFESI_YUZDE, şimdi %0.8)
        # genişlettiğimizde bunu unutmuştuk. Sonuç: pozisyon TP1'i alıp
        # "güvene" girer girmez, ondan çok daha SIKI bir tabanla korunuyordu -
        # yani girişte tanıdığımız gürültü payını, kâr korumaya geçer geçmez
        # geri alıyorduk. Bu da TP1'den sonra TP2'ye gitme şansı bulamadan
        # (sıradan bir geri çekilmeyle) kapanan pozisyonların asıl sebebiydi.
        # Artık taban TRAILING_MIN_MESAFESI_YUZDE (%0.4) - girişteki kadar
        # gevşek değil (kâr korumak hâlâ öncelik) ama eskisinden 4 kat geniş.
        if self.kademeli_tp_durumu == 1:
            trailing_mesafe = max(guncel_atr * TRAILING_ATR_CARPAN, self.giris_fiyati * TRAILING_MIN_MESAFESI_YUZDE)

            if self.aktif_pozisyon == "LONG":
                if self.en_iyi_fiyat is None or anlik_fiyat > self.en_iyi_fiyat:
                    self.en_iyi_fiyat = anlik_fiyat
                yeni_trailing_sl = self.en_iyi_fiyat - trailing_mesafe
                # SL sadece yukarı (daha güvenli yöne) çekilir, asla gevşetilmez
                if yeni_trailing_sl > self.sl:
                    self.sl = yeni_trailing_sl

            elif self.aktif_pozisyon == "SHORT":
                if self.en_iyi_fiyat is None or anlik_fiyat < self.en_iyi_fiyat:
                    self.en_iyi_fiyat = anlik_fiyat
                yeni_trailing_sl = self.en_iyi_fiyat + trailing_mesafe
                if yeni_trailing_sl < self.sl:
                    self.sl = yeni_trailing_sl