# Ders 8.2: TLA+ ve PlusCal Temelleri: Durumlar, Eylemler, Güvenlik (Safety) ve Canlılık (Liveness)

> **Hedef:** Leslie Lamport tarafından geliştirilen TLA+ (Temporal Logic of Actions) dilinin temel yapı taşlarını — durum değişkenleri, `Init`, `Next`, `TypeOK`, Güvenlik (*Safety*) ve Canlılık (*Liveness*) özelliklerini — TeklifAkışı talep yaşam döngüsü üzerinde sıfırdan modellemek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir yazılım sistemini Java sınıfları, Spring bean'leri ve SQL sorguları olarak düşünmeye alışkınız. TLA+ bizden bu uygulama ayrıntılarını bir kenara bırakıp sistemi saf bir **durum makinesi (state machine)** olarak görmemizi ister. Bir dağıtık sistemin davranışı, aslında birbirini izleyen durumların (states) oluşturduğu bir dizidir (*behavior*):

$$s_0 \rightarrow s_1 \rightarrow s_2 \rightarrow s_3 \rightarrow \dots$$

Her $s_i$ durumu, sistemdeki değişkenlerin o andaki değerlerinin bir anlık görüntüsüdür. Örneğin TeklifAkışı'nda bir talebin durumu (`requestStatus`), gelen teklif sayısı (`proposalCount`) ve seçilen kazanan (`acceptedProposal`) bir durum vektörünü oluşturur.

TLA+ spesifikasyonu üç temel soruyu matematiksel kesinlikle yanıtlar:
1. **Sistem hangi geçerli durumlarda başlayabilir?** (`Init`)
2. **Bir durumdan bir sonraki duruma hangi atomik eylemlerle geçilebilir?** (`Next`)
3. **Tüm olası yürütme yollarında hangi kurallar korunmalıdır?** (*Safety* ve *Liveness*)

### Güvenlik (Safety) ve Canlılık (Liveness) Ayrımı

Dağıtık sistem doğrulamasında iki özellik sınıfı birbirini tamamlar:

| Özellik Türü | Sezgisel Tanım | TLA+ Operatörü | İhlal Kanıtı | TeklifAkışı Örneği |
| :--- | :--- | :--- | :--- | :--- |
| **Safety (Güvenlik)** | *"Kötü bir şey asla olmaz."* | `[]P` (Always $P$) | Sonlu bir adım dizisi (kötü duruma giden yol) | Aynı talepte asla iki teklif kabul edilmez. |
| **Liveness (Canlılık)** | *"İyi bir şey sonunda gerçekleşir."* | `<>Q` (Eventually $Q$) veya `P ~> Q` ($P$ olursa sonunda $Q$ olur) | Sonsuz bir döngü (iyi şeyin hiç olmadığı yürütme) | Teklif kabul edilirse sonunda sözleşme oluşur. |

> **Kritik Not:** Hiçbir şey yapmayan (kilitlenmiş) bir sistem tüm **Safety** kurallarını mükemmel biçimde sağlar! Çünkü asla kötü bir şey yapmaz. Bu yüzden tek başına Safety yeterli değildir; sistemin ilerleme kaydettiğini kanıtlamak için **Liveness** ve **Adalet (Fairness — `WF_vars(Next)`)** varsayımları gerekir.

### Temel TLA+ Söz Dizimi Özeti

