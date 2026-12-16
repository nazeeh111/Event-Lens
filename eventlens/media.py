"""Local-only FFmpeg adapter. All media time is derived from source PTS."""

from __future__ import annotations

import contextlib
import hashlib
import heapq
import io
import os
import queue
import re
import subprocess as sp
import tempfile
import threading
import wave
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

WIDTH, HEIGHT = 320, 180
RATE = 16000
BLOCK = 800
FORMATS = "mov,matroska,webm,avi,mpegts,mpeg,ogg,flv,asf,wav,mp3,flac,aac,m4v,h264,hevc,ivf"
SUFFIXES = {
    ".mp4",
    ".m4v",
    ".mov",
    ".mkv",
    ".webm",
    ".avi",
    ".flv",
    ".wmv",
    ".ts",
    ".mpeg",
    ".mpg",
    ".ogv",
}
WIN = {"creationflags": sp.CREATE_NO_WINDOW} if os.name == "nt" else {}


def ffmpeg():
    from imageio_ffmpeg import get_ffmpeg_exe

    return get_ffmpeg_exe()


def command():
    return [ffmpeg(), "-hide_banner", "-nostdin", "-nostats", "-threads", "2", "-filter_threads", "1"]


def local(path, start=0):
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_file() or path.suffix.lower() not in SUFFIXES:
        raise ValueError("Choose a supported local video file")
    return [
        "-protocol_whitelist",
        "file,pipe",
        "-format_whitelist",
        FORMATS,
        *(["-ss", f"{start / 1000:.6f}"] if start else []),
        "-i",
        str(path),
    ]


def digest(path):
    with Path(path).open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


def probe(path):
    res = sp.run(command() + local(path), capture_output=True, timeout=40, **WIN)
    text = res.stderr.decode("utf-8", "replace")
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", text)
    if not m or not re.search(r"Stream #0:.*? Video:", text):
        raise ValueError("No playable video track with a known duration")
    duration = round(1000 * (int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])))
    rate = re.search(r"(\d+(?:\.\d+)?) fps", text)
    return dict(
        duration=duration,
        audio=bool(re.search(r"Stream #0:.*? Audio:", text)),
        fps=float(rate[1]) if rate else 0.0,
    )


@dataclass(frozen=True)
class Packet:
    kind: str
    start: int
    ready: int
    data: bytes


def _raw(path, lane, start, height, width):
    video = lane == "video"
    args = command() + ["-copyts", "-start_at_zero", "-xerror"] + local(path, start)
    if video:
        args += [
            "-map",
            "0:V:0",
            "-vf",
            f"scale={width}:{height}:flags=fast_bilinear,format=rgb24,showinfo=checksum=0",
            "-fps_mode",
            "passthrough",
            "-pix_fmt",
            "rgb24",
            "-threads",
            "1",
            "-f",
            "rawvideo",
        ]
    else:
        args += [
            "-map",
            "0:a:0",
            "-af",
            f"aresample={RATE},aformat=sample_fmts=s16:channel_layouts=mono,ashowinfo",
            "-c:a",
            "pcm_s16le",
            "-f",
            "s16le",
        ]
    # showinfo writes timestamps before the corresponding raw bytes. Drain logs
    # in parallel so a decoder never deadlocks on a full stderr pipe.
    p = sp.Popen(args + ["pipe:1"], stdout=sp.PIPE, stderr=sp.PIPE, **WIN)
    records = queue.SimpleQueue()
    errors = deque(maxlen=4)
    pattern = re.compile(rb"(?:a?showinfo).*?\bn:\s*\d+\s+pts:.*?pts_time:([-\d.e+]+)")
    size = re.compile(rb"nb_samples:(\d+)")

    def drain():
        try:
            for line in p.stderr:
                found = pattern.search(line)
                if found:
                    n = width * height * 3 if video else int(size.search(line)[1]) * 2
                    records.put((round(float(found[1]) * 1000), n))
                elif b"showinfo" not in line:
                    errors.append(line[:300])
        finally:
            records.put(None)

    thread = threading.Thread(target=drain, daemon=True)
    thread.start()
    try:
        while (item := records.get(timeout=120)) is not None:
            t, length = item
            buf = p.stdout.read(length)
            if len(buf) != length:
                raise ValueError("Truncated media packet")
            if t >= 0:
                yield t, buf
        if p.wait(timeout=15) != 0:
            raise ValueError(
                f"{lane} decoding failed: " + b" ".join(errors).decode("utf8", "replace")[-350:]
            )
    finally:
        if p.poll() is None:
            p.kill()
        p.wait()
        thread.join(2)
        p.stdout.close()
        p.stderr.close()


