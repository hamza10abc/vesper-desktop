# apis/process_range.py
import os
import csv
import threading
import uuid
from datetime import datetime, timedelta
from apis import utils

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

def _run_job(job_id, payload):
    state = JOB_STORE[job_id]
    try:
        state["status"] = "running"
        state["progress"] = 1
        state["messages"].append("Job started")
        fn = payload.get("filename","").strip()
        sd = payload.get("start_date")
        st = payload.get("start_time")
        ed = payload.get("end_date")
        et = payload.get("end_time")
        if not (sd and st and ed and et):
            state["status"] = "error"
            state["error"] = "start/end date/time required"
            return

        try:
            st_norm = normalize_time_str(st)
            et_norm = normalize_time_str(et)
        except Exception:
            state["status"] = "error"
            state["error"] = "Invalid time format. Use MM:SS or HH:MM:SS"
            return

        start_dt = datetime.fromisoformat(f"{sd}T{st_norm}")
        end_dt = datetime.fromisoformat(f"{ed}T{et_norm}")
        if start_dt >= end_dt:
            state["status"] = "error"
            state["error"] = "Start must be before End"
            return

        data_folder = utils.get_data_folder()
        if not data_folder:
            state["status"] = "error"
            state["error"] = "Data folder not configured. Please select data folder."
            return

        vesper_dirs = []
        for name in sorted(os.listdir(data_folder)):
            p = os.path.join(data_folder, name)
            if os.path.isdir(p) and name.lower().startswith("vesper"):
                vesper_dirs.append((name, p))
        state["messages"].append(f"Found {len(vesper_dirs)} vesper folders")

        gps_rows = []
        imu_rows = []
        prox_rows = []

        total_vespers = len(vesper_dirs)
        processed = 0

        gps_out_header = utils.GPS_HEADERS + ["tag"]
        imu_out_header = utils.IMU_HEADERS + ["tag"]
        prox_out_header = utils.PROX_HEADERS + ["tag"]

        for v_idx, (vname, vpath) in enumerate(vesper_dirs):
            state["messages"].append(f"Scanning {vname}")
            # GPS (unchanged)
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
                                state["messages"].append(f"Skipped {vname}/gps/{fname} (header mismatch)")
                                continue
                            hdr_map = {normalize_colname:h for h in []}  # not used here
                            # find indices
                            date_idx = utils.find_header_index(header, ["date"])
                            time_idx = utils.find_header_index(header, ["utc","time"])
                            if date_idx is None or time_idx is None:
                                state["messages"].append(f"Skipped {vname}/gps/{fname} (missing date/time cols)")
                                continue
                            for row in reader:
                                try:
                                    date_field = row[date_idx]
                                    time_field = row[time_idx]
                                    dt = utils.parse_gps_datetime(date_field, time_field)
                                    if not dt: continue
                                    if start_dt <= dt <= end_dt:
                                        newrow = list(row) + [vname]
                                        gps_rows.append(newrow)
                                except Exception:
                                    continue
                    except Exception as e:
                        state["messages"].append(f"Error reading {vname}/gps/{fname}: {e}")

            # IMU: expand window by -2s / +2s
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
                                state["messages"].append(f"Skipped {vname}/imu/{fname} (header mismatch)")
                                continue
                            # find time index
                            time_idx = utils.find_header_index(header, ["time"])
                            if time_idx is None:
                                state["messages"].append(f"Skipped {vname}/imu/{fname} (time column not found)")
                                continue
                            # adjust window
                            imu_start = start_dt - timedelta(seconds=2)
                            imu_end = end_dt + timedelta(seconds=2)
                            for row in reader:
                                try:
                                    time_field = row[time_idx]
                                    dt = utils.parse_imu_datetime(time_field)
                                    if not dt: continue
                                    if imu_start <= dt <= imu_end:
                                        newrow = list(row) + [vname]
                                        imu_rows.append(newrow)
                                except Exception:
                                    continue
                    except Exception as e:
                        state["messages"].append(f"Error reading {vname}/imu/{fname}: {e}")

            # PROX: parse local time robustly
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
                                state["messages"].append(f"Skipped {vname}/prox/{fname} (header mismatch)")
                                continue
                            # find local time column from common variants
                            local_idx = utils.find_header_index(header, ["local time", "local_time", "localtime", "local"])
                            if local_idx is None:
                                state["messages"].append(f"Skipped {vname}/prox/{fname} (local time col not found)")
                                continue
                            for row in reader:
                                try:
                                    local_field = row[local_idx]
                                    dt = utils.parse_prox_datetime(local_field)
                                    if not dt: continue
                                    if start_dt <= dt <= end_dt:
                                        newrow = list(row) + [vname]
                                        prox_rows.append(newrow)
                                except Exception:
                                    continue
                    except Exception as e:
                        state["messages"].append(f"Error reading {vname}/prox/{fname}: {e}")

            processed += 1
            state["progress"] = int((processed / max(1, total_vespers)) * 80)

        state["messages"].append(f"Collected GPS rows: {len(gps_rows)}; IMU rows: {len(imu_rows)}; PROX rows: {len(prox_rows)}")
        state["progress"] = 85

        start_s = utils.sanitize_datetime_for_filename(start_dt)
        end_s = utils.sanitize_datetime_for_filename(end_dt)
        gps_fname = f"gps_{start_s}_{end_s}.csv"
        imu_fname = f"imu_{start_s}_{end_s}.csv"
        prox_fname = f"prox_{start_s}_{end_s}.csv"

        gps_path = utils.write_temp_csv(gps_fname, gps_out_header, gps_rows)
        imu_path = utils.write_temp_csv(imu_fname, imu_out_header, imu_rows)
        prox_path = utils.write_temp_csv(prox_fname, prox_out_header, prox_rows)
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
                    offset_start = (start_dt - file_ts).total_seconds()
                    offset_end = (end_dt - file_ts).total_seconds()
                    result["audio_match"]["filename_timestamp"] = file_ts.isoformat()
                    result["audio_match"]["offset_seconds"] = {"start": offset_start, "end": offset_end}
            else:
                result["audio_match"] = None

        state["result"] = result
        state["status"] = "done"
        state["progress"] = 100
        state["messages"].append("Job finished")
    except Exception as e:
        state["status"] = "error"
        state["error"] = str(e)
        state["messages"].append(f"Error: {e}")
