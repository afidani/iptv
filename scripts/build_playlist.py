#!/usr/bin/env python3
"""Build clean, verified, auto-grouped M3U playlists from legal open sources.

Zero external dependencies (Python standard library only).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import datetime as dt
import hashlib
import json
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Iterable

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (compatible; IPTVPlaylistBuilder/1.0; +https://github.com/afidani/iptv)"
)
ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')
BLOCKED_STATUS_CODES = {401, 403, 404, 405, 410, 429, 451}
TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content"}


@dataclasses.dataclass
class Channel:
    name: str
    url: str
    country_code: str
    group_title: str
    tvg_id: str = ""
    tvg_name: str = ""
    tvg_logo: str = ""
    source: str = "iptv-org"
    extra_lines: list[str] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class CountryConfig:
    order: int
    code: str
    name: str
    group_title: str
    playlist_url: str
    epg_urls: list[str]
    free_tv_groups: list[str]


def normalize_url(raw_url: str) -> str:
    """Normalize stream URL for deduplication while preserving functional query params."""
    url = raw_url.strip()
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    query_pairs = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS
    ]
    query = urllib.parse.urlencode(query_pairs)
    return urllib.parse.urlunsplit((scheme, netloc, path, query, ""))


def escape_attr(value: str) -> str:
    """Escape double quotes and collapse newlines for safe M3U attributes."""
    cleaned = re.sub(r"\s+", " ", value or "").strip()
    return cleaned.replace('"', "'")


def fetch_text(url: str, timeout: float, user_agent: str) -> str:
    """Download UTF-8 text from an HTTP/HTTPS URL."""
    ctx = ssl.create_default_context()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": user_agent,
            "Accept": "*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        data = resp.read()
    return data.decode("utf-8-sig", errors="replace")


def parse_m3u(content: str, default_country_code: str | None, source: str) -> list[Channel]:
    """Parse an M3U/M3U8 playlist into Channel records."""
    channels: list[Channel] = []
    current_attrs: dict[str, str] = {}
    current_name = ""
    pending_extra: list[str] = []
    in_entry = False

    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTM3U"):
            continue
        if line.startswith("#EXTINF"):
            in_entry = True
            current_attrs = {k.lower(): v.strip() for k, v in ATTR_RE.findall(line)}
            if "," in line:
                current_name = line.split(",", 1)[1].strip()
            else:
                current_name = current_attrs.get("tvg-name", "").strip()
            pending_extra = []
            continue
        if line.startswith("#"):
            if in_entry and (line.startswith("#EXTVLCOPT") or line.startswith("#KODIPROP")):
                pending_extra.append(line)
            continue

        # Stream URL line
        if in_entry and line.lower().startswith(("http://", "https://")):
            name = current_name or current_attrs.get("tvg-name", "") or "Unnamed Channel"
            channels.append(
                Channel(
                    name=name,
                    url=line,
                    country_code=default_country_code or current_attrs.get("group-title", "").lower(),
                    group_title=current_attrs.get("group-title", ""),
                    tvg_id=current_attrs.get("tvg-id", ""),
                    tvg_name=current_attrs.get("tvg-name", "") or name,
                    tvg_logo=current_attrs.get("tvg-logo", ""),
                    source=source,
                    extra_lines=pending_extra,
                )
            )
        in_entry = False
        current_attrs = {}
        current_name = ""
        pending_extra = []

    return channels


def match_country_from_group(group_title: str, countries: list[CountryConfig]) -> str | None:
    """Map an arbitrary group-title string to one of the configured country codes."""
    gt = group_title.strip().lower()
    if not gt:
        return None
    for country in countries:
        candidates = {
            country.code.lower(),
            country.name.lower(),
            *(g.lower() for g in country.free_tv_groups),
        }
        for cand in candidates:
            if len(cand) <= 2:
                if gt == cand:
                    return country.code
            elif cand in gt:
                return country.code
    return None


def looks_like_html(chunk: bytes) -> bool:
    head = chunk[:256].lstrip().lower()
    return head.startswith((b"<!doctype html", b"<html", b"<head", b"<body"))


def probe_stream(url: str, timeout: float, user_agent: str) -> tuple[bool, str]:
    """Verify a stream URL returns HTTP 200-399 and plausible playlist/media bytes."""
    ctx = ssl.create_default_context()
    headers = {
        "User-Agent": user_agent,
        "Accept": "*/*",
        "Range": "bytes=0-4095",
        "Connection": "close",
    }
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            status = getattr(resp, "status", resp.getcode())
            if status in BLOCKED_STATUS_CODES or not (200 <= status < 400):
                return False, f"http_{status}"
            content_type = (resp.headers.get("Content-Type") or "").lower()
            chunk = resp.read(4096)
    except urllib.error.HTTPError as exc:
        return False, f"http_{exc.code}"
    except Exception as exc:  # noqa: BLE001
        return False, type(exc).__name__

    if not chunk:
        return False, "empty_body"

    if looks_like_html(chunk):
        return False, "html_page"

    lower_url = url.lower()
    is_hls = (
        ".m3u8" in lower_url
        or "mpegurl" in content_type
        or "vnd.apple.mpegurl" in content_type
    )
    if is_hls:
        text = chunk.decode("utf-8", errors="ignore")
        if "#EXTM3U" not in text and "#EXT-X-" not in text:
            return False, "invalid_hls_manifest"

    return True, "ok"


def format_m3u(channels: Iterable[Channel], epg_urls: list[str]) -> str:
    """Serialize channels into a clean M3U string."""
    header = "#EXTM3U"
    if epg_urls:
        header += f' x-tvg-url="{",".join(epg_urls)}"'
    lines = [header]

    for ch in channels:
        tvg_id = escape_attr(ch.tvg_id)
        tvg_name = escape_attr(ch.tvg_name or ch.name)
        tvg_logo = escape_attr(ch.tvg_logo)
        group_title = escape_attr(ch.group_title)
        display_name = re.sub(r"\s+", " ", ch.name).strip()

        extinf = (
            f'#EXTINF:-1 tvg-id="{tvg_id}" tvg-name="{tvg_name}" '
            f'tvg-logo="{tvg_logo}" group-title="{group_title}",{display_name}'
        )
        lines.append(extinf)
        lines.extend(ch.extra_lines)
        lines.append(ch.url)

    return "\n".join(lines) + "\n"


def content_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_if_changed(path: Path, new_content: str) -> bool:
    """Write file only when content differs; return True if updated."""
    if path.exists():
        old_content = path.read_text(encoding="utf-8")
        if old_content == new_content:
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new_content, encoding="utf-8")
    return True


def build_status_md(
    countries: list[CountryConfig],
    stats: dict[str, dict[str, int]],
    legacy_unmatched_count: int,
    probed: bool,
    timestamp_utc: str,
) -> str:
    """Generate a concise Markdown status summary."""
    total_raw = sum(s["raw"] for s in stats.values())
    total_live = sum(s["live"] for s in stats.values())
    lines = [
        "# Estado de la lista IPTV",
        "",
        f"- **Última actualización (UTC):** `{timestamp_utc}`",
        f"- **Verificación de streams:** `{'activada' if probed else 'omitida (--skip-probe)'}`",
        f"- **Canales totales (antes de verificar):** {total_raw}",
        f"- **Canales activos incluidos:** {total_live}",
        "",
        "| Orden | País | Código | Encontrados | Activos | Archivo |",
        "| :---: | :--- | :---: | :---: | :---: | :--- |",
    ]
    for c in countries:
        s = stats.get(c.code, {"raw": 0, "live": 0})
        lines.append(
            f"| {c.order:02d} | {c.name} | `{c.code.upper()}` | {s['raw']} | {s['live']} | `playlists/{c.code}.m3u` |"
        )
    if legacy_unmatched_count:
        lines.append(
            f"| 10 | Legacy (sin país) | `LEGACY` | {legacy_unmatched_count} | {legacy_unmatched_count} | `playlist.m3u` |"
        )
    lines.append("")
    return "\n".join(lines)


def load_config(path: Path) -> tuple[list[CountryConfig], dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    countries = [
        CountryConfig(
            order=int(item["order"]),
            code=item["code"].lower().strip(),
            name=item["name"].strip(),
            group_title=item["group_title"].strip(),
            playlist_url=item["playlist_url"].strip(),
            epg_urls=list(item.get("epg_urls", [])),
            free_tv_groups=list(item.get("free_tv_groups", [item["name"]])),
        )
        for item in data["countries"]
    ]
    countries.sort(key=lambda c: c.order)
    return countries, data


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Descarga listas legales IPTV por país (iptv-org + semillas locales opcionales), "
            "deduplica, verifica disponibilidad en paralelo y genera playlist.m3u, "
            "playlists/{code}.m3u y STATUS.md."
        )
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/countries.json"),
        help="Ruta al archivo JSON de países y EPG (default: config/countries.json).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("playlist.m3u"),
        help="Ruta de salida para la lista combinada (default: playlist.m3u).",
    )
    parser.add_argument(
        "--playlists-dir",
        type=Path,
        default=Path("playlists"),
        help="Carpeta para listas individuales por país (default: playlists).",
    )
    parser.add_argument(
        "--status",
        type=Path,
        default=Path("STATUS.md"),
        help="Ruta del archivo de resumen (default: STATUS.md).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=6.0,
        help="Timeout en segundos para cada solicitud HTTP (default: 6.0).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=24,
        help="Número máximo de hilos para verificar streams (default: 24).",
    )
    parser.add_argument(
        "--skip-probe",
        action="store_true",
        help="Omitir la verificación HTTP de cada canal (útil para pruebas offline/locales).",
    )
    parser.add_argument(
        "--include-free-tv",
        action="store_true",
        help="Incluir canales coincidentes desde Free-TV/IPTV además de iptv-org.",
    )
    parser.add_argument(
        "--no-legacy",
        action="store_true",
        help="No cargar los archivos heredados definidos en legacy_seed_files (iptv / iptv.ca).",
    )
    parser.add_argument(
        "--user-agent",
        default=DEFAULT_USER_AGENT,
        help="Cabecera User-Agent para descargas y verificación.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    countries, raw_cfg = load_config(args.config)
    country_map = {c.code: c for c in countries}
    epg_enabled = bool(raw_cfg.get("epg_enabled", True))

    candidates: list[Channel] = []
    successful_downloads = 0

    # 1. Descargar listas abiertas de iptv-org por país
    for country in countries:
        try:
            print(f"[INFO] Descargando {country.name} ({country.code.upper()}): {country.playlist_url}")
            text = fetch_text(country.playlist_url, timeout=max(args.timeout, 12.0), user_agent=args.user_agent)
            parsed = parse_m3u(text, default_country_code=country.code, source="iptv-org")
            print(f"       -> {len(parsed)} canales encontrados")
            candidates.extend(parsed)
            successful_downloads += 1
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] No se pudo descargar {country.playlist_url}: {exc}", file=sys.stderr)

    # 2. Opcional: Free-TV/IPTV
    free_tv_cfg = raw_cfg.get("free_tv", {})
    if args.include_free_tv or free_tv_cfg.get("enabled", False):
        free_tv_url = free_tv_cfg.get("url")
        if free_tv_url:
            try:
                print(f"[INFO] Descargando Free-TV/IPTV: {free_tv_url}")
                text = fetch_text(free_tv_url, timeout=max(args.timeout, 15.0), user_agent=args.user_agent)
                parsed = parse_m3u(text, default_country_code=None, source="free-tv")
                matched = 0
                for ch in parsed:
                    code = match_country_from_group(ch.group_title, countries)
                    if code:
                        ch.country_code = code
                        candidates.append(ch)
                        matched += 1
                print(f"       -> {matched} canales coincidentes agregados")
            except Exception as exc:  # noqa: BLE001
                print(f"[WARN] No se pudo descargar Free-TV/IPTV: {exc}", file=sys.stderr)

    # 3. Opcional: semillas heredadas (iptv, iptv.ca)
    if not args.no_legacy:
        for seed in raw_cfg.get("legacy_seed_files", []):
            seed_path = Path(seed["path"])
            if not seed_path.exists():
                continue
            default_code = seed.get("default_country")
            text = seed_path.read_text(encoding="utf-8", errors="replace")
            parsed = parse_m3u(text, default_country_code=default_code, source=f"legacy:{seed_path.name}")
            kept = 0
            for ch in parsed:
                if default_code and default_code in country_map:
                    ch.country_code = default_code
                else:
                    matched = match_country_from_group(ch.group_title, countries)
                    ch.country_code = matched or "legacy"
                candidates.append(ch)
                kept += 1
            print(f"[INFO] Semilla heredada {seed_path}: {kept} entradas cargadas")

    if successful_downloads == 0 and not candidates:
        print("[ERROR] Ninguna fuente pudo descargarse; se conserva la lista existente.", file=sys.stderr)
        return 1

    # 4. Deduplicar por URL normalizada
    seen_urls: set[str] = set()
    unique_channels: list[Channel] = []
    for ch in candidates:
        norm = normalize_url(ch.url)
        if not norm or norm in seen_urls:
            continue
        seen_urls.add(norm)
        if ch.country_code in country_map:
            ch.group_title = country_map[ch.country_code].group_title
        elif ch.country_code == "legacy":
            ch.group_title = "10 - Legacy"
        else:
            continue
        unique_channels.append(ch)

    raw_counts: dict[str, int] = {c.code: 0 for c in countries}
    for ch in unique_channels:
        if ch.country_code in raw_counts:
            raw_counts[ch.country_code] += 1

    # 5. Verificar disponibilidad de streams en paralelo
    if args.skip_probe:
        live_channels = unique_channels
        print(f"[INFO] Verificación omitida; manteniendo {len(live_channels)} canales deduplicados.")
    else:
        print(f"[INFO] Verificando {len(unique_channels)} streams únicos ({args.workers} hilos, timeout={args.timeout}s)...")
        live_channels = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            future_map = {
                pool.submit(probe_stream, ch.url, args.timeout, args.user_agent): ch
                for ch in unique_channels
            }
            for future in concurrent.futures.as_completed(future_map):
                ch = future_map[future]
                ok, _reason = future.result()
                if ok:
                    live_channels.append(ch)
        print(f"[INFO] Canales activos verificados: {len(live_channels)} / {len(unique_channels)}")

    # 6. Agrupar en orden exacto de países y ordenar alfabéticamente dentro de cada país
    grouped: dict[str, list[Channel]] = {c.code: [] for c in countries}
    legacy_unmatched: list[Channel] = []
    for ch in live_channels:
        if ch.country_code in grouped:
            grouped[ch.country_code].append(ch)
        else:
            legacy_unmatched.append(ch)

    ordered_all: list[Channel] = []
    all_epg_urls: list[str] = []
    stats: dict[str, dict[str, int]] = {}
    any_playlist_changed = False

    for country in countries:
        ch_list = sorted(grouped[country.code], key=lambda item: item.name.casefold())
        ordered_all.extend(ch_list)
        stats[country.code] = {"raw": raw_counts.get(country.code, 0), "live": len(ch_list)}

        country_epg = country.epg_urls if epg_enabled else []
        for url in country_epg:
            if url not in all_epg_urls:
                all_epg_urls.append(url)

        country_m3u = format_m3u(ch_list, country_epg)
        country_path = args.playlists_dir / f"{country.code}.m3u"
        if write_if_changed(country_path, country_m3u):
            any_playlist_changed = True

    if legacy_unmatched:
        legacy_unmatched.sort(key=lambda item: item.name.casefold())
        ordered_all.extend(legacy_unmatched)

    combined_m3u = format_m3u(ordered_all, all_epg_urls if epg_enabled else [])
    if write_if_changed(args.output, combined_m3u):
        any_playlist_changed = True

    # Evitar commits vacíos solo por cambio de timestamp en STATUS.md
    if any_playlist_changed or not args.status.exists():
        now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        status_md = build_status_md(
            countries=countries,
            stats=stats,
            legacy_unmatched_count=len(legacy_unmatched),
            probed=not args.skip_probe,
            timestamp_utc=now_utc,
        )
        write_if_changed(args.status, status_md)
        print(f"[INFO] Actualizado {args.output}, {args.playlists_dir}/ y {args.status}.")
    else:
        print("[INFO] Sin cambios en canales; STATUS.md conservado para evitar commits vacíos.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
