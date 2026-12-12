# -*- coding: utf-8 -*-
"""Busca automática de cartas novas das gestoras (usada pelo botão da aba Gestoras).

Testa os endereços conhecidos de cada gestora, baixa só o PDF que ainda não está
no feed, lê o texto e guarda um cartão com o trecho inicial da carta em
data/cartas_novas.json. Sem resumo editorial: isso continua sendo feito à parte.
Gestoras com acesso fechado (Vista, AZ Quest, Alaska/Kapitalo, Dahlia) não são cobertas.
"""
from __future__ import annotations

import io
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

_DATA = Path(__file__).parent / "data"
ARQ_NOVAS = _DATA / "cartas_novas.json"
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) atualizador-cartas/2.0"}
_TIMEOUT = 12


def carregar_novas() -> list:
    try:
        return json.loads(ARQ_NOVAS.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def _meses_recentes(n: int = 3, hoje: date | None = None) -> list[tuple[int, int]]:
    hoje = hoje or date.today()
    y, m, out = hoje.year, hoje.month, []
    for _ in range(n):
        out.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


def _maior_numero(urls: set[str], padrao: str, piso: int) -> int:
    nums = [int(x) for u in urls for x in re.findall(padrao, u)]
    return max(nums + [piso])


def candidatos(urls_conhecidas: set[str], hoje: date | None = None) -> list[tuple[str, str, str]]:
    """(gestora, categoria, url) a testar, a partir dos padrões de endereço conhecidos."""
    c: list[tuple[str, str, str]] = []
    meses = _meses_recentes(3, hoje)
    for (y, m) in meses:
        mm = f"{m:02d}"
        c.append(("Verde Asset", "Multimercado",
                  f"https://www.verdeasset.com.br/public/files/rel_gestao/158094/Verde-REL-{y}_{mm}.pdf"))
        c.append(("Verde Asset", "Ações",
                  f"https://www.verdeasset.com.br/public/files/rel_gestao/118/Acoes-REL-{y}_{mm}.pdf"))
        ny, nm = (y, m + 1) if m < 12 else (y + 1, 1)
        c.append(("Kinea", "Multimercado",
                  f"https://www.kinea.com.br/wp-content/uploads/{ny}/{nm:02d}/"
                  f"Carta-do-Gestor-Prev-Multimercado-{y}-{mm}.pdf"))
    ult_dyn = _maior_numero(urls_conhecidas, r"Carta-Dynamo-(\d+)\.pdf", 129)
    for num in range(ult_dyn + 1, ult_dyn + 4):
        for (y, m) in meses:
            c.append(("Dynamo", "Ações",
                      f"https://www.dynamo.com.br/wp-content/uploads/{y}/{m:02d}/Carta-Dynamo-{num}.pdf"))
    ult_atm = _maior_numero(urls_conhecidas, r"Carta-Atmos-(\d+)\.pdf", 33)
    for num in range(ult_atm + 1, ult_atm + 4):
        c.append(("Atmos", "Ações",
                  f"https://www.atmoscapital.com.br/documentos/cartas/Carta-Atmos-{num}.pdf"))
    return c


def _baixar_pdf(url: str) -> tuple[bytes, str] | None:
    """Devolve (bytes, last-modified) se o endereço for mesmo um PDF; senão None."""
    try:
        req = urllib.request.Request(url, headers=_UA)
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as r:
            if r.status != 200:
                return None
            dados = r.read()
            if not dados.startswith(b"%PDF"):
                return None
            return dados, r.headers.get("Last-Modified", "")
    except Exception:  # noqa: BLE001
        return None


def _texto_pdf(dados: bytes) -> str:
    import pypdf
    leitor = pypdf.PdfReader(io.BytesIO(dados))
    return "\n".join((p.extract_text() or "") for p in leitor.pages[:8])


def _trecho_inicial(texto: str, limite: int = 600) -> str:
    """Primeiro pedaço corrido do texto (pula linhas curtas de cabeçalho)."""
    linhas = [re.sub(r"\s+", " ", l).strip() for l in texto.splitlines()]
    avisos = ("não comercializa", "rentabilidade passada", "leia o regulamento", "fundo de investimento", "cvm",
              "oferta", "recomendação", "distribuidores", "opiniões", "relatório mensal", "prepostos", "gestão do fundo")
    corpo = " ".join(l for l in linhas if len(l) > 60 and not any(a in l.lower() for a in avisos))
    corpo = corpo[:limite]
    if re.search(r"rentabilidade|garantia|regulamento|resultados futuros", corpo, re.I):
        return ""  # começo da carta é aviso legal, não conteúdo
    if len(corpo) == limite:
        corpo = corpo.rsplit(" ", 1)[0] + "…"
    return corpo


def _data_da_carta(url: str, last_mod: str) -> str:
    m = re.search(r"(\d{4})[_-](\d{2})\.pdf$", url)
    try:
        if last_mod:
            return parsedate_to_datetime(last_mod).astimezone(timezone.utc).date().isoformat()
    except Exception:  # noqa: BLE001
        pass
    if m:
        return f"{m.group(1)}-{m.group(2)}-28"
    return date.today().isoformat()


def _titulo(gestora: str, url: str, categoria: str = "") -> str:
    m = re.search(r"(\d{4})[_-](\d{2})\.pdf$", url)
    if m:
        extra = f" ({categoria})" if gestora.startswith("Verde") else ""
        return f"Carta de {m.group(2)}/{m.group(1)}{extra}"
    n = re.search(r"-(\d+)\.pdf$", url)
    return f"Carta {n.group(1)}" if n else "Carta nova"


def buscar(urls_conhecidas: set[str], hoje: date | None = None) -> dict:
    """Procura e guarda cartas novas. Devolve {'novas': [...], 'testados': n}."""
    ja = set(urls_conhecidas) | {c.get("url") for c in carregar_novas()}
    alvos = [t for t in dict.fromkeys(candidatos(urls_conhecidas | ja, hoje)) if t[2] not in ja]
    with ThreadPoolExecutor(max_workers=8) as ex:
        achados = list(ex.map(lambda t: _baixar_pdf(t[2]), alvos))
    novas = []
    for (gestora, categoria, url), res in zip(alvos, achados):
        if not res:
            continue
        dados, last_mod = res
        try:
            texto = _texto_pdf(dados)
        except Exception:  # noqa: BLE001
            texto = ""
        novas.append({
            "id": re.sub(r"[^a-z0-9]+", "-", url.lower().split("/")[-1].replace(".pdf", "")).strip("-"),
            "gestora": gestora, "titulo": _titulo(gestora, url, categoria),
            "data": _data_da_carta(url, last_mod), "categoria": categoria, "url": url,
            "tese": _trecho_inicial(texto) or "Carta baixada; o resumo ainda não foi feito. Abra o PDF para ler.",
            "bullets": [], "ativos": [], "tags": ["sem resumo"], "automatica": True,
            "buscada_em": datetime.now().isoformat(timespec="minutes"),
        })
    if novas:
        try:
            ARQ_NOVAS.write_text(
                json.dumps(carregar_novas() + novas, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass  # sistema de arquivos só de leitura: as novas valem só nesta sessão
    return {"novas": novas, "testados": len(alvos)}
