# Ders 8.1: Testler Neden Yetmez? SDD + Biçimsel Yöntemler Birleşimi

> **Hedef:** Geleneksel birim ve entegrasyon testlerinin eşzamanlılık (concurrency) ve dağıtık sistem hatalarını neden sistematik olarak kaçırdığını kavramak; Simon Martinelli'nin Spesifikasyon Güdümlü Geliştirme (SDD) piramidine TLA+, Z3 ve Lean 4 biçimsel doğrulama katmanını entegre etmek.

## 1. Kavramsal Temel ve Mimari Gerekçe

Edsger W. Dijkstra'nın 1969 NATO Yazılım Mühendisliği Konferansı'nda dile getirdiği ünlü söz, bugün dağıtık sistemlerde ve yapay zekâ destekli kod üretiminde her zamankinden daha geçerlidir:

> *"Program testing can be used to show the presence of bugs, but never to show their absence."*  
> (Program testi hataların varlığını göstermek için kullanılabilir, ancak yokluğunu göstermek için asla.)

**TeklifAkışı** platformunu düşünelim. Önceki bölümlerde Spring Modulith ile sınırlandırılmış bağlamları (`requests`, `proposals`, `contracts`, `billing`), jOOQ ile tip güvenli veri erişimini, ArchUnit ile mimari korkulukları ve Testcontainers ile PostgreSQL entegrasyon testlerini kurduk. %90'ın üzerinde satır kapsamasına (line coverage) ulaştık. Peki bu, üretim ortamında şu senaryoların **asla** yaşanmayacağını garanti eder mi?

1. **Çifte Kazanan (Double-Accept) Yarış Durumu:** Müşteri iki farklı sekmede aynı talebe ait `Teklif-A` ve `Teklif-B` için milisaniyeler içinde "Kabul Et" butonuna basar. İki HTTP isteği farklı sanal iş parçacıklarında (Virtual Threads) aynı `version = 1` satırını okur. İkisinin de birim testi geçer, ancak üretimde tek talebe iki kazanan sözleşme kesilir.
2. **Kısmi Çökme ve Kayıp Olay (Lost Event):** `proposals` modülü teklifi kabul eder, transaction commit olur ama Outbox tablosundaki olayı okuyan işçi (worker) JVM çökmeden hemen önce `contracts` modülüne mesajı yarım iletir.
3. **Sessiz İş Kuralı Çelişkisi:** Komisyon oranları, KDV indirimi, alt limit tavanı ve taksit yuvarlama kuralları tek tek test edildiğinde doğru çalışır; ancak belirli bir fiyat + kategori + kampanya kombinasyonunda negatif komisyon veya tutarsız fatura üretir.

Birim testleri **örneklem tabanlıdır** (example-based): Yalnızca geliştiricinin veya yapay zekâ ajanının hayal edebildiği girdi ve zamanlama (interleaving) kombinasyonlarını dener. Oysa $N$ adet eşzamanlı işlemin her biri $K$ adımdan oluşuyorsa, olası yürütme sırası sayısı kombinatoryal olarak patlar:

$$\text{Olası Interleaving Sayısı} = \frac{(N \cdot K)!}{(K!)^N}$$

Sadece 3 iş parçacığı ve her birinde 4 atomik adım olsa bile $\frac{12!}{(4!)^3} = 34.650$ farklı zamanlama sırası oluşur. Bir JUnit testi bu uzaydan yalnızca 1 veya 2 yolu gezer. **Biçimsel Yöntemler (Formal Methods)** ise bu durum uzayının tamamını matematiksel olarak tarar veya tümdengelimle kanıtlar.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

Simon Martinelli'nin SDD yaklaşımında temel ilke şudur: *Koddan önce niyet (spec) yazılır, kod bu niyetin türevidir.* Ancak doğal dille (Markdown) yazılmış bir spesifikasyonun kendisi belirsizlik (ambiguity) veya gizli çelişki barındırabilir. Yapay zekâ (Claude Code) belirsiz bir Markdown spec'ten çok temiz görünen ama yarış durumuna açık Java kodu üretebilir.

Bu boşluğu kapatmak için SDD piramidine **Biçimsel Doğrulama Katmanı** ekliyoruz:

