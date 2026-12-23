# Ders 2.1: Event Storming ile Uçtan Uca Talep-Teklif Yaşam Döngüsü

> **Hedef:** Big Picture ve Process Level Event Storming tekniklerini kullanarak **TeklifAkışı** platformunun uçtan uca talep-teklif yaşam döngüsünü Domain Event'ler, komutlar (Commands), politikalar (Policies) ve sıcak noktalar (Hotspots) üzerinden keşfetmek ve bunu SDD uyumlu bir spesifikasyon artefaktına dönüştürmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Yazılım projelerinin büyük çoğunluğu teknik yetersizlikten değil, iş alanının (domain) yanlış anlaşılmasından başarısız olur. Geleneksel yaklaşımlarda geliştiriciler doğrudan veritabanı tabloları (`requests`, `proposals`, `contracts`) çizerek işe başlar. Bu **veri merkezli (data-centric)** başlangıç, sistemin *zaman içinde nasıl davrandığını* ve *hangi iş kurallarının hangi olayları tetiklediğini* gizler.

Alberto Brandolini tarafından geliştirilen **Event Storming**, iş uzmanları ile yazılım mimarlarını aynı zaman çizelgesi etrafında buluşturan görsel ve hızlı bir keşif tekniğidir. Stratejik Domain-Driven Design (DDD) ile Specification-Driven Development (SDD) birleştiğinde Event Storming iki kritik problemi aynı anda çözer:

1. **Davranışsal Gerçeklik:** Sistemin pasif bir CRUD deposu değil, iş olaylarına tepki veren canlı bir süreç motoru olduğunu ortaya çıkarır.
2. **AI İçin Deterministik Bağlam:** Claude Code gibi bir kodlama ajanına "talep-teklif modülü yaz" demek yerine, zaman çizelgesinde doğrulanmış olayları, komutları ve politikaları verdiğimizde halüsinasyon riski dramatik biçimde düşer.

Event Storming iki kademede uygulanır:
- **Big Picture Event Storming:** Tüm şirketin veya platformun kuş bakışı zaman çizelgesi çıkarılır. Sadece *Domain Event* (geçmiş zamanda ifade edilen iş olayları) ve *Hotspot* (belirsizlikler, riskler, darboğazlar) kartları yerleştirilir.
- **Process Level Event Storming:** Kritik bir iş akışı seçilir; her olayın önüne onu tetikleyen *Command* (komut), aktör (*Actor*), olaydan sonra devreye giren *Policy* (otomasyon kuralı), okuma modeli (*Read Model*) ve dış sistemler eklenir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Simon Martinelli'nin SDD yaklaşımında, beyaz tahtada kalan bir Event Storming çalışması yaşayan bir mühendislik artefaktı değildir. Keşif çıktıları versiyon kontrolüne (`git`) girebilen, hem insanların hem de AI ajanlarının doğrudan okuyabileceği yapısal bir Markdown spesifikasyonuna dönüştürülmelidir.

TeklifAkışı platformunda ana akış şu 6 çekirdek Domain Event etrafında şekillenir:

| Sıra | Domain Event | Tetikleyen Komut | Aktör / Kaynak | Sonraki Politika (Policy) |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `ServiceRequestPublished` | `PublishServiceRequest` | Müşteri (Customer) | Uygun hizmet sağlayıcıları eşleştir (`MatchingPolicy`) |
| 2 | `ProviderMatched` | `MatchProvidersForRequest` | Eşleştirme Motoru | Eşleşen sağlayıcılara davet bildirimi gönder |
| 3 | `ProposalSubmitted` | `SubmitProposal` | Hizmet Sağlayıcı (Provider) | Müşteriye yeni teklif bildirimi gönder |
| 4 | `ProposalAccepted` | `AcceptProposal` | Müşteri (Customer) | Diğer açık teklifleri reddet ve sözleşme taslağı başlat |
| 5 | `ContractActivated` | `ActivateContract` | Sistem / Taraflar | Emanet (Escrow) ödeme rezervasyonunu tetikle |
| 6 | `DisputeOpened` | `OpenDispute` | Müşteri veya Sağlayıcı | Sözleşme ödemesini dondur ve hakem incelemesi başlat |

### Sıcak Noktalar (Hotspots) ve Tasarım Kararları

Event Storming sırasında ekip tarafından kırmızı kartlarla işaretlenen kritik belirsizlikler (Hotspots) şunlardır:

- **Hotspot-01 (Çift Kabul Yarış Durumu):** Müşteri aynı anda iki farklı teklifi kabul etmek için paralel istek gönderirse ne olur? *Karar:* `ServiceRequest` üzerinde tekil kabul değişmezi (invariant) ve iyimser kilitleme (optimistic locking) zorunludur.
- **Hotspot-02 (Süresi Dolmuş Talebe Teklif):** `ServiceRequest` kapanma tarihini geçtiğinde gecikmiş bir `SubmitProposal` komutu gelirse sistem reddetmelidir.
- **Hotspot-03 (Sözleşme Sonrası İtiraz Süresi):** `ContractActivated` olayından sonra taraflar yalnızca aktif veya tamamlanma onay penceresi içindeki sözleşmeler için `DisputeOpened` tetikleyebilir.

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk adım olarak Event Storming çıktımızı SDD deposunda `specs/discovery/event-storming-lifecycle.md` dosyasına kaydediyoruz. Bu dosya, sonraki bölümlerdeki tüm taktiksel DDD ve Java 25 kod üretiminin tek doğruluk kaynağı (Single Source of Truth) olacaktır.

```markdown
# Event Storming Spesifikasyonu: Talep-Teklif Yaşam Döngüsü

## Zaman Çizelgesi (Process Level)

```text
[Customer] -> (PublishServiceRequest) -> [ServiceRequest] => *ServiceRequestPublished*
                                                                    |
                                                        <Policy: MatchingPolicy>
                                                                    v
                                                        (MatchProvidersForRequest)
                                                                    |
                                                             *ProviderMatched*
                                                                    |
[Provider] -> (SubmitProposal)        -> [Proposal]       => *ProposalSubmitted*
                                                                    |
[Customer] -> (AcceptProposal)        -> [Proposal]       => *ProposalAccepted*
                                                                    |
                                                   <Policy: ContractInitiationPolicy>
                                                                    v
                                                            (ActivateContract)
                                                                    |
                                                            *ContractActivated*
                                                                    |
[Party]    -> (OpenDispute)           -> [Dispute]        => *DisputeOpened*
```

## Hotspot Kayıtları
- `HS-01`: Bir talep için en fazla 1 teklif `ACCEPTED` durumuna geçebilir.
- `HS-02`: Bir hizmet sağlayıcı aynı talebe yalnızca 1 aktif teklif verebilir.
- `HS-03`: İtiraz (`DisputeOpened`) açıldığında ilgili sözleşmenin ödeme aktarımı derhal durdurulur.
```

Şimdi bu olayların Java 25 ve Spring Modulith dünyasında nasıl tiplendirileceğinin ilk mimari taslağını `com.teklifakisi` altında oluşturalım. Java 25'in `record` ve `sealed interface` özellikleri, Domain Event hiyerarşisini kapalı ve değişmez (immutable) biçimde ifade etmek için idealdir.

```java
package com.teklifakisi.shared.events;

import java.time.Instant;
import java.util.UUID;

/**
 * TeklifAkışı çekirdek yaşam döngüsündeki tüm iş olaylarının ortak sözleşmesi.
 * Sealed yapı sayesinde yalnızca tanımlı bağlam olayları yayınlanabilir.
 */
public sealed interface LifecycleEvent permits
        ServiceRequestPublished,
        ProviderMatched,
        ProposalSubmitted,
        ProposalAccepted,
        ContractActivated,
        DisputeOpened {

    UUID eventId();
    UUID correlationId();
    Instant occurredAt();
}
```

```java
package com.teklifakisi.shared.events;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

public record ServiceRequestPublished(
        UUID eventId,
        UUID correlationId,
        UUID requestId,
        UUID customerId,
        String categoryCode,
        BigDecimal maxBudgetAmount,
        String currency,
        Instant expiresAt,
        Instant occurredAt
) implements LifecycleEvent {
    public ServiceRequestPublished {
        if (maxBudgetAmount == null || maxBudgetAmount.signum() <= 0) {
            throw new IllegalArgumentException("Maksimum bütçe pozitif olmalıdır.");
        }
    }
}

public record ProviderMatched(
        UUID eventId,
        UUID correlationId,
        UUID requestId,
        UUID providerId,
        double matchScore,
        Instant occurredAt
) implements LifecycleEvent {
    public ProviderMatched {
        if (matchScore < 0.0 || matchScore > 1.0) {
            throw new IllegalArgumentException("Eşleşme skoru 0.0 ile 1.0 arasında olmalıdır.");
        }
    }
}

public record ProposalSubmitted(
        UUID eventId,
        UUID correlationId,
        UUID proposalId,
        UUID requestId,
        UUID providerId,
        BigDecimal offeredAmount,
        String currency,
        Instant occurredAt
) implements LifecycleEvent {}

public record ProposalAccepted(
        UUID eventId,
        UUID correlationId,
        UUID proposalId,
        UUID requestId,
        UUID customerId,
        UUID providerId,
        BigDecimal agreedAmount,
        String currency,
        Instant occurredAt
) implements LifecycleEvent {}

public record ContractActivated(
        UUID eventId,
        UUID correlationId,
        UUID contractId,
        UUID proposalId,
        UUID customerId,
        UUID providerId,
        Instant occurredAt
) implements LifecycleEvent {}

public record DisputeOpened(
        UUID eventId,
        UUID correlationId,
        UUID disputeId,
        UUID contractId,
        UUID openedByPartyId,
        String reasonCode,
        Instant occurredAt
) implements LifecycleEvent {}
```

