# apis/utils.py
import os
import json
import shutil
import csv
import re
from pathlib import Path
from datetime import datetime, timedelta

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "app_config.json"
TEMP_DIR = BASE_DIR / "temp_exports"

GPS_HEADERS = [
    "Index","Status","Date","UTC","Latitude [DD]","Longitude [DD]","Altitude [m]",
    "Speed [km/H]","Azimuth [DTN]","PDOP","HDOP","VDOP","SVs in Use","SVs in View","SNR Avg [dB]"
]
IMU_HEADERS = [
    "Time","Minute","Second","Milisecond","Acc X [mg]","Acc Y [mg]","Acc Z [mg]",
    "Gyro X [dps]","Gyro Y [dps]","Gyro Z [dps]","Mag X [mGauss]","Mag Y [mGauss]","Mag Z [mGauss]",
    "Temperature [C]","Bar Pressure [hPa]"
]
PROX_HEADERS = [
    "Log Type","Local Time","Remote Time","Local MAC","Remote MAC","Tx Power [dB]",
    "Rssi [dB]","Tx Power Diff [dB]","Estimated Distance [m]"
]

# -------------------------
# Header utilities
# -------------------------
def normalize_colname(s):
    return re.sub(r'\s+', ' ', str(s).strip().lower())

def normalize_header_list(headers):
    return [normalize_colname(h) for h in headers]

def headers_match(expected, actual):
    exp = [normalize_colname(h) for h in expected]
    act = [normalize_colname(h) for h in actual]
    for e in exp:
        if e not in act:
            return False
    return True

def find_header_index(headers, candidates):
    """Return index of first header that matches any candidate (normalized), or None."""
    norm = [normalize_colname(h) for h in headers]
    for cand in candidates:
        c = normalize_colname(cand)
        for i, nh in enumerate(norm):
            if nh == c or c in nh:
                return i
    return None

# -------------------------
# Temp dir helpers
# -------------------------
def ensure_temp_dir():
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    return TEMP_DIR

def clear_temp_dir():
    ensure_temp_dir()
    for p in list(TEMP_DIR.iterdir()):
        try:
            if p.is_file(): p.unlink()
            elif p.is_dir(): shutil.rmtree(p)
        except Exception:
            pass

def list_temp_files():
    ensure_temp_dir()
    return [str(p.name) for p in TEMP_DIR.iterdir()]

def write_temp_csv(fname, header_row, rows_iterable):
    ensure_temp_dir()
    safe_name = "".join(c for c in fname if c.isalnum() or c in "-_.")
    outpath = TEMP_DIR / safe_name
    with open(outpath, "w", newline='', encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header_row)
        for r in rows_iterable:
            writer.writerow(r)
    return str(outpath)

def read_temp_file(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            return {"ok": True, "text": fh.read()}
    except Exception as e:
        return {"ok": False, "reason": str(e)}

def remove_temp_file(path):
    try:
        p = Path(path)
        if p.exists() and p.is_file():
            p.unlink()
            return {"ok": True}
        return {"ok": False, "reason": "not found"}
    except Exception as e:
        return {"ok": False, "reason": str(e)}

# -------------------------
# config
# -------------------------
def read_config():
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}

def set_catta_path(path):
    cfg = read_config()
    cfg["catta_csv"] = path
    write_config(cfg)
    return True

def get_catta_path():
    cfg = read_config()
    return cfg.get("catta_csv")

def write_config(d):
    try:
        CONFIG_PATH.write_text(json.dumps(d, indent=2), encoding="utf-8")
        return True
    except Exception:
        return False

def get_data_folder():
    cfg = read_config()
    return cfg.get("data_folder")

def set_data_folder(path):
    cfg = read_config()
    cfg["data_folder"] = path
    write_config(cfg)

# alias
get_catta_csv_path = get_catta_path

# -------------------------
# Timestamp parsing utilities
# -------------------------
def parse_gps_datetime(date_str, time_str):
    fmt1 = "%Y/%m/%d %H:%M:%S"
    s = f"{str(date_str).strip()} {str(time_str).strip()}"
    try:
        return datetime.strptime(s, fmt1)
    except Exception:
        try:
            return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        except:
            return None

