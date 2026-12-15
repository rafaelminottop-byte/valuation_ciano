"""Testes da base TTM (soma dos 4 últimos trimestres) do mercado americano."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mercado_eua import _fluxo_recente, _linha_ttm


def _df(linhas: dict, datas: list[str]) -> pd.DataFrame:
    """Demonstrativo no formato do yfinance: linhas = contas, colunas = datas."""
    return pd.DataFrame(linhas, index=pd.to_datetime(datas)).T


ANUAL = _df({"EBIT": [20.0, 25.0]}, ["2024-11-03", "2025-11-02"])


class TestTTM(unittest.TestCase):
    def test_soma_4_trimestres_mais_recentes(self):
        q = _df({"EBIT": [5.0, 10.0, 12.0, 14.0, 18.0]},
                ["2025-11-02", "2026-02-01", "2026-05-03", "2026-08-02", "2026-11-01"])
        tk = SimpleNamespace(financials=ANUAL, quarterly_financials=q)
        self.assertAlmostEqual(_linha_ttm(tk, ["EBIT"]), 54.0)   # 10+12+14+18, ignora o 5
        fluxo, serie, periodo = _fluxo_recente(tk, ["EBIT"])
        self.assertAlmostEqual(fluxo, 54.0)
        self.assertEqual(periodo, "TTM")
        self.assertEqual(serie, {2024: 20.0, 2025: 25.0})        # série anual preservada

    def test_lacuna_volta_para_anual(self):
        q = _df({"EBIT": [10.0, None, 14.0, 18.0]},
                ["2026-02-01", "2026-05-03", "2026-08-02", "2026-11-01"])
        tk = SimpleNamespace(financials=ANUAL, quarterly_financials=q)
        fluxo, _, periodo = _fluxo_recente(tk, ["EBIT"])
        self.assertAlmostEqual(fluxo, 25.0)
        self.assertEqual(periodo, "anual 2025")

    def test_menos_de_4_trimestres_volta_para_anual(self):
        q = _df({"EBIT": [14.0, 18.0]}, ["2026-08-02", "2026-11-01"])
        tk = SimpleNamespace(financials=ANUAL, quarterly_financials=q)
        self.assertEqual(_fluxo_recente(tk, ["EBIT"])[2], "anual 2025")

    def test_sem_trimestral_volta_para_anual(self):
        tk = SimpleNamespace(financials=ANUAL, quarterly_financials=pd.DataFrame())
        self.assertAlmostEqual(_fluxo_recente(tk, ["EBIT"])[0], 25.0)
        tk2 = SimpleNamespace(financials=ANUAL)                   # atributo ausente
        self.assertAlmostEqual(_fluxo_recente(tk2, ["EBIT"])[0], 25.0)

    def test_usa_segundo_nome_de_linha(self):
        q = _df({"Operating Income": [1.0, 2.0, 3.0, 4.0]},
                ["2026-02-01", "2026-05-03", "2026-08-02", "2026-11-01"])
        tk = SimpleNamespace(financials=ANUAL, quarterly_financials=q)
        self.assertAlmostEqual(_linha_ttm(tk, ["EBIT", "Operating Income"]), 10.0)


if __name__ == "__main__":
    unittest.main()
