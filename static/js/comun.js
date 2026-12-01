// Utilidades compartidas: reglas del Bingo 75, dibujo de cartas, insignias e íconos.
const LETRAS = 'BINGO';
const CENTRO = 12;
const letraDe = n => LETRAS[Math.floor((n - 1) / 15)];
const etiqueta = n => `${letraDe(n)}-${n}`;
const CSRF = document.querySelector('meta[name="csrf"]').content;
const NOMBRE_COLOR = { amarilla: 'Amarilla', azul: 'Azul', roja: 'Roja' };
const NOMBRE_RANGO = { bronce: 'Bronce', plata: 'Plata', oro: 'Oro', platino: 'Platino' };

const PATRONES_RAPIDO = (() => {
    const p = [];
    for (let r = 0; r < 5; r++) p.push(['Línea horizontal ' + (r + 1), [0, 1, 2, 3, 4].map(c => r * 5 + c)]);
    for (let c = 0; c < 5; c++) p.push(['Línea vertical ' + LETRAS[c], [0, 1, 2, 3, 4].map(r => r * 5 + c)]);
    p.push(['Diagonal ↘', [0, 6, 12, 18, 24]], ['Diagonal ↙', [4, 8, 12, 16, 20]],
           ['4 esquinas', [0, 4, 20, 24]], ['Cruz pequeña', [7, 11, 12, 13, 17]],
           ['Cruz grande', [2, 10, 14, 22]]);
    return p;
})();

// Igual que evaluar() del servidor: cuánto le falta a una carta para el premio.
// faltanIdx = casillas que completarían el premio (todas las de los patrones más cercanos).
function progreso(numeros, bolasSet, premio, figuraMask) {
    if (typeof premio === 'string') premio = { tipo: premio, mask: figuraMask };
    const tipo = premio.tipo || premio.id;
    const cub = numeros.map(n => n === 0 || bolasSet.has(n));
    if (tipo === 'doce' && !premio.mask) {
        const llevas = cub.filter((ok, i) => ok && i !== CENTRO).length;
        return { faltan: Math.max(0, 12 - llevas), patron: '12 números', faltanIdx: [], patronIdx: [] };
    }
    let patrones;
    if (tipo === 'rapido') patrones = PATRONES_RAPIDO;
    else if (tipo === 'figura' || tipo === 'doce') patrones = [[premio.figura || 'Figura', premio.mask]];
    else patrones = [['Cartón lleno', [...Array(25).keys()]]];
    let mejor = null;
    const idxFaltan = new Set();
    const idxPatron = new Set();   // todas las casillas de los patrones más cercanos
    for (const [nombre, idxs] of patrones) {
        const faltanAqui = idxs.filter(i => !cub[i]);
        if (!mejor || faltanAqui.length < mejor.faltan) {
            mejor = { faltan: faltanAqui.length, patron: nombre };
            idxFaltan.clear();
            idxPatron.clear();
        }
        if (faltanAqui.length === mejor.faltan) {
            faltanAqui.forEach(i => idxFaltan.add(i));
            idxs.forEach(i => idxPatron.add(i));
        }
    }
    mejor.faltanIdx = [...idxFaltan];
    mejor.patronIdx = [...idxPatron];
    return mejor;
}

function crearMini(contenedor) {
    contenedor.innerHTML = '';
    for (let i = 0; i < 25; i++) {
        const d = document.createElement('div');
        if (i === CENTRO) d.classList.add('centro');
        contenedor.appendChild(d);
    }
}
function pintarMini(contenedor, mask) {
    const set = new Set(mask);
    [...contenedor.children].forEach((d, i) => d.classList.toggle('on', set.has(i)));
}
function miniHTML(mask, cls = '') {
    const set = new Set(mask || []);
    return `<div class="mini ${cls}">${[...Array(25).keys()].map(i => `<div class="${i === CENTRO ? 'centro' : ''} ${set.has(i) ? 'on' : ''}" style="--i:${i}"></div>`).join('')}</div>`;
}

