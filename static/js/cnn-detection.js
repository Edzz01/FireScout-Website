// Polls /cnn/status and updates the CNN panel only.
// Separate from dashboard.js so ROS telemetry indicators are unaffected.

(function () {

    const POLL_MS = 1500;

    const el = (id) => document.getElementById(id);

    function pct(v) {
        return Math.round((Number(v) || 0) * 100);
    }

    function setOffline(msg) {
        const online = el('cnnOnline');
        if (!online) return;
        online.textContent = msg || 'CNN offline';
        el('cnnFireState').textContent = '--';
        el('cnnSmokeState').textContent = '--';
        el('cnnFireConf').textContent = '0';
        el('cnnSmokeConf').textContent = '0';
        el('cnnInference').textContent = '--';
    }

    async function poll() {

        if (!el('cnnPanel')) return;

        try {

            const res = await fetch('/cnn/status', { cache: 'no-store' });

            if (!res.ok) throw new Error('status ' + res.status);

            const d = await res.json();

            if (!d.connected) {
                setOffline('Camera not connected');
                return;
            }

            el('cnnOnline').textContent = 'Online';
            el('cnnFireState').textContent = d.fire ? 'FIRE' : 'Clear';
            el('cnnSmokeState').textContent = d.smoke ? 'SMOKE' : 'Clear';
            el('cnnFireConf').textContent = pct(d.fire_confidence);
            el('cnnSmokeConf').textContent = pct(d.smoke_confidence);
            el('cnnInference').textContent =
                d.inference_ms !== undefined ? Math.round(d.inference_ms) : '--';

        } catch (e) {
            setOffline('CNN offline');
        }
    }

    poll();
    setInterval(poll, POLL_MS);

})();
