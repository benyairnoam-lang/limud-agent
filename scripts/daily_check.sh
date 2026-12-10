#!/bin/zsh
# daily_check.sh — מחזור בדיקה יומי: בריאות RAG + סנכרון Moodle + התראת macOS
# רץ אוטומטית פעם ב-24 שעות (OpenCode automation) או ידנית.
# קריאה בלבד ל-Moodle — אף פריט לא מוגש, אף שאלון לא נפתח.
set -uo pipefail

STUDY="$HOME/Study"
LOG="$STUDY/logs/daily_check.log"
REPORT="$STUDY/state/last_report.json"
RAG_SH="$STUDY/scripts/rag.sh"
RAG_DIR="/Applications/noam/אתר סמסטר/rag-service"

mkdir -p "$STUDY/logs" "$STUDY/state"
{
  echo ""
  echo "===== $(date '+%Y-%m-%d %H:%M:%S') daily check ====="
} >> "$LOG"

# 1) בריאות RAG — אם כיבוי, מנסה להפעיל שוב
if ! curl -fsS -m 5 http://127.0.0.1:8100/health >/dev/null 2>&1; then
  echo "RAG not healthy — attempting docker compose up" >> "$LOG"
  (cd "$RAG_DIR" && docker compose up -d) >> "$LOG" 2>&1 || true
  sleep 25
  if ! curl -fsS -m 5 http://127.0.0.1:8100/health >/dev/null 2>&1; then
    osascript -e 'display notification "שירות ה-RAG לא מגיב — בדוק docker" with title "⚠️ limud" sound name "Basso"' 2>/dev/null || true
    echo "RAG still down — aborting sync" >> "$LOG"
    exit 1
  fi
fi

# 2) סנכרון Moodle (קריאה בלבד)
python3 "$STUDY/scripts/moodle_sync.py" >> "$LOG" 2>&1
SYNC_EXIT=$?

# 3) התראה לפי הדוח
python3 << 'PYEOF' >> "$LOG" 2>&1
import json, subprocess, os

report_path = os.path.expanduser("~/Study/state/last_report.json")
try:
    with open(report_path, encoding="utf-8") as f:
        r = json.load(f)
except Exception as e:
    print("report unreadable:", e)
    raise SystemExit(0)

def notify(title, body, sound="Glass"):
    script = f'display notification "{body}" with title "{title}" sound name "{sound}"'
    try:
        subprocess.run(["osascript", "-e", script], check=False,
                       capture_output=True, timeout=15)
    except Exception as e:
        print("notify failed:", e)
    # דחיפה לטלגרם (אם מוגדר) — שקט אם לא
    try:
        p = subprocess.run(
            ["python3", os.path.expanduser("~/Study/scripts/telegram_send.py"),
             f"{title}\n{body}"],
            capture_output=True, text=True, timeout=40)
        if p.stdout.strip() == "OK":
            print("telegram push sent")
        elif "TELEGRAM_NOT_CONFIGURED" in (p.stdout + p.stderr):
            pass
        else:
            print("telegram push failed:", (p.stdout + p.stderr).strip()[:200])
    except Exception as e:
        print("telegram push error:", e)

errors = r.get("errors") or []
token_err = [e for e in errors if "invalidtoken" in e.lower() or "accesstemplates" in e.lower()
             or "token" in e.lower()]

if token_err:
    notify("⚠️ Moodle BGU", "הטוקן נדחה — צריך ליצור טוקן חדש", "Basso")
    print("token error notification sent")
elif r.get("new_assignments"):
    n = len(r["new_assignments"])
    names = "; ".join(a["name"][:60] for a in r["new_assignments"][:3])
    if n > 3:
        names += f" ועוד {n-3}"
    notify(f"📚 {n} עבודות חדשות ב-Moodle", names, "Glass")
    print(f"new assignments notification sent ({n})")
elif r.get("new_quizzes") or r.get("deadline_changes"):
    parts = []
    if r.get("new_quizzes"):
        parts.append(f"{len(r['new_quizzes'])} שאלונים חדשים")
    if r.get("deadline_changes"):
        parts.append(f"{len(r['deadline_changes'])} שינויי דדליין")
    notify("📝 עדכון ב-Moodle", " ו ".join(parts), "Glass")
    print("quiz/deadline notification sent")
elif r.get("new_materials"):
    n = len(r["new_materials"])
    notify("📄 חומרים חדשים ב-Moodle", f"{n} פריטים נוספו והוזרקו ל-RAG", "Glass")
    print(f"new materials notification sent ({n})")
elif errors:
    notify("⚠️ Moodle BGU", f"שגיאות בסנכרון: {len(errors)}", "Basso")
    print("generic error notification sent")
else:
    print("nothing new — no notification (as designed)")

print("report summary:", json.dumps({
    "new_assignments": len(r.get("new_assignments", [])),
    "new_quizzes": len(r.get("new_quizzes", [])),
    "deadline_changes": len(r.get("deadline_changes", [])),
    "new_materials": len(r.get("new_materials", [])),
    "ingest": r.get("ingest_stats"),
    "pending_guides": len(r.get("pending_guides", [])),
    "errors": len(errors),
}, ensure_ascii=False))
PYEOF

echo "daily check done (exit=$SYNC_EXIT)" >> "$LOG"
exit $SYNC_EXIT
