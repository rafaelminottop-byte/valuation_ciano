"""POSITION — triagem semanal do método Mograbi.

Responde, para cada ação da lista: no último candle semanal fechado, a compra estaria
autorizada? Se sim, onde fica a ordem, o stop, os alvos e o tamanho da posição.

Regras (confirmadas por Rafael em dez/2026, ver backtest em E:\\Projetos\\mograbi_backtest):
  1. Estocástico lento (8, uma linha) no MENSAL, até 65, autoriza a compra.
  2. Tendência de alta no MENSAL: os dois últimos topos e fundos ascendentes (pivô de 2
     meses de cada lado, olhando só o mês anterior ao do sinal).
  3. Local: a mínima do candle semanal de sinal fica até 3% acima da MM20 e acima da MM200
     (médias semanais aritméticas). Padrão de candle é preferencial.
  4. Entrada: ordem stop 1 tick acima da máxima do candle de sinal, válida na semana seguinte.
  5. Stop técnico = mínima do último fundo semanal (pivô de 3 semanas). Se ficar a mais de 20%
     da entrada, a operação está fora; senão o stop vai para 20% e o alvo (2R) para 40%.
  6. Gestão (regra simples, decidida por Rafael em 21/12/2026): stop fixo em 20% até o alvo; no 2R
     vende só o capital investido (volta para a renda fixa) e o lucro que sobra fica na carteira.
     O resíduo só sai se a empresa deixar de ser boa ou se o valuation ficar insustentável (caso
     Magalu), por decisão e não por média móvel. Sem zero a zero e sem trava em 1,6R.
  7. Tamanho: valor em risco ÷ distância até o stop (padrão 0,30% do patrimônio, teto 5%).

É triagem, não recomendação: o reteste dessas regras não bateu o CDI no Brasil.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import placar_ibov

ESTOC_MAX = 65.0
PIVO_MENSAL = 2
PIVO_SEMANAL = 3
TOL_MM20 = 0.03
PERTO_MM200 = 0.012       # até 1,2% da MM200 só vale com padrão de candle
STOP_MAX = 0.20
STOP_MIN = 0.01
ALVO_R = 2.0
TRAVA_80 = 0.8            # (não usada na regra atual; mantida para o histórico dos testes)
TICK = 0.01
RISCO_PADRAO = 0.003
TETO_PADRAO = 0.05
LOTE = 100


def topos_fundos(minimas: np.ndarray, maximas: np.ndarray, p: int) -> tuple[np.ndarray, np.ndarray]:
    """Tendência de alta e mínima desde o último fundo, barra a barra.

    Fundo/topo = barra mais extrema entre ``p`` barras de cada lado, confirmada ``p`` barras
    depois. Tendência = dois últimos topos e dois últimos fundos ascendentes e o preço sem
    perder o último fundo.
    """
    n = len(minimas)
    eh_fundo, eh_topo = np.zeros(n, bool), np.zeros(n, bool)
    for i in range(p, n - p):
        eh_fundo[i] = minimas[i] == minimas[i - p:i + p + 1].min()
        eh_topo[i] = maximas[i] == maximas[i - p:i + p + 1].max()
    fundos, topos = np.flatnonzero(eh_fundo), np.flatnonzero(eh_topo)
    tendencia, stop_pivo = np.zeros(n, bool), np.full(n, np.nan)
    for i in range(n):
        a = np.searchsorted(fundos, i - p, side="right")
        b = np.searchsorted(topos, i - p, side="right")
        if a >= 1:
            stop_pivo[i] = minimas[fundos[a - 1]:i + 1].min()
        if a >= 2 and b >= 2:
            l1, l2 = minimas[fundos[a - 2]], minimas[fundos[a - 1]]
            h1, h2 = maximas[topos[b - 2]], maximas[topos[b - 1]]
            tendencia[i] = (l2 > l1) and (h2 > h1) and stop_pivo[i] >= l2
    return tendencia, stop_pivo


def agrupar(diario: pd.DataFrame, freq: str) -> pd.DataFrame:
    """Candles semanais (``W-FRI``) ou mensais (``M``) a partir do diário."""
    chave = diario.index.to_period(freq)
    g = diario.groupby(chave).agg(Open=("Open", "first"), High=("High", "max"), Low=("Low", "min"),
                                  Close=("Close", "last"), ultimo=("Close", lambda s: s.index[-1]))
    return g


def padrao_candle(w: pd.DataFrame) -> pd.Series:
    """Padrões preferenciais: elefante, bottom tail, red bar take-out e topping tail take-out."""
    corpo, amp = (w.Close - w.Open).abs(), (w.High - w.Low)
    verde = w.Close > w.Open
    elefante = verde & (corpo >= 0.7 * amp) & (amp >= 1.5 * amp.rolling(10).mean().shift(1))
    cauda = ((np.minimum(w.Open, w.Close) - w.Low) >= 2 * corpo) & ((w.Close - w.Low) >= amp * 2 / 3) & (amp > 0)
    ab, fe, ma = w.Open.shift(1), w.Close.shift(1), w.High.shift(1)
    red_take = (fe < ab) & verde & (w.Close > ma)
    topo_take = ((ma - np.maximum(ab, fe)) >= 2 * (fe - ab).abs()) & verde & (w.Close > ma)
    return elefante | cauda | red_take | topo_take


def analisar(diario: pd.DataFrame, agora: pd.Timestamp | None = None) -> dict | None:
    """Condições do último candle semanal fechado. ``None`` se faltar histórico.

    ``agora`` (horário de Brasília) serve para descartar o pregão do dia enquanto a B3 não
    fechou: o candle parcial não é sinal.
    """
    d = diario[["Open", "High", "Low", "Close"]].dropna()
    d = d[(d > 0).all(axis=1)]
    agora = agora if agora is not None else pd.Timestamp.now(tz="America/Sao_Paulo").tz_localize(None)
    if len(d) and d.index[-1].normalize() == agora.normalize() and agora.hour < 19:
        d = d.iloc[:-1]
    if len(d) < 1100:
        return None
    sem = agrupar(d, "W-FRI")
    # a semana em andamento (última barra sem sexta-feira) ainda não é sinal
    if sem["ultimo"].iloc[-1].weekday() < 4:
        sem = sem.iloc[:-1]
    if len(sem) < 205:
        return None
    mes = agrupar(d, "M")
    mm20 = sem.Close.rolling(20).mean()
    mm200 = sem.Close.rolling(200, min_periods=200).mean()
    i = len(sem) - 1
    sinal = sem.iloc[i]

    estoc = placar_ibov.estocastico_lento(mes[["High", "Low", "Close"]])
    estoc_atual = float(estoc.iloc[-1])
    tend_m, _ = topos_fundos(mes.Low.values, mes.High.values, PIVO_MENSAL)
    tend_m = pd.Series(tend_m, index=mes.index).shift(1)
    mes_sinal = pd.Period(sinal["ultimo"], "M")
    tendencia = bool(tend_m.get(mes_sinal, False)) if mes_sinal in tend_m.index else False
    _, stop_pivo = topos_fundos(sem.Low.values, sem.High.values, PIVO_SEMANAL)

    m20, m200 = float(mm20.iloc[i]), float(mm200.iloc[i])
    minima = float(sinal.Low)
    zona = bool(minima <= m20 * (1 + TOL_MM20) and minima > m200) if not np.isnan(m20 + m200) else False
    candle = bool(padrao_candle(sem).iloc[i])
    perto_200 = bool(minima <= m200 * (1 + PERTO_MM200)) if not np.isnan(m200) else False

    entrada = float(sinal.High) + TICK
    pivo = float(stop_pivo[i]) if not np.isnan(stop_pivo[i]) else np.nan
    dist_tec = (entrada - (pivo - TICK)) / entrada if not np.isnan(pivo) else np.nan
    stop_ok = bool(not np.isnan(dist_tec) and STOP_MIN <= dist_tec <= STOP_MAX)

    return {
        "semana": str(sem.index[i]), "fechamento": float(sinal.Close), "maxima": float(sinal.High),
        "minima": minima, "estocastico": estoc_atual, "estoc_ok": bool(estoc_atual <= ESTOC_MAX),
        "tendencia": tendencia, "zona": zona, "mm20": m20, "mm200": m200,
        "candle": candle, "perto_200": perto_200, "entrada": entrada, "dist_tecnica": dist_tec, "stop_ok": stop_ok,
        "pivo": pivo,
    }


def plano(entrada: float, patrimonio: float, risco: float = RISCO_PADRAO, teto: float = TETO_PADRAO) -> dict:
    """Stop em 20%, alvos, tamanho e quantidade. Posição = valor em risco ÷ distância até o stop."""
    stop = entrada * (1 - STOP_MAX)
    r = entrada - stop
    valor = min(patrimonio * risco / STOP_MAX, patrimonio * teto)
    qtd = int(valor // entrada // LOTE * LOTE)
    alvo = entrada + ALVO_R * r
    vender_2r = int(-(-qtd * entrada // alvo))      # ações que devolvem o capital investido no alvo (arredonda para cima)
    return {"qtd_vender_2r": vender_2r, "qtd_resto": qtd - vender_2r,
            "stop": stop, "r": r, "um_r": entrada + r, "trava": entrada + TRAVA_80 * ALVO_R * r,
            "alvo": entrada + ALVO_R * r, "valor": qtd * entrada, "qtd": qtd,
            "risco_rs": qtd * r, "peso": qtd * entrada / patrimonio if patrimonio else 0.0}


def status(a: dict) -> str:
    """Resumo em uma palavra das condições (stop incluso)."""
    base = a["estoc_ok"] and a["tendencia"] and a["zona"] and a["stop_ok"]
    if base and a["perto_200"] and not a["candle"]:
        return "Perto da MM200: falta o candle"
    if base and a["candle"]:
        return "Compra autorizada, com candle"
    if base:
        return "Compra autorizada"
    falta = sum(not a[c] for c in ("estoc_ok", "tendencia", "zona", "stop_ok"))
    return "Falta 1 condição" if falta == 1 else "Fora"


# Lista inicial: empresas que passaram na triagem "muito boas" em algum momento de 2017–2024
# (base até dez/2024; refazer quando a base de balanços for atualizada). Editável na aba.
UNIVERSO_PADRAO = (
    "WEGE3 RENT3 EQTL3 LREN3 RADL3 HYPE3 CMIG4 CPFE3 SHUL4 FLRY3 GRND3 LCAM3 TOTS3 MDIA3 CPLE6 "
    "SAPR4 TRIS3 ENBR3 ABEV3 ALUP11 DIRR3 EGIE3 EUCA4 MULT3 LOGN3 PFRM3 PNVL3 CVCB3 NEOE3 TGMA3 "
    "UGPA3 CIEL3 LINX3 UNIP6"
).split()


def baixar(tickers: list[str], anos: int = 10) -> dict[str, pd.DataFrame]:
    """Preços diários (Open, High, Low, Close) do Yahoo, ticker a ticker, sem ajuste de dividendos."""
    import yfinance as yf

    saida = {}
    for tk in tickers:
        for _ in range(2):
            try:
                d = yf.Ticker(f"{tk}.SA").history(period=f"{anos}y", interval="1d", auto_adjust=False)
                if len(d):
                    d.index = pd.to_datetime(d.index).tz_localize(None)
                    saida[tk] = d[["Open", "High", "Low", "Close"]]
                    break
            except Exception:  # noqa: BLE001 — o Yahoo falha de vez em quando; tenta de novo
                continue
    return saida


def triagem(precos: dict[str, pd.DataFrame], tickers: list[str]) -> tuple[pd.DataFrame, list[str]]:
    """Uma linha por ação com as condições; devolve também quem ficou sem dados suficientes."""
    linhas, sem_dados = [], []
    for tk in tickers:
        a = analisar(precos[tk]) if tk in precos else None
        if a is None:
            sem_dados.append(tk)
            continue
        a["ticker"], a["status"] = tk, status(a)
        linhas.append(a)
    return pd.DataFrame(linhas), sem_dados


def alerta_extrapolacao(preco: float, base_por_acao: float, base: str = "EBIT",
                        cresc_historico: float | None = None) -> dict:
    """O valuation ainda sustenta o preço? Sinais para quem segura o resíduo da posição.

    Usa as premissas e os cenários padrão do motor Ciano e olha dois sinais:
      1. sobrepreço: o preço está acima do cenário otimista;
      2. extrapolação: o crescimento que o preço exige (fase 1) passa o histórico da receita em mais de 3 pontos
         (ou não existe crescimento possível que justifique o preço).
    Devolve {'nivel': 'ok'|'atencao'|'alerta', 'faixa', 'veredito', 'g_implicito', 'leitura', 'motivos'}.
    """
    from lentes import crescimento_fase1_implicito, leitura_crescimento
    from valuation_engine import (CENARIOS_PADRAO, PREMISSAS_PADRAO, calcular_valuation_completo,
                                  conversao_por_base)

    conv = conversao_por_base(base)
    res = calcular_valuation_completo(ticker="_", ebit_atual=base_por_acao, acoes_em_circulacao=1.0,
                                      preco_atual=preco, conversao_ebit_lucro=conv)
    g_imp = crescimento_fase1_implicito(preco, base_por_acao, PREMISSAS_PADRAO["tma"],
                                        CENARIOS_PADRAO["intermediario"]["crescimento_fase_2"],
                                        conversao_ebit_lucro=conv)
    leitura = leitura_crescimento(g_imp, cresc_historico)
    motivos = []
    if res["veredito"] == "sobrepreco":
        motivos.append("o preço está acima do cenário otimista do valuation")
    if g_imp is None:
        motivos.append("nenhum crescimento razoável justifica o preço de hoje")
    elif leitura == "acima":
        motivos.append(f"o preço exige crescer {g_imp * 100:.0f}% ao ano, acima do histórico "
                       f"({cresc_historico * 100:.0f}% ao ano)")
    nivel = "alerta" if (res["veredito"] == "sobrepreco" and (g_imp is None or leitura == "acima")) else (
        "atencao" if motivos else "ok")
    return {"nivel": nivel, "faixa": res["faixa_valuation"], "veredito": res["veredito"],
            "g_implicito": g_imp, "leitura": leitura, "motivos": motivos}
