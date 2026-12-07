#!/usr/bin/env python3

import argparse
import re
from collections import defaultdict

import ublox_parse


def coordinate(value, direction):
    """NMEA koordináta -> decimális fok."""

    if not value or not direction:
        return None

    try:
        n = 2 if direction in ("N", "S") else 3

        degrees = float(value[:n])
        minutes = float(value[n:])

        result = degrees + minutes / 60

        if direction in ("S", "W"):
            result = -result

        return result

    except (ValueError, TypeError):
        return None


def nmea_time(value):
    """NMEA időpont olvasható formára."""

    if not value or len(value) < 6:
        return None

    try:
        return (
            f"{value[:2]}:"
            f"{value[2:4]}:"
            f"{value[4:]}"
        )
    except Exception:
        return None


def parse_sentence(line):
    """NMEA mondat feldarabolása."""

    if not line.startswith("$"):
        return None

    line = line.split("*", 1)[0]

    fields = line.split(",")

    if not fields or len(fields[0]) < 6:
        return None

    talker = fields[0][1:3]
    msg_type = fields[0][-3:]

    return talker, msg_type, fields


def new_record():
    return {
        "date": None,
        "time": None,

        "lat": None,
        "lon": None,
        "alt": None,

        "fix": None,
        "used_count": None,

        "used_ids": set(),
        "satellites": {},

        "gsv_parts": {},
        "visible_count": None,
    }


def process_file(filename):
    """Pick the data source: UBX frames when the capture has them, else NMEA."""
    with open(filename, "rb") as f:
        data = f.read()
    if ublox_parse.has_ubx(data):
        return ublox_parse.ubx_records(data)
    return _process_nmea(filename)


def _process_nmea(filename):

    records = {}

    current_time = None

    # GSV üzenetek gyűjtése talker ID szerint
    gsv_buffer = {}

    def get_record(time):
        if time not in records:
            records[time] = new_record()

        return records[time]

    with open(filename, "rb") as f:

        for raw_line in f:

            # Csak $ karakterrel kezdődő sorokat vizsgálunk.
            # A bináris UBX/CFG adatokat kihagyjuk.
            if not raw_line.startswith(b"$"):
                continue

            line = raw_line.decode(
                "ascii", errors="ignore"
            ).strip()

            parsed = parse_sentence(line)

            if not parsed:
                continue

            talker, msg_type, fields = parsed

            try:

                # ---------------------------------
                # RMC: időpont, dátum, koordináták
                # ---------------------------------

                if msg_type == "RMC":

                    if len(fields) < 10:
                        continue

                    current_time = fields[1]

                    if not current_time:
                        continue

                    rec = get_record(current_time)

                    rec["time"] = nmea_time(current_time)
                    rec["date"] = fields[9]

                    if fields[2] == "A":

                        rec["lat"] = coordinate(
                            fields[3], fields[4]
                        )

                        rec["lon"] = coordinate(
                            fields[5], fields[6]
                        )

                # ---------------------------------
                # GGA: pozíció, fix, műholdszám
                # ---------------------------------

                elif msg_type == "GGA":

                    if len(fields) < 11:
                        continue

                    current_time = fields[1]

                    if not current_time:
                        continue

                    rec = get_record(current_time)

                    rec["time"] = nmea_time(current_time)

                    rec["lat"] = coordinate(
                        fields[2], fields[3]
                    )

                    rec["lon"] = coordinate(
                        fields[4], fields[5]
                    )

                    rec["fix"] = fields[6] or None
                    rec["used_count"] = fields[7] or None
                    rec["alt"] = fields[9] or None

                # ---------------------------------
                # GSA: használt műholdak
                # ---------------------------------

                elif msg_type == "GSA":

                    if current_time is None:
                        continue

                    rec = get_record(current_time)

                    # A 12 műholdazonosító mező
                    for sat_id in fields[3:15]:

                        if sat_id.isdigit():
                            rec["used_ids"].add(sat_id)

                # ---------------------------------
                # GSV: látható műholdak + SNR
                # ---------------------------------

                elif msg_type == "GSV":

                    if current_time is None or len(fields) < 4:
                        continue

                    total_messages = int(fields[1])
                    message_number = int(fields[2])
                    visible_count = int(fields[3] or 0)

                    if total_messages < 1:
                        continue

                    # Új GSV csomag kezdete
                    if message_number == 1:

                        gsv_buffer[talker] = {
                            "expected": total_messages,
                            "parts": {},
                            "visible": visible_count,
                        }

                    if talker not in gsv_buffer:
                        continue

                    buf = gsv_buffer[talker]

                    if buf["expected"] != total_messages:
                        continue

                    # Műholdadatok:
                    # ID, elevation, azimuth, SNR
                    satellites = {}

                    for i in range(4, len(fields) - 3, 4):

                        sat_id = fields[i]
                        snr = fields[i + 3]

                        if not sat_id:
                            continue

                        satellites[sat_id] = (
                            snr if snr else "-"
                        )

                    buf["parts"][message_number] = satellites

                    # Csak teljes GSV csomagot fogadunk el
                    if len(buf["parts"]) == total_messages:

                        rec = get_record(current_time)

                        rec["visible_count"] = buf["visible"]

                        for part_number in sorted(buf["parts"]):

                            rec["satellites"].update(
                                buf["parts"][part_number]
                            )

                        del gsv_buffer[talker]

                # ---------------------------------
                # GLL: tartalék pozícióadat
                # ---------------------------------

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
                            rec["lat"] = coordinate(
                                fields[1], fields[2]
                            )

                        if rec["lon"] is None:
                            rec["lon"] = coordinate(
                                fields[3], fields[4]
                            )

            except (ValueError, IndexError, TypeError):
                # Hibás vagy hiányos NMEA mondat kihagyása
                continue

    return records


