"""Portable signal fixtures. Labels are never passed to the detector."""

import tempfile
from pathlib import Path

import numpy as np

from .media import RATE, encode, write_wav


def trial(path, seed=1, speech=None, speed=1.0, shift=0, fps=20):
    """Two true tone→flash pairs, a reversed pair and a speech-only distractor.

    Only the short pair is inside two seconds. A real supplied WAV is inserted
    into a separate, dark interval. The default uses the bundled speech sample.
    """
    import wave

    if speech is None:
        speech = Path(__file__).with_name("decoy.wav")
    rng = np.random.default_rng(seed)
    offset = (seed % 7) * 50 + shift

    def stamp(t):
        return round((t + offset) / speed)

    duration = stamp(24000)
    tones = [stamp(t) for t in (1500, 8500, 16000)]
    flashes = [stamp(t) for t in (2500, 7500, 20000)]
    audio = rng.normal(0, 0.0015, duration * 16)
    hz = int(rng.choice([640, 880, 1120, 1300, 1560]))
    for t in tones:
        idx = np.arange(round(RATE * 0.3 / speed))
        audio[t * 16 : t * 16 + len(idx)] += 0.48 * np.sin(2 * np.pi * hz * idx / RATE)
    if speech is not None:
        with wave.open(str(speech) if isinstance(speech, Path) else speech, "rb") as f:
            if (f.getnchannels(), f.getframerate(), f.getsampwidth()) != (1, RATE, 2):
                raise ValueError("Supply a mono 16 kHz 16-bit PCM WAV")
            words = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2") / 32768
        length = min(round(len(words) / speed), stamp(14500) * 16 - stamp(10800) * 16)
        audio[stamp(10800) * 16 : stamp(10800) * 16 + length] += np.interp(
            np.arange(length) * speed, np.arange(len(words)), words
        )
    with tempfile.TemporaryDirectory() as d:
        wav = Path(d) / "sound.wav"
        write_wav(wav, (np.clip(audio, -0.99, 0.99) * 32767).astype("<i2").tobytes())
        color = ["0x162a42", "0x293550", "0x142826", "0x442023"][seed % 4]
        white = "+".join(f"between(t,{t / 1000},{t / 1000 + 0.19 / speed})" for t in flashes)
        base = f"color=c={color}:s=640x360:r={fps}:d={duration / 1000}"
        # A patch on a dark background makes the brightness transition visible.
        filters = (
            "drawbox=x=36:y=50:w=568:h=260:c=white@0.22:t=2,"
            "drawbox=x=80:y=150:w=62:h=62:c=0x76DBBE:t=fill,"
            f"drawbox=c=white:t=fill:enable='{white}'"
        )
        encode(["-f", "lavfi", "-i", base, "-i", str(wav), "-vf", filters, "-shortest"], path)
    return {
        "tone": tones,
        "flash": flashes,
        "speech": speech is not None,
        "hz": hz,
        "duration": duration,
    }
