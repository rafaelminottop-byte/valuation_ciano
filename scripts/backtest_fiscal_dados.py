"""Baixa as sÃ©ries do teste do modelo macro-fiscal contra episÃ³dios fiscais.

Grava em .cache/backtest_fiscal/:
  ntnb.csv     NTN-B ~10 anos, diÃ¡ria (Tesouro Direto, taxa de compra manhÃ£)
  tips.csv     TIPS 10 anos dos EUA, diÃ¡ria (FRED DFII10) â€” controle do juro real global
  sgs_<n>.csv  sÃ©ries do SGS/BC (dÃ­vida bruta, primÃ¡rio 12m em % do PIB)
  focus_<x>.csv mediana do Focus para o ano seguinte (primÃ¡rio e dÃ­vida), por data de coleta

Uso:  py scripts/backtest_fiscal_dados.py
"""
import sys
from io import StringIO
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
import macro  # noqa: E402
from fii import _ntnb_10a_historico  # noqa: E402

SAIDA = RAIZ / ".cache" / "backtest_fiscal"
SAIDA.mkdir(parents=True, exist_ok=True)

# SGS: 13762 = dÃ­vida bruta do governo geral (% PIB); 5793 = NFSP primÃ¡rio do setor
# pÃºblico consolidado, acumulado em 12 meses, % PIB (positivo = dÃ©ficit).
SGS = {13762: "divida_bruta", 5793: "nfsp_primario_12m"}
FOCUS = ["Resultado primÃ¡rio", "DÃ­vida bruta do governo geral"]


def _curl(url: str) -> str:
    """O requests Ã s vezes Ã© derrubado pelo BC/FRED nesta rede; o curl (IPv4) passa."""
    import subprocess
    r = subprocess.run(["curl.exe", "-s", "-4", "-m", "120", url], capture_output=True, check=True)
    return r.stdout.decode("utf-8")


def sgs_longo(codigo: int, de: int = 2006) -> pd.Series:
    import json
    partes = []
    for ini in range(de, 2027):
        fim = ini
        url = (f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados?formato=json"
               f"&dataInicial=01/01/{ini}&dataFinal=31/12/{fim}")
        import time
        for tentativa in range(4):  # o BC devolve uma pÃ¡gina HTML de bloqueio sob rajada
            txt = _curl(url).strip()
            if txt.startswith("["):
                partes += json.loads(txt)
                break
            time.sleep(5 * (tentativa + 1))
        else:
            print(f"   sgs {codigo} {ini}-{fim}: sem dados ({txt[:40]!r})")
        time.sleep(2)
    s = pd.Series({pd.to_datetime(d["data"], dayfirst=True): macro._para_float(d["valor"]) for d in partes})
    return s.dropna().sort_index()


def focus_ano_seguinte(indicador: str) -> pd.Series:
    """Mediana do Focus para o ano t+1, coletada no ano t (uma linha por data de coleta).

    TambÃ©m grava focus_<x>_refs.csv com todos os anos de referÃªncia: numa janela que cruza a
    virada do ano o "ano seguinte" muda e a sÃ©rie salta sem notÃ­cia nenhuma."""
    raiz = ("https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/"
            "ExpectativasMercadoAnuais?$format=json&$select=Data,DataReferencia,Mediana,baseCalculo")
    url = f"{raiz}&$filter={quote(f'Indicador eq {chr(39)}{indicador}{chr(39)}')}&$top=100000"
    v = macro._json_bc(url).get("value") or []
    df = pd.DataFrame(v)
    if df.empty:
        return pd.Series(dtype=float)
    if "baseCalculo" in df:
        df = df[df["baseCalculo"] == 0]
    df["Data"] = pd.to_datetime(df["Data"])
    df["ref"] = df["DataReferencia"].astype(int)
    nome = f"focus_{indicador.split()[0].lower()}_refs.csv"
    (df.groupby(["Data", "ref"])["Mediana"].median().rename("v").reset_index()
       .rename(columns={"Data": "d"}).to_csv(SAIDA / nome, index=False))
    df = df[df["ref"] == df["Data"].dt.year + 1]
    return df.groupby("Data")["Mediana"].median().sort_index()


def tips() -> pd.Series:
    df = pd.read_csv(StringIO(_curl("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFII10")))
    df.columns = ["d", "v"]
    df["d"] = pd.to_datetime(df["d"])
    df["v"] = pd.to_numeric(df["v"], errors="coerce")
    return df.dropna().set_index("d")["v"]


def main():
    macro._forcar_ipv4()
    tarefas = {
        "ntnb": _ntnb_10a_historico,
        "tips": tips,
        **{f"sgs_{c}": (lambda c=c: sgs_longo(c)) for c in SGS},
        **{f"focus_{i.split()[0].lower()}": (lambda i=i: focus_ano_seguinte(i)) for i in FOCUS},
    }
    so = set(sys.argv[1:])
    for nome, fn in tarefas.items():
        if so and nome not in so:
            continue
        try:
            s = fn()
            s.rename("v").to_csv(SAIDA / f"{nome}.csv", index_label="d")
            print(f"{nome:28s} {len(s):6d} pontos  {s.index.min():%Y-%m-%d} a {s.index.max():%Y-%m-%d}  Ãºltimo={s.iloc[-1]:.2f}")
        except Exception as e:  # noqa: BLE001
            print(f"{nome:28s} ERRO: {e}")


if __name__ == "__main__":
    main()

