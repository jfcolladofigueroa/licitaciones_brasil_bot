#!/usr/bin/env python3
"""
¿A qué % del estimado se homologa cada tipo de licitación?  (03/12/2026)

Coge de licitacoes.db (solo lectura) las licitaciones YA CERRADAS de cada
categoría, pide al PNCP sus ítems y los resultados homologados, y calcula
homologado / estimado. Si en una categoría la mediana es alta (p. ej. 60-90%),
el precio "aguanta"; si es baja (10-30%), se hunde.

Limitación: el PNCP no da cuántos participantes hubo, solo quién ganó y a cuánto.
Los ítems con valor estimado sigiloso (0) se saltan.

Uso:  licitaciones_env/bin/python precios_homologados.py            (hasta 80 por categoría)
      licitaciones_env/bin/python precios_homologados.py --max 200
Salida: precios_homologados.csv + resumen por pantalla.
"""
import argparse, csv, re, sqlite3, statistics, sys, time
from datetime import date, timedelta
import requests

BASE = "https://pncp.gov.br/api/pncp/v1/orgaos/{cnpj}/compras/{ano}/{seq}"
CATS = {
    "cesta_precos":  r"pesquisa de pre[cç]|cesta de pre[cç]|banco de pre[cç]",
    "almoxarifado":  r"almoxarifado|gest[aã]o patrimonial|controle patrimonial",
    "portal_web":    r"s[ií]tio (eletr[oô]nico|institucional)|portal institucional|site institucional|website",
    "email":         r"e-?mail institucional|correio eletr[oô]nico|webmail",
    "whatsapp":      r"whats ?app|chatbot|omnichannel|multiatendimento",
    "denuncias_ouv": r"den[uú]ncia|ouvidoria",
    "legislativo":   r"processo legislativo|sistema legislativo|gest[aã]o legislativa",
}
EXCL = r"licen[cç]a.*(microsoft|google|canva|adobe|autodesk|corel)|aquisi[cç][aã]o de (equipamentos|computadores)"

def get(s, url):
    for t in range(1, 4):
        try:
            r = s.get(url, timeout=40)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (204, 404):
                return None
            time.sleep(5 * t)
        except requests.RequestException:
            time.sleep(5 * t)
    return None

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--max", type=int, default=80)
    a = ap.parse_args()
    db = sqlite3.connect("file:licitacoes.db?mode=ro", uri=True)
    corte = (date.today() - timedelta(days=20)).isoformat()   # cerradas hace >20 días
    filas = db.execute("""SELECT id, objeto, valor_estimado, municipio, uf, modalidade, data_encerramento
        FROM licitacoes WHERE data_encerramento BETWEEN '2026-05-01' AND ? """, (corte,)).fetchall()
    s = requests.Session(); s.headers["Accept"] = "application/json"
    salida, resumen, mostrado = [], {}, False
    for cat, patron in CATS.items():
        sel = [f for f in filas if re.search(patron, f[1] or "", re.I) and not re.search(EXCL, f[1] or "", re.I)]
        sel = sel[: a.max]
        ratios = []
        print(f"\n🔎 {cat}: {len(sel)} cerradas a consultar", flush=True)
        for i, (lid, obj, vest, mun, uf, mod, enc) in enumerate(sel, 1):
            try:
                _, cnpj, ano, seq = lid.split("-")
            except ValueError:
                continue
            url = BASE.format(cnpj=cnpj, ano=ano, seq=seq)
            itens = get(s, url + "/itens?pagina=1&tamanhoPagina=100") or []
            if isinstance(itens, dict):
                itens = itens.get("data") or []
            est = hom = 0.0
            for it in itens:
                v = float(it.get("valorTotal") or 0)
                if v <= 0 or not it.get("temResultado"):
                    continue
                res = get(s, f"{url}/itens/{it.get('numeroItem')}/resultados") or []
                if isinstance(res, dict):
                    res = res.get("data") or [res]
                if res and not mostrado:
                    print("   (campos de un resultado:", sorted(res[0].keys())[:15], ")"); mostrado = True
                h = sum(float(r.get("valorTotalHomologado") or 0) for r in res)
                if h > 0:
                    est += v; hom += h
                time.sleep(0.3)
            if est > 0:
                ratio = hom / est
                ratios.append(ratio)
                salida.append([cat, lid, mun, uf, mod, enc, round(est, 2), round(hom, 2), round(ratio * 100, 1), (obj or "")[:150]])
            if i % 10 == 0:
                print(f"   {i}/{len(sel)} · con resultado: {len(ratios)}", flush=True)
            time.sleep(0.3)
        resumen[cat] = ratios
    with open("precios_homologados.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["categoria", "id", "municipio", "uf", "modalidade", "cierre", "estimado", "homologado", "pct_homologado", "objeto"])
        w.writerows(salida)
    print("\n=== % homologado sobre el estimado (por licitación) ===")
    print(f"{'categoria':15} {'n':>4} {'p25':>6} {'mediana':>8} {'p75':>6}")
    for cat, r in resumen.items():
        if len(r) >= 2:
            q = statistics.quantiles(r, n=4)
            print(f"{cat:15} {len(r):>4} {q[0]*100:>5.0f}% {statistics.median(r)*100:>7.0f}% {q[2]*100:>5.0f}%")
        else:
            print(f"{cat:15} {len(r):>4}   (pocos datos)")
    print("\nDetalle en precios_homologados.csv")

if __name__ == "__main__":
    sys.exit(main())
