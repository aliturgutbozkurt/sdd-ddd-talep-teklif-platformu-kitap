# Ders 1.1: Vibe Coding'den Spec-Driven Development'a (SDD) Geçiş

> **Hedef:** Kurumsal yazılım sistemlerinde "vibe coding" yaklaşımının neden yapısal olarak çöktüğünü anlamak, Simon Martinelli'nin Spec-Driven Development (SDD) felsefesini kavramak ve deterministik olmayan yapay zeka (LLM) çıktılarını deterministik spesifikasyonlarla dizginleyerek **TeklifAkışı** platformunun temellerini atmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Büyük Dil Modellerinin (LLM) yazılım geliştirme süreçlerine dahil olmasıyla birlikte sektörde iki keskin kutup oluştu. İlk kutupta, geliştiricinin doğal dilde anlık komutlar (prompt) vererek kod ürettirdiği, çalışan ilk çıktıyı kabul edip bir sonraki isteme geçtiği **Vibe Coding** (sezgisel/anlık kodlama) yaklaşımı yer alır. Prototip, tek kullanımlık betik veya hafta sonu denemeleri için cazip görünen bu yaklaşım, uzun ömürlü ve iş kuralları yoğun kurumsal sistemlerde kaçınılmaz olarak çöker.

Vibe coding'in kurumsal projelerde çökmesinin dört temel mühendislik sebebi vardır:

1. **Bağlam Kayması (Context Drift):** Sohbet penceresi uzadıkça model, 40 mesaj önce kararlaştırılan iş kurallarını (örneğin bir talebe aynı uzmanın yalnızca tek teklif verebilmesi kuralını) unutur ve yeni eklenen bir özellikte bu kuralı sessizce ihlal eden kod üretir.
2. **Örtük Tasarım Kararları:** Prompt geçmişi sürüm kontrolüne (Git) girmez. Bir sınıfın neden belirli bir kilit mekanizması veya durum makinesi (state machine) kullandığı üç hafta sonra ekip tarafından bilinemez hale gelir.
3. **Deterministik Olmayan Salınım:** Aynı prompt iki farklı oturumda çalıştırıldığında farklı katmanlama, farklı istisna (exception) tipleri ve tutarsız veritabanı şemaları üretilir.
4. **Mimari Erozyon:** LLM, kısa yoldan testi geçmek için modül sınırlarını ihlal eder; örneğin Teklif (Proposal) modülünden doğrudan Talep (Demand) tablosuna yazan sıkı bağlı (tightly coupled) kodlar oluşturur.

Java Champion ve kurumsal yazılım mimarı **Simon Martinelli**, bu krize karşı **Spec-Driven Development (SDD — Spesifikasyon Güdümlü Geliştirme)** yaklaşımını ortaya koymuştur. SDD'nin temel tezi nettir: *Yapay zeka olasılıksal (probabilistic) bir üretim motorudur; bu motoru güvenilir kılmanın tek yolu, girdisini yüksek hassasiyetli spesifikasyonlarla, çıktısını ise deterministik doğrulama kapılarıyla (derleyici, tip sistemi, ArchUnit, entegrasyon testleri, formal doğrulama) çevrelemektir.*

| Boyut | Vibe Coding | Spec-Driven Development (SDD) |
| :--- | :--- | :--- |
| **Hakikat Kaynağı** | Geçici sohbet geçmişi ve dağınık kod | Git'te sürümlenen yapısal Markdown spesifikasyonları |
| **İş Kuralları (Invariants)** | Prompt içinde kaybolur veya unutulur | Açıkça numaralandırılmış, testlerle eşleştirilmiş kurallar |
| **Tekrarlanabilirlik** | Düşük (oturumdan oturuma değişir) | Yüksek (aynı spec + aynı mimari kurallar = tutarlı çıktı) |
| **Doğrulama Yöntemi** | "Ekranda çalışıyor gibi görünüyor" | Derleme, birim/entegrasyon testi, ArchUnit ve spec izlenebilirliği |
| **Bakım Maliyeti** | Üstel olarak artar (teknik borç patlaması) | Kontrollü ve öngörülebilir |

Bu kitap boyunca inşa edeceğimiz **TeklifAkışı**, komisyonsuz çalışan bir **Talep-Teklif Platformudur**. Danışanlar (Talep Sahipleri) ihtiyaçlarını yapısal bir talep olarak yayınlar; hizmet sağlayıcı uzmanlar bu taleplere teklif sunar; taraflar platform üzerinde güvenli biçimde eşleşerek sözleşme sürecini başlatır. Böyle bir sistemde çift teklif kabulü, süresi dolmuş talebe teklif gönderimi veya yetkisiz durum geçişi gibi hatalar doğrudan finansal ve hukuki risk doğurur. Dolayısıyla TeklifAkışı'nı vibe coding ile değil, SDD ve Domain-Driven Design (DDD) disipliniyle inşa edeceğiz.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Vibe coding ile SDD arasındaki farkı somutlaştırmak için **TeklifAkışı** içindeki en temel iş kurallarından birine bakalım: *"Bir talebe gelen tekliflerden yalnızca bir tanesi kabul edilebilir ve teklif kabul edildiğinde talep otomatik olarak KAPANMIŞ (CLOSED) durumuna geçer."*

