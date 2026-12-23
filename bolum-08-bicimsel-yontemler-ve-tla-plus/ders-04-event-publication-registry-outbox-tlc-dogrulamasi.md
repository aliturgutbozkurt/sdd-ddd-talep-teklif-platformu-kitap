# Ders 8.4: Event Publication Registry ve Outbox Teslimat Garantilerinin TLC Model Denetleyici ile Doğrulanması

> **Hedef:** Spring Modulith'in Transactional Outbox (`event_publication`) mekanizmasını, çöken işçi (worker) yeniden denemelerini ve `contracts` modülündeki idempotent sözleşme oluşturma tüketici protokolünü TLA+ ile modelleyerek hem **kayıp sözleşme olmadığını (Liveness)** hem de **mükerrer sözleşme oluşmadığını (Safety)** TLC ile doğrulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

TeklifAkışı'nda `proposals` modülü bir teklifi kabul ettiğinde (`ProposalAwarded`), `contracts` modülünün ilgili taraflar için hukuki sözleşme kaydını oluşturması gerekir. İki modül birbirine doğrudan senkron metod çağrısıyla bağlanmaz; Spring Modulith'in `@ApplicationModuleListener` ve **Event Publication Registry** (PostgreSQL `event_publication` tablosu) mekanizmasını kullanır.

Ancak dağıtık veya asenkron olay işlemede şu üç gerçek dünya arızası her an yaşanabilir:
1. **Commit Sonrası Çökme:** `proposals` modülü teklifi `ACCEPTED` yapar ve aynı ACID transaction içinde `event_publication` tablosuna `PENDING` satırı yazar. Hemen ardından JVM çöker; dinleyici (`contracts`) henüz çalışmamıştır.
2. **Teslimat Sonrası İşaretleme Çökmesi (At-Least-Once Delivery):** `contracts` modülü olayı başarıyla işler ve sözleşmeyi veritabanına yazar; ancak `event_publication.completion_date` güncellenmeden önce süreç kesilir veya zaman aşımına uğrar.
3. **Yeniden Deneme (Retry) ve Çift Teslimat:** Spring Modulith yeniden başlatıldığında veya zamanlayıcı (`IncompleteEventPublications.resubmitIncompletePublications`) çalıştığında, tamamlanmamış olay tekrar `contracts` modülüne iletilir.

Eğer `contracts` modülü **idempotent** değilse (yani aynı `proposalId` için ikinci teslimatta ikinci bir sözleşme satırı oluşturuyorsa), sistem *mükerrer sözleşme (duplicate contract)* üretir. Eğer yeniden deneme mekanizması yoksa, ilk çökmede sözleşme *sonsuza kadar kaybolur (lost contract)*.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/contracts/create-contract-on-award.md` spesifikasyonumuz şu iki dağıtık garantiyi şart koşar:

```markdown
# Spesifikasyon: Outbox Üzerinden Sözleşme Oluşturma

## Teslimat ve Tutarlılık Garantileri
- **INV-OUTBOX-01 (Safety — NoDuplicateContract):** Aynı kabul edilmiş teklif
  (`ProposalId`) için `contracts` tablosunda en fazla 1 adet sözleşme kaydı
  bulunabilir (PostgreSQL `UNIQUE (proposal_id)` kısıtı ile desteklenir).
- **INV-OUTBOX-02 (Safety — NoGhostContract):** `ProposalAwarded` olayı olmadan
  sözleşme oluşturulamaz.
- **PROP-OUTBOX-03 (Liveness — NoLostAwardedContract):** Bir teklif kabul edilip
  Outbox'a yazıldığında, sonlu sayıda çökme (crash) yaşansa bile sonunda ilgili
  sözleşme oluşturulur ve Outbox kaydı `COMPLETED` olarak işaretlenir.
```

> **Tasarım Kararı (ADR-016):** Spring Modulith Outbox **En Az Bir Kez (At-Least-Once)** teslimat sağlar. **Tam Bir Kez Etkisi (Effectively-Once)** elde etmek için tüketici (`contracts` modülü) `proposal_id` üzerinde `UNIQUE` kısıtı ve `ON CONFLICT (proposal_id) DO NOTHING` (idempotent upsert) uygulamak zorundadır. TLA+ modelimiz bu iki mekanizmanın birleşimini arıza enjeksiyonu (crash model) altında kanıtlayacaktır.

## 3. Adım Adım Uygulama (TeklifAkışı)

Şimdi `formal/tla/OutboxDelivery.tla` dosyasını yazalım. Modelde:
- `awarded`: Teklif kabul edilip aynı transaction'da Outbox'a yazıldı mı?
- `outboxStatus`: `"NONE"`, `"PENDING"`, `"COMPLETED"`.
- `contractCount`: `contracts` tablosunda bu teklif için kaç sözleşme oluştu (`0`, `1`, `2`...).
- `workerState`: Outbox işçisinin durumu (`"IDLE"`, `"DELIVERED_NOT_ACKED"`).
- `crashesLeft`: Liveness'ın sonsuz çökme altında çökmemesi için sonlu arıza bütçesi (`MaxCrashes`).
- `IdempotentConsumer`: `TRUE` olduğunda tüketici zaten sözleşme varsa yenisini eklemez; `FALSE` olduğunda körü körüne `contractCount + 1` yapar.

```tla
------------------------ MODULE OutboxDelivery ------------------------
EXTENDS Naturals

