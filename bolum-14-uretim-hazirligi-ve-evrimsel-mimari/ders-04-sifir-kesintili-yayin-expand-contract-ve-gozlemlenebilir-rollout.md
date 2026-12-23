# Ders 14.4: Sıfır Kesintili Yayın: Expand-Contract Şema Göçleri ve Gözlemlenebilir Canary Rollout

> **Hedef:** TeklifAkışı canlı ortamda trafik alırken Flyway ile yıkıcı olmayan Expand-Contract veritabanı göçlerini uygulamak, Java 25 Virtual Threads ile uyumlu Graceful Shutdown ve Kubernetes yaşam döngüsü problarını yapılandırmak ve OpenTelemetry metrikleriyle otomatik Canary geri alma (rollback) akışını kurmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Üretim ortamındaki kesintilerin (downtime) en yaygın sebebi uygulama çökmeleri değil, **uyumsuz veritabanı şema değişiklikleri** ve **ani konteyner sonlandırmalarıdır**. Örneğin `bids` tablosundaki `price` kolonunu doğrudan `ALTER TABLE bids RENAME COLUMN price TO net_amount` komutuyla yeniden adlandırırsanız, Kubernetes'te yeni pod ayağa kalkarken hâlâ trafik alan eski sürüm pod'lar anında `PSQLException: column "price" does not exist` hatası vermeye başlar.

Sıfır kesintili yayının (Zero-Downtime Deployment) altın kuralı şudur: **Veritabanı şeması her zaman hem bir önceki uygulama sürümüyle (`N-1`) hem de yeni sürümle (`N`) aynı anda uyumlu olmalıdır.** Bunu sağlayan kanıtlanmış desen **Expand-Contract (Genişlet-Daralt)** göç desenidir:

1. **Expand (Genişlet):** Eski kolona dokunmadan yeni kolonu nullable olarak ekle (ör. `net_amount`).
2. **Dual-Write (Çift Yaz):** Uygulama `N` sürümü hem eski (`price`) hem yeni (`net_amount`) kolona yazar; okumayı önce yeni kolondan, null ise eski kolondan yapar.
3. **Backfill (Geriye Dönük Doldur):** Arka plan işi, eski kayıtları küçük parçalar (batch) hâlinde kilit (lock) oluşturmadan yeni kolona taşır.
4. **Contract (Daralt):** Tüm `N-1` pod'ları kapandıktan ve veri doğrulandıktan sonra ayrı bir yayında `NOT NULL` kısıtını ekle ve eski `price` kolonunu kaldır.

Aynı titizlik uygulama yaşam döngüsü için de geçerlidir. Bir pod kapanırken (`SIGTERM`), Kubernetes yük dengeleyicisinin yeni istek yönlendirmeyi kesmesi birkaç saniye alabilir. **Graceful Shutdown** yapılandırılmamışsa, o anda işlenen teklif kabulü veya ödeme isteği yarıda kesilir. Son olarak yeni sürümü tüm trafiğe bir anda açmak yerine **Canary Rollout** ile önce %5 trafiğe açar, OpenTelemetry üzerinden toplanan 5xx hata oranı ve p95 gecikme eşikleri aşılırsa insan müdahalesine gerek kalmadan otomatik rollback tetikleriz.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Yayın güvenliği politikası `specs/ops/zero-downtime-rollout.md` içinde tanımlanır:

```markdown
---
spec_id: OPS-DEPLOY-004
owner: site-reliability
status: enforced
---
# Spesifikasyon: Sıfır Kesintili Şema Göçü ve Canary Rollout

## Değişmezler (Invariants)
- **INV-DEPLOY-01 (Yıkıcı DDL Yasağı):** Tek bir Flyway göç dosyasında `DROP COLUMN`, `RENAME COLUMN` veya tablo kilitleyen `ALTER COLUMN ... TYPE` komutları önceki sürüm aktifken çalıştırılamaz.
- **INV-DEPLOY-02 (Zarif Kapanış):** `SIGTERM` alındığında uygulama yeni HTTP isteği kabul etmeyi durdurur, mevcut in-flight istekleri en fazla 25 saniye içinde tamamlar.
- **INV-DEPLOY-03 (Otomatik Canary Rollback):** Canary pod'larında 2 dakikalık pencerede HTTP 5xx oranı %1'i veya p95 gecikme 400ms'yi aşarsa trafik otomatik olarak %100 kararlı sürüme döner.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk olarak, `bids` tablosundaki `price` alanını `net_amount` ve `currency_code` olarak ayrıştırmak için **Expand-Contract** aşamalarının Flyway göçlerini yazıyoruz.

**Aşama 1 — Genişlet (`V14_2__expand_bids_net_amount.sql`):**

```sql
-- Eski 'price' kolonuna dokunulmaz; N-1 sürümü kesintisiz çalışmaya devam eder.
ALTER TABLE bids
    ADD COLUMN IF NOT EXISTS net_amount NUMERIC(19, 2),
    ADD COLUMN IF NOT EXISTS currency_code CHAR(3);

