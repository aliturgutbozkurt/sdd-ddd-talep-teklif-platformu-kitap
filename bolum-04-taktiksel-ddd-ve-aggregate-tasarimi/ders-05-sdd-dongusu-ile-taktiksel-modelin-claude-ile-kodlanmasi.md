# Ders 4.5: SDD Döngüsü ile Taktiksel Modelin Claude Code Tarafından Kodlanması ve İncelenmesi

> **Hedef:** `specs/contexts/proposals/invariants.md` spesifikasyonundan yola çıkarak Claude Code ile disiplinli bir SDD kodlama döngüsü yürütmek, üretilen kodu insan incelemesiyle Anemic Domain Model tuzaklarına karşı denetlemek ve JUnit 5 + AssertJ testleriyle doğrulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Yapay zekâ destekli geliştirme araçları (Claude Code gibi ajanlar) hız konusunda olağanüstüdür; ancak açık bir spesifikasyon ve mimari korkuluklar (Harness) olmadan çalıştırıldıklarında eğitim verilerindeki en yaygın Java alışkanlığına — yani **Anemic Domain Model** (Kansız Alan Modeli) kalıbına — kayma eğilimi gösterirler.

Kansız bir alan modelinde `Proposal` yalnızca getter/setter'lardan oluşan bir veri torbasına dönüşür; tüm `if` kontrolleri `ProposalService` sınıfına yığılır ve `@Entity`, `@Column` gibi JPA anotasyonları doğrudan alan modeline sızar. Simon Martinelli'nin **Spec-Driven Development (SDD)** döngüsü bu sapmayı dört adımlı disiplinli bir akışla önler:

1. **Spesifikasyon Yazımı (Spec):** İş kuralları, değişmezler ve paket sınırları Markdown olarak netleştirilir.
2. **Sınırlı Görevlendirme (Prompting with Context):** Claude Code'a yalnızca ilgili spesifikasyon ve `CLAUDE.md` mimari kuralları referans gösterilerek kod + test üretimi verilir.
3. **İnsan Kod İncelemesi (Adversarial Code Review):** Geliştirici, üretilen kodu taktiksel DDD kontrol listesinden geçirir ve gerekirse düzeltme ister.
4. **Otomatik Doğrulama (Verification):** Derleme, birim testleri (JUnit 5 + AssertJ) ve ArchUnit mimari testleri yeşil yanmadan görev tamamlanmış sayılmaz.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Claude Code'u yönlendireceğimiz tek doğruluk kaynağı `specs/contexts/proposals/invariants.md` dosyasıdır:

```markdown
# Spec: Proposals Context Değişmezleri ve Kodlama Kuralları

## Mimari Kısıtlar (Zorunlu)
- Paket: `com.teklifakisi.proposals.domain`
- Sifir framework bagimliligi: `org.springframework.*` ve `jakarta.persistence.*`
  importlari KESINLIKLE YASAKTIR.
- Tum durumlar Java 25 `sealed interface` + `record` ile modellenir.
- Aggregate koklerinde public `setter` bulunmaz; tum mutasyonlar is dilindeki
  metotlarla yapilir.
- Zaman bagimli metotlar `Instant now` parametresi alir; `Instant.now()` yasaktir.

## Değişmezler
- `INV-PROP-01`: `Shortlisted` teklif revize edilemez.
- `INV-PROP-02`: Maksimum 3 revizyon (toplam 4 `ProposalRevision`).
- `INV-PROP-03`: Net fiyat `minorUnits > 0` olmalidir (komisyonsuz model).
- `INV-PROP-04`: Terminal durumlar (`Accepted`, `Rejected`, `Withdrawn`, `Expired`)
  uzerinde hicbir durum gecisi yapilamaz.
- `INV-PROP-05`: Her basarili durum gecisi ilgili `DomainEvent` kaydini uretir.

## Kabul Kriterleri (Test)
- Her `INV-PROP-*` kurali icin en az bir pozitif ve bir negatif JUnit 5 + AssertJ
  birim testi yazilmalidir.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Claude Code'a Görev Verme (SDD Prompt)

Claude Code oturumunda belirsiz bir *"Teklif modülünü yaz"* komutu yerine spesifikasyona bağlı, ölçülebilir bir görev veriyoruz:

```markdown
@CLAUDE.md ve @specs/contexts/proposals/invariants.md dosyalarini oku.

