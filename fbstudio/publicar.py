"""Publicación en la página de Facebook con la Graph API.

- Imagen: post de foto con el título.
- Reel: el video completo. Hasta 90 s va por la API de Reels; más largo se sube como video de la
  página (Meta muestra todos los videos como reels).
- Historia: video de 60 s como historia de la página.
"""
import os
import time
from pathlib import Path

import requests

VER = os.environ.get("GRAPH_VER", "v24.0")
G = f"https://graph.facebook.com/{VER}"
RU = f"https://rupload.facebook.com/video-upload/{VER}"


class ErrorFacebook(Exception):
    pass


def _ok(r):
    try:
        j = r.json()
    except Exception:
        raise ErrorFacebook(f"HTTP {r.status_code}: {r.text[:300]}")
    if r.status_code >= 400 or "error" in j:
        e = j.get("error", {})
        raise ErrorFacebook(f"{e.get('message', r.text[:300])} (código {e.get('code')})")
    return j


def foto(page_id, token, imagen: Path, texto: str):
    with open(imagen, "rb") as f:
        j = _ok(requests.post(f"{G}/{page_id}/photos", data={"caption": texto, "published": "true",
                                                             "access_token": token},
                              files={"source": (imagen.name, f, "image/jpeg")}, timeout=300))
    return j.get("post_id") or j.get("id")


def _rupload(video_id, token, archivo: Path):
    size = archivo.stat().st_size
    with open(archivo, "rb") as f:
        _ok(requests.post(f"{RU}/{video_id}", data=f, timeout=3600, headers={
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)}))


def reel_corto(page_id, token, archivo: Path, texto: str):
    j = _ok(requests.post(f"{G}/{page_id}/video_reels", data={"upload_phase": "start", "access_token": token}, timeout=120))
    vid = j["video_id"]
    _rupload(vid, token, archivo)
    _ok(requests.post(f"{G}/{page_id}/video_reels", data={
        "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED", "description": texto,
        "access_token": token}, timeout=300))
    return vid


def video_largo(page_id, token, archivo: Path, texto: str, chunk_reintentos=3):
    """Subida reanudable por partes a /videos (para videos de cualquier duración)."""
    size = archivo.stat().st_size
    j = _ok(requests.post(f"{G}/{page_id}/videos", data={"upload_phase": "start", "file_size": size,
                                                         "access_token": token}, timeout=120))
    ses, vid = j["upload_session_id"], j["video_id"]
    a, b = int(j["start_offset"]), int(j["end_offset"])
    with open(archivo, "rb") as f:
        while a < b:
            f.seek(a)
            chunk = f.read(b - a)
            for intento in range(chunk_reintentos):
                try:
                    j = _ok(requests.post(f"{G}/{page_id}/videos", data={
                        "upload_phase": "transfer", "upload_session_id": ses, "start_offset": a,
                        "access_token": token}, files={"video_file_chunk": ("chunk", chunk)}, timeout=600))
                    break
                except Exception:
                    if intento == chunk_reintentos - 1:
                        raise
                    time.sleep(5 * (intento + 1))
            a, b = int(j["start_offset"]), int(j["end_offset"])
    _ok(requests.post(f"{G}/{page_id}/videos", data={
        "upload_phase": "finish", "upload_session_id": ses, "description": texto, "title": texto[:250],
        "published": "true", "access_token": token}, timeout=300))
    return vid


def reel(page_id, token, archivo: Path, texto: str, dur: float):
    if 3 <= dur <= 90:
        return reel_corto(page_id, token, archivo, texto)
    return video_largo(page_id, token, archivo, texto)


def historia(page_id, token, archivo: Path):
    j = _ok(requests.post(f"{G}/{page_id}/video_stories", data={"upload_phase": "start", "access_token": token}, timeout=120))
    vid = j["video_id"]
    _rupload(vid, token, archivo)
    j = _ok(requests.post(f"{G}/{page_id}/video_stories", data={
        "upload_phase": "finish", "video_id": vid, "access_token": token}, timeout=300))
    return j.get("post_id") or vid


