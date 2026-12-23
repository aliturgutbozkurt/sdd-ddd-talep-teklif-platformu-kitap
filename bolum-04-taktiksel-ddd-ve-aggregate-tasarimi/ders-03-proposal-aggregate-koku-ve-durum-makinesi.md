# Ders 4.3: `Proposal` (Teklif) Aggregate Kökü ve Teklif Yaşam Döngüsü Durum Makinesi

> **Hedef:** Komisyonsuz net fiyat modelini ve değiştirilemez revizyon geçmişini (`ProposalRevision`) kapsülleyen `Proposal` Aggregate Kökünü, Java 25 `sealed interface` tabanlı tip güvenli durum makinesiyle tasarlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

`TeklifAkışı` platformunun temel değer önerisi **komisyonsuz ve şeffaf net fiyat** modelidir. Hizmet sağlayıcı bir talebe teklif verdiğinde, teklif ettiği tutar doğrudan müşterinin göreceği net tutardır; gizli kesinti veya sonradan eklenen platform komisyonu yoktur. Ancak gerçek iş akışında sağlayıcılar, talep sahibiyle yapılan soru-cevaplar sonucunda tekliflerini güncellemek (revize etmek) isteyebilirler.

Eğer bir teklif güncellendiğinde yalnızca `price` alanının üzerine yazılırsa (destructive update), şu kritik iş soruları yanıtsız kalır:
- Sağlayıcı ilk teklifinde ne kadar fiyat vermişti?
- Kaç kez revizyon yapıldı ve her revizyonun gerekçesi neydi?
- Kısa listeye (`Shortlisted`) alınan teklif üzerinde sonradan izinsiz fiyat artışı yapıldı mı?

Bu nedenle `Proposal` Aggregate'i, mevcut aktif teklif tutarının yanında **append-only (yalnızca eklenebilir) bir `ProposalRevision` değer nesnesi listesi** taşır. Ayrıca teklifin yaşam döngüsü (`Submitted -> Revised -> Shortlisted -> Accepted / Rejected / Withdrawn / Expired`) sıkı bir **Durum Makinesi (State Machine)** olarak modellenir; terminal durumlara (`Accepted`, `Rejected`, `Withdrawn`, `Expired`) ulaşan bir teklif bir daha hiçbir şekilde değiştirilemez.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Teklif yaşam döngüsü ve revizyon kuralları `specs/contexts/proposals/proposal-lifecycle.md` dosyasında açıkça belgelenir:

```markdown
# Spec: Proposal Aggregate ve Durum Makinesi

## Komisyonsuz Net Fiyat Modeli
- `netPrice` (`Money`) sıfırdan büyük olmalıdır (`minorUnits > 0`).
- Platform komisyonu yoktur; sağlayıcının beyan ettiği `netPrice`, müşterinin
  onayladığı nihai tutardır.

## Durum Geçiş Matrisi
| Mevcut Durum | İzin Verilen Geçişler |
|---|---|
| `Submitted` | `Revised`, `Shortlisted`, `Accepted`, `Rejected`, `Withdrawn`, `Expired` |
| `Revised` | `Revised`, `Shortlisted`, `Accepted`, `Rejected`, `Withdrawn`, `Expired` |
| `Shortlisted` | `Accepted`, `Rejected`, `Withdrawn`, `Expired` |
| `Accepted` | *(Terminal — geçiş yok)* |
| `Rejected` | *(Terminal — geçiş yok)* |
| `Withdrawn` | *(Terminal — geçiş yok)* |
| `Expired` | *(Terminal — geçiş yok)* |

## Değişmezler (Invariants)
1. **INV-PROP-01:** `Shortlisted` durumuna alınan bir teklif artık revize edilemez
   (fiyat kilidi).
2. **INV-PROP-02:** Bir teklif en fazla 3 kez revize edilebilir (ilk gönderim
   revizyon #1 sayılır; toplam en fazla 4 kayıt).
3. **INV-PROP-03:** Revizyon gerekçesi (`revisionNote`) boş olamaz.
4. **INV-PROP-04:** Terminal durumdaki bir teklif geri çekilemez, kabul edilemez
   veya reddedilemez.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. `ProposalRevision` Değer Nesnesi ve `ProposalStatus` Durum Makinesi

`com.teklifakisi.proposals.domain` paketinde değişmez revizyon kaydını ve mühürlü durum hiyerarşisini tanımlıyoruz:

```java
package com.teklifakisi.proposals.domain;

