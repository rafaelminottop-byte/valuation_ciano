"""Valuation com crescimento projetado (segundo formato, ao lado do método original).

Usa o MESMO motor do método Ciano (valuation_engine); só muda de onde vem o crescimento da fase 1:
em vez do +10% padrão, vem do que a empresa vem entregando (histórico) e do que os analistas
esperam. Não muda TMA, retorno-alvo nem a fase 2.
"""
from __future__ import annotations


def _limitar(g: float | None, teto: float) -> float | None:
    if g is None:
        return None
    return max(0.0, min(g, teto))


def crescimento_analistas(ano_atual: float | None, prox_ano: float | None) -> float | None:
    """Média dos crescimentos esperados para o ano atual e o próximo (os que existirem)."""
    vals = [g for g in (ano_atual, prox_ano) if g is not None]
    return sum(vals) / len(vals) if vals else None


def montar_cenarios_crescimento(g_historico: float | None, g_analistas: float | None,
                                g_fase_2: float, teto: float) -> dict:
    """Cenários {nome: {crescimento_fase_1, crescimento_fase_2}} pelo crescimento projetado.

    'Histórico' = o que a empresa vem entregando; 'Analistas' = o que o mercado espera;
    'Misto' = a média dos dois (só quando existem os dois). Tudo limitado entre 0 e `teto`
    (crescimento acima disso por 5 anos seguidos raramente se sustenta).
    """
    h, a = _limitar(g_historico, teto), _limitar(g_analistas, teto)
    out = {}
    if h is not None:
        out["histórico"] = h
    if h is not None and a is not None:
        out["misto"] = (h + a) / 2
    if a is not None:
        out["analistas"] = a
    return {nome: {"crescimento_fase_1": g, "crescimento_fase_2": g_fase_2} for nome, g in out.items()}


MIN_ANALISTAS_BR = 5  # abaixo disso a "expectativa do mercado" é pouco confiável


def crescimento_cvm(anos: dict, campo: str, janela: int) -> float | None:
    """Crescimento anual composto de `campo` nos últimos `janela` anos do histórico da CVM
    ({ano: {campo: valor}}). None se faltar uma das pontas ou se alguma não for positiva."""
    from mercado_eua import cagr_serie

    serie = {int(a): v.get(campo) for a, v in (anos or {}).items() if v.get(campo) is not None}
    if not serie:
        return None
    fim = max(serie)
    ini = fim - janela
    if ini not in serie:
        return None
    return cagr_serie({ini: serie[ini], fim: serie[fim]})


def menor_crescimento(*valores: float | None) -> float | None:
    """O mais conservador entre os valores que existirem."""
    vals = [v for v in valores if v is not None]
    return min(vals) if vals else None


def buscar_analistas_b3(ticker: str, minimo: int = MIN_ANALISTAS_BR) -> dict:
    """Crescimento do lucro por ação esperado pelos analistas para um papel da B3 (Yahoo).
    Só devolve um ano se houver pelo menos `minimo` analistas."""
    import yfinance as yf

    out = {"ano_atual": None, "prox_ano": None, "n": None}
    try:
        t = yf.Ticker(ticker.strip().upper() + ".SA").earnings_estimate
    except Exception:  # noqa: BLE001
        return out
    ns = []
    for periodo, chave in (("0y", "ano_atual"), ("+1y", "prox_ano")):
        try:
            g, n = float(t.loc[periodo, "growth"]), int(t.loc[periodo, "numberOfAnalysts"])
        except Exception:  # noqa: BLE001
            continue
        ns.append(n)
        if g == g and n >= minimo:
            out[chave] = g
    out["n"] = max(ns) if ns else None
    return out