// Dibuja una carta. opciones: { estatico, onClick(n, celda), onVer(el) }
// El serial se ve siempre y la carta lleva la marca de agua del logo.
function crearCarton(carton, opciones = {}) {
    const el = document.createElement('div');
    const color = carton.categoria || 'amarilla';
    el.className = 'carton cat-' + color + (opciones.estatico ? ' estatico' : '');
    el.dataset.serial = carton.serial;
    const titulo = carton.carton ? `${carton.carton} · CARTA ${carton.idx}` : carton.serial;
    el.innerHTML = `<div class="carton-top"><span class="serial" title="Serial de la carta">${escHTML(titulo)}</span><span class="prog"></span>`
        + (opciones.onVer ? `<button type="button" class="btn-ver" title="Ver esta carta en grande" aria-label="Ver en grande">${ico('expandir')}</button>` : '')
        + `</div><div class="llamas" aria-hidden="true"></div>`;
    const grid = document.createElement('div');
    grid.className = 'carton-grid';
    grid.insertAdjacentHTML('beforeend', '<div class="marca-agua" aria-hidden="true"></div>');
    for (const l of LETRAS) grid.insertAdjacentHTML('beforeend', `<div class="h">${l}</div>`);
    carton.numeros.forEach((n, i) => {
        const c = document.createElement('div');
        c.className = 'casilla';
        c.dataset.i = i;
        if (n === 0) {
            c.classList.add('libre');
            c.innerHTML = '<span>LIBRE</span>';
        } else {
            c.dataset.n = n;
            c.innerHTML = `<span>${n}</span>`;
            if (opciones.onClick) c.addEventListener('click', () => opciones.onClick(n, c));
        }
        grid.appendChild(c);
    });
    el.appendChild(grid);
    el.insertAdjacentHTML('beforeend', `<div class="serial-pie">${escHTML(carton.serial)} · ${NOMBRE_COLOR[color] || ''}</div>`);
    if (opciones.onVer) el.querySelector('.btn-ver').addEventListener('click', e => { e.stopPropagation(); opciones.onVer(el); });
    return el;
}

async function postJSON(url, datos) {
    const r = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF': CSRF },
        body: JSON.stringify(datos || {}),
    });
    let j = {};
    try { j = await r.json(); } catch (e) { j = { ok: false, mensaje: 'Error de conexión' }; }
    return j;
}

// Íconos propios (SVG de línea): ico('check'), ico('reloj')...
const ICONOS = {
    check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    reloj: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    cruz: '<path d="M7 7l10 10M17 7L7 17"/>',
    no: '<circle cx="12" cy="12" r="9"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7"/>',
    trofeo: '<path d="M8 4h8v5a4 4 0 0 1-8 0z"/><path d="M8 6H5a3 3 0 0 0 3 4M16 6h3a3 3 0 0 1-3 4"/><path d="M12 13v4M8.5 20h7M10 17h4"/>',
    regalo: '<rect x="4" y="10" width="16" height="10" rx="1.5"/><path d="M3 7.5h18v3H3zM12 7.5V20M12 7.5c-1.5-3-5-3.5-5-1.2 0 1.7 3 1.2 5 1.2zM12 7.5c1.5-3 5-3.5 5-1.2 0 1.7-3 1.2-5 1.2z"/>',
    candado: '<rect x="5.5" y="10.5" width="13" height="9.5" rx="2"/><path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5"/>',
    bandera: '<path d="M6 21V4M6 4h11l-2 4 2 4H6"/>',
    bola: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4.5"/><path d="M7.2 6.6a7 7 0 0 1 3-1.6"/>',
    expandir: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    contraer: '<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>',
    whatsapp: '<path d="M4 20l1.3-4A8 8 0 1 1 8 18.7z"/><path d="M9 9.2c.3 2.2 2.4 4.3 4.6 4.7l1.1-1.1 1.8.9c-.2 1.2-1.2 1.9-2.3 1.7-3.4-.5-6-3.1-6.5-6.5-.2-1.1.5-2.1 1.7-2.3l.9 1.8z"/>',
    historial: '<path d="M4 12a8 8 0 1 0 2.4-5.7L4 8.6"/><path d="M4 4v4.6h4.6M12 8v4.5l3 1.8"/>',
    vista1: '<rect x="6" y="4" width="12" height="16" rx="2"/>',
    vista2: '<rect x="3" y="5" width="8" height="14" rx="1.5"/><rect x="13" y="5" width="8" height="14" rx="1.5"/>',
    vista4: '<rect x="3.5" y="3.5" width="7.5" height="7.5" rx="1.5"/><rect x="13" y="3.5" width="7.5" height="7.5" rx="1.5"/><rect x="3.5" y="13" width="7.5" height="7.5" rx="1.5"/><rect x="13" y="13" width="7.5" height="7.5" rx="1.5"/>',
    vistaT: '<path d="M4 5h4M10 5h4M16 5h4M4 12h4M10 12h4M16 12h4M4 19h4M10 19h4M16 19h4"/>',
    izq: '<path d="M15 5l-7 7 7 7"/>',
    der: '<path d="M9 5l7 7-7 7"/>',
    fuego: '<path d="M12 21c-4 0-6.5-2.6-6.5-6.2 0-3.3 2.4-5 3.6-7.8.7 1.8 1.6 2.7 2.6 3 0-3 1.2-5.6 3.3-7 0 3.6 3.5 5.6 3.5 10.6 0 4.6-3 7.4-6.5 7.4z"/>',
    estrella: '<path d="M12 3.5l2.6 5.4 5.9.8-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8L3.5 9.7l5.9-.8z"/>',
};
const ico = (n, cls = 'ico-in') => `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONOS[n] || ''}</svg>`;
// Insignias de rango: cada una con su forma (Bronce rombo, Plata triángulo, Oro esfera, Platino hexágono con estrella)
// y un destello mínimo que la recorre de vez en cuando.
const FORMA_RANGO = {
    bronce: 'M12 1.8 22.2 12 12 22.2 1.8 12Z',
    plata: 'M12 2.2 22.4 20.6H1.6Z',
    oro: 'M12 2a10 10 0 1 0 0.01 0Z',
    platino: 'M12 1.6 21.2 6.8v10.4L12 22.4 2.8 17.2V6.8Z',
};
const COLORES_RANGO = {
    bronce: ['#f3c29a', '#c47a3f', '#6b3a19'], plata: ['#ffffff', '#c3cad1', '#69727a'],
    oro: ['#fff3c4', '#e2b440', '#7a5410'], platino: ['#ffffff', '#cfd8ff', '#6b7896'],
};
function figuraRango(r, tam = 18) {
    const [a, b, c] = COLORES_RANGO[r] || COLORES_RANGO.bronce;
    const d = FORMA_RANGO[r] || FORMA_RANGO.bronce;
    const extra = r === 'platino' ? '<path d="M12 7.2l1.4 2.9 3.2.4-2.3 2.2.6 3.1-2.9-1.5-2.9 1.5.6-3.1-2.3-2.2 3.2-.4z" fill="#fff" opacity="0.92"/>'
        : r === 'oro' ? '<circle cx="12" cy="12" r="5.2" fill="none" stroke="#fff6cf" stroke-width="1.3" opacity="0.85"/><circle cx="12" cy="12" r="2" fill="#fff6cf" opacity="0.9"/>'
        : r === 'plata' ? '<path d="M12 9.2 16.6 17.4H7.4Z" fill="none" stroke="#fff" stroke-width="1.1" opacity="0.8"/>'
        : '<path d="M12 6.8 17.2 12 12 17.2 6.8 12Z" fill="none" stroke="#fde0c4" stroke-width="1.1" opacity="0.85"/>';
    return `<svg class="fig-rango" width="${tam}" height="${tam}" viewBox="0 0 24 24" aria-hidden="true">
        <defs><linearGradient id="gr-${r}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="0.5" stop-color="${b}"/><stop offset="1" stop-color="${c}"/></linearGradient>
        <clipPath id="cl-${r}"><path d="${d}"/></clipPath></defs>
        <path d="${d}" fill="url(#gr-${r})" stroke="${c}" stroke-width="0.8"/>${extra}
        <g clip-path="url(#cl-${r})"><rect class="destello" x="-14" y="-4" width="7" height="32" fill="#fff" opacity="0.7" transform="rotate(25 12 12)"/></g></svg>`;
}
const insignia = r => r ? `<span class="insignia2 r-${r}">${figuraRango(r)}<b>${NOMBRE_RANGO[r] || r}</b></span>` : '';

