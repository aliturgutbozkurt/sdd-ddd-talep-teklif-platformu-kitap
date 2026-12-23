# Ders 10.5: Lean 4 İspatlarından Java 25 Tip Güvenli Tasarıma (Sealed Interfaces & Exhaustive Switch) Köprü

> **Hedef:** Lean 4'te ispatladığımız `inductive` durum tiplerini ve geçiş ilişkilerini Java 25'in `sealed interface`, `record` ve `exhaustive switch` ifadelerine birebir çevirmek; *"Make Illegal States Unrepresentable"* ilkesiyle derleme zamanı güvenliği sağlamak ve Claude Code ile `lake build` -> Java 25 üretim boru hattını standartlaştırmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Lean 4'te mükemmel teoremler ispatlayıp ardından Java tarafında `String status` ve `Long nullableWinnerQuoteId` gibi gevşek tipler kullanırsak, matematiksel ispat ile üretim kodu arasında tehlikeli bir **anlamsal boşluk (semantic gap)** doğar. Bu boşluğu kapatmanın yolu, Yaron Minsky'nin meşhur ilkesidir: **"Make Illegal States Unrepresentable" (Geçersiz Durumları Temsil Edilemez Kıl).**

Java 25, cebirsel veri tiplerini (Algebraic Data Types — ADT) dilin birinci sınıf özelliği olarak destekler. Lean 4'teki yapılarla Java 25 karşılıkları arasında neredeyse birebir (izomorfik) bir eşleşme vardır:

| Lean 4 Yapısı | Java 25 Karşılığı | Sağladığı Derleme Zamanı Güvencesi |
| :--- | :--- | :--- |
| `inductive RequestState` | `sealed interface RequestState permits ...` | Kapalı durum kümesi; izinsiz alt sınıf eklenemez |
| Yapıcı argümanları (`Awarded qid`) | `record Awarded(QuoteId winnerId, ...)` | Yalnızca `Awarded` durumunda `winnerId` vardır; `null` olamaz |
| `match s with \| ...` | `switch (state)` (exhaustive, `default` yok!) | Yeni durum eklendiğinde tüm `switch`'ler derleme hatası verir |
| `Transition s₁ s₂` | Duruma özel metotlar (`OpenForQuotes.award(...)`) | `Awarded` üzerinde `cancel()` veya `publish()` metodu **yoktur** |
| `{ n : Nat // n > 0 }` | `record PositiveKurus(long value)` (compact ctor) | Geçersiz tutarlı nesne bellekte yaşayamaz |

Özellikle dördüncü satıra dikkat edin: Eğer `Awarded` kaydında `publish()` veya `cancel()` metodu *hiç tanımlanmamışsa*, Ders 10.2'de ispatladığımız `no_exit_from_awarded` teoremi Java 25 derleyicisi (`javac`) tarafından da doğrudan zorlanır!

## 2. Spesifikasyon (SDD) ve Claude Code Harness Etkileşimi

Claude Code gibi bir yapay zeka ajanının Lean 4 ispatlarını bozmadan Java 25 domain katmanını üretmesi için proje kökündeki `CLAUDE.md` veya görev isteminde kesin bir **İspat-Önce (Proof-First) Harness Protokolü** tanımlarız:

```markdown
<!-- .claude/prompts/lean4-to-java25-bridge.md -->
# Görev: Lean 4 Spesifikasyonundan Java 25 Sealed Domain Modeli Üretimi

## Zorunlu Yürütme Sırası
1. Önce `formal/lean4/TeklifAkisi/RequestStateMachine.lean` dosyasını oku ve
   `cd formal/lean4 && lake build` komutunu çalıştır. Derleme başarısızsa DUR.
2. `RequestState` indüktif tipini `com.teklifakisi.request.domain.RequestState`
   paketinde `sealed interface` olarak birebir modelle.
3. Terminal durumlar (`Awarded`, `Cancelled`, `Expired`) üzerinde hiçbir
   geçiş metodu tanımlama (`no_exit_from_terminal` teoremi gereği).
4. Tüm `switch` ifadelerinde `default:` dalı KULLANMA (exhaustive matching zorunlu).
5. `mvn test -Dtest=RequestStateMachineTest` ve ArchUnit kurallarını çalıştırıp
   yeşil olduğunu doğrula.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

Şimdi Lean 4'teki `RequestState` ve `Transition` tanımlarını Java 25'te `com.teklifakisi.request.domain` paketi altına birebir taşıyalım.

```java
// src/main/java/com/teklifakisi/request/domain/RequestState.java
package com.teklifakisi.request.domain;

import java.time.Instant;
import java.util.Objects;
import java.util.UUID;

/**
 * Lean 4: TeklifAkisi.Request.RequestState ve Transition ilişkilerinin
 * Java 25 tip-güvenli (Make Illegal States Unrepresentable) karşılığı.
 */
public sealed interface RequestState
        permits RequestState.Draft,
                RequestState.OpenForQuotes,
                RequestState.UnderReview,
                RequestState.Awarded,
                RequestState.Cancelled,
                RequestState.Expired {

    UUID requestId();
    long revision();

    /** Terminal durum kontrolü — default dalı olmadan exhaustive switch. */
    default boolean isTerminal() {
        return switch (this) {
            case Draft _, OpenForQuotes _, UnderReview _ -> false;
            case Awarded _, Cancelled _, Expired _       -> true;
        };
    }

    // --- Aktif Durumlar (Yalnızca Lean 4 Transition yapıcılarına karşılık gelen metotlar) ---

    record Draft(UUID requestId, long revision, String title) implements RequestState {
        public Draft {
            Objects.requireNonNull(requestId, "requestId boş olamaz");
            if (revision < 0) throw new IllegalArgumentException("revision >= 0 olmalı");
            if (title == null || title.isBlank()) throw new IllegalArgumentException("title boş olamaz");
        }

        /** Lean 4: Transition.publish */
        public OpenForQuotes publish(Instant publishedAt, Instant expiresAt) {
            if (!expiresAt.isAfter(publishedAt)) {
                throw new IllegalArgumentException("Bitiş zamanı yayın zamanından sonra olmalı");
            }
            return new OpenForQuotes(requestId, revision + 1, publishedAt, expiresAt);
        }

        /** Lean 4: Transition.cancelDraft */
        public Cancelled cancel(String reason, Instant cancelledAt) {
            return new Cancelled(requestId, revision + 1, reason, cancelledAt);
        }
    }

    record OpenForQuotes(
            UUID requestId,
            long revision,
            Instant publishedAt,
            Instant expiresAt) implements RequestState {

        /** Lean 4: Transition.closeBidding */
        public UnderReview closeBidding(Instant closedAt) {
            return new UnderReview(requestId, revision + 1, closedAt);
        }

        /** Lean 4: Transition.directAward */
        public Awarded directAward(UUID winningQuoteId, long agreedKurus, Instant awardedAt) {
            if (agreedKurus <= 0) throw new IllegalArgumentException("Tutar pozitif olmalı");
            return new Awarded(requestId, revision + 1, winningQuoteId, agreedKurus, awardedAt);
        }

        /** Lean 4: Transition.cancelOpen */
        public Cancelled cancel(String reason, Instant cancelledAt) {
            return new Cancelled(requestId, revision + 1, reason, cancelledAt);
        }

        /** Lean 4: Transition.expireOpen */
        public Expired expire(Instant expiredAt) {
            return new Expired(requestId, revision + 1, expiredAt);
        }
    }

    record UnderReview(UUID requestId, long revision, Instant closedAt) implements RequestState {

        /** Lean 4: Transition.awardReview */
        public Awarded award(UUID winningQuoteId, long agreedKurus, Instant awardedAt) {
            if (agreedKurus <= 0) throw new IllegalArgumentException("Tutar pozitif olmalı");
            return new Awarded(requestId, revision + 1, winningQuoteId, agreedKurus, awardedAt);
        }

        /** Lean 4: Transition.cancelReview */
        public Cancelled cancel(String reason, Instant cancelledAt) {
            return new Cancelled(requestId, revision + 1, reason, cancelledAt);
        }

        /** Lean 4: Transition.expireReview */
        public Expired expire(Instant expiredAt) {
            return new Expired(requestId, revision + 1, expiredAt);
        }
    }

    // --- Terminal Durumlar: Hiçbir geçiş metodu içermez (no_exit_from_terminal) ---

    record Awarded(
            UUID requestId,
            long revision,
            UUID winningQuoteId,
            long agreedKurus,
            Instant awardedAt) implements RequestState {
        public Awarded {
            Objects.requireNonNull(winningQuoteId, "Kazanan teklif kimliği zorunludur");
            if (agreedKurus <= 0) throw new IllegalArgumentException("agreedKurus > 0 olmalı");
        }
    }

    record Cancelled(
            UUID requestId,
            long revision,
            String reason,
            Instant cancelledAt) implements RequestState {}

    record Expired(
            UUID requestId,
            long revision,
            Instant expiredAt) implements RequestState {}
}
```

Şimdi bu kapalı durum modelini tüketen bir uygulama servisinin (`RequestSummaryMapper`) `exhaustive switch` ve Java 25 unnamed patterns (`_`) ile nasıl temiz ve hatasız yazıldığına bakalım:

```java
// src/main/java/com/teklifakisi/request/application/RequestStatusView.java
package com.teklifakisi.request.application;

