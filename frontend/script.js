// --- Elementos del DOM de la pantalla del MONITOR ---
const webcamFeed = document.getElementById('webcam-feed');
const statusSpan = document.getElementById('status');
const gaugeBar = document.getElementById('gauge-bar');
const concentrationLevelSpan = document.getElementById('concentration-level');
const resultsHistoryContainer = document.getElementById('results-history');
const debugImage = document.getElementById('debug-feed');
const personCountSpan = document.getElementById('person-count');
const launchButton = document.getElementById('launch-button');
const videoControlsDiv = document.getElementById('video-controls');

// --- Estado Global ---
let participantWindow = null;
let videoPlayer;

let ingestSocket, resultsSocket, trackingInterval;
let attentionHistory = []; 

// --- Inicialización ---
document.addEventListener('DOMContentLoaded', () => {
    navigator.mediaDevices.getUserMedia({ video: true })
        .then(stream => { webcamFeed.srcObject = stream; })
        .catch(err => console.error("Error de cámara:", err));
});

function launchParticipantWindow() {
    participantWindow = window.open('participante.html', 'ParticipantScreen', 'width=1000,height=800');
    
    participantWindow.onload = () => {
        videoPlayer = participantWindow.document.getElementById('video-player');
        launchButton.style.display = 'none';
        videoControlsDiv.style.display = 'block';
        statusSpan.textContent = "Pantalla de participante lista.";
    };
}

function playVideo(videoFile) {
    if (!participantWindow || participantWindow.closed) {
        alert("Por favor, lanza la pantalla del participante primero.");
        return;
    }

    const currentSession = {
        videoFile: videoFile,
        sessionId: "session_" + Date.now() + "_" + Math.random().toString(36).substr(2, 9),
        sessionData: {}
    };
    attentionHistory.push(currentSession);

    videoPlayer.src = `videos/${videoFile}`;
    videoPlayer.play();
    
    const initialMessage = document.getElementById('initial-message');
    if (initialMessage) initialMessage.remove();
    
    connectWebSockets(currentSession);

    videoPlayer.onplay = () => startTracking(currentSession);
    videoPlayer.onpause = () => stopTracking();
    videoPlayer.onended = () => {
        stopTracking();
        renderAllHistoricalResults();
        
        // --- CAMBIO CLAVE Y DEFINITIVO ---
        // Aumentamos el tiempo de espera a 1.5 segundos (1500ms).
        // Esto da un margen mucho más seguro para que lleguen los últimos datos.
        setTimeout(mostrarGanadorDeAtencion, 1500); 
    };
}

// ... (El resto de las funciones connectWebSockets, startTracking, stopTracking, etc., no cambian) ...

function connectWebSockets(session) {
    if (ingestSocket) ingestSocket.close();
    ingestSocket = new WebSocket(`ws://localhost:8001/ws/ingest/${session.sessionId}/${session.videoFile}`);
    ingestSocket.onopen = () => { statusSpan.textContent = "Conectado..."; };
    ingestSocket.onerror = () => { statusSpan.textContent = "Error de Ingesta"; };

    if (resultsSocket) resultsSocket.close();
    resultsSocket = new WebSocket(`ws://localhost:8002/ws/results/${session.sessionId}`);
    resultsSocket.onmessage = (event) => {
        const data = JSON.parse(event.data);
        if (data.debug_frame) debugImage.src = 'data:image/jpeg;base64,' + data.debug_frame;
        personCountSpan.textContent = data.num_persons_detected ?? 0;
        saveAttentionData(session, data.results, data.timestamp);
    };
    resultsSocket.onclose = () => { statusSpan.textContent = "Desconectado"; personCountSpan.textContent = "0"; };
}

function startTracking(session) {
    statusSpan.textContent = "Rastreando...";
    if (trackingInterval) clearInterval(trackingInterval);
    trackingInterval = setInterval(() => {
        if (!participantWindow || participantWindow.closed) {
            stopTracking();
            return;
        }
        if (ingestSocket && ingestSocket.readyState === WebSocket.OPEN) {
            const canvas = document.createElement('canvas');
            canvas.width = webcamFeed.videoWidth;
            canvas.height = webcamFeed.videoHeight;
            const ctx = canvas.getContext('2d');
            ctx.drawImage(webcamFeed, 0, 0, canvas.width, canvas.height);
            const frame = canvas.toDataURL('image/jpeg', 0.8);
            ingestSocket.send(JSON.stringify({ frame, timestamp: videoPlayer.currentTime }));
        }
    }, 250);
}

function stopTracking() {
    if (trackingInterval) {
        clearInterval(trackingInterval);
        trackingInterval = null;
    }
    statusSpan.textContent = "Detenido";
}

function saveAttentionData(session, personResults, timestamp) {
    if (!personResults) return;

    if (personResults.length > 0) {
        const totalConcentration = personResults.reduce((sum, p) => sum + p.concentration, 0);
        const avgConcentration = totalConcentration / personResults.length;
        const percentage = (avgConcentration * 100).toFixed(0);
        gaugeBar.style.width = `${percentage}%`;
        concentrationLevelSpan.textContent = `${percentage}%`;
        if (percentage > 70) gaugeBar.style.backgroundColor = '#2ea043';
        else if (percentage > 30) gaugeBar.style.backgroundColor = '#f1e05a';
        else gaugeBar.style.backgroundColor = '#d73a49';
    } else {
        gaugeBar.style.width = '0%';
        concentrationLevelSpan.textContent = '0%';
    }

    personResults.forEach(person => {
        const id = person.person_id;
        if (!session.sessionData[id]) {
            session.sessionData[id] = [];
        }
        session.sessionData[id].push({ time: timestamp, level: person.concentration });
    });
}

function renderAllHistoricalResults() {
    resultsHistoryContainer.innerHTML = '';
    if (attentionHistory.length === 0) {
        resultsHistoryContainer.innerHTML += '<p>No hay resultados guardados.</p>';
        return;
    }

    const resultsByVideo = {};
    attentionHistory.forEach((session, index) => {
        const videoKey = session.videoFile;
        if (!resultsByVideo[videoKey]) {
            resultsByVideo[videoKey] = [];
        }
        resultsByVideo[videoKey].push({ ...session, sessionIndex: index + 1 });
    });

    for (const videoFile in resultsByVideo) {
        const videoGroupDiv = document.createElement('div');
        videoGroupDiv.className = 'video-result-group';
        videoGroupDiv.innerHTML = `<h3>Resultados para el Video: ${videoFile}</h3>`;
        resultsHistoryContainer.appendChild(videoGroupDiv);

        resultsByVideo[videoFile].forEach(session => {
            const sessionData = session.sessionData;
            if (Object.keys(sessionData).length === 0) return;

            const sessionDiv = document.createElement('div');
            sessionDiv.className = 'session-entry';
            sessionDiv.innerHTML = `<h4>Sesión de Visualización #${session.sessionIndex}</h4>`;
            videoGroupDiv.appendChild(sessionDiv);
            
            const sortedPersonIds = Object.keys(sessionData).sort((a, b) => parseInt(a) - parseInt(b));
            for (const personId of sortedPersonIds) {
                const personData = sessionData[personId];
                if (personData.length < 2) continue;

                const resultDiv = document.createElement('div');
                resultDiv.className = 'result-entry';
                const displayName = `Persona ${parseInt(personId) + 1}`;
                resultDiv.innerHTML = `<h5>${displayName}</h5><canvas></canvas><p></p>`;
                sessionDiv.appendChild(resultDiv);

                const canvas = resultDiv.querySelector('canvas');
                const summaryP = resultDiv.querySelector('p');
                const personColors = ['#3498db', '#2ecc71', '#e74c3c', '#f1c40f', '#9b59b6'];
                const color = personColors[personId % personColors.length];
                const labels = personData.map(d => d.time.toFixed(1));
                const dataPoints = personData.map(d => d.level);

                new Chart(canvas, {
                    type: 'line',
                    data: {
                        labels: labels,
                        datasets: [{
                            label: `Concentración ${displayName}`,
                            data: dataPoints,
                            borderColor: color,
                            backgroundColor: color.replace(')', ', 0.2)').replace('rgb', 'rgba'),
                            fill: true,
                            tension: 0.4
                        }]
                    },
                    options: {
                        scales: { y: { min: 0, max: 1.05 } },
                        plugins: { legend: { display: false } }
                    }
                });
                
                const avgAttention = dataPoints.reduce((a, b) => a + b, 0) / dataPoints.length;
                summaryP.textContent = `Atención promedio: ${(avgAttention * 100).toFixed(0)}%.`;
            }
        });
    }
}


// --- VERSIÓN DE DIAGNÓSTICO DE LA FUNCIÓN DEL GANADOR ---
function mostrarGanadorDeAtencion() {
    console.log("--- Iniciando análisis del ganador ---");

    if (attentionHistory.length === 0) {
        console.log("ERROR: No hay historial para analizar.");
        return;
    }
    const lastSession = attentionHistory[attentionHistory.length - 1];
    const sessionData = lastSession.sessionData;
    console.log("Análisis de la sesión:", lastSession);

    const personIds = Object.keys(sessionData);
    console.log(`Personas encontradas en la sesión: ${personIds.length} (IDs: ${personIds.join(', ')})`);
    
    // Filtramos para considerar solo a las personas que tienen suficientes datos
    const participantesValidos = personIds.filter(id => sessionData[id] && sessionData[id].length > 0);
    console.log(`Participantes con datos válidos: ${participantesValidos.length}`);

    if (participantesValidos.length < 2) {
        console.log("No hay suficientes participantes con datos para comparar. Saliendo.");
        return;
    }

    let ganador = { id: -1, promedio: -1 };

    participantesValidos.forEach(personId => {
        const personData = sessionData[personId];
        const sumaTotal = personData.reduce((sum, dataPoint) => sum + dataPoint.level, 0);
        const promedioActual = sumaTotal / personData.length;
        console.log(`- Persona ${parseInt(personId) + 1}: Promedio = ${promedioActual.toFixed(2)}`);

        if (promedioActual > ganador.promedio) {
            ganador.id = parseInt(personId);
            ganador.promedio = promedioActual;
            console.log(`   -> ¡Nuevo ganador temporal!`);
        }
    });

    console.log("Análisis finalizado. Ganador encontrado:", ganador);

    if (ganador.id !== -1) {
        const nombreGanador = `Persona ${ganador.id + 1}`;
        const porcentajeGanador = (ganador.promedio * 100).toFixed(0);
        const mensaje = `¡Análisis de la sesión completado!\n\nLa ${nombreGanador} fue la que más atención prestó, con un promedio del ${porcentajeGanador}%.`;
        
        console.log("Mostrando alerta:", mensaje);
        alert(mensaje);
    } else {
        console.log("No se pudo determinar un ganador.");
    }
}