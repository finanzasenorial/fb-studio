"""Avisos por WhatsApp (WhatsApp Cloud API): fallas al instante y reporte diario a las 22:00.

Secreto WA_AVISOS (JSON): {"token": "...", "phone_id": "...", "destino": "52..."}.
Los mensajes que inicia un negocio deben usar una plantilla aprobada por Meta:
  fbstudio_aviso (es_MX, marketing): "FB Studio: {{1}}\n\n{{2}}\n\nAviso automático de tu sistema de publicación."
Si la plantilla aún no está aprobada, se manda texto libre (solo llega si escribiste al número en las últimas 24 h).
"""
import json
from datetime import timedelta
import os
import re

import requests

from .util import CANDADO, ESTADO, ahora, enmascarar, escribir_json, hoy_str, leer_json

VER = os.environ.get("GRAPH_VER", "v24.0")
PLANTILLA = "fbstudio_aviso"
ENVIADOS = ESTADO / "avisos_enviados.json"


def _conf():
    try:
        c = json.loads(os.environ.get("WA_AVISOS", "").strip().lstrip("﻿") or "{}")
    except Exception:
        return None
    if os.environ.get("GITHUB_ACTIONS") and c.get("token"):
        enmascarar(c['token'])
    return c if c.get("token") and c.get("phone_id") and c.get("destino") else None


def _limpio(t, n):
    # las variables de plantilla no aceptan saltos de línea, tabs ni más de 4 espacios seguidos
    t = re.sub(r"[\r\n\t]+", " · ", str(t))
    t = re.sub(r" {4,}", "   ", t)
    return re.sub(r"EAA[A-Za-z0-9]{20,}", "[clave oculta]", t)[:n]


FALLAS_TURNO = []   # errores reales de este turno (si hay, la corrida termina en rojo y GitHub manda correo)


def enviar(titulo, texto, tipo=None):
    """Manda el aviso a Telegram (grupo); si falla, por WhatsApp o GitHub. Además lo deja en el conector
    de Muse (tipo: falla / reporte / publicacion / aviso), que avisa por WhatsApp de las fallas. Nunca lanza excepciones."""
    tipo = tipo or ("falla" if titulo.startswith("Falla") else "reporte" if titulo.startswith("Reporte") else "aviso")
    muse(tipo, titulo, texto)
    return _telegram(titulo, texto) or _whatsapp(titulo, texto) or _github(titulo, texto)


def muse(tipo, titulo="", texto="", datos=None):
    """Conector de Muse (Cloudflare): secreto MUSE_ENTRADA = dirección completa de entrada (con su clave)."""
    url = os.environ.get("MUSE_ENTRADA", "").strip()
    if not url:
        return False
    if os.environ.get("GITHUB_ACTIONS"):
        enmascarar(url)
    cuerpo = {"tipo": tipo, "origen": "GitHub"}
    cuerpo.update({"datos": datos} if tipo == "hoy" else
                  {"titulo": titulo, "texto": texto, "fecha": ahora().isoformat(timespec="seconds")})
    try:
        return requests.post(url, json=cuerpo, timeout=20, headers={"User-Agent": "fbstudio-github/1.0"}).ok
    except Exception:
        print("! aviso a Muse no enviado", flush=True)
        return False


def _telegram(titulo, texto):
    """Secreto TG_AVISOS (JSON): {"token": "<bot token>", "chat_id": "<tu chat>"}."""
    try:
        c = json.loads(os.environ.get("TG_AVISOS", "").strip().lstrip("\ufeff") or "{}")
    except Exception:
        return False
    if not (c.get("token") and c.get("chat_id")):
        return False
    if os.environ.get("GITHUB_ACTIONS"):
        enmascarar(c["token"])
    # Grupo de avisos: lo detecta Oracle cuando agregan al bot a un grupo (estado/telegram_grupo.json).
    # Si el grupo falla, se manda al chat privado de siempre.
    grupo = leer_json(ESTADO / "telegram_grupo.json", {}).get("chat_id")
    for destino in ([grupo] if grupo else []) + [c["chat_id"]]:
        try:
            r = requests.post(f"https://api.telegram.org/bot{c['token']}/sendMessage", timeout=60,
                              json={"chat_id": destino, "text": f"FB Studio · {titulo}\n\n{texto}"[:4000]})
            if r.ok:
                return True
            print(f"! aviso de Telegram no enviado ({r.status_code})", flush=True)
        except Exception:
            print("! aviso de Telegram no enviado (sin conexión)", flush=True)
    return False


