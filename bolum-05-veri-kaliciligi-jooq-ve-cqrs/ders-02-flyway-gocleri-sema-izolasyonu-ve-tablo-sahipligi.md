# Ders 5.2: Flyway Göçleri, Şema İzolasyonu ve Modül Bazlı Tablo Sahipliği

> **Hedef:** Spring Modulith sınırlarını veritabanı katmanına taşıyarak her modülün kendi PostgreSQL şemasına sahip olmasını sağlamak, Flyway göçleriyle evrimleşen şemaları yönetmek ve eşzamanlı güncellemeleri optimistic locking ile güvenceye almak.

---

## 1. Kavramsal Temel ve Mimari Gerekçe

Modüler monolit mimarisinde en sık yapılan hata, Java paketlerini titizlikle ayırırken veritabanında tüm tabloları tek bir `public` şemasına yığmaktır. Java tarafında `proposals` modülünün `requests` modülünün dahili sınıflarına erişmesini Spring Modulith ile engelleseniz bile, bir geliştirici SQL içinde `JOIN requests.service_requests` yazdığı anda modül sınırları arka kapıdan delinmiş olur.

Bu mimari sızıntıyı önlemenin en temiz yolu **Şema İzolasyonu (Schema-per-Module)** ve **Tablo Sahipliği (Table Ownership)** disiplinidir. `TeklifAkışı` platformunda tek bir PostgreSQL veritabanı kümesi içinde her Bounded Context kendi mantıksal şemasına sahiptir:

- `requests` şeması: Talep yaşam döngüsü (`service_requests`, `request_attachments`).
- `proposals` şeması: Uzman teklifleri (`proposals`, `proposal_revisions`).
- `contracts` şeması: Kabul edilen tekliften doğan sözleşmeler (`contracts`, `milestones`).
- `matching` şeması: Talep-uzman eşleştirme indeksleri ve okuma modelleri (`request_matches`).

Bu yapının üç somut mimari kuralı vardır:
1. **Çapraz Şema Foreign Key Yasağı:** `proposals.proposals` tablosundaki `request_id` sütunu bir UUID olarak saklanır ancak `requests.service_requests(id)` sütununa fiziksel `FOREIGN KEY` bağlanmaz. Referans bütünlüğü uygulama olayları ve iş kurallarıyla sağlanır; böylece gelecekte bir modülü bağımsız mikroservise ayırmak gerektiğinde veritabanı düğümü kolayca çözülebilir.
2. **Çapraz Şema JOIN Yasağı (Yazma Tarafı):** Bir modülün repository katmanı yalnızca kendi şemasındaki jOOQ tablolarını import edebilir.
3. **Açık Sürümleme (Optimistic Locking):** İki kullanıcı (örneğin müşteri talebi iptal ederken eşzamanlı olarak yeni durum güncellemesi yapıldığında) aynı satırı sessizce ezmemelidir. Her Aggregate kök tablosunda `version BIGINT NOT NULL DEFAULT 0` sütunu bulunur.

---

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Veritabanı göçleri ve şema sahipliği kurallarını `specs/database/schema-ownership.md` dosyasında açıkça tanımlıyoruz:

```markdown
# Şema Sahipliği ve Flyway Göç Kontratı

## Şema Eşleme Tablosu
| Spring Modulith Modülü | PostgreSQL Şeması | İzin Verilen jOOQ Paketi |
| :--- | :--- | :--- |
| `com.teklifakisi.requests` | `requests` | `com.teklifakisi.jooq.requests..` |
| `com.teklifakisi.proposals` | `proposals` | `com.teklifakisi.jooq.proposals..` |
| `com.teklifakisi.contracts` | `contracts` | `com.teklifakisi.jooq.contracts..` |
| `com.teklifakisi.matching` | `matching` | `com.teklifakisi.jooq.matching..` |

## Kurallar
1. Göç dosyaları yalnızca ileri yönlüdür (`V001__...sql`). Yayınlanmış göç dosyası değiştirilemez.
2. Tüm zaman damgaları `TIMESTAMPTZ` (UTC), parasal tutarlar `NUMERIC(14, 2)` olarak tanımlanır.
3. Her Aggregate tablosu `version BIGINT NOT NULL DEFAULT 0` sütunu taşır.
4. Optimistic locking güncellemesinde etkilenen satır sayısı `0` ise `OptimisticLockingFailureException` fırlatılır.
```

