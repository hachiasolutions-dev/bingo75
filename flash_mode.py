"""Modo de juego Bingo Flash KyD (15 líneas L1-L15 y Letras B-I-N-G-O).

Soporta:
- Cola automática de rondas: al ocuparse las 15 líneas de la última ronda abierta
  (apartadas, en revisión o confirmadas), se habilita automáticamente la siguiente ronda.
- Compra/apartado de líneas por ronda con Pago Móvil y comprobante opcional.
- Inicio automático del canto al confirmarse las 15/15 líneas (configurable).
- Webhook opcional (n8n / Evolution API) para publicar bolas, a pique y ganadores en WhatsApp.
"""
import json
import os
import re
import secrets
import threading
import time
import urllib.request
from flask import jsonify, render_template, request, Response, g, url_for

LETRAS_MAP = ['B', 'I', 'N', 'G', 'O']
LINEAS_FLASH = {str(i): [i, i + 15, i + 30, i + 45, i + 60] for i in range(1, 16)}

FLASH_CONFIG_DEFECTO = {
    'max_ganadores': 3,
    'jugar_letras': False,
    'intervalo': 7,
    'precio_linea': 500,
    'reserva_minutos': 15,
    'auto_iniciar_lleno': True,
    'whatsapp_url': '',
    'webhook_url': '',
    'premios': {'p1': 3000, 'p2': 1500, 'p3': 800, 'letra': 2000},
    'proximo_texto': '',
    'duenos': {str(i): '' for i in range(1, 16)},
}

FLASH_ESQUEMA = """
CREATE TABLE IF NOT EXISTS flash_pagos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER NOT NULL,
    lineas TEXT NOT NULL,
    monto REAL NOT NULL,
    banco TEXT,
    referencia TEXT NOT NULL,
    telefono_pago TEXT,
    comprobante TEXT,
    estado TEXT NOT NULL DEFAULT 'reportado',
    motivo TEXT,
    creado TEXT NOT NULL,
    revisado TEXT,
    revisado_por TEXT,
    ronda_num INTEGER NOT NULL DEFAULT 1
);
"""


