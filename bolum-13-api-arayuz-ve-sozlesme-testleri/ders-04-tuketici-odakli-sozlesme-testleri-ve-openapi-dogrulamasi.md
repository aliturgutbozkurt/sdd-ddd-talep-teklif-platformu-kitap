# Ders 13.4: Tüketici Odaklı Sözleşme Testleri ve OpenAPI Spesifikasyonundan Otomatik Doğrulama

> **Hedef:** TeklifAkışı'nın `specs/api/teklifakisi-openapi.yaml` dosyasını pasif bir dokümantasyon olmaktan çıkarıp, **Spring MockMvc + OpenAPI Request/Response Validator** ile çalışan canlı bir sözleşme testine dönüştürmek ve CI hattında geriye dönük uyumluluk (**breaking change**) kapısı kurmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

"Koddan OpenAPI üretmek" (Code-First / Springdoc taraması) ilk bakışta hızlı görünür; ancak SDD (Specification-Driven Development) açısından tehlikeli bir yanılgı yaratır: Bir geliştirici veya yapay zeka ajanı DTO'daki `tavanButce` alan adını yanlışlıkla `butceTavan` yaptığında, koddan üretilen OpenAPI dosyası da sessizce değişir ve mobil uygulama üretimde çöker.

**Spec-First (Önce Sözleşme)** yaklaşımında yön tam tersidir:

1. **Tek Doğruluk Kaynağı (Single Source of Truth):** API sözleşmesi önce `specs/api/teklifakisi-openapi.yaml` dosyasında insan ve mimar onayıyla yazılır.
2. **Çalışma Zamanı / Test Zamanı Doğrulama:** Spring MockMvc testleri her HTTP isteğini ve sunucunun döndüğü her JSON yanıtını (durum kodu, başlıklar, zorunlu alanlar, enum değerleri, `ProblemDetail` şeması dahil) bu YAML dosyasına karşı otomatik olarak doğrular.
3. **Tüketici Odaklı Evrim ve Breaking Change Kapısı:** Mobil veya web istemcilerinin güvendiği bir alan silinir, tipi değişir ya da zorunlu bir istek alanı eklenirse CI hattı `oasdiff` ile derlemeyi kırmızıya düşürür.

