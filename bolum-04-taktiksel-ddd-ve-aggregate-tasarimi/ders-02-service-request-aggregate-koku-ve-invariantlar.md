# Ders 4.2: `ServiceRequest` (Talep) Aggregate Kökü ve Değişmezlik (Invariant) Kuralları

> **Hedef:** Küçük Aggregate prensibini uygulayarak `ServiceRequest` (Talep) Aggregate Kökünü, Java 25 `sealed interface` tabanlı durum modelini, iş değişmezlerini (invariants) ve `DomainEvent` toplama mekanizmasını sıfır framework bağımlılığıyla tasarlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

DDD'de en sık yapılan mimari hatalardan biri, ilişkisel veritabanı tablolarını bire bir nesne grafiğine (object graph) çevirmektir. Örneğin bir `ServiceRequest` nesnesinin içine `List<Proposal> proposals` koymak ilk bakışta doğal görünür; ancak üretim ortamında ciddi sorunlara yol açar:

- **Eşzamanlılık Çakışması (Optimistic Locking Contention):** Bir talebe aynı anda 15 hizmet sağlayıcı teklif gönderdiğinde, hepsi aynı `ServiceRequest` Aggregate'ini kilitlemeye çalışır ve 14'ü `OptimisticLockException` alır.
- **Bellek ve Yükleme Maliyeti:** Yalnızca talebin başlığını veya son tarihini güncellemek için yüzlerce teklifi belleğe yüklemek gerekir.
- **Sınır Bulanıklığı:** Talep bağlamı (`requests`) ile Teklif bağlamı (`proposals`) birbirine sıkı sıkıya bağlanır; Spring Modulith modül sınırları delinir.

Vaughn Vernon'ın **Küçük Aggregate Prensibi** (Effective Aggregate Design) bu sorunu net bir kuralla çözer:
1. **Gerçek değişmezleri (true invariants) tutarlılık sınırları içinde koru.**
2. **Aggregate'leri mümkün olduğunca küçük tasarla.**
3. **Diğer Aggregate'lere yalnızca kimlikleriyle (ID) referans ver.**

Bu prensibe göre `ServiceRequest` kendi yaşam döngüsünü (`Draft`, `Published`, `Awarded`, `Closed`, `Expired`, `Cancelled`), bütçe aralığını, son tarihini ve kazanan teklifin **yalnızca kimliğini (`ProposalId`)** tutar. Tekliflerin kendisi ayrı bir Aggregate'tir (`Proposal`).

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`ServiceRequest` Aggregate'inin tüm iş kuralları `specs/contexts/requests/service-request-aggregate.md` dosyasında aşağıdaki şekilde tanımlanır:

```markdown
# Spec: ServiceRequest Aggregate

## Yaşam Döngüsü Durumları
- `Draft`: Talep oluşturuldu ancak henüz sağlayıcılara görünmez.
- `Published`: Talep yayında, teklif kabul ediyor.
- `Awarded(ProposalId winningProposalId, Instant awardedAt)`: Kazanan teklif seçildi.
- `Closed(Instant closedAt)`: Hizmet tamamlandı ve talep kapatıldı.
- `Expired(Instant expiredAt)`: Son tarih doldu, kazanan seçilmedi.
- `Cancelled(String reason, Instant cancelledAt)`: Talep sahibi tarafından iptal edildi.

## Değişmezler (Invariants)
1. **INV-REQ-01:** Yalnızca `Draft` durumundaki bir talep yayınlanabilir (`publish`).
2. **INV-REQ-02:** Yayınlanacak talebin son tarihi (`deadline`), yayın anından en az
   2 saat sonra olmalıdır.
3. **INV-REQ-03:** Yalnızca `Published` ve süresi dolmamış bir talep bir teklife
   verilebilir (`award`).
4. **INV-REQ-04:** `Awarded`, `Closed` veya `Expired` durumundaki bir talep iptal
   edilemez (`cancel`).
5. **INV-REQ-05:** Her durum değişikliği ilgili `DomainEvent` kaydını Aggregate'in
   iç olay kuyruğuna ekler.
```

