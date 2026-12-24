"""Detección de reels quitados o bloqueados por Facebook."""
from fbstudio import publicar


class R:
    def __init__(self, j): self.j = j
    def json(self): return self.j


def _con(monkeypatch, j):
    monkeypatch.setattr(publicar.requests, "get", lambda *a, **k: R(j))


def test_revision_reel(monkeypatch):
    _con(monkeypatch, {"status": {"video_status": "ready"}, "published": True})
    assert publicar.revision_reel("1", "t")[0] == "ok"
    _con(monkeypatch, {"error": {"code": 100, "error_subcode": 33, "message": "Object does not exist"}})
    assert publicar.revision_reel("1", "t")[0] == "eliminado"       # tampoco da estadísticas
    resp = iter([{"error": {"code": 100, "error_subcode": 33}}, {"data": []}])
    monkeypatch.setattr(publicar.requests, "get", lambda *a, **k: R(next(resp)))
    assert publicar.revision_reel("1", "t")[0] == "ok"             # sigue dando estadísticas: no se quitó
    _con(monkeypatch, {"status": {"video_status": "ready"}, "published": False})
    assert publicar.revision_reel("1", "t")[0] == "bloqueado"
    _con(monkeypatch, {"status": {"video_status": "ready", "copyright_check_status": {"matches_found": True}}, "published": True})
    assert publicar.revision_reel("1", "t")[0] == "reclamo"
    _con(monkeypatch, {"error": {"code": 190, "message": "token"}})
    assert publicar.revision_reel("1", "t")[0] is None


def test_avisa_una_vez(tmp_path, monkeypatch):
    import run
    from fbstudio.util import ahora
    monkeypatch.setattr(run, "ESTADO", tmp_path)
    (tmp_path / "p").mkdir()
    h = ahora().isoformat()
    run.escribir_json(tmp_path / "p" / "publicaciones.json", [{"hora": h, "reel": "9", "titulo": "x", "canal": "c"}])
    monkeypatch.setattr(run.publicar, "revision_reel", lambda v, t: ("eliminado", "ya no existe"))
    fallas = []
    monkeypatch.setattr(run.avisos, "falla", lambda pid, m: fallas.append(m))
    run.revisar_retirados({"id": "p"}, {"token": "t"})
    run.revisar_retirados({"id": "p"}, {"token": "t"})
    assert len(fallas) == 1 and "quitó" in fallas[0]
    assert run.leer_json(tmp_path / "p" / "publicaciones.json")[0]["retirado"]["estado"] == "eliminado"


def test_titulo_extranjero():
    from fbstudio.elegir import titulo_extranjero
    assert titulo_extranjero("MÙA HOA GẠO ĐỎ RỰC TRỜI")
    assert titulo_extranjero("Новости дня")
    assert not titulo_extranjero("⏱️ 20 MINUTOS con Trump y Sheinbaum: ¿qué se LLEVÓ México? 🇲🇽")
    assert not titulo_extranjero("La Niña y el pingüino ¡Increíble!")


def test_cuenta_regresiva():
    from fbstudio.elegir import cuenta_regresiva
    assert cuenta_regresiva("MEXÍCO HOY") == "M-As9fiuYI0"
    assert cuenta_regresiva("México Hoy ") == "M-As9fiuYI0"
    assert cuenta_regresiva("México al Frente") is None
