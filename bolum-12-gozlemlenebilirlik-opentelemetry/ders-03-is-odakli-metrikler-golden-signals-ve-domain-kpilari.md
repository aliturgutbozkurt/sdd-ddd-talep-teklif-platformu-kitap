# Ders 12.3: İş Odaklı Metrikler (Golden Signals & Domain KPI'ları: Teklif Dönüşüm Oranı, Eşleşme Süresi)

> **Hedef:** Teknik Golden Signals metriklerini TeklifAkışı'nın iş hedeflerini yansıtan Domain KPI'larıyla birleştirmek; yüksek kardinalite (high-cardinality) patlamasını önleyen etiketleme disiplini kurmak ve Prometheus Exemplars ile metriklerden doğrudan izlere (traces) geçiş sağlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

CPU kullanımı %30, bellek kullanımı stabil ve HTTP 500 hata oranı %0 olabilir; ancak aynı anda tedarikçilerin teklif gönderme oranı son bir saatte %80 düşmüş olabilir. Yalnızca altyapı metriklerine bakan bir ekip bu iş krizini ancak müşteriler destek hattını aradığında fark eder.

Bu yüzden gözlemlenebilirlik katmanımızı iki tamamlayıcı düzeyde kurguluyoruz:

1. **Dört Altın Sinyal (Google SRE Golden Signals):**
   - **Latency (Gecikme):** Başarılı ve hatalı isteklerin yanıt süresi dağılımı (p50, p95, p99).
   - **Traffic (Trafik):** Saniyedeki istek/olay hacmi (`http_server_requests_seconds_count`).
   - **Errors (Hatalar):** 5xx yanıtları, başarısız Outbox yayınları, reddedilen iş kuralı ihlalleri.
   - **Saturation (Doygunluk):** HikariCP bağlantı havuzu doluluğu, JVM GC duraklamaları, Outbox bekleyen olay kuyruğu uzunluğu.
2. **Domain KPI'ları (İş Metrikleri):**
   - `teklifakisi.requests.published` (Counter): Kategori ve şehir bazlı yayınlanan talep sayısı.
   - `teklifakisi.proposals.submitted` (Counter): Gönderilen teklif sayısı ve para birimi.
   - `teklifakisi.matching.duration` (Timer / Histogram): Bir talebin yayınlanmasından ilk uygun tedarikçilerle eşleştirilmesine kadar geçen süre.
   - `teklifakisi.proposals.conversion_ratio` (Gauge / PromQL türetilmiş oran): Kabul edilen tekliflerin gönderilen tekliflere oranı.

### Yüksek Kardinalite (High-Cardinality) Tehlikesi

Prometheus gibi zaman serisi veritabanlarında her benzersiz etiket (tag/label) kombinasyonu ayrı bir zaman serisi (time series) oluşturur. Eğer bir metriğe `requestId`, `userId` veya `email` gibi sınırsız değer alan etiketler koyarsanız **kardinalite patlaması** yaşanır: Prometheus belleği tükenir (OOM) ve sorgular kilitlenir.

| Etiket Adı | Kardinalite | Metrik Etiketi Olabilir mi? | Nerede Kullanılmalı? |
| :--- | :--- | :--- | :--- |
| `category` (örn. 25 sabit kategori) | Düşük | Evet | Metrik + Span + Log |
| `outcome` (`SUCCESS`, `REJECTED`) | Düşük | Evet | Metrik + Span + Log |
| `request.id` (milyonlarca UUID) | Sınırsız | **ASLA** | Yalnızca Span Attribute + Log + Exemplar |
| `tenant.id` (on binlerce firma) | Yüksek | **ASLA** (veya sadece Top-N / tier) | Span Attribute + Log |

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/observability/domain-metrics.md` spesifikasyonumuz, hangi iş metriklerinin hangi etiketlerle ve hangi histogram kovalarıyla (SLA buckets) üretileceğini kesin biçimde tanımlar:

```markdown
# SPEC-OBS-003: TeklifAkışı İş Metrikleri ve Kardinalite Sözleşmesi

## Metrik Kataloğu
| Metrik Adı | Tip | İzin Verilen Etiketler | SLA Kovaları (Histogram) |
| :--- | :--- | :--- | :--- |
| `teklifakisi.requests.published` | Counter | `category`, `city_group` | - |
| `teklifakisi.proposals.submitted` | Counter | `category`, `currency` | - |
| `teklifakisi.proposals.accepted` | Counter | `category`, `currency` | - |
| `teklifakisi.matching.duration` | Timer | `category`, `strategy` | 50ms, 150ms, 500ms, 2s |

## Kardinalite Korkuluğu
- Hiçbir Micrometer metriği `id`, `email`, `tckn`, `ip` içeren etiket anahtarı taşıyamaz.
- `MeterFilter.maximumAllowableTags(...)` ile bir metrik ailesi en fazla 500 seri üretebilir.
- Prometheus scraping çıktısı OpenMetrics formatında **Exemplar** (`trace_id`, `span_id`) destekler.
```

Dönüşüm oranı (`conversion_ratio`) için uygulama belleğinde durum tutan (stateful) bir `Gauge` yerine, iki monoton artan sayaç (`teklifakisi_proposals_accepted_total` ve `teklifakisi_proposals_submitted_total`) üretip oranı Prometheus'ta zaman penceresine göre (`rate(...)`) hesaplamak çok daha doğrudur. Çünkü birden fazla uygulama örneği (pod) çalıştığında bellek içi oranlar yanlış toplanır, ancak sayaçlar matematiksel olarak toplanabilir (aggregatable).

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: Domain Metrikleri için `DomainMetricsRecorder`

Domain olaylarını dinleyerek iş metriklerini üreten, iş mantığından ayrıştırılmış (decoupled) bileşeni yazalım:

```java
package com.teklifakisi.shared.observability;

import com.teklifakisi.proposal.api.ProposalAcceptedEvent;
import com.teklifakisi.proposal.api.ProposalSubmittedEvent;
import com.teklifakisi.request.api.RequestPublishedEvent;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Component;

import java.time.Duration;
import java.util.Set;

@Component
public class DomainMetricsRecorder {

    private static final Set<String> ALLOWED_CATEGORIES = Set.of(
            "YAZILIM", "INSAAT", "LOJISTIK", "DANISMANLIK", "TASARIM", "DIGER");

    private final MeterRegistry meterRegistry;

    public DomainMetricsRecorder(MeterRegistry meterRegistry) {
        this.meterRegistry = meterRegistry;
    }

    @EventListener
    public void onRequestPublished(RequestPublishedEvent event) {
        Counter.builder("teklifakisi.requests.published")
                .description("Yayınlanan toplam hizmet talebi sayısı")
                .tag("category", normalizeCategory(event.categoryCode()))
                .tag("city_group", toCityGroup(event.cityCode()))
                .register(meterRegistry)
                .increment();
    }

    @EventListener
    public void onProposalSubmitted(ProposalSubmittedEvent event) {
        Counter.builder("teklifakisi.proposals.submitted")
                .description("Tedarikçiler tarafından gönderilen teklif sayısı")
                .tag("category", normalizeCategory(event.categoryCode()))
                .tag("currency", event.currencyCode())
                .register(meterRegistry)
                .increment();
    }

    @EventListener
    public void onProposalAccepted(ProposalAcceptedEvent event) {
        Counter.builder("teklifakisi.proposals.accepted")
                .description("Müşteri tarafından kabul edilen teklif sayısı")
                .tag("category", normalizeCategory(event.categoryCode()))
                .tag("currency", event.currencyCode())
                .register(meterRegistry)
                .increment();
    }

    public void recordMatchingDuration(String category, String strategy, Duration duration) {
        Timer.builder("teklifakisi.matching.duration")
                .description("Talep-tedarikçi eşleştirme süresi")
                .tag("category", normalizeCategory(category))
                .tag("strategy", strategy)
                .publishPercentileHistogram()
                .serviceLevelObjectives(
                        Duration.ofMillis(50),
                        Duration.ofMillis(150),
                        Duration.ofMillis(500),
                        Duration.ofSeconds(2))
                .register(meterRegistry)
                .record(duration);
    }

    private String normalizeCategory(String raw) {
        if (raw == null) return "DIGER";
        String upper = raw.toUpperCase();
        return ALLOWED_CATEGORIES.contains(upper) ? upper : "DIGER";
    }

    private String toCityGroup(String cityCode) {
        return switch (cityCode) {
            case "34" -> "ISTANBUL";
            case "06" -> "ANKARA";
            case "35" -> "IZMIR";
            default -> "ANADOLU_DIGER";
        };
    }
}
```

### Adım 2: Kardinalite Korkuluğu (`MeterFilter`) ve Exemplars Yapılandırması

Yanlışlıkla yüksek kardinaliteli bir etiket eklenirse sistemi koruyan `MeterFilter` yapılandırması:

```java
package com.teklifakisi.shared.observability;

import io.micrometer.core.instrument.Meter;
import io.micrometer.core.instrument.config.MeterFilter;
import io.micrometer.core.instrument.config.MeterFilterReply;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import java.util.Set;

@Configuration
public class MetricsCardinalityGuardConfig {

    private static final Logger log = LoggerFactory.getLogger(MetricsCardinalityGuardConfig.class);
    private static final Set<String> FORBIDDEN_TAG_KEYS = Set.of(
            "request.id", "proposal.id", "tenant.id", "user.id", "email", "tckn");

    @Bean
    MeterFilter denyHighCardinalityTagsFilter() {
        return new MeterFilter() {
            @Override
            public MeterFilterReply accept(Meter.Id id) {
                boolean hasForbidden = id.getTags().stream()
                        .anyMatch(tag -> FORBIDDEN_TAG_KEYS.contains(tag.getKey()));
                if (hasForbidden) {
                    log.error("Yüksek kardinaliteli metrik etiketi reddedildi: {}", id);
                    return MeterFilterReply.DENY;
                }
                return MeterFilterReply.NEUTRAL;
            }
        };
    }

    @Bean
    MeterFilter maxSeriesLimitFilter() {
        return MeterFilter.maximumAllowableTags(
                "teklifakisi.matching.duration", "category", 50, MeterFilter.deny());
    }
}
```

Prometheus Exemplars desteği için `application.yml` ayarları (Spring Boot Actuator Prometheus uç noktası OpenMetrics `application/openmetrics-text` başlığıyla sorgulandığında otomatik olarak `trace_id` ve `span_id` ekler):

```yaml
management:
  endpoints:
    web:
      exposure:
        include: health,info,prometheus,metrics
  prometheus:
    metrics:
      export:
        enabled: true
  metrics:
    distribution:
      percentiles-histogram:
        http.server.requests: true
        teklifakisi.matching.duration: true
```

Grafana üzerinde Teklif Dönüşüm Oranını hesaplayan PromQL sorgusu:

```promql
# Son 1 saatteki kategori bazlı teklif dönüşüm oranı (%)
100 * (
  sum by (category) (increase(teklifakisi_proposals_accepted_total[1h]))
  /
  clamp_min(sum by (category) (increase(teklifakisi_proposals_submitted_total[1h])), 1)
)
```

## 4. Doğrulama, Test ve Korkuluklar

Kardinalite filtresinin yasaklı etiketleri reddettiğini ve `DomainMetricsRecorder`'ın bilinmeyen kategorileri `DIGER` kovasına indirgediğini birim testiyle doğrulayalım:

```java
package com.teklifakisi.shared.observability;

import com.teklifakisi.request.api.RequestPublishedEvent;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import org.junit.jupiter.api.Test;

import java.time.Instant;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

class DomainMetricsRecorderTest {

    @Test
    void shouldNormalizeUnknownCategoryAndCityToPreventCardinalityExplosion() {
        var registry = new SimpleMeterRegistry();
        var guardConfig = new MetricsCardinalityGuardConfig();
        registry.config().meterFilter(guardConfig.denyHighCardinalityTagsFilter());

        var recorder = new DomainMetricsRecorder(registry);
        recorder.onRequestPublished(new RequestPublishedEvent(
                UUID.randomUUID(), "BILINMEYEN_ALT_KATEGORI_99", "61", "t-1", null, Instant.now()));

        double count = registry.get("teklifakisi.requests.published")
                .tag("category", "DIGER")
                .tag("city_group", "ANADOLU_DIGER")
                .counter()
                .count();

        assertThat(count).isEqualTo(1.0);
    }

    @Test
    void shouldDenyMetricWithForbiddenHighCardinalityTag() {
        var registry = new SimpleMeterRegistry();
        registry.config().meterFilter(new MetricsCardinalityGuardConfig().denyHighCardinalityTagsFilter());

        registry.counter("teklifakisi.illegal.metric", "request.id", UUID.randomUUID().toString())
                .increment();

        assertThat(registry.find("teklifakisi.illegal.metric").counter()).isNull();
    }
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste teknik Golden Signals ile iş odaklı Domain KPI'larını aynı telemetri mimarisinde buluşturduk:
- `DomainMetricsRecorder` ile talep, teklif ve eşleşme metriklerini iş mantığını kirletmeden kaydettik.
- Kategori/şehir normalizasyonu ve `MeterFilter` korkuluklarıyla Prometheus kardinalite patlamasını önledik.
- Histogram kovaları ve OpenMetrics Exemplars ile bir gecikme zirvesinden tek tıkla ilgili dağıtık ize (trace) atlayabilecek altyapıyı hazırladık.

Bir sonraki ders olan **Ders 12.4**'te, yapılandırılmış JSON loglamayı (ECS), korelasyon kimliklerini (`traceId`, `spanId`, `tenantId`) ve Türkiye KVKK mevzuatına tam uyumlu otomatik PII maskeleme filtrelerini uygulayacağız.
