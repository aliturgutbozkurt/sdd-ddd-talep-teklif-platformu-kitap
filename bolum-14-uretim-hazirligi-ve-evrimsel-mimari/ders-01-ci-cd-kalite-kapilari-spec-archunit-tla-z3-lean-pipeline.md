# Ders 14.1: Birleşik Kalite Kapısı (CI/CD): Spec Lint, ArchUnit, TLA+, Z3, Lean 4 ve JUnit Pipeline'ı

> **Hedef:** TeklifAkışı platformunda yapay zekâ ve insan geliştiriciler tarafından üretilen her değişikliğin üretime ulaşmadan önce spesifikasyon, matematiksel tutarlılık, eşzamanlılık güvenliği, biçimsel kanıt, mimari sınır ve entegrasyon testlerinden tek bir deterministik CI/CD boru hattında nasıl geçirileceğini tasarlamak ve uygulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Önceki 13 bölüm boyunca TeklifAkışı için güçlü bir savunma hattı kurduk: Simon Martinelli tarzı yaşayan spesifikasyonlar (SDD), Bounded Context (Sınırlı Bağlam) sınırlarını koruyan Spring Modulith ve ArchUnit kuralları, iş kurallarının mantıksal çelişkisizliğini denetleyen Z3 SMT çözücüsü, eşzamanlı teklif kabulü senaryolarını doğrulayan TLA+ TLC model denetleyicisi ve finansal değişmezleri (Invariant) ispatlayan Lean 4 teoremleri. Ancak bu doğrulama katmanları yalnızca geliştiricinin yerel makinesinde "hatırlandıkça" çalıştırılırsa, teslimat baskısı altında hızla devre dışı kalır.

Yapay zekâ ajanlarının (Claude Code vb.) yüksek hızda kod ürettiği bir geliştirme ortamında, **Harness Engineering (Koşum Takımı Mühendisliği)** prensibi gereği her kalite kontrolü deterministik, otomatik ve atlanamaz bir kapıya dönüştürülmelidir. İnsan gözüyle yapılan kod incelemesi (Code Review) hâlâ değerlidir; ancak bir ajanın gizlice bir ArchUnit kuralını esnetmesini, TLA+ modelindeki bir geçişi bozmasını veya iki spesifikasyon dosyası arasında çelişki oluşturmasını insan gözü güvenilir biçimde yakalayamaz.

Birleşik kalite kapısı tasarlarken en kritik mühendislik gerilimi **geri bildirim hızı (Feedback Latency)** ile **doğrulama derinliği** arasındadır. Tüm kapıları tek bir seri zincire dizmek 18 dakikalık bir boru hattı yaratır ve geliştirici akışını kırar. Bunun yerine katmanlı ve paralel bir **Fail-Fast (Hızlı Hata Ver)** topolojisi kurarız:

| Katman | Kapı | Yaklaşık Süre | Ne Yakalar? |
| :--- | :--- | :--- | :--- |
| Katman 0 (Ön Kontrol) | Spec Lint & Markdown Şema | ~15 sn | Eksik invariant ID, bozuk frontmatter, tanımsız aktör |
| Katman 1 (Paralel Biçimsel) | Z3 SMT + TLA+ TLC + Lean 4 | ~60-90 sn | Kural çelişkisi, deadlock/çift kabul, matematiksel hata |
| Katman 2 (Derleme & Mimari) | Maven Java 25 + ArchUnit + Modulith | ~90 sn | Derleme hatası, modül sızıntısı, döngüsel bağımlılık |
| Katman 3 (Entegrasyon) | Testcontainers (PostgreSQL) + jOOQ | ~180 sn | Gerçek SQL, Flyway göçü, Outbox ve yarış koşulları |

Bu tasarım sayesinde basit bir spesifikasyon hatası 15 saniyede reddedilir; ağır Testcontainers aşaması ise yalnızca biçimsel kanıtlar ve mimari sınırlar yeşil yandığında çalışır.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

CI/CD boru hattının kendisi de bir iş gereksinimi ve güvenlik politikasıdır. Bu nedenle TeklifAkışı deposunda `specs/ops/ci-quality-gate.md` dosyası ile birleştirme (merge) sözleşmesini açıkça tanımlarız:

```markdown
---
spec_id: OPS-CI-001
owner: platform-architecture
status: enforced
---
# Spesifikasyon: Birleşik Üretim Kalite Kapısı

## Değişmezler (Invariants)
- **INV-CI-01 (Atlanamazlık):** `main` dalına hiçbir PR, 4 doğrulama katmanının tamamı yeşil olmadan birleştirilemez.
- **INV-CI-02 (Hızlı Geri Bildirim):** Katman 0 (Spec Lint) başarısız olursa ağır JVM ve Docker işleri başlatılmaz.
- **INV-CI-03 (Deterministik Araç Sürümleri):** Java 25, Z3, TLA+ Tools, Lean 4 (elan) ve Maven sürümleri hash veya tam sürüm numarasıyla sabitlenir.
- **INV-CI-04 (İzlenebilirlik):** Her PR çalıştırması; ArchUnit raporu, Modulith dokümantasyonu ve JUnit/JaCoCo özetini artifact olarak 14 gün saklar.
```

Mimari karar olarak, **değişiklik duyarlı (path-filtered) atlama** stratejisini bilinçli biçimde **yalnızca** dokümantasyon/README değişiklikleri için sınırlıyoruz. `specs/` veya `src/` altında tek bir satır değiştiğinde bile tüm biçimsel ve mimari kapılar çalışır; çünkü bir Java servisindeki küçük bir `if` koşulu değişikliği, spesifikasyonla hizayı bozabilir.

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk olarak, spesifikasyon dosyalarının yapısal bütünlüğünü ve invariant numaralarının benzersizliğini denetleyen hafif bir `scripts/spec-lint.sh` betiği oluşturuyoruz:

```bash
#!/usr/bin/env bash
set -euo pipefail

SPEC_DIR="specs"
echo "🔍 [Katman 0] Spesifikasyon doğrulaması başlatılıyor..."

# 1. Her spec dosyasında spec_id ve status alanları bulunmalı
while IFS= read -r file; do
  if ! grep -q "^spec_id:" "$file"; then
    echo "❌ HATA: $file dosyasında 'spec_id' eksik." >&2
    exit 1
  fi
  if ! grep -q "^## Değişmezler" "$file"; then
    echo "❌ HATA: $file dosyasında '## Değişmezler' bölümü eksik." >&2
    exit 1
  fi
done < <(find "$SPEC_DIR" -name "*.md" -type f)

# 2. Tekrarlanan INV- kimliklerini yakala
DUPLICATES=$(grep -rohE "INV-[A-Z]+-[0-9]+" "$SPEC_DIR" | sort | uniq -d || true)
if [[ -n "$DUPLICATES" ]]; then
  echo "❌ HATA: Tekrarlanan Invariant kimlikleri bulundu: $DUPLICATES" >&2
  exit 1
fi

echo "✅ [Katman 0] Tüm spesifikasyonlar geçerli."
```

Ardından `.github/workflows/teklifakisi-quality-gate.yml` dosyasını tanımlıyoruz. Dikkat edilirse Katman 1'deki üç biçimsel doğrulama aracı paralel koşar ve yalnızca hepsi başarılı olduğunda Katman 2 ve Katman 3 tetiklenir:

```yaml
name: TeklifAkisi Unified Quality Gate

on:
  pull_request:
    branches: [ main ]
  push:
    branches: [ main ]

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: true

jobs:
  spec-lint:
    name: "Katman 0: Spec Lint"
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - name: Run Spec Linter
        run: bash scripts/spec-lint.sh

  z3-consistency:
    name: "Katman 1a: Z3 Kural Tutarlılığı"
    needs: [ spec-lint ]
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Install z3-solver
        run: pip install --no-cache-dir z3-solver==4.13.0.0
      - name: Verify Domain Rules with Z3
        run: python3 formal/z3/verify_bidding_rules.py

  tla-model-check:
    name: "Katman 1b: TLA+ TLC Eşzamanlılık"
    needs: [ spec-lint ]
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: "25"
      - name: Download & Run TLC
        run: |
          curl -sSL -o tla2tools.jar \
            https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar
          java -XX:+UseParallelGC -cp tla2tools.jar tlc2.TLC \
            -workers auto -deadlock \
            -config formal/tla/BidAcceptance.cfg \
            formal/tla/BidAcceptance.tla

  lean4-proofs:
    name: "Katman 1c: Lean 4 Finansal Kanıtlar"
    needs: [ spec-lint ]
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - name: Install elan & Build Lean Proofs
        working-directory: formal/lean
        run: |
          curl -sSf https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh \
            | sh -s -- -y --default-toolchain none
          export PATH="$HOME/.elan/bin:$PATH"
          lake build

  compile-and-architecture:
    name: "Katman 2: Java 25, ArchUnit & Modulith"
    needs: [ z3-consistency, tla-model-check, lean4-proofs ]
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: "25"
          cache: maven
      - name: Compile, Unit Tests & Architecture Guards
        run: |
          ./mvnw -B verify -Dgroups="unit,architecture" \
            -DfailIfNoTests=false

  integration-tests:
    name: "Katman 3: Testcontainers & Outbox IT"
    needs: [ compile-and-architecture ]
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: "25"
          cache: maven
      - name: Run Integration Tests
        run: ./mvnw -B verify -Dgroups="integration"
      - name: Upload Verification Reports
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: quality-gate-reports
          retention-days: 14
          path: |
            target/surefire-reports/
            target/failsafe-reports/
            target/spring-modulith-docs/
```

