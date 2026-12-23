# Ders 2.2: Ortak Dil (Ubiquitous Language) ve Yaşayan Sözlük Spesifikasyonu

> **Hedef:** İş uzmanları, yazılım geliştiriciler ve Claude Code arasında sıfır çeviri kaybı sağlayan bir **Ortak Dil (Ubiquitous Language)** oluşturmak, aynı kelimenin farklı bağlamlardaki anlam ayrımını `specs/domain/ubiquitous-language.md` sözlüğünde sabitlemek ve AI ajanının bu dile sadık kalmasını teknik korkuluklarla garanti altına almak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Eric Evans'ın DDD yaklaşımında **Ortak Dil (Ubiquitous Language)**, yalnızca bir dokümantasyon sözlüğü değildir; iş konuşmalarında, spesifikasyonlarda, sınıf/metot isimlerinde, veritabanı şemalarında ve test adlarında *birebir aynı kavramların* kullanılması disiplinidir.

Bir projede iş analisti "Hizmet Talebi" derken, backend geliştiricisi koda `OrderEntity`, frontend geliştiricisi `JobPost`, veritabanı yöneticisi `tbl_ticket` yazdığında sürekli bir **zihinsel çeviri maliyeti** oluşur. Yapay zeka destekli yazılım geliştirmede bu maliyet çok daha yıkıcıdır: Claude Code veya başka bir LLM, kod tabanında `Offer`, `Bid`, `Quote`, `Proposal` gibi dört farklı terim gördüğünde bağlamı karıştırır, yanlış modüle bağımlılık ekler ve iş kurallarını tutarsız üretir.

Daha da ince bir DDD gerçeği vardır: **Tek bir küresel sözlük (Enterprise-wide Canonical Model) genellikle başarısız olur.** Çünkü aynı Türkçe veya İngilizce kelime farklı iş bağlamlarında farklı anlamlara ve farklı özniteliklere sahiptir. TeklifAkışı platformunda bunun en çarpıcı örneği **"Teklif"** kavramıdır:

- **`proposals` bağlamında "Teklif" (`Proposal`):** Bir hizmet sağlayıcının, açık bir talebe karşılık sunduğu fiyat, teslim süresi ve kapsam önerisidir. Değiştirilebilir, geri çekilebilir, reddedilebilir veya kabul edilebilir.
- **`contracts` bağlamında "Teklif" (`AgreedTerms`):** Kabul edilmiş bir teklifin artık müzakereye kapalı, hukuki ve finansal bağlayıcılığı olan dondurulmuş (snapshot) şartlarıdır. `contracts` modülü "teklif geri çekme" davranışını bilmez; yalnızca mutabık kalınan şartların ifasını takip eder.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Simon Martinelli'nin SDD metodolojisinde Ortak Dil, `specs/domain/ubiquitous-language.md` dosyasında yaşayan bir sözleşme olarak tutulur. Bu dosya iki amaca hizmet eder:

1. **İnsanlar için referans:** Yeni katılan her mühendis ve ürün yöneticisi hangi bağlamda hangi terimin geçerli olduğunu buradan öğrenir.
2. **Claude Code için bağlam enjeksiyonu:** `CLAUDE.md` dosyası, her kod üretimi veya inceleme öncesinde `specs/domain/ubiquitous-language.md` dosyasını bağlayıcı kural olarak okumasını emreder.

### Terim Ayrımı ve Yasaklı Eşanlamlılar (Forbidden Synonyms)

Bir sözlüğü gerçekten güçlü kılan şey yalnızca *ne kullanılacağını* değil, *ne kullanılmayacağını* da açıkça yazmaktır:

| İş Kavramı (TR) | Bağlam (Bounded Context) | Resmi Kod Terimi (EN) | Yasaklı Eşanlamlılar |
| :--- | :--- | :--- | :--- |
| Hizmet Talebi | `requests` | `ServiceRequest` | `Ticket`, `Job`, `Order`, `Lead` |
| Teklif | `proposals` | `Proposal` | `Bid`, `Quote`, `Offer` |
| Kabul Edilmiş Şartlar | `contracts` | `AgreedTerms` | `Proposal`, `Deal`, `OrderTerms` |
| Hizmet Sağlayıcı | `matching` / `proposals` | `Provider` | `Vendor`, `Seller`, `Merchant` |
| Eşleşme Adayı | `matching` | `MatchCandidate` | `Provider`, `RecommendedUser` |
| Uyuşmazlık / İtiraz | `disputes` | `Dispute` | `Complaint`, `Issue`, `Claim` |

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk olarak SDD depomuzda yaşayan sözlük dosyasını oluşturalım: `specs/domain/ubiquitous-language.md`.

