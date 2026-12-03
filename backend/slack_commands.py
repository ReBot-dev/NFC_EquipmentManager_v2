"""Slack slash commands (/help, /help list) over Socket Mode.

Socket Mode opens an outgoing connection from the server to Slack, so the
commands work even though the server sits on the office LAN with no public URL.
"""

import datetime as dt
import logging
import re

from reminder import normalize_date
from slack_notify import SLACK_ID_PATTERN

log = logging.getLogger("equipment-manager.slack")

LIST_WORDS = re.compile(r"^(list|一覧|リスト)$", re.IGNORECASE)


def help_message(spreadsheet_url: str = "") -> str:
    sheet = (f"<{spreadsheet_url}|スプレッドシート「Equipment_Manager」>"
             if spreadsheet_url else "スプレッドシート「Equipment_Manager」")
    return "\n".join([
        "*備品管理システムの使い方*",
        "・操作：矢印キーか Tab で選び、Enter で決定します。Esc でメイン画面に戻ります。",
        "・借りる：「貸出 / 返却 / 登録」を押し、社員証と物品のタグを続けてかざして、返却日を選びます。",
        "・返す：「貸出 / 返却 / 登録」を押し、物品のタグをかざして「はい」を選びます。",
        "・初めての社員証や新しい物品：かざすと登録画面が出るので、その場で登録します。",
        "・通知：貸出と返却の完了、返却予定日の催促がこの DM に届きます。届かないときは、社員マスタのメールアドレスを確かめてください。",
        "・今貸し出されている物の一覧：/help list と送ると表示します。",
        f"・登録内容の確認や履歴：{sheet}",
        "・不具合の報告：画面の「不具合報告」から送れます。",
        "・画面が消えている、動かないとき：端末の電源を入れ直すと、自動で画面が開きます。"
        "それでも直らなければ管理者に連絡してください。",
    ])


def list_message(sheets, requester_slack_id: str = "", today: dt.date | None = None) -> str:
    today_s = (today or dt.date.today()).isoformat()
    me = None
    for name, entry in sheets.get_employee_directory().items():
        if SLACK_ID_PATTERN.match(entry.get("slack_id", "")) and entry["slack_id"] == requester_slack_id:
            me = name

    items = []
    for row in sheets.get_borrow_rows():
        row = list(row) + ["", "", "", ""]
        name, item, due = str(row[1]).strip(), str(row[2]).strip(), normalize_date(row[3])
        if name and item:
            items.append((due, item, name))
    if not items:
        return "今、貸し出されている物品はありません。"

    items.sort()
    lines = [f"*貸出中の物品（{len(items)} 件）*"]
    for due, item, name in items:
        mark = "【期限切れ】" if re.match(r"^\d{4}-\d{2}-\d{2}$", due) and due < today_s else ""
        who = f"{name}（あなた）" if name == me else name
        lines.append(f"・{mark}{item} — {who}、返却予定日 {due}")
    return "\n".join(lines)


def answer(command: str, text: str, user_id: str, sheets, spreadsheet_url: str = "") -> str:
    """Text to show for a slash command. /help list, /help 一覧 or any command ending in 'list' shows the list."""
    wants_list = command.lower().endswith("list") or bool(LIST_WORDS.match((text or "").strip()))
    try:
        return list_message(sheets, user_id) if wants_list else help_message(spreadsheet_url)
    except Exception as e:
        log.warning("Slash command failed: %s", e)
        return "処理中にエラーが起きました。管理者に連絡してください。"


def start_socket_mode(app_token: str, bot_token: str, sheets, spreadsheet_url: str = ""):
    """Connect to Slack and answer slash commands in a background thread. Returns the client."""
    from slack_sdk import WebClient
    from slack_sdk.socket_mode import SocketModeClient
    from slack_sdk.socket_mode.request import SocketModeRequest
    from slack_sdk.socket_mode.response import SocketModeResponse

    client = SocketModeClient(app_token=app_token, web_client=WebClient(token=bot_token))

    def handle(c: SocketModeClient, req: SocketModeRequest):
        if req.type != "slash_commands":
            c.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
            return
        p = req.payload
        text = answer(p.get("command", ""), p.get("text", ""), p.get("user_id", ""), sheets, spreadsheet_url)
        c.send_socket_mode_response(SocketModeResponse(
            envelope_id=req.envelope_id, payload={"response_type": "ephemeral", "text": text}))

    client.socket_mode_request_listeners.append(handle)
    client.connect()
    log.info("Slack Socket Mode connected")
    return client
