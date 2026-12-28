"""`alligator`: open the interface in the browser."""
import subprocess
import sys
from pathlib import Path


def main() -> None:
    app = Path(__file__).with_name("app.py")
    options = {
        # Only this computer can open it: there is no login.
        "server.address": "localhost",
        "server.showEmailPrompt": "false",
        "browser.gatherUsageStats": "false",
        "client.toolbarMode": "minimal",
        "theme.base": "light",
        "theme.primaryColor": "#d92d20",
        "theme.backgroundColor": "#ffffff",
        "theme.secondaryBackgroundColor": "#f7f7f7",
        "theme.textColor": "#1a1a1a",
    }
    command = [sys.executable, "-m", "streamlit", "run", str(app)]
    command += [f"--{k}={v}" for k, v in options.items()]
    try:
        sys.exit(subprocess.call(command + sys.argv[1:]))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
