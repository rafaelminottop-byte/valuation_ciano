from mercado_eua import cagr_serie
from valuation_crescimento import crescimento_analistas, montar_cenarios_crescimento


def test_cagr_serie():
    assert abs(cagr_serie({2022: 100.0, 2024: 121.0}) - 0.10) < 1e-9
    assert cagr_serie({2024: 100.0}) is None
    assert cagr_serie({2022: -5.0, 2024: 10.0}) is None


def test_crescimento_analistas_media_e_faltas():
    assert abs(crescimento_analistas(0.6, 0.4) - 0.5) < 1e-9
    assert crescimento_analistas(None, 0.4) == 0.4
    assert crescimento_analistas(None, None) is None


def test_cenarios_limitam_pelo_teto_e_misto():
    c = montar_cenarios_crescimento(0.20, 0.60, 0.05, teto=0.30)
    assert c["histórico"]["crescimento_fase_1"] == 0.20
    assert c["analistas"]["crescimento_fase_1"] == 0.30
    assert abs(c["misto"]["crescimento_fase_1"] - 0.25) < 1e-9
    assert all(v["crescimento_fase_2"] == 0.05 for v in c.values())


def test_cenarios_sem_historico():
    c = montar_cenarios_crescimento(None, 0.2, 0.05, teto=0.30)
    assert list(c) == ["analistas"]


def test_crescimento_cvm_janela_e_pontas():
    from valuation_crescimento import crescimento_cvm, menor_crescimento

    anos = {"2020": {"ebit": 100.0}, "2025": {"ebit": 161.051}}
    assert abs(crescimento_cvm(anos, "ebit", 5) - 0.10) < 1e-4
    assert crescimento_cvm(anos, "ebit", 10) is None
    assert crescimento_cvm({"2020": {"ebit": -1.0}, "2025": {"ebit": 5.0}}, "ebit", 5) is None
    assert menor_crescimento(None, 0.2, 0.1) == 0.1
    assert menor_crescimento(None, None) is None


def test_analistas_b3_exige_minimo(monkeypatch):
    import pandas as pd
    import yfinance as yf

    from valuation_crescimento import buscar_analistas_b3

    tabela = pd.DataFrame({"growth": [0.1, 0.2], "numberOfAnalysts": [9, 2]}, index=["0y", "+1y"])
    monkeypatch.setattr(yf, "Ticker", lambda t: type("T", (), {"earnings_estimate": tabela})())
    r = buscar_analistas_b3("WEGE3")
    assert r == {"ano_atual": 0.1, "prox_ano": None, "n": 9}
