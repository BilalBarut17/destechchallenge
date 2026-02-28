 Bölüm 1: TurAssist - Sistem Mimarisi Tasarımı

 Özet
TurAssist, günde 10.000+ yardım talebi alan ve 81 ilde hizmet veren bir çekici destek platformudur. Aşağıdaki mimari, ölçeklenebilirlik, dayanıklılık ve gerçek zamanlı iletişim gereksinimlerini karşılamak üzere tasarlanmıştır.



 Mimari Diyagram


┌─────────────────────────────────────────────────────────────────────────────────────┐
│                              TURASSIST BACKEND MİMARİSİ                               │
└─────────────────────────────────────────────────────────────────────────────────────┘

┌──────────────┐     ┌──────────────┐                    ┌─────────────────────────────┐
│   Mobil      │     │   Admin     │                    │      LOAD BALANCER          │
│   Uygulama   │     │   Panel     │◄──────────────────►│      (Nginx / AWS ALB)      │
└──────┬───────┘     └──────┬──────┘                    └──────────────┬──────────────┘
       │                    │                                          │
       │                    │                    ┌─────────────────────┼─────────────────────┐
       ▼                    ▼                    ▼                     ▼                     ▼
┌─────────────────────────────────────────────────────────────────────────────────────────────┐
│                              API GATEWAY / REVERSE PROXY                                    │
│                    Rate Limiting | Auth | Request Routing                                    │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
       │
       ├──────────────────────────┬──────────────────────────┬─────────────────────────┐
       ▼                          ▼                          ▼                         ▼
┌──────────────┐          ┌──────────────┐          ┌──────────────┐          ┌──────────────┐
│  API Servers │          │  API Servers │          │   WebSocket  │          │   WebSocket  │
│  (Django)   │          │  (Django)   │          │   Servers    │          │   Servers    │
│  Instance 1  │          │  Instance N  │          │  (Redis Pub/Sub)        │             │
└──────┬───────┘          └──────┬───────┘          └──────┬───────┘          └──────────────┘
       │                         │                         │
       │    ┌────────────────────┼─────────────────────────┤
       │    │                    │                         │
       ▼    ▼                    ▼                         ▼
┌─────────────────────────────────────────────────────────────────────────────────────────────┐
│                                    MESSAGE QUEUE                                            │
│                         Redis / RabbitMQ (Celery Broker)                                     │
│                    Talep Kuyruğu | Sigorta Bildirimleri | Raporlama Jobs                    │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
       │
       ├──────────────────────────┬──────────────────────────┬─────────────────────────┐
       ▼                          ▼                          ▼                         ▼
┌──────────────┐          ┌──────────────┐          ┌──────────────┐          ┌──────────────┐
│   Celery     │          │   Celery     │          │  Sigorta     │          │  Analytics   │
│   Workers    │          │   Workers    │          │  Sync Worker │          │  Worker      │
│  (Talep)    │          │  (Bildirim)  │          │  (Retry)     │          │  (ETL)       │
└──────┬───────┘          └──────┬───────┘          └──────┬───────┘          └──────┬───────┘
       │                         │                         │                         │
       ▼                         ▼                         ▼                         ▼
┌─────────────────────────────────────────────────────────────────────────────────────────────┐
│                              POSTGRESQL (Operasyonel DB)                                     │
│           Talep | Provider | Atama | Oturum | İşlem Kayıtları (Transactional)               │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
       │
       │  CDC / ETL (Debezium / Custom)
       ▼
┌─────────────────────────────────────────────────────────────────────────────────────────────┐
│                         ANALİTİK KATMAN (Read Replica / Data Warehouse)                      │
│                    ClickHouse / BigQuery / PostgreSQL Read Replica                           │
│                         Raporlama | Dashboard | ML Modelleri                                 │
└─────────────────────────────────────────────────────────────────────────────────────────────┘

       ┌───────────────────────────────────────────────────────────────────┐
       │                    DIŞ ENTEGRASYONLAR (Async)                      │
       │  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐                │
       │  │ Sigorta A   │  │ Sigorta B   │  │ Sigorta C   │  Circuit       │
       │  │   API       │  │   API       │  │   API       │  Breaker +     │
       │  └─────────────┘  └─────────────┘  └─────────────┘  Timeout       │
       └───────────────────────────────────────────────────────────────────┘



