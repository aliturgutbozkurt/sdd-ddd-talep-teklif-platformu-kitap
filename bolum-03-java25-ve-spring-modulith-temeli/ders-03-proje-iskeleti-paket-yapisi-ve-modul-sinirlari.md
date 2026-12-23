# Ders 3.3: Proje İskeleti, Paket Yapısı ve Modül Sınırlarının (`@ApplicationModule`) Kurulumu

> **Hedef:** TeklifAkışı platformunun Maven `pom.xml` yapılandırmasını (Java 25, Spring Boot, Spring Modulith, jOOQ, Flyway, Testcontainers), 8 Bounded Context paket düzenini ve `@ApplicationModule`, `internal` gizliliği ile `@NamedInterface` sınır sözleşmelerini üretime hazır biçimde kurmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Geleneksel Java projelerinde sıkça yapılan **katmana göre paketleme (package-by-layer)** — yani `controller`, `service`, `repository`, `entity` şeklinde yatay paketler oluşturmak — modüler monolitin baş düşmanıdır. Yatay paketlemede her sınıf başka paketlerden erişilebilmek için `public` yapılmak zorundadır; bu da kısa sürede tüm iş bağlamlarının birbirinin iç detayına sızdığı bir bağımlılık düğümü yaratır.

Spring Modulith, **özelliğe/bağlama göre paketleme (package-by-feature / Bounded Context)** disiplinini zorunlu kılar:

1. Ana uygulama sınıfının (`com.teklifakisi.TeklifAkisiApplication`) hemen altındaki her birinci seviye paket, otomatik olarak bir **Application Module** kabul edilir.
2. Modülün kök paketindeki `public` tipler o modülün **resmî dış API'sidir** (olaylar, komutlar, sorgu arayüzleri, DTO'lar).
3. Modül altındaki `internal` paketi ve alt paketleri **kesinlikle gizlidir**; başka hiçbir modül bunlara referans veremez.
4. Bir modülün belirli alt paketlerini kontrollü biçimde dışarıya açmak gerekiyorsa `@NamedInterface` anotasyonu kullanılır.
5. `package-info.java` içindeki `@ApplicationModule(allowedDependencies = ...)` beyanı ile modülün yalnızca hangi diğer modüllere bağımlı olabileceği beyaz liste (whitelist) mantığıyla kilitlenir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nın modül haritası ve bağımlılık matrisi aşağıdaki SDD sözleşmesiyle sabitlenir:

```markdown
# SPEC-ARCH-002: Paket Düzeni ve İzin Verilen Modül Bağımlılıkları

## Kök Paket: `com.teklifakisi`
| Modül | Sorumluluk | İzin Verilen Bağımlılıklar (`allowedDependencies`) |
|---|---|---|
| `shared` | Ortak değer nesneleri (`Money`, `ActorContext`) | (Yok — `OPEN` paylaşılan çekirdek) |
| `requests` | Hizmet talebi oluşturma ve yayınlama | `shared` |
| `proposals` | Tedarikçi teklifleri ve revizyonlar | `shared`, `requests :: api` |
| `matching` | Talep-tedarikçi akıllı eşleştirme | `shared`, `requests`, `reputation :: scoring` |
| `contracts` | Kabul edilen tekliften sözleşme üretimi | `shared`, `proposals` |
| `notifications` | E-posta, push ve platform içi bildirimler | `shared`, `requests`, `proposals`, `contracts` |
| `reputation` | Güven puanı ve değerlendirme geçmişi | `shared`, `contracts` |
| `disputes` | Uyuşmazlık kaydı ve çözüm akışı | `shared`, `contracts` |

## Kural
- Hiçbir modül başka bir modülün `internal` paketine erişemez.
- `proposals` modülü `requests` modülünün yalnızca `@NamedInterface("api")`
  paketine erişebilir; iç repository veya use case sınıflarına erişemez.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Maven `pom.xml` Yapılandırması

Java 25, Spring Boot, Spring Modulith, PostgreSQL, jOOQ, Flyway ve Testcontainers bağımlılıklarını tek bir tutarlı BOM (Bill of Materials) altında topluyoruz:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 https://maven.apache.org/xsd/maven-4.0.0.xsd">
    <modelVersion>4.0.0</modelVersion>

    <parent>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-parent</artifactId>
        <version>4.0.0</version>
        <relativePath/>
    </parent>

    <groupId>com.teklifakisi</groupId>
    <artifactId>teklifakisi-platform</artifactId>
    <version>0.1.0-SNAPSHOT</version>

    <properties>
        <java.version>25</java.version>
        <spring-modulith.version>2.0.0</spring-modulith.version>
    </properties>

    <dependencyManagement>
        <dependencies>
            <dependency>
                <groupId>org.springframework.modulith</groupId>
                <artifactId>spring-modulith-bom</artifactId>
                <version>${spring-modulith.version}</version>
                <type>pom</type>
                <scope>import</scope>
            </dependency>
        </dependencies>
    </dependencyManagement>

    <dependencies>
        <!-- Web ve Doğrulama -->
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-web</artifactId>
        </dependency>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-validation</artifactId>
        </dependency>

        <!-- Veri Erişimi: jOOQ + Flyway + PostgreSQL -->
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-jooq</artifactId>
        </dependency>
        <dependency>
            <groupId>org.flywaydb</groupId>
            <artifactId>flyway-core</artifactId>
        </dependency>
        <dependency>
            <groupId>org.flywaydb</groupId>
            <artifactId>flyway-database-postgresql</artifactId>
        </dependency>
        <dependency>
            <groupId>org.postgresql</groupId>
            <artifactId>postgresql</artifactId>
            <scope>runtime</scope>
        </dependency>

        <!-- Spring Modulith Çekirdek ve JDBC Event Outbox -->
        <dependency>
            <groupId>org.springframework.modulith</groupId>
            <artifactId>spring-modulith-starter-core</artifactId>
        </dependency>
        <dependency>
            <groupId>org.springframework.modulith</groupId>
            <artifactId>spring-modulith-starter-jdbc</artifactId>
        </dependency>

        <!-- Test ve Mimari Korkuluklar -->
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-starter-test</artifactId>
            <scope>test</scope>
        </dependency>
        <dependency>
            <groupId>org.springframework.modulith</groupId>
            <artifactId>spring-modulith-starter-test</artifactId>
            <scope>test</scope>
        </dependency>
        <dependency>
            <groupId>org.springframework.boot</groupId>
            <artifactId>spring-boot-testcontainers</artifactId>
            <scope>test</scope>
        </dependency>
        <dependency>
            <groupId>org.testcontainers</groupId>
            <artifactId>postgresql</artifactId>
            <scope>test</scope>
        </dependency>
    </dependencies>

    <build>
        <plugins>
            <plugin>
                <groupId>org.apache.maven.plugins</groupId>
                <artifactId>maven-compiler-plugin</artifactId>
                <configuration>
                    <release>25</release>
                </configuration>
            </plugin>
        </plugins>
    </build>
</project>
```

### 3.2. Dizin ve Paket İskeleti

```text
src/main/java/com/teklifakisi/
├── TeklifAkisiApplication.java
├── shared/
│   ├── package-info.java          (@ApplicationModule(type = Type.OPEN))
│   ├── Money.java
│   └── ActorContext.java
├── requests/
│   ├── package-info.java          (@ApplicationModule)
│   ├── ServiceRequestPublished.java
│   ├── api/
│   │   ├── package-info.java      (@NamedInterface("api"))
│   │   └── RequestSummaryQuery.java
│   └── internal/
│       ├── PublishServiceRequestUseCase.java
│       └── ServiceRequestJooqRepository.java
├── proposals/
│   ├── package-info.java          (@ApplicationModule(allowedDependencies = {"shared", "requests :: api"}))
│   ├── ProposalSubmitted.java
│   └── internal/
│       └── SubmitProposalUseCase.java
├── matching/
├── contracts/
├── notifications/
├── reputation/
└── disputes/
```

