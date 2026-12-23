# Ders 10.4: İdempotensi, Monotonik Durum Geçişleri ve İptal/İade Kurallarının Teoremleri

> **Hedef:** Teklif kabulü ve sözleşme oluşturma işlemlerinin tekrarlı mesaj teslimatında (at-least-once delivery) idempotent olduğunu (`applyEvent (applyEvent s e) e = applyEvent s e`), her geçerli durum değişikliğinde revizyon numarasının kesin monotonik arttığını (`rev' > rev`) ve iptal/iade işlemlerinde bakiyenin asla negatif olamayacağını Lean 4 teoremleriyle kanıtlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Spring Modulith olay yayını (Event Publication Registry / Outbox Pattern) ve HTTP istemci yeniden denemeleri (retry) doğası gereği **en az bir kez teslimat (at-least-once delivery)** garantisi sunar. Bu gerçeklik altında TeklifAkışı'nda aynı `QuoteAccepted` olayı ağ gecikmesi nedeniyle iki kez işlenirse ne olur?

- Eğer işlem **idempotent** değilse, aynı teklif için iki ayrı sözleşme açılır veya müşteri bakiyesi iki kez kilitlenir.
- Eğer **revizyon numarası (optimistic locking version)** her gerçek durum değişikliğinde kesin monotonik (`rev' > rev`) artmıyorsa, eski bir komut (stale command) yeni bir durumu sessizce ezebilir.
- Eğer **iptal ve iade** mantığı kalan kilitli bakiyeyi aşmaya izin verirse, muhasebe defterinde negatif bakiye veya çift iade (double refund) oluşur.

Bu üç özellik (İdempotensi, Monotonik Revizyon ve Negatifsiz İade) birbirine sıkı sıkıya bağlıdır. İdempotensiyi sağlamak için her olaya benzersiz bir `eventId` atanır ve aggregate durumu işlenmiş olay kimliklerini (`processedEvents`) takip eder. Aynı `eventId` ikinci kez geldiğinde işlem **no-op** (etkisiz) olarak sonuçlanır; durum, bakiye ve revizyon numarası değişmez.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

```markdown
<!-- specs/contract/idempotency-and-refund-spec.md -->
# Spesifikasyon: Sözleşme İdempotensi, Revizyon Monotonikliği ve İptal/İade

## 1. Aggregate Durumu (`ContractAggregate`)
- `status`: `Pending | Active | Completed | Cancelled`
- `acceptedQuoteId`: `Option Nat` (Kabul edilen teklif kimliği)
- `revision`: `Nat` (İyimser kilitleme / optimistic locking sürümü)
- `lockedBalance`: `Nat` (Emanette kilitli kuruş)
- `refundedTotal`: `Nat` (İade edilen toplam kuruş)
- `processedEvents`: `List Nat` (İşlenmiş benzersiz olay kimlikleri)

## 2. Olaylar (`ContractEvent`)
- `AcceptQuote(eventId, quoteId, depositAmount)`
- `CancelAndRefund(eventId, refundAmount)`

## 3. Zorunlu Değişmezler
- **INV-04 (İdempotensi):** Herhangi bir durum `s` ve olay `e` için, `applyEvent (applyEvent s e) e = applyEvent s e`.
- **INV-05 (Kesin Monotonik Revizyon):** Eğer bir olay yeni işleniyor ve geçerli bir durum değişikliği üretiyorsa `s'.revision > s.revision`; aksi halde `s'.revision = s.revision` (dolayısıyla her zaman `s'.revision >= s.revision`).
- **INV-06 (Negatifsiz İade & Çift İade Koruması):** İptal/iade sonrası `lockedBalance` asla negatif olamaz (`Nat` + `refundAmount <= lockedBalance` muhafızı) ve aynı iptal olayı tekrar işlendiğinde `refundedTotal` ikinci kez artmaz.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

Şimdi `TeklifAkisi/ContractIdempotency.lean` dosyasını yazıyoruz. Bu dosyada hem idempotensi hem monotonik revizyon hem de iade sınır güvenliğini makine-denetimli teoremlerle kanıtlıyoruz.

