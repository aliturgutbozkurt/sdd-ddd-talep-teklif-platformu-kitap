# Ders 3.1: Neden Mikroservis Değil Modüler Monolit? Spring Modulith Felsefesi

> **Hedef:** Dağıtık monolit tuzağını, mikroservislerin operasyonel maliyetini ve TeklifAkışı platformunda neden tek dağıtılabilir birim (single deployable artifact) içinde sıkı mantıksal modül sınırları kuran Spring Modulith mimarisini seçtiğimizi somut gerekçeleriyle kavramak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Son on yılda yazılım mimarisi tartışmalarında sık düşülen bir yanılgı, **modülerlik** ile **dağıtık dağıtım (distributed deployment)** kavramlarının eş anlamlı sanılmasıdır. Oysa Domain-Driven Design (DDD) perspektifinden Bounded Context sınırları *mantıksal* sınırlardır; her Bounded Context'in ayrı bir Kubernetes pod'una, ayrı bir CI/CD hattına ve ayrı bir ağ atlamasına (network hop) dönüştürülmesi zorunlu değildir.

TeklifAkışı gibi talep (`requests`), teklif (`proposals`), eşleştirme (`matching`), sözleşme (`contracts`), bildirim (`notifications`), itibar (`reputation`) ve uyuşmazlık (`disputes`) bağlamlarına sahip bir platformu ilk günden 7 ayrı mikroservis olarak başlatmak, genellikle **dağıtık monolit (distributed monolith)** tuzağına yol açar:

- **Ağ Gecikmesi ve Kısmi Arızalar:** Bellek içi bir metot çağrısı mikrosaniyeler sürerken, HTTP/gRPC çağrıları milisaniyelere, zaman aşımına (timeout), yeniden deneme fırtınalarına (retry storm) ve devre kesici (circuit breaker) yapılandırmalarına dönüşür.
- **Veri Tutarlılığı Maliyeti:** Tek bir PostgreSQL işleminde (ACID transaction) çözülebilecek iş akışları, dağıtık Saga orkestrasyonlarına ve telafi edici işlemlere (compensating transactions) mecbur bırakılır.
- **Refaktöring Felci:** Henüz olgunlaşmamış bir domain modelinde Bounded Context sınırlarını yanlış çizdiğinizde, mikroservisler arasında sorumluluk taşımak haftalar süren API sürümleme ve koordineli dağıtım gerektirir.
- **Operasyonel Yük:** Servis keşfi, dağıtık izleme (distributed tracing), merkezi şema kayıtları, çoklu Docker imajları ve 7 ayrı dağıtım hattı, ürün geliştirmeye ayrılacak mühendislik kapasitesini tüketir.

Simon Martinelli'nin pragmatik Java mimarisi savunusu tam bu noktada devreye girer: *"Önce sıkı disiplinli bir modüler monolit inşa et; yalnızca gerçek ölçekleme veya ekip özerkliği kanıtlandığında belirli bir modülü ayır."* Spring Modulith, bu felsefeyi sadece sözlü bir mimari kural olmaktan çıkarıp derleme ve test zamanında doğrulanabilen bir mühendislik disiplinine dönüştürür.

| Mimari Boyut | Geleneksel Monolit (Big Ball of Mud) | Erken Mikroservisler | Modüler Monolit (Spring Modulith) |
|---|---|---|---|
| Dağıtım Birimi | Tek JAR | N adet servis + orkestrasyon | Tek JAR |
| Modül Sınırları | Yok / gevşek | Ağ ve süreç sınırı | Paket + `ApplicationModules.verify()` |
| Veri Tutarlılığı | ACID (ama çapraz tablo kaosu) | Eventual consistency (Saga) | Modül içi ACID + modüller arası Outbox |
| Refaktöring Hızı | Düşük (bağımlılık düğümü) | Çok düşük (dağıtık kontrat) | Yüksek (IDE + derleyici + modül testi) |
| Operasyonel Karmaşıklık | Düşük | Çok yüksek | Düşük |
| Gelecekte Ayrışabilme | Neredeyse imkânsız | Zaten ayrık | Yüksek (olay tabanlı gevşek sınırlar) |

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Spec-Driven Development (SDD) yaklaşımında mimari kararlar sözlü varsayımlar olarak bırakılmaz; açık bir Architecture Decision Record (ADR) ve spesifikasyon sözleşmesi olarak depoya kaydedilir. Bu belge hem insan geliştiriciler hem de kod üreten yapay zekâ ajanları (ör. Claude Code) için bağlayıcı bir korkuluktur.