---

## 3. Adım Adım Uygulama (TeklifAkışı)

Flyway yapılandırmasını `src/main/resources/application.yml` içinde tanımlayarak `public` yerine kontrol altında tutulan şemaların yönetimini sağlıyoruz:

```yaml
spring:
  flyway:
    enabled: true
    locations: classpath:db/migration
    default-schema: public
    schemas:
      - public
      - requests
      - proposals
      - contracts
      - matching
    create-schemas: true
    validate-on-migrate: true
```

İlk göç dosyamız `src/main/resources/db/migration/V001__create_requests_schema.sql`:

```sql
CREATE SCHEMA IF NOT EXISTS requests;

CREATE TABLE requests.service_requests (
    id              UUID            PRIMARY KEY,
    customer_id     UUID            NOT NULL,
    category_code   VARCHAR(64)     NOT NULL,
    city_code       VARCHAR(16)     NOT NULL,
    title           VARCHAR(160)    NOT NULL,
    description     TEXT            NOT NULL,
    budget_amount   NUMERIC(14, 2)  NOT NULL CHECK (budget_amount > 0),
    budget_currency CHAR(3)         NOT NULL DEFAULT 'TRY',
    status          VARCHAR(32)     NOT NULL,
    created_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    version         BIGINT          NOT NULL DEFAULT 0,

    CONSTRAINT chk_service_requests_status
        CHECK (status IN ('DRAFT', 'OPEN', 'AWARDED', 'CANCELLED', 'EXPIRED'))
);

CREATE TABLE requests.request_attachments (
    id              UUID            PRIMARY KEY,
    request_id      UUID            NOT NULL
        REFERENCES requests.service_requests (id) ON DELETE CASCADE,
    file_name       VARCHAR(255)    NOT NULL,
    storage_key     VARCHAR(512)    NOT NULL,
    size_bytes      BIGINT          NOT NULL CHECK (size_bytes > 0),
    uploaded_at     TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);
```

İkinci göç dosyamız `src/main/resources/db/migration/V002__create_proposals_schema.sql`. Dikkat edin: `request_id` sütununda `requests.service_requests` tablosuna fiziksel `FOREIGN KEY` yoktur; ancak aynı uzmanın aynı talebe birden fazla aktif teklif vermesini engelleyen `UNIQUE` kısıtı veritabanı seviyesinde güvence altına alınır:

```sql
CREATE SCHEMA IF NOT EXISTS proposals;

CREATE TABLE proposals.proposals (
    id              UUID            PRIMARY KEY,
    request_id      UUID            NOT NULL,
    provider_id     UUID            NOT NULL,
    quoted_amount   NUMERIC(14, 2)  NOT NULL CHECK (quoted_amount > 0),
    quoted_currency CHAR(3)         NOT NULL DEFAULT 'TRY',
    delivery_days   INTEGER         NOT NULL CHECK (delivery_days BETWEEN 1 AND 365),
    cover_letter    TEXT            NOT NULL,
    status          VARCHAR(32)     NOT NULL,
    submitted_at    TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    version         BIGINT          NOT NULL DEFAULT 0,

    CONSTRAINT chk_proposals_status
        CHECK (status IN ('SUBMITTED', 'SHORTLISTED', 'ACCEPTED', 'REJECTED', 'WITHDRAWN')),
    CONSTRAINT uq_proposals_request_provider
        UNIQUE (request_id, provider_id)
);
```

Şimdi `JooqServiceRequestRepository` içinde optimistic locking ile güvenli güncelleme metodunu yazalım. Burada `WHERE id = ? AND version = ?` koşulu kritik önemdedir:

