# Plan de cambios — Bingo Flash 75

**Fase actual: planificar y configurar.** No se publica ni se monta nada en servidores hasta que Diego lo indique.
Lo marcado **[confirmar]** necesita una decisión de Diego antes de implementarse.

Ya hecho: login/registro, perfil, sala en vivo, panel admin, canto automático, 4 premios abiertos a la vez,
animaciones "a dos / a una / ¡bingo!", simulador (`simular.py`).

---

## 0. Decisiones que destraban todo lo demás

| # | Pregunta | Recomendación |
|---|---|---|
| D1 | ¿Quién canta en WhatsApp? ¿Una persona dictando notas de voz o mensajes automáticos? | Que **la página sea la que manda** y WhatsApp lo replique (ver §1). |
| D2 | **1 cartón = 4 cartas**: ¿cada carta juega y gana por separado? | Sí: un cartón de 4 cartas puede ganar varios premios. |
| D3 | ¿Cuánto dura la **reserva** de un cartón mientras el cliente paga? | 15 min; si no reporta el pago, se libera solo. |
| D4 | ¿Precio solo en **Bs** o también referencia en $? | Bs, con la tasa opcional que pone el admin. |
| D5 | Cruz grande: ¿columna **N** completa + fila 3 completa (N1, B3, N5, O3 en las puntas)? | Asumo que "I1/I5" quiso decir **N1/N5**. |

---

## 1. Canto sincronizado página ↔ WhatsApp (objetivo: 1–2 s de diferencia como máximo)

- **Una sola fuente de la verdad: la página saca la bola.** Lo demás (sala web y grupo de WhatsApp) la repite.
- La sala web ya recibe cada bola en < 1 s (conexión en vivo, sin recargar).
- Dos modos de canto, elegibles en el admin:
  1. **Automático**: la página saca la bola cada N s y la envía al grupo por **Evolution API** (la API oficial de Meta no puede escribir en grupos).
  2. **Manual / dictado**: Diego dicta en WhatsApp y en el admin toca el número en un **teclado grande de 75 bolas** a la vez que lo dice. Útil mientras no haya Evolution.
- **Medir tiempos antes de fijar el ritmo**: hacer un canto de prueba y medir
  (a) cuánto tarda en llegar el mensaje/nota de voz al grupo y (b) cuánto dura dictar cada bola.
  Con eso se configura un **"retraso de la página"** (ej. +1.5 s) para que la bola aparezca justo cuando llega el WhatsApp.
- El ritmo (segundos entre bolas) sale de esa medición; hoy está en 8 s por defecto.

## 2. Dos interfaces: cliente y administración

- **Una sola página, un solo login, la interfaz cambia según el rol.**
  El servidor ya bloquea todo lo de admin a los clientes (para ellos `/admin` "no existe").
- **Admin**: diseño de **panel de control** (oscuro, denso, sin adornos), con su propia navegación.
  Los clientes nunca ven enlaces ni pistas de que existe.
- Recomendación extra: más adelante, el admin en un subdominio aparte (`admin.tudominio`) y con código por WhatsApp al entrar.
- El rol de admin pasa del `.env` a la base de datos (se puede nombrar a otro operador desde el panel).

## 3. Experiencia del cliente: 4 secciones inmersivas (no "4 pestañas genéricas")

Navegación tipo **salón de bingo**: en el teléfono, barra inferior con 4 bolitas como botones
(🛒 Comprar · 🎟️ Mis cartones · 🔴 En vivo · 👤 Perfil); en computadora, la misma idea arriba.
La bolita de **En vivo** late cuando hay un canto en curso.

1. **Comprar cartones**: cuadrícula de cartones disponibles (cada uno muestra sus 4 cartas en miniatura),
   precio y promociones del día arriba, carrito, y pantalla de pago móvil (ver §5).
2. **Mis cartones**: sus cartones por canto, con estado del pago (por pagar / por confirmar / confirmado).
3. **En vivo**: la sala actual, mejorada (ver §7).
4. **Perfil**: datos, historial de premios, cambiar alias y contraseña.

Diseño: mantener el negro/dorado y el logo KyD, con texturas de cartón, bolitas reales y tipografía de bingo,
evitando el aspecto de plantilla.

