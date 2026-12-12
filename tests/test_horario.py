"""Dos páginas no deben preparar videos a la misma hora."""
import json

from fbstudio import horario


def test_desfase_y_ocupados(tmp_path, monkeypatch):
    monkeypatch.setattr(horario, "ESTADO", tmp_path)
    p1 = horario.plan_del_dia("pagina1", "2027-01-05", 10)
    p2 = horario.plan_del_dia("pagina2", "2027-01-05", 10, desfase=30)
    h1 = [s["hora"][11:16] for s in p1["slots"]]
    h2 = [s["hora"][11:16] for s in p2["slots"]]
    assert h1[0] == "09:00" and h2[0] == "09:30"
    assert not set(h1) & set(h2)


def test_aprendido_evita_horas_de_otra_pagina(tmp_path, monkeypatch):
    monkeypatch.setattr(horario, "ESTADO", tmp_path)
    fr = {str(h): {"n": 5, "suma": 50.0} for h in range(9, 24)}
    for pid in ("pagina1", "pagina2"):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "aprendizaje.json").write_text(json.dumps({"franjas": fr, "dias": 10}))
    p1 = horario.plan_del_dia("pagina1", "2027-01-06", 10)
    p2 = horario.plan_del_dia("pagina2", "2027-01-06", 10, desfase=30)
    m = lambda s: int(s["hora"][11:13]) * 60 + int(s["hora"][14:16])
    for a in p2["slots"]:
        assert all(abs(m(a) - m(b)) >= 20 for b in p1["slots"])
