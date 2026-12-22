"""FB Studio en la nube: lo ejecuta GitHub cada 30 minutos.

En cada corrida, por cada página activa:
1. Arma (una vez al día) el plan de horarios y el catálogo de videos; mide lo publicado ayer.
2. Si hay una publicación programada en los próximos 50 minutos: elige el video, lo descarga,
   lo edita (intro, CTA, plantilla), espera a la hora y publica imagen + reel, y sube el inicio del reel como historia.
"""
import argparse
import time as _t0
_INICIO = _t0.time()
import json
import os
import shutil
import sys
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from fbstudio import analitica, avisos, elegir, estado, horario, publicar
from fbstudio.descargar import ErrorDescarga, descargar
from fbstudio.procesar import ErrorCalidad, procesar
from fbstudio.util import CANDADO, CONFIG, ESTADO, TRABAJO, ahora, enmascarar, escribir_json, hoy_str, leer_json

_PRED = json.loads((Path(__file__).parent / "config" / "predeterminados.json").read_text(encoding="utf-8"))
VENTANA_ANTES = _PRED["pedir_video_min_antes"]            # se pide y prepara el video 30 min antes


def anticipacion(pid):
    """Minutos antes de la hora en que se empieza a trabajar: 2 × lo que suele tardar la preparación."""
    t = [x["min"] for x in leer_json(ESTADO / pid / "tiempos.json", [])][-_PRED.get("anticipacion_medidas", 10):]
    if not t:
        return VENTANA_ANTES
    t = sorted(t); med = t[len(t) // 2] if len(t) % 2 else (t[len(t) // 2 - 1] + t[len(t) // 2]) / 2
    return max(_PRED.get("anticipacion_minima_min", 20), round(med * _PRED.get("anticipacion_factor", 2)))


def medir_tiempo(pid, video_id):
    """Guarda cuánto tardó esta corrida desde que arrancó en GitHub hasta tener el video listo."""
    inicio = float(os.environ.get("FBS_INICIO") or _INICIO)
    mins = round((time.time() - inicio) / 60, 1)
    p = ESTADO / pid / "tiempos.json"
    t = leer_json(p, [])
    t.append({"fecha": ahora().isoformat(timespec="minutes"), "video": video_id, "min": mins})
    escribir_json(p, t[-60:])
    log(f"[{pid}] preparación: {mins} min (anticipación ahora: {anticipacion(pid)} min)")
SEP_TRAS_RETRASO = _PRED["separacion_tras_retraso_min"]   # tras un retraso, la siguiente 1 h después
FIN_DIA = (lambda h, m: h * 60 + m)(*map(int, _PRED["ultima_permitida"].split(":")))
INTENTOS = 3            # videos distintos a probar si uno falla


import re as _re


def log(*a):
    txt = " ".join(str(x) for x in a)
    txt = _re.sub(r"EAA[A-Za-z0-9]{20,}", "[clave oculta]", txt)   # nunca mostrar claves de Facebook
    print(time.strftime("%H:%M:%S"), txt, flush=True)


def cookies_file():
    txt = os.environ.get("YT_COOKIES", "")
    if not txt.strip():
        return None
    # normalizar: sin BOM, saltos de línea Unix, solo líneas de cookie válidas y cabecera Netscape
    lineas = []
    for l in txt.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        l = l.strip("﻿").rstrip()
        if l.startswith("#HttpOnly_") or (l and not l.startswith("#") and l.count("\t") >= 6):
            lineas.append(l)
    if not lineas:
        log("! YT_COOKIES no tiene cookies válidas")
        return None
    p = TRABAJO / "cookies.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# Netscape HTTP Cookie File\n" + "\n".join(lineas) + "\n", encoding="utf-8", newline="\n")
    log(f"cookies: {len(lineas)} líneas")
    return p


RED = __import__("threading").Lock()


