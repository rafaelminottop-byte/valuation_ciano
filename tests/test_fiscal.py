"""Testes das funções puras do módulo fiscal (sem acesso à rede)."""

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fiscal as fs


class TestContas(unittest.TestCase):
    def test_primario_estabilizador(self):
        # dívida 80, juros 8% do PIB (i = 10%), PIB real 2%, deflator 4% -> n = 6,08%
        n = 1.02 * 1.04 - 1
        esperado = 80 * (0.10 - n) / (1 + n)
        self.assertAlmostEqual(fs.primario_estabilizador(80, 8, 2, 4), esperado)

    def test_crescimento_alto_dispensa_superavit(self):
        self.assertLess(fs.primario_estabilizador(80, 4, 3, 4), 0)

    def test_sem_dado_devolve_none(self):
        self.assertIsNone(fs.primario_estabilizador(None, 8, 2, 4))

    def test_taylor_na_meta_e_neutro_mais_meta(self):
        self.assertAlmostEqual(fs.selic_taylor(3.0, juro_neutro=5.0), 8.0)

    def test_taylor_reage_1_5_a_expectativa(self):
        self.assertAlmostEqual(fs.selic_taylor(4.0) - fs.selic_taylor(3.0), 1.5)

    def test_inflacao_implicita_fisher(self):
        self.assertAlmostEqual(fs.inflacao_implicita(14.0, 7.0), (1.14 / 1.07 - 1) * 100)

    def test_peso_do_horizonte(self):
        self.assertEqual(fs.peso_t2_horizonte(3), 0.0)    # março: 18 meses à frente cai em t+1
        self.assertAlmostEqual(fs.peso_t2_horizonte(12), 0.5)
        self.assertAlmostEqual(fs.peso_t2_horizonte(9), 0.25)


class TestCurva(unittest.TestCase):
    def test_interpola_e_nao_extrapola(self):
        dia = pd.DataFrame({"anos": [1.5, 3.0, 6.0], "taxa": [13.0, 14.0, 15.0]})
        c = fs.curva_no_prazo(dia, prazos=(1, 2, 5, 10))
        self.assertIsNone(c[1])
        self.assertIsNone(c[10])
        self.assertAlmostEqual(c[2], 13.0 + 0.5 / 1.5)
        self.assertAlmostEqual(c[5], 14.0 + 2 / 3)


class TestDecomposicao(unittest.TestCase):
    def _series(self, choque_domestico=0.0):
        rng = np.random.default_rng(0)
        idx = pd.bdate_range("2024-01-01", periods=400)
        d_ust = rng.normal(0, 0.05, len(idx))
        d_dxy = rng.normal(0, 0.4, len(idx))
        ruido = rng.normal(0, 0.01, len(idx))
        d_br = 0.8 * d_ust + 0.05 * d_dxy + ruido
        d_br[-30:] += choque_domestico / 30           # choque doméstico nos últimos 30 pregões
        ust = pd.Series(4 + np.cumsum(d_ust), index=idx)
        dxy = pd.Series(100 * np.exp(np.cumsum(d_dxy) / 100), index=idx)
        br = pd.Series(12 + np.cumsum(d_br), index=idx)
        return br, ust, dxy

    def test_recupera_a_sensibilidade_ao_treasury(self):
        r = fs.decompor_juro_longo(*self._series(), janela=250, acumular=60)
        self.assertAlmostEqual(r["beta_ust"], 0.8, delta=0.05)
        self.assertLess(abs(r["domestico"]), 0.15)

    def test_isola_choque_domestico(self):
        r = fs.decompor_juro_longo(*self._series(choque_domestico=0.6), janela=250, acumular=60)
        self.assertAlmostEqual(r["domestico"], 0.6, delta=0.15)
        self.assertAlmostEqual(r["total"], r["mundo"] + r["dolar"] + r["domestico"] + r["deriva"], places=6)

    def test_historico_curto_devolve_none(self):
        br, ust, dxy = self._series()
        self.assertIsNone(fs.decompor_juro_longo(br.iloc[:100], ust, dxy))


class TestLeitura(unittest.TestCase):
    def test_estados_e_veredito(self):
        r = {"fiscal": {"esforco_faltante": 3.0, "focus_divida_rev": 0.5},
             "copom": {"desvio_meta_t2": 1.0},
             "curva": {"decomposicao": {"domestico": -0.5}, "implicita_5a_var": 0.0}}
        e = fs.estados(r)
        self.assertEqual(e["esforco"], "aperta")
        self.assertEqual(e["premio"], "alivia")
        self.assertEqual(e["implicita"], "neutro")
        self.assertEqual(fs.veredito(e), ("aperta", 2))

    def test_leitura_copom(self):
        r = {"copom": {"ipca_horizonte": 4.0, "selic": 13.75, "ipca_t1": 5.0}}
        lc = fs.leitura_copom(r, juro_neutro=5.0)
        self.assertAlmostEqual(lc["taylor"], 5 + 4 + 0.5)
        self.assertAlmostEqual(lc["acima_da_regra"], 13.75 - 9.5)


if __name__ == "__main__":
    unittest.main()
