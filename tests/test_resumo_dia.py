import resumo_dia as rd
from datetime import datetime


def test_formatos():
    assert rd.fmt_num(5.7432, 2, "R$ ") == "R$ 5,74"
    assert rd.fmt_num(166695, 0) == "166.695"
    assert rd.fmt_pct(0.69) == "+0,69%"
    assert rd.fmt_pct(-1.5) == "-1,50%"


def test_periodo():
    assert rd.periodo_sugerido(datetime(2026, 12, 14, 8)) == "manha"
    assert rd.periodo_sugerido(datetime(2026, 12, 14, 18)) == "fim"


def test_altas_baixas_ordena(monkeypatch):
    import indices_b3
    monkeypatch.setattr(indices_b3, "componentes", lambda i: {"tickers": ["AAA3", "BBB3", "CCC3"]})
    fake = {"AAA3.SA": {"preco": 1, "var_pct": 3.0, "data": "11/12"},
            "BBB3.SA": {"preco": 1, "var_pct": -2.0, "data": "11/12"},
            "CCC3.SA": {"preco": 1, "var_pct": 0.5, "data": "10/12"},  # parado: ignorado
            "^BVSP": {"preco": 100, "var_pct": 0.1, "data": "11/12"}}
    monkeypatch.setattr(rd, "variacoes", lambda t: dict(fake))
    monkeypatch.setattr(rd, "_cache_gravar", lambda *a, **k: None)
    r = rd.altas_e_baixas(1, usar_cache=False)
    assert r["altas"][0]["ticker"] == "AAA3" and r["baixas"][0]["ticker"] == "BBB3"
    assert r["sobem"] == 1 and r["caem"] == 1