```markdown
# TeklifAkışı Ortak Dil Sözlüğü (Ubiquitous Language)

> **Kural:** Bu sözlükteki bağlam bazlı terimler bağlayıcıdır. Kodda, SQL şemalarında,
> REST uç noktalarında ve test isimlerinde "Yasaklı Eşanlamlılar" kullanılamaz.

## 1. `requests` Bağlamı
- **ServiceRequest (Hizmet Talebi):** Müşterinin belirli bir kategori, bütçe üst sınırı ve son geçerlilik tarihiyle yayınladığı ihtiyaç kaydı.
- **BudgetCap (Bütçe Üst Sınırı):** Müşterinin ödemeye razı olduğu maksimum tutar ve para birimi.
- **Publish (Yayınlama):** Taslak durumdaki talebin eşleştirmeye ve teklif toplamaya açılması.

## 2. `proposals` Bağlamı
- **Proposal (Teklif):** Hizmet sağlayıcının yayınlanmış bir `ServiceRequest` için sunduğu fiyatlandırılmış çalışma önerisi.
- **Withdraw (Geri Çekme):** Sağlayıcının henüz kabul edilmemiş teklifini iptal etmesi.
- **Accept (Kabul Etme):** Müşterinin bir teklifi seçerek teklif toplama sürecini sonlandırması.

## 3. `contracts` Bağlamı
- **ServiceContract (Hizmet Sözleşmesi):** Kabul edilen teklif sonrasında müşteri ve sağlayıcı arasında aktifleşen bağlayıcı iş ilişkisi.
- **AgreedTerms (Mutabık Kalınan Şartlar):** `proposals` bağlamındaki tekliften kopyalanarak dondurulmuş fiyat, kapsam ve teslim tarihi değeri (Value Object).
- **Milestone (Aşama):** Sözleşmenin parçalı teslimat ve ödeme birimi.

## 4. `disputes` Bağlamı
- **Dispute (Uyuşmazlık):** Aktif bir `ServiceContract` üzerinde taraflardan birinin başlattığı resmi itiraz kaydı.
- **Resolution (Çözüm Kararı):** Hakem tarafından verilen iade, kısmi ödeme veya serbest bırakma hükmü.
```

Şimdi Claude Code'un her oturumda bu sözlüğe sadık kalması için proje kökündeki `CLAUDE.md` dosyasına ekleyeceğimiz kural bloğunu yazalım:

```markdown
## Ortak Dil (Ubiquitous Language) Zorunluluğu

Kod üretmeden veya refactor etmeden önce `specs/domain/ubiquitous-language.md` dosyasını oku.
1. `proposals` paketinde `Offer`, `Bid`, `Quote` kelimelerini KULLANMA; yalnızca `Proposal` kullan.
2. `contracts` paketinde teklif şartlarını taşırken `Proposal` tipini doğrudan referans etme;
   değişmez `AgreedTerms` Value Object'ini kullan.
3. `requests` paketinde `Order` veya `Ticket` isimlendirmesi yasaktır; `ServiceRequest` kullan.
4. Yeni bir domain terimi icat etmen gerekirse önce `specs/domain/ubiquitous-language.md`
   dosyasını güncellemek için onay iste.
```

Aynı kelimenin iki farklı bağlamda nasıl farklı Java 25 modellerine dönüştüğünü somut olarak görelim. `proposals` bağlamında `Proposal` bir Aggregate Root iken, `contracts` bağlamında `AgreedTerms` salt okunur bir Value Object'tir:

```java
package com.teklifakisi.proposals.domain;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

/**
 * proposals bağlamındaki "Teklif": Yaşam döngüsü olan, geri çekilebilen veya kabul edilebilen Aggregate.
 */
public final class Proposal {

    public enum Status { SUBMITTED, WITHDRAWN, REJECTED, ACCEPTED }

    private final UUID proposalId;
    private final UUID requestId;
    private final UUID providerId;
    private final BigDecimal offeredAmount;
    private final String currency;
    private final int estimatedDays;
    private Status status;
    private final Instant submittedAt;

    public Proposal(UUID proposalId, UUID requestId, UUID providerId,
                    BigDecimal offeredAmount, String currency, int estimatedDays, Instant submittedAt) {
        if (offeredAmount == null || offeredAmount.signum() <= 0) {
            throw new IllegalArgumentException("Teklif tutarı pozitif olmalıdır.");
        }
        if (estimatedDays <= 0) {
            throw new IllegalArgumentException("Tahmini teslim süresi en az 1 gün olmalıdır.");
        }
        this.proposalId = proposalId;
        this.requestId = requestId;
        this.providerId = providerId;
        this.offeredAmount = offeredAmount;
        this.currency = currency;
        this.estimatedDays = estimatedDays;
        this.status = Status.SUBMITTED;
        this.submittedAt = submittedAt;
    }

    public void withdraw() {
        if (this.status != Status.SUBMITTED) {
            throw new IllegalStateException("Yalnızca SUBMITTED durumundaki teklif geri çekilebilir.");
        }
        this.status = Status.WITHDRAWN;
    }

    public void accept() {
        if (this.status != Status.SUBMITTED) {
            throw new IllegalStateException("Yalnızca SUBMITTED durumundaki teklif kabul edilebilir.");
        }
        this.status = Status.ACCEPTED;
    }

    public Status status() { return status; }
}
```

