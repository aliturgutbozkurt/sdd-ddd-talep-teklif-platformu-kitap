# Ders 6.1: Talep Yayınlama ve Doğrulama Akışı (`requests` Modülü)

> **Hedef:** `requests` modülünde Application Service (`PublishServiceRequestUseCase`) katmanını Java 25 `record` komut nesneleri, idempotency (eşgüçlülük) koruması, tek işlem sınırı (`@Transactional`) ve Spring Modulith `Scenario` API testleriyle üretime hazır biçimde inşa etmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Domain-Driven Design (DDD) mimarisinde **Aggregate Root** (örneğin `ServiceRequest`) iş kurallarını ve değişmezleri (*invariants*) korur; ancak tek başına veritabanı işlemini başlatmaz, kimlik doğrulama bağlamını çözmez veya dış dünyaya olay yayınlamaz. Bu orkestrasyon sorumluluğu **Application Service** (Uygulama Servisi) katmanına aittir.

`TeklifAkışı` platformunda bir müşterinin hizmet talebini taslaktan çıkarıp tekliflere açması (`PublishServiceRequest`) kritik bir sistem eşiğidir. Bu eşikte üç temel mühendislik problemini aynı anda çözmemiz gerekir:

1. **İnce Uygulama Servisi, Zengin Alan Modeli:** İş kuralları (örneğin bütçe aralığının geçerliliği, en az 30 karakterlik açıklama, kategorinin aktifliği) uygulama servisine dağılmamalı; `ServiceRequest.publish(...)` alan metodunun içinde kapsüllenmelidir.
2. **Ağ Tekrarlarına Karşı İdempotency:** Mobil veya web istemcisi zayıf bağlantıda aynı "Talebi Yayınla" isteğini iki kez gönderebilir. Aynı `Idempotency-Key` ile gelen tekrar istekleri ikinci bir talep yayınlamamalı ve ikinci kez `ServiceRequestPublishedEvent` üretmemelidir.
3. **Atomik Durum ve Olay Tutarlılığı (Transactional Outbox):** Talep veritabanında `PUBLISHED` durumuna geçerken yayınlanan `ServiceRequestPublishedEvent`, Spring Modulith'in `event_publication` tablosuna **aynı veritabanı işlemi (transaction)** içinde yazılır. Böylece "talep kaydedildi ama eşleştirme motoru haberdar olmadı" türünden çift yazma (*dual-write*) tutarsızlıkları ortadan kalkar.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Simon Martinelli'nin Spec-Driven Development (SDD) yaklaşımı doğrultusunda, tek satır uygulama servisi kodu yazmadan önce kullanım senaryosunun sözleşmesini `specs/requests/uc-01-publish-service-request.md` dosyasında donduruyoruz:

```markdown
# UC-01: Hizmet Talebi Yayınlama (PublishServiceRequest)

## Aktör
- Doğrulanmış Müşteri (`CustomerId`)

## Ön Koşullar (Preconditions)
1. Talep `DRAFT` durumunda olmalıdır.
2. İsteği yapan `customerId`, talebin sahibi olmalıdır (sahiplik kontrolü).
3. `Idempotency-Key` başlığı boş olamaz (UUID v4 veya v7).

## İş Kuralları ve Değişmezler (Invariants)
- Başlık 10-120 karakter, açıklama 30-2000 karakter aralığında olmalıdır.
- `budgetRange.min <= budgetRange.max` ve `min > 0` olmalıdır.
- `deadline` şu andan en az 24 saat, en fazla 90 gün sonra olmalıdır.

## Son Koşullar (Postconditions)
- Talep durumu `PUBLISHED` olur ve `publishedAt` zaman damgası atanır.
- Aynı transaction içinde `ServiceRequestPublishedEvent` yayınlanır.
- Aynı `Idempotency-Key` ile gelen tekrar istekleri yeni olay üretmeden mevcut sonucu döner.
```

### Mimari Tasarım Kararı (ADR-014)

- **Tek Sorumluluklu Use Case Sınıfı:** Dev `ServiceRequestService` sınıfları yerine her kullanım senaryosu kendi sınıfında (`PublishServiceRequestUseCase`) yaşar.
- **Komut Nesnesi Olarak Java 25 `record`:** Değişmez (*immutable*) komut nesneleri kompakt yapıcı (*compact constructor*) içinde temel yapısal doğrulamaları (null/boş kontrolü) anında reddeder.
- **Modül Dışı Sözleşme:** `ServiceRequestPublishedEvent` yalnızca ilkel tipler ve `shared` Value Object'lerini taşır; `ServiceRequest` entity'sinin kendisini asla dışarı sızdırmaz.

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Komut, Sonuç ve Modül Olayı Sözleşmeleri

