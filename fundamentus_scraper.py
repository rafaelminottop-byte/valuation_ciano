"""
Scraper do Fundamentus (www.fundamentus.com.br)
Puxa a tabela completa de ações da B3 (preço, P/EBIT, P/L etc.) e deriva o
"fluxo por ação" usado no valuation: EBIT por ação (Preço/P_EBIT) para empresas
normais; lucro líquido por ação (Preço/P_L) para bancos, que não têm EBIT.
Guarda um cache local para não rebaixar tudo a cada consulta.

IMPORTANTE: a primeira busca precisa de acesso à internet real.
Rode-o no seu computador: python fundamentus_scraper.py
"""

import math
import time
from io import StringIO
from pathlib import Path

import pandas as pd
import requests

URL_RESULTADO = "https://www.fundamentus.com.br/resultado.php"

HEADERS = {
    # Fundamentus bloqueia requests sem User-Agent de navegador
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    )
}

# A tabela do Fundamentus muda pouco durante o dia, então guardamos uma cópia
# local para não rebaixar tudo a cada consulta (e permitir uso offline).
# O nome do cache tem uma versão: ao mudar as colunas produzidas (ex.: incluir
# liquidez/crescimento), incremente CACHE_VERSAO para invalidar caches antigos.
CACHE_DIR = Path(__file__).resolve().parent / ".cache"
CACHE_VERSAO = 5
CACHE_FILE = CACHE_DIR / f"fundamentus_v{CACHE_VERSAO}.pkl"
CACHE_TTL_SEGUNDOS = 24 * 60 * 60  # 24 horas


def _cache_valido(caminho: Path, ttl_segundos: float) -> bool:
    """True se o arquivo de cache existe e é mais novo que o TTL."""
    if not caminho.exists():
        return False
    idade = time.time() - caminho.stat().st_mtime
    return idade < ttl_segundos


def _para_numero(serie: pd.Series) -> pd.Series:
    """Converte strings no formato brasileiro ('1.234,56' ou '12,3%') para float."""
    s = serie.astype(str).str.strip()
    is_pct = s.str.contains("%")
    s = s.str.replace(".", "", regex=False)
    s = s.str.replace(",", ".", regex=False)
    s = s.str.replace("%", "", regex=False)
    numeros = pd.to_numeric(s, errors="coerce")
    numeros = numeros.where(~is_pct, numeros / 100)
    return numeros


# Colunas relevantes para o valuation (nomes conforme o site;
# se o Fundamentus renomear colunas, ajuste aqui)
COLUNAS_UTEIS = {
    "Papel": "ticker",
    "Cotação": "preco_atual",
    "P/L": "p_l",            # lucro por ação (Preço/P_L) — fallback p/ bancos
    "P/EBIT": "p_ebit",
    "EV/EBIT": "ev_ebit",
    "Patrim. Líq": "patrimonio_liquido",
    "Div. Yield": "dividend_yield",
    "Liq.2meses": "liquidez",  # liquidez média diária (R$) — filtra ilíquidas
    "Cresc. Rec.5a": "cresc_receita_5a",  # crescimento de receita em 5 anos (proxy de crescimento)
    # Métricas de qualidade/risco (ranking):
    "ROIC": "roic",
    "ROE": "roe",
    "Mrg Ebit": "margem_ebit",
    "Dív.Líq/ Patrim.": "div_liq_patrim",
    "Liq. Corr.": "liquidez_corrente",
}

# Seguradoras/resseguradoras: como os bancos, não têm um EBIT representativo (o
# resultado é dominado por prêmios/sinistros e resultado financeiro). O P/EBIT
# que o Fundamentus expõe é distorcido (ex.: PSSA3 aparece com P/EBIT = 1,0, o
# que implicaria um EBIT/ação igual ao preço inteiro). Por isso forçamos o uso
# do lucro líquido (Preço/P_L) como proxy do EBIT MESMO quando P/EBIT > 0 — o
# que a regra dos bancos (P/EBIT = 0) não pegaria. Lista curada: todas as
# seguradoras que EMITEM apólice na B3 (não inclui corretoras como WIZC3/APER3,
# que têm EBIT operacional real). Se uma seguradora estiver em prejuízo (P/L < 0,
# ex.: IRBR3), ela acaba barrada em buscar_dados_ticker — o que é o correto para
# um modelo pensado para lucro positivo e crescente.
RAZAO_HOLDING = 10.0  # lucro >= 10x o EBIT => holding, avalia pelo lucro

