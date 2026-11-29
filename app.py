"""Bingo Flash 75 — sala en vivo con cuentas de usuario, cartones y canto automático.

Un solo canto juega 4 premios, todos abiertos desde la primera bola
(cada uno se cierra cuando alguien lo gana; los empates valen hasta la bola siguiente):
  1) Bingo Rápido  (4 esquinas, línea horizontal, vertical, diagonal o cruz pequeña)
  2) Bingo Figura  (la figura la elige el admin antes de iniciar)
  3) Bingo 12      (12 de los 24 números)
  4) Cartón Lleno
"""
import os
import re
import json
import time
import secrets
import sqlite3
import threading
from datetime import datetime
from functools import wraps

from flask import (Flask, render_template, request, redirect, url_for, session,
                   jsonify, Response, g, flash, abort)
from werkzeug.security import generate_password_hash, check_password_hash

BASE = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.environ.get('ENV_PATH') or os.path.join(BASE, '.env')


# ----------------------------------------------------------------------------
# Configuración (.env)
# ----------------------------------------------------------------------------
def cargar_env():
    if not os.path.exists(ENV_PATH):
        with open(ENV_PATH, 'w', encoding='utf-8') as f:
            f.write(
                f"SECRET_KEY={secrets.token_hex(32)}\n"
                "# Teléfonos con acceso al panel de administración, separados por coma\n"
                "ADMIN_TELEFONOS=\n"
                "# Enlace de invitación al grupo de WhatsApp (opcional)\n"
                "WHATSAPP_GRUPO_URL=\n"
                "NOMBRE_SITIO=Bingo Flash 75\n"
            )
    with open(ENV_PATH, encoding='utf-8') as f:
        for linea in f:
            linea = linea.strip()
            if not linea or linea.startswith('#') or '=' not in linea:
                continue
            k, v = linea.split('=', 1)
            os.environ.setdefault(k.strip(), v.strip())


cargar_env()

DB_PATH = os.environ.get('DB_PATH') or os.path.join(BASE, 'bingo75.db')
def clave_tel(t):
    """Compara teléfonos por sus últimos 10 dígitos: 0414-1234567 = +58 414 1234567."""
    return re.sub(r'\D', '', t or '')[-10:]


# El admin se reconoce por el TELÉFONO (fijo), no por el alias (que el usuario puede cambiar)
ADMINS_TEL = {clave_tel(t) for t in os.environ.get('ADMIN_TELEFONOS', '').split(',') if len(clave_tel(t)) == 10}
WHATSAPP_GRUPO_URL = os.environ.get('WHATSAPP_GRUPO_URL', '').strip()
NOMBRE_SITIO = os.environ.get('NOMBRE_SITIO', 'Bingo Flash 75').strip() or 'Bingo Flash 75'

app = Flask(__name__)
app.secret_key = os.environ['SECRET_KEY']
# En producción (Easypanel) la app va detrás de un proxy con HTTPS: respeta X-Forwarded-For / -Proto
if os.environ.get('DETRAS_DE_PROXY') == '1':
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SEGURA') == '1',   # solo por HTTPS en producción
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,
)

# ----------------------------------------------------------------------------
# Velocidad: archivos estáticos con versión automática + caché larga, y respuestas comprimidas
# ----------------------------------------------------------------------------
import gzip as _gzip

ESTATICO_VER = str(int(time.time()))   # cambia en cada arranque (cada deploy): el navegador baja lo nuevo


@app.url_defaults
def _version_estatico(endpoint, values):
    if endpoint == 'static' and 'v' not in values:
        values['v'] = ESTATICO_VER


def _edad_estatico(filename):
    # Con ?v= el archivo no cambia nunca: un año de caché. Sin versión (audios, fondo del CSS): un día.
    return 31536000 if request.args.get('v') else 86400


app.get_send_file_max_age = _edad_estatico

COMPRIMIBLES = ('text/html', 'text/css', 'application/javascript', 'text/javascript', 'application/json', 'image/svg+xml')


@app.after_request
def _comprimir(r):
    if (r.status_code != 200 or 'Content-Encoding' in r.headers
            or r.mimetype not in COMPRIMIBLES or 'gzip' not in request.headers.get('Accept-Encoding', '')):
        return r
    r.direct_passthrough = False          # los estáticos llegan como archivo: se leen para comprimirlos (el canal en vivo no entra: es text/event-stream)
    datos = r.get_data()
    if len(datos) < 1024:
        return r
    r.set_data(_gzip.compress(datos, 6))
    r.headers['Content-Encoding'] = 'gzip'
    r.vary.add('Accept-Encoding')
    return r


def ahora():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')


