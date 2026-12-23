# Ders 3.2: Java 25 Özellikleri ile Temiz Domain Modelleme

> **Hedef:** Java 25 LTS ile kararlı hale gelen modern dil özelliklerini (Records, Sealed Interfaces, Exhaustive Pattern Matching, Flexible Constructor Bodies, Scoped Values, Module Import Declarations ve Primitive Types in Patterns) kullanarak TeklifAkışı domain kurallarını derleme zamanında güvenli ve okunabilir biçimde modellemek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Domain-Driven Design'da amaç, iş kurallarını (invariants) dokümanlarda veya servis katmanındaki dağınık `if` bloklarında değil, doğrudan **tip sisteminin (type system)** içinde ifade etmektir. "Geçersiz durumları temsil edilemez kılmak" (make illegal states unrepresentable) ilkesi, hem insan hatalarını hem de yapay zekâ ajanlarının üretebileceği kenar durum (edge-case) bug'larını kökten azaltır.

Java 25 LTS (Eylül 2025), bu ilkeyi yıllardır hiç olmadığı kadar doğal bir söz dizimiyle uygulamamızı sağlar:

- **Records (JEP 395):** Değer nesneleri (Value Objects), komutlar (Commands) ve alan olayları (Domain Events) için değişmez (immutable), sıfır boilerplate veri taşıyıcıları.
- **Sealed Interfaces & Exhaustive Pattern Matching (`switch`):** Bir talebin veya teklifin yaşam döngüsü durumlarını kapalı cebirsel veri tipleri (Algebraic Data Types — ADT) olarak modelleme; yeni bir durum eklendiğinde tüm `switch` ifadelerinin derleme hatası vermesini sağlama.
- **Flexible Constructor Bodies (JEP 513):** Java 25 ile final olan bu özellik, yapıcı metotlarda `super(...)` veya `this(...)` çağrısından *önce* parametre doğrulaması ve ön hesaplama yapılmasına izin verir. Böylece bozuk bir Aggregate veya Entity nesnesi hiç oluşturulmadan reddedilir.
- **Scoped Values (JEP 506):** `ThreadLocal` bellek sızıntıları olmadan, özellikle Virtual Threads (Sanal İş Parçacıkları) üzerinde değişmez ve yapısal kapsamlı bağlam (ör. `TenantId`, `CorrelationId`, `ActorContext`) taşıma.
- **Module Import Declarations (JEP 511):** `import module java.base;` gibi tek satırlık modül içe aktarımlarıyla standart kütüphane gürültüsünü azaltma.
- **Primitive Types in Patterns (JEP 507 — Preview):** `switch` ve `instanceof` desenlerinde `int`, `long`, `double` gibi ilkel tipleri boxing maliyeti olmadan doğrudan eşleştirme (TeklifAkışı'nda puanlama ve komisyon/eşik hesaplamalarında).

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nın `proposals` (Teklifler) ve `shared` (Ortak Çekirdek) modüllerinde uygulayacağımız domain modelleme sözleşmesi aşağıdaki spesifikasyonda tanımlanmıştır:

```markdown
# SPEC-DOMAIN-001: Teklif Yaşam Döngüsü ve Değer Nesneleri

## Değişmezler (Invariants)
1. `Money`: Tutar negatif olamaz (`amount >= 0`), para birimi ISO-4217 uyumlu
   (`TRY`, `USD`, `EUR`) olmalıdır. Farklı para birimleri toplanamaz.
2. `ProposalState`: Bir teklif yalnızca şu 4 durumdan birinde olabilir:
   - `Draft(Instant createdAt)`
   - `Submitted(Instant submittedAt, Money offeredPrice, int deliveryDays)`
   - `Accepted(Instant acceptedAt, UUID contractId)`
   - `Rejected(Instant rejectedAt, String reason)`
3. Bir teklif `Submitted` durumundayken `deliveryDays` en az 1, en fazla 365 gün
   olmalıdır.
4. `Proposal` alt sınıfları (ör. `FixedPriceProposal`) üst sınıf yapıcısına
   geçmeden önce fiyat ve teslim süresi doğrulamasını yapmalıdır (fail-fast).
5. İstek bağlamındaki `ActorContext` (kimlik ve korelasyon ID), `ThreadLocal`
   yerine `ScopedValue` ile taşınacaktır.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Module Import Declarations (JEP 511) ve Records ile `Money` Değer Nesnesi

Java 25'te `import module java.base;` bildirimiyle `BigDecimal`, `Currency`, `Objects`, `UUID` gibi tüm temel sınıfları tek tek import etmeden temiz bir değer nesnesi yazabiliriz:

```java
package com.teklifakisi.shared;

import module java.base;

public record Money(BigDecimal amount, String currency) {

    private static final Set<String> SUPPORTED_CURRENCIES = Set.of("TRY", "USD", "EUR");

    public Money {
        Objects.requireNonNull(amount, "Tutar boş olamaz");
        Objects.requireNonNull(currency, "Para birimi boş olamaz");
        if (amount.signum() < 0) {
            throw new IllegalArgumentException("Tutar negatif olamaz: " + amount);
        }
        if (!SUPPORTED_CURRENCIES.contains(currency)) {
            throw new IllegalArgumentException("Desteklenmeyen para birimi: " + currency);
        }
        amount = amount.setScale(2, RoundingMode.HALF_UP);
    }

    public Money add(Money other) {
        if (!this.currency.equals(other.currency)) {
            throw new IllegalArgumentException(
                    "Farklı para birimleri toplanamaz: " + this.currency + " vs " + other.currency
            );
        }
        return new Money(this.amount.add(other.amount), this.currency);
    }

    public static Money tryOf(String value) {
        return new Money(new BigDecimal(value), "TRY");
    }
}
```

### 3.2. Sealed Interfaces ve Exhaustive Pattern Matching

Teklifin her durumunu yalnızca o durumda anlamlı olan alanlarla birlikte kapalı bir arayüz hiyerarşisinde modelliyoruz. Böylece `Draft` halindeki bir teklifin `contractId` alanının `null` olma ihtimali tip düzeyinde ortadan kalkar:

```java
package com.teklifakisi.proposals;

import module java.base;
import com.teklifakisi.shared.Money;

public sealed interface ProposalState
        permits ProposalState.Draft,
                ProposalState.Submitted,
                ProposalState.Accepted,
                ProposalState.Rejected {

    record Draft(Instant createdAt) implements ProposalState {
        public Draft {
            Objects.requireNonNull(createdAt, "createdAt zorunludur");
        }
    }

    record Submitted(Instant submittedAt, Money offeredPrice, int deliveryDays) implements ProposalState {
        public Submitted {
            Objects.requireNonNull(submittedAt, "submittedAt zorunludur");
            Objects.requireNonNull(offeredPrice, "offeredPrice zorunludur");
            if (deliveryDays < 1 || deliveryDays > 365) {
                throw new IllegalArgumentException("Teslim süresi 1-365 gün aralığında olmalıdır");
            }
        }
    }

    record Accepted(Instant acceptedAt, UUID contractId) implements ProposalState {
        public Accepted {
            Objects.requireNonNull(acceptedAt, "acceptedAt zorunludur");
            Objects.requireNonNull(contractId, "contractId zorunludur");
        }
    }

    record Rejected(Instant rejectedAt, String reason) implements ProposalState {
        public Rejected {
            Objects.requireNonNull(rejectedAt, "rejectedAt zorunludur");
            if (reason == null || reason.isBlank()) {
                throw new IllegalArgumentException("Ret gerekçesi boş olamaz");
            }
        }
    }
}
```

Bu kapalı hiyerarşi üzerinde `default` dalına ihtiyaç duymadan **kapsamlı (exhaustive) pattern matching** yazabiliriz:

```java
package com.teklifakisi.proposals;

public final class ProposalStatusSummarizer {

    private ProposalStatusSummarizer() {}

    public static String summarize(ProposalState state) {
        return switch (state) {
            case ProposalState.Draft(var createdAt) ->
                    "Taslak (Oluşturulma: " + createdAt + ")";
            case ProposalState.Submitted(_, var price, var days) ->
                    "Gönderildi — " + price.amount() + " " + price.currency() + " / " + days + " gün";
            case ProposalState.Accepted(_, var contractId) ->
                    "Kabul Edildi (Sözleşme: " + contractId + ")";
            case ProposalState.Rejected(_, var reason) ->
                    "Reddedildi: " + reason;
        };
    }
}
```

İleride `Withdrawn` (Geri Çekildi) durumu eklenirse, derleyici bu `switch` ifadesinin eksik kaldığını anında hata olarak bildirir. Ayrıca kullanılmayan bileşenler için `_` (Unnamed Patterns — JEP 456) kodu sadeleştirir.

### 3.3. Flexible Constructor Bodies (JEP 513) ile `super()` Öncesi Doğrulama

Java 25 öncesinde bir alt sınıf yapıcısında ilk satır mutlaka `super(...)` olmak zorundaydı; bu da doğrulama mantığını statik yardımcı metotlara sıkıştırmaya neden oluyordu. JEP 513 ile artık `super(...)` öncesi doğrudan doğrulama yapabiliyoruz:

```java
package com.teklifakisi.proposals;

import com.teklifakisi.shared.Money;
import java.util.Objects;
import java.util.UUID;

public abstract class BaseProposal {
    private final UUID id;
    private final UUID requestId;
    private final Money price;

    protected BaseProposal(UUID id, UUID requestId, Money price) {
        this.id = Objects.requireNonNull(id);
        this.requestId = Objects.requireNonNull(requestId);
        this.price = Objects.requireNonNull(price);
    }

    public UUID id() { return id; }
    public UUID requestId() { return requestId; }
    public Money price() { return price; }
}

public final class FixedPriceProposal extends BaseProposal {
    private final int deliveryDays;

    public FixedPriceProposal(UUID id, UUID requestId, Money price, int deliveryDays) {
        // Java 25 JEP 513: super() çağrısından önce domain değişmezlerini doğrula!
        if (price == null || price.amount().signum() <= 0) {
            throw new IllegalArgumentException("Sabit fiyatlı teklif tutarı sıfırdan büyük olmalıdır");
        }
        if (deliveryDays < 1 || deliveryDays > 365) {
            throw new IllegalArgumentException("Teslim süresi 1-365 gün arasında olmalıdır");
        }
        super(id, requestId, price);
        this.deliveryDays = deliveryDays;
    }

    public int deliveryDays() { return deliveryDays; }
}
```

### 3.4. Scoped Values (JEP 506) ile Güvenli İşlem Bağlamı

HTTP isteğinden veya asenkron olay dinleyicisinden gelen aktör bilgisini `ThreadLocal` sızıntı riski olmadan Virtual Threads üzerinde taşıyalım:

```java
package com.teklifakisi.shared;

import java.util.UUID;

public record ActorContext(UUID userId, String role, String correlationId) {

    public static final ScopedValue<ActorContext> CURRENT = ScopedValue.newInstance();

    public static ActorContext requireCurrent() {
        return CURRENT.orElseThrow(() ->
                new IllegalStateException("Aktif ActorContext bulunamadı"));
    }
}
```

Kullanım sırasında kapsam blok sonunda otomatik temizlenir:

```java
ScopedValue.where(ActorContext.CURRENT, new ActorContext(userId, "PROVIDER", correlationId))
        .run(() -> submitProposalUseCase.execute(command));
```

### 3.5. Primitive Types in Patterns (JEP 507) ile İtibar Puanı Sınıflandırması

`reputation` modülünde ilkel `int` puan değerlerini kutulama (boxing) yapmadan doğrudan `switch` guard'larıyla sınıflandırabiliriz (`--enable-preview` ile):

```java
package com.teklifakisi.reputation;

public final class TrustTierClassifier {

    private TrustTierClassifier() {}

    public static String classify(int trustScore) {
        return switch (trustScore) {
            case int s when s < 0 || s > 100 ->
                    throw new IllegalArgumentException("Güven puanı 0-100 aralığında olmalıdır");
            case int s when s >= 90 -> "PLATINUM";
            case int s when s >= 75 -> "GOLD";
            case int s when s >= 50 -> "SILVER";
            default -> "STANDARD";
        };
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Domain kurallarının gerçekten tip ve yapıcı düzeyinde korunduğunu hızlı, sıfır Spring bağlamı gerektiren birim testleriyle doğrularız:

```java
package com.teklifakisi.proposals;

import com.teklifakisi.shared.ActorContext;
import com.teklifakisi.shared.Money;
import java.util.UUID;
import org.junit.jupiter.api.Test;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class ProposalDomainModelTest {

    @Test
    void shouldRejectZeroPriceBeforeSuperConstructor() {
        assertThatThrownBy(() -> new FixedPriceProposal(
                UUID.randomUUID(), UUID.randomUUID(), Money.tryOf("0.00"), 10
        ))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("sıfırdan büyük");
    }

    @Test
    void shouldIsolateActorContextWithinScopedValue() {
        var actor = new ActorContext(UUID.randomUUID(), "CUSTOMER", "corr-101");

        ScopedValue.where(ActorContext.CURRENT, actor).run(() ->
                assertThat(ActorContext.requireCurrent().correlationId()).isEqualTo("corr-101")
        );

        assertThat(ActorContext.CURRENT.isBound()).isFalse();
    }
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste Java 25'in domain modelleme gücünü TeklifAkışı üzerinde uyguladık:
- [x] `import module java.base;` ve `record` ile değişmez `Money` değer nesnesini yazdık.
- [x] `sealed interface` ve kapsamlı `switch` pattern matching ile geçersiz teklif durumlarını tip sisteminde imkânsız kıldık.
- [x] JEP 513 (Flexible Constructor Bodies) ile `super()` öncesi fail-fast doğrulama yaptık.
- [x] JEP 506 (`ScopedValue`) ile Virtual Threads uyumlu, sızıntısız `ActorContext` kurduk.

Şimdi bu temiz Java 25 sınıflarını barındıracak gerçek Maven projesini, bağımlılıklarını ve 8 modüllü Spring Modulith paket hiyerarşisini inşa etme zamanı. **Ders 3.3**'te `pom.xml`, `@ApplicationModule`, `internal` gizliliği ve `@NamedInterface` kurulumunu adım adım yapacağız.
