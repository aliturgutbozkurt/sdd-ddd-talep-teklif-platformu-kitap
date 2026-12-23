# Ders 2.5: Claude Code ile Stratejik Modelden Markdown Spesifikasyonlarına Dönüşüm

> **Hedef:** Event Storming, Ortak Dil ve Context Map çıktılarını **Claude Code** ile her Bounded Context için yapısal `specs/contexts/<modul>/spec.md` spesifikasyonlarına dönüştürmek, çapraz bağlam tutarlılık denetimi (Cross-Context Consistency Audit) yapmak ve taktiksel DDD aşamasına geçmeden önce modül sınır spesifikasyonlarını onaylamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Stratejik DDD çalışmaları sıklıkla bir kırılma noktasında başarısız olur: Beyaz tahtada harika bir Event Storming ve Context Map çıkarılır, ancak kodlama başladığında bu kararlar hızla unutulur. Bunun temel sebebi stratejik kararlar ile günlük geliştirme akışı arasında **makine tarafından okunabilir bir köprü** olmamasıdır.

Simon Martinelli'nin SDD yaklaşımında bu köprü, her Bounded Context için oluşturulan standartlaştırılmış **`specs/contexts/<modul>/spec.md`** dosyasıdır. Her modül spesifikasyonu şunları kesin ve belirsizlikten uzak bir biçimde tanımlar:
- Modülün sorumluluk alanı ve alt alan sınıfı (Core / Supporting / Generic)
- Modüle özgü Ortak Dil terimleri
- Aggregate Root'lar ve korunması gereken değişmezler (Invariants)
- Dışarıdan aldığı komutlar (Commands), ürettiği olaylar (Published Events) ve dinlediği olaylar (Subscribed Events)
- Kabul kriterleri (Given-When-Then senaryoları)

Bu aşamada Claude Code'u yalnızca "kod yazan bir araç" olarak değil, **stratejik spesifikasyon üreticisi ve tutarlılık denetçisi** olarak konumlandırırız. İnsan mimar kararları onaylar; Claude Code ise tüm modüller arasındaki olay isimlerinin, alan tiplerinin ve bağımlılık yönlerinin birbirini tutup tutmadığını saniyeler içinde denetler.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nda `specs/` klasörünün stratejik aşama sonundaki standart dizin yapısı şu şekilde sabitlenir:

```text
specs/
├── discovery/
│   └── event-storming-lifecycle.md
├── domain/
│   └── ubiquitous-language.md
├── architecture/
│   └── bounded-contexts.md
└── contexts/
    ├── requests/spec.md
    ├── matching/spec.md
    ├── proposals/spec.md
    ├── contracts/spec.md
    ├── disputes/spec.md
    ├── reputation/spec.md
    └── notifications/spec.md
```

### Claude Code Etkileşim Deseni: İki Aşamalı Üretim ve Denetim

Stratejik modelden modül spesifikasyonu üretirken tek bir dev prompt yerine **iki aşamalı harness akışı** kullanırız:

1. **Aşama 1 (Üretim Prompt'u):** Claude Code, `event-storming-lifecycle.md`, `ubiquitous-language.md` ve `bounded-contexts.md` dosyalarını okuyarak tek bir modül için `specs/contexts/proposals/spec.md` taslağını üretir.
2. **Aşama 2 (Çapraz Bağlam Denetim Prompt'u):** Tüm modüllerin `spec.md` dosyaları oluştuktan sonra Claude Code'a bir "Adversarial Auditor" rolü verilerek şu çelişkiler aranır:
   - Bir modülün dinlediğini (`Subscribed Events`) söylediği olay, Upstream modülün yayınladığı (`Published Events`) listede birebir aynı isim ve alanlarla var mı?
   - Herhangi bir `spec.md` içinde yasaklı eşanlamlılar (`Bid`, `Offer`, `Order`) geçiyor mu?
   - Döngüsel bağlam bağımlılığı (`A -> B -> A`) oluşmuş mu?

## 3. Adım Adım Uygulama (TeklifAkışı)

### Adım 1: Claude Code ile `proposals` Bağlam Spesifikasyonunu Üretme

Terminalde Claude Code'a vereceğimiz odaklanmış SDD prompt'u şöyledir:

```markdown
@specs/discovery/event-storming-lifecycle.md
@specs/domain/ubiquitous-language.md
@specs/architecture/bounded-contexts.md

Yukarıdaki stratejik dokümanları tek doğruluk kaynağı kabul ederek `proposals` Bounded Context'i
için `specs/contexts/proposals/spec.md` dosyasını oluştur.

Zorunlu bölümler:
1. Modül Özeti ve Alt Alan Sınıfı
2. Komutlar (Commands) ve Ön Koşullar
3. Değişmezler (Invariants — INV-PROP-01 formatında numaralı)
4. Yayınlanan Olaylar (Published Language) ve Dinlenen Olaylar
5. Kabul Senaryoları (Given-When-Then)

Kısıtlar:
- `ubiquitous-language.md` dışındaki yasaklı terimleri kullanma.
- `contracts` veya `disputes` modüllerine herhangi bir bağımlılık yazma.
```

Bu etkileşim sonucunda üretilen ve mimar tarafından onaylanan `specs/contexts/proposals/spec.md` dosyası şu kalitede olur:

```markdown
# Modül Spesifikasyonu: `proposals` (Teklif Yönetimi)

- **Bounded Context:** `com.teklifakisi.proposals`
- **Alt Alan Sınıfı:** Core Domain
- **Sorumluluk:** Yayınlanmış bir `ServiceRequest` için hizmet sağlayıcıların teklif sunması,
  tekliflerini geri çekmesi ve müşterinin tek bir teklifi kabul etmesi süreçlerini yönetmek.
- **İzin Verilen Bağımlılıklar:** `shared`, `requests::events`, `matching::events`

## 1. Komutlar (Commands)
| Komut | Aktör | Girdi Alanları | Çıktı / Olay |
| :--- | :--- | :--- | :--- |
| `SubmitProposal` | Provider | `requestId`, `providerId`, `offeredAmount`, `currency`, `estimatedDays`, `scopeSummary` | `ProposalSubmittedEvent` |
| `WithdrawProposal` | Provider | `proposalId`, `providerId` | `ProposalWithdrawnEvent` |
| `AcceptProposal` | Customer | `proposalId`, `requestId`, `customerId` | `ProposalAcceptedEvent` |

## 2. Değişmezler (Invariants)
- **INV-PROP-01 (Pozitif Tutar):** `offeredAmount > 0` ve `estimatedDays >= 1` olmalıdır.
- **INV-PROP-02 (Bütçe Tavanı):** Teklif tutarı, ilgili `ServiceRequest`'in `maxBudgetAmount` değerini aşamaz.
- **INV-PROP-03 (Tekil Aktif Teklif):** Aynı `providerId`, aynı `requestId` için eşzamanlı en fazla 1 adet `SUBMITTED` teklife sahip olabilir.
- **INV-PROP-04 (Tekil Kabul):** Bir `requestId` için en fazla 1 adet `Proposal` `ACCEPTED` durumuna geçebilir; bir teklif kabul edildiğinde aynı talebe ait diğer tüm `SUBMITTED` teklifler `REJECTED` durumuna geçer.
- **INV-PROP-05 (Süre Kontrolü):** `ServiceRequest` süresi dolmuş (`now > expiresAt`) ise yeni teklif sunulamaz.

## 3. Olay Sözleşmeleri
- **Dinlenen Olaylar (Subscribed):**
  - `requests::events.ServiceRequestPublishedEvent` (yerel okuma projeksiyonu: `requestId`, `maxBudgetAmount`, `currency`, `expiresAt`)
  - `matching::events.ProviderMatchedEvent` (yalnızca eşleşen/yetkili sağlayıcı kontrolü)
- **Yayınlanan Olaylar (Published Language):**
  - `proposals::events.ProposalSubmittedEvent`
  - `proposals::events.ProposalAcceptedEvent` (v1)

## 4. Kabul Senaryoları (Given-When-Then)
- **Senaryo 1 (Başarılı Teklif Kabulü ve Otomatik Red):**
  - *Given:* `REQ-100` talebi için Sağlayıcı A (`PROP-1`, 10.000 TRY) ve Sağlayıcı B (`PROP-2`, 12.000 TRY) teklif sunmuştur.
  - *When:* Müşteri `AcceptProposal(PROP-1)` komutunu çalıştırır.
  - *Then:* `PROP-1` durumu `ACCEPTED`, `PROP-2` durumu `REJECTED` olur ve `ProposalAcceptedEvent(v1)` yayınlanır.
- **Senaryo 2 (Bütçe Tavanı İhlali):**
  - *Given:* `REQ-100` talebinin `maxBudgetAmount` değeri 15.000 TRY'dir.
  - *When:* Sağlayıcı C 16.500 TRY tutarında `SubmitProposal` gönderir.
  - *Then:* İşlem `INV-PROP-02` ihlali ile reddedilir ve hiçbir olay yayınlanmaz.
```

### Adım 2: Çapraz Bağlam Tutarlılık Denetimi (Cross-Context Audit)

Tüm modül spesifikasyonları yazıldıktan sonra Claude Code ile çapraz tutarlılık denetimi çalıştırırız:

```markdown
`specs/contexts/*/spec.md` altındaki tüm spesifikasyonları ve `specs/domain/ubiquitous-language.md`
dosyasını birlikte denetle. Yalnızca şu 4 hata sınıfını raporla:
1. Sahiplik çakışması: Aynı değişmez (invariant) iki farklı bağlamda mı tanımlanmış?
2. Olay uyumsuzluğu: Bir modülün dinlediği olay, Upstream modülün yayınladığı olayla birebir eşleşiyor mu?
3. Yasaklı terim sızıntısı: `Offer`, `Bid`, `Quote`, `Order`, `Ticket` kelimeleri geçmiş mi?
4. Bağımlılık ihlali: `specs/architecture/bounded-contexts.md` kurallarına aykırı yön var mı?
```

## 4. Doğrulama, Test ve Korkuluklar

Modül spesifikasyonlarının onaylanması (Spec Sign-Off), yalnızca görsel bir okuma değil, CI hattında çalışabilen hafif bir **Spec Linter** betiğiyle de güvence altına alınır. Böylece sonraki sprintlerde bir geliştirici veya AI ajanı spesifikasyona yasaklı bir terim eklerse veya zorunlu bir bölümü silerse PR reddedilir:

```bash
#!/usr/bin/env bash
set -euo pipefail

REQUIRED_SECTIONS=("## 1. Komutlar" "## 2. Değişmezler" "## 3. Olay Sözleşmeleri" "## 4. Kabul Senaryoları")
FORBIDDEN_TERMS=("Offer" "Bid" "Quote" "Ticket")

for spec in specs/contexts/*/spec.md; do
  echo "Denetleniyor: $spec"
  for section in "${REQUIRED_SECTIONS[@]}"; do
    grep -q "$section" "$spec" || { echo "HATA: '$section' eksik -> $spec"; exit 1; }
  done
  for term in "${FORBIDDEN_TERMS[@]}"; do
    if grep -E "\b${term}\b" "$spec" >/dev/null; then
      echo "HATA: Yasaklı terim '$term' tespit edildi -> $spec"
      exit 1
    fi
  done
done

echo "Tüm Bounded Context spesifikasyonları SDD denetiminden geçti."
```

Spec Sign-Off kontrol listesi onaylandığında her `spec.md` dosyasının üstüne `status: APPROVED` etiketi eklenir ve Git'te `spec-baseline-v1` etiketiyle mühürlenir. Artık hiçbir taktiksel kod, bu onaylı spesifikasyonlar olmadan yazılmaz.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste ve Bölüm 2'nin genelinde TeklifAkışı platformunun stratejik omurgasını eksiksiz biçimde inşa ettik:

- **Ders 2.1:** Event Storming ile 6 çekirdek Domain Event ve kritik Hotspot'lar keşfedildi.
- **Ders 2.2:** Ortak Dil sözlüğü (`ubiquitous-language.md`) ve ArchUnit sözlük korkulukları kuruldu.
- **Ders 2.3:** Core, Supporting ve Generic alt alanlar ile Spring Modulith modül sınırları tanımlandı.
- **Ders 2.4:** Context Map, Published Language ve Anti-Corruption Layer (ACL) sözleşmeleri tasarlandı.
- **Ders 2.5:** Claude Code ile tüm stratejik kararlar modül bazlı `specs/contexts/<modul>/spec.md` dosyalarına dönüştürülüp çapraz tutarlılık denetiminden geçirildi.

Stratejik haritamız ve onaylı spesifikasyonlarımız hazır. **Bölüm 3'te** artık modüllerin içine girerek **Taktiksel DDD** dünyasına geçeceğiz: Java 25 `record` ve `sealed` tipleriyle zengin Aggregate Root'lar, Value Object'ler, Domain Service'ler ve Spring Modulith içi olay mekanizmalarını sıfırdan kodlayacağız.