def format_satellites(satellites):

    if not satellites:
        return "-"

    return ",".join(
        f"{sat_id}:{snr}"
        for sat_id, snr in sorted(
            satellites.items(),
            key=lambda item: ublox_parse.sat_sort_key(item[0])
        )
    )


def export_txt(records, filename):

    with open(filename, "w", encoding="utf-8") as f:

        f.write(
            "DATE       TIME         LATITUDE"
            "      LONGITUDE      ALT"
            "    FIX USED VISIBLE SATELLITES\n"
        )

        f.write("-" * 115 + "\n")

        for key in sorted(records):

            rec = records[key]

            date = rec["date"] or "--------"
            time = rec["time"] or key

            lat = (
                f"{rec['lat']:.7f}"
                if rec["lat"] is not None else "-"
            )

            lon = (
                f"{rec['lon']:.7f}"
                if rec["lon"] is not None else "-"
            )

            alt = rec["alt"] or "-"
            fix = rec["fix"] or "-"
            used = rec["used_count"] or "-"

            visible = (
                rec["visible_count"]
                if rec["visible_count"] is not None
                else "-"
            )

            satellites = format_satellites(
                rec["satellites"]
            )

            used_ids = ",".join(
                sorted(
                    rec["used_ids"],
                    key=ublox_parse.sat_sort_key
                )
            ) or "-"

            f.write(
                f"{date:10} "
                f"{time!s:12} "
                f"{lat:13} "
                f"{lon:13} "
                f"{alt!s:7} "
                f"{fix!s:3} "
                f"{used!s:4} "
                f"{str(visible):7} "
                f"{satellites}\n"
            )

            if rec["used_ids"]:
                f.write(
                    f"  USED: {used_ids}\n"
                )

            # DOP is only present in UBX captures (NAV-DOP).
            if rec.get("pdop") is not None:
                f.write(
                    f"  DOP:  p={rec['pdop']:.2f} "
                    f"h={rec['hdop']:.2f} v={rec['vdop']:.2f}\n"
                )


def main():

    parser = argparse.ArgumentParser(
        description="u-blox GNSS log summarizer"
    )

    parser.add_argument(
        "input",
        help="Input UBX/NMEA binary log"
    )

    parser.add_argument(
        "-o", "--output",
        help="Output TXT file"
    )

    args = parser.parse_args()

    output = args.output or (
        args.input.rsplit(".", 1)[0] + "_summary.txt"
    )

    records = process_file(args.input)

    export_txt(records, output)

    print(f"Processed epochs: {len(records)}")
    print(f"Output: {output}")


if __name__ == "__main__":
    main()
