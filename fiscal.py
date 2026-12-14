"""Acompanhamento do fiscal e de como ele chega na Selic e na curva de juros.

O fiscal não entra direto na regra do Copom: ele chega por três canais que o próprio Copom cita
nas atas — expectativas de inflação, câmbio e prêmio de risco na curva. Este módulo junta:

1. O fiscal em si (BC/SGS, mensal): primário, juros e déficit nominal em 12 meses e dívida bruta;
   o Focus para primário e dívida; o primário que estabilizaria a dívida (r − g).
2. Os canais do Copom: Focus de IPCA no horizonte relevante, regra de Taylor com o Focus,
   Focus da Selic por reunião.
3. A curva (Tesouro Direto, diária): prefixado e IPCA+ em 1, 2, 5 e 10 anos, inflação implícita,
   e o "prêmio doméstico" — a parte da variação do juro longo que os Treasuries e o dólar global
   não explicam. O teste em scripts/backtest_fiscal.py mostrou que é aí que a notícia fiscal aparece
   primeiro: o Focus revisa os números depois, e pouco.

Fontes públicas e gratuitas. O BC bloqueia rajadas de chamadas (devolve uma página HTML), por isso
as consultas ao SGS são feitas uma a uma, com pausa, e tudo vai para um cache de 12 horas.
"""
from __future__ import annotations

import json
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import numpy as np
import pandas as pd

import macro

CACHE_DIR = Path(__file__).resolve().parent / ".cache"
CACHE_FILE = CACHE_DIR / "fiscal_v1.json"
CACHE_TTL = 12 * 60 * 60

# SGS/BC, NFSP do setor público consolidado sem desvalorização cambial, 12 meses, % do PIB.
# Convenção da NFSP: positivo = déficit. O primário aqui é exibido com sinal de SUPERÁVIT.
SGS_NOMINAL_12M = 5727
SGS_PRIMARIO_12M = 5793
SGS_DIVIDA_BRUTA = 13762

META_INFLACAO = 3.0
JURO_NEUTRO_COPOM = 5.0   # juro real neutro que o Copom passou a usar em 2024 (ajustável na tela)
PRAZOS = (1, 2, 5, 10)    # anos, para a curva
JANELA_REGRESSAO = 250    # pregões para estimar quanto do juro longo é "mundo"
JANELA_PREMIO = 60        # pregões acumulados do prêmio doméstico

ESTADOS = ("alivia", "neutro", "aperta")


# --------------------------------------------------------------------------- cálculos (puros)

def faixa(x, lo, hi):
    """'alivia' abaixo de lo, 'aperta' acima de hi, 'neutro' no meio (None se não há dado)."""
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    return "alivia" if x <= lo else "aperta" if x >= hi else "neutro"


def primario_estabilizador(divida_pct: float, juros_pct_pib: float, pib_real: float, deflator: float) -> float | None:
    """Primário (% PIB) que mantém a dívida/PIB parada: d·(i − n)/(1 + n).

    i = taxa implícita da dívida (juros do ano ÷ dívida); n = crescimento nominal do PIB.
    """
    if not divida_pct or juros_pct_pib is None or pib_real is None or deflator is None:
        return None
    i = juros_pct_pib / divida_pct
    n = (1 + pib_real / 100) * (1 + deflator / 100) - 1
    return divida_pct * (i - n) / (1 + n)


def selic_taylor(ipca_esperado: float, juro_neutro: float = JURO_NEUTRO_COPOM, meta: float = META_INFLACAO,
                 peso_inflacao: float = 1.5, hiato: float = 0.0, peso_hiato: float = 0.5) -> float | None:
    """Regra de Taylor com a expectativa: i = r* + πᵉ + 0,5·(πᵉ − meta) + 0,5·hiato.

    O coeficiente total sobre a inflação é 1,5 (Taylor, 1993): 1 vem do próprio πᵉ e 0,5 do desvio.
    """
    if ipca_esperado is None:
        return None
    return juro_neutro + ipca_esperado + (peso_inflacao - 1) * (ipca_esperado - meta) + peso_hiato * hiato


