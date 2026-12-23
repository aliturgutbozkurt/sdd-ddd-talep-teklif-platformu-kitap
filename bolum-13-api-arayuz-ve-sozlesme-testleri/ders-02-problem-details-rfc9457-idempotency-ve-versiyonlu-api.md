# Ders 13.2: Problem Details (RFC 9457), İdempotency-Key ve Versiyonlu API Tasarımı

> **Hedef:** TeklifAkışı REST API'sini üretim ortamının ağ kesintileri, tekrar denemeleri ve şema evrimi gerçeklerine dayanıklı hale getirmek için RFC 9457 `ProblemDetail`, `Idempotency-Key` filtresi, versiyonlama stratejisi ve `CursorPage<T>` yanıt zarfını uygulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir REST API yalnızca "mutlu yol (happy path)" 200 OK yanıtlarıyla değerlendirilmez; asıl mühendislik kalitesi **hata durumlarında, ağ kopmalarında ve API evriminde** ortaya çıkar. TeklifAkışı gibi finansal ve ticari taahhüt içeren bir platformda üç kritik sorun kaçınılmazdır:

1. **Tutarsız Hata Sözleşmeleri:** İstemci bir uç noktadan `{ "error": "bad" }`, diğerinden düz metin stack trace alırsa mobil uygulama doğru kullanıcı mesajı gösteremez. **RFC 9457 (Problem Details for HTTP APIs)** standardı ve Spring Framework'ün yerleşik `ProblemDetail` sınıfı tüm hataları `application/problem+json` altında tek tip şemaya oturtur.
2. **Ağ Tekrar Denemeleri (Retry) ve Çift Kayıt:** Bir tedarikçi tünelden geçerken "Teklif Gönder" butonuna bastığında istek sunucuya ulaşır ancak yanıt istemciye dönmeden bağlantı kopar. İstemci isteği tekrar gönderdiğinde aynı teklifin iki kez oluşmaması için **Idempotency-Key** başlığı şarttır.
3. **Kırıcı Değişiklikler ve Offset Sayfalama Sapması:** Yeni kayıtlar hızla eklenirken klasik `OFFSET/LIMIT` sayfalamasında kayıtlar tekrarlanır veya atlanır. Dış API'lerde kararlı sıralama için **Cursor (Keyset) Pagination** (`CursorPage<T>`) ve açık bir **API versiyonlama** stratejisi gerekir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/api/api-conventions.md` spesifikasyonu TeklifAkışı'nın tüm REST uç noktaları için bağlayıcı kuralları tanımlar:

```markdown
# TeklifAkışı REST API Standartları

## 1. Hata Eşleme Tablosu (RFC 9457)
| Domain İstisnası | HTTP Durumu | Problem Type URI |
|---|---|---|
| `TalepBulunamadiException` | 404 Not Found | `https://api.teklifakisi.com/problems/talep-bulunamadi` |
| `TeklifSuresiDolduException` | 422 Unprocessable Content | `https://api.teklifakisi.com/problems/teklif-suresi-doldu` |
| `EsZamanliGuncellemeException` | 409 Conflict | `https://api.teklifakisi.com/problems/es-zamanli-cakisma` |
| `YetkisizIslemException` | 403 Forbidden | `https://api.teklifakisi.com/problems/yetkisiz-islem` |

## 2. Idempotency Kuralı
- Tüm durum değiştiren `POST` uç noktaları `Idempotency-Key` (UUID v4/v7) başlığını destekler.
- Aynı anahtar ve aynı gövde özeti (SHA-256) ile 24 saat içinde gelen tekrar isteklerde
  iş mantığı yeniden çalıştırılmaz; ilk yanıtın HTTP durumu ve gövdesi aynen döner.
- Aynı anahtar farklı bir gövde ile gönderilirse `422 Unprocessable Content` döner.

## 3. Versiyonlama ve Sayfalama
- Majör kırıcı değişiklikler URI yolunda taşınır (`/api/v1/...`, `/api/v2/...`).
- Geriye dönük uyumlu alan eklemeleri yeni versiyon açmaz; istemciler bilinmeyen alanları yoksayar.
- Tüm koleksiyon uç noktaları `CursorPage<T>` zarfı döndürür.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. RFC 9457 Global Hata Çeviricisi (`RestControllerAdvice`)

