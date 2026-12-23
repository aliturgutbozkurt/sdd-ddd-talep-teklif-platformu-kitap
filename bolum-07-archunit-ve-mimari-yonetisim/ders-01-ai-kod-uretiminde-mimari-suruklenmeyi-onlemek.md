# Ders 7.1: AI Kod Üretiminde Mimari Sürüklenmeyi (Architectural Drift) Önlemek

> **Hedef:** Yapay zeka destekli kod üretiminde (LLM / Claude Code) ortaya çıkan mimari sürüklenme (Architectural Drift) risklerini tanımlamak, Simon Martinelli'nin "deterministik korkuluklar" yaklaşımını anlamak ve TeklifAkışı platformunda Evrimsel Mimari Uygunluk Fonksiyonlarını (Fitness Functions) devreye almak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Büyük Dil Modelleri (LLM'ler) kod üretirken doğası gereği **olasılıksal (probabilistic)** çalışır ve yerel en kısa yolu (local shortcut) seçme eğilimindedir. TeklifAkışı gibi çok modüllü bir talep-teklif platformunda bir geliştirici veya otonom ajan, "Teklif onaylandığında alıcının kredi limitini kontrol et" gibi masum görünen bir görevi hızla çözmeye çalışırken şu klasik mimari ihlalleri sessizce üretebilir:

- **Modül sınırını delmek:** `teklif` modülünün içindeki bir servis, `talep` veya `bildirim` modülünün `internal` paketindeki jOOQ repository sınıfını doğrudan enjekte eder.
- **Katman atlamak (Layer Skipping):** REST Controller (`api` katmanı), bir okuma performansını artırmak bahanesiyle `application` katmanını atlayıp doğrudan `infrastructure` içindeki `DSLContext` veya `Repository` sınıfını çağırır.
- **Framework sızıntısı (Framework Leakage):** Saf olması gereken `domain` paketindeki Aggregate Root veya Value Object sınıflarına `@Service`, `@Transactional`, `@JsonProperty` veya `@Table` gibi Spring/Jackson/JPA anotasyonları eklenir.
- **Döngüsel bağımlılık (Cyclic Dependency):** `talep` modülü `teklif` modülüne, `teklif` modülü de tekrar `talep` modülüne senkron bağımlılık kurar; modüler monolit kısa sürede dağıtık olmayan bir "Büyük Çamur Topu"na (Big Ball of Mud) dönüşür.

İnsan kod incelemesi (Code Review) bu sürüklenmeyi tek başına durduramaz; özellikle yapay zeka saatler içinde binlerce satır kod üretebildiğinde, gözden kaçan her küçük ihlal bir sonraki oturumda LLM için **kötü örnek (in-context anti-pattern)** haline gelir. LLM bağlam penceresinde yanlış bir desen gördüğünde onu kopyalar ve sürüklenme üstel olarak büyür.

Simon Martinelli'nin SDD (Specification-Driven Development) ve Harness Engineering yaklaşımında bu sorunun çözümü nettir: **Olasılıksal bir üreticiyi (LLM), deterministik korkuluklarla (Deterministic Guardrails) çevrelemek.** Bir mimari kural yalnızca `CLAUDE.md` veya bir ADR belgesinde "lütfen yapmayın" şeklinde duruyorsa o bir temennidir; ancak her derlemede ve her test koşumunda kırmızıya dönen bir **Fitness Function (Uygunluk Fonksiyonu)** olarak kodlanmışsa, o artık aşılması imkansız bir mühendislik sözleşmesidir.

Neal Ford ve Rebecca Parsons'ın *Building Evolutionary Architectures* kitabında tanımladığı Fitness Functions kavramını TeklifAkışı'na şu matrisle uygularız:

| Korkuluk Katmanı | Doğası | Yakaladığı İhlal Türü | Araç / Mekanizma |
|---|---|---|---|
| **Bağlam Kuralı** | Yönlendirici (Soft) | Tasarım niyeti ve isimlendirme | `CLAUDE.md`, `specs/architecture.md` |
| **Derleyici** | Deterministik (Hard) | Tip güvenliği, `sealed` durumlar | Java 25 `javac`, jOOQ tip üretimi |
| **Mimari Test** | Deterministik (Hard) | Katman, paket, anotasyon, döngü ihlali | ArchUnit, Spring Modulith `ApplicationModules.verify()` |
| **Sözleşme & Davranış** | Deterministik (Hard) | Invariant ve API sözleşmesi kırılması | JUnit 5, Testcontainers, REST Docs |

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı için mimari yönetişimi önce SDD spesifikasyonu olarak kayıt altına alıyoruz. Böylece hem ekip üyeleri hem de Claude Code, hangi kuralların neden var olduğunu ve hangi test sınıfıyla denetlendiğini tek bir kaynaktan okur.

