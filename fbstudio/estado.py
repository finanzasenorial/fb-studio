"""Estado del día para la app (estado/hoy.json), actividad y alertas (avisos por WhatsApp)."""
import functools

from .util import CANDADO, ESTADO, ahora, escribir_json, hoy_str, leer_json

HOY = ESTADO / "hoy.json"
ALERTAS = ESTADO / "alertas.json"


def _candado(f):
    @functools.wraps(f)
    def g(*a, **k):
        with CANDADO:
            return f(*a, **k)
    return g


def _hoy():
    d = leer_json(HOY, {})
    if d.get("fecha") != hoy_str():
        d = {"fecha": hoy_str(), "paginas": {}}
    return d


def pagina(d, pid, meta=10):
    p = d["paginas"].setdefault(pid, {"meta": meta, "videos": 0, "imagenes": 0, "reels": 0, "historias": 0,
                                      "posts": 0, "estado": "En espera", "proximo": None, "actividad": [],
                                      "fallas": 0})
    p["meta"] = meta
    return p


@_candado
def actividad(pid, tipo, texto, meta=10):
    d = _hoy()
    p = pagina(d, pid, meta)
    p["actividad"].insert(0, {"tipo": tipo, "texto": texto, "hora": "Hoy " + ahora().strftime("%H:%M")})
    del p["actividad"][30:]
    escribir_json(HOY, d)


@_candado
def sumar(pid, campo, n=1, meta=10):
    d = _hoy()
    p = pagina(d, pid, meta)
    p[campo] = p.get(campo, 0) + n
    escribir_json(HOY, d)


@_candado
def poner(pid, meta=10, **kw):
    d = _hoy()
    p = pagina(d, pid, meta)
    p.update(kw)
    escribir_json(HOY, d)


@_candado
def alerta(pid, mensaje):
    a = leer_json(ALERTAS, [])
    a.insert(0, {"fecha": ahora().isoformat(timespec="seconds"), "pagina": pid, "mensaje": mensaje[:500]})
    del a[200:]
    escribir_json(ALERTAS, a)
    d = _hoy()
    p = pagina(d, pid)
    p["fallas"] = p.get("fallas", 0) + 1
    escribir_json(HOY, d)
    actividad(pid, "error", mensaje[:120])
    from . import avisos
    avisos.falla(pid, mensaje)


@_candado
def archivar_dia():
    """Guarda el resumen del día en estado/historial/<fecha>.json (para el reporte de la noche)."""
    d = leer_json(HOY, {})
    if d.get("fecha"):
        escribir_json(ESTADO / "historial" / f"{d['fecha']}.json", d)
