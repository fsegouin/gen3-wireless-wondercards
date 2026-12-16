"""Record a sender delivering a WONDER CARD and the player collecting its gift,
both screens side by side, from one linked run of the two emulators.

usage: python3 record.py --sender ROM --receiver ROM --card ID --out DIR
                         [--sender-input SCRIPT] [--input SCRIPT] [--cards FILE]

Before the recording, the receiving game gets a Mystery Gift enabled save
from a blank boot (no card in it) that continues beside the deliveryman. The
recording is then one run of the two games linked by emulated Wireless
Adapters: the sender plays SCRIPT given by --sender-input (or gets no input)
while the receiving game plays --input (by default inputs/<family>_demo.txt),
which receives the card, goes back to the title screen, continues, collects the
gift, shows it and saves the game. Every frame both games show goes into the
recording, and nothing else does.

DIR gets demo.mp4 (the whole run at the games' frame rate, with their sound
mixed), demo.gif (a short cut for a README, see below), start.sav and
recorded.sav (the receiving game's save before and after), and the run's
screenshots in shots/. The run passes only if recorded.sav holds the sender's
card byte for byte and the gift the card entry promises, as scenario.py and
pickup.py check them.

The GIF follows markers in the receiving game's script: a screenshot named
gif_x<N>_<anything> means "from here, play N times faster" (gif_x1_ is real
speed) and gif_end ends the GIF; it starts at the first marker. While a part
plays faster, the caption under the screens says so.

Needs ffmpeg and Pillow, which nothing else in the rig uses.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

# Concurrent runs share this directory: write no bytecode cache into it.
sys.dont_write_bytecode = True

import gen3save  # noqa: E402
import host  # noqa: E402
import make_save  # noqa: E402
import pickup  # noqa: E402
import scenario  # noqa: E402

SAVE_SIZE = 0x20000
WIDTH, HEIGHT = 240, 160
GAP = 4                      # pixels between the two screens, at the GBA's scale
VIDEO_SCALE = 4              # whole multiples keep the pixels square and sharp
GIF_SCALE = 2
GIF_FPS = 25                 # a GIF frame lasts a whole number of 1/100 s: 4
BACKGROUND = (0, 0, 0)       # the gap between the screens is black too
TEXT = (235, 235, 235)
DIM_TEXT = (150, 150, 150)
MARKER = re.compile(r"gif_(?:x([1-9][0-9]*)_.*|end)$")


def caption(width, scale, names, speed=1):
    """A strip to go under the screens: each screen's name centred under it,
    and how much faster than real time the picture plays, when it does."""
    from PIL import Image, ImageDraw, ImageFont

    height = 14 * scale
    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=8 * scale)
    screen = WIDTH * scale
    for i, name in enumerate(names):
        centre = i * (screen + GAP * scale) + screen // 2
        draw.text((centre, height // 2), name, fill=TEXT, font=font, anchor="mm")
    if speed > 1:
        small = ImageFont.load_default(size=6 * scale)
        draw.text((width - 2 * scale, height // 2), f"{speed}x speed", fill=DIM_TEXT, font=small, anchor="rm")
    return image


def gif_segments(script):
    """[(first frame, end frame, speed)] from the GIF markers of an input
    script, in recorded frames (a screenshot before frame t shows frame t-1)."""
    marks = []
    for t, (shots, _) in enumerate(script.timeline()):
        for name in shots:
            found = MARKER.match(name)
            if found:
                marks.append((max(t - 1, 0), int(found.group(1)) if found.group(1) else None))
    if not marks or marks[-1][1] is not None or any(speed is None for _, speed in marks[:-1]):
        sys.exit("the receiving game's script needs gif_x<N>_ markers followed by one gif_end")
    return [(start, end, speed) for (start, speed), (end, _) in zip(marks, marks[1:])]


def gif_frames(segments, fps):
    """[(recorded frame, speed)] for each GIF frame."""
    frames = []
    for start, end, speed in segments:
        count = round((end - start) / fps / speed * GIF_FPS)
        frames += [(start + int(k * speed * fps / GIF_FPS), speed) for k in range(count)]
    return frames


def ffmpeg(*args, **kwargs):
    return subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], **kwargs)


def ffmpeg_run(*args):
    if ffmpeg(*args).wait() != 0:
        sys.exit(f"ffmpeg failed: {' '.join(args)}")


def record(cores, scripts, work, shots):
    """Run the linked cores, writing every frame both show, side by side, to
    a lossless video, and their sound to one raw file each. Returns the frame
    rate and the sound's sample rate."""
    fps, rate = cores[0].av_info()
    width = 2 * WIDTH + GAP
    gap = bytes(2 * GAP)  # RGB565 black
    blank = (bytes(2 * WIDTH * HEIGHT), WIDTH, HEIGHT, 2 * WIDTH)
    encoder = ffmpeg("-f", "rawvideo", "-pixel_format", "rgb565le", "-video_size", f"{width}x{HEIGHT}",
                     "-framerate", repr(fps), "-i", "-", "-c:v", "ffv1", os.path.join(work, "frames.mkv"),
                     stdin=subprocess.PIPE)
    sounds = [open(os.path.join(work, f"sound{i}.raw"), "wb") for i in range(len(cores))]
    for core in cores:
        core.audio = bytearray()

    def on_frame():
        (left, _, _, lpitch), (right, _, _, rpitch) = (core.frame or blank for core in cores)
        encoder.stdin.write(b"".join(left[y * lpitch:y * lpitch + 2 * WIDTH] + gap
                                     + right[y * rpitch:y * rpitch + 2 * WIDTH] for y in range(HEIGHT)))
        for core, sound in zip(cores, sounds):
            sound.write(core.audio)
            core.audio.clear()

    try:
        host.run(cores, scripts, shots, on_frame)
    finally:
        encoder.stdin.close()
        encoder.wait()
        for sound in sounds:
            sound.close()
    if encoder.returncode != 0:
        sys.exit("ffmpeg could not write the recorded frames")
    return fps, rate


