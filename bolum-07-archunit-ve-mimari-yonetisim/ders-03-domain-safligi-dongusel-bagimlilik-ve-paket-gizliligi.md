# Ders 7.3: Domain Saflığı, Döngüsel Bağımlılık Yasağı ve Paket Gizliliği Testleri

> **Hedef:** `domain` paketini Spring, jOOQ, JPA ve Jackson bağımlılıklarından tamamen arındırmak; modüller arası döngüsel bağımlılıkları `slices()` ile yasaklamak; `internal` paket gizliliğini ve Value Object değişmezliğini (immutability) özel bir `ArchCondition` ile denetlemek.

## 1. Kavramsal Temel ve Mimari Gerekçe

DDD (Domain-Driven Design) ve Altıgen Mimari'nin kalbi **Domain Saflığı (Domain Purity)** ilkesidir. `com.teklifakisi.<modul>.domain` paketi, TeklifAkışı'nın iş kurallarını ve değişmezlerini (invariants) temsil eder; bir web framework'ünün veya ORM aracının yaşam döngüsüne bağlı olmamalıdır.

LLM'ler eğitim verilerinde çok sayıda geleneksel Spring Boot + JPA projesi gördükleri için, özellikle uyarılmadıkça `domain` sınıflarına şu bağımlılıkları sızdırırlar:
- `org.springframework.stereotype.Service` veya `org.springframework.transaction.annotation.Transactional`
- `jakarta.persistence.*` (`@Entity`, `@Column`, `@ManyToOne`)
- `org.jooq.*` (üretilmiş tablo/kayıt sınıflarının doğrudan domain içine alınması)
- `com.fasterxml.jackson.*` (HTTP serileştirme detayının domain modeline yapıştırılması)

İkinci büyük tehlike **döngüsel bağımlılıklar (cyclic dependencies)** ve **paket gizliliğinin ihlalidir**. İki modül birbirine doğrudan referans verdiğinde, ne bağımsız test edilebilirler ne de ileride ayrı bir servis olarak ayrıştırılabilirler. Benzer şekilde bir modülün `internal` paketine başka bir modülden erişilmesi, kapsüllemeyi (encapsulation) yok eder.

Üçüncü olarak, Java 25'te Value Object ve Domain Event sınıflarımızın **değişmez (immutable)** olmasını bekleriz. Standart ArchUnit kuralları bu tür alana özgü (domain-specific) kalite kuralları için yeterli olmadığında, kendi özel `ArchCondition<JavaClass>` sınıflarımızı yazarak TeklifAkışı'nın dilini doğrudan derleme kurallarına dönüştürürüz.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Domain saflığı, döngüsüzlük ve özel tasarım kurallarını spesifikasyon belgemize ekliyoruz:

```markdown
# specs/07-architecture-governance.md (Bölüm 3: Saflık, Döngü ve Değişmezlik)
## Kurallar
- **ARCH-009 (Domain Saflığı):** `..domain..` paketindeki sınıflar yalnızca `java..`,
  `com.teklifakisi..domain..` ve izin verilen paylaşımlı çekirdek (`com.teklifakisi.shared.kernel..`)
  paketlerine bağımlı olabilir. `org.springframework..`, `org.jooq..`, `jakarta.persistence..`
  ve `com.fasterxml.jackson..` kesinlikle yasaktır.
- **ARCH-010 (Döngüsüzlük):** `com.teklifakisi.(*)..` dilimleri (iş modülleri) arasında
  hiçbir döngüsel bağımlılık olamaz.
- **ARCH-011 (Internal Paket Gizliliği):** `..internal..` alt paketindeki bir sınıfa
  yalnızca aynı üst iş modülündeki sınıflar erişebilir.
- **ARCH-012 (Domain Event & Value Object Değişmezliği):** `Event` sonekiyle biten
  tüm domain sınıfları Java `record` olmalı ve yalnızca `final` alanlar içermelidir.
```

