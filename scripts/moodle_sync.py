#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
moodle_sync.py — סנכרון BGU Moodle (קריאה בלבד) ל-RAG המקומי.

⚠️ כללי בטיחות קשיחים (קוד מתעדכן — הכללים נשארים):
  1. קריאות REST ל-Moodle הן פקודות קריאה בלבד (core_course_get_contents,
     mod_assign_get_assignments, core_webservice_get_site_info).
     אסור לקרוא לעולם פונקציות הגשה/ניסיון (mod_assign_get_submissions,
     mod_quiz_process_attempts, mod_assign_submit_for_grading וכו').
  2. Quiz — רק מטא-דאטה (שם, תאריכים). אף פעם לא פותחים/מריצים/מגישים.
  3. הורדות הן GET רגיל של קבצי קורס דרך webservice/pluginfile.php.
  4. הטוקן נקרא רק מ-~/Study/.env ולא מודפס.

זרימה:
  1. קריאת .env + courses.json
  2. לכל קורס: core_course_get_contents → סיווג מודולים
  3. דיף מול state/moodle_state.json → פריטים חדשים/שתוניו
  4. הורדת קבצים חדשים → הזרקה ל-RAG עם document_id יציב (moodle-cm<cmid>)
  5. כתיבת state + state/last_report.json (סיכום ל-daily_check.sh)

שימוש:
  moodle_sync.py                 # סנכרון מלא
  moodle_sync.py --mark-guide ID  # סימון שמדריך לעבודה ID נוצר (guide_generated=true)
  moodle_sync.py --dry-run       # בלי הורדות/הזרקות — רק זיהוי שינויים
"""

import json
import os
import re
import html as html_lib
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime

STUDY_DIR = os.path.expanduser("~/Study")
ENV_PATH = os.path.join(STUDY_DIR, ".env")
COURSES_PATH = os.path.join(STUDY_DIR, "courses.json")
STATE_PATH = os.path.join(STUDY_DIR, "state", "moodle_state.json")
REPORT_PATH = os.path.join(STUDY_DIR, "state", "last_report.json")
INDEX_PATH = os.path.join(STUDY_DIR, "state", "materials_index.json")
MATERIALS_DIR = os.path.join(STUDY_DIR, "materials")
RAG_URL = os.environ.get("RAG_URL", "http://127.0.0.1:8100")
MAX_FILE_SIZE = 20 * 1024 * 1024  # 20MiB — תקרת ה-RAG
DOWNLOAD_DELAY = 0.25             # נימוסיות מול השרת

# סוגי קבצים שה-RAG יודע לעבד (כל השאר נשמרים מקומית בלי הזרקה)
RAG_SUPPORTED_EXTS = {".pdf", ".txt", ".md", ".html", ".htm", ".docx", ".pptx"}
HTTP_TIMEOUT = 60

PRACTICE_HINTS = ["תרגול", "תרגיל", "exercise", "tutorial", "workshop", "seminar", "סמינר"]
EXAM_HINTS = ["מועד", "מבחן", "exam", "moed"]


# ---------------------------------------------------------------- env / api

def load_env():
    token = base = None
    with open(ENV_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("MOODLE_TOKEN="):
                token = line.split("=", 1)[1].strip()
            elif line.startswith("MOODLE_BASE_URL="):
                base = line.split("=", 1)[1].strip()
    if not token or not base:
        raise SystemExit("ENV_ERROR: חסר MOODLE_TOKEN או MOODLE_BASE_URL ב-.env")
    return base.rstrip("/"), token


def call_api(base, token, fn, **params):
    """קריאת REST ל-Moodle. רק פונקציות קריאה — לאל תוסיף פונקציית הגשה."""
    data = {"wstoken": token, "wsfunction": fn, "moodlewsrestformat": "json"}
    data.update({k: v for k, v in params.items() if v is not None})
    req = urllib.request.Request(
        base + "/webservice/rest/server.php",
        urllib.parse.urlencode(data, doseq=True).encode(),
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        payload = json.load(r)
    if isinstance(payload, dict) and payload.get("exception"):
        raise RuntimeError(f"API {payload.get('errorcode')}: {payload.get('message')}")
    return payload


def download(base, token, url, dest, retries=1):
    """הורדת קובץ (GET בלבד) עם טוקן. מחזיר True בהצלחה."""
    sep = "&" if "?" in url else "?"
    full = url + sep + "token=" + urllib.parse.quote(token)
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": "limud-study-agent/1.0"})
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
                data = r.read()
            if not data:
                return False
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as f:
                f.write(data)
            return True
        except Exception:
            if attempt < retries:
                time.sleep(2)
    return False


# ---------------------------------------------------------------- helpers

def html_to_text(html_str):
    if not html_str:
        return ""
    txt = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html_str, flags=re.S | re.I)
    txt = re.sub(r"<br\s*/?>", "\n", txt, flags=re.I)
    txt = re.sub(r"</(p|div|li|h[1-6]|tr|table)>", "\n", txt, flags=re.I)
    txt = re.sub(r"<li[^>]*>", "• ", txt, flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html_lib.unescape(txt)
    txt = re.sub(r"[ \t]+", " ", txt)
    txt = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", txt)
    return txt.strip()


def fmt_ts(ts):
    if not ts:
        return "לא צוין"
    try:
        return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(ts)


def sanitize_filename(name):
    name = re.sub(r"[/\\:*?\"<>|\x00-\x1f]", "_", name or "file").strip()
    return name[:180] or "file"


def classify_section(title):
    t = (title or "").lower()
    if any(w in t for w in EXAM_HINTS):
        return "other"
    if any(w in t for w in PRACTICE_HINTS):
        return "practice"
    return "lecture"


def rag_ingest(base_fields, file_path=None, text=None, filename=None):
    """הזרקה ל-RAG. מחזיר: ingested / unchanged / failed:<סיבה>"""
    boundary = "----limud" + uuid.uuid4().hex
    body = bytearray()

    def add_field(name, value):
        body.extend(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )

    for k, v in base_fields.items():
        if v is not None:
            add_field(k, str(v))

    if text is not None:
        # ה-RAG מגביל multipart ל-5 שדות + קובץ אחד — טקסט נשלח כ-JSON
        payload = {k: v for k, v in base_fields.items() if v is not None}
        payload["text"] = text
        payload.setdefault("filename", filename or "document.txt")
        req = urllib.request.Request(
            RAG_URL + "/ingest",
            data=json.dumps(payload, ensure_ascii=False).encode(),
            headers={"Content-Type": "application/json"},
        )
    else:
        fname = os.path.basename(file_path)
        with open(file_path, "rb") as f:
            content = f.read()
        body.extend(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{fname}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n".encode()
        )
        body.extend(content)
        body.extend(b"\r\n")

        body.extend(f"--{boundary}--\r\n".encode())

        req = urllib.request.Request(
            RAG_URL + "/ingest",
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            resp = json.load(r)
        status = str(resp.get("status") or resp.get("result") or "")
        if "unchanged" in status or resp.get("unchanged"):
            return "unchanged"
        return "ingested"
    except Exception as e:
        return f"failed:{type(e).__name__}"


def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    return {"modules": {}, "assignments": {}, "quizzes": {}, "updated_at": None}


def save_state(state):
    state["updated_at"] = datetime.now().isoformat(timespec="seconds")
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- sync

def sync(base, token, dry_run=False):
    with open(COURSES_PATH, encoding="utf-8") as f:
        courses = json.load(f)["courses"]
    tracked_ids = {c["id"] for c in courses}

    state = load_state()
    report = {
        "ran_at": datetime.now().isoformat(timespec="seconds"),
        "dry_run": dry_run,
        "new_assignments": [],
        "new_quizzes": [],
        "deadline_changes": [],
        "new_materials": [],
        "updated_materials": [],
        "ingest_stats": {"ingested": 0, "unchanged": 0, "failed": 0, "skipped": 0},
        "pending_guides": [
            {"id": aid, **info}
            for aid, info in state["assignments"].items()
            if not info.get("guide_generated")
        ],
        "errors": [],
    }
    materials_index = {}

    # עבודות — פונקציית קריאה אחת לכל הקורסים (מקובצת לפי קורס)
    assignments_by_id = {}
    try:
        res = call_api(base, token, "mod_assign_get_assignments")
        for course in res.get("courses", []):
            if course.get("id") not in tracked_ids:
                continue
            for a in course.get("assignments", []):
                assignments_by_id[str(a.get("id"))] = {
                    "course_id": course.get("id"),
                    "name": a.get("name") or "(ללא שם)",
                    "intro": html_to_text(a.get("intro") or ""),
                    "introfiles": [
                        {"filename": i.get("filename"), "filesize": i.get("filesize")}
                        for i in (a.get("introfiles") or [])
                    ],
                    "duedate": a.get("duedate"),
                    "allowsubmissionsfromdate": a.get("allowsubmissionsfromdate"),
                    "timemodified": a.get("timemodified"),
                    "gradepoints": a.get("gradepoints"),
                }
    except Exception as e:
        report["errors"].append(f"assignments fetch: {e}")

    for course in courses:
        cid, shortname, cname = course["id"], course["shortname"], course["name"]
        materials_index[shortname] = {"course_name": cname, "items": []}
        try:
            contents = call_api(base, token, "core_course_get_contents", courseid=cid)
        except Exception as e:
            report["errors"].append(f"course {shortname}: contents fetch: {e}")
            continue

        for sec in contents:
            sec_title = sec.get("title")
            sec_category = classify_section(sec_title)
            for m in sec.get("modules", []):
                cmid = str(m.get("id"))
                modname = m.get("modname")
                mname = m.get("name") or "(ללא שם)"
                contextid = m.get("contextid")

                # --- עבודה (assignment) ---
                # המפתח של mod_assign_get_assignments הוא instance id, לא cmid
                if modname == "assign":
                    aid = str(m.get("instance"))
                    a = assignments_by_id.get(aid)
                    if not a:
                        continue  # עבודה ישנה/לא זמינה — מדלגים
                    fp = f"{a.get('timemodified')}|{a.get('duedate')}"
                    prev = state["assignments"].get(aid)
                    entry = {
                        "cmid": cmid,
                        "course": shortname,
                        "course_name": cname,
                        "name": a["name"],
                        "duedate": a["duedate"],
                        "timemodified": a.get("timemodified"),
                        "fingerprint": fp,
                        "guide_generated": bool(prev and prev.get("guide_generated")),
                    }
                    if prev is None:
                        report["new_assignments"].append(
                            {"id": aid, "course": shortname, "course_name": cname,
                             "name": a["name"], "due": fmt_ts(a["duedate"]),
                             "intro_preview": a["intro"][:400]}
                        )
                        entry["guide_generated"] = False
                    elif prev.get("fingerprint") != fp:
                        if prev.get("duedate") != a["duedate"]:
                            report["deadline_changes"].append(
                                {"id": aid, "course": shortname, "name": a["name"],
                                 "old_due": fmt_ts(prev.get("duedate")),
                                 "new_due": fmt_ts(a["duedate"])}
                            )
                    state["assignments"][aid] = entry

                    if not dry_run:
                        intro_text = (
                            f"עבודה: {a['name']}\nקורס: {cname} ({shortname})\n"
                            f"פתחה: {fmt_ts(a.get('allowsubmissionsfromdate'))}\n"
                            f"הגשה עד: {fmt_ts(a.get('duedate'))}\n"
                            f"נקודות: {a.get('gradepoints') or 'לא צוין'}\n"
                            f"קבצים מצורפים: {', '.join(i['filename'] for i in a['introfiles']) or 'אין'}\n\n"
                            f"תיאור:\n{a['intro']}"
                        )
                        st = rag_ingest(
                            {"course_id": shortname, "course_name": cname,
                             "category": "assignment", "document_id": f"assign-{aid}",
                             "filename": f"assignment-{aid}.txt"},
                            text=intro_text,
                        )
                        report["ingest_stats"][st.split(":")[0]] = (
                            report["ingest_stats"].get(st.split(":")[0], 0) + 1
                        )
                    continue

                # --- שאלון (quiz) — מטא-דאטה בלבד, לעולם לא תוכן ---
                if modname == "quiz":
                    dates_raw = m.get("dates") or []
                    fp = mname + "|" + json.dumps(dates_raw, sort_keys=True, ensure_ascii=False)
                    prev = state["quizzes"].get(cmid)
                    entry = {
                        "course": shortname,
                        "course_name": cname,
                        "name": mname,
                        "dates": dates_raw,
                        "fingerprint": fp,
                    }
                    if prev is None:
                        report["new_quizzes"].append(
                            {"id": cmid, "course": shortname, "course_name": cname, "name": mname}
                        )
                    state["quizzes"][cmid] = entry

                    if not dry_run and prev is None:
                        dates_txt = json.dumps(dates_raw, ensure_ascii=False)
                        quiz_text = (
                            f"שאלון (Quiz): {mname}\nקורס: {cname} ({shortname})\n"
                            f"תאריכים: {dates_txt}\n"
                            f"הערה: זוהי מטא-דאטה בלבד — תוכן השאלון לא נגיש ולעולם לא נפתח/מגיש."
                        )
                        st = rag_ingest(
                            {"course_id": shortname, "course_name": cname,
                             "category": "assignment", "document_id": f"quiz-cm{cmid}",
                             "filename": f"quiz-cm{cmid}.txt"},
                            text=quiz_text,
                        )
                        report["ingest_stats"][st.split(":")[0]] = (
                            report["ingest_stats"].get(st.split(":")[0], 0) + 1
                        )
                    continue

                # --- קובץ/תוכן (resource, page) ---
                if modname in ("resource", "page", "folder"):
                    file_items = []
                    for c in m.get("contents", []) or []:
                        ctype = c.get("type")
                        if ctype == "file" and c.get("fileurl") and not c.get("isexternalfile"):
                            file_items.append(c)
                        elif ctype in ("resource_content", "textarea") and (c.get("text") or c.get("content")):
                            # דף/תוכן טקסטואלי — הזרקת טקסט
                            raw = c.get("text") or c.get("content") or ""
                            txt = html_to_text(raw) if "<" in raw else raw
                            fp = f"text|{len(txt)}|{c.get('timemodified')}"
                            tkey = f"{cmid}#text"
                            prev = state["modules"].get(tkey)
                            if not dry_run and txt.strip():
                                st = rag_ingest(
                                    {"course_id": shortname, "course_name": cname,
                                     "category": sec_category, "document_id": f"moodle-cm{cmid}-text",
                                     "filename": f"cm{cmid}.txt"},
                                    text=f"{mname}\n\n{txt}",
                                )
                                report["ingest_stats"][st.split(":")[0]] = (
                                    report["ingest_stats"].get(st.split(":")[0], 0) + 1
                                )
                            state["modules"][tkey] = {
                                "course": shortname, "name": mname, "modname": modname,
                                "kind": "text", "fingerprint": fp, "section": sec_title,
                            }
                            if prev is None:
                                report["new_materials"].append(
                                    {"id": cmid, "course": shortname, "name": mname, "kind": "text"}
                                )
                            elif prev.get("fingerprint") != fp:
                                report["updated_materials"].append(
                                    {"id": cmid, "course": shortname, "name": mname}
                                )

                    for fidx, c in enumerate(file_items):
                        fname = c.get("filename") or f"cm{cmid}"
                        furl = c.get("fileurl")
                        fsize = c.get("filesize") or 0
                        fp = f"{c.get('timemodified')}|{fsize}"
                        skey_base = f"{cmid}#s{c.get('sortorder', fidx)}"
                        # משאב עם כמה קבצים — לכולם אותה סדרה, ולכן מזהה יחיד לכל קובץ.
                        # הקובץ שכבר מוחזק במצב תחת המזהה הישן שומר עליו (בלי כפילות ב-RAG),
                        # השאר מקבלים סיומת -f<index>.
                        owner = state["modules"].get(skey_base)
                        is_owner = (len(file_items) > 1 and owner is not None
                                   and owner.get("kind") == "file"
                                   and sanitize_filename(fname) == owner.get("filename"))
                        if len(file_items) > 1 and not is_owner:
                            skey = f"{skey_base}#f{fidx}"
                            doc_suffix = f"-f{fidx}"
                        else:
                            skey = skey_base
                            doc_suffix = ""
                        prev = state["modules"].get(skey)
                        materials_index[shortname]["items"].append({
                            "id": cmid, "name": mname, "modname": modname,
                            "filename": fname, "section": sec_title,
                            "category": sec_category, "kind": "file",
                            "filesize": fsize,
                        })

                        if fsize and fsize > MAX_FILE_SIZE:
                            report["ingest_stats"]["skipped"] += 1
                            continue

                        is_new = prev is None
                        is_updated = prev is not None and prev.get("fingerprint") != fp
                        if is_new:
                            report["new_materials"].append(
                                {"id": cmid, "course": shortname, "name": mname,
                                 "filename": fname, "kind": "file"}
                            )
                        elif is_updated:
                            report["updated_materials"].append(
                                {"id": cmid, "course": shortname, "name": mname, "filename": fname}
                            )

                        state["modules"][skey] = {
                            "course": shortname, "name": mname, "modname": modname,
                            "kind": "file", "fingerprint": fp, "section": sec_title,
                            "filename": fname,
                        }

                        if dry_run or not (is_new or is_updated):
                            continue

                        dest = os.path.join(MATERIALS_DIR, shortname, sanitize_filename(fname))
                        # קובץ כבר קיים באותו גודל — דילוג על הורדה חוזרת (חיוני להתאקלמות אחרי הפסקה)
                        cached = os.path.exists(dest) and (not fsize or os.path.getsize(dest) == fsize)
                        if cached or download(base, token, furl, dest):
                            # RAG תומך רק ב-TXT/MD/HTML/PDF/DOCX/PPTX — קבצים אחרים נשמרים מקומית בלבד
                            ext = os.path.splitext(fname)[1].lower()
                            if ext not in RAG_SUPPORTED_EXTS:
                                report["ingest_stats"]["unsupported"] = (
                                    report["ingest_stats"].get("unsupported", 0) + 1
                                )
                            else:
                                st = rag_ingest(
                                    {"course_id": shortname, "course_name": cname,
                                     "category": sec_category,
                                     "document_id": f"moodle-cm{cmid}-s{c.get('sortorder', fidx)}{doc_suffix}",
                                     "filename": sanitize_filename(fname)},
                                    file_path=dest,
                                )
                                report["ingest_stats"][st.split(":")[0]] = (
                                    report["ingest_stats"].get(st.split(":")[0], 0) + 1
                                )
                                if st.startswith("failed"):
                                    report["errors"].append(
                                        f"rag ingest failed: {shortname}/{fname} ({st})")
                        else:
                            report["ingest_stats"]["failed"] += 1
                            report["errors"].append(f"download failed: {shortname}/{fname}")
                        time.sleep(DOWNLOAD_DELAY)
                    continue

                # --- שאר הסוגים (forum, zoom, videostream, url, questionnaire...) ---
                # לא נמצרים ל-RAG (אין תוכן טקסטואלי זמין) — נרשמים לאינדקס בלבד
                materials_index[shortname]["items"].append({
                    "id": cmid, "name": mname, "modname": modname,
                    "kind": modname, "section": sec_title,
                    "url": m.get("url"),
                })
                fp = f"{modname}|{mname}|{json.dumps(m.get('dates') or [], sort_keys=True)}"
                if state["modules"].get(cmid) is None:
                    state["modules"][cmid] = {
                        "course": shortname, "name": mname, "modname": modname,
                        "kind": modname, "fingerprint": fp, "section": sec_title,
                    }

    if not dry_run:
        save_state(state)
        os.makedirs(os.path.dirname(INDEX_PATH), exist_ok=True)
        with open(INDEX_PATH, "w", encoding="utf-8") as f:
            json.dump(materials_index, f, ensure_ascii=False, indent=1)

    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    return report


def mark_guide_done(assign_id):
    state = load_state()
    if str(assign_id) in state["assignments"]:
        state["assignments"][str(assign_id)]["guide_generated"] = True
        save_state(state)
        print(f"OK: guide marked for assignment {assign_id}")
    else:
        print(f"WARN: assignment {assign_id} not in state", file=sys.stderr)
        sys.exit(1)


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--mark-guide":
        mark_guide_done(sys.argv[2])
        return
    dry_run = "--dry-run" in sys.argv
    base, token = load_env()
    try:
        report = sync(base, token, dry_run=dry_run)
    except RuntimeError as e:
        # שגיאת API (למשל טוקן לא חוקי) — מדווחים ב-report כדי ש-daily_check יתריע
        report = {
            "ran_at": datetime.now().isoformat(timespec="seconds"),
            "dry_run": dry_run, "new_assignments": [], "new_quizzes": [],
            "deadline_changes": [], "new_materials": [], "updated_materials": [],
            "ingest_stats": {"ingested": 0, "unchanged": 0, "failed": 0, "skipped": 0},
            "pending_guides": [], "errors": [str(e)],
        }
        with open(REPORT_PATH, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        print(json.dumps(report, ensure_ascii=False))
        sys.exit(2)

    summary = {
        "new_assignments": len(report["new_assignments"]),
        "new_quizzes": len(report["new_quizzes"]),
        "deadline_changes": len(report["deadline_changes"]),
        "new_materials": len(report["new_materials"]),
        "updated_materials": len(report["updated_materials"]),
        "ingest": report["ingest_stats"],
        "pending_guides": len(report["pending_guides"]),
        "errors": len(report["errors"]),
    }
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
