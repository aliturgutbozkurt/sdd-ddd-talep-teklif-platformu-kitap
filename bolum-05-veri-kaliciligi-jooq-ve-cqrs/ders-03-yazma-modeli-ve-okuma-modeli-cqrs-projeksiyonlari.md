# Ders 5.3: Yazma Modeli (Aggregate Repository) ve Okuma Modeli (CQRS Projeksiyonları)

> **Hedef:** Komut (yazma) ve sorgu (okuma) sorumluluklarını CQRS prensibiyle ayırarak Aggregate'leri okuma gereksinimlerinden arındırmak, jOOQ'un `MULTISET` operatörüyle tek SQL sorgusunda iç içe zengin Java `record` projeksiyonları üretmek.

---

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir talep-teklif platformunda yazma ve okuma örüntüleri birbirinden kökten farklıdır. Bir müşteri yeni talep oluşturduğunda veya bir teklifi kabul ettiğinde (yazma tarafı), tek bir Aggregate Root yüklenir, iş kuralları (invariant) doğrulanır ve atomik bir transaction ile veritabanına yazılır.

Buna karşılık bir uzmanın "Açık Talepler Panosu"nu (Request Board) görüntülemesi veya bir müşterinin "Taleplerim ve Gelen Teklif Özeti" ekranını açması (okuma tarafı) tamamen farklı bir ihtiyaçtır:
- Sayfada onlarca talep, her talebin ekli dosyaları, gelen teklif sayısı, en düşük teklif tutarı ve kategori bilgisi tek seferde gösterilmelidir.
- Bu ekranlarda hiçbir iş kuralı değiştirilmez; dolayısıyla tüm Aggregate nesnelerini belleğe yüklemek hem gereksiz CPU/RAM maliyetidir hem de domain modelini UI gereksinimleriyle şişirir.

**CQRS (Command Query Responsibility Segregation)** bu ayrımı netleştirir. Üstelik Simon Martinelli'nin pragmatik yaklaşımında CQRS demek hemen iki ayrı veritabanı veya Kafka kümesi kurmak zorunda olmak demek değildir. Aynı PostgreSQL veritabanı üzerinde, **kod ve model seviyesinde** ayrım yapmak bile dramatik bir sadeleşme sağlar:

- **Command Side (Yazma Modeli):** `ServiceRequestRepository` üzerinden saf `ServiceRequest` Aggregate'ini yükler, invariant kontrolü yapar ve kaydeder.
- **Query Side (Okuma Modeli):** `RequestBoardQueryService` doğrudan jOOQ `DSLContext` kullanarak ekranın tam olarak ihtiyaç duyduğu immutable Java `record` DTO'larını okur. Domain Aggregate'ine hiç dokunmaz.

Bu noktada jOOQ'un **SQL/JSON tabanlı `MULTISET` operatörü** oyunun kurallarını değiştirir. Geleneksel SQL'de bir talep ve ona bağlı ek dosyaları (1:N) tek sorguda `LEFT JOIN` ile çektiğinizde satırlar çarpılır (Cartesian explosion) ve Java tarafında `Map<UUID, List<...>>` ile manuel gruplama yapmanız gerekir. jOOQ `MULTISET` ise alt sorguyu PostgreSQL içinde JSON dizisi olarak paketler ve doğrudan tip güvenli `List<AttachmentView>` olarak Java `record` yapıcısına aktarır.

---

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`TeklifAkışı` okuma ve yazma ayrımının kontratını `specs/use-cases/UC-012-request-detail-projection.md` dosyasında tanımlıyoruz:

```markdown
# UC-012: Talep Detay ve Pano Projeksiyonu (CQRS Query Side)

## Amaç
Müşteri veya uzman bir talebin detay ekranını açtığında, talep bilgileri ve
ekli dosyalar (attachments) tek bir veritabanı gidiş-dönüşünde (1 SQL round-trip)
immutable DTO olarak döndürülür.

## Tasarım Kısıtları
1. Sorgu servisi (`*QueryService`) `@Transactional(readOnly = true)` ile çalışır.
2. Sorgu servisi hiçbir zaman Domain Aggregate (`ServiceRequest`) döndürmez;
   yalnızca `record` tabanlı okuma modelleri (`*View`, `*Summary`) döndürür.
3. 1:N alt koleksiyonlar için N+1 döngüsü yasaktır; jOOQ `multiset(...)` kullanılır.
4. Yazma tarafı (`*Repository`) hiçbir zaman UI projeksiyonu veya arama filtresi içermez.
```

---

## 3. Adım Adım Uygulama (TeklifAkışı)

Önce okuma tarafının immutable Java 25 `record` modellerini tanımlayalım. Bu sınıflar saf veri taşıyıcılarıdır, iş kuralı barındırmazlar:

```java
package com.teklifakisi.requests.application.query;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

public record RequestAttachmentView(
    UUID id,
    String fileName,
    long sizeBytes,
    Instant uploadedAt
) {}

public record RequestDetailView(
    UUID id,
    UUID customerId,
    String categoryCode,
    String cityCode,
    String title,
    String description,
    BigDecimal budgetAmount,
    String budgetCurrency,
    String status,
    Instant createdAt,
    List<RequestAttachmentView> attachments
) {}
```

Şimdi bu projeksiyonu tek bir PostgreSQL sorgusunda üreten `RequestBoardQueryService` sınıfını jOOQ `multiset` ve `Records.mapping` ile yazalım:

