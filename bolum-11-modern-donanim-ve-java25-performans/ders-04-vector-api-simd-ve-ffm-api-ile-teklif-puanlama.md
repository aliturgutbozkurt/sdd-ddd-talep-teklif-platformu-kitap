# Ders 11.4: Vector API (SIMD) ve Foreign Function & Memory (FFM) API ile Yüksek Hızlı Teklif Puanlama

> **Hedef:** Java Vector API (`FloatVector`, `VectorSpecies`) ile tek CPU komutunda 8–16 uzman/teklif adayının ağırlıklı puanını paralel (SIMD) hesaplamak ve Foreign Function & Memory (FFM) API (`Arena`, `MemorySegment`) ile sıfır-kopya (zero-copy) off-heap bellek ve JNI'sız güvenli yerel kütüphane erişimi kurmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Ders 11.1'de `CandidateColumnarSnapshot` (SoA) yapısını kurarak veriyi CPU önbelleğine bitişik dizdik. Ancak klasik bir `for` döngüsü (`ScalarScoringKernel`), her yinelemede yalnızca **tek bir** adayın (`i`) puanını hesaplar. Oysa modern işlemcilerde (Intel/AMD **AVX2** 256-bit, **AVX-512** 512-bit, Apple Silicon / ARM64 **NEON** 128-bit veya **SVE**) geniş vektör kayıtları (SIMD — *Single Instruction, Multiple Data*) bulunur.

Örneğin AVX2 destekli bir işlemcide tek bir 256-bit vektör kaydı içine aynı anda **8 adet 32-bit `float`** sığar; AVX-512'de bu sayı **16 adet `float`** olur. Tek bir `vfmadd231ps` (Fused Multiply-Add) donanım komutuyla 8 veya 16 uzmanın ağırlıklı puan bileşeni **tek CPU çevriminde** hesaplanabilir. HotSpot JIT derleyicisi bazen döngüleri otomatik vektörleştirebilir (auto-vectorization), ancak karmaşık veri yapıları, sınır kontrolleri veya koşullar nedeniyle bu optimizasyon sıkça sessizce devre dışı kalır. **Java Vector API** (`jdk.incubator.vector`), geliştiriciye donanımdan bağımsız (x86 ve ARM üzerinde taşınabilir) ve JIT'in doğrudan SIMD makine komutlarına derlediği deterministik vektör ifadeleri yazma gücü verir.

İkinci kritik yetenek ise Java 22'de kesinleşen ve Java 25'te olgunlaşmış **Foreign Function & Memory (FFM) API (JEP 454)**'dir. TeklifAkışı'nda iki gerçek senaryoda FFM API oyunun kurallarını değiştirir:
1. **Off-Heap Sıfır-Kopya (Zero-Copy) Bellek (`MemorySegment` + `Arena`):** Çok büyük aday puanlama matrisleri veya bellek-eşlemeli (memory-mapped) coğrafi mesafe indeksleri JVM heap'i yerine doğrudan yerel (native) bellekte tutulabilir; GC tarama yükü sıfırlanır ve `Arena.ofConfined()` / `Arena.ofShared()` ile deterministik bellek serbest bırakma garanti edilir.
2. **JNI Olmadan Yerel Kütüphane Çağrısı (`Linker`, `SymbolLookup`):** Eski, kırılgan ve C header üretimi gerektiren JNI yerine tamamen saf Java koduyla C/Rust tabanlı kütüphanelere (ör. coğrafi Haversine/H3 indeksleme veya özel kriptografi kütüphaneleri) güvenli, tür-denetimli erişim sağlanır.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nın `matching` modülü için SIMD ve FFM tabanlı puanlama motorunun SDD sözleşmesini netleştiriyoruz:

