"""Make the portraits of the cast from a folder of square pictures.

    lab portraits <Lab folder> <folder>      the pictures of one project (written to <Lab folder>/pages/assets/cast)
    lab portraits --app <folder>             the pictures that come with the app (written to app/assets/cast)

Each picture in the folder is named after a portrait: archmage.png, owl.jpg, hand_blue.webp. The name is the one in
the "portrait" field of cast.json; a Hand also has one picture per kind of work (hand_blue, hand_green, hand_amber,
hand_violet, hand_white). For each picture the tool writes square WebP files <name>-64.webp, <name>-128.webp,
<name>-256.webp and <name>-512.webp. A picture is never enlarged: sizes above its own are left out. A picture that
is not square is skipped and named.

It needs ImageMagick (the command `magick`, or `convert` and `identify` of an older version).
"""
import os
import re
import shutil
import subprocess
import sys

SIZES = (64, 128, 256, 512)
KINDS = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff")


def magick():
    """(convert command, identify command) of the installed ImageMagick, or None."""
    if shutil.which("magick"):
        return ["magick"], ["magick", "identify"]
    if shutil.which("convert") and shutil.which("identify"):
        return ["convert"], ["identify"]
    return None


def make(folder, out, quality=80):
    """Write the sizes of every picture of folder into out. Returns the lines to print and the number of problems."""
    tools = magick()
    if not tools:
        return ["ImageMagick is not installed (no `magick` command), so no portrait was made."], 1
    convert, identify = tools
    lines, bad = [], 0
    os.makedirs(out, exist_ok=True)
    for f in sorted(os.listdir(folder)):
        name, ext = os.path.splitext(f)
        src = os.path.join(folder, f)
        if ext.lower() not in KINDS or not os.path.isfile(src):
            continue
        if not re.fullmatch(r"[A-Za-z0-9_]+", name):
            lines.append(f"skipped {f}: a name has only letters, digits and _"); bad += 1; continue
        r = subprocess.run(identify + ["-format", "%w %h", src + "[0]"], capture_output=True, text=True)
        try:
            w, h = (int(x) for x in r.stdout.split())
        except ValueError:
            lines.append(f"skipped {f}: not a picture ImageMagick can read"); bad += 1; continue
        if w != h:
            lines.append(f"skipped {f}: {w} by {h} pixels is not square; crop it first"); bad += 1; continue
        for old in os.listdir(out):   # sizes of an earlier, larger picture of this name must not stay beside the new ones
            if re.fullmatch(re.escape(name) + r"-\d+\.webp", old):
                os.remove(os.path.join(out, old))
        made = []
        for z in SIZES:
            if z > w:
                continue
            dst = os.path.join(out, f"{name}-{z}.webp")
            r = subprocess.run(convert + [src + "[0]", "-resize", f"{z}x{z}", "-strip", "-quality", str(quality), "-define", "webp:method=6", dst], capture_output=True, text=True)
            if r.returncode != 0:
                lines.append(f"failed {f} at {z}: {(r.stderr.strip().splitlines() or ['no message'])[-1]}"); bad += 1; continue
            made.append(f"{z} ({os.path.getsize(dst) / 1024:.1f} kB)")
        if made:
            lines.append(f"{name}: " + ", ".join(made) + (f"; the source is {w} pixels, so larger sizes were left out" if w < SIZES[-1] else ""))
        else:
            lines.append(f"skipped {f}: {w} pixels is smaller than the smallest size, {SIZES[0]}"); bad += 1
    if not lines:
        lines, bad = [f"No pictures found in {folder}."], 1
    return lines, bad


if __name__ == "__main__":
    out_lines, n_bad = make(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 80)
    print("\n".join(out_lines))
    sys.exit(1 if n_bad else 0)
