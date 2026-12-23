# Ders 10.1: Bağımlı Tipler (Dependent Types) ve Curry-Howard Eşleşmesine Pragmatik Bakış

> **Hedef:** Model denetimi (TLA+), SMT çözücüleri (Z3) ve İspat Yardımcıları (Lean 4) arasındaki matematiksel sınırları kavramak; Curry-Howard eşleşmesi ve Bağımlı Tiplerin TeklifAkışı çekirdek domain değişmezlerini (invariants) sonsuz durum uzayında nasıl kesinleştirdiğini anlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Önceki bölümlerde TeklifAkışı platformunun kritik kurallarını sırasıyla **TLA+** (sonlu durum uzayında eşzamanlılık ve protokol doğrulaması) ve **Z3 SMT Çözücüsü** (karar verilebilir mantık teorileriyle fiyatlandırma ve zaman çakışması kısıtları) ile doğruladık. Ancak kurumsal ölçekte bir talep-teklif ve emanet (escrow) platformunun kalbinde öyle değişmezler vardır ki, bunları yalnızca sonlu örneklemelerle veya belirli bir üst sınıra kadar sınamak yetmez.

Örneğin şu soruyu soralım: *"Müşteri hesabına kaç TL yatırılırsa yatırılsın ve kaç adet kısmi hakediş (milestone) ödemesi yapılırsa yapılsın — ister 2, ister 10.000, ister $N$ adet — kilitli, serbest bırakılmış ve iade edilmiş tutarların toplamı her zaman başlangıç emanet tutarına eşit midir?"*

TLA+ bu özelliği `MaxAmount = 100` ve `MaxSteps = 5` gibi sonlu sınırlar içinde tarayabilir; Z3 ise tek bir adımın (transition) değişmezi koruduğunu gösterebilir. Oysa **Lean 4** gibi bir **İspat Yardımcısı (Proof Assistant / Interactive Theorem Prover)**, matematiksel tümevarım (structural induction) kullanarak bu kuralın *tüm doğal sayılar* ($\forall n \in \mathbb{N}$) ve *keyfi uzunluktaki olay dizileri* için istisnasız doğru olduğunu makine-denetimli (machine-checked) biçimde kanıtlar.

### Üç Biçimsel Doğrulama Aracının Karşılaştırması

| Boyut | TLA+ (Model Checker) | Z3 (SMT Solver) | Lean 4 (Proof Assistant) |
| :--- | :--- | :--- | :--- |
| **Durum Uzayı** | Sonlu ve sınırlandırılmış | Karar verilebilir teoriler (LIA, BitVec) | Sonsuz (tümevarımsal ve yüksek mertebeli) |
| **Otomasyon** | Tam otomatik durum taraması | Tam otomatik çözücü | Yarı otomatik (taktikler + insan/ajan yönlendirmesi) |
| **Güçlü Olduğu Alan** | Eşzamanlılık, dağıtık protokoller, kilitlenme | Kısıt çözme, sınır analizi, kural çakışması | Çekirdek finansal değişmezler, durum makinesi teoremleri |
| **Çıktı Güvencesi** | "Verilen sınırda karşı örnek yok" | "UNSAT (çelişki yok)" | "Çekirdek tip denetleyicisi tarafından kanıtlandı" |
| **TeklifAkışı Kullanımı** | Teklif yarışı, eşzamanlı ihale | Bütçe/süre politikası tutarlılığı | Komisyonsuz akış, emanet korunumu, idempotensi |

### Curry-Howard Eşleşmesi: Önermeler = Tipler, İspatlar = Programlar

Yazılım mühendisleri için Lean 4'ü gizemli olmaktan çıkaran temel köprü **Curry-Howard Eşleşmesi**dir. Bu eşleşmeye göre mantıktaki her önerme (proposition) programlama dilinde bir **tip (type)**, o önermenin her ispatı (proof) ise o tipe ait **derlenen bir değer (program)** karşılığıdır:

- $A \implies B$ (Eğer $A$ ise $B$) $\longleftrightarrow$ `A -> B` (Girdisi `A`, çıktısı `B` olan fonksiyon)
- $A \land B$ ($A$ ve $B$) $\longleftrightarrow$ `A × B` (Çift / `struct` veya `record`)
- $A \lor B$ ($A$ veya $B$) $\longleftrightarrow$ `Sum A B` (`sealed interface` / ayrık birleşim)
- $\forall (x : T), P(x)$ (Her $x$ için $P(x)$) $\longleftrightarrow$ `(x : T) -> P x` (**Bağımlı Fonksiyon Tipi**)

