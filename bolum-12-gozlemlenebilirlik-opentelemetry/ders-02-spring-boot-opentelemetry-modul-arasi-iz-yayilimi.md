# Ders 12.2: Spring Boot + OpenTelemetry ile Modüller Arası İz Yayılımı (Context Propagation)

> **Hedef:** TeklifAkışı'nın Spring Modulith modülleri arasında, asenkron `@ApplicationModuleListener` olay sınırlarında, Transactional Outbox akışında ve Java 25 Virtual Thread'lerinde W3C `traceparent` bağlamının kopmadan yayılmasını sağlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

TeklifAkışı'nda bir müşteri yeni bir hizmet talebi yayınladığında (`POST /api/v1/requests`), istek tek bir senkron metot çağrısında bitmez:

1. `request` modülü talebi PostgreSQL'e kaydeder ve `RequestPublishedEvent` domain olayını yayınlar.
2. Spring Modulith'in Event Publication Registry (Outbox) mekanizması olayı kalıcı hale getirir.
3. İşlem (transaction) commit olduktan sonra `matching` modülündeki `@ApplicationModuleListener` olayı ayrı bir iş parçacığında (Virtual Thread) tüketir ve uygun tedarikçileri skorlar.
4. `notification` modülü eşleşen tedarikçilere bildirim gönderir.

Eğer **Bağlam Yayılımı (Context Propagation)** doğru yapılandırılmazsa, bu dört adım dağıtık izleme aracında (Grafana Tempo) dört kopuk iz (orphan trace) olarak görünür. Bir müşterinin "Talebi açtım ama tedarikçilere neden 12 saniye geç düştü?" sorusunu yanıtlamak imkânsızlaşır.

Bu kopukluğu önlemek için üç mekanizmanın uyum içinde çalışması gerekir:
- **W3C Trace Context (`traceparent`):** İz kimliğini (`trace-id`), üst span kimliğini (`parent-id`) ve örnekleme bayrağını (`trace-flags`) standart başlık formatında (`00-<traceId>-<spanId>-01`) taşır.
- **`spring-modulith-observability`:** Spring Modulith'in dahili olay yayını ve dinleyici çağrılarını otomatik olarak Micrometer `Observation` sarmalayıcılarıyla donatır.
- **Micrometer Context Propagation + Virtual Threads:** `ThreadLocal` tabanlı iz bağlamının `TaskDecorator` ve `ContextPropagatingTaskDecorator` aracılığıyla asenkron Virtual Thread yürütücülerine ve Outbox payload üstbilgilerine aktarılmasını sağlar.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nın `specs/observability/trace-propagation.md` dosyasında modüller arası iz bütünlüğü kuralını şöyle tanımlıyoruz:

```markdown
# SPEC-OBS-002: Modüller Arası ve Asenkron İz Yayılımı

## Kapsam
HTTP giriş noktasından başlayıp `request` -> `matching` -> `notification` modüllerine
uzanan tüm senkron ve asenkron akışlar.

## Zorunlu Davranışlar
1. HTTP isteği `traceparent` başlığı içeriyorsa mevcut trace devam ettirilir; içermiyorsa
   yeni bir W3C 128-bit `traceId` oluşturulur.
2. Her Spring Modulith modül geçişi (`@ApplicationModuleListener`) yeni bir alt Span
   (`Span.Kind.CONSUMER`) olarak kaydedilir ve aynı `traceId` altında hiyerarşik görünür.
3. Outbox üzerinden yeniden denenmiş (retry) olaylar, orijinal yayının `traceparent`
   bağlamını **Span Link** olarak korur; böylece orijinal talep ile geç işlenen olay
   arasındaki nedensellik zinciri kaybolmaz.
4. Virtual Thread kullanan `@Async` veya `StructuredTaskScope` görevlerinde mevcut
   `Observation` bağlamı eksiksiz devralınır.
```

Tasarım kararı olarak Spring Boot'un resmi Micrometer Tracing + OpenTelemetry köprüsünü (`micrometer-tracing-bridge-otel` + `opentelemetry-exporter-otlp`) ve `spring-modulith-observability` bağımlılığını kullanıyoruz. Böylece Java Agent'a (bytecode enjeksiyonuna) bağımlı kalmadan, doğrudan Spring yaşam döngüsüyle entegre, deterministik ve test edilebilir bir izleme hattı kuruyoruz.

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: Maven Bağımlılıkları ve `application.yml` Yapılandırması

