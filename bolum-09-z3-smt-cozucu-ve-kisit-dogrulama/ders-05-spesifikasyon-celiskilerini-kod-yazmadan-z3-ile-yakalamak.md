# Ders 9.5: Spesifikasyon Çelişkilerini Kod Yazmadan Önce Z3 ile Yakalamak

> **Hedef:** SDD (Spec-Driven Development) iş akışında Claude Code'u bir formal doğrulama ortağı gibi konumlandırarak Markdown iş kurallarını Z3 kısıtlarına çevirmek, çelişkili ürün kurallarını kod yazmadan önce Z3'ün `unsat_core()` mekanizmasıyla tespit etmek ve spesifikasyonu revize edip yeniden doğrulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Yazılım mühendisliğinde en pahalı hatalar, kodlama hatası değil **spesifikasyon çelişkileridir**. Bir ürün yöneticisi Pazartesi günü "Acil talepler 2 saat içinde otomatik kapansın" kuralını ekler; Çarşamba günü başka bir toplantıda "Kaliteli rekabet için her talep en az 3 teklif alana kadar en az 6 saat açık kalmalıdır" kuralı onaylanır. Bu iki cümle 15 sayfalık bir PRD veya ayrı Markdown dosyalarında durduğunda insan gözü çelişkiyi fark etmez. Geliştirici veya yapay zekâ ajanı bu çelişkili spesifikasyondan kod ürettiğinde ise ya gizli bir `if/else` önceliği uydurur ya da sistem üretimde kilitlenir.

**SDD + Z3 + `unsat_core` Yaklaşımı**, bu sorunu daha tek satır Java veya SQL kodu yazılmadan çözer. Z3'ün `assert_and_track(constraint, "RULE_ID")` özelliği, her iş kuralını kendi kimliğiyle etiketler. Eğer kurallar kümesi çelişkili (`unsat`) çıkarsa, `solver.unsat_core()` bize 50 kuralın tamamını değil, **çelişkiye neden olan en küçük kural alt kümesini** (ör. `['RULE_URGENT_2H', 'RULE_MIN_WAIT_6H']`) doğrudan gösterir.

Bu, Harness Engineering açısından paha biçilmezdir: Claude Code, bir spesifikasyonu koda dökmeden önce otomatik olarak Z3 doğrulama kancasını çalıştırır; `unsat_core` boş değilse kod yazmayı durdurur ve çelişki raporunu mühendise sunar.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Aşağıda TeklifAkışı'nda gerçekçi bir **çelişkili spesifikasyon taslağı** (`specs/requests/urgent-request-lifecycle-v1.md`) yer almaktadır:

```markdown
# Spesifikasyon (v1 - Taslak): Acil Talep Yaşam Döngüsü

## İş Kuralları
- **R1 (Açılış):** Talep açılış süresi pozitif olmalıdır (`durationHours > 0`).
- **R2 (Acil Kapanış):** `urgency == URGENT` olan bir talep en fazla 2 saat açık kalabilir
  (`durationHours <= 2`).
- **R3 (Minimum Rekabet Penceresi):** Her talep, en az 3 teklif toplanabilmesi için
  minimum 6 saat açık kalmak zorundadır (`durationHours >= 6`).
- **R4 (Teklif Geçerliliği):** Teklif geçerlilik süresi talep kapanışından en az
  12 saat sonra bitmelidir (`validUntilHours >= durationHours + 12`).
- **R5 (Toplam SLA Tavanı):** Acil taleplerde teklif geçerliliği açılıştan itibaren
  en fazla 10 saat içinde sonuçlanmalıdır (`validUntilHours <= 10`).
```

Görüldüğü gibi bu kısa taslakta bile **iki ayrı gizli çelişki** vardır:
1. `R2` (`duration <= 2`) ile `R3` (`duration >= 6`) doğrudan çelişir.
2. `R2` düzeltilse bile `R4` (`validUntil >= duration + 12`) ile `R5` (`validUntil <= 10`) çelişir!

### Claude Code Harness Etkileşimi (Spec Doğrulama İstemi)

`CLAUDE.md` içine eklediğimiz kural gereği, yeni bir spec yazıldığında Claude Code şu akışı uygular:

```markdown
### Harness Kuralı: Pre-Code Formal Spec Check
`specs/` altında herhangi bir iş kuralı dosyası eklendiğinde veya güncellendiğinde:
1. Her numaralandırılmış kuralı (`R1..Rn`) `formal/z3/spec_audit.py` içinde
   `assert_and_track(expr, "R_ID")` ile modelle.
2. `sat` değilse `unsat_core()` çıktısını raporla ve **Java kodu yazma**.
3. Çelişki ancak ürün sahibiyle spesifikasyon güncellenip Z3 `sat` döndükten sonra
   implementasyon aşamasına geçilebilir.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 3.1: Çelişkileri `unsat_core()` ile Yakalayan Z3 Denetim Betiği

`formal/z3/spec_contradiction_audit.py` dosyasını oluşturalım:

```python
from z3 import Solver, Int, Bool, Implies, sat, unsat

def audit_urgent_request_spec_v1():
    s = Solver()
    # unsat_core üretimi için tracking açık olmalı
    s.set(unsat_core=True)

    is_urgent = Bool("is_urgent")
    duration_h = Int("duration_hours")
    valid_until_h = Int("valid_until_hours")

    # Test senaryosu: Acil bir talebin var olabildiğini kanıtlamak istiyoruz
    s.assert_and_track(is_urgent == True, "SCENARIO_URGENT_EXISTS")

    # Spesifikasyon v1 kuralları
    s.assert_and_track(duration_h > 0, "R1_POSITIVE_DURATION")
    s.assert_and_track(Implies(is_urgent, duration_h <= 2), "R2_URGENT_MAX_2H")
    s.assert_and_track(duration_h >= 6, "R3_MIN_COMPETITION_6H")
    s.assert_and_track(valid_until_h >= duration_h + 12, "R4_VALIDITY_PLUS_12H")
    s.assert_and_track(Implies(is_urgent, valid_until_h <= 10), "R5_URGENT_SLA_MAX_10H")

    result = s.check()
    print(f"[v1 Denetim Sonucu]: {result}")
    if result == unsat:
        core = [str(c) for c in s.unsat_core()]
        print(f"[v1 Çelişki Çekirdeği (unsat_core)]: {core}")
        return False
    return True

def audit_urgent_request_spec_v2():
    """
    Revize Edilmiş Spesifikasyon (v2):
    - R3 güncellendi: Minimum 6 saat kuralı YALNIZCA standart (!is_urgent) talepler içindir.
    - R4 güncellendi: Acil taleplerde teklif geçerliliği kapanış + 4 saat, standartta + 12 saattir.
    """
    s = Solver()
    s.set(unsat_core=True)

    is_urgent = Bool("is_urgent")
    duration_h = Int("duration_hours")
    valid_until_h = Int("valid_until_hours")

    # 1. Acil talep için tutarlılık kontrolü
    s.push()
    s.assert_and_track(is_urgent == True, "SCENARIO_URGENT")
    s.assert_and_track(duration_h > 0, "R1_POSITIVE_DURATION")
    s.assert_and_track(Implies(is_urgent, duration_h <= 2), "R2_URGENT_MAX_2H")
    s.assert_and_track(Implies(is_urgent == False, duration_h >= 6), "R3_STANDARD_MIN_6H")
    s.assert_and_track(
        Implies(is_urgent, valid_until_h >= duration_h + 4), "R4A_URGENT_VALIDITY_4H"
    )
    s.assert_and_track(
        Implies(is_urgent == False, valid_until_h >= duration_h + 12), "R4B_STD_VALIDITY_12H"
    )
    s.assert_and_track(Implies(is_urgent, valid_until_h <= 10), "R5_URGENT_SLA_MAX_10H")

    res_urgent = s.check()
    assert res_urgent == sat, f"v2 Acil senaryo hala çelişkili: {s.unsat_core()}"
    print(f"[v2 Acil Talep]: {res_urgent} -> Örnek Model: {s.model()}")
    s.pop()

    # 2. Standart talep için de tutarlılık kontrolü
    s.push()
    s.assert_and_track(is_urgent == False, "SCENARIO_STANDARD")
    s.assert_and_track(duration_h > 0, "R1_POSITIVE_DURATION")
    s.assert_and_track(Implies(is_urgent == False, duration_h >= 6), "R3_STANDARD_MIN_6H")
    s.assert_and_track(
        Implies(is_urgent == False, valid_until_h >= duration_h + 12), "R4B_STD_VALIDITY_12H"
    )
    res_std = s.check()
    assert res_std == sat, f"v2 Standart senaryo çelişkili: {s.unsat_core()}"
    print(f"[v2 Standart Talep]: {res_std} -> Örnek Model: {s.model()}")
    s.pop()

