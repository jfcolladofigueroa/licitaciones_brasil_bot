#!/usr/bin/env python3
"""
Leilões do PNCP (modalidades 1 = Leilão Eletrônico e 13 = Leilão Presencial).

Añadido el 03/12/2026 a pedido de Jose. Es una lista APARTE de la de
licitaciones: aquí el órgano VENDE (Lei 14.133, art. 6º, XL), no compra.
No toca licitacoes.db: guarda en leiloes.db y exporta leiloes.csv con los
leilões abiertos, etiquetados por categoría.

Categorías (por palabras en el objeto): informatica, eletronicos, veiculos,
imoveis, otros. "otros" son los genéricos ("bens móveis inservíveis"...), que
a menudo traen lotes de todo: se guardan igual, el CSV los pone al final.

Lo que NO cubre: los leilões de la Receita Federal (sistema propio en el
e-CAC) y los de imóveis da União en VendasGov, que no pasan por este listado.

Uso:  python leiloes.py            (lo lanza run_bot.py en cada pasada)
      python leiloes.py --dias 60  (horizonte de cierre, por defecto 45)
"""
import argparse
import csv
import sqlite3
import sys
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

from apis_licitacoes import PNCP_API

BASE = Path(__file__).resolve().parent
DB = BASE / "leiloes.db"
CSV = BASE / "leiloes.csv"
MODALIDADES = {1: "Leilão - Eletrônico", 13: "Leilão - Presencial"}

CATEGORIAS = {
    "informatica": ["computador", "notebook", "laptop", "informatica", "impressora",
                    "monitor", "servidor", "nobreak", "desktop", "cpu", "tablet",
                    "equipamentos de ti", "estabilizador", "switch", "roteador"],
    "eletronicos": ["eletronic", "eletroeletronic", "celular", "smartphone", "televis",
                    "tv ", "eletrodomestic", "camera", "console", "videogame",
                    "telefone", "ar condicionado", "ar-condicionado", "mercadoria"],
    "veiculos": ["veiculo", "automovel", "automoveis", "carro", "motocicleta", "moto ",
                 "motos", "caminhao", "caminhoes", "onibus", "camionete", "caminhonete",
                 "utilitario", "sucata", "trator", "embarcac", "barco", "van "],
    "imoveis": ["imovel", "imoveis", "terreno", "casa ", "casas", "apartamento",
                "lote urbano", "lotes urbanos", "sala comercial", "edificac", "predio",
                "galpao", "area rural", "area urbana", "fazenda", "chacara"],
}
ORDEN = ["informatica", "eletronicos", "veiculos", "imoveis", "otros"]


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn") + " "


def categorias(objeto: str) -> list:
    o = _norm(objeto)
    cats = [c for c, palabras in CATEGORIAS.items() if any(p in o for p in palabras)]
    return cats or ["otros"]


def _db():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS leiloes (
        id TEXT PRIMARY KEY, modalidade TEXT, categorias TEXT, orgao TEXT,
        municipio TEXT, uf TEXT, valor_estimado REAL, data_encerramento TEXT,
        objeto TEXT, url TEXT, primera_vez TEXT, ultima_vez TEXT)""")
    return con


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dias", type=int, default=45)
    a = ap.parse_args()

    api = PNCP_API()
    data_final = (datetime.now() + timedelta(days=a.dias)).strftime("%Y%m%d")
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    con = _db()
    vistos, nuevos, fallos = 0, [], 0

    for mod, nombre in MODALIDADES.items():
        pagina, total = 1, None
        while True:
            r = api.buscar(data_final, mod, pagina=pagina, tamanho_pagina=50)
            if r.get("error"):
                fallos += 1
                print(f"   ⚠️ {nombre} pág. {pagina}: {r.get('error')}")
                break
            total = total or r.get("totalPaginas") or 1
            for item in r.get("data") or []:
                lic = api.parse_item(item)
                cats = ",".join(categorias(lic.objeto))
                vistos += 1
                existe = con.execute("SELECT 1 FROM leiloes WHERE id=?", (lic.id,)).fetchone()
                con.execute("""INSERT INTO leiloes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET data_encerramento=excluded.data_encerramento,
                    valor_estimado=excluded.valor_estimado, objeto=excluded.objeto,
                    categorias=excluded.categorias, ultima_vez=excluded.ultima_vez""",
                    (lic.id, nombre, cats, lic.orgao, lic.municipio, lic.uf,
                     lic.valor_estimado, lic.data_encerramento, lic.objeto, lic.url,
                     ahora, ahora))
                if not existe:
                    nuevos.append((cats, lic))
            con.commit()
            print(f"🔨 {nombre}: página {pagina}/{total}")
            if pagina >= total:
                break
            pagina += 1
            time.sleep(1)

    # CSV con los abiertos, por categoría y fecha de cierre
    hoy = datetime.now().strftime("%Y-%m-%d")
    filas = con.execute("""SELECT categorias, data_encerramento, uf, municipio, orgao,
        valor_estimado, objeto, url, primera_vez FROM leiloes
        WHERE data_encerramento IS NULL OR data_encerramento >= ?""", (hoy,)).fetchall()
    filas.sort(key=lambda f: (min(ORDEN.index(c) for c in f[0].split(",")), f[1] or "9999"))
    with open(CSV, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["categorias", "cierre", "uf", "municipio", "orgao", "valor_estimado",
                    "objeto", "url", "visto_por_primera_vez"])
        w.writerows(filas)

    print(f"\n🔨 Leilões: {vistos} vistos, {len(nuevos)} nuevos, {len(filas)} abiertos "
          f"en {CSV.name}" + (f", {fallos} consultas con fallo" if fallos else ""))
    for cats, lic in sorted(nuevos, key=lambda x: ORDEN.index(x[0].split(",")[0])):
        if cats != "otros":
            print(f"   [{cats}] {lic.uf} {lic.municipio} · cierra {lic.data_encerramento} · "
                  f"{(lic.objeto or '')[:110]}")
    con.close()
    return 1 if fallos and not vistos else 0


if __name__ == "__main__":
    sys.exit(main())
