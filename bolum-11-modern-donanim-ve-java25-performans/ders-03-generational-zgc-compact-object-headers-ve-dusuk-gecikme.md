# Ders 11.3: Generational ZGC, Compact Object Headers (JEP 519) ve Düşük Gecikmeli Bellek Yönetimi

> **Hedef:** Java 25'in varsayılan Generational ZGC çöp toplayıcısını ve Compact Object Headers (JEP 519) özelliğini yapılandırarak TeklifAkışı'nda p99.9 gecikmeyi milisaniye altında tutmak ve bellek ayak izini %10–20 oranında küçültmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Yüksek trafikli bir talep-teklif platformunda ortalama yanıt süresi (median / p50) tek başına yanıltıcıdır. Kullanıcı deneyimini ve SLA ihlallerini belirleyen asıl metrik **kuyruk gecikmesi (tail latency — p99 ve p99.9)** değeridir. Klasik G1GC, genel amaçlı iş yüklerinde dengeli bir seçenektir; ancak heap büyüdükçe (ör. 16 GB – 64 GB) ve nesne tahsis hızı (allocation rate) saniyede birkaç gigabyte'a çıktığında, G1GC'nin "Stop-The-World" (STW) duraklamaları 50 ms ila 200 ms seviyelerine sıçrayabilir.

**ZGC (Z Garbage Collector)**, bu duraklama sorununu kökten çözen eşzamanlı (concurrent), renkli işaretçi (colored pointer) ve yükleme bariyeri (load barrier) tabanlı bir toplayıcıdır. Heap boyutu 4 GB da olsa 4 TB da olsa ZGC duraklamaları **1 milisaniyenin altında** (genellikle 50–250 mikrosaniye) kalır. **Java 25** itibarıyla ZGC'nin tek kuşaklı (non-generational) modu kaldırılmış olup `-XX:+UseZGC` doğrudan **Generational ZGC** modunda çalışır. Generational ZGC, "nesnelerin çoğu genç yaşta ölür" (Weak Generational Hypothesis) ilkesini kullanarak genç nesneleri çok düşük CPU maliyetiyle toplar ve eski ZGC'ye kıyasla bellek gereksinimini ve tahsis tıkanması (allocation stall) riskini dramatik biçimde azaltır.

Java 25'in bellek verimliliğindeki ikinci büyük devrimi ise **Project Lilliput** kapsamında üretim özelliği (Product Feature) haline gelen **Compact Object Headers (JEP 519)** yeteneğidir. Klasik 64-bit HotSpot JVM'de her nesnenin başında **128 bit (16 byte)** (sıkıştırılmış sınıf işaretçisiyle **96 bit / 12 byte**) nesne başlığı (object header: Mark Word + Klass Word) bulunur. `-XX:+UseCompactObjectHeaders` bayrağı etkinleştirildiğinde bu başlık **64 bit (8 byte)** boyutuna iner.

Bu küçülmenin TeklifAkışı üzerindeki iki doğrudan etkisi vardır:
1. **Daha Küçük Heap Ayak İzi (%10–20 tasarruf):** Özellikle `OfferSummary`, `Money`, `AuditEntry` gibi küçük ve çok sayıda üretilen nesnelerde başlık yükü yarıya iner.
2. **Daha Yüksek CPU Cache Hit Oranı:** Aynı 64-byte L1/L2 önbellek satırına daha fazla nesne sığar; dolayısıyla Ders 11.1'de incelediğimiz bellek yerelliği doğrudan iyileşir ve CPU döngüsü tasarrufu sağlanır.

| GC / Başlık Konfigürasyonu | Tipik p99.9 GC Duraklaması | Heap Ayak İzi | CPU Ek Yükü | TeklifAkışı Uygunluğu |
| :--- | :--- | :--- | :--- | :--- |
| G1GC (Varsayılan) | 25 – 150 ms | Baz (100%) | En düşük | Batch / raporlama servisleri |
| Generational ZGC (`-XX:+UseZGC`) | < 0.5 ms | ~%105 | ~%3–5 artış | **Gerçek zamanlı API ve eşleştirme** |
| Generational ZGC + **JEP 519** | **< 0.5 ms** | **~%85–90** | **Dengeli / daha yüksek IPC** | **Üretim varsayılanı (Önerilen)** |

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nın üretim çalışma zamanı (runtime) sözleşmesinde yalnızca fonksiyonel davranışlar değil, GC ve bellek bütçeleri de ölçülebilir eşiklerle tanımlanır.

