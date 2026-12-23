# Ders 10.2: Lean 4 Kurulumu ve Talep-Teklif Durum Makinesinin Biçimsel Tanımı

> **Hedef:** `lake` aracıyla TeklifAkışı için bağımsız bir Lean 4 ispat projesi kurmak, Talep-Teklif durum makinesini `inductive` tiplerle biçimselleştirmek ve terminal durumlardan (`Awarded`, `Cancelled`, `Expired`) hiçbir geçerli geçişin yapılamayacağını teoremlerle kanıtlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Talep-Teklif platformlarının en tehlikeli üretim hatalarından biri **geçersiz durum geçişi (illegal state transition)** problemidir. Örneğin:
- İhalesi tamamlanıp bir hizmet sağlayıcıya verilmiş (`Awarded`) bir talebin, gecikmiş bir HTTP isteği veya yarış durumu (race condition) yüzünden yeniden `OpenForQuotes` durumuna dönmesi,
- Müşteri tarafından iptal edilmiş (`Cancelled`) bir talebe yeni bir teklif kabul edilip sözleşme açılması,
- Süresi dolmuş (`Expired`) bir talebin yanlışlıkla onaylanması.

Geleneksel kod tabanlarında bu kurallar `if (state == AWARDED) throw ...` biçiminde servis metotlarına dağınık şekilde yazılır. Yeni bir özellik eklendiğinde bir geliştirici (veya yapay zeka ajanı) bu kontrollerden birini atlayabilir.

Lean 4'te durum geçişlerini sıradan bir fonksiyon yerine **indüktif ilişki (inductive relation)** olarak tanımladığımızda (`inductive Transition : RequestState -> RequestState -> Prop`), yalnızca açıkça izin verdiğimiz geçiş kuralları *var olur*. İzin verilmeyen bir geçişin ise var olamayacağını (`¬ Transition Awarded s'`) matematiksel bir teoremle kanıtlayabiliriz.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

İspat koduna geçmeden önce Talep (`Request`) yaşam döngüsünün SDD spesifikasyonunu kesinleştiriyoruz.

```markdown
<!-- specs/request/state-machine-spec.md -->
# Spesifikasyon: Talep (Request) Yaşam Döngüsü ve Geçiş Matrisi

## 1. Durumlar (States)
- `Draft`         : Müşteri talebi taslak olarak oluşturdu; henüz yayınlanmadı.
- `OpenForQuotes` : Talep yayınlandı; hizmet sağlayıcılar teklif verebilir.
- `UnderReview`   : Teklif toplama kapandı; müşteri gelen teklifleri inceliyor.
- `Awarded`       : Kazanan teklif seçildi ve sözleşme oluştu. **[TERMİNAL]**
- `Cancelled`     : Talep müşteri veya moderasyon tarafından iptal edildi. **[TERMİNAL]**
- `Expired`       : Geçerlilik süresi dolduğu için otomatik kapandı. **[TERMİNAL]**

## 2. İzin Verilen Geçişler
| Kaynak Durum | Hedef Durum | Tetikleyici Olay |
| :--- | :--- | :--- |
| `Draft` | `OpenForQuotes` | `PublishRequest` |
| `Draft` | `Cancelled` | `CancelRequest` |
| `OpenForQuotes` | `UnderReview` | `CloseBidding` |
| `OpenForQuotes` | `Awarded` | `AcceptQuoteDirectly` |
| `OpenForQuotes` | `Cancelled` | `CancelRequest` |
| `OpenForQuotes` | `Expired` | `ExpireRequest` |
| `UnderReview` | `Awarded` | `AwardQuote` |
| `UnderReview` | `Cancelled` | `CancelRequest` |
| `UnderReview` | `Expired` | `ExpireRequest` |

## 3. Zorunlu Değişmezler (Invariants)
- **INV-01a:** `Awarded` durumundan herhangi bir duruma geçiş yoktur.
- **INV-01b:** `Cancelled` durumundan herhangi bir duruma geçiş yoktur.
- **INV-01c:** `Expired` durumundan herhangi bir duruma geçiş yoktur.
- **INV-01d:** Hiçbir durumdan `Draft` durumuna geri dönüş yoktur.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 3.1: Lean 4 (`elan` ve `lake`) Kurulumu ve Proje İskeleti

