# Ders 1.4: Talep-Teklif Platformu (TeklifAkışı) Vizyonu ve Sistem Kullanım Senaryoları

> **Hedef:** Komisyonsuz Talep-Teklif (Demand-Proposal) iş modelinin dinamiklerini ve aktör rollerini netleştirmek; **TeklifAkışı** platformunun çekirdeğini oluşturan `UC-01` (Talep Oluşturma), `UC-02` (Teklif Sunma) ve `UC-03` (Teklif Kabulü ve Sözleşme Başlatma) için eksiksiz SDD Sistem Kullanım Senaryoları yazmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Geleneksel hizmet pazaryerlerinin çoğu, uzmanların kazancından %15 ile %30 arasında komisyon keser. Bu model kısa vadede gelir üretse de iki yapısal sorun doğurur: Uzmanlar platform dışına (WhatsApp, telefon) kaçma eğilimi gösterir ve danışanlar şişirilmiş fiyatlarla karşılaşır.

**TeklifAkışı**, bu denklemi **komisyonsuz talep-teklif modeliyle** tersine çevirir:
- **Talep Sahibi (Danışan / Müşteri):** İhtiyacını yapısal kategoriler, bütçe aralığı, şehir/uzaktan tercihi ve son teklif tarihiyle birlikte ücretsiz olarak yayınlar.
- **Hizmet Sağlayıcı (Uzman / Firma):** Kimlik ve yetkinlik doğrulamasından geçmiş, aktif aboneliğe sahip profesyoneller açık talepleri görür ve şeffaf teklifler sunar. Platform her tekliften komisyon almaz; gelir modeli uzmanların sabit abonelik planına dayanır.
- **Platform Yöneticisi (Admin / Moderatör):** Uzman doğrulamalarını (diploma/yetkinlik kontrolü) onaylar, kural ihlali veya uyuşmazlık durumlarında talepleri/teklifleri denetler.

Domain-Driven Design (DDD) açısından bakıldığında, bu iş modeli tek bir monolitik tabloya sıkıştırılamaz. Talep oluşturma (`demand`), teklif yarışması (`proposal`), eşleşme sonrası bağlayıcı sözleşme başlatma (`contract`) ve aktör doğrulama (`identity`) birbirinden farklı yaşam döngülerine ve değişmezlere (invariants) sahiptir. Ancak bu modülleri kodlamadan önce, SDD gereği tüm sistemin dışarıdan **gözlemlenebilir davranışını** Sistem Kullanım Senaryoları (System Use Cases) ile eksiksiz biçimde belgelemeliyiz.

| Aktör | Temel Sorumluluk | Sistemdeki Kimlik / Yetki Önkoşulu |
| :--- | :--- | :--- |
| **Talep Sahibi (Requester)** | Talep oluşturma, gelen teklifleri karşılaştırma, tek bir teklifi kabul etme | `ROLE_REQUESTER`, e-posta/telefon doğrulaması tamamlanmış |
| **Hizmet Sağlayıcı (Provider)** | Açık talepleri inceleme, teklif sunma, teklifi geri çekme | `ROLE_PROVIDER`, `VERIFIED` profil + aktif abonelik |
| **Platform Yöneticisi (Admin)** | Uzman doğrulama, suistimal inceleme, denetim izi (audit) görüntüleme | `ROLE_ADMIN`, MFA zorunlu |

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Aşağıda TeklifAkışı deposunun `specs/use-cases/` dizinine girecek olan üç çekirdek Sistem Kullanım Senaryosu yer almaktadır. Her senaryoda önkoşullar, ana başarı akışı, alternatif/hata akışları ve numaralandırılmış iş kuralları (`INV-*`) yer alır.

### UC-01: Yeni Talep Oluşturma (`specs/use-cases/UC-01-talep-olusturma.md`)

```markdown
# UC-01: Yeni Talep Oluşturma

- **Kimlik:** UC-01
- **Birincil Aktör:** Talep Sahibi (`ROLE_REQUESTER`)
- **Hedef:** İhtiyaç duyulan hizmet için yapısal, süreli ve tekliflere açık bir talep yayınlamak.
- **Önkoşullar:**
  1. Aktör oturum açmıştır ve hesabı `ACTIVE` durumundadır.
- **Ana Başarı Akışı:**
  1. Talep Sahibi; başlık, detaylı açıklama, kategori kodu, bütçe aralığı (`minBudget`, `maxBudget`, `currency`), hizmet modu (`ONLINE` / `IN_PERSON`) ve son teklif tarihini (`expiresAt`) gönderir.
  2. Sistem tüm alanların iş kurallarına uygunluğunu doğrular (`INV-DEMAND-10..12`).
  3. Sistem talebi `OPEN` durumunda kaydeder ve `DemandPublishedEvent` olayını yayınlar.
  4. Sistem oluşturulan `demandId`, durum (`OPEN`) ve oluşturulma zamanını döner.
- **Alternatif / Hata Akışları:**
  - **2a.** `maxBudget < minBudget` veya `minBudget <= 0` ise `400 Bad Request` (`InvalidBudgetRangeException`).
  - **2b.** `expiresAt`, şimdiki zamandan en az 24 saat sonra veya en fazla 30 gün sonra değilse `400 Bad Request` (`InvalidExpirationWindowException`).
- **İş Kuralları (Invariants):**
  - **INV-DEMAND-10:** Başlık 10-150 karakter, açıklama 30-4000 karakter arasında olmalıdır.
  - **INV-DEMAND-11:** Bütçe aralığı pozitif olmalı ve `minBudget <= maxBudget` koşulunu sağlamalıdır.
  - **INV-DEMAND-12:** Son teklif süresi (`expiresAt`) `[now + 24h, now + 30d]` kapalı aralığında olmalıdır.
```

