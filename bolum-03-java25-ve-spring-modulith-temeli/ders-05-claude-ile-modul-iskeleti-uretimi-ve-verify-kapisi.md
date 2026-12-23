# Ders 3.5: Claude Code ile Modül İskeleti Üretimi ve `ApplicationModules.verify()` Kapısı

> **Hedef:** SDD spesifikasyonunu girdi olarak verip Claude Code'a TeklifAkışı modül iskeletini ürettirmek, `ModularityTest` (`ApplicationModules.verify()`) mimari kapısını devreye almak ve bir sınır ihlali oluştuğunda yapay zekâ ajanının bu geri bildirimle kendi kodunu nasıl otonom biçimde düzelttiğini (self-healing loop) görmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Yapay zekâ kodlama ajanları (Claude Code vb.) tek seferde yüzlerce satır Java kodu üretebilir; ancak **korkuluksuz (unguarded)** bir ajan mimari açıdan tehlikelidir. Bir LLM, `proposals` modülünde teklif doğrulaması yaparken "en hızlı çözüm" olarak doğrudan `com.teklifakisi.requests.internal.ServiceRequestJooqRepository` sınıfını enjekte etmeye meyillidir. Eğer projede otomatik bir mimari kapı yoksa, bu gizli sınır ihlali birkaç sprint içinde tüm modüler monoliti spagettiye çevirir.

**Harness Engineering (Koşum Mühendisliği)** yaklaşımında mühendisin görevi her satırı elle yazmak değil; ajan için:
1. Net bir **SDD spesifikasyonu** (`specs/modul-iskeleti.md` ve `CLAUDE.md`),
2. Deterministik bir **doğrulama kapısı** (`mvn test -Dtest=ModularityTest`),
3. Hata çıktısını ajana geri besleyen bir **kapalı geri bildirim döngüsü (closed-loop feedback)**

kurmaktır. `ApplicationModules.verify()` tam da bu döngü için mükemmel bir deterministik hakemdir: Hangi paketin, hangi satırda, hangi modül kuralını ihlal ettiğini açıkça raporlar ve ajan bu raporu okuyarak mimariyi bozmadan kendi hatasını düzeltir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Claude Code oturumunu başlatmadan önce proje kökündeki `CLAUDE.md` ve görev spesifikasyonunu (`specs/ch03-module-scaffold.md`) hazırlıyoruz:

```markdown
# Görev Spesifikasyonu: specs/ch03-module-scaffold.md

## Amaç
TeklifAkışı projesi için `contracts` ve `reputation` modüllerinin iskeletini
Spring Modulith kurallarına uygun olarak üret.

## Gereksinimler
1. `contracts` modülü:
   - `package-info.java`: `allowedDependencies = { "shared", "proposals" }`
   - Kök pakette `ContractSigned(UUID contractId, UUID requestId, UUID providerId, Instant signedAt)`
     record olayı.
   - `internal` paketinde `SignContractUseCase` (package-private) ve `ProposalAcceptedListener`.
2. `reputation` modülü:
   - `package-info.java`: `allowedDependencies = { "shared", "contracts" }`
   - `scoring` alt paketinde `@NamedInterface("scoring")` ile dışa açılmış
     `ProviderTrustScoreQuery` arayüzü.
   - `internal` paketinde `ContractSigned` olayını dinleyen `ReputationUpdateListener`.

## Kabul Kriteri (Zorunlu Kapı)
- `mvn test -Dtest=ModularityTest` sıfır hata ile geçmelidir.
- Hiçbir `internal` paket başka bir modülden import edilmeyecektir.
```

Claude Code'a verdiğimiz odaklanmış istem (prompt):

```markdown
`specs/ch03-module-scaffold.md` spesifikasyonunu ve `CLAUDE.md` kurallarını oku.
`contracts` ve `reputation` modüllerinin iskeletini Java 25 kayıtları (records)
ve Spring Modulith anotasyonlarıyla oluştur.
İşin bittiğinde `mvn test -Dtest=ModularityTest` komutunu çalıştır; herhangi
bir mimari ihlal çıkarsa spesifikasyona uygun şekilde düzelt ve tekrar doğrula.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Mimari Kapı: `ModularityTest`

Önce ajanın kaçamayacağı, tüm 8 modülü ve izin verilen bağımlılıkları denetleyen test sınıfını oluşturuyoruz (`src/test/java/com/teklifakisi/ModularityTest.java`):

```java
package com.teklifakisi;

import org.junit.jupiter.api.Test;
import org.springframework.modulith.core.ApplicationModules;
import org.springframework.modulith.docs.Documenter;

class ModularityTest {

    private static final ApplicationModules MODULES =
            ApplicationModules.of(TeklifAkisiApplication.class);

    @Test
    void verifiesModularStructure() {
        MODULES.verify();
    }

    @Test
    void createsModuleDocumentation() {
        new Documenter(MODULES)
                .writeDocumentation()
                .writeIndividualModulesAsPlantUml();
    }
}
```

### 3.2. Gerçekçi Senaryo: İlk İhlalin Yakalanması

Diyelim ki Claude Code (veya ekipten bir geliştirici) `reputation` modülündeki `ReputationUpdateListener` sınıfını yazarken, tedarikçinin sözleşme tutarını öğrenmek için kısa yol seçti ve `contracts.internal` içindeki repository'yi doğrudan import etti:

```java
// HATALI KOD — Mimari sınır ihlali!
package com.teklifakisi.reputation.internal;