```java
package com.teklifakisi.requests.application.query;

import static com.teklifakisi.jooq.requests.Tables.REQUEST_ATTACHMENTS;
import static com.teklifakisi.jooq.requests.Tables.SERVICE_REQUESTS;
import static org.jooq.Records.mapping;
import static org.jooq.impl.DSL.multiset;
import static org.jooq.impl.DSL.select;

import java.util.Optional;
import java.util.UUID;
import org.jooq.DSLContext;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
@Transactional(readOnly = true)
public class RequestBoardQueryService {

    private final DSLContext dsl;

    public RequestBoardQueryService(DSLContext dsl) {
        this.dsl = dsl;
    }

    public Optional<RequestDetailView> findDetailById(UUID requestId) {
        return dsl.select(
                SERVICE_REQUESTS.ID,
                SERVICE_REQUESTS.CUSTOMER_ID,
                SERVICE_REQUESTS.CATEGORY_CODE,
                SERVICE_REQUESTS.CITY_CODE,
                SERVICE_REQUESTS.TITLE,
                SERVICE_REQUESTS.DESCRIPTION,
                SERVICE_REQUESTS.BUDGET_AMOUNT,
                SERVICE_REQUESTS.BUDGET_CURRENCY,
                SERVICE_REQUESTS.STATUS,
                SERVICE_REQUESTS.CREATED_AT,
                multiset(
                    select(
                        REQUEST_ATTACHMENTS.ID,
                        REQUEST_ATTACHMENTS.FILE_NAME,
                        REQUEST_ATTACHMENTS.SIZE_BYTES,
                        REQUEST_ATTACHMENTS.UPLOADED_AT
                    )
                    .from(REQUEST_ATTACHMENTS)
                    .where(REQUEST_ATTACHMENTS.REQUEST_ID.eq(SERVICE_REQUESTS.ID))
                    .orderBy(REQUEST_ATTACHMENTS.UPLOADED_AT.asc())
                ).convertFrom(r -> r.map(mapping(RequestAttachmentView::new)))
            )
            .from(SERVICE_REQUESTS)
            .where(SERVICE_REQUESTS.ID.eq(requestId))
            .fetchOptional(mapping(RequestDetailView::new));
    }
}
```

Buradaki derleme zamanı güvenliğine dikkat edin:
- `RequestDetailView` yapıcısındaki parametre sayısı, sırası veya herhangi bir alanın tipi değiştiğinde `mapping(RequestDetailView::new)` satırı **anında derleme hatası** verir.
- PostgreSQL tarafında `jsonb_agg` / `coalesce` üretimi jOOQ tarafından otomatik yapılır; ek dosyası olmayan taleplerde `attachments` alanı `null` değil, boş liste (`List.of()`) olarak döner.

Peki modüller arası veri gösteren okuma ekranları (örneğin bir talebin hem kendi detayını hem de kaç teklif aldığını gösteren pano) nasıl beslenir? Ders 5.2'deki şema izolasyonu kuralını bozmamak için `requests` modülü `proposals` şemasına doğrudan `JOIN` atmaz. Bunun yerine `proposals` modülü `ProposalSubmittedEvent` yayınladığında, `requests` veya `matching` modülünün kendi okuma projeksiyon tablosundaki `proposal_count` sayacını asenkron (veya Spring Modulith `@ApplicationModuleListener` ile) günceller. Böylece hem şema izolasyonu korunur hem de okuma sorgusu tek şemada milisaniyeler içinde tamamlanır.

---

## 4. Doğrulama, Test ve Korkuluklar

CQRS ayrımının zamanla bozulmaması için iki temel doğrulama mekanizması kuruyoruz:

1. **ArchUnit CQRS Sınır Kontrolü:** `*QueryService` sınıflarının domain repository'lerine veya Aggregate sınıflarına bağımlı olmasını engelleriz.

```java
package com.teklifakisi.architecture;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchRule;

@AnalyzeClasses(packages = "com.teklifakisi")
class CqrsBoundaryArchTest {

    @ArchTest
    static final ArchRule query_services_must_not_depend_on_domain_aggregates =
        noClasses()
            .that().resideInAPackage("..application.query..")
            .should().dependOnClassesThat()
            .resideInAPackage("..domain..")
            .because("CQRS okuma servisleri doğrudan jOOQ projeksiyonu kullanmalı, Aggregate yüklememelidir.");
}
```

2. **Tek Sorgu (1-Round-Trip) Doğrulaması:** `RequestBoardQueryService.findDetailById` metodunun 5 ekli dosyası olan bir talep için bile tam olarak **1 SQL sorgusu** çalıştırdığını jOOQ `ExecuteListener` tabanlı bir sayaçla entegrasyon testinde assert ederiz (detaylı sorgu sayacı implementasyonu Ders 5.4'te yer alacaktır).

---

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste elde ettiklerimiz:
- Yazma tarafı (`ServiceRequestRepository` + saf Aggregate) ile okuma tarafını (`RequestBoardQueryService` + immutable Java `record`) CQRS prensibiyle ayırdık.
- jOOQ `MULTISET` ve `Records.mapping` kullanarak 1:N ilişkileri tek SQL sorgusunda, tip güvenli ve `null` riskinden arınmış şekilde projekte ettik.
- ArchUnit ile okuma servislerinin domain katmanına sızmasını kalıcı olarak yasakladık.

**Sonraki Ders (5.4):** Binlerce talep ve teklif arasında hızlı gezinmek için Offset vs. Keyset (Seek) sayfalamasını, PostgreSQL bileşik ve kısmi (partial) indekslerini, `EXPLAIN (ANALYZE, BUFFERS)` analizini ve N+1 sorgu önleme korkuluklarını inceleyeceğiz.
