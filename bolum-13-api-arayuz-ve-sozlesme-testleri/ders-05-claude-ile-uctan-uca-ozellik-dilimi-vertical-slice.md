# Ders 13.5: Claude Code ile Uçtan Uca Özellik Dilimi (Vertical Slice) Geliştirme Pratiği

> **Hedef:** Yeni bir iş özelliğini (**"Teklife Soru-Cevap / Clarification Ekleme"**) yatay katmanlara bölmeden, tek bir dikey dilim (**Vertical Slice**) halinde SDD spesifikasyonundan Flyway SQL göçüne, jOOQ'a, Domain/Application katmanına, REST/SSE API'ye ve ArchUnit + Testcontainers testlerine kadar **Claude Code** iş akışıyla uçtan uca inşa etmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Geleneksel ekiplerde bir özellik sıkça yatay katmanlara bölünür: "Önce veritabanı tablolarını yapalım, gelecek sprint domain'i yazalım, sonraki sprint REST uç noktasını açalım." Bu yaklaşım entegrasyon riskini en sona erteler ve yapay zeka destekli geliştirmede bağlamın dağılmasına yol açar.

**Dikey Dilim (Vertical Slice) + SDD + Claude Code** yaklaşımında ise tek bir kullanıcı değerini uçtan uca çalışan, test edilmiş ve sözleşmeye bağlanmış bir dilim olarak teslim ederiz:

```text
SDD Spec (.md + OpenAPI)
   -> Flyway Migration (PostgreSQL)
      -> jOOQ Codegen
         -> Domain Aggregate & Invariant
            -> Application Use Case + Modulith Event
               -> REST Controller + SSE Bildirimi
                  -> OpenAPI Contract + Testcontainers + ArchUnit
```

Bu akışta **CLAUDE.md** ve proje korkulukları (Harness) sayesinde Claude Code, tek bir oturumda tüm dilimi mimari kuralları ihlal etmeden üretebilir ve her adımı `./mvnw verify` ile kendi kendine doğrulayabilir.

## 2. Spesifikasyon (SDD) ve Claude Code Etkileşimi

Önce `specs/teklif/uc-14-teklif-soru-cevap.md` spesifikasyonunu yazarız:

```markdown
# UC-14: Teklife Soru-Cevap (Clarification) Ekleme

## İş Kuralları (Invariants)
1. Yalnızca ilgili talebin sahibi, durumu `GONDERILDI` olan bir teklife soru sorabilir.
2. Yalnızca teklifin sahibi olan tedarikçi, yanıtlanmamış bir soruya cevap yazabilir.
3. Bir teklifte en fazla 10 soru açılabilir (`MAX_SORU_SAYISI = 10`).
4. Soru ve cevap metni 10 ile 1000 karakter arasında olmalıdır.
5. Soru sorulduğunda `TeklifSorusuSorulduEvent`, cevaplandığında
   `TeklifSorusuCevaplandiEvent` yayınlanır ve SSE akışına iletilir.

## API Sözleşmesi
- `POST /api/v1/teklifler/{teklifId}/sorular` -> `201 Created` (`Idempotency-Key` zorunlu)
- `POST /api/v1/teklifler/{teklifId}/sorular/{soruId}/cevap` -> `200 OK`
- Hata durumları: Limit aşımı -> `422 Unprocessable Content`, Yetkisiz aktör -> `403 Forbidden`
```

Ardından Claude Code'a net, doğrulanabilir ve korkuluklara bağlı tek bir **Vertical Slice Prompt** veririz:

```markdown
`specs/teklif/uc-14-teklif-soru-cevap.md` spesifikasyonunu tek bir dikey dilim
olarak uygula. Sırayla:
1. `specs/api/teklifakisi-openapi.yaml` dosyasına iki yeni uç noktayı ekle.
2. `V14__teklif_sorulari.sql` Flyway göçünü yaz.
3. `com.teklifakisi.teklif.domain` altında `TeklifSorusu` ve `Teklif.soruEkle(...)`
   değişmezlerini (max 10 soru, durum kontrolü) saf Java 25 ile uygula.
4. `TeklifSoruCevapUseCase` + `JooqTeklifSoruAdaptoru` + `TeklifSoruRestController` yaz.
5. `TeklifSorusuCevaplandiEvent` olayını `bildirim` modülündeki SSE akışına bağla.
6. Testcontainers entegrasyon testi, OpenAPI sözleşme testi ve ArchUnit testlerini
   ekleyip `./mvnw test` çıktısının tamamının yeşil olduğunu doğrula.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Flyway Göçü (`V14__teklif_sorulari.sql`)

```sql
CREATE TABLE teklif_sorulari (
    id                 UUID         PRIMARY KEY,
    teklif_id          UUID         NOT NULL REFERENCES teklifler(id),
    soran_kullanici_id UUID         NOT NULL,
    soru_metni         TEXT         NOT NULL CHECK (char_length(soru_metni) BETWEEN 10 AND 1000),
    cevap_metni        TEXT         CHECK (cevap_metni IS NULL OR char_length(cevap_metni) BETWEEN 10 AND 1000),
    sorulma_zamani     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    cevaplanma_zamani  TIMESTAMPTZ
);

