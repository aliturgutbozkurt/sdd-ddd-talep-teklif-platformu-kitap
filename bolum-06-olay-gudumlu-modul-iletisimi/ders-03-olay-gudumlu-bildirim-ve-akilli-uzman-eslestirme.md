# Ders 6.3: Olay Güdümlü Bildirim ve Akıllı Uzman Eşleştirme (`matching` & `notifications` Modülleri)

> **Hedef:** `ServiceRequestPublishedEvent` olayını `@ApplicationModuleListener` ile tüketen `matching` modülünde kategori/bölge/itibar tabanlı aday puanlama motorunu kurmak, `ProviderMatchedEvent` yayınlamak ve `notifications` modülünde idempotent asenkron bildirim akışını gerçekleştirmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir talep-teklif platformunda müşteri talebi yayınladığı anda, ilgili uzmanlara doğru zamanda ve alakasız gürültü yaratmadan ulaşabilmek dönüşüm oranını belirleyen ana faktördür. Bu akışı `PublishServiceRequestUseCase` içine senkron olarak koymak iki ciddi mimari soruna yol açar:

1. **Gecikme ve Kırılganlık:** Eşleştirme sorgusu veya e-posta/push servisi yavaşladığında müşterinin "Talebi Yayınla" isteği zaman aşımına uğrar.
2. **Modül Sınırlarının İhlali:** `requests` modülü uzman profillerini, puanlama katsayılarını ve bildirim kanallarını bilmek zorunda kalır.

Spring Modulith'in **`@ApplicationModuleListener`** anotasyonu bu problemi zarifçe çözer. `@ApplicationModuleListener`, aslında üç Spring davranışının birleşimidir:
- `@Async`: Olayı çağıran iş parçacığından bağımsız arka plan yürütücüsünde işler.
- `@Transactional(propagation = Propagation.REQUIRES_NEW)`: Her dinleyici kendi bağımsız veritabanı işleminde çalışır.
- `@TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)`: Yalnızca `requests` modülünün işlemi başarıyla commit edildikten sonra tetiklenir.

Ayrıca Spring Modulith Event Publication Registry sayesinde, uygulama tam eşleştirme sırasında çökse bile tamamlanmamış olaylar başlangıçta otomatik olarak yeniden işlenir (*at-least-once delivery*).

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/matching/uc-03-smart-provider-matching.md` spesifikasyonu puanlama modelini ve eşik değerlerini netleştirir:

```markdown
# UC-03: Akıllı Uzman Eşleştirme ve Asenkron Bildirim

## Tetikleyici
- `ServiceRequestPublishedEvent` (`requests` modülünden)

## Aday Filtreleme (Hard Constraints)
1. Uzman `VERIFIED` (diploma/lisans doğrulanmış) ve `ACTIVE` durumda olmalıdır.
2. Uzmanın uzmanlık kategorileri talep `categoryCode` değerini içermelidir.
3. Uzman online hizmet vermiyorsa talep `cityCode` ile eşleşmelidir.

## Puanlama Formülü (0.00 - 1.00 arası normalize)
- Kategori Uzmanlık Uyumu (`w = 0.35`): Ana kategori 1.0, yan kategori 0.6
- Bölge Yakınlığı (`w = 0.25`): Aynı ilçe 1.0, aynı il 0.7, online 0.6
- İtibar Skoru (`w = 0.25`): `reputation` modülünden senkronize edilen Wilson skoru (0.0 - 1.0)
- Yanıt Hızı (`w = 0.15`): Medyan ilk teklif süresi < 2 saat ise 1.0, < 12 saat 0.6, aksi 0.3

## Çıktı ve Bildirim Kuralı
- Eşik puan >= 0.55 olan en yüksek puanlı ilk 15 uzman seçilir.
- Her seçilen uzman için `ProviderMatchedEvent` yayınlanır.
- `notifications` modülü aynı `(requestId, providerId, channel)` üçlüsü için
  en fazla 1 bildirim gönderir (idempotent tüketim).
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Puanlama Motoru (`ProviderScoringEngine`)

Saf iş mantığını dış bağımlılıklardan arındırılmış bir alan servisinde (`ProviderScoringEngine`) topluyoruz; böylece puanlama katsayıları birim testlerle milisaniyeler içinde sınanabilir:

```java
package com.teklifakisi.matching.domain;

import org.springframework.stereotype.Component;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.Comparator;
import java.util.List;

@Component
public class ProviderScoringEngine {

    private static final BigDecimal W_CATEGORY = new BigDecimal("0.35");
    private static final BigDecimal W_LOCATION = new BigDecimal("0.25");
    private static final BigDecimal W_REPUTATION = new BigDecimal("0.25");
    private static final BigDecimal W_RESPONSE = new BigDecimal("0.15");
    private static final BigDecimal MIN_MATCH_SCORE = new BigDecimal("0.55");
    private static final int MAX_CANDIDATES = 15;

    public List<ScoredProvider> rankCandidates(
            MatchCriteria criteria, List<ProviderCandidate> candidates) {
        return candidates.stream()
                .map(candidate -> score(criteria, candidate))
                .filter(scored -> scored.totalScore().compareTo(MIN_MATCH_SCORE) >= 0)
                .sorted(Comparator.comparing(ScoredProvider::totalScore).reversed())
                .limit(MAX_CANDIDATES)
                .toList();
    }

    private ScoredProvider score(MatchCriteria criteria, ProviderCandidate candidate) {
        BigDecimal catScore = candidate.primaryCategory().equals(criteria.categoryCode())
                ? BigDecimal.ONE : new BigDecimal("0.60");

        BigDecimal locScore = calculateLocationScore(criteria, candidate);
        BigDecimal repScore = candidate.wilsonReputationScore(); // 0.00 - 1.00
        BigDecimal respScore = calculateResponseScore(candidate.medianResponseMinutes());

        BigDecimal total = catScore.multiply(W_CATEGORY)
                .add(locScore.multiply(W_LOCATION))
                .add(repScore.multiply(W_REPUTATION))
                .add(respScore.multiply(W_RESPONSE))
                .setScale(4, RoundingMode.HALF_UP);

        return new ScoredProvider(candidate.providerId(), total,
                catScore, locScore, repScore, respScore);
    }

    private BigDecimal calculateLocationScore(MatchCriteria c, ProviderCandidate p) {
        if (p.cityCode().equals(c.cityCode()) && p.districtCode().equals(c.districtCode())) {
            return BigDecimal.ONE;
        }
        if (p.cityCode().equals(c.cityCode())) {
            return new BigDecimal("0.70");
        }
        return p.supportsOnline() ? new BigDecimal("0.60") : BigDecimal.ZERO;
    }

    private BigDecimal calculateResponseScore(int medianMinutes) {
        if (medianMinutes <= 120) return BigDecimal.ONE;
        if (medianMinutes <= 720) return new BigDecimal("0.60");
        return new BigDecimal("0.30");
    }
}
```

### 3.2. `matching` Modülü Olay Dinleyicisi ve `ProviderMatchedEvent`

`com.teklifakisi.matching` kök paketinde dışa açık `ProviderMatchedEvent` kaydını ve `MatchingEventListener` bileşenini tanımlıyoruz:

```java
package com.teklifakisi.matching;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

public record ProviderMatchedEvent(
        UUID matchId,
        UUID requestId,
        UUID providerId,
        String categoryCode,
        BigDecimal matchScore,
        Instant matchedAt
) {
}
```

```java
package com.teklifakisi.matching.application;

import com.teklifakisi.matching.ProviderMatchedEvent;
import com.teklifakisi.matching.domain.*;
import com.teklifakisi.requests.ServiceRequestPublishedEvent;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Component;

import java.time.Clock;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

@Component
public class MatchingEventListener {

    private static final Logger log = LoggerFactory.getLogger(MatchingEventListener.class);

    private final ProviderCandidateQuery candidateQuery;
    private final ProviderScoringEngine scoringEngine;
    private final MatchRecordRepository matchRecordRepository;
    private final ApplicationEventPublisher eventPublisher;
    private final Clock clock;

    public MatchingEventListener(
            ProviderCandidateQuery candidateQuery,
            ProviderScoringEngine scoringEngine,
            MatchRecordRepository matchRecordRepository,
            ApplicationEventPublisher eventPublisher,
            Clock clock) {
        this.candidateQuery = candidateQuery;
        this.scoringEngine = scoringEngine;
        this.matchRecordRepository = matchRecordRepository;
        this.eventPublisher = eventPublisher;
        this.clock = clock;
    }

    @ApplicationModuleListener
    void on(ServiceRequestPublishedEvent event) {
        var criteria = new MatchCriteria(
                event.categoryCode(), event.cityCode(), event.districtCode());

        List<ProviderCandidate> candidates = candidateQuery.findEligibleProviders(
                event.categoryCode(), event.cityCode());

        List<ScoredProvider> ranked = scoringEngine.rankCandidates(criteria, candidates);
        Instant now = clock.instant();

        for (ScoredProvider match : ranked) {
            if (matchRecordRepository.existsByRequestIdAndProviderId(
                    event.requestId(), match.providerId())) {
                continue; // At-least-once teslimatta mükerrer eşleştirme koruması
            }
            UUID matchId = UUID.randomUUID();
            matchRecordRepository.save(new MatchRecord(
                    matchId, event.requestId(), match.providerId(), match.totalScore(), now));

            eventPublisher.publishEvent(new ProviderMatchedEvent(
                    matchId, event.requestId(), match.providerId(),
                    event.categoryCode(), match.totalScore(), now));
        }

        log.info("Talep {} için {} uygun uzman eşleştirildi.", event.requestId(), ranked.size());
    }
}
```

### 3.3. `notifications` Modülü: İdempotent Asenkron Bildirim

`notifications` modülü yalnızca `ProviderMatchedEvent` sözleşmesine bağımlıdır; `requests` veya `matching` iç detaylarını bilmez:

```java
package com.teklifakisi.notifications.application;

import com.teklifakisi.matching.ProviderMatchedEvent;
import com.teklifakisi.notifications.domain.NotificationChannel;
import com.teklifakisi.notifications.domain.NotificationDispatcher;
import com.teklifakisi.notifications.domain.NotificationLog;
import com.teklifakisi.notifications.domain.NotificationLogRepository;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Component;

import java.time.Clock;

@Component
public class NotificationEventListener {

    private final NotificationLogRepository logRepository;
    private final NotificationDispatcher dispatcher;
    private final Clock clock;

    public NotificationEventListener(
            NotificationLogRepository logRepository,
            NotificationDispatcher dispatcher,
            Clock clock) {
        this.logRepository = logRepository;
        this.dispatcher = dispatcher;
        this.clock = clock;
    }

    @ApplicationModuleListener
    void on(ProviderMatchedEvent event) {
        String dedupKey = "MATCH:" + event.requestId() + ":" + event.providerId();
        if (logRepository.existsByDeduplicationKey(dedupKey)) {
            return;
        }

        String title = "Yeni Eşleşen Talep (" + event.categoryCode() + ")";
        String body = "Profilinizle %" + event.matchScore().movePointRight(2).intValue()
                + " uyumlu yeni bir hizmet talebi yayınlandı.";

        dispatcher.send(event.providerId(), NotificationChannel.PUSH_AND_EMAIL, title, body);
        logRepository.save(NotificationLog.sent(
                dedupKey, event.providerId(), NotificationChannel.PUSH_AND_EMAIL, clock.instant()));
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

`matching` modülünün olaydan olaya (*event-in, event-out*) davranışını `@ApplicationModuleTest` ve `Scenario` API ile doğruluyoruz:

```java
package com.teklifakisi.matching;

import com.teklifakisi.matching.domain.ProviderCandidate;
import com.teklifakisi.matching.domain.ProviderCandidateQuery;
import com.teklifakisi.requests.ServiceRequestPublishedEvent;
import org.junit.jupiter.api.Test;
import org.springframework.modulith.test.ApplicationModuleTest;
import org.springframework.modulith.test.Scenario;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.when;

@ApplicationModuleTest
class MatchingModuleTest {

    @MockitoBean
    ProviderCandidateQuery candidateQuery;

    @Test
    void shouldRankEligibleProvidersAndPublishMatchedEvents(Scenario scenario) {
        UUID requestId = UUID.randomUUID();
        UUID topProviderId = UUID.randomUUID();
        UUID lowScoreProviderId = UUID.randomUUID();

        when(candidateQuery.findEligibleProviders("PSIKOLOJI_BDT", "34")).thenReturn(List.of(
                new ProviderCandidate(topProviderId, "PSIKOLOJI_BDT", "34", "KADIKOY",
                        true, new BigDecimal("0.92"), 45),
                new ProviderCandidate(lowScoreProviderId, "GENEL", "06", "CANKAYA",
                        false, new BigDecimal("0.20"), 1440)
        ));

        var published = new ServiceRequestPublishedEvent(
                UUID.randomUUID(), requestId, UUID.randomUUID(),
                "PSIKOLOJI_BDT", "34", "KADIKOY",
                new BigDecimal("1500"), new BigDecimal("2500"), "TRY",
                Instant.now().plus(7, ChronoUnit.DAYS), Instant.now());

        scenario.publish(published)
                .andWaitForEventOfType(ProviderMatchedEvent.class)
                .matching(e -> e.providerId().equals(topProviderId))
                .toArriveAndVerify(ev -> {
                    assertThat(ev.matchScore()).isGreaterThan(new BigDecimal("0.90"));
                    assertThat(ev.requestId()).isEqualTo(requestId);
                });
    }
}
```

### Korkuluklar
- **Döngüsel Bağımlılık Yasağı:** `ApplicationModules.of(TeklifAkisiApplication.class).verify()` testi, `notifications` -> `matching` -> `requests` yönlü bağımlılık grafiğinde döngü olmamasını garanti eder.
- **Dead-Letter ve Yeniden Deneme:** `spring.modulith.events.republish-outstanding-events-on-restart=true` ayarı ile bildirim sağlayıcısı geçici hata verdiğinde olay kaybolmaz.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste elde ettiklerimiz:
- [x] `ProviderScoringEngine` ile ağırlıklı kategori, bölge, itibar ve yanıt hızı puanlamasını kurduk.
- [x] `@ApplicationModuleListener` ile `requests` -> `matching` -> `notifications` olay zincirini gevşek bağlı ve idempotent hale getirdik.
- [x] `Scenario` API ile olaydan olaya eşleştirme doğrulamasını yazdık.

Uzmanlar bildirimleri aldı, tekliflerini sundu ve müşteri en uygun teklifi seçmeye hazır. Bir sonraki derste (**Ders 6.4**), teklif kabul edildiğinde birden fazla modülü koordine eden idempotent **Saga / Process Manager** ve telafi (*compensation*) akışını tasarlayacağız.
