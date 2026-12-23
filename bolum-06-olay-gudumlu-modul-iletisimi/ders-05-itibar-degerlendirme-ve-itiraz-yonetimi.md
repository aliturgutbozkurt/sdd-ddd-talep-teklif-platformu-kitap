# Ders 6.5: İtibar, Değerlendirme ve İtiraz Yönetimi (`reputation` & `disputes` Modülleri)

> **Hedef:** Sözleşme tamamlandığında (`ContractCompletedEvent`) doğrulanmış değerlendirme penceresi açmak, manipülasyona dayanıklı Wilson alt sınır skoruyla uzman itibarını hesaplamak ve kanıt bütünlüğü (SHA-256) doğrulanan `Dispute` (itiraz) yaşam döngüsünü inşa etmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir hizmet pazar yerinde güven, platformun en değerli sermayesidir. Ancak basit aritmetik ortalama (`SUM(stars) / COUNT(*)`) kullanan değerlendirme sistemleri iki ölümcül zafiyet taşır:

1. **Küçük Örneklem Yanılgısı:** Tek bir 5 yıldızlı yoruma sahip yeni bir uzman (ortalama 5.00), 120 doğrulanmış değerlendirmede 4.88 ortalamaya sahip deneyimli bir uzmanın üstüne çıkar.
2. **Sahte Yorum ve Geçmiş Manipülasyonu:** Gerçek bir sözleşmeye dayanmayan yorumlar veya eski yüksek puanların arkasında güncel hizmet kalitesindeki düşüşün gizlenmesi platform itibarını aşındırır.

Bu problemleri çözmek için `reputation` ve `disputes` modüllerini iki temel mimari ilke üzerine kuruyoruz:
- **Doğrulanmış Değerlendirme Penceresi (Verified Review Window):** Değerlendirme yalnızca `contracts` modülünden gelen `ContractCompletedEvent` sonrasında, 14 günlük sınırlı bir pencere içinde ve sözleşme başına en fazla bir kez yapılabilir.
- **Wilson Alt Sınır Skoru (Wilson Score Lower Bound):** %95 güven aralığı ($z = 1.96$) kullanarak az sayıda değerlendirmeye sahip profilleri istatistiksel olarak ihtiyatlı puanlar; bu skor aynı zamanda Ders 6.3'teki `matching` motoruna geri beslenir.
- **Kanıt Tabanlı İtiraz (`Dispute`):** Hizmetle ilgili uyuşmazlık çıktığında, tarafların yüklediği kanıtlar (`EvidenceRecord`) SHA-256 özetiyle mühürlenir ve `OPENED` -> `UNDER_REVIEW` -> `RESOLVED_REFUND` / `RESOLVED_RELEASE` durum makinesinde denetlenebilir (*auditable*) biçimde yönetilir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/reputation/uc-05-reputation-and-disputes.md` dosyası her iki modülün kurallarını belirler:

```markdown
# UC-05: Doğrulanmış İtibar Skoru ve İtiraz Yönetimi

## Bölüm A: Değerlendirme ve İtibar (`reputation`)
1. `ContractCompletedEvent` alındığında `ReviewWindow` 14 gün süreyle `OPEN` olarak açılır.
2. Yalnızca ilgili sözleşmenin müşterisi, pencere süresi dolmadan ve sözleşme başına
   en fazla 1 kez (1-5 arası tam sayı puan + opsiyonel yorum) değerlendirme gönderebilir.
3. Puanlar `[0, 1]` aralığına normalize edilir (`(stars - 1) / 4.0`).
   Zaman sönümlemeli (son 180 gün ağırlık 1.0, daha eski 0.6) pozitif toplam üzerinden
   Wilson %95 alt sınır skoru hesaplanır.
4. Güncellenen skor `ProviderReputationUpdatedEvent` ile yayınlanır (`matching` modülü dinler).

