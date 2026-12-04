# config/settings.py
import os

# --- ÇALIŞMA MODLARI ---
# TRUE: Simüle işlemler, sanal bakiye (GERÇEK VERİYLE, SAHTE PARAYLA). FALSE: Gerçek para (PRO Mod)
TEST_MODE = True

# --- ÇOKLU EVREN PARİTE LİSTESİ (10 BÜYÜK KALE) ---
POPULER_PARITELER = [
    "btcusdt", "ethusdt", "solusdt", "bnbusdt", "adausdt",
    "xrpusdt", "dotusdt", "avaxusdt", "linkusdt", "dogeusdt"
]

# --- TARGETS (KUTSAL HEDEFİMİZ) ---
# [KÖKTEN DÜZELTME] Eskiden "MIN_BACKTEST_WIN_RATE" / "MIN_HEDEF_BASARI_ORANI"
# adıyla SADECE kazanma oranına (%90) bakılıyordu. Bu kavramsal olarak
# yanlıştı: kazanma oranı, ödülün büyüklüğünü hiç hesaba katmaz. Örn. %40
# kazanma oranıyla ama kazananları kaybedenlerin 3 katı büyüklükte olan bir
# sistem KÂRLI olabilir, ama saf "başarı oranı" metriğiyle bu hep "%90'ın
# çok altında, başarısız" görünür ve sistem sonsuza dek (asla ulaşamayacağı
# bir hedef için) mutasyona zorlanır.
#
# Çözüm: R-katsayısı (R-multiple). Her işlemin kâr/zararı, o işlemde
# BAŞLANGIÇTA risklenen tutara oranlanır (pnl / ilk_risk_miktari). Ortalama
# R > 0 olması gerçek kârlılık demektir; büyüklüğü ne kadar kârlı olduğunu
# gösterir - kazanma oranından bağımsız olarak. MIN_HEDEF_EXPECTANCY_R=0.25
# demek "ortalama işlem, risklenen tutarın %25'i kadar kâr getiriyor" -
# kazanma oranı düşük olsa bile iyi bir risk/ödül oranıyla ulaşılabilir,
# gerçekçi bir hedef.
MIN_HEDEF_EXPECTANCY_R = 0.25

# --- RİSK / POZİSYON BÜYÜKLÜĞÜ ---
SANAL_BASLANGIC_BAKIYESI = 1000.0
ISLEM_BUTCESI = 50.0       # Bir işleme ayrılabilecek ÜST SINIR marjin (USD)
MIN_ISLEM_BUTCESI = 10.0   # Bakiye küçülse bile bir işleme ayrılacak ALT SINIR marjin (USD)
KALDIRAC = 5                # [YENİ] Artık sadece REFERANS/varsayılan değer - gerçek işlem kaldıracı
                             # risk_manager.dinamik_kaldirac_hesapla() ile o anki oynaklığa göre
                             # işlem bazında hesaplanıyor (bkz. MIN/MAX_KALDIRAC aşağıda).
MIN_KALDIRAC = 3             # [YENİ] Çok oynak anlarda bile kaldıraç bunun altına inmez
MAX_KALDIRAC = 8             # [YENİ] Çok sakin anlarda bile kaldıraç bunun üstüne çıkmaz
KALDIRAC_REFERANS_ATR_YUZDESI = 0.003  # [YENİ] ATR/fiyat bu oranda iken kaldıraç tam KALDIRAC (5x) olur

# [YENİ] Pozisyon büyüklüğü artık bakiyeye göre ÖLÇEKLENİYOR.
# gercek_butce = clamp(bakiye * MAX_ISLEM_BUTCESI_ORANI, MIN_ISLEM_BUTCESI, ISLEM_BUTCESI)
# Böylece bakiye büyüdükçe pozisyonlar büyür, küçüldükçe küçülür (sabit $50 yerine).
MAX_ISLEM_BUTCESI_ORANI = 0.05  # Tek işlem marjini, bakiyenin %5'i olsun (ISLEM_BUTCESI'ni geçmemek kaydıyla)

# [YENİ] Likidasyon güvenliği: SL mesafesi hiçbir zaman teorik likidasyon mesafesinin
# şu oranından fazlasını kapsamasın (5x kaldıraçta teorik likidasyon ~%20 harekettir,
# SL bunun çok altında, örn. %16'sında tetiklenmeli - aksi halde SL'e gelmeden
# likide olma riski var, özellikle kaldıraç ileride artırılırsa kritik olur).
LIKIDASYON_GUVENLIK_KATSAYISI = 0.8

