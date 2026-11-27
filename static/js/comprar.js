// Compra de cartones en vivo:
//  - las cartas de los cartones (catálogo) se descargan una vez;
//  - el estado (libre / apartado / en pago) llega liviano y se actualiza al instante por la conexión en vivo.
(() => {
    const $ = id => document.getElementById(id);
    let V = null;                 // estado de la venta
    let CAT = {};                 // serial -> cartas
    let mostrar = 24;
    let venceAt = null;
    let ventaVersion = null;
    let verApartados = leerLS('b75:ver-apartados', true);
    let cat = leerLS('b75:cat', 'plata');
    const CAT_DESC = { plata: 'Clásico', oro: 'Edición dorada', bronce: 'Al azar', platino: 'Arma el tuyo' };
    const PROPIAS = ['bronce', 'platino'];
    const base = Date.now();

    async function cargarCatalogo() {
        const j = await (await fetch('/api/venta/catalogo')).json();
        CAT = j.cartones || {};
    }
    async function cargar() {
        V = await (await fetch('/api/venta')).json();
        V.recibido = Date.now();
        if (V.cartones.some(c => !CAT[c.serial])) await cargarCatalogo();   // se generaron cartones nuevos
        pintar();
    }

    function pintarCats() {
        const activas = Object.entries(V.categorias).filter(([, x]) => x.activa);
        if (!activas.some(([k]) => k === cat) && activas.length) cat = activas[0][0];
        $('cats').innerHTML = ['plata', 'oro', 'bronce', 'platino'].filter(k => V.categorias[k] && V.categorias[k].activa).map(k => {
            const x = V.categorias[k];
            const libres = PROPIAS.includes(k) ? '∞' : V.cartones.filter(c => c.categoria === k && c.estado === 'disponible').length;
            return `<button type="button" class="cat-tab cat-${k} ${k === cat ? 'on' : ''}" data-cat="${k}">
                <span class="ct-sello"></span><span class="ct-txt"><b>${x.nombre}</b><small>${CAT_DESC[k]}</small></span>
                <span class="ct-n">${libres}</span></button>`;
        }).join('');
        $('bronce-gen').hidden = cat !== 'bronce';
        $('platino-ed').hidden = cat !== 'platino';
        const propia = PROPIAS.includes(cat);
        $('titulo-grid').textContent = propia ? 'TUS CARTONES APARTADOS' : 'CARTONES DISPONIBLES';
        $('leyenda-venta').hidden = propia;
    }
    function pintarCabecera() {
        $('precio').textContent = bs(V.precio);
        $('cartas-por').textContent = V.cartas_por_carton;
        $('proximo-canto').textContent = V.proximo_canto ? '· ' + V.proximo_canto : '';
        $('promos').innerHTML = V.promos.map(p => {
            const det = p.tipo === 'nxm' ? `Lleva ${p.lleva}, paga ${p.paga}` : `${p.cantidad} cartones · ${bs(p.precio)}`;
            return `<div class="ticket"><span class="t-et">${escHTML(p.etiqueta)}</span><span class="t-det">${det}</span></div>`;
        }).join('');
        const m = V.meta;
        $('meta').hidden = !(m.activa && m.objetivo > 0);
        if (m.activa && m.objetivo > 0) {
            $('meta-vendidos').textContent = m.vendidos;
            $('meta-objetivo').textContent = m.objetivo;
            $('meta-barra').style.width = Math.min(100, m.vendidos / m.objetivo * 100) + '%';
            const falta = Math.max(0, m.objetivo - m.vendidos);
            $('meta-falta').textContent = falta ? `¡Faltan ${falta} para empezar el canto!` : '¡Meta cumplida! Empieza el canto';
        }
    }

    const restante = c => c.vence_en == null ? null : Math.max(0, c.vence_en - (Date.now() - V.recibido) / 1000);

    function pintar() {
        if (!V) return;   // todavía no cargó el estado de la venta
        pintarCats();
        pintarCabecera();
        pintarPlatino();
        const filtro = $('buscar').value.trim();
        const deCat = V.cartones.filter(c => c.categoria === cat);
        const libres = deCat.filter(c => c.estado === 'disponible').length;
        const lista = deCat.filter(c => (!filtro || c.serial.includes(filtro)) && (verApartados || c.estado === 'disponible' || c.mio));
        $('cnt-disp').textContent = PROPIAS.includes(cat) ? '' : `(${libres} libres)`;
        $('sin-disp').hidden = lista.length > 0 || PROPIAS.includes(cat);
        $('sin-disp').textContent = 'No quedan cartones de esta categoría por ahora.';
        $('grid').innerHTML = lista.slice(0, mostrar).map(c => {
            const est = c.mio ? 'mio' : c.estado;
            const etiqueta = c.mio ? 'Tuyo · apartado'
                : c.estado === 'reservado' ? `Apartado · se libera en <b data-vence="${c.serial}">${mmss(restante(c))}</b>`
                : c.estado === 'reportado' ? 'Pago en revisión' : 'Apartar';
            return `<button class="carton-venta est-${est} cat-${c.categoria}" data-serial="${escHTML(c.serial)}" type="button">
                <div class="cv-top"><span class="mont">CARTÓN</span><span class="cv-num mont">#${escHTML(c.serial)}</span></div>
                ${miniCartasHTML(CAT[c.serial] || [])}
                <div class="cv-cta">${etiqueta}</div>
            </button>`;
        }).join('');
        $('ver-mas').hidden = lista.length <= mostrar;

        const sel = V.mi_seleccion || [];
        $('seleccion').hidden = !sel.length;
        if (sel.length) {
            $('sel-cant').textContent = sel.length;
            $('sel-total').textContent = bs(V.total);
            $('sel-promos').innerHTML = (V.promos_aplicadas || []).length ? ico('regalo') + ' ' + V.promos_aplicadas.map(escHTML).join(' + ') : sel.map(s => '#' + escHTML(s.serial)).join(' ');
            venceAt = Date.now() + Math.min(...sel.map(s => restante(s))) * 1000;
        } else venceAt = null;
    }

    // Cuentas regresivas (la mía y las de los apartados de otros)
    setInterval(() => {
        if (!V) return;
        document.querySelectorAll('[data-vence]').forEach(b => {
            const c = V.cartones.find(x => x.serial === b.dataset.vence);
            if (c) b.textContent = mmss(restante(c));
        });
        if (!venceAt) return;
        const s = Math.max(0, (venceAt - Date.now()) / 1000);
        $('sel-vence').textContent = mmss(s);
        if (s <= 0) { venceAt = null; avisoToast('Tu reserva venció, los cartones se liberaron.'); cargar(); }
    }, 500);

    $('grid').addEventListener('click', async e => {
        const b = e.target.closest('.carton-venta');
        if (!b) return;
        const c = V.cartones.find(x => x.serial === b.dataset.serial);
        if (c && c.mio) { abrirPago(); return; }
        if (c && c.estado === 'reservado') { avisoToast(`El #${c.serial} está apartado. Si no lo pagan, se libera en ${mmss(restante(c))}.`); return; }
        if (c && c.estado === 'reportado') { avisoToast(`El #${c.serial} ya tiene un pago en revisión.`); return; }
        if (!window.LOGUEADO) { location.href = '/login?next=/comprar'; return; }
        b.disabled = true;
        b.classList.add('apartando');
        const j = await postJSON('/api/venta/reservar', { serial: b.dataset.serial });
        avisoToast(j.ok ? `Cartón #${b.dataset.serial} apartado` : (j.mensaje || 'No se pudo apartar'));
        cargar();
    });
    $('cats').addEventListener('click', e => {
        const b = e.target.closest('[data-cat]'); if (!b) return;
        cat = b.dataset.cat; guardarLS('b75:cat', cat); mostrar = 24; pintar();
    });
    $('btn-bronce').addEventListener('click', async () => {
        if (!window.LOGUEADO) { location.href = '/login?next=/comprar'; return; }
        const b = $('btn-bronce'); b.disabled = true;
        const j = await postJSON('/api/venta/bronce');
        b.disabled = false;
        if (!j.ok) { avisoToast(j.mensaje || 'No se pudo generar'); return; }
        CAT[j.serial] = j.cartas;
        avisoToast(`Cartón Bronce #${j.serial} generado y apartado para ti`);
        cargar();
    });

    // ---------- Platino: el cliente arma su cartón ----------
    const PL_KEY = 'b75:platino';
    let PL = leerLS(PL_KEY, null);
    let plSel = null;          // casilla que se está eligiendo {c, i}
    let DIS = [];              // diseños guardados
    const vacia = () => Array.from({ length: 25 }, (_, i) => i === 12 ? 0 : null);
    const faltanEn = carta => carta.filter((x, i) => i !== 12 && !x).length;
    function plAjustar() {
        const n = V ? V.cartas_por_carton : 4;
        if (!Array.isArray(PL)) PL = [];
        PL = PL.slice(0, n).map(x => Array.isArray(x) && x.length === 25 ? x : vacia());
        while (PL.length < n) PL.push(vacia());
    }
    function plGuardar() { guardarLS(PL_KEY, PL); }
    function pintarPlatino() {
        if (!V || cat !== 'platino') return;
        plAjustar();
        $('pl-cartas').innerHTML = PL.map((carta, c) => {
            const f = faltanEn(carta);
            return `<div class="pl-carta">
                <div class="pl-carta-top"><b class="mont">CARTA ${c + 1}</b><span class="${f ? '' : 'ok'}">${f ? `Faltan ${f}` : ico('check') + ' Lista'}</span></div>
                <div class="pl-letras">${'BINGO'.split('').map(l => `<span>${l}</span>`).join('')}</div>
                <div class="pl-grid">${carta.map((n, i) => i === 12 ? '<span class="pl-c libre">LIBRE</span>'
                    : `<button type="button" class="pl-c ${n ? 'lleno' : ''} ${plSel && plSel.c === c && plSel.i === i ? 'sel' : ''}" data-c="${c}" data-i="${i}">${n || ''}</button>`).join('')}</div>
            </div>`;
        }).join('');
        const total = PL.reduce((a, x) => a + faltanEn(x), 0);
        $('pl-estado').textContent = total ? `Faltan ${total} números` : 'Cartón completo';
        $('pl-apartar').disabled = total > 0;
    }
    // orden para avanzar: columna por columna (B, I, N, G, O), de arriba abajo
    const ORDEN = [].concat(...[0, 1, 2, 3, 4].map(col => [0, 1, 2, 3, 4].map(r => r * 5 + col))).filter(i => i !== 12);
    function abrirPicker(c, i) {
        plSel = { c, i };
        const col = i % 5, carta = PL[c];
        const usados = new Set(carta.filter((x, k) => k % 5 === col && k !== i && x));
        $('pl-picker-tit').textContent = `Carta ${c + 1} · ${'BINGO'[col]} (del ${col * 15 + 1} al ${col * 15 + 15})`;
        $('pl-picker-nums').innerHTML = Array.from({ length: 15 }, (_, k) => col * 15 + 1 + k).map(n =>
            `<button type="button" data-n="${n}" class="${carta[i] === n ? 'on' : ''}" ${usados.has(n) ? 'disabled' : ''}>${n}</button>`).join('');
        $('pl-picker').classList.add('on');
        pintarPlatino();
    }
    function cerrarPicker() { plSel = null; $('pl-picker').classList.remove('on'); pintarPlatino(); }
    $('pl-cartas').addEventListener('click', e => {
        const b = e.target.closest('[data-i]'); if (b) abrirPicker(Number(b.dataset.c), Number(b.dataset.i));
    });
    $('pl-picker-nums').addEventListener('click', e => {
        const b = e.target.closest('[data-n]'); if (!b || b.disabled || !plSel) return;
        PL[plSel.c][plSel.i] = Number(b.dataset.n); plGuardar();
        const sig = ORDEN.slice(ORDEN.indexOf(plSel.i) + 1).find(k => !PL[plSel.c][k]);   // siguiente casilla vacía
        if (sig !== undefined) abrirPicker(plSel.c, sig); else cerrarPicker();
    });
    $('pl-quitar').addEventListener('click', () => { if (plSel) { PL[plSel.c][plSel.i] = null; plGuardar(); } cerrarPicker(); });
    $('pl-cerrar').addEventListener('click', cerrarPicker);
    $('pl-picker').addEventListener('click', e => { if (e.target.id === 'pl-picker') cerrarPicker(); });
    $('pl-azar').addEventListener('click', () => {
        plAjustar();
        PL.forEach(carta => [0, 1, 2, 3, 4].forEach(col => {
            const libres = Array.from({ length: 15 }, (_, k) => col * 15 + 1 + k).filter(n => !carta.includes(n));
            [0, 1, 2, 3, 4].map(r => r * 5 + col).filter(i => i !== 12 && !carta[i]).forEach(i => {
                carta[i] = libres.splice(Math.floor(Math.random() * libres.length), 1)[0];
            });
        }));
        plGuardar(); pintarPlatino();
    });
    $('pl-limpiar').addEventListener('click', () => {
        if (!confirm('¿Borrar todos los números de tu cartón?')) return;
        PL = null; plAjustar(); plGuardar(); $('pl-disenos').value = ''; $('pl-borrar-dis').hidden = true; pintarPlatino();
    });
    async function cargarDisenos() {
        if (!window.LOGUEADO) return;
        const j = await (await fetch('/api/platino/disenos')).json();
        pintarDisenos(j.disenos || []);
    }
    function pintarDisenos(lista) {
        DIS = lista;
        $('pl-disenos').innerHTML = `<option value="">${DIS.length ? 'Mis diseños guardados' : 'Aún no tienes diseños guardados'}</option>` +
            DIS.map(d => `<option value="${d.id}">${escHTML(d.nombre)}</option>`).join('');
        $('pl-borrar-dis').hidden = true;
    }
    $('pl-disenos').addEventListener('change', () => {
        const d = DIS.find(x => String(x.id) === $('pl-disenos').value);
        $('pl-borrar-dis').hidden = !d;
        if (!d) return;
        PL = JSON.parse(JSON.stringify(d.cartas)); plAjustar(); plGuardar(); pintarPlatino();
        avisoToast(`Cargaste "${d.nombre}"`);
    });
    $('pl-borrar-dis').addEventListener('click', async () => {
        const d = DIS.find(x => String(x.id) === $('pl-disenos').value); if (!d) return;
        if (!confirm(`¿Borrar el diseño "${d.nombre}"? Tu cartón actual no cambia.`)) return;
        const j = await postJSON('/api/platino/disenos', { accion: 'borrar', id: d.id });
        pintarDisenos(j.disenos || []);
    });
    $('pl-apartar').addEventListener('click', async () => {
        if (!window.LOGUEADO) { location.href = '/login?next=/comprar'; return; }
        const b = $('pl-apartar'); b.disabled = true;
        const j = await postJSON('/api/venta/platino', { cartas: PL.map(x => x.map(n => n || 0)), guardar: $('pl-guardar').checked });
        b.disabled = false;
        if (!j.ok) { avisoToast(j.mensaje || 'No se pudo apartar'); return; }
        CAT[j.serial] = j.cartas;
        avisoToast(`Cartón Platino #${j.serial} apartado para ti` + (j.guardado ? ' · diseño guardado' : ''));
        PL = null; plAjustar(); plGuardar();
        cargarDisenos();
        cargar();
    });
    cargarDisenos();

    // ---------- Encuesta ----------
    async function cargarEncuesta() {
        const j = await (await fetch('/api/encuesta')).json();
        pintarEncuesta(j.encuesta);
    }
    function pintarEncuesta(e) {
        const caja = $('encuesta');
        caja.hidden = !e;
        if (!e) return;
        const votado = !!e.mi_voto;
        caja.innerHTML = `<div class="etiqueta-chica">ENCUESTA</div><h2 class="enc-preg">${escHTML(e.pregunta)}</h2>
            <div class="enc-ops">${e.opciones.map(o => {
                const n = votado ? (e.votos[o.id] || 0) : 0, pct = votado && e.total ? Math.round(n / e.total * 100) : 0;
                return `<button type="button" class="enc-op ${o.cat ? 'cat-' + o.cat : ''} ${e.mi_voto === o.id ? 'mio' : ''}" data-op="${escHTML(o.id)}" ${votado ? 'disabled' : ''}>
                    ${o.cat ? `<span class="enc-muestra">${miniCartasHTML([[5,22,33,52,64,9,17,41,49,70,2,28,0,55,66,13,19,38,58,73,11,26,44,60,61]])}</span>` : ''}
                    <span class="enc-txt">${escHTML(o.texto)}</span>
                    ${votado ? `<span class="enc-barra"><i style="width:${pct}%"></i></span><span class="enc-pct">${pct} % · ${n} voto${n === 1 ? '' : 's'}</span>` : '<span class="enc-votar">Votar</span>'}
                </button>`;
            }).join('')}</div>
            <p class="sub" style="margin:10px 0 0">${votado ? `Gracias por votar · ${e.total} voto${e.total === 1 ? '' : 's'} en total` : (window.LOGUEADO ? 'Un voto por cuenta.' : 'Inicia sesión para votar.')}</p>`;
    }
    $('encuesta').addEventListener('click', async e => {
        const b = e.target.closest('[data-op]'); if (!b || b.disabled) return;
        if (!window.LOGUEADO) { location.href = '/login?next=/comprar'; return; }
        const j = await postJSON('/api/encuesta/votar', { opcion: b.dataset.op });
        if (!j.ok) { avisoToast(j.mensaje); return; }
        pintarEncuesta(j.encuesta);
    });

    $('ver-mas').addEventListener('click', () => { mostrar += 24; pintar(); });
    $('buscar').addEventListener('input', () => { mostrar = 24; pintar(); });
    $('ver-apartados').checked = verApartados;
    $('ver-apartados').addEventListener('change', e => { verApartados = e.target.checked; guardarLS('b75:ver-apartados', verApartados); pintar(); });
    $('sel-promos').addEventListener('click', () => abrirPago());

    // ---------- Pago ----------
    function abrirPago() {
        const pm = V.pago_movil;
        $('pago-monto').textContent = bs(V.total);
        $('datos-pm').innerHTML = pm ? [
            ['Banco', pm.banco], ['Teléfono', pm.telefono], ['Cédula / RIF', pm.cedula], ['Titular', pm.titular],
        ].map(([k, v]) => `<div class="dpm"><span>${k}</span><b>${escHTML(v)}</b><button type="button" class="copiar" data-v="${escHTML(v)}">Copiar</button></div>`).join('')
            + `<div class="dpm sel-lista"><span>Cartones</span><b>${V.mi_seleccion.map(s => `<span class="chip-sel cat-${s.categoria}">#${escHTML(s.serial)} <a href="#" data-soltar="${escHTML(s.serial)}" title="Quitar">×</a></span>`).join(' ')}</b></div>`
            : '<p class="sub">El pago móvil no está configurado todavía.</p>';
        $('pago-msg').textContent = '';
        $('modal-pago').classList.add('on');
    }
    $('btn-pagar').addEventListener('click', abrirPago);
    $('pago-cancelar').addEventListener('click', () => $('modal-pago').classList.remove('on'));
    $('datos-pm').addEventListener('click', async e => {
        const cp = e.target.closest('.copiar');
        if (cp) { try { await navigator.clipboard.writeText(cp.dataset.v); cp.textContent = 'Copiado'; } catch (er) { } return; }
        const so = e.target.closest('[data-soltar]');
        if (so) {
            e.preventDefault();
            await postJSON('/api/venta/soltar', { serial: so.dataset.soltar });
            await cargar();
            if (V.mi_seleccion.length) abrirPago(); else $('modal-pago').classList.remove('on');
        }
    });
    $('form-pago').addEventListener('submit', async e => {
        e.preventDefault();
        const j = await postJSON('/api/venta/pagar', Object.fromEntries(new FormData(e.target)));
        const m = $('pago-msg');
        m.textContent = j.mensaje || '';
        m.className = 'msg-admin ' + (j.ok ? 'ok' : 'error');
        if (j.ok) setTimeout(() => { location.href = '/mis-cartones'; }, 1400);
    });

    // ---------- En vivo ----------
    const es = new EventSource('/stream');
    es.onmessage = ev => {
        const s = JSON.parse(ev.data);
        document.body.classList.toggle('en-vivo', s.estado === 'jugando');
        if (ventaVersion !== null && s.venta_version !== ventaVersion) { cargar(); cargarEncuesta(); }
        ventaVersion = s.venta_version;
    };
    cargarCatalogo().then(cargar);
    cargarEncuesta();
})();