## 4. Cuentas

- **Teléfono = dato fijo e inmodificable** por el cliente (las sanciones/baneos se aplican al número, en web y WhatsApp). Solo el admin puede cambiarlo.
- **Alias editable** por el cliente.
- Login con **teléfono + contraseña**; formato `+58…` aunque escriban `0414-…`.
- **Olvidé mi contraseña**: código de 6 dígitos por WhatsApp. Fase 1 manual (el admin lo reenvía con un toque), fase 2 automático con Evolution.
- **Verificar el número al registrarse**: el cliente envía `VERIFICAR 123456` al WhatsApp del bingo (gratis y prueba que el número es suyo). [confirmar]
- **Baneo/sanción por número** desde el admin: bloquea login, compra y canto.

## 5. Venta de cartones, reservas y pagos

**Estados de un cartón**

| Estado | Color (admin) | Lo ven otros clientes |
|---|---|---|
| Disponible | — | Sí |
| Reservado (cliente pagando, con cuenta regresiva) | gris | **No** |
| Pago reportado (falta confirmar) | **amarillo** | **No** |
| Confirmado | **verde** | **No** |
| Rechazado / vencido | vuelve a disponible | Sí |

- **Preselección inmediata**: apenas un cliente toca un cartón, se reserva y desaparece para los demás (en tiempo real).
  Así se evita que dos personas compren el mismo. La reserva vence a los 15 min si no reporta el pago. [D3]
- **Reportar pago**: el cliente pone banco, referencia, monto y (opcional) foto del comprobante.
- **Cola de pagos en el admin**: lista de pagos reportados → botón **Confirmar** (verde) o **Rechazar** (con motivo).
  Al confirmar, los cartones quedan asignados al cliente.
- **Panel de precios y promociones**, con etiquetas que se activan o desactivan al momento y se ven en vivo en la página:
  - "1 cartón (4 cartas) — 800 Bs"
  - "4 cartones por X Bs", "6 cartones por Y Bs", "Lleva 5 y paga 4"
- **Datos de pago móvil editables** (banco, teléfono, cédula, titular); se pueden tener varios y activar uno.
- **Generar cartones por lote**: cantidad + precio → se crean todos (cada uno con sus 4 cartas, serial único, sin repetidos).
- Se mantiene **importar cartones propios** si ya existen impresos. [formato por confirmar]

## 6. Control y verificación de bingos (sobre todo los de WhatsApp)

- En el admin, un buscador **"Verificar"** siempre a mano: escribes el **serial del cartón o el teléfono**
  y en < 1 s ves sus 4 cartas con las bolas cantadas marcadas y, por cada premio abierto, ✅ o ❌ con lo que falta.
- Botones: **Registrar ganador** · **Copiar respuesta corta** para el grupo, por ejemplo:
  - "✅ BINGO válido — Cartón 0123 (@ana) · Bingo Rápido"
  - "❌ No es bingo — Cartón 0123: falta el G-52"
- La página web sigue validando sola con el botón ¡BINGO!.
- Fase 2 con Evolution: si alguien escribe "bingo" en el grupo, el sistema busca su número, verifica sus cartones y responde solo en segundos.
- Sanciones por "bingo falso" repetido: **más adelante**.

## 7. Sala en vivo: ajustes visuales pedidos

- **Bolita cantada**: deja de salir en el centro tapando los cartones.
  Sale de su lugar (el recuadro de la bola actual), hace una animación corta y vuelve.
  Si ese recuadro no está en pantalla (el cliente está mirando sus cartones), entra **por un costado** en pequeño y se va, sin tapar.
- **Auto-marcar activado por defecto** (el cliente puede apagarlo).
- **Marca de bola cantada más pronunciada** en el cartón (ficha más grande y con más color).
- **Números que salieron y no están marcados**: más contraste que el borde dorado actual (fondo dorado suave + borde fuerte).
- **Figura en el cartón**: un **contorno de otro color** que une los bordes externos de la figura, visible pero no chillón.
- **Vibración mínima** de las casillas de la línea/figura "a pique" (pendiente del plan anterior).
- Carteles de ganador que se **cierran solos a los 5 s**.

