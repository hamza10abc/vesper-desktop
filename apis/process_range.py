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

# video index (OCR + cache)
try:
    from apis import video_index
except Exception:
    video_index = None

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
    """
    Safer catta CSV discovery:
     - use configured path first (utils.get_catta_path())
     - otherwise search only the top-level of data_folder (NOT inside vesper subfolders)
     - match stricter filename patterns: 'catta', 'catta_tag', 'tagging'
    """
    # 1) configured path wins
    p = None
    try:
        p = utils.get_catta_path()
    except Exception:
        p = None
    if p and os.path.exists(p):
        return p

    if not data_folder or not os.path.isdir(data_folder):
        return None

    # candidates: search only immediate files inside data_folder (do not walk into vesper/<subfolders>)
    candidates = []
    for entry in os.listdir(data_folder):
        full = os.path.join(data_folder, entry)
        if os.path.isfile(full):
            candidates.append(full)

    # pattern: prefers filenames containing these tokens (case-insensitive)
    patterns = ['catta', 'catta_tag', 'catta-tag', 'tagging', 'catta_tagging']
    for cand in candidates:
        lower = os.path.basename(cand).lower()
        for tok in patterns:
            if tok in lower:
                return cand

    # none found
    return None

def _parse_iso_safe(s):
    if not s: return None
    try:
        # accept pure date or datetime
        return datetime.fromisoformat(s)
    except Exception:
        # try trimming fractional seconds/trailing stuff
        try:
            return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S")
        except Exception:
            try:
                return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
            except Exception:
                return None

def _iso_from_dt(dt):
    if not dt: return None
    return dt.isoformat()

def _compute_video_start_from_overlap_and_offset(overlap_iso, offset_start_s):
    try:
        o = _parse_iso_safe(overlap_iso)
        if o is None:
            return None
        return o - timedelta(seconds=offset_start_s)
    except Exception:
        return None

def _format_date_and_time_parts(iso_str):
    dt = _parse_iso_safe(iso_str)
    if not dt:
        return None, None
    return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M:%S")

def _safe_get(v, *keys):
    for k in keys:
        if k in v and v[k] is not None:
            return v[k]
    return None

