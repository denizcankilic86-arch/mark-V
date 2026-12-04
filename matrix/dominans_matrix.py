# matrix/dominans_matrix.py
import time
import aiohttp
from config.settings import DOMINANS_YENILEME_SANIYE


class MarketDominanceMatrix:
    """
    Korelasyon ve Dominans Matrisi:
    İşleme girmeden önce Bitcoin Dominansı, Ethereum/Bitcoin dengesi ve
    piyasa tipini analiz ederek botun fırtınalı havalarda işlem açmasını engeller.

    [DÜZELTME NOTU] Eski sürümde btc_dominance = 55.0 sabitti, hiç güncellenmiyordu
    (piyasa rejimi hep "DENGELİ_TREND" çıkıyordu). Ayrıca bu fonksiyon ana döngüde
    her saniye çağrılıyordu; dış API'ye her saniye istek atmak hem sunucuya
    hem de dış servise gereksiz yük bindirir. Şimdi:
      1) Gerçek veri CoinGecko (dominans) ve Binance (ETHBTC) üzerinden çekiliyor.
      2) Sonuç DOMINANS_YENILEME_SANIYE (varsayılan 60sn) boyunca cache'leniyor,
         her çağrıda yeniden dış istek atılmıyor.
    """

    def __init__(self):
        self.btc_dominance = 55.0  # ilk değer güncellenene kadar nötr varsayım
        self.eth_btc_ratio = 0.04
        self.market_regime = "YATAY"
        self._son_guncelleme = 0.0
        self._dominance_url = "https://api.coingecko.com/api/v3/global"
        self._eth_btc_url = "https://api.binance.com/api/v3/ticker/price"

    async def _gercek_veriyi_cek(self):
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(self._dominance_url, timeout=8) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        self.btc_dominance = float(
                            data["data"]["market_cap_percentage"]["btc"]
                        )

                async with session.get(self._eth_btc_url, params={"symbol": "ETHBTC"}, timeout=8) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        self.eth_btc_ratio = float(data["price"])
        except Exception as e:
            # Dış servis çökerse son bilinen değerle devam et, botu durdurma
            print(f"UYARI: dominans verisi güncellenemedi, son bilinen değerle devam ediliyor ({e}).")

    async def piyasa_röntgenini_cek(self):
        """
        Asenkron olarak piyasa dinamiklerini tarar ve piyasa tipini belirler.
        Dış veri sadece DOMINANS_YENILEME_SANIYE'de bir gerçekten çekilir.
        """
        simdi = time.time()
        if simdi - self._son_guncelleme >= DOMINANS_YENILEME_SANIYE:
            await self._gercek_veriyi_cek()
            self._son_guncelleme = simdi

        if self.btc_dominance > 58.0:
            self.market_regime = "AYI_ALTLAR_EZİLİYOR"
        elif self.btc_dominance < 50.0:
            self.market_regime = "ALCOIN_BOĞASI"
        else:
            self.market_regime = "DENGELİ_TREND"

        # [DÜZELTME] Eskiden burada DYNAMIC_SETTINGS["PİYASA_TİPİ"]'ye yazılıyordu -
        # bu düz (parite-özel olmayan) anahtar hiçbir yerde okunmuyordu, ölü bir
        # yazımdı. self.market_regime zaten bu bilgiyi tutuyor ve gerçek tüketiciler
        # (inspector.py, karar_motoru.py) piyasa_röntgenini_cek()'in DÖNÜŞ değerini
        # kullanıyor - ayrıca global bir sözlüğe yazmaya hiç gerek yoktu.
        return self.market_regime

    def isleme_izin_var_mi(self, yon):
        """Bireysel grafikte sinyal olsa bile makro piyasaya bakıp onay verir."""
        if self.market_regime == "AYI_ALTLAR_EZİLİYOR" and yon == "LONG":
            return False
        return True