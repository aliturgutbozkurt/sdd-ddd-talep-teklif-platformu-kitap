# Ders 9.1: SMT (Satisfiability Modulo Theories) ve Z3 Temelleri

> **Hedef:** Boolean tatmin edilebilirlik (SAT) problemlerinden SMT (Satisfiability Modulo Theories) dünyasına geçişi kavramak, Microsoft Research tarafından geliştirilen Z3 çözücüsünün temel teorilerini (LIA, LRA, Bit-Vector) ve `sat` / `unsat` / `model` çıktılarını tanıyarak TeklifAkışı platformunda hangi iş kurallarının Z3 ile doğrulanabileceğini belirlemek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bölüm 8'de TLA+ ile dağıtık durum makinelerinin ve eşzamanlı süreçlerin zamansal güvenlik (*safety*) ve canlılık (*liveness*) özelliklerini doğruladık. Ancak bir talep-teklif platformunda her problem eşzamanlılık veya durum geçişi değildir. İş kurallarının önemli bir kısmı **aritmetik, mantıksal ve kombinatoryal kısıtlardan** oluşur: bütçe aralıkları, KDV ve kur yuvarlamaları, abonelik kotaları, SLA (Service Level Agreement) zaman pencereleri ve çok kriterli teklif puanlaması.

Geleneksel birim testleri (*unit tests*), yalnızca geliştiricinin aklına gelen birkaç örnek girdiyle (*example-based*) kuralları sınar. Oysa iş kuralları büyüdükçe ve ürün yöneticileri yeni istisnalar ekledikçe, kurallar arasında insan gözünün kaçırdığı gizli çelişkiler veya beklenmedik sınır değer açıkları oluşur. İşte **SMT (Satisfiability Modulo Theories)** çözücüleri burada devreye girer.

### SAT'tan SMT'ye Geçiş

- **SAT (Boolean Satisfiability):** Yalnızca `true` / `false` değer alan önermesel mantık formüllerinin (ör. `(A ∨ ¬B) ∧ (B ∨ C)`) doğru kılınabilir olup olmadığını arar.
- **SMT (Satisfiability Modulo Theories):** SAT çözücüsünü, arka plan teorileriyle (*background theories*) zenginleştirir. Böylece yalnızca mantıksal bağlaçlarla değil, şu alanlarda da matematiksel akıl yürütme yapılabilir:
  - **LIA (Linear Integer Arithmetic):** Tamsayılar üzerinde toplama, çıkarma, sabit ile çarpma ve eşitsizlikler (ör. kuruş cinsinden tutar, teklif sayısı, gün sayısı).
  - **LRA (Linear Real Arithmetic):** Kesirli ve reel sayılar üzerinde doğrusal kısıtlar (ör. ağırlıklı puan katsayıları, oranlar).
  - **BV (Bit-Vectors):** Sabit bit genişliğindeki tamsayılar ve taşma (*overflow*) aritmetiği (ör. 32-bit veya 64-bit `int`/`long` taşma analizi).
  - **Arrays & Strings:** Dizi, harita ve metin kısıtları (ör. regex doğrulaması veya fiyat tablosu aramaları).

### Üç Temel Çözücü Çıktısı

Z3'e bir kısıt kümesi verildiğinde üç olası sonuç döner:

| Çıktı | Anlamı | TeklifAkışı Mühendislik Yorumu |
| :--- | :--- | :--- |
| `sat` | Tüm kısıtları aynı anda sağlayan en az bir değer ataması (*model*) vardır. | Kural kümesi tutarlıdır; eğer bir ihlal arıyorsak dönen `model` somut bir **karşı-örnek (counterexample)** sunar. |
| `unsat` | Kısıtları aynı anda sağlayan hiçbir değer ataması yoktur. | Eğer bir ihlal (ör. negatif kâr veya bütçe aşımı) arıyorsak `unsat` sonucu **matematiksel ispat** anlamına gelir. |
| `unknown` | Çözücü verilen zaman sınırında veya doğrusal olmayan (*nonlinear*) yapıda karar veremedi. | Model sadeleştirilmeli, doğrusal forma indirgenmeli veya `timeout` ayarlanmalıdır. |

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Spec-Driven Development (SDD) yaklaşımında, her iş kuralını körü körüne Z3'e taşımayız. Z3, deterministik ve matematiksel olarak ifade edilebilen **Domain Policy** ve **Specification** katmanları için idealdir. Aşağıda TeklifAkışı için oluşturduğumuz `specs/formal/z3-scope-matrix.md` karar belgesi yer almaktadır:

