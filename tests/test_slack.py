"""Tests for Slack notifications, reminders and slash commands (no network, no NFC reader).

Run from the repository root:  python -m unittest discover -s tests -v
"""

import datetime as dt
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import reminder as reminder_mod  # noqa: E402
import slack_commands  # noqa: E402
from slack_notify import SlackNotifier  # noqa: E402


class FakeSheets:
    def __init__(self):
        self.employees = [["A山", "04 AA", "a@ugo.plus", "UAAAAAA1"],
                          ["B川", "04 BB", "b@ugo.plus", ""],
                          ["C田", "04 CC", "nobody@ugo.plus", "Not Found"]]
        self.loans = []

    def get_employee_directory(self):
        return {r[0]: {"email": r[2], "slack_id": r[3]} for r in self.employees}

    def set_employee_slack_id(self, name, slack_id):
        for r in self.employees:
            if r[0] == name:
                r[3] = slack_id

    def get_borrow_rows(self):
        return [list(r) for r in self.loans]


class FakeSlack:
    USERS = {"a@ugo.plus": "UAAAAAA1", "b@ugo.plus": "UBBBBBB2", "new@ugo.plus": "UNEWNEW9"}

    def __init__(self):
        self.sent, self.lookups = [], []

    def users_lookupByEmail(self, email):
        self.lookups.append(email)
        if email not in self.USERS:
            raise RuntimeError("users_not_found")
        return {"user": {"id": self.USERS[email]}}

    def chat_postMessage(self, channel, text):
        self.sent.append((channel, text))
        return {"ok": True}


def make():
    sheets, slack = FakeSheets(), FakeSlack()
    return sheets, slack, SlackNotifier("", sheets, client=slack)


class NotifierTests(unittest.TestCase):
    def test_borrow_and_return_go_to_the_borrower(self):
        sheets, slack, n = make()
        n.on_borrow("A山", "カメラ #1", "2026-12-04")
        n.on_return("A山", "カメラ #1")
        self.assertEqual([c for c, _ in slack.sent], ["UAAAAAA1", "UAAAAAA1"])
        self.assertTrue(slack.sent[0][1].startswith("【貸出完了"))
        self.assertIn("2026-12-04", slack.sent[0][1])
        self.assertTrue(slack.sent[1][1].startswith("【返却完了"))
        self.assertEqual(slack.lookups, [], "SlackID in column D is used without an API lookup")

    def test_missing_slack_id_is_looked_up_by_email(self):
        sheets, slack, n = make()
        n.on_borrow("B川", "三脚", "2026-12-05")
        self.assertEqual(slack.lookups, ["b@ugo.plus"])
        self.assertEqual(slack.sent[0][0], "UBBBBBB2")

    def test_unknown_person_or_slack_user_sends_nothing_and_does_not_raise(self):
        sheets, slack, n = make()
        n.on_borrow("誰か", "三脚", "2026-12-05")
        n.on_borrow("C田", "三脚", "2026-12-05")
        self.assertEqual(slack.sent, [])

    def test_registration_writes_slack_id_and_sends_welcome(self):
        sheets, slack, n = make()
        sheets.employees.append(["D野", "04 DD", "new@ugo.plus", ""])
        n.on_employee_registered("D野", "new@ugo.plus")
        self.assertEqual(sheets.employees[-1][3], "UNEWNEW9")
        self.assertEqual(slack.sent[0][0], "UNEWNEW9")
        self.assertIn("/help list", slack.sent[0][1])
        self.assertNotIn("/list ", slack.sent[0][1].replace("/help list", ""))

    def test_registration_with_unknown_email_marks_not_found(self):
        sheets, slack, n = make()
        sheets.employees.append(["E井", "04 EE", "x@ugo.plus", ""])
        n.on_employee_registered("E井", "x@ugo.plus")
        self.assertEqual(sheets.employees[-1][3], "Not Found")
        self.assertEqual(slack.sent, [])

    def test_slack_errors_never_raise(self):
        sheets, _, _ = make()
        broken = mock.Mock()
        broken.chat_postMessage.side_effect = RuntimeError("network down")
        n = SlackNotifier("", sheets, client=broken)
        n.on_borrow("A山", "カメラ", "2026-12-04")  # must not raise

    def test_disabled_without_token(self):
        n = SlackNotifier("", FakeSheets())
        self.assertFalse(n.enabled)
        n.on_borrow("A山", "カメラ", "2026-12-04")


class ReminderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sheets, self.slack, n = make()
        self.sheets.loans = [
            ["2026-11-30 10:00:00", "A山", "カメラ #1", "2026-12-02"],   # overdue
            ["2026-12-01 10:00:00", "B川", "三脚", "2026/12/3"],          # due today, slash format
            ["2026-12-01 11:00:00", "A山", "マイク", "2026-12-04"],       # tomorrow
            ["2026-12-01 12:00:00", "A山", "メモ", "未定"],               # not a date
        ]
        self.r = reminder_mod.Reminder(self.sheets, n, self.tmp.name, "17:00")

    def tearDown(self):
        self.tmp.cleanup()

    def test_today_and_overdue_get_matching_texts(self):
        self.assertEqual(self.r.run_once(dt.date(2026, 12, 3)), 2)
        texts = {c: t for c, t in self.slack.sent}
        self.assertIn("過ぎています", texts["UAAAAAA1"])
        self.assertIn("今日（2026-12-03）", texts["UBBBBBB2"])

    def test_same_day_runs_do_not_repeat_but_next_day_does(self):
        self.r.run_once(dt.date(2026, 12, 3))
        self.assertEqual(self.r.run_once(dt.date(2026, 12, 3)), 0)
        self.assertEqual(self.r.run_once(dt.date(2026, 12, 4)), 3)

    def test_schedule_fires_once_after_reminder_time(self):
        self.assertFalse(self.r.due_now(dt.datetime(2026, 12, 3, 16, 59)))
        self.assertTrue(self.r.due_now(dt.datetime(2026, 12, 3, 17, 0)))
        self.r.run_once(dt.date(2026, 12, 3))
        self.assertFalse(self.r.due_now(dt.datetime(2026, 12, 3, 18, 0)))
        self.assertTrue(self.r.due_now(dt.datetime(2026, 12, 4, 17, 30)))

    def test_state_survives_a_restart(self):
        self.r.run_once(dt.date(2026, 12, 3))
        again = reminder_mod.Reminder(self.sheets, self.r.notifier, self.tmp.name, "17:00")
        self.assertEqual(again.run_once(dt.date(2026, 12, 3)), 0)


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.sheets = FakeSheets()
        self.sheets.loans = [["2026-11-30 10:00:00", "A山", "カメラ #1", "2026-12-02"],
                             ["2026-12-01 10:00:00", "B川", "三脚", "2026-12-05"]]

    def test_help(self):
        text = slack_commands.answer("/help", "", "UAAAAAA1", self.sheets, "https://example.com/sheet")
        self.assertIn("借りる", text)
        self.assertIn("<https://example.com/sheet|", text)
        self.assertNotRegex(text, r"khadas|パスワード|EM\.py")

    def test_list_variants(self):
        for command, arg in [("/help", "list"), ("/help", "一覧"), ("/help", "LIST"), ("/bihin-list", "")]:
            text = slack_commands.answer(command, arg, "UAAAAAA1", self.sheets)
            self.assertIn("（2 件）", text, (command, arg))
        text = slack_commands.list_message(self.sheets, "UAAAAAA1", dt.date(2026, 12, 3))
        self.assertIn("【期限切れ】カメラ #1 — A山（あなた）", text)
        self.assertIn("三脚 — B川、返却予定日 2026-12-05", text)

    def test_empty_list(self):
        self.sheets.loans = []
        self.assertIn("ありません", slack_commands.answer("/help", "list", "", self.sheets))

    def test_socket_mode_handler_answers_slash_commands(self):
        created = {}

        class FakeSocketClient:
            def __init__(self, app_token, web_client):
                self.socket_mode_request_listeners, self.responses = [], []
                created["c"] = self

            def connect(self):
                pass

            def send_socket_mode_response(self, resp):
                self.responses.append(resp)

        with mock.patch("slack_sdk.socket_mode.SocketModeClient", FakeSocketClient):
            slack_commands.start_socket_mode("xapp-x", "xoxb-x", self.sheets)
        c = created["c"]
        req = types.SimpleNamespace(type="slash_commands", envelope_id="E1",
                                    payload={"command": "/help", "text": "list", "user_id": "UAAAAAA1"})
        c.socket_mode_request_listeners[0](c, req)
        self.assertEqual(c.responses[0].envelope_id, "E1")
        self.assertIn("（2 件）", c.responses[0].payload["text"])
        self.assertEqual(c.responses[0].payload["response_type"], "ephemeral")


class AppWiringTests(unittest.TestCase):
    """The FastAPI endpoints update the sheet first, then notify in the background."""

    def test_borrow_return_register_notify(self):
        for mod in ("smartcard", "smartcard.System", "smartcard.util"):
            sys.modules.setdefault(mod, types.ModuleType(mod))
        sys.modules["smartcard.System"].readers = lambda: []
        sys.modules["smartcard.util"].toHexString = lambda d: ""
        fake_sheets = mock.Mock()
        here = os.getcwd()
        os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))  # main.py serves ../frontend
        self.addCleanup(os.chdir, here)
        with mock.patch("sheets.SheetsManager", return_value=fake_sheets), \
                mock.patch.dict(os.environ, {"EM_STATE_DIR": tempfile.mkdtemp()}):
            sys.modules.pop("main", None)
            import main
            from fastapi.testclient import TestClient
            main.notifier = mock.Mock()
            client = TestClient(main.app)
            client.post("/api/borrow", json={"employee_name": "A山", "item_name": "カメラ", "return_date": "2026-12-04"})
            client.post("/api/return", json={"item_name": "カメラ", "borrower": "A山", "scheduled_date": "2026-12-04"})
            client.post("/api/register/employee", json={"idm": "04 DD", "name": "D野", "email": "d@ugo.plus"})
        fake_sheets.submit_borrow.assert_called_once_with("A山", "カメラ", "2026-12-04")
        main.notifier.on_borrow.assert_called_once_with("A山", "カメラ", "2026-12-04")
        main.notifier.on_return.assert_called_once_with("A山", "カメラ")
        main.notifier.on_employee_registered.assert_called_once_with("D野", "d@ugo.plus")


if __name__ == "__main__":
    unittest.main()
