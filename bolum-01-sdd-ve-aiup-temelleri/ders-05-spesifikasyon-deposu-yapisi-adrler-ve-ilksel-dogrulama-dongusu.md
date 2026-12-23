# Ders 1.5: Spesifikasyon Deposu Yapısı, ADR'ler ve İlk Deterministik Doğrulama Döngüsü

> **Hedef:** `specs/` dizin yapısını (`use-cases/`, `domain/`, `adrs/`, `formal/`) kurumsal standartta organize etmek, ilk Mimari Karar Kaydı olan **ADR-001**'i yazmak, spesifikasyonları doğrulayan otomatik bir şema/linter betiği kurmak ve Claude Code ile ilk uçtan uca **"Spec -> Plan -> Code -> Verify"** döngüsünü çalıştırmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Spesifikasyonların kaynak hakikat (Single Source of Truth) olabilmesi için kod ile aynı Git deposunda, aynı commit atomikliğinde ve öngörülebilir bir dizin hiyerarşisinde yaşaması gerekir. Spesifikasyonlar Confluence veya Notion gibi harici wiki araçlarında tutulduğunda iki ölümcül sorun ortaya çıkar:

1. **Bağlam Kopukluğu:** Yapay zeka ajanı (Claude Code) ve CI/CD boru hattı, harici wiki sayfalarını deterministik olarak okuyamaz veya belirli bir Git commit'iyle eşleştiremez.
2. **Sürüm Kayması:** `feature/uc-03-teklif-kabulu` dalındaki kod değişirken wiki sayfası ya erkenden güncellenir ya da hiç güncellenmez.

Bu yüzden TeklifAkışı projesinde **Docs-as-Code** ve **Specs-as-Code** yaklaşımını birleştirerek her şeyi `specs/` dizini altında dört ana klasöre ayırıyoruz:

- `specs/use-cases/`: Sistem Kullanım Senaryoları (`UC-01`, `UC-02`, `UC-03` vb.) — dışarıdan gözlemlenebilir davranış.
- `specs/domain/`: Ortak Dil (Ubiquitous Language) sözlüğü, Bounded Context haritası ve Aggregate değişmez katalogları.
- `specs/adrs/`: Mimari Karar Kayıtları (Architecture Decision Records) — *neden* bu teknolojiyi veya mimariyi seçtiğimizin değişmez kaydı.
- `specs/formal/`: Kritik eşzamanlılık ve finansal/durum makinesi kuralları için TLA+, Z3 ve Lean 4 formal doğrulama modelleri.

Dizin ağacı şu şekilde yapılandırılır:

```text
teklifakisi/
├── CLAUDE.md
├── .mcp.json
├── .claude/
│   ├── settings.json
│   └── skills/
│       └── implement-use-case/SKILL.md
├── specs/
│   ├── adrs/
│   │   └── ADR-001-moduler-monolit-java25-sdd.md
│   ├── domain/
│   │   ├── ubiquitous-language.md
│   │   └── context-map.md
│   ├── formal/
│   │   └── DemandLifecycle.tla
│   └── use-cases/
│       ├── UC-01-talep-olusturma.md
│       ├── UC-02-teklif-sunma.md
│       └── UC-03-teklif-kabulu.md
├── scripts/
│   └── lint-specs.py
└── src/
    ├── main/java/com/teklifakisi/...
    └── test/java/com/teklifakisi/...
```

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı deposundaki ilk mimari karar kaydımız olan **ADR-001**, hem ekibe hem de yapay zeka ajanına neden mikroservisler yerine **Spring Modulith tabanlı Modüler Monolit**, **Java 25** ve **SDD** seçtiğimizi açıkça bildirir.

