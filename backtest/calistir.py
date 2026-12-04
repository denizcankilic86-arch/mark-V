# backtest/calistir.py
"""
OFFLINE BACKTEST - canlı botu haftalarca beklemeden, dakikalar/saatler içinde
geçmiş veri üzerinde test etmek için.

TASARIM İLKESİ (en önemli kısım): Bu script strateji mantığını YENİDEN
YAZMIYOR. investor.py, karar_motoru.py, exit_manager.py, order_manager.py,
inspector.py, risk_manager.py - canlı botun kullandığı TAM OLARAK AYNI
sınıflar buraya import edilip tarihi mumlarla besleniyor. Tek fark veri
kaynağı: canlı botta websocket'ten gelen anlık mum, burada diskten okunan
geçmiş mum. Böylece backtest sonucu ile canlı davranış arasında SIFIR mantık
sapması olur - "backtest'te iyiydi ama canlıda farklı davranıyor" riski yok,
çünkü ikisi de aynı kodu çalıştırıyor.

KULLANIM:
    python backtest/calistir.py
Üstteki AYARLAR bölümünden GUN_SAYISI'nı değiştirebilirsin. İlk çalıştırmada
veri indirilip backtest/veri_cache/ altına önbelleklenir; sonraki
çalıştırmalarda (aynı/daha kısa aralık için) tekrar indirmez.

BİLİNEN SINIRLAMALAR (raporun sonunda da hatırlatılıyor):
  - Emir defteri (order book) katmanı atlanır - geçmişe dönük derinlik verisi yok.
  - BTC dominans / piyasa rejimi filtresi devre dışıdır (nötr) - geçmiş dominans
    verisi ücretsiz/pratik olarak elde edilemiyor.
  - Pariteler arası maruziyet/korelasyon kontrolü YAPILIR (gerçek risk_manager
    kullanılıyor) çünkü tüm pariteler TEK bir ortak zaman ekseninde, TEK bir
    paylaşılan sanal bakiye ile, canlıdaki gibi eş zamanlı işleniyor.
  - SL/TP kontrolü mumun düşük/yüksek uçlarıyla yapılır (sadece kapanışla
    değil) ama aynı mum içinde SL ve TP ikisi de teorik olarak değebilirse,
    pozisyon yönüne göre KÖTÜ senaryo (SL) önce kontrol edilir - gerçekte
    hangisinin önce geldiği mum-içi veri olmadan bilinemez, bu yüzden
    ihtiyatlı (muhafazakar) taraf seçildi.
"""
import os
import sys
import time
import asyncio
import pandas as pd

PROJE_KOKU = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJE_KOKU not in sys.path:
    sys.path.insert(0, PROJE_KOKU)

# =====================================================================
# AYARLAR - backtest kapsamını buradan yönet
# =====================================================================
GUN_SAYISI = 90              # kaç günlük geçmiş veri kullanılacak
PARITELER = None             # None = config.settings.POPULER_PARITELER (tüm 10 parite)
MAX_ES_ZAMANLI_INDIRME = 4   # borsaya nazik olmak için eş zamanlı indirme sayısı sınırı
# =====================================================================

import config.settings as cs

# [KRİTİK - GÜVENLİK] Bu üç dosya yolunu CANLI botunkinden TAMAMEN ayrı bir
# klasöre yönlendiriyoruz. Aksi halde backtest, canlı botun gerçek bakiyesini
# (bot_durumu.json), işlem geçmişini (transaction_history.csv) ya da müfettiş
# notlarını YANLIŞLIKLA EZERDİ. Bu satırlar diğer modüller import edildikten
# hemen sonra, hiçbir nesne oluşturulmadan ÖNCE çalışıyor.
SONUC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sonuclar")
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "veri_cache")
os.makedirs(SONUC_DIR, exist_ok=True)
cs.HAFIZA_LOG_DOSYASI = os.path.join(SONUC_DIR, "islem_gecmisi_backtest.csv")
cs.MUFETTIS_NOT_DOSYASI = os.path.join(SONUC_DIR, "mufettis_notlari_backtest.json")
cs.BOT_DURUM_DOSYASI = os.path.join(SONUC_DIR, "durum_backtest.json")