def _normalize_video_entry(v):
    """
    Normalize various key names we might receive from video_index.
    Return a dict with canonical keys:
      - video_file
      - video_path
      - video_start_iso
      - video_end_iso
      - overlap_start_iso
      - overlap_end_iso
      - offsets (dict with start_s,end_s) if present
      - vesper
      - duration_s (optional)
    """
    out = {}
    # filename/file
    out['video_file'] = _safe_get(v, 'video_file', 'file', 'name')
    # path
    out['video_path'] = _safe_get(v, 'video_path', 'path', 'filepath', 'file_path')
    # canonical iso fields
    out['video_start_iso'] = _safe_get(v, 'video_start', 'video_start_iso', 'start_time', 'start', 'video_start_time')
    out['video_end_iso'] = _safe_get(v, 'video_end', 'video_end_iso', 'end_time', 'end', 'video_end_time')
    out['overlap_start_iso'] = _safe_get(v, 'overlap_start', 'overlap_start_iso')
    out['overlap_end_iso'] = _safe_get(v, 'overlap_end', 'overlap_end_iso')
    # offsets
    offs = _safe_get(v, 'offsets', 'offset')
    out['offsets'] = None
    if isinstance(offs, dict):
        # try multiple key names
        start_s = _safe_get(offs, 'start_s', 'start', 'start_seconds')
        end_s = _safe_get(offs, 'end_s', 'end', 'end_seconds')
        try:
            if start_s is not None or end_s is not None:
                out['offsets'] = {}
                out['offsets']['start_s'] = float(start_s) if start_s is not None else None
                out['offsets']['end_s'] = float(end_s) if end_s is not None else None
        except Exception:
            out['offsets'] = None
    # extra helpful metadata
    out['vesper'] = _safe_get(v, 'vesper', 'tag')
    out['duration_s'] = _safe_get(v, 'duration_s', 'duration')
    out['frame_found'] = _safe_get(v, 'frame_found')
    return out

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

        # --- Launch video scan FIRST in background (heavy) ---
        video_holder = {"matches": [], "messages": [], "done": False}
        def _video_task():
            if video_index is None:
                video_holder["messages"].append("Video OCR not available: apis/video_index.py import failed.")
                video_holder["done"] = True
                return
            try:
                vids, vmsgs = video_index.find_videos_overlapping(
                    vesper_dirs, start_dt, end_dt,
                    frame_interval=5,  # tune if needed
                    max_frames=None,   # or a small cap to bound time
                    build_cache=True
                )
                video_holder["matches"] = vids
                video_holder["messages"].extend(vmsgs)
            except Exception as ve:
                video_holder["messages"].append(f"Video scan failed: {ve}")
            finally:
                video_holder["done"] = True

        vthread = threading.Thread(target=_video_task, daemon=True)
        vthread.start()

        # --- SENSOR SCANNING (GPS/IMU/PROX) in main thread as before ---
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
            state["progress"] = int((processed / max(1, total_vespers)) * 70) + 10  # leave room for later steps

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

        state["progress"] = 93

        # ----- Wait for video thread to complete (it ran concurrently with scanning) -----
        try:
            vthread.join()  # wait for video OCR/cache scanning to finish
            if video_holder["messages"]:
                state["messages"].extend(video_holder["messages"])
        except Exception as je:
            state["messages"].append(f"Video join failed: {je}")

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

        # ---------- FORMAT VIDEO RESULTS FOR UI (robust to different key names) ----------
        video_matches = []
        for raw_v in video_holder["matches"]:
            try:
                norm = _normalize_video_entry(raw_v)

                # compute video_start_iso if missing and possible from overlap + offsets
                video_start_iso = norm.get('video_start_iso')
                video_end_iso = norm.get('video_end_iso')
                overlap_iso = norm.get('overlap_start_iso') or norm.get('overlap_start')
                overlap_end_iso = norm.get('overlap_end_iso') or norm.get('overlap_end')

                # If canonical iso missing, but offsets+overlap present -> compute
                if not video_start_iso and overlap_iso and norm.get('offsets') and norm['offsets'].get('start_s') is not None:
                    maybe_start = _compute_video_start_from_overlap_and_offset(overlap_iso, norm['offsets']['start_s'])
                    if maybe_start:
                        video_start_iso = _iso_from_dt(maybe_start)

                # If end missing but duration present -> build end
                if not video_end_iso and video_start_iso and norm.get('duration_s'):
                    try:
                        vstart_dt = _parse_iso_safe(video_start_iso)
                        if vstart_dt:
                            v_end_dt = vstart_dt + timedelta(seconds=float(norm['duration_s']))
                            video_end_iso = _iso_from_dt(v_end_dt)
                    except Exception:
                        pass

                # Final formatting: date + time parts for UI
                sd, st = _format_date_and_time_parts(video_start_iso) if video_start_iso else (None, None)
                ed, et = _format_date_and_time_parts(video_end_iso) if video_end_iso else (None, None)

                video_matches.append({
                    "video_file": norm.get('video_file') or raw_v.get('file') or os.path.basename(norm.get('video_path') or raw_v.get('path') or ''),
                    "vesper": norm.get('vesper') or raw_v.get('vesper') or '',
                    "start_date": sd or '',
                    "start_time": st or '',
                    "end_date": ed or '',
                    "end_time": et or '',
                    "overlap_start": overlap_iso or raw_v.get('overlap_start'),
                    "overlap_end": overlap_end_iso or raw_v.get('overlap_end'),
                    "video_path": norm.get('video_path') or raw_v.get('path') or None,
                    "video_start_iso": video_start_iso,
                    "video_end_iso": video_end_iso,
                    "offsets": norm.get('offsets'),
                    "duration_s": norm.get('duration_s'),
                    "frame_found": norm.get('frame_found')
                })
            except Exception as ve:
                # don't crash job; capture message for debugging
                state["messages"].append(f"Video formatting failed for {raw_v}: {ve}")

        # ---------- FINAL RESULT ----------
        result = {
            "audio_match": None,
            "gps": {"temp_path": gps_path, "rows": len(gps_rows), "preview": build_preview(gps_path)},
            "imu": {"temp_path": imu_path, "rows": len(imu_rows), "preview": build_preview(imu_path)},
            "prox": {"temp_path": prox_path, "rows": len(prox_rows), "preview": build_preview(prox_path)},
            "videos": {
                "rows": len(video_matches),
                "matches": video_matches
            },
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
