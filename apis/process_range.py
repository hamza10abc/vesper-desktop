# apis/process_range.py
import os
import csv
import threading
import uuid
import wave
from datetime import datetime, timedelta
from apis import utils

# try to import catta_join lazily later; do not fail import if it does not exist
try:
    from apis import catta_join  # might not exist in some installs
except Exception:
    catta_join = None

JOB_STORE = {}

def normalize_time_str(tstr):
    parts = tstr.strip().split(":")
    if len(parts) == 2:
        return f"00:{int(parts[0]):02d}:{int(parts[1]):02d}"
    elif len(parts) == 3:
        h, m, s = parts
        return f"{int(h):02d}:{int(m):02d}:{int(float(s)):02d}"
    else:
        raise ValueError("Invalid time format")

def parse_offset_to_seconds(s):
    if not s or not str(s).strip():
        return 0
    parts = [p for p in str(s).strip().split(":") if p != ""]
    try:
        if len(parts) == 2:
            m = int(parts[0]); sec = int(float(parts[1])); return m*60 + sec
        if len(parts) == 3:
            h = int(parts[0]); m = int(parts[1]); sec = int(float(parts[2])); return h*3600 + m*60 + sec
    except Exception:
        raise ValueError("Bad offset format. Use MM:SS or HH:MM:SS")
    raise ValueError("Bad offset format. Use MM:SS or HH:MM:SS")

def _create_job(payload):
    job_id = str(uuid.uuid4())
    JOB_STORE[job_id] = {
        "status": "queued",
        "progress": 0,
        "messages": [],
        "result": None,
        "error": None,
    }
    return job_id

def start_job(payload):
    job_id = _create_job(payload)
    thread = threading.Thread(target=_run_job, args=(job_id, payload), daemon=True)
    thread.start()
    return {"ok": True, "job_id": job_id}

def get_job_status(job_id):
    j = JOB_STORE.get(job_id)
    if not j:
        return {"ok": False, "reason": "job not found"}
    return {"ok": True, "status": j["status"], "progress": j["progress"], "messages": j["messages"], "result": j["result"], "error": j["error"]}

def _find_audio_in_vespers(vesper_dirs, filename):
    fn_lower = filename.lower()
    matches = []
    for vname, vpath in vesper_dirs:
        aud = os.path.join(vpath, "aud")
        if not os.path.isdir(aud):
            continue
        for f in sorted(os.listdir(aud)):
            if not f: continue
            fl = f.lower()
            if fl == fn_lower or fl.startswith(fn_lower):
                matches.append(os.path.join(aud, f))
    return matches[0] if matches else None

def _wav_duration_seconds(path):
    try:
        with wave.open(path, 'rb') as w:
            frames = w.getnframes()
            rate = w.getframerate()
            return frames / float(rate)
    except Exception:
        return None

def _locate_catta_csv(data_folder):
    # 1. Configured path wins
    p = utils.get_catta_path()
    if p and os.path.exists(p):
        return p

    # 2. Fallback search inside data_folder
    if not data_folder or not os.path.isdir(data_folder):
        return None

    candidates = [os.path.join(data_folder, f) for f in os.listdir(data_folder) if os.path.isfile(os.path.join(data_folder, f))]
    patterns = ['catta', 'catta_tag', 'catta-tag', 'tagging', 'catta_tagging']
    for cand in candidates:
        lower = os.path.basename(cand).lower()
        if any(tok in lower for tok in patterns):
            return cand

    return None


