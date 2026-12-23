# Ders 8.5: Claude Code ile TLA+ Spesifikasyonu Yazma, Karşı-Örnek (Counterexample) Okuma ve Java Koduna Yansıtma

> **Hedef:** Claude Code'u bir biçimsel doğrulama eş-mühendisi (co-engineer) olarak kullanarak SDD Markdown spesifikasyonundan TLA+ modeli üretmek, TLC karşı-örnek (counterexample) çıktılarını analiz ettirip tasarım kusurlarını gidermek ve doğrulanmış TLA+ eylemlerini Java 25 + jOOQ üretim koduna birebir yansıtmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Biçimsel yöntemlerin yıllarca endüstride yaygınlaşamamasının en büyük sebebi *öğrenme eğrisi ve yazım maliyetiydi*. Ancak büyük dil modelleri (LLM) ve özellikle araç çalıştırabilen (tool-use) ajanlar (**Claude Code**) bu denklemi kökten değiştirdi:

- **LLM'lerin Zayıf Yönü:** Olasılıksal metin üretirler; karmaşık eşzamanlılık senaryolarında "bence bu thread-safe" diyerek halüsinasyon görebilirler.
- **TLC'nin Güçlü Yönü:** Deterministiktir, halüsinasyon görmez; tüm durum uzayını matematiksel olarak tarar ve tek bir ihlal varsa kesin kanıt (counterexample) üretir.
- **Sinerji (Neuro-Symbolic Engineering):** Claude Code spesifikasyonu TLA+'a çevirir, `tlc2.TLC` komutunu bizzat terminalde çalıştırır, çıkan karşı-örneği okur, tasarım hatasını düzeltir ve ancak TLC `No error has been found` dedikten sonra Java 25 kodunu yazar.

Bu döngüde Claude Code yalnızca "kod üreten bir asistan" değil, **biçimsel korkuluklar (Formal Harness)** içinde çalışan disiplinli bir sistem mühendisine dönüşür.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Claude Code'a vereceğimiz SDD + TLA+ çalışma protokolünü net bir prompt ve harness akışıyla tanımlayalım.

### Adım 1: Claude Code'a SDD'den TLA+ Ürettirme Promptu

```markdown
@specs/proposals/award-proposal.md dosyasını oku.

Görev:
1. Bu spesifikasyondaki INV-AWARD-01, INV-AWARD-02 ve INV-AWARD-03
   değişmezlerini kapsayan `formal/tla/ProposalAwarding.tla` ve `.cfg`
   dosyalarını yaz.
2. En az 2 eşzamanlı kabul isteği + 1 eşzamanlı talep iptal (CancelRequest)
   eylemini modele dahil et.
3. Terminalde `java -cp "$HOME/.tla/tla2tools.jar" tlc2.TLC` komutunu çalıştır.
4. Eğer TLC bir karşı-örnek (counterexample) üretirse:
   - Hata izini adım adım Türkçe analiz et,
   - Kök nedeni raporla,
   - Tasarımı (TLA+ modelini) düzelt ve 0 hata alana kadar tekrar doğrula.
5. TLC 0 hata vermeden `src/main/java` altında hiçbir dosya değiştirme.
```

### Adım 2: TLC Karşı-Örneğini (Error Trace) Okuma Sanatı

Yukarıdaki promptta **eşzamanlı talep iptali (`CancelRequest`)** eklendiğinde, ilk taslakta şu sinsi yarış durumu ortaya çıkar: Müşteri bir sekmede talebi iptal ederken başka bir sekmede (veya eşzamanlı API çağrısıyla) teklifi kabul eder. Eğer `CancelRequest` versiyon numarasını artırmadan `status = 'CANCELLED'` yaparsa, TLC şu karşı-örneği üretir:

```text
Error: Invariant NoAcceptedProposalOnCancelledRequest is violated.
State 1: requestStatus = "OPEN", requestVersion = 1
State 2: <ReadAndCheck("P1")> seenVersion["P1"] = 1
State 3: <CancelRequestWithoutVersionBump>
         requestStatus = "CANCELLED", requestVersion = 1   <-- VERSİYON ARTMADI!
State 4: <CommitWithCAS("P1")>
         seenVersion["P1"] = requestVersion (1 = 1) olduğu için
         eğer status = "OPEN" kontrolü yoksa teklif ACCEPTED olur!
```