def abrir_tunel():
    """Las consultas y descargas de YouTube salen por la IP de Oracle (la misma de la sesión de las cookies).
    Si el túnel no abre, se descarga directo como antes."""
    clave, hosts = os.environ.get("ORACLE_TUNEL_KEY", ""), oracle_hosts()
    if not (clave.strip() and hosts):
        return
    import atexit, socket, subprocess
    kf = TRABAJO / "oracle_tunel"
    kf.parent.mkdir(parents=True, exist_ok=True)
    kf.write_text(clave.replace("\r\n", "\n").strip() + "\n", encoding="utf-8", newline="\n")
    kf.chmod(0o600)
    for n, host in enumerate(hosts):
        p = subprocess.Popen(["ssh", "-i", str(kf), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
                              "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=30", "-o", "ConnectTimeout=20",
                              "-N", "-D", "127.0.0.1:1080", f"ubuntu@{host}"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        atexit.register(p.terminate)
        for _ in range(30):
            try:
                socket.create_connection(("127.0.0.1", 1080), timeout=1).close()
                os.environ["YT_PROXY"] = "socks5://127.0.0.1:1080"
                log("descargas: por la IP de Oracle" + (" (reserva)" if n else ""))
                return
            except OSError:
                if p.poll() is not None:
                    break
                time.sleep(1)
        p.terminate()
    log("! túnel a Oracle no abrió: descargas directas")


def oracle_host():
    """IP actual de Oracle: la que Oracle reporta en las notas (se actualiza sola) o la del secreto."""
    f = ESTADO / "oracle_ip.txt"
    ip = f.read_text(encoding="utf-8").strip() if f.exists() else ""
    return ip or os.environ.get("ORACLE_HOST", "").strip()


def oracle_hosts():
    """Oracle principal y, detrás, la computadora de reserva (reporta su IP en oracle_ip_2.txt)."""
    f = ESTADO / "oracle_ip_2.txt"
    reserva = f.read_text(encoding="utf-8").strip() if f.exists() else ""
    return [h for h in (oracle_host(), reserva) if h]


def revivir_oracle(reserva_ok=False):
    """Oracle no contesta: se enciende o reinicia sola por la API de Oracle (máximo una vez cada 30 min)."""
    from fbstudio import oracle
    marca = ESTADO / "oracle_revivir.json"
    ult = leer_json(marca, {}).get("t", 0)
    hecho = None
    if time.time() - ult > 1800:
        try:
            hecho = oracle.revivir()
        except Exception as e:
            log(f"! revivir Oracle: {e}")
        if hecho:
            escribir_json(marca, {"t": time.time(), "accion": hecho})
    extra = f" Ya {hecho} automáticamente; vuelve en unos minutos." if hecho else ""
    extra += (" Mientras, la computadora de reserva tomó el control y las publicaciones siguen normales." if reserva_ok
              else " Sigo con las últimas cookies mientras vuelve.")
    avisos.falla("oracle", "Oracle no respondía. Trabajando para reanudarlo:" + extra)


def cookies_nuevas(actuales):
    """Pide a Oracle cookies recién sacadas de Chrome justo antes de descargar.
    Si Oracle no responde, sigue con las que ya había."""
    clave, llave = os.environ.get("ORACLE_KEY", ""), os.environ.get("COOKIES_KEY", "")
    hosts = oracle_hosts()
    if not (clave.strip() and hosts and llave):
        return actuales
    import base64, subprocess
    kf = TRABAJO / "oracle_key"
    kf.parent.mkdir(parents=True, exist_ok=True)
    kf.write_text(clave.replace("\r\n", "\n").strip() + "\n", encoding="utf-8", newline="\n")
    kf.chmod(0o600)
    t0 = time.time()
    try:
        caido, sin_sesion, salida, desde = False, False, "", ""
        for n, host in enumerate(hosts):
            p = subprocess.run(["ssh", "-i", str(kf), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
                                "-o", "ConnectTimeout=20", f"ubuntu@{host}"],
                               capture_output=True, text=True, timeout=900)
            salida = p.stdout.strip()
            if p.returncode == 0 and salida and salida != "SIN_SESION":
                desde = " (reserva)" if n else ""
                break
            if n == 0:
                caido = p.returncode == 255     # no se pudo conectar: Oracle apagado o sin red
                sin_sesion = salida == "SIN_SESION"
            log(f"! cookies de Oracle{' (reserva)' if n else ''}: no se pudieron ({p.returncode} {salida[:40]})")
            salida = ""
        if caido:
            revivir_oracle(reserva_ok=bool(salida))
        if sin_sesion and not salida:
            avisos.falla("oracle", "Ninguna cuenta de YouTube en Oracle tiene sesión: hay que volver a iniciar sesión en la pantalla de Oracle")
        if not salida:
            log("! cookies nuevas de Oracle: no se pudieron; sigo con las anteriores")
            return actuales
        txt = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-pass", "env:COOKIES_KEY"],
                             input=base64.b64decode(salida), capture_output=True, timeout=60).stdout.decode("utf-8", "ignore")
        if not txt.strip():
            log("! cookies nuevas de Oracle: no se pudieron descifrar; sigo con las anteriores")
            return actuales
        os.environ["YT_COOKIES"] = txt
        log(f"cookies nuevas de Oracle{desde} ({round(time.time() - t0)} s)")
        return cookies_file() or actuales
    except Exception as e:
        log(f"! cookies nuevas de Oracle: {e}; sigo con las anteriores")
        return actuales
    finally:
        kf.unlink(missing_ok=True)


def claves_de_sistema(toks):
    """Con la clave del usuario del sistema (FB_SISTEMA, no caduca ni depende de la contraseña del dueño)
    se piden en cada corrida las claves frescas de cada página. Si falla, se usan las de FB_TOKENS."""
    sis = os.environ.get("FB_SISTEMA", "").strip()
    if not sis:
        return toks
    import requests
    if os.environ.get("GITHUB_ACTIONS"):
        enmascarar(sis)
    try:
        j = requests.get("https://graph.facebook.com/v24.0/me/accounts", timeout=60,
                         params={"fields": "id,name,access_token", "limit": 100, "access_token": sis}).json()
        if "error" in j:
            raise RuntimeError(j["error"].get("message", "error"))
        por_id = {p["id"]: p for p in j.get("data", [])}
    except Exception as e:
        avisos.falla("facebook", f"La clave de sistema de Facebook no funcionó ({str(e)[:120]}); uso la clave de respaldo")
        return toks
    nuevas = dict(toks)
    for pid, v in toks.items():
        p = por_id.get(str(v.get("page_id")))
        if p:
            nuevas[pid] = {**v, "token": p["access_token"], "nombre": p.get("name", v.get("nombre"))}
            if os.environ.get("GITHUB_ACTIONS"):
                enmascarar(p["access_token"])
        else:
            avisos.falla("facebook", f"La clave de sistema no tiene acceso a la página de {pid}; uso la clave de respaldo")
    # Páginas nuevas: basta con poner su page_id en config/paginas.json y asignarla al usuario del sistema
    for pg in leer_json(CONFIG / "paginas.json", []):
        pid, fid = pg.get("id"), str(pg.get("page_id", ""))
        if pid and fid and pid not in nuevas:
            p = por_id.get(fid)
            if p:
                nuevas[pid] = {"page_id": fid, "token": p["access_token"], "nombre": p.get("name", pg.get("nombre"))}
                if os.environ.get("GITHUB_ACTIONS"):
                    enmascarar(p["access_token"])
            elif pg.get("activo", True):
                avisos.falla("facebook", f"La página {pg.get('nombre', pid)} no está asignada al usuario del sistema de Facebook")
    return nuevas


def tokens():
    try:
        crudo = os.environ.get("FB_TOKENS", "").strip().lstrip("\ufeff")
        if not crudo and not os.environ.get("FB_SISTEMA", "").strip():
            log("! FB_TOKENS está vacío")
            return {}
        toks = json.loads(crudo) if crudo else {}
        for v in toks.values():
            if os.environ.get("GITHUB_ACTIONS") and v.get("token"):
                enmascarar(v['token'])
        toks = claves_de_sistema(toks)
        log(f"claves de Facebook: {', '.join(toks)}")
        return toks
    except Exception as e:
        log(f"! FB_TOKENS no se pudo leer ({type(e).__name__}, {len(crudo)} caracteres, empieza con {crudo[:1]!r})")
        return {}


def tareas_del_dia(pg, tok, cookies):
    pid = pg["id"]
    marca = ESTADO / pid / "dia.json"
    if leer_json(marca, {}).get("fecha") == hoy_str():
        return
    log(f"[{pid}] tareas del día")
    # medir lo publicado (24 h / 3 d / 7 d), foto de la audiencia y análisis de lo que mejor funciona
    try:
        for p in analitica.medir(pid, tok):
            horario.registrar_resultado(pid, p["hora"], p["metricas"]["h24"]["puntos"] / 100.0)
        analitica.audiencia(pid, tok)
        analitica.resumen(pid, pg.get("nombre", pid))
    except Exception as e:
        log(f"[{pid}] ! análisis: {e}")
    horario.contar_dia(pid)
    try:
        elegir.catalogo(pg, cookies, forzar=True)
    except Exception as e:
        estado.alerta(pid, f"No se pudo leer la hoja o los canales: {e}")
    escribir_json(marca, {"fecha": hoy_str()})


BLOQUEO = ("confirm you", "sign in", "not a bot", "inicia sesión", "iniciar sesión", "no eres un bot",
           "confirma que no", "cookies are no longer valid", "las cookies")


def es_bloqueo(msg):
    m = (msg or "").lower()
    return any(b in m for b in BLOQUEO)


def ficha(pid, datos):
    """Ficha de edición de cada video (publicado o descartado) en estado/<pagina>/edicion/<fecha>.jsonl,
    para analizar cómo se está editando."""
    p = ESTADO / pid / "edicion" / f"{hoy_str()}.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with CANDADO, p.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"registrado": ahora().isoformat(timespec="seconds"), **datos},
                           ensure_ascii=False, default=str) + "\n")


