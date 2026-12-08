// Panel de administración del canto.
(() => {
    const $ = id => document.getElementById(id);
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const ESTADOS = { sin_partida: 'Sin canto', espera: 'Listo', jugando: 'En vivo', pausa: 'Pausa', terminado: 'Terminado' };

    function msg(id, j) {
        const el = $(id);
        el.textContent = j.mensaje || (j.ok ? 'Listo' : 'Error');
        el.className = 'msg-admin ' + (j.ok ? 'ok' : 'error');
    }

    // ---------- Selector de forma reutilizable (figura, forma del 12, figura 2, acumulado) ----------
    const NIVELES = [['Fácil', 0, 9], ['Media', 10, 12], ['Difícil', 13, 15], ['Muy difícil', 16, 24]];
    const contarChips = m => [...new Set(m)].filter(i => i !== CENTRO).length;
    const nivelDe = n => (NIVELES.find(([, a, b]) => n >= a && n <= b) || ['—'])[0];
    function opcionesPorNivel(presets) {
        const grupos = NIVELES.map(([nom, a, b]) => {
            const items = Object.entries(presets).filter(([, m]) => { const c = contarChips(m); return c >= a && c <= b; })
                .sort((x, y) => contarChips(x[1]) - contarChips(y[1]));
            return items.length ? `<optgroup label="${nom} · ${a === 0 ? 'hasta ' + b : a + (b < 24 ? '–' + b : '+')} chips">` +
                items.map(([n, m]) => `<option value="${esc(n)}">${esc(n)} · ${contarChips(m)} chips</option>`).join('') + '</optgroup>' : '';
        });
        return grupos.join('');
    }
    function selectorForma(cont, { presets, inicial, conCentro = true, contador }) {
        let mask = new Set(presets[inicial] || []);
        const todosDoce = Object.values(presets).every(m => contarChips(m) === 12);
        const opciones = todosDoce ? Object.keys(presets).map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join('') : opcionesPorNivel(presets);
        cont.innerHTML = `<div class="campo"><select>${opciones}
            <option value="__custom">Personalizada…</option></select></div>
            <div class="campo" hidden><input maxlength="40" placeholder="Nombre de la forma"></div>
            <div class="editor-fig"></div>`;
        const sel = cont.querySelector('select'), nom = cont.querySelector('input'), caja = nom.parentElement, ed = cont.querySelector('.editor-fig');
        sel.value = inicial;
        const chips = () => [...mask].filter(i => i !== CENTRO).length;
        const pintar = () => {
            [...ed.children].forEach((d, i) => d.classList.toggle('on', mask.has(i) || (conCentro && i === CENTRO && mask.size > 0)));
            if (contador) contador.textContent = todosDoce ? `${chips()} chips` : `${chips()} chips · ${nivelDe(chips())}`;
        };
        for (let i = 0; i < 25; i++) {
            const d = document.createElement('div');
            if (i === CENTRO) d.className = 'centro';
            d.addEventListener('click', () => {
                if (i === CENTRO) return;
                mask.has(i) ? mask.delete(i) : mask.add(i);
                sel.value = '__custom'; caja.hidden = false; pintar();
            });
            ed.appendChild(d);
        }
        sel.addEventListener('change', () => {
            caja.hidden = sel.value !== '__custom';
            if (sel.value !== '__custom') mask = new Set(presets[sel.value]);
            pintar();
        });
        pintar();
        return {
            valor() {
                const m = new Set(mask); if (conCentro) m.add(CENTRO); else m.delete(CENTRO);
                return { nombre: sel.value === '__custom' ? (nom.value.trim() || 'Forma especial') : sel.value, mask: [...m] };
            },
            chips,
        };
    }
    const selFigura = selectorForma($('sel-figura'), { presets: window.FIGURAS, inicial: 'X grande', contador: $('cnt-figura') });
    const selDoce = selectorForma($('sel-doce'), { presets: window.FORMAS_DOCE, inicial: Object.keys(window.FORMAS_DOCE)[0], conCentro: false, contador: $('cnt-doce') });
    const selFigura2 = selectorForma($('sel-figura2'), { presets: window.FIGURAS, inicial: 'Marco', contador: $('cnt-figura2') });
    // El acumulado conserva su figura de un canto a otro hasta que salga
    const presetsAcum = { ...window.FIGURAS };
    if (window.ACUM_FIG && !Object.values(window.FIGURAS).some(m => JSON.stringify([...m].sort()) === JSON.stringify([...window.ACUM_FIG.mask].sort())))
        presetsAcum[window.ACUM_FIG.nombre] = window.ACUM_FIG.mask;
    const selAcum = selectorForma($('sel-acum'), { presets: presetsAcum, inicial: (window.ACUM_FIG && window.ACUM_FIG.nombre) || 'Letra H', contador: $('cnt-acum') });
    let modoDoce = 'forma';   // por defecto el Bingo 12 lleva una forma; "Libre" queda como opción
    $('cnt-doce').textContent = `${selDoce.chips()} chips`;
    $('doce-modo').addEventListener('click', e => {
        const b = e.target.closest('button'); if (!b) return;
        modoDoce = b.dataset.modo;
        $('doce-modo').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
        $('sel-doce').hidden = modoDoce !== 'forma';
        $('cnt-doce').textContent = modoDoce === 'forma' ? `${selDoce.chips()} chips` : '12 libres';
    });
    $('on-figura2').addEventListener('change', e => $('sel-figura2').hidden = !e.target.checked);
    $('on-acum').addEventListener('change', e => $('acum-cuerpo').hidden = !e.target.checked);

    $('btn-nueva').addEventListener('click', async () => {
        const fig = selFigura.valor();
        const datos = {
            nombre: fig.nombre, mask: fig.mask, intervalo: Number($('intervalo').value),
            doce: modoDoce === 'forma' ? { modo: 'forma', ...selDoce.valor() } : { modo: 'libre' },
            figura2: $('on-figura2').checked ? selFigura2.valor() : null,
            acumulado: $('on-acum').checked ? { ...selAcum.valor(), limite: Number($('acum-limite').value) } : null,
            ...(window.leerPremiosNuevo ? window.leerPremiosNuevo() : {}),
        };
        if (modoDoce === 'forma' && selDoce.chips() !== 12) { msg('msg-nueva', { ok: false, mensaje: `La forma del Bingo 12 tiene ${selDoce.chips()} chips; deben ser 12.` }); return; }
        msg('msg-nueva', await postJSON('/admin/api/canto/nueva', datos));
    });

    // ---------- Control del canto ----------
    document.querySelectorAll('[data-accion]').forEach(b => b.addEventListener('click', async () => {
        const accion = b.dataset.accion;
        if (accion === 'terminar' && !confirm('¿Terminar el canto actual? Ya no se podrá continuar.')) return;
        msg('msg-canto', await postJSON('/admin/api/canto/' + accion));
    }));
    $('btn-intervalo').addEventListener('click', async () => {
        msg('msg-canto', await postJSON('/admin/api/canto/intervalo', { segundos: Number($('intervalo').value) }));
    });

    let primera = true;
    function pintarEstado(S) {
        $('k-estado').textContent = ESTADOS[S.estado] || S.estado;
        $('k-bolas').textContent = S.bolas.length;
        $('k-ult').textContent = S.bolas.length ? etiqueta(S.bolas[S.bolas.length - 1]) : '--';
        const abiertos = S.premios.filter(x => x.estado !== 'cerrado').length;
        $('k-premio').textContent = S.estado === 'sin_partida' ? '—' : `${abiertos} de ${S.premios.length} en juego`;
        $('k-figura').textContent = S.partida_id ? S.figura.nombre : '—';
        if (primera) { $('intervalo').value = S.intervalo; primera = false; }
        if (window.alEstado) window.alEstado(S);
        $('ganadores').innerHTML = S.premios.map((x, i) => {
            const gan = x.ganadores || [];
            const t = gan.length ? gan.map(gn => `@${esc(gn.usuario)} · #${esc(gn.serial)} · ${esc(gn.patron)} · bola ${gn.bolas}`).join('<br>') + (x.estado === 'ganado' ? '<br>(empates hasta la próxima bola)' : '') : (['jugando', 'pausa'].includes(S.estado) ? 'En juego' : 'Pendiente');
            return `<div class="premio-item ${gan.length ? 'ganado' : (['jugando', 'pausa'].includes(S.estado) ? 'actual' : '')}"><div class="num">${i + 1}</div><div><div class="t">${esc(x.nombre)}${x.figura && x.mask ? ' · ' + esc(x.figura) : ''}</div><div class="s">${t}</div></div></div>`;
        }).join('');
    }
    fetch('/api/estado').then(r => r.json()).then(pintarEstado);
    let ventaVersion = null;
    new EventSource('/stream').onmessage = ev => {
        const S = JSON.parse(ev.data);
        pintarEstado(S);
        if (ventaVersion !== null && S.venta_version !== ventaVersion) { cargarResumen(); if (tabActual === 'pagos') cargarPagos(); if (tabActual === 'ventas') cargarEncuestaAdmin(); }
        ventaVersion = S.venta_version;
    };

    // ---------- Pestañas ----------
    let tabActual = leerLS('b75:admin-tab', 'canto');
    function abrirTab(t) {
        tabActual = t;
        guardarLS('b75:admin-tab', t);
        document.querySelectorAll('#tabs button').forEach(b => b.classList.toggle('on', b.dataset.tab === t));
        document.querySelectorAll('.tab').forEach(d => d.hidden = d.id !== 'tab-' + t);
        if (t === 'pagos') cargarPagos();
        if (t === 'buscar') { buscar(); $('q').focus(); }
        if (t === 'imagenes') cargarOpcionesImg().then(generarImagen);
        if (t === 'premios') cargarReparto();
        if (window.alAbrirTab) window.alAbrirTab(t);
    }
    $('tabs').addEventListener('click', e => { const b = e.target.closest('button'); if (b) abrirTab(b.dataset.tab); });

    // ---------- Ventas: configuración ----------
    let CONF = null;
    const NOMBRES_EST = { disponible: 'Disponibles', reservado: 'Apartados', reportado: 'Por confirmar', confirmado: 'Vendidos' };
    async function cargarResumen() {
        const j = await (await fetch('/admin/api/resumen')).json();
        if (!j.ok) return;
        const b = $('badge-pagos');
        const pend = j.pagos_pendientes + j.deudas_reportadas + j.cobros_pendientes;
        b.hidden = !pend;
        b.textContent = pend;
        if (window.alResumen) window.alResumen(j);
        $('kpis-venta').innerHTML = Object.entries(NOMBRES_EST).map(([k, n]) =>
            `<div class="kpi"><b>${j.cartones[k] || 0}</b><span>${n.toUpperCase()}</span></div>`).join('');
        if (!CONF) {   // solo la primera vez, para no pisar lo que el admin está escribiendo
            CONF = j.config;
            $('c-cartas').value = CONF.cartas_por_carton;
            $('c-precio').value = CONF.precio_carton;
            $('c-meta-on').checked = !!CONF.meta.activa;
            $('c-meta-obj').value = CONF.meta.objetivo;
            pintarPromos();
            pintarPM();
            const cs = CONF.categorias;
            ['amarilla', 'azul', 'roja'].forEach(k => { $('cat-' + k + '-on').checked = (cs[k] || {}).activa !== false; });
            if (window.alConfig) window.alConfig(CONF);
            cargarEncuestaAdmin();
        }
    }
    $('guardar-basico').addEventListener('click', async () => msg('msg-basico', await postJSON('/admin/api/config', {
        cartas_por_carton: Number($('c-cartas').value), precio_carton: Number($('c-precio').value),
        meta: { activa: $('c-meta-on').checked, objetivo: Number($('c-meta-obj').value) },
    })));

    // Promociones
    function resumenPromo(p) {
        const precio = Number(CONF.precio_carton) || 0;
        if (p.tipo === 'nxm') {
            const total = (p.paga || 0) * precio, normal = (p.lleva || 0) * precio;
            return `Lleva ${p.lleva || 0} cartones y paga ${p.paga || 0}: ${bs(total)} · ahorra ${bs(Math.max(0, normal - total))}`;
        }
        const normal = (p.cantidad || 0) * precio;
        return `${p.cantidad || 0} cartones por ${bs(p.precio || 0)} · ahorra ${bs(Math.max(0, normal - (p.precio || 0)))}`;
    }
    function pintarPromos() {
        $('promos-edit').innerHTML = CONF.promos.map((p, i) => `
            <div class="fila-edit promo-card ${p.activa ? '' : 'off'}" data-i="${i}">
                <div class="pc-cab">
                    <span class="pc-tipo">${p.tipo === 'nxm' ? 'Lleva y paga' : 'Paquete'}</span>
                    <label class="pc-activa"><span>Activa</span><span class="sw"><input type="checkbox" data-k="activa" ${p.activa ? 'checked' : ''}><span></span></span></label>
                    <button class="btn-x" data-borrar="${i}" type="button" title="Quitar promoción">×</button>
                </div>
                <div class="pc-campos">
                    <label class="pc-c pc-nombre"><span>Nombre</span><input data-k="etiqueta" value="${esc(p.etiqueta)}" placeholder="Nombre visible"></label>
                    ${p.tipo === 'nxm'
                        ? `<label class="pc-c"><span>Lleva</span><input type="number" data-k="lleva" value="${p.lleva}" min="2"></label>
                           <label class="pc-c"><span>Paga</span><input type="number" data-k="paga" value="${p.paga}" min="1"></label>`
                        : `<label class="pc-c"><span>Cartones</span><input type="number" data-k="cantidad" value="${p.cantidad}" min="1"></label>
                           <label class="pc-c"><span>Precio total (Bs)</span><input type="number" data-k="precio" value="${p.precio}" min="0" step="0.01"></label>`}
                </div>
                <div class="pc-resumen">${resumenPromo(p)}</div>
            </div>`).join('') || '<p class="sub">Sin promociones.</p>';
    }
    $('promos-edit').addEventListener('input', e => {
        const f = e.target.closest('.fila-edit'); if (!f) return;
        const p = CONF.promos[f.dataset.i], k = e.target.dataset.k;
        p[k] = e.target.type === 'checkbox' ? e.target.checked : (e.target.type === 'number' ? Number(e.target.value) : e.target.value);
        f.querySelector('.pc-resumen').textContent = resumenPromo(p);
        f.classList.toggle('off', !p.activa);
    });
    $('promos-edit').addEventListener('click', e => { const b = e.target.closest('[data-borrar]'); if (b) { CONF.promos.splice(b.dataset.borrar, 1); pintarPromos(); } });
    $('add-paquete').addEventListener('click', () => { CONF.promos.push({ id: 'p' + Date.now(), tipo: 'paquete', etiqueta: 'Combo', cantidad: 4, precio: CONF.precio_carton * 4, activa: true }); pintarPromos(); });
    $('add-nxm').addEventListener('click', () => { CONF.promos.push({ id: 'p' + Date.now(), tipo: 'nxm', etiqueta: 'Lleva 5, paga 4', lleva: 5, paga: 4, activa: true }); pintarPromos(); });
    $('guardar-promos').addEventListener('click', async () => msg('msg-promos', await postJSON('/admin/api/config', { promos: CONF.promos })));

    // Pago móvil
    function pintarPM() {
        $('pm-edit').innerHTML = CONF.pago_movil.map((m, i) => `
            <div class="fila-edit pm" data-i="${i}">
                <label class="toggle"><input type="radio" name="pm-activo" data-k="activo" ${m.activo ? 'checked' : ''}> Activo</label>
                <input data-k="banco" value="${esc(m.banco)}" placeholder="Banco">
                <input data-k="telefono" value="${esc(m.telefono)}" placeholder="Teléfono">
                <input data-k="cedula" value="${esc(m.cedula)}" placeholder="Cédula / RIF">
                <input data-k="titular" value="${esc(m.titular)}" placeholder="Titular">
                <button class="btn-x" data-borrar="${i}" type="button" title="Quitar">×</button>
            </div>`).join('') || '<p class="sub">Sin cuentas.</p>';
    }
    $('pm-edit').addEventListener('input', e => {
        const f = e.target.closest('.fila-edit'); if (!f) return;
        const k = e.target.dataset.k;
        if (k === 'activo') CONF.pago_movil.forEach((m, i) => m.activo = String(i) === f.dataset.i);
        else CONF.pago_movil[f.dataset.i][k] = e.target.value;
    });
    $('pm-edit').addEventListener('click', e => { const b = e.target.closest('[data-borrar]'); if (b) { CONF.pago_movil.splice(b.dataset.borrar, 1); pintarPM(); } });
    $('add-pm').addEventListener('click', () => { CONF.pago_movil.push({ id: 'm' + Date.now(), banco: '', telefono: '', cedula: '', titular: '', activo: !CONF.pago_movil.length }); pintarPM(); });
    $('guardar-pm').addEventListener('click', async () => msg('msg-pm', await postJSON('/admin/api/config', { pago_movil: CONF.pago_movil })));

    $('guardar-cats').addEventListener('click', async () => msg('msg-cats', await postJSON('/admin/api/config', { categorias: {
        amarilla: { activa: $('cat-amarilla-on').checked }, azul: { activa: $('cat-azul-on').checked }, roja: { activa: $('cat-roja-on').checked },
    } })));

    // ---------- Encuestas múltiples (2 a 6 opciones + ocultar/mostrar votos) ----------
    function pintarOpsEnc(valores = ['', '']) {
        const cont = $('enc-ops');
        cont.innerHTML = valores.map((v, i) => `<div style="display:flex; gap:6px; align-items:center">
            <input class="enc-op-in" maxlength="60" value="${esc(v)}" placeholder="Opción ${i + 1}">
            ${valores.length > 2 ? `<button class="btn-x enc-del-op" data-i="${i}" type="button" title="Quitar">×</button>` : ''}
        </div>`).join('');
        $('enc-add-op').hidden = valores.length >= 6;
    }
    pintarOpsEnc(['', '', '']);
    $('enc-add-op').addEventListener('click', () => {
        const vals = [...document.querySelectorAll('.enc-op-in')].map(x => x.value);
        if (vals.length < 6) { vals.push(''); pintarOpsEnc(vals); }
    });
    $('enc-ops').addEventListener('click', e => {
        const b = e.target.closest('.enc-del-op'); if (!b) return;
        const vals = [...document.querySelectorAll('.enc-op-in')].map(x => x.value);
        vals.splice(Number(b.dataset.i), 1);
        pintarOpsEnc(vals);
    });
    async function cargarEncuestaAdmin() {
        const j = await (await fetch('/admin/api/encuesta')).json();
        const lista = j.encuestas || (j.encuesta ? [j.encuesta] : []);
        $('enc-actual').innerHTML = !lista.length ? '<p class="sub">Todavía no hay encuestas.</p>' : lista.map(e =>
            `<div class="enc-res" style="margin-bottom:10px">
                <div class="enc-res-cab"><b>${esc(e.pregunta)}</b><span class="est ${e.activa ? 'ok' : 'res'}">${e.activa ? 'Abierta' : 'Cerrada'}</span></div>` +
            e.opciones.map(o => { const n = (e.votos || {})[o.id] || 0, p = e.total ? Math.round(n / e.total * 100) : 0;
                return `<div class="enc-res-fila"><span>${esc(o.texto)}</span><span class="enc-barra"><i style="width:${p}%"></i></span><b>${p}% (${n})</b></div>`; }).join('') +
            `<div class="sub" style="margin:6px 0 8px">${e.total || 0} voto${e.total === 1 ? '' : 's'} · Clientes ven: <b>${e.mostrar_votos ? '% y votos' : 'solo %'}</b></div>
             <div class="fila-btns">
                <button class="btn" data-enc-votos="${e.id}" type="button" style="padding:6px 10px; font-size:0.75rem">${e.mostrar_votos ? 'Ocultar votos' : 'Mostrar votos'}</button>
                ${e.activa ? `<button class="btn btn-rojo" data-enc-cerrar="${e.id}" type="button" style="padding:6px 10px; font-size:0.75rem">Cerrar</button>` : ''}
             </div></div>`).join('');
    }
    $('enc-actual').addEventListener('click', async e => {
        const tv = e.target.closest('[data-enc-votos]');
        if (tv) { msg('msg-enc', await postJSON('/admin/api/encuesta', { accion: 'toggle_votos', id: Number(tv.dataset.encVotos) })); cargarEncuestaAdmin(); return; }
        const ce = e.target.closest('[data-enc-cerrar]');
        if (ce) { msg('msg-enc', await postJSON('/admin/api/encuesta', { accion: 'cerrar', id: Number(ce.dataset.encCerrar) })); cargarEncuestaAdmin(); }
    });
    $('enc-publicar').addEventListener('click', async () => {
        const ops = [...document.querySelectorAll('.enc-op-in')].map(x => x.value.trim()).filter(Boolean);
        const j = await postJSON('/admin/api/encuesta', { accion: 'crear', pregunta: $('enc-preg').value, opciones: ops, mostrar_votos: $('enc-mostrar-votos').checked });
        msg('msg-enc', j);
        if (j.ok) { $('enc-preg').value = ''; pintarOpsEnc(['', '', '']); cargarEncuestaAdmin(); }
    });
    $('enc-cerrar').addEventListener('click', async () => {
        if (!confirm('¿Cerrar todas las encuestas activas?')) return;
        msg('msg-enc', await postJSON('/admin/api/encuesta', { accion: 'cerrar' })); cargarEncuestaAdmin();
    });

    $('btn-generar').addEventListener('click', async () => {
        const j = await postJSON('/admin/api/cartones/generar', { cantidad: Number($('gen-cantidad').value), categoria: $('gen-cat').value });
        msg('msg-generar', j); cargarResumen();
    });
    $('btn-importar').addEventListener('click', async () => {
        const j = await postJSON('/admin/api/cartones/importar', { texto: $('imp-texto').value });
        msg('msg-importar', j); cargarResumen();
    });

    // ---------- Pagos ----------
    let estadoPagos = 'reportado';
    async function cargarPagos() {
        document.querySelectorAll('[data-pagos]').forEach(b => b.classList.toggle('btn-oro', b.dataset.pagos === estadoPagos));
        const j = await (await fetch('/admin/api/pagos?estado=' + estadoPagos)).json();
        $('lista-pagos').innerHTML = j.pagos.map(p => {
            const wa = 'https://wa.me/' + String(p.telefono).replace(/\D/g, '').replace(/^0/, '58');
            return `<div class="pago-item est-p-${p.estado}">
                <div class="pi-main">
                    <div class="pi-monto mont">${bs(p.monto)}</div>
                    <div><b>@${esc(p.usuario)}</b> · ${esc(p.nombre)} · <a href="${wa}" target="_blank" rel="noopener">${esc(p.telefono)}</a></div>
                    <div class="sub" style="margin:4px 0 0">Ref. <b>${esc(p.referencia)}</b> · ${esc(p.banco)}${p.telefono_pago ? ' · desde ' + esc(p.telefono_pago) : ''} · ${esc(p.creado)}</div>
                    ${p.ref_duplicada ? '<div class="alerta-dup">⚠ REFERENCIA REPETIDA: este número ya apareció en otro pago.</div>' : ''}
                    ${p.comprobante_url ? `<div style="margin-top:6px"><a class="btn btn-mini" href="${p.comprobante_url}" target="_blank" rel="noopener">Ver comprobante</a></div>` : ''}
                    <div class="chips" style="margin-top:6px">${p.seriales.map(s => `<span class="chip">${esc(s)}</span>`).join('')}</div>
                    ${p.detalle || p.regalos || p.rapido ? `<div class="sub" style="margin:6px 0 0">${p.detalle ? 'Precio: ' + esc(p.detalle) : ''}${p.rapido ? ' · pago rápido' : ''}${p.fraude ? ' · <b class="txt-rojo">FRAUDE</b>' : ''}</div>` : ''}
                    ${p.motivo ? `<div class="sub" style="margin:6px 0 0">Motivo: ${esc(p.motivo)}</div>` : ''}
                    ${p.revisado ? `<div class="sub" style="margin:4px 0 0">Revisado por @${esc(p.revisado_por)} · ${esc(p.revisado)}</div>` : ''}
                </div>
                ${p.estado === 'reportado' ? `<div class="pi-acc">
                    <button class="btn btn-oro" data-confirmar="${p.id}" type="button">Confirmar pago</button>
                    <button class="btn btn-rojo" data-rechazar="${p.id}" type="button">Rechazar</button></div>` : ''}
            </div>`;
        }).join('') || `<div class="vacio">No hay pagos ${estadoPagos === 'reportado' ? 'por confirmar' : 'en esta lista'}.</div>`;
    }
    document.querySelectorAll('[data-pagos]').forEach(b => b.addEventListener('click', () => { estadoPagos = b.dataset.pagos; cargarPagos(); }));
    $('lista-pagos').addEventListener('click', async e => {
        const c = e.target.closest('[data-confirmar]'), r = e.target.closest('[data-rechazar]');
        if (c) { const j = await postJSON(`/admin/api/pagos/${c.dataset.confirmar}/confirmar`); avisoToast(j.mensaje); }
        if (r) {
            const motivo = prompt('Motivo del rechazo (lo verá el cliente):', 'No encontramos el pago con esa referencia');
            if (motivo === null) return;
            const fraude = confirm('¿Fue un pago FALSO (fraude)?\n\nAceptar = sí: se le quitan puntos y recibe una advertencia (a las 3 queda vetado).\nCancelar = no, solo rechazar.');
            const j = await postJSON(`/admin/api/pagos/${r.dataset.rechazar}/rechazar`, { motivo, fraude });
            avisoToast(j.mensaje);
        }
        cargarPagos(); cargarResumen();
    });

    // ---------- Buscar ----------
    let tBuscar = null, filtroEstado = '';
    $('filtros-estado').addEventListener('click', e => {
        const b = e.target.closest('[data-estado]'); if (!b) return;
        filtroEstado = b.dataset.estado;
        $('filtros-estado').querySelectorAll('.filtro').forEach(x => x.classList.toggle('on', x === b));
        buscar();
    });
    async function buscar() {
        const j = await (await fetch('/admin/api/buscar?q=' + encodeURIComponent($('q').value) + '&estado=' + filtroEstado)).json();
        $('res-usuarios').innerHTML = j.usuarios.map(u => {
            const wa = 'https://wa.me/' + String(u.telefono).replace(/\D/g, '').replace(/^0/, '58');
            return `<div class="usuario-item">
                <div class="ui-top"><div><b>@${esc(u.usuario)}</b> · ${esc(u.nombre)}</div><a class="btn btn-wa-mini" href="${wa}" target="_blank" rel="noopener">WhatsApp ${esc(u.telefono)}</a></div>
                <div class="chips">${u.cartones.map(c => `<span class="chip est-c-${c.estado}" data-serial="${esc(c.serial)}">#${esc(c.serial)}</span>`).join('') || '<span class="sub">Sin cartones</span>'}</div>
            </div>`;
        }).join('') || '<div class="sub">Sin resultados.</div>';
        $('res-cnt').textContent = `(${j.cartones.length})`;
        $('res-cartones').innerHTML = j.cartones.map(c =>
            `<span class="chip est-c-${c.estado}" data-serial="${esc(c.serial)}">#${esc(c.serial)}${c.usuario ? ' · @' + esc(c.usuario) : ''}</span>`).join('') || '<span class="sub">Sin resultados.</span>';
    }
    $('q').addEventListener('input', () => { clearTimeout(tBuscar); tBuscar = setTimeout(buscar, 200); });
    document.addEventListener('click', async e => {
        const chip = e.target.closest('#tab-buscar [data-serial]');
        if (!chip) return;
        const j = await (await fetch('/admin/api/carton/' + encodeURIComponent(chip.dataset.serial))).json();
        if (!j.ok) return;
        $('ver-carton').innerHTML = `<div class="panel" style="background:#0b0b0b">
            <div class="mi-top"><span class="mont mi-num">CARTÓN #${esc(j.serial)}</span><span class="chip est-c-${j.estado}">${esc(j.estado)}</span></div>
            <div class="sub" style="margin:0 0 10px">${j.usuario ? `Dueño: <b>@${esc(j.usuario)}</b> · ${esc(j.telefono)}` : 'Sin dueño'}</div>
            ${miniCartasHTML(j.cartas)}
            <div class="fila-btns" style="margin-top:12px">
                <input id="asig-alias" placeholder="alias del jugador" style="flex:1; min-width:140px" autocapitalize="none">
                <button class="btn btn-oro" id="btn-asig" type="button">Asignar (pagado)</button>
                <button class="btn btn-rojo" id="btn-liberar" type="button">Liberar</button>
            </div><div class="msg-admin" id="msg-asig"></div></div>`;
        $('btn-asig').onclick = async () => { msg('msg-asig', await postJSON('/admin/api/cartones/asignar', { seriales: j.serial, usuario: $('asig-alias').value })); buscar(); };
        $('btn-liberar').onclick = async () => { if (!confirm(`¿Liberar el cartón #${j.serial}? Vuelve a estar a la venta.`)) return; msg('msg-asig', await postJSON('/admin/api/cartones/liberar', { seriales: j.serial })); buscar(); };
    });

    // ---------- Premios: calculadora del reparto ----------
    const PREMIOS_CALC = [['lleno', 'Cartón Lleno', '#c5a059'], ['figura', 'Bingo Figura', '#e3c27a'], ['rapido', 'Bingo Rápido', '#a8823c'],
                          ['doce', 'Bingo 12', '#8d6e3a'], ['figura2', 'Bingo Figura 2', '#f3dca0'], ['acumulado', 'Acumulado (aporte)', '#d9774f']];
    const SUGERIDO = { lleno: [40, 60], figura: [20, 30], rapido: [10, 15], doce: [5, 10], figura2: [10, 20], acumulado: [3, 8] };
    const GANANCIA_MIN = 15;
    let REP = null, POZO = 0, PRECIO = 0;
    const redondear = (v, r) => Math.round(v / r) * r;
    async function cargarReparto() {
        const j = await (await fetch('/admin/api/resumen')).json();
        REP = JSON.parse(JSON.stringify(j.config.reparto)); POZO = j.config.acumulado_pozo; PRECIO = j.config.precio_carton;
        REP.activos = REP.activos || {};
        PREMIOS_CALC.forEach(([k]) => { if (REP.activos[k] === undefined) REP.activos[k] = k !== 'figura2'; });
        if (!REP.base) REP.base = j.config.meta.objetivo || 300;
        $('r-base').value = REP.base; $('r-precio').value = bs(PRECIO); $('r-redondeo').value = REP.redondeo; $('r-pozo').value = POZO;
        pintarFilas();
    }
    function pintarFilas() {
        // activos primero; los desactivados quedan al final, en gris
        const orden = [...PREMIOS_CALC].sort((a, b) => (REP.activos[b[0]] ? 1 : 0) - (REP.activos[a[0]] ? 1 : 0));
        $('r-filas').innerHTML = orden.map(([k, n, col]) => {
            const on = REP.activos[k];
            return `<div class="r-fila ${on ? '' : 'off'}" data-k="${k}">
                <label class="sw" title="${on ? 'Desactivar' : 'Activar'}"><input type="checkbox" data-act="${k}" ${on ? 'checked' : ''}><span></span></label>
                <span class="r-nom"><span><i class="r-color" style="background:${col}"></i>${n}</span><small>Sugerido ${SUGERIDO[k][0]}–${SUGERIDO[k][1]} %</small></span>
                <span class="r-pct" id="pct-${k}"></span><span class="r-bs" id="bs-${k}"></span>
                <span class="r-hint" id="hint-${k}"></span>
                <div class="r-ctl">
                    <button type="button" class="r-paso" data-menos="${k}" ${on ? '' : 'disabled'} aria-label="Bajar">−</button>
                    <input type="range" min="0" max="70" step="1" data-k="${k}" value="${REP.porcentajes[k] || 0}" ${on ? '' : 'disabled'}>
                    <button type="button" class="r-paso" data-mas="${k}" ${on ? '' : 'disabled'} aria-label="Subir">+</button>
                </div></div>`;
        }).join('');
        pintarReparto();
    }
    function pintarReparto() {
        if (!REP) return;
        REP.base = Number($('r-base').value) || 1; REP.redondeo = Number($('r-redondeo').value);
        const total = REP.base * PRECIO;
        $('r-recaudado').textContent = `${bs(total)} (${REP.base} cartones × ${bs(PRECIO)})`;
        let suma = 0;
        $('r-barra').innerHTML = PREMIOS_CALC.map(([k, n, col]) => {
            const on = REP.activos[k], p = on ? (REP.porcentajes[k] || 0) : 0; suma += p;
            $('pct-' + k).textContent = p + ' %';
            $('bs-' + k).textContent = on ? bs(redondear(total * p / 100, REP.redondeo)) : 'Desactivado';
            const [a, b] = SUGERIDO[k], h = $('hint-' + k);
            h.textContent = !on ? '' : p < a ? `sube ${a - p} %` : p > b ? `baja ${p - b} %` : 'en rango';
            h.className = 'r-hint ' + (!on ? '' : (p < a || p > b) ? 'fuera' : 'bien');
            return p ? `<div style="width:${p}%;background:${col}" title="${n}: ${p} %"></div>` : '';
        }).join('') + (suma < 100 ? `<div class="r-gan" style="width:${100 - suma}%" title="Ganancia"></div>` : '');
        const gan = total - PREMIOS_CALC.reduce((a, [k]) => a + (REP.activos[k] ? redondear(total * (REP.porcentajes[k] || 0) / 100, REP.redondeo) : 0), 0);
        const ganPct = 100 - suma;
        let consejo = '';
        if (suma > 100) consejo = `<div class="malo">Los premios suman ${suma} %: te pasas del 100 %. Baja ${suma - 100} % en algún premio.</div>`;
        else if (ganPct < GANANCIA_MIN) {
            const mayor = PREMIOS_CALC.filter(([k]) => REP.activos[k]).sort((a, b) => (REP.porcentajes[b[0]] || 0) - (REP.porcentajes[a[0]] || 0))[0];
            consejo = `<div class="aviso-r">Tu ganancia queda baja. Para llegar al ${GANANCIA_MIN} %, baja ${GANANCIA_MIN - ganPct} % en ${mayor ? mayor[1] : 'algún premio'}.</div>`;
        }
        $('r-ganancia').innerHTML = `Ganancia: <b>${bs(gan)}</b> (${ganPct} %) · Premios: ${suma} %` + consejo;
        const aporte = REP.activos.acumulado ? redondear(total * (REP.porcentajes.acumulado || 0) / 100, REP.redondeo) : 0;
        $('r-pozo-ver').textContent = bs(POZO);
        $('r-pozo-aporte').textContent = aporte ? `Este canto aportaría ${bs(aporte)}; el pozo quedaría en ${bs(POZO + aporte)} si nadie lo gana.` : 'El acumulado no recibe aporte en este reparto.';
    }
    $('r-filas').addEventListener('input', e => {
        const k = e.target.dataset.k; if (k) { REP.porcentajes[k] = Number(e.target.value); pintarReparto(); }
        const a = e.target.dataset.act; if (a) { REP.activos[a] = e.target.checked; pintarFilas(); }
    });
    $('r-filas').addEventListener('click', e => {
        const b = e.target.closest('[data-mas],[data-menos]'); if (!b) return;
        const k = b.dataset.mas || b.dataset.menos, d = b.dataset.mas ? 1 : -1;
        REP.porcentajes[k] = Math.max(0, Math.min(70, (REP.porcentajes[k] || 0) + d));
        document.querySelector(`#r-filas input[data-k="${k}"]`).value = REP.porcentajes[k];
        pintarReparto();
    });
    ['r-base', 'r-redondeo'].forEach(id => $(id).addEventListener('input', pintarReparto));
    $('r-guardar').addEventListener('click', async () => msg('msg-reparto', await postJSON('/admin/api/config', { reparto: REP })));
    $('r-pozo-guardar').addEventListener('click', async () => { const j = await postJSON('/admin/api/config', { acumulado_pozo: Number($('r-pozo').value) }); msg('msg-pozo', j); cargarReparto(); });

    // ---------- Imágenes para WhatsApp ----------
    let tipoImg = 'cartel';
    async function generarImagen() {
        document.querySelectorAll('#img-tipos button').forEach(b => b.classList.toggle('on', b.dataset.img === tipoImg));
        await Imagenes.dibujar($('lienzo'), tipoImg, await Imagenes.datos());
    }
    let datosImg = null;
    async function cargarOpcionesImg() {
        datosImg = await Imagenes.datos();
        $('img-enlace-on').checked = !!datosImg.imagen.mostrar_enlace;
        $('img-enlace').value = datosImg.imagen.enlace || '';
    }
    $('img-guardar').addEventListener('click', async () => {
        const j = await postJSON('/admin/api/config', { imagen: { mostrar_enlace: $('img-enlace-on').checked, enlace: $('img-enlace').value } });
        msg('msg-img', j); generarImagen();
    });
    $('img-gif').addEventListener('click', async () => {
        const b = $('img-gif'); b.disabled = true;
        try {
            const blob = await Imagenes.gif(await Imagenes.datos(), p => b.textContent = `Generando… ${Math.round(p * 100)}%`);
            const url = URL.createObjectURL(blob);
            $('gif-vista').src = url; $('gif-vista').hidden = false;
            const d = $('gif-descargar'); d.href = url; d.download = `bingo75-animado-${new Date().toISOString().slice(0, 10)}.gif`; d.hidden = false;
            msg('msg-img', { ok: true, mensaje: `GIF listo (${Math.round(blob.size / 1024)} KB)` });
        } catch (e) { msg('msg-img', { ok: false, mensaje: 'No se pudo generar el GIF: ' + e.message }); }
        b.disabled = false; b.textContent = 'Generar GIF';
    });
    $('img-tipos').addEventListener('click', e => { const b = e.target.closest('button'); if (b) { tipoImg = b.dataset.img; generarImagen(); } });
    $('img-descargar').addEventListener('click', () => {
        const a = document.createElement('a');
        a.download = `bingo75-${tipoImg}-${new Date().toISOString().slice(0, 10)}.png`;
        a.href = $('lienzo').toDataURL('image/png'); a.click();
    });
    $('img-copiar').addEventListener('click', () => $('lienzo').toBlob(async b => {
        try { await navigator.clipboard.write([new ClipboardItem({ 'image/png': b })]); msg('msg-img', { ok: true, mensaje: 'Imagen copiada: pégala en WhatsApp Web' }); }
        catch (e) { msg('msg-img', { ok: false, mensaje: 'Tu navegador no deja copiar imágenes; usa Descargar' }); }
    }));

    window.ADM = { msg, cargarResumen, abrirTab };
    cargarResumen();
    abrirTab(tabActual);
})();