# --- KOMİSYON / SLIPPAGE MODELİ (YENİ) ---
# Binance vadeli işlemde tipik taker komisyonu ~%0.04-0.05 (hesap seviyesine göre değişir).
# Round-trip (giriş+çıkış) maliyeti bu yüzden ~2 katı kadar oluyor.
TAKER_KOMISYON_ORANI = 0.0004      # %0.04 - her giriş/çıkış işleminde notional üzerinden kesilir
TAHMINI_SLIPPAGE_YUZDE = 0.0005    # %0.05 - gerçek dolum fiyatının sinyal fiyatından sapması (aleyhe yönde varsayılır)

# [YENİ] Bir işlem, ancak TP1 hedefi round-trip komisyon+slippage maliyetinin en az
# şu katı kadar net kâr bırakıyorsa açılır. Aksi halde "küçük işlem komisyonda erir" -
# bot o sinyali atlar.
MIN_KOMISYON_KARSILAMA_KATSAYISI = 3.0

# --- KORELASYON / TOPLAM MARUZİYET LİMİTİ (YENİ) ---
# 10 coin bağımsız değerlendiriliyor ama çoğu altcoin BTC ile birlikte hareket eder.
# Aynı yönde (LONG ya da SHORT) açık pozisyonların TOPLAM notional'i, bakiyenin şu
# oranını geçemez - böylece tek bir makro harekette tüm pozisyonlar birden gitmez.
MAX_NET_MARUZIYET_ORANI = 0.6  # bakiyenin %60'ı

# --- MUTASYON GÜVENLİK PAYI (AŞIRI UYUM / OVERFITTING KORUMASI) (YENİ) ---
# Eskiden müfettiş, başarı oranı hedefin altında olduğu HER döngüde (pratikte her
# saniye) parametreleri büküyordu - bu hem anlamsız bir gürültüydü hem de aşırı uyum
# riski taşıyordu. Artık iki güvenlik payı var:
MIN_MUTASYON_ORNEK_SAYISI = 10     # bir coin/indikatör en az bu kadar TP+SL örneğine sahip olmadan silah değişimi yapılmaz
MUTASYON_MIN_ARALIK_SANIYE = 300   # aynı paritede iki mutasyon arasında en az bu kadar süre geçmeli (5dk)

# [YENİ] Eskiden "üst üste 3 zarar" freni KALICIYDI - bir kez tetiklenince o
# parite bot yeniden başlatılana kadar bir daha asla işlem açmıyordu (çünkü
# hiç yeni işlem gelmediği için zarar serisi hiç kırılmıyordu). Artık belirli
# bir süre sonra pariteye yeniden bir şans veriliyor.
FREN_COOLDOWN_SANIYE = 4 * 3600  # 4 saat

# --- TRAILING STOP (YENİ) ---
# TP1 alındıktan sonra SL sadece breakeven'da sabit kalmıyor; fiyat lehe gittikçe
# ATR biriminin şu katı kadar geriden takip ediyor (kârı kilitlemek için).
TRAILING_ATR_CARPAN = 0.8
# [KÖKTEN DÜZELTME] TP1 sonrası trailing stop'un ATR küçük çıktığındaki taban
# mesafesi. Eskiden sabit kod içinde %0.1 idi - girişteki MIN_STOP_MESAFESI_YUZDE
# (%0.8) ile tutarsızdı: TP1'i alıp "güvene" giren bir pozisyon, girişte
# tanınan gürültü payının 8 katı daha SIKI bir eşikle korunuyordu, yani TP2'ye
# gidecek zamanı bulamadan sıradan bir geri çekilmeyle kapanıyordu. Girişteki
# kadar gevşek değil (kâr korumak burada öncelik) ama artık 4 katı geniş.
TRAILING_MIN_MESAFESI_YUZDE = 0.004  # %0.4

# [YENİ] TP1 alındığında SL, giriş fiyatının TAM ÜSTÜNE (LONG) / ALTINA (SHORT)
# değil, bu kadar bir tampon kadar LEHE çekilir. Amaç: basabas'a çekilir
# çekilmez oluşan küçük/gürültü seviyesindeki bir geri dönüşün pozisyonu
# anında (TP2'ye hiç şans vermeden) kapatmasını önlemek. %0.12 civarı,
# round-trip komisyon+slippage maliyetini karşılayacak kadar küçük tutuldu.
BREAKEVEN_TAMPON_YUZDE = 0.0012

