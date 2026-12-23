# Ders 2.4: Context Mapping, Anti-Corruption Layer (ACL) ve Modül Sözleşmeleri

> **Hedef:** Bounded Context'ler arasındaki Upstream/Downstream ilişkilerini **Context Mapping** desenleriyle (Published Language, Customer-Supplier, Open Host Service, Anti-Corruption Layer) tanımlamak, TeklifAkışı'nın Context Map diyagramını çıkarmak ve dış sistemlerin domain modelimizi kirletmesini önleyen Java 25 ACL ile olay sözleşmelerini uygulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bounded Context sınırlarını çizmek tek başına yeterli değildir; gerçek hayatta bu bağlamlar birbirine veri ve olay aktarmak zorundadır. Eğer bağlamlar arası iletişim kuralsız bırakılırsa, bir modüldeki en küçük alan değişikliği zincirleme biçimde diğer tüm modülleri kırar (Distributed Monolith veya sıkı bağımlı monolit).

DDD'de **Context Mapping**, iki bağlam arasındaki *teknik* ve *organizasyonel* güç dengesini açıkça adlandırır. Genellikle veri veya olay üreten tarafa **Upstream (U)**, bunu tüketen tarafa **Downstream (D)** denir. TeklifAkışı'nda kullanacağımız dört temel Context Mapping deseni şunlardır:

1. **Published Language (PL):** Upstream modül, dış dünyayla paylaştığı olay ve DTO sözleşmelerini kararlı, iyi belgelenmiş ve sürümlenebilir bir dilde yayınlar (`requests::events`, `proposals::events`).
2. **Customer-Supplier (C/S):** Downstream ekip (ör. `proposals`), Upstream ekibin (`requests`) müşterisidir; Upstream değişiklik yaparken Downstream'in sözleşme testlerini kırmama sorumluluğu taşır.
3. **Open Host Service (OHS):** Bir bağlam, birden fazla tüketiciye (ör. `matching` ve `notifications`) standart bir açık protokol/arayüz üzerinden hizmet sunar.
4. **Anti-Corruption Layer (ACL):** Downstream bağlam (ör. `contracts`), dışarıdaki yabancı bir modelin (ör. harici bir ödeme/emanet ağ geçidi veya eski bir ERP sistemi) kendi saf domain modelini kirletmesini engellemek için araya bir çevirmen katman (Translator + Adapter) koyar.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı platformunun tüm bağlamlar arası ilişkilerini aşağıdaki Context Map diyagramında ve sözleşme matrisinde sabitliyoruz:

```text
                       +----------------------+
                       |   requests [CORE]    |
                       |      (U / OHS)       |
                       +----------+-----------+
                                  | Published Language (ServiceRequestPublished)
                   +--------------+--------------+
                   v                             v
        +---------------------+       +---------------------+
        |  matching [CORE]    |  PL   |  proposals [CORE]   |
        |   (D -> U / C-S)    +------>|   (D / C-S -> U)    |
        +---------------------+       +----------+----------+
                                                 | Published Language (ProposalAccepted)
                                                 v
        +---------------------+       +---------------------+       +----------------------+
        |  disputes [SUPP]    |<--PL--+  contracts [SUPP]   +--ACL->| PaymentGateway (EXT) |
        |        (D)          |       |       (D -> U)      |       |   (Stripe/Iyzico)    |
        +----------+----------+       +----------+----------+       +----------------------+
                   |                             |
                   |    Published Language       | Published Language
                   +--------------+--------------+
                                  v
                       +----------------------+
                       | notifications [GEN]  |
                       |         (D)          |
                       +----------------------+
```

### İlişki ve Sözleşme Karar Matrisi

| Upstream (U) | Downstream (D) | Desen | Sözleşme Kanalı | Neden Bu Desen? |
| :--- | :--- | :--- | :--- | :--- |
| `requests` | `matching`, `proposals` | OHS + PL | `ServiceRequestPublished` event | Birden fazla Core modül aynı kararlı olay şemasını dinler |
| `proposals` | `contracts` | Customer-Supplier + PL | `ProposalAccepted` event | `contracts`, `Proposal` nesnesini değil yalnızca mutabık kalınan alanları alır |
| `contracts` | `disputes`, `reputation` | Published Language | `ContractActivated` event | Destekleyici modüller gevşek bağlı (loosely coupled) kalır |
| `PaymentGateway` (Dış) | `contracts` | **Anti-Corruption Layer** | `EscrowPort` + `IyzicoEscrowAclAdapter` | Ödeme sağlayıcının `basketId`, `subMerchantKey` gibi yabancı terimleri domain'e sızmaz |

