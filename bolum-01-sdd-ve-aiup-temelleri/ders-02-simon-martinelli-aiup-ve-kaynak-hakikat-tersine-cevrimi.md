# Ders 1.2: AI Unified Process (AIUP) ve Kaynak Hakikatin Tersine Çevrilmesi

> **Hedef:** Geleneksel "kod tek hakikattir" paradigmasından "spesifikasyon tek hakikattir" (Source-of-Truth Inversion) yaklaşımına geçişi kavramak, Simon Martinelli'nin **AI Unified Process (AIUP)** yaşam döngüsünü öğrenmek ve gözlemlenebilir davranış odaklı Sistem Kullanım Senaryoları (System Use Cases) yazmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Son yirmi yılda çevik (Agile) yazılım geliştirme kültürünün en güçlü sloganlarından biri *"Çalışan yazılım, kapsamlı dokümantasyondan üstündür"* ilkesiydi. Bu ilke, kod yazmanın pahalı, dokümanları güncel tutmanın ise zahmetli olduğu insan-odaklı geliştirme çağında son derece mantıklıydı. Çünkü kodun kendisi tek hakikat kaynağıydı (Single Source of Truth); dokümanlar birkaç sprint sonra eskiyip gerçeği yansıtmaz hale geliyordu.

Ancak yapay zeka destekli geliştirme çağında ekonomi tersine döndü. Artık kod üretmek ucuz ve hızlı; buna karşılık **doğru niyeti, iş kurallarını ve sınır koşullarını netleştirmek** en değerli mühendislik faaliyetidir. Simon Martinelli bu dönüşümü **Kaynak Hakikatin Tersine Çevrilmesi (Source-of-Truth Inversion)** olarak adlandırır:

- **Eski Paradigma:** İnsan fikri kodlar -> Doküman (eğer yazılırsa) koddan türetilir -> Kod tek hakikattir.
- **SDD / AIUP Paradigması:** İnsan spesifikasyonu yazar -> AI spesifikasyondan kodu ve testleri üretir -> Deterministik araçlar doğrular -> **Spesifikasyon tek hakikattir; kod, spesifikasyonun derlenmiş bir projeksiyonudur.**

Bu yeni paradigmayı disiplinli bir mühendislik sürecine oturtmak için **AI Unified Process (AIUP)** dört aşamalı kapalı bir geri bildirim döngüsü (closed feedback loop) tanımlar:

1. **Aşama 1 — Spec Yazımı (Specification Authoring):** İş analisti ve mimar, uygulamanın iç yapısını (sınıf adları, SQL sorguları) değil, dışarıdan **gözlemlenebilir davranışını** Sistem Kullanım Senaryoları (System Use Cases) ve iş kurallarıyla (Invariants) tanımlar.
2. **Aşama 2 — AI Üretimi (AI Generation):** Yapay zeka ajanı (Claude Code), spesifikasyonu ve mimari korkulukları (`CLAUDE.md`) okuyarak önce uygulama planını, ardından domain, uygulama servisi, kalıcılık ve test kodlarını üretir.
3. **Aşama 3 — Deterministik Doğrulama (Deterministic Verification):** Derleyici, JUnit 5, Testcontainers, ArchUnit ve (kritik kurallarda) formal doğrulayıcılar kodu acımasızca sınar. Hata varsa döngü otomatik olarak 2. aşamaya döner.
4. **Aşama 4 — İnsan İncelemesi (Human Review):** Kıdemli mühendis, üretilen kodun sadece çalışmasını değil, spesifikasyona sadakatini, okunabilirliğini ve güvenlik sınırlarını denetler. Eğer kodda değil, iş kuralında bir eksiklik fark edilirse **kod elle yamalanmaz; önce spesifikasyon güncellenir** ve döngü yeniden çalıştırılır.

> **Altın Kural (Spec-First Patching):** Üretimde bir iş kuralı hatası bulduğunuzda doğrudan Java sınıfını düzenleyip geçmek, kaynak hakikati yeniden koda kaydırır ve spesifikasyonu çürütür. AIUP'ta her değişiklik önce `specs/` altındaki ilgili belgeye işlenir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

AIUP'un ilk aşamasında kullanılan en güçlü araç, Alistair Cockburn geleneğinden beslenen ve Simon Martinelli tarafından yapay zeka ajanları için modernize edilen **Sistem Kullanım Senaryoları (System Use Cases)** formatıdır. Bir kullanım senaryosu, kullanıcı arayüzü detaylarını ("mavi butona tıklar") veya veritabanı tablolarını ("`demands` tablosuna insert atar") değil, **aktör ile sistem arasındaki sözleşmeyi** tarif eder.

Aşağıda **TeklifAkışı** platformunda bir uzmanın açık bir talebe teklif sunma davranışını tanımlayan, gözlemlenebilir davranış odaklı mini AIUP spesifikasyonu yer almaktadır:

```markdown
# UC-02: Açık Talebe Teklif Sunma (Özet Spesifikasyon)

- **Birincil Aktör:** Hizmet Sağlayıcı (Uzman)
- **Kapsam:** TeklifAkışı Platformu (`proposal` modülü)
- **Önkoşullar:**
  1. Uzman kimlik doğrulaması yapmış ve profili `VERIFIED` durumundadır.
  2. Hedef talep `OPEN` durumundadır ve son teklif tarihi geçmemiştir.
- **Ana Başarı Akışı (Gözlemlenebilir Davranış):**
  1. Uzman; hedef talep kimliği, teklif tutarı (para birimi ile), tahmini teslim süresi ve açıklama metnini gönderir.
  2. Sistem, uzmanın aynı talep için daha önce geri çekilmemiş bir teklif sunmadığını doğrular (`INV-PROP-01`).
  3. Sistem, teklif tutarının pozitif ve talebin bütçe politikasına uygun olduğunu doğrular (`INV-PROP-02`).
  4. Sistem teklifi `SUBMITTED` durumunda kaydeder ve `ProposalSubmittedEvent` olayını yayınlar.
  5. Sistem oluşturulan teklif kimliğini ve zaman damgasını döner.
- **Alternatif / Hata Akışları:**
  - **2a.** Aynı uzman aynı talebe zaten teklif vermişse sistem `409 Conflict` (`DuplicateProposalException`) döner.
  - **3a.** Tutar `<= 0` ise sistem `400 Bad Request` (`InvalidProposalAmountException`) döner.
```

Bu formatın LLM açısından değeri büyüktür: Belirsizlik sıfıra iner. Hangi girdinin hangi istisnayı ve hangi HTTP/uygulama sonucunu üreteceği baştan belirlenmiştir.

## 3. Adım Adım Uygulama (TeklifAkışı)

AIUP Aşama 2'de yapay zeka ajanı, `UC-02` spesifikasyonunu okuyarak **Use Case (Application Service)** katmanını ve buna eşlik eden değer nesnelerini (Value Objects) üretir. Burada komut (Command) ve sonuç (Result) tipleri Java 25 `record` olarak tasarlanır.

Önce `Money` değer nesnesini ve `SubmitProposalCommand` komutunu tanımlayalım:

```java
package com.teklifakisi.proposal.domain;

import java.math.BigDecimal;
import java.util.Currency;
import java.util.Objects;

public record Money(BigDecimal amount, Currency currency) {

    public Money {
        Objects.requireNonNull(amount, "Tutar null olamaz");
        Objects.requireNonNull(currency, "Para birimi null olamaz");
        if (amount.compareTo(BigDecimal.ZERO) <= 0) {
            throw new InvalidProposalAmountException("Teklif tutarı sıfırdan büyük olmalıdır: " + amount);
        }
    }

    public static Money tryOf(BigDecimal amount) {
        return new Money(amount, Currency.getInstance("TRY"));
    }
}
```

Ardından `UC-02` akışını orkestre eden `SubmitProposalUseCase` sınıfını yazalım. Dikkat edin: Sınıf doğrudan başka bir modülün veritabanına dokunmaz; talep durumunu `DemandReadPort` arayüzü üzerinden sorgular ve domain olayını Spring `ApplicationEventPublisher` ile yayınlar:

```java
package com.teklifakisi.proposal.application;

import com.teklifakisi.proposal.domain.*;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Clock;
import java.time.Instant;
import java.util.UUID;

@Service
public class SubmitProposalUseCase {

    private final ProposalRepository proposalRepository;
    private final DemandReadPort demandReadPort;
    private final ApplicationEventPublisher eventPublisher;
    private final Clock clock;

    public SubmitProposalUseCase(
            ProposalRepository proposalRepository,
            DemandReadPort demandReadPort,
            ApplicationEventPublisher eventPublisher,
            Clock clock) {
        this.proposalRepository = proposalRepository;
        this.demandReadPort = demandReadPort;
        this.eventPublisher = eventPublisher;
        this.clock = clock;
    }

    public record Command(
            UUID demandId,
            UUID providerId,
            Money price,
            int estimatedDays,
            String coverNote) {}

    public record Result(UUID proposalId, Instant submittedAt) {}

    /**
     * AIUP Spec: specs/use-cases/UC-02-teklif-sunma.md
     */
    @Transactional
    public Result execute(Command command) {
        Instant now = clock.instant();

        // Önkoşul: Hedef talep açık ve süresi dolmamış olmalı
        if (!demandReadPort.isOpenAndAcceptingProposals(command.demandId(), now)) {
            throw new DemandNotAcceptingProposalsException(command.demandId());
        }

        // INV-PROP-01: Aynı uzman aynı talebe birden fazla aktif teklif veremez
        if (proposalRepository.existsActiveByDemandAndProvider(command.demandId(), command.providerId())) {
            throw new DuplicateProposalException(command.demandId(), command.providerId());
        }

        UUID proposalId = UUID.randomUUID();
        Proposal proposal = Proposal.submit(
                proposalId,
                command.demandId(),
                command.providerId(),
                command.price(),
                command.estimatedDays(),
                command.coverNote(),
                now
        );

        proposalRepository.save(proposal);
        eventPublisher.publishEvent(new ProposalSubmittedEvent(proposalId, command.demandId(), command.providerId(), now));

        return new Result(proposalId, now);
    }
}
```

