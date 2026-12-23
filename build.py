#!/usr/bin/env python3
"""Bot de listas IPTV.

Descarga la API de iptv-org, verifica los streams en paralelo y publica
listas .m3u limpias en docs/ (que GitHub Pages sirve).

Uso:
    python build.py                  # corrida completa
    python build.py --no-probe       # sin verificar (rápido, para depurar)
    python build.py --limit 20       # tope de canales a verificar
    python build.py --search hbo     # buscar ids de canal
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

API = "https://iptv-org.github.io/api"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
TIMEOUT = 8
WORKERS = 40
HOME_COUNTRY = "CL"

# Descubrimiento: canales LatAm de las categorías que importan, fuera de Chile
# (los chilenos ya van completos en chile.m3u, así que ahí no hay nada que descubrir).
LATAM = {
    "AR", "MX", "CO", "PE", "BR", "UY", "PY", "BO", "EC",
    "VE", "CR", "PA", "DO", "GT", "SV", "HN", "NI", "CU", "PR",
}
DISCOVERY_CATEGORIES = {"movies", "series", "sports", "kids", "documentary", "news", "music"}
DISCOVERY_LIMIT = 400

# Historial de uptime: una letra por día (o = vivo, x = falló, - = sin dato).
HISTORY_DAYS = 30
MIN_UPTIME = 0.75
MIN_SAMPLES = 3
STATUS_CHAR = {"ok": "o", "unverified": "x", "geo": "x", "dead": "x", "unknown": "-"}

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
CURATED = ROOT / "channels.txt"

QUALITY_RANK = {
    "2160p": 6, "1440p": 5, "1080p": 4, "720p": 3,
    "576p": 2, "480p": 1, "360p": 0, "288p": -1,
}


# ---------------------------------------------------------------- estructuras


@dataclass
class Stream:
    url: str
    quality: str = ""
    labels: list[str] = field(default_factory=list)
    user_agent: str | None = None
    referrer: str | None = None


@dataclass
class Channel:
    id: str
    name: str
    country: str = ""
    categories: list[str] = field(default_factory=list)
    logo: str | None = None
    group: str = "Otros"
    streams: list[Stream] = field(default_factory=list)
    status: str = "unknown"
    url: str | None = None
    attempts: int = 0


# ------------------------------------------------------------ lógica (pura)


def quality_score(quality: str) -> int:
    return QUALITY_RANK.get((quality or "").lower(), 0)


def order_streams(streams: list[Stream]) -> list[Stream]:
    """Ordena candidatos: 24/7 primero, mejor calidad, https antes que http."""
    return sorted(
        streams,
        key=lambda s: (
            1 if "Not 24/7" in s.labels else 0,
            -quality_score(s.quality),
            0 if s.url.startswith("https://") else 1,
        ),
    )


def classify(status: int, body: bytes) -> str:
    """Traduce una respuesta HTTP a un estado de canal."""
    if status == 200 and body.lstrip()[:7] == b"#EXTM3U":
        return "ok"
    if status == 403:
        return "geo"
    return "dead"


def parse_curated(text: str) -> list[tuple[str, str]]:
    """Lee channels.txt y devuelve [(grupo, id), ...] en orden."""
    entries: list[tuple[str, str]] = []
    group = "Otros"
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            name = line.lstrip("#").strip()
            if name:
                group = name
            continue
        entries.append((group, line))
    return entries


def is_discovery_candidate(info: dict, known: set[str], blocked: set[str]) -> bool:
    """¿Vale la pena probar este canal para descubiertos?"""
    cid = info.get("id")
    if not cid or cid in known or cid in blocked:
        return False
    if info.get("country") not in LATAM:
        return False
    return bool(set(info.get("categories") or []) & DISCOVERY_CATEGORIES)


def uptime(series: str) -> float | None:
    """Proporción de días vivos sobre los días con dato. None si no hay datos."""
    observed = [c for c in series if c in "ox"]
    if not observed:
        return None
    return observed.count("o") / len(observed)


def is_stable(series: str, min_uptime: float = MIN_UPTIME, min_samples: int = MIN_SAMPLES) -> bool:
    """¿Pasa el filtro de estabilidad? Sin historial suficiente, pasa siempre."""
    value = uptime(series)
    if value is None:
        return True
    if sum(1 for c in series if c in "ox") < min_samples:
        return True
    return value >= min_uptime


def record_status(
    history: dict[str, str],
    channel_id: str,
    status: str,
    gap_days: int = 0,
    length: int = HISTORY_DAYS,
) -> dict[str, str]:
    """Agrega el estado de hoy al historial, rellenando los días sin corrida."""
    series = history.get(channel_id, "")
    if gap_days > 1:
        series += "-" * (gap_days - 1)
    series += STATUS_CHAR.get(status, "-")
    history[channel_id] = series[-length:]
    return history


def days_between(older: str, newer: str) -> int:
    """Días entre dos fechas ISO (YYYY-MM-DD). Negativo si el orden se invierte."""
    try:
        return (date.fromisoformat(newer) - date.fromisoformat(older)).days
    except (ValueError, TypeError):
        return 0


def load_history(path: Path) -> tuple[dict[str, str], str]:
    """Devuelve (series por canal, fecha de la última corrida)."""
    if not path.exists():
        return {}, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}, ""
    return data.get("channels", {}), data.get("updated", "")


def save_history(path: Path, history: dict[str, str], today: str) -> None:
    payload = {"updated": today, "days": HISTORY_DAYS, "channels": history}
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build_m3u(channels: list[Channel]) -> str:
    """Serializa canales a una playlist M3U."""
    lines = ["#EXTM3U"]
    for ch in channels:
        if not ch.url:
            continue
        attrs = [f'tvg-id="{ch.id}"']
        if ch.logo:
            attrs.append(f'tvg-logo="{ch.logo}"')
        attrs.append(f'group-title="{ch.group}"')
        lines.append(f"#EXTINF:-1 {' '.join(attrs)},{ch.name}")
        lines.append(ch.url)
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- red


def fetch_json(name: str) -> list:
    url = f"{API}/{name}.json"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def probe(stream: Stream, timeout: int = TIMEOUT) -> tuple[str, str | None]:
    """Prueba un stream. Devuelve (estado, url_final)."""
    headers = {"User-Agent": stream.user_agent or UA, "Accept": "*/*"}
    if stream.referrer:
        headers["Referer"] = stream.referrer
    req = urllib.request.Request(stream.url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(2048)
            return classify(resp.status, body), resp.geturl()
    except urllib.error.HTTPError as exc:
        return classify(exc.code, b""), None
    except Exception:
        return "dead", None


def verify_channel(ch: Channel) -> Channel:
    """Se queda con el primer stream vivo. Reintenta el mejor si todos fallan."""
    ordered = order_streams(ch.streams)
    last = "dead"
    for stream in ordered:
        status, final = probe(stream)
        ch.attempts += 1
        if status == "ok":
            ch.status, ch.url = "ok", final or stream.url
            return ch
        last = status
    if ordered:
        status, final = probe(ordered[0])
        ch.attempts += 1
        if status == "ok":
            ch.status, ch.url = "ok", final or ordered[0].url
            return ch
        last = status
    # Regla de oro: un canal chileno nunca se descarta por un fallo de red.
    if ordered and ch.country == HOME_COUNTRY:
        ch.status, ch.url = "unverified", ordered[0].url
    else:
        ch.status = last
    return ch


# --------------------------------------------------------------- armado


def load_catalog() -> tuple[dict[str, dict], dict[str, list[Stream]], dict[str, str], set[str]]:
    """Devuelve (canales por id, streams por id, logos, bloqueados)."""
    channels = {c["id"]: c for c in fetch_json("channels")}
    streams: dict[str, list[Stream]] = {}
    for s in fetch_json("streams"):
        cid = s.get("channel")
        if not cid:
            continue
        streams.setdefault(cid, []).append(
            Stream(
                url=s["url"],
                quality=s.get("quality") or "",
                labels=s.get("labels") or [],
                user_agent=s.get("user_agent"),
                referrer=s.get("referrer"),
            )
        )
    logos: dict[str, str] = {}
    for logo in fetch_json("logos"):
        cid = logo.get("channel")
        if cid and logo.get("in_use") and cid not in logos:
            logos[cid] = logo["url"]
    blocked = {b["channel"] for b in fetch_json("blocklist")}
    return channels, streams, logos, blocked


def make_channel(cid, meta, streams, logos, group) -> Channel | None:
    if cid not in meta:
        return None
    info = meta[cid]
    return Channel(
        id=cid,
        name=info["name"],
        country=info.get("country") or "",
        categories=info.get("categories") or [],
        logo=logos.get(cid),
        group=group,
        streams=streams.get(cid, []),
    )


def build(catalog, curated_entries, limit=None, do_probe=True) -> tuple[list, list, list]:
    meta, streams, logos, blocked = catalog

    curated: list[Channel] = []
    seen: set[str] = set()
    for group, cid in curated_entries:
        if cid in seen or cid in blocked:
            continue
        ch = make_channel(cid, meta, streams, logos, group)
        if ch and ch.streams:
            curated.append(ch)
            seen.add(cid)

    home: list[Channel] = []
    home_ids: set[str] = set()
    for cid, info in meta.items():
        if info.get("country") != HOME_COUNTRY or cid in blocked or cid in seen:
            continue
        ch = make_channel(cid, meta, streams, logos, "Chile")
        if ch and ch.streams:
            home.append(ch)
            home_ids.add(cid)
    home.sort(key=lambda c: c.name)

    # descubiertos: LatAm fuera de Chile, en las categorías que importan.
    # Los chilenos no entran porque ya van completos en chile.m3u.
    known = seen | home_ids
    pool_channels: list[Channel] = []
    for cid, info in meta.items():
        if not is_discovery_candidate(info, known, blocked):
            continue
        ch = make_channel(cid, meta, streams, logos, "Descubiertos")
        if ch and ch.streams:
            pool_channels.append(ch)
    pool_channels.sort(key=lambda c: c.name)
    pool_channels = pool_channels[:DISCOVERY_LIMIT]

    if limit:
        curated = curated[:limit]
        home = home[:limit]

    everything = curated + home + pool_channels
    if do_probe:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            list(pool.map(verify_channel, everything))
    else:
        for ch in everything:
            ordered = order_streams(ch.streams)
            ch.status = "ok"
            ch.url = ordered[0].url if ordered else None

    discovered = [c for c in pool_channels if c.status == "ok"]
    return curated, home, discovered


def publish(curated, home, discovered, history=None) -> None:
    DOCS.mkdir(exist_ok=True)
    history = history or {}

    alive = [c for c in curated if c.status == "ok"]
    premium = [c for c in alive if is_stable(history.get(c.id, ""))]
    chile = [c for c in home if c.url]
    stable_discovery = [c for c in discovered if is_stable(history.get(c.id, ""))]

    (DOCS / "premium.m3u").write_text(build_m3u(premium), encoding="utf-8")
    (DOCS / "chile.m3u").write_text(build_m3u(chile), encoding="utf-8")
    (DOCS / "descubiertos.m3u").write_text(build_m3u(stable_discovery), encoding="utf-8")

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload = {
        "generated": now,
        "counts": {
            "premium": len(premium),
            "chile": len(chile),
            "descubiertos": len(stable_discovery),
        },
        "channels": [
            {
                "id": c.id,
                "name": c.name,
                "group": c.group,
                "country": c.country,
                "status": c.status,
                "attempts": c.attempts,
                "uptime": uptime(history.get(c.id, "")),
                "stable": is_stable(history.get(c.id, "")),
                "url": c.url,
            }
            for c in sorted(
                curated + home + discovered, key=lambda c: (c.group, c.name)
            )
        ],
    }
    (DOCS / "status.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (DOCS / "index.html").write_text(render_html(payload), encoding="utf-8")

    unstable = len(alive) - len(premium)
    print(
        f"premium={len(premium)} chile={len(chile)} "
        f"descubiertos={len(stable_discovery)}"
        + (f" | sin senal: {len(curated) - len(alive)}" if len(curated) > len(alive) else "")
        + (f" | inestables: {unstable}" if unstable else "")
    )


def render_html(payload: dict) -> str:
    rows = []
    for c in payload["channels"]:
        if c["status"] == "ok":
            badge, label = "ok", "vivo"
        elif c["status"] == "unverified":
            badge, label = "geo", "sin verificar"
        elif c["status"] == "geo":
            badge, label = "geo", "403"
        else:
            badge, label = "dead", "caido"
        rows.append(
            f"<tr><td>{c['name']}</td><td>{c['group']}</td>"
            f"<td>{c['country']}</td>"
            f"<td><span class='b {badge}'>{label}</span></td>"
            f"<td class='up'>{_fmt_uptime(c.get('uptime'))}</td></tr>"
        )
    counts = payload["counts"]
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<title>Listas IPTV</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
 body{{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;color:#1a1a1a}}
 h1{{font-size:1.5rem}} code{{background:#f2f2f2;padding:.15em .4em;border-radius:4px}}
 table{{border-collapse:collapse;width:100%;margin-top:1rem}}
 th,td{{text-align:left;padding:.45rem .6rem;border-bottom:1px solid #e5e5e5}}
 th{{font-size:.8rem;text-transform:uppercase;letter-spacing:.04em;color:#666}}
 .b{{font-size:.75rem;padding:.1em .5em;border-radius:99px;font-weight:600}}
 .ok{{background:#dcfce7;color:#166534}} .geo{{background:#fef3c7;color:#92400e}}
 .dead{{background:#fee2e2;color:#991b1b}}
 .meta{{color:#666;font-size:.85rem}}
 .up{{color:#666;font-variant-numeric:tabular-nums}}
</style></head><body>
<h1>Listas IPTV</h1>
<p class="meta">Actualizado: {payload['generated']} &middot;
premium {counts['premium']} &middot; chile {counts['chile']} &middot;
descubiertos {counts['descubiertos']}</p>
<p>URL para la TV:<br><code>premium.m3u</code> &middot;
<code>chile.m3u</code> &middot; <code>descubiertos.m3u</code></p>
<table><thead><tr><th>Canal</th><th>Grupo</th><th>Pais</th><th>Estado</th>
<th>Uptime</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
</body></html>
"""


