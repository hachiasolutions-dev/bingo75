"""Bingo Flash 75 — sala en vivo con cuentas, cartones por canto, rangos, fiado y premios.

Un canto juega varios premios, todos abiertos desde la primera bola. Cuando alguien canta un bingo
válido, el canto se detiene unos segundos ("Verificando bingo…") para que otros también puedan cantar
y entrar como empate. Cada cartón se compra para UN canto: al terminar, vuelve a estar libre.

Cartas por color:
  Amarilla  fijas (AM-0001…)
  Azul      se renuevan cada lunes 12:00 a. m. hora de Venezuela (AZ-0001…)
  Roja      las arma el cliente (R-00001…); puede guardar y editar sus diseños
"""
import os
import re
import json
import math
import time
import secrets
import sqlite3
import threading
import calendar
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import (Flask, render_template, request, redirect, url_for, session,
                   jsonify, Response, g, flash, abort, send_from_directory)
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
                "# Enlace de invitación al grupo de WhatsApp (opcional; también se edita en el Admin)\n"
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
COMPROBANTES_DIR = os.path.join(os.path.dirname(DB_PATH), 'comprobantes')
BACKUPS_DIR = os.path.join(os.path.dirname(DB_PATH), 'backups')
os.makedirs(COMPROBANTES_DIR, exist_ok=True)
os.makedirs(BACKUPS_DIR, exist_ok=True)

EXTS_IMG = {'.jpg', '.jpeg', '.png', '.webp'}


def guardar_comprobante(archivo):
    """Guarda una imagen de comprobante (máx 5 MB) y devuelve su nombre seguro o (None, error)."""
    if not archivo or not getattr(archivo, 'filename', ''):
        return None, None
    ext = os.path.splitext(archivo.filename)[1].lower()
    if ext not in EXTS_IMG:
        return None, 'El comprobante debe ser una imagen (JPG, PNG o WEBP).'
    datos = archivo.read(5 * 1024 * 1024 + 1)
    if len(datos) > 5 * 1024 * 1024:
        return None, 'La imagen del comprobante no puede pasar de 5 MB.'
    if not datos:
        return None, None
    nombre = f"comp_{int(time.time())}_{secrets.token_hex(6)}{ext}"
    with open(os.path.join(COMPROBANTES_DIR, nombre), 'wb') as f:
        f.write(datos)
    return nombre, None


def referencia_duplicada(c, referencia, excluir_pago=None, excluir_deuda=None):
    ref = re.sub(r'\D', '', str(referencia or ''))
    if len(ref) < 4:
        return False
    p_cnt = c.execute("SELECT COUNT(*) FROM pagos WHERE referencia = ? AND estado != 'rechazado' AND id != ?",
                      (ref, excluir_pago or -1)).fetchone()[0]
    d_cnt = c.execute("SELECT COUNT(*) FROM deudas WHERE referencia = ? AND id != ?",
                      (ref, excluir_deuda or -1)).fetchone()[0]
    return (p_cnt + d_cnt) > 0


def clave_tel(t):
    """Compara teléfonos por sus últimos 10 dígitos: 0414-1234567 = +58 414 1234567."""
    return re.sub(r'\D', '', t or '')[-10:]


# El admin se reconoce por el TELÉFONO (fijo), no por el alias (que el usuario puede cambiar)
ADMINS_TEL = {clave_tel(t) for t in os.environ.get('ADMIN_TELEFONOS', '').split(',') if len(clave_tel(t)) == 10}
WHATSAPP_ENV = os.environ.get('WHATSAPP_GRUPO_URL', '').strip()
NOMBRE_SITIO = os.environ.get('NOMBRE_SITIO', 'Bingo KyD').strip() or 'Bingo KyD'
if NOMBRE_SITIO in ('Bingo Flash 75', 'Bingo 75', 'Bingo 75 KyD'):
    NOMBRE_SITIO = 'Bingo KyD'
INTEGRACION_TOKEN = os.environ.get('INTEGRACION_TOKEN', '').strip()   # para n8n (bingo cantado por WhatsApp)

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


# ----------------------------------------------------------------------------
# Fechas: todo en hora de Venezuela (UTC-4)
# ----------------------------------------------------------------------------
VET = timezone(timedelta(hours=-4))


def ahora_dt():
    return datetime.now(VET)


def ahora():
    return ahora_dt().strftime('%Y-%m-%d %H:%M:%S')


def a_dt(texto):
    try:
        return datetime.strptime(texto[:19], '%Y-%m-%d %H:%M:%S').replace(tzinfo=VET)
    except (TypeError, ValueError):
        return None


def semana_id(dt=None):
    """Lunes (fecha) de la semana de dt, lunes a domingo."""
    dt = dt or ahora_dt()
    return (dt - timedelta(days=dt.weekday())).strftime('%Y-%m-%d')


def mes_id(dt=None):
    return (dt or ahora_dt()).strftime('%Y-%m')


