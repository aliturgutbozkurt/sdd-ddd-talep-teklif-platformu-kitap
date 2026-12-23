# Ders 14.2: Kapsamlı Test Stratejisi: Testcontainers, Mutasyon Testi (PITest) ve Kaos Mühendisliği

> **Hedef:** Satır kapsamı (Line Coverage) yanılgısını aşmak için PITest mutasyon testiyle yapay zekâ veya insan kaynaklı zayıf test iddialarını yakalamak ve Toxiproxy + Testcontainers kullanarak ağ gecikmesi ile veritabanı kesintileri altında TeklifAkışı Outbox mekanizmasının dayanıklılığını doğrulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Yazılım ekiplerinin en sık düştüğü tuzaklardan biri, **%80 satır kapsamı (Line Coverage)** eşiğini kalite kanıtı sanmaktır. Özellikle yapay zekâ destekli geliştirmede bu risk katlanarak büyür: Bir LLM'den "bu servis için %90 kapsamlı birim testi yaz" dediğinizde, tüm metotları çağıran ama yalnızca `assertNotNull(result)` gibi zayıf iddialar (assertion) içeren veya sınır değerleri (`>=` yerine `>`) hiç sınamayan testler üretebilir. Satır kapsamı %95 görünürken, kritik bir komisyon hesaplama veya teklif süre dolumu hatası üretime sessizce sızabilir.

Bu kör noktayı kapatmanın en etkili deterministik yolu **Mutasyon Testi (Mutation Testing)** yaklaşımıdır. Java ekosisteminin standardı olan **PITest (PIT)**, derlenmiş bytecode üzerinde küçük ve kasıtlı hatalar — yani **mutantlar** — üretir:
- Koşul sınırını değiştirir (`amount.compareTo(MIN) >= 0` ifadesini `> 0` yapar).
- Matematiksel operatörü tersine çevirir (`+` yerine `-`).
- `void` metot çağrısını (örneğin `eventPublisher.publishEvent(...)`) siler.

Ardından test paketinizi bu mutant üzerinde çalıştırır. Eğer testlerinizden en az biri başarısız olursa mutant **öldürülmüş (KILLED)** sayılır. Tüm testler hâlâ yeşil yanıyorsa mutant **hayatta kalmıştır (SURVIVED)** — bu da testlerinizin o iş kuralını gerçekte doğrulamadığını kanıtlar.

İkinci kritik eksen ise **Dağıtık Dayanıklılık ve Kaos Mühendisliği (Chaos Engineering)** boyutudur. Yerel PostgreSQL konteynerinde her sorgu 1 milisaniyede döner; ancak üretimde veritabanı bağlantısı anlık kopabilir, ağ paketleri 3 saniye gecikebilir veya bağlantı havuzu (HikariCP) tükenebilir. **Toxiproxy** aracını Testcontainers ile birleştirerek PostgreSQL ile uygulamamız arasına programlanabilir bir ağ vekili (proxy) koyar, işlem ortasında bağlantıyı kesip Outbox deseninin tek bir olayı bile kaybetmediğini kanıtlarız.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı kalite sözleşmesi (`specs/ops/testing-and-resilience.md`), test piramidinin her katmanı için ölçülebilir eşikler koyar:

```markdown
---
spec_id: OPS-TEST-002
owner: quality-engineering
status: enforced
---
# Spesifikasyon: Mutasyon Kapsamı ve Kaos Dayanıklılığı

## Değişmezler (Invariants)
- **INV-TEST-01 (Mutasyon Eşiği):** Çekirdek alan (Domain) paketlerinde (`com.teklifakisi.*.domain.*`) PITest mutasyon öldürme oranı (Mutation Score) en az %80 olmalıdır.
- **INV-TEST-02 (Zayıf Assertion Yasağı):** Bir alan olayı (Domain Event) yayınlanmadığında veya sınır değer değiştiğinde en az bir birim testi kırılmalıdır.
- **INV-TEST-03 (Kaos Altında Sıfır Kayıp):** Veritabanı bağlantısı 2000ms gecikme veya anlık TCP kesintisi (timeout) yaşadığında; tamamlanan işlemlerin Outbox kayıtları kaybolmamalı, tamamlanamayan işlemler ise atomik olarak geri alınmalıdır (Rollback).
```

Tasarım kararı olarak, PITest'i tüm kod tabanı (DTO'lar, konfigürasyon sınıfları) üzerinde değil, yalnızca iş kurallarının ve değişmezlerin yaşadığı `*.domain.*` ve `*.application.*` paketlerinde çalıştırıyoruz. Böylece hem derleme süresi makul kalır (~45 sn) hem de gürültülü eşdeğer mutantlardan (equivalent mutants) kaçınılır.

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk olarak `pom.xml` içine PITest eklentisini (JUnit 5 desteği ve katı mutasyon eşiği ile) ekliyoruz:

```xml
<plugin>
    <groupId>org.pitest</groupId>
    <artifactId>pitest-maven</artifactId>
    <version>1.17.4</version>
    <dependencies>
        <dependency>
            <groupId>org.pitest</groupId>
            <artifactId>pitest-junit5-plugin</artifactId>
            <version>1.2.1</version>
        </dependency>
    </dependencies>
    <configuration>
        <targetClasses>
            <param>com.teklifakisi.*.domain.*</param>
            <param>com.teklifakisi.*.application.*</param>
        </targetClasses>
        <targetTests>
            <param>com.teklifakisi.*Test</param>
        </targetTests>
        <mutators>
            <mutator>STRONGER</mutator>
        </mutators>
        <mutationThreshold>80</mutationThreshold>
        <timestampedReports>false</timestampedReports>
        <threads>4</threads>
    </configuration>
</plugin>
```

Mutasyon testinin gerçek bir hatayı nasıl yakaladığını görmek için `BidAmount` değer nesnesine bakalım. Eğer `MIN_BID_AMOUNT` sınırı `100.00 TRY` ise ve test yalnızca `500.00 TRY` (geçerli) ile `50.00 TRY` (geçersiz) değerlerini sınarsa, PITest `>= 100` koşulunu `> 100` olarak değiştirdiğinde mutant **hayatta kalır**. Mutantı öldürmek için sınır değerin tam kendisi (`100.00 TRY`) açıkça test edilmelidir:

```java
package com.teklifakisi.bidding.domain;

import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import java.math.BigDecimal;
import static org.assertj.core.api.Assertions.*;

@Tag("unit")
class BidAmountMutationKillerTest {

    @Test
    void shouldAcceptExactMinimumBoundaryAmount() {
        // PITest'in >= -> > mutasyonunu öldüren kritik sınır testi
        BidAmount exactMin = BidAmount.of(new BigDecimal("100.00"), "TRY");
        assertThat(exactMin.value()).isEqualByComparingTo("100.00");
    }

    @Test
    void shouldRejectAmountOneKurusBelowMinimum() {
        assertThatThrownBy(() -> BidAmount.of(new BigDecimal("99.99"), "TRY"))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("100.00");
    }
}
```

Şimdi ikinci eksene geçelim: **Toxiproxy + Testcontainers ile Kaos Testi**. Bu testte PostgreSQL konteynerini paylaşılan bir Docker ağına yerleştiriyor, önüne `ToxiproxyContainer` koyuyor ve Spring DataSource'u doğrudan PostgreSQL yerine Toxiproxy portuna bağlıyoruz:

```java
package com.teklifakisi.bidding.chaos;

import com.teklifakisi.bidding.application.AcceptBidUseCase;
import com.teklifakisi.bidding.application.AcceptBidCommand;
import eu.rekawek.toxiproxy.Proxy;
import eu.rekawek.toxiproxy.ToxiproxyClient;
import eu.rekawek.toxiproxy.model.ToxicDirection;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.dao.DataAccessException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.testcontainers.containers.Network;
import org.testcontainers.containers.PostgreSQLContainer;
import org.testcontainers.containers.ToxiproxyContainer;
import org.testcontainers.junit.jupiter.Container;
import org.testcontainers.junit.jupiter.Testcontainers;

import java.util.UUID;

import static org.assertj.core.api.Assertions.*;

@Tag("integration")
@SpringBootTest
@Testcontainers
class OutboxDatabaseChaosIT {

    static final Network NETWORK = Network.newNetwork();

    @Container
    static final PostgreSQLContainer<?> POSTGRES = new PostgreSQLContainer<>("postgres:17-alpine")
            .withNetwork(NETWORK)
            .withNetworkAliases("postgres");

    @Container
    static final ToxiproxyContainer TOXIPROXY = new ToxiproxyContainer("ghcr.io/shopify/toxiproxy:2.9.0")
            .withNetwork(NETWORK);

    static Proxy postgresProxy;

    @DynamicPropertySource
    static void registerProps(DynamicPropertyRegistry registry) throws Exception {
        var client = new ToxiproxyClient(TOXIPROXY.getHost(), TOXIPROXY.getControlPort());
        postgresProxy = client.createProxy("pg-proxy", "0.0.0.0:8666", "postgres:5432");

        String jdbcUrl = String.format("jdbc:postgresql://%s:%d/%s",
                TOXIPROXY.getHost(), TOXIPROXY.getMappedPort(8666), POSTGRES.getDatabaseName());

        registry.add("spring.datasource.url", () -> jdbcUrl);
        registry.add("spring.datasource.username", POSTGRES::getUsername);
        registry.add("spring.datasource.password", POSTGRES::getPassword);
        registry.add("spring.datasource.hikari.connection-timeout", () -> "1500");
        registry.add("spring.datasource.hikari.socket-timeout", () -> "2");
    }

    @Autowired AcceptBidUseCase acceptBidUseCase;
    @Autowired JdbcTemplate jdbcTemplate;

    @AfterEach
    void healNetwork() throws Exception {
        for (var toxic : postgresProxy.toxics().getAll()) {
            toxic.remove();
        }
    }

    @Test
    void shouldRollbackAtomicallyAndLeaveNoOrphanOutboxOnDbTimeout() throws Exception {
        UUID bidId = seedOpenBid();

        // Veritabanı yanıtını 4 saniye geciktirerek socket/connection timeout tetikle
        postgresProxy.toxics().latency("pg-latency", ToxicDirection.DOWNSTREAM, 4_000);

        assertThatThrownBy(() -> acceptBidUseCase.execute(new AcceptBidCommand(bidId, "tenant-a")))
                .isInstanceOf(DataAccessException.class);

        // Ağı iyileştir ve atomiklik kontrolü yap
        postgresProxy.toxics().get("pg-latency").remove();

        String status = jdbcTemplate.queryForObject(
                "SELECT status FROM bids WHERE id = ?", String.class, bidId);
        Integer outboxCount = jdbcTemplate.queryForObject(
                "SELECT count(*) FROM event_publication WHERE serialized_event LIKE ?",
                Integer.class, "%" + bidId + "%");

        // Ne teklif kabul edilmiş olmalı ne de yetim bir Outbox kaydı kalmalı
        assertThat(status).isEqualTo("OPEN");
        assertThat(outboxCount).isZero();
    }

    private UUID seedOpenBid() {
        UUID id = UUID.randomUUID();
        jdbcTemplate.update(
                "INSERT INTO bids (id, tenant_id, amount, currency, status) VALUES (?, 'tenant-a', 1500.00, 'TRY', 'OPEN')",
                id);
        return id;
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Mutasyon testlerini ve kaos senaryolarını düzenli olarak doğrulamak için iki katmanlı bir çalışma ritmi belirleriz:

```bash
# 1. Çekirdek domain paketlerinde PITest mutasyon analizini çalıştır
./mvnw -B test-compile org.pitest:pitest-maven:mutationCoverage

# 2. Kaos entegrasyon testlerini çalıştır (Docker gerektirir)
./mvnw -B verify -Dit.test=OutboxDatabaseChaosIT
```

Korkuluk ilkeleri:
- **Gecelik (Nightly) ve Release Kapısı:** PITest her commit'te çalıştırılmak yerine `STRONGER` mutatör setiyle PR'larda yalnızca değişen modülde (`-DtargetClasses=...`), gecelik boru hattında ise tüm domain paketlerinde koşar.
- **Hayatta Kalan Mutant İncelemesi:** `target/pit-reports/index.html` raporu her zaman CI artifact olarak yüklenir. Yapay zekâ ajanına "Hayatta kalan şu 3 mutantı incele ve eksik sınır testlerini yaz" şeklinde doğrudan PITest çıktısı verilerek **otomatik test güçlendirme döngüsü** kurulur.
- **Temiz İyileştirme (`@AfterEach`):** Kaos testlerinde enjekte edilen tüm `toxic` kuralları `@AfterEach` içinde temizlenir; aksi takdirde takip eden testler sahte ağ arızaları nedeniyle kırılır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste, geleneksel test piramidinin ötesine geçerek testlerimizin gerçekten hata yakalama gücünü ölçen **PITest mutasyon testini** ve ağ/veritabanı kesintileri altında işlem atomikliğini kanıtlayan **Toxiproxy kaos testlerini** TeklifAkışı'na entegre ettik.

Kontrol listesi:
- [x] `pitest-maven` eklentisi `STRONGER` mutatörleri ve `%80` eşik değeriyle yapılandırıldı.
- [x] Sınır değer testleriyle AI'ın gözden kaçırabileceği `>=` -> `>` mutantları öldürüldü.
- [x] Toxiproxy ile veritabanı gecikmesi altında yetim Outbox kaydı oluşmadığı kanıtlandı.

Güvenilir ve dayanıklı bir sistem yalnızca çökmemekle yetinmez; aynı zamanda kiracı verilerini yalıtmalı, hassas verileri şifrelemeli ve yasal denetim izi bırakmalıdır. Bir sonraki ders olan **Ders 14.3**'te, **Spring Security + Java 25 `ScopedValue` ile çok kiracılık, AES-256-GCM şifreleme, değiştirilemez AuditLog ve KVKK veri yaşam döngüsü** mimarisini kuracağız.
