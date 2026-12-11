"""
Registra o placar da semana no data/registro_placar.json (um por semana, nunca sobrescreve).

É a prova que não depende do passado. Rode uma vez por semana:

    py registrar_placar.py               # só grava
    py registrar_placar.py --publicar    # grava, faz commit SÓ do registro e envia ao GitHub
"""
import argparse
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
ARQ = "data/registro_placar.json"


def _git(*args):
    return subprocess.run(["git", *args], cwd=AQUI, capture_output=True, text=True)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description="Registra o placar semanal do Ibovespa.")
    ap.add_argument("--publicar", action="store_true",
                    help="commit só do registro e envio ao GitHub (branch atual e main)")
    args = ap.parse_args()

    import placar_ibov

    res = placar_ibov.registrar(placar_ibov.calcular())
    e = res["entrada"]
    if res["status"] == "ja_existia":
        print(f"Já existe registro da semana {e['semana']}. Nada a fazer.")
        return 0
    print(f"Registrado {e['semana']}: {e['posicao_regra']} (nota {e['nota_regra']}), "
          f"prévia do mês {e['nota_previa']}, Ibov {e['ibov']}.")

    if args.publicar:
        _git("add", ARQ)
        c = _git("commit", "-m", f"Registro semanal do placar ({e['semana']})", "--", ARQ)
        if c.returncode:
            print("Falha no commit:", c.stderr or c.stdout)
            return 3
        ramo = _git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        for alvo in dict.fromkeys([ramo, "main"]):
            p = _git("push", "origin", f"HEAD:{alvo}")
            print(f"Envio para {alvo}:", "ok" if p.returncode == 0 else p.stderr.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
