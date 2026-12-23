# Ders 12.5: Grafana, Tempo, Prometheus ve Alerting ile SLO/SLI Tabanlı İşletim Panoları

> **Hedef:** OpenTelemetry Collector, Prometheus, Grafana Tempo, Loki ve Grafana'dan oluşan tam gözlemlenebilirlik yığınını ayağa kaldırmak; TeklifAkışı için ölçülebilir SLI/SLO hedefleri ve çok pencereli (multi-window) Error Budget burn-rate uyarı kuralları tanımlamak ve tüm gözlemlenebilirlik sözleşmesini Claude Code ile doğrulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Metrik, log ve iz üretmek tek başına değer yaratmaz; bu sinyallerin **karar verilebilir (actionable)** işletim panolarına ve gürültüsüz uyarılara dönüşmesi gerekir. Geleneksel "CPU > %80" veya "Bellek > %85" alarmları yüksek **alarm yorgunluğuna (alert fatigue)** yol açar; çünkü çoğu zaman kullanıcıyı etkilemeyen geçici dalgalanmalar gece yarısı nöbetçi mühendisi uyandırır.

Modern Site Reliability Engineering (SRE) yaklaşımı uyarıları **kullanıcı deneyimine** bağlar:
- **SLI (Service Level Indicator):** Kullanıcının deneyimlediği kaliteyi ölçen somut oran. Örneğin: *"150 ms altında başarıyla tamamlanan teklif kabul isteklerinin toplam teklif kabul isteklerine oranı."*
- **SLO (Service Level Objective):** Bir SLI için belirli bir zaman penceresindeki (genellikle 30 gün) hedef eşik. Örneğin: *"%99.95 erişilebilirlik ve p99 < 150 ms gecikme."*
- **Error Budget (Hata Bütçesi):** `100% - SLO`. %99.95 SLO için 30 günlük hata bütçesi yalnızca **21.6 dakika** (veya toplam isteklerin %0.05'i) kadardır.
- **Burn Rate (Yanma Hızı):** Hata bütçesinin ne kadar hızlı tükendiği. `burn_rate = 14.4` demek, 30 günlük hata bütçesinin yalnızca **2 gün içinde** tükeneceği anlamına gelir — bu gerçek bir çağrı (page) gerektiren acil durumdur.

Mimari akışımızda uygulama tüm OTLP sinyallerini doğrudan arka uçlara değil, araya koyduğumuz **OpenTelemetry Collector**'a gönderir. Collector; tail-sampling (hatalı veya yavaş izlerin %100'ünü sakla, hızlı/başarılı izlerin %10'unu sakla), PII temizliği ve çoklu hedefe (Prometheus, Tempo, Loki) yönlendirme görevlerini uygulamadan izole eder.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nın `specs/observability/slo-sli-contract.md` dosyası iş birimi (Product) ile mühendislik ekibi arasındaki resmi güvenilirlik sözleşmesidir:

```markdown
# SPEC-OBS-005: TeklifAkışı SLI/SLO ve Error Budget Sözleşmesi

## Kritik Kullanıcı Yolculukları (CUJ) ve SLO Hedefleri (30 Günlük Pencere)
| Yolculuk | SLI Tanımı | SLO Hedefi | 30 Günlük Hata Bütçesi |
| :--- | :--- | :--- | :--- |
| **Teklif Kabulü** | HTTP 2xx/3xx ve gecikme <= 150ms | %99.95 | %0.05 (~21.6 dk) |
| **Talep Yayınlama** | HTTP 201 ve Outbox kaydı başarılı | %99.90 | %0.10 (~43.2 dk) |
| **Eşleştirme Motoru** | `teklifakisi.matching.duration` <= 500ms | %99.50 | %0.50 |

## Multi-Window Burn-Rate Alarm Politikası (Google SRE Workbook)
- **Kritik (Page — Acil Müdahale):** Son 1 saatte burn-rate > 14.4 VE son 5 dakikada > 14.4
  (Bütçenin %2'si 1 saatte yanıyor).
- **Uyarı (Ticket — Mesai İçi İnceleme):** Son 6 saatte burn-rate > 6.0 VE son 30 dakikada > 6.0
  (Bütçenin %5'i 6 saatte yanıyor).
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: Tam Gözlemlenebilirlik Yığını (`docker-compose.observability.yml`)

Geliştirme ve ön-üretim ortamında TeklifAkışı'nın tüm telemetri sütunlarını tek komutla ayağa kaldıran Compose dosyası:

```yaml
services:
  otel-collector:
    image: otel/opentelemetry-collector-contrib:0.114.0
    command: ["--config=/etc/otel-collector-config.yaml"]
    volumes:
      - ./observability/otel-collector-config.yaml:/etc/otel-collector-config.yaml:ro
    ports:
      - "4317:4317" # OTLP gRPC
      - "4318:4318" # OTLP HTTP
    depends_on:
      - tempo
      - prometheus

  prometheus:
    image: prom/prometheus:v3.0.1
    command:
      - "--config.file=/etc/prometheus/prometheus.yml"
      - "--enable-feature=exemplar-storage"
      - "--web.enable-remote-write-receiver"
    volumes:
      - ./observability/prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - ./observability/alerts-slo.yml:/etc/prometheus/alerts-slo.yml:ro
    ports:
      - "9090:9090"

  tempo:
    image: grafana/tempo:2.6.1
    command: ["-config.file=/etc/tempo.yaml"]
    volumes:
      - ./observability/tempo.yaml:/etc/tempo.yaml:ro
    ports:
      - "3200:3200"

  loki:
    image: grafana/loki:3.2.1
    command: ["-config.file=/etc/loki/local-config.yaml"]
    ports:
      - "3100:3100"

  grafana:
    image: grafana/grafana:11.3.1
    environment:
      - GF_SECURITY_ADMIN_USER=admin
      - GF_SECURITY_ADMIN_PASSWORD=teklifakisi
      - GF_FEATURE_TOGGLES_ENABLE=traceqlEditor
    volumes:
      - ./observability/grafana/provisioning:/etc/grafana/provisioning:ro
    ports:
      - "3000:3000"
    depends_on:
      - prometheus
      - tempo
      - loki
```

### Adım 2: OpenTelemetry Collector Yapılandırması (`otel-collector-config.yaml`)

Hatalı veya 150ms'den yavaş izleri %100 koruyan, sağlıklı trafiği %10 örnekleyen tail-sampling boru hattı:

```yaml
receivers:
  otlp:
    protocols:
      grpc:
        endpoint: 0.0.0.0:4317
      http:
        endpoint: 0.0.0.0:4318

processors:
  batch:
    timeout: 2s
    send_batch_size: 512
  tail_sampling:
    decision_wait: 5s
    policies:
      - name: keep-errors
        type: status_code
        status_code: { status_codes: [ERROR] }
      - name: keep-slow-requests
        type: latency
        latency: { threshold_ms: 150 }
      - name: sample-healthy-traffic
        type: probabilistic
        probabilistic: { sampling_percentage: 10 }

exporters:
  otlp/tempo:
    endpoint: tempo:4317
    tls:
      insecure: true

service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [tail_sampling, batch]
      exporters: [otlp/tempo]
```

### Adım 3: Prometheus SLO Kayıt ve Error Budget Burn-Rate Uyarı Kuralları (`alerts-slo.yml`)

Teklif kabulü uç noktası (`/api/v1/proposals/{id}/accept`) için %99.95 erişilebilirlik ve 150ms gecikme SLO'sunu denetleyen PromQL kuralları:

```yaml
groups:
  - name: teklifakisi-slo-recording-rules
    interval: 30s
    rules:
      - record: sli:proposal_accept:good_ratio_5m
        expr: |
          sum(rate(http_server_requests_seconds_bucket{
            uri="/api/v1/proposals/{id}/accept",
            status=~"2..",
            le="0.15"
          }[5m]))
          /
          clamp_min(sum(rate(http_server_requests_seconds_count{
            uri="/api/v1/proposals/{id}/accept"
          }[5m])), 1e-6)

      - record: sli:proposal_accept:error_ratio_1h
        expr: |
          1 - (
            sum(rate(http_server_requests_seconds_bucket{
              uri="/api/v1/proposals/{id}/accept",
              status=~"2..",
              le="0.15"
            }[1h]))
            /
            clamp_min(sum(rate(http_server_requests_seconds_count{
              uri="/api/v1/proposals/{id}/accept"
            }[1h])), 1e-6)
          )

  - name: teklifakisi-slo-burn-rate-alerts
    rules:
      - alert: ProposalAcceptFastErrorBudgetBurn
        expr: |
          sli:proposal_accept:error_ratio_1h > (14.4 * 0.0005)
          and
          (1 - sli:proposal_accept:good_ratio_5m) > (14.4 * 0.0005)
        for: 2m
        labels:
          severity: critical
          service: teklifakisi-platform
          slo: proposal-accept-9995
        annotations:
          summary: "Teklif kabulü SLO hata bütçesi kritik hızda tükeniyor (14.4x burn rate)"
          description: "Son 1 saatte hata/yavaşlık oranı %99.95 SLO hedefini 14.4 kat hızla tüketiyor. Grafana Tempo üzerinden Exemplar izlerini inceleyin."
```

### Adım 4: Grafana Veri Kaynağı Korelasyonu (Prometheus Exemplar -> Tempo -> Loki)

Grafana provisioning dosyasında (`datasources.yaml`) metrikten ize, izden de loglara tek tıkla geçişi tanımlayalım:

```yaml
apiVersion: 1
datasources:
  - name: Prometheus
    type: prometheus
    uid: prometheus
    url: http://prometheus:9090
    jsonData:
      exemplarTraceIdDestinations:
        - name: trace_id
          datasourceUid: tempo
  - name: Tempo
    type: tempo
    uid: tempo
    url: http://tempo:3200
    jsonData:
      tracesToLogsV2:
        datasourceUid: loki
        spanStartTimeShift: "-1m"
        spanEndTimeShift: "1m"
        filterByTraceID: true
        customQuery: true
        query: '{service_name="teklifakisi-platform"} | json | trace_id="${__span.traceId}"'
  - name: Loki
    type: loki
    uid: loki
    url: http://loki:3100
```

## 4. Doğrulama, Test ve Korkuluklar

PromQL uyarı kurallarının sözdizimini ve burn-rate matematiğini `promtool` ile CI hattında birim testine tabi tutarız:

```bash
promtool check rules observability/alerts-slo.yml
```

Ayrıca **Claude Code** ile tüm Bölüm 12 spesifikasyonlarının (`SPEC-OBS-001` .. `SPEC-OBS-005`) kod tabanında eksiksiz uygulandığını doğrulayan SDD denetim istemini (verification prompt) çalıştırırız:

```markdown
@specs/observability/ altındaki tüm SPEC-OBS-* dosyalarını oku ve kod tabanını denetle:
1. `com.teklifakisi.*.domain` paketlerinde Micrometer/OTel import'u var mı?
2. `DomainMetricsRecorder` içinde yasaklı yüksek kardinaliteli etiket kullanımı var mı?
3. `KvkkMaskingEngine` tüm TCKN, TR telefon, e-posta ve TR IBAN desenlerini kapsıyor mu?
4. `observability/alerts-slo.yml` içindeki burn-rate eşiği %99.95 SLO (0.0005) ile tutarlı mı?
Bulduğun her sapmayı dosya yolu ve satır numarasıyla raporla.
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu dersle birlikte **Bölüm 12: Gözlemlenebilirlik** yolculuğunu tamamladık:
- **Ders 12.1:** Dört sütunlu gözlemlenebilirlik (`ObservationRegistry` + Java 25 JFR JEP 509/518) temelini kurduk.
- **Ders 12.2:** Spring Modulith, Outbox ve Virtual Thread sınırlarında W3C `traceparent` iz yayılımını sağladık.
- **Ders 12.3:** Golden Signals + Domain KPI'larını kardinalite korkulukları ve Exemplars ile hayata geçirdik.
- **Ders 12.4:** ECS JSON yapılandırılmış loglama ve KVKK uyumlu otomatik PII maskeleme katmanını inşa ettik.
- **Ders 12.5:** OpenTelemetry Collector, Prometheus, Tempo, Loki ve Grafana ile SLO/SLI burn-rate panolarını ve Claude Code SDD denetimini tamamladık.

Artık TeklifAkışı'nın içini röntgen gibi görebiliyoruz. Bir sonraki bölümde (**Bölüm 13**), bu gözlemlenebilirlik ve güvenlik temelinin üzerine **üretim dağıtımı, CI/CD kalite kapıları ve dayanıklılık (Resilience) mühendisliğini** inşa edeceğiz.
