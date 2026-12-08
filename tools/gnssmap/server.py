#!/usr/bin/env python3
"""REST API + web client for viewing GNSS result captures on OpenStreetMap.

One process serves two things:

  * a JSON API over the .bin result captures found under a root directory
      GET /api/folders
          every folder under the root that holds .bin captures
      GET /api/files?dir=<rel>
          the .bin files in one folder (name, size, mtime)
      GET /api/track?file=<rel>&ref_lat=&ref_lon=&fields=
          timestamped positions for one capture; with a reference, each point also gets
          distance_m, and a distance summary is added; fields= projects the sample keys
      GET /api/summary?file=<rel>&ref_lat=&ref_lon=
          aggregate only (count, time span, fix counts, distance summary)

  * the Leaflet web client in static/ at /

Positions come from positions.extract_track, which handles both UBX and NMEA captures, so
this shares one parser with the other scgcommander tools.

Run:
    python tools/gnssmap/server.py --root tools/scgcommander
then open the URL it prints (http://127.0.0.1:8777/ by default).
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import positions

STATIC = Path(__file__).resolve().parent / "static"
CONTENT_TYPES = {".html": "text/html", ".js": "application/javascript", ".css": "text/css"}


def _safe_path(root: Path, rel: str) -> Path:
    """Resolve rel under root, refusing anything that escapes the root."""
    rel = (rel or "").replace("\\", "/").strip("/")
    target = (root / rel).resolve() if rel else root
    if target != root and root not in target.parents:
        raise ValueError(f"path outside the root: {rel}")
    return target


def list_folders(root: Path):
    """Folders (relative to root) that contain at least one .bin capture."""
    folders = {}
    for bin_file in root.rglob("*.bin"):
        d = bin_file.parent
        folders[d] = folders.get(d, 0) + 1
    out = []
    for d in sorted(folders):
        rel = str(d.relative_to(root)).replace("\\", "/")
        out.append({"dir": rel if rel != "." else ".", "files": folders[d]})
    return out


def list_files(root: Path, reldir: str):
    directory = _safe_path(root, reldir)
    if not directory.is_dir():
        raise FileNotFoundError(f"not a folder: {reldir}")
    out = []
    for p in sorted(directory.glob("*.bin")):
        st = p.stat()
        out.append({
            "name": p.name,
            "rel": str(p.relative_to(root)).replace("\\", "/"),
            "size": st.st_size,
            "mtime": st.st_mtime,
        })
    return out


def _track(root: Path, relfile: str, ref):
    path = _safe_path(root, relfile)
    if not path.is_file():
        raise FileNotFoundError(f"no such capture: {relfile}")
    samples = positions.read_track(path)
    result = {"file": relfile, "count": len(samples), "samples": samples}
    if samples:
        lats = [s["lat"] for s in samples]
        lons = [s["lon"] for s in samples]
        result["bounds"] = {
            "min_lat": min(lats), "max_lat": max(lats),
            "min_lon": min(lons), "max_lon": max(lons),
        }
    if ref is not None:
        rlat, rlon = ref
        dists = []
        for s in samples:
            d = positions.haversine_m(s["lat"], s["lon"], rlat, rlon)
            s["distance_m"] = d
            dists.append(d)
        result["ref"] = {"lat": rlat, "lon": rlon}
        if dists:
            result["distance_summary"] = {
                "min": min(dists), "max": max(dists), "avg": sum(dists) / len(dists),
            }
    return result


def track(root: Path, relfile: str, ref, fields):
    result = _track(root, relfile, ref)
    if fields:
        result["samples"] = [{k: s.get(k) for k in fields} for s in result["samples"]]
    return result


def summary(root: Path, relfile: str, ref):
    data = _track(root, relfile, ref)
    samples = data["samples"]
    times = [s["t"] for s in samples if s["t"]]
    fix_counts = {}
    for s in samples:
        name = str(s["fix"])
        fix_counts[name] = fix_counts.get(name, 0) + 1
    out = {
        "file": relfile,
        "count": data["count"],
        "bounds": data.get("bounds"),
        "fix_counts": fix_counts,
    }
    if times:
        out["start"], out["end"] = min(times), max(times)
    if "distance_summary" in data:
        out["ref"] = data["ref"]
        out["distance_summary"] = data["distance_summary"]
    return out


def _one(qs, key, default=None):
    values = qs.get(key)
    return values[0] if values else default


def _require(qs, key):
    value = _one(qs, key)
    if not value:
        raise ValueError(f"missing required parameter: {key}")
    return value


def _ref(qs):
    lat, lon = _one(qs, "ref_lat"), _one(qs, "ref_lon")
    if lat in (None, "") or lon in (None, ""):
        return None
    try:
        return float(lat), float(lon)
    except ValueError:
        raise ValueError("ref_lat / ref_lon must be numbers")


def _fields(qs):
    raw = _one(qs, "fields", "")
    picked = [f for f in raw.split(",") if f]
    return picked or None


class Handler(BaseHTTPRequestHandler):
    root = Path(".")

    def log_message(self, *args):  # keep the console quiet
        pass

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        try:
            if parsed.path.startswith("/api/"):
                self._api(parsed.path, qs)
            else:
                self._static(parsed.path)
        except FileNotFoundError as e:
            self._json({"error": str(e)}, 404)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:  # never crash the server on a bad capture
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def _api(self, path, qs):
        if path == "/api/folders":
            self._json(list_folders(self.root))
        elif path == "/api/files":
            self._json(list_files(self.root, _one(qs, "dir", ".")))
        elif path == "/api/track":
            self._json(track(self.root, _require(qs, "file"), _ref(qs), _fields(qs)))
        elif path == "/api/summary":
            self._json(summary(self.root, _require(qs, "file"), _ref(qs)))
        else:
            self._json({"error": "unknown endpoint"}, 404)

    def _static(self, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (STATIC / rel).resolve()
        if target != STATIC and STATIC not in target.parents:
            raise ValueError("bad path")
        if not target.is_file():
            raise FileNotFoundError(rel)
        body = target.read_bytes()
        ctype = CONTENT_TYPES.get(target.suffix, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root", default="../scgcommander",
        help="directory scanned for .bin captures (default: ../scgcommander)",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8777)
    args = parser.parse_args()

    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        parser.error(f"root is not a directory: {root}")
    Handler.root = root

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"GNSS map server: http://{args.host}:{args.port}/")
    print(f"serving captures under: {root}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
