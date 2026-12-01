// Panel de administración (parte 2): cantar a mano, montos y sala de espera, fiado, premios por pagar,
// jugadores (puntos, rango, advertencias, veto, regalos) y configuración de rangos.
(() => {
    const $ = id => document.getElementById(id);
    const esc = escHTML;
    const msg = (id, j) => window.ADM.msg(id, j);
    const fecha = ts => new Date(ts * 1000).toLocaleString('es-VE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
    const NOMBRE_PREMIO = { rapido: 'Bingo Rápido', figura: 'Bingo Figura', doce: 'Bingo 12', figura2: 'Bingo Figura 2', lleno: 'Cartón Lleno', acumulado: 'Acumulado' };
    const wa = tel => 'https://wa.me/' + String(tel).replace(/\D/g, '').replace(/^0/, '58');

    // ---------- Cantar a mano ----------
    const tm = $('tablero-manual');
    for (let c = 0; c < 5; c++) {
        tm.insertAdjacentHTML('beforeend', `<span class="l">${LETRAS[c]}</span>`);
        for (let k = 1; k <= 15; k++) tm.insertAdjacentHTML('beforeend', `<button type="button" data-n="${c * 15 + k}">${c * 15 + k}</button>`);
    }
    let ESTADO = null;
    window.alEstado = S => {
        ESTADO = S;
        const set = new Set(S.bolas);
        const activo = ['jugando', 'pausa'].includes(S.estado);
        tm.querySelectorAll('button').forEach(b => {
            const n = Number(b.dataset.n);
            b.classList.toggle('salio', set.has(n));
            b.disabled = !activo || set.has(n) || S.verificando_en != null;
        });
    };
    tm.addEventListener('click', async e => {
        const b = e.target.closest('[data-n]'); if (!b || b.disabled) return;
        b.disabled = true;
        msg('msg-canto', await postJSON('/admin/api/canto/cantar', { numero: Number(b.dataset.n) }));
    });

    // ---------- Montos del nuevo canto: según lo vendido o fijos ----------
    let modoPremios = 'variable';
    function pintarModoPremios() {
        $('premios-modo').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.modo === modoPremios));
        $('fijos-premios').hidden = modoPremios !== 'fijo';
        $('premios-modo-ayuda').textContent = modoPremios === 'fijo'
            ? 'Los clientes verán estos montos fijos en "Comprar" y en la sala, sin importar cuánto se venda.'
            : 'Los montos salen del reparto (pestaña Premios) y crecen con cada cartón vendido.';
    }
    $('premios-modo').addEventListener('click', e => { const b = e.target.closest('[data-modo]'); if (b) { modoPremios = b.dataset.modo; pintarModoPremios(); } });
    window.leerPremiosNuevo = () => ({
        premios_modo: modoPremios,
        premios_fijos: Object.fromEntries([...document.querySelectorAll('[data-fijo]')].map(i => [i.dataset.fijo, Number(i.value) || 0])),
    });

    // ---------- Sala de espera, verificación y WhatsApp ----------
    let modoEspera = 'meta';
    function pintarEspera() {
        $('espera-modo').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.modo === modoEspera));
        $('espera-fecha-c').hidden = modoEspera !== 'fecha';
    }
    $('espera-modo').addEventListener('click', e => { const b = e.target.closest('[data-modo]'); if (b) { modoEspera = b.dataset.modo; pintarEspera(); } });
    window.alConfig = C => {
        modoPremios = C.premios_modo || 'variable';
        document.querySelectorAll('[data-fijo]').forEach(i => i.value = (C.premios_fijos || {})[i.dataset.fijo] || 0);
        pintarModoPremios();
        modoEspera = (C.espera || {}).modo || 'meta';
        $('espera-fecha').value = (C.espera || {}).fecha || '';
        pintarEspera();
        $('c-proximo').value = C.proximo_canto || '';
        $('c-pausa').value = C.pausa_verificacion;
        $('c-whatsapp').value = C.whatsapp_url || '';
        $('fiado-pausa').checked = !!C.fiado_pausado;
    };
    $('guardar-espera').addEventListener('click', async () => msg('msg-espera', await postJSON('/admin/api/config', {
        espera: { modo: modoEspera, fecha: $('espera-fecha').value }, proximo_canto: $('c-proximo').value,
        pausa_verificacion: Number($('c-pausa').value), whatsapp_url: $('c-whatsapp').value.trim(),
    })));

    // ---------- Resumen: insignias de pendientes ----------
    window.alResumen = j => {
        const pon = (id, n) => { $(id).hidden = !n; $(id).textContent = n; };
        pon('b-cartones', j.pagos_pendientes); pon('b-fiado', j.deudas_reportadas); pon('b-cobros', j.cobros_pendientes);
        $('info-azul').textContent = j.semana_azul ? `Las Azules actuales son de la semana del ${j.semana_azul}. Se renuevan solas cada lunes a las 12:00 a. m. (nunca en medio de un canto).` : '';
    };
    $('btn-renovar').addEventListener('click', async () => {
        if (!confirm('¿Cambiar ya las cartas de TODOS los cartones Azules? Los que están vendidos para el próximo canto también cambian (mismo serial).')) return;
        msg('msg-renovar', await postJSON('/admin/api/cartones/renovar_azules'));
    });

    // ---------- Pagos: sub-pestañas ----------
    let sub = 'cartones';
    function abrirSub(s) {
        sub = s;
        $('sub-pagos').querySelectorAll('[data-sub]').forEach(b => b.classList.toggle('btn-oro', b.dataset.sub === s));
        ['cartones', 'fiado', 'cobros'].forEach(k => $('sub-' + k).hidden = k !== s);
        if (s === 'fiado') cargarDeudas();
        if (s === 'cobros') cargarCobros();
    }
    $('sub-pagos').addEventListener('click', e => { const b = e.target.closest('[data-sub]'); if (b) abrirSub(b.dataset.sub); });

    // Fiado
    let estDeudas = 'abiertas';
    async function cargarDeudas() {
        document.querySelectorAll('[data-deudas]').forEach(b => b.classList.toggle('btn-oro', b.dataset.deudas === estDeudas));
        const j = await (await fetch('/admin/api/deudas?estado=' + estDeudas)).json();
        $('fiado-pausa').checked = j.pausado;
        const total = j.deudas.reduce((a, d) => a + (['pendiente', 'reportado'].includes(d.estado) ? d.monto : 0), 0);
        $('fiado-total').textContent = estDeudas === 'abiertas' ? `Te deben en total: ${bs(total)} (${j.deudas.length} fiado(s))` : '';
        $('lista-deudas').innerHTML = j.deudas.map(d => {
            const vencida = ['pendiente', 'reportado'].includes(d.estado) && d.vence < j.ahora;
            const dias = Math.ceil((j.ahora - d.vence) / 86400);
            return `<div class="deuda-item ${vencida ? 'vencida' : d.estado}">
                <div><div class="pi-monto mont">${bs(d.monto)}</div>
                <div><b>@${esc(d.usuario)}</b> · ${esc(d.nombre)} · <a href="${wa(d.telefono)}" target="_blank" rel="noopener">${esc(d.telefono)}</a></div>
                <div class="sub" style="margin:4px 0 0">${d.cartones} cartón(es): ${d.seriales.map(esc).join(', ')} · fiado el ${esc(d.creado.slice(0, 16))} · vence ${fecha(d.vence)}</div>
                ${vencida ? `<div class="sub txt-rojo" style="margin:4px 0 0">Vencido hace ${dias} día(s) · bloqueado · −${d.dias_penalizados * 50} puntos</div>` : ''}
                ${d.estado === 'reportado' ? `<div class="sub" style="margin:4px 0 0">Reportó el pago: <b>${esc(d.banco)}</b> · ref. <b>${esc(d.referencia)}</b></div>` : ''}
                ${d.estado === 'pagada' ? `<div class="sub" style="margin:4px 0 0">Pagada ${d.a_tiempo ? 'a tiempo' : 'con atraso'} · ${esc(d.pagada_en || '')}</div>` : ''}</div>
                <div class="pi-acc">${['pendiente', 'reportado'].includes(d.estado) ? `<button class="btn btn-oro" data-dconf="${d.id}" type="button">Confirmar pago</button>` : ''}
                ${d.estado === 'reportado' ? `<button class="btn btn-rojo" data-drech="${d.id}" type="button">Rechazar pago</button>` : ''}</div></div>`;
        }).join('') || '<div class="vacio">No hay fiados en esta lista.</div>';
    }
    document.querySelectorAll('[data-deudas]').forEach(b => b.addEventListener('click', () => { estDeudas = b.dataset.deudas; cargarDeudas(); }));
    $('lista-deudas').addEventListener('click', async e => {
        const c = e.target.closest('[data-dconf]'), r = e.target.closest('[data-drech]');
        if (c) { if (!confirm('¿Confirmas que recibiste el pago de este fiado?')) return; avisoToast((await postJSON(`/admin/api/deudas/${c.dataset.dconf}/confirmar`)).mensaje); }
        if (r) avisoToast((await postJSON(`/admin/api/deudas/${r.dataset.drech}/rechazar`)).mensaje);
        cargarDeudas(); window.ADM.cargarResumen();
    });
    $('fiado-pausa').addEventListener('change', async e => {
        const j = await postJSON('/admin/api/config', { fiado_pausado: e.target.checked });
        avisoToast(e.target.checked ? 'Fiado pausado: nadie puede fiar por ahora' : 'Fiado activado de nuevo');
        if (!j.ok) e.target.checked = !e.target.checked;
    });

    // Premios por pagar
    let estCobros = 'pendientes';
    async function cargarCobros() {
        document.querySelectorAll('[data-cobros]').forEach(b => b.classList.toggle('btn-oro', b.dataset.cobros === estCobros));
        const j = await (await fetch('/admin/api/cobros?estado=' + estCobros)).json();
        $('lista-cobros').innerHTML = j.cobros.map(c => {
            const cu = c.cuenta;
            return `<div class="cobro-item ${c.estado}">
                <div><div class="monto-cobro">${bs(c.neto)}</div>
                <div><b>@${esc(c.usuario)}</b> ${insignia(c.rango)} · ${esc(c.nombre)} · <a href="${wa(c.telefono)}" target="_blank" rel="noopener">${esc(c.telefono)}</a></div>
                <div class="sub" style="margin:4px 0 0">${esc(c.premio_nombre)} · carta ${esc(c.serial || '')} · canto #${c.partida_id} · ${esc(c.creado.slice(0, 16))}</div>
                ${c.deuda ? `<div class="sub" style="margin:4px 0 0">Premio ${bs(c.monto)} − fiado descontado ${bs(c.deuda)} = <b>${bs(c.neto)}</b></div>` : ''}
                ${cu ? `<div class="sub" style="margin:6px 0 0">Pago móvil: <b>${esc(cu.banco)}</b> · ${esc(cu.telefono)} · ${esc(cu.cedula)} · ${esc(cu.titular)} <button class="btn" style="padding:3px 8px" type="button" data-copiar="${esc([cu.banco, cu.telefono, cu.cedula, c.neto].join(' '))}">Copiar</button></div>`
                    : '<div class="sub txt-rojo" style="margin:6px 0 0">Todavía no indicó su pago móvil</div>'}
                ${c.estado === 'pagado' ? `<div class="sub" style="margin:4px 0 0">Pagado por @${esc(c.pagado_por || '')} · ref. ${esc(c.referencia || '')} · ${esc(c.pagado_en || '')}</div>` : ''}</div>
                <div class="pi-acc">${c.estado !== 'pagado' ? `<button class="btn btn-oro" data-pagar="${c.id}" type="button">Marcar pagado</button>` : ''}</div></div>`;
        }).join('') || '<div class="vacio">No hay premios en esta lista.</div>';
    }
    document.querySelectorAll('[data-cobros]').forEach(b => b.addEventListener('click', () => { estCobros = b.dataset.cobros; cargarCobros(); }));
    $('lista-cobros').addEventListener('click', async e => {
        const cp = e.target.closest('[data-copiar]');
        if (cp) { try { await navigator.clipboard.writeText(cp.dataset.copiar); cp.textContent = 'Copiado'; } catch (er) { } return; }
        const p = e.target.closest('[data-pagar]'); if (!p) return;
        const ref = prompt('Referencia del pago que hiciste al ganador:');
        if (!ref) return;
        avisoToast((await postJSON(`/admin/api/cobros/${p.dataset.pagar}/pagar`, { referencia: ref })).mensaje);
        cargarCobros(); window.ADM.cargarResumen();
    });

    // ---------- Jugadores ----------
    let tJ = null, selJug = null;
    async function cargarJugadores() {
        const q = new URLSearchParams({ q: $('jq').value, rango: $('jrango').value, inactivos: $('jinact').checked ? '1' : '' });
        const j = await (await fetch('/admin/api/jugadores?' + q)).json();
        $('tabla-jug').innerHTML = `<tr><th>Jugador</th><th>Rango</th><th class="num">Puntos</th><th class="num">Cartones</th><th class="num">Cantos</th><th class="num">Bingos</th><th class="num">Pagado</th><th class="num">Debe</th><th>Última compra</th></tr>`
            + j.jugadores.map(u => `<tr class="fila-click ${u.id === selJug ? 'sel' : ''}" data-u="${u.id}">
                <td><b>@${esc(u.usuario)}</b>${u.vetado ? ' <span class="chip-vetado">VETADO</span>' : ''}${u.advertencias ? ` <span class="txt-rojo">⚠${u.advertencias}</span>` : ''}<br><span class="sub" style="margin:0">${esc(u.telefono)}</span></td>
                <td>${insignia(u.rango)}${u.fijo ? ' <small class="sub">fijo</small>' : ''}</td><td class="num">${u.puntos}</td><td class="num">${u.cartones}</td>
                <td class="num">${u.cantos}</td><td class="num">${u.bingos}</td><td class="num">${bs(u.pagado)}</td><td class="num ${u.debe ? 'txt-rojo' : ''}">${u.debe ? bs(u.debe) : '—'}</td>
                <td>${esc((u.ultima || '—').slice(0, 10))}</td></tr>`).join('');
    }
    ['jq', 'jrango', 'jinact'].forEach(id => $(id).addEventListener('input', () => { clearTimeout(tJ); tJ = setTimeout(cargarJugadores, 200); }));
    $('tabla-jug').addEventListener('click', e => { const f = e.target.closest('[data-u]'); if (f) verJugador(Number(f.dataset.u)); });
    async function verJugador(id, datos) {
        selJug = id;
        const j = datos || await (await fetch('/admin/api/jugador/' + id)).json();
        const u = j.jugador; if (!u) return;
        const r = u.rango;
        document.querySelectorAll('#tabla-jug [data-u]').forEach(f => f.classList.toggle('sel', Number(f.dataset.u) === id));
        $('jug-detalle').innerHTML = `<div class="rc-cab"><div class="rc-medalla r-${r.rango}"><span>${r.nombre[0]}</span></div>
            <div><div class="nom mont" style="font-size:1.1rem">@${esc(u.usuario)} ${insignia(r.rango)}${u.vetado ? ' <span class="chip-vetado">VETADO</span>' : ''}</div>
            <div class="sub" style="margin:0">${esc(u.nombre)} · <a href="${wa(u.telefono)}" target="_blank" rel="noopener">${esc(u.telefono)}</a> · desde ${esc(u.creado.slice(0, 10))}</div>
            <div class="sub" style="margin:0"><b>${r.puntos}</b> puntos · advertencias ${u.advertencias} · regalos ${u.regalos} · código ${esc(u.codigo_ref || '')}${u.rango_fijo ? ` · rango fijo ${esc(u.rango_fijo)}${u.rango_fijo_hasta ? ' hasta ' + esc(u.rango_fijo_hasta) : ''}` : ''}</div></div></div>
            <div class="acciones-jug">
                <button class="btn btn-oro" data-acc="mas" type="button">+ Dar puntos</button>
                <button class="btn" data-acc="menos" type="button">− Quitar puntos</button>
                <button class="btn" data-acc="rango" type="button">Fijar rango</button>
                <button class="btn" data-acc="regalo" type="button">Regalar cartones</button>
                <button class="btn" data-acc="adv" type="button">+ Advertencia</button>
                <button class="btn" data-acc="advmenos" type="button">− Advertencia</button>
                <button class="btn ${u.vetado ? 'btn-oro' : 'btn-rojo'}" data-acc="veto" type="button">${u.vetado ? 'Quitar veto' : 'Vetar'}</button>
            </div>
            <h3>PUNTOS</h3><div class="lista-pts">${u.puntos.map(p => `<div class="pt-item ${p.delta < 0 ? 'neg' : ''}"><span>${esc(p.motivo)}<small>${esc(p.creado.slice(0, 16))}</small></span><b>${p.delta > 0 ? '+' : ''}${p.delta}</b></div>`).join('') || '<p class="sub">Sin movimientos.</p>'}</div>
            <h3 style="margin-top:14px">PREMIOS</h3>${u.premios.map(p => `<div class="sub" style="margin:2px 0">Canto #${p.partida_id} · ${esc(NOMBRE_PREMIO[p.premio] || p.premio)} · ${esc(p.carton_serial)} · ${p.monto ? bs(p.monto) : '—'}</div>`).join('') || '<p class="sub">Sin premios.</p>'}
            <h3 style="margin-top:14px">PAGOS Y FIADOS</h3>${u.pagos.map(p => `<div class="sub" style="margin:2px 0">${esc(p.creado.slice(0, 16))} · ${bs(p.monto)} · ${esc(p.estado)} · ref. ${esc(p.referencia)}</div>`).join('')}
            ${u.deudas.map(d => `<div class="sub" style="margin:2px 0">Fiado ${esc(d.creado.slice(0, 16))} · ${bs(d.monto)} · ${esc(d.estado)}</div>`).join('') || ''}
            <div class="msg-admin" id="msg-jug"></div>`;
    }
    $('jug-detalle').addEventListener('click', async e => {
        const b = e.target.closest('[data-acc]'); if (!b || !selJug) return;
        const a = b.dataset.acc;
        let datos = null;
        if (a === 'mas' || a === 'menos') {
            const n = Number(prompt(a === 'mas' ? '¿Cuántos puntos le das?' : '¿Cuántos puntos le quitas?', '50'));
            if (!n) return;
            const motivo = prompt('Motivo (queda registrado y lo ve el jugador):', a === 'mas' ? 'Bono del administrador' : 'Ajuste del administrador');
            if (!motivo) return;
            datos = { accion: 'puntos', delta: a === 'mas' ? Math.abs(n) : -Math.abs(n), motivo };
        } else if (a === 'rango') {
            const rg = prompt('Rango fijo (bronce, plata, oro, platino). Déjalo vacío para quitarlo y que vuelva a ir por puntos:', '');
            if (rg === null) return;
            const hasta = rg ? prompt('¿Hasta qué fecha? (AAAA-MM-DD, vacío = sin fecha)', '') : '';
            datos = { accion: 'rango', rango: rg.trim().toLowerCase(), hasta: hasta || '' };
        } else if (a === 'regalo') {
            const n = Number(prompt('¿Cuántos cartones de regalo?', '1')); if (!n) return;
            const vence = prompt('¿Vencen? Fecha AAAA-MM-DD, o vacío para que no venzan:', '');
            if (vence === null) return;
            datos = { accion: 'regalo', cantidad: n, vence, motivo: 'Regalo del administrador' };
        } else if (a === 'adv' || a === 'advmenos') {
            if (a === 'adv' && !confirm('¿Darle una advertencia? A las 3 queda vetado.')) return;
            datos = { accion: 'advertencia', delta: a === 'adv' ? 1 : -1 };
        } else if (a === 'veto') {
            const vetar = b.textContent.trim() === 'Vetar';
            if (!confirm(vetar ? '¿Vetar a este jugador? No podrá apartar ni comprar.' : '¿Quitarle el veto? También se borran sus advertencias.')) return;
            datos = { accion: 'veto', vetado: vetar };
        }
        if (!datos) return;
        const r = await postJSON('/admin/api/jugador/' + selJug, datos);
        if (!r.ok) { avisoToast(r.mensaje || 'No se pudo'); return; }
        avisoToast('Listo');
        verJugador(selJug, r);
        cargarJugadores();
    });

    // ---------- Rangos ----------
    const PUNTOS_TXT = [['carton', 'Cada cartón pagado'], ['canto', 'Cada canto jugado'], ['semana3', 'Bono por jugar varios cantos en la semana'],
        ['bingo', 'Cada bingo ganado'], ['referido', 'Invitado que compra (para cada uno)'], ['pago_rapido', 'Pago rápido'], ['racha', 'Racha: todas las semanas del mes'],
        ['encuesta', 'Responder una encuesta'], ['perfil', 'Perfil completo'], ['inactividad', 'Inactividad (se resta)'], ['fraude', 'Pago falso (se resta)'], ['fiado_dia', 'Cada día de fiado vencido (se resta)']];
    const BENEF_TXT = [['apartar', 'Cartones apartados a la vez'], ['minutos', 'Minutos para pagar'], ['regalos', 'Regalos al mes'], ['descuento', 'Descuento %'], ['fiado', 'Fiado por semana']];
    const RANGOS = ['bronce', 'plata', 'oro', 'platino'];
    let RG = null;
    async function cargarRangos() {
        const j = await (await fetch('/admin/api/resumen')).json();
        RG = j.config.rangos;
        document.querySelectorAll('[data-um]').forEach(i => i.value = RG.umbrales[i.dataset.um]);
        document.querySelectorAll('[data-otro]').forEach(i => i.value = RG[i.dataset.otro]);
        $('tabla-puntos').innerHTML = PUNTOS_TXT.map(([k, t]) => `<tr><td>${t}</td><td><input type="number" data-pt="${k}" value="${RG.puntos[k]}"></td></tr>`).join('');
        $('tabla-benef').innerHTML = `<tr><th></th>${RANGOS.map(r => `<th>${insignia(r)}</th>`).join('')}</tr>`
            + BENEF_TXT.map(([k, t]) => `<tr><td>${t}</td>${RANGOS.map(r => `<td><input type="number" min="0" data-bf="${r}:${k}" value="${RG.beneficios[r][k]}"></td>`).join('')}</tr>`).join('');
    }
    $('guardar-rangos').addEventListener('click', async () => {
        const datos = { umbrales: {}, puntos: {}, beneficios: { bronce: {}, plata: {}, oro: {}, platino: {} } };
        document.querySelectorAll('[data-um]').forEach(i => datos.umbrales[i.dataset.um] = Number(i.value));
        document.querySelectorAll('[data-pt]').forEach(i => datos.puntos[i.dataset.pt] = Number(i.value));
        document.querySelectorAll('[data-otro]').forEach(i => datos[i.dataset.otro] = Number(i.value));
        document.querySelectorAll('[data-bf]').forEach(i => { const [r, k] = i.dataset.bf.split(':'); datos.beneficios[r][k] = Number(i.value); });
        msg('msg-rangos', await postJSON('/admin/api/config', { rangos: datos }));
        cargarRangos();
    });

    window.alAbrirTab = t => {
        if (t === 'pagos') abrirSub(sub);
        if (t === 'jugadores') cargarJugadores();
        if (t === 'rangos') cargarRangos();
    };
    window.alAbrirTab(leerLS('b75:admin-tab', 'canto'));
    pintarModoPremios();
    pintarEspera();
})();