Lean 4 sürümleri `elan` sürüm yöneticisiyle, projeler ise `lake` (Lean Make) derleme aracıyla yönetilir. Ana reponun altında `formal/lean4` dizininde izole bir ispat paketi oluşturuyoruz:

```bash
# Lean 4 sürüm yöneticisi (elan) kurulumu (macOS / Linux)
curl https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -sSf | sh

# TeklifAkışı ispat projesinin başlatılması
mkdir -p formal/lean4 && cd formal/lean4
lake init teklifakisi_proofs lib
```

Oluşan `lakefile.toml` dosyasını sade ve tekrarlanabilir (reproducible) olacak şekilde yapılandırıyoruz:

```toml
# formal/lean4/lakefile.toml
name = "teklifakisi_proofs"
version = "0.1.0"
defaultTargets = ["TeklifAkisi"]

[[lean_lib]]
name = "TeklifAkisi"
```

### Adım 3.2: Durum Makinesi ve Geçiş İlişkisinin Lean 4 Tanımı

Şimdi `TeklifAkisi/RequestStateMachine.lean` dosyasında durumları, izin verilen tek adımlı geçişleri (`Transition`), çok adımlı erişilebilirliği (`Reachable`) ve terminal durum teoremlerini yazıyoruz.

```lean
-- formal/lean4/TeklifAkisi/RequestStateMachine.lean
namespace TeklifAkisi.Request

/-- Talep (Request) yaşam döngüsü durumları. -/
inductive RequestState where
  | Draft
  | OpenForQuotes
  | UnderReview
  | Awarded
  | Cancelled
  | Expired
deriving DecidableEq, Repr

open RequestState

/-- Bir durumun terminal (son) durum olup olmadığını belirten yüklem. -/
def isTerminal : RequestState -> Bool
  | Awarded   => true
  | Cancelled => true
  | Expired   => true
  | _         => false

/-- Tek adımlı geçerli durum geçişleri (İndüktif İlişki).
    Yalnızca burada yapıcısı (constructor) bulunan geçişler geçerlidir. -/
inductive Transition : RequestState -> RequestState -> Prop where
  | publish      : Transition Draft OpenForQuotes
  | cancelDraft  : Transition Draft Cancelled
  | closeBidding : Transition OpenForQuotes UnderReview
  | directAward  : Transition OpenForQuotes Awarded
  | cancelOpen   : Transition OpenForQuotes Cancelled
  | expireOpen   : Transition OpenForQuotes Expired
  | awardReview  : Transition UnderReview Awarded
  | cancelReview : Transition UnderReview Cancelled
  | expireReview : Transition UnderReview Expired

/-- Çok adımlı geçiş (geçişli kapanış / reflexive-transitive closure). -/
inductive Reachable : RequestState -> RequestState -> Prop where
  | refl (s : RequestState) : Reachable s s
  | step {s₁ s₂ s₃ : RequestState} :
      Transition s₁ s₂ -> Reachable s₂ s₃ -> Reachable s₁ s₃

/-! ### Terminal Durum Teoremleri (INV-01) -/

/-- Teorem INV-01a: Awarded durumundan hiçbir duruma geçiş yapılamaz. -/
theorem no_exit_from_awarded (next : RequestState) :
    ¬ Transition Awarded next := by
  intro h
  cases h

/-- Teorem INV-01b: Cancelled durumundan hiçbir duruma geçiş yapılamaz. -/
theorem no_exit_from_cancelled (next : RequestState) :
    ¬ Transition Cancelled next := by
  intro h
  cases h

/-- Teorem INV-01c: Expired durumundan hiçbir duruma geçiş yapılamaz. -/
theorem no_exit_from_expired (next : RequestState) :
    ¬ Transition Expired next := by
  intro h
  cases h

/-- Genel Terminal Durum Teoremi:
    Terminal olan herhangi bir durumdan hiçbir geçiş mümkün değildir. -/
theorem no_exit_from_terminal {s next : RequestState}
    (hTerm : isTerminal s = true) : ¬ Transition s next := by
  cases s with
  | Draft | OpenForQuotes | UnderReview =>
      simp [isTerminal] at hTerm
  | Awarded   => exact no_exit_from_awarded next
  | Cancelled => exact no_exit_from_cancelled next
  | Expired   => exact no_exit_from_expired next

/-- Teorem INV-01d: Hiçbir durumdan Draft durumuna geri dönülemez. -/
theorem never_returns_to_draft (prev : RequestState) :
    ¬ Transition prev Draft := by
  intro h
  cases h

/-- Çok Adımlı Kararlılık Teoremi:
    Terminal bir durumdan kaç adım atılırsa atılsın yalnızca kendisinde kalınır. -/
theorem terminal_stays_terminal {s s' : RequestState}
    (hTerm : isTerminal s = true) (hReach : Reachable s s') : s' = s := by
  cases hReach with
  | refl => rfl
  | step hTrans _ =>
      exact False.elim (no_exit_from_terminal hTerm hTrans)

/-- Pozitif Erişilebilirlik İspatı:
    Draft durumundan Awarded durumuna geçerli bir yol vardır. -/
theorem draft_can_reach_awarded : Reachable Draft Awarded :=
  Reachable.step Transition.publish
    (Reachable.step Transition.closeBidding
      (Reachable.step Transition.awardReview
        (Reachable.refl Awarded)))

end TeklifAkisi.Request
```

