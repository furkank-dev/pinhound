"""Build data/gt/v1/items.jsonl from the pre-study GT report and archive.

Reads only local files and makes no network calls. Any mismatch between the
report, the archive and the advisory records stops the build.

    uv run python scripts/gt/build_items.py \
        --rapor ~/on-calisma-kanit/ground-truth-veri/RAPOR.md \
        --arsiv ~/on-calisma-kanit/ground-truth-arsiv \
        --out data/gt/v1/items.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Kaya's decision: one reference per incident.
KAYNAK = {
    "GHSA-qmg3-hpqr-gqvc": ["GitHub 2025a"],
    "GHSA-mrrh-fwg8-r2c3": ["GitHub 2025b"],
}

ID_RE = re.compile(r"^[BCD][0-9][a-e]?'?$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
USES_RE = re.compile(r"""uses:\s*['"]?([^\s'"#]+)""")
LINK_RE = re.compile(
    r"\((https://github\.com/([^/]+/[^/]+)/(blob|commit)/([0-9a-f]{40})(?:/([^#)]+))?"
    r"(?:#L(\d+)(?:-L(\d+))?)?)\)"
)
MONTHS = {"March": 3}


class GTError(Exception):
    pass


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise GTError(msg)


def need[T](value: T | None, msg: str) -> T:
    if value is None:
        raise GTError(msg)
    return value


@dataclass
class Olay:
    ghsa: str
    package: str
    compromised: str
    vuln_range: str
    window: list[str]
    tags: list[str]  # tags the range covers, for the "= X" form only


@dataclass
class Row:
    id: str
    oge: str
    uzman: str
    depo: str
    dosya_satir: str
    referans: str
    beklenen: str
    erisim: str
    baglanti: str


def strip_md(s: str) -> str:
    return s.replace("`", "").replace("**", "").strip()


def load_olaylar(arsiv: Path) -> dict[str, Olay]:
    out: dict[str, Olay] = {}
    for ghsa in KAYNAK:
        d = json.loads((arsiv / "uzman-kayitlari" / f"{ghsa}.advisory.json").read_text())
        vulns = d["vulnerabilities"]
        check(len(vulns) == 1, f"{ghsa}: expected one affected package")
        package = vulns[0]["package"]["name"]
        vuln_range = vulns[0]["vulnerable_version_range"]
        desc = d["description"]

        m = need(
            re.search(r"[Mm]alicious commit\W+.*?commit/([0-9a-f]{7,40})", desc),
            f"{ghsa}: malicious commit not found in description",
        )
        short = m.group(1)
        full = [
            r.rsplit("/", 1)[1]
            for r in d["references"]
            if "/commit/" in r and r.rsplit("/", 1)[1].startswith(short)
        ]
        if SHA_RE.match(short):
            full.append(short)
        full = sorted(set(full))
        check(len(full) == 1, f"{ghsa}: cannot resolve malicious commit {short}")

        out[ghsa] = Olay(
            ghsa=ghsa,
            package=package,
            compromised=full[0],
            vuln_range=vuln_range,
            window=parse_window(ghsa, desc),
            tags=[f"v{vuln_range[1:].strip()}"] if vuln_range.startswith("=") else [],
        )
    return out


def parse_window(ghsa: str, desc: str) -> list[str]:
    # reviewdog gives minutes, tj-actions gives days only.
    m = re.search(r"(\w+) (\d+), (\d{4}), between (\d\d):(\d\d) and (\d\d):(\d\d) UTC", desc)
    if m:
        mon, day, year = MONTHS[m.group(1)], int(m.group(2)), int(m.group(3))
        start = f"{year}-{mon:02d}-{day:02d}T{m.group(4)}:{m.group(5)}:00Z"
        end = f"{year}-{mon:02d}-{day:02d}T{m.group(6)}:{m.group(7)}:00Z"
        return [start, end]
    m = need(
        re.search(r"between \**(\w+) (\d+) and (\w+) (\d+), (\d{4})", desc),
        f"{ghsa}: incident window not found in description",
    )
    year = int(m.group(5))
    start = f"{year}-{MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}T00:00:00Z"
    end = f"{year}-{MONTHS[m.group(3)]:02d}-{int(m.group(4)):02d}T23:59:59Z"
    return [start, end]


def version(tag: str) -> tuple[int, ...]:
    m = need(re.fullmatch(r"v?(\d+(?:\.\d+)*)", tag), f"not a version tag: {tag}")
    return tuple(int(x) for x in m.group(1).split("."))


def in_range(tag: str, vuln_range: str) -> bool:
    op, _, ver = vuln_range.partition(" ")
    if op == "=":
        return version(tag)[: len(version(ver))] == version(ver)
    if op == "<=":
        v, limit = version(tag), version(ver)
        width = max(len(v), len(limit))
        return v + (0,) * (width - len(v)) <= limit + (0,) * (width - len(limit))
    raise GTError(f"unsupported range: {vuln_range}")