Domain katmanındaki saf Java istisnaları, HTTP kavramlarından tamamen habersizdir. Çeviri işi yalnızca REST adaptöründeki merkezi `ProblemDetailExceptionHandler` sınıfında yapılır:

```java
package com.teklifakisi.shared.adapter.in.rest;

import com.teklifakisi.talep.domain.exception.EsZamanliGuncellemeException;
import com.teklifakisi.talep.domain.exception.TalepBulunamadiException;
import com.teklifakisi.teklif.domain.exception.TeklifSuresiDolduException;
import java.net.URI;
import java.time.Instant;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.web.bind.MethodArgumentNotValidException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

@RestControllerAdvice
public class ProblemDetailExceptionHandler {

    private static final String PROBLEM_BASE = "https://api.teklifakisi.com/problems/";

    @ExceptionHandler(TalepBulunamadiException.class)
    ProblemDetail handleNotFound(TalepBulunamadiException ex) {
        return problem(HttpStatus.NOT_FOUND, "talep-bulunamadi",
                "Talep bulunamadı", ex.getMessage(), Map.of("talepId", ex.talepId()));
    }

    @ExceptionHandler(TeklifSuresiDolduException.class)
    ProblemDetail handleDomainRuleViolation(TeklifSuresiDolduException ex) {
        return problem(HttpStatus.UNPROCESSABLE_ENTITY, "teklif-suresi-doldu",
                "Teklif verme süresi doldu", ex.getMessage(),
                Map.of("sonTeklifTarihi", ex.sonTeklifTarihi().toString()));
    }

    @ExceptionHandler(EsZamanliGuncellemeException.class)
    ProblemDetail handleConflict(EsZamanliGuncellemeException ex) {
        return problem(HttpStatus.CONFLICT, "es-zamanli-cakisma",
                "Eşzamanlı güncelleme çakışması", ex.getMessage(), Map.of());
    }

    @ExceptionHandler(MethodArgumentNotValidException.class)
    ProblemDetail handleValidation(MethodArgumentNotValidException ex) {
        var alanHatalari = ex.getBindingResult().getFieldErrors().stream()
                .map(err -> Map.of("alan", err.getField(), "mesaj", err.getDefaultMessage()))
                .toList();
        return problem(HttpStatus.BAD_REQUEST, "gecersiz-istek",
                "İstek doğrulama hatası", "Gönderilen alanlar şema kurallarına uymuyor.",
                Map.of("hatalar", alanHatalari));
    }

    private ProblemDetail problem(HttpStatus status, String slug, String title,
                                  String detail, Map<String, Object> extra) {
        ProblemDetail pd = ProblemDetail.forStatusAndDetail(status, detail);
        pd.setType(URI.create(PROBLEM_BASE + slug));
        pd.setTitle(title);
        pd.setProperty("timestamp", Instant.now());
        extra.forEach(pd::setProperty);
        return pd;
    }
}
```

### 3.2. Idempotency-Key Veritabanı Şeması ve Filtresi

Idempotency kayıtlarını PostgreSQL üzerinde benzersiz indeksle tutmak, dağıtık uygulama kopyaları (horizontal scaling) arasında yarış durumlarını (race condition) engeller:

```sql
CREATE TABLE idempotency_kayitlari (
    idempotency_key   VARCHAR(64)  PRIMARY KEY,
    istek_ozeti_sha256 VARCHAR(64) NOT NULL,
    http_durum_kodu   INTEGER      NOT NULL,
    yanit_govdesi     JSONB        NOT NULL,
    olusturulma_zamani TIMESTAMPTZ NOT NULL DEFAULT now(),
    son_gecerlilik    TIMESTAMPTZ  NOT NULL
);

CREATE INDEX idx_idempotency_son_gecerlilik ON idempotency_kayitlari (son_gecerlilik);
```

Spring `OncePerRequestFilter` implementasyonu, yalnızca `Idempotency-Key` başlığı taşıyan `POST` isteklerini yakalar:

```java
package com.teklifakisi.shared.adapter.in.rest;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;
import org.springframework.web.util.ContentCachingRequestWrapper;
import org.springframework.web.util.ContentCachingResponseWrapper;

@Component
public class IdempotencyFilter extends OncePerRequestFilter {

    private final IdempotencyStore store;

    public IdempotencyFilter(IdempotencyStore store) {
        this.store = store;
    }

    @Override
    protected boolean shouldNotFilter(HttpServletRequest request) {
        return !"POST".equalsIgnoreCase(request.getMethod())
                || request.getHeader("Idempotency-Key") == null;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest req, HttpServletResponse res,
                                    FilterChain chain) throws ServletException, IOException {
        String key = req.getHeader("Idempotency-Key").trim();
        var cachedReq = new ContentCachingRequestWrapper(req);
        var cachedRes = new ContentCachingResponseWrapper(res);

        byte[] bodyBytes = cachedReq.getInputStream().readAllBytes();
        String payloadHash = sha256(bodyBytes);

        var mevcut = store.bul(key);
        if (mevcut.isPresent()) {
            var kayit = mevcut.get();
            if (!kayit.istekOzetiSha256().equals(payloadHash)) {
                res.setStatus(422);
                res.setContentType(MediaType.APPLICATION_PROBLEM_JSON_VALUE);
                res.getWriter().write("""
                    {"type":"https://api.teklifakisi.com/problems/idempotency-cakismasi",
                     "title":"Idempotency-Key farklı gövde ile tekrar kullanıldı","status":422}
                    """);
                return;
            }
            res.setStatus(kayit.httpDurumKodu());
            res.setContentType(MediaType.APPLICATION_JSON_VALUE);
            res.setHeader("Idempotency-Replayed", "true");
            res.getWriter().write(kayit.yanitGovdesi());
            return;
        }

        chain.doFilter(cachedReq, cachedRes);

        if (cachedRes.getStatus() >= 200 && cachedRes.getStatus() < 300) {
            String yanit = new String(cachedRes.getContentAsByteArray(), StandardCharsets.UTF_8);
            store.kaydet(key, payloadHash, cachedRes.getStatus(), yanit);
        }
        cachedRes.copyBodyToResponse();
    }

    private String sha256(byte[] data) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(data));
        } catch (Exception e) {
            throw new IllegalStateException("SHA-256 hesaplanamadı", e);
        }
    }
}
```

### 3.3. Sayfalı Yanıt Zarfı (`CursorPage<T>`)

Yüksek hacimli talep ve teklif listelerinde kararlı gezinme için opak Base64 cursor kullanan jenerik zarf tanımlanır:

```java
package com.teklifakisi.shared.adapter.in.rest;

import java.util.List;

public record CursorPage<T>(
        List<T> items,
        PageMeta page
) {
    public record PageMeta(
            int size,
            boolean hasNext,
            String nextCursor
    ) {}
}
```

## 4. Doğrulama, Test ve Korkuluklar

Aşağıdaki MockMvc testi hem RFC 9457 yanıt şemasını (`application/problem+json` + özel alanlar) hem de `Idempotency-Key` tekrar oynatma (replay) davranışını doğrular:

```java
@Test
void ayniIdempotencyKeyIleIkinciTeklifIstegiTekrarCalistirilmaz() throws Exception {
    String key = UUID.randomUUID().toString();
    String body = """
        {"talepId":"11111111-1111-1111-1111-111111111111","tutar":45000.00,"paraBirimi":"TRY"}
        """;

    mockMvc.perform(post("/api/v1/teklifler")
                    .header("Idempotency-Key", key)
                    .contentType(MediaType.APPLICATION_JSON)
                    .content(body))
            .andExpect(status().isCreated())
            .andExpect(header().doesNotExist("Idempotency-Replayed"));

    mockMvc.perform(post("/api/v1/teklifler")
                    .header("Idempotency-Key", key)
                    .contentType(MediaType.APPLICATION_JSON)
                    .content(body))
            .andExpect(status().isCreated())
            .andExpect(header().string("Idempotency-Replayed", "true"));

    verify(teklifVerUseCase, times(1)).teklifVer(any());
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

- **RFC 9457 ProblemDetail:** Domain istisnaları tutarlı, makine tarafından okunabilir standart hata gövdelerine eşlendi.
- **Idempotency-Key:** Ağ tekrar denemelerinde çift teklif/talep oluşumu SHA-256 gövde doğrulamasıyla engellendi.
- **CursorPage ve Versiyonlama:** Büyük listelerde offset kayması ortadan kaldırıldı ve `/api/v1` sözleşmesi sabitlendi.

Bir sonraki derste (**Ders 13.3**), istemcilerin sürekli polling yapmasını ortadan kaldırarak talep sahiplerine anlık teklif bildirimleri sunan **Server-Sent Events (SSE)** akışını Java 25 **Virtual Threads** üzerinde kurgulayacağız.
