import os, sys, tkinter as tk
from tkinter import filedialog
import webview

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

class Api:
    def pick_catta_csv(self):
        try:
            root = tk.Tk(); root.withdraw()
            file_path = filedialog.askopenfilename(
                title="Select Catta CSV",
                filetypes=[("CSV files","*.csv"), ("All files","*.*")]
            )
            root.destroy()
            if not file_path:
                return {"ok": False, "reason": "cancelled"}
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
            return {"ok": True, "name": os.path.basename(file_path), "path": file_path, "text": text}
        except Exception as e:
            return {"ok": False, "reason": str(e)}

if __name__ == "__main__":
    api = Api()
    html_file = os.path.join(BASE_DIR, "www", "page1.html")
    webview.create_window("Vesper Desktop", f"file:///{html_file}", js_api=api)
    webview.start()
