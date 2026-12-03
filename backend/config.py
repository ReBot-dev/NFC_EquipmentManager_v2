"""Configuration file. Edit these values for your environment.

Values can also be given as environment variables (for example through the
systemd EnvironmentFile /etc/equipment-manager.env), which keeps secrets such
as Slack tokens out of the repository.
"""

import os

# Google Sheets
CREDENTIALS_FILE = os.environ.get("CREDENTIALS_FILE", "service_account.json")
SPREADSHEET_NAME = os.environ.get("SPREADSHEET_NAME", "Equipment_Manager")
# Shown in the /help message so people can check their own records
SPREADSHEET_URL = os.environ.get("SPREADSHEET_URL", "")

# Server
HOST = "0.0.0.0"
PORT = 8000

# Slack notifications (all optional; leave empty to turn Slack off)
# Bot token (xoxb-...) with chat:write, users:read and users:read.email
SLACK_BOT_TOKEN = os.environ.get("SLACK_BOT_TOKEN", "")
# App-level token (xapp-...) with connections:write, for /help over Socket Mode
SLACK_APP_TOKEN = os.environ.get("SLACK_APP_TOKEN", "")
# Daily return reminder time, HH:MM in the server's local time
REMIND_TIME = os.environ.get("REMIND_TIME", "18:30")
# Where small state files (which reminders were already sent) are kept
STATE_DIR = os.environ.get("EM_STATE_DIR", "/var/lib/equipment-manager")