def parse_rows(rapor: Path) -> list[Row]:
    text = rapor.read_text()
    section = text.split("## 1. Özet tablo", 1)[1].split("\n## ", 1)[0]
    rows: list[Row] = []
    for line in section.splitlines():
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not ID_RE.match(cells[0]):
            continue
        check(len(cells) == 9, f"{cells[0]}: expected 9 columns, got {len(cells)}")
        rows.append(Row(*cells))
    return rows


def parse_lines(cell: str) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    current = ""
    for part in strip_md(cell).split(","):
        part = part.strip()
        if ":" in part:
            current, _, num = part.rpartition(":")
        else:
            num = part
        check(current != "" and num.isdigit(), f"cannot parse file:line cell {cell!r}")
        out.append((current, int(num)))
    return out


def snapshot_dir(arsiv: Path, repo: str, sha: str) -> Path:
    d = arsiv / "depo-anlik-goruntuleri" / f"{repo.replace('/', '__')}@{sha[:7]}"
    check(d.is_dir(), f"snapshot missing: {d.name}")
    return d


def read_uses(arsiv: Path, repo: str, sha: str, dosya: str, satir: int) -> str:
    f = snapshot_dir(arsiv, repo, sha) / "dosyalar" / dosya
    check(f.is_file(), f"file missing in snapshot: {repo}@{sha[:7]}/{dosya}")
    lines = f.read_text().splitlines()
    check(satir <= len(lines), f"{dosya}: line {satir} out of range")
    m = need(USES_RE.search(lines[satir - 1]), f"{repo}/{dosya}:{satir} has no uses:")
    return m.group(1)


def load_tsv(path: Path) -> set[tuple[str, str, str, int, str]]:
    out: set[tuple[str, str, str, int, str]] = set()
    for line in path.read_text().splitlines():
        f = line.split("|")
        if len(f) >= 6 and f[4].isdigit():
            out.add((f[1], f[2], f[3], int(f[4]), f[5]))
    return out


def load_ozet(arsiv: Path) -> dict[str, dict[str, Any]]:
    data = json.loads((arsiv / "depo-anlik-goruntuleri" / "ozet.json").read_text())
    return {e["etiket"]: e for e in data}


def verdict(rule: str) -> str:
    return "Guvenli" if rule == "L2" else "Acik"


def report_verdict(cell: str) -> str:
    c = strip_md(cell)
    if c.startswith("Açık"):
        return "Acik"
    if c.startswith("Güvenli"):
        return "Guvenli"
    raise GTError(f"unknown verdict {cell!r}")


