# Ders 13.1: Pragmatik Arayüz Seçenekleri: Vaadin Full-Stack Java vs. REST/OpenAPI + Modern Web

> **Hedef:** TeklifAkışı platformunda iç operasyon/yönetim ekranları için Simon Martinelli'nin Vaadin + jOOQ (`RecordGrid`) full-stack Java yaklaşımını, dış istemciler (mobil ve modern web) için ise REST/OpenAPI 3.1 katmanını aynı Hexagonal çekirdek üzerinde hibrit **Driving Adapter** mimarisiyle konumlandırmak.

## 1. Kavramsal Temel ve Mimari Gerekçe

Modern kurumsal sistemlerde en sık yapılan mimari hatalardan biri, **tek bir arayüz teknolojisini tüm kullanım senaryolarına zorlamaktır**. Bir yanda "her şey SPA (React/Angular) + REST olmalıdır" dogması iç yönetim ekranlarında gereksiz JSON serileştirme, TypeScript DTO kopyalama ve CORS/auth karmaşası üretirken; diğer yanda "her şey sunucu taraflı UI (Vaadin/Thymeleaf) olmalıdır" yaklaşımı mobil uygulamalar, üçüncü parti ERP entegrasyonları ve SEO odaklı kamusal vitrinler için yetersiz kalır.

Simon Martinelli'nin pragmatik yaklaşımı bu ikilemi **Hexagonal Architecture (Ports & Adapters)** üzerinden çözer:

- **İç Yönetim ve Operasyon Paneli (Backoffice / Tedarikçi Operasyon):** Yoğun veri tabloları, karmaşık filtreler, anlık doğrulamalar ve sık değişen iş formları içerir. Vaadin Flow + jOOQ birleşimiyle tek dilde (Java 25), sıfır REST boilerplate'i ile doğrudan **Application Service** ve **jOOQ Query Port** katmanlarına bağlanır.
- **Kamusal Web, Mobil Uygulama ve B2B Entegrasyon:** Zengin istemci deneyimi, çevrimdışı çalışma veya dış sistemlerin programatik erişimini gerektirir. Burada **OpenAPI 3.1** sözleşmesine bağlı ince (thin) bir **REST Controller** adaptörü devreye girer.

| Kriter | Vaadin Flow + jOOQ (İç Panel) | REST / OpenAPI 3.1 + Web/Mobil |
|---|---|---|
| Hedef Kullanıcı | Operasyon ekibi, kategori yöneticisi, moderatör | Talep sahipleri, tedarikçi mobil uygulaması, ERP sistemleri |
| Tip Güvenliği | Uçtan uca Java + jOOQ `Record` (derleme zamanı) | OpenAPI şemasından üretilen istemci DTO'ları |
| Ağ Maliyeti / Durum | Sunucu taraflı durum (WebSocket / UIDL) | Durumsuz (Stateless) HTTP, CDN ve önbellek dostu |
| Geliştirme Hızı | Yüksek (tek dil, tek build, sıfır JSON eşleme) | Orta (API sözleşmesi, versiyonlama, istemci senkronizasyonu) |
| Mimari Rolü | `Driving Adapter` (`adapter.in.vaadin`) | `Driving Adapter` (`adapter.in.rest`) |

Her iki adaptör de **aynı uygulama katmanı (Application Layer) komutlarını ve sorgularını** çağırır. İş kuralları, değişmezler (invariants) ve yetkilendirme sınırları asla Vaadin bileşenlerine veya REST controller'larına sızmaz.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

TeklifAkışı'nın arayüz mimarisi için `specs/architecture/ADR-013-hybrid-driving-adapters.md` spesifikasyonu aşağıdaki sözleşmeyi sabitler:

```markdown
# ADR-013: Hibrit Driving Adapter Mimarisi (Vaadin + REST/OpenAPI)

## Bağlam
TeklifAkışı hem yüksek hacimli dış istemcilere (mobil/web) hem de operasyon
ekibinin moderasyon ve uyuşmazlık yönetimi ekranlarına hizmet vermektedir.

## Karar
1. `com.teklifakisi.<modul>.adapter.in.rest`: Dış tüketiciler için OpenAPI 3.1
   uyumlu, durumsuz REST uç noktalarını barındırır.
2. `com.teklifakisi.<modul>.adapter.in.vaadin`: Yalnızca iç operasyon paneli
   (`ROLE_OPERATIONS`, `ROLE_ADMIN`) için Vaadin Flow görünümlerini barındırır.
3. Her iki adaptör yalnızca `application` paketindeki Use Case sınıflarını
   (komutlar) ve `query` paketindeki jOOQ projeksiyon servislerini çağırır.
4. Adaptörler birbirine bağımlı olamaz (`vaadin` -> `rest` veya `rest` -> `vaadin` YASAK).

## Kabul Kriterleri
- Yeni bir talep oluşturma kuralı değiştiğinde yalnızca `domain` ve `application`
  katmanı güncellenir; hem Vaadin hem REST adaptörü aynı kuralı otomatik uygular.
- İç yönetim tablosu 100.000+ talep kaydında sayfalama ve sıralamayı jOOQ
  `DSLContext` üzerinden veritabanı seviyesinde (LIMIT/OFFSET veya Keyset) yapar.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

Önce her iki adaptörün ortak tüketeceği **Application Use Case** ve **jOOQ Okuma Modeli (Read Model)** sözleşmelerini görelim.

### 3.1. Ortak Uygulama Kapısı (Application Port)

```java
package com.teklifakisi.talep.application;

import com.teklifakisi.talep.domain.TalepId;
import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

public record TalepOzetiDto(
        UUID id,
        String baslik,
        String kategoriKodu,
        String durum,
        BigDecimal tavanButce,
        String paraBirimi,
        int teklifSayisi,
        Instant olusturulmaZamani
) {}

public interface TalepSorguPortu {
    java.util.List<TalepOzetiDto> listele(String durumFiltresi, int offset, int limit);
    long toplamSayi(String durumFiltresi);
}
```

### 3.2. jOOQ Tabanlı Okuma Adaptörü (Veritabanı Seviyesinde Sayfalama)

Simon Martinelli'nin jOOQ yaklaşımında okuma ekranları JPA Entity yüklemeden doğrudan tip-güvenli SQL projeksiyonu ile beslenir:

```java
package com.teklifakisi.talep.adapter.out.persistence;

import static com.teklifakisi.jooq.Tables.TALEPLER;
import static com.teklifakisi.jooq.Tables.TEKLIFLER;

import com.teklifakisi.talep.application.TalepOzetiDto;
import com.teklifakisi.talep.application.TalepSorguPortu;
import java.util.List;
import org.jooq.Condition;
import org.jooq.DSLContext;
import org.jooq.impl.DSL;
import org.springframework.stereotype.Repository;

@Repository
class JooqTalepSorguAdaptoru implements TalepSorguPortu {

    private final DSLContext dsl;

    JooqTalepSorguAdaptoru(DSLContext dsl) {
        this.dsl = dsl;
    }

    @Override
    public List<TalepOzetiDto> listele(String durumFiltresi, int offset, int limit) {
        Condition kosul = durumKosulu(durumFiltresi);

        return dsl.select(
                        TALEPLER.ID,
                        TALEPLER.BASLIK,
                        TALEPLER.KATEGORI_KODU,
                        TALEPLER.DURUM,
                        TALEPLER.TAVAN_BUTCE,
                        TALEPLER.PARA_BIRIMI,
                        DSL.count(TEKLIFLER.ID).as("teklif_sayisi"),
                        TALEPLER.OLUSTURULMA_ZAMANI
                )
                .from(TALEPLER)
                .leftJoin(TEKLIFLER).on(TEKLIFLER.TALEP_ID.eq(TALEPLER.ID))
                .where(kosul)
                .groupBy(TALEPLER.ID)
                .orderBy(TALEPLER.OLUSTURULMA_ZAMANI.desc())
                .offset(offset)
                .limit(limit)
                .fetchInto(TalepOzetiDto.class);
    }