def peso_t2_horizonte(mes: int) -> float:
    """Fração do IPCA de 12 meses no horizonte relevante (18 meses à frente) que cai no ano t+2.

    A janela de 12 meses termina em mes/12 + 1,5 anos depois do início do ano corrente; o ano t+2
    começa em 2,0. Em dezembro: metade 2027, metade 2028 (se o ano é 2026). Antes de julho, só t+1."""
    return float(min(1.0, max(0.0, mes / 12 - 0.5)))


def inflacao_implicita(pre: float, real: float) -> float | None:
    """Fisher: (1 + pré) / (1 + real) − 1, em %."""
    if pre is None or real is None:
        return None
    return ((1 + pre / 100) / (1 + real / 100) - 1) * 100


def curva_no_prazo(dia: pd.DataFrame, prazos=PRAZOS) -> dict:
    """Interpola a taxa por prazo (anos) num dia: dia tem colunas 'anos' e 'taxa'."""
    d = dia.dropna().sort_values("anos").drop_duplicates("anos")
    if len(d) < 2:
        return {p: None for p in prazos}
    out = {}
    for p in prazos:
        # fora da faixa de vencimentos não extrapola (o Tesouro não tem prefixado de 10 anos todo dia)
        out[p] = float(np.interp(p, d["anos"], d["taxa"])) if d["anos"].min() <= p <= d["anos"].max() else None
    return out


def decompor_juro_longo(juro: pd.Series, ust: pd.Series, dxy: pd.Series,
                        janela: int = JANELA_REGRESSAO, acumular: int = JANELA_PREMIO) -> dict | None:
    """Separa a variação do juro longo brasileiro em mundo (Treasury 10a), dólar global (DXY) e doméstico.

    Regressão das variações diárias na janela anterior ao período acumulado (sem olhar o futuro);
    o resíduo somado nos últimos `acumular` pregões é o prêmio doméstico — o que o fiscal e a política
    local explicam. Séries em % (juros) e nível (DXY); datas do juro brasileiro mandam.
    """
    df = pd.DataFrame({"br": juro}).join(ust.rename("ust"), how="left").join(dxy.rename("dxy"), how="left")
    df[["ust", "dxy"]] = df[["ust", "dxy"]].ffill()
    df = df.dropna()
    if len(df) < janela + acumular + 5:
        return None
    dv = pd.DataFrame({"br": df["br"].diff(), "ust": df["ust"].diff(),
                       "dxy": np.log(df["dxy"]).diff() * 100}).dropna()
    treino, teste = dv.iloc[-(janela + acumular):-acumular], dv.iloc[-acumular:]
    X = np.column_stack([np.ones(len(treino)), treino["ust"], treino["dxy"]])
    beta, *_ = np.linalg.lstsq(X, treino["br"].to_numpy(), rcond=None)
    mundo = beta[1] * teste["ust"]
    dolar = beta[2] * teste["dxy"]
    domestico = teste["br"] - beta[0] - mundo - dolar
    acum = domestico.cumsum()
    return {
        "beta_ust": float(beta[1]), "beta_dxy": float(beta[2]),
        "total": float(teste["br"].sum()), "mundo": float(mundo.sum()), "dolar": float(dolar.sum()),
        "domestico": float(domestico.sum()), "deriva": float(beta[0] * len(teste)),
        "pregoes": int(len(teste)), "de": teste.index[0].strftime("%d/%m/%Y"),
        "ate": teste.index[-1].strftime("%d/%m/%Y"),
        "serie": [{"data": d.strftime("%d/%m/%Y"), "valor": round(float(v), 3)} for d, v in acum.items()],
        "diario": {d.strftime("%Y-%m-%d"): round(float(v), 3) for d, v in domestico.items()},
    }


def leitura_copom(r: dict, juro_neutro: float = JURO_NEUTRO_COPOM) -> dict:
    """Taylor no horizonte relevante e quanto a Selic está acima (cautela extra) ou abaixo da regra."""
    c = r.get("copom", {})
    taylor = selic_taylor(c.get("ipca_horizonte"), juro_neutro)
    selic = c.get("selic")
    return {"taylor": taylor, "acima_da_regra": None if taylor is None or selic is None else selic - taylor,
            "juro_real_ex_ante": None if selic is None or c.get("ipca_t1") is None
            else ((1 + selic / 100) / (1 + c["ipca_t1"] / 100) - 1) * 100}


