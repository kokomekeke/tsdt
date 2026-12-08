"use strict";

// Palette for the tracks (one hue per loaded capture). Red is reserved for the reference.
const PALETTE = ["#4a9eff", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf", "#bcbd22", "#e377c2"];

const map = L.map("map", { preferCanvas: true }).setView([47.4979, 19.0402], 12);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: "&copy; OpenStreetMap contributors",
}).addTo(map);

const refIcon = L.divIcon({
  className: "ref-icon",
  html: "★", // ★
  iconSize: [28, 28],
  iconAnchor: [14, 14],
});

const state = {
  tracks: [],      // { rel, name, color, samples }
  layers: [],      // Leaflet layer groups, one per track
  refMarker: null,
  ref: null,       // { lat, lon }
  picking: false,
};

const $ = (id) => document.getElementById(id);
const statusEl = $("status");

function setStatus(msg, isError) {
  statusEl.textContent = msg || "";
  statusEl.classList.toggle("err", !!isError);
}

async function getJSON(url) {
  const res = await fetch(url);
  const data = await res.json();
  if (!res.ok || data.error) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

// --- folders & files ---------------------------------------------------------

async function loadFolders() {
  try {
    const folders = await getJSON("/api/folders");
    const sel = $("folder");
    sel.innerHTML = "";
    if (!folders.length) {
      sel.innerHTML = "<option>(nincs .bin mappa)</option>";
      $("files").textContent = "nincs találat";
      return;
    }
    for (const f of folders) {
      const opt = document.createElement("option");
      opt.value = f.dir;
      opt.textContent = `${f.dir}  (${f.files})`;
      sel.appendChild(opt);
    }
    await loadFiles(sel.value);
  } catch (e) {
    setStatus("mappák betöltése sikertelen: " + e.message, true);
  }
}

async function loadFiles(dir) {
  const box = $("files");
  box.textContent = "betöltés…";
  try {
    const files = await getJSON("/api/files?dir=" + encodeURIComponent(dir));
    box.innerHTML = "";
    if (!files.length) { box.textContent = "nincs .bin fájl"; return; }
    files.forEach((f, i) => {
      const label = document.createElement("label");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.value = f.rel;
      cb.checked = i === 0;
      const dot = document.createElement("span");
      dot.className = "swatch-dot";
      dot.style.background = PALETTE[i % PALETTE.length];
      const name = document.createElement("span");
      name.className = "fname";
      name.textContent = f.name;
      name.title = `${f.name} — ${(f.size / 1024).toFixed(1)} kB`;
      label.append(cb, dot, name);
      box.appendChild(label);
    });
  } catch (e) {
    box.textContent = "hiba: " + e.message;
  }
}

// --- loading tracks ----------------------------------------------------------

function checkedFiles() {
  return Array.from($("files").querySelectorAll("input:checked")).map((cb) => cb.value);
}

async function load() {
  const rels = checkedFiles();
  if (!rels.length) { setStatus("válassz legalább egy fájlt", true); return; }
  setStatus("betöltés…");
  const tracks = [];
  for (let i = 0; i < rels.length; i++) {
    try {
      const data = await getJSON("/api/track?file=" + encodeURIComponent(rels[i]));
      tracks.push({
        rel: rels[i],
        name: rels[i].split("/").pop(),
        color: PALETTE[i % PALETTE.length],
        samples: data.samples,
      });
    } catch (e) {
      setStatus(`${rels[i]}: ${e.message}`, true);
    }
  }
  state.tracks = tracks;

  // If no reference is set yet, default it to the first point of the first track.
  if (!state.ref) {
    const first = tracks.find((t) => t.samples.length);
    if (first) setRef(first.samples[0].lat, first.samples[0].lon, false);
  }

  redraw();
  const total = tracks.reduce((n, t) => n + t.samples.length, 0);
  setStatus(`${tracks.length} fájl, ${total} pont`);
}

// --- drawing -----------------------------------------------------------------

function ageColor(hex, frac) {
  // frac in [0,1]; 0 = oldest (faint), 1 = newest (solid).
  const opacity = 0.18 + 0.82 * frac;
  return opacity;
}

function haversine(aLat, aLon, bLat, bLon) {
  const R = 6371000, rad = Math.PI / 180;
  const dLat = (bLat - aLat) * rad, dLon = (bLon - aLon) * rad;
  const s = Math.sin(dLat / 2) ** 2
    + Math.cos(aLat * rad) * Math.cos(bLat * rad) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(s)));
}

function popupHtml(track, s) {
  const rows = [];
  rows.push(`<b>${track.name}</b>`);
  rows.push(`#${s.seq}${s.t ? " · " + s.t.replace("T", " ") : (s.time ? " · " + s.time : "")}`);
  rows.push(`${s.lat.toFixed(6)}, ${s.lon.toFixed(6)}`);
  if (state.ref) rows.push(`táv: ${haversine(s.lat, s.lon, state.ref.lat, state.ref.lon).toFixed(1)} m`);
  const extra = [];
  if (s.fix != null) extra.push("fix " + s.fix);
  if (s.sats != null) extra.push(s.sats + " műhold");
  if (s.pdop != null) extra.push("PDOP " + s.pdop);
  if (extra.length) rows.push(extra.join(" · "));
  if (s.alt != null) rows.push(s.alt + " m");
  return rows.join("<br>");
}