def preparar(pg, cookies):
    pid = pg["id"]
    excluir = set()
    ultimo = ""
    with RED:   # túnel y cookies: una página a la vez (el túnel es uno solo y Oracle las saca en fila)
        if not os.environ.get("YT_PROXY"):
            abrir_tunel()
        cookies = cookies_nuevas(cookies)   # cookies recién sacadas antes de cada descarga
    for intento in range(INTENTOS):
        if not excluir:
            elegir.revisar_rojos(pg)
        v = elegir.siguiente(pg, cookies, excluir)
        if not v:
            raise RuntimeError("No quedan videos válidos en los canales de la hoja")
        excluir.add(v["id"])
        log(f"[{pid}] video {v['id']} ({v['canal']})")
        estado.actividad(pid, "descarga", "Descarga iniciada", pg.get("meta", 10))
        t_desc = time.time()
        if intento:   # video de reemplazo: las cookies ya se usaron en la descarga anterior
            with RED:
                cookies = cookies_nuevas(cookies)
        try:
            try:
                d = descargar(v["id"], cookies)
            except ErrorDescarga as e1:
                if not es_bloqueo(str(e1)):
                    raise
                log(f"[{pid}] YouTube pidió iniciar sesión; se sacan cookies nuevas y se reintenta")
                time.sleep(30)
                with RED:
                    cookies = cookies_nuevas(cookies)
                d = descargar(v["id"], cookies)
        except ErrorDescarga as e:
            ficha(pid, {"video": v, "resultado": "descarga fallida", "error": str(e)[:300]})
            ultimo = str(e)
            log(f"[{pid}] falló la descarga: {e}")
            bloqueo = es_bloqueo(ultimo)
            elegir.anotar_fallo(pid, v["id"], ultimo)   # solo se anota: el video NO se descarta
            if bloqueo:
                raise RuntimeError("YouTube bloqueó la descarga (pide iniciar sesión): hay que renovar las cookies")
            continue
        t_desc_fin = time.time()
        estado.sumar(pid, "videos", meta=pg.get("meta", 10))
        estado.actividad(pid, "video", "Video descargado", pg.get("meta", 10))
        try:
            r = procesar(d, pg, log=lambda *a: log(f"[{pid}]", *a))
        except ErrorCalidad as e:
            ficha(pid, {"video": v, "resultado": "descartado por calidad", "error": str(e)[:300],
                        "segundos_descarga": round(t_desc_fin - t_desc)})
            ultimo = f"calidad: {e}"
            log(f"[{pid}] el video no pasó el control de calidad ({e}); se elige otro")
            elegir.anotar_fallo(pid, v["id"], ultimo)
            continue
        estado.sumar(pid, "imagenes", meta=pg.get("meta", 10))
        estado.actividad(pid, "imagen", "Imagen generada", pg.get("meta", 10))
        r["video"] = v
        r["segundos_descarga"] = round(t_desc_fin - t_desc)
        return r
    raise RuntimeError(f"Fallaron {INTENTOS} videos seguidos. Último error: {ultimo}")


