// Sala en vivo: recibe el estado del canto por Server-Sent Events y pinta todo.
(() => {
    const $ = id => document.getElementById(id);
    let S = null;                 // último estado recibido
    let ultimoEvento = null;      // id del último evento procesado
    let cartones = [];
    let marcas = {};              // serial -> Set(números marcados)
    let proximaAt = null;
    let sonido = leerLS('b75:sonido', false);
    let autoMarcar = leerLS('b75:auto', true);   // activado por defecto
    let verFigura = leerLS('b75:figura', true);
    let ordenar = leerLS('b75:ordenar', true);   // cartas más cercanas al bingo, primero

    // ---------- Tablero de 75 ----------
    const tablero = $('tablero');
    for (let c = 0; c < 5; c++) {
        const fila = document.createElement('div');
        fila.className = 'fila-t';
        fila.innerHTML = `<span class="letra">${LETRAS[c]}</span>`;
        for (let k = 1; k <= 15; k++) {
            const n = c * 15 + k;
            fila.insertAdjacentHTML('beforeend', `<div class="celda-t" id="t-${n}">${n}</div>`);
        }
        tablero.appendChild(fila);
    }
    crearMini($('premio-mini'));

    // ---------- Sonido (voz de cada número) ----------
    const cola = [];
    let sonando = false;
    function hablar(archivo) {
        if (!sonido) return;
        cola.push(archivo);
        siguiente();
    }
    function siguiente() {
        if (sonando || !cola.length) return;
        sonando = true;
        const a = new Audio(`/static/audio/${cola.shift()}.mp3`);
        a.onended = a.onerror = () => { sonando = false; siguiente(); };
        a.play().catch(() => { sonando = false; siguiente(); });
    }
    function pintarSonido() { $('btn-sonido').textContent = sonido ? 'Voz activada' : 'Activar voz'; $('btn-sonido').classList.toggle('on', sonido); }
    $('btn-sonido').addEventListener('click', () => { sonido = !sonido; guardarLS('b75:sonido', sonido); pintarSonido(); });
    pintarSonido();

    // ---------- Avisos ----------
    const colaAvisos = [];
    function aviso(icono, titulo, texto, mal = false) {
        colaAvisos.push({ icono, titulo, texto, mal });
        if (!$('overlay').classList.contains('on')) mostrarAviso();
    }
    function mostrarAviso() {
        const a = colaAvisos.shift();
        if (!a) return;
        $('aviso-icono').innerHTML = ico(a.icono, 'ico-aviso');
        $('aviso-titulo').textContent = a.titulo;
        $('aviso-texto').textContent = a.texto;
        $('aviso').classList.toggle('mal', a.mal);
        $('overlay').classList.add('on');
    }
    $('aviso-cerrar').addEventListener('click', () => { $('overlay').classList.remove('on'); setTimeout(mostrarAviso, 150); });
    function toast(texto) {
        const t = document.createElement('div');
        t.className = 'toast';
        t.textContent = texto;
        $('toasts').appendChild(t);
        setTimeout(() => t.remove(), 4500);
    }
    // La bolita nace fuera de pantalla (arriba a la derecha), cruza en arco girando y cae en su recuadro.
    // Nunca pasa por el centro ni se agranda, así no tapa las cartas.
    const reducido = matchMedia('(prefers-reduced-motion: reduce)').matches;
    function bolon(n) {
        const destino = $('bola-actual');
        const r = destino.getBoundingClientRect();
        destino.classList.add('esperando');           // oculta el número nuevo hasta que aterrice
        const b = $('bolon');
        b.querySelector('.l').textContent = letraDe(n);
        b.querySelector('.n').textContent = n;
        b.style.width = b.style.height = r.width + 'px';
        b.style.fontSize = (r.width / 130) + 'rem';
        const aterrizar = () => {
            destino.classList.remove('esperando');
            destino.classList.remove('aterriza'); void destino.offsetWidth; destino.classList.add('aterriza');
            b.style.opacity = 0;
        };
        if (!b.animate) { aterrizar(); return; }
        const x1 = r.left, y1 = r.top;                       // destino
        const x0 = innerWidth + 40, y0 = -r.height - 40;     // fuera de pantalla, arriba a la derecha
        const xm = x1 + (x0 - x1) * 0.45, ym = Math.min(y1, 80) - 90;  // punto alto del arco
        b.style.opacity = 1;
        const anim = b.animate([
            { transform: `translate(${x0}px, ${y0}px) rotate(260deg) scale(0.55)`, opacity: 0.2 },
            { transform: `translate(${xm}px, ${ym}px) rotate(120deg) scale(0.8)`, opacity: 1, offset: 0.45 },
            { transform: `translate(${x1}px, ${y1}px) rotate(0deg) scale(1)`, opacity: 1 },
        ].map(k => reducido ? { ...k, transform: k.transform.replace(/rotate\([^)]*\)/, 'rotate(0deg)') } : k),
           { duration: reducido ? 480 : 820, easing: 'cubic-bezier(0.45, 0.05, 0.35, 1)' });
        anim.onfinish = aterrizar;
    }

    // ---------- Cartones del jugador ----------
    const claveMarcas = serial => `b75:m:${S ? S.partida_id : 0}:${serial}`;
    function cargarMarcas() {
        marcas = {};
        for (const c of cartones) marcas[c.serial] = new Set(leerLS(claveMarcas(c.serial), []));
    }
    function guardarMarcas(serial) { guardarLS(claveMarcas(serial), [...marcas[serial]]); }

    async function cargarCartones() {
        if (!window.LOGUEADO) return;
        const r = await fetch('/api/mis-cartas');
        if (!r.ok) return;
        const j = await r.json();
        cartones = j.cartas || [];
        const cont = $('cartones');
        cont.innerHTML = '';
        $('sin-cartones').style.display = cartones.length ? 'none' : 'block';
        cargarMarcas();
        cartones.forEach((c, k) => c.orden = k);
        for (const c of cartones) {
            const el = crearCarton(c, { onClick: (n, celda) => alternarMarca(c.serial, n, celda) });
            const btn = document.createElement('button');
            btn.className = 'btn-bingo';
            btn.type = 'button';
            btn.textContent = '¡BINGO!';
            btn.addEventListener('click', () => cantarBingo(c.serial, btn));
            el.appendChild(btn);
            cont.appendChild(el);
        }
        pintarCartones();
    }

    function alternarMarca(serial, n, celda) {
        const set = marcas[serial];
        if (set.has(n)) set.delete(n); else set.add(n);
        celda.classList.toggle('marcada', set.has(n));
        guardarMarcas(serial);
    }

    async function cantarBingo(serial, btn) {
        btn.disabled = true;
        const j = await postJSON('/api/bingo', { serial, marcas: [...(marcas[serial] || [])] });
        btn.disabled = false;
        if (j.gano) aviso('trofeo', j.titulo, j.mensaje);
        else aviso('no', j.titulo || '¡Todavía no!', j.mensaje || 'No se pudo validar.', true);
    }

    // Premios que este cartón todavía puede ganar (abiertos y no ganados ya por él)
    function premiosPara(serial) {
        return S.premios.filter(p => p.estado !== 'cerrado' && !(p.ganadores || []).some(g => g.serial === serial));
    }

    function pintarCartones() {
        if (!S || !cartones.length) return;
        const bolas = new Set(S.bolas);
        const activo = S.estado === 'jugando' || S.estado === 'pausa';
        // Figura que se dibuja en las cartas: la primera figura que siga abierta
        // Figuras con forma (Bingo Figura, Figura 2, Acumulado y Bingo 12 con forma) que siguen abiertas
        const figurasAbiertas = S.premios.filter(p => p.mask && (p.tipo === 'figura' || p.tipo === 'doce') && p.estado !== 'cerrado'
            && !(p.limite && S.bolas.length > p.limite));
        const turno = Math.floor(Date.now() / 3500);
        document.querySelectorAll('#cartones .carton').forEach(el => {
            const c = cartones.find(x => x.serial === el.dataset.serial);
            const set = marcas[c.serial];
            if (autoMarcar) {
                let cambio = false;
                for (const n of c.numeros) if (n && bolas.has(n) && !set.has(n)) { set.add(n); cambio = true; }
                if (cambio) guardarMarcas(c.serial);
            }
            el.classList.toggle('mostrar-figura', verFigura);
            // Qué figura dibujar en ESTA carta: si alguna está a pique (le faltan 1 o 2), predomina;
            // si hay varias a pique, se alternan entre ellas; si ninguna, se alternan todas.
            const candidatas = figurasAbiertas.filter(p => !(p.ganadores || []).some(g => g.serial === c.serial))
                .map(p => ({ p, f: progreso(c.numeros, bolas, p).faltan }));
            let lista = candidatas;
            const minF = Math.min(...candidatas.map(x => x.f));
            if (candidatas.length && minF <= 2) lista = candidatas.filter(x => x.f === minF);
            const elegida = lista.length ? lista[turno % lista.length].p : null;
            const mascara = new Set(elegida ? elegida.mask : []);
            let tag = el.querySelector('.fig-tag');
            if (!tag) { tag = document.createElement('div'); tag.className = 'fig-tag'; el.querySelector('.carton-top').after(tag); }
            tag.hidden = !(verFigura && elegida);
            if (elegida) {
                const aPique = candidatas.length && minF <= 2;
                tag.innerHTML = `<span class="ft-nom">${elegida.nombre}${elegida.figura ? ' · ' + elegida.figura : ''}</span>`
                    + (candidatas.length > 1 ? `<span class="ft-n">${aPique ? 'a pique' : 'alternando ' + candidatas.length}</span>` : '');
                tag.classList.toggle('pique', !!aPique);
            }
            el.querySelectorAll('.casilla').forEach(cel => {
                const n = Number(cel.dataset.n || 0);
                const i = Number(cel.dataset.i), r = Math.floor(i / 5), col = i % 5;
                const en = mascara.has(i);
                cel.classList.toggle('figura', en);
                // Puentes que unen la casilla con su vecina de la derecha / de abajo si también es figura
                cel.classList.toggle('cr', en && col < 4 && mascara.has(i + 1));
                cel.classList.toggle('cb', en && r < 4 && mascara.has(i + 5));
                if (!n) return;
                cel.classList.toggle('salio', bolas.has(n));
                cel.classList.toggle('marcada', set.has(n));
            });
            const prog = el.querySelector('.prog');
            const btn = el.querySelector('.btn-bingo');
            btn.disabled = !activo;
            const casillas = el.querySelectorAll('.casilla');
            el.classList.remove('a-una', 'a-dos', 'listo');
            prog.classList.remove('caliente');
            casillas.forEach(cel => cel.classList.remove('falta'));
            el.dataset.score = 99;
            if (!activo || !S.bolas.length) { prog.textContent = ''; return; }

            // De todos los premios que puede ganar, el más cercano
            const ganados = S.premios.filter(p => (p.ganadores || []).some(g => g.serial === c.serial)).map(p => p.nombre);
            let mejor = null;
            for (const premio of premiosPara(c.serial)) {
                if (premio.limite && S.bolas.length > premio.limite) continue;
                const p = progreso(c.numeros, bolas, premio);
                if (!mejor || p.faltan < mejor.p.faltan) mejor = { p, premio };
            }
            if (!mejor) { prog.textContent = ganados.length ? `Ganó ${ganados.join(', ')}` : ''; return; }
            const { p, premio } = mejor;
            el.dataset.score = p.faltan;

            if (p.faltan === 0) {
                prog.textContent = `¡Canta BINGO! · ${premio.nombre}`;
                el.classList.add('listo');
            } else if (p.faltan === 1) {
                prog.textContent = `¡A UNA! · ${premio.nombre}`;
                el.classList.add('a-una');
            } else if (p.faltan === 2) {
                prog.textContent = `A dos · ${premio.nombre}`;
                el.classList.add('a-dos');
            } else {
                prog.textContent = `Te faltan ${p.faltan} · ${premio.nombre}`;
            }
            if (ganados.length) prog.textContent = `${ganados.length} premio${ganados.length > 1 ? 's' : ''} ganado${ganados.length > 1 ? 's' : ''} · ` + prog.textContent;
            prog.classList.toggle('caliente', p.faltan <= 1);
            if (p.faltan <= 2) {
                const faltan = new Set(p.faltanIdx);
                casillas.forEach(cel => cel.classList.toggle('falta', faltan.has(Number(cel.dataset.i))));
            }
            const clave = `${S.partida_id}:${premio.id}:${c.serial}`;
            if (p.faltan === 1 && !avisadosAUna.has(clave)) {
                avisadosAUna.add(clave);
                toast(`Tu carta #${c.serial} está a UNA del ${premio.nombre}. ¡Atento!`);
            }
        });
        reordenar();
    }
    const avisadosAUna = new Set();
    setInterval(() => { if (S && cartones.length) pintarCartones(); }, 3500);

    // Reacomoda las cartas: las más cercanas a un bingo suben, con animación de deslizamiento (FLIP)
    function reordenar() {
        const cont = $('cartones');
        if (!cont) return;
        const els = [...cont.children];
        const clave = el => {
            const c = cartones.find(x => x.serial === el.dataset.serial);
            return ordenar ? [Number(el.dataset.score ?? 99), c ? c.orden : 0] : [0, c ? c.orden : 0];
        };
        const nuevo = [...els].sort((a, b) => { const ka = clave(a), kb = clave(b); return ka[0] - kb[0] || ka[1] - kb[1]; });
        if (nuevo.every((el, i) => el === els[i])) return;
        const antes = new Map(els.map(el => [el, el.getBoundingClientRect()]));
        nuevo.forEach(el => cont.appendChild(el));
        nuevo.forEach(el => {
            const a = antes.get(el), d = el.getBoundingClientRect();
            const dx = a.left - d.left, dy = a.top - d.top;
            if (!dx && !dy) return;
            el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: 'none' }],
                       { duration: reducido ? 350 : 600, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' });
            if (dy > 0) { el.classList.remove('sube'); void el.offsetWidth; el.classList.add('sube'); }
        });
    }

    if (window.LOGUEADO) {
        $('auto-marcar').checked = autoMarcar;
        $('ver-figura').checked = verFigura;
        $('auto-marcar').addEventListener('change', e => { autoMarcar = e.target.checked; guardarLS('b75:auto', autoMarcar); pintarCartones(); });
        $('ordenar').checked = ordenar;
        $('ordenar').addEventListener('change', e => { ordenar = e.target.checked; guardarLS('b75:ordenar', ordenar); pintarCartones(); });
        $('ver-figura').addEventListener('change', e => { verFigura = e.target.checked; guardarLS('b75:figura', verFigura); pintarCartones(); });
    }

    // ---------- Pintar estado ----------
    const TEXTO_ESTADO = { sin_partida: 'SIN CANTO', espera: 'POR EMPEZAR', jugando: '● EN VIVO', pausa: '❚❚ EN PAUSA', terminado: 'FINALIZADO' };

    function pintar() {
        const tag = $('estado-tag');
        tag.textContent = TEXTO_ESTADO[S.estado] || S.estado;
        tag.className = 'estado-tag' + (S.estado === 'jugando' ? ' vivo' : S.estado === 'pausa' ? ' pausa' : '');

        // Bola actual + últimas
        const ult = S.bolas[S.bolas.length - 1];
        const ba = $('bola-actual');
        ba.classList.toggle('vacia', !ult);
        ba.querySelector('.l').textContent = ult ? letraDe(ult) : '·';
        ba.querySelector('.n').textContent = ult || '--';
        $('ultimas').innerHTML = S.bolas.slice(-6, -1).reverse().map(n => `<div class="bolita">${n}</div>`).join('');
        $('cant-bolas').textContent = `${S.bolas.length} / 75 bolas`;

        // Tablero
        const set = new Set(S.bolas);
        for (let n = 1; n <= 75; n++) {
            const c = $('t-' + n);
            c.classList.toggle('salio', set.has(n));
            c.classList.toggle('ultima', n === ult);
        }

        // Panel de figuras: con canto activo lo maneja la rotación (rotarPanel); si no, vista fija
        const activo = ['espera', 'jugando', 'pausa'].includes(S.estado);
        if (!activo) {
            $('premio-etiqueta').textContent = 'FIGURA DEL CANTO';
            $('premio-nombre').textContent = S.estado === 'terminado' ? 'Canto finalizado' : 'Próximamente';
            $('premio-desc').textContent = S.estado === 'terminado' ? (S.motivo_fin || '') : 'Aún no hay un canto programado';
            pintarMini($('premio-mini'), S.estado === 'terminado' ? S.figura.mask : []);
            $('premio-patron').textContent = '';
            $('premio-puntos').innerHTML = '';
        }

        // Lista de premios (todos abiertos a la vez)
        $('lista-premios').innerHTML = S.premios.map((x, i) => {
            const gan = x.ganadores || [];
            const quienes = gan.map(gn => `@${gn.usuario} (#${gn.serial})`).join(', ');
            let estado = 'Pendiente';
            if (x.estado === 'cerrado') estado = ico('trofeo') + ' ' + quienes;
            else if (x.estado === 'ganado') estado = `${ico('trofeo')} ${quienes} · empates hasta la próxima bola`;
            else if (S.estado === 'jugando') estado = 'En juego';
            else if (S.estado === 'pausa') estado = 'En pausa';
            const nombre = x.figura && x.mask ? `${x.nombre} · ${x.figura}` : x.nombre;
            const cls = gan.length ? 'ganado' : (activo ? 'actual' : '');
            return `<div class="premio-item ${cls}"><div class="num">${i + 1}</div><div><div class="t">${nombre}</div><div class="s">${estado}</div></div></div>`;
        }).join('');

        // Contador a la próxima bola
        proximaAt = S.proxima_en != null ? Date.now() + S.proxima_en * 1000 : null;
        pintarCartones();
    }

    // ---------- Rotación del panel: pasa rápido por los bingos que siguen abiertos ----------
    const DOCE_EJEMPLOS = [
        ['Dos líneas + 2', [0, 1, 2, 3, 4, 20, 21, 22, 23, 24, 11, 13]],
        ['Columnas B y O + 2', [0, 5, 10, 15, 20, 4, 9, 14, 19, 24, 7, 17]],
        ['Rombo', [2, 6, 7, 8, 10, 11, 13, 14, 16, 17, 18, 22]],
        ['Marco parcial', [0, 1, 2, 3, 4, 5, 9, 10, 14, 15, 19, 20]],
    ];
    let colaPanel = [], offRapido = 0, offDoce = 0;
    function secuenciaPanel() {
        const pasos = [];
        for (const p of S.premios.filter(x => x.estado !== 'cerrado')) {
            if (p.tipo === 'rapido') for (let k = 0; k < 4; k++) {
                const [nombre, idxs] = PATRONES_RAPIDO[offRapido++ % PATRONES_RAPIDO.length];
                pasos.push({ id: p.id, titulo: p.nombre, sub: nombre, mask: idxs, ms: 1500 });
            } else if (p.tipo === 'doce' && !p.mask) for (let k = 0; k < 2; k++) {
                const [nombre, idxs] = DOCE_EJEMPLOS[offDoce++ % DOCE_EJEMPLOS.length];
                pasos.push({ id: p.id, titulo: p.nombre, sub: 'Ejemplo: ' + nombre, mask: idxs, ms: 1500 });
            } else if (p.tipo === 'lleno') pasos.push({ id: p.id, titulo: p.nombre, sub: 'Los 24 números', mask: [...Array(25).keys()], ms: 1600 });
            else pasos.push({ id: p.id, titulo: p.nombre, sub: p.limite ? `${p.figura} · hasta la bola ${p.limite}` : p.figura,
                              mask: p.mask, ms: 2500 });
        }
        return pasos;
    }
    function rotarPanel() {
        if (!S || !['espera', 'jugando', 'pausa'].includes(S.estado)) { setTimeout(rotarPanel, 800); return; }
        if (!colaPanel.length) colaPanel = secuenciaPanel();
        // si el premio del paso ya se cerró, se salta
        while (colaPanel.length && (S.premios.find(p => p.id === colaPanel[0].id) || {}).estado === 'cerrado') colaPanel.shift();
        const paso = colaPanel.shift();
        if (!paso) { setTimeout(rotarPanel, 800); return; }
        const abiertos = S.premios.filter(x => x.estado !== 'cerrado');
        $('premio-etiqueta').textContent = `AHORA SE JUEGA · ${abiertos.length} PREMIO${abiertos.length === 1 ? '' : 'S'}`;
        $('premio-nombre').textContent = paso.titulo;
        $('premio-desc').textContent = '';
        $('premio-patron').textContent = paso.sub;
        pintarMini($('premio-mini'), paso.mask);
        $('premio-puntos').innerHTML = abiertos.map(p => `<span class="${p.id === paso.id ? 'on' : ''}" title="${p.nombre}"></span>`).join('');
        setTimeout(rotarPanel, paso.ms);
    }
    rotarPanel();

    setInterval(() => {
        const barra = $('barra');
        if (!S) return;
        if (S.estado === 'jugando' && proximaAt) {
            const resta = Math.max(0, (proximaAt - Date.now()) / 1000);
            $('contador').textContent = resta > 0.3 ? `Próxima bola en ${Math.ceil(resta)} s` : 'Sacando bola…';
            barra.style.width = `${100 - (resta / S.intervalo) * 100}%`;
        } else {
            barra.style.width = '0%';
            $('contador').textContent = {
                sin_partida: 'Esperando el próximo canto', espera: 'El canto empieza pronto',
                pausa: 'Canto en pausa', terminado: 'Canto finalizado',
            }[S.estado] || '';
        }
    }, 250);

    // ---------- Eventos en vivo ----------
    const NOMBRE_PREMIO = id => (S.premios.find(p => p.id === id) || {}).nombre || id;
    function procesarEventos() {
        const nuevos = S.eventos.filter(e => e.id > ultimoEvento);
        for (const e of nuevos) {
            if (e.partida_id !== S.partida_id) continue;
            if (e.tipo === 'bola') { bolon(e.numero); hablar(String(e.numero)); }
            else if (e.tipo === 'ganador' && e.usuario !== window.ALIAS) {
                aviso('trofeo', `¡${NOMBRE_PREMIO(e.premio)}!`, `@${e.usuario} lo cantó con el cartón #${e.serial} (${e.patron}).`);
            }
            else if (e.tipo === 'acumulado_no_salio') toast(`El Acumulado no salió en ${e.limite} bolas: ¡crece para el próximo canto!`);
            else if (e.tipo === 'cerrado') toast(`${NOMBRE_PREMIO(e.premio)} cerrado. ¡Seguimos con los demás!`);
            else if (e.tipo === 'inicio') toast('¡Comienza el canto! Mucha suerte');
            else if (e.tipo === 'pausa') toast('Canto en pausa');
            else if (e.tipo === 'reanuda') toast('¡Seguimos cantando!');
            else if (e.tipo === 'nueva') toast(`Nuevo canto listo · Figura: ${e.figura}`);
            else if (e.tipo === 'fin') aviso('bandera', 'Fin del canto', e.motivo || '');
        }
        if (S.eventos.length) ultimoEvento = Math.max(ultimoEvento, ...S.eventos.map(e => e.id));
    }

    function aplicar(nuevo) {
        const cambioPartida = !S || S.partida_id !== nuevo.partida_id;
        S = nuevo;
        document.body.classList.toggle('en-vivo', S.estado === 'jugando');
        if (ultimoEvento === null) ultimoEvento = S.eventos.length ? Math.max(...S.eventos.map(e => e.id)) : 0;
        if (cambioPartida && cartones.length) { cargarMarcas(); }
        pintar();
        procesarEventos();
    }

    function conectar() {
        const es = new EventSource('/stream');
        es.onmessage = ev => aplicar(JSON.parse(ev.data));
        es.onerror = () => {
            const tag = $('estado-tag');
            tag.textContent = 'RECONECTANDO…';
            tag.className = 'estado-tag';
        };
    }

    fetch('/api/estado').then(r => r.json()).then(j => { aplicar(j); return cargarCartones(); }).then(conectar);
})();