def _letra_de(n):
    return LETRAS_MAP[(n - 1) // 15]


def _linea_vacia():
    return {'estado': 'disponible', 'usuario_id': None, 'usuario': '', 'vence': None, 'pago_id': None}


def _crear_ronda_dict(num):
    return {
        'num': num,
        'estado': 'venta',   # venta | jugando | pausa | terminada
        'lineas': {str(i): _linea_vacia() for i in range(1, 16)},
        'cantados': [],
        'ganadores': [],
        'tension': [],
        'creada': None,
    }


class FlashJuego:
    def __init__(self, conectar_fn, cfg_fn, guardar_cfg_fn, ahora_fn, backup_fn):
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.conectar = conectar_fn
        self.cfg_fn = cfg_fn
        self.guardar_cfg_fn = guardar_cfg_fn
        self.ahora = ahora_fn
        self.backup_fn = backup_fn
        self.version = 0
        self.ev_id = 0
        self.eventos = []
        self.hilo_id = 0
        self.auto = False
        self.en_vivo = False
        self.proxima = None
        self.config = json.loads(json.dumps(FLASH_CONFIG_DEFECTO))
        self.historial = []
        self.next_ronda = 1
        self.rondas = []          # lista ordenada de rondas activas (jugando o en venta)
        self.ronda_activa_num = 1 # ronda que se canta actualmente o siguiente en turno

    def cargar_config(self):
        c = self.conectar()
        try:
            c.executescript(FLASH_ESQUEMA)
            cols = {r['name'] for r in c.execute("PRAGMA table_info(flash_pagos)")}
            if 'ronda_num' not in cols:
                c.execute("ALTER TABLE flash_pagos ADD COLUMN ronda_num INTEGER NOT NULL DEFAULT 1")
            c.commit()
            guard = self.cfg_fn('flash_config', c)
            if isinstance(guard, dict):
                base = json.loads(json.dumps(FLASH_CONFIG_DEFECTO))
                for k, v in guard.items():
                    if isinstance(v, dict) and isinstance(base.get(k), dict):
                        base[k].update(v)
                    else:
                        base[k] = v
                self.config = base
            hist = self.cfg_fn('flash_historial', c)
            if isinstance(hist, list):
                self.historial = hist[-50:]
            self.next_ronda = (max((h.get('num', 0) for h in self.historial), default=0)) + 1
            r0 = _crear_ronda_dict(self.next_ronda)
            r0['creada'] = self.ahora()
            self.next_ronda += 1
            # Restaurar dueños manuales si había en ronda actual
            for k, d in self.config.get('duenos', {}).items():
                if d and k in r0['lineas']:
                    r0['lineas'][k] = {'estado': 'confirmado', 'usuario_id': None, 'usuario': d, 'vence': None, 'pago_id': None}
            self.rondas = [r0]
            self.ronda_activa_num = r0['num']
            self._asegurar_cola()
        finally:
            c.close()

    def _ronda(self, num=None):
        if num is None:
            num = self.ronda_activa_num
        for r in self.rondas:
            if r['num'] == num:
                return r
        return self.rondas[0] if self.rondas else None

    def _libres_en(self, r):
        return sum(1 for st in r['lineas'].values() if st['estado'] == 'disponible')

    def _confirmadas_en(self, r):
        return sum(1 for st in r['lineas'].values() if st['estado'] == 'confirmado')

    def _asegurar_cola(self):
        """Siempre mantiene disponible una siguiente ronda en cuanto la última ya no tiene líneas libres."""
        if not self.rondas:
            r = _crear_ronda_dict(self.next_ronda)
            r['creada'] = self.ahora()
            self.next_ronda += 1
            self.rondas.append(r)
            self.ronda_activa_num = r['num']
        # Si la última ronda ya no tiene líneas disponibles (todas ocupadas/reservadas/vendidas) o ya está jugando, abrir otra
        ultima = self.rondas[-1]
        if (self._libres_en(ultima) == 0 or ultima['estado'] != 'venta') and len(self.rondas) < 12:
            nueva = _crear_ronda_dict(self.next_ronda)
            nueva['creada'] = self.ahora()
            self.next_ronda += 1
            self.rondas.append(nueva)

    def _webhook(self, evento, datos):
        url = (self.config.get('webhook_url') or os.environ.get('FLASH_WEBHOOK_URL') or '').strip()
        if not url:
            return
        payload = json.dumps({'modo': 'bingo_flash', 'evento': evento, 'fecha': self.ahora(), **datos}, ensure_ascii=False).encode()
        def _enviar():
            try:
                req = urllib.request.Request(url, payload, {'Content-Type': 'application/json'})
                urllib.request.urlopen(req, timeout=5)
            except Exception:
                pass
        threading.Thread(target=_enviar, daemon=True).start()

    def _emitir(self, tipo, **datos):
        self.ev_id += 1
        self.eventos.append({'id': self.ev_id, 'tipo': tipo, 'ronda': self.ronda_activa_num, **datos})
        self.eventos = self.eventos[-30:]
        self.version += 1
        self.cond.notify_all()

    def liberar_vencidas(self):
        with self.lock:
            ahora_ts = time.time()
            cambio = False
            for r in self.rondas:
                for k, st in r['lineas'].items():
                    if st['estado'] == 'reservado' and st['vence'] and st['vence'] < ahora_ts:
                        r['lineas'][k] = _linea_vacia()
                        cambio = True
            if cambio:
                self._emitir('venta')

    def reservar_linea(self, uid, usuario, num_linea, ronda_num=None):
        with self.lock:
            self.liberar_vencidas()
            r = self._ronda(int(ronda_num)) if ronda_num else self._ronda()
            if not r:
                return 'Ronda no encontrada'
            if r['estado'] != 'venta':
                return f"La Ronda #{r['num']} ya empezó. Selecciona la próxima ronda para apartar."
            k = str(num_linea)
            if k not in r['lineas']:
                return 'Línea no válida'
            st = r['lineas'][k]
            if st['estado'] != 'disponible':
                if st['usuario_id'] == uid:
                    return None
                return f"La Línea L{k} de la Ronda #{r['num']} ya está {st['estado']}."
            mins = max(5, int(self.config.get('reserva_minutos') or 15))
            hasta = time.time() + mins * 60
            r['lineas'][k] = {'estado': 'reservado', 'usuario_id': uid, 'usuario': usuario, 'vence': hasta, 'pago_id': None}
            for x in r['lineas'].values():
                if x['estado'] == 'reservado' and x['usuario_id'] == uid:
                    x['vence'] = hasta
            self._asegurar_cola()
            self._emitir('venta')
            return None

    def soltar_linea(self, uid, num_linea, ronda_num=None):
        with self.lock:
            r = self._ronda(int(ronda_num)) if ronda_num else self._ronda()
            if not r:
                return
            k = str(num_linea)
            st = r['lineas'].get(k)
            if st and st['estado'] == 'reservado' and st['usuario_id'] == uid:
                r['lineas'][k] = _linea_vacia()
                self._emitir('venta')

    def _chequear_auto_inicio(self, ronda_num):
        """Si la ronda completó 15/15 confirmadas y auto_iniciar_lleno está activo, arranca sola si no hay otra en vivo."""
        if not self.config.get('auto_iniciar_lleno', True):
            return
        r = self._ronda(ronda_num)
        if not r or r['estado'] != 'venta':
            return
        if self._confirmadas_en(r) < 15:
            return
        if self.en_vivo:
            return   # esperará a que termine la ronda actual en vivo
        self.ronda_activa_num = r['num']
        self.iniciar_auto(delay=5)
        self._emitir('auto_lleno', ronda_num=r['num'])
        self._webhook('inicio', {'ronda': r['num'], 'motivo': '15/15 líneas confirmadas'})

    def actualizar_config(self, nuevos):
        with self.lock:
            if 'max_ganadores' in nuevos:
                self.config['max_ganadores'] = max(1, min(3, int(nuevos['max_ganadores'] or 3)))
            if 'jugar_letras' in nuevos:
                self.config['jugar_letras'] = bool(nuevos['jugar_letras'])
            if 'intervalo' in nuevos:
                self.config['intervalo'] = max(3, min(60, int(nuevos['intervalo'] or 7)))
            if 'precio_linea' in nuevos:
                self.config['precio_linea'] = max(0, float(nuevos['precio_linea'] or 0))
            if 'auto_iniciar_lleno' in nuevos:
                self.config['auto_iniciar_lleno'] = bool(nuevos['auto_iniciar_lleno'])
            if 'whatsapp_url' in nuevos:
                self.config['whatsapp_url'] = str(nuevos['whatsapp_url'] or '').strip()[:200]
            if 'webhook_url' in nuevos:
                self.config['webhook_url'] = str(nuevos['webhook_url'] or '').strip()[:250]
            if 'proximo_texto' in nuevos:
                self.config['proximo_texto'] = str(nuevos['proximo_texto'] or '').strip()[:80]
            if isinstance(nuevos.get('premios'), dict):
                for k in ('p1', 'p2', 'p3', 'letra'):
                    if k in nuevos['premios']:
                        self.config['premios'][k] = max(0, float(nuevos['premios'][k] or 0))
            if isinstance(nuevos.get('duenos'), dict):
                r_obj = self._ronda(int(nuevos.get('ronda_num'))) if nuevos.get('ronda_num') else self._ronda()
                if r_obj:
                    for i in range(1, 16):
                        k = str(i)
                        if k in nuevos['duenos']:
                            val = str(nuevos['duenos'][k] or '').strip()[:24]
                            if r_obj['num'] == self.ronda_activa_num:
                                self.config['duenos'][k] = val
                            if val:
                                r_obj['lineas'][k] = {'estado': 'confirmado', 'usuario_id': None, 'usuario': val, 'vence': None, 'pago_id': None}
                            elif r_obj['lineas'][k]['estado'] == 'confirmado' and not r_obj['lineas'][k]['pago_id']:
                                r_obj['lineas'][k] = _linea_vacia()
                    self._asegurar_cola()
                    self._chequear_auto_inicio(r_obj['num'])
            c = self.conectar()
            try:
                self.guardar_cfg_fn(c, 'flash_config', self.config)
                c.commit()
            finally:
                c.close()
            self._emitir('config')

    def cantar(self, numero=None):
        with self.lock:
            r = self._ronda()
            if not r:
                return 'No hay ronda activa'
            restantes = [n for n in range(1, 76) if n not in r['cantados']]
            if not restantes:
                self.auto = False
                self.proxima = None
                return 'Ya salieron las 75 bolas'
            if numero is not None:
                if not 1 <= numero <= 75:
                    return 'Número fuera de rango (1-75)'
                if numero in r['cantados']:
                    return f'El {numero} ya salió'
                n = numero
            else:
                n = secrets.choice(restantes)

            self.en_vivo = True
            r['estado'] = 'jugando'
            self._asegurar_cola()
            r['cantados'].append(n)
            self._emitir('bola', numero=n)
            self._webhook('bola', {'ronda': r['num'], 'numero': n, 'etiqueta': f'{_letra_de(n)}-{n}', 'total_bolas': len(r['cantados'])})

            if self.config.get('jugar_letras'):
                for idx, letra in enumerate(LETRAS_MAP):
                    col = list(range(idx * 15 + 1, (idx + 1) * 15 + 1))
                    faltan = [x for x in col if x not in r['cantados']]
                    id_g = f'LETRA_{letra}'
                    id_t = f'T_LETRA_{letra}'
                    if len(faltan) == 0 and not any(g['id'] == id_g for g in r['ganadores']):
                        g_win = {'id': id_g, 'type': 'letra', 'letra': letra, 'label': f'¡Letra {letra}!',
                                 'audio_win': f'ganador_{letra}', 'monto': self.config['premios'].get('letra', 0)}
                        r['ganadores'].append(g_win)
                        self._emitir('ganador', ganador=g_win)
                        self._webhook('ganador', {'ronda': r['num'], 'ganador': g_win})
                    elif len(faltan) == 1 and id_t not in r['tension']:
                        r['tension'].append(id_t)
                        self._emitir('tension', clave=id_t, texto=f'¡Letra {letra} a pique!', audio=f'esperando_{letra}')
                        self._webhook('apique', {'ronda': r['num'], 'texto': f'¡Letra {letra} a pique!', 'falta': f'{_letra_de(faltan[0])}-{faltan[0]}'})

            max_g = int(self.config.get('max_ganadores') or 3)
            lineas_ganadas = [x for x in r['ganadores'] if x['type'] == 'linea']
            for id_l, nums in LINEAS_FLASH.items():
                faltan = [x for x in nums if x not in r['cantados']]
                id_t = f'T_LINEA_{id_l}'
                if len(faltan) == 0 and not any(x['id'] == id_l for x in r['ganadores']):
                    if len(lineas_ganadas) < max_g:
                        pos = len(lineas_ganadas) + 1
                        dueno = r['lineas'][id_l]['usuario'] or ''
                        monto = self.config['premios'].get(f'p{pos}', 0)
                        g_win = {'id': id_l, 'type': 'linea', 'pos': pos, 'num_linea': id_l, 'dueno': dueno,
                                 'label': f'{pos}º Lugar · Línea {id_l}' + (f' (@{dueno})' if dueno else ''),
                                 'audio_win': f'linea_{id_l}', 'monto': monto}
                        r['ganadores'].append(g_win)
                        lineas_ganadas.append(g_win)
                        self._emitir('ganador', ganador=g_win)
                        self._webhook('ganador', {'ronda': r['num'], 'ganador': g_win})
                elif len(faltan) == 1 and id_t not in r['tension'] and len(lineas_ganadas) < max_g:
                    r['tension'].append(id_t)
                    dueno = r['lineas'][id_l]['usuario'] or ''
                    txt = f'¡Línea {id_l}' + (f' (@{dueno})' if dueno else '') + ' a pique!'
                    self._emitir('tension', clave=id_t, texto=txt, audio=f'apique_linea_{id_l}')
                    self._webhook('apique', {'ronda': r['num'], 'texto': txt, 'linea': id_l, 'dueno': dueno, 'falta': f'{_letra_de(faltan[0])}-{faltan[0]}'})

            # Si se completaron los premios de línea (y no hay letras pendientes), cerrar esta ronda tras 12s y pasar a la siguiente
            if len(lineas_ganadas) >= max_g and not self.config.get('jugar_letras'):
                self.auto = False
                self.proxima = None
                if self.config.get('auto_iniciar_lleno', True):
                    rnum = r['num']
                    def _auto_cerrar():
                        with self.lock:
                            cur = self._ronda(rnum)
                            if cur and cur['num'] == self.ronda_activa_num and len([x for x in cur['ganadores'] if x['type'] == 'linea']) >= max_g:
                                self.finalizar(guardar=True)
                    t = threading.Timer(12.0, _auto_cerrar)
                    t.daemon = True
                    t.start()
            elif self.auto:
                self.proxima = time.time() + int(self.config.get('intervalo') or 7)
            return None

    def _bucle(self, hid):
        while True:
            with self.lock:
                if self.hilo_id != hid or not self.auto:
                    return
                if self.proxima and time.time() >= self.proxima:
                    err = self.cantar()
                    if err:
                        self.auto = False
                        self.proxima = None
                        return
            time.sleep(0.25)

    def iniciar_auto(self, delay=2):
        with self.lock:
            r = self._ronda()
            if not r:
                return
            self.en_vivo = True
            r['estado'] = 'jugando'
            self.auto = True
            self.proxima = time.time() + delay
            self.hilo_id += 1
            hid = self.hilo_id
            self._asegurar_cola()
            threading.Thread(target=self._bucle, args=(hid,), daemon=True).start()
            self._emitir('auto', activo=True)

    def pausar_auto(self):
        with self.lock:
            self.auto = False
            self.proxima = None
            self.hilo_id += 1
            self._emitir('auto', activo=False)

    def toggle_live(self):
        with self.lock:
            self.en_vivo = not self.en_vivo
            r = self._ronda()
            if not self.en_vivo:
                self.auto = False
                self.proxima = None
                self.hilo_id += 1
                if r and not r['cantados']:
                    r['estado'] = 'venta'
            elif r:
                r['estado'] = 'jugando'
                self._asegurar_cola()
            self._emitir('live', en_vivo=self.en_vivo)

    def finalizar(self, guardar=True):
        with self.lock:
            self.auto = False
            self.proxima = None
            self.hilo_id += 1
            r = self._ronda()
            if r and guardar and (r['ganadores'] or r['cantados']):
                resumen = {
                    'num': r['num'],
                    'fecha': self.ahora()[:16],
                    'bolas': len(r['cantados']),
                    'ganadores': [x['label'] for x in r['ganadores']],
                }
                self.historial.append(resumen)
                self.historial = self.historial[-50:]
                c = self.conectar()
                try:
                    self.guardar_cfg_fn(c, 'flash_historial', self.historial)
                    c.commit()
                finally:
                    c.close()
                self._webhook('fin', resumen)
                threading.Thread(target=self.backup_fn, args=(f"flash_{r['num']}",), daemon=True).start()
            self.en_vivo = False
            if r:
                if guardar:
                    # Avanzar a la siguiente ronda en la cola
                    self.rondas = [x for x in self.rondas if x['num'] != r['num']]
                    self._asegurar_cola()
                    self.ronda_activa_num = self.rondas[0]['num']
                    self._chequear_auto_inicio(self.ronda_activa_num)
                else:
                    # Reiniciar solo el tablero/venta de esta ronda
                    r['cantados'] = []
                    r['ganadores'] = []
                    r['tension'] = []
                    r['estado'] = 'venta'
                    r['lineas'] = {str(i): _linea_vacia() for i in range(1, 16)}
            self._emitir('reset')

    def snapshot(self, uid=None):
        with self.lock:
            self.liberar_vencidas()
            self._asegurar_cola()
            ahora_ts = time.time()
            c = self.conectar()
            try:
                pms = self.cfg_fn('pago_movil', c) or []
                pm = next((m for m in pms if m.get('activo')), None)
            finally:
                c.close()

            rondas_pub = []
            for r in self.rondas:
                venta = {}
                mi_sel = []
                for k, st in r['lineas'].items():
                    mio = uid is not None and st['usuario_id'] == uid
                    vence_en = max(0, round(st['vence'] - ahora_ts)) if st['vence'] else None
                    venta[k] = {'estado': st['estado'], 'dueno': st['usuario'], 'mio': mio, 'vence_en': vence_en}
                    if mio and st['estado'] == 'reservado':
                        mi_sel.append({'linea': k, 'vence_en': vence_en})
                rondas_pub.append({
                    'num': r['num'],
                    'estado': r['estado'],
                    'activa': r['num'] == self.ronda_activa_num,
                    'libres': self._libres_en(r),
                    'confirmadas': self._confirmadas_en(r),
                    'venta': venta,
                    'mi_seleccion': mi_sel,
                    'total_sel': round(len(mi_sel) * float(self.config.get('precio_linea') or 0), 2),
                    'cantados': list(r['cantados']),
                    'ganadores': list(r['ganadores']),
                    'tension': list(r['tension']),
                })

            act = next((x for x in rondas_pub if x['num'] == self.ronda_activa_num), rondas_pub[0])
            return {
                'lineas': LINEAS_FLASH,
                'ronda_activa': self.ronda_activa_num,
                'rondas': rondas_pub,
                # Campos de compatibilidad con la ronda activa
                'venta': act['venta'],
                'mi_seleccion': act['mi_seleccion'],
                'total_sel': act['total_sel'],
                'cantados': act['cantados'],
                'ganadores': act['ganadores'],
                'tension': act['tension'],
                'pago_movil': pm,
                'en_vivo': self.en_vivo,
                'auto': self.auto,
                'proxima_en': round(max(0.0, self.proxima - time.time()), 1) if self.proxima and self.auto else None,
                'config': self.config,
                'historial': list(reversed(self.historial)),
                'eventos': list(self.eventos),
                'version': self.version,
            }


def registrar_flash(app, conectar_fn, cfg_fn, guardar_cfg_fn, ahora_fn, backup_fn,
                    login_req, admin_req, guardar_comp_fn, ref_dup_fn):
    fj = FlashJuego(conectar_fn, cfg_fn, guardar_cfg_fn, ahora_fn, backup_fn)
    fj.cargar_config()

    @app.route('/flash')
    def flash_sala():
        return render_template('flash.html', lineas=LINEAS_FLASH)

    @app.route('/api/flash/estado')
    def api_flash_estado():
        uid = g.usuario['id'] if g.get('usuario') else None
        return jsonify({'ok': True, **fj.snapshot(uid)})

    @app.route('/flash/stream')
    def flash_stream():
        uid = g.usuario['id'] if g.get('usuario') else None
        def gen():
            ver = -1
            while True:
                with fj.lock:
                    if fj.version == ver:
                        fj.cond.wait(timeout=20)
                    ver = fj.version
                    data = json.dumps(fj.snapshot(uid), ensure_ascii=False)
                yield f"data: {data}\n\n"
        return Response(gen(), mimetype='text/event-stream',
                        headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

    @app.route('/api/flash/reservar', methods=['POST'])
    @login_req
    def api_flash_reservar():
        d = request.get_json(silent=True) or {}
        err = fj.reservar_linea(g.usuario['id'], g.usuario['usuario'], d.get('linea'), d.get('ronda'))
        if err:
            return jsonify({'ok': False, 'mensaje': err})
        return jsonify({'ok': True, 'mensaje': f"Línea L{d.get('linea')} apartada"})

    @app.route('/api/flash/soltar', methods=['POST'])
    @login_req
    def api_flash_soltar():
        d = request.get_json(silent=True) or {}
        fj.soltar_linea(g.usuario['id'], d.get('linea'), d.get('ronda'))
        return jsonify({'ok': True})

    @app.route('/api/flash/pagar', methods=['POST'])
    @login_req
    def api_flash_pagar():
        datos = request.get_json(silent=True) if request.is_json else request.form.to_dict()
        datos = datos or {}
        uid = g.usuario['id']
        with fj.lock:
            fj.liberar_vencidas()
            ronda_num = int(datos.get('ronda') or fj.ronda_activa_num)
            r = fj._ronda(ronda_num)
            if not r:
                return jsonify({'ok': False, 'mensaje': 'Ronda no encontrada.'})
            mias = [k for k, st in r['lineas'].items() if st['estado'] == 'reservado' and st['usuario_id'] == uid]
            if not mias:
                return jsonify({'ok': False, 'mensaje': 'No tienes líneas apartadas en esta ronda o tu reserva venció.'})
            comprobante = None
            if 'comprobante' in request.files and request.files['comprobante'].filename:
                comprobante, err_c = guardar_comp_fn(request.files['comprobante'])
                if err_c:
                    return jsonify({'ok': False, 'mensaje': err_c})
            referencia = re.sub(r'\D', '', str(datos.get('referencia') or ''))
            banco = str(datos.get('banco') or '').strip()[:60]
            tel_pago = re.sub(r'[^\d+]', '', str(datos.get('telefono_pago') or ''))[:20]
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
            monto = round(len(mias) * float(fj.config.get('precio_linea') or 0), 2)
            c = conectar_fn()
            try:
                cur = c.execute(
                    "INSERT INTO flash_pagos (usuario_id, lineas, monto, banco, referencia, telefono_pago, comprobante, creado, ronda_num) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (uid, json.dumps(mias), monto, banco, referencia, tel_pago, comprobante, ahora_fn(), r['num']))
                pid = cur.lastrowid
                c.commit()
            finally:
                c.close()
            for k in mias:
                r['lineas'][k] = {'estado': 'reportado', 'usuario_id': uid, 'usuario': g.usuario['usuario'], 'vence': None, 'pago_id': pid}
            fj._asegurar_cola()
            fj._emitir('venta')
        return jsonify({'ok': True, 'mensaje': f"Pago reportado para Ronda #{r['num']} ({', '.join('L'+x for x in mias)}). Esperando confirmación."})

    @app.route('/admin/api/flash/pagos')
    @login_req
    @admin_req
    def admin_flash_pagos():
        estado = request.args.get('estado', 'reportado')
        c = conectar_fn()
        try:
            filas = c.execute(
                "SELECT p.*, u.usuario, u.nombre, u.telefono FROM flash_pagos p JOIN usuarios u ON u.id = p.usuario_id "
                "WHERE p.estado = ? ORDER BY p.id DESC LIMIT 100", (estado,)).fetchall()
            res = []
            for f in filas:
                res.append({
                    **dict(f), 'lineas': json.loads(f['lineas']),
                    'ref_duplicada': ref_dup_fn(c, f['referencia']),
                    'comprobante_url': url_for('ver_comprobante', nombre=f['comprobante']) if f['comprobante'] else None,
                })
        finally:
            c.close()
        return jsonify({'ok': True, 'pagos': res})

    @app.route('/admin/api/flash/pagos/<int:pid>/<accion>', methods=['POST'])
    @login_req
    @admin_req
    def admin_flash_pago_accion(pid, accion):
        c = conectar_fn()
        try:
            p = c.execute("SELECT p.*, u.usuario FROM flash_pagos p JOIN usuarios u ON u.id = p.usuario_id WHERE p.id = ?", (pid,)).fetchone()
            if not p or p['estado'] != 'reportado':
                return jsonify({'ok': False, 'mensaje': 'Ese pago ya fue revisado'})
            lineas = json.loads(p['lineas'])
            rnum = p['ronda_num'] if 'ronda_num' in p.keys() else fj.ronda_activa_num
            quien = g.usuario['usuario']
            if accion == 'confirmar':
                c.execute("UPDATE flash_pagos SET estado = 'confirmado', revisado = ?, revisado_por = ? WHERE id = ?", (ahora_fn(), quien, pid))
                c.commit()
                auto_arranco = False
                with fj.lock:
                    r = fj._ronda(rnum)
                    if r:
                        for k in lineas:
                            if k in r['lineas']:
                                r['lineas'][k] = {'estado': 'confirmado', 'usuario_id': p['usuario_id'], 'usuario': p['usuario'], 'vence': None, 'pago_id': pid}
                                if r['num'] == fj.ronda_activa_num:
                                    fj.config['duenos'][k] = p['usuario']
                        fj._asegurar_cola()
                        antes_vivo = fj.en_vivo
                        fj._chequear_auto_inicio(r['num'])
                        auto_arranco = (not antes_vivo) and fj.en_vivo
                    guardar_cfg_fn(c, 'flash_config', fj.config)
                    c.commit()
                    fj._emitir('venta')
                extra = ' · ¡15/15 confirmadas: el canto inicia automático!' if auto_arranco else ''
                return jsonify({'ok': True, 'mensaje': f"Confirmado Ronda #{rnum}: {', '.join('L'+x for x in lineas)} para @{p['usuario']}{extra}"})
            elif accion == 'rechazar':
                motivo = str((request.get_json(silent=True) or {}).get('motivo') or 'Pago no encontrado')[:120]
                c.execute("UPDATE flash_pagos SET estado = 'rechazado', motivo = ?, revisado = ?, revisado_por = ? WHERE id = ?",
                          (motivo, ahora_fn(), quien, pid))
                c.commit()
                with fj.lock:
                    r = fj._ronda(rnum)
                    if r:
                        for k in lineas:
                            if k in r['lineas'] and r['lineas'][k].get('pago_id') == pid:
                                r['lineas'][k] = _linea_vacia()
                    fj._emitir('venta')
                return jsonify({'ok': True, 'mensaje': f'Pago rechazado y líneas liberadas en Ronda #{rnum}'})
            return jsonify({'ok': False, 'mensaje': 'Acción inválida'}), 404
        finally:
            c.close()

    @app.route('/admin/api/flash/config', methods=['POST'])
    @login_req
    @admin_req
    def admin_flash_config():
        fj.actualizar_config(request.get_json(silent=True) or {})
        return jsonify({'ok': True, 'mensaje': 'Configuración de Bingo Flash guardada', 'estado': fj.snapshot()})

    @app.route('/admin/api/flash/<accion>', methods=['POST'])
    @login_req
    @admin_req
    def admin_flash_accion(accion):
        d = request.get_json(silent=True) or {}
        if accion == 'cantar':
            n = d.get('numero')
            err = fj.cantar(int(n) if n is not None and str(n).isdigit() else None)
            return jsonify({'ok': not err, 'mensaje': err or 'Bola cantada'})
        if accion == 'iniciar':
            fj.iniciar_auto()
            return jsonify({'ok': True, 'mensaje': 'Canto automático iniciado'})
        if accion == 'pausar':
            fj.pausar_auto()
            return jsonify({'ok': True, 'mensaje': 'Canto pausado'})
        if accion == 'toggle_live':
            fj.toggle_live()
            return jsonify({'ok': True, 'mensaje': 'En vivo activado' if fj.en_vivo else 'En vivo apagado'})
        if accion == 'finalizar':
            fj.finalizar(guardar=True)
            return jsonify({'ok': True, 'mensaje': 'Ronda guardada en el historial y avance a la siguiente ronda'})
        if accion == 'reiniciar':
            fj.finalizar(guardar=False)
            return jsonify({'ok': True, 'mensaje': 'Tablero de la ronda reiniciado'})
        return jsonify({'ok': False, 'mensaje': 'Acción no válida'}), 404

    return fj
