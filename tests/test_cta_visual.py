"""Reglas de CTA en pantalla: botón chico se difumina, grande se congela (máx 10 %), >20 % se descarta."""
from fbstudio import calidad, cta, editar
from tests.test_calidad import carpeta  # noqa: F401  (fixture con video de prueba)

CHICA = (0.75, 0.80, 0.95, 0.92)      # botón de suscribirse en una esquina
GRANDE = (0.0, 0.3, 1.0, 0.9)         # letrero que tapa media pantalla


def test_boton_chico_se_difumina():
    cong, dif, pct = cta.repartir([(10, 20, "botón", CHICA), (50, 60, "botón", CHICA)], 1000)
    assert cong == [] and len(dif) == 2 and pct == 0


def test_grande_se_congela_hasta_10():
    vis = [(i * 100, i * 100 + 40, "texto", GRANDE) for i in range(4)]     # 160 s grandes en 1000 s
    cong, dif, pct = cta.repartir(vis, 1000)
    assert sum(b - a for a, b, _ in cong) <= 100
    assert len(cong) == 2 and len(dif) == 2 and pct == 16.0


def test_zona_pantalla_completa_no_es_chica():  # >1/3 del cuadro se congela
    assert not cta.es_chica((0.0, 0.0, 1.0, 1.0))
    assert cta.es_chica(CHICA)


def test_difuminado_por_tiempo(carpeta):  # noqa: F811
    out = carpeta / "dif.mp4"
    editar.armar(carpeta / "o.mp4", carpeta / "p.png", out, [("n", 0.0, 25.0)],
                 difuminar=[(5.0, 9.0, CHICA), (15.0, 18.0, CHICA)])
    assert calidad.revisar(carpeta / "o.mp4", out, 0.0) == []
    # con congelados y quitados (camino largo)
    out2 = carpeta / "dif2.mp4"
    segs = editar.plan(0.0, 25.0, [(2.0, 4.0, "x")], [(10.0, 12.0, "texto")])
    editar.armar(carpeta / "o.mp4", carpeta / "p.png", out2, segs, difuminar=[(14.0, 20.0, CHICA)])
    assert calidad.revisar(carpeta / "o.mp4", out2, 0.0) == []


def test_bandera_roja_no_es_boton():
    """Un rojo con blanco que no dice «suscribirse» (bandera, logo, letrero LIVE) no es el botón."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    if not cta.TESS:
        return
    img = Image.new("RGB", (640, 360), (30, 30, 30))
    d = ImageDraw.Draw(img)
    try:
        fnt = ImageFont.truetype("DejaVuSans-Bold.ttf", 22)
    except Exception:
        try:
            fnt = ImageFont.truetype("arialbd.ttf", 22)
        except Exception:
            fnt = ImageFont.load_default()
    d.rounded_rectangle([420, 290, 620, 340], 12, fill=(204, 0, 0))
    d.text((440, 302), "SUSCRIBIRSE", fill=(255, 255, 255), font=fnt)
    d.rounded_rectangle([20, 20, 220, 70], 12, fill=(204, 0, 0))
    d.text((90, 32), "LIVE", fill=(255, 255, 255), font=fnt)
    f = np.asarray(img)
    assert cta._dice_cta(f, (418, 288, 623, 343))
    assert not cta._dice_cta(f, (18, 18, 223, 73))
