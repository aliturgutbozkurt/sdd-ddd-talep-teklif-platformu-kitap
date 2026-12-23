# Ders 14.5: Yaşayan Spesifikasyonlarla Mimari Evrim ve Kitabın Özeti: Yeni Nesil Yazılım Mühendisliği

> **Hedef:** TeklifAkışı Modüler Monolitini iş gereksinimleri gerçekten zorladığında tek bir modülü (örneğin `matching`) ağ üzerinden ayrık bir mikroservise nasıl çıkaracağımızı Spring Modulith `EventExternalizationConfiguration` ile göstermek, yapay zekâ çağında yazılım mühendisinin değişen rolünü netleştirmek ve 14 bölümlük bütünsel mimari yolculuğu özetlemek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Kitabın en başından beri savunduğumuz temel mimari tez şuydu: **Mikroservisler bir başlangıç noktası değil, ölçülebilir bir ölçeklenme veya organizasyonel sınır ihtiyacının sonucudur.** TeklifAkışı'nı Spring Modulith üzerinde sıkı Bounded Context (Sınırlı Bağlam) sınırlarıyla, modüller arası doğrudan tablo erişimini ArchUnit ile yasaklayarak ve iletişimde yalnızca **Domain Events (Alan Olayları)** kullanarak inşa etmemizin asıl ödülünü tam da bugün alıyoruz.

Varsayalım ki TeklifAkışı büyüdü ve talep-tedarikçi eşleştirme modülü (`matching`) artık makine öğrenmesi (ML) çıkarımı, coğrafi konum indeksleme ve yoğun CPU/GPU tüketimi nedeniyle diğer modüllerden bağımsız ölçeklenmek zorunda. Eğer zamanında "spagetti monolit" yazmış olsaydık, `matching` modülünü ayırmak 6 aylık riskli bir yeniden yazım gerektirirdi. Oysa bizim mimarimizde:
1. `matching` modülünün diğer modüllerle tek iletişim yüzeyi `RequestPublishedEvent` ve `SuppliersMatchedEvent` olaylarıdır.
2. Kendi veritabanı tabloları (`matching_*`) başka hiçbir modül tarafından doğrudan sorgulanmaz.
3. Spring Modulith'in **Event Externalization (Olay Dışsallaştırma)** özelliği sayesinde, uygulama içi olay yayınını (`ApplicationEventPublisher`) değiştirmeden, tek bir anotasyon ve konfigürasyonla seçili alan olaylarını Kafka/RabbitMQ gibi bir mesaj aracısına (broker) aktarabiliriz.

İkinci ve daha geniş perspektif ise **yazılım mühendisliği mesleğinin evrimidir**. Yapay zekâ ajanları saniyeler içinde yüzlerce satır Java, SQL ve test kodu üretebilir hâle geldi. Bu yeni gerçeklikte mühendisin katma değeri artık "hızlı kod yazmak" değildir. Yeni nesil yazılım mühendisi üç disiplinli bir **Sistem ve Doğrulama Mimarıdır**:
- **Spesifikasyon Mimarı (SDD & DDD):** Belirsiz iş ihtiyaçlarını açık Bounded Context sınırlarına, ortak dile (Ubiquitous Language) ve net değişmezlere (`INV-*`) dönüştürür.
- **Biçimsel Doğrulama Mühendisi:** Kritik kural çelişkilerini Z3 ile, eşzamanlılık risklerini TLA+ ile, finansal doğruluğu Lean 4 ile matematiksel olarak ispatlar.
- **Harness (Koşum Takımı) Mühendisi:** AI ajanlarının ve insanların hata yapmasını yapısal olarak imkânsız kılan deterministik korkulukları (ArchUnit, PITest, Testcontainers, CI/CD kapıları) tasarlar.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Bir modülü monolitten çıkarmadan önce duygusal değil ölçülebilir bir karar kapısı uygularız (`specs/architecture/adr-014-matching-extraction.md`):

