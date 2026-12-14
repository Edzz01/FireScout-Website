
// ============================================================
// FireScout — Dashboard controller
// ============================================================

const socket = io();


// ============================================================
// EXISTING WEBSITE CONNECTION STATUS
// ============================================================

function setConnection(online) {
    document.querySelectorAll('[data-field="conn-dot"]').forEach(el => {
        el.classList.toggle('offline', !online);
    });

    document.querySelectorAll('[data-field="conn-text"]').forEach(el => {
        el.textContent = online ? 'Online' : 'Offline';
    });
}

socket.on('connect', () => setConnection(true));
socket.on('disconnect', () => setConnection(false));


// ============================================================
// NEW: INDEPENDENT ARDUINO SENSOR TELEMETRY
// ============================================================

function formatSensorDistance(value) {
    if (value === null || value === undefined) {
        return '--';
    }

    const distance = Number(value);

    if (!Number.isFinite(distance)) {
        return '--';
    }

    // Arduino uses 999 when the ultrasonic sensor gets no echo.
    if (distance >= 999) {
        return 'No echo';
    }

    return distance.toFixed(1) + ' cm';
}


function updateSensorConnection(online) {
    document.querySelectorAll('[data-field="sensor-conn-dot"]').forEach(el => {
        el.classList.toggle('offline', !online);
    });

    setField(
        'sensor-conn-text',
        online ? 'Connected' : 'Disconnected'
    );
}


function handleSensorUpdate(data) {
    if (!data) {
        return;
    }

    // Object temperature from MLX90614
    if (data.temperature !== undefined) {
        const temperature = Number(data.temperature);

        setField(
            'sensor-temperature',
            Number.isFinite(temperature)
                ? temperature.toFixed(1)
                : '--'
        );
    }

    // MQ-2 gas sensor ADC reading
    if (data.gas !== undefined) {
        setField(
            'sensor-gas',
            data.gas === null ? '--' : data.gas
        );
    }

    // Ultrasonic sensor 1
    if (data.ultrasonic_1 !== undefined) {
        setField(
            'sensor-ultrasonic-1',
            formatSensorDistance(data.ultrasonic_1)
        );
    }

    // Ultrasonic sensor 2
    if (data.ultrasonic_2 !== undefined) {
        setField(
            'sensor-ultrasonic-2',
            formatSensorDistance(data.ultrasonic_2)
        );
    }

    // Device identification
    if (data.device_id) {
        setField('sensor-device', data.device_id);
    }

    // Last successful update
    if (data.last_update) {
        const timestamp = Number(data.last_update);

        if (Number.isFinite(timestamp)) {
            setField(
                'sensor-last-update',
                new Date(timestamp * 1000).toLocaleTimeString()
            );
        }
    }

    updateSensorConnection(data.connected === true);
}


// Receive live Arduino sensor readings through Socket.IO.
socket.on('sensor_update', handleSensorUpdate);


// Retrieve the latest sensor readings when the dashboard loads.
async function refreshSensorTelemetry() {
    try {
        const response = await fetch('/api/sensor-telemetry', {
            method: 'GET',
            credentials: 'same-origin',
            cache: 'no-store'
        });

        if (!response.ok) {
            if (response.status === 401 || response.status === 403) {
                updateSensorConnection(false);
                return;
            }

            throw new Error(
                'Sensor API returned HTTP ' + response.status
            );
        }

        const data = await response.json();

        handleSensorUpdate(data);

    } catch (error) {
        console.error(
            'FireScout sensor telemetry error:',
            error
        );

        updateSensorConnection(false);
    }
}


// Initial sensor data request.
refreshSensorTelemetry();


// Check for updated readings and connection freshness every 2 seconds.
setInterval(refreshSensorTelemetry, 2000);


// ============================================================
// EXISTING TAB NAVIGATION
// ============================================================

const navItems = document.querySelectorAll('.nav-item[data-tab]');
const panels = document.querySelectorAll('.tab-panel[data-panel]');

