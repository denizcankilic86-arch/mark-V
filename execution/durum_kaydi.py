# execution/durum_kaydi.py
"""
[YENİ] Kalıcı durum anlık görüntüsü.

Terminal çıktısı ne kadar kayarsa kaysın, "şu an hangi coinlerde açık
pozisyon var, hangi seviyelerde" sorusunun cevabı her zaman bu dosyada
güncel tutulur: logs/bot_durumu.json. Pozisyon açıldığında, kademeli TP1
alındığında ve pozisyon kapandığında güncellenir.

[DÜZELTME] Eskiden bu dosya SADECE bilgi amaçlıydı, bot yeniden
başladığında hiç okunmuyordu - yani her restart'ta sanal bakiye 1000$'a,
TP/SL sayaçları sıfıra dönüyordu; 4-5 saatlik oturumlar arası performans
takibi tamamen kayboluyordu. Artık durumu_yukle() ile bot açılışta bu
dosyayı okuyup kaldığı yerden devam edebiliyor (bkz. OrderManager.durumu_geri_yukle).
"""
import json
import os
import time
import config.settings as cs


def durumu_kaydet(order_manager):
    """order_manager'ın güncel halini logs/bot_durumu.json'a yazar."""
    acik_pozisyonlar = {}
    for parite in cs.POPULER_PARITELER:
        if order_manager.aktif_pozisyonlar[parite]:
            exit_manager = order_manager.exit_managers[parite]
            acik_pozisyonlar[parite] = {
                "yon": order_manager.aktif_pozisyonlar[parite],
                "giris_fiyati": round(exit_manager.giris_fiyati, 6),
                "sl": round(exit_manager.sl, 6),
                "tp1": round(exit_manager.tp1, 6),
                "tp2": round(exit_manager.tp2, 6),
                "kademeli_tp_durumu": exit_manager.kademeli_tp_durumu,
                "silah": order_manager.kullanilan_silahlar[parite],
                "notional": round(order_manager.poz_kalan_notional[parite], 2),
                # [YENİ] R-katsayısı hesaplaması için: bu pozisyonun başlangıç
                # riski ve şu ana kadar (kademeli TP1 dahil) gerçekleşmiş pnl'i.
                "ilk_risk": round(order_manager.poz_ilk_risk[parite], 4),
                "realized_pnl_so_far": round(order_manager.poz_realized_pnl[parite], 4),
            }

    veri = {
        "guncelleme_zamani": time.strftime("%Y-%m-%d %H:%M:%S"),
        "sanal_bakiye": round(order_manager.sanal_bakiye, 2),
        "toplam_tp": order_manager.topham_tp_sayisi,
        "toplam_sl": order_manager.toplam_sl_sayisi,
        "toplam_be": order_manager.toplam_be_sayisi,
        "toplam_odenen_komisyon": round(order_manager.toplam_odenen_komisyon, 4),
        "acik_pozisyonlar": acik_pozisyonlar,
    }

    try:
        os.makedirs(os.path.dirname(cs.BOT_DURUM_DOSYASI), exist_ok=True)
        with open(cs.BOT_DURUM_DOSYASI, "w", encoding="utf-8") as f:
            json.dump(veri, f, indent=2, ensure_ascii=False)
    except Exception:
        pass  # durum dosyası sadece bilgi amaçlı, yazılamazsa bot durmasın


def durumu_yukle():
    """
    [YENİ] logs/bot_durumu.json'daki son kaydedilmiş duruma bakar.
    Dosya yoksa (ilk çalıştırma) veya bozuksa None döner - çağıran taraf bu
    durumda sıfırdan (1000$ sanal bakiye ile) başlar; bu bir hata değildir.

    [DÜZELTME] Dosya yolu artık `cs.BOT_DURUM_DOSYASI` şeklinde ÇAĞRI ANINDA
    okunuyor (eskiden `from config.settings import BOT_DURUM_DOSYASI` ile
    import anında sabitleniyordu). Bu, offline backtest script'inin
    `cs.BOT_DURUM_DOSYASI` değerini kendi başlamadan önce ayrı bir dosyaya
    yönlendirip CANLI botun durum dosyasını YANLIŞLIKLA EZMESİNİ önlemesini
    sağlıyor - import-time binding ile bu mümkün olmazdı.
    """
    if not os.path.exists(cs.BOT_DURUM_DOSYASI):
        return None
    try:
        with open(cs.BOT_DURUM_DOSYASI, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None