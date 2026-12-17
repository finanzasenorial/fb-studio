"""Detección de llamados a la acción (CTA).

- Hablados: por los subtítulos (frase completa). Se quitan audio e imagen.
- Visuales: botón rojo de "suscribirse" o texto en pantalla (OCR).
  · Botón, barra o letrero (hasta ~1/3 del cuadro) -> se difumina esa zona y el video sigue en movimiento.
  · Letrero que tapa más de 1/3 del cuadro -> se congela la imagen (con la narración), como máximo el 10 % del video;
    lo que pase de ese 10 % se difumina.
  · Si los letreros grandes ocupan más del 20 % del video, el video se descarta y se elige otro.
"""
import json
import re
import shutil
import subprocess
import unicodedata

import numpy as np

from .util import correr, ffmpeg

# ---------------------------------------------------------------------------------------------
# VOCABULARIO DE CTA (español e inglés). Regla del usuario: todo llamado a suscribirse, dar like,
# comentar, compartir o activar la campana se quita, en cualquier canal (también canales nuevos).
# Para agregar una forma nueva basta con sumarla a estas listas.
# «suscribía», «suscritas», «el acuerdo suscrito» NO cuentan: son palabras de noticia, no llamados.
# ---------------------------------------------------------------------------------------------
SUSCRIBE = [
    # español
    "suscribete", "suscribanse", "suscribase", "suscribirte", "suscribirse", "suscribete al", "suscribete a",
    "suscribir al canal", "suscribirte al", "suscribanse al", "suscribete ya", "suscribete ahora",
    "subscribete", "subscribanse", "subscribirse", "subscribirte",          # con b, como lo escriben algunos
    # inglés
    "subscribe", "subscribed", "subscribe now", "hit subscribe", "like and subscribe", "please subscribe",
    "subscribe to", "subscribe for",
]
FUERTES = SUSCRIBE + [
    # like / me gusta
    "dale a me gusta", "dale me gusta", "denle me gusta", "denle a me gusta", "dale like", "denle like", "dales like",
    "regalame un like", "regalanos un like", "un like", "tu like", "su like", "manita arriba", "pulgar arriba",
    "deja tu me gusta", "dejen su like", "dejen su me gusta",
    # comentarios
    "dejen un comentario", "dejen sus comentarios", "dejame un comentario", "dejame tu comentario",
    "dejame en los comentarios", "leo los comentarios", "te leo en los comentarios", "los leo en los comentarios",
    "escribelo en los comentarios", "escribeme en los comentarios", "cuentame en los comentarios",
    "cuentanos en los comentarios", "dime en los comentarios", "diganme en los comentarios", "comentenlo",
    "comenten abajo", "comenta aqui", "comenten aqui", "escribe en los comentarios", "escriban en los comentarios",
    # campana / notificaciones
    "activa la campanita", "activen la campanita", "activa la campana", "activen la campana", "campana de notificaciones",
    "activen las notificaciones", "activa las notificaciones", "toca la campanita", "tocale a la campanita",
    # compartir
    "compartelo", "compartanlo", "compartan este video", "comparte este video", "comparte el video",
    "estas suscrito", "estas suscrita", "no estas suscrit*", "campanita", "activa las notificaciones",
    "activa la campana", "toca la campana", "dale a la campana", "dale like", "deja tu like", "dale me gusta",
    "regalame un like", "me gusta al video",
    "deja tu comentario", "dejanos tu comentario", "deja un comentario", "dejanos un comentario",
    "en los comentarios", "en la caja de comentarios", "comenta abajo", "comentalo", "comenta si", "comenta que",
    "comenta de donde", "comparte este video", "compartelo", "de donde nos ves", "desde donde nos ves",
    "super chat", "superchat", "membresia", "unete al canal", "nuestro canal", "mi canal",
    "bienvenidos al canal", "bienvenidos a este canal", "gracias por ver", "nos vemos en el proximo video",
    # inglés
    "like the video", "like this video", "hit the like", "smash the like", "hit the bell", "ring the bell",
    "turn on notifications", "in the comments", "leave a comment", "comment below", "let me know in the comments",
    "share this video", "join the channel", "thanks for watching", "see you in the next video",
]
DEBILES = [
    # frases que acompañan al CTA («si te gusta este contenido…», «nos ayudas muchísimo»)
    "si te gusta", "si te gusto", "si te esta gustando", "si esto te resulta util", "si te sirvio", "si quieres ver mas",
    "si quieren ver mas", "no olvides", "no olviden", "nos ayudas", "nos ayuda mucho", "me ayudas", "apoya al canal",
    "apoyen al canal", "para mas videos", "para que no te pierdas", "para no perderte", "para no perderse",
    "en este canal", "a este canal", "al canal", "gracias por", "nos vemos",
    "dejame", "dejanos", "deja tu", "activa", "like", "cuentanos", "dinos", "escribe", "comparte", "apoya",
    "comenta", "comentario", "comentarios", "este canal", "notificaciones",
    "link", "enlace", "descripcion", "haz clic", "haz click", "da clic", "pulsa", "toca", "boton", "canal", "video",
    "siguenos", "sigueme", "redes", "instagram", "tiktok", "facebook", "share", "follow", "bell",
]
# Palabras que, vistas en pantalla, cuentan como CTA visual (se difuminan)
VISUALES = SUSCRIBE + [
    "suscrito", "suscrita", "suscribirme", "campanita", "campana", "notificaciones", "dale like", "like",
    "me gusta", "comenta*", "comparte*", "activa la campana", "cuentame",
    "share", "comment*", "notifications", "bell",
]
# Palabras clave sueltas que el lector de texto a veces lee con una letra mal (SUSCR1BETE, SUSCRIBETEI…):
# se aceptan con 1 o 2 letras de diferencia.
CLAVES_TOLERANTES = ["suscribete", "suscribanse", "suscribirse", "suscribirte", "suscrito", "subscribe",
                     "subscribed", "comentarios", "notificaciones"]