```markdown
### SPEC-RUNTIME-03: Düşük Gecikmeli JVM Bellek ve GC Sözleşmesi
- **Hedef Çalışma Zamanı:** OpenJDK 25 LTS (Linux x86_64 / ARM64 konteyner)
- **GC Stratejisi:** Generational ZGC (`-XX:+UseZGC`) + Compact Object Headers (`-XX:+UseCompactObjectHeaders`)
- **SLA Hedefleri:**
  - Maksimum GC duraklama süresi (p99.9): <= 1.0 ms
  - Allocation Stall (tahsis tıkanması) sayısı: **0** (yük testi boyunca)
  - Sıcak API yollarında (teklif listeleme, eşleştirme) istek başına heap tahsisi <= 64 KB
- **Mimari Karar (ADR-019):**
  - Konteyner belleğinin %75'i JVM heap üst sınırı olarak ayrılır (`-XX:MaxRAMPercentage=75.0`),
    kalan %25 metaspace, JIT kod önbelleği, Direct/Off-Heap bellek ve işletim sistemi için korunur.
  - Allocation rate'i düşürmek için sıcak yollarda gereksiz `Stream` zincirleri, boxing (`Long`/`Double`)
    ve `String.format` çağrıları yasaklanır.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: Üretime Hazır Java 25 Konteyner ve JVM Bayrakları

TeklifAkışı'nın `Dockerfile` ve Kubernetes dağıtımında kullanılan optimize edilmiş Java 25 başlatma bayrakları aşağıdadır. `-XX:+AlwaysPreTouch` bayrağı, uygulama açılırken heap sayfalarını işletim sisteminden peşin alarak ilk trafik dalgasındaki sayfa hatası (page fault) gecikmelerini önler.

```dockerfile
FROM eclipse-temurin:25-jre-alpine AS runtime

WORKDIR /app
COPY target/teklifakisi-app.jar /app/app.jar

# Güvenlik gereği root olmayan kullanıcı
RUN addgroup -S teklif && adduser -S teklif -G teklif
USER teklif

# Java 25 Generational ZGC + JEP 519 Compact Object Headers + Konteyner Bilinci
ENV JAVA_TOOL_OPTIONS="\
  -XX:+UseZGC \
  -XX:+UseCompactObjectHeaders \
  -XX:InitialRAMPercentage=50.0 \
  -XX:MaxRAMPercentage=75.0 \
  -XX:+AlwaysPreTouch \
  -XX:+ExitOnOutOfMemoryError \
  -Xlog:gc*,gc+stats:stdout:time,level,tags"

EXPOSE 8080
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
```

### Adım 2: Tahsis Hızını (Allocation Rate) Düşüren Kodlama Deseni

Generational ZGC çok hızlıdır, ancak saniyede gereksiz yere gigabyte'larca çöp üretirseniz ZGC'nin eşzamanlı iş parçacıkları CPU çekirdeklerini tüketir. Aşağıda TeklifAkışı'nda bir talep için gelen tekliflerin özet istatistiklerini hesaplayan servisin **önceki (yüksek tahsisli)** ve **sonraki (düşük tahsisli)** sürümü yer almaktadır.

```java
package com.teklifakisi.offer.internal.analytics;

import java.util.List;

/**
 * Teklif özet istatistiklerini tek geçişte (single-pass) ve sıfır ara koleksiyonla
 * hesaplayarak GC tahsis hızını (allocation rate) minimize eder.
 */
public final class OfferStatisticsCalculator {

    public record OfferRow(long amountMinor, int responseMinutes, boolean verifiedSpecialist) {}

    public record OfferSummaryStats(
            int totalCount,
            int verifiedCount,
            long minAmountMinor,
            long maxAmountMinor,
            long avgAmountMinor,
            int avgResponseMinutes) {
        public static final OfferSummaryStats EMPTY = new OfferSummaryStats(0, 0, 0, 0, 0, 0);
    }