## Bölüm B: İtiraz Yaşam Döngüsü (`disputes`)
1. Aktif veya son 7 gün içinde tamamlanmış bir sözleşme için taraflardan biri itiraz açabilir.
2. Durum geçişleri: `OPENED` -> `UNDER_REVIEW` -> (`RESOLVED_REFUND` | `RESOLVED_RELEASE`).
3. Her kanıt kaydı (`EvidenceRecord`) yükleyen aktör, zaman damgası, dosya URI'si ve
   değiştirilemez `sha256Checksum` alanı ile saklanır.
4. Karar verildiğinde `DisputeResolvedEvent` yayınlanır.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Wilson Alt Sınır Skoru Hesaplayıcısı (`WilsonScoreCalculator`)

İstatistiksel güven aralığını saf, yan etkisiz bir alan bileşeninde kodluyoruz:

```java
package com.teklifakisi.reputation.domain;

import org.springframework.stereotype.Component;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;

@Component
public class WilsonScoreCalculator {

    // %95 güven düzeyi için standart normal z-skoru
    private static final double Z = 1.96;
    private static final double Z_SQUARED = Z * Z;
    private static final long RECENT_DAYS = 180;

    public BigDecimal calculate(List<VerifiedReview> reviews, Instant now) {
        if (reviews.isEmpty()) {
            return new BigDecimal("0.5000"); // Soğuk başlangıç (cold-start) nötr tabanı
        }

        double weightedPositive = 0.0;
        double totalWeight = 0.0;
        Instant cutoff = now.minus(RECENT_DAYS, ChronoUnit.DAYS);

        for (VerifiedReview review : reviews) {
            double normalized = (review.rating() - 1.0) / 4.0; // 1..5 -> 0.0..1.0
            double timeWeight = review.submittedAt().isAfter(cutoff) ? 1.0 : 0.6;
            weightedPositive += normalized * timeWeight;
            totalWeight += timeWeight;
        }

        if (totalWeight <= 0.0) {
            return new BigDecimal("0.5000");
        }

        double phat = weightedPositive / totalWeight;
        double denominator = 1.0 + (Z_SQUARED / totalWeight);
        double center = phat + (Z_SQUARED / (2.0 * totalWeight));
        double margin = Z * Math.sqrt(
                (phat * (1.0 - phat) + Z_SQUARED / (4.0 * totalWeight)) / totalWeight);

        double lowerBound = Math.max(0.0, (center - margin) / denominator);
        return BigDecimal.valueOf(lowerBound).setScale(4, RoundingMode.HALF_UP);
    }
}
```

### 3.2. `reputation` Modülü: Pencere Açma ve Değerlendirme Gönderme

```java
package com.teklifakisi.reputation;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

public record ProviderReputationUpdatedEvent(
        UUID providerId,
        BigDecimal wilsonScore,
        int totalVerifiedReviews,
        Instant updatedAt
) {}
```

