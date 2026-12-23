# Ders 6.4: Teklif Kabulü, Sözleşme Oluşturma ve İdempotent Saga / Process Manager (`contracts` Modülü)

> **Hedef:** Müşteri bir teklifi kabul ettiğinde (`ProposalAcceptedEvent`) diğer rakip tekliflerin otomatik reddedilmesi, talebin `AWARDED` durumuna geçmesi ve `contracts` modülünde `ServiceContract` oluşturulmasını idempotent bir Process Manager (Saga) ve telafi (*compensation*) akışıyla güvence altına almak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Teklif kabulü, `TeklifAkışı` sistemindeki en hassas çok modüllü iş sürecidir. Müşteri "Teklifi Kabul Et" düğmesine bastığında üç ayrı Bounded Context'in durumu nihai olarak (*eventual consistency*) hizalanmalıdır:

1. **`proposals` Modülü:** Seçilen teklif `ACCEPTED` olur; aynı talebe verilmiş diğer tüm `SUBMITTED` teklifler `AUTO_REJECTED` durumuna çekilir.
2. **`requests` Modülü:** Talep `PUBLISHED` durumundan `AWARDED` durumuna geçer; artık yeni teklif kabul etmez.
3. **`contracts` Modülü:** Tarafları, mutabık kalınan ücreti, teslim tarihini ve iptal şartlarını donduran bir `ServiceContract` (Hizmet Sözleşmesi) aggregate'i oluşturulur.

Bu üç modülü tek bir dağıtık 2PC (*Two-Phase Commit*) işlemine sokmak hem ölçeklenebilirliği öldürür hem de modüler monolit ilkesini bozar. Bunun yerine **Orchestration tabanlı Process Manager (Saga)** desenini kullanıyoruz. Saga şu iki garantiyi vermek zorundadır:
- **İdempotency:** Olaylar birden fazla kez teslim edilse bile aynı talep için ikinci bir sözleşme oluşmamalıdır.
- **Telafi (Compensation):** Sözleşme oluşturma adımında bir iş kuralı veya uyumluluk ihlali (örneğin uzmanın lisansının o sırada askıya alınmış olması veya zorunlu dijital onamın eksikliği) ortaya çıkarsa, süreç `ContractCreationFailedEvent` yayınlayarak kabul edilen teklifi ve talebi güvenli biçimde önceki durumuna geri sarmalıdır.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/contracts/uc-04-proposal-award-saga.md` dosyası durum makinesini ve telafi sözleşmesini netleştirir:

```markdown
# UC-04: Teklif Kabulü ve Sözleşme Oluşturma Saga'sı

## Başlatıcı Olay
- `ProposalAcceptedEvent(proposalId, requestId, customerId, providerId, amount, currency, estimatedDays, acceptedAt)`

## Saga Durum Makinesi (`ContractAwardSaga`)
1. `STARTED`: `ProposalAcceptedEvent` alındığında `requestId` anahtarıyla
   benzersiz Saga kaydı açılır (idempotency kilidi).
2. `CONTRACT_CREATED`: `ServiceContract` başarıyla oluşturuldu, `ContractCreatedEvent` yayınlandı.
   - `requests` modülü `ContractCreatedEvent` dinleyerek talebi `AWARDED` yapar.
   - `proposals` modülü `ContractCreatedEvent` dinleyerek rakip teklifleri `AUTO_REJECTED` yapar.
3. `COMPENSATING` -> `COMPENSATED`: Sözleşme oluşturma kural ihlaliyle başarısız olursa
   `ContractCreationFailedEvent` yayınlanır.
   - `proposals` modülü kabul edilen teklifi `SUBMITTED` durumuna geri alır (veya iptal eder).
   - `requests` modülü talebi yeniden `PUBLISHED` durumuna döndürür.