**Vibe Coding Promptu (Kötü Örnek):**
> "Spring Boot ile bir teklif kabul etme endpoint'i yaz, teklifi kabul etsin ve talebi kapatsın."

Bu belirsiz istem, eşzamanlılık (concurrency) kontrolünü, zaten kapalı bir talebe gelen ikinci kabul isteğini, teklifin gerçekten o talebe ait olup olmadığını ve domain olaylarının (Domain Events) yayınlanmasını tamamen modelin rastgele tercihine bırakır.

**SDD Spesifikasyonu (Doğru Yaklaşım):**
Aşağıdaki kısa spesifikasyon parçası, `specs/use-cases/UC-03-teklif-kabulu.md` dosyasının çekirdek kural bloğudur ve LLM için bağlayıcı bir sözleşme görevi görür:

```markdown
### Kural Seti: Teklif Kabulü (INV-DEMAND-01..03)

- **INV-DEMAND-01 (Tekil Kazanan):** Bir `Demand` (Talep) üzerinde en fazla bir adet `Proposal` (Teklif) `ACCEPTED` durumunda olabilir.
- **INV-DEMAND-02 (Durum Önkoşulu):** Yalnızca `OPEN` durumundaki bir talep için teklif kabul edilebilir. `CLOSED` veya `CANCELLED` durumundaki taleplerde `DemandNotOpenException` fırlatılır.
- **INV-DEMAND-03 (Atomik Geçiş):** Teklif kabul edildiğinde talep durumu aynı işlem (transaction) içinde `CLOSED` olarak güncellenir ve `ProposalAcceptedEvent` yayınlanır.
```

Bu spesifikasyon artık sohbet penceresinde kaybolan bir cümle değildir; Git deposunda yaşayan, kimliği (`INV-DEMAND-01`) olan ve Java 25 kodunda birebir izi sürülebilen bir mühendislik sözleşmesidir.

## 3. Adım Adım Uygulama (TeklifAkışı)

Şimdi bu SDD sözleşmesinin Java 25 ile nasıl deterministik ve derleme zamanında güvenli (compile-time safe) bir domain modeline dönüştüğünü görelim. TeklifAkışı projesinde tüm sınıflar `com.teklifakisi` kök paketi altında modüler monolith yapısında konumlanır.

İlk olarak, talebin yaşam döngüsünü belirsiz `String` alanları yerine Java 25 `sealed interface` ve `record` yapılarıyla modellediğimizde, geçersiz durumları tip sistemi düzeyinde imkansız hale getiririz:

```java
package com.teklifakisi.demand.domain;

import java.time.Instant;
import java.util.UUID;

/**
 * Talep yaşam döngüsü durumları.
 * Spec referansı: INV-DEMAND-01, INV-DEMAND-02, INV-DEMAND-03
 */
public sealed interface DemandStatus
        permits DemandStatus.Open, DemandStatus.Closed, DemandStatus.Cancelled {

    record Open(Instant openedAt) implements DemandStatus {}

    record Closed(UUID acceptedProposalId, Instant closedAt) implements DemandStatus {
        public Closed {
            if (acceptedProposalId == null) {
                throw new IllegalArgumentException("Kapanan talepte kabul edilen teklif ID zorunludur.");
            }
        }
    }

    record Cancelled(String reason, Instant cancelledAt) implements DemandStatus {}
}
```

Şimdi `Demand` Aggregate Root sınıfını, spesifikasyondaki üç değişmezi (invariant) birebir koruyacak şekilde uygulayalım:

```java
package com.teklifakisi.demand.domain;

import java.time.Instant;
import java.util.Objects;
import java.util.UUID;

public final class Demand {

    private final UUID id;
    private final UUID ownerId;
    private final String title;
    private DemandStatus status;
    private long version; // Optimistic locking için sürüm alanı

    public Demand(UUID id, UUID ownerId, String title, Instant createdAt) {
        this.id = Objects.requireNonNull(id, "id null olamaz");
        this.ownerId = Objects.requireNonNull(ownerId, "ownerId null olamaz");
        if (title == null || title.isBlank()) {
            throw new IllegalArgumentException("Talep başlığı boş olamaz.");
        }
        this.title = title;
        this.status = new DemandStatus.Open(Objects.requireNonNull(createdAt));
    }

    /**
     * Spec: INV-DEMAND-01, INV-DEMAND-02, INV-DEMAND-03
     */
    public ProposalAcceptedEvent acceptProposal(UUID proposalId, UUID actingUserId, Instant now) {
        Objects.requireNonNull(proposalId, "proposalId null olamaz");
        if (!this.ownerId.equals(actingUserId)) {
            throw new UnauthorizedDemandActionException(this.id, actingUserId);
        }

        // Pattern matching ile deterministik durum kontrolü (INV-DEMAND-02)
        if (!(this.status instanceof DemandStatus.Open)) {
            throw new DemandNotOpenException(this.id, this.status);
        }

        // Atomik durum geçişi (INV-DEMAND-01 & INV-DEMAND-03)
        this.status = new DemandStatus.Closed(proposalId, now);
        return new ProposalAcceptedEvent(this.id, proposalId, now);
    }

    public UUID id() { return id; }
    public DemandStatus status() { return status; }
    public long version() { return version; }
}
```

