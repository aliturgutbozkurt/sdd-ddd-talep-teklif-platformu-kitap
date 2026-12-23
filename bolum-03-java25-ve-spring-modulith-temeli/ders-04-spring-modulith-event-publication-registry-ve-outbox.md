# Ders 3.4: Spring Modulith Event Publication Registry ve Transactional Outbox Kalıbı

> **Hedef:** Modüller arası gevşek bağlılığı veri kaybı riski olmadan sağlamak için Spring Modulith'in Event Publication Registry mekanizmasını, `@ApplicationModuleListener` anotasyonunu, PostgreSQL `event_publication` tablosunu ve `IncompleteEventPublications` ile başarısız olayların yeniden işlenmesini uygulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir hizmet talebi yayınlandığında (`requests`), TeklifAkışı'nda aynı anda birden fazla yan etki tetiklenir:
1. `matching` modülü uygun tedarikçileri skorlayıp eşleştirme adayları üretir.
2. `notifications` modülü eşleşen tedarikçilere bildirim gönderir.

Bu yan etkileri `PublishServiceRequestUseCase` içinde senkron olarak çağırmak üç ciddi problem doğurur:
- **Sıkı Bağlılık:** `requests` modülü `matching` ve `notifications` modüllerini doğrudan tanımak zorunda kalır.
- **Kırılganlık:** E-posta sunucusu veya bildirim servisi geçici olarak yavaşladığında/çöktüğünde müşterinin talep oluşturma işlemi de geri alınır (rollback).
- **Kayıp Olay Riski (Dual-Write Problem):** Standart `@EventListener` + `@Async` kullanıldığında, veritabanı işlemi commit edildikten hemen sonra JVM çökerse veya dinleyici hata fırlatırsa olay sonsuza dek kaybolur.

**Transactional Outbox Kalıbı** bu sorunu kesin olarak çözer: İş verisi (ör. `service_requests` tablosuna ekleme) ile yayınlanacak olay kaydı (`event_publication` tablosuna ekleme) **aynı ACID veritabanı işlemi (transaction)** içinde commit edilir. Spring Modulith, bu kalıbı dışarıdan ekstra bir altyapı (Debezium vb.) kurmaya gerek kalmadan doğrudan `spring-modulith-starter-jdbc` ile hazır sunar:

- Olay yayınlandığında Spring Modulith, olayı dinleyen her `@ApplicationModuleListener` için `event_publication` tablosuna bir kayıt açar (`completion_date = NULL`).
- Ana işlem commit olduğunda her dinleyici kendi yeni işleminde (`REQUIRES_NEW`) ve ayrı bir iş parçacığında asenkron olarak çalışır.
- Dinleyici başarıyla tamamlandığında `completion_date` doldurulur.
- Dinleyici hata alırsa veya sunucu yeniden başlarsa kayıt tamamlanmamış olarak kalır ve `IncompleteEventPublications` üzerinden güvenle yeniden işlenir (at-least-once delivery).

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

