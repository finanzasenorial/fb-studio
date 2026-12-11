"""Avisos por WhatsApp (WhatsApp Cloud API): fallas al instante y reporte diario a las 22:00.

Secreto WA_AVISOS (JSON): {"token": "...", "phone_id": "...", "destino": "52..."}.
Los mensajes que inicia un negocio deben usar una plantilla aprobada por Meta:
  fbstudio_aviso (es_MX, utilidad): "FB Studio · {{1}}\n\n{{2}}\n\nAviso automático de tu sistema de publicación."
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


def reporte_si_toca(hora=22):
    """Manda el reporte del día una sola vez, en el primer turno a partir de las 22:00."""
    if ahora().hour < hora:
        return
    env = leer_json(ENVIADOS, {})
    if env.get("reporte") == hoy_str():
        return
    d = leer_json(ESTADO / "hoy.json", {})
    nombres = {p["id"]: p.get("nombre", p["id"]) for p in leer_json(ESTADO.parent / "config" / "paginas.json", [])}
    lineas = []
    for pid, p in (d.get("paginas") or {}).items() if d.get("fecha") == hoy_str() else []:
        lineas.append(f"{nombres.get(pid, pid)}: {p.get('reels', 0)} reels, {p.get('historias', 0)} historias, "
                      f"{p.get('posts', 0)} imágenes de {p.get('meta', 10)}"
                      + (f"; {p['fallas']} fallas" if p.get("fallas") else ""))
    texto = " | ".join(lineas) if lineas else "Hoy no se publicó nada."
    if enviar(f"Reporte del {ahora().strftime('%d/%m')}", texto):
        env["reporte"] = hoy_str()
        escribir_json(ENVIADOS, env)