    @Override
    public long toplamSayi(String durumFiltresi) {
        return dsl.fetchCount(TALEPLER, durumKosulu(durumFiltresi));
    }

    private Condition durumKosulu(String durumFiltresi) {
        return (durumFiltresi == null || durumFiltresi.isBlank())
                ? DSL.noCondition()
                : TALEPLER.DURUM.eq(durumFiltresi);
    }
}
```

### 3.3. Driving Adapter #1: Vaadin Flow Operasyon Görünümü

Vaadin görünümü `CallbackDataProvider` aracılığıyla jOOQ sorgu portuna bağlanır; belleğe tüm kayıtları çekmeden tembel (lazy) yükleme yapar ve komutları doğrudan Use Case sınıfına devreder:

```java
package com.teklifakisi.talep.adapter.in.vaadin;

import com.teklifakisi.talep.application.TalepKapatUseCase;
import com.teklifakisi.talep.application.TalepOzetiDto;
import com.teklifakisi.talep.application.TalepSorguPortu;
import com.teklifakisi.talep.domain.TalepId;
import com.vaadin.flow.component.button.Button;
import com.vaadin.flow.component.combobox.ComboBox;
import com.vaadin.flow.component.grid.Grid;
import com.vaadin.flow.component.notification.Notification;
import com.vaadin.flow.component.orderedlayout.VerticalLayout;
import com.vaadin.flow.data.provider.DataProvider;
import com.vaadin.flow.router.Route;
import jakarta.annotation.security.RolesAllowed;

@Route("ops/talepler")
@RolesAllowed({"OPERATIONS", "ADMIN"})
public class OperasyonTalepYonetimView extends VerticalLayout {

    private final TalepSorguPortu sorguPortu;
    private final TalepKapatUseCase talepKapatUseCase;
    private final Grid<TalepOzetiDto> grid = new Grid<>(TalepOzetiDto.class, false);
    private final ComboBox<String> durumSecici = new ComboBox<>("Durum");

    public OperasyonTalepYonetimView(
            TalepSorguPortu sorguPortu,
            TalepKapatUseCase talepKapatUseCase) {
        this.sorguPortu = sorguPortu;
        this.talepKapatUseCase = talepKapatUseCase;

        setSizeFull();
        durumSecici.setItems("", "YAYINDA", "DEGERLENDIRMEDE", "KAPALI");
        durumSecici.addValueChangeListener(e -> grid.getDataProvider().refreshAll());

        grid.addColumn(TalepOzetiDto::baslik).setHeader("Talep Başlığı").setFlexGrow(2);
        grid.addColumn(TalepOzetiDto::kategoriKodu).setHeader("Kategori");
        grid.addColumn(TalepOzetiDto::durum).setHeader("Durum");
        grid.addColumn(TalepOzetiDto::teklifSayisi).setHeader("Teklif");
        grid.addComponentColumn(this::kapatButonuOlustur).setHeader("İşlem");

        grid.setDataProvider(DataProvider.fromCallbacks(
                query -> sorguPortu.listele(durumSecici.getValue(), query.getOffset(), query.getLimit()).stream(),
                query -> (int) sorguPortu.toplamSayi(durumSecici.getValue())
        ));

        add(durumSecici, grid);
    }

    private Button kapatButonuOlustur(TalepOzetiDto dto) {
        Button btn = new Button("İdari Kapat", click -> {
            talepKapatUseCase.idariKapat(new TalepId(dto.id()), "Operasyon moderasyonu");
            Notification.show("Talep kapatıldı: " + dto.baslik());
            grid.getDataProvider().refreshAll();
        });
        btn.setEnabled(!"KAPALI".equals(dto.durum()));
        return btn;
    }
}
```

### 3.4. Driving Adapter #2: REST / OpenAPI 3.1 Controller

Aynı sorgu ve komut portları mobil ve modern web istemcileri için ince bir REST adaptörü üzerinden sunulur:

```java
package com.teklifakisi.talep.adapter.in.rest;

