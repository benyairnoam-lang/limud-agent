#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
telegram_setup.py — גילוי chat ID ושמירה ל-.env + שליחת הודעת בדיקה.

דרישה מוקדמת:
  1. TELEGRAM_BOT_TOKEN שורות ב-~/Study/.env
  2. המשתמש שלח הודעה (או לחץ Start) לבוט בטלגרם

מריצים: python3 telegram_setup.py
"""

import json
import os
import sys
import urllib.request

ENV_PATH = os.path.expanduser("~/Study/.env")


def load():
    env = {}
    with open(ENV_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def main():
    env = load()
    token = env.get("TELEGRAM_BOT_TOKEN")
    if not token:
        print("NO_TOKEN: הוסף טור TELEGRAM_BOT_TOKEN=<טוקן> ל-.env קודם")
        sys.exit(1)

    url = f"https://api.telegram.org/bot{token}/getUpdates"
    with urllib.request.urlopen(url, timeout=20) as r:
        data = json.load(r)
    if not data.get("ok"):
        print("API_ERROR:", data.get("description"))
        sys.exit(1)

    chats = {}
    for upd in data.get("result", []):
        msg = upd.get("message") or upd.get("my_chat_member") or {}
        chat = msg.get("chat")
        if chat and chat.get("type") == "private":
            chats[chat["id"]] = chat.get("first_name") or chat.get("username") or "?"

    if not chats:
        print("NO_CHATS: פתח את הבוט בטלגרם, לחץ Start / שלח הודעה כלשהי, ואז הרץ שוב")
        sys.exit(2)

    chat_id = list(chats.keys())[-1]  # הצ'אט הפרטי האחרון שבו פעלת

    # כתיבת TELEGRAM_CHAT_ID ל-.env (החלפה או הוספה)
    with open(ENV_PATH, encoding="utf-8") as f:
        lines = f.readlines()
    out, found = [], False
    for line in lines:
        if line.strip().startswith("TELEGRAM_CHAT_ID="):
            out.append(f"TELEGRAM_CHAT_ID={chat_id}\n")
            found = True
        else:
            out.append(line)
    if not found:
        if out and not out[-1].endswith("\n"):
            out.append("\n")
        out.append(f"TELEGRAM_CHAT_ID={chat_id}\n")
    with open(ENV_PATH, "w", encoding="utf-8") as f:
        f.writelines(out)
    os.chmod(ENV_PATH, 0o600)

    print(f"OK: chat_id={chat_id} ({chats[chat_id]}) נשמר ל-.env")

    # הודעת בדיקה
    import subprocess
    p = subprocess.run(
        ["python3", os.path.expanduser("~/Study/scripts/telegram_send.py"),
         "החיבור עובד! 🎉 מעכשיו התראות לימוד יגיעו לכאן — כולל מדריכי עבודה כקובצי PDF."],
        capture_output=True, text=True, timeout=30,
    )
    print("TEST:", p.stdout.strip() or p.stderr.strip())


if __name__ == "__main__":
    main()
