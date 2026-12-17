"""Descarga un video de YouTube con miniatura, subtítulos y tramos de SponsorBlock."""
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from .util import TRABAJO, ffmpeg


class ErrorDescarga(Exception):
    pass


def descargar(vid: str, cookies=None, timeout=1800):
    carpeta = TRABAJO / vid
    shutil.rmtree(carpeta, ignore_errors=True)
    carpeta.mkdir(parents=True, exist_ok=True)
    url = f"https://www.youtube.com/watch?v={vid}"
    ff_dir = str(Path(ffmpeg()).parent)
    cmd = [
        sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings", "--encoding", "utf-8",
        "--extractor-args", "youtube:lang=es",
        "--ffmpeg-location", ff_dir, "-o", str(carpeta / "video.%(ext)s"),
        "--write-thumbnail", "--convert-thumbnails", "jpg",
        "--write-subs", "--write-auto-subs", "--sub-langs", "es,es-419,es-orig,en,en-orig", "--sub-format", "json3",
        "--ignore-errors", "--sleep-subtitles", "2",
        "-f", "bv*+ba/b", "-S", "res:1080,fps,vcodec:h264,acodec:aac,ext:mp4:m4a", "--merge-output-format", "mp4",
        "--sponsorblock-remove", "intro,sponsor,selfpromo,interaction",
        "--print", "after_move:filepath",
        "--print", "after_move:SBJSON %(sponsorblock_chapters)j",
        "--print", "after_move:INFO %(.{title,duration,uploader})j",
        "--no-simulate", "--retries", "5", "--fragment-retries", "5",
    ]
    if cookies:
        cmd += ["--cookies", str(cookies)]
    if os.environ.get("YT_PROXY"):
        cmd += ["--proxy", os.environ["YT_PROXY"]]
    r = subprocess.run(cmd + [url], capture_output=True, timeout=timeout)
    out = r.stdout.decode("utf-8", "replace").splitlines()
    video, sb, info = None, [], {}
    for l in out:
        if l.startswith("SBJSON "):
            try:
                sb = sorted(({"S": float(x["start_time"]), "E": float(x["end_time"])}
                             for x in json.loads(l[7:]) or []), key=lambda x: x["S"])
            except Exception:
                sb = []
        elif l.startswith("INFO "):
            try:
                info = json.loads(l[5:])
            except Exception:
                info = {}
        elif l.strip() and Path(l.strip()).exists():
            video = Path(l.strip())
    if not video:
        err = [x for x in r.stderr.decode("utf-8", "replace").splitlines() if "ERROR" in x]
        msg = (err[0] if err else f"yt-dlp terminó con código {r.returncode}").replace("ERROR: ", "")
        raise ErrorDescarga(msg[:400])
    thumb = carpeta / "video.jpg"
    if not thumb.exists():
        thumb = carpeta / "miniatura.jpg"
        try:
            urllib.request.urlretrieve(f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", thumb)
        except Exception:
            thumb = None
    subs = pick_subs(carpeta)
    if not subs:   # YouTube a veces niega los subtítulos («Too Many Requests»): segundo intento solo de subtítulos
        import time
        time.sleep(20)
        sub_cmd = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--no-warnings", "--encoding", "utf-8",
                   "--extractor-args", "youtube:lang=es", "-o", str(carpeta / "video.%(ext)s"), "--skip-download",
                   "--write-subs", "--write-auto-subs", "--sub-langs", "es,es-419,es-orig,en,en-orig",
                   "--sub-format", "json3"]
        if cookies:
            sub_cmd += ["--cookies", str(cookies)]
        if os.environ.get("YT_PROXY"):
            sub_cmd += ["--proxy", os.environ["YT_PROXY"]]
        try:
            subprocess.run(sub_cmd + [url], capture_output=True, timeout=300)
        except Exception:
            pass
        subs = pick_subs(carpeta)
    if subs:
        subs["origen"] = "youtube"
    return {"carpeta": carpeta, "video": video, "miniatura": thumb, "subs": subs, "sb": sb,
            "titulo": info.get("title") or "", "dur_original": info.get("duration") or 0,
            "canal": info.get("uploader") or ""}


def pick_subs(carpeta: Path):
    files = list(carpeta.glob("*.json3"))
    for lang in ("es", "en"):
        cands = sorted((f for f in files if f".{lang}" in f.name), key=lambda f: len(f.name))
        if cands:
            return {"path": cands[0], "lang": lang}
    return None
