// Standalone preview. No app session, provider call or microphone transcription.
(() => {
  'use strict';
  const root = document.getElementById('refl-elder');
  const q = selector => root.querySelector(selector);
  const bars = [...root.querySelectorAll('.bars b')];
  const speaker = q('.speaker'), main = q('.main'), mic = q('.mic');
  const input = q('input'), label = q('.status'), caption = q('.words');
  const image = new Image();
  let rig, player = q('audio'), mode = 'idle', last = 0, muted = false;
  let version = 0, timer, stream, context, sample;

  function meter(v) {
    bars.forEach((b, i) => {
      b.style.height = v > .02 ? (4 + 16*v*(.72+.28*Math.sin(i*3+performance.now()*.015)))+'px' : '';
    });
  }
  image.onload = () => {
    const canvas = q('canvas');
    rig = animateElder(canvas, image, meter);
    rig.setState(mode, sample);
  };
  image.onerror = () => { label.textContent = 'Model unavailable'; };
  image.src = elderTexture;

  function state(next, status, readLevel = null) {
    mode = next;
    sample = readLevel;
    rig?.setState(next, readLevel);
    label.textContent = status;
    const active = mode !== 'idle';
    main.querySelector('span').textContent = active ? 'Stop' : 'Replay';
    main.querySelector('path').setAttribute('d', active ? 'M3 3H13V13H3Z' : 'M4 2L14 8L4 14Z');
    speaker.setAttribute('aria-label', active ? 'Interrupt' : 'Replay reply');
    mic.setAttribute('aria-pressed', String(next === 'mic'));
  }

  function stop(message = 'Ready') {
    ++version;
    clearTimeout(timer);
    player.onended = player.onerror = player.onplaying = null;
    player.pause();
    if (stream) stream.getTracks().forEach(t => t.stop());
    if (context) context.close();
    stream = context = null;
    state('idle', message);
  }

  function play(index, wait = false) {
    stop();
    last = index;
    const id = version;
    const { cues, levels } = clips[index];
    const envelope = atob(levels);
    const audio = new Audio();
    player = audio;
    audio.muted = muted;
    audio.src = 'samples/' + (index === 10 ? 'passage' : index) + '.wav';
    let line = 0;
    function amplitude() {
      const seconds = audio.currentTime;
      while (line + 1 < cues.length && seconds >= cues[line + 1][0]) {
        caption.textContent = cues[++line][1];
      }
      return audio.paused || muted ? 0 : (envelope.charCodeAt(Math.floor(seconds * 22.5)) || 0) / 255;
    }
    state('thinking', wait ? 'Considering…' : 'Preparing voice…');
    if (wait) caption.textContent = '…';
    audio.onplaying = () => {
      if (id !== version) return;
      caption.textContent = cues[line][1];
      state('talk', muted ? 'Muted' : 'Speaking', amplitude);
    };
    audio.onended = () => { if (id === version) stop(); };
    const failed = () => {
      if (id !== version) return;
      stop('Audio unavailable');
      caption.textContent = cues.map(c => c[1]).join(' ');
    };
    audio.onerror = failed;
    const begin = () => { if (id === version) audio.play().catch(failed); };
    if (wait) timer = setTimeout(begin, 470);
    else begin();
  }

  main.onclick = speaker.onclick = () => mode === 'idle' ? play(last) : stop('Stopped');
  root.querySelectorAll('.cue').forEach((b, i) => b.onclick = () => play(i + 1, true));
  q('.long').onclick = () => play(10);
  q('.mute').onclick = () => {
    muted = !muted;
    player.muted = muted;
    q('.mute').setAttribute('aria-pressed', String(muted));
    q('.mute').title = muted ? 'Unmute voice' : 'Mute voice';
    q('.mute').setAttribute('aria-label', q('.mute').title);
    q('.waves').setAttribute('d', muted ? 'M16 9L22 15M16 15L22 9' : 'M16 8Q20 12 16 16M19 5Q26 12 19 19');
    if (mode === 'talk') label.textContent = muted ? 'Muted' : 'Speaking';
  };

  const options = [
    [/\b(stop|quiet|silence)\b/i, 5], [/\b(hi|hello|hey|morning)\b/i, 0],
    [/\b(stuck|hard|difficult|confused)\b/i, 1], [/\b(happy|proud|won|great|good|finished)\b/i, 2],
    [/\b(tired|sad|overwhelmed|upset|stressed)\b/i, 3], [/\b(listen|vent|talk)\b/i, 4],
    [/\b(who are you|your name|about you)\b/i, 6], [/\b(plan|begin|start|step)\b/i, 9],
    [/\b(yesterday|then|happened)\b/i, 7]
  ];
  q('form').onsubmit = e => {
    e.preventDefault();
    const s = input.value.trim();
    if (!s) return input.focus();
    input.value = '';
    const index = options.find(([pattern]) => pattern.test(s))?.[1] ?? (last === 8 ? 7 : 8);
    if (index === 5) {
      stop('Stopped');
      caption.textContent = clips[5].cues[0][1];
    } else play(index, true);
  };
  input.oninput = () => { if (mode === 'idle') rig?.look(0, .9); };
  root.onpointermove = e => {
    if (e.pointerType === 'touch') return;
    const r = speaker.getBoundingClientRect();
    rig?.look(1.6*((e.clientX-r.left)/r.width-.5), 1.6*((e.clientY-r.top)/r.height-.5));
  };
  document.addEventListener('keydown', e => { if (e.key === 'Escape') stop('Stopped'); });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && mode !== 'idle') stop('Stopped');
  });
  window.addEventListener('pagehide', e => {
    stop();
    if (!e.persisted) rig?.dispose();
  });

  if (!navigator.mediaDevices?.getUserMedia) return;
  mic.hidden = false;
  q('.note').textContent = '50% robotic · Static on · Mic senses volume only';
  mic.onclick = async () => {
    if (mode === 'mic') return stop('Mic off');
    stop();
    const id = version;
    state('mic', 'Waiting for microphone');
    try {
      const live = await navigator.mediaDevices.getUserMedia({audio:true, video:false});
      if (id !== version) return live.getTracks().forEach(t => t.stop());
      stream = live;
      context = new AudioContext();
      const analyser = context.createAnalyser();
      context.createMediaStreamSource(stream).connect(analyser);
      const samples = new Float32Array(1024);
      let heard = 0;
      caption.textContent = 'Volume only · Up to 10 seconds';
      state('mic', 'Listening', () => {
        analyser.getFloatTimeDomainData(samples);
        let energy = 0;
        for (const v of samples) energy += v*v;
        const level = Math.min(1, Math.sqrt(energy / samples.length) * 11);
        if (level > .14) heard = performance.now();
        if (heard && performance.now() - heard > 900) play(4, true);
        return level;
      });
      timer = setTimeout(() => {
        if (id !== version) return;
        if (heard) play(4, true);
        else { stop('Mic off'); caption.textContent = 'No voice detected.'; }
      }, 10000);
    } catch {
      if (id === version) stop('Mic unavailable');
    }
  };
})();
