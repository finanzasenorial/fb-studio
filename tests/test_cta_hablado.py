"""CTA hablados: se corta la oración completa (like, suscribirse, comentar, campana, compartir)."""
import json

from fbstudio import cta


def _json3(tmp_path, frases):
    """frases: [(inicio_seg, "texto…")] → subtítulos json3 con tiempo por palabra (0.4 s por palabra)."""
    ev = []
    for t0, txt in frases:
        ws = txt.split()
        ev.append({"tStartMs": int(t0 * 1000), "dDurationMs": int(len(ws) * 400),
                   "segs": [{"utf8": (" " if k else "") + w, "tOffsetMs": k * 400} for k, w in enumerate(ws)]})
    p = tmp_path / "s.json3"
    p.write_text(json.dumps({"events": ev}), encoding="utf-8")
    return p


EJEMPLOS = [
    "Si esto te resulta útil, dale a Me gusta y continuamos.",
    "Denle me gusta para que esta historia llegue a más personas.",
    "Suscríbanse para no perderse el próximo lugar.",
    "Dejen un comentario y díganme qué les sorprendió más.",
    "Leo los comentarios y sus respuestas.",
    "Y activa la campanita porque esto apenas empieza.",
    "Compártelo con alguien que todavía no lo sabe.",
    "Escríbelo en los comentarios.",
    "Like and subscribe for more videos.",
]
NORMALES = [
    "La presidenta suscribía unas palabras en la mañanera.",
    "El acuerdo suscrito por los tres países entra en vigor.",
    "Los comentócratas no dijeron nada del tema.",
    "Debajo excavaban canales para el drenaje.",
]


def test_cada_cta_se_corta_completo(tmp_path):
    for k, frase in enumerate(EJEMPLOS):
        p = _json3(tmp_path, [(0, "Hoy hablamos de la frontera norte."), (10, frase), (30, "Ahora sigamos con la historia.")])
        cortes = cta.hablados(p, [])
        assert len(cortes) == 1, frase
        a, b, t = cortes[0]
        assert a < 10.1 and b > 10 + 0.4 * len(frase.split()) - 0.5, frase      # la oración completa


def test_noticias_no_se_cortan(tmp_path):
    p = _json3(tmp_path, [(5 * k, f) for k, f in enumerate(NORMALES)])
    assert cta.hablados(p, []) == []


def test_frase_de_acompanamiento_se_va_con_el_cta(tmp_path):
    p = _json3(tmp_path, [(0, "Hoy hablamos de la frontera."), (10, "Si te gusta este contenido,"),
                          (12, "suscríbete y activa la campanita."), (30, "Sigamos.")])
    a, b, _ = cta.hablados(p, [])[0]
    assert a < 10.1