function redraw() {
  state.layers.forEach((l) => map.removeLayer(l));
  state.layers = [];
  const allPoints = [];

  for (const track of state.tracks) {
    const group = L.layerGroup();
    const n = track.samples.length;
    const latlngs = [];
    track.samples.forEach((s, i) => {
      const frac = n > 1 ? i / (n - 1) : 1;
      const newest = i === n - 1;
      const marker = L.circleMarker([s.lat, s.lon], {
        radius: newest ? 6 : 4,
        color: track.color,
        weight: newest ? 2 : 1,
        opacity: ageColor(track.color, frac),
        fillColor: track.color,
        fillOpacity: ageColor(track.color, frac),
      });
      marker.bindPopup(() => popupHtml(track, s));
      marker.addTo(group);
      latlngs.push([s.lat, s.lon]);
      allPoints.push([s.lat, s.lon]);
    });
    if (latlngs.length > 1) {
      L.polyline(latlngs, { color: track.color, weight: 1, opacity: 0.35 }).addTo(group);
    }
    group.addTo(map);
    state.layers.push(group);
  }

  drawRef();
  if (state.ref) allPoints.push([state.ref.lat, state.ref.lon]);
  if (allPoints.length) map.fitBounds(L.latLngBounds(allPoints).pad(0.15));
  renderSummary();
}

function drawRef() {
  if (state.refMarker) { map.removeLayer(state.refMarker); state.refMarker = null; }
  if (!state.ref) return;
  state.refMarker = L.marker([state.ref.lat, state.ref.lon], {
    icon: refIcon, zIndexOffset: 1000, title: "referenciapont",
  }).bindPopup(`<b>Referenciapont</b><br>${state.ref.lat.toFixed(6)}, ${state.ref.lon.toFixed(6)}`);
  state.refMarker.addTo(map);
}

function renderSummary() {
  const box = $("summary");
  box.innerHTML = "";
  for (const track of state.tracks) {
    const card = document.createElement("div");
    card.className = "card";
    card.style.borderLeftColor = track.color;
    const n = track.samples.length;
    let dist = "";
    if (state.ref && n) {
      const ds = track.samples.map((s) => haversine(s.lat, s.lon, state.ref.lat, state.ref.lon));
      const avg = ds.reduce((a, b) => a + b, 0) / ds.length;
      dist = `táv min ${Math.min(...ds).toFixed(1)} · max ${Math.max(...ds).toFixed(1)} · átlag ${avg.toFixed(1)} m`;
    }
    const times = track.samples.filter((s) => s.t);
    const span = times.length
      ? `${times[0].t.replace("T", " ")} → ${times[times.length - 1].t.replace("T", " ")}`
      : "nincs időbélyeg";
    card.innerHTML = `<h3>${track.name}</h3><div>${n} pont<br>${span}${dist ? "<br>" + dist : ""}</div>`;
    box.appendChild(card);
  }
}

// --- reference handling ------------------------------------------------------

function setRef(lat, lon, redrawMap = true) {
  state.ref = { lat, lon };
  $("ref-lat").value = lat.toFixed(6);
  $("ref-lon").value = lon.toFixed(6);
  if (redrawMap) redraw();
}

function readRefInputs() {
  const lat = parseFloat($("ref-lat").value);
  const lon = parseFloat($("ref-lon").value);
  if (Number.isFinite(lat) && Number.isFinite(lon)) setRef(lat, lon);
}

// --- wiring ------------------------------------------------------------------

$("folder").addEventListener("change", (e) => loadFiles(e.target.value));
$("load").addEventListener("click", load);
$("clear").addEventListener("click", () => {
  state.tracks = [];
  redraw();
  setStatus("");
});

$("ref-lat").addEventListener("change", readRefInputs);
$("ref-lon").addEventListener("change", readRefInputs);
$("ref-clear").addEventListener("click", () => {
  state.ref = null;
  $("ref-lat").value = "";
  $("ref-lon").value = "";
  redraw();
});
$("ref-first").addEventListener("click", () => {
  const t = state.tracks.find((x) => x.samples.length);
  if (t) setRef(t.samples[0].lat, t.samples[0].lon);
  else setStatus("tölts be előbb egy fájlt", true);
});
$("ref-pick").addEventListener("click", (e) => {
  state.picking = !state.picking;
  e.target.classList.toggle("active", state.picking);
  setStatus(state.picking ? "kattints a térképre a referenciapont kijelöléséhez" : "");
});
map.on("click", (e) => {
  if (!state.picking) return;
  setRef(e.latlng.lat, e.latlng.lng);
  state.picking = false;
  $("ref-pick").classList.remove("active");
  setStatus("");
});

loadFolders();
