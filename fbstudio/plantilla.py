"""Plantilla cuadrada 1080x1080 de FB Studio.

Banda de color arriba (título), recuadro negro 16:9 al centro (miniatura o video)
y banda abajo (bandera de México minimalista + palabra de la página).
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

RAIZ = Path(__file__).resolve().parent.parent
FUENTE = RAIZ / "fuentes" / "ArchivoBlack-Regular.ttf"

S = 1080
BOX_H = round(S * 9 / 16)          # 608
BAND = (S - BOX_H) // 2            # 236


def hex_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _font(px: int):
    return ImageFont.truetype(str(FUENTE), px)


def _wrap(draw, text, font, max_w):
    """Parte el texto en líneas que quepan en max_w."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def limpiar_titulo(t: str) -> str:
    """Quita emojis y símbolos que la letra del título no tiene (salían como cuadritos «□»)."""
    import re
    import unicodedata
    t = "".join(c for c in (t or "") if ord(c) <= 0xFFFF and unicodedata.category(c) not in ("So", "Cs", "Co", "Mn", "Cf")
                or c in "¡¿")
    return re.sub(r"\s+", " ", t).strip()


def _fit_title(draw, title, box_w, box_h):
    title = limpiar_titulo(title)
    size = 76
    while size > 22:
        f = _font(size)
        lines = _wrap(draw, title, f, box_w)
        line_h = int(size * 1.12)
        if len(lines) * line_h <= box_h and all(draw.textlength(l, font=f) <= box_w for l in lines):
            return f, lines, line_h
        size -= 2
    f = _font(22)
    lines = _wrap(draw, title, f, box_w)
    max_lines = max(1, box_h // int(22 * 1.12))
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .,") + "…"
    return f, lines, int(22 * 1.12)


def bandera(h: int) -> Image.Image:
    """Bandera de México minimalista: esquinas redondeadas, sombra suave y medallón con laurel.

    Se dibuja al cuádruple y se reduce, para bordes limpios.
    """
    k = 4
    H = h * k
    W = int(H * 1.6)
    pad = int(H * 0.12)
    img = Image.new("RGBA", (W + 2 * pad, H + 2 * pad), (0, 0, 0, 0))
    rad = int(H * 0.16)

    # sombra
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(
        [pad + int(H * 0.05), pad + int(H * 0.06), pad + W + int(H * 0.05), pad + H + int(H * 0.06)],
        radius=rad, fill=(0, 0, 0, 80))
    sh = sh.filter(ImageFilter.GaussianBlur(H * 0.04))
    img.alpha_composite(sh)

    # franjas recortadas con la forma redondeada
    flag = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(flag)
    t = W / 3
    d.rectangle([0, 0, t + 1, H], fill=(0, 104, 71))
    d.rectangle([t, 0, 2 * t + 1, H], fill=(255, 255, 255))
    d.rectangle([2 * t, 0, W, H], fill=(206, 17, 38))
    # escudo: medallón dorado + laurel verde
    cx, cy, r = W / 2, H / 2, H * 0.17
    d.ellipse([cx - r, cy - r * 1.15, cx + r, cy + r * 0.85], fill=(176, 122, 52))
    lw = max(2, int(H * 0.045))
    d.arc([cx - r * 1.45, cy - r * 1.3, cx + r * 1.45, cy + r * 1.45], start=25, end=155, fill=(0, 104, 71), width=lw)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, W - 1, H - 1], radius=rad, fill=255)
    img.paste(flag, (pad, pad), mask)

    out_w = (W + 2 * pad) // k
    out_h = (H + 2 * pad) // k
    return img.resize((out_w, out_h), Image.LANCZOS), pad // k


def plantilla(title: str, cfg: dict) -> Image.Image:
    """Fondo 1:1 con título y palabra; el recuadro central queda negro."""
    fondo = hex_rgb(cfg.get("fondo", "#FFD600"))
    texto = hex_rgb(cfg.get("texto", "#000000"))
    word = (cfg.get("palabra") or "NOTICIAS").upper()
    con_bandera = cfg.get("bandera", True)

    img = Image.new("RGB", (S, S), fondo)
    d = ImageDraw.Draw(img)
    d.rectangle([0, BAND, S, BAND + BOX_H - 1], fill=(0, 0, 0))

    # título centrado en la banda de arriba
    t = title.upper()
    f, lines, lh = _fit_title(d, t, S - 80, BAND - 28)
    total_h = len(lines) * lh
    y = (BAND - total_h) / 2 + (lh - f.size) * 0.1
    for line in lines:
        w = d.textlength(line, font=f)
        d.text(((S - w) / 2, y), line, font=f, fill=texto)
        y += lh

    # bandera + palabra en la banda de abajo
    size = 120
    while size > 30:
        wf = _font(size)
        bbox = d.textbbox((0, 0), word, font=wf)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        fh = int(th * 1.05)
        fw = int(fh * 1.6)
        gap = int(size * 0.32)
        total = (fw + gap + tw) if con_bandera else tw
        if total <= S - 90 and th <= BAND - 70:
            break
        size -= 4
    cy = BAND + BOX_H + BAND / 2
    x0 = (S - total) / 2
    if con_bandera:
        fl, pad = bandera(fh)
        img.paste(fl, (int(x0) - pad, int(cy - fh / 2) - pad), fl)
        x0 += fw + gap
    d.text((x0 - bbox[0], cy - th / 2 - bbox[1]), word, font=wf, fill=texto)
    return img


def poner_en_recuadro(base: Image.Image, foto: Image.Image) -> Image.Image:
    """Mete una imagen (miniatura) en el recuadro negro, llenándolo y recortando lo que sobre."""
    out = base.copy()
    sc = max(S / foto.width, BOX_H / foto.height)
    w, h = round(foto.width * sc), round(foto.height * sc)
    f = foto.convert("RGB").resize((w, h), Image.LANCZOS)
    left, top = (w - S) // 2, (h - BOX_H) // 2
    out.paste(f.crop((left, top, left + S, top + BOX_H)), (0, BAND))
    return out


def imagen_post(title: str, miniatura: Path, cfg: dict, salida: Path):
    base = plantilla(title, cfg)
    with Image.open(miniatura) as m:
        poner_en_recuadro(base, m).save(salida, "JPEG", quality=92)
    return salida


if __name__ == "__main__":
    import sys
    cfg = {"palabra": "NOTICIAS", "fondo": "#FFD600", "texto": "#000000", "bandera": True}
    title = sys.argv[1] if len(sys.argv) > 1 else "Lo despidieron de su trabajo y en 3 días se hizo millonario"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("prueba_plantilla.png")
    plantilla(title, cfg).save(out)
    print(out)