```markdown
# SPEC-EVENTS-001: Güvenilir Modüller Arası Olay İletimi

## Akış
- `requests` modülü `ServiceRequestPublished` olayını kendi `@Transactional`
  işlemi içinde `ApplicationEventPublisher` ile yayınlar.
- `matching` ve `notifications` modülleri bu olayı `@ApplicationModuleListener`
  ile bağımsız işlemlerde tüketir.

## Değişmezler (Invariants)
1. Talep kaydı commit edilmeden hiçbir dinleyici olayı görmemelidir.
2. Dinleyicilerden biri (ör. `notifications`) hata verse dahi talep yayını
   geri alınmamalı ve diğer dinleyiciler (`matching`) etkilenmemelidir.
3. Tamamlanmamış (`completion_date IS NULL`) olaylar 5 dakikadan uzun süre
   beklerse zamanlanmış kurtarma görevi tarafından yeniden denenmelidir.
4. Tüm dinleyiciler **idempotent** (aynı `requestId` / olay ID'si tekrar
   geldiğinde çift kayıt üretmeyen) biçimde tasarlanmalıdır.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Flyway Göçü: `event_publication` Tablosu

Üretim ortamında şemanın otomatik oluşturulmasına güvenmek yerine (`initialize-schema=false`), Spring Modulith JDBC Event Publication tablosunu Flyway ile açıkça yönetiyoruz (`src/main/resources/db/migration/V001__event_publication.sql`):

```sql
CREATE TABLE IF NOT EXISTS event_publication (
    id                     UUID                     NOT NULL,
    listener_id            TEXT                     NOT NULL,
    event_type             TEXT                     NOT NULL,
    serialized_event       TEXT                     NOT NULL,
    publication_date       TIMESTAMP WITH TIME ZONE NOT NULL,
    completion_date        TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS event_publication_serialized_event_hash_idx
    ON event_publication USING hash (serialized_event);

CREATE INDEX IF NOT EXISTS event_publication_by_completion_date_idx
    ON event_publication (completion_date);
```

### 3.2. `application.yml` Yapılandırması

Spring Modulith'in uygulama başlangıcında tamamlanmamış olayları otomatik yeniden yayınlamasını ve tamamlanan kayıtların belirli süre sonra temizlenmesini yapılandırıyoruz:

```yaml
spring:
  modulith:
    events:
      jdbc:
        schema-initialization:
          enabled: false
      republish-outstanding-events-on-restart: true
      completion-mode: UPDATE
  threads:
    virtual:
      enabled: true
```

### 3.3. `@ApplicationModuleListener` ile Gevşek Bağlı Dinleyici

`matching` modülü, `requests` modülünün iç detaylarını hiç bilmeden yalnızca `ServiceRequestPublished` olayını dinler. `@ApplicationModuleListener`, perde arkasında `@Async`, `@Transactional(propagation = REQUIRES_NEW)` ve `@TransactionalEventListener(phase = AFTER_COMMIT)` anotasyonlarını tek bir güvenli bileşimde sunar:

```java
package com.teklifakisi.matching.internal;

import com.teklifakisi.requests.ServiceRequestPublished;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Component;

@Component
class RequestMatchingListener {

    private static final Logger log = LoggerFactory.getLogger(RequestMatchingListener.class);

    private final ProviderMatchingService matchingService;

    RequestMatchingListener(ProviderMatchingService matchingService) {
        this.matchingService = matchingService;
    }

    @ApplicationModuleListener
    void on(ServiceRequestPublished event) {
        log.info("Talep için tedarikçi eşleştirmesi başlatılıyor: requestId={}, category={}",
                event.requestId(), event.categoryCode());

        // Idempotent işlem: Aynı requestId için daha önce eşleştirme yapıldıysa atla
        matchingService.generateCandidatesIdempotently(
                event.requestId(),
                event.categoryCode(),
                event.maxBudget()
        );
    }
}
```

### 3.4. Başarısız Olayların Yeniden İşlenmesi (`IncompleteEventPublications`)

Ağ kesintisi veya harici SMTP/SMS hatası nedeniyle tamamlanamayan olayları periyodik olarak yeniden denemek için `shared` veya operasyonel altyapı bileşeninde bir kurtarma zamanlayıcısı tanımlarız:

```java
package com.teklifakisi.shared.internal;

import java.time.Duration;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.modulith.events.IncompleteEventPublications;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

@Component
class OutboxRecoveryScheduler {

    private static final Logger log = LoggerFactory.getLogger(OutboxRecoveryScheduler.class);

    private final IncompleteEventPublications incompleteEvents;

    OutboxRecoveryScheduler(IncompleteEventPublications incompleteEvents) {
        this.incompleteEvents = incompleteEvents;
    }

    @Scheduled(fixedDelayString = "PT2M")
    void retryStaleEvents() {
        log.debug("Tamamlanmamış outbox olayları kontrol ediliyor...");
        incompleteEvents.resubmitIncompletePublicationsOlderThan(Duration.ofMinutes(5));
    }
}
```

Ayrıca belirli bir süreden eski tamamlanmış kayıtları (`CompletedEventPublications`) arşivlemek veya temizlemek için benzer bir bakım işi eklenerek `event_publication` tablosunun şişmesi önlenir.

## 4. Doğrulama, Test ve Korkuluklar

Spring Modulith'in `@ApplicationModuleTest` ve `Scenario` API'si, asenkron olay akışlarını `Thread.sleep` gibi kırılgan beklemeler olmadan deterministik biçimde test etmemizi sağlar:

```java
package com.teklifakisi.requests;

import com.teklifakisi.shared.Money;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.modulith.test.ApplicationModuleTest;
import org.springframework.modulith.test.Scenario;

import static org.assertj.core.api.Assertions.assertThat;

@ApplicationModuleTest
class ServiceRequestPublicationIntegrationTest {

    @Autowired
    PublishServiceRequestFacade facade;

    @Test
    void shouldPublishOutboxEventWhenRequestIsPublished(Scenario scenario) {
        UUID requestId = UUID.randomUUID();
        UUID customerId = UUID.randomUUID();

        scenario.stimulate(() -> facade.publish(
                        requestId, customerId, "WEB_TASARIM", Money.tryOf("45000.00")
                ))
                .andWaitForEventOfType(ServiceRequestPublished.class)
                .matching(event -> event.requestId().equals(requestId))
                .toArriveAndVerify(event -> {
                    assertThat(event.categoryCode()).isEqualTo("WEB_TASARIM");
                    assertThat(event.maxBudget()).isEqualTo(Money.tryOf("45000.00"));
                });
    }
}
```

Bu test, yalnızca `requests` modülünü ayağa kaldırır (tüm uygulamayı değil!), işlemi commit eder ve `ServiceRequestPublished` olayının gerçekten yayınlandığını doğrular.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste modüller arası güvenilir asenkron iletişimi kurduk:
- [x] Dual-write problemini ve Transactional Outbox kalıbının neden kritik olduğunu inceledik.
- [x] Flyway ile PostgreSQL `event_publication` tablosunu ve indekslerini tanımladık.
- [x] `@ApplicationModuleListener` ile `matching` modülünü `requests` modülünden tamamen gevşek bağlı hale getirdik.
- [x] `IncompleteEventPublications` ile başarısız olayların otomatik yeniden işlenmesini ve `Scenario` API ile deterministik olay testini uyguladık.

Şimdi Bölüm 3'ün finalinde tüm bu kuralları yapay zekâ destekli geliştirme döngüsüyle birleştiriyoruz. **Ders 3.5**'te SDD spesifikasyonunu Claude Code'a verip modül iskeletini ürettirecek, kasıtlı bir modül ihlalinin `ApplicationModules.verify()` kapısı tarafından nasıl yakalandığını ve Claude'un hatayı otomatik olarak nasıl düzelttiğini adım adım göreceğiz.