```markdown
# TeklifAkışı Z3 Doğrulama Kapsam Matrisi

## Z3 ile Doğrulanacak Alanlar (Yüksek Getiri)
1. **Bütçe ve Fiyatlandırma Politikaları:** Kuruş cinsinden (LIA) bütçe aralığı,
   minimum teklif tutarı, KDV dahil/hariç tutarlılık ve kur dönüşüm sınırları.
2. **SLA ve Zaman Penceresi Kuralları:** Talep kapanış süresi, teklif geçerlilik
   süresi ve uzman müsaitlik çakışmaları.
3. **Komisyonsuz Abonelik Kota Kuralları:** Paket bazlı (Ücretsiz, Pro, Kurumsal)
   aylık teklif hakkı ve eşzamanlı aktif teklif sınırları.
4. **Çok Kriterli Teklif Sıralama (Optimize):** Sert kısıtlar altında ağırlıklı
   puan optimizasyonu ve Pareto-optimal aday seçimi.

## Z3 Kapsamı Dışındaki Alanlar
- Ağ gecikmesi, dağıtık kilit ve mesaj sıralama (Bölüm 8 - TLA+ kapsamı).
- UI yerleşimi, metin tonu ve kullanıcı deneyimi akışları.
```

Mimari karar olarak, parasal değerlerde kayan noktalı sayı (`float`/`double`) yerine her zaman **kuruş cinsinden tamsayı (LIA)** kullanıyoruz. Bu tercih hem DDD'deki `Money` Value Object tasarımımızla (`long amountMinorUnits`) birebir örtüşür hem de Z3'ün LIA karar prosedürünün her zaman tam (*complete*) ve hızlı sonuç vermesini sağlar.

## 3. Adım Adım Uygulama (TeklifAkışı)

Z3'ü kullanmanın iki standart yolu vardır: standart değişim formatı olan **SMT-LIB2** ve geliştirici dostu **Z3 Python API (`z3-solver`)**. Önce basit bir TeklifAkışı iş kuralını her iki biçimde modelleyelim.

**Kural:** Bir talebin minimum bütçesi en az `500_00` kuruş (500 TL), maksimum bütçesi en fazla `500_000_00` kuruş olmalıdır. Bir teklifin bütçe uyumlu sayılması için `min_budget <= offer_amount <= max_budget` koşulunu sağlaması gerekir. Ayrıca `min_budget <= max_budget` değişmezi (*invariant*) daima geçerlidir.

### Adım 3.1: SMT-LIB2 ile İlk Doğrulama

`formal/z3/budget_basics.smt2` dosyasını oluşturalım:

```smt2
; TeklifAkışı - Temel Bütçe Aralığı ve Teklif Uyumluluğu (QF_LIA)
(set-logic QF_LIA)

(declare-const min_budget Int)
(declare-const max_budget Int)
(declare-const offer_amount Int)
(declare-const tolerance_pct Int)

; Platform sınırları (kuruş cinsinden: 500 TL - 500.000 TL)
(assert (>= min_budget 50000))
(assert (<= max_budget 50000000))
(assert (<= min_budget max_budget))

; Tolerans %0 ile %10 arası olabilir
(assert (and (>= tolerance_pct 0) (<= tolerance_pct 10)))

; Soru: Maksimum bütçeyi %10 toleransla bile aşan bir teklif kabul edilebilir mi?
; İhlal arıyoruz: offer_amount <= max_budget + (max_budget * tolerance_pct / 100)
; ama aynı zamanda offer_amount > max_budget * 110 / 100
(assert (<= (* offer_amount 100) (* max_budget (+ 100 tolerance_pct))))
(assert (> (* offer_amount 100) (* max_budget 110)))

(check-sat)
(get-model)
```

Burada dikkat ederseniz kesirli bölme yerine her iki tarafı `100` ile çarparak tam sayı aritmetiği (LIA) içinde kaldık. `z3 formal/z3/budget_basics.smt2` komutu `unsat` döner; yani hiçbir `tolerance_pct <= 10` değeri için teklif tutarı maksimum bütçenin %110'unu aşamaz.

### Adım 3.2: Z3 Python API ile İhlal ve Model Üretimi

Python ortamında `pip install z3-solver` kurulumunun ardından `formal/z3/intro_budget_check.py` betiğini yazalım. Bu betik hem bir geçerli model (`sat`) hem de bir değişmez ispatı (`unsat`) üretir:

```python
from z3 import Int, Real, BitVec, Solver, sat, unsat

def verify_budget_and_vat_rules():
    s = Solver()

    # Kuruş cinsinden tamsayılar (LIA)
    net_amount = Int("net_amount")
    vat_rate = Int("vat_rate")        # Yüzde olarak: %10 veya %20
    gross_amount = Int("gross_amount")
    max_budget = Int("max_budget")

    # Kısıtlar: Net tutar pozitif, KDV oranı Türkiye standartlarına uygun
    s.add(net_amount >= 10000)        # En az 100 TL
    s.add((vat_rate == 10) | (vat_rate == 20))
    # Tamsayı bölmesi ile KDV dahil tutar hesabı
    s.add(gross_amount == net_amount + (net_amount * vat_rate) / 100)
    s.add(max_budget == 120000)       # 1.200 TL bütçe tavanı

    # Senaryo 1: Net tutar bütçenin altındayken KDV sonrası bütçeyi aşan bir örnek var mı?
    s.push()
    s.add(net_amount <= max_budget)
    s.add(gross_amount > max_budget)

    if s.check() == sat:
        m = s.model()
        print("Karşı-örnek bulundu (KDV dahil bütçe aşımı):")
        print(f"  net={m[net_amount]}, vat=%{m[vat_rate]}, gross={m[gross_amount]}")
    s.pop()

    # Senaryo 2: 32-bit int taşma riskini BitVec ile kontrol et
    bv_solver = Solver()
    unit_price = BitVec("unit_price", 32)
    quantity = BitVec("quantity", 32)
    # 100.000 TL (10_000_000 kuruş) x 300 adet -> 32-bit signed int sınırını (2^31 - 1) aşar mı?
    bv_solver.add(unit_price == 10_000_000)
    bv_solver.add(quantity == 300)
    total = unit_price * quantity
    bv_solver.add(total < 0)  # Signed overflow kontrolü

    if bv_solver.check() == sat:
        print("UYARI: 32-bit signed integer taşması tespit edildi! Java'da long kullanılmalı.")
    else:
        print("Taşma tespit edilmedi.")

if __name__ == "__main__":
    verify_budget_and_vat_rules()
```

İkinci senaryo olan `BitVec(..., 32)` kontrolü, TeklifAkışı'ndaki `Money` Value Object'inin neden `int` değil `long` (`amountMinorUnits`) kullanması gerektiğini matematiksel olarak kanıtlar: `10_000_000 * 300 = 3_000_000_000 > 2_147_483_647` olduğu için 32-bit imzalı tamsayıda taşma (*overflow*) oluşur ve toplam tutar negatife döner.

## 4. Doğrulama, Test ve Korkuluklar

Z3 doğrulamalarını geliştiricinin bilgisayarına bağımlı tek seferlik bir deney olmaktan çıkarıp CI/CD hattına bağlı bir **Harness Engineering** korkuluğuna dönüştürmeliyiz.

```bash
# Python Z3 kütüphanesini kurma ve temel doğrulamaları çalıştırma
python3 -m venv .venv-z3
source .venv-z3/bin/activate
pip install z3-solver==4.13.4.0

# SMT-LIB2 ve Python doğrulama betiklerini çalıştırma
z3 formal/z3/budget_basics.smt2
python3 formal/z3/intro_budget_check.py
```

Beklenen terminal çıktısı şu şekildedir:

```text
unsat
Karşı-örnek bulundu (KDV dahil bütçe aşımı):
  net=109091, vat=%10, gross=120000 -> (veya net=100001, vat=%20, gross=120001)
UYARI: 32-bit signed integer taşması tespit edildi! Java'da long kullanılmalı.
```

Bu çıktı doğrudan iki tasarım kuralını garanti altına alır:
1. TeklifAkışı'nda `BudgetRange` ve `OfferPrice` karşılaştırması daima **aynı vergi tabanında** (ikisi de KDV dahil `grossMinorUnits`) yapılmalıdır.
2. Tüm parasal alanlar `com.teklifakisi.shared.Money` içinde `long` olarak saklanmalı ve `Math.multiplyExact` ile korunmalıdır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste şunları tamamladık:
- SAT ile SMT arasındaki farkı ve Z3'ün LIA, LRA, Bit-Vector teorilerini öğrendik.
- `sat`, `unsat` ve `model` kavramlarının iş kuralı doğrulamasındaki pratik anlamını gördük.
- KDV dahil bütçe aşımı ve 32-bit tamsayı taşması gibi gerçek hataları Z3 ile kod yazmadan önce yakaladık.

**Sonraki Ders (Ders 9.2):** Temel aritmetik kontrollerden bir adım ileriye giderek TeklifAkışı'nın gerçek talep-teklif iş kurallarını — SLA pencereleri, bütçe aralığı, uzman eşzamanlı kapasite sınırları ve komisyonsuz abonelik kotalarını — Z3 ile kapsamlı bir tutarlılık analizine tabi tutacağız.
