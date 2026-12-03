"""Run the Windows Muse bridge recovery check without creating a console."""

import os
from pathlib import Path
import subprocess


if __name__ == "__main__":
    launcher = Path(__file__).with_name("start_local_bridge.ps1")
    powershell = (
        Path(os.environ["SystemRoot"])
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )
    result = subprocess.run(
        [str(powershell), "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(launcher)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    raise SystemExit(result.returncode)