navItems.forEach(btn => {

    btn.addEventListener('click', () => {

        const tab = btn.dataset.tab;

        navItems.forEach(b => {
            b.classList.toggle('active', b.dataset.tab === tab);
        });

        panels.forEach(p => {
            p.classList.toggle('active', p.dataset.panel === tab);
        });

    });

});


// ============================================================
// EXISTING LIVE TELEMETRY HELPERS
// ============================================================

function setField(name, value) {

    document.querySelectorAll(`[data-field="${name}"]`).forEach(el => {
        el.textContent = value;
    });

}


function updateFireStatus(fire, confidence) {

    const banner = document.getElementById('fireAlertBanner');
    const bannerIcon = document.getElementById('fireAlertIcon');
    const bannerText = document.getElementById('fireAlertText');

    const hero = document.getElementById('detectionHero');
    const heroIcon = document.getElementById('detectionIcon');
    const heroText = document.getElementById('detectionStatusText');

    const confValue = document.getElementById('confidenceValue');
    const confBar = document.getElementById('confidenceBar');

    const intensityValue = document.getElementById('intensityValue');


    if (banner) {

        banner.classList.toggle('danger', fire);

        bannerIcon.className =
            'fa-solid ' +
            (fire ? 'fa-fire' : 'fa-shield-halved');

        bannerText.textContent = fire
            ? 'Fire detected — check the AI Detection tab'
            : 'All clear — no fire detected';

    }


    if (hero) {

        hero.classList.toggle('fire-active', fire);

        heroIcon.innerHTML =
            `<i class="fa-solid ${fire ? 'fa-fire' : 'fa-shield-halved'}"></i>`;

        heroText.textContent = fire
            ? 'FIRE DETECTED'
            : 'SAFE';

    }


    if (confValue) {
        confValue.textContent = confidence;
    }

    if (confBar) {
        confBar.style.width = confidence + '%';
    }


    if (intensityValue) {

        let level = 'None';

        if (fire) {
            level = confidence > 75
                ? 'High'
                : confidence > 40
                    ? 'Medium'
                    : 'Low';
        }

        intensityValue.textContent = level;

    }

}


// ============================================================
// EXISTING ROS ROBOT TELEMETRY
// ============================================================

let lastFireState = null;

socket.on('robot_update', (data) => {

    if (data.battery !== undefined) {

        // Battery can be null until a real battery sensor exists.
        setField(
            'battery',
            data.battery !== null
                ? Number(data.battery).toFixed(1)
                : '--'
        );

    }

    // These are existing ROS values.
    // They are intentionally separate from Arduino sensor fields.

    if (data.temperature !== undefined) {
        setField('temperature', data.temperature);
    }

    if (data.distance !== undefined) {
        setField('distance', data.distance);
    }

    if (data.mode !== undefined) {
        setField('mode', data.mode);
    }


    if (data.fire !== undefined) {

        updateFireStatus(
            data.fire,
            data.confidence || 0
        );

        if (
            lastFireState !== null &&
            data.fire !== lastFireState
        ) {

            addLog(
                data.fire
                    ? 'Fire detected by AI model'
                    : 'Fire no longer detected',

                data.fire
                    ? 'fa-fire'
                    : 'fa-shield-halved'
            );

        }

        lastFireState = data.fire;

    }

});


// ============================================================
// EXISTING ACTIVITY LOG
// ============================================================

function addLog(message, icon = 'fa-circle-info') {

    const time = new Date().toLocaleTimeString([], {
        hour: '2-digit',
        minute: '2-digit'
    });

    const entryHTML =
        `<li>
            <i class="fa-solid ${icon}"></i>
            ${message}
            <span class="log-time">${time}</span>
        </li>`;

    const full = document.getElementById('logListFull');

    if (full) {
        full.insertAdjacentHTML('afterbegin', entryHTML);
    }

    const mini = document.getElementById('logListMini');

    if (mini) {

        mini.insertAdjacentHTML('afterbegin', entryHTML);

        while (mini.children.length > 4) {
            mini.removeChild(mini.lastChild);
        }

    }

}


