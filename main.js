const API = 'http://127.0.0.1:8000/v1/estimate';
document.getElementById('year').textContent = new Date().getFullYear();

// Map
const map = L.map('map', { zoomControl: true }).setView([13.0827, 80.2707], 11);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom: 19, attribution: '&copy; OpenStreetMap'
}).addTo(map);

const heatLayer = L.layerGroup().addTo(map);
const momentumLayer = L.layerGroup().addTo(map);
const confidenceLayer = L.layerGroup().addTo(map);

function confBadge(conf) {
  if (conf >= 0.7) return '<span class="badge green">High</span>';
  if (conf >= 0.45) return '<span class="badge yellow">Medium</span>';
  return '<span class="badge red">Low</span>';
}

function renderResults(data) {
  const el = document.getElementById('results');
  el.innerHTML = `
    <div class="row"><div>Fair Value</div><div class="value">₹ ${data.fair_pps.toLocaleString('en-IN')}/sqft</div></div>
    <div class="row"><div>Range</div><div class="range">₹ ${data.range[0].toLocaleString('en-IN')} – ₹ ${data.range[1].toLocaleString('en-IN')}</div></div>
    <div class="row"><div>Confidence</div><div>${confBadge(data.confidence)}</div></div>
    <div class="row"><div>Hedonic Score</div><div>${(data.hedonic.score*100).toFixed(0)} / 100</div></div>
    <div class="row"><div>Momentum</div><div>${data.momentum.score.toFixed(0)} / 100</div></div>
    <details>
      <summary>Hedonic Breakdown</summary>
      <ul>
        ${data.hedonic.breakdown.map(f => `<li>${f.name}: ${(f.score*100).toFixed(0)} · w ${f.weight}</li>`).join('')}
      </ul>
    </details>
    <details>
      <summary>Debug</summary>
      <pre>${JSON.stringify(data.debug, null, 2)}</pre>
    </details>
  `;

  // Map layers demo: draw three circles
  heatLayer.clearLayers(); momentumLayer.clearLayers(); confidenceLayer.clearLayers();
  const center = map.getCenter();
  const price = data.fair_pps;
  const momentum = data.momentum.score;
  const conf = data.confidence;

  // Heat (radius scales with price)
  L.circle(center, { radius: 300 + (price/10), color: '#22d3ee', weight: 1, fillOpacity: 0.25 }).addTo(heatLayer);
  // Momentum (thicker ring with higher momentum)
  L.circle(center, { radius: 250, color: '#a78bfa', weight: 2 + (momentum/33), fill: false }).addTo(momentumLayer);
  // Confidence (border thickness)
  L.circle(center, { radius: 200, color: '#34d399', weight: 1 + (conf*4), fill: false, dashArray: '4 4' }).addTo(confidenceLayer);
}

document.getElementById('btnEstimate').addEventListener('click', async () => {
  const pincode = document.getElementById('pincode').value.trim();
  const landType = document.getElementById('landType').value;
  const plotSize = parseFloat(document.getElementById('plotSize').value || '0');

  const body = { pincode, land_type: landType, plot_size_sqft: plotSize || null };
  const resp = await fetch(API, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!resp.ok) {
    alert('API error'); return;
  }
  const data = await resp.json();
  renderResults(data);
});

// toggles
document.getElementById('toggleHeat').addEventListener('change', e => {
  if (e.target.checked) heatLayer.addTo(map); else map.removeLayer(heatLayer);
});
document.getElementById('toggleMomentum').addEventListener('change', e => {
  if (e.target.checked) momentumLayer.addTo(map); else map.removeLayer(momentumLayer);
});
document.getElementById('toggleConfidence').addEventListener('change', e => {
  if (e.target.checked) confidenceLayer.addTo(map); else map.removeLayer(confidenceLayer);
});
