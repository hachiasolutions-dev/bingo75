// Generador de imágenes y GIF para el grupo de WhatsApp (canvas, sin IA).
// Cartas blancas; las casillas de cada bingo llevan un CHIP dorado en el centro.
const Imagenes = (() => {
    const ORO = '#c5a059', ORO_CLARO = '#ffe082', CREMA = '#f4efe3';
    const cache = {};
    const cargarImg = src => cache[src] || (cache[src] = new Promise(res => { const i = new Image(); i.onload = () => res(i); i.onerror = () => res(null); i.src = src; }));

    function redondeado(ctx, x, y, w, h, r) {
        ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
        ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
    }
    function texto(ctx, t, x, y, { tam = 40, color = '#fff', peso = 900, fuente = 'Montserrat', alinear = 'center' } = {}) {
        ctx.save(); ctx.font = `${peso} ${tam}px ${fuente}, Arial, sans-serif`; ctx.fillStyle = color; ctx.textAlign = alinear; ctx.textBaseline = 'middle';
        ctx.fillText(t, x, y); ctx.restore();
    }
    function textoOro(ctx, t, x, y, tam) {
        ctx.save(); ctx.font = `900 ${tam}px Montserrat, Arial, sans-serif`; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        const w = ctx.measureText(t).width; const g = ctx.createLinearGradient(x - w / 2, y - tam / 2, x + w / 2, y + tam / 2);
        g.addColorStop(0, '#a8823c'); g.addColorStop(0.45, '#ffe9a8'); g.addColorStop(0.55, '#f3dca0'); g.addColorStop(1, '#a8823c');
        ctx.fillStyle = g; ctx.shadowColor = 'rgba(0,0,0,0.6)'; ctx.shadowBlur = 12; ctx.fillText(t, x, y); ctx.restore();
    }
    async function fondo(ctx, W, H) {
        await document.fonts.load('900 60px Montserrat').catch(() => {});
        const f = await cargarImg('/static/img/fondo-1920.jpg');
        ctx.fillStyle = '#050505'; ctx.fillRect(0, 0, W, H);
        if (f) { const s = Math.max(W / f.width, H / f.height); ctx.drawImage(f, (W - f.width * s) / 2, (H - f.height * s) / 2, f.width * s, f.height * s); }
        ctx.fillStyle = 'rgba(0,0,0,0.62)'; ctx.fillRect(0, 0, W, H);
        const g = ctx.createRadialGradient(W / 2, H * 0.15, 10, W / 2, H * 0.15, W * 0.8);
        g.addColorStop(0, 'rgba(197,160,89,0.22)'); g.addColorStop(1, 'rgba(0,0,0,0)'); ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
        const k = W / 1080;
        ctx.strokeStyle = 'rgba(197,160,89,0.75)'; ctx.lineWidth = 6 * k; redondeado(ctx, 24 * k, 24 * k, W - 48 * k, H - 48 * k, 36 * k); ctx.stroke();
        ctx.strokeStyle = 'rgba(197,160,89,0.25)'; ctx.lineWidth = 2 * k; redondeado(ctx, 40 * k, 40 * k, W - 80 * k, H - 80 * k, 28 * k); ctx.stroke();
    }
    async function logo(ctx, x, y, tam, alfa = 1) {
        const l = await cargarImg('/static/img/logo-512.png'); if (!l) return;
        ctx.save(); ctx.globalAlpha = alfa; ctx.shadowColor = 'rgba(197,160,89,0.6)'; ctx.shadowBlur = tam * 0.12;
        ctx.drawImage(l, x - tam / 2, y - tam / 2, tam, tam); ctx.restore();
    }
    async function marcaAgua(ctx, W, H) {
        const l = await cargarImg('/static/img/logo-512.png'); if (!l) return;
        ctx.save(); ctx.globalAlpha = 0.07; const t = W * 0.75; ctx.drawImage(l, W - t * 0.7, H - t * 0.75, t, t); ctx.restore();
        const k = W / 1080; ctx.save(); ctx.globalAlpha = 0.55; ctx.drawImage(l, W - 150 * k, H - 150 * k, 90 * k, 90 * k); ctx.restore();
        // Texto en diagonal repetido: BINGO 75 · KyD (dificulta que copien la imagen)
        ctx.save(); ctx.globalAlpha = 0.05; ctx.fillStyle = '#fff'; ctx.font = `900 ${34 * k}px Montserrat, sans-serif`;
        ctx.translate(W / 2, H / 2); ctx.rotate(-Math.PI / 7);
        for (let y = -H; y < H; y += 150 * k) for (let x = -W; x < W; x += 420 * k) ctx.fillText('BINGO 75 · KyD', x + ((y / (150 * k)) % 2 ? 210 * k : 0), y);
        ctx.restore();
    }
    function chip(ctx, cx, cy, r) {
        if (r <= 0.5) return;
        ctx.save();
        ctx.shadowColor = 'rgba(0,0,0,0.35)'; ctx.shadowBlur = r * 0.35; ctx.shadowOffsetY = r * 0.12;
        const g = ctx.createRadialGradient(cx - r * 0.35, cy - r * 0.35, r * 0.1, cx, cy, r);
        g.addColorStop(0, '#fff3c4'); g.addColorStop(0.45, '#e3c27a'); g.addColorStop(1, '#9a7330');
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill();
        ctx.shadowColor = 'transparent';
        ctx.strokeStyle = 'rgba(255,255,255,0.55)'; ctx.lineWidth = Math.max(1, r * 0.1);
        ctx.beginPath(); ctx.arc(cx, cy, r * 0.68, 0, Math.PI * 2); ctx.stroke();
        ctx.restore();
    }
    // Carta 5x5 blanca; las casillas de la forma llevan chip dorado. escala(i) permite animar cada chip.
    function carta(ctx, x, y, lado, mask, { numeros = null, titulo = true, escala = null } = {}) {
        const set = new Set(mask || []), gap = lado * 0.025, cab = titulo ? lado * 0.16 : 0;
        const celda = (lado - gap * 6) / 5;
        ctx.save(); ctx.fillStyle = '#111'; redondeado(ctx, x, y, lado, lado + cab, lado * 0.05); ctx.fill();
        ctx.strokeStyle = ORO; ctx.lineWidth = Math.max(2, lado * 0.008); ctx.stroke();
        if (titulo) [...'BINGO'].forEach((l, c) => texto(ctx, l, x + gap + c * (celda + gap) + celda / 2, y + cab * 0.55, { tam: cab * 0.62, color: ORO }));
        for (let i = 0; i < 25; i++) {
            const r = Math.floor(i / 5), c = i % 5, cx = x + gap + c * (celda + gap), cy = y + cab + gap + r * (celda + gap);
            redondeado(ctx, cx, cy, celda, celda, celda * 0.2);
            ctx.fillStyle = i === 12 ? '#e9d9ad' : CREMA; ctx.fill();
            if (i === 12) texto(ctx, '★', cx + celda / 2, cy + celda / 2, { tam: celda * 0.42, color: '#9a7330' });
            else if (numeros) texto(ctx, String(numeros[i]), cx + celda / 2, cy + celda / 2 + 1, { tam: celda * 0.4, color: '#1a1a1a' });
            if (set.has(i)) chip(ctx, cx + celda / 2, cy + celda / 2, celda * 0.33 * (escala ? escala(i) : 1));
        }
        ctx.restore();
        return lado + cab;
    }
    const bs = n => new Intl.NumberFormat('es-VE', { maximumFractionDigits: 2 }).format(n) + ' Bs';
    const EJ_DOCE = [0, 1, 2, 3, 4, 20, 21, 22, 23, 24, 11, 13];
    const EJ_RAPIDO = [10, 11, 12, 13, 14];
    const muestra = p => p.tipo === 'rapido' ? EJ_RAPIDO : p.tipo === 'lleno' ? [...Array(25).keys()] : (p.mask || EJ_DOCE);
    const subtitulo = p => p.tipo === 'rapido' ? 'Líneas, esquinas o cruces' : p.tipo === 'lleno' ? 'Los 24 números'
        : p.tipo === 'doce' && !p.mask ? '12 de tus 24 números' : (p.limite ? `${p.figura} · bola ${p.limite}` : p.figura);
    function pie(ctx, W, D, y) {
        if (D.imagen && D.imagen.mostrar_enlace && D.imagen.enlace) texto(ctx, D.imagen.enlace, W / 2, y, { tam: W * 0.022, color: '#9a9a9a', peso: 700, fuente: 'Inter' });
    }

    const PLANTILLAS = {
        async cartel(ctx, W, H, D) {
            await fondo(ctx, W, H);
            await logo(ctx, W / 2, 175, 250);
            textoOro(ctx, 'BINGO 75 EN VIVO', W / 2, 340, 78);
            texto(ctx, D.venta.proximo_canto || 'Próximo canto muy pronto', W / 2, 405, { tam: 36, color: '#fff', peso: 700 });
            const premios = D.estado.premios.slice(0, 6);
            const n = premios.length, sep = 24, ancho = Math.min(210, (W - 160 - sep * (n - 1)) / n), x0 = (W - (ancho * n + sep * (n - 1))) / 2;
            premios.forEach((p, k) => {
                const x = x0 + k * (ancho + sep);
                carta(ctx, x, 470, ancho, muestra(p), { titulo: false });
                texto(ctx, p.nombre.toUpperCase(), x + ancho / 2, 470 + ancho + 28, { tam: Math.min(25, ancho * 0.12), color: ORO_CLARO });
                texto(ctx, subtitulo(p), x + ancho / 2, 470 + ancho + 62, { tam: Math.min(19, ancho * 0.09), color: '#cfcfcf', peso: 700, fuente: 'Inter' });
            });
            ctx.fillStyle = 'rgba(197,160,89,0.14)'; redondeado(ctx, 110, 800, W - 220, 150, 26); ctx.fill();
            ctx.strokeStyle = 'rgba(197,160,89,0.6)'; ctx.lineWidth = 2; ctx.stroke();
            texto(ctx, `1 CARTÓN (${D.venta.cartas_por_carton} CARTAS) · ${bs(D.venta.precio)}`, W / 2, 845, { tam: 38, color: '#fff' });
            const promos = D.venta.promos.map(p => p.tipo === 'nxm' ? p.etiqueta : `${p.etiqueta}: ${p.cantidad} x ${bs(p.precio)}`).join('   ·   ');
            texto(ctx, promos || 'Compra tus cartones en la página', W / 2, 905, { tam: 26, color: ORO_CLARO, peso: 700, fuente: 'Inter' });
            pie(ctx, W, D, 1000);
            await marcaAgua(ctx, W, H);
        },
        async figura(ctx, W, H, D) {
            await fondo(ctx, W, H);
            await logo(ctx, 150, 150, 170);
            const f = D.estado.premios.find(p => p.id === 'figura') || { figura: D.estado.figura.nombre, mask: D.estado.figura.mask };
            texto(ctx, 'FIGURA DEL CANTO', W / 2 + 70, 120, { tam: 34, color: '#cfcfcf', peso: 700, fuente: 'Inter' });
            textoOro(ctx, f.figura.toUpperCase(), W / 2 + 70, 185, 72);
            carta(ctx, (W - 590) / 2, 265, 590, f.mask);
            texto(ctx, 'Completa las casillas con chip en una de tus cartas', W / 2, 1000, { tam: 28, color: '#fff', peso: 700, fuente: 'Inter' });
            await marcaAgua(ctx, W, H);
        },
        async rapido(ctx, W, H) {
            await fondo(ctx, W, H);
            await logo(ctx, W / 2, 130, 170);
            textoOro(ctx, 'BINGO RÁPIDO', W / 2, 265, 70);
            texto(ctx, 'Gana con cualquiera de estas formas', W / 2, 320, { tam: 28, color: '#fff', peso: 700, fuente: 'Inter' });
            const lado = 160, cols = 5, sep = 26, x0 = (W - (lado * cols + sep * (cols - 1))) / 2;
            PATRONES_RAPIDO.forEach(([nombre, idxs], k) => {
                const c = k % cols, r = Math.floor(k / cols), x = x0 + c * (lado + sep), y = 370 + r * 230;
                carta(ctx, x, y, lado, idxs, { titulo: false });
                texto(ctx, nombre.replace('Línea horizontal', 'Horizontal').replace('Línea vertical', 'Vertical'), x + lado / 2, y + lado + 26, { tam: 20, color: ORO_CLARO, peso: 700, fuente: 'Inter' });
            });
            await marcaAgua(ctx, W, H);
        },
        async ganadores(ctx, W, H, D) {
            const { m } = montos(D);
            await fondo(ctx, W, H);
            await logo(ctx, W / 2, 140, 190);
            textoOro(ctx, '¡GANADORES!', W / 2, 285, 80);
            const lista = D.estado.premios, alto = Math.min(118, (H - 420) / Math.max(1, lista.length) - 18);
            lista.forEach((p, k) => {
                const y = 370 + k * (alto + 18);
                ctx.fillStyle = 'rgba(10,10,10,0.75)'; redondeado(ctx, 110, y, W - 220, alto, 22); ctx.fill();
                ctx.strokeStyle = p.ganadores.length ? ORO : '#333'; ctx.lineWidth = 3; ctx.stroke();
                const nombre = p.nombre.toUpperCase() + (p.mask && p.figura ? ` · ${p.figura.toUpperCase()}` : '');
                texto(ctx, nombre, 150, y + alto * 0.34, { tam: Math.min(30, alto * 0.27), color: ORO_CLARO, alinear: 'left' });
                const g = p.ganadores.length ? p.ganadores.map(x => `@${x.usuario} · carta ${x.serial}`).join('   ')
                    : (p.estado === 'cerrado' ? 'No salió' : 'En juego');
                texto(ctx, g, 150, y + alto * 0.72, { tam: Math.min(26, alto * 0.23), color: '#fff', peso: 700, fuente: 'Inter', alinear: 'left' });
                const monto = p.id === 'acumulado' ? (D.pozo || 0) + m('acumulado') : m(p.id);
                if (monto) {
                    ctx.save(); ctx.font = `900 ${Math.min(44, alto * 0.38)}px Montserrat, Arial, sans-serif`; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
                    const gg = ctx.createLinearGradient(W - 420, 0, W - 150, 0); gg.addColorStop(0, '#a8823c'); gg.addColorStop(0.5, '#ffe9a8'); gg.addColorStop(1, '#c5a059');
                    ctx.fillStyle = gg; ctx.fillText(bs(monto), W - 150, y + alto * 0.42); ctx.restore();
                }
                if (p.ganadores.length) texto(ctx, `bola ${p.ganadores[0].bolas}`, W - 150, y + alto * 0.78, { tam: 20, color: '#cfcfcf', peso: 700, fuente: 'Inter', alinear: 'right' });
            });
            await marcaAgua(ctx, W, H);
        },
    };

    // Monto de cada premio según el reparto (redondeado)
    function montos(D) {
        const r = D.reparto || { base: 300, redondeo: 1000, porcentajes: {} };
        const total = (r.base || 0) * (D.venta.precio || 0), red = r.redondeo || 1;
        const activo = k => !r.activos || r.activos[k] !== false;
        const m = k => activo(k) ? Math.round(total * ((r.porcentajes || {})[k] || 0) / 100 / red) * red : 0;
        return { m, acumulado: (D.pozo || 0) + m('acumulado') };
    }
    PLANTILLAS.promo = async function (ctx, W, H, D) {
        await fondo(ctx, W, H);
        await logo(ctx, W / 2, 140, 190);
        textoOro(ctx, '¡GRANDES PREMIOS!', W / 2, 280, 76);
        texto(ctx, D.venta.proximo_canto || 'Próximo canto muy pronto', W / 2, 340, { tam: 32, color: '#fff', peso: 700 });
        const { m, acumulado } = montos(D);
        let premios = (D.estado.premios || []).filter(p => p.id !== 'acumulado');
        if (!D.estado.partida_id) premios = premios.filter(p => p.id !== 'figura2');
        const lleno = premios.find(p => p.id === 'lleno');
        const otros = premios.filter(p => p.id !== 'lleno');
        // Cartón lleno: el premio mayor, destacado
        const y0 = 385;
        ctx.save(); ctx.shadowColor = 'rgba(255,224,130,0.55)'; ctx.shadowBlur = 40;
        ctx.fillStyle = 'rgba(20,16,8,0.92)'; redondeado(ctx, 130, y0, W - 260, 200, 30); ctx.fill(); ctx.restore();
        ctx.strokeStyle = ORO; ctx.lineWidth = 5; redondeado(ctx, 130, y0, W - 260, 200, 30); ctx.stroke();
        texto(ctx, 'CARTÓN LLENO', W / 2, y0 + 50, { tam: 34, color: ORO_CLARO });
        textoOro(ctx, bs(lleno ? m('lleno') : 0), W / 2, y0 + 130, 96);
        // Los demás en recuadros
        const n = otros.length, cols = n <= 3 ? n : Math.ceil(n / 2), filas = Math.ceil(n / cols);
        const sep = 22, ancho = (W - 260 - sep * (cols - 1)) / cols, alto = filas > 1 ? 120 : 150, yo = y0 + 230;
        otros.forEach((p, k) => {
            const c = k % cols, r = Math.floor(k / cols), x = 130 + c * (ancho + sep), y = yo + r * (alto + 18);
            ctx.fillStyle = 'rgba(10,10,10,0.82)'; redondeado(ctx, x, y, ancho, alto, 22); ctx.fill();
            ctx.strokeStyle = 'rgba(197,160,89,0.7)'; ctx.lineWidth = 3; ctx.stroke();
            texto(ctx, p.nombre.toUpperCase(), x + ancho / 2, y + alto * 0.27, { tam: Math.min(26, ancho * 0.09), color: ORO_CLARO });
            if (p.mask && p.figura && p.tipo !== 'doce') texto(ctx, p.figura, x + ancho / 2, y + alto * 0.48, { tam: 18, color: '#cfcfcf', peso: 700, fuente: 'Inter' });
            textoOro(ctx, bs(m(p.id)), x + ancho / 2, y + alto * 0.74, Math.min(48, ancho * 0.16));
        });
        // Pozo acumulado
        const yAc = yo + filas * (alto + 18) + 6;
        const acumPremio = (D.estado.premios || []).find(p => p.id === 'acumulado');
        if (acumulado > 0 || acumPremio) {
            const fig = acumPremio ? { nombre: acumPremio.figura, mask: acumPremio.mask } : (D.acumFigura || null);
            const alto = 128;
            const g = ctx.createLinearGradient(130, 0, W - 130, 0);
            g.addColorStop(0, '#5e140c'); g.addColorStop(0.5, '#a8321f'); g.addColorStop(1, '#5e140c');
            ctx.fillStyle = g; redondeado(ctx, 130, yAc, W - 260, alto, 26); ctx.fill();
            ctx.strokeStyle = 'rgba(255,224,130,0.7)'; ctx.lineWidth = 3; ctx.stroke();
            if (fig) carta(ctx, 150, yAc + 12, alto - 24, fig.mask, { titulo: false });
            const tx = fig ? 150 + alto + (W - 260 - alto) / 2 - 10 : W / 2;
            texto(ctx, 'POZO ACUMULADO', tx, yAc + 32, { tam: 26, color: ORO_CLARO });
            textoOro(ctx, bs(acumulado), tx, yAc + 74, 46);
            texto(ctx, (fig ? `Figura: ${fig.nombre}` : '') + (acumPremio && acumPremio.limite ? ` · hasta la bola ${acumPremio.limite}` : ''),
                  tx, yAc + 108, { tam: 20, color: '#fff', peso: 700, fuente: 'Inter' });
        }
        texto(ctx, `1 cartón (${D.venta.cartas_por_carton} cartas) · ${bs(D.venta.precio)}`, W / 2, H - 80, { tam: 28, color: '#fff', peso: 700, fuente: 'Inter' });
        pie(ctx, W, D, H - 50);
        await marcaAgua(ctx, W, H);
    };

    // Infografía: las 6 maneras de ganar el Bingo Rápido en una sola imagen
    PLANTILLAS.como = async function (ctx, W, H) {
        await fondo(ctx, W, H);
        await logo(ctx, W / 2, 120, 160);
        textoOro(ctx, 'CÓMO GANAR EL', W / 2, 245, 46);
        textoOro(ctx, 'BINGO RÁPIDO', W / 2, 305, 74);
        const formas = [
            ['Línea horizontal', [10, 11, 12, 13, 14], 'Cualquiera de las 5'],
            ['Línea vertical', [2, 7, 12, 17, 22], 'Cualquiera de las 5'],
            ['Diagonal', [0, 6, 12, 18, 24], 'Cualquiera de las 2'],
            ['4 esquinas', [0, 4, 20, 24], 'B1, O1, B5 y O5'],
            ['Cruz pequeña', [7, 11, 12, 13, 17], 'Alrededor del centro'],
            ['Cruz grande', [2, 10, 14, 22], 'N1, B3, O3 y N5'],
        ];
        const lado = 236, sepX = 56, x0 = (W - (lado * 3 + sepX * 2)) / 2;
        formas.forEach(([n, m, sub], k) => {
            const c = k % 3, r = Math.floor(k / 3), x = x0 + c * (lado + sepX), y = 370 + r * 330;
            carta(ctx, x, y, lado, m, { titulo: false });
            texto(ctx, n.toUpperCase(), x + lado / 2, y + lado + 34, { tam: 26, color: ORO_CLARO });
            texto(ctx, sub, x + lado / 2, y + lado + 66, { tam: 20, color: '#cfcfcf', peso: 700, fuente: 'Inter' });
        });
        await marcaAgua(ctx, W, H);
    };

    async function dibujar(canvas, plantilla, datos) {
        const ctx = canvas.getContext('2d');
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        await PLANTILLAS[plantilla](ctx, canvas.width, canvas.height, datos);
    }

    // ---------- GIF animado: Bingo Rápido al centro mostrando sus formas; los demás bingos con un leve pulso ----------
    async function gif(datos, alProgresar) {
        const { GIFEncoder, quantize, applyPalette } = await import('https://unpkg.com/gifenc@1.0.3/dist/gifenc.esm.js');
        const W = 720, H = 720;
        const base = document.createElement('canvas'); base.width = W; base.height = H;
        const b = base.getContext('2d');
        await fondo(b, W, H);
        await logo(b, W / 2, 92, 120);
        textoOro(b, 'BINGO 75 EN VIVO', W / 2, 185, 48);
        await marcaAgua(b, W, H);
        const lienzo = document.createElement('canvas'); lienzo.width = W; lienzo.height = H;
        const ctx = lienzo.getContext('2d', { willReadFrequently: true });
        const grande = 300, gx = (W - grande) / 2, gy = 222;
        const frames = [];
        PATRONES_RAPIDO.forEach(([nombre, idxs]) => {
            const orden = [...idxs].sort((a, c) => a - c);
            for (let paso = 1; paso <= orden.length + 3; paso += 2) frames.push({ nombre, idxs: orden, visibles: Math.min(paso, orden.length), final: paso > orden.length });
        });
        const S = 560;   // tamaño final: liviano para WhatsApp
        const salida = document.createElement('canvas'); salida.width = S; salida.height = S;
        const out = salida.getContext('2d', { willReadFrequently: true });
        const enc = GIFEncoder();
        let paleta = null;
        for (let f = 0; f < frames.length; f++) {
            const fr = frames[f];
            ctx.drawImage(base, 0, 0);
            const ultimo = fr.idxs[fr.visibles - 1];
            carta(ctx, gx, gy, grande, fr.idxs.slice(0, fr.visibles), { escala: i => (i === ultimo && !fr.final ? 1.2 : 1) });
            texto(ctx, 'BINGO RÁPIDO', W / 2, gy + grande * 1.16 + 40, { tam: 30, color: ORO_CLARO });
            texto(ctx, fr.nombre, W / 2, gy + grande * 1.16 + 80, { tam: 24, color: '#fff', peso: 700, fuente: 'Inter' });
            texto(ctx, 'Gana con cualquiera de estas formas', W / 2, gy + grande * 1.16 + 116, { tam: 17, color: '#bdbdbd', peso: 700, fuente: 'Inter' });
            out.drawImage(lienzo, 0, 0, S, S);
            const px = out.getImageData(0, 0, S, S).data;
            if (!paleta) paleta = quantize(px, 128);
            enc.writeFrame(applyPalette(px, paleta), S, S, { palette: paleta, delay: fr.final ? 420 : 160, repeat: 0 });
            if (alProgresar) alProgresar((f + 1) / frames.length);
            if (f % 6 === 0) await new Promise(r => setTimeout(r));
        }
        enc.finish();
        return new Blob([enc.bytes()], { type: 'image/gif' });
    }

    async function datos() {
        const [estado, venta, resumen] = await Promise.all([fetch('/api/estado').then(r => r.json()), fetch('/api/venta').then(r => r.json()),
            fetch('/admin/api/resumen').then(r => r.json()).catch(() => ({}))]);
        const cf = resumen.config || {};
        return { estado, venta, imagen: cf.imagen || {}, reparto: cf.reparto, pozo: cf.acumulado_pozo || 0, acumFigura: cf.acumulado_figura };
    }
    return { dibujar, datos, gif, PLANTILLAS };
})();
