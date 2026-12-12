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
    canales, vistos = [], set()
    for row in ws.iter_rows():
        for c in row:
            v = c.value if isinstance(c.value, str) else ""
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
    return canales


def videos_de_canal(url: str, cookies=None):
    """IDs y duración de los videos del canal, del más nuevo al más viejo."""
    cmd = [sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J", "--no-warnings", "--playlist-end", "60",
           "--extractor-args", "youtube:lang=es"]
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


def avanzar_turno(pagina: dict, canal: str):
    """Pasa el turno al canal que sigue del que se acaba de publicar. Si un canal falla, conserva su turno."""
    canales = leer_json(ESTADO / pagina["id"] / "catalogo.json", {}).get("canales") or []
    nombres = [c["nombre"] for c in canales]
    if canal in nombres:
        escribir_json(ESTADO / pagina["id"] / "rotacion.json",
                      {"siguiente_canal": (nombres.index(canal) + 1) % len(nombres)})


def siguiente(pagina: dict, cookies=None, excluir=()):
    """Devuelve {'id','canal','dur'} o None si no queda ninguno válido."""
    cat = catalogo(pagina, cookies)
    canales = cat["canales"]
    if not canales:
        return None
    est_p = ESTADO / pagina["id"] / "rotacion.json"
    est = leer_json(est_p, {"siguiente_canal": 0})
    ya = usados(pagina["id"])
    n = len(canales)
    i0 = est.get("siguiente_canal", 0) % n
    orden = [(i0 + k) % n for k in range(n)]
    from .analitica import pesos_canal
    pw = pesos_canal(pagina["id"])
    if pw:   # con datos: primero los canales que mejor funcionan (los nuevos cuentan como prometedores)
        pesos, media = pw
        import random
        orden.sort(key=lambda i: pesos.get(canales[i]["nombre"], media * 1.5) * random.uniform(0.85, 1.15),
                   reverse=True)
    for i in orden:
        c = canales[i]
        for v in c.get("videos", []):
            if v["id"] in ya or v["id"] in excluir:
                continue
            if v.get("dur") is not None and v["dur"] > MAX_SEG:
                continue
            # el turno NO avanza aquí: solo cuando el video se publica (avanzar_turno)
            return {"id": v["id"], "canal": c["nombre"], "dur": v.get("dur"), "titulo": v.get("titulo", "")}
    return None
