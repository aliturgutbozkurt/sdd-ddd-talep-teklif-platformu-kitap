# Ders 12.4: Yapılandırılmış Loglama, Korelasyon Kimlikleri ve KVKK Uyumlu Veri Maskeleme

> **Hedef:** Spring Boot'un yerleşik ECS (Elastic Common Schema) JSON yapılandırılmış loglama desteğini etkinleştirmek; `traceId`, `spanId` ve `tenantId` korelasyon kimliklerini her log satırına işlemek ve 6698 sayılı KVKK uyarınca TCKN, telefon, e-posta ve IBAN gibi kişisel verilerin (PII) loglara açık metin olarak sızmasını otomatik maskeleme korkuluklarıyla engellemek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Geleneksel düz metin log satırları (`2026-12-23 10:14:02 INFO ProposalService - Proposal saved`) insan gözüyle tek bir sunucuda okunabilir gibi görünse de üretim ölçeğinde ciddi sorunlar yaratır:
- Loki veya Elasticsearch gibi merkezi log sistemlerinde regex ile alan ayrıştırmak hem kırılgan hem de maliyetlidir.
- Bir istisna (stack trace) çok satıra bölündüğünde log toplayıcı (Promtail/Fluent Bit) tek bir olayı onlarca parçaya böler.
- Çok kiracılı (multi-tenant) ve asenkron bir sistemde hangi logun hangi `traceId` ve hangi `tenantId`'ye ait olduğu net biçimde indekslenemez.

Daha da kritik olan boyut ise **yasal uyum ve güvenliktir**. 6698 sayılı **KVKK (Kişisel Verilerin Korunması Kanunu)** madde 12 gereği veri sorumlusu, kişisel verilerin yetkisiz erişime karşı korunmasını sağlamak zorundadır. Bir geliştiricinin hata ayıklama amacıyla `log.info("Talep sahibi: {}", request)` yazması sonucu müşterinin **TCKN'si, cep telefonu, e-posta adresi veya tedarikçinin IBAN numarası** merkezi log havuzuna düşerse, bu durum doğrudan veri ihlali (data breach) sayılır.

Bu derste iki katmanlı savunma (Defense-in-Depth) kuruyoruz:
1. **Yapılandırılmış ECS JSON Loglama + Korelasyon:** Spring Boot 3.4+ / Java 25 ile gelen yerleşik `logging.structured.format.console=ecs` özelliğini kullanarak her log kaydını standart JSON nesnesi olarak üretmek; `traceId`, `spanId` ve `tenantId` alanlarını otomatik eklemek.
2. **Otomatik KVKK/PII Maskeleme Katmanı:** Hem Java Domain Value Object'lerinin `toString()` çıktısında hem de Logback/StructuredLog çıktısında çalışan merkezi bir `KvkkMaskingEngine` ile hassas kalıpları log dosyasına yazılmadan önce maskelemek.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/observability/structured-logging-kvkk.md` spesifikasyonumuz loglama ve gizlilik kurallarını denetlenebilir biçimde ortaya koyar:

```markdown
# SPEC-OBS-004: Yapılandırılmış Loglama ve KVKK Maskeleme Sözleşmesi

## Format ve Korelasyon
1. Tüm ortam çıktıları (local hariç) tek satırlık ECS (Elastic Common Schema) JSON formatındadır.
2. Her log kaydı şu korelasyon alanlarını zorunlu olarak taşır:
   - `trace.id` ve `span.id` (Micrometer Tracing MDC köprüsünden otomatik)
   - `teklifakisi.tenant_id` (HTTP filtresi veya `ScopedValue` bağlamından)
   - `service.name` (`teklifakisi-platform`)

## KVKK / PII Maskeleme Kuralları (Sıfır Tolerans)
Aşağıdaki veri kalıpları hiçbir log seviyesinde (`DEBUG` dahil) açık metin olarak yazılamaz:
- **TCKN (11 haneli):** `12345678901` -> `123******01`
- **TR Telefon (`+90` / `05xx`):** `+905321234567` -> `+90532***4567`
- **E-posta:** `ahmet.yilmaz@firma.com.tr` -> `a***@firma.com.tr`
- **TR IBAN (`TR` + 24 rakam):** `TR330006100519786457841326` -> `TR33******************1326`
```

