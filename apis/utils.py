# apis/utils.py
import os
import json
import shutil
from pathlib import Path
from datetime import datetime
import re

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

def normalize_colname(s):
    return re.sub(r'\s+', ' ', str(s).strip().lower())

def normalize_header_list(headers):
    return [normalize_colname(h) for h in headers]

def headers_match(expected, actual):
    # require that expected columns are present in actual (order not strict)
    exp = [normalize_colname(h) for h in expected]
    act = [normalize_colname(h) for h in actual]
    for e in exp:
        if e not in act:
            return False
    return True

def find_header_index(headers, candidates):
    """Given headers list and candidate names (list), return index of first header that matches any candidate (normalized), or None."""
    norm = [normalize_colname(h) for h in headers]
    for cand in candidates:
        c = normalize_colname(cand)
        for i, nh in enumerate(norm):
            if nh == c or c in nh:
                return i
    return None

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
    import csv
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

def read_config():
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}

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

# Timestamp parsing utilities
from datetime import datetime, timedelta

def parse_gps_datetime(date_str, time_str):
    fmt1 = "%Y/%m/%d %H:%M:%S"
    s = f"{date_str.strip()} {time_str.strip()}"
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
    # some files may include extra commas or fields; keep only the initial datetime-like substring
    # attempt to find substring like '24 Sep 2024 10:32:38.226'
    m = re.search(r'\d{1,2}\s+\w+\s+\d{4}\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?', s)
    if m:
        s2 = m.group(0)
    else:
        s2 = s
    for f in fmts:
        try:
            return datetime.strptime(s2, f)
        except:
            pass
    # fallback: try splitting by comma and parse the first chunk
    if ',' in s:
        s0 = s.split(',')[0]
        for f in fmts:
            try:
                return datetime.strptime(s0, f)
            except:
                pass
    return None

def parse_prox_datetime(local_time_field):
    # PROX sample: 16/12/2024 10:43  OR 16/12/2024 10:43:12
    s = str(local_time_field).strip()
    fmts = ["%d/%m/%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y %H:%M:%S"]
    # remove trailing timezone or milliseconds if present
    for f in fmts:
        try:
            return datetime.strptime(s, f)
        except:
            pass
    # try to extract using regex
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
    import re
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
    return None

def sanitize_datetime_for_filename(dt):
    return dt.strftime("%Y-%m-%dT%H-%M-%S")