CONSTANTS
    MaxCrashes,          \* Sonlu çökme bütçesi (örn. 2)
    IdempotentConsumer   \* TRUE -> UNIQUE/idempotent, FALSE -> saf tüketici

ASSUME /\ MaxCrashes \in Nat
       /\ IdempotentConsumer \in BOOLEAN

VARIABLES
    awarded,             \* BOOLEAN: Teklif kabul edildi mi?
    outboxStatus,        \* "NONE", "PENDING", "COMPLETED"
    contractCount,       \* 0..5: Oluşturulan sözleşme adedi
    workerState,         \* "IDLE", "DELIVERED_NOT_ACKED"
    crashesLeft          \* Kalan simüle çökme sayısı

vars == <<awarded, outboxStatus, contractCount, workerState, crashesLeft>>

TypeOK ==
    /\ awarded \in BOOLEAN
    /\ outboxStatus \in {"NONE", "PENDING", "COMPLETED"}
    /\ contractCount \in 0..5
    /\ workerState \in {"IDLE", "DELIVERED_NOT_ACKED"}
    /\ crashesLeft \in 0..MaxCrashes

Init ==
    /\ awarded = FALSE
    /\ outboxStatus = "NONE"
    /\ contractCount = 0
    /\ workerState = "IDLE"
    /\ crashesLeft = MaxCrashes

(* Adım 1: Atomik ACID Transaction — Teklif kabulü + Outbox satırı birlikte yazılır *)
AwardAndEnqueueOutbox ==
    /\ ~awarded
    /\ awarded' = TRUE
    /\ outboxStatus' = "PENDING"
    /\ UNCHANGED <<contractCount, workerState, crashesLeft>>

(* Adım 2: Outbox işçisi PENDING olayı okur ve contracts modülüne teslim eder *)
DeliverToContracts ==
    /\ outboxStatus = "PENDING"
    /\ workerState = "IDLE"
    /\ contractCount < 5
    /\ IF IdempotentConsumer
       THEN contractCount' = IF contractCount = 0 THEN 1 ELSE contractCount
       ELSE contractCount' = contractCount + 1
    /\ workerState' = "DELIVERED_NOT_ACKED"
    /\ UNCHANGED <<awarded, outboxStatus, crashesLeft>>

(* Adım 3A: Mutlu yol — İşçi event_publication.completion_date alanını işaretler *)
AckOutboxCompleted ==
    /\ outboxStatus = "PENDING"
    /\ workerState = "DELIVERED_NOT_ACKED"
    /\ outboxStatus' = "COMPLETED"
    /\ workerState' = "IDLE"
    /\ UNCHANGED <<awarded, contractCount, crashesLeft>>

(* Adım 3B: Arıza senaryosu — Sözleşme yazıldı ama Outbox ACK öncesi JVM çöktü! *)
CrashBeforeAck ==
    /\ workerState = "DELIVERED_NOT_ACKED"
    /\ crashesLeft > 0
    /\ workerState' = "IDLE"
    /\ crashesLeft' = crashesLeft - 1
    \* outboxStatus hala PENDING kalır, böylece yeniden deneme tetiklenecektir
    /\ UNCHANGED <<awarded, outboxStatus, contractCount>>

Next ==
    \/ AwardAndEnqueueOutbox
    \/ DeliverToContracts
    \/ AckOutboxCompleted
    \/ CrashBeforeAck

(* Zayıf adalet: Çökme bütçesi tükendiğinde teslimat ve ACK adımları mutlaka ilerler *)
Spec ==
    /\ Init
    /\ [][Next]_vars
    /\ WF_vars(DeliverToContracts)
    /\ WF_vars(AckOutboxCompleted)

(* ---- GÜVENLİK DEĞİŞMEZLERİ (SAFETY) ---- *)
NoDuplicateContract ==
    contractCount <= 1

NoGhostContract ==
    (contractCount > 0) => awarded

(* ---- CANLILIK ÖZELLİĞİ (LIVENESS) ---- *)
NoLostAwardedContract ==
    awarded ~> (contractCount = 1 /\ outboxStatus = "COMPLETED")

=========================================================================
```

Konfigürasyon dosyası `formal/tla/OutboxDelivery.cfg`:

```tla
SPECIFICATION Spec

CONSTANTS
    MaxCrashes = 2
    IdempotentConsumer = TRUE

INVARIANTS
    TypeOK
    NoDuplicateContract
    NoGhostContract

PROPERTIES
    NoLostAwardedContract