import com.teklifakisi.request.domain.RequestState;

public final class RequestStatusView {

    public static String describe(RequestState state) {
        // default dalı YOKTUR: Yeni bir RequestState alt tipi eklenirse
        // derleyici bu satırda anında hata verir.
        return switch (state) {
            case RequestState.Draft d ->
                "Taslak: " + d.title();
            case RequestState.OpenForQuotes o ->
                "Tekliflere Açık (Son Tarih: " + o.expiresAt() + ")";
            case RequestState.UnderReview _ ->
                "Teklifler İnceleniyor";
            case RequestState.Awarded a ->
                "Onaylandı — Kazanan Teklif: " + a.winningQuoteId()
                + " (" + (a.agreedKurus() / 100.0) + " TL, %0 Komisyon)";
            case RequestState.Cancelled c ->
                "İptal Edildi: " + c.reason();
            case RequestState.Expired _ ->
                "Süresi Doldu";
        };
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Lean 4'teki `no_exit_from_terminal` teoreminin Java 25 kod tabanında da zamanla delinmemesi için **ArchUnit** mimari testi yazıyoruz. Bu test, terminal kayıt sınıflarının (`Awarded`, `Cancelled`, `Expired`) başka bir `RequestState` döndüren hiçbir metot barındırmadığını CI aşamasında denetler:

```java
// src/test/java/com/teklifakisi/architecture/FormalBridgeArchTest.java
package com.teklifakisi.architecture;

import com.teklifakisi.request.domain.RequestState;
import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchRule;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noMethods;

@AnalyzeClasses(packages = "com.teklifakisi.request.domain")
class FormalBridgeArchTest {

    @ArchTest
    static final ArchRule terminalStatesMustNotDeclareTransitionMethods =
        noMethods()
            .that().areDeclaredInClassesThat().areAssignableTo(RequestState.Awarded.class)
            .or().areDeclaredInClassesThat().areAssignableTo(RequestState.Cancelled.class)
            .or().areDeclaredInClassesThat().areAssignableTo(RequestState.Expired.class)
            .should().haveRawReturnType(RequestState.class)
            .because("Lean 4 no_exit_from_terminal teoremi gereği terminal durumlar geçiş üretemez");
}
```

Tek bir komutla tüm doğrulama zincirini (Lean 4 ispatı + Java 25 derlemesi + ArchUnit + jqwik) çalıştıran yerel harness betiği:

```bash
#!/usr/bin/env bash
set -euo pipefail

echo "1/3 Lean 4 ispatları doğrulanıyor..."
(cd formal/lean4 && lake build)
if grep -rn "\bsorry\b" formal/lean4/TeklifAkisi/; then
  echo "HATA: Eksik ispat (sorry) bulundu!" && exit 1
fi

echo "2/3 Java 25 domain ve özellik tabanlı testler çalışıyor..."
./mvnw test -Dtest="RequestStateMachineTest,EscrowConservationPropertyTest,FormalBridgeArchTest"

echo "3/3 Tüm biçimsel ve mimari korkuluklar BAŞARILI."
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

### Kontrol Listesi
- [x] Lean 4 `inductive` tipleri ile Java 25 `sealed interface` + `record` + exhaustive `switch` arasında birebir köprü kuruldu.
- [x] Terminal durumlardan (`Awarded`, `Cancelled`, `Expired`) geçiş yapılamayacağı Java 25 derleme zamanı tip sistemiyle zorlandı.
- [x] ArchUnit testiyle terminal sınıflara sonradan geçiş metodu eklenmesi engellendi.
- [x] Claude Code için `lake build` -> Java 25 üretim -> test doğrulama disiplini tanımlandı.

### Sonraki Bölüm
Bölüm 10 ile birlikte TeklifAkışı'nın **biçimsel doğrulama üçlüsünü (TLA+ -> Z3 -> Lean 4)** tamamladık ve matematiksel ispatları doğrudan Java 25 tip sistemine bağladık. Bir sonraki bölümde, bu yüksek güvenceli çekirdek domain'in dış dünyaya nasıl açıldığını, **REST/UI entegrasyonu, gözlemlenebilirlik (Observability) ve üretime çıkış (Production Readiness)** pratiklerini adım adım inşa edeceğiz.