| Hata Türü | Birim Test Yakalar mı? | OpenAPI Validator Yakalar mı? | `oasdiff` Breaking Check Yakalar mı? |
|---|---|---|---|
| Yanıtta eksik zorunlu alan | Bazen | Evet (anında) | — |
| Yanlış HTTP durum kodu (200 yerine 201) | Bazen | Evet (anında) | — |
| `ProblemDetail` şema sapması | Nadiren | Evet (anında) | — |
| Mevcut bir alanın silinmesi / yeniden adlandırılması | Hayır | Hayır (spec de değiştiyse) | **Evet (PR'ı bloklar)** |

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nın `specs/api/teklifakisi-openapi.yaml` dosyasının teklif verme uç noktası için sözleşmesi aşağıdaki gibi tanımlanır:

```yaml
openapi: 3.1.0
info:
  title: TeklifAkışı API
  version: 1.2.0
paths:
  /api/v1/teklifler:
    post:
      operationId: teklifVer
      summary: Yayındaki bir talebe yeni teklif gönderir
      parameters:
        - name: Idempotency-Key
          in: header
          required: true
          schema:
            type: string
            format: uuid
      requestBody:
        required: true
        content:
          application/json:
            schema:
              $ref: '#/components/schemas/TeklifVerIstegi'
      responses:
        '201':
          description: Teklif başarıyla oluşturuldu
          content:
            application/json:
              schema:
                $ref: '#/components/schemas/TeklifYaniti'
        '422':
          description: İş kuralı ihlali (ör. teklif süresi dolmuş)
          content:
            application/problem+json:
              schema:
                $ref: '#/components/schemas/ProblemDetail'
components:
  schemas:
    TeklifVerIstegi:
      type: object
      required: [talepId, tutar, paraBirimi, teslimGunSayisi]
      additionalProperties: false
      properties:
        talepId: { type: string, format: uuid }
        tutar: { type: number, minimum: 1 }
        paraBirimi: { type: string, enum: [TRY, USD, EUR] }
        teslimGunSayisi: { type: integer, minimum: 1, maximum: 365 }
    TeklifYaniti:
      type: object
      required: [teklifId, talepId, tutar, paraBirimi, durum, olusturulmaZamani]
      additionalProperties: false
      properties:
        teklifId: { type: string, format: uuid }
        talepId: { type: string, format: uuid }
        tutar: { type: number }
        paraBirimi: { type: string, enum: [TRY, USD, EUR] }
        durum: { type: string, enum: [GONDERILDI, KABUL_EDILDI, REDDEDILDI] }
        olusturulmaZamani: { type: string, format: date-time }
    ProblemDetail:
      type: object
      required: [type, title, status, detail]
      properties:
        type: { type: string, format: uri }
        title: { type: string }
        status: { type: integer }
        detail: { type: string }
```

`additionalProperties: false` kuralı bilinçli bir SDD korkuluğudur: Controller yanlışlıkla sözleşmede olmayan bir iç alan (`internalAuditId` gibi) sızdırırsa sözleşme testi anında başarısız olur.

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Maven Bağımlılığı (OpenAPI MockMvc Validator)

Atlassian'ın `swagger-request-validator-mockmvc` kütüphanesi, mevcut Spring MockMvc testlerimize tek bir `ResultMatcher` olarak takılır:

```xml
<dependency>
    <groupId>com.atlassian.oai</groupId>
    <artifactId>swagger-request-validator-mockmvc</artifactId>
    <version>2.44.9</version>
    <scope>test</scope>
</dependency>
```

### 3.2. Yeniden Kullanılabilir Sözleşme Doğrulama Yardımcı Sınıfı

Tüm controller testlerinin aynı spesifikasyon dosyasını kullanması için ortak bir doğrulayıcı tanımlanır:

```java
package com.teklifakisi.testing;

import static com.atlassian.oai.validator.mockmvc.OpenApiValidationMatchers.openApi;

import com.atlassian.oai.validator.OpenApiInteractionValidator;
import java.nio.file.Path;
import org.springframework.test.web.servlet.ResultMatcher;

public final class OpenApiContractSupport {

    private static final OpenApiInteractionValidator VALIDATOR =
            OpenApiInteractionValidator
                    .createFor(Path.of("specs/api/teklifakisi-openapi.yaml").toUri().toString())
                    .build();

    private OpenApiContractSupport() {}

    public static ResultMatcher matchesOpenApiContract() {
        return openApi().isValid(VALIDATOR);
    }
}
```

### 3.3. Tüketici Odaklı Sözleşme Testi (Mutlu Yol + Hata Yolu)

Bu test hem 201 yanıtını hem de 422 `ProblemDetail` yanıtını OpenAPI spesifikasyonuna karşı birebir denetler:

```java
package com.teklifakisi.teklif.adapter.in.rest;

import static com.teklifakisi.testing.OpenApiContractSupport.matchesOpenApiContract;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.teklifakisi.teklif.application.TeklifVerUseCase;
import com.teklifakisi.teklif.application.TeklifYanitiDto;
import com.teklifakisi.teklif.domain.exception.TeklifSuresiDolduException;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.http.MediaType;
import org.springframework.security.test.context.support.WithMockUser;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(TeklifRestController.class)
class TeklifApiContractTest {

    @Autowired
    MockMvc mockMvc;

    @MockitoBean
    TeklifVerUseCase teklifVerUseCase;

    @Test
    @WithMockUser(roles = "TEDARIKCI")
    void teklifVerYanitiOpenApiSozlesmesineBirebirUymali() throws Exception {
        UUID talepId = UUID.randomUUID();
        UUID teklifId = UUID.randomUUID();

        when(teklifVerUseCase.teklifVer(any())).thenReturn(new TeklifYanitiDto(
                teklifId, talepId, new BigDecimal("42500.00"),
                "TRY", "GONDERILDI", Instant.now()
        ));

        mockMvc.perform(post("/api/v1/teklifler")
                        .header("Idempotency-Key", UUID.randomUUID().toString())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "talepId": "%s",
                                  "tutar": 42500.00,
                                  "paraBirimi": "TRY",
                                  "teslimGunSayisi": 14
                                }
                                """.formatted(talepId)))
                .andExpect(status().isCreated())
                .andExpect(matchesOpenApiContract());
    }

    @Test
    @WithMockUser(roles = "TEDARIKCI")
    void suresiDolmusTalebeTeklif422ProblemDetailSozlesmesineUymali() throws Exception {
        when(teklifVerUseCase.teklifVer(any()))
                .thenThrow(new TeklifSuresiDolduException(Instant.parse("2026-01-10T18:00:00Z")));

        mockMvc.perform(post("/api/v1/teklifler")
                        .header("Idempotency-Key", UUID.randomUUID().toString())
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("""
                                {
                                  "talepId": "%s",
                                  "tutar": 42500.00,
                                  "paraBirimi": "TRY",
                                  "teslimGunSayisi": 14
                                }
                                """.formatted(UUID.randomUUID())))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(matchesOpenApiContract());
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Sözleşmenin kendisinin geriye dönük uyumluluğu bozmasını engellemek için GitHub Actions CI hattına `oasdiff` adımı eklenir:

```yaml
name: OpenAPI Breaking Change Gate
on: [pull_request]
jobs:
  openapi-diff:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - name: Geriye dönük uyumluluk kontrolü
        uses: oasdiff/oasdiff-action/breaking@main
        with:
          base: origin/main:specs/api/teklifakisi-openapi.yaml
          revision: specs/api/teklifakisi-openapi.yaml
          fail-on-diff: true
```

Bu iki katmanlı korkuluk (`OpenApiContractSupport` + `oasdiff`) sayesinde:
- Kod, spesifikasyondan sapamaz.
- Spesifikasyon, mevcut tüketicileri kıracak şekilde fark edilmeden değişemez.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

- **Spec-First Disiplini:** OpenAPI 3.1 YAML dosyasını dokümantasyon olmaktan çıkarıp yürütülebilir test sözleşmesine dönüştürdük.
- **Otomatik Şema Doğrulaması:** Hem başarılı (201) hem hata (422 `ProblemDetail`) yanıtlarını MockMvc üzerinden şemaya bağladık.
- **Breaking Change Kapısı:** CI hattında `oasdiff` ile tüketicileri kıran sözleşme değişikliklerini otomatik engelledik.

Bölüm 13'ün son dersinde (**Ders 13.5**), şu ana kadar öğrendiğimiz tüm katmanları bir araya getirip **Claude Code** ile sıfırdan uçtan uca bir özellik dilimini (**Vertical Slice**: "Teklife Soru-Cevap / Clarification Ekleme") spesifikasyondan üretime hazır testlere kadar tek akışta geliştireceğiz.
