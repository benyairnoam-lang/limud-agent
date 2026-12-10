#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
telegram_send.py — שליחת הודעה/קובץ דרך בוט טלגרם.

שימוש:
  telegram_send.py "<טקסט>"                 # הודעת טקסט
  telegram_send.py "<טקסט>" <נתיב-קובץ>     # טקסט + קובץ מצורף (למשל PDF של מדריך)

קורא TELEGRAM_BOT_TOKEN ו-TELEGRAM_CHAT_ID מ-~/Study/.env — לעולם לא מדפיס אותם.
"""

import json
import os
import sys
import urllib.parse
import urllib.request
import uuid

ENV_PATH = os.path.expanduser("~/Study/.env")
TELEGRAM_LIMIT = 4096


def load_env():
    env = {}
    with open(ENV_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def api(token, method, data=None, files=None, retries=3):
    url = f"https://api.telegram.org/bot{token}/{method}"
    last_err = None
    for attempt in range(retries):
        try:
            return _api_once(url, data, files)
        except Exception as e:
            last_err = e
            if attempt < retries - 1:
                time.sleep(2 * (attempt + 1))
    raise last_err


def _api_once(url, data, files):
    if files:
        boundary = "----limud" + uuid.uuid4().hex
        body = bytearray()
        for k, v in (data or {}).items():
            body.extend(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
            )
        for k, path in files.items():
            fname = os.path.basename(path)
            with open(path, "rb") as f:
                content = f.read()
            body.extend(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"; "
                f"filename=\"{fname}\"\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
            )
            body.extend(content)
            body.extend(b"\r\n")
        body.extend(f"--{boundary}--\r\n".encode())
        req = urllib.request.Request(
            url, data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
    else:
        req = urllib.request.Request(url, urllib.parse.urlencode(data or {}).encode())
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def main():
    if len(sys.argv) < 2:
        print('Usage: telegram_send.py "<text>" [file]', file=sys.stderr)
        sys.exit(1)

    env = load_env()
    token = env.get("TELEGRAM_BOT_TOKEN")
    chat_id = env.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("TELEGRAM_NOT_CONFIGURED")
        sys.exit(2)

    text = sys.argv[1]
    chunks = [text[i:i + TELEGRAM_LIMIT - 100] for i in range(0, len(text), TELEGRAM_LIMIT - 100)] or [""]
    for chunk in chunks:
        resp = api(token, "sendMessage", {"chat_id": chat_id, "text": chunk})
        if not resp.get("ok"):
            print("SEND_FAILED:", resp.get("description"), file=sys.stderr)
            sys.exit(1)

    if len(sys.argv) > 2:
        path = os.path.expanduser(sys.argv[2])
        if not os.path.exists(path):
            print(f"FILE_NOT_FOUND: {path}", file=sys.stderr)
            sys.exit(1)
        resp = api(token, "sendDocument", {"chat_id": chat_id}, files={"document": path})
        if not resp.get("ok"):
            print("FILE_FAILED:", resp.get("description"), file=sys.stderr)
            sys.exit(1)

    print("OK")


if __name__ == "__main__":
    main()
