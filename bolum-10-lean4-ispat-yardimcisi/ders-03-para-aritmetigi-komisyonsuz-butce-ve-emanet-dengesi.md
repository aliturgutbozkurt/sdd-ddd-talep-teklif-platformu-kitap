# Ders 10.3: Para Aritmetiği, Komisyonsuz Bütçe Korunumu ve Emanet (Escrow) Dengesinin İspatı

> **Hedef:** Kayan nokta (floating-point) hatalarından arındırılmış kuruş tabanlı tamsayı `Money` yapısını Lean 4'te modellemek; komisyonsuz iş modelinde `clientPaid == providerReceives` değişmezini ve kısmi hakediş/iade işlemlerinde emanet (escrow) bakiye korunumunu sonsuz işlem dizileri için tümevarımla ispatlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Finansal yazılımlarda iki ölümcül hata sınıfı vardır:
1. **Kayan Nokta Yuvarlama Kayması:** `double` veya `float` ile `0.1 + 0.2 != 0.3` yüzünden kuruşların buharlaşması.
2. **Muhasebe Dengesi (Conservation of Money) İhlali:** Kısmi hakediş (milestone release) ve kısmi iade (partial refund) işlemlerinin art arda uygulandığı bir emanet (escrow) hesabında, sistemden para sızması veya yoktan para üretilmesi.

TeklifAkışı'nın temel rekabet avantajı **%0 komisyonlu (komisyonsuz) talep-teklif modeli**dir: platform gelirini tekliflerden komisyon keserek değil, abonelik/paket modeliyle elde eder. Bu nedenle müşterinin emanet hesabına yatırdığı her bir kuruş ya kilitli (`locked`) durumdadır, ya hizmet sağlayıcıya aktarılmıştır (`released`), ya da müşteriye iade edilmiştir (`refunded`). Üçünün toplamı, ne kadar çok kısmi işlem yapılırsa yapılsın, başlangıç emanet tutarına (`initialDeposit`) eşit kalmalıdır:

$$\text{locked} + \text{released} + \text{refunded} = \text{initialDeposit}$$

Ayrıca emanet kapandığında (`locked = 0` ve `refunded = 0`), müşterinin ödediği tutar hizmet sağlayıcının aldığı tutara birebir eşit olmalıdır (`clientPaid = providerReceives`).

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

```markdown
<!-- specs/escrow/financial-conservation-spec.md -->
# Spesifikasyon: Komisyonsuz Emanet (Escrow) Hesabı ve Para Korunumu

## 1. Para Temsili
- Tüm parasal tutarlar en küçük para birimi olan **Kuruş** cinsinden doğal sayı (`Nat` / `long >= 0`) olarak temsil edilir.
- Negatif tutarlı para nesnesi oluşturulamaz.

## 2. Emanet Hesabı Durumu (`EscrowAccount`)
- `initialDeposit`: Başlangıçta müşterinin yatırdığı toplam tutar (sabit).
- `locked`: Halen emanette kilitli duran tutar.
- `released`: Hizmet sağlayıcıya şimdiye kadar serbest bırakılan toplam tutar.
- `refunded`: Müşteriye şimdiye kadar iade edilen toplam tutar.
- `platformFee`: Platform komisyonu (daima `0`).

## 3. İşlemler (Events)
- `ReleaseMilestone(amount)`: Eğer `amount <= locked` ise, `locked := locked - amount` ve `released := released + amount`. Aksi halde işlem reddedilir (durum değişmez).
- `RefundPartial(amount)`: Eğer `amount <= locked` ise, `locked := locked - amount` ve `refunded := refunded + amount`. Aksi halde işlem reddedilir (durum değişmez).

## 4. Zorunlu Matematiksel Değişmezler
- **INV-02 (Komisyonsuz Akış):** `platformFee = 0` ve tam tamamlanmış emanette (`locked = 0, refunded = 0`) `released = initialDeposit`.
- **INV-03 (Bakiye Korunumu):** Başlangıçta ve keyfi uzunluktaki her olay listesi (`List EscrowEvent`) uygulandıktan sonra:
  `locked + released + refunded = initialDeposit`.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

Şimdi `TeklifAkisi/EscrowConservation.lean` dosyasını yazıyoruz. Lean 4'ün yerleşik `omega` taktiği (doğrusal tamsayı aritmetiği karar prosedürü), kuruş hesaplarındaki toplam/fark eşitliklerini tam otomatik ve kesin biçimde kanıtlamamızı sağlar.

```lean
-- formal/lean4/TeklifAkisi/EscrowConservation.lean
namespace TeklifAkisi.Escrow