**Bağımlı Tipler (Dependent Types)**, bir tipin çalışma zamanı veya derleme zamanı bir *değere* bağlı olabilmesini sağlar. Java'da `Money` sınıfının negatif olamayacağını yalnızca çalışma zamanında `IllegalArgumentException` fırlatarak engellersiniz. Lean 4'te ise `{ amount : Nat // amount > 0 }` tipi, sıfırdan büyük olma ispatını doğrudan verinin tipine gömer: geçersiz bir para tutarı **inşa bile edilemez**.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Simon Martinelli'nin SDD (Specification-Driven Development) disiplininde biçimsel ispat her CRUD ekranı için yapılmaz; **Maliyet / Risk Matrisi** ile yalnızca *çekirdek domain değişmezleri (Core Domain Invariants)* seçilir. Aşağıdaki spesifikasyon dosyası, TeklifAkışı'nda hangi kuralların Lean 4 kapsamına alınacağını belirler.

```markdown
<!-- specs/formal/lean4-scope.md -->
# Spesifikasyon: Lean 4 Biçimsel İspat Kapsamı (TeklifAkışı)

## 1. Kapsam Seçim Kriteri (SDD Karar Kuralı)
Bir iş kuralı aşağıdaki üç koşuldan en az ikisini sağlıyorsa Lean 4 ile ispatlanır:
1. İhlali doğrudan finansal kayıp veya hukuki sorumluluk doğurur.
2. Sonsuz sayıda durum/adım kombinasyonu üzerinden geçerliliği korunmalıdır.
3. Üretim kodundaki (Java 25) tip tasarımına doğrudan rehberlik eder.

## 2. Kapsama Alınan Çekirdek Değişmezler
| Kod | Değişmez (Invariant) | Bounded Context |
| :--- | :--- | :--- |
| INV-01 | Terminal durumdaki (`Awarded`, `Cancelled`, `Expired`) bir talep yeni bir geçiş yapamaz. | `request` |
| INV-02 | Komisyonsuz modelde müşterinin ödediği tutar, hizmet sağlayıcının aldığı tutara birebir eşittir (`platformFee = 0`). | `escrow` |
| INV-03 | Emanet hesabındaki `locked + released + refunded = initialDeposit` dengesi her olayda korunur. | `escrow` |
| INV-04 | Aynı olayın tekrar uygulanması (at-least-once delivery) durumu değiştirmez (idempotensi). | `contract` |

## 3. Kapsam Dışı Bırakılan Alanlar
- UI doğrulamaları, e-posta formatları, arama filtreleri ve sayfalama (pagination) mantığı.
- Üçüncü parti ödeme ağ geçidi HTTP zaman aşımı stratejileri (TLA+ ve entegrasyon testi kapsamı).
```

> **Mimari Karar (ADR-014):** Lean 4 ispatları üretim JVM çalışma zamanına gömülmez; bunun yerine projenin `formal/lean4` dizininde yaşayan, CI/CD hattında `lake build` ile doğrulanan **yaşayan matematiksel spesifikasyon** olarak konumlandırılır ve Java 25 `sealed interface` tasarımlarına birebir kaynaklık eder.

## 3. Adım Adım Uygulama (TeklifAkışı)

Curry-Howard eşleşmesinin ve bağımlı tiplerin TeklifAkışı domain'inde nasıl somutlaştığını küçük ama eksiksiz bir Lean 4 modülüyle görelim. Burada pozitif bir teklif tutarının (kuruş cinsinden) yalnızca pozitiflik ispatıyla birlikte yaratılabileceğini ve komisyonsuz aktarım teoreminin nasıl bir "program" olarak yazıldığını inceliyoruz.

```lean
-- formal/lean4/TeklifAkisi/CurryHowardIntro.lean
namespace TeklifAkisi.Intro

/-- Kuruş cinsinden pozitif teklif tutarı: Bağımlı tip (Subtype) örneği.
    Değer (amount) ile birlikte pozitif olduğuna dair ispat (hPos) taşınır. -/
structure PositiveKurus where
  amount : Nat
  hPos   : amount > 0
deriving Repr

/-- İki pozitif tutarın toplamının yine pozitif olduğunu kanıtlayan fonksiyon.
    Curry-Howard: Bu fonksiyon hem bir hesaplama hem de bir teorem ispatıdır. -/
def addPositive (a b : PositiveKurus) : PositiveKurus :=
  { amount := a.amount + b.amount
    hPos   := Nat.add_pos_left a.hPos b.amount }

/-- TeklifAkışı Komisyonsuz Ödeme Modeli:
    Platform kesintisi her zaman 0'dır. -/
structure CommissionFreeTransfer where
  clientPaid       : Nat
  platformFee      : Nat
  providerReceives : Nat
  hZeroFee         : platformFee = 0
  hBalance         : clientPaid = platformFee + providerReceives

/-- Teorem (INV-02 Önizleme):
    Komisyonsuz bir transferde müşterinin ödediği tutar,
    hizmet sağlayıcının aldığı tutara daima eşittir. -/
theorem client_equals_provider (t : CommissionFreeTransfer) :
    t.clientPaid = t.providerReceives := by
  have h1 : t.clientPaid = t.platformFee + t.providerReceives := t.hBalance
  rw [t.hZeroFee, Nat.zero_add] at h1
  exact h1

/-- Örnek bir pozitif tutar inşası: 1500.00 TL = 150_000 kuruş. -/
def sampleOffer : PositiveKurus :=
  { amount := 150000
    hPos   := by decide }

end TeklifAkisi.Intro
```

