# characters/karar_motoru.py
"""
Ajan C (Karar Motoru):

Yatırımcının (Ajan A) ürettiği aday sinyali, deneyimli bir işlemcinin
izleyeceği ek onay katmanlarından sırayla geçirir:
  1) YAPI    - fiyat destek/direnç ya da ana ortalamaya yakın mı?
  2) KONFLUENS - RSI + MACD + BOLLINGER sabit üçlüsünden çoğunluk aynı yönde mi?
  3) HACIM   - güncel mum, ortalamanın üzerinde bir katılımla mı oluştu?
  4) EMIR DEFTERI - (en son, en pahalı kontrol) bid/ask baskısı sinyali destekliyor mu?

Herhangi bir katman "hayır" derse zincir orada durur - "tek gösterge yeter"
yerine "hepsi aynı fikirde mi" mantığı. ONAY_KATMANLARI_AKTIF=False yapılırsa
bu motor hiç devrede olmaz (eski, tek-indikatör davranışına dönülür).
"""
from config.settings import (
    DESTEK_DIRENC_LOOKBACK, DESTEK_DIRENC_YAKINLIK_YUZDE, ORTALAMA_YAKINLIK_PERIYODU,
    KONFLUENS_INDIKATORLERI, KONFLUENS_MIN_ONAY_SAYISI,
    HACIM_ONAY_KATSAYISI, HACIM_ORTALAMA_PERIYODU,
    EMIR_DEFTERI_DERINLIK, EMIR_DEFTERI_DENGESIZLIK_ESIGI
)
from network.orderbook_client import emir_defteri_onayi_var_mi


class KararMotoru:
    def __init__(self, indicators, emir_defteri_atla=False):
        """
        emir_defteri_atla: [YENİ] Sadece offline backtest için. Geçmişe dönük
        gerçek emir defteri (order book) derinliği verisi elde etmek pratik
        değil - bu yüzden backtest script'i bu katmanı atlayıp nötr geçirmek
        için True gönderir. Canlı botta bu HER ZAMAN False'tur, davranış
        değişmez.
        """
        self.indicators = indicators
        self.emir_defteri_atla = emir_defteri_atla

    def yapi_onayi_var_mi(self, sinyal, mumlar):
        """Fiyat, anlamlı bir seviyeye (destek/direnç ya da ana ortalama) yakın mı?"""
        if len(mumlar) < DESTEK_DIRENC_LOOKBACK:
            return True, "yeterli veri yok, yapı kontrolü nötr geçildi"

        fiyat = float(mumlar[-1][4])
        destek, direnc = self.indicators.destek_direnc_bul(mumlar, DESTEK_DIRENC_LOOKBACK)
        ortalama = self.indicators.ema_hesapla(mumlar, ORTALAMA_YAKINLIK_PERIYODU)
        if destek is None:
            return True, "destek/direnç hesaplanamadı, nötr geçildi"

        esik = fiyat * DESTEK_DIRENC_YAKINLIK_YUZDE
        if sinyal == "LONG":
            yakin = abs(fiyat - destek) <= esik or abs(fiyat - ortalama) <= esik
            sebep = "fiyat destek/ortalamaya yakın" if yakin else \
                f"fiyat anlamlı seviyeye yakın değil (destek={destek:.4f}, ort={ortalama:.4f}, fiyat={fiyat:.4f})"
        else:
            yakin = abs(fiyat - direnc) <= esik or abs(fiyat - ortalama) <= esik
            sebep = "fiyat direnç/ortalamaya yakın" if yakin else \
                f"fiyat anlamlı seviyeye yakın değil (direnç={direnc:.4f}, ort={ortalama:.4f}, fiyat={fiyat:.4f})"
        return yakin, sebep

    def konfluens_onayi_var_mi(self, sinyal, mumlar):
        """RSI + MACD + BOLLINGER'dan en az KONFLUENS_MIN_ONAY_SAYISI kadarı aynı yönde mi?"""
        if len(mumlar) < 30:
            return True, "yeterli veri yok, konfluens kontrolü nötr geçildi"

        onaylar, detay = 0, []

        rsi = self.indicators.rsi_hesapla(mumlar)
        rsi_onay = (sinyal == "LONG" and rsi < 50) or (sinyal == "SHORT" and rsi > 50)
        onaylar += int(rsi_onay)
        detay.append(f"RSI={rsi:.1f}({'OK' if rsi_onay else 'X'})")

        _, _, hist = self.indicators.macd_hesapla(mumlar)
        macd_onay = (sinyal == "LONG" and hist > 0) or (sinyal == "SHORT" and hist < 0)
        onaylar += int(macd_onay)
        detay.append(f"MACD({'OK' if macd_onay else 'X'})")

        _, orta_b, _ = self.indicators.bollinger_bantlari_hesapla(mumlar)
        fiyat = float(mumlar[-1][4])
        boll_onay = (sinyal == "LONG" and fiyat <= orta_b) or (sinyal == "SHORT" and fiyat >= orta_b)
        onaylar += int(boll_onay)
        detay.append(f"BOLL({'OK' if boll_onay else 'X'})")

        gecti = onaylar >= KONFLUENS_MIN_ONAY_SAYISI
        sebep = f"{onaylar}/{len(KONFLUENS_INDIKATORLERI)} indikatör onayladı [{', '.join(detay)}]"
        return gecti, sebep

    def hacim_onayi_var_mi(self, mumlar):
        gecti = self.indicators.hacim_onayi_var_mi(mumlar, HACIM_ONAY_KATSAYISI, HACIM_ORTALAMA_PERIYODU)
        return gecti, ("hacim yeterli" if gecti else "hacim ortalamanın altında")

    async def nihai_onay(self, parite, sinyal, mumlar):
        """Tüm katmanları sırayla çalıştırır. İlk başarısız olan katmanda durur."""
        yapi_ok, yapi_sebep = self.yapi_onayi_var_mi(sinyal, mumlar)
        if not yapi_ok:
            return False, "YAPI", yapi_sebep

        konf_ok, konf_sebep = self.konfluens_onayi_var_mi(sinyal, mumlar)
        if not konf_ok:
            return False, "KONFLUENS", konf_sebep

        hacim_ok, hacim_sebep = self.hacim_onayi_var_mi(mumlar)
        if not hacim_ok:
            return False, "HACIM", hacim_sebep

        if self.emir_defteri_atla:
            return True, "TUMU", "yapı + konfluens + hacim onayladı (backtest: emir defteri atlandı)"

        emir_ok, emir_sebep = await emir_defteri_onayi_var_mi(
            parite, sinyal, EMIR_DEFTERI_DERINLIK, EMIR_DEFTERI_DENGESIZLIK_ESIGI
        )
        if not emir_ok:
            return False, "EMIR_DEFTERI", emir_sebep

        return True, "TUMU", "yapı + konfluens + hacim + emir defteri onayladı"