# Ders 14.3: Güvenlik, Çok Kiracılık, Denetim İzleri (Audit Log) ve KVKK/Şifreleme Mimarisi

> **Hedef:** TeklifAkışı platformunda Java 25 `ScopedValue` ve Spring Security OAuth2/JWT ile sızıntısız çok kiracılı (multi-tenant) izolasyon sağlamak, hassas alanları AES-256-GCM ile şifrelemek, değiştirilemez `AuditLog` ve `ConsentRecord` kayıtlarını kurmak ve KVKK veri dışa aktarma ile 30 günlük anonimleştirme yaşam döngüsünü uygulamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Bir talep-teklif platformu birden fazla kurumsal müşteriye (kiracı / Tenant) aynı anda hizmet verirken, en yıkıcı güvenlik zafiyeti **Yatay Yetki Yükseltme (IDOR / Cross-Tenant Data Leak)** hatasıdır. A kiracısına ait bir tedarikçi veya yönetici, URL'deki `requestId` değerini değiştirerek B kiracısının teklif tutarlarını veya kişisel verilerini görebiliyorsa, platform ticari ve hukuki olarak güvenini yitirir.

Geleneksel Java uygulamalarında kiracı bağlamı `ThreadLocal<String>` içinde tutulurdu. Ancak **Java 25 Virtual Threads (Sanal İş Parçacıkları)** mimarisinde `ThreadLocal` iki ciddi risk taşır: iş parçacığı havuzlarında temizlenmeyen kiracı bağlamı sızıntısı ve alt görevlere (Structured Concurrency) kopyalama maliyeti. Java 25 ile olgunlaşan **`ScopedValue`**, değişmez (immutable), yalnızca belirli bir kod bloğunun (scope) ömrü boyunca geçerli ve sanal iş parçacıklarıyla doğal uyumlu bir bağlam taşıyıcısı sunar. Kapsam bittiğinde kiracı kimliği otomatik olarak ortadan kalkar; unutulan `ThreadLocal.remove()` kaynaklı veri sızıntıları yapısal olarak imkânsız hâle gelir.

Güvenliğin ikinci boyutu **KVKK (6698 Sayılı Kanun) ve GDPR uyumluluğudur**:
1. **Uygulama Katmanı Şifreleme (AES-256-GCM):** Veritabanı yedeği veya salt-okunur bir yönetici hesabı ele geçirilse dahi, talep açıklamaları, iletişim bilgileri ve özel notlar açık metin olarak okunamamalıdır. GCM modu hem gizlilik hem de bütünlük (Authenticated Encryption) sağlar.
2. **Değiştirilemez Denetim İzi (`AuditLog`) ve Açık Rıza (`ConsentRecord`):** Hassas bir veriye kim, ne zaman, hangi IP'den erişti? Kullanıcı hangi sürüm aydınlatma metnine onay verdi? Bu kayıtlar `APPEND-ONLY` (yalnızca eklenebilir) olmalıdır.
3. **Unutulma Hakkı ve Veri Taşınabilirliği:** Kullanıcı verilerini JSON olarak dışa aktarabilmeli; silme talebinde ise 30 günlük bekleme (cooling-off) süresinin ardından finansal kayıtların yasal saklama bütünlüğünü bozmadan kişisel veriler geri döndürülemez biçimde anonimleştirilmelidir.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Güvenlik ve uyumluluk gereksinimleri `specs/security/tenant-and-kvkk.md` dosyasında değişmez kurallar olarak sabitlenir:

```markdown
---
spec_id: SEC-KVKK-003
owner: security-architecture
status: enforced
---
# Spesifikasyon: Çok Kiracılık, Şifreleme ve KVKK Yaşam Döngüsü

## Değişmezler (Invariants)
- **INV-SEC-01 (Kiracı İzolasyonu):** Hiçbir veritabanı sorgusu geçerli bir `TenantContext` (`ScopedValue`) olmadan çalışamaz; kiracı kimliği JWT `tenant_id` claim'inden okunur, HTTP gövdesinden veya parametresinden asla güvenilmez.
- **INV-SEC-02 (AEAD Şifreleme):** Hassas alanlar rastgele 96-bit IV (Initialization Vector) ve AES-256-GCM ile şifrelenir; her kayıt farklı şifreli metin üretir.
- **INV-SEC-03 (Değiştirilemez Audit):** `audit_logs` tablosunda `UPDATE` ve `DELETE` işlemleri veritabanı rolü ve trigger düzeyinde yasaklanır.
- **INV-SEC-04 (30 Günlük Anonimleştirme):** Silme talebi açılan hesap 30 gün sonra kişisel tanımlayıcılarından (ad, e-posta, telefon, şifreli açıklama) arındırılır; teklif tutarları ve tarihler mali mevzuat gereği anonim kimlikle saklanır.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

İlk adım olarak Java 25 `ScopedValue` tabanlı kiracı bağlamını ve bunu JWT token'dan dolduran Spring Security filtresini yazıyoruz:

```java
package com.teklifakisi.security.tenant;

import java.util.UUID;

public final class TenantContext {

    public static final ScopedValue<UUID> CURRENT_TENANT = ScopedValue.newInstance();

    private TenantContext() {}

    public static UUID requireTenantId() {
        if (!CURRENT_TENANT.isBound()) {
            throw new IllegalStateException("TenantContext bağlı değil! Yetkisiz erişim engellendi.");
        }
        return CURRENT_TENANT.get();
    }
}
```

```java
package com.teklifakisi.security.tenant;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.security.core.Authentication;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

import java.io.IOException;
import java.util.UUID;

@Component
public class TenantScopedValueFilter extends OncePerRequestFilter {

    @Override
    protected void doFilterInternal(
            HttpServletRequest request,
            HttpServletResponse response,
            FilterChain filterChain) throws ServletException, IOException {

        Authentication auth = SecurityContextHolder.getContext().getAuthentication();
        if (auth != null && auth.getPrincipal() instanceof Jwt jwt) {
            String tenantClaim = jwt.getClaimAsString("tenant_id");
            if (tenantClaim == null || tenantClaim.isBlank()) {
                response.sendError(HttpServletResponse.SC_FORBIDDEN, "Eksik tenant_id claim");
                return;
            }
            UUID tenantId = UUID.fromString(tenantClaim);
            try {
                ScopedValue.where(TenantContext.CURRENT_TENANT, tenantId)
                        .call(() -> {
                            filterChain.doFilter(request, response);
                            return null;
                        });
            } catch (ServletException | IOException e) {
                throw e;
            } catch (Exception e) {
                throw new ServletException("Kiracı bağlamında beklenmeyen hata", e);
            }
            return;
        }
        filterChain.doFilter(request, response);
    }
}
```

İkinci adımda, hassas talep açıklamaları ve iletişim bilgileri için **AES-256-GCM** tabanlı `CryptoService` bileşenini uyguluyoruz. Anahtar rotasyonuna hazır olmak için çıktı formatında anahtar sürümü (`v1:<base64(iv + ciphertext)>`) saklıyoruz:

```java
package com.teklifakisi.security.crypto;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import javax.crypto.Cipher;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Base64;

@Service
public class CryptoService {

    private static final String ALGORITHM = "AES/GCM/NoPadding";
    private static final int GCM_IV_LENGTH = 12;   // 96-bit standart GCM IV
    private static final int GCM_TAG_LENGTH = 128; // 128-bit kimlik doğrulama etiketi

    private final SecretKey secretKey;
    private final SecureRandom secureRandom = new SecureRandom();

    public CryptoService(@Value("${teklifakisi.security.encryption-key-base64}") String base64Key) {
        byte[] decoded = Base64.getDecoder().decode(base64Key);
        if (decoded.length != 32) {
            throw new IllegalArgumentException("AES-256 için anahtar tam olarak 32 byte olmalıdır.");
        }
        this.secretKey = new SecretKeySpec(decoded, "AES");
    }