def estados(r: dict) -> dict:
    """Cada canal: o fiscal está apertando, neutro ou aliviando a vida do Copom?

    Só entra no veredito o que é fiscal ou é por onde o fiscal chega no Copom; a distância da regra
    de Taylor é mostrada à parte (ela também mistura hiato e balanço de riscos)."""
    e = {}
    f, c, cv = r.get("fiscal", {}), r.get("copom", {}), r.get("curva", {})
    e["esforco"] = faixa(f.get("esforco_faltante"), 0.5, 1.5)        # p.p. do PIB que faltam para estabilizar
    e["rev_divida"] = faixa(f.get("focus_divida_rev"), -0.3, 0.3)    # Focus da dívida nas últimas 4 semanas
    e["expectativa"] = faixa(c.get("desvio_meta_t2"), 0.25, 0.75)    # Focus IPCA de 2 anos à frente − meta
    e["premio"] = faixa((cv.get("decomposicao") or {}).get("domestico"), -0.25, 0.25)
    e["implicita"] = faixa(cv.get("implicita_5a_var"), -0.2, 0.2)    # inflação implícita 5a no mês
    return e


def veredito(e: dict) -> tuple[str, int]:
    pontos = sum({"aperta": 1, "alivia": -1}.get(v, 0) for v in e.values())
    return ("aperta" if pontos >= 2 else "alivia" if pontos <= -2 else "neutro"), pontos


# --------------------------------------------------------------------------- coleta

def _curl_json(url: str, tentativas: int = 4):
    """GET via curl -4: o requests é derrubado pelo BC/FRED nesta rede com frequência."""
    import subprocess
    for i in range(tentativas):
        r = subprocess.run(["curl.exe", "-s", "-4", "-m", "60", url], capture_output=True)
        txt = r.stdout.decode("utf-8", "replace").strip()
        if txt[:1] in "[{":
            try:
                return json.loads(txt)
            except json.JSONDecodeError:
                pass
        time.sleep(4 * (i + 1))  # o BC devolve página HTML de bloqueio sob rajada
    raise RuntimeError("Banco Central indisponível no momento.")


def _sgs_serie(codigo: int, anos: int = 4) -> pd.Series:
    fim = date.today()
    ini = fim - timedelta(days=365 * anos)
    url = (f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados?formato=json"
           f"&dataInicial={ini:%d/%m/%Y}&dataFinal={fim:%d/%m/%Y}")
    dados = _curl_json(url)
    time.sleep(2)
    s = pd.Series({pd.to_datetime(d["data"], dayfirst=True): macro._para_float(d["valor"]) for d in dados})
    return s.dropna().sort_index()


def _focus_anual(indicadores: list[str], dias: int = 120) -> pd.DataFrame:
    """Mediana do Focus (base de cálculo 0) por data de coleta e ano de referência."""
    ini = (date.today() - timedelta(days=dias)).isoformat()
    filtro = " or ".join(f"Indicador eq '{i}'" for i in indicadores)
    url = ("https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/ExpectativasMercadoAnuais"
           f"?$format=json&$select=Indicador,Data,DataReferencia,Mediana,baseCalculo"
           f"&$filter={quote(f'({filtro}) and Data ge {chr(39)}{ini}{chr(39)}')}&$top=20000")
    v = _curl_json(url).get("value") or []
    df = pd.DataFrame(v)
    if df.empty:
        return df
    df = df[df["baseCalculo"] == 0]
    df["Data"] = pd.to_datetime(df["Data"])
    df["ref"] = df["DataReferencia"].astype(int)
    return df[["Indicador", "Data", "ref", "Mediana"]]


def _focus_reunioes() -> list[dict]:
    """Selic esperada (mediana) para as próximas reuniões do Copom, no Focus mais recente."""
    url = ("https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/ExpectativasMercadoSelic"
           "?$format=json&$select=Data,Reuniao,Mediana,baseCalculo&$orderby=" + quote("Data desc") + "&$top=200")
    df = pd.DataFrame(_curl_json(url).get("value") or [])
    if df.empty:
        return []
    df = df[(df["baseCalculo"] == 0) & (df["Data"] == df["Data"].max())].copy()
    df["n"] = df["Reuniao"].str.extract(r"R(\d)/").astype(int)
    df["ano"] = df["Reuniao"].str.extract(r"/(\d{4})").astype(int)
    df = df.sort_values(["ano", "n"])
    return [{"reuniao": r.Reuniao, "selic": float(r.Mediana), "data_focus": r.Data} for r in df.itertuples()]