Burada dikkat edilmesi gereken üç kritik SDD kazanımı vardır:
- **Sealed Interface Güvenliği:** `DemandStatus.Closed` kaydı, `acceptedProposalId` olmadan oluşturulamaz. Yani "kapalı ama kazanan teklifi olmayan talep" durumu çalışma zamanında bile var olamaz.
- **Spec İzlenebilirliği:** Her iş kuralı, kaynak spesifikasyondaki kimliği (`INV-DEMAND-02`) ile kod yorumlarında ve test adlarında eşleştirilmiştir.
- **Altyapıdan Bağımsızlık:** `Demand` sınıfı Spring veya JPA bağımlılığı içermez; saf Java 25 ile yazıldığı için milisaniyeler içinde doğrulanabilir.

## 4. Doğrulama, Test ve Korkuluklar

SDD'de LLM'in ürettiği kod asla yalnızca gözle okunarak onaylanmaz. Spesifikasyondaki her `INV-*` maddesi, en az bir deterministik birim testiyle doğrulanmalıdır. JUnit 5 kullanarak yukarıdaki üç kuralı doğrulayan test sınıfımız:

```java
package com.teklifakisi.demand.domain;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.time.Instant;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class DemandInvariantTest {

    @Test
    @DisplayName("INV-DEMAND-01 & INV-DEMAND-03: Açık talepte teklif kabulü talebi kapatır ve olay üretir")
    void shouldCloseDemandAndReturnEventWhenProposalAccepted() {
        var ownerId = UUID.randomUUID();
        var proposalId = UUID.randomUUID();
        var now = Instant.parse("2026-05-01T10:00:00Z");
        var demand = new Demand(UUID.randomUUID(), ownerId, "Klinik Randevu Danışmanlığı", now);

        ProposalAcceptedEvent event = demand.acceptProposal(proposalId, ownerId, now.plusSeconds(60));

        assertThat(demand.status()).isInstanceOf(DemandStatus.Closed.class);
        var closed = (DemandStatus.Closed) demand.status();
        assertThat(closed.acceptedProposalId()).isEqualTo(proposalId);
        assertThat(event.proposalId()).isEqualTo(proposalId);
    }

    @Test
    @DisplayName("INV-DEMAND-02: Kapalı talebe ikinci kez teklif kabul edilemez")
    void shouldRejectSecondAcceptanceOnClosedDemand() {
        var ownerId = UUID.randomUUID();
        var now = Instant.parse("2026-05-01T10:00:00Z");
        var demand = new Demand(UUID.randomUUID(), ownerId, "Kurumsal Eğitim Talebi", now);

        demand.acceptProposal(UUID.randomUUID(), ownerId, now.plusSeconds(10));

        assertThatThrownBy(() -> demand.acceptProposal(UUID.randomUUID(), ownerId, now.plusSeconds(20)))
                .isInstanceOf(DemandNotOpenException.class);
    }
}
```

Testleri yerel geliştirme ortamında çalıştırmak için:

```bash
./mvnw test -Dtest=DemandInvariantTest
```

Bu komut sıfır hata ile geçtiğinde, LLM'in ürettiği davranışın spesifikasyonla deterministik olarak örtüştüğünü kanıtlamış oluruz.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste vibe coding'in kurumsal sistemlerde neden bağlam kayması ve mimari erozyon yarattığını inceledik; Simon Martinelli'nin SDD yaklaşımını ve TeklifAkışı projesinin ilk domain invariant'ını Java 25 ile somutlaştırdık.

**Kontrol Listesi:**
- [x] Vibe coding ile SDD arasındaki yapısal farklar netleştirildi.
- [x] TeklifAkışı için ilk spesifikasyon kuralları (`INV-DEMAND-01..03`) tanımlandı.
- [x] Java 25 `sealed interface` ve `record` yapılarıyla geçersiz durumlar engellendi.
- [x] Spec izlenebilirliği olan deterministik JUnit 5 testleri yazıldı.

Bir sonraki ders olan **Ders 1.2**'de, Simon Martinelli'nin **AI Unified Process (AIUP)** metodolojisini ve "kod tek hakikattir" anlayışından "spesifikasyon tek hakikattir" yaklaşımına geçişi (Source-of-Truth Inversion) derinlemesine ele alacağız.