# --- ÇOKLU ZAMAN DİLİMİ ONAYI (YENİ) ---
# Ayrı bir 15m/1h REST çağrısı yapmak yerine (ekstra sunucu/borsa yükü olmasın diye),
# zaten elimizde olan 1 dakikalık mum havuzundan iki EMA ile "üst zaman dilimi eğilimi"
# yaklaşık olarak çıkarılıyor. Bu tam bir 1h mumu değildir ama ek ağ isteği gerektirmez.
UST_ZAMAN_DILIMI_EMA_KISA = 20
UST_ZAMAN_DILIMI_EMA_UZUN = 60

# --- SİLAH SEÇİMİNDE PİYASA REJİMİ ÖNCELİĞİ (YENİ) ---
# Müfettiş artık sadece geçmiş TP/SL oranına değil, o anki piyasa rejimine
# (trend mi yatay mı) hangi indikatörün mantıken daha uygun olduğuna da bakıyor.
# fit > 1.0  -> bu rejimde bu silah avantajlı, fit < 1.0 -> dezavantajlı
SILAH_REJIM_UYUMU = {
    "RSI":        {"trend": 0.85, "yatay": 1.15},
    "BOLLINGER":  {"trend": 0.85, "yatay": 1.20},
    "MACD":       {"trend": 1.25, "yatay": 0.75},
    "STOCH_RSI":  {"trend": 0.80, "yatay": 1.25},
}

# [KÖKTEN DÜZELTME] 90 günlük backtest'te silah seçimi MACD'ye kilitlendi
# (9265 aday sinyalin ~%99'u) ve zarar etmesine rağmen (avg R -0.13) hiç
# değişmedi - çünkü seçim her zaman deterministikti ("en yüksek skorlu"),
# rejim sabit kaldığı sürece diğer 3 silah bir daha hiç örnek biriktiremedi.
# Bu, ihtimalle rastgele bir silah deneyerek (klasik keşif/kullanma dengesi)
# kısır döngüyü kırıyor - %15 gibi küçük bir oran, çoğu zaman hâlâ "bilinen
# en iyi"yi kullanırken, zamanla her silahın gerçek performansının
# ölçülmesini garanti ediyor.
KEŞİF_ORANI = 0.15

# --- SUNUCU / AĞ YÜKÜ AYARLARI ---
# Piyasa rejimi (dominans) ve ping gibi dış kaynaklı veriler her saniye değil,
# bu periyotlarla (saniye) yenilenir. Bu, gereksiz dış istekleri ve CPU yükünü önler.
DOMINANS_YENILEME_SANIYE = 60
PING_OLCUM_YENILEME_SANIYE = 600  # zaten rapor periyoduyla senkron

# --- MİNİMUM STOP MESAFESİ ---
# ATR çok düşük çıktığında (düşük oynaklık / yetersiz mum geçmişi), SL/TP
# giriş fiyatına yapışıp anlamsız derecede dar aralıklar oluşabiliyordu.
# Bu yüzden stop mesafesi, fiyatın en az şu yüzdesi kadar olmak zorunda:
MIN_STOP_MESAFESI_YUZDE = 0.008  # %0.8 - ATR bundan küçükse bu taban kullanılır
# [KÖKTEN DÜZELTME] 30 günlük backtest'te ortalama pozisyon süresi 6.2 dakika
# (medyan 5, en uzun 13) çıktı - pozisyonlar gerçek bir harekete hiç şans
# bulamadan anlık gürültüyle kapanıyordu. Eski taban %0.4'tü; ADAUSDT gibi
# örneklerde SL mesafesi ~%0.47 civarındaydı - 1 dakikalık mumlarda bu,
# sıradan gürültü seviyesi, gerçek bir yön değişimi değil. Taban %0.8'e
# çıkarıldı - pozisyonlara nefes alacak, gürültüden ayırt edilebilecek kadar
# alan tanınıyor. TP1/TP2 mesafeleri buna orantılı büyüdüğü için (1.2x/2.5x
# çarpanlarla) kâr hedefleri de aynı oranda gerçekçileşiyor.

