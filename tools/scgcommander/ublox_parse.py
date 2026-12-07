#!/usr/bin/env python3
"""Shared UBX parsing for the log tools.

A raw u-blox capture may hold UBX binary frames (NAV-PVT, NAV-SAT, NAV-STATUS, NAV-DOP,
RXM-RAWX, RXM-SFRBX) next to NMEA text and anything else the receiver sent. These helpers
find and decode the UBX navigation frames and build per-epoch records in the same shape the
NMEA tools use, so a script can take its data from UBX when the capture has it and fall back
to NMEA otherwise.

RXM frames are recognised (so they do not confuse the scanner) but not decoded here; they
carry raw measurements the summaries do not use.
"""

from __future__ import annotations

import struct

UBX_SYNC = b"\xb5\x62"

# (class, id) of the messages the client enables and these tools understand.
NAV_PVT = (0x01, 0x07)
NAV_STATUS = (0x01, 0x03)
NAV_DOP = (0x01, 0x04)
NAV_SAT = (0x01, 0x35)
RXM_RAWX = (0x02, 0x15)
RXM_SFRBX = (0x02, 0x13)

# gnssId -> a single letter, matching common u-center notation.
_GNSS_LETTER = {0: "G", 1: "S", 2: "E", 3: "B", 4: "I", 5: "Q", 6: "R", 7: "N"}

_FIX_TYPE = {
    0: "no", 1: "DR", 2: "2D", 3: "3D", 4: "GNSS+DR", 5: "time",
}


def _checksum(body: bytes):
    ck_a = 0
    ck_b = 0
    for byte in body:
        ck_a = (ck_a + byte) & 0xFF
        ck_b = (ck_b + ck_a) & 0xFF
    return ck_a, ck_b


def iter_frames(data: bytes):
    """Yield (msg_class, msg_id, payload) for every checksum-valid UBX frame in data."""
    i = 0
    n = len(data)
    while True:
        start = data.find(UBX_SYNC, i)
        if start < 0 or start + 6 > n:
            return
        msg_class = data[start + 2]
        msg_id = data[start + 3]
        length = data[start + 4] | (data[start + 5] << 8)
        end = start + 6 + length + 2
        if end > n:
            # truncated tail; stop scanning (a later sync may still parse, so advance by 1)
            i = start + 2
            continue
        body = data[start + 2:start + 6 + length]
        ck_a, ck_b = _checksum(body)
        if data[start + 6 + length] == ck_a and data[start + 7 + length] == ck_b:
            yield msg_class, msg_id, data[start + 6:start + 6 + length]
            i = end
        else:
            i = start + 2


def has_ubx(data: bytes):
    """True when the capture holds at least one valid UBX navigation frame."""
    wanted = {NAV_PVT, NAV_STATUS, NAV_DOP, NAV_SAT}
    for cls, mid, _ in iter_frames(data):
        if (cls, mid) in wanted:
            return True
    return False


def sat_sort_key(sat_id):
    """Sort key for a 'G12' style id: by constellation letter, then number."""
    text = str(sat_id)
    letter = text[:1] if text[:1].isalpha() else ""
    digits = text[1:] if letter else text
    try:
        number = int(digits)
    except ValueError:
        number = 0
    return (letter, number)


def _parse_nav_pvt(payload):
    if len(payload) < 92:
        return None
    (itow,) = struct.unpack_from("<I", payload, 0)
    year, month, day, hour, minute, sec = struct.unpack_from("<HBBBBB", payload, 4)
    fix_type = payload[20]
    num_sv = payload[23]
    lon, lat, _height, h_msl = struct.unpack_from("<iiii", payload, 24)
    return {
        "itow": itow,
        "date": f"{day:02d}{month:02d}{year % 100:02d}",
        "time": f"{hour:02d}:{minute:02d}:{sec:02d}",
        "lat": lat * 1e-7,
        "lon": lon * 1e-7,
        "alt": h_msl / 1000.0,
        "fix": _FIX_TYPE.get(fix_type, str(fix_type)),
        "used_count": num_sv,
    }


def _parse_nav_status(payload):
    if len(payload) < 6:
        return None
    (itow,) = struct.unpack_from("<I", payload, 0)
    return {"itow": itow, "fix": _FIX_TYPE.get(payload[4], str(payload[4]))}


def _parse_nav_dop(payload):
    if len(payload) < 18:
        return None
    itow, g, p, t, v, h, n, e = struct.unpack_from("<IHHHHHHH", payload, 0)
    return {
        "itow": itow,
        "pdop": p / 100.0, "hdop": h / 100.0, "vdop": v / 100.0, "gdop": g / 100.0,
    }


def _parse_nav_sat(payload):
    if len(payload) < 8:
        return None
    itow, _version, num_svs = struct.unpack_from("<IBB", payload, 0)
    sats = {}
    used = set()
    for k in range(num_svs):
        off = 8 + k * 12
        if off + 12 > len(payload):
            break
        gnss_id, sv_id, cno, _elev = struct.unpack_from("<BBBb", payload, off)
        (flags,) = struct.unpack_from("<I", payload, off + 8)
        sid = f"{_GNSS_LETTER.get(gnss_id, str(gnss_id))}{sv_id}"
        sats[sid] = str(cno)
        if flags & 0x08:  # svUsed
            used.add(sid)
    return {"itow": itow, "satellites": sats, "used_ids": used, "visible_count": len(sats)}


def _blank_record():
    return {
        "date": None, "time": None, "lat": None, "lon": None, "alt": None,
        "fix": None, "used_count": None, "used_ids": set(), "satellites": {},
        "visible_count": None, "pdop": None, "hdop": None, "vdop": None,
    }


def ubx_records(data: bytes):
    """Build per-epoch records (keyed by iTOW) from the UBX frames in data.

    The record fields match the NMEA tools' records (date, time, lat, lon, alt, fix,
    used_count, used_ids, satellites, visible_count) and add pdop/hdop/vdop. Epochs are
    grouped by the iTOW every NAV message carries.
    """
    records = {}

    def record(itow):
        if itow not in records:
            records[itow] = _blank_record()
        return records[itow]

    for cls, mid, payload in iter_frames(data):
        key = (cls, mid)
        if key == NAV_PVT:
            pvt = _parse_nav_pvt(payload)
            if pvt:
                rec = record(pvt["itow"])
                for field in ("date", "time", "lat", "lon", "alt", "fix", "used_count"):
                    rec[field] = pvt[field]
        elif key == NAV_STATUS:
            st = _parse_nav_status(payload)
            if st and record(st["itow"])["fix"] is None:
                record(st["itow"])["fix"] = st["fix"]
        elif key == NAV_DOP:
            dop = _parse_nav_dop(payload)
            if dop:
                rec = record(dop["itow"])
                rec["pdop"], rec["hdop"], rec["vdop"] = dop["pdop"], dop["hdop"], dop["vdop"]
        elif key == NAV_SAT:
            sat = _parse_nav_sat(payload)
            if sat:
                rec = record(sat["itow"])
                rec["satellites"].update(sat["satellites"])
                rec["used_ids"].update(sat["used_ids"])
                rec["visible_count"] = sat["visible_count"]

    return records


def ubx_positions(data: bytes):
    """Return [(lat, lon), ...] from NAV-PVT frames that report a position fix."""
    positions = []
    for cls, mid, payload in iter_frames(data):
        if (cls, mid) != NAV_PVT:
            continue
        pvt = _parse_nav_pvt(payload)
        if pvt and pvt["fix"] not in ("no",) and pvt["lat"] is not None:
            positions.append((pvt["lat"], pvt["lon"]))
    return positions