TICKERS_FORCA_LUCRO = {
    "PSSA3",  # Porto Seguro
    "BBSE3",  # BB Seguridade
    "CXSE3",  # Caixa Seguridade
    "IRBR3",  # IRB Brasil RE (resseguradora)
}


def _processar_tabela(df: pd.DataFrame) -> pd.DataFrame:
    """Renomeia colunas, converte números e deriva as colunas do valuation.

    Recebe a tabela crua do Fundamentus (com os nomes de coluna do site) e
    devolve o DataFrame pronto para o valuation. Isolado de baixar_tabela_*
    para ser testável sem acesso à internet.
    """
    presentes = {k: v for k, v in COLUNAS_UTEIS.items() if k in df.columns}
    df = df.rename(columns=presentes)

    # _para_numero só deve rodar sobre texto cru; se pd.read_html já converteu
    # o formato brasileiro (dtype numérico), converter de novo distorceria os
    # valores (ex.: 4,45 viraria 445). Checamos "não numérico" em vez de
    # "== object" para cobrir também o dtype de string do backend pyarrow.
    numericas = [
        "preco_atual", "p_l", "p_ebit", "ev_ebit", "patrimonio_liquido", "liquidez",
        "cresc_receita_5a", "roic", "roe", "margem_ebit", "div_liq_patrim",
        "liquidez_corrente",
    ]
    for col in numericas:
        if col in df.columns and not pd.api.types.is_numeric_dtype(df[col]):
            df[col] = _para_numero(df[col])

    # "Fluxo por ação" que alimenta o valuation (nº de ações se cancela no
    # cálculo por ação, então normalizamos para 1):
    #  - Empresas normais: EBIT por ação = Preço / P_EBIT.
    #  - Bancos (não têm EBIT, P/EBIT = 0): usam o LUCRO líquido por ação
    #    (Preço / P_L) como se fosse o EBIT, rodando o mesmo passo a passo.
    #  - Seguradoras (TICKERS_FORCA_LUCRO): usam o lucro MESMO com P/EBIT > 0,
    #    porque o EBIT delas no Fundamentus é distorcido.
    p_ebit = df["p_ebit"]
    p_l = df["p_l"] if "p_l" in df.columns else pd.Series(float("nan"), index=df.index)
    forca_lucro = df["ticker"].astype(str).str.upper().isin(TICKERS_FORCA_LUCRO)
    # Holdings (ex.: Itaúsa): o lucro vem das participações (equivalência), não do
    # EBIT, que fica quase zero. Lucro >= 10x o EBIT (P/EBIT >= 10x P/L) => usa o lucro.
    forca_lucro = forca_lucro | ((p_l > 0) & (p_ebit > 0) & (p_ebit >= RAZAO_HOLDING * p_l))
    usa_ebit = (p_ebit > 0) & ~forca_lucro
    usa_lucro = (~usa_ebit) & (p_l > 0)

    fluxo = pd.Series(float("nan"), index=df.index)
    fluxo = fluxo.mask(usa_ebit, df["preco_atual"] / p_ebit)
    fluxo = fluxo.mask(usa_lucro, df["preco_atual"] / p_l)

    base = pd.Series("", index=df.index, dtype=object)
    base = base.mask(usa_ebit, "EBIT")
    base = base.mask(usa_lucro, "Lucro")

    df["base_calculo"] = base
    df["ebit_por_acao"] = fluxo
    df["acoes_em_circulacao"] = 1.0
    df["ebit_atual"] = fluxo

    return df


