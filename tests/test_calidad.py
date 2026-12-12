"""Pruebas del control de calidad del reel."""
import shutil
import tempfile
from pathlib import Path

import pytest

from fbstudio import calidad, editar, util
from fbstudio.plantilla import plantilla


@pytest.fixture(scope="module")
def carpeta():
    d = Path(tempfile.mkdtemp())
    src = d / "o.mp4"
    util.correr([util.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=25",
                 "-f", "lavfi", "-i", "sine=duration=25", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(src)])
    plantilla("Prueba", {}).save(d / "p.png")
    yield d
    shutil.rmtree(d)


@pytest.mark.parametrize("zona,ok", [(None, True), ((0.0, 0.0, 0.3, 0.15), True), ((0.0, 0.0, 1.0, 1.0), False)])
def test_detecta_borroso(carpeta, zona, ok):
    out = carpeta / f"r{0 if zona is None else int(zona[2] * 10)}.mp4"
    editar.armar(carpeta / "o.mp4", carpeta / "p.png", out, [("k", 0.0, 25.0)], zona)
    assert (calidad.revisar(carpeta / "o.mp4", out, 0.0) == []) is ok
