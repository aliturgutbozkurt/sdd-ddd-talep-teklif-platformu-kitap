# Ders 6.2: Teklif Verme, Revizyon ve Geri Çekme Akışı (`proposals` Modülü)

> **Hedef:** `proposals` modülünde `SubmitProposalUseCase`, `ReviseProposalUseCase` ve `WithdrawProposalUseCase` akışlarını; mükerrer teklif engeli, bütçe/süre politikaları ve Spring Modulith `@ApplicationModuleTest` doğrulamasıyla uygulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir hizmet talebi yayınlandıktan sonra platformun ekonomik değer ürettiği kalp atışı başlar: uzmanların (tedarikçilerin) teklif sunması. Ancak teklif süreci yalnızca bir "fiyat kaydı ekleme" CRUD işlemi değildir. Gerçek bir talep-teklif pazar yerinde şu iş kuralları sıkı biçimde korunmalıdır:

1. **Mükerrer Teklif Engeli (Uniqueness Invariant):** Aynı uzman, aynı aktif talebe birden fazla aktif teklif vererek teklif listesini manipüle edemez. Fiyatını veya süresini güncellemek istiyorsa yeni teklif açmak yerine mevcut teklifini **revize** etmelidir.
2. **Politika Katmanı (Domain Policy):** Teklifin talep bütçe aralığıyla uyumu (örneğin üst bütçenin en fazla %20 üzerine kadar esneklik izni) ve teslim süresinin talep son tarihini aşmaması gibi kurallar, gelecekte kategori bazlı değişebilir. Bu nedenle bu kuralları `ProposalPolicy` arayüzü altında açıkça modelliyoruz.
3. **Yaşam Döngüsü ve İzlenebilirlik:** Teklif silinmez; `SUBMITTED` -> `REVISED` (versiyon artırımıyla) veya `WITHDRAWN` durumlarına geçer. Her geçiş ayrı bir alan olayı (`ProposalSubmittedEvent`, `ProposalRevisedEvent`, `ProposalWithdrawnEvent`) üretir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`proposals` modülünün üç temel kullanım senaryosu `specs/proposals/uc-02-proposal-lifecycle.md` dosyasında aşağıdaki gibi tanımlanır:

```markdown
# UC-02: Teklif Yaşam Döngüsü (Submit, Revise, Withdraw)

## Kurallar (Invariants)
1. Mükerrer Teklif Yasağı: (requestId, providerId) çifti için `SUBMITTED`
   durumunda en fazla 1 teklif bulunabilir (hem uygulama hem DB partial unique index).
2. Talep Durumu: Yalnızca `OPEN_FOR_PROPOSALS` durumundaki taleplere teklif verilebilir.
   (`proposals` modülü kendi yerel `RequestProjection` tablosundan okur;
   `requests` modülünün tablosuna doğrudan JOIN atmaz!)
3. Bütçe ve Süre Politikası:
   - Teklif tutarı > 0 ve talep para birimiyle aynı olmalıdır.
   - Teklif tutarı, talep `maxBudget * 1.20` sınırını aşamaz.
   - Teklif edilen teslim/başlangıç tarihi talep `deadline` değerini aşamaz.
4. Revizyon Sınırı: Bir teklif en fazla 3 kez revize edilebilir ve yalnızca
   `SUBMITTED` durumundayken revize edilebilir.
5. Geri Çekme: Yalnızca teklifin sahibi uzman, `SUBMITTED` durumundaki
   teklifini neden belirterek geri çekebilir (`WITHDRAWN`).
```

### Modül Bağımsızlığı Kararı (Yerel Read Projection)

`proposals` modülü, bir talebin açık olup olmadığını ve bütçe/son tarih bilgilerini öğrenmek için `requests` modülünü senkron HTTP veya doğrudan repository çağrısıyla sorgulamaz. Bunun yerine Ders 6.1'de yayınlanan `ServiceRequestPublishedEvent` olayını dinleyerek kendi şemasında hafif bir `proposal_request_snapshots` tablosu tutar. Bu sayede iki modül gevşek bağlı (*loosely coupled*) kalır.

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Veritabanı Kısıtı: Mükerrer Teklif Engeli

Uygulama içi kontrol yarış koşullarına (*race condition*) tek başına yetmez; PostgreSQL üzerinde kısmi tekil indeks (*partial unique index*) ile veri bütünlüğünü kalıcı hale getiriyoruz:

```sql
CREATE TABLE proposals (
    id              UUID           PRIMARY KEY,
    request_id      UUID           NOT NULL,
    provider_id     UUID           NOT NULL,
    amount          NUMERIC(12, 2) NOT NULL CHECK (amount > 0),
    currency        VARCHAR(3)     NOT NULL,
    estimated_days  INT            NOT NULL CHECK (estimated_days > 0),
    cover_letter    TEXT           NOT NULL,
    status          VARCHAR(24)    NOT NULL,
    revision_count  INT            NOT NULL DEFAULT 0,
    version         BIGINT         NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ    NOT NULL,
    updated_at      TIMESTAMPTZ    NOT NULL
);

-- Aynı uzmanın aynı talebe aynı anda iki aktif teklif vermesini DB seviyesinde engeller
CREATE UNIQUE INDEX uq_active_proposal_per_provider_request
    ON proposals (request_id, provider_id)
    WHERE status = 'SUBMITTED';
```

### 3.2. Politika ve Alan Olayları

```java
package com.teklifakisi.proposals.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.temporal.ChronoUnit;

public interface ProposalPolicy {
    void validate(RequestSnapshot request, BigDecimal proposedAmount,
                  String currency, int estimatedDays, Instant now);
}
```

```java
package com.teklifakisi.proposals.domain;

import org.springframework.stereotype.Component;
import java.math.BigDecimal;
import java.time.Instant;
import java.time.temporal.ChronoUnit;

@Component
public class StandardProposalPolicy implements ProposalPolicy {

    private static final BigDecimal MAX_BUDGET_TOLERANCE = new BigDecimal("1.20");

    @Override
    public void validate(RequestSnapshot request, BigDecimal proposedAmount,
                         String currency, int estimatedDays, Instant now) {
        if (!request.openForProposals()) {
            throw new ProposalRuleViolationException("Talep yeni tekliflere kapalı.");
        }
        if (!request.currency().equals(currency)) {
            throw new ProposalRuleViolationException(
                    "Para birimi uyuşmuyor. Beklenen: " + request.currency());
        }
        BigDecimal ceiling = request.maxBudget().multiply(MAX_BUDGET_TOLERANCE);
        if (proposedAmount.compareTo(ceiling) > 0) {
            throw new ProposalRuleViolationException(
                    "Teklif tutarı azami tolerans sınırını (%20) aşıyor: " + ceiling);
        }
        Instant estimatedFinish = now.plus(estimatedDays, ChronoUnit.DAYS);
        if (estimatedFinish.isAfter(request.deadline())) {
            throw new ProposalRuleViolationException(
                    "Tahmini teslim süresi talep son tarihini aşıyor.");
        }
    }
}
```

Modülün dışa açık olayları (`com.teklifakisi.proposals` kök paketinde):

```java
package com.teklifakisi.proposals;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

public record ProposalSubmittedEvent(
        UUID proposalId, UUID requestId, UUID providerId,
        BigDecimal amount, String currency, int estimatedDays, Instant occurredAt) {}

public record ProposalRevisedEvent(
        UUID proposalId, UUID requestId, UUID providerId,
        BigDecimal newAmount, int revisionCount, Instant occurredAt) {}

public record ProposalWithdrawnEvent(
        UUID proposalId, UUID requestId, UUID providerId,
        String reason, Instant occurredAt) {}
```

### 3.3. Üç Use Case: Submit, Revise, Withdraw