import com.teklifakisi.shared.domain.Money;
import java.time.Instant;
import java.util.Objects;

public record ProposalRevision(
    int revisionNumber,
    Money netPrice,
    int estimatedDeliveryDays,
    String note,
    Instant createdAt
) {
    public ProposalRevision {
        if (revisionNumber < 1) {
            throw new IllegalArgumentException("Revizyon numarasi en az 1 olmalidir");
        }
        Objects.requireNonNull(netPrice, "netPrice bos olamaz");
        if (netPrice.minorUnits() <= 0) {
            throw new IllegalArgumentException("Net teklif fiyati sifirdan buyuk olmalidir");
        }
        if (estimatedDeliveryDays < 1) {
            throw new IllegalArgumentException("Teslim suresi en az 1 gun olmalidir");
        }
        if (note == null || note.isBlank()) {
            throw new IllegalArgumentException("Revizyon notu bos olamaz");
        }
        Objects.requireNonNull(createdAt, "createdAt bos olamaz");
    }
}
```

```java
package com.teklifakisi.proposals.domain;

import java.time.Instant;
import java.util.Objects;

public sealed interface ProposalStatus {

    record Submitted(Instant submittedAt) implements ProposalStatus {
        public Submitted { Objects.requireNonNull(submittedAt); }
    }

    record Revised(int revisionNumber, Instant revisedAt) implements ProposalStatus {
        public Revised {
            if (revisionNumber < 2) {
                throw new IllegalArgumentException("Revize durum icin numara >= 2 olmalidir");
            }
            Objects.requireNonNull(revisedAt);
        }
    }

    record Shortlisted(Instant shortlistedAt) implements ProposalStatus {
        public Shortlisted { Objects.requireNonNull(shortlistedAt); }
    }

    record Accepted(Instant acceptedAt) implements ProposalStatus {
        public Accepted { Objects.requireNonNull(acceptedAt); }
    }

    record Rejected(String reason, Instant rejectedAt) implements ProposalStatus {
        public Rejected {
            if (reason == null || reason.isBlank()) {
                throw new IllegalArgumentException("Red gerekcesi bos olamaz");
            }
            Objects.requireNonNull(rejectedAt);
        }
    }

    record Withdrawn(String reason, Instant withdrawnAt) implements ProposalStatus {
        public Withdrawn {
            if (reason == null || reason.isBlank()) {
                throw new IllegalArgumentException("Geri cekme gerekcesi bos olamaz");
            }
            Objects.requireNonNull(withdrawnAt);
        }
    }

    record Expired(Instant expiredAt) implements ProposalStatus {
        public Expired { Objects.requireNonNull(expiredAt); }
    }

    default boolean isTerminal() {
        return switch (this) {
            case Accepted _, Rejected _, Withdrawn _, Expired _ -> true;
            case Submitted _, Revised _, Shortlisted _ -> false;
        };
    }
}
```

### 3.2. `Proposal` Aggregate Kökü

`Proposal` sınıfı, `ServiceRequest`'e yalnızca `ServiceRequestId` ile, hizmet sağlayıcıya ise yalnızca `ProviderId` ile bağlanır. Revizyon listesini dışarıya `List.copyOf(...)` ile salt okunur olarak açar:

```java
package com.teklifakisi.proposals.domain;

import com.teklifakisi.shared.domain.*;
import java.time.Instant;
import java.util.*;

public final class Proposal {

    public static final int MAX_REVISIONS = 4; // 1 ilk gonderim + 3 revizyon

    private final ProposalId id;
    private final TenantId tenantId;
    private final ServiceRequestId serviceRequestId;
    private final ProviderId providerId;
    private final List<ProposalRevision> revisions;
    private ProposalStatus status;
    private final List<DomainEvent> domainEvents = new ArrayList<>();

