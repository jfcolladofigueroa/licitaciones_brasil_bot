#!/usr/bin/env python3
"""
Borra de licitacoes.db las licitaciones SIN documentos que ya no sirven.

Añadido el 07/10/2026. La cola de "pendientes de descarga" llegó a 4.115,
pero solo 170 seguían abiertas. El resto era:
  - cerradas sin documentos (ya no se puede participar), y
  - filas sin fecha de cierre de hace más de 30 días, casi todas de agosto,
    cuando el fallback /publicacao grababa registros sin dataEncerramento.
Inflaban el contador y escondían lo que de verdad estaba abierto.

Qué borra (solo docs_baixados = 0, nunca algo con documentos en disco):
  1. data_encerramento < hoy
  2. data_encerramento IS NULL y data_encontrada hace más de DIAS_SIN_FECHA días
Y sus filas en triaje, notificacoes e historico_cambios.

Si una de las borradas sigue abierta de verdad, /proposta la devolverá con
fecha en la próxima pasada y entrará como nueva: no se pierde nada abierto.

Uso:
    python3 limpiar_sin_documentos.py            # simulación
    python3 limpiar_sin_documentos.py --borrar   # borra (copia de seguridad antes)
"""
import os
import shutil
import sqlite3
import sys
from datetime import date, datetime, timedelta

DB = "licitacoes.db"
DIAS_SIN_FECHA = 30
# Días de gracia para CANDIDATAS cerradas. Lo que esté en recurso o habilitação
# sin documentos (Sulina 33/2026) se protege en conservar.txt.
DIAS_CANDIDATA = 0   # 07/10: Jose prefiere borrarlas; lo vivo va en conservar.txt
# Ids que no se borran nunca, uno por línea (se puede crear a mano).
CONSERVAR = "conservar.txt"
BORRAR = "--borrar" in sys.argv

hoy = date.today().isoformat()
corte = (date.today() - timedelta(days=DIAS_SIN_FECHA)).isoformat()
corte_cand = (date.today() - timedelta(days=DIAS_CANDIDATA)).isoformat()

# ¿Está corriendo el bot? Si el último INICIO del log de hoy no tiene FIN,
# no se toca la base: el 07/10 a las 15:02 se lanzó esto en mitad de la pasada.
log = f"logs/monitor_{hoy}.log"
# run_bot.py la lanza como último paso con --desde-bot: ahí el log aún no
# tiene FIN, pero el monitor ya terminó y no hay nadie más escribiendo.
if os.path.exists(log) and "--desde-bot" not in sys.argv:
    txt = open(log, encoding="utf-8", errors="ignore").read()
    if txt.rfind("INICIO") > txt.rfind("FIN"):
        print("⛔ El bot está en marcha (log sin FIN). Lánzalo cuando termine.")
        sys.exit(1)
def _journal_caliente(ruta):
    # Con journal_mode=PERSIST el fichero se queda, pero con la cabecera a
    # ceros. Solo es "caliente" (transacción a medias) si conserva la firma.
    if not os.path.exists(ruta) or os.path.getsize(ruta) < 8:
        return False
    with open(ruta, "rb") as f:
        return f.read(8) == bytes.fromhex("d9d505f920a163d7")
if _journal_caliente(DB + "-journal"):
    print("⛔ Hay un journal pendiente (licitacoes.db-journal). Abre la base desde")
    print("   el Mac (por ejemplo, con el bot) para que SQLite lo resuelva primero.")
    sys.exit(1)

conservar = set()
if os.path.exists(CONSERVAR):
    conservar = {l.strip() for l in open(CONSERVAR) if l.strip() and not l.startswith("#")}

WHERE = """
    l.docs_baixados = 0 AND (
        (l.data_encerramento IS NOT NULL AND l.data_encerramento < ?
         AND NOT (COALESCE(t.bucket,'') = 'CANDIDATA' AND l.data_encerramento >= ?))
        OR (l.data_encerramento IS NULL AND substr(l.data_encontrada,1,10) < ?)
    )
"""

con = sqlite3.connect(DB)
cur = con.cursor()
# PERSIST: el journal se vacía en vez de borrarse. La carpeta, vista desde la
# VM de Cowork, no deja borrar ficheros, y con el modo por defecto (DELETE) el
# commit fallaba con "disk I/O error" al final (07/10/2026).
cur.execute("PRAGMA journal_mode=PERSIST")
ids = [r[0] for r in cur.execute(
    f"SELECT l.id FROM licitacoes l LEFT JOIN triaje t ON t.licitacao_id = l.id WHERE {WHERE}",
    (hoy, corte_cand, corte)) if r[0] not in conservar]
cerradas = sum(1 for i in ids if cur.execute(
    "SELECT data_encerramento IS NOT NULL FROM licitacoes WHERE id=?", (i,)).fetchone()[0])
total = cur.execute("SELECT COUNT(*) FROM licitacoes").fetchone()[0]

print(f"🧹 Licitaciones sin documentos que ya no sirven ({hoy})")
print(f"   cerradas                         : {cerradas}")
print(f"   sin fecha y de hace >{DIAS_SIN_FECHA} días   : {len(ids) - cerradas}")
print(f"   TOTAL a borrar                   : {len(ids)} de {total}")

if not BORRAR:
    print("\n🔍 SIMULACIÓN — no se ha borrado nada. Para borrar: --borrar")
    sys.exit(0)

if ids:
    copia = f"{DB}.bak_{datetime.now():%Y%m%d_%H%M%S}"
    shutil.copy2(DB, copia)
    print(f"💾 Copia de seguridad: {copia}")
    cur.execute("CREATE TEMP TABLE _borrar (id TEXT PRIMARY KEY)")
    cur.executemany("INSERT INTO _borrar VALUES (?)", [(i,) for i in ids])
    for tabla in ("triaje", "notificacoes", "historico_cambios"):
        cur.execute(f"DELETE FROM {tabla} WHERE licitacao_id IN (SELECT id FROM _borrar)")
        print(f"   {tabla}: {cur.rowcount} filas")
    cur.execute("DELETE FROM licitacoes WHERE id IN (SELECT id FROM _borrar)")
    print(f"   licitacoes: {cur.rowcount} filas")
    con.commit()
print("✅ Hecho.")