1. Talep Karşılama ve Kuyruklama

 Problem
Bayram trafiği gibi yoğun dönemlerde binlerce eşzamanlı talep gelir. Sistemin çökmemesi için yükü absorbe etmek gereklidir.

 Çözüm
 Bileşen|Teknoloji|Açıklama 
 **Load Balancer** | Nginx / AWS ALB | Talepleri birden fazla API instance'a dağıtır |
 **Message Queue** | Redis / RabbitMQ | Gelen talepler önce kuyruğa alınır, worker'lar sırayla işler |
 **Celery** | Task Queue | `create_request` → kuyruğa ekle, `assign_provider` worker'da çalışsın |
 **Rate Limiting** | API Gateway | IP bazlı throttle (örn: dakikada 100 istek) |
 **Horizontal Scaling** | Kubernetes / ECS | Yük artınca yeni worker ve API instance eklenir |

**Akış:** Talep gelir → API hemen 202 Accepted + request_id döner → Arka planda Celery task ile provider ataması yapılır → WebSocket üzerinden müşteriye bildirim.



 2. Entegrasyon ve Dayanıklılık (Sigorta API'leri)

Problem
Sigorta şirketlerinin API'leri yavaş veya down olduğunda ana sistem etkilenmemelidir.

 Çözüm
Strateji|Uygulama 

 **Async İletişim**  Sigorta bildirimi Celery task ile yapılır. HTTP isteği bloklanmaz 
 **Circuit Breaker**  Sigorta API 5 kez üst üste hata verirse 30 sn "açık" kalır, gereksiz istek atılmaz 
 **Exponential Backoff**  Task retry: 2s, 4s, 8s... ile tekrar dener 
 **Dead Letter Queue**  Başarısız bildirimler ayrı kuyruğa alınır, manuel veya batch retry 
 **Timeout**  Her sigorta çağrısı max 5-10 sn, aşılırsa retry 

Sonuç: Mobil uygulama ve admin paneli sigorta hatalarından bağımsız çalışır.



 3. Gerçek Zamanlı İletişim (Çekici Konumu / Durum)

 Problem
Sahadaki çekicinin konumu ve durumu değiştiğinde müşteri ve operasyon merkezi anında bilgilendirilmeli.

 Çözüm
Bileşen | Teknoloji | Açıklama 

**WebSocket** Django Channels + Redis  Çekici konum güncellemeleri Redis Pub/Sub üzerinden tüm WS client'lara yayınlanır 
 **Redis Pub/Sub**  Backend  `location:{request_id}` kanalına mesaj atılır 
 **Client Subscribe**  Mobil / Admin  İlgili request_id için kanala abone olur 
 **Fallback**  Long Polling  WebSocket desteklemeyen client'lar için 

**Akış:** Çekici GPS gönderir → API Redis'e publish eder → WebSocket server'lar subscribe eden müşteri ve operasyona anında push yapar.



 4. Veri Saklama ve Raporlama

 Problem
Operasyonel veriler (CRUD, transaction) ile raporlama/analitik verileri farklı erişim desenlerine sahiptir.

 Çözüm
 Katman | Amaç | Teknoloji

 **Transactional DB**  Talep, provider, atama - OLTP  PostgreSQL 
 **Read Replica**  Dashboard okuma yükü  PostgreSQL replica 
 **Analytics DB**  Raporlama, aggregasyon  ClickHouse  BigQuery  TimescaleDB 
 **CDC**  Operasyonel DB → Analytics  Debezium, Log-based replication 

**Prensip:** Yazma işlemleri tek kaynakta (PostgreSQL), okuma işlemleri amaca göre replika veya analytics DB'den. ETL gece veya stream ile çalışır.


 Teknoloji Tercihleri Özeti

 Bileşen | Tercih | Gerekçe

 **API**  Django / FastAPI  Ekosistem, ORM, Celery uyumu 
 **Broker**  Redis / RabbitMQ  Celery, düşük latency 
 **DB**  PostgreSQL  ACID, JSON, PostGIS (konum sorguları) 
 **Cache**  Redis  Session, rate limit, Pub/Sub 
 **WS**  Django Channels + Redis  Gerçek zamanlı, horizontal scaling 


