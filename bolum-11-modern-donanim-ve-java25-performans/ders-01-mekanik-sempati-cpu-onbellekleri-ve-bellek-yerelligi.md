# Ders 11.1: Mekanik Sempati (Mechanical Sympathy): CPU Önbellekleri, False Sharing ve Bellek Yerelliği

> **Hedef:** Modern işlemcilerin L1/L2/L3 önbellek hiyerarşisini, 64-byte cache line mekanizmasını ve false sharing olgusunu kavrayarak TeklifAkışı'nın yüksek hacimli teklif/uzman eşleştirme puanlama döngüsünü bellek yerelliğine (data locality) uyumlu hale getirmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Formula 1 efsanesi Jackie Stewart'ın ortaya attığı ve Martin Thompson'ın yazılım mühendisliğine kazandırdığı **Mekanik Sempati (Mechanical Sympathy)** ilkesi şunu söyler: *İyi bir sürücü olmak için motor mühendisi olmanız gerekmez, ancak motorun nasıl çalıştığını anlamanız gerekir.* Benzer şekilde, Java 25 üzerinde saniyede yüz binlerce teklif/uzman adayını puanlayan bir platform inşa ederken yalnızca "Temiz Kod" veya "DDD katmanları" yazmak yetmez; kodun altındaki CPU'nun bellekle nasıl konuştuğunu bilmek gerekir.

Modern bir sunucu işlemcisinde (ör. AMD EPYC veya Apple Silicon / Intel Xeon) aritmetik bir toplama işlemi yaklaşık **0.3 nanosaniye** sürerken, ana bellekten (RAM) bir veri getirmek **80–100 nanosaniye** sürer. Arada yaklaşık **300 katlık** bir hız uçurumu vardır. İşlemciler bu uçurumu kapatmak için üç katmanlı bir önbellek (cache) hiyerarşisi kullanır:

| Bellek Katmanı | Tipik Boyut (Çekirdek Başına / Paylaşımlı) | Yaklaşık Gecikme | Çekirdek Erişimi |
| :--- | :--- | :--- | :--- |
| **L1d / L1i Cache** | 32–64 KB (veri + komut) | ~1 ns (3–4 çevrim) | Çekirdeğe özel |
| **L2 Cache** | 512 KB – 2 MB | ~3–5 ns (12–15 çevrim) | Çekirdeğe özel |
| **L3 Cache (LLC)** | 32 MB – 256 MB | ~15–25 ns (40–60 çevrim) | Tüm çekirdekler paylaşır |
| **Ana Bellek (DRAM)** | 64 GB – 1 TB | ~80–100 ns (250+ çevrim) | NUMA düğümü üzerinden |

İşlemci RAM'den hiçbir zaman tek bir `int` (4 byte) veya `double` (8 byte) okumaz; bunun yerine **64 byte** büyüklüğünde bir **önbellek satırı (cache line)** çeker. Donanım öngörücüsü (hardware prefetcher), bellekte ardışık (sequential) okuma yapıldığını fark ettiğinde bir sonraki 64-byte satırları işlemci istemeden önce L1/L2 önbelleğine hazırlar.

Java'da klasik nesne yönelimli `List<SpecialistCandidate>` (Array of Structures — **AoS**) yaklaşımı bu donanım mekanizmasıyla çatışır. Her `SpecialistCandidate` nesnesi heap üzerinde farklı bir adrestedir; ayrıca içindeki `Money`, `Location`, `RatingSummary` gibi alt nesneler başka heap adreslerine işaret eder. Puanlama döngüsü her adayda birden fazla işaretçi takip etmek (**pointer chasing**) zorunda kalır ve bu durum L1/L2 önbellek ıskalamalarına (cache miss) yol açar.