def publicar_todo(pg, tok, r, slot):
    pid = pg["id"]
    elegir.revisar_rojos(pg)
    if elegir.prohibido(pid, r["video"].get("canal"), ""):
        # REGLA DEL USUARIO: un canal en rojo jamás se publica, aunque el video ya estuviera listo
        elegir.marcar_usado(pid, r["video"]["id"], "prohibido")
        raise RuntimeError(f"El canal «{r['video'].get('canal')}» está en rojo en la hoja: no se publica")
    titulo = r["informe"]["titulo"]
    res = {"hora": slot["hora"], "video": r["video"]["id"], "titulo": titulo, "canal": r["video"].get("canal"),
           "titulo_yt": r["video"].get("titulo"), "dur_original": r["video"].get("dur"),
           "dur_final": r["informe"].get("dur_final"), "publicado_en": ahora().isoformat(timespec="seconds")}
    meta = pg.get("meta", 10)
    if not tok:
        raise RuntimeError("Falta la clave de Facebook de esta página")
    errores = []
    try:
        res["post"] = publicar.foto(tok["page_id"], tok["token"], r["imagen"], titulo)
        estado.sumar(pid, "posts", meta=meta); estado.actividad(pid, "post", "Imagen publicada", meta)
    except Exception as e:
        errores.append(f"imagen: {e}")
    try:
        res["reel"] = publicar.reel(tok["page_id"], tok["token"], r["reel"], titulo, r["informe"]["dur_final"])
        estado.sumar(pid, "reels", meta=meta); estado.actividad(pid, "reel", "Reel publicado", meta)
    except Exception as e:
        errores.append(f"reel: {e}")
    try:
        from fbstudio.editar import historia as cortar_historia
        hist = cortar_historia(r["reel"], Path(r["reel"]).with_name("historia.mp4"))
        res["historia"] = publicar.historia(tok["page_id"], tok["token"], hist)
        estado.sumar(pid, "historias", meta=meta); estado.actividad(pid, "historia", "Historia publicada", meta)
    except Exception as e:
        errores.append(f"historia: {e}")
    res["errores"] = errores
    ficha(pid, {"video": r["video"], "resultado": "publicado" if not errores else "parcial", "hora_plan": slot["hora"],
                "segundos_descarga": r.get("segundos_descarga"), "edicion": r["informe"],
                "facebook": {k: res.get(k) for k in ("post", "reel", "historia")}, "errores": errores})
    pubs_p = ESTADO / pid / "publicaciones.json"
    pubs = leer_json(pubs_p, [])
    pubs.append(res)
    escribir_json(pubs_p, pubs)
    elegir.marcar_usado(pid, r["video"]["id"], "publicado" if not errores else "parcial")
    if res.get("post") or res.get("reel"):
        elegir.avanzar_turno(pg, r["video"].get("canal"))
    for e in errores:
        estado.alerta(pid, f"Falló la publicación ({e})")
    marca = lambda k: "✅" if res.get(k) else "❌"
    hechos = sum(1 for p in pubs if p.get("hora", "").startswith(hoy_str()) and p.get("reel"))
    # el aviso se manda en turno_pagina, después de recorrer horarios, para incluir el próximo video
    r["aviso"] = (f"{'Falla al publicar · ' if errores else ''}{pg.get('nombre', pid)} · "
                  f"{datetime.fromisoformat(slot['hora']).strftime('%H:%M')}",
                  f"«{titulo}»\n\n{marca('post')} Imagen\n{marca('reel')} Reel\n{marca('historia')} Historia\n\n"
                  f"Video {hechos} de {meta} de hoy" + ("" if not errores else "\n\n⚠️ " + "; ".join(errores)[:300])
                  + avisos._estado_sistema().replace("\n\n", "\n", 1),
                  "falla" if errores else "publicacion")
    return not errores