def _run_job(job_id, payload):
    state = JOB_STORE[job_id]
    try:
        state["status"] = "running"
        state["progress"] = 1
        state["messages"].append("Job started")

        fn = (payload.get("filename") or "").strip()
        rel_start = payload.get("relative_start")
        rel_end = payload.get("relative_end")

        sd = payload.get("start_date")
        st = payload.get("start_time")
        ed = payload.get("end_date")
        et = payload.get("end_time")

        # compute absolute start_dt / end_dt either from relative filename mode or from absolute mode
        if fn and rel_start is not None and rel_end is not None:
            try:
                rs_sec = parse_offset_to_seconds(rel_start)
                re_sec = parse_offset_to_seconds(rel_end)
            except Exception as e:
                state["status"] = "error"; state["error"] = f"Bad relative times: {e}"; return
            if rs_sec >= re_sec:
                state["status"] = "error"; state["error"] = "Relative start must be < relative end"; return

            data_folder = utils.get_data_folder()
            if not data_folder:
                state["status"] = "error"; state["error"] = "Data folder not configured. Please select data folder."; return

            vesper_dirs = []
            for name in sorted(os.listdir(data_folder)):
                p = os.path.join(data_folder, name)
                if os.path.isdir(p) and name.lower().startswith("vesper"):
                    vesper_dirs.append((name, p))

            # get timestamp from provided filename (or from the actual matching audio file)
            file_ts = utils.parse_filename_timestamp(fn)
            found_audio = _find_audio_in_vespers(vesper_dirs, fn)
            duration = None
            if found_audio:
                ext = os.path.splitext(found_audio)[1].lower()
                if ext == ".wav":
                    duration = _wav_duration_seconds(found_audio)
            if not file_ts and found_audio:
                file_ts = utils.parse_filename_timestamp(os.path.basename(found_audio))

            if not file_ts:
                state["status"] = "error"
                state["error"] = "Cannot parse timestamp from filename. Ensure filename contains yyyy_mm_dd_hh_mm_ss or similar."
                return

            if duration is not None and re_sec > duration:
                state["status"] = "error"
                state["error"] = f"Relative end exceeds audio duration ({int(duration)}s). File duration validation failed."
                return

            start_dt = file_ts + timedelta(seconds=rs_sec)
            end_dt = file_ts + timedelta(seconds=re_sec)
            state["messages"].append(f"Computed absolute start={start_dt.isoformat()} end={end_dt.isoformat()} from filename timestamp {file_ts.isoformat()}")
        else:
            # absolute-mode fallback
            if not (sd and st and ed and et):
                state["status"] = "error"
                state["error"] = "Missing inputs. Provide filename+relative_start+relative_end OR start_date/start_time/end_date/end_time."
                return
            try:
                st_norm = normalize_time_str(st)
                et_norm = normalize_time_str(et)
            except Exception:
                state["status"] = "error"; state["error"] = "Invalid time format. Use MM:SS or HH:MM:SS"; return
            start_dt = datetime.fromisoformat(f"{sd}T{st_norm}")
            end_dt = datetime.fromisoformat(f"{ed}T{et_norm}")
            data_folder = utils.get_data_folder()
            if not data_folder:
                state["status"] = "error"; state["error"] = "Data folder not configured. Please select data folder."; return
            vesper_dirs = []
            for name in sorted(os.listdir(data_folder)):
                p = os.path.join(data_folder, name)
                if os.path.isdir(p) and name.lower().startswith("vesper"):
                    vesper_dirs.append((name, p))

        # scanning based on start_dt/end_dt (same as earlier behavior)
        gps_rows = []; imu_rows = []; prox_rows = []
        total_vespers = len(vesper_dirs)
        processed = 0

        for v_idx, (vname, vpath) in enumerate(vesper_dirs):
            # GPS
            gps_folder = os.path.join(vpath, "gps")
            if os.path.isdir(gps_folder):
                for fname in sorted(os.listdir(gps_folder)):
                    if not fname.lower().endswith(".csv"): continue
                    fpath = os.path.join(gps_folder, fname)
                    try:
                        with open(fpath, newline='', encoding="utf-8", errors="ignore") as fh:
                            reader = csv.reader(fh)
                            header = next(reader, None)
                            if not header or not utils.headers_match(utils.GPS_HEADERS, header):
                                continue
                            date_idx = utils.find_header_index(header, ["date"])
                            time_idx = utils.find_header_index(header, ["utc","time"])
                            if date_idx is None or time_idx is None:
                                continue
                            for row in reader:
                                try:
                                    dt = utils.parse_gps_datetime(row[date_idx], row[time_idx])
                                    if dt and start_dt <= dt <= end_dt:
                                        gps_rows.append({"row": row, "dt": dt, "tag": vname})
                                except: continue
                    except: continue

            # IMU (±2s)
            imu_folder = os.path.join(vpath, "imu")
            if os.path.isdir(imu_folder):
                for fname in sorted(os.listdir(imu_folder)):
                    if not fname.lower().endswith(".csv"): continue
                    fpath = os.path.join(imu_folder, fname)
                    try:
                        with open(fpath, newline='', encoding="utf-8", errors="ignore") as fh:
                            reader = csv.reader(fh)
                            header = next(reader, None)
                            if not header or not utils.headers_match(utils.IMU_HEADERS, header):
                                continue
                            time_idx = utils.find_header_index(header, ["time"])
                            if time_idx is None: continue
                            imu_start = start_dt - timedelta(seconds=2)
                            imu_end = end_dt + timedelta(seconds=2)
                            for row in reader:
                                try:
                                    dt = utils.parse_imu_datetime(row[time_idx])
                                    if dt and imu_start <= dt <= imu_end:
                                        imu_rows.append({"row": row, "dt": dt, "tag": vname})
                                except: continue
                    except: continue

            # PROX
            prox_folder = os.path.join(vpath, "prox")
            if os.path.isdir(prox_folder):
                for fname in sorted(os.listdir(prox_folder)):
                    if not fname.lower().endswith(".csv"): continue
                    fpath = os.path.join(prox_folder, fname)
                    try:
                        with open(fpath, newline='', encoding="utf-8", errors="ignore") as fh:
                            reader = csv.reader(fh)
                            header = next(reader, None)
                            if not header or not utils.headers_match(utils.PROX_HEADERS, header):
                                continue
                            local_idx = utils.find_header_index(header, ["local time", "local_time", "localtime", "local"])
                            if local_idx is None: continue
                            for row in reader:
                                try:
                                    dt = utils.parse_prox_datetime(row[local_idx])
                                    if dt and start_dt <= dt <= end_dt:
                                        prox_rows.append({"row": row, "dt": dt, "tag": vname})
                                except: continue
                    except: continue

            processed += 1
            state["progress"] = int((processed / max(1, total_vespers)) * 80)

        state["messages"].append(f"Collected GPS={len(gps_rows)} IMU={len(imu_rows)} PROX={len(prox_rows)}")
        state["progress"] = 85

        # write temp CSVs (tag + empty catta_id)
        start_s = utils.sanitize_datetime_for_filename(start_dt)
        end_s = utils.sanitize_datetime_for_filename(end_dt)
        gps_fname = f"gps_{start_s}_{end_s}.csv"
        imu_fname = f"imu_{start_s}_{end_s}.csv"
        prox_fname = f"prox_{start_s}_{end_s}.csv"

        gps_path = utils.write_temp_csv(gps_fname, utils.GPS_HEADERS + ["tag","catta_id"], [list(r["row"])+[r["tag"], ""] for r in gps_rows])
        imu_path = utils.write_temp_csv(imu_fname, utils.IMU_HEADERS + ["tag","catta_id"], [list(r["row"])+[r["tag"], ""] for r in imu_rows])
        prox_path = utils.write_temp_csv(prox_fname, utils.PROX_HEADERS + ["tag","catta_id"], [list(r["row"])+[r["tag"], ""] for r in prox_rows])

        state["progress"] = 90
        state["messages"].append("Wrote temp CSVs.")

        # attempt to locate catta CSV
        catta_csv_path = _locate_catta_csv(utils.get_data_folder())
        # attempt to import catta_join if missing
        global catta_join
        if catta_join is None:
            try:
                from apis import catta_join as _cj
                catta_join = _cj
            except Exception as e:
                state["messages"].append(f"catta_join import failed: {e}")

        if catta_join and catta_csv_path and os.path.exists(catta_csv_path):
            try:
                state["messages"].append(f"Using Catta CSV: {catta_csv_path}")
                catta_join.annotate_with_catta_id(catta_csv_path=catta_csv_path,
                                                  gps_csv_path=gps_path if os.path.exists(gps_path) else None,
                                                  imu_csv_path=imu_path if os.path.exists(imu_path) else None,
                                                  prox_csv_path=prox_path if os.path.exists(prox_path) else None)
                state["messages"].append("Catta IDs attached.")
            except Exception as e:
                state["messages"].append(f"Catta attach failed: {e}")
        else:
            state["messages"].append("Catta CSV not attached or catta_join module missing; skipping catta annotation.")
            if not catta_csv_path:
                state["messages"].append("No catta CSV found. Set 'catta_csv_path' in app_config.json (or place a CSV with 'catta'/'tag' in name inside data folder).")
            if not catta_join:
                state["messages"].append("catta_join module not available in apis/catta_join.py; create it or place it into apis/.")

        state["progress"] = 95

        def build_preview(path, max_rows=200, max_chars=5000):
            try:
                lines = []
                with open(path, "r", encoding="utf-8", errors="ignore") as fh:
                    for i, line in enumerate(fh):
                        if i > max_rows: break
                        lines.append(line.rstrip("\n"))
                        if sum(len(l) for l in lines) > max_chars:
                            break
                return "\n".join(lines)
            except:
                return ""

        result = {
            "audio_match": None,
            "gps": {"temp_path": gps_path, "rows": len(gps_rows), "preview": build_preview(gps_path)},
            "imu": {"temp_path": imu_path, "rows": len(imu_rows), "preview": build_preview(imu_path)},
            "prox": {"temp_path": prox_path, "rows": len(prox_rows), "preview": build_preview(prox_path)},
            "messages": state["messages"]
        }

        # audio match (unchanged)
        if fn:
            matches = []
            for vname, vpath in vesper_dirs:
                aud_folder = os.path.join(vpath, "aud")
                if not os.path.isdir(aud_folder): continue
                for fname_file in sorted(os.listdir(aud_folder)):
                    if not fname_file: continue
                    if fname_file.lower() == fn.lower() or fname_file.lower().startswith(fn.lower()):
                        matches.append(os.path.join(aud_folder, fname_file))
            if matches:
                matched = matches[0]
                result["audio_match"] = {"path": matched, "all_matches": matches}
                fname_base = os.path.basename(matched)
                file_ts = utils.parse_filename_timestamp(fname_base)
                if file_ts:
                    result["audio_match"]["filename_timestamp"] = file_ts.isoformat()

        state["result"] = result
        state["status"] = "done"
        state["progress"] = 100
        state["messages"].append("Job finished")

    except Exception as e:
        state["status"] = "error"
        state["error"] = str(e)
        state["messages"].append(f"Error: {e}")
