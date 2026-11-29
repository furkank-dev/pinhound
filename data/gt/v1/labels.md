# GT v1 etiket kuralları

Bu kurallar ve `items.jsonl` 29 Kasım 2026'da, araç hiç çalıştırılmadan önce donduruldu.

## Kurallar

| Kural | Tanım | Etiket | Öğeler |
|---|---|---|---|
| L1 | Olay anında ele geçirilmiş commit'e etiket ya da dal üzerinden ulaşan zincir | Açık | C1a–e, C2, C3, C4, D1a–c, D2, D4 |
| L2 | Ele geçirilmemiş bir commit'e tam SHA ile sabitlenmiş zincir | Güvenli | C1a'–e', D3a |
| L3 | Ele geçirilmiş commit'e tam SHA ile sabitlenmiş zincir | Açık | D3b |
| L4 | Ele geçirilmemiş commit'e etiketle ulaşan zincir | ölçüme girmez (K.4) | B4 |

Kural her satır için betikle türetiliyor. Satırdaki ref tam SHA ise ve bildirimdeki zararlı commit'e eşitse L3, değilse L2 oluyor. Ref etiketse ve öğe olay anına aitse L1. Bu durumda etiketin bildirimdeki etkilenen sürüm aralığında olduğu da kontrol ediliyor: reviewdog için `= 1`, tj-actions için `<= 45.0.7`.

## K.4: B öğeleri

B1–B4 bildirimlerin kendi commit'leri: zararlı commit, düzeltme ve düzeltilmiş sürüm. Bunlar çapa olarak duruyor ve ölçüme girmiyor (`rol: capa`). Ölçüm yalnız C ve D öğeleriyle yapılıyor. B öğelerinin `beklenen` alanı raporda nasıl yazıyorsa öyle bırakıldı. B4 etiketle düzeltilmiş commit'e ulaştığı için L4 sayılıyor. B1–B3 bir zincir olmadığından onlara kural verilmedi.

## Çok satırlı öğeler

C4 (4 satır), D3a ve D3b (ikişer dosya) tek öğe olarak kalıyor. Satırlar `satirlar` listesinde dosya ve satır numarasıyla tutuluyor. Öğenin kararını en kötü satır belirliyor: tek bir Açık satır varsa öğe Açık oluyor.

## Uç durumlar

D3b'de zincir zararlı commit'e tam SHA ile sabitlenmiş. Araç kodun zararlı olup olmadığına bakmadığı için burada Güvenli diyecek. Bu öğe "tasarım gereği yanlış negatif" (`uc_durum: tasarim_geregi_yanlis_negatif`). Hem "bütün öğeler" hem "kapsam içi öğeler" analizinde ayrı gösteriliyor.

C3 koşullu bir öğe. `eslint-changed-files@v25` etiketi sonradan taşınmış ve REST API etiket geçmişini tutmuyor. Bu yüzden olay anında `action-setup@v1`'e ulaştığı yalnız C2 üzerinden dolaylı olarak çıkarılabiliyor. C3 ana analizde Açık olarak giriyor, duyarlılık analizinde dışarıda kalıyor (`duyarlilik_analizine_girer: false`). İki sonuç da raporlanıyor.

C2 ve C3'ün uzman kaynağı doğrulanmadı. Zincir iddiası Unit 42 ve Wiz'e ait, GHSA kayıtlarında eylem adları geçmiyor (`uzman_kaynagi_dogrulandi: false`). Sonuç raporunda bu iki öğe için Unit 42 yayını ayrıca alıntılanmalı.

## Alanların kaynağı

`kaynak` olaya göre veriliyor: reviewdog (GHSA-qmg3-hpqr-gqvc) için GitHub 2025a, tj-actions (GHSA-mrrh-fwg8-r2c3) için GitHub 2025b.

`ref_overrides`, etkilenen paketin etiketini bildirimdeki zararlı commit'e bağlıyor. reviewdog için `f0d342d…`, tj-actions için `0e58ed86…`. tj-actions bildirimindeki IoC listesinde yalnız örnek etiketler var (v1.0.0, v35.7.7-sec, v44.5.1), bu yüzden eşleme listeden değil `vulnerable_version_range` alanından yapıldı. C3'te zincir pakete başka bir eylem üzerinden ulaşıyor, bu yüzden override olarak `reviewdog/action-setup@v1` yazıldı.

`olay_penceresi` bildirim metninden alındı. reviewdog için dakika düzeyinde (11 Mart 2025, 18:42–20:31 UTC). tj-actions bildirimi yalnız gün veriyor ("March 14 and March 15, 2025"), pencere bu yüzden 14 Mart 00:00 ile 15 Mart 23:59:59 UTC arası.

D1b ve D1c'de raporda "aynı commit" yazıyor, bunlara D1a'nın SHA'sı verildi.

## Nasıl üretildi

`items.jsonl` elle yazılmadı. `scripts/gt/build_items.py` ağa çıkmadan ön çalışma raporunu ve arşivini okuyup üretiyor. Her öğe için şunlara bakıyor:

- Rapordaki GitHub bağlantısının depo, commit, dosya ve satırı öğeyle aynı mı?
- `uses:` satırı arşivdeki dosyada gerçekten o satırda mı, ref rapordakiyle aynı mı?
- Satır `sonuclar.tsv`'de var mı?
- Arşiv anlık görüntüsü temiz mi?
- Türetilen karar rapordakiyle aynı mı?

Bir uyuşmazlık çıkarsa betik duruyor. Şema: `schema/gt-item.schema.json`.

Kaynak dosyalar (yol `~/on-calisma-kanit/` altında):

```
d7a77efb12ab2e1edeed4e9e46f44d019e4b6e9489e216dd6dc8ba9880cb9c5e  ground-truth-veri/RAPOR.md
e809bf9c909b306d100a3dfbaf40339c841f42dd8ed51e9e48f0de9737060b53  ground-truth-veri/sonuclar.tsv
52bbc1e99f2c232912df074b6217940a0cdc8966940809a1b75188abe6717941  ground-truth-arsiv/MANIFEST.sha256
81bdcd645b7bd2bf60358b58cf2ce528dc16348a59ef0893b108349069dd8a19  ground-truth-arsiv-20261117.tar.gz
```

`RAPOR.md`, plan ve devir dosyasında `GT_ERISILEBILIRLIK_RAPORU.md` adıyla geçen raporun kendisi.

Bundan sonraki her değişiklik yeni bir etiket (`gt-v1.1`) ve değişiklik kaydı gerektiriyor. Kayıtta ne değiştiği, neden değiştiği ve değişikliğin araç sonucu görülmeden önce mi sonra mı yapıldığı yazılmalı.