**Tasarım Kararı:** Durumları klasik bir `enum` yerine Java 25 `sealed interface RequestStatus` ile modelliyoruz. Çünkü `Awarded` durumu yalnızca kazanan `ProposalId` ile anlamlıdır; `Cancelled` durumu ise iptal nedenini (`reason`) taşımak zorundadır. `enum` kullandığınızda `ServiceRequest` sınıfında çoğu zaman `null` olan `winningProposalId` ve `cancellationReason` alanları birikir. `sealed interface` + `record` birleşimi, **"geçersiz durumları temsil edilemez kılma"** (Make Illegal States Unrepresentable) ilkesini derleme zamanında garanti eder.

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Temel `DomainEvent` Sözleşmesi ve `RequestStatus` Mühürlü Arayüzü

Önce tüm alan olaylarının ortak arayüzünü `com.teklifakisi.shared.domain` altında tanımlayalım:

```java
package com.teklifakisi.shared.domain;

import java.time.Instant;
import java.util.UUID;

public interface DomainEvent {
    UUID eventId();
    Instant occurredAt();
    TenantId tenantId();
}
```

Ardından `com.teklifakisi.requests.domain` paketinde durum hiyerarşisini ve olayları oluşturuyoruz:

```java
package com.teklifakisi.requests.domain;

import com.teklifakisi.shared.domain.ProposalId;
import java.time.Instant;
import java.util.Objects;

public sealed interface RequestStatus {

    record Draft() implements RequestStatus {}

    record Published(Instant publishedAt) implements RequestStatus {
        public Published {
            Objects.requireNonNull(publishedAt, "publishedAt bos olamaz");
        }
    }

    record Awarded(ProposalId winningProposalId, Instant awardedAt) implements RequestStatus {
        public Awarded {
            Objects.requireNonNull(winningProposalId, "winningProposalId bos olamaz");
            Objects.requireNonNull(awardedAt, "awardedAt bos olamaz");
        }
    }

    record Closed(Instant closedAt) implements RequestStatus {
        public Closed {
            Objects.requireNonNull(closedAt, "closedAt bos olamaz");
        }
    }

    record Expired(Instant expiredAt) implements RequestStatus {
        public Expired {
            Objects.requireNonNull(expiredAt, "expiredAt bos olamaz");
        }
    }

    record Cancelled(String reason, Instant cancelledAt) implements RequestStatus {
        public Cancelled {
            if (reason == null || reason.isBlank()) {
                throw new IllegalArgumentException("Iptal nedeni bos olamaz");
            }
            Objects.requireNonNull(cancelledAt, "cancelledAt bos olamaz");
        }
    }
}
```

### 3.2. `ServiceRequest` Aggregate Kökü

Aggregate kökü dışarıya hiçbir `setter` açmaz. Tüm durum geçişleri iş dilindeki (Ubiquitous Language) niyet belirten metotlarla (`publish`, `award`, `cancel`, `expire`, `close`) gerçekleştirilir ve değişmezler her adımda kontrol edilir:

```java
package com.teklifakisi.requests.domain;

import com.teklifakisi.shared.domain.*;
import java.time.Duration;
import java.time.Instant;
import java.util.*;

public final class ServiceRequest {

    private static final Duration MIN_PUBLISH_LEAD_TIME = Duration.ofHours(2);

    private final ServiceRequestId id;
    private final TenantId tenantId;
    private final UUID requesterId;
    private String title;
    private String description;
    private BudgetRange budgetRange;
    private Deadline deadline;
    private RequestStatus status;
    private final List<DomainEvent> domainEvents = new ArrayList<>();

    private ServiceRequest(
        ServiceRequestId id,
        TenantId tenantId,
        UUID requesterId,
        String title,
        String description,
        BudgetRange budgetRange,
        Deadline deadline,
        RequestStatus status
    ) {
        this.id = Objects.requireNonNull(id, "id bos olamaz");
        this.tenantId = Objects.requireNonNull(tenantId, "tenantId bos olamaz");
        this.requesterId = Objects.requireNonNull(requesterId, "requesterId bos olamaz");
        this.title = requireValidTitle(title);
        this.description = Objects.requireNonNull(description, "description bos olamaz");
        this.budgetRange = Objects.requireNonNull(budgetRange, "budgetRange bos olamaz");
        this.deadline = Objects.requireNonNull(deadline, "deadline bos olamaz");
        this.status = Objects.requireNonNull(status, "status bos olamaz");
    }

    public static ServiceRequest createDraft(
        TenantId tenantId,
        UUID requesterId,
        String title,
        String description,
        BudgetRange budgetRange,
        Deadline deadline
    ) {
        return new ServiceRequest(
            ServiceRequestId.generate(),
            tenantId,
            requesterId,
            title,
            description,
            budgetRange,
            deadline,
            new RequestStatus.Draft()
        );
    }

    public static ServiceRequest reconstitute(
        ServiceRequestId id,
        TenantId tenantId,
        UUID requesterId,
        String title,
        String description,
        BudgetRange budgetRange,
        Deadline deadline,
        RequestStatus status
    ) {
        return new ServiceRequest(
            id, tenantId, requesterId, title, description, budgetRange, deadline, status
        );
    }

    public void publish(Instant now) {
        Objects.requireNonNull(now, "now bos olamaz");
        if (!(status instanceof RequestStatus.Draft)) {
            throw new IllegalStateException(
                "Yalnizca Draft durumundaki talep yayinlanabilir. Mevcut durum: " + status
            );
        }
        if (deadline.value().isBefore(now.plus(MIN_PUBLISH_LEAD_TIME))) {
            throw new IllegalStateException(
                "Yayinlama icin son tarih en az 2 saat sonra olmalidir"
            );
        }
        this.status = new RequestStatus.Published(now);
        registerEvent(new ServiceRequestPublished(
            UUID.randomUUID(), now, tenantId, id, budgetRange, deadline
        ));
    }

    public void award(ProposalId winningProposalId, Instant now) {
        Objects.requireNonNull(winningProposalId, "winningProposalId bos olamaz");
        Objects.requireNonNull(now, "now bos olamaz");
        if (!(status instanceof RequestStatus.Published)) {
            throw new IllegalStateException(
                "Yalnizca yayindaki talep odullendirilebilir. Mevcut durum: " + status
            );
        }
        if (deadline.isExpiredAt(now)) {
            throw new IllegalStateException("Suresi dolmus talebe kazanan atanamaz");
        }
        this.status = new RequestStatus.Awarded(winningProposalId, now);
        registerEvent(new ServiceRequestAwarded(
            UUID.randomUUID(), now, tenantId, id, winningProposalId
        ));
    }

    public void cancel(String reason, Instant now) {
        Objects.requireNonNull(now, "now bos olamaz");
        switch (status) {
            case RequestStatus.Draft _, RequestStatus.Published _ -> {
                this.status = new RequestStatus.Cancelled(reason, now);
                registerEvent(new ServiceRequestCancelled(
                    UUID.randomUUID(), now, tenantId, id, reason
                ));
            }
            case RequestStatus.Awarded _, RequestStatus.Closed _,
                 RequestStatus.Expired _, RequestStatus.Cancelled _ ->
                throw new IllegalStateException(
                    "Bu durumdaki talep iptal edilemez: " + status.getClass().getSimpleName()
                );
        }
    }

    public void expireIfPastDeadline(Instant now) {
        if (status instanceof RequestStatus.Published && deadline.isExpiredAt(now)) {
            this.status = new RequestStatus.Expired(now);
            registerEvent(new ServiceRequestExpired(UUID.randomUUID(), now, tenantId, id));
        }
    }

    public List<DomainEvent> pullDomainEvents() {
        List<DomainEvent> events = List.copyOf(domainEvents);
        domainEvents.clear();
        return events;
    }

    private void registerEvent(DomainEvent event) {
        domainEvents.add(event);
    }

    private static String requireValidTitle(String title) {
        if (title == null || title.isBlank() || title.length() < 5) {
            throw new IllegalArgumentException("Talep basligi en az 5 karakter olmalidir");
        }
        return title.trim();
    }

    public ServiceRequestId id() { return id; }
    public TenantId tenantId() { return tenantId; }
    public UUID requesterId() { return requesterId; }
    public String title() { return title; }
    public BudgetRange budgetRange() { return budgetRange; }
    public Deadline deadline() { return deadline; }
    public RequestStatus status() { return status; }
}
```

