# execution/order_manager.py
from collections import defaultdict
from config.settings import (
    POPULER_PARITELER, SANAL_BASLANGIC_BAKIYESI, DEBUG_SEVIYESI,
    ONAY_KATMANLARI_AKTIF, DESTEK_DIRENC_LOOKBACK
)
from execution.exit_manager import ExitManager
from execution import risk_manager as risk
from execution import durum_kaydi


class OrderManager:
    """
    Emir ve Takip Motoru (Ajan Order): 10 coinin aktif pozisyon durumunu,
    kâr/zarar kapatma kontrollerini ve bakiye güncellemelerini yönetir.
    Risk hesapları risk_manager.py'de, sinyal onayı karar_motoru.py'de,
    kalıcı durum anlık görüntüsü durum_kaydi.py'de - bu dosya sadece akışı yönetir.
    """

    def __init__(self, entry_manager, short_memory, long_memory, interface, inspector, karar_motoru):
        self.entry_manager = entry_manager
        self.short_memory = short_memory
        self.long_memory = long_memory
        self.interface = interface
        self.inspector = inspector
        self.karar_motoru = karar_motoru

        self.exit_managers = {p: ExitManager(parite=p) for p in POPULER_PARITELER}

        self.sanal_bakiye = SANAL_BASLANGIC_BAKIYESI
        # [DÜZELTME] self.kaldirac artık burada tutulmuyor - kaldıraç artık
        # sabit değil, her işlemde risk.dinamik_kaldirac_hesapla() ile o
        # işlemin kendi ATR'ına göre ayrıca hesaplanıyor (bkz. aşağıda).

        self.aktif_pozisyonlar = {p: None for p in POPULER_PARITELER}
        self.poz_sl_seviyeleri = {p: 0.0 for p in POPULER_PARITELER}
        self.poz_tp2_seviyeleri = {p: 0.0 for p in POPULER_PARITELER}
        self.kullanilan_silahlar = {p: "RSI" for p in POPULER_PARITELER}
        self.son_tp_durumlari = {p: 0 for p in POPULER_PARITELER}
        self.poz_notional = {p: 0.0 for p in POPULER_PARITELER}
        self.poz_kalan_notional = {p: 0.0 for p in POPULER_PARITELER}
        # [YENİ] R-katsayısı (R-multiple) hesaplamak için: pozisyon açılırken
        # baştaki risk (giriş-SL mesafesi x notional) ve kademeli TP1 dahil o
        # ana kadar gerçekleşmiş toplam pnl. Kapanışta r = toplam_pnl / ilk_risk.
        self.poz_ilk_risk = {p: 0.0 for p in POPULER_PARITELER}
        self.poz_realized_pnl = {p: 0.0 for p in POPULER_PARITELER}
        # [YENİ] TP2'nin ATR bazlı mı yoksa yakın bir destek/direnç tarafından
        # mı sınırlandığını ve ilk tp2 mesafesini (yüzde) kaydeder - "TP2 neden
        # hiç vurulmuyor" sorusunu işlem kaydından ölçebilmek için.
        self.poz_tp_sinirlandi = {p: False for p in POPULER_PARITELER}
        self.poz_tp2_mesafe_yuzde = {p: 0.0 for p in POPULER_PARITELER}
        # [YENİ] Pozisyonun ne kadar süre açık kaldığını ölçebilmek için: açılış
        # anındaki SİMÜLE edilmiş zaman (backtest'te). Canlıda hep None kalır -
        # canlı zaten terminaldeki gerçek saatlerden süreyi görebiliyor; asıl
        # ihtiyaç backtest'te idi çünkü konsoldaki saat orada GERÇEK bilgisayar
        # saatiydi (simülasyonun ne kadar hızlı koştuğunu gösteriyordu), simüle
        # edilen piyasa zamanını değil - pozisyon süresini konsoldan ölçmek
        # mümkün değildi.
        self.poz_acilis_zamani = {p: None for p in POPULER_PARITELER}

        self.topham_tp_sayisi = 0
        self.toplam_sl_sayisi = 0
        self.toplam_be_sayisi = 0  # [YENİ] TP1 sonrası basabas/trailing'den kapananlar - ayrı sayılıyor
        self.toplam_odenen_komisyon = 0.0

        # [YENİ] Hangi onay katmanının kaç sinyali elediğini tutar (periyodik
        # raporda tek satırlık özet olarak gösterilir, sonra sıfırlanır).
        self.eleme_sayaclari = defaultdict(int)
        # [YENİ] Aynı elemeleri AYRICA hangi SİLAH aktifken olduğuna göre de
        # tutar - "STOCH_RSI sinyalleri, kendisiyle ilgisi olmayan sabit
        # RSI+MACD+BOLLINGER konfluens üçlüsü yüzünden orantısız eleniyor mu"
        # gibi soruları ölçebilmek için. Sadece backtest raporunda kullanılır,
        # canlıda hiç okunmuyor (bellek/performans derdi yok, 4x4 küçük bir tablo).
        self.eleme_sayaclari_silah_bazli = defaultdict(lambda: defaultdict(int))

    def guncel_skor_yukle(self):
        pass

    def durumu_geri_yukle(self, veri):
        """
        [YENİ] Bot yeniden başlatıldığında logs/bot_durumu.json'da kaydedilmiş
        bir önceki oturum varsa (veri not None) ondan devam eder: bakiye,
        TP/SL/BE sayaçları, ödenen komisyon ve açık pozisyonlar geri yüklenir.
        Eskiden her restart bakiyeyi 1000$'a sıfırlıyordu.

        Not: en_iyi_fiyat (trailing stop'un çapa noktası) diskte tutulmuyordu,
        bu yüzden TP1 sonrası restore edilen bir pozisyonda trailing, restore
        anındaki güncel fiyattan yeniden çapalanır - küçük bir hassasiyet
        kaybı ama kabul edilebilir (SL seviyesinin kendisi zaten aynen geri yüklenir).
        """
        if not veri:
            return

        self.sanal_bakiye = veri.get("sanal_bakiye", self.sanal_bakiye)
        self.topham_tp_sayisi = veri.get("toplam_tp", self.topham_tp_sayisi)
        self.toplam_sl_sayisi = veri.get("toplam_sl", self.toplam_sl_sayisi)
        self.toplam_be_sayisi = veri.get("toplam_be", self.toplam_be_sayisi)
        self.toplam_odenen_komisyon = veri.get("toplam_odenen_komisyon", self.toplam_odenen_komisyon)

        acik_pozisyonlar = veri.get("acik_pozisyonlar", {})
        for parite, poz in acik_pozisyonlar.items():
            if parite not in self.exit_managers:
                continue
            exit_manager = self.exit_managers[parite]
            exit_manager.pozisyonu_teslim_al(poz["yon"], poz["giris_fiyati"], poz["sl"], poz["tp1"], poz["tp2"])
            exit_manager.kademeli_tp_durumu = poz.get("kademeli_tp_durumu", 0)

            self.aktif_pozisyonlar[parite] = poz["yon"]
            self.poz_sl_seviyeleri[parite] = poz["sl"]
            self.poz_tp2_seviyeleri[parite] = poz["tp2"]
            self.kullanilan_silahlar[parite] = poz.get("silah", "RSI")
            self.son_tp_durumlari[parite] = poz.get("kademeli_tp_durumu", 0)
            notional = poz.get("notional", 0.0)
            self.poz_notional[parite] = notional
            self.poz_kalan_notional[parite] = notional
            self.poz_ilk_risk[parite] = poz.get("ilk_risk", 0.0)
            self.poz_realized_pnl[parite] = poz.get("realized_pnl_so_far", 0.0)

        if acik_pozisyonlar or veri.get("sanal_bakiye") is not None:
            print(f"[DURUM GERİ YÜKLEME] Önceki oturumdan devam ediliyor: bakiye={self.sanal_bakiye:.2f}$, "
                  f"{len(acik_pozisyonlar)} açık pozisyon geri yüklendi.")

    def eleme_sayaclarini_al_ve_sifirla(self):
        """Periyodik rapor bu sayaçları okuyup sıfırlar - böylece rapor her zaman
        'son periyotta' ne olduğunu gösterir, başlangıçtan beri birikeni değil."""
        sayaclar = dict(self.eleme_sayaclari)
        self.eleme_sayaclari.clear()
        return sayaclar

    def eleme_sayaclari_silah_bazli_ozet(self):
        """[YENİ] Sadece backtest raporu için: hangi silahın hangi katmanda
        ne kadar elendiğini gösteren çapraz tablo. Periyodik sıfırlanmaz -
        koşunun tamamını gösterir (canlıda hiç çağrılmıyor)."""
        return {silah: dict(katmanlar) for silah, katmanlar in self.eleme_sayaclari_silah_bazli.items()}

    def _tani_yaz(self, mesaj):
        """DEBUG_SEVIYESI 'TAM' değilse eleme/onay gerekçesi mesajları basılmaz."""
        if DEBUG_SEVIYESI == "TAM":
            print(mesaj)

    def _komisyon_uygula(self, notional):
        komisyon = risk.komisyon_hesapla(notional)
        self.sanal_bakiye -= komisyon
        self.toplam_odenen_komisyon += komisyon
        return komisyon

    def _gercek_pnl_hesapla(self, yon, giris_fiyati, cikis_fiyati, notional):
        """Kaldıraçlı gerçek fiyat farkına göre kâr/zarar (USD); komisyon ayrı düşülür."""
        if giris_fiyati <= 0:
            return 0.0
        yuzde_degisim = (cikis_fiyati - giris_fiyati) / giris_fiyati
        if yon == "SHORT":
            yuzde_degisim = -yuzde_degisim
        return notional * yuzde_degisim

    # --- TAKİP / KAPATMA ---

    def pozisyonlari_canli_takip_et(self, parite, fiyat, piyasa_tipi, mumlar, investor, simdi_override=None):
        """Açık pozisyonların kâr/zarar ve esnek seviye durumlarını anlık yönetir.

        simdi_override: SADECE offline backtest için (bkz. pozisyonu_kapat)."""
        if not self.aktif_pozisyonlar[parite]:
            return

        exit_manager = self.exit_managers[parite]
        guncel_atr = investor.indicators.atr_hesapla(mumlar) if len(mumlar) >= 14 else 15.0
        exit_manager.piyasaya_göre_seviyeleri_esnet(fiyat, guncel_atr, piyasa_tipi)
        self.poz_sl_seviyeleri[parite] = exit_manager.sl
        self.poz_tp2_seviyeleri[parite] = exit_manager.tp2

        if exit_manager.kademeli_tp_durumu == 1 and self.son_tp_durumlari[parite] == 0:
            self.son_tp_durumlari[parite] = 1
            yon = self.aktif_pozisyonlar[parite]
            yarim_notional = self.poz_notional[parite] / 2.0

            efektif_cikis = risk.slippage_uygula(yon, fiyat, "CIKIS")
            anlik_pnl = self._gercek_pnl_hesapla(yon, exit_manager.giris_fiyati, efektif_cikis, yarim_notional)
            self.sanal_bakiye += anlik_pnl
            self._komisyon_uygula(yarim_notional)

            self.poz_kalan_notional[parite] = yarim_notional
            # [YENİ] R-katsayısı, işlemin TAMAMINI (TP1'de alınan kısım dahil)
            # kapsamalı - yoksa kademeli TP'nin getirdiği kâr R hesabından
            # tamamen düşer, gerçek performansı olduğundan kötü gösterir.
            self.poz_realized_pnl[parite] += anlik_pnl
            self.interface.anlik_islem_bildirimi("KADEMELI_TP", {
                "parite": parite, "bakiye": self.sanal_bakiye,
                "sl": self.poz_sl_seviyeleri[parite], "pnl": anlik_pnl
            })
            durum_kaydi.durumu_kaydet(self)

        # [DÜZELTME] TP1 zaten alınmışsa (kademeli_tp_durumu == 1), stop seviyesine
        # dokunmak artık gerçek bir "SL" (zarar) değil - kısmi kâr sonrası basabas/
        # trailing'den çıkış demek. Eskiden ikisi de "SL" olarak kaydediliyordu; bu
        # hem işlem geçmişinde kârlı bir işlemi zarar gibi gösteriyordu hem de
        # short_term hafızadaki "üst üste 3 SL -> paritede dur" frenini haksız yere
        # tetikleyip botun az işlem açmasına katkıda bulunuyordu.
        yon = self.aktif_pozisyonlar[parite]
        if yon == "LONG":
            if fiyat <= self.poz_sl_seviyeleri[parite]:
                sonuc = "BE" if exit_manager.kademeli_tp_durumu == 1 else "SL"
                self.pozisyonu_kapat(parite, sonuc, fiyat, simdi_override)
            elif fiyat >= self.poz_tp2_seviyeleri[parite]:
                self.pozisyonu_kapat(parite, "TP", fiyat, simdi_override)
        elif yon == "SHORT":
            if fiyat >= self.poz_sl_seviyeleri[parite]:
                sonuc = "BE" if exit_manager.kademeli_tp_durumu == 1 else "SL"
                self.pozisyonu_kapat(parite, sonuc, fiyat, simdi_override)
            elif fiyat <= self.poz_tp2_seviyeleri[parite]:
                self.pozisyonu_kapat(parite, "TP", fiyat, simdi_override)

    def pozisyonu_kapat(self, parite, sonuc, fiyat, simdi_override=None):
        """İşlemi bitirir, gerçek fiyat farkı + komisyon/slippage'a göre bakiyeyi günceller.

        simdi_override: SADECE offline backtest için - pozisyonun ne kadar
        SİMÜLE edilmiş süre açık kaldığını CSV'ye yazabilmek için (canlıda
        terminaldeki gerçek saatler zaten bunu gösteriyor, backtest'te ise
        konsoldaki saat gerçek bilgisayar saati olduğundan bu bilgi başka
        türlü elde edilemezdi)."""
        exit_manager = self.exit_managers[parite]
        yon = self.aktif_pozisyonlar[parite]
        kalan_notional = self.poz_kalan_notional[parite] if self.poz_kalan_notional[parite] > 0 else self.poz_notional[parite]

        efektif_cikis = risk.slippage_uygula(yon, fiyat, "CIKIS")
        pnl = self._gercek_pnl_hesapla(yon, exit_manager.giris_fiyati, efektif_cikis, kalan_notional)
        self.sanal_bakiye += pnl
        self._komisyon_uygula(kalan_notional)

        if sonuc == "TP":
            self.topham_tp_sayisi += 1
        elif sonuc == "BE":
            self.toplam_be_sayisi += 1
        else:
            self.toplam_sl_sayisi += 1

        # [YENİ] R-katsayısı = (TP1 dahil TÜM işlemin toplam pnl'i) / (pozisyon
        # açılırken risklenen BAŞLANGIÇ tutarı). Kazanma oranından bağımsız,
        # risk-ayarlı gerçek performansı gösterir - bkz. memory/long_term.py.
        toplam_pnl = self.poz_realized_pnl[parite] + pnl
        ilk_risk = self.poz_ilk_risk[parite]
        r_katsayisi = round(toplam_pnl / ilk_risk, 4) if ilk_risk > 0 else 0.0

        # [YENİ] Pozisyon ne kadar (simüle edilmiş) süre açık kaldı - SADECE
        # backtest'te doludur (simdi_override ve açılış zamanı ikisi de varsa).
        acilis_zamani = self.poz_acilis_zamani[parite]
        sure_dakika = None
        if simdi_override is not None and acilis_zamani is not None:
            sure_dakika = round((simdi_override - acilis_zamani) / 60.0, 1)

        self.short_memory.islem_kaydet(parite, sonuc, pnl)
        self.long_memory.kalici_islem_yaz({
            "parite": parite, "sonuc": sonuc, "pnl": pnl,
            "yon": yon, "fiyat": efektif_cikis, "silah": self.kullanilan_silahlar[parite],
            "r_katsayisi": r_katsayisi, "sure_dakika": sure_dakika,
            # [YENİ] TP2'nin neden hiç vurulmadığını (yakın destek/direnç mi,
            # yoksa trailing/basabas mı araya giriyor) ölçebilmek için.
            "tp2_sinirlandi": self.poz_tp_sinirlandi[parite],
            "tp2_mesafe_yuzde": round(self.poz_tp2_mesafe_yuzde[parite] * 100, 3)
        })
        self.inspector.karneyi_guncelle(parite, self.kullanilan_silahlar[parite], sonuc)

        self.interface.anlik_islem_bildirimi("POZ_KAPANDI",
                                              {"parite": parite, "sonuc": sonuc, "pnl": pnl, "fiyat": efektif_cikis,
                                               "bakiye": self.sanal_bakiye})

        self.aktif_pozisyonlar[parite] = None
        self.poz_notional[parite] = 0.0
        self.poz_kalan_notional[parite] = 0.0
        self.poz_ilk_risk[parite] = 0.0
        self.poz_realized_pnl[parite] = 0.0
        self.poz_acilis_zamani[parite] = None
        self.poz_tp_sinirlandi[parite] = False
        self.poz_tp2_mesafe_yuzde[parite] = 0.0
        durum_kaydi.durumu_kaydet(self)

    # --- YENİ İŞLEM ARAMA ---

    async def yeni_sinyal_ara_ve_gir(self, parite, fiyat, canli_mum_verisi, dominans_matrix, aktif_silah, investor,
                                      simdi_override=None):
        """Pozisyon yoksa kurallara göre yeni bir işlem kurgular.

        simdi_override: SADECE offline backtest için, parite frenindeki
        cooldown'un simüle edilen zamana göre işlemesi için short_memory'ye
        iletilir - bkz. memory/short_term.py. Canlıda hiç kullanılmaz.
        """
        if self.aktif_pozisyonlar[parite] or self.short_memory.bot_fren_yapmali_mi(parite, simdi_override):
            return

        sinyal, silah_adi = await investor.strateji_kontrol_et(parite, canli_mum_verisi, dominans_matrix, aktif_silah)
        if sinyal not in ["LONG", "SHORT"]:
            return

        self._tani_yaz(f"[TANI] {parite.upper()}: {silah_adi} sinyali üretti -> {sinyal} (filtreler kontrol ediliyor)")

        if ONAY_KATMANLARI_AKTIF:
            onay_gecti, katman, sebep = await self.karar_motoru.nihai_onay(parite, sinyal, canli_mum_verisi)
            if not onay_gecti:
                self.eleme_sayaclari[katman] += 1
                self.eleme_sayaclari_silah_bazli[silah_adi][katman] += 1
                self._tani_yaz(f"[TANI] {parite.upper()}: {katman} KATMANI ELEDİ ({sebep})")
                return
            self._tani_yaz(f"[TANI] {parite.upper()}: tüm onay katmanları geçti ({sebep})")

        guncel_atr = investor.indicators.atr_hesapla(canli_mum_verisi) if len(canli_mum_verisi) >= 14 else 15.0
        exit_manager = self.exit_managers[parite]

        if not risk.komisyon_karsilaniyor_mu(exit_manager, fiyat, guncel_atr):
            self.eleme_sayaclari["KOMISYON"] += 1
            self.eleme_sayaclari_silah_bazli[silah_adi]["KOMISYON"] += 1
            self._tani_yaz(f"[TANI] {parite.upper()}: KOMİSYON FİLTRESİ ELEDİ (hedef mesafe komisyonu karşılamıyor)")
            return

        butce = risk.dinamik_butce_hesapla(self.sanal_bakiye)
        # [YENİ] Kaldıraç artık sabit değil - bu işlemin kendi ATR'ına göre
        # hesaplanıyor (oynak anda düşer, sakin anda yükselir). bkz.
        # risk_manager.dinamik_kaldirac_hesapla().
        kaldirac = risk.dinamik_kaldirac_hesapla(fiyat, guncel_atr)
        notional = butce * kaldirac

        if risk.maruziyet_limiti_asiliyor_mu(self.sanal_bakiye, self.aktif_pozisyonlar, self.poz_notional,
                                              self.poz_kalan_notional, parite, sinyal, notional):
            self.eleme_sayaclari["MARUZIYET"] += 1
            self.eleme_sayaclari_silah_bazli[silah_adi]["MARUZIYET"] += 1
            self._tani_yaz(f"[TANI] {parite.upper()}: MARUZİYET LİMİTİ ELEDİ (aynı yönde pozisyon toplamı sınırı aşıyor)")
            return

        destek, direnc = investor.indicators.destek_direnc_bul(canli_mum_verisi, DESTEK_DIRENC_LOOKBACK)
        efektif_giris_fiyat = risk.slippage_uygula(sinyal, fiyat, "GIRIS")
        onay, tp_sinirlandi_mi = await self.entry_manager.islem_kurgula_ve_giriş(
            exit_manager, sinyal, efektif_giris_fiyat, guncel_atr, kaldirac, destek, direnc)
        if onay:
            self._komisyon_uygula(notional)

            self.aktif_pozisyonlar[parite] = exit_manager.aktif_pozisyon
            self.poz_sl_seviyeleri[parite] = exit_manager.sl
            self.poz_tp2_seviyeleri[parite] = exit_manager.tp2
            self.kullanilan_silahlar[parite] = aktif_silah
            self.son_tp_durumlari[parite] = 0
            self.poz_notional[parite] = notional
            self.poz_kalan_notional[parite] = notional
            # [YENİ] R-katsayısı hesabı için başlangıç riskini burada, pozisyon
            # henüz taze açılmışken (SL trailing/basabas ile değişmeden önce)
            # sabitliyoruz - R hep AYNI referans risk büyüklüğüne göre ölçülsün diye.
            risk_yuzdesi = abs(efektif_giris_fiyat - exit_manager.sl) / efektif_giris_fiyat if efektif_giris_fiyat > 0 else 0.0
            self.poz_ilk_risk[parite] = notional * risk_yuzdesi
            self.poz_realized_pnl[parite] = 0.0
            self.poz_acilis_zamani[parite] = simdi_override
            self.poz_tp_sinirlandi[parite] = tp_sinirlandi_mi
            self.poz_tp2_mesafe_yuzde[parite] = abs(exit_manager.tp2 - efektif_giris_fiyat) / efektif_giris_fiyat \
                if efektif_giris_fiyat > 0 else 0.0

            self.interface.anlik_islem_bildirimi("POZ_ACILDI", {
                "parite": parite, "yon": sinyal, "kalidirac": kaldirac, "fiyat": efektif_giris_fiyat,
                "miktar": butce, "bakiye": self.sanal_bakiye,
                "sl": self.poz_sl_seviyeleri[parite], "tp1": exit_manager.tp1,
                "tp2": self.poz_tp2_seviyeleri[parite]
            })
            durum_kaydi.durumu_kaydet(self)