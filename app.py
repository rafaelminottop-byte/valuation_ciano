"""
Interface web local (Streamlit) para o valuation Ciano.

Rode com:
    streamlit run app.py

Layout alinhado ao design system da Ciano Investimentos (azul-marinho #0E2266,
destaque #3B82F6, cards de métrica, logo). Permite buscar um ticker no
Fundamentus (ou digitar Preço e P/EBIT à mão), editar as premissas e os 3
cenários, e ver o valuation por ação com o veredito automático.
"""

import base64
import html
import json
import re
from datetime import date
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import importlib
import sys

# O Streamlit Cloud às vezes atualiza o app.py mas mantém na memória versões
# antigas dos outros módulos (ImportError após o deploy). Se algum módulo do
# projeto em memória estiver sem as funções novas, recarrega na ordem certa.
_FUNCOES_NOVAS = {
    "valuation_engine": "conversao_por_base",
    "lentes": "crescimento_fase1_implicito",
    "fundamentus_scraper": "checar_12m",
}
if any(m in sys.modules and not hasattr(sys.modules[m], f) for m, f in _FUNCOES_NOVAS.items()):
    for _m in ("valuation_engine", "fundamentus_scraper", "lentes", "lote", "ranking",
               "screener", "mercado_eua", "dolar_justo"):
        if _m in sys.modules:
            importlib.reload(sys.modules[_m])

import ibov_ciclo
from teses import buscar_tese
from valuation_engine import (
    CENARIOS_PADRAO,
    PREMISSAS_EUA,
    PREMISSAS_PADRAO,
    calcular_valuation_completo,
    conversao_por_base,
)

# --- Paleta da marca (design system Ciano v1.1) ---
# Setores do Yahoo (inglês) -> português, para o screener de ações americanas.
_SETORES_PT = {
    "Technology": "Tecnologia",
    "Industrials": "Indústria",
    "Financial Services": "Financeiro",
    "Consumer Cyclical": "Consumo cíclico",
    "Healthcare": "Saúde",
    "Consumer Defensive": "Consumo defensivo",
    "Communication Services": "Comunicação",
    "Energy": "Energia",
    "Real Estate": "Imobiliário",
    "Basic Materials": "Materiais básicos",
    "Utilities": "Utilidades (energia/água)",
}

# Tema claro ("cinza neutro" estilo Oceans14): marinho + cinza + branco dominam,
# dourado só em detalhe, verde/vermelho só para alta/baixa.
COR_BG = "#F4F7F8"       # fundo da página (quase branco, como o site)
COR_ACCENT = "#0FA3B8"   # ciano legível (linhas de gráfico, links/hover)
COR_CIANO = "#3FD0E0"    # ciano vivo da marca (SÓ preenchimento/destaque, nunca texto)
COR_LIGHT = "#334155"    # texto/labels de eixo em gráficos claros (escuro p/ contraste)
COR_CARD = "#FFFFFF"     # card branco
COR_BORDA = "#E2E8F2"    # borda clara
COR_INK = "#0B1F2A"      # texto principal (marinho-teal escuro, como o site)
COR_INK2 = "#0B1F2A"     # texto secundário
COR_MUT = "#4F6470"      # muted (ainda bem legível)
COR_NAVY = "#0B1F2A"     # marca marinho-teal
COR_GOLD = "#C69A2E"     # dourado para TEXTO (contraste ok)
COR_GOLD_HI = "#FFD666"  # dourado claro (SÓ preenchimento/destaque em fundo escuro)

LOGO_PATH = Path(__file__).resolve().parent / "assets" / "ciano_logo_branco.png"

VEREDITO_CONFIG = {
    "desconto": {"rotulo": "Desconto", "cor": "#22C55E", "emoji": "▲",
                 "texto": "O preço está abaixo de todos os cenários."},
    "sobrepreco": {"rotulo": "Sobrepreço", "cor": "#EF4444", "emoji": "▼",
                   "texto": "O preço está acima de todos os cenários."},
    "dentro_da_faixa": {"rotulo": "Dentro da faixa", "cor": "#F59E0B", "emoji": "＝",
                        "texto": "O preço está dentro da faixa dos cenários."},
}


def montar_cenarios(valores: dict) -> dict:
    """Monta o dict de cenários a partir dos valores editados na interface.

    ``valores`` mapeia nome_cenario -> {"g1": float, "g2": float} em fração
    (ex.: 0.10 para 10%). Função pura, isolada da UI para ser testável.
    """
    return {
        nome: {"crescimento_fase_1": v["g1"], "crescimento_fase_2": v["g2"]}
        for nome, v in valores.items()
    }


def _pct_para_fracao(valor_pct: float) -> float:
    return valor_pct / 100.0


def _fmt_brl(valor: float) -> str:
    """Formata número no padrão brasileiro: 1234.5 -> '1.234,50'."""
    return f"{valor:,.2f}".replace(",", "§").replace(".", ",").replace("§", ".")


def _logo_data_uri() -> str | None:
    if not LOGO_PATH.exists():
        return None
    mime = "image/svg+xml" if LOGO_PATH.suffix == ".svg" else "image/png"
    b64 = base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _injetar_css() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=Space+Grotesk:wght@500;600;700&display=swap');
        html, body, [class*="st-"], [class*="css-"], .stMarkdown, .stButton button,
        input, textarea, select, button, [data-testid] {
            font-family: 'Inter', system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif !important;
        }
        /* Restaura a fonte de ÍCONES (senão a ligadura vira texto 'arrow' sobre o título) */
        [data-testid="stIconMaterial"], span[data-testid="stIconMaterial"],
        .material-icons, .material-icons-outlined, .material-icons-round,
        .material-symbols-outlined, .material-symbols-rounded,
        [class*="material-symbols"], [class*="material-icons"], .stExpander summary svg + span {
            font-family: 'Material Symbols Rounded', 'Material Symbols Outlined',
                         'Material Icons', 'Material Icons Outlined' !important;
        }
        .stApp {background: #F4F7F8;}
        #MainMenu, footer, header {visibility: hidden;}
        .block-container {
            padding-top: 1.2rem; padding-bottom: 4rem; max-width: 1160px;
            margin-left: auto; margin-right: auto;
        }
        /* Navegação foi pro topo: a barra lateral some por completo */
        section[data-testid="stSidebar"] {display: none !important;}
        [data-testid="stSidebarCollapseButton"], [data-testid="collapsedControl"],
        [data-testid="stSidebarCollapsedControl"] {display: none !important;}

        /* Base tipográfica: quase tudo abaixo está em rem, então a raiz escala
           o app inteiro. 18px dá leitura confortável com mais respiro/organização. */
        html {font-size: 18px;}
        body, .stMarkdown, .stMarkdown p, .stMarkdown li {color: #132244;}
        .stMarkdown p, .stMarkdown li, label, .stRadio label, .stCheckbox label {font-size: 1.02rem;}
        [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p,
        [data-testid="stCaptionContainer"] span, [data-testid="stCaptionContainer"] li {
            font-size: 0.94rem; line-height: 1.6; color: #132244 !important; font-weight: 500;
        }
        /* Rótulos de campos (number/text/select/radio/checkbox) bem escuros p/ leitura */
        label p, [data-testid="stWidgetLabel"] p, .stNumberInput label, .stTextInput label,
        .stSelectbox label, .stRadio label, .stCheckbox label, .stTextArea label {
            color: #132244; font-weight: 600;
        }
        [data-testid="stMetricValue"] {font-size: 2rem; font-weight: 800; color: #132244;}
        [data-testid="stMetricLabel"] p {font-size: 0.9rem; letter-spacing: 0.02em; color: #132244;}
        div[data-testid="stDataFrame"] {font-size: 1rem;}
        /* Campos e botões com mais respiro */
        .stTextInput input, .stNumberInput input, .stTextArea textarea,
        .stSelectbox div[data-baseweb="select"] {font-size: 1rem;}
        .stButton button {font-size: 1rem; font-weight: 700; padding: 0.55rem 1.4rem; border-radius: 10px;}
        /* Abas maiores e mais legíveis */
        .stTabs [data-baseweb="tab-list"] {gap: 6px;}
        .stTabs [data-baseweb="tab"] {
            font-size: 1rem; font-weight: 700; padding: 10px 18px; border-radius: 10px 10px 0 0;
        }
        .stTabs [aria-selected="true"] {color: #0B1F2A !important;}
        .stTabs [data-baseweb="tab-highlight"] {background: #3FD0E0 !important;}
        .stExpander summary p {font-size: 0.98rem; font-weight: 600;}

        h1 {font-size: 2.6rem; margin-bottom: 0.2rem;}
        h1, h2, h3, h4 {
            color: #0B1F2A; font-weight: 700; letter-spacing: -0.02em;
            font-family: 'Space Grotesk', 'Inter', system-ui, sans-serif !important;
        }

        /* Caixa única do resultado: cenários (colunas) x métodos (linhas) */
        .ciano-matriz {
            width: 100%; border-collapse: separate; border-spacing: 0;
            background: #FFFFFF; border: 1px solid #E2E8F2;
            border-radius: 16px; overflow: hidden; margin: 8px 0 6px 0;
            box-shadow: 0 1px 2px rgba(19,34,74,.06), 0 2px 8px rgba(19,34,74,.05);
        }
        .ciano-matriz th, .ciano-matriz td {padding: 16px 18px; text-align: center;}
        .ciano-matriz thead th {
            background: #F4F6FB; color: #132244; font-size: 0.86rem; font-weight: 800;
            letter-spacing: 0.10em; text-transform: uppercase;
            border-bottom: 1px solid #E2E8F2;
        }
        .ciano-matriz tbody th {
            background: #F4F6FB; color: #132244; text-align: left;
            font-weight: 800; font-size: 1.02rem; border-right: 1px solid #E2E8F2;
        }
        .ciano-matriz tbody th small {
            display: block; color: #132244; font-weight: 600;
            font-size: 0.80rem; margin-top: 3px; text-transform: none; letter-spacing: 0;
        }
        .ciano-matriz tbody tr + tr th, .ciano-matriz tbody tr + tr td {
            border-top: 1px solid #E2E8F2;
        }
        .ciano-matriz td .v {color: #132244; font-size: 1.75rem; font-weight: 800; line-height: 1.15;}
        .ciano-matriz td .u {font-size: 0.98rem; font-weight: 700; margin-top: 4px;}
        .ciano-matriz td .na {color: #AAB4CB; font-size: 1.2rem; font-weight: 700;}
        .ciano-preco {
            color: #132244; font-size: 1.05rem; font-weight: 600; margin: 2px 0 2px 0;
        }
        .ciano-preco b {color: #132244; font-size: 1.25rem;}

        /* Tese no formato "card" (análise própria) */
        .tese-cab {display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 6px;}
        .tese-tag {
            background: #E3F1F3; color: #00586A; border: 1px solid #BFE6EC;
            font-size: 0.86rem; font-weight: 700; padding: 3px 12px; border-radius: 20px;
        }
        .tese-sub {
            color: #13224A; font-size: 0.86rem; font-weight: 800; letter-spacing: 0.10em;
            text-transform: uppercase; margin: 18px 0 6px 0;
        }
        .tese-data {
            color: #132244; font-size: 0.86rem; font-weight: 600;
            border: 1px solid #E2E8F2; border-radius: 8px; padding: 3px 10px;
        }
        .tese-resumo {
            color: #132244; font-size: 0.96rem; line-height: 1.6; margin: 8px 0 2px 0;
        }
        .noti {
            background: #FFFFFF; border: 1px solid #E2E8F2; border-radius: 12px;
            padding: 12px 16px; margin-bottom: 9px;
            box-shadow: 0 1px 2px rgba(19,34,74,.06);
        }
        .noti.hit {border-left: 4px solid #16A34A;}
        .noti a {color: #132244; font-weight: 600; font-size: 1rem; text-decoration: none; line-height: 1.4;}
        .noti a:hover {text-decoration: underline; color: #0FA3B8;}
        .noti-meta {display: block; color: #132244; font-size: 0.82rem; margin-top: 5px;}
        .noti-gat {
            display: inline-block; background: #DCFCE7; color: #15803D; font-size: 0.74rem;
            font-weight: 700; padding: 1px 8px; border-radius: 20px; margin: 0 5px 5px 0;
        }
        .tese-tag.gat-chip {background:#F1F4FA; color:#132244; border-color:#E2E8F2; font-weight:600;}

        .ciano-brand {display: inline-block; margin-bottom: 4px; background: #0B1F2A;
            padding: 14px 22px 10px; border-radius: 14px;}
        .ciano-brand img {height: 88px; width: auto; display: block;}
        .ciano-invest {
            color: #FFD666; font-size: 0.92rem; font-weight: 600;
            letter-spacing: 0.30em; text-align: right; margin-top: -10px; padding-right: 3px;
        }
        .ciano-sub {color: #132244; font-size: 1.02rem; margin: 0 0 4px 0;}

        .ciano-label {
            color: #13224A; font-size: 0.80rem; font-weight: 800;
            letter-spacing: 0.14em; text-transform: uppercase; margin: 26px 0 10px 0;
            padding-bottom: 6px; border-bottom: 2px solid #E2E8F2;
        }

        .ciano-verdict {
            display: inline-flex; align-items: center; gap: 12px;
            padding: 14px 26px; border-radius: 16px; font-weight: 800;
            font-size: 1.35rem; color: #fff; margin: 2px 0 6px 0;
        }
        .ciano-verdict small {font-weight: 500; font-size: 0.82rem; color: #F1F5FF; opacity: .95;}

        .ciano-cards {display: flex; gap: 20px; margin: 6px 0 8px 0; flex-wrap: wrap;}
        .ciano-card {
            flex: 1; min-width: 190px; background: #FFFFFF;
            border: 1px solid #E2E8F2; border-radius: 16px; padding: 22px 24px;
            box-shadow: 0 1px 2px rgba(19,34,74,.06), 0 2px 8px rgba(19,34,74,.05);
            transition: border-color .15s, box-shadow .15s, transform .15s;
        }
        .ciano-card:hover {border-color: #3FD0E0; box-shadow: 0 2px 12px rgba(63,208,224,.22); transform: translateY(-1px);}
        .ciano-card .lbl {
            color: #132244; font-size: 0.78rem; font-weight: 700;
            letter-spacing: 0.10em; text-transform: uppercase;
        }
        .ciano-card .val {color: #132244; font-size: 2.1rem; font-weight: 800; margin: 8px 0 2px 0;}
        .ciano-card .sub {font-size: 0.95rem; font-weight: 700; color: #132244;}

        /* Botão primário estilo CTA da marca */
        .stButton > button {
            background: #3FD0E0; color: #0B1F2A; border: none; border-radius: 30px;
            padding: 0.55rem 1.6rem; font-weight: 800; transition: filter .15s, box-shadow .15s;
            box-shadow: 0 1px 2px rgba(11,31,42,.10);
        }
        .stButton > button:hover {filter: brightness(1.05); color: #0B1F2A; box-shadow: 0 3px 10px rgba(63,208,224,.35);}

        section[data-testid="stSidebar"] {background: #FFFFFF; border-right: 1px solid #E2E8F2;}
        section[data-testid="stSidebar"] h2, section[data-testid="stSidebar"] h3 {color: #132244;}

        div[data-testid="stDataFrame"] {border: 1px solid #E2E8F2; border-radius: 14px;}

        .tese-setor {color: #132244; margin: -2px 0 8px 0; font-size: 0.95rem;}
        .tese-texto {color: #132244; line-height: 1.55; margin-bottom: 14px;}
        .tese-box {
            background: #FFFFFF; border: 1px solid #E2E8F2; border-radius: 16px;
            padding: 16px 20px; height: 100%;
            box-shadow: 0 1px 2px rgba(19,34,74,.06), 0 2px 8px rgba(19,34,74,.05);
        }
        .tese-box .tese-h {
            font-weight: 800; letter-spacing: 0.08em; text-transform: uppercase;
            font-size: 0.80rem; margin-bottom: 8px;
        }
        .tese-box ul {margin: 0; padding-left: 20px;}
        .tese-box li {color: #132244; font-size: 0.96rem; margin-bottom: 10px; line-height: 1.55;}
        .tese-fortes {border-left: 4px solid #16A34A;}
        .tese-fortes .tese-h {color: #15803D;}
        .tese-fracos {border-left: 4px solid #DC2626;}
        .tese-fracos .tese-h {color: #B91C1C;}

        /* ---- Navegação por páginas na sidebar (radio estilizado como menu) ---- */
        section[data-testid="stSidebar"] {padding-top: 6px;}
        .nav-grupo {
            color: #132244; font-size: 0.70rem; font-weight: 800; letter-spacing: 0.16em;
            text-transform: uppercase; margin: 16px 10px 6px;
        }
        .nav-grupo:first-of-type {margin-top: 4px;}
        section[data-testid="stSidebar"] div[role="radiogroup"] {gap: 3px;}
        section[data-testid="stSidebar"] div[role="radiogroup"] > label {
            width: 100%; margin: 0; padding: 9px 14px; border-radius: 10px; cursor: pointer;
            color: #132244; font-weight: 600; transition: background .12s, color .12s;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {background: #F1F4FA;}
        section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child {display: none;}
        section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {
            background: #E7F7FA; color: #0B1F2A; box-shadow: inset 3px 0 0 #3FD0E0;
        }
        section[data-testid="stSidebar"] div[role="radiogroup"] label p {font-size: 1rem; font-weight: 600;}
        /* separador acima do bloco de premissas, que aparece só nas páginas de análise */
        section[data-testid="stSidebar"] [data-testid="stHeading"] h2 {
            font-size: 0.72rem; font-weight: 800; letter-spacing: 0.14em; text-transform: uppercase;
            color: #132244; margin-top: 10px;
        }

        /* Tabela de resultado rola na horizontal em telas estreitas, sem estourar a página */
        .ciano-matriz-wrap {width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch;}
        .ciano-matriz {min-width: 520px;}

        /* ---- Barra de navegação no TOPO (estilo institucional) ---- */
        .topbar {
            display: flex; align-items: center; gap: 18px; flex-wrap: wrap;
            padding: 10px 0 14px 0; margin-bottom: 8px;
            border-bottom: 1px solid #E2E8F2;
        }
        .topbar-brand {display: flex; align-items: center; gap: 10px;}
        .topbar-brand .mark {
            width: 34px; height: 34px; border-radius: 9px; background: #0B1F2A;
            display: inline-flex; align-items: center; justify-content: center;
        }
        .topbar-brand .mark img {height: 22px; width: auto; display: block;}
        .topbar-brand .wm {
            font-family: 'Space Grotesk','Inter',sans-serif; font-weight: 700;
            font-size: 1.25rem; color: #0B1F2A; letter-spacing: -0.01em;
        }
        /* o radio horizontal da navegação vira uma fileira de pills */
        div[role="radiogroup"][aria-label="Navegacao principal"] {
            display: flex; flex-wrap: wrap; gap: 4px; align-items: center;
        }
        div[role="radiogroup"][aria-label="Navegacao principal"] label {
            margin: 0; padding: 8px 15px; border-radius: 22px; cursor: pointer;
            color: #0B1F2A; font-weight: 600; transition: background .12s, color .12s;
        }
        div[role="radiogroup"][aria-label="Navegacao principal"] label:hover {background: #E7F7FA;}
        /* esconde a bolinha do radio — cobre as duas estruturas de versão do Streamlit:
           (local antigo) a bolinha é o 1º filho <div> do label;
           (nuvem novo) é o 1º item dentro do container de conteúdo do label. */
        div[role="radiogroup"][aria-label="Navegacao principal"] label > div:first-child,
        div[role="radiogroup"][aria-label="Navegacao principal"] label[data-testid="stRadioOption"] > div:last-child > :first-child {display: none;}
        div[role="radiogroup"][aria-label="Navegacao principal"] label p {font-size: 0.98rem; font-weight: 600; color: #0B1F2A;}
        div[role="radiogroup"][aria-label="Navegacao principal"] label:has(input:checked) {background: #0B1F2A;}
        div[role="radiogroup"][aria-label="Navegacao principal"] label:has(input:checked) p {color: #fff;}
        /* ícones de linha (Material) no menu: alinhados, na cor do texto */
        div[role="radiogroup"][aria-label="Navegacao principal"] [data-testid="stIconMaterial"] {
            font-size: 18px; color: #334155; vertical-align: -4px; margin-right: 1px;
        }
        div[role="radiogroup"][aria-label="Navegacao principal"] label:has(input:checked) [data-testid="stIconMaterial"] {color: #fff;}

        /* ---- Hero institucional (olho + título + subtítulo) ---- */
        .hero {margin: 18px 0 30px 0;}
        .hero .eyebrow {
            color: #0FA3B8; font-size: 0.80rem; font-weight: 700;
            letter-spacing: 0.22em; text-transform: uppercase; margin-bottom: 14px;
        }
        .hero h1.htitle {
            font-family: 'Space Grotesk','Inter',sans-serif; font-weight: 600;
            font-size: 3.1rem; line-height: 1.04; letter-spacing: -0.03em;
            color: #0B1F2A; margin: 0 0 14px 0; max-width: 18ch;
        }
        .hero .hsub {color: #3A4D57; font-size: 1.12rem; line-height: 1.5; max-width: 60ch; margin: 0;}

        /* Tabela de resultado rola na horizontal em telas estreitas, sem estourar a página */
        .ciano-matriz-wrap {width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch;}
        .ciano-matriz {min-width: 520px;}

        /* ---- Responsivo: tablet ---- */
        @media (max-width: 900px) {
            html {font-size: 16.5px;}
            .block-container {margin-left: auto; margin-right: auto; padding-left: 1.2rem; padding-right: 1.2rem;}
            .ciano-brand img {height: 78px;}
            h1 {font-size: 2rem;}
        }
        /* ---- Responsivo: celular ---- */
        @media (max-width: 640px) {
            html {font-size: 15px;}
            .block-container {padding-top: 1.4rem; padding-left: 0.9rem; padding-right: 0.9rem;}
            .ciano-brand img {height: 60px;}
            .ciano-invest {font-size: 0.78rem; letter-spacing: 0.22em;}
            h1 {font-size: 1.7rem; margin-top: 26px !important;}
            .ciano-cards {gap: 12px;}
            .ciano-card {min-width: 100%; padding: 16px 18px;}
            .ciano-card .val {font-size: 1.7rem;}
            .ciano-matriz td .v {font-size: 1.4rem;}
            .ciano-matriz th, .ciano-matriz td {padding: 12px 12px;}
            [data-testid="stMetricValue"] {font-size: 1.6rem;}
            .ciano-verdict {font-size: 1.1rem; padding: 12px 18px;}
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


# Glyph "atividade/gráfico" em ciano — a marca do topo (como o ícone do site).
_MARCA_SVG = (
    '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#3FD0E0" '
    'stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M3 12h3l2.5 6 4-13 2.5 7h4"/></svg>'
)

# Olho (eyebrow) + título + subtítulo de cada página — dá o ar institucional do site.
_HERO = {
    "🔎 Empresa": ("Análise fundamentalista", "Quanto vale a empresa?",
                   "Preço justo por DCF e múltiplos, com cenários de crescimento e a TIR que o mercado está exigindo hoje."),
    "📊 Screener": ("Varredura do mercado", "Screener",
                    "Filtra a bolsa inteira por desconto no valuation ou por crescimento de lucro — e entrega os nomes que merecem um olhar."),
    "⭐ Carteira": ("Suas posições", "Carteira",
                   "Avalia todas as empresas da sua carteira de uma vez e mostra onde está o maior potencial."),
    "🏅 Ranking": ("Comparativo", "Ranking de oportunidades",
                  "As teses próprias da Ciano ordenadas por upside, lado a lado."),
    "🔀 Cenários": ("Leitura de ciclo", "Ciclos de mercado",
                   "Onde o Ibovespa está no ciclo e quais alavancas sustentam (ou derrubam) a alta."),
    "🧭 Decisão": ("Painel de decisão", "O que o placar diz hoje",
                  "Três sinais sobre o Ibovespa, o que já funcionou e o contexto para acompanhar."),
    "🔮 Preditivo": ("Assimetria do Ibov", "Ibovespa preditivo",
                    "Score de continuidade e banda de exposição — mede a assimetria do ciclo, com a amostra à mostra."),
    "📍 POSITION": ("Método Mograbi", "POSITION",
                   "Quais ações estão com a compra autorizada hoje, onde fica a ordem, o stop e quanto comprar."),
    "📈 Lucros": ("Resultados agregados", "Lucros & EBIT",
                 "Os lucros e o EBIT do Ibovespa e das Small Caps, somados ano a ano — subindo ou caindo, e por setor."),
    "📉 Macro": ("Panorama macro", "Indicadores econômicos",
                "Selic, IPCA, juro real e câmbio — o pano de fundo que move os preços."),
    "🏛️ Fiscal": ("Fiscal × Copom", "O fiscal e a Selic",
                  "Primário, dívida e Focus fiscal; por onde isso chega no Copom; e o que a curva de juros já precifica."),
    "💵 Câmbio": ("Dólar e risco-país", "Câmbio",
                 "O real justo pelo diferencial de juros e pelo risco-Brasil, atualizado ao vivo."),
    "🌎 Estrangeiro": ("Fluxo de investidores", "Capital estrangeiro",
                      "Entrada e saída do investidor estrangeiro na B3, saldo oficial em D+2."),
    "📰 Notícias": ("Acompanhamento", "Notícias do dia",
                   "O noticiário que mexe com as suas teses, reunido num lugar só."),
    "🏦 Gestoras": ("Cartas do buy-side", "Cartas das gestoras",
                   "O que as principais gestoras do Brasil estão escrevendo — panorama de consenso e resumo carta a carta."),
    "🏢 FII": ("Fundos imobiliários", "Panorama dos FIIs",
              "Desconto sobre o patrimônio e yield por segmento, comparados com a Selic."),
    "🗂️ Acompanhamento": ("Carteira", "Acompanhamento da carteira",
                         "Todos os ativos por classe e a saúde financeira das empresas e FIIs."),
    "🔔 Gatilhos": ("Monitor técnico", "Gatilhos",
                   "Quem está perto de um ponto de decisão técnico no Ibovespa, Small Caps e IFIX."),
    "🐂 Boi": ("Ciclo pecuário", "Boi gordo",
               "Decisão pelo ciclo das fêmeas (validado), poder de compra, boi em dólar e a válvula de exportação."),
}


# Rótulos exibidos no menu (só texto, sem ícone — estilo minimalista). As CHAVES
# continuam sendo os identificadores internos das páginas (com emoji) — só a
# exibição muda, via format_func.
_ROTULO_NAV = {
    "🔎 Empresa": "Valuation",
    "📊 Screener": "Screener",
    "⭐ Carteira": "Carteira",
    "🏅 Ranking": "Ranking",
    "🔀 Cenários": "Ciclos",
    "🧭 Decisão": "Decisão",
    "📍 POSITION": "POSITION",
    "🔮 Preditivo": "Preditivo",
    "📈 Lucros": "Lucros",
    "📉 Macro": "Macro",
    "🏛️ Fiscal": "Fiscal",
    "💵 Câmbio": "Câmbio",
    "🌎 Estrangeiro": "Estrangeiro",
    "📰 Notícias": "Notícias",
    "🏦 Gestoras": "Gestoras",
    "🏢 FII": "FII",
    "🔔 Gatilhos": "Gatilhos",
    "🗂️ Acompanhamento": "Acompanhamento",
    "🐂 Boi": "Boi",
}


def _topbar(ordem: list) -> str:
    """Barra de navegação no topo (marca à esquerda, páginas em pills). Devolve a página."""
    com_senha = bool(st.session_state.get("_auth_ok"))
    if com_senha:
        col_marca, col_nav, col_sair = st.columns([1.2, 6, 0.8])
    else:
        col_marca, col_nav = st.columns([1.2, 6])
    with col_marca:
        st.markdown(
            f'<div class="topbar-brand"><span class="mark">{_MARCA_SVG}</span>'
            f'<span class="wm">Ciano</span></div>',
            unsafe_allow_html=True,
        )
    with col_nav:
        pagina = st.radio("Navegacao principal", ordem, horizontal=True,
                          label_visibility="collapsed",
                          format_func=lambda p: _ROTULO_NAV.get(p, p))
    if com_senha:
        with col_sair:
            if st.button("Sair", key="_sair", help="Encerra o acesso; será pedida a senha de novo"):
                for k in ("_auth_ok", "_senha"):
                    st.session_state.pop(k, None)
                st.rerun()
    st.markdown('<div style="border-bottom:1px solid #E2E8F2;margin:-4px 0 6px;"></div>',
                unsafe_allow_html=True)
    return pagina


def _hero(pagina: str) -> None:
    dados = _HERO.get(pagina)
    if not dados:
        return
    olho, titulo, sub = dados
    st.markdown(
        f'<div class="hero"><div class="eyebrow">{html.escape(olho)}</div>'
        f'<h1 class="htitle">{html.escape(titulo)}</h1>'
        f'<p class="hsub">{html.escape(sub)}</p></div>',
        unsafe_allow_html=True,
    )


def _celula(r, preco_atual: float, moeda: str) -> str:
    """Uma célula da matriz: preço justo + upside colorido (ou '—' se não se aplica)."""
    if r is None:
        return '<td><span class="na">—</span></td>'
    up = r.upside_percentual
    cor = "#16A34A" if up >= 0 else "#DC2626"
    sinal = "+" if up >= 0 else ""
    return (
        f'<td><div class="v">{moeda} {_fmt_brl(r.valuation_final_por_acao)}</div>'
        f'<div class="u" style="color:{cor};">{sinal}{up:.0f}%</div></td>'
    )


def _celula_tma(tma) -> str:
    """Célula da TIR implícita — o retorno que o mercado exige para pagar o preço de hoje."""
    if tma is None:
        return '<td><span class="na">&gt;600%</span></td>'
    # Uma TIR implícita muito alta não é o mercado sendo irracional: é sinal de que
    # o fluxo usado não pertence ao acionista (dívida). Destacamos em ÂMBAR (atenção:
    # número possivelmente irreal) — não em vermelho, que aqui significaria "baixa".
    cor = "#B45309" if tma > 0.40 else "#132244"
    return f'<td><div class="v" style="color:{cor};">{tma*100:.1f}%</div></td>'


def _linhas_multiplo(ticker: str, preco_atual: float, lpa, ebit_por_acao=None, div_liq_ebit=None) -> list:
    """Linhas extras da tabela: P/L do setor, P/L pelo juro real e EV/EBIT do setor."""
    if not lpa or lpa <= 0:
        return []
    import multiplos_historicos as mh

    dados = mh.carregar()
    if not dados:
        return []
    try:
        import setores_b3

        setor = setores_b3.garantir_setores([ticker]).get(ticker) or ""
    except Exception:  # noqa: BLE001 - sem setor, cai no múltiplo do mercado todo
        setor = ""
    try:
        from macro import _ntnb_10a

        ntnb = _ntnb_10a().get("valor")
    except Exception:  # noqa: BLE001
        ntnb = None
    nome_setor = _SETOR_ROTULO.get(setor, "mercado")
    linhas = [("P/L do setor", f"histórico: {nome_setor}",
               mh.resultado_por_multiplo(lpa, preco_atual, mh.multiplos_setor(setor, dados)))]
    if ntnb is not None:
        linhas.append(("P/L pelo juro real", f"NTN-B hoje {ntnb:.1f}%",
                       mh.resultado_por_multiplo(lpa, preco_atual, mh.multiplos_juro_real(ntnb, dados))))
    if setor != "Financial Services":   # EV/EBIT não faz sentido para banco
        linhas.append(("EV/EBIT do setor", f"histórico: {nome_setor}, desconta a dívida",
                       mh.resultado_ev_ebit(ebit_por_acao, div_liq_ebit, preco_atual, mh.multiplos_ev_ebit(setor, dados))))
    return linhas


_SETOR_ROTULO = {
    "Basic Materials": "commodities", "Energy": "petróleo e gás", "Financial Services": "bancos e financeiro",
    "Utilities": "elétricas e saneamento", "Consumer Defensive": "consumo básico",
    "Consumer Cyclical": "varejo e consumo cíclico", "Industrials": "indústria",
    "Real Estate": "imobiliário", "Communication Services": "comunicação", "Healthcare": "saúde",
    "Technology": "tecnologia",
}


def _render_resultado(ticker: str, preco_atual: float, resultado_ebit: dict,
                      resultado_lpa: dict = None, moeda: str = "R$",
                      tma_lucro: float = None, tma_ebit: float = None,
                      tem_lpa: bool = True, extras: list = None,
                      mostrar_tir: bool = True, titulo: str = "Resultado") -> None:
    """Caixa única: cenários (colunas) × métodos LPA/EBIT (linhas) + TIR implícita.

    `extras`: linhas a mais, (rótulo, sub, resultado) — sem TIR implícita (comparação por múltiplo)."""
    cenarios = list(resultado_ebit["resultados"].keys())

    def linha(rotulo: str, sub: str, resultado: dict, tma_impl, mostrar_tma: bool) -> str:
        celulas = "".join(
            _celula((resultado or {}).get("resultados", {}).get(c), preco_atual, moeda)
            for c in cenarios
        )
        tma_td = ("" if not mostrar_tir else
                  _celula_tma(tma_impl) if mostrar_tma else '<td><span class="na">—</span></td>')
        return f"<tr><th>{rotulo}<small>{sub}</small></th>{celulas}{tma_td}</tr>"

    cabecalho = "".join(f"<th>{c.capitalize()}</th>" for c in cenarios)
    tabela = (
        '<div class="ciano-matriz-wrap">'
        '<table class="ciano-matriz">'
        '<thead><tr><th style="text-align:left;">Preço justo por ação</th>'
        f'{cabecalho}{"<th>TIR implícita</th>" if mostrar_tir else ""}</tr></thead>'
        "<tbody>"
        + linha("Método LPA", "sobre o lucro líquido", resultado_lpa, tma_lucro, tem_lpa)
        + linha("Método EBIT", "sobre o EBIT", resultado_ebit, tma_ebit, True)
        + "".join(linha(r, sb, res, None, False) for r, sb, res in (extras or []) if res)
        + "</tbody></table></div>"
    )

    st.markdown(f'<div class="ciano-label">{titulo}</div>', unsafe_allow_html=True)
    st.markdown(
        f'<div class="ciano-preco">{ticker} — preço atual <b>{moeda} {_fmt_brl(preco_atual)}</b></div>',
        unsafe_allow_html=True,
    )
    st.markdown(tabela, unsafe_allow_html=True)
    if mostrar_tir:
      st.caption(
        "Cada célula: preço justo por ação e o upside sobre o preço atual. "
        "**TIR implícita** = o retorno anual que o mercado precisa estar exigindo para a ação "
        "valer o preço de hoje (cenário intermediário) — é o desconto que ele impõe. "
        "Quando a do EBIT dispara, é sinal de que o EBIT não é do acionista."
    )
    if any(res for _, _, res in (extras or [])):
        st.caption(
            "**Linhas por múltiplo histórico** (só comparação, não substituem os métodos acima): "
            "lucro por ação de hoje × o P/L que o mercado costumou pagar (2011–2025, 150 maiores empresas); no EV/EBIT, EBIT × o múltiplo do setor menos a dívida líquida de hoje. "
            "Pessimista = 25% das vezes pagou menos que isso; intermediário = mediana; otimista = 25% pagou mais. "
            "Só empresas que ainda existem entram na base, então o histórico pode estar um pouco inflado."
        )


MESES_PT = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
            "agosto", "setembro", "outubro", "novembro", "dezembro"]
MESES_TESE_ALERTA = 6  # a partir daqui a tese merece revisão


def idade_tese_meses(data_tese: str) -> int | None:
    """Meses decorridos desde a data da tese ('julho/2026'). None se não parsear."""
    if not data_tese or "/" not in str(data_tese):
        return None
    mes_txt, _, ano_txt = str(data_tese).partition("/")
    try:
        mes = MESES_PT.index(mes_txt.strip().lower()) + 1
        ano = int(ano_txt)
    except (ValueError, IndexError):
        return None
    hoje = date.today()
    return (hoje.year - ano) * 12 + (hoje.month - mes)


def _baixar_csv_br(df, nome_base: str, key: str) -> None:
    """Botão de download em CSV que o Excel brasileiro abre em colunas certas.

    O Excel em pt-BR espera ';' como separador e ',' como decimal; o CSV padrão
    (',' + '.') faz ele jogar tudo numa coluna só (o "mesclado"). Aqui geramos no
    formato BR, com BOM UTF-8 para os acentos e o ⚠️ saírem corretos.
    """
    csv = df.reset_index().to_csv(sep=";", decimal=",", index=False)
    dados = ("﻿" + csv).encode("utf-8")
    st.download_button(
        "⬇️ Baixar CSV (Excel BR)", data=dados, file_name=f"{nome_base}.csv",
        mime="text/csv", key=key,
        help="Formato pronto para o Excel brasileiro (separador ; e decimal ,).",
    )


def _esc_md(texto: str) -> str:
    """Escapa o cifrão para o Streamlit não tratar 'R$ x ... R$ y' como LaTeX.

    O Streamlit renderiza `$...$` como fórmula matemática — e como as teses são
    cheias de "R$", trechos inteiros viravam monoespaçado verde. Aqui o cifrão
    vira literal.
    """
    return str(texto).replace("$", r"\$")


def _esc_html(texto: str) -> str:
    """Escapa HTML e o cifrão (entidade), para uso dentro de blocos HTML."""
    return html.escape(str(texto)).replace("$", "&#36;")


def _caixa_lista(titulo: str, itens: list, classe: str) -> str:
    """Caixa com lista (gatilhos / detratores)."""
    if not itens:
        return ""
    li = "".join(f"<li>{_esc_html(p)}</li>" for p in itens)
    return (f'<div class="tese-box {classe}"><div class="tese-h">{titulo}</div>'
            f"<ul>{li}</ul></div>")


def _render_tese_card(tese: dict, titulo: str, fonte: str) -> None:
    """Renderiza a tese no formato 'card' (análise própria, com cenários de 10 anos)."""
    st.markdown(f'<div class="ciano-label">{titulo}</div>', unsafe_allow_html=True)

    cabecalho = []
    if tese.get("classificacao"):
        cabecalho.append(f'<span class="tese-tag">{_esc_html(tese["classificacao"])}</span>')
    if tese.get("setor"):
        cabecalho.append(f'<span class="tese-setor">{_esc_html(tese["setor"])}</span>')
    if tese.get("data_tese"):
        cabecalho.append(f'<span class="tese-data">Tese de {_esc_html(tese["data_tese"])}</span>')
    if cabecalho:
        st.markdown(f'<div class="tese-cab">{" ".join(cabecalho)}</div>', unsafe_allow_html=True)
    idade = idade_tese_meses(tese.get("data_tese"))
    if idade is not None and idade >= MESES_TESE_ALERTA:
        st.warning(
            f"⏳ **Tese com {idade} meses** (de {tese['data_tese']}) — os números "
            "podem estar defasados. Vale revisar antes de decidir."
        )

    if tese.get("resumo_numeros"):
        st.markdown(
            f'<div class="tese-resumo">{_esc_html(tese["resumo_numeros"])}</div>',
            unsafe_allow_html=True,
        )

    for campo, rotulo in (("o_que_faz", "O que a empresa faz"), ("onde_atua", "Onde atua")):
        if tese.get(campo):
            st.markdown(
                f'<div class="tese-sub">{rotulo}</div>'
                f'<div class="tese-texto">{_esc_html(tese[campo])}</div>',
                unsafe_allow_html=True,
            )

    # Gatilhos x detratores lado a lado (substituem pontos fortes/fracos)
    col_g, col_d = st.columns(2)
    with col_g:
        st.markdown(_caixa_lista("Gatilhos", tese.get("gatilhos", []), "tese-fortes"),
                    unsafe_allow_html=True)
    with col_d:
        st.markdown(_caixa_lista("Contra a tese", tese.get("nao_gatilhos", []), "tese-fracos"),
                    unsafe_allow_html=True)

    if tese.get("numeros"):
        with st.expander("📊 Números recentes"):
            for n in tese["numeros"]:
                st.markdown(f"- {_esc_md(n)}")
    for campo, rotulo in (("endividamento", "💰 Endividamento"), ("dividendos", "💵 Dividendos")):
        if tese.get(campo):
            with st.expander(rotulo):
                st.markdown(_esc_md(tese[campo]))
    for extra in tese.get("extras", []):
        if extra.get("texto"):
            with st.expander(f"📌 {extra['titulo'].title()}"):
                st.markdown(_esc_md(extra["texto"]))

    if tese.get("projecoes"):
        st.markdown('<div class="tese-sub">Projeções — cenários de 10 anos</div>',
                    unsafe_allow_html=True)
        proj = pd.DataFrame(tese["projecoes"]).rename(columns={
            "indicador": "Indicador", "pessimista": "Pessimista",
            "intermediario": "Intermediário", "otimista": "Otimista",
        })
        st.dataframe(proj.set_index("Indicador"), use_container_width=True)
        st.caption(
            "Premissas próprias de cenário (análise da Ciano), não projeções oficiais — "
            "e independentes do valuation calculado acima."
        )
    st.caption(fonte)


def _render_corpo_tese(tese: dict, titulo: str, fonte: str) -> None:
    """Renderiza a tese. Usa o formato 'card' quando a empresa tem análise própria."""
    if tese.get("fonte") == "card":
        _render_tese_card(tese, titulo, fonte)
        return

    st.markdown(f'<div class="ciano-label">{titulo}</div>', unsafe_allow_html=True)
    if tese.get("setor"):
        st.markdown(
            f'<div class="tese-setor">Setor: {_esc_html(tese["setor"])}</div>',
            unsafe_allow_html=True,
        )
    if tese.get("tese"):
        st.markdown(
            f'<div class="tese-texto">{_esc_html(tese["tese"])}</div>',
            unsafe_allow_html=True,
        )
    col_f, col_r = st.columns(2)
    with col_f:
        st.markdown(_caixa_lista("Pontos fortes", tese.get("pontos_fortes", []), "tese-fortes"),
                    unsafe_allow_html=True)
    with col_r:
        st.markdown(_caixa_lista("Pontos fracos", tese.get("pontos_fracos", []), "tese-fracos"),
                    unsafe_allow_html=True)
    st.caption(fonte)


def _render_tese(ticker: str) -> None:
    """Mostra a tese: primeiro a curada da Ciano; senão a gerada por IA (cache
    ou sob demanda via web search)."""
    from tese_ia import buscar_tese_ia_cache, gerar_tese_ia

    curada = buscar_tese(ticker)
    if curada:
        _render_corpo_tese(curada, "Tese Ciano", "Fonte: Relatório de Teses da Ciano Investimentos.")
        return

    ia = buscar_tese_ia_cache(ticker)
    if ia:
        _render_corpo_tese(ia, "Tese (gerada por IA)", "⚠️ Gerada por IA via web search — não é do relatório da Ciano. Confira antes de decidir.")
        return

    st.markdown('<div class="ciano-label">Tese</div>', unsafe_allow_html=True)
    st.caption(f"{ticker} não está no relatório da Ciano.")
    if st.button("🔎 Pesquisar tese com IA", key=f"tese_ia_{ticker}"):
        with st.spinner(f"Pesquisando {ticker} na web e sintetizando a tese..."):
            try:
                gerar_tese_ia(ticker)
                st.rerun()
            except Exception as e:  # noqa: BLE001 - mostra o erro na UI
                st.error(
                    f"Não foi possível gerar a tese: {e}. "
                    "Verifique se a variável de ambiente ANTHROPIC_API_KEY está configurada."
                )


def _busca_em_lote(tma, retorno_alvo, valores_cenarios, anos_fase_1, anos_fase_2) -> None:
    """Avalia várias empresas de uma vez, pelos dois métodos (LPA e EBIT)."""
    from lote import avaliar_lote, separar_tickers

    mercado = st.radio("Mercado", ["B3 (Fundamentus)", "EUA (Yahoo)"], horizontal=True, key="lote_mkt")
    eua = mercado.startswith("EUA")
    exemplo = "AAPL MSFT JPM KO" if eua else "PETR4 VALE3 WEGE3 ECOR3 ITSA4"
    texto = st.text_area(
        "Tickers (separe por espaço, vírgula ou linha)", value=exemplo, height=90, key="lote_txt"
    )
    tickers = separar_tickers(texto)
    st.caption(f"{len(tickers)} ticker(s) reconhecido(s).")

    if st.button("Avaliar lote", type="primary", key="lote_run") and tickers:
        empresas, falhas = [], []
        barra = st.progress(0.0, text="Buscando dados...")
        if eua:
            from mercado_eua import buscar_ticker_eua

            for i, t in enumerate(tickers, 1):
                try:
                    empresas.append(buscar_ticker_eua(t))
                except Exception as erro:  # noqa: BLE001
                    falhas.append((t, str(erro)[:70]))
                barra.progress(i / len(tickers), text=f"Buscando... {i}/{len(tickers)}")
        else:
            from fundamentus_scraper import baixar_tabela_fundamentus, buscar_dados_ticker

            df_fonte = baixar_tabela_fundamentus()
            for i, t in enumerate(tickers, 1):
                try:
                    d = buscar_dados_ticker(t, df=df_fonte)
                    linha = df_fonte[df_fonte["ticker"].str.upper() == t]
                    p_l = pd.to_numeric(linha["p_l"], errors="coerce").iloc[0] if not linha.empty else None
                    empresas.append({
                        "ticker": t,
                        "preco_atual": d["preco_atual"],
                        "ebit_por_acao": d["ebit_atual"] / d["acoes_em_circulacao"],
                        "lpa": (d["preco_atual"] / p_l) if (p_l and p_l > 0) else None,
                        "base_calculo": d.get("base_calculo", "EBIT"),
                    })
                except Exception as erro:  # noqa: BLE001
                    falhas.append((t, str(erro)[:70]))
                barra.progress(i / len(tickers), text=f"Buscando... {i}/{len(tickers)}")
        barra.empty()

        st.session_state.lote = {
            "df": avaliar_lote(
                empresas, cenarios=montar_cenarios(valores_cenarios),
                tma=PREMISSAS_EUA["tma"] if eua else tma, retorno_alvo=retorno_alvo,
                anos_fase_1=anos_fase_1, anos_fase_2=anos_fase_2,
            ),
            "falhas": falhas,
            "moeda": "US$" if eua else "R$",
        }

    lote = st.session_state.get("lote")
    if not lote:
        return
    df, moeda = lote["df"], lote["moeda"]
    if df.empty:
        st.info("Nenhuma empresa avaliável no lote.")
    else:
        n_alav = int((df["alavancada"] == "⚠️").sum())
        st.markdown(
            f'<div class="ciano-label">Lote — {len(df)} empresas'
            + (f" · {n_alav} alavancada(s)" if n_alav else "")
            + "</div>",
            unsafe_allow_html=True,
        )
        exibir = df.rename(columns={
            "ticker": "Ticker", "nome": "Empresa", "preco": f"Preço {moeda}",
            "justo_lpa": f"Justo LPA {moeda}", "upside_lpa": "Upside LPA (%)",
            "tma_lpa_pct": "TIR impl. LPA (%)",
            "justo_ebit": f"Justo EBIT {moeda}", "upside_ebit": "Upside EBIT (%)",
            "tma_ebit_pct": "TIR impl. EBIT (%)",
            "alavancada": "Alav.", "base": "Base", "veredito": "Veredito",
        }).set_index("Ticker")
        if exibir["Empresa"].isna().all():
            exibir = exibir.drop(columns=["Empresa"])
        st.dataframe(exibir, use_container_width=True)
        _baixar_csv_br(exibir, "lote_valuation", "dl_lote")
        st.caption(
            "Cenário intermediário. Ordenado pelo upside do **LPA** (a leitura confiável). "
            "**TIR impl.** = o retorno anual que o mercado exige para a ação valer o preço de hoje "
            "(o desconto que ele impõe). **⚠️ Alav.** = as óticas divergem: o EBIT vai para "
            "credores, então o *Justo EBIT* está superestimado e a *TIR impl. EBIT* fica irreal — "
            "use as colunas do LPA."
        )
    if lote["falhas"]:
        with st.expander(f"⚠️ {len(lote['falhas'])} não avaliada(s)"):
            for t, erro in lote["falhas"]:
                st.caption(f"**{t}** — {erro}")


def _aba_empresa(tma, retorno_alvo, valores_cenarios, anos_fase_1, anos_fase_2) -> None:
    modo = st.radio(
        "Origem dos dados",
        ["Buscar no Fundamentus", "Buscar no Yahoo (EUA)", "Lote (várias empresas)",
         "Digitar manualmente"],
        horizontal=True, label_visibility="collapsed",
    )

    if modo == "Lote (várias empresas)":
        _busca_em_lote(tma, retorno_alvo, valores_cenarios, anos_fase_1, anos_fase_2)
        return

    if modo == "Buscar no Yahoo (EUA)":
        ticker = st.text_input("Ticker (EUA)", value="AAPL").strip().upper()
        st.caption(
            "Ação americana via Yahoo Finance. Usa a **TMA em dólar (10% a.a.)** — o fluxo "
            "é em USD. Bancos usam o lucro líquido no lugar do EBIT."
        )
        if st.button("Buscar e calcular", type="primary", key="btn_eua_emp"):
            with st.spinner(f"Buscando {ticker} no Yahoo Finance..."):
                try:
                    from mercado_eua import buscar_ticker_eua

                    d = buscar_ticker_eua(ticker)
                    st.session_state.empresa = {
                        "ticker": d["ticker"],
                        "preco_atual": d["preco_atual"],
                        "ebit_por_acao": d["ebit_por_acao"],
                        "lpa": d.get("lpa"),
                        "base": d["base_calculo"],
                        "mercado": "EUA",
                        "nome": d.get("nome"),
                        "moeda_demonstrativo": d.get("moeda_demonstrativo"),
                    }
                except Exception as e:  # noqa: BLE001 - mostra o erro na UI
                    st.error(f"Não foi possível buscar {ticker}: {e}")

    elif modo == "Buscar no Fundamentus":
        ticker = st.text_input("Ticker (B3)", value="PETR4").strip().upper()
        atualizar = False  # usa o cache local (até 6h); sem caixa de seleção na tela
        if st.button("Buscar e calcular", type="primary"):
            with st.spinner(f"Buscando {ticker} no Fundamentus..."):
                try:
                    from fundamentus_scraper import (
                        baixar_tabela_fundamentus,
                        buscar_dados_ticker,
                        checar_12m,
                    )

                    df_fonte = baixar_tabela_fundamentus(usar_cache=not atualizar)
                    dados = buscar_dados_ticker(ticker, df=df_fonte)
                    linha = df_fonte[df_fonte["ticker"].str.upper() == ticker]
                    p_l = pd.to_numeric(linha["p_l"], errors="coerce").iloc[0] if not linha.empty else None
                    lpa = (dados["preco_atual"] / p_l) if (p_l and p_l > 0) else None
                    # Dívida líquida / EBIT = (EV/EBIT) − (P/EBIT): o valor da empresa menos o valor de mercado
                    # é a dívida líquida, e os dois múltiplos usam o mesmo EBIT.
                    ev_e = pd.to_numeric(linha["ev_ebit"], errors="coerce").iloc[0] if not linha.empty else None
                    p_e = pd.to_numeric(linha["p_ebit"], errors="coerce").iloc[0] if not linha.empty else None
                    div_liq_ebit = float(ev_e - p_e) if (ev_e == ev_e and p_e == p_e and ev_e and p_e and p_e > 0) else None
                    st.session_state.empresa = {
                        "ticker": ticker,
                        "preco_atual": dados["preco_atual"],
                        "ebit_por_acao": dados["ebit_atual"] / dados["acoes_em_circulacao"],
                        "acoes": dados["acoes_em_circulacao"],
                        "lpa": lpa,
                        "div_liq_ebit": div_liq_ebit,
                        "base": dados.get("base_calculo", "EBIT"),
                        "problemas_dado": checar_12m(ticker),
                        "cresc_receita_5a": (float(pd.to_numeric(linha["cresc_receita_5a"], errors="coerce").iloc[0])
                                             if not linha.empty and "cresc_receita_5a" in linha else None),
                        "margem_ebit": (float(pd.to_numeric(linha["margem_ebit"], errors="coerce").iloc[0])
                                        if not linha.empty and "margem_ebit" in linha else None),
                    }
                except Exception as e:  # noqa: BLE001 - mostra o erro na UI
                    st.error(f"Não foi possível buscar {ticker}: {e}")
    else:
        ticker = st.text_input("Nome/Ticker (rótulo)", value="EMPRESA").strip().upper()
        preco_atual = st.number_input("Preço atual (R$)", value=52.96, step=0.01, min_value=0.01)
        metodo_ebit = st.radio(
            "Como informar o EBIT?",
            ["Via P/EBIT", "Via EBIT total e nº de ações"],
            horizontal=True,
        )

        if metodo_ebit == "Via P/EBIT":
            p_ebit = st.number_input("P/EBIT", value=6.84, step=0.1)
            valido = p_ebit > 0
            ebit_por_acao = (preco_atual / p_ebit) if valido else None
            aviso = "P/EBIT deve ser positivo (EBIT negativo/zero não se aplica ao modelo)."
        else:
            col1, col2 = st.columns(2)
            ebit_total = col1.number_input("EBIT atual (12 meses)", value=100.0, step=1.0)
            acoes = col2.number_input("Nº de ações em circulação", value=1.0, step=0.01, min_value=0.0)
            st.caption(
                "Use a mesma unidade para EBIT e nº de ações (ex.: ambos em milhões). "
                "O valuation é por ação, então a unidade se cancela."
            )
            valido = ebit_total > 0 and acoes > 0
            ebit_por_acao = (ebit_total / acoes) if valido else None
            aviso = "EBIT e nº de ações devem ser positivos."

        if st.button("Calcular", type="primary"):
            if ebit_por_acao is None:
                st.error(aviso)
            else:
                st.session_state.empresa = {
                    "ticker": ticker,
                    "preco_atual": preco_atual,
                    "ebit_por_acao": ebit_por_acao,
                }

    # Resultado persistido em session_state; recalcula ao vivo com as premissas.
    emp = st.session_state.get("empresa")
    if emp:
        eua = emp.get("mercado") == "EUA"
        # Empresa americana: fluxo em dólar -> TMA em dólar (10%), não a do Brasil.
        tma_uso = PREMISSAS_EUA["tma"] if eua else tma
        moeda = "US$" if eua else "R$"
        cenarios_uso = montar_cenarios(valores_cenarios)
        comuns = dict(
            acoes_em_circulacao=1.0, preco_atual=emp["preco_atual"], tma=tma_uso,
            retorno_alvo=retorno_alvo, cenarios=cenarios_uso,
            anos_fase_1=anos_fase_1, anos_fase_2=anos_fase_2,
        )
        # O mesmo motor, rodado sobre os dois fluxos: o EBIT e o lucro líquido (LPA).
        resultado_ebit = calcular_valuation_completo(
            ticker=emp["ticker"], ebit_atual=emp["ebit_por_acao"], **comuns,
            conversao_ebit_lucro=conversao_por_base(emp.get("base", "EBIT"))
        )
        lpa = emp.get("lpa")
        resultado_lpa = None
        if lpa and lpa > 0:
            resultado_lpa = calcular_valuation_completo(
                ticker=emp["ticker"], ebit_atual=lpa, **comuns,
                conversao_ebit_lucro=conversao_por_base("Lucro"),   # LPA já é lucro líquido
            )

        # TIR implícita: o retorno que o mercado exige para a ação valer o preço de hoje.
        from lentes import leitura_reversa

        lr = leitura_reversa(emp["preco_atual"], emp["ebit_por_acao"], lpa,
                             cenarios_uso["intermediario"], tma_uso, retorno_alvo,
                             base=emp.get("base", "EBIT"))
        _render_resultado(emp["ticker"], emp["preco_atual"], resultado_ebit,
                          resultado_lpa, moeda=moeda,
                          tma_lucro=lr["tma_lucro"], tma_ebit=lr["tma_ebit"],
                          tem_lpa=resultado_lpa is not None,
                          extras=None if eua else _linhas_multiplo(emp["ticker"], emp["preco_atual"], lpa,
                                                                   emp["ebit_por_acao"], emp.get("div_liq_ebit")))

        if emp.get("problemas_dado"):
            st.error(
                "⚠️ **Dado do Fundamentus inconsistente para esta empresa — não confie neste valuation.** "
                "Os números de 12 meses não fecham com o último trimestre: "
                + "; ".join(emp["problemas_dado"]) + ". "
                "Os múltiplos (P/EBIT, P/L) e o preço justo saem distorcidos. Confira no balanço da CVM."
            )

        _bloco_crescimento_implicito(emp, lpa, cenarios_uso["intermediario"], tma_uso, retorno_alvo,
                                     anos_fase_1, anos_fase_2)

        # Guarda-corpo: quando as duas óticas divergem muito, o EBIT está distorcido
        # por dívida (vai para credores, não para o acionista) — vale um aviso curto.
        if resultado_lpa is not None:
            if lr["alavancada"]:
                st.warning(
                    "⚠️ **Empresa alavancada** — boa parte do EBIT vai para credores, "
                    "não para o acionista. Confie na linha do **Método LPA**; a do EBIT "
                    "superestima o preço justo (e a TIR implícita dele fica irreal)."
                )
        elif emp.get("base") != "Lucro":
            st.caption("Sem lucro por ação disponível — só a linha do EBIT se aplica.")

        if emp.get("base") == "Lucro":
            st.caption(
                "Base: lucro líquido (banco — não reporta EBIT). As duas linhas usam o "
                "lucro, então coincidem."
            )
        if eua:
            nome = emp.get("nome") or emp["ticker"]
            st.caption(f"🇺🇸 {nome} — Yahoo Finance · TMA em dólar de "
                       f"{PREMISSAS_EUA['tma']*100:.0f}% a.a. (a TMA da barra lateral vale só para a B3).")
            if emp.get("moeda_demonstrativo"):
                st.caption(f"💱 O balanço desta empresa é em **{emp['moeda_demonstrativo']}** e a ação negocia em "
                           "dólar: EBIT e lucro foram convertidos pela cotação de hoje (aproximação).")

        _bloco_valuation_projetado(emp, lpa, cenarios_uso["intermediario"], comuns, eua)

        _render_estimado_realizado_empresa(emp["ticker"], eua)

        if not eua:
            _bloco_divida_juros(emp)
            _bloco_ebit_normalizado(emp, comuns)
            _render_tese(emp["ticker"])


# Cada situação tem a sua cor.
_COR_DIV = {"baixo": "#15803D", "confortavel": "#0E7490", "atencao": "#D97706", "alto": "#B91C1C"}
_LEGENDA_DIVIDA = [
    ("Baixo", _COR_DIV["baixo"], "até 1×: paga toda a dívida líquida com menos de 1 ano de EBIT (ou tem caixa líquido)"),
    ("Confortável", _COR_DIV["confortavel"], "de 1× a 3×: nível administrável para a maioria dos setores"),
    ("Atenção", _COR_DIV["atencao"], "de 3× a 4×: alavancagem maior; pesa se os juros subirem ou a receita cair"),
    ("Alto", _COR_DIV["alto"], "acima de 4×: reduz a capacidade de pagamento e gera desconfiança"),
]
_LEGENDA_COBERTURA = [
    ("Folga razoável", _COR_DIV["baixo"], "acima de 2×"),
    ("Folga pequena", _COR_DIV["atencao"], "entre 1× e 2×: um ano ruim vira problema"),
    ("Não paga os juros", _COR_DIV["alto"], "abaixo de 1×: o negócio não paga os juros"),
]


def _selo(rotulo: str, cor: str) -> str:
    return (f"<span style='background:{cor};color:#fff;border-radius:999px;padding:2px 10px;"
            f"font-size:0.8rem;font-weight:600'>{rotulo}</span>")


def _faixa_div_liq_ebit(dl):
    """(rótulo, cor) da dívida líquida / EBIT."""
    if dl is None:
        return "Sem dado", "#64748B"
    if dl <= 0:
        return "Baixo · caixa líquido", _COR_DIV["baixo"]
    if dl <= 1:
        return "Baixo", _COR_DIV["baixo"]
    if dl <= 3:
        return "Confortável", _COR_DIV["confortavel"]
    if dl <= 4:
        return "Atenção", _COR_DIV["atencao"]
    return "Alto", _COR_DIV["alto"]


def _faixa_cobertura(cobertura, cobre):
    """(rótulo, cor) de quantas vezes o EBIT cobre a despesa financeira."""
    if cobertura is None:
        return ("Sem dívida", _COR_DIV["baixo"]) if cobre else ("Sem EBIT", _COR_DIV["alto"])
    if cobertura >= 2:
        return "Folga razoável", _COR_DIV["baixo"]
    if cobertura >= 1:
        return "Folga pequena", _COR_DIV["atencao"]
    return "Não paga os juros", _COR_DIV["alto"]


def _bloco_divida_juros(emp: dict) -> None:
    """Dívida líquida / EBIT e se o EBIT cobre a despesa financeira (CVM, ano a ano)."""
    import cvm_historico as cvm

    dl = emp.get("div_liq_ebit")
    try:
        cob = cvm.cobertura_juros(cvm.historico(emp["ticker"]))
    except Exception:  # noqa: BLE001
        cob = []
    if dl is None and not cob:
        return
    ult = cob[-1] if cob else None
    st.markdown("**Dívida e juros**")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.metric("Dívida líquida / EBIT", "—" if dl is None else f"{dl:.1f}×",
                  help="Quantos anos de EBIT seriam precisos para pagar a dívida líquida. Vem do Fundamentus: "
                       "(valor da empresa ÷ EBIT) − (valor de mercado ÷ EBIT).")
        st.markdown(_selo(*_faixa_div_liq_ebit(dl)), unsafe_allow_html=True)
    if ult:
        with c2:
            st.metric(f"EBIT cobre a despesa financeira? ({ult['ano']})", "Sim" if ult["cobre"] else "Não",
                      None if ult["cobertura"] is None else f"EBIT = {ult['cobertura']:.1f}× os juros",
                      delta_color="off")
            st.markdown(_selo(*_faixa_cobertura(ult["cobertura"], ult["cobre"])), unsafe_allow_html=True)
        nao = sum(1 for r in cob if not r["cobre"])
        c3.metric("Anos em que não cobriu", f"{nao} de {len(cob)}",
                  help="Anos desde 2010 em que o EBIT foi menor que a despesa financeira (CVM).")
    with st.expander("Como ler as cores"):
        st.markdown("<b>Dívida líquida / EBIT</b>" + "".join(
            f"<div style='margin:4px 0'>{_selo(r, c)} <span style='color:#475569'>{d}</span></div>"
            for r, c, d in _LEGENDA_DIVIDA) + "<b>EBIT ÷ despesa financeira</b>" + "".join(
            f"<div style='margin:4px 0'>{_selo(r, c)} <span style='color:#475569'>{d}</span></div>"
            for r, c, d in _LEGENDA_COBERTURA), unsafe_allow_html=True)
    with st.expander("Ver ano a ano (CVM)"):
        if cob:
            df = pd.DataFrame([{"Ano": r["ano"], "EBIT (R$ mi)": round(r["ebit"] / 1e6),
                                "Despesa financeira (R$ mi)": round(r["desp_fin"] / 1e6),
                                "EBIT ÷ juros": None if r["cobertura"] is None else round(r["cobertura"], 1),
                                "Cobre?": "sim" if r["cobre"] else "NÃO"} for r in cob]).set_index("Ano")
            st.dataframe(df, use_container_width=True)
            st.caption("Despesa financeira = conta 3.06.02 da DRE consolidada; inclui variação cambial e outros "
                       "itens, então oscila bastante de um ano para o outro. Abaixo de 1× o lucro operacional não "
                       "paga os juros; entre 1× e 2× a folga é pequena.")
        else:
            st.caption("Sem a despesa financeira dessa empresa na CVM.")


def _bloco_ebit_normalizado(emp: dict, comuns: dict) -> None:
    """EBIT e lucro anuais desde 2010 (CVM) e o valor justo com a MARGEM média do ciclo × receita de hoje."""
    import cvm_historico as cvm

    with st.expander("EBIT e lucro de 2010 até hoje (CVM) e valor com a margem média do ciclo"):
        try:
            h = cvm.historico(emp["ticker"])
        except Exception as e:  # noqa: BLE001
            st.warning(f"Histórico da CVM indisponível agora: {e}")
            return
        anos = (h or {}).get("anos") or {}
        pontos = [(a, d["ebit"]) for a, d in anos.items() if d.get("ebit") is not None]
        if not pontos:
            st.info("Não encontrei o EBIT dessa empresa na CVM (bancos e seguradoras não têm EBIT).")
            return
        st.caption("Balanços anuais consolidados da CVM, em reais. O EBIT de um ano só engana em empresa "
                   "de ciclo: no fundo a ação parece cara e no pico parece barata.")
        try:
            import plotly.graph_objects as go
            f = go.Figure(go.Bar(x=[str(a) for a, _ in pontos], y=[v / 1e9 for _, v in pontos],
                                 marker_color=["#DC2626" if v < 0 else "#0b6e7a" for _, v in pontos],
                                 hovertemplate="%{x}: R$ %{y:.1f} bi<extra></extra>"))
            f.update_layout(height=260, margin=dict(l=8, r=8, t=10, b=8), paper_bgcolor="rgba(0,0,0,0)",
                            plot_bgcolor="rgba(0,0,0,0)", yaxis_title="EBIT (R$ bi)")
            f.update_yaxes(gridcolor="rgba(148,163,184,0.18)")
            st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
        except Exception:  # noqa: BLE001
            pass

        acoes = emp.get("acoes")
        if not acoes:
            st.caption("Sem número de ações nessa busca; o valor com a margem média não pôde ser calculado.")
            return

        def _valor(fluxo_acao: float, conversao: float):
            r = calcular_valuation_completo(ticker=emp["ticker"], ebit_atual=fluxo_acao, **comuns,
                                            conversao_ebit_lucro=conversao)
            ref = "intermediario" if "intermediario" in r["resultados"] else list(r["resultados"])[0]
            return r["resultados"][ref]

        janelas = (("Média de 5 anos", 5), ("Média de 10 anos", 10), ("Média desde 2010", 99))

        # Cache antigo (sem a receita, conta 3.01): mantém a média do EBIT em reais, com aviso.
        if not cvm.tem_receita(h):
            linhas = []
            for rot, n in (("EBIT de hoje", 0),) + janelas:
                if n == 0:
                    fluxo, extra = emp["ebit_por_acao"], ""
                else:
                    nm = cvm.ebit_normalizado(h, n)
                    if not nm["media"] or nm["media"] <= 0:
                        continue
                    fluxo, extra = nm["media"] / acoes, f"{nm['n']} anos, {nm['negativos']} negativos"
                res = _valor(fluxo, 0.66)
                linhas.append({"EBIT usado": rot, "EBIT por ação (R$)": round(fluxo, 2),
                               "Valor justo (R$)": round(res.valuation_final_por_acao, 2),
                               "Upside": f"{res.upside_percentual:+.0f}%", "Anos usados": extra})
            if linhas:
                st.dataframe(pd.DataFrame(linhas).set_index("EBIT usado"), use_container_width=True)
            st.caption("⚠️ O cache da CVM ainda não tem a receita: a média acima é do EBIT em reais nominais "
                       "e subestima (inflação e crescimento). Para usar a margem média, atualize o cache: "
                       "``py -c \"import cvm_historico as c; c.construir_cache(True)\"``.")
            return

        # Receita de hoje: 12 meses do Fundamentus (EBIT ÷ margem EBIT); senão, o último anual da CVM.
        ebit_total = emp["ebit_por_acao"] * acoes
        m_hoje = emp.get("margem_ebit")
        if m_hoje and m_hoje > 0 and ebit_total > 0:
            receita, fonte_rec = ebit_total / m_hoje, "12 meses (Fundamentus)"
        else:
            ano_r, receita = cvm.receita_ultimo_ano(h)
            fonte_rec = f"{ano_r} (CVM)"
        if not receita:
            st.caption("Sem receita para aplicar a margem média.")
            return

        lpa = emp.get("lpa")
        bases = [("EBIT", "ebit", emp["ebit_por_acao"], 0.66)]
        if lpa is not None:
            bases.append(("Lucro", "lucro", lpa, 1.0))   # lucro já é depois do imposto
        linhas = []
        for nome_base, campo, fluxo_hoje, conv in bases:
            res = _valor(fluxo_hoje, conv)
            linhas.append({"Base": nome_base, "Fluxo usado": "Hoje (12 meses)",
                           "Margem": f"{fluxo_hoje * acoes / receita * 100:.1f}%",
                           "Por ação (R$)": round(fluxo_hoje, 2),
                           "Valor justo (R$)": round(res.valuation_final_por_acao, 2),
                           "Upside": f"{res.upside_percentual:+.0f}%", "Anos usados": ""})
            for rot, n in janelas:
                nm = cvm.margem_normalizada(h, n, campo)
                if nm["margem"] is None or nm["margem"] <= 0:
                    continue
                fluxo = nm["margem"] * receita / acoes
                res = _valor(fluxo, conv)
                linhas.append({"Base": nome_base, "Fluxo usado": f"Margem {rot.lower()}",
                               "Margem": f"{nm['margem'] * 100:.1f}% (de {nm['minima'] * 100:.0f}% a "
                                         f"{nm['maxima'] * 100:.0f}%)",
                               "Por ação (R$)": round(fluxo, 2),
                               "Valor justo (R$)": round(res.valuation_final_por_acao, 2),
                               "Upside": f"{res.upside_percentual:+.0f}%",
                               "Anos usados": f"{nm['n']} anos, {nm['negativos']} negativos"})
        st.dataframe(pd.DataFrame(linhas).set_index(["Base", "Fluxo usado"]), use_container_width=True)
        st.caption(f"Margem média do período × receita de hoje ({fonte_rec}: R$ {receita / 1e9:.1f} bi). "
                   "A margem tira o efeito da inflação e do crescimento, então a média desde 2010 (2 ciclos ou "
                   "mais para qualquer commodity) é comparável com hoje. Margem de hoje acima da média = "
                   "perto do pico do ciclo; abaixo = perto do fundo. Mesmo motor e premissas do resultado acima. "
                   "Se a empresa tem dívida alta, confie mais na linha do lucro.")


def _screener_crescimento() -> None:
    """Ranking pela média do crescimento (CAGR 5a) de EBIT, lucro e LPA."""
    import crescimento
    import indices_b3

    st.caption(
        "Ranqueia pela MÉDIA do crescimento (CAGR 5 anos) de EBIT, lucro líquido e LPA — "
        "quem mais engordou o resultado. Universo: carteiras oficiais da B3; balanços via Yahoo. "
        "Bancos entram pelo lucro/LPA (não têm EBIT)."
    )
    universos = {"Ibovespa": ["IBOV"], "Small Caps": ["SMLL"], "Ibov + Small Caps": ["IBOV", "SMLL"]}
    c1, c2 = st.columns([2, 1])
    esc = c1.radio("Universo", list(universos), index=2, horizontal=True, label_visibility="collapsed")
    topn = int(c2.number_input("Top N", value=20, min_value=10, max_value=60, step=5))

    if st.button("Rodar ranking de crescimento", type="primary"):
        tickers = []
        for idx in universos[esc]:
            tickers += indices_b3.componentes(idx).get("tickers", [])
        tickers = sorted(set(tickers))
        barra = st.progress(0.0, text=f"Lendo balanços de {len(tickers)} empresas (1ª vez é mais lento)…")
        df = crescimento.crescimento_lote(
            tickers, progresso=lambda f: barra.progress(min(f, 1.0), text=f"Balanços… {int(f * len(tickers))}/{len(tickers)}"))
        barra.empty()
        st.session_state.scr_cresc = (df, esc)

    dados = st.session_state.get("scr_cresc")
    if not dados:
        return
    df, universo = dados
    val = df[df["lucro_cagr"].notna() & df["lpa_cagr"].notna()].copy()
    if val.empty:
        st.info("Não consegui crescimento suficiente nesse universo agora.")
        return
    top = val.sort_values("media_cagr", ascending=False).head(topn)

    st.markdown(f'<div class="ciano-label">Top {len(top)} em crescimento 5a — {universo}</div>',
                unsafe_allow_html=True)
    exibir = top.copy()
    exibir["Lucro caindo?"] = exibir["lucro_cai"].map({True: "⚠️ sim", False: ""})
    exibir = exibir.rename(columns={
        "ticker": "Ticker", "media_cagr": "Média CAGR (%)", "ebit_cagr": "EBIT (%)",
        "lucro_cagr": "Lucro (%)", "lpa_cagr": "LPA (%)", "anos": "Anos",
    })[["Ticker", "Média CAGR (%)", "EBIT (%)", "Lucro (%)", "LPA (%)", "Anos", "Lucro caindo?"]]
    st.dataframe(exibir.set_index("Ticker"), use_container_width=True)
    st.caption("CAGR = crescimento anual composto do começo ao fim da série (≈5 anos). "
               "⚠️ CAGR muito alto (>100%) costuma ser efeito-base — empresa saindo de lucro perto de zero "
               "infla o número; confira as colunas EBIT/Lucro/LPA. "
               "Fonte: demonstrativos anuais do Yahoo. Crescimento passado não garante futuro.")


def _aba_screener(tma, retorno_alvo, valores_cenarios, anos_fase_1, anos_fase_2) -> None:
    mercado = st.radio("Mercado", ["🇧🇷 B3", "🌎 EUA"], horizontal=True, key="scr_mercado")
    if mercado.startswith("🌎"):
        _aba_eua()
        return

    modo = st.radio("Ordenar por", ["Upside (valuation)", "Crescimento 5a (lucro/LPA)"],
                    horizontal=True, key="scr_modo")
    if modo.startswith("Crescimento"):
        _screener_crescimento()
        return

    from fundamentus_scraper import baixar_tabela_fundamentus
    from screener import rodar_screener

    st.caption(
        "Roda o valuation em todas as ações da B3 (com EBIT positivo) e ranqueia "
        "por upside no cenário intermediário. Como o upside é ~ (15 / P-EBIT − 1), "
        "o topo tende a ser o menor P/EBIT — as de P/EBIT baixo (possível EBIT "
        "distorcido) vêm marcadas com ⚠️ para você conferir a tese."
    )
    c1, c2, c3 = st.columns(3)
    liq_min = c1.number_input(
        "Liquidez mín. (R$/dia)", value=1_000_000, step=500_000, min_value=0,
        help="Filtra ações pouco negociadas — sem isso o topo vira lixo ilíquido.",
    )
    cresc_min = c2.number_input(
        "Cresc. receita 5a mín. (%)", value=0.0, step=1.0,
        help="O modelo pressupõe EBIT crescente. Filtra empresas cujo crescimento "
        "de receita em 5 anos (proxy) ficou abaixo disso. Empresas sem o dado saem.",
    )
    exigir_crescimento = c2.checkbox("Exigir crescimento", value=True)
    pebit_min = c1.number_input(
        "P/EBIT mín. (0 = mostrar tudo)", value=0.0, step=0.5, min_value=0.0,
        help="Por padrão mostramos tudo e só sinalizamos com ⚠️ as de P/EBIT baixo "
        "(possível EBIT distorcido). Suba o piso se quiser excluí-las do ranking.",
    )
    so_desconto = c3.checkbox("Só em desconto", value=True)
    atualizar = False  # usa o cache; sem caixa na tela

    if st.button("Rodar screener", type="primary"):
        with st.spinner("Avaliando todas as ações da B3..."):
            df = baixar_tabela_fundamentus(usar_cache=not atualizar)
            ranking = rodar_screener(
                df,
                tma=tma,
                retorno_alvo=retorno_alvo,
                cenarios=montar_cenarios(valores_cenarios),
                anos_fase_1=anos_fase_1,
                anos_fase_2=anos_fase_2,
                liquidez_minima=float(liq_min),
                crescimento_minimo=(cresc_min / 100.0) if exigir_crescimento else None,
                pebit_minimo=float(pebit_min),
            )
            st.session_state.screener = ranking

    ranking = st.session_state.get("screener")
    if ranking is None or ranking.empty:
        if ranking is not None:
            st.info("Nenhuma ação passou nos filtros.")
        return

    tabela = ranking.copy()
    if so_desconto:
        tabela = tabela[tabela["veredito"] == "desconto"]

    # Setor (via Yahoo, cacheado) + filtro por setor, em português.
    import setores_b3 as sb3
    tks = list(tabela["ticker"].astype(str).str.upper())
    mapa = sb3.carregar_mapa()
    faltam = [t for t in tks if t not in mapa]
    if faltam:
        barra = st.progress(0.0, text=f"Buscando setor de {len(faltam)} ações (1ª vez; depois fica em cache)…")
        mapa = sb3.garantir_setores(tks, progresso=lambda f, t: barra.progress(f / t, text=f"Setor… {f}/{t}"))
        barra.empty()
    else:
        mapa = sb3.garantir_setores(tks)
    tabela["setor"] = tabela["ticker"].astype(str).str.upper().map(
        lambda t: _SETORES_PT.get(mapa.get(t, "—"), mapa.get(t, "—")))

    setores_disp = sorted(s for s in tabela["setor"].unique() if s and s != "—")
    sel = st.multiselect(
        "Setores", setores_disp, default=setores_disp, key="scr_setores",
        help="Filtra por setor — ex.: desmarque Tecnologia para ver só as não-tech.",
    )
    if sel and len(sel) < len(setores_disp):
        tabela = tabela[tabela["setor"].isin(sel)]
    if tabela.empty:
        st.info("Nenhuma ação nos setores selecionados.")
        return

    st.markdown(
        f'<div class="ciano-label">Ranking — {len(tabela)} ações</div>',
        unsafe_allow_html=True,
    )
    exibir = tabela.rename(
        columns={
            "ticker": "Ticker",
            "setor": "Setor",
            "base": "Base",
            "alerta": "Alerta",
            "preco_atual": "Preço (R$)",
            "p_ebit": "P/EBIT",
            "veredito": "Veredito",
            "upside_pct": "Upside (%)",
            "valuation": "Valuation (R$)",
            "cresc_receita_5a_pct": "Cresc. Rec. 5a (%)",
            "liquidez": "Liquidez (R$)",
        }
    ).set_index("Ticker")
    st.dataframe(exibir, use_container_width=True, height=560)
    _baixar_csv_br(exibir, "screener_b3", "dl_screener")

    # Salvar o resultado como lista nomeada (reusável na aba Gatilhos)
    import listas as lst

    st.markdown('<div class="ciano-label">Salvar como lista</div>', unsafe_allow_html=True)
    cs1, cs2, cs3 = st.columns([3, 2, 2])
    nome = cs1.text_input("Nome da lista", value="Screener", key="scr_nome").strip()
    topn = int(cs2.number_input(
        "Salvar top N", value=min(20, len(tabela)), min_value=1, max_value=len(tabela), step=5
    ))
    cs3.write("")
    if cs3.button("💾 Salvar lista") and nome:
        lst.salvar_lista(nome, list(tabela["ticker"].head(topn)))
        st.success(f'Lista "{nome}" salva com {topn} tickers.')


CARTEIRA_PADRAO = "Minha carteira"


def _salvar_carteira(nome: str, tickers: list) -> None:
    """Grava a carteira nomeada. A padrão também espelha em carteira.json, para a
    opção 'Minha carteira' da aba Gatilhos continuar enxergando a mesma coisa."""
    import carteira as cart
    import listas as lst

    lst.salvar_lista(nome, tickers)
    if nome == CARTEIRA_PADRAO:
        cart.salvar_carteira(tickers)


def _migrar_carteira_antiga() -> None:
    """Move a carteira única legada (carteira.json) para uma carteira nomeada."""
    import carteira as cart
    import listas as lst

    antigos = cart.carregar_carteira()
    if antigos and CARTEIRA_PADRAO not in lst.carregar_listas():
        lst.salvar_lista(CARTEIRA_PADRAO, antigos)


def _aba_carteira(tma, retorno_alvo, valores_cenarios, anos_fase_1, anos_fase_2) -> None:
    import listas as lst
    from fundamentus_scraper import baixar_tabela_fundamentus, buscar_dados_ticker
    from lote import avaliar_lote

    _migrar_carteira_antiga()

    st.caption(
        "Monte **várias carteiras** e avalie cada uma de uma vez. Elas ficam salvas em "
        "`data/listas.json`."
    )

    carteiras = lst.carregar_listas()
    nomes = sorted(carteiras)
    NOVA = "➕ Nova carteira..."

    escolha = st.selectbox("Carteira", nomes + [NOVA], key="cart_sel")
    if escolha == NOVA:
        c1, c2 = st.columns([4, 1])
        nome_novo = c1.text_input("Nome da nova carteira", key="cart_nome",
                                  placeholder="ex.: Dividendos, Small caps, Long prazo").strip()
        if c2.button("Criar", type="primary") and nome_novo:
            if nome_novo in carteiras:
                st.warning(f"Já existe uma carteira chamada '{nome_novo}'.")
            else:
                _salvar_carteira(nome_novo, [])
                st.success(f"Carteira '{nome_novo}' criada.")
                st.rerun()
        return

    tickers = carteiras.get(escolha, [])

    col_a, col_b = st.columns([4, 1])
    novo = col_a.text_input("Adicionar ticker", value="", key="cart_novo",
                            placeholder="ex.: PRIO3").strip().upper()
    if col_b.button("Adicionar", type="primary") and novo:
        # Valida no Fundamentus antes de salvar (evita typos — "WEOE3" em vez de WEGE3).
        df_val = baixar_tabela_fundamentus()
        if (df_val["ticker"].str.upper() == novo).any():
            _salvar_carteira(escolha, tickers + [novo])
            st.success(f"{novo} adicionado a '{escolha}'.")
            st.rerun()
        else:
            st.warning(f"{novo} não foi encontrado no Fundamentus — verifique o ticker.")

    if not tickers:
        st.info(f"A carteira '{escolha}' está vazia. Adicione tickers acima.")
    else:
        st.caption(f"**{escolha}** — {len(tickers)} empresa(s): " + ", ".join(tickers))
        rem = st.multiselect("Remover da carteira", tickers, key="cart_rem")
        if rem and st.button("Remover selecionados"):
            _salvar_carteira(escolha, [t for t in tickers if t not in rem])
            st.rerun()

        if st.button("Avaliar carteira", type="primary"):
            with st.spinner(f"Avaliando '{escolha}'..."):
                df = baixar_tabela_fundamentus()
                empresas, falhas = [], []
                for t in tickers:
                    try:
                        d = buscar_dados_ticker(t, df=df)
                        linha = df[df["ticker"].str.upper() == t]
                        p_l = pd.to_numeric(linha["p_l"], errors="coerce").iloc[0] if not linha.empty else None
                        empresas.append({
                            "ticker": t,
                            "preco_atual": d["preco_atual"],
                            "ebit_por_acao": d["ebit_atual"] / d["acoes_em_circulacao"],
                            "lpa": (d["preco_atual"] / p_l) if (p_l and p_l > 0) else None,
                            "base_calculo": d.get("base_calculo", "EBIT"),
                        })
                    except ValueError as e:
                        falhas.append((t, str(e)[:70]))
                st.session_state.carteira_result = {
                    "nome": escolha,
                    "df": avaliar_lote(
                        empresas, cenarios=montar_cenarios(valores_cenarios), tma=tma,
                        retorno_alvo=retorno_alvo, anos_fase_1=anos_fase_1, anos_fase_2=anos_fase_2,
                    ),
                    "falhas": falhas,
                }

    with st.expander("🗑️ Excluir esta carteira"):
        st.caption(f"Remove '{escolha}' e seus tickers. Não afeta as outras carteiras.")
        if st.button(f"Excluir '{escolha}'"):
            lst.remover_lista(escolha)
            st.session_state.pop("carteira_result", None)
            st.success(f"Carteira '{escolha}' excluída.")
            st.rerun()

    res = st.session_state.get("carteira_result")
    if res and not res["df"].empty:
        st.markdown(
            f'<div class="ciano-label">{res["nome"]} — avaliada</div>', unsafe_allow_html=True
        )
        exibir = res["df"].rename(columns={
            "ticker": "Ticker", "preco": "Preço R$",
            "justo_lpa": "Justo LPA R$", "upside_lpa": "Upside LPA (%)",
            "tma_lpa_pct": "TIR impl. LPA (%)",
            "justo_ebit": "Justo EBIT R$", "upside_ebit": "Upside EBIT (%)",
            "tma_ebit_pct": "TIR impl. EBIT (%)",
            "alavancada": "Alav.", "base": "Base", "veredito": "Veredito",
        }).drop(columns=["nome"], errors="ignore").set_index("Ticker")
        st.dataframe(exibir, use_container_width=True)
        _baixar_csv_br(exibir, f"carteira_{res['nome']}", "dl_carteira")
        st.caption(
            "Cenário intermediário, ordenado pelo upside do **LPA**. **⚠️ Alav.** = o EBIT vai "
            "para credores; use as colunas do LPA."
        )
        if res["falhas"]:
            with st.expander(f"⚠️ {len(res['falhas'])} não avaliada(s)"):
                for t, erro in res["falhas"]:
                    st.caption(f"**{t}** — {erro}")


def _precos_candidatos_ranking(df, liquidez_minima: float) -> dict:
    """{ticker: preço} das empresas que entram no ranking (P/EBIT > 0 e líquidas).

    Espelha os filtros de rankear_qualidade para só buscar dividendos de quem de
    fato será ranqueado (evita bater no Yahoo Finance para o mercado inteiro).
    """
    p_ebit = pd.to_numeric(df.get("p_ebit"), errors="coerce")
    preco = pd.to_numeric(df.get("preco_atual"), errors="coerce")
    liquidez = pd.to_numeric(df.get("liquidez"), errors="coerce")
    ok = (p_ebit > 0) & (preco > 0)
    if liquidez_minima > 0:
        ok &= liquidez >= liquidez_minima
    cand = df[ok]
    return dict(zip(cand["ticker"].astype(str).str.upper(), preco[ok]))


def _aba_ranking(tma, retorno_alvo, valores_cenarios, anos_fase_1, anos_fase_2) -> None:
    from fundamentus_scraper import baixar_tabela_fundamentus
    from ranking import PESOS_PADRAO, rankear_qualidade

    st.caption(
        "Ranking combinado: solidez financeira (Dív.Líq/EBIT, Dív.Líq/Patrim., "
        "Liquidez Corr.) + qualidade (ROIC, ROE, Margem EBIT) + upside do valuation "
        "+ dividendos (DY médio dos últimos 3 anos). "
        "Bancos e empresas sem EBIT positivo ficam de fora."
    )
    c1, c2 = st.columns(2)
    liq_min = c1.number_input(
        "Liquidez mín. (R$/dia)", value=1_000_000, step=500_000, min_value=0, key="rk_liq"
    )
    atualizar = False  # usa o cache; sem caixa na tela

    with st.expander("⚖️ Pesos das categorias (relativos)", expanded=True):
        st.caption("Solidez financeira")
        a1, a2, a3 = st.columns(3)
        p_de = a1.number_input("Dív.Líq/EBIT", value=PESOS_PADRAO["div_liq_ebit"], min_value=0.0, step=5.0, key="w_de")
        p_dp = a2.number_input("Dív.Líq/Patrim.", value=PESOS_PADRAO["div_liq_patrim"], min_value=0.0, step=5.0, key="w_dp")
        p_lc = a3.number_input("Liquidez Corr.", value=PESOS_PADRAO["liquidez_corrente"], min_value=0.0, step=5.0, key="w_lc")
        st.caption("Qualidade do negócio")
        b1, b2, b3 = st.columns(3)
        p_roic = b1.number_input("ROIC", value=PESOS_PADRAO["roic"], min_value=0.0, step=5.0, key="w_roic")
        p_roe = b2.number_input("ROE", value=PESOS_PADRAO["roe"], min_value=0.0, step=5.0, key="w_roe")
        p_mrg = b3.number_input("Margem EBIT", value=PESOS_PADRAO["margem_ebit"], min_value=0.0, step=5.0, key="w_mrg")
        st.caption("Valuation e proventos")
        d1, d2, _d3 = st.columns(3)
        p_up = d1.number_input("Upside", value=PESOS_PADRAO["upside"], min_value=0.0, step=5.0, key="w_up")
        p_div = d2.number_input(
            "Dividendos (DY 3a)", value=PESOS_PADRAO["dividendos"], min_value=0.0, step=5.0, key="w_div"
        )
        pesos = {
            "div_liq_ebit": p_de, "div_liq_patrim": p_dp, "liquidez_corrente": p_lc,
            "roic": p_roic, "roe": p_roe, "margem_ebit": p_mrg, "upside": p_up,
            "dividendos": p_div,
        }
        soma = sum(pesos.values())
        if soma <= 0:
            st.warning("Ao menos um peso precisa ser maior que zero.")
        else:
            st.caption(
                f"Solidez ≈ {round(100 * (p_de + p_dp + p_lc) / soma)}% · "
                f"Qualidade ≈ {round(100 * (p_roic + p_roe + p_mrg) / soma)}% · "
                f"Upside ≈ {round(100 * p_up / soma)}% · "
                f"Dividendos ≈ {round(100 * p_div / soma)}% do score"
            )
        if p_div > 0:
            st.caption(
                "ℹ️ Com peso em Dividendos, a 1ª execução busca o histórico de "
                "proventos no Yahoo Finance (pode demorar); depois fica em cache (24h)."
            )

    if st.button("Rodar ranking", type="primary") and sum(pesos.values()) > 0:
        with st.spinner("Avaliando solidez, qualidade e upside de todas as ações..."):
            df = baixar_tabela_fundamentus(usar_cache=not atualizar)

        dividendos = None
        if pesos.get("dividendos", 0) > 0:
            precos = _precos_candidatos_ranking(df, float(liq_min))
            with st.spinner(
                f"Buscando dividendos (3 anos) de {len(precos)} empresas no Yahoo Finance..."
            ):
                from dividendos import buscar_dy_medio_3anos

                dividendos = buscar_dy_medio_3anos(precos, usar_cache=not atualizar)

        with st.spinner("Montando o ranking..."):
            st.session_state.ranking = rankear_qualidade(
                df, pesos=pesos, liquidez_minima=float(liq_min),
                tma=tma, retorno_alvo=retorno_alvo,
                cenarios=montar_cenarios(valores_cenarios),
                anos_fase_1=anos_fase_1, anos_fase_2=anos_fase_2,
                dividendos=dividendos,
            )

    ranking = st.session_state.get("ranking")
    if ranking is None:
        return
    if ranking.empty:
        st.info("Nenhuma ação passou nos filtros.")
        return

    st.markdown(
        f'<div class="ciano-label">Ranking — {len(ranking)} empresas</div>',
        unsafe_allow_html=True,
    )
    exibir = ranking.rename(
        columns={
            "ticker": "Ticker",
            "score": "Score",
            "solidez": "Solidez",
            "qualidade": "Qualidade",
            "upside_pct": "Upside (%)",
            "dy_medio_3a_pct": "Div. 3a (%)",
            "div_liq_ebit": "Dív.Líq/EBIT",
            "roic_pct": "ROIC (%)",
            "roe_pct": "ROE (%)",
            "margem_ebit_pct": "Margem EBIT (%)",
        }
    ).set_index("Ticker")
    st.dataframe(exibir, use_container_width=True, height=560)
    _baixar_csv_br(exibir, "ranking_b3", "dl_ranking")


def _aba_eua() -> None:
    import mercado_eua as meua
    from valuation_engine import PREMISSAS_EUA

    universo = meua.carregar_universo()
    st.caption(
        f"Valuation de {len(universo)} empresas americanas (metodologia Ciano), com a "
        f"**TMA em dólar** ({PREMISSAS_EUA['tma']*100:.0f}% a.a. — o fluxo é em USD). "
        "Bancos usam o lucro líquido no lugar do EBIT. Os filtros abaixo removem os "
        "*upsides-fantasma*: empresas muito alavancadas (o EBIT vai pagar juros, não o "
        "acionista) e múltiplos anômalos (P/EBIT < 3)."
    )

    c1, c2, c3 = st.columns(3)
    dl_max = c1.number_input(
        "Dív.Líq/EBIT máx.", value=meua.DIV_LIQ_EBIT_MAX_PADRAO, min_value=0.0, step=0.5, key="eua_dl",
        help="0 = sem filtro de alavancagem. Bancos passam sempre.",
    )
    pebit_min = c2.number_input(
        "P/EBIT mín.", value=meua.P_EBIT_MINIMO_PADRAO, min_value=0.0, step=0.5, key="eua_pe",
        help="Exclui múltiplos anômalos que geram upside irreal.",
    )
    tma_eua = _pct_para_fracao(
        c3.number_input("TMA em dólar (%)", value=PREMISSAS_EUA["tma"] * 100, min_value=0.0, step=0.5, key="eua_tma")
    )
    c4, c5 = st.columns(2)
    so_crescente = c4.checkbox("Só EBIT crescente", value=False, key="eua_cresc")
    atualizar = False  # usa o cache; sem caixa na tela

    setores_univ = sorted({x.get("setor") for x in universo if x.get("setor")})
    sel_pt = st.multiselect(
        "Setores", [_SETORES_PT.get(s, s) for s in setores_univ],
        default=[_SETORES_PT.get(s, s) for s in setores_univ], key="eua_setores",
        help="Filtra por setor — ex.: desmarque Tecnologia para ver só as não-tech. "
        "Reaplica na hora, sem precisar rodar de novo.",
    )
    pt_para_en = {_SETORES_PT.get(s, s): s for s in setores_univ}
    setores_sel = {pt_para_en[s] for s in sel_pt}

    if st.button("Rodar valuation EUA", type="primary", key="eua_run"):
        barra = st.progress(0.0, text="Buscando dados no Yahoo Finance...")

        def _prog(feitos, total):
            barra.progress(feitos / total, text=f"Buscando dados... {feitos}/{total}")

        df = meua.buscar_dados_eua(usar_cache=not atualizar, progresso=_prog)
        barra.empty()
        if df.empty:
            st.error("Não foi possível obter dados. Tente novamente (limite do Yahoo).")
            return
        st.session_state.eua = meua.rankear_eua(
            df, div_liq_ebit_max=dl_max, p_ebit_minimo=pebit_min,
            apenas_crescente=so_crescente, tma=tma_eua,
        )

    ranking = st.session_state.get("eua")
    if ranking is None:
        st.info("Clique em **Rodar valuation EUA**. A 1ª vez baixa os demonstrativos (alguns minutos); depois fica em cache (12h).")
        return
    if ranking.empty:
        st.info("Nenhuma empresa passou nos filtros.")
        return

    # Filtro de setores aplicado na exibição (reage na hora, sem re-rodar o Yahoo).
    if setores_sel and len(setores_sel) < len(setores_univ):
        ranking = ranking[ranking["setor"].isin(setores_sel)]
    if ranking.empty:
        st.info("Nenhuma empresa nos setores selecionados.")
        return
    ranking = ranking.copy()
    ranking["setor"] = ranking["setor"].map(lambda s: _SETORES_PT.get(s, s))

    n_desc = int((ranking["veredito"] == "desconto").sum())
    st.markdown(
        f'<div class="ciano-label">EUA — {len(ranking)} empresas · {n_desc} com desconto</div>',
        unsafe_allow_html=True,
    )
    exibir = ranking.rename(
        columns={
            "ticker": "Ticker", "nome": "Empresa", "setor": "Setor",
            "upside_pct": "Upside (%)", "veredito": "Veredito", "preco": "Preço US$",
            "justo": "Justo US$", "div_liq_ebit": "Dív.Líq/EBIT", "p_ebit": "P/EBIT",
            "dy_medio_3a_pct": "Div. 3a (%)", "base": "Base", "citacoes": "Convicção",
        }
    ).drop(columns=["crescente"]).set_index("Ticker")
    st.dataframe(exibir, use_container_width=True, height=560)
    _baixar_csv_br(exibir, "eua_valuation", "dl_eua")
    st.caption("Convicção = nº de posts que citaram a empresa (proxy de consenso de mercado, do screening de origem).")


def _grafico_trajetoria(serie: list, rotulo: str, sufixo: str = "") -> None:
    """Linha da trajetória histórica de um indicador macro."""
    if not serie:
        st.caption("Sem histórico disponível para este indicador.")
        return
    dfg = pd.DataFrame(serie)
    # Tenta usar os anos de verdade no eixo X (datas dd/mm/aaaa). Se não parsear,
    # cai para a ordem sequencial sem rótulos (comportamento antigo).
    dfg["dt"] = pd.to_datetime(dfg["data"], dayfirst=True, errors="coerce")
    usar_tempo = dfg["dt"].notna().mean() > 0.8
    if usar_tempo:
        eixo_x = alt.X("dt:T", title=None,
                       axis=alt.Axis(format="%Y", tickCount="year", labelColor=COR_LIGHT,
                                     grid=False, labelAngle=0))
    else:
        dfg["ordem"] = range(len(dfg))
        eixo_x = alt.X("ordem:Q", title=None, axis=alt.Axis(labels=False, grid=False, ticks=False))
    linha = (
        alt.Chart(dfg)
        .mark_line(color=COR_ACCENT, strokeWidth=2)
        .encode(
            x=eixo_x,
            y=alt.Y("valor:Q", title=None, scale=alt.Scale(zero=False),
                    axis=alt.Axis(grid=True, gridOpacity=0.15, labelColor=COR_LIGHT)),
            tooltip=[alt.Tooltip("data:N", title="Data"),
                     alt.Tooltip("valor:Q", title=rotulo, format=".2f")],
        )
        .properties(height=180)
        .configure_view(strokeWidth=0)
        .configure(background="rgba(0,0,0,0)")
    )
    st.altair_chart(linha, use_container_width=True)
    ini, fim = dfg.iloc[0], dfg.iloc[-1]
    st.caption(
        f"{ini['data']}: {ini['valor']:.2f}{sufixo}  →  {fim['data']}: {fim['valor']:.2f}{sufixo}"
        f"  ({len(dfg)} pontos)"
    )


_SINAL_MACRO = {
    "alivia": ("alivia a bolsa", "#16A34A"),
    "aperta": ("aperta a bolsa", "#DC2626"),
    "neutro": ("neutro", "#D97706"),
}


def _chip_sinal(estado: str) -> str:
    """Chip 'alivia/aperta a bolsa' pelo SENTIDO econômico do indicador."""
    cfg = _SINAL_MACRO.get(estado)
    if not cfg:
        return ""
    rot, cor = cfg
    return (
        f'<span style="display:inline-flex;align-items:center;gap:5px;font-size:0.64rem;'
        f'font-weight:600;color:#64748B;letter-spacing:.02em;">'
        f'<span style="width:7px;height:7px;border-radius:50%;background:{cor};"></span>'
        f'{rot}</span>'
    )


def _indicador_macro(col, rotulo: str, no: dict, fmt, sufixo: str = "",
                     delta_key: str = None, ajuda: str = None,
                     sinal: str = None, trajetoria: bool = True) -> None:
    """Métrica + (opcional) chip de sentido e expander com a trajetória histórica."""
    d = no or {}
    val = d.get("valor")
    with col:
        delta = None
        if delta_key and d.get(delta_key) is not None:
            delta = f"{d[delta_key]:+.1f}% no ano"
        st.metric(rotulo, fmt(val) if val is not None else "—", delta=delta,
                  help=ajuda or d.get("erro"))
        if sinal:
            st.markdown(_chip_sinal(sinal), unsafe_allow_html=True)
        if trajetoria:
            with st.expander("📈 trajetória"):
                _grafico_trajetoria(d.get("serie") or [], rotulo, sufixo)


_VEREDITO_MACRO = {
    "favoravel": ("Vento a favor", "#16A34A", "O conjunto macro está ajudando a bolsa agora."),
    "misto": ("Equilibrado", "#D97706", "Forças nos dois sentidos — macro sem viés claro."),
    "contra": ("Vento contra", "#DC2626", "O conjunto macro está pesando sobre a bolsa agora."),
}


def _estados_macro(g: dict, b: dict) -> dict:
    """Classifica cada driver em alivia/aperta/neutro pelo SENTIDO para a bolsa."""
    def v(node):
        return (node or {}).get("valor")

    def faixa(x, lo, hi, bom_alto=False):
        if x is None:
            return None
        if x <= lo:
            return "aperta" if bom_alto else "alivia"
        if x >= hi:
            return "alivia" if bom_alto else "aperta"
        return "neutro"

    e = {}
    e["dolar"] = faixa((g.get("dolar_real") or {}).get("var_ano"), -3, 3)   # real forte alivia
    e["dxy"] = faixa((g.get("dxy") or {}).get("var_ano"), -3, 3)
    e["treasury"] = faixa((g.get("treasury10a") or {}).get("var_ano"), -5, 5)
    e["carry"] = faixa(v(g.get("carry_real")), 1, 3, bom_alto=True)         # carry alto alivia
    e["juro_real"] = faixa(v(b.get("juro_real_ex_ante")), 5, 7)             # juro real alto aperta
    e["ipca"] = faixa(v(b.get("ipca12m")), 4, 5)
    e["divida"] = faixa(v(b.get("divida_pib")), 72, 78)                     # dívida alta aperta
    e["spread"] = faixa(v(b.get("spread_ey_ntnb")), -0.5, 0.5, bom_alto=True)  # prêmio alto alivia
    selic, fsel = v(b.get("selic")), v(b.get("focus_selic"))
    if selic is None or fsel is None:
        e["selic_dir"] = None
    else:
        e["selic_dir"] = ("alivia" if fsel < selic - 0.25
                          else "aperta" if fsel > selic + 0.25 else "neutro")
    return e


def _reads_macro(g: dict, b: dict, e: dict) -> list:
    """Frases em português — 'o que isso quer dizer pra bolsa' — só do que não é neutro."""
    def v(node):
        return (node or {}).get("valor")

    reads = []
    jr = v(b.get("juro_real_ex_ante"))
    if e.get("juro_real") == "aperta":
        reads.append(f"Juro real alto (~{jr:.1f}%) segura a economia e comprime o valuation.")
    elif e.get("juro_real") == "alivia":
        reads.append(f"Juro real mais baixo (~{jr:.1f}%) tende a destravar o valuation.")
    if e.get("selic_dir") == "alivia":
        reads.append("Mercado (Focus) vê a Selic caindo à frente — vento a favor de ações.")
    elif e.get("selic_dir") == "aperta":
        reads.append("Mercado (Focus) vê a Selic subindo à frente — pressão sobre ações.")
    sp = v(b.get("spread_ey_ntnb"))
    if e.get("spread") == "alivia":
        reads.append(f"Bolsa paga prêmio sobre a NTN-B (spread {sp:+.1f} p.p.) — barata no relativo.")
    elif e.get("spread") == "aperta":
        reads.append(f"Bolsa sem prêmio sobre a renda fixa real (spread {sp:+.1f} p.p.) — cara no relativo.")
    cy = v(g.get("carry_real"))
    if e.get("carry") == "alivia":
        reads.append(f"Carry real alto ({cy:+.1f} pp vs EUA) atrai capital — se o risco-país ajudar.")
    elif e.get("carry") == "aperta":
        reads.append(f"Carry real baixo ({cy:+.1f} pp vs EUA) dá pouco incentivo ao estrangeiro.")
    dp = v(b.get("divida_pib"))
    if e.get("divida") == "aperta":
        reads.append(f"Dívida/PIB elevada ({dp:.0f}%) mantém o risco fiscal no radar.")
    if e.get("dolar") == "aperta":
        reads.append("Real se enfraquecendo no ano — sinal de saída de fluxo.")
    elif e.get("dolar") == "alivia":
        reads.append("Real se fortalecendo no ano — sinal de entrada de fluxo.")
    return reads


def _banner_veredito(chave: str, reads: list) -> str:
    rot, cor, sub = _VEREDITO_MACRO[chave]
    itens = "".join(f'<li style="margin-bottom:4px;">{html.escape(r)}</li>' for r in reads if r)
    if not itens:
        itens = '<li>Dados insuficientes para uma leitura confiável agora.</li>'
    return (
        f'<div style="background:{COR_CARD};border:1px solid {COR_BORDA};'
        f'border-left:5px solid {cor};border-radius:12px;padding:16px 20px;margin:2px 0 6px;'
        f'box-shadow:0 1px 3px rgba(19,34,74,.06);">'
        f'<div style="font-size:0.7rem;letter-spacing:.12em;text-transform:uppercase;color:#64748B;'
        f'font-weight:700;margin-bottom:2px;">Leitura do macro hoje</div>'
        f'<div style="font-size:1.4rem;font-weight:800;color:{cor};margin-bottom:1px;">{rot}</div>'
        f'<div style="font-size:0.9rem;color:{COR_MUT};margin-bottom:9px;">{html.escape(sub)}</div>'
        f'<ul style="margin:0;padding-left:18px;font-size:0.92rem;line-height:1.55;color:#132244;">{itens}</ul>'
        f'</div>'
    )


def _mural_macro(dados: dict, est: dict) -> None:
    """Todos os indicadores crus (o app usa, mas só mostra sob demanda)."""
    g = dados.get("global", {})
    b = dados.get("brasil", {})

    st.markdown('<div class="ciano-label">🌎 Global / Fluxo</div>', unsafe_allow_html=True)
    c1, c2, c3, c4 = st.columns(4)
    _indicador_macro(c1, "Dólar (R$)", g.get("dolar_real"), lambda v: f"R$ {v:.2f}".replace(".", ","),
                     delta_key="var_ano", sinal=est.get("dolar"),
                     ajuda="USD/BRL — quanto vale 1 dólar em reais (Yahoo). Sobe = real mais fraco.")
    _indicador_macro(c2, "DXY (índice dólar)", g.get("dxy"), lambda v: f"{v:.2f}",
                     delta_key="var_ano", sinal=est.get("dxy"),
                     ajuda="Dólar contra uma cesta de moedas fortes.")
    _indicador_macro(c3, "Ouro (US$/oz)", g.get("ouro"),
                     lambda v: f"US$ {v:,.0f}".replace(",", "."), delta_key="var_ano")
    _indicador_macro(c4, "Treasury 10 anos", g.get("treasury10a"), lambda v: f"{v:.2f}%",
                     sufixo="%", delta_key="var_ano", sinal=est.get("treasury"),
                     ajuda="Juro longo dos EUA — o 'sem risco' em dólar.")
    e1, e2 = st.columns(2)
    _indicador_macro(e1, "Inflação EUA (CPI 12m)", g.get("cpi_eua"), lambda v: f"{v:.2f}%",
                     sufixo="%", ajuda="CPI cheio em 12 meses (fonte: BLS).")
    carry = g.get("carry_real") or {}
    brr, usr = carry.get("br_real"), carry.get("us_real")
    _indicador_macro(e2, "Carry: juro real BR − EUA", carry, lambda v: f"{v:+.1f} pp",
                     sinal=est.get("carry"),
                     ajuda=(f"Diferencial de juro REAL (BR {brr:.1f}% − EUA {usr:.1f}%). "
                            if (brr is not None and usr is not None) else "")
                     + "O prêmio de juro real por ficar no real em vez do dólar. Quanto maior, "
                     "mais atrai capital — MAS só se o risco fiscal/país estiver contido.")

    st.markdown('<div class="ciano-label">🇧🇷 Brasil — Macro</div>', unsafe_allow_html=True)
    d1, d2, d3, d4 = st.columns(4)
    _indicador_macro(d1, "Selic meta", b.get("selic"), lambda v: f"{v:.2f}%", sufixo="%",
                     ajuda="Taxa básica de juros (meta, a.a.).")
    _indicador_macro(d2, "IPCA (12 meses)", b.get("ipca12m"), lambda v: f"{v:.2f}%", sufixo="%",
                     sinal=est.get("ipca"), ajuda="Inflação acumulada em 12 meses.")
    _indicador_macro(d3, "CDI (12 meses)", b.get("cdi12m"), lambda v: f"{v:.2f}%", sufixo="%",
                     ajuda="CDI acumulado nos últimos 252 pregões (SGS 4389).")
    _indicador_macro(d4, "Dívida Bruta / PIB", b.get("divida_pib"), lambda v: f"{v:.1f}%", sufixo="%",
                     sinal=est.get("divida"), ajuda="Dívida bruta do governo geral sobre o PIB.")
    ref = (b.get("focus_ipca") or {}).get("ref")
    ano = f"para o fim de {ref}" if ref else "para o ano de referência"
    ano_cheio = f"para o ano cheio de {ref}" if ref else "para o ano cheio"
    f1, f2, f3, f4 = st.columns(4)
    _indicador_macro(f1, "Juro real ex-ante", b.get("juro_real_ex_ante"), lambda v: f"{v:.1f}%",
                     sufixo="%", sinal=est.get("juro_real"),
                     ajuda="((1+Selic Focus)/(1+IPCA Focus) − 1). Juro real alto pressiona o valuation.")
    _indicador_macro(f2, "Focus — IPCA", b.get("focus_ipca"), lambda v: f"{v:.2f}%", sufixo="%",
                     ajuda=f"Mediana das expectativas (Focus/BC) para o IPCA {ano_cheio}.")
    _indicador_macro(f3, "Focus — Selic", b.get("focus_selic"), lambda v: f"{v:.2f}%", sufixo="%",
                     sinal=est.get("selic_dir"),
                     ajuda=f"Mediana das expectativas (Focus/BC) para a Selic {ano}.")
    _indicador_macro(f4, "Focus — PIB", b.get("focus_pib"), lambda v: f"{v:.2f}%", sufixo="%",
                     ajuda=f"Mediana das expectativas (Focus/BC) para o PIB {ano_cheio}.")

    st.markdown('<div class="ciano-label">📊 Valuation do mercado (earnings yield × NTN-B)</div>',
                unsafe_allow_html=True)
    pl_m = b.get("pl_mercado", {})
    ntnb = b.get("ntnb_10a", {})
    spread = b.get("spread_ey_ntnb", {})
    v1, v2, v3, v4 = st.columns(4)
    _indicador_macro(v1, "P/L mercado (pond. liquidez)", pl_m, lambda v: f"{v:.2f}x",
                     ajuda=f"{pl_m.get('n_papeis', '—')} papéis líquidos, P/L positivo e não-outlier (<30x).")
    _indicador_macro(v2, "Earnings yield", {"valor": pl_m.get("earnings_yield")}, lambda v: f"{v:.2f}%",
                     sufixo="%", ajuda="1 / P/L do mercado.")
    _indicador_macro(v3, "NTN-B 10 anos", ntnb, lambda v: f"{v:.2f}%", sufixo="%",
                     ajuda=f"Vencimento: {ntnb.get('vencimento', '—')}. Data-base: {ntnb.get('data', '—')}.")
    _indicador_macro(v4, "Spread (p.p.)", spread, lambda v: f"{v:+.2f}", sinal=est.get("spread"),
                     ajuda="Earnings yield − NTN-B 10a. Positivo = bolsa paga prêmio sobre a renda fixa real.")
    if pl_m.get("erro"):
        st.warning(f"P/L do mercado indisponível: {pl_m['erro']}")
    if ntnb.get("erro"):
        st.warning(f"NTN-B indisponível: {ntnb['erro']}")


def _aba_macro() -> None:
    import macro as mac

    if st.button("Atualizar dados macro", type="primary", key="macro_upd"):
        with st.spinner("Buscando indicadores (Yahoo + BLS + Banco Central)..."):
            st.session_state.macro = mac.buscar_macro(usar_cache=False)

    dados = st.session_state.get("macro")
    if dados is None:
        with st.spinner("Carregando indicadores..."):
            dados = mac.buscar_macro()
            st.session_state.macro = dados

    g = dados.get("global", {})
    b = dados.get("brasil", {})
    est = _estados_macro(g, b)
    reads = _reads_macro(g, b, est)

    # Veredito = soma dos drivers mais robustos.
    drivers = ["juro_real", "selic_dir", "spread", "carry", "divida"]
    score = sum({"alivia": 1, "aperta": -1}.get(est.get(k), 0) for k in drivers)
    chave = "favoravel" if score >= 2 else "contra" if score <= -2 else "misto"

    # 1) A LEITURA vem primeiro — é o que o app entrega de diferente.
    st.markdown(_banner_veredito(chave, reads), unsafe_allow_html=True)
    st.caption(
        "Leitura automática a partir de juro real, direção da Selic (Focus), prêmio da bolsa "
        "vs. NTN-B, carry e risco fiscal. Não é recomendação — é um resumo do cenário."
    )

    _bloco_premio_fiscal(b)

    # 2) Olhando pra frente (lucro esperado) e o que pode quebrar.
    _bloco_expectativa_lucro()
    _bloco_gatilhos(None)  # "O que derruba daqui" (movido da aba Ciclos p/ cá)

    # 3) Os números crus existem, mas ficam escondidos — qualquer site mostra dólar/IPCA.
    st.divider()
    if st.toggle("Mostrar os números por trás (dólar, juros, inflação, valuation)",
                 value=False, key="macro_raw",
                 help="O app usa todos esses dados na leitura acima. Abra só se quiser conferir."):
        _mural_macro(dados, est)
        ref = (b.get("focus_ipca") or {}).get("ref")
        if ref:
            st.caption(
                f"Focus com ano de referência {ref}. Fontes: Yahoo Finance, BLS (EUA) e "
                "Banco Central do Brasil (SGS/Olinda). Cache de 24h."
            )


_SINAL_FISCAL = {"aperta": ("pressiona o Copom", "#DC2626"), "neutro": ("neutro", "#D97706"),
                 "alivia": ("alivia o Copom", "#16A34A")}
_VEREDITO_FISCAL = {
    "aperta": ("O fiscal está pressionando o Copom", "#DC2626",
               "Os canais pelos quais o fiscal chega na Selic estão, na maioria, jogando contra cortes."),
    "neutro": ("O fiscal está neutro para o Copom", "#D97706",
               "Sinais nos dois sentidos: o fiscal não é, agora, o que decide a Selic."),
    "alivia": ("O fiscal está aliviando o Copom", "#16A34A",
               "Os canais fiscais estão abrindo espaço para a política monetária."),
}


def _chip_fiscal(estado: str | None) -> str:
    rot, cor = _SINAL_FISCAL.get(estado, ("sem dado", "#94A3B8"))
    return (f'<span style="display:inline-flex;align-items:center;gap:5px;font-size:0.68rem;font-weight:600;'
            f'color:#64748B;"><span style="width:7px;height:7px;border-radius:50%;background:{cor};"></span>'
            f'{rot}</span>')


def _metrica_fiscal(col, rotulo: str, valor: str, estado: str | None = None, sub: str = "", ajuda: str = None) -> None:
    with col:
        st.metric(rotulo, valor, help=ajuda)
        partes = [p for p in (_chip_fiscal(estado) if estado else "", html.escape(sub) if sub else "") if p]
        if partes:
            st.markdown(f'<div style="margin-top:-10px;font-size:0.78rem;color:{COR_MUT};">'
                        f'{" · ".join(partes)}</div>', unsafe_allow_html=True)


def _reads_fiscal(d: dict, e: dict, lc: dict) -> list:
    """Frases 'o que isso quer dizer para o Copom', só do que não é neutro."""
    f, c, cv = d.get("fiscal", {}), d.get("copom", {}), d.get("curva", {})
    ano = date.today().year
    r = []
    if e.get("esforco") == "aperta":
        r.append(f"Para a dívida parar de subir seria preciso primário de {_pt(f['primario_estabilizador'])}% do PIB; "
                 f"o Focus espera {_pt(f['focus'][str(ano + 1)]['primario'], 1, True)}% em {ano + 1}. "
                 f"Faltam {_pt(f['esforco_faltante'])} p.p. do PIB.")
    elif e.get("esforco") == "alivia":
        r.append("O primário esperado já basta para estabilizar a dívida.")
    if e.get("rev_divida") == "aperta":
        r.append(f"O Focus subiu a dívida esperada para {ano + 1} em {_pt(f['focus_divida_rev'], 2)} p.p. em 4 semanas.")
    elif e.get("rev_divida") == "alivia":
        r.append(f"O Focus reduziu a dívida esperada para {ano + 1} em {_pt(-f['focus_divida_rev'], 2)} p.p. em 4 semanas.")
    if e.get("expectativa") == "aperta":
        r.append(f"Expectativa de IPCA de {ano + 2} em {_pt(c['ipca_t2'], 2)}%, acima da meta de 3%: "
                 "expectativa desancorada é o principal motivo do Copom para não cortar.")
    elif e.get("expectativa") == "alivia":
        r.append(f"Expectativa de IPCA de {ano + 2} perto da meta ({_pt(c['ipca_t2'], 2)}%).")
    dec = cv.get("decomposicao") or {}
    if e.get("premio") == "aperta":
        r.append(f"O juro de 5 anos subiu {_pt(dec['domestico'] * 100, 0)} bps por fatores domésticos nos últimos "
                 f"{dec['pregoes']} pregões, além do que os Treasuries e o dólar explicam.")
    elif e.get("premio") == "alivia":
        r.append(f"O juro de 5 anos caiu {_pt(-dec['domestico'] * 100, 0)} bps por fatores domésticos nos últimos "
                 f"{dec['pregoes']} pregões: o mercado está tirando prêmio do Brasil.")
    if e.get("implicita") == "aperta":
        r.append(f"Inflação implícita de 5 anos subiu {_pt(cv['implicita_5a_var'] * 100, 0)} bps no mês.")
    elif e.get("implicita") == "alivia":
        r.append(f"Inflação implícita de 5 anos caiu {_pt(-cv['implicita_5a_var'] * 100, 0)} bps no mês.")
    if lc.get("acima_da_regra") is not None and lc["acima_da_regra"] > 1.5:
        r.append(f"A Selic está {_pt(lc['acima_da_regra'])} p.p. acima da regra de Taylor: é a cautela extra que o "
                 "Copom cobra pelo balanço de riscos, onde o fiscal pesa.")
    return r


def _aba_fiscal() -> None:
    import fiscal as fs

    if st.button("Atualizar dados fiscais", type="primary", key="fiscal_upd"):
        with st.spinner("Buscando BC, Focus, Tesouro e Yahoo (o BC é lento, ~1 min)..."):
            st.session_state.fiscal = fs.buscar_fiscal(usar_cache=False)
    d = st.session_state.get("fiscal")
    if d is None:
        with st.spinner("Carregando fiscal, Focus e curva de juros (~1 min na 1ª vez)..."):
            d = fs.buscar_fiscal()
            st.session_state.fiscal = d
    for a in d.get("avisos") or []:
        st.warning(f"⚠️ Fonte fora do ar: {a}")

    with st.expander("⚙️ Premissa da regra de Taylor", expanded=False):
        neutro = st.number_input("Juro real neutro (%)", value=fs.JURO_NEUTRO_COPOM, step=0.25, key="fiscal_neutro",
                                 help="O Copom passou a usar 5% em 2024. Mude para ver a Selic que a regra pede.")
    f, c, cv = d.get("fiscal", {}), d.get("copom", {}), d.get("curva", {})
    e = fs.estados(d)
    lc = fs.leitura_copom(d, neutro)
    chave, _ = fs.veredito(e)
    rot, cor, sub = _VEREDITO_FISCAL[chave]
    itens = "".join(f'<li style="margin-bottom:4px;">{html.escape(x)}</li>' for x in _reads_fiscal(d, e, lc)) \
        or "<li>Dados insuficientes para uma leitura agora.</li>"
    st.markdown(
        f'<div style="background:{COR_CARD};border:1px solid {COR_BORDA};border-left:5px solid {cor};'
        f'border-radius:12px;padding:16px 20px;margin:2px 0 6px;">'
        f'<div style="font-size:0.7rem;letter-spacing:.12em;text-transform:uppercase;color:#64748B;font-weight:700;">'
        f'Fiscal × Copom hoje</div>'
        f'<div style="font-size:1.35rem;font-weight:800;color:{cor};">{rot}</div>'
        f'<div style="font-size:0.9rem;color:{COR_MUT};margin-bottom:9px;">{html.escape(sub)}</div>'
        f'<ul style="margin:0;padding-left:18px;font-size:0.92rem;line-height:1.55;color:#132244;">{itens}</ul></div>',
        unsafe_allow_html=True)
    st.caption("O fiscal chega na Selic por três canais que o Copom cita nas atas: expectativas de inflação, câmbio "
               "e prêmio de risco na curva. O veredito soma esforço fiscal, revisão do Focus da dívida, expectativa "
               "de IPCA, prêmio doméstico na curva e inflação implícita. Não é recomendação.")

    ano = date.today().year
    fo = f.get("focus") or {}
    fx = lambda a, k: (fo.get(str(a)) or {}).get(k)

    # ---- 1. o fiscal
    st.markdown('<div class="ciano-label" style="margin-top:14px;">1 · O fiscal: números e expectativas</div>',
                unsafe_allow_html=True)
    c1, c2, c3, c4 = st.columns(4)
    pr, ju, dv = f.get("primario_12m") or {}, f.get("juros_12m") or {}, f.get("divida") or {}
    _metrica_fiscal(c1, "Primário 12 meses", f"{_pt(pr['valor'], 2, True)}% PIB" if pr else "—",
                    sub=f"até {pr.get('data', '')}", ajuda="Setor público consolidado (BC, SGS 5793). + = superávit.")
    _metrica_fiscal(c2, "Juros 12 meses", f"{_pt(ju['valor'], 1)}% PIB" if ju else "—",
                    sub=f"nominal {_pt(f['nominal_12m']['valor'], 1)}% PIB" if f.get("nominal_12m") else "",
                    ajuda="Juros nominais = déficit nominal (SGS 5727) − déficit primário (SGS 5793).")
    _metrica_fiscal(c3, "Dívida bruta", f"{_pt(dv['valor'], 1)}% PIB" if dv else "—",
                    sub=f"{_pt(dv['var_12m'], 1, True)} p.p. em 12 meses" if dv.get("var_12m") is not None else "",
                    ajuda="Dívida bruta do governo geral (BC, SGS 13762).")
    pe = f.get("primario_estabilizador")
    _metrica_fiscal(c4, "Primário que estabiliza a dívida", f"{_pt(pe, 1)}% PIB" if pe is not None else "—",
                    e.get("esforco"),
                    f"Focus {ano + 1}: {_pt(fx(ano + 1, 'primario'), 1, True)}%" if fx(ano + 1, "primario") is not None else "",
                    ajuda="d·(i − n)/(1 + n): dívida de hoje, taxa implícita = juros ÷ dívida, n = PIB e IPCA do "
                          "Focus para o ano que vem. A diferença para o primário esperado é o esforço que falta.")
    linhas = []
    for a in (ano, ano + 1, ano + 2):
        p, p4, dd, d4 = fx(a, "primario"), fx(a, "primario_4s"), fx(a, "divida"), fx(a, "divida_4s")
        linhas.append({"Ano": str(a),
                       "Primário esperado (% PIB)": None if p is None else round(p, 2),
                       "Revisão 4 sem. (p.p.)": None if p is None or p4 is None else round(p - p4, 2),
                       "Dívida bruta esperada (% PIB)": None if dd is None else round(dd, 1),
                       "Revisão 4 sem. (p.p.) ": None if dd is None or d4 is None else round(dd - d4, 2)})
    st.dataframe(pd.DataFrame(linhas), hide_index=True, use_container_width=True)
    st.caption(f"Focus de {f.get('focus_data', '—')}. Revisão para cima da dívida "
               f"{_chip_fiscal(e.get('rev_divida'))}", unsafe_allow_html=True)
    if dv.get("serie"):
        with st.expander("📈 Trajetória da dívida bruta e do primário"):
            _grafico_trajetoria(dv["serie"], "Dívida bruta (% PIB)")
            _grafico_trajetoria(pr.get("serie") or [], "Primário 12m (% PIB)")

    # ---- 2. canais do Copom
    st.markdown('<div class="ciano-label" style="margin-top:14px;">2 · Como chega no Copom</div>',
                unsafe_allow_html=True)
    c1, c2, c3, c4 = st.columns(4)
    _metrica_fiscal(c1, f"IPCA esperado {ano + 2}", f"{_pt(c['ipca_t2'], 2)}%" if c.get("ipca_t2") is not None else "—",
                    e.get("expectativa"),
                    f"{ano + 1}: {_pt(c['ipca_t1'], 2)}%" if c.get("ipca_t1") is not None else "",
                    ajuda="Mediana do Focus. Meta contínua de 3%. Expectativa longa desancorada é o canal "
                          "mais direto do fiscal para a Selic.")
    hz = c.get("ipca_horizonte")
    _metrica_fiscal(c2, "IPCA no horizonte relevante", f"{_pt(hz, 2)}%" if hz is not None else "—",
                    sub="18 meses à frente",
                    ajuda=f"IPCA de 12 meses terminando ~18 meses à frente, montado com o Focus de {ano + 1} e "
                          f"{ano + 2} (peso {_pt((c.get('horizonte_peso_t2') or 0) * 100, 0)}% em {ano + 2}).")
    tay, acima = lc.get("taylor"), lc.get("acima_da_regra")
    _metrica_fiscal(c3, "Selic pela regra de Taylor", f"{_pt(tay, 2)}%" if tay is not None else "—",
                    sub=f"Selic {_pt(c['selic'], 2)}% ({_pt(acima, 1, True)} p.p.)" if acima is not None else "",
                    ajuda=f"Juro neutro {_pt(neutro, 2)}% + expectativa no horizonte + 0,5 × (expectativa − meta). "
                          "Hiato considerado zero. Selic acima da regra = cautela extra do Copom.")
    jr = lc.get("juro_real_ex_ante")
    _metrica_fiscal(c4, "Juro real ex-ante", f"{_pt(jr, 1)}%" if jr is not None else "—",
                    sub=f"neutro {_pt(neutro, 1)}%",
                    ajuda="Selic ÷ IPCA esperado para os próximos 12 meses (Focus do ano que vem).")
    reun = c.get("reunioes") or []
    if reun:
        sf = c.get("selic_focus") or {}
        st.caption("**Focus: Selic por reunião do Copom** — " + " · ".join(
            f"{r['reuniao']}: {_pt(r['selic'], 2)}%" for r in reun[:6]) +
            (f" · fim de {ano + 1}: {_pt(sf[str(ano + 1)], 2)}%" if sf.get(str(ano + 1)) is not None else ""))
    st.caption("O câmbio é o terceiro canal: o prêmio do dólar sobre o preço justo está na aba Macro (O fiscal também "
               "está no preço) e na aba Câmbio.")

    # ---- 3. curva
    st.markdown('<div class="ciano-label" style="margin-top:14px;">3 · A curva: o que o mercado precifica</div>',
                unsafe_allow_html=True)
    hj, mm = cv.get("hoje") or {}, cv.get("mes_antes") or {}
    def taxa(k):
        v, v0 = hj.get(k), mm.get(k)
        return ("—", "") if v is None else (f"{_pt(v, 2)}%", f"{_pt((v - v0) * 100, 0, True)} bps no mês" if v0 is not None else "")
    c1, c2, c3, c4 = st.columns(4)
    for col, k, nome in ((c1, "pre_2", "Prefixado 2 anos"), (c2, "pre_5", "Prefixado 5 anos"),
                         (c3, "real_5", "NTN-B 5 anos"), (c4, "real_10", "NTN-B 10 anos")):
        v, s = taxa(k)
        _metrica_fiscal(col, nome, v, sub=s, ajuda="Taxa do Tesouro Direto interpolada no prazo (compra, manhã). "
                                                   "Tem um pequeno spread de varejo sobre o mercado de DI.")
    c1, c2, c3 = st.columns(3)
    imp = cv.get("implicita_5a")
    _metrica_fiscal(c1, "Inflação implícita 5 anos", f"{_pt(imp, 2)}%" if imp is not None else "—", e.get("implicita"),
                    f"{_pt(cv['implicita_5a_var'] * 100, 0, True)} bps no mês" if cv.get("implicita_5a_var") is not None else "",
                    ajuda="Fisher entre o prefixado e a NTN-B de 5 anos. Inclui prêmio de risco de inflação.")
    inc = cv.get("inclinacao_2_5")
    _metrica_fiscal(c2, "Inclinação 2 → 5 anos", f"{_pt(inc * 100, 0, True)} bps" if inc is not None else "—",
                    ajuda="Prefixado 5 anos − 2 anos. Positiva e subindo = mercado cobrando prazo/risco.")
    dec = cv.get("decomposicao") or {}
    _metrica_fiscal(c3, "Prêmio doméstico no juro de 5 anos",
                    f"{_pt(dec['domestico'] * 100, 0, True)} bps" if dec else "—", e.get("premio"),
                    (f"{dec.get('pregoes', '')} pregões até {dec.get('ate', '')}; últimos 20: "
                     f"{_pt(sum(list((dec.get('diario') or {}).values())[-20:]) * 100, 0, True)} bps") if dec else "",
                    ajuda="Variação do prefixado de 5 anos que os Treasuries de 10 anos e o dólar global (DXY) não "
                          "explicam, por regressão diária no ano anterior. É onde a notícia fiscal aparece primeiro.")
    if dec:
        g1, g2 = st.columns([1, 1.4])
        with g1:
            barras = pd.DataFrame({"Fonte": ["Treasuries", "Dólar global", "Doméstico", "Total"],
                                   "bps": [dec["mundo"] * 100, dec["dolar"] * 100, dec["domestico"] * 100,
                                           dec["total"] * 100]})
            st.altair_chart(
                alt.Chart(barras).mark_bar().encode(
                    y=alt.Y("Fonte:N", sort=None, title=None),
                    x=alt.X("bps:Q", title=f"bps no juro de 5 anos ({dec['de']} a {dec['ate']})"),
                    color=alt.condition("datum.bps > 0", alt.value("#DC2626"), alt.value("#16A34A")),
                    tooltip=["Fonte", alt.Tooltip("bps:Q", format="+.0f")])
                .properties(height=170).configure_view(strokeWidth=0).configure(background="rgba(0,0,0,0)"),
                use_container_width=True)
            st.caption(f"Sensibilidade estimada: {_pt(dec['beta_ust'], 2)} p.p. por p.p. de Treasury. "
                       "O total também inclui a tendência média do período.")
        with g2:
            _grafico_trajetoria(dec.get("serie") or [], "Prêmio doméstico acumulado (p.p.)")
            st.caption("Prêmio doméstico acumulado no período, em p.p.")
    if cv.get("serie"):
        with st.expander("📈 Prefixado e NTN-B de 5 anos, último ano"):
            s = pd.DataFrame(cv["serie"])
            s["dt"] = pd.to_datetime(s["data"], dayfirst=True)
            s = s.melt(id_vars=["dt", "data"], value_vars=["pre_5", "real_5"], var_name="curva", value_name="taxa")
            s["curva"] = s["curva"].map({"pre_5": "Prefixado 5a", "real_5": "NTN-B 5a"})
            st.altair_chart(alt.Chart(s).mark_line().encode(
                x=alt.X("dt:T", title=None), y=alt.Y("taxa:Q", title="% a.a.", scale=alt.Scale(zero=False)),
                color=alt.Color("curva:N", title=None, scale=alt.Scale(range=[COR_ACCENT, COR_GOLD])),
                tooltip=["data", "curva", alt.Tooltip("taxa:Q", format=".2f")]).properties(height=220),
                use_container_width=True)

    # ---- 4. notícias
    ev = d.get("eventos") or []
    if ev:
        st.markdown('<div class="ciano-label" style="margin-top:14px;">4 · Notícias fiscais e a reação da curva</div>',
                    unsafe_allow_html=True)
        st.caption("Manchetes dos últimos 30 dias (Google News). Ao lado, o prêmio doméstico do juro de 5 anos no dia "
                   "da notícia, em bps: o dia inteiro, não só a notícia.")
        tab = pd.DataFrame([{"Data": x.get("data"), "Manchete": x.get("titulo"), "Fonte": x.get("fonte"),
                             "Prêmio doméstico no dia (bps)": None if x.get("premio_dia") is None
                             else round(x["premio_dia"] * 100, 1), "Link": x.get("link")} for x in ev])
        st.dataframe(tab, hide_index=True, use_container_width=True,
                     column_config={"Link": st.column_config.LinkColumn("Link", display_text="abrir")})
    st.caption(f"Fontes: BC (SGS e Focus/Olinda), Tesouro Transparente, Yahoo Finance, Google News. "
               f"Atualizado em {d.get('gerado_em', '—')}; cache de 12h.")


def _bloco_expectativa_lucro() -> None:
    """Índice de revisão do lucro esperado das maiores empresas da B3."""
    import lucro_esperado as le
    from fundamentus_scraper import baixar_tabela_fundamentus

    st.markdown('<div class="ciano-label">📈 Expectativa de lucro (B3)</div>', unsafe_allow_html=True)
    st.caption(
        "Olha para **frente**: os analistas estão **subindo ou cortando** a estimativa de lucro do "
        "**próximo ano** das ações mais líquidas da B3 (Yahoo Finance). O nível importa pouco — o "
        "que informa é a **direção**: índice acima de 100 = elevaram nos últimos 90 dias; abaixo = cortaram."
    )
    c1, c2 = st.columns([1, 2])
    n_cesta = c1.number_input("Tamanho da cesta", value=30, min_value=10, max_value=60, step=5,
                              key="lucro_n", help="As N ações mais líquidas da B3 (proxy do Ibovespa).")
    recarregar = c2.button("Calcular / atualizar expectativa de lucro", key="lucro_run")

    indice = st.session_state.get("indice_lucro")
    if recarregar or indice is None:
        df = baixar_tabela_fundamentus()
        liq = pd.to_numeric(df["liquidez"], errors="coerce")
        cesta = df.assign(_l=liq).nlargest(int(n_cesta), "_l")["ticker"].str.upper().tolist()
        barra = st.progress(0.0, text="Buscando consenso de lucro no Yahoo Finance...")
        indice = le.buscar_indice_revisao(
            [f"{t}.SA" for t in cesta],
            usar_cache=not recarregar,
            progresso=lambda i, n: barra.progress(i / n, text=f"Consenso de lucro... {i}/{n}"),
        )
        barra.empty()
        st.session_state.indice_lucro = indice

    if not indice or indice.get("valor") is None:
        st.info("Não foi possível montar o índice (sem consenso disponível).")
        return

    valor = indice["valor"]
    variacao = valor - 100
    breadth = indice.get("pct_revisao_positiva")
    # A: acumula um ponto por dia para a série longa crescer ao vivo
    historico = le.registrar_historico(valor)

    m1, m2 = st.columns(2)
    m1.metric("Índice de revisão (90d)", f"{valor:.1f}", delta=f"{variacao:+.1f}% em 90 dias",
              help="Mediana da estimativa de lucro da cesta, base 100 = 90 dias atrás.")
    m2.metric("Revisões positivas", f"{breadth:.0f}% da cesta" if breadth is not None else "—",
              help="Amplitude: quantas empresas tiveram o lucro esperado elevado. "
                   "Acima de 50% = revisões predominantemente positivas.")

    if variacao > 0.5:
        st.success(f"✅ **Expectativas subindo** — analistas elevaram o lucro esperado da B3 em "
                   f"{variacao:.1f}% nos últimos 90 dias ({indice['n_empresas']} empresas).")
    elif variacao < -0.5:
        st.warning(f"⚠️ **Expectativas caindo** — analistas cortaram o lucro esperado da B3 em "
                   f"{abs(variacao):.1f}% nos últimos 90 dias ({indice['n_empresas']} empresas).")
    else:
        st.info(f"➖ **Expectativas em platô** — sem revisão relevante em 90 dias "
                f"({indice['n_empresas']} empresas). O autor do relatório chama a atenção para "
                "platôs: costumam preceder viradas.")

    aba_90d, aba_acum = st.tabs(["📈 Trajetória 90 dias", "🗓️ Histórico acumulado"])
    with aba_90d:
        _grafico_trajetoria(indice.get("serie") or [], "Índice (base 100)")
    with aba_acum:
        if len(historico) >= 2:
            _grafico_trajetoria(
                [{"data": p["data"], "valor": p["valor"]} for p in historico],
                "Índice (base 100)")
            st.caption(
                f"{len(historico)} dias registrados. Esta série **cresce ao vivo**: cada vez que "
                "você atualiza, um ponto do dia é guardado — em semanas vira uma trajetória longa "
                "das revisões (o de 90 dias vem do Yahoo e é sempre curto)."
            )
        else:
            st.info(
                "🌱 O histórico acumulado começa hoje. Cada atualização deste indicador guarda "
                "um ponto do dia; volte nos próximos dias/semanas para ver a trajetória longa se "
                "formar. (A janela de 90 dias, ao lado, já funciona desde agora.)"
            )

    _bloco_surpresa_lucro(int(n_cesta))


def _bloco_surpresa_lucro(n_cesta: int) -> None:
    """Índice de surpresa de resultados (estimado × reportado) — histórico longo."""
    import surpresa_lucro as sl
    from fundamentus_scraper import baixar_tabela_fundamentus

    st.markdown('<div class="ciano-label">🎯 Surpresa de resultados (B3)</div>', unsafe_allow_html=True)
    st.caption(
        "Olha para **trás**: no balanço que já saiu, as empresas **bateram ou frustraram** o consenso? "
        "Mediana da surpresa (%) da cesta por trimestre, com ~2 anos de histórico (Yahoo Finance)."
    )
    st.caption(
        "ℹ️ **Futuro × passado:** este bloco (surpresa) é o **passado**; a revisão acima é o **futuro**. "
        "Podem divergir — bater uma estimativa que os analistas já cortaram é fácil. Surpresa positiva "
        "**com** revisão caindo é sinal de cautela, não de força."
    )
    if st.button("Calcular / atualizar surpresa de resultados", key="surpresa_run"):
        df = baixar_tabela_fundamentus()
        liq = pd.to_numeric(df["liquidez"], errors="coerce")
        cesta = df.assign(_l=liq).nlargest(n_cesta, "_l")["ticker"].str.upper().tolist()
        barra = st.progress(0.0, text="Buscando resultados no Yahoo Finance...")
        st.session_state.indice_surpresa = sl.buscar_indice_surpresa(
            [f"{t}.SA" for t in cesta], usar_cache=False,  # "atualizar" força recálculo
            progresso=lambda i, n: barra.progress(i / n, text=f"Resultados... {i}/{n}"),
        )
        barra.empty()

    ind = st.session_state.get("indice_surpresa")
    if not ind:
        st.info("Clique em **Calcular** para montar o índice de surpresa (histórico de ~2 anos).")
        return
    if ind.get("valor") is None:
        st.info("Sem dados de surpresa disponíveis para a cesta.")
        return

    v = ind["valor"]
    bateram = ind.get("pct_bateram")
    s1, s2 = st.columns(2)
    s1.metric("Surpresa mediana (últ. tri)", f"{v:+.1f}%",
              help="Mediana de (EPS reportado − estimado) / estimado no trimestre mais recente.")
    s2.metric("Empresas que bateram", f"{bateram:.0f}% da cesta" if bateram is not None else "—",
              help="Quantas superaram o consenso no último trimestre.")
    if v > 1:
        st.success(f"✅ A B3 **superou** o consenso no último balanço (mediana +{v:.1f}%).")
    elif v < -1:
        st.warning(f"⚠️ A B3 **frustrou** o consenso no último balanço (mediana {v:.1f}%).")
    else:
        st.info("➖ Resultados **em linha** com o consenso no último balanço.")

    aba_gap, aba_surp = st.tabs(["📉 Estimado × Realizado", "📊 Surpresa (%)"])
    with aba_gap:
        est_real = ind.get("serie_est_real") or []
        if len(est_real) >= 2:
            _grafico_estimado_realizado(est_real)
            st.caption(
                "LPA **médio** da cesta por trimestre. Onde a linha **Realizado** fica acima "
                "da **Estimado**, a B3 bateu o consenso; abaixo, frustrou. A distância entre "
                "elas é a surpresa. (O nível oscila com quais empresas reportaram — o que "
                "importa é o **gap** entre as duas.)"
            )
        else:
            st.caption("Sem dados suficientes para as duas linhas.")
    with aba_surp:
        _grafico_trajetoria(ind.get("serie") or [], "Surpresa (%)", sufixo="%")


def _render_estimado_realizado_empresa(ticker: str, eua: bool) -> None:
    """Gráfico estimado × realizado da empresa individual (consenso de analistas)."""
    yahoo = ticker if eua else f"{ticker}.SA"
    chave = f"earn_{yahoo}"
    if chave not in st.session_state:
        import surpresa_lucro as sl
        try:
            with st.spinner("Buscando estimativas de analistas no Yahoo Finance..."):
                st.session_state[chave] = sl.serie_empresa(yahoo)
        except Exception:  # noqa: BLE001
            st.session_state[chave] = []

    serie = st.session_state[chave]
    st.markdown(
        '<div class="ciano-label">Estimado × Realizado (consenso de analistas)</div>',
        unsafe_allow_html=True,
    )
    if len(serie) < 2:
        st.caption("Sem histórico de estimativas de analistas para este ticker no Yahoo Finance.")
        return
    _grafico_estimado_realizado(serie)
    st.caption(
        "Lucro por ação **estimado** pelos analistas × **reportado**, por trimestre "
        "(Yahoo Finance). Onde o realizado fica acima do estimado, a empresa bateu o consenso; "
        "abaixo, frustrou."
    )


def _grafico_estimado_realizado(serie: list) -> None:
    """Duas linhas no mesmo gráfico: LPA estimado x realizado por trimestre."""
    longo = []
    for p in serie:
        longo.append({"data": p["data"], "linha": "Estimado", "valor": p["estimado"]})
        longo.append({"data": p["data"], "linha": "Realizado", "valor": p["reportado"]})
    dfg = pd.DataFrame(longo)
    ordem = [p["data"] for p in serie]
    chart = (
        alt.Chart(dfg)
        .mark_line(point=True, strokeWidth=2.5)
        .encode(
            x=alt.X("data:N", sort=ordem, title=None,
                    axis=alt.Axis(labelColor=COR_LIGHT, labelAngle=-45)),
            y=alt.Y("valor:Q", title="LPA médio (R$)", scale=alt.Scale(zero=False),
                    axis=alt.Axis(grid=True, gridOpacity=0.15, labelColor=COR_LIGHT)),
            color=alt.Color("linha:N", title=None,
                            scale=alt.Scale(domain=["Estimado", "Realizado"],
                                            range=["#F59E0B", COR_ACCENT]),
                            legend=alt.Legend(orient="top", labelColor="#FFFFFF")),
            tooltip=[alt.Tooltip("data:N", title="Trimestre"),
                     alt.Tooltip("linha:N", title=""),
                     alt.Tooltip("valor:Q", title="LPA médio", format=".2f")],
        )
        .properties(height=260)
        .configure_view(strokeWidth=0)
        .configure(background="rgba(0,0,0,0)")
    )
    st.altair_chart(chart, use_container_width=True)


def _card_noticia(n: dict) -> str:
    """HTML de uma notícia: título linkado, fonte, data e chips de gatilho."""
    chips = "".join(f'<span class="noti-gat">⚡ {_esc_html(g)}</span>' for g in n.get("gatilhos", []))
    meta = " · ".join(x for x in (_esc_html(n.get("fonte", "")), n.get("data", "")) if x)
    hit = " hit" if n.get("gatilhos") else ""
    link = html.escape(n.get("link", ""), quote=True)
    return (f'<div class="noti{hit}">{chips}<br>' if chips else f'<div class="noti{hit}">') + (
        f'<a href="{link}" target="_blank" rel="noopener">{_esc_html(n["titulo"])}</a>'
        f'<span class="noti-meta">{meta}</span></div>'
    )


def _aba_gestoras() -> None:
    import gestoras_cartas
    gestoras_cartas.render()


def _linha_cotacao(l: dict) -> str:
    import resumo_dia as rd
    cor = "#1a8f5a" if l["var_pct"] >= 0 else "#c0392b"
    return (f'<div class="noti"><b>{_esc_html(l["rotulo"])}</b>: '
            f'{_esc_html(rd.fmt_num(l["preco"], l["casas"], l["prefixo"]))} '
            f'<span style="color:{cor};font-weight:600">{rd.fmt_pct(l["var_pct"])}</span>'
            f'<span class="noti-meta">{l["data"]}</span></div>')


def _resumo_dia() -> None:
    import resumo_dia as rd

    padrao = 0 if rd.periodo_sugerido() == "manha" else 1
    per = st.radio("Edição", ["☀️ Manhã (antes das 9h)", "🌆 Fim do dia (após as 18h)"],
                   index=padrao, horizontal=True, key="rd_per")
    manha = per.startswith("☀️")
    st.caption("Fontes públicas e gratuitas (Yahoo Finance e Google News), atualizadas a cada 5 min. "
               "O Ibovespa futuro e a agenda econômica não têm fonte gratuita: a manhã mostra o "
               "último fechamento do Ibovespa e os futuros dos EUA.")

    if st.button("🔄 Atualizar agora", key="rd_atualizar"):
        for f in rd.CACHE_DIR.glob("resumo_*.json"):
            try:
                f.unlink()
            except OSError:
                pass

    if manha:
        with st.spinner("Buscando cotações..."):
            linhas = rd.painel_mercado()
        if not linhas:
            st.warning("Não consegui buscar as cotações agora. Tente de novo em instantes.")
        grupo_atual = None
        for l in linhas:
            if l["grupo"] != grupo_atual:
                grupo_atual = l["grupo"]
                st.markdown(f'<div class="ciano-label">{_esc_html(grupo_atual)}</div>', unsafe_allow_html=True)
            st.markdown(_linha_cotacao(l), unsafe_allow_html=True)
        st.caption("Variação = último preço contra o fechamento anterior. Bitcoin e futuros "
                   "andam também fora do pregão.")
    else:
        with st.spinner("Calculando altas e baixas do Ibovespa (pode levar uns 20 segundos)..."):
            ab = rd.altas_e_baixas()
        if ab.get("erro"):
            st.warning(ab["erro"])
        else:
            ib = ab.get("ibov")
            if ib:
                st.markdown(
                    f'<div class="ciano-label">Ibovespa em {ab["data"]}: '
                    f'{_esc_html(rd.fmt_num(ib["preco"], 0))} pts ({rd.fmt_pct(ib["var_pct"])}) · '
                    f'{ab["sobem"]} ações sobem, {ab["caem"]} caem</div>', unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            for col, titulo, lista in ((c1, "Maiores altas", ab["altas"]), (c2, "Maiores baixas", ab["baixas"])):
                with col:
                    st.markdown(f'<div class="ciano-label">{titulo}</div>', unsafe_allow_html=True)
                    for a in lista:
                        cor = "#1a8f5a" if a["var_pct"] >= 0 else "#c0392b"
                        st.markdown(f'<div class="noti"><b>{_esc_html(a["ticker"])}</b> '
                                    f'<span style="color:{cor};font-weight:600">{rd.fmt_pct(a["var_pct"])}</span></div>',
                                    unsafe_allow_html=True)
        with st.spinner("Cotações dos ativos que não param..."):
            linhas = [l for l in rd.painel_mercado() if l["grupo"] != "Futuros EUA"]
        if linhas:
            st.markdown('<div class="ciano-label">Dólar, petróleo, ouro e outros</div>', unsafe_allow_html=True)
            for l in linhas:
                if l["grupo"] != "Brasil" or "Dólar" in l["rotulo"]:
                    st.markdown(_linha_cotacao(l), unsafe_allow_html=True)

    st.markdown('<div class="ciano-label">Destaques — manchetes das últimas 24h</div>', unsafe_allow_html=True)
    with st.spinner("Buscando manchetes..."):
        itens = rd.destaques("manha" if manha else "fim")
    if not itens:
        st.info("Nenhuma manchete encontrada agora.")
    for n in itens:
        st.markdown(_card_noticia({**n, "gatilhos": []}), unsafe_allow_html=True)
    st.caption("São manchetes de veículos (com link), não um texto escrito aqui. "
               "Resumo editorial do dia é feito sob demanda.")


def _aba_noticias() -> None:
    import noticias as nt
    from teses import carregar_teses

    secao = st.radio("Seção", ["🗞️ Resumo do dia", "🎯 Notícias das teses"],
                     horizontal=True, key="noti_secao")
    if secao.startswith("🗞️"):
        _resumo_dia()
        return

    teses = carregar_teses()
    st.caption(
        "Notícias das empresas com tese (Google News), com as manchetes ligadas aos "
        "**gatilhos** da tese destacadas com ⚡. Fonte pública; cache de 2h."
    )

    # Empresas com gatilho (formato card) primeiro; depois as demais.
    def _rotulo(tk):
        nome = teses[tk].get("nome") or tk
        marca = " 🎯" if teses[tk].get("gatilhos") else ""
        return f"{tk} — {nome}{marca}"

    ordenadas = sorted(teses, key=lambda k: (0 if teses[k].get("gatilhos") else 1, k))

    modo = st.radio("Modo", ["Por empresa", "Radar de gatilhos (todas as teses em card)"],
                    horizontal=True, key="noti_modo")
    dias = st.slider("Últimos N dias", 3, 30, 14, key="noti_dias")

    if modo == "Por empresa":
        tk = st.selectbox("Empresa", ordenadas, format_func=_rotulo, key="noti_emp")
        tese = teses[tk]
        gatilhos = tese.get("gatilhos") or []
        if gatilhos:
            chips = "".join(
                f'<span class="tese-tag gat-chip">{_esc_html(re.split(chr(8212)+"|—|–|-", g, maxsplit=1)[0].strip())}</span>'
                for g in gatilhos
            )
            st.markdown(f'<div class="tese-cab">{chips}</div>', unsafe_allow_html=True)
            st.caption("Gatilhos da tese — notícias que citam esses temas vêm marcadas com ⚡.")

        if st.button("Buscar notícias", type="primary", key="noti_run"):
            nome = tese.get("nome") or tk
            with st.spinner(f"Buscando notícias de {nome}..."):
                # Busca pelo TICKER (ex.: MOVI3): evita o ruído de nomes ambíguos
                # ("Movida", "Vale", "São Martinho") e traz só o que é da empresa.
                itens = nt.buscar_noticias(tk, dias=dias)
                st.session_state.noti = {
                    "itens": nt.marcar_e_ordenar(itens, nt.palavras_chave_gatilhos(tese)),
                    "nome": f"{tk} · {nome}",
                }

        dados = st.session_state.get("noti")
        if dados:
            itens = dados["itens"]
            n_hit = sum(1 for n in itens if n["gatilhos"])
            so_gat = st.checkbox("Só as ligadas aos gatilhos ⚡", value=False, key="noti_sog")
            mostrar = [n for n in itens if n["gatilhos"]] if so_gat else itens
            st.markdown(
                f'<div class="ciano-label">{dados["nome"]} — {len(mostrar)} manchetes'
                + (f" · {n_hit} ⚡ gatilho" if n_hit else "") + "</div>",
                unsafe_allow_html=True,
            )
            if not mostrar:
                st.info("Nenhuma notícia (tente aumentar os dias ou desmarcar o filtro).")
            for n in mostrar:
                st.markdown(_card_noticia(n), unsafe_allow_html=True)
        return

    # --- Radar: varre as teses e mostra só o que bateu gatilho ---
    escopo = st.radio(
        "Varrer", [f"Todas as teses ({len(teses)})", "Só as em card (gatilhos estruturados)"],
        horizontal=True, key="noti_escopo",
    )
    if escopo.startswith("Todas"):
        alvos = [tk for tk in ordenadas if teses[tk].get("gatilhos") or teses[tk].get("pontos_fortes")]
    else:
        alvos = [tk for tk in ordenadas if teses[tk].get("gatilhos")]
    st.caption(
        f"Varre {len(alvos)} empresas e lista só as notícias que citam um catalisador. "
        "As em formato antigo usam os pontos fortes como palavras-chave. "
        "A 1ª varredura é mais lenta (uma busca por empresa); depois fica em cache (2h)."
    )
    if st.button("Rodar radar de gatilhos", type="primary", key="noti_radar"):
        achados = []
        barra = st.progress(0.0, text="Varrendo notícias...")
        for i, tk in enumerate(alvos, 1):
            tese = teses[tk]
            nome = tese.get("nome") or tk
            try:
                itens = nt.buscar_noticias(tk, dias=dias)  # pelo ticker (sem ruído de nome)
                marcadas = nt.marcar_e_ordenar(itens, nt.palavras_chave_gatilhos(tese))
                for n in marcadas:
                    if n["gatilhos"]:
                        achados.append({**n, "empresa": f"{tk} · {nome}"})
            except Exception:  # noqa: BLE001
                pass
            barra.progress(i / len(alvos), text=f"Varrendo... {i}/{len(alvos)}")
        barra.empty()
        achados.sort(key=lambda n: -n.get("ts", 0))
        st.session_state.noti_radar_res = achados

    achados = st.session_state.get("noti_radar_res")
    if achados is not None:
        st.markdown(
            f'<div class="ciano-label">Radar — {len(achados)} manchetes de gatilho '
            f'(últimos {dias} dias)</div>', unsafe_allow_html=True,
        )
        if not achados:
            st.info("Nenhum gatilho no noticiário nesse período.")
        for n in achados:
            st.markdown(f'<div class="tese-sub" style="margin:10px 0 2px">{_esc_html(n["empresa"])}</div>',
                        unsafe_allow_html=True)
            st.markdown(_card_noticia(n), unsafe_allow_html=True)


def _aba_gatilhos() -> None:
    import indices_b3
    from gatilhos import PERIODOS_PADRAO, TOLERANCIA_PADRAO, avaliar_gatilhos

    st.caption(
        "Varre um universo inteiro da B3 e avisa quem está perto da média móvel longa "
        "(padrão: 200 semanas — a MM200 do semanal, referência de fundo de ciclo). "
        "Carteira dos índices via B3 (oficial); preços via Yahoo Finance."
    )
    rotulos = {"Ibovespa (large caps)": "IBOV", "Small Caps (SMLL)": "SMLL",
               "Fundos imobiliários (IFIX)": "IFIX"}
    escolha = st.radio("Universo", list(rotulos), horizontal=True, label_visibility="collapsed")
    idx = rotulos[escolha]
    comp = indices_b3.componentes(idx)
    if comp.get("erro"):
        st.error(comp["erro"])
        return
    if comp.get("aviso"):
        st.warning(f"⚠️ {comp['aviso']}")
    tickers = comp["tickers"]
    st.caption(f"{len(tickers)} ativos no {escolha} — fonte: {comp['fonte']}.")

    c1, c2, c3 = st.columns(3)
    periodos = int(c1.number_input("Média (candles semanais)", value=PERIODOS_PADRAO, min_value=10, step=10))
    tol = c2.number_input("Proximidade que dispara (±%)", value=TOLERANCIA_PADRAO, min_value=0.5, step=0.5)
    so_perto = c3.checkbox("Mostrar só quem está perto", value=True)

    if st.button(f"Varrer {escolha}", type="primary") and tickers:
        with st.spinner(f"Baixando histórico de {len(tickers)} ativos e calculando as médias "
                        "(pode levar 1–3 min)…"):
            res = avaliar_gatilhos(tickers, periodos=periodos, tolerancia_pct=float(tol))
        st.session_state.gatilhos = res
        st.session_state.gatilhos_meta = (escolha, float(tol))

    res = st.session_state.get("gatilhos")
    if res is None or res.empty:
        return
    universo, tol_run = st.session_state.get("gatilhos_meta", (escolha, float(tol)))

    res = res.copy()
    res["distancia_abs"] = pd.to_numeric(res["distancia_pct"], errors="coerce").abs()
    res = res.sort_values("distancia_abs", na_position="last")
    disparados = int((res["alerta"] == "🎯 na média").sum())
    st.markdown(
        f'<div class="ciano-label">{universo} — {disparados} na média (±{tol_run:.0f}%), '
        f'de {len(res)} ativos</div>',
        unsafe_allow_html=True,
    )
    mostra = res[res["alerta"] == "🎯 na média"] if so_perto else res
    if mostra.empty:
        st.info("Ninguém dentro da faixa agora. Desmarque 'Mostrar só quem está perto' para ver a lista toda "
                "ordenada por distância.")
        return
    exibir = mostra.drop(columns=["distancia_abs"]).rename(
        columns={
            "ticker": "Ticker",
            "preco": "Preço (R$)",
            "media": "Média (R$)",
            "distancia_pct": "Distância (%)",
            "alerta": "Gatilho",
        }
    ).set_index("Ticker")
    st.dataframe(exibir, use_container_width=True)


def _fmt_pts(n: float) -> str:
    return f"{n:,.0f}".replace(",", ".")


def _card_ciclo(titulo: str, texto: str, cor: str) -> str:
    return (
        f'<div style="flex:1 1 320px;min-width:280px;background:{COR_CARD};'
        f'border:1px solid {COR_BORDA};border-top:3px solid {cor};border-radius:10px;padding:14px;">'
        f'<div style="font-size:0.85rem;font-weight:700;margin-bottom:6px;">{html.escape(titulo)}</div>'
        f'<div style="font-size:0.8rem;opacity:0.9;line-height:1.5;">{html.escape(texto)}</div></div>'
    )


_EVENTOS_FILE = Path(__file__).resolve().parent / "data" / "eventos_mercado.json"
# categoria -> (rótulo na legenda, cor)
_CAT_EVENTO = {
    "crise": ("Crise", "#DC2626"),
    "juros": ("Juros", "#EA580C"),
    "inflacao": ("Inflação", "#7C3AED"),
    "guerra": ("Guerra / choque", "#334155"),
    "erro": ("Erro econômico", "#CA8A04"),
}


def _wrap_html(texto: str, largura: int = 54) -> str:
    import textwrap
    return "<br>".join(textwrap.wrap(texto, largura))


# janelas de zoom por período (rótulo -> anos para trás a partir de hoje, ou faixa fixa)
_PERIODOS_CICLO = {
    "Tudo": None,
    "10 anos": ("anos", 10),
    "5 anos": ("anos", 5),
    "Pandemia (2020→)": ("faixa", "2020-01-01", None),
    "Crise 2008": ("faixa", "2007-01-01", "2010-12-31"),
}


def _grafico_ciclo_interativo(d: dict, periodo: str = "Tudo"):
    """Ibov interativo com eventos históricos e faixas de alta/baixa. Passe o
    mouse para ver o que aconteceu; clique num ponto para fixar o detalhe.
    Devolve (ok, evento_fixado): ok=False se o Plotly não estiver disponível
    (aí cai no gráfico Altair antigo); evento_fixado é o dict do ponto clicado."""
    try:
        import plotly.graph_objects as go
    except Exception:  # noqa: BLE001
        return False, None
    serie = d.get("serie") or []
    if not serie:
        return False, None
    df = pd.DataFrame(serie)
    df["dt"] = pd.to_datetime(df["data"])
    df = df.sort_values("dt").reset_index(drop=True)
    try:
        eventos = json.loads(_EVENTOS_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        eventos = []

    serie_val = df.set_index("dt")["valor"]
    dmin, dmax = df["dt"].min(), df["dt"].max()
    # eventos válidos (dentro da série), agrupados por direção (verde subiu / vermelho caiu)
    ev_validos, por_dir = [], {"alta": [], "baixa": []}
    for e in eventos:
        try:
            dt = pd.to_datetime(e["data"])
        except Exception:  # noqa: BLE001
            continue
        if dt < dmin or dt > dmax:
            continue
        pos = serie_val.index.get_indexer([dt], method="nearest")[0]
        val = float(serie_val.iloc[pos])
        gidx = len(ev_validos)
        ev_validos.append(e)
        direc = "alta" if e.get("dir") == "alta" else "baixa"
        por_dir[direc].append((dt, val, e.get("titulo", ""), e.get("desc", ""), gidx))

    alto = 1.26  # quanto o marcador sobe acima da linha (offset multiplicativo no eixo log)
    fig = go.Figure()

    # --- faixas de alta (verde) e baixa (vermelho) com aviso de duração/variação ---
    _VERDE, _VERM = "rgba(34,197,94,0.07)", "rgba(239,68,68,0.07)"
    legs = d.get("legs") or []
    for k, lg in enumerate(legs):
        try:
            x0 = pd.to_datetime(lg["de"] + "-01")
            x1 = pd.to_datetime(lg["ate"] + "-01")
        except Exception:  # noqa: BLE001
            continue
        alta = lg.get("tipo") == "alta"
        fig.add_vrect(x0=x0, x1=x1, fillcolor=_VERDE if alta else _VERM,
                      opacity=1, layer="below", line_width=0)
        # rótulo só nas pernas relevantes, DENTRO da faixa (base do gráfico), sem empilhar
        if abs(lg.get("amp", 0)) < 20 or lg.get("meses", 0) < 6:
            continue
        meio = x0 + (x1 - x0) / 2
        cor_txt = "#15803D" if alta else "#B91C1C"
        txt = f"{'+' if lg.get('amp', 0) >= 0 else '−'}{abs(lg.get('amp', 0)):.0f}%<br>{lg.get('meses', 0)}m"
        fig.add_annotation(x=meio, y=0.02, yref="paper", text=txt, showarrow=False,
                           font=dict(size=10, color=cor_txt), align="center",
                           bgcolor="rgba(255,255,255,0.55)", borderpad=1)

    fig.add_trace(go.Scatter(
        x=df["dt"], y=df["valor"], mode="lines", name="Ibovespa",
        line=dict(color="#0FA3B8", width=1.7),
        hovertemplate="%{x|%b/%Y} · Ibov %{y:,.0f}<extra></extra>"))
    # hastes finas ligando cada evento ao ponto na linha (atrás dos marcadores)
    hx, hy = [], []
    for pts in por_dir.values():
        for p in pts:
            hx += [p[0], p[0], None]
            hy += [p[1], p[1] * alto, None]
    if hx:
        fig.add_trace(go.Scatter(x=hx, y=hy, mode="lines", hoverinfo="skip",
                                 line=dict(color="#C7D0DE", width=1), showlegend=False))
    # marcadores: verde = bolsa subiu, vermelho = bolsa caiu
    for direc, rotulo, cor in (("alta", "Bolsa subiu", "#16A34A"),
                               ("baixa", "Bolsa caiu", "#DC2626")):
        pts = por_dir.get(direc, [])
        if not pts:
            continue
        textos = [f"<b style='font-size:13px'>{p[2]}</b><br>"
                  f"<span style='font-size:12px'>{_wrap_html(p[3])}</span>"
                  "<br><span style='font-size:11px;color:#64748B'>clique p/ fixar</span>" for p in pts]
        fig.add_trace(go.Scatter(
            x=[p[0] for p in pts], y=[p[1] * alto for p in pts], mode="markers", name=rotulo,
            marker=dict(size=11, color=cor, line=dict(color="#FFFFFF", width=1.6)),
            customdata=[[t, p[4]] for t, p in zip(textos, pts)],
            hovertemplate="%{customdata[0]}<extra></extra>"))

    # zoom por período
    cfg = _PERIODOS_CICLO.get(periodo)
    if cfg:
        if cfg[0] == "anos":
            x_ini, x_fim = dmax - pd.DateOffset(years=cfg[1]), dmax
        else:
            x_ini = pd.to_datetime(cfg[1])
            x_fim = pd.to_datetime(cfg[2]) if cfg[2] else dmax
        fig.update_xaxes(range=[x_ini, x_fim])
        vis = df[(df["dt"] >= x_ini) & (df["dt"] <= x_fim)]["valor"]
        if len(vis):
            import math
            fig.update_yaxes(range=[math.log10(vis.min() * 0.9), math.log10(vis.max() * 1.35)])

    # eixo de preço à direita (padrão de plataforma), grade horizontal sutil
    fig.update_yaxes(type="log", side="right", showgrid=True, gridcolor="rgba(11,31,42,0.06)",
                     tickfont=dict(color="#64748B", size=11), title=None,
                     tickformat=",.0f", ticksuffix="  ", zeroline=False)
    # linha-guia vertical no hover (crosshair), ticks por ano
    fig.update_xaxes(showgrid=False, tickfont=dict(color="#64748B", size=11), title=None,
                     dtick="M24", tickformat="%Y", ticks="outside", ticklen=4,
                     tickcolor="rgba(11,31,42,0.15)", showspikes=True, spikemode="across",
                     spikethickness=1, spikedash="solid", spikecolor="rgba(11,31,42,0.22)")
    fig.update_layout(
        height=520, margin=dict(l=4, r=52, t=8, b=4),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color="#0B1F2A"),
        legend=dict(orientation="h", yanchor="bottom", y=1.015, x=0, title=None,
                    font=dict(size=12), bgcolor="rgba(0,0,0,0)"),
        hoverlabel=dict(bgcolor="#FFFFFF", bordercolor="#E2E8F2",
                        font=dict(color="#0B1F2A", size=13), align="left"),
        hovermode="closest", dragmode=False)

    evento_fixado = None
    try:
        ev = st.plotly_chart(fig, use_container_width=True, key="ciclo_chart",
                             on_select="rerun", selection_mode="points",
                             config={"displayModeBar": False})
        pts_sel = (ev.get("selection", {}) or {}).get("points", []) if ev else []
        for p in pts_sel:
            cd = p.get("customdata")
            if cd and len(cd) > 1 and 0 <= int(cd[1]) < len(ev_validos):
                evento_fixado = ev_validos[int(cd[1])]
                break
    except TypeError:
        # Streamlit antigo sem on_select: renderiza sem clique-fixar
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    return True, evento_fixado


def _card_evento_fixado(e: dict) -> None:
    rotulo, cor = _CAT_EVENTO.get(e.get("categoria", "crise"), ("Evento", "#334155"))
    data = e.get("data", "")
    ano = data[:4] if data else ""
    st.markdown(
        f'<div style="background:{COR_CARD};border:1px solid {COR_BORDA};'
        f'border-left:4px solid {cor};border-radius:10px;padding:14px 16px;margin:4px 0 2px;">'
        f'<div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">'
        f'<span style="font-size:0.7rem;font-weight:700;letter-spacing:.04em;text-transform:uppercase;'
        f'color:{cor};">{html.escape(rotulo)}</span>'
        f'<span style="font-size:0.72rem;color:#64748B;">{html.escape(ano)}</span></div>'
        f'<div style="font-size:1rem;font-weight:700;margin-bottom:5px;">{html.escape(e.get("titulo", ""))}</div>'
        f'<div style="font-size:0.88rem;line-height:1.55;opacity:0.92;">{html.escape(e.get("desc", ""))}</div>'
        f'</div>', unsafe_allow_html=True)


def _grafico_ciclo(d: dict) -> None:
    serie = d["serie"]
    dfg = pd.DataFrame(serie)
    dfg["ordem"] = range(len(dfg))
    ordem_por_data = {s["data"]: i for i, s in enumerate(serie)}
    piv = [
        {"ordem": ordem_por_data[p["data"]], "valor": p["valor"],
         "tipo": "Topo" if p["tipo"] == "H" else "Fundo", "data": p["data"]}
        for p in d["pivos"] if p["data"] in ordem_por_data
    ]
    eixo_x = alt.X("ordem:Q", title=None, axis=alt.Axis(labels=False, grid=False, ticks=False))
    eixo_y = alt.Y("valor:Q", title=None, scale=alt.Scale(type="log", zero=False),
                   axis=alt.Axis(grid=True, gridOpacity=0.12, labelColor=COR_LIGHT))
    linha = alt.Chart(dfg).mark_line(color=COR_ACCENT, strokeWidth=1.6).encode(
        x=eixo_x, y=eixo_y,
        tooltip=[alt.Tooltip("data:N", title="Data"), alt.Tooltip("valor:Q", title="Ibov", format=",.0f")],
    )
    camadas = linha
    if piv:
        dfp = pd.DataFrame(piv)
        pontos = alt.Chart(dfp).mark_point(size=60, filled=True).encode(
            x="ordem:Q", y=eixo_y,
            color=alt.Color("tipo:N",
                            scale=alt.Scale(domain=["Topo", "Fundo"], range=["#EF4444", "#22C55E"]),
                            legend=alt.Legend(title=None, orient="top")),
            tooltip=[alt.Tooltip("data:N", title="Data"), alt.Tooltip("tipo:N", title="Pivô"),
                     alt.Tooltip("valor:Q", title="Ibov", format=",.0f")],
        )
        camadas = linha + pontos
    chart = camadas.properties(height=320).configure_view(strokeWidth=0).configure(background="rgba(0,0,0,0)")
    st.altair_chart(chart, use_container_width=True)


_BANDA_COR = {"forte": "#16A34A", "neutro": "#D97706", "fraco": "#DC2626"}


def _rotulo_faixa(pct: float, baixo: str, medio: str, alto: str) -> str:
    if pct is None or pd.isna(pct):
        return medio
    return baixo if pct < 34 else alto if pct > 66 else medio


def _bloco_preditor(p: dict = None) -> None:
    """Termômetro de continuidade + distribuição condicional (preditor.py)."""
    if p is None:
        try:
            import preditor
            with st.spinner("Lendo a assimetria do ciclo…"):
                p = preditor.prever()
        except Exception as e:  # noqa: BLE001
            p = {"erro": str(e)}
    if p.get("erro"):
        st.caption(f"Leitura preditiva indisponível agora: {p['erro']}")
        return

    est = p["estado"]
    comp = p.get("componentes", {})
    dist = p.get("distribuicao") or {}
    cor = _BANDA_COR.get(p["banda"], "#64748B")
    score = float(p["score"])
    pos = min(max(score, 2), 98)

    fase_rot = {"cortando": "Selic cortando", "parada": "Selic parada",
                "subindo": "Selic subindo"}.get(est.get("ciclo_selic"), "Selic —")
    risco_rot = _rotulo_faixa(comp.get("risco"), "Risco-país baixo", "Risco-país médio",
                              "Risco-país alto")
    estic_rot = _rotulo_faixa(est.get("esticamento_pct"), "Bolsa comprimida", "Esticamento neutro",
                              "Bolsa esticada")
    ntnb_rot = _rotulo_faixa(comp.get("ntnb"), "Juro real longo baixo", "Juro real longo médio",
                             "Juro real longo alto")

    def _chip(txt):
        return (f'<span style="display:inline-block;background:#F1F5F9;border:1px solid #E2E8F2;'
                f'border-radius:999px;padding:3px 11px;font-size:0.74rem;color:#334155;'
                f'font-weight:600;margin:0 6px 6px 0;">{html.escape(txt)}</span>')

    termometro = (
        f'<div style="position:relative;height:12px;border-radius:999px;margin:8px 0 4px;'
        f'background:linear-gradient(90deg,#DC2626 0%,#E8A33D 45%,#16A34A 72%,#16A34A 100%);'
        f'box-shadow:inset 0 0 0 1px rgba(11,31,42,.06);"></div>'
        f'<div style="position:relative;height:0;">'
        f'<div style="position:absolute;left:{pos:.1f}%;top:-20px;transform:translateX(-50%);'
        f'color:{cor};font-size:0.8rem;">▾</div></div>'
        f'<div style="display:flex;justify-content:space-between;font-size:0.64rem;color:#94A3B8;'
        f'margin-top:2px;"><span>0 · colchão fino</span><span>continuidade · 100</span></div>'
    )

    st.markdown(
        f'<div style="background:{COR_CARD};border:1px solid {COR_BORDA};'
        f'border-top:4px solid {cor};border-radius:12px;padding:16px 20px 14px;margin:2px 0 10px;'
        f'box-shadow:0 1px 3px rgba(19,34,74,.06);">'
        f'<div style="display:flex;align-items:baseline;justify-content:space-between;gap:10px;">'
        f'<span style="font-size:0.68rem;letter-spacing:.11em;text-transform:uppercase;color:#64748B;'
        f'font-weight:700;">Score de continuidade</span>'
        f'<span style="font-size:1.7rem;font-weight:800;color:{cor};line-height:1;">'
        f'{score:.0f}<span style="font-size:0.9rem;color:#94A3B8;font-weight:600;">/100</span></span></div>'
        f'<div style="font-size:0.9rem;color:{COR_MUT};margin:1px 0 6px;">{html.escape(p["banda_texto"])}</div>'
        f'{termometro}'
        f'<div style="margin-top:12px;">{_chip(fase_rot)}{_chip(risco_rot)}{_chip(ntnb_rot)}{_chip(estic_rot)}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    # Cartão da distribuição condicional — com o N bem à mostra.
    if dist.get("n_meses"):
        gp = dist.get("ganho_perda")
        gp_txt = f' · ganho/perda {_n2(gp)}' if gp is not None else ""
        st.markdown(
            f'<div style="background:#F8FAFC;border:1px solid {COR_BORDA};border-radius:12px;'
            f'padding:13px 18px;margin:0 0 10px;">'
            f'<div style="font-size:0.68rem;letter-spacing:.06em;text-transform:uppercase;color:#64748B;'
            f'font-weight:700;margin-bottom:4px;">O que veio depois, em meses parecidos</div>'
            f'<div style="font-size:0.93rem;color:#132244;line-height:1.55;">'
            f'Em <b>{dist["n_meses"]} meses</b> históricos parecidos com hoje '
            f'(<b>{dist["n_episodios"]} episódios</b> distintos), o Ibovespa rendeu mediana '
            f'<b style="color:{cor};">{dist["mediana"]:+.0f}%</b> nos 12 meses seguintes — '
            f'positivo em <b>{dist["pct_positivo"]:.0f}%</b> deles{gp_txt}.<br>'
            f'<span style="color:#64748B;">Faixa típica {dist["p25"]:+.0f}% a {dist["p75"]:+.0f}% · '
            f'pior caso {dist["pior"]:+.0f}% · melhor {dist["melhor"]:+.0f}%.</span></div></div>',
            unsafe_allow_html=True,
        )

    # Banda de exposição — forma refinada (redução parcial + trava do macro).
    be = p.get("banda_exposicao") or {}
    if be.get("z") is not None:
        _TIT = {"comprimida": "Zona de retomada", "neutra": "Exposição neutra",
                "esticada": "Zona de atenção", "muito esticada": "Zona de atenção forte"}
        if be.get("ativa"):
            czona = "#DC2626" if be["zona"] == "muito esticada" else "#D97706"
        elif be["zona"] == "comprimida":
            czona = "#16A34A"
        else:
            czona = "#64748B"
        titulo_z = _TIT.get(be["zona"], "—")
        teto, media, ibv = be.get("teto_pts"), be.get("media_pts"), be.get("ibov_pts")
        if be["zona"] in ("esticada", "muito esticada"):
            niveis = (f'Voltar a comprar na volta à média: ~{media:,.0f} pts.'.replace(",", ".")
                      if media else "")
        else:
            niveis = ("Teto de atenção (z=1,5): ~" + f"{teto:,.0f}".replace(",", ".") + " pts · tendência: ~"
                      + f"{media:,.0f}".replace(",", ".") + " pts.") if (teto and media) else ""
        st.markdown(
            f'<div style="background:#F8FAFC;border:1px solid {COR_BORDA};border-left:4px solid {czona};'
            f'border-radius:12px;padding:13px 18px;margin:0 0 10px;">'
            f'<div style="display:flex;align-items:baseline;justify-content:space-between;gap:10px;">'
            f'<span style="font-size:0.68rem;letter-spacing:.06em;text-transform:uppercase;color:#64748B;'
            f'font-weight:700;">Banda de exposição · {html.escape(titulo_z)}</span>'
            f'<span style="font-size:0.9rem;font-weight:800;color:{czona};">z {_n2(be["z"], True)}</span></div>'
            f'<div style="font-size:0.92rem;color:#132244;line-height:1.5;margin-top:3px;">{html.escape(be.get("nota",""))}</div>'
            + (f'<div style="font-size:0.8rem;color:#475569;margin-top:4px;">{niveis}</div>' if niveis else "")
            + f'<div style="font-size:0.78rem;color:#64748B;margin-top:5px;">'
            f'Histórico desde 1999: a banda ficou acima de comprar e segurar o Ibov, mas perto do CDI, e não '
            f'evitou as quedas de 2008 e 2020 (vieram de mercado não esticado). O ganho vem do carrego do CDI '
            f'e some com juro baixo. Veja os números no laboratório abaixo. Gira: considere IR e custos. '
            f'Sinal de apoio, nunca ordem.</div></div>',
            unsafe_allow_html=True,
        )

    if p.get("exaustao"):
        st.markdown(
            f'<div style="background:#FEF2F2;border:1px solid #FCA5A5;border-left:4px solid #DC2626;'
            f'border-radius:10px;padding:11px 16px;margin:0 0 10px;font-size:0.9rem;color:#7F1D1D;">'
            f'⚠️ <b>Alerta de exaustão</b> — bolsa esticada e macro apertando ao mesmo tempo. '
            f'Historicamente a assimetria piora nesses pontos. É um aviso de <b>risco</b>, não um sinal de venda.'
            f'</div>', unsafe_allow_html=True,
        )

    st.caption(
        f"Leitura probabilística a partir de ciclo da Selic, risco-país, carry e esticamento "
        f"(base mensal desde 1994). Não é recomendação. Amostras com janelas de 12m se "
        f"sobrepõem — por isso mostramos o nº de episódios. Fonte: {p.get('fonte', '—')}."
    )


_LAB_MODOS = {"Reduzir 25%": "25", "Reduzir 50%": "50", "Reduzir 75%": "75",
              "Reduzir 100% (tudo)": "100", "Deixar só o lucro": "lucro"}
_LAB_TRAVAS = {"Nenhuma": "nenhuma", "Score forte (≥ 68)": "score",
               "Selic cortando": "selic"}
_LAB_CAMADAS = ["Ibovespa", "Nível para voltar a comprar", "Teto para reduzir",
                "Níveis de desconto (z −1,0 e −1,5)", "Sinais da simulação", "Score (painel abaixo)"]
_LAB_CAMADAS_PADRAO = ["Ibovespa", "Nível para voltar a comprar", "Teto para reduzir", "Sinais da simulação"]
_LAB_PERIODOS = {"Tudo": None, "20 anos": 240, "10 anos": 120, "5 anos": 60}


def _lab_restaurar() -> None:
    st.session_state["lab_alivio"] = 1.5
    st.session_state["lab_recompra"] = 0.0
    st.session_state["lab_modo"] = "Reduzir 50%"
    st.session_state["lab_trava"] = "Nenhuma"
    st.session_state["lab_maxmeses"] = 0
    st.session_state["lab_queda"] = 0
    st.session_state["lab_camadas"] = list(_LAB_CAMADAS_PADRAO)


def _laboratorio_banda(p: dict) -> None:
    """Gráfico interativo: liga/desliga camadas e mexe nos parâmetros da banda."""
    import math

    import preditor

    st.markdown('<div class="ciano-label" style="margin-top:18px;">Laboratório da banda de exposição</div>',
                unsafe_allow_html=True)
    lab = p.get("lab")
    if not isinstance(lab, dict) or lab.get("erro") or not lab.get("datas"):
        st.caption("Laboratório indisponível agora.")
        return
    try:
        import plotly.graph_objects as go
    except Exception:  # noqa: BLE001
        st.caption("Gráfico indisponível (Plotly ausente).")
        return

    st.caption(
        "Aqui você liga e desliga as camadas e muda os parâmetros para ver o que cada regra diz. "
        "Atenção: ajustar até o resultado ficar bonito é overfitting. Este quadro serve para "
        "entender, não para escolher a configuração campeã — por isso o padrão congelado fica sempre ao lado. "
        "A simulação vai de 1999 (câmbio flutuante) até hoje; 1994–98 só servem para calcular o z e o score."
    )
    c1, c2 = st.columns(2)
    alivio = c1.slider("Reduzir quando o Ibov passa de z =", 0.5, 3.0, 1.5, 0.1, key="lab_alivio",
                       help="z = quantos desvios o Ibov está acima da própria tendência de 24 meses. "
                            "Mais alto = reduz só em esticamentos mais extremos (mais agressivo para cima).")
    recompra = c2.slider("Voltar a comprar quando z cair a =", -1.0, 1.0, 0.0, 0.1, key="lab_recompra",
                         help="0 = só volta quando o Ibov cai até a tendência. Comprar no teto seria comprar caro.")
    c3, c4 = st.columns(2)
    modo_rot = c3.selectbox("Quanto reduzir", list(_LAB_MODOS), index=1, key="lab_modo")
    trava_rot = c4.selectbox("Trava: não reduz quando…", list(_LAB_TRAVAS), index=0, key="lab_trava")
    c8, c9 = st.columns(2)
    max_meses = c8.slider("Voltar a comprar também após N meses fora (0 = desligado)", 0, 36, 0, 3, key="lab_maxmeses",
                          help="Evita ficar de fora para sempre quando a média sobe mais rápido que o preço "
                               "(em 2016 foram 26 meses fora).")
    queda = c9.slider("…ou se o Ibov cair X% abaixo do preço de venda (0 = desligado)", 0, 30, 0, 5,
                      key="lab_queda", help="Volta a comprar mais barato do que vendeu. Se o preço nunca cai, não dispara.")
    c5, c6, c7 = st.columns([3, 1.3, 1.1])
    camadas = c5.multiselect("Camadas no gráfico", _LAB_CAMADAS, default=_LAB_CAMADAS_PADRAO,
                             key="lab_camadas")
    periodo = c6.selectbox("Período", list(_LAB_PERIODOS), index=2, key="lab_periodo")
    c7.markdown("<div style='height:1.7rem'></div>", unsafe_allow_html=True)
    c7.button("Restaurar padrão", on_click=_lab_restaurar, key="lab_reset")

    modo, trava = _LAB_MODOS[modo_rot], _LAB_TRAVAS[trava_rot]
    inicio = preditor.LAB_INICIO_TRAVA if trava == "score" else None
    cfg = {"alivio": float(alivio), "recompra": float(recompra), "modo": modo, "trava": trava,
           "max_meses": int(max_meses), "queda_venda": float(queda)}
    bt = preditor.backtest_banda(lab, inicio=inicio, **cfg)
    bp = preditor.backtest_banda(lab, inicio=inicio, **preditor.LAB_PADRAO)
    testadas = st.session_state.setdefault("lab_testadas", set())
    testadas.add((round(float(alivio), 1), round(float(recompra), 1), modo, trava, int(max_meses), int(queda)))

    # ---------------- gráfico ----------------
    datas = lab["datas"]
    n = len(datas)
    k = _LAB_PERIODOS[periodo]
    i0 = 0 if k is None else max(0, n - k)
    xs = datas[i0:]

    def nivel(zk):
        return [None if (lm is None or s is None) else math.exp(lm + zk * s)
                for lm, s in zip(lab["ln_media"][i0:], lab["sest"][i0:])]

    def fz(v):
        return f"{v:.1f}".replace(".", ",")

    fig = go.Figure()
    if "Teto para reduzir" in camadas:
        fig.add_trace(go.Scatter(x=xs, y=nivel(alivio), name="Teto para reduzir (z=" + fz(alivio) + ")",
                                 mode="lines", line=dict(color="#EA8A3C", width=1.5, dash="dash"),
                                 hovertemplate="Teto: %{y:,.0f}<extra></extra>"))
    if "Nível para voltar a comprar" in camadas:
        fig.add_trace(go.Scatter(x=xs, y=nivel(recompra), name="Voltar a comprar (z=" + fz(recompra) + ")",
                                 mode="lines", line=dict(color="#94A3B8", width=1.5, dash="dash"),
                                 fill="tonexty" if "Teto para reduzir" in camadas else "none",
                                 fillcolor="rgba(234,138,60,0.08)",
                                 hovertemplate="Voltar a comprar: %{y:,.0f}<extra></extra>"))
    if "Níveis de desconto (z −1,0 e −1,5)" in camadas:
        for zk, nome, cor in ((-1.0, "Desconto forte (z −1,0)", "#5DB37E"),
                              (-1.5, "Desconto profundo (z −1,5)", "#16A34A")):
            fig.add_trace(go.Scatter(x=xs, y=nivel(zk), name=nome, mode="lines",
                                     line=dict(color=cor, width=1.3, dash="dot"),
                                     hovertemplate=nome + ": %{y:,.0f}<extra></extra>"))
    if "Ibovespa" in camadas:
        fig.add_trace(go.Scatter(x=xs, y=lab["ibov"][i0:], name="Ibovespa", mode="lines",
                                 line=dict(color="#2a78d6", width=2.4),
                                 hovertemplate="Ibov: %{y:,.0f} pts<extra></extra>"))
    if "Sinais da simulação" in camadas and not bt.get("erro"):
        ib_por_data = dict(zip(datas, lab["ibov"]))
        for tipo, cor, simb, nome in (("venda", "#DC2626", "triangle-down", "Reduziu"),
                                      ("recompra", "#16A34A", "triangle-up", "Voltou a comprar")):
            pts = [s for s in bt["sinais"] if s["tipo"] == tipo and s["data"] >= xs[0]]
            if pts:
                fig.add_trace(go.Scatter(
                    x=[s["data"] for s in pts], y=[ib_por_data.get(s["data"]) for s in pts],
                    mode="markers", name=nome,
                    marker=dict(color=cor, size=11, symbol=simb, line=dict(color="#fff", width=1)),
                    hovertemplate=nome + ": %{x}<extra></extra>"))
    if fig.data:
        fig.update_layout(height=400, margin=dict(l=8, r=8, t=10, b=8), hovermode="x unified",
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                          legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, font=dict(size=11)))
        fig.update_yaxes(type="log", showgrid=True, gridcolor="rgba(148,163,184,0.18)",
                         tickformat=",.0f", title=None)
        fig.update_xaxes(showgrid=False, title=None)
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    else:
        st.info("Escolha ao menos uma camada para desenhar o gráfico.")

    if "Score (painel abaixo)" in camadas:
        sc = lab["score"][i0:]
        if any(v is not None for v in sc):
            f2 = go.Figure()
            f2.add_trace(go.Scatter(x=xs, y=sc, name="Score", mode="lines", connectgaps=False,
                                    line=dict(color="#0B1F2A", width=2),
                                    hovertemplate="Score: %{y:.0f}<extra></extra>"))
            f2.add_hline(y=68, line=dict(color="#16A34A", width=1, dash="dot"),
                         annotation_text="forte (68)", annotation_position="top left")
            f2.add_hline(y=45, line=dict(color="#D97706", width=1, dash="dot"),
                         annotation_text="neutro (45)", annotation_position="bottom left")
            f2.update_layout(height=200, margin=dict(l=8, r=8, t=10, b=8), showlegend=False,
                             paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
            f2.update_yaxes(range=[0, 100], showgrid=True, gridcolor="rgba(148,163,184,0.18)", title=None)
            f2.update_xaxes(showgrid=False, title=None)
            st.plotly_chart(f2, use_container_width=True, config={"displayModeBar": False})
        else:
            st.caption("Score histórico só existe de 2016 em diante (antes disso falta risco-país/carry).")

    # ---------------- leitura de hoje com os SEUS parâmetros ----------------
    z_now, lm, s_now = lab["z"][-1], lab["ln_media"][-1], lab["sest"][-1]
    ibov_now = lab["ibov"][-1]
    if None not in (z_now, lm, s_now) and ibov_now:
        mil = lambda v: f"{v:,.0f}".replace(",", ".")  # noqa: E731
        teto = math.exp(lm + alivio * s_now)
        rec = math.exp(lm + recompra * s_now)
        if z_now > alivio:
            situ = "o Ibov está ACIMA do seu teto para reduzir"
        elif z_now < recompra:
            situ = "o Ibov está abaixo do seu nível para voltar a comprar"
        else:
            situ = "o Ibov está entre o nível de voltar a comprar e o teto (sem gatilho)"
        st.markdown(
            f'<div style="background:#F8FAFC;border:1px solid {COR_BORDA};border-radius:12px;'
            f'padding:11px 16px;margin:4px 0 8px;font-size:0.9rem;color:#132244;line-height:1.5;">'
            f'<b>Hoje com os seus parâmetros:</b> z {_n2(z_now, True)} — {situ}. '
            f'Reduzir a partir de ~{mil(teto)} pts ({_fmt_pc((teto / ibov_now - 1) * 100)} em relação a hoje) '
            f'e voltar a comprar em ~{mil(rec)} pts.</div>', unsafe_allow_html=True)

    # ---------------- simulação: sua configuração × padrão × referências ----------------
    if bt.get("erro"):
        st.caption(bt["erro"])
        return
    e, ep = bt["estrategia"], bp["estrategia"]

    def lin(rot, m, extra_fora=None, extra_n=None):
        return [rot, _fmt_pc(m["cagr"], sinal=False), f"{m['mult']:.1f}x".replace(".", ","),
                _fmt_pc(m["dd"], sinal=False),
                "—" if extra_fora is None else f"{extra_fora:.0f}%",
                "—" if extra_n is None else str(extra_n)]

    linhas = [
        lin("<b>Sua configuração</b>", e, e["pct_fora"], e["vendas"]),
        lin("Padrão congelado (z>1,5 · reduz 50% · volta a comprar com z<0)", ep, ep["pct_fora"], ep["vendas"]),
        lin("Ibov comprar e segurar", bt["bh"]),
        lin("CDI", bt["cdi"]),
    ]
    st.markdown(_tabela_html(["Simulação", "Ganho ao ano", "Multiplicou", "Pior queda",
                              "Tempo reduzido", "Nº de reduções"], linhas, destaque=0),
                unsafe_allow_html=True)
    st.caption(f"Simulado de {bt['inicio']} a {bt['fim']} ({bt['n_meses']} meses), dados mensais. "
               "A decisão de cada mês usa só o que se sabia no mês anterior. Não desconta IR nem custos "
               "(girar tem custo). O último mês pode estar incompleto.")

    # O que veio depois de cada redução — tabela para mostrar aos sócios.
    rr = preditor.retornos_apos_reducoes(bt)
    if rr:
        st.markdown('<div style="font-size:0.7rem;letter-spacing:.06em;text-transform:uppercase;color:#64748B;'
                    'font-weight:700;margin:8px 0 0;">O que veio depois de cada redução</div>',
                    unsafe_allow_html=True)

        def p0(v):
            return "—" if v is None else f"{v:+,.0f}".replace(",", ".") + "%"

        lin_r = []
        for r in rr:
            cor_i = "#16A34A" if (r["ibov12"] is not None and r["ibov12"] > r["cdi12"]) else "#DC2626"
            lin_r.append([
                "<b>" + html.escape(r["data"]) + "</b>" + ("*" if r["parcial"] else ""),
                p0(r["lucro_posicao"]),
                '<span style="color:' + cor_i + ';font-weight:700;">' + p0(r["ibov12"]) + "</span>",
                p0(r["cdi12"]),
                "<b>" + p0(r["carteira_ate"]) + "</b>", p0(r["ibov_ate"]), p0(r["cdi_ate"])])
        st.markdown(_tabela_html(
            ["Reduziu em", "Lucro da posição até ali", "Ibov nos 12 meses seguintes",
             "Selic nos 12 meses seguintes", "Carteira: do início até 12 meses depois",
             "Ibov puro: do início até 12 meses depois", "Selic pura: do início até 12 meses depois"],
            lin_r), unsafe_allow_html=True)
        aviso_parcial = ("* Menos de 12 meses de dados: vai até o último mês disponível. "
                         if any(r["parcial"] for r in rr) else "")
        st.caption(
            "Carteira = a simulação com os parâmetros escolhidos acima (padrão: reduz 50% e volta a comprar "
            "com z abaixo de 0). Selic = CDI acumulado. 'Do início' = a partir de " + bt["inicio"] + ". "
            "'Lucro da posição até ali' supõe que a posição foi comprada no início ou na última vez em que "
            "voltou a comprar. Verde = o Ibov rendeu mais que a Selic nos 12 meses seguintes. " + aviso_parcial +
            "Não desconta imposto nem custos, e o último mês pode estar incompleto.")
        df_rr = pd.DataFrame([{
            "Reduziu em": r["data"], "Lucro da posição até ali (%)": r["lucro_posicao"],
            "Ibov nos 12 meses seguintes (%)": r["ibov12"], "Selic nos 12 meses seguintes (%)": r["cdi12"],
            "Carteira do início até 12 meses depois (%)": r["carteira_ate"],
            "Ibov puro do início até 12 meses depois (%)": r["ibov_ate"],
            "Selic pura do início até 12 meses depois (%)": r["cdi_ate"],
            "Até": r["ate"]} for r in rr]).set_index("Reduziu em")
        _baixar_csv_br(df_rr, "reducoes_carteira_vs_ibov_vs_selic", "dl_reducoes")

    # Cada alívio e a sua recompra — para julgar se a recompra foi boa.
    cic = bt.get("ciclos") or []
    if cic:
        st.markdown('<div style="font-size:0.7rem;letter-spacing:.06em;text-transform:uppercase;color:#64748B;'
                    'font-weight:700;margin:8px 0 0;">Cada redução e a sua volta a comprar</div>', unsafe_allow_html=True)
        _MOT = {"z": "voltou ao nível de compra", "tempo": "tempo máximo", "queda": "caiu abaixo da venda", None: "ainda reduzido"}
        lin_c = []
        for c in cic:
            mais_caro = c["preco_recompra"] > c["preco_venda"]
            lin_c.append([
                f'<b>{html.escape(c["venda"])}</b>', f'{c["preco_venda"]:,.0f}'.replace(",", "."),
                html.escape(c["recompra"] or "hoje"), f'{c["preco_recompra"]:,.0f}'.replace(",", "."),
                f'<span style="color:{"#DC2626" if mais_caro else "#16A34A"};font-weight:700;">{_fmt_pc(c["var_ibov"])}</span>',
                _fmt_pc(c["cdi"], sinal=False),
                f'<span style="color:{"#16A34A" if c["vantagem"] > 0 else "#DC2626"};font-weight:700;">{_fmt_pc(c["vantagem"])}</span>',
                html.escape(_MOT.get(c["motivo"], "—"))])
        st.markdown(_tabela_html(["Reduziu em", "Ibov", "Voltou a comprar em", "Ibov", "Ibov no meio", "CDI no meio",
                                  "Sair rendeu (pp)", "Motivo"], lin_c), unsafe_allow_html=True)
        caras = sum(1 for c in cic if c["recompra"] and c["preco_recompra"] > c["preco_venda"])
        fech = sum(1 for c in cic if c["recompra"])
        comp = sum(1 for c in cic if c["vantagem"] > 0)
        st.caption(f"Voltar a comprar saiu mais caro que a venda em {caras} de {fech} ciclos fechados, e sair compensou "
                   f"em {comp} de {len(cic)}. Vermelho em 'Ibov no meio' = voltou a comprar mais caro. 'Sair rendeu' = CDI "
                   "acumulado menos a variação do Ibov (em pontos percentuais, para 100% da posição).")

    # O que a trava mudou, em datas concretas.
    if trava != "nenhuma":
        sem = preditor.backtest_banda(lab, inicio=inicio, **{**cfg, "trava": "nenhuma"})
        v0 = sorted(s["data"] for s in sem["sinais"] if s["tipo"] == "venda")
        v1 = sorted(s["data"] for s in bt["sinais"] if s["tipo"] == "venda")
        evitados = [d for d in v0 if d not in v1]
        if trava == "score":
            sc_ok = [(v, zz) for v, zz in zip(lab["score"], lab["z"]) if v is not None and zz is not None]
            n_forte = sum(1 for v, _ in sc_ok if v >= 68)
            n_estic = sum(1 for v, zz in sc_ok if v >= 68 and zz > alivio)
            st.caption(f"Trava por score: o score passou de 68 em {n_forte} de {len(sc_ok)} meses e em "
                       f"{n_estic} deles o Ibov estava acima do seu teto para reduzir, então ela quase não atua. "
                       "O score mede mais o desconto da bolsa do que a continuidade da alta.")
        txt = ", ".join(evitados) if evitados else "nenhum"
        st.caption("Reduções que essa trava evitou: " + txt + ". Compare com o que o Ibov fez depois "
                   "de cada um antes de concluir que a trava ajuda.")

    n_test = len(testadas)
    st.caption(
        f"Você já testou {n_test} configuraç{'ão' if n_test == 1 else 'ões'} nesta sessão. Quanto mais "
        "combinações se experimenta, mais o melhor resultado reflete sorte e não a regra (viés de seleção). "
        "Só vale como evidência o que for definido antes de olhar e depois medido ao vivo."
    )


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _prever_cache() -> dict:
    import preditor
    p = preditor.prever()
    if p.get("erro"):
        # Levantar em vez de devolver: o Streamlit NÃO cacheia exceção, então um erro
        # passageiro não fica preso por 24h (o "None preso" que já nos mordeu antes).
        raise RuntimeError(p["erro"])
    return p


def _fmt_pc(v, sinal: bool = True) -> str:
    if v is None:
        return "—"
    return (f"{v:+.1f}%" if sinal else f"{v:.1f}%").replace(".", ",")


def _tabela_html(colunas: list, linhas: list, destaque: int = None) -> str:
    """Tabela enxuta no estilo dos cards (células já vêm como HTML seguro)."""
    th = "".join(
        f'<th style="text-align:{"left" if i == 0 else "right"};padding:6px 10px;font-size:0.66rem;'
        f'letter-spacing:.05em;text-transform:uppercase;color:#64748B;font-weight:700;'
        f'border-bottom:1px solid {COR_BORDA};white-space:nowrap;">{html.escape(c)}</th>'
        for i, c in enumerate(colunas))
    trs = []
    for j, lin in enumerate(linhas):
        bg = "#EAF6F8" if j == destaque else "transparent"
        tds = "".join(
            f'<td style="text-align:{"left" if i == 0 else "right"};padding:7px 10px;font-size:0.84rem;'
            f'color:#132244;border-bottom:1px solid #EEF2F6;white-space:nowrap;">{c}</td>'
            for i, c in enumerate(lin))
        trs.append(f'<tr style="background:{bg};">{tds}</tr>')
    return (f'<div style="overflow-x:auto;background:{COR_CARD};border:1px solid {COR_BORDA};'
            f'border-radius:12px;padding:4px 6px;margin:6px 0 10px;"><table style="width:100%;'
            f'border-collapse:collapse;"><thead><tr>{th}</tr></thead><tbody>{"".join(trs)}</tbody></table></div>')


def _n2(v, sinal: bool = False) -> str:
    """Número com 2 casas e vírgula decimal (padrão brasileiro)."""
    return (f"{v:+.2f}" if sinal else f"{v:.2f}").replace(".", ",")


def _cor_vs(v, ref) -> str:
    """Verde se bateu o CDI, vermelho se não."""
    if v is None or ref is None:
        return "#64748B"
    return "#16A34A" if v > ref else "#DC2626"


def _secao_desconto(ds) -> None:
    st.markdown('<div class="ciano-label" style="margin-top:22px;">Comprar descontado e segurar × CDI</div>',
                unsafe_allow_html=True)
    if not isinstance(ds, dict) or ds.get("erro"):
        st.caption("Estudo do desconto indisponível agora.")
        return
    faixa = ds["faixa_atual"]
    prof = ds.get("nivel_profundo_pts")
    forte = ds.get("nivel_forte_pts")
    queda = ds.get("queda_ate_profundo_pct")
    fa = next((f for f in ds["faixas"] if f["faixa"] == faixa), {})
    bate = fa.get("pct_bate")
    exc = fa.get("exc_med")
    nm = fa.get("n_meses")
    ne = fa.get("n_episodios")
    _rot_z = {"profundo": "z < −1,5", "forte": "z de −1,5 a −1,0", "moderado": "z de −1,0 a −0,5",
              "leve": "z de −0,5 a 0", "acima da média": "z ≥ 0"}

    if bate is None:
        cor, titulo = "#64748B", f"Desconto {faixa}"
        corpo = "Poucos meses históricos nessa faixa para comparar com o CDI."
    elif faixa in ("profundo", "forte"):
        cor, titulo = "#16A34A", f"Desconto {faixa}"
        corpo = (f"Historicamente, entrar nessa faixa e segurar 12 meses bateu o CDI em {bate:.0f}% dos casos "
                 f"(excesso mediano {_fmt_pc(exc)}), mas a amostra é pequena: {nm} meses, {ne} episódios.")
    elif faixa in ("moderado", "leve"):
        cor, titulo = "#D97706", f"Desconto {faixa} — ainda não é o ponto"
        corpo = (f"Nessa faixa, comprar e segurar 12 meses bateu o CDI em apenas {bate:.0f}% dos casos "
                 f"(excesso mediano {_fmt_pc(exc)}; {nm} meses, {ne} episódios). "
                 "Estar abaixo da tendência, sozinho, não compensou o juro alto.")
    else:
        cor, titulo = "#64748B", "Sem desconto"
        corpo = ("Ibov acima da própria tendência: comprar e segurar 12 meses empatou com o CDI "
                 f"({bate:.0f}% de acerto) — não há o colchão do desconto.")
    niveis = ""
    if prof and forte:
        mil = lambda n: f"{n:,.0f}".replace(",", ".")  # noqa: E731  (milhar com ponto)
        niveis = (f"O desconto <b>forte</b> começa em ~{mil(forte)} pts e o <b>profundo</b> em "
                  f"~{mil(prof)} pts ({_fmt_pc(queda)} a partir de hoje).")
    st.markdown(
        f'<div style="background:#F8FAFC;border:1px solid {COR_BORDA};border-left:4px solid {cor};'
        f'border-radius:12px;padding:13px 18px;margin:0 0 6px;">'
        f'<div style="display:flex;align-items:baseline;justify-content:space-between;gap:10px;">'
        f'<span style="font-size:0.68rem;letter-spacing:.06em;text-transform:uppercase;color:#64748B;'
        f'font-weight:700;">{html.escape(titulo)}</span>'
        f'<span style="font-size:0.9rem;font-weight:800;color:{cor};">z {_n2(ds["z"], True)}</span></div>'
        f'<div style="font-size:0.92rem;color:#132244;line-height:1.5;margin-top:3px;">{html.escape(corpo)}</div>'
        + (f'<div style="font-size:0.82rem;color:#475569;margin-top:5px;">{niveis}</div>' if niveis else "")
        + '</div>', unsafe_allow_html=True)

    # Resultado por faixa de desconto
    linhas, destaque = [], None
    for i, f in enumerate(ds["faixas"]):
        if f["faixa"] == faixa:
            destaque = i
        rot = f'<b>{html.escape(f["faixa"].capitalize())}</b> <span style="color:#94A3B8;">{_rot_z.get(f["faixa"], "")}</span>'
        if f.get("ibov_med") is None:
            linhas.append([rot, "—", "—", "—", "—", "—"])
            continue
        linhas.append([
            rot, f'{f["n_meses"]} ({f["n_episodios"]} ep.)',
            f'<span style="color:{_cor_vs(f["ibov_med"], f["cdi_med"])};font-weight:700;">{_fmt_pc(f["ibov_med"])}</span>',
            _fmt_pc(f["cdi_med"], sinal=False), f'{f["pct_bate"]:.0f}%', _fmt_pc(f["pior"])])
    st.markdown(_tabela_html(["Faixa de desconto", "Meses", "Ibov em 12m (mediana)", "CDI em 12m",
                              "Bate o CDI", "Pior caso"], linhas, destaque), unsafe_allow_html=True)

    # Episódios de desconto profundo, um a um
    eps = ds.get("episodios") or []
    if eps:
        st.markdown('<div style="font-size:0.7rem;letter-spacing:.06em;text-transform:uppercase;color:#64748B;'
                    'font-weight:700;margin:6px 0 0;">Cada vez que o desconto foi profundo (z &lt; −1,5), '
                    'entrando no primeiro mês</div>', unsafe_allow_html=True)
        lin = []
        for e in eps:
            lin.append([
                f'<b>{html.escape(e["inicio"])}</b>', f'{e["z_min"]:+.1f}'.replace(".", ","),
                f'<span style="color:{_cor_vs(e["ibov12"], e["cdi12"])};font-weight:700;">{_fmt_pc(e["ibov12"])}</span>',
                _fmt_pc(e["cdi12"], sinal=False),
                f'<span style="color:{_cor_vs(e["ibov24"], e["cdi24"])};font-weight:700;">{_fmt_pc(e["ibov24"])}</span>',
                _fmt_pc(e["cdi24"], sinal=False)])
        st.markdown(_tabela_html(["Entrada", "z mínimo", "Ibov 12m", "CDI 12m", "Ibov 24m", "CDI 24m"], lin),
                    unsafe_allow_html=True)
        b12, t12 = ds["ep_bate12"]
        b24, t24 = ds["ep_bate24"]
        melhores = sorted((e for e in eps if e["ibov12"] is not None), key=lambda e: -e["ibov12"])[:3]
        anos = ", ".join(sorted({e["inicio"][:4] for e in melhores}))
        st.caption(
            f"Entrando no primeiro mês de cada episódio, o Ibov bateu o CDI em {b12} de {t12} casos em 12 meses e "
            f"em {b24} de {t24} em 24 meses. O ganho se concentra em poucos episódios ({anos}): a mediana das "
            "faixas acima é puxada por eles. Episódios separados por poucos meses (como em 2002) podem ser a "
            "mesma crise contada duas vezes, e em 2008 o desconto ainda ficou mais profundo depois da entrada. "
            "Verde = bateu o CDI. Desde 1999, comprar e segurar o Ibov rendeu menos que o CDI."
        )


def _secao_correlacoes(cs) -> None:
    st.markdown('<div class="ciano-label" style="margin-top:22px;">Os drivers ainda movem o Ibov?</div>',
                unsafe_allow_html=True)
    if not isinstance(cs, list) or not cs:
        st.caption("Correlações móveis indisponíveis agora.")
        return
    st.caption(
        "Correlação de 36 meses entre o retorno mensal do Ibov e a variação mensal de cada driver. "
        "Abaixo de zero = o driver pesa na bolsa, como esperado (juro real ou risco subindo, bolsa caindo). "
        "Quando a correlação some ou muda de sinal, o mercado está olhando para outra coisa — "
        "sinal de que o regime pode ter mudado e os modelos merecem menos confiança."
    )
    cols = st.columns(len(cs))
    _STC = {"firme": ("#16A34A", "Firme"), "fraca": ("#D97706", "Fraca"), "invertida": ("#DC2626", "Invertida")}
    for col, c in zip(cols, cs):
        cor, rot = _STC.get(c["status"], ("#64748B", c["status"]))
        afrouxou = c["atual"] > c["media"] + 0.15
        nota = "Mais fraca que o normal — o mercado dá menos peso a esse driver agora." if afrouxou else \
               "Em linha com o histórico."
        col.markdown(
            f'<div style="background:{COR_CARD};border:1px solid {COR_BORDA};border-top:3px solid {COR_NAVY};'
            f'border-radius:10px;padding:12px 14px;">'
            f'<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">'
            f'<span style="font-size:0.66rem;letter-spacing:.05em;text-transform:uppercase;color:#64748B;'
            f'font-weight:700;">{html.escape(c["driver"])}</span>'
            f'<span style="display:inline-flex;align-items:center;gap:5px;font-size:0.64rem;font-weight:600;'
            f'color:#64748B;"><span style="width:7px;height:7px;border-radius:50%;background:{cor};"></span>{rot}</span></div>'
            f'<div style="font-size:1.25rem;font-weight:800;color:{COR_INK};margin:3px 0 2px;">'
            f'{_n2(c["atual"])}</div>'
            f'<div style="font-size:0.72rem;color:#475569;line-height:1.5;">Média: {_n2(c["media"])}</div>'
            f'<div style="font-size:0.72rem;color:#475569;line-height:1.5;">Faixa: {_n2(c["min"])} '
            f'a {_n2(c["max"])}</div>'
            f'<div style="font-size:0.72rem;color:#64748B;line-height:1.45;margin-top:4px;">{nota}</div></div>',
            unsafe_allow_html=True)
    try:
        import plotly.graph_objects as go
        fig = go.Figure()
        paleta = ["#2a78d6", "#eb6834"]
        for i, c in enumerate(cs):
            fig.add_trace(go.Scatter(x=c["serie"]["datas"], y=c["serie"]["valor"], name=c["driver"],
                                     mode="lines", line=dict(color=paleta[i % 2], width=2.2),
                                     hovertemplate="%{y:.2f}<extra>" + c["driver"] + "</extra>"))
        fig.add_hline(y=0, line=dict(color="#94A3B8", width=1, dash="dot"))
        fig.update_layout(height=250, margin=dict(l=8, r=8, t=10, b=8), hovermode="x unified",
                          paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                          legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, font=dict(size=11)))
        fig.update_yaxes(range=[-1, 0.4], showgrid=True, gridcolor="rgba(148,163,184,0.18)", title=None)
        fig.update_xaxes(showgrid=False, title=None)
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    except Exception:  # noqa: BLE001
        pass


def _secao_validacao(v) -> None:
    st.markdown('<div class="ciano-label" style="margin-top:22px;">Quanto confiar nesse score?</div>',
                unsafe_allow_html=True)
    if not isinstance(v, dict) or v.get("erro"):
        st.caption("Validação indisponível agora.")
        return
    nomes = {"baixo": "Score baixo", "médio": "Score médio", "alto": "Score alto"}
    lin = [[f'<b>{nomes.get(t["nome"], t["nome"])}</b>',
            f'<span style="color:{"#16A34A" if t["exc_med"] > 0 else "#DC2626"};font-weight:700;">{_fmt_pc(t["exc_med"])}</span>',
            f'{t["pct_bate"]:.0f}%'] for t in v["tercos"]]
    st.markdown(_tabela_html(["Terço do score", "Excesso sobre o CDI em 12m (mediana)", "Janelas que bateram o CDI"], lin),
                unsafe_allow_html=True)
    alto = next((t for t in v["tercos"] if t["nome"] == "alto"), None)
    sinal = ("positiva em todas as defasagens testadas" if v["spearman_min"] > 0
             else "de sinal diferente conforme o mês de partida")
    st.caption(
        f"Teste de {v['inicio']} a {v['fim']}, com ~{v['n_janelas']} janelas de 12 meses que não se sobrepõem. "
        f"A correlação de postos entre score e retorno seguinte foi {sinal} (de {_n2(v['spearman_min'], True)} a "
        f"{_n2(v['spearman_max'], True)}, média {_n2(v['spearman_medio'], True)}): há sinal, mas o efeito é "
        + ("modesto — o terço alto bate o CDI em " + f"{alto['pct_bate']:.0f}% das janelas" if alto else "modesto")
        + ", e o contraste mais claro está em evitar o terço baixo. Com só 2016–2025 (~9 janelas) o efeito parecia "
        "bem maior: a amostra curta inflava o resultado. O score usa os drivers disponíveis em cada época "
        "(risco-país desde 1994, NTN-B desde 2005, carry desde 2013). E o teste é otimista: a normalização usa "
        "só o passado, mas os pesos foram escolhidos olhando a amostra inteira. Trate o score como um voto no "
        "comitê, nunca como o juiz."
    )


def _secao_registro(rg) -> None:
    st.markdown('<div class="ciano-label" style="margin-top:22px;">Registro ao vivo — o teste de verdade</div>',
                unsafe_allow_html=True)
    if not isinstance(rg, dict) or rg.get("erro"):
        st.caption("Registro indisponível agora.")
        return
    st.caption(
        "Tudo acima usa um passado que já foi visto e usado para calibrar, então não é um teste limpo. "
        "A única evidência limpa é a que ainda não aconteceu: as regras ficam congeladas e, uma vez por mês, "
        "o sinal que o app emitiu é gravado sem poder ser alterado depois. Passados 12 meses, cada sinal é "
        "comparado com o que o Ibovespa e o CDI realmente fizeram."
    )
    dt = rg["congelado_em"]
    dt_br = dt[8:10] + "/" + dt[5:7] + "/" + dt[:4]
    if rg.get("alteradas"):
        cor, titulo = "#DC2626", "Regras alteradas desde o congelamento"
        corpo = ("Os parâmetros do código não batem mais com os congelados (hash " + rg["hash_atual"] +
                 " contra " + rg["hash_congelado"] + "). Registros novos ficam bloqueados até uma nova versão "
                 "ser declarada, porque misturariam sinais de regras diferentes.")
    else:
        cor, titulo = "#16A34A", "Regras congeladas"
        corpo = ("Versão " + rg["versao"] + ", congeladas em " + dt_br + ". Impressão digital dos parâmetros: " +
                 rg["hash_atual"] + ". Cobre os pesos do score, os limiares, as janelas do z, as colunas dos "
                 "meses parecidos, a banda padrão e as faixas de desconto.")
    st.markdown(
        f'<div style="background:#F8FAFC;border:1px solid {COR_BORDA};border-left:4px solid {cor};'
        f'border-radius:12px;padding:12px 18px;margin:4px 0 8px;">'
        f'<div style="font-size:0.68rem;letter-spacing:.06em;text-transform:uppercase;color:#64748B;'
        f'font-weight:700;">{html.escape(titulo)}</div>'
        f'<div style="font-size:0.9rem;color:#132244;line-height:1.5;margin-top:3px;">{html.escape(corpo)}</div></div>',
        unsafe_allow_html=True)

    hip = rg.get("hipoteses") or []
    if hip:
        st.caption("Legenda: nas hipóteses abaixo, 'zona de alívio' = zona em que se considera reduzir a posição, "
                   "e 'recompra' = voltar a comprar. O texto original foi mantido de propósito, porque as "
                   "hipóteses foram registradas antes dos dados.")
        itens = "".join(
            f'<li style="margin-bottom:5px;"><b>{html.escape(h["id"])}.</b> {html.escape(h["texto"])}</li>'
            for h in hip)
        st.markdown(
            f'<div style="font-size:0.7rem;letter-spacing:.06em;text-transform:uppercase;color:#64748B;'
            f'font-weight:700;margin:8px 0 2px;">Hipóteses escritas antes de haver dado ao vivo</div>'
            f'<ul style="margin:0 0 6px;padding-left:18px;font-size:0.88rem;line-height:1.5;color:#132244;">{itens}</ul>',
            unsafe_allow_html=True)

    ent = rg.get("entradas") or []
    if not ent:
        st.caption("Ainda não há nenhum registro.")
    else:
        lin = []
        for e in ent:
            if e.get("ibov12") is None:
                res = ['<span style="color:#94A3B8;">avalia em ' + html.escape(e.get("avalia_em", "—")) + "</span>",
                       "—", "—"]
            else:
                cor_e = "#16A34A" if e["exc12"] > 0 else "#DC2626"
                res = [_fmt_pc(e["ibov12"]), _fmt_pc(e["cdi12"], sinal=False),
                       f'<span style="color:{cor_e};font-weight:700;">{_fmt_pc(e["exc12"])}</span>']
            ibov_txt = f'{e["ibov"]:,.0f}'.replace(",", ".") if e.get("ibov") else "—"
            lin.append([f'<b>{html.escape(e["mes"])}</b>', ibov_txt,
                        _n2(e["z"], True) if e.get("z") is not None else "—",
                        f'{e["score"]:.0f} ({html.escape(str(e.get("faixa_score", "")))})' if e.get("score") is not None else "—",
                        html.escape(str(e.get("zona_banda", "—"))), html.escape(str(e.get("faixa_desconto", "—")))] + res)
        st.markdown(_tabela_html(["Mês", "Ibov", "z", "Score", "Banda", "Desconto",
                                  "Ibov em 12m", "CDI em 12m", "Excesso"], lin), unsafe_allow_html=True)
        n_ok = sum(1 for e in ent if e.get("ibov12") is not None)
        st.caption(f"{len(ent)} registro(s), {n_ok} já avaliado(s). Cada sinal só pode ser avaliado 12 meses depois, "
                   "então a primeira leitura útil só chega no fim de um ano — e ainda será uma amostra de poucos "
                   "meses. Quanto mais tempo passar, mais valor tem.")
    if rg.get("nota"):
        st.caption(rg["nota"])


def _resumo_hoje(p: dict) -> None:
    """O essencial em 3 linhas, em português simples. O resto fica nas seções abaixo."""
    be = p.get("banda_exposicao") or {}
    ds = p.get("desconto") if isinstance(p.get("desconto"), dict) else {}
    cor = _BANDA_COR.get(p.get("banda"), "#64748B")

    z = be.get("z")
    zt = _n2(z, True) if z is not None else "—"
    zona = be.get("zona")
    if zona in ("esticada", "muito esticada"):
        preco = ("Ibov acima da própria tendência (z " + zt + "): zona de atenção. Historicamente já valeu "
                 "considerar reduzir parte da posição.")
    elif zona == "comprimida":
        preco = "Ibov abaixo da própria tendência (z " + zt + "): nenhum sinal para reduzir agora."
    else:
        preco = "Ibov perto da própria tendência (z " + zt + "): nenhum sinal para reduzir agora."

    faixa = ds.get("faixa_atual")
    prof = ds.get("nivel_profundo_pts")
    if faixa in ("profundo", "forte"):
        desc = "Desconto " + faixa + ": nessa faixa, comprar e segurar costumou bater o CDI."
    elif faixa in ("moderado", "leve"):
        desc = ("Desconto " + faixa + ": ainda não é a faixa em que comprar e segurar costumou bater o CDI.")
        if prof:
            desc += " O desconto profundo começa em ~" + f"{prof:,.0f}".replace(",", ".") + " pts."
    elif faixa:
        desc = "Sem desconto: o Ibov está acima da própria tendência."
    else:
        desc = "Estudo de desconto indisponível agora."

    linhas = [
        ("Cenário", "Nota " + f"{float(p['score']):.0f}" + " de 100 — " + str(p.get("banda_texto", ""))),
        ("Preço", preco),
        ("Desconto", desc),
    ]
    rows = "".join(
        '<div style="display:flex;gap:14px;padding:9px 0;border-top:1px solid #EEF2F6;">'
        '<div style="width:84px;flex:none;font-size:0.68rem;letter-spacing:.06em;text-transform:uppercase;'
        'color:#64748B;font-weight:700;padding-top:3px;">' + html.escape(r) + '</div>'
        '<div style="font-size:0.95rem;color:#132244;line-height:1.5;">' + html.escape(t) + '</div></div>'
        for r, t in linhas)
    st.markdown(
        f'<div style="background:{COR_CARD};border:1px solid {COR_BORDA};border-top:4px solid {cor};'
        f'border-radius:12px;padding:6px 20px 4px;margin:2px 0 10px;box-shadow:0 1px 3px rgba(19,34,74,.06);">'
        f'<div style="font-size:0.68rem;letter-spacing:.11em;text-transform:uppercase;color:#64748B;'
        f'font-weight:700;padding:8px 0 6px;">Hoje, em três linhas</div>{rows}</div>',
        unsafe_allow_html=True)


def _secao_estrategia_desconto(p: dict) -> None:
    """Estratégia 'fica no CDI e compra o Ibov só no desconto profundo' x Selic x Ibov puro."""
    import preditor
    lab = p.get("lab")
    if not lab:
        st.info("Sem dados para simular agora.")
        return
    st.caption("Regra: o dinheiro fica no CDI. Quando o Ibov fecha o mês bem abaixo da sua "
               "tendência (linha vermelha), compra e segura por um tempo. Depois volta ao CDI.")
    c1, c2 = st.columns(2)
    entrada = c1.select_slider("Quão barato para comprar (z)", options=[-1.0, -1.25, -1.5, -1.75, -2.0],
                               value=-1.5, key="ed_entrada")
    meses = c2.select_slider("Meses segurando", options=[6, 12, 18, 24, 36], value=24, key="ed_meses")
    e = preditor.estrategia_desconto(lab, entrada, meses)
    de, a = e["datas"], len(e["datas"])
    anos = max(a / 12, 1e-9)
    v = lambda s: s[-1]
    cag = lambda s: (s[-1] ** (1 / anos) - 1) * 100
    m1, m2, m3 = st.columns(3)
    m1.metric("Estratégia", f"{v(e['estrategia']):.1f}x".replace(".", ","), f"{cag(e['estrategia']):.1f}% a.a.".replace(".", ","))
    m2.metric("Selic (CDI)", f"{v(e['cdi']):.1f}x".replace(".", ","), f"{cag(e['cdi']):.1f}% a.a.".replace(".", ","))
    m3.metric("Ibov puro", f"{v(e['ibov']):.1f}x".replace(".", ","), f"{cag(e['ibov']):.1f}% a.a.".replace(".", ","))
    st.caption(f"De {de[0]} a {de[-1]}. {len(e['janelas'])} entradas no período. "
               "Os valores são quantas vezes o capital inicial multiplicou.")
    try:
        import plotly.graph_objects as go
        f1 = go.Figure()
        f1.add_trace(go.Scatter(x=de, y=lab["ibov"], name="Ibovespa", line=dict(color="#0b6e7a", width=2)))
        f1.add_trace(go.Scatter(x=de, y=e["nivel_entrada"], name="Desconto profundo",
                                line=dict(color="#c0392b", width=1.5)))
        for ini, fim in e["janelas"]:
            f1.add_vrect(x0=ini, x1=fim, fillcolor="#2ecc71", opacity=0.22, line_width=0)
        f1.update_yaxes(type="log", gridcolor="rgba(148,163,184,0.18)")
        f1.update_layout(height=320, margin=dict(l=8, r=8, t=24, b=8), hovermode="x unified",
                         title=dict(text="Quando compra (faixas verdes); fora delas fica no CDI", font=dict(size=13)),
                         paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                         legend=dict(orientation="h", y=-0.12))
        st.plotly_chart(f1, use_container_width=True, config={"displayModeBar": False})
        f2 = go.Figure()
        f2.add_trace(go.Scatter(x=de, y=e["estrategia"], name="Estratégia", line=dict(color="#1b9a5b", width=3)))
        f2.add_trace(go.Scatter(x=de, y=e["cdi"], name="Selic (CDI)", line=dict(color="#d9822b", width=3)))
        f2.add_trace(go.Scatter(x=de, y=e["ibov"], name="Ibov puro", line=dict(color="#0b6e7a", width=1.5)))
        f2.update_yaxes(type="log", gridcolor="rgba(148,163,184,0.18)")
        f2.update_layout(height=320, margin=dict(l=8, r=8, t=24, b=8), hovermode="x unified",
                         title=dict(text="R$ 1 investido no início (escala log)", font=dict(size=13)),
                         paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                         legend=dict(orientation="h", y=-0.12))
        st.plotly_chart(f2, use_container_width=True, config={"displayModeBar": False})
    except Exception:  # noqa: BLE001
        st.warning("Não foi possível desenhar o gráfico agora.")
    st.warning("Poucas entradas (seis em 27 anos). Duas delas, 2016 e 2020, geram quase todo o ganho; "
               "2008, 2012 e 2022 perderam ou empataram com o CDI. É uma regra candidata, ainda "
               "não comprovada, e foi escolhida entre muitas variações testadas.")


_ST_DECISAO = {
    "fav": ("Favorável", "#16A34A"),
    "neu": ("Neutro", "#D97706"),
    "atn": ("Atenção", "#DC2626"),
    "inf": ("Informativo", "#64748B"),
}


def _card_decisao(rotulo: str, valor: str, estado: str, frase: str) -> str:
    rot, cor = _ST_DECISAO.get(estado, _ST_DECISAO["inf"])
    return (
        f'<div style="background:{COR_CARD};border:1px solid {COR_BORDA};border-top:4px solid {cor};'
        f'border-radius:10px;padding:12px 14px;height:100%;box-shadow:0 1px 3px rgba(19,34,74,.05);">'
        f'<div style="font-size:0.66rem;letter-spacing:.09em;text-transform:uppercase;color:#64748B;'
        f'font-weight:700;">{html.escape(rotulo)}</div>'
        f'<div style="font-size:1.35rem;font-weight:800;color:{COR_INK};margin:3px 0 2px;">{html.escape(valor)}</div>'
        f'<div style="display:inline-flex;align-items:center;gap:5px;font-size:0.72rem;font-weight:700;color:{cor};">'
        f'<span style="width:8px;height:8px;border-radius:50%;background:{cor};"></span>{rot}</div>'
        f'<div style="font-size:0.8rem;color:#475569;line-height:1.45;margin-top:5px;">{html.escape(frase)}</div></div>'
    )


def _linha_cards(cards: list) -> None:
    cols = st.columns(len(cards))
    for c, (rot, val, est, fr) in zip(cols, cards):
        c.markdown(_card_decisao(rot, val, est, fr), unsafe_allow_html=True)


def _risco_pais_decisao():
    """Nível, mudança em 12 meses e percentil histórico do risco-país (painel desde 1994)."""
    try:
        import preditor
        s = preditor._painel()["risco"].dropna()
        atual = float(s.iloc[-1])
        d12 = atual - float(s.iloc[-13]) if len(s) > 13 else None
        pct = float((s < atual).mean() * 100)
        return atual, d12, pct
    except Exception:  # noqa: BLE001
        return None, None, None


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _placar_cache() -> dict:
    import placar_ibov
    return placar_ibov.calcular()   # falha levanta exceção: o Streamlit não guarda o erro


def _secao_placar() -> None:
    """Quadro principal da Decisão: o placar de venda/compra do Ibovespa (placar_ibov.py)."""
    import placar_ibov
    try:
        with st.spinner("Calculando o placar do Ibovespa…"):
            r = _placar_cache()
    except Exception as e:  # noqa: BLE001
        st.warning(f"Placar do Ibovespa indisponível agora: {e}")
        return

    def num(x, nd=0):
        return f"{x:,.{nd}f}".replace(",", "X").replace(".", ",").replace("X", ".")

    def mes(m):
        return f"{m[5:7]}/{m[:4]}"

    atual, regra, previa = r["atual"], r["regra"], r["previa"]
    pos = atual["posicao"]
    nomes_pos = {placar_ibov.VENDA: "Vendida", placar_ibov.NEUTRO: "Fora (CDI)", placar_ibov.COMPRA: "Comprada"}
    cor = {placar_ibov.VENDA: "#DC2626", placar_ibov.NEUTRO: "#D97706", placar_ibov.COMPRA: "#16A34A"}[pos]
    linha = f"Nota {regra['nota']} no fechamento de {mes(regra['mes'])} · Ibovespa {num(r['ibov'])} pontos"
    if pos:
        linha += (f" · entrada {num(atual['entrada'])} · stop: fechamento da semana {'abaixo' if pos > 0 else 'acima'} de "
                  f"{num(atual['stop'])} ou toque em {num(atual['stop_hora'])} "
                  f"(a qualquer momento)")
    elif atual["stop_atingido"]:
        linha += f" · stop atingido; fora até o placar mudar"
    st.markdown(
        f'<div style="background:{COR_CARD};border:1px solid {COR_BORDA};border-left:6px solid {cor};'
        f'border-radius:12px;padding:16px 20px;margin:14px 0 6px;">'
        f'<div style="font-size:0.7rem;letter-spacing:.12em;text-transform:uppercase;color:#64748B;'
        f'font-weight:700;">Placar do Ibovespa · posição da regra</div>'
        f'<div style="font-size:1.7rem;font-weight:800;color:{cor};line-height:1.3;">{nomes_pos[pos]}</div>'
        f'<div style="font-size:0.88rem;color:#475569;">{linha}</div></div>',
        unsafe_allow_html=True)
    st.markdown(f"**Prévia de {mes(previa['mes'])}: nota {previa['nota']}, {previa['veredito'].lower()}.** "
                f"Só vale se o mês fechar assim.")

    # risco de cauda: o stop não protege contra um salto de preço
    lado = "venda" if pos == placar_ibov.VENDA else "compra"
    st.markdown(f"**Risco de cauda de uma posição de {lado}, por R$ 100 mil**"
                + ("" if pos else " (a regra está fora; referência)"))
    st.table(pd.DataFrame(
        [{"Prazo": prazo,
          "VaR 99%": f"R$ {num(c['var99'] * 1000)}",
          "Média quando passa do VaR": f"R$ {num(c['media_cauda'] * 1000)}",
          "Pior já visto": f"R$ {num(c['pior'] * 1000)} ({c['pior_data'][8:10]}/{c['pior_data'][5:7]}/{c['pior_data'][:4]})"}
         for prazo, c in r["cauda"].items()]).set_index("Prazo"))
    st.caption("VaR 99%: em 99 de cada 100 vezes a perda foi menor que isso. Numa queda ou alta brusca o preço "
               "pode pular o stop: em 26/10/2026 o índice caiu 14% num só dia. A simulação supõe saída no próprio nível "
               "do stop, o que é otimista num dia assim.")

    s = previa["sinais"]
    # sem verde/vermelho nos sinais: o cartão diz só quantos pontos cada um está dando na prévia
    pts = lambda ativo: "+1" if ativo else "0"
    _linha_cards([
        ("Selic subindo em 6 meses", pts(s["selic_subindo"]), "inf", f"Selic em {num(r['selic'], 2)}%."),
        ("Estrangeiro entrando em 3 meses", pts(s["estrangeiro_entrando"]), "inf",
         f"Saldo de US$ {num(r['fluxo_3m'] / 1000, 1)} bi até {mes(r['fluxo_ate'])}."),
        ("Risco-país baixo", pts(s["risco_baixo"]), "inf",
         f"Hoje {num(r['risco'])}; o normal dos últimos 5 anos é {num(r['risco_mediana'])}."),
    ])
    st.caption("Nota 2 ou 3: a favor da venda. Nota 1: fora. Nota 0: a favor da compra. "
               "É um estudo, não uma recomendação.")

    with st.expander("Como a regra teria ido desde 2013, e os cuidados"):
        st.table(pd.DataFrame(
            [{"Estratégia": n, "Ao ano": f"{num(v['ao_ano'], 1)}%", "Pior queda": f"{num(v['pior_queda'], 1)}%"}
             for n, v in r["teste"].items()]).set_index("Estratégia"))
        st.markdown(
            f"- Simulação dia a dia: o sinal vale no mês seguinte e o stop é duplo. Compra: sai se a semana fechar "
            f"{num(placar_ibov.STOP_COMPRA * 100)}% abaixo da entrada ou na hora se tocar {num(placar_ibov.STOP_COMPRA_HORA * 100)}%. "
            f"Venda: {num(placar_ibov.STOP_VENDA * 100)}% na semana ou {num(placar_ibov.STOP_VENDA_HORA * 100)}% na hora. "
            f"{r['operacoes']} operações, com custo de 0,1% por troca; não inclui margem, rolagem nem imposto.\n"
            f"- O nível do stop é o do índice. No futuro o preço é um pouco diferente: ajuste a ordem pela diferença.\n"
            f"- Os sinais foram escolhidos com dados até 2012, mas os cortes e os stops vieram do período inteiro. "
            f"**Não espere o mesmo resultado daqui para frente.**\n"
            f"- Veto: com o estocástico mensal abaixo de {num(placar_ibov.VETO_ESTOCASTICO)} não há venda "
            f"(hoje {'—' if r['estocastico'] is None else num(r['estocastico'])}).\n"
            f"- O dado do estrangeiro é o do Banco Central, publicado com cerca de um mês de atraso e revisado depois.")
        reg = placar_ibov.ler_registro()
        if reg:
            st.markdown("**Registro ao vivo** (o que o placar disse em cada semana, sem alteração posterior)")
            st.table(pd.DataFrame(
                [{"Semana": e["semana"], "Ibovespa": num(e["ibov"]), "Posição da regra": e["posicao_regra"],
                  "Prévia (nota)": e["nota_previa"]} for e in reg]).set_index("Semana"))


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _position_cache(tickers: tuple) -> tuple:
    import position
    return position.triagem(position.baixar(list(tickers)), list(tickers))


def _aba_position() -> None:
    """POSITION: triagem semanal do método Mograbi (position.py)."""
    import position

    def num(x, nd=0):
        return f"{x:,.{nd}f}".replace(",", "X").replace(".", ",").replace("X", ".")

    st.caption("Triagem do método Mograbi no último candle semanal fechado. "
               "Mostra quem tem a compra autorizada; **não é recomendação**.")
    c1, c2, c3 = st.columns(3)
    patrimonio = c1.number_input("Patrimônio (R$)", value=1_000_000, step=100_000, min_value=0)
    risco = c2.number_input("Risco por operação (%)", value=position.RISCO_PADRAO * 100, step=0.05,
                            min_value=0.01, format="%.2f") / 100
    teto = c3.number_input("Teto por posição (%)", value=position.TETO_PADRAO * 100, step=0.5, min_value=0.5) / 100
    texto = st.text_area("Ações analisadas (separadas por espaço ou vírgula)",
                         value=" ".join(position.UNIVERSO_PADRAO), height=90,
                         help="Lista inicial: empresas que passaram na triagem de qualidade em algum momento "
                              "de 2017–2024 (base até dez/2024). Edite à vontade.")
    tickers = tuple(dict.fromkeys(x.strip().upper() for x in texto.replace(",", " ").split() if x.strip()))
    if st.button("Atualizar preços"):
        _position_cache.clear()
    try:
        with st.spinner("Buscando os preços…"):
            df, sem_dados = _position_cache(tickers)
    except Exception as e:  # noqa: BLE001
        st.warning(f"Triagem indisponível agora: {e}")
        return
    if df.empty:
        st.info("Nenhuma ação com histórico suficiente (precisa de uns 4 anos de preços).")
        return

    ok = df[df["status"].str.startswith("Compra autorizada") | df["status"].str.startswith("Perto")].copy()
    autorizadas = ok[ok["status"].str.startswith("Compra autorizada")]
    st.markdown(f"**{len(autorizadas)} de {len(df)} ações com a compra autorizada** · semana de {df['semana'].iloc[0][-10:]}")

    if len(autorizadas):
        linhas = []
        for _, a in autorizadas.sort_values("candle", ascending=False).iterrows():
            pl = position.plano(a["entrada"], patrimonio, risco, teto)
            linhas.append({"Ação": a["ticker"], "Candle": "sim" if a["candle"] else "—",
                           "Ordem (compra acima de)": num(a["entrada"], 2),
                           "Stop (−20%)": num(pl["stop"], 2), "Alvo 2:1 (+40%)": num(pl["alvo"], 2),
                           "Quantidade": num(pl["qtd"]), "Valor (R$)": num(pl["valor"]),
                           "Risco (R$)": num(pl["risco_rs"]), "Peso": f"{pl['peso'] * 100:.1f}%".replace(".", ","),
                           "Estoc. mensal": num(a["estocastico"], 0)})
        st.dataframe(pd.DataFrame(linhas).set_index("Ação"), use_container_width=True)
        st.caption("A ordem é de compra **stop**: só executa se o preço romper a máxima do candle de sinal, "
                   "durante a semana seguinte. Se não romper, cancela. Os preços são de ações no Yahoo, sem ajuste "
                   "de dividendos.")
        escolhida = st.selectbox("Ver o plano de uma ação", list(autorizadas["ticker"]))
        a = autorizadas[autorizadas["ticker"] == escolhida].iloc[0]
        pl = position.plano(a["entrada"], patrimonio, risco, teto)
        st.markdown(
            f"**{escolhida}: plano da operação**\n\n"
            f"1. **Entrada** na ordem acima de **{num(a['entrada'], 2)}**; stop em **{num(pl['stop'], 2)}** "
            f"(20% abaixo). Comprar {num(pl['qtd'])} ações, cerca de R$ {num(pl['valor'])}, arriscando R$ {num(pl['risco_rs'])}.\n"
            f"2. **O stop não se mexe** até o alvo: fica em {num(pl['stop'], 2)}, sem zero a zero e sem trava.\n"
            f"3. **Alvo 2:1 ({num(pl['alvo'], 2)}):** vende {num(pl['qtd_vender_2r'])} ações, o suficiente para "
            f"recuperar o capital investido, e devolve esse dinheiro para a renda fixa. "
            f"Ficam {num(pl['qtd_resto'])} ações, que são só o lucro.\n"
            f"4. **O que sobra** não sai por média móvel. Só sai se a empresa deixar de ser boa "
            f"ou se o valuation ficar insustentável (como na Magalu), por decisão sua.")
    else:
        st.info("Nenhuma ação com a compra autorizada nesta semana.")
    perto = ok[ok["status"].str.startswith("Perto")]
    if len(perto):
        st.caption("Perto da MM200, sem padrão de candle (não vale): " + ", ".join(perto["ticker"]))

    with st.expander("Todas as ações e as condições"):
        sim = lambda v: "✓" if v else "✗"
        tab = pd.DataFrame({
            "Ação": df["ticker"], "Situação": df["status"],
            "Estoc. mensal ≤ 65": [f"{sim(r.estoc_ok)} {r.estocastico:.0f}" for r in df.itertuples()],
            "Tendência mensal": df["tendencia"].map(sim),
            "Entre as médias": df["zona"].map(sim),
            "Stop técnico ≤ 20%": [f"{sim(r.stop_ok)} {r.dist_tecnica * 100:.0f}%" if r.dist_tecnica == r.dist_tecnica else "✗"
                                   for r in df.itertuples()],
            "Candle": df["candle"].map(lambda v: "sim" if v else "—"),
        }).set_index("Ação")
        st.dataframe(tab, use_container_width=True)
        if sem_dados:
            st.caption("Sem dados suficientes no Yahoo: " + ", ".join(sem_dados))

    with st.expander("Já tenho a ação: o valuation ainda sustenta o preço?"):
        st.caption("Para o que sobra da posição depois do alvo. O resíduo só sai se a empresa deixar de ser boa "
                   "ou se o valuation ficar insustentável; aqui o app avisa quando o preço extrapola o valuation.")
        tk_a = st.text_input("Ticker (B3)", value="", key="pos_alerta_tk").strip().upper()
        if tk_a:
            try:
                from fundamentus_scraper import baixar_tabela_fundamentus, buscar_dados_ticker

                df_f = baixar_tabela_fundamentus()
                d = buscar_dados_ticker(tk_a, df=df_f)
                lin = df_f[df_f["ticker"].str.upper() == tk_a]
                p_l = pd.to_numeric(lin["p_l"], errors="coerce").iloc[0] if not lin.empty else None
                base_a = d.get("base_calculo", "EBIT")
                if base_a == "Lucro":
                    fluxo_a = (d["preco_atual"] / p_l) if (p_l and p_l > 0) else None
                else:
                    fluxo_a = d["ebit_atual"] / d["acoes_em_circulacao"]
                import cvm_historico
                from valuation_crescimento import crescimento_cvm, menor_crescimento

                anos_a = cvm_historico.historico(tk_a).get("anos", {})
                campo_a = "ebit" if base_a == "Lucro" else "receita"   # banco: resultado antes dos impostos
                hist_a = menor_crescimento(crescimento_cvm(anos_a, campo_a, 5), crescimento_cvm(anos_a, campo_a, 10))
                if not fluxo_a or fluxo_a <= 0:
                    st.info(f"{tk_a}: sem EBIT/lucro positivo para avaliar.")
                else:
                    al = position.alerta_extrapolacao(d["preco_atual"], fluxo_a, base_a, hist_a)
                    mn, mx = al["faixa"]
                    resumo = (f"**{tk_a}** a R$ {num(d['preco_atual'], 2)} · faixa do valuation "
                              f"R$ {num(mn, 2)} a R$ {num(mx, 2)} (pessimista a otimista)")
                    if al["nivel"] == "alerta":
                        st.error("⚠️ **O valuation está sendo extrapolado.** " + resumo + ". "
                                 + "; ".join(al["motivos"]).capitalize() + ". Vale reavaliar o resíduo.")
                    elif al["nivel"] == "atencao":
                        st.warning("🟡 **Atenção.** " + resumo + ". " + "; ".join(al["motivos"]).capitalize() + ".")
                    else:
                        st.success("🟢 **Valuation ainda sustenta o preço.** " + resumo + ".")
                    st.caption("Premissas padrão do modelo Ciano (TMA 14%, cenários 5/10/15% na fase 1). "
                               "O crescimento histórico é o da receita na CVM (o menor entre 5 e 10 anos; banco usa o resultado antes dos impostos). Não substitui o "
                               "julgamento sobre a qualidade da empresa.")
            except Exception as e:  # noqa: BLE001
                st.error(f"Não consegui avaliar {tk_a}: {str(e)[:100]}")

    with st.expander("As regras e o que o estudo mostrou"):
        st.markdown(
            "- **Estocástico lento (8)**, uma linha, no **mensal**: até 65 autoriza a compra.\n"
            "- **Tendência de alta no mensal:** dois topos e dois fundos ascendentes.\n"
            "- **Local:** a mínima do candle semanal fica até 3% acima da média de 20 semanas e acima da de 200. "
            "Perto da de 200 (até 1,2%), só vale com padrão de candle.\n"
            "- **Entrada:** ordem stop um tick acima da máxima do candle de sinal.\n"
            "- **Stop:** no último fundo semanal; se estiver a mais de 20% da entrada, a operação fica fora. "
            "Senão o stop vai para 20% e o alvo para 40%.\n"
            "- **Tamanho:** valor em risco ÷ distância do stop (padrão 0,30% do patrimônio, teto de 5%).\n"
            "- **Saída:** stop fixo até o alvo (sem zero a zero). No 2:1 vende o capital investido e devolve para a "
            "renda fixa; o lucro que sobra fica até a empresa deixar de ser boa ou o valuation ficar insustentável.\n\n"
            "**O reteste de dez/2026 com estas regras** (documento do Plínio): no Brasil o método ficou perto ou "
            "abaixo do CDI, e o resultado seguiu o mercado. O stop foi acionado em cerca de 45% das operações, acima "
            "dos 35% esperados. Use como triagem para olhar o gráfico, não como sinal automático.")


def _aba_decisao() -> None:
    import macro as mac
    import ibov_ciclo

    _secao_placar()
    try:
        with st.spinner("Reunindo os indicadores…"):
            p = _prever_cache()
            dados = st.session_state.get("macro")
            if dados is None:
                dados = mac.buscar_macro()
                st.session_state.macro = dados
            mat = ibov_ciclo.buscar_maturidade()
    except Exception as e:  # noqa: BLE001
        st.warning(f"Painel indisponível agora: {e}")
        return

    g, b = dados.get("global", {}), dados.get("brasil", {})
    est = _estados_macro(g, b)
    conv = {"alivia": "fav", "aperta": "atn", "neutro": "neu", None: "inf"}
    v = lambda node: (node or {}).get("valor")
    fm = lambda x, nd=1: ("—" if x is None else f"{x:,.{nd}f}".replace(",", "X").replace(".", ",").replace("X", "."))
    be, ds, es = p.get("banda_exposicao") or {}, (p.get("desconto") or {}), (p.get("estado") or {})
    corpo = st.expander("Contexto: os outros indicadores (não entram no placar)")
    # Cartões guardados: o estudo de 12/2026 não achou apoio para usá-los como sinal.
    # Para reativar um, basta tirar o nome daqui.
    cartoes_guardados = {"Ibov × tendência (z)", "Selic: direção em 6 meses", "Risco-país",
                         "Distância da média de 200 semanas", "Tempo desde o fundo recente",
                         "Nota do cenário"}

    def grupo(titulo, cards):
        # sem verde/vermelho: aqui é só contexto, o veredito é o do placar
        cards = [(c[0], c[1], "inf", c[3]) for c in cards if c[0] not in cartoes_guardados]
        if not cards:
            return
        with corpo:
            st.markdown(f'<div class="ciano-label" style="margin-top:14px;">{titulo}</div>', unsafe_allow_html=True)
            _linha_cards(cards)

    # --- 1) Preço do Ibov ---------------------------------------------------
    z = be.get("z")
    if z is None:
        ez, fz = "inf", "Sem leitura de preço agora."
    elif z > 1.5:
        ez, fz = "atn", "Ibov esticado acima da tendência. Historicamente, zona de atenção."
    elif z < -1.5:
        ez, fz = "fav", "Desconto profundo. Aqui comprar e segurar costumou bater o CDI."
    else:
        ez, fz = "neu", "Ibov perto da tendência, sem extremo para nenhum lado."
    ate = ds.get("queda_ate_profundo_pct")
    prof = ds.get("nivel_profundo_pts")
    qt = mat.get("queda_desde_topo")
    # Só o nível 3 (desconto profundo, z < -1,5) teve respaldo nos dados; os níveis 1 e 2 saíram.
    if z is None:
        nivel3, tx_niv = "—", "Sem leitura de preço agora."
    elif z < -1.5:
        nivel3, tx_niv = "Ativo", "O único nível de desconto em que comprar e segurar costumou bater o CDI."
    else:
        falta = "" if (ate is None or not prof) else f" Começa em {fm(prof / 1000)} mil pontos ({fm(ate)}%)."
        nivel3, tx_niv = "Não", "Ainda não há desconto profundo." + falta
    grupo("1 · Preço do Ibovespa", [
        ("Desconto profundo (nível 3)", nivel3, "inf", tx_niv),
        ("Queda desde o topo", "—" if qt is None else f"{fm(qt)}%", "inf",
         "Quanto o Ibov já devolveu do último pico."),
    ])

    # --- 2) Juros -----------------------------------------------------------
    ciclo = es.get("ciclo_selic")
    try:
        import preditor
        _ss = preditor._painel()["selic"].dropna()
        d6 = float(_ss.iloc[-1] - _ss.iloc[-7])
    except Exception:  # noqa: BLE001
        d6 = None
    # Favorável só se a Selic caiu E o Focus ainda espera queda; senão o ciclo pode estar acabando.
    if ciclo == "subindo":
        ec = "atn"
    elif ciclo == "cortando":
        ec = "fav" if est.get("selic_dir") == "alivia" else "neu"
    else:
        ec = "neu"
    ntnb = v(b.get("ntnb_10a"))
    d6t = "" if d6 is None else f" ({fm(d6, 2)} pp em 6m)"
    grupo("2 · Juros", [
        ("Selic: direção em 6 meses", f"{fm(es.get('selic'), 2)}%{d6t}", ec,
         {"cortando": "Vem caindo, mas o Focus não espera mais cortes: o ciclo pode estar acabando."
          if est.get("selic_dir") != "alivia" else "Vem caindo e o Focus espera mais cortes: ajuda a bolsa.",
          "subindo": "Banco Central subindo juros: pesa sobre a bolsa."}.get(ciclo, "Selic parada.")),
        ("Selic esperada (Focus)", f"{fm(v(b.get('focus_selic')), 2)}%", conv.get(est.get("selic_dir"), "inf"),
         "Mercado espera Selic menor à frente: ajuda." if est.get("selic_dir") == "alivia" else
         "Mercado espera Selic maior à frente: pesa." if est.get("selic_dir") == "aperta" else
         "Mercado espera Selic parecida com a de hoje."),
        ("Juro real esperado", f"{fm(v(b.get('juro_real_ex_ante')))}%", conv.get(est.get("juro_real"), "inf"),
         "Juro real alto segura a economia e comprime o valuation."),
        ("NTN-B 10 anos", f"{fm(ntnb, 2)}%", "inf",
         "Juro longo real. Quanto mais alto, mais a renda fixa concorre com a bolsa."),
    ])

    # --- 3) Risco, fluxo e fiscal ------------------------------------------
    r_at, r_d12, r_pct = _risco_pais_decisao()
    if r_at is None:
        er, fr_ = "inf", "Risco-país indisponível agora."
    else:
        er = "atn" if (r_d12 or 0) > 25 else "fav" if (r_d12 or 0) < -25 else "neu"
        fr_ = (f"{'Subiu' if (r_d12 or 0) > 0 else 'Caiu'} {fm(abs(r_d12 or 0), 0)} pts em 12 meses. "
               f"Nível mais alto que {fm(r_pct, 0)}% da história desde 1994.")
    grupo("3 · Risco, fluxo e fiscal", [
        ("Risco-país", "—" if r_at is None else fm(r_at, 0), er, fr_),
        ("Dívida / PIB", f"{fm(v(b.get('divida_pib')))}%", conv.get(est.get("divida"), "inf"),
         "Dívida alta mantém o risco fiscal no radar."),
        ("Dólar no ano", "—" if (g.get("dolar_real") or {}).get("var_ano") is None
         else f"{fm(g['dolar_real']['var_ano'])}%", conv.get(est.get("dolar"), "inf"),
         "Real forte sugere entrada de dinheiro estrangeiro. Real fraco, saída."),
        ("Diferença de juros (BR − EUA)", f"{fm(v(g.get('carry_real')))} pp", conv.get(est.get("carry"), "inf"),
         "Prêmio de juro real por ficar no real em vez do dólar."),
    ])

    # --- 4) Ciclo (média de 200 semanas e tempo desde o fundo) ----------------
    ciclo_cards = []
    try:
        dist, p75 = mat["dist_atual"], mat.get("p75") or 40
        ed = "atn" if dist > p75 else "neu" if dist > 0 else "fav"
        ciclo_cards.append((
            "Distância da média de 200 semanas", f"{dist:+.0f}%".replace(".", ","), ed,
            ("Zona de topo: mais esticado que 75% da história." if ed == "atn" else
             "Acima da média, ainda sem esticar demais." if ed == "neu" else "Abaixo da média: zona de fundo.")
            + f" Esticado a partir de +{p75:.0f}%."))
        d_ciclo = ibov_ciclo.buscar_ciclo_ibov()
        legs = [lg for lg in (d_ciclo.get("legs") or []) if lg.get("tipo") == "alta" and lg.get("meses")]
        serie_c = d_ciclo.get("serie") or []
        if legs and serie_c:
            import statistics as _st
            ini = legs[-1]["de"]
            meses = (int(serie_c[-1]["data"][:4]) - int(ini[:4])) * 12 + (int(serie_c[-1]["data"][5:7]) - int(ini[5:7]))
            tip, rec = int(_st.median([lg["meses"] for lg in legs])), int(max(lg["meses"] for lg in legs))
            et = "atn" if meses >= rec else "neu" if meses > tip else "fav"
            ciclo_cards.append((
                "Tempo desde o fundo recente", f"{meses} meses", et,
                f"Uma alta típica dura {tip} meses e a mais longa durou {rec}."))
    except Exception:  # noqa: BLE001
        pass
    if ciclo_cards:
        grupo("4 · Ciclo do Ibovespa", ciclo_cards)

    # --- 5) As quatro alavancas (da aba Ciclos) ---------------------------------
    alav_cards = []
    try:
        viv = _cenarios_dados_vivos()
        base = json.loads(DATA_CICLOS.read_text(encoding="utf-8"))
        hoje = next((e for e in base.get("episodios", []) if e["id"] == "2022-hoje"), {})
        al = hoje.get("alavancas", {})
        mapa = {"verde": "fav", "amarelo": "neu", "vermelho": "atn"}
        k = lambda chave: mapa.get((chave or "").split("-")[0], "inf")
        lc, lv, _ld = _alavanca_lucro(_lucro_ibov_agregado())
        alav_cards.append(("Lucro das empresas (5 anos)", lv, k(lc),
                           "Crescimento do lucro da empresa típica. Acima da inflação é ganho real."))
        if viv.get("pl_grande") and viv.get("pl_small"):
            alav_cards.append(("P/L: grandes × small", f"{viv['pl_grande']:.1f}x × {viv['pl_small']:.1f}x".replace(".", ","),
                               k(al.get("multiplo")),
                               "P/L menor é mais barato. Hoje o P/L menor está nas "
                               + ("small caps." if viv["pl_small"] < viv["pl_grande"] else "grandes.")))
        elif viv.get("pl"):
            alav_cards.append(("P/L do mercado", f"{viv['pl']:.1f}x".replace(".", ","), k(al.get("multiplo")),
                               "Quantos anos de lucro você paga pelo mercado."))
        fc, fv, _fd = _alavanca_fluxo(_fluxo_estrangeiro_atual())
        alav_cards.append(("Fluxo estrangeiro", fv, k(fc), "Saldo na B3 no ano e nas últimas semanas. Entrada acompanha alta no mesmo mês, mas não garante a seguinte."))
    except Exception:  # noqa: BLE001
        pass
    if alav_cards:
        grupo("5 · Lucro, múltiplo e fluxo", alav_cards)

    # --- 6) Bolsa × renda fixa e nota --------------------------------------
    sp = v(b.get("spread_ey_ntnb"))
    sc = float(p["score"]) if p.get("score") is not None else None
    en = "fav" if (sc is not None and sc >= 68) else "atn" if (sc is not None and sc < 45) else "neu"
    grupo("6 · Valor relativo e nota do cenário", [
        ("Bolsa × NTN-B (prêmio)", "—" if sp is None else f"{sp:+.1f} pp".replace(".", ","), conv.get(est.get("spread"), "inf"),
         "Quanto o lucro da bolsa rende acima da renda fixa real. Positivo, bolsa barata no relativo."),
        ("Nota do cenário", "—" if sc is None else f"{sc:.0f} / 100", en,
         str(p.get("banda_texto", "")) + " Funciona como termômetro de desconto."),
    ])
    st.caption("Os estudos ficam nas abas Macro e Ciclos.")


def _aba_preditivo() -> None:
    st.markdown('<div class="ciano-label">Ibovespa — leitura de hoje</div>', unsafe_allow_html=True)
    st.caption("Não prevê topo nem fundo: mede a assimetria do Ibovespa com dados desde 1994. "
               "É um sinal de apoio, não uma ordem.")
    try:
        with st.spinner("Calculando a leitura do ciclo…"):
            p = _prever_cache()
    except Exception as e:  # noqa: BLE001
        st.warning(f"Leitura preditiva indisponível agora: {e}")
        return

    _resumo_hoje(p)

    st.caption("Os detalhes e os estudos ficam nas seções abaixo. Abra só o que quiser.")
    with st.expander("Nota do cenário e leitura detalhada"):
        _bloco_preditor(p)
    with st.expander("Laboratório: simular a regra de reduzir e voltar a comprar"):
        _laboratorio_banda(p)
    with st.expander("Estratégia: ficar no CDI e comprar só no desconto profundo"):
        _secao_estrategia_desconto(p)
    with st.expander("Comprar com desconto e segurar × CDI"):
        _secao_desconto(p.get("desconto"))
    with st.expander("Os drivers ainda movem o Ibovespa?"):
        _secao_correlacoes(p.get("correlacoes"))
    with st.expander("Quanto confiar na nota?"):
        _secao_validacao(p.get("validacao"))
    with st.expander("Registro ao vivo (o teste de verdade)"):
        _secao_registro(p.get("registro"))

    st.caption("Leitura educacional de estrutura de mercado, não recomendação de compra ou venda.")


def _aba_ciclo() -> None:
    st.markdown('<div class="ciano-label">Ciclo do Ibovespa</div>', unsafe_allow_html=True)
    st.caption("A história do Ibovespa com os fatos que a moveram. **Passe o mouse** nos pontos "
               "coloridos para ver o que aconteceu (juros, guerras, inflação, erros, crises) e "
               "**clique** para fixar o detalhe. Faixas verdes = altas, vermelhas = baixas, com a "
               "duração e a variação de cada ciclo. Série do ^BVSP (Yahoo), escala log.")
    with st.spinner("Carregando o histórico do Ibovespa…"):
        d = ibov_ciclo.buscar_ciclo_ibov()
        mat = ibov_ciclo.buscar_maturidade()
    if d.get("erro"):
        st.warning(d["erro"])
        return

    try:
        periodo = st.segmented_control("Período", list(_PERIODOS_CICLO.keys()),
                                       default="Tudo", label_visibility="collapsed")
    except Exception:  # noqa: BLE001  (Streamlit antigo sem segmented_control)
        periodo = st.radio("Período", list(_PERIODOS_CICLO.keys()), horizontal=True,
                           label_visibility="collapsed")
    periodo = periodo or "Tudo"

    ok, evento = _grafico_ciclo_interativo(d, periodo)
    if not ok:
        _grafico_ciclo(d)
    elif evento:
        _card_evento_fixado(evento)
    _bloco_maturidade(d, mat)

    st.caption("Leitura educacional de estrutura de mercado, não recomendação.")


def _barra_maturidade(grad: str, marcos: list, voce_frac: float, voce_label: str, voce_cor: str) -> str:
    def _m(frac, label):
        return (f'<div style="position:absolute;left:{frac * 100:.1f}%;top:20px;transform:translateX(-50%);'
                f'text-align:center;font-size:0.70rem;line-height:1.4;color:#64748B;'
                f'font-weight:500;white-space:nowrap;">'
                f'<div style="width:1px;height:12px;background:#CBD5E1;margin:0 auto 5px;"></div>{label}</div>')
    barra = (f'<div style="position:relative;height:14px;border-radius:999px;overflow:hidden;'
             f'background:linear-gradient(90deg,{grad});box-shadow:inset 0 0 0 1px rgba(11,31,42,.05);"></div>')
    voce = (f'<div style="position:absolute;left:{min(max(voce_frac * 100, 2), 98):.1f}%;top:-40px;'
            f'transform:translateX(-50%);text-align:center;white-space:nowrap;">'
            f'<div style="font-size:0.60rem;font-weight:700;letter-spacing:0.10em;text-transform:uppercase;'
            f'color:{voce_cor};opacity:.72;">você está aqui</div>'
            f'<div style="font-size:0.98rem;font-weight:800;color:{voce_cor};line-height:1.15;">{voce_label}</div>'
            f'<div style="color:{voce_cor};font-size:0.72rem;line-height:1;margin-top:1px;">▾</div></div>')
    return (f'<div style="position:relative;margin:54px 0 70px;">{barra}'
            + "".join(_m(f, lbl) for f, lbl in marcos) + voce + "</div>")


def _bloco_maturidade(d: dict, mat: dict) -> None:
    """Maturidade por dois eixos (esticamento MM200 + tempo desde o fundo maior) + anatomia."""
    if mat and not mat.get("erro") and mat.get("meses_desde_fundo"):
        st.markdown('<div class="ciano-label" style="margin-top:14px;">⏳ Maturidade da alta atual</div>',
                    unsafe_allow_html=True)

        # Eixo 1 — esticamento (distância da MM200 semanal)
        dist, p75 = mat["dist_atual"], mat["p75"]
        lo, hi = -35.0, max(dist + 8, 85.0)
        def fr(x):
            return max(0.0, min(1.0, (x - lo) / (hi - lo)))
        z0, z1 = fr(0) * 100, fr(p75) * 100
        grad1 = (f"#22C55E 0%,#22C55E {z0:.1f}%,#EAB308 {z0:.1f}%,#EAB308 {z1:.1f}%,"
                 f"#EF4444 {z1:.1f}%,#EF4444 100%")
        marcos1 = [(fr(0), "MM200<br>(0%)"), (fr(p75), f"esticado<br>p75 +{p75:.0f}%")]
        cor1 = "#DC2626" if dist > p75 else "#B45309" if dist > 0 else "#15803D"
        qd = mat.get("queda_desde_topo")
        qd_txt = f' · já {qd:+.0f}% do topo de 12m' if qd is not None and qd < 0 else ''
        st.markdown('<div style="font-size:0.82rem;font-weight:700;margin-bottom:2px;">Esticamento — '
                    f'distância da média de 200 semanas{qd_txt}</div>', unsafe_allow_html=True)
        st.markdown(_barra_maturidade(grad1, marcos1, fr(dist), f"{dist:+.0f}%", cor1),
                    unsafe_allow_html=True)

        # Eixo 2 — tempo desde o FUNDO MENOR recente (último pivô de baixa mensal),
        # comparado à duração TÍPICA de uma alta (mais fácil de acompanhar que o
        # fundo secular da Covid). Cai no fundo maior se não houver pivôs.
        import statistics as _st
        serie = d.get("serie") or []
        legs = d.get("legs") or []
        altas_legs = [lg for lg in legs if lg.get("tipo") == "alta" and lg.get("meses")]
        altas = [lg["meses"] for lg in altas_legs]

        def _meses_iso(a, b):  # a,b = "YYYY-MM..."
            return (int(b[:4]) - int(a[:4])) * 12 + (int(b[5:7]) - int(a[5:7]))

        # Fundo recente = início da ÚLTIMA perna de alta (pivô confirmado, sem efeito
        # de borda), coerente com o "+92% desde jun/2022" do gráfico.
        if altas_legs and serie:
            fd = altas_legs[-1]["de"][:7]
            meses = _meses_iso(altas_legs[-1]["de"], serie[-1]["data"])
            im, ix = int(_st.median(altas)), int(max(altas))
            rot_fundo = f"fundo recente ({fd})"
        else:  # fallback: fundo maior
            meses, im, ix = mat["meses_desde_fundo"], mat["inter_med"], mat["inter_max"]
            rot_fundo = f"último fundo maior ({mat['fundo_atual']['data']})"
        hi2 = max(meses * 1.1, (ix or meses) * 1.15)
        def fr2(x):
            return max(0.0, min(1.0, x / hi2)) if hi2 else 0.0
        t0, t1 = fr2(im) * 100, fr2(ix) * 100
        grad2 = (f"#22C55E 0%,#22C55E {t0:.1f}%,#EAB308 {t0:.1f}%,#EAB308 {t1:.1f}%,"
                 f"#EF4444 {t1:.1f}%,#EF4444 100%")
        marcos2 = [(fr2(im), f"alta típica<br>{im}m"), (fr2(ix), f"alta recorde<br>{ix}m")]
        cor2 = "#DC2626" if meses >= ix else "#B45309" if meses > im else "#15803D"
        st.markdown('<div style="font-size:0.82rem;font-weight:700;margin-bottom:2px;">Tempo — meses '
                    f'desde o {rot_fundo}</div>', unsafe_allow_html=True)
        st.markdown(_barra_maturidade(grad2, marcos2, fr2(meses), f"{meses}m", cor2),
                    unsafe_allow_html=True)

        # Síntese
        ze = "zona de topo" if dist > p75 else "neutro" if dist > 0 else "zona de fundo"
        lt = ("acima do recorde de uma alta" if meses >= ix
              else "perto da duração recorde" if meses > im
              else "dentro do tempo típico de uma alta")
        st.markdown(
            f"**Preço:** Ibov **{dist:+.0f}%** da MM200 — {ze}.  \n"
            f"**Tempo:** **{meses}m** desde o fundo recente — {lt} (alta típica {im}m, recorde {ix}m)."
        )


def _bloco_gatilhos(mat: dict) -> None:
    """⚠️ O que derruba daqui — gatilhos de queda monitoráveis, com número ao vivo
    e limiar de alerta. Canal fiscal → juro (NTN-B) → risco (CDS) → câmbio."""
    import cambio as cmb
    import macro as mac

    cds = dol_var = ntnb = None
    try:
        a = (cmb.buscar_cambio() or {}).get("atual", {})
        cds, dol_var = a.get("cds"), a.get("dolar_var_ano")
    except Exception:  # noqa: BLE001
        pass
    try:
        b = (mac.buscar_macro() or {}).get("brasil", {})
        ntnb = (b.get("ntnb_10a") or {}).get("valor")
    except Exception:  # noqa: BLE001
        pass

    st.markdown('<div class="ciano-label" style="margin-top:16px;">⚠️ O que derruba daqui</div>',
                unsafe_allow_html=True)
    st.caption("Gatilhos monitoráveis do canal fiscal → juro → risco → câmbio. Cada um tem um número "
               "de hoje e um limiar de alerta. Não é previsão — é um painel de vigilância.")

    cards = ""
    if cds is not None:
        cor = "vermelho" if cds > 160 else "amarelo" if cds > 130 else "verde"
        cards += _card_alavanca(
            "Prêmio de risco · CDS 5a", cor, f"{cds:.0f} bps",
            "Dispara se sair de <130 para >160 bps. O CDS é o driver dominante do dólar (corr ~0,80).")
    if ntnb is not None:
        cor = "vermelho" if ntnb > 8 else "amarelo" if ntnb > 7 else "verde"
        cards += _card_alavanca(
            "Custo de oportunidade · NTN-B 10a", cor, f"{ntnb:.2f}%",
            "Dispara se a real longa passar de 8%. É o custo de oportunidade do valuation: sobe, o P/L justo cai.")
    if dol_var is not None:
        cor = "vermelho" if dol_var > 8 else "amarelo" if dol_var > 0 else "verde"
        cards += _card_alavanca(
            "Câmbio · USD/BRL no ano", cor, f"{dol_var:+.0f}%",
            "Real fraco com o CDS abrindo junto = fuga de capital. Estrangeiro saindo derruba o Ibov rápido.")
    if mat and mat.get("dist_atual") is not None:
        dist, p75 = mat["dist_atual"], mat.get("p75") or 40
        cor = "vermelho" if dist > p75 else "amarelo" if dist > 0 else "verde"
        qd = mat.get("queda_desde_topo")
        extra = f" · já {qd:+.0f}% do topo" if qd is not None and qd < 0 else ""
        cards += _card_alavanca(
            "Maturidade · esticamento MM200", cor, f"{dist:+.0f}%{extra}",
            f"Choque fiscal pega a bolsa cara e madura (topos passaram de +{p75:.0f}%). Margem de ciclo menor.")

    if cards:
        st.markdown(f'<div style="display:flex;flex-wrap:wrap;gap:12px;">{cards}</div>',
                    unsafe_allow_html=True)
    else:
        st.info("Gatilhos indisponíveis (abra as abas Câmbio/Macro uma vez para carregar CDS e NTN-B).")
    st.caption("🟢 tranquilo · 🟡 atenção · 🔴 gatilho ativo. A cadeia: fiscal sem âncora → juro (NTN-B) "
               "sobe e CDS abre → dólar dispara → BC aperta → múltiplo comprime. Fontes: "
               "worldgovernmentbonds (CDS), BCB (NTN-B), Yahoo (USD/BRL).")


DATA_CICLOS = Path(__file__).resolve().parent / "data" / "ciclos_historicos.json"
_COR_ALAVANCA = {"verde": "#22C55E", "amarelo": "#EAB308", "vermelho": "#EF4444"}
_EMOJI_ALAVANCA = {"verde": "🟢", "amarelo": "🟡", "vermelho": "🔴"}


def _cor_alavanca(chave: str) -> str:
    return _COR_ALAVANCA.get((chave or "").split("-")[0], "#64748B")


def _emoji_alavanca(chave: str) -> str:
    return _EMOJI_ALAVANCA.get((chave or "").split("-")[0], "⚪")


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _cenarios_dados_vivos() -> dict:
    """Puxa os números de HOJE das 4 alavancas: P/L, dispersão small×large, juro."""
    out = {"pl": None, "ey": None, "pl_grande": None, "pl_small": None,
           "selic": None, "juro_real": None}
    try:
        import fundamentus_scraper as fs
        df = fs.baixar_tabela_fundamentus()
        r = fs.pl_agregado_ponderado(df)
        out["pl"], out["ey"] = r.get("valor"), r.get("earnings_yield")
        pl = pd.to_numeric(df["p_l"], errors="coerce")
        liq = pd.to_numeric(df["liquidez"], errors="coerce")
        val = (pl > 0) & (pl < 30) & (liq > 0)
        d = pd.DataFrame({"pl": pl[val], "liq": liq[val],
                          "ticker": df["ticker"][val]}).sort_values("liq", ascending=False)
        grandes = d.head(40)
        smalls = d[(d["liq"] > 50000) & (~d["ticker"].isin(grandes["ticker"]))]
        out["pl_grande"] = float(grandes["pl"].median())
        if len(smalls):
            out["pl_small"] = float(smalls["pl"].median())
    except Exception:  # noqa: BLE001
        pass
    try:
        import macro as mac
        b = mac.buscar_macro().get("brasil", {})

        def _val(x):
            return x.get("valor") if isinstance(x, dict) else x
        out["selic"], out["juro_real"] = _val(b.get("selic")), _val(b.get("juro_real_ex_ante"))
    except Exception:  # noqa: BLE001
        pass
    return out


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _referencias_longas() -> dict:
    """Médias de 20 anos (Selic e IPCA) para servir de régua nos cards."""
    try:
        import macro
        return {"selic_20a": macro.selic_media(20), "ipca_20a": macro.ipca_media(20)}
    except Exception:  # noqa: BLE001
        return {"selic_20a": None, "ipca_20a": None}


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def _lucro_ibov_agregado() -> dict:
    """Crescimento de lucro do Ibov (5a), para a alavanca Lucro virar data-driven."""
    try:
        import crescimento
        import indices_b3
        ibov = indices_b3.componentes("IBOV").get("tickers", [])
        return crescimento.crescimento_agregado(ibov) if ibov else {}
    except Exception:  # noqa: BLE001
        return {}


@st.cache_data(ttl=3600, show_spinner=False)
def _fluxo_estrangeiro_atual() -> dict:
    try:
        import fluxo_b3
        return (fluxo_b3.buscar_fluxo() or {}).get("atual") or {}
    except Exception:  # noqa: BLE001
        return {}


def _alavanca_fluxo(a: dict):
    """(cor, valor, descrição) da alavanca Fluxo = fluxo ESTRANGEIRO ao vivo (B3,
    à vista D+2). O fluxo interno não entra aqui: ele é função do juro (alavanca Juro)."""
    no_ano = a.get("no_ano")   # R$ milhões, positivo = entrada
    mm21 = a.get("mm21")       # média dos últimos ~21 pregões
    ano = a.get("ano")
    if no_ano is None:
        return "amarelo", "Estrangeiro s/ dado", ["Fluxo estrangeiro indisponível (B3)."]
    bi = no_ano / 1000
    entrando_ano = no_ano >= 0
    entrando_rec = (mm21 or 0) >= 0
    if entrando_ano and entrando_rec:
        cor = "verde"
    elif not entrando_ano and not entrando_rec:
        cor = "vermelho"
    else:
        cor = "amarelo"
    sinal = "+" if bi >= 0 else "−"
    val = f"{sinal}R$ {abs(bi):.0f} bi no ano"
    desc = [f"Estrangeiro na B3 · até {a.get('ultima_data', '—')}"]
    return cor, val, desc


def _alavanca_lucro(ag: dict):
    """(cor, valor, descrição) da alavanca Lucro a partir do crescimento agregado."""
    cagr = (ag or {}).get("lucro_cagr_mediano")
    caindo = (ag or {}).get("pct_caindo")
    if cagr is None:
        return "amarelo", "s/ dado", "Crescimento de lucro indisponível agora (Yahoo)."
    if cagr >= 5 and (caindo or 0) < 45:
        cor = "verde"
    elif cagr < 0 or (caindo or 0) >= 60:
        cor = "vermelho"
    else:
        cor = "amarelo"
    val = f"{cagr:+.0f}%/a"
    desc = ["Crescimento da empresa típica (5 anos)"]
    if caindo is not None:
        desc.append(f"{caindo:.0f}% encolheram (Vale, Petrobras)")
    return cor, val, desc


# Status discreto (bolinha + rótulo) por sinal — mantém os cards visualmente uniformes.
_STATUS_ALAVANCA = {
    "verde": ("Favorável", "#16A34A"),
    "amarelo": ("Neutro", "#D97706"),
    "vermelho": ("Pressão", "#DC2626"),
}


def _status_alavanca(chave: str):
    return _STATUS_ALAVANCA.get((chave or "").split("-")[0])


def _card_alavanca(nome: str, cor_chave: str, valor: str, desc: str) -> str:
    status = _status_alavanca(cor_chave)
    if status:
        rot, cor_dot = status
        chip = (f'<span style="display:inline-flex;align-items:center;gap:5px;font-size:0.64rem;'
                f'font-weight:600;color:#64748B;letter-spacing:.02em;">'
                f'<span style="width:7px;height:7px;border-radius:50%;background:{cor_dot};"></span>'
                f'{html.escape(rot)}</span>')
    else:
        chip = ""
    # desc pode ser uma string ou uma lista de linhas (uma informação por linha)
    linhas = desc if isinstance(desc, (list, tuple)) else [desc]
    desc_html = "".join(
        f'<div style="font-size:0.72rem;color:#475569;line-height:1.5;">{html.escape(str(l))}</div>'
        for l in linhas if l)
    return (
        f'<div style="flex:1 1 210px;min-width:190px;background:{COR_CARD};'
        f'border:1px solid {COR_BORDA};border-top:3px solid {COR_NAVY};border-radius:10px;padding:13px 15px;'
        f'box-shadow:0 1px 2px rgba(19,34,74,.05);">'
        f'<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:3px;">'
        f'<span style="font-size:0.68rem;letter-spacing:.05em;text-transform:uppercase;color:#64748B;font-weight:700;">{html.escape(nome)}</span>'
        f'{chip}</div>'
        f'<div style="font-size:1.2rem;font-weight:800;color:{COR_INK};margin:2px 0 5px;letter-spacing:-.01em;">{html.escape(valor)}</div>'
        f'{desc_html}</div>'
    )


def _caixa_insights(frases: list) -> None:
    """Caixinha de 'insights da tela': 1-3 observações por regra sobre o que está nos dados."""
    frases = [f for f in frases if f]
    if not frases:
        return
    itens = "".join(f'<li style="margin-bottom:5px;color:#132244;">{html.escape(f)}</li>' for f in frases)
    st.markdown(
        '<div style="background:#ECF8FA;border:1px solid #CDEBF0;border-left:3px solid #3FD0E0;'
        'border-radius:12px;padding:12px 16px;margin:4px 0 16px;">'
        '<div style="font-size:0.7rem;letter-spacing:.12em;text-transform:uppercase;color:#00586A;'
        'margin-bottom:6px;font-weight:700;">💡 Insights da tela</div>'
        f'<ul style="margin:0;padding-left:18px;font-size:0.9rem;line-height:1.55;">{itens}</ul></div>',
        unsafe_allow_html=True,
    )


_UNIVERSOS_LUCRO = {"Ibovespa": "IBOV", "Small Caps": "SMLL"}


def _fmt_bi(v: float) -> str:
    return f"R$ {v / 1e9:,.1f} bi".replace(",", "@").replace(".", ",").replace("@", ".")


def _card_veredito_lucro(titulo: str, serie: list, anos: list) -> str:
    atual = serie[-1] if serie else 0.0
    var = None if len(serie) < 2 or serie[-2] == 0 else (serie[-1] / serie[-2] - 1) * 100
    if var is None:
        cor, seta, rot = "#64748B", "", "s/ base"
    elif var >= 0:
        cor, seta, rot = "#16A34A", "▲", f"+{var:.0f}% vs {anos[-2]}"
    else:
        cor, seta, rot = "#DC2626", "▼", f"{var:.0f}% vs {anos[-2]}"
    return (
        f'<div style="flex:1 1 220px;min-width:200px;background:{COR_CARD};'
        f'border:1px solid {COR_BORDA};border-top:3px solid {COR_NAVY};border-radius:10px;padding:14px 16px;">'
        f'<div style="font-size:0.68rem;letter-spacing:.05em;text-transform:uppercase;color:#64748B;font-weight:700;">{html.escape(titulo)} ({anos[-1]})</div>'
        f'<div style="font-size:1.35rem;font-weight:800;color:{COR_INK};margin:3px 0 2px;">{_fmt_bi(atual)}</div>'
        f'<div style="font-size:0.82rem;font-weight:700;color:{cor};">{seta} {rot}</div></div>'
    )


def _grafico_lucros(res: dict, universo: str) -> bool:
    try:
        import plotly.graph_objects as go
    except Exception:  # noqa: BLE001
        return False
    anos = [str(a) for a in res["anos"]]
    ebit = [v / 1e9 for v in res["ebit"]]
    lucro = [v / 1e9 for v in res["lucro"]]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=anos, y=ebit, name="EBIT", marker_color="#0FA3B8",
                         hovertemplate="EBIT %{x}: R$ %{y:.1f} bi<extra></extra>"))
    fig.add_trace(go.Bar(x=anos, y=lucro, name="Lucro líquido", marker_color="#0B1F2A",
                         hovertemplate="Lucro %{x}: R$ %{y:.1f} bi<extra></extra>"))
    fig.update_layout(
        barmode="group", height=340, margin=dict(l=4, r=4, t=8, b=4),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color="#0B1F2A"),
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, title=None, font=dict(size=12)),
        hoverlabel=dict(bgcolor="#FFFFFF", bordercolor="#E2E8F2", font=dict(color="#0B1F2A", size=13)))
    fig.update_yaxes(showgrid=True, gridcolor="rgba(11,31,42,0.07)", ticksuffix=" bi",
                     tickfont=dict(color="#64748B", size=11), title=None, zeroline=False)
    fig.update_xaxes(tickfont=dict(color="#334155", size=12), title=None)
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    return True


def _aba_lucros() -> None:
    st.markdown('<div class="ciano-label">Resultados agregados da bolsa</div>', unsafe_allow_html=True)
    st.caption("Os lucros e o EBIT das empresas da bolsa, somados ano a ano, estão subindo ou caindo? "
               "Soma em R$ de uma **cesta fixa** (só empresas com série completa no período) — imune à "
               "distorção de base baixa. Fonte: balanços anuais (Yahoo Finance).")

    try:
        universo = st.segmented_control("Universo", list(_UNIVERSOS_LUCRO.keys()),
                                        default="Ibovespa", label_visibility="collapsed")
    except Exception:  # noqa: BLE001
        universo = st.radio("Universo", list(_UNIVERSOS_LUCRO.keys()), horizontal=True,
                            label_visibility="collapsed")
    universo = universo or "Ibovespa"
    idx = _UNIVERSOS_LUCRO[universo]

    import indices_b3
    import agregado_lucros as al
    tickers = indices_b3.componentes(idx).get("tickers", [])
    with st.spinner(f"Somando EBIT e lucro de {universo}…"):
        res = al.agregar(tickers)
    if res.get("erro") or not res.get("anos"):
        st.warning("Sem dados suficientes para montar o agregado agora.")
        return

    anos = res["anos"]
    cards = (_card_veredito_lucro("Lucro líquido", res["lucro"], anos)
             + _card_veredito_lucro("EBIT", res["ebit"], anos))
    st.markdown(f'<div style="display:flex;flex-wrap:wrap;gap:12px;margin-bottom:10px;">{cards}</div>',
                unsafe_allow_html=True)

    _grafico_lucros(res, universo)
    st.caption(f"Cesta fixa de **{res['n_cesta']} de {res['n_total']}** empresas do {universo} "
               f"com série completa de {anos[0]} a {anos[-1]}.")

    # leitura automática
    ve, vl = res.get("var_ebit"), res.get("var_lucro")
    if ve is not None and vl is not None:
        pico = max(range(len(anos)), key=lambda i: res["lucro"][i])
        txt_pico = (f" O lucro ainda está {(res['lucro'][-1]/res['lucro'][pico]-1)*100:+.0f}% "
                    f"em relação ao pico de {anos[pico]}." if pico != len(anos) - 1 else "")
        _caixa_insights([
            f"No último ano, o lucro do {universo} {'subiu' if vl>=0 else 'caiu'} "
            f"{vl:+.0f}% e o EBIT {'subiu' if ve>=0 else 'caiu'} {ve:+.0f}%.{txt_pico}",
            "EBIT acima do lucro indica que o resultado operacional é mais forte que o fundo "
            "(o que sobra é comido por juros/impostos/itens não-operacionais).",
        ])

    # --- por setor ---
    st.markdown('<div class="ciano-label" style="margin-top:14px;">Por setor — lucro no último ano e direção</div>',
                unsafe_allow_html=True)
    por = res.get("por_setor", {})

    def _seta(serie):
        if len(serie) < 2:
            return "—"
        a, b = serie[-2], serie[-1]
        emoji = "🟢" if b >= a else "🔴"
        # base positiva e variação "normal" -> mostra %. Base negativa/zero ou %
        # explosivo (distorção) -> mostra a variação em R$ (direção honesta).
        if a > 0 and abs(b / a - 1) < 1.5:
            return f"{emoji} {(b / a - 1) * 100:+.0f}%"
        return f"{emoji} {'+' if b >= a else '−'}R$ {abs(b - a) / 1e9:.0f} bi"
    linhas = []
    for setor, s in por.items():
        linhas.append({
            "Setor": setor, "Empresas": s["n"],
            "Lucro último ano": _fmt_bi(s["lucro"][-1]),
            "Lucro vs ano anterior": _seta(s["lucro"]),
            "EBIT último ano": _fmt_bi(s["ebit"][-1]),
            "EBIT vs ano anterior": _seta(s["ebit"]),
            "_ord": s["lucro"][-1],
        })
    linhas.sort(key=lambda r: r["_ord"], reverse=True)
    df = pd.DataFrame([{k: v for k, v in r.items() if k != "_ord"} for r in linhas])
    st.dataframe(df, hide_index=True, use_container_width=True)
    st.caption("Soma de cada setor (cesta fixa própria). Lucro líquido pode ser volátil por itens "
               "extraordinários; o EBIT mostra melhor a tendência operacional.")


def _aba_cenarios() -> None:
    st.markdown('<div class="ciano-label">Cenários — onde estamos no ciclo</div>', unsafe_allow_html=True)
    st.caption("As 4 alavancas que movem a bolsa (lucro, múltiplo, juro, fluxo), o estado de hoje "
               "e o case base histórico desde 1994. Decidir por analogia, não por previsão.")
    try:
        base = json.loads(DATA_CICLOS.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        st.error("Não consegui ler data/ciclos_historicos.json.")
        return

    viv = _cenarios_dados_vivos()
    hoje = next((e for e in base.get("episodios", []) if e["id"] == "2022-hoje"), {})
    alav = hoje.get("alavancas", {})

    # --- insights da tela (nível regra, sem IA) ---
    _ins = []
    _mat = ibov_ciclo.buscar_maturidade()
    if _mat and not _mat.get("erro") and _mat.get("meses_desde_fundo"):
        _ins.append(f"Esticamento: Ibov {_mat['dist_atual']:+.0f}% da média de 200 semanas "
                    f"({'zona de topo' if _mat['dist_atual'] > _mat.get('p75', 999) else 'ainda não esticado'}). "
                    "O tempo desde o fundo recente está detalhado abaixo.")
    if viv.get("selic") is not None:
        jr = f" (real ~{viv['juro_real']:.1f}%)" if viv.get("juro_real") is not None else ""
        _ins.append(f"Juro é a alavanca-mãe: Selic {viv['selic']:.1f}%{jr} — a direção dela decide entre o "
                    "caminho 2016-19 (alta) e o 2011-15 (travado).")
    if viv.get("pl_small") and viv.get("pl_grande"):
        _ins.append(f"O 'barato' está nas small caps: grandes ~{viv['pl_grande']:.1f}x vs "
                    f"small ~{viv['pl_small']:.1f}x.")
    _caixa_insights(_ins)

    # --- as 4 alavancas hoje ---
    st.markdown('<div class="ciano-label" style="margin-top:6px;">🎛️ As 4 alavancas hoje</div>',
                unsafe_allow_html=True)
    ref = _referencias_longas()
    pl_txt = f"P/L {viv['pl']:.1f}x" if viv.get("pl") else "P/L —"
    if viv.get("pl_small") and viv.get("pl_grande"):
        mult_desc = [f"Grandes: P/L médio {viv['pl_grande']:.1f}x hoje",
                     f"Small: P/L médio {viv['pl_small']:.1f}x hoje"]
    else:
        mult_desc = ["P/L ponderado por liquidez (Fundamentus)"]
    juro_txt = f"Selic {viv['selic']:.1f}%" if viv.get("selic") else "Selic —"
    juro_desc = [f"Juro real ~{viv['juro_real']:.1f}%"] if viv.get("juro_real") else []
    if ref.get("selic_20a") is not None:
        juro_desc.append(f"Média 20 anos: {ref['selic_20a']:.1f}%")
    lucro_cor, lucro_val, _ = _alavanca_lucro(_lucro_ibov_agregado())
    lucro_desc = ["Crescimento ao ano (empresa típica)"]
    if ref.get("ipca_20a") is not None:
        lucro_desc.append(f"Inflação média 20a: {ref['ipca_20a']:.1f}%")
    fluxo_cor, fluxo_val, fluxo_desc = _alavanca_fluxo(_fluxo_estrangeiro_atual())
    cards = (
        _card_alavanca("Lucro (crescimento 5a)", lucro_cor, lucro_val, lucro_desc)
        + _card_alavanca("Múltiplo", alav.get("multiplo", ""), pl_txt, mult_desc)
        + _card_alavanca("Juro", alav.get("juro", ""), juro_txt, juro_desc)
        + _card_alavanca("Fluxo estrangeiro", fluxo_cor, fluxo_val, fluxo_desc)
    )
    st.markdown(f'<div style="display:flex;flex-wrap:wrap;gap:12px;">{cards}</div>', unsafe_allow_html=True)

    # --- case base histórico ---
    st.markdown('<div class="ciano-label" style="margin-top:16px;">📚 Case base — ciclos desde 1994</div>',
                unsafe_allow_html=True)
    dfh = pd.DataFrame([
        {"Período": e["periodo"], "Governo": e["governo"],
         "Lucro": _emoji_alavanca(e["alavancas"].get("lucro", "")),
         "Múlt.": _emoji_alavanca(e["alavancas"].get("multiplo", "")),
         "Juro": _emoji_alavanca(e["alavancas"].get("juro", "")),
         "Fluxo": _emoji_alavanca(e["alavancas"].get("fluxo", "")),
         "O que o Ibov fez depois": e.get("ibov_resumo") or e.get("ibov_desfecho", "")}
        for e in base.get("episodios", [])
    ])
    st.dataframe(dfh, hide_index=True, use_container_width=True)
    st.caption("🟢 a favor · 🟡 neutro · 🔴 contra. Padrão histórico: **nenhum bull secular com juro subindo** — "
               "a ignição foi sempre a Selic cedendo.")

    # Seção de ciclo (fundida aqui): onde estamos no ciclo por preço/tempo.
    st.markdown("<hr style='border:none;border-top:1px solid #E2E8F2;margin:22px 0 6px;'>", unsafe_allow_html=True)
    _aba_ciclo()

    # --- nota explicativa (todas as definições num lugar só) ---
    st.markdown("<hr style='border:none;border-top:1px solid #E2E8F2;margin:22px 0 6px;'>", unsafe_allow_html=True)
    with st.expander("ℹ️ Como ler esta aba (definições)"):
        s20 = ref.get("selic_20a")
        i20 = ref.get("ipca_20a")
        s20_txt = f"{s20:.1f}%" if s20 is not None else "~10%"
        i20_txt = f"{i20:.1f}%" if i20 is not None else "~6%"
        st.markdown(
            "**As 4 alavancas** são as forças que movem a bolsa. Cada card traz o número de hoje e uma "
            "régua para julgá-lo.\n\n"
            "- **Lucro** — crescimento do lucro da *empresa típica* do Ibov nos últimos 5 anos (mediana, "
            f"fonte Yahoo). A régua é a **inflação média de 20 anos** ({i20_txt} ao ano): crescer acima "
            "dela é ganho real. Hoje ~1/3 das empresas encolheu — concentrado nas commodities (Vale, Petrobras).\n"
            "- **Múltiplo** — P/L = preço dividido pelo lucro (quantos anos de lucro você paga). Mostramos "
            "a **mediana** de cada grupo: *grandes* = as 40 mais líquidas; *small* = as demais com liquidez. "
            "Filtramos P/L entre 0 e 30 (tira prejuízo e outliers). **Pode divergir do Oceans14**, que usa "
            "média ponderada por valor de mercado e um universo diferente — por isso os números não batem.\n"
            f"- **Juro** — Selic de hoje vs a **média de 20 anos** ({s20_txt}). *Juro real* = Selic descontada "
            "a inflação esperada. É a alavanca-mãe: puxa o múltiplo e o fluxo interno (Selic caindo migra "
            "renda fixa → bolsa).\n"
            "- **Fluxo estrangeiro** — saldo do investidor estrangeiro na B3 (mercado à vista, oficial D+2). "
            "O fluxo interno não entra aqui — ele é função do juro (alavanca Juro).\n\n"
            "**Case base** — cada ciclo da bolsa desde 1994, a leitura das 4 alavancas na época e o que o Ibov "
            "fez depois. Serve para decidir *por analogia*: a qual período passado o momento atual se parece.")


# Episódios históricos para ancorar a leitura dos gráficos de câmbio.
_EVENTOS_CAMBIO = [
    ("2015-09", "Crise fiscal 2015"),
    ("2020-03", "Covid 2020"),
    ("2022-10", "Eleição 2022"),
    ("2024-12", "Susto fiscal 2024"),
    ("2026-10", "Choque eleição 2026"),
]


def _anota_eventos(dfbase, campo: str, cor: str = "#94A3B8"):
    ev = pd.DataFrame([{"data": pd.to_datetime(d + "-01"), "label": t} for d, t in _EVENTOS_CAMBIO])
    ev = ev[ev["data"] >= dfbase["data"].min()]
    regua = alt.Chart(ev).mark_rule(color=cor, strokeDash=[3, 3], opacity=0.6).encode(x="data:T")
    txt = alt.Chart(ev).mark_text(
        angle=270, align="left", baseline="middle", dx=5, fontSize=9, color="#334155",
    ).encode(x="data:T", y=alt.value(10), text="label:N")
    return regua + txt


def _fmt_rs(v: float) -> str:
    return f"R$ {v:.2f}".replace(".", ",")


def _pt(v: float, casas: int = 1, sinal: bool = False) -> str:
    return (f"{v:+.{casas}f}" if sinal else f"{v:.{casas}f}").replace(".", ",").replace("-", "−")


def _bloco_preco_justo_dolar(a: dict) -> None:
    """Régua do preço justo do dólar: PPC (ao vivo) → modelos de fundamentos → dólar de hoje."""
    import cambio as cmb

    vj = cmb.carregar_valor_justo()
    modelos = [m for m in vj.get("modelos", []) if m.get("valor")]
    dolar = a.get("dolar")
    ppc = a.get("ppc") or {}
    p19, p17 = ppc.get("base_2019"), ppc.get("base_2017")

    st.markdown('<div class="ciano-label" style="margin-top:14px;">💲 Preço justo do dólar — três réguas</div>',
                unsafe_allow_html=True)
    st.caption("Não existe um único preço justo: cada régua soma uma camada. A diferença entre a última régua "
               "e o dólar de hoje é o prêmio de risco que o mercado cobra do Brasil.")

    lo = min(m["valor"] for m in modelos) if modelos else None
    hi = max(m["valor"] for m in modelos) if modelos else None
    pr_lo, pr_hi = cmb.premio_sobre_justo(dolar, hi), cmb.premio_sobre_justo(dolar, lo)

    cards = _card_alavanca(
        "1 · Só inflação (PPC)", "",
        _fmt_rs(p19) if p19 else "—",
        [f"dólar de dez/2019 ({_fmt_rs(ppc['dolar_2019'])}) corrigido pela diferença IPCA × CPI"
         if ppc.get("dolar_2019") else "dólar de dez/2019 corrigido pela inflação BR × EUA",
         f"com base em dez/2017: {_fmt_rs(p17)}" if p17 else ""])
    cards += _card_alavanca(
        "2 · Modelos de fundamentos", "",
        f"{_fmt_rs(lo)} a {_fmt_rs(hi)}" if modelos else "—",
        [f"{m['fonte']} ({m['data']}): {_fmt_rs(m['valor'])}" for m in modelos] or ["sem referências cadastradas"])
    cards += _card_alavanca("3 · Dólar hoje", "", _fmt_rs(dolar) if dolar else "—", "USD/BRL (Yahoo)")
    cards += _card_alavanca(
        "Prêmio de risco", "vermelho" if (pr_lo or 0) > 5 else "amarelo",
        f"{_pt(pr_lo, 0, True)}% a {_pt(pr_hi, 0, True)}%" if pr_lo is not None and pr_hi is not None else "—",
        "dólar de hoje acima da faixa dos modelos")
    st.markdown(f'<div style="display:flex;flex-wrap:wrap;gap:12px;">{cards}</div>', unsafe_allow_html=True)

    if pr_lo is not None and pr_lo > 0 and dolar and lo and hi:
        centavos_lo, centavos_hi = (dolar - hi) * 100, (dolar - lo) * 100
        st.markdown(
            '<div style="background:#FFF7ED;border:1px solid #FED7AA;border-left:3px solid #B45309;'
            'border-radius:12px;padding:13px 16px;margin:14px 0 6px;font-size:0.95rem;color:#132244;">'
            f'Leitura: o dólar está <b>{centavos_lo:.0f} a {centavos_hi:.0f} centavos acima</b> do que os fundamentos '
            'explicam. Essa diferença é basicamente <b>prêmio de risco fiscal</b> — o mesmo que aparece na Selic '
            'acima dos vizinhos (aba Macro). O real só volta para perto da faixa dos modelos se esse prêmio cair.'
            '</div>', unsafe_allow_html=True)

    with st.expander("Como cada régua é calculada"):
        st.markdown(
            "**1. Paridade do poder de compra (PPC).** No longo prazo o câmbio compensa a diferença de inflação: "
            "`dólar justo = dólar na data-base × (IPCA acumulado ÷ CPI acumulado)`. Calculada ao vivo com o IPCA "
            "mensal (BCB) e o CPI (BLS)"
            + (f", até {ppc['ate']}" if ppc.get("ate") else "") + ". "
            "**Limite:** depende quase toda da data-base — só funciona se o câmbio estava 'certo' naquele ano. "
            "Por isso mostramos duas bases (dez/2019 e dez/2017).\n\n"
            "**2. Modelos de fundamentos.** Partem da PPC e somam o que muda o equilíbrio de forma permanente: "
            "termos de troca, passivo externo, conta corrente, produtividade. São estimativas publicadas por bancos, "
            "com a data de cada uma (atualizadas à mão em `data/cambio_valor_justo.json`).\n\n"
            "**3. Dólar de hoje.** Inclui tudo o que os modelos não captam — sobretudo o **risco-país**. "
            "Os gráficos abaixo mostram por quê: risco (CDS/EMBI) e dólar andam quase colados.\n\n"
            "*Preço justo diz se o real está barato ou caro frente aos fundamentos; não prevê o dólar de amanhã. "
            "O câmbio pode ficar longe do equilíbrio por anos.*"
        )
        if modelos:
            st.dataframe(pd.DataFrame([{"Fonte": m["fonte"], "Data": m["data"], "Dólar justo": m["valor"],
                                        "Método": m.get("metodo", "")} for m in modelos]),
                         hide_index=True, use_container_width=True)


def _bloco_premio_fiscal(b: dict) -> None:
    """Macro: o risco fiscal aparece em dois preços — Selic acima dos vizinhos e dólar acima do justo."""
    import cambio as cmb

    vj = cmb.carregar_valor_justo()
    jv = vj.get("juros_vizinhos") or {}
    viz = cmb.media_vizinhos(jv.get("taxas"))
    selic = (b.get("selic") or {}).get("valor")
    linhas = []
    if selic is not None and viz is not None:
        ref = jv.get("referencia_2019") or {}
        ref_txt = ""
        if ref.get("selic") is not None and ref.get("media_vizinhos") is not None:
            ref_txt = f" Em 2019 essa diferença era de só {_pt(ref['selic'] - ref['media_vizinhos'])} p.p."
        linhas.append(
            f"<b>Juros:</b> Selic de {_pt(selic, 2)}% contra média de {_pt(viz, 2)}% em Chile, Peru, Colômbia "
            f"e México ({jv.get('data', '')}) — <b>{_pt(selic - viz, 1, True)} p.p.</b> de prêmio.{ref_txt}")
    # dólar: usa o que já estiver carregado (não força a coleta lenta do câmbio aqui)
    dc = st.session_state.get("cambio") or cmb._carregar_cache() or {}
    dolar = (dc.get("atual") or {}).get("dolar")
    modelos = [m["valor"] for m in vj.get("modelos", []) if m.get("valor")]
    if dolar and modelos:
        lo, hi = min(modelos), max(modelos)
        linhas.append(
            f"<b>Dólar:</b> {_fmt_rs(dolar)} contra {_fmt_rs(lo)}–{_fmt_rs(hi)} nos modelos de fundamentos — "
            f"<b>{_pt(cmb.premio_sobre_justo(dolar, hi), 0, True)}% a "
            f"{_pt(cmb.premio_sobre_justo(dolar, lo), 0, True)}%</b> acima.")
    else:
        linhas.append("<b>Dólar:</b> abra a aba Câmbio para carregar a régua de preço justo.")
    if not linhas:
        return
    corpo = "".join(f'<div style="margin-top:5px;">{l}</div>' for l in linhas)
    st.markdown(
        '<div style="background:#FFF7ED;border:1px solid #FED7AA;border-left:3px solid #B45309;'
        'border-radius:12px;padding:13px 16px;margin:10px 0 16px;font-size:0.93rem;color:#132244;">'
        '<div style="font-size:0.7rem;letter-spacing:.12em;text-transform:uppercase;color:#9A3412;'
        'font-weight:700;">O fiscal também está no preço</div>'
        f'{corpo}'
        '<div style="margin-top:7px;color:#475569;font-size:0.85rem;">Os dois prêmios têm a mesma origem: '
        'a desconfiança sobre a trajetória da dívida. O juro americano subiu bem menos que esse prêmio desde 2019 '
        f'(Fed de 1,75% para {_pt(jv.get("fed") or 4.0, 2)}%): a maior parte da diferença é risco Brasil, não mundo. '
        'Detalhes na aba Câmbio.</div></div>',
        unsafe_allow_html=True,
    )


def _aba_cambio() -> None:
    import cambio as cmb

    st.markdown('<div class="ciano-label">Juro × Risco × Câmbio</div>', unsafe_allow_html=True)
    st.caption("O que mexe no real: risco-país e dólar andam quase colados; o carry (juro real BR−EUA) é o "
               "reforço. Fontes: BCB, Yahoo, BLS, Ipeadata (EMBI) e worldgovernmentbonds (CDS 5a). Cache 12h.")
    if st.button("Atualizar câmbio", type="primary", key="cambio_upd"):
        with st.spinner("Buscando câmbio, carry e risco…"):
            st.session_state.cambio = cmb.buscar_cambio(usar_cache=False)
    dados = st.session_state.get("cambio")
    if dados is None:
        with st.spinner("Carregando câmbio, carry e risco (pode levar ~1 min na 1ª vez)…"):
            dados = cmb.buscar_cambio()
            st.session_state.cambio = dados
    if dados.get("erro"):
        st.error(dados["erro"])
        return

    a = dados["atual"]
    if dados.get("aviso"):
        st.warning(f"⚠️ {dados['aviso']}")

    # --- insights da tela (nível regra, sem IA) ---
    _ins = []
    if a.get("cds") is not None and a.get("cds_min") is not None:
        if a["cds"] <= a["cds_min"] * 1.3:
            _ins.append(f"Risco-país (CDS) em {a['cds']:.0f} bps — perto da mínima histórica "
                        f"(faixa {a['cds_min']:.0f}–{a['cds_max']:.0f}): mercado precifica pouco risco fiscal.")
        elif a["cds"] >= a["cds_max"] * 0.8:
            _ins.append(f"Risco-país (CDS) em {a['cds']:.0f} bps — ELEVADO (perto do topo da faixa "
                        f"{a['cds_min']:.0f}–{a['cds_max']:.0f}): sinal de estresse fiscal.")
    if a.get("dolar_var_ano") is not None:
        v = a["dolar_var_ano"]
        _ins.append(f"Dólar {v:+.0f}% no ano (R$ {a['dolar']:.2f}) — real {'forte' if v < 0 else 'fraco'}.")
    if a.get("carry") is not None and a["carry"] >= 4:
        _ins.append(f"Carry alto: +{a['carry']:.1f} pp de juro real BR−EUA — atrai capital, mas só vira "
                    "real forte se o risco seguir baixo.")
    _caixa_insights(_ins)

    # --- leitura de hoje: 3 cartões ---
    risco_cor = "verde" if (a.get("cds") and a.get("cds_min") and a["cds"] <= a["cds_min"] * 1.4) else "amarelo"
    cds_txt = f"{a['cds']:.0f} bps" if a.get("cds") is not None else "—"
    cds_desc = (f"perto da mínima (faixa {a['cds_min']:.0f}–{a['cds_max']:.0f})"
                if a.get("cds_min") else "CDS 5 anos do Brasil")
    carry_txt = f"+{a['carry']:.1f} pp" if a.get("carry") is not None else "—"
    carry_desc = (f"BR {a['br_real']:.1f}% − EUA {a['us_real']:.1f}% · alto atrai capital"
                  if a.get("br_real") is not None and a.get("us_real") is not None else "juro real BR − EUA")
    dol_txt = f"R$ {a['dolar']:.2f}".replace(".", ",") if a.get("dolar") is not None else "—"
    dol_desc = (f"{a['dolar_var_ano']:+.1f}% no ano" if a.get("dolar_var_ano") is not None else "USD/BRL")
    cards = (
        _card_alavanca("Risco-país (CDS 5a)", risco_cor, cds_txt, cds_desc)
        + _card_alavanca("Carry (juro real BR−EUA)", "verde" if (a.get("carry") or 0) >= 4 else "amarelo",
                         carry_txt, carry_desc)
        + _card_alavanca("Dólar", "", dol_txt, dol_desc)
    )
    st.markdown(f'<div style="display:flex;flex-wrap:wrap;gap:12px;">{cards}</div>', unsafe_allow_html=True)

    corr = a.get("corr_risco_dolar")
    _cds_v, _cds_mn = a.get("cds"), a.get("cds_min")
    _risco_baixo = bool(_cds_v and _cds_mn and _cds_v <= _cds_mn * 1.4)
    if _risco_baixo:
        _frase, _corl, _bg, _bd = (
            "risco baixo + carry alto → ambiente favorável ao real.", "#15803D", "#ECFDF3", "#BBF7D0")
        _resto = ("O mercado precifica pouco risco fiscal, e por isso o real se fortaleceu. "
                  "É a evidência da alavanca risco/fluxo da tese (aba Cenários).")
    else:
        _frase, _corl, _bg, _bd = (
            "risco subindo → o real perde o escudo do risco baixo.", "#B45309", "#FFF7ED", "#FED7AA")
        _resto = ("O CDS saiu da mínima — se continuar abrindo, puxa o dólar e aperta o juro "
                  "(a cadeia dos gatilhos na aba Cenários).")
    st.markdown(
        f'<div style="background:{_bg};border:1px solid {_bd};border-left:3px solid {_corl};'
        'border-radius:12px;padding:13px 16px;margin:14px 0 6px;font-size:0.95rem;color:#132244;">'
        f'Leitura de hoje: <b style="color:{_corl};">{_frase}</b> {_resto}</div>',
        unsafe_allow_html=True,
    )
    _cds_dt = a.get("cds_data")
    _stale = " (último fechamento disponível)" if a.get("cds_stale") else ""
    st.caption(
        f"Fontes: BCB (Selic/IPCA), Yahoo (USD/BRL, Treasury), BLS (CPI), Ipeadata (EMBI), "
        f"worldgovernmentbonds (CDS{f', {_cds_dt}' if _cds_dt else ''}{_stale}). "
        f"Painel montado em {dados.get('atualizado_em', '—')} · cache 12h."
    )

    _bloco_preco_justo_dolar(a)   # régua dos bancos/PPC ao vivo (outra sessão, já no main)
    _secao_dolar_justo(dados)     # gráfico dólar real × justo (inflação) × fatores

    df = pd.DataFrame(dados["serie"])
    df["data"] = pd.to_datetime(df["data"] + "-01")

    # --- Gráfico do CDS 5 anos: histórico + onde estamos ---
    st.markdown('<div class="ciano-label" style="margin-top:14px;">📊 CDS 5 anos do Brasil — onde estamos</div>',
                unsafe_allow_html=True)
    dfcds = df.dropna(subset=["cds"])
    if dfcds.empty:
        st.caption("Série do CDS indisponível no momento (fonte worldgovernmentbonds instável).")
    else:
        cds_now = float(dfcds["cds"].iloc[-1])
        cds_lo, cds_hi = float(dfcds["cds"].min()), float(dfcds["cds"].max())
        pct = float((dfcds["cds"] <= cds_now).mean() * 100)
        eixo_xc = alt.X("data:T", title=None, axis=alt.Axis(labelColor=COR_LIGHT, grid=False))
        linha = alt.Chart(dfcds).mark_line(color="#DC2626", strokeWidth=1.8).encode(
            x=eixo_xc,
            y=alt.Y("cds:Q", title="CDS 5 anos (bps)", scale=alt.Scale(zero=False),
                    axis=alt.Axis(labelColor=COR_LIGHT, gridOpacity=0.12)),
            tooltip=[alt.Tooltip("data:T", title="Mês"), alt.Tooltip("cds:Q", title="CDS (bps)", format=".0f")],
        )
        regra_now = alt.Chart(pd.DataFrame({"y": [cds_now]})).mark_rule(
            color="#DC2626", strokeDash=[4, 3], opacity=.45).encode(y="y:Q")
        ponto = alt.Chart(dfcds.iloc[[-1]]).mark_point(
            color="#DC2626", size=80, filled=True).encode(x="data:T", y="cds:Q")
        chc = alt.layer(linha, regra_now, ponto, _anota_eventos(dfcds, "cds")).properties(height=280)
        chc = chc.configure_view(strokeWidth=0).configure(background="rgba(0,0,0,0)")
        st.altair_chart(chc, use_container_width=True)
        zona = ("perto da MÍNIMA" if pct <= 25 else "perto da MÁXIMA" if pct >= 75 else "no meio da faixa")
        st.caption(
            f"Hoje ~{cds_now:.0f} bps · faixa histórica {cds_lo:.0f}–{cds_hi:.0f} bps desde 2017 · "
            f"percentil {pct:.0f}% ({zona}). Quanto maior, mais caro o mercado cobra pra 'segurar' risco Brasil. "
            "Fonte: worldgovernmentbonds (CDS 5a) — fechamento diário, pode ficar ~15-20 bps abaixo do "
            "intradiário em dias de estresse.")

    # --- Gráfico 1: risco x dólar (eixos independentes) ---
    st.markdown('<div class="ciano-label" style="margin-top:14px;">📈 Risco e dólar, lado a lado</div>',
                unsafe_allow_html=True)
    base = alt.Chart(df)
    eixo_x = alt.X("data:T", title=None, axis=alt.Axis(labelColor=COR_LIGHT, grid=False))
    l_risco = base.mark_line(color="#F87171", strokeWidth=1.8).encode(
        x=eixo_x,
        y=alt.Y("risco:Q", title="Risco-país (EMBI-equiv, bps)",
                axis=alt.Axis(titleColor="#F87171", labelColor="#F87171", grid=False)),
        tooltip=[alt.Tooltip("data:T", title="Mês"), alt.Tooltip("risco:Q", title="Risco (bps)", format=".0f")],
    )
    l_dolar = base.mark_line(color="#4C8DFF", strokeWidth=1.8).encode(
        x=eixo_x,
        y=alt.Y("dolar:Q", title="Dólar (R$)", scale=alt.Scale(zero=False),
                axis=alt.Axis(titleColor="#4C8DFF", labelColor="#4C8DFF", grid=False)),
        tooltip=[alt.Tooltip("data:T", title="Mês"), alt.Tooltip("dolar:Q", title="Dólar (R$)", format=".2f")],
    )
    ch1 = alt.layer(l_risco, l_dolar, _anota_eventos(df, "risco")).resolve_scale(y="independent")
    ch1 = ch1.properties(height=330).configure_view(strokeWidth=0).configure(background="rgba(0,0,0,0)")
    st.altair_chart(ch1, use_container_width=True)
    cap = "As duas linhas sobem e descem quase coladas"
    if corr is not None:
        cap += f" — correlação de {corr:.2f} nas variações de 12 meses"
    st.caption(cap + ". Picos de risco (2015, 2020) batem com saltos do dólar. "
               "Risco = EMBI até 2024 + CDS ao vivo (na escala do EMBI).")

    # --- Gráfico 2: carry no tempo (aprendizado) ---
    st.markdown('<div class="ciano-label" style="margin-top:10px;">🎓 Carry — juro real BR − EUA</div>',
                unsafe_allow_html=True)
    dfc = df.dropna(subset=["carry"])
    area = alt.Chart(dfc).mark_area(
        line={"color": "#EAB308", "strokeWidth": 1.8}, color="rgba(234,179,8,0.14)",
    ).encode(
        x=alt.X("data:T", title=None, axis=alt.Axis(labelColor=COR_LIGHT, grid=False)),
        y=alt.Y("carry:Q", title="Carry (pontos)", axis=alt.Axis(labelColor=COR_LIGHT, gridOpacity=0.12)),
        tooltip=[alt.Tooltip("data:T", title="Mês"), alt.Tooltip("carry:Q", title="Carry (pp)", format="+.1f")],
    )
    ch2 = alt.layer(area, _anota_eventos(dfc, "carry")).properties(height=250)
    ch2 = ch2.configure_view(strokeWidth=0).configure(background="rgba(0,0,0,0)")
    st.altair_chart(ch2, use_container_width=True)
    st.caption("O carry é a ISCA (prêmio de juro real por ficar no real) — mas sozinho não segura o câmbio: "
               "é mais lento e previsível que o risco. Subiu forte no ciclo de alta da Selic (2021-22) e segue "
               "alto hoje. Compare com o dólar acima: o carry importa, mas o risco manda.")
    st.caption("Leitura educacional da relação juro-risco-câmbio, não recomendação de investimento.")


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _crescimento_eua_cache(ticker: str) -> dict:
    from mercado_eua import buscar_crescimento_eua

    return buscar_crescimento_eua(ticker)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _analistas_b3_cache(ticker: str) -> dict:
    from valuation_crescimento import buscar_analistas_b3

    return buscar_analistas_b3(ticker)


def _bloco_valuation_projetado(emp: dict, lpa, cenario_inter: dict, comuns: dict, eua: bool) -> None:
    """Segundo formato: mesmo motor, mas o crescimento da fase 1 vem do histórico e dos analistas.

    EUA: histórico e analistas do Yahoo. B3: histórico da CVM e analistas do Yahoo (só com 5 ou mais)."""
    from valuation_crescimento import (
        MIN_ANALISTAS_BR, crescimento_analistas, crescimento_cvm, menor_crescimento,
        montar_cenarios_crescimento,
    )

    pct = lambda x: "—" if x is None else f"{x * 100:.0f}%".replace(".", ",")
    financeira = emp.get("base", "EBIT") == "Lucro"
    st.markdown('<div class="ciano-label">Valuation com crescimento projetado</div>', unsafe_allow_html=True)

    if eua:
        try:
            cr = _crescimento_eua_cache(emp["ticker"])
        except Exception as e:  # noqa: BLE001
            st.caption(f"Sem dados de crescimento no Yahoo para {emp['ticker']}: {str(e)[:80]}")
            return
        g_hist = cr["historico_lucro"] if financeira else cr["historico_ebit"]
        g_an = crescimento_analistas(cr["analistas_ano_atual"], cr["analistas_prox_ano"])
        linha = (f'Receita (histórico anual): <b>{pct(cr["historico_receita"])}</b> ao ano · '
                 f'{"Lucro" if financeira else "EBIT"} (histórico anual): <b>{pct(g_hist)}</b> ao ano · '
                 f'Analistas, lucro por ação: <b>{pct(cr["analistas_ano_atual"])}</b> (ano atual) e '
                 f'<b>{pct(cr["analistas_prox_ano"])}</b> (próximo ano)')
        origem = ("do que a empresa entregou (histórico anual, curto: o Yahoo traz ~4 anos) e do que os "
                  "analistas esperam (média dos próximos 2 anos)")
    else:
        import cvm_historico

        anos = cvm_historico.historico(emp["ticker"]).get("anos", {})
        g5, g10 = crescimento_cvm(anos, "ebit", 5), crescimento_cvm(anos, "ebit", 10)
        r5, r10 = crescimento_cvm(anos, "receita", 5), crescimento_cvm(anos, "receita", 10)
        # Banco: "receita" não mede o negócio. Nas demais, lucro que cresce sem a receita não costuma durar.
        g_hist = menor_crescimento(g5, g10) if financeira else menor_crescimento(g5, g10, r5, r10)
        an = _analistas_b3_cache(emp["ticker"])
        g_an = crescimento_analistas(an["ano_atual"], an["prox_ano"])
        nome = "Resultado antes dos impostos" if financeira else "EBIT"
        linha = (f'{nome} (CVM): <b>{pct(g5)}</b> ao ano em 5 anos e <b>{pct(g10)}</b> em 10 anos · '
                 + ("" if financeira else f'Receita (CVM): <b>{pct(r5)}</b> em 5 anos e <b>{pct(r10)}</b> em 10 anos · ')
                 + f'Usado no Histórico: <b>{pct(g_hist)}</b> · '
                 f'Analistas, lucro por ação: <b>{pct(an["ano_atual"])}</b> (ano atual) e '
                 f'<b>{pct(an["prox_ano"])}</b> (próximo ano)'
                 + (f' · {an["n"]} analistas' if an["n"] else ""))
        fontes = f"do {nome.lower()}" if financeira else "do EBIT e da receita"
        origem = (f"{fontes} publicados na CVM (o menor valor entre 5 e 10 anos, em reais nominais) e dos "
                  f"analistas, só quando há {MIN_ANALISTAS_BR} ou mais")

    st.markdown(f'<div style="font-size:0.93rem;color:#132244;line-height:1.6;">{linha}</div>',
                unsafe_allow_html=True)
    with st.form(f"form_teto_{emp['ticker']}"):
        teto_pct = st.number_input("Teto de crescimento (% ao ano, fase 1)", min_value=5, max_value=100,
                                   value=30, step=5)
        st.form_submit_button("Recalcular")
    teto = teto_pct / 100.0
    if g_an is None:
        if eua:
            _crescimento_eua_cache.clear()   # não guarda a falha: a próxima consulta tenta de novo
            st.caption("⚠️ O Yahoo não entregou a projeção dos analistas nesta consulta; "
                       "só o cenário Histórico é mostrado.")
        else:
            _analistas_b3_cache.clear()
            st.caption(f"⚠️ Sem projeção confiável de analistas (menos de {MIN_ANALISTAS_BR}, ou o Yahoo não "
                       "entregou); só o cenário Histórico é mostrado.")
    if g_hist is not None and g_hist < 0:
        st.warning(f"O resultado histórico **encolheu** ({pct(g_hist)} ao ano). No cenário Histórico o "
                   "crescimento entra como 0%, o que ainda é favorável à empresa.")
    cen = montar_cenarios_crescimento(g_hist, g_an, cenario_inter.get("crescimento_fase_2", 0.0), teto)
    if not cen:
        st.caption("Sem dado de crescimento (histórico nem de analistas) para esta empresa.")
        return
    novos = dict(comuns, cenarios=cen)
    res_ebit = calcular_valuation_completo(
        ticker=emp["ticker"], ebit_atual=emp["ebit_por_acao"], **novos,
        conversao_ebit_lucro=conversao_por_base(emp.get("base", "EBIT")))
    res_lpa = (calcular_valuation_completo(
        ticker=emp["ticker"], ebit_atual=lpa, **novos, conversao_ebit_lucro=conversao_por_base("Lucro"))
        if lpa and lpa > 0 else None)
    _render_resultado(emp["ticker"], emp["preco_atual"], res_ebit, res_lpa, moeda="US$" if eua else "R$",
                      tem_lpa=res_lpa is not None, mostrar_tir=False, titulo="Crescimento projetado")
    st.caption(
        "Mesmo motor e mesma TMA do método acima; só muda o crescimento dos primeiros anos, que vem "
        f"{origem}, limitado ao teto de {teto * 100:.0f}% ao ano. Crescimento alto por 5 anos seguidos "
        "raramente se sustenta, e em empresa de ciclo o histórico depende de onde começa e termina: leia como "
        "o cenário em que a projeção se confirma, não como o preço justo.")


def _bloco_crescimento_implicito(emp: dict, lpa, cenario: dict, tma: float, retorno_alvo: float,
                                 anos_fase_1: int = 5, anos_fase_2: int = 10) -> None:
    """Leitura invertida: quanto a empresa precisa crescer por ano (5 anos) para o preço de hoje fazer
    sentido, com as MESMAS premissas do valuation. Compara com o crescimento da receita em 5 anos."""
    from lentes import crescimento_fase1_implicito, leitura_crescimento

    g2 = cenario.get("crescimento_fase_2", 0.0)
    kw = dict(anos_fase_1=anos_fase_1, anos_fase_2=anos_fase_2)

    g_l = (crescimento_fase1_implicito(emp["preco_atual"], lpa, tma, g2, retorno_alvo, **kw,
                                       conversao_ebit_lucro=conversao_por_base("Lucro")) if lpa else None)
    g_e = crescimento_fase1_implicito(emp["preco_atual"], emp["ebit_por_acao"], tma, g2, retorno_alvo, **kw,
                                      conversao_ebit_lucro=conversao_por_base(emp.get("base", "EBIT")))
    if g_l is None and g_e is None:
        return
    hist = emp.get("cresc_receita_5a")
    hist = None if hist is None or hist != hist else float(hist)
    pct = lambda x: f"{x * 100:.0f}%".replace(".", ",")
    partes = []
    if g_l is not None:
        partes.append(f"<b>{pct(g_l)} ao ano</b> pelo lucro")
    if g_e is not None:
        partes.append(f"<b>{pct(g_e)} ao ano</b> pelo EBIT")
    # compara pelo EBIT (é o que mais se aproxima da receita); se não houver, pelo lucro
    ref = g_e if g_e is not None else g_l
    leitura = leitura_crescimento(ref, hist)
    frase_hist = ""
    if hist is not None:
        frase_hist = f" Nos últimos 5 anos a receita cresceu <b>{pct(hist)} ao ano</b>"
        frase_hist += {"acima": " — o preço aposta em <b>aceleração</b> em relação ao histórico.",
                       "abaixo": " — o preço pede <b>menos</b> do que a empresa vem entregando.",
                       "parecido": " — o preço está <b>em linha</b> com o histórico."}.get(leitura, ".")
    st.markdown(
        f'<div style="background:{COR_CARD};border:1px solid {COR_BORDA};border-left:4px solid {COR_CIANO};'
        'border-radius:12px;padding:12px 16px;margin:12px 0 4px;font-size:0.93rem;color:#132244;line-height:1.5;">'
        '<b>Crescimento que o preço de hoje exige</b><br>'
        f'Para valer {_fmt_r(emp["preco_atual"])} com as premissas do modelo (TMA {pct(tma)}, '
        f'{g2 * 100:.1f}% ao ano depois do {anos_fase_1}º ano), a empresa precisa crescer '.replace('.', ',')
        + " e ".join(partes) + f" nos próximos {anos_fase_1} anos." + frase_hist + "</div>",
        unsafe_allow_html=True)
    st.caption("Leitura invertida do mesmo modelo, não muda o valuation. O histórico é o da receita "
               "(Fundamentus, 5 anos). Crescimento alto raramente se mantém por muitos anos.")


def _fmt_r(v: float) -> str:
    return f"R$ {v:.2f}".replace(".", ",")


def _secao_dolar_justo(dados_cambio: dict) -> None:
    """Dólar justo: PPC por ano-base + o que explica o movimento de 12 meses. Não é previsão."""
    import dolar_justo as dj

    st.markdown('<div class="ciano-label" style="margin-top:18px;">⚖️ Dólar justo — o real está caro ou barato?</div>',
                unsafe_allow_html=True)
    try:
        with st.spinner("Calculando o dólar justo…"):
            r = dj.calcular(dados_cambio["serie"], dj.carregar_insumos())
    except Exception as exc:  # noqa: BLE001 - fonte fora do ar não pode derrubar a aba
        st.caption(f"Não consegui calcular o dólar justo agora ({exc}).")
        return
    if r.get("aviso"):
        st.warning(f"⚠️ {r['aviso']}")
    m, ppc = r["modelo"], r["ppc"]
    st.caption("Não existe um único preço justo: o gráfico mostra duas réguas ao lado do dólar real, e "
               "nenhuma prevê o dólar de amanhã. O câmbio pode ficar longe do equilíbrio por anos.")

    # --- gráfico: dólar real x dólar justo (inflação) x dólar explicado pelos fatores ---
    series_ppc = r.get("ppc_series") or {}
    if series_ppc:
        anos = sorted(series_ppc)
        ano_base = st.selectbox(
            "Ano-base da paridade de inflação", anos,
            index=anos.index(dj.ANO_BASE_INICIAL) if dj.ANO_BASE_INICIAL in anos else len(anos) - 1,
            key="dj_ano_base",
            help="Ano em que você considera o câmbio 'no lugar'. Escolher esse ano já é uma opinião.")
        sp = series_ppc[ano_base]
        justo_hoje, mes_ppc = sp["justo"][-1], sp["data"][-1]
        dolar_ser = dict(zip(r["dolar_serie"]["data"], r["dolar_serie"]["dolar"]))
        real_ppc = dolar_ser.get(mes_ppc)
        atual = r["dolar_atual"]
        c1, c2, c3 = st.columns(3)
        c1.metric(f"Dólar justo (inflação, base {ano_base})", _fmt_r(justo_hoje),
                  help=f"Calculado para {mes_ppc}, último mês com inflação dos dois países.")
        c2.metric(f"Dólar atual ({r['mes']})", _fmt_r(atual))
        if real_ppc:
            c3.metric("Real vs justo", f"{(real_ppc / justo_hoje - 1) * 100:+.0f}%",
                      help="Positivo = dólar acima do justo pela inflação (real fraco).")
        linhas = [{"Mês": pd.to_datetime(d + "-01"), "Série": "Dólar real", "R$": v}
                  for d, v in dolar_ser.items() if d >= "2012-01"]
        linhas += [{"Mês": pd.to_datetime(d + "-01"), "Série": f"Dólar justo (inflação, base {ano_base})", "R$": v}
                   for d, v in zip(sp["data"], sp["justo"]) if d >= "2012-01"]
        if m:
            linhas += [{"Mês": pd.to_datetime(d + "-01"), "Série": "Explicado pelos fatores", "R$": v}
                       for d, v in zip(m["serie"]["data"], m["serie"]["explicado"]) if v is not None]
        gdf = pd.DataFrame(linhas)
        nomes = [f"Dólar justo (inflação, base {ano_base})", "Dólar real", "Explicado pelos fatores"]
        cores = ["#4C8DFF", "#DC2626", "#9CA3AF"]
        graf = (alt.Chart(gdf).mark_line(strokeWidth=2).encode(
            x=alt.X("Mês:T", title=None, axis=alt.Axis(labelColor=COR_LIGHT, grid=False)),
            y=alt.Y("R$:Q", title="Dólar (R$)", scale=alt.Scale(zero=False),
                    axis=alt.Axis(labelColor=COR_LIGHT, gridOpacity=0.12)),
            color=alt.Color("Série:N", scale=alt.Scale(domain=nomes, range=cores),
                            legend=alt.Legend(orient="top", title=None)),
            strokeDash=alt.condition(alt.datum["Série"] == "Explicado pelos fatores",
                                     alt.value([4, 3]), alt.value([1, 0])),
            tooltip=["Série", alt.Tooltip("Mês:T", format="%m/%Y"), alt.Tooltip("R$:Q", format=".2f")])
            .properties(height=340))
        st.altair_chart(graf.configure_view(strokeWidth=0).configure(background="rgba(0,0,0,0)"),
                        use_container_width=True)
        st.caption("Linha azul: onde o dólar estaria se só a diferença de inflação Brasil × EUA mexesse com ele, "
                   f"a partir do dólar médio de {ano_base}. Linha cinza tracejada: o que o dólar global, as "
                   "commodities, o risco-país e o carry explicam. A distância entre o real e as outras duas "
                   "linhas é o que o mercado paga a mais (ou a menos) do que as réguas justificam.")
        with st.expander("Ver o dólar justo por inflação em outros anos-base"):
            linhas_t = [{"Ano-base": a, "Dólar médio no ano": _fmt_r(v["base"]),
                         "Dólar justo pela PPC hoje": _fmt_r(v["justo"]),
                         "Dólar real vs PPC": f"{(v['dolar_ate'] / v['justo'] - 1) * 100:+.0f}%"}
                        for a, v in sorted(ppc.items())]
            st.dataframe(pd.DataFrame(linhas_t), hide_index=True, use_container_width=True)
            st.caption("Bases antigas dão valores baixos porque o real perdeu valor também por outras razões "
                       "além da inflação.")
    else:
        st.caption("A régua da inflação ficou indisponível agora (a fonte do IPCA ou do CPI americano não "
                   "respondeu). Ela volta sozinha quando a fonte voltar.")

    # --- Modelo de fundamentos: o que empurrou o dólar ---
    st.markdown("**O que empurrou o dólar nos últimos 12 meses**")
    if not m:
        st.caption("Dados insuficientes para o modelo.")
        return
    c = st.columns(3)
    c[0].metric(f"Dólar real ({m['ate']})", _fmt_r(m["dolar_atual"]),
                delta=f"{m['variacao_real_pct']:+.1f}% em 12m", delta_color="off")
    c[1].metric("Dólar que os fatores explicam", _fmt_r(m["explicado"]),
                delta=f"{m['variacao_explicada_pct']:+.1f}% em 12m", delta_color="off")
    c[2].metric("Diferença (real vs explicado)", f"{m['gap_pct']:+.1f}%",
                help="Negativo = o real está mais forte do que os fatores justificam.")
    rot = {**{k: dj.ROTULO_FATOR[k] for k in dj.FATORES},
           "tendencia": "Tendência (inflação BR > EUA)", "nao_explicado": "Não explicado"}
    cdf = pd.DataFrame([{"Fator": rot[k], "pp": v} for k, v in m["contrib_pp"].items()])
    graf = (alt.Chart(cdf).mark_bar().encode(
        x=alt.X("pp:Q", title="Contribuição para o dólar em 12 meses (pontos percentuais)"),
        y=alt.Y("Fator:N", sort=list(rot.values()), title=None),
        color=alt.condition(alt.datum.pp > 0, alt.value("#DC2626"), alt.value("#15803D")),
        tooltip=["Fator", alt.Tooltip("pp:Q", format="+.1f")]).properties(height=210))
    st.altair_chart(graf, use_container_width=True)
    st.caption("Vermelho empurrou o dólar para cima; verde empurrou para baixo. "
               f"Dados completos até {m['ate']} (o carry tem defasagem de divulgação).")

    t = m.get("teste")
    with st.expander("Como foi montado e o que o teste diz"):
        st.markdown(
            f"- Regressão do movimento do dólar em 12 meses contra: dólar global (DXY), commodities (ETF DBC), "
            f"risco-país e carry. {m['meses']} meses, {m['de']} a {m['ate']}; R² dentro da amostra {m['r2']:.2f}.\n"
            "- Usa **variações**, não níveis: a versão em níveis falhou fora da amostra e foi descartada.\n"
            "- O risco-país é em parte efeito do próprio câmbio e do cenário fiscal: o modelo mostra "
            "**associação**, não causa.")
        if t:
            st.markdown(
                f"- **Teste fora da amostra:** ajustado só até {t['corte']} e conferido nos {t['meses_teste']} meses "
                f"seguintes: correlação {t['corr']:.2f}, R² {t['r2_fora']:.2f}. Erro médio de "
                f"{t['erro_medio_pp']:.1f} pp contra {t['erro_dolar_parado_pp']:.1f} pp de quem diz que "
                "'o dólar não muda'. Ou seja: explica bem o que já aconteceu, mas continua não sendo previsão.")
    st.caption("Leitura educacional, não recomendação de investimento.")


def _fmt_mi(v: float) -> str:
    """R$ compacto: bilhões (1 casa) quando grande, senão milhões. Formato BR."""
    if abs(v) >= 1000:
        return f"R$ {v / 1000:.1f}".replace(".", ",") + " bi"
    s = f"{v:,.0f}".replace(",", ".")
    return f"R$ {s} mi"


def _aba_fii() -> None:
    import fii

    st.markdown('<div class="ciano-label">Panorama dos fundos imobiliários</div>', unsafe_allow_html=True)
    st.caption("Fonte: Fundamentus (atualiza 1x ao dia). Só entram fundos com negociação real "
               "(liquidez mínima de R$ 200 mil/dia) e P/VP entre 0,2 e 3. "
               "Limite da fonte: fundos de papel (CRI) vêm com yield zerado e ficam de fora.")
    if st.button("Atualizar dados", key="fii_upd"):
        st.session_state.pop("fii_df", None)
    try:
        if "fii_df" not in st.session_state:
            with st.spinner("Buscando os FIIs…"):
                st.session_state.fii_df = fii.baixar()
        df = fii.filtrar(st.session_state.fii_df)
    except Exception as exc:  # rede/site fora do ar
        st.error(f"Não consegui buscar os FIIs agora ({exc}).")
        return
    if df.empty:
        st.warning("Nenhum fundo passou nos filtros.")
        return

    r = fii.resumo(df)
    selic = None
    try:
        import macro as mac
        selic = ((mac.buscar_macro().get("brasil") or {}).get("selic") or {}).get("valor")
    except Exception:
        pass
    c = st.columns(4)
    c[0].metric("Fundos analisados", r["fundos"])
    c[1].metric("P/VP mediano", f"{r['pvp']:.2f}")
    c[2].metric("Dividend yield mediano", f"{r['dy'] * 100:.1f}%",
                delta=(f"{r['dy'] * 100 - selic:+.1f} pp vs Selic" if selic else None))
    c[3].metric("Fundos abaixo do VP", f"{r['abaixo_vp'] * 100:.0f}%")
    st.caption("Yield acima da Selic com cota abaixo do patrimônio = mercado pagando para você "
               "esperar. Mas desconto grande também pode ser risco (vacância, calote): olhe o fundo.")

    seg = fii.por_segmento(df)
    st.markdown('<div class="ciano-label">Por segmento</div>', unsafe_allow_html=True)
    graf = (alt.Chart(seg).mark_bar(color=COR_ACCENT).encode(
        x=alt.X("PVP:Q", title="P/VP mediano", scale=alt.Scale(zero=False)),
        y=alt.Y("Segmento:N", sort="-x", title=None),
        tooltip=["Segmento", "Fundos", alt.Tooltip("PVP:Q", format=".2f"),
                 alt.Tooltip("DY:Q", format=".1%")]).properties(height=34 * len(seg) + 30))
    st.altair_chart(graf, use_container_width=True)
    tab = seg.assign(DY=seg["DY"] * 100, Valor=seg["Valor"] / 1e9, Liquidez=seg["Liquidez"] / 1e6)
    st.dataframe(tab.rename(columns={"PVP": "P/VP", "DY": "DY (%)", "Valor": "Valor de mercado (R$ bi)",
                                     "Liquidez": "Liquidez/dia (R$ mi)"}),
                 hide_index=True, use_container_width=True,
                 column_config={"P/VP": st.column_config.NumberColumn(format="%.2f"),
                                "DY (%)": st.column_config.NumberColumn(format="%.1f"),
                                "Valor de mercado (R$ bi)": st.column_config.NumberColumn(format="%.1f"),
                                "Liquidez/dia (R$ mi)": st.column_config.NumberColumn(format="%.1f")})

    st.markdown('<div class="ciano-label">Fundos com maior desconto</div>', unsafe_allow_html=True)
    segs = ["Todos"] + sorted(df["Segmento"].unique())
    esc = st.selectbox("Segmento", segs, key="fii_seg")
    base = df if esc == "Todos" else df[df["Segmento"] == esc]
    top = base.sort_values("P/VP").head(25)[["Papel", "Segmento", "Cotacao", "P/VP", "DY", "Vacancia",
                                              "Liquidez"]].copy()
    top["DY"] = top["DY"] * 100
    top["Vacancia"] = top["Vacancia"] * 100
    top["Liquidez"] = top["Liquidez"] / 1e6
    st.dataframe(top.rename(columns={"Cotacao": "Cotação", "DY": "DY (%)", "Vacancia": "Vacância (%)",
                                     "Liquidez": "Liquidez/dia (R$ mi)"}),
                 hide_index=True, use_container_width=True,
                 column_config={"P/VP": st.column_config.NumberColumn(format="%.2f"),
                                "DY (%)": st.column_config.NumberColumn(format="%.1f"),
                                "Vacância (%)": st.column_config.NumberColumn(format="%.1f"),
                                "Liquidez/dia (R$ mi)": st.column_config.NumberColumn(format="%.1f")})


def _aba_estrangeiro() -> None:
    import fluxo_b3

    st.markdown('<div class="ciano-label">Fluxo do estrangeiro — B3, mercado à vista</div>',
                unsafe_allow_html=True)
    st.caption("Saldo diário do investidor estrangeiro no mercado à vista de ações — número OFICIAL da B3 "
               "(sai em D+2), buscado automaticamente. Positivo = entrada, negativo = saída (R$ mi).")

    if st.button("Atualizar fluxo", type="primary", key="fluxo_upd"):
        with st.spinner("Buscando o fluxo da B3…"):
            st.session_state.fluxo = fluxo_b3.buscar_fluxo(usar_cache=False)
    dados = st.session_state.get("fluxo")
    if dados is None:
        with st.spinner("Buscando o fluxo da B3…"):
            dados = fluxo_b3.buscar_fluxo()
            st.session_state.fluxo = dados
    if dados.get("erro"):
        st.error(dados["erro"])
        _fluxo_explicacao()
        return
    if dados.get("aviso"):
        st.warning(f"⚠️ {dados['aviso']}")

    base = pd.DataFrame(dados["serie"])
    base["data"] = pd.to_datetime(base["data"])
    base["saldo"] = pd.to_numeric(base["estrangeiro"], errors="coerce")
    base = base.dropna(subset=["saldo"]).sort_values("data").reset_index(drop=True)
    base["acum"] = base["saldo"].cumsum()
    base["tipo"] = base["saldo"].apply(lambda x: "Entrada" if x >= 0 else "Saída")

    a = dados["atual"]
    c = st.columns(4)
    c[0].metric("Último dia", _fmt_mi(a["ultimo_dia"]))
    c[1].metric("No mês", _fmt_mi(a["no_mes"]))
    c[2].metric(f"No ano ({a['ano']})", _fmt_mi(a["no_ano"]))
    c[3].metric("Média 21 pregões", _fmt_mi(a["mm21"]) if a.get("mm21") is not None else "—")

    # quem comprou mais no último pregão (a contraparte do estrangeiro)
    ult = base.iloc[-1]
    locais = {"Institucional": ult.get("institucional"), "Pessoa física": ult.get("pessoa_fisica"),
              "Inst. Financeira": ult.get("inst_financeira"), "Outros": ult.get("outros")}
    comprador = max((k for k in locais if locais[k] is not None),
                    key=lambda k: locais[k], default=None)

    _ins = [f"Último pregão ({a['ultima_data']}): estrangeiro "
            f"{'comprou' if a['ultimo_dia'] >= 0 else 'vendeu'} {_fmt_mi(abs(a['ultimo_dia']))}."]
    if comprador and locais[comprador] is not None and locais[comprador] > 0:
        _ins.append(f"Do outro lado, quem mais comprou foi {comprador} ({_fmt_mi(locais[comprador])}).")
    if a["no_ano"] < 0:
        _ins.append(f"No ano o estrangeiro está VENDEDOR líquido ({_fmt_mi(a['no_ano'])}) — "
                    "pressão sobre a bolsa e o real.")
    else:
        _ins.append(f"No ano o estrangeiro está COMPRADOR líquido ({_fmt_mi(a['no_ano'])}) — "
                    "fluxo a favor da bolsa.")
    _caixa_insights(_ins)

    st.markdown('<div class="ciano-label" style="margin-top:10px;">📊 Saldo diário (entrada × saída)</div>',
                unsafe_allow_html=True)
    eixo_x = alt.X("data:T", title=None, axis=alt.Axis(labelColor=COR_LIGHT, grid=False))
    bars = alt.Chart(base).mark_bar().encode(
        x=eixo_x,
        y=alt.Y("saldo:Q", title="Saldo diário (R$ mi)", axis=alt.Axis(labelColor=COR_LIGHT, gridOpacity=0.12)),
        color=alt.Color("tipo:N", scale=alt.Scale(domain=["Entrada", "Saída"], range=["#16A34A", "#DC2626"]),
                        legend=alt.Legend(title=None, orient="top-right")),
        tooltip=[alt.Tooltip("data:T", title="Data"), alt.Tooltip("saldo:Q", title="Saldo (R$ mi)", format=",.0f")],
    ).properties(height=240).configure_view(strokeWidth=0).configure(background="rgba(0,0,0,0)")
    st.altair_chart(bars, use_container_width=True)

    st.markdown('<div class="ciano-label" style="margin-top:6px;">📈 Acumulado na janela</div>',
                unsafe_allow_html=True)
    area = alt.Chart(base).mark_area(
        line={"color": "#0FA3B8", "strokeWidth": 2}, color="rgba(63,208,224,0.14)",
    ).encode(
        x=eixo_x,
        y=alt.Y("acum:Q", title="Acumulado (R$ mi)", axis=alt.Axis(labelColor=COR_LIGHT, gridOpacity=0.12)),
        tooltip=[alt.Tooltip("data:T", title="Data"), alt.Tooltip("acum:Q", title="Acumulado (R$ mi)", format=",.0f")],
    ).properties(height=220).configure_view(strokeWidth=0).configure(background="rgba(0,0,0,0)")
    st.altair_chart(area, use_container_width=True)
    st.caption(f"Janela: {base['data'].min():%d/%m/%Y}–{base['data'].max():%d/%m/%Y} ({len(base)} pregões). "
               f"Fonte: {dados.get('fonte', 'B3 via Dados de Mercado')}. "
               f"Buscado em {dados.get('atualizado_em', '—')} · cache 6h.")

    _fluxo_explicacao()


def _fluxo_explicacao() -> None:
    with st.expander("ℹ️ Como acompanhar o estrangeiro (oficial D+2 + proxies mais rápidos)"):
        st.markdown(
            "- **À vista oficial (D+2):** a B3 divulga o saldo do estrangeiro no mercado à vista **dois "
            "pregões depois**; os portais publicam entre ~8h e 10h do D+2. É o número que fecha a conta — "
            "e é esse que o app busca sozinho aqui.\n"
            "- **Intraday (tempo real):** agressão por corretora no fluxo do mini e do cheio (Profit, Tryd). "
            "Olhe as casas estrangeiras (Morgan Stanley, Goldman, JP Morgan, UBS, BofA, Citi). É ruidoso "
            "(elas também executam ordens de locais e HFT), mas dá a direção do próprio dia.\n"
            "- **D+1 (confirmação):** posições em aberto por tipo de investidor nos derivativos (dólar futuro, "
            "índice futuro, cupom cambial), publicadas pela B3 no dia seguinte — melhor sinal de hedge/posicionamento.\n"
            "- **Mensal (lento):** fluxo cambial do Banco Central (conta financeira) — não serve para leitura tática.\n\n"
            "**Combo prático:** agressão das corretoras estrangeiras no intraday → derivativos em D+1 para "
            "confirmar → à vista oficial em D+2 para fechar.")
    st.caption("Saldo oficial da B3 buscado automaticamente (D+2). Leitura de fluxo, não recomendação.")


def _checar_senha() -> bool:
    """Tela de login com senha única (guardada em st.secrets['app_password']).

    Se nenhuma senha estiver configurada (ex.: rodando local sem secrets), libera
    o acesso — assim o desenvolvimento não trava. No Streamlit Cloud, basta
    definir o segredo 'app_password' que a tela de login passa a valer.
    """
    try:
        senha_certa = str(st.secrets.get("app_password", "") or "")
    except Exception:  # noqa: BLE001 — sem arquivo de secrets
        senha_certa = ""
    if not senha_certa or st.session_state.get("_auth_ok"):
        return True

    def _validar():
        st.session_state["_auth_ok"] = (st.session_state.get("_senha", "") == senha_certa)
        st.session_state["_senha"] = ""

    st.markdown(
        '<div style="max-width:420px;margin:12vh auto 0;text-align:center;">'
        '<div class="topbar-brand" style="justify-content:center;margin-bottom:22px;">'
        f'<span class="mark">{_MARCA_SVG}</span><span class="wm" style="font-size:1.5rem;">Ciano</span></div>'
        '<div class="eyebrow" style="color:#0FA3B8;font-size:0.78rem;font-weight:700;'
        'letter-spacing:0.22em;text-transform:uppercase;margin-bottom:10px;">Acesso restrito</div>'
        '<h1 class="htitle" style="font-family:\'Space Grotesk\',sans-serif;font-weight:600;'
        'font-size:2rem;color:#0B1F2A;margin:0 0 6px;">Valuation Ciano</h1>'
        '<p style="color:#3A4D57;margin:0 0 18px;">Digite a senha de acesso para continuar.</p>'
        '</div>',
        unsafe_allow_html=True,
    )
    col = st.columns([1, 1.4, 1])[1]
    with col:
        st.text_input("Senha", type="password", key="_senha",
                      on_change=_validar, label_visibility="collapsed",
                      placeholder="Senha de acesso")
        if st.session_state.get("_auth_ok") is False:
            st.error("Senha incorreta. Tente novamente.")
    return False


def _aba_acompanhamento() -> None:
    import app_acompanhamento
    app_acompanhamento.render()


def _aba_boi() -> None:
    import boi_ciano
    boi_ciano.render()


def main() -> None:
    st.set_page_config(
        page_title="Valuation Ciano", page_icon="📈", layout="wide",
        initial_sidebar_state="collapsed",
    )
    _injetar_css()
    if not _checar_senha():
        st.stop()

    # --- Navegação no TOPO (pills) ---
    # Abas guardadas: o código de cada uma continua no arquivo, só ficam fora do menu.
    # Para reativar uma, apague o nome dela deste conjunto.
    abas_guardadas = {"⭐ Carteira", "🏅 Ranking", "🏢 FII", "🔔 Gatilhos", "🔮 Preditivo", "🗂️ Acompanhamento"}
    paginas_analise = [p for p in ["🔎 Empresa", "📊 Screener", "⭐ Carteira", "🏅 Ranking"]
                       if p not in abas_guardadas]
    paginas_mercado = [p for p in ["🧭 Decisão", "📍 POSITION", "🔀 Cenários", "🐂 Boi", "🔮 Preditivo", "📈 Lucros", "📉 Macro",
                                   "🏛️ Fiscal", "💵 Câmbio", "🌎 Estrangeiro", "🏢 FII"] if p not in abas_guardadas]
    paginas_acomp = [p for p in ["📰 Notícias", "🏦 Gestoras", "🔔 Gatilhos", "🗂️ Acompanhamento"]
                     if p not in abas_guardadas]
    ordem = paginas_analise + paginas_mercado + paginas_acomp

    pagina = _topbar(ordem)
    _hero(pagina)

    # Premissas aparecem só nas páginas de análise (num expander, não mais na lateral)
    if pagina in paginas_analise:
        with st.expander("⚙️ Premissas e cenários", expanded=False):
            c1, c2, c3, c4 = st.columns(4)
            tma = _pct_para_fracao(
                c1.number_input("TMA (%)", value=PREMISSAS_PADRAO["tma"] * 100, step=0.5)
            )
            retorno_alvo = _pct_para_fracao(
                c2.number_input("Retorno alvo P/L (%)", value=PREMISSAS_PADRAO["retorno_alvo_pl"] * 100, step=0.5)
            )
            anos_fase_1 = int(
                c3.number_input("Anos fase 1", value=PREMISSAS_PADRAO["anos_fase_1"], step=1, min_value=1)
            )
            anos_fase_2 = int(
                c4.number_input("Anos fase 2", value=PREMISSAS_PADRAO["anos_fase_2"], step=1, min_value=1)
            )
            st.markdown('<div class="ciano-label" style="margin:10px 0 6px;">Cenários — crescimento do EBIT</div>',
                        unsafe_allow_html=True)
            cols = st.columns(len(CENARIOS_PADRAO))
            valores_cenarios = {}
            for col, (nome, params) in zip(cols, CENARIOS_PADRAO.items()):
                col.markdown(f"**{nome.capitalize()}**")
                g1 = _pct_para_fracao(
                    col.number_input(f"{nome} — fase 1 (%)", value=params["crescimento_fase_1"] * 100,
                                     step=0.5, key=f"{nome}_g1")
                )
                g2 = _pct_para_fracao(
                    col.number_input(f"{nome} — fase 2 (%)", value=params["crescimento_fase_2"] * 100,
                                     step=0.5, key=f"{nome}_g2")
                )
                valores_cenarios[nome] = {"g1": g1, "g2": g2}

        prem = (tma, retorno_alvo, valores_cenarios, anos_fase_1, anos_fase_2)
        if pagina == "🔎 Empresa":
            _aba_empresa(*prem)
        elif pagina == "📊 Screener":
            _aba_screener(*prem)
        elif pagina == "⭐ Carteira":
            _aba_carteira(*prem)
        elif pagina == "🏅 Ranking":
            _aba_ranking(*prem)
    else:
        paginas_mercado_fn = {
            "🧭 Decisão": _aba_decisao, "📍 POSITION": _aba_position,
            "🔀 Cenários": _aba_cenarios, "🐂 Boi": _aba_boi, "🔮 Preditivo": _aba_preditivo,
            "📈 Lucros": _aba_lucros,
            "📉 Macro": _aba_macro, "🏛️ Fiscal": _aba_fiscal, "💵 Câmbio": _aba_cambio,
            "🌎 Estrangeiro": _aba_estrangeiro, "🏢 FII": _aba_fii,
            "📰 Notícias": _aba_noticias, "🏦 Gestoras": _aba_gestoras,
            "🔔 Gatilhos": _aba_gatilhos,
            "🗂️ Acompanhamento": _aba_acompanhamento,
        }
        paginas_mercado_fn[pagina]()


if __name__ == "__main__":
    main()