def metricas(obj_id, token):
    """Interacciones de una publicación (para aprender los mejores horarios)."""
    try:
        j = _ok(requests.get(f"{G}/{obj_id}", params={
            "fields": "reactions.summary(total_count),comments.summary(total_count),shares",
            "access_token": token}, timeout=60))
        r = j.get("reactions", {}).get("summary", {}).get("total_count", 0)
        c = j.get("comments", {}).get("summary", {}).get("total_count", 0)
        s = (j.get("shares") or {}).get("count", 0)
        return r + c + 2 * s
    except Exception:
        return None


def vistas_video(video_id, token):
    """Reproducciones de un video o reel (toma la métrica más alta que Facebook entregue)."""
    mejor = None
    for metrica in ("total_video_views", "fb_reels_total_plays", "blue_reels_play_count"):
        try:
            j = _ok(requests.get(f"{G}/{video_id}/video_insights", params={
                "metric": metrica, "access_token": token}, timeout=60))
        except Exception:
            continue
        for d in j.get("data", []):
            v = (d.get("values") or [{}])[0].get("value")
            if isinstance(v, (int, float)) and (mejor is None or v > mejor):
                mejor = int(v)
    if mejor is None:
        try:
            j = _ok(requests.get(f"{G}/{video_id}", params={"fields": "views", "access_token": token}, timeout=60))
            if isinstance(j.get("views"), int):
                mejor = j["views"]
        except Exception:
            pass
    return mejor


def seguidores(page_id, token):
    try:
        j = _ok(requests.get(f"{G}/{page_id}", params={"fields": "followers_count,fan_count",
                                                        "access_token": token}, timeout=60))
        return j.get("followers_count") or j.get("fan_count")
    except Exception:
        return None


def estado_video(video_id, token):
    """'ready' | 'processing' | 'error' (o None si no se pudo consultar)."""
    try:
        j = _ok(requests.get(f"{G}/{video_id}", params={"fields": "status", "access_token": token}, timeout=60))
        return (j.get("status") or {}).get("video_status")
    except Exception:
        return None


def revision_reel(video_id, token):
    """Revisa si un reel publicado sigue visible en Facebook.
    Devuelve (estado, detalle): estado = 'ok' | 'eliminado' | 'bloqueado' | 'reclamo' | None (no se pudo saber)."""
    try:
        r = requests.get(f"{G}/{video_id}", params={"fields": "status,published", "access_token": token}, timeout=60)
        j = r.json()
    except Exception:
        return None, ""
    if "error" in j:
        e = j["error"]
        msg = e.get("message", "")
        # 100/33: el objeto ya no existe (Facebook lo quitó o se borró)
        if e.get("code") == 100 and (e.get("error_subcode") == 33 or "does not exist" in msg):
            # Los videos largos (subidos por /videos) a veces no dejan leer esos campos aunque sigan publicados:
            # si todavía entrega estadísticas, sigue en Facebook (no es falla).
            try:
                ins = requests.get(f"{G}/{video_id}/video_insights", params={"metric": "total_video_views",
                                   "access_token": token}, timeout=60).json()
                if "error" not in ins:
                    return "ok", ""
            except Exception:
                return None, ""
            return "eliminado", "Facebook ya no lo tiene (quitado o borrado)"
        return None, msg[:120]
    st = j.get("status") or {}
    vs = st.get("video_status")
    cc = st.get("copyright_check_status") or {}
    if vs in ("error", "expired"):
        return "bloqueado", f"estado del video: {vs}"
    if j.get("published") is False and vs == "ready":
        return "bloqueado", "ya no está publicado (oculto o bloqueado)"
    if cc.get("matches_found") or str(cc.get("status", "")).lower() in ("blocked", "violation"):
        return "reclamo", "reclamo de derechos de autor"
    return "ok", ""