-- Backfill sırasında tablo kilidi oluşturmamak için CONCURRENTLY indeks (Flyway transactional=false ile)
CREATE INDEX IF NOT EXISTS idx_bids_net_amount_null
    ON bids (id) WHERE net_amount IS NULL;
```

**Aşama 2 — Uygulamada Çift Yazma (Dual-Write) ve Güvenli Okuma:**

```java
package com.teklifakisi.bidding.infrastructure;

import com.teklifakisi.bidding.domain.Bid;
import org.jooq.DSLContext;
import org.springframework.stereotype.Repository;

import java.math.BigDecimal;
import java.util.Optional;
import java.util.UUID;

@Repository
public class JooqBidRepository {

    private final DSLContext dsl;

    public JooqBidRepository(DSLContext dsl) {
        this.dsl = dsl;
    }

    public void saveDualWrite(Bid bid) {
        // Hem eski 'price' hem yeni 'net_amount' kolonuna eşzamanlı yazılır
        dsl.execute("""
                INSERT INTO bids (id, tenant_id, price, net_amount, currency_code, status)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO UPDATE
                SET price = EXCLUDED.price,
                    net_amount = EXCLUDED.net_amount,
                    currency_code = EXCLUDED.currency_code,
                    status = EXCLUDED.status
                """,
                bid.id(), bid.tenantId(),
                bid.amount().value(), bid.amount().value(),
                bid.amount().currency(), bid.status().name());
    }

    public Optional<BigDecimal> findEffectiveAmount(UUID bidId, UUID tenantId) {
        return dsl.fetchOptional("""
                SELECT COALESCE(net_amount, price) AS effective_amount
                FROM bids
                WHERE id = ? AND tenant_id = ?
                """, bidId, tenantId)
                .map(r -> r.get("effective_amount", BigDecimal.class));
    }
}
```

**Aşama 3 — Daralt (`V14_3__contract_bids_drop_legacy_price.sql`, yalnızca tüm `N-1` pod'ları kapandıktan sonraki sürümde):**

```sql
-- PostgreSQL'de tam tablo kilidi (ACCESS EXCLUSIVE) süresini milisaniyelere indirmek için NOT VALID deseni
ALTER TABLE bids
    ADD CONSTRAINT chk_bids_net_amount_not_null
    CHECK (net_amount IS NOT NULL) NOT VALID;

ALTER TABLE bids
    VALIDATE CONSTRAINT chk_bids_net_amount_not_null;

ALTER TABLE bids
    DROP COLUMN IF EXISTS price;
```

İkinci adımda, `application-prod.yml` içinde Java 25 Virtual Threads, Graceful Shutdown, Kubernetes sağlık probları ve OpenTelemetry dışa aktarımını yapılandırıyoruz:

```yaml
server:
  port: 8080
  shutdown: graceful

spring:
  threads:
    virtual:
      enabled: true
  lifecycle:
    timeout-per-shutdown-phase: 25s

