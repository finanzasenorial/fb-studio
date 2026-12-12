"""Plan de horarios del día y aprendizaje de los mejores horarios.

- 10 publicaciones al día, separadas al menos 40 minutos, entre 9:00 y 23:00.
- Los primeros días: una por hora de 9:00 a 18:00.
- Con datos: cada horario candidato (cada 20 min) recibe una puntuación según el promedio de
  interacciones de lo publicado en esa franja + un bono de exploración (para seguir probando
  horarios poco usados). Se eligen los mejores respetando la separación mínima.
"""
import math
from datetime import datetime, timedelta

from .util import ESTADO, ZONA, escribir_json, leer_json

_P = leer_json(ESTADO.parent / "config" / "predeterminados.json", {})
_min = lambda s: int(s.split(":")[0]) * 60 + int(s.split(":")[1])
INICIO, FIN = _min(_P.get("inicio", "09:00")), _min(_P.get("fin", "23:00"))   # minutos del día
SEP_MIN = _P.get("separacion_minima_min", 40)
PASO = 20
DIAS_INICIALES = _P.get("dias_horario_fijo", 3)


def _franja(minuto: int) -> int:
    return minuto // 60          # se aprende por hora


def _ocupados(pagina_id: str, fecha: str):
    """Minutos ya tomados ese día por las OTRAS páginas (para no preparar dos videos a la misma hora)."""
    out = []
    for d in ESTADO.iterdir() if ESTADO.exists() else []:
        if d.is_dir() and d.name != pagina_id and (d / "planes" / f"{fecha}.json").exists():
            for sl in leer_json(d / "planes" / f"{fecha}.json", {}).get("slots", []):
                h = datetime.fromisoformat(sl["hora"])
                out.append(h.hour * 60 + h.minute)
    return out


def plan_del_dia(pagina_id: str, fecha: str, cantidad: int = 10, desfase: int = 0):
    """desfase: minutos que se recorre esta página respecto a las demás (p. ej. 30 para la página 2)."""
    p = ESTADO / pagina_id / "planes" / f"{fecha}.json"
    plan = leer_json(p)
    if plan:
        return plan
    ocup = _ocupados(pagina_id, fecha)
    hist = leer_json(ESTADO / pagina_id / "aprendizaje.json", {"franjas": {}, "dias": 0})
    fr = hist.get("franjas", {})
    if hist.get("dias", 0) < DIAS_INICIALES or not fr:
        minutos = [INICIO + desfase + 60 * i for i in range(cantidad)]
    else:
        total = sum(v["n"] for v in fr.values()) or 1
        medias = [v["suma"] / v["n"] for v in fr.values() if v["n"]]
        media_global = sum(medias) / len(medias) if medias else 1.0
        def score(m):
            v = fr.get(str(_franja(m)), {"n": 0, "suma": 0})
            mean = v["suma"] / v["n"] if v["n"] else media_global
            bonus = media_global * 0.6 * math.sqrt(math.log(total + 1) / (v["n"] + 1))
            return mean + bonus
        cands = sorted(range(INICIO + desfase % PASO, FIN + 1, PASO), key=score, reverse=True)
        minutos = []
        for m in cands:
            if all(abs(m - x) >= SEP_MIN for x in minutos) and all(abs(m - x) >= 20 for x in ocup):
                minutos.append(m)
            if len(minutos) == cantidad:
                break
        minutos.sort()
    base = datetime.strptime(fecha, "%Y-%m-%d").replace(tzinfo=ZONA)
    plan = {"fecha": fecha, "slots": [
        {"hora": (base + timedelta(minutes=m)).isoformat(), "estado": "pendiente"} for m in minutos]}
    escribir_json(p, plan)
    return plan


def guardar_plan(pagina_id: str, plan: dict):
    escribir_json(ESTADO / pagina_id / "planes" / f"{plan['fecha']}.json", plan)


def registrar_resultado(pagina_id: str, hora_iso: str, puntos: float):
    p = ESTADO / pagina_id / "aprendizaje.json"
    hist = leer_json(p, {"franjas": {}, "dias": 0})
    t = datetime.fromisoformat(hora_iso)
    k = str(_franja(t.hour * 60 + t.minute))
    v = hist["franjas"].setdefault(k, {"n": 0, "suma": 0.0})
    v["n"] += 1
    v["suma"] += float(puntos)
    escribir_json(p, hist)


def contar_dia(pagina_id: str):
    p = ESTADO / pagina_id / "aprendizaje.json"
    hist = leer_json(p, {"franjas": {}, "dias": 0})
    hist["dias"] = hist.get("dias", 0) + 1
    escribir_json(p, hist)