## 8. Figuras y patrones

- Agregar la **cruz grande** al Bingo Rápido. [D5]
- Ampliar la lista de figuras: rombo/diamante, pirámide, reloj de arena, flecha, avión, cometa, escalera,
  árbol, copa, sombrero, esquinas 2×2 ("estampilla"), marco interno, letras (A, C, E, F, N, O, P, T, U, X, Y, Z),
  números (1, 4, 7), "+" pequeño, "X" pequeña. Cada una con una vista previa en el admin.
- Editor de figuras propio (ya existe) con opción de **guardarlas** con nombre.

## 9. Imágenes y GIF para el grupo de WhatsApp

Botón en el admin **"Generar imagen"** que produce una imagen lista para compartir (no una captura), con marca de agua del logo:
- **Cartel del canto**: los 4 premios, la figura, hora de inicio, precio y promociones.
- **Imagen por figura**: la figura en un cartón vacío.
- **Ganadores**: quién ganó cada premio, con su carta.
- **GIF del Bingo Rápido**: animación con las formas válidas (líneas, diagonales, 4 esquinas, cruz pequeña, cruz grande), igual que en la sala.
- Formato cuadrado (1080×1080) para el grupo y vertical (1080×1920) para estados.

## 10. Admin: búsqueda y control total

- Buscador global: **por serial** (quién lo tiene y su estado de pago), **por alias o teléfono** (sus cartones, pagos y premios).
- Ficha del cliente: datos, cartones, pagos, premios, sanciones, botón de **WhatsApp directo**.
- Registro de actividad: quién confirmó un pago, quién registró un ganador y cuándo.

## 11. Futuro (diseñar el motor para que quepa, sin implementarlo aún)

- **Premios configurables por canto** (más de 4, con nombre y regla), en vez de 4 fijos.
- **Acumulado**: figura especial completada **en la bola 30 o antes** → se paga el acumulado; si no sale, crece para el próximo canto.
- **Consolación**: carta sin ningún número marcado en la bola 17 → premio de consolación.
- Sanciones por bingo falso.
- **Audios nuevos** del canto (los actuales se reemplazan).
- **Plantilla para otros bingos**: nombre, logo, colores y textos en configuración, para reutilizar la página cambiando solo la estética.

---

## Orden de trabajo propuesto

1. **Base de datos nueva**: cartón = 4 cartas, estados de venta, pagos, precios/promos, datos de pago móvil, roles, sanciones. (Lo demás depende de esto.)
2. Cuentas por teléfono + interfaz cliente (4 secciones) + interfaz admin separada.
3. Compra con reserva + reporte y confirmación de pagos + panel de precios.
4. Verificador de bingos + buscador del admin.
5. Ajustes visuales de la sala + figuras nuevas + cruz grande.
6. Canto manual/dictado + medición de tiempos con WhatsApp.
7. Generador de imágenes y GIF.
8. (Cuando Diego decida) Evolution API: códigos, canto al grupo y verificación automática.

## Pendientes menores

- Enlace del grupo de WhatsApp en el menú (`WHATSAPP_GRUPO_URL`).
- Cuántos jugadores se esperan por canto, para preparar el servidor. [confirmar]
- Despliegue: **más adelante**.

## Hecho el 27-11-2026 (ventas)

- 1 cartón = N cartas (N editable en Admin → Ventas; por defecto 4). Cada carta juega y gana por su cuenta.
- Cliente: menú de 4 secciones (Comprar · Mis cartones · En vivo · Perfil), barra de bolitas abajo en el teléfono.
- **Comprar**: meta "X de Y" (editable), precio en Bs, promos como boletos, cartones con sus cartas en miniatura,
  apartar al tocar (desaparece para los demás al instante), reserva con cuenta regresiva, pago móvil con botón copiar, reporte de referencia.
- **Mis cartones**: verde confirmado, amarillo por confirmar, gris apartado; aviso si un pago fue rechazado.
- **Perfil**: alias editable, teléfono bloqueado 🔒.
- **Admin** en 4 pestañas: Canto · Ventas (precio, cartas por cartón, reserva, meta, promos paquete / lleva-paga, pago móvil, generar/importar) · Pagos (confirmar/rechazar con motivo) · Buscar (por cartón, alias, nombre o teléfono; asignar o liberar).
- Cruz grande agregada al Bingo Rápido. Auto-marcar activado por defecto.

