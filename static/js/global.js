// Avisos de la cuenta en todas las páginas: cuenta suspendida, fiado por pagar o vencido,
// cambio de rango y el popup para cobrar un premio (pago móvil del ganador).
(() => {
    if (!window.LOGUEADO) return;
    const $ = id => document.getElementById(id);
    const enAdmin = location.pathname.startsWith('/admin');

    function banner(html, cls) {
        let cont = $('banners-cuenta');
        if (!cont) {
            cont = document.createElement('div');
            cont.id = 'banners-cuenta';
            document.querySelector('.topbar').after(cont);
        }
        cont.insertAdjacentHTML('beforeend', `<div class="banner-cuenta ${cls}">${html}</div>`);
    }

    const fecha = ts => new Date(ts * 1000).toLocaleDateString('es-VE', { day: '2-digit', month: '2-digit' });

    async function revisar() {
        let yo;
        try { yo = await (await fetch('/api/yo')).json(); } catch (e) { return; }
        if (!yo.ok) return;
        window.YO = yo;
        const cont = $('banners-cuenta');
        if (cont) cont.innerHTML = '';
        if (yo.vetado) banner(`${ico('candado')} <b>Cuenta suspendida.</b> No puedes apartar ni comprar cartones. Comunícate con el administrador.`, 'mal');
        const pendientes = yo.deudas.filter(d => d.estado === 'pendiente' || d.estado === 'reportado');
        const total = pendientes.reduce((a, d) => a + d.monto, 0);
        if (yo.bloqueado) {
            const venc = Math.min(...pendientes.map(d => d.vence));
            banner(`${ico('reloj')} <b>Tienes un saldo de Crédito KyD vencido de ${bs(total)}</b> desde el ${fecha(venc)}. No puedes jugar hasta pagarlo`
                + (yo.puntos_perdidos_fiado ? ` · llevas −${yo.puntos_perdidos_fiado} puntos por atraso` : '')
                + `. <a href="/mis-cartones#fiado">Pagar ahora</a>`, 'mal');
        } else if (pendientes.length) {
            const prox = Math.min(...pendientes.map(d => d.vence));
            const dias = Math.max(0, Math.ceil((prox * 1000 - Date.now()) / 86400000));
            const reportado = pendientes.every(d => d.estado === 'reportado');
            banner(`${ico('reloj')} ${reportado ? 'Reportaste el pago de tu Crédito KyD: lo estamos confirmando.' :
                `<b>Crédito KyD por pagar: ${bs(total)}</b> · vence en ${dias} día${dias === 1 ? '' : 's'} (${fecha(prox)}). <a href="/mis-cartones#fiado">Pagar</a>`}`, 'aviso');
        }
        if (yo.encuestas_pendientes && !enAdmin) {
            const n = yo.encuestas_pendientes;
            banner(`${ico('estrella')} <b>${n === 1 ? 'Hay una encuesta activa' : `Hay ${n} encuestas activas`}</b> · Responde y gana puntos. <a href="/comprar#encuesta">Ir a votar</a>`, 'encuesta');
        }
        if (yo.aviso_rango) {
            if (yo.aviso_rango.sube) celebrarRango(yo.aviso_rango);
            else avisoToast(`Tu rango ahora es ${yo.aviso_rango.nombre}.`);
        }
        if (yo.cobros_pendientes && !enAdmin) abrirCobro();
    }
    window.revisarCuenta = revisar;

    function celebrarRango(a) {
        const d = document.createElement('div');
        d.className = 'overlay on';
        d.innerHTML = `<div class="aviso sube-rango r-${a.rango}"><div class="rc-medalla2 grande">${figuraRango(a.rango, 110)}</div>
            <h2>¡SUBISTE A ${a.nombre.toUpperCase()}!</h2><p>Tienes nuevos beneficios. Míralos en tu perfil.</p>
            <div class="fila-btns" style="justify-content:center"><a class="btn" href="/perfil">Ver mi rango</a><button class="btn btn-oro" type="button">¡Genial!</button></div></div>`;
        d.querySelector('button').onclick = () => d.remove();
        document.body.appendChild(d);
    }

    // ---------- Popup del ganador: ¿a dónde te pagamos? ----------
    let abierto = false;
    async function abrirCobro() {
        if (abierto) return;
        const j = await (await fetch('/api/cobros')).json();
        const pend = (j.cobros || []).filter(c => c.estado === 'datos');
        if (!pend.length) return;
        abierto = true;
        const neto = pend.reduce((a, c) => a + c.neto, 0);
        const d = document.createElement('div');
        d.className = 'overlay on';
        d.id = 'popup-cobro';
        d.innerHTML = `<div class="aviso cobro">
            <div class="icono">${ico('trofeo', 'ico-aviso')}</div>
            <h2>¡GANASTE ${bs(neto)}!</h2>
            <div class="cobro-lista">${pend.map(c => `<div class="cobro-fila"><span>${escHTML(c.premio_nombre)} · carta ${escHTML(c.serial || '')}</span><b>${bs(c.monto)}</b></div>`
                + (c.deuda ? `<div class="cobro-fila deuda"><span>Se descontó tu Crédito KyD pendiente</span><b>−${bs(c.deuda)}</b></div><div class="cobro-fila"><span>Te transferimos</span><b>${bs(c.neto)}</b></div>` : '')).join('')}</div>
            ${pend.some(c => c.deuda) ? '<p class="sub">Tenías un saldo de Crédito KyD por pagar: lo descontamos del premio y te pasamos la diferencia. Tu deuda queda saldada.</p>' : ''}
            <p class="sub">¿A qué pago móvil te pagamos?</p>
            <form id="form-cobro">
                <div class="cuentas-sel">${(j.cuentas || []).map((c, i) => `<label class="cuenta-op"><input type="radio" name="cuenta" value="${c.id}" ${i === 0 ? 'checked' : ''}>
                    <span><b>${escHTML(c.banco)}</b><small>${escHTML(c.telefono)} · ${escHTML(c.cedula)} · ${escHTML(c.titular)}</small></span></label>`).join('')}
                    <label class="cuenta-op"><input type="radio" name="cuenta" value="nueva" ${(j.cuentas || []).length ? '' : 'checked'}><span><b>Otro pago móvil</b></span></label></div>
                <div id="cobro-nueva" ${(j.cuentas || []).length ? 'hidden' : ''}>
                    <div class="campo"><label>BANCO</label><input name="banco" maxlength="60" placeholder="Ej: Banesco (0134)"></div>
                    <div class="campo"><label>TELÉFONO</label><input name="telefono" inputmode="tel" placeholder="0414-1234567"></div>
                    <div class="campo"><label>CÉDULA</label><input name="cedula" maxlength="20" placeholder="V-12345678"></div>
                    <div class="campo"><label>TITULAR</label><input name="titular" maxlength="60"></div>
                    <label class="toggle"><input type="checkbox" name="guardar" checked> Guardar para mis próximos premios</label>
                </div>
                <div class="msg-admin" id="cobro-msg"></div>
                <div class="fila-btns" style="justify-content:center"><button class="btn" type="button" id="cobro-luego">Más tarde</button><button class="btn btn-oro" type="submit">CONFIRMAR</button></div>
            </form></div>`;
        document.body.appendChild(d);
        const f = d.querySelector('#form-cobro');
        f.addEventListener('change', () => { d.querySelector('#cobro-nueva').hidden = f.cuenta.value !== 'nueva'; });
        d.querySelector('#cobro-luego').onclick = () => { d.remove(); abierto = false; };
        f.addEventListener('submit', async e => {
            e.preventDefault();
            const fd = new FormData(f);
            const datos = fd.get('cuenta') === 'nueva'
                ? { nueva: { banco: fd.get('banco'), telefono: fd.get('telefono'), cedula: fd.get('cedula'), titular: fd.get('titular') }, guardar: !!fd.get('guardar') }
                : { cuenta_id: Number(fd.get('cuenta')) };
            const r = await postJSON('/api/cobros/cuenta', datos);
            const m = d.querySelector('#cobro-msg');
            m.textContent = r.mensaje || ''; m.className = 'msg-admin ' + (r.ok ? 'ok' : 'error');
            if (r.ok) setTimeout(() => { d.remove(); abierto = false; }, 1600);
        });
    }
    window.abrirCobro = abrirCobro;

    revisar();
})();

// ---------- PWA: instalable como app a pantalla completa ----------
(() => {
    if ('serviceWorker' in navigator) {
        navigator.serviceWorker.register('/sw.js').catch(() => {});
    }
    const btn = document.getElementById('btn-instalar-pwa');
    if (!btn) return;
    const instalada = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
    if (instalada) return;
    let deferred = null;
    window.addEventListener('beforeinstallprompt', e => {
        e.preventDefault();
        deferred = e;
        btn.hidden = false;
    });
    const esIOS = /iphone|ipad|ipod/i.test(navigator.userAgent);
    if (esIOS) btn.hidden = false;
    btn.addEventListener('click', async () => {
        if (deferred) {
            deferred.prompt();
            const r = await deferred.userChoice;
            if (r && r.outcome === 'accepted') btn.hidden = true;
            deferred = null;
        } else if (esIOS) {
            avisoToast('En iPhone: toca Compartir (↑) en Safari y elige "Agregar a inicio".');
        }
    });
})();
