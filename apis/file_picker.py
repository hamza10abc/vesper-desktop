# apis/file_picker.py
import os
import tkinter as tk
from tkinter import filedialog
from apis import utils
import shutil

def pick_catta_csv():
    try:
        root = tk.Tk(); root.withdraw()
        file_path = filedialog.askopenfilename(
            title="Select Catta CSV",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")]
        )
        root.destroy()
        if not file_path:
            return {"ok": False, "reason": "cancelled"}
        with open(file_path, "r", encoding="utf-8", errors="ignore") as fh:
            text = fh.read()

        # 🔥 Save the path globally in config
        from apis import utils
        utils.set_catta_path(file_path)

        return {"ok": True, "name": os.path.basename(file_path), "path": file_path, "text": text}
    except Exception as e:
        return {"ok": False, "reason": str(e)}


def select_data_folder():
    try:
        root = tk.Tk(); root.withdraw()
        folder = filedialog.askdirectory(title="Select Data Folder (contains vesper folders)")
        root.destroy()
        if not folder:
            return {"ok": False, "reason": "cancelled"}
        utils.set_data_folder(folder)
        return {"ok": True, "path": folder}
    except Exception as e:
        return {"ok": False, "reason": str(e)}

def list_directory(path):
    try:
        out = []
        for name in sorted(os.listdir(path)):
            p = os.path.join(path, name)
            if os.path.isdir(p):
                try:
                    children = []
                    for c in sorted(os.listdir(p))[:200]:
                        cpath = os.path.join(p, c)
                        children.append({"name": c, "kind": "directory" if os.path.isdir(cpath) else "file"})
                except Exception:
                    children = []
                out.append({"name": name, "kind": "directory", "children": children})
            else:
                out.append({"name": name, "kind": "file"})
        return {"ok": True, "entries": out}
    except Exception as e:
        return {"ok": False, "reason": str(e)}

def save_temp_file(temp_path):
    """
    Prompt user with Save As and copy temp_path to selected destination.
    Returns {ok:true, dest:...} or {ok:false, reason:...}
    """
    try:
        temp_path = str(temp_path)
        if not os.path.exists(temp_path):
            return {"ok": False, "reason": "temp file not found"}
        default_name = os.path.basename(temp_path)
        root = tk.Tk(); root.withdraw()
        dest_path = filedialog.asksaveasfilename(title="Save CSV as", initialfile=default_name, defaultextension=".csv",
                                                 filetypes=[("CSV files","*.csv"), ("All files","*.*")])
        root.destroy()
        if not dest_path:
            return {"ok": False, "reason": "cancelled"}
        shutil.copyfile(temp_path, dest_path)
        return {"ok": True, "dest": dest_path}
    except Exception as e:
        return {"ok": False, "reason": str(e)}