def _github(titulo, texto):
    tok, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not tok or not repo:
        return False
    dueno = os.environ.get("GITHUB_REPOSITORY_OWNER", "")
    try:
        r = requests.post(f"https://api.github.com/repos/{repo}/issues", timeout=60,
                          headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"},
                          json={"title": _limpio(f"FB Studio · {titulo} ({ahora().strftime('%d/%m %H:%M')})", 200),
                                "body": _limpio(texto, 6000).replace(" · ", "\n") + (f"\n\n@{dueno}" if dueno else "")})
        if not r.ok:
            print(f"! aviso por GitHub no enviado: {_limpio(r.text, 300)}", flush=True)
        return r.ok
    except Exception as e:
        print(f"! aviso por GitHub no enviado: {_limpio(e, 200)}", flush=True)
        return False


def _whatsapp(titulo, texto):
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
    FALLAS_TURNO.append(mensaje)
    with CANDADO:
        env = leer_json(ENVIADOS, {})
        clave = f"{hoy_str()}|{pagina}|{mensaje[:80]}"
        if clave in env.get("fallas", []):
            return
        if enviar(f"Falla en {pagina}", f"{ahora().strftime('%H:%M')} — {mensaje}"):
            env.setdefault("fallas", []).append(clave)
            env["fallas"] = env["fallas"][-100:]
            escribir_json(ENVIADOS, env)


def _estado_sistema():
    """Una línea con el estado de las cuentas de YouTube de Oracle para el reporte diario."""
    e = leer_json(ESTADO / "yt_cookies_estado.json", {})
    if not e:
        return ""
    if not e.get("ok"):
        return "\n\n❌ Oracle: ninguna cuenta de YouTube tiene sesión"
    t = "" if e.get("cuenta", "principal") == "principal" else f"\n🔁 Descargando con la cuenta de {e['cuenta']}"
    if "respaldo_listo" in e:
        t += ("\n🟢 Cuenta de Google de respaldo: lista" if e["respaldo_listo"]
              else "\n🔴 Sin cuenta de Google de respaldo disponible: crea otra")
    return "\n" + t if t else ""


def _n(x):
    return "?" if x is None else f"{x:,}".replace(",", ",")


def toca_reporte(hora=22):
    return ahora().hour >= hora and leer_json(ENVIADOS, {}).get("reporte") != hoy_str()


def reporte_si_toca(hora=22, paginas=None, toks=None):
    """Reporte del día, una sola vez, en el primer turno a partir de las 22:00. Por cada página activa:
    videos publicados hoy, seguidores (y cambio vs. ayer), vistas de los reels de hoy y vistas totales."""
    if ahora().hour < hora:
        return
    env = leer_json(ENVIADOS, {})
    if env.get("reporte") == hoy_str():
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
        hace7 = (ahora() - timedelta(days=7)).isoformat()
        retirados = [p for p in pubs if (p.get("retirado") or {}).get("detectado", "") >= hace7]
        nuevos = [p for p in retirados if p["retirado"]["detectado"].startswith(hoy_str())]
        if retirados:
            txt_ret = (f"\n🚫 Reels quitados o bloqueados por Facebook (7 días): {len(retirados)}"
                       + (f", {len(nuevos)} nuevo(s) hoy" if nuevos else "") + "".join(
                           f"\n   • {p['hora'][8:10]}/{p['hora'][5:7]} {p.get('canal', '?')}: {p['retirado']['estado']}"
                           for p in retirados[-5:]))
        else:
            txt_ret = "\n🛡️ Ningún reel quitado ni bloqueado por Facebook (7 días)"
        completos = sum(1 for p in hoy if p.get("post") and p.get("reel") and p.get("historia"))
        partes.append((pg.get("nombre", pid),
                       f"📊 Videos publicados: {len(reels_hoy)} de {pg.get('meta', 10)}"
                       f" ({completos} completos con imagen, reel e historia)\n"
                       f"👥 Seguidores: {_n(seg)}{cambio}\n"
                       f"▶️ Vistas de los reels de hoy: {_n(vistas_hoy)}\n"
                       f"📈 Vistas totales: {_n(vistas_tot)}"
                       + (f"\n⚠️ Fallas: {fallas}" if fallas else "\n✅ Sin fallas") + txt_ret))
    if not partes:
        partes = [("FB Studio", "Hoy no hubo páginas activas.")]
    partes[-1] = (partes[-1][0], partes[-1][1] + _estado_sistema())
    enviados = [enviar(f"Reporte del {ahora().strftime('%d/%m')} · {nom}", txt) for nom, txt in partes]
    if any(enviados):
        env["reporte"] = hoy_str()
        env["seguidores"] = seg_prev
        escribir_json(ENVIADOS, env)