def _audio(path, start):
    # Split audio at absolute, non-overlapping 50 ms boundaries. Flush short
    # packets on timestamp gaps, never concatenate disjoint pieces of evidence.
    buf = bytearray()
    offset = None
    for t, raw in _raw(path, "audio", start, 0, 0):
        # Some containers deliver overlapping decoded sample ranges. Preserve
        # the first observation of each sample, even if it was already emitted.
        # The PTS text has millisecond rounding, so tolerate 2 ms of jitter.
        delta = 0 if offset is None else t * 16 - (offset + len(buf) // 2)
        if delta < -RATE // 4:
            raise ValueError("Audio timestamp moved back more than 250 ms")
        if delta < -32:
            raw = raw[-delta * 2 :]
            if not raw:
                continue
        if offset is None or delta > 32:
            if buf:
                yield Packet(
                    "audio", round(offset / 16), round((offset + len(buf) // 2) / 16), bytes(buf)
                )
                buf.clear()
            offset = t * 16
        buf.extend(raw)
        while len(buf) >= 2 * BLOCK:
            yield Packet(
                "audio", round(offset / 16), round((offset + BLOCK) / 16), bytes(buf[: BLOCK * 2])
            )
            del buf[: BLOCK * 2]
            offset += BLOCK
    if buf:
        yield Packet("audio", round(offset / 16), round((offset + len(buf) // 2) / 16), bytes(buf))


def packets(path, start=0, info=None, width=WIDTH, height=HEIGHT):
    """Merge at delivery time. Decoders cannot pass later pixels into earlier decisions."""
    info = info or probe(path)
    with contextlib.ExitStack() as close:
        raw = close.enter_context(contextlib.closing(_raw(path, "video", start, height, width)))
        images = (Packet("video", t, t, buf) for t, buf in raw)
        streams = [images]
        if info["audio"]:
            streams.append(close.enter_context(contextlib.closing(_audio(path, start))))
        yield from heapq.merge(*streams, key=lambda pkt: pkt.ready)


def jpeg(rgb, width=WIDTH, height=HEIGHT, quality=83):
    out = io.BytesIO()
    Image.frombytes("RGB", (width, height), rgb).save(out, "JPEG", quality=quality)
    return out.getvalue()


def thumbnail(path, ms, width=480, height=270):
    result = sp.run(
        command()
        + ["-v", "error"]
        + local(path, ms)
        + [
            "-map",
            "0:V:0",
            "-vf",
            f"scale={width}:{height}:force_original_aspect_ratio=decrease",
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "pipe:1",
        ],
        capture_output=True,
        timeout=45,
        **WIN,
    )
    if result.returncode or not result.stdout:
        raise ValueError("Cannot decode this frame")
    return result.stdout


def encode(args, destination):
    path = Path(destination)
    if path.suffix.lower() != ".mp4":
        raise ValueError("Choose an .mp4 output")
    if path.exists():
        raise FileExistsError("Choose an unused clip name")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "clip.mp4"
        res = sp.run(
            command()
            + ["-v", "error"]
            + args
            + [
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                "-map_metadata",
                "-1",
                str(out),
            ],
            capture_output=True,
            **WIN,
        )
        if res.returncode or not out.exists() or not out.stat().st_size:
            raise ValueError("Clip encoding failed " + res.stderr.decode("utf-8", "replace")[-300:])
        # Exclusive creation prevents overwriting a source through a hardlink.
        import shutil

        with out.open("rb") as src, path.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    return path


def export(path, start, end, destination):
    if not 0 <= start < end:
        raise ValueError("Choose an increasing interval")
    return encode(
        local(path, start)
        + [
            "-t",
            str((end - start) / 1000),
            "-map",
            "0:V:0",
            "-map",
            "0:a:0?",
            "-vf",
            "pad=ceil(iw/2)*2:ceil(ih/2)*2",
        ],
        destination,
    )


def write_wav(path, pcm):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(pcm)


def render_ring(packets, start, stop, destination, fps=10, triggers=()):
    """Render an observed prefix at a bounded frame rate, holding only past images."""
    if stop < start:
        raise ValueError("Empty capture")
    # Preserve a trigger at the right endpoint even with zero post-roll.
    # Hold its already observed pixels through the next presentation tick.
    step = 1000 // fps
    last_trigger = max(triggers, default=start)
    stop = max(stop, start + ((last_trigger - start + step - 1) // step + 1) * step)
    with tempfile.TemporaryDirectory() as temp:
        snd = bytearray((stop - start) * 32)
        imgs = []
        for p in packets:
            if p.kind == "audio":
                a, b = max(0, (start - p.start) * 32), min(len(p.data), (stop - p.start) * 32)
                if b > a:
                    pos = max((p.start - start) * 32, 0)
                    snd[pos : pos + b - a] = p.data[a:b]
            elif p.kind == "video" and p.start <= stop:
                imgs.append(p)
        if not imgs:
            raise ValueError("No frames retained")
        audio = Path(temp) / "a.wav"
        write_wav(audio, snd)
        video = Path(temp) / "frames.mjpeg"
        blank = jpeg(bytes(WIDTH * HEIGHT * 3))
        with video.open("wb") as out:
            i = 0
            frame = blank
            for t in range(start, stop, 1000 // fps):
                trigger = None
                while i < len(imgs) and imgs[i].start <= t:
                    frame = imgs[i].data
                    if imgs[i].start in triggers:
                        trigger = frame
                    i += 1
                out.write(trigger or frame)
        return encode(
            [
                "-framerate",
                str(fps),
                "-f",
                "mjpeg",
                "-i",
                str(video),
                "-i",
                str(audio),
                "-t",
                str((stop - start) / 1000),
            ],
            destination,
        )


def web_preview(path, start, span=45000, container="webm"):
    """Bounded, seekable derivative for native transports and unsupported codecs."""
    if container not in ("webm", "mp4") or not 0 < span <= 45000:
        raise ValueError("Invalid preview format or length")
    video = (
        ["libvpx", "-deadline", "realtime", "-cpu-used", "8"]
        if container == "webm"
        else ["libx264", "-preset", "veryfast", "-movflags", "+faststart"]
    )
    with tempfile.TemporaryDirectory() as folder:
        dst = Path(folder) / ("preview." + container)
        result = sp.run(
            command()
            + ["-v", "error"]
            + local(path, start)
            + [
                "-t",
                str(span / 1000),
                "-map",
                "0:V:0",
                "-map",
                "0:a:0?",
                "-vf",
                "scale=w='min(iw,854)':h='min(ih,480)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-c:v",
                *video,
                "-threads",
                "2",
                "-g",
                "24",
                "-b:v",
                "800k",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "libopus" if container == "webm" else "aac",
                "-b:a",
                "64k",
                "-map_metadata",
                "-1",
                str(dst),
            ],
            capture_output=True,
            timeout=180,
            **WIN,
        )
        if result.returncode or not dst.exists():
            raise ValueError("Cannot transcode this interval for the local player")
        return dst.read_bytes()
