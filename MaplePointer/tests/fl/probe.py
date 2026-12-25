"""Disposable Windows runner only. Open a fresh trial. Never load a user file."""
import ctypes as c
import os
import sys
import time
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from win32 import U, H, I, L, P, R, ENUM, api, title, identity, choices, Windows, Target, w
from engine import Pointer

U.SetProcessDpiAwarenessContext(-4)
api(U, "EnumChildWindows", I, H, ENUM, L)
api(U, "GetWindowRect", I, H, c.POINTER(R))
api(U, "GetCursorPos", I, c.POINTER(P))
out = Path("evidence")
out.mkdir(exist_ok=True)


def children(hwnd):
    result = []

    @ENUM
    def add(h, _):
        if U.IsWindowVisible(h):
            result.append(h)
        return 1
    U.EnumChildWindows(hwnd, add, 0)
    return result


def rect(h):
    r = R()
    U.GetWindowRect(h, c.byref(r))
    return (r.left, r.top, r.right-r.left, r.bottom-r.top)


def describe(t, prefix):
    r = R()
    U.GetClientRect(t.hwnd, c.byref(r))
    print(prefix, t.kind, ascii(title(t.hwnd)[:85]), rect(t.hwnd),
          "enabled", bool(U.IsWindowEnabled(t.hwnd)), "active", U.GetForegroundWindow() == t.hwnd)
    info = [(identity(h)[2], rect(h), title(h)[:52]) for h in children(t.hwnd)]
    print("children", len(info), ascii(info[:14]))
    (out / (prefix+".txt")).write_text("\n".join(str(x) for x in info), encoding="utf-8")
    if 0 < r.right*r.bottom < 12000000:
        for flag in (3,1):
            image = Windows()._capture_once(t, (r.right,r.bottom), flag)
            if image:
                (out / (prefix+".png")).write_bytes(image)
                break


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise SystemExit("Only runs on GitHub-hosted Windows runners")
    app = Path(os.environ["FL_APP"])
    proc = subprocess.Popen([str(app)], cwd=app.parent)
    print("FL process", proc.pid)
    last = None
    for i in range(15):
        time.sleep(2)
        items = [t for t in choices() if t.pid == proc.pid]
        current = [(t.kind, t.title[:70]) for t in items]
        if current != last:
            print(i*2+2, "s", ascii(current))
            last = current
        if proc.poll() is not None:
            print("Exit", proc.returncode)
            break
    for k,t in enumerate(items[:8]):
        describe(t, "fl-%02d" % k)
    if not items:
        print("No eligible FL window; did not interact.")
        return
    print("Initial state observed. No mouse messages sent.")


if __name__ == "__main__":
    main()