    public String encrypt(String plaintext) {
        if (plaintext == null) return null;
        try {
            byte[] iv = new byte[GCM_IV_LENGTH];
            secureRandom.nextBytes(iv);

            Cipher cipher = Cipher.getInstance(ALGORITHM);
            cipher.init(Cipher.ENCRYPT_MODE, secretKey, new GCMParameterSpec(GCM_TAG_LENGTH, iv));
            byte[] cipherText = cipher.doFinal(plaintext.getBytes(StandardCharsets.UTF_8));

            ByteBuffer buffer = ByteBuffer.allocate(iv.length + cipherText.length);
            buffer.put(iv);
            buffer.put(cipherText);
            return "v1:" + Base64.getEncoder().encodeToString(buffer.array());
        } catch (Exception e) {
            throw new IllegalStateException("Alan şifreleme başarısız", e);
        }
    }

    public String decrypt(String encryptedPayload) {
        if (encryptedPayload == null) return null;
        try {
            String raw = encryptedPayload.startsWith("v1:")
                    ? encryptedPayload.substring(3)
                    : encryptedPayload;
            byte[] decoded = Base64.getDecoder().decode(raw);

            ByteBuffer buffer = ByteBuffer.wrap(decoded);
            byte[] iv = new byte[GCM_IV_LENGTH];
            buffer.get(iv);
            byte[] cipherText = new byte[buffer.remaining()];
            buffer.get(cipherText);

            Cipher cipher = Cipher.getInstance(ALGORITHM);
            cipher.init(Cipher.DECRYPT_MODE, secretKey, new GCMParameterSpec(GCM_TAG_LENGTH, iv));
            return new String(cipher.doFinal(cipherText), StandardCharsets.UTF_8);
        } catch (Exception e) {
            throw new IllegalStateException("Alan çözme başarısız (bozuk veya değiştirilmiş veri)", e);
        }
    }
}
```

Üçüncü adımda, değiştirilemez `audit_logs`, `consent_records` ve `erasure_requests` tabloları için Flyway göçünü (`V14_1__security_audit_and_kvkk.sql`) tanımlıyoruz:

```sql
CREATE TABLE audit_logs (
    id            UUID PRIMARY KEY,
    tenant_id     UUID NOT NULL,
    actor_user_id UUID NOT NULL,
    action        VARCHAR(64) NOT NULL,
    target_entity VARCHAR(64) NOT NULL,
    target_id     UUID NOT NULL,
    ip_address    INET NOT NULL,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Değiştirilemezlik korkuluğu: audit_logs üzerinde UPDATE ve DELETE engellenir
CREATE OR REPLACE FUNCTION forbid_audit_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs tablosu değiştirilemez (append-only)';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_logs_immutable
    BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION forbid_audit_mutation();

CREATE TABLE consent_records (
    id           UUID PRIMARY KEY,
    tenant_id    UUID NOT NULL,
    user_id      UUID NOT NULL,
    consent_type VARCHAR(64) NOT NULL,
    version      VARCHAR(16) NOT NULL,
    accepted     BOOLEAN NOT NULL,
    ip_address   INET NOT NULL,
    user_agent   TEXT NOT NULL,
    given_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    withdrawn_at TIMESTAMPTZ
);

CREATE TABLE erasure_requests (
    id                  UUID PRIMARY KEY,
    tenant_id           UUID NOT NULL,
    user_id             UUID NOT NULL,
    requested_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    scheduled_purge_at  TIMESTAMPTZ NOT NULL, -- requested_at + 30 gün
    completed_at        TIMESTAMPTZ
);
```

Son olarak, KVKK kapsamında kullanıcının kendi verilerini JSON olarak dışa aktarması ve 30 günlük bekleme süresi dolan taleplerin zamanlanmış görevle anonimleştirilmesi için `KvkkLifecycleService` sınıfını yazıyoruz:

```java
package com.teklifakisi.security.kvkk;

import com.teklifakisi.security.crypto.CryptoService;
import com.teklifakisi.security.tenant.TenantContext;
import org.jooq.DSLContext;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.UUID;

@Service
public class KvkkLifecycleService {

    private final DSLContext dsl;
    private final CryptoService cryptoService;

    public KvkkLifecycleService(DSLContext dsl, CryptoService cryptoService) {
        this.dsl = dsl;
        this.cryptoService = cryptoService;
    }

    @Transactional
    public UUID requestAccountErasure(UUID userId) {
        UUID tenantId = TenantContext.requireTenantId();
        UUID requestId = UUID.randomUUID();
        Instant purgeAt = Instant.now().plus(30, ChronoUnit.DAYS);

        dsl.execute("""
                INSERT INTO erasure_requests (id, tenant_id, user_id, scheduled_purge_at)
                VALUES (?, ?, ?, ?)
                """, requestId, tenantId, userId, purgeAt);
        return requestId;
    }

    @Scheduled(cron = "0 0 3 * * *")
    @Transactional
    public int anonymizeExpiredAccounts() {
        var dueRequests = dsl.fetch("""
                SELECT id, tenant_id, user_id
                FROM erasure_requests
                WHERE completed_at IS NULL AND scheduled_purge_at <= now()
                FOR UPDATE SKIP LOCKED
                """);

        int processed = 0;
        for (var row : dueRequests) {
            UUID reqId = row.get("id", UUID.class);
            UUID tenantId = row.get("tenant_id", UUID.class);
            UUID userId = row.get("user_id", UUID.class);

            String anonymizedEmail = "anon-" + userId + "@deleted.teklifakisi.local";
            dsl.execute("""
                    UPDATE users
                    SET full_name = 'ANONIM_KULLANICI',
                        email = ?,
                        phone_encrypted = NULL,
                        status = 'ANONYMIZED'
                    WHERE id = ? AND tenant_id = ?
                    """, anonymizedEmail, userId, tenantId);

            dsl.execute("""
                    UPDATE service_requests
                    SET description_encrypted = ?
                    WHERE requester_id = ? AND tenant_id = ?
                    """, cryptoService.encrypt("[KVKK_ANONIMLESTIRILDI]"), userId, tenantId);

            dsl.execute("UPDATE erasure_requests SET completed_at = now() WHERE id = ?", reqId);
            processed++;
        }
        return processed;
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

Güvenlik ve KVKK katmanını doğrulamak için üç deterministik test ve bir ArchUnit kuralı ekliyoruz:

1. **Çapraz Kiracı Erişim Testi (Cross-Tenant Negative Test):** `Tenant A` JWT'si ile `Tenant B`'ye ait bir `requestId` istendiğinde HTTP `404` (varlığını bile sızdırmamak için `403` yerine `404`) döndüğü Testcontainers üzerinde doğrulanır.
2. **AES-256-GCM Bütünlük Testi:** Aynı metin iki kez şifrelendiğinde farklı şifreli çıktılar (rastgele IV) üretildiği, şifreli metnin tek bir baytı değiştirildiğinde `decrypt` çağrısının `AEADBadTagException` kaynaklı hata fırlattığı birim testlerle kanıtlanır.
3. **AuditLog Değiştirilemezlik Testi:** `JdbcTemplate` ile `DELETE FROM audit_logs` çalıştırıldığında PostgreSQL trigger'ının işlemi reddettiği doğrulanır.
4. **ArchUnit Korkuluğu:** `com.teklifakisi` altında `ThreadLocal` kullanımını yasaklayan bir ArchUnit kuralı (`noClasses().should().dependOnClassesThat().haveFullyQualifiedName("java.lang.ThreadLocal")`) ile tüm yeni bağlam taşıyıcılarının `ScopedValue` kullanması zorunlu kılınır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste, TeklifAkışı'nı gerçek bir kurumsal SaaS standardına taşıyan çok kiracılı güvenlik ve KVKK uyumluluk mimarisini inşa ettik.

Kontrol listesi:
- [x] Java 25 `ScopedValue` ile sanal iş parçacıklarında sızıntısız `TenantContext` kuruldu.
- [x] `CryptoService` ile AES-256-GCM uygulama katmanı alan şifrelemesi eklendi.
- [x] PostgreSQL trigger ile değiştirilemez `audit_logs`, `consent_records` ve 30 günlük KVKK anonimleştirme akışı uygulandı.

Artık sistemimiz güvenli ve yasalara uyumlu. Peki canlı trafik akarken veritabanı şemasını veya uygulama sürümünü **tek bir kullanıcıya bile hata döndürmeden** nasıl güncelleyeceğiz? Bir sonraki ders olan **Ders 14.4**'te, **Expand-Contract şema göçleri, Graceful Shutdown ve OpenTelemetry destekli otomatik Canary Rollout** mimarisini inceleyeceğiz.
