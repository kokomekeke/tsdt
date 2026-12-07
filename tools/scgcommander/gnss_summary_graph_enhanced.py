#!/usr/bin/env python3
"""
u-blox GNSS log export tool

Reads a UBX/NMEA binary log, extracts NMEA RMC/GGA/GSA/GSV/GLL sentences,
and exports:
  * CSV: one row per GNSS epoch
  * XLSX (optional): data sheets plus useful charts

Usage:
    python gnss_export.py input.ubx
    python gnss_export.py input.ubx -o track.csv
    python gnss_export.py input.ubx --xlsx track.xlsx
    python gnss_export.py input.ubx --csv track.csv --xlsx track.xlsx

Excel export requires: pip install openpyxl
"""

import argparse
import csv
import math
from datetime import datetime
from pathlib import Path

import ublox_parse


def coordinate(value, direction):
    """Convert NMEA degrees/minutes to decimal degrees."""
    if not value or not direction:
        return None
    try:
        n = 2 if direction in ("N", "S") else 3
        degrees = float(value[:n])
        minutes = float(value[n:])
        result = degrees + minutes / 60
        return -result if direction in ("S", "W") else result
    except (ValueError, TypeError):
        return None


def nmea_time(value):
    """Convert hhmmss[.sss] to HH:MM:SS[.sss]."""
    if not value or len(value) < 6:
        return None
    return f"{value[:2]}:{value[2:4]}:{value[4:]}"


def parse_sentence(line):
    if not line.startswith("$"):
        return None
    line = line.split("*", 1)[0]
    fields = line.split(",")
    if not fields or len(fields[0]) < 6:
        return None
    return fields[0][1:3], fields[0][-3:], fields


def new_record():
    return {
        "date": None, "time": None, "lat": None, "lon": None, "alt": None,
        "fix": None, "used_count": None, "used_ids": set(),
        "satellites": {}, "visible_count": None,
    }


def process_file(filename):
    with open(filename, "rb") as f:
        data = f.read()
    if ublox_parse.has_ubx(data):
        return ublox_parse.ubx_records(data)
    return _process_nmea(filename)


def _process_nmea(filename):
    records = {}
    current_time = None
    gsv_buffer = {}

    def get_record(time_key):
        if time_key not in records:
            records[time_key] = new_record()
        return records[time_key]

    with open(filename, "rb") as f:
        for raw_line in f:
            if not raw_line.startswith(b"$"):
                continue
            line = raw_line.decode("ascii", errors="ignore").strip()
            parsed = parse_sentence(line)
            if not parsed:
                continue
            talker, msg_type, fields = parsed

            try:
                if msg_type == "RMC":
                    if len(fields) < 10:
                        continue
                    current_time = fields[1]
                    if not current_time:
                        continue
                    rec = get_record(current_time)
                    rec["time"] = nmea_time(current_time)
                    rec["date"] = fields[9] or None
                    if fields[2] == "A":
                        rec["lat"] = coordinate(fields[3], fields[4])
                        rec["lon"] = coordinate(fields[5], fields[6])

                elif msg_type == "GGA":
                    if len(fields) < 11:
                        continue
                    current_time = fields[1]
                    if not current_time:
                        continue
                    rec = get_record(current_time)
                    rec["time"] = nmea_time(current_time)
                    rec["lat"] = coordinate(fields[2], fields[3])
                    rec["lon"] = coordinate(fields[4], fields[5])
                    rec["fix"] = fields[6] or None
                    rec["used_count"] = fields[7] or None
                    rec["alt"] = fields[9] or None

                elif msg_type == "GSA":
                    if current_time is None:
                        continue
                    rec = get_record(current_time)
                    for sat_id in fields[3:15]:
                        if sat_id.isdigit():
                            rec["used_ids"].add(sat_id)

                elif msg_type == "GSV":
                    if current_time is None or len(fields) < 4:
                        continue
                    total_messages = int(fields[1])
                    message_number = int(fields[2])
                    visible_count = int(fields[3] or 0)
                    if total_messages < 1:
                        continue
                    if message_number == 1:
                        gsv_buffer[talker] = {
                            "expected": total_messages, "parts": {},
                            "visible": visible_count,
                        }
                    if talker not in gsv_buffer:
                        continue
                    buf = gsv_buffer[talker]
                    if buf["expected"] != total_messages:
                        continue
                    satellites = {}
                    for i in range(4, len(fields) - 3, 4):
                        sat_id = fields[i]
                        snr = fields[i + 3]
                        if sat_id:
                            satellites[sat_id] = snr if snr else None
                    buf["parts"][message_number] = satellites
                    if len(buf["parts"]) == total_messages:
                        rec = get_record(current_time)
                        rec["visible_count"] = buf["visible"]
                        for part_number in sorted(buf["parts"]):
                            rec["satellites"].update(buf["parts"][part_number])
                        del gsv_buffer[talker]

                elif msg_type == "GLL":
                    if len(fields) < 7:
                        continue
                    current_time = fields[5]
                    if not current_time:
                        continue
                    rec = get_record(current_time)
                    rec["time"] = nmea_time(current_time)
                    if fields[6] in ("A", "D"):
                        if rec["lat"] is None:
                            rec["lat"] = coordinate(fields[1], fields[2])
                        if rec["lon"] is None:
                            rec["lon"] = coordinate(fields[3], fields[4])

            except (ValueError, IndexError, TypeError):
                continue

    return records