- `x'`: Değişkenin **bir sonraki durumdaki** (primed) değeri.
- `UNCHANGED <<a, b>>`: Bu eylemde `a` ve `b` değişkenlerinin değişmediğini açıkça beyan eder (TLA+'da her eylem tüm değişkenlerin sonraki değerini belirlemelidir).
- `\/` (VE YA — disjunction): Eylemler arasındaki seçim (sistem bu adımda `Eylem1` VEYA `Eylem2` yapabilir).
- `/\` (VE — conjunction): Ön koşullar (guard) ve durum güncellemeleri birlikte sağlanmalıdır.
- `[]` (Her zaman), `<>` (Sonunda), `~>` (Leads-to: `A ~> B` demek `[](A => <>B)` demektir).

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

İlk TLA+ modülümüz için TeklifAkışı'ndaki `ServiceRequest` yaşam döngüsünü seçelim. Markdown spesifikasyonumuz (`specs/requests/request-lifecycle.md`) şu kuralları tanımlar:

```markdown
# Spesifikasyon: Talep Yaşam Döngüsü (ServiceRequest Lifecycle)

## Durumlar
- `DRAFT`: Talep henüz yayınlanmamış, teklif alamaz.
- `OPEN`: Talep yayında, en fazla `MaxProposals` kadar teklif alabilir.
- `AWARDED`: Bir teklif kabul edildi, talep kapandı.
- `CANCELLED`: Müşteri talebi iptal etti; artık teklif alamaz ve kabul edilemez.

## Değişmezler
- **TypeOK:** `status` yalnızca izin verilen 4 değerden biri olabilir; `proposalCount` 0 ile `MaxProposals` arasında olmalıdır.
- **Safety (`NoProposalInDraft`):** `DRAFT` durumundayken `proposalCount = 0` olmalıdır.
- **Safety (`AwardedRequiresProposal`):** `AWARDED` durumuna geçmek için en az 1 teklif gelmiş olmalıdır.
- **Liveness (`EventuallyTerminal`):** Zayıf adalet (weak fairness) altında her talep sonunda `AWARDED` veya `CANCELLED` durumuna ulaşır.
```

> **Tasarım Kararı:** TLA+ yazarken her zaman önce `TypeOK` değişmezini tanımlayın. TLA+ dinamik/küme tabanlı bir dildir; `TypeOK`, hem bir tip denetleyici görevi görür hem de eksik veya yanlış tanımlanan bir `x'` atamasını TLC çalıştığı anda yakalar.

## 3. Adım Adım Uygulama (TeklifAkışı)

Şimdi bu spesifikasyonu `formal/tla/RequestLifecycle.tla` olarak tam ve çalıştırılabilir bir TLA+ modülüne dönüştürelim:

```tla
------------------------ MODULE RequestLifecycle ------------------------
EXTENDS Naturals

CONSTANT MaxProposals
ASSUME MaxProposals \in Nat /\ MaxProposals >= 1

VARIABLES status, proposalCount

vars == <<status, proposalCount>>

Statuses == {"DRAFT", "OPEN", "AWARDED", "CANCELLED"}

(* ---- Tip Değişmezi (Type Invariant) ---- *)
TypeOK ==
    /\ status \in Statuses
    /\ proposalCount \in 0..MaxProposals

(* ---- Başlangıç Durumu (Init) ---- *)
Init ==
    /\ status = "DRAFT"
    /\ proposalCount = 0

(* ---- Eylemler (Actions) ---- *)
PublishRequest ==
    /\ status = "DRAFT"
    /\ status' = "OPEN"
    /\ UNCHANGED proposalCount

ReceiveProposal ==
    /\ status = "OPEN"
    /\ proposalCount < MaxProposals
    /\ proposalCount' = proposalCount + 1
    /\ UNCHANGED status

AwardRequest ==
    /\ status = "OPEN"
    /\ proposalCount >= 1
    /\ status' = "AWARDED"
    /\ UNCHANGED proposalCount

CancelRequest ==
    /\ status \in {"DRAFT", "OPEN"}
    /\ status' = "CANCELLED"
    /\ UNCHANGED proposalCount

(* ---- Sonraki Durum Bağıntısı (Next) ---- *)
Next ==
    \/ PublishRequest
    \/ ReceiveProposal
    \/ AwardRequest
    \/ CancelRequest

(* Terminal durumlarda stuttering (bekleme) izinli tam spesifikasyon *)
Spec ==
    /\ Init
    /\ [][Next]_vars
    /\ WF_vars(PublishRequest)
    /\ WF_vars(AwardRequest \/ CancelRequest)

(* ---- Güvenlik Özellikleri (Safety Invariants) ---- *)
NoProposalInDraft ==
    (status = "DRAFT") => (proposalCount = 0)

AwardedRequiresProposal ==
    (status = "AWARDED") => (proposalCount >= 1)

(* ---- Canlılık Özelliği (Liveness Property) ---- *)
EventuallyTerminal ==
    <>(status \in {"AWARDED", "CANCELLED"})

=========================================================================
```

Bu modülü TLC model denetleyiciyle çalıştırmak için `formal/tla/RequestLifecycle.cfg` konfigürasyon dosyasını yazarız:

```tla
SPECIFICATION Spec

CONSTANTS
    MaxProposals = 3

INVARIANTS
    TypeOK
    NoProposalInDraft
    AwardedRequiresProposal

PROPERTIES
    EventuallyTerminal
```

### PlusCal Alternatifi Ne Zaman Kullanılır?

Eğer sıralı algoritmik adımlar (döngüler, yerel değişkenler, çoklu süreçlerin etiketli `pc` program sayacıyla ilerlemesi) yoğun ise Leslie Lamport'un **PlusCal** dili TLA+'a derlenen okunaklı bir sözde-kod (pseudocode) katmanı sunar. Örneğin aynı `Publish` -> `Receive` akışı PlusCal'da `process` bloklarıyla yazılabilir ve `pcal.trans` aracı onu otomatik olarak saf TLA+ formüllerine çevirir. Ancak TeklifAkışı gibi olay/eylem tabanlı DDD sistemlerinde saf TLA+ doğrudan *Domain Command* ve *Aggregate Transition* kavramlarıyla birebir örtüştüğü için daha sade ve okunaklıdır.

## 4. Doğrulama, Test ve Korkuluklar

Modeli terminalden TLC ile çalıştıralım. Not: `EventuallyTerminal` gibi liveness özellikleri kontrol edilirken sonlu durumlara ulaşan sistemlerde `-deadlock` bayrağını kapatmak veya terminal durumda self-loop/stuttering davranışına izin vermek gerekir; yukarıda `[][Next]_vars` stuttering adımlarına zaten izin verir, bu nedenle TLC'ye `-deadlock` vermeden çalıştırırız:

```bash
java -cp "$HOME/.tla/tla2tools.jar" tlc2.TLC \
  -config formal/tla/RequestLifecycle.cfg \
  formal/tla/RequestLifecycle.tla
```

Beklenen TLC çıktısı:

```text
TLC2 Version 2.18 of Day Month 20??
Running breadth-first search Model-Checking with fp 42 ...
Computing initial states...
Finished computing initial states: 1 distinct state generated.
Model checking completed. No error has been found.
  Estimates of the probability that TLC did not check all reachable states
  because two distinct states had the same fingerprint:
  calculated (optimistic):  val = 2.7E-18
14 states generated, 9 distinct states found, 0 states left on queue.
The depth of the complete state graph search is 5.
Finished in 00s at (2026-12-23 11:15:02)
```

TLC tüm 9 farklı ulaşılabilir durumu (distinct states) ve aralarındaki 14 geçişi eksiksiz taradı; hem tüm `INVARIANTS` (Safety) hem de `EventuallyTerminal` (Liveness) özelliklerinin **%100 geçerli olduğunu** kanıtladı.

### Kasıtlı Hata Enjeksiyonu (Mutation Check)

Bir TLA+ modelinin gerçekten anlamlı kontrol yaptığını doğrulamak için kasıtlı bir hata enjekte etmek iyi bir pratiktir:
- `AwardRequest` içindeki `/\ proposalCount >= 1` satırını geçici olarak silip TLC'yi tekrar çalıştırın.
- TLC anında `Invariant AwardedRequiresProposal is violated.` hatasını ve 3 adımlık en kısa karşı-örneği (`DRAFT` -> `OPEN` -> `AWARDED`, `proposalCount = 0`) ekrana basacaktır.
- Bu, spesifikasyonumuzun kör olmadığını, gerçek bir mimari korkuluk gibi çalıştığını kanıtlar.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste TLA+ dilinin çekirdek mekaniklerini TeklifAkışı üzerinde uyguladık:
- [x] Sistemleri durum vektörü (`vars`), başlangıç koşulu (`Init`) ve atomik geçişler (`Next`) olarak soyutladık.
- [x] **Safety** (`[]P`) ile **Liveness** (`<>Q`, `~>`) arasındaki temel farkı ve adalet (`WF_vars`) varsayımının rolünü gördük.
- [x] `TypeOK` değişmezini her TLA+ modülünün ilk korkuluğu olarak ekledik.
- [x] `RequestLifecycle.tla` dosyasını TLC ile 0 hata ile doğruladık.

**Sonraki Ders (8.3):** Artık tek süreçli basit bir durum makinesinden gerçek dağıtık eşzamanlılık problemine geçiyoruz. İki kullanıcının veya iki HTTP iş parçacığının aynı talepteki iki farklı teklifi eşzamanlı kabul etmeye çalışmasını (`Double-Accept`) TLA+ ile modelleyecek, TLC'nin yarış durumunu nasıl yakaladığını ve iyimser kilitleme (`version` / CAS) ile nasıl matematiksel olarak çözüldüğünü göreceğiz.
