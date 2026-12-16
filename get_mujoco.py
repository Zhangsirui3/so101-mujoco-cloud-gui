"""Optional checkout of the MuJoCo reference source for ZIP users."""

import subprocess
from pathlib import Path

URL = "https://github.com/google-deepmind/mujoco.git"
COMMIT = "1e2ca7803a7ad023c42911334c91758f4cc58436"

if __name__ == "__main__":
    dest = Path(__file__).resolve().parent / "upstream" / "mujoco"
    if dest.exists():
        current = subprocess.check_output(
            ["git", "-C", dest, "rev-parse", "HEAD"], text=True
        )
        if current.strip() != COMMIT:
            raise SystemExit("Existing checkout differs. No changes made.")
    else:
        subprocess.run(["git", "init", dest], check=True)
        subprocess.run(["git", "-C", dest, "remote", "add", "origin", URL], check=True)
        subprocess.run(
            ["git", "-C", dest, "fetch", "--depth=1", "origin", COMMIT], check=True
        )
        subprocess.run(["git", "-C", dest, "checkout", "--detach", COMMIT], check=True)
    print(dest, COMMIT)