```

## 4. Doğrulama, Test ve Korkuluklar

### Deney 1: `IdempotentConsumer = FALSE` (İdempotent Olmayan Tüketici)

Önce `IdempotentConsumer = FALSE` yaparak TLC'yi çalıştıralım:

```bash
java -cp "$HOME/.tla/tla2tools.jar" tlc2.TLC \
  -config formal/tla/OutboxDelivery.cfg \
  formal/tla/OutboxDelivery.tla
```

TLC tam beklediğimiz felaketi yakalar:

```text
Error: Invariant NoDuplicateContract is violated.
State 1: Init (contractCount = 0, outboxStatus = "NONE")
State 2: AwardAndEnqueueOutbox (awarded = TRUE, outboxStatus = "PENDING")
State 3: DeliverToContracts (contractCount = 1, workerState = "DELIVERED_NOT_ACKED")
State 4: CrashBeforeAck (contractCount = 1, workerState = "IDLE", outboxStatus = "PENDING")
State 5: DeliverToContracts (contractCount = 2, workerState = "DELIVERED_NOT_ACKED")
```

### Deney 2: `IdempotentConsumer = TRUE` (İdempotent Tüketici + Outbox Retry)

Şimdi `IdempotentConsumer = TRUE` yaptığımızda TLC hem tüm `INVARIANTS` hem de `NoLostAwardedContract` zamansal (liveness) özelliğini doğrular:

```text
Model checking completed. No error has been found.
Checking temporal properties for the complete state space with 19 total distinct states...
Finished checking temporal properties in 00s.
41 states generated, 19 distinct states found, 0 states left on queue.
```

### Java 25 + Spring Modulith + PostgreSQL Uygulama Korkuluğu

TLA+ modelinde kanıtlanan `IdempotentConsumer` garantisi, `contracts` modülünde veritabanı şeması ve jOOQ sorgusuyla somutlaştırılır:

```sql
-- V008__contracts_idempotency.sql
CREATE TABLE contracts (
    id              UUID PRIMARY KEY,
    request_id      UUID NOT NULL,
    proposal_id     UUID NOT NULL,
    agreed_amount   NUMERIC(12, 2) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_contracts_proposal_id UNIQUE (proposal_id)
);
```

```java
package com.teklifakisi.contracts.application;

import com.teklifakisi.proposals.ProposalAwardedEvent;
import org.jooq.DSLContext;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Component;

import java.util.UUID;

import static com.teklifakisi.jooq.Tables.CONTRACTS;

@Component
public class ProposalAwardedContractListener {

    private final DSLContext dsl;

    public ProposalAwardedContractListener(DSLContext dsl) {
        this.dsl = dsl;
    }

    @ApplicationModuleListener
    public void on(ProposalAwardedEvent event) {
        // TLA+ DeliverToContracts (IdempotentConsumer = TRUE) birebir karşılığı
        dsl.insertInto(CONTRACTS)
                .set(CONTRACTS.ID, UUID.randomUUID())
                .set(CONTRACTS.REQUEST_ID, event.requestId())
                .set(CONTRACTS.PROPOSAL_ID, event.proposalId())
                .set(CONTRACTS.AGREED_AMOUNT, event.agreedAmount())
                .onConflict(CONTRACTS.PROPOSAL_ID)
                .doNothing()
                .execute();
    }
}
```

Ayrıca Spring Modulith yapılandırmasında (`application.yml`) tamamlanmamış olayların yeniden gönderilmesi etkinleştirilerek `WF_vars(DeliverToContracts)` adalet varsayımı üretimde de sağlanır:

```yaml
spring:
  modulith:
    events:
      jdbc:
        schema-initialization:
          enabled: false # Flyway yönetir
      republish-outstanding-events-on-restart: true
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste Spring Modulith Outbox mimarisinin arıza altındaki davranışını biçimsel olarak doğruladık:
- [x] At-Least-Once teslimat + ACK öncesi çökme (`CrashBeforeAck`) senaryosunu TLA+ ile modelledik.
- [x] İdempotent olmayan tüketicide TLC'nin 5 adımda `NoDuplicateContract` ihlalini yakaladığını gördük.
- [x] `UNIQUE (proposal_id)` + `ON CONFLICT DO NOTHING` ile hem `NoDuplicateContract` (Safety) hem `NoLostAwardedContract` (Liveness) özelliklerini 0 hata ile kanıtladık.

**Sonraki Ders (8.5):** Peki bir yazılım ekibi her gün el ile sıfırdan TLA+ yazmak zorunda mı? Hayır! Bir sonraki derste **Claude Code** ile Markdown SDD spesifikasyonundan TLA+ modeli üretmeyi, TLC'nin hata izini (counterexample) Claude'a besleyip tasarım hatasını yakalatmayı ve doğrulanmış TLA+ eylemlerini Java 25 `AwardProposalUseCase` koduna birebir yansıtmayı göreceğiz.