Buradaki `cases h` taktiğinin zarafetine dikkat edin: `no_exit_from_awarded` teoreminde `h : Transition Awarded next` varsayımı altında `cases h` dediğimizde, Lean 4 `Transition` tipinin tüm 9 yapıcısını tarar, kaynak durumu `Awarded` olan tek bir yapıcı dahi bulamaz ve çelişkiyi sıfır satır ek kodla kapatır. Yarın bir geliştirici yanlışlıkla `| reopenAwarded : Transition Awarded OpenForQuotes` satırını eklerse, `no_exit_from_awarded` teoremi **anında derleme hatası verir**.

## 4. Doğrulama, Test ve Korkuluklar

İspat paketini `lake build` ile derleyip hem tip denetimini hem de aksiyom temizliğini doğruluyoruz.

```bash
cd formal/lean4
lake build TeklifAkisi.RequestStateMachine
```

GitHub Actions veya yerel Harness boru hattına ekleyeceğimiz doğrulama betiği şu şekilde çalışır:

```yaml
# .github/workflows/formal-proofs.yml (özet adım)
- name: Verify Lean 4 Request State Machine Proofs
  working-directory: formal/lean4
  run: |
    lake build
    ! grep -rn "\bsorry\b" TeklifAkisi/
```

Eğer `lake build` çıkış kodu `0` döndürürse ve kaynak dosyalarda `sorry` yoksa, `specs/request/state-machine-spec.md` içindeki tüm durum geçiş değişmezleri matematiksel olarak güvence altındadır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

### Kontrol Listesi
- [x] `lake init teklifakisi_proofs` ile izole Lean 4 ispat projesi oluşturuldu.
- [x] `RequestState` ve `Transition` indüktif tipleri SDD geçiş matrisine birebir uyumlu biçimde tanımlandı.
- [x] `no_exit_from_awarded`, `no_exit_from_cancelled`, `no_exit_from_expired`, `never_returns_to_draft` ve çok adımlı `terminal_stays_terminal` teoremleri sıfır aksiyomla ispatlandı.
- [x] `lake build` komutu CI/CD korkuluğuna bağlandı.

### Sonraki Ders
Bir sonraki derste (**Ders 10.3**), TeklifAkışı'nın iş modelinin kalbi olan finansal kurallara geçeceğiz: kuruş tabanlı tamsayı para aritmetiğini, komisyonsuz ödeme değişmezini (`clientPaid == providerReceives`) ve kısmi hakedişli emanet (escrow) hesabında bakiye korunumunu (`locked + released + refunded = initialDeposit`) Lean 4 ile ispatlayacağız.