`com.teklifakisi.requests` kök paketinde dış dünyaya açık olay kaydını, `com.teklifakisi.requests.application` paketinde ise komut ve sonuç nesnelerini tanımlıyoruz:

```java
package com.teklifakisi.requests;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

/**
 * requests modülünün dışa açık (public API) alan olayı.
 * matching ve notifications modülleri bu olayı asenkron dinler.
 */
public record ServiceRequestPublishedEvent(
        UUID eventId,
        UUID requestId,
        UUID customerId,
        String categoryCode,
        String cityCode,
        String districtCode,
        BigDecimal minBudget,
        BigDecimal maxBudget,
        String currency,
        Instant deadline,
        Instant publishedAt
) {
}
```

Komut nesnesi ve yanıt nesnesi:

```java
package com.teklifakisi.requests.application;

import java.time.Instant;
import java.util.Objects;
import java.util.UUID;

public record PublishServiceRequestCommand(
        UUID requestId,
        UUID actorCustomerId,
        String idempotencyKey,
        Instant requestedAt
) {
    public PublishServiceRequestCommand {
        Objects.requireNonNull(requestId, "requestId boş olamaz");
        Objects.requireNonNull(actorCustomerId, "actorCustomerId boş olamaz");
        if (idempotencyKey == null || idempotencyKey.isBlank()) {
            throw new IllegalArgumentException("idempotencyKey zorunludur");
        }
        Objects.requireNonNull(requestedAt, "requestedAt boş olamaz");
    }
}
```

```java
package com.teklifakisi.requests.application;

import java.time.Instant;
import java.util.UUID;

public record PublishServiceRequestResult(
        UUID requestId,
        String status,
        Instant publishedAt,
        boolean idempotentReplay
) {
}
```

### 3.2. İdempotency Tablosu ve Koruma Mekanizması

PostgreSQL üzerinde `requests` modülüne ait şemada benzersiz anahtar kısıtıyla idempotency kaydı tutuyoruz:

```sql
CREATE TABLE requests_idempotency_keys (
    idempotency_key VARCHAR(128) PRIMARY KEY,
    request_id      UUID         NOT NULL,
    published_at    TIMESTAMPTZ  NOT NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);

CREATE INDEX idx_requests_idem_request_id
    ON requests_idempotency_keys (request_id);
```

### 3.3. Application Service (`PublishServiceRequestUseCase`)

Uygulama servisi; idempotency kontrolünü yapar, aggregate'i yükler, sahiplik ve alan kurallarını aggregate üzerinden çalıştırır, kaydeder ve Spring `ApplicationEventPublisher` ile olayı yayınlar:

```java
package com.teklifakisi.requests.application;

import com.teklifakisi.requests.ServiceRequestPublishedEvent;
import com.teklifakisi.requests.domain.ServiceRequest;
import com.teklifakisi.requests.domain.ServiceRequestRepository;
import com.teklifakisi.requests.domain.UnauthorizedRequestAccessException;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.UUID;

@Service
public class PublishServiceRequestUseCase {

    private final ServiceRequestRepository repository;
    private final RequestIdempotencyStore idempotencyStore;
    private final ApplicationEventPublisher eventPublisher;

    public PublishServiceRequestUseCase(
            ServiceRequestRepository repository,
            RequestIdempotencyStore idempotencyStore,
            ApplicationEventPublisher eventPublisher) {
        this.repository = repository;
        this.idempotencyStore = idempotencyStore;
        this.eventPublisher = eventPublisher;
    }

    @Transactional
    public PublishServiceRequestResult execute(PublishServiceRequestCommand command) {
        var existing = idempotencyStore.findByKey(command.idempotencyKey());
        if (existing.isPresent()) {
            var record = existing.get();
            return new PublishServiceRequestResult(
                    record.requestId(), "PUBLISHED", record.publishedAt(), true);
        }

        ServiceRequest request = repository.findById(command.requestId())
                .orElseThrow(() -> new ServiceRequestNotFoundException(command.requestId()));

        if (!request.customerId().equals(command.actorCustomerId())) {
            throw new UnauthorizedRequestAccessException(
                    command.requestId(), command.actorCustomerId());
        }

        // Tüm alan değişmezleri Aggregate Root içinde doğrulanır
        request.publish(command.requestedAt());
        repository.save(request);

        idempotencyStore.save(
                command.idempotencyKey(), request.id(), request.publishedAt());

        eventPublisher.publishEvent(new ServiceRequestPublishedEvent(
                UUID.randomUUID(),
                request.id(),
                request.customerId(),
                request.categoryCode(),
                request.location().cityCode(),
                request.location().districtCode(),
                request.budgetRange().min(),
                request.budgetRange().max(),
                request.budgetRange().currency(),
                request.deadline(),
                request.publishedAt()
        ));

        return new PublishServiceRequestResult(
                request.id(), request.status().name(), request.publishedAt(), false);
    }
}
```

