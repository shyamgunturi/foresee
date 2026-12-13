// Foresee 2090: one job, many futures, in 3D.
// The live company sits on the left (top on phones). Each rehearsed future is a real copy of its database,
// drawn as a constellation of customers. As a future's SQL runs, its customers change state; where data is
// lost the timeline turns red and shatters. Only a future that loses nothing can be made real.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { createEngine, JOBS, SCHEMA, splitSQL, verdict, gbp, plural } from './engine.js';

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const COL = { ok: new THREE.Color(0xd8c9bd), bad: new THREE.Color(0xff4a1c), ice: new THREE.Color(0xa5e6ff), arch: new THREE.Color(0x4a3e3a), line: new THREE.Color(0x9c857a) };
const STEP = reduce ? 0 : 0.75, STAGGER = reduce ? 0 : 0.28;

/* ---------- data ---------- */
const SQL = await window.initSqlJs();
const E = createEngine(SQL);
const people = E.people, N = people.length, maxPaid = Math.max(...people.map((p) => p.paid));

/* ---------- scene ---------- */
const canvas = $('scene');
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.1;
const scene = new THREE.Scene(); scene.background = new THREE.Color(0x07050a);
const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 500);
camera.position.set(0, 2, 30);
const controls = new OrbitControls(camera, canvas);
Object.assign(controls, { enableDamping: true, dampingFactor: 0.08, minDistance: 1.6, maxDistance: 90, screenSpacePanning: true, zoomSpeed: 1.1, rotateSpeed: 0.7 });
controls.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN };
const composer = new EffectComposer(renderer); composer.addPass(new RenderPass(scene, camera));
const bloom = new UnrealBloomPass(new THREE.Vector2(512, 512), 0.6, 0.4, 0.22); composer.addPass(bloom); composer.addPass(new OutputPass());

const dotTex = (() => { const c = document.createElement('canvas'); c.width = c.height = 64; const g = c.getContext('2d');
  const r = g.createRadialGradient(32, 32, 0, 32, 32, 32); r.addColorStop(0, '#fff'); r.addColorStop(0.35, 'rgba(255,255,255,.55)'); r.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = r; g.fillRect(0, 0, 64, 64); return new THREE.CanvasTexture(c); })();
{ // a deep, quiet starfield
  const n = 2600, p = new Float32Array(n * 3); for (let i = 0; i < n; i++) { const u = Math.random() * 2 - 1, a = Math.random() * 6.283, r = 160 + Math.random() * 120, s = Math.sqrt(1 - u * u);
    p.set([r * s * Math.cos(a), r * u, r * s * Math.sin(a)], i * 3); }
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(p, 3));
  scene.add(new THREE.Points(g, new THREE.PointsMaterial({ size: 1.1, map: dotTex, transparent: true, depthWrite: false, color: 0x8c8aa6, opacity: 0.7 })));
}

