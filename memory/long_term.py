# memory/long_term.py
import pandas as pd
import os
import config.settings as cs


class LongTermMemory:
    """
    Uzun Vadeli Hafıza & Seçici Unutma:
    Geçmiş tüm işlemleri transaction_history.csv dosyasına kaydeder.
    Başarı oranını hesaplarken eski verileri yavaşça UNUTUR, son verilere ağırlık verir.

    [DÜZELTME NOTU] Eski sürümde dinamik_basari_orani_hesapla() ana döngüde
    HER SANİYE çağrılıyor ve her seferinde tüm CSV dosyasını diskten okuyup
    pandas ile parse ediyordu. İşlem geçmişi büyüdükçe bu, hem CPU'yu hem de
    disk I/O'yu gereksiz yere yorar. Artık sonuç cache'leniyor ve sadece yeni
    bir işlem kapandığında yeniden hesaplanıyor.

    [KÖKTEN DÜZELTME] Kazanma oranı (win rate) artık TEK BAŞINA karar verici
    metrik değil - bilgi amaçlı hâlâ hesaplanıyor ama Müfettiş'in mutasyonu
    durdurup durdurmayacağına artık dinamik_expectancy_hesapla() (R-katsayısı
    bazlı) karar veriyor. Bkz. o metodun docstring'i.

    [DÜZELTME] Dosya yolu artık `cs.HAFIZA_LOG_DOSYASI` ile ÇAĞRI ANINDA
    okunuyor - offline backtest script'i bunu kendi dosyasına yönlendirip
    canlı botun gerçek işlem geçmişini ezmeden ayrı çalışabilsin diye.
    """

    def __init__(self):
        self._cache_basari_orani = None
        self._cache_expectancy = None

    def kalici_islem_yaz(self, islem_detaylari):
        """İşlemi CSV dosyasına kalıcı olarak işler ve önbellekleri (win-rate + expectancy) tazeler."""
        try:
            os.makedirs(os.path.dirname(cs.HAFIZA_LOG_DOSYASI), exist_ok=True)
            df = pd.DataFrame([islem_detaylari])

            header_gerekli = not os.path.exists(cs.HAFIZA_LOG_DOSYASI)
            df.to_csv(cs.HAFIZA_LOG_DOSYASI, mode='a', index=False, header=header_gerekli, encoding='utf-8')
            print("[UZUN VADELİ HAFIZA] İşlem detayları kalıcı veri tabanına yazıldı.")
        except Exception as hata:
            print(f"UYARI: CSV dosyasına yazılamadı: {hata}")
        finally:
            # Yeni işlem geldiği için cache'ler geçersiz; bir sonraki okumada yeniden hesaplanacak
            self._cache_basari_orani = self._hesapla()
            self._cache_expectancy = self._expectancy_hesapla()

    def dinamik_basari_orani_hesapla(self):
        """
        Cache'lenmiş kazanma oranını (%) döner - artık SADECE bilgi/rapor
        amaçlı (performans raporunda gösterilebilir). Müfettiş'in mutasyon
        kararı için bkz. dinamik_expectancy_hesapla().
        """
        if self._cache_basari_orani is None:
            self._cache_basari_orani = self._hesapla()
        return self._cache_basari_orani

    def dinamik_expectancy_hesapla(self):
        """
        [KÖKTEN DÜZELTME] Ortalama R-katsayısını (risklenen tutara göre kâr/
        zarar oranı) döner - Müfettiş'in mutasyonu ne zaman durduracağına
        artık BU karar veriyor, saf kazanma oranı değil.

        Neden: kazanma oranı ödülün büyüklüğünü hesaba katmaz. %40 kazanma
        oranıyla ama kazananları kaybedenlerin 3 katı olan bir sistem KÂRLI
        olabilir - saf başarı oranı metriğiyle bu hep "%90'ın altında,
        başarısız" görünüp sistemi asla ulaşamayacağı bir hedef için sonsuza
        dek mutasyona zorlardı. R-katsayısı bunun önüne geçer: ortalama R>0
        gerçek kârlılık demektir, değeri ne kadar kârlı olduğunu gösterir.

        Yeterli veri yoksa (5'ten az işlem, ya da 'r_katsayisi' sütunu henüz
        yoksa - eski kayıtlarda olmayabilir) 0.0 döner: "henüz kanıt yok"
        anlamına gelir, "kötü gidiyor" anlamına DEĞİL - mutasyon bu durumda
        normal şekilde devam eder (0.0 < her pozitif hedeften küçüktür).
        """
        if self._cache_expectancy is None:
            self._cache_expectancy = self._expectancy_hesapla()
        return self._cache_expectancy

    def _expectancy_hesapla(self):
        if not os.path.exists(cs.HAFIZA_LOG_DOSYASI):
            return 0.0
        try:
            df = pd.read_csv(cs.HAFIZA_LOG_DOSYASI)
            if 'r_katsayisi' not in df.columns:
                return 0.0  # eski format kayıtlar - r_katsayisi hiç yazılmamış
            df = df.dropna(subset=['r_katsayisi'])
            if len(df) < 5:
                return 0.0

            son_islemler = df.tail(10)
            eski_islemler = df.iloc[:-10]

            son_ort_r = son_islemler['r_katsayisi'].mean()
            if not eski_islemler.empty:
                eski_ort_r = eski_islemler['r_katsayisi'].mean()
                agirlikli_r = (son_ort_r * 0.70) + (eski_ort_r * 0.30)
            else:
                agirlikli_r = son_ort_r

            return round(float(agirlikli_r), 3)
        except Exception as hata:
            print(f"UYARI: Expectancy (R-katsayısı) hesaplanamadı: {hata}")
            return 0.0

    def _hesapla(self):
        """
        [SEÇİCİ UNUTMA AKTİF]
        Son 10 işlemin başarısına %70, daha eski işlemlerin başarısına %30 ağırlık verir.
        """
        if not os.path.exists(cs.HAFIZA_LOG_DOSYASI):
            return 100.0

        try:
            df = pd.read_csv(cs.HAFIZA_LOG_DOSYASI)
            if df.empty or len(df) < 5:
                return 50.0

            # [DÜZELTME] "BE" (TP1 sonrası basabas/trailing çıkışı) artık tam
            # zarar (0.0) değil, yarım puan (0.5) sayılıyor - çünkü o işlemde
            # zaten TP1 ile kısmi kâr alınmıştı, tam bir SL değildi.
            df['skor'] = df['sonuc'].apply(lambda x: 1.0 if x == "TP" else (0.5 if x == "BE" else 0.0))

            son_islemler = df.tail(10)
            eski_islemler = df.iloc[:-10]

            son_basari = son_islemler['skor'].mean() * 100

            if not eski_islemler.empty:
                eski_basari = eski_islemler['skor'].mean() * 100
                agirlikli_oran = (son_basari * 0.70) + (eski_basari * 0.30)
            else:
                agirlikli_oran = son_basari

            return round(agirlikli_oran, 2)

        except Exception as hata:
            print(f"UYARI: Başarı oranı hesaplanamadı: {hata}")
            return 50.0