İkinci büyük tehlike ise çok iş parçacıklı (multi-threaded) sayaçlarda ortaya çıkan **False Sharing (Sahte Paylaşım)** sorunudur. İki farklı CPU çekirdeği, mantıksal olarak tamamen bağımsız iki değişkeni güncellese bile, bu iki değişken aynı 64-byte cache line içine düşüyorsa MESI/MOESI önbellek tutarlılık protokolü her yazmada diğer çekirdeğin önbellek satırını geçersiz (invalidate) kılar. Sonuç: çekirdekler birbirini bekleyerek tek çekirdekten bile yavaş çalışır.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nın `matching` (Eşleştirme) modülünde bir talep açıldığında, ilgili kategorideki aktif uzman havuzu (tipik olarak 5.000 ila 50.000 aday) fiyat uyumu, yanıt süresi, itibar puanı ve coğrafi mesafe ağırlıklarına göre puanlanır. SDD spesifikasyonumuzda bu bileşen için yalnızca iş kurallarını değil, donanım dostu performans bütçesini de sözleşmeye bağlıyoruz.

```markdown
### SPEC-PERF-01: Yüksek Hızlı Aday Puanlama Motoru (Matching Scoring Kernel)
- **Bounded Context:** `matching` (internal kernel, Domain Aggregate'lerden yalıtılmış)
- **Girdi:** `N <= 50_000` aktif uzman adayı (read-only anlık görüntü / snapshot)
- **Çıktı:** En yüksek puanlı ilk `K = 20` uzmanın ID ve skor listesi
- **Performans Bütçesi:**
  - 50.000 aday için p99 puanlama süresi <= 1.2 ms (tek çekirdek)
  - Puanlama sıcak döngüsünde (hot loop) **sıfır heap tahsisi (0 B/op allocation)**
  - L1d cache miss oranı < %3 (`perf stat` ile doğrulanır)
- **Mimari Karar (ADR-018):**
  - Domain katmanı zengin Value Object'lerle (`Money`, `GeoPoint`) okunabilir kalır.
  - Sıcak puanlama çekirdeği (`ScoringKernel`) veriyi **Structure of Arrays (SoA)** düzeninde
    düz ilkel dizilerde (`float[]`, `long[]`) tutan bir `CandidateColumnarSnapshot` üzerinden okur.
  - Eşzamanlı metrik/istatistik sayaçları için cache line dolgusu (`@Contended` veya manuel padding)
    uygulanır; false sharing yasaktır.
```

Bu tasarım kararı, DDD'nin temiz etki alanı modeli ile Mekanik Sempati arasında mükemmel bir sınır çizer: İş kuralları ve değişmezler (invariants) Aggregate'lerde yaşarken, salt-okunur ve yoğun hesaplama gerektiren eşleştirme projeksiyonu **Veri Odaklı Tasarım (Data-Oriented Design — DoD)** ile CPU önbelleğine hizalanır.

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: Pointer Chasing Yerine Structure of Arrays (SoA) Anlık Görüntüsü

Önce klasik AoS modeli yerine bellekte bitişik (contiguous) ilkel diziler kullanan `CandidateColumnarSnapshot` yapısını oluşturalım. Her `float` 4 byte olduğundan, tek bir 64-byte cache line içine tam **16 uzmanın** puan bileşeni sığar!

