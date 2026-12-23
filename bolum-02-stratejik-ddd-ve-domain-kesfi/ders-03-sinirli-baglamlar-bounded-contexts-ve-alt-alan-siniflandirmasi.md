# Ders 2.3: Sınırlı Bağlamlar (Bounded Contexts) ve Çekirdek/Destekleyici/Genel Alt Alanlar

> **Hedef:** TeklifAkışı platformunu **Core**, **Supporting** ve **Generic** alt alanlara ayırarak Sınırlı Bağlamları (Bounded Contexts) netleştirmek, yatırım stratejisini belirlemek ve bu sınırların yapay zeka bağlam penceresini (AI Context Window) neden dramatik biçimde verimli kıldığını mimari düzeyde kanıtlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir yazılım sistemini tek bir büyük alan modeli (Big Ball of Mud) olarak tasarladığınızda, her sınıf her sınıfa dokunmaya başlar. `ServiceRequest` sınıfı zamanla fatura alanlarını, SMS şablonlarını, itiraz durumlarını ve sağlayıcı puanlarını barındıran 1.500 satırlık bir "Tanrı Sınıfına (God Class)" dönüşür.

DDD'de bu çürümeyi durduran en güçlü stratejik araç **Sınırlı Bağlam (Bounded Context)** kavramıdır. Bir Bounded Context, belirli bir Ortak Dilin ve belirli bir domain modelinin kesin olarak geçerli olduğu açık bir sınırdır. Ancak tüm bağlamlar iş açısından eşit değerde değildir. DDD, alt alanları (Subdomains) üç stratejik sınıfa ayırır:

1. **Core Domain (Çekirdek Alt Alan):** TeklifAkışı'nı rakiplerinden ayıran, pazar avantajı sağlayan ve en yüksek mühendislik özenini (zengin DDD modeli, formal doğrulama, kapsamlı test) hak eden alanlardır.
2. **Supporting Subdomain (Destekleyici Alt Alan):** İşin yürütülmesi için gereklidir ve TeklifAkışı'na özgü kurallar içerir, ancak temel rekabet avantajı değildir. Temiz, sade ve bakımı kolay tutulmalıdır.
3. **Generic Subdomain (Genel Alt Alan):** Her e-ticaret veya pazar yeri uygulamasında bulunan standart problemlerdir (bildirim gönderimi, kimlik doğrulama, ödeme geçidi entegrasyonu). Mümkünse hazır kütüphane/SaaS kullanılır veya çok ince bir sarmalayıcı (wrapper) yazılır.

### Simon Martinelli Prensibi: Bounded Context ve AI Context Window Verimliliği

Modern AI destekli geliştirmede (Claude Code vb.) Bounded Context'lerin yepyeni ve hayati bir faydası daha vardır: **Bağlam Penceresi (Context Window) Ekonomisi.**

Bir LLM'e 400 dosyalık monolitik bir kod tabanının tamamını verdiğinizde:
- Token maliyeti artar ve yanıt süresi yavaşlar.
- "Lost in the Middle" etkisiyle alakasız modüllerdeki kurallar dikkat mekanizmasını kirletir.
- Ajan, bir modülü değiştirirken başka bir modülün iç detaylarını kırma eğilimi gösterir.

Buna karşılık iyi tasarlanmış bir Bounded Context (örneğin yalnızca `proposals` modülü), ortalama 15-25 dosya ve 1 adet kompakt `spec.md` dosyasından oluşur. Bu modülün tamamı Claude Code'un bağlam penceresine rahatlıkla sığar; ajan tüm iş kurallarını ve değişmezleri tek seferde görerek yüksek doğrulukla kod üretebilir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı platformunun alt alan sınıflandırmasını ve yatırım politikasını aşağıdaki tabloda sabitliyoruz:

| Modül (Bounded Context) | Alt Alan Türü | Sorumluluk Alanı | Mühendislik ve Doğrulama Seviyesi |
| :--- | :--- | :--- | :--- |
| `requests` | **Core** | Talep oluşturma, yayınlama, bütçe/süre kuralları, kapanış | Zengin DDD Aggregate, TLA+ / Z3 / ArchUnit |
| `matching` | **Core** | Sağlayıcı-talep uygunluk puanlama, davet kotası, adil dağıtım | Strateji desenleri, deterministik skorlama testleri |
| `proposals` | **Core** | Teklif sunma, geri çekme, tekil kabul değişmezi | Zengin DDD Aggregate, eşzamanlılık testleri |
| `contracts` | **Supporting** | Sözleşme aktivasyonu, `AgreedTerms` snapshot, aşama takibi | Temiz modüler tasarım, olay güdümlü senkronizasyon |
| `reputation` | **Supporting** | Tamamlanan sözleşme sonrası puanlama ve yorum moderasyonu | Okuma odaklı projeksiyonlar, basit kurallar |
| `disputes` | **Supporting** | Uyuşmazlık açma, kanıt toplama, hakem karar akışı | Durum makinesi (State Machine) doğrulaması |
| `notifications` | **Generic** | E-posta, SMS, push bildirim yönlendirme ve yeniden deneme | İnce adaptör katmanı, harici sağlayıcı entegrasyonu |
| `identity` / `payments` | **Generic** | OAuth2/OIDC kimlik yönetimi, ödeme/emanet (escrow) ağ geçidi | Hazır altyapı (Keycloak/Stripe/Iyzico) + ACL |

## 3. Adım Adım Uygulama (TeklifAkışı)

Spring Modulith, her Bounded Context'i Java paket yapısı üzerinden birinci sınıf bir **Uygulama Modülü (Application Module)** olarak tanımlamamıza olanak tanır. Modül sınırlarını `specs/architecture/bounded-contexts.md` dosyasında belgeleyip doğrudan `package-info.java` dosyalarıyla koda yansıtıyoruz.

Önce SDD spesifikasyonunu yazalım (`specs/architecture/bounded-contexts.md`):

```markdown
# TeklifAkışı Sınırlı Bağlamlar (Bounded Contexts)

## Modül Haritası (Spring Modulith)
- `com.teklifakisi.requests` [CORE] — İzin verilen bağımlılıklar: `shared`
- `com.teklifakisi.matching` [CORE] — İzin verilen bağımlılıklar: `shared`, `requests::events`
- `com.teklifakisi.proposals` [CORE] — İzin verilen bağımlılıklar: `shared`, `requests::events`, `matching::events`
- `com.teklifakisi.contracts` [SUPPORTING] — İzin verilen bağımlılıklar: `shared`, `proposals::events`
- `com.teklifakisi.disputes` [SUPPORTING] — İzin verilen bağımlılıklar: `shared`, `contracts::events`
- `com.teklifakisi.reputation` [SUPPORTING] — İzin verilen bağımlılıklar: `shared`, `contracts::events`
- `com.teklifakisi.notifications` [GENERIC] — İzin verilen bağımlılıklar: `shared`, `*::events`

## Altın Kural
Hiçbir Core veya Supporting modül başka bir modülün `internal` veya `domain` paketine
doğrudan erişemez. İletişim yalnızca açık API (`api`) veya Domain Event (`events`) üzerinden yürür.
```

Şimdi Spring Modulith `@ApplicationModule` anotasyonuyla `requests`, `proposals` ve `contracts` modüllerinin paket tanımlarını oluşturalım:

```java
// src/main/java/com/teklifakisi/requests/package-info.java
@org.springframework.modulith.ApplicationModule(
        displayName = "Service Requests (Core Domain)",
        allowedDependencies = { "shared" }
)
package com.teklifakisi.requests;
```

```java
// src/main/java/com/teklifakisi/proposals/package-info.java
@org.springframework.modulith.ApplicationModule(
        displayName = "Proposals (Core Domain)",
        allowedDependencies = {
                "shared",
                "requests :: events",
                "matching :: events"
        }
)
package com.teklifakisi.proposals;
```

