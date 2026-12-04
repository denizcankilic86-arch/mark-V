# execution/risk_manager.py
"""
Risk / komisyon / maruziyet hesaplamaları.

[YENİ] Bu mantık daha önce order_manager.py içindeydi; dosya 200 satır
sınırını aştığı için buraya, tek sorumluluğu "risk hesaplamak" olan ayrı
bir modüle taşındı. STATELESS: hiçbir şeyi kendi içinde saklamaz, sadece
girdi alıp hesaplar - bu da test etmeyi ve hata aramayı kolaylaştırır.
"""
from config.settings import (
    ISLEM_BUTCESI, MIN_ISLEM_BUTCESI, MAX_ISLEM_BUTCESI_ORANI,
    TAKER_KOMISYON_ORANI, TAHMINI_SLIPPAGE_YUZDE,
    MIN_KOMISYON_KARSILAMA_KATSAYISI, MAX_NET_MARUZIYET_ORANI, POPULER_PARITELER,
    KALDIRAC, MIN_KALDIRAC, MAX_KALDIRAC, KALDIRAC_REFERANS_ATR_YUZDESI,
)


def dinamik_kaldirac_hesapla(fiyat, guncel_atr):
    """
    [YENİ] Kaldıraç artık her işlemde sabit 5x değil - o anki mumun ATR'ına
    (fiyata oranlı oynaklığına) göre değişiyor. Mantık: aynı kaldıraçla,
    oynak bir coinde/anda fiyat likidasyon mesafesine çok daha hızlı ulaşır;
    sakin bir coinde/anda ise aynı kaldıraç gereksiz derecede temkinli kalır.
    KALDIRAC_REFERANS_ATR_YUZDESI'nda (o anki ATR'ın fiyata oranı) kaldıraç
    tam KALDIRAC (mevcut sabit, 5x) olacak şekilde ayarlanmış; bunun
    ÜSTÜNDE (daha oynak) kaldıraç düşer, ALTINDA (daha sakin) yükselir -
    MIN_KALDIRAC/MAX_KALDIRAC ile sınırlanarak. Böylece her işlemin taşıdığı
    GERÇEK risk (likidasyona olan yüzdesel mesafe) kabaca sabit kalmaya
    çalışılıyor, coin/an oynaklığından bağımsız olarak.
    """
    if fiyat <= 0 or guncel_atr <= 0:
        return KALDIRAC
    atr_yuzde = guncel_atr / fiyat
    carpan = KALDIRAC_REFERANS_ATR_YUZDESI / max(atr_yuzde, 0.0001)
    kaldirac = KALDIRAC * carpan
    return round(max(MIN_KALDIRAC, min(kaldirac, MAX_KALDIRAC)))


def dinamik_butce_hesapla(bakiye):
    """Pozisyon marjini artık sabit değil, bakiyenin bir yüzdesi (MIN/MAX sınırlı)."""
    butce = bakiye * MAX_ISLEM_BUTCESI_ORANI
    return round(max(MIN_ISLEM_BUTCESI, min(butce, ISLEM_BUTCESI)), 2)


def slippage_uygula(yon, fiyat, taraf):
    """Gerçek dolum fiyatının sinyal fiyatından her zaman ALEYHE saptığını varsayar."""
    if (yon == "LONG" and taraf == "GIRIS") or (yon == "SHORT" and taraf == "CIKIS"):
        return fiyat * (1.0 + TAHMINI_SLIPPAGE_YUZDE)
    return fiyat * (1.0 - TAHMINI_SLIPPAGE_YUZDE)


def komisyon_hesapla(notional):
    """Notional üzerinden taker komisyon tutarını döner (mutasyon yapmaz)."""
    return notional * TAKER_KOMISYON_ORANI


def komisyon_karsilaniyor_mu(exit_manager, fiyat, guncel_atr):
    """
    Hedeflenen TP1 mesafesi, round-trip komisyon+slippage maliyetinin en az
    MIN_KOMISYON_KARSILAMA_KATSAYISI katı değilse False - işlem açılmamalı.
    """
    if fiyat <= 0:
        return False
    mesafe = exit_manager.hesapla_stop_mesafesi(fiyat, guncel_atr)
    tp1_yuzde = (mesafe * 1.2) / fiyat

    round_trip_maliyet_yuzde = 2 * (TAKER_KOMISYON_ORANI + TAHMINI_SLIPPAGE_YUZDE)
    gereken_min_yuzde = round_trip_maliyet_yuzde * MIN_KOMISYON_KARSILAMA_KATSAYISI

    return tp1_yuzde >= gereken_min_yuzde


def net_maruziyet_hesapla(aktif_pozisyonlar, poz_notional, poz_kalan_notional, haric_parite=None):
    """Açık pozisyonların yöne göre işaretli toplam notional'i (LONG +, SHORT -)."""
    toplam = 0.0
    for p in POPULER_PARITELER:
        if p == haric_parite or not aktif_pozisyonlar.get(p):
            continue
        kalan = poz_kalan_notional[p] if poz_kalan_notional[p] > 0 else poz_notional[p]
        toplam += kalan if aktif_pozisyonlar[p] == "LONG" else -kalan
    return toplam


def maruziyet_limiti_asiliyor_mu(bakiye, aktif_pozisyonlar, poz_notional, poz_kalan_notional,
                                  parite, sinyal, yeni_notional):
    """Yeni işlem, toplam yönlü maruziyeti bakiyenin izin verdiği sınırın üstüne taşır mı?"""
    mevcut_net = net_maruziyet_hesapla(aktif_pozisyonlar, poz_notional, poz_kalan_notional, haric_parite=parite)
    eklenen = yeni_notional if sinyal == "LONG" else -yeni_notional
    olasi_net = mevcut_net + eklenen
    limit = bakiye * MAX_NET_MARUZIYET_ORANI
    return abs(olasi_net) > limit