def parse_imu_datetime(time_field):
    # IMU sample: 24 Sep 2024 10:32:38.226
    fmts = ["%d %b %Y %H:%M:%S.%f", "%d %b %Y %H:%M:%S", "%d %B %Y %H:%M:%S.%f", "%d %B %Y %H:%M:%S"]
    s = str(time_field).strip()
    m = re.search(r'\d{1,2}\s+\w+\s+\d{4}\s+\d{1,2}:\d{2}:\d{2}(?:\.\d+)?', s)
    s2 = m.group(0) if m else s
    for f in fmts:
        try:
            return datetime.strptime(s2, f)
        except:
            pass
    if ',' in s:
        s0 = s.split(',')[0]
        for f in fmts:
            try:
                return datetime.strptime(s0, f)
            except:
                pass
    return None

def parse_prox_datetime(local_time_field):
    s = str(local_time_field).strip()
    fmts = ["%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y %H:%M:%S"]
    for f in fmts:
        try:
            return datetime.strptime(s, f)
        except:
            pass
    m = re.search(r'\d{1,2}[\/\-]\d{1,2}[\/\-]\d{4}\s+\d{1,2}:\d{2}(?::\d{2})?', s)
    if m:
        ss = m.group(0)
        for f in fmts:
            try:
                return datetime.strptime(ss, f)
            except:
                pass
    return None

def parse_filename_timestamp(name):
    # handles U2024_09_24_13_12_10_977-..., M2024_09_24_..., E2024-12-22-16-47-29-0927, etc.
    m = re.search(r'(\d{4}_\d{2}_\d{2}_\d{2}_\d{2}_\d{2})', name)
    if m:
        s = m.group(1)
        try:
            return datetime.strptime(s, "%Y_%m_%d_%H_%M_%S")
        except:
            pass
    m2 = re.search(r'(\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2})', name)
    if m2:
        s = m2.group(1)
        try:
            return datetime.strptime(s, "%Y-%m-%d-%H-%M-%S")
        except:
            pass
    m3 = re.search(r'(\d{4}_\d{2}_\d{2}_\d{2}_\d{2}_\d{2}_\d+)', name)
    if m3:
        s = m3.group(1)
        base = "_".join(s.split("_")[:6])
        try:
            return datetime.strptime(base, "%Y_%m_%d_%H_%M_%S")
        except:
            pass
    # fallback: try ISO-ish substrings
    m4 = re.search(r'(\d{4}-\d{2}-\d{2}[_T]?\d{2}[_:-]\d{2}[_:-]\d{2})', name)
    if m4:
        s = m4.group(1).replace('_',' ')
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H-%M-%S"):
            try:
                return datetime.strptime(s, fmt)
            except:
                pass
    return None

def sanitize_datetime_for_filename(dt):
    return dt.strftime("%Y-%m-%dT%H-%M-%S")

