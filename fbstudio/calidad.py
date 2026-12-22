"""Control de calidad del reel antes de publicarlo.

Revisa unos pocos cuadros (rápido, ~10 s): que la imagen no quede borrosa comparada con el
video original, que no salga en negro, que tenga audio si el original lo tenía y que la
duración sea razonable. Devuelve la lista de problemas (vacía = todo bien).
"""
import numpy as np

from .plantilla import BAND, BOX_H, S
from .util import correr, duracion, ffmpeg, tiene_audio

MUESTRAS = 8
W, H = 480, 270


def _cuadro(video, t, recorte=None):
    vf = (f"crop={recorte}," if recorte else "") + f"scale={W}:{H},format=gray"
    r = correr([ffmpeg(), "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(video), "-frames:v", "1",
                "-vf", vf, "-f", "rawvideo", "-"], check=False, binario=True)
    b = np.frombuffer(r.stdout, dtype=np.uint8)
    return b[: W * H].reshape(H, W).astype(np.float32) if b.size >= W * H else None


def _nitidez(g):
    # varianza del laplaciano: alta = nítido, baja = borroso
    lap = g[1:-1, 1:-1] * -4 + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]
    return float(lap.var())


def _pares(t0, d_orig, d_reel, segs):
    """Momentos (original, reel) que muestran EL MISMO cuadro. Los cortes de CTA recorren el reel respecto
    al original: comparar a la misma fracción mezclaba escenas distintas y daba «borroso» por error."""
    pares = []
    if segs:
        normales, pos = [], 0.0
        for s in segs:
            if s[0] == "n":
                normales.append((s[1], s[2], pos))
            pos += s[2] - s[1]
        total = sum(b - a for a, b, _ in normales)
        if total > 0:
            for i in range(MUESTRAS):
                x = (i + 0.5) / MUESTRAS * total
                for a, b, r0 in normales:
                    if x <= b - a:
                        pares.append((a + x, r0 + x))
                        break
                    x -= b - a
            return pares
    return [(t0 + (i + 0.5) / MUESTRAS * (d_orig - t0), (i + 0.5) / MUESTRAS * d_reel) for i in range(MUESTRAS)]


def revisar(original, reel, t0: float, segs=None) -> list:
    problemas = []
    d_orig, d_reel = duracion(original), duracion(reel)
    if d_reel < 20 or d_reel < 0.5 * max(1.0, d_orig - t0):
        problemas.append(f"duración rara ({d_reel:.0f}s de {d_orig:.0f}s)")
    if tiene_audio(original) and not tiene_audio(reel):
        problemas.append("se perdió el audio")
    caja = f"{S}:{BOX_H}:0:{BAND}"        # zona del video dentro de la plantilla 1:1
    nit_o, nit_r, negros = [], [], 0
    for t_o, t_r in _pares(t0, d_orig, d_reel, segs):
        a = _cuadro(original, t_o)
        b = _cuadro(reel, min(t_r, max(0.0, d_reel - 0.1)), caja)
        if a is None or b is None:
            continue
        if b.mean() < 10 and a.mean() >= 10:
            negros += 1
        nit_o.append(_nitidez(a))
        nit_r.append(_nitidez(b))
    if nit_o and nit_r:
        ratio = np.median(nit_r) / max(1.0, np.median(nit_o))
        if ratio < 0.35:
            problemas.append(f"imagen borrosa (nitidez {round(100 * ratio)}% del original)")
    if negros >= MUESTRAS // 2:
        problemas.append("imagen en negro")
    return problemas
