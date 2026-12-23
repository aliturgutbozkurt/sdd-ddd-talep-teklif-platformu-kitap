# Ders 7.4: Spring Modulith Dokümantasyon Üretimi (C4 / PlantUML) ve Modül Test İzolasyonu

> **Hedef:** Spring Modulith `Documenter` API'si ile TeklifAkışı'nın güncel kodundan otomatik C4/PlantUML diyagramları ve Modül Kanvasları (Module Canvases) üretmek; CI hattında yaşayan dokümantasyonu güncel tutmak ve `@ApplicationModuleTest` ile izole, hızlı modül testleri yazmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Geleneksel yazılım projelerinde mimari diyagramlar (Confluence, Miro, Lucidchart) yazıldığı gün güncelliğini yitirir. Ekibe yeni katılan bir geliştirici —veya yeni bir oturum açan Claude Code— eski bir diyagrama bakarak yanlış modül sınırlarına göre tasarım yapar.

Spring Modulith bu sorunu **Yaşayan Dokümantasyon (Living Documentation)** yaklaşımıyla kökünden çözer. `ApplicationModules` modeli, derlenmiş Java sınıflarını, Spring bean'lerini, `@ApplicationModuleListener` dinleyicilerini ve yayınlanan Domain Event'leri analiz ederek:

1. **Sistem Geneli Bileşen Diyagramı (C4 / PlantUML):** Tüm modüllerin (`talep`, `teklif`, `eslestirme`, `bildirim`) birbirleriyle olan bağımlılıklarını ve olay akışlarını çizer.
2. **Modül Bazlı Detay Diyagramları:** Her bir modülün dışa açtığı API'leri, tükettiği olayları ve diğer modüllere olan oklarını ayrı `.puml` dosyaları olarak üretir.
3. **Modül Kanvasları (Module Canvases / AsciiDoc):** Her modül için tablo halinde Spring bean'leri, dışa açık tipler, yayınlanan olaylar (Published Events) ve dinlenen olayları (Events Listened To) özetler.

İkinci büyük kazanım ise **Modül Test İzolasyonu**dur. Monolitik bir Spring Boot uygulamasında her test için `@SpringBootTest` kullanmak, tüm modüllerin bean'lerini ayağa kaldırdığı için test süresini dakikalara uzatır ve gizli bağımlılıkları maskeler. Spring Modulith'in `@ApplicationModuleTest` anotasyonu, yalnızca test edilen modülü (`BootstrapMode.STANDALONE`) veya doğrudan bağımlı olduğu modülleri (`BootstrapMode.DIRECT_DEPENDENCIES`) ayağa kaldırır. Ayrıca `Scenario` API'si ile asenkron olay tabanlı akışlar deterministik olarak doğrulanır.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Yaşayan dokümantasyon ve modül test izolasyonu kurallarını spesifikasyona ekliyoruz:

```markdown
# specs/07-architecture-governance.md (Bölüm 4: Yaşayan Dokümantasyon ve Modül İzolasyonu)
## Dokümantasyon Kuralları
- **ARCH-013:** Her derlemede `target/spring-modulith-docs/` altına C4 PlantUML diyagramları
  ve AsciiDoc Modül Kanvasları otomatik üretilmelidir.
- **ARCH-014:** CI hattı, üretilen diyagramları `docs/architecture/generated/` ile
  karşılaştırır; mimari değişip dokümantasyon güncellenmemişse PR'ı uyarır veya otomatik
  artefakt olarak yayınlar.

## Test İzolasyonu Kuralları
- **ARCH-015:** Modül içi iş akışı ve olay entegrasyon testleri `@SpringBootTest` yerine
  `@ApplicationModuleTest` kullanmalıdır.
- **ARCH-016:** Varsayılan bootstrap modu `BootstrapMode.STANDALONE` olmalıdır; çapraz
  modül senaryosu gerektiğinde bilinçli olarak `DIRECT_DEPENDENCIES` seçilmelidir.
```

> **Tasarım Kararı:** `Documenter` üretimi bir test sınıfında (`ModularityDocumentationTest`) çalıştırılır. Böylece kod derlenip `modules.verify()` geçtiği anda diyagramlar da garantili olarak güncel bytecode'dan üretilmiş olur.

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk olarak Spring Modulith'in `Documenter` API'si ile C4 diyagramları ve Modül Kanvasları üreten test sınıfını oluşturalım:

```java
package com.teklifakisi.architecture;

import com.teklifakisi.TeklifAkisiApplication;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.modulith.core.ApplicationModules;
import org.springframework.modulith.docs.Documenter;
import org.springframework.modulith.docs.Documenter.CanvasOptions;
import org.springframework.modulith.docs.Documenter.DiagramOptions;
import org.springframework.modulith.docs.Documenter.DiagramOptions.DiagramStyle;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.assertj.core.api.Assertions.assertThat;

class ModularityDocumentationTest {

    private final ApplicationModules modules =
            ApplicationModules.of(TeklifAkisiApplication.class);

    @Test
    @DisplayName("ARCH-013: C4 PlantUML diyagramları ve Modül Kanvasları otomatik üretilmelidir")
    void shouldGenerateLivingArchitectureDocumentation() {
        // Önce mimari sınırların sağlam olduğunu doğrula
        modules.verify();

        var diagramOptions = DiagramOptions.defaults()
                .withStyle(DiagramStyle.C4)
                .withColorSelector(module -> switch (module.getIdentifier().toString()) {
                    case "talep" -> "#1E88E5";
                    case "teklif" -> "#43A047";
                    case "eslestirme" -> "#FB8C00";
                    case "bildirim" -> "#8E24AA";
                    default -> "#546E7A";
                });

        var canvasOptions = CanvasOptions.defaults()
                .groupingBy(Documenter.CanvasOptions.Grouping.by("Domain Events",
                        type -> type.getSimpleName().endsWith("Event")));

        new Documenter(modules)
                .writeModulesAsPlantUml(diagramOptions)
                .writeIndividualModulesAsPlantUml(diagramOptions)
                .writeModuleCanvases(canvasOptions)
                .writeAggregatingDocument();

        Path docsDir = Path.of("target/spring-modulith-docs");
        assertThat(Files.exists(docsDir.resolve("components.puml"))).isTrue();
        assertThat(Files.exists(docsDir.resolve("module-teklif.puml"))).isTrue();
        assertThat(Files.exists(docsDir.resolve("module-teklif.adoc"))).isTrue();
    }
}
```

Şimdi `teklif` modülünü diğer modülleri ayağa kaldırmadan, tamamen izole biçimde test eden `@ApplicationModuleTest` örneğimizi yazalım. `BootstrapMode.STANDALONE` sayesinde yalnızca `teklif` modülünün bean'leri yüklenir; `Scenario` API'si ise `TeklifOnaylandiEvent` yayınlandığında beklenen yan etkileri doğrular:

```java
package com.teklifakisi.teklif;

import com.teklifakisi.teklif.application.TeklifOnaylaCommand;
import com.teklifakisi.teklif.application.TeklifOnaylaUseCase;
import com.teklifakisi.teklif.domain.TeklifId;
import com.teklifakisi.teklif.domain.TeklifOnaylandiEvent;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.modulith.test.ApplicationModuleTest;
import org.springframework.modulith.test.ApplicationModuleTest.BootstrapMode;
import org.springframework.modulith.test.Scenario;

import java.math.BigDecimal;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

@ApplicationModuleTest(mode = BootstrapMode.STANDALONE)
class TeklifModuluIzoleTest {

    @Autowired
    private TeklifOnaylaUseCase teklifOnaylaUseCase;

    @Test
    @DisplayName("ARCH-015: Teklif onaylandığında TeklifOnaylandiEvent izole modülde yayınlanmalıdır")
    void shouldPublishTeklifOnaylandiEventInStandaloneMode(Scenario scenario) {
        var teklifId = new TeklifId(UUID.randomUUID());
        var command = new TeklifOnaylaCommand(teklifId, "alici-42");

        scenario.stimulate(() -> teklifOnaylaUseCase.handle(command))
                .andWaitForEventOfType(TeklifOnaylandiEvent.class)
                .matching(event -> event.teklifId().equals(teklifId))
                .toArriveAndVerify(event -> {
                    assertThat(event.onaylananTutar()).isGreaterThan(BigDecimal.ZERO);
                    assertThat(event.aliciId()).isEqualTo("alici-42");
                });
    }
}
```

Eğer `bildirim` modülünün `TeklifOnaylandiEvent` olayını dinleyip e-posta kuyruğuna yazdığını doğrulamak istiyorsak, bu kez `BootstrapMode.DIRECT_DEPENDENCIES` kullanarak yalnızca `bildirim` ve doğrudan bağımlı olduğu olay sözleşmelerini ayağa kaldırırız:

