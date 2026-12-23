# Ders 1.3: Claude Code ile Harness Mühendisliği: CLAUDE.md, Skills, Hooks ve MCP

> **Hedef:** Simon Martinelli'nin **Harness Engineering** (Koşum/Çevre Mühendisliği) kavramını derinlemesine anlamak ve TeklifAkışı projesi için eksiksiz bir `CLAUDE.md` anayasası, `.claude/skills/` özel yetenekleri, otomatik derleme/ArchUnit kancaları (hooks) ve MCP sunucu yapılandırması kurmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir LLM'e ne kadar iyi bir spesifikasyon verirseniz verin, ajanın çalıştığı ortam (environment) kontrolsüzse tutarsız çıktılar kaçınılmazdır. Örneğin ajan, derleme komutunu çalıştırmadan "kod hazır" diyebilir, yanlış Java sürümü özellikleri kullanabilir veya veritabanı şemasını ezbere uydurabilir.

Simon Martinelli'nin vurguladığı **Harness Engineering (Koşum Mühendisliği)**, yapay zeka ajanının *kendisini* değil, *etrafındaki mühendislik koşum takımını* tasarlama disiplinidir. Tıpkı yüksek beygir gücüne sahip bir yarış motorunun şasi, fren ve telemetri sistemi olmadan pistte tutulamaması gibi, bir LLM de dört temel harness bileşeni olmadan kurumsal kod tabanında güvenle çalıştırılamaz:

1. **Proje Anayasası (`CLAUDE.md`):** Ajanın her oturumun başında otomatik okuduğu mimari kurallar, paket sözleşmeleri, yasaklar ve doğrulama komutları.
2. **Özel Yetenekler (`.claude/skills/`):** Tekrarlanan karmaşık görevler (örneğin yeni bir Sistem Kullanım Senaryosunu koda dökme veya Flyway migration oluşturma) için standartlaştırılmış iş akışı reçeteleri.
3. **Yaşam Döngüsü Kancaları (Hooks — `.claude/settings.json`):** Ajan bir dosyayı düzenlemeden önce (`PreToolUse`) veya düzenledikten hemen sonra (`PostToolUse`) otomatik çalışan kabuk betikleri. Ajan unutsa bile derleyici ve ArchUnit çalışır.
4. **MCP Sunucuları (Model Context Protocol):** Ajanın tahminde bulunmak yerine canlı PostgreSQL şemasını, GitHub PR'larını ve güncel resmi dokümantasyonu (Spring Modulith, jOOQ) doğrudan sorgulamasını sağlayan standart protokol köprüleri.

Harness mühendisliğinin temel getirisi şudur: **Kaliteyi ajanın "iyi niyetine" veya prompt hafızasına değil, ortamın deterministik mekanizmalarına bağlarsınız.**

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı deposunun kök dizininde yer alacak `CLAUDE.md` dosyasını tasarlarken üç ilkeye uyarız:
- **Kısa ve Bağlayıcı:** 1000 satırlık genel yazılım felsefesi yerine, ajanın her adımda uymak zorunda olduğu net, ölçülebilir kurallar yazılır.
- **Konum İşaretçileri:** Spesifikasyonların (`specs/`), mimari kararların (`specs/adrs/`) ve modüllerin tam yolları belirtilir.
- **Zorunlu Doğrulama Kapısı:** Ajanın görevi "tamamlandı" olarak işaretleyebilmesi için çalıştırması gereken komutlar açıkça tanımlanır.

Aşağıda TeklifAkışı projesinin gerçek, üretime hazır `CLAUDE.md` dosyası yer almaktadır:

```markdown
# CLAUDE.md — TeklifAkışı Mühendislik Anayasası

## Proje Özeti
TeklifAkışı, Java 25, Spring Boot 3.4+, Spring Modulith, PostgreSQL 17 ve jOOQ ile geliştirilen
komisyonsuz bir Talep-Teklif (Demand-Proposal) platformudur. Kök paket: `com.teklifakisi`.

## Kaynak Hakikat (Single Source of Truth)
- Tüm iş kuralları `specs/use-cases/` ve `specs/domain/` altındadır.
- Kodda bir iş kuralı değiştirmeden önce İLGİLİ SPEC DOSYASINI güncelle.
- Mimari kararlar `specs/adrs/` altındadır; mevcut ADR'lere aykırı kod üretme.

## Kesin Mimari Kurallar
1. **Modüler Monolit Sınırları:** `demand`, `proposal`, `contract`, `identity` modülleri birbirinin
   `internal` veya `infrastructure` paketlerine erişemez. Modüller arası iletişim yalnızca
   Spring Modulith `ApplicationEvent` veya public API portları üzerinden yapılır.
2. **Saf Domain:** `*.domain` paketlerinde Spring, JPA, Hibernate veya Jackson anotasyonu YASAKTIR.
3. **Veri Erişimi:** Okuma/yazma sorgularında tip güvenli jOOQ kullanılır; ham string SQL birleştirme YASAKTIR.
4. **Zaman Yönetimi:** `Instant.now()` doğrudan çağrılmaz; her zaman enjekte edilen `java.time.Clock` kullanılır.
5. **Tip Güvenliği:** Durum makineleri Java 25 `sealed interface` + `record` ile modellenir.

## Zorunlu Doğrulama Komutları (Her Değişiklik Sonrası)
- Derleme ve Birim Testleri: `./mvnw test`
- Mimari Korkuluklar (ArchUnit + Modulith): `./mvnw test -Dtest=*ArchitectureTest,*ModularityTest`
- Tam Doğrulama (Testcontainers dahil): `./mvnw verify`
```

## 3. Adım Adım Uygulama (TeklifAkışı)

Şimdi harness'ın diğer üç katmanını (Custom Skill, Hooks ve MCP) TeklifAkışı deposuna ekleyelim.

### Adım 3.1: Custom Skill (`.claude/skills/implement-use-case/SKILL.md`)

Geliştirici Claude Code'da `/implement-use-case UC-02` komutunu verdiğinde ajanın rastgele dosya üretmesini engellemek için standart bir yetenek (skill) dosyası tanımlarız:

```markdown
---
name: implement-use-case
description: specs/use-cases/ altındaki bir Sistem Kullanım Senaryosunu AIUP döngüsüyle uygular.
---

# Görev Akışı: Sistem Kullanım Senaryosu Uygulama

1. Verilen `UC-XX` dosyasını `specs/use-cases/` altından tam olarak oku.
2. Dosyadaki tüm `INV-*` değişmezlerini ve alternatif hata akışlarını listele.
3. Önce yalnızca etkilenen dosyaları gösteren bir uygulama planı sun; onay almadan kod yazma.
4. Plan onaylandıktan sonra şu sırayla ilerle:
   - `domain` paketi: Value Object, Entity/Aggregate, Domain Exception, Domain Event.
   - `application` paketi: `@Service` Use Case sınıfı (`Command` ve `Result` record'ları ile).
   - `infrastructure` paketi: jOOQ repository adaptörü ve REST controller.
   - `test` paketi: Her `INV-*` kuralı için ayrı `@DisplayName` ile JUnit 5 testi.
5. `./mvnw test` ve `./mvnw test -Dtest=*ArchitectureTest` komutlarını çalıştır; sıfır hata görmeden görevi bitirme.
```

### Adım 3.2: Pre/Post Tool Hooks (`.claude/settings.json`)