```java
package com.teklifakisi.matching.internal.scoring;

import java.util.Objects;

/**
 * TeklifAkışı eşleştirme motoru için bellek yerelliği (SoA) odaklı salt-okunur aday havuzu.
 * Her ilkel dizi RAM'de bitişik yerleşir; hardware prefetcher L1/L2 önbelleği önden doldurur.
 */
public final class CandidateColumnarSnapshot {

    private final int size;
    private final long[] specialistIds;
    private final float[] ratingScores;       // 0.0f - 5.0f normalize edilmiş itibar
    private final float[] responseSpeed;      // 0.0f - 1.0f hızlı dönüş endeksi
    private final float[] priceFitScores;     // 0.0f - 1.0f bütçe uyum katsayısı
    private final float[] distancePenalties;  // 0.0f - 1.0f coğrafi yakınlık skoru
    private final byte[] availabilityFlags;   // 1 = müsait, 0 = dolu (bitmask genişletilebilir)

    public CandidateColumnarSnapshot(
            long[] specialistIds,
            float[] ratingScores,
            float[] responseSpeed,
            float[] priceFitScores,
            float[] distancePenalties,
            byte[] availabilityFlags) {
        Objects.requireNonNull(specialistIds, "specialistIds boş olamaz");
        int n = specialistIds.length;
        if (ratingScores.length != n || responseSpeed.length != n
                || priceFitScores.length != n || distancePenalties.length != n
                || availabilityFlags.length != n) {
            throw new IllegalArgumentException("Tüm kolon dizileri eşit uzunlukta olmalıdır");
        }
        this.size = n;
        this.specialistIds = specialistIds;
        this.ratingScores = ratingScores;
        this.responseSpeed = responseSpeed;
        this.priceFitScores = priceFitScores;
        this.distancePenalties = distancePenalties;
        this.availabilityFlags = availabilityFlags;
    }

    public int size() { return size; }
    public long[] specialistIds() { return specialistIds; }
    public float[] ratingScores() { return ratingScores; }
    public float[] responseSpeed() { return responseSpeed; }
    public float[] priceFitScores() { return priceFitScores; }
    public float[] distancePenalties() { return distancePenalties; }
    public byte[] availabilityFlags() { return availabilityFlags; }
}
```

### Adım 2: Sıfır Tahsisli (Zero-Allocation) Sıcak Puanlama Döngüsü

Aşağıdaki `ScalarScoringKernel`, döngü içinde tek bir nesne bile üretmeden (zero allocation) ve dal tahmincisini (branch predictor) şaşırtan karmaşık `if` dallanmalarını azaltarak tüm adayların ağırlıklı puanını hesaplar.

```java
package com.teklifakisi.matching.internal.scoring;

public final class ScalarScoringKernel {

    public record ScoringWeights(
            float ratingWeight,
            float responseWeight,
            float priceWeight,
            float distanceWeight) {}

    /**
     * Önceden ayrılmış (pre-allocated) outScores dizisine yazarak sıcak döngüde
     * heap tahsisini sıfıra indirir.
     */
    public void computeScores(
            CandidateColumnarSnapshot snapshot,
            ScoringWeights weights,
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

        final float wR = weights.ratingWeight();
        final float wS = weights.responseWeight();
        final float wP = weights.priceWeight();
        final float wD = weights.distanceWeight();

        // Branchless (dalsız) çarpım ile CPU pipeline stall riskini ortadan kaldırıyoruz:
        // available[i] 0 ise skor 0.0f olur, 1 ise ağırlıklı toplam korunur.
        for (int i = 0; i < n; i++) {
            float rawScore = (ratings[i] * wR)
                    + (responses[i] * wS)
                    + (prices[i] * wP)
                    + (distances[i] * wD);
            outScores[i] = rawScore * available[i];
        }
    }
}
```

### Adım 3: False Sharing Korumalı Yüksek Hacimli Eşleştirme Sayaçları

Birden fazla iş parçacığı eşleştirme isteklerini paralel işlerken ortak bir metrik yapısındaki sayaçları artırıyorsa, bitişik `long` alanları aynı 64-byte cache line'ı paylaşır. JDK içindeki `@jdk.internal.vm.annotation.Contended` notasyonu `-XX:-RestrictContended` bayrağı gerektirdiğinden, uygulama kodunda taşınabilir ve güvenli çözüm ya `LongAdder` (içeride `@Contended` hücreleri kullanır) ya da açık 64-byte/128-byte önbellek satırı dolgulama (padding) şablonudur.