from backtest import veri_indirici
from matrix.indicators import TechnicalIndicators
from characters.investor import InvestorAgent
from characters.inspector import InspectorAgent
from characters.karar_motoru import KararMotoru
from memory.short_term import ShortTermMemory
from memory.long_term import LongTermMemory
from execution.entry_manager import EntryManager
from execution.order_manager import OrderManager
from core.interface_manager import InterfaceManager


class SahteDominansMatrisi:
    """
    [BİLİNEN SINIRLAMA] Canlı botun matrix/dominans_matrix.py'si BTC
    dominansını CoinGecko'dan O ANKİ (canlı) veriyle çekiyor. Geçmişe dönük
    BTC dominans verisi ücretsiz/pratik olarak elde edilemediği için backtest
    bunu TARAFSIZ bir sahte nesneyle değiştiriyor: her zaman "DENGELİ_TREND"
    döner, her yöne (LONG/SHORT) izin verir. Yani "ayı piyasasında LONG'u
    engelle" filtresi bu backtest'te test EDİLMİYOR.
    """

    def __init__(self):
        self.market_regime = "DENGELİ_TREND"

    def isleme_izin_var_mi(self, yon):
        return True


def _mumu_sozluge_cevir(df):
    """DataFrame'i {zaman_ms: [zaman,o,h,l,c,v]} sözlüğüne çevirir - O(1) zaman-bazlı erişim için."""
    return {
        int(row.zaman): [int(row.zaman), row.acilis, row.yuksek, row.dusuk, row.kapanis, row.hacim]
        for row in df.itertuples(index=False)
    }


