# apis/video_index.py
import os
import json
import re
from datetime import datetime, timedelta

# Optional / heavy deps:
# - OpenCV and EasyOCR should be installed. We degrade gracefully if missing.
try:
    import cv2
except Exception:
    cv2 = None

try:
    import easyocr
except Exception:
    easyocr = None

# ---------------- OCR helpers ----------------

_DATE_RE = re.compile(r'\d{1,2}/\d{1,2}/\d{2,4}')

def _fix_ocr_text(text: str) -> str:
    # Squash common OCR mistakes that affect digits or separators
    s = text.replace('I', '1').replace('l', '1').replace('‘', ':').replace('“', ':').replace('|', '1')
    return s

def _normalize_time_from_chunk(chunk: str):
    """
    Best effort: normalize a time substring 'HH:MM:SS.ms' from OCR text.
    Returns 'HH:MM:SS.microsec_2digits' or None.
    """
    chunk = _fix_ocr_text(chunk)
    chunk = re.sub(r'\s+', '', chunk)
    chunk = re.sub(r'[:.,]', ':', chunk)
    parts = re.findall(r'\d+', chunk)
    if len(parts) >= 4:
        h, m, s, ms = parts[:4]
        try:
            return f"{int(h):02}:{int(m):02}:{int(s):02}.{int(ms):02}"
        except Exception:
            return None
    return None

def _extract_datetime_from_text(text: str):
    """
    From a block of OCR text, try to pull 'DD/MM/YY[YY]' + time 'HH:MM:SS.ms'
    Return (date_str, time_str, datetime|None)
    """
    m = _DATE_RE.search(text)
    if not m:
        return None, None, None
    date_str = m.group(0)
    after_date = text[m.end(): m.end() + 25]
    time_str = _normalize_time_from_chunk(after_date)
    if not time_str:
        return date_str, None, None

    # Try %y first, then %Y
    for fmt in ["%d/%m/%y %H:%M:%S.%f", "%d/%m/%Y %H:%M:%S.%f"]:
        try:
            dt = datetime.strptime(f"{date_str} {time_str}", fmt)
            return date_str, time_str, dt
        except Exception:
            pass
    return date_str, time_str, None

# ---------------- Reader (lazy) ----------------
_READER = None
def _get_reader():
    global _READER
    if _READER is None:
        if easyocr is None:
            raise RuntimeError("easyocr not installed")
        _READER = easyocr.Reader(['en'], gpu=False)
    return _READER

# ---------------- Video scanning + math ----------------

def _video_probe(path):
    """
    Return (fps, total_frames, duration_seconds) or (None,None,None) if cv2 missing.
    """
    if cv2 is None:
        return None, None, None
    cap = cv2.VideoCapture(path)
    if not cap or not cap.isOpened():
        return None, None, None
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = total_frames / fps if fps > 0 else 0.0
    cap.release()
    return fps, total_frames, duration

def _detect_datetime_frame(video_path, frame_interval=5, max_frames=None):
    """
    Scan frames every `frame_interval` frames, stop at first frame with a detected overlay timestamp.
    Returns (frame_number, detected_dt, ocr_date_str, ocr_time_str) or (None,None,None,None)
    """
    if cv2 is None:
        return None, None, None, None
    reader = _get_reader()

    cap = cv2.VideoCapture(video_path)
    if not cap or not cap.isOpened():
        return None, None, None, None

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    frame_no = 0
    found = (None, None, None, None)

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        if frame_no % frame_interval == 0:
            # OCR directly on the frame matrix
            try:
                results = reader.readtext(frame, detail=0)
            except Exception:
                results = []
            full_text = " ".join(results)
            ds, ts, dt = _extract_datetime_from_text(full_text)
            if dt:
                found = (frame_no, dt, ds, ts)
                break

        frame_no += 1
        if max_frames and frame_no >= max_frames:
            break

    cap.release()
    return found

def _compute_video_times(video_path, frame_interval=5, max_frames=None):
    """
    Return dict with start/end, fps, duration, frame_found or None if failed.
    """
    fps, total_frames, duration = _video_probe(video_path)
    if not fps or not total_frames:
        return None

    frame_no, detected_dt, ds, ts = _detect_datetime_frame(video_path, frame_interval=frame_interval, max_frames=max_frames)
    if detected_dt is None:
        return None

    # back-calc start = detected_dt - (frame_no/fps), and end = start + duration
    offset_sec = frame_no / fps
    video_start = detected_dt - timedelta(seconds=offset_sec)
    video_end = video_start + timedelta(seconds=duration)

    return {
        "file": os.path.basename(video_path),
        "path": video_path,
        "fps": float(fps),
        "duration_s": float(duration),
        "frame_found": int(frame_no),
        "overlay_detected_at": detected_dt.isoformat(),
        "video_start": video_start.isoformat(),
        "video_end": video_end.isoformat(),
        "status": "ok"
    }

# ---------------- Cache helpers (per 'videos' folder) ----------------