import com.teklifakisi.contracts.ContractSigned;
import com.teklifakisi.contracts.internal.ContractJooqRepository; // <-- YASAKLI ERİŞİM!
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Component;

@Component
class ReputationUpdateListener {

    private final ContractJooqRepository contractRepository;

    ReputationUpdateListener(ContractJooqRepository contractRepository) {
        this.contractRepository = contractRepository;
    }

    @ApplicationModuleListener
    void on(ContractSigned event) {
        var amount = contractRepository.findTotalAmount(event.contractId());
        // Güven puanı güncelleme...
    }
}
```

Claude Code hemen ardından doğrulama kapısını çalıştırır:

```bash
mvn test -Dtest=ModularityTest
```

Spring Modulith (ArchUnit motoru üzerinden) milisaniyeler içinde derlemeyi kırar ve şu kesin hata raporunu üretir:

```text
org.springframework.modulith.core.Violations:
- Module 'reputation' depends on non-exposed type
  com.teklifakisi.contracts.internal.ContractJooqRepository
  within module 'contracts'!
  ReputationUpdateListener.<init>(ContractJooqRepository) calls
  ContractJooqRepository in (ReputationUpdateListener.java:14)
```

### 3.3. Claude Code'un Otomatik Kendi Kendini Düzeltmesi

Bu hata çıktısını alan Claude Code, problemi iki seçenekle analiz eder: ya `contracts` modülünden bir `@NamedInterface` sorgusu açacak ya da (daha iyi bir DDD/olay-odaklı çözüm olarak) `ContractSigned` olayını zenginleştirip (*Event-Carried State Transfer*) `contractAmount` bilgisini olayın kendisine ekleyecektir.

Ajan spesifikasyondaki gevşek bağlılık ilkesini koruyarak `ContractSigned` olayını günceller ve `contracts.internal` bağımlılığını tamamen kaldırır:

```java
package com.teklifakisi.contracts;

import com.teklifakisi.shared.Money;
import java.time.Instant;
import java.util.UUID;

public record ContractSigned(
        UUID contractId,
        UUID requestId,
        UUID providerId,
        Money contractAmount,
        Instant signedAt
) {
}
```

```java
package com.teklifakisi.reputation.internal;

import com.teklifakisi.contracts.ContractSigned;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Component;

@Component
class ReputationUpdateListener {

    private final TrustScoreCalculator calculator;

    ReputationUpdateListener(TrustScoreCalculator calculator) {
        this.calculator = calculator;
    }

    @ApplicationModuleListener
    void on(ContractSigned event) {
        calculator.recordSignedContract(
                event.providerId(),
                event.contractId(),
                event.contractAmount()
        );
    }
}
```

Ajan yeniden `mvn test -Dtest=ModularityTest` komutunu koşar:

```text
[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0
[INFO] BUILD SUCCESS
```

## 4. Doğrulama, Test ve Korkuluklar

Bu mekanizmanın yalnızca geliştirici makinesinde değil, her Pull Request'te otomatik çalışması için GitHub Actions veya yerel pre-commit/hook (`.claude/settings.json` içinde `PostToolUse` hook) katmanına bağlanır:

```yaml
# .github/workflows/ci-modularity-gate.yml
name: TeklifAkisi Modularity Gate
on: [push, pull_request]

jobs:
  verify-modules:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: '25'
      - name: Run Spring Modulith Verification Gate
        run: mvn -B test -Dtest=ModularityTest
```

Bu kapı sayesinde:
- İnsan veya yapay zekâ fark etmeksizin hiç kimse `internal` paket sınırını delen bir kodu `main` dalına birleştiremez.
- `target/spring-modulith-docs/` altında her derlemede güncel PlantUML bileşen diyagramları ve modül canvas dokümanları otomatik üretilir; dokümantasyon asla koddan kopmaz.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bölüm 3 boyunca TeklifAkışı'nın sarsılmaz temelini kurduk:
- [x] **Ders 3.1:** Erken mikroservis yerine modüler monolit ve Spring Modulith felsefesini ADR-001 ile sabitledik.
- [x] **Ders 3.2:** Java 25 LTS özellikleriyle (Records, Sealed Interfaces, Exhaustive Switch, JEP 513, Scoped Values) domain kurallarını tip sistemine gömdük.
- [x] **Ders 3.3:** 8 Bounded Context paket düzenini, `pom.xml` dosyasını, `@ApplicationModule` ve `@NamedInterface` sözleşmelerini kurduk.
- [x] **Ders 3.4:** Event Publication Registry ve Transactional Outbox ile kayıpsız asenkron olay mimarisini devreye aldık.
- [x] **Ders 3.5:** Claude Code'a SDD üzerinden modül ürettirip `ApplicationModules.verify()` ile kendi kendini düzelten (self-healing) mimari kapıyı çalıştırdık.

Artık elimizde Java 25 üzerinde çalışan, sınırları bytecode düzeyinde korunan ve olay tabanlı haberleşen bir modüler monolit iskeleti var. **Bölüm 4**'te kalıcılık katmanına inecek; PostgreSQL şema tasarımı, Flyway göçleri, **jOOQ** ile tip güvenli SQL sorguları ve **Testcontainers** ile gerçek veritabanı üzerinde sıfır-mock entegrasyon testlerini inşa edeceğiz.