def baixar_tabela_fundamentus(
    usar_cache: bool = True, ttl_segundos: float = CACHE_TTL_SEGUNDOS
) -> pd.DataFrame:
    """Baixa e limpa a tabela completa de ações do Fundamentus.

    Se ``usar_cache`` for True e houver um cache local mais novo que
    ``ttl_segundos``, devolve o cache em vez de acessar a rede. O resultado
    baixado é sempre gravado no cache. Passe ``usar_cache=False`` (ou
    ``ttl_segundos=0``) para forçar uma atualização.
    """
    if usar_cache and _cache_valido(CACHE_FILE, ttl_segundos):
        return pd.read_pickle(CACHE_FILE)

    try:
        resp = requests.get(URL_RESULTADO, headers=HEADERS, timeout=30)
    except requests.exceptions.SSLError:
        # O Fundamentus às vezes serve certificado com hostname inválido. O dado é
        # público, então caímos para sem verificação de SSL (mesmo tratamento do
        # BCB/Ipeadata), em vez de quebrar todo o valuation da B3.
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        resp = requests.get(URL_RESULTADO, headers=HEADERS, timeout=30, verify=False)
    resp.raise_for_status()
    resp.encoding = "iso-8859-1"

    tabelas = pd.read_html(StringIO(resp.text), decimal=",", thousands=".")
    df = _processar_tabela(tabelas[0])

    if usar_cache:
        CACHE_DIR.mkdir(exist_ok=True)
        df.to_pickle(CACHE_FILE)

    return df


def pl_agregado_ponderado(
    df: pd.DataFrame = None, pl_max: float = 30.0, liq_min: float = 0.0
) -> dict:
    """P/L agregado do mercado, ponderado por liquidez (mesma lógica do Oceans14).

    Faz a média do P/L de cada papel ponderada pela liquidez em 2 meses —
    quanto mais líquido, mais peso. ``pl_max`` descarta outliers (empresas com
    lucro momentaneamente perto de zero geram P/L de centenas/milhares de
    vezes, o que dominaria a média sozinho — ex.: um papel líquido com P/L de
    3000x). Validado contra o P/L Ibovespa do Oceans14 (oceans14.com.br/acoes/
    historico-pl-bovespa): ~11x batendo dentro de ~3% com pl_max=30.

    Devolve {valor (P/L), earnings_yield (%), n_papeis}.
    """
    if df is None:
        df = baixar_tabela_fundamentus()

    p_l = pd.to_numeric(df.get("p_l"), errors="coerce")
    liq = pd.to_numeric(df.get("liquidez"), errors="coerce")
    usar = (p_l > 0) & (p_l < pl_max) & (liq > liq_min)

    p_l_usar, liq_usar = p_l[usar], liq[usar]
    if liq_usar.sum() <= 0:
        return {"valor": None, "earnings_yield": None, "n_papeis": 0}

    pl_medio = float((p_l_usar * liq_usar).sum() / liq_usar.sum())
    return {
        "valor": pl_medio,
        "earnings_yield": (1 / pl_medio) * 100,
        "n_papeis": int(usar.sum()),
    }


def buscar_dados_ticker(ticker: str, df: pd.DataFrame = None) -> dict:
    """Retorna os dados de um ticker específico prontos para o valuation_engine."""
    if df is None:
        df = baixar_tabela_fundamentus()

    linha = df[df["ticker"].str.upper() == ticker.upper()]
    if linha.empty:
        raise ValueError(f"Ticker {ticker} não encontrado no Fundamentus.")

    linha = linha.iloc[0]
    preco_atual = float(linha["preco_atual"])
    ebit_atual = float(linha["ebit_atual"])
    base = str(linha.get("base_calculo", "EBIT")) or "EBIT"

    # Precisa de preço válido e de um fluxo positivo (EBIT das empresas normais
    # ou lucro líquido dos bancos). Só barra quando não há nem EBIT nem lucro.
    if not math.isfinite(preco_atual) or preco_atual <= 0:
        raise ValueError(f"Ticker {ticker.upper()} tem preço inválido no Fundamentus.")
    if not math.isfinite(ebit_atual) or ebit_atual <= 0:
        raise ValueError(
            f"Ticker {ticker.upper()} não tem EBIT nem lucro positivo no Fundamentus."
        )

    return {
        "ticker": ticker.upper(),
        "preco_atual": preco_atual,
        "ebit_atual": ebit_atual,
        "base_calculo": base,
        "acoes_em_circulacao": float(linha["acoes_em_circulacao"]),
    }


