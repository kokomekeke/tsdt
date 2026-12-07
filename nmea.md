# NMEA mondattípusok – mezők jelentése

## VTG – Course over Ground and Ground Speed

| Mező | Jelentés |
|---|---|
| 1 | VTG mondattípus |
| 2 | Valódi haladási irány (fok) |
| 3 | Valódi irány jelölése (T) |
| 4 | Mágneses haladási irány (fok) |
| 5 | Mágneses irány jelölése (M) |
| 6 | Sebesség csomóban |
| 7 | Sebesség mértékegysége (N = knots) |
| 8 | Sebesség km/h-ban |
| 9 | Sebesség mértékegysége (K = km/h) |
| 10 | Navigációs módjelző |
| 11 | Checksum |

## GGA – Global Positioning System Fix Data

| Mező | Jelentés |
|---|---|
| 1 | GGA mondattípus |
| 2 | UTC idő |
| 3 | Szélesség |
| 4 | Szélesség iránya (N/S) |
| 5 | Hosszúság |
| 6 | Hosszúság iránya (E/W) |
| 7 | Fix minősége |
| 8 | Használt műholdak száma |
| 9 | HDOP |
| 10 | Tengerszint feletti magasság |
| 11 | Magasság mértékegysége (M = méter) |
| 12 | Geoidunduláció |
| 13 | Geoidunduláció mértékegysége (M = méter) |
| 14 | DGPS korrekció kora |
| 15 | DGPS referenciaállomás azonosítója |
| 16 | Checksum |

## GSA – GNSS DOP and Active Satellites

| Mező | Jelentés |
|---|---|
| 1 | GSA mondattípus |
| 2 | Működési mód (A = automatikus, M = manuális) |
| 3 | Fix típusa (1 = nincs fix, 2 = 2D, 3 = 3D) |
| 4–15 | Felhasznált műholdak azonosítói |
| 16 | PDOP |
| 17 | HDOP |
| 18 | VDOP |
| 19 | Checksum |

## GSV – GNSS Satellites in View

| Mező | Jelentés |
|---|---|
| 1 | GSV mondattípus |
| 2 | Üzenetek száma |
| 3 | Aktuális üzenet sorszáma |
| 4 | Összes látható műhold száma |
| 5 | 1. műhold azonosítója |
| 6 | 1. műhold elevációja (fok) |
| 7 | 1. műhold azimutja (fok) |
| 8 | 1. műhold C/N₀ jelszintje (dB-Hz) |
| 9–12 | 2. műhold adatai (azonosító, eleváció, azimut, C/N₀) |
| 13–16 | 3. műhold adatai (azonosító, eleváció, azimut, C/N₀) |
| 17–20 | 4. műhold adatai (azonosító, eleváció, azimut, C/N₀) |
| 21 | Checksum |

## GLL – Geographic Position

| Mező | Jelentés |
|---|---|
| 1 | GLL mondattípus |
| 2 | Szélesség |
| 3 | Szélesség iránya (N/S) |
| 4 | Hosszúság |
| 5 | Hosszúság iránya (E/W) |
| 6 | UTC idő |
| 7 | Adat érvényessége (A = érvényes, V = érvénytelen) |
| 8 | Navigációs módjelző |
| 9 | Checksum |

## RMC – Recommended Minimum Specific GNSS Data

| Mező | Jelentés |
|---|---|
| 1 | RMC mondattípus |
| 2 | UTC idő |
| 3 | Adat érvényessége (A = érvényes, V = érvénytelen) |
| 4 | Szélesség |
| 5 | Szélesség iránya (N/S) |
| 6 | Hosszúság |
| 7 | Hosszúság iránya (E/W) |
| 8 | Sebesség csomóban |
| 9 | Valódi haladási irány (fok) |
| 10 | Dátum (DDMMYY) |
| 11 | Mágneses eltérés |
| 12 | Mágneses eltérés iránya |
| 13 | Navigációs módjelző |
| 14 | Checksum |

## Általános jelölések

| Jelölés | Jelentés |
|---|---|
| GP | GPS talker ID |
| GN | Több GNSS-rendszerből származó adat |
| N | Északi szélesség |
| S | Déli szélesség |
| E | Keleti hosszúság |
| W | Nyugati hosszúság |
| * | Checksum kezdete |
| A | Érvényes navigációs adat |
| V | Érvénytelen navigációs adat |
