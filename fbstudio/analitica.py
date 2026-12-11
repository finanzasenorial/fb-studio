"""Análisis de lo publicado: qué funciona mejor, para hacer cada vez más de eso.

Una vez al día (tareas del día):
- mide cada publicación a las 24 h, 3 días y 7 días: vistas, tiempo visto, vistas completas, alcance,
  reacciones, comentarios y compartidos;
- guarda una foto diaria de la audiencia de la página (seguidores y lo que Facebook entregue);
- arma estado/<página>/analisis.md (legible) y analisis.json con rankings por canal de origen,
  hora, día de la semana y duración, más los mejores y peores videos.

pesos_canal() lo usa elegir.py para sacar más videos de los canales que mejor funcionan
(sin dejar de probar los demás).
"""
import math
from datetime import datetime

import requests

from .util import ESTADO, ahora, escribir_json, hoy_str, leer_json

G = "https://graph.facebook.com/v24.0"
CORTES = {"h24": 24, "d3": 72, "d7": 168}
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
METRICAS_VIDEO = ["total_video_views", "total_video_views_unique", "total_video_complete_views",
                  "total_video_avg_time_watched", "total_video_impressions_unique",
                  "fb_reels_total_plays", "blue_reels_play_count", "post_video_avg_time_watched"]
METRICAS_PAGINA = ["page_follows", "page_daily_follows_unique", "page_daily_unfollows_unique",
                   "page_impressions_unique", "page_post_engagements", "page_video_views",
                   "page_views_total"]


def _get(ruta, token, **params):
    try:
        r = requests.get(f"{G}/{ruta}", params={**params, "access_token": token}, timeout=60)
        return r.json() if r.ok else None
    except Exception:
        return None


def _insights_video(vid, token):
    out = {}
    for m in METRICAS_VIDEO:                     # de una en una: si una no existe, no tumba las demás
        j = _get(f"{vid}/video_insights", token, metric=m)
        for d in (j or {}).get("data", []):
            v = (d.get("values") or [{}])[0].get("value")
            if isinstance(v, (int, float)):
                out[m] = v
    vistas = max([out.get(k, 0) for k in ("total_video_views", "fb_reels_total_plays", "blue_reels_play_count")]
                 or [0])
    out["vistas"] = int(vistas)
    return out


def _interacciones(obj_id, token):
    j = _get(obj_id, token, fields="reactions.summary(total_count),comments.summary(total_count),shares")
    if not j:
        return {}
    return {"reacciones": j.get("reactions", {}).get("summary", {}).get("total_count", 0),
            "comentarios": j.get("comments", {}).get("summary", {}).get("total_count", 0),
            "compartidos": (j.get("shares") or {}).get("count", 0)}


def puntos(m):
    """Una sola cifra para comparar: vistas + interacciones pesadas."""
    if not m:
        return 0.0
    return (m.get("vistas", 0) + 20 * m.get("reacciones", 0) + 40 * m.get("comentarios", 0)
            + 80 * m.get("compartidos", 0)
            + 2 * (m.get("total_video_avg_time_watched") or m.get("post_video_avg_time_watched") or 0) / 1000)


def medir(pid, tok):
    """Mide lo que toque (24 h / 3 d / 7 d). Devuelve las publicaciones recién medidas a 24 h."""
    if not tok:
        return []
    p_pubs = ESTADO / pid / "publicaciones.json"
    pubs = leer_json(p_pubs, [])
    nuevas_24 = []
    now = ahora()
    for p in pubs:
        edad = (now - datetime.fromisoformat(p["hora"])).total_seconds() / 3600
        med = p.setdefault("metricas", {})
        for corte, horas in CORTES.items():
            if corte in med or edad < horas:
                continue
            m = {"edad_h": round(edad)}
            if p.get("reel"):
                m.update(_insights_video(p["reel"], tok["token"]))
                m.update({f"reel_{k}": v for k, v in _interacciones(p["reel"], tok["token"]).items()})
            if p.get("post"):
                m.update(_interacciones(p["post"], tok["token"]))
            m["reacciones"] = m.get("reacciones", 0) + m.pop("reel_reacciones", 0)
            m["comentarios"] = m.get("comentarios", 0) + m.pop("reel_comentarios", 0)
            m["compartidos"] = m.get("compartidos", 0) + m.pop("reel_compartidos", 0)
            m["puntos"] = round(puntos(m), 1)
            med[corte] = m
            if corte == "h24":
                nuevas_24.append(p)
    escribir_json(p_pubs, pubs)
    return nuevas_24


def audiencia(pid, tok):
    """Foto diaria de la página."""
    if not tok:
        return
    p = ESTADO / pid / "audiencia.json"
    a = leer_json(p, {})
    if hoy_str() in a:
        return
    foto = {}
    j = _get(tok["page_id"], tok["token"], fields="followers_count,fan_count")
    if j:
        foto["seguidores"] = j.get("followers_count") or j.get("fan_count")
    for m in METRICAS_PAGINA:
        j = _get(f"{tok['page_id']}/insights", tok["token"], metric=m, period="day")
        for d in (j or {}).get("data", []):
            vals = d.get("values") or []
            if vals:
                foto[m] = vals[-1].get("value")
    a[hoy_str()] = foto
    escribir_json(p, a)