Gorev:
1. `com.teklifakisi.proposals.domain` paketi altinda `Proposal`, `ProposalStatus`,
   `ProposalRevision` ve ilgili `DomainEvent` kayitlarini spesifikasyona birebir
   uygun olarak uygula.
2. Her `INV-PROP-01` .. `INV-PROP-05` degismezi icin JUnit 5 + AssertJ testlerini
   `ProposalInvariantsTest` sinifinda yaz.
3. Uygulama sonunda `./mvnw test -Dtest=ProposalInvariantsTest` komutunu calistir
   ve sonucu raporla.

Kisit: Spring veya JPA anotasyonu ekleme; `Instant.now()` kullanma.
```

### 3.2. İnsan Kod İncelemesi (Code Review) — Anemic Tuzağını Yakalama

Claude Code ilk çıktıyı ürettiğinde, kıdemli mühendis gözüyle şu **Taktiksel DDD İnceleme Kontrol Listesi** uygulanır:

| Kontrol Kalemi | Kırmızı Bayrak (Red Flag) | Beklenen Doğru Tasarım |
|---|---|---|
| Kapsülleme | `setStatus(...)`, `setPrice(...)` metotları var | `revise(...)`, `shortlist(...)`, `accept(...)` gibi niyet metotları |
| Koleksiyon Koruması | `getRevisions()` doğrudan iç `ArrayList` döndürüyor | `List.copyOf(revisions)` ile değiştirilemez kopya |
| Tip Güvenliği | `enum ProposalStatus` + nullable alanlar (`rejectedReason`) | `sealed interface ProposalStatus` + duruma özel `record` alanları |
| Framework İzolasyonu | `@Entity`, `@Service`, `@Transactional` importları var | Saf Java 25 sınıfları, sıfır framework bağımlılığı |
| Determinizm | `Instant.now()` veya `LocalDateTime.now()` çağrısı var | `Instant now` parametresi enjekte ediliyor |
| Olay Tutarlılığı | Başarısız geçişte olay ekleniyor veya olay temizlenmiyor | Yalnızca başarılı geçişte kayıt, `pullDomainEvents()` ile tüketim |

İnceleme sırasında örneğin `revisions()` metodunun iç listeyi doğrudan döndürdüğünü fark edersek Claude Code'a hedefli bir düzeltme komutu veririz:

```markdown
Code Review Bulgusu:
`Proposal.revisions()` metodu ic `ArrayList` referansini dogrudan donduruyor.
Disaridan `proposal.revisions().clear()` cagrilabilmesi `INV-PROP-02` degismezini
deler. `List.copyOf(revisions)` ile degistirilemez kopya dondur ve bunu dogrulayan
bir birim testi ekle.
```

### 3.3. Kapsamlı Spesifikasyon Doğrulama Testleri

Tüm değişmezleri ve koleksiyon kapsüllemesini doğrulayan JUnit 5 + AssertJ test paketi:

```java
package com.teklifakisi.proposals.domain;

import com.teklifakisi.shared.domain.*;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import java.time.Instant;

import static org.assertj.core.api.Assertions.*;

class ProposalInvariantsTest {

    private final Instant t0 = Instant.parse("2026-06-10T08:00:00Z");

    @Test
    @DisplayName("INV-PROP-03: Sifir veya negatif net fiyatla teklif olusturulamaz")
    void sifir_fiyatli_teklif_reddedilir() {
        assertThatThrownBy(() -> Proposal.submit(
            TenantId.generate(), ServiceRequestId.generate(), ProviderId.generate(),
            Money.ofTry(0), 7, "Gecersiz sifir teklif", t0
        ))
            .isInstanceOf(IllegalArgumentException.class)
            .hasMessageContaining("sifirdan buyuk");
    }

