# Mascot_1 · Elder

Open [preview.html](preview.html) in a desktop browser. Tap **Say hello**, choose **Long reply** for a 34-second example, or move the pointer over the character. Tap the head or press Escape to interrupt. The optional microphone measures volume for up to ten seconds. The sample text box only selects canned replies. The preview works offline, saves no microphone audio and has no connection to a Reflection session.

This is a standalone visual source kit. Nothing here starts with the app. For later integration see the [desktop animation proposal](../../docs/animation.md).

## Approved appearance and sound

- [model.png](model.png) is the original 1254 × 1254 artwork. Keep the weathered iron face, level ice-blue eyes, horizon emblem, straight grille and broad hydraulic neck. Expressions stay neutral.
- [model.js](model.js) constructs the front-facing head and neck meshes and their shaders. This is a shallow textured model for small movements, with no modeled back or full rotation. [texture.js](texture.js) holds a compressed copy of the texture for offline browser use.
- [animation.js](animation.js) drives pointer tracking, blinks, a small nod, status lighting and the grille. [preview.js](preview.js) demonstrates event handling, captions, audio playback and interruption.
- [voice.py](voice.py) generates speech from plain English text with **Microsoft David Desktop**, **50% robotic**, **static on** and **90% playback speed**. The voice itself comes from Windows. All processing is local. The static is the quiet radio effect from the approved preset.
- [samples](samples/) contains synthetic fixtures only. The ten short clips preserve the hand-timed performances. [passage.wav](samples/passage.wav) was generated from [passage.txt](samples/passage.txt) by the reusable voice engine. [cues.js](samples/cues.js) contains caption times and one amplitude byte per 882 samples. The browser plays only the selected file.

## Generating new replies

Use Windows PowerShell, the installed David desktop voice, Python 3.12 and NumPy. Preview playback has no Python dependency. To synthesize a test WAV from the repository root with a working project environment, choose an unused output filename.

```powershell
Get-Content -Raw -Encoding UTF8 logos/Mascot_1/samples/passage.txt |
  .venv\Scripts\python.exe -X utf8 logos/Mascot_1/voice.py build/elder-example.wav
```

For a real reply use the iterator in memory. Do not export user conversations. Call it from a worker after the user has enabled speech. The following adapter assumes a host-provided cancellation event and audio sink.

```python
from contextlib import closing
from logos.Mascot_1.voice import RATE, render

def speak_reply(text, cancelled, enqueue):
    with closing(render(text, cancelled.is_set)) as chunks:
        for chunk in chunks:
            if cancelled.is_set():
                break
            enqueue(chunk.text, chunk.pcm, RATE)
```

Each chunk contains mono signed 16-bit little-endian PCM at **19,845 Hz** with its pause included. Use a resampling output device if needed. Treat the last part of a chunk as silence. Do not insert another fixed wait between phrases. Text travels to one Windows process per reply via stdin. No prompts or audio need to be stored. A cold voice start can take a few seconds.

- Pass the whole spoken reply once so phrasing varies across sentences. Speech speed, local emphasis and pauses follow sentence length, punctuation, questions and paragraph breaks. Pitch tracking keeps the metallic layer aligned with the voice. The radio opening and closing sound once per reply.
- Keep at most one phrase ahead of playback. Work is bounded to 160 characters per chunk. On Stop, mute, session change or shutdown, stop audio immediately, clear queued chunks and reset the face. Invalidate late results by request ID. The generator checks cancellation between synthesis and processing stages. An in-flight Windows synthesis call can still finish before the worker exits.
- Keep UI updates on the main thread. Use the playback cursor for captions and mouth position. If the voice or output device is unavailable, preserve the readable response and offer text-only playback. No remote fallback.

## Rendering contract

Load the texture, model and animation scripts in the order in [preview.html](preview.html). After the texture image loads, call `animateElder(canvas, image)`. A native Tk host can use the same level and state contract with a native renderer or a local browser surface. Tk does not run JavaScript directly.

| Call | Use |
| --- | --- |
| `rig.look(x, y)` | Pointer position relative to center, each axis from −1 to 1 |
| `rig.setState('thinking')` | Start preparation, with a single nod |
| `rig.setState('mic', readLevel)` | Only while the microphone is actually active |
| `rig.setState('talk', readLevel)` | Only while speech is audible. Return the current amplitude from 0 to 1. |
| `rig.setState('idle')` | Stop, mute, failure, consent, help or completion |
| `rig.dispose()` | Release timers and listeners before removing the surface |

For live levels take the RMS of about 44 ms of normalized audio, subtract 0.006 for the noise floor, multiply by 6 and clamp to 0–1. Never animate from total text length. The preview draws at most about 24 frames per second while active on a 480 × 480 canvas. It sleeps between idle blinks, suspends while hidden, honors reduced motion and has a Canvas fallback when WebGL is unavailable. Keep the optional preview clips and original artwork out of the deployed runtime unless needed.