```java
package com.teklifakisi.contracts.domain;

import java.math.BigDecimal;
import java.time.LocalDate;
import java.util.Objects;

/**
 * contracts bağlamındaki "Kabul Edilmiş Teklif Şartları":
 * Değiştirilemez (immutable) bir Value Object. Geri çekme veya müzakere davranışı yoktur.
 */
public record AgreedTerms(
        BigDecimal agreedAmount,
        String currency,
        LocalDate expectedDeliveryDate,
        String scopeSummary
) {
    public AgreedTerms {
        Objects.requireNonNull(agreedAmount, "Mutabık kalınan tutar boş olamaz.");
        Objects.requireNonNull(currency, "Para birimi boş olamaz.");
        Objects.requireNonNull(expectedDeliveryDate, "Teslim tarihi boş olamaz.");
        if (agreedAmount.signum() <= 0) {
            throw new IllegalArgumentException("Mutabık kalınan tutar pozitif olmalıdır.");
        }
        if (scopeSummary == null || scopeSummary.isBlank()) {
            throw new IllegalArgumentException("Kapsam özeti zorunludur.");
        }
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Ortak Dil sadece iyi niyetle korunamaz; özellikle AI ajanları yüksek hızda kod üretirken yasaklı eşanlamlılar kolayca sızabilir. ArchUnit ile derleme/test hattına **Sözlük Korkuluğu (Glossary Guardrail)** ekleyebiliriz:

```java
package com.teklifakisi.architecture;

import com.tngtech.archunit.core.domain.JavaClasses;
import com.tngtech.archunit.core.importer.ClassFileImporter;
import org.junit.jupiter.api.Test;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

class UbiquitousLanguageArchTest {

    private final JavaClasses importedClasses =
            new ClassFileImporter().importPackages("com.teklifakisi");

    @Test
    void proposalsModule_shouldNotUseForbiddenSynonyms() {
        noClasses()
                .that().resideInAPackage("..proposals..")
                .should().haveSimpleNameContaining("Offer")
                .orShould().haveSimpleNameContaining("Bid")
                .orShould().haveSimpleNameContaining("Quote")
                .because("Ortak Dil gereği proposals bağlamında yalnızca 'Proposal' kullanılır.")
                .check(importedClasses);
    }

    @Test
    void contractsModule_shouldNotLeakProposalDomainTerm() {
        noClasses()
                .that().resideInAPackage("..contracts.domain..")
                .should().haveSimpleNameContaining("Proposal")
                .because("contracts bağlamında kabul edilen şartlar 'AgreedTerms' olarak adlandırılır.")
                .check(importedClasses);
    }

    @Test
    void requestsModule_shouldNotUseOrderOrTicketSynonyms() {
        noClasses()
                .that().resideInAPackage("..requests..")
                .should().haveSimpleNameContaining("Order")
                .orShould().haveSimpleNameContaining("Ticket")
                .because("requests bağlamında resmi terim 'ServiceRequest'tir.")
                .check(importedClasses);
    }
}
```

Bu testler CI/CD hattında her commit'te otomatik çalışır. Claude Code yanlışlıkla `BidService` veya `OrderRepository` üretirse build anında kırmızıya döner ve ajan hatayı kendi kendine düzeltir.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste Ortak Dil disiplinini doküman düzeyinden çıkarıp otomatik doğrulanabilir bir mühendislik korkuluğuna dönüştürdük:

- Aynı kelimenin (`Teklif`) `proposals` bağlamında `Proposal`, `contracts` bağlamında `AgreedTerms` olarak ayrışması gerektiğini gördük.
- `specs/domain/ubiquitous-language.md` sözlüğünü oluşturduk ve `CLAUDE.md` ile Claude Code'a bağlayıcı kural olarak verdik.
- ArchUnit testleriyle yasaklı eşanlamlıların kod tabanına sızmasını engelledik.

Ortak Dilin anlam değiştirdiği sınırlar, aslında mimarimizdeki **Sınırlı Bağlamların (Bounded Contexts)** doğal sınırlarıdır. Bir sonraki derste (**Ders 2.3**) TeklifAkışı'nın tüm Bounded Context'lerini belirleyip bunları Core, Supporting ve Generic alt alanlara ayıracağız.
