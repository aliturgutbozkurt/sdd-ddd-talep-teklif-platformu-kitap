# Ders 13.3: Gerçek Zamanlı Teklif Bildirimleri: Server-Sent Events (SSE) ve Virtual Thread Akışları

> **Hedef:** Talep sahibine yeni bir teklif geldiğinde anlık bildirim iletmek için **Server-Sent Events (SSE)** uç noktasını kurmak, Java 25 **Virtual Threads** ile binlerce eşzamanlı açık bağlantıyı düşük bellek maliyetiyle yönetmek ve `Last-Event-ID` başlığıyla kopma sonrası kayıpsız devamlılık sağlamak.

## 1. Kavramsal Temel ve Mimari Gerekçe

TeklifAkışı'nda bir talep sahibi talebini yayınladığında tedarikçilerden gelen teklifleri anında görmek ister. Bunu klasik "her 5 saniyede bir `GET /api/v1/talepler/{id}/teklifler` çağır" (polling) yöntemiyle çözmek, binlerce aktif kullanıcıda veritabanına gereksiz yük bindirir. Öte yandan tam çift yönlü **WebSocket** protokolü yalnızca sunucudan istemciye tek yönlü bildirim akışı gereken bir senaryo için fazladan protokol, yük dengeleyici (load balancer) ve kimlik doğrulama karmaşası getirir.

**Server-Sent Events (SSE)** bu senaryo için ideal pragmatik çözümdür:

- **Saf HTTP/1.1 ve HTTP/2 üzerinde çalışır:** Kurumsal güvenlik duvarlarından ve reverse proxy'lerden sorunsuz geçer; standart Bearer JWT veya oturum çereziyle korunur.
- **Tarayıcıda yerleşik yeniden bağlanma:** `EventSource` API'si bağlantı koptuğunda otomatik yeniden bağlanır ve en son aldığı olayın kimliğini `Last-Event-ID` HTTP başlığıyla sunucuya iletir.
- **Java 25 Virtual Threads Uyumu:** Geleneksel platform thread modelinde 10.000 açık SSE bağlantısı ~10 GB yığın (stack) belleği tüketirken, Spring Boot'ta `spring.threads.virtual.enabled=true` ile her bağlantı hafif bir sanal iş parçacığı veya olay-güdümlü `SseEmitter` üzerinden kilobyte düzeyinde bellekle taşınır.

## 2. Spesifikasyon (SDD) ve Tasarım Kararı

`specs/bildirim/sse-teklif-akisi.md` spesifikasyonu gerçek zamanlı akışın davranışını ve sınır koşullarını belirler:

```markdown
# Özellik: Gerçek Zamanlı Teklif Bildirim Akışı (SSE)

## Uç Nokta
`GET /api/v1/talepler/{talepId}/olaylar`
`Accept: text/event-stream`

## Güvenlik ve Yetki
- Yalnızca ilgili talebin sahibi (`talep.sahipId == currentUser.id`) akışa abone olabilir.
- Yetkisiz abonelik denemesi `403 Forbidden` (RFC 9457) döner.

## Olay Formatı ve Sıralama
- Her olay monotonik artan bir `id` (`olay_sira_no`) ve `event` adı (`teklif-verildi`,
  `teklif-guncellendi`, `kalp-atisi`) taşır.
- İstemci `Last-Event-ID` başlığı ile yeniden bağlandığında, bu kimlikten büyük olan
  tüm kaçırılmış olaylar önce veritabanındaki `talep_olay_gunlugu` tablosundan sırayla
  oynatılır (catch-up), ardından canlı akışa geçilir.

## Dayanıklılık
- Her 25 saniyede bir `: keepalive` yorum satırı veya `kalp-atisi` olayı gönderilerek
  Nginx/Cloudflare boşta kalma (idle) zaman aşımı engellenir.
- Bağlantı ömrü en fazla 30 dakikadır; süre dolduğunda istemci `Last-Event-ID` ile
  kesintisiz yeniden bağlanır.
```

## 3. Adım Adım Uygulama (TeklifAkışı)

### 3.1. Virtual Threads Yapılandırması (`application.yml`)

Spring Boot 3.4+ ve Java 25 üzerinde tüm Tomcat istek işleyicilerini ve Spring `@Async` görevlerini sanal iş parçacıklarına geçiriyoruz:

```yaml
spring:
  threads:
    virtual:
      enabled: true
  mvc:
    async:
      request-timeout: 1800000 # 30 dakika
```

### 3.2. Olay Günlüğü ve Spring Modulith Dinleyicisi