Claude Code bu 4 satırlık izi okuduğunda kök nedeni anında teşhis eder:
1. `CancelRequest` de `requestVersion` değerini artırmalı (`version = version + 1`),
2. `CommitWithCAS` hem `requestVersion = seenVersion[p]` hem de `requestStatus = "OPEN"` koşulunu **tek atomik adımda** doğrulamalıdır.

## 3. Adım Adım Uygulama (TeklifAkışı)

TLC tüm değişmezleri (`AtMostOneAccepted`, `NoAcceptedProposalOnCancelledRequest`, `AwardedConsistent`) **0 hata** ile onayladıktan sonra, Claude Code doğrulanmış TLA+ eylemlerini Java 25 `AwardProposalUseCase` sınıfına **birebir eşleme tablosu** ile yansıtır:

| TLA+ Eylemi / Değişmezi | Java 25 + PostgreSQL Karşılığı |
| :--- | :--- |
| `ReadAndCheck(p)` | `SELECT status, version FROM service_requests WHERE id = ?` |
| `CommitWithCAS(p)` | `UPDATE service_requests SET status='AWARDED', version=version+1 WHERE id=? AND status='OPEN' AND version=?` |
| `workerPc' = "CONFLICT"` | `updatedRows == 0` → `throw new ConcurrentAwardConflictException(...)` (HTTP 409) |
| `AwardAndEnqueueOutbox` | Aynı `@Transactional` içinde `ApplicationEventPublisher.publishEvent(ProposalAwardedEvent)` |

Doğrulanmış `AwardProposalUseCase.java` implementasyonu (`com.teklifakisi.proposals.application`):

```java
package com.teklifakisi.proposals.application;

import com.teklifakisi.proposals.ProposalAwardedEvent;
import org.jooq.DSLContext;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.math.BigDecimal;
import java.util.UUID;

import static com.teklifakisi.jooq.Tables.PROPOSALS;
import static com.teklifakisi.jooq.Tables.SERVICE_REQUESTS;

@Service
public class AwardProposalUseCase {

    private final DSLContext dsl;
    private final ApplicationEventPublisher events;

    public AwardProposalUseCase(DSLContext dsl, ApplicationEventPublisher events) {
        this.dsl = dsl;
        this.events = events;
    }

    /**
     * Biçimsel Model Referansı: formal/tla/ProposalAwarding.tla (CommitWithCAS)
     * ve formal/tla/OutboxDelivery.tla (AwardAndEnqueueOutbox).
     */
    @Transactional
    public void execute(UUID requestId, UUID proposalId, long expectedVersion) {
        // 1. TLA+ CommitWithCAS: Atomik durum + versiyon kontrolü (CAS)
        int updatedRequests = dsl.update(SERVICE_REQUESTS)
                .set(SERVICE_REQUESTS.STATUS, "AWARDED")
                .set(SERVICE_REQUESTS.VERSION, SERVICE_REQUESTS.VERSION.plus(1))
                .where(SERVICE_REQUESTS.ID.eq(requestId))
                .and(SERVICE_REQUESTS.STATUS.eq("OPEN"))
                .and(SERVICE_REQUESTS.VERSION.eq(expectedVersion))
                .execute();

        if (updatedRequests == 0) {
            // TLA+ workerPc' = "CONFLICT"
            throw new ConcurrentAwardConflictException(requestId, expectedVersion);
        }

        // 2. Teklifi ACCEPTED olarak işaretle ve tutarı al
        BigDecimal agreedAmount = dsl.update(PROPOSALS)
                .set(PROPOSALS.STATUS, "ACCEPTED")
                .where(PROPOSALS.ID.eq(proposalId))
                .and(PROPOSALS.REQUEST_ID.eq(requestId))
                .and(PROPOSALS.STATUS.eq("SUBMITTED"))
                .returningResult(PROPOSALS.AMOUNT)
                .fetchOptional()
                .map(r -> r.value1())
                .orElseThrow(() -> new IllegalStateException(
                        "Teklif kabul edilebilir durumda değil: " + proposalId));

        // 3. TLA+ AwardAndEnqueueOutbox: Aynı ACID transaction içinde Outbox'a yaz
        events.publishEvent(new ProposalAwardedEvent(requestId, proposalId, agreedAmount));
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

TLA+ modelinin Java kodunda gerçekten korunduğunu kanıtlamak için, TLC'nin bulduğu 2 eşzamanlı iş parçacığı senaryosunu gerçek PostgreSQL (Testcontainers) üzerinde `CyclicBarrier` ile koşturan bir **eşzamanlılık doğrulama testi** yazarız:

```java
package com.teklifakisi.proposals.application;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import java.util.UUID;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;