// ============================================================
// EXISTING ROBOT COMMANDS
// ============================================================

function sendCommand(command) {

    fetch('/robot/command', {

        method: 'POST',

        headers: {
            'Content-Type': 'application/json'
        },

        body: JSON.stringify({ command })

    }).catch(() => {

        addLog(
            'Failed to send command — check connection',
            'fa-triangle-exclamation'
        );

    });

}


function sendMode(mode) {

    fetch('/robot/mode', {

        method: 'POST',

        headers: {
            'Content-Type': 'application/json'
        },

        body: JSON.stringify({ mode })

    }).catch(() => {

        addLog(
            'Failed to change mode — check connection',
            'fa-triangle-exclamation'
        );

    });

}


// ============================================================
// EXISTING MODE TOGGLE (AUTO / MANUAL)
// ============================================================

const modeToggle = document.getElementById('modeToggle');

const dpad = document.getElementById('dpad');

const dpadHint = document.getElementById('dpadHint');


if (modeToggle) {

    modeToggle.querySelectorAll('button').forEach(btn => {

        btn.addEventListener('click', () => {

            const mode = btn.dataset.mode;

            modeToggle.querySelectorAll('button').forEach(b => {
                b.classList.toggle('active', b === btn);
            });

            if (dpad) {
                dpad.classList.toggle(
                    'disabled',
                    mode !== 'MANUAL'
                );
            }

            if (dpadHint) {
                dpadHint.classList.toggle(
                    'hidden',
                    mode === 'MANUAL'
                );
            }

            setField('mode', mode);

            sendMode(mode);

            addLog(
                `Switched to ${mode} mode`,
                'fa-toggle-on'
            );

        });

    });

}


// ============================================================
// EXISTING D-PAD
// ============================================================

if (dpad) {

    dpad.querySelectorAll('button').forEach(btn => {

        btn.addEventListener('click', () => {

            if (dpad.classList.contains('disabled')) {
                return;
            }

            const commandMap = {
                up: 'FORWARD',
                down: 'BACKWARD',
                left: 'LEFT',
                right: 'RIGHT'
            };

            const command = commandMap[btn.dataset.dir];

            sendCommand(command);

            addLog(
                `Command sent: ${command}`,
                'fa-gamepad'
            );

        });

    });

}


// ============================================================
// EXISTING EMERGENCY STOP
// ============================================================

const stopBtn = document.getElementById('stopBtn');

if (stopBtn) {

    stopBtn.addEventListener('click', () => {

        sendCommand('STOP');

        addLog(
            'Emergency stop triggered',
            'fa-stop'
        );

    });

}


// ============================================================
// EXISTING FIRE EXTINGUISHER CONTROL
// Tap once to arm, tap again to confirm.
// ============================================================

const extinguishBtn = document.getElementById('extinguishBtn');

let armed = false;

let armTimer = null;


function resetExtinguishBtn() {

    if (!extinguishBtn) {
        return;
    }

    armed = false;

    extinguishBtn.classList.remove('armed');

    extinguishBtn.querySelector('span').textContent =
        'Launch Fire Extinguisher';

}


if (extinguishBtn) {

    extinguishBtn.addEventListener('click', () => {

        if (!armed) {

            armed = true;

            extinguishBtn.classList.add('armed');

            extinguishBtn.querySelector('span').textContent =
                'Tap again to confirm';

            armTimer = setTimeout(
                resetExtinguishBtn,
                3000
            );

        } else {

            clearTimeout(armTimer);

            sendCommand('EXTINGUISH');

            addLog(
                'Fire extinguisher launched',
                'fa-fire-extinguisher'
            );

            extinguishBtn.classList.remove('armed');

            extinguishBtn.classList.add('fired');

            extinguishBtn.querySelector('span').textContent =
                'Extinguisher Launched';

            armed = false;

            setTimeout(() => {

                extinguishBtn.classList.remove('fired');

                extinguishBtn.querySelector('span').textContent =
                    'Launch Fire Extinguisher';

            }, 2500);

        }

    });

}
