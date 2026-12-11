"""Aba Boi — sistema de decisão do boi gordo portado p/ o Valuation Ciano.

Traz o que foi construído no app interno (boi_soja_triggers): semáforo do ciclo
(validado por backtest), relógio do ciclo, poder de compra, paridade em dólar e
válvula de exportação. Tema claro Ciano. Dados em data/boi/ (snapshots).
"""
from __future__ import annotations

import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

_DIR = Path(__file__).resolve().parent / "data" / "boi"

# Paleta Ciano (tema claro)
NAVY = "#132244"
CIANO = "#3FD0E0"
BORDA = "#E2E8F2"
CARD = "#FFFFFF"
TINTA = "#0B1F2A"
VERDE = "#16A34A"
AMBAR = "#B45309"
VERM = "#DC2626"

_COR_SEMAFORO = {"verde": VERDE, "amarelo": AMBAR, "vermelho": VERM}


def _load(nome: str):
    return json.loads((_DIR / nome).read_text(encoding="utf-8"))


def _card(html: str, borda_esq: str | None = None) -> None:
    extra = f"border-left:5px solid {borda_esq};" if borda_esq else ""
    st.markdown(
        f'<div style="background:{CARD};border:1px solid {BORDA};border-radius:14px;'
        f'padding:18px 20px;margin-bottom:16px;{extra}">{html}</div>',
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------- DECISÃO
def _tab_decisao(resumo: dict) -> None:
    s = resumo["semaforo"]
    cor = _COR_SEMAFORO.get(s["cor"], NAVY)
    rotulo = {"verde": "COMPRA (ciclo)", "amarelo": "NEUTRO (ciclo)", "vermelho": "VENDA / short (a validar)"}[s["cor"]]
    _card(
        f'<div style="font-size:12px;letter-spacing:1px;text-transform:uppercase;color:#5B6B8C;">'
        f'🚦 Semáforo do Ciclo — apoio à decisão, não recomendação</div>'
        f'<div style="display:flex;gap:22px;align-items:baseline;flex-wrap:wrap;margin-top:6px;">'
        f'<div style="font-size:30px;font-weight:800;color:{cor};">{rotulo}</div>'
        f'<div style="font-size:30px;font-weight:800;color:{NAVY};">{s["pct"]:.0f}%</div>'
        f'<div style="color:#5B6B8C;font-size:13px;">fêmeas abatidas ({s["tri"]})</div></div>'
        f'<div style="font-weight:700;color:{cor};margin-top:8px;">{s["fase"]}</div>'
        f'<p style="color:{TINTA};font-size:13.5px;margin:8px 0 0;line-height:1.55;">{s["veredito"]}</p>'
        f'<p style="color:#33415C;font-size:12.5px;margin:10px 0 0;line-height:1.5;">📊 {s["evidencia"]}</p>'
        f'<p style="color:{AMBAR};font-size:12.5px;margin:8px 0 0;line-height:1.5;">⚠️ {s["cautela"]}</p>',
        borda_esq=cor,
    )
    st.caption(
        "O que faz ganhar dinheiro no boi é o ciclo das fêmeas (validado: p<0,01, out-of-sample, "
        "sensibilidade). O técnico isolado NÃO passou no backtest."
    )


# ---------------------------------------------------------------- CICLO
def _grafico_overlay(overlay: dict) -> None:
    df = pd.DataFrame(overlay["serie"])
    df["mes"] = pd.to_datetime(df["mes"] + "-01")
    base = alt.Chart(df).encode(x=alt.X("mes:T", title=None))
    preco = base.mark_line(color="#C79A3A", strokeWidth=2).encode(
        y=alt.Y("preco:Q", title="Boi R$/@", axis=alt.Axis(titleColor="#C79A3A"))
    )
    femeas = base.mark_line(color="#6D5BD0", strokeWidth=2).encode(
        y=alt.Y("femeas:Q", title="% fêmeas", axis=alt.Axis(titleColor="#6D5BD0"),
                scale=alt.Scale(zero=False))
    )
    zona = alt.Chart(pd.DataFrame({"y": [45]})).mark_rule(
        color=VERDE, strokeDash=[4, 4]).encode(y="y:Q")
    ch = alt.layer(preco, femeas + zona).resolve_scale(y="independent").properties(height=260)
    st.altair_chart(ch, use_container_width=True)


def _tab_ciclo(resumo: dict, overlay: dict) -> None:
    r = resumo["relogio"]
    prog = min(100, round(r["mesesAndados"] / r["duracaoMediana"] * 100))
    _card(
        f'<div style="font-size:16px;font-weight:700;color:{NAVY};">⏱️ Relógio do Ciclo — quando a alta deve topar</div>'
        f'<p style="color:#5B6B8C;font-size:12px;margin:2px 0 14px;">Perna de alta desde o fundo de mai/25 '
        f'(R$ {r["fundoPreco"]:.0f}). Timing é a parte mais incerta — leia como faixa.</p>'
        f'<div style="display:flex;justify-content:space-between;font-size:12px;color:#5B6B8C;">'
        f'<span>{r["mesesAndados"]} meses andados</span><span>típico ~{r["duracaoMediana"]} meses</span></div>'
        f'<div style="height:12px;border-radius:7px;background:#EEF2F9;border:1px solid {BORDA};overflow:hidden;margin:4px 0 16px;">'
        f'<div style="width:{prog}%;height:100%;background:linear-gradient(90deg,{CIANO},#2BA7C4);"></div></div>'
        f'<div style="display:flex;gap:32px;flex-wrap:wrap;">'
        f'<div><div style="font-size:12px;color:#5B6B8C;">Janela provável do TOPO</div>'
        f'<div style="font-size:22px;font-weight:800;color:{NAVY};">{r["topoMed"]}</div>'
        f'<div style="font-size:12px;color:#5B6B8C;">faixa {r["topoIni"]} – {r["topoFim"]}</div></div>'
        f'<div><div style="font-size:12px;color:#5B6B8C;">Preço-alvo (amplitude típica)</div>'
        f'<div style="font-size:22px;font-weight:800;color:{VERDE};">R$ {r["alvoMed"]}</div>'
        f'<div style="font-size:12px;color:#5B6B8C;">faixa R$ {r["alvoMin"]} – {r["alvoMax"]}</div></div></div>'
        f'<p style="color:#33415C;font-size:12.5px;margin:14px 0 0;line-height:1.5;">🔻 <b>Virada pro short:</b> '
        f'o topo se confirma quando as fêmeas caírem &lt; 40% (retenção) + preço estacionando na faixa-alvo. '
        f'Baixa típica depois: ~−32%.</p>',
    )
    st.markdown(f'<div style="font-size:15px;font-weight:700;color:{NAVY};margin:6px 0 2px;">'
                f'🎯 Preço do boi × % de fêmeas — o ciclo validado</div>', unsafe_allow_html=True)
    st.caption("Faixa acima da linha tracejada (45%) = liquidação = zona de compra. BGI subiu +18%/12m depois dela (96%).")
    _grafico_overlay(overlay)


# ---------------------------------------------------------------- DEMANDA & EXPORTAÇÃO
def _barras(itens, label_key, val_key, destaque_key=None, sufixo="", maxv=None):
    maxv = maxv or max(i[val_key] for i in itens)
    linhas = ""
    for i in itens:
        dest = destaque_key and i.get(destaque_key)
        cor = CIANO if not dest else "#F2B705"
        peso = "800" if dest else "500"
        linhas += (
            f'<div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">'
            f'<span style="width:80px;font-size:12.5px;font-weight:{peso};color:{NAVY};">{i[label_key]}</span>'
            f'<div style="flex:1;background:#EEF2F9;border-radius:5px;overflow:hidden;height:16px;">'
            f'<div style="width:{i[val_key]/maxv*100:.0f}%;height:100%;background:{cor};"></div></div>'
            f'<span style="width:60px;text-align:right;font-size:12.5px;font-weight:{peso};color:{NAVY};">{i[val_key]}{sufixo}</span></div>'
        )
    return linhas


def _tab_demanda(pc: dict, g: dict, e: dict) -> None:
    # Poder de compra
    a = pc["atual"]
    _card(
        f'<div style="font-size:16px;font-weight:700;color:{NAVY};">🛒 Medidor de Demanda — poder de compra do salário</div>'
        f'<p style="color:#5B6B8C;font-size:12px;margin:2px 0 12px;">Arrobas de boi que um salário mínimo compra. '
        f'Teto de demanda interna.</p>'
        f'<div style="display:flex;gap:32px;flex-wrap:wrap;">'
        f'<div><div style="font-size:12px;color:#5B6B8C;">Hoje ({a["mes"]})</div>'
        f'<div style="font-size:26px;font-weight:800;color:{AMBAR};">{a["arrobas"]} arrobas</div>'
        f'<div style="font-size:12px;color:#5B6B8C;">percentil {a["percentil"]}% · {a["vsMedia"]}% vs média</div></div>'
        f'<div><div style="font-size:12px;color:#5B6B8C;">Média histórica</div>'
        f'<div style="font-size:26px;font-weight:800;color:{NAVY};">{pc["media"]} arrobas</div>'
        f'<div style="font-size:12px;color:#5B6B8C;">mín {pc["min"]} · máx {pc["max"]}</div></div></div>'
        f'<p style="color:#33415C;font-size:12.5px;margin:12px 0 0;line-height:1.5;">⚠️ Se o boi for a R$ 470, o salário '
        f'compraria só <b>{pc["stress470"]["smAtual"]} arrobas</b> — no/abaixo do mínimo histórico ({pc["min"]}). '
        f'A demanda interna não sustenta R$ 470; só via exportação.</p>'
    )
    # Paridade
    conc = sorted(g["concorrentes"], key=lambda c: -c["usd"])
    teto_cambio = round(g["atual"]["fx"] * g["tetoCompetitivo"])
    _card(
        f'<div style="font-size:16px;font-weight:700;color:{NAVY};">🌎 Paridade Internacional — boi em dólar</div>'
        f'<div style="display:flex;gap:28px;flex-wrap:wrap;margin-top:6px;">'
        f'<div style="min-width:150px;"><div style="font-size:12px;color:#5B6B8C;">Boi em dólar hoje ({g["atual"]["mes"]})</div>'
        f'<div style="font-size:28px;font-weight:800;color:{AMBAR};">US$ {g["atual"]["usd"]}</div>'
        f'<div style="font-size:12px;color:#5B6B8C;">R$ {g["atual"]["boi"]} ÷ {g["atual"]["fx"]} · máx hist US$ {g["maxHist"]}</div></div>'
        f'<div style="flex:1;min-width:240px;">'
        f'<div style="font-size:12px;color:#5B6B8C;margin-bottom:6px;">Arroba em US$ nos exportadores (abr/26)</div>'
        f'{_barras(conc, "pais", "usd", "destaque", sufixo="", maxv=max(c["usd"] for c in conc))}'
        f'<div style="font-size:11.5px;color:#5B6B8C;margin-top:4px;">🟡 Brasil = o mais barato → espaço até ~US$ {g["tetoCompetitivo"]}.</div></div></div>'
        f'<div style="background:#F4F6FB;border:1px solid {BORDA};border-radius:8px;padding:10px 12px;margin-top:12px;font-size:12.5px;line-height:1.5;color:{TINTA};">'
        f'🔒 <b>Teto ao câmbio de hoje (R$ {g["atual"]["fx"]}):</b> mesmo no teto competitivo US$ {g["tetoCompetitivo"]}, '
        f'o boi só vai a <b>~R$ {teto_cambio}</b>. Sem o dólar subir, estaciona aí.<br>'
        f'💵 <b>Para ir a R$ 470:</b> dólar R$ {g["fxPara470"]["hoje"]} (boi no nível de hoje) a R$ {g["fxPara470"]["teto75"]} (teto US$ 75).</div>'
    )
    # Válvula de exportação
    cot = e["cota"]
    cats = "".join(
        f'<div style="display:flex;gap:10px;margin-bottom:9px;">'
        f'<div style="min-width:92px;font-size:12px;font-weight:700;color:{c["cor"]};border-left:3px solid {c["cor"]};padding-left:8px;">{c["data"]}</div>'
        f'<div style="font-size:12.5px;line-height:1.5;color:{TINTA};"><b>{c["titulo"]}.</b> {c["detalhe"]}</div></div>'
        for c in e["catalisadores"]
    )
    _card(
        f'<div style="font-size:16px;font-weight:700;color:{NAVY};">🚢 Válvula de Exportação — quem compra nosso boi</div>'
        f'<p style="color:#5B6B8C;font-size:12px;margin:2px 0 10px;">China = acelerador da demanda (move o preço); '
        f'EUA = teto em dólar + pneu reserva. Destinos por fatia do volume ({e["referencia"]}).</p>'
        f'{_barras(e["destinos"], "pais", "fatia", sufixo="%")}'
        f'<div style="background:#FBEBEB;border:1px solid #F3C7C7;border-radius:8px;padding:10px 12px;margin:12px 0;font-size:12.5px;line-height:1.5;color:{TINTA};">'
        f'🔴 <b>Por que travou em R$400:</b> a China desacelerou ({e["chinaSwing"]["de"]}% → {e["chinaSwing"]["ate"]}%, '
        f'{e["chinaSwing"]["quando"]}) — esgotou a cota de 2026 em {cot["esgotou2026"]} e paga +{cot["sobretaxa"]}% acima dela.</div>'
        f'<div style="font-size:12.5px;color:{TINTA};margin-bottom:10px;"><b>Cota China:</b> 2026 {cot["mt2026"]} Mt · '
        f'2027 <b>{cot["mt2027"]} Mt</b> (+{cot["variacao2027"]}%) · 2028 {cot["mt2028"]} Mt. Já fixada; acima, +{cot["sobretaxa"]}%.</div>'
        f'<div style="font-size:12px;color:#5B6B8C;margin-bottom:6px;">📅 Catalisadores a vigiar</div>{cats}'
        f'<p style="color:#33415C;font-size:12.5px;margin:6px 0 0;line-height:1.5;">🎯 <b>Evento nº1 pros R$470:</b> '
        f'a negociação Brasil–China de jan/2027 pra remover a salvaguarda — alinhada com o topo do ciclo (mai/27).</p>'
    )


# ---------------------------------------------------------------- ENTRADA
def render() -> None:
    resumo = _load("boi_resumo.json")
    overlay = _load("boi-femeas-overlay.json")
    pc = _load("poder-compra.json")
    g = _load("paridade-global.json")
    e = _load("exportacao.json")

    t1, t2, t3 = st.tabs(["📊 Decisão", "🔄 Ciclo", "🚢 Demanda & Exportação"])
    with t1:
        _tab_decisao(resumo)
    with t2:
        _tab_ciclo(resumo, overlay)
    with t3:
        _tab_demanda(pc, g, e)
