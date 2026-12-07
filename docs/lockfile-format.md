# Kilit dosyası biçimi (gh actions-lock)

Bu depoda `gh actions-lock` v0.4.1 ile üretilen kilide bakarak yazıldı. Kilit biçiminin sürümü `v0.0.3`.

## Yol ve biçim

Kilit her depoda tek dosya: `.github/workflows/actions.lock`. İçi YAML. İlk üç satır "elle düzenleme" uyarısı veren yorum, sonra üç anahtar geliyor: `version`, `workflows` ve `dependencies`.

```yaml
version: 'v0.0.3'
workflows:
    '.github/workflows/ci.yml':
        - 'actions/checkout@v7.0.1'
        - 'astral-sh/setup-uv@v10.4.0'
dependencies:
    'actions/checkout@v7.0.1':
        ref: 'v7.0.1'
        commit: 'sha1-3d3c42e5aac5ba805825da76410c181273ba90b1'
        owner_id: 44036562
        repo_id: 197814629
    'astral-sh/setup-uv@v10.4.0':
        ref: 'v10.4.0'
        commit: 'sha1-1db35dd8eee11c5894872e0b383ae6c406cf738d'
        owner_id: 115962839
        repo_id: 846733598
```

## Alanlar

`workflows` her iş akışı dosyasının depo köküne göre yolunu, o dosyanın doğrudan kullandığı `owner/repo@ref` listesine bağlıyor.

`dependencies` altındaki anahtar `owner/repo@ref` biçiminde ve iş akışında yazan ref'in aynısı. Alanlar şunlar:

| Alan | Örnek | Anlamı |
|---|---|---|
| `ref` | `v7.0.1` | İş akışında yazan etiket ya da dal |
| `commit` | `sha1-3d3c…` | Kilitlendiği commit. Başında hash algoritması var, Pinhound okurken bunu ayıklamalı. |
| `owner_id` | `44036562` | Sahibin GitHub'daki sayısal kimliği |
| `repo_id` | `197814629` | Deponun sayısal kimliği |

`owner_id` ile `repo_id`'nin neden tutulduğunu henüz doğrulamadım. Ad değişse de depoyu tanımak için olduğunu tahmin ediyorum.

## Gözlemler

`gh actions-lock` düzeltme kipinde çalışınca `uses:` satırındaki SHA'yı etikete çeviriyor (`@3d3c… # v7.0.1` yerine `@v7.0.1` yazıyor). SHA yalnız kilitte kalıyor.

Kilidin anahtarı iş akışında yazan ref olduğu için, satırda SHA bırakınca GitHub iş akışını başlatmıyor. Bu depodaki ilk CI koşusu `startup_failure` ile bitti (koşu 46274092093), hata da şuydu: `Invalid lockfile: ... The lockfile is missing actions/checkout@3d3c42e5…`. Aynı dosyalar için `--no-fix`, `--verify` ve `--verify-local` "geçerli" deyip 0 ile çıktı. Yani v0.4.1'de yerel kontrol ile çalıştırıcının kontrolü uyuşmuyor. Pinhound "kilit var ve geçerli" derken araca değil çalıştırıcının kuralına bakmalı.

Araç git deposu olmayan, yalnız `.github/` içeren bir klasörde de çalışıyor. `GH_ACTIONS_LOCK_REPO_ROOT` verildiğinde de verilmediğinde de `--no-fix` sorunsuz çalıştı. Kilit `GH_ACTIONS_LOCK_REPO_ROOT` ile sıfırdan üretilince bu depodakiyle aynı çıktı. Yani düzeltme sırasında geçici klasörde `git init` gerekmiyor gibi görünüyor.

`--verify` düz metin olarak yalnız uyarıları ve "All 1 workflow valid" satırını basıyor. `--json` verilince `valid`, `findings` (her biri `category`, `severity`, `dependency`, `remediation` içeriyor) ve `workflows[].dependencies[]` (`nwo`, `ref`, `sha`, `hash_algo`, `direct`) alanları geliyor. JSON'daki `sha` alanında `sha1-` öneki yok.

## Eksikler

Bu depodaki iki action da JavaScript action ve kendi içlerinde başka action çağırmıyor. Bu yüzden geçişli kayıtların ve reusable workflow çağrılarının kilitte nasıl göründüğünü burada göremedim. Bu kısım eksik, `ag-rt-callee` kilidinden yalnız GET ile okunacak. Ön çalışmada `b.yml: []` gibi boş liste kayıtları görülmüştü, o da orada doğrulanacak.
