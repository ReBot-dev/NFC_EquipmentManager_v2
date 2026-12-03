"""Slack direct-message notifications.

Replaces the old Google Apps Script so that notifications do not depend on
any personal Google account. All Slack errors are logged and swallowed: a
failed notification must never break a borrow or return.
"""

import logging
import re

log = logging.getLogger("equipment-manager.slack")

SLACK_ID_PATTERN = re.compile(r"^[UW][A-Z0-9]{5,}$")


# --- Message texts ---

def registration_message() -> str:
    return (
        "【登録完了(Registration completed)】\n"
        "社員証の登録が完了しました。以後、備品の貸出・返却の通知や返却のお願いがこの DM に届きます。\n"
        "使い方は /help 、今貸し出されている物の一覧は /help list と送ると表示されます。\n"
        "Your employee ID card has been registered. Loan, return and reminder notices will be sent to this DM.\n"
        "Send /help for instructions, or /help list for items currently checked out."
    )


def borrow_message(item: str, due: str) -> str:
    return f"【貸出完了(Checked out)】\n・物品名: {item}\n・返却予定日: {due}"


def return_message(item: str) -> str:
    return (
        f"【返却完了(Returned)】\n・物品名: {item}\n"
        "ご返却ありがとうございました。\nThank you for returning the item."
    )


def due_today_message(item: str, due: str) -> str:
    return (
        f"【返却催促(Return reminder)】\n「{item}」は今日（{due}）が返却予定日です。"
        "返却してからの帰宅をお願いします。続けて借りる場合は、もう一度貸出登録をしてください。\n"
        f'"{item}" is due today ({due}). Please return it before going home. '
        "To keep borrowing, register the loan again."
    )


def overdue_message(item: str, due: str) -> str:
    return (
        f"【返却催促(Return reminder)】\n「{item}」の返却予定日（{due}）を過ぎています。"
        "続けて借りる場合は、もう一度貸出登録をしてください。\n"
        f'The return date ({due}) for "{item}" has passed. To keep borrowing, register the loan again.'
    )


class SlackNotifier:
    """Sends DMs to employees, looking them up by name in 社員マスタ."""

    def __init__(self, token: str, sheets, client=None):
        self.sheets = sheets
        self.client = client
        if self.client is None and token:
            from slack_sdk import WebClient
            self.client = WebClient(token=token, timeout=15)

    @property
    def enabled(self) -> bool:
        return self.client is not None

    # --- Low-level Slack calls ---

    def lookup_slack_id(self, email: str) -> str | None:
        if not self.enabled or not email:
            return None
        try:
            res = self.client.users_lookupByEmail(email=email)
            return res["user"]["id"]
        except Exception as e:  # SlackApiError (users_not_found etc.) or network
            log.warning("Slack ID lookup failed for %s: %s", email, e)
            return None

    def send_dm(self, slack_id: str, text: str) -> bool:
        if not self.enabled or not slack_id:
            return False
        try:
            self.client.chat_postMessage(channel=slack_id, text=text)
            return True
        except Exception as e:
            log.warning("Slack DM to %s failed: %s", slack_id, e)
            return False

    # --- Lookups through 社員マスタ ---

    def slack_id_for_name(self, name: str, directory: dict | None = None) -> str | None:
        directory = directory if directory is not None else self.sheets.get_employee_directory()
        entry = directory.get((name or "").strip())
        if not entry:
            log.warning("Employee not found in 社員マスタ: %s", name)
            return None
        if SLACK_ID_PATTERN.match(entry.get("slack_id", "")):
            return entry["slack_id"]
        return self.lookup_slack_id(entry.get("email", ""))

    def notify_name(self, name: str, text: str, directory: dict | None = None) -> bool:
        if not self.enabled:
            return False
        try:
            slack_id = self.slack_id_for_name(name, directory)
        except Exception as e:
            log.warning("Could not read 社員マスタ: %s", e)
            return False
        return self.send_dm(slack_id, text) if slack_id else False

    # --- Events (called in the background after the sheet is updated) ---

    def on_employee_registered(self, name: str, email: str) -> None:
        if not self.enabled:
            return
        slack_id = self.lookup_slack_id(email)
        try:
            self.sheets.set_employee_slack_id(name, slack_id or "Not Found")
        except Exception as e:
            log.warning("Could not write SlackID for %s: %s", name, e)
        if slack_id:
            self.send_dm(slack_id, registration_message())

    def on_borrow(self, name: str, item: str, due: str) -> None:
        self.notify_name(name, borrow_message(item, due))

    def on_return(self, borrower: str, item: str) -> None:
        self.notify_name(borrower, return_message(item))