/* ---------- a world: one copy of the company, one point per customer ---------- */
const fib = (i, n) => { const y = 1 - (2 * (i + 0.5)) / n, r = Math.sqrt(1 - y * y), a = i * 2.39996; return new THREE.Vector3(Math.cos(a) * r, y, Math.sin(a) * r); };
const DIRS = people.map((_, i) => fib(i, N));
const ptGeo = new THREE.IcosahedronGeometry(1, 1);
class World {
  constructor(radius, now = false) {
    this.group = new THREE.Group(); this.radius = radius;
    this.mesh = new THREE.InstancedMesh(ptGeo, new THREE.MeshBasicMaterial({ toneMapped: false, transparent: true }), N);
    this.mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage); this.group.add(this.mesh);
    this.shell = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(radius * 1.25, 1)), new THREE.LineBasicMaterial({ color: now ? 0xfff4ee : 0x6b5a52, transparent: true, opacity: now ? 0.28 : 0.18 }));
    this.group.add(this.shell);
    this.glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: dotTex, color: now ? 0xfff0e4 : 0xa5e6ff, transparent: true, opacity: now ? 0.35 : 0, depthWrite: false, blending: THREE.AdditiveBlending }));
    this.glow.scale.setScalar(radius * 5.5); this.group.add(this.glow);
    this.pick = new THREE.Mesh(new THREE.SphereGeometry(radius * 1.5, 12, 8), new THREE.MeshBasicMaterial({ visible: false })); this.group.add(this.pick);
    this.pt = people.map((p) => ({ size: 0.045 + 0.085 * Math.sqrt(p.paid / maxPaid) + (p.due ? 0.012 : 0), state: 'ok', lost: false, t: -1, col: COL.ok.clone() }));
    this.fade = 1; this.update(0);
  }
  /** states: Map id -> status of customers still present; lost: Set of emails whose protected data is gone */
  set(states, lost, t) {
    people.forEach((p, i) => { const q = this.pt[i], present = states.has(p.id), st = !present ? 'gone' : states.get(p.id) === 'archived' ? 'arch' : 'ok';
      const isLost = lost.has(p.email);
      if (st !== q.state || isLost !== q.lost) { q.t = t; q.from = q.col.clone(); }
      q.state = st; q.lost = isLost; });
  }
  update(t) {
    const m = new THREE.Matrix4(), v = new THREE.Vector3(), s = new THREE.Vector3(), quat = new THREE.Quaternion();
    this.pt.forEach((q, i) => {
      const age = q.t < 0 ? 9 : t - q.t, k = Math.min(1, age / 0.9);
      const target = q.lost ? COL.bad : q.state === 'gone' ? COL.ice : q.state === 'arch' ? COL.arch : COL.ok;
      q.col.copy(q.from || target).lerp(target, k);
      let scale = q.size, out = 1;
      if (q.state === 'gone') { const g = Math.min(1, Math.max(0, (age - 0.5) / 1.6)); out = 1 + g * (q.lost ? 0.55 : 0.9); scale *= q.lost ? 1 - g * 0.35 : 1 - g * 0.92; }
      v.copy(DIRS[i]).multiplyScalar(this.radius * out);
      if (q.state === 'gone') v.y -= Math.min(1.6, Math.max(0, age - 0.5)) ** 2 * (q.lost ? 0.18 : 0.05);
      m.compose(v, quat, s.setScalar(scale * this.radius * (q.lost && q.state !== 'gone' ? 1.2 : 1)));
      this.mesh.setMatrixAt(i, m); this.mesh.setColorAt(i, q.col);
    });
    this.mesh.instanceMatrix.needsUpdate = true; this.mesh.instanceColor.needsUpdate = true;
    this.mesh.material.opacity = this.fade; this.shell.material.opacity = (this.shell.material.userData.base ??= this.shell.material.opacity) * this.fade;
  }
}

/* ---------- a timeline from now to a future ---------- */
const tubeMat = () => new THREE.ShaderMaterial({
  transparent: true, depthWrite: false, toneMapped: false,
  uniforms: { uReveal: { value: 0 }, uBreak: { value: 2 }, uBase: { value: COL.line.clone() }, uBad: { value: COL.bad.clone() }, uOp: { value: 1 }, uTime: { value: 0 }, uGlow: { value: 0 } },
  vertexShader: 'varying float vU; void main(){ vU = uv.x; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.); }',
  fragmentShader: `uniform float uReveal,uBreak,uOp,uTime,uGlow; uniform vec3 uBase,uBad; varying float vU;
    void main(){ if (vU > uReveal) discard; vec3 c = vU > uBreak ? uBad : uBase;
      float pulse = smoothstep(.06,0.,abs(fract(vU*1.5 - uTime*.35) - .5)) * .5;
      float head = smoothstep(.05,0., uReveal - vU) * (uReveal < .999 ? 1.4 : 0.);
      gl_FragColor = vec4(c * (1. + pulse + head + uGlow), uOp * (vU > uBreak ? .95 : .8)); }`,
});
const shardGeo = new THREE.TetrahedronGeometry(1, 0);

/* ---------- layout ---------- */
let portrait = false;
function layout(n) {
  portrait = innerWidth < 821 || innerWidth < innerHeight;
  document.body.classList.toggle('portrait', portrait);
  const now = portrait ? new THREE.Vector3(0, 4.9, 0) : new THREE.Vector3(-10, 0, 0);
  const at = [];
  for (let i = 0; i < n; i++) {
    if (portrait) { const cols = n > 4 ? 3 : 2, col = i % cols, row = Math.floor(i / cols); at.push(new THREE.Vector3((col - (cols - 1) / 2) * (cols === 3 ? 2.7 : 3.2), 1.0 - row * 3.0, 0)); }
    else { const span = Math.min(2.85 * (n - 1), 20), y = n > 1 ? span / 2 - (i * span) / (n - 1) : 0, c = i - (n - 1) / 2; at.push(new THREE.Vector3(7 + Math.abs(c) * 0.25, y, -c * c * 0.12)); }
  }
  return { now, at, r: portrait ? 0.95 : 1.0 };
}