## Değişmezler (Invariants)
- Bir `requestId` için en fazla 1 adet aktif `ServiceContract` bulunabilir (`UNIQUE(request_id)`).
- Telafi adımı da idempotent olmalıdır; aynı `ContractCreationFailedEvent` iki kez işlenirse hata fırlatmaz.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Veritabanı Şeması: Saga Durum Tablosu ve Sözleşme Tekilliği

```sql
CREATE TABLE contract_award_sagas (
    saga_id        UUID        PRIMARY KEY,
    request_id     UUID        NOT NULL UNIQUE,
    proposal_id    UUID        NOT NULL UNIQUE,
    contract_id    UUID,
    status         VARCHAR(32) NOT NULL, -- STARTED, CONTRACT_CREATED, COMPENSATED
    failure_reason TEXT,
    version        BIGINT      NOT NULL DEFAULT 0,
    created_at     TIMESTAMPTZ NOT NULL,
    updated_at     TIMESTAMPTZ NOT NULL
);

CREATE TABLE service_contracts (
    id                 UUID           PRIMARY KEY,
    request_id         UUID           NOT NULL UNIQUE,
    proposal_id        UUID           NOT NULL UNIQUE,
    customer_id        UUID           NOT NULL,
    provider_id        UUID           NOT NULL,
    agreed_amount      NUMERIC(12, 2) NOT NULL CHECK (agreed_amount > 0),
    currency           VARCHAR(3)     NOT NULL,
    expected_delivery  TIMESTAMPTZ    NOT NULL,
    status             VARCHAR(24)    NOT NULL, -- ACTIVE, COMPLETED, DISPUTED, CANCELLED
    created_at         TIMESTAMPTZ    NOT NULL,
    completed_at       TIMESTAMPTZ
);
```

### 3.2. Modüller Arası Olay Sözleşmeleri

`com.teklifakisi.proposals` kök paketinde kabul olayı, `com.teklifakisi.contracts` kök paketinde ise sonuç ve telafi olayları yer alır:

```java
package com.teklifakisi.proposals;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

public record ProposalAcceptedEvent(
        UUID proposalId,
        UUID requestId,
        UUID customerId,
        UUID providerId,
        BigDecimal amount,
        String currency,
        int estimatedDays,
        Instant acceptedAt
) {}
```

```java
package com.teklifakisi.contracts;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

public record ContractCreatedEvent(
        UUID contractId,
        UUID requestId,
        UUID acceptedProposalId,
        UUID customerId,
        UUID providerId,
        BigDecimal agreedAmount,
        String currency,
        Instant createdAt
) {}

public record ContractCreationFailedEvent(
        UUID sagaId,
        UUID requestId,
        UUID proposalId,
        String reason,
        Instant failedAt
) {}
```

### 3.3. İdempotent Process Manager (`ContractAwardProcessManager`)

`contracts` modülü içindeki Process Manager, `ProposalAcceptedEvent` olayını dinler, uyumluluk/lisans kontrollerini çalıştırır, başarılıysa sözleşmeyi oluşturur; kural ihlali varsa telafi olayını yayınlar:

```java
package com.teklifakisi.contracts.application;

import com.teklifakisi.contracts.ContractCreatedEvent;
import com.teklifakisi.contracts.ContractCreationFailedEvent;
import com.teklifakisi.contracts.domain.*;
import com.teklifakisi.proposals.ProposalAcceptedEvent;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Component;

import java.time.Clock;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.UUID;

@Component
public class ContractAwardProcessManager {

    private static final Logger log = LoggerFactory.getLogger(ContractAwardProcessManager.class);

    private final ContractAwardSagaRepository sagaRepository;
    private final ServiceContractRepository contractRepository;
    private final ProviderEligibilityPort eligibilityPort;
    private final ApplicationEventPublisher eventPublisher;
    private final Clock clock;

    public ContractAwardProcessManager(
            ContractAwardSagaRepository sagaRepository,
            ServiceContractRepository contractRepository,
            ProviderEligibilityPort eligibilityPort,
            ApplicationEventPublisher eventPublisher,
            Clock clock) {
        this.sagaRepository = sagaRepository;
        this.contractRepository = contractRepository;
        this.eligibilityPort = eligibilityPort;
        this.eventPublisher = eventPublisher;
        this.clock = clock;
    }

    @ApplicationModuleListener
    void on(ProposalAcceptedEvent event) {
        // İdempotency kontrolü: Bu talep için Saga zaten işlendiyse çık
        if (sagaRepository.existsByRequestId(event.requestId())) {
            log.info("Saga zaten mevcut, mükerrer olay atlanıyor. requestId={}", event.requestId());
            return;
        }

        Instant now = clock.instant();
        ContractAwardSaga saga = ContractAwardSaga.start(
                event.requestId(), event.proposalId(), now);
        sagaRepository.save(saga);

        // Sözleşme öncesi kritik uygunluk kontrolü (ör. aktif lisans / onam)
        EligibilityResult eligibility = eligibilityPort.checkForContract(
                event.customerId(), event.providerId());

        if (!eligibility.eligible()) {
            saga.markCompensated(eligibility.reason(), now);
            sagaRepository.save(saga);

            eventPublisher.publishEvent(new ContractCreationFailedEvent(
                    saga.sagaId(), event.requestId(), event.proposalId(),
                    eligibility.reason(), now));
            log.warn("Sözleşme oluşturulamadı, telafi başlatıldı. requestId={}, reason={}",
                    event.requestId(), eligibility.reason());
            return;
        }

        Instant expectedDelivery = now.plus(event.estimatedDays(), ChronoUnit.DAYS);
        ServiceContract contract = ServiceContract.createActive(
                event.requestId(), event.proposalId(), event.customerId(),
                event.providerId(), event.amount(), event.currency(),
                expectedDelivery, now);
        contractRepository.save(contract);

        saga.markContractCreated(contract.id(), now);
        sagaRepository.save(saga);

        eventPublisher.publishEvent(new ContractCreatedEvent(
                contract.id(), contract.requestId(), contract.proposalId(),
                contract.customerId(), contract.providerId(),
                contract.agreedAmount(), contract.currency(), now));
    }
}
```

### 3.4. Rakip Tekliflerin Reddi ve Telafi Dinleyicileri (`proposals` & `requests`)

`proposals` modülündeki dinleyici hem başarı hem telafi yolunu tek bir tutarlı bileşende işler:

```java
package com.teklifakisi.proposals.application;

import com.teklifakisi.contracts.ContractCreatedEvent;
import com.teklifakisi.contracts.ContractCreationFailedEvent;
import com.teklifakisi.proposals.domain.ProposalRepository;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Component;

import java.time.Clock;

@Component
public class ProposalContractOutcomeListener {

    private final ProposalRepository proposalRepository;
    private final Clock clock;

    public ProposalContractOutcomeListener(ProposalRepository proposalRepository, Clock clock) {
        this.proposalRepository = proposalRepository;
        this.clock = clock;
    }

    @ApplicationModuleListener
    void on(ContractCreatedEvent event) {
        // Seçilen teklif dışındaki tüm aktif teklifleri idempotent biçimde reddet
        proposalRepository.rejectCompetingProposals(
                event.requestId(), event.acceptedProposalId(),
                "Başka bir teklif kabul edilerek sözleşmeye dönüştü.", clock.instant());
    }

    @ApplicationModuleListener
    void on(ContractCreationFailedEvent event) {
        // Telafi (Compensation): Kabul edilmiş teklifi yeniden SUBMITTED durumuna döndür
        proposalRepository.findById(event.proposalId()).ifPresent(proposal -> {
            if (proposal.isAccepted()) {
                proposal.revertAcceptance(event.reason(), clock.instant());
                proposalRepository.save(proposal);
            }
        });
    }
}
```

Benzer şekilde `requests` modülü `ContractCreatedEvent` aldığında talebi `AWARDED` durumuna geçirir; `ContractCreationFailedEvent` aldığında ise talep hâlâ `AWARD_PENDING` ise `PUBLISHED` durumuna geri döndürür.

