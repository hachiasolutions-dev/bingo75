# Plan V2 — Bingo Flash 75 (acordado con Diego, 30/11/2026)

**Estado: implementado el 01/12/2026.** Todo número/regla queda editable en el Admin.

Notas de la implementación:
- Al desplegar, la base del servidor borra los cartones viejos (Plata/Oro/Bronce/Platino) y genera 500 Amarillas + 500 Azules. Cierra la encuesta vieja de categorías.
- Ganar se valida al pulsar ¡BINGO! (o por WhatsApp vía n8n); el canto se detiene los segundos de verificación y luego sale la animación.
- Endpoint para n8n: POST /api/integracion/bingo con cabecera X-Token = variable INTEGRACION_TOKEN y {"telefono": "..."}. Sin la variable, el endpoint no existe.
- Pendiente: fiado (diseño final), vincular el grupo de WhatsApp.

## Base
- **Cartón = un solo canto.** Al terminar el bingo todos los cartones vuelven a estar libres. Meta, pozo y premios cuentan solo lo vendido para ese canto. "Mis cartones" = próximo canto; lo anterior va al historial.
- **Modo prueba: NO.** (Sí: "Cantar este número" manual en el Admin.)

## 1. Premios arriba en Comprar
- Franja con cada premio del próximo canto (nombre, monto, figura, acumulado). Animaciones: brillo dorado, monto que cuenta, figura que se dibuja.
- Admin elige por canto: **monto fijo** o **según lo vendido** ("va en X Bs y sube").

## 2. Sala en teléfono
- Premios al final.
- Selector **1 / 2 / 4 / Todas** cartas por pantalla (se recuerda). En 1: deslizar entre cartas.
- Ver una carta en grande: **botón propio en la cabecera** de la carta (tocar la carta marca chips, no la abre).

## 3. Ver figura
- Más contraste; se ve también antes de empezar el canto.
- Sin pique: alterna todas las figuras abiertas. **A pique = falta 1.** Una figura a pique: fija. Varias: alternan cada **2 s**.
- Carta a pique: **efecto fuego dorado** en el borde, casilla faltante late, letrero "¡A PIQUE!" (solo CSS, liviano).

## 4. Fin del bingo
- Resultados 2–3 min → **sala en espera**: tablero limpio, En Vivo apagado, letrero animado "PRÓXIMO CANTO".
- Admin elige por canto: **cuenta regresiva a fecha/hora** o **barra de meta**. Botón Comprar.
- **Historial** de bingos: fecha, bolas, ganadores y cartas ganadoras.

## 5. Animación de ganadores
- Carta con giro/zoom, "Jugador: nick", premio; casillas ganadoras se encienden en el orden de salida de sus bolas; destello y bolas ganadoras.
- **8 s por tanda**, hasta 4 cartas por tanda; más ganadores salen en tandas sucesivas (5 = 4 + 1). Resumen final con todas. Se guarda copia de carta + bolas.

## 6. Marcar a mano
- Bola salida sin marcar: **pulso de luz dorada**. Marcado: **dorado** (no rosado).

## 7. Rangos — Bronce / Plata / Oro / Platino
Umbrales: 0 / 400 / 1.500 / 4.000. Puntos **nunca vencen**. Insignias **visibles para todos**.

| Acción | Puntos |
|---|---|
| Cartón pagado | +10 |
| Canto jugado | +5 |
| 3+ cantos en la semana | +20 (una vez por semana) |
| Cada bingo ganado | +15 (2 en un canto = +30) |
| Referido (el nuevo compra ≥1 cartón) | +50 a cada uno |
| Pago rápido (≤5 min tras apartar) | +3 |
| Racha (≥1 canto cada semana del mes) | +50 |
| Encuesta respondida | +2 |
| Perfil completo | +10 (una vez) |
| 30 días sin jugar | −75 (repite cada 30 días, mínimo 0) |
| Fraude | −300 + 1 advertencia; 3 advertencias = vetado (solo admin lo quita) |
| Fiado vencido | −50 por día desde el 4.º día |

Cartones de regalo: **no dan puntos** (ni +10 ni +5, no cuentan para el +20).

| Beneficio | Bronce | Plata | Oro | Platino |
|---|---|---|---|---|
| Cartones apartados a la vez | 3 | 5 | 10 | 20 |
| Tiempo para pagar el apartado | 15 min | 20 min | 25 min | 35 min |
| Cartones de regalo al mes (día 1, vencen fin de mes) | — | 1 | 2 | 4 |
| Descuento | 0 % | 5 % | 10 % | 20 % |
| Prioridad pago de premio | normal | ✓ | ✓✓ | primero |
| Fiado (cartones por semana) | — | 1 | 4 | 12 |

- Regalos dados por el admin u otra vía: vencimiento a elección (pueden no vencer).
- Descuento **no se acumula** con combos: se aplica el que más le convenga al cliente y se muestra cuál.
- Premio "según lo vendido" se calcula con lo realmente cobrado.
- **Admin → Jugadores**: nick, teléfono, rango, puntos, cartones, cantos, bingos, total pagado, última vez; buscar/filtrar; ficha; ±puntos con motivo (registrado); fijar rango; advertencias y veto.
- **Encuestas** libres desde el Admin (+2 al responder). Se quita la encuesta de categorías.

### Fiado
- Aviso obligatorio con "Acepto" antes de fiar (plazo, bloqueo, −50/día, descuento del premio).
- Plazo **3 días** por fiado. Desde el 4.º día: bloqueado para comprar/apartar/fiar y −50 pts/día; aviso fijo al abrir la página. **Cartones ya pagados siguen jugando.**
- Gana debiendo: premio − deuda = lo que se transfiere; se le explica al cliente.
- Puntos +10 del cartón fiado solo si paga **a tiempo**. Fiado a **precio completo**.
- Sin tope global; **Admin → Deudas** con total adeudado e interruptor **"Pausar fiado"**.

## 8. Cartas por color
| Color | Qué es | Cantidad |
|---|---|---|
| Amarilla | Fijas | 500 |
| Azul | Se renuevan **cada lunes 12:00 a. m. (VET)**; un cartón comprado antes juega con las cartas nuevas si su canto es después. Aviso al comprar. | 500 |
| Roja | Las arma el cliente; guarda/edita diseños en su perfil; se paga por canto | ilimitadas |
- Se regeneran desde cero (reemplazan Plata/Oro/Bronce/Platino). Mismo precio; sin ventaja entre colores.
- Ninguna carta repetida entre colores. Serial visible siempre en cada carta.
- **Marca de agua**: logo KyD tenue en cartas y página; "BINGO 75 KyD" en imágenes de WhatsApp.

## 9. WhatsApp
- Botón "Grupo de WhatsApp" (enlace configurable en Admin), sin vinculación por ahora.
- Endpoint listo para n8n: verificar bingo por teléfono.
- Al haber bingo válido: **pausa configurable (~20 s) "Verificando bingo…"** para empates por web o WhatsApp.

## 10. Pago del premio
- Popup al ganador: elegir pago móvil guardado o nuevo (+ "guardar para próximos premios"). Perfil: ver/borrar pagos móviles.
- **Admin → Premios por pagar**: ordenado por rango (Platino primero) y hora; "Pagado" con referencia.
