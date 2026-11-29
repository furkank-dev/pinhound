# Kurallar

## GitHub'a istekler

Analiz istemcisi yalnız GET atar. Bunu bir test kontrol eder.

Yazma işleri ayrı bir istemcide. `PINHOUND_ALLOWED_OWNERS` boşsa yazma tamamen kapalı. Listede olmayan bir sahibe giden istek, gönderilmeden reddedilir.

`fix` varsayılan olarak dry-run çalışır, yalnız plan ve `.patch` dosyası üretir. PR açmak için `--apply` açıkça verilmelidir, o da yalnız izinli sahiplerin depolarında (kendi test depolarımız) çalışır. Gerçek depolarda yalnız dry-run yapılır, PR açılmaz.

Başkasının deposunda issue, PR ya da yorum açılmaz. Tek istisna aşağıdaki sorumlu açıklama, o da özel kanaldan yapılır.

`ag-rt-*` depoları ön çalışmanın kanıtı olduğu için hiç değiştirilmez, yalnız sabit commit'leriyle okunur. Yeni denemeler `ag-lab-*` depolarında yapılır.

## Gizli bilgiler

Token hiçbir dosyaya yazılmaz, `gh auth token` ya da ortam değişkeniyle alınır. gitleaks hem pre-commit'te hem CI'da çalışır.

Run log'ları ve ekran görüntüleri yayımlanmadan önce gizli bilgi taramasından geçer.

## Veri

Yaygınlık verisinde depo adları HMAC ile anonimleştirilir. Tuz depoda tutulmaz.

Ham tarama verisi danışmanın sunucusunda durur ve erişimi kısıtlıdır. Dışarıya yalnız anonim ve toplu veri çıkar.

## Sorumlu açıklama

İki durum kritik sayılır:

1. İçteki bir bağımlılığın sahibi olan hesap ya da organizasyon artık yok, yani o adı başkası alabilir (repo-jacking).
2. Çok yıldızlı bir depoda, yayın ya da dağıtım iş akışında A4/A5 bulgusu var ve iş akışı gizli bilgilere erişebiliyor.

Bunlardan biri bulunursa deponun `SECURITY.md`'sindeki kanaldan ya da GitHub'ın özel güvenlik bildirimiyle haber verilir. Bildirim tarihi kaydedilir, 90 gün beklenir. Sonrasında da yalnız toplu ve anonim bilgi paylaşılır.

Kayıtlar `docs/aciklama-gunlugu.md`'de tutulur. Bu dosya sunucuda durur, depoya girmez. Issue, PR ya da sosyal medya gibi açık kanallarda hiçbir zaman depo adı verilmez.
