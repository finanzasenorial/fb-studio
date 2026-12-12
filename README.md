# FB Studio — nube

Este proyecto publica en tus páginas de Facebook, todos los días, sin que tu PC esté prendida. Por cada página hace 10 videos al día.

**Cómo trabaja.** GitHub corre `run.py` cada 30 minutos. En cada corrida:

1. Revisa si hay una publicación programada en los próximos 50 minutos.
2. Si la hay, elige el siguiente video de la pestaña de canales de la página.
3. Lo descarga y le recorta la intro.
4. Quita los CTA:
   - Si son **hablados**, corta el tramo completo.
   - Si son **visuales**, congela la imagen y deja la narración.
   - Si el letrero está **fijo** casi todo el video, hace un poco de zoom y difumina lo que quede.
5. Arma la plantilla 1:1, espera a la hora programada y publica tres cosas:
   - la **imagen** (post con el título),
   - el **reel** (video completo),
   - la **historia** (los primeros 60 s).

**Horarios.** Hay una publicación por hora como mínimo cada 40 minutos, entre las 9:00 y las 23:00. El sistema aprende de las interacciones qué horarios convienen más.

## Secretos (Settings → Secrets and variables → Actions)
- `YT_COOKIES`: las cookies (formato Netscape) de la cuenta de YouTube desechable.
- `FB_TOKENS`: `{"pagina1": {"page_id": "...", "token": "..."}}`, con el token de página de larga duración.

## Archivos
- `config/paginas.json`: las páginas, su pestaña de canales, la palabra, los colores y la bandera. Lo escribe la app FB Studio.
- `estado/hoy.json`: el progreso del día. Lo leen la app y Muse.
- `estado/alertas.json`: las fallas, para que Muse avise.
- `estado/<página>/`: el plan de horarios, los videos usados, las publicaciones y lo que el sistema aprendió.
- `muse/worker.js`: el conector MCP para Muse (Cloudflare Worker).

## Desarrollo

- Código en `fbstudio/` (descarga, edición, control de calidad, publicación, analítica) y `run.py` (orquestador).
- Pruebas automáticas en `tests/` con `pytest`; corren en GitHub en cada cambio y cada semana (flujo **Pruebas**).
- Para correrlas en local: `pip install -r requirements.txt pytest` y luego `python -m pytest -q`.
- Los cambios se anotan en `CHANGELOG.md`.
