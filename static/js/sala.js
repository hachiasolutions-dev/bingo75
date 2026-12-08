// Sala en vivo: recibe el estado del canto por Server-Sent Events y pinta todo.
(() => {
    const $ = id => document.getElementById(id);
    let S = null;                 // último estado recibido
    let recibidoEn = 0;           // Date.now() del último estado
    let ultimoEvento = null;      // id del último evento procesado
    let cartones = [];
    let modoCartas = 'proximo';   // 'jugando' (cartas del canto en curso) o 'proximo'
    let marcas = {};              // serial -> Set(números marcados)
    let proximaAt = null;
    let sonido = leerLS('b75:sonido', false);
    let modoJuego = 'auto';       // auto · cartas (marca en cada carta) · tablero (marca en el tablero y se refleja en las cartas)
    let marcasTablero = new Set();
    let verFigura = leerLS('b75:figura', true);
    let ordenar = leerLS('b75:ordenar', true);   // cartas más cercanas al bingo, primero
    let vista = leerLS('b75:vista', innerWidth < 760 ? 2 : 0);   // 1, 2, 4 o 0 (todas)
    let vistaPrevia = vista === 1 ? 0 : vista;
    let pagina = 0;
    const RESULTADOS_SEG = 180;   // al terminar, los resultados se ven 3 minutos y luego se limpia el tablero
    const reducido = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const colorDe = s => s.startsWith('AZ-') ? 'azul' : s.startsWith('R-') ? 'roja' : 'amarilla';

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
    const ICO_VOZ_ON = '<svg class="ico-in" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M19 5a9 9 0 0 1 0 14"/></svg>';
    const ICO_VOZ_OFF = '<svg class="ico-in" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="23" y1="9" x2="17" y2="15"/><line x1="17" y1="9" x2="23" y2="15"/></svg>';
    function pintarSonido() {
        $('btn-sonido').innerHTML = (sonido ? ICO_VOZ_ON + ' Voz: ON' : ICO_VOZ_OFF + ' Voz: OFF');
        $('btn-sonido').classList.toggle('on', sonido);
    }
    $('btn-sonido').addEventListener('click', () => { sonido = !sonido; guardarLS('b75:sonido', sonido); pintarSonido(); });
    if ($('btn-como-75')) {
        $('btn-como-75').addEventListener('click', () => $('modal-como-75').classList.add('on'));
        $('modal-como-75').addEventListener('click', e => { if (e.target.id === 'modal-como-75') e.currentTarget.classList.remove('on'); });
    }
    if ($('btn-probar-sonido')) {
        $('btn-probar-sonido').addEventListener('click', () => {
            if (!sonido) { sonido = true; guardarLS('b75:sonido', true); pintarSonido(); }
            const muestra = (S && S.bolas && S.bolas.length) ? S.bolas[S.bolas.length - 1] : 75;
            const a = new Audio(`/static/audio/${muestra}.mp3`);
            a.play().then(() => toast(`Probando voz (${etiqueta(muestra)})`)).catch(() => toast('Sube el volumen del teléfono para escuchar el canto.'));
        });
    }
    pintarSonido();

    // ---------- Vibración suave (teléfonos) y Wake Lock (pantalla despierta) ----------
    function vibrar(patron) { try { if (navigator.vibrate) navigator.vibrate(patron); } catch (e) { } }
    let wakeLock = null;
    async function actualizarWakeLock() {
        const quiere = !!(S && S.estado === 'jugando' && !document.hidden);
        if (quiere && !wakeLock && 'wakeLock' in navigator) {
            try { wakeLock = await navigator.wakeLock.request('screen'); wakeLock.addEventListener('release', () => { wakeLock = null; }); } catch (e) { }
        } else if (!quiere && wakeLock) {
            try { await wakeLock.release(); } catch (e) { } wakeLock = null;
        }
    }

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
    const toast = avisoToast;

    // La bolita nace fuera de pantalla (arriba a la derecha), cruza en arco girando y cae en su recuadro.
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
        const x1 = r.left, y1 = r.top;
        const x0 = innerWidth + 40, y0 = -r.height - 40;
        const xm = x1 + (x0 - x1) * 0.45, ym = Math.min(y1, 80) - 90;
        b.style.opacity = 1;
        const anim = b.animate([
            { transform: `translate(${x0}px, ${y0}px) rotate(260deg) scale(0.55)`, opacity: 0.2 },
            { transform: `translate(${xm}px, ${ym}px) rotate(120deg) scale(0.8)`, opacity: 1, offset: 0.45 },
            { transform: `translate(${x1}px, ${y1}px) rotate(0deg) scale(1)`, opacity: 1 },
        ].map(k => reducido ? { ...k, transform: k.transform.replace(/rotate\([^)]*\)/, 'rotate(0deg)') } : k),
           { duration: reducido ? 480 : 820, easing: 'cubic-bezier(0.45, 0.05, 0.35, 1)' });
        anim.onfinish = aterrizar;
    }

    // ---------- Cartas del jugador ----------
    const claveMarcas = serial => `b75:m:${S ? S.partida_id : 0}:${serial}`;
    function cargarMarcas() {
        marcas = {};
        for (const c of cartones) marcas[c.serial] = new Set(leerLS(claveMarcas(c.serial), []));
    }
    function guardarMarcas(serial) { guardarLS(claveMarcas(serial), [...marcas[serial]]); }

    let cargando = false;
    async function cargarCartones() {
        if (!window.LOGUEADO || cargando) return;
        cargando = true;
        try {
            const r = await fetch('/api/mis-cartas');
            if (!r.ok) return;
            const j = await r.json();
            cartones = j.cartas || [];
            modoCartas = j.modo;
            modoJuego = j.modo_juego || 'auto';
        } finally { cargando = false; }
        $('titulo-cartas').textContent = modoCartas === 'jugando' ? 'MIS CARTAS EN JUEGO' : (cartones.length ? 'MIS CARTAS PARA EL PRÓXIMO CANTO' : 'MIS CARTAS');
        const cont = $('cartones');
        cont.innerHTML = '';
        $('sin-cartones').style.display = cartones.length ? 'none' : 'block';
        cargarMarcas();
        pintarModo();
        cartones.forEach((c, k) => c.orden = k);
        for (const c of cartones) {
            const el = crearCarton(c, { onClick: (n, celda) => alternarMarca(c.serial, n, celda), onVer: verGrande });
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
        if (modoJuego === 'auto') { toast('Estás en modo automático: tus cartas se marcan solas.'); return; }
        if (modoJuego === 'tablero') { toast('Estás en modo tablero: marca los números en el tablero.'); return; }
        const set = marcas[serial];
        if (set.has(n)) set.delete(n); else set.add(n);
        celda.classList.toggle('marcada', set.has(n));
        if (set.has(n)) { celda.classList.remove('sello'); void celda.offsetWidth; celda.classList.add('sello'); }
        guardarMarcas(serial);
    }

    // ---------- Modo de juego (se guarda en tu cuenta; solo se cambia antes de que empiece el canto) ----------
    const AYUDA_MODO = {
        auto: 'Tus cartas se marcan solas con cada bola.',
        cartas: 'Tú colocas tus chips tocando los números en cada carta.',
        tablero: 'Tocas el número en el tablero y se marca en todas tus cartas.',
    };
    const enCanto = () => S && (S.estado === 'jugando' || S.estado === 'pausa');
    function pintarModo() {
        if (!window.LOGUEADO) return;
        document.querySelectorAll('#seg-modo [data-modo]').forEach(b => b.classList.toggle('on', b.dataset.modo === modoJuego));
        const bloq = enCanto();
        $('modo-ayuda').innerHTML = AYUDA_MODO[modoJuego] + ' Queda guardado y puedes cambiarlo cuando quieras.';
        document.body.classList.toggle('modo-tablero', modoJuego === 'tablero');
        $('aviso-tablero').hidden = !(modoJuego === 'tablero' && modoCartas === 'jugando' && bloq);
    }
    const claveTablero = () => `b75:mt:${S ? S.partida_id : 0}`;
    function cargarTablero() { marcasTablero = new Set(leerLS(claveTablero(), [])); }
    if (window.LOGUEADO) {
        $('seg-modo').addEventListener('click', async e => {
            const b = e.target.closest('[data-modo]'); if (!b || b.dataset.modo === modoJuego) return;
            const j = await postJSON('/api/modo', { modo: b.dataset.modo });
            if (!j.ok) { toast(j.mensaje || 'No se pudo cambiar'); return; }
            modoJuego = j.modo; pintarModo(); pintarCartones();
            toast(`Modo de juego: ${b.textContent}. ${AYUDA_MODO[modoJuego]}`);
        });
        // Modo tablero: tocar un número que ya salió lo marca (o desmarca) en todas las cartas
        $('tablero').addEventListener('click', e => {
            const c = e.target.closest('.celda-t'); if (!c || modoJuego !== 'tablero' || modoCartas !== 'jugando' || !enCanto()) return;
            const n = Number(c.textContent);
            if (!S.bolas.includes(n)) { toast(`El ${etiqueta(n)} todavía no ha salido.`); return; }
            const marcar = !marcasTablero.has(n);
            if (marcar) marcasTablero.add(n); else marcasTablero.delete(n);
            guardarLS(claveTablero(), [...marcasTablero]);
            for (const carta of cartones) if (carta.numeros.includes(n)) {
                const set = marcas[carta.serial];
                if (marcar) set.add(n); else set.delete(n);
                guardarMarcas(carta.serial);
                const cel = document.querySelector(`#cartones .carton[data-serial="${carta.serial}"] .casilla[data-n="${n}"]`);
                if (cel && marcar) { cel.classList.remove('sello'); void cel.offsetWidth; cel.classList.add('sello'); }
            }
            c.classList.toggle('marcada-t', marcar);
            pintarCartones();
        });
    }

    async function cantarBingo(serial, btn) {
        btn.disabled = true;
        const j = await postJSON('/api/bingo', { serial, marcas: [...(marcas[serial] || [])] });
        btn.disabled = false;
        if (j.gano) toast(`${j.titulo} ${j.mensaje} Verificando…`);
        else aviso('no', j.titulo || '¡Todavía no!', j.mensaje || 'No se pudo validar.', true);
    }

    // Premios que esta carta todavía puede ganar (abiertos y no ganados ya por ella)
    function premiosPara(serial) {
        return S.premios.filter(p => p.estado !== 'cerrado' && !(p.ganadores || []).some(g => g.serial === serial));
    }

    function pintarCartones() {
        if (!S || !cartones.length) { aplicarVista(); return; }
        const bolas = new Set(modoCartas === 'jugando' ? S.bolas : []);
        const activo = modoCartas === 'jugando' && (S.estado === 'jugando' || S.estado === 'pausa');
        // Figuras con forma (Bingo Figura, Figura 2, Acumulado y Bingo 12 con forma) que siguen abiertas
        const conCanto = ['espera', 'jugando', 'pausa'].includes(S.estado);
        const figurasAbiertas = conCanto ? S.premios.filter(p => p.mask && (p.tipo === 'figura' || p.tipo === 'doce') && p.estado !== 'cerrado'
            && !(p.limite && S.bolas.length > p.limite)) : [];
        const ahora = Date.now();
        document.querySelectorAll('#cartones .carton').forEach(el => {
            const c = cartones.find(x => x.serial === el.dataset.serial);
            const set = marcas[c.serial];
            if (modoJuego === 'auto' && activo) {
                let cambio = false;
                for (const n of c.numeros) if (n && bolas.has(n) && !set.has(n)) { set.add(n); cambio = true; }
                if (cambio) guardarMarcas(c.serial);
            }
            el.classList.toggle('mostrar-figura', verFigura);
            // Figura a dibujar: si está a pique (le falta 1) con UNA figura, queda fija en esa;
            // a pique con varias, se alternan cada 2 s solo entre ellas; si no, se alternan todas.
            const candidatas = figurasAbiertas.filter(p => !(p.ganadores || []).some(g => g.serial === c.serial))
                .map(p => ({ p, f: progreso(c.numeros, bolas, p).faltan }));
            const piques = activo ? candidatas.filter(x => x.f <= 1) : [];
            let elegida = null;
            if (piques.length === 1) elegida = piques[0].p;
            else if (piques.length > 1) elegida = piques[Math.floor(ahora / 2000) % piques.length].p;
            else if (candidatas.length) elegida = candidatas[Math.floor(ahora / 3500) % candidatas.length].p;
            const mascara = new Set(elegida ? elegida.mask : []);
            let tag = el.querySelector('.fig-tag');
            if (!tag) { tag = document.createElement('div'); tag.className = 'fig-tag'; el.querySelector('.carton-top').after(tag); }
            tag.hidden = !(verFigura && elegida);
            if (elegida) {
                tag.innerHTML = `<span class="ft-nom">${escHTML(elegida.nombre)}${elegida.figura ? ' · ' + escHTML(elegida.figura) : ''}</span>`
                    + (piques.length ? `<span class="ft-n">${ico('fuego')} a pique${piques.length > 1 ? ' · ' + piques.length + ' figuras' : ''}</span>`
                        : candidatas.length > 1 ? `<span class="ft-n">alternando ${candidatas.length}</span>` : '');
                tag.classList.toggle('pique', piques.length > 0);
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
            btn.hidden = modoCartas !== 'jugando';
            const casillas = el.querySelectorAll('.casilla');
            el.classList.remove('pique', 'a-dos', 'listo', 'a-una');
            prog.classList.remove('caliente');
            casillas.forEach(cel => cel.classList.remove('falta'));
            el.dataset.score = 99;
            if (!activo || !S.bolas.length) { prog.textContent = modoCartas === 'proximo' ? 'Próximo canto' : ''; return; }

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
                prog.textContent = `¡A PIQUE! · ${premio.nombre}`;
                el.classList.add('pique');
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
            if (p.faltan === 1 && !avisadosAPique.has(clave)) {
                avisadosAPique.add(clave);
                vibrar([80, 60, 80]);
                toast(`Tu carta ${c.serial} está A PIQUE del ${premio.nombre}. ¡Atento!`);
            } else if (p.faltan === 0 && !avisadosBingo.has(clave)) {
                avisadosBingo.add(clave);
                vibrar([120, 60, 120, 60, 180]);
            }
        });
        reordenar();
        aplicarVista();
    }
    const avisadosAPique = new Set();
    const avisadosBingo = new Set();
    // Solo alterna la figura dibujada cuando hay 2+ figuras abiertas (evita recalcular y reordenar todo cada segundo en móviles)
    function rotarFigurasEnCartas() {
        if (!S || !cartones.length || !verFigura) return;
        const conCanto = ['espera', 'jugando', 'pausa'].includes(S.estado);
        const figurasAbiertas = conCanto ? S.premios.filter(p => p.mask && (p.tipo === 'figura' || p.tipo === 'doce') && p.estado !== 'cerrado'
            && !(p.limite && S.bolas.length > p.limite)) : [];
        if (figurasAbiertas.length <= 1) return;
        const bolas = new Set(modoCartas === 'jugando' ? S.bolas : []);
        const activo = modoCartas === 'jugando' && (S.estado === 'jugando' || S.estado === 'pausa');
        const ahora = Date.now();
        document.querySelectorAll('#cartones .carton:not(.oculta)').forEach(el => {
            const c = cartones.find(x => x.serial === el.dataset.serial);
            if (!c) return;
            const candidatas = figurasAbiertas.filter(p => !(p.ganadores || []).some(g => g.serial === c.serial))
                .map(p => ({ p, f: progreso(c.numeros, bolas, p).faltan }));
            const piques = activo ? candidatas.filter(x => x.f <= 1) : [];
            let elegida = null;
            if (piques.length === 1) elegida = piques[0].p;
            else if (piques.length > 1) elegida = piques[Math.floor(ahora / 2000) % piques.length].p;
            else if (candidatas.length) elegida = candidatas[Math.floor(ahora / 3500) % candidatas.length].p;
            if (!elegida || el.dataset.figId === elegida.id) return;
            el.dataset.figId = elegida.id;
            const mascara = new Set(elegida.mask);
            const tag = el.querySelector('.fig-tag');
            if (tag) {
                tag.innerHTML = `<span class="ft-nom">${escHTML(elegida.nombre)}${elegida.figura ? ' · ' + escHTML(elegida.figura) : ''}</span>`
                    + (piques.length ? `<span class="ft-n">${ico('fuego')} a pique${piques.length > 1 ? ' · ' + piques.length + ' figuras' : ''}</span>`
                        : candidatas.length > 1 ? `<span class="ft-n">alternando ${candidatas.length}</span>` : '');
                tag.classList.toggle('pique', piques.length > 0);
            }
            el.querySelectorAll('.casilla').forEach(cel => {
                const i = Number(cel.dataset.i), r = Math.floor(i / 5), col = i % 5;
                const en = mascara.has(i);
                cel.classList.toggle('figura', en);
                cel.classList.toggle('cr', en && col < 4 && mascara.has(i + 1));
                cel.classList.toggle('cb', en && r < 4 && mascara.has(i + 5));
            });
        });
    }
    setInterval(rotarFigurasEnCartas, 1000);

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
            if ((!dx && !dy) || !a.width || !d.width) return;
            el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: 'none' }],
                       { duration: reducido ? 350 : 600, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' });
            if (dy > 0) { el.classList.remove('sube'); void el.offsetWidth; el.classList.add('sube'); }
        });
    }

    // ---------- Vistas: 1, 2, 4 cartas por pantalla o todas ----------
    function aplicarVista() {
        const cont = $('cartones');
        if (!cont) return;
        cont.className = 'cartones-grid' + (vista ? ' v-' + vista : '');
        document.querySelectorAll('#vistas button').forEach(b => b.classList.toggle('on', Number(b.dataset.v) === vista));
        const els = [...cont.children];
        const porPag = vista || els.length || 1;
        const paginas = Math.max(1, Math.ceil(els.length / porPag));
        pagina = Math.min(pagina, paginas - 1);
        els.forEach((el, i) => el.classList.toggle('oculta', !!vista && Math.floor(i / porPag) !== pagina));
        els.forEach(el => { const b = el.querySelector('.btn-ver'); if (b) { b.innerHTML = ico(vista === 1 ? 'contraer' : 'expandir'); b.title = vista === 1 ? 'Volver a ver varias' : 'Ver esta carta en grande'; } });
        const pag = $('paginador');
        pag.hidden = !vista || paginas <= 1;
        if (!pag.hidden) {
            $('pag-puntos').innerHTML = paginas <= 12 ? [...Array(paginas).keys()].map(k => `<span class="${k === pagina ? 'on' : ''}" data-p="${k}"></span>`).join('') : '';
            $('pag-txt').textContent = `${pagina + 1} / ${paginas}`;
            $('pag-ant').disabled = pagina === 0;
            $('pag-sig').disabled = pagina >= paginas - 1;
        }
    }
    function irPagina(p, dir) {
        const cont = $('cartones');
        pagina = Math.max(0, p);
        aplicarVista();
        if (!reducido) { cont.style.setProperty('--dx', (dir || 1) * 30 + 'px'); cont.classList.remove('desliza'); void cont.offsetWidth; cont.classList.add('desliza'); }
    }
    function verGrande(el) {
        const els = [...$('cartones').children];
        const idx = els.indexOf(el);
        if (vista === 1) {   // volver a la vista anterior, en la página donde está esta carta
            vista = vistaPrevia || 0;
            pagina = vista ? Math.floor(idx / vista) : 0;
        } else {
            vistaPrevia = vista;
            vista = 1;
            pagina = idx;
        }
        guardarLS('b75:vista', vista);
        aplicarVista();
        el.scrollIntoView({ block: 'nearest', behavior: reducido ? 'auto' : 'smooth' });
    }

    if (window.LOGUEADO) {
        document.querySelectorAll('#vistas .v-ico').forEach(s => s.innerHTML = ico(s.dataset.i));
        $('vistas').addEventListener('click', e => {
            const b = e.target.closest('[data-v]'); if (!b) return;
            vista = Number(b.dataset.v); if (vista !== 1) vistaPrevia = vista;
            pagina = 0; guardarLS('b75:vista', vista); aplicarVista();
        });
        $('pag-ant').innerHTML = ico('izq'); $('pag-sig').innerHTML = ico('der');
        $('pag-ant').addEventListener('click', () => irPagina(pagina - 1, -1));
        $('pag-sig').addEventListener('click', () => irPagina(pagina + 1, 1));
        $('pag-puntos').addEventListener('click', e => { const s = e.target.closest('[data-p]'); if (s) irPagina(Number(s.dataset.p), Number(s.dataset.p) > pagina ? 1 : -1); });
        // Deslizar con el dedo para pasar de página (sin interferir al marcar)
        let tx = null, ty = 0;
        $('cartones').addEventListener('touchstart', e => { tx = e.touches[0].clientX; ty = e.touches[0].clientY; }, { passive: true });
        $('cartones').addEventListener('touchend', e => {
            if (tx === null || !vista) return;
            const dx = e.changedTouches[0].clientX - tx, dy = e.changedTouches[0].clientY - ty;
            tx = null;
            if (Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5) irPagina(pagina + (dx < 0 ? 1 : -1), dx < 0 ? 1 : -1);
        }, { passive: true });
        $('ver-figura').checked = verFigura;
        $('ordenar').checked = ordenar;
        $('ordenar').addEventListener('change', e => { ordenar = e.target.checked; guardarLS('b75:ordenar', ordenar); pintarCartones(); });
        $('ver-figura').addEventListener('change', e => { verFigura = e.target.checked; guardarLS('b75:figura', verFigura); pintarCartones(); });
    }

    // ---------- Pintar estado ----------
    const TEXTO_ESTADO = { sin_partida: 'EN ESPERA', espera: 'POR EMPEZAR', jugando: '● EN VIVO', pausa: '❚❚ EN PAUSA', terminado: 'FINALIZADO' };
    const finHace = () => S.fin_hace == null ? null : S.fin_hace + (Date.now() - recibidoEn) / 1000;
    function modo() {
        if (S.estado === 'jugando' || S.estado === 'pausa') return 'vivo';
        if (S.estado === 'terminado' && finHace() !== null && finHace() < RESULTADOS_SEG) return 'resultados';
        return 'espera';
    }

    function pintar() {
        const m = modo();
        document.body.classList.toggle('modo-espera', m === 'espera');
        const tag = $('estado-tag');
        tag.textContent = m === 'espera' && S.estado !== 'espera' ? 'EN ESPERA' : (TEXTO_ESTADO[S.estado] || S.estado);
        tag.className = 'estado-tag' + (S.estado === 'jugando' ? ' vivo' : S.estado === 'pausa' ? ' pausa' : m === 'espera' ? ' espera' : '');

        // En espera el tablero queda limpio: sin bolas
        const bolasVis = m === 'espera' ? [] : S.bolas;
        const ult = bolasVis[bolasVis.length - 1];
        const ba = $('bola-actual');
        ba.classList.toggle('vacia', !ult);
        ba.querySelector('.l').textContent = ult ? letraDe(ult) : '·';
        ba.querySelector('.n').textContent = ult || '--';
        $('ultimas').innerHTML = bolasVis.slice(-6, -1).reverse().map(n => `<div class="bolita"><i>${letraDe(n)}</i><b>${n}</b></div>`).join('');
        $('cant-bolas').textContent = `${bolasVis.length} / 75 bolas`;
        const set = new Set(bolasVis);
        const enTablero = window.LOGUEADO && modoJuego === 'tablero' && m === 'vivo';
        for (let n = 1; n <= 75; n++) {
            const c = $('t-' + n);
            c.classList.toggle('salio', set.has(n));
            c.classList.toggle('ultima', n === ult);
            c.classList.toggle('marcada-t', enTablero && marcasTablero.has(n));
        }
        pintarModo();
        $('sec-tablero').hidden = m === 'espera';
        $('sec-premios').hidden = m === 'espera' && S.estado !== 'espera';
        $('espera').hidden = m !== 'espera';
        $('resultados').hidden = m !== 'resultados';
        if (m === 'espera') pintarEspera();
        if (m === 'resultados') pintarResultados();

        // Panel de figuras: con canto activo lo maneja la rotación (rotarPanel); si no, vista fija
        const activo = ['espera', 'jugando', 'pausa'].includes(S.estado);
        if (!activo) {
            $('premio-etiqueta').textContent = 'FIGURA DEL CANTO';
            $('premio-nombre').textContent = m === 'resultados' ? 'Canto finalizado' : 'Próximamente';
            $('premio-desc').textContent = m === 'resultados' ? (S.motivo_fin || '') : 'Aún no hay un canto programado';
            pintarMini($('premio-mini'), m === 'resultados' ? S.figura.mask : []);
            $('premio-patron').textContent = '';
            $('premio-puntos').innerHTML = '';
        }

        // Lista de premios (todos abiertos a la vez) con su monto
        $('lista-premios').innerHTML = S.premios.map((x, i) => {
            const gan = x.ganadores || [];
            const quienes = gan.map(gn => `@${escHTML(gn.usuario)} (${escHTML(gn.serial)})`).join(', ');
            let estado = 'Pendiente';
            if (x.estado === 'cerrado') estado = ico('trofeo') + ' ' + quienes;
            else if (x.estado === 'ganado') estado = `${ico('trofeo')} ${quienes}`;
            else if (S.estado === 'jugando') estado = 'En juego';
            else if (S.estado === 'pausa') estado = 'En pausa';
            const nombre = x.figura && x.mask ? `${x.nombre} · ${x.figura}` : x.nombre;
            const cls = gan.length ? 'ganado' : (activo ? 'actual' : '');
            return `<div class="premio-item ${cls}"><div class="num">${i + 1}</div><div><div class="t">${escHTML(nombre)}</div><div class="s">${estado}</div></div>${x.monto ? `<span class="monto">${bs(x.monto)}</span>` : ''}</div>`;
        }).join('');

        proximaAt = S.proxima_en != null ? Date.now() + S.proxima_en * 1000 : null;
        verifAt = S.verificando_en != null ? Date.now() + S.verificando_en * 1000 : null;
        pintarCartones();
    }

    // ---------- Sala de espera ----------
    let ultimosCargados = false;
    function pintarEspera() {
        const e = S.espera || {};
        const conCanto = S.estado === 'espera';
        $('esp-etiqueta').textContent = conCanto ? 'EL CANTO ESTÁ LISTO' : 'ESTAMOS EN ESPERA';
        $('esp-sub').textContent = conCanto ? 'El canto empieza pronto. ¡Prepara tus cartones!' : (S.proximo_canto ? 'Próximo canto: ' + S.proximo_canto : 'Mientras tanto, elige tus cartones');
        const fecha = e.modo === 'fecha' && e.fecha ? new Date(e.fecha) : null;
        $('esp-cuenta').hidden = !fecha;
        const m = S.meta || {};
        $('esp-meta').hidden = !!fecha || !(m.activa && m.objetivo > 0);
        if (!$('esp-meta').hidden) {
            $('em-vendidos').textContent = m.vendidos;
            $('em-objetivo').textContent = m.objetivo;
            $('em-barra').style.width = Math.min(100, m.vendidos / m.objetivo * 100) + '%';
            const falta = Math.max(0, m.objetivo - m.vendidos);
            $('em-falta').textContent = falta ? `¡Faltan ${falta} cartones para empezar!` : '¡Meta cumplida! Empezamos pronto';
        }
        const wa = $('esp-wa');
        wa.hidden = !S.whatsapp;
        if (S.whatsapp) { wa.href = S.whatsapp; wa.innerHTML = ico('whatsapp') + ' Únete al grupo'; }
        if (!ultimosCargados) {
            ultimosCargados = true;
            fetch('/api/historial').then(r => r.json()).then(j => {
                const p = (j.partidas || [])[0];
                $('esp-ganadores').innerHTML = p && p.ganadores.length ? `<span>Último canto:</span>` + p.ganadores.slice(0, 6).map(g =>
                    `<span>@${escHTML(g.usuario)} ${insignia(g.rango)} ${escHTML(g.premio)}${g.monto ? ' · ' + bs(g.monto) : ''}</span>`).join('') : '';
            }).catch(() => {});
        }
    }
    function cuentaRegresiva() {
        if (!S || $('esp-cuenta').hidden) return;
        const e = S.espera || {};
        let s = Math.max(0, Math.floor((new Date(e.fecha) - Date.now()) / 1000));
        $('cd-d').textContent = Math.floor(s / 86400); s %= 86400;
        $('cd-h').textContent = String(Math.floor(s / 3600)).padStart(2, '0'); s %= 3600;
        $('cd-m').textContent = String(Math.floor(s / 60)).padStart(2, '0');
        $('cd-s').textContent = String(s % 60).padStart(2, '0');
    }

    // ---------- Resultados ----------
    function todosLosGanadores() {
        return S.premios.flatMap(p => (p.ganadores || []).map(g => ({ ...g, premio: p.id, premio_nombre: p.nombre })));
    }
    function pintarResultados() {
        const gan = todosLosGanadores();
        $('res-lista').innerHTML = gan.map(g => `<div class="res-item"><b>${escHTML(g.premio_nombre)}</b><br>@${escHTML(g.usuario)} ${insignia(g.rango)} · carta ${escHTML(g.serial)}${montoDe(g) ? ' · ' + bs(montoDe(g)) : ''}</div>`).join('')
            || '<div class="sub">No hubo ganadores en este canto.</div>';
    }
    const montoDe = g => { const p = S.premios.find(x => x.id === g.premio); if (!p || !p.monto) return 0; return p.monto / Math.max(1, (p.ganadores || []).length); };
    $('btn-repetir').addEventListener('click', () => mostrarGanadores(todosLosGanadores(), 'GANADORES DEL CANTO'));

    // ---------- Rotación del panel: pasa por los bingos que siguen abiertos ----------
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
            } else if (p.tipo === 'doce' && !p.mask) {
                pasos.push({ id: p.id, titulo: p.nombre, sub: '12 números cualesquiera', mask: [0, 2, 4, 6, 8, 10, 14, 16, 18, 20, 22, 24], ms: 2500 });
            } else if (p.tipo === 'lleno') pasos.push({ id: p.id, titulo: p.nombre, sub: 'Los 24 números', mask: [...Array(25).keys()], ms: 1600 });
            else pasos.push({ id: p.id, titulo: p.nombre, sub: p.limite ? `${p.figura} · hasta la bola ${p.limite}` : p.figura,
                              mask: p.mask, ms: 2500 });
        }
        return pasos;
    }
    function rotarPanel() {
        if (!S || !['espera', 'jugando', 'pausa'].includes(S.estado)) { setTimeout(rotarPanel, 800); return; }
        if (!colaPanel.length) colaPanel = secuenciaPanel();
        while (colaPanel.length && (S.premios.find(p => p.id === colaPanel[0].id) || {}).estado === 'cerrado') colaPanel.shift();
        const paso = colaPanel.shift();
        if (!paso) { setTimeout(rotarPanel, 800); return; }
        const abiertos = S.premios.filter(x => x.estado !== 'cerrado');
        $('premio-etiqueta').textContent = `AHORA SE JUEGA · ${abiertos.length} PREMIO${abiertos.length === 1 ? '' : 'S'}`;
        $('premio-nombre').textContent = paso.titulo;
        const pr = S.premios.find(p => p.id === paso.id);
        $('premio-desc').textContent = pr && pr.monto ? bs(pr.monto) : '';
        $('premio-patron').textContent = paso.sub;
        pintarMini($('premio-mini'), paso.mask);
        $('premio-puntos').innerHTML = abiertos.map(p => `<span class="${p.id === paso.id ? 'on' : ''}" title="${escHTML(p.nombre)}"></span>`).join('');
        setTimeout(rotarPanel, paso.ms);
    }
    rotarPanel();

    let verifAt = null;
    setInterval(() => {
        const barra = $('barra');
        if (!S) return;
        if (verifAt) {
            const s = Math.max(0, Math.ceil((verifAt - Date.now()) / 1000));
            $('verificando').hidden = s <= 0;
            $('verif-s').textContent = s;
        } else $('verificando').hidden = true;
        if (S.estado === 'jugando' && proximaAt && !verifAt) {
            const resta = Math.max(0, (proximaAt - Date.now()) / 1000);
            $('contador').textContent = resta > 0.3 ? `Próxima bola en ${Math.ceil(resta)} s` : 'Sacando bola…';
            barra.style.width = `${100 - (resta / S.intervalo) * 100}%`;
        } else {
            barra.style.width = '0%';
            $('contador').textContent = verifAt ? 'Verificando bingo…' : ({
                sin_partida: 'Esperando el próximo canto', espera: 'El canto empieza pronto',
                pausa: 'Canto en pausa', terminado: 'Canto finalizado',
            }[S.estado] || '');
        }
        if (modo() === 'resultados') {
            const resta = Math.max(0, RESULTADOS_SEG - finHace());
            $('res-limpia').textContent = `El tablero se limpia en ${mmss(resta)}.`;
        } else if (!$('resultados').hidden) pintar();   // pasó el tiempo de resultados: a la sala de espera
        cuentaRegresiva();
    }, 250);

    // ---------- Animación de ganadores: hasta 4 cartas por tanda, 8 s cada tanda ----------
    const colaShow = [];
    let mostrando = false, timerShow = null;
    function mostrarGanadores(lista, titulo) {
        if (!lista || !lista.length) return;
        for (let i = 0; i < lista.length; i += 4) colaShow.push({ grupo: lista.slice(i, i + 4), titulo, parte: i / 4 + 1, partes: Math.ceil(lista.length / 4) });
        if (!mostrando) siguienteTanda();
    }
    function chispas() {
        $('gs-chispas').innerHTML = reducido ? '' : [...Array(28)].map(() =>
            `<i style="left:${Math.random() * 100}%;--x:${(Math.random() * 120 - 60).toFixed(0)}px;--d:${(2.5 + Math.random() * 3).toFixed(2)}s;--r:${(-Math.random() * 5).toFixed(2)}s"></i>`).join('');
    }
    let timersShow = [];
    const luego = (fn, ms) => timersShow.push(setTimeout(fn, ms));
    // Trazos del Bingo Rápido: la línea que se dibuja sobre la carta según el patrón ganado
    function trazosDe(patron, celdas) {
        if (!patron) return [];
        if (/^Línea|^Diagonal/.test(patron)) return [[...celdas].sort((a, b) => a - b)];
        if (patron === '4 esquinas') return [[0, 4, 24, 20, 0]];
        if (patron === 'Cruz pequeña') return [[7, 12, 17], [11, 12, 13]];
        if (patron === 'Cruz grande') return [[2, 12, 22], [10, 12, 14]];
        return [];
    }
    function tamCarta(n) {
        const cols = n === 1 ? 1 : (innerWidth < 720 ? 2 : Math.min(n, 4));
        const filas = Math.ceil(n / cols);
        let w = Math.min(340, (innerWidth - 36 - (cols - 1) * 14) / cols);
        const disponible = innerHeight - 200;
        if (filas * (w * 1.08 + 96) > disponible) w = (disponible / filas - 96) / 1.08;
        return Math.max(138, Math.floor(w));
    }
    function siguienteTanda() {
        timersShow.forEach(clearTimeout); timersShow = [];
        const t = colaShow.shift();
        if (!t) { cerrarShow(); return; }
        mostrando = true;
        const show = $('ganadores-show');
        show.classList.add('on');
        chispas();
        // Título: las letras B-I-N-G-O caen como bolas
        $('gs-titulo').innerHTML = [...'BINGO'].map((l, k) => `<span style="--k:${k}">${l}</span>`).join('') + '<span class="x" style="--k:5">!</span>';
        $('gs-sub').textContent = (t.titulo && t.titulo !== '¡BINGO!' ? t.titulo + ' · ' : '') + (t.grupo.length > 1 ? `${t.grupo.length} cartas ganadoras` : 'Carta ganadora');
        $('gs-lote').textContent = t.partes > 1 ? `Tanda ${t.parte} de ${t.partes}` : '';
        const grid = $('gs-grid');
        grid.innerHTML = '';
        const w = tamCarta(t.grupo.length);
        const bolasCanto = S ? S.bolas : [];
        t.grupo.forEach((g, k) => {
            const caja = document.createElement('div');
            caja.className = 'gs-carta';
            caja.style.setProperty('--k', k);
            caja.style.setProperty('--w', w + 'px');
            const monto = S ? montoDe(g) : (g.monto || 0);
            caja.innerHTML = `<div class="gs-jugador"><span class="et">Jugador:</span> @${escHTML(g.usuario)} ${insignia(g.rango)}</div>
                <div class="gs-premio"><span>${escHTML(g.premio_nombre || '')}${g.patron && g.patron !== g.premio_nombre ? ' · ' + escHTML(g.patron) : ''}</span>${monto ? '<b class="gs-monto">0 Bs</b>' : ''}</div>`;
            grid.appendChild(caja);
            if (!g.numeros) { caja.insertAdjacentHTML('beforeend', `<div class="sub">Carta ${escHTML(g.serial)}</div>`); return; }
            const marco = document.createElement('div');
            marco.className = 'gs-carton-caja';
            const carta = crearCarton({ serial: g.serial, numeros: g.numeros, categoria: colorDe(g.serial) }, { estatico: true });
            marco.appendChild(carta);
            caja.appendChild(marco);
            // las casillas ganadoras se encienden en el orden en que salieron sus bolas
            const orden = [...(g.celdas || [])].filter(i => i !== CENTRO).sort((a, b) => bolasCanto.indexOf(g.numeros[a]) - bolasCanto.indexOf(g.numeros[b]));
            const inicio = 1500 + k * 260;
            const paso = Math.min(300, 3300 / Math.max(1, orden.length));
            const fin = inicio + orden.length * paso;
            orden.forEach((idx, j) => luego(() => {
                const cel = carta.querySelector(`.casilla[data-i="${idx}"]`);
                if (cel) cel.classList.add('gana');
            }, inicio + j * paso));
            // Línea dorada que une el patrón del Bingo Rápido
            const trazos = g.premio === 'rapido' ? trazosDe(g.patron, g.celdas || []) : [];
            if (trazos.length) luego(() => {
                const base = marco.getBoundingClientRect();
                const centro = i => { const r = carta.querySelector(`.casilla[data-i="${i}"]`).getBoundingClientRect(); return `${(r.left + r.width / 2 - base.left).toFixed(1)},${(r.top + r.height / 2 - base.top).toFixed(1)}`; };
                const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
                svg.setAttribute('class', 'gs-linea');
                svg.setAttribute('width', base.width); svg.setAttribute('height', base.height);
                svg.innerHTML = trazos.map(tz => `<polyline points="${tz.map(centro).join(' ')}"/>`).join('');
                marco.appendChild(svg);
                svg.querySelectorAll('polyline').forEach(pl => {
                    const largo = pl.getTotalLength();
                    pl.style.strokeDasharray = largo; pl.style.strokeDashoffset = largo;
                    pl.animate([{ strokeDashoffset: largo }, { strokeDashoffset: 0 }], { duration: Math.max(600, fin - inicio), easing: 'ease-in-out', fill: 'forwards' });
                });
            }, inicio);
            luego(() => {
                caja.classList.add('completa');
                const est = document.createElement('div');
                est.className = 'gs-estallido';
                est.innerHTML = reducido ? '' : [...Array(26)].map((_, i) => {
                    const ang = (i / 26) * Math.PI * 2, dist = 70 + Math.random() * 90;
                    return `<i style="--x:${(Math.cos(ang) * dist).toFixed(0)}px;--y:${(Math.sin(ang) * dist).toFixed(0)}px"></i>`;
                }).join('');
                marco.appendChild(est);
                const nums = orden.map(i => g.numeros[i]).filter(Boolean);
                caja.insertAdjacentHTML('beforeend', `<div class="gs-bolas">${nums.map((n, j) => `<span style="--k:${j}"><i>${letraDe(n)}</i>${n}</span>`).join('')}</div>`);
                const m = caja.querySelector('.gs-monto');
                if (m) contarHasta(m, Math.round(monto), 1200);
            }, fin + 250);
        });
        const barra = $('gs-tiempo');
        barra.style.transition = 'none'; barra.style.width = '0%'; void barra.offsetWidth;
        barra.style.transition = 'width 8s linear'; barra.style.width = '100%';
        clearTimeout(timerShow);
        timerShow = setTimeout(siguienteTanda, 8000);
    }
    function cerrarShow() {
        clearTimeout(timerShow);
        timersShow.forEach(clearTimeout); timersShow = [];
        colaShow.length = 0;
        mostrando = false;
        $('ganadores-show').classList.remove('on');
        $('gs-chispas').innerHTML = '';
    }
    $('gs-cerrar').addEventListener('click', cerrarShow);

    // ---------- Aviso en pantalla al llegar a 25, 35, 50 y 60 bolas ----------
    const HITOS = { 25: '¡VAMOS POR LA BOLA 25!', 35: '¡35 BOLAS! ¿YA ESTÁS A PIQUE?', 50: '¡50 BOLAS! SE VIENE EL CARTÓN LLENO', 60: '¡60 BOLAS! RECTA FINAL' };
    let timerHito = null;
    function avisoHito(n) {
        if (!HITOS[n]) return;
        let h = $('hito');
        if (!h) { h = document.createElement('div'); h.id = 'hito'; document.body.appendChild(h); }
        h.innerHTML = `<div class="hito-bola"><b>${n}</b><small>BOLAS</small></div><div class="hito-txt">${HITOS[n]}</div>`;
        h.classList.remove('on'); void h.offsetWidth; h.classList.add('on');
        clearTimeout(timerHito);
        timerHito = setTimeout(() => h.classList.remove('on'), 3100);
    }

    // ---------- Eventos en vivo ----------
    const NOMBRE_PREMIO = id => (S.premios.find(p => p.id === id) || {}).nombre || id;
    function procesarEventos() {
        const nuevos = S.eventos.filter(e => e.id > ultimoEvento);
        for (const e of nuevos) {
            if (e.partida_id !== S.partida_id) continue;
            if (e.tipo === 'bola') { bolon(e.numero); hablar(String(e.numero)); avisoHito(S.bolas.indexOf(e.numero) + 1); }
            else if (e.tipo === 'ganador') {
                if (e.usuario !== window.ALIAS) toast(`@${e.usuario} cantó BINGO (${NOMBRE_PREMIO(e.premio)}). Verificando…`);
            }
            else if (e.tipo === 'verificando') toast(`¡Hay bingo! El canto se detiene ${e.segundos} s: si también tienes, ¡cántalo!`);
            else if (e.tipo === 'lote') mostrarGanadores(e.ganadores, '¡BINGO!');
            else if (e.tipo === 'acumulado_no_salio') toast(`El Acumulado no salió en ${e.limite} bolas: ¡crece para el próximo canto!`);
            else if (e.tipo === 'cerrado') toast(`${NOMBRE_PREMIO(e.premio)} cerrado. ¡Seguimos con los demás!`);
            else if (e.tipo === 'inicio') toast('¡Comienza el canto! Mucha suerte');
            else if (e.tipo === 'pausa') toast('Canto en pausa');
            else if (e.tipo === 'reanuda') toast('¡Seguimos cantando!');
            else if (e.tipo === 'nueva') toast(`Nuevo canto listo · Figura: ${e.figura}`);
            else if (e.tipo === 'fin') {
                toast(e.motivo || 'Fin del canto');
                if (window.revisarCuenta) setTimeout(window.revisarCuenta, 9000);   // si ganaste, te pide tu pago móvil
            }
        }
        if (S.eventos.length) ultimoEvento = Math.max(ultimoEvento, ...S.eventos.map(e => e.id));
    }

    function aplicar(nuevo) {
        const antes = S;
        S = nuevo;
        recibidoEn = Date.now();
        document.body.classList.toggle('en-vivo', S.estado === 'jugando');
        if (ultimoEvento === null) ultimoEvento = S.eventos.length ? Math.max(...S.eventos.map(e => e.id)) : 0;
        if (!antes || antes.partida_id !== S.partida_id) cargarTablero();
        const recargar = !antes || antes.partida_id !== S.partida_id || antes.estado !== S.estado
            || (antes.bolas.length === 0 && S.bolas.length > 0)
            || (modoCartas === 'proximo' && antes.venta_version !== S.venta_version);
        pintar();
        procesarEventos();
        actualizarWakeLock();
        if (recargar && antes) cargarCartones();
        else if (antes && antes.partida_id !== S.partida_id) cargarMarcas();
    }

    let esActual = null;
    function conectar() {
        if (esActual) { try { esActual.close(); } catch (e) { } }
        esActual = new EventSource('/stream');
        esActual.onmessage = ev => aplicar(JSON.parse(ev.data));
        esActual.onerror = () => {
            const tag = $('estado-tag');
            tag.textContent = 'RECONECTANDO…';
            tag.className = 'estado-tag';
        };
    }

    // Al volver de WhatsApp u otra app: resincroniza al instante y reactiva Wake Lock
    document.addEventListener('visibilitychange', () => {
        if (!document.hidden) {
            fetch('/api/estado').then(r => r.json()).then(aplicar).catch(() => {});
            if (!esActual || esActual.readyState === 2) conectar();
        }
        actualizarWakeLock();
    });

    fetch('/api/estado').then(r => r.json()).then(j => { aplicar(j); return cargarCartones(); }).then(conectar);
})();