```markdown
# specs/07-architecture-governance.md
## Amaç
TeklifAkışı modüler monolit mimarisinin LLM destekli geliştirmelerde dahi
bozulmadan evrilmesini sağlamak.

## Zorunlu Mimari İnvariantlar (Fitness Functions)
- **ARCH-001 (Modül Sınırı):** Her iş modülü (`talep`, `teklif`, `eslestirme`, `bildirim`)
  yalnızca diğer modüllerin kök paketindeki herkese açık API sınıflarına veya
  Domain Event sözleşmelerine bağımlı olabilir; `..internal..` paketlerine erişemez.
- **ARCH-002 (Soğan/Altıgen Yönü):** Bağımlılık akışı daima içe doğrudur:
  `api -> application -> domain <- infrastructure`.
- **ARCH-003 (Domain Saflığı):** `..domain..` paketleri Spring, jOOQ, Jakarta Persistence
  veya Jackson bağımlılığı içeremez.
- **ARCH-004 (Döngüsüzlük):** Kök iş modülleri arasında paket düzeyinde döngüsel
  bağımlılık bulunamaz.
- **ARCH-005 (Hızlı Geri Bildirim):** Tüm mimari testler Spring bağlamı ayağa
  kaldırmadan (< 3 saniye) çalışabilmeli ve CI + yerel ajan kancasında zorunlu olmalıdır.
```

> **Mimari Karar (ADR-014):** ArchUnit testleri, entegrasyon testlerinden ayrı olarak `maven-surefire-plugin` fazında (`*ArchitectureTest`, `*ModularityTest`) çalıştırılacak; bytecode analizi doğrudan `target/classes` üzerinde yapılacağı için veritabanı veya Docker gerektirmeden saniyeler içinde sonuç verecektir.

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk adım olarak `pom.xml` içine ArchUnit JUnit 5 entegrasyonunu ve Spring Modulith test modülünü ekliyoruz. Bağımlılıkların yalnızca `test` kapsamında (scope) kalması, üretim paketini (fat JAR) gereksiz yere büyütmemek açısından önemlidir.

```xml
<!-- pom.xml (ilgili bağımlılıklar bölümü) -->
<dependencies>
    <!-- ArchUnit JUnit 5 motoru: Bytecode düzeyinde mimari doğrulama -->
    <dependency>
        <groupId>com.tngtech.archunit</groupId>
        <artifactId>archunit-junit5</artifactId>
        <version>1.3.0</version>
        <scope>test</scope>
    </dependency>

    <!-- Spring Modulith doğrulama ve dokümantasyon desteği -->
    <dependency>
        <groupId>org.springframework.modulith</groupId>
        <artifactId>spring-modulith-starter-test</artifactId>
        <scope>test</scope>
    </dependency>

    <dependency>
        <groupId>org.springframework.modulith</groupId>
        <artifactId>spring-modulith-docs</artifactId>
        <scope>test</scope>
    </dependency>
</dependencies>
```

Şimdi TeklifAkışı'nda tüm mimari uygunluk fonksiyonlarını (Fitness Functions) tek bir çatıda koordine edecek temel test sınıfını ve Spring Modulith doğrulamasını oluşturalım. Bu sınıf, ilerleyen derslerde detaylandıracağımız katman, domain saflığı ve döngü kurallarının giriş kapısıdır.