```java
package com.teklifakisi.reputation.application;

import com.teklifakisi.contracts.ContractCompletedEvent;
import com.teklifakisi.reputation.ProviderReputationUpdatedEvent;
import com.teklifakisi.reputation.domain.*;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.time.Clock;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.UUID;

public record SubmitReviewCommand(
        UUID contractId, UUID actorCustomerId, int rating, String comment) {}

@Service
public class ReputationService {

    private static final long REVIEW_WINDOW_DAYS = 14;

    private final ReviewWindowRepository windowRepository;
    private final VerifiedReviewRepository reviewRepository;
    private final WilsonScoreCalculator calculator;
    private final ApplicationEventPublisher eventPublisher;
    private final Clock clock;

    public ReputationService(
            ReviewWindowRepository windowRepository,
            VerifiedReviewRepository reviewRepository,
            WilsonScoreCalculator calculator,
            ApplicationEventPublisher eventPublisher,
            Clock clock) {
        this.windowRepository = windowRepository;
        this.reviewRepository = reviewRepository;
        this.calculator = calculator;
        this.eventPublisher = eventPublisher;
        this.clock = clock;
    }

    @ApplicationModuleListener
    void on(ContractCompletedEvent event) {
        if (windowRepository.existsByContractId(event.contractId())) {
            return;
        }
        Instant expiresAt = event.completedAt().plus(REVIEW_WINDOW_DAYS, ChronoUnit.DAYS);
        windowRepository.save(ReviewWindow.open(
                event.contractId(), event.customerId(), event.providerId(), expiresAt));
    }

    @Transactional
    public BigDecimal submitReview(SubmitReviewCommand cmd) {
        Instant now = clock.instant();
        ReviewWindow window = windowRepository.findByContractId(cmd.contractId())
                .orElseThrow(() -> new ReviewWindowNotFoundException(cmd.contractId()));

        window.assertCanBeReviewedBy(cmd.actorCustomerId(), now);

        VerifiedReview review = VerifiedReview.create(
                cmd.contractId(), window.providerId(), cmd.actorCustomerId(),
                cmd.rating(), cmd.comment(), now);
        reviewRepository.save(review);

        window.markConsumed(now);
        windowRepository.save(window);

        List<VerifiedReview> allReviews = reviewRepository.findByProviderId(window.providerId());
        BigDecimal newScore = calculator.calculate(allReviews, now);

        eventPublisher.publishEvent(new ProviderReputationUpdatedEvent(
                window.providerId(), newScore, allReviews.size(), now));

        return newScore;
    }
}
```

### 3.3. `disputes` Modülü: İtiraz Aggregate Root ve Kanıt Bütünlüğü

```java
package com.teklifakisi.disputes.domain;

import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.UUID;
import java.util.regex.Pattern;

public class Dispute {

    private static final Pattern SHA256_HEX = Pattern.compile("^[a-fA-F0-9]{64}$");

    private final UUID id;
    private final UUID contractId;
    private final UUID openedByActorId;
    private final String reason;
    private DisputeStatus status;
    private String resolutionNote;
    private final List<EvidenceRecord> evidences = new ArrayList<>();
    private final Instant openedAt;
    private Instant resolvedAt;

    public record EvidenceRecord(
            UUID evidenceId,
            UUID uploadedByActorId,
            String storageUri,
            String sha256Checksum,
            String description,
            Instant uploadedAt
    ) {
        public EvidenceRecord {
            if (sha256Checksum == null || !SHA256_HEX.matcher(sha256Checksum).matches()) {
                throw new IllegalArgumentException("Geçersiz SHA-256 kanıt özeti.");
            }
        }
    }

    private Dispute(UUID id, UUID contractId, UUID openedByActorId,
                    String reason, Instant openedAt) {
        this.id = id;
        this.contractId = contractId;
        this.openedByActorId = openedByActorId;
        this.reason = reason;
        this.status = DisputeStatus.OPENED;
        this.openedAt = openedAt;
    }

    public static Dispute open(UUID contractId, UUID openedByActorId,
                               String reason, Instant now) {
        if (reason == null || reason.trim().length() < 20) {
            throw new IllegalArgumentException("İtiraz gerekçesi en az 20 karakter olmalıdır.");
        }
        return new Dispute(UUID.randomUUID(), contractId, openedByActorId, reason.trim(), now);
    }

    public void attachEvidence(UUID actorId, String storageUri,
                               String sha256Checksum, String description, Instant now) {
        if (status == DisputeStatus.RESOLVED_REFUND || status == DisputeStatus.RESOLVED_RELEASE) {
            throw new IllegalStateException("Kapanmış itiraza yeni kanıt eklenemez.");
        }
        evidences.add(new EvidenceRecord(
                UUID.randomUUID(), actorId, storageUri, sha256Checksum, description, now));
        if (status == DisputeStatus.OPENED) {
            status = DisputeStatus.UNDER_REVIEW;
        }
    }

    public void resolve(DisputeStatus targetStatus, String note, Instant now) {
        if (status != DisputeStatus.OPENED && status != DisputeStatus.UNDER_REVIEW) {
            throw new IllegalStateException("İtiraz zaten sonuçlandırılmış.");
        }
        if (targetStatus != DisputeStatus.RESOLVED_REFUND
                && targetStatus != DisputeStatus.RESOLVED_RELEASE) {
            throw new IllegalArgumentException("Geçersiz çözüm durumu: " + targetStatus);
        }
        this.status = targetStatus;
        this.resolutionNote = note;
        this.resolvedAt = now;
    }

    public UUID id() { return id; }
    public DisputeStatus status() { return status; }
    public List<EvidenceRecord> evidences() { return Collections.unmodifiableList(evidences); }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Wilson skorunun manipülasyona direncini ve `Dispute` kanıt bütünlüğü kurallarını birim ve modül testleriyle doğruluyoruz:

```java
package com.teklifakisi.reputation.domain;

