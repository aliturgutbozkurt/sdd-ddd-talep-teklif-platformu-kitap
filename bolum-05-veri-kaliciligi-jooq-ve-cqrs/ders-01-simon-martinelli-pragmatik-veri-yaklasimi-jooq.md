# Ders 5.1: Simon Martinelli'nin Pragmatik Veri Yaklaşımı: Neden jOOQ + Type-Safe SQL?

> **Hedef:** JPA/Hibernate tabanlı ORM yaklaşımının DDD domain modellerinde yarattığı yapısal bozulmaları analiz etmek ve Simon Martinelli'nin pragmatik veri yaklaşımıyla jOOQ kullanarak derleme zamanı tip güvenli, şeffaf SQL katmanını `TeklifAkışı` platformuna kurmak.

---

## 1. Kavramsal Temel ve Mimari Gerekçe

Kurumsal Java projelerinde veri kalıcılığı (persistence) denildiğinde refleks olarak JPA/Hibernate seçilir. Ancak Domain-Driven Design (DDD) ve Spec-Driven Development (SDD) disiplinlerini birlikte uyguladığımızda, ORM (Object-Relational Mapping) araçları ilk haftalarda hız kazandırıyor gibi görünse de sistem büyüdükçe ciddi bir **gizli karmaşıklık vergisi** ödetir.

Simon Martinelli'nin yıllar içinde savunduğu pragmatik veri yaklaşımı şu gözleme dayanır: *İlişkisel veritabanları ve SQL zaten son derece güçlü, deklaratif bir sorgu dilidir; onu nesne grafiğinin arkasına saklamak yerine, Java'nın tip sistemiyle birinci sınıf vatandaş haline getirmeliyiz.*

JPA/Hibernate kullanıldığında `TeklifAkışı` gibi talep-teklif akışının yoğun olduğu bir platformda şu dört temel problem kaçınılmaz olarak ortaya çıkar:

1. **Domain Model Kirlenmesi (Persistence Ignorance İhlali):** Aggregate Root sınıflarımız `@Entity`, `@Table`, `@OneToMany`, parametresiz `protected` constructor ve `final` olmayan alanlarla dolar. Java 25'in `record` tipleri, immutable Value Object'ler ve kapsüllenmiş invariant'lar ORM proxy mekanizmaları yüzünden sakatlanır.
2. **Lazy Loading ve `LazyInitializationException`:** Transaction sınırları dışına çıkan bir `ServiceRequest` nesnesinin teklif listesine erişildiğinde çalışma zamanında patlayan gizli sorgular, sistemin öngörülebilirliğini yok eder.
3. **Dirty Checking ve Beklenmeyen SQL:** Hibernate'in `PersistenceContext` içindeki bellek kopyalarıyla yaptığı otomatik değişiklik takibi, büyük işlemlerde bellek tüketimini artırır ve geliştiricinin tam olarak hangi `UPDATE` ifadesinin ne zaman çalıştığını görmesini zorlaştırır.
4. **N+1 Sorgu Patlaması:** İlişkisel grafik üzerinden gezinirken (graph traversal) farkında olmadan yüzlerce ek `SELECT` sorgusu üretilir.

Buna karşılık **jOOQ (Java Object Oriented Querying)** yaklaşımı veritabanı şemasını tek doğruluk kaynağı (Single Source of Truth) olarak kabul eder. Flyway ile yönetilen PostgreSQL şemasından derleme zamanında tip güvenli Java sınıfları üretir. Sonuç olarak:

| Kriter | JPA / Hibernate | jOOQ + Saf Domain Modeli |
| :--- | :--- | :--- |
| **Domain Modeli** | Anotasyonlu, proxy uyumlu, mutable | Saf Java 25 sınıfları & `record` tipleri |
| **SQL Kontrolü** | Dolaylı (HQL/JPQL/Criteria üretimi) | Doğrudan, %100 deterministik SQL |
| **Hata Yakalama** | Çoğunlukla çalışma zamanında | Derleme zamanında (tip ve sütun kontrolü) |
| **Okuma Performansı** | Entity grafiği yükleme maliyeti | Yalnızca gereken sütunlar, `MULTISET` desteği |
| **Aggregate Sınırları** | `@OneToMany` ile sızmaya açık | Açık ve kasıtlı repository eşlemesi |

---

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`TeklifAkışı` platformunun veri erişim katmanı için spesifikasyonumuzu `specs/adr/ADR-005-jooq-persistence.md` dosyasında yazılı bir kontrat olarak sabitliyoruz. Yapay zeka ajanları (Claude Code) ve ekip üyeleri bu spesifikasyona uymak zorundadır.