```java
package com.teklifakisi.proposals.application;

import com.teklifakisi.proposals.ProposalSubmittedEvent;
import com.teklifakisi.proposals.domain.*;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Instant;
import java.util.UUID;

public record SubmitProposalCommand(
        UUID requestId, UUID providerId, BigDecimal amount,
        String currency, int estimatedDays, String coverLetter) {}

@Service
public class SubmitProposalUseCase {

    private final ProposalRepository proposalRepository;
    private final RequestSnapshotRepository snapshotRepository;
    private final ProposalPolicy policy;
    private final ApplicationEventPublisher events;
    private final Clock clock;

    public SubmitProposalUseCase(
            ProposalRepository proposalRepository,
            RequestSnapshotRepository snapshotRepository,
            ProposalPolicy policy,
            ApplicationEventPublisher events,
            Clock clock) {
        this.proposalRepository = proposalRepository;
        this.snapshotRepository = snapshotRepository;
        this.policy = policy;
        this.events = events;
        this.clock = clock;
    }

    @Transactional
    public UUID execute(SubmitProposalCommand cmd) {
        Instant now = clock.instant();
        if (proposalRepository.existsActiveByRequestAndProvider(cmd.requestId(), cmd.providerId())) {
            throw new DuplicateProposalException(cmd.requestId(), cmd.providerId());
        }

        RequestSnapshot snapshot = snapshotRepository.findByRequestId(cmd.requestId())
                .orElseThrow(() -> new RequestSnapshotNotFoundException(cmd.requestId()));

        policy.validate(snapshot, cmd.amount(), cmd.currency(), cmd.estimatedDays(), now);

        Proposal proposal = Proposal.submit(
                cmd.requestId(), cmd.providerId(), cmd.amount(),
                cmd.currency(), cmd.estimatedDays(), cmd.coverLetter(), now);
        proposalRepository.save(proposal);

        events.publishEvent(new ProposalSubmittedEvent(
                proposal.id(), proposal.requestId(), proposal.providerId(),
                proposal.amount(), proposal.currency(), proposal.estimatedDays(), now));

        return proposal.id();
    }
}
```

Revizyon ve geri çekme use case'leri aynı sahiplik ve durum makinesi disiplinini uygular:

```java
package com.teklifakisi.proposals.application;

import com.teklifakisi.proposals.ProposalRevisedEvent;
import com.teklifakisi.proposals.ProposalWithdrawnEvent;
import com.teklifakisi.proposals.domain.*;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Instant;
import java.util.UUID;

public record ReviseProposalCommand(
        UUID proposalId, UUID actorProviderId, BigDecimal newAmount,
        int newEstimatedDays, String updatedCoverLetter) {}

public record WithdrawProposalCommand(
        UUID proposalId, UUID actorProviderId, String reason) {}

@Service
public class ReviseProposalUseCase {

    private final ProposalRepository proposalRepository;
    private final RequestSnapshotRepository snapshotRepository;
    private final ProposalPolicy policy;
    private final ApplicationEventPublisher events;
    private final Clock clock;

    public ReviseProposalUseCase(
            ProposalRepository proposalRepository,
            RequestSnapshotRepository snapshotRepository,
            ProposalPolicy policy,
            ApplicationEventPublisher events,
            Clock clock) {
        this.proposalRepository = proposalRepository;
        this.snapshotRepository = snapshotRepository;
        this.policy = policy;
        this.events = events;
        this.clock = clock;
    }

    @Transactional
    public void execute(ReviseProposalCommand cmd) {
        Instant now = clock.instant();
        Proposal proposal = proposalRepository.findById(cmd.proposalId())
                .orElseThrow(() -> new ProposalNotFoundException(cmd.proposalId()));
        proposal.assertOwnedBy(cmd.actorProviderId());

        RequestSnapshot snapshot = snapshotRepository.findByRequestId(proposal.requestId())
                .orElseThrow(() -> new RequestSnapshotNotFoundException(proposal.requestId()));

        policy.validate(snapshot, cmd.newAmount(), proposal.currency(), cmd.newEstimatedDays(), now);
        proposal.revise(cmd.newAmount(), cmd.newEstimatedDays(), cmd.updatedCoverLetter(), now);
        proposalRepository.save(proposal);

        events.publishEvent(new ProposalRevisedEvent(
                proposal.id(), proposal.requestId(), proposal.providerId(),
                proposal.amount(), proposal.revisionCount(), now));
    }
}

@Service
public class WithdrawProposalUseCase {

    private final ProposalRepository proposalRepository;
    private final ApplicationEventPublisher events;
    private final Clock clock;

    public WithdrawProposalUseCase(
            ProposalRepository proposalRepository,
            ApplicationEventPublisher events,
            Clock clock) {
        this.proposalRepository = proposalRepository;
        this.events = events;
        this.clock = clock;
    }

    @Transactional
    public void execute(WithdrawProposalCommand cmd) {
        Instant now = clock.instant();
        Proposal proposal = proposalRepository.findById(cmd.proposalId())
                .orElseThrow(() -> new ProposalNotFoundException(cmd.proposalId()));
        proposal.assertOwnedBy(cmd.actorProviderId());

        proposal.withdraw(cmd.reason(), now);
        proposalRepository.save(proposal);

        events.publishEvent(new ProposalWithdrawnEvent(
                proposal.id(), proposal.requestId(), proposal.providerId(), cmd.reason(), now));
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

`@ApplicationModuleTest` ile `requests` modülünden gelen `ServiceRequestPublishedEvent` olayını simüle edip ardından teklif verme, mükerrer teklif reddi, revizyon ve geri çekme zincirini uçtan uca doğruluyoruz:

```java
package com.teklifakisi.proposals;