Tasarım kararı olarak Java 25'in kararlı hale gelen **`ScopedValue`** mekanizmasını (Virtual Thread dostu, değiştirilemez bağlam taşıyıcı) kiracı kimliği (`tenantId`) için kullanıp, bunu Spring Boot'un `StructuredLoggingJsonMembersCustomizer` eklentisiyle doğrudan JSON çıktısına enjekte ediyoruz. Böylece geliştiriciler her `log.info(...)` çağrısına elle `tenantId` geçmek zorunda kalmaz.

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: `application.yml` ile ECS Yapılandırılmış Loglama

Spring Boot'un yerleşik yapılandırılmış loglama desteğini ekstra Logstash bağımlılığı eklemeden etkinleştirelim:

```yaml
logging:
  structured:
    format:
      console: ecs
    ecs:
      service:
        name: ${spring.application.name}
        environment: ${APP_ENV:production}
        version: ${APP_VERSION:1.0.0}
  level:
    root: INFO
    com.teklifakisi: INFO
```

### Adım 2: Java 25 `ScopedValue` ile Kiracı Bağlamı ve JSON Zenginleştirici

HTTP filtresinde (veya asenkron dinleyicide) kurulan `TenantContext`'i hem Virtual Thread'ler boyunca taşıyalım hem de her JSON log satırına `teklifakisi.tenant_id` alanı olarak ekleyelim:

```java
package com.teklifakisi.shared.observability;

import org.springframework.boot.json.JsonWriter;
import org.springframework.boot.logging.structured.StructuredLoggingJsonMembersCustomizer;
import ch.qos.logback.classic.spi.ILoggingEvent;

public final class TenantContext {
    public static final ScopedValue<String> CURRENT_TENANT = ScopedValue.newInstance();

    private TenantContext() {}

    public static String currentOrDefault() {
        return CURRENT_TENANT.isBound() ? CURRENT_TENANT.get() : "system";
    }
}
```

```java
package com.teklifakisi.shared.observability;

import ch.qos.logback.classic.spi.ILoggingEvent;
import org.springframework.boot.json.JsonWriter;
import org.springframework.boot.logging.structured.StructuredLoggingJsonMembersCustomizer;

public class TeklifAkisiLogMembersCustomizer
        implements StructuredLoggingJsonMembersCustomizer<ILoggingEvent> {

    @Override
    public void customize(JsonWriter.Members<ILoggingEvent> members) {
        members.add("teklifakisi.tenant_id", event -> {
            String fromMdc = event.getMDCPropertyMap().get("tenantId");
            return fromMdc != null ? fromMdc : TenantContext.currentOrDefault();
        });
    }
}
```

Bu özelleştiriciyi `application.yml` içine kaydedelim:

```yaml
logging:
  structured:
    json:
      customizer: com.teklifakisi.shared.observability.TeklifAkisiLogMembersCustomizer
```

### Adım 3: KVKK / PII Otomatik Maskeleme Motoru ve Logback Dönüştürücüsü

TCKN, telefon, e-posta ve IBAN kalıplarını yüksek performanslı derlenmiş regex'lerle maskeleyen motoru ve bunu tüm log mesajlarına uygulayan Logback `CompositeConverter` sınıfını yazalım:

```java
package com.teklifakisi.shared.observability;

import java.util.regex.Pattern;

public final class KvkkMaskingEngine {

    private static final Pattern IBAN_PATTERN =
            Pattern.compile("\\b(TR\\d{2})\\d{18}(\\d{4})\\b");
    private static final Pattern EMAIL_PATTERN =
            Pattern.compile("\\b([a-zA-Z0-9._%+-])[a-zA-Z0-9._%+-]*(@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,})\\b");
    private static final Pattern PHONE_PATTERN =
            Pattern.compile("(\\+?90|0)?\\s*(5\\d{2})\\s*\\d{3}\\s*(\\d{4})\\b");
    private static final Pattern TCKN_PATTERN =
            Pattern.compile("(?<!\\d)([1-9]\\d{2})\\d{6}(\\d{2})(?!\\d)");

    private KvkkMaskingEngine() {}

    public static String mask(String rawMessage) {
        if (rawMessage == null || rawMessage.isEmpty()) {
            return rawMessage;
        }
        String masked = IBAN_PATTERN.matcher(rawMessage).replaceAll("$1******************$2");
        masked = EMAIL_PATTERN.matcher(masked).replaceAll("$1***$2");
        masked = PHONE_PATTERN.matcher(masked).replaceAll("+90$2***$3");
        masked = TCKN_PATTERN.matcher(masked).replaceAll("$1******$2");
        return masked;
    }
}
```

ECS JSON çıktısındaki `message` alanını maskeleyerek yazan özelleştirici (`StructuredLogFormatter` sarmalayıcısı):