**Por confirmar de esta parte**
- La meta cuenta solo cartones **confirmados**. ¿O también los que tienen pago por confirmar? [confirmar]
- Las ventas hoy no están atadas a un canto: los cartones confirmados juegan en el canto activo.
  Falta decidir qué pasa al terminar un canto: ¿se "cierra la venta" y los cartones se archivan para abrir una nueva? [confirmar]
- **500 cartones fijos** creados (0001–0500, 2.000 cartas, ninguna repetida). Son siempre los mismos; lo que cambia en cada canto es quién los compra. [confirmar: que la venta se reinicie por canto]
- Clientes con cartones a crédito (pago semanal): propuesta de **crédito/fiado transparente** en vez de un canto con resultado preparado
  (cartones asignados a crédito, saldo pendiente por cliente, recordatorio de cobro, bloqueo de compra si hay deuda vencida,
  y opción de descontar la deuda de un premio que el cliente gane de verdad, con su autorización). [confirmar]

## Hecho el 27-11-2026 (sala e íconos)

- Figura en las cartas: tono turquesa suave + **contorno turquesa continuo** alrededor de la figura (distinto del dorado de "cantado" y del rojo de "marcado").
- Sala reorganizada: tablero arriba con los premios al lado; bola + figura en una columna que **acompaña al bajar** (en teléfono, franja fija arriba).
- Íconos propios en SVG (boleto, cartas, bombo, jugador; bola, monedas, recibo, lupa en el admin) en lugar de emojis.
- Pendiente de la sección 7: la bolita grande todavía sale en el centro y tapa las cartas unos segundos.
- **No se construye** ninguna modalidad con ganador decidido de antemano u oculta. Alternativa propuesta: crédito/fiado transparente (ver arriba).

## Hecho el 27-11-2026 (tanda visual)
- A ✅ Bolita que nace arriba a la derecha, cruza en arco girando y aterriza en su recuadro (no tapa las cartas).
- C ✅ Figura en **grafito oscuro**: cada casilla con borde redondeado y **puentes** que la unen con sus vecinas.
- D ✅ Panel que rota rápido entre los bingos abiertos (Rápido, Figura, ejemplos del 12, Lleno) y quita los ganados.
- E ✅ Cartas que **se adelantan** solas al acercarse a un bingo, con deslizamiento y brillo; interruptor "Más cercanas primero".
- ✅ Admin → **Imágenes**: cartel del canto, figura del canto, formas del Bingo Rápido y ganadores (1080×1080, logo y marca de agua, sin IA). Botones Descargar PNG / Copiar imagen.
- Pendiente: GIF animado del Bingo Rápido; carteles de ganador que se cierren solos a los 5 s.

## Hecho el 27-11-2026 (premios configurables, venta en vivo, imágenes)
- Premios **por canto**: Rápido, Figura, Bingo 12, Cartón Lleno + opcionales **Figura 2** y **Acumulado** (apagado por defecto, con bola límite; si no sale, se cierra solo).
- **Bingo 12** con modalidades: "Libre (cualquier 12)" o **forma de 12** (4 predefinidas o dibujada). Contador de **chips** junto a cada figura para comparar bingos (base para la "relación entre bingos").
- Venta en vivo: apartados en **gris** con cuenta regresiva, pago en revisión en **amarillo**, vendidos desaparecen; filtro "Ver apartados". Mis cartones se actualiza al instante cuando el admin confirma.
  Para aguantar mucha gente: las cartas se descargan una vez y luego solo viaja el estado.
- Admin → Buscar: filtros por estado (Todos / Disponibles / Apartados / Pago por confirmar / Confirmados).
- Imágenes: cartas blancas con **chips dorados**, enlace opcional (on/off + texto), figura en "Ganadores", **GIF animado** (Bingo Rápido al centro, demás con pulso; ~3 MB).
- Grafito: fondo crema en la cuadrícula para que se vean los bordes y puentes oscuros.