def _distancia(a, b, tope=3):
    if abs(len(a) - len(b)) >= tope:
        return tope
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def parecida(palabra: str):
    """Clave CTA parecida a una palabra leída en pantalla (tolera 1 letra mal; 2 en palabras largas)."""
    w = norm(palabra).strip()
    if len(w) < 6:
        return None
    for k in CLAVES_TOLERANTES:
        if _distancia(w, k) <= (2 if len(k) >= 10 else 1):
            return k
    return None


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    return " " + re.sub(r"[^a-z0-9ñ]+", " ", s).strip() + " "


def _keys(lista):
    out = []
    for raw in lista:
        stem = raw.rstrip().endswith("*")
        k = norm(raw.rstrip("* ")).strip()
        if k:
            out.append((" " + k if stem else " " + k + " ", raw.rstrip("* ")))
    return out


KF, KD, KV = _keys(FUERTES), _keys(DEBILES), _keys(VISUALES)


def _first(plain, keys):
    for pat, name in keys:
        if pat in plain:
            return name
    return None


def map_sb(t, segs):
    """Tiempo del video original -> video descargado (sin los tramos de SponsorBlock)."""
    shift = 0.0
    for g in segs:
        if g["S"] <= t < g["E"]:
            return None
        if t >= g["E"]:
            shift += g["E"] - g["S"]
    return t - shift


def _palabras(data):
    """Palabras con su tiempo [(ini, fin, texto)] desde los subtítulos json3 (tiempo por palabra si lo hay)."""
    pal = []
    for ev in data.get("events") or []:
        segs = ev.get("segs")
        if not segs:
            continue
        t0 = ev.get("tStartMs", 0) / 1000.0
        fin_ev = t0 + ev.get("dDurationMs", 0) / 1000.0
        piezas = [(t0 + s.get("tOffsetMs", 0) / 1000.0, s.get("utf8", "")) for s in segs]
        for k, (t, txt) in enumerate(piezas):
            if not txt.strip():
                continue
            fin = piezas[k + 1][0] if k + 1 < len(piezas) else fin_ev
            pal.append([t, max(fin, t + 0.1), txt.strip()])
    pal.sort(key=lambda p: p[0])
    for k in range(len(pal) - 1):          # una palabra no se encima con la siguiente
        pal[k][1] = min(pal[k][1], max(pal[k][0] + 0.1, pal[k + 1][0]))
    return pal


def _oraciones(pal):
    """Agrupa palabras en oraciones (por puntuación o pausas largas)."""
    out, cur = [], []
    for k, (a, b, t) in enumerate(pal):
        if cur and (t[:1] in "¿¡" or a - cur[-1][1] > 1.2):
            out.append(cur)
            cur = []
        cur.append((a, b, t))
        if t[-1:] in ".!?…" and not re.match(r"^\d+\.$", t):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return [{"S": o[0][0], "E": o[-1][1], "T": " ".join(w[2] for w in o), "n": len(o)} for o in out]


def hablados(subs_path, sb_segs):
    """CTA dichos en voz (like, suscribirse, comentar, campana, compartir). Se corta la ORACIÓN completa.

    Intervalos [(ini, fin, texto)] en el tiempo del video descargado."""
    data = json.loads(open(subs_path, encoding="utf-8").read())
    ors = _oraciones(_palabras(data))
    for o in ors:
        p = norm(o["T"])
        o["F"], o["D"] = _first(p, KF), _first(p, KD)
        o["cta"] = bool(o["F"])
    # frases de acompañamiento cortas pegadas a un CTA («Si te gusta este contenido,» / «nos ayudas muchísimo.»)
    for _ in range(2):
        for k, o in enumerate(ors):
            if o["cta"] or not o["D"] or o["n"] > 14:
                continue
            vec = [ors[x] for x in (k - 1, k + 1) if 0 <= x < len(ors) and ors[x]["cta"]]
            if any(max(0.0, max(o["S"], v["S"]) - min(o["E"], v["E"])) < 2.0 for v in vec):
                o["cta"] = True
    merged = []
    for o in ors:
        if not o["cta"]:
            continue
        if merged and o["S"] - merged[-1]["E"] < 1.5:
            merged[-1]["E"] = max(merged[-1]["E"], o["E"])
            merged[-1]["T"] += " / " + o["T"]
        else:
            merged.append({"S": o["S"], "E": o["E"], "T": o["T"]})
    out = []
    for m in merged:
        a = map_sb(m["S"] - 0.15, sb_segs)
        b = map_sb(m["E"] + 0.25, sb_segs)
        a = a if a is not None else map_sb(m["S"], sb_segs)
        b = b if b is not None else map_sb(m["E"], sb_segs)
        if a is None or b is None or b <= 0:
            continue
        out.append((max(0.0, a), b, m["T"]))
    return out


# ---------------- visuales ----------------
def _boton_rojo(frame):
    """Caja (x0, y0, x1, y1) de un botón rojo con texto blanco (estilo SUSCRIBIRSE), o None."""
    from scipy import ndimage
    r, g, b = frame[..., 0].astype(int), frame[..., 1].astype(int), frame[..., 2].astype(int)
    red = (r >= 150) & (g <= 110) & (b <= 110) & ((r - g) >= 70) & ((r - b) >= 60)
    white = (r >= 200) & (g >= 200) & (b >= 200)
    if red.mean() < 0.002:
        return None
    dil = ndimage.binary_dilation(red, iterations=2)
    lab, n = ndimage.label(dil)
    h, w = red.shape
    for sl in ndimage.find_objects(lab):
        if sl is None:
            continue
        bh = sl[0].stop - sl[0].start
        bw = sl[1].stop - sl[1].start
        if bw < 0.05 * w or bw > 0.40 * w or bh < 3:
            continue
        ar = bw / bh
        if ar < 1.5 or ar > 7:
            continue
        area = bw * bh
        if red[sl].sum() / area < 0.30 or white[sl].sum() / area < 0.03:
            continue
        return (sl[1].start, sl[0].start, sl[1].stop, sl[0].stop)
    return None