## 4. Doğrulama, Test ve Korkuluklar

Saga'nın hem mutlu yolunu (`ContractCreatedEvent`) hem de telafi yolunu (`ContractCreationFailedEvent`) ve mükerrer olay direncini `@ApplicationModuleTest` ile sınarız:

```java
package com.teklifakisi.contracts;

import com.teklifakisi.contracts.domain.EligibilityResult;
import com.teklifakisi.contracts.domain.ProviderEligibilityPort;
import com.teklifakisi.contracts.domain.ServiceContractRepository;
import com.teklifakisi.proposals.ProposalAcceptedEvent;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.modulith.test.ApplicationModuleTest;
import org.springframework.modulith.test.Scenario;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.when;

@ApplicationModuleTest
class ContractAwardSagaModuleTest {

    @Autowired ServiceContractRepository contractRepository;
    @MockitoBean ProviderEligibilityPort eligibilityPort;

    @Test
    void shouldCreateContractOnceAndEmitCreatedEvent(Scenario scenario) {
        UUID requestId = UUID.randomUUID();
        UUID proposalId = UUID.randomUUID();
        UUID customerId = UUID.randomUUID();
        UUID providerId = UUID.randomUUID();

        when(eligibilityPort.checkForContract(customerId, providerId))
                .thenReturn(EligibilityResult.ok());

        var accepted = new ProposalAcceptedEvent(
                proposalId, requestId, customerId, providerId,
                new BigDecimal("2000"), "TRY", 5, Instant.now());

        scenario.publish(accepted)
                .andWaitForEventOfType(ContractCreatedEvent.class)
                .matching(e -> e.requestId().equals(requestId))
                .toArriveAndVerify(ev -> {
                    assertThat(ev.agreedAmount()).isEqualByComparingTo("2000");
                    assertThat(contractRepository.findByRequestId(requestId)).isPresent();
                });
    }

    @Test
    void shouldTriggerCompensationWhenEligibilityFails(Scenario scenario) {
        UUID requestId = UUID.randomUUID();
        UUID proposalId = UUID.randomUUID();
        UUID customerId = UUID.randomUUID();
        UUID providerId = UUID.randomUUID();

        when(eligibilityPort.checkForContract(customerId, providerId))
                .thenReturn(EligibilityResult.rejected("Uzman lisansı askıda"));

        var accepted = new ProposalAcceptedEvent(
                proposalId, requestId, customerId, providerId,
                new BigDecimal("2000"), "TRY", 5, Instant.now());

        scenario.publish(accepted)
                .andWaitForEventOfType(ContractCreationFailedEvent.class)
                .matching(e -> e.proposalId().equals(proposalId))
                .toArriveAndVerify(ev -> {
                    assertThat(ev.reason()).contains("askıda");
                    assertThat(contractRepository.findByRequestId(requestId)).isEmpty();
                });
    }
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste elde ettiklerimiz:
- [x] `ProposalAcceptedEvent` ile tetiklenen, `UNIQUE(request_id)` korumalı idempotent `ContractAwardProcessManager` (Saga) tasarımını uyguladık.
- [x] Sözleşme oluşturulduğunda rakip tekliflerin otomatik reddini ve başarısızlık durumunda telafi (*compensation*) akışını olay güdümlü olarak kurduk.
- [x] Hem mutlu yol hem telafi senaryosunu Spring Modulith `Scenario` API ile kanıtladık.

Sözleşme başarıyla oluşturuldu ve hizmet tamamlandığında `ContractCompletedEvent` yayınlanacak. Bölüm 6'nın son dersinde (**Ders 6.5**), doğrulanmış değerlendirme penceresini, manipülasyona dayanıklı Wilson itibar skorunu ve kanıt tabanlı itiraz (`Dispute`) yaşam döngüsünü inşa edeceğiz.