```markdown
# ADR-001: Modüler Monolit, Java 25 ve Spec-Driven Development (SDD)

- **Durum:** Kabul Edildi (Accepted)
- **Tarih:** 2026-05-01
- **Karar Vericiler:** Mimari Kurul

## Bağlam
TeklifAkışı, başlangıç aşamasında hızla evrilen ancak yüksek veri tutarlılığı gerektiren
(tekil teklif kabulü, sözleşme başlatma, denetim izi) bir talep-teklif platformudur.
Erken aşamada dağıtık mikroservislere geçmek, ağ gecikmesi, dağıtık işlem (distributed
transaction) karmaşıklığı ve operasyonel yük getirir. Öte yandan katmansız klasik bir monolit
de yapay zeka destekli hızlı geliştirmede kısa sürede "Big Ball of Mud" yapısına dönüşür.

## Karar
1. **Mimari Stil:** Spring Boot 3.4+ ve **Spring Modulith** ile güçlü sınırları olan bir
   **Modüler Monolit** inşa edilecektir (`demand`, `proposal`, `contract`, `identity`).
2. **Dil ve Çalışma Zamanı:** **Java 25 LTS** kullanılacak; durum makineleri `sealed interface`
   ve `record`, kapsamlı hata önleme ise tip güvenliği ile sağlanacaktır.
3. **Veri Erişimi:** Şema odaklı, derleme zamanında doğrulanmış sorgular için PostgreSQL 17
   üzerinde **jOOQ** ve **Flyway** kullanılacaktır.
4. **Geliştirme Metodolojisi:** Tüm özellikler önce `specs/` altında tanımlanacak, ardından
   AIUP döngüsüyle koda dökülecektir.

## Sonuçlar
- **Olumlu:** Tek dağıtım birimi (single deployable), ACID işlem kolaylığı, ArchUnit ve
  Spring Modulith ile zorunlu modül izolasyonu, gelecekte gerektiğinde modül bazlı mikroservise
  ayrılma esnekliği.
- **Ödünleşim (Trade-off):** Modüller arası erişim disiplini CI/CD kapısında (ArchUnit)
  sıkı biçimde denetlenmek zorundadır.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

Spesifikasyonlar kaynak hakikat olduğuna göre, spesifikasyonların kendisinin de bozuk veya eksik olmasını engelleyecek bir **Spec Linter** aracına ihtiyacımız vardır. Örneğin bir geliştirici `UC-04` yazarken `İş Kuralları (Invariants)` bölümünü unutursa veya benzersiz olması gereken bir `INV-*` kimliğini kopyalarsa CI boru hattı daha kod yazılmadan uyarı vermelidir.

Aşağıdaki `scripts/lint-specs.py` betiği, `specs/use-cases/` altındaki tüm Markdown dosyalarını denetler:

```python
#!/usr/bin/env python3
"""TeklifAkışı SDD Spesifikasyon Linter'ı.
Tüm UC-*.md dosyalarının zorunlu bölümleri ve benzersiz INV-* kimliklerini içerdiğini doğrular.
"""
from pathlib import Path
import re
import sys

SPECS_DIR = Path("specs/use-cases")
REQUIRED_SECTIONS = [
    "- **Kimlik:**",
    "- **Birincil Aktör:**",
    "- **Önkoşullar:**",
    "- **Ana Başarı Akışı:**",
    "- **Alternatif / Hata Akışları:**",
]
INV_PATTERN = re.compile(r"\*\*(INV-[A-Z]+-\d{2})\*\*")