Kaçırılan olayların `Last-Event-ID` ile telafi edilebilmesi için, `teklif` modülünün yayınladığı `TeklifVerildiEvent` olayı `bildirim` modülü tarafından kalıcı olay günlüğüne yazılır ve aktif SSE abonelerine dağıtılır:

```java
package com.teklifakisi.bildirim.application;

import com.teklifakisi.teklif.TeklifVerildiEvent;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import org.springframework.modulith.events.ApplicationModuleListener;
import org.springframework.stereotype.Service;

@Service
public class TeklifBildirimKoordinatoru {

    private final TalepOlayGunluguRepository olayRepository;
    private final SseAboneKayitDefteri aboneDefteri;

    public TeklifBildirimKoordinatoru(
            TalepOlayGunluguRepository olayRepository,
            SseAboneKayitDefteri aboneDefteri) {
        this.olayRepository = olayRepository;
        this.aboneDefteri = aboneDefteri;
    }

    @ApplicationModuleListener
    public void on(TeklifVerildiEvent event) {
        TalepOlayKaydi kayit = olayRepository.kaydet(
                event.talepId(),
                "teklif-verildi",
                """
                {"teklifId":"%s","tedarikciAd":"%s","tutar":%s,"paraBirimi":"%s"}
                """.formatted(
                        event.teklifId(),
                        event.tedarikciUnvan(),
                        event.tutar(),
                        event.paraBirimi()
                )
        );
        aboneDefteri.yayinla(event.talepId(), kayit);
    }

    public List<TalepOlayKaydi> kacirilanOlaylariGetir(UUID talepId, long sonOlayId) {
        return olayRepository.sonrasiniBul(talepId, sonOlayId);
    }

    public record TalepOlayKaydi(long siraNo, UUID talepId, String olayTipi,
                                 String jsonGovde, Instant zaman) {}
}
```

### 3.3. Eşzamanlı SSE Abone Kayıt Defteri (`SseAboneKayitDefteri`)

`ConcurrentHashMap` ve `CopyOnWriteArrayList` kullanarak kilit çekişmesini (lock contention) en aza indiriyor, kopan bağlantıları anında temizliyoruz:

```java
package com.teklifakisi.bildirim.application;

import com.teklifakisi.bildirim.application.TeklifBildirimKoordinatoru.TalepOlayKaydi;
import java.io.IOException;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import org.springframework.http.MediaType;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

@Component
public class SseAboneKayitDefteri {

    private final ConcurrentHashMap<UUID, List<SseEmitter>> aboneler = new ConcurrentHashMap<>();

    public SseEmitter aboneOl(UUID talepId, List<TalepOlayKaydi> kacirilanOlaylar) {
        SseEmitter emitter = new SseEmitter(30 * 60 * 1000L);
        aboneler.computeIfAbsent(talepId, k -> new CopyOnWriteArrayList<>()).add(emitter);

        Runnable temizle = () -> cikar(talepId, emitter);
        emitter.onCompletion(temizle);
        emitter.onTimeout(temizle);
        emitter.onError(ex -> temizle.run());

        // Kopma sonrası kaçırılan olayları önce sırayla oynat (Last-Event-ID catch-up)
        for (TalepOlayKaydi kayit : kacirilanOlaylar) {
            gonderVeyaTemizle(talepId, emitter, kayit);
        }
        return emitter;
    }

    public void yayinla(UUID talepId, TalepOlayKaydi kayit) {
        List<SseEmitter> liste = aboneler.getOrDefault(talepId, List.of());
        for (SseEmitter emitter : liste) {
            gonderVeyaTemizle(talepId, emitter, kayit);
        }
    }

    @Scheduled(fixedRate = 25_000)
    void kalpAtisiGonder() {
        aboneler.forEach((talepId, liste) -> {
            for (SseEmitter emitter : liste) {
                try {
                    emitter.send(SseEmitter.event().comment("keepalive"));
                } catch (IOException ex) {
                    cikar(talepId, emitter);
                }
            }
        });
    }

    private void gonderVeyaTemizle(UUID talepId, SseEmitter emitter, TalepOlayKaydi kayit) {
        try {
            emitter.send(SseEmitter.event()
                    .id(String.valueOf(kayit.siraNo()))
                    .name(kayit.olayTipi())
                    .data(kayit.jsonGovde(), MediaType.APPLICATION_JSON));
        } catch (IOException ex) {
            cikar(talepId, emitter);
        }
    }

    private void cikar(UUID talepId, SseEmitter emitter) {
        aboneler.computeIfPresent(talepId, (id, liste) -> {
            liste.remove(emitter);
            return liste.isEmpty() ? null : liste;
        });
    }
}
```