Java 25'in **unnamed pattern (`_`)** ve **exhaustive switch** özellikleri sayesinde, `RequestStatus` arayüzüne ileride yeni bir durum (örneğin `UnderReview`) eklendiğinde `cancel` metodu derleme hatası vererek geliştiriciyi bu yeni durumun iptal kuralını belirlemeye zorlar.

## 4. Doğrulama, Test ve Korkuluklar

Her bir değişmezin (`INV-REQ-01` .. `INV-REQ-05`) hem pozitif hem negatif senaryoları birim testleriyle doğrulanır:

```java
package com.teklifakisi.requests.domain;

import com.teklifakisi.shared.domain.*;
import org.junit.jupiter.api.Test;
import java.time.Instant;
import java.util.UUID;

import static org.assertj.core.api.Assertions.*;

class ServiceRequestTest {

    private final Instant now = Instant.parse("2026-06-01T10:00:00Z");

    @Test
    void draft_talep_yayinlandiginda_published_olur_ve_olay_uretir() {
        var request = ServiceRequest.createDraft(
            TenantId.generate(),
            UUID.randomUUID(),
            "Kurumsal Web Yenileme",
            "B2B musteriler icin yeni portal tasarimi",
            new BudgetRange(Money.ofMajor(50_000, Money.TRY), Money.ofMajor(120_000, Money.TRY)),
            new Deadline(Instant.parse("2026-06-05T18:00:00Z"))
        );

        request.publish(now);

        assertThat(request.status()).isInstanceOf(RequestStatus.Published.class);
        assertThat(request.pullDomainEvents())
            .hasSize(1)
            .first()
            .isInstanceOf(ServiceRequestPublished.class);
        assertThat(request.pullDomainEvents()).isEmpty();
    }

    @Test
    void suresi_dolmus_talebe_kazanan_atanamaz() {
        var request = ServiceRequest.createDraft(
            TenantId.generate(),
            UUID.randomUUID(),
            "Depo Lojistik Hizmeti",
            "Aylik palet tasima ihtiyaci",
            new BudgetRange(Money.ofMajor(10_000, Money.TRY), Money.ofMajor(25_000, Money.TRY)),
            new Deadline(Instant.parse("2026-06-01T13:00:00Z"))
        );
        request.publish(now);

        Instant afterDeadline = Instant.parse("2026-06-01T13:05:00Z");
        assertThatThrownBy(() -> request.award(ProposalId.generate(), afterDeadline))
            .isInstanceOf(IllegalStateException.class)
            .hasMessageContaining("Suresi dolmus");
    }
}
```

**Korkuluk:** `pullDomainEvents()` metodunun olayları döndürüp iç listeyi temizlemesi, aynı olayın yanlışlıkla iki kez yayınlanmasını engeller. Repository/Application Service katmanı, veritabanı kaydıyla aynı transaction içinde bu olayları Spring Modulith Event Publication Registry'ye aktaracaktır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste:
- `ServiceRequest` Aggregate'ini küçük tutarak teklif listesini içine gömme tuzağından kaçındık.
- Java 25 `sealed interface RequestStatus` ile geçersiz durum kombinasyonlarını derleme zamanında imkânsız kıldık.
- Tüm iş kurallarını (`INV-REQ-01`..`05`) Aggregate kökünün içinde kapsülledik.

Bir sonraki ders olan **Ders 4.3**'te, taleplere yanıt veren `Proposal` (Teklif) Aggregate Kökünü, revizyon geçmişini, komisyonsuz net fiyat modelini ve tip güvenli durum makinesini inşa edeceğiz.
