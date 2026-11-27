"""Simulación de un canto con jugadores automáticos (solo para pruebas locales).

Uso:  python simular.py [segundos_entre_bolas] [figura]
- Entra como admin, crea un canto nuevo y lo inicia.
- jugador1..3 cantan BINGO solos (con 1-3 s de "reacción") cuando su cartón gana.
- Los cartones del admin quedan para que una persona pulse ¡BINGO! en la sala.
Usa las credenciales de demo_credenciales.txt (creadas con crear_demo.py).
"""
import http.cookiejar
import json
import os
import random
import re
import sys
import time
import urllib.parse
import urllib.request

BASE_URL = os.environ.get('BINGO_URL', 'http://127.0.0.1:5075')  # 127.0.0.1: en Windows "localhost" tarda ~2 s
CARPETA = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, CARPETA)
from app import evaluar, FIGURAS  # noqa: E402  (solo reglas, no arranca el servidor)


class Cliente:
    def __init__(self, alias, password):
        self.alias = alias
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        tok = self._csrf('/login')
        datos = urllib.parse.urlencode({'usuario': alias, 'password': password, 'csrf': tok}).encode()
        self.op.open(BASE_URL + '/login', datos)
        self.csrf = self._csrf('/')

    def _csrf(self, ruta):
        html = self.op.open(BASE_URL + ruta).read().decode()
        return re.search(r'name="csrf" content="([^"]+)"', html).group(1)

    def get(self, ruta):
        return json.loads(self.op.open(BASE_URL + ruta).read())

    def post(self, ruta, datos=None):
        req = urllib.request.Request(BASE_URL + ruta, json.dumps(datos or {}).encode(),
                                     {'Content-Type': 'application/json', 'X-CSRF': self.csrf})
        try:
            return json.loads(self.op.open(req).read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read())


def main():
    intervalo = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    figura = sys.argv[2] if len(sys.argv) > 2 else 'Letra H'
    creds = dict(l.strip().split(': ', 1) for l in open(os.path.join(CARPETA, 'demo_credenciales.txt'),
                                                          encoding='utf-8') if l.strip())
    admin = Cliente('admin', creds['admin'])
    if os.environ.get('SIM_USAR_CANTO'):      # usa el canto que ya creaste en el admin
        print(admin.post('/admin/api/canto/iniciar'))
    else:
        admin.post('/admin/api/canto/terminar')
        print(admin.post('/admin/api/canto/nueva', {'nombre': figura, 'mask': FIGURAS[figura], 'intervalo': intervalo}))
        time.sleep(4)  # da tiempo a ver el "nuevo canto" en la sala
        print(admin.post('/admin/api/canto/iniciar'))

    jugadores = [Cliente(a, creds[a]) for a in ('jugador1', 'jugador2', 'jugador3')]
    cartones = [(j, c) for j in jugadores for c in j.get('/api/mis-cartas')['cartas']]
    pendientes = {}  # (alias, serial, premio) -> hora en que reclamará
    while True:
        S = admin.get('/api/estado')
        if S['estado'] == 'terminado':
            print('Fin:', S['motivo_fin'])
            break
        bolas = set(S['bolas'])
        # Todos los premios abiertos a la vez: reclama si el cartón gana cualquiera
        for p in S['premios']:
            if p['estado'] == 'cerrado':
                continue
            ya = {g['serial'] for g in p['ganadores']}
            for j, c in cartones:
                clave = (j.alias, c['serial'], p['id'])
                if c['serial'] in ya or clave in pendientes:
                    continue
                if p.get('limite') and len(bolas) > p['limite']:
                    continue
                gano, _ = evaluar(c['numeros'], bolas, p)
                if gano:
                    pendientes[clave] = time.time() + random.uniform(1, 3)
        for clave, cuando in list(pendientes.items()):
            if cuando and time.time() >= cuando:
                j = next(x for x in jugadores if x.alias == clave[0])
                c = next(x for jj, x in cartones if jj is j and x['serial'] == clave[1])
                p = next(p for p in S['premios'] if p['id'] == clave[2])
                if p['estado'] == 'cerrado' or c['serial'] in {g['serial'] for g in p['ganadores']}:
                    pendientes[clave] = 0  # ya lo cubrió otro reclamo de este cartón
                    continue
                r = j.post('/api/bingo', {'serial': c['serial'], 'marcas': sorted(bolas & set(c['numeros']))})
                print(f"@{j.alias} #{c['serial']} → {r.get('titulo')}: {r.get('mensaje')}")
                # un reclamo cubre todos los premios que ese cartón cumpla
                for k in list(pendientes):
                    if k[:2] == clave[:2]:
                        pendientes[k] = 0
        time.sleep(0.5)


if __name__ == '__main__':
    main()