management:
  endpoint:
    health:
      probes:
        enabled: true
      group:
        liveness:
          include: livenessState
        readiness:
          include: readinessState,db
  endpoints:
    web:
      exposure:
        include: health,prometheus,info
  otlp:
    metrics:
      export:
        url: ${OTEL_EXPORTER_OTLP_ENDPOINT:http://otel-collector:4318/v1/metrics}
        step: 15s
  metrics:
    distribution:
      percentiles-histogram:
        http.server.requests: true
```

Üçüncü adımda, Argo Rollouts (Kubernetes) manifestosuyla OpenTelemetry/Prometheus metriklerine bağlı **otomatik Canary Rollout ve Rollback** tanımını oluşturuyoruz (`deploy/k8s/rollout.yaml`):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Rollout
metadata:
  name: teklifakisi-api
  namespace: production
spec:
  replicas: 6
  strategy:
    canary:
      steps:
        - setWeight: 5
        - pause: { duration: 3m }
        - analysis:
            templates:
              - templateName: teklifakisi-slo-gate
        - setWeight: 25
        - pause: { duration: 5m }
        - setWeight: 100
  template:
    spec:
      terminationGracePeriodSeconds: 35
      containers:
        - name: api
          image: ghcr.io/teklifakisi/api:1.14.0
          lifecycle:
            preStop:
              exec:
                command: ["sh", "-c", "sleep 5"] # kube-proxy endpoint yayılımı için bekleme
          readinessProbe:
            httpGet:
              path: /actuator/health/readiness
              port: 8080
            periodSeconds: 5
          livenessProbe:
            httpGet:
              path: /actuator/health/liveness
              port: 8080
            initialDelaySeconds: 20
            periodSeconds: 10
---
apiVersion: argoproj.io/v1alpha1
kind: AnalysisTemplate
metadata:
  name: teklifakisi-slo-gate
  namespace: production
spec:
  metrics:
    - name: error-rate-5xx
      interval: 1m
      successCondition: result[0] < 0.01
      failureLimit: 1
      provider:
        prometheus:
          address: http://prometheus.monitoring:9090
          query: |
            sum(rate(http_server_requests_seconds_count{application="teklifakisi",status=~"5.."}[2m]))
            /
            sum(rate(http_server_requests_seconds_count{application="teklifakisi"}[2m]))
    - name: latency-p95-ms
      interval: 1m
      successCondition: result[0] < 0.400
      failureLimit: 1
      provider:
        prometheus:
          address: http://prometheus.monitoring:9090
          query: |
            histogram_quantile(0.95,
              sum(rate(http_server_requests_seconds_bucket{application="teklifakisi"}[2m])) by (le)
            )
```

## 4. Doğrulama, Test ve Korkuluklar

Sıfır kesintili yayın kurallarının bozulmaması için üç otomatik korkuluk uygularız:

1. **Flyway Yıkıcı DDL Linter'ı (CI Kapısı):** CI boru hattında yeni eklenen `V*.sql` dosyalarını tarayan bir betik, `@allow-contract-migration` yorumu ve mimari onay olmadan `DROP COLUMN` veya `RENAME COLUMN` içeren göçleri otomatik olarak reddeder.
2. **Geriye Dönük Uyumluluk Testi (`N-1` vs `N`):** Staging ortamında yeni Flyway göçü uygulanır, ardından **bir önceki sürümün Docker imajı** ayağa kaldırılıp smoke testleri çalıştırılır. Eğer `N-1` sürümü yeni şemayla sorunsuz çalışıyorsa Expand aşaması kanıtlanmıştır.
3. **Graceful Shutdown Yük Testi:** `k6` ile saniyede 100 istek gönderilirken bir pod'a `kubectl delete pod` (SIGTERM) gönderilir; `preStop: sleep 5` + `shutdown: graceful` sayesinde **%0.00 HTTP 502/503** hatası alındığı doğrulanır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste, TeklifAkışı'nı canlı trafik altında kesintisiz güncelleyebilmek için **Expand-Contract şema göçlerini**, **Graceful Shutdown + Kubernetes problarını** ve **OpenTelemetry/Prometheus metriklerine bağlı otomatik Canary Rollback** mimarisini kurduk.

Kontrol listesi:
- [x] Yıkıcı olmayan `Expand -> Dual-Write -> Backfill -> Contract` akışı ve `NOT VALID` kısıt doğrulaması uygulandı.
- [x] `preStop` kancası ve Spring Graceful Shutdown ile `SIGTERM` sırasında sıfır istek kaybı sağlandı.
- [x] Argo Rollouts `AnalysisTemplate` ile p95 gecikme ve 5xx eşikleri otomatik rollback kapısına bağlandı.

Artık üretime hazır, güvenli, kanıtlanmış ve sıfır kesintiyle yayınlanabilen bir Modüler Monolitimiz var. Peki iş hacmi 10 katına çıktığında belirli bir modülü (örneğin `matching`) mikroservise çıkarmamız gerekirse mimarimiz buna nasıl evrilecek ve yapay zekâ çağında yazılım mühendisinin rolü nereye evriliyor? Kitabımızın final dersi olan **Ders 14.5**'te tüm yolculuğumuzu birleştirip geleceğe uzanan yol haritasını çizeceğiz.
