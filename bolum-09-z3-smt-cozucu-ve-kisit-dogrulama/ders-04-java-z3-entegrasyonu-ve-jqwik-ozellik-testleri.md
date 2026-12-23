# Ders 9.4: Java'dan Z3 Entegrasyonu ve Otomatik Sınır Değer / Özellik Tabanlı Test Üretimi (jqwik + Z3)

> **Hedef:** `com.microsoft.z3.Context` (Z3 Java binding) ile Java 25 uygulamasının test katmanından doğrudan SMT kısıtları çözmek, Z3'ün ürettiği sınır değer modellerini `jqwik` (`@Property`, `@Provide`) özellik tabanlı testlerine girdi olarak besleyerek `BudgetCompatibilitySpec` ve `ProposalEligibilityPolicy` sınıflarını otomatik doğrulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Önceki derslerde Z3'ü Python ve SMT-LIB2 ile çalıştırdık. Bu yöntem tasarım aşamasında çok etkilidir ancak bir risk taşır: **Model-Kod Kayması (Model-Code Drift)**. Python'daki Z3 modeli güncel kalırken Java tarafındaki `BudgetCompatibilitySpec` sınıfında bir geliştirici `<=` yerine `<` yazabilir ve Python betiği bunu fark etmez.

Bu boşluğu kapatmanın en güçlü yolu iki tekniği birleştirmektir:
1. **Java Z3 Bağlayıcısı (`com.microsoft.z3`):** Doğrudan JUnit 5 / jqwik test JVM'i içinden Z3 çözücüsünü çağırmak. Böylece tek bir `mvn test` komutuyla hem SMT modelleri hem de Java domain sınıfları aynı derleme içinde sınanır.
2. **Z3 + jqwik Sinerjisi (Solver-Guided Property-Based Testing):** Saf rastgele (*random*) özellik tabanlı testler, çok dar ve çoklu kısıtlı sınır bölgelerine (ör. `offer == maxBudget` iken `usedQuota == maxQuota - 1` ve `validUntil == deadline + 24h`) denk gelmekte zorlanır. Z3 ise tam olarak bu dar sınır bölgelerinden geçerli ve ihlal edici somut modeller (`Model`) üretebilir. Bu modelleri `jqwik`'in `@Provide` metoduna vererek Java kodunu en keskin kenar durumlarında (*edge cases*) test ederiz.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/verification/java-z3-jqwik-bridge.md` karar belgemizde mimari sınırı netleştiriyoruz:

```markdown
# Spesifikasyon: Java Z3 + jqwik Doğrulama Köprüsü

## Mimari Kural
- `com.microsoft.z3` bağımlılığı YALNIZCA `<scope>test</scope>` içinde yer alır
  (üretim çalışma zamanında native JNI kütüphanesi taşıma riski alınmaz).
- Üretim kodu saf Java 25 domain kuralları (`BudgetCompatibilitySpec`,
  `ProposalEligibilityPolicy`) olarak kalır.
- Test katmanı iki sınıf test çalıştırır:
  1. **Z3-Destekli Sınır Değer Üreticisi:** Z3'ten en az 50 farklı sınır/geçerli/geçersiz
     durum modeli çekip Java domain politikasıyla karşılaştırır.
  2. **jqwik Özellik Testleri:** `@Property(tries = 500)` ile rastgele üretilen tüm
     kombinasyonlarda Java politikasının Z3 referans kısıtıyla %100 aynı boolean sonucu
     verdiğini (*oracle equivalence*) kanıtlar.
```

Bu mimari karar sayesinde üretim konteynerimiz hafif ve platformdan bağımsız kalırken, CI/CD test aşamasında Z3'ün matematiksel gücü doğrudan Java koduna kalkan olur.

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 3.1: Maven Bağımlılıkları (`pom.xml`)

Test kapsamına `jqwik` ve Z3 Java bağlayıcısını (`z3-turnkey` paketi macOS/Linux/Windows için native kütüphaneleri otomatik yükler) ekleyelim:

```xml
<dependencies>
    <!-- Özellik Tabanlı Testler (jqwik) -->
    <dependency>
        <groupId>net.jqwik</groupId>
        <artifactId>jqwik</artifactId>
        <version>1.9.2</version>
        <scope>test</scope>
    </dependency>

    <!-- Z3 Java API + Native Kütüphaneler (yalnızca test kapsamı) -->
    <dependency>
        <groupId>tools.aqua</groupId>
        <artifactId>z3-turnkey</artifactId>
        <version>4.13.0</version>
        <scope>test</scope>
    </dependency>
</dependencies>
```

### Adım 3.2: Doğrulanacak Java 25 Domain Sınıfı (`BudgetCompatibilitySpec`)

