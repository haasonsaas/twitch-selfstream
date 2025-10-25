"""
Stream.py
===========

This module launches a subprocess, captures its stdout and stderr, writes the
latest lines to a temporary file, and orchestrates FFmpeg to turn those lines
into a live Twitch stream with a generative background.  It is designed to
run inside a container.  Most configuration is done via environment
variables—see README.md for details.

The core workflow is:

1. Parse configuration from environment variables.
2. Spawn the user‑specified command in a shell and capture its stdout and stderr.
3. Continuously read both streams, strip ANSI control sequences, wrap and buffer
   the most recent lines, and periodically flush them to a text file.
4. Construct a complex FFmpeg command that generates a video background via
   the filtergraph, overlays the text buffer with drawtext filters, and
   muxes a silent audio source.  The output is piped to Twitch via RTMP.

If the stream key (`TWITCH_KEY`) is missing, the script will exit with an
error.  Otherwise it will run indefinitely until the wrapped process
terminates or FFmpeg exits.
"""

import os
import sys
import subprocess
import threading
import time
import re
import textwrap
import pathlib

# Retrieve configuration from environment variables.  Defaults mirror the
# README; convert numeric values appropriately.
TWITCH_KEY = os.getenv("TWITCH_KEY", "").strip()
APP_CMD = os.getenv("APP_CMD", "bash -lc 'sleep infinity'")
TITLE = os.getenv("TITLE", "Live Logs")
WIDTH = int(os.getenv("WIDTH", "1280"))
HEIGHT = int(os.getenv("HEIGHT", "720"))
FPS = int(os.getenv("FPS", "30"))
VIDEO_BITRATE = os.getenv("VIDEO_BITRATE", "3000k")
AUDIO_BITRATE = os.getenv("AUDIO_BITRATE", "160k")
FONT = os.getenv("FONT", "/usr/share/fonts/noto/NotoSansMono-Regular.ttf")
LINES = int(os.getenv("LINES", "22"))
COLS = int(os.getenv("COLS", "78"))
MARGIN = int(os.getenv("MARGIN", "32"))
LINE_SPACING = int(os.getenv("LINE_SPACING", "6"))
THEME = os.getenv("THEME", "#ffffff")
SHADOW = os.getenv("SHADOW", "#000000")
SHADOW_OPACITY = float(os.getenv("SHADOW_OPACITY", "0.45"))
LOG_AREA = os.getenv("LOG_AREA", "top-left")  # top-left | bottom-left | full

# Default background filter: cellular automaton with subtle colour grading.
BG_FILTER = os.getenv(
    "BG_FILTER",
    f"cellauto=s={WIDTH}x{HEIGHT}:rule=110:rate={FPS},eq=contrast=1.2:brightness=0.03:saturation=1.3,format=yuv420p",
)

# Compute the RTMP URL; if no key is given we will abort.
RTMP_URL = f"rtmp://live.twitch.tv/app/{TWITCH_KEY}" if TWITCH_KEY else ""

# Temporary file used by FFmpeg's drawtext filter; must be world-readable to
# avoid SELinux/AppArmor issues in some environments.  Use /tmp inside the
# container.
OVERLAY_TXT = "/tmp/overlay.txt"

# Regular expression to strip ANSI escape sequences (colours, cursor moves).
ANSI_RE = re.compile(
    r"\x1B\[[0-?]*[ -/]*[@-~]"  # CSI sequences
    r"|\x1B\][^\x07]*\x07"    # OSC sequences
    r"|\x1B[>=]"                # DECPAM/DECPNM
    ,
)


def strip_ansi(s: str) -> str:
    """Remove ANSI escape sequences from a string."""
    return ANSI_RE.sub("", s)


def start_subprocess(cmd: str) -> subprocess.Popen:
    """Launch the wrapped command in a shell and return the Popen object."""
    return subprocess.Popen(
        ["sh", "-lc", cmd],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )


def writer_thread(proc: subprocess.Popen) -> None:
    """
    Read stdout and stderr from the subprocess concurrently, update a ring
    buffer with wrapped lines, and periodically write the buffer to
    `OVERLAY_TXT`.  This function runs in its own thread.
    """
    ring = []  # list of wrapped lines
    max_lines = LINES
    max_cols = COLS
    last_flush = 0.0

    # Ensure the overlay file exists initially.
    pathlib.Path(OVERLAY_TXT).write_text("starting…", encoding="utf-8")

    # Configure streams to not error on decode failure.
    for s in (proc.stdout, proc.stderr):
        if s is not None:
            s.reconfigure(errors="ignore")

    def read_stream(stream):
        for raw in stream:
            # Remove trailing newlines and strip ANSI sequences.
            line = strip_ansi(raw.rstrip("\r\n"))
            # Soft wrap long lines to the configured width.
            for wrapped in textwrap.wrap(
                line, width=max_cols, replace_whitespace=False, drop_whitespace=False
            ):
                ring.append(wrapped)
            # Trim buffer to max_lines.
            while len(ring) > max_lines:
                ring.pop(0)

    # Launch two reader threads for stdout and stderr.
    threads = []
    if proc.stdout:
        t_out = threading.Thread(target=read_stream, args=(proc.stdout,), daemon=True)
        threads.append(t_out)
        t_out.start()
    if proc.stderr:
        t_err = threading.Thread(target=read_stream, args=(proc.stderr,), daemon=True)
        threads.append(t_err)
        t_err.start()

    # Periodically flush the ring buffer to disk while the process is running.
    try:
        while proc.poll() is None:
            now = time.time()
            if now - last_flush > 0.05:  # flush every 50 ms
                try:
                    pathlib.Path(OVERLAY_TXT).write_text("\n".join(ring), encoding="utf-8")
                except Exception:
                    pass
                last_flush = now
            time.sleep(0.02)
    finally:
        # Final flush and append exit code when process terminates.
        exit_line = f"[exit {proc.returncode}]"
        ring.append(exit_line)
        while len(ring) > max_lines:
            ring.pop(0)
        try:
            pathlib.Path(OVERLAY_TXT).write_text("\n".join(ring), encoding="utf-8")
        except Exception:
            pass


