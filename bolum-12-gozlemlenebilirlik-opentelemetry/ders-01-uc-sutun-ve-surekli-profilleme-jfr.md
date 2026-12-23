# Ders 12.1: Üç Sütun + Profilleme: Loglar, Metrikler, Dağıtık İzler (Traces) ve Sürekli Profilleme (JFR)

> **Hedef:** Geleneksel izleme (monitoring) ile modern gözlemlenebilirlik (observability) arasındaki farkı kavramak; log, metrik ve dağıtık iz (trace) sütunlarına Java 25'in sürekli profilleme (JFR JEP 509 & JEP 518) yeteneğini ekleyerek TeklifAkışı için `ObservationRegistry` tabanlı telemetri mimarisini kurmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir yazılım sistemi üretimde beklenmedik bir şekilde yavaşladığında veya hatalar fırlattığında iki temel soru ortaya çıkar: **"Ne bozuldu?"** ve **"Neden bozuldu?"**. Geleneksel **İzleme (Monitoring)** yaklaşımı, önceden tahmin ettiğimiz başarısızlık senaryolarını ("CPU %85'i geçerse alarm çal", "HTTP 500 oranı %1'i aşarsa bildir") takip eder. Yani yalnızca **bilinen bilinmeyenler (known unknowns)** için etkilidir.

**Gözlemlenebilirlik (Observability)** ise kontrol teorisinden ödünç alınmış bir kavramdır: Sistemin iç durumunu, yalnızca dışa ürettiği telemetri çıktılarından yola çıkarak — yeni kod dağıtmadan — anlayabilme kapasitesidir. TeklifAkışı gibi birden fazla Bounded Context'in (`talep`, `teklif`, `eslestirme`, `odeme`) olay güdümlü (event-driven) iş birliği yaptığı modüler bir monolitte **bilinmeyen bilinmeyenleri (unknown unknowns)** teşhis edebilmek için klasik üç sütuna dördüncü bir sütun ekliyoruz:

| Sütun | Temel Soru | TeklifAkışı Örneği | Maliyet / Kardinalite |
| :--- | :--- | :--- | :--- |
| **Metrikler (Metrics)** | Sistem genelinde bir sorun var mı, trend ne? | `teklifakisi.proposals.submitted` sayacı, p99 gecikmesi | Düşük (sıkıştırılmış zaman serisi) |
| **Loglar (Logs)** | Belirli bir işlem anında tam olarak ne oldu? | `ProposalRejectedException` ile birlikte `requestId` ve `tenantId` | Orta-Yüksek (yapılandırılmış JSON) |
| **Dağıtık İzler (Traces)** | Bir istek modüller ve kuyruklar arasında zamanı nerede harcadı? | `POST /api/v1/requests` -> `TalepYayınlandı` -> `EşleştirmeMotoru` | Orta (örnekleme/sampling ile kontrollü) |
| **Sürekli Profilleme (Continuous Profiling)** | CPU ve bellek hangi satırda, hangi metodun içinde harcanıyor? | Java 25 JFR ile `MatchingScorer.rankCandidates()` metodunun %42 CPU tüketimi | Çok Düşük (<%1 overhead) |

Java 25 ile birlikte JDK Flight Recorder (JFR) üretim ortamında sürekli profilleme (Continuous Profiling) için iki devrimsel yenilik sunar:

1. **JEP 518 (JFR Cooperative Sampling):** Eski safepoint-bağımlı örnekleme yanlılığını (safepoint bias) ortadan kaldırır. İş parçacıkları (özellikle Virtual Thread'ler) güvenli iş birliği noktalarında yığın izi (stack trace) üretir; böylece gerçek sıcak noktalar çarpıtılmadan yakalanır.
2. **JEP 509 (JFR CPU-Time Profiling — Experimental):** Duvar saati (wall-clock) yerine işletim sistemi düzeyinde gerçek CPU zamanını (POSIX timer tabanlı) örnekler. I/O bekleyen Virtual Thread'ler ile gerçekten CPU yakan iş mantığı (ör. teklif sıralama algoritması) net biçimde ayrılır.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Simon Martinelli'nin SDD (Specification-Driven Development) yaklaşımında gözlemlenebilirlik sonradan eklenen bir "altyapı yaması" değil, doğrudan iş spesifikasyonunun ölçülebilir bir parçasıdır. TeklifAkışı'nın `specs/observability/telemetry-architecture.md` spesifikasyonunda şu kuralları yazılı sözleşme haline getiriyoruz:

```markdown
# SPEC-OBS-001: TeklifAkışı Telemetri ve Sürekli Profilleme Sözleşmesi

## Mimari Kurallar
1. Domain katmanı (`com.teklifakisi.*.domain`) doğrudan OpenTelemetry veya Micrometer API'lerine
   bağımlı OLAMAZ; gözlemleme yalnızca Application Service (Use Case) sınırında yapılır.
2. Tüm Use Case gözlemleri Micrometer `ObservationRegistry` üzerinden tek bir API ile üretilir;
   böylece tek enstrümantasyon hem Metrik (Timer/Counter) hem de Dağıtık İz (Span) üretir.
3. Üretim JVM profilleri JFR Cooperative Sampling (JEP 518) ve CPU-Time Profiling (JEP 509)
   etkinleştirilmiş olarak başlar; gecikme eşiği (>250ms) aşıldığında JFR kesiti korelasyon
   kimliği (`traceId`) ile ilişkilendirilir.

## Kabul Kriterleri (Invariants)
- Her kritik Use Case çağrısı (`teklifakisi.<modul>.<aksiyon>`) en fazla 5 düşük kardinaliteli
  etiket (`LowCardinalityKeyValue`) taşır.
- JFR sürekli profilleme yükü altında p99 yanıt süresi artışı %2'yi geçemez.
```

Mimari karar olarak doğrudan `MeterRegistry` + `Tracer` ikilisini ayrı ayrı enjekte etmek yerine Micrometer'ın **Observation API (`ObservationRegistry`)** soyutlamasını benimsiyoruz. Çünkü bir `Observation` nesnesi açıldığında:
- `TimerObservationHandler` otomatik olarak gecikme ve sayaç metriklerini üretir.
- `TracingObservationHandler` aynı isim ve düşük/yüksek kardinaliteli etiketlerle bir OpenTelemetry Span'ı başlatır.
- Özel bir `JfrObservationHandler` ise ilgili Use Case için özel bir JDK Flight Recorder olayı (`@Name("teklifakisi.UseCaseObservation")`) kaydederek izler ile profilleme verisini `traceId` üzerinden birbirine bağlar.

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: Java 25 JFR Özel Olayı ve Observation Handler

Önce Micrometer `Observation` yaşam döngüsünü JFR olay sistemine bağlayan bileşeni `com.teklifakisi.shared.observability` paketinde yazalım:

```java
package com.teklifakisi.shared.observability;

import io.micrometer.common.KeyValue;
import io.micrometer.observation.Observation;
import io.micrometer.observation.ObservationHandler;
import io.micrometer.tracing.Tracer;
import jdk.jfr.Category;
import jdk.jfr.Description;
import jdk.jfr.Event;
import jdk.jfr.Label;
import jdk.jfr.Name;
import org.springframework.stereotype.Component;

@Component
public class JfrObservationHandler implements ObservationHandler<Observation.Context> {

    private final Tracer tracer;

    public JfrObservationHandler(Tracer tracer) {
        this.tracer = tracer;
    }

    @Override
    public void onStart(Observation.Context context) {
        var jfrEvent = new UseCaseJfrEvent();
        jfrEvent.operationName = context.getName();
        var currentSpan = tracer.currentSpan();
        jfrEvent.traceId = currentSpan != null ? currentSpan.context().traceId() : "none";
        jfrEvent.begin();
        context.put(UseCaseJfrEvent.class, jfrEvent);
    }

    @Override
    public void onStop(Observation.Context context) {
        UseCaseJfrEvent jfrEvent = context.get(UseCaseJfrEvent.class);
        if (jfrEvent != null && jfrEvent.shouldCommit()) {
            jfrEvent.outcome = context.getError() == null ? "SUCCESS" : "ERROR";
            jfrEvent.tenantId = context.getHighCardinalityKeyValues().stream()
                    .filter(kv -> "tenant.id".equals(kv.getKey()))
                    .map(KeyValue::getValue)
                    .findFirst()
                    .orElse("unknown");
            jfrEvent.commit();
        }
    }

    @Override
    public boolean supportsContext(Observation.Context context) {
        return context.getName() != null && context.getName().startsWith("teklifakisi.");
    }

    @Name("teklifakisi.UseCaseObservation")
    @Label("TeklifAkışı Use Case Gözlemi")
    @Category({"TeklifAkışı", "Application"})
    @Description("Use Case yürütmesini OpenTelemetry traceId ile JFR profiline bağlar.")
    static final class UseCaseJfrEvent extends Event {
        @Label("Operasyon")
        String operationName;

        @Label("Trace ID")
        String traceId;

        @Label("Kiracı ID")
        String tenantId;

        @Label("Sonuç")
        String outcome;
    }
}
```

### Adım 2: `ObservationRegistry` ile Use Case Enstrümantasyonu

`SubmitProposalUseCase` sınıfında hem metrik hem iz hem de JFR olayını tek bir `Observation.createNotStarted(...)` bloğuyla üretelim:

```java
package com.teklifakisi.proposal.application;

import io.micrometer.observation.Observation;
import io.micrometer.observation.ObservationRegistry;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class SubmitProposalUseCase {

    private final ProposalRepository proposalRepository;
    private final ObservationRegistry observationRegistry;

    public SubmitProposalUseCase(
            ProposalRepository proposalRepository,
            ObservationRegistry observationRegistry) {
        this.proposalRepository = proposalRepository;
        this.observationRegistry = observationRegistry;
    }

    @Transactional
    public ProposalId execute(SubmitProposalCommand command) {
        return Observation.createNotStarted("teklifakisi.proposal.submit", observationRegistry)
                .lowCardinalityKeyValue("category", command.categoryCode())
                .lowCardinalityKeyValue("currency", command.price().currency().getCurrencyCode())
                .highCardinalityKeyValue("request.id", command.requestId().value().toString())
                .highCardinalityKeyValue("tenant.id", command.tenantId().value())
                .observe(() -> {
                    var proposal = Proposal.submit(
                            command.requestId(),
                            command.providerId(),
                            command.price(),
                            command.deliveryDays());
                    proposalRepository.save(proposal);
                    return proposal.id();
                });
    }
}
```

### Adım 3: Java 25 JFR Sürekli Profilleme Yapılandırması

Üretim konteynerinde JEP 518 (Cooperative Sampling) ve JEP 509 (CPU-Time Profiling) özelliklerini etkinleştiren JVM başlatma parametreleri ve özel `.jfc` profil ayarı:

```bash
java \
  -XX:StartFlightRecording=name=teklifakisi-continuous,settings=config/jfr/teklifakisi-prod.jfc,disk=true,maxage=2h,maxsize=512m,dumponexit=true,filename=/var/log/jfr/exit-dump.jfr \
  -XX:FlightRecorderOptions=stackdepth=128 \
  -jar /app/teklifakisi.jar
```

```xml
<!-- config/jfr/teklifakisi-prod.jfc (ilgili CPU-Time & Cooperative Sampling kesiti) -->
<configuration version="2.0" label="TeklifAkisi Production Continuous Profiling">
  <event name="jdk.CPUTimeSample">
    <setting name="enabled">true</setting>
    <setting name="throttle">500/s</setting>
  </event>
  <event name="jdk.ExecutionSample">
    <setting name="enabled">true</setting>
    <setting name="period">20 ms</setting>
  </event>
  <event name="teklifakisi.UseCaseObservation">
    <setting name="enabled">true</setting>
    <setting name="threshold">50 ms</setting>
  </event>
</configuration>
```

## 4. Doğrulama, Test ve Korkuluklar

Gözlemlenebilirlik enstrümantasyonunun gerçekten çalıştığını ve domain katmanını kirletmediğini iki otomatik korkulukla doğruluyoruz:

1. **TestObservationRegistry ile Birim Testi:** `SubmitProposalUseCase` çalıştırıldığında doğru gözlem adı ve düşük/yüksek kardinaliteli etiketlerin üretildiğini assert ederiz.
2. **ArchUnit Mimari Korkuluğu:** `domain` paketlerinin `io.micrometer..` veya `io.opentelemetry..` sınıflarını import etmesini yasaklarız.

```java
package com.teklifakisi.proposal.application;

import io.micrometer.observation.tck.TestObservationRegistry;
import io.micrometer.observation.tck.TestObservationRegistryAssert;
import org.junit.jupiter.api.Test;

import static org.mockito.Mockito.mock;

class SubmitProposalUseCaseObservationTest {

    @Test
    void shouldRecordObservationWithExpectedCardinalityKeys() {
        var registry = TestObservationRegistry.create();
        var repository = mock(ProposalRepository.class);
        var useCase = new SubmitProposalUseCase(repository, registry);

        useCase.execute(ProposalTestFixtures.validCommand("YAZILIM", "TRY"));

        TestObservationRegistryAssert.assertThat(registry)
                .hasObservationWithNameEqualTo("teklifakisi.proposal.submit")
                .that()
                .hasLowCardinalityKeyValue("category", "YAZILIM")
                .hasLowCardinalityKeyValue("currency", "TRY")
                .hasHighCardinalityKeyValueWithKey("request.id")
                .hasBeenStarted()
                .hasBeenStopped();
    }
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste geleneksel izleme yerine dört sütunlu gözlemlenebilirlik (Metrik + Log + İz + Java 25 JFR Sürekli Profilleme) temelini attık:
- Domain katmanını saf tutarak `ObservationRegistry` ile tek noktadan çoklu telemetri ürettik.
- `JfrObservationHandler` ile JFR olaylarına OpenTelemetry `traceId` korelasyonu ekledik.
- Java 25 JEP 518 ve JEP 509 ile üretimde düşük maliyetli sürekli profillemeyi yapılandırdık.

Bir sonraki ders olan **Ders 12.2**'de, bu tekil gözlemlerin Spring Modulith modül sınırları, Outbox tablosu ve Virtual Thread'ler üzerinden nasıl kesintisiz biçimde yayılacağını (`W3C Trace Context` / `traceparent`) adım adım uygulayacağız.
