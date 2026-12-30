"""Offline Elder voice. Feed final, speakable text to render() on a worker."""
from __future__ import annotations

import base64
from contextlib import nullcontext
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
import re
import subprocess
import sys
import wave

import numpy as np

SOURCE = 22_050
RATE = 19_845  # 90% playback speed and the corresponding deeper pitch.
ROBOTIC = 0.50
STATIC = True
VOICE = "Microsoft David Desktop"

# One .NET synthesizer per response. Text only travels through stdin, never
# through a shell command, a file, SSML, or the process command line.
_SPEAK = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $s.SelectVoice('Microsoft David Desktop')
    $format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(
        22050, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
        [System.Speech.AudioFormat.AudioChannel]::Mono)
    while ($null -ne ($line = [Console]::ReadLine())) {
        $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line))
        $memory = New-Object IO.MemoryStream
        try {
            $s.SetOutputToAudioStream($memory, $format)
            $s.Speak($text)
            $s.SetOutputToNull()
            [Console]::WriteLine([Convert]::ToBase64String($memory.ToArray()))
        } finally { $memory.Dispose() }
    }
} finally { $s.Dispose() }
"""


@dataclass(frozen=True)
class Chunk:
    text: str
    pcm: bytes  # Mono signed little-endian 16-bit at RATE including trailing pause.


def _phrases(text):
    """Retain punctuation. Bound synthesis work even for unpunctuated replies."""
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        parts = re.split(r'(?<=[.!?])\s+', ' '.join(paragraph.split()))
        for i, part in enumerate(parts):
            while len(part) > 160:
                cut = max(part.rfind(c, 60, 160) for c in (", ", "; ", ": "))
                if cut == -1:
                    cut = part.rfind(" ", 0, 160)
                cut = cut + 1 if cut >= 0 else 160
                yield part[:cut].strip(), "clause"
                part = part[cut:].lstrip()
            if part:
                yield part, "paragraph" if i == len(parts) - 1 else "sentence"


def _pace(x, text, index, boundary):
    # Blend slow variation across phrases with emphasis on the stress and tail.
    # Different sentence lengths and punctuation give different inflections.
    peak = np.max(abs(x), initial=0.)
    voiced = np.flatnonzero(abs(x) > max(peak * .003, .0003))
    if not len(voiced):
        return np.zeros(3000), .15
    x = x[max(0, voiced[0]-650):voiced[-1]+1200]
    question = text.endswith("?")
    n = len(text.split())
    drift = .033 * np.sin(index * 2.4 + n * .34)
    pace = .97 + drift + np.clip((n - 8) * .002, -.02, .025)
    stress = .29 + .18 * np.cos(index * 1.3 + n)
    tail = .065 if question else (-.022 if boundary == "clause" else -.072)
    steps = np.interp(np.linspace(0, 1, len(x)), [0, stress, .62, .81, 1],
                      [pace-.015, pace+.059, pace+.01, pace-.025, pace+tail])
    times = np.cumsum(1 / steps)
    x = np.interp(np.arange(int(times[-1])), times, x)
    pause = {"paragraph": .54, "clause": .11, "sentence": .26}[boundary]
    return x, pause + .052*np.cos(index*1.79+n) + .09*question


def _eq(x, knots, gains):
    # Pad to a 2/3/5-smooth FFT size to avoid costly prime-sized transforms.
    size = 1 << (len(x) + 2799).bit_length()
    f = np.fft.rfftfreq(size, 1/SOURCE)
    y = np.fft.irfft(np.fft.rfft(x, size) * np.interp(f, knots, gains))
    return y[:len(x)]


def _shift(x, seconds):
    indices = np.arange(len(x))
    return np.interp(indices - SOURCE*seconds, indices, x, left=0, right=0)


def _normalize(x, target):
    return np.tanh(x * target / max(.001, np.std(x)))


def _shape(x):
    x = _eq(x, [0,40,90,160,380,950,2100,3600,6800,9500],
            [0,0,.92,1.12,.96,.96,1.13,1.14,.91,0])
    energy = np.cumsum(np.pad(x*x, (640,639)))
    rms = np.sqrt(np.maximum(0, energy[1279:]-energy[:-1279])/1279)
    return _normalize(x / (.032+rms)**.38, .18)


def _robotic(x):
    """Track pitch and resynthesize the speech envelope over a metallic carrier."""
    n = len(x)
    t = np.arange(n)/SOURCE
    size, hop = 1024, 220
    window = np.hanning(size)

    def spectrum(signal):
        frames = np.lib.stride_tricks.sliding_window_view(np.pad(signal, 512), size)[::hop]
        return np.fft.rfft(frames * window)

    spec = spectrum(x)
    auto = np.fft.irfft(abs(spec)**2)
    pitch = []
    last = 115.
    for row in auto:
        lag = 90 + np.argmax(row[90:302])
        if row[0] > .04 and row[lag] > row[0] * .29:
            f = SOURCE / lag
            if f > 1.72*last:
                f *= .5
            elif f < .60*last:
                f *= 2
            last = .75*last + .25*np.clip(f, 78, 203)
        pitch.append(last)
    freq = np.interp(np.arange(n), np.arange(len(pitch))*hop, pitch)
    phase = np.cumsum(freq*.78+8)*2*np.pi/SOURCE
    # Single-cycle table avoids evaluating dozens of sine waves per sample.
    angle = np.arange(4096)*2*np.pi/4096
    table = np.sin(angle) + .56*np.sin(angle*2) + .38*np.sin(angle*3)
    for k in range(4,38):
        table += np.sin(k*angle+.26*k*k)/(k**.77)
    carrier = table[(phase*(4096/(2*np.pi))).astype(int) % 4096]
    cs = spectrum(carrier)
    f = np.fft.rfftfreq(size, 1/SOURCE)
    bands = np.geomspace(83, 6500, 29)
    weights = np.exp(-.5*((f[:,None]-bands)/(72+bands*.095))**2)
    scale = weights/(weights.sum(axis=1, keepdims=True)+1e-9)

    def power(s):
        return np.einsum("ij,jk->ik", abs(s)**2, weights)

    gain = np.sqrt(power(spec)/(power(cs)+10))
    voc = np.fft.irfft(cs * np.einsum("ij,kj->ik", gain, scale))
    y = np.zeros(n+size)
    for j, frame in enumerate(voc):
        y[j*hop:j*hop+size] += frame*window
    y = y[512:512+n]
    y *= np.std(x)/max(np.std(y), .0001)
    metallic = x*np.cos(2*np.pi*43*t+.21*np.sin(2*np.pi*3*t))
    z = .73*y + .39*metallic + .30*_shift(x, .014+.0014*np.sin(2*np.pi*2.1*t)) + .22*_shift(x,.0082)
    for j in range(1,5):
        z += .51**j * _shift(.65*x+.35*y, .0047*j)
    z += .23*_shift(x,.044) + .12*_shift(x,.079)
    z = _eq(z, [0,50,90,170,370,720,1400,2650,4300,7400], [0,0,.8,1.12,.82,.9,.95,1.08,.76,0])
    return _normalize(z, .21)


def mix(clean, mechanical, first=True, last=True, *, robotic=ROBOTIC, static=STATIC):
    """The approved 50% blend is 0.62 dry + 0.48 mechanical."""
    y = (.99-.74*robotic)*clean + .96*robotic*mechanical
    if static:
        # Short FIR equivalent of the demo's two filtered noise signals.
        lags = np.arange(38)
        noise = np.random.default_rng().uniform(-1, 1, len(y))
        noise = np.convolve(noise, .68*.32**lags - .18*.82**lags, mode="full")[:len(y)]
        t = np.arange(len(y))/RATE
        tail = t[::-1]
        gate = np.minimum(1, np.minimum(t*95, tail*50))
        burst = first*.037*np.exp(-t*31) + last*.023*np.exp(-abs(tail-.079)*39)
        envelope = np.cumsum(np.pad(abs(clean), (125,125)))
        fizz = .0024 + np.minimum(.009, (envelope[250:]-envelope[:-250])*.068/250)
        y += gate*noise*(burst+fizz)
    return np.round(np.clip(y,-.999,.999)*32767).astype("<i2").tobytes()


def render(text, cancelled=lambda: False, process_scope=nullcontext):
    """Yield one bounded phrase at a time. Close the iterator on early exit."""
    if not text.strip() or cancelled():
        return
    with subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _SPEAK],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as proc, process_scope(proc):
        try:
            from itertools import chain
            phrases = pairwise(chain(_phrases(text), [None]))
            for index, ((line, boundary), following) in enumerate(phrases):
                if cancelled():
                    break
                proc.stdin.write(base64.b64encode(line.encode("utf-8")) + b"\n")
                proc.stdin.flush()
                raw = proc.stdout.readline()
                if not raw:
                    raise RuntimeError(f"Local speech failed. Check Windows PowerShell and {VOICE}.")
                if cancelled():
                    break
                x = np.frombuffer(base64.b64decode(raw), "<i2").astype(float)/32768
                x, pause = _pace(x, line, index, boundary)
                first, last = index == 0, following is None
                clean = _shape(np.pad(x, (1800 if first else 0, 3200 if last else 1800)))
                pcm = mix(clean, _robotic(clean), first, last)
                if not last:
                    pcm += bytes(2*round(RATE*pause))
                if cancelled():
                    break
                yield Chunk(line, pcm)
        finally:
            if proc.poll() is None:
                proc.terminate()


def write_wav(text, destination):
    """Opt-in file export for synthetic fixtures only."""
    with wave.open(str(destination), "wb") as out:
        out.setparams((1,2,RATE,0,"NONE",""))
        for chunk in render(text):
            out.writeframesraw(chunk.pcm)


if __name__ == "__main__":
    if len(sys.argv) != 2 or Path(sys.argv[1]).exists():
        raise SystemExit("Choose a new .wav output path. Supply synthetic UTF-8 text on stdin.")
    write_wav(sys.stdin.buffer.read().decode("utf-8-sig"), sys.argv[1])

