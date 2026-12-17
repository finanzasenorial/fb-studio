"""Transcript de respaldo: si YouTube no entrega subtítulos (o los niega con «Too Many Requests»),
la app escucha el audio y saca el texto con tiempo por palabra (faster-whisper, en la misma computadora).
Escribe un archivo con el mismo formato que los subtítulos de YouTube (json3), así el resto no cambia."""
import json
import os
from pathlib import Path

MODELO = os.environ.get("FBS_WHISPER", "base")


def transcribir(video: Path, salida: Path, idioma="es", log=print):
    from faster_whisper import WhisperModel
    m = WhisperModel(MODELO, device="cpu", compute_type="int8",
                     download_root=os.environ.get("FBS_WHISPER_DIR") or None)
    # el audio se saca con ffmpeg (16 kHz, mono): no depende de la librería de audio de whisper
    import numpy as np
    from .util import correr, ffmpeg
    r = correr([ffmpeg(), "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
               binario=True, timeout=1800)
    audio = np.frombuffer(r.stdout, dtype=np.float32)
    segs, info = m.transcribe(audio, language=idioma, word_timestamps=True, vad_filter=True,
                              beam_size=1, condition_on_previous_text=False)
    eventos = []
    for s in segs:
        palabras = list(s.words or [])
        if not palabras:
            continue
        t0 = palabras[0].start
        eventos.append({"tStartMs": int(t0 * 1000), "dDurationMs": int((palabras[-1].end - t0) * 1000),
                        "segs": [{"utf8": w.word, "tOffsetMs": int((w.start - t0) * 1000)} for w in palabras]})
    salida.write_text(json.dumps({"events": eventos}, ensure_ascii=False), encoding="utf-8")
    log(f"transcript propio: {len(eventos)} frases ({MODELO})")
    return salida
