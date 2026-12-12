"""
Resumo do dia do mercado — versão "manhã" (antes das 9h) e "fim do dia" (após as 18h).

Tudo vem de fontes públicas e grátis:
- Cotações: Yahoo Finance (yfinance). Os ativos que negociam 24h (Brent, ouro,
  dólar, bitcoin...) mostram o último preço e a variação sobre o fechamento anterior.
- Maiores altas/baixas do Ibovespa: calculadas dos componentes do índice (B3) no Yahoo.
- Destaques: manchetes do Google News (não é texto escrito por nós — são títulos de
  veículos, com link).

Limites honestos: não existe fonte grátis do Ibovespa futuro nem da agenda econômica
do dia; por isso a manhã usa o fechamento do Ibov e os futuros de EUA, e a agenda
fica de fora.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import noticias as nt

CACHE_DIR = Path(__file__).resolve().parent / ".cache"
CACHE_TTL = 5 * 60  # 5 min: cotação não precisa ser mais fresca que isso

# (rótulo, ticker Yahoo, casas decimais, prefixo)
FUTUROS_EUA = [
    ("S&P 500 futuro", "ES=F", 0, ""),
    ("Nasdaq 100 futuro", "NQ=F", 0, ""),
]
BRASIL = [
    ("Ibovespa (último fechamento)", "^BVSP", 0, ""),
    ("Dólar (R$)", "USDBRL=X", 2, "R$ "),
]
GLOBAL_24H = [
    ("Petróleo Brent", "BZ=F", 2, "US$ "),
    ("Ouro", "GC=F", 0, "US$ "),
    ("Bitcoin", "BTC-USD", 0, "US$ "),
    ("Dólar global (DXY)", "DX-Y.NYB", 2, ""),
    ("Treasury 10 anos (%)", "^TNX", 2, ""),
    ("Cobre", "HG=F", 2, "US$ "),
    ("VIX (medo)", "^VIX", 1, ""),
]

# Buscas de manchetes para os destaques (Google News)
BUSCAS_DESTAQUES = {
    "manha": ["mercado financeiro hoje Ibovespa dólar", "Copom Selic inflação IPCA", "Wall Street petróleo juros"],
    "fim": ["Ibovespa fecha", "dólar fecha", "mercado financeiro balanço do dia"],
}


RUIDO = ("horóscopo", "horoscopo", "signo", "loteria", "mega-sena", "ao vivo (", "vasco",
         "flamengo", "corinthians", "palmeiras", "futebol", "copa do mundo", "netflix")
FONTES_RUIDO = ("lance", "ge.globo", "espn", "uol esporte", "gazeta esportiva")
# Só entra manchete que fale de mercado/economia (evita esporte e variedades)
TERMOS_MERCADO = ("ibovespa", "bolsa", "dólar", "dolar", "selic", "juros", "ipca", "inflação",
                  "inflacao", "petróleo", "petroleo", "wall street", "dow jones", "nasdaq",
                  "s&p", "fiscal", "tesouro", "copom", "banco central", "pib", "ações", "acoes",
                  "petrobras", "vale", "mercado", "câmbio", "cambio", "fed ", "ouro", "bitcoin",
                  "b3", "pec", "receita", "lucro", "dividendo", "gestor", "analista")

def _cache_ler(nome: str):
    f = CACHE_DIR / f"resumo_{nome}.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if time.time() - d.get("ts", 0) < CACHE_TTL:
            return d["dados"]
    except (OSError, ValueError, KeyError):
        pass
    return None


def _cache_gravar(nome: str, dados) -> None:
    try:
        CACHE_DIR.mkdir(exist_ok=True)
        (CACHE_DIR / f"resumo_{nome}.json").write_text(
            json.dumps({"ts": time.time(), "dados": dados}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def variacoes(tickers: list[str]) -> dict:
    """{ticker: {"preco", "var_pct", "data"}} — último preço e variação sobre o
    fechamento anterior. Ticker sem dado simplesmente não aparece."""
    import yfinance as yf

    if not tickers:
        return {}
    df = yf.download(tickers, period="10d", interval="1d", auto_adjust=False,
                     progress=False, group_by="ticker", threads=True)
    saida = {}
    for tk in tickers:
        try:
            col = df[tk]["Close"] if len(tickers) > 1 else df["Close"]
            if hasattr(col, "columns"):  # yfinance às vezes devolve DataFrame
                col = col.iloc[:, 0]
            s = col.dropna()
            if len(s) < 2:
                continue
            ult, ant = float(s.iloc[-1]), float(s.iloc[-2])
            if ant == 0:
                continue
            saida[tk] = {"preco": ult, "var_pct": (ult / ant - 1) * 100,
                         "data": s.index[-1].strftime("%d/%m")}
        except (KeyError, IndexError, ValueError):
            continue
    return saida


def painel_mercado(usar_cache: bool = True) -> list[dict]:
    """Linhas {grupo, rotulo, preco, var_pct, data, casas, prefixo} do painel."""
    if usar_cache:
        c = _cache_ler("painel")
        if c:
            return c
    grupos = [("Brasil", BRASIL), ("Futuros EUA", FUTUROS_EUA), ("Ativos que não param", GLOBAL_24H)]
    todos = [tk for _, lst in grupos for _, tk, _, _ in lst]
    v = variacoes(todos)
    linhas = []
    for grupo, lst in grupos:
        for rotulo, tk, casas, pref in lst:
            if tk in v:
                linhas.append({"grupo": grupo, "rotulo": rotulo, "casas": casas,
                               "prefixo": pref, **v[tk]})
    if linhas:
        _cache_gravar("painel", linhas)
    return linhas


def altas_e_baixas(n: int = 5, usar_cache: bool = True) -> dict:
    """Maiores altas e baixas do Ibovespa no último pregão (componentes da B3).

    Devolve {"ibov": {...}|None, "altas": [...], "baixas": [...], "sobem", "caem",
    "data", "erro"?}.
    """
    if usar_cache:
        c = _cache_ler("altasbaixas")
        if c:
            return c
    import indices_b3

    comp = indices_b3.componentes("IBOV")
    tickers = comp.get("tickers", [])
    if not tickers:
        return {"altas": [], "baixas": [], "erro": comp.get("erro", "Carteira do Ibovespa indisponível.")}
    ys = [f"{t}.SA" for t in tickers]
    v = variacoes(ys + ["^BVSP"])
    ibov = v.pop("^BVSP", None)
    acoes = [{"ticker": k[:-3], **d} for k, d in v.items()]
    if not acoes:
        return {"altas": [], "baixas": [], "erro": "Sem cotações agora."}
    # Só considera papéis cujo último pregão é o mais recente (evita papel parado)
    data_ref = max(a["data"][-5:] for a in acoes)
    acoes = [a for a in acoes if a["data"] == data_ref]
    acoes.sort(key=lambda a: a["var_pct"], reverse=True)
    res = {
        "ibov": ibov,
        "altas": acoes[:n],
        "baixas": list(reversed(acoes[-n:])),
        "sobem": sum(1 for a in acoes if a["var_pct"] > 0),
        "caem": sum(1 for a in acoes if a["var_pct"] < 0),
        "data": data_ref,
    }
    _cache_gravar("altasbaixas", res)
    return res


def destaques(periodo: str, max_itens: int = 8) -> list[dict]:
    """Manchetes recentes (último dia) para os destaques; sem repetidas."""
    buscas = BUSCAS_DESTAQUES.get(periodo, BUSCAS_DESTAQUES["manha"])
    vistos, itens = set(), []
    for q in buscas:
        try:
            for n in nt.buscar_noticias(q, dias=1, max_itens=10):
                chave = n["titulo"].lower()[:60]
                t = n["titulo"].lower()
                if any(b in t for b in RUIDO) or any(f in n.get("fonte", "").lower() for f in FONTES_RUIDO):
                    continue
                if not any(k in t for k in TERMOS_MERCADO) or t == n.get("fonte", "").lower():
                    continue
                if chave not in vistos:
                    vistos.add(chave)
                    itens.append(n)
        except Exception:  # noqa: BLE001 — uma busca falhar não derruba o resumo
            continue
    itens.sort(key=lambda n: -n.get("ts", 0))
    return itens[:max_itens]


def periodo_sugerido(agora=None) -> str:
    """'manha' antes das 12h, 'fim' depois (hora local do app)."""
    from datetime import datetime
    h = (agora or datetime.now()).hour
    return "manha" if h < 12 else "fim"


def fmt_num(valor: float, casas: int, prefixo: str = "") -> str:
    s = f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{prefixo}{s}"


def fmt_pct(p: float) -> str:
    return f"{p:+.2f}%".replace(".", ",")
