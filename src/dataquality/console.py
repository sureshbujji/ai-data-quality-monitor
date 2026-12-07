"""Light-theme admin console page (white background, clean)."""

from __future__ import annotations

CONSOLE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Data Quality Monitor — Admin Console</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, "Segoe UI", Roboto, sans-serif;
         background: #ffffff; color: #1a1a1a; }
  header { background: #0f4c81; color: #fff; padding: 18px 28px; }
  header h1 { margin: 0; font-size: 22px; }
  header p { margin: 4px 0 0; opacity: .85; font-size: 14px; }
  main { max-width: 1080px; margin: 0 auto; padding: 24px 28px 48px; }
  h2 { font-size: 17px; border-bottom: 2px solid #e5e7eb; padding-bottom: 6px;
       margin-top: 32px; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #e5e7eb; }
  th { background: #f3f4f6; font-weight: 600; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 999px;
           font-size: 12px; font-weight: 600; }
  .pass { background: #dcfce7; color: #166534; }
  .warning { background: #fef3c7; color: #92400e; }
  .fail { background: #fee2e2; color: #991b1b; }
  .open { background: #fee2e2; color: #991b1b; }
  .acknowledged { background: #fef3c7; color: #92400e; }
  .resolved { background: #dcfce7; color: #166534; }
  .cards { display: flex; gap: 16px; flex-wrap: wrap; }
  .card { border: 1px solid #e5e7eb; border-radius: 10px; padding: 14px 18px;
          min-width: 150px; background: #f9fafb; }
  .card .num { font-size: 26px; font-weight: 700; }
  .card .label { font-size: 13px; color: #6b7280; }
  .muted { color: #6b7280; font-size: 13px; }
  pre { background: #f3f4f6; padding: 12px; border-radius: 8px;
        overflow-x: auto; font-size: 13px; }
</style>
</head>
<body>
<header>
  <h1>Data Quality Monitor</h1>
  <p>Continuous data-quality observability — profiling, rule checks,
     anomaly detection, scoring, incidents, and alerts.</p>
</header>
<main>
  <h2>Overview</h2>
  <div class="cards" id="stats-cards"></div>

  <h2>Latest scores</h2>
  <table id="scores-table">
    <thead><tr><th>Dataset</th><th>Score</th><th>Run</th><th>Status</th></tr></thead>
    <tbody></tbody>
  </table>

  <h2>Open incidents</h2>
  <table id="incidents-table">
    <thead><tr><th>ID</th><th>Dataset</th><th>Title</th><th>Status</th></tr></thead>
    <tbody></tbody>
  </table>

  <h2>Recent alerts</h2>
  <table id="alerts-table">
    <thead><tr><th>Dataset</th><th>Channel</th><th>Severity</th><th>Message</th></tr></thead>
    <tbody></tbody>
  </table>

  <h2>Recent audit entries</h2>
  <pre id="audit-log">Loading…</pre>

  <p class="muted">API: <code>/api/datasets</code> · <code>/api/scores</code> ·
  <code>/api/incidents</code> · <code>/api/alerts</code> · <code>/api/audit</code> ·
  <code>/api/stats</code> · POST <code>/api/datasets/&lt;name&gt;/scan</code></p>
</main>
<script>
async function load(path) {
  const r = await fetch(path);
  return r.json();
}
function badge(text, cls) {
  return '<span class="badge ' + cls + '">' + text + '</span>';
}
(async () => {
  const stats = await load('/api/stats');
  document.getElementById('stats-cards').innerHTML =
    '<div class="card"><div class="num">' + stats.datasets + '</div><div class="label">datasets</div></div>' +
    '<div class="card"><div class="num">' + stats.rules + '</div><div class="label">rules</div></div>' +
    '<div class="card"><div class="num">' + stats.runs + '</div><div class="label">runs</div></div>' +
    '<div class="card"><div class="num">' + stats.incidents_open + '</div><div class="label">open incidents</div></div>' +
    '<div class="card"><div class="num">' + stats.alerts + '</div><div class="label">alerts fired</div></div>';
  const scores = await load('/api/scores');
  document.querySelector('#scores-table tbody').innerHTML = scores.map(s =>
    '<tr><td>' + s.dataset + '</td><td>' + s.score.toFixed(1) + '</td><td>' +
    s.run_id + '</td><td>' + badge(s.status, s.status) + '</td></tr>').join('') ||
    '<tr><td colspan="4" class="muted">No runs yet.</td></tr>';
  const incidents = await load('/api/incidents');
  document.querySelector('#incidents-table tbody').innerHTML = incidents.map(i =>
    '<tr><td>' + i.id + '</td><td>' + i.dataset + '</td><td>' + i.title +
    '</td><td>' + badge(i.status, i.status) + '</td></tr>').join('') ||
    '<tr><td colspan="4" class="muted">No incidents.</td></tr>';
  const alerts = await load('/api/alerts');
  document.querySelector('#alerts-table tbody').innerHTML = alerts.slice(-10).map(a =>
    '<tr><td>' + a.dataset + '</td><td>' + a.channel + '</td><td>' + a.severity +
    '</td><td>' + a.message + '</td></tr>').join('') ||
    '<tr><td colspan="4" class="muted">No alerts.</td></tr>';
  const audit = await load('/api/audit');
  document.getElementById('audit-log').textContent =
    audit.slice(-15).map(e => new Date(e.ts * 1000).toISOString() + '  ' +
      e.action + '  (' + e.actor + ')').join('\\n') || 'No audit entries.';
})();
</script>
</body>
</html>
"""


def render_console() -> str:
    return CONSOLE_HTML