const bs = n => new Intl.NumberFormat('es-VE', { maximumFractionDigits: 2 }).format(n || 0) + ' Bs';
const escHTML = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const mmss = s => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

// Monto que sube contando (para los premios)
function contarHasta(el, valor, ms = 1100) {
    const desde = Number(el.dataset.valor || 0);
    el.dataset.valor = valor;
    if (desde === valor || matchMedia('(prefers-reduced-motion: reduce)').matches) { el.textContent = bs(valor); return; }
    const t0 = performance.now();
    const paso = t => {
        const k = Math.min(1, (t - t0) / ms), e = 1 - Math.pow(1 - k, 3);
        el.textContent = bs(Math.round(desde + (valor - desde) * e));
        if (k < 1) requestAnimationFrame(paso);
    };
    requestAnimationFrame(paso);
}

// Cartas en miniatura (las N cartas de un cartón), con marca de agua
function miniCartasHTML(cartas) {
    return `<div class="minis minis-${cartas.length}">` + cartas.map(nums =>
        `<div class="mini-carta"><div class="mc-h">${[...LETRAS].map(l => `<b>${l}</b>`).join('')}</div><div class="mc-g">` +
        nums.map(n => n ? `<span>${n}</span>` : '<span class="lib">★</span>').join('') + '</div></div>').join('') + '</div>';
}

function avisoToast(texto) {
    let cont = document.getElementById('toasts');
    if (!cont) { cont = document.createElement('div'); cont.id = 'toasts'; document.body.appendChild(cont); }
    const t = document.createElement('div');
    t.className = 'toast';
    t.textContent = texto;
    cont.appendChild(t);
    setTimeout(() => t.remove(), 4500);
}

function guardarLS(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { } }
function leerLS(k, defecto) { try { const v = localStorage.getItem(k); return v === null ? defecto : JSON.parse(v); } catch (e) { return defecto; } }