```java
package com.teklifakisi.matching.internal.metrics;

import java.util.concurrent.atomic.AtomicLongFieldUpdater;

/**
 * Her sayacı kendi 128-byte bölgesine (Apple Silicon ve x86-64 spatial prefetcher dostu)
 * izole ederek False Sharing'i engelleyen yüksek hızlı sayaç sınıfı.
 */
public final class PaddedMatchingCounters {

    // Sol dolgu (56 byte + nesne başlığı)
    @SuppressWarnings("unused")
    private long p01, p02, p03, p04, p05, p06, p07;

    private volatile long scoredRequests;

    // İki aktif sayaç arasında 128 byte tampon (2 cache line: x86 spatial prefetcher koruması)
    @SuppressWarnings("unused")
    private long p11, p12, p13, p14, p15, p16, p17, p18;
    @SuppressWarnings("unused")
    private long p21, p22, p23, p24, p25, p26, p27, p28;

    private volatile long matchedOffers;

    @SuppressWarnings("unused")
    private long p31, p32, p33, p34, p35, p36, p37;

    private static final AtomicLongFieldUpdater<PaddedMatchingCounters> SCORED_UPDATER =
            AtomicLongFieldUpdater.newUpdater(PaddedMatchingCounters.class, "scoredRequests");

    private static final AtomicLongFieldUpdater<PaddedMatchingCounters> MATCHED_UPDATER =
            AtomicLongFieldUpdater.newUpdater(PaddedMatchingCounters.class, "matchedOffers");

    public void incrementScored() {
        SCORED_UPDATER.incrementAndGet(this);
    }

    public void incrementMatched() {
        MATCHED_UPDATER.incrementAndGet(this);
    }

    public long scoredRequests() { return scoredRequests; }
    public long matchedOffers() { return matchedOffers; }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Mekanik sempati iddiaları sezgiyle değil, donanım sayaçları ve deterministik testlerle kanıtlanır:

1. **Birim Testi (İş Kuralı Doğruluğu):** `ScalarScoringKernel` çıktılarının, referans `DomainScoringPolicy` (AoS) çıktılarıyla `1e-5f` tolerans dahilinde birebir eşleştiğini doğrulayan eşdeğerlik testi yazılır.
2. **Donanım Önbellek Profili (Linux `perf` / macOS Instruments):**
   ```bash
   perf stat -e cycles,instructions,L1-dcache-loads,L1-dcache-load-misses,LLC-load-misses \
     java -jar target/teklifakisi-benchmarks.jar ScoringLayoutBenchmark
   ```
   AoS tasarımında tipik olarak %12–18 olan L1d cache miss oranının, SoA düzeninde %2'nin altına düştüğü ve IPC (Instruction Per Cycle) değerinin belirgin biçimde arttığı gözlemlenir.
3. **Mimari Korkuluk (ArchUnit):** `CandidateColumnarSnapshot` ve `ScalarScoringKernel` sınıflarının `..matching.internal.scoring..` dışına sızmadığı, Domain Aggregate'lerin ise ilkel dizilerle kirletilmediği doğrulanır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

- [x] L1/L2/L3 önbellek gecikmelerini ve 64-byte cache line davranışını TeklifAkışı'na uyarladık.
- [x] Pointer chasing maliyetini ortadan kaldırmak için Domain sınırını koruyan **Structure of Arrays (SoA)** projeksiyonu kurduk.
- [x] Sıcak döngüde sıfır tahsis (zero-allocation) ve branchless hesaplama uyguladık.
- [x] Çok çekirdekli sayaçlarda **False Sharing** sorununu 128-byte izolasyonla engelledik.

Tek çekirdekte CPU önbelleğini ve veri düzenini optimize ettik. Peki TeklifAkışı aynı anda on binlerce eşzamanlı I/O çağrısı (veritabanı sorguları, uzman uygunluk ve itibar kontrolleri) alırken iş parçacığı yönetimi nasıl ölçeklenecek? Bir sonraki derste **Java 25 Virtual Threads, Structured Concurrency (JEP 505) ve Scoped Values (JEP 506)** ile eşzamanlılık mimarisini ele alacağız.