```markdown
---
spec_id: ARCH-ADR-014
owner: architecture-board
status: accepted
---
# ADR-014: `matching` Modülünün Mikroservise Çıkarılma Kriterleri

## Tetikleyici Eşikler (En az ikisi sağlanmalıdır)
1. `matching` CPU kullanımı, çekirdek `bidding` API pod'larının p95 gecikmesini >50ms etkiliyorsa.
2. `matching` ekibi farklı bir teknoloji/çalışma zamanı (ör. Python ML servisi veya ayrı GPU düğümü) gerektiriyorsa.
3. Bağımsız yayın sıklığı günde >5 kez olup monolit yayın kuyruğunu tıkıyorsa.

## Değişmezler (Invariants)
- **INV-EVOL-01 (Sıfır Çekirdek Değişikliği):** `request` ve `bidding` modüllerinin domain kodu, `matching` dışarı çıkarılırken tek satır değişmemelidir.
- **INV-EVOL-02 (Transactional Outbox Korunumu):** Dışsallaştırılan olaylar yine Spring Modulith `event_publication` tablosu üzerinden *at-least-once* garantisiyle Kafka'ya iletilir.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

Monolit içinde çalışan `RequestPublishedEvent` kaydını, hiçbir iş mantığını değiştirmeden Kafka'ya yönlendirmek için yalnızca `@Externalized` anotasyonunu ekliyoruz:

```java
package com.teklifakisi.request.api;

import org.springframework.modulith.events.Externalized;

import java.time.Instant;
import java.util.UUID;

@Externalized("teklifakisi.requests.published::#{#this.tenantId().toString()}")
public record RequestPublishedEvent(
        UUID eventId,
        UUID requestId,
        UUID tenantId,
        String categoryCode,
        String cityCode,
        Instant publishedAt
) {}
```

Burada `::#{#this.tenantId().toString()}` ifadesi Kafka mesaj anahtarını (partition key) `tenantId` olarak belirler; böylece aynı kiracıya ait tüm talep olayları sıralı işlenir.

Ardından dışsallaştırma filtresini, şema versiyonlamasını ve güvenlik başlıklarını kontrol eden `EventExternalizationConfiguration` bean'ini tanımlıyoruz:

```java
package com.teklifakisi.shared.events;

import com.teklifakisi.request.api.RequestPublishedEvent;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.modulith.events.EventExternalizationConfiguration;
import org.springframework.modulith.events.RoutingTarget;

import java.util.Map;

@Configuration
public class TeklifAkisiEventExternalizationConfig {

    @Bean
    EventExternalizationConfiguration eventExternalizationConfiguration() {
        return EventExternalizationConfiguration.externalizing()
                .select(EventExternalizationConfiguration.annotatedAsExternalized())
                .headers(event -> Map.of(
                        "x-schema-version", "1.0",
                        "x-source-service", "teklifakisi-core"
                ))
                .route(RequestPublishedEvent.class, event ->
                        RoutingTarget.forTarget("teklifakisi.requests.published")
                                .andKey(event.tenantId().toString()))
                .build();
    }
}
```

Ayrıştırılan yeni `teklifakisi-matching-service` uygulamasında ise aynı olay sözleşmesi Kafka üzerinden tüketilir ve idempotent (tekrarlanabilir) biçimde işlenir:

```java
package com.teklifakisi.matching.adapter.in;

import com.teklifakisi.matching.application.RunMatchingUseCase;
import com.teklifakisi.request.api.RequestPublishedEvent;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.stereotype.Component;

@Component
public class RequestPublishedKafkaConsumer {

    private final RunMatchingUseCase runMatchingUseCase;

    public RequestPublishedKafkaConsumer(RunMatchingUseCase runMatchingUseCase) {
        this.runMatchingUseCase = runMatchingUseCase;
    }

    @KafkaListener(
            topics = "teklifakisi.requests.published",
            groupId = "matching-service-v1"
    )
    public void onRequestPublished(RequestPublishedEvent event) {
        // Idempotency anahtarı: event.eventId()
        runMatchingUseCase.matchSuppliersFor(event);
    }
}
```