import org.junit.jupiter.api.Test;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import java.util.stream.IntStream;

import static org.assertj.core.api.Assertions.assertThat;

class WilsonScoreCalculatorTest {

    private final WilsonScoreCalculator calculator = new WilsonScoreCalculator();

    @Test
    void manyHighReviewsShouldOutrankSingleFiveStarReview() {
        Instant now = Instant.now();
        UUID providerA = UUID.randomUUID();
        UUID providerB = UUID.randomUUID();

        // Uzman A: 1 adet 5 yıldız
        List<VerifiedReview> singleReview = List.of(
                VerifiedReview.create(UUID.randomUUID(), providerA, UUID.randomUUID(), 5, "Harika", now)
        );

        // Uzman B: 50 adet 5 yıldız, 2 adet 4 yıldız
        List<VerifiedReview> establishedReviews = IntStream.range(0, 52)
                .mapToObj(i -> VerifiedReview.create(
                        UUID.randomUUID(), providerB, UUID.randomUUID(),
                        i < 50 ? 5 : 4, "Doğrulanmış seans", now))
                .toList();

        BigDecimal scoreA = calculator.calculate(singleReview, now);
        BigDecimal scoreB = calculator.calculate(establishedReviews, now);

        // 1 yorumlu profilin Wilson alt sınırı, 52 yorumlu profilin açıkça altında kalır
        assertThat(scoreB).isGreaterThan(scoreA);
        assertThat(scoreA).isLessThan(new BigDecimal("0.40"));
        assertThat(scoreB).isGreaterThan(new BigDecimal("0.88"));
    }
}
```

### Korkuluklar ve KVKK / Denetim Notu
- **Sahiplik ve Kişisel Veri Koruması:** İtiraz kanıt dosyaları nesne depolamada (*object storage*) şifreli saklanır; veritabanında yalnızca erişim kontrollü `storageUri` ve `sha256Checksum` tutulur.
- **Kapanmış İtiraz Değişmezliği:** `RESOLVED_*` durumuna geçen itirazlara sonradan kanıt eklenmesi veya kararın sessizce değiştirilmesi alan modeli tarafından engellenir.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste ve Bölüm 6'nın genelinde elde ettiklerimiz:
- [x] `requests` -> `proposals` -> `matching` -> `notifications` -> `contracts` -> `reputation` -> `disputes` modüllerinin tamamını olay güdümlü, gevşek bağlı ve idempotent biçimde birbirine bağladık.
- [x] Wilson alt sınır skoru ile manipülasyona dayanıklı itibar hesaplamasını ve SHA-256 kanıt bütünlüklü `Dispute` yaşam döngüsünü kurduk.
- [x] Her modülün kendi işlem sınırını koruyarak `Scenario` API ile bağımsız test edilebilirliğini kanıtladık.

Artık tüm çekirdek iş akışları ve olay güdümlü modül iletişimi ayakta. Bir sonraki bölümde (**Bölüm 7**), dış dünyanın bu modüllerle güvenli, sayfalanmış ve sözleşme odaklı konuşacağı **REST API, Okuma Modelleri (CQRS / jOOQ) ve Sunum Katmanı** tasarımına geçeceğiz.
