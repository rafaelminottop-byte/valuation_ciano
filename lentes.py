"""
Leitura reversa do valuation — "o que o preço de hoje já embute".

Em vez de perguntar "qual o preço justo?", pergunta na ordem inversa:
- ``crescimento_implicito``: fixada a TMA, qual crescimento perpétuo do lucro o
  preço atual embute (modelo de Gordon sobre o LPA).
- ``tma_implicita_lucro``: fixado um crescimento, qual TMA o mercado exige para
  o preço atual, pela ótica do LUCRO (fórmula fechada de Gordon).
- ``tma_implicita_ebit``: idem, mas pela ótica do EBIT (resolvido no motor Ciano
  por bissecção).

A razão ``tma_implicita_ebit / tma_implicita_lucro`` é um detector de
alavancagem: perto de 1, o EBIT pertence ao acionista e as duas óticas
convergem (empresa pouco endividada); muito acima de ~2, a dívida distorce o
EBIT e a leitura por EBIT (e o upside que ela gera) não é confiável — use o lucro.
"""

from valuation_engine import PREMISSAS_PADRAO, calcular_valuation_completo

# Acima desta razão entre as TMAs implícitas, considera-se que a alavancagem
# distorce o método por EBIT (as óticas divergem).
RAZAO_ALAVANCAGEM = 2.0


def crescimento_implicito(preco: float, lpa: float, tma: float) -> float | None:
    """Crescimento perpétuo do lucro embutido no preço (Gordon: P = LPA(1+g)/(TMA-g)).

    Resolve g: g = (P·TMA − LPA) / (P + LPA). Devolve None sem lucro positivo.
    """
    if not preco or preco <= 0 or lpa is None or lpa <= 0:
        return None
    return (preco * tma - lpa) / (preco + lpa)


def tma_implicita_lucro(preco: float, lpa: float, crescimento: float) -> float | None:
    """TMA que o preço implica pela ótica do lucro (Gordon): TMA = LPA(1+g)/P + g."""
    if not preco or preco <= 0 or lpa is None or lpa <= 0:
        return None
    return lpa * (1 + crescimento) / preco + crescimento


def tma_implicita_ebit(
    ebit_por_acao: float,
    preco: float,
    cenario: dict,
    retorno_alvo: float = None,
    tma_max: float = 6.0,
    conversao_ebit_lucro: float = None,
) -> float | None:
    """TMA que faz o valuation por EBIT (motor Ciano) igualar o preço atual.

    ``cenario`` = {crescimento_fase_1, crescimento_fase_2}. Bissecção em [2%, tma_max].
    Devolve None se nem ``tma_max`` derrubar o valor justo até o preço (sinal de
    EBIT muito grande frente ao preço — tipicamente empresa muito alavancada).
    """
    if not preco or preco <= 0 or not ebit_por_acao or ebit_por_acao <= 0:
        return None
    retorno_alvo = retorno_alvo if retorno_alvo is not None else PREMISSAS_PADRAO["retorno_alvo_pl"]

    def justo(tma: float) -> float:
        r = calcular_valuation_completo(
            ticker="_", ebit_atual=ebit_por_acao, acoes_em_circulacao=1.0,
            preco_atual=preco, tma=tma, retorno_alvo=retorno_alvo, cenarios={"c": cenario},
            conversao_ebit_lucro=conversao_ebit_lucro,
        )
        return r["resultados"]["c"].valuation_final_por_acao

    lo, hi = 0.02, tma_max
    if justo(hi) > preco:  # nem a TMA máxima derruba o justo até o preço
        return None
    for _ in range(70):
        meio = (lo + hi) / 2
        if justo(meio) > preco:
            lo = meio
        else:
            hi = meio
    return (lo + hi) / 2


def leitura_reversa(
    preco: float,
    ebit_por_acao: float,
    lpa: float,
    cenario: dict,
    tma: float,
    retorno_alvo: float = None,
    base: str = "EBIT",
) -> dict:
    """Consolida as lentes reversas para uma empresa.

    Devolve {crescimento_implicito, tma_lucro, tma_ebit, razao, alavancada}.
    ``razao`` = tma_ebit/tma_lucro (None se alguma faltar); ``alavancada`` True
    quando a razão passa de RAZAO_ALAVANCAGEM (ou tma_ebit não converge).
    """
    g_perp = cenario.get("crescimento_fase_2", 0.0)
    tma_lucro = tma_implicita_lucro(preco, lpa, g_perp)
    from valuation_engine import conversao_por_base
    tma_ebit = tma_implicita_ebit(ebit_por_acao, preco, cenario, retorno_alvo,
                                  conversao_ebit_lucro=conversao_por_base(base))
    razao = (tma_ebit / tma_lucro) if (tma_ebit and tma_lucro) else None
    alavancada = (tma_ebit is None) or (razao is not None and razao > RAZAO_ALAVANCAGEM)
    return {
        "crescimento_implicito": crescimento_implicito(preco, lpa, tma),
        "tma_lucro": tma_lucro,
        "tma_ebit": tma_ebit,
        "razao": razao,
        "alavancada": alavancada,
    }


def crescimento_fase1_implicito(
    preco: float,
    base_por_acao: float,
    tma: float,
    crescimento_fase_2: float,
    retorno_alvo: float = None,
    g_min: float = -0.5,
    g_max: float = 1.5,
    anos_fase_1: int = None,
    anos_fase_2: int = None,
    conversao_ebit_lucro: float = None,
) -> float | None:
    """Crescimento anual da fase 1 (5 anos) que faz o motor Ciano dar exatamente o preço de hoje.

    Mesmas premissas do valuation (TMA, fase 2, 6%); só o crescimento da fase 1 é a incógnita.
    ``base_por_acao`` = LPA (linha do lucro) ou EBIT por ação (linha do EBIT).
    Devolve None sem base positiva ou se o preço estiver fora do alcance de [g_min, g_max].
    """
    if not preco or preco <= 0 or not base_por_acao or base_por_acao <= 0:
        return None
    retorno_alvo = retorno_alvo if retorno_alvo is not None else PREMISSAS_PADRAO["retorno_alvo_pl"]

    def justo(g: float) -> float:
        cen = {"c": {"crescimento_fase_1": g, "crescimento_fase_2": crescimento_fase_2}}
        r = calcular_valuation_completo(ticker="_", ebit_atual=base_por_acao, acoes_em_circulacao=1.0,
                                        preco_atual=preco, tma=tma, retorno_alvo=retorno_alvo, cenarios=cen,
                                        anos_fase_1=anos_fase_1, anos_fase_2=anos_fase_2,
                                        conversao_ebit_lucro=conversao_ebit_lucro)
        return r["resultados"]["c"].valuation_final_por_acao

    lo, hi = g_min, g_max
    if justo(lo) > preco or justo(hi) < preco:
        return None
    for _ in range(70):            # o valor justo sobe com o crescimento: bissecção
        meio = (lo + hi) / 2
        if justo(meio) < preco:
            lo = meio
        else:
            hi = meio
    return (lo + hi) / 2


def leitura_crescimento(g_implicito: float | None, g_historico: float | None, folga: float = 0.03) -> str | None:
    """Compara o crescimento que o preço exige com o histórico (em fração). None se faltar algum."""
    if g_implicito is None or g_historico is None:
        return None
    if g_implicito > g_historico + folga:
        return "acima"       # o preço aposta em aceleração
    if g_implicito < g_historico - folga:
        return "abaixo"      # o preço pede menos do que a empresa entregou
    return "parecido"
