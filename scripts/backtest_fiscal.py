"""Teste do modelo macro-fiscal (artifact "Modelo Macro-Fiscal Brasil") contra o passado.

Pergunta: a equação de prêmio de risco do modelo explica o que a NTN-B fez em episódios fiscais?

No modelo, a NTN-B longa é  r0 + ρ + tp  e o prêmio é
    ρ = ρ_b + κ·[ a·(d − d_ref) + b·(p_ref − p_esperado) + c·Δd_esperado ]
com a=0,04  b=0,3  c=0,15  κ=1 (calibração à mão do modelo). Logo, num episódio:
    ΔNTN-B_modelo = κ·[ −b·Δp_esperado + c·Δd_esperado ]
O choque fiscal vem do mercado, não de opinião: Δp_esperado = revisão da mediana do Focus para o
primário do ano seguinte; Δd_esperado = revisão do Focus da dívida bruta (desde 2018) ou, antes
disso, −Δp_esperado (cada ponto de primário a menos é um ponto de dívida a mais).
O lado real: ΔNTN-B ~10 anos, menos a ΔTIPS 10 anos dos EUA (tira o movimento global do juro real).

Teste 2 (nível): ρ do modelo com dívida e primário esperados de cada mês contra NTN-B − TIPS.

Uso:  py scripts/backtest_fiscal.py   (antes: py scripts/backtest_fiscal_dados.py)
Saída: data/backtest_fiscal.json e um resumo no terminal.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
DADOS = RAIZ / ".cache" / "backtest_fiscal"
SAIDA = RAIZ / "data" / "backtest_fiscal.json"

# Parâmetros do modelo, copiados do model.js (P0)
M = dict(kappa=1.0, a=0.04, dref=70.0, b=0.3, pref=1.5, c=0.15, rhob=1.5, rn0=4.5, tp=0.3)

# Episódios: data do anúncio, sinal esperado pelo senso comum (+ piora o fiscal, − melhora) e o que foi.
EPISODIOS = [
    ("2014-11-21", -1, "Levy na Fazenda", "Indicação de Joaquim Levy, promessa de primário de 1,2% do PIB"),
    ("2015-08-31", +1, "Orçamento 2016 com déficit", "PLOA 2016 enviado com déficit primário; perda do grau de investimento em 9/9"),
    ("2016-05-24", -1, "Teto de gastos", "Meirelles anuncia o teto de gastos (PEC 241)"),
    ("2021-10-20", +1, "Furo do teto (precatórios)", "PEC dos Precatórios e Auxílio Brasil fora do teto; saída do Tesouro"),
    ("2022-11-16", +1, "PEC da Transição", "Minuta com R$ 198 bi fora do teto"),
    ("2023-03-30", -1, "Arcabouço fiscal", "Haddad apresenta o novo arcabouço"),
    ("2024-04-15", +1, "Metas de 2025-26 reduzidas", "PLDO 2025 corta a meta de primário de 0,5% para 0%"),
    ("2024-11-27", +1, "Pacote + isenção do IR", "Corte de gastos de R$ 70 bi anunciado junto com a isenção do IR até R$ 5 mil"),
    ("2026-10-26", +1, "Reeleição (out/2026)", "Resultado do 2º turno; fora da amostra de calibração"),
]
ANTES, DEPOIS = 5, 20          # dias úteis em volta do anúncio para a NTN-B
FOCUS_ANTES, FOCUS_DEPOIS = 10, 45   # dias corridos para a revisão do Focus (ela é lenta)


def ler(nome: str) -> pd.Series:
    df = pd.read_csv(DADOS / f"{nome}.csv", parse_dates=["d"])
    return df.set_index("d")["v"].sort_index()


def valor_em(s: pd.Series, data: pd.Timestamp, lado: str) -> float:
    """Último ponto até a data (lado='antes') ou primeiro a partir dela (lado='depois')."""
    if lado == "antes":
        x = s[:data]
        return float(x.iloc[-1]) if len(x) else np.nan
    x = s[data:]
    return float(x.iloc[0]) if len(x) else np.nan


def janela(s: pd.Series, t0: pd.Timestamp, antes: int, depois: int):
    """Variação de uma série diária entre `antes` pregões antes e `depois` pregões depois do t0."""
    pos = s.index.searchsorted(t0)
    i0, i1 = max(pos - antes, 0), min(pos + depois, len(s) - 1)
    return float(s.iloc[i1] - s.iloc[i0]), s.index[i0], s.index[i1]


def premio(d: float, p_esp: float, dd_esp: float, m=M) -> float:
    return max(0.3, m["rhob"] + m["kappa"] * (m["a"] * (d - m["dref"]) + m["b"] * (m["pref"] - p_esp)
                                               + m["c"] * dd_esp))


def ler_refs(nome: str) -> pd.DataFrame:
    return pd.read_csv(DADOS / f"{nome}_refs.csv", parse_dates=["d"])


def revisao(refs: pd.DataFrame, t0: pd.Timestamp) -> float:
    """Revisão da mediana do Focus para o MESMO ano de referência (t0 + 1) em volta do anúncio."""
    s = refs[refs["ref"] == t0.year + 1].set_index("d")["v"].sort_index()
    if s.empty or t0 < s.index.min():
        return np.nan
    a, b = t0 - pd.Timedelta(days=FOCUS_ANTES), t0 + pd.Timedelta(days=FOCUS_DEPOIS)
    return valor_em(s, b, "antes") - valor_em(s, a, "antes")


def episodios(ntnb, tips, r_prim, r_div):
    linhas = []
    for data, sinal, nome, desc in EPISODIOS:
        t0 = pd.Timestamp(data)
        d_ntnb, i0, i1 = janela(ntnb, t0, ANTES, DEPOIS)
        tips_d = tips.reindex(ntnb.index).ffill()
        d_tips = float(tips_d.loc[i1] - tips_d.loc[i0])
        # Primário no Focus vem com sinal de superávit (+): −0,31 = déficit esperado de 0,31% do PIB.
        dp = revisao(r_prim, t0)
        dd = revisao(r_div, t0)
        dd_uso = dd if np.isfinite(dd) else -dp
        modelo = M["kappa"] * (-M["b"] * dp + M["c"] * dd_uso)
        real = d_ntnb - d_tips
        linhas.append(dict(
            data=data, nome=nome, descricao=desc, sinal_esperado=sinal,
            janela=f"{i0:%d/%m/%Y} a {i1:%d/%m/%Y}",
            focus_primario_rev=round(dp, 2), focus_divida_rev=None if not np.isfinite(dd) else round(dd, 2),
            dntnb=round(d_ntnb, 2), dtips=round(d_tips, 2), real=round(real, 2), modelo=round(modelo, 2),
            direcao_ok=bool(np.sign(real) == sinal),
            # acerto só conta se o modelo previu um movimento material (≥ 0,10 p.p.) no mesmo sentido
            modelo_direcao_ok=bool(abs(modelo) >= 0.10 and np.sign(modelo) == np.sign(real)),
            fracao_explicada=round(modelo / real, 2) if abs(real) >= 0.05 else None,
        ))
    return pd.DataFrame(linhas)


def nivel(ntnb, tips, f_prim, f_div, div):
    """Mensal: ρ do modelo (dívida do mês, primário e dívida esperados) × NTN-B − TIPS."""
    mes = lambda s: s.resample("ME").last()
    df = pd.DataFrame({"ntnb": mes(ntnb), "tips": mes(tips), "p_esp": mes(f_prim),
                       "d_esp": mes(f_div), "d": div.resample("ME").last() if div is not None else np.nan})
    df["d"] = df["d"].ffill(limit=3)
    df = df.dropna(subset=["ntnb", "tips", "p_esp", "d"])
    df["dd_esp"] = (df["d_esp"] - df["d"]).where(df["d_esp"].notna(), -df["p_esp"] + 0.0)
    df["rho_modelo"] = [premio(r.d, r.p_esp, r.dd_esp) for r in df.itertuples()]
    df["ntnb_modelo"] = M["rn0"] + df["rho_modelo"] + M["tp"]
    df["spread_real"] = df["ntnb"] - df["tips"]
    return df


def main():
    ntnb, tips = ler("ntnb"), ler("tips")
    f_prim, f_div = ler("focus_resultado"), ler("focus_dívida")
    try:
        div = ler("sgs_13762")
        div = div if len(div) else None
    except FileNotFoundError:
        div = None

    ep = episodios(ntnb, tips, ler_refs("focus_resultado"), ler_refs("focus_dívida"))
    pd.set_option("display.width", 220, "display.max_columns", 20)
    print("\n=== Episódios: variação em p.p. (NTN-B real − TIPS) e o que o modelo previa ===")
    print(ep[["data", "nome", "focus_primario_rev", "focus_divida_rev", "dntnb", "dtips", "real", "modelo",
              "direcao_ok", "modelo_direcao_ok", "fracao_explicada"]].to_string(index=False))
    dentro = ep[ep["data"] < "2026-01-01"]
    slope = np.polyfit(dentro["focus_primario_rev"], dentro["real"], 1)[0] if dentro["focus_primario_rev"].abs().sum() else np.nan
    corr = dentro[["modelo", "real"]].corr().iloc[0, 1]
    resumo = {
        "episodios": len(dentro),
        "real_na_direcao_esperada": int(dentro["direcao_ok"].sum()),
        "modelo_preve_movimento_certo": int(dentro["modelo_direcao_ok"].sum()),
        "fracao_explicada_mediana": round(float(dentro["fracao_explicada"].dropna().median()), 2),
        "corr_modelo_real": round(float(corr), 2),
        "erro_medio_abs_pp": round(float((dentro["modelo"] - dentro["real"]).abs().mean()), 2),
        "real_medio_abs_pp": round(float(dentro["real"].abs().mean()), 2),
        "modelo_medio_abs_pp": round(float(dentro["modelo"].abs().mean()), 2),
        "inclinacao_real_por_pp_primario": round(float(slope), 2),
        "inclinacao_modelo_por_pp_primario": -(M["b"] + M["c"]),
    }
    print("\nResumo episódios:", json.dumps(resumo, ensure_ascii=False))

    saida = {"parametros_modelo": M, "janela_pregoes": [ANTES, DEPOIS], "episodios": ep.to_dict("records"),
             "resumo_episodios": resumo}
    if div is not None:
        nv = nivel(ntnb, tips, f_prim, f_div, div)
        c_nivel = nv[["rho_modelo", "spread_real"]].corr().iloc[0, 1]
        c_var = nv[["rho_modelo", "spread_real"]].diff(3).corr().iloc[0, 1]
        beta = np.polyfit(nv["rho_modelo"], nv["spread_real"], 1)
        r_nivel = {"meses": len(nv), "de": f"{nv.index.min():%Y-%m}", "ate": f"{nv.index.max():%Y-%m}",
                   "corr_nivel": round(float(c_nivel), 2), "corr_variacao_3m": round(float(c_var), 2),
                   "inclinacao": round(float(beta[0]), 2), "intercepto": round(float(beta[1]), 2),
                   "erro_medio_abs_ntnb_pp": round(float((nv["ntnb_modelo"] - nv["ntnb"]).abs().mean()), 2)}
        print("Resumo nível:", json.dumps(r_nivel, ensure_ascii=False))
        anual = nv.resample("YE").mean()[["d", "p_esp", "rho_modelo", "ntnb_modelo", "ntnb", "tips", "spread_real"]]
        print(anual.round(2).to_string())
        saida["resumo_nivel"] = r_nivel
        saida["nivel_anual"] = {f"{k:%Y}": {c: round(float(v), 2) for c, v in r.items()} for k, r in anual.iterrows()}
    SAIDA.write_text(json.dumps(saida, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\nGravado em {SAIDA}")


if __name__ == "__main__":
    main()
