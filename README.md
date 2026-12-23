# SDD ve DDD ile Talep-Teklif Platformu: Java 25, Spring Modulith, Biçimsel Yöntemler ve Modern Donanım Mühendisliği

**📖 Online Okuma Sitesi:** https://aliturgutbozkurt.github.io/sdd-ddd-talep-teklif-platformu-kitap/  
**📄 PDF İndir:** [SDD-ve-DDD-ile-Talep-Teklif-Platformu.pdf](SDD-ve-DDD-ile-Talep-Teklif-Platformu.pdf)

**Simon Martinelli'nin Spec-Driven Development (SDD) ve AI Unified Process (AIUP) yaklaşımıyla, Claude Code ajanı eşliğinde, sıfırdan üretime komisyonsuz bir Talep-Teklif Platformu (*TeklifAkışı*) inşa etme rehberi.**

---

## Kitap Hakkında

Bu kitap; **Spec-Driven Development (SDD)**, **Domain-Driven Design (DDD)**, **Spring Modulith**, **Java 25**, **ArchUnit**, **Gözlemlenebilirlik (Observability)**, **Biçimsel Yöntemler (TLA+, Z3 SMT Çözücü, Lean 4)** ve **Modern Donanım Mühendisliği (Mechanical Sympathy, Virtual Threads, ZGC, SIMD/Vector API, AOT)** disiplinlerini tek bir gerçek dünya projesi üzerinde birleştirir.

Kitap boyunca **TeklifAkışı** adlı komisyonsuz bir talep-teklif platformunu adım adım inşa ediyoruz:
- **Paket kökü:** `com.teklifakisi`
- **Spring Modulith modülleri:** `requests`, `proposals`, `matching`, `contracts`, `notifications`, `reputation`, `disputes`, `shared`
- **Teknoloji yığını:** Java 25, Spring Boot 4 / Spring Modulith, jOOQ, PostgreSQL, Flyway, Testcontainers, ArchUnit, OpenTelemetry, Micrometer, TLA+, Z3, Lean 4, Claude Code (`CLAUDE.md`, Skills, Hooks, MCP)

## İçindekiler (14 Bölüm, 70 Ders)

1. **Bölüm 1:** Simon Martinelli'nin SDD Yaklaşımı, AIUP ve Claude Code Harness Mühendisliği (`bolum-01-sdd-ve-aiup-temelleri/`)
2. **Bölüm 2:** Stratejik DDD ile Talep-Teklif Alanının Keşfi ve Modellemesi (`bolum-02-stratejik-ddd-ve-domain-kesfi/`)
3. **Bölüm 3:** Java 25, Spring Boot ve Spring Modulith ile Modüler Monolit Temeli (`bolum-03-java25-ve-spring-modulith-temeli/`)
4. **Bölüm 4:** Taktiksel DDD — Değer Nesneleri, Varlıklar ve Aggregate Tasarımı (`bolum-04-taktiksel-ddd-ve-aggregate-tasarimi/`)
5. **Bölüm 5:** Veri Kalıcılığı — jOOQ, Flyway, PostgreSQL ve CQRS Ayrımı (`bolum-05-veri-kaliciligi-jooq-ve-cqrs/`)
6. **Bölüm 6:** Uygulama Servisleri, Olay Güdümlü Modül İletişimi ve Eşleştirme Motoru (`bolum-06-olay-gudumlu-modul-iletisimi/`)
7. **Bölüm 7:** ArchUnit ve Spring Modulith ile Mimari Yönetişim ve AI Korkulukları (`bolum-07-archunit-ve-mimari-yonetisim/`)
8. **Bölüm 8:** Biçimsel Yöntemlere Giriş ve TLA+ ile Dağıtık Durum Model Denetimi (`bolum-08-bicimsel-yontemler-ve-tla-plus/`)
9. **Bölüm 9:** Z3 SMT Çözücü ile İş Kuralları, Fiyatlandırma ve Kısıt Doğrulaması (`bolum-09-z3-smt-cozucu-ve-kisit-dogrulama/`)
10. **Bölüm 10:** Lean 4 İspat Yardımcısı ile Çekirdek Domain Değişmezlerinin Matematiksel İspatı (`bolum-10-lean4-ispat-yardimcisi/`)
11. **Bölüm 11:** Modern Donanımdan En İyi Şekilde Yararlanma — Java 25 ve Mekanik Sempati (`bolum-11-modern-donanim-ve-java25-performans/`)
12. **Bölüm 12:** Gözlemlenebilirlik (Observability) — OpenTelemetry, Micrometer ve İş Metrikleri (`bolum-12-gozlemlenebilirlik-opentelemetry/`)
13. **Bölüm 13:** API, Arayüz ve Sözleşme Odaklı Entegrasyonlar (`bolum-13-api-arayuz-ve-sozlesme-testleri/`)
14. **Bölüm 14:** Üretim Hazırlığı, Güvenlik, Evrimsel Mimari ve Uçtan Uca Teslim (`bolum-14-uretim-hazirligi-ve-evrimsel-mimari/`)

## PDF Derleme

Tüm 70 Markdown ders dosyasından nihai PDF kitabı üretmek için:

```bash
python3 build_book.py
```

Çıktı dosyası: `SDD-ve-DDD-ile-Talep-Teklif-Platformu.pdf`
