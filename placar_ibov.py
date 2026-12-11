"""
Placar do Ibovespa: três sinais que dizem se o histórico está a favor da venda, neutro
ou a favor da compra do índice. Estudo de 12/2026, não é recomendação.

Sinais (os pontos se somam):
  +1  Selic mais alta que há 6 meses
  +1  investidor estrangeiro entrando nos últimos 3 meses publicados (euforia)
  +1  risco-país abaixo da mediana dos últimos 5 anos

Nota >= 2: a favor da venda. Nota <= 0: a favor da compra. Nota 1: neutro.
O sinal vale a partir do fechamento do mês; o mês em andamento é só prévia. Só o stop age no meio do mês: no fechamento da semana ou, se for maior, na hora.
Veto: com o estocástico lento mensal abaixo de 20, não há venda.

Havia um quarto sinal (-1 com o estrangeiro saindo em 12 meses). Saiu em 10/12/2026: quase não mudava
o resultado, não ajudava desde 2019 e não tinha lógica para quem usa.

Os sinais foram escolhidos com dados até 2012 e testados em 2013-2026; os cortes (+2 e 0)
vieram de uma tabela com o período inteiro. Só o registro ao vivo prova a regra.

Fontes: Ibovespa (Yahoo), Selic, CDI e risco-país (painel do preditor.py) e investimento
estrangeiro em ações do Banco Central (Ipeadata, BPAG12_ICPA12, publicado com ~1 mês de atraso).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import requests

BASE = Path(__file__).resolve().parent
ARQ_REGISTRO = BASE / "data" / "registro_placar.json"
URL_FLUXO = "http://www.ipeadata.gov.br/api/odata4/ValoresSerie(SERCODIGO='BPAG12_ICPA12')"

REGRAS_VERSAO = 1  # fechada em 10/12/2026: três sinais, sinal mensal, stop duplo
NOTA_VENDA = 2
NOTA_COMPRA = 0
VETO_ESTOCASTICO = 20.0
# Stop duplo: sai se o fechamento da semana passar do primeiro nível, ou na hora se tocar o segundo.
STOP_COMPRA = 0.10
STOP_VENDA = 0.15
STOP_COMPRA_HORA = 0.13
STOP_VENDA_HORA = 0.18
INICIO_TESTE = "2013-01"
CUSTO_TROCA = 0.001

VENDA, NEUTRO, COMPRA = -1, 0, 1
VEREDITOS = {VENDA: "A favor da venda", NEUTRO: "Neutro", COMPRA: "A favor da compra"}


# ---------------------------------------------------------------------------
# Cálculo (funções puras, sem rede)
# ---------------------------------------------------------------------------
def estocastico_lento(mensal: pd.DataFrame, periodo: int = 8, suavizacao: int = 3) -> pd.Series:
    """%K lento a partir de colunas High, Low e Close mensais."""
    minima = mensal["Low"].rolling(periodo).min()
    maxima = mensal["High"].rolling(periodo).max()
    return (100 * (mensal["Close"] - minima) / (maxima - minima)).rolling(suavizacao).mean()


def calcular_sinais(painel: pd.DataFrame, fluxo: pd.Series, estoc: pd.Series) -> pd.DataFrame:
    """Uma linha por mês com cada sinal, a nota e a posição da regra.

    ``painel`` tem índice mensal e as colunas ibov, risco, selic. ``fluxo`` é o saldo mensal
    do estrangeiro. No mês t só entra o fluxo até t-1 (o dado ainda não saiu antes disso).
    """
    idx = painel.index
    selic, risco = painel["selic"].ffill(), painel["risco"].ffill()

    def conhecido(janela: int) -> pd.Series:
        soma = fluxo.sort_index().rolling(janela).sum()
        soma.index = soma.index + 1
        return soma.reindex(soma.index.union(idx)).ffill().reindex(idx)

    s = pd.DataFrame(index=idx)
    s["selic_subindo"] = selic > selic.shift(6)
    s["estrangeiro_entrando"] = conhecido(3) > 0
    s["risco_baixo"] = risco < risco.rolling(60, min_periods=36).median()
    s["nota"] = (s["selic_subindo"].astype(int) + s["estrangeiro_entrando"].astype(int)
                 + s["risco_baixo"].astype(int))
    s["estocastico"] = estoc.reindex(idx)
    s["veto"] = (s["nota"] >= NOTA_VENDA) & (s["estocastico"] < VETO_ESTOCASTICO)
    s["posicao"] = NEUTRO
    s.loc[s["nota"] >= NOTA_VENDA, "posicao"] = VENDA
    s.loc[s["nota"] <= NOTA_COMPRA, "posicao"] = COMPRA
    s.loc[s["veto"], "posicao"] = NEUTRO
    return s


def nivel_stop(posicao: int, entrada: float, na_hora: bool = False) -> float | None:
    """Nível do stop: ``na_hora=False`` vale no fechamento da semana; ``True``, a qualquer momento."""
    if posicao == COMPRA:
        return entrada * (1 - (STOP_COMPRA_HORA if na_hora else STOP_COMPRA))
    if posicao == VENDA:
        return entrada * (1 + (STOP_VENDA_HORA if na_hora else STOP_VENDA))
    return None


def simular(posicao: pd.Series, diario: pd.DataFrame, cdi: pd.Series, inicio: str = INICIO_TESTE) -> dict:
    """A regra completa, dia a dia.

    O sinal do mês fechado vale durante o mês seguinte. Stop duplo: sai no fechamento da semana
    se passar do primeiro nível, ou na hora se a máxima ou a mínima do dia tocar o segundo (se o
    dia já abre além dele, sai na abertura). Depois do stop fica de fora até o placar mudar. ``posicao`` e ``cdi`` são mensais;
    ``diario`` tem Open, High, Low e Close. Vendido rende 2×CDI − Ibov.
    """
    fechamento = diario["Close"]
    meses = diario.index.to_period("M")
    dias = diario.index[meses >= pd.Period(inicio, "M")]
    pregoes = fechamento.groupby(meses).size()
    mes_atual = meses[-1]
    ultimo_da_semana = set(pd.Series(diario.index, index=diario.index)
                           .groupby(diario.index.to_period("W-FRI")).max())
    if diario.index[-1].weekday() < 4:      # semana ainda aberta: o fechamento ainda não conta
        ultimo_da_semana.discard(diario.index[-1])
    taxas = cdi.dropna()
    taxas = taxas[taxas.index < mes_atual]

    def cdi_do_dia(m) -> float:
        if m in taxas.index:
            return (1 + taxas[m]) ** (1 / pregoes[m]) - 1
        return (1 + taxas.iloc[-1]) ** (1 / 21) - 1

    ret = fechamento.pct_change()
    pos, bloqueado, entrada, data_entrada, parado = 0, None, None, None, None
    retornos, do_cdi, operacoes = [], [], []
    for dia in dias:
        m = dia.to_period("M")
        i = diario.index.get_loc(dia)
        anterior = float(fechamento.iloc[max(i - 1, 0)])
        quer = int(posicao.get(m - 1, 0))
        if bloqueado is not None and quer != bloqueado:
            bloqueado, parado = None, None
        alvo = 0 if quer == bloqueado else quer
        custo = 0.0
        if alvo != pos:
            custo = CUSTO_TROCA * abs(alvo - pos)
            pos = alvo
            if pos:
                entrada, data_entrada = anterior, diario.index[max(i - 1, 0)]
                operacoes.append(pos)
        c = cdi_do_dia(m)
        variacao = float(fechamento.iloc[i]) / anterior - 1
        saida = None
        if pos:
            stop = nivel_stop(pos, entrada, na_hora=True)
            abertura = float(diario["Open"].iloc[i])
            if pos == COMPRA and float(diario["Low"].iloc[i]) <= stop:
                saida = min(abertura, stop)
            elif pos == VENDA and float(diario["High"].iloc[i]) >= stop:
                saida = max(abertura, stop)
            else:
                stop = nivel_stop(pos, entrada)
                fecha = float(fechamento.iloc[i])
                if dia in ultimo_da_semana and ((pos == COMPRA and fecha <= stop)
                                                or (pos == VENDA and fecha >= stop)):
                    saida = fecha
            if saida is not None:
                variacao = saida / anterior - 1
        r = (variacao if pos > 0 else 2 * c - variacao if pos < 0 else c) - custo
        if saida is not None:
            r -= CUSTO_TROCA
            parado = {"posicao": pos, "data": dia.date().isoformat(), "stop": stop}
            bloqueado, pos = pos, 0
        retornos.append(r)
        do_cdi.append(c)

    def medir(r: pd.Series) -> dict:
        curva = (1 + r).cumprod()
        anos = len(r) / 252
        return {"ao_ano": float(curva.iloc[-1] ** (1 / anos) - 1) * 100,
                "pior_queda": float((curva / curva.cummax() - 1).min()) * 100}

    return {"regra": medir(pd.Series(retornos, index=dias)),
            "cdi": medir(pd.Series(do_cdi, index=dias)),
            "ibov": medir(ret.loc[dias]),
            "operacoes": len(operacoes),
            "atual": {"posicao": pos, "entrada": entrada if pos else None,
                      "data_entrada": data_entrada.date().isoformat() if pos else None,
                      "stop": nivel_stop(pos, entrada) if pos else None,
                      "stop_hora": nivel_stop(pos, entrada, True) if pos else None,
                      "stop_atingido": parado}}


def risco_cauda(fechamento: pd.Series, posicao: int, inicio: str = "1999-02-01") -> dict:
    """VaR e cauda histórica do lado da posição, em % do valor exposto (número positivo = perda).

    ``var99``: em 99 de cada 100 janelas a perda foi menor que isso. ``media_cauda``: perda média
    quando passou do VaR. ``pior``: a maior já vista. Janelas de 1 dia e de 5 pregões desde
    ``inicio``.
    """
    lado = -1 if posicao == VENDA else 1
    saida = {}
    for nome, janela in (("1 dia", 1), ("1 semana", 5)):
        perdas = (-lado * fechamento.pct_change(janela) * 100).dropna()
        longo = perdas[perdas.index >= pd.Timestamp(inicio)]
        var = float(longo.quantile(0.99))
        saida[nome] = {"var99": var, "media_cauda": float(longo[longo >= var].mean()),
                       "pior": float(longo.max()), "pior_data": longo.idxmax().date().isoformat()}
    return saida


# ---------------------------------------------------------------------------
# Coleta
# ---------------------------------------------------------------------------
def _fluxo_estrangeiro() -> pd.Series:
    r = requests.get(URL_FLUXO, timeout=60, verify=False)
    r.raise_for_status()
    s = pd.Series({pd.Period(x["VALDATA"][:7], "M"): x["VALVALOR"]
                   for x in r.json()["value"] if x.get("VALVALOR") is not None})
    if s.empty:
        raise RuntimeError("Série de investimento estrangeiro veio vazia (Ipeadata).")
    return s.sort_index()


def _ibov_diario() -> pd.DataFrame:
    import yfinance as yf

    d = yf.Ticker("^BVSP").history(period="max", interval="1d", auto_adjust=False)
    if d.empty:
        raise RuntimeError("Ibovespa indisponível no Yahoo agora.")
    d.index = pd.to_datetime(d.index).tz_localize(None)
    d = d[["Open", "High", "Low", "Close"]].dropna()
    return d[(d > 0).all(axis=1)]      # o Yahoo às vezes entrega o pregão do dia zerado


def calcular(hoje: date | None = None) -> dict:
    """Busca os dados e devolve o retrato de hoje mais o teste histórico."""
    import preditor

    hoje = hoje or date.today()
    painel = preditor._painel()
    fluxo = _fluxo_estrangeiro()
    diario = _ibov_diario()
    mensal = diario.groupby(diario.index.to_period("M")).agg({"High": "max", "Low": "min", "Close": "last"})
    s = calcular_sinais(painel, fluxo, estocastico_lento(mensal))

    atual = pd.Period(hoje, "M")
    fechado = s[s.index < atual]
    regra_mes = fechado.iloc[-1]          # último mês fechado: é o que vale agora
    previa = s.iloc[-1]                   # mês em andamento: só uma prévia
    fechamento = diario["Close"]
    completa = simular(fechado["posicao"], diario, painel["cdi"])
    so_vendas = simular(fechado["posicao"].clip(upper=0), diario, painel["cdi"])

    def retrato(linha) -> dict:
        return {"mes": str(linha.name), "nota": int(linha["nota"]), "posicao": int(linha["posicao"]),
                "veredito": VEREDITOS[int(linha["posicao"])], "veto": bool(linha["veto"]),
                "sinais": {c: bool(linha[c]) for c in
                           ("selic_subindo", "estrangeiro_entrando", "risco_baixo")}}

    return {
        "data": diario.index[-1].date().isoformat(),
        "ibov": float(fechamento.iloc[-1]),
        "regra": retrato(regra_mes),
        "previa": retrato(previa),
        "atual": completa["atual"],
        "estocastico": None if pd.isna(previa["estocastico"]) else float(previa["estocastico"]),
        "selic": float(painel["selic"].ffill().iloc[-1]),
        "risco": float(painel["risco"].ffill().iloc[-1]),
        "risco_mediana": float(painel["risco"].ffill().rolling(60, min_periods=36).median().iloc[-1]),
        "fluxo_3m": float(fluxo.iloc[-3:].sum()),
        "fluxo_ate": str(fluxo.index[-1]),
        "teste": {"Regra completa (com stops)": completa["regra"],
                  "Só as vendas (senão CDI)": so_vendas["regra"],
                  "CDI": completa["cdi"], "Ibovespa": completa["ibov"]},
        "operacoes": completa["operacoes"],
        # fora do mercado não há risco aberto: mostra o do lado da compra como referência
        "cauda": risco_cauda(fechamento, completa["atual"]["posicao"] or COMPRA),
    }


# ---------------------------------------------------------------------------
# Registro ao vivo (um por semana, nunca sobrescreve)
# ---------------------------------------------------------------------------
def ler_registro(arq: Path = ARQ_REGISTRO) -> list:
    try:
        return json.loads(Path(arq).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def registrar(r: dict, hoje: date | None = None, arq: Path = ARQ_REGISTRO) -> dict:
    hoje = hoje or date.today()
    ano, semana, _ = hoje.isocalendar()
    chave = f"{ano}-S{semana:02d}"
    reg = ler_registro(arq)
    for e in reg:
        if e["semana"] == chave:
            return {"status": "ja_existia", "entrada": e}
    pos = r["atual"]["posicao"]
    entrada = {"semana": chave, "gravado_em": hoje.isoformat(), "regras_versao": REGRAS_VERSAO,
               "data": r["data"], "ibov": round(r["ibov"]),
               "posicao_regra": VEREDITOS[pos] if pos else "Fora (CDI)",
               "nota_regra": r["regra"]["nota"], "stop": r["atual"]["stop"], "stop_hora": r["atual"]["stop_hora"],
               "stop_atingido": r["atual"]["stop_atingido"],
               "nota_previa": r["previa"]["nota"], "sinais_previa": r["previa"]["sinais"]}
    reg.append(entrada)
    Path(arq).write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"status": "gravado", "entrada": entrada}
