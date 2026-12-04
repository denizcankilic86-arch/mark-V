# network/orderbook_client.py
"""
[YENİ] Emir defteri (order book) onayı.

Karar zincirinin EN SON adımı budur - yalnızca sinyal, yapı/konfluens/hacim
onaylarının hepsinden geçtikten sonra buraya gelinir. Bu yüzden çağrı sıklığı
doğası gereği düşüktür (her saniye değil, sadece gerçek bir aday sinyal
olduğunda) ve sunucuya/borsaya ekstra yük bindirmez.

Basit bir bid/ask dengesizliği modeli kullanılıyor: üst N seviyedeki toplam
alım (bid) hacmi, satım (ask) hacminden belirgin şekilde fazlaysa bu LONG'u,
tam tersiyse SHORT'u destekler.
"""
import aiohttp

DEPTH_URL = "https://api.binance.com/api/v3/depth"


async def emir_defteri_onayi_var_mi(parite, sinyal, derinlik=20, denge_esigi=1.2):
    """
    Döner: (onay: bool, sebep: str)
    Ağ hatası ya da veri yetersizliğinde onayı ENGELLEMEZ (nötr geçer) -
    borsa API'si geçici yanıt vermezse bütün strateji durmasın diye.
    """
    try:
        async with aiohttp.ClientSession() as session:
            params = {"symbol": parite.upper(), "limit": derinlik}
            async with session.get(DEPTH_URL, params=params, timeout=5) as resp:
                if resp.status != 200:
                    return True, "emir defteri alınamadı, nötr geçildi"
                data = await resp.json()

        bids = data.get("bids", [])
        asks = data.get("asks", [])
        if not bids or not asks:
            return True, "emir defteri boş, nötr geçildi"

        toplam_bid = sum(float(seviye[1]) for seviye in bids)
        toplam_ask = sum(float(seviye[1]) for seviye in asks)
        if toplam_ask <= 0 or toplam_bid <= 0:
            return True, "emir defteri verisi eksik, nötr geçildi"

        oran = toplam_bid / toplam_ask

        if sinyal == "LONG":
            if oran >= denge_esigi:
                return True, f"alım baskısı yeterli (bid/ask={oran:.2f})"
            return False, f"alım baskısı yetersiz (bid/ask={oran:.2f}, gereken>={denge_esigi})"
        else:  # SHORT
            ters_oran = toplam_ask / toplam_bid
            if ters_oran >= denge_esigi:
                return True, f"satım baskısı yeterli (ask/bid={ters_oran:.2f})"
            return False, f"satım baskısı yetersiz (ask/bid={ters_oran:.2f}, gereken>={denge_esigi})"

    except Exception as e:
        return True, f"emir defteri kontrolünde hata ({e}), nötr geçildi"