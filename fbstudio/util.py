import json
import os
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parent.parent
ESTADO = RAIZ / "estado"
# Las páginas se trabajan en paralelo (un hilo por página): toda lectura-modificación-escritura
# de archivos compartidos (hoy.json, alertas, avisos) va dentro de este candado.
CANDADO = threading.RLock()
CONFIG = RAIZ / "config"
TRABAJO = Path(os.environ.get("FBS_TRABAJO", RAIZ / "trabajo"))
ZONA = ZoneInfo("America/Mexico_City")


def ahora():
    return datetime.now(ZONA)


def hoy_str():
    return ahora().strftime("%Y-%m-%d")


def leer_json(p: Path, defecto=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return defecto


def escribir_json(p: Path, data):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def herramienta(nombre: str) -> str:
    """ffmpeg/ffprobe: del sistema o, en la PC del usuario, los del Descargador."""
    p = shutil.which(nombre)
    if p:
        return p
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "DescargadorYT" / (nombre + ".exe")
    if local.exists():
        return str(local)
    raise FileNotFoundError(nombre)


FFMPEG = None
FFPROBE = None


def ffmpeg():
    global FFMPEG
    FFMPEG = FFMPEG or herramienta("ffmpeg")
    return FFMPEG


def ffprobe():
    global FFPROBE
    FFPROBE = FFPROBE or herramienta("ffprobe")
    return FFPROBE


def correr(args, timeout=None, check=True, binario=False):
    r = subprocess.run(args, capture_output=True, timeout=timeout)
    if check and r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError((err[-1] if err else f"código {r.returncode}")[:400])
    if binario:
        return r
    return r.stdout.decode("utf-8", "replace") + "\n" + r.stderr.decode("utf-8", "replace")


def duracion(video) -> float:
    out = correr([ffprobe(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)])
    try:
        return float(out.strip().splitlines()[0])
    except Exception:
        return 0.0


def video_info(video):
    out = correr([ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries",
                  "stream=width,height,avg_frame_rate", "-of", "csv=p=0:s=x", str(video)])
    line = out.strip().splitlines()[0]
    w, h, fr = line.split("x")[:3]
    num, _, den = fr.partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 30.0
    if not (5 <= fps <= 120):
        fps = 30.0
    return int(w), int(h), fps


def tiene_audio(video) -> bool:
    out = correr([ffprobe(), "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                  "-of", "csv=p=0", str(video)], check=False)
    return bool(out.strip())


def enmascarar(secreto):
    """Pide a GitHub que oculte este valor en su consola, sin que llegue al registro guardado."""
    import os as _os
    try:
        _os.write(3, f"::add-mask::{secreto}\n".encode())   # fd 3 = consola de GitHub (ver workflow)
    except OSError:
        pass
