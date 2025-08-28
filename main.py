# main.py
import os
import sys
import json
import threading
from datetime import datetime
from pathlib import Path

import webview

# ensure apis package is importable (if main.py run from project root)
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from apis import file_picker, process_range, utils
# NEW: import video_index helpers
try:
    from apis import video_index
except Exception:
    video_index = None

# Clear temp_exports on startup as requested
utils.ensure_temp_dir()
utils.clear_temp_dir()

class Api:
    # File/folder pickers
    def pick_catta_csv(self):
        return file_picker.pick_catta_csv()

    def select_data_folder(self):
        return file_picker.select_data_folder()

    def get_data_folder(self):
        return {"data_folder": utils.get_data_folder()}

    # Job / processing API
    def start_process_time_range(self, payload):
        """Start processing job in background, return job_id immediately."""
        return process_range.start_job(payload)

    def get_job_status(self, job_id):
        """Query job status (progress, messages, result when done)."""
        return process_range.get_job_status(job_id)

    def download_temp_file(self, temp_path):
        """Return contents of a temp CSV (for JS to download)"""
        return utils.read_temp_file(temp_path)

    def remove_temp_file(self, temp_path):
        """Remove a temp file (optional cleanup)"""
        return utils.remove_temp_file(temp_path)

    def list_temp_files(self):
        return {"temp_dir": str(utils.get_temp_dir()), "files": utils.list_temp_files()}
    
    def list_directory(self, path):
        return file_picker.list_directory(path)
    
    def save_temp_file(self, temp_path):
        return file_picker.save_temp_file(temp_path)

    # ------- NEW: Video APIs (optional direct calls from UI) -------
    def get_video_times(self, video_path):
        """Return absolute start/end times of a single video (uses/updates per-folder cache)."""
        if video_index is None:
            return {"ok": False, "reason": "video_index module not available"}
        return video_index.get_or_compute_video_info(video_path)

    def find_videos_in_range(self, start_iso, end_iso):
        """Return list of all videos overlapping [start_iso, end_iso] across all vesper folders."""
        if video_index is None:
            return {"ok": False, "reason": "video_index module not available"}

        data_folder = utils.get_data_folder()
        if not data_folder or not os.path.isdir(data_folder):
            return {"ok": False, "reason": "data folder not configured"}

        # build vesper dirs list
        vesper_dirs = []
        for name in sorted(os.listdir(data_folder)):
            p = os.path.join(data_folder, name)
            if os.path.isdir(p) and name.lower().startswith("vesper"):
                vesper_dirs.append((name, p))

        try:
            start_dt = datetime.fromisoformat(start_iso)
            end_dt = datetime.fromisoformat(end_iso)
        except Exception:
            return {"ok": False, "reason": "start_iso/end_iso must be ISO datetimes"}

        matches, msgs = video_index.find_videos_overlapping(vesper_dirs, start_dt, end_dt, build_cache=True)
        return {"ok": True, "matches": matches, "messages": msgs}

if __name__ == "__main__":
    api = Api()
    # point webview to page1.html in the www folder
    html_file = BASE_DIR / "www" / "page1.html"
    if not html_file.exists():
        print(f"ERROR: {html_file} not found. Put page3.html into www/")
        raise SystemExit(1)

    url = f"file:///{html_file}"
    window = webview.create_window("Vesper — Page 3 (Timestamp)", url, js_api=api, width=1100, height=820)
    webview.start(debug=True)