def avisar_horario(pg, plan):
    """En cuanto se arma el horario del día (poco después de medianoche), avisa a qué hora sale cada video."""
    horas = [datetime.fromisoformat(x["hora"]).strftime("%H:%M") for x in plan["slots"]]
    if not horas:
        return
    avisos.enviar(f"Horario de hoy · {pg.get('nombre', pg['id'])}",
                  f"🗓️ El primer video sale a las {horas[0]}.\n\nHorarios de hoy: {', '.join(horas)}\n\n"
                  "Si un video se retrasa, los siguientes se recorren y cada aviso te dice el próximo.", tipo="aviso")


def proximo_txt(pend):
    if pend:
        h = datetime.fromisoformat(pend[0]["hora"])
        return f"⏭️ Próximo video programado a las {h.strftime('%H:%M')}"
    return "⏭️ Hoy ya no hay más videos programados. El horario de mañana te llega poco después de medianoche."


def revisar_reels(pg, tok):
    """Confirma que los reels de hoy terminaron de procesarse en Facebook; si alguno falló, avisa."""
    if not tok:
        return
    pid = pg["id"]
    pubs_p = ESTADO / pid / "publicaciones.json"
    pubs = leer_json(pubs_p, [])
    cambio = False
    for p in pubs:
        if not p.get("reel") or p.get("reel_estado") in ("ready", "error") or not p.get("hora", "").startswith(hoy_str()):
            continue
        st = publicar.estado_video(p["reel"], tok["token"])
        if st in ("ready", "error"):
            p["reel_estado"] = st
            cambio = True
            if st == "error":
                avisos.falla(pid, f"Facebook no pudo procesar el reel de las {p['hora'][11:16]} («{p.get('titulo', '')}»)")
    if cambio:
        escribir_json(pubs_p, pubs)