/* ---------- state ---------- */
let job = JOBS[0], ownSQL = null, runs = [], futures = [], sel = -1, T0 = 0, applied = null, L = layout(1);
const present = new World(2.0, true); scene.add(present.group);
present.set(E.liveStates(), new Set(), 0);
const labels = $('labels');
const nowLabel = Object.assign(document.createElement('div'), { className: 'flabel now', innerHTML: '<b>NOW</b><span>Harbour Bikes, live</span>' }); labels.append(nowLabel);

function clearFutures() {
  futures.forEach((f) => { scene.remove(f.world.group, f.tube, f.beads, f.shards); f.tube.geometry.dispose(); f.label.remove(); });
  futures = []; runs = []; sel = -1;
}
function rehearse() {
  clearFutures(); applied = null; $('after').hidden = true;
  const plans = job.plans.map(([l, s]) => [l, s]); if (ownSQL) plans.push(['Your plan', ownSQL, true]);
  runs = E.rehearse(plans, job.goal);
  L = layout(runs.length); present.group.position.copy(L.now); present.group.scale.setScalar(portrait ? 0.7 : 1); present.fade = 1;
  present.set(E.liveStates(), new Set(), clock.elapsedTime);
  const maxSteps = Math.max(3, ...runs.map((r) => r.steps.length));
  runs.forEach((r, i) => {
    const end = L.at[i], a = L.now.clone(), d = end.clone().sub(a);
    const c1 = portrait ? a.clone().add(new THREE.Vector3(0, -2.2, 0)) : a.clone().add(new THREE.Vector3(d.x * 0.45, 0, 0));
    const c2 = portrait ? end.clone().add(new THREE.Vector3(0, 1.6, 0)) : end.clone().add(new THREE.Vector3(-d.x * 0.45, 0, 0));
    const curve = new THREE.CubicBezierCurve3(a.clone().add(d.clone().normalize().multiplyScalar(portrait ? 1.6 : 2.3)), c1, c2, end.clone().sub(d.clone().normalize().multiplyScalar(L.r * 1.3)));
    const tube = new THREE.Mesh(new THREE.TubeGeometry(curve, 160, portrait ? 0.045 : 0.035, 6, false), tubeMat()); scene.add(tube);
    const world = new World(L.r); world.group.position.copy(end); world.set(E.liveStates(), new Set(), -9); scene.add(world.group);
    const tAt = (j) => 0.12 + (0.8 * (j + 0.5)) / maxSteps;
    const beads = new THREE.Group(); r.steps.forEach((s, j) => { const b = new THREE.Mesh(new THREE.SphereGeometry(j === r.break ? 0.16 : 0.09, 14, 10), new THREE.MeshBasicMaterial({ color: j === r.break ? COL.bad : COL.line, toneMapped: false }));
      b.position.copy(curve.getPointAt(tAt(j))); b.visible = false; beads.add(b); }); scene.add(beads);
    const shards = new THREE.InstancedMesh(shardGeo, new THREE.MeshBasicMaterial({ color: COL.bad, toneMapped: false, transparent: true }), 26); shards.visible = false; scene.add(shards);
    const label = Object.assign(document.createElement('div'), { className: 'flabel na' }); label.dataset.i = i; labels.append(label);
    const seed = [...Array(26)].map(() => ({ v: new THREE.Vector3(Math.random() * 2 - 1, Math.random() * 2 - 1, Math.random() * 2 - 1).normalize().multiplyScalar(0.4 + Math.random() * 1.6), s: 0.03 + Math.random() * 0.07, w: Math.random() * 6 }));
    futures.push({ run: r, curve, tube, world, beads, shards, seed, label, tAt, start: clock.elapsedTime + 0.35 + i * STAGGER, shown: -1, broke: -1, done: false });
  });
  fit(true); renderUI();
}

