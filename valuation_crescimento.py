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
