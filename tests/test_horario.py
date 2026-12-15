"""Varias páginas pueden publicar a la misma hora o a horas distintas."""
import threading
import time

from fbstudio import horario


def test_misma_hora_o_desfase(tmp_path, monkeypatch):
    monkeypatch.setattr(horario, "ESTADO", tmp_path)
    p1 = horario.plan_del_dia("pagina1", "2027-01-05", 10)
    p2 = horario.plan_del_dia("pagina2", "2027-01-05", 10)                 # misma hora
    p3 = horario.plan_del_dia("pagina3", "2027-01-05", 10, desfase=15)     # horas distintas
    h = lambda p: [s["hora"][11:16] for s in p["slots"]]
    assert h(p1) == h(p2) and h(p1)[0] == "09:00"
    assert h(p3)[0] == "09:15"


def test_paginas_en_paralelo(monkeypatch):
    import run
    vistos = []

    def falso(pg, tok, cookies, now, forzar=False, solo_preparar=False):
        vistos.append((pg["id"], time.monotonic()))
        time.sleep(0.5)
    monkeypatch.setattr(run, "turno_pagina", falso)
    monkeypatch.setattr(run, "tokens", lambda: {})
    monkeypatch.setattr(run, "cookies_file", lambda: None)
    monkeypatch.setattr(run, "vigilar_oracle", lambda: None)
    monkeypatch.setattr(run.estado, "archivar_dia", lambda: None)
    monkeypatch.setattr(run.avisos, "reporte_si_toca", lambda *a: None)
    monkeypatch.setattr(run, "leer_json", lambda p, d=None: [{"id": "pagina1"}, {"id": "pagina2"}, {"id": "pagina3"}])
    t0 = time.monotonic()
    run.tick()
    assert sorted(v[0] for v in vistos) == ["pagina1", "pagina2", "pagina3"]
    assert time.monotonic() - t0 < 1.2          # en paralelo, no 1.5 s en fila


def test_candado_estado(tmp_path, monkeypatch):
    from fbstudio import estado
    monkeypatch.setattr(estado, "HOY", tmp_path / "hoy.json")
    hs = [threading.Thread(target=lambda: [estado.sumar("p", "reels") for _ in range(50)]) for _ in range(4)]
    [h.start() for h in hs]; [h.join() for h in hs]
    assert estado._hoy()["paginas"]["p"]["reels"] == 200


def test_aviso_del_horario_al_crearse(tmp_path, monkeypatch):
    import run
    enviados = []
    monkeypatch.setattr(run.avisos, "enviar", lambda t, x, tipo=None: enviados.append((t, x)))
    plan = {"slots": [{"hora": "2027-01-05T14:00:00-06:00"}, {"hora": "2027-01-05T14:40:00-06:00"}]}
    run.avisar_horario({"id": "pagina1", "nombre": "Página 1"}, plan)
    assert "14:00" in enviados[0][1] and "14:40" in enviados[0][1]
    assert "Próximo video programado a las 14:00" in run.proximo_txt(plan["slots"])
    assert "medianoche" in run.proximo_txt([])


def test_a_tiempo_no_recorre_una_hora():
    import run
    from datetime import datetime
    base = "2027-01-05T{}:00-06:00"
    plan = {"slots": [{"hora": base.format(h), "estado": e} for h, e in
                      (("14:00", "publicado"), ("14:40", "pendiente"), ("15:20", "pendiente"))]}
    run.recorrer_horarios(plan, datetime.fromisoformat(base.format("14:05")), datetime.fromisoformat(base.format("14:00")))
    assert plan["slots"][1]["hora"][11:16] == "14:45" and plan["slots"][2]["hora"][11:16] == "15:25"
    plan = {"slots": [{"hora": base.format(h), "estado": e} for h, e in
                      (("14:00", "publicado"), ("14:40", "pendiente"), ("15:20", "pendiente"))]}
    run.recorrer_horarios(plan, datetime.fromisoformat(base.format("14:30")), datetime.fromisoformat(base.format("14:00")))
    assert plan["slots"][1]["hora"][11:16] == "15:30"     # salió tarde: 1 h después