```markdown
# ADR-005: Veri Kalıcılığı İçin jOOQ ve Saf Domain Modeli

## Karar
- `com.teklifakisi.*.domain` paketleri altında hiçbir JPA (`jakarta.persistence.*`)
  veya jOOQ (`org.jooq.*`) bağımlılığı bulunamaz.
- Tüm veritabanı okumaları ve yazmaları, Flyway şemasından üretilmiş jOOQ
  tabloları (`com.teklifakisi.jooq.*`) üzerinden tip güvenli SQL ile yapılır.
- Aggregate'ler ile veritabanı satırları arasındaki dönüşüm (mapping),
  `infrastructure.persistence` paketindeki açık mapper sınıflarıyla gerçekleştirilir.

## Kabul Kriterleri
1. Domain sınıfları `final` veya `record` olabilir; parametresiz constructor zorunluluğu yoktur.
2. Şema sütun adı veya tipi değiştiğinde, ilgili jOOQ sorgusu derleme hatası vermelidir.
3. Çalışma zamanında gizli lazy-loading sorgusu kesinlikle tetiklenemez.
```

Bu tasarım kararında kritik nokta **çift yönlü temizliktir**: Domain katmanı veritabanını bilmez; veritabanı şeması ise jOOQ kod üreteci sayesinde Java derleyicisi tarafından sürekli denetlenir.

---

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk olarak `pom.xml` içinde jOOQ bağımlılığını ve Testcontainers + Flyway destekli jOOQ kod üretecini yapılandırıyoruz. Böylece `mvn generate-sources` çalıştığında geçici bir PostgreSQL konteyneri ayağa kalkar, Flyway göçlerini uygular ve güncel şemadan tip güvenli Java sınıflarını üretir.

```xml
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-jooq</artifactId>
</dependency>
<dependency>
    <groupId>org.postgresql</groupId>
    <artifactId>postgresql</artifactId>
    <scope>runtime</scope>
</dependency>
```

Maven eklenti yapılandırması (`jooq-codegen-maven` + `testcontainers-jooq-codegen-maven-plugin`):

```xml
<plugin>
    <groupId>org.jooq</groupId>
    <artifactId>jooq-codegen-maven</artifactId>
    <version>${jooq.version}</version>
    <executions>
        <execution>
            <id>jooq-codegen</id>
            <phase>generate-sources</phase>
            <goals>
                <goal>generate</goal>
            </goals>
        </execution>
    </executions>
    <configuration>
        <generator>
            <database>
                <name>org.jooq.meta.postgres.PostgresDatabase</name>
                <schemata>
                    <schema><inputSchema>requests</inputSchema></schema>
                    <schema><inputSchema>proposals</inputSchema></schema>
                    <schema><inputSchema>contracts</inputSchema></schema>
                </schemata>
            </database>
            <generate>
                <records>true</records>
                <immutablePojos>true</immutablePojos>
                <javaTimeTypes>true</javaTimeTypes>
            </generate>
            <target>
                <packageName>com.teklifakisi.jooq</packageName>
                <directory>target/generated-sources/jooq</directory>
            </target>
        </generator>
    </configuration>
</plugin>
```

Şimdi saf DDD Aggregate Root sınıfımıza bakalım. Hiçbir ORM anotasyonu içermez, tüm iş kurallarını (invariant) kendi içinde korur:

```java
package com.teklifakisi.requests.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Objects;
import java.util.UUID;

public final class ServiceRequest {

    private final RequestId id;
    private final CustomerId customerId;
    private final String title;
    private final Money budgetCap;
    private RequestStatus status;
    private final Instant createdAt;
    private long version;

    public ServiceRequest(
            RequestId id,
            CustomerId customerId,
            String title,
            Money budgetCap,
            RequestStatus status,
            Instant createdAt,
            long version) {
        if (title == null || title.isBlank() || title.length() < 10) {
            throw new IllegalArgumentException("Talep başlığı en az 10 karakter olmalıdır.");
        }
        this.id = Objects.requireNonNull(id);
        this.customerId = Objects.requireNonNull(customerId);
        this.title = title.trim();
        this.budgetCap = Objects.requireNonNull(budgetCap);
        this.status = Objects.requireNonNull(status);
        this.createdAt = Objects.requireNonNull(createdAt);
        this.version = version;
    }

    public void publish() {
        if (this.status != RequestStatus.DRAFT) {
            throw new IllegalStateException("Yalnızca DRAFT durumundaki talepler yayınlanabilir.");
        }
        this.status = RequestStatus.OPEN;
    }

    public RequestId id() { return id; }
    public CustomerId customerId() { return customerId; }
    public String title() { return title; }
    public Money budgetCap() { return budgetCap; }
    public RequestStatus status() { return status; }
    public Instant createdAt() { return createdAt; }
    public long version() { return version; }
}
```

