# characters/inspector.py
import json
import os
import time
import random
import config.settings as cs
from config.settings import (
    DYNAMIC_SETTINGS, MIN_HEDEF_EXPECTANCY_R,
    SILAH_REJIM_UYUMU, MIN_MUTASYON_ORNEK_SAYISI, MUTASYON_MIN_ARALIK_SANIYE,
    RSI_PERSENTIL_ALT, RSI_PERSENTIL_UST, RSI_PERSENTIL_MIN_MUM, RSI_PERSENTIL_YENILEME_SANIYE,
    KEŞİF_ORANI, varsayilan_ayar_seti,
)


class InspectorAgent:
    """
    ajan b (müfettiş) - çoklu evren matris versiyonu:
    hangi indikatörün genel olarak daha iyi çalıştığını (tp/sl oranını) izler,
    başarısı düşen indikatörü eler, kazanan indikatörün parametrelerini canlı
    mutasyona uğratır.

    [DÜZELTME NOTU 1] "parite_afet_optimum_silahı_sec" typo'su düzeltildi
    (doğrusu: pariteye_ozel_optimum_silahı_sec).
    [DÜZELTME NOTU 2] karneyi_guncelle() artık OrderManager tarafından
    gerçekten çağrılıyor.

    [YENİ 1] Silah seçimi artık SADECE geçmiş tp/sl oranına değil, o anki
    piyasa rejimine (trend/yatay) hangi indikatörün mantıken daha uygun
    olduğuna da bakıyor (SILAH_REJIM_UYUMU çarpanı). Böylece "geçmişte
    tesadüfen 2 kez tuttu" diye trend piyasasında mean-reversion indikatörü
    seçilmesi gibi mantıksız durumların önüne geçiliyor.

    [YENİ 2] Aşırı uyum (overfitting) koruması: mutasyon artık HER döngüde
    (pratikte her saniye) değil, sadece (a) yeterli örnek biriktiğinde
    (MIN_MUTASYON_ORNEK_SAYISI) VE (b) son mutasyondan yeterli süre
    geçtiğinde (MUTASYON_MIN_ARALIK_SANIYE) tetikleniyor. Eskiden bu
    throttling yoktu; başarı oranı hedefin altında kaldığı sürece (ki
    başlangıçta hep öyledir) parametreler her saniye buka buka gidiyordu.

    [KÖKTEN DÜZELTME - 3] Karne artık PARİTE BAZLI değil, SİLAH BAZLI ve
    TÜM PARİTELER ARASINDA PAYLAŞILAN (global) bir havuz. Eskiden her
    parite kendi 4 silahını (RSI/BOLLINGER/MACD/STOCH_RSI) sıfırdan, kendi
    başına öğreniyordu - ama backtest'te gördüğümüz gibi seçici filtreler
    yüzünden bir parite ayda 3-5 işlem görüyor, yani "10 örnek birikmeden
    mutasyon tetiklenmez" şartına (MIN_MUTASYON_ORNEK_SAYISI) tek bir
    parite AYLARCA ulaşamıyordu - kendi kendini besleyen bir kısır döngü
    (az işlem -> öğrenme hiç başlamıyor -> parametreler hiç düzelmiyor ->
    az işlem devam ediyor). Artık "RSI'ın performansı" tek bir global
    sayı: BTCUSDT'de RSI ile alınan bir TP de, DOGEUSDT'de RSI ile alınan
    bir SL de AYNI havuza yazılıyor. 10 parite birlikte çok daha hızlı
    örnek biriktirir, öğrenme günler içinde başlayabilir, aylarca değil.
    Bedeli: "RSI belki BTC'de iyi ama DOGE'da kötü" gibi parite-özel bir
    farkı artık ayırt edemeyiz - ama zaten mevcut veri hacmiyle böyle bir
    farkı güvenilir şekilde tespit etmek mümkün değildi, o yüzden bu
    kaybedilen bir şey değil, hiç var olmamış bir hassasiyeti feda etmek.
    """

    def __init__(self):
        self.silah_karne_havuzu = self._varsayilan_karne()
        self.son_mutasyon_zamani = {}  # {parite: unix_zaman}
        self.son_esik_kalibrasyon_zamani = {}  # {parite: unix_zaman} - [YENİ] yüzdelik dilim kalibrasyonu

    @staticmethod
    def _varsayilan_karne():
        return {
            "RSI": {"tp": 1, "sl": 1},
            "BOLLINGER": {"tp": 1, "sl": 1},
            "MACD": {"tp": 1, "sl": 1},
            "STOCH_RSI": {"tp": 1, "sl": 1}
        }

    def karneyi_guncelle(self, parite, kullanilan_indikator, sonuc):
        """
        Bir pozisyon kapandığında telsizden gelen veriyle indikatörün puanını
        günceller. `parite` parametresi artık skor hesabında KULLANILMIYOR
        (havuz global) - imza uyumluluğu için (order_manager.py çağrısı
        değişmesin diye) korunuyor.
        """
        karne = self.silah_karne_havuzu

        if kullanilan_indikator in karne:
            if sonuc == "TP":
                karne[kullanilan_indikator]["tp"] += 1
            elif sonuc == "SL":
                karne[kullanilan_indikator]["sl"] += 1

        self.notlari_dosyaya_yaz()

    def _toplam_ornek_sayisi(self):
        """Şu ana kadar TÜM paritelerde, TÜM silahlarda toplam kaç TP+SL örneği biriktiğini sayar."""
        toplam = 0
        for skor in self.silah_karne_havuzu.values():
            # her indikatör 1/1 ile başladığı için başlangıç değerlerini çıkarıyoruz
            toplam += (skor["tp"] - 1) + (skor["sl"] - 1)
        return toplam

    def pariteye_ozel_optimum_silahı_sec(self, parite, piyasa_tipi="YATAY"):
        """
        Şu an en yüksek "uyumlu başarıya" sahip indikatörü fırlatır. Skor =
        (TÜM paritelerdeki toplam) geçmiş başarı oranı * rejim uyum çarpanı.
        `parite` parametresi artık skor hesabında kullanılmıyor (havuz
        global) - imza uyumluluğu için korunuyor.

        [KÖKTEN DÜZELTME - KİLİTLENME SORUNU] 90 günlük backtest'te MACD
        silahı 9265 aday sinyalin ~%99'unu tek başına alırken STOCH_RSI ve
        BOLLINGER'a toplam sadece 22 ve 9 aday düştü - MACD zarar ediyor
        olsa bile (avg R -0.13) hiç değişmedi. Sebep: bu fonksiyon HER ZAMAN
        deterministik biçimde "en yüksek skorlu"yu seçiyordu; rejim sabit
        kaldığı sürece (backtest'te fake dominans hep "trend" döndüğü için,
        canlıda da uzun süren rejimlerde) bir silah ERKEN öne geçince diğerleri
        bir daha ASLA örnek biriktiremiyor, kendi kendini güçlendiren bir
        kısır döngü oluşuyordu - klasik "keşif/kullanma" (exploration/
        exploitation) dengesizliği. Artık KEŞİF_ORANI (%15) ihtimalle
        rastgele bir silah deneniyor - böylece hiçbir silah kalıcı olarak
        "unutulmuyor", zarar eden bir favori de zamanla fark edilip
        değiştirilebiliyor.
        """
        karne = self.silah_karne_havuzu

        if random.random() < KEŞİF_ORANI:
            return random.choice(list(karne.keys()))

        rejim = "trend" if "TREND" in piyasa_tipi.upper() or piyasa_tipi.upper() in (
            "AYI_ALTLAR_EZİLİYOR", "ALCOIN_BOĞASI") else "yatay"

        en_iyi_silah = "RSI"
        en_yuksek_skor = -1.0

        for indikator, skor in karne.items():
            basari_orani = skor["tp"] / (skor["tp"] + skor["sl"])
            rejim_carpani = SILAH_REJIM_UYUMU.get(indikator, {}).get(rejim, 1.0)
            uyumlu_skor = basari_orani * rejim_carpani
            if uyumlu_skor > en_yuksek_skor:
                en_yuksek_skor = uyumlu_skor
                en_iyi_silah = indikator

        return en_iyi_silah

    def silahlari_aktif_degerlendir(self, parite, piyasa_tipi):
        """
        [YENİ] "Her koşulda ve şartta bütün silahları aktif kullansın" düzeltmesi.

        Eskiden hangi silahın aktif olacağına SADECE parametre mutasyonu
        (performansi_yargila_ve_mutasyon_tetikle) karar veriyordu - o da ancak
        bir paritede en az 10 kapanmış işlem birikince VE süre/başarı şartları
        tutunca tetikleniyordu. Yani yeni açılan ya da az işlem gören bir coin
        haftalarca SADECE RSI ile işlem görmeye mahkum kalabiliyordu.

        Artık silah seçimi bu ağır şartlardan tamamen bağımsız: her döngüde
        (ucuz bir sözlük karşılaştırması, ağ isteği yok) çalışır, geçmiş
        birikmemiş olsa bile o anki piyasa rejimine (trend/yatay) en uygun
        silahı nötr skorla seçer. Parametre mutasyonu ise hâlâ örnek/zaman
        şartlı kalır - o, "silahı zaten seçilmiş olan bir coinin o silahının
        parametrelerini ince ayar yapmak" işi, farklı bir sorumluluk.
        """
        if parite not in DYNAMIC_SETTINGS:
            DYNAMIC_SETTINGS[parite] = varsayilan_ayar_seti(parite)
        DYNAMIC_SETTINGS[parite]["AKTIF_SILAH"] = self.pariteye_ozel_optimum_silahı_sec(parite, piyasa_tipi)

    def performansi_yargila_ve_mutasyon_tetikle(self, parite, guncel_expectancy_r, piyasa_tipi, adx_degeri,
                                                 simdi_override=None):
        """
        [MATRİS MUTASYONU]
        Coine ve o anki trend gücüne (adx) bakarak AKTİF SİLAHIN kendi
        parametresini büker. Artık throttled: minimum örnek sayısı ve minimum
        zaman aralığı şartı var.

        [KÖKTEN DÜZELTME] Artık kazanma oranı yerine R-katsayısı bazlı
        `guncel_expectancy_r` (ortalama işlem başına risk-ayarlı kâr/zarar)
        parametresine bakılıyor - bkz. memory/long_term.py:
        dinamik_expectancy_hesapla() docstring'i. Sebep: kazanma oranı tek
        başına ödülün büyüklüğünü hesaba katmaz; düşük kazanma oranlı ama
        iyi risk/ödül oranına sahip kârlı bir sistem, saf başarı oranıyla hep
        "başarısız" görünüp sonsuza dek mutasyona zorlanabilirdi.

        [DÜZELTME NOTU] Eskiden aktif silah ne olursa olsun SADECE RSI_LONG_GIRIS
        ve ATR_STOP_CARPAN bükülüyordu - yani Bollinger/MACD/StochRSI
        seçiliyken bu fonksiyon fiilen hiçbir şey değiştirmiyordu, "kendini
        optimize eden" vaadi sadece RSI için gerçekti. Artık HER silahın
        kendi mutasyona açık parametresi var ve hangisi aktifse o bükülüyor;
        ATR_STOP_CARPAN (çıkış mesafesi) ise silahtan bağımsız, her zaman
        bükülüyor çünkü o pozisyon yönetiminin evrensel bir parçası.

        [YENİ] simdi_override: SADECE offline backtest için. Canlıda zaman
        throttle'ı gerçek saate (time.time()) göre işler - doğru olan budur.
        Ama backtest aylarca simüle veriyi dakikalar içinde "hızlandırılmış"
        oynattığı için gerçek saate göre throttle etmek, simüle edilen aylar
        boyunca mutasyonun neredeyse hiç tetiklenmemesi anlamına gelirdi.
        Backtest, o an işlenen mumun zaman damgasını buraya verir; canlıda bu
        parametre hiç kullanılmaz (None kalır), davranış değişmez.
        """
        if guncel_expectancy_r >= MIN_HEDEF_EXPECTANCY_R:
            return

        # [YENİ] Yeterli örnek yoksa mutasyona hiç girme (aşırı uyum koruması).
        # [KÖKTEN DÜZELTME] Artık TÜM paritelerin toplam örnek sayısına bakıyor
        # (bkz. sınıf docstring'i) - tek bir paritenin kendi başına 10 örneğe
        # ulaşmasını beklemek yerine.
        if self._toplam_ornek_sayisi() < MIN_MUTASYON_ORNEK_SAYISI:
            return

        # [YENİ] Son mutasyondan bu yana yeterli süre geçmediyse bekle
        simdi = simdi_override if simdi_override is not None else time.time()
        son_zaman = self.son_mutasyon_zamani.get(parite, 0)
        if simdi - son_zaman < MUTASYON_MIN_ARALIK_SANIYE:
            return
        self.son_mutasyon_zamani[parite] = simdi

        if parite not in DYNAMIC_SETTINGS:
            DYNAMIC_SETTINGS[parite] = varsayilan_ayar_seti(parite)

        ayar = DYNAMIC_SETTINGS[parite]
        # [DÜZELTME] Silah seçimi artık burada değil, her döngüde çalışan
        # silahlari_aktif_degerlendir()'de yapılıyor (bkz. yukarıdaki
        # docstring) - burada sadece o an AKTİF olan silahın (zaten
        # güncellenmiş) parametresi bükülüyor.
        aktif_silah = ayar["AKTIF_SILAH"]

        guclu_trend = adx_degeri > 25.0
        yatay_testere = adx_degeri <= 20.0

        if aktif_silah == "RSI":
            if guclu_trend:
                if ayar["RSI_LONG_GIRIS"] > 20.0:
                    ayar["RSI_LONG_GIRIS"] -= 0.5
                if ayar["RSI_SHORT_GIRIS"] < 80.0:
                    ayar["RSI_SHORT_GIRIS"] += 0.5
            elif yatay_testere:
                if ayar["RSI_LONG_GIRIS"] < 45.0:
                    ayar["RSI_LONG_GIRIS"] += 0.5
                if ayar["RSI_SHORT_GIRIS"] > 55.0:
                    ayar["RSI_SHORT_GIRIS"] -= 0.5

        elif aktif_silah == "BOLLINGER":
            # Güçlü trendde bantlar daralt sıkışırsa yalancı kırılım çok
            # olur - bandı genişlet. Yatayda ise fiyat zaten bantlar arasında
            # sekiyor, bandı daraltmak daha çok (ve daha isabetli) dokunuş yakalar.
            if guclu_trend and ayar["BOLLINGER_STD_CARPAN"] < 2.8:
                ayar["BOLLINGER_STD_CARPAN"] = round(ayar["BOLLINGER_STD_CARPAN"] + 0.1, 2)
            elif yatay_testere and ayar["BOLLINGER_STD_CARPAN"] > 1.4:
                ayar["BOLLINGER_STD_CARPAN"] = round(ayar["BOLLINGER_STD_CARPAN"] - 0.1, 2)

        elif aktif_silah == "MACD":
            # Güçlü trendde momentum sinyalleri zaten daha güvenilir - daha
            # zayıf histogramları bile kabul et (eşiği düşür). Yatayda
            # histogram küçük dalgalanmalarla sürekli işaret değiştirir -
            # sadece belirgin olanları say diye eşiği yükselt.
            if guclu_trend and ayar["MACD_MIN_HISTOGRAM_YUZDE"] > 0.0002:
                ayar["MACD_MIN_HISTOGRAM_YUZDE"] = round(ayar["MACD_MIN_HISTOGRAM_YUZDE"] - 0.00005, 6)
            elif yatay_testere and ayar["MACD_MIN_HISTOGRAM_YUZDE"] < 0.0015:
                ayar["MACD_MIN_HISTOGRAM_YUZDE"] = round(ayar["MACD_MIN_HISTOGRAM_YUZDE"] + 0.00005, 6)

        elif aktif_silah == "STOCH_RSI":
            if guclu_trend:
                if ayar["STOCH_RSI_ALT_ESIK"] < 30.0:
                    ayar["STOCH_RSI_ALT_ESIK"] += 0.5
                if ayar["STOCH_RSI_UST_ESIK"] > 70.0:
                    ayar["STOCH_RSI_UST_ESIK"] -= 0.5
            elif yatay_testere:
                if ayar["STOCH_RSI_ALT_ESIK"] > 15.0:
                    ayar["STOCH_RSI_ALT_ESIK"] -= 0.5
                if ayar["STOCH_RSI_UST_ESIK"] < 85.0:
                    ayar["STOCH_RSI_UST_ESIK"] += 0.5

        # ATR_STOP_CARPAN evrensel: hangi silah aktif olursa olsun çıkış
        # mesafesini (SL/TP haritasını) etkiliyor.
        if guclu_trend and ayar["ATR_STOP_CARPAN"] < 3.0:
            ayar["ATR_STOP_CARPAN"] += 0.1
        elif yatay_testere and ayar["ATR_STOP_CARPAN"] > 1.2:
            ayar["ATR_STOP_CARPAN"] -= 0.05

        self.notlari_dosyaya_yaz()

    def rsi_esiklerini_kalibre_et(self, parite, mumlar, indicators, simdi_override=None):
        """
        [YENİ - YÜZDELİK DİLİM KALİBRASYONU]
        Sabit sınıf bazlı RSI eşiği yerine, coinin KENDİ geçmiş RSI dağılımına
        bakıp "bu coin için aşırı satım/aşırı alım nedir" sorusunu cevaplar
        (bkz. matrix/indicators.py: rsi_yuzdelik_esikleri_hesapla). Yeterli
        mum birikmeden (RSI_PERSENTIL_MIN_MUM) ve periyot dolmadan
        (RSI_PERSENTIL_YENILEME_SANIYE) tekrar hesaplanmaz - hem gereksiz CPU
        kullanmasın hem de eşikler saniyede bir zıplamasın diye.

        Bu, ADX bazlı ince ayar mutasyonundan (yukarıdaki fonksiyon) BAĞIMSIZ
        çalışır: bu fonksiyon periyodik olarak "gerçek" temel eşiği coinin
        güncel geçmişinden yeniden kurar, ADX mutasyonu ise iki kalibrasyon
        arasında o temel üzerinde küçük ince ayarlar yapar.

        simdi_override: bkz. performansi_yargila_ve_mutasyon_tetikle - aynı
        sebep, aynı davranış (sadece backtest kullanır).
        """
        simdi = simdi_override if simdi_override is not None else time.time()
        son = self.son_esik_kalibrasyon_zamani.get(parite, 0)
        if simdi - son < RSI_PERSENTIL_YENILEME_SANIYE:
            return
        if len(mumlar) < RSI_PERSENTIL_MIN_MUM:
            return

        alt_esik, ust_esik = indicators.rsi_yuzdelik_esikleri_hesapla(
            mumlar, alt_persentil=RSI_PERSENTIL_ALT, ust_persentil=RSI_PERSENTIL_UST,
            min_mum=RSI_PERSENTIL_MIN_MUM)
        if alt_esik is None:
            return

        self.son_esik_kalibrasyon_zamani[parite] = simdi

        if parite not in DYNAMIC_SETTINGS:
            DYNAMIC_SETTINGS[parite] = varsayilan_ayar_seti(parite)

        DYNAMIC_SETTINGS[parite]["RSI_LONG_GIRIS"] = alt_esik
        DYNAMIC_SETTINGS[parite]["RSI_SHORT_GIRIS"] = ust_esik

    def notlari_dosyaya_yaz(self):
        """
        [DÜZELTME] Dosya yolu artık `cs.MUFETTIS_NOT_DOSYASI` ile çağrı anında
        okunuyor - offline backtest script'i bunu kendi dosyasına
        yönlendirip canlı botun gerçek müfettiş notlarını ezmeden ayrı
        çalışabilsin diye (bkz. execution/durum_kaydi.py aynı düzeltme).
        """
        try:
            os.makedirs(os.path.dirname(cs.MUFETTIS_NOT_DOSYASI), exist_ok=True)
            with open(cs.MUFETTIS_NOT_DOSYASI, "w", encoding="utf-8") as f:
                json.dump(self.silah_karne_havuzu, f, indent=4, ensure_ascii=False)
        except Exception:
            pass