import com.teklifakisi.proposals.application.*;
import com.teklifakisi.proposals.domain.DuplicateProposalException;
import com.teklifakisi.requests.ServiceRequestPublishedEvent;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.modulith.test.ApplicationModuleTest;
import org.springframework.modulith.test.Scenario;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

@ApplicationModuleTest
class ProposalLifecycleModuleTest {

    @Autowired SubmitProposalUseCase submitUseCase;
    @Autowired ReviseProposalUseCase reviseUseCase;
    @Autowired WithdrawProposalUseCase withdrawUseCase;

    @Test
    void shouldRejectDuplicateAndSupportReviseAndWithdraw(Scenario scenario) {
        UUID requestId = UUID.randomUUID();
        UUID providerId = UUID.randomUUID();
        Instant now = Instant.now();

        // 1. requests modülünden gelen olayı enjekte et
        scenario.publish(new ServiceRequestPublishedEvent(
                UUID.randomUUID(), requestId, UUID.randomUUID(),
                "PSIKOLOJI_BDT", "34", "KADIKOY",
                new BigDecimal("1500"), new BigDecimal("2500"), "TRY",
                now.plus(10, ChronoUnit.DAYS), now))
                .andWaitForStateChange(() -> true);

        // 2. İlk teklif başarılı olmalı ve ProposalSubmittedEvent yayınlamalı
        var submitCmd = new SubmitProposalCommand(
                requestId, providerId, new BigDecimal("2200"), "TRY", 3,
                "10 yıllık BDT deneyimimle haftalık online seans planı sunuyorum.");

        UUID proposalId = scenario.stimulate(() -> submitUseCase.execute(submitCmd))
                .andWaitForEventOfType(ProposalSubmittedEvent.class)
                .matching(e -> e.providerId().equals(providerId))
                .toArriveAndVerify((ev, id) -> {
                    assertThat(ev.amount()).isEqualByComparingTo("2200");
                    assertThat(id).isNotNull();
                });

        // 3. Aynı uzmanın ikinci aktif teklifi reddedilmeli
        assertThatThrownBy(() -> submitUseCase.execute(submitCmd))
                .isInstanceOf(DuplicateProposalException.class);

        // 4. Revizyon ve ardından geri çekme
        scenario.stimulate(() -> reviseUseCase.execute(new ReviseProposalCommand(
                        proposalId, providerId, new BigDecimal("2000"), 2, "Güncellenmiş teklif")))
                .andWaitForEventOfType(ProposalRevisedEvent.class)
                .toArriveAndVerify(ev -> assertThat(ev.revisionCount()).isEqualTo(1));

        scenario.stimulate(() -> withdrawUseCase.execute(
                        new WithdrawProposalCommand(proposalId, providerId, "Takvim çakışması")))
                .andWaitForEventOfType(ProposalWithdrawnEvent.class)
                .toArriveAndVerify(ev -> assertThat(ev.reason()).isEqualTo("Takvim çakışması"));
    }
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste elde ettiklerimiz:
- [x] `proposals` modülünü yerel `RequestSnapshot` projeksiyonuyla `requests` modülünden gevşek bağlı hale getirdik.
- [x] Hem uygulama hem PostgreSQL kısmi tekil indeks seviyesinde mükerrer teklif engelini kurduk.
- [x] `StandardProposalPolicy` ve üç ayrı use case ile teklif yaşam döngüsünü izole modül testleriyle doğruladık.

Peki uzmanlar yeni yayınlanan bir talepten nasıl haberdar olacak? Bir sonraki derste (**Ders 6.3**), `matching` ve `notifications` modüllerini olay güdümlü olarak bağlayıp kategori, bölge ve itibar puanına dayalı akıllı eşleştirme motorunu yazacağız.