Bu saf Aggregate'i veritabanına yazan jOOQ repository adaptörü ise açık, okunabilir ve tamamen tip güvenlidir:

```java
package com.teklifakisi.requests.infrastructure.persistence;

import static com.teklifakisi.jooq.requests.Tables.SERVICE_REQUESTS;

import com.teklifakisi.requests.domain.CustomerId;
import com.teklifakisi.requests.domain.Money;
import com.teklifakisi.requests.domain.RequestId;
import com.teklifakisi.requests.domain.RequestStatus;
import com.teklifakisi.requests.domain.ServiceRequest;
import com.teklifakisi.requests.domain.ServiceRequestRepository;
import java.util.Optional;
import org.jooq.DSLContext;
import org.springframework.stereotype.Repository;

@Repository
public class JooqServiceRequestRepository implements ServiceRequestRepository {

    private final DSLContext dsl;

    public JooqServiceRequestRepository(DSLContext dsl) {
        this.dsl = dsl;
    }

    @Override
    public void insert(ServiceRequest request) {
        dsl.insertInto(SERVICE_REQUESTS)
            .set(SERVICE_REQUESTS.ID, request.id().value())
            .set(SERVICE_REQUESTS.CUSTOMER_ID, request.customerId().value())
            .set(SERVICE_REQUESTS.TITLE, request.title())
            .set(SERVICE_REQUESTS.BUDGET_AMOUNT, request.budgetCap().amount())
            .set(SERVICE_REQUESTS.BUDGET_CURRENCY, request.budgetCap().currency())
            .set(SERVICE_REQUESTS.STATUS, request.status().name())
            .set(SERVICE_REQUESTS.CREATED_AT, request.createdAt())
            .set(SERVICE_REQUESTS.VERSION, request.version())
            .execute();
    }

    @Override
    public Optional<ServiceRequest> findById(RequestId id) {
        return dsl.selectFrom(SERVICE_REQUESTS)
            .where(SERVICE_REQUESTS.ID.eq(id.value()))
            .fetchOptional(record -> new ServiceRequest(
                new RequestId(record.getId()),
                new CustomerId(record.getCustomerId()),
                record.getTitle(),
                new Money(record.getBudgetAmount(), record.getBudgetCurrency()),
                RequestStatus.valueOf(record.getStatus()),
                record.getCreatedAt(),
                record.getVersion()
            ));
    }
}
```

---

## 4. Doğrulama, Test ve Korkuluklar

Domain katmanının gerçekten saf kaldığını ve hiçbir geliştiricinin (veya yapay zeka ajanının) domain sınıflarına JPA ya da jOOQ bağımlılığı sızdırmadığını ArchUnit korkuluğu ile her derlemede doğruluyoruz:

```java
package com.teklifakisi.architecture;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchRule;

@AnalyzeClasses(
    packages = "com.teklifakisi",
    importOptions = ImportOption.DoNotIncludeTests.class
)
class PersistencePurityArchTest {

    @ArchTest
    static final ArchRule domain_must_not_depend_on_jooq_or_jpa =
        noClasses()
            .that().resideInAPackage("..domain..")
            .should().dependOnClassesThat()
            .resideInAnyPackage("org.jooq..", "jakarta.persistence..", "org.hibernate..")
            .because("DDD domain modelleri kalıcılık teknolojisinden tamamen bağımsız olmalıdır.");
}
```

Ayrıca jOOQ'un ürettiği SQL'in geliştirme ortamında şeffafça izlenmesi için `application-local.yml` içinde yalnızca `org.jooq.tools.LoggerListener: DEBUG` seviyesini açarak her iş akışında tam olarak kaç SQL çalıştığını anında gözlemleyebiliriz.

---

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste elde ettiklerimiz:
- JPA/Hibernate'in DDD Aggregate'leri üzerindeki gizli maliyetlerini ve sınır ihlallerini somutlaştırdık.
- jOOQ kod üretimini Flyway + PostgreSQL hattına bağlayarak derleme zamanı tip güvenli SQL altyapısını kurduk.
- `ServiceRequest` Aggregate Root sınıfını saf Java 25 kodu olarak tasarlayıp ArchUnit korkuluğu ile korumaya aldık.

**Sonraki Ders (5.2):** Veritabanı şemasını modül sınırlarına göre nasıl böleceğimizi, Flyway göç dosyalarıyla PostgreSQL şema izolasyonunu ve optimistic locking (`version`) mekanizmasını nasıl kuracağımızı inceleyeceğiz.
