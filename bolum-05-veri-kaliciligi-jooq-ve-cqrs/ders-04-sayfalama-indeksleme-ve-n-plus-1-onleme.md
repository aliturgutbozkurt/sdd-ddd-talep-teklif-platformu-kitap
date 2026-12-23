# Ders 5.4: Sayfalama (Keyset & Offset Pagination), İndeksleme ve N+1 Sorgularının Önlenmesi

> **Hedef:** Yüksek hacimli talep ve teklif listelerinde `OFFSET` performans çöküşünü Keyset (Seek) pagination ile aşmak, PostgreSQL için bileşik ve kısmi (partial) indeksler tasarlamak ve N+1 sorgularını otomatik test korkuluklarıyla engellemek.

---

## 1. Kavramsal Temel ve Mimari Gerekçe

`TeklifAkışı` platformu büyüyüp `requests.service_requests` tablosu yüz binlerce satıra ulaştığında, ilk başta sorunsuz çalışan klasik `LIMIT 20 OFFSET 20000` sorgusu sessiz bir performans felaketine dönüşür. Çünkü PostgreSQL `OFFSET 20000` ifadesini çalıştırabilmek için önce 20.020 satırı sıralayıp taramak, ardından ilk 20.000 satırı çöpe atmak zorundadır. Sayfa numarası büyüdükçe sorgu süresi doğrusal olarak artar ($O(N)$). Üstelik yeni talepler eklendikçe sayfa sınırları kayar ve kullanıcı aynı talebi iki kez görebilir (duplicate drift).

Bu sorunun endüstri standardı çözümü **Keyset Pagination (Seek Method)** yaklaşımıdır. Sıralama anahtarının (örneğin `(created_at DESC, id DESC)`) son görülen değerini bir sonraki sorguya `WHERE (created_at, id) < (?, ?)` koşuluyla ilettiğimizde, PostgreSQL uygun B-Tree indeksi üzerinden doğrudan hedef noktaya atlar ($O(\log N)$).

| Özellik | Offset Pagination (`LIMIT/OFFSET`) | Keyset / Seek Pagination (`jOOQ .seek()`) |
| :--- | :--- | :--- |
| **Derin Sayfa Maliyeti** | $O(N)$ — sayfa arttıkça yavaşlar | $O(\log N)$ — 1. sayfa ile 5000. sayfa aynı hızda |
| **Veri Tutarlılığı** | Yeni kayıt gelince satır kayması olur | Stabil, tekrarlanan/atlanan satır yok |
| **Rastgele Sayfa Atlama** | Doğrudan destekler (ör. "Sayfa 17") | İleri/geri akış (sonsuz kaydırma, "Sonraki") |
| **Toplam Sayı (`COUNT(*)`)** | Genellikle ek maliyetli `COUNT(*)` ister | `limit + 1` tekniğiyle `hasNext` ücretsiz hesaplanır |

Bu nedenle `TeklifAkışı` mimarisinde **hibrit sayfalama politikası** uygularız:
- **Açık Talep Panosu ve Teklif Akışı (Yüksek hacim):** Zorunlu olarak **Keyset (Seek) Pagination**.
- **Admin/Raporlama ekranları (Düşük hacim, sabit sayfa numaraları):** Kontrollü üst limitli Offset Pagination.

---

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Performans ve sorgu disiplini kontratımızı `specs/performance/pagination-and-indexing.md` dosyasında tanımlıyoruz:

```markdown
# Sayfalama, İndeksleme ve Sorgu Bütçesi Kontratı

## Kurallar
1. Liste döndüren hiçbir endpoint sınırsız (`SELECT *`) sonuç dönemez;
   varsayılan sayfa boyutu `20`, maksimum sayfa boyutu `100` olarak kilitlenir.
2. Talep panosu (`GET /api/v1/requests`) Keyset Pagination (`createdAt`, `id` cursor) kullanır.
3. Aktif talepler (`status = 'OPEN'`) için PostgreSQL Partial Index tanımlanır.
4. Bir liste endpoint'i tek HTTP isteğinde en fazla **1 SQL sorgusu** çalıştırabilir (N+1 yasağı).
```

---

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk adım olarak `V003__add_request_board_indexes.sql` Flyway göç dosyasıyla doğru PostgreSQL indekslerini oluşturalım. Açık talep panosunda yalnızca `status = 'OPEN'` kayıtları sorgulandığı için **Kısmi Bileşik İndeks (Partial Composite Index)** kullanmak indeks boyutunu ciddi ölçüde küçültür ve bellek (shared_buffers) isabet oranını artırır:

```sql
-- Yalnızca OPEN talepler için kategori + şehir filtreli Keyset Pagination indeksi
CREATE INDEX idx_requests_open_board_seek
    ON requests.service_requests (category_code, city_code, created_at DESC, id DESC)
    WHERE status = 'OPEN';

-- Müşterinin kendi taleplerini listelemesi için bileşik indeks
CREATE INDEX idx_requests_customer_created
    ON requests.service_requests (customer_id, created_at DESC, id DESC);

-- Tekliflerin talep bazlı listelenmesi için indeks (proposals şeması)
CREATE INDEX idx_proposals_request_submitted
    ON proposals.proposals (request_id, submitted_at DESC, id DESC);
```

Şimdi jOOQ'un yerleşik `.seek(...)` metodunu kullanarak tip güvenli Keyset Pagination sorgusunu yazalım. Burada `limit + 1` hilesi ile ekstra `COUNT(*)` sorgusu çalıştırmadan `hasNext` bilgisini hesaplıyoruz:

```java
package com.teklifakisi.requests.application.query;

import static com.teklifakisi.jooq.requests.Tables.SERVICE_REQUESTS;
import static org.jooq.Records.mapping;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.jooq.Condition;
import org.jooq.DSLContext;
import org.jooq.impl.DSL;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
@Transactional(readOnly = true)
public class OpenRequestFeedQueryService {

    private static final int MAX_PAGE_SIZE = 100;
    private final DSLContext dsl;

    public OpenRequestFeedQueryService(DSLContext dsl) {
        this.dsl = dsl;
    }

    public record RequestCursor(Instant createdAt, UUID id) {}

    public record RequestSummaryView(
        UUID id,
        String categoryCode,
        String cityCode,
        String title,
        BigDecimal budgetAmount,
        String budgetCurrency,
        Instant createdAt
    ) {}

    public record KeysetPage<T>(List<T> items, boolean hasNext, RequestCursor nextCursor) {}

    public KeysetPage<RequestSummaryView> fetchOpenRequests(
            String categoryCode,
            String cityCode,
            RequestCursor cursor,
            int requestedSize) {

        int pageSize = Math.min(Math.max(requestedSize, 1), MAX_PAGE_SIZE);

        Condition filter = SERVICE_REQUESTS.STATUS.eq("OPEN");
        if (categoryCode != null && !categoryCode.isBlank()) {
            filter = filter.and(SERVICE_REQUESTS.CATEGORY_CODE.eq(categoryCode));
        }
        if (cityCode != null && !cityCode.isBlank()) {
            filter = filter.and(SERVICE_REQUESTS.CITY_CODE.eq(cityCode));
        }

        var orderedStep = dsl.select(
                SERVICE_REQUESTS.ID,
                SERVICE_REQUESTS.CATEGORY_CODE,
                SERVICE_REQUESTS.CITY_CODE,
                SERVICE_REQUESTS.TITLE,
                SERVICE_REQUESTS.BUDGET_AMOUNT,
                SERVICE_REQUESTS.BUDGET_CURRENCY,
                SERVICE_REQUESTS.CREATED_AT
            )
            .from(SERVICE_REQUESTS)
            .where(filter)
            .orderBy(SERVICE_REQUESTS.CREATED_AT.desc(), SERVICE_REQUESTS.ID.desc());

        List<RequestSummaryView> rows = (cursor != null)
            ? orderedStep.seek(cursor.createdAt(), cursor.id())
                .limit(pageSize + 1)
                .fetch(mapping(RequestSummaryView::new))
            : orderedStep.limit(pageSize + 1)
                .fetch(mapping(RequestSummaryView::new));

        boolean hasNext = rows.size() > pageSize;
        List<RequestSummaryView> pageItems = hasNext ? rows.subList(0, pageSize) : rows;
        RequestCursor nextCursor = hasNext
            ? new RequestCursor(pageItems.getLast().createdAt(), pageItems.getLast().id())
            : null;

        return new KeysetPage<>(pageItems, hasNext, nextCursor);
    }
}
```

PostgreSQL tarafında bu sorgunun gerçekten indeksimizi kullandığını `EXPLAIN (ANALYZE, BUFFERS)` ile doğruluyoruz:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, category_code, city_code, title, budget_amount, budget_currency, created_at
FROM requests.service_requests
WHERE status = 'OPEN'
  AND category_code = 'WEB_DEV'
  AND city_code = '34'
  AND (created_at, id) < ('2026-05-01T10:15:00Z'::timestamptz, '0196a1b2-...'::uuid)
ORDER BY created_at DESC, id DESC
LIMIT 21;
```

Beklenen yürütme planında `Seq Scan` yerine **`Index Scan using idx_requests_open_board_seek`** ve düşük `Buffers: shared hit=...` değeri görünmelidir.

---

## 4. Doğrulama, Test ve Korkuluklar

N+1 sorgularının kod tabanına sızmasını engellemek için testlerde çalışan hafif bir jOOQ `ExecuteListener` sorgu sayacı oluşturuyoruz:

```java
package com.teklifakisi.testing;

import java.util.concurrent.atomic.AtomicInteger;
import org.jooq.ExecuteContext;
import org.jooq.ExecuteListener;

public final class SqlQueryCounterListener implements ExecuteListener {

    private final AtomicInteger queryCount = new AtomicInteger(0);

    @Override
    public void executeStart(ExecuteContext ctx) {
        queryCount.incrementAndGet();
    }

    public void reset() {
        queryCount.set(0);
    }

    public int count() {
        return queryCount.get();
    }
}
```

Entegrasyon testinde 50 adet talep oluşturup `fetchOpenRequests` çağrısını yaptığımızda `assertThat(sqlCounter.count()).isEqualTo(1)` iddiası çalıştırılır. Eğer bir geliştirici döngü içinde ek sorgu atan bir değişiklik yaparsa test anında başarısız olur ve N+1 regresyonu üretime çıkmadan yakalanır.

---

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste elde ettiklerimiz:
- Yüksek hacimli listelerde `OFFSET` darboğazını jOOQ `.seek()` ve `limit + 1` tekniğiyle Keyset Pagination'a dönüştürdük.
- PostgreSQL kısmi bileşik indeksleriyle (`WHERE status = 'OPEN'`) indeks boyutunu küçültüp `Index Scan` yürütme planını garanti altına aldık.
- `SqlQueryCounterListener` korkuluğu ile N+1 sorgu regresyonlarını test seviyesinde engelledik.

**Sonraki Ders (5.5):** H2 bellek içi veritabanı tuzağından kaçınarak Testcontainers + PostgreSQL ile gerçek şema, Flyway göçleri ve eşzamanlı optimistic locking çakışmalarını nasıl test edeceğimizi uygulayacağız.