def revisar_retirados(pg, tok, dias=7):
    """Una vez al día (antes del reporte): revisa los reels de los últimos días y detecta los que Facebook
    quitó, bloqueó o reclamó por derechos de autor. Cada uno nuevo se avisa como falla una sola vez."""
    if not tok:
        return
    pid = pg["id"]
    pubs_p = ESTADO / pid / "publicaciones.json"
    pubs = leer_json(pubs_p, [])
    desde = (ahora() - timedelta(days=dias)).isoformat()
    cambio = False
    for p in pubs:
        if not p.get("reel") or p.get("hora", "") < desde or p.get("retirado"):
            continue
        st, det = publicar.revision_reel(p["reel"], tok["token"])
        if st in ("eliminado", "bloqueado", "reclamo"):
            p["retirado"] = {"estado": st, "detalle": det, "detectado": ahora().isoformat(timespec="seconds")}
            cambio = True
            que = {"eliminado": "quitó", "bloqueado": "bloqueó", "reclamo": "puso un reclamo de derechos de autor a"}[st]
            avisos.falla(pid, f"Facebook {que} el reel del {p['hora'][8:10]}/{p['hora'][5:7]} {p['hora'][11:16]} "
                              f"(«{p.get('titulo', '')}», canal {p.get('canal', '?')}): {det}")
    if cambio:
        escribir_json(pubs_p, pubs)


def recorrer_horarios(plan, publicado, planeada=None):
    """Un retraso no es error. Si el video salió TARDE (más de 10 min después de su hora), la siguiente publicación
    va 1 h después de la hora real; si salió a tiempo, solo se respeta la separación mínima (40 min).
    Las demás se recorren conservando su separación.
    REGLA DEL USUARIO: siempre se publican los 10. Lo ideal es antes de las 23:30, pero si no cabe se publica
    después (como tarde a las 23:59; lo que quede pendiente se publica en la madrugada, antes que lo del día nuevo)."""
    tarde = planeada is None or (publicado - planeada).total_seconds() > 600
    previo_plan, previo_real, primero = None, publicado, True
    for s in plan["slots"]:
        if s["estado"] != "pendiente":
            continue
        h = datetime.fromisoformat(s["hora"])
        if primero:
            sep = SEP_TRAS_RETRASO if tarde else 40
        else:
            sep = max(40, (h - previo_plan).total_seconds() / 60)
        nueva = max(h, previo_real + timedelta(minutes=sep))
        previo_plan, previo_real, primero = h, nueva, False
        if nueva.date() != h.date():
            nueva = h.replace(hour=23, minute=59)     # nunca se omite: sale al final del día o en la madrugada
        if nueva != h:
            s["hora_original"] = s.get("hora_original", s["hora"])
            s["hora"] = nueva.replace(second=0, microsecond=0).isoformat()


def vigilar_oracle():
    """Avisa (una vez al día) si la computadora de Oracle dejó de renovar las cookies."""
    e = leer_json(ESTADO / "yt_cookies_estado.json", {})
    if not e:
        return
    try:
        fecha = datetime.strptime(e.get("fecha", ""), "%Y-%m-%d %H:%M").replace(tzinfo=ahora().tzinfo)
    except ValueError:
        return
    horas = (ahora() - fecha).total_seconds() / 3600
    n = len(avisos.FALLAS_TURNO)
    if not e.get("ok"):
        avisos.falla("oracle", "La cuenta de YouTube en Oracle perdió la sesión: hay que volver a iniciar sesión en la pantalla de Oracle")
    elif horas > 7:
        avisos.falla("oracle", "Oracle lleva más de 7 h sin renovar las cookies: revisar que la computadora de Oracle siga encendida")
    del avisos.FALLAS_TURNO[n:]   # solo aviso (1 vez al día); no marca la corrida en rojo


def tick(forzar=False, solo_preparar=False):
    """Un turno: cada página activa se trabaja en su propio hilo, así dos o más páginas pueden
    preparar y publicar a la misma hora sin esperarse entre sí."""
    paginas = [{**{k: v for k, v in _PRED.items() if not k.startswith("_")}, **pg}
               for pg in leer_json(CONFIG / "paginas.json", [])]
    toks = tokens()
    cookies = cookies_file()
    now = ahora()
    try:
        vigilar_oracle()
    except Exception as e:
        log(f"! vigilar Oracle: {e}")
    activas = [pg for pg in paginas if pg.get("activo", True) and hoy_str() >= pg.get("desde", "")]
    if activas:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(activas), thread_name_prefix="pagina") as ex:
            for f in [ex.submit(turno_pagina, pg, toks.get(pg["id"]), cookies, now, forzar, solo_preparar)
                      for pg in activas]:
                try:
                    f.result()
                except Exception as e:
                    log(f"! turno de página: {e}")
                    log(traceback.format_exc())
    estado.archivar_dia()
    avisos.muse("hoy", datos=leer_json(ESTADO / "hoy.json", {}))
    if avisos.toca_reporte(_PRED["reporte_hora"]):
        for pg in activas:
            try:
                revisar_retirados(pg, toks.get(pg["id"]))
            except Exception as e:
                log(f"! revisar reels retirados: {e}")
    avisos.reporte_si_toca(_PRED["reporte_hora"], paginas, toks)