    private Proposal(
        ProposalId id,
        TenantId tenantId,
        ServiceRequestId serviceRequestId,
        ProviderId providerId,
        List<ProposalRevision> revisions,
        ProposalStatus status
    ) {
        this.id = Objects.requireNonNull(id);
        this.tenantId = Objects.requireNonNull(tenantId);
        this.serviceRequestId = Objects.requireNonNull(serviceRequestId);
        this.providerId = Objects.requireNonNull(providerId);
        if (revisions == null || revisions.isEmpty()) {
            throw new IllegalArgumentException("Teklif en az bir revizyon icermelidir");
        }
        this.revisions = new ArrayList<>(revisions);
        this.status = Objects.requireNonNull(status);
    }

    public static Proposal submit(
        TenantId tenantId,
        ServiceRequestId serviceRequestId,
        ProviderId providerId,
        Money netPrice,
        int estimatedDeliveryDays,
        String coverNote,
        Instant now
    ) {
        var initialRevision = new ProposalRevision(
            1, netPrice, estimatedDeliveryDays, coverNote, now
        );
        var proposal = new Proposal(
            ProposalId.generate(),
            tenantId,
            serviceRequestId,
            providerId,
            List.of(initialRevision),
            new ProposalStatus.Submitted(now)
        );
        proposal.registerEvent(new ProposalSubmitted(
            UUID.randomUUID(), now, tenantId, proposal.id, serviceRequestId, providerId, netPrice
        ));
        return proposal;
    }

    public void revise(Money newNetPrice, int newDeliveryDays, String revisionNote, Instant now) {
        Objects.requireNonNull(now);
        switch (status) {
            case ProposalStatus.Submitted _, ProposalStatus.Revised _ -> {
                if (revisions.size() >= MAX_REVISIONS) {
                    throw new IllegalStateException(
                        "Maksimum revizyon sayisina ulasildi: " + (MAX_REVISIONS - 1)
                    );
                }
                int nextNumber = revisions.size() + 1;
                var revision = new ProposalRevision(
                    nextNumber, newNetPrice, newDeliveryDays, revisionNote, now
                );
                revisions.add(revision);
                this.status = new ProposalStatus.Revised(nextNumber, now);
                registerEvent(new ProposalRevised(
                    UUID.randomUUID(), now, tenantId, id, serviceRequestId, nextNumber, newNetPrice
                ));
            }
            case ProposalStatus.Shortlisted _ ->
                throw new IllegalStateException("Kisa listeye alinan teklif revize edilemez");
            case ProposalStatus.Accepted _, ProposalStatus.Rejected _,
                 ProposalStatus.Withdrawn _, ProposalStatus.Expired _ ->
                throw new IllegalStateException("Terminal durumdaki teklif revize edilemez");
        }
    }

    public void shortlist(Instant now) {
        Objects.requireNonNull(now);
        switch (status) {
            case ProposalStatus.Submitted _, ProposalStatus.Revised _ -> {
                this.status = new ProposalStatus.Shortlisted(now);
                registerEvent(new ProposalShortlisted(
                    UUID.randomUUID(), now, tenantId, id, serviceRequestId
                ));
            }
            default -> throw new IllegalStateException(
                "Bu durumdaki teklif kisa listeye alinamaz: " + status.getClass().getSimpleName()
            );
        }
    }

    public void accept(Instant now) {
        Objects.requireNonNull(now);
        if (status.isTerminal()) {
            throw new IllegalStateException("Terminal durumdaki teklif kabul edilemez");
        }
        this.status = new ProposalStatus.Accepted(now);
        registerEvent(new ProposalAccepted(
            UUID.randomUUID(), now, tenantId, id, serviceRequestId, providerId, currentNetPrice()
        ));
    }

    public void reject(String reason, Instant now) {
        Objects.requireNonNull(now);
        if (status.isTerminal()) {
            throw new IllegalStateException("Terminal durumdaki teklif reddedilemez");
        }
        this.status = new ProposalStatus.Rejected(reason, now);
        registerEvent(new ProposalRejected(
            UUID.randomUUID(), now, tenantId, id, serviceRequestId, reason
        ));
    }

    public void withdraw(String reason, Instant now) {
        Objects.requireNonNull(now);
        if (status.isTerminal()) {
            throw new IllegalStateException("Terminal durumdaki teklif geri cekilemez");
        }
        this.status = new ProposalStatus.Withdrawn(reason, now);
        registerEvent(new ProposalWithdrawn(
            UUID.randomUUID(), now, tenantId, id, serviceRequestId, reason
        ));
    }

