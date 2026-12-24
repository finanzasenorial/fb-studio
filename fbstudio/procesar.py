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

    # REGLA DEL USUARIO (23/12): solo videos en español. Si se habla otro idioma, se descarta y se elige otro.
    try:
        from .transcribir import idioma
        lang, prob = idioma(video, dur, log=log)
        informe["idioma"] = {"codigo": lang, "confianza": round(prob, 2)}
    except Exception as e:
        lang, prob = None, 0.0
        log(f"no se pudo revisar el idioma: {e}")
    if lang and lang != "es" and prob >= 0.5:
        raise ErrorCalidad(f"el video no está en español (se habla «{lang}», {prob:.0%})")

    # CTA hablados
    habl = []
    if not d.get("subs"):
        # sin subtítulos de YouTube: la app saca su propio transcript del audio (los CTA hablados SIEMPRE se buscan)
        try:
            from .transcribir import transcribir
            p = transcribir(video, carpeta / "propio.json3", log=log)
            d["subs"] = {"path": p, "lang": "es", "origen": "propio"}
        except Exception as e:
            log(f"no se pudo sacar el transcript propio: {e}")
    informe["transcript"] = (d.get("subs") or {}).get("origen", "ninguno")
    if d.get("subs"):
        # sin narración (solo música): tampoco es un video en español
        try:
            from .transcribir import palabras
            n_pal = palabras(d["subs"]["path"])
        except Exception:
            n_pal = None
        if n_pal is not None and dur > 60 and n_pal < max(20, dur / 10):
            raise ErrorCalidad(f"el video casi no tiene narración ({n_pal} palabras en {dur/60:.1f} min)")
    if d.get("subs"):
        try:
            habl = cta.hablados(d["subs"]["path"], d.get("sb") or [])
        except Exception as e:
            log(f"subtítulos ilegibles: {e}")
    informe["cta_hablados"] = [{"ini": round(a, 1), "fin": round(b, 1), "texto": t[:200]} for a, b, t in habl]
    log(f"CTA hablados: {len(habl)}")

    # CTA visuales
    vis_todo, aviso, zona = cta.visuales(video, t0, dur)
    util_seg = max(1.0, dur - t0)
    vis, difum, pct_grandes = cta.repartir(vis_todo, util_seg)
    informe["cta_visuales"] = [{"ini": round(a, 1), "fin": round(b, 1), "motivo": m, "accion": "congelar"}
                               for a, b, m in vis]
    informe["cta_difuminados"] = [{"ini": round(a, 1), "fin": round(b, 1), "zona": [round(z, 3) for z in c]}
                                  for a, b, c in difum]
    informe["pct_congelado"] = round(100 * sum(b - a for a, b, _ in vis) / util_seg, 1)
    informe["pct_letreros_grandes"] = pct_grandes
    # para el análisis: «suscríbete» hablado sin nada detectado en pantalla cerca (±8 s). Si un canal acumula
    # muchos, puede tener una forma visual nueva que todavía no se reconoce.
    informe["hablados_sin_visual"] = [round(a, 1) for a, b, _ in habl
                                      if not any(va - 8 <= a <= vb + 8 for va, vb, *_ in vis_todo)]
    informe["aviso_visual"] = aviso
    informe["zona_limpiada"] = [round(z, 3) for z in zona] if zona else None
    log(f"CTA visuales: {len(vis)} congelados ({informe['pct_congelado']}%), {len(difum)} difuminados {aviso}")
    if pct_grandes > 100 * cta.DESCARTAR:
        raise ErrorCalidad(f"letreros grandes en {pct_grandes}% del video (más del 20 %): "
                           f"quedaría muy congelado, se elige otro")

    # edición
    segs = editar.plan(t0, dur, habl, vis)
    informe["segmentos"] = len(segs)
    base = plantilla(titulo, cfg_pagina)
    png = carpeta / "plantilla.png"
    base.save(png)
    reel = carpeta / "reel.mp4"
    editar.armar(video, png, reel, segs, zona, difuminar=difum)
    # control de calidad: si sale mal, se rehace sin la limpieza de letreros (lo único que puede dañar la imagen)
    problemas = calidad.revisar(video, reel, t0, segs)
    if problemas and (zona or vis or difum):
        log(f"calidad: {'; '.join(problemas)} → se rehace sin quitar letreros en pantalla")
        informe["calidad_1"] = problemas
        segs = editar.plan(t0, dur, habl, [])
        zona = None
        informe["zona_limpiada"] = None
        informe["cta_difuminados"] = []
        editar.armar(video, png, reel, segs, None)
        problemas = calidad.revisar(video, reel, t0, segs)
    informe["calidad"] = problemas or "ok"
    if problemas:
        raise ErrorCalidad("; ".join(problemas))
    log("calidad: ok")
    informe["dur_final"] = round(duracion(reel), 1)
    log(f"reel listo: {informe['dur_final']}s")
    img = imagen_post(titulo, d["miniatura"], cfg_pagina, carpeta / "imagen.jpg")
    informe["segundos_proceso"] = round(time.time() - t_ini)
    return {"imagen": img, "reel": reel, "informe": informe}