def _fmt_uptime(value: float | None) -> str:
    return "&mdash;" if value is None else f"{value * 100:.0f}%"


def search(term: str) -> None:
    meta, streams, _, blocked = load_catalog()
    term = term.lower()
    hits = [
        (cid, info)
        for cid, info in meta.items()
        if term in cid.lower() or term in info["name"].lower()
    ]
    hits.sort(key=lambda x: x[1]["name"])
    for cid, info in hits[:40]:
        n = len(streams.get(cid, []))
        flag = " [blocked]" if cid in blocked else ""
        print(f"{cid:<38} {info.get('country') or '--':<3} {n:>2} streams  {info['name']}{flag}")
    print(f"\n{len(hits)} resultados")


def main() -> int:
    ap = argparse.ArgumentParser(description="Genera listas IPTV verificadas.")
    ap.add_argument("--no-probe", action="store_true", help="no verificar streams")
    ap.add_argument("--limit", type=int, help="tope de canales por lista")
    ap.add_argument("--search", help="buscar ids de canal y salir")
    args = ap.parse_args()

    if args.search:
        search(args.search)
        return 0

    if not CURATED.exists():
        print(f"falta {CURATED}", file=sys.stderr)
        return 1

    entries = parse_curated(CURATED.read_text(encoding="utf-8"))
    if not entries:
        print("channels.txt no tiene canales", file=sys.stderr)
        return 1

    print(f"curados: {len(entries)}")
    catalog = load_catalog()
    curated, home, discovered = build(
        catalog, entries, args.limit, do_probe=not args.no_probe
    )

    if not curated and not home:
        print("nada que publicar", file=sys.stderr)
        return 1

    history, last_run = load_history(DOCS / "history.json")
    today = datetime.now(timezone.utc).date().isoformat()
    gap = days_between(last_run, today) if last_run else 0
    for channel in curated + home + discovered:
        record_status(history, channel.id, channel.status, gap)
    save_history(DOCS / "history.json", history, today)

    publish(curated, home, discovered, history)

    dead = [c.name for c in curated if c.status != "ok"]
    if dead:
        print(f"curados sin stream vivo: {', '.join(dead)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