```markdown
### SPEC-PERF-04: SIMD Vektör Puanlama ve Off-Heap Bellek Motoru
- **Bounded Context:** `matching` (`internal.scoring` paketi)
- **Fonksiyonel Eşdeğerlik Kuralı:**
  - `SimdScoringKernel.computeScores(...)` çıktısı, `ScalarScoringKernel` çıktısıyla
    her aday için `|simd - scalar| <= 1e-4f` (IEEE-754 FMA yuvarlama farkı) dahilinde eşleşmelidir.
- **Donanım Taşınabilirliği:**
  - `FloatVector.SPECIES_PREFERRED` kullanılarak çalışma anındaki CPU'ya (AVX-512 / AVX2 / NEON)
    otomatik uyum sağlanır; vektör uzunluğunun katı olmayan kuyruk (tail) elemanları skaler döngüyle işlenir.
- **Bellek Güvenliği (FFM):**
  - `sun.misc.Unsafe` kullanımı kesinlikle yasaktır.
  - Tüm off-heap tahsisler `Arena` yaşam döngüsü içinde (`try-with-resources` veya modül kapanış kancası)
    yönetilir; serbest bırakılmış belleğe erişim (use-after-free) JVM tarafından engellenir.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: `FloatVector` ve `FMA` ile SIMD Teklif Puanlama Çekirdeği

Derleme ve çalışma zamanında `--add-modules jdk.incubator.vector` bayrağı etkinleştirilir. Aşağıdaki `SimdScoringKernel`, `fma` (Fused Multiply-Add) komutunu kullanarak hem çarpma+toplamayı tek komuta indirger hem de ara yuvarlama hatasını azaltır.

```java
package com.teklifakisi.matching.internal.scoring;

import jdk.incubator.vector.FloatVector;
import jdk.incubator.vector.VectorSpecies;

/**
 * TeklifAkışı aday puanlamasını CPU'nun SIMD vektör kayıtlarıyla (AVX2/AVX-512/NEON)
 * paralel olarak gerçekleştiren çekirdek.
 */
public final class SimdScoringKernel {

    private static final VectorSpecies<Float> SPECIES = FloatVector.SPECIES_PREFERRED;

    public void computeScores(
            CandidateColumnarSnapshot snapshot,
            ScalarScoringKernel.ScoringWeights weights,
            float[] outScores) {

        final int n = snapshot.size();
        if (outScores.length < n) {
            throw new IllegalArgumentException("Çıktı dizisi kapasitesi yetersiz");
        }

        final float[] ratings = snapshot.ratingScores();
        final float[] responses = snapshot.responseSpeed();
        final float[] prices = snapshot.priceFitScores();
        final float[] distances = snapshot.distancePenalties();
        final byte[] available = snapshot.availabilityFlags();

        final FloatVector wR = FloatVector.broadcast(SPECIES, weights.ratingWeight());
        final FloatVector wS = FloatVector.broadcast(SPECIES, weights.responseWeight());
        final FloatVector wP = FloatVector.broadcast(SPECIES, weights.priceWeight());
        final FloatVector wD = FloatVector.broadcast(SPECIES, weights.distanceWeight());

        final int upperBound = SPECIES.loopBound(n);
        int i = 0;

        // Ana SIMD döngüsü: Her adımda SPECIES.length() (ör. 8 veya 16) adayı paralel işler
        for (; i < upperBound; i += SPECIES.length()) {
            FloatVector vRating = FloatVector.fromArray(SPECIES, ratings, i);
            FloatVector vResponse = FloatVector.fromArray(SPECIES, responses, i);
            FloatVector vPrice = FloatVector.fromArray(SPECIES, prices, i);
            FloatVector vDist = FloatVector.fromArray(SPECIES, distances, i);

            // Fused Multiply-Add zinciri: (r*wR) + (s*wS) + (p*wP) + (d*wD)
            FloatVector acc = vRating.mul(wR);
            acc = vResponse.fma(wS, acc);
            acc = vPrice.fma(wP, acc);
            acc = vDist.fma(wD, acc);

            acc.intoArray(outScores, i);

            // Müsaitlik maskesini uygula (0 ise skoru sıfırla)
            for (int lane = 0; lane < SPECIES.length(); lane++) {
                if (available[i + lane] == 0) {
                    outScores[i + lane] = 0.0f;
                }
            }
        }

        // Kuyruk (tail) döngüsü: Vektör şerit sayısına tam bölünmeyen kalan elemanlar
        final float sWR = weights.ratingWeight();
        final float sWS = weights.responseWeight();
        final float sWP = weights.priceWeight();
        final float sWD = weights.distanceWeight();
        for (; i < n; i++) {
            float raw = (ratings[i] * sWR)
                    + (responses[i] * sWS)
                    + (prices[i] * sWP)
                    + (distances[i] * sWD);
            outScores[i] = raw * available[i];
        }
    }
}
```

### Adım 2: FFM API (`Arena` ve `MemorySegment`) ile Sıfır-Kopya Off-Heap Önbellek

Aday puanlama matrisini JVM heap dışına taşımak veya bellek-eşlemeli (mmap) bir dosyadan doğrudan `FloatVector.fromMemorySegment(...)` ile okumak istediğimizde FFM API devreye girer. Böylece GC'nin taraması gereken tek bir `float[]` bile heap üzerinde kalmaz.

```java
package com.teklifakisi.matching.internal.scoring;