# --- MATRİS MUTASYON HAVUZU (MÜFETTİŞİN DEĞİŞTİREBİLECEĞİ BAŞLANGIÇ AYARLARI) ---
# [KÖKTEN DÜZELTME] Bu sözlük eskiden (parite-bazlı refactor'dan önce) düz
# (flat) birkaç anahtar tutuyordu: PİYASA_TİPİ, RSI_PERIOD, ATR_PERIOD,
# ATR_STOP_CARPAN, RSI_LONG_GIRIS, RSI_SHORT_GIRIS. Refactor'da her parite
# kendi alt-sözlüğüne taşındı ama bu düz anahtarlar SİLİNMEDİ - aşağıda
# döngüyle eklenen parite sözlükleriyle birlikte, aynı DYNAMIC_SETTINGS
# içinde yan yana yaşamaya devam ettiler. Sonuç: `execution/exit_manager.py`
# hâlâ `DYNAMIC_SETTINGS["ATR_STOP_CARPAN"]` (düz, hep 1.5) okuyordu -
# Müfettiş'in ADX'e göre büktüğü `DYNAMIC_SETTINGS[parite]["ATR_STOP_CARPAN"]`
# değil. Yani stop mesafesi mutasyonu, yazıldığı günden beri HİÇBİR işleme
# etki etmiyordu. Düz anahtarlar tamamen kaldırıldı, artık DYNAMIC_SETTINGS
# SADECE parite anahtarları içeriyor - bu sınıf hatanın bir daha sessizce
# geri gelmesi mümkün değil.
DYNAMIC_SETTINGS = {}

# --- [YENİ] COIN OYNAKLIK SINIFLARI VE SINIF BAZLI RSI EŞİKLERİ ---
# Sorun: BTC/ETH/BNB gibi büyük coinler yüzdesel olarak çok daha dar bantta
# hareket eder; hepsine aynı RSI 30/70 eşiğini uygulamak bu coinlerde neredeyse
# hiç sinyal üretilmemesine yol açıyordu. Çözüm: her coin, oynaklığına göre bir
# sınıfa atanıyor, her sınıfın kendi (daha gerçekçi) RSI eşiği var. Kaliteyi
# korumak için zaten oynak olan coinlerin eşiği gevşetilmedi, sadece durgun
# büyük coinlerinki daraltıldı (50'ye yaklaştırıldı) ki daha kolay tetiklensin.
PARITE_OYNAKLIK_SINIFI = {
    "btcusdt": "DUSUK", "ethusdt": "DUSUK", "bnbusdt": "DUSUK",
    "solusdt": "ORTA", "adausdt": "ORTA", "dotusdt": "ORTA", "linkusdt": "ORTA",
    "xrpusdt": "YUKSEK", "avaxusdt": "YUKSEK", "dogeusdt": "YUKSEK",
}

# [DÜZELTME] Bu sabit sınıf eşikleri artık NİHAİ eşik değil - sadece "soğuk
# başlangıç" değeri: bot daha yeni açılmış, henüz bir coinin kendi RSI
# geçmişini bilmiyorken kabaca makul bir yerden başlasın diye var. Yeterli
# mum birikir birikmez (bkz. RSI_PERSENTIL_MIN_MUM), her coin için gerçek
# eşik aşağıdaki "yüzdelik dilim" sistemiyle o coinin KENDİ geçmişinden
# hesaplanıp bunun üzerine yazılıyor.
RSI_SINIF_ESIKLERI = {
    "DUSUK":  {"long": 40.0, "short": 60.0},   # BTC/ETH/BNB - dar bantta hareket eder, eşik 50'ye yakın
    "ORTA":   {"long": 32.0, "short": 68.0},   # orijinal davranışa yakın
    "YUKSEK": {"long": 28.0, "short": 72.0},   # zaten oynak, gereksiz sık tetiklenmesin diye biraz sıkı
}

# --- [YENİ] COİNİN KENDİ GEÇMİŞİNE GÖRE RSI EŞİĞİ (YÜZDELİK DİLİM) ---
# Kökten çözüm: evrensel sabit 30/70 yerine, her coinin son N mumdaki RSI
# DAĞILIMINA bakıp "bu coin için aşırı satım/aşırı alım gerçekte nerede"
# sorusuna kendi geçmişinden cevap arıyoruz. Örn. BTC'nin RSI'ı son 500 mumda
# hiç 25 altına inmiyor ama sık sık 42'ye kadar düşüyorsa, BTC için gerçek
# aşırı satım eşiği 42 civarıdır - evrensel 30 değil. Bu, "sık işlem açsın
# diye eşiği zorla gevşetmek" değil, coin'in KENDİ ölçeğinde gerçekten uç bir
# noktaya geldiğini yakalamaktır - kaliteyi bozmadan frekansı artırır.
RSI_PERSENTIL_ALT = 15.0             # RSI dağılımının alt %15'i -> "bu coin için aşırı satım"
RSI_PERSENTIL_UST = 85.0             # RSI dağılımının üst %15'i -> "bu coin için aşırı alım"
RSI_PERSENTIL_MIN_MUM = 150          # bu kadar mum birikmeden yüzdelik dilim hesabı YAPILMAZ (sabit sınıf eşiği kullanılır)
RSI_PERSENTIL_YENILEME_SANIYE = 900  # eşikler bu kadar saniyede bir yeniden hesaplanır (15dk) - her saniye değil

