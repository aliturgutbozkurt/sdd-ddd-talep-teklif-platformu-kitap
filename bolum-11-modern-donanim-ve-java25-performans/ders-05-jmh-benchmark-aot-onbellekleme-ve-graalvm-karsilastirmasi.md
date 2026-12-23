# Ders 11.5: JMH Mikro-Benchmark, Ahead-of-Time (AOT) Önbellekleme (JEP 483/514/515) ve GraalVM Karşılaştırması

> **Hedef:** "Ölçmeden optimize etme" ilkesini JMH (Java Microbenchmark Harness) ile uygulamaya dökerek skaler ve SIMD teklif puanlamayı bilimsel biçimde kıyaslamak; ardından Java 25'in Project Leyden AOT önbellekleme yeteneklerini (JEP 483, 514, 515) ve GraalVM Native Image trade-off'larını TeklifAkışı için değerlendirmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Performans mühendisliğinin altın kuralı şudur: **Ölçmeden tahmin etme; yanlış ölçtüğün veriye asla güvenme.** Java'da `System.nanoTime()` ile basit bir `for` döngüsü ölçmek neredeyse her zaman yanıltıcı sonuç verir. Bunun nedeni HotSpot JIT derleyicisinin (C1/C2) agresif optimizasyonlarıdır:
- **Dead Code Elimination (DCE):** Döngü sonucunu bir yerde tüketmezseniz JIT tüm hesaplamayı siler ve süre `0 ns` çıkar.
- **Constant Folding & Loop Unrolling:** Sabit girdiler derleme zamanında önceden hesaplanır.
- **Isınma (Warmup) Eksikliği:** İlk binlerce çağrı yorumlayıcıda (interpreter) çalışır; C2 derlemesi tamamlanmadan alınan ölçümler gerçek üretim performansını yansıtmaz.

Bu tuzakları ortadan kaldırmak için OpenJDK ekibinin geliştirdiği **JMH (Java Microbenchmark Harness)** kullanılır. JMH her benchmark'ı ayrı bir JVM sürecinde (`@Fork`), ısınma turlarıyla (`@Warmup`), kontrollü ölçüm turlarıyla (`@Measurement`) ve JIT'in sonucu silmesini engelleyen `Blackhole` mekanizmasıyla çalıştırır.

Çalışma anı yüksek veriminin (peak throughput) yanında bulut-yerel (cloud-native) Kubernetes ortamlarında bir diğer kritik metrik **soğuk başlangıç (startup) ve ısınma (warmup) süresidir**. Trafik aniden arttığında yeni TeklifAkışı pod'ları saniyeler içinde tam hızla hizmet vermelidir. **Java 25 (Project Leyden)** bu problemi üç JEP ile kökten çözer:
- **JEP 483 (AOT Class Loading & Linking):** Uygulamanın eğitim (training) koşusunda yüklenen ve bağlanan sınıfları bir AOT önbellek dosyasına (`.aot`) kaydederek başlangıcı %40+ hızlandırır.
- **JEP 514 (AOT Command-Line Ergonomics):** Eğitim ve önbellek üretimini tek bir `-XX:AOTCacheOutput=teklifakisi.aot` komutuna indirger.
- **JEP 515 (AOT Method Profiling):** Yalnızca sınıfları değil, sıcak metotların profilleme verilerini (method profiles) de AOT önbelleğine yazar; böylece uygulama açıldığı anda JIT derleyicisi saniyelerce profil toplamak zorunda kalmadan doğrudan tepe performansa (peak performance) ulaşır!

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nın performans kapısı ve dağıtım stratejisi için SDD kararımızı ve GraalVM Native Image karşılaştırmasını açıkça belgeliyoruz.

```markdown
### SPEC-PERF-05: Bilimsel Benchmark Kapısı ve AOT Başlatma Stratejisi
- **Benchmark Aracı:** JMH 1.37+ (`org.openjdk.jmh`), ayrı Maven profili (`-Pbenchmarks`)
- **Kabul Kriteri:**
  - 50.000 aday için `SimdScoringKernel`, `ScalarScoringKernel`'a kıyasla >= 2.5x hızlanma
    ve `0 B/op` GC tahsisi (`-prof gc`) kanıtlamalıdır.
- **Başlatma / Dağıtım Kararı (ADR-020):**
  - **Ana TeklifAkışı Modüler Monolit:** Java 25 + **AOT Cache (JEP 514/515)** + Generational ZGC.
    Gerekçe: Yüksek tepe verimi, tam dinamik yansıma/jOOQ/Spring Modulith uyumu, JFR gözlemlenebilirliği
    ve 1–1.5 saniye arası başlangıç süresi.
  - **GraalVM Native Image:** Yalnızca scale-to-zero gerektiren uç (edge) webhook veya CLI araçlarında
    tercih edilir; ana platformda kullanılmaz.
```

