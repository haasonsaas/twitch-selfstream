# Twitch Self‑Stream

Stream any process’s live logs as generative art directly to your Twitch channel.  This repository packages a small Python wrapper and FFmpeg into a Docker image that watches another command, overlays its output on top of a moving background, and pushes the result to Twitch via RTMP.

## Features

- **Real‑time log overlay** – captures stdout and stderr from a wrapped command, strips ANSI sequences, wraps long lines, and displays the latest N lines on screen.
- **Generative backgrounds** – uses FFmpeg’s filtergraph to render animated backgrounds (cellular automata, plasma gradients, Mandelbrot zooms, etc.).  You can supply your own filter via the `BG_FILTER` environment variable.
- **Customisable layout** – tune resolution, frame‑rate, colours, font, margins, and placement (top‑left, bottom‑left or full screen) with environment variables.  A subtle title is rendered in the top‑right corner.
- **Zero temporary files** – the overlay text file is updated in place and FFmpeg reloads it on every frame.
- **Self‑contained** – built on Alpine Linux with FFmpeg and Python; no need for a local FFmpeg installation.

## Prerequisites

1. A Twitch account and a stream key.  Find your key in the [Twitch dashboard](https://dashboard.twitch.tv/settings/stream).
2. Docker installed on your machine.

## Building the image

Clone this repository (or copy the files) and build the Docker image:

```bash
docker build -t twitch-selfstream ./twitch-selfstream
```

The build installs FFmpeg, Python and the [Noto mono font](https://www.google.com/get/noto/) needed for clear log rendering.

## Running the container

The image runs a Python wrapper (`stream.py`) that spawns your target command, captures its output and drives FFmpeg.  You configure the stream via environment variables.  At minimum you must provide your Twitch stream key.

```bash
docker run --rm \
  -e TWITCH_KEY="live_**************************" \
  -e APP_CMD="bash -lc 'while true; do echo "$(date +%T) building…"; sleep 0.5; done'" \
  -e TITLE="My Cool Project • Live Build" \
  -e WIDTH=1280 -e HEIGHT=720 -e FPS=30 \
  -e LINES=22 -e COLS=78 \
  -e LOG_AREA="bottom-left" \
  -e BG_FILTER="cellauto=s=${WIDTH}x${HEIGHT}:rule=110:rate=${FPS},hue=h=t*15:s=1.3,format=yuv420p" \
  twitch-selfstream
```

That command streams a synthetic build log with a colourful cellular automaton background.  Open your Twitch channel and you should see the animated background with your logs overlayed in real time.

### Important environment variables

| Variable          | Description                                                              | Default                               |
|-------------------|---------------------------------------------------------------------------|---------------------------------------|
| `TWITCH_KEY`      | Your Twitch stream key (required).                                        | *none*                                |
| `APP_CMD`         | The command to run; its stdout/stderr are captured and overlaid.          | `bash -lc 'sleep infinity'`           |
| `TITLE`           | Text shown in the top‑right corner.                                       | `Live Logs`                           |
| `WIDTH`, `HEIGHT` | Resolution of the output video.                                           | `1280`, `720`                         |
| `FPS`             | Frames per second.                                                        | `30`                                  |
| `VIDEO_BITRATE`   | Video bitrate passed to FFmpeg.                                           | `3000k`                               |
| `AUDIO_BITRATE`   | Audio bitrate passed to FFmpeg.                                           | `160k`                                |
| `FONT`            | Path to a TTF font used for drawing text.                                 | `/usr/share/fonts/noto/NotoSansMono-Regular.ttf` |
| `LINES`, `COLS`   | Number of lines and columns to display; controls wrapping and buffer size.| `22`, `78`                            |
| `MARGIN`          | Margin in pixels from the edge of the frame.                              | `32`                                  |
| `LINE_SPACING`    | Additional spacing between lines.                                         | `6`                                   |
| `THEME`           | Text colour (CSS hex).                                                     | `#ffffff`                             |
| `SHADOW`          | Shadow colour for text.                                                   | `#000000`                             |
| `SHADOW_OPACITY`  | Opacity of the shadow (0–1).                                              | `0.45`                                |
| `LOG_AREA`        | Where to place the log overlay; one of `top-left`, `bottom-left`, `full`. | `top-left`                           |
| `BG_FILTER`       | FFmpeg filtergraph string generating the background.                      | see `stream.py` default               |

### Background filter presets

The power of this project comes from FFmpeg’s filtergraph.  You can create your own filters, but here are a few presets you can pass via `BG_FILTER`:

- **Cellular automata (moody, glitchy)**
  ```bash
  -e BG_FILTER="cellauto=s=${WIDTH}x${HEIGHT}:rule=110:rate=${FPS},hue=h=t*15:s=1.3,format=yuv420p"
  ```
- **Mandelbrot zoom (trippy)**
  ```bash
  -e BG_FILTER="mandelbrot=s=${WIDTH}x${HEIGHT}:start_x=-0.74364:start_y=0.131825:zoom=1.0005:rate=${FPS},format=yuv420p"
  ```
- **Plasma gradient**
  ```bash
  -e BG_FILTER="lutyuv=u='128+80*sin(2*PI*(X/W)+T*0.8)':v='128+80*sin(2*PI*(Y/H)+T*0.6)',format=yuv420p"
  ```
- **VHS/CRT vibe**
  ```bash
  -e BG_FILTER="cellauto=s=${WIDTH}x${HEIGHT}:rule=110:rate=${FPS},format=yuv420p,noise=alls=20:allf=t,curves=vintage"
  ```

Feel free to experiment—FFmpeg’s filtergraph is extremely powerful.  See the [FFmpeg documentation](https://ffmpeg.org/ffmpeg-filters.html) for more ideas.

## How it works

`stream.py` launches your command in a subprocess and captures its stdout and stderr simultaneously.  As lines arrive, they are appended to a ring buffer, soft‑wrapped to a configurable width and truncated to keep the latest N lines.  The buffer is regularly flushed to `/tmp/overlay.txt`.

FFmpeg is invoked with two inputs: a silent audio source and a video source generated by the `BG_FILTER` graph.  It then applies three drawtext filters: one draws a shadow of the logs, the second draws the actual logs, and the third prints the title in the top‑right corner.  The `textfile` option is set to reload on every frame, so updates in `/tmp/overlay.txt` are reflected live.

Finally FFmpeg encodes the frames with the x264 encoder, muxes them with the audio and sends the stream to Twitch via RTMP (`rtmp://live.twitch.tv/app/<TWITCH_KEY>`).  A minimal silent audio track is required by Twitch; the Python script uses `anullsrc` to generate one.

## Example use cases

- **CI/CD pipelines** – stream your build/test logs to Twitch for a fun, live view of your pipeline.
- **Hackathon demos** – show the output of a script along with a dynamic background when presenting.
- **Live coding** – run your program and stream its output as part of a Twitch coding session.

## License

This project is licensed under the MIT License.  See the [LICENSE](LICENSE) file for details.