"""The `solar-battery-app` command."""

import sys
from pathlib import Path

from streamlit.web import cli


def main() -> None:
    """Start the app on this machine only. Any arguments go on to Streamlit, and
    override the settings here.
    """
    sys.argv = [
        "streamlit",
        "run",
        str(Path(__file__).with_name("app.py")),
        "--server.address=localhost",
        # Without this, a first run stops to ask for an email address.
        "--server.showEmailPrompt=false",
        "--browser.gatherUsageStats=false",
        *sys.argv[1:],
    ]
    cli.main()