import com.teklifakisi.talep.application.TalepKapatUseCase;
import com.teklifakisi.talep.application.TalepOzetiDto;
import com.teklifakisi.talep.application.TalepSorguPortu;
import com.teklifakisi.talep.domain.TalepId;
import java.util.List;
import java.util.UUID;
import org.springframework.http.ResponseEntity;
import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/v1/talepler")
class TalepRestController {

    private final TalepSorguPortu sorguPortu;
    private final TalepKapatUseCase talepKapatUseCase;

    TalepRestController(TalepSorguPortu sorguPortu, TalepKapatUseCase talepKapatUseCase) {
        this.sorguPortu = sorguPortu;
        this.talepKapatUseCase = talepKapatUseCase;
    }

    @GetMapping
    ResponseEntity<List<TalepOzetiDto>> listele(
            @RequestParam(required = false) String durum,
            @RequestParam(defaultValue = "0") int offset,
            @RequestParam(defaultValue = "20") int limit) {
        int guvenliLimit = Math.min(Math.max(limit, 1), 100);
        return ResponseEntity.ok(sorguPortu.listele(durum, Math.max(offset, 0), guvenliLimit));
    }

    @PostMapping("/{talepId}/kapat")
    @PreAuthorize("hasRole('TALEP_SAHIBI')")
    ResponseEntity<Void> kapat(@PathVariable UUID talepId, @RequestBody KapatmaIstegi istek) {
        talepKapatUseCase.sahibiTarafindanKapat(new TalepId(talepId), istek.gerekce());
        return ResponseEntity.noContent().build();
    }

    record KapatmaIstegi(String gerekce) {}
}
```

## 4. Doğrulama, Test ve Korkuluklar

Hibrit arayüz mimarisinin bozulmamasını sağlayan en önemli korkuluk, **ArchUnit** kuralıdır. Aşağıdaki test, Vaadin ve REST adaptörlerinin birbirine dokunmamasını ve hiçbir adaptörün doğrudan veritabanı tablosuna (`jooq` / `adapter.out`) erişmemesini garanti altına alır:

```java
package com.teklifakisi.architecture;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;

import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchRule;

@AnalyzeClasses(packages = "com.teklifakisi")
class DrivingAdapterIsolationTest {

    @ArchTest
    static final ArchRule vaadinVeRestBirbirineBagliOlmamali = noClasses()
            .that().resideInAPackage("..adapter.in.vaadin..")
            .should().dependOnClassesThat().resideInAPackage("..adapter.in.rest..");

    @ArchTest
    static final ArchRule drivingAdapterlarPersistenceKatmaninaErismemeli = noClasses()
            .that().resideInAPackage("..adapter.in..")
            .should().dependOnClassesThat().resideInAPackage("..adapter.out..");
}
```

Bu kural sayesinde, bir geliştirici veya yapay zeka ajanı acele edip Vaadin görünümü içine doğrudan `DSLContext` enjekte etmeye kalktığında derleme sonrası test aşamasında anında engellenir.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

- **Pragmatik Seçim:** İç yönetim ekranları için Vaadin + jOOQ hızını, dış istemciler için REST/OpenAPI esnekliğini aynı sistemde birleştirdik.
- **Tek Doğruluk Kaynağı:** İş mantığı ve güvenlik kuralları `application` ve `domain` katmanlarında tekil kaldı; adaptörler yalnızca protokol çeviricisi olarak çalıştı.
- **Mimari Korkuluk:** ArchUnit ile adaptörler arası çapraz bağımlılıklar yasaklandı.

Bir sonraki derste (**Ders 13.2**), REST adaptörümüzü üretim kalitesine taşıyacağız: domain hatalarını **RFC 9457 Problem Details** formatına eşleyecek, çift teklif gönderimini engelleyen **Idempotency-Key** mekanizmasını kuracak ve büyük listeler için **CursorPage** zarfıyla versiyonlu API tasarımını uygulayacağız.