## Hecho el 27-11-2026 (dificultad, calculadora, promo)
- Cruz grande del Bingo Rápido = **solo B3, N1, N5 y O3** (la figura completa se llama ahora "Cruz completa").
- Buscador: ya no trae a todos (solo busca por teléfono con 4+ dígitos).
- **26 figuras** agrupadas por dificultad (Fácil ≤9 chips · Media 10–12 · Difícil 13–15 · Muy difícil 16+), mismo selector para Figura 2 y Acumulado.
- **19 formas para el Bingo 12** (todas de 12 chips exactos).
- Grafito más suave: borde gris medio de 2 px y puentes finos de 4 px.
- GIF: solo el Bingo Rápido (segunda opción); la principal para explicar es la tarjeta "Formas del Bingo Rápido".
- Admin → **Premios**: calculadora con barras (% por premio), montos redondeados, barra de colores del reparto, ganancia y **pozo acumulado** (se suma al terminar cada canto; vuelve a 0 si alguien gana el Acumulado). Valores de inicio: Lleno 40 · Figura 20 · Rápido 10 · 12 5 · Acumulado 5 → ganancia 20 %.
- Imágenes → **Promocional de premios**: Cartón Lleno destacado, demás bingos con su monto, franja del pozo acumulado; se adapta a 4–6 bingos.
- [confirmar] El aporte al pozo hoy se calcula con todos los cartones confirmados; cuando la venta se reinicie por canto, se calculará con los de ese canto.

## Hecho el 27-11-2026 (detalles de interfaz)
- Panel de ejemplos más lento (Rápido 1,5 s por forma, figuras 2,5 s).
- Varias figuras en una carta: se **alternan** cada 3,5 s; si una está a pique (faltan 1–2) **predomina**; si hay dos a pique, alternan entre ellas. Etiqueta en la carta con la figura que se muestra.
- Calculadora: interruptor por premio (desactivado = gris, al final y en 0 %), botones − / +, sugerencia por premio ("sube 5 %", "baja 3 %", "en rango") y aviso si la ganancia baja del 15 %.
- Promociones: tarjetas claras (tipo, interruptor Activa, Nombre, Lleva / Paga o Cartones / Precio total, y resumen con el ahorro).
- **Sin emojis**: íconos SVG propios (check, reloj, candado, trofeo, regalo, bandera) y puntos de color para los estados.
- Imágenes: pozo acumulado con **su figura** (se recuerda entre cantos), ganadores con **monto** de cada premio, nueva infografía **"Cómo ganar el Bingo Rápido"** (6 formas).

## Hecho el 27-11-2026 (categorías, encuesta y despliegue)
- **Bronce · Plata · Oro**: precio por categoría (Bronce 600, Plata = precio por cartón, Oro 1.200), activar/desactivar cada una y cantidad de Oro en Admin → Ventas.
  - Bronce se **genera al pedirlo** (serial BR-00001…), solo lo ve quien lo pidió y se borra si no lo paga.
  - Plata: los 500 fijos (0001–0500). Oro: 100 fijos (OR-001…OR-100).
  - Promociones aplican solo a Plata. [confirmar]
  - Cada categoría con su aspecto: cobre, plata con brillo que cruza, oro con lámina, chispas y sello "ORO" (Comprar, sala, Mis cartones).
- **Encuesta**: se crea en Admin → Ventas (pregunta + Bronce/Plata/Oro + otra opción), aparece arriba en Comprar, un voto por cuenta, resultados en vivo; se puede cerrar.
- **Despliegue**: Dockerfile con gunicorn (1 proceso, 200 hilos), proxy/HTTPS, volumen `/data`. Guía paso a paso en `DESPLIEGUE.md`. No se pudo probar la imagen localmente (no hay Docker en esta PC).

## Propuesta — Categorías de cartones: Bronce, Plata y Oro (implementada, ver arriba)