async def calistir():
    pariteler = PARITELER or cs.POPULER_PARITELER
    print("=" * 70)
    print(f"OFFLINE BACKTEST BAŞLIYOR - {GUN_SAYISI} günlük veri, {len(pariteler)} parite")
    print("=" * 70)

    # [GÜVENLİK] Önceki bir backtest çalışmasından kalma sonuç dosyalarını
    # temizle - aksi halde iki farklı çalışmanın işlemleri aynı CSV'de
    # karışır ve istatistikler anlamsızlaşır.
    for yol in (cs.HAFIZA_LOG_DOSYASI, cs.MUFETTIS_NOT_DOSYASI, cs.BOT_DURUM_DOSYASI):
        if os.path.exists(yol):
            os.remove(yol)

    print("\n[1/3] Geçmiş veri hazırlanıyor (önbellekte yoksa Binance'ten indirilecek)...")
    veri = await veri_indirici.tum_pariteler_icin_hazirla(pariteler, GUN_SAYISI, CACHE_DIR, MAX_ES_ZAMANLI_INDIRME)

    gecerli_pariteler = [p for p in pariteler if not veri[p].empty]
    if not gecerli_pariteler:
        print("HATA: Hiçbir parite için veri inmedi, backtest durduruluyor.")
        return

    mum_sozlukleri = {p: _mumu_sozluge_cevir(veri[p]) for p in gecerli_pariteler}
    tum_zamanlar = sorted(set().union(*[set(d.keys()) for d in mum_sozlukleri.values()]))
    print(f"  Ortak zaman ekseni: {len(tum_zamanlar)} dakika "
          f"({time.strftime('%Y-%m-%d', time.localtime(tum_zamanlar[0] / 1000))} -> "
          f"{time.strftime('%Y-%m-%d', time.localtime(tum_zamanlar[-1] / 1000))})")

    print("\n[2/3] Simülasyon çalışıyor (veri miktarına göre birkaç dakika sürebilir)...")

    indicators = TechnicalIndicators()
    investor = InvestorAgent()
    inspector = InspectorAgent()
    karar_motoru = KararMotoru(indicators, emir_defteri_atla=True)
    short_memory = ShortTermMemory()
    long_memory = LongTermMemory()
    interface = InterfaceManager()
    entry_manager = EntryManager()
    orders = OrderManager(entry_manager, short_memory, long_memory, interface, inspector, karar_motoru)
    dominans = SahteDominansMatrisi()

    mum_tamponlari = {p: [] for p in gecerli_pariteler}
    son_yuzde = -1
    toplam_tick = len(tum_zamanlar)

    for i, zaman_ms in enumerate(tum_zamanlar):
        simdi_saniye = zaman_ms / 1000.0
        piyasa_tipi = dominans.market_regime

        for parite in gecerli_pariteler:
            mum = mum_sozlukleri[parite].get(zaman_ms)
            if mum is None:
                continue  # bu paritede bu dakika veri yok (nadir bir boşluk), atla

            tampon = mum_tamponlari[parite]
            tampon.append(mum)
            if len(tampon) > cs.MUM_TAMPON_BOYUTU:
                tampon.pop(0)

            kapanis_fiyati = mum[4]

            adx_val = indicators.adx_hesapla(tampon) if len(tampon) >= 30 else 20.0
            inspector.silahlari_aktif_degerlendir(parite, piyasa_tipi)
            guncel_expectancy = long_memory.dinamik_expectancy_hesapla()
            inspector.performansi_yargila_ve_mutasyon_tetikle(parite, guncel_expectancy, piyasa_tipi, adx_val,
                                                                simdi_override=simdi_saniye)
            inspector.rsi_esiklerini_kalibre_et(parite, tampon, indicators, simdi_override=simdi_saniye)

            # [ÖNEMLİ] SL/TP kontrolü sadece kapanışla değil, mumun düşük/
            # yüksek uçlarıyla da yapılıyor - yoksa mum içi bir SL/TP dokunuşu
            # tamamen kaçırılır (canlıda websocket her an güncel fiyatı
            # gördüğü için bu ayrım yok, ama tarihi veride sadece OHLC var).
            # Aynı mumda hem SL hem TP'ye değinilmiş olma ihtimaline karşı
            # KÖTÜ senaryo (SL) önce kontrol edilir - ihtiyatlı/muhafazakar
            # varsayım, gerçek mum-içi sırayı veri olmadan bilemeyiz.
            mevcut_yon = orders.aktif_pozisyonlar[parite]
            if mevcut_yon == "LONG":
                kontrol_sirasi = [mum[3], mum[2]]   # önce düşük (SL riski), sonra yüksek (TP fırsatı)
            elif mevcut_yon == "SHORT":
                kontrol_sirasi = [mum[2], mum[3]]   # önce yüksek (SL riski), sonra düşük (TP fırsatı)
            else:
                kontrol_sirasi = [kapanis_fiyati]

            for f in kontrol_sirasi:
                orders.pozisyonlari_canli_takip_et(parite, f, piyasa_tipi, tampon, investor, simdi_override=simdi_saniye)
                if orders.aktif_pozisyonlar[parite] != mevcut_yon:
                    break  # pozisyon bu adımda kapandı, aynı mumda tekrar besleme

            aktif_silah = cs.DYNAMIC_SETTINGS.get(parite, {}).get("AKTIF_SILAH", "RSI")
            await orders.yeni_sinyal_ara_ve_gir(parite, kapanis_fiyati, tampon, dominans, aktif_silah, investor,
                                                 simdi_override=simdi_saniye)

        yuzde = int((i + 1) / toplam_tick * 100)
        if yuzde != son_yuzde and yuzde % 5 == 0:
            son_yuzde = yuzde
            print(f"  ...%{yuzde} ({i + 1}/{toplam_tick} dakika işlendi, "
                  f"bakiye={orders.sanal_bakiye:.2f}$, tp={orders.topham_tp_sayisi} "
                  f"sl={orders.toplam_sl_sayisi} be={orders.toplam_be_sayisi})")

    print("\n[3/3] Simülasyon bitti, rapor hazırlanıyor...\n")
    _ozet_raporu_yazdir(orders)