`pom.xml` içine OpenTelemetry OTLP ihracatçısı, Micrometer köprüsü ve Spring Modulith gözlemlenebilirlik starter'ını ekleyelim:

```xml
<dependencies>
    <dependency>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-actuator</artifactId>
    </dependency>
    <dependency>
        <groupId>io.micrometer</groupId>
        <artifactId>micrometer-tracing-bridge-otel</artifactId>
    </dependency>
    <dependency>
        <groupId>io.opentelemetry</groupId>
        <artifactId>opentelemetry-exporter-otlp</artifactId>
    </dependency>
    <dependency>
        <groupId>org.springframework.modulith</groupId>
        <artifactId>spring-modulith-observability</artifactId>
    </dependency>
    <dependency>
        <groupId>io.micrometer</groupId>
        <artifactId>context-propagation</artifactId>
    </dependency>
</dependencies>
```

`application.yml` içinde OTLP uç noktasını, W3C yayılım standardını ve Virtual Thread desteğini etkinleştirelim:

```yaml
spring:
  application:
    name: teklifakisi-platform
  threads:
    virtual:
      enabled: true

management:
  tracing:
    enabled: true
    sampling:
      probability: 1.0 # Üretimde OTel Collector tail-sampling ile yönetilir
    propagation:
      type: w3c
  otlp:
    tracing:
      endpoint: ${OTEL_EXPORTER_OTLP_TRACES_ENDPOINT:http://localhost:4318/v1/traces}
      timeout: 3s
  observations:
    annotations:
      enabled: true
```

### Adım 2: Virtual Thread Executor için Bağlam Yayılımı Yapılandırması

Spring `@Async` ve `@ApplicationModuleListener` çağrılarının Virtual Thread'lerde çalışırken `Observation` ve `MDC` bağlamını kaybetmemesi için `ContextPropagatingTaskDecorator` kaydedelim:

```java
package com.teklifakisi.shared.observability;

import io.micrometer.observation.ObservationRegistry;
import io.micrometer.observation.aop.ObservedAspect;
import org.springframework.boot.task.SimpleAsyncTaskExecutorBuilder;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.task.AsyncTaskExecutor;
import org.springframework.core.task.support.ContextPropagatingTaskDecorator;

@Configuration
public class TracingAsyncConfig {

    @Bean
    ObservedAspect observedAspect(ObservationRegistry observationRegistry) {
        return new ObservedAspect(observationRegistry);
    }

    @Bean(name = "applicationTaskExecutor")
    AsyncTaskExecutor virtualThreadTracingExecutor(SimpleAsyncTaskExecutorBuilder builder) {
        return builder
                .virtualThreads(true)
                .threadNamePrefix("teklif-vt-")
                .taskDecorator(new ContextPropagatingTaskDecorator())
                .build();
    }
}
```

### Adım 3: `@Observed` ve Outbox Sınırında `traceparent` Taşıma

Bir talep yayınlandığında `RequestPublishedEvent` içine isteğe bağlı `traceparent` üstbilgisini ekleyip, `matching` modülündeki dinleyicide `@Observed` ile otomatik alt span oluşturalım:

```java
package com.teklifakisi.request.api;

import java.time.Instant;
import java.util.UUID;

public record RequestPublishedEvent(
        UUID requestId,
        String categoryCode,
        String cityCode,
        String tenantId,
        String traceparent,
        Instant occurredAt
) {}
```

```java
package com.teklifakisi.matching.internal;

import com.teklifakisi.request.api.RequestPublishedEvent;
import io.micrometer.observation.annotation.Observed;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Component;

@Component
class RequestMatchingListener {

    private static final Logger log = LoggerFactory.getLogger(RequestMatchingListener.class);
    private final CandidateMatcherService matcherService;

    RequestMatchingListener(CandidateMatcherService matcherService) {
        this.matcherService = matcherService;
    }

    @ApplicationModuleListener
    @Observed(
            name = "teklifakisi.matching.on_request_published",
            contextualName = "match-providers-for-request",
            lowCardinalityKeyValues = {"module", "matching"}
    )
    void on(RequestPublishedEvent event) {
        log.info("Talep eşleştirme başlatıldı requestId={} category={}",
                event.requestId(), event.categoryCode());
        matcherService.matchAndNotify(event.requestId(), event.categoryCode(), event.cityCode());
    }
}
```

