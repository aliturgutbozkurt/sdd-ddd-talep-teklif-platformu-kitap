# Ders 4.4: Domain Events, Domain Services ve Policy (Specification) Kalıpları

> **Hedef:** Tek bir Aggregate'in sınırlarına sığmayan iş kurallarını `Policy` (Specification) ve `DomainService` kalıplarıyla modellemek, modüller arası gevşek bağlı iletişim için geçmiş zamanlı ve değişmez `DomainEvent` sözleşmelerini tasarlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Taktiksel DDD'de her iş kuralı bir Aggregate'in içine sığmaz. Zorla bir Aggregate'in içine sıkıştırıldığında ya o Aggregate başka bir Aggregate'e doğrudan bağımlı hale gelir ya da tek sorumluluk ilkesi bozulur. `TeklifAkışı` platformunda bu durumun üç klasik örneği vardır:

1. **Teklif Uygunluk Kuralı (`ProposalEligibilityPolicy`):** Bir sağlayıcının bir talebe teklif verebilmesi için hem talebin `Published` ve süresi dolmamış olması, hem sağlayıcının kendi talebine teklif vermemesi, hem de aynı talebe aktif bir teklifinin bulunmaması gerekir. Bu karar tek başına ne `ServiceRequest`'e ne de `Proposal`'a aittir.
2. **Bütçe Uyumluluk Kuralı (`BudgetCompatibilitySpec`):** Teklif tutarının talep bütçe aralığına göre durumu (bütçe içi, toleranslı esnek üst sınır, bütçe dışı) zamanla iş birimi tarafından değiştirilebilecek bir **Specification** kuralıdır.
3. **Ödüllendirme Koordinasyonu (`AwardingDomainService`):** Bir teklif kazanan seçildiğinde hem `ServiceRequest.award(...)` hem `Proposal.accept(...)` çağrılmalı, ayrıca iki Aggregate'in aynı `TenantId` ve aynı `ServiceRequestId` üzerinde eşleştiği doğrulanmalıdır.

Bunun yanında, bir işlem tamamlandığında diğer Bounded Context'lerin (örneğin `notifications`, `audit`, `analytics`) haberdar olması için **Domain Events** kullanırız. İyi bir Domain Event dört kurala uyar:
- **Geçmiş zamanda adlandırılır** (`ProposalAccepted`, `ServiceRequestAwarded` — komut gibi `AcceptProposal` değil).
- **Değişmezdir** (Java `record`).
- **Minimum payload taşır** (kimlikler ve olay anındaki kritik değerler; tüm entity grafiği değil).
- **Yalnızca gerçekten olmuş olguları** temsil eder (işlem başarısızsa olay üretilmez).

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/contexts/proposals/policies-and-services.md` spesifikasyonu kuralları netleştirir:

```markdown
# Spec: Teklif Politikaları ve Ödüllendirme Domain Servisi

## 1. BudgetCompatibilitySpec
- `STRICT`: Teklif tutarı `budgetRange.min <= netPrice <= budgetRange.max`
  aralığında olmalıdır.
- `FLEXIBLE_10_PERCENT`: Teklif tutarı `budgetRange.max` değerini en fazla %10
  aşabilir (komisyonsuz net fiyat pazarlık payı).

## 2. ProposalEligibilityPolicy
Bir sağlayıcı şu koşulların TAMAMI sağlanıyorsa teklif verebilir:
- Talep durumu `Published` olmalı ve `deadline` dolmamış olmalı.
- `providerId` ile talebin `requesterId` değeri aynı olmamalı (kendi kendine teklif yasağı).
- Sağlayıcının aynı talep için halihazırda terminal olmayan (aktif) bir teklifi olmamalı.
- Teklif tutarı aktif `BudgetCompatibilitySpec` kuralından geçmeli.

## 3. AwardingDomainService
- `award(ServiceRequest request, Proposal proposal, Instant now)`:
  - İki Aggregate aynı `TenantId`'ye sahip olmalıdır (Multi-tenant izolasyon).
  - `proposal.serviceRequestId()`, `request.id()` ile eşleşmelidir.
  - `proposal.status()` terminal olmamalıdır.
  - Önce `request.award(proposal.id(), now)`, ardından `proposal.accept(now)` çağrılır.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Geçmiş Zamanlı ve Minimum Payload'lı Domain Event'ler

`com.teklifakisi.proposals.domain` paketindeki olaylar, Spring Modulith tarafından dinlenecek olan temiz sözleşmelerdir:

```java
package com.teklifakisi.proposals.domain;

import com.teklifakisi.shared.domain.*;
import java.time.Instant;
import java.util.UUID;

public record ProposalSubmitted(
    UUID eventId,
    Instant occurredAt,
    TenantId tenantId,
    ProposalId proposalId,
    ServiceRequestId serviceRequestId,
    ProviderId providerId,
    Money netPrice
) implements DomainEvent {}

public record ProposalAccepted(
    UUID eventId,
    Instant occurredAt,
    TenantId tenantId,
    ProposalId proposalId,
    ServiceRequestId serviceRequestId,
    ProviderId providerId,
    Money acceptedNetPrice
) implements DomainEvent {}
```

### 3.2. `BudgetCompatibilitySpec` (Specification Kalıbı)

Specification kalıbı iş kuralını birinci sınıf bir nesneye dönüştürür; böylece kural hem kod içinde okunabilir hem de strateji olarak değiştirilebilir olur:

```java
package com.teklifakisi.proposals.domain;

import com.teklifakisi.shared.domain.BudgetRange;
import com.teklifakisi.shared.domain.Money;
import java.util.Objects;

public sealed interface BudgetCompatibilitySpec {

    boolean isSatisfiedBy(BudgetRange budgetRange, Money proposedNetPrice);

    record Strict() implements BudgetCompatibilitySpec {
        @Override
        public boolean isSatisfiedBy(BudgetRange budgetRange, Money proposedNetPrice) {
            Objects.requireNonNull(budgetRange);
            Objects.requireNonNull(proposedNetPrice);
            return budgetRange.contains(proposedNetPrice);
        }
    }

    record FlexibleUpperBound(int tolerancePercent) implements BudgetCompatibilitySpec {
        public FlexibleUpperBound {
            if (tolerancePercent < 0 || tolerancePercent > 50) {
                throw new IllegalArgumentException("Tolerans yuzdesi 0 ile 50 arasinda olmalidir");
            }
        }

        @Override
        public boolean isSatisfiedBy(BudgetRange budgetRange, Money proposedNetPrice) {
            Objects.requireNonNull(budgetRange);
            Objects.requireNonNull(proposedNetPrice);
            if (!proposedNetPrice.currency().equals(budgetRange.max().currency())) {
                return false;
            }
            long maxAllowed = budgetRange.max().minorUnits()
                + (budgetRange.max().minorUnits() * tolerancePercent) / 100;
            return proposedNetPrice.minorUnits() >= budgetRange.min().minorUnits()
                && proposedNetPrice.minorUnits() <= maxAllowed;
        }
    }
}
```

### 3.3. `ProposalEligibilityPolicy`

Teklif verme uygunluğunu saf alan nesneleri üzerinde değerlendiren durumsuz (stateless) politika sınıfı:

```java
package com.teklifakisi.proposals.domain;

import com.teklifakisi.requests.domain.RequestStatus;
import com.teklifakisi.requests.domain.ServiceRequest;
import com.teklifakisi.shared.domain.Money;
import com.teklifakisi.shared.domain.ProviderId;
import java.time.Instant;
import java.util.Objects;

public final class ProposalEligibilityPolicy {

    private final BudgetCompatibilitySpec budgetSpec;

    public ProposalEligibilityPolicy(BudgetCompatibilitySpec budgetSpec) {
        this.budgetSpec = Objects.requireNonNull(budgetSpec);
    }

    public EligibilityResult evaluate(
        ServiceRequest request,
        ProviderId providerId,
        Money proposedNetPrice,
        boolean hasActiveProposalForRequest,
        Instant now
    ) {
        if (!(request.status() instanceof RequestStatus.Published)) {
            return EligibilityResult.denied("Talep yayinda degil");
        }
        if (request.deadline().isExpiredAt(now)) {
            return EligibilityResult.denied("Talebin son teklif tarihi gecmis");
        }
        if (request.requesterId().equals(providerId.value())) {
            return EligibilityResult.denied("Talep sahibi kendi talebine teklif veremez");
        }
        if (hasActiveProposalForRequest) {
            return EligibilityResult.denied("Bu talep icin zaten aktif bir teklifiniz var");
        }
        if (!budgetSpec.isSatisfiedBy(request.budgetRange(), proposedNetPrice)) {
            return EligibilityResult.denied("Teklif tutari talep butce politikasina uymuyor");
        }
        return EligibilityResult.allowed();
    }

    public record EligibilityResult(boolean eligible, String denialReason) {
        public static EligibilityResult allowed() {
            return new EligibilityResult(true, null);
        }

        public static EligibilityResult denied(String reason) {
            return new EligibilityResult(false, Objects.requireNonNull(reason));
        }
    }
}
```

### 3.4. `AwardingDomainService` (Çoklu-Aggregate Koordinasyonu)

`AwardingDomainService`, Spring `@Service` anotasyonu taşımayan saf bir Java sınıfıdır (Application katmanında bean olarak bağlanır). İki Aggregate arasındaki tutarlılık kurallarını doğrular ve her iki Aggregate'in kendi davranışlarını tetikler:

```java
package com.teklifakisi.proposals.domain;

import com.teklifakisi.requests.domain.ServiceRequest;
import java.time.Instant;
import java.util.Objects;

public final class AwardingDomainService {

    public void award(ServiceRequest request, Proposal proposal, Instant now) {
        Objects.requireNonNull(request, "request bos olamaz");
        Objects.requireNonNull(proposal, "proposal bos olamaz");
        Objects.requireNonNull(now, "now bos olamaz");

        if (!request.tenantId().equals(proposal.tenantId())) {
            throw new IllegalStateException("Farkli tenantlara ait talep ve teklif eslestirilemez");
        }
        if (!proposal.serviceRequestId().equals(request.id())) {
            throw new IllegalArgumentException("Teklif bu talebe ait degil");
        }
        if (proposal.status().isTerminal()) {
            throw new IllegalStateException("Terminal durumdaki teklif kazanan secilemez");
        }

        request.award(proposal.id(), now);
        proposal.accept(now);
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Politika ve Domain Service kurallarının her sınır koşulu, mock kullanmadan gerçek domain nesneleriyle test edilir:

```java
package com.teklifakisi.proposals.domain;

import com.teklifakisi.requests.domain.RequestStatus;
import com.teklifakisi.requests.domain.ServiceRequest;
import com.teklifakisi.shared.domain.*;
import org.junit.jupiter.api.Test;
import java.time.Instant;
import java.util.UUID;

import static org.assertj.core.api.Assertions.*;

class AwardingDomainServiceTest {

    private final Instant now = Instant.parse("2026-06-03T12:00:00Z");
    private final AwardingDomainService awardingService = new AwardingDomainService();

    @Test
    void odullendirme_hem_talebi_hem_teklifi_tutarli_gunceller() {
        var tenantId = TenantId.generate();
        var request = ServiceRequest.createDraft(
            tenantId, UUID.randomUUID(), "Mobil Uygulama Gelistirme", "iOS ve Android",
            new BudgetRange(Money.ofMajor(100_000, Money.TRY), Money.ofMajor(200_000, Money.TRY)),
            new Deadline(now.plusSeconds(86_400))
        );
        request.publish(now);

        var proposal = Proposal.submit(
            tenantId, request.id(), ProviderId.generate(),
            Money.ofMajor(150_000, Money.TRY), 30, "Net fiyat teklifi", now.plusSeconds(60)
        );

        awardingService.award(request, proposal, now.plusSeconds(3600));

        assertThat(request.status()).isInstanceOf(RequestStatus.Awarded.class);
        assertThat(proposal.status()).isInstanceOf(ProposalStatus.Accepted.class);
    }

    @Test
    void farkli_tenantlara_ait_talep_ve_teklif_odullendirilemez() {
        var request = ServiceRequest.createDraft(
            TenantId.generate(), UUID.randomUUID(), "ERP Entegrasyonu", "SAP baglantisi",
            new BudgetRange(Money.ofMajor(50_000, Money.TRY), Money.ofMajor(90_000, Money.TRY)),
            new Deadline(now.plusSeconds(86_400))
        );
        request.publish(now);

        var otherTenantProposal = Proposal.submit(
            TenantId.generate(), request.id(), ProviderId.generate(),
            Money.ofMajor(70_000, Money.TRY), 20, "Teklif", now.plusSeconds(60)
        );

        assertThatThrownBy(() -> awardingService.award(request, otherTenantProposal, now.plusSeconds(120)))
            .isInstanceOf(IllegalStateException.class)
            .hasMessageContaining("Farkli tenantlara ait");
    }
}
```

**Korkuluk:** `AwardingDomainService`'in veritabanı veya `Repository` bağımlılığı taşımaması, alan mantığının altyapıdan tamamen izole kalmasını sağlar. Application Service (`AwardProposalUseCase`), Aggregate'leri yükler, `AwardingDomainService.award(...)` çağrısını yapar, ikisini kaydeder ve toplanan `DomainEvent`'leri yayınlar.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste:
- `BudgetCompatibilitySpec` ile esnek ve test edilebilir Specification kalıbını kurduk.
- `ProposalEligibilityPolicy` ile çok faktörlü teklif uygunluk kararını merkezileştirdik.
- `AwardingDomainService` ile iki Aggregate arasındaki tenant ve kimlik bütünlüğünü koruduk.

Bölüm 4'ün son dersi olan **Ders 4.5**'te, tüm bu taktiksel DDD modelini **SDD döngüsü içinde Claude Code'a nasıl kodlattığımızı**, insan kod incelemesinde (Code Review) **Anemic Domain Model** tuzaklarını nasıl yakaladığımızı ve JUnit 5 + AssertJ doğrulama döngüsünü uçtan uca uygulayacağız.