```java
package com.teklifakisi.requests.infrastructure.persistence;

import static com.teklifakisi.jooq.requests.Tables.SERVICE_REQUESTS;

import com.teklifakisi.requests.domain.ServiceRequest;
import java.time.Instant;
import org.jooq.DSLContext;
import org.springframework.dao.OptimisticLockingFailureException;
import org.springframework.stereotype.Repository;

@Repository
public class JooqServiceRequestOptimisticUpdater {

    private final DSLContext dsl;

    public JooqServiceRequestOptimisticUpdater(DSLContext dsl) {
        this.dsl = dsl;
    }

    public long updateWithVersionCheck(ServiceRequest request) {
        long currentVersion = request.version();
        long nextVersion = currentVersion + 1;

        int updatedRows = dsl.update(SERVICE_REQUESTS)
            .set(SERVICE_REQUESTS.TITLE, request.title())
            .set(SERVICE_REQUESTS.BUDGET_AMOUNT, request.budgetCap().amount())
            .set(SERVICE_REQUESTS.STATUS, request.status().name())
            .set(SERVICE_REQUESTS.UPDATED_AT, Instant.now())
            .set(SERVICE_REQUESTS.VERSION, nextVersion)
            .where(SERVICE_REQUESTS.ID.eq(request.id().value()))
            .and(SERVICE_REQUESTS.VERSION.eq(currentVersion))
            .execute();

        if (updatedRows == 0) {
            throw new OptimisticLockingFailureException(
                "ServiceRequest eşzamanlı olarak başka bir işlem tarafından güncellendi: "
                    + request.id().value() + " (beklenen sürüm: " + currentVersion + ")"
            );
        }

        return nextVersion;
    }
}
```

---

## 4. Doğrulama, Test ve Korkuluklar

Şema izolasyonunu yalnızca ekip disiplinine bırakmak yeterli değildir. `proposals` modülünün yanlışlıkla `requests` şemasının jOOQ tablolarını import etmesini ArchUnit testiyle engelliyoruz:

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
class SchemaIsolationArchTest {

    @ArchTest
    static final ArchRule proposals_module_must_not_access_requests_schema =
        noClasses()
            .that().resideInAPackage("com.teklifakisi.proposals..")
            .should().dependOnClassesThat()
            .resideInAPackage("com.teklifakisi.jooq.requests..")
            .because("proposals modülü requests şemasının tablolarına doğrudan SQL erişimi yapamaz.");

    @ArchTest
    static final ArchRule requests_module_must_not_access_proposals_schema =
        noClasses()
            .that().resideInAPackage("com.teklifakisi.requests..")
            .should().dependOnClassesThat()
            .resideInAPackage("com.teklifakisi.jooq.proposals..")
            .because("requests modülü proposals şemasının tablolarına doğrudan SQL erişimi yapamaz.");
}
```

Ek olarak CI hattında Flyway'in `validate` komutu her pull request'te çalıştırılır; böylece daha önce yayınlanmış bir `V001__...sql` dosyasının checksum değeri değiştirilirse derleme otomatik olarak kırmızıya döner.

---

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste elde ettiklerimiz:
- Her Spring Modulith modülüne özel PostgreSQL şeması (`requests`, `proposals`, `contracts`, `matching`) atadık ve çapraz şema `FOREIGN KEY` bağımlılığını kaldırdık.
- Flyway göç dosyalarıyla `CHECK` ve `UNIQUE` kısıtlarını veritabanı seviyesinde sabitledik.
- `version` sütunu üzerinden açık optimistic locking güncellemesini ve ArchUnit şema izolasyonu korkuluğunu devreye aldık.

**Sonraki Ders (5.3):** Yazma tarafındaki Aggregate Repository'lerini okuma tarafındaki CQRS projeksiyonlarından nasıl ayıracağımızı ve jOOQ `MULTISET` operatörüyle tek sorguda zengin, immutable Java `record` DTO'ları nasıl üreteceğimizi öğreneceğiz.
