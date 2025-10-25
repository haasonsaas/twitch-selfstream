##
# twitch-selfstream Dockerfile
#
# This image packages Python and FFmpeg to stream a command’s logs to Twitch.
# It installs a minimal Alpine Linux base, FFmpeg with x264 and AAC support,
# Python 3, bash and the Noto fonts.  At runtime it executes `stream.py` which
# invokes your command, captures its output and feeds it to FFmpeg.

FROM alpine:3.20

LABEL maintainer="Your Name <you@example.com>"
LABEL description="Stream process logs as generative art to Twitch"

# Install FFmpeg (with x264 and aac), Python, bash and fonts.
RUN apk add --no-cache \
        ffmpeg \
        python3 \
        py3-pip \
        bash \
        coreutils \
        font-noto \
        font-noto-mono

WORKDIR /app

# Copy the streaming script into the container.
COPY stream.py /app/stream.py

# Expose nothing; FFmpeg pushes out via RTMP.

# Set defaults; these can be overridden at runtime via `docker run -e`.
ENV TWITCH_KEY="" \
    APP_CMD="bash -lc 'sleep infinity'" \
    TITLE="Live Logs" \
    WIDTH=1280 HEIGHT=720 FPS=30 \
    VIDEO_BITRATE=3000k AUDIO_BITRATE=160k \
    FONT="/usr/share/fonts/noto/NotoSansMono-Regular.ttf" \
    LINES=22 COLS=78 \
    MARGIN=32 LINE_SPACING=6 \
    THEME="#ffffff" SHADOW="#000000" SHADOW_OPACITY=0.45 \
    LOG_AREA="top-left" \
    BG_FILTER="cellauto=s=${WIDTH}x${HEIGHT}:rule=110:rate=${FPS},eq=contrast=1.2:brightness=0.03:saturation=1.3,format=yuv420p"

# Use Python to run the streamer.
ENTRYPOINT ["python3", "/app/stream.py"]