"""Elige el siguiente video de la hoja de canales de una página.

Regla (igual que la skill facebook1): se recorren los canales en el orden de la hoja, en círculo;
de cada canal se toma el video más reciente que dure 46:59 o menos y que no se haya usado.
"""
import csv
import io
import json
import os
import re
import subprocess
import sys
import urllib.parse

import requests

from .util import ESTADO, escribir_json, hoy_str, leer_json

MAX_SEG = 2819  # 46:59


YT = re.compile(r"https?://(?:www\.)?youtube\.com/(?:@[^\s\"/?]+|channel/UC[\w-]+|c/[^\s\"/?]+|user/[^\s\"/?]+)", re.I)


def leer_canales(pagina: dict):
    """Canales de la pestaña de la página, en orden (fila por fila, de izquierda a derecha).

    Acepta el link escrito en una celda, como hipervínculo o con =HYPERLINK(...). El nombre es el
    texto de la celda (o el de la celda de la izquierda si la celda solo tiene el link).
    """
    import openpyxl
    m = re.search(r"/d/([\w-]+)", pagina["hoja"])
    r = requests.get(f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=xlsx", timeout=120)
    r.raise_for_status()
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    ws = wb[pagina.get("pestana", "Hoja 1")]
    canales, vistos, rojos = [], set(), []
    for row in ws.iter_rows():
        for c in row:
            v = c.value if isinstance(c.value, str) else ""
            if v.strip() and es_rojo(c):
                # REGLA DEL USUARIO: canal con fondo rojo = PROHIBIDO, jamás se descarga ni se publica
                link = (YT.search(c.hyperlink.target).group(0) if c.hyperlink and c.hyperlink.target
                        and YT.search(c.hyperlink.target) else YT.search(v).group(0) if YT.search(v) else "")
                mm = re.search(r',\s*"([^"]*)"\s*\)\s*$', v)
                rojos.append({"nombre": (mm.group(1) if mm else v).strip(), "url": link.rstrip("/")})
                continue
            link, nombre = None, None
            if c.hyperlink and c.hyperlink.target and YT.search(c.hyperlink.target):
                link, nombre = YT.search(c.hyperlink.target).group(0), v
            elif v.upper().startswith("=HYPERLINK(") and YT.search(v):
                link = YT.search(v).group(0)
                mm = re.search(r',\s*"([^"]*)"\s*\)\s*$', v)
                nombre = mm.group(1) if mm else ""
            elif YT.search(v):
                link = YT.search(v).group(0)
                izq = ws.cell(row=c.row, column=c.column - 1).value if c.column > 1 else None
                nombre = str(izq).strip() if izq and not YT.search(str(izq)) else ""
            if not link:
                continue
            if not nombre or YT.search(nombre) or nombre.startswith("http"):
                izq = ws.cell(row=c.row, column=c.column - 1).value if c.column > 1 else None
                nombre = str(izq).strip() if izq and not YT.search(str(izq)) else ""
            link = link.rstrip("/")
            if link.lower() in vistos:
                continue
            vistos.add(link.lower())
            canales.append({"nombre": (nombre or link.split("/")[-1]).strip(), "url": link + "/videos"})
    guardar_prohibidos(pagina["id"], rojos)
    return [c for c in canales if not prohibido(pagina["id"], c["nombre"], c["url"])]


# ---------------- canales prohibidos (fondo rojo en la hoja) ----------------
def es_rojo(celda):
    try:
        f = celda.fill
        if not f or not f.fill_type:
            return False
        rgb = f.fgColor.rgb if isinstance(f.fgColor.rgb, str) else ""
        r, g, b = int(rgb[-6:-4], 16), int(rgb[-4:-2], 16), int(rgb[-2:], 16)
        return r >= 0xB0 and g <= 0x70 and b <= 0x70
    except Exception:
        return False


def _clave(t):
    import unicodedata
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", t)


def _url_clave(u):
    return re.sub(r"/(videos|featured|shorts|streams)$", "", urllib.parse.unquote(str(u or "")).rstrip("/").lower())


def guardar_prohibidos(pid, rojos):
    """Une los canales en rojo de la hoja a la lista permanente (una vez en rojo, prohibido para siempre)."""
    p = ESTADO / pid / "prohibidos.json"
    d = leer_json(p, {})
    nuevo = False
    for x in rojos:
        k = _clave(x["nombre"]) or _url_clave(x["url"])
        if k and k not in d:
            d[k] = {"nombre": x["nombre"], "url": x["url"], "desde": hoy_str()}
            nuevo = True
        elif k and x["url"] and not d[k].get("url"):
            d[k]["url"] = x["url"]
            nuevo = True
    if nuevo:
        escribir_json(p, d)
    return d


def prohibido(pid, nombre="", url=""):
    d = leer_json(ESTADO / pid / "prohibidos.json", {})
    k, u = _clave(nombre), _url_clave(url)
    return any((k and (k == kk or k == _clave(x.get("nombre")))) or (u and u == _url_clave(x.get("url")))
               for kk, x in d.items())


def revisar_rojos(pagina):
    """Vuelve a leer la hoja para ver si hay canales nuevos en rojo (antes de preparar y antes de publicar)."""
    try:
        leer_canales(pagina)
    except Exception as e:
        print(f"  ! no se pudo releer la hoja para revisar canales en rojo: {e}", flush=True)


# REGLA DEL USUARIO (23/12): canales en «cuenta regresiva». De estos se lee la lista COMPLETA del canal
# (no solo los 60 más nuevos) y solo se usan los videos desde el indicado hacia los más viejos, uno por uno
# hasta el primero que subió el canal. Lo más nuevo (que ya no es en español) se ignora.
CUENTA_REGRESIVA = {
    "MEXICO HOY": "M-As9fiuYI0",   # «Agricultores salen de EE.UU. cuando Trump creía llegar intocable a las urnas»
}


def _clave(nombre: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", nombre or "")
    return " ".join("".join(ch for ch in t if not unicodedata.combining(ch)).upper().split())


def cuenta_regresiva(nombre: str):
    return CUENTA_REGRESIVA.get(_clave(nombre))


def videos_de_canal(url: str, cookies=None, todos=False):
    """IDs y duración de los videos del canal, del más nuevo al más viejo."""
    cmd = [sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J", "--no-warnings",
           "--extractor-args", "youtube:lang=es"]
    if not todos:
        cmd += ["--playlist-end", "60"]
    if cookies:
        cmd += ["--cookies", str(cookies)]
    if os.environ.get("YT_PROXY"):
        cmd += ["--proxy", os.environ["YT_PROXY"]]
    r = subprocess.run(cmd + [url], capture_output=True, timeout=300)
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()
        print(f"  ! no se pudo listar {url}: {(err[-1] if err else r.returncode)}"[:400], flush=True)
        return []
    data = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
    out = []
    for e in data.get("entries") or []:
        if e.get("id") and len(e["id"]) == 11:
            out.append({"id": e["id"], "dur": e.get("duration"), "titulo": e.get("title") or ""})
    return out


def catalogo(pagina: dict, cookies=None, forzar=False):
    """Catálogo del día (se arma una vez al día para no consultar YouTube cada hora)."""
    p = ESTADO / pagina["id"] / "catalogo.json"
    cat = leer_json(p, {})
    if not forzar and cat.get("fecha") == hoy_str() and cat.get("canales"):
        return cat
    canales = leer_canales(pagina)
    print(f"  canales en la hoja: {len(canales)}", flush=True)
    for c in canales:
        desde = cuenta_regresiva(c["nombre"])
        if desde:
            vids = videos_de_canal(c["url"], cookies, todos=True)
            ids = [v["id"] for v in vids]
            # si no aparece el video de arranque, no se usa el canal ese día (nunca lo más nuevo por error)
            c["videos"] = vids[ids.index(desde):] if desde in ids else []
            c["cuenta_regresiva"] = desde
        else:
            c["videos"] = videos_de_canal(c["url"], cookies)
        print(f"  {c['nombre']}: {len(c['videos'])} videos", flush=True)
    cat = {"fecha": hoy_str(), "canales": canales}
    if not any(c["videos"] for c in canales):
        raise RuntimeError("No se pudo listar ningún canal de YouTube (revisar cookies o bloqueo)")
    escribir_json(p, cat)
    return cat


def usados(pagina_id: str):
    """Videos que ya no se deben volver a elegir: solo los publicados (o publicados en parte)."""
    d = leer_json(ESTADO / pagina_id / "usados.json", {})
    return {k: v for k, v in d.items() if v.get("estado") in ("publicado", "parcial")}


def anotar_fallo(pagina_id: str, vid: str, error: str):
    """Registro informativo de descargas fallidas. No descarta el video: se reintenta en otra ocasión."""
    p = ESTADO / pagina_id / "fallidos.json"
    d = leer_json(p, {})
    x = d.setdefault(vid, {"veces": 0})
    x.update(veces=x["veces"] + 1, ultima=hoy_str(), error=str(error)[:200])
    escribir_json(p, d)


def marcar_usado(pagina_id: str, vid: str, estado: str, extra=None):
    p = ESTADO / pagina_id / "usados.json"
    d = leer_json(p, {})
    d[vid] = {"estado": estado, "fecha": hoy_str(), **(extra or {})}
    escribir_json(p, d)


# ---------------- prioridad media por rendimiento ----------------
CADA_DIAS = 14          # cada cuánto se recalcula (solo, en GitHub, sin IA)
SEPARACION = 6          # un canal no se repite hasta que pasen al menos 6 videos de otros canales
MIN_MEDIDOS = 3         # con menos reels medidos, el canal va con peso normal (se sigue probando)


def pesos(pid, forzar=False):
    """Peso de cada canal: 3 = el mejor 25 %, 2 = el siguiente 25 %, 1 = los demás y los nuevos.
    Se calcula con los puntos promedio de sus reels (analisis.json) y se guarda; se rehace cada 14 días."""
    from datetime import date, timedelta
    p = ESTADO / pid / "pesos.json"
    d = leer_json(p, {})
    if not forzar and d.get("fecha") and date.fromisoformat(d["fecha"]) + timedelta(days=CADA_DIAS) > date.fromisoformat(hoy_str()):
        return d
    g = (leer_json(ESTADO / pid / "analisis.json", {}).get("por_canal")) or {}
    medidos = sorted(((c, v["prom_puntos"]) for c, v in g.items() if v.get("n", 0) >= MIN_MEDIDOS and not prohibido(pid, c)),
                     key=lambda x: -x[1])
    n = len(medidos)
    w = {}
    for k, (c, _) in enumerate(medidos):
        w[c] = 3 if k < max(1, round(n * 0.25)) else 2 if k < max(2, round(n * 0.5)) else 1
    d = {"fecha": hoy_str(), "proxima": (date.fromisoformat(hoy_str()) + timedelta(days=CADA_DIAS)).isoformat(),
         "pesos": w, "detalle": {c: round(v, 1) for c, v in medidos},
         "regla": "3 = mejor 25 %, 2 = siguiente 25 %, 1 = resto y canales nuevos; separación mínima de 6 videos"}
    escribir_json(p, d)
    print(f"  prioridad de canales recalculada ({n} con datos)", flush=True)
    return d


def _peso(w, canal):
    return w.get(canal, 1)


def avanzar_turno(pagina: dict, canal: str):
    """Pasa el turno al canal que sigue del que se acaba de publicar. Si un canal falla, conserva su turno."""
    pid = pagina["id"]
    canales = leer_json(ESTADO / pid / "catalogo.json", {}).get("canales") or []
    nombres = [c["nombre"] for c in canales]
    if canal not in nombres:
        return
    w = pesos(pid)["pesos"]
    rot = leer_json(ESTADO / pid / "rotacion.json", {})
    cred = rot.get("credito") or {}
    total = sum(_peso(w, c) for c in nombres)
    for c in nombres:                                   # reparto ponderado parejo (suave)
        cred[c] = cred.get(c, 0) + _peso(w, c)
    cred[canal] = cred.get(canal, 0) - total
    ult = ([canal] + (rot.get("ultimos") or []))[:SEPARACION]
    escribir_json(ESTADO / pid / "rotacion.json",
                  {"credito": {c: round(cred[c], 3) for c in nombres}, "ultimos": ult,
                   "siguiente_canal": (nombres.index(canal) + 1) % len(nombres)})


def titulo_extranjero(t: str) -> bool:
    """REGLA DEL USUARIO (23/12): solo videos en español. Un título con letras fuera del alfabeto
    español (vietnamita, ruso, árabe, japonés…) delata un video en otro idioma: se salta sin descargarlo.
    Los emojis y símbolos no cuentan; solo las letras."""
    return any(ch.isalpha() and ord(ch) > 0xFF for ch in t or "")


def siguiente(pagina: dict, cookies=None, excluir=()):
    """Devuelve {'id','canal','dur'} o None si no queda ninguno válido."""
    cat = catalogo(pagina, cookies)
    canales = cat["canales"]
    if not canales:
        return None
    pid = pagina["id"]
    est = leer_json(ESTADO / pid / "rotacion.json", {"siguiente_canal": 0})
    ya = usados(pid)
    # un video que ya falló el control de calidad (borroso, etc.) volvería a fallar: no se reintenta
    malos = {k for k, x in leer_json(ESTADO / pid / "fallidos.json", {}).items()
             if str(x.get("error", "")).startswith("calidad:")}
    n = len(canales)
    i0 = est.get("siguiente_canal", 0) % n
    # REGLA DEL USUARIO (21/12): prioridad MEDIA a los canales que mejor funcionan, sin repetir seguido.
    # Reparto ponderado suave (peso 1-3) + un canal no vuelve hasta pasar SEPARACION videos de otros.
    # Los canales en rojo de la hoja están PROHIBIDOS siempre.
    w = pesos(pid)["pesos"]
    cred = est.get("credito") or {}
    ult = est.get("ultimos") or []
    sep = min(SEPARACION, max(1, n - 1))
    puntaje = lambda i: cred.get(canales[i]["nombre"], 0) + _peso(w, canales[i]["nombre"])
    base = [(i0 + k) % n for k in range(n)]                       # en empate: orden de la hoja
    orden = sorted(base, key=lambda i: -puntaje(i))
    orden = [i for i in orden if canales[i]["nombre"] not in ult[:sep]] + \
            [i for i in orden if canales[i]["nombre"] in ult[:sep]]   # los recientes solo si no hay otro
    for i in orden:
        c = canales[i]
        if prohibido(pid, c["nombre"], c.get("url")):
            continue
        for v in c.get("videos", []):
            if v["id"] in ya or v["id"] in excluir or v["id"] in malos:
                continue
            if v.get("dur") is not None and v["dur"] > MAX_SEG:
                continue
            if titulo_extranjero(v.get("titulo", "")):
                continue
            # el turno NO avanza aquí: solo cuando el video se publica (avanzar_turno)
            return {"id": v["id"], "canal": c["nombre"], "dur": v.get("dur"), "titulo": v.get("titulo", "")}
    return None