```markdown
# ADR-001: TeklifAkışı İçin Modüler Monolit ve Spring Modulith Seçimi

- **Durum:** Onaylandı
- **Tarih:** 2026-03-01
- **Kapsam:** `com.teklifakisi` kök paketi ve tüm Bounded Context modülleri

## Bağlam
TeklifAkışı 7 iş bağlamından oluşur: `requests`, `proposals`, `matching`,
`contracts`, `notifications`, `reputation`, `disputes` ve ortak çekirdek `shared`.
Ekip boyutu 4-8 mühendis aralığındadır ve domain sınırları ilk sürümlerde
hızlı evrim geçirecektir.

## Karar
1. Sistem tek bir Spring Boot uygulaması (tek deployable JAR) ve tek bir
   PostgreSQL veritabanı (mantıksal şema/tablo izolasyonu ile) üzerinde çalışacaktır.
2. Her Bounded Context, `com.teklifakisi.<modul>` altında bir Spring Modulith
   modülü olarak konumlandırılacaktır.
3. Modüller arası senkron çağrılar yalnızca açıkça dışa açılmış (`public` kök paket
   veya `@NamedInterface`) API'ler üzerinden yapılacaktır; `internal` paketlere
   çapraz erişim yasaktır.
4. İş süreçleri arası yan etkiler (ör. talep yayınlandığında eşleştirme tetiklenmesi)
   Spring Modulith Event Publication Registry üzerinden asenkron alan olayları
   (domain events) ile yürütülecektir.

## Doğrulama Kriteri (Korkuluk)
- `ApplicationModules.of(TeklifAkisiApplication.class).verify()` testi CI'da
  zorunlu kapı olarak koşar.
- Modüller arası döngüsel bağımlılık (cyclic dependency) tespit edildiğinde derleme kırılır.
```

Bu spesifikasyonun temel gücü şudur: Yapay zekâ destekli geliştirme sırasında bir ajan yanlışlıkla `proposals` modülünden `requests.internal.ServiceRequestEntity` sınıfını import ederse, mimari kural insan gözünden kaçsa bile Spring Modulith doğrulama testi derlemeyi anında durdurur.

## 3. Adım Adım Uygulama (TeklifAkışı)

TeklifAkışı'nın modüler monolit felsefesini somutlaştırmak için ana uygulama giriş noktasını ve modüller arası iletişim disiplinini kuralım. Öncelikle kök paketteki `TeklifAkisiApplication` sınıfı, Spring Modulith'in tüm alt paketleri birer uygulama modülü olarak tarayacağı referans noktasıdır:

```java
package com.teklifakisi;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.modulith.Modulithic;

@Modulithic(
        systemName = "TeklifAkisi",
        sharedModules = "shared",
        useFullyQualifiedModuleNames = false
)
@SpringBootApplication
public class TeklifAkisiApplication {

    public static void main(String[] args) {
        SpringApplication.run(TeklifAkisiApplication.class, args);
    }
}
```

`@Modulithic` anotasyonundaki `sharedModules = "shared"` tanımı kritik bir pragmatik karardır: `Money`, `TenantId`, `UserId` gibi tüm bağlamlarda ortak kullanılan değer nesneleri (`shared` modülü) her modül tarafından açıkça listelenmeye gerek kalmadan erişilebilir olur; buna karşılık `requests`, `proposals`, `contracts` gibi iş modülleri birbirine karşı sıkı biçimde izole kalır.

Bir modülün dış dünyaya sunduğu sözleşme ile iç uygulama ayrıntısı arasındaki farkı aşağıdaki örnekte görebiliriz. `requests` modülü, bir talep yayınlandığında yalnızca değişmez bir olay (event) ve gerekirse dar kapsamlı bir sorgu arayüzü (`RequestLookupApi`) sunar:

```java
package com.teklifakisi.requests;

import com.teklifakisi.shared.Money;
import java.time.Instant;
import java.util.UUID;

/**
 * requests modülünün dış dünyaya açtığı alan olayı.
 * proposals ve matching modülleri iç implementasyonu bilmeden bu olayı dinler.
 */
public record ServiceRequestPublished(
        UUID requestId,
        UUID customerId,
        String categoryCode,
        Money maxBudget,
        Instant publishedAt
) {
}
```

