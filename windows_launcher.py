"""Start one local app, keep logs, and stop its child process on Ctrl+C."""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

import psutil
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)

load_dotenv(ROOT / ".env", override=False)
os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))
os.environ.setdefault("MPLCONFIGDIR", str(ROOT / ".cache" / "matplotlib"))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--stop", action="store_true")
    args = parser.parse_args()
    state = ROOT / ".local"
    state.mkdir(exist_ok=True)
    stop_file = state / "stop-request"
    process_file = state / "server-processes.json"
    url = "http://127.0.0.1:8791/"
    health = "http://127.0.0.1:8791/api/healthz"

    def record_processes(process):
        try:
            parent = psutil.Process(process.pid)
            rows = []
            for item in [parent, *parent.children(recursive=True)]:
                if "app.windows_server" in item.cmdline():
                    rows.append({"pid": item.pid, "created": item.create_time()})
            process_file.write_text(json.dumps(rows))
        except (psutil.Error, OSError):
            return

    def stop_owned_processes():
        try:
            rows = json.loads(process_file.read_text())
        except (OSError, ValueError):
            return
        for row in reversed(rows):
            try:
                item = psutil.Process(row["pid"])
                if (
                    abs(item.create_time() - row["created"]) < 0.01
                    and "app.windows_server" in item.cmdline()
                ):
                    item.terminate()
            except (psutil.Error, KeyError, TypeError):
                continue

    if args.stop:
        stop_file.touch()
        stop_owned_processes()
        print("Stop requested. The running launcher will close this app.")
        return

    def running():
        try:
            with urllib.request.urlopen(health, timeout=2) as response:
                return response.status == 200
        except (OSError, urllib.error.URLError):
            return False

    if running():
        print("Already running:", url)
        if not args.no_browser:
            webbrowser.open(url)
        return
    stop_file.unlink(missing_ok=True)
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    print("Starting Fintwit Web. First startup can take longer while models load.")
    print("Address:", url)
    print("Log:", logs / "windows-server.log")
    with (logs / "windows-server.log").open("a", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "app.windows_server"],
            cwd=ROOT,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            for _ in range(900):
                record_processes(process)
                if process.poll() is not None:
                    raise RuntimeError(
                        "The app stopped during startup. See logs/windows-server.log."
                    )
                if stop_file.exists():
                    return
                if running():
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Startup timed out. See logs/windows-server.log.")
            print("Ready. Press Ctrl+C here, or use Stop_APP.bat, to close the app.")
            if not args.no_browser:
                webbrowser.open(url)
            while process.poll() is None and not stop_file.exists():
                time.sleep(1)
        except KeyboardInterrupt:
            print("Stopping...")
        finally:
            if process.poll() is None:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            stop_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
