// The harbor. Every boat is a star on GitHub, its sail is our cursor,
// and the light of the tower follows your mouse. lighthouse.svg is the land, the rest is drawn here.
{
  const el = id => document.getElementById(id);
  const harbor = el('harbor');
  const canvas = el('water');
  const tower = el('tower');
  const flare = el('flare');
  const star = el('star');
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const pen = canvas.getContext('2d');
  const { PI, sin, cos, hypot, min, max, exp, random } = Math;
  const clamp = (value, low, high) => min(high, max(low, value));
  const mix = (a, b, t) => a + (b - a) * t;
  const ease = t => t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2;

  // Chance that looks the same on every visit.
  let seed = 20261223;
  const chance = () => (seed = seed * 16807 % 2147483647) / 2147483647;

  // The size of the scene. `sea` is where the horizon lies, `shore` is where the land begins.
  let W, H, sea, shore, unit, lamp, backdrop, words;

  // A place on the water: `across` goes from the left edge to the shore, `near` from the horizon to you.
  const spot = (across, near) => ({
    x: across * shore,
    y: sea + (H - sea) * (0.025 + 0.9 * near ** 1.35),
    size: unit * (0.44 + 0.96 * near),
  });

  // ---- What never moves: sky, coast and the colour of the water ----
  const CURSOR = new Path2D('M3.52 8.11A3.6 3.6 0 0 1 8.11 3.52L31.58 11.83A4.6 4.6 0 0 1 31.27 20.59L24.66 22.44A3.2 3.2 0 0 0 22.44 24.66L20.59 31.27A4.6 4.6 0 0 1 11.83 31.58Z');
  const sheet = (width, height, scale) => {
    const page = document.createElement('canvas');
    page.width = Math.ceil(width * scale);
    page.height = Math.ceil(height * scale);
    const ink = page.getContext('2d');
    ink.scale(scale, scale);
    return ink;
  };
  const fade = (ink, x0, y0, x1, y1, stops) => {
    const colours = ink.createLinearGradient(x0, y0, x1, y1);
    for (const [at, colour] of stops) colours.addColorStop(at, colour);
    return colours;
  };
  const puff = (ink, x, y, rx, ry, colour, strength) => {
    ink.save();
    ink.translate(x, y);
    ink.scale(rx, ry);
    const soft = ink.createRadialGradient(0, 0, 0, 0, 0, 1);
    soft.addColorStop(0, `rgb(${colour} / ${strength})`);
    soft.addColorStop(0.5, `rgb(${colour} / ${strength * 0.45})`);
    soft.addColorStop(1, `rgb(${colour} / 0)`);
    ink.fillStyle = soft;
    ink.fillRect(-1, -1, 2, 2);
    ink.restore();
  };

  const heaven = Array.from({ length: 330 }, () => ({ x: chance(), y: chance() ** 1.5 * 0.86, r: 0.35 + chance() ** 5 * 1.25, a: 0.25 + chance() * 0.6, warm: chance() > 0.8 }));
  const twinkling = heaven.filter(one => one.r > 0.75).slice(0, 34).map(one => ({ ...one, phase: chance() * 6, pace: 0.6 + chance() * 1.6 }));
  // No star sits behind words, where it would look like a full stop.
  const clear = ({ x, y }) => !words.some(({ left, right, top, bottom }) => x * W > left && x * W < right && y * sea > top && y * sea < bottom);
  const ridge = (steps, rough) => Array.from({ length: steps }, () => chance() * rough);
  const ridges = [ridge(15, 1), ridge(21, 1)];
  const villages = Array.from({ length: 17 }, () => ({ x: chance() * 0.5 + (chance() > 0.5 ? 0.06 : 0.3), y: chance(), r: 0.5 + chance() * 0.6 }));

  // Between the ordinary stars there is one constellation: our cursor.
  const FIGURE = [[0, 0], [0.47, 0.17], [0.96, 0.36], [0.66, 0.66], [0.36, 0.96], [0.17, 0.47]];
  let figure = [];

  const paint = scale => {
    const ink = sheet(W, H, scale);
    ink.fillStyle = fade(ink, 0, 0, 0, sea, [[0, '#0b0d13'], [0.36, '#11172a'], [0.62, '#1f2440'], [0.8, '#44364f'], [0.91, '#8a4f4b'], [0.97, '#c9743f'], [1, '#eba04a']]);
    ink.fillRect(0, 0, W, sea + 1);
    for (const { x, y, r, a, warm } of heaven.filter(clear)) {
      ink.fillStyle = warm ? `rgb(255 226 178 / ${a * (1 - y)})` : `rgb(214 224 255 / ${a * (1 - y)})`;
      ink.beginPath();
      ink.arc(x * W, y * sea, r, 0, 2 * PI);
      ink.fill();
    }
    puff(ink, W * 0.36, sea, W * 0.55, sea * 0.34, '255 168 84', 0.3);
    // Long thin clouds, lit from below.
    for (const [x, y, rx, ry, colour, strength] of [
      [0.12, 0.80, 0.26, 0.018, '30 27 48', 0.9], [0.22, 0.812, 0.2, 0.007, '240 150 90', 0.55],
      [0.55, 0.73, 0.3, 0.02, '34 32 58', 0.8], [0.6, 0.745, 0.22, 0.007, '205 118 92', 0.5],
      [0.36, 0.885, 0.24, 0.014, '66 42 58', 0.85], [0.42, 0.895, 0.19, 0.006, '255 178 98', 0.65],
      [0.86, 0.84, 0.22, 0.016, '40 32 54', 0.85], [0.05, 0.92, 0.16, 0.008, '92 52 58', 0.7],
    ]) puff(ink, x * W, y * sea, rx * W, ry * sea, colour, strength);
    // Two ranges of hills on the other side, and the lights of the people who live there.
    ridges.forEach((heights, n) => {
      const tall = sea * [0.105, 0.05][n];
      ink.fillStyle = fade(ink, 0, sea - tall, 0, sea, [[0, ['#4a3850', '#262438'][n]], [1, ['#8d544c', '#3a2c3c'][n]]]);
      ink.beginPath();
      ink.moveTo(0, sea);
      const step = W / (heights.length - 2);
      const top = i => sea - tall * (0.15 + 0.85 * heights[i] * (0.55 + 0.45 * cos(i / heights.length * PI * 2.4 + n)));
      ink.lineTo(0, top(0));
      for (let i = 0; i < heights.length - 1; i++) ink.quadraticCurveTo(i * step, top(i), (i + 0.5) * step, (top(i) + top(i + 1)) / 2);
      ink.lineTo(W, sea);
      ink.fill();
    });
    for (const { x, y, r } of villages) {
      puff(ink, x * W, sea - 3 - y * sea * 0.018, r * 5, r * 5, '255 196 96', 0.5);
      ink.fillStyle = '#ffe2a0';
      ink.fillRect(x * W - r / 2, sea - 3 - y * sea * 0.018 - r / 2, r, r);
    }
    ink.fillStyle = fade(ink, 0, sea, 0, H, [[0, '#c57a4a'], [0.035, '#7d5050'], [0.12, '#3d3448'], [0.32, '#1d2135'], [0.65, '#111624'], [1, '#0b0e17']]);
    ink.fillRect(0, sea, W, H - sea);
    // A little grain, so that the dark colours do not form stripes.
    const grain = sheet(256, 256, 1);
    const dots = grain.createImageData(256, 256);
    for (let i = 0; i < dots.data.length; i += 4) {
      dots.data.fill(random() * 255, i, i + 3);
      dots.data[i + 3] = 5;
    }
    grain.putImageData(dots, 0, 0);
    ink.fillStyle = ink.createPattern(grain.canvas, 'repeat');
    ink.fillRect(0, 0, W, H);
    return ink.canvas;
  };

  // ---- Boats ----
  // Drawn once in the dark and once in the light. In the scene, one fades into the other.
  const SPRITE = { width: 76, height: 72, x: 38, y: 58, scale: 4 };
  const boatIn = lit => {
    const ink = sheet(SPRITE.width, SPRITE.height, SPRITE.scale);
    ink.translate(SPRITE.x, SPRITE.y);
    ink.lineJoin = ink.lineCap = 'round';
    ink.strokeStyle = lit ? '#6b4a35' : '#0c0e15';
    ink.lineWidth = 1.6;
    ink.beginPath();
    ink.moveTo(1, 0);
    ink.lineTo(1, -48);
    ink.stroke();
    ink.save();
    ink.translate(1, -51);
    ink.rotate(PI / 4);
    ink.scale(1.2, 1.2);
    ink.translate(-2.6, -2.6);
    ink.strokeStyle = lit ? '#fff' : '#4b4f66';
    ink.lineWidth = lit ? 4.4 : 1.6;
    ink.stroke(CURSOR);
    ink.fillStyle = lit ? fade(ink, 4, 4, 30, 30, [[0, '#fff3bd'], [0.45, '#ffd95a'], [1, '#f0a23a']]) : '#171a27';
    ink.fill(CURSOR);
    ink.clip(CURSOR);
    ink.strokeStyle = lit ? 'rgb(150 84 12 / 0.28)' : 'rgb(255 255 255 / 0.05)';
    ink.lineWidth = 0.7;
    for (const at of [17, 26, 35]) {
      ink.beginPath();
      ink.moveTo(at, 0);
      ink.quadraticCurveTo(at * 0.62, at * 0.62, 0, at);
      ink.stroke();
    }
    ink.restore();
    const hull = new Path2D('M-23-6Q-2 0 26-9Q22 2 15 7H-14Q-21 3-23-6Z');
    ink.fillStyle = lit ? fade(ink, 0, -8, 0, 7, [[0, '#fff8ea'], [0.55, '#d9c8b4'], [1, '#8a7468']]) : '#10131c';
    ink.fill(hull);
    ink.save();
    ink.clip(hull);
    ink.fillStyle = lit ? '#b8452f' : '#0b0d14';
    ink.fillRect(-30, 3, 60, 6);
    ink.restore();
    ink.strokeStyle = lit ? '#7a4a34' : '#2b2f40';
    ink.lineWidth = 1.3;
    ink.beginPath();
    ink.moveTo(-23, -6);
    ink.quadraticCurveTo(-2, 0, 26, -9);
    ink.stroke();
    if (lit) {
      ink.fillStyle = '#fff3c4';
      ink.beginPath();
      ink.arc(-18, -9, 1.7, 0, 2 * PI);
      ink.fill();
    }
    return ink.canvas;
  };
  const dark = boatIn(false);
  const bright = boatIn(true);

  const LOST = [0.36, 0.05];  // Here waits the next one, in the dark.
  // The first boats have a place of their own. The others keep their distance.
  const places = [[0.64, 0.34], [0.27, 0.56], [0.86, 0.64], [0.1, 0.27], [0.52, 0.84], [0.44, 0.24], [0.13, 0.86], [0.92, 0.4], [0.4, 0.42], [0.71, 0.92]];
  while (places.length < 44) {
    let best, room = 0;
    for (let n = 0; n < 24; n++) {
      const place = [0.03 + chance() * 0.94, 0.12 + chance() * 0.84];
      const near = min(...[...places, LOST].map(other => hypot((place[0] - other[0]) * 1.7, place[1] - other[1])));
      if (near > room) [best, room] = [place, near];
    }
    places.push(best);
  }
  const boats = [];
  const gone = [];        // boats whose star was taken back
  const lost = { light: 0, there: 1 };
  const launch = arriving => {
    const place = places[boats.length];
    if (place) boats.push({ place, from: arriving ? LOST : place, way: arriving ? 0 : 1, lit: 0, glow: 0, phase: chance() * 6 });
    return boats.at(-1);
  };

  // ---- Water ----
  const glints = Array.from({ length: 620 }, () => ({ across: chance(), near: chance() ** 1.25, long: 0.4 + chance() * 1.1, phase: chance() * 6, pace: 0.5 + chance() * 1.5, a: 0.25 + chance() * 0.75 }));
  const motes = Array.from({ length: 46 }, () => ({ along: chance(), side: chance() * 2 - 1, phase: chance() * 6, r: 0.5 + chance() * 0.9 }));

  // ---- The light ----
  const beam = { x: 0, y: 0, power: 0 };
  let pointer = null;
  let guide = null;       // a boat that the light follows
  let shooting = { at: 5, x: 0.3, y: 0.1 };

  const reach = () => ({ rx: unit * mix(120, 210, clamp((beam.y - sea) / (H - sea), 0, 1)), ry: unit * mix(9, 58, clamp((beam.y - sea) / (H - sea), 0, 1)) });
  const lightAt = (x, y, { rx, ry }) => beam.power * exp(-(((x - beam.x) / rx) ** 2 + ((y - beam.y) / ry) ** 2) * 1.1);

  // The beam is a fan of light around the lamp: strong in the middle, soft at the edges, weaker
  // with the distance. It is painted small and then enlarged, which is fast and has no stripes.
  let fan;
  const drawBeam = ({ rx, ry }) => {
    const dx = beam.x - lamp.x;
    const dy = beam.y - lamp.y;
    const far = hypot(dx, dy) || 1;
    const middle = Math.atan2(dy, dx);
    const half = max(0.02, hypot(rx * dy, ry * dx) / far / far);
    const turn = fan.createConicGradient(middle - PI, lamp.x, lamp.y);
    const light = (at, u, strength) => turn.addColorStop(at, `rgb(255 206 116 / ${beam.power * strength * (0.72 * exp(-3.2 * u * u) + 0.28 * exp(-22 * u * u)) * (1 - (u / 1.5) ** 8)})`);
    for (let n = 0; n <= 10; n++) light(n / 10 * 1.5 * half / 2 / PI, n / 10 * 1.5, 0.4);
    for (let n = -14; n <= 14; n++) light(0.5 + n / 14 * 1.5 * half / 2 / PI, n / 14 * 1.5, 1);
    for (let n = 10; n >= 0; n--) light(1 - n / 10 * 1.5 * half / 2 / PI, n / 10 * 1.5, 0.4);
    fan.globalCompositeOperation = 'copy';
    fan.fillStyle = turn;
    fan.fillRect(0, 0, W, H);
    fan.globalCompositeOperation = 'destination-in';
    const range = fan.createRadialGradient(lamp.x, lamp.y, 0, lamp.x, lamp.y, far * 1.16);
    for (const [at, strength] of [[0, 0.95], [0.12, 0.72], [0.35, 0.42], [0.7, 0.24], [0.87, 0.14], [1, 0]]) range.addColorStop(at, `rgb(0 0 0 / ${strength})`);
    fan.fillStyle = range;
    fan.fillRect(0, 0, W, H);
    pen.globalCompositeOperation = 'lighter';
    pen.drawImage(fan.canvas, 0, 0, W, H);
    pen.globalCompositeOperation = 'source-over';
  };

  const drawBoat = (boat, time) => {
    const { place, from, way } = boat;
    const t = ease(way);
    const { x: x0, y, size: full } = spot(mix(from[0], place[0], t), mix(from[1], place[1], t));
    const size = full * mix(1, 0.62, clamp((boats.length - 12) / 32, 0, 1));  // A big fleet has smaller boats.
    const x = x0 + sin(time * 0.16 + boat.phase) * 5 * size;
    const bob = sin(time * 1.1 + boat.phase) * 1.3 * size;
    const lean = sin(time * 0.8 + boat.phase * 2) * 0.045 + (way < 1 ? 0.05 : 0);
    Object.assign(boat, { x, y });
    const on = clamp(boat.lit * 0.93 + boat.glow * 0.55, 0, 1);
    const image = (sprite, alpha) => {
      if (alpha < 0.01) return;
      pen.globalAlpha = alpha * (max(0, boat.there ?? 1));
      pen.drawImage(sprite, -SPRITE.x, -SPRITE.y, SPRITE.width, SPRITE.height);
    };
    // The reflection, cut into strips that the waves push to the side.
    const strips = size > 0.5 ? 11 : 6;
    const tall = SPRITE.y / strips;
    for (let n = 0; n < strips; n++) {
      const push = sin(time * 2.1 + n * 1.3 + boat.phase) * (0.6 + n * 0.34) * size;
      const top = SPRITE.y - (n + 1) * tall;
      for (const [sprite, alpha] of [[dark, 0.5 * (1 - on)], [bright, 0.42 * on]]) {
        pen.globalAlpha = alpha * (1 - n / strips) * (max(0, boat.there ?? 1));
        pen.save();
        pen.translate(x + push, y + 5 * size + n * tall * size * 0.62);
        pen.scale(size, -size * 0.62);
        pen.drawImage(sprite, 0, top * SPRITE.scale, sprite.width, tall * SPRITE.scale, -SPRITE.x, -tall, SPRITE.width, tall + 0.4);
        pen.restore();
      }
    }
    if (on > 0.05) {
      pen.globalCompositeOperation = 'lighter';
      pen.globalAlpha = 1;
      puff(pen, x, y - 24 * size, 62 * size, 52 * size, '255 190 80', 0.13 * on + 0.2 * boat.glow);
      pen.globalCompositeOperation = 'source-over';
    }
    pen.save();
    pen.translate(x, y + bob * 0.4);
    pen.rotate(lean);
    pen.scale(size, size);
    image(dark, 1);
    image(bright, on);
    pen.restore();
    // The water covers the bottom of the hull.
    pen.globalAlpha = 0.85 * (max(0, boat.there ?? 1));
    pen.strokeStyle = on > 0.4 ? '#f3dcae' : '#59607c';
    pen.lineWidth = max(0.7, 1.1 * size);
    pen.beginPath();
    pen.moveTo(x - 25 * size, y + 6.5 * size);
    pen.quadraticCurveTo(x, y + 9.5 * size, x + 23 * size, y + 6 * size);
    pen.stroke();
    if (way < 1) for (let n = 1; n < 6; n++) {
      pen.globalAlpha = 0.5 * (1 - n / 6) * sin(PI * way);
      pen.beginPath();
      pen.ellipse(x - (22 + n * 13) * size, y + 6 * size, (6 + n * 5) * size, (1 + n * 0.5) * size, 0, 0, 2 * PI);
      pen.stroke();
    }
    pen.globalAlpha = 1;
  };

  const draw = time => {
    pen.drawImage(backdrop, 0, 0, W, H);
    for (const { x, y, r, phase, pace } of twinkling.filter(clear)) {
      const on = 0.5 + 0.5 * sin(time * pace + phase);
      pen.fillStyle = `rgb(235 240 255 / ${on * (1 - y)})`;
      pen.beginPath();
      pen.arc(x * W, y * sea, r * (0.7 + on * 0.6), 0, 2 * PI);
      pen.fill();
    }
    if (figure.length) {
      const near = pointer ? clamp(1.5 - hypot(pointer.x - figure.x, pointer.y - figure.y) / (110 * unit), 0, 1) : 0;
      figure.on = mix(figure.on ?? 0, near, 0.06);
      pen.strokeStyle = `rgb(190 205 255 / ${0.16 + 0.6 * figure.on})`;
      pen.lineWidth = 0.9;
      pen.beginPath();
      figure.forEach(([x, y], n) => n ? pen.lineTo(x, y) : pen.moveTo(x, y));
      pen.closePath();
      pen.stroke();
      figure.forEach(([x, y], n) => {
        const big = (n % 2 ? 1.1 : 1.9) * (1 + 0.18 * sin(time * 1.3 + n * 2));
        puff(pen, x, y, big * 5, big * 5, figure.on > 0.4 ? '255 217 90' : '205 218 255', 0.4 + 0.5 * figure.on);
        pen.fillStyle = '#fff';
        pen.beginPath();
        pen.arc(x, y, big * 0.8, 0, 2 * PI);
        pen.fill();
      });
    }
    // Every now and then, a shooting star.
    const flight = (time - shooting.at) / 0.9;
    if (flight > 1) shooting = { at: time + 7 + random() * 9, x: 0.1 + random() * 0.5, y: 0.05 + random() * 0.25 };
    else if (flight > 0) {
      const x = shooting.x * W + flight * 230 * unit, y = shooting.y * sea + flight * 84 * unit;
      pen.strokeStyle = fade(pen, x, y, x - 90 * unit, y - 33 * unit, [[0, `rgb(255 255 255 / ${sin(PI * flight) * 0.9})`], [1, 'rgb(255 255 255 / 0)']]);
      pen.lineWidth = 1.4;
      pen.beginPath();
      pen.moveTo(x, y);
      pen.lineTo(x - 90 * unit, y - 33 * unit);
      pen.stroke();
    }

    const pool = reach();
    pen.globalCompositeOperation = 'lighter';
    puff(pen, beam.x, beam.y, pool.rx * 1.35, pool.ry * 1.5, '255 190 92', 0.42 * beam.power);
    pen.globalCompositeOperation = 'source-over';
    // Every wave top that catches light: gold in the beam, orange below the sunset, blue in the dark.
    for (const { across, near, long, phase, pace, a } of glints) {
      const y = sea + (H - sea) * (0.008 + near ** 1.5);
      const x = ((across + time * 0.0022 * (0.4 + near)) % 1) * (W + 60) - 30;
      const gold = lightAt(x, y, pool);
      const dusk = exp(-near * 7) * 0.8;
      const shine = (0.5 + 0.5 * sin(time * pace + phase)) ** 2 * a;
      const long2 = long * unit * mix(7, 30, near) * (0.75 + 0.25 * shine);
      pen.fillStyle = gold > 0.12 ? `rgb(255 ${222 + 20 * gold | 0} ${130 + 60 * gold | 0} / ${min(1, shine * (0.25 + gold * 1.1))})`
        : dusk > 0.16 ? `rgb(255 184 116 / ${shine * dusk})` : `rgb(150 168 214 / ${shine * 0.26})`;
      const thick = unit * mix(0.55, 1.75, near) * (1 + gold * 0.7);
      pen.beginPath();
      pen.moveTo(x - long2, y);
      pen.quadraticCurveTo(x, y - thick, x + long2, y);
      pen.quadraticCurveTo(x, y + thick, x - long2, y);
      pen.fill();
    }

    drawBeam(pool);
    for (const { along, side, phase, r } of motes) {
      const t = (along + time * 0.012) % 1;
      const x = mix(lamp.x, beam.x, t) + sin(time * 0.5 + phase) * 6;
      const y = mix(lamp.y, beam.y, t) + side * t * pool.ry * 0.9 + cos(time * 0.4 + phase) * 6;
      pen.fillStyle = `rgb(255 236 186 / ${beam.power * 0.55 * sin(PI * t) * (0.5 + 0.5 * sin(time * 1.7 + phase))})`;
      pen.beginPath();
      pen.arc(x, y, r, 0, 2 * PI);
      pen.fill();
    }

    lost.place = lost.from = LOST;
    for (const boat of [...boats, ...gone, { ...lost, way: 1, lit: 0, glow: lost.light, phase: 1 }].sort((a, b) => mix(a.from[1], a.place[1], ease(a.way)) - mix(b.from[1], b.place[1], ease(b.way)))) drawBoat(boat, time);

    // The lamp blinds you a little when it looks your way.
    const facing = clamp((beam.y - sea) / (H - sea), 0, 1);
    flare.style.opacity = beam.power * (0.6 + 0.4 * facing + 0.04 * sin(time * 9));
    flare.style.scale = 0.8 + 0.5 * facing;
  };

  // ---- Time ----
  let clock = 0, last = 0, begun = 0, running = 0;
  // A slow computer gets fewer pixels instead of fewer pictures. Some browsers draw only 30 pictures
  // a second to save power. Fewer pixels change nothing there, so they get all of them back.
  let sharp = 2, slow = 0, pace = 16, before = Infinity;
  const step = passed => {
    clock += passed;
    const since = clock - begun;
    // The lamp flickers on, looks along the water once, and then wanders.
    beam.power = since < 0.9 ? [0, 0.5, 0.1, 0.7, 0.35][since * 5.5 | 0] ?? 1 : mix(beam.power, 1, 0.08);
    let aim;
    if (guide) aim = { x: guide.x ?? beam.x, y: guide.y ?? beam.y };
    else if (star.matches(':hover, :focus-visible')) aim = spot(...LOST);
    else if (pointer) aim = pointer;
    else if (since < 4.4) aim = spot(mix(0.98, 0.06, ease(clamp((since - 0.7) / 3.6, 0, 1))), 0.42 + 0.2 * sin(since * 1.7));
    else aim = spot(0.5 + 0.42 * sin((since - 4.4) * 0.27 - 1.5), 0.4 + 0.32 * sin(since * 0.41));
    const follow = 1 - exp(-passed * (guide ? 6 : 3.6));
    beam.x = mix(beam.x, clamp(aim.x, -40, W), follow);
    beam.y = mix(beam.y, clamp(aim.y, sea + 6, H - 24), follow);
    const pool = reach();
    for (const boat of boats) {
      if (boat.way < 1) boat.way = min(1, boat.way + passed / 5.2);
      else if (guide === boat) guide = null;
      boat.glow = mix(boat.glow, boat.x === undefined ? 0 : lightAt(boat.x, boat.y, pool), 1 - exp(-passed * 7));
      // A boat lights its sail when the light finds it for the first time.
      if (boat.glow > 0.3 || since > 6) boat.lit = min(1, boat.lit + passed * 1.4);
    }
    // Without its star, a boat loses its light and disappears in the dark.
    for (const boat of gone) {
      boat.glow = mix(boat.glow, 0, 1 - exp(-passed * 3));
      boat.lit = max(0, boat.lit - passed * 0.7);
      if (!boat.lit) boat.there -= passed * 0.5;
    }
    if (gone[0]?.there <= 0) gone.shift();
    const waiting = spot(...LOST);
    lost.light = mix(lost.light, lightAt(waiting.x, waiting.y, pool) * 0.9, 1 - exp(-passed * 5));
    lost.there = min(1, lost.there + passed * 0.25);
  };
  const run = now => {
    running = requestAnimationFrame(run);
    pace = mix(pace, now - last, 0.1);
    slow = max(0, slow + (now - last > 26 ? 1 : -1));
    if (slow > 45 && sharp > 1 && before) {
      const helped = pace < before * 0.85;
      [slow, sharp, before] = helped ? [0, sharp - 0.5, pace] : [0, 2, 0];
      measure();
    }
    step(min(0.05, (now - last) / 1000));
    last = now;
    draw(clock);
  };
  const still = () => {
    Object.assign(beam, spot(0.42, 0.52), { power: 1 });
    const pool = reach();
    for (const boat of boats) {
      const { x, y } = spot(...boat.place);
      Object.assign(boat, { lit: 1, way: 1, glow: lightAt(x, y, pool) });
    }
    guide = null;
    draw(2);
  };

  const measure = () => {
    const box = harbor.getBoundingClientRect();
    const scale = min(sharp, devicePixelRatio || 1);
    [W, H] = [box.width, box.height];
    canvas.width = Math.round(W * scale);
    canvas.height = Math.round(H * scale);
    pen.setTransform(canvas.width / W, 0, 0, canvas.height / H, 0, 0);
    words = [...harbor.querySelectorAll('.top a, h1, p')].map(one => one.getBoundingClientRect())
      .map(({ left, right, top, bottom }) => ({ left: left - box.left - 12, right: right - box.left + 12, top: top - box.top - 10, bottom: bottom - box.top + 10 }));
    const land = tower.getBoundingClientRect();
    const part = land.width / 580;  // lighthouse.svg is 580 wide and starts at -20
    lamp = { x: land.left - box.left + 350 * part, y: land.top - box.top + 164 * part };
    sea = land.top - box.top + 446 * part;
    shore = land.left - box.left + 22 * part;
    unit = clamp(W / 1280, 0.55, 1.2);
    flare.style.translate = `${lamp.x}px ${lamp.y}px`;
    const size = 92 * unit;
    const at = { x: lamp.x - 330 * unit, y: lamp.y - 60 * unit };
    figure = W > 1000 ? FIGURE.map(([x, y]) => [at.x + x * size, at.y + y * size]) : [];
    Object.assign(figure, { x: at.x + size / 2, y: at.y + size / 2 });
    backdrop = paint(scale);
    fan = sheet(W, H, 0.5);
    if (!beam.x) Object.assign(beam, spot(0.98, 0.4));
    if (calm || !running) (calm ? still : () => draw(clock))();
  };

  harbor.addEventListener('pointermove', event => {
    if (event.pointerType === 'touch') return;
    const box = harbor.getBoundingClientRect();
    pointer = { x: event.clientX - box.left, y: event.clientY - box.top };
  });
  harbor.addEventListener('pointerleave', () => { pointer = null; });
  harbor.addEventListener('pointerdown', event => {
    if (event.pointerType !== 'touch' || event.target.closest('a')) return;
    const box = harbor.getBoundingClientRect();
    pointer = { x: event.clientX - box.left, y: event.clientY - box.top };
    setTimeout(() => { pointer = null; }, 3500);
  });

  // ---- The stars ----
  let known = null;      // the number of stars, once GitHub has told us
  let listening = 0;     // until when to look for a change
  let quiet = 0;         // until when GitHub may still repeat the number from before the last change
  let clicked = false;   // whether this person went to GitHub with the star button
  let next, later;
  const say = (title, text) => { el('found').textContent = title; el('why').textContent = text; };
  const [title, text, button] = [el('found'), el('why'), star].map(one => one.textContent);
  const found = () => `${known.toLocaleString('en')} ${known === 1 ? 'boat has' : 'boats have'} found the way`;
  const ask = async () => {
    const answer = await fetch('https://api.github.com/repos/Veer376/browser-sense', { cache: 'no-cache' });
    if (!answer.ok) throw new Error(`GitHub answered ${answer.status}`);
    return (await answer.json()).stargazers_count;
  };

  const ready = tower.decode().catch(() => {}).then(() => {
    measure();
    new ResizeObserver(([{ contentRect }]) => {
      if (contentRect.width !== W || contentRect.height !== H) measure();
    }).observe(harbor);
  });
  new IntersectionObserver(async ([{ isIntersecting }]) => {
    cancelAnimationFrame(running);
    running = 0;
    if (!isIntersecting) return;
    await ready;
    if (known === null) {
      known = 0;
      known = await ask().catch(() => null);
      // Without a number, the words that are already in the page stay true.
      if (known) say(found(), 'Each one is a star on GitHub. The next one is still out there in the dark. Show it the way.');
      for (let n = 0; n < min(known ?? 0, places.length); n++) launch();
      begun = clock;
      if (calm && W) still();
    }
    if (calm || running) return;
    last = performance.now();
    running = requestAnimationFrame(run);
  }, { threshold: 0.12 }).observe(harbor);

  const arrive = count => {
    while (boats.length < min(count, places.length)) guide = launch(true);
    known = count;
    lost.there = -1;
    if (calm) still();
    window.play?.('heard');
    harbor.scrollIntoView({ block: 'end', behavior: calm ? 'auto' : 'smooth' });  // On a small screen the water can be further down.
    const number = `Boat number ${known.toLocaleString('en')} is on its way in.`;
    if (clicked) say('It heard you', `${number} You didn't have to tell this page.`);
    else say(found(), number);
    if (clicked) star.textContent = 'Thank you';
    if (clicked) later = setTimeout(() => say(found(), 'One of them is yours.'), 9000);
  };
  const leave = count => {
    while (boats.length > min(count, places.length)) gone.push({ ...boats.pop(), there: 1 });
    if (!boats.includes(guide)) guide = null;
    known = count;
    if (calm) { gone.length = 0; still(); }
    if (known) say(found(), 'A star was taken back, so its boat is out in the dark again.');
    else say(title, text);
    star.textContent = button;
  };

  // Somebody goes to GitHub and comes back. Nobody has to tell the page what happened there.
  const look = async () => {
    clearTimeout(next);
    if (document.hidden || known === null || Date.now() > listening) return;
    if (Date.now() < quiet) {
      next = setTimeout(look, quiet - Date.now());
      return;
    }
    const count = await ask().catch(() => known);
    if (count !== known) {
      quiet = Date.now() + 60000;
      clearTimeout(later);
      (count > known ? arrive : leave)(count);
    }
    clearTimeout(next);
    next = setTimeout(look, 12000);
  };
  // It also looks when GitHub opens next to this page instead of in front of it.
  star.addEventListener('click', () => {
    clicked = true;
    listening = Date.now() + 180000;
    clearTimeout(next);
    next = setTimeout(look, 12000);
  });
  document.addEventListener('visibilitychange', () => {
    listening = max(listening, Date.now() + 90000);
    look();
  });
}