## 4. Doğrulama, Test ve Korkuluklar

Event Storming aşamasında ürettiğimiz olayların hem zaman çizelgesine sadık kaldığını hem de geçersiz veriyle (örneğin negatif bütçe veya sınır dışı eşleşme skoru) oluşturulamayacağını daha en başta birim testleriyle ve yapısal korkuluklarla doğrulamalıyız.

```java
package com.teklifakisi.shared.events;

import org.junit.jupiter.api.Test;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

import static org.assertj.core.api.Assertions.*;

class LifecycleEventContractTest {

    @Test
    void serviceRequestPublished_shouldRejectNonPositiveBudget() {
        assertThatThrownBy(() -> new ServiceRequestPublished(
                UUID.randomUUID(), UUID.randomUUID(), UUID.randomUUID(),
                UUID.randomUUID(), "HOME_RENOVATION", BigDecimal.ZERO,
                "TRY", Instant.now().plusSeconds(3600), Instant.now()))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("pozitif");
    }

    @Test
    void providerMatched_shouldEnforceNormalizedScoreRange() {
        assertThatThrownBy(() -> new ProviderMatched(
                UUID.randomUUID(), UUID.randomUUID(), UUID.randomUUID(),
                UUID.randomUUID(), 1.25, Instant.now()))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void lifecycleEvent_shouldExposeExhaustiveSwitchForPolicies() {
        LifecycleEvent event = new ContractActivated(
                UUID.randomUUID(), UUID.randomUUID(), UUID.randomUUID(),
                UUID.randomUUID(), UUID.randomUUID(), UUID.randomUUID(), Instant.now());

        String stage = switch (event) {
            case ServiceRequestPublished e -> "REQUEST_OPEN";
            case ProviderMatched e -> "MATCHING_DONE";
            case ProposalSubmitted e -> "PROPOSAL_RECEIVED";
            case ProposalAccepted e -> "PROPOSAL_AWARDED";
            case ContractActivated e -> "CONTRACT_LIVE";
            case DisputeOpened e -> "DISPUTE_HOLD";
        };

        assertThat(stage).isEqualTo("CONTRACT_LIVE");
    }
}
```

Ayrıca SDD sürecinde bir CI korkuluğu olarak `specs/discovery/event-storming-lifecycle.md` içinde tanımlanan her Domain Event adının kod tabanında karşılığı olduğunu basit bir doğrulama betiğiyle kontrol edebiliriz:

```bash
#!/usr/bin/env bash
set -euo pipefail
for event in ServiceRequestPublished ProviderMatched ProposalSubmitted ProposalAccepted ContractActivated DisputeOpened; do
  grep -q "$event" specs/discovery/event-storming-lifecycle.md || { echo "Spec eksik: $event"; exit 1; }
  grep -rq "record $event" src/main/java/com/teklifakisi || { echo "Kod eksik: $event"; exit 1; }
done
echo "Event Storming spec-kod tutarlılığı doğrulandı."
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste TeklifAkışı platformunun kalbini oluşturan talep-teklif yaşam döngüsünü tablolardan değil, iş olaylarından başlayarak modelledik:

- Big Picture ve Process Level Event Storming ile 6 çekirdek Domain Event ve 3 kritik Hotspot belirlendi.
- Zaman çizelgesi `specs/discovery/event-storming-lifecycle.md` dosyasında versiyonlanabilir SDD artefaktına dönüştürüldü.
- Java 25 `sealed interface` ve `record` yapılarıyla olay sözleşmelerinin derleme zamanı güvenliği sağlandı.

Ancak Event Storming sırasında çok önemli bir tehlike ortaya çıkar: İş birimi "Teklif" dediğinde bazen satıcının sunduğu fiyatı, bazen müşterinin kabul edip sözleşmeye bağladığı nihai şartları kastedebilir. Bir sonraki derste (**Ders 2.2**) bu kavramsal karmaşayı **Ortak Dil (Ubiquitous Language)** ve yaşayan sözlük spesifikasyonu ile nasıl ortadan kaldıracağımızı inceleyeceğiz.
