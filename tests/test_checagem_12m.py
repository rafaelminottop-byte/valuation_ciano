import unittest

from fundamentus_scraper import ler_demonstrativo, problemas_12m

_HTML = """<span class="txt">Dados demonstrativos de resultados</span>
<span class="txt">Últimos 12 meses</span><span class="txt">Últimos 3 meses</span>
<span class="txt">Receita Líquida</span><span class="txt">{r12}</span>
<span class="txt">Receita Líquida</span><span class="txt">{r3}</span>
<span class="txt">EBIT</span><span class="txt">{e12}</span>
<span class="txt">EBIT</span><span class="txt">{e3}</span>
<span class="txt">Lucro Líquido</span><span class="txt">-203.304.000</span>
<span class="txt">Lucro Líquido</span><span class="txt">990.745.000</span>"""


class TestChecagem12m(unittest.TestCase):
    def test_le_pares_12m_3m(self):
        d = ler_demonstrativo(_HTML.format(r12="1.136.420.000", r3="7.069.370.000",
                                           e12="496.752.000", e3="1.891.040.000"))
        self.assertEqual(d["receita"], (1_136_420_000.0, 7_069_370_000.0))
        self.assertEqual(d["lucro"], (-203_304_000.0, 990_745_000.0))

    def test_caso_tim_e_marcado(self):
        d = ler_demonstrativo(_HTML.format(r12="1.136.420.000", r3="7.069.370.000",
                                           e12="496.752.000", e3="1.891.040.000"))
        self.assertEqual(len(problemas_12m(d)), 2)

    def test_empresa_normal_passa(self):
        d = ler_demonstrativo(_HTML.format(r12="28.000.000.000", r3="7.100.000.000",
                                           e12="6.500.000.000", e3="1.800.000.000"))
        self.assertEqual(problemas_12m(d), [])

    def test_pagina_sem_bloco(self):
        self.assertEqual(ler_demonstrativo("<html>nada</html>"), {})
        self.assertEqual(problemas_12m({}), [])


if __name__ == "__main__":
    unittest.main()