def build_drawtext_filters() -> str:
    """
    Construct the drawtext filter chain for FFmpeg based on the configured
    layout.  Returns a comma‑separated string of drawtext filters.
    """
    # Determine positioning and dimensions.
    if LOG_AREA == "full":
        x = MARGIN
        y = MARGIN
        # Estimate font size to fit LINES+spacing vertically.
        fontsize = max(12, int((HEIGHT - 2 * MARGIN) / (LINES + (LINES - 1) * LINE_SPACING / 24)))
    else:
        x = MARGIN
        fontsize = max(16, int(HEIGHT * 0.028))
        # Choose area height; logs occupy roughly half the screen.
        if LOG_AREA == "top-left":
            y = MARGIN
        else:  # bottom-left
            y = HEIGHT - int(HEIGHT * 0.55) - MARGIN

    # Shadow offset scales with font size.
    shadow_offset = max(1, fontsize // 12)

    # Draw text shadow first for contrast.
    draw_shadow = (
        f"drawtext=fontfile={FONT}:textfile={OVERLAY_TXT}:reload=1:"
        f"x={x + shadow_offset}:y={y + shadow_offset}:fontsize={fontsize}:line_spacing={LINE_SPACING}:"
        f"fontcolor={SHADOW}@{SHADOW_OPACITY}:"
        f"box=1:boxcolor=black@0.0:boxborderw=12:"
        f"fix_bounds=1:alpha=1"
    )
    # Draw the actual text on top of the shadow.
    draw_text = (
        f"drawtext=fontfile={FONT}:textfile={OVERLAY_TXT}:reload=1:"
        f"x={x}:y={y}:fontsize={fontsize}:line_spacing={LINE_SPACING}:fontcolor={THEME}:"
        f"box=1:boxcolor=black@0.20:boxborderw=12:"
        f"fix_bounds=1:alpha=1"
    )
    # Draw the title in the top‑right corner; escape colons.
    escaped_title = TITLE.replace(":", "\\:")
    title_layer = (
        f"drawtext=fontfile={FONT}:text='{escaped_title}':"
        f"x=w-tw-{MARGIN}:y={MARGIN}:"
        f"fontsize={max(14, int(HEIGHT * 0.026))}:fontcolor=white@0.65"
    )
    return ",".join([draw_shadow, draw_text, title_layer])


def run_ffmpeg(draw_filters: str) -> None:
    """Launch FFmpeg to generate the stream using the specified drawtext filters."""
    if not RTMP_URL:
        print("ERROR: TWITCH_KEY environment variable must be set", file=sys.stderr)
        sys.exit(2)

    # Build the FFmpeg command.  Use -re to read inputs in real time; this avoids
    # FFmpeg consuming CPU too quickly.  We supply a silent audio source and
    # the background video from the filtergraph.
    cmd = [
        "ffmpeg",
        "-re",
        # Video source from filtergraph.
        "-f",
        "lavfi",
        "-r",
        str(FPS),
        "-i",
        BG_FILTER,
        # Audio source: silent stereo at 44.1 kHz.
        "-f",
        "lavfi",
        "-i",
        "anullsrc=channel_layout=stereo:sample_rate=44100",
        # Apply drawtext filters.
        "-filter_complex",
        draw_filters,
        # Encode video: H.264 tuned for real‑time streaming.
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-b:v",
        VIDEO_BITRATE,
        "-maxrate",
        VIDEO_BITRATE,
        "-bufsize",
        "6000k",
        "-pix_fmt",
        "yuv420p",
        # Use a short keyframe interval; Twitch recommends 2 seconds (FPS*2).
        "-g",
        str(FPS * 2),
        # Encode audio.
        "-c:a",
        "aac",
        "-b:a",
        AUDIO_BITRATE,
        "-ar",
        "44100",
        # Output to RTMP.
        "-f",
        "flv",
        RTMP_URL,
    ]

    # Launch FFmpeg and stream its own logs to stdout for diagnostics.
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as ff_proc:
        try:
            for line in ff_proc.stdout:
                sys.stdout.write(line)
                sys.stdout.flush()
        finally:
            # On exit, ensure we terminate properly.
            try:
                ff_proc.kill()
            except Exception:
                pass


def main() -> None:
    """Entry point."""
    # Start the wrapped command.
    child = start_subprocess(APP_CMD)

    # Start the log writer thread.
    writer = threading.Thread(target=writer_thread, args=(child,), daemon=True)
    writer.start()

    # Build drawtext filters.
    filters = build_drawtext_filters()

    # Launch FFmpeg to stream to Twitch.
    run_ffmpeg(filters)

    # If FFmpeg exits, terminate the child process too.
    try:
        child.terminate()
        child.wait(timeout=3)
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass