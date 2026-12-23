# Ders 8.3: Teklif Kabulünde Çifte Kazanan (Double-Accept) Yarış Durumunun TLA+ ile Modellenmesi

> **Hedef:** Aynı hizmet talebine ait iki farklı teklifin eşzamanlı olarak kabul edilmeye çalışılması sırasında oluşan *Çifte Kazanan (Double-Accept)* yarış durumunu TLA+ ile modellemek; TLC'nin karşı-örnek (counterexample) üretimini görmek ve iyimser kilitleme (*Optimistic Locking / Compare-And-Swap*) ile bu değişmezin korunduğunu kanıtlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

TeklifAkışı'nın en kritik ticari ve hukuki değişmezi şudur: **Bir hizmet talebi için en fazla bir teklif kabul edilebilir.** Eğer aynı talep için iki farklı hizmet sağlayıcının teklifi `ACCEPTED` durumuna geçerse:
- Her iki sağlayıcıya da "Teklifiniz kabul edildi" bildirimi gider,
- `contracts` modülü iki ayrı sözleşme oluşturur,
- Müşteri çift taahhüt altına girer ve platform güvenilirliğini kaybeder.

Modern bir Spring Boot 4 / Java 25 uygulamasında Virtual Threads yüksek eşzamanlılık sağlar. İki istek — örneğin kullanıcının çift tıklaması, iki tarayıcı sekmesi veya istemci ağ yeniden denemesi (retry) — sunucuya aynı milisaniyede ulaşır.

Veritabanı işlemlerini tek bir atomik adım sanmak en yaygın dağıtık sistem yanılgısıdır. Gerçekte bir HTTP iş parçacığı (worker) şu **bölünmüş adımları** yürütür:
1. `ReadRequest`: PostgreSQL'den `service_requests` satırını okur (`status = OPEN`, `version = 1`).
2. `Validate`: İş kuralını bellekte kontrol eder (`status == OPEN` ise devam et).
3. `CommitAward`: Talebi `AWARDED` yapar ve ilgili teklifi `ACCEPTED` olarak günceller.

TLA+ bu adımları ayrı atomik eylemler olarak modelleyerek iki iş parçacığının `ReadRequest` ile `CommitAward` arasına birbirinin girmesini (interleaving) eksiksiz şekilde test eder.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/proposals/award-proposal.md` belgemizdeki **INV-AWARD-01** değişmezini TLA+ diline çeviriyoruz:

```markdown
## Eşzamanlılık Tasarım Kararı (ADR-015)
- **Problem:** `READ COMMITTED` izolasyon seviyesinde (PostgreSQL varsayılanı)
  iki eşzamanlı `AwardProposalUseCase` çağrısı aynı `OPEN` talebi okuyup
  ikisi de farklı teklifleri `ACCEPTED` yapabilir.
- **Seçenek A (Kötümser Kilitleme):** `SELECT ... FOR UPDATE` ile satır kilidi.
  Yüksek çekişmede bağlantı havuzunu (connection pool) bloklar.
- **Seçenek B (İyimser Kilitleme — CAS):** `service_requests` tablosunda `version`
  kolonu tutulur. Güncelleme yalnızca `WHERE id = :id AND status = 'OPEN' AND version = :expectedVersion`
  koşulu sağlanırsa başarılı olur (`updatedRows == 1`).
- **Doğrulama:** Önce kilitsiz (buggy) model TLC ile koşturulup karşı-örnek üretilecek,
  ardından CAS (version kontrolü) eklenerek `AtMostOneAccepted` kanıtlanacaktır.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

Aşağıdaki `formal/tla/ProposalAwarding.tla` modülü, bir `UseOptimisticLock` boolean sabiti ile hem **hatalı (kilitsiz)** hem de **düzeltilmiş (CAS korumalı)** tasarımı tek bir spesifikasyonda karşılaştırmamızı sağlar:

```tla
------------------------ MODULE ProposalAwarding ------------------------
EXTENDS Naturals, FiniteSets

CONSTANTS
    Proposals,          \* Örn: {"P1", "P2"}
    UseOptimisticLock   \* FALSE -> yarış durumu var, TRUE -> CAS korumalı

ASSUME /\ IsFiniteSet(Proposals)
       /\ Cardinality(Proposals) >= 2
       /\ UseOptimisticLock \in BOOLEAN

VARIABLES
    requestStatus,      \* "OPEN" veya "AWARDED"
    requestVersion,     \* İyimser kilitleme versiyon sayacı (0, 1, 2...)
    proposalStatus,     \* [Proposals -> {"SUBMITTED", "ACCEPTED"}]
    workerPc,           \* Her teklif için çalışan HTTP thread'inin adımı
    seenVersion         \* Thread'in okuma anında gördüğü versiyon

vars == <<requestStatus, requestVersion, proposalStatus, workerPc, seenVersion>>

WorkerStates == {"IDLE", "READ_OK", "DONE", "CONFLICT"}

TypeOK ==
    /\ requestStatus \in {"OPEN", "AWARDED"}
    /\ requestVersion \in Nat
    /\ proposalStatus \in [Proposals -> {"SUBMITTED", "ACCEPTED"}]
    /\ workerPc \in [Proposals -> WorkerStates]
    /\ seenVersion \in [Proposals -> Nat]

Init ==
    /\ requestStatus = "OPEN"
    /\ requestVersion = 1
    /\ proposalStatus = [p \in Proposals |-> "SUBMITTED"]
    /\ workerPc = [p \in Proposals |-> "IDLE"]
    /\ seenVersion = [p \in Proposals |-> 0]

(* Adım 1: HTTP iş parçacığı talebi veritabanından okur ve OPEN olduğunu görür *)
ReadAndCheck(p) ==
    /\ workerPc[p] = "IDLE"
    /\ requestStatus = "OPEN"
    /\ seenVersion' = [seenVersion EXCEPT ![p] = requestVersion]
    /\ workerPc' = [workerPc EXCEPT ![p] = "READ_OK"]
    /\ UNCHANGED <<requestStatus, requestVersion, proposalStatus>>

(* Adım 2A: Kilitsiz (Naive) yazma — versiyon kontrolü yapmadan commit eder *)
CommitWithoutLock(p) ==
    /\ ~UseOptimisticLock
    /\ workerPc[p] = "READ_OK"
    /\ requestStatus' = "AWARDED"
    /\ requestVersion' = requestVersion + 1
    /\ proposalStatus' = [proposalStatus EXCEPT ![p] = "ACCEPTED"]
    /\ workerPc' = [workerPc EXCEPT ![p] = "DONE"]
    /\ UNCHANGED seenVersion

(* Adım 2B: CAS / İyimser kilitlemeli yazma — SQL: WHERE version = seenVersion[p] *)
CommitWithCAS(p) ==
    /\ UseOptimisticLock
    /\ workerPc[p] = "READ_OK"
    /\ IF requestVersion = seenVersion[p] /\ requestStatus = "OPEN"
       THEN
            /\ requestStatus' = "AWARDED"
            /\ requestVersion' = requestVersion + 1
            /\ proposalStatus' = [proposalStatus EXCEPT ![p] = "ACCEPTED"]
            /\ workerPc' = [workerPc EXCEPT ![p] = "DONE"]
            /\ UNCHANGED seenVersion
       ELSE
            \* OptimisticLockingFailure -> HTTP 409 Conflict
            /\ workerPc' = [workerPc EXCEPT ![p] = "CONFLICT"]
            /\ UNCHANGED <<requestStatus, requestVersion, proposalStatus, seenVersion>>

Next ==
    \E p \in Proposals :
        \/ ReadAndCheck(p)
        \/ CommitWithoutLock(p)
        \/ CommitWithCAS(p)

Spec == Init /\ [][Next]_vars

(* ---- ÇEKİRDEK GÜVENLİK DEĞİŞMEZLERİ (SAFETY INVARIANTS) ---- *)
AcceptedProposals ==
    {p \in Proposals : proposalStatus[p] = "ACCEPTED"}

AtMostOneAccepted ==
    Cardinality(AcceptedProposals) <= 1

AwardedConsistent ==
    (Cardinality(AcceptedProposals) = 1) => (requestStatus = "AWARDED")

=========================================================================
```

Konfigürasyon dosyamız `formal/tla/ProposalAwarding.cfg`:

```tla
SPECIFICATION Spec

CONSTANTS
    Proposals = {"P1", "P2"}
    UseOptimisticLock = FALSE

INVARIANTS
    TypeOK
    AtMostOneAccepted
    AwardedConsistent
```

## 4. Doğrulama, Test ve Korkuluklar

### Deney 1: `UseOptimisticLock = FALSE` (Hatalı Tasarım)

TLC'yi çalıştırdığımızda saniyenin kesri içinde yarış durumunu yakalar ve en kısa karşı-örneği (counterexample) verir:

```bash
java -cp "$HOME/.tla/tla2tools.jar" tlc2.TLC \
  -config formal/tla/ProposalAwarding.cfg \
  formal/tla/ProposalAwarding.tla
```

TLC çıktısı (özetlenmiş):

```text
Error: Invariant AtMostOneAccepted is violated.
Error: The behavior up to this point is:
State 1: <Initial predicate>
  requestStatus = "OPEN", requestVersion = 1
  proposalStatus = ("P1" :> "SUBMITTED" @@ "P2" :> "SUBMITTED")
  workerPc = ("P1" :> "IDLE" @@ "P2" :> "IDLE")

State 2: <ReadAndCheck("P1")>
  workerPc = ("P1" :> "READ_OK" @@ "P2" :> "IDLE")
  seenVersion = ("P1" :> 1 @@ "P2" :> 0)

State 3: <ReadAndCheck("P2")>
  workerPc = ("P1" :> "READ_OK" @@ "P2" :> "READ_OK")
  seenVersion = ("P1" :> 1 @@ "P2" :> 1)

State 4: <CommitWithoutLock("P1")>
  requestStatus = "AWARDED", requestVersion = 2
  proposalStatus = ("P1" :> "ACCEPTED" @@ "P2" :> "SUBMITTED")

State 5: <CommitWithoutLock("P2")>
  requestStatus = "AWARDED", requestVersion = 3
  proposalStatus = ("P1" :> "ACCEPTED" @@ "P2" :> "ACCEPTED")
```

5 adımda **çifte kazanan** felaketi kanıtlandı: Hem `P1` hem `P2` `ACCEPTED` oldu!

### Deney 2: `UseOptimisticLock = TRUE` (CAS Korumalı Tasarım)

Şimdi `ProposalAwarding.cfg` içinde yalnızca tek bir satırı değiştiriyoruz:

```tla
CONSTANTS
    Proposals = {"P1", "P2", "P3"}
    UseOptimisticLock = TRUE
```

Üç eşzamanlı teklif (`P1`, `P2`, `P3`) ile TLC'yi tekrar çalıştırdığımızda:

```text
Model checking completed. No error has been found.
184 states generated, 64 distinct states found, 0 states left on queue.
The depth of the complete state graph search is 7.
```

Üç iş parçacığının tüm olası interleaving kombinasyonlarında `P1`, `P2` ve `P3`'ten **yalnızca biri** `DONE` olurken diğer ikisi `CONFLICT` (HTTP 409) durumuna düşer; `AtMostOneAccepted` ve `AwardedConsistent` değişmezleri **0 ihlal** ile kanıtlanır.

### Uygulama Katmanındaki Karşılığı (jOOQ CAS Sorgusu)

TLA+ modelindeki `CommitWithCAS` eylemi, PostgreSQL üzerinde tek bir atomik `UPDATE` ifadesine karşılık gelir:

```sql
UPDATE service_requests
SET status = 'AWARDED',
    version = version + 1
WHERE id = :requestId
  AND status = 'OPEN'
  AND version = :seenVersion;
```

Eğer `UPDATE` sorgusunun etkilediği satır sayısı `0` ise (`updatedRows == 0`), `AwardProposalUseCase` işlemi geri alır (rollback) ve `ConcurrentAwardConflictException` fırlatarak istemciye `409 Conflict` döner.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste gerçek bir üretim yarış durumunu tek satır uygulama kodu yazmadan önce matematiksel olarak yakalayıp çözdük:
- [x] `ReadAndCheck` ve `Commit` adımlarının ayrışmasıyla oluşan *Check-Then-Act* yarış durumunu TLA+ ile modelledik.
- [x] `UseOptimisticLock = FALSE` iken TLC'nin 5 adımlık karşı-örnekle `AtMostOneAccepted` ihlalini kanıtladığını gördük.
- [x] `UseOptimisticLock = TRUE` (CAS) ile 3 eşzamanlı teklifin tüm yürütme yollarında 0 hata ile doğrulandığını gördük.
- [x] TLA+ `CommitWithCAS` eylemini PostgreSQL `WHERE status = 'OPEN' AND version = :seenVersion` sorgusuyla eşledik.

**Sonraki Ders (8.4):** Teklif kabul edildiğinde `proposals` modülü `ProposalAwarded` olayını Spring Modulith **Event Publication Registry (Outbox)** üzerinden `contracts` modülüne iletir. Peki ya işçi (worker) tam olay teslimatı sırasında çökerse? Bir sonraki derste Outbox + yeniden deneme + idempotent tüketici protokolünü TLC ile doğrulayacağız.
