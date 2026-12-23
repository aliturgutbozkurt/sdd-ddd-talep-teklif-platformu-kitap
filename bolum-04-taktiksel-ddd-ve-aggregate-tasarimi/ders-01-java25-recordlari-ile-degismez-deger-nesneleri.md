# Ders 4.1: Java 25 Record'ları ile Değişmez Değer Nesneleri (Value Objects)

> **Hedef:** İlkel tip takıntısından (Primitive Obsession) kurtulup, Java 25 `record` yapıları ve compact constructor doğrulamalarıyla `TeklifAkışı` çekirdek alanının kendi kendini koruyan, değişmez (immutable) Değer Nesnelerini (Value Objects) tasarlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Kurumsal Java projelerinde en sık karşılaşılan ancak en geç fark edilen tasarım kusurlarından biri **Primitive Obsession** (İlkel Tip Takıntısı) anti-kalıbıdır. Bir talep oluşturma metodunun imzasında `(UUID tenantId, UUID requestId, double minBudget, double maxBudget, String currency, Instant deadline)` gibi ham tipler gördüğünüzde, alan kuralları derleyicinin koruma alanından çıkmış demektir. Yanlışlıkla `tenantId` ile `requestId` yer değiştirdiğinde derleyici sessiz kalır; `double` ile kuruş hesabı yapıldığında kayan nokta yuvarlama hataları (`0.1 + 0.2 != 0.3`) mali tutarsızlıklara yol açar; `maxBudget < minBudget` kontrolü servis katmanlarına dağınık `if` blokları halinde sızar.

Domain-Driven Design (DDD) bu problemi **Value Object (Değer Nesnesi)** kavramıyla çözer. Bir Değer Nesnesinin üç temel özelliği vardır:

1. **Kimliksizlik (Identity-less):** İki değer nesnesi, içerdikleri tüm öznitelikler eşitse eşittir (`100 TRY == 100 TRY`). Veritabanı kimlikleri yoktur.
2. **Değişmezlik (Immutability):** Oluşturulduktan sonra iç durumu değiştirilemez. Bir işlem (örneğin iki para miktarını toplamak) mevcut nesneyi değiştirmez, yeni bir değer nesnesi döndürür.
3. **Kendi Kendini Doğrulama (Self-Validation):** Geçersiz bir değer nesnesi bellekte **hiçbir zaman** var olamaz. Negatif bütçe veya geçmiş tarihli bir son teslim tarihi daha nesne oluşturulurken (construction time) reddedilir.

Java 25 ile olgunlaşan `record` yapısı, Value Object tasarımı için ideal dil mekanizmasıdır. `equals`, `hashCode` ve `toString` metotlarını yapısal eşitliğe göre otomatik üretir; tüm alanları `final` yapar ve **compact constructor** sözdizimiyle doğrulama mantığını gürültüsüz bir şekilde doğrudan tipe gömer.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Spec-Driven Development (SDD) yaklaşımında kod yazmadan önce ortak çekirdek (Shared Kernel) değer nesnelerinin sözleşmesini `specs/shared/value-objects.md` dosyasında açıkça tanımlarız. Bu spesifikasyon hem geliştiriciler hem de Claude Code için kesin bir doğruluk kaynağıdır:

```markdown
# Spec: Shared Kernel Değer Nesneleri

## 1. Money
- Tutar kesinlikle `double` veya `float` ile tutulmaz; kuruş/en küçük para birimi
  bazında `long minorUnits` ve ISO-4217 `java.util.Currency` kullanılır.
- Negatif tutar kabul edilmez (`minorUnits >= 0`).
- Aritmetik işlemler (`add`, `subtract`, `isGreaterThan`) yalnızca aynı para
  birimine sahip `Money` örnekleri arasında yapılabilir; aksi halde
  `CurrencyMismatchException` fırlatılır.

## 2. BudgetRange
- `min` ve `max` birer `Money` örneğidir.
- `min` ve `max` aynı para biriminde olmalıdır.
- `min <= max` değişmezi (invariant) her zaman korunmalıdır.
- `contains(Money amount)` metodu, teklif tutarının bütçe aralığında olup
  olmadığını kontrol eder.

## 3. Güçlü Kimlikler (Strongly-Typed IDs)
- `TenantId`, `ServiceRequestId`, `ProposalId`, `ProviderId` null olamaz.
- Zaman sıralı (time-ordered) UUIDv7 desteklenir; metin serileştirme
  standart UUID formatındadır.

## 4. Deadline
- `Instant` tabanlıdır, `null` olamaz.
- Yeni bir talep için oluşturulurken referans saat (`Clock`) üzerinden gelecekte
  olduğu doğrulanır.
```