def _final(p):
    med = p.get("metricas") or {}
    for c in ("d7", "d3", "h24"):
        if c in med:
            return med[c]
    return None


def _grupo(pubs, clave):
    g = {}
    for p in pubs:
        m = _final(p)
        if not m:
            continue
        k = clave(p)
        if k is None:
            continue
        x = g.setdefault(k, {"n": 0, "puntos": 0.0, "vistas": 0})
        x["n"] += 1
        x["puntos"] += m.get("puntos", 0)
        x["vistas"] += m.get("vistas", 0)
    for x in g.values():
        x["prom_puntos"] = round(x["puntos"] / x["n"], 1)
        x["prom_vistas"] = round(x["vistas"] / x["n"])
    return dict(sorted(g.items(), key=lambda kv: kv[1]["prom_puntos"], reverse=True))


def _durac(p):
    d = p.get("dur_final")
    if not d:
        return None
    for lim, nombre in ((180, "menos de 3 min"), (600, "3-10 min"), (1200, "10-20 min"), (1800, "20-30 min")):
        if d < lim:
            return nombre
    return "más de 30 min"


def resumen(pid, nombre=""):
    pubs = leer_json(ESTADO / pid / "publicaciones.json", [])
    medidas = [p for p in pubs if _final(p)]
    hora = lambda p: datetime.fromisoformat(p["hora"]).strftime("%H:00")
    dia = lambda p: DIAS[datetime.fromisoformat(p["hora"]).weekday()]
    r = {"actualizado": ahora().isoformat(timespec="minutes"), "publicaciones": len(pubs), "medidas": len(medidas),
         "por_canal": _grupo(medidas, lambda p: p.get("canal")),
         "por_hora": _grupo(medidas, hora), "por_dia": _grupo(medidas, dia),
         "por_duracion": _grupo(medidas, _durac)}
    orden = sorted(medidas, key=lambda p: _final(p).get("puntos", 0), reverse=True)
    fila = lambda p: {"titulo": p.get("titulo"), "canal": p.get("canal"), "hora": p["hora"][:16],
                      "video_yt": p.get("video"), "reel": p.get("reel"), **{k: _final(p).get(k) for k in (
                          "vistas", "reacciones", "comentarios", "compartidos", "puntos")}}
    r["mejores"] = [fila(p) for p in orden[:10]]
    r["peores"] = [fila(p) for p in orden[-5:]][::-1] if len(orden) > 10 else []
    aud = leer_json(ESTADO / pid / "audiencia.json", {})
    r["audiencia"] = dict(list(aud.items())[-30:])
    escribir_json(ESTADO / pid / "analisis.json", r)

    def tabla(titulo, g):
        if not g:
            return f"## {titulo}\n\nAún sin datos.\n"
        s = f"## {titulo}\n\n| | Videos | Vistas promedio | Puntos promedio |\n|---|---|---|---|\n"
        return s + "".join(f"| {k} | {v['n']} | {v['prom_vistas']:,} | {v['prom_puntos']:,} |\n" for k, v in g.items())

    md = [f"# Análisis de {nombre or pid}\n",
          f"Actualizado: {r['actualizado']} · {len(pubs)} publicaciones, {len(medidas)} ya medidas.\n",
          "Puntos = vistas + 20×reacciones + 40×comentarios + 80×compartidos (+ tiempo visto).\n",
          tabla("Por canal de origen", r["por_canal"]), tabla("Por hora de publicación", r["por_hora"]),
          tabla("Por día de la semana", r["por_dia"]), tabla("Por duración del video", r["por_duracion"]),
          "## Mejores videos\n\n" + ("".join(
              f"{i}. {x['titulo']} — {x['canal']} — {x['vistas']} vistas, {x['puntos']} puntos ({x['hora']})\n"
              for i, x in enumerate(r["mejores"], 1)) or "Aún sin datos.\n")]
    if aud:
        ult = list(aud.items())[-14:]
        md.append("## Audiencia (últimos días)\n\n| Fecha | Seguidores |\n|---|---|\n"
                  + "".join(f"| {f} | {v.get('seguidores', '?')} |\n" for f, v in ult))
    (ESTADO / pid / "analisis.md").write_text("\n".join(md), encoding="utf-8")
    return r


def pesos_canal(pid):
    """Orden de canales por desempeño + exploración. None si aún hay pocos datos (se rota parejo)."""
    a = leer_json(ESTADO / pid / "analisis.json", {})
    g = a.get("por_canal") or {}
    total = sum(v["n"] for v in g.values())
    if total < 20:
        return None
    media = sum(v["prom_puntos"] for v in g.values()) / len(g)
    return {c: v["prom_puntos"] + media * 0.5 * math.sqrt(math.log(total + 1) / (v["n"] + 1))
            for c, v in g.items()}, media