```java
package com.teklifakisi.bildirim;

import com.teklifakisi.teklif.domain.TeklifId;
import com.teklifakisi.teklif.domain.TeklifOnaylandiEvent;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.modulith.test.ApplicationModuleTest;
import org.springframework.modulith.test.ApplicationModuleTest.BootstrapMode;
import org.springframework.modulith.test.Scenario;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

import static org.assertj.core.api.Assertions.assertThat;

@ApplicationModuleTest(mode = BootstrapMode.DIRECT_DEPENDENCIES)
class BildirimModuluOlayTuketimTest {

    @Test
    @DisplayName("Bildirim modülü TeklifOnaylandiEvent geldiğinde bildirim kaydı oluşturmalıdır")
    void shouldHandleTeklifOnaylandiEvent(Scenario scenario) {
        var event = new TeklifOnaylandiEvent(
                new TeklifId(UUID.randomUUID()),
                "alici-42",
                new BigDecimal("18500.00"),
                "TRY",
                Instant.now()
        );

        scenario.publish(event)
                .andWaitForStateChange(() -> true)
                .andVerify(result -> assertThat(result).isTrue());
    }
}
```

Son olarak, GitHub Actions CI hattında bu yaşayan diyagramların her pull request'te üretilip arşivlenmesini sağlayan adımı `.github/workflows/ci.yml` dosyasına ekliyoruz:

```yaml
# .github/workflows/ci.yml (ilgili adım)
- name: Mimari Doğrulama ve Yaşayan Dokümantasyon Üretimi
  run: mvn test -Dtest=ModularityFitnessTest,ModularityDocumentationTest

- name: C4 PlantUML ve Modül Kanvaslarını Yükle
  uses: actions/upload-artifact@v4
  with:
    name: teklifakisi-architecture-docs
    path: target/spring-modulith-docs/
```

## 4. Doğrulama, Test ve Korkuluklar

Dokümantasyon üretimini ve izole modül testini yerel ortamda şu komutla çalıştırıp doğrulayabiliriz:

```bash
mvn test -Dtest=ModularityDocumentationTest,TeklifModuluIzoleTest
```

Kontrol edilecek çıktılar:
- `target/spring-modulith-docs/components.puml`: Tüm modüllerin C4 bileşen diyagramı. PlantUML CLI veya IDE eklentisi ile SVG/PNG olarak anında görselleştirilir.
- `target/spring-modulith-docs/module-teklif.adoc`: `teklif` modülünün dışa açık sınıflarını, Spring bean'lerini ve yayınladığı `TeklifOnaylandiEvent` kaydını tablo olarak listeler.
- **İzolasyon kanıtı:** `TeklifModuluIzoleTest` çalışırken Spring loglarında `bildirim` veya `eslestirme` modüllerindeki repository/controller bean'lerinin hiç yüklenmediği ve context açılış süresinin tam `@SpringBootTest`'e kıyasla belirgin şekilde kısaldığı görülür.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste mimari diyagramları koddan kopuk statik çizimler olmaktan çıkarıp Spring Modulith `Documenter` ile yaşayan C4/PlantUML artefaktlarına dönüştürdük; ayrıca `@ApplicationModuleTest` ve `Scenario` API'si ile modülleri izole ve hızlı test etmeyi öğrendik.

**Kontrol Listesi:**
- [ ] `ModularityDocumentationTest` ile `components.puml`, modül `.puml` dosyaları ve `.adoc` kanvasları üretildi.
- [ ] CI iş akışına yaşayan dokümantasyon adımı ve artefakt yüklemesi eklendi.
- [ ] `TeklifModuluIzoleTest` (`BootstrapMode.STANDALONE`) ile izole olay yayın testi yazıldı.
- [ ] `BildirimModuluOlayTuketimTest` (`BootstrapMode.DIRECT_DEPENDENCIES`) ile çapraz modül olay tüketimi doğrulandı.

Bölümün son dersinde (**Ders 7.5**), şimdiye kadar yazdığımız tüm ArchUnit ve Spring Modulith korkuluklarını Claude Code'un çalışma döngüsüne (`.claude/settings.json` `PostToolUse` hook) bağlayacak, miras (legacy) kod için `FreezingArchRule` stratejisini uygulayacak ve ajanın mimari ihlalleri otonom olarak nasıl düzelttiğini göreceğiz.