Bu geçişin güzelliği şudur: İlk aşamada `matching` hem monolit içinde gölge (shadow) modda hem de yeni mikroserviste çalıştırılıp sonuçlar karşılaştırılır; doğruluk %100 kanıtlandığında monolit içindeki `@ApplicationModuleListener` kaldırılır ve ayrışma tek bir kesinti olmadan tamamlanır.

## 4. Doğrulama, Test ve Korkuluklar

Mimari evrimin yaşayan spesifikasyonlarla uyumlu kalması için iki sürekli mekanizma çalıştırırız:

1. **Sözleşme Testi (Contract Test):** `RequestPublishedEvent` JSON şeması `specs/events/request-published-v1.schema.json` dosyasına karşı CI'da doğrulanır; geriye dönük uyumsuz bir alan silinmesi veya tip değişikliği derleme aşamasında engellenir.
2. **Living Documentation (Yaşayan Dokümantasyon):** Her `main` birleştirmesinde Spring Modulith `Documenter` ve `specs/` kataloğu güncel modül bağımlılık diyagramlarını ve invariant kapsam matrisini üretir; böylece dokümantasyon hiçbir zaman koddan kopmaz.

## 5. Bölüm Özeti ve Kitabın 14 Bölümlük Bütünsel Kontrol Listesi

Bu kitap boyunca sıfırdan bir fikirle başlayıp üretime hazır, matematiksel olarak doğrulanmış ve evrimleşebilir bir **TeklifAkışı** platformunu uçtan uca inşa ettik. Aşağıdaki özet tablo, yeni nesil yazılım mühendisliği mimarimizin tam haritasıdır:

| Faz | Bölümler | Temel Kazanım |
| :--- | :--- | :--- |
| **1. Temeller ve SDD** | Bölüm 1 – 3 | Simon Martinelli SDD yaklaşımı, yaşayan Markdown spesifikasyonları, DDD Stratejik Tasarım ve Bounded Context haritası |
| **2. Modüler Çekirdek** | Bölüm 4 – 6 | Java 25, Spring Modulith, Aggregate Root & Value Object tasarımı, Transactional Outbox ve Event-Driven iletişim |
| **3. Veri ve Sorgu** | Bölüm 7 – 8 | PostgreSQL şema tasarımı, Flyway, jOOQ ile tip güvenli SQL, CQRS okuma modelleri ve sayfalama/performans |
| **4. Harness & AI İş Akışı** | Bölüm 9 – 10 | Claude Code ile Spec-First geliştirme, ArchUnit mimari korkulukları, bağlam mühendisliği ve deterministik geri bildirim döngüleri |
| **5. Biçimsel Doğrulama** | Bölüm 11 – 13 | Z3 SMT ile iş kuralı tutarlılığı, TLA+ TLC ile eşzamanlılık/yarış koşulu güvenliği, Lean 4 ile finansal değişmez kanıtları |
| **6. Üretim ve Evrim** | Bölüm 14 | Birleşik CI/CD kapısı, PITest & Toxiproxy kaos testleri, `ScopedValue` + AES-256-GCM + KVKK, Expand-Contract Canary Rollout ve mikroservis evrimi |

**Son Kontrol Listesi (Üretime Çıkış ve Ötesi):**
- [x] Her yeni özellik önce `specs/` altında değişmezleriyle (`INV-*`) tanımlanıyor.
- [x] Kod üretiminde yapay zekâ ajanları kullanılıyor; ancak doğrulama tamamen deterministik araçlara (Z3, TLA+, Lean 4, ArchUnit, PITest, Testcontainers) emanet ediliyor.
- [x] Mimari, bugün Modüler Monolit sadeliğini korurken yarın `@Externalized` ile mikroservise evrilmeye hazır.

Yazılım mühendisliğinin geleceği, daha fazla kod yazanlara değil; **doğru spesifikasyonu kuran, değişmezleri kanıtlayan ve hem insan hem yapay zekâ için sarsılmaz bir mühendislik koşum takımı (harness) inşa edenlere** aittir. TeklifAkışı yolculuğunu tamamladınız — şimdi bu prensipleri kendi sistemlerinizde hayata geçirme zamanı.
