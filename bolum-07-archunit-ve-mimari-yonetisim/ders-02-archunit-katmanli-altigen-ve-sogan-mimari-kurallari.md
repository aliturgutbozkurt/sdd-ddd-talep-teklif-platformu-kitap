# Ders 7.2: ArchUnit ile Katmanlı, Altıgen (Hexagonal) ve Soğan (Onion) Mimari Kuralları

> **Hedef:** TeklifAkışı'nın her bir iş modülündeki paket hiyerarşisini ArchUnit'in `layeredArchitecture()` ve `onionArchitecture()` DSL'leri ile deterministik olarak kilitlemek; `api -> application -> domain <- infrastructure` bağımlılık yönünü ve port/adaptör sözleşmelerini doğrulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Ders 7.1'de Spring Modulith ile modüller arası sınırları (`talep`, `teklif`, `eslestirme`, `bildirim`) koruma altına aldık. Ancak bir modülün dış sınırı sağlam olsa bile, **modülün içi** hızla bozulabilir. Örneğin `teklif` modülünün kendi içinde:

- `TeklifController` (`api`), doğrudan `JooqTeklifRepository` (`infrastructure`) sınıfını çağırıp iş kurallarını atlayabilir.
- `Teklif` Aggregate Root (`domain`), `TeklifOlusturCommand` (`application`) veya `TeklifResponseDto` (`api`) sınıflarına bağımlı hale gelebilir.
- `infrastructure` katmanındaki bir adaptör, birincil adaptör olan `api` katmanındaki HTTP DTO'larını doğrudan kullanmaya başlayabilir.

Bu sorunları önlemek için TeklifAkışı'nda **Altıgen (Hexagonal / Ports & Adapters)** ve **Soğan (Onion)** mimari ilkelerini birleştiren standart bir modül içi paket şeması kullanıyoruz:

```text
com.teklifakisi.<modul>/
├── api/             # Birincil Adaptörler (REST Controller, Request/Response DTO)
├── application/     # Use Case'ler, Command/Query, Çıkış Portları (Ports)
├── domain/          # Aggregate Root, Entity, Value Object, Domain Event, Domain Service
└── infrastructure/  # İkincil Adaptörler (jOOQ Repository, SMTP, Harici API istemcileri)
```

Bağımlılık yönü tek bir kurala tabidir: **Her şey içe, yani `domain` katmanına doğru bakar; `domain` ise dış katmanların hiçbirini bilmez.** `infrastructure` katmanı, `application` veya `domain` içinde tanımlı port arayüzlerini (örneğin `TeklifRepositoryPort`) implemente eder (Dependency Inversion Principle).

ArchUnit, bu kuralı derlenmiş `.class` dosyalarının bytecode bağımlılık grafiği üzerinden analiz eder. Reflection veya çalışma zamanı proxy'lerine bağımlı olmadığı için hem `private` alan erişimlerini hem metot parametrelerini hem de anotasyon kullanımlarını kesin olarak yakalar.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Modül içi katman kurallarını SDD spesifikasyonuna net bağımlılık matrisi olarak işliyoruz:

```markdown
# specs/07-architecture-governance.md (Bölüm 2: Katman & Port-Adaptör Sözleşmesi)
## Bağımlılık Matrisi (Modül İçi)
| Katman | Erişebileceği Katmanlar | Erişemeyeceği Katmanlar |
|---|---|---|
| `api` | `application`, `domain` (yalnızca Value Object/ID) | `infrastructure` |
| `application` | `domain` | `api`, `infrastructure` |
| `domain` | yalnızca `domain` (ve standart JDK) | `api`, `application`, `infrastructure` |
| `infrastructure` | `application` (portlar), `domain` | `api` |

## İsimlendirme ve Port/Adaptör Kuralları
- **ARCH-006:** `@RestController` sınıfları yalnızca `..api..` paketinde bulunabilir.
- **ARCH-007:** `..application..` içindeki port arayüzleri `Port` sonekiyle bitmeli ve
  arayüz (`interface`) olmalıdır.
- **ARCH-008:** jOOQ `DSLContext` yalnızca `..infrastructure..` paketinde kullanılabilir.
```

