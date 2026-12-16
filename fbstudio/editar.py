"""Arma el video final 1:1 (dentro de la plantilla) y la historia 9:16.

Plan de edición sobre el video descargado, desde el fin de la intro:
- CTA hablado -> se quita el tramo (audio e imagen).
- CTA visual grande -> se queda el audio y se congela el último cuadro limpio mientras dure.
- CTA visual chico (botón) -> se difumina esa zona mientras está en pantalla; el video sigue.
"""
from pathlib import Path

from .plantilla import BAND, BOX_H, S, hex_rgb
from .util import correr, duracion, ffmpeg, tiene_audio, video_info

MIN_SEG = 0.15


def _restar(intervalos, quitar):
    """intervalos - quitar (listas de (a, b))."""
    out = []
    for a, b in intervalos:
        partes = [(a, b)]
        for qa, qb in quitar:
            nuevas = []
            for pa, pb in partes:
                if qb <= pa or qa >= pb:
                    nuevas.append((pa, pb))
                else:
                    if qa > pa:
                        nuevas.append((pa, qa))
                    if qb < pb:
                        nuevas.append((qb, pb))
            partes = nuevas
        out += partes
    return [(a, b) for a, b in out if b - a >= MIN_SEG]


def _unir(iv):
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1] + 0.05:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def plan(t0: float, dur: float, hablados, visuales):
    """Lista de segmentos ('n', a, b) normal o ('f', a, b, t_cuadro) congelado."""
    quitar = _unir([(max(t0, a), min(dur, b)) for a, b, *_ in hablados if b > t0 and a < dur])
    congelar = _restar(_unir([(max(t0, a), min(dur, b)) for a, b, *_ in visuales if b > t0 and a < dur]), quitar)
    normales = _restar([(t0, dur)], quitar + congelar)
    segs = [("n", a, b) for a, b in normales]
    for a, b in congelar:
        # último cuadro limpio antes del CTA; si no hay, el primero limpio después
        t = a - 0.25
        if t < t0 or any(qa <= t < qb for qa, qb in quitar):
            t = b + 0.1
        segs.append(("f", a, b, min(t, dur - 0.1)))
    return sorted(segs, key=lambda s: s[1])


MAX_ZOOM_CORTE = 0.15      # se puede recortar hasta 15 % por lado (zoom de ~1.18x)


