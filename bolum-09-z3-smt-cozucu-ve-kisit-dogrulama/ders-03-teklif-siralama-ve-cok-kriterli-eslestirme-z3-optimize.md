# Ders 9.3: Teklif Sıralama, Puanlama ve Çok Kriterli Eşleştirme Optimizasyonu (Z3 Optimize)

> **Hedef:** `z3.Optimize()` motorunu kullanarak TeklifAkışı'nda sert kısıtları (bütçe, bölge, lisans doğrulaması) ihlal etmeden fiyat, yanıt süresi, itibar skoru ve teslimat günü gibi yumuşak hedefler üzerinden en uygun teklifi seçmek ve talep sahibine açıklanabilir (*explainable*) bir karar çıktısı üretmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir talep sahibi TeklifAkışı'nda bir hizmet talebi açtığında, kısa sürede 5 ila 20 arasında teklif alabilir. Yalnızca "en ucuz teklifi en üstte göster" yaklaşımı, hizmet sektöründe kaliteyi düşüren bir dip yarışına (*race to the bottom*) yol açar. Öte yandan karmaşık ve kara kutu (*black-box*) bir sıralama algoritması hem talep sahibinin güvenini zedeler hem de komisyonsuz platformun "şeffaf eşleştirme" vaadine aykırı düşer.

Bu problem, yöneylem araştırması ve kısıt programlamada **Çok Kriterli Optimizasyon (Multi-Criteria Optimization)** ve **MaxSMT** olarak bilinir. Z3'ün `Optimize()` sınıfı, standart `Solver()` yeteneklerine üç kritik özellik ekler:

1. **Sert Kısıtlar (`add`):** Kesinlikle sağlanması gereken kurallar (ör. uzman doğrulanmış olmalı, teklif bütçe aralığında olmalı, hizmet bölgesi eşleşmeli).
2. **Yumuşak Kısıtlar (`add_soft`):** Sağlanırsa ödül/ağırlık kazandıran veya sağlanmazsa ceza yazan tercihler (ör. "yanıt süresi 60 dakikanın altındaysa +15 puan").
3. **Amaç Fonksiyonları (`minimize` / `maximize`):** Doğrudan bir maliyet veya fayda fonksiyonunu en iyileme. Z3 ayrıca **Pareto** modunu (`set(priority='pareto')`) destekleyerek bir kriteri iyileştirirken diğerini kötüleştirmeyen (*non-dominated*) tüm optimal adayları sıralı biçimde üretebilir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/matching/multi-criteria-ranking.md` spesifikasyonumuzda eşleştirme politikasını şu şekilde tanımlıyoruz:

```markdown
# Spesifikasyon: Çok Kriterli Teklif Sıralama ve Pareto Seçimi

## Sert Kısıtlar (Elenme Kuralları)
- **HARD-01:** Uzmanın lisans/diploma doğrulaması `VERIFIED` olmalıdır.
- **HARD-02:** Teklif tutarı, talebin `[minBudget, maxBudget]` aralığında olmalıdır.
- **HARD-03:** Hizmet uzaktan değilse, uzmanın hizmet bölgesi talep bölgesiyle eşleşmelidir.

## Yumuşak Hedefler (Optimizasyon Kriterleri)
1. **Fiyat Rekabetçiliği (Minimize):** `offer_amount` düşük olması tercih edilir.
2. **Yanıt Hızı (Minimize):** `response_minutes` düşük olması tercih edilir.
3. **İtibar Skoru (Maximize):** `reputation_x10` (0..50 arası, ör. 4.8 puan = 48) yüksek olmalıdır.
4. **Teslimat / Başlangıç Süresi (Minimize):** `delivery_days` düşük olmalıdır.

## Açıklanabilirlik Gereksinimi
Her önerilen teklif için kullanıcıya hangi kriterlerden puan aldığı ve neden Pareto-optimal
kümede yer aldığı insan tarafından okunabilir gerekçelerle (`DecisionExplanation`) sunulmalıdır.
```

Mimari karar olarak, puanlamada kayan noktalı sayı yerine tamsayı ölçekleme (`reputation_x10`, `price_ratio_bps` — baz puan, 10.000 = %100) kullanıyoruz. Bu sayede Z3 deterministik sonuç üretir ve Java tarafında `BigDecimal` yuvarlama farklılıkları yaşanmaz.

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 3.1: `z3.Optimize()` ile Ağırlıklı ve Pareto-Optimal Teklif Seçimi

`formal/z3/proposal_ranking_optimize.py` dosyasını yazalım. Bu betik, gelen aday teklifler arasından önce sert kısıtları sağlayanları filtreler, ardından hem ağırlıklı en iyi teklifi hem de **Pareto-optimal** teklif cephesini (*Pareto frontier*) hesaplar:

```python
from dataclasses import dataclass
from z3 import Optimize, Int, Bool, Or, And, If, sat