> **Tasarım Kararı:** `ARCH-009` kuralında hem kara liste (`noClasses()...dependOnClassesThat().resideInAnyPackage(...)`) hem de beyaz liste (`onlyDependOnClassesThat()...`) yaklaşımını birlikte değerlendiriyoruz. Beyaz liste yaklaşımı, ileride yeni bir üçüncü parti kütüphane eklendiğinde domain'e sessizce sızmasını baştan engellediği için en güvenli seçenektir.

## 3. Adım Adım Uygulama (TeklifAkışı)

Önce domain saflığı, döngüsüzlük ve `internal` paket gizliliğini denetleyen `DomainPurityAndCyclesTest` sınıfını yazalım:

```java
package com.teklifakisi.architecture;

import com.tngtech.archunit.core.domain.JavaClass;
import com.tngtech.archunit.core.domain.JavaField;
import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchCondition;
import com.tngtech.archunit.lang.ArchRule;
import com.tngtech.archunit.lang.ConditionEvents;
import com.tngtech.archunit.lang.SimpleConditionEvent;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.classes;
import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;
import static com.tngtech.archunit.library.dependencies.SlicesRuleDefinition.slices;

@AnalyzeClasses(
        packages = "com.teklifakisi",
        importOptions = ImportOption.DoNotIncludeTests.class
)
public class DomainPurityAndCyclesTest {

    @ArchTest
    static final ArchRule domain_frameworklerden_tamamen_bagimsiz_olmali = noClasses()
            .that().resideInAPackage("..domain..")
            .should().dependOnClassesThat().resideInAnyPackage(
                    "org.springframework..",
                    "org.jooq..",
                    "jakarta.persistence..",
                    "jakarta.servlet..",
                    "com.fasterxml.jackson..",
                    "tools.jackson.."
            )
            .as("ARCH-009: Domain katmanı Spring, jOOQ, JPA, Servlet veya Jackson bağımlılığı içeremez");

    @ArchTest
    static final ArchRule domain_beyaz_liste_disina_cikmamali = classes()
            .that().resideInAPackage("..domain..")
            .should().onlyDependOnClassesThat().resideInAnyPackage(
                    "java..",
                    "com.teklifakisi..domain..",
                    "com.teklifakisi.shared.kernel.."
            )
            .as("ARCH-009: Domain katmanı yalnızca JDK, kendi domain paketleri ve shared.kernel kullanabilir");

    @ArchTest
    static final ArchRule is_modulleri_arasinda_dongusel_bagimlilik_olmamali = slices()
            .matching("com.teklifakisi.(*)..")
            .should().beFreeOfCycles()
            .as("ARCH-010: Kök iş modülleri arasında döngüsel bağımlılık bulunamaz");

    @ArchTest
    static final ArchRule internal_paketlere_baska_modullerden_erisilemez = classes()
            .that().resideInAPackage("..internal..")
            .should(onlyBeAccessedFromOwnModule())
            .as("ARCH-011: internal paketindeki sınıflara yalnızca kendi iş modülü erişebilir");

    @ArchTest
    static final ArchRule domain_eventler_java_record_olmali = classes()
            .that().resideInAPackage("..domain..")
            .and().haveSimpleNameEndingWith("Event")
            .should(beImmutableJavaRecord())
            .as("ARCH-012: Tüm Domain Event sınıfları değişmez Java record olarak tanımlanmalıdır");

    /**
     * Özel ArchCondition: Bir sınıfın yalnızca kendi kök modülü içinden erişildiğini doğrular.
     * Örn: com.teklifakisi.talep.internal.X yalnızca com.teklifakisi.talep.* tarafından kullanılabilir.
     */
    private static ArchCondition<JavaClass> onlyBeAccessedFromOwnModule() {
        return new ArchCondition<>("yalnızca kendi iş modülü içinden erişilmek") {
            @Override
            public void check(JavaClass targetClass, ConditionEvents events) {
                String targetModule = extractModuleName(targetClass.getPackageName());
                targetClass.getDirectDependenciesToSelf().forEach(dependency -> {
                    JavaClass originClass = dependency.getOriginClass();
                    String originModule = extractModuleName(originClass.getPackageName());
                    if (!targetModule.equals(originModule)) {
                        String message = String.format(
                                "Modül ihlali: %s (%s modülü), %s modülündeki gizli %s sınıfına erişiyor (%s)",
                                originClass.getName(), originModule, targetModule,
                                targetClass.getName(), dependency.getDescription()
                        );
                        events.add(SimpleConditionEvent.violated(targetClass, message));
                    }
                });
            }
        };
    }

    /**
     * Özel ArchCondition: Sınıfın Java record olduğunu ve mutable alan içermediğini doğrular.
     */
    private static ArchCondition<JavaClass> beImmutableJavaRecord() {
        return new ArchCondition<>("değişmez bir Java record olmak") {
            @Override
            public void check(JavaClass javaClass, ConditionEvents events) {
                if (!javaClass.isRecord()) {
                    events.add(SimpleConditionEvent.violated(
                            javaClass,
                            javaClass.getName() + " bir Java record olmalıdır (Domain Event değişmezliği)"
                    ));
                    return;
                }
                for (JavaField field : javaClass.getFields()) {
                    if (!field.getModifiers().contains(com.tngtech.archunit.core.domain.JavaModifier.FINAL)) {
                        events.add(SimpleConditionEvent.violated(
                                javaClass,
                                javaClass.getName() + "." + field.getName() + " alanı final olmalıdır"
                        ));
                    }
                }
            }
        };
    }

    private static String extractModuleName(String packageName) {
        String prefix = "com.teklifakisi.";
        if (!packageName.startsWith(prefix)) {
            return packageName;
        }
        String remainder = packageName.substring(prefix.length());
        int dotIndex = remainder.indexOf('.');
        return dotIndex > 0 ? remainder.substring(0, dotIndex) : remainder;
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Kuralları çalıştırmak için Maven komutunu yürütüyoruz:

```bash
mvn test -Dtest=DomainPurityAndCyclesTest
```

Bu test paketinin yakaladığı üç kritik gerçek hayat hatasını inceleyelim:

1. **Spring `@Transactional` Sızıntısı:** Bir ajan `Teklif.onayla()` domain metoduna `@Transactional` eklerse `domain_frameworklerden_tamamen_bagimsiz_olmali` anında kırılır ve transaction sınırının `application` katmanındaki Use Case'e taşınması gerektiğini gösterir.
2. **Döngüsel Bağımlılık:** `talep` modülü `teklif`'in bir DTO'sunu, `teklif` de `talep`'in bir servisini kullanırsa `slices().matching("com.teklifakisi.(*)..").should().beFreeOfCycles()` tüm döngü zincirini (`talep -> teklif -> talep`) satır numaralarıyla dökümante eder.
3. **Mutable Domain Event:** Bir geliştirici `TeklifOnaylandiEvent` sınıfını klasik `class` ve `setter` metotlarıyla yazarsa `beImmutableJavaRecord()` özel koşulu bunu reddeder.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste domain katmanını hem kara liste hem de beyaz liste kurallarıyla dış framework'lerden tamamen yalıttık, modüller arası döngüsel bağımlılıkları yasakladık ve TeklifAkışı'na özgü iki özel `ArchCondition` (`onlyBeAccessedFromOwnModule`, `beImmutableJavaRecord`) yazdık.

**Kontrol Listesi:**
- [ ] `..domain..` paketinde Spring, jOOQ, JPA ve Jackson kullanımı yasaklandı.
- [ ] `slices().matching("com.teklifakisi.(*)..").should().beFreeOfCycles()` ile döngüsüzlük garanti altına alındı.
- [ ] `..internal..` paketlerine çapraz modül erişimi özel `ArchCondition` ile engellendi.
- [ ] Domain Event sınıflarının Java `record` olması otomatik kurala bağlandı.

Bir sonraki derste (**Ders 7.4**), Spring Modulith'in `Documenter` API'si ile yaşayan C4/PlantUML mimari diyagramlarını otomatik üretecek ve `@ApplicationModuleTest` ile her modülü saniyeler içinde izole olarak test edeceğiz.