def _tesouro() -> pd.DataFrame:
    """Taxas do Tesouro Direto (todo o histórico) — prefixados e IPCA+ com anos até o vencimento."""
    import subprocess
    from io import BytesIO
    r = subprocess.run(["curl.exe", "-s", "-4", "-L", "-m", "180", macro.URL_TESOURO_TAXAS], capture_output=True)
    if not r.stdout:
        raise RuntimeError("Tesouro Transparente indisponível.")
    df = pd.read_csv(BytesIO(r.stdout), sep=";", encoding="latin1")
    df["d"] = pd.to_datetime(df["Data Base"], format="%d/%m/%Y")
    df["v"] = pd.to_datetime(df["Data Vencimento"], format="%d/%m/%Y")
    df["taxa"] = df["Taxa Compra Manha"].astype(str).str.replace(",", ".").astype(float)
    df["anos"] = (df["v"] - df["d"]).dt.days / 365.25
    tipo = df["Tipo Titulo"]
    df["curva"] = np.where(tipo.str.startswith("Tesouro Prefixado"), "pre",
                           np.where(tipo.str.startswith("Tesouro IPCA+"), "real", None))
    df = df[df["curva"].notna() & (df["anos"] > 0.25) & (df["taxa"] > 0)]
    return df[["d", "curva", "anos", "taxa"]]


def _curvas_diarias(tes: pd.DataFrame, desde: pd.Timestamp) -> pd.DataFrame:
    """Uma linha por dia: pre_1..pre_10 e real_1..real_10 (interpolados)."""
    t = tes[tes["d"] >= desde]
    linhas = []
    for (d, cv), g in t.groupby(["d", "curva"]):
        for p, v in curva_no_prazo(g[["anos", "taxa"]]).items():
            linhas.append((d, f"{cv}_{p}", v))
    out = pd.DataFrame(linhas, columns=["d", "k", "v"]).pivot(index="d", columns="k", values="v").sort_index()
    return out


def _yahoo_serie(ticker: str, periodo: str = "3y") -> pd.Series:
    import yfinance as yf
    h = yf.Ticker(ticker).history(period=periodo)["Close"].dropna()
    h.index = pd.to_datetime(h.index).tz_localize(None).normalize()
    return h


def _manchetes_fiscais(dias: int = 30) -> list[dict]:
    """Manchetes fiscais recentes (Google News RSS), sem cache próprio — o cache é o do módulo."""
    import requests
    import noticias
    q = '(arcabouço OR "meta fiscal" OR "resultado primário" OR "dívida pública" OR Haddad OR "corte de gastos" OR LDO OR "contas públicas")'
    url = f"https://news.google.com/rss/search?q={quote(q + f' when:{dias}d')}&hl=pt-BR&gl=BR&ceid=BR:pt-419"
    r = requests.get(url, headers=macro.HEADERS, timeout=30)
    r.raise_for_status()
    return noticias.parse_rss(r.content)


def _ultimo(df: pd.DataFrame, indicador: str, ref: int, ate: pd.Timestamp | None = None):
    s = df[(df["Indicador"] == indicador) & (df["ref"] == ref)].set_index("Data")["Mediana"].sort_index()
    if ate is not None:
        s = s[:ate]
    return float(s.iloc[-1]) if len(s) else None