def _seconds_of_day(value):
    """Convert NMEA hhmmss[.sss] or HH:MM:SS[.sss] to seconds since midnight."""
    if not value:
        return None
    try:
        text = str(value).strip()
        if ":" in text:
            hh, mm, ss = text.split(":")
        else:
            hh, mm, ss = text[:2], text[2:4], text[4:]
        return int(hh) * 3600 + int(mm) * 60 + float(ss)
    except (ValueError, TypeError):
        return None


def _haversine_m(lat1, lon1, lat2, lon2):
    """Great-circle distance between two WGS84 positions, in metres."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    radius_m = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * radius_m * math.asin(math.sqrt(min(1.0, max(0.0, a))))


def rows_for_export(records):
    rows = []
    previous_seconds = None
    previous_lat = None
    previous_lon = None
    cumulative_distance = 0.0
    snr_window = []

    for key in sorted(records):
        rec = records[key]
        sats = rec["satellites"]
        used_ids = sorted(rec["used_ids"], key=ublox_parse.sat_sort_key)
        snr_values = []
        for value in sats.values():
            try:
                snr_values.append(float(value))
            except (TypeError, ValueError):
                pass

        mean_snr = (
            sum(snr_values) / len(snr_values) if snr_values else None
        )

        time_text = rec["time"] or (nmea_time(key) if isinstance(key, str) else None) or str(key)
        current_seconds = _seconds_of_day(time_text)

        # Time difference; handle a recording crossing midnight.
        delta_time = None
        if current_seconds is not None and previous_seconds is not None:
            delta_time = current_seconds - previous_seconds
            if delta_time < 0:
                delta_time += 86400

        lat = rec["lat"]
        lon = rec["lon"]
        distance = _haversine_m(previous_lat, previous_lon, lat, lon)
        if distance is not None:
            cumulative_distance += distance

        speed = (
            distance / delta_time * 3.6
            if distance is not None and delta_time is not None and delta_time > 0
            else None
        )

        altitude = _as_number(rec["alt"])
        # Previous exported row's altitude/SNR are used for point-to-point deltas.
        previous_altitude = rows[-1]["altitude_m"] if rows else None
        previous_mean_snr = rows[-1]["mean_snr_dbhz"] if rows else None

        altitude_delta = (
            altitude - previous_altitude
            if altitude is not None and previous_altitude is not None
            else None
        )
        snr_delta = (
            mean_snr - previous_mean_snr
            if mean_snr is not None and previous_mean_snr is not None
            else None
        )

        if mean_snr is not None:
            snr_window.append(mean_snr)
            snr_window = snr_window[-5:]
        rolling_snr = (
            sum(snr_window) / len(snr_window) if snr_window else None
        )

        rows.append({
            "date": rec["date"] or "",
            "time": time_text,
            "latitude": lat,
            "longitude": lon,
            "altitude_m": altitude,
            "fix_quality": rec["fix"] or "",
            "satellites_used": _as_number(rec["used_count"]),
            "satellites_visible": rec["visible_count"],
            "used_satellite_ids": ",".join(used_ids),
            "satellite_snr": "; ".join(
                f"{sat_id}:{snr if snr is not None else '-'}"
                for sat_id, snr in sorted(
                    sats.items(), key=lambda item: ublox_parse.sat_sort_key(item[0])
                )
            ),
            "mean_snr_dbhz": mean_snr,
            "delta_time_s": delta_time,
            "distance_m": distance,
            "speed_kmh": speed,
            "altitude_delta_m": altitude_delta,
            "snr_delta_dbhz": snr_delta,
            "cumulative_distance_m": cumulative_distance,
            "mean_snr_5_epoch_dbhz": rolling_snr,
            # DOP is present only in UBX captures (NAV-DOP).
            "pdop": rec.get("pdop"),
            "hdop": rec.get("hdop"),
            "vdop": rec.get("vdop"),
        })

        if current_seconds is not None:
            previous_seconds = current_seconds
        previous_lat, previous_lon = lat, lon

    return rows


def _as_number(value):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def export_csv(rows, filename):
    fieldnames = [
        "date", "time", "latitude", "longitude", "altitude_m",
        "fix_quality", "satellites_used", "satellites_visible",
        "used_satellite_ids", "satellite_snr", "mean_snr_dbhz",
        "delta_time_s", "distance_m", "speed_kmh", "altitude_delta_m",
        "snr_delta_dbhz", "cumulative_distance_m", "mean_snr_5_epoch_dbhz",
        "pdop", "hdop", "vdop",
    ]
    with open(filename, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=",")
        writer.writeheader()
        writer.writerows(rows)


def export_excel(rows, filename):
    try:
        from openpyxl import Workbook
        from openpyxl.chart import LineChart, ScatterChart, Reference, Series
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise SystemExit(
            "Excel exporthez telepítsd: pip install openpyxl"
        ) from exc

    wb = Workbook()
    ws = wb.active
    ws.title = "GNSS adatok"

    headers = [
        "Dátum", "Idő", "Szélesség", "Hosszúság", "Magasság (m)",
        "Fix minőség", "Használt műholdak", "Látható műholdak",
        "Használt műhold ID-k", "Műhold SNR (ID:dBHz)",
        "Átlagos SNR (dBHz)", "Eltelt idő (s)", "Távolság (m)",
        "Sebesség (km/h)", "Magasságváltozás (m)", "SNR változás (dBHz)",
        "Összes távolság (m)", "5 epoch átlag SNR (dBHz)",
        "PDOP", "HDOP", "VDOP",
    ]
    ws.append(headers)
    for r in rows:
        ws.append([
            r["date"], r["time"], r["latitude"], r["longitude"],
            r["altitude_m"], r["fix_quality"], r["satellites_used"],
            r["satellites_visible"], r["used_satellite_ids"],
            r["satellite_snr"], r["mean_snr_dbhz"],
            r["delta_time_s"], r["distance_m"], r["speed_kmh"],
            r["altitude_delta_m"], r["snr_delta_dbhz"],
            r["cumulative_distance_m"], r["mean_snr_5_epoch_dbhz"],
            r["pdop"], r["hdop"], r["vdop"],
        ])

    header_fill = PatternFill("solid", fgColor="1F4E78")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for col in ws.columns:
        letter = get_column_letter(col[0].column)
        max_len = max(len(str(c.value or "")) for c in col[:200])
        ws.column_dimensions[letter].width = min(max(max_len + 2, 12), 34)

    # Charts are placed on a separate dashboard sheet.
    dash = wb.create_sheet("Grafikonok")
    dash["A1"] = "GNSS napló – grafikonok"
    dash["A1"].font = Font(size=16, bold=True)

    if len(rows) >= 2:
        max_row = ws.max_row

        def add_line_chart(title, y_col, anchor, y_title):
            chart = LineChart()
            chart.title = title
            chart.style = 13
            chart.y_axis.title = y_title
            chart.x_axis.title = "Minta sorszáma"
            data = Reference(ws, min_col=y_col, min_row=1, max_row=max_row)
            cats = Reference(ws, min_col=2, min_row=2, max_row=max_row)
            chart.add_data(data, titles_from_data=True)
            chart.set_categories(cats)
            chart.height = 8
            chart.width = 16
            dash.add_chart(chart, anchor)

        add_line_chart("Magasság időbeli változása", 5, "A3", "Magasság (m)")
        add_line_chart("Használt műholdak száma", 7, "J3", "Darab")
        add_line_chart("Látható műholdak száma", 8, "A20", "Darab")
        add_line_chart("Átlagos műhold-jelszint", 11, "J20", "SNR (dBHz)")
        add_line_chart("Sebesség időbeli változása", 14, "S20", "Sebesség (km/h)")
        add_line_chart("Összesített megtett távolság", 17, "A37", "Távolság (m)")
        add_line_chart("5 epoch átlagolt SNR", 18, "J37", "SNR (dBHz)")

        # GNSS track: longitude vs latitude.
        track = ScatterChart()
        track.title = "GPS útvonal"
        track.style = 13
        track.x_axis.title = "Hosszúság"
        track.y_axis.title = "Szélesség"
        xvalues = Reference(ws, min_col=4, min_row=2, max_row=max_row)
        yvalues = Reference(ws, min_col=3, min_row=2, max_row=max_row)
        track.series.append(Series(yvalues, xvalues, title="Pozíció"))
        track.height = 9
        track.width = 16
        dash.add_chart(track, "S3")
    else:
        dash["A3"] = "Legalább két érvényes epoch szükséges a grafikonokhoz."

    wb.save(filename)


def main():
    parser = argparse.ArgumentParser(
        description="u-blox GNSS log CSV és Excel exportáló"
    )
    parser.add_argument("input", help="Bemeneti UBX/NMEA bináris napló")
    parser.add_argument("-o", "--output", help="CSV kimeneti fájl")
    parser.add_argument("--csv", dest="csv_file", help="CSV kimeneti fájl")
    parser.add_argument("--xlsx", help="Excel kimeneti fájl grafikonokkal")
    args = parser.parse_args()

    source = Path(args.input)
    csv_path = Path(args.csv_file or args.output) if (args.csv_file or args.output) else source.with_suffix(".csv")
    xlsx_path = Path(args.xlsx) if args.xlsx else source.with_suffix(".xlsx")

    records = process_file(source)
    rows = rows_for_export(records)
    export_csv(rows, csv_path)
    print(f"Feldolgozott epochok: {len(rows)}")
    print(f"CSV elkészült: {csv_path}")

    if args.xlsx:
        export_excel(rows, xlsx_path)
        print(f"Excel grafikonokkal elkészült: {xlsx_path}")
    elif rows:
        # By default create the Excel workbook as well, if openpyxl is installed.
        try:
            export_excel(rows, xlsx_path)
            print(f"Excel grafikonokkal elkészült: {xlsx_path}")
        except SystemExit as exc:
            print(f"Excel export kihagyva: {exc}")


if __name__ == "__main__":
    main()