def build(rapor: Path, arsiv: Path, tsv: Path) -> list[dict[str, Any]]:
    olaylar = load_olaylar(arsiv)
    by_prefix = {o.ghsa[:9]: o for o in olaylar.values()}
    tsv_rows = load_tsv(tsv)
    ozet = load_ozet(arsiv)
    rows = parse_rows(rapor)
    check(len(rows) == 24, f"expected 24 items, found {len(rows)}")

    items: list[dict[str, Any]] = []
    seen: dict[str, dict[str, Any]] = {}
    last_commit: tuple[str, str] | None = None

    for r in rows:
        # C1a' compares against C1a, so it belongs to the same incident.
        base = seen.get(r.id.rstrip("'"))
        found = sorted({p for p in by_prefix if p in r.uzman})
        if found:
            check(len(found) == 1, f"{r.id}: several incidents in expert column")
            olay = by_prefix[found[0]]
        else:
            olay = olaylar[need(base, f"{r.id}: no incident in expert column")["olay"]]

        depo = strip_md(r.depo)
        if depo == "aynı commit":
            repo, sha = need(last_commit, f"{r.id}: 'aynı commit' with no previous row")
        else:
            repo, _, sha = depo.partition("@")
        check(SHA_RE.match(sha) is not None, f"{r.id}: bad sha {sha!r}")
        last_commit = (repo, sha)

        link = need(LINK_RE.search(r.baglanti), f"{r.id}: no GitHub link")
        url, l_repo, _, l_sha, l_path, l_line, _ = link.groups()
        check((l_repo, l_sha) == (repo, sha), f"{r.id}: link points to {l_repo}@{l_sha[:7]}")

        erisilebilir = strip_md(r.erisim).startswith("Evet")
        ozet_key = r.id[:2] if r.id.startswith("D1") else r.id
        oz = need(ozet.get(ozet_key), f"{r.id}: not in archive summary")
        check((oz["repo"], oz["sha"]) == (repo, sha), f"{r.id}: archive has another commit")
        if erisilebilir:
            check(
                oz["commit"] == "200" and not oz["blob_uyusmaz"] and not oz["hata"],
                f"{r.id}: archive snapshot is not clean",
            )

        rapor_beklenen = report_verdict(r.beklenen)
        ref_cell = strip_md(r.referans)
        satirlar: list[dict[str, Any]] = []
        overrides: dict[str, str] = {}
        uc_durum: str | None = None

        if r.id.startswith("B"):
            # K.4 = a: B items are anchors, kept out of the measurement.
            rol = "capa"
            kural = "L4" if re.match(r"^v\d", ref_cell) else None
            beklenen = rapor_beklenen
            if l_path:
                check(
                    f"{l_path}:{l_line}" in strip_md(r.dosya_satir).replace("\u2013", "-"),
                    f"{r.id}: link line does not match report",
                )
            notlar = f"Raporda dosya:satır '{strip_md(r.dosya_satir)}', referans '{ref_cell}'."
        else:
            rol = "olcum"
            olay_ani = "(bugün)" not in r.oge
            for dosya, satir in parse_lines(r.dosya_satir):
                uses = read_uses(arsiv, repo, sha, dosya, satir)
                target, _, ref = uses.partition("@")
                ref_tipi = "sha" if SHA_RE.match(ref) else "etiket"

                check(
                    (repo, sha, dosya, satir, ref) in tsv_rows,
                    f"{r.id}: {dosya}:{satir} {ref} not in sonuclar.tsv",
                )
                want = ref_cell.split(" ")[0].rstrip("…")
                same = ref.startswith(want) if ref_tipi == "sha" else ref == want
                check(same, f"{r.id}: archive ref {ref} != report {want}")
                check(
                    ("parmak izi" in ref_cell) == (ref_tipi == "sha"),
                    f"{r.id}: ref type differs from report",
                )

                if ref_tipi == "sha":
                    kural = "L3" if ref == olay.compromised else "L2"
                elif not olay_ani:
                    kural = "L4"
                else:
                    kural = "L1"
                    if target == olay.package:
                        check(
                            in_range(ref, olay.vuln_range),
                            f"{r.id}: {uses} is outside {olay.vuln_range}",
                        )
                        overrides[uses] = olay.compromised
                    else:
                        # Chain reaches the package through another action.
                        uc_durum = "kosullu"
                        check(len(olay.tags) == 1, f"{r.id}: indirect chain, no single tag")
                        overrides[f"{olay.package}@{olay.tags[0]}"] = olay.compromised
                check(kural != "L4", f"{r.id}: L4 line inside a measured item")
                satirlar.append(
                    {
                        "dosya": dosya,
                        "satir": satir,
                        "uses": uses,
                        "ref_tipi": ref_tipi,
                        "kural": kural,
                    }
                )

            first = satirlar[0]
            check(
                (l_path, int(l_line or 0)) == (first["dosya"], first["satir"]),
                f"{r.id}: link line does not match first line",
            )
            # Multi-line item: the worst line decides.
            worst = next((s for s in satirlar if verdict(s["kural"]) == "Acik"), first)
            kural, beklenen = worst["kural"], verdict(worst["kural"])
            check(
                beklenen == rapor_beklenen, f"{r.id}: derived {beklenen}, report {rapor_beklenen}"
            )
            if kural == "L3":
                uc_durum = "tasarim_geregi_yanlis_negatif"
            check(
                (uc_durum == "kosullu") == ("koşullu" in r.beklenen),
                f"{r.id}: conditional flag differs from report",
            )
            notlar = ""

        item = {
            "id": r.id,
            "olay": olay.ghsa,
            "kaynak": KAYNAK[olay.ghsa],
            "rol": rol,
            "kok": {"repo": repo, "sha": sha},
            "satirlar": satirlar,
            "ref_overrides": overrides,
            "olay_penceresi": olay.window,
            "beklenen": beklenen,
            "kural": kural,
            "erisilebilir": erisilebilir,
            "uc_durum": uc_durum,
            "duyarlilik_analizine_girer": rol == "olcum" and uc_durum != "kosullu",
            "uzman_kaynagi_dogrulandi": "doğrulanmadı" not in r.uzman,
            "baglanti": url,
            "not": notlar,
        }
        items.append(item)
        seen[r.id] = item
    return items


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--rapor", type=Path, required=True)
    p.add_argument("--arsiv", type=Path, required=True)
    p.add_argument("--tsv", type=Path, help="default: sonuclar.tsv next to the report")
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    try:
        items = build(a.rapor, a.arsiv, a.tsv or a.rapor.parent / "sonuclar.tsv")
    except GTError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("w", encoding="utf-8", newline="\n") as f:
        for item in items:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    olcum = sum(i["rol"] == "olcum" for i in items)
    print(f"{len(items)} items ({olcum} measured, {len(items) - olcum} anchors) -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