### UC-02: Açık Talebe Teklif Sunma (`specs/use-cases/UC-02-teklif-sunma.md`)

```markdown
# UC-02: Açık Talebe Teklif Sunma

- **Kimlik:** UC-02
- **Birincil Aktör:** Hizmet Sağlayıcı (`ROLE_PROVIDER`)
- **Hedef:** Açık bir talebe bağlayıcı fiyat ve teslim süresi içeren teklif sunmak.
- **Önkoşullar:**
  1. Hizmet Sağlayıcı hesabı `VERIFIED` durumunda ve aktif aboneliğe sahiptir.
  2. Hedef talep `OPEN` durumunda ve `now < demand.expiresAt` koşulu geçerlidir.
- **Ana Başarı Akışı:**
  1. Hizmet Sağlayıcı; `demandId`, teklif tutarı (`amount`, `currency`), tahmini süre (gün) ve kapak notunu gönderir.
  2. Sistem, uzmanın aynı talebe aktif bir teklifi olmadığını doğrular (`INV-PROP-01`).
  3. Sistem, teklif para biriminin talep para birimiyle eşleştiğini doğrular (`INV-PROP-02`).
  4. Sistem, talebin henüz maksimum teklif kotasına (varsayılan 20) ulaşmadığını doğrular (`INV-PROP-03`).
  5. Sistem teklifi `SUBMITTED` durumunda kaydeder ve `ProposalSubmittedEvent` yayınlar.
- **Alternatif / Hata Akışları:**
  - **1a.** Uzman doğrulanmamış veya aboneliği pasif ise `403 Forbidden` (`ProviderNotEligibleException`).
  - **2a.** Aynı uzmanın aktif teklifi varsa `409 Conflict` (`DuplicateProposalException`).
  - **4a.** Teklif kotası dolmuşsa `422 Unprocessable Entity` (`ProposalQuotaExceededException`).
```

### UC-03: Teklif Kabulü ve Sözleşme Başlatma (`specs/use-cases/UC-03-teklif-kabulu.md`)

```markdown
# UC-03: Teklif Kabulü ve Sözleşme Başlatma

- **Kimlik:** UC-03
- **Birincil Aktör:** Talep Sahibi (`ROLE_REQUESTER`)
- **Hedef:** Gelen tekliflerden yalnızca birini kabul ederek talebi kapatmak ve taraflar arasında sözleşme kaydını başlatmak.
- **Önkoşullar:**
  1. Aktör, ilgili talebin sahibidir (`demand.ownerId == actingUserId`).
  2. Talep `OPEN` durumundadır; seçilen teklif `SUBMITTED` durumundadır ve bu talebe aittir.
- **Ana Başarı Akışı:**
  1. Talep Sahibi, kabul etmek istediği `proposalId` ile isteği gönderir.
  2. Sistem iyimser kilitleme (optimistic locking) ile talebi `CLOSED` durumuna geçirir ve kazanan `proposalId`'yi işler (`INV-DEMAND-01..03`).
  3. Sistem `ProposalAcceptedEvent` olayını yayınlar.
  4. `proposal` modülü olayı dinleyerek kazanan teklifi `ACCEPTED`, aynı talebe ait diğer tüm `SUBMITTED` teklifleri `REJECTED` durumuna geçirir (`INV-PROP-04`).
  5. `contract` modülü olayı dinleyerek taraflar arasında `DRAFT` durumunda bir `ServiceContract` oluşturur (`INV-CONTRACT-01`).
- **Alternatif / Hata Akışları:**
  - **1a.** Aktör talep sahibi değilse `403 Forbidden` (`UnauthorizedDemandActionException`).
  - **2a.** Eşzamanlı başka bir istek talebi kapattıysa `409 Conflict` (`DemandNotOpenException` veya `OptimisticLockingFailureException`).
```

## 3. Adım Adım Uygulama (TeklifAkışı)

`UC-01` içindeki bütçe aralığı (`INV-DEMAND-11`) ve geçerlilik penceresi (`INV-DEMAND-12`) değişmezlerini Java 25 Value Object'leri olarak nasıl doğrudan koda yansıttığımıza bakalım:

```java
package com.teklifakisi.demand.domain;

import java.math.BigDecimal;
import java.time.Duration;
import java.time.Instant;
import java.util.Currency;
import java.util.Objects;

/**
 * Spec: UC-01 / INV-DEMAND-11
 */
public record BudgetRange(BigDecimal min, BigDecimal max, Currency currency) {

    public BudgetRange {
        Objects.requireNonNull(min, "min bütçe null olamaz");
        Objects.requireNonNull(max, "max bütçe null olamaz");
        Objects.requireNonNull(currency, "para birimi null olamaz");
        if (min.compareTo(BigDecimal.ZERO) <= 0) {
            throw new InvalidBudgetRangeException("Minimum bütçe sıfırdan büyük olmalıdır.");
        }
        if (max.compareTo(min) < 0) {
            throw new InvalidBudgetRangeException("Maksimum bütçe minimum bütçeden küçük olamaz.");
        }
    }
}
```

```java
package com.teklifakisi.demand.domain;

import java.time.Duration;
import java.time.Instant;
import java.util.Objects;

/**
 * Spec: UC-01 / INV-DEMAND-12
 */
public record ExpirationWindow(Instant expiresAt) {

    private static final Duration MIN_DURATION = Duration.ofHours(24);
    private static final Duration MAX_DURATION = Duration.ofDays(30);

    public static ExpirationWindow validate(Instant now, Instant expiresAt) {
        Objects.requireNonNull(now, "now null olamaz");
        Objects.requireNonNull(expiresAt, "expiresAt null olamaz");

        Instant earliest = now.plus(MIN_DURATION);
        Instant latest = now.plus(MAX_DURATION);

        if (expiresAt.isBefore(earliest) || expiresAt.isAfter(latest)) {
            throw new InvalidExpirationWindowException(
                    "Son teklif tarihi 24 saat ile 30 gün arasında olmalıdır: " + expiresAt
            );
        }
        return new ExpirationWindow(expiresAt);
    }
}
```

Bu tasarımın gücü şuradan gelir: `BudgetRange` ve `ExpirationWindow` bir kez oluşturulduğunda geçersiz olma ihtimalleri yoktur (Always-Valid Domain Model). Uygulama servislerinin her metodunda tekrar tekrar `if (max < min)` kontrolü yazma gereği ortadan kalkar.

## 4. Doğrulama, Test ve Korkuluklar

`UC-01` sınır değer analizini (boundary value analysis) JUnit 5 `@ParameterizedTest` ile doğrulayalım. Spesifikasyondaki `[now + 24h, now + 30d]` kapalı aralığının tam sınır noktalarını (23 saat 59 dakika, tam 24 saat, tam 30 gün, 30 gün 1 saniye) test etmek, LLM'in `<` yerine `<=` hatası yapmasını anında yakalar:

```java
package com.teklifakisi.demand.domain;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import java.time.Duration;
import java.time.Instant;

import static org.assertj.core.api.Assertions.assertThatCode;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

class ExpirationWindowTest {

    private static final Instant NOW = Instant.parse("2026-05-01T10:00:00Z");

    @ParameterizedTest
    @ValueSource(longs = {24 * 3600, 7 * 86400, 30 * 86400})
    @DisplayName("INV-DEMAND-12: 24 saat ile 30 gün kapalı aralığındaki süreler kabul edilir")
    void shouldAcceptValidExpirationDurations(long offsetSeconds) {
        Instant target = NOW.plus(Duration.ofSeconds(offsetSeconds));
        assertThatCode(() -> ExpirationWindow.validate(NOW, target))
                .doesNotThrowAnyException();
    }

    @ParameterizedTest
    @ValueSource(longs = {-60, 24 * 3600 - 1, 30 * 86400 + 1})
    @DisplayName("INV-DEMAND-12: Sınır dışındaki son teklif tarihleri reddedilir")
    void shouldRejectOutOfBoundsExpirationDurations(long offsetSeconds) {
        Instant target = NOW.plus(Duration.ofSeconds(offsetSeconds));
        assertThatThrownBy(() -> ExpirationWindow.validate(NOW, target))
                .isInstanceOf(InvalidExpirationWindowException.class);
    }
}
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste TeklifAkışı'nın komisyonsuz iş modelini, aktör rollerini ve platformun belkemiğini oluşturan üç çekirdek Sistem Kullanım Senaryosunu (`UC-01`, `UC-02`, `UC-03`) SDD standardında yazdık; `UC-01` değişmezlerini Always-Valid Value Object'ler ve sınır değer testleriyle doğruladık.

**Kontrol Listesi:**
- [x] Komisyonsuz talep-teklif modeli ve 3 aktör rolü tanımlandı.
- [x] `UC-01`, `UC-02` ve `UC-03` için tam Markdown kullanım senaryoları yazıldı.
- [x] `BudgetRange` ve `ExpirationWindow` ile `INV-DEMAND-11/12` kodlandı.
- [x] Sınır değer analizi yapan parametrik JUnit 5 testleri eklendi.

Bölüm 1'in son dersi olan **Ders 1.5**'te, tüm bu spesifikasyonların yaşayacağı `specs/` deposu yapısını, ilk mimari karar kaydımız olan **ADR-001**'i, otomatik spesifikasyon doğrulayıcıyı (linter) ve Claude Code ile ilk uçtan uca **"Spec -> Plan -> Code -> Verify"** döngüsünü çalıştıracağız.