> **Tasarım Kararı:** TeklifAkışı'nda hem genel `layeredArchitecture()` kuralını hem de modül bazlı `onionArchitecture()` kuralını birlikte kullanacağız. `layeredArchitecture()` tüm modüllerde ortak kuralları tek seferde zorlarken, `onionArchitecture()` özellikle çekirdek modüllerde (`talep`, `teklif`) adaptörlerin birbirine sızmasını (`api` <-> `infrastructure`) kesin olarak yasaklar.

## 3. Adım Adım Uygulama (TeklifAkışı)

ArchUnit'in JUnit 5 uzantısı `@AnalyzeClasses` ve `@ArchTest` ile sınıf analizini tek bir tarama (class import) oturumunda önbellekleyerek tüm kuralları milisaniyeler içinde çalıştırır. Şimdi `TeklifAkisiArchitectureTest` sınıfını yazalım:

```java
package com.teklifakisi.architecture;

import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchRule;
import org.jooq.DSLContext;
import org.springframework.web.bind.annotation.RestController;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;
import static com.tngtech.archunit.library.Architectures.layeredArchitecture;
import static com.tngtech.archunit.library.Architectures.onionArchitecture;

@AnalyzeClasses(
        packages = "com.teklifakisi",
        importOptions = {
                ImportOption.DoNotIncludeTests.class,
                ImportOption.DoNotIncludeJars.class
        }
)
public class TeklifAkisiArchitectureTest {

    @ArchTest
    static final ArchRule katmanli_mimari_yonu_korunmali = layeredArchitecture()
            .consideringOnlyDependenciesInLayers()
            .layer("API").definedBy("..api..")
            .layer("Application").definedBy("..application..")
            .layer("Domain").definedBy("..domain..")
            .layer("Infrastructure").definedBy("..infrastructure..")

            // API yalnızca dış dünyadan çağrılır; başka katman API'ye bağımlı olamaz
            .whereLayer("API").mayNotBeAccessedByAnyLayer()
            // Application katmanına yalnızca API ve port implementasyonları için Infrastructure erişebilir
            .whereLayer("Application").mayOnlyBeAccessedByLayers("API", "Infrastructure")
            // Domain merkezdedir; API, Application ve Infrastructure tarafından kullanılabilir
            .whereLayer("Domain").mayOnlyBeAccessedByLayers("API", "Application", "Infrastructure")
            // Infrastructure ikincil adaptördür; hiçbir katman somut adaptörlere doğrudan bağımlı olamaz
            .whereLayer("Infrastructure").mayNotBeAccessedByAnyLayer()
            .as("ARCH-002: Bağımlılık akışı api -> application -> domain <- infrastructure olmalıdır");

    @ArchTest
    static final ArchRule teklif_modulu_sogan_mimarisine_uymali = onionArchitecture()
            .domainModels("com.teklifakisi.teklif.domain..")
            .domainServices("com.teklifakisi.teklif.domain..")
            .applicationServices("com.teklifakisi.teklif.application..")
            .adapter("rest", "com.teklifakisi.teklif.api..")
            .adapter("persistence", "com.teklifakisi.teklif.infrastructure..")
            .withOptionalLayers(true)
            .as("ARCH-002: Teklif modülü katı Onion/Hexagonal adaptör izolasyonuna uymalıdır");

    @ArchTest
    static final ArchRule talep_modulu_sogan_mimarisine_uymali = onionArchitecture()
            .domainModels("com.teklifakisi.talep.domain..")
            .domainServices("com.teklifakisi.talep.domain..")
            .applicationServices("com.teklifakisi.talep.application..")
            .adapter("rest", "com.teklifakisi.talep.api..")
            .adapter("persistence", "com.teklifakisi.talep.infrastructure..")
            .withOptionalLayers(true)
            .as("ARCH-002: Talep modülü katı Onion/Hexagonal adaptör izolasyonuna uymalıdır");

    @ArchTest
    static final ArchRule rest_controllerlar_sadece_api_paketinde_olmali = classes()
            .that().areAnnotatedWith(RestController.class)
            .should().resideInAPackage("..api..")
            .andShould().haveSimpleNameEndingWith("Controller")
            .as("ARCH-006: Tüm @RestController sınıfları ..api.. paketinde olmalı ve 'Controller' ile bitmelidir");

    @ArchTest
    static final ArchRule cikis_portlari_arayuz_olmali = classes()
            .that().haveSimpleNameEndingWith("Port")
            .should().beInterfaces()
            .andShould().resideInAnyPackage("..application..", "..domain..")
            .as("ARCH-007: Port sözleşmeleri arayüz olmalı ve application veya domain paketinde tanımlanmalıdır");

    @ArchTest
    static final ArchRule jooq_dsl_context_sadece_infrastructure_katmaninda_kullanilmali = noClasses()
            .that().resideOutsideOfPackage("..infrastructure..")
            .should().dependOnClassesThat().areAssignableTo(DSLContext.class)
            .as("ARCH-008: jOOQ DSLContext yalnızca ..infrastructure.. adaptörlerinde kullanılabilir");
}
```

