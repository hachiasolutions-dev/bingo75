// Compra de cartones en vivo:
//  - las cartas de los cartones (catálogo) se descargan una vez (y otra vez cuando se renuevan las Azules);
//  - el estado (libre / apartado / en pago) llega liviano y se actualiza al instante por la conexión en vivo.
(() => {
    const $ = id => document.getElementById(id);
    let V = null;                 // estado de la venta
    let CAT = {}, semanaCat = null;
    let mostrar = 24;
    let venceAt = null;
    let ventaVersion = null;
    let verApartados = leerLS('b75:ver-apartados', true);
    let soloDisp = leerLS('b75:solo-disp', false);
    let cat = leerLS('b75:color', 'amarilla');
    const CAT_DESC = { amarilla: 'Fijas', azul: 'Nuevas cada lunes', roja: 'Arma la tuya' };
    const PROPIAS = ['roja'];
    const EJEMPLO = { rapido: [0, 1, 2, 3, 4], doce: [0, 2, 4, 6, 8, 10, 14, 16, 18, 20, 22, 24], lleno: [...Array(25).keys()] };

    async function cargarCatalogo() {
        const j = await (await fetch('/api/venta/catalogo')).json();
        CAT = j.cartones || {};
        semanaCat = j.semana;
    }
    async function cargar() {
        V = await (await fetch('/api/venta')).json();
        V.recibido = Date.now();
        if (V.semana_azul !== semanaCat || V.cartones.some(c => !CAT[c.serial])) await cargarCatalogo();
        pintar();
    }

    // ---------- Premios del próximo canto ----------
    // Cada premio muestra cómo se gana: las bolitas caen en un tablerito y forman el patrón.
    // El Bingo Rápido pasa por todos sus ejemplos (líneas, diagonales, esquinas, cruces).
    let firmaPremios = '';
    let ciclo = 0;   // cambia al volver a pintar: detiene las animaciones anteriores
    const espera = ms => new Promise(r => setTimeout(r, ms));
    const reducido = matchMedia('(prefers-reduced-motion: reduce)').matches;
    function pasosDe(p) {
        if (p.id === 'rapido') return PATRONES_RAPIDO.map(([nombre, idxs]) => ({ texto: nombre, celdas: idxs }));
        if (p.id === 'lleno') return [{ texto: 'Los 24 números', celdas: [...Array(25).keys()], rapido: true }];
        if (p.id === 'doce' && !p.mask) return [{ texto: '12 números cualesquiera', celdas: [0, 2, 4, 6, 8, 10, 14, 16, 18, 20, 22, 24] }];
        if (p.mask) return [{ texto: p.figura || '', celdas: p.mask }];
        return [{ texto: 'Figura por anunciar', celdas: [0, 4, 6, 8, 12, 16, 18, 20, 24] }];
    }
    async function animarPremio(el, p, miCiclo) {
        const celdas = [...el.querySelectorAll('.ps-tablero i')];
        const tab = el.querySelector('.ps-tablero'), txt = el.querySelector('.ps-fig'), cuenta = el.querySelector('.ps-cuenta');
        const pasos = pasosDe(p);
        await espera(500 + Math.random() * 600);
        for (let vuelta = 0; ciclo === miCiclo; vuelta++) {
            const paso = pasos[vuelta % pasos.length];
            let orden = paso.celdas ? [...paso.celdas] : [];
            if (paso.azar) {
                const libres = [...Array(25).keys()].filter(i => i !== CENTRO).sort(() => Math.random() - 0.5);
                orden = libres.slice(0, paso.azar);
            }
            orden = orden.filter(i => i !== CENTRO).sort(() => Math.random() - 0.5);
            celdas.forEach(c => c.classList.remove('on'));
            tab.classList.remove('completa');
            txt.textContent = paso.texto;
            for (let k = 0; k < orden.length && ciclo === miCiclo; k++) {
                celdas[orden[k]].classList.add('on');
                if (cuenta) cuenta.textContent = paso.azar ? `${k + 1} / ${paso.azar}` : '';
                await espera(reducido ? 0 : paso.rapido ? 70 : 190);
            }
            if (ciclo !== miCiclo) return;
            tab.classList.remove('completa'); void tab.offsetWidth; tab.classList.add('completa');
            await espera(pasos.length > 1 ? 1100 : 1900);
        }
    }
    function pintarPremios() {
        const lista = (V.premios || []).filter(p => p.id !== 'acumulado' || (p.monto > 0 || p.estimado > 0));
        $('premios-venta').hidden = !lista.length;
        const firma = lista.map(p => p.id + (p.figura || '')).join('|');
        const esFijo = V.modo_premios === 'fijo';
        $('pv-modo').innerHTML = esFijo ? 'Montos fijos' : '<span class="vivo"></span> Crecen con cada cartón vendido';
        if (firma !== firmaPremios) {
            firmaPremios = firma;
            const miCiclo = ++ciclo;
            $('premios-strip').innerHTML = lista.map((p, k) => `<div class="ps-item ${p.id === 'acumulado' ? 'acumulado' : ''}" style="--k:${k}" data-p="${p.id}">
                <div class="ps-nombre">${escHTML(p.nombre)}</div>
                <div class="ps-tablero">${[...Array(25).keys()].map(i => `<i class="${i === CENTRO ? 'c' : ''}"></i>`).join('')}</div>
                <div class="ps-fig"></div><div class="ps-cuenta"></div>
                <div class="ps-monto" data-valor="0">${bs(0)}</div>
                <div class="ps-est"></div></div>`).join('');
            lista.forEach(p => animarPremio(document.querySelector(`.ps-item[data-p="${p.id}"]`), p, miCiclo));
        }
        lista.forEach(p => {
            const card = document.querySelector(`.ps-item[data-p="${p.id}"]`);
            if (!card) return;
            const el = card.querySelector('.ps-monto');
            const estEl = card.querySelector('.ps-est');
            const real = Math.round(p.monto || 0);
            const est = Math.round(p.estimado || 0);
            const mostrarVal = real > 0 ? real : (!esFijo && est > 0 ? est : 0);
            if (el) contarHasta(el, mostrarVal);
            if (estEl) {
                if (!esFijo && p.id !== 'acumulado') {
                    estEl.textContent = real > 0 && est > real ? `Meta: ${bs(est)}` : (real === 0 && est > 0 ? 'Estimado con meta' : '');
                } else estEl.textContent = '';
            }
        });
    }
    // Interacción: la tarjeta se inclina siguiendo el dedo o el ratón y una luz la sigue
    $('premios-strip').addEventListener('pointermove', e => {
        const it = e.target.closest('.ps-item'); if (!it || reducido) return;
        const r = it.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
        it.style.setProperty('--mx', x * 100 + '%'); it.style.setProperty('--my', y * 100 + '%');
        it.style.transform = `perspective(600px) rotateX(${(0.5 - y) * 12}deg) rotateY(${(x - 0.5) * 14}deg) translateY(-4px)`;
    });
    $('premios-strip').addEventListener('pointerout', e => { const it = e.target.closest('.ps-item'); if (it && !it.contains(e.relatedTarget)) it.style.transform = ''; });

    function pintarCats() {
        const activas = Object.entries(V.categorias).filter(([, x]) => x.activa);
        if (!activas.some(([k]) => k === cat) && activas.length) cat = activas[0][0];
        $('cats').innerHTML = ['amarilla', 'azul', 'roja'].filter(k => V.categorias[k] && V.categorias[k].activa).map(k => {
            const x = V.categorias[k];
            const libres = PROPIAS.includes(k) ? '∞' : V.cartones.filter(c => c.categoria === k && c.estado === 'disponible').length;
            return `<button type="button" class="cat-tab cat-${k} ${k === cat ? 'on' : ''}" data-cat="${k}">
                <span class="ct-sello"></span><span class="ct-txt"><b>${x.nombre}</b><small>${CAT_DESC[k]}</small></span>
                <span class="ct-n">${libres}</span></button>`;
        }).join('');
        $('roja-ed').hidden = cat !== 'roja';
        $('nota-azul').hidden = cat !== 'azul';
        const propia = PROPIAS.includes(cat);
        $('titulo-grid').textContent = propia ? 'TUS CARTONES APARTADOS' : 'CARTONES DISPONIBLES';
        $('leyenda-venta').hidden = propia;
        if ($('azar-box')) $('azar-box').hidden = propia;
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
        $('nota-canto').hidden = !V.en_canto;
        const cr = V.campana_ref;
        if ($('campana-ref')) {
            const on = !!(cr && cr.campana_activa);
            $('campana-ref').hidden = !on;
            if (on) {
                $('campana-ref').innerHTML = `${ico('regalo')} <b>${escHTML(cr.titulo || '¡Promoción Invita y Gana activa!')}</b> · <a href="/perfil">Ver mi código de invitación</a>`;
            }
        }
        const yo = V.yo;
        $('mi-rango').hidden = !yo;
        if (yo) {
            $('mi-rango').innerHTML = `<span>Tu rango ${insignia(yo.rango)}</span><span>Apartas hasta <b>${yo.apartar}</b> a la vez</span>`
                + `<span><b>${yo.minutos} min</b> para pagar</span>` + (yo.descuento ? `<span><b>${yo.descuento} %</b> de descuento</span>` : '')
                + (yo.regalos ? `<span>${ico('trofeo')} <b>${yo.regalos}</b> cartón(es) de regalo</span>` : '')
                + (yo.fiado_semana ? `<span>Crédito KyD: <b>${yo.fiado_usado}/${yo.fiado_semana}</b> esta semana</span>` : '')
                + `<a href="/rangos">Ver rangos y beneficios</a>`;
        }
    }

    const restante = c => c.vence_en == null ? null : Math.max(0, c.vence_en - (Date.now() - V.recibido) / 1000);

    function pintar() {
        if (!V) return;
        pintarPremios();
        pintarCats();
        pintarCabecera();
        pintarRoja();
        const crudo = $('buscar').value.trim().toUpperCase();
        // Búsqueda múltiple: separa por espacios, comas o rayas (sin partir prefijos AM-, AZ-, R-)
        const terminos = crudo
            ? crudo.replace(/([A-Z]+)-(\d+)/g, '$1_$2').split(/[\s,;-]+/).map(t => t.replace(/_/g, '-')).filter(Boolean)
            : [];
        const deCat = V.cartones.filter(c => c.categoria === cat);
        const libres = deCat.filter(c => c.estado === 'disponible').length;
        const coincide = serial => !terminos.length || terminos.some(t => serial.includes(t));
        const lista = deCat.filter(c => {
            if (!coincide(c.serial)) return false;
            if (soloDisp) return c.estado === 'disponible' || c.mio;
            return verApartados || c.estado === 'disponible' || c.mio;
        });
        $('cnt-disp').textContent = PROPIAS.includes(cat) ? '' : `(${libres} libres)`;
        $('sin-disp').hidden = lista.length > 0 || PROPIAS.includes(cat);
        $('sin-disp').textContent = 'No quedan cartones de este color por ahora.';
        $('grid').innerHTML = lista.slice(0, mostrar).map(c => {
            const est = c.mio ? 'mio' : c.estado;
            const et = c.mio ? (c.estado === 'confirmado' ? 'Tuyo · confirmado' : c.estado === 'reportado' ? 'Tuyo · pago en revisión' : 'Tuyo · apartado')
                : c.estado === 'reservado' ? `Apartado · se libera en <b data-vence="${c.serial}">${mmss(restante(c))}</b>`
                : c.estado === 'reportado' ? 'Pago en revisión' : c.estado === 'confirmado' ? 'Vendido' : 'Apartar';
            return `<button class="carton-venta est-${est} cat-${c.categoria} ${c.dueno ? 'con-dueno' : ''}" data-serial="${escHTML(c.serial)}" type="button">
                ${c.dueno ? `<span class="cv-dueno" title="Lo tiene @${escHTML(c.dueno)}">@${escHTML(c.dueno)}</span>` : ''}
                <div class="cv-top"><span class="mont">CARTÓN</span><span class="cv-num mont">${escHTML(c.serial)}</span></div>
                ${miniCartasHTML(CAT[c.serial] || [])}
                <div class="cv-cta">${et}</div>
            </button>`;
        }).join('');
        $('ver-mas').hidden = lista.length <= mostrar;

        const sel = V.mi_seleccion || [];
        $('seleccion').hidden = !sel.length;
        if (sel.length) {
            $('sel-cant').textContent = sel.length;
            $('sel-total').textContent = bs(V.total);
            $('sel-promos').innerHTML = (V.promos_aplicadas || []).length ? ico('regalo') + ' ' + V.promos_aplicadas.map(escHTML).join(' + ') : sel.map(s => escHTML(s.serial)).join(' ');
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

    function bloqueo() {
        if (V && V.yo && V.yo.vetado) return 'Tu cuenta está suspendida. Comunícate con el administrador.';
        if (V && V.yo && V.yo.bloqueado) return 'Tienes un saldo de Crédito KyD vencido. Págalo para volver a jugar.';
        return null;
    }
    $('grid').addEventListener('click', async e => {
        const b = e.target.closest('.carton-venta');
        if (!b) return;
        const c = V.cartones.find(x => x.serial === b.dataset.serial);
        if (c && c.mio && c.estado === 'reservado') { abrirPago(); return; }
        if (c && c.mio) { avisoToast(`El ${c.serial} ya es tuyo.`); return; }
        if (c && c.estado === 'confirmado') { avisoToast(`El ${c.serial} ya está vendido${c.dueno ? ' a @' + c.dueno : ''}.`); return; }
        if (c && c.estado === 'reservado') { avisoToast(`El ${c.serial} está apartado. Si no lo pagan, se libera en ${mmss(restante(c))}.`); return; }
        if (c && c.estado === 'reportado') { avisoToast(`El ${c.serial} ya tiene un pago en revisión.`); return; }
        if (!window.LOGUEADO) { location.href = '/login?next=/comprar'; return; }
        if (bloqueo()) { avisoToast(bloqueo()); return; }
        b.disabled = true;
        b.classList.add('apartando');
        const j = await postJSON('/api/venta/reservar', { serial: b.dataset.serial });
        avisoToast(j.ok ? `Cartón ${b.dataset.serial} apartado` : (j.mensaje || 'No se pudo apartar'));
        cargar();
    });
    $('cats').addEventListener('click', e => {
        const b = e.target.closest('[data-cat]'); if (!b) return;
        cat = b.dataset.cat; guardarLS('b75:color', cat); mostrar = 24; pintar();
    });

    // ---------- Roja: el cliente arma su cartón ----------
    const PL_KEY = 'b75:roja';
    let PL = leerLS(PL_KEY, null);
    let plSel = null;          // casilla que se está eligiendo {c, i}
    let DIS = [], disenoId = null;
    const vacia = () => Array.from({ length: 25 }, (_, i) => i === 12 ? 0 : null);
    const faltanEn = carta => carta.filter((x, i) => i !== 12 && !x).length;
    function plAjustar() {
        const n = V ? V.cartas_por_carton : 4;
        if (!Array.isArray(PL)) PL = [];
        PL = PL.slice(0, n).map(x => Array.isArray(x) && x.length === 25 ? x : vacia());
        while (PL.length < n) PL.push(vacia());
    }
    function plGuardar() { guardarLS(PL_KEY, PL); }
    function pintarRoja() {
        if (!V || cat !== 'roja') return;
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
        $('pl-guardar-dis').disabled = total > 0;
        $('pl-guardar-dis').textContent = disenoId ? 'Guardar cambios' : 'Guardar diseño';
    }
    const ORDEN = [].concat(...[0, 1, 2, 3, 4].map(col => [0, 1, 2, 3, 4].map(r => r * 5 + col))).filter(i => i !== 12);
    function abrirPicker(c, i) {
        plSel = { c, i };
        const col = i % 5, carta = PL[c];
        const usados = new Set(carta.filter((x, k) => k % 5 === col && k !== i && x));
        $('pl-picker-tit').textContent = `Carta ${c + 1} · ${'BINGO'[col]} (del ${col * 15 + 1} al ${col * 15 + 15})`;
        $('pl-picker-nums').innerHTML = Array.from({ length: 15 }, (_, k) => col * 15 + 1 + k).map(n =>
            `<button type="button" data-n="${n}" class="${carta[i] === n ? 'on' : ''}" ${usados.has(n) ? 'disabled' : ''}>${n}</button>`).join('');
        $('pl-picker').classList.add('on');
        pintarRoja();
    }
    function cerrarPicker() { plSel = null; $('pl-picker').classList.remove('on'); pintarRoja(); }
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
        plGuardar(); pintarRoja();
    });
    $('pl-limpiar').addEventListener('click', () => {
        if (!confirm('¿Borrar todos los números de tu cartón?')) return;
        PL = null; disenoId = null; plAjustar(); plGuardar(); $('pl-disenos').value = ''; $('pl-borrar-dis').hidden = true; pintarRoja();
    });
    async function cargarDisenos() {
        if (!window.LOGUEADO) return;
        const j = await (await fetch('/api/disenos')).json();
        pintarDisenos(j.disenos || []);
    }
    function pintarDisenos(lista) {
        DIS = lista;
        $('pl-disenos').innerHTML = `<option value="">${DIS.length ? 'Mis diseños guardados' : 'Aún no tienes diseños guardados'}</option>` +
            DIS.map(d => `<option value="${d.id}" ${d.id === disenoId ? 'selected' : ''}>${escHTML(d.nombre)}</option>`).join('');
        $('pl-borrar-dis').hidden = !disenoId;
    }
    $('pl-disenos').addEventListener('change', () => {
        const d = DIS.find(x => String(x.id) === $('pl-disenos').value);
        disenoId = d ? d.id : null;
        $('pl-borrar-dis').hidden = !d;
        if (!d) { pintarRoja(); return; }
        PL = JSON.parse(JSON.stringify(d.cartas)); plAjustar(); plGuardar(); pintarRoja();
        avisoToast(`Cargaste "${d.nombre}". Puedes jugarlo o cambiar números y guardar los cambios.`);
    });
    $('pl-borrar-dis').addEventListener('click', async () => {
        const d = DIS.find(x => x.id === disenoId); if (!d) return;
        if (!confirm(`¿Borrar el diseño "${d.nombre}"? Tu cartón actual no cambia.`)) return;
        disenoId = null;
        const j = await postJSON('/api/disenos', { accion: 'borrar', id: d.id });
        pintarDisenos(j.disenos || []); pintarRoja();
    });
    $('pl-guardar-dis').addEventListener('click', async () => {
        if (!window.LOGUEADO) { location.href = '/login?next=/comprar'; return; }
        let nombre = '';
        if (!disenoId) { nombre = prompt('Nombre del diseño:', 'Mi diseño'); if (nombre === null) return; }
        const j = await postJSON('/api/disenos', { accion: 'guardar', id: disenoId, nombre, cartas: PL.map(x => x.map(n => n || 0)) });
        avisoToast(j.mensaje || (j.ok ? 'Guardado' : 'No se pudo guardar'));
        if (j.ok) {
            if (!disenoId) { const d = j.disenos[j.disenos.length - 1]; disenoId = d ? d.id : null; }
            pintarDisenos(j.disenos || []); pintarRoja();
        }
    });
    $('pl-apartar').addEventListener('click', async () => {
        if (!window.LOGUEADO) { location.href = '/login?next=/comprar'; return; }
        if (bloqueo()) { avisoToast(bloqueo()); return; }
        const b = $('pl-apartar'); b.disabled = true;
        const j = await postJSON('/api/venta/roja', { cartas: PL.map(x => x.map(n => n || 0)), guardar: $('pl-guardar').checked, diseno_id: disenoId });
        b.disabled = false;
        if (!j.ok) { avisoToast(j.mensaje || 'No se pudo apartar'); return; }
        CAT[j.serial] = j.cartas;
        const g = { nuevo: ' · diseño guardado', actualizado: ' · diseño actualizado', lleno: ' · ya tienes 20 diseños' }[j.guardado] || '';
        avisoToast(`Cartón Rojo ${j.serial} apartado para ti` + g);
        cargarDisenos();
        cargar();
    });
    cargarDisenos();

    // ---------- Encuestas múltiples ----------
    async function cargarEncuesta() {
        const j = await (await fetch('/api/encuesta')).json();
        pintarEncuestas(j.encuestas || (j.encuesta ? [j.encuesta] : []));
    }
    function pintarEncuestas(lista) {
        const caja = $('encuesta');
        caja.hidden = !lista || !lista.length;
        if (!lista || !lista.length) return;
        caja.innerHTML = lista.map(e => {
            const votado = !!e.mi_voto;
            const mostrarVotos = !!e.mostrar_votos;
            return `<div class="enc-bloque" data-eid="${e.id}">
                <div class="etiqueta-chica">ENCUESTA ACTIVA · +${e.puntos} PUNTOS POR RESPONDER</div>
                <h2 class="enc-preg">${escHTML(e.pregunta)}</h2>
                <div class="enc-ops">${e.opciones.map(o => {
                    const pct = votado && e.porcentajes ? (e.porcentajes[o.id] || 0) : 0;
                    const n = votado && e.votos ? (e.votos[o.id] || 0) : 0;
                    const detalle = mostrarVotos ? `${pct} % · ${n} voto${n === 1 ? '' : 's'}` : `${pct} %`;
                    return `<button type="button" class="enc-op ${e.mi_voto === o.id ? 'mio' : ''}" data-eid="${e.id}" data-op="${escHTML(o.id)}" ${votado ? 'disabled' : ''}>
                        <span class="enc-txt">${escHTML(o.texto)}</span>
                        ${votado ? `<span class="enc-barra"><i style="width:${pct}%"></i></span><span class="enc-pct">${detalle}</span>` : '<span class="enc-votar">Votar</span>'}
                    </button>`;
                }).join('')}</div>
                <p class="sub" style="margin:8px 0 0">${votado
                    ? (mostrarVotos ? `Gracias por votar · ${e.total} voto${e.total === 1 ? '' : 's'} en total` : 'Gracias por votar.')
                    : (window.LOGUEADO ? 'Un voto por cuenta.' : 'Inicia sesión para votar.')}</p>
            </div>`;
        }).join('<hr class="enc-sep">');
    }
    $('encuesta').addEventListener('click', async e => {
        const b = e.target.closest('[data-op]'); if (!b || b.disabled) return;
        if (!window.LOGUEADO) { location.href = '/login?next=/comprar'; return; }
        const j = await postJSON('/api/encuesta/votar', { encuesta_id: Number(b.dataset.eid), opcion: b.dataset.op });
        if (!j.ok) { avisoToast(j.mensaje); return; }
        avisoToast(`¡Gracias! Ganaste +${(j.encuesta || {}).puntos || 2} puntos`);
        pintarEncuestas(j.encuestas || (j.encuesta ? [j.encuesta] : []));
        if (window.revisarCuenta) window.revisarCuenta();
    });

    $('ver-mas').addEventListener('click', () => { mostrar += 24; pintar(); });
    $('buscar').addEventListener('input', () => { mostrar = 24; pintar(); });
    $('solo-disp').checked = soloDisp;
    $('solo-disp').addEventListener('change', e => { soloDisp = e.target.checked; guardarLS('b75:solo-disp', soloDisp); pintar(); });
    $('ver-apartados').checked = verApartados;
    $('ver-apartados').addEventListener('change', e => { verApartados = e.target.checked; guardarLS('b75:ver-apartados', verApartados); pintar(); });
    $('btn-azar').addEventListener('click', async () => {
        if (!window.LOGUEADO) { location.href = '/login?next=/comprar'; return; }
        if (bloqueo()) { avisoToast(bloqueo()); return; }
        const btn = $('btn-azar'); btn.disabled = true;
        const j = await postJSON('/api/venta/azar', { categoria: cat, cantidad: Number($('azar-cant').value || 1) });
        btn.disabled = false;
        avisoToast(j.mensaje || (j.ok ? 'Cartones apartados' : 'No se pudo apartar'));
        if (j.ok) cargar();
    });
    $('sel-promos').addEventListener('click', () => abrirPago());

    // ---------- Pago: pagar (con regalos y descuento) o fiar ----------
    let modoPago = 'pago', regalos = 0;
    function abrirPago() {
        const yo = V.yo || {};
        regalos = Math.min(regalos, yo.regalos || 0, V.mi_seleccion.length);
        const pm = V.pago_movil;
        $('datos-pm').innerHTML = pm ? [
            ['Banco', pm.banco], ['Teléfono', pm.telefono], ['Cédula / RIF', pm.cedula], ['Titular', pm.titular],
        ].map(([k, v]) => `<div class="dpm"><span>${k}</span><b>${escHTML(v)}</b><button type="button" class="copiar" data-v="${escHTML(v)}">Copiar</button></div>`).join('')
            : '<p class="sub">El pago móvil no está configurado todavía.</p>';
        $('sel-pago').innerHTML = `<div class="dpm sel-lista"><span>Cartones</span><b>${V.mi_seleccion.map(s => `<span class="chip-sel cat-${s.categoria}">${escHTML(s.serial)} <a href="#" data-soltar="${escHTML(s.serial)}" title="Quitar">×</a></span>`).join(' ')}</b></div>`;
        const puedeFiar = yo.fiado_semana > 0 && !V.fiado_pausado;
        $('tab-fiar').disabled = !puedeFiar;
        $('tab-fiar').title = V.fiado_pausado ? 'Crédito KyD está pausado por ahora' : (yo.fiado_semana ? '' : 'Disponible desde el rango Plata');
        if (!puedeFiar) modoPago = 'pago';
        $('fiar-dias').textContent = V.fiado_dias || 3;
        $('fiar-cupo').textContent = yo.fiado_semana ? `Tienes cupo de ${yo.fiado_semana} cartón(es) por semana con Crédito KyD. Esta semana llevas ${yo.fiado_usado}.` : '';
        $('fiar-monto').textContent = bs(V.mi_seleccion.length * V.precio);
        $('pago-msg').textContent = ''; $('fiar-msg').textContent = '';
        pintarModo();
        cotizar();
        $('modal-pago').classList.add('on');
    }
    function pintarModo() {
        document.querySelectorAll('#pago-tabs [data-modo]').forEach(b => b.classList.toggle('on', b.dataset.modo === modoPago));
        $('modo-pago').hidden = modoPago !== 'pago';
        $('modo-fiar').hidden = modoPago !== 'fiar';
        const yo = V.yo || {};
        $('regalo-sel').hidden = !yo.regalos;
        $('reg-disp').textContent = yo.regalos || 0;
        $('reg-n').textContent = regalos;
    }
    async function cotizar() {
        const q = await postJSON('/api/venta/cotizar', { regalos });
        if (!q.ok) return;
        $('pago-monto').textContent = bs(q.total);
        $('pago-aplicado').textContent = q.aplicado ? 'Se aplicó: ' + q.aplicado : '';
        const gratis = q.total <= 0;
        $('pago-datos').hidden = gratis;
        $('campos-pago').hidden = gratis;
        $('btn-reportar').textContent = gratis ? 'USAR MIS REGALOS' : 'REPORTAR PAGO';
    }
    $('pago-tabs').addEventListener('click', e => {
        const b = e.target.closest('[data-modo]'); if (!b || b.disabled) return;
        modoPago = b.dataset.modo; pintarModo();
    });
    $('reg-mas').addEventListener('click', () => { regalos = Math.min(regalos + 1, (V.yo || {}).regalos || 0, V.mi_seleccion.length); pintarModo(); cotizar(); });
    $('reg-menos').addEventListener('click', () => { regalos = Math.max(0, regalos - 1); pintarModo(); cotizar(); });
    $('btn-pagar').addEventListener('click', abrirPago);
    document.querySelectorAll('#modal-pago [data-cerrar]').forEach(b => b.addEventListener('click', () => $('modal-pago').classList.remove('on')));
    $('modal-pago').addEventListener('click', async e => {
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
        const fd = new FormData(e.target);
        fd.set('modo', 'pago');
        fd.set('regalos', String(regalos));
        const btn = $('btn-reportar'); btn.disabled = true;
        let j = { ok: false, mensaje: 'Error de conexión' };
        try {
            const r = await fetch('/api/venta/pagar', { method: 'POST', headers: { 'X-CSRF': CSRF }, body: fd });
            j = await r.json();
        } catch (er) { }
        btn.disabled = false;
        const m = $('pago-msg');
        m.textContent = j.mensaje || '';
        m.className = 'msg-admin ' + (j.ok ? 'ok' : 'error');
        if (j.ok) setTimeout(() => { location.href = '/mis-cartones'; }, 1400);
    });
    $('btn-fiar').addEventListener('click', async () => {
        const j = await postJSON('/api/venta/pagar', { modo: 'fiar', acepto: $('fiar-acepto').checked });
        const m = $('fiar-msg');
        m.textContent = j.mensaje || '';
        m.className = 'msg-admin ' + (j.ok ? 'ok' : 'error');
        if (j.ok) setTimeout(() => { location.href = '/mis-cartones'; }, 1600);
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