Ajanın Java dosyalarında yaptığı her değişiklikten sonra otomatik olarak derleme ve mimari kural denetimini tetikleyen, ayrıca `specs/adrs/` altındaki kabul edilmiş ADR'lerin silinmesini engelleyen kanca yapılandırması:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "command": "bash -c 'if echo \"$CLAUDE_TOOL_INPUT\" | grep -q \"specs/adrs/ADR-001\"; then echo \"ENGEL: Onaylanmış ADR-001 doğrudan değiştirilemez, yeni bir ADR oluşturun.\" >&2; exit 2; fi'"
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "command": "bash -c 'if echo \"$CLAUDE_TOOL_INPUT\" | grep -q \"\\.java\"; then ./mvnw test-compile -q && ./mvnw test -Dtest=ArchitectureGuardrailsTest -q; fi'"
          }
        ]
      }
    ]
  }
}
```

Burada `exit 2` kodu kritik bir mekanizmadır: `PreToolUse` kancası 2 ile döndüğünde Claude Code aracı çalıştırmayı durdurur ve hata mesajını ajana geri besler. `PostToolUse` kancası ise ajan her `.java` dosyasını kaydettiğinde sessizce (`-q`) derleme ve `ArchitectureGuardrailsTest` kontrolünü koşturur.

### Adım 3.3: MCP Sunucu Yapılandırması (`.mcp.json`)

Ajanın canlı veritabanı şemasını, GitHub PR'larını ve resmi Spring/jOOQ dokümantasyonunu gerçek zamanlı okuyabilmesi için proje köküne `.mcp.json` dosyasını ekleriz:

```json
{
  "mcpServers": {
    "postgres-teklifakisi": {
      "command": "npx",
      "args": [
        "-y",
        "@modelcontextprotocol/server-postgres",
        "postgresql://teklif_readonly:localdev@localhost:5432/teklifakisi"
      ]
    },
    "github": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": {
        "GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_TOKEN}"
      }
    },
    "context7-docs": {
      "command": "npx",
      "args": ["-y", "@upstash/context7-mcp"]
    }
  }
}
```

> **Güvenlik Notu:** PostgreSQL MCP sunucusuna her zaman **salt-okunur (`teklif_readonly`)** bir yerel geliştirme kullanıcısı tanımlanır; asla üretim veritabanı bağlantısı verilmez.

## 4. Doğrulama, Test ve Korkuluklar

`PostToolUse` kancamızın çağırdığı `ArchitectureGuardrailsTest` sınıfı, `CLAUDE.md` içindeki 2 numaralı kuralı ("`*.domain` paketlerinde Spring/JPA/Jackson yasaktır") deterministik olarak zorlar:

```java
package com.teklifakisi;

import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchRule;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

@AnalyzeClasses(packages = "com.teklifakisi", importOptions = ImportOption.DoNotIncludeTests.class)
public class ArchitectureGuardrailsTest {

    @ArchTest
    static final ArchRule domain_must_be_framework_free = noClasses()
            .that().resideInAPackage("..domain..")
            .should().dependOnClassesThat()
            .resideInAnyPackage(
                    "org.springframework..",
                    "jakarta.persistence..",
                    "com.fasterxml.jackson.."
            )
            .because("CLAUDE.md Kural 2: Domain katmanı altyapı ve framework bağımlılığı içeremez.");
}
```

Harness'ın düzgün çalıştığını doğrulamak için şu iki adımı uygulayın:

```bash
# 1. Mimari korkuluğu doğrudan çalıştırın
./mvnw test -Dtest=ArchitectureGuardrailsTest

# 2. MCP sunucu yapılandırmasının JSON geçerliliğini doğrulayın
jq empty .mcp.json .claude/settings.json && echo "Harness JSON dosyaları geçerli."
```

Eğer yapay zeka ajanı yanlışlıkla `com.teklifakisi.demand.domain.Demand` sınıfına `@Entity` eklemeye kalkarsa, `PostToolUse` kancası saniyeler içinde `ArchitectureGuardrailsTest` hatasını ajanın ekranına düşürür ve ajan hatayı insan müdahalesine gerek kalmadan kendi kendine düzeltir.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste yapay zeka ajanını güvenilir bir mühendislik ortağına dönüştüren **Harness Engineering** bileşenlerini TeklifAkışı deposuna kurduk.

**Kontrol Listesi:**
- [x] TeklifAkışı için bağlayıcı `CLAUDE.md` anayasası oluşturuldu.
- [x] `/implement-use-case` özel yeteneği (`.claude/skills/`) tanımlandı.
- [x] `PreToolUse` ve `PostToolUse` kancalarıyla otomatik derleme ve ArchUnit denetimi bağlandı.
- [x] Salt-okunur PostgreSQL, GitHub ve dokümantasyon MCP sunucuları `.mcp.json` içine eklendi.

Bir sonraki ders olan **Ders 1.4**'te, artık bu güçlü harness'ı besleyecek olan gerçek iş spesifikasyonlarını yazacağız: **TeklifAkışı** platformunun komisyonsuz iş vizyonunu ve üç çekirdek Sistem Kullanım Senaryosunu (`UC-01`, `UC-02`, `UC-03`) tam SDD formatında kaleme alacağız.
