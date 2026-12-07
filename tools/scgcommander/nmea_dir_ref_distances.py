#!/usr/bin/env python3
"""
Calculate distances from NMEA positions in every .bin file in a directory
to one reference coordinate. Writes a wide CSV: each input filename is a
column header, and the distance samples (meters) are listed below it.

Supported NMEA sentences: GGA, RMC, GLL.
Input files may contain NMEA text mixed with binary data.

Install:
    pip install numpy

Example:
    python nmea_directory_reference_distances.py ./ublox_logs \
        --ref-lat 47.522800 --ref-lon 19.065230

Optional:
    --output distances_to_reference.csv
    --pattern "*.bin"
"""

import argparse
import csv
import math
import re
import sys
from pathlib import Path

import ublox_parse

EARTH_RADIUS_M = 6_371_000.0

# Match NMEA sentences embedded in a binary log. The checksum is optional
# here; parsing is based on the sentence fields and does not require it.
NMEA_PATTERN = re.compile(
    rb"\$(?:GP|GN|GL|GA|GB|BD|GQ)(?:GGA|RMC|GLL),[^\r\n$]*"
)

# Prefer GGA over RMC over GLL when multiple sentence types describe
# the same measurement epoch.
SENTENCE_PRIORITY = {"GGA": 3, "RMC": 2, "GLL": 1}


