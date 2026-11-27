// Utilidades compartidas: reglas del Bingo 75 y dibujo de cartones.
const LETRAS = 'BINGO';
const CENTRO = 12;
const letraDe = n => LETRAS[Math.floor((n - 1) / 15)];
const etiqueta = n => `${letraDe(n)}-${n}`;
const CSRF = document.querySelector('meta[name="csrf"]').content;

const PATRONES_RAPIDO = (() => {
    const p = [];
    for (let r = 0; r < 5; r++) p.push(['Línea horizontal ' + (r + 1), [0, 1, 2, 3, 4].map(c => r * 5 + c)]);
    for (let c = 0; c < 5; c++) p.push(['Línea vertical ' + LETRAS[c], [0, 1, 2, 3, 4].map(r => r * 5 + c)]);
    p.push(['Diagonal ↘', [0, 6, 12, 18, 24]], ['Diagonal ↙', [4, 8, 12, 16, 20]],
           ['4 esquinas', [0, 4, 20, 24]], ['Cruz pequeña', [7, 11, 12, 13, 17]],
           ['Cruz grande', [2, 10, 14, 22]]);
    return p;
})();

// Igual que evaluar() del servidor: cuánto le falta a un cartón para el premio.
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

// Dibuja un cartón. opciones: { estatico, onClick(n, celda) }
function crearCarton(carton, opciones = {}) {
    const el = document.createElement('div');
    el.className = 'carton' + (opciones.estatico ? ' estatico' : '') + (carton.categoria ? ' cat-' + carton.categoria : '');
    el.dataset.serial = carton.serial;
    el.innerHTML = `<div class="carton-top"><span class="serial">${carton.carton ? `CARTÓN #${carton.carton} · CARTA ${carton.idx}` : `CARTÓN #${carton.serial}`}</span><span class="prog"></span></div>`;
    const grid = document.createElement('div');
    grid.className = 'carton-grid';
    for (const l of LETRAS) grid.insertAdjacentHTML('beforeend', `<div class="h">${l}</div>`);
    carton.numeros.forEach((n, i) => {
        const c = document.createElement('div');
        c.className = 'casilla';
        c.dataset.i = i;
        if (n === 0) {
            c.classList.add('libre');
            c.innerHTML = '<span>★<br>LIBRE</span>';
            c.style.textAlign = 'center';
        } else {
            c.dataset.n = n;
            c.innerHTML = `<span>${n}</span>`;
            if (opciones.onClick) c.addEventListener('click', () => opciones.onClick(n, c));
        }
        grid.appendChild(c);
    });
    el.appendChild(grid);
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
};
const ico = (n, cls = 'ico-in') => `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONOS[n] || ''}</svg>`;

const bs = n => new Intl.NumberFormat('es-VE', { maximumFractionDigits: 2 }).format(n) + ' Bs';
const escHTML = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const mmss = s => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

// Cartas en miniatura (las N cartas de un cartón)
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