def limpieza(zona, w, h):
    """Plan para quitar un letrero fijo: recorte (zoom) alejándose de él + difuminado de lo que quede.

    zona: (x0, y0, x1, y1) en fracciones del cuadro. Devuelve dict con el recorte y la zona a difuminar
    (en píxeles del recorte), o None.
    """
    if not zona:
        return None
    zx0, zy0, zx1, zy1 = zona
    cx, cy = (zx0 + zx1) / 2, (zy0 + zy1) / 2
    izq, arr = cx < 0.5, cy < 0.5
    # cuánto habría que recortar por cada eje para sacarlo del todo
    nec_x = zx1 if izq else 1 - zx0
    nec_y = zy1 if arr else 1 - zy0
    en_borde = min(nec_x, nec_y) < 0.6
    corte = min(MAX_ZOOM_CORTE, min(nec_x, nec_y)) if en_borde else 0.0
    c = 1 - corte
    cw, ch = int(w * c) // 2 * 2, int(h * c) // 2 * 2
    ox = (w - cw) if izq else 0
    oy = (h - ch) if arr else 0
    # lo que queda del letrero dentro del recorte
    rx0, ry0 = max(zx0 * w, ox) - ox, max(zy0 * h, oy) - oy
    rx1, ry1 = min(zx1 * w, ox + cw) - ox, min(zy1 * h, oy + ch) - oy
    blur = None
    if rx1 - rx0 > 4 and ry1 - ry0 > 4:
        blur = (int(rx0) // 2 * 2, int(ry0) // 2 * 2, int(rx1 - rx0) // 2 * 2 + 2, int(ry1 - ry0) // 2 * 2 + 2)
        bx, by, bw, bh = blur
        blur = (bx, by, min(bw, cw - bx), min(bh, ch - by))
    return {"crop": (cw, ch, ox, oy), "blur": blur}


def _pre(lim, ent, sal):
    """Filtro de limpieza de [ent] a [sal]."""
    if not lim:
        return f"{ent}null{sal}"
    cw, ch, ox, oy = lim["crop"]
    g = f"{ent}crop={cw}:{ch}:{ox}:{oy}"
    if not lim["blur"]:
        return g + sal
    bx, by, bw, bh = lim["blur"]
    t = sal.strip("[]")
    sig = max(12, int(min(bw, bh) * 0.25))
    return (g + f",split=2[{t}b][{t}t];[{t}t]crop={bw}:{bh}:{bx}:{by},gblur=sigma={sig},"
            f"gblur=sigma={sig}[{t}g];[{t}b][{t}g]overlay={bx}:{by}{sal}")


def _difuminados(regs, w, h, ent, sal, desplazar=0.0):
    """Difumina cada zona solo mientras su CTA está en pantalla (tiempo del video de entrada).
    Las zonas del mismo lugar se agrupan para usar pocos filtros. Devuelve (filtro, etiqueta_salida)."""
    grupos = {}
    for a, b, (x0, y0, x1, y1) in regs or []:
        a, b = a - desplazar, b - desplazar
        if b <= 0:
            continue
        k = (round((x0 + x1) * 2), round((y0 + y1) * 2))
        g = grupos.setdefault(k, {"c": [x0, y0, x1, y1], "t": []})
        c = g["c"]
        g["c"] = [min(c[0], x0), min(c[1], y0), max(c[2], x1), max(c[3], y1)]
        g["t"].append((max(0.0, a), b))
    if not grupos:
        return None, ent
    partes, cur = [], ent
    for i, g in enumerate(grupos.values()):
        x0, y0, x1, y1 = g["c"]
        bx, by = int(x0 * w) // 2 * 2, int(y0 * h) // 2 * 2
        bw = min(max(8, int((x1 - x0) * w) // 2 * 2), w - bx)
        bh = min(max(8, int((y1 - y0) * h) // 2 * 2), h - by)
        sig = max(12, int(min(bw, bh) * 0.25))
        en = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in g["t"])
        nxt = sal if i == len(grupos) - 1 else f"[d{i}]"
        partes.append(f"{cur}split=2[d{i}a][d{i}b];[d{i}b]crop={bw}:{bh}:{bx}:{by},gblur=sigma={sig},"
                      f"gblur=sigma={sig}[d{i}g];[d{i}a][d{i}g]overlay={bx}:{by}:enable='{en}'{nxt}")
        cur = nxt
    return ";".join(partes), sal


def armar(video: Path, plantilla_png: Path, salida: Path, segs, zona=None, timeout=3600, difuminar=None):
    w, h, fps = video_info(video)
    audio = tiene_audio(video)
    lim = limpieza(zona, w, h)
    fpss = f"{fps:.3f}"
    inputs = ["-loop", "1", "-framerate", fpss, "-i", str(plantilla_png), "-i", str(video)]
    fondo_in = "0:v"
    caja = (f"scale={S}:{BOX_H}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"setsar=1,fps={fpss},format=yuv420p")
    filtros = []
    t0 = segs[0][1] if segs else 0.0
    quitados = []          # tramos que se eliminan (entre segmentos que se conservan)
    fin_prev = t0
    for s in segs:
        if s[1] - fin_prev > 0.01:
            quitados.append((fin_prev, s[1]))
        fin_prev = s[2]
    congelados = [s for s in segs if s[0] == "f"]
    if not quitados and not congelados:
        # camino rápido: solo recorte de inicio
        a, b = segs[0][1], segs[0][2]
        inputs = ["-loop", "1", "-framerate", fpss, "-i", str(plantilla_png),
                  "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(video)]
        f_dif, ent = _difuminados(difuminar, w, h, "[1:v]", "[dv]", desplazar=a)
        if f_dif:
            filtros.append(f_dif)
        filtros.append(_pre(lim, ent, "[src]"))
        filtros.append(f"[src]{caja}[cv]")
        amap = "1:a?"
    else:
        # una sola pasada:
        #  1) select quita los tramos hablados y, en cada congelado, los cuadros después del cuadro limpio;
        #  2) loop repite el cuadro limpio esas mismas veces (el audio se queda completo y sincronizado).
        dur_total = segs[-1][2]
        huecos = list(quitados)
        congelar = []          # (t_cuadro, fin)
        for _, a, b, tc in congelados:
            tc = min(tc, a)    # el cuadro limpio queda antes del CTA
            congelar.append((tc, b))
            huecos.append((tc + 0.5 / fps, b))
        conv = lambda x: f"{x:.4f}"
        cond = f"gte(t,{conv(t0)})*lt(t,{conv(dur_total)})"
        cond_audio = cond + ("*not(" + "+".join(f"between(t,{conv(a)},{conv(b)})" for a, b in quitados) + ")" if quitados else "")
        if huecos:
            cond += "*not(" + "+".join(f"between(t,{conv(a)},{conv(b)})" for a, b in huecos) + ")"
        # cuadros que sobreviven al select (video de cuadros constantes)
        n_tot = int(dur_total * fps) + 1
        tiempos = [i / fps for i in range(n_tot)]
        def vivo(t):
            if t < t0 or t >= dur_total:
                return False
            return not any(a <= t <= b for a, b in huecos)
        idx_vivo, cuenta = [], 0
        for t in tiempos:
            idx_vivo.append(cuenta)
            if vivo(t):
                cuenta += 1
        loops = []
        for tc, b in congelar:
            i_tc = min(n_tot - 1, int(round(tc * fps)))
            # cuántos cuadros se quitaron entre el cuadro limpio y el fin del CTA
            n_quitados = sum(1 for t in tiempos if tc + 0.5 / fps <= t <= b and t >= t0 and t < dur_total
                             and not any(qa <= t <= qb for qa, qb in quitados))
            if n_quitados > 0 and vivo(tiempos[i_tc]):
                loops.append((idx_vivo[i_tc], n_quitados))
        cadena = [f"select='{cond}'"]
        # de atrás hacia adelante, para que cada inserción no mueva las posiciones de las anteriores
        for start, n in sorted(loops, reverse=True):
            cadena.append(f"loop=loop={n}:size=1:start={start}")
        cadena.append(f"setpts=N/({fpss})/TB")
        f_dif, ent = _difuminados(difuminar, w, h, "[1:v]", "[dv]")
        if f_dif:
            filtros.append(f_dif)
        filtros.append(ent + ",".join(cadena) + "[sel]")
        cond = cond_audio
        filtros.append(_pre(lim, "[sel]", "[src]"))
        filtros.append(f"[src]{caja}[cv]")
        if audio:
            filtros.append(f"[1:a]aselect='{cond}',asetpts=N/SR/TB[ca]")
        amap = "[ca]" if audio else None
    filtros.append(f"[{fondo_in}][cv]overlay=x=(W-w)/2:y={BAND}+({BOX_H}-h)/2:shortest=1,format=yuv420p[out]")
    script = salida.with_suffix(".filtros.txt")
    script.write_text(";\n".join(filtros), encoding="utf-8")
    args = [ffmpeg(), "-y", "-hide_banner", "-loglevel", "error"] + inputs + [
        "-/filter_complex", str(script), "-map", "[out]"]
    if amap:
        args += ["-map", amap]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-r", fpss,
             "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(salida)]
    correr(args, timeout=timeout)
    return salida


def historia(video_1x1: Path, salida: Path, color_fondo: str = "#000000", max_seg: float = 59.0):
    """Historia = los primeros 60 s del reel publicado, centrado en 9:16 sobre negro
    (igual que cuando se comparte un reel a la historia desde Facebook)."""
    r, g, b = hex_rgb(color_fondo)
    dur = min(max_seg, duracion(video_1x1))
    correr([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-t", f"{dur:.2f}", "-i", str(video_1x1),
            "-vf", f"scale=1080:1080,pad=1080:1920:0:420:color=0x{r:02X}{g:02X}{b:02X},format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", str(salida)], timeout=900)
    return salida