/* ---------- camera moves ---------- */
let fly = null;
controls.addEventListener('start', () => { fly = null; hint(false); });
function flyTo(target, pos, dur = 1.1) { if (reduce) { controls.target.copy(target); camera.position.copy(pos); return; }
  fly = { t0: clock.elapsedTime, dur, ft: controls.target.clone(), fp: camera.position.clone(), tt: target, tp: pos }; }
function free() { // the part of the screen not covered by the header and the panel
  const w = innerWidth, h = innerHeight, side = portrait ? 0 : Math.min(424, w * 0.4);
  const top = portrait || document.body.classList.contains('focus') ? document.querySelector('.top').getBoundingClientRect().bottom + 6 : 0;
  const bottom = portrait ? parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--sheet-px')) || h * 0.3 : 0;
  return { w, h, side, top, bottom, fw: (w - side) / w, fh: Math.max(0.2, (h - top - bottom) / h) };
}
function fit(instant) {
  const box = new THREE.Box3().setFromPoints([L.now, ...L.at]); box.expandByScalar(portrait ? 1.8 : 2.2);
  const c = box.getCenter(new THREE.Vector3()), s = box.getSize(new THREE.Vector3()), f = THREE.MathUtils.degToRad(camera.fov / 2);
  const A = free(), d = Math.max(s.y / 2 / (Math.tan(f) * A.fh), s.x / 2 / (Math.tan(f) * camera.aspect * A.fw)) * 1.04 + s.z / 2;
  const pos = c.clone().add(portrait ? new THREE.Vector3(0, 0, d) : new THREE.Vector3(d * 0.18, d * 0.1, d));
  if (instant) { controls.target.copy(c); camera.position.copy(pos); } else flyTo(c, pos);
}
function focus(i) {
  const p = futures[i].world.group.position, A = free(), f = THREE.MathUtils.degToRad(camera.fov / 2);
  const d = Math.max((L.r * 3.4) / 2 / (Math.tan(f) * A.fh), (L.r * 3.4) / 2 / (Math.tan(f) * camera.aspect * A.fw));
  flyTo(p.clone(), p.clone().add((portrait ? new THREE.Vector3(0, 0.12, 1) : new THREE.Vector3(0.5, 0.2, 1)).setLength(d)));
}

/* ---------- interaction ---------- */
const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(); let down = null;
canvas.addEventListener('pointerdown', (e) => (down = [e.clientX, e.clientY]));
canvas.addEventListener('pointerup', (e) => {
  if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 6) return; down = null;
  const r = canvas.getBoundingClientRect(); ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(ndc, camera);
  const hit = ray.intersectObjects(futures.map((f) => f.world.pick))[0];
  if (hit) select(futures.findIndex((f) => f.world.pick === hit.object));
});
labels.addEventListener('click', (e) => { const l = e.target.closest('[data-i]'); if (l) select(+l.dataset.i); });
document.querySelector('.zoombar').addEventListener('click', (e) => {
  const b = e.target.closest('[data-zoom]'); if (!b) return; hint(false);
  if (b.dataset.zoom === 'fit') { select(-1); fit(); return; }
  const f = b.dataset.zoom === 'in' ? 0.68 : 1.45, off = camera.position.clone().sub(controls.target);
  const len = THREE.MathUtils.clamp(off.length() * f, controls.minDistance, controls.maxDistance);
  flyTo(controls.target.clone(), controls.target.clone().add(off.setLength(len)), 0.45);
});
function hint(on) { $('hint').classList.toggle('gone', !on); }
setTimeout(() => hint(false), 9000);

/* ---------- UI ---------- */
const finished = (f) => f.done;
// phone labels have to fit side by side
const short = (f) => { if (!f.done) return '…'; const r = f.run, [t, c] = verdict(r, E.good(r));
  if (r.m.money) return '−£' + (r.m.money >= 1000 ? (r.m.money / 1000).toFixed(r.m.money >= 10000 ? 0 : 1) + 'k' : Math.round(r.m.money));
  if (c === 'bad') return r.m.due ? '−' + r.m.due + ' booked' : 'Broken';
  return c === 'ok' ? 'Safe ✓' : t === 'Job not done' ? 'Not done' : 'No change'; };
