"""Avisos por WhatsApp (WhatsApp Cloud API): fallas al instante y reporte diario a las 22:00.

Secreto WA_AVISOS (JSON): {"token": "...", "phone_id": "...", "destino": "52..."}.
Los mensajes que inicia un negocio deben usar una plantilla aprobada por Meta:
  fbstudio_aviso (es_MX, marketing): "FB Studio: {{1}}\n\n{{2}}\n\nAviso automático de tu sistema de publicación."
Si la plantilla aún no está aprobada, se manda texto libre (solo llega si escribiste al número en las últimas 24 h).
"""
import json
import os
import re

import requests

from .util import ESTADO, ahora, escribir_json, hoy_str, leer_json

VER = os.environ.get("GRAPH_VER", "v24.0")
PLANTILLA = "fbstudio_aviso"
ENVIADOS = ESTADO / "avisos_enviados.json"


def _conf():
    try:
        c = json.loads(os.environ.get("WA_AVISOS", "").strip().lstrip("﻿") or "{}")
    except Exception:
        return None
    if os.environ.get("GITHUB_ACTIONS") and c.get("token"):
        print(f"::add-mask::{c['token']}", flush=True)
    return c if c.get("token") and c.get("phone_id") and c.get("destino") else None


def _limpio(t, n):
    # las variables de plantilla no aceptan saltos de línea, tabs ni más de 4 espacios seguidos
    t = re.sub(r"[\r\n\t]+", " · ", str(t))
    t = re.sub(r" {4,}", "   ", t)
    return re.sub(r"EAA[A-Za-z0-9]{20,}", "[clave oculta]", t)[:n]


def enviar(titulo, texto):
    """Devuelve True si Meta aceptó el mensaje. Nunca lanza excepciones (un aviso no debe tumbar el turno)."""
    c = _conf()
    if not c:
        return False
    url = f"https://graph.facebook.com/{VER}/{c['phone_id']}/messages"
    h = {"Authorization": f"Bearer {c['token']}"}
    cuerpo = {"messaging_product": "whatsapp", "to": c["destino"], "type": "template",
              "template": {"name": PLANTILLA, "language": {"code": "es_MX"},
                           "components": [{"type": "body", "parameters": [
                               {"type": "text", "text": _limpio(titulo, 60)},
                               {"type": "text", "text": _limpio(texto, 900)}]}]}}
    try:
        r = requests.post(url, json=cuerpo, headers=h, timeout=60)
        if r.ok:
            return True
        libre = {"messaging_product": "whatsapp", "to": c["destino"], "type": "text",
                 "text": {"body": f"FB Studio · {titulo}\n\n{texto}"[:4000]}}
        r2 = requests.post(url, json=libre, headers=h, timeout=60)
        if not r2.ok:
            print(f"! aviso de WhatsApp no enviado: {_limpio(r.text, 300)}", flush=True)
        return r2.ok
    except Exception as e:
        print(f"! aviso de WhatsApp no enviado: {_limpio(e, 200)}", flush=True)
        return False


def falla(pagina, mensaje):
    """Aviso instantáneo de una falla (sin repetir el mismo mensaje más de una vez por día)."""
    env = leer_json(ENVIADOS, {})
    clave = f"{hoy_str()}|{pagina}|{mensaje[:80]}"
    if clave in env.get("fallas", []):
        return
    if enviar(f"Falla en {pagina}", f"{ahora().strftime('%H:%M')} — {mensaje}"):
        env.setdefault("fallas", []).append(clave)
        env["fallas"] = env["fallas"][-100:]
        escribir_json(ENVIADOS, env)


def _n(x):
    return "?" if x is None else f"{x:,}".replace(",", ",")


def reporte_si_toca(hora=22, paginas=None, toks=None):
    """Reporte del día, una sola vez, en el primer turno a partir de las 22:00. Por cada página activa:
    videos publicados hoy, seguidores (y cambio vs. ayer), vistas de los reels de hoy y vistas totales."""
    if ahora().hour < hora:
        return
    env = leer_json(ENVIADOS, {})
    if env.get("reporte") == hoy_str() or not _conf():
        return
    from . import publicar
    paginas = paginas if paginas is not None else leer_json(ESTADO.parent / "config" / "paginas.json", [])
    toks = toks or {}
    seg_prev = env.get("seguidores", {})
    partes = []
    for pg in paginas:
        if not pg.get("activo", True) or hoy_str() < pg.get("desde", ""):
            continue
        pid = pg["id"]
        tok = toks.get(pid) or {}
        pubs = leer_json(ESTADO / pid / "publicaciones.json", [])
        hoy = [p for p in pubs if p.get("hora", "").startswith(hoy_str())]
        reels_hoy = [p for p in hoy if p.get("reel")]
        seg = vistas_hoy = vistas_tot = None
        if tok.get("token"):
            seg = publicar.seguidores(tok["page_id"], tok["token"])
            vistas_tot, vistas_hoy = 0, 0
            for p in [p for p in pubs if p.get("reel")][-500:]:
                v = publicar.vistas_video(p["reel"], tok["token"]) or 0
                p["vistas"] = v
                vistas_tot += v
                if p in reels_hoy:
                    vistas_hoy += v
            escribir_json(ESTADO / pid / "publicaciones.json", pubs)
        cambio = ""
        if seg is not None and isinstance(seg_prev.get(pid), int):
            d = seg - seg_prev[pid]
            cambio = f" ({'+' if d >= 0 else ''}{d} hoy)"
        if seg is not None:
            seg_prev[pid] = seg
        fallas = sum(len(p.get("errores") or []) for p in hoy)
        partes.append(f"{pg.get('nombre', pid)}: {len(reels_hoy)} de {pg.get('meta', 10)} videos publicados; "
                      f"seguidores {_n(seg)}{cambio}; vistas de los reels de hoy {_n(vistas_hoy)}; "
                      f"vistas totales {_n(vistas_tot)}" + (f"; {fallas} fallas" if fallas else ""))
    texto = " | ".join(partes) if partes else "Hoy no hubo páginas activas."
    if enviar(f"Reporte del {ahora().strftime('%d/%m')}", texto):
        env["reporte"] = hoy_str()
        env["seguidores"] = seg_prev
        escribir_json(ENVIADOS, env)
