# core/engine.py
import asyncio
import time
import config.settings as cs
from network.socket_client import BinanceWebSocketClient
from matrix.dominans_matrix import MarketDominanceMatrix
from characters.investor import InvestorAgent
from characters.inspector import InspectorAgent
from memory.short_term import ShortTermMemory
from memory.long_term import LongTermMemory
from execution.entry_manager import EntryManager
from execution.order_manager import OrderManager
from characters.karar_motoru import KararMotoru
from network.efficiency_center import EfficiencyAndPerformanceCenter
from core.interface_manager import InterfaceManager
from config.settings import POPULER_PARITELER
from execution import durum_kaydi


class V3CoreEngine:
    def __init__(self):
        self.ws_client = BinanceWebSocketClient(POPULER_PARITELER)
        self.dominance_matrix = MarketDominanceMatrix()
        self.investor = InvestorAgent()
        self.inspector = InspectorAgent()
        self.short_memory = ShortTermMemory()
        self.long_memory = LongTermMemory()
        self.efficiency_center = EfficiencyAndPerformanceCenter()

        self.interface = InterfaceManager()
        self.entry_manager = EntryManager()
        # [YENİ] Karar Motoru (Ajan C): yapı/konfluens/hacim/emir defteri onayları
        self.karar_motoru = KararMotoru(self.investor.indicators)

        # OrderManager kendi içinde parite başına ExitManager oluşturuyor;
        # Inspector skor kartı, KararMotoru ise sinyal onayı için buraya bağlandı.
        self.orders = OrderManager(self.entry_manager, self.short_memory, self.long_memory,
                                    self.interface, self.inspector, self.karar_motoru)

        # [YENİ] Önceki oturumdan kalmış bir durum varsa (logs/bot_durumu.json)
        # devam et - eskiden her restart bakiyeyi/sayaçları sıfırlıyordu.
        self.orders.durumu_geri_yukle(durum_kaydi.durumu_yukle())

        self.loop_interval = 1
        self.rapor_periyodu = 600
        self.son_rapor_zamani = 0

    async def ana_akisi_baslat(self):
        gecmis_basarili, gecmis_toplam = await self.ws_client.gecmis_mumları_doldur()

        asyncio.create_task(self.ws_client.baglan_ve_dinle())
        await asyncio.sleep(5)

        self.orders.guncel_skor_yukle()
        durum, cpu, ram, ping = await self.efficiency_center.sistem_sagligini_raporla()
        self._baslangic_ozeti_yazdir(gecmis_basarili, gecmis_toplam, ping)

        acik_pariteler = [p for p in POPULER_PARITELER if self.orders.aktif_pozisyonlar[p]]
        self.interface.dashboard_ciz(self.ws_client.latest_prices.get("btcusdt", 0.0), self.orders.topham_tp_sayisi,
                                      self.orders.toplam_sl_sayisi, self.orders.toplam_be_sayisi, acik_pariteler,
                                      cpu, ram, ping, durum)
        # [DÜZELTME] Tanı raporu artık SADECE "TAM" seviyesinde basılıyor.
        # Eskiden "SESSIZ" seviyesinde de basılıyordu ki bu, "SESSIZ" adının
        # vaat ettiğinin (sadece özet + gerçek işlemler) tam tersiydi ve
        # terminali gereksiz doldurup asıl önemli mesajları gömüyordu.
        if cs.DEBUG_SEVIYESI == "TAM":
            self._tani_raporu_bas()
        self.son_rapor_zamani = time.time()

        while True:
            try:
                piyasa_tipi = await self.dominance_matrix.piyasa_röntgenini_cek()
                # [KÖKTEN DÜZELTME] Müfettiş'in mutasyonu durdurup durdurmayacağına
                # artık kazanma oranı değil, R-katsayısı bazlı expectancy karar
                # veriyor - bkz. memory/long_term.py: dinamik_expectancy_hesapla().
                guncel_expectancy = self.long_memory.dinamik_expectancy_hesapla()

                for parite in POPULER_PARITELER:
                    fiyat = self.ws_client.latest_prices.get(parite, 0.0)
                    if fiyat == 0.0:
                        continue

                    mumlar = self.ws_client.canli_mumlar.get(parite, [])
                    adx_val = self.investor.indicators.adx_hesapla(mumlar) if len(mumlar) >= 30 else 20.0

                    # [DÜZELTME] Silah seçimi artık parametre mutasyonundan
                    # (10+ kapanmış işlem + zaman/başarı şartı gerektiren, ağır
                    # şartlı bir işlem) AYRILDI - her döngüde, geçmiş yoksa bile
                    # o anki piyasa rejimine en uygun silahı nötr skorla seçer.
                    # Eskiden yeni/az işlemli bir coin haftalarca sadece RSI'a
                    # mahkum kalabiliyordu.
                    self.inspector.silahlari_aktif_degerlendir(parite, piyasa_tipi)
                    self.inspector.performansi_yargila_ve_mutasyon_tetikle(parite, guncel_expectancy, piyasa_tipi, adx_val)
                    # [YENİ] Yüzdelik dilim bazlı RSI kalibrasyonu - kendi içinde
                    # throttled (RSI_PERSENTIL_YENILEME_SANIYE), her tick'te
                    # çağırmak güvenli, gereksiz iş yapmaz.
                    self.inspector.rsi_esiklerini_kalibre_et(parite, mumlar, self.investor.indicators)

                    aktif_silah = cs.DYNAMIC_SETTINGS[parite].get("AKTIF_SILAH",
                                                                   "RSI") if parite in cs.DYNAMIC_SETTINGS else "RSI"

                    self.orders.pozisyonlari_canli_takip_et(parite, fiyat, piyasa_tipi, mumlar, self.investor)
                    # Not: fren kontrolü artık OrderManager.yeni_sinyal_ara_ve_gir içinde,
                    # parite bazlı yapılıyor (bkz. short_memory.bot_fren_yapmali_mi(parite)).
                    # Bir coindeki kötü seri diğer 9 coini durdurmuyor.
                    await self.orders.yeni_sinyal_ara_ve_gir(parite, fiyat, mumlar, self.dominance_matrix, aktif_silah,
                                                              self.investor)

                simdiki_zaman = time.time()
                if simdiki_zaman - self.son_rapor_zamani >= self.rapor_periyodu:
                    durum, cpu, ram, ping = await self.efficiency_center.sistem_sagligini_raporla()
                    self.orders.guncel_skor_yukle()
                    acik_pariteler = [p for p in POPULER_PARITELER if self.orders.aktif_pozisyonlar[p]]

                    # [YENİ] Bu periyotta hangi katmanın kaç sinyali elediğini ve
                    # kaç kere websocket koptuğunu tek satırlık özetle rapora ekliyoruz.
                    # Amaç: "neden az işlem açılıyor" sorusuna spam yapmadan (TAM
                    # seviyesine geçmeden) cevap verebilmek - bağlantı mı, mantıksal
                    # filtreler mi diye ayırt edilebiliyor.
                    eleme_sayaclari = self.orders.eleme_sayaclarini_al_ve_sifirla()
                    ws_kopma_sayisi = self.ws_client.kopma_sayisini_al_ve_sifirla()

                    self.interface.dashboard_ciz(self.ws_client.latest_prices.get("btcusdt", 0.0),
                                                  self.orders.topham_tp_sayisi, self.orders.toplam_sl_sayisi,
                                                  self.orders.toplam_be_sayisi, acik_pariteler, cpu, ram, ping, durum,
                                                  eleme_sayaclari=eleme_sayaclari, ws_kopma_sayisi=ws_kopma_sayisi,
                                                  ortalama_r=self.long_memory.dinamik_expectancy_hesapla())

                    if cs.DEBUG_SEVIYESI == "TAM":
                        self._tani_raporu_bas()

                    self.son_rapor_zamani = time.time()

            except Exception as e:
                self.interface.kritik_hata_mesaji(str(e))
            await asyncio.sleep(self.loop_interval)

    def _baslangic_ozeti_yazdir(self, gecmis_basarili, gecmis_toplam, ping):
        """
        [YENİ] Tüm açılış adımlarını (geçmiş veri, websocket, ping) TEK bir
        özet blokta gösterir. Eskiden bunlar "sistem: ... başladı" şeklinde
        4-5 ayrı dosyadan, ayrı ayrı satırlar halinde geliyordu.
        """
        baglanti_durumu = "bağlı" if self.ws_client.is_connected else "bağlanıyor..."
        print("\n" + "=" * 60)
        print("MARK III başlatıldı")
        print("-" * 60)
        print(f"  izlenen parite     : {gecmis_toplam}")
        print(f"  geçmiş veri        : {gecmis_basarili}/{gecmis_toplam} parite hazır")
        print(f"  websocket          : {baglanti_durumu}")
        print(f"  borsa pingi        : {ping}ms")
        print(f"  sanal bakiye       : {self.orders.sanal_bakiye:.2f}$")
        print(f"  rapor periyodu     : {self.rapor_periyodu // 60} dakikada bir")
        print(f"  tanı seviyesi      : {cs.DEBUG_SEVIYESI}  (durum dosyası: logs/bot_durumu.json)")
        print("=" * 60 + "\n")

    def _tani_raporu_bas(self):
        """
        [TANI RAPORU] Sadece DEBUG_SEVIYESI "TAM" iken her 10 dakikalık raporun
        altında basılır ("SESSIZ" ve "KAPALI"da hiç basılmaz - önceden yanlışlıkla
        "SESSIZ"da da basılıyordu). Hangi paritenin RSI'ı nerede, üst trend ne
        yönde - kurulum/sorun giderme sırasında hızlı bir durum görünürlüğü sağlar.
        """
        print("--- [TANI RAPORU] parite bazlı indikatör durumu ---")
        for parite in POPULER_PARITELER:
            mumlar = self.ws_client.canli_mumlar.get(parite, [])
            if len(mumlar) < 30:
                print(f"  {parite.upper():8s} | henüz yeterli mum yok ({len(mumlar)}/30)")
                continue

            aktif_silah = cs.DYNAMIC_SETTINGS.get(parite, {}).get("AKTIF_SILAH", "RSI")
            rsi_deger = self.investor.indicators.rsi_hesapla(mumlar)
            long_esik = cs.DYNAMIC_SETTINGS.get(parite, {}).get("RSI_LONG_GIRIS", 30.0)
            short_esik = cs.DYNAMIC_SETTINGS.get(parite, {}).get("RSI_SHORT_GIRIS", 70.0)
            ust_trend = self.investor.indicators.ust_zaman_dilimi_trend_yonu(
                mumlar, cs.UST_ZAMAN_DILIMI_EMA_KISA, cs.UST_ZAMAN_DILIMI_EMA_UZUN)

            print(f"  {parite.upper():8s} | silah: {aktif_silah:9s} | rsi: {rsi_deger:5.1f} "
                  f"(long<{long_esik:.0f} / short>{short_esik:.0f}) | ust_trend: {ust_trend}")
        print("----------------------------------------------------\n")


if __name__ == "__main__":
    asyncio.run(V3CoreEngine().ana_akisi_baslat())