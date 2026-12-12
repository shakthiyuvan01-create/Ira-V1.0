/* IRA 3D Studio: hand-gesture control.
 *
 * Python (core/studio_gesture.py) tracks hands with MediaPipe and calls
 * StudioGesture.feed({t, hands:[{x, y, size, angle, grab, open, pts}]}) about
 * 30 times a second. This file filters that signal (One Euro filter: steady
 * when the hand is still, responsive when it moves) and eases the display
 * toward it every animation frame, so objects move at the screen's 60 fps.
 *
 *   pinch / fist on an object   grab: move, push/pull (hand nearer/further), twist to spin
 *   two hands holding           spread to scale, turn to rotate
 *   open hand                   let go (saved to the scene, Ctrl+Z undoes it)
 *   pinch / fist on empty space orbit the camera (two hands: zoom)
 */
(function () {
  "use strict";
  const S = window.Studio && window.Studio._internal;
  if (!S) return;
  const { camera, controls, content } = S;

  const panel = document.getElementById("gesture");
  const btn = document.getElementById("gestureBtn");
  const stateEl = document.getElementById("gestureState");
  const overlay = document.getElementById("handOverlay");
  const octx = overlay.getContext("2d");
  const preview = document.getElementById("handPreview");
  const pctx = preview.getContext("2d");
  const ACCENT = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#7c9cff";

  const BONES = [[0,1],[1,2],[2,3],[3,4],[0,5],[5,6],[6,7],[7,8],[5,9],[9,10],[10,11],[11,12],
                 [9,13],[13,14],[14,15],[15,16],[13,17],[17,18],[18,19],[19,20],[0,17]];
  const LOST_MS = 250;      // a hand unseen this long is gone (and lets go)
  const RELEASE_FRAMES = 2; // camera frames without a grab before letting go
  const TWIST_DEADZONE = 6; // degrees of wrist roll ignored, so moving doesn't spin

  // ── Bridge to IRA (Python) ─────────────────────────────────────────────
  let bridge = null;
  if (window.iraChannel) window.iraChannel.then(ch => { bridge = (ch && ch.objects.ira) || null; });

  let active = false, starting = false;
  function paintButton() {
    btn.setAttribute("aria-pressed", String(active));
    btn.setAttribute("aria-busy", String(starting));
    stateEl.textContent = starting ? "Starting" : active ? "On" : "Off";
    panel.classList.toggle("on", active);
  }
  btn.addEventListener("click", () => {
    if (!bridge) { S.say("Gesture mode needs the IRA app, which reads your webcam."); return; }
    if (!active) { starting = true; paintButton(); }
    bridge.setGestureMode(!active);
  });

  // ── Filtering ──────────────────────────────────────────────────────────
  class OneEuro {
    constructor(minCutoff, beta) { this.min = minCutoff; this.beta = beta; this.x = null; this.dx = 0; this.t = 0; }
    static a(cutoff, dt) { const tau = 1 / (2 * Math.PI * cutoff); return 1 / (1 + tau / dt); }
    reset(v, t) { this.x = v; this.dx = 0; this.t = t; return v; }
    filter(v, t) {
      if (this.x === null) return this.reset(v, t);
      const dt = Math.max(1e-3, t - this.t); this.t = t;
      this.dx += OneEuro.a(1, dt) * ((v - this.x) / dt - this.dx);
      this.x += OneEuro.a(this.min + this.beta * Math.abs(this.dx), dt) * (v - this.x);
      return this.x;
    }
  }
  const wrap180 = a => ((a + 540) % 360) - 180;
  const clamp01 = v => Math.min(1, Math.max(0, v));

  function makeHand(id) {
    return { id, seen: false, lastSeen: 0, grab: false, off: 0, pts: null,
             fx: new OneEuro(1.4, 6), fy: new OneEuro(1.4, 6), fs: new OneEuro(1.0, 3), fa: new OneEuro(1.0, 0.04),
             x: 0, y: 0, size: 0.1, angle: 0, rawAngle: 0, unwrapped: 0,   // filtered (camera rate)
             u: 0, v: 0, s: 0.1, a: 0 };                     // displayed (screen rate)
  }
  const hands = [makeHand(0), makeHand(1)];

  function assign(list) {
    const seen = hands.filter(h => h.seen);
    const d = (h, r) => Math.hypot(h.x - r.x, h.y - r.y);
    if (list.length === 1) {
      const r = list[0];
      const slot = seen.length === 2 ? (d(hands[0], r) <= d(hands[1], r) ? hands[0] : hands[1])
                 : seen.length === 1 ? seen[0] : hands[0];
      return [[slot, r]];
    }
    if (list.length >= 2) {
      const [a, b] = list;
      const swap = seen.length === 2
        ? d(hands[0], b) + d(hands[1], a) < d(hands[0], a) + d(hands[1], b)
        : seen.length === 1 ? d(seen[0], b) < d(seen[0], a) === (seen[0].id === 0) : a.x > b.x;
      return swap ? [[hands[0], b], [hands[1], a]] : [[hands[0], a], [hands[1], b]];
    }
    return [];
  }

  function feed(payload) {
    if (!active) return;
    if (starting) { starting = false; paintButton(); }
    const now = performance.now(), t = Number(payload.t) || now / 1000;
    for (const [h, r] of assign(payload.hands || [])) {
      if (!h.seen) {   // fresh hand: start the filters where it is, no sweep in from the old spot
        h.fx.reset(r.x, t); h.fy.reset(r.y, t); h.fs.reset(r.size, t); h.fa.reset(r.angle, t);
        h.rawAngle = r.angle; h.unwrapped = r.angle; h.angle = r.angle;
        Object.assign(h, { x: r.x, y: r.y, size: r.size, u: screenU(r.x), v: screenV(r.y), s: r.size, a: r.angle });
      }
      h.seen = true; h.lastSeen = now; h.pts = r.pts || null;
      h.x = h.fx.filter(r.x, t); h.y = h.fy.filter(r.y, t); h.size = h.fs.filter(r.size, t);
      h.unwrapped += wrap180(r.angle - h.rawAngle); h.rawAngle = r.angle;   // no jump at +-180
      h.angle = h.fa.filter(h.unwrapped, t);
      if (r.grab) { h.grab = true; h.off = 0; }
      else if (r.open || ++h.off >= RELEASE_FRAMES) h.grab = false;
    }
    drawPreview();
  }

  // The middle of the camera image covers the whole studio, so the hand can
  // reach every corner without leaving the frame.
  const screenU = x => clamp01((x - 0.12) / 0.76);
  const screenV = y => clamp01((y - 0.10) / 0.70);

  // ── Picking ────────────────────────────────────────────────────────────
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(), tmp = new THREE.Vector3();
  function pick(u, v) {
    ndc.set(u * 2 - 1, 1 - v * 2);
    ray.setFromCamera(ndc, camera);
    const hit = ray.intersectObjects(content.children, true)[0];   // imported models are groups
    let o = hit && hit.object;
    while (o && o.parent !== content) o = o.parent;
    if (o) return o.userData.spec || o.name;
    let best = null, bestPx = 70;   // forgiving: the nearest object centre within 70 px
    for (const m of content.children) {
      tmp.copy(m.position).project(camera);
      if (tmp.z > 1) continue;
      const px = Math.hypot((tmp.x - ndc.x) * innerWidth / 2, (tmp.y - ndc.y) * innerHeight / 2);
      if (px < bestPx) { bestPx = px; best = m.name; }
    }
    return best;
  }

  // ── Interaction ────────────────────────────────────────────────────────
  let mode = "idle", base = null, mesh = null, target = null, hovered = null, grabKey = "";
  const right = new THREE.Vector3(), up = new THREE.Vector3(), toCam = new THREE.Vector3();
  const spherical = new THREE.Spherical();
  const pair = g => ({ d: Math.max(0.02, Math.hypot((g[1].u - g[0].u) * innerWidth, (g[1].v - g[0].v) * innerHeight) / innerHeight),
                       ang: Math.atan2((g[1].v - g[0].v) * innerHeight, (g[1].u - g[0].u) * innerWidth) });

  function baseline(g) {
    const h = g[0];
    if (mode === "orbit") {
      spherical.setFromVector3(tmp.copy(camera.position).sub(controls.target));
      base = { u: h.u, v: h.v, theta: spherical.theta, phi: spherical.phi, radius: spherical.radius,
               pair: g.length > 1 ? pair(g) : null };
      return;
    }
    camera.updateMatrixWorld();
    right.setFromMatrixColumn(camera.matrixWorld, 0).normalize();
    up.setFromMatrixColumn(camera.matrixWorld, 1).normalize();
    toCam.copy(camera.position).sub(mesh.position).normalize();
    base = { u: h.u, v: h.v, s: h.s, a: h.a, pos: mesh.position.clone(), rotY: mesh.rotation.y,
             scale: mesh.scale.clone(), dist: Math.max(1, camera.position.distanceTo(mesh.position)),
             pair: g.length > 1 ? pair(g) : null };
  }

  function begin(g) {
    target = null;
    for (const h of g) if (!target) target = pick(h.u, h.v);   // either hand may be on the object
    if (target) {
      S.select(target);                             // highlights it (rebuilds the meshes)
      mesh = content.children.find(o => o.name === target);
      mode = g.length > 1 ? "two" : "move";
      S.say(`Holding ${target}.`);
    } else {
      mode = "orbit"; mesh = null;
      S.say("Orbiting the camera.");
    }
    baseline(g);
  }

  function commit() {
    if (!target || !mesh) return;
    const spec = S.spec(target);
    if (!spec) return;
    const r3 = v => Math.round(v * 1000) / 1000;
    const pos = mesh.position.toArray().map(r3);
    const rot = [mesh.rotation.x, mesh.rotation.y, mesh.rotation.z].map(r => Math.round(wrap180(THREE.MathUtils.radToDeg(r)) * 10) / 10);
    const scale = mesh.scale.toArray().map(r3);
    const same = (a, b, eps) => a.every((v, i) => Math.abs(v - b[i]) < eps);
    if (same(pos, spec.position, 1e-3) && same(rot, spec.rotation.map(wrap180), 0.1) && same(scale, spec.scale, 1e-3)) {
      S.say(`Let go of ${target}.`);
      return;
    }
    S.remember();                                   // one undo step per grab
    spec.position = pos; spec.rotation = rot; spec.scale = scale;
    S.rebuild();
    S.say(`Moved ${target}.`);
  }

  function end() {
    if (mode === "move" || mode === "two") commit();
    mode = "idle"; base = null; mesh = null; target = null;
  }

  function apply(g) {
    if (mode === "orbit") {
      const h = g[0];
      spherical.theta = base.theta - (h.u - base.u) * Math.PI * 1.6;
      spherical.phi = Math.min(Math.PI - 0.05, Math.max(0.05, base.phi - (h.v - base.v) * Math.PI));
      spherical.radius = base.pair && g.length > 1
        ? Math.min(80, Math.max(1.5, base.radius * base.pair.d / pair(g).d)) : base.radius;
      camera.position.copy(controls.target).add(tmp.setFromSpherical(spherical));
      camera.lookAt(controls.target);
      controls.update();
      S.invalidate();
      return;
    }
    if (!mesh.parent) {                             // the scene was rebuilt (e.g. a voice command)
      mesh = content.children.find(o => o.name === target);
      if (!mesh) { mode = "idle"; base = null; target = null; return; }
      baseline(g);
    }
    if (mode === "two" && g.length > 1) {
      const p = pair(g), k = p.d / base.pair.d;
      mesh.scale.set(...base.scale.toArray().map(v => Math.min(50, Math.max(0.05, v * k))));
      mesh.rotation.y = base.rotY - wrap180(THREE.MathUtils.radToDeg(p.ang - base.pair.ang)) * Math.PI / 180;
    } else {
      const h = g[0];
      const worldH = 2 * base.dist * Math.tan(THREE.MathUtils.degToRad(camera.fov) / 2);
      const worldW = worldH * camera.aspect;
      const depth = Math.log(h.s / base.s) * base.dist * 0.9;   // hand nearer the camera pulls the object nearer
      mesh.position.copy(base.pos)
        .addScaledVector(right, (h.u - base.u) * worldW)
        .addScaledVector(up, -(h.v - base.v) * worldH)
        .addScaledVector(toCam, depth);
      const twist = h.a - base.a;
      const eff = Math.sign(twist) * Math.max(0, Math.abs(twist) - TWIST_DEADZONE);
      mesh.rotation.y = base.rotY - THREE.MathUtils.degToRad(eff) * 1.5;
    }
    S.invalidate();
  }

  // ── Drawing ────────────────────────────────────────────────────────────
  let overlayClear = true;
  function sizeOverlay() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    overlay.width = Math.round(innerWidth * dpr); overlay.height = Math.round(innerHeight * dpr);
    octx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  addEventListener("resize", sizeOverlay);
  sizeOverlay();

  function drawOverlay(seen) {
    octx.clearRect(0, 0, innerWidth, innerHeight);
    overlayClear = !seen.length;
    octx.font = "600 12px " + getComputedStyle(document.body).fontFamily;
    for (const h of seen) {
      const x = h.u * innerWidth, y = h.v * innerHeight;
      octx.beginPath(); octx.arc(x, y, h.grab ? 11 : 15, 0, Math.PI * 2);
      octx.lineWidth = 2; octx.strokeStyle = ACCENT; octx.stroke();
      if (h.grab) { octx.fillStyle = "rgba(124,156,255,0.35)"; octx.fill(); }
      octx.beginPath(); octx.arc(x, y, 2.5, 0, Math.PI * 2); octx.fillStyle = "#e8eaf0"; octx.fill();
      const label = h.id === 0 ? (mode === "idle" ? hovered : target) : null;
      if (label) {
        const w = octx.measureText(label).width + 16;
        octx.fillStyle = "rgba(18,21,28,0.86)";
        octx.beginPath();
        if (octx.roundRect) octx.roundRect(x + 20, y - 12, w, 24, 8); else octx.rect(x + 20, y - 12, w, 24);
        octx.fill();
        octx.fillStyle = "#e8eaf0"; octx.fillText(label, x + 28, y + 4);
      }
    }
  }

  function drawPreview() {
    const W = preview.width, H = preview.height;
    const bw = H * 4 / 3, ox = (W - bw) / 2;     // the webcam's 4:3 picture, centred
    pctx.clearRect(0, 0, W, H);
    for (const h of hands) {
      if (!h.seen || !h.pts) continue;
      const p = i => [ox + h.pts[i * 2] * bw, h.pts[i * 2 + 1] * H];
      pctx.strokeStyle = h.grab ? ACCENT : "rgba(232,234,240,0.55)";
      pctx.lineWidth = 3; pctx.lineCap = "round";
      pctx.beginPath();
      for (const [a, b] of BONES) { pctx.moveTo(...p(a)); pctx.lineTo(...p(b)); }
      pctx.stroke();
      pctx.fillStyle = h.grab ? ACCENT : "#e8eaf0";
      for (let i = 0; i < 21; i++) { const [x, y] = p(i); pctx.fillRect(x - 2.5, y - 2.5, 5, 5); }
    }
  }

  // ── Frame loop ─────────────────────────────────────────────────────────
  let last = performance.now();
  function tick(now) {
    requestAnimationFrame(tick);
    const dt = Math.min(0.1, (now - last) / 1000); last = now;
    if (!active) return;

    const ease = 1 - Math.exp(-dt * 28);           // glide to the filtered hand at display rate
    for (const h of hands) {
      if (h.seen && now - h.lastSeen > LOST_MS) { h.seen = false; h.grab = false; h.pts = null; drawPreview(); }
      if (!h.seen) continue;
      h.u += (screenU(h.x) - h.u) * ease; h.v += (screenV(h.y) - h.v) * ease;
      h.s += (h.size - h.s) * ease;       h.a += (h.angle - h.a) * ease;
    }
    const seen = hands.filter(h => h.seen);
    const g = seen.filter(h => h.grab);
    const key = g.map(h => h.id).join();
    if (key !== grabKey) {
      grabKey = key;
      if (!g.length) end();
      else if (mode === "idle") begin(g);
      else if (mode === "move" || mode === "two") { mode = g.length > 1 ? "two" : "move"; baseline(g); }
      else baseline(g);                              // orbit: re-anchor (and zoom with two hands)
    }
    if (mode !== "idle" && g.length) apply(g);
    hovered = mode === "idle" && hands[0].seen ? pick(hands[0].u, hands[0].v) : null;
    if (seen.length || !overlayClear) drawOverlay(seen);
  }
  requestAnimationFrame(tick);

  // ── API for IRA ────────────────────────────────────────────────────────
  window.StudioGesture = {
    feed,
    setActive(on, message) {
      active = !!on; starting = active;
      if (!active) { end(); grabKey = ""; for (const h of hands) { h.seen = false; h.grab = false; h.pts = null; } }
      drawOverlay([]); drawPreview(); paintButton();
      if (message) S.say(message);
      else S.say(active ? "Gesture mode on. Pinch or make a fist on an object to grab it." : "Gesture mode off.");
    },
    isActive: () => active,
  };
  paintButton();
})();