> **Not:** `idempotencyStore.save(...)` aynı `@Transactional` bloğu içindedir. Eşzamanlı iki istek aynı `idempotencyKey` ile yarışırsa, PostgreSQL `PRIMARY KEY` kısıtı ikinci işlemi `DataIntegrityViolationException` ile engeller; REST katmanı bunu yakalayıp ilk işlemin sonucunu güvenle döner.

## 4. Doğrulama, Test ve Korkuluklar

Spring Modulith'in `@ApplicationModuleTest` anotasyonu ve `Scenario` API'si, yalnızca `requests` modülünü ayağa kaldırarak hem işlem sınırını hem de yayınlanan olayın içeriğini deterministik biçimde doğrular:

```java
package com.teklifakisi.requests;

import com.teklifakisi.requests.application.PublishServiceRequestCommand;
import com.teklifakisi.requests.application.PublishServiceRequestUseCase;
import com.teklifakisi.requests.domain.BudgetRange;
import com.teklifakisi.requests.domain.Location;
import com.teklifakisi.requests.domain.ServiceRequest;
import com.teklifakisi.requests.domain.ServiceRequestRepository;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.modulith.test.ApplicationModuleTest;
import org.springframework.modulith.test.Scenario;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

@ApplicationModuleTest
class PublishServiceRequestModuleTest {

    @Autowired
    PublishServiceRequestUseCase useCase;

    @Autowired
    ServiceRequestRepository repository;

    @Test
    void shouldPublishDraftRequestAndEmitEventExactlyOnce(Scenario scenario) {
        UUID customerId = UUID.randomUUID();
        Instant now = Instant.now();
        ServiceRequest draft = ServiceRequest.createDraft(
                customerId,
                "Bireysel Bilişsel Davranışçı Terapi Desteği",
                "Haftada bir online görüşme ile kaygı yönetimi konusunda destek arıyorum.",
                "PSIKOLOJI_BDT",
                new Location("34", "KADIKOY"),
                new BudgetRange(new BigDecimal("1500"), new BigDecimal("2500"), "TRY"),
                now.plus(7, ChronoUnit.DAYS)
        );
        repository.save(draft);

        String idemKey = "req-pub-" + UUID.randomUUID();
        var cmd = new PublishServiceRequestCommand(draft.id(), customerId, idemKey, now);

        scenario.stimulate(() -> useCase.execute(cmd))
                .andWaitForEventOfType(ServiceRequestPublishedEvent.class)
                .matching(e -> e.requestId().equals(draft.id())
                        && e.categoryCode().equals("PSIKOLOJI_BDT"))
                .toArriveAndVerify((event, result) -> {
                    assertThat(result.idempotentReplay()).isFalse();
                    assertThat(result.status()).isEqualTo("PUBLISHED");
                    assertThat(event.maxBudget()).isEqualByComparingTo("2500");
                });

        // Aynı idempotency anahtarıyla tekrar çağrı yeni olay üretmemelidir
        var replayResult = useCase.execute(cmd);
        assertThat(replayResult.idempotentReplay()).isTrue();
    }
}
```

### Mimari Korkuluklar (Guardrails)

- **ArchUnit Kuralı:** `..application..` paketindeki Use Case sınıfları başka modüllerin `internal` veya `domain` paketlerine doğrudan bağımlı olamaz.
- **Kapsam Kuralı:** Her `UseCase` için mutlu yol (*happy path*), sahiplik ihlali, geçersiz durum geçişi ve idempotent tekrar testleri CI boru hattında zorunludur.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste elde ettiklerimiz:
- [x] `PublishServiceRequestCommand` ve `ServiceRequestPublishedEvent` sözleşmelerini Java 25 `record` olarak tasarladık.
- [x] İdempotency korumalı, tek transaction sınırlı `PublishServiceRequestUseCase` uygulama servisini yazdık.
- [x] Spring Modulith `Scenario` API ile olay yayınını izole modül testiyle doğruladık.

Talep artık yayında ve sistem çapında duyuruldu. Bir sonraki derste (**Ders 6.2**), uzmanların bu talebe teklif sunma, teklifini revize etme ve geri çekme akışlarını `proposals` modülü içinde inşa edeceğiz.