def make_video(work, out_path, fps, rate, names):
    width = (2 * WIDTH + GAP) * VIDEO_SCALE
    strip = os.path.join(work, "caption_video.png")
    caption(width, VIDEO_SCALE, names).save(strip)
    sound = []
    for i in range(2):
        sound += ["-f", "s16le", "-ar", str(int(rate)), "-ac", "2", "-i", os.path.join(work, f"sound{i}.raw")]
    ffmpeg_run(
        "-i", os.path.join(work, "frames.mkv"), "-i", strip, *sound,
        "-filter_complex",
        f"[0:v]scale=iw*{VIDEO_SCALE}:ih*{VIDEO_SCALE}:flags=neighbor[screens];"
        "[screens][1:v]vstack[v];[2:a][3:a]amix=inputs=2:normalize=0[a]",
        "-map", "[v]", "-map", "[a]", "-r", repr(fps),
        "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-tune", "animation", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_path)


def make_gif(work, out_path, fps, segments, names):
    from PIL import Image

    width = (2 * WIDTH + GAP) * GIF_SCALE
    plan = gif_frames(segments, fps)
    strips = {speed: caption(width, GIF_SCALE, names, speed) for speed in {s for _, s in plan}}
    height = HEIGHT * GIF_SCALE + next(iter(strips.values())).height
    source_size = (2 * WIDTH + GAP) * HEIGHT * 3
    decoder = ffmpeg("-i", os.path.join(work, "frames.mkv"), "-frames:v", str(plan[-1][0] + 1),
                     "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
                     stdout=subprocess.PIPE)
    encoder = ffmpeg("-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{width}x{height}",
                     "-framerate", str(GIF_FPS), "-i", "-", "-c:v", "ffv1", os.path.join(work, "gif.mkv"),
                     stdin=subprocess.PIPE)
    try:
        wanted = iter(plan)
        frame, speed = next(wanted)
        index = 0
        while True:
            data = decoder.stdout.read(source_size)
            if len(data) < source_size:
                break
            while index == frame:
                screens = Image.frombytes("RGB", (2 * WIDTH + GAP, HEIGHT), data)
                canvas = Image.new("RGB", (width, height))
                canvas.paste(screens.resize((width, HEIGHT * GIF_SCALE), Image.NEAREST))
                canvas.paste(strips[speed], (0, HEIGHT * GIF_SCALE))
                encoder.stdin.write(canvas.tobytes())
                frame, speed = next(wanted, (None, None))
            if frame is None:
                break
            index += 1
    finally:
        decoder.stdout.close()
        decoder.wait()
        encoder.stdin.close()
        encoder.wait()
    if frame is not None:
        sys.exit("the recording ended before the GIF did")
    palette = os.path.join(work, "palette.png")
    ffmpeg_run("-i", os.path.join(work, "gif.mkv"), "-vf", "palettegen=max_colors=256:stats_mode=full", palette)
    ffmpeg_run("-i", os.path.join(work, "gif.mkv"), "-i", palette,
               "-lavfi", "paletteuse=dither=none:diff_mode=rectangle", "-loop", "0", out_path)
    return len(plan)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sender", required=True, help="sender ROM")
    parser.add_argument("--receiver", required=True, help="receiving game ROM")
    parser.add_argument("--card", required=True, help="card entry in cards.json the sender delivers")
    parser.add_argument("--out", required=True, help="output directory")
    parser.add_argument("--sender-input", help="sender input script (default: no input)")
    parser.add_argument("--input", help="receiving game's script (default: inputs/<family>_demo.txt)")
    parser.add_argument("--cards", default=pickup.CARDS_FILE, help="card entries (default: cards.json)")
    args = parser.parse_args()

    missing = [tool for tool in ("ffmpeg",) if shutil.which(tool) is None]
    try:
        import PIL  # noqa: F401
    except ImportError:
        missing.append("Pillow")
    if missing:
        sys.exit(f"the recorder needs {' and '.join(missing)} (see README.md)")
    with open(args.cards) as f:
        cards = json.load(f)
    if args.card not in cards:
        sys.exit(f"no card entry {args.card!r} in {args.cards}")
    entry = cards[args.card]
    code, game, layout, _ = pickup.rom_info(args.receiver)
    family = layout["family"]
    script_path = args.input or os.path.join(host.RIG_DIR, "inputs", f"{family}_demo.txt")
    if not os.path.exists(script_path):
        sys.exit(f"no demo script for {game} at {script_path}: write one or pass --input")
    script = host.InputScript(script_path)
    segments = gif_segments(script)

    out = args.out
    shots = os.path.join(out, "shots")
    work = os.path.join(out, "work")
    os.makedirs(shots, exist_ok=True)
    os.makedirs(work, exist_ok=True)
    try:
        start = make_save.create(args.receiver, os.path.join(host.RIG_DIR, "inputs", f"{family}_new_save.txt"),
                                 os.path.join(out, "new_save"))
        gen3save.set_continue_warp(start, layout, *pickup.DELIVERYMAN[family])
        start = gen3save.Save(start.data)
        start_path = os.path.join(out, "start.sav")
        with open(start_path, "wb") as f:
            f.write(start.data)

        cores = [host.Core(args.sender), host.Core(args.receiver)]
        try:
            link = host.Link(cores)
            cores[1].load_save(start_path)
            sender_script = host.InputScript(args.sender_input, "sender_") if args.sender_input else None
            fps, rate = record(cores, [sender_script, script], work, shots)
            save_data = cores[1].read_save(SAVE_SIZE)
        finally:
            for core in cores:
                core.close()
        print(f"recorded {game}: {link.packets[0]} packets sender to receiver, "
              f"{link.packets[1]} receiver to sender")
        with open(os.path.join(out, "recorded.sav"), "wb") as f:
            f.write(save_data)

        names = ["Sender", f"Pokemon {game}"]
        make_video(work, os.path.join(out, "demo.mp4"), fps, rate, names)
        count = make_gif(work, os.path.join(out, "demo.gif"), fps, segments, names)
        print(f"demo.mp4 and demo.gif ({count} frames at {GIF_FPS} per second) written to {out}")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    results = scenario.check_gift(save_data, args.receiver, args.sender)
    try:
        after = gen3save.Save(save_data)
    except ValueError as e:
        results.append((False, f"saved game: {e}"))
    else:
        results += pickup.check(entry, start, after, code, layout)
    for passed, text in results:
        print(("PASS " if passed else "FAIL ") + text)
    if all(passed for passed, _ in results):
        print(f"PASS: the recorded run delivered {args.card} and {game} handed it over")
        return 0
    print(f"FAIL: the recorded run did not deliver {args.card} as its entry promises")
    return 1


if __name__ == "__main__":
    sys.exit(main())