def fin_de_mes(dt=None):
    dt = dt or ahora_dt()
    ultimo = calendar.monthrange(dt.year, dt.month)[1]
    return f"{dt.year:04d}-{dt.month:02d}-{ultimo:02d} 23:59:59"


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
-- Un CARTÓN es lo que se vende (para UN canto); trae N CARTAS de 5x5 (N configurable, por defecto 4)
-- estado: disponible | reservado | reportado (pago por confirmar) | confirmado | jugado (rojas ya jugadas)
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
-- Diseños de cartas Rojas que el cliente guardó para volver a usarlos o editarlos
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
-- Cartones que juegan un canto (copia al salir la primera bola: así el canto no cambia aunque se
-- vendan cartones para el siguiente o se renueven las Azules)
CREATE TABLE IF NOT EXISTS partida_cartones (
    partida_id INTEGER NOT NULL,
    carton_id INTEGER NOT NULL,
    usuario_id INTEGER NOT NULL,
    serial TEXT NOT NULL,
    categoria TEXT NOT NULL,
    cartas TEXT NOT NULL,
    pagado REAL NOT NULL DEFAULT 0,
    regalo INTEGER NOT NULL DEFAULT 0,
    fiado INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (partida_id, carton_id)
);
-- Movimientos de puntos de rango (+ y −); el total es la suma
CREATE TABLE IF NOT EXISTS puntos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL,
    delta INTEGER NOT NULL,
    tipo TEXT NOT NULL,
    motivo TEXT NOT NULL,
    ref TEXT,
    creado TEXT NOT NULL
);
-- Cartones de regalo: mensuales (vencen a fin de mes) o dados por el admin
CREATE TABLE IF NOT EXISTS regalos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL,
    origen TEXT NOT NULL,
    vence TEXT,
    pago_id INTEGER,
    usado INTEGER NOT NULL DEFAULT 0,
    nota TEXT,
    creado TEXT NOT NULL
);
-- Fiado: estado pendiente | reportado | pagada | descontada (del premio)
CREATE TABLE IF NOT EXISTS deudas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL,
    seriales TEXT NOT NULL,
    cartones INTEGER NOT NULL,
    monto REAL NOT NULL,
    creado TEXT NOT NULL,
    vence REAL NOT NULL,
    estado TEXT NOT NULL DEFAULT 'pendiente',
    referencia TEXT,
    banco TEXT,
    reportado_en REAL,
    pagada_en TEXT,
    a_tiempo INTEGER,
    dias_penalizados INTEGER NOT NULL DEFAULT 0,
    cobro_id INTEGER
);
-- Premios que hay que pagar a los ganadores. estado: datos (falta su pago móvil) | por_pagar | pagado
CREATE TABLE IF NOT EXISTS cobros (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    partida_id INTEGER NOT NULL,
    usuario_id INTEGER NOT NULL,
    premio TEXT NOT NULL,
    serial TEXT,
    monto REAL NOT NULL,
    deuda REAL NOT NULL DEFAULT 0,
    neto REAL NOT NULL,
    cuenta TEXT,
    estado TEXT NOT NULL DEFAULT 'datos',
    referencia TEXT,
    creado TEXT NOT NULL,
    pagado_en TEXT,
    pagado_por TEXT
);
-- Pagos móviles que el cliente guardó para cobrar sus premios
CREATE TABLE IF NOT EXISTS cuentas_cobro (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL,
    banco TEXT NOT NULL,
    telefono TEXT NOT NULL,
    cedula TEXT NOT NULL,
    titular TEXT NOT NULL,
    creado TEXT NOT NULL
);
-- Códigos de recuperación de contraseña (envío por WhatsApp / Admin)
CREATE TABLE IF NOT EXISTS codigos_clave (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
    codigo TEXT NOT NULL,
    creado TEXT NOT NULL,
    vence REAL NOT NULL,
    usado INTEGER NOT NULL DEFAULT 0
);
"""

COLUMNAS_NUEVAS = {
    'partidas': [('premios', 'TEXT'), ('config', 'TEXT'), ('recaudado', 'REAL')],
    'cartones': [('categoria', "TEXT NOT NULL DEFAULT 'amarilla'"), ('apartado_en', 'REAL'),
                 ('regalo', 'INTEGER NOT NULL DEFAULT 0'), ('fiado', 'INTEGER NOT NULL DEFAULT 0'),
                 ('pagado', 'REAL NOT NULL DEFAULT 0')],
    'usuarios': [('advertencias', 'INTEGER NOT NULL DEFAULT 0'), ('vetado', 'INTEGER NOT NULL DEFAULT 0'),
                 ('rango_fijo', 'TEXT'), ('rango_fijo_hasta', 'TEXT'), ('ultimo_rango', 'TEXT'),
                 ('referido_por', 'INTEGER'), ('codigo_ref', 'TEXT'), ('ref_bono', 'INTEGER NOT NULL DEFAULT 0'),
                 ('perfil_bono', 'INTEGER NOT NULL DEFAULT 0'), ('ultima_compra', 'TEXT'), ('ultima_inactividad', 'TEXT'),
                 ('modo_juego', "TEXT NOT NULL DEFAULT 'auto'"), ('telefono_clave', "TEXT NOT NULL DEFAULT ''"),
                 ('tel_verificado', 'INTEGER NOT NULL DEFAULT 0'), ('cod_verif', 'TEXT')],
    'pagos': [('regalos', 'INTEGER NOT NULL DEFAULT 0'), ('rapido', 'INTEGER NOT NULL DEFAULT 0'),
              ('fraude', 'INTEGER NOT NULL DEFAULT 0'), ('detalle', 'TEXT'), ('comprobante', 'TEXT')],
    'deudas': [('comprobante', 'TEXT')],
    'encuestas': [('mostrar_votos', 'INTEGER NOT NULL DEFAULT 0')],
    'ganadores': [('numeros', 'TEXT'), ('celdas', 'TEXT'), ('monto', 'REAL'), ('rango', 'TEXT')],
}


def conectar():
    c = sqlite3.connect(DB_PATH, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.Error:
        pass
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
    for tabla, cols in COLUMNAS_NUEVAS.items():
        existentes = {r['name'] for r in c.execute(f"PRAGMA table_info({tabla})")}
        for nombre, tipo in cols:
            if nombre not in existentes:
                c.execute(f"ALTER TABLE {tabla} ADD COLUMN {nombre} {tipo}")
    c.commit()
    # Código de referido para quien no lo tenga
    for u in c.execute("SELECT id FROM usuarios WHERE codigo_ref IS NULL").fetchall():
        c.execute("UPDATE usuarios SET codigo_ref = ? WHERE id = ?", (nuevo_codigo_ref(c), u['id']))
    # Índice de teléfono normalizado (últimos 10 dígitos) para búsquedas instantáneas (WhatsApp/n8n y login)
    for u in c.execute("SELECT id, telefono FROM usuarios WHERE COALESCE(telefono_clave, '') = ''").fetchall():
        c.execute("UPDATE usuarios SET telefono_clave = ? WHERE id = ?", (clave_tel(u['telefono']), u['id']))
    c.execute("CREATE INDEX IF NOT EXISTS idx_usuarios_tel ON usuarios(telefono_clave)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_pagos_ref ON pagos(referencia)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_deudas_ref ON deudas(referencia)")
    # V2: las cartas pasan a colores (Amarillas, Azules y Rojas). Los cartones viejos (Plata, Oro, Bronce,
    # Platino) se borran y se generan de nuevo. Una base nueva en el servidor también arranca con sus cartones.
    viejos = c.execute("SELECT COUNT(*) FROM cartones WHERE categoria NOT IN ('amarilla', 'azul', 'roja')").fetchone()[0]
    nueva = not c.execute("SELECT COUNT(*) FROM cartones").fetchone()[0]
    if viejos or nueva:
        c.execute("DELETE FROM cartas")
        c.execute("DELETE FROM cartones")
        cant = cfg('colores', c)
        generar_lote(c, 'amarilla', int(cant.get('amarilla', 500)))
        generar_lote(c, 'azul', int(cant.get('azul', 500)))
        guardar_cfg(c, 'azul_semana', semana_id())
    # La encuesta vieja de categorías (Bronce/Plata/Oro/Platino) ya no aplica: se cierra
    c.execute("UPDATE encuestas SET activa = 0, cerrada = ? WHERE activa = 1 AND opciones LIKE '%\"cat\"%'", (ahora(),))
    c.commit()
    c.close()


def nuevo_codigo_ref(c):
    while True:
        cod = ''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(6))
        if not c.execute("SELECT 1 FROM usuarios WHERE codigo_ref = ?", (cod,)).fetchone():
            return cod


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


def armar_premios(figura, doce=None, figura2=None, acumulado=None, activos=None):
    """Lista de premios de un canto. Todos abiertos desde la primera bola."""
    activos = activos or {}
    premios = []
    if activos.get('rapido', True):
        premios.append({'id': 'rapido', 'tipo': 'rapido', 'nombre': 'Bingo Rápido', 'desc': TIPOS['rapido']})
    if activos.get('figura', True):
        premios.append({'id': 'figura', 'tipo': 'figura', 'nombre': 'Bingo Figura', 'desc': TIPOS['figura'],
                        'figura': figura['nombre'], 'mask': figura['mask'], 'chips': chips(figura['mask'])})
    if activos.get('doce', True):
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


def evaluar(numeros, bolas_set, premio, figura_mask=None):
    """Devuelve (gano, detalle). detalle trae 'celdas': las casillas del patrón ganador (o más cercano)."""
    if isinstance(premio, str):
        premio = {'tipo': premio, 'mask': figura_mask}
    tipo = premio['tipo']
    cubierto = [n == 0 or n in bolas_set for n in numeros]
    if tipo == 'doce' and not premio.get('mask'):
        celdas = [i for i, ok in enumerate(cubierto) if ok and i != CENTRO]
        return len(celdas) >= 12, {'llevas': len(celdas), 'meta': 12, 'celdas': celdas}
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
            mejor = (nombre, faltan, idxs)
    return len(mejor[1]) == 0, {'patron': mejor[0], 'faltan': mejor[1], 'celdas': list(mejor[2])}


def generar_numeros():
    """Carta aleatoria de Bingo 75: 25 casillas por filas, centro = 0 (libre)."""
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
RANGOS = ('bronce', 'plata', 'oro', 'platino')
NOMBRE_RANGO = {'bronce': 'Bronce', 'plata': 'Plata', 'oro': 'Oro', 'platino': 'Platino'}

CONFIG_DEFECTO = {
    'cartas_por_carton': 4,
    'precio_carton': 800,          # Bs por cartón
    'reserva_minutos': 15,         # (respaldo) el tiempo real depende del rango
    'max_reservas': 20,            # (respaldo) la cantidad real depende del rango
    'meta': {'activa': True, 'objetivo': 300},
    'proximo_canto': '',           # texto libre, ej. "Sábado 8:00 pm"
    # Pantalla de espera entre cantos: cuenta regresiva a una fecha o barra de meta
    'espera': {'modo': 'meta', 'fecha': ''},
    'pausa_verificacion': 20,      # segundos que se detiene el canto al haber un bingo, para empates
    'whatsapp_url': '',
    'imagen': {'mostrar_enlace': False, 'enlace': ''},   # opciones de las imágenes para WhatsApp
    # Reparto de lo recaudado entre los premios (porcentajes) y redondeo de los montos
    'reparto': {'base': 300, 'redondeo': 1000,
                'porcentajes': {'rapido': 10, 'figura': 20, 'doce': 5, 'figura2': 0, 'lleno': 40, 'acumulado': 5},
                'activos': {'rapido': True, 'figura': True, 'doce': True, 'figura2': False, 'lleno': True, 'acumulado': True}},
    # Premios del próximo canto: 'variable' (según lo vendido) o 'fijo' (montos fijos)
    'premios_modo': 'variable',
    'premios_fijos': {'rapido': 20000, 'figura': 40000, 'doce': 10000, 'figura2': 20000, 'lleno': 80000},
    'acumulado_pozo': 0,           # Bs acumulados para el premio Acumulado
    'categorias': {'amarilla': {'activa': True}, 'azul': {'activa': True}, 'roja': {'activa': True}},
    'colores': {'amarilla': 500, 'azul': 500},
    'acumulado_figura': {'nombre': 'Letra H', 'mask': [0, 5, 10, 15, 20, 4, 9, 14, 19, 24, 11, 12, 13]},  # se mantiene hasta que salga
    'promos': [
        {'id': 'p1', 'tipo': 'paquete', 'etiqueta': 'Combo 4', 'cantidad': 4, 'precio': 2800, 'activa': True},
        {'id': 'p2', 'tipo': 'nxm', 'etiqueta': 'Lleva 6, paga 5', 'lleva': 6, 'paga': 5, 'activa': False},
    ],
    'pago_movil': [
        {'id': 'm1', 'banco': 'Banco (0000)', 'telefono': '0414-0000000', 'cedula': 'V-00000000',
         'titular': 'Titular de la cuenta', 'activo': True},
    ],
    'fiado_pausado': False,
    # Campaña y reglas de "Invita y gana" (todo editable desde Admin)
    'referidos': {
        'campana_activa': False,
        'titulo': '',
        'vence': '',
        'min_cartones': 1,
        'padrino_puntos': 50,
        'padrino_regalos': 1,
        'invitado_puntos': 50,
        'invitado_regalos': 1,
        'regalo_vencimiento': 'mes',   # mes | 7d | nunca
        'max_por_persona': 0,          # 0 = sin tope
        'exigir_verificado': False,
        'whatsapp_verif_tel': '',
    },
    # Rangos: puntos que se ganan o pierden, umbrales y beneficios. Todo editable en el Admin.
    'rangos': {
        'umbrales': {'plata': 400, 'oro': 1500, 'platino': 4000},
        'puntos': {'carton': 10, 'canto': 5, 'semana3': 20, 'bingo': 15, 'referido': 50, 'pago_rapido': 3,
                   'racha': 50, 'encuesta': 2, 'perfil': 10, 'inactividad': -75, 'fraude': -300, 'fiado_dia': -50},
        'pago_rapido_min': 5,
        'semana_cantos': 3,
        'inactividad_dias': 30,
        'advertencias_veto': 3,
        'fiado_dias': 3,
        'beneficios': {
            'bronce': {'apartar': 3, 'minutos': 15, 'regalos': 0, 'descuento': 0, 'fiado': 0},
            'plata': {'apartar': 5, 'minutos': 20, 'regalos': 1, 'descuento': 5, 'fiado': 1},
            'oro': {'apartar': 10, 'minutos': 25, 'regalos': 2, 'descuento': 10, 'fiado': 4},
            'platino': {'apartar': 20, 'minutos': 35, 'regalos': 4, 'descuento': 20, 'fiado': 12},
        },
    },
}


def cfg(clave, c=None):
    con = c or conectar()
    fila = con.execute("SELECT valor FROM config WHERE clave = ?", (clave,)).fetchone()
    if c is None:
        con.close()
    if not fila:
        return json.loads(json.dumps(CONFIG_DEFECTO.get(clave)))
    valor = json.loads(fila['valor'])
    # Completa con los valores por defecto las claves nuevas que no estén guardadas
    defecto = CONFIG_DEFECTO.get(clave)
    if isinstance(valor, dict) and isinstance(defecto, dict):
        return _mezclar(defecto, valor)
    return valor


def _mezclar(defecto, valor):
    res = json.loads(json.dumps(defecto))
    for k, v in valor.items():
        res[k] = _mezclar(res[k], v) if isinstance(v, dict) and isinstance(res.get(k), dict) else v
    return res


def cfg_todo(c=None):
    return {k: cfg(k, c) for k in CONFIG_DEFECTO}


def guardar_cfg(c, clave, valor):
    c.execute("INSERT INTO config (clave, valor) VALUES (?, ?) ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
              (clave, json.dumps(valor, ensure_ascii=False)))


def whatsapp_url(c=None):
    return (cfg('whatsapp_url', c) or WHATSAPP_ENV or '').strip()


# ----------------------------------------------------------------------------
# Precios, promociones y descuentos
# ----------------------------------------------------------------------------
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


def cotizar(c, u, n, regalos=0, fiar=False):
    """Cuánto paga el cliente por n cartones. El descuento de rango NO se suma a las promos:
    se aplica lo que más le convenga. Lo fiado va a precio completo."""
    precio = float(cfg('precio_carton', c))
    if fiar:
        return {'total': round(n * precio, 2), 'aplicado': 'Crédito KyD · precio completo', 'regalos': 0, 'pagar_n': n,
                'normal': n * precio}
    regalos = max(0, min(regalos, n))
    pagar_n = n - regalos
    t_promo, usadas = calcular_precio(pagar_n, precio, [p for p in cfg('promos', c) if p.get('activa')])
    aplicado = ' + '.join(usadas)
    total = t_promo
    if u is not None and pagar_n:
        r = rango_de(c, u)
        desc = float(beneficios_de(c, u).get('descuento') or 0)
        t_desc = round(pagar_n * precio * (1 - desc / 100), 2)
        if desc and t_desc < t_promo:
            total, aplicado = t_desc, f"Descuento {NOMBRE_RANGO[r]} {desc:g} %"
    if regalos:
        aplicado = (f"{regalos} de regalo" + (' · ' + aplicado if aplicado else ''))
    return {'total': round(total, 2), 'aplicado': aplicado, 'regalos': regalos, 'pagar_n': pagar_n, 'normal': n * precio}


# ----------------------------------------------------------------------------
# Cartones por color
# ----------------------------------------------------------------------------
CATEGORIAS = ('amarilla', 'azul', 'roja')
NOMBRE_CAT = {'amarilla': 'Amarilla', 'azul': 'Azul', 'roja': 'Roja'}
PROPIAS = ('roja',)   # las crea un cliente: nadie más las ve y, si no se pagan, se borran
PREFIJO = {'amarilla': 'AM-', 'azul': 'AZ-', 'roja': 'R-'}


def cartas_en_juego(c):
    """Cartas de todos los cartones vigentes (no cuentan las Rojas ya jugadas). Sirve para no repetir cartas."""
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
    pre = PREFIJO[categoria]
    n = c.execute(f"SELECT MAX(CAST(substr(serial, {len(pre) + 1}) AS INTEGER)) FROM cartones WHERE serial LIKE ?",
                  (pre + '%',)).fetchone()[0] or 0
    return f"{pre}{n + 1:05d}" if categoria == 'roja' else f"{pre}{n + 1:04d}"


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
    # Las Rojas se crearon solo para ese cliente: si no las pagó, se borran
    vencidos = [r['id'] for r in c.execute("SELECT id FROM cartones WHERE categoria = 'roja' AND estado = 'reservado' "
                                           "AND reservado_hasta < ?", (time.time(),))]
    if vencidos:
        borrar_cartones(c, vencidos)
        c.commit()
    n = c.execute("UPDATE cartones SET estado = 'disponible', usuario_id = NULL, reservado_hasta = NULL, apartado_en = NULL "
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


def crear_carton(c, serial, lista_numeros, categoria='amarilla'):
    cur = c.execute("INSERT INTO cartones (serial, creado, categoria) VALUES (?, ?, ?)", (serial, ahora(), categoria))
    for i, nums in enumerate(lista_numeros, 1):
        c.execute("INSERT INTO cartas (carton_id, idx, numeros) VALUES (?,?,?)", (cur.lastrowid, i, json.dumps(nums)))
    return cur.lastrowid


def renovar_azules(c, forzar=False):
    """Cada lunes 12:00 a. m. (VET) las cartas Azules cambian. Nunca en medio de un canto."""
    if juego.estado in ('jugando', 'pausa'):
        return False
    semana = semana_id()
    if not forzar and cfg('azul_semana', c) == semana:
        return False
    if cfg('azul_semana', c) is None and not forzar:
        guardar_cfg(c, 'azul_semana', semana)
        return False
    existentes = cartas_en_juego(c)
    azules = c.execute("SELECT id FROM cartones WHERE categoria = 'azul'").fetchall()
    ids = [a['id'] for a in azules]
    # las cartas viejas de las azules no cuentan para evitar repetidos (se van a reemplazar)
    for f in cartas_de_cartones(c, ids).values():
        for x in f:
            existentes.discard(json.dumps(x['numeros']))
    for a in azules:
        for ca in c.execute("SELECT id FROM cartas WHERE carton_id = ? ORDER BY idx", (a['id'],)).fetchall():
            c.execute("UPDATE cartas SET numeros = ? WHERE id = ?", (json.dumps(cartas_nuevas(c, 1, existentes)[0]), ca['id']))
    guardar_cfg(c, 'azul_semana', semana)
    c.commit()
    return True


def estado_meta(c):
    meta = cfg('meta', c)
    vendidos = c.execute("SELECT COUNT(*) FROM cartones WHERE estado = 'confirmado'").fetchone()[0]
    if juego.partida_id and juego.congelado:
        # durante el canto, lo vendido para el siguiente no incluye lo que se está jugando
        en_juego = c.execute("SELECT COUNT(*) FROM partida_cartones WHERE partida_id = ?", (juego.partida_id,)).fetchone()[0]
        if juego.estado in ('jugando', 'pausa'):
            vendidos = max(0, vendidos - en_juego)
    return {'activa': bool(meta.get('activa')), 'objetivo': int(meta.get('objetivo') or 0), 'vendidos': vendidos}


def recaudado_pendiente(c):
    """Bs cobrados por los cartones confirmados que todavía no han jugado (sin contar regalos)."""
    return float(c.execute("SELECT COALESCE(SUM(pagado), 0) FROM cartones WHERE estado = 'confirmado' AND regalo = 0").fetchone()[0])


def montos_premios(c, premios, recaudado, modo, fijos):
    rep = cfg('reparto', c)
    red = max(1, int(rep.get('redondeo') or 1))
    pozo = float(cfg('acumulado_pozo', c))
    res = {}
    for p in premios:
        pid = p['id']
        if pid == 'acumulado':
            res[pid] = pozo
        elif modo == 'fijo':
            res[pid] = float((fijos or {}).get(pid) or 0)
        else:
            pct = float((rep.get('porcentajes') or {}).get(pid) or 0) if (rep.get('activos') or {}).get(pid, True) else 0
            raw = recaudado * pct / 100.0
            if raw <= 0:
                res[pid] = 0.0
            else:
                redondeado = round(raw / red) * red
                # Nunca redondear a 0 un premio que sí tiene monto real acumulado
                res[pid] = float(redondeado if redondeado > 0 else round(raw))
    return res


# ----------------------------------------------------------------------------
# Rangos y puntos
# ----------------------------------------------------------------------------
def conf_rangos(c):
    return cfg('rangos', c)


def puntos_de(c, uid):
    return max(0, int(c.execute("SELECT COALESCE(SUM(delta), 0) FROM puntos WHERE usuario_id = ?", (uid,)).fetchone()[0]))


def rango_por_puntos(p, conf):
    um = conf['umbrales']
    if p >= um['platino']:
        return 'platino'
    if p >= um['oro']:
        return 'oro'
    if p >= um['plata']:
        return 'plata'
    return 'bronce'


def rango_de(c, u, conf=None):
    conf = conf or conf_rangos(c)
    if u['rango_fijo'] in RANGOS and (not u['rango_fijo_hasta'] or u['rango_fijo_hasta'] >= ahora()[:10]):
        return u['rango_fijo']
    return rango_por_puntos(puntos_de(c, u['id']), conf)


def beneficios_de(c, u, conf=None):
    conf = conf or conf_rangos(c)
    return conf['beneficios'][rango_de(c, u, conf)]


def sumar_puntos(c, uid, delta, tipo, motivo, ref=None):
    """Registra un movimiento. Los negativos nunca dejan el total por debajo de 0."""
    delta = int(delta)
    if delta < 0:
        delta = max(delta, -puntos_de(c, uid))
        if delta == 0:
            return 0
    if delta == 0:
        return 0
    c.execute("INSERT INTO puntos (usuario_id, delta, tipo, motivo, ref, creado) VALUES (?,?,?,?,?,?)",
              (uid, delta, tipo, motivo[:140], ref, ahora()))
    return delta


def ya_tiene_puntos(c, uid, tipo, ref):
    return c.execute("SELECT 1 FROM puntos WHERE usuario_id = ? AND tipo = ? AND ref = ?", (uid, tipo, ref)).fetchone() is not None


def info_rango(c, u):
    conf = conf_rangos(c)
    p = puntos_de(c, u['id'])
    r = rango_de(c, u, conf)
    orden = list(RANGOS)
    sig = orden[orden.index(r) + 1] if r != 'platino' else None
    return {'rango': r, 'nombre': NOMBRE_RANGO[r], 'puntos': p, 'fijo': u['rango_fijo'] in RANGOS,
            'siguiente': sig, 'siguiente_nombre': NOMBRE_RANGO.get(sig), 'meta_siguiente': conf['umbrales'].get(sig) if sig else None,
            'desde': conf['umbrales'].get(r, 0) if r != 'bronce' else 0, 'beneficios': conf['beneficios'][r]}


def deuda_vencida(c, uid):
    return c.execute("SELECT 1 FROM deudas WHERE usuario_id = ? AND estado IN ('pendiente', 'reportado') AND vence < ?",
                     (uid, time.time())).fetchone() is not None


def regalos_disponibles(c, uid):
    return c.execute("SELECT id FROM regalos WHERE usuario_id = ? AND usado = 0 AND (vence IS NULL OR vence >= ?) ORDER BY "
                     "vence IS NULL, vence, id", (uid, ahora())).fetchall()


def advertir(c, uid, motivo):
    conf = conf_rangos(c)
    c.execute("UPDATE usuarios SET advertencias = advertencias + 1 WHERE id = ?", (uid,))
    u = c.execute("SELECT advertencias FROM usuarios WHERE id = ?", (uid,)).fetchone()
    if u['advertencias'] >= int(conf.get('advertencias_veto') or 3):
        c.execute("UPDATE usuarios SET vetado = 1 WHERE id = ?", (uid,))


# ----------------------------------------------------------------------------
# Referidos (Invita y gana): ventana de 6 h + antes de 2.ª compra + campañas
# ----------------------------------------------------------------------------
def conf_referidos(c):
    rc = cfg('referidos', c)
    if rc.get('campana_activa') and rc.get('vence'):
        try:
            lim = datetime.strptime(rc['vence'][:16], '%Y-%m-%dT%H:%M').replace(tzinfo=VET)
            if ahora_dt() > lim:
                rc['campana_activa'] = False
        except ValueError:
            pass
    return rc


def puede_poner_codigo_ref(c, u):
    """Solo dentro de las primeras 6 horas desde el registro y antes de su 2.ª compra confirmada."""
    if u['referido_por']:
        return False, 0, 'Ya tienes un código de invitación registrado.'
    creado = a_dt(u['creado'])
    if not creado:
        return False, 0, 'Ventana de invitación vencida.'
    transcurrido = (ahora_dt() - creado).total_seconds()
    if transcurrido > 6 * 3600:
        return False, 0, 'El plazo de 6 horas desde tu registro ya pasó.'
    compras = c.execute("SELECT COUNT(*) FROM pagos WHERE usuario_id = ? AND estado = 'confirmado' AND monto > 0",
                        (u['id'],)).fetchone()[0]
    if compras >= 2:
        return False, 0, 'El código de invitación solo se puede ingresar antes de tu segunda compra.'
    min_rest = max(1, int((6 * 3600 - transcurrido) // 60))
    return True, min_rest, None


def _vence_regalo_ref(modo):
    if modo == 'nunca':
        return None
    if modo == '7d':
        return (ahora_dt() + timedelta(days=7)).strftime('%Y-%m-%d 23:59:59')
    return fin_de_mes()


def procesar_bono_referido(c, uid):
    """Entrega puntos y/o cartones gratis de referido cuando cumple la compra mínima y (si aplica) verificación."""
    u = c.execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone()
    if not u or not u['referido_por'] or u['ref_bono']:
        return False
    rc = conf_referidos(c)
    if rc.get('exigir_verificado') and not u['tel_verificado']:
        return False
    # Contar cartones realmente pagados (confirmados, sin regalos) del invitado
    pagos = c.execute("SELECT seriales, regalos FROM pagos WHERE usuario_id = ? AND estado = 'confirmado' AND monto > 0",
                      (uid,)).fetchall()
    total_pagados = sum(max(0, len(json.loads(p['seriales'])) - (p['regalos'] or 0)) for p in pagos)
    min_c = max(1, int(rc.get('min_cartones') or 1)) if rc.get('campana_activa') else 1
    if total_pagados < min_c:
        return False

    padrino_id = u['referido_por']
    pts_def = conf_rangos(c)['puntos']['referido']
    if rc.get('campana_activa'):
        p_pts = max(0, int(rc.get('padrino_puntos') or 0))
        i_pts = max(0, int(rc.get('invitado_puntos') or 0))
        p_reg = max(0, int(rc.get('padrino_regalos') or 0))
        i_reg = max(0, int(rc.get('invitado_regalos') or 0))
        # Tope por persona en la campaña (opcional)
        tope = int(rc.get('max_por_persona') or 0)
        if tope > 0 and p_reg > 0:
            ya_dados = c.execute("SELECT COUNT(*) FROM regalos WHERE usuario_id = ? AND origen = 'referido'", (padrino_id,)).fetchone()[0]
            if ya_dados >= tope:
                p_reg = 0
        vence_reg = _vence_regalo_ref(rc.get('regalo_vencimiento', 'mes'))
        etiqueta_camp = (rc.get('titulo') or 'Campaña Invita y gana')[:60]
    else:
        p_pts = pts_def
        i_pts = pts_def
        p_reg = 0
        i_reg = 0
        vence_reg = None
        etiqueta_camp = 'Invita y gana'

    if i_pts:
        sumar_puntos(c, uid, i_pts, 'referido', 'Bono de bienvenida por invitación')
    if p_pts:
        sumar_puntos(c, padrino_id, p_pts, 'referido', f"Tu invitado @{u['usuario']} cumplió la compra mínima")
    for _ in range(i_reg):
        c.execute("INSERT INTO regalos (usuario_id, origen, vence, nota, creado) VALUES (?,?,?,?,?)",
                  (uid, 'referido', vence_reg, f'Bienvenida · {etiqueta_camp}', ahora()))
    for _ in range(p_reg):
        c.execute("INSERT INTO regalos (usuario_id, origen, vence, nota, creado) VALUES (?,?,?,?,?)",
                  (padrino_id, 'referido', vence_reg, f"Referido @{u['usuario']} · {etiqueta_camp}", ahora()))
    c.execute("UPDATE usuarios SET ref_bono = 1 WHERE id = ?", (uid,))
    return True


# ----------------------------------------------------------------------------
# Tareas periódicas (se revisan como mucho una vez por minuto, con cualquier visita)
# ----------------------------------------------------------------------------
_mant = {'t': 0}
_mant_lock = threading.Lock()


def crear_backup(motivo='manual'):
    """Crea una copia de seguridad segura (en caliente) de bingo75.db y mantiene las últimas 25."""
    try:
        os.makedirs(BACKUPS_DIR, exist_ok=True)
        limpio = re.sub(r'[^a-zA-Z0-9_-]', '', str(motivo or 'manual'))[:24] or 'manual'
        nombre = f"bingo75_{ahora_dt().strftime('%Y%m%d_%H%M%S')}_{limpio}.db"
        destino = os.path.join(BACKUPS_DIR, nombre)
        src = sqlite3.connect(DB_PATH, timeout=15)
        dst = sqlite3.connect(destino)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        archivos = sorted(f for f in os.listdir(BACKUPS_DIR) if f.endswith('.db'))
        for viejo in archivos[:-25]:
            try:
                os.remove(os.path.join(BACKUPS_DIR, viejo))
            except OSError:
                pass
        return nombre, None
    except Exception as e:
        return None, str(e)


def backup_diario(c):
    hoy = ahora_dt().strftime('%Y-%m-%d')
    if cfg('ultimo_backup_dia', c) == hoy:
        return
    nombre, _err = crear_backup('diario')
    if nombre:
        guardar_cfg(c, 'ultimo_backup_dia', hoy)


def mantenimiento(c, forzar=False):
    if not forzar and time.time() - _mant['t'] < 60:
        return
    if not _mant_lock.acquire(blocking=False):
        return
    try:
        _mant['t'] = time.time()
        renovar_azules(c)
        regalos_mensuales(c)
        racha_mensual(c)
        castigo_inactividad(c)
        castigo_fiado(c)
        backup_diario(c)
        c.commit()
    finally:
        _mant_lock.release()


def regalos_mensuales(c):
    mes = mes_id()
    if cfg('regalos_mes', c) == mes:
        return
    conf = conf_rangos(c)
    vence = fin_de_mes()
    for u in c.execute("SELECT * FROM usuarios WHERE vetado = 0").fetchall():
        n = int(conf['beneficios'][rango_de(c, u, conf)].get('regalos') or 0)
        for _ in range(n):
            c.execute("INSERT INTO regalos (usuario_id, origen, vence, nota, creado) VALUES (?,?,?,?,?)",
                      (u['id'], 'mensual', vence, f'Regalo de {mes} por rango', ahora()))
    guardar_cfg(c, 'regalos_mes', mes)


def racha_mensual(c):
    """Al empezar un mes: +racha a quien jugó al menos un canto en cada semana del mes anterior."""
    mes = mes_id()
    previo = cfg('racha_mes', c)
    if previo == mes:
        return
    guardar_cfg(c, 'racha_mes', mes)
    if previo is None:
        return
    hoy = ahora_dt()
    fin_prev = hoy.replace(day=1) - timedelta(days=1)
    ini_prev = fin_prev.replace(day=1)
    semanas = set()
    d = ini_prev
    while d <= fin_prev:
        semanas.add(semana_id(d))
        d += timedelta(days=1)
    conf = conf_rangos(c)
    jugadas = {}
    for f in c.execute("SELECT DISTINCT pc.usuario_id, p.iniciada FROM partida_cartones pc JOIN partidas p ON p.id = pc.partida_id "
                       "WHERE pc.regalo = 0 AND p.iniciada >= ? AND p.iniciada <= ?",
                       (ini_prev.strftime('%Y-%m-%d 00:00:00'), fin_prev.strftime('%Y-%m-%d 23:59:59'))):
        dt = a_dt(f['iniciada'])
        if dt:
            jugadas.setdefault(f['usuario_id'], set()).add(semana_id(dt))
    ref = ini_prev.strftime('%Y-%m')
    for uid, sems in jugadas.items():
        if semanas <= sems and not ya_tiene_puntos(c, uid, 'racha', ref):
            sumar_puntos(c, uid, conf['puntos']['racha'], 'racha', f'Racha: jugaste todas las semanas de {ref}', ref)


def castigo_inactividad(c):
    conf = conf_rangos(c)
    dias = int(conf.get('inactividad_dias') or 30)
    limite = (ahora_dt() - timedelta(days=dias)).strftime('%Y-%m-%d %H:%M:%S')
    for u in c.execute("SELECT id, creado, ultima_compra, ultima_inactividad FROM usuarios").fetchall():
        base = max(x for x in (u['creado'], u['ultima_compra'], u['ultima_inactividad']) if x)
        if base <= limite:
            sumar_puntos(c, u['id'], conf['puntos']['inactividad'], 'inactividad', f'{dias} días sin jugar')
            c.execute("UPDATE usuarios SET ultima_inactividad = ? WHERE id = ?", (ahora(), u['id']))


def castigo_fiado(c):
    conf = conf_rangos(c)
    ahora_ts = time.time()
    for d in c.execute("SELECT * FROM deudas WHERE estado = 'pendiente' AND vence < ?", (ahora_ts,)).fetchall():
        dias = math.ceil((ahora_ts - d['vence']) / 86400)
        nuevos = dias - d['dias_penalizados']
        if nuevos > 0:
            sumar_puntos(c, d['usuario_id'], conf['puntos']['fiado_dia'] * nuevos, 'fiado',
                         f'Crédito KyD vencido ({nuevos} día{"s" if nuevos > 1 else ""} de atraso)', str(d['id']))
            c.execute("UPDATE deudas SET dias_penalizados = ? WHERE id = ?", (dias, d['id']))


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
        self.montos = {}
        self.meta = {'activa': False, 'objetivo': 0, 'vendidos': 0}
        self.extra = {}         # espera, whatsapp, modo de premios (para las pantallas)
        self.fin_ts = None
        self.reset(None)

    def aviso_venta(self):
        """Avisa a todas las pantallas abiertas que la venta cambió (y recalcula premios y meta)."""
        try:
            self.actualizar_publico()
        except Exception:
            pass
        with self.lock:
            self.venta_version += 1
            self.version += 1
            self.cond.notify_all()

    def actualizar_publico(self, c=None):
        propia = c is None
        c = c or conectar()
        try:
            recaudado = self.recaudado if self.congelado else recaudado_pendiente(c)
            if self.partida_id is None or self.estado == 'terminado':
                # próximo canto aún sin crear: se muestran los premios activos del reparto
                rep = cfg('reparto', c)
                premios = [{'id': k, 'nombre': NOMBRES_PREMIO[k]} for k in ('rapido', 'figura', 'doce', 'lleno')
                           if (rep.get('activos') or {}).get(k, True) or k == 'lleno']
                modo, fijos = cfg('premios_modo', c), cfg('premios_fijos', c)
                recaudado = recaudado_pendiente(c)
            else:
                premios, modo, fijos = self.premios, self.config.get('modo', 'variable'), self.config.get('fijos', {})
            montos = montos_premios(c, premios, recaudado, modo, fijos)
            # Estimado proyectado con la base del reparto o la meta (para que nunca se vea "0 Bs" antes de las ventas)
            rep = cfg('reparto', c)
            meta_cfg = cfg('meta', c)
            base_est = int((meta_cfg.get('objetivo') if meta_cfg.get('activa') and meta_cfg.get('objetivo') else rep.get('base')) or 0)
            est_recaudado = base_est * float(cfg('precio_carton', c) or 0)
            estimados = montos_premios(c, premios, est_recaudado, modo, fijos) if modo == 'variable' and est_recaudado > 0 else montos
            self.montos = montos if not (self.estado == 'terminado' and self.montos_fin) else self.montos_fin
            self.proximos = [{'id': p['id'], 'nombre': p['nombre'], 'monto': montos.get(p['id'], 0),
                              'estimado': estimados.get(p['id'], 0),
                              'figura': p.get('figura'), 'mask': p.get('mask')} for p in premios]
            self.modo_premios = modo
            self.meta = estado_meta(c)
            self.extra = {'espera': cfg('espera', c), 'whatsapp': whatsapp_url(c), 'proximo_canto': cfg('proximo_canto', c),
                          'pausa_verificacion': int(cfg('pausa_verificacion', c) or 0)}
        finally:
            if propia:
                c.close()

    def reset(self, partida_id, figura=None, intervalo=8, premios=None, config=None):
        self.partida_id = partida_id
        self.estado = 'sin_partida' if partida_id is None else 'espera'
        self.bolas = []
        self.cerrados = set()  # premios que ya tienen ganador y no aceptan más empates
        self.figura = figura or {'nombre': 'X grande', 'mask': FIGURAS['X grande']}
        self.premios = premios or armar_premios(self.figura)
        self.ganadores = {p['id']: [] for p in self.premios}
        self.config = config or {'modo': 'variable', 'fijos': {}}
        self.intervalo = intervalo
        self.proxima = None
        self.motivo_fin = None
        self.congelado = False
        self.recaudado = 0.0
        self.verif_hasta = None
        self.lote = []
        self.montos_fin = None
        self.proximos = []
        self.modo_premios = self.config.get('modo', 'variable')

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

    def _congelar(self):
        """Al salir la primera bola: copia los cartones confirmados que juegan este canto."""
        c = conectar()
        filas = c.execute("SELECT id, usuario_id, serial, categoria, pagado, regalo, fiado FROM cartones "
                          "WHERE estado = 'confirmado' AND usuario_id IS NOT NULL").fetchall()
        cartas = cartas_de_cartones(c, [f['id'] for f in filas])
        for f in filas:
            c.execute("INSERT OR IGNORE INTO partida_cartones (partida_id, carton_id, usuario_id, serial, categoria, cartas, "
                      "pagado, regalo, fiado) VALUES (?,?,?,?,?,?,?,?,?)",
                      (self.partida_id, f['id'], f['usuario_id'], f['serial'], f['categoria'],
                       json.dumps([x['numeros'] for x in cartas.get(f['id'], [])]), f['pagado'] or 0, f['regalo'], f['fiado']))
        self.recaudado = float(c.execute("SELECT COALESCE(SUM(pagado), 0) FROM partida_cartones WHERE partida_id = ? AND regalo = 0",
                                         (self.partida_id,)).fetchone()[0])
        c.execute("UPDATE partidas SET recaudado = ? WHERE id = ?", (self.recaudado, self.partida_id))
        c.commit()
        self.congelado = True
        self.actualizar_publico(c)
        c.close()

    def _finalizar(self, motivo):
        self.estado = 'terminado'
        self.motivo_fin = motivo
        self.proxima = None
        self.verif_hasta = None
        self.hilo_id += 1  # detiene el hilo del canto
        self.fin_ts = time.time()
        c = conectar()
        try:
            c.execute("UPDATE partidas SET finalizada=? WHERE id=?", (ahora(), self.partida_id))
            self.montos_fin = dict(self.montos)
            if self.congelado:
                cerrar_canto(c, self)
            c.commit()
        finally:
            c.close()
        self._persistir()
        self._emitir('fin', motivo=motivo)
        threading.Thread(target=self.aviso_venta, daemon=True).start()
        threading.Thread(target=crear_backup, args=(f'canto_{self.partida_id}',), daemon=True).start()

    def abiertos(self):
        return [p['id'] for p in self.premios if p['id'] not in self.cerrados]

    def _sacar_bola(self, numero=None):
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
            return 'El canto terminó'
        restantes = [n for n in range(1, 76) if n not in self.bolas]
        if not restantes:
            self._finalizar('Se cantaron las 75 bolas')
            return 'Ya salieron las 75 bolas'
        if numero is not None and numero not in restantes:
            return f'El {numero} ya salió'
        if not self.congelado:
            self._congelar()
        n = numero if numero is not None else secrets.choice(restantes)
        self.bolas.append(n)
        self.proxima = time.time() + self.intervalo
        self._persistir()
        self._emitir('bola', numero=n)
        return None

    def _bucle(self, hilo_id):
        while True:
            with self.lock:
                if self.hilo_id != hilo_id or self.estado not in ('jugando', 'pausa'):
                    return
                if self.verif_hasta:
                    if time.time() >= self.verif_hasta:
                        self._cerrar_lote()
                elif self.estado == 'jugando' and self.proxima and time.time() >= self.proxima:
                    self._sacar_bola()
            time.sleep(0.25)

    def _vigilar_verificacion(self, segundos):
        """Cierra la verificación al cumplirse el tiempo, aunque el canto esté en pausa (sin hilo de bolas)."""
        def cerrar():
            with self.lock:
                if self.verif_hasta and time.time() >= self.verif_hasta - 0.05:
                    self._cerrar_lote()
        t = threading.Timer(segundos + 0.1, cerrar)
        t.daemon = True
        t.start()

    def _cerrar_lote(self):
        if not self.verif_hasta and not self.lote:
            return
        lote, self.lote, self.verif_hasta = self.lote, [], None
        self._emitir('lote', ganadores=lote)
        if self.estado == 'jugando':
            self.proxima = time.time() + 2
        if 'lleno' in {x['premio'] for x in lote}:
            self.proxima = time.time() + 1

    def _arrancar_hilo(self):
        self.hilo_id += 1
        threading.Thread(target=self._bucle, args=(self.hilo_id,), daemon=True).start()

    # --- acciones del admin ---
    def nueva_partida(self, figura, intervalo, premios=None, config=None):
        with self.lock:
            if self.estado in ('jugando', 'pausa'):
                return 'Termina el canto actual antes de crear otro'
            c = conectar()
            cur = c.execute(
                "INSERT INTO partidas (estado, figura_nombre, figura_mask, intervalo, creada, premios, config) VALUES (?,?,?,?,?,?,?)",
                ('espera', figura['nombre'], json.dumps(figura['mask']), intervalo, ahora(),
                 json.dumps(premios or armar_premios(figura), ensure_ascii=False), json.dumps(config or {}, ensure_ascii=False)))
            c.commit()
            pid = cur.lastrowid
            c.close()
            self.hilo_id += 1
            self.reset(pid, figura, intervalo, premios, config)
            self.fin_ts = None
            self._emitir('nueva', figura=figura['nombre'])
        self.aviso_venta()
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
            if self.lote:
                self._cerrar_lote()
            self._finalizar('Canto terminado por el administrador')
            return None

    def cantar(self, numero):
        """El admin canta un número a mano (con el canto en vivo o en pausa)."""
        with self.lock:
            if self.estado not in ('jugando', 'pausa'):
                return 'Inicia el canto para cantar números'
            if self.verif_hasta:
                return 'Espera a que termine la verificación del bingo'
            return self._sacar_bola(numero)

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

    def reclamar(self, usuario, carton, marcas, rango='bronce', origen='web'):
        """Revisa TODOS los premios abiertos y entrega los que la carta cumpla."""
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
                    if premio['tipo'] == 'doce' and not premio.get('mask'):
                        orden_bola = {n: k for k, n in enumerate(self.bolas)}
                        det['celdas'] = sorted(det['celdas'], key=lambda i: orden_bola.get(numeros[i], 999))[:12]
                    patron = premio.get('figura') if premio['tipo'] in ('figura', 'doce') and premio.get('mask') else \
                        ('12 números' if premio['tipo'] == 'doce' else det.get('patron'))
                    ganador = {'usuario': usuario['usuario'], 'rango': rango, 'serial': carton['serial'],
                               'patron': patron, 'bolas': len(self.bolas), 'numeros': numeros, 'celdas': det['celdas'],
                               'premio': premio['id'], 'premio_nombre': premio['nombre'], 'origen': origen}
                    self.ganadores[premio['id']].append(ganador)
                    c = conectar()
                    c.execute("INSERT INTO ganadores (partida_id, premio, usuario_id, carton_serial, patron, bolas_cantadas, "
                              "creado, numeros, celdas, rango) VALUES (?,?,?,?,?,?,?,?,?,?)",
                              (self.partida_id, premio['id'], usuario['id'], carton['serial'], patron, len(self.bolas),
                               ahora(), json.dumps(numeros), json.dumps(det['celdas']), rango))
                    c.commit()
                    c.close()
                    self.lote.append(ganador)
                    self._emitir('ganador', **ganador)
                    ganados.append(f"{premio['nombre']} ({patron})")
                else:
                    resto = 12 - det['llevas'] if 'llevas' in det else len(det['faltan'])
                    cercanos.append((resto, premio, det))

            if ganados:
                # Pausa de verificación: el canto se detiene para que otros también puedan cantar
                if not self.verif_hasta:
                    pausa = max(3, int(self.extra.get('pausa_verificacion') or 20))
                    self.verif_hasta = time.time() + pausa
                    self._emitir('verificando', segundos=pausa)
                    self._vigilar_verificacion(pausa)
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
                premios.append({**p, 'ganadores': gan, 'estado': estado, 'monto': self.montos.get(p['id'], 0)})
            return {
                'partida_id': self.partida_id,
                'estado': self.estado,
                'bolas': self.bolas,
                'abiertos': self.abiertos(),
                'premios': premios,
                'figura': self.figura,
                'intervalo': self.intervalo,
                'proxima_en': round(max(0.0, self.proxima - time.time()), 2) if self.proxima else None,
                'verificando_en': round(max(0.0, self.verif_hasta - time.time()), 1) if self.verif_hasta else None,
                'fin_hace': round(time.time() - self.fin_ts) if self.fin_ts and self.estado == 'terminado' else None,
                'motivo_fin': self.motivo_fin,
                'modo_premios': self.modo_premios,
                'proximos': self.proximos,
                'meta': self.meta,
                'espera': self.extra.get('espera'),
                'whatsapp': self.extra.get('whatsapp'),
                'proximo_canto': self.extra.get('proximo_canto'),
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
                       r['intervalo'] or 8, json.loads(r['premios']) if r['premios'] else None,
                       json.loads(r['config']) if r['config'] else None)
            self.bolas = json.loads(r['bolas'])
            self.congelado = bool(self.bolas)
            self.recaudado = float(r['recaudado'] or 0)
            filas = c.execute("SELECT g.*, u.usuario FROM ganadores g JOIN usuarios u ON u.id = g.usuario_id "
                              "WHERE g.partida_id = ? ORDER BY g.id", (r['id'],)).fetchall()
            for f in filas:
                self.ganadores.setdefault(f['premio'], []).append(ganador_dict(f))
                self.cerrados.add(f['premio'])
            self.estado = 'espera' if r['estado'] == 'espera' else 'pausa'
        c.close()
        self.actualizar_publico()


def ganador_dict(f):
    return {'usuario': f['usuario'], 'rango': f['rango'] or 'bronce', 'serial': f['carton_serial'], 'patron': f['patron'],
            'bolas': f['bolas_cantadas'], 'numeros': json.loads(f['numeros']) if f['numeros'] else None,
            'celdas': json.loads(f['celdas']) if f['celdas'] else [], 'premio': f['premio'],
            'premio_nombre': NOMBRES_PREMIO.get(f['premio'], f['premio']), 'monto': f['monto']}


def cerrar_canto(c, j):
    """Al terminar un canto: premios a pagar (descontando deudas), puntos, pozo y cartones libres."""
    pid = j.partida_id
    conf = conf_rangos(c)
    pts = conf['puntos']
    # 1) Premios: cada premio se reparte en partes iguales entre sus ganadores (empates)
    deuda_usada = {}
    for premio in j.premios:
        gan = j.ganadores.get(premio['id']) or []
        if not gan:
            continue
        monto_total = float(j.montos.get(premio['id'], 0))
        parte = round(monto_total / len(gan), 2)
        for gn in gan:
            u = c.execute("SELECT * FROM usuarios WHERE usuario = ?", (gn['usuario'],)).fetchone()
            if not u:
                continue
            c.execute("UPDATE ganadores SET monto = ? WHERE partida_id = ? AND premio = ? AND carton_serial = ?",
                      (parte, pid, premio['id'], gn['serial']))
            gn['monto'] = parte
            sumar_puntos(c, u['id'], pts['bingo'], 'bingo', f"Ganaste {premio['nombre']} (canto #{pid})", f"{pid}:{premio['id']}:{gn['serial']}")
            if parte <= 0:
                continue   # premio sin monto: no hay nada que pagar
            # deuda de fiado pendiente: se descuenta del premio
            deuda = 0.0
            deudas = c.execute("SELECT * FROM deudas WHERE usuario_id = ? AND estado IN ('pendiente', 'reportado') ORDER BY id",
                               (u['id'],)).fetchall()
            restante = parte
            ids_desc = []
            for d in deudas:
                if d['id'] in deuda_usada or restante < d['monto']:
                    continue
                restante -= d['monto']
                deuda += d['monto']
                deuda_usada[d['id']] = True
                ids_desc.append(d['id'])
            cur = c.execute("INSERT INTO cobros (partida_id, usuario_id, premio, serial, monto, deuda, neto, estado, creado) "
                            "VALUES (?,?,?,?,?,?,?,?,?)",
                            (pid, u['id'], premio['id'], gn['serial'], parte, deuda, round(parte - deuda, 2),
                             'datos' if parte - deuda > 0 else 'pagado', ahora()))
            for did in ids_desc:
                c.execute("UPDATE deudas SET estado = 'descontada', pagada_en = ?, cobro_id = ? WHERE id = ?",
                          (ahora(), cur.lastrowid, did))
    # 2) Puntos por jugar el canto (+5) y por jugar 3+ cantos en la semana (+20, una vez por semana)
    jugadores = [r['usuario_id'] for r in c.execute(
        "SELECT DISTINCT usuario_id FROM partida_cartones WHERE partida_id = ? AND regalo = 0", (pid,))]
    semana = semana_id()
    lunes = semana + ' 00:00:00'
    for uid in jugadores:
        sumar_puntos(c, uid, pts['canto'], 'canto', f'Jugaste el canto #{pid}', str(pid))
        n = c.execute("SELECT COUNT(DISTINCT pc.partida_id) FROM partida_cartones pc JOIN partidas p ON p.id = pc.partida_id "
                      "WHERE pc.usuario_id = ? AND pc.regalo = 0 AND p.iniciada >= ?", (uid, lunes)).fetchone()[0]
        if n >= int(conf.get('semana_cantos') or 3) and not ya_tiene_puntos(c, uid, 'semana3', semana):
            sumar_puntos(c, uid, pts['semana3'], 'semana3', f'Jugaste {n} cantos esta semana', semana)
    # 3) Pozo acumulado: este canto aporta su % de lo recaudado; si alguien ganó el Acumulado, vuelve a 0
    try:
        rep_ = cfg('reparto', c)
        red = max(1, int(rep_.get('redondeo') or 1))
        activo = (rep_.get('activos') or {}).get('acumulado', True)
        aporte = round(j.recaudado * float(rep_['porcentajes'].get('acumulado', 0)) / 100 / red) * red if activo else 0
        pozo = float(cfg('acumulado_pozo', c)) + aporte
        if j.ganadores.get('acumulado'):
            pozo = aporte
        guardar_cfg(c, 'acumulado_pozo', pozo)
    except Exception:
        pass
    # 4) Cada cartón vale para UN canto: los que jugaron vuelven a estar libres (las Rojas quedan como jugadas)
    for f in c.execute("SELECT carton_id, categoria FROM partida_cartones WHERE partida_id = ?", (pid,)).fetchall():
        if f['categoria'] == 'roja':
            c.execute("UPDATE cartones SET estado = 'jugado' WHERE id = ?", (f['carton_id'],))
        else:
            c.execute("UPDATE cartones SET estado = 'disponible', usuario_id = NULL, pago_id = NULL, reservado_hasta = NULL, "
                      "apartado_en = NULL, regalo = 0, fiado = 0, pagado = 0 WHERE id = ? AND estado = 'confirmado'",
                      (f['carton_id'],))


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
    if request.endpoint not in ('static', 'stream'):
        mantenimiento(db())
    if request.method == 'POST' and not request.path.startswith('/api/integracion/'):
        token = request.form.get('csrf') or request.headers.get('X-CSRF') or ''
        if not secrets.compare_digest(token, session['csrf']):
            abort(400, 'Sesión vencida, recarga la página.')


def es_admin():
    return g.usuario is not None and clave_tel(g.usuario['telefono']) in ADMINS_TEL


@app.context_processor
def contexto():
    rango = None
    if g.get('usuario'):
        try:
            rango = rango_de(db(), g.usuario)
        except Exception:
            rango = 'bronce'
    return {'csrf': session.get('csrf', ''), 'usuario': g.get('usuario'), 'es_admin': es_admin(),
            'whatsapp_url': whatsapp_url(db()), 'nombre_sitio': NOMBRE_SITIO, 'mi_rango': rango,
            'nombre_rango': NOMBRE_RANGO, 'vivo_b75': juego.estado == 'jugando',
            'vivo_flash': bool(globals().get('flash_juego') and flash_juego.en_vivo)}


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
    datos = {'nombre': '', 'usuario': '', 'telefono': '', 'ref': (request.args.get('ref') or '').strip().upper()[:10]}
    if request.method == 'POST':
        datos = {k: (request.form.get(k) or '').strip() for k in datos}
        datos['usuario'] = datos['usuario'].lower()
        datos['ref'] = datos['ref'].upper()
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
        if not errores and db().execute("SELECT 1 FROM usuarios WHERE telefono_clave = ?", (clave_tel(tel),)).fetchone():
            errores.append('Ese teléfono ya tiene una cuenta. Inicia sesión.')
        padrino = None
        if datos['ref']:
            padrino = db().execute("SELECT id FROM usuarios WHERE codigo_ref = ?", (datos['ref'],)).fetchone()
            if not padrino:
                errores.append('Ese código de invitación no existe. Revísalo o déjalo vacío.')
        if errores:
            for e in errores:
                flash(e, 'error')
        else:
            c = db()
            cur = c.execute("INSERT INTO usuarios (nombre, usuario, telefono, telefono_clave, password_hash, creado, codigo_ref, referido_por, ultimo_rango) "
                            "VALUES (?,?,?,?,?,?,?,?,?)",
                            (datos['nombre'], datos['usuario'], tel, clave_tel(tel), generate_password_hash(pw), ahora(), nuevo_codigo_ref(c),
                             padrino['id'] if padrino else None, 'bronce'))
            c.commit()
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
            tel_in = clave_tel(alias)
            u = db().execute("SELECT * FROM usuarios WHERE usuario = ? OR (telefono_clave != '' AND telefono_clave = ?)",
                             (alias, tel_in if len(tel_in) == 10 else '__none__')).fetchone()
            if u and check_password_hash(u['password_hash'], request.form.get('password') or ''):
                session.clear()
                session['uid'] = u['id']
                session.permanent = True
                destino = request.args.get('next') or ''
                return redirect(destino if destino.startswith('/') and not destino.startswith('//')
                                else url_for('lobby'))
            _intentos.setdefault(ip, []).append(time.time())
            flash('Usuario o contraseña incorrectos.', 'error')
    return render_template('login.html', alias=alias)


@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('lobby'))


@app.route('/recuperar', methods=['GET', 'POST'])
def recuperar():
    if g.usuario:
        return redirect(url_for('sala'))
    paso = request.args.get('paso') or 'solicitar'
    telefono = (request.args.get('tel') or '').strip()
    if request.method == 'POST':
        paso = request.form.get('paso') or 'solicitar'
        telefono = (request.form.get('telefono') or '').strip()
        clave = clave_tel(telefono)
        c = db()
        u = c.execute("SELECT * FROM usuarios WHERE telefono_clave = ?", (clave,)).fetchone() if len(clave) == 10 else None
        if paso == 'solicitar':
            if not u:
                flash('No encontramos ninguna cuenta registrada con ese teléfono.', 'error')
            else:
                codigo = f"{secrets.randbelow(900000) + 100000}"
                c.execute("UPDATE codigos_clave SET usado = 1 WHERE usuario_id = ? AND usado = 0", (u['id'],))
                c.execute("INSERT INTO codigos_clave (usuario_id, codigo, creado, vence) VALUES (?,?,?,?)",
                          (u['id'], codigo, ahora(), time.time() + 900))
                c.commit()
                # Si hay webhook configurado (n8n/Evolution), lo envía automáticamente por WhatsApp
                wh = os.environ.get('WHATSAPP_RECUPERAR_WEBHOOK', '').strip()
                if wh:
                    try:
                        import urllib.request as _ur
                        req = _ur.Request(wh, json.dumps({'telefono': u['telefono'], 'usuario': u['usuario'], 'codigo': codigo}).encode(),
                                          {'Content-Type': 'application/json'})
                        _ur.urlopen(req, timeout=4)
                    except Exception:
                        pass
                flash('Código generado (válido 15 min). Revisa tu WhatsApp o pídeselo al administrador e ingrésalo abajo.', 'ok')
                return redirect(url_for('recuperar', paso='cambiar', tel=telefono))
        elif paso == 'cambiar':
            codigo = re.sub(r'\D', '', request.form.get('codigo') or '')
            nueva = request.form.get('nueva') or ''
            nueva2 = request.form.get('nueva2') or ''
            if not u:
                flash('Teléfono no encontrado.', 'error')
            elif len(nueva) < 6 or nueva != nueva2:
                flash('La nueva contraseña debe tener al menos 6 caracteres y coincidir.', 'error')
            else:
                row = c.execute("SELECT * FROM codigos_clave WHERE usuario_id = ? AND codigo = ? AND usado = 0 AND vence >= ? ORDER BY id DESC LIMIT 1",
                                (u['id'], codigo, time.time())).fetchone()
                if not row:
                    flash('Código inválido o vencido. Solicita uno nuevo.', 'error')
                else:
                    c.execute("UPDATE codigos_clave SET usado = 1 WHERE id = ?", (row['id'],))
                    c.execute("UPDATE usuarios SET password_hash = ? WHERE id = ?", (generate_password_hash(nueva), u['id']))
                    c.commit()
                    flash('¡Contraseña actualizada! Ya puedes iniciar sesión.', 'ok')
                    return redirect(url_for('login'))
    return render_template('recuperar.html', paso=paso, telefono=telefono)


# ----------------------------------------------------------------------------
# PWA (instalable como app standalone en Android y iPhone)
# ----------------------------------------------------------------------------
@app.route('/manifest.json')
def pwa_manifest():
    return jsonify({
        'name': NOMBRE_SITIO,
        'short_name': 'Bingo KyD',
        'description': 'Bingo 75 KyD y Bingo Flash KyD en vivo',
        'start_url': '/',
        'scope': '/',
        'display': 'standalone',
        'orientation': 'portrait-primary',
        'background_color': '#050505',
        'theme_color': '#050505',
        'icons': [
            {'src': url_for('static', filename='img/icono-64.png'), 'sizes': '64x64', 'type': 'image/png'},
            {'src': url_for('static', filename='img/logo-512.png'), 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any maskable'},
        ],
    })


@app.route('/sw.js')
def pwa_sw():
    js = """self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
    if (e.request.method !== 'GET' || e.request.url.includes('/stream') || e.request.url.includes('/api/')) return;
    e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