| | Bronce · "Al azar" | Plata · "Clásico" | Oro · "Edición dorada" |
|---|---|---|---|
| Cómo se crea | Se **genera en el momento** que el cliente lo pide (siempre nuevo, nunca repetido) | Juego **fijo** nuevo (distinto de los 500 actuales) | Juego **fijo** aparte, cantidad limitada (ej. 100) |
| Cómo se ve | Borde cobre, casillas con tono cálido, sello "B" | Borde plata pulida, tono frío, **brillo que cruza** la carta de vez en cuando | Borde de **lámina dorada**, chispas suaves, sello numerado "Oro #001" |
| Animación al ganar | Destello cobre | Destello plata | Lluvia dorada |
| Precio | El más bajo [confirmar] | Normal [confirmar] | Premium [confirmar] |

- Misma tipografía y la misma forma de jugar en todas: solo cambia el aspecto (y, si quieres, el precio).
- En "Comprar": pestañas por categoría; el Bronce tiene un botón **"Generar cartón"** que muestra uno nuevo para aceptar o pedir otro.
- **Encuesta para los clientes**: el admin crea la encuesta (ej. "¿Qué cartones quieres en el próximo canto?") con las 3 categorías y su vista previa;
  cada cliente vota una vez (por su teléfono), los resultados se ven en vivo y se puede cerrar la encuesta cuando quieras.
- Decisiones pendientes: ¿precio distinto por categoría? ¿cantidad de Oro? ¿las 3 a la venta a la vez o solo la ganadora de la encuesta?

## Próxima tanda — POR APROBAR (no implementado)

### A. Bolita que sale y cae en su lugar
- Nace pequeña **fuera de pantalla, arriba a la derecha**, cruza en un arco rápido (≈0,8 s) con un giro suave
  y **aterriza en el recuadro de la bola actual** (columna izquierda en computadora, franja de arriba en teléfono) con un pequeño rebote y un destello dorado.
- Nunca pasa por el centro ni se agranda: no tapa las cartas.
- El número del recuadro cambia justo al aterrizar; la bola anterior se desliza a "últimas".
- Con "reducir movimiento" activado: aparece con un fundido, sin recorrido.

### B2. Rangos por PUNTOS (versión 2, según lo conversado el 27-11) — POR APROBAR
**Se sube jugando y pagando, no por tiempo.**
- **+10 puntos** por cada cartón pagado de contado (prepago confirmado).
- **+15 puntos** por cada cartón fiado pagado a tiempo (antes del miércoles).
- **−50 puntos** por cada pago tarde; 2 pagos tarde seguidos → baja un rango.
- Ganar premios **no** da puntos (no se premia la suerte, se premia jugar y pagar).
- Umbrales (editables): Rango 2 = 100 pts (~10 cartones pagados) · Rango 3 = 400 pts · Rango 4 = 1.200 pts.
- **Rango fijado por el admin**: puedes poner a un cliente antiguo directo en el rango que quieras; ese rango no baja solo.

**Cobro**: la semana cierra el **lunes**; plazo de pago hasta el **miércoles**. Jueves sin pagar → bloqueado.

**Límites de fiado** (en conversación con tu socio):
| Rango | Fiado |
|---|---|
| 1 | Prepago |
| 2 | 1 por día, máx. 3 por semana |
| 3 | 1 por día (máx. 7 por semana) |
| 4 | por definir |

**Para no quedar mal con nadie — tope de fiado por canto** (recomendado):
el total fiado en un canto no puede pasar de un % de la ganancia esperada de ese canto.
Ej.: 300 cartones × 800 Bs = 240.000 Bs; si los premios son el 60 %, la ganancia es 96.000 Bs;
con un tope del 50 % de la ganancia, el fiado total máximo es 48.000 Bs (60 cartones).
Así, aunque nadie pagara, los premios se cubren y lo fiado sale solo de la ganancia. [confirmar %]

**Ideas de nombres** (elige un juego):
1. Bolita · Línea · Figura · Cartón Lleno
2. Bola de Bronce · Bola de Plata · Bola de Oro · Bola de Diamante
3. Novato · Cantor · Bingueiro · Leyenda del Bombo
4. Ficha · Marcador · Tablero · Bombo de Oro
5. Socio · Socio Plata · Socio Oro · Socio KyD