```java
package com.teklifakisi.architecture;

import com.teklifakisi.TeklifAkisiApplication;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.modulith.core.ApplicationModules;
import org.springframework.modulith.core.Violations;

import static org.assertj.core.api.Assertions.assertThat;

/**
 * TeklifAkışı için temel Evrimsel Mimari Uygunluk Fonksiyonu (Fitness Function).
 * Spring bağlamını başlatmadan bytecode analizi ile modül sınırlarını doğrular.
 */
class ModularityFitnessTest {

    private final ApplicationModules modules =
            ApplicationModules.of(TeklifAkisiApplication.class);

    @Test
    @DisplayName("ARCH-001 & ARCH-004: Tüm iş modülleri sınırlarına ve döngüsüzlük kuralına uymalıdır")
    void shouldSatisfySpringModulithBoundaries() {
        // Modül yapısını keşfet ve tüm ihlalleri deterministik olarak doğrula
        modules.verify();
    }

    @Test
    @DisplayName("ARCH-001: Tanımlı bounded context modülleri beklenmedik şekilde dağılmamalıdır")
    void shouldContainExpectedBoundedContextModules() {
        var moduleNames = modules.stream()
                .map(module -> module.getIdentifier().toString())
                .toList();

        assertThat(moduleNames)
                .as("TeklifAkışı çekirdek iş modülleri eksiksiz tanımlı olmalıdır")
                .contains("talep", "teklif", "eslestirme", "bildirim");
    }

    @Test
    @DisplayName("ARCH-001: İhlal raporu boş olmalı ve makine tarafından okunabilir kalmalıdır")
    void shouldProduceZeroArchitecturalViolations() {
        Violations violations = modules.detectViolations();
        assertThat(violations.hasViolations())
                .as("Tespit edilen modülerlik ihlalleri: %s", violations.getMessages())
                .isFalse();
    }
}
```

Ayrıca ArchUnit'in sınıfları yeniden taramadan hızlı çalışması için `src/test/resources/archunit.properties` dosyasını yapılandırıyoruz:

```properties
# src/test/resources/archunit.properties
# Çözümlenemeyen harici sınıfları (JDK/üçüncü parti) derinlemesine taramayı kapatarak hızı artır
resolveMissingDependenciesFromClassPath=true

# Kural ihlallerinde tam sınıf ve satır bilgisi üret (Claude Code'un hızlı düzeltmesi için)
archRule.failOnEmptyShould=true
```

## 4. Doğrulama, Test ve Korkuluklar

Bu temel uygunluk fonksiyonunun gerçekten bir "korkuluk" gibi çalıştığını doğrulamak için kasıtlı bir negatif senaryo (red test) uygulamak en iyi pratiktir. Örneğin `com.teklifakisi.teklif.application` içindeki bir servise geçici olarak `com.teklifakisi.talep.internal.JooqTalepRepository` bağımlılığı ekleyip şu komutu çalıştıralım:

```bash
mvn test -Dtest=ModularityFitnessTest
```

Beklenen deterministik çıktı şu şekilde olmalıdır:

```text
[ERROR] Failures:
[ERROR]   ModularityFitnessTest.shouldSatisfySpringModulithBoundaries:22
- Module 'teklif' depends on non-exposed type
  com.teklifakisi.talep.internal.JooqTalepRepository within module 'talep'!
  Constructor <com.teklifakisi.teklif.application.TeklifOlusturUseCase.<init>(...)>
  has parameter of type <com.teklifakisi.talep.internal.JooqTalepRepository>
```

Bu çıktı iki açıdan kritiktir:
1. **Hız:** Veritabanı veya Spring context kalkmadığı için ihlal ~1.4 saniyede yakalanır.
2. **Netlik:** Hata mesajı hem ihlali yapan sınıfı hem hedef sınıfı hem de ihlalin sebebini açıkça belirtir; bu sayede hem insan geliştirici hem de Claude Code tahminde bulunmadan doğrudan doğru sözleşmeye (`TalepSorguPortu` veya `TalepYayinlandiEvent`) yönelir.

Ayrıca `archRule.failOnEmptyShould=true` ayarı sayesinde, bir paket yeniden adlandırıldığında hiçbir sınıfı taramadan sahte yeşil (false green) veren "ölü kurallar" da engellenmiş olur.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste yapay zeka destekli yazılım geliştirmede mimari sürüklenmenin neden kaçınılmaz bir risk olduğunu ve bunun yalnızca deterministik uygunluk fonksiyonlarıyla (Fitness Functions) önlenebileceğini gördük.

**Kontrol Listesi:**
- [ ] `pom.xml` içine `archunit-junit5`, `spring-modulith-starter-test` ve `spring-modulith-docs` test bağımlılıkları eklendi.
- [ ] `specs/07-architecture-governance.md` dosyasında `ARCH-001`..`ARCH-005` mimari invariantları tanımlandı.
- [ ] `ModularityFitnessTest` oluşturuldu ve negatif bir bağımlılık testiyle kırmızıya döndüğü doğrulandı.
- [ ] `archunit.properties` ile boş kural koruması (`failOnEmptyShould=true`) aktifleştirildi.

Bir sonraki derste (**Ders 7.2**), Spring Modulith'in modüller arası denetiminin ötesine geçip, her bir modülün **iç yapısını** ArchUnit ile Katmanlı, Altıgen (Hexagonal) ve Soğan (Onion) mimari kurallarına bağlayacağız.
