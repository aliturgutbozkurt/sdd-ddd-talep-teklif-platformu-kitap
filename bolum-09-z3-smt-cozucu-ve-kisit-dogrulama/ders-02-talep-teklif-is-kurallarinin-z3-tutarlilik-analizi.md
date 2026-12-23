# Ders 9.2: Talep-Teklif İş Kurallarının (SLA, Bütçe Aralığı, Zaman Çakışması) Z3 ile Tutarlılık Analizi

> **Hedef:** TeklifAkışı platformundaki bütçe aralığı, teklif geçerlilik penceresi, uzmanın eşzamanlı kapasite/SLA kısıtları ve komisyonsuz abonelik kotası kurallarını Z3 kısıt sistemi olarak modellemek; kuralların çelişkisizliğini (`sat`) ve iş değişmezlerinin ihlal edilemezliğini (`unsat`) doğrulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

TeklifAkışı gibi komisyonsuz bir talep-teklif platformunda güven ve adalet, **iş kurallarının tutarlılığına** dayanır. Platformda farklı Bounded Context'lerden gelen kurallar aynı anda devreye girer:

1. **Talep Bağlamı (Request Context):** Talebin bütçe aralığı (`minBudget <= maxBudget`) ve teklif toplama kapanış zamanı (`requestDeadline`).
2. **Teklif Bağlamı (Proposal Context):** Uzmanın verdiği teklif tutarı, teklifin geçerlilik bitiş zamanı (`proposalValidUntil`) ve teslimat/başlangıç SLA süresi.
3. **Kapasite ve Takvim Bağlamı (Scheduling Context):** Bir uzmanın aynı zaman diliminde birden fazla onaylı işi çakışamaz (zaman aralığı kesişmezliği) ve eşzamanlı aktif iş sayısı kapasitesini aşamaz.
4. **Abonelik Bağlamı (Subscription Context):** Komisyonsuz modelde uzmanlar abonelik katmanına göre (`FREE`, `PRO`, `ENTERPRISE`) aylık teklif kotasına tabidir.

Bu dört bağlamdan gelen kurallar tek başlarına mantıklı görünse de bir araya geldiklerinde iki tehlikeli durum doğurabilir:
- **Aşırı kısıtlama (Over-constrained / `unsat`):** Hiçbir geçerli teklifin sistemden geçememesi (ör. acil talep penceresi ile teklif geçerlilik minimum süresinin çakışması).
- **Eksik kısıtlama (Under-constrained / beklenmeyen `sat`):** İş kuralını delen bir boşluk bulunması (ör. kotası dolmuş bir uzmanın iptal/yeniden gönderim akışıyla veya zaman aralığı sınırında çifte randevu alması).

Z3 ile bu kuralları iki yönlü sınarız:
1. **Tutarlılık Kontrolü (Consistency Check):** Tüm kurallar birlikte `sat` dönmeli; yani en az bir geçerli iş senaryosu mümkün olmalıdır.
2. **Değişmez İspatı (Invariant Proof):** Kurallar + `Not(Invariant)` ifadesi `unsat` dönmelidir. Eğer `sat` dönerse Z3 bize kuralı bozan somut senaryoyu (`model`) verir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/policies/proposal-eligibility-policy.md` spesifikasyonumuzda aşağıdaki iş kurallarını netleştiriyoruz:

```markdown
# Spesifikasyon: Teklif Uygunluk, SLA ve Kota Politikası

## Değişmezler (Invariants)
- **INV-BUD-01:** `minBudget >= 500_00` ve `minBudget <= maxBudget <= 500_000_00` (kuruş).
- **INV-BUD-02:** Teklif tutarı (`offerAmount`), `minBudget` ile `maxBudget` arasında olmalıdır.
- **INV-SLA-01:** Teklifin gönderilme anı (`submittedAt`), talebin açılışından sonra (`>= requestOpenedAt`)
  ve kapanışından önce (`<= requestDeadline`) olmalıdır.
- **INV-SLA-02:** Teklif geçerlilik süresi (`validUntil`), en az `requestDeadline + 24 saat` olmalıdır
  ki talep sahibi kapanış sonrası değerlendirme yapabilsin.
- **INV-CAP-01:** Bir uzmanın yeni üstleneceği işin zaman aralığı `[newStart, newEnd)` mevcut
  onaylı işinin aralığı `[existStart, existEnd)` ile çakışamaz:
  `newEnd <= existStart` VEYA `existEnd <= newStart`.
- **INV-SUB-01:** Abonelik kotası (kalan teklif hakkı):
  - `FREE`: aylık en fazla 5 teklif
  - `PRO`: aylık en fazla 50 teklif
  - `ENTERPRISE`: sınırsız (pratik üst sınır: 10.000)
  Aktif dönemde kullanılan teklif sayısı `usedQuota < maxQuota` olmalıdır.