    public ProposalRevision latestRevision() {
        return revisions.getLast();
    }

    public Money currentNetPrice() {
        return latestRevision().netPrice();
    }

    public List<ProposalRevision> revisions() {
        return List.copyOf(revisions);
    }

    public List<DomainEvent> pullDomainEvents() {
        List<DomainEvent> events = List.copyOf(domainEvents);
        domainEvents.clear();
        return events;
    }

    private void registerEvent(DomainEvent event) {
        domainEvents.add(event);
    }

    public ProposalId id() { return id; }
    public TenantId tenantId() { return tenantId; }
    public ServiceRequestId serviceRequestId() { return serviceRequestId; }
    public ProviderId providerId() { return providerId; }
    public ProposalStatus status() { return status; }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Durum makinesinin tüm geçiş kurallarını ve revizyon sınırını JUnit 5 ile doğruluyoruz:

```java
package com.teklifakisi.proposals.domain;

import com.teklifakisi.shared.domain.*;
import org.junit.jupiter.api.Test;
import java.time.Instant;

import static org.assertj.core.api.Assertions.*;

class ProposalStateMachineTest {

    private final Instant t0 = Instant.parse("2026-06-02T09:00:00Z");

    @Test
    void kisa_listeye_alinan_teklif_revize_edilemez() {
        var proposal = Proposal.submit(
            TenantId.generate(),
            ServiceRequestId.generate(),
            ProviderId.generate(),
            Money.ofMajor(80_000, Money.TRY),
            14,
            "Anahtar teslim cozum teklifi",
            t0
        );
        proposal.shortlist(t0.plusSeconds(3600));

        assertThatThrownBy(() -> proposal.revise(
            Money.ofMajor(95_000, Money.TRY), 14, "Fiyat artisi", t0.plusSeconds(7200)
        ))
            .isInstanceOf(IllegalStateException.class)
            .hasMessageContaining("Kisa listeye alinan teklif revize edilemez");
    }

    @Test
    void teklif_en_fazla_uc_kez_revize_edilebilir() {
        var proposal = Proposal.submit(
            TenantId.generate(), ServiceRequestId.generate(), ProviderId.generate(),
            Money.ofMajor(100_000, Money.TRY), 20, "Ilk teklif", t0
        );
        proposal.revise(Money.ofMajor(95_000, Money.TRY), 18, "Revizyon 1", t0.plusSeconds(60));
        proposal.revise(Money.ofMajor(92_000, Money.TRY), 16, "Revizyon 2", t0.plusSeconds(120));
        proposal.revise(Money.ofMajor(90_000, Money.TRY), 15, "Revizyon 3", t0.plusSeconds(180));

        assertThat(proposal.revisions()).hasSize(4);
        assertThat(proposal.currentNetPrice()).isEqualTo(Money.ofMajor(90_000, Money.TRY));

        assertThatThrownBy(() ->
            proposal.revise(Money.ofMajor(88_000, Money.TRY), 15, "Revizyon 4", t0.plusSeconds(240))
        ).isInstanceOf(IllegalStateException.class)
         .hasMessageContaining("Maksimum revizyon sayisina ulasildi");
    }
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste:
- `ProposalRevision` değer nesnesiyle tekliflerin denetlenebilir revizyon tarihçesini koruduk.
- `ProposalStatus` mühürlü arayüzü ve `isTerminal()` yardımcı kuralıyla tip güvenli durum makinesini kurduk.
- Komisyonsuz net fiyat değişmezini (`minorUnits > 0`) ve kısa liste fiyat kilidini Aggregate içinde garanti altına aldık.

Peki bir teklifi kabul edip talebi ödüllendirdiğimizde, hem `ServiceRequest` hem de `Proposal` Aggregate'i birlikte nasıl tutarlı yönetilecek? Bir sonraki ders olan **Ders 4.4**'te **Domain Events, Policy (Specification) ve Domain Service** kalıplarıyla bu çoklu-Aggregate koordinasyonunu çözeceğiz.
