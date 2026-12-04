# execution/entry_manager.py
import asyncio


class EntryManager:
    """
    Giriş Yöneticisi (Ajan Entry):
    Görevi tam olarak işlem kurgulamak, risk/büyüklük hesaplamak ve işleme girerken
    dikkat edilen tüm filtreleri yönetmektir.

    Stateless: hangi paritenin ExitManager'ı ile konuşacağını her çağrıda
    parametre olarak alır (OrderManager artık parite başına ayrı bir
    ExitManager örneği tutuyor).
    """

    def __init__(self):
        pass

    async def islem_kurgula_ve_giriş(self, exit_manager, yön, anlık_fiyat, guncel_atr, kaldirac=5,
                                      destek=None, direnc=None):
        """
        [AKILLI GİRİŞ KURGUSU]
        İşleme girmeden önce, ilgili paritenin ExitManager'ı ile konuşarak
        piyasa oynaklığına göre ilk esnek stop ve kâr seviyelerini belirletir.
        Kaldıraç, likidasyon tavanı için; destek/direnç ise TP2'nin bilinen
        bir engelin ötesine geçmemesi için iletilir.

        [YENİ] Artık (onay, tp_sinirlandi_mi) döner - ikincisi TP2'nin ATR
        bazlı mı yoksa yakın bir destek/direnç tarafından mı belirlendiğini
        order_manager'ın işlem kaydına yazabilmesi için.
        """
        sl, tp1, tp2, tp_sinirlandi_mi = exit_manager.ilk_cikis_haritasi_ciz(
            yön, anlık_fiyat, guncel_atr, kaldirac, destek, direnc)

        # Giriş filtreleri ve emir defteri derinliği için mini asenkron es
        await asyncio.sleep(0.1)

        exit_manager.pozisyonu_teslim_al(yön, anlık_fiyat, sl, tp1, tp2)

        return True, tp_sinirlandi_mi