Burada dikkat edilmesi gereken iki incelik vardır:
1. `consideringOnlyDependenciesInLayers()` metodu, JDK veya üçüncü parti kütüphane bağımlılıklarını katman kontrolünden hariç tutarak yalnızca kendi katmanlarımız arasındaki okları denetler. Üçüncü parti kütüphane yasaklarını (Spring, jOOQ vb.) Ders 7.3'te özel saflık kurallarıyla yöneteceğiz.
2. `onionArchitecture()` içinde `.adapter("rest", ...)` ve `.adapter("persistence", ...)` ayrı adaptör olarak tanımlandığı için, REST adaptörü ile kalıcılık (persistence) adaptörü birbirine **asla** dokunamaz.

## 4. Doğrulama, Test ve Korkuluklar

Kuralların çalışmasını doğrulamak için Maven üzerinden sadece mimari test sınıfını çalıştıralım:

```bash
mvn test -Dtest=TeklifAkisiArchitectureTest
```

Şimdi bir LLM'in sık yaptığı bir hatayı simüle edelim: `TeklifController` içine hızlı bir listeleme uç noktası yazarken `TeklifOlusturUseCase` yerine doğrudan `DSLContext` enjekte ettiğini varsayalım. Test çalıştığında iki ayrı kural birden alarm verir:

```text
[ERROR] TeklifAkisiArchitectureTest.jooq_dsl_context_sadece_infrastructure_katmaninda_kullanilmali
  Architecture Violation [Priority: MEDIUM] - Rule 'ARCH-008: jOOQ DSLContext yalnızca
  ..infrastructure.. adaptörlerinde kullanılabilir' was violated (1 times):
  Field <com.teklifakisi.teklif.api.TeklifController.dsl> has type <org.jooq.DSLContext>
  in (TeklifController.java:24)
```

Aynı zamanda `teklif_modulu_sogan_mimarisine_uymali` kuralı da `rest` adaptörünün `persistence` adaptörüne veya altyapı detayına sızdığını raporlar. Böylece "sadece tek bir sorgu için kısa yol yaptım" bahanesi derleme aşamasında engellenir.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste TeklifAkışı'nın her iş modülünün iç mimarisini `layeredArchitecture()` ve `onionArchitecture()` kurallarıyla koruma altına aldık; portların arayüz olmasını ve jOOQ `DSLContext` kullanımının yalnızca `infrastructure` adaptörlerinde kalmasını deterministik hale getirdik.

**Kontrol Listesi:**
- [ ] `TeklifAkisiArchitectureTest` sınıfı `@AnalyzeClasses` ve `DoNotIncludeTests` ile oluşturuldu.
- [ ] `API -> Application -> Domain <- Infrastructure` yönlü bağımlılık kuralı yazıldı.
- [ ] `talep` ve `teklif` modülleri için `onionArchitecture()` adaptör izolasyonu tanımlandı.
- [ ] `@RestController`, `*Port` ve `DSLContext` yerleşim kuralları doğrulandı.

Bir sonraki derste (**Ders 7.3**), `domain` katmanının saf Java olarak kalmasını sağlayan framework yasağı kurallarını, paketler arası döngüsel bağımlılık yasağını, `internal` paket gizliliğini ve TeklifAkışı'na özgü özel `ArchCondition` sınıflarını yazacağız.
