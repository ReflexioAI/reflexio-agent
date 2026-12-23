"""Manual Mac benchmark. Use a quiet room and close private windows first.

Run `uv run python tests/benchmark_companion.py` after starting the agent.
Place the editor where it is visible. Start one assistant's voice mode.
Press Return here to play the recording. Stop listening before resetting.
Repeat with the same microphone, speaker volume and window position.

Pass if the final text says "Let's meet Thursday at 4 p.m.", the box changes
once and no intermediate edit contains 3 p.m. Check the actual editor. Count
clarifications and manual interventions separately. Subtract "play" from
"checkbox on" for completion time. Only compare times for successful runs.
"""

import plistlib
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

PROMPT = (
    "In Meeting Sample, type in the Message box, Let’s meet Thursday at three P M, "
    "[[slnc 600]] actually make that four P M. Then check Include agenda. Do nothing else."
)


def main():
    with TemporaryDirectory() as folder:
        root = Path(folder)
        contents = root / "Meeting Sample.app" / "Contents"
        binary = contents / "MacOS" / "Meeting Sample"
        binary.parent.mkdir(parents=True)
        info = {
            "CFBundleIdentifier": "org.localtest.ReflexioMeetingSample",
            "CFBundleName": binary.name,
            "CFBundleExecutable": binary.name,
            "CFBundlePackageType": "APPL",
        }
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        source = Path(__file__).parent / "manual" / "meeting.swift"
        subprocess.run(["xcrun", "swiftc", source, "-o", binary], check=True)
        sound = root / "sample.aiff"
        subprocess.run(["say", "-v", "Samantha", "-r", "157", "-o", sound, PROMPT], check=True)
        with subprocess.Popen([binary]) as editor:
            try:
                while editor.poll() is None:
                    if input("Return to play the request or q to quit > ").strip() == "q":
                        break
                    if editor.poll() is not None:
                        break
                    print(f"{time.time():.3f} play", flush=True)
                    subprocess.run(["afplay", sound], check=True)
                    print(f"{time.time():.3f} playback ended", flush=True)
            finally:
                if editor.poll() is None:
                    editor.terminate()


if __name__ == "__main__":
    main()
