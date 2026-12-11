import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

import placar_ibov as pl


def _painel(selic, risco, n=72):
    idx = pd.period_range("2015-01", periods=n, freq="M")
    return pd.DataFrame({"ibov": 100.0, "selic": selic, "risco": risco, "cdi": 0.01}, index=idx)


class TestSinais(unittest.TestCase):
    def test_tres_sinais_a_favor_viram_venda(self):
        p = _painel([10.0] * 66 + [12.0] * 6, [300.0] * 66 + [150.0] * 6)
        fluxo = pd.Series(100.0, index=p.index)
        s = pl.calcular_sinais(p, fluxo, pd.Series(50.0, index=p.index))
        self.assertEqual(int(s["nota"].iloc[-1]), 3)
        self.assertEqual(int(s["posicao"].iloc[-1]), pl.VENDA)

    def test_estocastico_baixo_veta_a_venda(self):
        p = _painel([10.0] * 66 + [12.0] * 6, [300.0] * 66 + [150.0] * 6)
        s = pl.calcular_sinais(p, pd.Series(100.0, index=p.index), pd.Series(10.0, index=p.index))
        self.assertTrue(bool(s["veto"].iloc[-1]))
        self.assertEqual(int(s["posicao"].iloc[-1]), pl.NEUTRO)

    def test_nenhum_sinal_aceso_fica_do_lado_da_compra(self):
        p = _painel(10.0, 200.0)
        s = pl.calcular_sinais(p, pd.Series(-100.0, index=p.index), pd.Series(50.0, index=p.index))
        self.assertEqual(int(s["nota"].iloc[-1]), 0)
        self.assertEqual(int(s["posicao"].iloc[-1]), pl.COMPRA)

    def test_fluxo_do_proprio_mes_nao_entra(self):
        p = _painel(10.0, 200.0)
        fluxo = pd.Series(-100.0, index=p.index)
        fluxo.iloc[-1] = 1_000_000.0          # só seria conhecido no mês seguinte
        s = pl.calcular_sinais(p, fluxo, pd.Series(50.0, index=p.index))
        self.assertFalse(bool(s["estrangeiro_entrando"].iloc[-1]))


def _precos(valores, inicio="2020-01-02", minimas=None):
    c = pd.Series(valores, index=pd.bdate_range(inicio, periods=len(valores)), dtype=float)
    abertura = c.shift(1).fillna(c.iloc[0])
    d = pd.DataFrame({"Open": abertura, "Close": c})
    d["High"] = d[["Open", "Close"]].max(axis=1)
    d["Low"] = d[["Open", "Close"]].min(axis=1) if minimas is None else minimas
    return d


def _meses(valores, inicio="2019-12"):
    return pd.Series(valores, index=pd.period_range(inicio, periods=len(valores), freq="M"))


class TestSimular(unittest.TestCase):
    def test_sinal_do_mes_fechado_vale_no_mes_seguinte(self):
        r = pl.simular(_meses([pl.COMPRA]), _precos([100.0] * 10), _meses([0.01]), inicio="2020-01")
        self.assertEqual(r["atual"]["posicao"], pl.COMPRA)
        self.assertAlmostEqual(r["atual"]["stop"], 90.0)

    def test_queda_no_meio_da_semana_que_volta_nao_aciona(self):
        minimas = [100.0, 100.0, 89.0] + [100.0] * 7
        r = pl.simular(_meses([pl.COMPRA]), _precos([100.0] * 10, minimas=minimas), _meses([0.01]), inicio="2020-01")
        self.assertEqual(r["atual"]["posicao"], pl.COMPRA)

    def test_stop_na_hora_aciona_no_meio_do_dia_mesmo_fechando_acima(self):
        minimas = [100.0, 100.0, 86.0] + [100.0] * 7
        r = pl.simular(_meses([pl.COMPRA]), _precos([100.0] * 10, minimas=minimas), _meses([0.01]), inicio="2020-01")
        self.assertEqual(r["atual"]["posicao"], pl.NEUTRO)
        self.assertEqual(r["atual"]["stop_atingido"]["data"], "2020-01-06")

    def test_stop_tira_da_operacao_e_nao_reentra_com_o_mesmo_sinal(self):
        precos = _precos([100.0] + [85.0] * 40)
        r = pl.simular(_meses([pl.COMPRA, pl.COMPRA, pl.COMPRA]), precos, _meses([0.01] * 3), inicio="2020-01")
        self.assertEqual(r["atual"]["posicao"], pl.NEUTRO)
        self.assertEqual(r["operacoes"], 1)
        self.assertEqual(r["atual"]["stop_atingido"]["posicao"], pl.COMPRA)

    def test_entra_de_novo_se_o_placar_muda_e_volta(self):
        precos = _precos([100.0] + [85.0] * 80)
        sinais = _meses([pl.COMPRA, pl.NEUTRO, pl.COMPRA, pl.COMPRA])
        r = pl.simular(sinais, precos, _meses([0.01] * 4), inicio="2020-01")
        self.assertEqual(r["operacoes"], 2)
        self.assertEqual(r["atual"]["posicao"], pl.COMPRA)
        self.assertAlmostEqual(r["atual"]["entrada"], 85.0)


class TestRiscoCauda(unittest.TestCase):
    def test_perda_muda_de_lado_na_venda(self):
        precos = _precos([100.0] * 300 + [80.0] + [80.0] * 5)["Close"]
        compra = pl.risco_cauda(precos, pl.COMPRA, inicio="2020-01-01")["1 dia"]
        venda = pl.risco_cauda(precos, pl.VENDA, inicio="2020-01-01")["1 dia"]
        self.assertAlmostEqual(compra["pior"], 20.0)
        self.assertAlmostEqual(venda["pior"], 0.0)


class TestStopERegistro(unittest.TestCase):
    def test_stop_de_compra_e_de_venda(self):
        self.assertAlmostEqual(pl.nivel_stop(pl.COMPRA, 100.0), 90.0)
        self.assertAlmostEqual(pl.nivel_stop(pl.VENDA, 100.0), 115.0)
        self.assertAlmostEqual(pl.nivel_stop(pl.COMPRA, 100.0, na_hora=True), 87.0)
        self.assertAlmostEqual(pl.nivel_stop(pl.VENDA, 100.0, na_hora=True), 118.0)
        self.assertIsNone(pl.nivel_stop(pl.NEUTRO, 100.0))

    def test_registro_nao_sobrescreve_a_semana(self):
        r = {"data": "2026-12-10", "ibov": 165000.0,
             "atual": {"posicao": pl.COMPRA, "stop": 160500.0, "stop_hora": 155000.0, "stop_atingido": None},
             "regra": {"nota": 0}, "previa": {"nota": 1, "sinais": {}}}
        with tempfile.TemporaryDirectory() as d:
            arq = Path(d) / "reg.json"
            self.assertEqual(pl.registrar(r, date(2026, 12, 7), arq)["status"], "gravado")
            self.assertEqual(pl.registrar(r, date(2026, 12, 11), arq)["status"], "ja_existia")
            self.assertEqual(pl.ler_registro(arq)[0]["nota_previa"], 1)


if __name__ == "__main__":
    unittest.main()
