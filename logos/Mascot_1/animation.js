// The host supplies a playback-level callback. No audio or text leaves the host.
function animateElder(canvas, image, onLevel = () => {}) {
  const draw = createElderModel(canvas, image);
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  let mode = 'idle', sample = null, timer, disposed = false;
  let yaw = 0, pitch = 0, level = 0, last = 0;
  let dx = 0, dy = 0, lookUntil = 0, nod = -1000;
  let blinkAt = performance.now() + 4600;

  function wake() {
    clearTimeout(timer);
    if (!disposed && !document.hidden) timer = setTimeout(frame, 0);
  }

  function frame() {
    if (disposed || document.hidden) return;
    const now = performance.now();
    const elapsed = now - last;
    const moving = !reduced.matches;
    const tracking = moving && now < lookUntil;
    const live = mode === 'talk' || mode === 'mic';
    const value = live && sample ? Math.min(1, Math.max(0, sample())) : 0;
    // The host can stop playback inside sample().
    if (disposed) return;
    const target = mode === 'idle' ? 0 : value;
    level = target ? level + (target - level) * .72 : 0;
    onLevel(moving ? level : 0);

    const age = now - nod;
    const gesture = moving && age < 620 ? Math.sin(age * Math.PI / 620) ** 2 : 0;
    const gain = 1 - Math.exp(-Math.min(elapsed, 70) / 95);
    yaw += ((tracking ? dx : 0) - yaw) * gain;
    pitch += ((tracking ? dy : 0) + gesture * .08 + (mode === 'mic' ? .035 : 0) - pitch) * gain;
    if (now >= blinkAt + 180) blinkAt = now + 4200 + Math.random() * 3800;
    const lid = Math.min(1, Math.abs(now - blinkAt - 90) / 90);
    const flash = mode === 'thinking' ? .95 : mode === 'mic' ? .62 : 0;
    const bob = 9 * gesture + level * 4;
    if (moving) draw(yaw, pitch, bob, lid, mode === 'talk' ? level : 0, flash, now / 1000);
    else if (!last) draw(0, 0, 0, 1, 0, 0, 0);
    last = now;

    // Sleep between blinks. A pointer event may wake an idle view early.
    const settling = Math.abs(yaw) + Math.abs(pitch) > .001;
    const busy = live || tracking || settling || age < 620 || now >= blinkAt;
    clearTimeout(timer);
    if (moving || live) timer = setTimeout(frame, !moving ? 100 : busy ? 42 : blinkAt - now);
  }

  function refresh() {
    last = 0;
    wake();
  }
  reduced.addEventListener('change', refresh);
  document.addEventListener('visibilitychange', refresh);
  wake();

  return {
    setState(next, getLevel = null) {
      if (disposed) return;
      if (next !== mode && next === 'thinking') nod = performance.now();
      if (next === 'idle') { nod = -1000; level = 0; }
      mode = next;
      sample = getLevel;
      wake();
    },
    look(x, y) {
      if (disposed || reduced.matches) return;
      dx = Math.max(-1, Math.min(1, x)) * .135;
      dy = Math.max(-1, Math.min(1, y)) * .078;
      const now = performance.now();
      if (now >= lookUntil) wake();
      lookUntil = now + 2600;
    },
    dispose() {
      disposed = true;
      clearTimeout(timer);
      sample = null;
      reduced.removeEventListener('change', refresh);
      document.removeEventListener('visibilitychange', refresh);
    }
  };
}
