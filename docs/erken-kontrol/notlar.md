# Erken kontrol notları

- 2026-11-29 · zizmor 1.33.1 deponun kendi `actions.lock` dosyasını görüyor ve kilit varken etiket ref'leri `unpinned-uses` olarak işaretlemiyor. Aynı `ci.yml` kilitsiz bir klasörde 4 tane `unpinned-uses` (high) veriyor.
- Açık soru, H0.8'de bakılacak: zizmor başka depodan çağrılan reusable workflow'un içini ve o deponun kilidini inceliyor mu?