# ----------------------------------------------------------------------------
# Base de datos (SQLite)
# ----------------------------------------------------------------------------
ESQUEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    usuario TEXT NOT NULL UNIQUE,
    telefono TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    creado TEXT NOT NULL
);
-- Un CARTÓN es lo que se vende; trae N CARTAS de 5x5 (N configurable, por defecto 4)
-- estado: disponible | reservado | reportado (pago por confirmar) | confirmado
CREATE TABLE IF NOT EXISTS cartones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    serial TEXT NOT NULL UNIQUE,
    estado TEXT NOT NULL DEFAULT 'disponible',
    usuario_id INTEGER REFERENCES usuarios(id),
    reservado_hasta REAL,
    pago_id INTEGER,
    creado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cartas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    carton_id INTEGER NOT NULL REFERENCES cartones(id),
    idx INTEGER NOT NULL,
    numeros TEXT NOT NULL,
    UNIQUE (carton_id, idx)
);
-- estado: reportado | confirmado | rechazado
CREATE TABLE IF NOT EXISTS pagos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
    seriales TEXT NOT NULL,
    monto REAL NOT NULL,
    banco TEXT,
    referencia TEXT NOT NULL,
    telefono_pago TEXT,
    estado TEXT NOT NULL DEFAULT 'reportado',
    motivo TEXT,
    creado TEXT NOT NULL,
    revisado TEXT,
    revisado_por TEXT
);
CREATE TABLE IF NOT EXISTS encuestas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pregunta TEXT NOT NULL,
    opciones TEXT NOT NULL,
    activa INTEGER NOT NULL DEFAULT 1,
    creada TEXT NOT NULL,
    cerrada TEXT
);
CREATE TABLE IF NOT EXISTS votos (
    encuesta_id INTEGER NOT NULL,
    usuario_id INTEGER NOT NULL,
    opcion TEXT NOT NULL,
    creado TEXT NOT NULL,
    PRIMARY KEY (encuesta_id, usuario_id)
);
-- Diseños de cartón Platino que el cliente guardó para volver a usarlos
CREATE TABLE IF NOT EXISTS disenos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
    nombre TEXT NOT NULL,
    cartas TEXT NOT NULL,
    creado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS config (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS partidas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    estado TEXT NOT NULL,
    figura_nombre TEXT,
    figura_mask TEXT,
    intervalo INTEGER,
    bolas TEXT NOT NULL DEFAULT '[]',
    premio_idx INTEGER NOT NULL DEFAULT 0,
    creada TEXT,
    iniciada TEXT,
    finalizada TEXT,
    motivo_fin TEXT
);
CREATE TABLE IF NOT EXISTS ganadores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    partida_id INTEGER NOT NULL,
    premio TEXT NOT NULL,
    usuario_id INTEGER NOT NULL,
    carton_serial TEXT NOT NULL,
    patron TEXT,
    bolas_cantadas INTEGER,
    creado TEXT NOT NULL
);
"""


def conectar():
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def db():
    if 'db' not in g:
        g.db = conectar()
    return g.db


@app.teardown_appcontext
def cerrar_db(_e):
    d = g.pop('db', None)
    if d is not None:
        d.close()


def init_db():
    c = conectar()
    c.executescript(ESQUEMA)
    cols = {r['name'] for r in c.execute("PRAGMA table_info(partidas)")}
    if 'premios' not in cols:   # premios configurados para cada canto
        c.execute("ALTER TABLE partidas ADD COLUMN premios TEXT")
    cols_c = {r['name'] for r in c.execute("PRAGMA table_info(cartones)")}
    if 'categoria' not in cols_c:  # bronce (al azar) · plata (fijo) · oro (fijo, limitado)
        c.execute("ALTER TABLE cartones ADD COLUMN categoria TEXT NOT NULL DEFAULT 'plata'")
    c.commit()
    # En el servidor (CARTONES_INICIALES=500,100) la base nueva arranca con sus cartones Plata y Oro
    ini = os.environ.get('CARTONES_INICIALES', '').split(',')
    if len(ini) == 2 and not c.execute("SELECT COUNT(*) FROM cartones").fetchone()[0]:
        generar_lote(c, 'plata', int(ini[0] or 0))
        generar_lote(c, 'oro', int(ini[1] or 0))
        c.commit()
    c.close()


# ----------------------------------------------------------------------------
# Reglas del Bingo 75
# ----------------------------------------------------------------------------
LETRAS = 'BINGO'
CENTRO = 12  # índice de la casilla libre (cartón 5x5, por filas)


def letra(n):
    return LETRAS[(n - 1) // 15]


def etiqueta(n):
    return f"{letra(n)}-{n}"


def _patrones_rapido():
    p = {}
    for r in range(5):
        p[f"Línea horizontal {r + 1}"] = [r * 5 + c for c in range(5)]
    for c in range(5):
        p[f"Línea vertical {LETRAS[c]}"] = [r * 5 + c for r in range(5)]
    p["Diagonal ↘"] = [0, 6, 12, 18, 24]
    p["Diagonal ↙"] = [4, 8, 12, 16, 20]
    p["4 esquinas"] = [0, 4, 20, 24]
    p["Cruz pequeña"] = [7, 11, 12, 13, 17]
    p["Cruz grande"] = [2, 10, 14, 22]  # solo las puntas: N1, B3, O3 y N5 (la cruz pequeña va aparte)
    return p


PATRONES_RAPIDO = _patrones_rapido()

# Figuras del Bingo Figura (índices 0-24 por filas; el 12 es el centro libre y no cuenta como chip)
FIGURAS = {
    # --- Fáciles (hasta 9 chips) ---
    'Letra Y': [0, 4, 6, 8, 12, 17, 22],
    'Flecha': [2, 6, 7, 8, 10, 14, 17, 22],
    'Número 1': [2, 6, 7, 17, 22, 21, 23],
    'Número 7': [0, 1, 2, 3, 4, 8, 12, 16, 20],
    'X grande': [0, 4, 6, 8, 12, 16, 18, 20, 24],
    'Cruz completa': [2, 7, 10, 11, 12, 13, 14, 17, 22],
    'Letra T': [0, 1, 2, 3, 4, 7, 12, 17, 22],
    'Letra L': [0, 5, 10, 15, 20, 21, 22, 23, 24],
    'Cuadro central': [6, 7, 8, 11, 12, 13, 16, 17, 18],
    'Rombo': [2, 6, 8, 10, 14, 16, 18, 22],
    # --- Medias (10 a 12 chips) ---
    'Letra F': [0, 1, 2, 3, 4, 5, 10, 11, 15, 20],
    'Árbol': [2, 6, 7, 8, 10, 11, 12, 13, 14, 17, 22],
    'Letra P': [0, 1, 2, 3, 5, 8, 10, 11, 12, 13, 15, 20],
    'Letra H': [0, 5, 10, 15, 20, 4, 9, 14, 19, 24, 11, 12, 13],
    'Letra Z': [0, 1, 2, 3, 4, 8, 12, 16, 20, 21, 22, 23, 24],
    'Letra N': [0, 5, 10, 15, 20, 4, 9, 14, 19, 24, 6, 12, 18],
    'Tablero': [0, 2, 4, 6, 8, 10, 14, 16, 18, 20, 22, 24],
    'Pirámide': [2, 7, 11, 13, 16, 17, 18, 20, 21, 22, 23, 24],
    'Reloj de arena': [1, 2, 3, 6, 7, 8, 16, 17, 18, 21, 22, 23],
    # --- Difíciles (13 a 15 chips) ---
    'Letra U': [0, 5, 10, 15, 20, 4, 9, 14, 19, 24, 21, 22, 23],
    'Letra C': [0, 1, 2, 3, 4, 5, 10, 15, 20, 21, 22, 23, 24],
    'Letra E': [0, 1, 2, 3, 4, 5, 10, 11, 15, 20, 21, 22, 23, 24],
    'Corazón': [1, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 18, 22],
    # --- Muy difíciles (16 chips o más) ---
    'Marco': [0, 1, 2, 3, 4, 5, 9, 10, 14, 15, 19, 20, 21, 22, 23, 24],
    'Cuatro sellos': [0, 1, 5, 6, 3, 4, 8, 9, 15, 16, 20, 21, 18, 19, 23, 24],
    'Doble marco': [0, 1, 2, 3, 4, 5, 9, 10, 14, 15, 19, 20, 21, 22, 23, 24, 6, 8, 16, 18],
}

# Formas predefinidas para el Bingo 12 (12 casillas, sin el centro)
FORMAS_DOCE = {
    'Dos líneas + 2': [0, 1, 2, 3, 4, 20, 21, 22, 23, 24, 11, 13],
    'Columnas B y O + 2': [0, 5, 10, 15, 20, 4, 9, 14, 19, 24, 7, 17],
    'Puente': [1, 6, 11, 16, 21, 3, 8, 13, 18, 23, 2, 22],
    'Rombo lleno': [2, 6, 7, 8, 10, 11, 13, 14, 16, 17, 18, 22],
    'Marco superior': [0, 1, 2, 3, 4, 5, 9, 10, 14, 15, 19, 20],
    'Copa': [0, 4, 5, 9, 11, 13, 16, 17, 18, 21, 22, 23],
    'Corazón pequeño': [1, 3, 5, 6, 8, 9, 11, 13, 16, 17, 18, 22],
    'Tres sellos': [0, 1, 5, 6, 3, 4, 8, 9, 20, 21, 15, 16],
    'X con alas': [0, 4, 6, 8, 16, 18, 20, 24, 1, 3, 21, 23],
    'T gruesa': [0, 1, 2, 3, 4, 6, 7, 8, 16, 17, 18, 22],
    'L gruesa': [0, 5, 10, 15, 20, 21, 22, 23, 24, 6, 11, 16],
    'Estrella': [2, 7, 17, 22, 10, 11, 13, 14, 6, 8, 16, 18],
    'Cuadro y esquinas': [6, 7, 8, 11, 13, 16, 17, 18, 0, 4, 20, 24],
    'Reloj de arena': [1, 2, 3, 6, 7, 8, 16, 17, 18, 21, 22, 23],
    'Avión': [2, 7, 17, 22, 10, 11, 13, 14, 20, 24, 21, 23],
    'Ventana': [0, 2, 4, 10, 14, 20, 22, 24, 7, 11, 13, 17],
    'Escalera': [0, 5, 6, 10, 11, 15, 16, 17, 20, 21, 22, 23],
    'Pirámide': [2, 7, 11, 13, 16, 17, 18, 20, 21, 22, 23, 24],
    'Tablero': [0, 2, 4, 6, 8, 10, 14, 16, 18, 20, 22, 24],
}

NIVELES = [('Fácil', 0, 9), ('Media', 10, 12), ('Difícil', 13, 15), ('Muy difícil', 16, 24)]


def nivel(mask):
    n = len([i for i in set(mask) if i != 12])
    return next(nombre for nombre, a, b in NIVELES if a <= n <= b)

TIPOS = {
    'rapido': '4 esquinas, línea horizontal, vertical, diagonal, cruz pequeña o cruz grande',
    'figura': 'Completa la figura',
    'doce': '12 de los 24 números de tu carta',
    'lleno': 'Los 24 números de tu carta',
}
NOMBRES_PREMIO = {'rapido': 'Bingo Rápido', 'figura': 'Bingo Figura', 'doce': 'Bingo 12', 'lleno': 'Cartón Lleno',
                  'figura2': 'Bingo Figura 2', 'acumulado': 'Acumulado'}


def chips(mask):
    """Casillas que hay que marcar (el centro es libre y no cuenta)."""
    return len([i for i in set(mask) if i != CENTRO])


def armar_premios(figura, doce=None, figura2=None, acumulado=None):
    """Lista de premios de un canto. Todos abiertos desde la primera bola."""
    premios = [
        {'id': 'rapido', 'tipo': 'rapido', 'nombre': 'Bingo Rápido', 'desc': TIPOS['rapido']},
        {'id': 'figura', 'tipo': 'figura', 'nombre': 'Bingo Figura', 'desc': TIPOS['figura'],
         'figura': figura['nombre'], 'mask': figura['mask'], 'chips': chips(figura['mask'])},
    ]
    if doce and doce.get('mask'):
        premios.append({'id': 'doce', 'tipo': 'doce', 'nombre': 'Bingo 12', 'desc': f"Forma: {doce['nombre']}",
                        'figura': doce['nombre'], 'mask': doce['mask'], 'chips': chips(doce['mask'])})
    else:
        premios.append({'id': 'doce', 'tipo': 'doce', 'nombre': 'Bingo 12', 'desc': TIPOS['doce'],
                        'figura': 'Libre', 'mask': None, 'chips': 12})
    if figura2 and figura2.get('mask'):
        premios.append({'id': 'figura2', 'tipo': 'figura', 'nombre': 'Bingo Figura 2', 'desc': TIPOS['figura'],
                        'figura': figura2['nombre'], 'mask': figura2['mask'], 'chips': chips(figura2['mask'])})
    if acumulado and acumulado.get('mask'):
        lim = int(acumulado.get('limite') or 30)
        premios.append({'id': 'acumulado', 'tipo': 'figura', 'nombre': 'Acumulado',
                        'desc': f"Completa la figura en {lim} bolas o menos", 'figura': acumulado['nombre'],
                        'mask': acumulado['mask'], 'chips': chips(acumulado['mask']), 'limite': lim})
    premios.append({'id': 'lleno', 'tipo': 'lleno', 'nombre': 'Cartón Lleno', 'desc': TIPOS['lleno'], 'chips': 24})
    return premios


# Compatibilidad: premios por defecto
PREMIOS = armar_premios({'nombre': 'X grande', 'mask': FIGURAS['X grande']})


def evaluar(numeros, bolas_set, premio, figura_mask=None):
    """Devuelve (gano, detalle). premio puede ser el dict del premio o (compat.) su tipo."""
    if isinstance(premio, str):
        premio = {'tipo': premio, 'mask': figura_mask}
    tipo = premio['tipo']
    cubierto = [n == 0 or n in bolas_set for n in numeros]
    if tipo == 'doce' and not premio.get('mask'):
        llevas = sum(1 for i, ok in enumerate(cubierto) if ok and i != CENTRO)
        return llevas >= 12, {'llevas': llevas, 'meta': 12}
    if tipo == 'rapido':
        patrones = PATRONES_RAPIDO
    elif tipo in ('figura', 'doce'):
        patrones = {premio.get('figura') or 'Figura': premio['mask']}
    else:
        patrones = {'Cartón lleno': list(range(25))}
    mejor = None
    for nombre, idxs in patrones.items():
        faltan = [numeros[i] for i in idxs if not cubierto[i]]
        if mejor is None or len(faltan) < len(mejor[1]):
            mejor = (nombre, faltan)
    return len(mejor[1]) == 0, {'patron': mejor[0], 'faltan': mejor[1]}


def generar_numeros():
    """Cartón aleatorio de Bingo 75: 25 casillas por filas, centro = 0 (libre)."""
    cols = [sorted(secrets.SystemRandom().sample(range(c * 15 + 1, c * 15 + 16), 5)) for c in range(5)]
    numeros = [cols[c][r] for r in range(5) for c in range(5)]
    numeros[CENTRO] = 0
    return numeros


def validar_numeros(numeros):
    if len(numeros) == 24:
        numeros = numeros[:CENTRO] + [0] + numeros[CENTRO:]
    if len(numeros) != 25:
        return None, 'Debe tener 24 números (o 25 con un 0 en el centro)'
    numeros[CENTRO] = 0
    vistos = set()
    for i, n in enumerate(numeros):
        if i == CENTRO:
            continue
        col = i % 5
        if not (col * 15 + 1 <= n <= col * 15 + 15):
            return None, f'El {n} no puede ir en la columna {LETRAS[col]}'
        if n in vistos:
            return None, f'El {n} está repetido'
        vistos.add(n)
    return numeros, None


# ----------------------------------------------------------------------------
# Configuración editable desde el admin (tabla config)
# ----------------------------------------------------------------------------
CONFIG_DEFECTO = {
    'cartas_por_carton': 4,
    'precio_carton': 800,          # Bs por cartón
    'reserva_minutos': 15,
    'max_reservas': 20,            # cartones que un cliente puede tener apartados a la vez
    'meta': {'activa': True, 'objetivo': 300},
    'proximo_canto': '',           # texto libre, ej. "Sábado 8:00 pm"
    'imagen': {'mostrar_enlace': False, 'enlace': ''},   # opciones de las imágenes para WhatsApp
    # Reparto de lo recaudado entre los premios (porcentajes) y redondeo de los montos
    'reparto': {'base': 300, 'redondeo': 1000,
                'porcentajes': {'rapido': 10, 'figura': 20, 'doce': 5, 'figura2': 0, 'lleno': 40, 'acumulado': 5},
                'activos': {'rapido': True, 'figura': True, 'doce': True, 'figura2': False, 'lleno': True, 'acumulado': True}},
    'acumulado_pozo': 0,           # Bs acumulados para el premio Acumulado
    # Categorías de cartón: todas al mismo precio (precio_carton) y con las mismas promociones.
    # Plata y Oro son juegos fijos distintos; Bronce se genera al azar; Platino lo arma el cliente.
    'categorias': {'bronce': {'activa': True}, 'plata': {'activa': True}, 'oro': {'activa': True}, 'platino': {'activa': True}},
    'acumulado_figura': {'nombre': 'Letra H', 'mask': [0, 5, 10, 15, 20, 4, 9, 14, 19, 24, 11, 12, 13]},  # se mantiene hasta que salga
    'promos': [
        {'id': 'p1', 'tipo': 'paquete', 'etiqueta': 'Combo 4', 'cantidad': 4, 'precio': 2800, 'activa': True},
        {'id': 'p2', 'tipo': 'nxm', 'etiqueta': 'Lleva 6, paga 5', 'lleva': 6, 'paga': 5, 'activa': False},
    ],
    'pago_movil': [
        {'id': 'm1', 'banco': 'Banco (0000)', 'telefono': '0414-0000000', 'cedula': 'V-00000000',
         'titular': 'Titular de la cuenta', 'activo': True},
    ],
}


def cfg(clave, c=None):
    con = c or conectar()
    fila = con.execute("SELECT valor FROM config WHERE clave = ?", (clave,)).fetchone()
    if c is None:
        con.close()
    return json.loads(fila['valor']) if fila else CONFIG_DEFECTO[clave]


def cfg_todo(c=None):
    return {k: cfg(k, c) for k in CONFIG_DEFECTO}


def guardar_cfg(c, clave, valor):
    c.execute("INSERT INTO config (clave, valor) VALUES (?, ?) ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
              (clave, json.dumps(valor, ensure_ascii=False)))


def opciones_precio(precio, promos):
    ops = [(1, precio, None)]
    for p in promos:
        if not p.get('activa'):
            continue
        if p.get('tipo') == 'nxm' and p.get('lleva', 0) > 0:
            ops.append((int(p['lleva']), int(p['paga']) * precio, p['etiqueta']))
        elif p.get('cantidad', 0) > 0:
            ops.append((int(p['cantidad']), float(p['precio']), p['etiqueta']))
    return ops


def calcular_precio(n, precio, promos):
    """Precio más barato para n cartones combinando precio unitario y promociones."""
    if n <= 0:
        return 0, []
    ops = opciones_precio(precio, promos)
    mejor = [(0, [])] + [(float('inf'), [])] * n
    for i in range(1, n + 1):
        for cant, pr, et in ops:
            if cant <= i and mejor[i - cant][0] + pr < mejor[i][0]:
                mejor[i] = (mejor[i - cant][0] + pr, mejor[i - cant][1] + ([et] if et else []))
    return mejor[n]


CATEGORIAS = ('plata', 'oro', 'bronce', 'platino')
NOMBRE_CAT = {'bronce': 'Bronce', 'plata': 'Plata', 'oro': 'Oro', 'platino': 'Platino'}
PROPIAS = ('bronce', 'platino')   # se crean para un cliente: nadie más las ve y, si no se pagan, se borran
PREFIJO = {'oro': 'OR-', 'bronce': 'BR-', 'platino': 'PL-'}


def total_seleccion(c, categorias_lista):
    """Total a pagar: todas las categorías valen lo mismo y las promociones cuentan todos los cartones."""
    if not categorias_lista:
        return 0, []
    return calcular_precio(len(categorias_lista), float(cfg('precio_carton', c)),
                           [p for p in cfg('promos', c) if p.get('activa')])


def cartas_en_juego(c):
    """Cartas de todos los cartones vigentes (no cuentan los Platino ya jugados). Sirve para no repetir cartones."""
    return {r['numeros'] for r in c.execute("SELECT ca.numeros FROM cartas ca JOIN cartones ct ON ct.id = ca.carton_id "
                                            "WHERE ct.estado != 'jugado'")}


def cartas_nuevas(c, cuantas, existentes=None):
    existentes = cartas_en_juego(c) if existentes is None else existentes
    lista = []
    while len(lista) < cuantas:
        nums = generar_numeros()
        clave = json.dumps(nums)
        if clave not in existentes:
            existentes.add(clave)
            lista.append(nums)
    return lista


def siguiente_serial(c, categoria):
    if categoria == 'plata':
        n = c.execute("SELECT MAX(CAST(serial AS INTEGER)) FROM cartones WHERE categoria = 'plata'").fetchone()[0] or 0
        return f"{n + 1:04d}"
    pre = PREFIJO[categoria]
    n = c.execute(f"SELECT MAX(CAST(substr(serial, {len(pre) + 1}) AS INTEGER)) FROM cartones WHERE serial LIKE ?",
                  (pre + '%',)).fetchone()[0] or 0
    return f"{pre}{n + 1:03d}" if categoria == 'oro' else f"{pre}{n + 1:05d}"


def generar_lote(c, categoria, cantidad):
    por = int(cfg('cartas_por_carton', c))
    existentes = cartas_en_juego(c)
    for _ in range(max(0, cantidad)):
        crear_carton(c, siguiente_serial(c, categoria), cartas_nuevas(c, por, existentes), categoria)


def etiqueta_carta(serial, idx):
    return f"{serial}-{idx}"


def borrar_cartones(c, ids):
    for i in ids:
        c.execute("DELETE FROM cartas WHERE carton_id = ?", (i,))
        c.execute("DELETE FROM cartones WHERE id = ?", (i,))


def liberar_vencidas(c):
    # Los Bronce se crearon solo para ese cliente: si no los pagó, se borran
    vencidos = [r['id'] for r in c.execute("SELECT id FROM cartones WHERE categoria IN ('bronce', 'platino') AND estado = 'reservado' "
                                           "AND reservado_hasta < ?", (time.time(),))]
    if vencidos:
        borrar_cartones(c, vencidos)
        c.commit()
    n = c.execute("UPDATE cartones SET estado = 'disponible', usuario_id = NULL, reservado_hasta = NULL "
                  "WHERE estado = 'reservado' AND reservado_hasta < ?", (time.time(),)).rowcount
    if n:
        c.commit()
    return n


def cartas_de_cartones(c, ids):
    if not ids:
        return {}
    marcas = ','.join('?' * len(ids))
    res = {}
    for f in c.execute(f"SELECT carton_id, idx, numeros FROM cartas WHERE carton_id IN ({marcas}) ORDER BY idx", ids):
        res.setdefault(f['carton_id'], []).append({'idx': f['idx'], 'numeros': json.loads(f['numeros'])})
    return res


def crear_carton(c, serial, lista_numeros, categoria='plata'):
    cur = c.execute("INSERT INTO cartones (serial, creado, categoria) VALUES (?, ?, ?)", (serial, ahora(), categoria))
    for i, nums in enumerate(lista_numeros, 1):
        c.execute("INSERT INTO cartas (carton_id, idx, numeros) VALUES (?,?,?)", (cur.lastrowid, i, json.dumps(nums)))
    return cur.lastrowid


def estado_meta(c):
    meta = cfg('meta', c)
    vendidos = c.execute("SELECT COUNT(*) FROM cartones WHERE estado = 'confirmado'").fetchone()[0]
    return {'activa': bool(meta.get('activa')), 'objetivo': int(meta.get('objetivo') or 0), 'vendidos': vendidos}


# ----------------------------------------------------------------------------
# Motor del canto (en memoria + respaldo en SQLite)
# ----------------------------------------------------------------------------
class Juego:
    def __init__(self):
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.version = 0
        self.ev_id = 0
        self.eventos = []
        self.hilo_id = 0
        self.venta_version = 0  # cambia cada vez que se reserva/libera/vende un cartón
        self.reset(None)

    def aviso_venta(self):
        """Avisa a todas las pantallas abiertas que la disponibilidad de cartones cambió."""
        with self.lock:
            self.venta_version += 1
            self.version += 1
            self.cond.notify_all()

    def reset(self, partida_id, figura=None, intervalo=8, premios=None):
        self.partida_id = partida_id
        self.estado = 'sin_partida' if partida_id is None else 'espera'
        self.bolas = []
        self.cerrados = set()  # premios que ya tienen ganador y no aceptan más empates
        self.figura = figura or {'nombre': 'X grande', 'mask': FIGURAS['X grande']}
        self.premios = premios or armar_premios(self.figura)
        self.ganadores = {p['id']: [] for p in self.premios}
        self.figura = figura or {'nombre': 'X grande', 'mask': FIGURAS['X grande']}
        self.intervalo = intervalo
        self.proxima = None
        self.motivo_fin = None

    # --- utilidades internas (llamar con el lock tomado) ---
    def _emitir(self, tipo, **datos):
        self.ev_id += 1
        self.eventos.append({'id': self.ev_id, 'tipo': tipo, 'partida_id': self.partida_id, **datos})
        self.eventos = self.eventos[-30:]
        self.version += 1
        self.cond.notify_all()

    def _persistir(self):
        if self.partida_id is None:
            return
        c = conectar()
        c.execute("UPDATE partidas SET estado=?, bolas=?, intervalo=?, motivo_fin=? WHERE id=?",
                  (self.estado, json.dumps(self.bolas), self.intervalo, self.motivo_fin, self.partida_id))
        c.commit()
        c.close()

    def _finalizar(self, motivo):
        self.estado = 'terminado'
        self.motivo_fin = motivo
        self.proxima = None
        self.hilo_id += 1  # detiene el hilo del canto
        c = conectar()
        c.execute("UPDATE partidas SET finalizada=? WHERE id=?", (ahora(), self.partida_id))
        # Pozo acumulado: este canto aporta su % de lo recaudado; si alguien ganó el Acumulado, se paga y vuelve a 0
        try:
            rep_ = cfg('reparto', c)
            vendidos = c.execute("SELECT COUNT(*) FROM cartones WHERE estado = 'confirmado'").fetchone()[0]
            red = max(1, int(rep_.get('redondeo') or 1))
            aporte = round(vendidos * float(cfg('precio_carton', c)) * float(rep_['porcentajes'].get('acumulado', 0)) / 100 / red) * red
            pozo = float(cfg('acumulado_pozo', c)) + aporte
            if self.ganadores.get('acumulado'):
                pozo = 0
            guardar_cfg(c, 'acumulado_pozo', pozo)
        except Exception:
            pass
        # Los Platino valen para un solo canto: quedan como jugados (el diseño guardado sigue en "Mis diseños")
        c.execute("UPDATE cartones SET estado = 'jugado' WHERE categoria = 'platino' AND estado = 'confirmado'")
        c.commit()
        c.close()
        self._persistir()
        self._emitir('fin', motivo=motivo)

    def abiertos(self):
        return [p['id'] for p in self.premios if p['id'] not in self.cerrados]

    def _sacar_bola(self):
        # Los premios ganados con la bola anterior se cierran (los empates ya tuvieron su chance)
        for pid in self.abiertos():
            if self.ganadores[pid]:
                self.cerrados.add(pid)
                self._emitir('cerrado', premio=pid)
        # El acumulado solo vale hasta su bola límite: si nadie lo hizo, se cierra
        for p in self.premios:
            if p.get('limite') and p['id'] not in self.cerrados and not self.ganadores[p['id']] \
                    and len(self.bolas) >= p['limite']:
                self.cerrados.add(p['id'])
                self._emitir('acumulado_no_salio', premio=p['id'], limite=p['limite'])
        if 'lleno' in self.cerrados or not self.abiertos():
            self._finalizar('¡Cartón lleno cantado! Fin del canto')
            return
        restantes = [n for n in range(1, 76) if n not in self.bolas]
        if not restantes:
            self._finalizar('Se cantaron las 75 bolas')
            return
        n = secrets.choice(restantes)
        self.bolas.append(n)
        self.proxima = time.time() + self.intervalo
        self._persistir()
        self._emitir('bola', numero=n)

    def _bucle(self, hilo_id):
        while True:
            with self.lock:
                if self.hilo_id != hilo_id or self.estado not in ('jugando', 'pausa'):
                    return
                if self.estado == 'jugando' and self.proxima and time.time() >= self.proxima:
                    self._sacar_bola()
            time.sleep(0.25)

    def _arrancar_hilo(self):
        self.hilo_id += 1
        threading.Thread(target=self._bucle, args=(self.hilo_id,), daemon=True).start()

    # --- acciones del admin ---
    def nueva_partida(self, figura, intervalo, premios=None):
        with self.lock:
            if self.estado in ('jugando', 'pausa'):
                return 'Termina el canto actual antes de crear otro'
            c = conectar()
            cur = c.execute(
                "INSERT INTO partidas (estado, figura_nombre, figura_mask, intervalo, creada, premios) VALUES (?,?,?,?,?,?)",
                ('espera', figura['nombre'], json.dumps(figura['mask']), intervalo, ahora(),
                 json.dumps(premios or armar_premios(figura), ensure_ascii=False)))
            c.commit()
            pid = cur.lastrowid
            c.close()
            self.hilo_id += 1
            self.reset(pid, figura, intervalo, premios)
            self._emitir('nueva', figura=figura['nombre'])
            return None

    def iniciar(self):
        with self.lock:
            if self.estado != 'espera':
                return 'No hay un canto listo para iniciar'
            self.estado = 'jugando'
            self.proxima = time.time() + 3
            c = conectar()
            c.execute("UPDATE partidas SET iniciada=? WHERE id=?", (ahora(), self.partida_id))
            c.commit()
            c.close()
            self._persistir()
            self._arrancar_hilo()
            self._emitir('inicio')
            return None

    def pausar(self):
        with self.lock:
            if self.estado != 'jugando':
                return 'El canto no está en curso'
            self.estado = 'pausa'
            self.proxima = None
            self._persistir()
            self._emitir('pausa')
            return None

    def reanudar(self):
        with self.lock:
            if self.estado != 'pausa':
                return 'El canto no está en pausa'
            self.estado = 'jugando'
            self.proxima = time.time() + 3
            self._persistir()
            self._arrancar_hilo()
            self._emitir('reanuda')
            return None

    def terminar(self):
        with self.lock:
            if self.estado not in ('espera', 'jugando', 'pausa'):
                return 'No hay canto activo'
            self._finalizar('Canto terminado por el administrador')
            return None

    def cambiar_intervalo(self, segundos):
        with self.lock:
            self.intervalo = segundos
            if self.estado == 'jugando' and self.proxima:
                self.proxima = min(self.proxima, time.time() + segundos)
            self._persistir()
            self._emitir('intervalo', segundos=segundos)

    # --- reclamo de BINGO de un jugador ---
    def _faltan_txt(self, premio, det):
        if 'llevas' in det:
            return f"para {premio['nombre']} llevas {det['llevas']} de 12"
        faltan = det['faltan']
        lista = ', '.join(etiqueta(n) for n in faltan[:5]) + ('…' if len(faltan) > 5 else '')
        donde = f"{premio['nombre']} ({det['patron']})" if premio['tipo'] == 'rapido' else premio['nombre']
        if len(faltan) == 1:
            return f"para {donde} aún no ha salido el {lista}"
        return f"para {donde} aún no han salido {lista}"

    def reclamar(self, usuario, carton, marcas):
        """Revisa TODOS los premios abiertos y entrega los que el cartón cumpla."""
        with self.lock:
            if self.estado not in ('jugando', 'pausa'):
                return {'ok': False, 'titulo': 'No hay canto en curso',
                        'mensaje': 'Espera a que empiece el próximo canto.'}
            numeros = carton['numeros']
            bset = set(self.bolas)
            ganados, ya_tenia, cercanos = [], [], []
            for premio in self.premios:
                if premio['id'] in self.cerrados:
                    continue
                if any(gn['serial'] == carton['serial'] for gn in self.ganadores[premio['id']]):
                    ya_tenia.append(premio['nombre'])
                    continue
                if premio.get('limite') and len(self.bolas) > premio['limite']:
                    continue
                gano, det = evaluar(numeros, bset, premio)
                if gano:
                    patron = premio.get('figura') if premio['tipo'] in ('figura', 'doce') and premio.get('mask') else \
                        ('12 números' if premio['tipo'] == 'doce' else det.get('patron'))
                    ganador = {'usuario': usuario['usuario'], 'serial': carton['serial'],
                               'patron': patron, 'bolas': len(self.bolas)}
                    self.ganadores[premio['id']].append(ganador)
                    c = conectar()
                    c.execute("INSERT INTO ganadores (partida_id, premio, usuario_id, carton_serial, patron, "
                              "bolas_cantadas, creado) VALUES (?,?,?,?,?,?,?)",
                              (self.partida_id, premio['id'], usuario['id'], carton['serial'],
                               ganador['patron'], len(self.bolas), ahora()))
                    c.commit()
                    c.close()
                    self._emitir('ganador', premio=premio['id'], **ganador)
                    ganados.append(f"{premio['nombre']} ({ganador['patron']})")
                else:
                    resto = 12 - det['llevas'] if 'llevas' in det else len(det['faltan'])
                    cercanos.append((resto, premio, det))

            if ganados:
                return {'ok': True, 'gano': True, 'titulo': '¡BINGO validado!',
                        'mensaje': f"Carta #{carton['serial']} ganó: " + ' · '.join(ganados) + '. ¡Felicidades!'}
            if ya_tenia and not cercanos:
                return {'ok': True, 'gano': True, 'titulo': '¡Ya está validado!',
                        'mensaje': f"Tu carta #{carton['serial']} ya ganó " + ', '.join(ya_tenia) + '.'}

            partes = []
            mal_marcadas = sorted(n for n in set(marcas) if n in numeros and n != 0 and n not in bset)
            if mal_marcadas:
                partes.append('Marcaste ' + ', '.join(etiqueta(n) for n in mal_marcadas[:6]) +
                              (' que aún no ha salido.' if len(mal_marcadas) == 1 else ' que aún no han salido.'))
            cercanos.sort(key=lambda x: x[0])
            if cercanos:
                frase = self._faltan_txt(cercanos[0][1], cercanos[0][2])
                partes.append(frase[0].upper() + frase[1:] + '.')
            return {'ok': True, 'gano': False, 'titulo': '¡Todavía no es Bingo!', 'mensaje': ' '.join(partes)}

    def snapshot(self):
        with self.lock:
            premios = []
            for p in self.premios:
                gan = self.ganadores[p['id']]
                estado = 'cerrado' if p['id'] in self.cerrados else ('ganado' if gan else 'abierto')
                premios.append({**p, 'ganadores': gan, 'estado': estado})
            return {
                'partida_id': self.partida_id,
                'estado': self.estado,
                'bolas': self.bolas,
                'abiertos': self.abiertos(),
                'premios': premios,
                'figura': self.figura,
                'intervalo': self.intervalo,
                'proxima_en': round(max(0.0, self.proxima - time.time()), 2) if self.proxima else None,
                'motivo_fin': self.motivo_fin,
                'eventos': self.eventos,
                'version': self.version,
                'venta_version': self.venta_version,
            }

    def recuperar(self):
        """Al reiniciar el servidor, retoma el último canto activo (en pausa)."""
        c = conectar()
        r = c.execute("SELECT * FROM partidas ORDER BY id DESC LIMIT 1").fetchone()
        if r and r['estado'] in ('espera', 'jugando', 'pausa'):
            self.reset(r['id'], {'nombre': r['figura_nombre'], 'mask': json.loads(r['figura_mask'])},
                       r['intervalo'] or 8, json.loads(r['premios']) if r['premios'] else None)
            self.bolas = json.loads(r['bolas'])
            filas = c.execute("SELECT g.*, u.usuario FROM ganadores g JOIN usuarios u ON u.id = g.usuario_id "
                              "WHERE g.partida_id = ? ORDER BY g.id", (r['id'],)).fetchall()
            for f in filas:
                self.ganadores.setdefault(f['premio'], []).append({'usuario': f['usuario'], 'serial': f['carton_serial'],
                                                    'patron': f['patron'], 'bolas': f['bolas_cantadas']})
                self.cerrados.add(f['premio'])
            self.estado = 'espera' if r['estado'] == 'espera' else 'pausa'
        c.close()


juego = Juego()


# ----------------------------------------------------------------------------
# Sesión, CSRF y permisos
# ----------------------------------------------------------------------------
@app.before_request
def antes():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(24)
    g.usuario = None
    uid = session.get('uid')
    if uid:
        g.usuario = db().execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone()
        if g.usuario is None:
            session.pop('uid', None)
    if request.method == 'POST':
        token = request.form.get('csrf') or request.headers.get('X-CSRF') or ''
        if not secrets.compare_digest(token, session['csrf']):
            abort(400, 'Sesión vencida, recarga la página.')


def es_admin():
    return g.usuario is not None and clave_tel(g.usuario['telefono']) in ADMINS_TEL


@app.context_processor
def contexto():
    return {'csrf': session.get('csrf', ''), 'usuario': g.get('usuario'), 'es_admin': es_admin(),
            'whatsapp_url': WHATSAPP_GRUPO_URL, 'nombre_sitio': NOMBRE_SITIO}


def login_requerido(f):
    @wraps(f)
    def envoltura(*a, **kw):
        if g.usuario is None:
            if request.path.startswith(('/api/', '/admin/api/')):
                return jsonify({'ok': False, 'mensaje': 'Inicia sesión'}), 401
            return redirect(url_for('login', next=request.path))
        return f(*a, **kw)
    return envoltura


def admin_requerido(f):
    @wraps(f)
    def envoltura(*a, **kw):
        if not es_admin():
            if request.path.startswith('/admin/api/'):
                return jsonify({'ok': False, 'mensaje': 'Sin permiso'}), 403
            abort(404)
        return f(*a, **kw)
    return envoltura


# Límite simple de intentos de login por IP
_intentos = {}


def demasiados_intentos(ip):
    ahora_ts = time.time()
    lista = [t for t in _intentos.get(ip, []) if ahora_ts - t < 600]
    _intentos[ip] = lista
    return len(lista) >= 10


# ----------------------------------------------------------------------------
# Cuentas
# ----------------------------------------------------------------------------
RE_USUARIO = re.compile(r'^[a-z0-9_.]{3,20}$')


def limpiar_telefono(t):
    return re.sub(r'[^\d+]', '', t or '')


@app.route('/registro', methods=['GET', 'POST'])
def registro():
    if g.usuario:
        return redirect(url_for('sala'))
    datos = {'nombre': '', 'usuario': '', 'telefono': ''}
    if request.method == 'POST':
        datos = {k: (request.form.get(k) or '').strip() for k in datos}
        datos['usuario'] = datos['usuario'].lower()
        pw, pw2 = request.form.get('password') or '', request.form.get('password2') or ''
        errores = []
        if not 2 <= len(datos['nombre']) <= 60:
            errores.append('Escribe tu nombre y apellido.')
        if not RE_USUARIO.match(datos['usuario']):
            errores.append('El usuario debe tener de 3 a 20 caracteres: letras, números, punto o guion bajo.')
        tel = limpiar_telefono(datos['telefono'])
        if not 10 <= len(tel.lstrip('+')) <= 15:
            errores.append('Escribe un teléfono de WhatsApp válido (ej. 0414-1234567).')
        if len(pw) < 6:
            errores.append('La contraseña debe tener al menos 6 caracteres.')
        elif pw != pw2:
            errores.append('Las contraseñas no coinciden.')
        if not errores and db().execute("SELECT 1 FROM usuarios WHERE usuario = ?", (datos['usuario'],)).fetchone():
            errores.append('Ese usuario ya existe, elige otro.')
        if not errores and any(clave_tel(r['telefono']) == clave_tel(tel) for r in db().execute("SELECT telefono FROM usuarios")):
            errores.append('Ese teléfono ya tiene una cuenta. Inicia sesión.')
        if errores:
            for e in errores:
                flash(e, 'error')
        else:
            cur = db().execute("INSERT INTO usuarios (nombre, usuario, telefono, password_hash, creado) "
                               "VALUES (?,?,?,?,?)",
                               (datos['nombre'], datos['usuario'], tel, generate_password_hash(pw), ahora()))
            db().commit()
            session.clear()
            session['uid'] = cur.lastrowid
            session.permanent = True
            flash(f"¡Bienvenido, {datos['nombre'].split()[0]}! Tu cuenta está lista.", 'ok')
            return redirect(url_for('perfil'))
    return render_template('registro.html', datos=datos)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if g.usuario:
        return redirect(url_for('sala'))
    alias = ''
    if request.method == 'POST':
        ip = request.headers.get('X-Forwarded-For', request.remote_addr or '').split(',')[0].strip()
        alias = (request.form.get('usuario') or '').strip().lower()
        if demasiados_intentos(ip):
            flash('Demasiados intentos. Espera unos minutos.', 'error')
        else:
            u = db().execute("SELECT * FROM usuarios WHERE usuario = ?", (alias,)).fetchone()
            if u and check_password_hash(u['password_hash'], request.form.get('password') or ''):
                session.clear()
                session['uid'] = u['id']
                session.permanent = True
                destino = request.args.get('next') or ''
                return redirect(destino if destino.startswith('/') and not destino.startswith('//')
                                else url_for('sala'))
            _intentos.setdefault(ip, []).append(time.time())
            flash('Usuario o contraseña incorrectos.', 'error')
    return render_template('login.html', alias=alias)


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('login'))


def cartas_confirmadas(uid):
    """Cartas (5x5) de los cartones CONFIRMADOS del jugador: son las que juegan en la sala."""
    c = db()
    filas = c.execute("SELECT id, serial, categoria FROM cartones WHERE usuario_id = ? AND estado = 'confirmado' "
                      "ORDER BY categoria = 'oro' DESC, categoria = 'plata' DESC, serial", (uid,)).fetchall()
    cartas = cartas_de_cartones(c, [f['id'] for f in filas])
    res = []
    for f in filas:
        for ca in cartas.get(f['id'], []):
            res.append({'serial': etiqueta_carta(f['serial'], ca['idx']), 'carton': f['serial'],
                        'idx': ca['idx'], 'numeros': ca['numeros'], 'categoria': f['categoria']})
    return res


@app.route('/perfil', methods=['GET', 'POST'])
@login_requerido
def perfil():
    if request.method == 'POST':
        accion = request.form.get('accion')
        if accion == 'datos':
            nombre = (request.form.get('nombre') or '').strip()
            alias = (request.form.get('usuario') or '').strip().lower()
            if not 2 <= len(nombre) <= 60:
                flash('Escribe tu nombre y apellido.', 'error')
            elif not RE_USUARIO.match(alias):
                flash('El usuario debe tener de 3 a 20 caracteres: letras, números, punto o guion bajo.', 'error')
            elif alias != g.usuario['usuario'] and db().execute(
                    "SELECT 1 FROM usuarios WHERE usuario = ?", (alias,)).fetchone():
                flash('Ese usuario ya existe, elige otro.', 'error')
            else:
                db().execute("UPDATE usuarios SET nombre = ?, usuario = ? WHERE id = ?",
                             (nombre, alias, g.usuario['id']))
                db().commit()
                flash('Datos actualizados.', 'ok')
        elif accion == 'password':
            actual = request.form.get('actual') or ''
            nueva = request.form.get('nueva') or ''
            if not check_password_hash(g.usuario['password_hash'], actual):
                flash('La contraseña actual no es correcta.', 'error')
            elif len(nueva) < 6 or nueva != (request.form.get('nueva2') or ''):
                flash('La nueva contraseña debe tener 6+ caracteres y coincidir.', 'error')
            else:
                db().execute("UPDATE usuarios SET password_hash = ? WHERE id = ?",
                             (generate_password_hash(nueva), g.usuario['id']))
                db().commit()
                flash('Contraseña cambiada.', 'ok')
        return redirect(url_for('perfil'))

    c = db()
    premios = c.execute(
        "SELECT g.premio, g.carton_serial, g.patron, g.bolas_cantadas, g.creado, g.partida_id "
        "FROM ganadores g WHERE g.usuario_id = ? ORDER BY g.id DESC LIMIT 50", (g.usuario['id'],)).fetchall()
    conteo = {r['estado']: r['n'] for r in c.execute(
        "SELECT estado, COUNT(*) AS n FROM cartones WHERE usuario_id = ? GROUP BY estado", (g.usuario['id'],))}
    return render_template('perfil.html', premios=premios, conteo=conteo,
                           premio_nombre=NOMBRES_PREMIO)


# ----------------------------------------------------------------------------
# Sala en vivo + API del jugador
# ----------------------------------------------------------------------------
@app.route('/')
def sala():
    return render_template('sala.html')


@app.route('/api/estado')
def api_estado():
    return jsonify(juego.snapshot())


@app.route('/stream')
def stream():
    def generar():
        ultima = -1
        while True:
            with juego.cond:
                if juego.version == ultima:
                    juego.cond.wait(timeout=15)
                if juego.version == ultima:
                    datos = None
                else:
                    ultima = juego.version
                    datos = json.dumps(juego.snapshot())
            yield f"data: {datos}\n\n" if datos else ": ping\n\n"

    return Response(generar(), mimetype='text/event-stream',
                    headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})


@app.route('/api/mis-cartas')
@login_requerido
def api_mis_cartas():
    return jsonify({'ok': True, 'cartas': cartas_confirmadas(g.usuario['id'])})


@app.route('/api/bingo', methods=['POST'])
@login_requerido
def api_bingo():
    datos = request.get_json(silent=True) or {}
    etiqueta = str(datos.get('serial') or '')
    marcas = [int(n) for n in (datos.get('marcas') or []) if str(n).isdigit()]
    serial, _, idx = etiqueta.rpartition('-')
    fila = db().execute(
        "SELECT ca.numeros FROM cartas ca JOIN cartones c ON c.id = ca.carton_id "
        "WHERE c.serial = ? AND ca.idx = ? AND c.usuario_id = ? AND c.estado = 'confirmado'",
        (serial, int(idx) if idx.isdigit() else -1, g.usuario['id'])).fetchone()
    if not fila:
        return jsonify({'ok': False, 'titulo': 'Carta no encontrada',
                        'mensaje': 'Esa carta no es tuya o su pago aún no está confirmado.'}), 404
    carta = {'serial': etiqueta, 'numeros': json.loads(fila['numeros'])}
    return jsonify(juego.reclamar(dict(g.usuario), carta, marcas))


# ----------------------------------------------------------------------------
# Compra de cartones
# ----------------------------------------------------------------------------
@app.route('/comprar')
def comprar():
    return render_template('comprar.html')


@app.route('/mis-cartones')
@login_requerido
def mis_cartones():
    return render_template('mis_cartones.html')


def publico_venta(c):
    conf = cfg_todo(c)
    return {
        'precio': conf['precio_carton'],
        'cartas_por_carton': conf['cartas_por_carton'],
        'reserva_minutos': conf['reserva_minutos'],
        'proximo_canto': conf['proximo_canto'],
        'promos': [p for p in conf['promos'] if p.get('activa')],
        'meta': estado_meta(c),
        'pago_movil': next((m for m in conf['pago_movil'] if m.get('activo')), None),
        'categorias': {k: {'nombre': NOMBRE_CAT[k], 'activa': bool((conf['categorias'].get(k) or {}).get('activa', True))}
                       for k in CATEGORIAS},
    }


@app.route('/api/venta/catalogo')
def api_venta_catalogo():
    """Cartas de todos los cartones (no cambian): se descarga una vez y el navegador la guarda."""
    c = db()
    uid = g.usuario['id'] if g.usuario else -1
    filas = c.execute("SELECT id, serial FROM cartones WHERE estado != 'jugado' AND (categoria NOT IN ('bronce', 'platino') "
                      "OR usuario_id = ?) ORDER BY serial", (uid,)).fetchall()
    cartas = cartas_de_cartones(c, [f['id'] for f in filas])
    r = jsonify({'ok': True, 'cartones': {f['serial']: [x['numeros'] for x in cartas.get(f['id'], [])] for f in filas}})
    r.headers['Cache-Control'] = 'private, max-age=120'
    return r


@app.route('/api/venta')
def api_venta():
    """Estado liviano de la venta: qué cartones están libres, apartados o en pago (los vendidos no se listan)."""
    c = db()
    liberar_vencidas(c)
    res = publico_venta(c)
    uid = g.usuario['id'] if g.usuario else None
    ahora_ts = time.time()
    res['cartones'] = [
        {'serial': f['serial'], 'estado': f['estado'], 'mio': uid is not None and f['usuario_id'] == uid,
         'categoria': f['categoria'],
         'vence_en': max(0, round(f['reservado_hasta'] - ahora_ts)) if f['reservado_hasta'] else None}
        for f in c.execute("SELECT serial, estado, usuario_id, reservado_hasta, categoria FROM cartones "
                           "WHERE estado NOT IN ('confirmado', 'jugado') AND (categoria NOT IN ('bronce', 'platino') OR usuario_id = ?) "
                           "ORDER BY serial", (uid or -1,))]
    mias = [x for x in res['cartones'] if x['mio'] and x['estado'] == 'reservado']
    res['mi_seleccion'] = mias
    total, usadas = total_seleccion(c, [x['categoria'] for x in mias])
    res['total'] = total
    res['promos_aplicadas'] = usadas
    res['ok'] = True
    return jsonify(res)


@app.route('/api/venta/<accion>', methods=['POST'])
@login_requerido
def api_venta_accion(accion):
    datos = request.get_json(silent=True) or {}
    c = db()
    liberar_vencidas(c)
    uid = g.usuario['id']
    if accion == 'bronce':
        # Cartón Bronce: se genera en el momento, nuevo y solo para este cliente
        if not (cfg('categorias', c).get('bronce') or {}).get('activa', True):
            return jsonify({'ok': False, 'mensaje': 'Los cartones Bronce no están a la venta ahora.'})
        maximo = int(cfg('max_reservas', c))
        if c.execute("SELECT COUNT(*) FROM cartones WHERE usuario_id = ? AND estado = 'reservado'", (uid,)).fetchone()[0] >= maximo:
            return jsonify({'ok': False, 'mensaje': f'Puedes apartar hasta {maximo} cartones a la vez.'})
        lista = cartas_nuevas(c, int(cfg('cartas_por_carton', c)))
        serial = siguiente_serial(c, 'bronce')
        cid = crear_carton(c, serial, lista, 'bronce')
        hasta = time.time() + int(cfg('reserva_minutos', c)) * 60
        c.execute("UPDATE cartones SET estado = 'reservado', usuario_id = ?, reservado_hasta = ? WHERE id = ?", (uid, hasta, cid))
        c.execute("UPDATE cartones SET reservado_hasta = ? WHERE usuario_id = ? AND estado = 'reservado'", (hasta, uid))
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': True, 'serial': serial, 'cartas': lista})

    if accion == 'platino':
        # Cartón Platino: el cliente eligió sus números. Vale para el próximo canto y no puede repetir otra carta.
        if not (cfg('categorias', c).get('platino') or {}).get('activa', True):
            return jsonify({'ok': False, 'mensaje': 'Los cartones Platino no están a la venta ahora.'})
        maximo = int(cfg('max_reservas', c))
        if c.execute("SELECT COUNT(*) FROM cartones WHERE usuario_id = ? AND estado = 'reservado'", (uid,)).fetchone()[0] >= maximo:
            return jsonify({'ok': False, 'mensaje': f'Puedes apartar hasta {maximo} cartones a la vez.'})
        por = int(cfg('cartas_por_carton', c))
        crudas = datos.get('cartas') if isinstance(datos.get('cartas'), list) else []
        if len(crudas) != por:
            return jsonify({'ok': False, 'mensaje': f'El cartón debe tener {por} cartas.'})
        lista = []
        for i, nums in enumerate(crudas, 1):
            try:
                nums = [int(x or 0) for x in nums]
            except (TypeError, ValueError):
                return jsonify({'ok': False, 'mensaje': f'Carta {i}: completa todos los números.'})
            if len(nums) == 25 and any(n == 0 for k, n in enumerate(nums) if k != CENTRO):
                return jsonify({'ok': False, 'mensaje': f'Carta {i}: faltan números por elegir.'})
            v, err = validar_numeros(nums)
            if err:
                return jsonify({'ok': False, 'mensaje': f'Carta {i}: {err}'})
            lista.append(v)
        claves = [json.dumps(x) for x in lista]
        if len(set(claves)) < len(claves):
            return jsonify({'ok': False, 'mensaje': 'Dos de tus cartas son iguales: cambia al menos un número.'})
        vigentes = cartas_en_juego(c)
        for i, k in enumerate(claves, 1):
            if k in vigentes:
                return jsonify({'ok': False, 'mensaje': f'La carta {i} ya existe en otro cartón: cambia al menos un número.'})
        serial = siguiente_serial(c, 'platino')
        cid = crear_carton(c, serial, lista, 'platino')
        hasta = time.time() + int(cfg('reserva_minutos', c)) * 60
        c.execute("UPDATE cartones SET estado = 'reservado', usuario_id = ?, reservado_hasta = ? WHERE id = ?", (uid, hasta, cid))
        c.execute("UPDATE cartones SET reservado_hasta = ? WHERE usuario_id = ? AND estado = 'reservado'", (hasta, uid))
        guardado = False
        if datos.get('guardar'):
            ya = {r['cartas'] for r in c.execute("SELECT cartas FROM disenos WHERE usuario_id = ?", (uid,))}
            n = len(ya)
            if json.dumps(lista) not in ya and n < 10:
                nombre = str(datos.get('nombre') or '').strip()[:40] or f'Mi diseño {n + 1}'
                c.execute("INSERT INTO disenos (usuario_id, nombre, cartas, creado) VALUES (?,?,?,?)",
                          (uid, nombre, json.dumps(lista), ahora()))
                guardado = True
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': True, 'serial': serial, 'cartas': lista, 'guardado': guardado})

    if accion == 'reservar':
        cat_f = c.execute("SELECT categoria FROM cartones WHERE serial = ?", (str(datos.get('serial')),)).fetchone()
        if cat_f and not (cfg('categorias', c).get(cat_f['categoria']) or {}).get('activa', True):
            return jsonify({'ok': False, 'mensaje': 'Esa categoría no está a la venta ahora.'})
        maximo = int(cfg('max_reservas', c))
        tengo = c.execute("SELECT COUNT(*) FROM cartones WHERE usuario_id = ? AND estado = 'reservado'",
                          (uid,)).fetchone()[0]
        if tengo >= maximo:
            return jsonify({'ok': False, 'mensaje': f'Puedes apartar hasta {maximo} cartones a la vez.'})
        hasta = time.time() + int(cfg('reserva_minutos', c)) * 60
        n = c.execute("UPDATE cartones SET estado = 'reservado', usuario_id = ?, reservado_hasta = ? "
                      "WHERE serial = ? AND estado = 'disponible'", (uid, hasta, str(datos.get('serial')))).rowcount
        if not n:
            return jsonify({'ok': False, 'mensaje': 'Ese cartón lo acaba de apartar otra persona. Elige otro.'})
        # todas mis reservas vencen juntas
        c.execute("UPDATE cartones SET reservado_hasta = ? WHERE usuario_id = ? AND estado = 'reservado'", (hasta, uid))
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': True})

    if accion == 'soltar':
        br = c.execute("SELECT id FROM cartones WHERE serial = ? AND usuario_id = ? AND estado = 'reservado' "
                       "AND categoria IN ('bronce', 'platino')",
                       (str(datos.get('serial')), uid)).fetchone()
        if br:
            borrar_cartones(c, [br['id']])
        c.execute("UPDATE cartones SET estado = 'disponible', usuario_id = NULL, reservado_hasta = NULL "
                  "WHERE serial = ? AND usuario_id = ? AND estado = 'reservado'", (str(datos.get('serial')), uid))
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': True})

    if accion == 'pagar':
        referencia = re.sub(r'\D', '', str(datos.get('referencia') or ''))
        banco = str(datos.get('banco') or '').strip()[:60]
        tel_pago = limpiar_telefono(datos.get('telefono_pago'))[:20]
        if not 4 <= len(referencia) <= 20:
            return jsonify({'ok': False, 'mensaje': 'Escribe el número de referencia del pago (solo números).'})
        if not banco:
            return jsonify({'ok': False, 'mensaje': 'Indica desde qué banco pagaste.'})
        mias = c.execute("SELECT serial, categoria FROM cartones WHERE usuario_id = ? AND estado = 'reservado' ORDER BY serial",
                         (uid,)).fetchall()
        if not mias:
            return jsonify({'ok': False, 'mensaje': 'Tu reserva venció. Vuelve a elegir tus cartones.'})
        seriales = [f['serial'] for f in mias]
        monto, _ = total_seleccion(c, [f['categoria'] for f in mias])
        cur = c.execute("INSERT INTO pagos (usuario_id, seriales, monto, banco, referencia, telefono_pago, creado) "
                        "VALUES (?,?,?,?,?,?,?)",
                        (uid, json.dumps(seriales), monto, banco, referencia, tel_pago, ahora()))
        c.execute("UPDATE cartones SET estado = 'reportado', reservado_hasta = NULL, pago_id = ? "
                  "WHERE usuario_id = ? AND estado = 'reservado'", (cur.lastrowid, uid))
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': True, 'mensaje': f'¡Listo! Reportaste el pago de {len(seriales)} cartón(es). '
                                              'Te avisaremos cuando esté confirmado.'})
    abort(404)


@app.route('/api/platino/disenos', methods=['GET', 'POST'])
@login_requerido
def api_disenos():
    c = db()
    uid = g.usuario['id']
    if request.method == 'POST':
        datos = request.get_json(silent=True) or {}
        if datos.get('accion') == 'borrar':
            c.execute("DELETE FROM disenos WHERE id = ? AND usuario_id = ?", (int(datos.get('id') or 0), uid))
            c.commit()
    return jsonify({'ok': True, 'disenos': [{'id': r['id'], 'nombre': r['nombre'], 'cartas': json.loads(r['cartas'])}
                                            for r in c.execute("SELECT * FROM disenos WHERE usuario_id = ? ORDER BY id", (uid,))]})


@app.route('/api/mis-cartones')
@login_requerido
def api_mis_cartones():
    c = db()
    liberar_vencidas(c)
    filas = c.execute("SELECT c.id, c.serial, c.estado, c.reservado_hasta, c.categoria, p.estado AS pago_estado, p.motivo, "
                      "p.referencia, p.monto FROM cartones c LEFT JOIN pagos p ON p.id = c.pago_id "
                      "WHERE c.usuario_id = ? AND c.estado != 'jugado' ORDER BY c.estado = 'confirmado' DESC, c.serial",
                      (g.usuario['id'],)).fetchall()
    cartas = cartas_de_cartones(c, [f['id'] for f in filas])
    rechazados = c.execute("SELECT seriales, motivo, referencia, revisado FROM pagos WHERE usuario_id = ? "
                           "AND estado = 'rechazado' ORDER BY id DESC LIMIT 5", (g.usuario['id'],)).fetchall()
    return jsonify({'ok': True, 'cartones': [{
        'serial': f['serial'], 'estado': f['estado'], 'referencia': f['referencia'], 'categoria': f['categoria'],
        'vence_en': max(0, round(f['reservado_hasta'] - time.time())) if f['reservado_hasta'] else None,
        'cartas': [x['numeros'] for x in cartas.get(f['id'], [])]} for f in filas],
        'rechazados': [{'seriales': json.loads(r['seriales']), 'motivo': r['motivo'], 'referencia': r['referencia'],
                        'fecha': r['revisado']} for r in rechazados],
        'meta': estado_meta(c)})


# ----------------------------------------------------------------------------
# Panel de administración
# ----------------------------------------------------------------------------
@app.route('/admin')
@login_requerido
@admin_requerido
def admin():
    return render_template('admin.html', figuras=FIGURAS, formas_doce=FORMAS_DOCE, acumulado_figura=cfg('acumulado_figura'))


def _resp(error, ok_msg='Listo'):
    if error:
        return jsonify({'ok': False, 'mensaje': error}), 400
    return jsonify({'ok': True, 'mensaje': ok_msg})


@app.route('/admin/api/resumen')
@login_requerido
@admin_requerido
def admin_resumen():
    c = db()
    liberar_vencidas(c)
    por_estado = {r['estado']: r['n'] for r in c.execute("SELECT estado, COUNT(*) AS n FROM cartones GROUP BY estado")}
    pendientes = c.execute("SELECT COUNT(*) FROM pagos WHERE estado = 'reportado'").fetchone()[0]
    return jsonify({'ok': True, 'cartones': por_estado, 'pagos_pendientes': pendientes,
                    'usuarios': c.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0],
                    'meta': estado_meta(c), 'config': cfg_todo(c)})


@app.route('/admin/api/config', methods=['POST'])
@login_requerido
@admin_requerido
def admin_config():
    datos = request.get_json(silent=True) or {}
    c = db()
    try:
        if 'cartas_por_carton' in datos:
            guardar_cfg(c, 'cartas_por_carton', max(1, min(12, int(datos['cartas_por_carton']))))
        if 'precio_carton' in datos:
            guardar_cfg(c, 'precio_carton', max(0, float(datos['precio_carton'])))
        if 'reserva_minutos' in datos:
            guardar_cfg(c, 'reserva_minutos', max(2, min(120, int(datos['reserva_minutos']))))
        if 'max_reservas' in datos:
            guardar_cfg(c, 'max_reservas', max(1, min(200, int(datos['max_reservas']))))
        if 'proximo_canto' in datos:
            guardar_cfg(c, 'proximo_canto', str(datos['proximo_canto'])[:80])
        if 'imagen' in datos:
            im = datos['imagen'] or {}
            guardar_cfg(c, 'imagen', {'mostrar_enlace': bool(im.get('mostrar_enlace')), 'enlace': str(im.get('enlace') or '')[:80]})
        if 'reparto' in datos:
            r = datos['reparto'] or {}
            claves = ('rapido', 'figura', 'doce', 'figura2', 'lleno', 'acumulado')
            activos = {k: bool((r.get('activos') or {}).get(k, True)) for k in claves}
            pcts = {k: max(0.0, min(100.0, float((r.get('porcentajes') or {}).get(k) or 0))) if activos[k] else 0.0
                    for k in claves}
            if sum(pcts.values()) > 100:
                return _resp('Los porcentajes suman más de 100 %')
            guardar_cfg(c, 'reparto', {'base': max(1, int(r.get('base') or 1)),
                                       'redondeo': int(r.get('redondeo') or 1000) if int(r.get('redondeo') or 1000) in (1, 100, 500, 1000, 5000, 10000) else 1000,
                                       'porcentajes': pcts, 'activos': activos})
        if 'categorias' in datos:
            cs = datos['categorias'] or {}
            guardar_cfg(c, 'categorias', {k: {'activa': bool((cs.get(k) or {}).get('activa'))} for k in CATEGORIAS})
        if 'acumulado_pozo' in datos:
            guardar_cfg(c, 'acumulado_pozo', max(0.0, float(datos['acumulado_pozo'] or 0)))
        if 'meta' in datos:
            m = datos['meta']
            guardar_cfg(c, 'meta', {'activa': bool(m.get('activa')), 'objetivo': max(0, int(m.get('objetivo') or 0))})
        if 'promos' in datos:
            promos = []
            for i, p in enumerate(datos['promos'][:20]):
                base = {'id': str(p.get('id') or f'p{i}')[:12], 'etiqueta': str(p.get('etiqueta') or '')[:40],
                        'activa': bool(p.get('activa'))}
                if p.get('tipo') == 'nxm':
                    lleva, paga = int(p.get('lleva') or 0), int(p.get('paga') or 0)
                    if not 1 <= paga < lleva:
                        return _resp(f"Promo '{base['etiqueta']}': 'paga' debe ser menor que 'lleva'")
                    promos.append({**base, 'tipo': 'nxm', 'lleva': lleva, 'paga': paga})
                else:
                    cant, precio = int(p.get('cantidad') or 0), float(p.get('precio') or 0)
                    if cant < 1 or precio <= 0:
                        return _resp(f"Promo '{base['etiqueta']}': revisa cantidad y precio")
                    promos.append({**base, 'tipo': 'paquete', 'cantidad': cant, 'precio': precio})
            guardar_cfg(c, 'promos', promos)
        if 'pago_movil' in datos:
            cuentas = [{'id': str(m.get('id') or f'm{i}')[:12], 'banco': str(m.get('banco') or '')[:60],
                        'telefono': str(m.get('telefono') or '')[:20], 'cedula': str(m.get('cedula') or '')[:20],
                        'titular': str(m.get('titular') or '')[:60], 'activo': bool(m.get('activo'))}
                       for i, m in enumerate(datos['pago_movil'][:10])]
            guardar_cfg(c, 'pago_movil', cuentas)
    except (TypeError, ValueError):
        return _resp('Hay un valor inválido, revisa los números')
    c.commit()
    juego.aviso_venta()
    return _resp(None, 'Guardado. Ya se ve en la página.')


@app.route('/admin/api/canto/<accion>', methods=['POST'])
@login_requerido
@admin_requerido
def admin_canto(accion):
    datos = request.get_json(silent=True) or {}
    if accion == 'nueva':
        mask = sorted({int(i) for i in datos.get('mask', []) if str(i).isdigit() and 0 <= int(i) < 25})
        if len([i for i in mask if i != CENTRO]) < 2:
            return _resp('La figura debe tener al menos 2 casillas')
        nombre = (str(datos.get('nombre') or 'Figura especial'))[:40]
        intervalo = max(3, min(60, int(datos.get('intervalo') or 8)))
        figura = {'nombre': nombre, 'mask': mask}

        def leer_forma(d, minimo=2):
            if not d or not d.get('activo', True):
                return None
            m = sorted({int(i) for i in d.get('mask') or [] if str(i).isdigit() and 0 <= int(i) < 25})
            if chips(m) < minimo:
                return None
            return {'nombre': str(d.get('nombre') or 'Forma especial')[:40], 'mask': m, 'limite': d.get('limite')}

        doce = datos.get('doce') or {}
        doce_forma = leer_forma(doce, 12) if doce.get('modo') == 'forma' else None
        if doce.get('modo') == 'forma' and not doce_forma:
            return _resp('La forma del Bingo 12 debe tener 12 casillas (sin contar el centro)')
        figura2 = leer_forma(datos.get('figura2'))
        acum = leer_forma(datos.get('acumulado'))
        if acum:
            acum['limite'] = max(10, min(75, int(acum.get('limite') or 30)))
            guardar_cfg(db(), 'acumulado_figura', {'nombre': acum['nombre'], 'mask': acum['mask']})
            db().commit()
        premios = armar_premios(figura, doce_forma, figura2, acum)
        return _resp(juego.nueva_partida(figura, intervalo, premios), 'Canto creado')
    if accion == 'intervalo':
        juego.cambiar_intervalo(max(3, min(60, int(datos.get('segundos') or 8))))
        return _resp(None)
    acciones = {'iniciar': juego.iniciar, 'pausar': juego.pausar,
                'reanudar': juego.reanudar, 'terminar': juego.terminar}
    if accion not in acciones:
        abort(404)
    return _resp(acciones[accion]())


@app.route('/admin/api/pagos')
@login_requerido
@admin_requerido
def admin_pagos():
    estado = request.args.get('estado', 'reportado')
    filas = db().execute(
        "SELECT p.*, u.usuario, u.nombre, u.telefono FROM pagos p JOIN usuarios u ON u.id = p.usuario_id "
        "WHERE p.estado = ? ORDER BY p.id DESC LIMIT 200", (estado,)).fetchall()
    return jsonify({'ok': True, 'pagos': [{**dict(f), 'seriales': json.loads(f['seriales'])} for f in filas]})


@app.route('/admin/api/pagos/<int:pid>/<accion>', methods=['POST'])
@login_requerido
@admin_requerido
def admin_pago_accion(pid, accion):
    c = db()
    p = c.execute("SELECT * FROM pagos WHERE id = ?", (pid,)).fetchone()
    if not p or p['estado'] != 'reportado':
        return _resp('Ese pago ya fue revisado')
    quien = g.usuario['usuario']
    if accion == 'confirmar':
        c.execute("UPDATE pagos SET estado = 'confirmado', revisado = ?, revisado_por = ? WHERE id = ?", (ahora(), quien, pid))
        c.execute("UPDATE cartones SET estado = 'confirmado' WHERE pago_id = ? AND estado = 'reportado'", (pid,))
        msg = 'Pago confirmado: los cartones ya son del cliente'
    elif accion == 'rechazar':
        motivo = str((request.get_json(silent=True) or {}).get('motivo') or 'Pago no encontrado')[:120]
        c.execute("UPDATE pagos SET estado = 'rechazado', motivo = ?, revisado = ?, revisado_por = ? WHERE id = ?",
                  (motivo, ahora(), quien, pid))
        c.execute("UPDATE cartones SET estado = 'disponible', usuario_id = NULL, pago_id = NULL "
                  "WHERE pago_id = ? AND estado = 'reportado'", (pid,))
        msg = 'Pago rechazado: los cartones vuelven a estar a la venta'
    else:
        abort(404)
    c.commit()
    juego.aviso_venta()
    return _resp(None, msg)


@app.route('/admin/api/buscar')
@login_requerido
@admin_requerido
def admin_buscar():
    q = (request.args.get('q') or '').strip().lower()
    c = db()
    liberar_vencidas(c)
    digitos = re.sub(r'\D', '', q)
    # Solo se busca por teléfono si escribieron al menos 4 dígitos (si no, "jugador1" traía a todos por el "1")
    digitos = digitos if len(digitos) >= 4 else ''
    if q:
        usuarios = c.execute(
            "SELECT id, nombre, usuario, telefono, creado FROM usuarios WHERE usuario LIKE ? OR lower(nombre) LIKE ? "
            "OR (? != '' AND replace(telefono, '+', '') LIKE ?) ORDER BY usuario LIMIT 30",
            (f'%{q}%', f'%{q}%', digitos, f'%{digitos[-7:] if len(digitos) >= 7 else digitos}%')).fetchall()
        cartones = c.execute(
            "SELECT c.serial, c.estado, u.usuario FROM cartones c LEFT JOIN usuarios u ON u.id = c.usuario_id "
            "WHERE c.serial LIKE ? OR c.usuario_id IN (SELECT id FROM usuarios WHERE usuario LIKE ? "
            "OR (? != '' AND replace(telefono, '+', '') LIKE ?)) ORDER BY c.serial LIMIT 300",
            (f'%{q}%', f'%{q}%', digitos, f'%{digitos[-7:] if len(digitos) >= 7 else digitos}%')).fetchall()
    else:
        usuarios = c.execute("SELECT id, nombre, usuario, telefono, creado FROM usuarios ORDER BY id DESC LIMIT 30").fetchall()
        cartones = c.execute("SELECT c.serial, c.estado, u.usuario FROM cartones c LEFT JOIN usuarios u "
                             "ON u.id = c.usuario_id ORDER BY c.serial LIMIT 300").fetchall()
    estado = request.args.get('estado') or ''
    if estado in ('disponible', 'reservado', 'reportado', 'confirmado'):
        if q:
            cartones = [x for x in cartones if x['estado'] == estado]
        else:
            cartones = c.execute("SELECT c.serial, c.estado, u.usuario FROM cartones c LEFT JOIN usuarios u "
                                 "ON u.id = c.usuario_id WHERE c.estado = ? ORDER BY c.serial LIMIT 500", (estado,)).fetchall()
    res_u = []
    for u in usuarios:
        cs = c.execute("SELECT serial, estado FROM cartones WHERE usuario_id = ? ORDER BY serial", (u['id'],)).fetchall()
        res_u.append({**dict(u), 'cartones': [dict(x) for x in cs]})
    return jsonify({'ok': True, 'usuarios': res_u, 'cartones': [dict(x) for x in cartones]})


@app.route('/admin/api/carton/<serial>')
@login_requerido
@admin_requerido
def admin_ver_carton(serial):
    c = db()
    f = c.execute("SELECT c.id, c.serial, c.estado, u.usuario, u.telefono FROM cartones c "
                  "LEFT JOIN usuarios u ON u.id = c.usuario_id WHERE c.serial = ?", (serial,)).fetchone()
    if not f:
        return jsonify({'ok': False}), 404
    cartas = cartas_de_cartones(c, [f['id']]).get(f['id'], [])
    return jsonify({'ok': True, 'serial': f['serial'], 'estado': f['estado'], 'usuario': f['usuario'],
                    'telefono': f['telefono'], 'cartas': [x['numeros'] for x in cartas]})


@app.route('/admin/api/cartones/<accion>', methods=['POST'])
@login_requerido
@admin_requerido
def admin_cartones(accion):
    datos = request.get_json(silent=True) or {}
    c = db()
    if accion == 'generar':
        categoria = datos.get('categoria') if datos.get('categoria') in ('plata', 'oro') else 'plata'
        cantidad = max(1, min(2000, int(datos.get('cantidad') or 1)))
        por_carton = int(cfg('cartas_por_carton', c))
        generar_lote(c, categoria, cantidad)
        c.commit()
        juego.aviso_venta()
        return _resp(None, f'{cantidad} cartones {NOMBRE_CAT[categoria]} generados ({por_carton} cartas cada uno)')

    if accion == 'importar':
        # Una línea por CARTA: serial + 24 números por filas. Líneas con el mismo serial = cartas del mismo cartón.
        grupos, errores = {}, []
        for nl, linea in enumerate((datos.get('texto') or '').splitlines(), 1):
            partes = [p for p in re.split(r'[\s,;]+', linea.strip()) if p]
            if not partes:
                continue
            serial, resto = partes[0], partes[1:]
            if not all(p.isdigit() for p in resto):
                errores.append(f'Línea {nl}: solo números después del serial')
                continue
            numeros, err = validar_numeros([int(p) for p in resto])
            if err:
                errores.append(f'Línea {nl} ({serial}): {err}')
                continue
            grupos.setdefault(serial, []).append(numeros)
        ok = 0
        vigentes = cartas_en_juego(c)
        for serial, lista in list(grupos.items()):
            claves = [json.dumps(x) for x in lista]
            if any(k in vigentes for k in claves) or len(set(claves)) < len(claves):
                errores.append(f'El cartón {serial} repite una carta que ya existe')
                del grupos[serial]
                continue
            vigentes.update(claves)
        for serial, lista in grupos.items():
            try:
                crear_carton(c, serial, lista)
                ok += 1
            except sqlite3.IntegrityError:
                errores.append(f'El cartón {serial} ya existe')
        c.commit()
        juego.aviso_venta()
        msg = f'{ok} cartones importados' + (('. Errores: ' + ' · '.join(errores[:10])) if errores else '')
        return jsonify({'ok': ok > 0 or not errores, 'mensaje': msg})

    if accion in ('asignar', 'liberar'):
        seriales = [s for s in re.split(r'[\s,;]+', str(datos.get('seriales') or '')) if s]
        if accion == 'asignar':
            alias = (datos.get('usuario') or '').strip().lower().lstrip('@')
            u = c.execute("SELECT id FROM usuarios WHERE usuario = ?", (alias,)).fetchone()
            if not u:
                return _resp(f'No existe el usuario {alias}')
            n = sum(c.execute("UPDATE cartones SET estado = 'confirmado', usuario_id = ?, reservado_hasta = NULL "
                              "WHERE serial = ? AND estado IN ('disponible', 'reservado')", (u['id'], s)).rowcount
                    for s in seriales)
            msg = f'{n} cartón(es) asignados a @{alias} como pagados'
        else:
            n = sum(c.execute("UPDATE cartones SET estado = 'disponible', usuario_id = NULL, reservado_hasta = NULL, "
                              "pago_id = NULL WHERE serial = ?", (s,)).rowcount for s in seriales)
            msg = f'{n} cartón(es) liberados'
        c.commit()
        juego.aviso_venta()
        return _resp(None if n else 'Ningún cartón cambió (revisa seriales y estados)', msg)
    abort(404)


# ----------------------------------------------------------------------------
# Encuestas (ej. ¿qué cartones quieres en el próximo canto?)
# ----------------------------------------------------------------------------
def encuesta_activa(c, uid=None, con_resultados=False):
    e = c.execute("SELECT * FROM encuestas WHERE activa = 1 ORDER BY id DESC LIMIT 1").fetchone()
    if not e:
        return None
    res = {'id': e['id'], 'pregunta': e['pregunta'], 'opciones': json.loads(e['opciones'])}
    mi = c.execute("SELECT opcion FROM votos WHERE encuesta_id = ? AND usuario_id = ?", (e['id'], uid)).fetchone() if uid else None
    res['mi_voto'] = mi['opcion'] if mi else None
    if con_resultados or res['mi_voto']:
        conteo = {r['opcion']: r['n'] for r in c.execute("SELECT opcion, COUNT(*) AS n FROM votos WHERE encuesta_id = ? GROUP BY opcion", (e['id'],))}
        res['votos'] = {o['id']: conteo.get(o['id'], 0) for o in res['opciones']}
        res['total'] = sum(res['votos'].values())
    return res


@app.route('/api/encuesta')
def api_encuesta():
    return jsonify({'ok': True, 'encuesta': encuesta_activa(db(), g.usuario['id'] if g.usuario else None)})


@app.route('/api/encuesta/votar', methods=['POST'])
@login_requerido
def api_encuesta_votar():
    c = db()
    e = encuesta_activa(c)
    opcion = str((request.get_json(silent=True) or {}).get('opcion') or '')
    if not e or opcion not in {o['id'] for o in e['opciones']}:
        return jsonify({'ok': False, 'mensaje': 'La encuesta ya cerró.'})
    try:
        c.execute("INSERT INTO votos (encuesta_id, usuario_id, opcion, creado) VALUES (?,?,?,?)",
                  (e['id'], g.usuario['id'], opcion, ahora()))
        c.commit()
    except sqlite3.IntegrityError:
        return jsonify({'ok': False, 'mensaje': 'Ya votaste en esta encuesta.'})
    juego.aviso_venta()
    return jsonify({'ok': True, 'encuesta': encuesta_activa(c, g.usuario['id'])})


@app.route('/admin/api/encuesta', methods=['GET', 'POST'])
@login_requerido
@admin_requerido
def admin_encuesta():
    c = db()
    if request.method == 'POST':
        d = request.get_json(silent=True) or {}
        accion = d.get('accion')
        if accion == 'crear':
            pregunta = str(d.get('pregunta') or '').strip()[:140]
            opciones = [{'id': str(o.get('id') or f'o{i}')[:20], 'texto': str(o.get('texto') or '')[:60], 'cat': o.get('cat')}
                        for i, o in enumerate(d.get('opciones') or []) if str(o.get('texto') or '').strip()][:6]
            if not pregunta or len(opciones) < 2:
                return _resp('Escribe la pregunta y al menos 2 opciones')
            c.execute("UPDATE encuestas SET activa = 0, cerrada = ? WHERE activa = 1", (ahora(),))
            c.execute("INSERT INTO encuestas (pregunta, opciones, creada) VALUES (?,?,?)",
                      (pregunta, json.dumps(opciones, ensure_ascii=False), ahora()))
            c.commit()
            juego.aviso_venta()
            return _resp(None, 'Encuesta publicada')
        if accion == 'cerrar':
            c.execute("UPDATE encuestas SET activa = 0, cerrada = ? WHERE activa = 1", (ahora(),))
            c.commit()
            juego.aviso_venta()
            return _resp(None, 'Encuesta cerrada')
        abort(404)
    ultima = c.execute("SELECT * FROM encuestas ORDER BY id DESC LIMIT 1").fetchone()
    if not ultima:
        return jsonify({'ok': True, 'encuesta': None})
    conteo = {r['opcion']: r['n'] for r in c.execute("SELECT opcion, COUNT(*) AS n FROM votos WHERE encuesta_id = ? GROUP BY opcion", (ultima['id'],))}
    ops = json.loads(ultima['opciones'])
    return jsonify({'ok': True, 'encuesta': {'id': ultima['id'], 'pregunta': ultima['pregunta'], 'activa': bool(ultima['activa']),
                                             'opciones': ops, 'votos': {o['id']: conteo.get(o['id'], 0) for o in ops},
                                             'total': sum(conteo.values())}})


@app.errorhandler(400)
def err400(e):
    if request.path.startswith(('/api/', '/admin/api/')):
        return jsonify({'ok': False, 'titulo': 'Error', 'mensaje': getattr(e, 'description', 'Solicitud inválida')}), 400
    return render_template('error.html', mensaje=getattr(e, 'description', 'Solicitud inválida')), 400


@app.errorhandler(404)
def err404(_e):
    if request.path.startswith(('/api/', '/admin/api/')):
        return jsonify({'ok': False, 'mensaje': 'No encontrado'}), 404
    return render_template('error.html', mensaje='Página no encontrada'), 404


init_db()
juego.recuperar()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)), debug=False, threaded=True)