```lean
-- formal/lean4/TeklifAkisi/ContractIdempotency.lean
namespace TeklifAkisi.Contract

/-- Sözleşme yaşam döngüsü durumları. -/
inductive ContractStatus where
  | Pending
  | Active
  | Completed
  | Cancelled
deriving DecidableEq, Repr

/-- Sözleşme Aggregate Durumu. -/
structure ContractState where
  status          : ContractStatus
  acceptedQuoteId : Option Nat
  revision        : Nat
  lockedBalance   : Nat
  refundedTotal   : Nat
  processedEvents : List Nat
deriving DecidableEq, Repr

/-- Benzersiz kimlikli (eventId) sözleşme olayları. -/
inductive ContractEvent where
  | acceptQuote     (eventId : Nat) (quoteId : Nat) (deposit : Nat)
  | cancelAndRefund (eventId : Nat) (refundAmount : Nat)
deriving DecidableEq, Repr

/-- Olayın benzersiz kimliğini çıkaran yardımcı fonksiyon. -/
def ContractEvent.id : ContractEvent -> Nat
  | acceptQuote eid _ _     => eid
  | cancelAndRefund eid _   => eid

/-- Bir olayın daha önce işlenip işlenmediğini kontrol eder. -/
def isProcessed (s : ContractState) (eid : Nat) : Bool :=
  s.processedEvents.contains eid

/-- Deterministik ve İdempotent Olay Uygulama Fonksiyonu. -/
def applyEvent (s : ContractState) (e : ContractEvent) : ContractState :=
  let eid := e.id
  if isProcessed s eid then
    s
  else
    match e with
    | ContractEvent.acceptQuote _ qid deposit =>
        if s.status == ContractStatus.Pending then
          { s with
            status          := ContractStatus.Active
            acceptedQuoteId := some qid
            revision        := s.revision + 1
            lockedBalance   := deposit
            processedEvents := eid :: s.processedEvents }
        else
          -- Geçersiz durumda olay yine kaydedilir (veya reddedilir)
          { s with processedEvents := eid :: s.processedEvents }
    | ContractEvent.cancelAndRefund _ refundAmt =>
        if s.status == ContractStatus.Active && refundAmt ≤ s.lockedBalance then
          { s with
            status          := ContractStatus.Cancelled
            revision        := s.revision + 1
            lockedBalance   := s.lockedBalance - refundAmt
            refundedTotal   := s.refundedTotal + refundAmt
            processedEvents := eid :: s.processedEvents }
        else
          { s with processedEvents := eid :: s.processedEvents }

/-! ### Yardımcı Lemma: Yeni eklenen eventId artık işlenmiş görünür -/

private theorem contains_cons_self (eid : Nat) (xs : List Nat) :
    (eid :: xs).contains eid = true := by
  simp [List.contains]

/-! ### Teorem 1 (INV-04): İdempotensi Teoremi -/

/-- Aynı olay (aynı eventId ile) ardışık iki kez uygulandığında
    ikinci uygulama durumu hiçbir şekilde değiştirmez. -/
theorem applyEvent_idempotent (s : ContractState) (e : ContractEvent) :
    applyEvent (applyEvent s e) e = applyEvent s e := by
  unfold applyEvent
  by_cases hProc : isProcessed s e.id = true
  · -- Durum 1: Olay zaten işlenmiş
    simp [hProc]
  · -- Durum 2: Olay ilk kez işleniyor
    have hFalse : isProcessed s e.id = false := Bool.eq_false_iff.mpr hProc
    simp only [hFalse, Bool.false_eq_true, ↓reduceIte]
    cases e with
    | acceptQuote eid qid deposit =>
        by_cases hPend : (s.status == ContractStatus.Pending) = true
        · simp [ContractEvent.id, hPend, isProcessed, contains_cons_self]
        · have hPendF : (s.status == ContractStatus.Pending) = false :=
            Bool.eq_false_iff.mpr hPend
          simp [ContractEvent.id, hPendF, isProcessed, contains_cons_self]
    | cancelAndRefund eid refundAmt =>
        by_cases hCond : (s.status == ContractStatus.Active && refundAmt ≤ s.lockedBalance) = true
        · simp [ContractEvent.id, hCond, isProcessed, contains_cons_self]
        · have hCondF : (s.status == ContractStatus.Active && refundAmt ≤ s.lockedBalance) = false :=
            Bool.eq_false_iff.mpr hCond
          simp [ContractEvent.id, hCondF, isProcessed, contains_cons_self]

/-! ### Teorem 2 (INV-05): Kesin Monotonik Revizyon Artışı -/

/-- Geçerli bir teklif kabulü revizyon numarasını kesin olarak artırır (rev' > rev). -/
theorem acceptQuote_strictly_monotonic
    (s : ContractState) (eid qid deposit : Nat)
    (hNew  : isProcessed s eid = false)
    (hPend : s.status = ContractStatus.Pending) :
    (applyEvent s (ContractEvent.acceptQuote eid qid deposit)).revision > s.revision := by
  unfold applyEvent
  simp [ContractEvent.id, hNew, hPend]

/-- Herhangi bir olay revizyon numarasını asla azaltamaz (monotoniklik). -/
theorem revision_never_decreases (s : ContractState) (e : ContractEvent) :
    (applyEvent s e).revision ≥ s.revision := by
  unfold applyEvent
  split
  · exact Nat.le_refl _
  · cases e with
    | acceptQuote eid qid deposit =>
        split <;> simp
    | cancelAndRefund eid refundAmt =>
        split <;> simp

/-! ### Teorem 3 (INV-06): İade Güvenliği ve Bakiye Sınırı -/

/-- İptal ve iade işleminde kilitli bakiye ile iade toplamının dengesi korunur
    ve bakiye asla negatif olamaz (Nat üzerinde alt taşma / underflow oluşmaz). -/
theorem cancel_refund_preserves_total
    (s : ContractState) (eid refundAmt : Nat)
    (hNew : isProcessed s eid = false)
    (hAct : s.status = ContractStatus.Active)
    (hLe  : refundAmt ≤ s.lockedBalance) :
    let s' := applyEvent s (ContractEvent.cancelAndRefund eid refundAmt)
    s'.lockedBalance + s'.refundedTotal = s.lockedBalance + s.refundedTotal ∧
    s'.lockedBalance ≤ s.lockedBalance := by
  dsimp only
  unfold applyEvent
  simp [ContractEvent.id, hNew, hAct, hLe]
  omega

end TeklifAkisi.Contract
```