**Mimari Karar (ADR Özeti):** Para temsilinde `BigDecimal` yerine `long minorUnits` tercih ettik. `TeklifAkışı` komisyonsuz net fiyat modeliyle çalıştığı için kesirli kuruş (ör. `0.001 TRY`) hesaplamalarına ihtiyaç yoktur; `long` tamsayı aritmetiği hem bellek dostu hem de overflow/ölçek (scale) karmaşasından uzaktır.

## 3. Adım Adım Uygulama (TeklifAkışı)

Ortak çekirdek değer nesnelerini `com.teklifakisi.shared.domain` paketinde sıfır framework bağımlılığıyla (yalnızca standart Java 25 API'si) uyguluyoruz.

### 3.1. Güçlü Kimlik Tipleri (Strongly-Typed IDs)

`UUID` tipini doğrudan metod imzalarında kullanmak yerine her varlık için ayrı bir `record` tanımlıyoruz:

```java
package com.teklifakisi.shared.domain;

import java.util.Objects;
import java.util.UUID;

public record TenantId(UUID value) {
    public TenantId {
        Objects.requireNonNull(value, "TenantId bos olamaz");
    }

    public static TenantId of(String raw) {
        return new TenantId(UUID.fromString(Objects.requireNonNull(raw)));
    }

    public static TenantId generate() {
        return new TenantId(UUID.randomUUID());
    }
}
```

Aynı kalıpla `ServiceRequestId`, `ProposalId` ve `ProviderId` değer nesnelerini tanımlıyoruz:

```java
package com.teklifakisi.shared.domain;

import java.util.Objects;
import java.util.UUID;

public record ServiceRequestId(UUID value) {
    public ServiceRequestId {
        Objects.requireNonNull(value, "ServiceRequestId bos olamaz");
    }

    public static ServiceRequestId generate() {
        return new ServiceRequestId(UUID.randomUUID());
    }
}

public record ProposalId(UUID value) {
    public ProposalId {
        Objects.requireNonNull(value, "ProposalId bos olamaz");
    }

    public static ProposalId generate() {
        return new ProposalId(UUID.randomUUID());
    }
}
```

Artık bir servis metodunda `award(ServiceRequestId requestId, ProposalId proposalId)` yazdığımızda parametrelerin yanlış sırayla geçilmesi derleme zamanında imkânsız hale gelir.

### 3.2. `Money` ve Alan Aritmetiği

Kuruş tabanlı `Money` değer nesnesi, hem para birimi uyumsuzluğunu hem de negatif sonuçları engelleyen kapalı (closed) alan aritmetiği sunar:

```java
package com.teklifakisi.shared.domain;

import java.math.BigDecimal;
import java.util.Currency;
import java.util.Objects;

public record Money(long minorUnits, Currency currency) implements Comparable<Money> {

    public static final Currency TRY = Currency.getInstance("TRY");
    public static final Currency EUR = Currency.getInstance("EUR");

    public Money {
        Objects.requireNonNull(currency, "Para birimi bos olamaz");
        if (minorUnits < 0) {
            throw new IllegalArgumentException(
                "Para tutari negatif olamaz: " + minorUnits
            );
        }
    }

    public static Money ofTry(long kurus) {
        return new Money(kurus, TRY);
    }

    public static Money ofMajor(long majorUnits, Currency currency) {
        int fractionDigits = currency.getDefaultFractionDigits();
        long multiplier = (long) Math.pow(10, Math.max(fractionDigits, 0));
        return new Money(Math.multiplyExact(majorUnits, multiplier), currency);
    }

    public Money add(Money other) {
        requireSameCurrency(other);
        return new Money(Math.addExact(this.minorUnits, other.minorUnits), this.currency);
    }

    public Money subtract(Money other) {
        requireSameCurrency(other);
        long result = Math.subtractExact(this.minorUnits, other.minorUnits);
        if (result < 0) {
            throw new IllegalArgumentException("Cikarma sonucu negatif olamaz");
        }
        return new Money(result, this.currency);
    }

    public boolean isGreaterThan(Money other) {
        requireSameCurrency(other);
        return this.minorUnits > other.minorUnits;
    }

    public boolean isLessThanOrEqual(Money other) {
        requireSameCurrency(other);
        return this.minorUnits <= other.minorUnits;
    }

    public BigDecimal toMajorDecimal() {
        int scale = Math.max(currency.getDefaultFractionDigits(), 0);
        return BigDecimal.valueOf(minorUnits, scale);
    }

    private void requireSameCurrency(Money other) {
        Objects.requireNonNull(other, "Karsilastirilan Money bos olamaz");
        if (!this.currency.equals(other.currency)) {
            throw new IllegalArgumentException(
                "Para birimi uyumsuzlugu: %s ve %s".formatted(this.currency, other.currency)
            );
        }
    }

    @Override
    public int compareTo(Money other) {
        requireSameCurrency(other);
        return Long.compare(this.minorUnits, other.minorUnits);
    }
}
```

### 3.3. `BudgetRange` ve `Deadline` Değer Nesneleri

`BudgetRange`, iki `Money` nesnesini bir araya getirerek bütçe aralığı değişmezini korur. `Deadline` ise zaman kontrolünü sistem saatine doğrudan bağlanmadan (`Clock` enjeksiyonuyla) test edilebilir biçimde gerçekleştirir:

```java
package com.teklifakisi.shared.domain;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.Objects;

public record BudgetRange(Money min, Money max) {

    public BudgetRange {
        Objects.requireNonNull(min, "Minimum butce bos olamaz");
        Objects.requireNonNull(max, "Maksimum butce bos olamaz");
        if (!min.currency().equals(max.currency())) {
            throw new IllegalArgumentException("Butce araligi ayni para biriminde olmalidir");
        }
        if (min.isGreaterThan(max)) {
            throw new IllegalArgumentException(
                "Minimum butce maksimum butceden buyuk olamaz: %s > %s".formatted(min, max)
            );
        }
    }

    public boolean contains(Money amount) {
        Objects.requireNonNull(amount, "Kontrol edilecek tutar bos olamaz");
        if (!amount.currency().equals(min.currency())) {
            return false;
        }
        return !min.isGreaterThan(amount) && !amount.isGreaterThan(max);
    }
}

public record Deadline(Instant value) {

    public Deadline {
        Objects.requireNonNull(value, "Son tarih (Deadline) bos olamaz");
    }

    public static Deadline inFuture(Instant target, Clock clock, Duration minLeadTime) {
        Objects.requireNonNull(clock, "Clock bos olamaz");
        Objects.requireNonNull(minLeadTime, "Minimum sure bos olamaz");
        Instant earliestAllowed = clock.instant().plus(minLeadTime);
        if (target.isBefore(earliestAllowed)) {
            throw new IllegalArgumentException(
                "Son tarih en az %s sonra olmalidir".formatted(minLeadTime)
            );
        }
        return new Deadline(target);
    }

    public boolean isExpiredAt(Instant now) {
        return !now.isBefore(value);
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Değer nesnelerinin değişmezleri, veritabanı veya Spring context başlatılmadan milisaniyeler içinde çalışan saf birim testleriyle doğrulanır:

```java
package com.teklifakisi.shared.domain;

import org.junit.jupiter.api.Test;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;

import static org.assertj.core.api.Assertions.*;

class ValueObjectsTest {

    @Test
    void money_farkli_para_birimlerinde_toplanamaz() {
        var tryMoney = Money.ofMajor(1000, Money.TRY);
        var eurMoney = Money.ofMajor(100, Money.EUR);

        assertThatThrownBy(() -> tryMoney.add(eurMoney))
            .isInstanceOf(IllegalArgumentException.class)
            .hasMessageContaining("Para birimi uyumsuzlugu");
    }

    @Test
    void budget_range_min_max_invariantini_korur() {
        var min = Money.ofMajor(5000, Money.TRY);
        var max = Money.ofMajor(3000, Money.TRY);

        assertThatThrownBy(() -> new BudgetRange(min, max))
            .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void deadline_sabit_saat_ile_deterministik_dogrulanir() {
        Clock fixedClock = Clock.fixed(Instant.parse("2026-05-01T10:00:00Z"), ZoneOffset.UTC);
        Instant tooSoon = Instant.parse("2026-05-01T10:30:00Z");

        assertThatThrownBy(() -> Deadline.inFuture(tooSoon, fixedClock, Duration.ofHours(2)))
            .isInstanceOf(IllegalArgumentException.class);
    }
}
```

**Harness Korkuluğu:** ArchUnit kurallarıyla `com.teklifakisi..domain..` paketindeki sınıfların `java.time.Instant.now()` çağrısını doğrudan yapmasını yasaklayarak zaman bağımlı tüm alan kararlarının `Clock` veya `Instant` parametresiyle deterministik kalmasını garanti altına alırız.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste elde ettiğimiz kazanımlar:
- `TenantId`, `ServiceRequestId` ve `ProposalId` ile derleme zamanında tip güvenliği sağlandı.
- `Money` ile kayan nokta hataları ve para birimi karışıklıkları tamamen ortadan kaldırıldı.
- `BudgetRange` ve `Deadline` ile geçersiz durumların bellekte temsil edilmesi engellendi.

Bir sonraki ders olan **Ders 4.2**'de bu sağlam Değer Nesnelerini kullanarak `TeklifAkışı`'nın ilk büyük yapı taşı olan `ServiceRequest` (Talep) Aggregate Kökünü, yaşam döngüsü durumlarını ve değişmezlik kurallarını inşa edeceğiz.