def turno_pagina(pg, tok, cookies, now, forzar=False, solo_preparar=False):
    pid, meta = pg["id"], pg.get("meta", 10)
    try:
        tareas_del_dia(pg, tok, cookies)
    except Exception as e:
        estado.alerta(pid, f"Error en tareas del día: {e}")
    try:
        revisar_reels(pg, tok)
    except Exception as e:
        log(f"! revisar reels: {e}")
    nuevo = not (ESTADO / pid / "planes" / f"{hoy_str()}.json").exists()
    plan = horario.plan_del_dia(pid, hoy_str(), meta, pg.get("desfase_min", 0))
    if nuevo:
        avisar_horario(pg, plan)
    # madrugada: si ayer quedaron videos sin publicar, van primero (siempre se publican los 10)
    ayer = (ahora() - timedelta(days=1)).strftime("%Y-%m-%d")
    plan_ayer = leer_json(ESTADO / pid / "planes" / f"{ayer}.json", {})
    if ahora().hour < 6 and any(x["estado"] == "pendiente" for x in plan_ayer.get("slots", [])):
        plan = plan_ayer
    pend = [s for s in plan["slots"] if s["estado"] == "pendiente"]
    hechos = sum(1 for s in plan["slots"] if s["estado"] in ("publicado", "parcial"))
    estado.poner(pid, meta, proximo=pend[0]["hora"] if pend else None,
                 estado="Completado" if not pend else ("En proceso" if hechos else "En espera"))
    if not pend:
        return
    slot = pend[0]
    h = datetime.fromisoformat(slot["hora"])
    antes = anticipacion(pid)
    if not forzar and h - now > timedelta(minutes=antes):
        log(f"[{pid}] próximo a las {h.strftime('%H:%M')} (se empieza {antes} min antes); nada que hacer aún")
        return
    estado.poner(pid, meta, estado="En proceso")
    try:
        r = preparar(pg, cookies)
    except Exception as e:
        estado.alerta(pid, str(e))
        log(traceback.format_exc())
        return
    medir_tiempo(pid, r["video"]["id"])
    if solo_preparar:
        return
    espera = (h - ahora()).total_seconds()
    if espera > 0 and not forzar:
        log(f"[{pid}] listo; esperando {int(espera)} s hasta las {h.strftime('%H:%M')}")
        time.sleep(espera)
    try:
        ok = publicar_todo(pg, tok, r, slot)
        slot["estado"] = "publicado" if ok else "parcial"
    except Exception as e:
        slot["estado"] = "fallido"
        estado.alerta(pid, str(e))
    slot["video"] = r["video"]["id"]
    slot["informe"] = r["informe"]
    slot["publicado_en"] = ahora().isoformat(timespec="seconds")
    recorrer_horarios(plan, ahora(), datetime.fromisoformat(slot["hora"]))
    horario.guardar_plan(pid, plan)
    pend = [s for s in plan["slots"] if s["estado"] == "pendiente"]
    if r.get("aviso"):
        titulo_av, texto_av, tipo_av = r["aviso"]
        avisos.enviar(titulo_av, texto_av + "\n\n" + proximo_txt(pend), tipo=tipo_av)
    estado.poner(pid, meta, proximo=pend[0]["hora"] if pend else None,
                 estado="Completado" if not pend else "En proceso")
    shutil.rmtree(r["imagen"].parent, ignore_errors=True)