Burada dikkat edilmesi gereken ince bir mühendislik noktası vardır: Lean 4'te `Nat` çıkarma işlemi (`a - b`) eğer `b > a` ise `0`'a kesilir (truncated subtraction). Bizim `refundAmt ≤ s.lockedBalance` muhafızımız sayesinde `cancel_refund_preserves_total` teoremi, çıkarma işleminin **hiçbir zaman alt taşmaya (underflow) uğramadığını** ve `s'.lockedBalance + s'.refundedTotal = s.lockedBalance + s.refundedTotal` eşitliğinin tam aritmetikle sağlandığını kanıtlar.

## 4. Doğrulama, Test ve Korkuluklar

İspat dosyasını derleyip tüm teoremlerin hatasız geçtiğini doğruluyoruz:

```bash
cd formal/lean4
lake build TeklifAkisi.ContractIdempotency
```

Java 25 / Spring Modulith tarafında aynı idempotensi ve monotonik revizyon kuralı PostgreSQL benzersiz kısıtı (`UNIQUE (event_id)`) ve JPA/jOOQ `@Version` sütunuyla veritabanı seviyesinde de mühürlenir:

```sql
-- src/main/resources/db/migration/V12__contract_processed_events.sql
CREATE TABLE contract_processed_events (
    event_id      UUID        PRIMARY KEY,
    contract_id   UUID        NOT NULL REFERENCES contracts(id),
    processed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE contracts
    ADD CONSTRAINT chk_contracts_non_negative_balances
    CHECK (locked_balance_kurus >= 0 AND refunded_total_kurus >= 0);
```

Böylece üç katmanlı savunma (Defense-in-Depth) kurulur:
1. **Lean 4:** Matematiksel olarak `applyEvent (applyEvent s e) e = applyEvent s e` ve `rev' > rev` kanıtı.
2. **Java 25 Domain:** İdempotensi kontrolü ve revizyon artışı.
3. **PostgreSQL:** `PRIMARY KEY (event_id)` ve `CHECK (>= 0)` kısıtlarıyla fiziksel veri bütünlüğü.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

### Kontrol Listesi
- [x] `applyEvent_idempotent` teoremiyle tekrarlı olay teslimatının durumu değiştirmediği ispatlandı.
- [x] `acceptQuote_strictly_monotonic` ve `revision_never_decreases` teoremleriyle revizyon numarasının monotonikliği kanıtlandı.
- [x] `cancel_refund_preserves_total` teoremiyle iptal/iade işlemlerinde bakiye korunumu ve alt taşmasız güvenlik doğrulandı.
- [x] Lean 4 ispatları PostgreSQL `UNIQUE` ve `CHECK` kısıtlarıyla veritabanı katmanına yansıtıldı.

### Sonraki Ders
Bölüm 10'un son dersinde (**Ders 10.5**), Lean 4'te kanıtladığımız `inductive` tipleri ve geçiş ilişkilerini Java 25'in **sealed interfaces**, **records** ve **exhaustive pattern matching (`switch`)** özelliklerine birebir çevirerek *"Geçersiz Durumları Temsil Edilemez Kıl (Make Illegal States Unrepresentable)"* ilkesini üretime taşıyacağız.