"""
    return Response(js, mimetype='application/javascript')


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
        elif accion == 'referido':
            c = db()
            puede, _mins, err_ref = puede_poner_codigo_ref(c, g.usuario)
            cod = (request.form.get('codigo_ref') or '').strip().upper()[:10]
            if not puede:
                flash(err_ref, 'error')
            elif not cod:
                flash('Escribe el código de invitación de tu amigo.', 'error')
            elif cod == (g.usuario['codigo_ref'] or ''):
                flash('No puedes usar tu propio código de invitación.', 'error')
            else:
                padrino = c.execute("SELECT id, usuario, referido_por FROM usuarios WHERE codigo_ref = ?", (cod,)).fetchone()
                if not padrino:
                    flash('Ese código de invitación no existe.', 'error')
                elif padrino['referido_por'] == g.usuario['id']:
                    flash('No se permite invitación cruzada entre dos cuentas.', 'error')
                else:
                    c.execute("UPDATE usuarios SET referido_por = ? WHERE id = ?", (padrino['id'], g.usuario['id']))
                    premiado = procesar_bono_referido(c, g.usuario['id'])
                    c.commit()
                    if premiado:
                        flash(f"¡Código de @{padrino['usuario']} aplicado y premio entregado!", 'ok')
                    else:
                        flash(f"¡Código de @{padrino['usuario']} guardado! Recibirán su premio al confirmarse tu compra.", 'ok')
        elif accion == 'pedir_verif':
            c = db()
            cod = f"{secrets.randbelow(900000) + 100000}"
            c.execute("UPDATE usuarios SET cod_verif = ? WHERE id = ?", (cod, g.usuario['id']))
            c.commit()
            flash(f"Tu código de verificación es {cod}. Envíalo por WhatsApp para verificar tu cuenta.", 'ok')
        return redirect(url_for('perfil'))

    c = db()
    uid = g.usuario['id']
    premios = c.execute(
        "SELECT g.premio, g.carton_serial, g.patron, g.bolas_cantadas, g.creado, g.partida_id, g.monto "
        "FROM ganadores g WHERE g.usuario_id = ? ORDER BY g.id DESC LIMIT 50", (uid,)).fetchall()
    historial = c.execute("SELECT * FROM puntos WHERE usuario_id = ? ORDER BY id DESC LIMIT 40", (uid,)).fetchall()
    stats = {
        'cantos': c.execute("SELECT COUNT(DISTINCT partida_id) FROM partida_cartones WHERE usuario_id = ?", (uid,)).fetchone()[0],
        'cartones': c.execute("SELECT COUNT(*) FROM partida_cartones WHERE usuario_id = ?", (uid,)).fetchone()[0],
        'bingos': len(premios),
    }
    puede_ref, min_ref, _ = puede_poner_codigo_ref(c, g.usuario)
    padrino = c.execute("SELECT usuario FROM usuarios WHERE id = ?", (g.usuario['referido_por'],)).fetchone() if g.usuario['referido_por'] else None
    camp_ref = conf_referidos(c)
    tel_verif_wa = (camp_ref.get('whatsapp_verif_tel') or next(iter(ADMINS_TEL), '')).strip()
    return render_template('perfil.html', premios=premios, premio_nombre=NOMBRES_PREMIO, info=info_rango(c, g.usuario),
                           historial=historial, stats=stats, regalos=len(regalos_disponibles(c, uid)),
                           conf_rangos=conf_rangos(c), rangos=RANGOS,
                           puede_ref=puede_ref, min_ref=min_ref, padrino=padrino['usuario'] if padrino else None,
                           camp_ref=camp_ref, tel_verif_wa=tel_verif_wa)


@app.route('/api/yo')
@login_requerido
def api_yo():
    """Rango, avisos y pendientes del jugador (para insignias, banners y el popup de cobro)."""
    c = db()
    u = g.usuario
    info = info_rango(c, u)
    aviso_rango = None
    if u['ultimo_rango'] != info['rango']:
        if u['ultimo_rango']:
            sube = RANGOS.index(info['rango']) > RANGOS.index(u['ultimo_rango']) if u['ultimo_rango'] in RANGOS else True
            aviso_rango = {'sube': sube, 'rango': info['rango'], 'nombre': info['nombre']}
        c.execute("UPDATE usuarios SET ultimo_rango = ? WHERE id = ?", (info['rango'], u['id']))
        c.commit()
    deudas = [dict(d) for d in c.execute("SELECT id, monto, cartones, vence, estado, dias_penalizados FROM deudas "
                                          "WHERE usuario_id = ? AND estado IN ('pendiente', 'reportado') ORDER BY id", (u['id'],))]
    vencidas = [d for d in deudas if d['vence'] < time.time()]
    perdidos = sum(d['dias_penalizados'] for d in vencidas) * abs(conf_rangos(c)['puntos']['fiado_dia'])
    enc_pend = c.execute(
        "SELECT COUNT(*) FROM encuestas e WHERE e.activa = 1 "
        "AND NOT EXISTS (SELECT 1 FROM votos v WHERE v.encuesta_id = e.id AND v.usuario_id = ?)", (u['id'],)).fetchone()[0]
    return jsonify({'ok': True, 'usuario': u['usuario'], 'rango': info, 'aviso_rango': aviso_rango,
                    'vetado': bool(u['vetado']), 'advertencias': u['advertencias'],
                    'deudas': deudas, 'bloqueado': bool(vencidas), 'puntos_perdidos_fiado': perdidos,
                    'cobros_pendientes': c.execute("SELECT COUNT(*) FROM cobros WHERE usuario_id = ? AND estado = 'datos'",
                                                   (u['id'],)).fetchone()[0],
                    'encuestas_pendientes': enc_pend,
                    'regalos': len(regalos_disponibles(c, u['id'])), 'modo_juego': u['modo_juego'] or 'auto',
                    'en_canto': juego.estado in ('jugando', 'pausa')})


MODOS_JUEGO = ('auto', 'cartas', 'tablero')


@app.route('/api/modo', methods=['POST'])
@login_requerido
def api_modo():
    """Modo de juego del jugador (se guarda en su cuenta y se puede cambiar cuando quiera, incluso en pleno canto)."""
    modo = str((request.get_json(silent=True) or {}).get('modo') or '')
    if modo not in MODOS_JUEGO:
        return jsonify({'ok': False, 'mensaje': 'Modo no válido'}), 400
    db().execute("UPDATE usuarios SET modo_juego = ? WHERE id = ?", (modo, g.usuario['id']))
    db().commit()
    return jsonify({'ok': True, 'modo': modo, 'mensaje': 'Modo de juego guardado'})


# ----------------------------------------------------------------------------
# Lobby principal (Bingo KyD) + Sala en vivo (/bingo75) + API del jugador
# ----------------------------------------------------------------------------
@app.route('/')
def lobby():
    c = db()
    info = info_rango(c, g.usuario) if g.usuario else None
    fl = flash_juego.snapshot(g.usuario['id'] if g.usuario else None) if 'flash_juego' in globals() else {}
    return render_template(
        'lobby.html',
        info=info,
        b75_estado=juego.estado,
        b75_proximo=juego.extra.get('proximo_canto') or '',
        b75_meta=juego.meta,
        b75_precio=float(cfg('precio_carton', c) or 0),
        fl_vivo=bool(fl.get('en_vivo')),
        fl_rondas=fl.get('rondas') or [],
        fl_precio=(fl.get('config') or {}).get('precio_linea', 500),
    )


@app.route('/bingo75')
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


def cartas_del_jugador(c, uid):
    """Cartas que juegan: las del canto en curso (copia congelada) o, si no ha empezado, las confirmadas."""
    res = []
    if juego.partida_id and juego.congelado and juego.estado in ('jugando', 'pausa'):
        filas = c.execute("SELECT serial, categoria, cartas FROM partida_cartones WHERE partida_id = ? AND usuario_id = ? "
                          "ORDER BY categoria, serial", (juego.partida_id, uid)).fetchall()
        for f in filas:
            for i, nums in enumerate(json.loads(f['cartas']), 1):
                res.append({'serial': etiqueta_carta(f['serial'], i), 'carton': f['serial'], 'idx': i, 'numeros': nums,
                            'categoria': f['categoria']})
        return res, 'jugando'
    filas = c.execute("SELECT id, serial, categoria FROM cartones WHERE usuario_id = ? AND estado = 'confirmado' "
                      "ORDER BY categoria, serial", (uid,)).fetchall()
    cartas = cartas_de_cartones(c, [f['id'] for f in filas])
    for f in filas:
        for ca in cartas.get(f['id'], []):
            res.append({'serial': etiqueta_carta(f['serial'], ca['idx']), 'carton': f['serial'],
                        'idx': ca['idx'], 'numeros': ca['numeros'], 'categoria': f['categoria']})
    return res, 'proximo'


@app.route('/api/mis-cartas')
@login_requerido
def api_mis_cartas():
    cartas, modo = cartas_del_jugador(db(), g.usuario['id'])
    return jsonify({'ok': True, 'cartas': cartas, 'modo': modo, 'modo_juego': g.usuario['modo_juego'] or 'auto'})


def carta_en_canto(c, uid, etiqueta_):
    serial, _, idx = etiqueta_.rpartition('-')
    if not idx.isdigit() or not juego.partida_id:
        return None
    f = c.execute("SELECT cartas FROM partida_cartones WHERE partida_id = ? AND serial = ? AND usuario_id = ?",
                  (juego.partida_id, serial, uid)).fetchone()
    if not f:
        return None
    lista = json.loads(f['cartas'])
    i = int(idx)
    return lista[i - 1] if 1 <= i <= len(lista) else None


@app.route('/api/bingo', methods=['POST'])
@login_requerido
def api_bingo():
    datos = request.get_json(silent=True) or {}
    etq = str(datos.get('serial') or '')
    marcas = [int(n) for n in (datos.get('marcas') or []) if str(n).isdigit()]
    nums = carta_en_canto(db(), g.usuario['id'], etq)
    if nums is None:
        return jsonify({'ok': False, 'titulo': 'Carta no encontrada',
                        'mensaje': 'Esa carta no juega este canto (no es tuya o se compró para el próximo).'}), 404
    return jsonify(juego.reclamar(dict(g.usuario), {'serial': etq, 'numeros': nums}, marcas, rango_de(db(), g.usuario)))


# ----------------------------------------------------------------------------
# Historial de bingos
# ----------------------------------------------------------------------------
@app.route('/rangos')
def rangos():
    c = db()
    return render_template('rangos.html', conf=conf_rangos(c), rangos=RANGOS,
                           info=info_rango(c, g.usuario) if g.usuario else None)


@app.route('/historial')
def historial():
    return render_template('historial.html')


@app.route('/api/historial')
def api_historial():
    c = db()
    partidas = c.execute("SELECT id, figura_nombre, bolas, iniciada, finalizada, premios, recaudado FROM partidas "
                         "WHERE finalizada IS NOT NULL AND iniciada IS NOT NULL ORDER BY id DESC LIMIT 60").fetchall()
    res = []
    for p in partidas:
        gan = c.execute("SELECT g.*, u.usuario FROM ganadores g JOIN usuarios u ON u.id = g.usuario_id WHERE g.partida_id = ? "
                        "ORDER BY g.id", (p['id'],)).fetchall()
        res.append({'id': p['id'], 'figura': p['figura_nombre'], 'bolas': len(json.loads(p['bolas'])),
                    'fecha': p['iniciada'], 'fin': p['finalizada'],
                    'ganadores': [{'usuario': x['usuario'], 'rango': x['rango'] or 'bronce', 'premio': NOMBRES_PREMIO.get(x['premio'], x['premio']),
                                   'serial': x['carton_serial'], 'monto': x['monto']} for x in gan]})
    return jsonify({'ok': True, 'partidas': res})


@app.route('/api/historial/<int:pid>')
def api_historial_detalle(pid):
    c = db()
    p = c.execute("SELECT * FROM partidas WHERE id = ?", (pid,)).fetchone()
    if not p:
        abort(404)
    gan = c.execute("SELECT g.*, u.usuario FROM ganadores g JOIN usuarios u ON u.id = g.usuario_id WHERE g.partida_id = ? "
                    "ORDER BY g.id", (pid,)).fetchall()
    return jsonify({'ok': True, 'id': pid, 'figura': p['figura_nombre'], 'bolas': json.loads(p['bolas']),
                    'fecha': p['iniciada'], 'fin': p['finalizada'], 'motivo': p['motivo_fin'],
                    'premios': json.loads(p['premios']) if p['premios'] else [],
                    'ganadores': [ganador_dict(x) for x in gan]})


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
        'premios': juego.proximos,
        'modo_premios': juego.modo_premios,
        'en_canto': juego.estado in ('jugando', 'pausa'),
        'fiado_pausado': bool(conf['fiado_pausado']),
        'fiado_dias': conf['rangos'].get('fiado_dias', 3),
        'campana_ref': conf_referidos(c),
    }


@app.route('/api/venta/catalogo')
def api_venta_catalogo():
    """Cartas de todos los cartones: se descarga una vez y el navegador la guarda (cambia si se renuevan las Azules)."""
    c = db()
    uid = g.usuario['id'] if g.usuario else -1
    filas = c.execute("SELECT id, serial FROM cartones WHERE estado != 'jugado' AND (categoria != 'roja' "
                      "OR usuario_id = ?) ORDER BY serial", (uid,)).fetchall()
    cartas = cartas_de_cartones(c, [f['id'] for f in filas])
    r = jsonify({'ok': True, 'semana': cfg('azul_semana', c),
                 'cartones': {f['serial']: [x['numeros'] for x in cartas.get(f['id'], [])] for f in filas}})
    r.headers['Cache-Control'] = 'private, no-cache'
    return r


def mi_cuenta_venta(c, u):
    """Límites del jugador según su rango (apartar, minutos, regalos, fiado)."""
    conf = conf_rangos(c)
    b = beneficios_de(c, u, conf)
    lunes = semana_id() + ' 00:00:00'
    fiados = c.execute("SELECT COALESCE(SUM(cartones), 0) FROM deudas WHERE usuario_id = ? AND creado >= ?",
                       (u['id'], lunes)).fetchone()[0]
    return {'rango': rango_de(c, u, conf), 'apartar': int(b['apartar']), 'minutos': int(b['minutos']),
            'descuento': b['descuento'], 'fiado_semana': int(b['fiado']), 'fiado_usado': int(fiados),
            'regalos': len(regalos_disponibles(c, u['id'])), 'vetado': bool(u['vetado']),
            'bloqueado': deuda_vencida(c, u['id'])}


@app.route('/api/venta')
def api_venta():
    """Estado liviano de la venta: qué cartones están libres, apartados o en pago (los vendidos no se listan)."""
    c = db()
    liberar_vencidas(c)
    res = publico_venta(c)
    uid = g.usuario['id'] if g.usuario else None
    ahora_ts = time.time()
    # Todos los cartones vigentes; los que tienen dueño (apartados, en pago o vendidos) muestran su nick
    res['cartones'] = [
        {'serial': f['serial'], 'estado': f['estado'], 'mio': uid is not None and f['usuario_id'] == uid,
         'categoria': f['categoria'], 'dueno': f['usuario'],
         'vence_en': max(0, round(f['reservado_hasta'] - ahora_ts)) if f['reservado_hasta'] else None}
        for f in c.execute("SELECT c.serial, c.estado, c.usuario_id, c.reservado_hasta, c.categoria, u.usuario FROM cartones c "
                           "LEFT JOIN usuarios u ON u.id = c.usuario_id "
                           "WHERE c.estado != 'jugado' AND (c.categoria != 'roja' OR c.usuario_id = ?) "
                           "ORDER BY c.serial", (uid or -1,))]
    res['semana_azul'] = cfg('azul_semana', c)
    mias = [x for x in res['cartones'] if x['mio'] and x['estado'] == 'reservado']
    res['mi_seleccion'] = mias
    if g.usuario:
        res['yo'] = mi_cuenta_venta(c, g.usuario)
        q = cotizar(c, g.usuario, len(mias))
        res['total'], res['promos_aplicadas'] = q['total'], ([q['aplicado']] if q['aplicado'] else [])
        res['cotizacion'] = q
    else:
        res['total'], _ = calcular_precio(len(mias), float(res['precio']), res['promos'])
        res['promos_aplicadas'] = []
    res['ok'] = True
    return jsonify(res)


def puede_comprar(c, u):
    if u['vetado']:
        return 'Tu cuenta está suspendida. Comunícate con el administrador.'
    if deuda_vencida(c, u['id']):
        return 'Tienes un saldo de Crédito KyD vencido. Págalo para volver a jugar.'
    return None


def tope_apartar(c, u):
    b = beneficios_de(c, u)
    return int(b['apartar']), int(b['minutos'])


@app.route('/api/venta/<accion>', methods=['POST'])
@login_requerido
def api_venta_accion(accion):
    datos = request.get_json(silent=True) if request.is_json else request.form.to_dict()
    datos = datos or {}
    c = db()
    liberar_vencidas(c)
    uid = g.usuario['id']
    u = g.usuario

    if accion in ('reservar', 'roja', 'azar'):
        bloqueo = puede_comprar(c, u)
        if bloqueo:
            return jsonify({'ok': False, 'mensaje': bloqueo})
        maximo, minutos = tope_apartar(c, u)
        actuales = c.execute("SELECT COUNT(*) FROM cartones WHERE usuario_id = ? AND estado = 'reservado'", (uid,)).fetchone()[0]
        if actuales >= maximo:
            return jsonify({'ok': False, 'mensaje': f'Con tu rango puedes apartar hasta {maximo} cartones a la vez.'})
        hasta = time.time() + minutos * 60

    if accion == 'azar':
        cat_req = str(datos.get('categoria') or 'amarilla')
        if cat_req not in ('amarilla', 'azul'):
            return jsonify({'ok': False, 'mensaje': 'Elige Amarilla o Azul para apartar al azar.'})
        if not (cfg('categorias', c).get(cat_req) or {}).get('activa', True):
            return jsonify({'ok': False, 'mensaje': 'Ese color no está a la venta ahora.'})
        pedir = max(1, min(int(datos.get('cantidad') or 1), maximo - actuales))
        libres = [r['serial'] for r in c.execute(
            "SELECT serial FROM cartones WHERE categoria = ? AND estado = 'disponible' ORDER BY RANDOM() LIMIT ?",
            (cat_req, pedir))]
        if not libres:
            return jsonify({'ok': False, 'mensaje': 'No quedan cartones disponibles de ese color.'})
        apartados = []
        ahora_ts = time.time()
        for ser in libres:
            if c.execute("UPDATE cartones SET estado = 'reservado', usuario_id = ?, reservado_hasta = ?, apartado_en = ? "
                         "WHERE serial = ? AND estado = 'disponible'", (uid, hasta, ahora_ts, ser)).rowcount:
                apartados.append(ser)
        if not apartados:
            return jsonify({'ok': False, 'mensaje': 'Esos cartones se acaban de apartar. Intenta de nuevo.'})
        c.execute("UPDATE cartones SET reservado_hasta = ? WHERE usuario_id = ? AND estado = 'reservado'", (hasta, uid))
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': True, 'seriales': apartados,
                        'mensaje': f"Apartaste {len(apartados)} cartón(es) al azar: {', '.join(apartados)}"})

    if accion == 'roja':
        # Carta Roja: el cliente eligió sus números. Vale para el próximo canto y no puede repetir otra carta.
        if not (cfg('categorias', c).get('roja') or {}).get('activa', True):
            return jsonify({'ok': False, 'mensaje': 'Las cartas Rojas no están a la venta ahora.'})
        lista, err = validar_cartas_cliente(c, datos.get('cartas'))
        if err:
            return jsonify({'ok': False, 'mensaje': err})
        serial = siguiente_serial(c, 'roja')
        cid = crear_carton(c, serial, lista, 'roja')
        c.execute("UPDATE cartones SET estado = 'reservado', usuario_id = ?, reservado_hasta = ?, apartado_en = ? WHERE id = ?",
                  (uid, hasta, time.time(), cid))
        c.execute("UPDATE cartones SET reservado_hasta = ? WHERE usuario_id = ? AND estado = 'reservado'", (hasta, uid))
        guardado = None
        if datos.get('guardar'):
            guardado = guardar_diseno(c, uid, lista, datos.get('nombre'), datos.get('diseno_id'))
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': True, 'serial': serial, 'cartas': lista, 'guardado': guardado})

    if accion == 'reservar':
        serial = str(datos.get('serial'))
        cat_f = c.execute("SELECT categoria FROM cartones WHERE serial = ?", (serial,)).fetchone()
        if cat_f and not (cfg('categorias', c).get(cat_f['categoria']) or {}).get('activa', True):
            return jsonify({'ok': False, 'mensaje': 'Ese color no está a la venta ahora.'})
        n = c.execute("UPDATE cartones SET estado = 'reservado', usuario_id = ?, reservado_hasta = ?, apartado_en = ? "
                      "WHERE serial = ? AND estado = 'disponible'", (uid, hasta, time.time(), serial)).rowcount
        if not n:
            return jsonify({'ok': False, 'mensaje': 'Ese cartón lo acaba de apartar otra persona. Elige otro.'})
        # todas mis reservas vencen juntas
        c.execute("UPDATE cartones SET reservado_hasta = ? WHERE usuario_id = ? AND estado = 'reservado'", (hasta, uid))
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': True})

    if accion == 'soltar':
        roja = c.execute("SELECT id FROM cartones WHERE serial = ? AND usuario_id = ? AND estado = 'reservado' AND categoria = 'roja'",
                         (str(datos.get('serial')), uid)).fetchone()
        if roja:
            borrar_cartones(c, [roja['id']])
        c.execute("UPDATE cartones SET estado = 'disponible', usuario_id = NULL, reservado_hasta = NULL, apartado_en = NULL "
                  "WHERE serial = ? AND usuario_id = ? AND estado = 'reservado'", (str(datos.get('serial')), uid))
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': True})

    if accion == 'cotizar':
        mias = c.execute("SELECT COUNT(*) FROM cartones WHERE usuario_id = ? AND estado = 'reservado'", (uid,)).fetchone()[0]
        return jsonify({'ok': True, **cotizar(c, u, mias, int(datos.get('regalos') or 0), bool(datos.get('fiar')))})

    if accion == 'pagar':
        return pagar(c, u, datos)
    abort(404)


def validar_cartas_cliente(c, crudas):
    por = int(cfg('cartas_por_carton', c))
    crudas = crudas if isinstance(crudas, list) else []
    if len(crudas) != por:
        return None, f'El cartón debe tener {por} cartas.'
    lista = []
    for i, nums in enumerate(crudas, 1):
        try:
            nums = [int(x or 0) for x in nums]
        except (TypeError, ValueError):
            return None, f'Carta {i}: completa todos los números.'
        if len(nums) == 25 and any(n == 0 for k, n in enumerate(nums) if k != CENTRO):
            return None, f'Carta {i}: faltan números por elegir.'
        v, err = validar_numeros(nums)
        if err:
            return None, f'Carta {i}: {err}'
        lista.append(v)
    claves = [json.dumps(x) for x in lista]
    if len(set(claves)) < len(claves):
        return None, 'Dos de tus cartas son iguales: cambia al menos un número.'
    vigentes = cartas_en_juego(c)
    for i, k in enumerate(claves, 1):
        if k in vigentes:
            return None, f'La carta {i} ya existe en otro cartón: cambia al menos un número.'
    return lista, None


def guardar_diseno(c, uid, lista, nombre=None, diseno_id=None):
    nombre = str(nombre or '').strip()[:40]
    if diseno_id:
        n = c.execute("UPDATE disenos SET cartas = ?, nombre = COALESCE(NULLIF(?, ''), nombre) WHERE id = ? AND usuario_id = ?",
                      (json.dumps(lista), nombre, int(diseno_id), uid)).rowcount
        if n:
            return 'actualizado'
    ya = c.execute("SELECT id FROM disenos WHERE usuario_id = ? AND cartas = ?", (uid, json.dumps(lista))).fetchone()
    if ya:
        return 'existente'
    total = c.execute("SELECT COUNT(*) FROM disenos WHERE usuario_id = ?", (uid,)).fetchone()[0]
    if total >= 20:
        return 'lleno'
    c.execute("INSERT INTO disenos (usuario_id, nombre, cartas, creado) VALUES (?,?,?,?)",
              (uid, nombre or f'Mi diseño {total + 1}', json.dumps(lista), ahora()))
    return 'nuevo'


def pagar(c, u, datos):
    uid = u['id']
    bloqueo = puede_comprar(c, u)
    if bloqueo:
        return jsonify({'ok': False, 'mensaje': bloqueo})
    mias = c.execute("SELECT id, serial, categoria, apartado_en FROM cartones WHERE usuario_id = ? AND estado = 'reservado' "
                     "ORDER BY serial", (uid,)).fetchall()
    if not mias:
        return jsonify({'ok': False, 'mensaje': 'Tu reserva venció. Vuelve a elegir tus cartones.'})
    seriales = [f['serial'] for f in mias]
    conf = conf_rangos(c)
    precio = float(cfg('precio_carton', c))

    if datos.get('modo') == 'fiar':
        b = beneficios_de(c, u, conf)
        limite = int(b.get('fiado') or 0)
        if not limite:
            return jsonify({'ok': False, 'mensaje': 'Tu rango todavía no tiene acceso a Crédito KyD.'})
        if cfg('fiado_pausado', c):
            return jsonify({'ok': False, 'mensaje': 'Crédito KyD está pausado por ahora.'})
        if not datos.get('acepto'):
            return jsonify({'ok': False, 'mensaje': 'Debes aceptar las condiciones de Crédito KyD.'})
        lunes = semana_id() + ' 00:00:00'
        usados = c.execute("SELECT COALESCE(SUM(cartones), 0) FROM deudas WHERE usuario_id = ? AND creado >= ?",
                           (uid, lunes)).fetchone()[0]
        if usados + len(mias) > limite:
            return jsonify({'ok': False, 'mensaje': f'Tu cupo semanal de Crédito KyD es de {limite} cartón(es) y ya usaste {usados}.'})
        dias = int(conf.get('fiado_dias') or 3)
        monto = round(len(mias) * precio, 2)
        c.execute("INSERT INTO deudas (usuario_id, seriales, cartones, monto, creado, vence) VALUES (?,?,?,?,?,?)",
                  (uid, json.dumps(seriales), len(mias), monto, ahora(), time.time() + dias * 86400))
        c.execute("UPDATE cartones SET estado = 'confirmado', reservado_hasta = NULL, fiado = 1, regalo = 0, pagado = ? "
                  "WHERE usuario_id = ? AND estado = 'reservado'", (precio, uid))
        c.execute("UPDATE usuarios SET ultima_compra = ? WHERE id = ?", (ahora(), uid))
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': True, 'mensaje': f'¡Listo! Activaste Crédito KyD por {len(mias)} cartón(es) ({monto:,.2f} Bs). '
                                              f'Tienes {dias} días para pagar.'})

    # Pago normal (con cartones de regalo opcionales)
    disponibles = regalos_disponibles(c, uid)
    n_reg = max(0, min(int(datos.get('regalos') or 0), len(disponibles), len(mias)))
    q = cotizar(c, u, len(mias), n_reg)
    gratis = mias[:n_reg]
    pagados = mias[n_reg:]
    unitario = round(q['total'] / len(pagados), 2) if pagados else 0
    comprobante = None
    if q['total'] > 0:
        if 'comprobante' in request.files and request.files['comprobante'].filename:
            comprobante, err_c = guardar_comprobante(request.files['comprobante'])
            if err_c:
                return jsonify({'ok': False, 'mensaje': err_c})
        referencia = re.sub(r'\D', '', str(datos.get('referencia') or ''))
        banco = str(datos.get('banco') or '').strip()[:60]
        tel_pago = limpiar_telefono(datos.get('telefono_pago'))[:20]
        if not comprobante and not 4 <= len(referencia) <= 20:
            return jsonify({'ok': False, 'mensaje': 'Escribe la referencia del pago o sube la foto del comprobante.'})
        if referencia and not 4 <= len(referencia) <= 20:
            return jsonify({'ok': False, 'mensaje': 'La referencia debe tener entre 4 y 20 números.'})
        if not comprobante and not banco:
            return jsonify({'ok': False, 'mensaje': 'Indica desde qué banco pagaste (o sube el comprobante).'})
        if not referencia:
            referencia = 'COMPROBANTE'
        if not banco:
            banco = 'Ver comprobante'
    else:
        referencia, banco, tel_pago = 'REGALO', 'Regalo', ''
    inicio = min((f['apartado_en'] or time.time()) for f in mias)
    rapido = (time.time() - inicio) <= float(conf.get('pago_rapido_min') or 5) * 60
    estado = 'reportado' if q['total'] > 0 else 'confirmado'
    cur = c.execute("INSERT INTO pagos (usuario_id, seriales, monto, banco, referencia, telefono_pago, creado, estado, regalos, "
                    "rapido, detalle, revisado, revisado_por, comprobante) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (uid, json.dumps(seriales), q['total'], banco, referencia, tel_pago, ahora(), estado, n_reg, int(rapido),
                     q['aplicado'], ahora() if estado == 'confirmado' else None, 'sistema' if estado == 'confirmado' else None,
                     comprobante))
    pid = cur.lastrowid
    for f in gratis:
        c.execute("UPDATE cartones SET estado = ?, reservado_hasta = NULL, pago_id = ?, regalo = 1, pagado = 0 WHERE id = ?",
                  (estado, pid, f['id']))
    for f in pagados:
        c.execute("UPDATE cartones SET estado = ?, reservado_hasta = NULL, pago_id = ?, regalo = 0, pagado = ? WHERE id = ?",
                  (estado, pid, unitario, f['id']))
    for r in disponibles[:n_reg]:
        c.execute("UPDATE regalos SET usado = 1, pago_id = ? WHERE id = ?", (pid, r['id']))
    c.commit()
    juego.aviso_venta()
    if estado == 'confirmado':
        return jsonify({'ok': True, 'mensaje': f'¡Listo! Usaste {n_reg} cartón(es) de regalo. Ya juegan en el próximo canto.'})
    return jsonify({'ok': True, 'mensaje': f'¡Listo! Reportaste el pago de {len(seriales)} cartón(es). '
                                          'Te avisaremos cuando esté confirmado.'})


@app.route('/api/disenos', methods=['GET', 'POST'])
@login_requerido
def api_disenos():
    """Diseños de cartas Rojas: guardar, editar, renombrar y borrar."""
    c = db()
    uid = g.usuario['id']
    msg = None
    if request.method == 'POST':
        datos = request.get_json(silent=True) or {}
        accion = datos.get('accion')
        if accion == 'borrar':
            c.execute("DELETE FROM disenos WHERE id = ? AND usuario_id = ?", (int(datos.get('id') or 0), uid))
        elif accion == 'guardar':
            por = int(cfg('cartas_por_carton', c))
            crudas = datos.get('cartas') if isinstance(datos.get('cartas'), list) else []
            lista = []
            for i, nums in enumerate(crudas[:por], 1):
                try:
                    nums = [int(x or 0) for x in nums]
                except (TypeError, ValueError):
                    return jsonify({'ok': False, 'mensaje': f'Carta {i}: hay un número inválido.'})
                if any(n == 0 for k, n in enumerate(nums) if k != CENTRO):
                    return jsonify({'ok': False, 'mensaje': f'Carta {i}: completa todos los números antes de guardar.'})
                v, err = validar_numeros(nums)
                if err:
                    return jsonify({'ok': False, 'mensaje': f'Carta {i}: {err}'})
                lista.append(v)
            if len(lista) != por:
                return jsonify({'ok': False, 'mensaje': f'El diseño debe tener {por} cartas completas.'})
            r = guardar_diseno(c, uid, lista, datos.get('nombre'), datos.get('id'))
            msg = {'nuevo': 'Diseño guardado', 'actualizado': 'Cambios guardados', 'existente': 'Ese diseño ya estaba guardado',
                   'lleno': 'Ya tienes 20 diseños: borra alguno para guardar otro'}[r]
        elif accion == 'renombrar':
            c.execute("UPDATE disenos SET nombre = ? WHERE id = ? AND usuario_id = ?",
                      (str(datos.get('nombre') or 'Mi diseño').strip()[:40], int(datos.get('id') or 0), uid))
        c.commit()
    return jsonify({'ok': True, 'mensaje': msg, 'disenos': [{'id': r['id'], 'nombre': r['nombre'], 'cartas': json.loads(r['cartas'])}
                                                           for r in c.execute("SELECT * FROM disenos WHERE usuario_id = ? ORDER BY id", (uid,))]})


@app.route('/api/mis-cartones')
@login_requerido
def api_mis_cartones():
    c = db()
    liberar_vencidas(c)
    uid = g.usuario['id']
    filas = c.execute("SELECT c.id, c.serial, c.estado, c.reservado_hasta, c.categoria, c.regalo, c.fiado, p.estado AS pago_estado, "
                      "p.motivo, p.referencia, p.monto FROM cartones c LEFT JOIN pagos p ON p.id = c.pago_id "
                      "WHERE c.usuario_id = ? AND c.estado NOT IN ('jugado') ORDER BY c.estado = 'confirmado' DESC, c.serial",
                      (uid,)).fetchall()
    cartas = cartas_de_cartones(c, [f['id'] for f in filas])
    en_juego = []
    if juego.partida_id and juego.congelado and juego.estado in ('jugando', 'pausa'):
        en_juego = [dict(serial=f['serial'], categoria=f['categoria'], cartas=json.loads(f['cartas']), estado='jugando',
                         regalo=f['regalo'], fiado=f['fiado'])
                    for f in c.execute("SELECT * FROM partida_cartones WHERE partida_id = ? AND usuario_id = ? ORDER BY serial",
                                       (juego.partida_id, uid))]
    en_juego_ids = {r['carton_id'] for r in c.execute("SELECT carton_id FROM partida_cartones WHERE partida_id = ?",
                                                        (juego.partida_id or -1,))} if en_juego else set()
    rechazados = c.execute("SELECT seriales, motivo, referencia, revisado FROM pagos WHERE usuario_id = ? "
                           "AND estado = 'rechazado' ORDER BY id DESC LIMIT 5", (uid,)).fetchall()
    return jsonify({'ok': True, 'en_juego': en_juego, 'cartones': [{
        'serial': f['serial'], 'estado': f['estado'], 'referencia': f['referencia'], 'categoria': f['categoria'],
        'regalo': f['regalo'], 'fiado': f['fiado'],
        'vence_en': max(0, round(f['reservado_hasta'] - time.time())) if f['reservado_hasta'] else None,
        'cartas': [x['numeros'] for x in cartas.get(f['id'], [])]} for f in filas if f['id'] not in en_juego_ids],
        'rechazados': [{'seriales': json.loads(r['seriales']), 'motivo': r['motivo'], 'referencia': r['referencia'],
                        'fecha': r['revisado']} for r in rechazados],
        'meta': estado_meta(c)})


# ----------------------------------------------------------------------------
# Fiado: el cliente reporta el pago de su deuda
# ----------------------------------------------------------------------------
@app.route('/comprobantes/<path:nombre>')
@login_requerido
def ver_comprobante(nombre):
    nombre = os.path.basename(nombre)
    if not es_admin():
        c = db()
        uid = g.usuario['id']
        mio = c.execute("SELECT 1 FROM pagos WHERE comprobante = ? AND usuario_id = ?", (nombre, uid)).fetchone() or \
              c.execute("SELECT 1 FROM deudas WHERE comprobante = ? AND usuario_id = ?", (nombre, uid)).fetchone() or \
              c.execute("SELECT 1 FROM flash_pagos WHERE comprobante = ? AND usuario_id = ?", (nombre, uid)).fetchone()
        if not mio:
            abort(403)
    return send_from_directory(COMPROBANTES_DIR, nombre)


@app.route('/api/deudas', methods=['GET', 'POST'])
@login_requerido
def api_deudas():
    c = db()
    uid = g.usuario['id']
    if request.method == 'POST':
        datos = request.get_json(silent=True) if request.is_json else request.form.to_dict()
        datos = datos or {}
        comprobante = None
        if 'comprobante' in request.files and request.files['comprobante'].filename:
            comprobante, err_c = guardar_comprobante(request.files['comprobante'])
            if err_c:
                return jsonify({'ok': False, 'mensaje': err_c})
        referencia = re.sub(r'\D', '', str(datos.get('referencia') or ''))
        banco = str(datos.get('banco') or '').strip()[:60]
        if not comprobante and (not 4 <= len(referencia) <= 20 or not banco):
            return jsonify({'ok': False, 'mensaje': 'Escribe el banco y la referencia, o sube la foto del comprobante.'})
        if referencia and not 4 <= len(referencia) <= 20:
            return jsonify({'ok': False, 'mensaje': 'La referencia debe tener entre 4 y 20 números.'})
        if not referencia:
            referencia = 'COMPROBANTE'
        if not banco:
            banco = 'Ver comprobante'
        n = c.execute("UPDATE deudas SET estado = 'reportado', referencia = ?, banco = ?, reportado_en = ?, comprobante = ? "
                      "WHERE usuario_id = ? AND estado = 'pendiente'", (referencia, banco, time.time(), comprobante, uid)).rowcount
        c.commit()
        juego.aviso_venta()
        return jsonify({'ok': bool(n), 'mensaje': 'Pago reportado. Te avisaremos cuando lo confirmemos.' if n else 'No tienes deudas por pagar.'})
    deudas = [dict(d) for d in c.execute("SELECT * FROM deudas WHERE usuario_id = ? ORDER BY id DESC LIMIT 30", (uid,))]
    return jsonify({'ok': True, 'deudas': deudas, 'ahora': time.time()})


# ----------------------------------------------------------------------------
# Premios: el ganador indica a qué pago móvil se le paga
# ----------------------------------------------------------------------------
def limpiar_cuenta(d):
    d = d or {}
    cuenta = {'banco': str(d.get('banco') or '').strip()[:60], 'telefono': limpiar_telefono(d.get('telefono'))[:20],
              'cedula': str(d.get('cedula') or '').strip().upper()[:20], 'titular': str(d.get('titular') or '').strip()[:60]}
    if not all(cuenta.values()) or len(clave_tel(cuenta['telefono'])) != 10:
        return None
    return cuenta


def bono_perfil(c, uid):
    u = c.execute("SELECT perfil_bono FROM usuarios WHERE id = ?", (uid,)).fetchone()
    if u and not u['perfil_bono']:
        sumar_puntos(c, uid, conf_rangos(c)['puntos']['perfil'], 'perfil', 'Perfil completo (pago móvil para premios)')
        c.execute("UPDATE usuarios SET perfil_bono = 1 WHERE id = ?", (uid,))


@app.route('/api/cuentas', methods=['GET', 'POST'])
@login_requerido
def api_cuentas():
    c = db()
    uid = g.usuario['id']
    if request.method == 'POST':
        datos = request.get_json(silent=True) or {}
        if datos.get('accion') == 'borrar':
            c.execute("DELETE FROM cuentas_cobro WHERE id = ? AND usuario_id = ?", (int(datos.get('id') or 0), uid))
        else:
            cuenta = limpiar_cuenta(datos)
            if not cuenta:
                return jsonify({'ok': False, 'mensaje': 'Completa banco, teléfono, cédula y titular.'})
            if c.execute("SELECT COUNT(*) FROM cuentas_cobro WHERE usuario_id = ?", (uid,)).fetchone()[0] >= 5:
                return jsonify({'ok': False, 'mensaje': 'Puedes guardar hasta 5 pagos móviles.'})
            c.execute("INSERT INTO cuentas_cobro (usuario_id, banco, telefono, cedula, titular, creado) VALUES (?,?,?,?,?,?)",
                      (uid, cuenta['banco'], cuenta['telefono'], cuenta['cedula'], cuenta['titular'], ahora()))
            bono_perfil(c, uid)
        c.commit()
    return jsonify({'ok': True, 'cuentas': [dict(r) for r in c.execute(
        "SELECT id, banco, telefono, cedula, titular FROM cuentas_cobro WHERE usuario_id = ? ORDER BY id", (uid,))]})


@app.route('/api/cobros', methods=['GET'])
@login_requerido
def api_cobros():
    c = db()
    uid = g.usuario['id']
    filas = c.execute("SELECT * FROM cobros WHERE usuario_id = ? ORDER BY id DESC LIMIT 30", (uid,)).fetchall()
    return jsonify({'ok': True, 'cobros': [{**dict(f), 'premio_nombre': NOMBRES_PREMIO.get(f['premio'], f['premio']),
                                            'cuenta': json.loads(f['cuenta']) if f['cuenta'] else None} for f in filas],
                    'cuentas': [dict(r) for r in c.execute("SELECT id, banco, telefono, cedula, titular FROM cuentas_cobro "
                                                            "WHERE usuario_id = ? ORDER BY id", (uid,))]})


@app.route('/api/cobros/cuenta', methods=['POST'])
@login_requerido
def api_cobros_cuenta():
    """El ganador elige (o escribe) su pago móvil para TODOS sus premios pendientes."""
    c = db()
    uid = g.usuario['id']
    datos = request.get_json(silent=True) or {}
    if datos.get('cuenta_id'):
        f = c.execute("SELECT banco, telefono, cedula, titular FROM cuentas_cobro WHERE id = ? AND usuario_id = ?",
                      (int(datos['cuenta_id']), uid)).fetchone()
        cuenta = dict(f) if f else None
    else:
        cuenta = limpiar_cuenta(datos.get('nueva'))
        if cuenta and datos.get('guardar'):
            c.execute("INSERT INTO cuentas_cobro (usuario_id, banco, telefono, cedula, titular, creado) VALUES (?,?,?,?,?,?)",
                      (uid, cuenta['banco'], cuenta['telefono'], cuenta['cedula'], cuenta['titular'], ahora()))
            bono_perfil(c, uid)
    if not cuenta:
        return jsonify({'ok': False, 'mensaje': 'Completa los datos del pago móvil (banco, teléfono, cédula y titular).'})
    n = c.execute("UPDATE cobros SET cuenta = ?, estado = 'por_pagar' WHERE usuario_id = ? AND estado = 'datos'",
                  (json.dumps(cuenta, ensure_ascii=False), uid)).rowcount
    c.commit()
    return jsonify({'ok': True, 'mensaje': f'Listo: te pagaremos {"tus premios" if n > 1 else "tu premio"} a ese pago móvil.'})


# ----------------------------------------------------------------------------
# Integración (n8n): bingo cantado por WhatsApp
# ----------------------------------------------------------------------------
@app.route('/api/integracion/bingo', methods=['POST'])
def api_integracion_bingo():
    """n8n manda el teléfono de quien cantó BINGO en el grupo. Se revisan sus cartas del canto en curso."""
    if not INTEGRACION_TOKEN or not secrets.compare_digest(request.headers.get('X-Token', ''), INTEGRACION_TOKEN):
        abort(404)
    datos = request.get_json(silent=True) or {}
    c = db()
    tel = clave_tel(datos.get('telefono'))
    u = c.execute("SELECT * FROM usuarios WHERE telefono_clave = ?", (tel,)).fetchone() if len(tel) == 10 else None
    if not u:
        return jsonify({'ok': False, 'motivo': 'sin_cuenta', 'mensaje': 'Ese número no tiene cuenta en la página.'})
    if not (juego.partida_id and juego.congelado and juego.estado in ('jugando', 'pausa')):
        return jsonify({'ok': False, 'motivo': 'sin_canto', 'mensaje': 'No hay un canto en curso.'})
    cartas = c.execute("SELECT serial, cartas FROM partida_cartones WHERE partida_id = ? AND usuario_id = ?",
                       (juego.partida_id, u['id'])).fetchall()
    if not cartas:
        return jsonify({'ok': False, 'motivo': 'sin_cartas', 'mensaje': f"@{u['usuario']} no tiene cartones en este canto."})
    rango = rango_de(c, u)
    resultados = []
    for f in cartas:
        for i, nums in enumerate(json.loads(f['cartas']), 1):
            r = juego.reclamar(dict(u), {'serial': etiqueta_carta(f['serial'], i), 'numeros': nums}, [], rango, 'whatsapp')
            if r.get('gano'):
                resultados.append(r['mensaje'])
    if resultados:
        return jsonify({'ok': True, 'gano': True, 'usuario': u['usuario'], 'mensaje': ' · '.join(resultados)})
    return jsonify({'ok': True, 'gano': False, 'usuario': u['usuario'], 'mensaje': f"@{u['usuario']} todavía no tiene bingo."})


@app.route('/api/integracion/verificar', methods=['POST'])
def api_integracion_verificar():
    """n8n/Evolution envía {telefono, codigo} al recibir 'VERIFICAR 123456' por WhatsApp."""
    if not INTEGRACION_TOKEN or not secrets.compare_digest(request.headers.get('X-Token', ''), INTEGRACION_TOKEN):
        abort(404)
    datos = request.get_json(silent=True) or {}
    tel = clave_tel(datos.get('telefono'))
    cod = re.sub(r'\D', '', str(datos.get('codigo') or ''))
    c = db()
    u = c.execute("SELECT * FROM usuarios WHERE telefono_clave = ?", (tel,)).fetchone() if len(tel) == 10 else None
    if not u:
        return jsonify({'ok': False, 'mensaje': 'Teléfono sin cuenta registrada.'})
    if u['tel_verificado']:
        return jsonify({'ok': True, 'usuario': u['usuario'], 'mensaje': 'Esta cuenta ya estaba verificada.'})
    if not cod or cod != (u['cod_verif'] or ''):
        return jsonify({'ok': False, 'mensaje': 'Código de verificación incorrecto.'})
    c.execute("UPDATE usuarios SET tel_verificado = 1, cod_verif = NULL WHERE id = ?", (u['id'],))
    premiado = procesar_bono_referido(c, u['id'])
    c.commit()
    return jsonify({'ok': True, 'usuario': u['usuario'], 'bono_referido': premiado, 'mensaje': f"Cuenta @{u['usuario']} verificada."})


# ----------------------------------------------------------------------------
# Encuestas (múltiples activas, 2 a 6 opciones, +2 puntos al responder)
# ----------------------------------------------------------------------------
def _formatear_encuesta(c, e, uid=None, con_resultados=False):
    ops = json.loads(e['opciones'])
    mi = c.execute("SELECT opcion FROM votos WHERE encuesta_id = ? AND usuario_id = ?", (e['id'], uid)).fetchone() if uid else None
    mostrar_votos = bool(e['mostrar_votos']) if 'mostrar_votos' in e.keys() else False
    res = {'id': e['id'], 'pregunta': e['pregunta'], 'opciones': ops, 'activa': bool(e['activa']),
           'mi_voto': mi['opcion'] if mi else None, 'mostrar_votos': mostrar_votos,
           'puntos': conf_rangos(c)['puntos']['encuesta']}
    if con_resultados or res['mi_voto']:
        conteo = {r['opcion']: r['n'] for r in c.execute("SELECT opcion, COUNT(*) AS n FROM votos WHERE encuesta_id = ? GROUP BY opcion", (e['id'],))}
        total = sum(conteo.values())
        res['porcentajes'] = {o['id']: (round(conteo.get(o['id'], 0) / total * 100) if total else 0) for o in ops}
        if con_resultados or mostrar_votos:
            res['votos'] = {o['id']: conteo.get(o['id'], 0) for o in ops}
            res['total'] = total
    return res


def encuestas_activas(c, uid=None, con_resultados=False):
    filas = c.execute("SELECT * FROM encuestas WHERE activa = 1 ORDER BY id DESC").fetchall()
    return [_formatear_encuesta(c, e, uid, con_resultados) for e in filas]


@app.route('/api/encuesta')
def api_encuesta():
    uid = g.usuario['id'] if g.usuario else None
    lista = encuestas_activas(db(), uid)
    return jsonify({'ok': True, 'encuestas': lista, 'encuesta': lista[0] if lista else None})


@app.route('/api/encuesta/votar', methods=['POST'])
@login_requerido
def api_encuesta_votar():
    c = db()
    d = request.get_json(silent=True) or {}
    eid = d.get('encuesta_id')
    if eid:
        e_row = c.execute("SELECT * FROM encuestas WHERE id = ? AND activa = 1", (int(eid),)).fetchone()
    else:
        e_row = c.execute("SELECT * FROM encuestas WHERE activa = 1 ORDER BY id DESC LIMIT 1").fetchone()
    opcion = str(d.get('opcion') or '')
    if not e_row:
        return jsonify({'ok': False, 'mensaje': 'La encuesta ya cerró.'})
    ops = json.loads(e_row['opciones'])
    if opcion not in {o['id'] for o in ops}:
        return jsonify({'ok': False, 'mensaje': 'Opción no válida.'})
    try:
        c.execute("INSERT INTO votos (encuesta_id, usuario_id, opcion, creado) VALUES (?,?,?,?)",
                  (e_row['id'], g.usuario['id'], opcion, ahora()))
        if not ya_tiene_puntos(c, g.usuario['id'], 'encuesta', str(e_row['id'])):
            sumar_puntos(c, g.usuario['id'], conf_rangos(c)['puntos']['encuesta'], 'encuesta', 'Respondiste una encuesta', str(e_row['id']))
        c.commit()
    except sqlite3.IntegrityError:
        return jsonify({'ok': False, 'mensaje': 'Ya votaste en esta encuesta.'})
    juego.aviso_venta()
    lista = encuestas_activas(c, g.usuario['id'])
    actual = next((x for x in lista if x['id'] == e_row['id']), None)
    return jsonify({'ok': True, 'encuesta': actual, 'encuestas': lista})


# ----------------------------------------------------------------------------
# Panel de administración
# ----------------------------------------------------------------------------
@app.route('/admin')
@login_requerido
@admin_requerido
def admin():
    return render_template('admin.html', figuras=FIGURAS, formas_doce=FORMAS_DOCE, acumulado_figura=cfg('acumulado_figura'))


def _resp(error, ok_msg='Listo', **extra):
    if error:
        return jsonify({'ok': False, 'mensaje': error}), 400
    return jsonify({'ok': True, 'mensaje': ok_msg, **extra})


@app.route('/admin/api/resumen')
@login_requerido
@admin_requerido
def admin_resumen():
    c = db()
    liberar_vencidas(c)
    por_estado = {r['estado']: r['n'] for r in c.execute("SELECT estado, COUNT(*) AS n FROM cartones GROUP BY estado")}
    por_color = {r['categoria']: r['n'] for r in c.execute("SELECT categoria, COUNT(*) AS n FROM cartones WHERE estado != 'jugado' GROUP BY categoria")}
    return jsonify({'ok': True, 'cartones': por_estado, 'colores': por_color,
                    'pagos_pendientes': c.execute("SELECT COUNT(*) FROM pagos WHERE estado = 'reportado'").fetchone()[0],
                    'deudas_reportadas': c.execute("SELECT COUNT(*) FROM deudas WHERE estado = 'reportado'").fetchone()[0],
                    'deudas_total': c.execute("SELECT COALESCE(SUM(monto), 0) FROM deudas WHERE estado IN ('pendiente', 'reportado')").fetchone()[0],
                    'cobros_pendientes': c.execute("SELECT COUNT(*) FROM cobros WHERE estado IN ('datos', 'por_pagar')").fetchone()[0],
                    'usuarios': c.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0],
                    'semana_azul': cfg('azul_semana', c),
                    'meta': estado_meta(c), 'config': cfg_todo(c)})


def _entero(v, a, b, defecto=0):
    try:
        return max(a, min(b, int(float(v))))
    except (TypeError, ValueError):
        return defecto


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
        if 'proximo_canto' in datos:
            guardar_cfg(c, 'proximo_canto', str(datos['proximo_canto'])[:80])
        if 'espera' in datos:
            e = datos['espera'] or {}
            guardar_cfg(c, 'espera', {'modo': 'fecha' if e.get('modo') == 'fecha' else 'meta', 'fecha': str(e.get('fecha') or '')[:16]})
        if 'pausa_verificacion' in datos:
            guardar_cfg(c, 'pausa_verificacion', _entero(datos['pausa_verificacion'], 3, 120, 20))
        if 'whatsapp_url' in datos:
            url = str(datos['whatsapp_url'] or '').strip()[:200]
            if url and not url.startswith('https://'):
                return _resp('El enlace de WhatsApp debe empezar por https://')
            guardar_cfg(c, 'whatsapp_url', url)
        if 'fiado_pausado' in datos:
            guardar_cfg(c, 'fiado_pausado', bool(datos['fiado_pausado']))
        if 'referidos' in datos:
            rf = datos['referidos'] or {}
            actual = cfg('referidos', c)
            actual.update({
                'campana_activa': bool(rf.get('campana_activa')),
                'titulo': str(rf.get('titulo') or '').strip()[:160],
                'vence': str(rf.get('vence') or '')[:16],
                'min_cartones': _entero(rf.get('min_cartones'), 1, 50, 1),
                'padrino_puntos': _entero(rf.get('padrino_puntos'), 0, 10000, 50),
                'padrino_regalos': _entero(rf.get('padrino_regalos'), 0, 20, 0),
                'invitado_puntos': _entero(rf.get('invitado_puntos'), 0, 10000, 50),
                'invitado_regalos': _entero(rf.get('invitado_regalos'), 0, 20, 0),
                'regalo_vencimiento': rf.get('regalo_vencimiento') if rf.get('regalo_vencimiento') in ('mes', '7d', 'nunca') else 'mes',
                'max_por_persona': _entero(rf.get('max_por_persona'), 0, 200, 0),
                'exigir_verificado': bool(rf.get('exigir_verificado')),
                'whatsapp_verif_tel': limpiar_telefono(rf.get('whatsapp_verif_tel'))[:20],
            })
            guardar_cfg(c, 'referidos', actual)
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
        if 'premios_modo' in datos:
            guardar_cfg(c, 'premios_modo', 'fijo' if datos['premios_modo'] == 'fijo' else 'variable')
        if 'premios_fijos' in datos:
            guardar_cfg(c, 'premios_fijos', {k: max(0.0, float((datos['premios_fijos'] or {}).get(k) or 0))
                                             for k in ('rapido', 'figura', 'doce', 'figura2', 'lleno')})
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
        if 'rangos' in datos:
            err = guardar_rangos(c, datos['rangos'] or {})
            if err:
                return _resp(err)
    except (TypeError, ValueError):
        return _resp('Hay un valor inválido, revisa los números')
    c.commit()
    juego.aviso_venta()
    return _resp(None, 'Guardado. Ya se ve en la página.')


def guardar_rangos(c, r):
    actual = conf_rangos(c)
    um = r.get('umbrales') or actual['umbrales']
    umbrales = {k: _entero(um.get(k), 1, 10 ** 7, actual['umbrales'][k]) for k in ('plata', 'oro', 'platino')}
    if not umbrales['plata'] < umbrales['oro'] < umbrales['platino']:
        return 'Los umbrales deben ir de menor a mayor: Plata < Oro < Platino'
    pts_in = r.get('puntos') or {}
    puntos = {}
    for k, v in actual['puntos'].items():
        x = _entero(pts_in.get(k, v), -10000, 10000, v)
        puntos[k] = -abs(x) if k in ('inactividad', 'fraude', 'fiado_dia') else abs(x)
    ben_in = r.get('beneficios') or {}
    beneficios = {}
    for rg in RANGOS:
        b, a = ben_in.get(rg) or {}, actual['beneficios'][rg]
        beneficios[rg] = {'apartar': _entero(b.get('apartar', a['apartar']), 1, 200, a['apartar']),
                          'minutos': _entero(b.get('minutos', a['minutos']), 2, 240, a['minutos']),
                          'regalos': _entero(b.get('regalos', a['regalos']), 0, 50, a['regalos']),
                          'descuento': _entero(b.get('descuento', a['descuento']), 0, 90, a['descuento']),
                          'fiado': _entero(b.get('fiado', a['fiado']), 0, 200, a['fiado'])}
    guardar_cfg(c, 'rangos', {
        'umbrales': umbrales, 'puntos': puntos, 'beneficios': beneficios,
        'pago_rapido_min': _entero(r.get('pago_rapido_min', actual['pago_rapido_min']), 1, 60, 5),
        'semana_cantos': _entero(r.get('semana_cantos', actual['semana_cantos']), 1, 30, 3),
        'inactividad_dias': _entero(r.get('inactividad_dias', actual['inactividad_dias']), 1, 365, 30),
        'advertencias_veto': _entero(r.get('advertencias_veto', actual['advertencias_veto']), 1, 20, 3),
        'fiado_dias': _entero(r.get('fiado_dias', actual['fiado_dias']), 1, 60, 3),
    })
    return None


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
        c = db()
        if acum:
            acum['limite'] = max(10, min(75, int(acum.get('limite') or 30)))
            guardar_cfg(c, 'acumulado_figura', {'nombre': acum['nombre'], 'mask': acum['mask']})
        rep = cfg('reparto', c)
        premios = armar_premios(figura, doce_forma, figura2, acum, rep.get('activos'))
        modo = 'fijo' if datos.get('premios_modo') == 'fijo' else 'variable'
        fijos = {k: max(0.0, float((datos.get('premios_fijos') or {}).get(k) or 0)) for k in ('rapido', 'figura', 'doce', 'figura2', 'lleno')}
        guardar_cfg(c, 'premios_modo', modo)
        guardar_cfg(c, 'premios_fijos', fijos)
        c.commit()
        return _resp(juego.nueva_partida(figura, intervalo, premios, {'modo': modo, 'fijos': fijos}), 'Canto creado')
    if accion == 'intervalo':
        juego.cambiar_intervalo(max(3, min(60, int(datos.get('segundos') or 8))))
        return _resp(None)
    if accion == 'cantar':
        n = _entero(datos.get('numero'), 0, 75, 0)
        if not 1 <= n <= 75:
            return _resp('Elige un número del 1 al 75')
        return _resp(juego.cantar(n), f'Cantaste el {etiqueta(n)}')
    acciones = {'iniciar': juego.iniciar, 'pausar': juego.pausar,
                'reanudar': juego.reanudar, 'terminar': juego.terminar}
    if accion not in acciones:
        abort(404)
    return _resp(acciones[accion]())


@app.route('/admin/api/pagos')
@login_requerido
@admin_requerido
def admin_pagos():
    c = db()
    estado = request.args.get('estado', 'reportado')
    filas = c.execute(
        "SELECT p.*, u.usuario, u.nombre, u.telefono FROM pagos p JOIN usuarios u ON u.id = p.usuario_id "
        "WHERE p.estado = ? ORDER BY p.id DESC LIMIT 200", (estado,)).fetchall()
    return jsonify({'ok': True, 'pagos': [
        {**dict(f), 'seriales': json.loads(f['seriales']),
         'ref_duplicada': referencia_duplicada(c, f['referencia'], excluir_pago=f['id']),
         'comprobante_url': url_for('ver_comprobante', nombre=f['comprobante']) if f['comprobante'] else None}
        for f in filas]})


@app.route('/admin/api/pagos/<int:pid>/<accion>', methods=['POST'])
@login_requerido
@admin_requerido
def admin_pago_accion(pid, accion):
    c = db()
    p = c.execute("SELECT * FROM pagos WHERE id = ?", (pid,)).fetchone()
    if not p or p['estado'] != 'reportado':
        return _resp('Ese pago ya fue revisado')
    quien = g.usuario['usuario']
    conf = conf_rangos(c)
    pts = conf['puntos']
    uid = p['usuario_id']
    if accion == 'confirmar':
        c.execute("UPDATE pagos SET estado = 'confirmado', revisado = ?, revisado_por = ? WHERE id = ?", (ahora(), quien, pid))
        c.execute("UPDATE cartones SET estado = 'confirmado' WHERE pago_id = ? AND estado = 'reportado'", (pid,))
        pagados = len(json.loads(p['seriales'])) - (p['regalos'] or 0)
        if pagados > 0:
            sumar_puntos(c, uid, pts['carton'] * pagados, 'carton', f'{pagados} cartón(es) pagado(s)', f'pago:{pid}')
            if p['rapido']:
                sumar_puntos(c, uid, pts['pago_rapido'], 'pago_rapido', 'Pago rápido', f'pago:{pid}')
            c.execute("UPDATE usuarios SET ultima_compra = ? WHERE id = ?", (ahora(), uid))
            # Referido (puntos y/o cartones gratis según campaña activa)
            procesar_bono_referido(c, uid)
        msg = 'Pago confirmado: los cartones ya son del cliente'
    elif accion == 'rechazar':
        datos = request.get_json(silent=True) or {}
        motivo = str(datos.get('motivo') or 'Pago no encontrado')[:120]
        fraude = bool(datos.get('fraude'))
        c.execute("UPDATE pagos SET estado = 'rechazado', motivo = ?, revisado = ?, revisado_por = ?, fraude = ? WHERE id = ?",
                  (motivo, ahora(), quien, int(fraude), pid))
        rojas = [r['id'] for r in c.execute("SELECT id FROM cartones WHERE pago_id = ? AND estado = 'reportado' AND categoria = 'roja'", (pid,))]
        borrar_cartones(c, rojas)
        c.execute("UPDATE cartones SET estado = 'disponible', usuario_id = NULL, pago_id = NULL, regalo = 0, pagado = 0, apartado_en = NULL "
                  "WHERE pago_id = ? AND estado = 'reportado'", (pid,))
        c.execute("UPDATE regalos SET usado = 0, pago_id = NULL WHERE pago_id = ?", (pid,))
        if fraude:
            sumar_puntos(c, uid, pts['fraude'], 'fraude', f'Pago falso (ref. {p["referencia"]})', f'pago:{pid}')
            advertir(c, uid, 'Pago falso')
        msg = 'Pago rechazado: los cartones vuelven a estar a la venta' + (' · se aplicó la sanción por fraude' if fraude else '')
    else:
        abort(404)
    c.commit()
    juego.aviso_venta()
    return _resp(None, msg)


# ---------- Jugadores y rangos ----------
@app.route('/admin/api/jugadores')
@login_requerido
@admin_requerido
def admin_jugadores():
    c = db()
    conf = conf_rangos(c)
    q = (request.args.get('q') or '').strip().lower()
    filtro_rango = request.args.get('rango') or ''
    inactivos = request.args.get('inactivos') == '1'
    digitos = re.sub(r'\D', '', q)
    res = []
    limite_inact = (ahora_dt() - timedelta(days=30)).strftime('%Y-%m-%d %H:%M:%S')
    for u in c.execute("SELECT * FROM usuarios ORDER BY id DESC").fetchall():
        if q and q not in u['usuario'] and q not in u['nombre'].lower() and not (len(digitos) >= 4 and digitos in re.sub(r'\D', '', u['telefono'])):
            continue
        r = rango_de(c, u, conf)
        if filtro_rango and r != filtro_rango:
            continue
        if inactivos and (u['ultima_compra'] or u['creado']) > limite_inact:
            continue
        uid = u['id']
        res.append({
            'id': uid, 'usuario': u['usuario'], 'nombre': u['nombre'], 'telefono': u['telefono'],
            'rango': r, 'fijo': u['rango_fijo'] in RANGOS, 'puntos': puntos_de(c, uid),
            'cartones': c.execute("SELECT COUNT(*) FROM partida_cartones WHERE usuario_id = ?", (uid,)).fetchone()[0],
            'cantos': c.execute("SELECT COUNT(DISTINCT partida_id) FROM partida_cartones WHERE usuario_id = ?", (uid,)).fetchone()[0],
            'bingos': c.execute("SELECT COUNT(*) FROM ganadores WHERE usuario_id = ?", (uid,)).fetchone()[0],
            'pagado': c.execute("SELECT COALESCE(SUM(monto), 0) FROM pagos WHERE usuario_id = ? AND estado = 'confirmado'", (uid,)).fetchone()[0]
            + c.execute("SELECT COALESCE(SUM(monto), 0) FROM deudas WHERE usuario_id = ? AND estado IN ('pagada', 'descontada')", (uid,)).fetchone()[0],
            'debe': c.execute("SELECT COALESCE(SUM(monto), 0) FROM deudas WHERE usuario_id = ? AND estado IN ('pendiente', 'reportado')", (uid,)).fetchone()[0],
            'ultima': u['ultima_compra'], 'advertencias': u['advertencias'], 'vetado': bool(u['vetado']),
            'tel_verificado': bool(u['tel_verificado']), 'cod_verif': u['cod_verif'],
        })
        if len(res) >= 300:
            break
    return jsonify({'ok': True, 'jugadores': res})


@app.route('/admin/api/jugador/<int:uid>', methods=['GET', 'POST'])
@login_requerido
@admin_requerido
def admin_jugador(uid):
    c = db()
    u = c.execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone()
    if not u:
        abort(404)
    if request.method == 'POST':
        d = request.get_json(silent=True) or {}
        accion = d.get('accion')
        motivo = str(d.get('motivo') or '').strip()[:120]
        quien = g.usuario['usuario']
        if accion == 'puntos':
            delta = _entero(d.get('delta'), -100000, 100000, 0)
            if not delta or not motivo:
                return _resp('Escribe la cantidad de puntos y el motivo')
            sumar_puntos(c, uid, delta, 'admin', f'{motivo} (por @{quien})')
        elif accion == 'rango':
            rg = d.get('rango') if d.get('rango') in RANGOS else None
            hasta = str(d.get('hasta') or '')[:10] or None
            c.execute("UPDATE usuarios SET rango_fijo = ?, rango_fijo_hasta = ? WHERE id = ?", (rg, hasta, uid))
        elif accion == 'advertencia':
            if _entero(d.get('delta'), -1, 1, 0) > 0:
                advertir(c, uid, motivo or 'Advertencia del administrador')
            else:
                c.execute("UPDATE usuarios SET advertencias = MAX(0, advertencias - 1) WHERE id = ?", (uid,))
        elif accion == 'veto':
            vet = bool(d.get('vetado'))
            c.execute("UPDATE usuarios SET vetado = ?" + (", advertencias = 0" if not vet else "") + " WHERE id = ?", (int(vet), uid))
        elif accion == 'regalo':
            n = _entero(d.get('cantidad'), 1, 50, 1)
            vence = (str(d.get('vence') or '')[:10] + ' 23:59:59') if d.get('vence') else None
            for _ in range(n):
                c.execute("INSERT INTO regalos (usuario_id, origen, vence, nota, creado) VALUES (?,?,?,?,?)",
                          (uid, 'admin', vence, motivo or f'Regalo de @{quien}', ahora()))
        elif accion == 'verificar_tel':
            ver = 1 if d.get('verificado', True) else 0
            c.execute("UPDATE usuarios SET tel_verificado = ?, cod_verif = NULL WHERE id = ?", (ver, uid))
            if ver:
                procesar_bono_referido(c, uid)
        else:
            abort(404)
        c.commit()
        juego.aviso_venta()
        u = c.execute("SELECT * FROM usuarios WHERE id = ?", (uid,)).fetchone()
    info = info_rango(c, u)
    return jsonify({'ok': True, 'jugador': {
        'id': uid, 'usuario': u['usuario'], 'nombre': u['nombre'], 'telefono': u['telefono'], 'creado': u['creado'],
        'rango': info, 'rango_fijo': u['rango_fijo'], 'rango_fijo_hasta': u['rango_fijo_hasta'],
        'advertencias': u['advertencias'], 'vetado': bool(u['vetado']), 'codigo_ref': u['codigo_ref'],
        'tel_verificado': bool(u['tel_verificado']), 'cod_verif': u['cod_verif'],
        'regalos': len(regalos_disponibles(c, uid)),
        'puntos': [dict(x) for x in c.execute("SELECT delta, tipo, motivo, creado FROM puntos WHERE usuario_id = ? ORDER BY id DESC LIMIT 60", (uid,))],
        'pagos': [dict(x) for x in c.execute("SELECT id, monto, estado, referencia, creado, seriales FROM pagos WHERE usuario_id = ? ORDER BY id DESC LIMIT 20", (uid,))],
        'premios': [dict(x) for x in c.execute("SELECT partida_id, premio, carton_serial, monto, creado FROM ganadores WHERE usuario_id = ? ORDER BY id DESC LIMIT 20", (uid,))],
        'deudas': [dict(x) for x in c.execute("SELECT id, monto, cartones, estado, creado, vence FROM deudas WHERE usuario_id = ? ORDER BY id DESC LIMIT 20", (uid,))],
    }})


# ---------- Deudas (fiado) ----------
@app.route('/admin/api/deudas')
@login_requerido
@admin_requerido
def admin_deudas():
    c = db()
    estado = request.args.get('estado') or 'abiertas'
    cond = "d.estado IN ('pendiente', 'reportado')" if estado == 'abiertas' else "d.estado = ?"
    args = () if estado == 'abiertas' else (estado,)
    filas = c.execute(f"SELECT d.*, u.usuario, u.nombre, u.telefono FROM deudas d JOIN usuarios u ON u.id = d.usuario_id "
                      f"WHERE {cond} ORDER BY d.estado = 'reportado' DESC, d.vence LIMIT 300", args).fetchall()
    return jsonify({'ok': True, 'ahora': time.time(), 'pausado': bool(cfg('fiado_pausado', c)),
                    'deudas': [{**dict(f), 'seriales': json.loads(f['seriales']),
                                'ref_duplicada': referencia_duplicada(c, f['referencia'], excluir_deuda=f['id']),
                                'comprobante_url': url_for('ver_comprobante', nombre=f['comprobante']) if f['comprobante'] else None}
                               for f in filas]})


@app.route('/admin/api/deudas/<int:did>/<accion>', methods=['POST'])
@login_requerido
@admin_requerido
def admin_deuda_accion(did, accion):
    c = db()
    d = c.execute("SELECT * FROM deudas WHERE id = ?", (did,)).fetchone()
    if not d or d['estado'] not in ('pendiente', 'reportado'):
        return _resp('Esa deuda ya está cerrada')
    if accion == 'confirmar':
        a_tiempo = (d['reportado_en'] or time.time()) <= d['vence']
        c.execute("UPDATE deudas SET estado = 'pagada', pagada_en = ?, a_tiempo = ? WHERE id = ?", (ahora(), int(a_tiempo), did))
        if a_tiempo:
            sumar_puntos(c, d['usuario_id'], conf_rangos(c)['puntos']['carton'] * d['cartones'], 'carton',
                         f"Crédito KyD pagado a tiempo ({d['cartones']} cartón(es))", f'deuda:{did}')
        c.execute("UPDATE usuarios SET ultima_compra = ? WHERE id = ?", (ahora(), d['usuario_id']))
        msg = 'Deuda pagada' + (' a tiempo: se dieron los puntos' if a_tiempo else ' con atraso: sin puntos')
    elif accion == 'rechazar':
        c.execute("UPDATE deudas SET estado = 'pendiente', referencia = NULL, banco = NULL, reportado_en = NULL WHERE id = ?", (did,))
        msg = 'Pago de la deuda rechazado: vuelve a quedar pendiente'
    else:
        abort(404)
    c.commit()
    juego.aviso_venta()
    return _resp(None, msg)


# ---------- Premios por pagar ----------
@app.route('/admin/api/cobros')
@login_requerido
@admin_requerido
def admin_cobros():
    c = db()
    estado = request.args.get('estado') or 'pendientes'
    cond = "co.estado IN ('datos', 'por_pagar')" if estado == 'pendientes' else "co.estado = 'pagado'"
    filas = c.execute(f"SELECT co.*, u.usuario, u.nombre, u.telefono FROM cobros co JOIN usuarios u ON u.id = co.usuario_id "
                      f"WHERE {cond} ORDER BY co.id DESC LIMIT 300").fetchall()
    conf = conf_rangos(c)
    res = []
    for f in filas:
        u = c.execute("SELECT * FROM usuarios WHERE id = ?", (f['usuario_id'],)).fetchone()
        res.append({**dict(f), 'rango': rango_de(c, u, conf), 'premio_nombre': NOMBRES_PREMIO.get(f['premio'], f['premio']),
                    'cuenta': json.loads(f['cuenta']) if f['cuenta'] else None})
    # Prioridad: Platino primero, luego Oro, Plata y Bronce; dentro del rango, el más antiguo primero
    if estado == 'pendientes':
        res.sort(key=lambda x: (-RANGOS.index(x['rango']), x['id']))
    return jsonify({'ok': True, 'cobros': res})


@app.route('/admin/api/cobros/<int:cid>/pagar', methods=['POST'])
@login_requerido
@admin_requerido
def admin_cobro_pagar(cid):
    c = db()
    referencia = str((request.get_json(silent=True) or {}).get('referencia') or '').strip()[:30]
    if not referencia:
        return _resp('Escribe la referencia del pago que hiciste')
    n = c.execute("UPDATE cobros SET estado = 'pagado', referencia = ?, pagado_en = ?, pagado_por = ? WHERE id = ? AND estado != 'pagado'",
                  (referencia, ahora(), g.usuario['usuario'], cid)).rowcount
    c.commit()
    return _resp(None if n else 'Ese premio ya estaba pagado', 'Premio marcado como pagado')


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
            "SELECT c.serial, c.estado, c.categoria, u.usuario FROM cartones c LEFT JOIN usuarios u ON u.id = c.usuario_id "
            "WHERE lower(c.serial) LIKE ? OR c.usuario_id IN (SELECT id FROM usuarios WHERE usuario LIKE ? "
            "OR (? != '' AND replace(telefono, '+', '') LIKE ?)) ORDER BY c.serial LIMIT 300",
            (f'%{q}%', f'%{q}%', digitos, f'%{digitos[-7:] if len(digitos) >= 7 else digitos}%')).fetchall()
    else:
        usuarios = c.execute("SELECT id, nombre, usuario, telefono, creado FROM usuarios ORDER BY id DESC LIMIT 30").fetchall()
        cartones = c.execute("SELECT c.serial, c.estado, c.categoria, u.usuario FROM cartones c LEFT JOIN usuarios u "
                             "ON u.id = c.usuario_id WHERE c.estado != 'jugado' ORDER BY c.serial LIMIT 300").fetchall()
    estado = request.args.get('estado') or ''
    if estado in ('disponible', 'reservado', 'reportado', 'confirmado'):
        if q:
            cartones = [x for x in cartones if x['estado'] == estado]
        else:
            cartones = c.execute("SELECT c.serial, c.estado, c.categoria, u.usuario FROM cartones c LEFT JOIN usuarios u "
                                 "ON u.id = c.usuario_id WHERE c.estado = ? ORDER BY c.serial LIMIT 500", (estado,)).fetchall()
    res_u = []
    for u in usuarios:
        cs = c.execute("SELECT serial, estado, categoria FROM cartones WHERE usuario_id = ? AND estado != 'jugado' ORDER BY serial", (u['id'],)).fetchall()
        res_u.append({**dict(u), 'cartones': [dict(x) for x in cs]})
    return jsonify({'ok': True, 'usuarios': res_u, 'cartones': [dict(x) for x in cartones]})


@app.route('/admin/api/carton/<serial>')
@login_requerido
@admin_requerido
def admin_ver_carton(serial):
    c = db()
    f = c.execute("SELECT c.id, c.serial, c.estado, c.categoria, u.usuario, u.telefono FROM cartones c "
                  "LEFT JOIN usuarios u ON u.id = c.usuario_id WHERE c.serial = ?", (serial,)).fetchone()
    if not f:
        return jsonify({'ok': False}), 404
    cartas = cartas_de_cartones(c, [f['id']]).get(f['id'], [])
    return jsonify({'ok': True, 'serial': f['serial'], 'estado': f['estado'], 'categoria': f['categoria'], 'usuario': f['usuario'],
                    'telefono': f['telefono'], 'cartas': [x['numeros'] for x in cartas]})


@app.route('/admin/api/cartones/<accion>', methods=['POST'])
@login_requerido
@admin_requerido
def admin_cartones(accion):
    datos = request.get_json(silent=True) or {}
    c = db()
    if accion == 'generar':
        categoria = datos.get('categoria') if datos.get('categoria') in ('amarilla', 'azul') else 'amarilla'
        cantidad = max(1, min(2000, int(datos.get('cantidad') or 1)))
        por_carton = int(cfg('cartas_por_carton', c))
        generar_lote(c, categoria, cantidad)
        c.commit()
        juego.aviso_venta()
        return _resp(None, f'{cantidad} cartones {NOMBRE_CAT[categoria]}s generados ({por_carton} cartas cada uno)')

    if accion == 'renovar_azules':
        if juego.estado in ('jugando', 'pausa'):
            return _resp('No se pueden renovar las Azules en medio de un canto')
        renovar_azules(c, forzar=True)
        juego.aviso_venta()
        return _resp(None, 'Cartas Azules renovadas')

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
                crear_carton(c, serial, lista, 'amarilla')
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
            precio = float(cfg('precio_carton', c))
            n = sum(c.execute("UPDATE cartones SET estado = 'confirmado', usuario_id = ?, reservado_hasta = NULL, pagado = ? "
                              "WHERE serial = ? AND estado IN ('disponible', 'reservado')", (u['id'], precio, s)).rowcount
                    for s in seriales)
            msg = f'{n} cartón(es) asignados a @{alias} como pagados'
        else:
            n = sum(c.execute("UPDATE cartones SET estado = 'disponible', usuario_id = NULL, reservado_hasta = NULL, "
                              "pago_id = NULL, regalo = 0, fiado = 0, pagado = 0 WHERE serial = ?", (s,)).rowcount for s in seriales)
            msg = f'{n} cartón(es) liberados'
        c.commit()
        juego.aviso_venta()
        return _resp(None if n else 'Ningún cartón cambió (revisa seriales y estados)', msg)
    abort(404)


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
            opciones = [{'id': f'o{i}', 'texto': str(t).strip()[:60]} for i, t in enumerate(d.get('opciones') or []) if str(t).strip()][:6]
            if not pregunta or len(opciones) < 2:
                return _resp('Escribe la pregunta y al menos 2 opciones (máximo 6)')
            mostrar_votos = 1 if d.get('mostrar_votos') else 0
            c.execute("INSERT INTO encuestas (pregunta, opciones, creada, mostrar_votos) VALUES (?,?,?,?)",
                      (pregunta, json.dumps(opciones, ensure_ascii=False), ahora(), mostrar_votos))
            c.commit()
            juego.aviso_venta()
            return _resp(None, 'Encuesta publicada')
        if accion == 'cerrar':
            eid = d.get('id')
            if eid:
                c.execute("UPDATE encuestas SET activa = 0, cerrada = ? WHERE id = ?", (ahora(), int(eid)))
            else:
                c.execute("UPDATE encuestas SET activa = 0, cerrada = ? WHERE activa = 1", (ahora(),))
            c.commit()
            juego.aviso_venta()
            return _resp(None, 'Encuesta cerrada')
        if accion == 'toggle_votos':
            eid = int(d.get('id') or 0)
            row = c.execute("SELECT mostrar_votos FROM encuestas WHERE id = ?", (eid,)).fetchone()
            if not row:
                return _resp('Encuesta no encontrada')
            nuevo = 0 if row['mostrar_votos'] else 1
            c.execute("UPDATE encuestas SET mostrar_votos = ? WHERE id = ?", (nuevo, eid))
            c.commit()
            juego.aviso_venta()
            return _resp(None, 'Cantidad de votos visible para clientes' if nuevo else 'Cantidad de votos oculta (solo se ve %)')
        abort(404)
    filas = c.execute("SELECT * FROM encuestas ORDER BY activa DESC, id DESC LIMIT 12").fetchall()
    lista = [_formatear_encuesta(c, e, con_resultados=True) for e in filas]
    return jsonify({'ok': True, 'encuestas': lista, 'encuesta': lista[0] if lista else None})


@app.route('/admin/api/caja')
@login_requerido
@admin_requerido
def admin_caja():
    c = db()
    filas = c.execute("SELECT id, estado, creada, finalizada, recaudado FROM partidas ORDER BY id DESC LIMIT 15").fetchall()
    cantos = []
    for f in filas:
        pid = f['id']
        stats = c.execute("SELECT COUNT(*) AS tot, SUM(CASE WHEN regalo=1 THEN 1 ELSE 0 END) AS reg, "
                          "SUM(CASE WHEN fiado=1 THEN 1 ELSE 0 END) AS fia FROM partida_cartones WHERE partida_id = ?", (pid,)).fetchone()
        tot = stats['tot'] or 0
        reg = stats['reg'] or 0
        fia = stats['fia'] or 0
        pag = max(0, tot - reg - fia)
        recaudado = float(f['recaudado'] or 0)
        premios = float(c.execute("SELECT COALESCE(SUM(monto), 0) FROM ganadores WHERE partida_id = ?", (pid,)).fetchone()[0])
        cantos.append({
            'id': pid, 'estado': f['estado'], 'fecha': (f['finalizada'] or f['creada'] or '')[:16],
            'vendidos': tot, 'pagados': pag, 'fiados': fia, 'regalos': reg,
            'recaudado': round(recaudado, 2), 'premios': round(premios, 2), 'ganancia': round(recaudado - premios, 2),
        })
    return jsonify({'ok': True, 'cantos': cantos})


@app.route('/admin/api/backups', methods=['GET', 'POST'])
@login_requerido
@admin_requerido
def admin_backups():
    if request.method == 'POST':
        nombre, err = crear_backup('manual')
        return _resp(err, f'Respaldo creado: {nombre}' if nombre else 'Error')
    os.makedirs(BACKUPS_DIR, exist_ok=True)
    lista = []
    for f in sorted(os.listdir(BACKUPS_DIR), reverse=True):
        if not f.endswith('.db'):
            continue
        ruta = os.path.join(BACKUPS_DIR, f)
        st = os.stat(ruta)
        lista.append({'nombre': f, 'kb': round(st.st_size / 1024),
                      'fecha': datetime.fromtimestamp(st.st_mtime, VET).strftime('%Y-%m-%d %H:%M')})
    return jsonify({'ok': True, 'backups': lista})


@app.route('/admin/api/backups/<path:nombre>')
@login_requerido
@admin_requerido
def admin_backup_descargar(nombre):
    nombre = os.path.basename(nombre)
    if not nombre.endswith('.db'):
        abort(404)
    return send_from_directory(BACKUPS_DIR, nombre, as_attachment=True)


@app.route('/admin/api/codigos')
@login_requerido
@admin_requerido
def admin_codigos():
    filas = db().execute(
        "SELECT cc.id, cc.codigo, cc.creado, cc.vence, u.usuario, u.nombre, u.telefono "
        "FROM codigos_clave cc JOIN usuarios u ON u.id = cc.usuario_id "
        "WHERE cc.usado = 0 AND cc.vence >= ? ORDER BY cc.id DESC LIMIT 20", (time.time(),)).fetchall()
    return jsonify({'ok': True, 'codigos': [dict(f) for f in filas]})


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

from flash_mode import registrar_flash
flash_juego = registrar_flash(app, conectar, cfg, guardar_cfg, ahora, crear_backup,
                              login_requerido, admin_requerido, guardar_comprobante, referencia_duplicada)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)), debug=False, threaded=True)