## 3. Adım Adım Uygulama (TeklifAkışı)

İki kritik senaryoyu gerçek Java 25 kodlarıyla uygulayalım:
1. **`proposals` -> `contracts` Published Language olayı ve `AgreedTerms` çevirisi.**
2. **`contracts` -> Harici Ödeme Sağlayıcı Anti-Corruption Layer (ACL) tasarımı.**

### A. Published Language Olay Sözleşmesi (`proposals::events`)

`proposals` modülü iç Aggregate sınıfını (`Proposal`) asla dışarı vermez; yalnızca sürüm numarası içeren değişmez bir olay kaydı (`record`) yayınlar:

```java
package com.teklifakisi.proposals.events;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.util.UUID;

/**
 * Published Language (v1): proposals bağlamının dış dünyaya sunduğu kararlı olay sözleşmesi.
 */
public record ProposalAcceptedEvent(
        int schemaVersion,
        UUID eventId,
        UUID proposalId,
        UUID requestId,
        UUID customerId,
        UUID providerId,
        BigDecimal agreedAmount,
        String currency,
        LocalDate expectedDeliveryDate,
        String scopeSummary,
        Instant occurredAt
) {
    public static final int CURRENT_VERSION = 1;

    public ProposalAcceptedEvent {
        if (schemaVersion <= 0) {
            throw new IllegalArgumentException("schemaVersion pozitif olmalıdır.");
        }
    }
}
```

`contracts` modülü bu olayı kendi giriş adaptöründe yakalar ve `contracts` bağlamının kendi Ortak Diline (`AgreedTerms`) tercüme eder:

```java
package com.teklifakisi.contracts.application;

import com.teklifakisi.contracts.domain.AgreedTerms;
import com.teklifakisi.proposals.events.ProposalAcceptedEvent;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Component;

@Component
class ProposalAcceptedContractListener {

    private final ActivateContractUseCase activateContractUseCase;

    ProposalAcceptedContractListener(ActivateContractUseCase activateContractUseCase) {
        this.activateContractUseCase = activateContractUseCase;
    }

    @ApplicationModuleListener
    void on(ProposalAcceptedEvent event) {
        // Published Language -> contracts domain modeline çeviri
        AgreedTerms terms = new AgreedTerms(
                event.agreedAmount(),
                event.currency(),
                event.expectedDeliveryDate(),
                event.scopeSummary()
        );

        activateContractUseCase.execute(new ActivateContractCommand(
                event.proposalId(),
                event.customerId(),
                event.providerId(),
                terms
        ));
    }
}
```

### B. Harici Ödeme Sağlayıcı İçin Anti-Corruption Layer (ACL)

`contracts` domain katmanı yalnızca kendi temiz dilinde tanımlı `EscrowReservationPort` arayüzünü bilir. Ödeme sağlayıcının karmaşık JSON/SDK modelleri tamamen `infrastructure.acl` paketinde izole edilir:

```java
package com.teklifakisi.contracts.domain;

import java.math.BigDecimal;
import java.util.UUID;

/**
 * Domain Portu: contracts bağlamı ödeme sağlayıcının adını veya SDK sınıflarını bilmez.
 */
public interface EscrowReservationPort {
    EscrowReceipt reserveFunds(UUID contractId, UUID customerId, BigDecimal amount, String currency);

    record EscrowReceipt(String reservationReference, EscrowStatus status) {}
    enum EscrowStatus { RESERVED, REJECTED, PENDING_REVIEW }
}
```