# [YENİ] Mum tamponu artık 100 değil 500 - yüzdelik dilim hesabı anlamlı bir
# dağılım görebilsin diye (100 mumla RSI dağılımı çok dar/gürültülü kalırdı).
MUM_TAMPON_BOYUTU = 500

# Her paritenin DYNAMIC_SETTINGS girdisini, sınıfına uygun eşiklerle BAŞTAN
# dolduruyoruz. Böylece mutasyon sistemi henüz devreye girmeden (ilk 10 işlem
# birikmeden) bile her coin kendi doğasına uygun bir eşikle işlem arar.
# [YENİ] Bu artık sadece RSI'ı değil, 4 silahın da (RSI/BOLLINGER/MACD/
# STOCH_RSI) kendi mutasyona açık parametresini içeriyor - eskiden sadece RSI
# eşiği vardı, diğer silahlar seçildiğinde Müfettiş'in mutasyonu hiçbir şeyi
# değiştirmiyordu (aktif_silah ne olursa olsun sadece RSI_LONG_GIRIS bükülüyordu).
def varsayilan_ayar_seti(parite):
    sinif = PARITE_OYNAKLIK_SINIFI.get(parite, "ORTA")
    esikler = RSI_SINIF_ESIKLERI[sinif]
    return {
        "RSI_LONG_GIRIS": esikler["long"],
        "RSI_SHORT_GIRIS": esikler["short"],
        "BOLLINGER_STD_CARPAN": 2.0,           # [YENİ] bant genişliği çarpanı - mutasyonla 1.4-2.8 arası gezer
        "STOCH_RSI_ALT_ESIK": 20.0,            # [YENİ] aşırı satım eşiği - mutasyonla 15-30 arası gezer
        "STOCH_RSI_UST_ESIK": 80.0,            # [YENİ] aşırı alım eşiği - mutasyonla 70-85 arası gezer
        "MACD_MIN_HISTOGRAM_YUZDE": 0.0006,    # [YENİ] histogramın fiyata oranı bu eşiği geçmezse sinyal sayılmaz
        "ATR_STOP_CARPAN": 1.5,
        "AKTIF_SILAH": "RSI",
    }


for _parite in POPULER_PARITELER:
    DYNAMIC_SETTINGS[_parite] = varsayilan_ayar_seti(_parite)

# --- [YENİ] TANI / DEBUG SEVİYESİ ---
# "TAM"    : her aday sinyalde hangi katmanın (komisyon, yapı, konfluens, hacim,
#            emir defteri, üst trend) elediğini tek tek basar - ilk kurulum ve
#            sorun giderme için iyi, ama işlem sıklaştıkça konsolu doldurur.
# "SESSIZ" : sadece 10 dakikalık özet rapor + gerçek işlem açılış/kapanışları
#            görünür; tek tek eleme mesajları basılmaz.
# "KAPALI" : hiçbir ekstra tanı çıktısı yok, sadece işlem bildirimleri.
# Not: hangi seviyede olursan ol, açık pozisyonların anlık durumu her zaman
# logs/bot_durumu.json dosyasında güncel tutulur (bkz. execution/durum_kaydi.py) -
# terminal ne kadar kayarsa kaysın oradan bakılabilir.
DEBUG_SEVIYESI = "SESSIZ"

# --- [YENİ] ÇOK KATMANLI ONAY SİSTEMİ (KARAR MOTORU) ---
# Deneyimli bir yatırımcının işlem açmadan önce izlediği sırayı taklit eder:
# 1) yapı/ortalama-destek-direnç yakınlığı, 2) birden fazla indikatörün
# çoğunlukla aynı yönde onay vermesi (konfluens), 3) hacim teyidi,
# 4) en son emir defteri (order book) baskısı. Her katman bir öncekini
# geçen sinyali daha da eler - "tek gösterge yeter" mantığından çıkıp
# çok daha seçici ama daha sağlıklı bir işlem kurgusuna geçiliyor.
ONAY_KATMANLARI_AKTIF = True  # False yapılırsa eski (tek indikatör) davranışa dönülür