/-- Kuruş tabanlı, taşmasız ve negatif olamayan para değeri. -/
structure Money where
  kurus : Nat
deriving DecidableEq, Repr

namespace Money
  def zero : Money := ⟨0⟩
  def add (a b : Money) : Money := ⟨a.kurus + b.kurus⟩
  def sub (a b : Money) : Money := ⟨a.kurus - b.kurus⟩
  def le  (a b : Money) : Bool  := a.kurus ≤ b.kurus
end Money

/-- TeklifAkışı Komisyonsuz Emanet Hesabı Durumu. -/
structure EscrowState where
  initialDeposit : Nat
  locked         : Nat
  released       : Nat
  refunded       : Nat
  platformFee    : Nat := 0
deriving DecidableEq, Repr

/-- Emanet hesabı açılışı: tüm tutar kilitli, komisyon kesinlikle 0. -/
def openEscrow (deposit : Nat) : EscrowState :=
  { initialDeposit := deposit
    locked         := deposit
    released       := 0
    refunded       := 0
    platformFee    := 0 }

/-- Emanet hesabı üzerinde gerçekleşebilecek finansal olaylar. -/
inductive EscrowEvent where
  | releaseMilestone (amount : Nat)
  | refundPartial    (amount : Nat)
deriving DecidableEq, Repr

/-- Tek bir finansal olayın deterministik uygulanması.
    Yetersiz kilitli bakiye durumunda durum korunur (no-op). -/
def applyEvent (s : EscrowState) (e : EscrowEvent) : EscrowState :=
  match e with
  | EscrowEvent.releaseMilestone amt =>
      if amt ≤ s.locked then
        { s with
          locked   := s.locked - amt
          released := s.released + amt }
      else
        s
  | EscrowEvent.refundPartial amt =>
      if amt ≤ s.locked then
        { s with
          locked   := s.locked - amt
          refunded := s.refunded + amt }
      else
        s

/-- Bir olay dizisinin (event sourcing fold) sırayla uygulanması. -/
def applyEvents (s : EscrowState) (events : List EscrowEvent) : EscrowState :=
  events.foldl applyEvent s

/-- Bakiye Korunumu ve Komisyonsuzluk Değişmezi (Invariant). -/
def EscrowInvariant (s : EscrowState) : Prop :=
  s.locked + s.released + s.refunded = s.initialDeposit ∧ s.platformFee = 0

/-! ### Teoremler -/

/-- Başlangıç durumu değişmezi sağlar. -/
theorem openEscrow_invariant (deposit : Nat) :
    EscrowInvariant (openEscrow deposit) := by
  unfold EscrowInvariant openEscrow
  omega

/-- Tek Adım Korunum Teoremi:
    Değişmezi sağlayan bir duruma herhangi bir olay uygulandığında
    bakiye korunumu ve sıfır komisyon kuralı bozulmaz. -/
theorem escrow_conservation_step (s : EscrowState) (e : EscrowEvent)
    (hInv : EscrowInvariant s) :
    EscrowInvariant (applyEvent s e) := by
  obtain ⟨hBal, hFee⟩ := hInv
  cases e with
  | releaseMilestone amt =>
      unfold applyEvent EscrowInvariant
      split
      · -- amt ≤ s.locked durumu
        rename_i hLe
        constructor
        · omega
        · exact hFee
      · -- yetersiz bakiye (değişiklik yok)
        exact ⟨hBal, hFee⟩
  | refundPartial amt =>
      unfold applyEvent EscrowInvariant
      split
      · rename_i hLe
        constructor
        · omega
        · exact hFee
      · exact ⟨hBal, hFee⟩

/-- Çok Adımlı Korunum Teoremi (Liste Tümevarımı):
    Başlangıçtan itibaren KAÇ ADET (0, 1, 100, N) kısmi hakediş ve iade
    yapılırsa yapılsın emanet dengesi daima korunur. -/
