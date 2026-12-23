# Ders 7.5: Claude Code Geri Bildirim Döngüsüne ArchUnit ve Özel Kural Motoru Entegrasyonu

> **Hedef:** ArchUnit ve Spring Modulith testlerini Claude Code'un `PostToolUse` kancasına (hook) bağlayarak her Java dosyası düzenlemesinde otomatik mimari geri bildirim döngüsü kurmak; miras (legacy) kod geçişlerinde `FreezingArchRule` kullanmak ve ajanın ArchUnit hata çıktısını okuyup otonom düzeltme yapmasını sağlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Ders 7.1'den 7.4'e kadar çok güçlü deterministik korkuluklar inşa ettik. Ancak bu testler yalnızca geliştirici elle `mvn test` çalıştırdığında veya CI hattı koştuğunda devreye giriyorsa, geri bildirim döngüsü hâlâ geç kalmış demektir. Bir yapay zeka ajanı tek bir görevde 12 Java dosyasını değiştirdikten sonra mimari ihlali fark etmek yerine, **ilk hatalı dosyayı yazdığı saniyede** uyarılmalıdır.

**Harness Engineering** yaklaşımının en etkili araçlarından biri, ajanın araç çağrılarına (örneğin `Edit` veya `Write`) deterministik kancalar (hooks) bağlamaktır. Claude Code'un `.claude/settings.json` dosyasında tanımlanan `PostToolUse` kancası, ajan bir `.java` dosyasına dokunduğu anda hafif bir doğrulama betiği tetikler:

```text
[Claude Code: Write/Edit *.java]
        │
        ▼
[PostToolUse Hook: scripts/check-architecture.sh]
        │  (mvn test-compile + ArchUnit/Modulith)
        ├─► Exit 0 (Temiz) ──► Ajan sonraki adıma geçer
        └─► Exit 2 (İhlal) ──► Hata çıktısı doğrudan Claude bağlamına döner
                                       │
                                       ▼
                        [Claude Code: İhlali okur, otonom düzeltir]
```

Peki ya sıfırdan yazılmayan, mevcut bir miras (legacy) kod tabanında ArchUnit'i devreye alıyorsak? Mevcut 80 ihlal yüzünden kuralı hiç açamamak yerine, ArchUnit'in **`FreezingArchRule`** mekanizmasını kullanırız. `FreezingArchRule`, o gün mevcut olan eski ihlalleri bir metin deposunda (`archunit_store/`) "dondurur":
- Eski ihlaller derlemeyi kırmaz (teknik borç listesi olarak izlenir).
- Yeni eklenen **tek bir** ihlal bile anında testi kırar ("kanamayı durdur" — stop the bleeding).
- Eski bir ihlal düzeltildiğinde listeden otomatik düşer ve bir daha geri dönmesine izin verilmez.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Ajan geri bildirim döngüsü ve miras kod geçiş stratejisini spesifikasyon olarak sabitliyoruz:

```markdown
# specs/07-architecture-governance.md (Bölüm 5: AI Harness ve Freezing Stratejisi)
## Harness Kuralları
- **ARCH-017 (Anlık Geri Bildirim):** Claude Code `src/main/java/**/*.java` altında
  herhangi bir dosya oluşturduğunda veya düzenlediğinde `PostToolUse` kancası otomatik olarak
  `*ArchitectureTest,*ModularityFitnessTest` testlerini koşmalıdır.
- **ARCH-018 (Hızlı Başarısızlık):** Mimari doğrulama kancası 5 saniyeyi aşmamalı;
  yalnızca `.java` değişikliklerinde tetiklenmeli (`.md`, `.yml` değişikliklerini atlamalı).
- **ARCH-019 (Miras Kod Dondurma):** Eski modüllerdeki bilinen teknik borçlar
  `FreezingArchRule.freeze(...)` ile `src/test/resources/archunit_store/` altında izlenir;
  yeni yazılan kodda sıfır ihlal zorunludur.
```

> **Tasarım Kararı:** `PostToolUse` kancasında `exit 2` (blocking feedback) kullanıldığında, standart hata (`stderr`) çıktısı Claude Code'un aktif düşünme döngüsüne doğrudan beslenir. Böylece kullanıcı müdahalesi gerekmeden ajan mimari hatayı kendi kendine onarır.

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk olarak Claude Code'un `.claude/settings.json` dosyasında `Edit` ve `Write` araçlarına bağlı `PostToolUse` kancasını tanımlayalım:

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write",
        "hooks": [
          {
            "type": "command",
            "command": "./scripts/claude-arch-guard.sh",
            "timeout": 45
          }
        ]
      }
    ]
  }
}
```

Şimdi bu kancanın çağıracağı `scripts/claude-arch-guard.sh` betiğini yazalım. Betik, Claude Code'un `stdin` üzerinden gönderdiği JSON olayından değişen dosya yolunu okur; dosya `src/main/java/` içindeki bir `.java` dosyası değilse sıfır maliyetle hemen çıkar. Java dosyasıysa yalnızca mimari testleri çalıştırır ve ihlal varsa okunaklı özeti `stderr`'e basarak `exit 2` döner:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Claude Code PostToolUse JSON girdisinden düzenlenen dosya yolunu al
INPUT_JSON="$(cat)"
FILE_PATH="$(echo "$INPUT_JSON" | python3 -c "import sys, json; d = json.load(sys.stdin); print(d.get('tool_input', {}).get('file_path', ''))" 2>/dev/null || true)"

# Yalnızca üretim Java kodundaki değişikliklerde mimari denetimi tetikle
if [[ -z "$FILE_PATH" || "$FILE_PATH" != *src/main/java/*.java ]]; then
  exit 0
fi

# Hızlı derleme ve sadece ArchUnit / Spring Modulith testlerini çalıştır
OUTPUT="$(mvn -q test-compile surefire:test \
  -Dtest="TeklifAkisiArchitectureTest,DomainPurityAndCyclesTest,ModularityFitnessTest" \
  -DfailIfNoTests=false 2>&1)" || {
    echo "MİMARİ KORKULUK İHLALİ TESPİT EDİLDİ ($FILE_PATH):" >&2
    echo "$OUTPUT" | tail -n 45 >&2
    echo "" >&2
    echo "Lütfen yukarıdaki ArchUnit / Spring Modulith ihlalini düzelterek tekrar deneyin." >&2
    exit 2
}

exit 0
```

Betiği çalıştırılabilir yapmayı unutmuyoruz:

```bash
chmod +x scripts/claude-arch-guard.sh
```

Şimdi de mevcut (miras) bir modülde yeni mimari kuralları kademeli olarak devreye alırken kullandığımız `FreezingArchRule` testini yazalım. Bu kural, eski ihlalleri `src/test/resources/archunit_store` dizininde sabitlerken yeni ihlalleri kesinlikle reddeder:

```java
package com.teklifakisi.architecture;

import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchRule;
import com.tngtech.archunit.library.freeze.FreezingArchRule;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

@AnalyzeClasses(
        packages = "com.teklifakisi",
        importOptions = ImportOption.DoNotIncludeTests.class
)
public class LegacyMigrationFreezeTest {

    /**
     * ARCH-019: Eski raporlama veya miras paketlerindeki bilinen ihlalleri dondurur.
     * Yeni yazılan hiçbir sınıf java.util.Date veya doğrudan SQL String birleştirme kullanamaz.
     */
    @ArchTest
    static final ArchRule miras_kodda_yeni_date_kullanimi_yasak = FreezingArchRule.freeze(
            noClasses()
                    .should().dependOnClassesThat().haveFullyQualifiedName("java.util.Date")
                    .as("ARCH-019: Yeni kodda java.util.Date yerine java.time.Instant/LocalDate kullanılmalıdır")
    );
}
```

`src/test/resources/archunit.properties` dosyasına dondurma deposu ayarlarını ekliyoruz:

```properties
# FreezingArchRule ayarları
freeze.store.default.path=src/test/resources/archunit_store
freeze.store.default.allowStoreCreation=false
freeze.store.default.allowStoreUpdate=false
freeze.refreeze=false
```

> **Kritik Güvenlik Notu:** CI ve günlük geliştirmede `allowStoreUpdate=false` kalmalıdır. Aksi halde bir ajan veya geliştirici yeni ihlal ürettiğinde dondurma dosyası otomatik güncellenir ve korkuluk işlevsiz hale gelir. Depo yalnızca bilinçli bir teknik borç temizliği sırasında tek seferlik güncellenir ve Git PR'ında incelenir.

## 4. Doğrulama, Test ve Korkuluklar

Bu kapalı geri bildirim döngüsünü gerçek bir senaryoda test edelim. Claude Code'a şu görevi verdiğimizi varsayalım:

> *"TeklifController içinde, verilen talepId için tüm teklifleri veritabanından hızlıca listeleyen bir GET uç noktası ekle."*

1. **Ajanın İlk Denemesi (Kısayol):** Claude, `TeklifController` sınıfına `DSLContext` enjekte edip doğrudan `SELECT` yazar.
2. **Kancanın Tetiklenmesi:** `Edit` tamamlandığı an `claude-arch-guard.sh` çalışır ve `exit 2` ile şu deterministik çıktıyı Claude'a geri gönderir:
   ```text
   MİMARİ KORKULUK İHLALİ TESPİT EDİLDİ (src/main/java/com/teklifakisi/teklif/api/TeklifController.java):
   Rule 'ARCH-008: jOOQ DSLContext yalnızca ..infrastructure.. adaptörlerinde kullanılabilir' was violated (1 times):
   Field <com.teklifakisi.teklif.api.TeklifController.dsl> has type <org.jooq.DSLContext>
   ```
3. **Ajanın Otonom Düzeltmesi:** Claude insan müdahalesi olmadan hatayı okur; `application` katmanında `TeklifSorguPortu` (interface) ve `TeklifListeleQueryService`, `infrastructure` katmanında `JooqTeklifSorguAdaptoru` oluşturur ve `TeklifController`'ı yalnızca `TeklifListeleQueryService` çağıracak şekilde düzenler.
4. **İkinci Kanca Koşumu:** `claude-arch-guard.sh` yeniden çalışır, tüm ArchUnit ve Spring Modulith testleri yeşil döner (`exit 0`) ve ajan görevi mimariye %100 uyumlu olarak tamamlar.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste ve Bölüm 7 genelinde, TeklifAkışı'nı yapay zeka kaynaklı mimari sürüklenmeye karşı zırhlayan eksiksiz bir **Deterministik Mimari Yönetişim** katmanı kurduk. Artık mimari kararlarımız yalnızca dokümanlarda değil; bytecode analizinde, yaşayan C4 diyagramlarında ve Claude Code'un her dosya düzenlemesinde anlık çalışan kancalarda yaşıyor.

**Bölüm 7 Kontrol Listesi:**
- [ ] `.claude/settings.json` içinde `PostToolUse` kancası ve `scripts/claude-arch-guard.sh` kuruldu.
- [ ] Kancanın `.java` dışı dosyalarda sıfır maliyetle atladığı, ihlalde `exit 2` döndüğü doğrulandı.
- [ ] `FreezingArchRule` ile miras kod geçiş stratejisi ve `allowStoreUpdate=false` koruması yapılandırıldı.
- [ ] Claude Code'un bir ArchUnit ihlalini okuyup otonom olarak Altıgen Mimariye uygun düzelttiği test edildi.

Mimari sınırları ve katman saflığını deterministik hale getirdiğimize göre, sıradaki bölümde (**Bölüm 8**) bu sağlam sınırların içindeki **iş mantığı ve durum makinelerinin matematiksel doğruluğunu** (biçimsel doğrulama, özellik tabanlı testler ve TLA+/Z3/Lean 4 araçlarıyla) nasıl kanıtlayacağımızı inceleyeceğiz.
