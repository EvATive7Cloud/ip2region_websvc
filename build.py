"""
Packaging script: Use PyInstaller to package app.py into a single exe
"""

import subprocess
import sys


def main():
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onefile",
        "--name=ip2region-websvc",
        "--clean",
        "app.py",
    ]

    print(f"execution command: {' '.join(cmd)}")
    subprocess.run(cmd, check=True)
    print("Packaging completed! output file: dist/ip2region-websvc.exe")


if __name__ == "__main__":
    main()