### 3.3. `package-info.java`, `@ApplicationModule` ve `@NamedInterface` Tanımları

Ortak çekirdek (`shared`) modülünü tüm modüllere açık (`Type.OPEN`) olarak işaretliyoruz:

```java
@org.springframework.modulith.ApplicationModule(
        displayName = "Ortak Çekirdek",
        type = org.springframework.modulith.ApplicationModule.Type.OPEN
)
package com.teklifakisi.shared;
```

`requests` modülünün dışa açtığı dar sorgu arayüzünü `@NamedInterface("api")` ile işaretliyoruz:

```java
@org.springframework.modulith.NamedInterface("api")
package com.teklifakisi.requests.api;
```

```java
package com.teklifakisi.requests.api;

import com.teklifakisi.shared.Money;
import java.util.Optional;
import java.util.UUID;

public interface RequestSummaryQuery {

    Optional<RequestSummary> findActiveById(UUID requestId);

    record RequestSummary(UUID requestId, String categoryCode, Money maxBudget, boolean openForProposals) {}
}
```

Son olarak `proposals` modülünün `package-info.java` dosyasında, `requests` modülünün yalnızca `api` isimli arayüzüne bağımlı olabileceğini açıkça beyan ediyoruz:

```java
@org.springframework.modulith.ApplicationModule(
        displayName = "Teklif Yönetimi",
        allowedDependencies = { "shared", "requests :: api" }
)
package com.teklifakisi.proposals;
```

Bu yapılandırma sayesinde `proposals` içindeki bir sınıf `RequestSummaryQuery` arayüzünü güvenle çağırabilirken, `com.teklifakisi.requests.internal.ServiceRequestJooqRepository` sınıfına dokunmaya kalktığı anda Spring Modulith bunu kesin bir mimari ihlal olarak raporlar.

## 4. Doğrulama, Test ve Korkuluklar

Modül sınırlarının ve `@NamedInterface` sözleşmelerinin doğru algılandığını doğrulamak için modül envanterini kontrol eden bir test ekleriz:

```java
package com.teklifakisi;

import org.junit.jupiter.api.Test;
import org.springframework.modulith.core.ApplicationModules;

import static org.assertj.core.api.Assertions.assertThat;

class ModuleStructureVerificationTest {

    @Test
    void shouldDiscoverAllEightBoundedContextModules() {
        var modules = ApplicationModules.of(TeklifAkisiApplication.class);

        modules.verify();

        var moduleNames = modules.stream()
                .map(m -> m.getIdentifier().toString())
                .toList();

        assertThat(moduleNames).containsExactlyInAnyOrder(
                "shared", "requests", "proposals", "matching",
                "contracts", "notifications", "reputation", "disputes"
        );
    }
}
```

Ayrıca `mvn test -Dtest=ModuleStructureVerificationTest` komutu saniyeler içinde çalışır; veritabanı veya Docker konteyneri kaldırmadan bytecode analizi (ArchUnit tabanlı) yaparak tüm paket yapısını denetler.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste TeklifAkışı'nın fiziksel ve mantıksal iskeletini inşa ettik:
- [x] Java 25, Spring Boot, Spring Modulith, jOOQ, Flyway ve Testcontainers ile `pom.xml` dosyasını kurduk.
- [x] 8 Bounded Context'i yatay katmanlar yerine dikey modüller olarak paketledik.
- [x] `package-info.java` içinde `@ApplicationModule(allowedDependencies = ...)` ve `@NamedInterface` ile sıkı sözleşmeler tanımladık.
- [x] Bytecode düzeyinde modül yapısını doğrulayan hızlı mimari testi devreye aldık.

Modüller arası senkron erişimi daraltıp kilitlediğimize göre, şimdi iş süreçlerinin bel kemiği olan **asenkron olay iletişimini** veri kaybı olmadan nasıl güvence altına alacağımıza bakalım. **Ders 3.4**'te Spring Modulith Event Publication Registry ve Transactional Outbox kalıbını uygulayacağız.
