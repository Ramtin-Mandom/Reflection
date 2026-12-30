"""Explicit local playback of a selected reply, using the approved Elder voice."""
from contextlib import closing, contextmanager
from itertools import chain


SAMPLE_TEXT = "Take your time. We can start with one small step."


class _Process:
    def __init__(self, process):
        self.process = process

    def close(self):
        if self.process.poll() is None:
            try:
                self.process.terminate()
            except OSError:
                pass


def play(text, token, caption, volume, level=None):
    import numpy as np
    import sounddevice
    from logos.Mascot_1.voice import RATE, render

    if token.cancelled:
        return
    @contextmanager
    def process_scope(process):
        owned = _Process(process)
        token.attach(owned)
        try:
            yield
        finally:
            token.detach(owned)

    block = 882                         # about 44 ms at the approved playback rate
    with closing(render(text, lambda: token.cancelled, process_scope=process_scope)) as phrases:
        first = next(phrases, None)
        if first is None or token.cancelled:
            return
        with sounddevice.RawOutputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=block,
                                         latency="low") as output:
            try:
                for phrase in chain((first,), phrases):
                    if token.cancelled:
                        break
                    pcm = phrase.pcm
                    if volume < 1:
                        pcm = (np.frombuffer(pcm, dtype="<i2") * volume).astype("<i2").tobytes()
                    caption(phrase.text)
                    for offset in range(0, len(pcm), block * 2):
                        if token.cancelled:
                            break
                        chunk = pcm[offset:offset + block * 2]
                        output.write(chunk)
                        if level:
                            values = np.frombuffer(chunk, dtype="<i2").astype(float) / 32768
                            rms = float(np.sqrt(np.mean(values ** 2)))
                            level(max(0, min(1, (rms - 0.006) * 6)))
            finally:
                if token.cancelled:
                    output.abort()
