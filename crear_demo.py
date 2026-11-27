"""Crea datos de prueba: un admin, 3 jugadores, 500 cartones fijos (de 4 cartas) y un pago por confirmar.

Uso:  python crear_demo.py
Las contraseñas aleatorias quedan en demo_credenciales.txt (no se suben a git).
"""
import json
import os
import secrets

import app as bingo
from werkzeug.security import generate_password_hash

USUARIOS = [('admin', 'Administrador Demo', '04140000001'), ('jugador1', 'Ana Pérez', '04140000002'),
            ('jugador2', 'Luis Gómez', '04140000003'), ('jugador3', 'María Rojas', '04140000004')]

c = bingo.conectar()
lineas = []
for alias, nombre, tel in USUARIOS:
    if c.execute("SELECT 1 FROM usuarios WHERE usuario = ?", (alias,)).fetchone():
        continue
    pw = secrets.token_urlsafe(9)
    c.execute("INSERT INTO usuarios (nombre, usuario, telefono, password_hash, creado) VALUES (?,?,?,?,?)",
              (nombre, alias, tel, generate_password_hash(pw), bingo.ahora()))
    lineas.append(f"{alias}: {pw}")

uid = {r['usuario']: r['id'] for r in c.execute("SELECT id, usuario FROM usuarios")}
if not c.execute("SELECT COUNT(*) FROM cartones").fetchone()[0]:
    por = bingo.cfg('cartas_por_carton', c)
    for i in range(1, 501):  # 500 cartones fijos
        bingo.crear_carton(c, f"{i:04d}", [bingo.generar_numeros() for _ in range(por)])
    # Cartones ya pagados (confirmados)
    for alias, seriales in (('jugador1', ['0001', '0002']), ('jugador2', ['0003']),
                            ('jugador3', ['0004']), ('admin', ['0005'])):
        for s in seriales:
            c.execute("UPDATE cartones SET estado = 'confirmado', usuario_id = ? WHERE serial = ?", (uid[alias], s))
    # Un pago reportado esperando confirmación (para ver la cola de pagos)
    cur = c.execute("INSERT INTO pagos (usuario_id, seriales, monto, banco, referencia, telefono_pago, creado) "
                    "VALUES (?,?,?,?,?,?,?)", (uid['jugador2'], json.dumps(['0006', '0007']), 1600, 'Banesco',
                                               '004512', '04140000003', bingo.ahora()))
    c.execute("UPDATE cartones SET estado = 'reportado', usuario_id = ?, pago_id = ? WHERE serial IN ('0006', '0007')",
              (uid['jugador2'], cur.lastrowid))
c.commit()
c.close()

if lineas:
    with open(os.path.join(bingo.BASE, 'demo_credenciales.txt'), 'a', encoding='utf-8') as f:
        f.write('\n'.join(lineas) + '\n')

with open(bingo.ENV_PATH, encoding='utf-8') as f:
    env = f.read()
if '\nADMIN_TELEFONOS=\n' in env:   # el admin de prueba entra por su teléfono
    with open(bingo.ENV_PATH, 'w', encoding='utf-8') as f:
        f.write(env.replace('\nADMIN_TELEFONOS=\n', '\nADMIN_TELEFONOS=04140000001\n'))

print(f"Listo. Usuarios nuevos: {len(lineas)}. Credenciales en demo_credenciales.txt")