DESTEK_DIRENC_LOOKBACK = 50          # kaç mumluk pencerede destek/direnç aranacak
DESTEK_DIRENC_YAKINLIK_YUZDE = 0.012  # fiyat, seviyeye bu yüzdeden daha yakınsa "yakın" sayılır
# [DENEY 2] Deney 1'de (KONFLUENS_MIN_ONAY_SAYISI=1) işlem sayısı 4'ten 100'e
# çıktı ama kalite çöktü (win rate %10, profit factor 0.10, bakiye -%12.98) -
# konfluens=2 gerçekten anlamlı bir kalite filtresiymiş, geri alındı (aşağıda).
# Bu deneyde YAPI katmanı gevşetiliyor (%0.6 -> %1.2 yakınlık payı): konfluens=2
# kalite filtresini korurken, farklı bir katmandan (fiyatın destek/dirence
# yakınlığı) hacim eklemeyi deniyoruz.
ORTALAMA_YAKINLIK_PERIYODU = 20       # yapı onayında bakılan EMA periyodu

KONFLUENS_INDIKATORLERI = ["RSI", "MACD", "BOLLINGER"]  # sabit üçlü - hepsine değil sadece bunlara bakılır
KONFLUENS_MIN_ONAY_SAYISI = 2          # 3 indikatörden en az kaçı aynı yönde olmalı
# [KESİN SONUÇ - BİR DAHA DEĞİŞTİRİLMEMELİ] Bu değer 3 kez test edildi:
#   1'e indirildiğinde  -> 30 günde n=100  : win rate %10,  bakiye -%12.98
#   1'e indirildiğinde  -> 90 günde n=1345 : win rate %18.9, bakiye -%48.51 (LİKİDASYON RİSKİ)
#   2'de bırakıldığında -> 30 günde n=5-13 : bakiye -%0.22 ile +%0.35 arası
# Örneklem büyüdükçe (100 -> 1345) sonuç İYİLEŞMEDİ, KÖTÜLEŞTİ - bu, şansın
# değil gerçek bir negatif kenarın imzası. "En az 2 indikatör aynı yönde"
# şartı gerçek bir kalite filtresi; kaldırılırsa bot gerçek parada likide
# olurdu. Sıradaki denemeler işlem SIKLIĞINI artırmak istiyorsa bu değeri
# DEĞİL, YAPI/HACIM gibi başka bir katmanı hedeflemeli.
# [DENEY 1 SONUCU - GERİ ALINDI] Bu değeri 1'e indirmiştik: işlem sayısı
# 4->100 çıktı ama win rate %10'a, profit factor 0.10'a düştü, bakiye 30
# günde -%12.98 oldu (konfluens=2'de -%0.49'du). Yani "en az 2 indikatör
# aynı yönde" şartı gerçekten kaliteyi koruyormuş - kaldırılmamalı. 2'ye
# geri alındı, bir sonraki deney YAPI katmanında (yukarıdaki
# DESTEK_DIRENC_YAKINLIK_YUZDE) yapılıyor.

HACIM_ONAY_KATSAYISI = 1.3            # güncel mum hacmi, ortalamanın en az bu katı olmalı
HACIM_ORTALAMA_PERIYODU = 20

EMIR_DEFTERI_DERINLIK = 20            # order book'ta bakılacak seviye sayısı
EMIR_DEFTERI_DENGESIZLIK_ESIGI = 1.2  # bid/ask (veya tersi) oranı bu kattan fazla olmalı

# --- [YENİ] ÇIKIŞTA DESTEK/DİRENÇ FARKINDALIĞI ---
# TP2 hedefi, ATR'den daha uzaksa ama araya bilinen bir destek/direnç
# giriyorsa, TP2 o seviyenin gerisinde tutulur (bilinen bir engelin
# ötesini hedeflemek yerine, deneyimli bir yatırımcı gibi ondan önce kâr almak).
CIKISTA_DESTEK_DIRENC_FARKINDALIGI = True

# --- DOSYA YOLLARI ---
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAFIZA_LOG_DOSYASI = os.path.join(BASE_DIR, "logs", "transaction_history.csv")
MUFETTIS_NOT_DOSYASI = os.path.join(BASE_DIR, "logs", "inspector_notes.json")
BOT_DURUM_DOSYASI = os.path.join(BASE_DIR, "logs", "bot_durumu.json")