Outbox olayının yeniden denendiği (retry) durumlarda orijinal `traceparent` başlığını W3C `TextMapPropagator` ile ayrıştırıp mevcut span'a `SpanLink` ekleyen yardımcı bileşen:

```java
package com.teklifakisi.shared.observability;

import io.opentelemetry.api.GlobalOpenTelemetry;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanContext;
import io.opentelemetry.context.Context;
import io.opentelemetry.context.propagation.TextMapGetter;
import org.springframework.stereotype.Component;

import java.util.Map;

@Component
public class TraceContextExtractor {

    private static final TextMapGetter<Map<String, String>> MAP_GETTER = new TextMapGetter<>() {
        @Override
        public Iterable<String> keys(Map<String, String> carrier) {
            return carrier.keySet();
        }

        @Override
        public String get(Map<String, String> carrier, String key) {
            return carrier == null ? null : carrier.get(key);
        }
    };

    public SpanContext extractParentContext(String traceparent) {
        if (traceparent == null || traceparent.isBlank()) {
            return SpanContext.getInvalid();
        }
        Context extracted = GlobalOpenTelemetry.getPropagators()
                .getTextMapPropagator()
                .extract(Context.root(), Map.of("traceparent", traceparent), MAP_GETTER);
        return Span.fromContext(extracted).getSpanContext();
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Modüller arası iz yayılımının gerçekten aynı `traceId` altında toplandığını `SpringBootTest` + OpenTelemetry `InMemorySpanExporter` ile entegrasyon testinde doğruluyoruz:

```java
package com.teklifakisi.observability;

import com.teklifakisi.request.application.PublishRequestCommand;
import com.teklifakisi.request.application.PublishRequestUseCase;
import io.opentelemetry.sdk.testing.exporter.InMemorySpanExporter;
import io.opentelemetry.sdk.trace.data.SpanData;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;

import java.time.Duration;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.awaitility.Awaitility.await;

@SpringBootTest
@Import(InMemoryTracingTestConfig.class)
class ModuleTracePropagationIT {

    @Autowired
    PublishRequestUseCase publishRequestUseCase;

    @Autowired
    InMemorySpanExporter spanExporter;

    @BeforeEach
    void setUp() {
        spanExporter.reset();
    }

    @Test
    void shouldPropagateSameTraceIdAcrossRequestAndMatchingModules() {
        publishRequestUseCase.execute(
                new PublishRequestCommand("tenant-42", "YAZILIM", "34", "Kurumsal Web Yenileme"));

        await().atMost(Duration.ofSeconds(5)).untilAsserted(() -> {
            List<SpanData> spans = spanExporter.getFinishedSpanItems();
            var matchingSpan = spans.stream()
                    .filter(s -> s.getName().contains("match-providers-for-request"))
                    .findFirst();
            var publishSpan = spans.stream()
                    .filter(s -> s.getName().contains("teklifakisi.request.publish"))
                    .findFirst();

            assertThat(publishSpan).isPresent();
            assertThat(matchingSpan).isPresent();
            assertThat(matchingSpan.get().getTraceId())
                    .isEqualTo(publishSpan.get().getTraceId());
        });
    }
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste TeklifAkışı'nın modüler monolit sınırları içinde dağıtık iz bütünlüğünü güvence altına aldık:
- `spring-modulith-observability` ve Micrometer OTel köprüsü ile W3C `traceparent` standardını devreye aldık.
- `ContextPropagatingTaskDecorator` sayesinde Virtual Thread yürütücülerinde bağlam kaybını ortadan kaldırdık.
- `InMemorySpanExporter` ve Awaitility ile modüller arası aynı `traceId` garantisini CI hattında test edilebilir hale getirdik.

Bir sonraki ders olan **Ders 12.3**'te, teknik altyapı metriklerinin ötesine geçerek **Golden Signals** ve TeklifAkışı'na özgü **Domain KPI'larını** (teklif dönüşüm oranı, eşleşme süresi, yüksek kardinalite koruması ve Exemplars) tasarlayacağız.