```java
// src/main/java/com/teklifakisi/contracts/package-info.java
@org.springframework.modulith.ApplicationModule(
        displayName = "Contracts (Supporting Subdomain)",
        allowedDependencies = {
                "shared",
                "proposals :: events"
        }
)
package com.teklifakisi.contracts;
```

```java
// src/main/java/com/teklifakisi/notifications/package-info.java
@org.springframework.modulith.ApplicationModule(
        displayName = "Notifications (Generic Subdomain)",
        allowedDependencies = {
                "shared",
                "requests :: events",
                "matching :: events",
                "proposals :: events",
                "contracts :: events",
                "disputes :: events"
        }
)
package com.teklifakisi.notifications;
```

Her modülün kendi iç paket düzeni de standartlaştırılır. Böylece hem geliştiriciler hem de Claude Code herhangi bir modüle girdiğinde aynı anatomiyi görür:

```text
com.teklifakisi.proposals
├── package-info.java          # Modül sınır bildirimi
├── events/                    # Dışa açık Domain Event'ler (@NamedInterface("events"))
├── api/                       # Dışa açık uygulama komut/sorgu arayüzleri
├── application/               # Use Case orkestrasyonu (internal)
├── domain/                    # Aggregate Root, Entity, Value Object, Repository portu (internal)
└── infrastructure/            # jOOQ adaptörleri, REST controller'lar (internal)
```

Dışa açılan `events` alt paketi Spring Modulith'in `@NamedInterface` anotasyonuyla işaretlenir:

```java
// src/main/java/com/teklifakisi/proposals/events/package-info.java
@org.springframework.modulith.NamedInterface("events")
package com.teklifakisi.proposals.events;
```

## 4. Doğrulama, Test ve Korkuluklar

Spring Modulith, tanımladığımız Bounded Context sınırlarını ve izin verilen bağımlılıkları tek bir test metoduyla otomatik olarak doğrular. Üstelik modül diyagramlarını (PlantUML / C4) da otomatik üretebilir:

```java
package com.teklifakisi;

import org.junit.jupiter.api.Test;
import org.springframework.modulith.core.ApplicationModules;
import org.springframework.modulith.docs.Documenter;

class ModularityVerificationTest {

    private final ApplicationModules modules = ApplicationModules.of(TeklifAkisiApplication.class);

    @Test
    void shouldVerifyBoundedContextBoundariesAndNoCycles() {
        // 1. Döngüsel bağımlılık (cyclic dependency) olmadığını doğrular.
        // 2. allowedDependencies dışındaki tüm paket erişimlerini reddeder.
        // 3. internal/domain paketlerine dışarıdan doğrudan erişimi engeller.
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

Bu testin sağladığı korkuluk paha biçilmezdir: Örneğin `contracts` modülündeki bir servis, yanlışlıkla `com.teklifakisi.proposals.domain.Proposal` sınıfını import ederse `modules.verify()` anında şu hatayla başarısız olur:
`Module 'contracts' depends on non-exposed type com.teklifakisi.proposals.domain.Proposal within module 'proposals'!`

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste TeklifAkışı'nı tek parçalı bir yığın olmaktan çıkarıp stratejik alt alanlara böldük:

- **Core** (`requests`, `matching`, `proposals`), **Supporting** (`contracts`, `reputation`, `disputes`) ve **Generic** (`notifications`, `identity/payments`) ayrımını yaptık.
- Küçük ve net Bounded Context'lerin Claude Code bağlam penceresini nasıl optimize ettiğini gördük.
- Spring Modulith `@ApplicationModule` ve `modules.verify()` ile sınırları derleme/test hattında zorunlu kıldık.

Modülleri ayırdık, peki bu modüller birbirleriyle *nasıl* konuşacak? Bir dış ödeme sağlayıcısının veya upstream bir modülün değişen veri yapısı bizim çekirdek domain modelimizi kirletirse ne yapacağız? Bir sonraki derste (**Ders 2.4**) **Context Mapping, Anti-Corruption Layer (ACL) ve Modül Sözleşmeleri** konularını derinlemesine işleyeceğiz.