`src/main/java/com/teklifakisi/proposal/domain/BudgetCompatibilitySpec.java`:

```java
package com.teklifakisi.proposal.domain;

public final class BudgetCompatibilitySpec {

    public static final long MIN_PLATFORM_BUDGET = 50_000L;     // 500 TL (kuruş)
    public static final long MAX_PLATFORM_BUDGET = 50_000_000L; // 500.000 TL (kuruş)

    public boolean isCompatible(
            long minBudgetMinor,
            long maxBudgetMinor,
            long offerMinor,
            int tolerancePct) {
        if (minBudgetMinor < MIN_PLATFORM_BUDGET || maxBudgetMinor > MAX_PLATFORM_BUDGET) {
            return false;
        }
        if (minBudgetMinor > maxBudgetMinor) {
            return false;
        }
        if (tolerancePct < 0 || tolerancePct > 10) {
            return false;
        }
        if (offerMinor < minBudgetMinor) {
            return false;
        }
        // Taşmasız tam sayı karşılaştırması: offer * 100 <= maxBudget * (100 + tolerancePct)
        long left = Math.multiplyExact(offerMinor, 100L);
        long right = Math.multiplyExact(maxBudgetMinor, 100L + tolerancePct);
        return left <= right;
    }
}
```

### Adım 3.3: Z3 Java API ile Sınır Değer Üreticisi ve jqwik Oracle Testi

`src/test/java/com/teklifakisi/proposal/domain/BudgetCompatibilityZ3PropertyTest.java`:

```java
package com.teklifakisi.proposal.domain;

import com.microsoft.z3.*;
import net.jqwik.api.*;
import net.jqwik.api.constraints.IntRange;
import net.jqwik.api.constraints.LongRange;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

class BudgetCompatibilityZ3PropertyTest {

    private final BudgetCompatibilitySpec spec = new BudgetCompatibilitySpec();

    record BudgetScenario(long minBudget, long maxBudget, long offer, int tolerancePct, boolean expected) {}

    /**
     * 1. Oracle Eşdeğerlik Testi:
     * jqwik'in ürettiği her rastgele girdi için Java kodu ile Z3 kısıt sistemi
     * birebir aynı sonucu (true/false) üretmelidir.
     */
    @Property(tries = 300)
    void javaSpecMustMatchZ3Oracle(
            @ForAll @LongRange(min = 0, max = 60_000_000) long minBudget,
            @ForAll @LongRange(min = 0, max = 60_000_000) long maxBudget,
            @ForAll @LongRange(min = 0, max = 65_000_000) long offer,
            @ForAll @IntRange(min = -5, max = 15) int tolerancePct) {

        boolean javaResult = spec.isCompatible(minBudget, maxBudget, offer, tolerancePct);
        boolean z3Result = evaluateWithZ3Oracle(minBudget, maxBudget, offer, tolerancePct);

        assertThat(javaResult)
                .as("min=%d, max=%d, offer=%d, tol=%d", minBudget, maxBudget, offer, tolerancePct)
                .isEqualTo(z3Result);
    }

    /**
     * 2. Z3-Güvenli Sınır Değer Testi:
     * Z3'ün tam sınır çizgisinden (offer * 100 == maxBudget * (100 + tol) ve +1 kuruş aşımı)
     * ürettiği somut modelleri jqwik @Provide üzerinden test eder.
     */
    @Property
    void z3GeneratedBoundaryModelsMustHold(@ForAll("z3BoundaryScenarios") BudgetScenario s) {
        boolean actual = spec.isCompatible(s.minBudget(), s.maxBudget(), s.offer(), s.tolerancePct());
        assertThat(actual).isEqualTo(s.expected());
    }

    @Provide
    Arbitrary<BudgetScenario> z3BoundaryScenarios() {
        List<BudgetScenario> scenarios = new ArrayList<>();
        try (Context ctx = new Context(Map.of("model", "true"))) {
            IntExpr minB = ctx.mkIntConst("minB");
            IntExpr maxB = ctx.mkIntConst("maxB");
            IntExpr offer = ctx.mkIntConst("offer");
            IntExpr tol = ctx.mkIntConst("tol");

            Solver solver = ctx.mkSolver();
            solver.add(
                    ctx.mkGe(minB, ctx.mkInt(50_000)),
                    ctx.mkLe(minB, maxB),
                    ctx.mkLe(maxB, ctx.mkInt(50_000_000)),
                    ctx.mkGe(tol, ctx.mkInt(0)),
                    ctx.mkLe(tol, ctx.mkInt(10)),
                    // Tam üst sınır eşitliği: offer * 100 == maxB * (100 + tol)
                    ctx.mkEq(
                            ctx.mkMul(offer, ctx.mkInt(100)),
                            ctx.mkMul(maxB, ctx.mkAdd(ctx.mkInt(100), tol))
                    )
            );

            // Z3'ten 10 farklı sınır modeli üret (her seferinde önceki çözümü dışlayarak)
            for (int i = 0; i < 10 && solver.check() == Status.SATISFIABLE; i++) {
                Model m = solver.getModel();
                long minVal = ((IntNum) m.evaluate(minB, false)).getInt64();
                long maxVal = ((IntNum) m.evaluate(maxB, false)).getInt64();
                long offVal = ((IntNum) m.evaluate(offer, false)).getInt64();
                int tolVal = ((IntNum) m.evaluate(tol, false)).getInt();

                // Tam sınır geçerli olmalı, +1 kuruş fazlası geçersiz olmalı
                scenarios.add(new BudgetScenario(minVal, maxVal, offVal, tolVal, true));
                scenarios.add(new BudgetScenario(minVal, maxVal, offVal + 1, tolVal, false));

                // Çeşitlilik için aynı maxB'yi bir sonraki iterasyonda yasakla
                solver.add(ctx.mkNot(ctx.mkEq(maxB, ctx.mkInt(maxVal))));
            }
        }
        return Arbitraries.of(scenarios);
    }

    private boolean evaluateWithZ3Oracle(long minBVal, long maxBVal, long offerVal, int tolVal) {
        try (Context ctx = new Context()) {
            IntExpr minB = ctx.mkInt(minBVal);
            IntExpr maxB = ctx.mkInt(maxBVal);
            IntExpr offer = ctx.mkInt(offerVal);
            IntExpr tol = ctx.mkInt(tolVal);

            Solver s = ctx.mkSolver();
            s.add(
                    ctx.mkGe(minB, ctx.mkInt(50_000)),
                    ctx.mkLe(maxB, ctx.mkInt(50_000_000)),
                    ctx.mkLe(minB, maxB),
                    ctx.mkGe(tol, ctx.mkInt(0)),
                    ctx.mkLe(tol, ctx.mkInt(10)),
                    ctx.mkGe(offer, minB),
                    ctx.mkLe(
                            ctx.mkMul(offer, ctx.mkInt(100)),
                            ctx.mkMul(maxB, ctx.mkAdd(ctx.mkInt(100), tol))
                    )
            );
            return s.check() == Status.SATISFIABLE;
        }
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Test süitini standart Maven komutuyla çalıştırıyoruz:

```bash
./mvnw test -Dtest=BudgetCompatibilityZ3PropertyTest
```

`jqwik` çıktısı, hem 300 rastgele senaryoda Z3 oracle eşdeğerliğini hem de Z3'ün ürettiği 20 keskin sınır senaryosunu (`offer` ve `offer + 1`) raporlar:

```text
timestamp = ..., BudgetCompatibilityZ3PropertyTest:javaSpecMustMatchZ3Oracle
  tries = 300 | checks = 300 | generation = RANDOMIZED | status = PASSED
