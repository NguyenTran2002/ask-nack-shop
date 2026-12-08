"""Record real-time frames of a page with headless Chrome over the DevTools protocol.

Headless Chrome's virtual time (what shoot.sh uses) does not advance animations that JavaScript
starts, so motion is checked here, in real time, frame by frame.

usage:
  uv run --with websockets python web/scripts/record_motion.py URL PREFIX t1,t2,... \
      [--size WxH] [--reduce] [--click SELECTOR@ms ...]

Frames are taken at the given milliseconds after the page has loaded, plus optional clicks at given
times (for example `--click .place@500 .continue@4000`). `--reduce` emulates
prefers-reduced-motion. The size defaults to 1440x856, the app's screenshot size. CHROME overrides
the browser path. Each frame is written to PREFIX-<ms>.png and its real timing is printed.
"""

import argparse
import asyncio
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

import websockets

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def parse_size(text: str) -> tuple[int, int]:
    try:
        width, height = (int(part) for part in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError("size must look like 1440x856") from None
    return width, height


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("url")
    parser.add_argument("prefix", help="output path prefix; frames are PREFIX-<ms>.png")
    parser.add_argument("times", help="comma-separated milliseconds after load, e.g. 0,500,1500")
    parser.add_argument("--size", type=parse_size, default=(1440, 856), metavar="WxH")
    parser.add_argument(
        "--reduce", action="store_true", help="emulate prefers-reduced-motion: reduce"
    )
    parser.add_argument("--click", nargs="+", action="extend", default=[], metavar="SELECTOR@ms")
    args = parser.parse_args()
    args.times = [int(t) for t in args.times.split(",")]
    clicks = []
    for item in args.click:
        selector, sep, at = item.rpartition("@")
        if not sep or not at.isdigit():
            parser.error(f"--click wants SELECTOR@ms, got {item!r}")
        clicks.append((int(at), selector))
    args.click = clicks
    return args


async def record(args: argparse.Namespace) -> None:
    port = free_port()
    profile = tempfile.mkdtemp()
    width, height = args.size
    proc = subprocess.Popen(
        [
            CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
            f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
            f"--window-size={width},{height}", "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )  # fmt: skip
    try:
        tabs = None
        for _ in range(100):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
                break
            except OSError:
                time.sleep(0.1)
        if tabs is None:
            sys.exit("record_motion.py: Chrome did not start")
        ws_url = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
        async with websockets.connect(ws_url, max_size=50_000_000) as ws:
            counter = 0

            async def cmd(method: str, **params):
                nonlocal counter
                counter += 1
                mine = counter
                await ws.send(json.dumps({"id": mine, "method": method, "params": params}))
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get("id") == mine:
                        if "error" in msg:
                            sys.exit(f"record_motion.py: {method} failed: {msg['error']}")
                        return msg.get("result", {})

            await cmd("Page.enable")
            await cmd(
                "Emulation.setDeviceMetricsOverride",
                width=width, height=height, deviceScaleFactor=1, mobile=False,
            )  # fmt: skip
            if args.reduce:
                await cmd(
                    "Emulation.setEmulatedMedia",
                    features=[{"name": "prefers-reduced-motion", "value": "reduce"}],
                )
            await cmd("Page.navigate", url=args.url)
            await asyncio.sleep(1.6)  # fonts and first paint
            t0 = time.monotonic()
            events = sorted(
                [(at, "click", sel) for at, sel in args.click]
                + [(t, "shot", "") for t in args.times]
            )
            for at, kind, selector in events:
                wait = at / 1000 - (time.monotonic() - t0)
                if wait > 0:
                    await asyncio.sleep(wait)
                if kind == "click":
                    found = await cmd(
                        "Runtime.evaluate",
                        expression=f"!!document.querySelector({json.dumps(selector)})"
                        f" && (document.querySelector({json.dumps(selector)}).click(), true)",
                    )
                    if not found.get("result", {}).get("value"):
                        print(f"warning: no element matches {selector} at {at} ms", file=sys.stderr)
                else:
                    real = int((time.monotonic() - t0) * 1000)
                    shot = await cmd("Page.captureScreenshot", format="png")
                    path = f"{args.prefix}-{at:05d}.png"
                    with open(path, "wb") as out:
                        out.write(base64.b64decode(shot["data"]))
                    print(f"{path} (taken at {real} ms)")
    finally:
        proc.terminate()
        proc.wait()
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(record(parse_args()))