```

Mimari karar olarak zaman damgalarını Z3 içinde **Unix epoch dakikası** (`Int`) cinsinden temsil ediyoruz. Böylece 24 saat = `1440` dakika, 1 saat = `60` dakika gibi tam sayı sabitleriyle LIA teorisi içinde milisaniye hassasiyetine gerek kalmadan kesin çakışma analizi yapabiliriz.

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 3.1: Python Z3 ile Çoklu Politika Doğrulayıcısı

`formal/z3/proposal_consistency_analysis.py` dosyasını oluşturalım. Bu modül hem politika kümesinin tutarlılığını hem de üç kritik ihlal senaryosunu (zaman çakışması, geçerlilik penceresi ihlali ve abonelik kotası aşımı) denetler:

```python
from z3 import Int, Bool, And, Or, Not, Implies, If, Solver, sat, unsat

# Abonelik katmanları için sabitler
TIER_FREE = 0
TIER_PRO = 1
TIER_ENTERPRISE = 2

def build_policy_constraints(vars_dict):
    """TeklifAkışı temel iş kurallarını Z3 kısıt listesi olarak üretir."""
    v = vars_dict
    max_quota = If(
        v["tier"] == TIER_FREE, 5,
        If(v["tier"] == TIER_PRO, 50, 10000)
    )

    return [
        # Bütçe kısıtları (kuruş)
        v["min_budget"] >= 50_000,
        v["min_budget"] <= v["max_budget"],
        v["max_budget"] <= 50_000_000,
        v["offer_amount"] >= v["min_budget"],
        v["offer_amount"] <= v["max_budget"],

        # SLA ve zaman penceresi (dakika)
        v["request_opened"] >= 0,
        v["request_deadline"] >= v["request_opened"] + 120,  # En az 2 saat açık
        v["submitted_at"] >= v["request_opened"],
        v["submitted_at"] <= v["request_deadline"],
        v["valid_until"] >= v["request_deadline"] + 1440,    # Kapanış + 24 saat

        # Kapasite ve zaman çakışması (yarı açık aralıklar [start, end))
        v["exist_start"] < v["exist_end"],
        v["new_start"] < v["new_end"],
        v["new_start"] >= v["valid_until"],                  # İş, değerlendirme sonrası başlar
        Or(v["new_end"] <= v["exist_start"], v["exist_end"] <= v["new_start"]),

        # Abonelik kotası kısıtı
        Or(v["tier"] == TIER_FREE, v["tier"] == TIER_PRO, v["tier"] == TIER_ENTERPRISE),
        v["used_quota"] >= 0,
        v["used_quota"] < max_quota,
        v["is_verified_provider"] == True,
    ]

def run_consistency_checks():
    v = {
        "min_budget": Int("min_budget"),
        "max_budget": Int("max_budget"),
        "offer_amount": Int("offer_amount"),
        "request_opened": Int("request_opened"),
        "request_deadline": Int("request_deadline"),
        "submitted_at": Int("submitted_at"),
        "valid_until": Int("valid_until"),
        "exist_start": Int("exist_start"),
        "exist_end": Int("exist_end"),
        "new_start": Int("new_start"),
        "new_end": Int("new_end"),
        "tier": Int("tier"),
        "used_quota": Int("used_quota"),
        "is_verified_provider": Bool("is_verified_provider"),
    }

    constraints = build_policy_constraints(v)

    # 1. Tutarlılık kontrolü: En az bir geçerli teklif üretilebiliyor mu?
    s1 = Solver()
    s1.add(constraints)
    assert s1.check() == sat, "HATA: Politika kümesi aşırı kısıtlı (unsat)!"
    print("[OK] 1. Tutarlılık kontrolü: Geçerli teklif modeli mevcut.")

    # 2. Değişmez ispatı: Çakışan bir zaman anı (t) var olabilir mi?
    s2 = Solver()
    t = Int("conflict_minute")
    s2.add(constraints)
    # t dakikası hem mevcut işin hem yeni işin içinde olabilir mi?
    s2.add(And(v["exist_start"] <= t, t < v["exist_end"]))
    s2.add(And(v["new_start"] <= t, t < v["new_end"]))
    assert s2.check() == unsat, "HATA: Zaman çakışması mümkün!"
    print("[OK] 2. Zaman çakışmazlığı ispatlandı (unsat).")

    # 3. Değişmez ispatı: FREE paketli uzman 5. tekliften sonra 6. teklifi verebilir mi?
    s3 = Solver()
    s3.add(constraints)
    s3.add(v["tier"] == TIER_FREE)
    s3.add(v["used_quota"] >= 5)
    assert s3.check() == unsat, "HATA: FREE kota aşımı mümkün!"
    print("[OK] 3. Abonelik kota sınırı ispatlandı (unsat).")

    # 4. Değişmez ispatı: Teklif, gönderildiği andan önce sona erebilir mi?
    s4 = Solver()
    s4.add(constraints)
    s4.add(v["valid_until"] <= v["submitted_at"])
    assert s4.check() == unsat, "HATA: Geçerlilik süresi gönderim anından önce!"
    print("[OK] 4. Teklif geçerlilik penceresi tutarlılığı ispatlandı (unsat).")

if __name__ == "__main__":
    run_consistency_checks()
```

### Adım 3.2: SMT-LIB2 ile Eşzamanlı Kapasite Kontrolü

Özellikle birden fazla randevunun aynı güne denk geldiği senaryolarda, `exist_start` ve `new_start` arasındaki sınır durumlarını (`new_end == exist_start` yani arka arkaya bitişik işler) SMT-LIB2 ile ayrıca belgeleyebiliriz:

```smt2
; formal/z3/schedule_adjacency.smt2
(set-logic QF_LIA)
(declare-const s1 Int) (declare-const e1 Int)
(declare-const s2 Int) (declare-const e2 Int)
(declare-const t Int)

; Geçerli pozitif süreli işler
(assert (< s1 e1))
(assert (< s2 e2))

; Bitişik işler: İş 1 tam bittiği dakikada İş 2 başlıyor (e1 == s2)
(assert (= e1 s2))

; Yarı açık aralık [s, e) tanımına göre ortak bir t dakikası var mı?
(assert (and (<= s1 t) (< t e1)))
(assert (and (<= s2 t) (< t e2)))

(check-sat) ; Beklenen: unsat (bitişik işler çakışmaz!)
```

Eğer yazılımcı Java tarafında yanlışlıkla kapalı aralık `[s, e]` (`!t.isBefore(s) && !t.isAfter(e)`) kullanmış olsaydı, `e1 == s2` anında sistem bitişik randevuları haksız yere reddedecekti. Z3 modeli bu sınır kararını (`half-open interval [start, end)`) kesinleştirir.

## 4. Doğrulama, Test ve Korkuluklar

Z3 ile ispatladığımız kısıtların Java domain kodundaki birebir karşılığını `com.teklifakisi.proposal.domain.ProposalEligibilityPolicy` içinde uygular ve her iki katmanı birlikte test ederiz:

```java
package com.teklifakisi.proposal.domain;

import java.time.Duration;
import java.time.Instant;

public final class ProposalEligibilityPolicy {

    private static final Duration MIN_EVALUATION_WINDOW = Duration.ofHours(24);

    public void validateTimeWindows(
            Instant requestOpenedAt,
            Instant requestDeadline,
            Instant submittedAt,
            Instant validUntil) {
        if (submittedAt.isBefore(requestOpenedAt) || submittedAt.isAfter(requestDeadline)) {
            throw new IllegalArgumentException("Teklif, talep açık penceresi içinde gönderilmelidir.");
        }
        Instant minValidUntil = requestDeadline.plus(MIN_EVALUATION_WINDOW);
        if (validUntil.isBefore(minValidUntil)) {
            throw new IllegalArgumentException("Teklif geçerliliği kapanıştan en az 24 saat sonra olmalıdır.");
        }
    }

    public boolean overlaps(Instant startA, Instant endA, Instant startB, Instant endB) {
        // Z3 ile doğrulanan yarı açık [start, end) çakışma formülü:
        // Çakışma olmaması: endA <= startB || endB <= startA
        return startA.isBefore(endB) && startB.isBefore(endA);
    }
}
```

CI/CD boru hattında hem Python Z3 betiğini hem de SMT-LIB2 dosyasını çalıştıran komut:

```bash
python3 formal/z3/proposal_consistency_analysis.py
test "$(z3 formal/z3/schedule_adjacency.smt2)" = "unsat"
```

Eğer herhangi bir `assert` başarısız olursa derleme derhal kırılır; böylece bir kural değişikliği mevcut değişmezlerden birini bozduğunda daha Pull Request aşamasında yakalanır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste şunları başardık:
- Bütçe, SLA penceresi, zaman çakışmazlığı ve abonelik kotası kurallarını tek bir Z3 kısıt sisteminde birleştirdik.
- Tutarlılık (`sat`) ve değişmez ispatı (`unsat`) tekniklerini birlikte kullanarak aşırı veya eksik kısıtlama risklerini ortadan kaldırdık.
- Yarı açık zaman aralığı `[start, end)` kararını matematiksel olarak doğrulayıp Java domain politikasına aktardık.

**Sonraki Ders (Ders 9.3):** Sadece "geçerli mi, değil mi?" sorusunu sormakla kalmayıp, geçerli teklifler arasından en iyisini nasıl seçeceğimizi inceleyeceğiz: `z3.Optimize()` ile sert kısıtlar ve yumuşak hedefler altında çok kriterli teklif sıralaması ve Pareto-optimal eşleştirme.