```java
package com.teklifakisi.contracts.infrastructure.acl;

import com.teklifakisi.contracts.domain.EscrowReservationPort;
import org.springframework.stereotype.Component;

import java.math.BigDecimal;
import java.util.UUID;

/**
 * Anti-Corruption Layer (ACL): Harici ödeme sağlayıcının yabancı veri yapısını
 * TeklifAkışı'nın contracts domain diline çevirir.
 */
@Component
class ExternalPaymentEscrowAclAdapter implements EscrowReservationPort {

    private final ExternalGatewayClient gatewayClient;

    ExternalPaymentEscrowAclAdapter(ExternalGatewayClient gatewayClient) {
        this.gatewayClient = gatewayClient;
    }

    @Override
    public EscrowReceipt reserveFunds(UUID contractId, UUID customerId,
                                      BigDecimal amount, String currency) {
        // Domain -> Harici DTO çevirisi (kuruş bazlı tam sayıya dönüştürme)
        long amountInMinorUnits = amount.movePointRight(2).longValueExact();
        var externalRequest = new ExternalGatewayClient.PreAuthPayload(
                "CON-" + contractId,
                customerId.toString(),
                amountInMinorUnits,
                currency.toUpperCase()
        );

        var externalResponse = gatewayClient.createPreAuthorization(externalRequest);

        // Harici durum kodlarının domain diline güvenli çevirisi
        EscrowStatus domainStatus = switch (externalResponse.gwCode()) {
            case "00_APPROVED" -> EscrowStatus.RESERVED;
            case "10_MANUAL_CHECK" -> EscrowStatus.PENDING_REVIEW;
            default -> EscrowStatus.REJECTED;
        };

        return new EscrowReceipt(externalResponse.transactionToken(), domainStatus);
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

ACL katmanının iki temel sorumluluğu mutlaka test edilmelidir: (1) Çeviri doğruluğu (örneğin TL -> kuruş dönüşümü ve hata kodlarının eşlenmesi), (2) Harici SDK/istemci sınıflarının `domain` paketine asla sızmaması.

```java
package com.teklifakisi.contracts.infrastructure.acl;

import com.teklifakisi.contracts.domain.EscrowReservationPort.EscrowStatus;
import org.junit.jupiter.api.Test;
import java.math.BigDecimal;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

class ExternalPaymentEscrowAclAdapterTest {

    @Test
    void reserveFunds_shouldTranslateAmountToMinorUnitsAndMapApprovedStatus() {
        ExternalGatewayClient gatewayClient = mock(ExternalGatewayClient.class);
        when(gatewayClient.createPreAuthorization(any()))
                .thenReturn(new ExternalGatewayClient.PreAuthResult("TX-9981", "00_APPROVED"));

        var adapter = new ExternalPaymentEscrowAclAdapter(gatewayClient);
        var receipt = adapter.reserveFunds(
                UUID.randomUUID(), UUID.randomUUID(), new BigDecimal("1250.50"), "try");

        assertThat(receipt.reservationReference()).isEqualTo("TX-9981");
        assertThat(receipt.status()).isEqualTo(EscrowStatus.RESERVED);
        verify(gatewayClient).createPreAuthorization(argThat(p ->
                p.minorAmount() == 125050L && "TRY".equals(p.isoCurrency())));
    }
}
```

Ayrıca ArchUnit ile `contracts.domain` paketinin hiçbir zaman `infrastructure.acl` paketine bağımlı olmadığını doğrularız:

```java
noClasses()
        .that().resideInAPackage("..contracts.domain..")
        .should().dependOnClassesThat().resideInAPackage("..infrastructure.acl..")
        .because("Domain katmanı ACL implementasyonlarına değil yalnızca kendi portlarına bağımlı olabilir.")
        .check(importedClasses);
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste Bounded Context'ler arasındaki iletişimi kontrol altına aldık:

- TeklifAkışı'nın tüm Upstream/Downstream ilişkilerini **Context Map** diyagramıyla görünür kıldık.
- Modüller arası iletişimde **Published Language** (`ProposalAcceptedEvent`) kullanarak iç domain modellerini gizledik.
- Harici ödeme ağ geçidi için **Anti-Corruption Layer (ACL)** kurarak yabancı veri modellerinin çekirdek domain'e sızmasını engelledik.

Artık elimizde Event Storming zaman çizelgesi, Ortak Dil sözlüğü, Bounded Context haritası ve Context Map var. Bir sonraki derste (**Ders 2.5**) tüm bu stratejik DDD çıktılarını **Claude Code** yardımıyla her modül için eksiksiz, denetlenmiş `specs/contexts/<modul>/spec.md` spesifikasyonlarına nasıl dönüştüreceğimizi adım adım uygulayacağız.
