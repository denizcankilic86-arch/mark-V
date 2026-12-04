# network/socket_client.py
import asyncio
import json
import aiohttp
from config.settings import MUM_TAMPON_BOYUTU


class BinanceWebSocketClient:
    """
    Çoklu evren veri istasyonu:
    10 ayrı parite için ayrı bağlantı açmaz. Binance combined stream kullanarak
    tek bir asenkron hat üzerinden 10 coini birden dinler.

    [YENİ] Açılış artık sessiz: ara adımlar (indirme ilerlemesi, bağlantı
    kuruldu mesajı) tek tek basılmıyor - engine.py tek bir özet blokta
    gösteriyor. Sadece gerçek sorunlar (bir paritenin geçmişi inmedi,
    bağlantı koptu) hâlâ konsola düşüyor, çünkü bunlar aksiyon gerektirebilir.
    """

    def __init__(self, pariteler=None):
        self.pariteler = pariteler or [
            "btcusdt", "ethusdt", "solusdt", "bnbusdt", "adausdt",
            "xrpusdt", "dotusdt", "avaxusdt", "linkusdt", "dogeusdt"
        ]

        stream_adresleri = "/".join([f"{p}@kline_1m" for p in self.pariteler])
        self.socket_url = f"wss://stream.binance.com:9443/stream?streams={stream_adresleri}"

        self.rest_klines_url = "https://api.binance.com/api/v3/klines"
        self.rest_ping_url = "https://api.binance.com/api/v3/ping"

        self.is_running = False
        self.is_connected = False

        self.latest_prices = {p: 0.0 for p in self.pariteler}
        self.canli_mumlar = {p: [] for p in self.pariteler}

        # [YENİ] Bu oturumda kaç kere bağlantı koptuğunu sayar. Periyodik
        # raporda gösterilip sonra sıfırlanır - "az işlem" şikayetinin bağlantı
        # kaynaklı mı olduğunu ayırt etmek için.
        self.reconnect_sayisi = 0

    def kopma_sayisini_al_ve_sifirla(self):
        sayi = self.reconnect_sayisi
        self.reconnect_sayisi = 0
        return sayi

    async def gecmis_mumları_doldur(self):
        """
        10 coinin geçmiş MUM_TAMPON_BOYUTU kadar mumunu paralel indirir.
        [YENİ] Eskiden sabit 100'dü; yüzdelik dilim bazlı RSI kalibrasyonu
        (bkz. characters/inspector.py) anlamlı bir dağılım görebilsin diye
        artık MUM_TAMPON_BOYUTU (varsayılan 500) kullanılıyor.
        Dönüş: (basarili_sayisi, toplam_sayisi) - engine bunu tek satırlık
        özet raporda kullanır, burada ayrıca print yapılmaz.
        """
        basarili = 0

        async def tek_parite_indir(session, parite):
            nonlocal basarili
            params = {"symbol": parite.upper(), "interval": "1m", "limit": MUM_TAMPON_BOYUTU}
            try:
                async with session.get(self.rest_klines_url, params=params, timeout=10) as resp:
                    if resp.status == 200:
                        raw_data = await resp.json()
                        self.canli_mumlar[parite] = [
                            [int(m[0]), float(m[1]), float(m[2]), float(m[3]), float(m[4]), float(m[5])]
                            for m in raw_data
                        ]
                        basarili += 1
                    else:
                        print(f"UYARI: {parite} geçmişi indirilemedi (HTTP {resp.status}).")
            except Exception as e:
                print(f"UYARI: {parite} geçmişi indirilirken hata: {e}")

        try:
            async with aiohttp.ClientSession() as session:
                gorevler = [tek_parite_indir(session, p) for p in self.pariteler]
                await asyncio.gather(*gorevler)
        except Exception as e:
            print(f"KRİTİK UYARI: GEÇMİŞ VERİ MATRİSİ DOLDURULAMADI! HATA: {str(e).upper()}")

        return basarili, len(self.pariteler)

    async def baglan_ve_dinle(self):
        """
        Sadece canlı websocket dinlemesini yönetir (geçmiş veri doldurma artık
        burada değil - onu engine.py başlangıçta ayrıca ve tek seferlik çağırıyor).

        [DÜZELTME] Uzun süre (4-5 saat) açık kalan botlarda ara sıra
        "keepalive ping timeout" ile kopma yaşanıyordu - bu Binance/ağ
        tarafında normal, kaçınılmaz bir durum. Sorun bunun kendisi değil,
        eski davranıştı: kopukluk sırasında kapanan mumlar hiç telafi
        edilmiyordu, yani göstergeler (RSI/ATR/MACD) o kopukluk süresi kadar
        eksik veriyle hesaplanmaya devam ediyordu. Artık her yeniden
        bağlanmada geçmiş mumlar REST'ten tazeleniyor. Ayrıca art arda kopma
        olursa sabit 5sn yerine kademeli artan bekleme (5-10-20-40-60sn)
        kullanılıyor; bu da borsaya art arda bağlanma denemesiyle yük
        bindirip IP'nin geçici olarak sınırlanmasını önlüyor.
        """
        import websockets

        self.is_running = True
        backoff_saniye = 5
        ilk_baglanti = True

        while self.is_running:
            try:
                async with websockets.connect(self.socket_url, ping_interval=20, ping_timeout=20) as ws:
                    self.is_connected = True
                    backoff_saniye = 5  # başarılı bağlantıda bekleme süresi sıfırlanır

                    if not ilk_baglanti:
                        # Kopukluk sırasında kaçırılan mumları telafi et
                        await self.gecmis_mumları_doldur()
                    ilk_baglanti = False

                    while self.is_running:
                        msg = await ws.recv()
                        combined_data = json.loads(msg)

                        data = combined_data.get("data", {})
                        stream_name = combined_data.get("stream", "")
                        parite = stream_name.split("@")[0]

                        kline = data.get("k", {})
                        if kline and parite in self.pariteler:
                            self.latest_prices[parite] = float(kline.get("c", 0.0))

                            if kline.get("x", False):
                                t_time = int(kline.get("t"))
                                open_p = float(kline.get("o"))
                                high_p = float(kline.get("h"))
                                low_p = float(kline.get("l"))
                                close_p = float(kline.get("c"))
                                vol = float(kline.get("v"))

                                self.canli_mumlar[parite].append([t_time, open_p, high_p, low_p, close_p, vol])
                                if len(self.canli_mumlar[parite]) > MUM_TAMPON_BOYUTU:
                                    self.canli_mumlar[parite].pop(0)
            except Exception as e:
                self.is_connected = False
                self.reconnect_sayisi += 1
                print(f"UYARI: websocket bağlantısı koptu ({e}). {backoff_saniye}sn sonra yeniden denenecek "
                      f"(bu oturumda {self.reconnect_sayisi}. kopma).")
                await asyncio.sleep(backoff_saniye)
                backoff_saniye = min(backoff_saniye * 2, 60)

    def durdur(self):
        self.is_running = False