// script.js

const API_BASE = (location.protocol === 'file:') ? 'http://localhost:5000' : (location.origin.includes(':8000') ? 'http://localhost:5000' : 'http://localhost:5000');

// Play stream into card id="video-<index>"
function playStream(index) {
    const container = document.getElementById(`video-${index}`);
    if (!container) { console.warn('container not found', index); return; }
    // if already has injected stream for this index, just change src
    let img = container.querySelector(`#detectedStream-${index}`);
    const src = `${API_BASE}/video_feed?cam=${index}`;
    if (!img) {
        container.innerHTML = '';
        img = document.createElement('img');
        img.id = `detectedStream-${index}`;
        img.src = src;
        img.alt = `stream-${index}`;
        img.style.width = '100%';
        img.style.height = '100%';
        img.style.objectFit = 'cover';
        container.appendChild(img);
    } else {
        img.src = src;
    }
}

// attach streams to all visible slots
function attachStreamToAll(max = 4) {
    for (let i = 0; i < max; i++) {
        playStream(i);
    }
}

// request a snapshot and show it in a new tab (or download)
function snapshot(index) {
    const url = `${API_BASE}/snapshot?cam=${index}&_=${Date.now()}`;
    window.open(url, '_blank');
}

// refresh status (simple)
async function refreshStatus() {
    const srvTxt = document.getElementById('srvTxt');
    try {
        const r = await fetch(`${API_BASE}/status`);
        const j = await r.json();
        if (j.running) srvTxt.textContent = 'online';
        else srvTxt.textContent = 'offline';
    } catch (err) {
        srvTxt.textContent = 'offline';
    }
}

// SSE listener -> call openReportModal when event received
(function startSSE() {
    try {
        const sseUrl = `${API_BASE}/events/stream`;
        const evt = new EventSource(sseUrl);
        evt.onmessage = function (e) {
            try {
                const data = JSON.parse(e.data);
                console.log('Event from server', data);
                // call frontend modal if exists
                if (typeof openReportModal === 'function') {
                    openReportModal({
                        id: data.id || data.event,
                        camera: data.camera,
                        datetime: data.ts,
                        type: data.event,
                        description: JSON.stringify(data.details || {}),
                        image_url: data.image_url || null
                    });
                } else {
                    // fallback: open our included modal
                    openReportModal({
                        id: data.id || data.event,
                        camera: data.camera,
                        datetime: data.ts,
                        type: data.event,
                        description: JSON.stringify(data.details || {}),
                        image_url: data.image_url || null
                    });
                }
            } catch (err) { console.error('SSE parse error', err); }
        };
        evt.onerror = function (err) { console.error('SSE error', err); evt.close(); setTimeout(startSSE, 5000); };
    } catch (e) { console.error('SSE start failed', e); }
})();

// Modal functions (openReportModal expected by server-integration)
function openReportModal(data) {
    const modal = document.getElementById('reportModal');
    document.getElementById('modalTitle').textContent = `Event ${data.type || ''}`;
    document.getElementById('modalEvent').textContent = data.type || '';
    document.getElementById('modalCamera').textContent = data.camera ?? '';
    document.getElementById('modalTime').textContent = data.datetime ?? '';
    document.getElementById('modalDetails').textContent = data.description || '';
    const wrap = document.getElementById('modalImageWrap');
    wrap.innerHTML = '';
    if (data.image_url) {
        const img = document.createElement('img');
        img.src = data.image_url;
        wrap.appendChild(img);
    } else if (data.camera !== undefined) {
        // try to fetch snapshot from server
        const img = document.createElement('img');
        img.src = `${API_BASE}/snapshot?cam=${data.camera}&_=${Date.now()}`;
        wrap.appendChild(img);
    }
    modal.setAttribute('aria-hidden', 'false');
}

function closeReportModal() {
    document.getElementById('reportModal').setAttribute('aria-hidden', 'true');
}

// on load refresh status
window.addEventListener('load', () => { refreshStatus(); });