Aşağıdaki trade-off matrisi bu mimari kararın temelini özetler:

| Ölçüt | Klasik JVM (JIT) | Java 25 + AOT Cache (JEP 514/515) | GraalVM Native Image |
| :--- | :--- | :--- | :--- |
| **Başlangıç Süresi (Spring Boot)** | ~2.5 – 4.0 sn | **~0.8 – 1.4 sn** | **~0.08 – 0.15 sn** |
| **Tepe Verim (Peak Throughput)** | En Yüksek (PGO JIT) | **En Yüksek (Anında JIT)** | %10–25 daha düşük (PGO olmadan) |
| **p99.9 GC Gecikmesi** | < 0.5 ms (Gen ZGC) | **< 0.5 ms (Gen ZGC)** | Serial/G1 GC (daha yüksek duraklama) |
| **Vector API (SIMD) & JFR Desteği** | Tam | **Tam** | Kısıtlı / deneysel |
| **Derleme Süresi (CI/CD)** | ~15 sn | **~25 sn (AOT eğitim dahil)** | 3 – 8 dakika, yüksek RAM |
| **TeklifAkışı Kullanım Alanı** | Yerel geliştirme | **Üretim Ana Platformu** | Serverless / CLI yardımcı araçları |

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: Skaler vs. SIMD Teklif Puanlama JMH Benchmark'ı

Aşağıdaki JMH sınıfı, 50.000 adaylık bir `CandidateColumnarSnapshot` üzerinde hem skaler hem de SIMD çekirdeğini aynı koşullarda ölçer ve `Blackhole.consume(...)` ile JIT'in hesaplamayı yok etmesini engeller.

```java
package com.teklifakisi.matching.benchmark;

import com.teklifakisi.matching.internal.scoring.CandidateColumnarSnapshot;
import com.teklifakisi.matching.internal.scoring.ScalarScoringKernel;
import com.teklifakisi.matching.internal.scoring.SimdScoringKernel;
import org.openjdk.jmh.annotations.*;
import org.openjdk.jmh.infra.Blackhole;

import java.util.SplittableRandom;
import java.util.concurrent.TimeUnit;

@BenchmarkMode(Mode.AverageTime)
@OutputTimeUnit(TimeUnit.MICROSECONDS)
@Warmup(iterations = 5, time = 1, timeUnit = TimeUnit.SECONDS)
@Measurement(iterations = 10, time = 1, timeUnit = TimeUnit.SECONDS)
@Fork(value = 2, jvmArgsAppend = {
        "--add-modules=jdk.incubator.vector",
        "-XX:+UseZGC",
        "-XX:+UseCompactObjectHeaders"
})
@State(Scope.Thread)
public class OfferScoringBenchmark {

    @Param({"5000", "50000"})
    private int candidateCount;

    private CandidateColumnarSnapshot snapshot;
    private ScalarScoringKernel.ScoringWeights weights;
    private ScalarScoringKernel scalarKernel;
    private SimdScoringKernel simdKernel;
    private float[] outScores;

    @Setup(Level.Trial)
    public void setUp() {
        SplittableRandom rnd = new SplittableRandom(42L);
        long[] ids = new long[candidateCount];
        float[] ratings = new float[candidateCount];
        float[] responses = new float[candidateCount];
        float[] prices = new float[candidateCount];
        float[] distances = new float[candidateCount];
        byte[] available = new byte[candidateCount];

        for (int i = 0; i < candidateCount; i++) {
            ids[i] = i + 1L;
            ratings[i] = (float) (rnd.nextDouble() * 5.0);
            responses[i] = (float) rnd.nextDouble();
            prices[i] = (float) rnd.nextDouble();
            distances[i] = (float) rnd.nextDouble();
            available[i] = rnd.nextDouble() > 0.15 ? (byte) 1 : (byte) 0;
        }

        this.snapshot = new CandidateColumnarSnapshot(
                ids, ratings, responses, prices, distances, available);
        this.weights = new ScalarScoringKernel.ScoringWeights(0.40f, 0.25f, 0.20f, 0.15f);
        this.scalarKernel = new ScalarScoringKernel();
        this.simdKernel = new SimdScoringKernel();
        this.outScores = new float[candidateCount];
    }

    @Benchmark
    public void scalarScoring(Blackhole bh) {
        scalarKernel.computeScores(snapshot, weights, outScores);
        bh.consume(outScores);
    }

    @Benchmark
    public void simdScoring(Blackhole bh) {
        simdKernel.computeScores(snapshot, weights, outScores);
        bh.consume(outScores);
    }
}
```

Benchmark'ı tahsis profilleyicisi (`-prof gc`) ile çalıştırma:

```bash
mvn -Pbenchmarks clean package -DskipTests
java -jar target/benchmarks.jar OfferScoringBenchmark -prof gc
```

Tipik bir modern sunucu işlemcisinde (AVX2 / NEON) 50.000 aday için beklenen tablo:
- `scalarScoring`: ~48.5 us/op, `gc.alloc.rate.norm = 0.000 B/op`
- `simdScoring`: ~12.8 us/op (**~3.8x hızlanma**), `gc.alloc.rate.norm = 0.000 B/op`

### Adım 2: Java 25 AOT Önbellek Üretimi (JEP 514 + JEP 515) ve Docker Entegrasyonu

Java 25'in tek adımlı `-XX:AOTCacheOutput` ergonomisi sayesinde Docker imajı inşa edilirken kısa bir eğitim koşusu (Spring bağlamının ayağa kalkıp kapanması veya bir ısınma senaryosu) yürütülür ve üretilen `teklifakisi.aot` önbelleği üretim imajına gömülür.

```dockerfile
FROM eclipse-temurin:25-jre-alpine AS aot-builder

WORKDIR /app
COPY target/teklifakisi-app.jar /app/app.jar

# JEP 514 & 515: Tek adımda AOT sınıf yükleme + metot profilleme önbelleği üretimi.
# -Dspring.context.exit=onRefresh ile uygulama bağlamı açılır, sıcak yollar profillenir ve temizce kapanır.
RUN java \
    -XX:AOTCacheOutput=/app/teklifakisi.aot \
    -XX:+UseZGC \
    -XX:+UseCompactObjectHeaders \
    -Dspring.profiles.active=aot-training \
    -Dspring.context.exit=onRefresh \
    -jar /app/app.jar

FROM eclipse-temurin:25-jre-alpine AS runtime

WORKDIR /app
COPY --from=aot-builder /app/app.jar /app/app.jar
COPY --from=aot-builder /app/teklifakisi.aot /app/teklifakisi.aot

RUN addgroup -S teklif && adduser -S teklif -G teklif
USER teklif

# Üretimde AOT önbelleğini yükle: %40+ daha hızlı başlangıç ve anında JIT ısınması!
ENTRYPOINT ["java", \
    "-XX:AOTCache=/app/teklifakisi.aot", \
    "-XX:+UseZGC", \
    "-XX:+UseCompactObjectHeaders", \
    "-XX:MaxRAMPercentage=75.0", \
    "-jar", "/app/app.jar"]
```

## 4. Doğrulama, Test ve Korkuluklar

1. **CI Performans Regresyon Kapısı:** Gece (nightly) çalışan GitHub Actions iş akışı `OfferScoringBenchmark`'ı çalıştırır; `gc.alloc.rate.norm > 0` veya önceki ana dal (main) baz çizgisinden `%15` üzeri yavaşlama tespit edilirse alarm üretir.
2. **AOT Önbellek Uyumluluk Kuralı:** AOT önbelleğinin üretildiği JVM bayrakları (`-XX:+UseZGC`, `-XX:+UseCompactObjectHeaders`) ile üretimdeki bayraklar birebir eşleşmelidir; aksi halde JVM AOT önbelleğini yok sayar ve uyarı verir. Başlangıçta `-Xlog:aot=info` ile önbelleğin başarıyla yüklendiği doğrulanır.
3. **Cold Start Ölçümü:** Konteynerin `Started TeklifAkisiApplication in X.XXX seconds` log satırı AOT öncesi ve sonrası kıyaslanarak ADR-020'nin hedeflediği `< 1.5s` eşiği teyit edilir.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

- [x] JMH ile `Blackhole`, `@Warmup`, `@Fork` ve `-prof gc` kullanarak skaler vs. SIMD puanlama hızlanmasını bilimsel olarak kanıtladık.
- [x] Java 25 Project Leyden (JEP 483, 514, 515) ile Docker imajı içine gömülü AOT önbellekleme hattını kurduk.
- [x] Klasik JVM, Java 25 AOT Cache ve GraalVM Native Image arasındaki mühendislik ödünleşimlerini (trade-offs) TeklifAkışı ölçeğinde netleştirdik.

**Bölüm 11 Sonu:** Modern donanımın önbellek hiyerarşisinden (Mekanik Sempati) Java 25 Virtual Threads'e, Generational ZGC + Compact Object Headers'tan SIMD Vector API / FFM'e ve JMH + AOT önbelleklemeye kadar uçtan uca yüksek performanslı bir Java 25 çekirdeği inşa ettik. Bir sonraki bölümde bu yüksek hızlı modüler monoliti üretim ortamında güvenle yaşatacak **Gözlemlenebilirlik (OpenTelemetry), Güvenlik Korkulukları ve Üretime Geçiş (Shipping & Operations)** pratiklerine geçeceğiz.