TESS = shutil.which("tesseract") or next(
    (p for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",) if __import__("os").path.exists(p)), None)
_LANGS = None


def _langs():
    global _LANGS
    if _LANGS is None:
        r = subprocess.run([TESS, "--list-langs"], capture_output=True)
        have = r.stdout.decode("utf-8", "replace").split()
        _LANGS = "+".join(l for l in ("spa", "eng") if l in have) or "eng"
    return _LANGS


def _ocr_cajas(frame_png: bytes):
    """CTA vistos en el cuadro: [(palabra, (x0, y0, x1, y1))]. La caja es el RENGLÓN completo donde aparece
    la palabra (así se difumina «Escríbelo en los comentarios» entero, no solo «comentarios»)."""
    if not TESS:
        return []
    r = subprocess.run([TESS, "stdin", "stdout", "-l", _langs(), "--psm", "11", "tsv"],
                       input=frame_png, capture_output=True, timeout=60)
    renglones, claves = {}, {}
    for line in r.stdout.decode("utf-8", "replace").splitlines()[1:]:
        c = line.split("\t")
        if len(c) < 12 or not c[11].strip():
            continue
        try:
            conf = float(c[10])
        except ValueError:
            continue
        x, y, w, h = map(int, c[6:10])
        key = (c[2], c[3], c[4])          # bloque, párrafo, renglón
        renglones.setdefault(key, []).append((x, y, x + w, y + h, c[11]))
        if conf >= 50:
            k = _first(norm(c[11]), KV) or parecida(c[11])
            if k:
                claves.setdefault(key, k)
    # frases de dos o más palabras («dale like», «comment below»): se buscan en el renglón entero
    for key, ws in renglones.items():
        if key not in claves:
            k = _first(norm(" ".join(w[4] for w in ws)), KV)
            if k and " " in k:
                claves[key] = k
    out = []
    for key, k in claves.items():
        ws = renglones[key]
        out.append((k, (min(w[0] for w in ws), min(w[1] for w in ws), max(w[2] for w in ws), max(w[3] for w in ws))))
    return out


def _barra(frame, caja):
    """Si el letrero está dentro de una barra o recuadro de color parejo (barra de suscripción, cuadro de
    subtítulo), devuelve la caja de la barra completa: logo, nombre, 👍 y 🔔 incluidos."""
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = map(int, caja)
    ya, yb = max(0, y0 - 3), min(h - 1, y1 + 2)
    f = frame.astype(int)
    ref = np.median(np.concatenate([f[ya, x0:x1], f[yb, x0:x1]]), axis=0)
    def igual(x):
        return np.abs(f[ya, x] - ref).sum() < 60 and np.abs(f[yb, x] - ref).sum() < 60
    pareja = np.mean([igual(x) for x in range(x0, x1)]) if x1 > x0 else 0
    if pareja < 0.6:
        return caja                   # no hay barra pareja alrededor
    def recorrer(x, paso):
        ultimo, fallos = x, 0
        while 0 <= x < w and fallos <= 14:
            if igual(x):
                ultimo, fallos = x, 0
            else:
                fallos += 1
            x += paso
        return ultimo
    # + un margen para el logo redondo de la orilla (rompe el color parejo de la barra)
    bx0, bx1 = max(0, recorrer(x0 - 1, -1) - int(0.04 * w)), min(w, recorrer(x1, 1) + int(0.04 * w))
    # la barra es un poco más alta que el texto (logo redondo, campana)
    alto = y1 - y0
    return (bx0, max(0, int(y0 - 0.5 * alto)), bx1, min(h, int(y1 + 0.5 * alto)))


def _dice_cta(frame, caja):
    """¿El botón rojo de verdad dice «suscribirse» (o like, campana…)? Lee solo ese recuadro, ampliado."""
    from PIL import Image
    import io
    x0, y0, x1, y1 = caja
    h, w = frame.shape[:2]
    mx, my = (x1 - x0) // 6 + 2, (y1 - y0) // 4 + 2
    rec = frame[max(0, y0 - my):min(h, y1 + my), max(0, x0 - mx):min(w, x1 + mx)]
    im = Image.fromarray(rec).resize((rec.shape[1] * 4, rec.shape[0] * 4))
    for img in (im, Image.fromarray(255 - np.asarray(im))):   # texto blanco sobre rojo: también invertido
        bio = io.BytesIO()
        img.save(bio, "PNG")
        r = subprocess.run([TESS, "stdin", "stdout", "-l", _langs(), "--psm", "6"],
                           input=bio.getvalue(), capture_output=True, timeout=60)
        txt = r.stdout.decode("utf-8", "replace")
        if _first(norm(txt), KV) or any(parecida(w) for w in txt.split()):
            return True
    return False


ZONA_MAX = 0.18   # nunca se difumina más del 18 % del cuadro


def visuales(video, desde: float, dur: float, paso: float = 1.0):
    """CTA en pantalla (tiempo del video descargado).

    Devuelve (intervalos, aviso, zona):
    - intervalos [(ini, fin, motivo)] para congelar la imagen mientras se ve el CTA.
    - zona (x0, y0, x1, y1) en fracciones del cuadro cuando el CTA está fijo en casi todo el video:
      en ese caso no se congela (quedaría el video detenido) y la zona se limpia con zoom + difuminado.
    """
    from PIL import Image
    import io
    W, H = 640, 360
    r = correr([ffmpeg(), "-v", "error", "-ss", f"{desde:.3f}", "-i", str(video), "-an",
                "-vf", f"fps=1/{paso},scale={W}:{H}", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
               check=False, binario=True)
    buf = np.frombuffer(r.stdout, dtype=np.uint8)
    n = buf.size // (W * H * 3)
    frames = buf[: n * W * H * 3].reshape(n, H, W, 3)
    marcas, cajas = [], []
    for i in range(n):
        f = frames[i]
        t = desde + i * paso
        motivo, boxes = None, []
        caja = _boton_rojo(f)
        if caja and TESS and not _dice_cta(f, caja):
            caja = None   # algo rojo (bandera, flecha, ropa) que no dice «suscribirse»: no es el botón
        if caja:
            # el botón casi siempre va dentro de una barra (logo + nombre + 👍 a la izquierda, 🔔 a la derecha):
            # se difumina la barra completa, no solo el botón
            ancha = _barra(f, caja)
            if ancha == caja:     # sin barra pareja: margen fijo para logo/👍 (izquierda) y 🔔 (derecha)
                x0, y0, x1, y1 = caja
                bw, bh = x1 - x0, y1 - y0
                ancha = (max(0, int(x0 - 1.7 * bw)), max(0, int(y0 - 0.35 * bh)),
                         min(W, int(x1 + 0.6 * bw)), min(H, int(y1 + 0.35 * bh)))
            motivo, boxes = "botón de suscribirse", [ancha]
        if TESS:
            bio = io.BytesIO()
            Image.fromarray(f).save(bio, "PNG")
            words = _ocr_cajas(bio.getvalue())
            if words:
                motivo = motivo or f"texto «{words[0][0]}»"
                boxes += [_barra(f, b) for _, b in words]
        if motivo:
            marcas.append((t, motivo, boxes))
            cajas += boxes
    aviso = "" if TESS else "sin OCR (solo botón rojo)"
    # cobertura real: los huecos de menos de 4 s cuentan como letrero (el lector no ve todos los cuadros)
    cubierto, ini, prev = 0.0, None, None
    for t, *_ in marcas:
        if ini is None:
            ini = prev = t
        elif t - prev <= 4.0:
            prev = t
        else:
            cubierto += prev - ini + paso
            ini = prev = t
    if ini is not None:
        cubierto += prev - ini + paso
    if n and cubierto / (n * paso) > 0.35:
        pct = round(100 * cubierto / (n * paso))
        a = np.array(cajas, dtype=float)
        # Un letrero fijo está siempre en el mismo lugar: solo cuentan las marcas agrupadas alrededor
        # del punto más común. Si están regadas (titulares, cintillos de noticias), NO es un letrero fijo.
        cx, cy = (a[:, 0] + a[:, 2]) / 2 / W, (a[:, 1] + a[:, 3]) / 2 / H
        mx, my = np.median(cx), np.median(cy)
        cerca = (np.abs(cx - mx) < 0.12) & (np.abs(cy - my) < 0.12)
        if cerca.sum() < 0.7 * len(a):
            return [], f"texto en {pct}% del video pero disperso (no es un letrero fijo): no se difumina", None
        a = a[cerca]
        # zona estable del letrero (sin valores sueltos) + margen para íconos (pulgar, campana)
        x0, y0 = np.percentile(a[:, 0], 3), np.percentile(a[:, 1], 3)
        x1, y1 = np.percentile(a[:, 2], 97), np.percentile(a[:, 3], 97)
        mw, mh = (x1 - x0) * 0.25 + 12, (y1 - y0) * 0.15 + 10
        zona = (max(0, x0 - mw) / W, max(0, y0 - mh) / H, min(W, x1 + mw) / W, min(H, y1 + mh) / H)
        area = (zona[2] - zona[0]) * (zona[3] - zona[1])
        if area > ZONA_MAX or (zona[2] - zona[0]) > 0.6 or (zona[3] - zona[1]) > 0.45:
            return [], f"letrero en {pct}% del video pero demasiado grande ({round(100 * area)}% del cuadro): no se difumina", None
        return [], f"CTA fijo en {pct}% del video: se limpió con zoom + difuminado", zona
    # juntar cuadros seguidos en intervalos; margen amplio porque las animaciones
    # (barra blanca, logo, botón) empiezan antes y terminan después de lo que el lector reconoce
    out = []
    for t, m, boxes in marcas:
        a, b = max(desde, t - 4.0), min(dur, t + paso + 2.5)
        if out and a <= out[-1][1]:
            out[-1][1] = b
            out[-1][3] += boxes
        else:
            out.append([a, b, m, list(boxes)])
    res = []
    for a, b, m, boxes in out:
        # cada letrero por separado (p. ej. botón arriba a la izquierda + barra al centro = 2 zonas, no una gigante)
        grupos = []
        for bx in sorted(boxes):
            for g in grupos:
                if bx[0] <= g[2] + 8 and bx[2] >= g[0] - 8 and bx[1] <= g[3] + 4 and bx[3] >= g[1] - 4:
                    g[:] = [min(g[0], bx[0]), min(g[1], bx[1]), max(g[2], bx[2]), max(g[3], bx[3])]
                    break
            else:
                grupos.append(list(bx))
        cajas = []
        for x0, y0, x1, y1 in grupos:
            # margen para la animación (el botón crece, aparecen la campana o el pulgar)
            mw, mh = (x1 - x0) * 0.15 + 8, (y1 - y0) * 0.25 + 6
            cajas.append((max(0, x0 - mw) / W, max(0, y0 - mh) / H, min(W, x1 + mw) / W, min(H, y1 + mh) / H))
        res.append((a, b, m, cajas))
    return res, aviso, None


CONGELAR_MAX = 0.10   # nunca se congela más del 10 % del video
DESCARTAR = 0.20      # si los letreros grandes ocupan más del 20 %, el video se descarta


DIFUMINAR_MAX = 0.35  # regla del usuario: siempre difuminar. Solo se congela si el letrero tapa más de ~1/3 del cuadro


def es_chica(caja):
    """¿Se puede difuminar sin arruinar la imagen? (barras de suscripción, botones, etiquetas, subtítulos)."""
    return bool(caja) and (caja[2] - caja[0]) * (caja[3] - caja[1]) <= DIFUMINAR_MAX \
        and (caja[3] - caja[1]) <= 0.5


def repartir(vis, seg_utiles):
    """Decide qué CTA visual se difumina y cuál se congela.

    Devuelve (congelar [(a, b, motivo)], difuminar [(a, b, caja)], pct_grandes)."""
    difuminar, grandes = [], []
    for a, b, m, *r in vis:
        cajas = r[0] if r else []
        if cajas and not isinstance(cajas, list):
            cajas = [cajas]
        if cajas and all(es_chica(c) for c in cajas):
            difuminar += [(a, b, c) for c in cajas]
        else:
            grandes.append((a, b, m, cajas))
    pct = 100 * sum(b - a for a, b, *_ in grandes) / max(1.0, seg_utiles)
    congelar, usado = [], 0.0
    for a, b, m, cajas in grandes:
        if usado + (b - a) <= CONGELAR_MAX * seg_utiles or not cajas:
            congelar.append((a, b, m))
            usado += b - a
        else:
            difuminar += [(a, b, c) for c in cajas]
    return congelar, sorted(difuminar), round(pct, 1)