| SDD Piramidi Katmanı | Araç / Artefakt | Çözdüğü Problem | TeklifAkışı Örneği |
| :--- | :--- | :--- | :--- |
| 1. Niyet & Alan Dili | Markdown Spec (`specs/*.md`) | İş kuralları ve Bounded Context dili | `award-proposal.md` |
| 2. Dağıtık Durum Modeli | **TLA+ / TLC** | Eşzamanlılık, yarış durumu, Outbox liveness | `ProposalAwarding.tla`, `OutboxDelivery.tla` |
| 3. Kısıt & Kural Tutarlılığı | **Z3 SMT Solver** | Çelişen iş kuralları, fiyat/komisyon sınırları | Komisyon ve geçerlilik penceresi kısıtları |
| 4. Çekirdek Değişmez Kanıtı | **Lean 4** | Matematiksel değişmezlik ve tip güvenliği | Para aritmetiği ve durum makinesi geçişleri |
| 5. Mimari & Kod Korkulukları | ArchUnit + jOOQ + Testcontainers | Uygulamanın modele ve sınırlara sadakati | `AwardProposalUseCaseIT` |

> **Tasarım Kararı (ADR-014):** TeklifAkışı'nda her CRUD ekranı için biçimsel model yazılmaz. Biçimsel yöntemler yalnızca **yüksek riskli çekirdek değişmezlere (Core Invariants)** uygulanır: (1) Teklif kabulü / çifte kazanan önleme, (2) Outbox olay teslimatı, (3) Fiyat/komisyon hesaplama kuralları ve (4) Sözleşme durum makinesi.

Aşağıda, bir SDD spesifikasyonunun biçimsel doğrulama kontratı içerecek şekilde nasıl genişletildiğini görüyoruz (`specs/proposals/award-proposal.md`):

```markdown
# Use Case: Teklif Kabul Etme (Award Proposal)

## İş Değişmezleri (Invariants)
- **INV-AWARD-01 (Safety):** Bir `ServiceRequest` için en fazla 1 adet `Proposal` `ACCEPTED` durumunda olabilir.
- **INV-AWARD-02 (Safety):** `CLOSED` veya `EXPIRED` durumundaki bir talebe ait teklif kabul edilemez.
- **INV-AWARD-03 (Liveness):** Bir teklif `ACCEPTED` olduğunda, ilgili `Contract` kaydı sonlu sürede (eventually) tam olarak 1 kez oluşturulur.

## Biçimsel Doğrulama Eşlemesi (Formal Verification Mapping)
- TLA+ Modeli: `formal/tla/ProposalAwarding.tla` (TLC ile 0 hata zorunlu)
- Outbox Modeli: `formal/tla/OutboxDelivery.tla` (TLC liveness + safety zorunlu)
- Java Uygulaması: `com.teklifakisi.proposals.application.AwardProposalUseCase`
```

## 3. Adım Adım Uygulama (TeklifAkışı)

Önce geleneksel bir birim testinin nasıl **yanıltıcı yeşil ışık** verdiğini somut Java 25 koduyla görelim. Aşağıdaki `NaiveAwardProposalService` sınıfı ilk bakışta tüm iş kurallarını kontrol ediyor gibi görünür:

```java
package com.teklifakisi.proposals.application;

import java.util.UUID;

public final class NaiveAwardProposalService {

    private final RequestRepository requestRepository;
    private final ProposalRepository proposalRepository;

    public NaiveAwardProposalService(
            RequestRepository requestRepository,
            ProposalRepository proposalRepository) {
        this.requestRepository = requestRepository;
        this.proposalRepository = proposalRepository;
    }

    // DİKKAT: Check-Then-Act (Kontrol Et -> Güncelle) yarış durumuna açık!
    public void award(UUID requestId, UUID proposalId) {
        var request = requestRepository.findById(requestId)
                .orElseThrow(() -> new IllegalArgumentException("Talep bulunamadı"));

        if (!request.isOpen()) {
            throw new IllegalStateException("Talep artık teklif kabulüne kapalı");
        }

        var proposal = proposalRepository.findById(proposalId)
                .orElseThrow(() -> new IllegalArgumentException("Teklif bulunamadı"));

        // İki eşzamanlı iş parçacığı tam bu noktaya aynı anda ulaşabilir!
        requestRepository.markAsAwarded(requestId);
        proposalRepository.markAsAccepted(proposalId);
    }
}
```

Bu kod için yazılan klasik JUnit 5 testi `award(reqId, propA)` çağrısını tek iş parçacığında çalıştırır ve geçer. Ardından ikinci bir test, talep kapalıyken `IllegalStateException` fırlatıldığını doğrular ve o da geçer. Test kapsaması %100'dür!

Şimdi projemizde biçimsel spesifikasyonların yaşayacağı dizin yapısını ve Gradle/Maven doğrulama kancasını oluşturalım:

```text
teklifakisi/
├── specs/
│   └── proposals/
│       └── award-proposal.md          # SDD doğal dil spesifikasyonu
├── formal/
│   ├── tla/
│   │   ├── ProposalAwarding.tla       # TLA+ eşzamanlılık modeli
│   │   ├── ProposalAwarding.cfg       # TLC model denetleyici ayarları
│   │   └── OutboxDelivery.tla         # Outbox liveness/safety modeli
│   ├── z3/
│   │   └── pricing_rules.py           # Z3 SMT kısıt doğrulayıcı
│   └── lean/
│       └── TeklifAkisi/Money.lean     # Lean 4 çekirdek kanıtları
└── src/main/java/com/teklifakisi/     # Spring Modulith uygulaması
```

Biçimsel spesifikasyonları CI hattına bağlayan basit bir doğrulama betiği (`scripts/verify-formal.sh`) ile her PR'da tasarım seviyesi regresyonlarını yakalayabiliriz:

```bash
#!/usr/bin/env bash
set -euo pipefail

TLA_JAR="${TLA2TOOLS_JAR:-$HOME/.tla/tla2tools.jar}"

echo "[1/2] TLC Model Denetleyici çalıştırılıyor: ProposalAwarding.tla"
java -XX:+UseParallelGC -cp "$TLA_JAR" tlc2.TLC \
  -workers auto \
  -deadlock \
  -config formal/tla/ProposalAwarding.cfg \
  formal/tla/ProposalAwarding.tla

echo "[2/2] Biçimsel doğrulama başarıyla tamamlandı."
```

## 4. Doğrulama, Test ve Korkuluklar

"Birim testi yetmez" demek "birim testini bırakıyoruz" anlamına gelmez. Tam tersine, biçimsel yöntemler **tasarımın doğruluğunu** (design correctness), testler ise **uygulamanın tasarıma sadakatini** (implementation conformance) doğrular.

TeklifAkışı projesinde bu iki dünyayı birleştiren üçlü doğrulama korkuluğu uygularız:

1. **Tasarım Korkuluğu (TLA+ / TLC):** Kod yazılmadan önce veya kritik bir protokol değiştiğinde tüm olası interleaving'ler taranır. `AtMostOneAccepted` ihlal edilirse TLC milisaniyeler içinde en kısa hata izini (counterexample trace) üretir.
2. **Eşzamanlılık Kanıt Testi (Java + CyclicBarrier + Testcontainers):** TLC'nin ortaya çıkardığı yarış durumu senaryosu, gerçek PostgreSQL üzerinde `CountDownLatch` / `CyclicBarrier` ile yeniden üretilir ve `WHERE version = ?` düzeltmesinin gerçekten engellediği doğrulanır.
3. **Claude Code Harness Kuralı:** `CLAUDE.md` dosyasına eklenen bir kural ile `formal/tla/` altındaki değişmezlerden biri etkileniyorsa, ajanın önce TLA+ modelini güncelleyip `tlc2.TLC` çalıştırmadan Java kodunu değiştirmemesi zorunlu kılınır.

```markdown
## CLAUDE.md — Biçimsel Doğrulama Kuralı
- `proposals` ve `contracts` modüllerindeki durum geçişlerini veya eşzamanlılık
  kilitlemesini değiştirmeden önce `formal/tla/` altındaki ilgili `.tla` modelini
  güncelle ve `scripts/verify-formal.sh` komutunu 0 hata ile geçir.
- TLC karşı-örnek (counterexample) üretirse, Java koduna geçmeden önce tasarım
  hatasını gider.
```

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

Bu derste şu temel ilkeleri oturttuk:
- [x] Birim ve entegrasyon testleri örneklem tabanlıdır; eşzamanlı zamanlama (interleaving) uzayının yalnızca küçük bir kesitini görür.
- [x] SDD piramidine TLA+, Z3 ve Lean 4 katmanını eklemek, doğal dil spesifikasyonlarındaki gizli çelişkileri kod yazmadan önce yakalar.
- [x] Biçimsel doğrulama her CRUD işlemi için değil, TeklifAkışı'nın yüksek riskli çekirdek değişmezleri için hedefli olarak uygulanır.
- [x] `formal/` dizin yapısı ve `CLAUDE.md` kuralı ile biçimsel doğrulama doğrudan geliştirme döngüsüne (harness) bağlandı.

**Sonraki Ders (8.2):** TLA+ ve PlusCal'ın temel yapı taşlarını — durum uzayı (`Init`, `Next`), zamansal mantık operatörleri (`[]`, `<>`, `~>`), Güvenlik (*Safety*) ve Canlılık (*Liveness*) farkını — TeklifAkışı için yazacağımız ilk çalıştırılabilir TLA+ modülü üzerinden öğreneceğiz.