theorem escrow_conservation (deposit : Nat) (events : List EscrowEvent) :
    let finalState := applyEvents (openEscrow deposit) events
    finalState.locked + finalState.released + finalState.refunded =
      finalState.initialDeposit ∧ finalState.platformFee = 0 := by
  suffices h : ∀ (s : EscrowState) (es : List EscrowEvent),
      EscrowInvariant s -> EscrowInvariant (applyEvents s es) by
    exact h (openEscrow deposit) events (openEscrow_invariant deposit)
  intro s es
  induction es generalizing s with
  | nil =>
      intro hInv
      exact hInv
  | cons e rest ih =>
      intro hInv
      exact ih (applyEvent s e) (escrow_conservation_step s e hInv)

/-- Komisyonsuz Tam Ödeme Teoremi (INV-02):
    Emanet hesabı iadesiz tamamlandığında (locked = 0 ve refunded = 0),
    hizmet sağlayıcının aldığı tutar müşterinin ödediği tutara birebir eşittir. -/
theorem commission_free_payout (s : EscrowState)
    (hInv : EscrowInvariant s)
    (hNoLocked : s.locked = 0)
    (hNoRefund : s.refunded = 0) :
    s.released = s.initialDeposit := by
  obtain ⟨hBal, _⟩ := hInv
  omega

end TeklifAkisi.Escrow
```

Burada elde ettiğimiz güç muazzamdır: `escrow_conservation` teoremi belirli birkaç test senaryosunu (örneğin 1000 TL yatır, 300 TL öde, 200 TL iade et) değil, **mümkün olan tüm `deposit : Nat` ve tüm sonlu `events : List EscrowEvent` kombinasyonlarını** tek seferde kanıtlar.

## 4. Doğrulama, Test ve Korkuluklar

Lean 4 ispatını derleyip doğruladıktan sonra, aynı değişmezin Java 25 üretim kodunda da korunduğunu özellik tabanlı test (Property-Based Testing — jqwik) ile çapraz doğruluyoruz.

```bash
cd formal/lean4
lake build TeklifAkisi.EscrowConservation
```

Java 25 tarafında Lean 4 teoreminin birebir test yansıması:

```java
// src/test/java/com/teklifakisi/escrow/EscrowConservationPropertyTest.java
package com.teklifakisi.escrow;

import net.jqwik.api.*;
import net.jqwik.api.constraints.*;
import java.util.List;
import static org.assertj.core.api.Assertions.assertThat;

class EscrowConservationPropertyTest {

    @Property(tries = 5_000)
    void escrowBalanceIsAlwaysConserved(
            @ForAll @LongRange(min = 1, max = 100_000_000L) long initialDeposit,
            @ForAll @Size(max = 50) List<@LongRange(min = -500_000L, max = 500_000L) Long> deltas) {

        var escrow = EscrowAccount.open(initialDeposit);

        for (long delta : deltas) {
            if (delta > 0) {
                escrow = escrow.tryReleaseMilestone(delta);
            } else if (delta < 0) {
                escrow = escrow.tryRefundPartial(Math.abs(delta));
            }
            // Her adımda INV-03 ve INV-02 kontrolü
            assertThat(escrow.locked() + escrow.released() + escrow.refunded())
                .isEqualTo(escrow.initialDeposit());
            assertThat(escrow.platformFee()).isZero();
        }
    }
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

### Kontrol Listesi
- [x] Kuruş tabanlı, negatif olamayan `Money` yapısı tanımlandı.
- [x] `escrow_conservation_step` ile tek adım, `escrow_conservation` ile liste tümevarımı üzerinden sonsuz uzunluktaki olay dizileri için bakiye korunumu ispatlandı.
- [x] `commission_free_payout` teoremiyle `platformFee = 0` altında `clientPaid == providerReceives` garantilendi.
- [x] Lean 4 ispatı, Java 25 tarafında `jqwik` özellik tabanlı testiyle çapraz doğrulandı.

### Sonraki Ders
Bir sonraki derste (**Ders 10.4**), dağıtık sistemlerde ve mesaj kuyruklarında kaçınılmaz olan tekrarlı olay teslimatlarına karşı **idempotensi**, **kesin monotonik revizyon artışı** (`rev' > rev`) ve **iade sonrası bakiye güvenliği** teoremlerini Lean 4 ile kanıtlayacağız.