@dataclass(frozen=True)
class ProposalCandidate:
    proposal_id: str
    provider_name: str
    amount_minor: int        # Kuruş cinsinden teklif tutarı
    response_minutes: int    # Talebe yanıt süresi (dakika)
    reputation_x10: int      # 0..50 (ör. 49 = 4.9 yıldız)
    delivery_days: int       # Hizmet başlangıç/teslimat günü
    verified: bool           # Diploma/lisans doğrulaması
    region_match: bool       # Bölge veya online uyumluluğu

def rank_proposals_pareto(
    candidates: list[ProposalCandidate],
    min_budget: int,
    max_budget: int
):
    opt = Optimize()
    opt.set(priority="pareto")

    # Her aday için ikili seçim değişkeni: x_i == 1 ise i. teklif seçilir
    selected = [Int(f"sel_{c.proposal_id}") for c in candidates]
    for x in selected:
        opt.add(Or(x == 0, x == 1))

    # Tam olarak 1 teklif seçilecek
    opt.add(sum(selected) == 1)

    # Sert kısıtlar: Uygun olmayan adaylar seçilemez (sel_i == 0)
    for x, c in zip(selected, candidates):
        eligible = (
            c.verified
            and c.region_match
            and (min_budget <= c.amount_minor <= max_budget)
        )
        if not eligible:
            opt.add(x == 0)

    # Seçilen teklifin metrikleri
    chosen_amount = sum(x * c.amount_minor for x, c in zip(selected, candidates))
    chosen_response = sum(x * c.response_minutes for x, c in zip(selected, candidates))
    chosen_reputation = sum(x * c.reputation_x10 for x, c in zip(selected, candidates))
    chosen_delivery = sum(x * c.delivery_days for x, c in zip(selected, candidates))

    # Çok kriterli hedefler
    opt.minimize(chosen_amount)
    opt.minimize(chosen_response)
    opt.maximize(chosen_reputation)
    opt.minimize(chosen_delivery)

    pareto_results = []
    while opt.check() == sat:
        model = opt.model()
        for x, c in zip(selected, candidates):
            if model[x].as_long() == 1:
                pareto_results.append(c)
                break
    return pareto_results

def select_weighted_best_with_explanation(
    candidates: list[ProposalCandidate],
    min_budget: int,
    max_budget: int
):
    opt = Optimize()
    selected = [Int(f"w_{c.proposal_id}") for c in candidates]
    for x in selected:
        opt.add(Or(x == 0, x == 1))
    opt.add(sum(selected) == 1)

    for x, c in zip(selected, candidates):
        if not (c.verified and c.region_match and min_budget <= c.amount_minor <= max_budget):
            opt.add(x == 0)

    # Yumuşak kısıtlar (MaxSMT) - Açıklanabilir rozet ve puanlama
    for x, c in zip(selected, candidates):
        if c.amount_minor <= (min_budget + max_budget) // 2:
            opt.add_soft(x == 1, weight=30, id="budget_friendly")
        if c.response_minutes <= 60:
            opt.add_soft(x == 1, weight=25, id="fast_response")
        if c.reputation_x10 >= 47:
            opt.add_soft(x == 1, weight=30, id="top_rated")
        if c.delivery_days <= 3:
            opt.add_soft(x == 1, weight=15, id="quick_delivery")

    if opt.check() != sat:
        return None, []

    model = opt.model()
    for x, c in zip(selected, candidates):
        if model[x].as_long() == 1:
            reasons = []
            if c.amount_minor <= (min_budget + max_budget) // 2:
                reasons.append("Bütçe dostu (+30)")
            if c.response_minutes <= 60:
                reasons.append("Hızlı yanıt <= 60 dk (+25)")
            if c.reputation_x10 >= 47:
                reasons.append("Yüksek itibar >= 4.7 (+30)")
            if c.delivery_days <= 3:
                reasons.append("Hızlı başlangıç <= 3 gün (+15)")
            return c, reasons
    return None, []

