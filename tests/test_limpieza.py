"""Pruebas del plan de limpieza de letreros fijos."""
from fbstudio import editar


def test_sin_zona():
    assert editar.limpieza(None, 1920, 1080) is None


def test_esquina_hace_zoom():
    lim = editar.limpieza((0.0, 0.0, 0.2, 0.1), 1920, 1080)
    cw, ch, ox, oy = lim["crop"]
    assert cw < 1920 and ch < 1080 and ox > 0 and oy > 0