if __name__ == "__main__":
    audit_urgent_request_spec_v1()
    audit_urgent_request_spec_v2()
```

### Adım 3.2: Düzeltilmiş Spesifikasyonun Java 25 Domain Koduna Yansıması

Z3 `v2` spesifikasyonu için hem acil hem standart senaryolarda `sat` verdikten sonra `com.teklifakisi.request.domain.RequestUrgencyPolicy` sınıfını güvenle implemente ederiz:

```java
package com.teklifakisi.request.domain;

import java.time.Duration;

public final class RequestUrgencyPolicy {

    public enum Urgency { STANDARD, URGENT }

    public void validateLifecycle(Urgency urgency, Duration openDuration, Duration proposalValidityAfterOpen) {
        if (openDuration.isNegative() || openDuration.isZero()) {
            throw new IllegalArgumentException("R1: Talep açık süresi pozitif olmalıdır.");
        }
        if (urgency == Urgency.URGENT) {
            if (openDuration.toHours() > 2) {
                throw new IllegalArgumentException("R2: Acil talepler en fazla 2 saat açık kalabilir.");
            }
            if (proposalValidityAfterOpen.compareTo(openDuration.plusHours(4)) < 0) {
                throw new IllegalArgumentException("R4A: Acil teklif geçerliliği kapanıştan en az 4 saat sonra bitmelidir.");
            }
            if (proposalValidityAfterOpen.toHours() > 10) {
                throw new IllegalArgumentException("R5: Acil talep toplam SLA tavanı 10 saati aşamaz.");
            }
        } else {
            if (openDuration.toHours() < 6) {
                throw new IllegalArgumentException("R3: Standart talepler en az 6 saat açık kalmalıdır.");
            }
            if (proposalValidityAfterOpen.compareTo(openDuration.plusHours(12)) < 0) {
                throw new IllegalArgumentException("R4B: Standart teklif geçerliliği kapanıştan en az 12 saat sonra bitmelidir.");
            }
        }
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Betiği çalıştırdığımızda Z3'ün önce `v1` çelişkisini yakaladığını, ardından `v2` düzeltmesini onayladığını görürüz:

```bash
python3 formal/z3/spec_contradiction_audit.py
```

Beklenen çıktı:

```text
[v1 Denetim Sonucu]: unsat
[v1 Çelişki Çekirdeği (unsat_core)]: ['SCENARIO_URGENT_EXISTS', 'R2_URGENT_MAX_2H', 'R3_MIN_COMPETITION_6H']
[v2 Acil Talep]: sat -> Örnek Model: [duration_hours = 1, valid_until_hours = 5, is_urgent = True]
[v2 Standart Talep]: sat -> Örnek Model: [duration_hours = 6, valid_until_hours = 18, is_urgent = False]
```

**CI/CD Kuralı:** `specs/` klasöründe değişiklik yapılan her Pull Request'te GitHub Actions `formal-z3-audit` işi otomatik tetiklenir. Eğer bir spesifikasyon `unsat` üretirse PR birleştirilemez ve `unsat_core` listesi doğrudan PR yorumuna yazılır. Böylece çelişkili ürün gereksinimleri daha kodlama aşamasına geçmeden temizlenir.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste ve Bölüm 9 boyunca şunları tamamladık:
- SMT ve Z3 temellerinden başlayarak TeklifAkışı'nın bütçe, SLA, zaman çakışması ve abonelik kota kurallarını matematiksel olarak doğruladık.
- `z3.Optimize()` ile çok kriterli ve Pareto-optimal teklif sıralamasını açıklanabilir karar etiketleriyle kurduk.
- Z3 Java bağlayıcısı ve `jqwik` ile Java 25 kodunu Z3 oracle'ına karşı sınır değerleriyle test ettik.
- `unsat_core()` ile çelişkili spesifikasyonları kod yazmadan önce yakalayan bir SDD korkuluğu oluşturduk.

**Sonraki Bölüm (Bölüm 10 - Lean 4 ile Teorem İspatı):** Z3, sınırlı teorilerde son derece hızlı ve otomatik bir karar vericidir (*automated reasoning*). Bölüm 10'da ise bir adım daha derine inerek **Lean 4** ile sonsuz durum uzaylarında ve tümevarımsal (*inductive*) veri yapılarında kritik finansal ve komisyonsuz mahsuplaşma kurallarının matematiksel teorem ispatlarını (*interactive theorem proving*) yapacağız.