# -------------------------
# Catta CSV loader (robust)
# -------------------------
def load_catta_csv(path: str = None):
    """
    Load catta tagging CSV and return parsed intervals.
    Returns: {"ok": True, "entries": [ { "tag": str, "catta_id": str, "start_dt":datetime, "end_dt":datetime }, ... ] }
    If path omitted, reads from config key 'catta_csv_path' (or fallback keys).
    This function attempts many common header names and is tolerant to missing off_year.
    """
    try:
        if not path:
            path = get_catta_path()
        if not path:
            return {"ok": False, "reason": "No catta CSV path configured"}
        p = Path(path)
        if not p.exists():
            return {"ok": False, "reason": f"Catta CSV not found: {path}"}
        with open(p, newline='', encoding='utf-8', errors='ignore') as fh:
            reader = csv.reader(fh)
            rows = list(reader)
        if not rows:
            return {"ok": False, "reason": "Catta CSV empty"}
        header = rows[0]
        # find columns (many possible names)
        col_map = {}
        # needed: tag, catta_id
        col_map['tag'] = find_header_index(header, ['tag', 'vesper', 'vesper tag'])
        col_map['catta_id'] = find_header_index(header, ['catta_id', 'cattaid', 'id'])
        # start components (prefer separate year/month/day/time_on)
        col_map['year'] = find_header_index(header, ['year', 'start_year'])
        col_map['month'] = find_header_index(header, ['month', 'start_month'])
        col_map['day'] = find_header_index(header, ['day', 'start_day'])
        col_map['time_on'] = find_header_index(header, ['time_on', 'time on', 'time_on'])
        # off components
        col_map['off_year'] = find_header_index(header, ['off_year', 'off year'])
        col_map['off_month'] = find_header_index(header, ['off_month', 'off month'])
        col_map['off_day'] = find_header_index(header, ['off_day', 'off day'])
        col_map['off_time'] = find_header_index(header, ['off_time', 'off time', 'off_time'])
        # alternative single start date/time fields
        col_map['start_date'] = find_header_index(header, ['start_date', 'start date', 'date_on', 'date'])
        col_map['off_date'] = find_header_index(header, ['off_date', 'off date', 'end_date', 'end date'])

        entries = []
        for r in rows[1:]:
            try:
                tag = r[col_map['tag']].strip() if col_map['tag'] is not None and col_map['tag'] < len(r) else ""
                catta_id = r[col_map['catta_id']].strip() if col_map['catta_id'] is not None and col_map['catta_id'] < len(r) else ""
                # parse start
                start_dt = None
                end_dt = None
                # method A: year/month/day + time_on
                if col_map['year'] is not None and col_map['month'] is not None and col_map['day'] is not None and col_map['time_on'] is not None:
                    try:
                        y = int(r[col_map['year']])
                        mo = int(r[col_map['month']])
                        d = int(r[col_map['day']])
                        t = r[col_map['time_on']].strip()
                        # time may be MM:SS or HH:MM:SS but time_on is expected HH:MM:SS
                        fmt = "%H:%M:%S" if t.count(':')==2 else ("%H:%M" if t.count(':')==1 else "%H")
                        start_dt = datetime.strptime(f"{y}-{mo:02d}-{d:02d} {t}", f"%Y-%m-%d {fmt}")
                    except Exception:
                        start_dt = None
                    # parse off
                    try:
                        off_y = int(r[col_map['off_year']]) if (col_map['off_year'] is not None and col_map['off_year'] < len(r) and r[col_map['off_year']].strip()) else y
                        off_m = int(r[col_map['off_month']])
                        off_d = int(r[col_map['off_day']])
                        off_t = r[col_map['off_time']].strip()
                        fmt2 = "%H:%M:%S" if off_t.count(':')==2 else ("%H:%M" if off_t.count(':')==1 else "%H")
                        end_dt = datetime.strptime(f"{off_y}-{off_m:02d}-{off_d:02d} {off_t}", f"%Y-%m-%d {fmt2}")
                    except Exception:
                        end_dt = None
                # method B: start_date + time_on
                if not start_dt and col_map['start_date'] is not None and col_map['time_on'] is not None:
                    try:
                        sd = r[col_map['start_date']].strip()
                        t = r[col_map['time_on']].strip()
                        # try a couple of common date formats
                        for df in ("%Y/%m/%d", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y.%m.%d"):
                            try:
                                d0 = datetime.strptime(sd, df)
                                fmt = "%H:%M:%S" if t.count(':')==2 else ("%H:%M" if t.count(':')==1 else "%H")
                                start_dt = datetime.strptime(f"{d0.strftime('%Y-%m-%d')} {t}", f"%Y-%m-%d {fmt}")
                                break
                            except:
                                pass
                    except:
                        start_dt = None
                    # off date/time fallback
                    if col_map['off_date'] is not None and col_map['off_time'] is not None:
                        try:
                            od = r[col_map['off_date']].strip(); ot = r[col_map['off_time']].strip()
                            for df in ("%Y/%m/%d", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y.%m.%d"):
                                try:
                                    d1 = datetime.strptime(od, df)
                                    fmt2 = "%H:%M:%S" if ot.count(':')==2 else ("%H:%M" if ot.count(':')==1 else "%H")
                                    end_dt = datetime.strptime(f"{d1.strftime('%Y-%m-%d')} {ot}", f"%Y-%m-%d {fmt2}")
                                    break
                                except:
                                    pass
                        except:
                            end_dt = None

                # method C: attempt to find a combined start timestamp in any field (fallback)
                if not start_dt:
                    # try to find ISO-like or dd MMM YYYY patterns in the whole row
                    flat = " ".join(r)
                    m = re.search(r'\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}', flat)
                    if m:
                        try:
                            start_dt = datetime.strptime(m.group(0), "%Y-%m-%d %H:%M:%S")
                        except:
                            start_dt = None

                # final fallback: set start and end to None (entry ignored)
                if not start_dt:
                    # skip this row quietly — can't determine interval
                    continue

                # if end_dt missing, set end_dt = start_dt (point-in-time)
                if not end_dt:
                    end_dt = start_dt

                entries.append({
                    "tag": (tag or "").strip(),
                    "catta_id": (catta_id or "").strip(),
                    "start_dt": start_dt,
                    "end_dt": end_dt
                })
            except Exception:
                # ignore bad rows but continue
                continue

        return {"ok": True, "entries": entries}
    except Exception as e:
        return {"ok": False, "reason": str(e)}
