# Subir Bingo Flash 75 a Easypanel (pruebas)

Proyecto aparte de Nexo. Son 4 pasos; lo demás ya viene listo:
la clave secreta se crea sola, los 500 cartones Plata y 100 Oro se generan solos
y la base de datos se guarda en el volumen.

## 1. Código en GitHub
Crea un repositorio **privado** (ej. `bingo75`) y sube la carpeta `bingo75`.

## 2. App en Easypanel
1. **Nuevo proyecto** `bingo75` → **+ Servicio → App**.
2. **Fuente:** el repositorio de GitHub, rama `main`. **Build:** Dockerfile.
3. **Montajes → Volumen:** ruta **`/data`**.
4. **Dominio:** tu subdominio de pruebas → puerto **5000**.
5. **Entorno:** una sola variable, tu teléfono de WhatsApp:
   ```
   ADMIN_TELEFONOS=04141234567
   ```

## 3. Deploy

## 4. Primer uso
Abre el dominio, **regístrate con ese mismo teléfono** y ya tienes el botón Admin.
Ahí pon tus datos de Pago móvil (Ventas) y comparte el enlace.

---
**Notas**
- Opcionales: `NOMBRE_SITIO` y `INTEGRACION_TOKEN` (clave para que n8n verifique bingos cantados por WhatsApp; sin ella esa función queda apagada).
- El enlace del grupo de WhatsApp se pone en Admin → Canto → Sala de espera.
- No subas réplicas ni workers: el canto vive en memoria (un solo proceso).
- Si reinicias a mitad de un canto, vuelve en pausa: Admin → **Reanudar**.
- Copia de seguridad: el archivo `/data/bingo75.db` del volumen.
- `crear_demo.py` y `simular.py` son solo para pruebas en tu PC.
