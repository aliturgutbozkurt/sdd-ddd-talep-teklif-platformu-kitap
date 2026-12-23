# Ders 11.2: Java 25 Virtual Threads (Project Loom), Structured Concurrency ve Scoped Values

> **Hedef:** Java 25'in olgunlaşmış Virtual Threads (JEP 491 pinning giderimi dahil), Structured Concurrency (JEP 505) ve Scoped Values (JEP 506) özelliklerini kullanarak TeklifAkışı'nda yüksek eşzamanlı, iptal edilebilir ve güvenli paralel uzman doğrulama akışları kurmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Geleneksel Java uygulamalarında her HTTP isteği bir işletim sistemi iş parçacığına (**Platform Thread**) bağlanır. Her platform thread yaklaşık 1 MB yığın (stack) belleği tüketir ve çekirdek düzeyinde bağlam değişimi (context switch) pahalıdır. Bu nedenle klasik Tomcat/Jetty havuzları 200–400 iş parçacığı ile sınırlanır. TeklifAkışı'nda bir talep oluşturulduğunda sistemin aynı anda birden fazla I/O işlemi (PostgreSQL sorgusu, uzman takvim uygunluğu, itibar puanı, bütçe/limit kontrolü) yapması gerekir. Platform thread bu I/O yanıtlarını beklerken CPU boşta kalır ancak iş parçacığı kilitlidir.

Reaktif programlama (WebFlux / Project Reactor) bu sorunu çözmeye çalışsa da, yığın izlerini (stack trace) okunamaz hale getirmesi, hata ayıklama zorluğu ve tüm ekibin zihinsel modelini altüst etmesi gibi ağır bedeller ödetir. **Java 25 Virtual Threads (Project Loom)**, klasik senkron (blocking) kodun okunabilirliğini korurken milyonlarca hafif iş parçacığını az sayıda taşıyıcı (carrier) platform thread üzerinde çoklayarak (M:N scheduling) bu ikilemi ortadan kaldırır.

Java 25'in bu alandaki üç kritik sıçraması şunlardır:

1. **Synchronized Pinning Giderimi (JEP 491 — Java 24'te girdi, Java 25 LTS'te standart):** Java 21'de bir Virtual Thread `synchronized` bloğu içinde I/O yaparsa taşıyıcı platform thread'e yapışıyor (**pinning**) ve ölçeklenebilirliği düşürüyordu. Java 25'te JVM monitörleri artık Virtual Thread'lerin `synchronized` blokları içinde de güvenle unmount olmasını sağlar; eski JDBC sürücüleri veya üçüncü parti kütüphaneler yüzünden `ReentrantLock` göçü zorunluluğu büyük ölçüde ortadan kalkmıştır.
2. **Structured Concurrency (JEP 505):** Bir üst görevden dallanan alt görevlerin (ör. uygunluk + itibar + bütçe kontrolü) yaşam döngüsünü tek bir sözcüksel kapsamda (`try-with-resources`) birleştirir. Alt görevlerden biri başarısız olursa diğerleri otomatik iptal edilir; yetim iş parçacığı (**thread leak**) imkansız hale gelir.
3. **Scoped Values (JEP 506 — Java 25'te Final):** `ThreadLocal` değiştirilebilir (mutable), sınırsız ömürlü ve milyonlarca Virtual Thread'e kopyalandığında bellek sızıntısına yol açabilen bir yapıdır. `ScopedValue` ise **değişmez (immutable)**, yalnızca belirli bir dinamik kapsam içinde geçerli ve alt Virtual Thread'lere O(1) maliyetle aktarılan modern bağlam (context) taşıyıcısıdır.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nda bir uzman bir talebe teklif sunmadan önce sistemin üç bağımsız kontrolü paralel olarak doğrulaması gerekir: (1) Uzman takvim/kota uygunluğu, (2) Uzman itibar/doğrulama skoru, (3) Talep sahibinin bütçe ve kredi/limit durumu.

```markdown
### SPEC-CONC-02: Paralel Teklif Ön-Doğrulama (Offer Pre-Validation Fan-Out)
- **Bounded Context:** `offer` (orchestration), sorgulanan modüller: `specialist`, `reputation`, `budget`
- **Eşzamanlılık Kuralı:**
  - Üç alt kontrol aynı anda Virtual Thread'ler üzerinde başlatılır.
  - **Fail-Fast (Hızlı Başarısızlık):** Herhangi bir alt kontrol hata fırlatırsa veya
    `400 ms` toplam SLA aşılırsa, devam eden diğer alt görevler anında iptal (interrupt) edilir.
  - **Bağlam Yayılımı:** `RequestContext` (`tenantId`, `correlationId`, `actorId`)
    `ScopedValue` ile tüm alt görevlere değişmez biçimde aktarılır.
- **Korkuluklar:**
  - Doğrudan `Executors.newCachedThreadPool()` veya `new Thread(...)` kullanımı yasaktır.
  - `ThreadLocal` yeni kodda kullanılmaz; yerine `ScopedValue` zorunludur.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: Spring Boot 4 / Java 25 Sanal İş Parçacığı Yapılandırması

`application.yml` dosyasında sanal iş parçacıklarını hem gömülü sunucu (Tomcat) hem de `@Async` / görev yürütücüleri için tek satırda etkinleştiriyoruz. HikariCP bağlantı havuzunun, Virtual Thread'lerin yüksek eşzamanlılığı altında veritabanını boğmaması için makul bir üst sınıra sabitlenmesi kritik bir mekanik sempati kuralıdır.

```yaml
spring:
  threads:
    virtual:
      enabled: true
  datasource:
    hikari:
      # Virtual Threads milyonlarca olabilir; ancak PostgreSQL CPU çekirdek sayısına göre
      # dar bir havuzda (ör. 20-40 bağlantı) en yüksek verimi verir.
      maximum-pool-size: 32
      connection-timeout: 3000
  task:
    execution:
      shutdown:
        await-termination: true
        await-termination-period: 15s
```

### Adım 2: `ThreadLocal` Yerine `ScopedValue` ile Değişmez Bağlam Taşıma

TeklifAkışı'nda her HTTP isteği bir `RequestContext` taşır. `ScopedValue` (JEP 506) sayesinde bu bağlam yalnızca `ScopedValue.where(...).call(...)` bloğu boyunca yaşar, dışarıdan değiştirilemez ve `StructuredTaskScope` tarafından açılan tüm alt Virtual Thread'lere otomatik miras bırakılır.

```java
package com.teklifakisi.shared.context;

import java.util.UUID;

public record RequestContext(
        String tenantId,
        String correlationId,
        UUID actorId) {

    public static final ScopedValue<RequestContext> CURRENT = ScopedValue.newInstance();

    public static RequestContext requireCurrent() {
        if (!CURRENT.isBound()) {
            throw new IllegalStateException("RequestContext mevcut yürütme kapsamında bağlı değil");
        }
        return CURRENT.get();
    }
}
```

Servlet filtresinde bağlamın güvenli bağlanması:

```java
package com.teklifakisi.shared.web;

import com.teklifakisi.shared.context.RequestContext;
import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.UUID;

public final class ScopedRequestContextFilter extends OncePerRequestFilter {

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain) throws ServletException, IOException {

        String tenantId = request.getHeader("X-Tenant-Id");
        String correlationId = request.getHeader("X-Correlation-Id");
        if (correlationId == null || correlationId.isBlank()) {
            correlationId = UUID.randomUUID().toString();
        }
        UUID actorId = extractAuthenticatedActor(request);

        var ctx = new RequestContext(
                tenantId != null ? tenantId : "default",
                correlationId,
                actorId);

        response.setHeader("X-Correlation-Id", correlationId);

        // Kapsam bittiğinde bağlam otomatik çözülür; ThreadLocal.remove() unutma riski sıfırdır!
        ScopedValue.where(RequestContext.CURRENT, ctx).run(() -> {
            try {
                filterChain.doFilter(request, response);
            } catch (IOException | ServletException e) {
                throw new UncheckedFilterException(e);
            }
        });
    }

    private UUID extractAuthenticatedActor(HttpServletRequest request) {
        Object attr = request.getAttribute("authenticatedActorId");
        return (attr instanceof UUID id) ? id : new UUID(0L, 0L);
    }

    private static final class UncheckedFilterException extends RuntimeException {
        UncheckedFilterException(Throwable cause) { super(cause); }
    }
}
```

### Adım 3: `StructuredTaskScope` (JEP 505) ile Paralel Uzman ve Bütçe Doğrulaması

Java 25'te `StructuredTaskScope.open(Joiner, config)` API'si ile hem hızlı başarısızlık (`allSuccessfulOrThrow`) hem de toplam zaman aşımı (timeout) tek bir okunabilir blokta yönetilir.

```java
package com.teklifakisi.offer.internal.validation;

import com.teklifakisi.shared.context.RequestContext;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.time.Duration;
import java.util.UUID;
import java.util.concurrent.StructuredTaskScope;
import java.util.concurrent.StructuredTaskScope.Joiner;
import java.util.concurrent.StructuredTaskScope.Subtask;

@Service
public class OfferPreValidationOrchestrator {

    private static final Logger log = LoggerFactory.getLogger(OfferPreValidationOrchestrator.class);
    private static final Duration VALIDATION_TIMEOUT = Duration.ofMillis(400);

