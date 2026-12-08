#!/usr/bin/env python3
"""Timestamped GNSS positions from a raw capture (.bin), UBX or NMEA.

The u-blox logs scgcommander writes hold either UBX binary frames (when UBX output is
enabled) or NMEA text, possibly mixed with other bytes. This module returns an ordered,
chronological list of position samples for one capture, each with a timestamp when one can
be derived. It reuses scgcommander's ublox_parse for the UBX case and a small NMEA reader
for the rest, so the map and the REST server share one source of truth with the other
scgcommander tools (gnss_summary, nmea_dir_ref_distances).

Each sample is a dict:
    seq      0-based index in time order (the "age" axis the map fades by)
    t        ISO timestamp 'YYYY-MM-DDTHH:MM:SS', or None when no date was in the data
    time     'HH:MM:SS' time of day, or None
    lat,lon  decimal degrees
    alt      metres above mean sea level, or None
    fix      fix kind ('3D', '2D', 'DR', or the NMEA GGA quality digit), or None
    sats     satellites used, or None
    pdop     position DOP (UBX NAV-DOP only), or None
"""

from __future__ import annotations

import datetime
import math
import re
import sys
from pathlib import Path

# Reuse the scgcommander UBX parser. ublox_parse imports only the stdlib, so adding its
# folder to the path has no side effects.
_SCG = Path(__file__).resolve().parent.parent / "scgcommander"
if str(_SCG) not in sys.path:
    sys.path.insert(0, str(_SCG))

import ublox_parse  # noqa: E402

EARTH_RADIUS_M = 6_371_000.0

# NMEA sentences carrying a position, as they appear embedded in a binary log.
_NMEA = re.compile(rb"\$(?:GP|GN|GL|GA|GB|BD|GQ)(?:GGA|RMC|GLL),[^\r\n$]*")
# Prefer GGA over RMC over GLL when several describe the same epoch.
_PRIORITY = {"GGA": 3, "RMC": 2, "GLL": 1}


def haversine_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres between two decimal-degree coordinates."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(min(1.0, max(0.0, a))))


def _iso(date_ddmmyy, time_hms):
    """Build an ISO timestamp from 'ddmmyy' + 'HH:MM:SS', or None if either is missing."""
    if not date_ddmmyy or not time_hms:
        return None
    try:
        base = datetime.datetime.strptime(date_ddmmyy, "%d%m%y")
        parts = time_hms.split(":")
        hh, mm = int(parts[0]), int(parts[1])
        ss = int(float(parts[2])) if len(parts) > 2 else 0
        return base.replace(hour=hh, minute=mm, second=ss).isoformat()
    except (ValueError, IndexError):
        return None


def _hms(raw):
    """'134509.00' -> '13:45:09'; pass through anything that is not hhmmss."""
    if not raw or len(raw) < 6:
        return raw or None
    return f"{raw[0:2]}:{raw[2:4]}:{raw[4:6]}"


def _ubx_track(data):
    records = ublox_parse.ubx_records(data)
    samples = []
    for key in sorted(records):
        rec = records[key]
        if rec["lat"] is None or rec["lon"] is None or rec["fix"] in (None, "no"):
            continue
        samples.append({
            "seq": len(samples),
            "t": _iso(rec["date"], rec["time"]),
            "time": rec["time"],
            "lat": rec["lat"],
            "lon": rec["lon"],
            "alt": rec["alt"],
            "fix": rec["fix"],
            "sats": rec["used_count"],
            "pdop": rec["pdop"],
        })
    return samples


def _coord(value, hemisphere, is_lat):
    """NMEA ddmm.mmmm / dddmm.mmmm -> decimal degrees."""
    if not value or hemisphere not in ("N", "S", "E", "W"):
        return None
    try:
        v = float(value)
    except ValueError:
        return None
    deg = int(v // 100)
    minutes = v - deg * 100
    if not 0 <= minutes < 60:
        return None
    result = deg + minutes / 60.0
    if hemisphere in ("S", "W"):
        result = -result
    limit = 90 if is_lat else 180
    return result if abs(result) <= limit else None


def _nmea_track(data):
    epochs = {}
    order = []
    current_date = None  # filled by RMC; stamps the GGA/GLL of the same run

    for match in _NMEA.finditer(data):
        text = match.group(0).decode("ascii", errors="ignore").split("*", 1)[0]
        fields = text.split(",")
        typ = fields[0][-3:]
        lat = lon = alt = fix = tval = None
        try:
            if typ == "RMC":
                if len(fields) < 10 or fields[2] != "A":
                    continue
                tval = fields[1]
                lat = _coord(fields[3], fields[4], True)
                lon = _coord(fields[5], fields[6], False)
                if fields[9]:
                    current_date = fields[9]
            elif typ == "GGA":
                if len(fields) < 10:
                    continue
                tval = fields[1]
                lat = _coord(fields[2], fields[3], True)
                lon = _coord(fields[4], fields[5], False)
                fix = fields[6] or None
                alt = fields[9] or None
            elif typ == "GLL":
                if len(fields) < 7 or fields[6] not in ("A", "D"):
                    continue
                lat = _coord(fields[1], fields[2], True)
                lon = _coord(fields[3], fields[4], False)
                tval = fields[5]
            else:
                continue
        except (ValueError, IndexError):
            continue

        if lat is None or lon is None or not tval:
            continue
        try:
            key = round(float(tval), 2)
        except ValueError:
            key = tval

        entry = {"prio": _PRIORITY[typ], "lat": lat, "lon": lon, "alt": alt,
                 "fix": fix, "time": tval, "date": current_date}
        existing = epochs.get(key)
        if existing is None:
            epochs[key] = entry
            order.append(key)
        elif entry["prio"] > existing["prio"]:
            entry["date"] = entry["date"] or existing["date"]
            epochs[key] = entry

    samples = []
    for key in order:
        e = epochs[key]
        try:
            alt = float(e["alt"]) if e["alt"] else None
        except (TypeError, ValueError):
            alt = None
        samples.append({
            "seq": len(samples),
            "t": _iso(e["date"], _hms(e["time"])),
            "time": _hms(e["time"]),
            "lat": e["lat"], "lon": e["lon"], "alt": alt,
            "fix": e["fix"], "sats": None, "pdop": None,
        })
    return samples


def extract_track(data: bytes):
    """Ordered, chronological position samples for one capture (UBX preferred)."""
    if ublox_parse.has_ubx(data):
        return _ubx_track(data)
    return _nmea_track(data)


def read_track(path):
    return extract_track(Path(path).read_bytes())
