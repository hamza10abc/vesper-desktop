# apis/catta_join.py
from __future__ import annotations
import csv
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from apis import utils

@dataclass
class CattaEntry:
    tag_norm: str
    catta_id: str
    start: datetime
    end: datetime

def _norm_tag(s: str) -> str:
    if s is None:
        return ""
    return re.sub(r'[^a-z0-9]+', '', str(s).strip().lower())

def _load_entries(catta_csv_path: str):
    res = utils.load_catta_csv(catta_csv_path)
    if not res.get("ok"):
        return []
    entries = []
    for e in res.get("entries", []):
        entries.append(CattaEntry(
            tag_norm=_norm_tag(e.get("tag", "")),
            catta_id=(e.get("catta_id") or ""),
            start=e.get("start_dt"),
            end=e.get("end_dt")
        ))
    # sort by tag + start
    entries.sort(key=lambda x: (x.tag_norm, x.start or datetime.min))
    return entries

def _find_header_index(headers, candidates):
    return utils.find_header_index(headers, candidates)

def _parse_row_dt_by_kind(header, row_dict, kind):
    kind = kind.lower()
    if kind == "gps":
        # find date + utc/time col
        date_idx = _find_header_index(list(row_dict.keys()), ["date"])
        time_idx = _find_header_index(list(row_dict.keys()), ["utc","time","timestamp"])
        if date_idx is None or time_idx is None:
            return None
        # row_dict is mapping header->value but we were passed row_dict as dict
        date_val = list(row_dict.values())[date_idx]
        time_val = list(row_dict.values())[time_idx]
        return utils.parse_gps_datetime(date_val, time_val)
    elif kind == "imu":
        # Time column
        time_idx = _find_header_index(list(row_dict.keys()), ["time"])
        if time_idx is None:
            return None
        time_val = list(row_dict.values())[time_idx]
        return utils.parse_imu_datetime(time_val)
    elif kind == "prox":
        local_idx = _find_header_index(list(row_dict.keys()), ["local time", "local_time", "localtime", "local"])
        if local_idx is None:
            return None
        local_val = list(row_dict.values())[local_idx]
        return utils.parse_prox_datetime(local_val)
    return None

def annotate_with_catta_id(catta_csv_path: str,
                           gps_csv_path: Optional[str] = None,
                           imu_csv_path: Optional[str] = None,
                           prox_csv_path: Optional[str] = None) -> Dict[str, Optional[str]]:
    """
    Annotate each provided CSV in-place: add/overwrite 'catta_id' column per row based
    on the row's parsed timestamp and tag (normalized).
    """
    entries = _load_entries(catta_csv_path)
    # build index by tag_norm
    by_tag = {}
    for e in entries:
        by_tag.setdefault(e.tag_norm, []).append(e)

    def annotate_file(path, kind):
        if not path:
            return
        p = path
        try:
            with open(p, newline='', encoding='utf-8', errors='ignore') as fh:
                reader = csv.DictReader(fh)
                rows = list(reader)
                fieldnames = list(reader.fieldnames or [])
        except Exception:
            return

        # ensure tag column exists (we assume generator wrote 'tag')
        tag_col = None
        for i,h in enumerate(fieldnames):
            if h.strip().lower() == "tag":
                tag_col = h
                break

        if tag_col is None:
            # attempt to append tag column if not present (then we cannot match)
            fieldnames.append("tag")
            tag_col = "tag"

        # ensure catta_id field exists
        if "catta_id" not in [fn for fn in fieldnames]:
            fieldnames.append("catta_id")

        # process rows
        out_rows = []
        for r in rows:
            # find tag value
            tag_val = ""
            # find tag using key name (case-insensitive)
            for k in r.keys():
                if k.strip().lower() == "tag":
                    tag_val = r[k].strip()
                    break
            tag_norm = _norm_tag(tag_val)
            # parse row timestamp depending on kind:
            row_dt = None
            try:
                # We have the raw row dict; pass header/list to utility functions
                # We assume `reader.fieldnames` order matches row dict order in values()
                row_dt = None
                if kind == "gps":
                    # try direct extraction using header names
                    date_idx = _find_header_index(list(r.keys()), ["date"])
                    time_idx = _find_header_index(list(r.keys()), ["utc","time"])
                    if date_idx is not None and time_idx is not None:
                        date_field = list(r.values())[date_idx]
                        time_field = list(r.values())[time_idx]
                        row_dt = utils.parse_gps_datetime(date_field, time_field)
                elif kind == "imu":
                    time_idx = _find_header_index(list(r.keys()), ["time"])
                    if time_idx is not None:
                        time_field = list(r.values())[time_idx]
                        row_dt = utils.parse_imu_datetime(time_field)
                elif kind == "prox":
                    local_idx = _find_header_index(list(r.keys()), ["local time", "local_time", "localtime", "local"])
                    if local_idx is not None:
                        local_field = list(r.values())[local_idx]
                        row_dt = utils.parse_prox_datetime(local_field)
            except Exception:
                row_dt = None

            assigned = ""
            if row_dt:
                # try to find in by_tag
                if tag_norm and tag_norm in by_tag:
                    for ce in by_tag[tag_norm]:
                        if ce.start and ce.end and ce.start <= row_dt <= ce.end:
                            assigned = ce.catta_id
                            break
                else:
                    # tag missing or mismatch: try time-only matching across all entries
                    for ce_list in by_tag.values():
                        for ce in ce_list:
                            if ce.start and ce.end and ce.start <= row_dt <= ce.end:
                                assigned = ce.catta_id
                                break
                        if assigned:
                            break
            r['catta_id'] = assigned
            r.setdefault('tag', tag_val)
            out_rows.append(r)

        # write back (overwrite)
        try:
            with open(p, "w", newline='', encoding='utf-8') as fh:
                writer = csv.DictWriter(fh, fieldnames=fieldnames)
                writer.writeheader()
                for rr in out_rows:
                    writer.writerow(rr)
        except Exception:
            return

    # annotate each
    if gps_csv_path:
        annotate_file(gps_csv_path, "gps")
    if imu_csv_path:
        annotate_file(imu_csv_path, "imu")
    if prox_csv_path:
        annotate_file(prox_csv_path, "prox")

    return {"gps": gps_csv_path, "imu": imu_csv_path, "prox": prox_csv_path}
