"""Terminal entry point for Urban Assist.

Run with:  python main.py

Commands inside the chat:
  /help     show help
  /metrics  show live session metrics
  /exit     quit and print the final metrics
"""

from __future__ import annotations

import sys

from bot import UrbanAssistBot
from config import validate

# Windows terminals often default to cp1252, which crashes on the smart quotes
# and dashes models sometimes produce. Force UTF-8 so replies never break.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BANNER = """
==================================================
  Urban Assist  -  UrbanFix's website assistant
==================================================
Ask about products, services, careers or the website.
Type /help for commands, /exit to quit.
""".strip()

HELP = """
Commands:
  /help     Show this help.
  /metrics  Show session metrics (resolution, fallback, escalation, containment).
  /exit     Quit the bot.

Try asking:
  - What does Citiconn do?
  - Where can I see your contact details?
  - Do you have any job openings?
  - How much does event ticketing cost?
  - I want to book a demo for my municipality.
""".strip()


def main() -> int:
    # Stop early with a clear message if the API key is missing.
    try:
        validate()
    except RuntimeError as exc:
        print(f"Configuration error: {exc}")
        return 1

    bot = UrbanAssistBot()
    print(BANNER)

    while True:
        try:
            user_text = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not user_text:
            continue

        command = user_text.lower()
        if command in ("/exit", "/quit", "exit", "quit"):
            break
        if command == "/help":
            print(HELP)
            continue
        if command == "/metrics":
            print("\n" + bot.metrics_summary())
            continue

        reply = bot.handle(user_text)
        print(f"\nUrban Assist: {reply}")

    print("\n" + bot.metrics_summary())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
