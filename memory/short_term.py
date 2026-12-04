# memory/short_term.py
import time
from collections import defaultdict


class ShortTermMemory:
    """
    Kısa Vadeli Hafıza:
    Botun son açtığı işlemleri anlık olarak RAM üzerinde parite BAZINDA takip eder.
    Bir paritede üst üste gelen zararları koklayarak SADECE O PARİTEDE
    yeni işlem açmayı durdurma kararı alabilir.

    [DÜZELTME NOTU] Eski sürümde tek bir global `recent_trades` listesi vardı.
    Yani BTCUSDT'de üst üste 3 zarar olduğunda, hiçbir ilgisi olmayan
    DOGEUSDT'nin de yeni işlem açması engelleniyordu. Şimdi her parite
    kendi frenini kendi yönetiyor.

    [KÖKTEN DÜZELTME - offline backtest sırasında bulundu] Eskiden bu fren
    KALICIYDI: bir kez "üst üste 3 zarar" tetiklendiğinde o parite bir daha
    HİÇ yeni işlem açamıyordu (çünkü yeni işlem gelmediği için zarar serisi
    hiç kırılmıyordu) - bot yeniden başlatılana kadar sonsuza dek pasif
    kalıyordu, sessizce. 90 günlük bir backtest'te bu, birkaç pariteyi daha
    ilk günlerde kalıcı olarak devre dışı bırakıp aylarca hiçbir katkısı
    olmamasına yol açtı - canlıda da aynı risk var, sadece fark edilmemiş
    olabilir (kimse aylarca aynı botu kapatmadan izlemedi). Artık
    FREN_COOLDOWN_SANIYE (varsayılan 4 saat) sonra pariteye yeniden şans
    veriliyor: zarar serisi temizlenir, parite normal şekilde tekrar
    değerlendirilmeye başlar.
    """

    def __init__(self, max_memory_size=20, ust_uste_zarar_limiti=3, fren_cooldown_saniye=None):
        import config.settings as cs
        self.recent_trades = defaultdict(list)  # {parite: [{"sonuc":..,"pnl":..}, ...]}
        self.max_memory_size = max_memory_size
        self.ust_uste_zarar_limiti = ust_uste_zarar_limiti
        self.fren_cooldown_saniye = fren_cooldown_saniye if fren_cooldown_saniye is not None else cs.FREN_COOLDOWN_SANIYE
        # [DÜZELTME] Fren tetiklendiğinde eskiden bot_fren_yapmali_mi HER
        # çağrıldığında (canlıda saniyede bir, o parite için) uyarı mesajı
        # yeniden basılıyordu - terminali sonsuza dek aynı satırla dolduruyordu.
        # Artık sadece fren İLK devreye girdiğinde bir kez basılıyor.
        self._uyari_verildi = set()
        self._fren_baslangic_zamani = {}  # {parite: unix_zaman} - fren ilk ne zaman devreye girdi

    def islem_kaydet(self, parite, sonuc, pnl):
        """Yeni biten bir işlemi ilgili paritenin sıcak hafızasına ekler."""
        trade_data = {"sonuc": sonuc, "pnl": pnl}
        gecmis = self.recent_trades[parite]
        gecmis.append(trade_data)

        if len(gecmis) > self.max_memory_size:
            gecmis.pop(0)

        # Yeni bir işlem açılabildiyse (fren kalkmış demektir) ilgili bayrakları temizle.
        self._uyari_verildi.discard(parite)
        self._fren_baslangic_zamani.pop(parite, None)

    def bot_fren_yapmali_mi(self, parite, simdi_override=None):
        """
        Bu paritede üst üste N kez SL alındıysa True döner (sadece bu parite
        duraklar). FREN_COOLDOWN_SANIYE kadar süre geçince otomatik kalkar.

        simdi_override: SADECE offline backtest için (bkz. characters/inspector.py
        aynı desendeki açıklama) - canlıda gerçek saate göre işler.
        """
        gecmis = self.recent_trades.get(parite, [])
        if len(gecmis) < self.ust_uste_zarar_limiti:
            return False

        son_islemler = gecmis[-self.ust_uste_zarar_limiti:]
        tum_zarar_mi = all(t["sonuc"] == "SL" for t in son_islemler)
        if not tum_zarar_mi:
            return False

        simdi = simdi_override if simdi_override is not None else time.time()

        if parite not in self._fren_baslangic_zamani:
            self._fren_baslangic_zamani[parite] = simdi
            if parite not in self._uyari_verildi:
                self._uyari_verildi.add(parite)
                print(f"[KISA VADELİ HAFIZA] {parite.upper()}: üst üste {self.ust_uste_zarar_limiti} işlem ZARAR! "
                      f"Bu paritede {self.fren_cooldown_saniye // 60} dakika frene basılıyor.")
            return True

        gecen_sure = simdi - self._fren_baslangic_zamani[parite]
        if gecen_sure >= self.fren_cooldown_saniye:
            print(f"[KISA VADELİ HAFIZA] {parite.upper()}: fren süresi doldu, işlem aramaya yeniden izin veriliyor.")
            self.recent_trades[parite] = []
            self._fren_baslangic_zamani.pop(parite, None)
            self._uyari_verildi.discard(parite)
            return False

        return True