timestamp = ..., BudgetCompatibilityZ3PropertyTest:z3GeneratedBoundaryModelsMustHold
  tries = 20  | checks = 20  | generation = EXHAUSTIVE | status = PASSED
```

**Kritik Korkuluk (`try-with-resources`):** `com.microsoft.z3.Context` native bellek tutar. Bu nedenle her zaman `try (Context ctx = new Context(...))` bloğu içinde açılmalı; ayrıca ArchUnit kuralıyla `com.microsoft.z3..` paketinin `src/main/java` içinde kesinlikle import edilemeyeceği garanti altına alınmalıdır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste şunları tamamladık:
- `z3-turnkey` ile Z3'ü yalnızca test kapsamında Java 25 projemize dahil ettik.
- `BudgetCompatibilitySpec` domain sınıfını Z3 oracle'ına karşı `jqwik` ile 300 rastgele denemede doğruladık.
- Z3'ün ürettiği tam sınır değerlerini (`offer * 100 == maxB * (100 + tol)`) `+1` kuruş negatif varyasyonlarıyla `jqwik` `@Provide` metoduna aktardık.

**Sonraki Ders (Ders 9.5):** Bölüm 9'un kapanışında SDD iş akışının en yüksek kaldıraçlı noktasına çıkacağız: Henüz tek satır Java kodu yazmadan, Claude Code'un Markdown iş kurallarını Z3 kısıtlarına çevirerek spesifikasyon çelişkilerini `unsat_core` ile nasıl yakaladığını ve spec'i nasıl düzelttiğini uygulayacağız.