import jdk.incubator.vector.FloatVector;
import jdk.incubator.vector.VectorSpecies;

import java.lang.foreign.Arena;
import java.lang.foreign.MemorySegment;
import java.lang.foreign.ValueLayout;
import java.nio.ByteOrder;

/**
 * Off-heap bellekte hizalı (aligned) aday puan verilerini saklayan ve
 * doğrudan MemorySegment üzerinden sıfır-kopya SIMD toplama yapan bileşen.
 */
public final class OffHeapScoreBuffer implements AutoCloseable {

    private static final VectorSpecies<Float> SPECIES = FloatVector.SPECIES_PREFERRED;
    private static final ByteOrder NATIVE_ORDER = ByteOrder.nativeOrder();

    private final Arena arena;
    private final MemorySegment segment;
    private final int capacity;

    public OffHeapScoreBuffer(int capacity) {
        this.capacity = capacity;
        // ofShared(): Farklı Virtual Thread'lerin salt-okunur erişimine güvenli,
        // close() çağrıldığında bellek anında işletim sistemine iade edilir.
        this.arena = Arena.ofShared();
        long byteSize = (long) capacity * ValueLayout.JAVA_FLOAT.byteSize();
        // 64-byte cache line hizalaması (alignment) ile tahsis
        this.segment = arena.allocate(byteSize, 64L);
    }

    public void writeScore(int index, float score) {
        segment.setAtIndex(ValueLayout.JAVA_FLOAT, index, score);
    }

    public float readScore(int index) {
        return segment.getAtIndex(ValueLayout.JAVA_FLOAT, index);
    }

    /**
     * Off-heap MemorySegment üzerindeki skorların toplamını ara kopya (heap array)
     * oluşturmadan doğrudan SIMD vektörleriyle hesaplar.
     */
    public float sumAllZeroCopy() {
        int i = 0;
        int upperBound = SPECIES.loopBound(capacity);
        FloatVector acc = FloatVector.zero(SPECIES);

        for (; i < upperBound; i += SPECIES.length()) {
            long byteOffset = (long) i * Float.BYTES;
            FloatVector v = FloatVector.fromMemorySegment(SPECIES, segment, byteOffset, NATIVE_ORDER);
            acc = acc.add(v);
        }

        float total = acc.reduceLanes(jdk.incubator.vector.VectorOperators.ADD);
        for (; i < capacity; i++) {
            total += segment.getAtIndex(ValueLayout.JAVA_FLOAT, i);
        }
        return total;
    }