if __name__ == "__main__":
    print("Baixando tabela do Fundamentus...")
    df = baixar_tabela_fundamentus()
    print(f"{len(df)} ações carregadas.\n")
    print(df[["ticker", "preco_atual", "ebit_atual", "acoes_em_circulacao"]].head(10))


# ---------------------------------------------------------------------------
# Checagem de consistência do "últimos 12 meses" do Fundamentus.
# Caso real (TIMS3, balanço 30/09/2026): receita de 12 meses R$ 1,1 bi contra R$ 7,1 bi só no último
# trimestre. Com 12 meses quebrado, P/EBIT e P/L também vêm quebrados e o valuation sai absurdo.
# ---------------------------------------------------------------------------
URL_DETALHES = "https://www.fundamentus.com.br/detalhes.php?papel={}"
_ROTULOS_DRE = {"Receita Líquida": "receita", "EBIT": "ebit", "Lucro Líquido": "lucro"}


def ler_demonstrativo(html_pagina: str) -> dict:
    """Extrai do HTML da página de detalhes os pares (12 meses, 3 meses) de receita, EBIT e lucro.
    Devolve {"receita": (v12, v3), ...}; só as chaves encontradas."""
    import html as _html
    import re

    i = html_pagina.find("Dados demonstrativos")
    if i < 0:
        return {}
    bloco = html_pagina[i:i + 8000]
    textos = [_html.unescape(t).strip() for t in re.findall(r'<span class="txt">(.*?)</span>', bloco, re.S)]
    out, vistos = {}, {}
    for k, t in enumerate(textos[:-1]):
        chave = _ROTULOS_DRE.get(t)
        if not chave:
            continue
        try:
            v = float(textos[k + 1].replace(".", "").replace(",", "."))
        except ValueError:
            continue
        vistos.setdefault(chave, []).append(v)       # 1ª ocorrência = 12 meses, 2ª = 3 meses
    for chave, vs in vistos.items():
        if len(vs) >= 2:
            out[chave] = (vs[0], vs[1])
    return out


def problemas_12m(dre: dict) -> list:
    """Sinais de que a soma de 12 meses está quebrada. A receita é a referência (raramente desaba):
    12 meses menor que 2x o último trimestre é praticamente impossível numa empresa em operação."""
    probs = []
    rec = dre.get("receita")
    if rec and rec[1] > 0 and rec[0] < 2 * rec[1]:
        probs.append(f"receita de 12 meses (R$ {rec[0] / 1e9:.1f} bi) menor que 2x a do último "
                     f"trimestre (R$ {rec[1] / 1e9:.1f} bi)".replace(".", ","))
    eb = dre.get("ebit")
    if eb and eb[1] > 0 and eb[0] < eb[1]:
        probs.append(f"EBIT de 12 meses (R$ {eb[0] / 1e9:.2f} bi) menor que o de um único "
                     f"trimestre (R$ {eb[1] / 1e9:.2f} bi)".replace(".", ","))
    return probs


def checar_12m(ticker: str) -> list:
    """Baixa a página de detalhes e devolve a lista de problemas (vazia se ok ou se a página falhar:
    a checagem nunca bloqueia o valuation)."""
    try:
        r = requests.get(URL_DETALHES.format(ticker), headers=HEADERS, timeout=15)
        return problemas_12m(ler_demonstrativo(r.text))
    except Exception:  # noqa: BLE001
        return []