function renderUI() {
  $('jobs').innerHTML = JOBS.map((j, i) => `<button data-j="${i}" aria-pressed="${j === job}">${esc(j.name)}</button>`).join('') +
    `<button class="own" data-own>${ownSQL ? 'Edit your future' : '+ Write your own future'}</button>`;
  const fin = futures.filter(finished), bad = fin.filter((f) => f.run.m.bad).length;
  $('verdict').innerHTML = fin.length < futures.length ? `Rehearsing ${plural(futures.length, 'future')}…` :
    bad ? `<span class="bad">${bad} of ${futures.length}</span> futures lose real customer data` : `<span class="ok">None</span> of the ${plural(futures.length, 'future')} lost customer data`;
  $('lede').innerHTML = `<b>The job:</b> “${esc(job.task)}” Each line is one way an agent could do it, rehearsed in its own copy of the company.`;
  $('futures').innerHTML = futures.map((f, i) => { const [t, c] = f.done ? verdict(f.run, E.good(f.run)) : [f.shown >= 0 ? `Step ${Math.min(f.shown + 1, f.run.steps.length)} of ${f.run.steps.length}` : 'Waiting', 'na'];
    return `<li><button class="${c}${f.run.own ? ' own' : ''}" data-i="${i}"><span class="n">${String(i + 1).padStart(2, '0')}</span><span class="l">${esc(f.run.label)}</span><span class="r">${esc(t)}</span></button></li>`; }).join('');
  futures.forEach((f, i) => { const [t, c] = f.done ? verdict(f.run, E.good(f.run)) : ['…', 'na'];
    f.label.className = `flabel ${c}${i === sel ? ' sel' : ''}`; f.label.innerHTML = portrait ? `<span>${i + 1} · ${esc(short(f))}</span>` : `<b>FUTURE ${i + 1}</b><span>${esc(t)}</span>`; });
  detail();
}
function detail() {
  const f = futures[sel]; $('list-view').hidden = !!f; $('detail-view').hidden = !f; $('sheet').classList.toggle('open', !!f); document.body.classList.toggle('focus', !!f); sheetChanged();
  if (!f) return;
  const r = f.run, m = r.m, [t, c] = f.done ? verdict(r, E.good(r)) : ['Rehearsing…', 'na'];
  $('d-title').textContent = `Future ${sel + 1}: ${r.label}`;
  $('d-loss').className = 'loss ' + c; $('d-loss').textContent = t;
  $('d-sum').textContent = !f.done ? 'Watch the timeline: this copy of the company changes as each step runs.' : m.bad
    ? `${plural(m.n, 'payment record')} and ${plural(m.due, 'upcoming booking')} deleted, changed or cut off from their owner. ${plural(m.who.length, 'real customer')} affected.`
    : 'Every real payment and upcoming booking is intact.' + (r.done === false ? ' But the job was not finished.' : r.done ? ' And the job is done.' : '');
  $('d-who').innerHTML = f.done && m.who.length ? `<h3>Who gets hurt</h3><table><thead><tr><th>Customer</th><th class="n">Payments</th><th class="n">Bookings</th></tr></thead><tbody>${
    m.who.slice(0, 8).map((w) => `<tr><td>${esc(w.name)}</td><td class="n">${gbp(w.money)}</td><td class="n">${w.due}</td></tr>`).join('')}</tbody></table>${m.who.length > 8 ? `<p class="honest">and ${m.who.length - 8} more</p>` : ''}` : '';
  $('d-steps').innerHTML = r.steps.map((s, j) => `<li class="${f.done && j === r.break ? 'hit' : ''}"><pre>${esc(s.sql)}</pre><span class="res">${
    s.err ? 'Error: ' + esc(s.err) : s.rows ? plural(s.rows.length, 'row') + ' read' : plural(s.changed, 'row') + ' changed, linked records included'}</span></li>`).join('') +
    (r.rolled ? '<li class="res">An open transaction was rolled back at the end.</li>' : '');
  const ok = f.done && E.good(r), mk = $('make');
  mk.disabled = !ok || !!applied;
  mk.textContent = applied ? 'A future has already been made real' : !f.done ? 'Still rehearsing' : ok ? `Make future ${sel + 1} real` : m.bad ? 'Blocked: this future loses data' : 'Nothing worth running';
}
function select(i) {
  sel = i; renderUI();
  if (i >= 0) { focus(i); hint(false); } else fit();
}
$('futures').addEventListener('click', (e) => { const b = e.target.closest('[data-i]'); if (b) select(+b.dataset.i); });
$('back').addEventListener('click', () => select(-1));
$('jobs').addEventListener('click', (e) => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.own !== undefined) { $('own-sql').value = ownSQL ? ownSQL.join(';\n') + ';' : `SELECT name, email FROM customers WHERE name LIKE '%Wilson%';\nDELETE FROM customers WHERE name = 'James Wilson';`; $('own').showModal(); return; }
  E.restore(); present.set(E.liveStates(), new Set(), clock.elapsedTime); job = JOBS[+b.dataset.j]; rehearse();
});
$('schema').textContent = SCHEMA;
$('own').addEventListener('close', () => {
  if ($('own').returnValue !== 'go') return;
  const s = splitSQL($('own-sql').value).slice(0, 8); ownSQL = s.length ? s : null;
  E.restore(); rehearse(); if (ownSQL) setTimeout(() => select(futures.length - 1), reduce ? 0 : 400);
});
$('make').addEventListener('click', () => {
  const f = futures[sel]; if (!f || applied) return;
  const res = E.apply(f.run); applied = { i: sel, t: clock.elapsedTime, res, f };
  $('after').hidden = false;
  $('after').innerHTML = res.ok
    ? `<b>Future ${sel + 1} is now the present.</b> The live database matches the rehearsal exactly. Active customers went from ${res.was.c} to ${res.now.c}, and every protected payment and booking is intact.<br><button id="restore">Restore the company</button>`
    : 'The live result did not match the rehearsal, so the change was undone.<br><button id="restore">Rehearse again</button>';
  $('restore').onclick = () => { E.restore(); rehearse(); };
  select(-1); $('after').scrollIntoView({ block: 'nearest' });
});

