#!/bin/bash
# Instala las herramientas de FB Studio con copia guardada (caché) y fuentes de respaldo.
# Nunca depende de un solo sitio: primero la copia, luego varias fuentes. Escribe en el log de dónde salió cada una.
set -u
sudo mkdir -p /opt/ff /opt/deno /opt/aptc /opt/ruedas /opt/whisper && sudo chown -R "$(id -u)":"$(id -g)" /opt/ff /opt/deno /opt/aptc /opt/ruedas /opt/whisper
falla=0

# ---------- ffmpeg ----------
ff_ok() { local b; b=$(find /opt/ff -type f -name ffmpeg -perm -u+x 2>/dev/null | head -1); [ -n "$b" ] && "$b" -version >/dev/null 2>&1; }
if ff_ok; then echo "ffmpeg: copia guardada"
else
  rm -rf /opt/ff/*; cd /opt/ff
  URL=$(curl -s -H "Authorization: Bearer ${GH_TOKEN_DESCARGA:-}" https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest \
        | grep -o '"browser_download_url": *"[^"]*linux64-gpl\.tar\.xz"' | grep -v shared | head -1 | cut -d'"' -f4)
  if [ -n "$URL" ] && curl -sfL "$URL" -o f.tar.xz && tar -xJf f.tar.xz && ff_ok; then echo "ffmpeg: BtbN"
  else
    rm -rf /opt/ff/*
    if curl -sfL https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz -o f.tar.xz && tar -xJf f.tar.xz && ff_ok; then echo "ffmpeg: johnvansickle"
    else rm -rf /opt/ff/*; sudo apt-get install -y -qq ffmpeg >/dev/null 2>&1 && echo "ffmpeg: apt" || { echo "::error::ffmpeg no se pudo instalar"; falla=1; }
    fi
  fi
  rm -f /opt/ff/f.tar.xz; cd "$GITHUB_WORKSPACE"
fi
B=$(find /opt/ff -type f -name ffmpeg -perm -u+x 2>/dev/null | head -1)
[ -n "$B" ] && echo "$(dirname "$B")" >> "$GITHUB_PATH"

# ---------- deno (lo usa yt-dlp para YouTube) ----------
if [ -x /opt/deno/deno ] && /opt/deno/deno --version >/dev/null 2>&1; then echo "deno: copia guardada"
else
  if curl -sfL https://github.com/denoland/deno/releases/latest/download/deno-x86_64-unknown-linux-gnu.zip -o /tmp/deno.zip \
     && unzip -oq /tmp/deno.zip -d /opt/deno && /opt/deno/deno --version >/dev/null 2>&1; then echo "deno: GitHub"
  elif V=$(curl -sfL https://dl.deno.land/release-latest.txt) && curl -sfL "https://dl.deno.land/release/$V/deno-x86_64-unknown-linux-gnu.zip" -o /tmp/deno.zip \
     && unzip -oq /tmp/deno.zip -d /opt/deno && /opt/deno/deno --version >/dev/null 2>&1; then echo "deno: dl.deno.land"
  else echo "::warning::deno no se pudo instalar (yt-dlp intentará sin él)"
  fi
fi
[ -x /opt/deno/deno ] && echo "/opt/deno" >> "$GITHUB_PATH"

# ---------- tesseract (lee los letreros del video) ----------
mkdir -p /opt/aptc/partial
PKGS="tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng"
if (sudo apt-get update -qq >/dev/null 2>&1 || true) && sudo apt-get install -y -qq -o Dir::Cache::archives=/opt/aptc $PKGS >/dev/null 2>&1; then
  echo "tesseract: apt"
elif ls /opt/aptc/*.deb >/dev/null 2>&1 && sudo dpkg -i /opt/aptc/*.deb >/dev/null 2>&1; then
  echo "tesseract: copia guardada"
else echo "::error::tesseract no se pudo instalar"; falla=1
fi
sudo chown -R "$(id -u)":"$(id -g)" /opt/aptc; rm -f /opt/aptc/lock; rm -rf /opt/aptc/partial

# ---------- Python ----------
# Versiones fijas (requirements.lock) para que una actualización no rompa nada de un día para otro.
# yt-dlp va aparte y siempre al día (YouTube cambia seguido); si PyPI falla, se usa la copia guardada.
if pip download -q -d /opt/ruedas -r requirements.lock >/dev/null 2>&1; then echo "python: PyPI (copia actualizada)"; else echo "python: copia guardada"; fi
pip install -q --no-index --find-links /opt/ruedas -r requirements.lock || pip install -q -r requirements.lock || { echo "::error::librerías de Python"; falla=1; }
if pip download -q -d /opt/ruedas --no-deps "yt-dlp[default]" >/dev/null 2>&1 && pip install -q -U --no-deps "yt-dlp"; then echo "yt-dlp: al día ($(yt-dlp --version))"
else pip install -q --no-index --find-links /opt/ruedas yt-dlp && echo "yt-dlp: copia guardada ($(yt-dlp --version))" || { echo "::error::yt-dlp"; falla=1; }
fi
# transcript propio (cuando YouTube no da subtítulos): el modelo se baja una vez y queda en la copia guardada
python -c "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8', download_root='/opt/whisper')" >/dev/null 2>&1 \
  && echo "whisper: listo" || echo "::warning::whisper no quedó listo (sin transcript propio de respaldo)"
# limpiar ruedas viejas de yt-dlp (deja las 2 más nuevas)
ls -t /opt/ruedas/yt_dlp-*.whl 2>/dev/null | tail -n +3 | xargs -r rm -f
exit $falla