Buna karşılık, talebin veritabanı yazma mantığı, jOOQ sorguları ve durum makinesi `com.teklifakisi.requests.internal` paketi içinde tamamen gizlidir:

```java
package com.teklifakisi.requests.internal;

import com.teklifakisi.requests.ServiceRequestPublished;
import com.teklifakisi.shared.Money;
import java.time.Clock;
import java.util.UUID;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
class PublishServiceRequestUseCase {

    private final ServiceRequestRepository repository;
    private final ApplicationEventPublisher eventPublisher;
    private final Clock clock;

    PublishServiceRequestUseCase(
            ServiceRequestRepository repository,
            ApplicationEventPublisher eventPublisher,
            Clock clock
    ) {
        this.repository = repository;
        this.eventPublisher = eventPublisher;
        this.clock = clock;
    }

    @Transactional
    void publish(UUID requestId, UUID customerId, String categoryCode, Money maxBudget) {
        repository.markAsPublished(requestId, clock.instant());
        eventPublisher.publishEvent(new ServiceRequestPublished(
                requestId,
                customerId,
                categoryCode,
                maxBudget,
                clock.instant()
        ));
    }
}
```

Dikkat edilirse `PublishServiceRequestUseCase` sınıfı `public` bile değildir (package-private). Yani Java dilinin erişim belirleyicileri ile Spring Modulith'in paket sınırları birleşerek çift katmanlı bir koruma sağlar. İleride `matching` modülü çok yüksek CPU/ML yükü nedeniyle ayrı bir mikroservise taşınmak istenirse, zaten yalnızca `ServiceRequestPublished` olayını tükettiği için mesaj broker'a (ör. Kafka veya RabbitMQ) bağlanarak tek satır domain kodu bozulmadan ayrıştırılabilir.

## 4. Doğrulama, Test ve Korkuluklar

Modüler monolitin "geleneksel monolit"e dönüşmesini engelleyen temel mekanizma, mimari kuralların otomatik test olarak koşmasıdır. Aşağıdaki test hem modül sınırlarını doğrular hem de canlı mimari dokümantasyonu (C4/PlantUML bileşen diyagramları) otomatik üretir:

```java
package com.teklifakisi;

import org.junit.jupiter.api.Test;
import org.springframework.modulith.core.ApplicationModules;
import org.springframework.modulith.docs.Documenter;

class ArchitectureGuardTest {

    private final ApplicationModules modules =
            ApplicationModules.of(TeklifAkisiApplication.class);

    @Test
    void shouldRespectModularMonolithBoundaries() {
        modules.verify();
    }

    @Test
    void shouldGenerateUpToDateModuleDocumentation() {
        new Documenter(modules)
                .writeModulesAsPlantUml()
                .writeIndividualModulesAsPlantUml();
    }
}
```

`modules.verify()` çalıştırıldığında şu ihlallerin tamamı derleme aşamasında yakalanır:
1. Modüller arası döngüsel bağımlılıklar (ör. `requests` → `proposals` → `requests`).
2. Başka bir modülün `internal` paketindeki herhangi bir sınıfa doğrudan referans.
3. `@ApplicationModule(allowedDependencies = ...)` beyanında izin verilmeyen modül bağımlılıkları.

Bu doğrulamayı Maven yaşam döngüsüne bağlamak için CI hattında standart `mvn verify` komutunun çalıştırılması yeterlidir; harici bir servis veya ağ bağımlılığı gerektirmez.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste şu mimari temelleri netleştirdik:
- [x] Erken mikroservislerin yarattığı dağıtık monolit risklerini ve operasyonel yükünü analiz ettik.
- [x] TeklifAkışı için tek deployable JAR + sıkı mantıksal modül sınırları kararını ADR-001 ile spesifikasyona bağladık.
- [x] `@Modulithic`, package-private iç sınıflar ve alan olaylarıyla geleceğe hazır ayrışabilir sınırları kurduk.
- [x] `ApplicationModules.verify()` ve `Documenter` ile mimari çürümeyi önleyen otomatik korkuluğu tanımladık.

Modüler monolit felsefemiz ve sınırlarımız netleştiğine göre, şimdi bu modüllerin içini dolduracak olan domain kodunu nasıl en temiz, güvenli ve ifade gücü yüksek biçimde yazacağımıza geçelim. **Ders 3.2**'de Java 25 LTS'in yeni dil özellikleriyle TeklifAkışı'nın zengin domain modellerini tasarlayacağız.
