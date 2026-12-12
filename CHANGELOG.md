# Cambios

## 2026-12-12
- Control de calidad del reel antes de publicar (borroso, en negro, sin audio, duración); si falla se rehace sin limpieza de letreros y, si sigue mal, se elige otro video.
- La limpieza de letreros fijos solo actúa sobre marcas agrupadas y de tamaño acotado (≤18 % del cuadro).
- Descargas de YouTube por la IP del servidor de cookies (túnel SSH restringido); IP del servidor leída de las notas.
- Aviso inmediato si el servidor de cookies no responde.
- Pruebas automáticas (`tests/`) y flujo de integración continua.

## 2026-12-11
- Cookies nuevas antes de cada descarga; avisos por Telegram (por publicación y reporte diario por página).
- Avance en vivo en las notas privadas; revisión del procesamiento de reels en Facebook.