def nmea_coordinate_to_decimal(raw_value, hemisphere, latitude):
    """Convert NMEA ddmm.mmmm / dddmm.mmmm to decimal degrees."""
    if not raw_value or hemisphere not in ("N", "S", "E", "W"):
        return None

    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        return None

    degrees = int(value // 100)
    minutes = value - degrees * 100

    if not 0 <= minutes < 60:
        return None

    result = degrees + minutes / 60.0
    if hemisphere in ("S", "W"):
        result = -result

    limit = 90 if latitude else 180
    if abs(result) > limit:
        return None
    return result


def parse_sentence(sentence_bytes):
    """Return (sentence_type, time_key, latitude, longitude) or None."""
    try:
        sentence = sentence_bytes.decode("ascii", errors="ignore").strip()
        if not sentence.startswith("$"):
            return None

        # Strip checksum, if present.
        sentence = sentence.split("*", 1)[0]
        fields = sentence.split(",")
        if not fields:
            return None

        sentence_type = fields[0][-3:]
        if sentence_type not in SENTENCE_PRIORITY:
            return None

        if sentence_type == "GGA":
            # $GxGGA,time,lat,N,lon,E,fix,...
            if len(fields) < 6:
                return None
            time_value = fields[1]
            lat = nmea_coordinate_to_decimal(fields[2], fields[3], True)
            lon = nmea_coordinate_to_decimal(fields[4], fields[5], False)

        elif sentence_type == "RMC":
            # $GxRMC,time,status,lat,N,lon,E,speed,course,date,...
            if len(fields) < 7 or fields[2] != "A":
                return None
            time_value = fields[1]
            lat = nmea_coordinate_to_decimal(fields[3], fields[4], True)
            lon = nmea_coordinate_to_decimal(fields[5], fields[6], False)

        else:  # GLL
            # $GxGLL,lat,N,lon,E,time,status,...
            if len(fields) < 7 or fields[6] not in ("A", "D"):
                return None
            lat = nmea_coordinate_to_decimal(fields[1], fields[2], True)
            lon = nmea_coordinate_to_decimal(fields[3], fields[4], False)
            time_value = fields[5]

        if lat is None or lon is None or not time_value:
            return None

        # Use time-of-day as an epoch key. It avoids counting the same
        # measurement three times when GGA, RMC and GLL are all present.
        try:
            seconds = float(time_value)
            time_key = round(seconds, 2)
        except ValueError:
            time_key = time_value

        return sentence_type, time_key, lat, lon

    except (IndexError, ValueError, UnicodeError):
        return None


def extract_positions(bin_path):
    """
    Extract one position per epoch.
    UBX captures use NAV-PVT positions; otherwise one NMEA position per epoch
    (GGA/RMC/GLL, highest priority kept when they share a time).
    """
    data = bin_path.read_bytes()

    # Prefer UBX NAV-PVT when the capture has UBX frames: higher precision.
    if ublox_parse.has_ubx(data):
        return ublox_parse.ubx_positions(data)

    epochs = {}
    epoch_order = []

    for match in NMEA_PATTERN.finditer(data):
        parsed = parse_sentence(match.group(0))
        if parsed is None:
            continue

        sentence_type, time_key, lat, lon = parsed
        priority = SENTENCE_PRIORITY[sentence_type]

        if time_key not in epochs:
            epochs[time_key] = (priority, lat, lon)
            epoch_order.append(time_key)
        elif priority > epochs[time_key][0]:
            epochs[time_key] = (priority, lat, lon)

    return [
        (epochs[key][1], epochs[key][2])
        for key in epoch_order
    ]


def haversine_distance_m(lat1, lon1, lat2, lon2):
    """Great-circle distance between two decimal-degree coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    a = min(1.0, max(0.0, a))
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def process_directory(directory, ref_lat, ref_lon, pattern, output_path):
    files = sorted(directory.glob(pattern))
    files = [p for p in files if p.is_file()]

    if not files:
        raise FileNotFoundError(
            f"Nem található bemeneti fájl: {directory / pattern}"
        )

    results = {}
    max_samples = 0

    for bin_file in files:
        try:
            positions = extract_positions(bin_file)
            distances = [
                haversine_distance_m(lat, lon, ref_lat, ref_lon)
                for lat, lon in positions
            ]
            results[bin_file.name] = distances
            max_samples = max(max_samples, len(distances))

            if distances:
                print(
                    f"{bin_file.name}: {len(distances)} pozíció, "
                    f"min={min(distances):.2f} m, "
                    f"max={max(distances):.2f} m, "
                    f"átlag={sum(distances) / len(distances):.2f} m"
                )
            else:
                print(f"{bin_file.name}: nem találtam érvényes GGA/RMC/GLL pozíciót")
        except OSError as exc:
            print(f"FIGYELEM: {bin_file.name} nem olvasható: {exc}", file=sys.stderr)
            results[bin_file.name] = []

    # Wide CSV layout: file names are the column headers; each column
    # contains that file's distance samples, one sample per row.
    with output_path.open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(results.keys())

        for row_index in range(max_samples):
            row = []
            for distances in results.values():
                if row_index < len(distances):
                    row.append(f"{distances[row_index]:.3f}")
                else:
                    row.append("")
            writer.writerow(row)

    print()
    print(f"Referencia: latitude={ref_lat:.8f}, longitude={ref_lon:.8f}")
    print(f"Eredményfájl: {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Egy könyvtár összes NMEA-t tartalmazó .bin fájljában "
            "kiszámítja a pozíciók távolságát egy referencia-koordinátától."
        )
    )
    parser.add_argument(
        "directory",
        help="A .bin fájlokat tartalmazó könyvtár"
    )
    parser.add_argument(
        "--ref-lat", type=float, required=True,
        help="Referencia latitude decimális fokban"
    )
    parser.add_argument(
        "--ref-lon", type=float, required=True,
        help="Referencia longitude decimális fokban"
    )
    parser.add_argument(
        "--pattern", default="*.bin",
        help='Bemeneti fájlminta (alapértelmezés: "*.bin")'
    )
    parser.add_argument(
        "-o", "--output",
        help="Kimeneti CSV neve (alapértelmezés: <könyvtár>/distances_to_reference.csv)"
    )
    args = parser.parse_args()

    if not -90 <= args.ref_lat <= 90:
        parser.error("--ref-lat értéke -90 és 90 közé essen.")
    if not -180 <= args.ref_lon <= 180:
        parser.error("--ref-lon értéke -180 és 180 közé essen.")

    directory = Path(args.directory).expanduser()
    if not directory.is_dir():
        parser.error(f"A megadott könyvtár nem létezik: {directory}")

    output_path = (
        Path(args.output).expanduser()
        if args.output
        else directory / "distances_to_reference.csv"
    )

    try:
        process_directory(
            directory, args.ref_lat, args.ref_lon,
            args.pattern, output_path
        )
    except Exception as exc:
        print(f"Hiba: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