if __name__ == "__main__":
    sample = [
        ProposalCandidate("P-101", "Uzman A", 150_000, 45, 49, 2, True, True),
        ProposalCandidate("P-102", "Uzman B", 120_000, 180, 44, 5, True, True),
        ProposalCandidate("P-103", "Uzman C", 160_000, 90, 45, 4, True, True),   # P-101 tarafından domine edilir
        ProposalCandidate("P-104", "Uzman D", 110_000, 20, 50, 1, False, True),  # Doğrulanmamış -> Elendi!
    ]
    pareto = rank_proposals_pareto(sample, 100_000, 200_000)
    print("Pareto-Optimal Teklifler:", [p.proposal_id for p in pareto])

    best, reasons = select_weighted_best_with_explanation(sample, 100_000, 200_000)
    print(f"Önerilen En İyi Teklif: {best.proposal_id} ({best.provider_name}) -> {', '.join(reasons)}")
```

Bu örnekte dikkat çekici iki sonuç ortaya çıkar:
- **P-104**, fiyat, hız ve puan açısından en iyi değerlere sahip olsa da `verified=False` olduğu için sert kısıt tarafından kesin olarak elenir.
- **P-103**, her dört kriterde de **P-101**'den daha kötü olduğu için (*dominated*) Pareto cephesine giremez.
- **P-101** ve **P-102**, biri kalite/hız diğeri fiyat avantajı sunduğu için birlikte Pareto-optimal kümede yer alır.

## 4. Doğrulama, Test ve Korkuluklar

Optimizasyon motorunun ürettiği kararların açıklanabilir ve denetlenebilir kalması için Java tarafında `RankingDecisionAudit` kaydını tutarız:

```java
package com.teklifakisi.matching.domain;

import java.util.List;
import java.util.UUID;

public record RankedProposalDecision(
        UUID proposalId,
        boolean paretoOptimal,
        int weightedScore,
        List<String> explanationTags
) {
    public RankedProposalDecision {
        if (weightedScore < 0 || weightedScore > 100) {
            throw new IllegalArgumentException("Ağırlıklı skor 0-100 aralığında olmalıdır.");
        }
        explanationTags = List.copyOf(explanationTags);
    }
}
```

Doğrulama testi olarak Z3 betiğini çalıştırıp beklenen deterministik özellikleri doğrularız:

```bash
python3 formal/z3/proposal_ranking_optimize.py
```

Beklenen çıktı:

```text
Pareto-Optimal Teklifler: ['P-101', 'P-102']
Önerilen En İyi Teklif: P-101 (Uzman A) -> Bütçe dostu (+30), Hızlı yanıt <= 60 dk (+25), Yüksek itibar >= 4.7 (+30), Hızlı başlangıç <= 3 gün (+15)
```

Korkuluk kuralı: Bir teklifin `verified == false` veya bütçe dışı olduğu halde `pareto_results` veya `best` içine girmesi mümkün değildir. Bunu regresyon testinde `assert "P-104" not in [p.proposal_id for p in pareto]` ve `assert "P-103" not in [p.proposal_id for p in pareto]` ile sabitleriz.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste şunları tamamladık:
- `z3.Optimize()` ile sert kısıtlar (`add`), yumuşak kısıtlar (`add_soft`) ve çok kriterli amaç fonksiyonlarını (`minimize` / `maximize`) modelledik.
- `priority="pareto"` ayarıyla domine edilen teklifleri eleyip talep sahibine yalnızca anlamlı ödünleşimler (*trade-offs*) sunan Pareto cephesini çıkardık.
- MaxSMT ağırlıkları üzerinden şeffaf ve açıklanabilir karar etiketleri (`explanationTags`) ürettik.

**Sonraki Ders (Ders 9.4):** Python betiklerinden çıkıp doğrudan Java 25 dünyasına geçeceğiz: `com.microsoft.z3.Context` kullanarak Z3'ü Java projesine entegre edecek ve Z3'ün ürettiği sınır değer modellerini `jqwik` özellik tabanlı testlerine (*property-based testing*) besleyeceğiz.