def lint_use_cases() -> int:
    errors: list[str] = []
    seen_invariants: dict[str, str] = {}

    files = sorted(SPECS_DIR.glob("UC-*.md"))
    if not files:
        print("HATA: specs/use-cases/ altında hiç UC-*.md dosyası bulunamadı.")
        return 1

    for path in files:
        content = path.read_text(encoding="utf-8")
        for section in REQUIRED_SECTIONS:
            if section not in content:
                errors.append(f"{path}: Eksik zorunlu bölüm -> {section}")

        invariants = INV_PATTERN.findall(content)
        if not invariants:
            errors.append(f"{path}: En az bir INV-* iş kuralı tanımlanmalıdır.")

        for inv in invariants:
            if inv in seen_invariants:
                errors.append(
                    f"{path}: Çakışan invariant kimliği {inv} "
                    f"(ilk tanım: {seen_invariants[inv]})"
                )
            seen_invariants[inv] = str(path)

    if errors:
        print("SPEC LINT BAŞARISIZ:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print(f"SPEC LINT BAŞARILI: {len(files)} kullanım senaryosu, {len(seen_invariants)} benzersiz invariant doğrulandı.")
    return 0


if __name__ == "__main__":
    sys.exit(lint_use_cases())
```

### İlk "Spec -> Plan -> Code -> Verify" Döngüsünü Çalıştırmak

Artık tüm parçalar (Harness, `CLAUDE.md`, `UC-01..03`, `ADR-001` ve `lint-specs.py`) yerli yerinde. Şimdi Claude Code ile ilk uçtan uca AIUP döngüsünü çalıştıralım:

```bash
# 1. SPEC: Önce spesifikasyon deposunun geçerliliğini doğrula
python3 scripts/lint-specs.py

# 2. PLAN & CODE: Claude Code'u /implement-use-case skill'i ile başlat
claude "specs/use-cases/UC-01-talep-olusturma.md dosyasını /implement-use-case akışına göre uygula. Önce planı sun."
```

Ajanın üreteceği plan örneği:
1. `com.teklifakisi.demand.domain`: `Demand`, `DemandStatus`, `BudgetRange`, `ExpirationWindow`, `DemandPublishedEvent`.
2. `com.teklifakisi.demand.application`: `CreateDemandUseCase` (`Command`, `Result`).
3. `com.teklifakisi.demand.infrastructure`: `JooqDemandRepository`, `DemandController` (`POST /api/v1/demands`).
4. `src/test/java/com/teklifakisi/demand`: `ExpirationWindowTest`, `BudgetRangeTest`, `CreateDemandUseCaseTest`.

Planı onayladığınızda ajan kodu yazar, `PostToolUse` kancası her `.java` kaydında derleme ve ArchUnit denetimini çalıştırır.

## 4. Doğrulama, Test ve Korkuluklar

Tek bir yerel komut ve CI/CD adımıyla tüm doğrulama kapılarını (Spec Lint -> Derleme -> Birim Testleri -> Mimari Korkuluklar) art arda koşturan GitHub Actions iş akışımız (`.github/workflows/sdd-verify.yml`):

```yaml
name: TeklifAkışı SDD Doğrulama Kapısı

on:
  pull_request:
    branches: [main]
  push:
    branches: [main]

jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Spesifikasyon Şema ve Invariant Denetimi
        run: python3 scripts/lint-specs.py

      - name: Java 25 Kurulumu
        uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: "25"
          cache: maven

      - name: Derleme, Birim Testleri ve ArchUnit Korkulukları
        run: ./mvnw verify
```

Bu boru hattı sayesinde depoya giren her Pull Request üçlü bir kalkanla korunur:
1. Spesifikasyon şeması geçersizse veya iki senaryo aynı `INV-*` kodunu kullanıyorsa **build daha Java başlamadan kırılır**.
2. Domain katmanına framework sızmışsa veya modül sınırı delinmişse **ArchUnit kırılır**.
3. Herhangi bir kullanım senaryosu değişmezi bozulmuşsa **JUnit 5 / Testcontainers kırılır**.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bölüm 1 boyunca vibe coding'in tuzaklarından kurtulup Simon Martinelli'nin SDD ve AIUP disiplinini, Claude Code Harness Mühendisliğini, TeklifAkışı'nın çekirdek kullanım senaryolarını ve otomatik doğrulama kapısını uçtan uca inşa ettik.

**Bölüm 1 Tamamlama Kontrol Listesi:**
- [x] SDD ve AIUP yaşam döngüsü (`Spec -> Plan -> Code -> Verify`) kuruldu.
- [x] `CLAUDE.md`, `.claude/skills/`, `PreToolUse`/`PostToolUse` hooks ve `.mcp.json` yapılandırıldı.
- [x] `UC-01`, `UC-02`, `UC-03` ve `ADR-001` `specs/` deposuna işlendi.
- [x] `scripts/lint-specs.py` ve `.github/workflows/sdd-verify.yml` ile ilk deterministik CI kapısı aktifleştirildi.

**Bölüm 2 (Stratejik ve Taktiksel Domain-Driven Design)** ile birlikte, yazdığımız bu spesifikasyonlardan yola çıkarak TeklifAkışı'nın **Event Storming** çalışmasını yapacak, **Bounded Context** sınırlarını (Demand, Proposal, Contract, Identity) çizecek ve saf Java 25 Aggregate Root tasarımlarını derinleştireceğiz.
