# gnssmap — GNSS eredmények térképen

REST API + webes kliens a scgcommander `.bin` eredményfájljainak megjelenítéséhez
OpenStreetMap-en. A pontok időbélyegezve jelennek meg, a régebbiek halványabbak, a
referenciapont pedig jól felismerhető (piros csillag).

A pozíciókat a [positions.py](positions.py) olvassa ki, ami a scgcommander
`ublox_parse` moduljára épül: UBX log esetén a NAV-PVT keretekből, egyébként az
NMEA (GGA/RMC/GLL) mondatokból dolgozik — ugyanúgy, mint a `gnss_summary` és a
`nmea_dir_ref_distances` eszközök.

## Futtatás

Nincs külső függőség (csak a Python stdlib). A kliens a Leafletet CDN-ről tölti,
a térképcsempékhez internet kell.

```bash
python tools/gnssmap/server.py --root tools/scgcommander
```

Alapértelmezés szerint a `../scgcommander` mappát vizsgálja (ott van az `ublox_logs/`),
így a szerver könyvtárából `python server.py` is elég. Más helyre (pl. a sweep-ek
`assets/tsd/.../sweeps` mappáira) a `--root` kapcsolóval mutathatsz:

```bash
python tools/gnssmap/server.py --root .           # az egész repo
python tools/gnssmap/server.py --root /abs/path --host 0.0.0.0 --port 9000
```

Majd nyisd meg: http://127.0.0.1:8777/

## Kliens

- Bal oldalt kiválasztod a mappát és a fájl(oka)t (több is összevethető, mindegyik
  más színnel).
- **Betöltés** → a track pontjai a térképre kerülnek, korban halványulva (legújabb a
  legélénkebb), az egyes pontokra kattintva időbélyeg / táv / fix / műhold / PDOP.
- **Referenciapont**: beírhatod a szél./hossz. mezőkbe, kijelölheted a térképen
  (*Jelölés a térképen* → kattintás), vagy az *Első pont* gombbal az első mintához
  teheted. A távolságok élőben frissülnek, ha mozgatod a referenciát.

## REST API

| Endpoint | Leírás |
|---|---|
| `GET /api/folders` | minden mappa a root alatt, ami tartalmaz `.bin` fájlt |
| `GET /api/files?dir=<rel>` | egy mappa `.bin` fájljai (név, méret, mtime) |
| `GET /api/track?file=<rel>&ref_lat=&ref_lon=&fields=` | egy capture időbélyegzett pozíciói; referenciával minden pont kap `distance_m`-t + távolság-összegzést; a `fields=lat,lon,t` a visszaadott mezőket szűkíti |
| `GET /api/summary?file=<rel>&ref_lat=&ref_lon=` | csak összegzés (darabszám, időtartam, fix-eloszlás, táv-összegzés) |

A `rel` a root-hoz relatív útvonal (a `/api/files` adja vissza az egyes fájlokét).
A root-on kívülre mutató útvonalakat a szerver elutasítja.

### Példák

```bash
curl 'http://127.0.0.1:8777/api/folders'
curl 'http://127.0.0.1:8777/api/files?dir=ublox_logs/combined'
curl 'http://127.0.0.1:8777/api/track?file=ublox_logs/combined/2026-12-07_133537_idle.bin&ref_lat=47.5228&ref_lon=19.06523'
curl 'http://127.0.0.1:8777/api/summary?file=ublox_logs/combined/2026-12-07_133537_idle.bin&ref_lat=47.5228&ref_lon=19.06523'
```
