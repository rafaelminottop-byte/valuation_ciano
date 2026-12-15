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