def _coletar() -> dict:
    avisos, hoje = [], pd.Timestamp(date.today())
    ano = hoje.year

    def seguro(nome, fn, *a):
        try:
            return fn(*a)
        except Exception as e:  # noqa: BLE001 - um bloco fora do ar não derruba a página
            avisos.append(f"{nome}: {str(e)[:90]}")
            return None

    # --- 1. fiscal (SGS)
    nominal = seguro("BC, déficit nominal", _sgs_serie, SGS_NOMINAL_12M)
    nfsp_prim = seguro("BC, primário", _sgs_serie, SGS_PRIMARIO_12M)
    divida = seguro("BC, dívida bruta", _sgs_serie, SGS_DIVIDA_BRUTA)
    focus = seguro("Focus", _focus_anual, ["Resultado primário", "Dívida bruta do governo geral", "IPCA",
                                          "PIB Total", "Selic", "Câmbio"])
    fiscal = {}
    if nfsp_prim is not None and len(nfsp_prim):
        prim = -nfsp_prim
        fiscal["primario_12m"] = {"valor": float(prim.iloc[-1]), "data": f"{prim.index[-1]:%m/%Y}",
                                  "serie": [{"data": f"{d:%d/%m/%Y}", "valor": float(v)} for d, v in prim.items()]}
        if nominal is not None and len(nominal):
            juros = (nominal - nfsp_prim).dropna()
            fiscal["juros_12m"] = {"valor": float(juros.iloc[-1]), "data": f"{juros.index[-1]:%m/%Y}",
                                   "serie": [{"data": f"{d:%d/%m/%Y}", "valor": float(v)} for d, v in juros.items()]}
            fiscal["nominal_12m"] = {"valor": float(nominal.iloc[-1]), "data": f"{nominal.index[-1]:%m/%Y}"}
    if divida is not None and len(divida):
        fiscal["divida"] = {"valor": float(divida.iloc[-1]), "data": f"{divida.index[-1]:%m/%Y}",
                            "var_12m": float(divida.iloc[-1] - divida.iloc[-13]) if len(divida) > 13 else None,
                            "serie": [{"data": f"{d:%d/%m/%Y}", "valor": float(v)} for d, v in divida.items()]}

    copom = {}
    if focus is not None and not focus.empty:
        ult = focus["Data"].max()
        mes_antes = ult - pd.Timedelta(days=28)
        anos_f = {}
        for ref in (ano, ano + 1, ano + 2):
            anos_f[ref] = {k: _ultimo(focus, ind, ref) for k, ind in
                           [("primario", "Resultado primário"), ("divida", "Dívida bruta do governo geral"),
                            ("ipca", "IPCA"), ("pib", "PIB Total"), ("selic", "Selic"), ("cambio", "Câmbio")]}
            anos_f[ref]["primario_4s"] = _ultimo(focus, "Resultado primário", ref, mes_antes)
            anos_f[ref]["divida_4s"] = _ultimo(focus, "Dívida bruta do governo geral", ref, mes_antes)
            anos_f[ref]["ipca_4s"] = _ultimo(focus, "IPCA", ref, mes_antes)
        fiscal["focus"] = {str(k): v for k, v in anos_f.items()}
        fiscal["focus_data"] = f"{ult:%d/%m/%Y}"
        t1, t2 = anos_f[ano + 1], anos_f[ano + 2]
        if t1.get("divida") is not None and t1.get("divida_4s") is not None:
            fiscal["focus_divida_rev"] = t1["divida"] - t1["divida_4s"]
        if t1.get("primario") is not None and t1.get("primario_4s") is not None:
            fiscal["focus_primario_rev"] = t1["primario"] - t1["primario_4s"]
        # primário que estabiliza a dívida no ano que vem (deflator ≈ IPCA esperado)
        juros_atual = (fiscal.get("juros_12m") or {}).get("valor")
        d_atual = (fiscal.get("divida") or {}).get("valor")
        pe = primario_estabilizador(d_atual, juros_atual, t1.get("pib"), t1.get("ipca"))
        if pe is not None:
            fiscal["primario_estabilizador"] = pe
            if t1.get("primario") is not None:
                fiscal["esforco_faltante"] = pe - t1["primario"]

        # --- 2. Copom
        copom["ipca_t1"], copom["ipca_t2"] = t1.get("ipca"), t2.get("ipca")
        copom["ipca_t1_4s"], copom["ipca_t2_4s"] = t1.get("ipca_4s"), t2.get("ipca_4s")
        if t2.get("ipca") is not None:
            copom["desvio_meta_t2"] = t2["ipca"] - META_INFLACAO
        # horizonte relevante (~18 meses à frente): IPCA de 12 meses terminando lá, montado com os anos t+1 e t+2
        if t1.get("ipca") is not None and t2.get("ipca") is not None:
            w = peso_t2_horizonte(hoje.month)
            copom["ipca_horizonte"] = (1 - w) * t1["ipca"] + w * t2["ipca"]
            copom["horizonte_peso_t2"] = w
        copom["selic_focus"] = {str(k): v.get("selic") for k, v in anos_f.items()}
        copom["cambio_focus"] = {str(k): v.get("cambio") for k, v in anos_f.items()}
    copom["reunioes"] = seguro("Focus, Selic por reunião", _focus_reunioes) or []
    sel = seguro("BC, Selic meta", _sgs_serie, 432, 1)
    if sel is not None and len(sel):
        copom["selic"] = float(sel.iloc[-1])

    # --- 3. curva
    curva = {}
    tes = seguro("Tesouro Direto", _tesouro)
    if tes is not None:
        cd = _curvas_diarias(tes, hoje - pd.Timedelta(days=int(365 * 2.2)))
        if not cd.empty:
            u = cd.iloc[-1]
            m = cd[:cd.index[-1] - pd.Timedelta(days=30)].iloc[-1] if len(cd) > 30 else cd.iloc[0]
            pega = lambda row, k: None if pd.isna(row.get(k)) else float(row.get(k))
            curva["data"] = f"{cd.index[-1]:%d/%m/%Y}"
            curva["hoje"] = {k: pega(u, k) for k in cd.columns}
            curva["mes_antes"] = {k: pega(m, k) for k in cd.columns}
            curva["data_mes_antes"] = f"{m.name:%d/%m/%Y}"
            curva["implicita_5a"] = inflacao_implicita(pega(u, "pre_5"), pega(u, "real_5"))
            imp_m = inflacao_implicita(pega(m, "pre_5"), pega(m, "real_5"))
            if curva["implicita_5a"] is not None and imp_m is not None:
                curva["implicita_5a_var"] = curva["implicita_5a"] - imp_m
            if pega(u, "pre_5") is not None and pega(u, "pre_2") is not None:
                curva["inclinacao_2_5"] = pega(u, "pre_5") - pega(u, "pre_2")
            serie = cd[["pre_5", "real_5"]].dropna().iloc[-260:]
            curva["serie"] = [{"data": f"{d:%d/%m/%Y}", "pre_5": round(float(r.pre_5), 3),
                               "real_5": round(float(r.real_5), 3)} for d, r in serie.iterrows()]
            ust = seguro("Yahoo, Treasury 10a", _yahoo_serie, "^TNX")
            dxy = seguro("Yahoo, DXY", _yahoo_serie, "DX-Y.NYB")
            if ust is not None and dxy is not None and len(ust) and len(dxy):
                curva["decomposicao"] = decompor_juro_longo(cd["pre_5"].dropna(), ust, dxy)

    # --- eventos: manchetes fiscais com o prêmio doméstico do dia
    eventos = []
    mn = seguro("Notícias", _manchetes_fiscais) or []
    diario = ((curva.get("decomposicao") or {}).get("diario")) or {}
    for n in sorted(mn, key=lambda x: -(x.get("ts") or 0))[:40]:
        dia = None
        try:
            dia = pd.Timestamp(n.get("ts"), unit="s").strftime("%Y-%m-%d") if n.get("ts") else None
        except (ValueError, TypeError):
            pass
        eventos.append({**{k: n.get(k) for k in ("titulo", "fonte", "data", "link")},
                        "dia": dia, "premio_dia": diario.get(dia) if dia else None})

    out = {"fiscal": fiscal, "copom": copom, "curva": curva, "eventos": eventos,
           "avisos": avisos, "gerado_em": time.strftime("%d/%m/%Y %H:%M")}
    return out


def buscar_fiscal(usar_cache: bool = True) -> dict:
    if usar_cache and CACHE_FILE.exists() and time.time() - CACHE_FILE.stat().st_mtime < CACHE_TTL:
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    macro._forcar_ipv4()
    dados = _coletar()
    CACHE_DIR.mkdir(exist_ok=True)
    # só grava se o principal veio (um BC fora do ar não deve congelar 12h de página vazia)
    if dados["fiscal"] or dados["curva"]:
        CACHE_FILE.write_text(json.dumps(dados, ensure_ascii=False, default=str), encoding="utf-8")
    return dados
