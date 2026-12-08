import unittest

from lentes import crescimento_fase1_implicito, leitura_crescimento
from valuation_engine import calcular_valuation_completo


class TestCrescimentoImplicito(unittest.TestCase):
    def _justo(self, base, g1, g2=0.023):
        r = calcular_valuation_completo("_", base, 1.0, 10.0, tma=0.14,
                                        cenarios={"c": {"crescimento_fase_1": g1, "crescimento_fase_2": g2}})
        return r["resultados"]["c"].valuation_final_por_acao

    def test_ida_e_volta(self):
        for g in (-0.05, 0.0, 0.10, 0.30):
            preco = self._justo(2.0, g)
            self.assertAlmostEqual(crescimento_fase1_implicito(preco, 2.0, 0.14, 0.023), g, places=6)

    def test_mais_caro_exige_mais_crescimento(self):
        a = crescimento_fase1_implicito(30.0, 2.0, 0.14, 0.023)
        b = crescimento_fase1_implicito(60.0, 2.0, 0.14, 0.023)
        self.assertGreater(b, a)

    def test_sem_base_ou_fora_do_alcance(self):
        self.assertIsNone(crescimento_fase1_implicito(30.0, None, 0.14, 0.023))
        self.assertIsNone(crescimento_fase1_implicito(30.0, -1.0, 0.14, 0.023))
        self.assertIsNone(crescimento_fase1_implicito(1e9, 0.01, 0.14, 0.023))

    def test_leitura(self):
        self.assertEqual(leitura_crescimento(0.30, 0.10), "acima")
        self.assertEqual(leitura_crescimento(0.05, 0.20), "abaixo")
        self.assertEqual(leitura_crescimento(0.11, 0.10), "parecido")
        self.assertIsNone(leitura_crescimento(None, 0.10))


if __name__ == "__main__":
    unittest.main()


class TestConversaoPorBase(unittest.TestCase):
    def test_lucro_nao_desconta_imposto_de_novo(self):
        from valuation_engine import conversao_por_base
        self.assertEqual(conversao_por_base("Lucro"), 1.0)
        self.assertEqual(conversao_por_base("EBIT"), 0.66)
        self.assertEqual(conversao_por_base(None), 0.66)

    def test_vivo_metodo_lpa_corrigido(self):
        from valuation_engine import conversao_por_base
        r = calcular_valuation_completo("VIVT3", 2.2219, 1.0, 34.84,
                                        conversao_ebit_lucro=conversao_por_base("Lucro"))
        self.assertAlmostEqual(r["resultados"]["intermediario"].valuation_final_por_acao, 31.23, delta=0.02)
