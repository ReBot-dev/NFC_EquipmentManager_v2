"""Daily return reminders.

Once a day at REMIND_TIME, every loan whose return date is today or already
past gets one DM. Which loans were reminded on which day is kept in a small
JSON file, so a restart (the server reboots every night) never sends the same
reminder twice on one day.
"""

import datetime as dt
import json
import logging
import os
import re
import threading
import time

from slack_notify import due_today_message, overdue_message

log = logging.getLogger("equipment-manager.reminder")

DATE_PATTERN = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$")


def normalize_date(value) -> str:
    """'2026/1/5' or '2026-01-05' -> '2026-01-05'; anything else is returned as is."""
    s = str(value or "").strip()
    m = DATE_PATTERN.match(s)
    if not m:
        return s
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def loan_key(row: list) -> str:
    """登録日時|申請者|物品名 identifies one loan."""
    cells = [str(c).strip() for c in (list(row) + ["", "", "", ""])[:4]]
    return f"{cells[0]}|{cells[1]}|{cells[2]}"


class Reminder:
    def __init__(self, sheets, notifier, state_dir: str, remind_time: str = "17:00"):
        self.sheets = sheets
        self.notifier = notifier
        self.state_file = os.path.join(state_dir, "reminders.json")
        hh, mm = remind_time.split(":")
        self.remind_at = dt.time(int(hh), int(mm))
        self._thread = None
        self._stop = threading.Event()

    # --- State file ---

    def _load(self) -> dict:
        try:
            with open(self.state_file, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save(self, state: dict) -> None:
        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        tmp = self.state_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, self.state_file)

    # --- One run ---

    def run_once(self, today: dt.date | None = None) -> int:
        """Send due-today and overdue reminders. Returns how many DMs were sent."""
        if not self.notifier.enabled:
            return 0
        today_s = (today or dt.date.today()).isoformat()
        state = self._load()
        sent_keys = state.get("keys", []) if state.get("date") == today_s else []

        rows = self.sheets.get_borrow_rows()
        directory = None
        sent = 0
        for row in rows:
            row = list(row) + ["", "", "", ""]
            name, item, due = str(row[1]).strip(), str(row[2]).strip(), normalize_date(row[3])
            if not name or not item or not re.match(r"^\d{4}-\d{2}-\d{2}$", due) or due > today_s:
                continue
            key = loan_key(row)
            if key in sent_keys:
                continue
            directory = directory if directory is not None else self.sheets.get_employee_directory()
            text = due_today_message(item, due) if due == today_s else overdue_message(item, due)
            if self.notifier.notify_name(name, text, directory):
                sent_keys.append(key)
                sent += 1

        self._save({"date": today_s, "keys": sent_keys, "last_run": today_s})
        log.info("Return reminders sent: %d", sent)
        return sent

    # --- Daily schedule ---

    def due_now(self, now: dt.datetime) -> bool:
        """True once the reminder time has passed today and today's run has not happened yet."""
        return now.time() >= self.remind_at and self._load().get("last_run") != now.date().isoformat()

    def start(self) -> None:
        if self._thread or not self.notifier.enabled:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="reminder")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if self.due_now(dt.datetime.now()):
                    self.run_once()
            except Exception as e:
                log.warning("Reminder run failed: %s", e)
            self._stop.wait(60)
