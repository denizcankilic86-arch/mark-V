# network/efficiency_center.py
import time
import psutil
import aiohttp


class EfficiencyAndPerformanceCenter:
    """
    Verimlilik ve Performans Merkezi:
    Ana motoru yormadan, bağımsız bir asenkron görev olarak bilgisayarın CPU/RAM
    yükünü ve borsa bağlantı kalitesini (gerçek gecikmeyi) takip eder.

    [DÜZELTME NOTU] Eski sürümde ping "psutil.time.time() % 40 + 10" ile
    uyduruluyordu. Bu fonksiyon zaten seyrek çağrıldığı için (10dk'da bir),
    gerçek bir HTTP isteğiyle ölçüm yapmak sunucuya ekstra yük bindirmez.
    """

    def __init__(self):
        self.cpu_usage_threshold = 85.0
        self.ram_usage_threshold = 90.0
        self.ping_url = "https://api.binance.com/api/v3/ping"

    async def _gercek_ping_olc(self):
        """Binance'e küçük bir istek atıp gidiş-dönüş süresini ms cinsinden ölçer."""
        try:
            baslangic = time.perf_counter()
            async with aiohttp.ClientSession() as session:
                async with session.get(self.ping_url, timeout=5) as resp:
                    await resp.read()
            bitis = time.perf_counter()
            return round((bitis - baslangic) * 1000, 1)
        except Exception:
            return 999.0  # Ölçülemediyse kötü bağlantı olarak işaretle

    async def sistem_sagligini_raporla(self):
        """
        Asenkron olarak bilgisayar donanımının ve bağlantının röntgenini çeker.
        [YENİ] Artık burada print YAPMIYOR - bu bilgi zaten interface_manager'ın
        "performans raporu" bloğunda gösteriliyor; eskiden aynı veri iki farklı
        formatta iki kez basılıyordu.
        """
        cpu = psutil.cpu_percent(interval=None)
        ram = psutil.virtual_memory().percent
        ping_suresi_ms = await self._gercek_ping_olc()

        durum = "MÜKEMMEL"
        if cpu > self.cpu_usage_threshold or ram > self.ram_usage_threshold:
            durum = "TEHLİKELİ_YÜKSEK_YÜK"
        elif ping_suresi_ms > 300:
            durum = "ZAYIF_BAĞLANTI_GECİKMESİ"

        return durum, cpu, ram, ping_suresi_ms