CREATE INDEX idx_teklif_sorulari_teklif_id ON teklif_sorulari (teklif_id);
```

### 3.2. Domain Modeli ve Değişmezler (`TeklifSorusu` + Aggregate Kuralı)

```java
package com.teklifakisi.teklif.domain;

import com.teklifakisi.teklif.domain.exception.SoruLimitiAsildiException;
import java.time.Instant;
import java.util.UUID;

public record TeklifSorusu(
        UUID id,
        UUID teklifId,
        UUID soranKullaniciId,
        String soruMetni,
        String cevapMetni,
        Instant sorulmaZamani,
        Instant cevaplanmaZamani
) {
    public static final int MAX_SORU_SAYISI = 10;

    public static TeklifSorusu olustur(UUID teklifId, UUID soranId, String metin,
                                       int mevcutSoruSayisi, Instant simdi) {
        if (mevcutSoruSayisi >= MAX_SORU_SAYISI) {
            throw new SoruLimitiAsildiException(teklifId, MAX_SORU_SAYISI);
        }
        String temiz = metin == null ? "" : metin.trim();
        if (temiz.length() < 10 || temiz.length() > 1000) {
            throw new IllegalArgumentException("Soru metni 10-1000 karakter olmalıdır.");
        }
        return new TeklifSorusu(UUID.randomUUID(), teklifId, soranId, temiz, null, simdi, null);
    }

    public TeklifSorusu cevapla(String cevap, Instant simdi) {
        if (this.cevapMetni != null) {
            throw new IllegalStateException("Bu soru daha önce cevaplanmış.");
        }
        String temiz = cevap == null ? "" : cevap.trim();
        if (temiz.length() < 10 || temiz.length() > 1000) {
            throw new IllegalArgumentException("Cevap metni 10-1000 karakter olmalıdır.");
        }
        return new TeklifSorusu(id, teklifId, soranKullaniciId, soruMetni, temiz, sorulmaZamani, simdi);
    }
}
```

### 3.3. Application Use Case ve Modulith Olayı

```java
package com.teklifakisi.teklif.application;

import com.teklifakisi.teklif.TeklifSorusuCevaplandiEvent;
import com.teklifakisi.teklif.domain.TeklifSorusu;
import java.time.Clock;
import java.util.UUID;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

@Service
public class TeklifSoruCevapUseCase {

    private final TeklifRepository teklifRepository;
    private final TeklifSoruRepository soruRepository;
    private final ApplicationEventPublisher events;
    private final Clock clock;

    public TeklifSoruCevapUseCase(
            TeklifRepository teklifRepository,
            TeklifSoruRepository soruRepository,
            ApplicationEventPublisher events,
            Clock clock) {
        this.teklifRepository = teklifRepository;
        this.soruRepository = soruRepository;
        this.events = events;
        this.clock = clock;
    }

    @Transactional
    public TeklifSorusu soruSor(UUID teklifId, UUID talepSahibiId, String soruMetni) {
        var teklif = teklifRepository.getirVeyaHataVer(teklifId);
        teklif.talepSahibiVeAktifOldugunuDogrula(talepSahibiId);

        int mevcutSayi = soruRepository.say(teklifId);
        TeklifSorusu yeniSoru = TeklifSorusu.olustur(
                teklifId, talepSahibiId, soruMetni, mevcutSayi, clock.instant());
        return soruRepository.kaydet(yeniSoru);
    }

    @Transactional
    public TeklifSorusu cevapla(UUID teklifId, UUID soruId, UUID tedarikciId, String cevapMetni) {
        var teklif = teklifRepository.getirVeyaHataVer(teklifId);
        teklif.tedarikciSahibiOldugunuDogrula(tedarikciId);

        TeklifSorusu soru = soruRepository.getirVeyaHataVer(teklifId, soruId);
        TeklifSorusu cevaplanmis = soru.cevapla(cevapMetni, clock.instant());
        soruRepository.guncelle(cevaplanmis);

        events.publishEvent(new TeklifSorusuCevaplandiEvent(
                teklif.talepId(), teklifId, soruId, cevaplanmis.cevaplanmaZamani()));
        return cevaplanmis;
    }
}
```

### 3.4. REST Controller (Driving Adapter)

```java
package com.teklifakisi.teklif.adapter.in.rest;

import com.teklifakisi.teklif.application.TeklifSoruCevapUseCase;
import com.teklifakisi.teklif.domain.TeklifSorusu;
import java.util.UUID;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1/teklifler/{teklifId}/sorular")
class TeklifSoruRestController {

    private final TeklifSoruCevapUseCase useCase;

    TeklifSoruRestController(TeklifSoruCevapUseCase useCase) {
        this.useCase = useCase;
    }

    @PostMapping
    ResponseEntity<TeklifSorusu> soruSor(
            @PathVariable UUID teklifId,
            @RequestBody SoruIstegi istek,
            @AuthenticationPrincipal Jwt jwt) {
        TeklifSorusu sonuc = useCase.soruSor(teklifId, UUID.fromString(jwt.getSubject()), istek.metin());
        return ResponseEntity.status(HttpStatus.CREATED).body(sonuc);
    }

    @PostMapping("/{soruId}/cevap")
    ResponseEntity<TeklifSorusu> cevapla(
            @PathVariable UUID teklifId,
            @PathVariable UUID soruId,
            @RequestBody CevapIstegi istek,
            @AuthenticationPrincipal Jwt jwt) {
        TeklifSorusu sonuc = useCase.cevapla(
                teklifId, soruId, UUID.fromString(jwt.getSubject()), istek.metin());
        return ResponseEntity.ok(sonuc);
    }

    record SoruIstegi(String metin) {}
    record CevapIstegi(String metin) {}
}
```

## 4. Doğrulama, Test ve Korkuluklar

Dikey dilimin tamamlandığını kanıtlayan **Testcontainers + Spring Modulith** uçtan uca entegrasyon testi, veritabanı kısıtından SSE olay yayınına kadar tüm zinciri gerçek PostgreSQL üzerinde doğrular:

```java
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@Testcontainers
class TeklifSoruCevapVerticalSliceIT {

    @Container
    @ServiceConnection
    static PostgreSQLContainer<?> postgres = new PostgreSQLContainer<>("postgres:17-alpine");

    @Autowired
    TeklifSoruCevapUseCase useCase;

    @Test
    void onBirinciSoruDomainDegismeziIleReddedilir() {
        UUID teklifId = testTeklifiHazirla();
        UUID talepSahibiId = testTalepSahibiId();

        for (int i = 0; i < 10; i++) {
            useCase.soruSor(teklifId, talepSahibiId, "Teslimat ve kurulum kapsamı nedir? #" + i);
        }

        assertThatThrownBy(() ->
                useCase.soruSor(teklifId, talepSahibiId, "On birinci soru limit dışıdır."))
                .isInstanceOf(SoruLimitiAsildiException.class);
    }
}
```

Claude Code bu dilimi bitirmeden önce tek komutla tüm korkulukları çalıştırır:

```bash
./mvnw verify -Pcontract-tests,archunit
```

Bu komut sırasıyla Flyway + jOOQ derlemesini, birim testlerini, OpenAPI sözleşme testlerini, ArchUnit modül/adaptör sınır kurallarını ve Testcontainers entegrasyon testlerini çalıştırır; hepsi yeşil olmadan PR açılmaz.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

- **Bölüm 13 Tamamlandı:** Hibrit Vaadin + REST arayüz mimarisinden RFC 9457 `ProblemDetail` ve `Idempotency-Key` korumasına, Virtual Threads destekli SSE akışlarından Spec-First OpenAPI sözleşme testlerine ve Claude Code ile uçtan uca dikey dilim geliştirme pratiğine kadar tüm API/arayüz katmanını tamamladık.
- **Korkulukların Gücü:** Yapay zeka destekli geliştirmede hızı sürdürülebilir kılan şey prompt uzunluğu değil; SDD spesifikasyonu, OpenAPI doğrulayıcısı, ArchUnit ve Testcontainers'tan oluşan deterministik geri bildirim döngüsüdür.

Bir sonraki bölümde (**Bölüm 14**), TeklifAkışı'nı üretim ortamına güvenle taşımak için gözlemlenebilirlik (OpenTelemetry, yapısal loglama, metrikler), dağıtım boru hatları ve canlı sistem işletimi pratiklerini ele alacağız.