    /**
     * KÖTÜ ÖRNEK (Yüksek tahsis):
     * Stream + boxed() + filter + Collectors.summarizingLong her çağrıda
     * ara Iterator, Spliterator, LongSummaryStatistics ve lambda nesneleri üretir.
     *
     * İYİ ÖRNEK (Aşağıda):
     * Tek for döngüsü, sıfır boxing, sıfır ara koleksiyon; yalnızca sonuç record'u üretilir.
     */
    public OfferSummaryStats summarize(List<OfferRow> offers) {
        final int n = offers.size();
        if (n == 0) {
            return OfferSummaryStats.EMPTY;
        }

        long min = Long.MAX_VALUE;
        long max = Long.MIN_VALUE;
        long sumAmount = 0L;
        long sumResponse = 0L;
        int verified = 0;

        for (int i = 0; i < n; i++) {
            OfferRow row = offers.get(i);
            long amt = row.amountMinor();
            if (amt < min) min = amt;
            if (amt > max) max = amt;
            sumAmount += amt;
            sumResponse += row.responseMinutes();
            if (row.verifiedSpecialist()) {
                verified++;
            }
        }

        return new OfferSummaryStats(
                n,
                verified,
                min,
                max,
                sumAmount / n,
                (int) (sumResponse / n));
    }
}
```

### Adım 3: Micrometer ile GC Duraklama ve Tahsis Hızı Gözlemlenebilirliği

Üretimde ZGC'nin gerçekten sözleşmeye uyduğunu (p99.9 < 1 ms ve 0 allocation stall) Prometheus/Grafana panolarına aktarmak için özel bir sağlık/telemetri bileşeni ekliyoruz.

```java
package com.teklifakisi.shared.observability;

import io.micrometer.core.instrument.Gauge;
import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.stereotype.Component;

import java.lang.management.GarbageCollectorMXBean;
import java.lang.management.ManagementFactory;
import java.lang.management.MemoryMXBean;

@Component
public final class JvmLowLatencyMetrics {

    public JvmLowLatencyMetrics(MeterRegistry registry) {
        MemoryMXBean memoryBean = ManagementFactory.getMemoryMXBean();

        Gauge.builder("teklifakisi.jvm.heap.used.ratio", memoryBean, bean -> {
                    long max = bean.getHeapMemoryUsage().getMax();
                    return max > 0 ? (double) bean.getHeapMemoryUsage().getUsed() / max : 0.0;
                })
                .description("ZGC canlı heap kullanım oranı (0.0 - 1.0)")
                .register(registry);

        for (GarbageCollectorMXBean gc : ManagementFactory.getGarbageCollectorMXBeans()) {
            Gauge.builder("teklifakisi.jvm.gc.collection.time.ms", gc, GarbageCollectorMXBean::getCollectionTime)
                    .tag("gc", gc.getName())
                    .description("Toplayıcı bazlı toplam GC süresi (ms)")
                    .register(registry);
        }
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

1. **Compact Object Headers Doğrulaması:** Uygulama başlatıldığında JEP 519'un gerçekten aktif olduğu ve nesne boyutlarının küçüldüğü JOL (Java Object Layout) veya JVM bayrak sorgusuyla doğrulanır:
   ```bash
   java -XX:+UseZGC -XX:+UseCompactObjectHeaders -XX:+PrintFlagsFinal -version \
     | grep -E "UseZGC|UseCompactObjectHeaders"
   ```
   Beklenen çıktı: `bool UseCompactObjectHeaders = true` ve `bool UseZGC = true`.
2. **Yük Altında GC Log ve JFR Denetimi:** 15 dakikalık k6/Gatling yük testi sonrasında `gc+stats` günlüklerinde:
   - `Allocation Stall` satırının **0** olduğu,
   - `Pause Mark Start` / `Pause Mark End` / `Pause Relocate Start` sürelerinin p99.9'da **< 1.0 ms** kaldığı teyit edilir.
3. **Kubernetes Bellek Korkuluğu:** Pod `requests.memory` ve `limits.memory` değerlerinin eşit (Guaranteed QoS sınıfı) tanımlandığı Helm/Kustomize lint adımında doğrulanır; böylece Linux OOMKiller sürprizleri önlenir.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

- [x] Java 25'in varsayılan Generational ZGC motoruyla p99.9 GC duraklamalarını 1 ms altına indirdik.
- [x] `-XX:+UseCompactObjectHeaders` (JEP 519) ile nesne başlıklarını 64-bit'e çekerek hem heap tasarrufu hem de daha yüksek CPU önbellek isabet oranı elde ettik.
- [x] Tek geçişli (single-pass) ve boxing'siz hesaplama deseniyle allocation rate'i kontrol altına aldık.
- [x] Konteyner içi JVM bayraklarını ve Micrometer telemetrisini üretime hazır hale getirdik.

Bellek yönetimi ve GC artık milisaniye altı gecikme veriyor. Şimdi işlemcinin içindeki **SIMD (Single Instruction, Multiple Data)** vektör kayıtlarını ve **off-heap sıfır-kopya (zero-copy)** belleği devreye alma zamanı! Bir sonraki derste **Vector API ve Foreign Function & Memory (FFM) API** ile teklif puanlamayı 4–8 kat hızlandıracağız.