    private final SpecialistAvailabilityPort availabilityPort;
    private final ReputationScorePort reputationPort;
    private final RequestBudgetPort budgetPort;

    public OfferPreValidationOrchestrator(
            SpecialistAvailabilityPort availabilityPort,
            ReputationScorePort reputationPort,
            RequestBudgetPort budgetPort) {
        this.availabilityPort = availabilityPort;
        this.reputationPort = reputationPort;
        this.budgetPort = budgetPort;
    }

    public PreValidationResult validateForOffer(UUID requestId, UUID specialistId, long proposedAmountMinor) {
        RequestContext ctx = RequestContext.requireCurrent();
        log.debug("Teklif ön-doğrulama başladı. correlationId={}, requestId={}",
                ctx.correlationId(), requestId);

        try (var scope = StructuredTaskScope.open(
                Joiner.allSuccessfulOrThrow(),
                cf -> cf.withName("offer-prevalidation-" + requestId)
                        .withTimeout(VALIDATION_TIMEOUT))) {

            Subtask<Boolean> availabilityTask = scope.fork(() -> {
                // ScopedValue.CURRENT bu alt Virtual Thread'de otomatik olarak erişilebilirdir!
                String corrId = RequestContext.requireCurrent().correlationId();
                return availabilityPort.isSpecialistAvailable(specialistId, corrId);
            });

            Subtask<Double> reputationTask = scope.fork(() ->
                    reputationPort.fetchTrustScore(specialistId));

            Subtask<Boolean> budgetTask = scope.fork(() ->
                    budgetPort.isWithinBudgetTolerance(requestId, proposedAmountMinor));

            // Tüm alt görevlerin bitmesini bekle; biri hata verirse veya 400ms aşılırsa
            // diğer alt görevler otomatik iptal edilir ve istisna fırlatılır.
            scope.join();

            return new PreValidationResult(
                    availabilityTask.get(),
                    reputationTask.get(),
                    budgetTask.get());

        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new OfferValidationException("Ön-doğrulama kesintiye uğradı", e);
        } catch (StructuredTaskScope.TimeoutException e) {
            throw new OfferValidationException("Ön-doğrulama 400ms SLA sınırını aştı", e);
        } catch (StructuredTaskScope.FailedException e) {
            throw new OfferValidationException("Alt doğrulama servisi hata döndü", e.getCause());
        }
    }

    public record PreValidationResult(boolean available, double trustScore, boolean withinBudget) {
        public boolean isEligible() {
            return available && trustScore >= 3.5 && withinBudget;
        }
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

1. **İptal ve Zaman Aşımı Testi:** `OfferPreValidationOrchestratorTest` içinde `reputationPort` yapay olarak 800 ms bekletilir; `validateForOffer` çağrısının ~400 ms içinde `OfferValidationException` fırlattığı ve diğer iki alt görevin `Thread.isInterrupted()` durumuna geçerek sonlandığı doğrulanır.
2. **Pinning Denetimi (JFR):** Java 25'te `synchronized` pinning çözülmüş olsa da, JNI veya `native` çağrılar hala taşıyıcı thread'i sabitleyebilir. CI yük testinde Java Flight Recorder ile `jdk.VirtualThreadPinned` olayı izlenir:
   ```bash
   java --enable-preview -XX:StartFlightRecording=filename=vt-audit.jfr,settings=profile \
     -jar target/teklifakisi.jar
   jfr print --events jdk.VirtualThreadPinned vt-audit.jfr
   ```
3. **Mimari Korkuluk (ArchUnit):** Uygulama kodunda yeni `ThreadLocal` tanımı yapılmadığını ve manuel `new Thread(...)` oluşturulmadığını denetleyen kural CI'da zorunlu kılınır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

- [x] `spring.threads.virtual.enabled=true` ile senkron kodun sadeliğini yüksek I/O ölçeklenebilirliğiyle birleştirdik.
- [x] Java 25'in JEP 491 kazanımıyla `synchronized` bloklarında pinning riskini ortadan kaldırdık.
- [x] `ScopedValue` (JEP 506) ile `RequestContext`'i değişmez, sızıntısız ve alt görevlere otomatik yayılan hale getirdik.
- [x] `StructuredTaskScope` (JEP 505) ile paralel uzman doğrulamalarını fail-fast ve 400 ms SLA güvencesi altına aldık.

Eşzamanlılık dar boğazını aştık; ancak saniyede binlerce eşzamanlı istek aktığında JVM belleği hızla dolar ve çöp toplayıcı (GC) duraklamaları p99.9 gecikmeyi bozabilir. Bir sonraki derste **Generational ZGC ve Compact Object Headers (JEP 519)** ile milisaniye altı (sub-millisecond) gecikme mimarisini inceleyeceğiz.