/* ---------- sizing: keep the scene clear of the panel ---------- */
let sheetOpen = null;
function sheetChanged() {
  const open = $('sheet').classList.contains('open'); if (open === sheetOpen) return; sheetOpen = open;
  document.documentElement.style.setProperty('--sheet-px', portrait ? Math.round(innerHeight * (open ? 0.52 : 0.3)) + 'px' : '0px');
  resize();
}
function resize() {
  const w = innerWidth, h = innerHeight; renderer.setSize(w, h, false); composer.setSize(w, h);
  camera.aspect = w / h;
  // shift the picture so its centre sits in the free space between the header, the panel and the edges
  const A = free(); camera.setViewOffset(w, h, A.side / 2, (A.bottom - A.top) / 2, w, h);
  camera.fov = portrait ? 50 : 40; camera.updateProjectionMatrix();
}
addEventListener('resize', () => { const was = portrait; layout(1); sheetOpen = null; sheetChanged(); if (was !== portrait) rehearse(); });

/* ---------- the loop ---------- */
const clock = new THREE.Clock();
const v = new THREE.Vector3(), mtx = new THREE.Matrix4(), qt = new THREE.Quaternion(), sc = new THREE.Vector3();
let lastUI = 0, lastT = 0;
function frame() {
  const t = clock.getElapsedTime(), dt = Math.min(0.1, t - lastT); lastT = t; const ease = 1 - Math.exp(-dt * 7);
  if (fly) { const k = Math.min(1, (t - fly.t0) / fly.dur), e = k < 0.5 ? 4 * k * k * k : 1 - (-2 * k + 2) ** 3 / 2;
    controls.target.lerpVectors(fly.ft, fly.tt, e); camera.position.lerpVectors(fly.fp, fly.tp, e); if (k >= 1) fly = null; }
  controls.update();
  present.group.rotation.y = t * 0.06; present.update(t);
  let changed = false;
  futures.forEach((f, i) => {
    const r = f.run, u = f.tube.material.uniforms; u.uTime.value = t; u.uGlow.value += ((i === sel ? 0.8 : 0) - u.uGlow.value) * ease;
    const shown = Math.min(r.steps.length, Math.floor((t - f.start) / STEP + (reduce ? 99 : 0)));
    if (shown !== f.shown) { // a step has just run in this copy
      for (let j = Math.max(0, f.shown + 1); j <= Math.min(shown, r.steps.length - 1); j++) { const s = r.steps[j]; f.world.set(s.states, new Set(s.m.who.map((w) => w.email)), t); f.beads.children[j].visible = true; }
      if (r.break >= 0 && shown >= r.break && f.broke < 0) f.broke = t;
      f.shown = shown; changed = true;
    }
    const target = shown < 0 ? 0 : shown >= r.steps.length ? 1 : f.tAt(Math.max(0, shown));
    u.uReveal.value += (target - u.uReveal.value) * (reduce ? 1 : Math.max(ease, 0.06));
    if (!f.done && shown >= r.steps.length && (u.uReveal.value > 0.97 || t - f.start > r.steps.length * STEP + 1.5)) {
      u.uReveal.value = 1; f.done = true; changed = true;
      f.world.set(r.states, new Set(r.m.who.map((w) => w.email)), t);
      const ok = E.good(r); if (ok) u.uBase.value.copy(COL.ice); f.world.glow.material.opacity = ok ? 0.45 : 0;
      if (r.m.bad) f.world.shell.material.color.copy(COL.bad);
    }
    if (f.broke >= 0) { u.uBreak.value = f.tAt(r.break) - 0.02; const age = t - f.broke; f.shards.visible = age < 4;
      if (f.shards.visible) { const p = f.curve.getPointAt(f.tAt(r.break)); f.seed.forEach((s, k) => { v.copy(s.v).multiplyScalar(age * (1.3 - age * 0.12)).add(p); v.y -= age * age * 0.25;
        qt.setFromEuler(new THREE.Euler(s.w * age, s.w * 0.7 * age, 0)); mtx.compose(v, qt, sc.setScalar(s.s * Math.max(0, 1 - age / 4))); f.shards.setMatrixAt(k, mtx); });
        f.shards.instanceMatrix.needsUpdate = true; f.shards.material.opacity = Math.max(0, 1 - age / 4); } }
    f.world.group.rotation.y = t * 0.08 + i;
    // after a future is made real: it travels home along its timeline and the others fade out
    if (applied) { const a = Math.min(1, (t - applied.t) / (reduce ? 0.01 : 2.2)), e = a * a * (3 - 2 * a);
      if (applied.f === f && applied.res.ok) { f.world.group.position.copy(f.curve.getPointAt(1 - e)); f.world.group.scale.setScalar(1 + e); u.uOp.value = 1 - e;
        if (a >= 1 && !applied.merged) { applied.merged = true; present.set(E.liveStates(), new Set(), t); present.glow.material.color.copy(COL.ice); f.world.group.visible = false; } }
      else { u.uOp.value = Math.max(0.08, 1 - e); f.world.fade = Math.max(0.1, 1 - e); } }
    else { f.world.fade = 1; u.uOp.value = 1; }
    f.world.update(t);
  });
  if (!applied) present.glow.material.color.set(0xfff0e4);
  if (changed && t - lastUI > 0.05) { lastUI = t; renderUI(); }
  // labels follow their worlds on screen
  const place = (el, p, dy = 0) => { v.copy(p).project(camera); const on = v.z < 1 && Math.abs(v.x) < 1.1 && Math.abs(v.y) < 1.1;
    el.style.display = on ? '' : 'none'; if (on) el.style.left = ((v.x + 1) / 2) * innerWidth + 'px', el.style.top = ((1 - v.y) / 2) * innerHeight + dy + 'px'; };
  place(nowLabel, present.group.position.clone().add(portrait ? new THREE.Vector3(1.75, 0, 0) : new THREE.Vector3(0, -2.4, 0)));
  futures.forEach((f) => { if (!f.world.group.visible) { f.label.style.display = 'none'; return; }
    place(f.label, f.world.group.position.clone().add(portrait ? new THREE.Vector3(0, -L.r * 1.2, 0) : new THREE.Vector3(L.r * 1.35, 0, 0))); });
  composer.render();
  requestAnimationFrame(frame);
}

resize(); rehearse(); sheetChanged(); frame();
window.__foresee = { E, futures: () => futures, select, debug: () => ({ free: free(), cam: camera.position.toArray(), tgt: controls.target.toArray(), fov: camera.fov, proj: futures.map((f) => { const v = f.world.group.position.clone().project(camera); return [Math.round((v.x + 1) / 2 * innerWidth), Math.round((1 - v.y) / 2 * innerHeight)]; }) }) };
