# debug_catta.py
from apis import utils
import os, pprint

data_folder = utils.get_data_folder()
print("Configured data_folder:", data_folder)
catta_path = utils.get_catta_path()
print("Configured catta_csv_path:", catta_path)
cand = None
if not catta_path:
    # attempt locate using the same safer search (top-level)
    if data_folder and os.path.isdir(data_folder):
        for entry in os.listdir(data_folder):
            full = os.path.join(data_folder, entry)
            if os.path.isfile(full):
                n = entry.lower()
                if any(tok in n for tok in ["catta", "tagging", "catta_tag", "catta-tag"]):
                    cand = full; break
print("Auto-found candidate:", cand)
use = catta_path or cand
print("Using:", use)
if use and os.path.exists(use):
    res = utils.load_catta_csv(use)
    print("load_catta_csv result ok:", res.get("ok"))
    if res.get("ok"):
        print("Parsed entries (first 10):")
        for e in res["entries"][:10]:
            print(" tag:", e["tag"], " catta_id:", e["catta_id"], " start:", e["start_dt"], " end:", e["end_dt"])
else:
    print("No usable catta CSV found at", use)
