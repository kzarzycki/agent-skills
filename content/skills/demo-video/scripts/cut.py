"""Cut the still stretches out of a recording, so a fast-forwarded wait that ended on a still page,
or a step that timed out, doesn't hold the screen.

Usage: cut.py <in.mp4> <out.mp4> [min_still=8] [keep=1.5]

Each stretch with no visible change longer than min_still seconds keeps its first `keep` seconds.
A shorter min_still also cuts the holds a viewer needs to read the screen.
"""

import re
import subprocess
import sys


def duration(src):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return float(out)


def stills(src, min_still):
    """(start, end) of each still stretch, from ffmpeg's freezedetect."""
    log = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            src,
            "-vf",
            f"freezedetect=n=0.001:d={min_still}",
            "-map",
            "0:v",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", log)]
    if len(ends) < len(starts):  # a still that runs to the end has no freeze_end
        ends.append(duration(src))
    return list(zip(starts, ends))


def cut(src, out, min_still=8.0, keep=1.5):
    spans = [(s + keep, e) for s, e in stills(src, min_still) if e > s + keep]
    vf = "null"
    if spans:
        drop = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in spans)
        vf = f"select='not({drop})',setpts=N/FRAME_RATE/TB"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            src,
            "-vf",
            vf,
            "-an",
            "-fps_mode",
            "cfr",
            "-r",
            "30",  # the recorder's rate: constant, so the cut joins its other takes cleanly
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            out,
        ],
        check=True,
    )
    return sum(b - a for a, b in spans)


if __name__ == "__main__":
    a = sys.argv[1:]
    removed = cut(a[0], a[1], *(float(x) for x in a[2:4]))
    print(f"{a[1]}: {removed:.1f} s of still frames removed")
