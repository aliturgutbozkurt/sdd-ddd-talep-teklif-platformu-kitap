# Ders 5.5: Testcontainers + PostgreSQL ile Gerçek Veritabanı Entegrasyon Testleri

> **Hedef:** H2 bellek içi veritabanı yanılgısını terk ederek Spring Boot `@ServiceConnection` ve Testcontainers ile gerçek PostgreSQL üzerinde Flyway, jOOQ ve eşzamanlı optimistic locking entegrasyon testlerini kurmak.

---

## 1. Kavramsal Temel ve Mimari Gerekçe

Java ekosisteminde yıllarca entegrasyon testlerini hızlandırmak adına bellek içi **H2** veritabanı kullanıldı. Ancak üretimde PostgreSQL çalıştırıp testlerde H2 kullanmak, **yanlış güven hissi (false confidence)** yaratan en tehlikeli anti-pattern'lerden biridir.

`TeklifAkışı` platformunda kullandığımız kritik özelliklerin çoğu H2'de ya hiç çalışmaz ya da PostgreSQL'den farklı davranır:
- PostgreSQL'e özgü kısmi indeksler (`CREATE INDEX ... WHERE status = 'OPEN'`).
- jOOQ `MULTISET` operatörünün PostgreSQL `jsonb_agg` ve satır tip dönüşümleri.
- `TIMESTAMPTZ` saat dilimi hassasiyeti ve `NUMERIC(14, 2)` yuvarlama davranışı.
- PostgreSQL MVCC (Multi-Version Concurrency Control) kilitlenme ve eşzamanlı güncelleme semantiği.

Spring Boot 3.1+ ile gelen **`@ServiceConnection`** ve **Testcontainers** entegrasyonu, bu problemi kökten çözer. Testlerimiz üretimde kullandığımız PostgreSQL sürümünün (örneğin `postgres:17-alpine`) birebir aynısını Docker üzerinde saniyeler içinde başlatır, Flyway göçlerini uygular, jOOQ sorgularını gerçek motor üzerinde doğrular ve test bitiminde temizler.

Üstelik Testcontainers'ın **tek paylaşımlı konteyner (Singleton Container)** yaklaşımıyla tüm entegrasyon test sınıfı grubu aynı PostgreSQL konteynerini paylaşır; böylece test paketi hem gerçekçi hem de hızlı kalır.

---

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Entegrasyon testi altyapısı için kontratımızı `specs/testing/database-integration-testing.md` dosyasında sabitliyoruz:

```markdown
# Veritabanı Entegrasyon Testi Standardı

## Kurallar
1. Projede `com.h2database:h2` bağımlılığı kesinlikle bulunamaz.
2. Tüm kalıcılık testleri `postgres:17-alpine` Testcontainer üzerinde koşar.
3. Her test çalıştırmasında gerçek Flyway göçleri (`db/migration`) uygulanır.
4. Test izolasyonu için her test öncesi ilgili şema tabloları `TRUNCATE ... CASCADE`
   ile temizlenir; `@Transactional` rollback hilesi eşzamanlılık testlerinde kullanılmaz.
5. Optimistic locking (`version` çakışması) en az iki gerçek eşzamanlı işlemle test edilir.
```

> **Not:** Eşzamanlılık (concurrency) ve transaction sınırlarını test ederken test metoduna `@Transactional` koymak tehlikelidir; çünkü Spring testi tek bir transaction içine alır ve ikinci thread'in veritabanındaki veriyi görmesini veya commit çakışmasını maskeler. Bu yüzden kalıcılık testlerinde gerçek commit yapıp `@BeforeEach` içinde temizlik uygulamak çok daha güvenilirdir.

---

## 3. Adım Adım Uygulama (TeklifAkışı)

Önce `pom.xml` içine Spring Boot Testcontainers desteğini ekliyoruz:

```xml
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-testcontainers</artifactId>
    <scope>test</scope>
</dependency>
<dependency>
    <groupId>org.testcontainers</groupId>
    <artifactId>junit-jupiter</artifactId>
    <scope>test</scope>
</dependency>
<dependency>
    <groupId>org.testcontainers</groupId>
    <artifactId>postgresql</artifactId>
    <scope>test</scope>
</dependency>
```

Tüm kalıcılık entegrasyon testlerinin paylaşacağı `TestcontainersConfiguration` sınıfını `@ServiceConnection` ile tanımlıyoruz. Bu anotasyon `spring.datasource.url`, `username` ve `password` değerlerini otomatik olarak konteynerden enjekte eder; manuel `@DynamicPropertySource` kodu yazmaya gerek kalmaz:

```java
package com.teklifakisi.testing;

import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.testcontainers.service.connection.ServiceConnection;
import org.springframework.context.annotation.Bean;
import org.testcontainers.containers.PostgreSQLContainer;

@TestConfiguration(proxyBeanMethods = false)
public class TestcontainersConfiguration {

    @Bean
    @ServiceConnection
    PostgreSQLContainer<?> postgresContainer() {
        return new PostgreSQLContainer<>("postgres:17-alpine")
            .withDatabaseName("teklifakisi_test")
            .withUsername("test")
            .withPassword("test")
            .withReuse(true);
    }
}
```

Şimdi hem Flyway + jOOQ gerçek şema akışını hem de eşzamanlı optimistic locking çakışmasını (`OptimisticLockingFailureException`) doğrulayan entegrasyon testimizi yazalım:

```java
package com.teklifakisi.requests.infrastructure.persistence;

import static com.teklifakisi.jooq.requests.Tables.SERVICE_REQUESTS;
import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.teklifakisi.requests.domain.CustomerId;
import com.teklifakisi.requests.domain.Money;
import com.teklifakisi.requests.domain.RequestId;
import com.teklifakisi.requests.domain.RequestStatus;
import com.teklifakisi.requests.domain.ServiceRequest;
import com.teklifakisi.testing.TestcontainersConfiguration;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;
import org.jooq.DSLContext;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.context.annotation.Import;
import org.springframework.dao.OptimisticLockingFailureException;

@SpringBootTest
@Import(TestcontainersConfiguration.class)
class ServiceRequestPersistenceIntegrationTest {

    @Autowired
    private JooqServiceRequestRepository repository;

    @Autowired
    private JooqServiceRequestOptimisticUpdater updater;

    @Autowired
    private DSLContext dsl;

    @BeforeEach
    void cleanDatabase() {
        dsl.truncate(SERVICE_REQUESTS).cascade().execute();
    }

    @Test
    void shouldPersistAndReloadServiceRequestWithExactValues() {
        RequestId requestId = new RequestId(UUID.randomUUID());
        ServiceRequest draft = new ServiceRequest(
            requestId,
            new CustomerId(UUID.randomUUID()),
            "Kurumsal E-Ticaret Web Sitesi Yenileme",
            new Money(new BigDecimal("85000.00"), "TRY"),
            RequestStatus.DRAFT,
            Instant.parse("2026-05-01T09:00:00Z"),
            0L
        );

        repository.insert(draft);

        ServiceRequest loaded = repository.findById(requestId).orElseThrow();
        assertThat(loaded.title()).isEqualTo("Kurumsal E-Ticaret Web Sitesi Yenileme");
        assertThat(loaded.budgetCap().amount()).isEqualByComparingTo("85000.00");
        assertThat(loaded.status()).isEqualTo(RequestStatus.DRAFT);
        assertThat(loaded.version()).isEqualTo(0L);
    }

    @Test
    void shouldFailWithOptimisticLockingWhenConcurrentUpdateOccurs() {
        RequestId requestId = new RequestId(UUID.randomUUID());
        ServiceRequest initial = new ServiceRequest(
            requestId,
            new CustomerId(UUID.randomUUID()),
            "Mobil Uygulama UX Tasarım Talebi",
            new Money(new BigDecimal("45000.00"), "TRY"),
            RequestStatus.DRAFT,
            Instant.now(),
            0L
        );
        repository.insert(initial);

        // İki ayrı kullanıcı aynı sürümü (version = 0) okuyor
        ServiceRequest copyA = repository.findById(requestId).orElseThrow();
        ServiceRequest copyB = repository.findById(requestId).orElseThrow();

        // Kullanıcı A talebi yayınlıyor ve sürümü 1'e yükseltiyor
        copyA.publish();
        long newVersion = updater.updateWithVersionCheck(copyA);
        assertThat(newVersion).isEqualTo(1L);

        // Kullanıcı B eski sürümle (version = 0) güncelleme denediğinde reddedilmeli
        copyB.publish();
        assertThatThrownBy(() -> updater.updateWithVersionCheck(copyB))
            .isInstanceOf(OptimisticLockingFailureException.class)
            .hasMessageContaining("beklenen sürüm: 0");
    }
}
```

---

## 4. Doğrulama, Test ve Korkuluklar

Entegrasyon testlerinin yerel geliştirme ortamında ve CI/CD (GitHub Actions) hattında güvenilir çalışması için şu komutla doğrulama yaparız:

```bash
./mvnw verify -Dtest="*IntegrationTest"
```

Ek olarak iki kritik korkuluk devreye alınır:
1. **Maven Enforcer Kuralı:** `pom.xml` içine `com.h2database:h2` bağımlılığının eklenmesini `bannedDependencies` kuralıyla yasaklarız.
2. **PostgreSQL Kısıt Doğrulaması:** Negatif bütçe (`-100.00`) veya geçersiz `status` değeri göndermeye çalışan testler yazarak `V001__create_requests_schema.sql` içindeki `CHECK` kısıtlarının gerçekten PostgreSQL tarafından uygulandığını doğrularız.

---

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste ve **Bölüm 5** boyunca `TeklifAkışı` platformunun veri kalıcılığı mimarisini uçtan uca kurduk:
- **Ders 5.1:** jOOQ ile saf DDD domain modellerini ve derleme zamanı tip güvenli SQL katmanını oluşturduk.
- **Ders 5.2:** Flyway göçleriyle modül bazlı PostgreSQL şema izolasyonunu ve `version` tabanlı optimistic locking mekanizmasını kurduk.
- **Ders 5.3:** Yazma (Aggregate Repository) ve Okuma (CQRS + jOOQ `MULTISET` projeksiyonları) modellerini ayırdık.
- **Ders 5.4:** Keyset Pagination (`.seek()`), kısmi bileşik indeksler ve N+1 sorgu sayacı korkuluklarıyla performansı güvenceye aldık.
- **Ders 5.5:** Testcontainers + PostgreSQL (`@ServiceConnection`) ile H2 yanılgısından kurtulup gerçek veritabanı ve eşzamanlılık testlerini tamamladık.

**Sonraki Bölüm (Bölüm 6):** Modüller arası olay odaklı iletişimi, Spring Modulith Application Events ve Transactional Outbox desenini `TeklifAkışı` üzerinde nasıl uygulayacağımızı ele alacağız.
