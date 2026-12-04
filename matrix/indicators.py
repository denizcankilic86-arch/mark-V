# matrix/indicators.py
import pandas as pd
import numpy as np
from config.settings import DYNAMIC_SETTINGS


class TechnicalIndicators:
    """
    gelişmiş analiz motoru v3+:
    rsi, atr ve adx indikatörlerine ek olarak; çoklu parite matrisinde
    ajan b'nin seçici mutasyon yapabilmesi için bollinger bantları,
    macd ve stochastic rsi silahlarını içerir.
    """

    def __init__(self):
        pass

    def rsi_hesapla(self, mum_verileri, period=14):
        """Milisaniyeler içinde saf rsi değerini hesaplar."""
        return self._rsi_serisi_hesapla(mum_verileri, period).iloc[-1]

    def _rsi_serisi_hesapla(self, mum_verileri, period=14):
        """[YENİ] rsi_hesapla ve yüzdelik-dilim eşik hesabı aynı seriyi
        kullanabilsin diye tekil RSI değerini değil, TÜM RSI serisini üreten
        ortak iç fonksiyon."""
        kapanislar = pd.Series([float(m[4]) for m in mum_verileri])  # v3 mum formatından kapanışı çekiyoruz
        fark = kapanislar.diff()
        kazanc = fark.clip(lower=0)
        kayip = -fark.clip(upper=0)
        ortalama_kazanc = kazanc.ewm(com=period - 1, adjust=False).mean()
        ortalama_kayip = kayip.ewm(com=period - 1, adjust=False).mean()
        rs = ortalama_kazanc / (ortalama_kayip + 1e-10)
        rsi = 100 - (100 / (1 + rs))
        return rsi if not rsi.empty else pd.Series([50.0])

    def rsi_yuzdelik_esikleri_hesapla(self, mum_verileri, alt_persentil=15.0, ust_persentil=85.0, min_mum=150):
        """
        [YENİ] SABİT eşik yerine, coinin KENDİ geçmiş RSI dağılımından
        "bu coin için aşırı satım/aşırı alım nedir" sorusunu cevaplar.
        Örn. BTC'nin RSI'ı elimizdeki geçmişte hiç 25 altına inmiyor ama sık
        sık 42'ye kadar düşüyorsa, alt_persentil=15 ile dönen değer 42
        civarında olur - evrensel 30 değil, BTC'nin kendi karakterine göre.

        Yeterli mum yoksa (min_mum) None, None döner - çağıran taraf bu
        durumda sabit sınıf bazlı varsayılana düşmeli (soğuk başlangıç).
        """
        if len(mum_verileri) < min_mum:
            return None, None

        rsi_serisi = self._rsi_serisi_hesapla(mum_verileri).dropna()
        if len(rsi_serisi) < min_mum // 2:
            return None, None

        alt_esik = float(rsi_serisi.quantile(alt_persentil / 100.0))
        ust_esik = float(rsi_serisi.quantile(ust_persentil / 100.0))

        # Güvenlik payı: iki eşik birbirine çok yakınsa (aşırı durgun bir
        # dağılımda olabilir) aralarında en az 10 puan bırak, yoksa neredeyse
        # her fiyat hareketi "sinyal" sayılır.
        if ust_esik - alt_esik < 10.0:
            orta = (ust_esik + alt_esik) / 2.0
            alt_esik, ust_esik = orta - 5.0, orta + 5.0

        return round(alt_esik, 2), round(ust_esik, 2)

    def atr_hesapla(self, mum_verileri, period=14):
        """Piyasa oynaklığını (volatilitesini) ölçerek dinamik stop mesafesi üretir."""
        df = pd.DataFrame(mum_verileri, columns=['zaman', 'acilis', 'yuksek', 'dusuk', 'kapanis', 'hacim']).astype(
            float)
        df['h-l'] = df['yuksek'] - df['dusuk']
        df['h-pc'] = (df['yuksek'] - df['kapanis'].shift(1)).abs()
        df['l-pc'] = (df['dusuk'] - df['kapanis'].shift(1)).abs()
        df['tr'] = df[['h-l', 'h-pc', 'l-pc']].max(axis=1)
        df['atr'] = df['tr'].rolling(window=period).mean()
        return df['atr'].iloc[-1] if not pd.isna(df['atr'].iloc[-1]) else 5.0

    def adx_hesapla(self, mum_verileri, period=14):
        """Trendin gücünü ölçer. adx > 25 ise güçlü trend, adx < 20 ise yatay testere."""
        df = pd.DataFrame(mum_verileri, columns=['zaman', 'acilis', 'yuksek', 'dusuk', 'kapanis', 'hacim']).astype(
            float)
        df['h-l'] = df['yuksek'] - df['dusuk']
        df['h-pc'] = (df['yuksek'] - df['kapanis'].shift(1)).abs()
        df['l-pc'] = (df['dusuk'] - df['kapanis'].shift(1)).abs()
        df['tr'] = df[['h-l', 'h-pc', 'l-pc']].max(axis=1)
        df['up_move'] = df['yuksek'] - df['yuksek'].shift(1)
        df['dn_move'] = df['dusuk'].shift(1) - df['dusuk']
        df['+dm'] = np.where((df['up_move'] > df['dn_move']) & (df['up_move'] > 0), df['up_move'], 0)
        df['-dm'] = np.where((df['dn_move'] > df['up_move']) & (df['dn_move'] > 0), df['dn_move'], 0)
        tr_smooth = df['tr'].ewm(alpha=1 / period, adjust=False).mean()
        dm_pos_smooth = df['+dm'].ewm(alpha=1 / period, adjust=False).mean()
        dm_neg_smooth = df['-dm'].ewm(alpha=1 / period, adjust=False).mean()
        df['+di'] = 100 * (dm_pos_smooth / tr_smooth)
        df['-di'] = 100 * (dm_neg_smooth / tr_smooth)
        df['dx'] = 100 * (df['+di'] - df['-di']).abs() / (df['+di'] + df['-di'] + 1e-10)
        df['adx'] = df['dx'].ewm(alpha=1 / period, adjust=False).mean()
        return df['adx'].iloc[-1] if not pd.isna(df['adx'].iloc[-1]) else 20.0

    def bollinger_bantlari_hesapla(self, mum_verileri, period=20, standart_sapma=2):
        """[YENİ] Bollinger bantları. Fiyatın aşırı sıkıştığı patlama noktalarını yakalar."""
        kapanislar = pd.Series([float(m[4]) for m in mum_verileri])
        orta_bant = kapanislar.rolling(window=period).mean()
        sapma = kapanislar.rolling(window=period).std()
        ust_bant = orta_bant + (sapma * standart_sapma)
        alt_bant = orta_bant - (sapma * standart_sapma)
        return ust_bant.iloc[-1], orta_bant.iloc[-1], alt_bant.iloc[-1]

    def macd_hesapla(self, mum_verileri, fast=12, slow=26, signal=9):
        """[YENİ] Macd ve sinyal çizgisi. Trend yönünü ve momentumunu erken yakalar."""
        kapanislar = pd.Series([float(m[4]) for m in mum_verileri])
        ema_fast = kapanislar.ewm(span=fast, adjust=False).mean()
        ema_slow = kapanislar.ewm(span=slow, adjust=False).mean()
        macd_line = ema_fast - ema_slow
        signal_line = macd_line.ewm(span=signal, adjust=False).mean()
        histogram = macd_line - signal_line
        return macd_line.iloc[-1], signal_line.iloc[-1], histogram.iloc[-1]

    def stoch_rsi_hesapla(self, mum_verileri, rsi_period=14, stoch_period=14, k_period=3, d_period=3):
        """[YENİ] Hızlı coinde dipten ve tepeden dönüşleri keskin yakalar."""
        kapanislar = pd.Series([float(m[4]) for m in mum_verileri])
        # Önce rsi serisini tamamen çıkarıyoruz
        fark = kapanislar.diff()
        kazanc = fark.clip(lower=0)
        kayip = -fark.clip(upper=0)
        ortalama_kazanc = kazanc.ewm(com=rsi_period - 1, adjust=False).mean()
        ortalama_kayip = kayip.ewm(com=rsi_period - 1, adjust=False).mean()
        rs = ortalama_kazanc / (ortalama_kayip + 1e-10)
        rsi = 100 - (100 / (1 + rs))

        # Rsi üzerinden stochastic hesaplama
        rsi_min = rsi.rolling(window=stoch_period).min()
        rsi_max = rsi.rolling(window=stoch_period).max()
        stoch_rsi = 100 * (rsi - rsi_min) / (rsi_max - rsi_min + 1e-10)

        fast_k = stoch_rsi.rolling(window=k_period).mean()
        fast_d = fast_k.rolling(window=d_period).mean()
        return fast_k.iloc[-1], fast_d.iloc[-1]

    def ema_hesapla(self, mum_verileri, period=20):
        """[YENİ] Genel amaçlı EMA hesaplayıcı - hem üst trend filtresi hem de
        destek/direnç ve ortalama yakınlığı kontrollerinde ortak kullanılır."""
        kapanislar = pd.Series([float(m[4]) for m in mum_verileri])
        return kapanislar.ewm(span=period, adjust=False).mean().iloc[-1]

    def destek_direnc_bul(self, mum_verileri, lookback=50):
        """
        [YENİ] Basit destek/direnç tespiti: son `lookback` mumun en düşük
        dip noktası destek, en yüksek tepe noktası direnç kabul edilir.
        Karmaşık bir pivot algoritması değil ama "grafik burada daha önce
        durmuş/dönmüş" bilgisini ucuza verir.
        """
        pencere = mum_verileri[-lookback:] if len(mum_verileri) >= lookback else mum_verileri
        if not pencere:
            return None, None
        destek = min(float(m[3]) for m in pencere)   # düşük (low)
        direnc = max(float(m[2]) for m in pencere)   # yüksek (high)
        return destek, direnc

    def hacim_onayi_var_mi(self, mum_verileri, katsayi=1.3, ortalama_periyodu=20):
        """
        [YENİ] Güncel mumun hacmi, önceki `ortalama_periyodu` mumun ortalama
        hacminin en az `katsayi` katı mı? Değilse, sinyal düşük katılımla
        (gerçek bir hareket olmadan) üretilmiş olabilir.
        """
        if len(mum_verileri) < ortalama_periyodu + 1:
            return True  # yeterli geçmiş yok, bu kontrolü nötr geç

        hacimler = pd.Series([float(m[5]) for m in mum_verileri])
        ortalama_hacim = hacimler.iloc[-(ortalama_periyodu + 1):-1].mean()
        guncel_hacim = hacimler.iloc[-1]
        if ortalama_hacim <= 0:
            return True
        return guncel_hacim >= ortalama_hacim * katsayi

    def ust_zaman_dilimi_trend_yonu(self, mum_verileri, kisa_period=20, uzun_period=60):
        """
        [YENİ] Çoklu zaman dilimi onayı.

        Ayrı bir 15m/1h REST çağrısı yapıp ekstra borsa/sunucu yükü getirmek
        yerine, zaten elimizdeki 1 dakikalık mum havuzundan iki EMA'nın
        (kısa vs uzun periyot) birbirine göre konumuyla kabaca bir "üst zaman
        dilimi eğilimi" çıkarıyoruz. Bu gerçek bir 1 saatlik mum kadar hassas
        değildir ama ek ağ isteği gerektirmeden benzer bir filtre görevi görür.

        Döndürür: "YUKARI", "ASAGI" veya "YATAY"
        """
        if len(mum_verileri) < uzun_period:
            return "YATAY"  # yeterli veri yok, filtre devre dışı kalsın (nötr)

        ema_kisa = self.ema_hesapla(mum_verileri, kisa_period)
        ema_uzun = self.ema_hesapla(mum_verileri, uzun_period)

        fark_yuzdesi = (ema_kisa - ema_uzun) / ema_uzun if ema_uzun else 0.0

        if fark_yuzdesi > 0.0005:
            return "YUKARI"
        elif fark_yuzdesi < -0.0005:
            return "ASAGI"
        return "YATAY"