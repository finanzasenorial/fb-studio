"""Del video descargado a los dos archivos que prepara la app: imagen y reel (1:1).
La historia no se prepara aquí: al publicar se sube el inicio del mismo reel."""
import time

from . import calidad, cta, editar, intro
from .plantilla import imagen_post, plantilla
from .util import duracion


class ErrorCalidad(Exception):
    pass


def procesar(d: dict, cfg_pagina: dict, log=print):
    t_ini = time.time()
    carpeta = d["carpeta"]
    video = d["video"]
    titulo = d["titulo"]
    dur = duracion(video)
    informe = {"titulo": titulo, "dur": round(dur, 1)}

    # intro
    t0, motivo = intro.detectar(video, dur)
    sb_cut = float(d.get("dur_original") or 0) - dur
    informe["intro"] = {"seg": round(t0, 1), "motivo": motivo, "sponsorblock": round(max(0.0, sb_cut), 1)}
    log(f"intro: {t0:.1f}s ({motivo}); sponsorblock quitó {max(0.0, sb_cut):.1f}s")

    # CTA hablados
    habl = []
    if d.get("subs"):
        try:
            habl = cta.hablados(d["subs"]["path"], d.get("sb") or [])
        except Exception as e:
            log(f"subtítulos ilegibles: {e}")
    informe["cta_hablados"] = [{"ini": round(a, 1), "fin": round(b, 1), "texto": t[:200]} for a, b, t in habl]
    log(f"CTA hablados: {len(habl)}")

    # CTA visuales
    vis, aviso, zona = cta.visuales(video, t0, dur)
    informe["cta_visuales"] = [{"ini": round(a, 1), "fin": round(b, 1), "motivo": m} for a, b, m in vis]
    informe["aviso_visual"] = aviso
    informe["zona_limpiada"] = [round(z, 3) for z in zona] if zona else None
    log(f"CTA visuales: {len(vis)} {aviso}")

    # edición
    segs = editar.plan(t0, dur, habl, vis)
    informe["segmentos"] = len(segs)
    base = plantilla(titulo, cfg_pagina)
    png = carpeta / "plantilla.png"
    base.save(png)
    reel = carpeta / "reel.mp4"
    editar.armar(video, png, reel, segs, zona)
    # control de calidad: si sale mal, se rehace sin la limpieza de letreros (lo único que puede dañar la imagen)
    problemas = calidad.revisar(video, reel, t0)
    if problemas and (zona or vis):
        log(f"calidad: {'; '.join(problemas)} → se rehace sin quitar letreros en pantalla")
        informe["calidad_1"] = problemas
        segs = editar.plan(t0, dur, habl, [])
        zona = None
        informe["zona_limpiada"] = None
        editar.armar(video, png, reel, segs, None)
        problemas = calidad.revisar(video, reel, t0)
    informe["calidad"] = problemas or "ok"
    if problemas:
        raise ErrorCalidad("; ".join(problemas))
    log("calidad: ok")
    informe["dur_final"] = round(duracion(reel), 1)
    log(f"reel listo: {informe['dur_final']}s")
    img = imagen_post(titulo, d["miniatura"], cfg_pagina, carpeta / "imagen.jpg")
    informe["segundos_proceso"] = round(time.time() - t_ini)
    return {"imagen": img, "reel": reel, "informe": informe}