@SpringBootTest
class AwardProposalConcurrencyIT {

    @Autowired
    AwardProposalUseCase awardProposalUseCase;

    @Test
    void concurrentDoubleAcceptAllowsAtMostOneWinner() throws Exception {
        // Test verisi: OPEN ve version = 1 olan talep + 2 teklif (P1, P2)
        UUID requestId = seedOpenRequestWithVersion(1L);
        UUID proposalA = seedSubmittedProposal(requestId);
        UUID proposalB = seedSubmittedProposal(requestId);

        var barrier = new CyclicBarrier(2);
        var successCount = new AtomicInteger();
        var conflictCount = new AtomicInteger();

        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            Runnable taskA = () -> attemptAward(barrier, requestId, proposalA, 1L, successCount, conflictCount);
            Runnable taskB = () -> attemptAward(barrier, requestId, proposalB, 1L, successCount, conflictCount);

            var f1 = executor.submit(taskA);
            var f2 = executor.submit(taskB);
            f1.get();
            f2.get();
        }

        // TLA+ AtMostOneAccepted değişmezinin gerçek PostgreSQL doğrulaması
        assertThat(successCount.get()).isEqualTo(1);
        assertThat(conflictCount.get()).isEqualTo(1);
    }

    private void attemptAward(
            CyclicBarrier barrier, UUID reqId, UUID propId, long version,
            AtomicInteger successes, AtomicInteger conflicts) {
        try {
            barrier.await(); // İki Virtual Thread'i tam aynı milisaniyede serbest bırak
            awardProposalUseCase.execute(reqId, propId, version);
            successes.incrementAndGet();
        } catch (ConcurrentAwardConflictException ex) {
            conflicts.incrementAndGet();
        } catch (Exception ex) {
            throw new RuntimeException(ex);
        }
    }
}
```

### CI / Harness Korkuluk Özeti

1. `scripts/verify-formal.sh` CI aşamasında `RequestLifecycle.tla`, `ProposalAwarding.tla` ve `OutboxDelivery.tla` dosyalarını TLC ile doğrular.
2. `AwardProposalConcurrencyIT` gerçek PostgreSQL üzerinde `AtMostOneAccepted` değişmezini Virtual Threads ile sınar.
3. `CLAUDE.md` içindeki kural, ajanların TLA+ doğrulaması geçmeden bu sınıflarda kilit veya durum makinesi değişikliği yapmasını engeller.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bölüm 8 boyunca TeklifAkışı'nın dağıtık durum ve eşzamanlılık güvenliğini biçimsel yöntemlerle zırhladık:
- [x] Birim testlerinin eşzamanlılık uzayında neden yetersiz kaldığını ve SDD piramidine biçimsel katmanın nasıl eklendiğini kavradık.
- [x] TLA+ temellerini (`Init`, `Next`, `TypeOK`, Safety, Liveness) uyguladık.
- [x] Çifte Kazanan (*Double-Accept*) yarış durumunu TLC ile yakalayıp CAS (`version`) ile çözdük.
- [x] Spring Modulith Outbox + çökme + idempotent tüketici garantilerini TLC ile doğruladık.
- [x] Claude Code'u TLC karşı-örneklerini okuyan ve doğrulanmış eylemleri Java 25 koduna yansıtan bir biçimsel mühendislik döngüsüne bağladık.

**Sonraki Bölüm (Bölüm 9 — Z3 SMT Çözücü ile İş Kuralları, Fiyatlandırma ve Kısıt Doğrulama):** TLA+ ile *zaman içinde değişen eşzamanlı durumları* doğruladık. Peki ya onlarca karmaşık fiyatlandırma, komisyon, KDV ve zaman penceresi iş kuralı birbiriyle çelişiyorsa? Bölüm 9'da **Z3 SMT Solver** kullanarak TeklifAkışı'nın iş kurallarındaki gizli çelişkileri ve uç durumları otomatik olarak keşfedeceğiz.
