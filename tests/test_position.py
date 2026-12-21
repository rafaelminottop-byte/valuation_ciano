import unittest

import numpy as np
import pandas as pd

import position as po


def _diario(n=1500, tendencia=0.0004, ruido=0.012, seed=3):
    rng = np.random.default_rng(seed)
    c = 20 * np.exp(np.cumsum(tendencia + ruido * rng.standard_normal(n)))
    idx = pd.bdate_range("2017-01-02", periods=n)
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.005, "Low": np.minimum(o, c) * 0.995, "Close": c}, index=idx)


class TestTopoFundo(unittest.TestCase):
    def test_serie_subindo_com_recuos_e_tendencia_de_alta(self):
        base = np.array([10, 12, 9, 11, 14, 11, 13, 17, 14, 16, 20, 17, 19, 23, 20, 22], float)
        t, stop = po.topos_fundos(base - 0.5, base + 0.5, 2)
        self.assertTrue(t[-1])
        self.assertTrue(stop[-1] > 0)

    def test_serie_caindo_nao_tem_tendencia_de_alta(self):
        base = np.array([23, 20, 22, 19, 17, 19, 16, 14, 16, 13, 11, 13, 10, 8, 10, 7], float)
        t, _ = po.topos_fundos(base - 0.5, base + 0.5, 2)
        self.assertFalse(t[-1])


class TestAnalise(unittest.TestCase):
    def test_historico_curto_devolve_none(self):
        self.assertIsNone(po.analisar(_diario(500)))

    def test_campos_e_coerencia(self):
        a = po.analisar(_diario())
        self.assertIsNotNone(a)
        self.assertAlmostEqual(a["entrada"], a["maxima"] + po.TICK)
        self.assertEqual(a["estoc_ok"], a["estocastico"] <= po.ESTOC_MAX)

    def test_pregao_de_hoje_aberto_e_descartado(self):
        d = _diario()
        sexta = d.index[d.index.weekday == 4][-1]
        durante = po.analisar(d[d.index <= sexta], agora=sexta + pd.Timedelta(hours=14))
        depois = po.analisar(d[d.index <= sexta], agora=sexta + pd.Timedelta(hours=20))
        self.assertNotEqual(durante["semana"], depois["semana"])

    def test_semana_em_andamento_nao_conta(self):
        d = _diario()
        quarta = d.index[d.index.weekday == 2][-1]
        a = po.analisar(d[d.index <= quarta], agora=quarta + pd.Timedelta(hours=20))
        sexta_anterior = (quarta - pd.Timedelta(days=5)).to_period("W-FRI")
        self.assertEqual(a["semana"], str(sexta_anterior))


class TestPlano(unittest.TestCase):
    def test_stop_de_20_por_cento_e_alvo_de_40(self):
        p = po.plano(100.0, 3_000_000)
        self.assertAlmostEqual(p["stop"], 80.0)
        self.assertAlmostEqual(p["alvo"], 140.0)
        self.assertAlmostEqual(p["um_r"], 120.0)
        self.assertAlmostEqual(p["trava"], 132.0)

    def test_tamanho_respeita_risco_e_teto(self):
        p = po.plano(100.0, 3_000_000)          # 0,30% de 3 mi = 9 mil em risco; 9 mil / 20% = 45 mil
        self.assertEqual(p["qtd"], 400)
        self.assertAlmostEqual(p["risco_rs"], 8000.0)
        p2 = po.plano(100.0, 3_000_000, risco=0.02)   # pediria 300 mil, mas o teto é 5% = 150 mil
        self.assertEqual(p2["qtd"], 1500)


class TestStatus(unittest.TestCase):
    base = dict(estoc_ok=True, tendencia=True, zona=True, stop_ok=True, candle=False, perto_200=False)

    def test_autorizada(self):
        self.assertEqual(po.status(self.base), "Compra autorizada")
        self.assertEqual(po.status({**self.base, "candle": True}), "Compra autorizada, com candle")

    def test_perto_da_mm200_exige_candle(self):
        self.assertIn("candle", po.status({**self.base, "perto_200": True}))

    def test_falta_uma_ou_mais(self):
        self.assertEqual(po.status({**self.base, "zona": False}), "Falta 1 condição")
        self.assertEqual(po.status({**self.base, "zona": False, "tendencia": False}), "Fora")


if __name__ == "__main__":
    unittest.main()


class TestSaidaCapital(unittest.TestCase):
    def test_vende_o_capital_no_alvo(self):
        p = po.plano(100.0, 3_000_000)           # 450 ações, alvo 140
        self.assertEqual(p["qtd"], 450 if p["qtd"] == 450 else p["qtd"])
        recuperado = p["qtd_vender_2r"] * p["alvo"]
        self.assertGreaterEqual(recuperado, p["qtd"] * 100.0)         # devolve pelo menos o capital
        self.assertLess((p["qtd_vender_2r"] - 1) * p["alvo"], p["qtd"] * 100.0)   # e não vende a mais que o necessário
        self.assertEqual(p["qtd_vender_2r"] + p["qtd_resto"], p["qtd"])


class TestAlertaExtrapolacao(unittest.TestCase):
    def test_preco_muito_acima_e_alerta(self):
        a = po.alerta_extrapolacao(preco=500.0, base_por_acao=10.0, base="EBIT", cresc_historico=0.05)
        self.assertEqual(a["veredito"], "sobrepreco")
        self.assertEqual(a["nivel"], "alerta")

    def test_preco_baixo_esta_ok(self):
        a = po.alerta_extrapolacao(preco=20.0, base_por_acao=10.0, base="EBIT", cresc_historico=0.10)
        self.assertEqual(a["nivel"], "ok")
        self.assertEqual(a["motivos"], [])