Bu kodda AIUP'un izlerini açıkça görebilirsiniz: `Clock` enjeksiyonu sayesinde zaman bağımlı önkoşullar bile tamamen deterministik test edilebilir hale getirilmiştir.

## 4. Doğrulama, Test ve Korkuluklar

AIUP Aşama 3 (Deterministik Doğrulama), spesifikasyondaki her ana ve alternatif akışın otomatik olarak test edilmesini zorunlu kılar. `UC-02` için hem başarı akışını hem de `2a` (çift teklif) hata akışını doğrulayan test senaryosu:

```java
package com.teklifakisi.proposal.application;

import com.teklifakisi.proposal.domain.*;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.context.ApplicationEventPublisher;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

class SubmitProposalUseCaseTest {

    private final ProposalRepository proposalRepository = mock(ProposalRepository.class);
    private final DemandReadPort demandReadPort = mock(DemandReadPort.class);
    private final ApplicationEventPublisher eventPublisher = mock(ApplicationEventPublisher.class);
    private final Clock fixedClock = Clock.fixed(Instant.parse("2026-05-01T12:00:00Z"), ZoneOffset.UTC);

    private final SubmitProposalUseCase useCase =
            new SubmitProposalUseCase(proposalRepository, demandReadPort, eventPublisher, fixedClock);

    @Test
    @DisplayName("UC-02 Ana Akış: Geçerli teklif kaydedilir ve ProposalSubmittedEvent yayınlanır")
    void shouldSubmitProposalSuccessfully() {
        var demandId = UUID.randomUUID();
        var providerId = UUID.randomUUID();
        when(demandReadPort.isOpenAndAcceptingProposals(demandId, fixedClock.instant())).thenReturn(true);
        when(proposalRepository.existsActiveByDemandAndProvider(demandId, providerId)).thenReturn(false);

        var result = useCase.execute(new SubmitProposalUseCase.Command(
                demandId, providerId, Money.tryOf(new BigDecimal("4500.00")), 5, "Kapsamlı çözüm teklifi"
        ));

        assertThat(result.proposalId()).isNotNull();
        assertThat(result.submittedAt()).isEqualTo(fixedClock.instant());
        verify(proposalRepository).save(any(Proposal.class));
        verify(eventPublisher).publishEvent(any(ProposalSubmittedEvent.class));
    }

    @Test
    @DisplayName("UC-02 Akış 2a (INV-PROP-01): Aynı uzman aynı talebe ikinci teklif veremez")
    void shouldRejectDuplicateProposalFromSameProvider() {
        var demandId = UUID.randomUUID();
        var providerId = UUID.randomUUID();
        when(demandReadPort.isOpenAndAcceptingProposals(demandId, fixedClock.instant())).thenReturn(true);
        when(proposalRepository.existsActiveByDemandAndProvider(demandId, providerId)).thenReturn(true);

        var command = new SubmitProposalUseCase.Command(
                demandId, providerId, Money.tryOf(new BigDecimal("4500.00")), 5, "İkinci teklif"
        );

        assertThatThrownBy(() -> useCase.execute(command))
                .isInstanceOf(DuplicateProposalException.class);
        verify(proposalRepository, never()).save(any());
    }
}
```

Ayrıca AIUP Aşama 4 (İnsan İncelemesi) sırasında ekibin kullandığı kısa inceleme kontrol listesi (PR şablonu) şöyledir:
- Değişiklik önce `specs/` altındaki ilgili kullanım senaryosunda tanımlandı mı?
- Üretilen her iş kuralı, `INV-*` kimliğiyle test adına bağlandı mı?
- Modül sınırları (ör. `proposal` -> `demand` doğrudan repository erişimi olmaması) korundu mu?

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste kaynak hakikatin koddan spesifikasyona nasıl tersine çevrildiğini, AIUP'un dört aşamalı kapalı döngüsünü ve gözlemlenebilir davranış odaklı Sistem Kullanım Senaryolarının `SubmitProposalUseCase` örneği üzerinden koda nasıl dönüştüğünü inceledik.

**Kontrol Listesi:**
- [x] Source-of-Truth Inversion (Kaynak Hakikatin Tersine Çevrilmesi) ilkesi benimsendi.
- [x] AIUP'un 4 aşaması (Spec -> AI Üretimi -> Deterministik Doğrulama -> İnsan İncelemesi) tanımlandı.
- [x] `UC-02` için gözlemlenebilir davranış spesifikasyonu ve deterministik Java 25 uygulaması yazıldı.
- [x] Sabit `Clock` ve Mockito ile tekrarlanabilir doğrulama testleri kuruldu.

Bir sonraki ders olan **Ders 1.3**'te, yapay zeka ajanını (Claude Code) bu disipline zorlayacak olan **Harness Mühendisliği** kavramını; gerçek bir `CLAUDE.md` dosyasını, özel yetenekleri (`.claude/skills/`), pre/post tool kancalarını (hooks) ve MCP sunucu entegrasyonlarını kuracağız.