Maven tarafında Katman 2'nin mimari testleri kesinlikle çalıştırmasını garanti altına almak için `com.teklifakisi.architecture.ModularityAndGuardrailsTest` sınıfını `@Tag("architecture")` ile işaretliyoruz:

```java
package com.teklifakisi.architecture;

import com.teklifakisi.TeklifAkisiApplication;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import org.springframework.modulith.core.ApplicationModules;
import org.springframework.modulith.docs.Documenter;

@Tag("architecture")
class ModularityAndGuardrailsTest {

    private final ApplicationModules modules =
            ApplicationModules.of(TeklifAkisiApplication.class);

    @Test
    void shouldVerifyModuleBoundariesAndGenerateDocs() {
        modules.verify();
        new Documenter(modules)
                .writeModulesAsPlantUml()
                .writeIndividualModulesAsPlantUml();
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Boru hattının kendisinin zayıflatılmasını önlemek için üç kritik korkuluk uygularız:

1. **Branch Protection & CODEOWNERS:** `.github/workflows/` ve `formal/` dizinlerindeki değişiklikler için `CODEOWNERS` dosyasında `@platform-architects` onayı zorunlu kılınır. Böylece bir yapay zekâ ajanı veya geliştirici, kırmızı yanan bir Z3/ArchUnit işini YAML'dan silerek PR'ı yeşile çeviremez.
2. **Yerel Ön-Doğrulama (Local Parity):** Geliştiriciler ve Claude Code ajanları için kök dizindeki `Makefile` içinde `make gate-fast` (Katman 0 + Katman 1 + Katman 2) hedefi bulunur; PR açılmadan önce aynı komutlar yerel ortamda doğrulanır.
3. **Kırık Kanıt Testi (Negative Verification):** Boru hattını ilk kurduğunuzda, geçici bir dalda Lean 4 dosyasına kasıtlı bir `sorry` ifadesi veya ArchUnit ihlali ekleyip PR açarak ilgili kapının gerçekten kırmızıya döndüğünü doğrulayın. Lean 4 için `lakefile.lean` içinde `-DwarningAsError=true` bayrağı verilmelidir; aksi takdirde `sorry` içeren eksik kanıtlar yalnızca uyarı verip derlemeden geçebilir.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste, TeklifAkışı'nın tüm spesifikasyon, biçimsel doğrulama ve mimari korkuluklarını tek bir katmanlı GitHub Actions boru hattında birleştirdik. Artık `main` dalına giren her satır kod; **Spec Lint -> Z3 + TLA+ + Lean 4 -> Java 25 & ArchUnit -> Testcontainers** süzgecinden otomatik olarak geçmek zorundadır.

Kontrol listesi:
- [x] Spesifikasyonların yapısal bütünlüğü `spec-lint.sh` ile 15 saniyede denetleniyor.
- [x] Z3, TLA+ TLC ve Lean 4 paralel koşarak geri bildirim süresini kısaltıyor.
- [x] `CODEOWNERS` ile boru hattı ve biçimsel doğrulama dosyalarının sessizce gevşetilmesi engellendi.

Ancak yeşil yanan bir JUnit paketi ve %85 satır kapsamı (Line Coverage), testlerimizin gerçekten hata yakalayabildiğini kanıtlar mı? Bir sonraki ders olan **Ders 14.2**'de, satır kapsamı yanılgısını **PITest mutasyon testi** ile kıracak ve **Toxiproxy + Testcontainers** kullanarak veritabanı kopmaları altında Outbox dayanıklılığını kaos testleriyle sınayacağız.