### B. Rangos de crédito (versión 1, reemplazada por B2)
| Rango | Nombre | Crédito | Límite semanal |
|---|---|---|---|
| 1 | **Bolita** | Prepago (paga antes de jugar) | — |
| 2 | **Línea** | 1 cartón fiado por día | 2 por semana |
| 3 | **Figura** | 2 cartones fiados por día | 8 por semana |
| 4 | **Cartón Lleno** | 4–5 cartones fiados por día | 25 por semana |
(Nombres y números editables en el admin.)

- **Saldo deudor** por cliente: cada cartón fiado suma a su deuda de la semana.
- **Cierre semanal** (ej. domingo) y **plazo de pago** (ej. hasta el martes). [confirmar días]
- **Deuda vencida → bloqueado**: no puede apartar ni pedir fiado (ni en la web ni por WhatsApp) hasta pagar. Se desbloquea solo al confirmar el pago.
- **Subir de rango**: automático por buen historial (ej. 4 semanas pagando a tiempo → sube un nivel) **y manual**: el admin puede poner a cualquiera en el rango que quiera (clientes antiguos de confianza), y ese rango manual no baja solo. [confirmar regla automática]
- **Bajar de rango**: automático si paga tarde 2 veces. [confirmar]
- Cliente: en "Comprar" ve su rango, cuánto fiado le queda hoy y su saldo; botón **"Pedir fiado"** junto a "Pagar".
- Admin: rango y deuda en la ficha del cliente, lista de **cobro semanal** con botón de recordatorio por WhatsApp, y botón para bloquear o desbloquear a mano.
- Todo en la base de datos y con una API para n8n: lo que pase en WhatsApp (pedir fiado, pagar) se refleja en la página y al revés.

### C. Figura en las cartas: bordes redondeados y colores integrados
- Cada casilla de la figura lleva **su propio borde redondeado** (como las bolitas), en vez de una línea recta continua.
- Se cambia el turquesa por un color que combine con el negro y dorado: **A Grafito** (recomendado), B Bronce o C Esmeralda.
- El rosado/rojo de "marcado" se queda; se ajusta el tono si hace falta para que armonice.

### D. Panel "Figura del canto" con los 4 bingos rotando
- Rota rápido entre los premios **abiertos**: Bingo Rápido (sus 12 formas), la Figura del canto, ejemplos del Bingo 12, Cartón Lleno.
- Cuando un premio se gana, **sale de la rotación**.
- Bingo 12: menú en el admin con varias modalidades. [confirmar qué significa]:
  - opción 1: "12 libres" (cualquier 12 números) y la rotación solo muestra ejemplos;
  - opción 2: el admin elige una **forma de 12 casillas** (ej. marco interno + esquinas, dos líneas + 2, etc.) y solo esa vale.

### E. Cartas ordenadas por cercanía
- Las cartas se **reacomodan solas**: las que están más cerca de algún bingo suben primero (a dos, a una, ¡bingo!), con una animación suave.
- Se reordena solo cuando cambia el ranking, para no marear; las cartas del mismo cartón quedan juntas cuando empatan.
- Interruptor "Ordenar por cercanía" (activado por defecto).

### F. Más adelante
- Video o guion de presentación de la página (qué hace y qué ventajas tiene).

## Historial de decisiones

- 27-11-2026 · **Opción A**: los 4 premios abiertos desde la primera bola. Implementado.
  Simulación: Rápido y 12 en la bola 32 sin empates; Figura bola 69 y Lleno bola 72 (2 empatados, con 8 cartones).

## Cambios: categorías por tipo de cartón y Platino
- Todas las categorías valen lo mismo (precio por cartón) y entran en las promociones.
- Plata y Oro: juegos fijos distintos. Bronce: al azar al pedirlo. **Platino**: el cliente arma su cartón (PL-00001…), vale un solo canto (al terminar queda "jugado") y puede guardar el diseño (hasta 10) para reusarlo.
- Ninguna carta se repite con otra vigente (Plata, Oro, Bronce, Platino e importados).
- Admin por **teléfono** (`ADMIN_TELEFONOS`), ya no por alias (el alias se puede cambiar). Un teléfono = una cuenta.
- Servidor: SECRET_KEY se crea sola en `/data/.env`; `CARTONES_INICIALES=500,100` siembra la base nueva.
- [confirmar] ¿Bronce también vale un solo canto como Platino?