def prueba(destino, publicar_ya=False, pagina="", videos=""):
    """Baja y edita un video de una página (la primera si no se indica). Con publicar_ya, además lo publica ya."""
    pgs = leer_json(CONFIG / "paginas.json", [])
    pg = next((x for x in pgs if x["id"] == pagina), pgs[0])
    pg = {**{k: v for k, v in _PRED.items() if not k.startswith("_")}, **pg}
    tok = None
    if publicar_ya:
        tok = tokens().get(pg["id"])
        if not tok:
            raise SystemExit("Falta la clave de Facebook de esta página")
    cookies = cookies_file()
    with RED:   # igual que el turno real: descarga por Oracle con cookies recién sacadas
        if not os.environ.get("YT_PROXY"):
            abrir_tunel()
        cookies = cookies_nuevas(cookies)
    if videos and not publicar_ya:      # prueba de edición con videos concretos (no publica)
        for vid in [x.strip() for x in videos.split(",") if x.strip()]:
            log(f"[prueba] video {vid}")
            with RED:
                cookies = cookies_nuevas(cookies)   # cookies recién sacadas para cada video, como el turno real
            out = Path(destino) / vid
            out.mkdir(parents=True, exist_ok=True)
            try:
                r = procesar(descargar(vid, cookies), pg, log=lambda *a: log("[prueba]", *a))
            except ErrorDescarga as e:
                log(f"[prueba] {vid} no se pudo descargar: {e}")
                continue
            except ErrorCalidad as e:
                log(f"[prueba] {vid} descartado: {e}")
                escribir_json(out / "informe.json", {"video": vid, "descartado": str(e)})
                continue
            shutil.copy2(r["reel"], out / "reel.mp4")
            escribir_json(out / "informe.json", {"video": vid, **r["informe"]})
            i = r["informe"]
            log(f"[prueba] {vid}: congelado {i['pct_congelado']}%, difuminados {len(i['cta_difuminados'])}, "
                f"calidad {i['calidad']}")
        return
    v = elegir.siguiente(pg, cookies, set())
    log(f"[prueba] video {v['id']} ({v['canal']})")
    d = descargar(v["id"], cookies)
    r = procesar(d, pg, log=lambda *a: log("[prueba]", *a))
    out = Path(destino)
    out.mkdir(parents=True, exist_ok=True)
    for k in ("imagen", "reel"):
        shutil.copy2(r[k], out / Path(r[k]).name)
    escribir_json(out / "informe.json", {"video": v, **r["informe"]})
    log("[prueba] listo:", json.dumps(r["informe"], ensure_ascii=False, default=str)[:800])
    if publicar_ya:
        r["video"] = v
        ok = publicar_todo(pg, tok, r, {"hora": ahora().isoformat()})
        pubs = leer_json(ESTADO / pg["id"] / "publicaciones.json", [])
        log("[prueba] publicación:", json.dumps(pubs[-1] if pubs else {}, ensure_ascii=False))
        p = pubs[-1] if pubs else {}
        avisos.enviar("Publicación de prueba", f"{'Salió bien' if ok else 'Con fallas'}: «{p.get('titulo', '')}». "
                      f"Imagen {'✓' if p.get('post') else '✗'}, reel {'✓' if p.get('reel') else '✗'}, "
                      f"historia {'✓' if p.get('historia') else '✗'}.")
        if not ok:
            raise SystemExit(1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--forzar", action="store_true", help="no esperar la hora: preparar y publicar ya")
    ap.add_argument("--solo-preparar", action="store_true", help="no publicar (pruebas)")
    ap.add_argument("--prueba", help="bajar y editar 1 video y dejarlo en esta carpeta (no publica)")
    ap.add_argument("--publicar", action="store_true", help="con --prueba: publicarlo ya en la página")
    ap.add_argument("--pagina", default="", help="con --prueba: id de la página (ej. pagina2)")
    ap.add_argument("--videos", default="", help="con --prueba: ids de YouTube separados por coma")
    a = ap.parse_args()
    try:
        if a.prueba:
            prueba(a.prueba, publicar_ya=a.publicar, pagina=a.pagina, videos=a.videos)
        else:
            tick(forzar=a.forzar, solo_preparar=a.solo_preparar)
            if avisos.FALLAS_TURNO:   # error real: la corrida queda en rojo (GitHub también avisa por correo)
                log(f"! {len(avisos.FALLAS_TURNO)} error(es) en este turno")
                raise SystemExit(1)
    except SystemExit as e:
        if e.code not in (None, 0, 1):
            avisos.enviar("Falla en la nube", str(e.code))
        raise
    except Exception as e:
        if a.prueba:   # una prueba manual no es una falla del sistema: no se avisa a Telegram ni a Muse
            log(f"[prueba] error: {type(e).__name__}: {e}")
            raise SystemExit(0)   # tampoco marca la corrida en rojo (GitHub no manda correo de falla)
        avisos.enviar("Falla en la nube", f"{type(e).__name__}: {e}")
        raise