Yukarıdaki `PositiveKurus` yapısına dikkat edin: `amount := 0` ile bir `PositiveKurus` nesnesi oluşturmaya kalkarsanız, `hPos : 0 > 0` ispatı derleyici tarafından reddedilir. Hata üretimde veya testte değil, **tip denetimi aşamasında matematiksel olarak imkansız hale getirilir**.

Bu disiplinin Java 25 karşılığına baktığımızda, bağımlı tipin derleme zamanı güvencesini Java'da *kompakt yapıcı (compact constructor)* ve *değer nesnesi (Value Object)* sarmalamasıyla mümkün olan en yakın noktaya taşırız:

```java
// src/main/java/com/teklifakisi/shared/domain/PositiveKurus.java
package com.teklifakisi.shared.domain;

/**
 * Lean 4 PositiveKurus bağımlı tipinin Java 25 Value Object karşılığı.
 * Değişmez: amount > 0 (kuruş cinsinden).
 */
public record PositiveKurus(long amount) {
    public PositiveKurus {
        if (amount <= 0) {
            throw new IllegalArgumentException(
                "Teklif tutarı pozitif olmalıdır (kuruş): " + amount
            );
        }
    }

    public PositiveKurus add(PositiveKurus other) {
        return new PositiveKurus(Math.addExact(this.amount, other.amount));
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Lean 4'te bir teoremin "gerçekten ispatlandığından" emin olmak için en kritik korkuluk, ispat içinde `sorry` (eksik ispat yer tutucusu) veya güvenilmez özel aksiyomların bulunmamasıdır.

```bash
# 1. Tek bir Lean 4 dosyasını tip denetleyicisiyle doğrulama
lean formal/lean4/TeklifAkisi/CurryHowardIntro.lean

# 2. İspat içinde unutulmuş 'sorry' taraması (CI korkuluğu)
if grep -rn "\bsorry\b" formal/lean4/TeklifAkisi/; then
  echo "HATA: Tamamlanmamış ispat (sorry) tespit edildi!"
  exit 1
fi
```

Ayrıca bir teoremin hangi temel aksiyomlara dayandığını doğrudan Lean 4 içinde denetleyebiliriz:

```lean
-- İspatın yalnızca standart çekirdek aksiyomlarını kullandığını doğrular
#print axioms TeklifAkisi.Intro.client_equals_provider
-- Beklenen çıktı: 'TeklifAkisi.Intro.client_equals_provider' does not depend on any axioms
```

`does not depend on any axioms` çıktısı, teoremin tamamen yapıcı (constructive) mantıkla, hiçbir dış varsayım olmadan kanıtlandığını gösterir.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

### Kontrol Listesi
- [x] TLA+ (sonlu model denetimi), Z3 (SMT) ve Lean 4 (sonsuz uzayda tümevarımsal ispat) arasındaki görev dağılımı netleştirildi.
- [x] Curry-Howard eşleşmesiyle önermelerin tip, ispatların program olduğu pratik bir örnekle gösterildi.
- [x] TeklifAkışı'nın hangi çekirdek değişmezlerinin Lean 4 kapsamına alınacağı SDD spesifikasyonuyla (`specs/formal/lean4-scope.md`) sınırlandı.
- [x] `sorry` yasağı ve `#print axioms` denetimi temel CI korkuluğu olarak belirlendi.

### Sonraki Ders
Bir sonraki derste (**Ders 10.2**), `lake` derleme aracıyla `teklifakisi_proofs` Lean 4 projesini sıfırdan kuracak, Talep-Teklif durum makinesini (`RequestState` ve `Transition`) bağımlı tiplerle modelleyecek ve terminal durumlardan (`Awarded`, `Cancelled`, `Expired`) çıkış olamayacağını matematiksel olarak ispatlayacağız.