    @Test
    @DisplayName("INV-PROP-04: Kabul edilmis teklif geri cekilemez veya reddedilemez")
    void terminal_durumdaki_teklif_degistirilemez() {
        var proposal = sampleProposal();
        proposal.accept(t0.plusSeconds(600));
        proposal.pullDomainEvents(); // onceki olaylari temizle

        assertThatThrownBy(() -> proposal.withdraw("Vazgectim", t0.plusSeconds(1200)))
            .isInstanceOf(IllegalStateException.class);
        assertThatThrownBy(() -> proposal.reject("Baska tedarikci", t0.plusSeconds(1200)))
            .isInstanceOf(IllegalStateException.class);
        assertThat(proposal.pullDomainEvents()).isEmpty();
    }

    @Test
    @DisplayName("Kapsulleme: Disaridan revizyon listesi degistirilemez")
    void revizyon_listesi_disaridan_mutasyona_kapalidir() {
        var proposal = sampleProposal();

        assertThatThrownBy(() -> proposal.revisions().clear())
            .isInstanceOf(UnsupportedOperationException.class);
    }

    private Proposal sampleProposal() {
        return Proposal.submit(
            TenantId.generate(),
            ServiceRequestId.generate(),
            ProviderId.generate(),
            Money.ofMajor(45_000, Money.TRY),
            10,
            "Komisyonsuz net teklif",
            t0
        );
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

SDD döngüsünün son halkası, testlerin ve mimari korkulukların komut satırından otomatik olarak çalıştırılmasıdır:

```bash
./mvnw test -Dtest="ValueObjectsTest,ServiceRequestTest,ProposalStateMachineTest,AwardingDomainServiceTest,ProposalInvariantsTest"
```

Buna ek olarak **ArchUnit** testimiz, ilerleyen sprintlerde hem insanların hem de yapay zekâ ajanlarının alan modelini kirletmesini kalıcı olarak engeller:

```java
package com.teklifakisi.architecture;

import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchRule;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

@AnalyzeClasses(
    packages = "com.teklifakisi",
    importOptions = ImportOption.DoNotIncludeTests.class
)
class DomainPurityArchTest {

    @ArchTest
    static final ArchRule domain_paketi_framework_bagimliligi_tasimaz = noClasses()
        .that().resideInAPackage("..domain..")
        .should().dependOnClassesThat().resideInAnyPackage(
            "org.springframework..",
            "jakarta.persistence..",
            "org.hibernate.."
        );
}
```

Bu kural CI/CD hattında her commit'te çalışır; herhangi bir geliştirici veya Claude Code `..domain..` paketine `@Entity` ya da `@Service` eklediğinde derleme anında kırılır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bölüm 4 boyunca `TeklifAkışı` platformunun kalbini oluşturan taktiksel DDD modelini sıfır framework bağımlılığıyla inşa ettik:
- **Ders 4.1:** Java 25 `record` tabanlı değişmez Değer Nesneleri (`Money`, `BudgetRange`, `Deadline`, güçlü kimlikler).
- **Ders 4.2:** Küçük Aggregate prensibiyle `ServiceRequest` Aggregate Kökü ve `RequestStatus`.
- **Ders 4.3:** Revizyon tarihçeli, komisyonsuz `Proposal` Aggregate Kökü ve tip güvenli durum makinesi.
- **Ders 4.4:** `BudgetCompatibilitySpec`, `ProposalEligibilityPolicy`, `AwardingDomainService` ve `DomainEvent` sözleşmeleri.
- **Ders 4.5:** SDD döngüsü, Claude Code görevlendirmesi, insan inceleme kontrol listesi ve ArchUnit korkuluğu.

Artık tertemiz, test edilmiş ve iş kurallarını kendi içinde koruyan bir alan modelimiz var. Bir sonraki bölüm olan **Bölüm 5**'te, bu saf alan modelini PostgreSQL veritabanına nasıl kalıcı hale getireceğimizi (Hexagonal/Ports & Adapters, Flyway migration, jOOQ tip güvenli sorgular ve Spring Modulith Event Publication Registry) adım adım ele alacağız.