    @Override
    public void close() {
        arena.close();
    }
}
```

### Adım 3: JNI Olmadan Güvenli Yerel Fonksiyon Çağrısı (`Linker`)

Örneğin sistemin C standart kütüphanesindeki (`libm`) veya Rust ile derlenmiş coğrafi indeks kütüphanesindeki bir fonksiyona (`double hypot(double x, double y)`) JNI yazmadan erişmek yalnızca birkaç satır sürer:

```java
package com.teklifakisi.matching.internal.geo;

import java.lang.foreign.FunctionDescriptor;
import java.lang.foreign.Linker;
import java.lang.foreign.MemorySegment;
import java.lang.foreign.SymbolLookup;
import java.lang.foreign.ValueLayout;
import java.lang.invoke.MethodHandle;

public final class NativeGeoDistance {

    private static final MethodHandle HYPOT_HANDLE;

    static {
        Linker linker = Linker.nativeLinker();
        SymbolLookup stdlib = linker.defaultLookup();
        MemorySegment symbol = stdlib.find("hypot")
                .orElseThrow(() -> new UnsatisfiedLinkError("Native hypot sembolü bulunamadı"));

        FunctionDescriptor desc = FunctionDescriptor.of(
                ValueLayout.JAVA_DOUBLE,
                ValueLayout.JAVA_DOUBLE,
                ValueLayout.JAVA_DOUBLE);

        // Critical linker seçeneği çok kısa, saf hesaplama yapan native çağrılarda
        // thread durum geçiş maliyetini de ortadan kaldırır.
        HYPOT_HANDLE = linker.downcallHandle(symbol, desc, Linker.Option.critical(false));
    }

    public static double euclideanKm(double deltaXKm, double deltaYKm) {
        try {
            return (double) HYPOT_HANDLE.invokeExact(deltaXKm, deltaYKm);
        } catch (Throwable t) {
            throw new IllegalStateException("Native hypot çağrısı başarısız", t);
        }
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

1. **Özellik Tabanlı Eşdeğerlik Testi (Property-Based / Edge-Case):** `n = 0, 1, 7, 8, 15, 16, 17, 10_003` gibi vektör uzunluğunun katı olan ve olmayan tüm boyutlar için `SimdScoringKernel` ile `ScalarScoringKernel` sonuçlarının `1e-4f` hata payı içinde birebir aynı olduğu doğrulanır.
2. **FFM Güvenlik Kapısı:** Java 25'te yerel erişim (native access) varsayılan olarak kısıtlıdır; çalışma zamanında yalnızca yetkili modüle `--enable-native-access=com.teklifakisi.matching` bayrağı verilir. Başka hiçbir modül native bellek veya C fonksiyonu çağıramaz.
3. **Yaşam Döngüsü Testi:** `OffHeapScoreBuffer.close()` çağrıldıktan sonra `readScore(0)` denendiğinde `IllegalStateException` fırlatıldığı ve bellek sızıntısı oluşmadığı birim testiyle kanıtlanır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

- [x] `FloatVector` ve `FMA` ile tek CPU çevriminde 8–16 uzman adayını paralel puanlayan SIMD çekirdeğini yazdık.
- [x] FFM API (`Arena`, `MemorySegment`) ile 64-byte hizalı, GC yükü oluşturmayan sıfır-kopya off-heap bellek katmanı oluşturduk.
- [x] `Linker.nativeLinker()` ile JNI karmaşası olmadan tür-güvenli yerel kütüphane çağrısını entegre ettik.

Peki `SimdScoringKernel`, `ScalarScoringKernel`'dan gerçekten kaç kat hızlı? Ve bu optimizasyonların yanı sıra Java 25'in konteynerlerde soğuk başlangıç (cold startup) süresini nasıl kısaltacağız? Bölüm 11'in son dersinde **JMH Mikro-Benchmark, Project Leyden AOT Önbellekleme (JEP 483/514/515) ve GraalVM Native Image Karşılaştırması** ile tüm resmi bilimsel ölçümlerle tamamlayacağız.
