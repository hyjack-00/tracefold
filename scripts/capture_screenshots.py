#!/usr/bin/env python3
"""Headless Chromium screenshot & interactive state verification harness."""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
import urllib.request
from typing import List, Optional


def find_chrome() -> str:
    candidates = [
        os.path.expanduser("~/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome"),
        *glob.glob(os.path.expanduser("~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome")),
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for c in candidates:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    raise FileNotFoundError("No Chromium/Chrome binary found.")


def capture_static(html_path: str, out_png: str, width: int = 1440, height: int = 900) -> None:
    chrome = find_chrome()
    url = "file://" + os.path.abspath(html_path)
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    cmd = [
        chrome,
        "--headless=new",
        "--no-sandbox",
        "--disable-gpu",
        "--hide-scrollbars",
        f"--window-size={width},{height}",
        "--virtual-time-budget=2500",
        f"--screenshot={os.path.abspath(out_png)}",
        url,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0 or not os.path.isfile(out_png):
        raise RuntimeError(f"Screenshot failed ({res.returncode}): {res.stderr}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture headless Chromium screenshots of trace_viewer HTML.")
    parser.add_argument("html", help="Path to generated HTML file.")
    parser.add_argument("--out-dir", default="screenshots", help="Output directory for PNGs.")
    parser.add_argument("--prefix", default="iter", help="Filename prefix.")
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    args = parser.parse_args()

    out = os.path.join(args.out_dir, f"{args.prefix}_{args.width}x{args.height}.png")
    capture_static(args.html, out, args.width, args.height)
    print(f"Saved screenshot: {out} ({os.path.getsize(out) // 1024} KB)")


if __name__ == "__main__":
    main()