### 3.4. SSE REST Adaptörü (`Last-Event-ID` Desteği)

```java
package com.teklifakisi.bildirim.adapter.in.rest;

import com.teklifakisi.bildirim.application.SseAboneKayitDefteri;
import com.teklifakisi.bildirim.application.TeklifBildirimKoordinatoru;
import com.teklifakisi.talep.application.TalepYetkiKontrolPortu;
import java.util.List;
import java.util.UUID;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

@RestController
@RequestMapping("/api/v1/talepler")
class TalepOlaySseController {

    private final TalepYetkiKontrolPortu yetkiKontrol;
    private final TeklifBildirimKoordinatoru koordinator;
    private final SseAboneKayitDefteri aboneDefteri;

    TalepOlaySseController(
            TalepYetkiKontrolPortu yetkiKontrol,
            TeklifBildirimKoordinatoru koordinator,
            SseAboneKayitDefteri aboneDefteri) {
        this.yetkiKontrol = yetkiKontrol;
        this.koordinator = koordinator;
        this.aboneDefteri = aboneDefteri;
    }

    @GetMapping(path = "/{talepId}/olaylar", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    SseEmitter olayAkisi(
            @PathVariable UUID talepId,
            @RequestHeader(name = "Last-Event-ID", required = false) Long lastEventId,
            @AuthenticationPrincipal Jwt jwt) {
        UUID kullaniciId = UUID.fromString(jwt.getSubject());
        yetkiKontrol.talepSahibiOldugunuDogrula(talepId, kullaniciId);

        var kacirilanlar = (lastEventId != null)
                ? koordinator.kacirilanOlaylariGetir(talepId, lastEventId)
                : List.<TeklifBildirimKoordinatoru.TalepOlayKaydi>of();

        return aboneDefteri.aboneOl(talepId, kacirilanlar);
    }
}
```

## 4. Doğrulama, Test ve Korkuluklar

SSE uç noktalarında en kritik doğrulama, **kopma sonrası `Last-Event-ID` ile yalnızca kaçırılan olayların eksiksiz ve sırayla gelmesidir**. MockMvc asenkron akış testi bunu kanıtlar:

```java
@Test
void lastEventIdIleYenidenBaglanincaKacirilanTeklifOlaylariOynatilir() throws Exception {
    UUID talepId = UUID.randomUUID();
    when(koordinator.kacirilanOlaylariGetir(talepId, 10L)).thenReturn(List.of(
            new TalepOlayKaydi(11L, talepId, "teklif-verildi", "{\"tutar\":32000}", Instant.now()),
            new TalepOlayKaydi(12L, talepId, "teklif-verildi", "{\"tutar\":29500}", Instant.now())
    ));

    MvcResult sonuc = mockMvc.perform(get("/api/v1/talepler/{id}/olaylar", talepId)
                    .header("Last-Event-ID", "10")
                    .accept(MediaType.TEXT_EVENT_STREAM))
            .andExpect(request().asyncStarted())
            .andReturn();

    String govde = sonuc.getResponse().getContentAsString();
    assertThat(govde)
            .contains("id:11")
            .contains("event:teklif-verildi")
            .contains("id:12")
            .contains("29500");
}
```

Ayrıca üretimde birden fazla uygulama örneği (pod) çalışıyorsa, `SseAboneKayitDefteri.yayinla` çağrısının PostgreSQL `LISTEN/NOTIFY` veya Redis Pub/Sub üzerinden tüm pod'lara dağıtılması mimari kontrol listesinde yer alır.

## 5. Bölüm Özeti ve Sonraki Adıma Köprü

- **SSE Seçimi:** Tek yönlü canlı teklif bildirimleri için WebSocket karmaşası olmadan standart HTTP üzerinde düşük maliyetli akış kurduk.
- **Virtual Threads:** Java 25 sanal iş parçacıklarıyla binlerce eşzamanlı açık akışı düşük bellek ayak iziyle destekledik.
- **Kayıpsız Devamlılık:** `Last-Event-ID` + kalıcı olay günlüğü birleşimiyle ağ kopmalarında hiçbir teklif bildirimi kaybolmaz hale geldi.

Bir sonraki derste (**Ders 13.4**), tasarladığımız tüm REST ve SSE sözleşmelerinin kâğıt üzerinde kalmamasını sağlamak için **Spec-First OpenAPI** doğrulamasını ve tüketici odaklı sözleşme testlerini CI hattına bağlayacağız.