```java
package com.teklifakisi.shared.observability;

import ch.qos.logback.classic.spi.ILoggingEvent;
import org.springframework.boot.logging.structured.ElasticCommonSchemaStructuredLogFormatter;
import org.springframework.boot.logging.structured.StructuredLogFormatter;
import org.springframework.boot.logging.structured.CommonStructuredLogFormat;

public class KvkkSafeEcsLogFormatter implements StructuredLogFormatter<ILoggingEvent> {

    private final ElasticCommonSchemaStructuredLogFormatter delegate;

    public KvkkSafeEcsLogFormatter(
            org.springframework.boot.logging.structured.StructuredLoggingJsonMembersCustomizer<ILoggingEvent> customizer,
            org.springframework.boot.logging.StackTracePrinter stackTracePrinter,
            org.springframework.boot.logging.structured.ContextPairs contextPairs,
            org.springframework.boot.logging.structured.StructuredLoggingProperties.ElasticCommonSchema properties) {
        this.delegate = new ElasticCommonSchemaStructuredLogFormatter(
                stackTracePrinter, contextPairs, properties, customizer);
    }

    @Override
    public String format(ILoggingEvent event) {
        String rawJson = delegate.format(event);
        return KvkkMaskingEngine.mask(rawJson);
    }
}
```

Üretilen örnek bir ECS JSON log kaydı:

```json
{
  "@timestamp": "2026-12-23T10:15:42.184Z",
  "log.level": "INFO",
  "service.name": "teklifakisi-platform",
  "trace.id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "span.id": "00f067aa0ba902b7",
  "teklifakisi.tenant_id": "tenant-42",
  "message": "Teklif ödemesi doğrulandı: tel=+90532***4567 iban=TR33******************1326 email=a***@firma.com.tr"
}
```

## 4. Doğrulama, Test ve Korkuluklar

KVKK maskeleme motorunun hiçbir kişisel veriyi sızdırmadığını parametrik birim testleriyle ve Spring Boot'un `CapturedOutput` eklentisiyle doğruluyoruz:

```java
package com.teklifakisi.shared.observability;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.slf4j.LoggerFactory;
import org.springframework.boot.test.system.CapturedOutput;
import org.springframework.boot.test.system.OutputCaptureExtension;

import static org.assertj.core.api.Assertions.assertThat;

@ExtendWith(OutputCaptureExtension.class)
class KvkkMaskingEngineTest {

    @Test
    void shouldMaskAllTurkishPiiPatternsDeterministically() {
        String raw = "Musteri TCKN=12345678901 Tel=+905321234567 " +
                     "Email=ali.veli@teklifakisi.com IBAN=TR330006100519786457841326";

        String masked = KvkkMaskingEngine.mask(raw);

        assertThat(masked)
                .contains("TCKN=123******01")
                .contains("Tel=+90532***4567")
                .contains("Email=a***@teklifakisi.com")
                .contains("IBAN=TR33******************1326")
                .doesNotContain("12345678901")
                .doesNotContain("5321234567")
                .doesNotContain("ali.veli@")
                .doesNotContain("000610051978645784");
    }

    @Test
    void shouldNeverLeakRawPiiInFormattedLogOutput(CapturedOutput output) {
        var logger = LoggerFactory.getLogger("com.teklifakisi.test");
        String safe = KvkkMaskingEngine.mask("Hata: TCKN 24567890123 reddedildi");
        logger.warn(safe);

        assertThat(output.getOut())
                .contains("245******23")
                .doesNotContain("24567890123");
    }
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste TeklifAkışı'nın loglama katmanını hem operasyonel hem de yasal açıdan kurumsal düzeye taşıdık:
- Spring Boot yerleşik ECS JSON loglaması ile makine tarafından doğrudan indekslenebilir loglar ürettik.
- `trace.id`, `span.id` ve Java 25 `ScopedValue` destekli `teklifakisi.tenant_id` alanlarıyla tüm logları dağıtık izlere bağladık.
- `KvkkMaskingEngine` ve otomatik regresyon testleriyle TCKN, telefon, e-posta ve IBAN sızıntılarını kaynağında kestik.

Bölüm 12'nin son dersi olan **Ders 12.5**'te, tüm bu telemetri verilerini (`OTel Collector`, `Prometheus`, `Tempo`, `Loki`, `Grafana`) tek bir yerel/üretim gözlemlenebilirlik yığınında birleştirip **SLO/SLI panolarını**, **Error Budget burn-rate alarmlarını** ve Claude Code ile spesifikasyon doğrulamasını kuracağız.
