import csv
import math
import struct
from pathlib import Path
from typing import Any, Dict, List, Tuple


def compute_composite_run_pf(
    avg_pf: float,
    d_pf: float,
    t_pf: float,
    hr_pf: float,
) -> float:
    """
    Approximates an overall Run Park Factor from OOTP's four primary hitting
    park factors (AVG, 2B, 3B, HR) using linear wOBA-contribution weights.
    """
    pf = 0.55 * avg_pf + 0.18 * d_pf + 0.03 * t_pf + 0.24 * hr_pf
    return round(max(0.75, min(1.35, pf)), 4)


def _decode_park_name(raw_bytes: bytes) -> str:
    try:
        name = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        try:
            name = raw_bytes.decode("cp1252")
        except UnicodeDecodeError:
            return ""
    name = name.strip()
    if not name or any(ord(c) < 32 for c in name):
        return ""
    return name


def parse_parks_dat(path: Path) -> List[Dict[str, Any]]:
    """
    Parses OOTP's uncompressed binary `parks.dat` file to extract ballpark names
    and their 8 configured park factors:
      (avg, avg_l, avg_r, d, t, hr, hr_r, hr_l).

    Verified layout (OOTP 27):
      - Header starts with b'\\x00OOTP' and contains b'parks.dat'
      - For each park record, immediately preceding the uint32-length-prefixed
        park name at offset `i`:
          [i - 144 .. i - 80] : 8 little-endian float64 park factors
          [i -  28 .. i     ] : 7 pairs of (int16 distance, int16 wall_height)
    """
    if not path.exists():
        return []
    try:
        raw = path.read_bytes()
    except OSError:
        return []

    if len(raw) < 200 or raw[:5] != b"\x00OOTP" or b"parks.dat" not in raw[:64]:
        return []

    n = len(raw)
    parks_by_name: Dict[str, Dict[str, Any]] = {}
    i = 144
    while i < n - 8:
        nlen = struct.unpack_from("<I", raw, i)[0]
        if 2 <= nlen <= 120 and i + 4 + nlen <= n:
            dh = struct.unpack_from("<14h", raw, i - 28)
            if all(200 <= dh[k] <= 550 and 0 <= dh[k + 1] <= 100 for k in range(0, 14, 2)):
                pfs = struct.unpack_from("<8d", raw, i - 144)
                if all(math.isfinite(v) and 0.25 <= v <= 2.5 for v in pfs):
                    name = _decode_park_name(raw[i + 4 : i + 4 + nlen])
                    if name:
                        avg_pf, avg_l, avg_r, d_pf, t_pf, hr_pf, hr_r, hr_l = pfs
                        parks_by_name[name] = {
                            "park_id": None,
                            "park_name": name,
                            "avg_pf": round(avg_pf, 4),
                            "avg_l_pf": round(avg_l, 4),
                            "avg_r_pf": round(avg_r, 4),
                            "d_pf": round(d_pf, 4),
                            "t_pf": round(t_pf, 4),
                            "hr_pf": round(hr_pf, 4),
                            "hr_r_pf": round(hr_r, 4),
                            "hr_l_pf": round(hr_l, 4),
                            "run_pf": compute_composite_run_pf(avg_pf, d_pf, t_pf, hr_pf),
                        }
                        i += 4 + nlen
                        continue
        i += 1

    return list(parks_by_name.values())


def parse_parks_csv(path: Path) -> List[Dict[str, Any]]:
    """
    Fallback parser for OOTP's optional `import_export/csv/parks.csv`.
    """
    if not path.exists():
        return []
    parks: List[Dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                name = (row.get("name") or "").strip()
                if not name:
                    continue
                try:
                    avg_pf = float(row.get("avg") or 1.0)
                    avg_l = float(row.get("avg_l") or avg_pf)
                    avg_r = float(row.get("avg_r") or avg_pf)
                    d_pf = float(row.get("d") or 1.0)
                    t_pf = float(row.get("t") or 1.0)
                    hr_pf = float(row.get("hr") or 1.0)
                    hr_r = float(row.get("hr_r") or hr_pf)
                    hr_l = float(row.get("hr_l") or hr_pf)
                    pid = int(row["park_id"]) if (row.get("park_id") or "").isdigit() else None
                except (ValueError, TypeError):
                    continue
                parks.append(
                    {
                        "park_id": pid,
                        "park_name": name,
                        "avg_pf": round(avg_pf, 4),
                        "avg_l_pf": round(avg_l, 4),
                        "avg_r_pf": round(avg_r, 4),
                        "d_pf": round(d_pf, 4),
                        "t_pf": round(t_pf, 4),
                        "hr_pf": round(hr_pf, 4),
                        "hr_r_pf": round(hr_r, 4),
                        "hr_l_pf": round(hr_l, 4),
                        "run_pf": compute_composite_run_pf(avg_pf, d_pf, t_pf, hr_pf),
                    }
                )
    except OSError:
        return []
    return parks


def load_save_park_factors(save_path: Path) -> Tuple[List[Dict[str, Any]], str]:
    """
    Loads configured park factors directly from an OOTP save folder.
    Prefers `parks.dat` (always present from Day 0) and falls back to
    `import_export/csv/parks.csv` if available.
    """
    parks = parse_parks_dat(save_path / "parks.dat")
    if parks:
        return parks, "parks_dat"
    parks = parse_parks_csv(save_path / "import_export" / "csv" / "parks.csv")
    if parks:
        return parks, "parks_csv"
    return [], "none"
