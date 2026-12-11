"""Detecta intros/disclaimers en los primeros segundos (mismo método que el Descargador).

Busca candidatos (negros, silencios junto a cortes de escena, cortes de escena) y corta en el
primero cuyo contenido previo se vea claramente distinto al resto del video.
"""
import re

import numpy as np

from .util import correr, ffmpeg

MAX_INTRO = 45.0


def _hist(video, t):
    r = correr([ffmpeg(), "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
                "-vf", "scale=64:36", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"], check=False, binario=True)
    b = np.frombuffer(r.stdout, dtype=np.uint8)
    if b.size < 64 * 36 * 3:
        return None
    px = b[:64 * 36 * 3].reshape(-1, 3) >> 5
    h = np.concatenate([np.bincount(px[:, c], minlength=8) for c in range(3)]).astype(float)
    return h / (64 * 36)


def _dist(a, b):
    return float(np.abs(a - b).sum() / 6)


def detectar(video, dur: float):
    """Devuelve (segundos, motivo)."""
    if dur < 20:
        return 0.0, "video demasiado corto"
    max_t = min(MAX_INTRO, dur - 15)
    if max_t < 2:
        return 0.0, "video demasiado corto"
    log = correr([ffmpeg(), "-hide_banner", "-nostats", "-t", f"{MAX_INTRO}", "-i", str(video),
                  "-vf", "blackdetect=d=0.2:pix_th=0.10,select='gt(scene,0.20)',showinfo",
                  "-af", "silencedetect=noise=-35dB:d=0.4", "-f", "null", "-"], check=False)
    num = lambda pat: [float(x) for x in re.findall(pat, log)]
    black = num(r"black_end:\s*([\d.]+)")
    sil = num(r"silence_end:\s*([\d.]+)")
    scn = num(r"Parsed_showinfo[^\n]*?pts_time:\s*([\d.]+)")
    cands = [(0, t, "negro") for t in black]
    for t in sil:
        near = sorted((s for s in scn if abs(s - t) <= 1.0), key=lambda s: abs(s - t))
        if near:
            cands.append((1, near[0], "silencio"))
    cands += [(2, t, "escena") for t in scn]
    seen, lista = set(), []
    for p, t, m in sorted((c for c in cands if 1.5 <= c[1] <= max_t), key=lambda c: (c[0], -c[1])):
        k = round(t, 1)
        if k not in seen:
            seen.add(k)
            lista.append((p, t, m))
    lista = lista[:8]
    if not lista:
        return 0.0, "sin candidatos"
    latest = max(t for _, t, _ in lista)
    start = MAX_INTRO + 10
    if start > dur - 5:
        start = latest + 10
    end = dur - 1
    if end - start < 3:
        return 0.0, "no hay suficiente video para comparar"
    rest = [h for h in (_hist(video, start + (end - start) * k / 9) for k in range(10)) if h is not None]
    if len(rest) < 3:
        return 0.0, "no se pudieron leer cuadros"
    normal = np.mean([_dist(rest[i], rest[j]) for i in range(len(rest)) for j in range(i + 1, len(rest))])
    for _, t, m in lista:
        before = [h for h in (_hist(video, t * f) for f in (0.2, 0.5, 0.8)) if h is not None]
        if len(before) < 2:
            continue
        d = np.mean([_dist(a, b) for a in before for b in rest])
        if d > 2 * normal and d > 0.12:
            return float(t), m
    return 0.0, "sin intro"
