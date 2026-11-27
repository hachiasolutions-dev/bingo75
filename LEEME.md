# Bingo Flash 75

Sala de Bingo 75 en vivo con cuentas de jugador, cartones y canto automático.
Mismo estilo negro/dorado y logo KyD de BingoFlash.

## Arrancar

```bash
pip install -r requirements.txt
python app.py
```

Abre http://localhost:5000. La primera vez se crea `.env` con una `SECRET_KEY` aleatoria.

En `.env`:
- `ADMIN_TELEFONOS=04141234567,...`: teléfonos de las cuentas con acceso a `/admin` (se registran normalmente con ese teléfono).
- `WHATSAPP_GRUPO_URL=`: enlace del grupo; aparece en el menú y cuando alguien no tiene cartones.
- `PORT=`: puerto (5000 por defecto).

Datos de prueba: `python crear_demo.py` crea `admin` y `jugador1..3` con 12 cartones. Las contraseñas quedan en `demo_credenciales.txt`.

## Cómo funciona un canto

1. En **Admin → Nuevo canto** eliges la figura (o dibujas una) y los segundos entre bolas.
2. **Iniciar**: las bolas salen solas cada N segundos y todos lo ven en tiempo real.
3. Se juegan 4 premios en orden: **Bingo Rápido → Bingo Figura → Bingo 12 → Cartón Lleno**.
4. El jugador marca sus números (o activa *Auto-marcar*) y pulsa **¡BINGO!**. El servidor valida contra las bolas cantadas; si no es bingo, le dice qué números no han salido.
   Los cartones cercanos se animan: **a dos** (brillo suave), **¡A UNA!** (etiqueta dorada, latido y la casilla que falta parpadea, más un aviso) y **¡BINGO!** (rojo, para que pulse el botón). Funciona para el premio en juego: línea/figura rápida, figura, 12 o cartón lleno.
5. Cuando un premio tiene ganador, queda abierto hasta la siguiente bola para **empates**; luego pasa al siguiente premio.
6. Con el Cartón Lleno (o las 75 bolas) el canto termina.

Si el servidor se reinicia a mitad de un canto, lo retoma **en pausa** (el admin pulsa Reanudar).

## Cartones

- **Generar**: crea cartones aleatorios válidos con serial 0001, 0002…
- **Importar**: una línea por cartón: serial y los 24 números por filas (sin el centro libre).
- **Asignar**: seriales + alias del jugador. Vacío = liberar.

## Archivos

- `app.py`: servidor (Flask + SQLite + Server-Sent Events).
- `templates/`: páginas (sala, login, registro, perfil, admin).
- `static/js/sala.js`: sala en vivo; `admin.js`: panel; `comun.js`: reglas y cartones.
- `bingo75.db`: base de datos (no se sube a git).