def _cache_path_for_folder(videos_folder):
    return os.path.join(videos_folder, "video_index.json")

def _load_cache(videos_folder):
    p = _cache_path_for_folder(videos_folder)
    if not os.path.exists(p):
        return {}
    try:
        with open(p, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}

def _save_cache(videos_folder, cache_obj):
    p = _cache_path_for_folder(videos_folder)
    try:
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(cache_obj, fh, indent=2)
        if os.path.exists(p):
            os.remove(p)
        os.replace(tmp, p)
        return True
    except Exception:
        return False

def _is_video(name):
    ext = os.path.splitext(name)[1].lower()
    return ext in (".mp4", ".mov", ".avi", ".mkv", ".m4v", ".wmv")

def get_or_compute_video_info(video_path, frame_interval=5, max_frames=None):
    """
    Public API (callable from js_api): return {ok, info|reason}
    Uses/updates per-folder cache.
    """
    videos_folder = os.path.dirname(video_path)
    base = os.path.basename(video_path)
    cache = _load_cache(videos_folder)
    entry = cache.get(base)
    if entry and entry.get("status") == "ok":
        return {"ok": True, "info": entry}

    # compute
    info = _compute_video_times(video_path, frame_interval=frame_interval, max_frames=max_frames)
    if info is None:
        # record a fail to avoid re-trying repeatedly; consumer may force re-index by clearing cache
        cache[base] = {"file": base, "path": video_path, "status": "unreadable"}
        _save_cache(videos_folder, cache)
        return {"ok": False, "reason": "OCR did not detect a timestamp overlay or OpenCV/EasyOCR missing."}

    cache[base] = info
    _save_cache(videos_folder, cache)
    return {"ok": True, "info": info}

def index_videos_in_folder(videos_folder, frame_interval=5, max_frames=None, force=False):
    """
    Build/refresh cache for all video files in a folder.
    Returns (count_indexed, messages[])
    """
    msgs = []
    if not os.path.isdir(videos_folder):
        return 0, [f"{videos_folder} is not a folder"]
    cache = _load_cache(videos_folder)
    count = 0
    for name in sorted(os.listdir(videos_folder)):
        if not _is_video(name):
            continue
        path = os.path.join(videos_folder, name)
        if (not force) and name in cache and cache[name].get("status") == "ok":
            continue
        info = _compute_video_times(path, frame_interval=frame_interval, max_frames=max_frames)
        if info:
            cache[name] = info
            count += 1
            msgs.append(f"Indexed {name}: {info['video_start']} → {info['video_end']}")
        else:
            cache[name] = {"file": name, "path": path, "status": "unreadable"}
            msgs.append(f"Failed OCR for {name}")
    _save_cache(videos_folder, cache)
    return count, msgs

def _parse_iso(dt_s):
    try:
        return datetime.fromisoformat(dt_s)
    except Exception:
        return None

def _overlap(a_start, a_end, b_start, b_end):
    s = max(a_start, b_start)
    e = min(a_end, b_end)
    if e > s:
        return s, e
    return None, None

def find_videos_overlapping(vesper_dirs, start_dt, end_dt, frame_interval=5, max_frames=None, build_cache=True):
    """
    For each 'vesperX/videos' folder, ensure cache (build if missing) then find
    videos overlapping [start_dt, end_dt].
    Returns: (matches_list, messages_list)
    Each match item includes offsets (seconds) within the file for playback range.
    """
    msgs = []
    matches = []

    for vname, vpath in vesper_dirs:
        vfolder = os.path.join(vpath, "videos")
        if not os.path.isdir(vfolder):
            continue

        if build_cache:
            # fast: index only what's missing; do not force recompute
            _, msgs_idx = index_videos_in_folder(vfolder, frame_interval=frame_interval, max_frames=max_frames, force=False)
            msgs.extend([f"[{vname}] {m}" for m in msgs_idx])

        cache = _load_cache(vfolder)

        for base, info in cache.items():
            if info.get("status") != "ok":
                continue
            v_start = _parse_iso(info.get("video_start"))
            v_end = _parse_iso(info.get("video_end"))
            if not v_start or not v_end:
                continue

            os_dt, oe_dt = _overlap(start_dt, end_dt, v_start, v_end)
            if not os_dt:
                continue

            # offsets inside the video file
            start_offset = (os_dt - v_start).total_seconds()
            end_offset = (oe_dt - v_start).total_seconds()

            matches.append({
                "vesper": vname,
                "file": info.get("file"),
                "path": info.get("path"),
                "video_start": v_start.isoformat(),
                "video_end": v_end.isoformat(),
                "overlap_start": os_dt.isoformat(),
                "overlap_end": oe_dt.isoformat(),
                "offsets": {
                    "start_s": start_offset,
                    "end_s": end_offset
                },
                "fps": info.get("fps"),
                "duration_s": info.get("duration_s"),
                "frame_found": info.get("frame_found"),
            })

    # sort by overlap_start
    matches.sort(key=lambda m: m["overlap_start"])
    return matches, msgs