def _ozet_raporu_yazdir(orders):
    """
    [YENİ] Rapor artık SADECE konsola değil, aynı zamanda
    backtest/sonuclar/rapor_ozeti.txt dosyasına da yazılıyor. Eskiden rapor
    sadece ekrana basılıyordu - PyCharm konsolunu kapatan/temizleyen biri
    sonucu kalıcı olarak kaybediyordu (koşuyu tekrarlamaktan başka çare
    yoktu). Artık her koşu, üzerine yazarak, kalıcı bir dosyada duruyor.
    """
    satirlar = []

    def yaz(metin=""):
        print(metin)
        satirlar.append(metin)

    yaz("=" * 70)
    yaz("BACKTEST SONUÇ RAPORU")
    yaz("=" * 70)
    yaz(f"Başlangıç bakiyesi : {cs.SANAL_BASLANGIC_BAKIYESI:.2f}$")
    yaz(f"Bitiş bakiyesi     : {orders.sanal_bakiye:.2f}$  "
        f"({(orders.sanal_bakiye / cs.SANAL_BASLANGIC_BAKIYESI - 1) * 100:+.2f}%)")
    yaz(f"Toplam işlem       : {orders.topham_tp_sayisi + orders.toplam_sl_sayisi + orders.toplam_be_sayisi} "
        f"(tp={orders.topham_tp_sayisi}, sl={orders.toplam_sl_sayisi}, be={orders.toplam_be_sayisi})")
    yaz(f"Ödenen komisyon    : {orders.toplam_odenen_komisyon:.2f}$")

    # [YENİ] Canlı raporda zaten var olan "hangi katman kaç sinyali eledi"
    # bilgisi eskiden backtest özetinde HİÇ gösterilmiyordu - bu, "neden bu
    # kadar az işlem açıldı, gerçekten bu kadar mı seçici, yoksa bir şey mi
    # bozuk" sorusunu backtest çıktısından cevaplayamamamıza yol açıyordu.
    # NOT: bu sayaç, canlıdaki gibi periyodik sıfırlanmıyor - koşunun BAŞINDAN
    # SONUNA kadar birikmiş TOPLAM eleme sayılarını gösteriyor.
    if orders.eleme_sayaclari:
        yaz("\nToplam sinyal elemeleri (koşunun tamamı, sıfırlanmadan birikmiş):")
        for katman, sayi in sorted(orders.eleme_sayaclari.items(), key=lambda x: -x[1]):
            yaz(f"  {katman:12s}: {sayi}")
    else:
        yaz("\nHiç aday sinyal üretilmemiş (RSI/MACD/BOLLINGER/STOCH_RSI hiçbiri hiç tetiklenmedi).")
        yaz("  Bu, konfluens/yapı katmanının SEÇİCİLİĞİNDEN değil, sinyal ÜRETİMİNİN")
        yaz("  kendisinin çalışmadığından şüphelenmemiz gerektiği anlamına gelir.")

    # [YENİ] Aynı elemelerin SİLAH KIRILIMI: "STOCH_RSI, kendisiyle ilgisi
    # olmayan sabit RSI+MACD+BOLLINGER konfluens üçlüsü yüzünden orantısız
    # eleniyor mu" gibi soruları burada doğrudan görebiliriz.
    silah_bazli = orders.eleme_sayaclari_silah_bazli_ozet()
    if silah_bazli:
        yaz("\nSilah bazlı eleme kırılımı (hangi silah, hangi katmanda kaç kez elendi):")
        silah_df = pd.DataFrame(silah_bazli).fillna(0).astype(int).T
        silah_df["TOPLAM"] = silah_df.sum(axis=1)
        yaz(silah_df.sort_values("TOPLAM", ascending=False).to_string())

    if not os.path.exists(cs.HAFIZA_LOG_DOSYASI):
        yaz("\nHiç işlem kapanmadı - istatistik üretilemiyor.")
        yaz("=" * 70)
        _raporu_dosyaya_yaz(satirlar)
        return

    df = pd.read_csv(cs.HAFIZA_LOG_DOSYASI)
    if df.empty:
        yaz("\nHiç işlem kapanmadı - istatistik üretilemiyor.")
        yaz("=" * 70)
        _raporu_dosyaya_yaz(satirlar)
        return

    win_rate = (df['sonuc'] == 'TP').mean() * 100
    ort_r = df['r_katsayisi'].mean() if 'r_katsayisi' in df.columns else float('nan')
    kazananlar = df[df['pnl'] > 0]['pnl'].sum()
    kaybedenler = df[df['pnl'] < 0]['pnl'].sum()
    profit_factor = (kazananlar / abs(kaybedenler)) if kaybedenler < 0 else float('inf')

    yaz(f"\nKazanma oranı (TP)     : %{win_rate:.1f}")
    yaz(f"Ortalama R-katsayısı   : {ort_r:+.3f}")
    yaz(f"Profit factor          : {profit_factor:.2f}  (kazanç toplamı / |zarar toplamı|)")

    # [YENİ] Pozisyonların ortalama ne kadar (simüle edilmiş) süre açık
    # kaldığını gösterir - konsoldaki saatler GERÇEK bilgisayar saati olduğu
    # için (bkz. sure_dakika alanının eklendiği yer, order_manager.py) bunu
    # başka hiçbir yerden göremezdik.
    if 'sure_dakika' in df.columns and df['sure_dakika'].notna().any():
        sure_df = df.dropna(subset=['sure_dakika'])
        yaz(f"Ortalama pozisyon süresi: {sure_df['sure_dakika'].mean():.1f} dakika "
            f"(medyan: {sure_df['sure_dakika'].median():.1f}, en kısa: {sure_df['sure_dakika'].min():.1f}, "
            f"en uzun: {sure_df['sure_dakika'].max():.1f})")

    # [YENİ] "TP2 neden hiç vurulmuyor" teşhisi: TP2 ATR bazlı mı yoksa yakın
    # bir destek/direnç tarafından mı sınırlandırılmış, ortalama mesafesi ne kadarmış.
    if 'tp2_mesafe_yuzde' in df.columns:
        yaz(f"Ortalama TP2 mesafesi   : %{df['tp2_mesafe_yuzde'].mean():.2f} "
            f"(medyan: %{df['tp2_mesafe_yuzde'].median():.2f})")
    if 'tp2_sinirlandi' in df.columns:
        sinirli_sayisi = int(df['tp2_sinirlandi'].sum())
        yaz(f"TP2 destek/direnç ile sınırlanmış işlem: {sinirli_sayisi}/{len(df)}")

    yaz("\n--- Parite bazlı kırılım ---")
    parite_grup = df.groupby('parite').agg(islem=('pnl', 'count'), toplam_pnl=('pnl', 'sum'),
                                            ort_r=('r_katsayisi', 'mean'))
    yaz(parite_grup.sort_values('toplam_pnl', ascending=False).round(3).to_string())

    yaz("\n--- Silah bazlı kırılım ---")
    silah_grup = df.groupby('silah').agg(islem=('pnl', 'count'), toplam_pnl=('pnl', 'sum'),
                                          ort_r=('r_katsayisi', 'mean'))
    yaz(silah_grup.sort_values('toplam_pnl', ascending=False).round(3).to_string())

    yaz(f"\nDetaylı işlem listesi: {cs.HAFIZA_LOG_DOSYASI}")
    yaz("=" * 70)
    yaz("\n[HATIRLATMA] Bu backtest'in bilinen sınırlamaları:")
    yaz("  - Emir defteri (order book) katmanı atlandı - geçmiş derinlik verisi yok.")
    yaz("  - BTC dominans / piyasa rejimi filtresi devre dışı (nötr) - geçmiş veri yok.")
    yaz("  - Kaymalar (slippage) ve komisyon simüle ediliyor ama gerçek borsa mikroyapısı")
    yaz("    (kısmi dolum, likidite) modellenmiyor.")
    yaz("=" * 70)

    _raporu_dosyaya_yaz(satirlar)


def _raporu_dosyaya_yaz(satirlar):
    """Rapor metnini backtest/sonuclar/rapor_ozeti.txt'ye yazar (üzerine yazar,
    her koşu bir öncekini değiştirir - eski koşuların raporunu saklamak
    istersen dosyayı koşu bitince başka bir adla kopyala)."""
    yol = os.path.join(SONUC_DIR, "rapor_ozeti.txt")
    try:
        with open(yol, "w", encoding="utf-8") as f:
            f.write("\n".join(satirlar))
        print(f"\n(Bu rapor ayrıca şuraya da yazıldı: {yol})")
    except Exception as e:
        print(f"UYARI: rapor dosyaya yazılamadı: {e}")


if __name__ == "__main__":
    asyncio.run(calistir())