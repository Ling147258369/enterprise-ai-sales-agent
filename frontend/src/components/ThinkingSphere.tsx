import { useEffect, useRef, useState } from 'react';
import { advanceSpring } from './spring';

const rings = Array.from({ length: 15 }, (_, index) => index);
const sphereMotion = { pitch: [90, 14], hover: [120, 16], repel: [200, 26], morph: [72, 11] } as const;
const pointCount = 840;
const stretch = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));

function makePoints() {
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  return Array.from({ length: pointCount }, (_, index) => {
    const height = 1 - (2 * index + 1) / pointCount;
    const radius = Math.sqrt(1 - height * height);
    const angle = index * goldenAngle;
    return {
      x: Math.cos(angle) * radius, y: height, z: Math.sin(angle) * radius,
      progress: { position: 0, velocity: 0 }, targetX: 0, targetY: 0, delay: 0,
    };
  });
}

export function ThinkingSphere({ busy }: { busy: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const authenticating = useRef(busy);
  const [ready, setReady] = useState(false);
  useEffect(() => { authenticating.current = busy; }, [busy]);

  useEffect(() => {
    const element = canvas.current;
    if (!element || typeof ResizeObserver === 'undefined' || typeof CanvasRenderingContext2D === 'undefined') return;
    let renderer: CanvasRenderingContext2D | null;
    try { renderer = element.getContext('2d', { alpha: true }); } catch { return; }
    if (!renderer) return;
    const node: HTMLCanvasElement = element;
    const context: CanvasRenderingContext2D = renderer;
    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    const points = makePoints();
    const pitch = { position: .32, velocity: 0 };
    const horizontal = { position: 0, velocity: 0 };
    const vertical = { position: 0, velocity: 0 };
    const hover = { position: 0, velocity: 0 };
    let width = 0;
    let height = 0;
    let frame = 0;
    let lastFrame = 0;
    let clock = 0;
    let lastInput = -8;
    let modeChanged = 0;
    let textMode = false;
    let manualMode = false;
    let yaw = .24;
    let yawSpeed = .38;
    let tilt = .32;
    let pointer: { x: number; y: number } | undefined;
    let drag: { id: number; x: number; y: number; distance: number; at: number } | undefined;

    function setMode(next: boolean) {
      if (next === textMode) return;
      textMode = next;
      modeChanged = clock;
      for (const point of points) point.delay = next ? point.targetX / Math.max(1, width) * .9 : (point.y + 1) * .18;
    }

    function draw(seconds: number) {
      if (width === 0 || height === 0) return;
      clock += seconds;
      if (authenticating.current || reduced.matches) setMode(false);
      else if (!drag && clock - lastInput >= 8) setMode((clock % 7.6) >= 3.2 && (clock % 7.6) < 5.6);
      else setMode(manualMode);
      if (!drag) {
        yawSpeed += (.38 - yawSpeed) * Math.min(1, seconds * 1.4);
        tilt += (.32 - tilt) * Math.min(1, seconds * .8);
        yaw += yawSpeed * seconds;
      }
      const centerX = width / 2;
      const centerY = height / 2;
      for (let iteration = 0; iteration < 3; iteration++) {
        const dt = seconds / 3;
        advanceSpring(pitch, tilt, ...sphereMotion.pitch, dt);
        advanceSpring(horizontal, pointer ? (pointer.x - centerX) / width : 0, ...sphereMotion.hover, dt);
        advanceSpring(vertical, pointer ? (pointer.y - centerY) / height : 0, ...sphereMotion.hover, dt);
        advanceSpring(hover, pointer && !drag ? 1 : 0, ...sphereMotion.repel, dt);
      }
      const spin = yaw + horizontal.position * .5;
      const lean = pitch.position + vertical.position * .4;
      const sinYaw = Math.sin(spin), cosYaw = Math.cos(spin);
      const sinTilt = Math.sin(lean), cosTilt = Math.cos(lean);
      const extent = Math.min(width, height) * .35;
      const breathe = 1 + Math.sin(clock * 1.65) * .035;
      context.clearRect(0, 0, width, height);
      context.fillStyle = '#b4b2ff';
      for (const point of points) {
        const radius = extent * (breathe + .06 * Math.sin(point.x * 4 + point.y * 3 - clock));
        const swungZ = point.z * cosYaw + point.x * sinYaw;
        const depth = swungZ * cosTilt + point.y * sinTilt;
        const scale = 1 / (1 - depth * .19);
        let x = centerX + radius * (point.x * cosYaw - point.z * sinYaw) * scale;
        let y = centerY + radius * (point.y * cosTilt - swungZ * sinTilt) * scale;
        if (pointer && hover.position > .01) {
          const dx = x - pointer.x, dy = y - pointer.y;
          const distance = Math.hypot(dx, dy);
          if (distance > 0 && distance < 60) {
            const push = (1 - distance / 60) ** 2 * 17 * hover.position;
            x += dx / distance * push;
            y += dy / distance * push;
          }
        }
        const destination = clock >= modeChanged + point.delay ? Number(textMode) : Number(!textMode);
        if (seconds > 0) {
          for (let iteration = 0; iteration < 2; iteration++) {
            advanceSpring(point.progress, destination, ...sphereMotion.morph, seconds / 2);
          }
        }
        const phase = stretch(point.progress.position, 0, 1.08);
        const curve = Math.sin(Math.PI * phase) * .21;
        const px = x + (point.targetX - x) * phase - (y - centerY) * curve;
        const py = y + (point.targetY - y) * phase + (x - centerX) * curve;
        const front = (depth + 1) * .5;
        context.globalAlpha = stretch(.16 + front * .69 + phase * .3, 0, 1);
        context.beginPath();
        context.arc(px, py, .8 + front * .68 + phase * .19, 0, Math.PI * 2);
        context.fill();
      }
      context.globalAlpha = 1;
    }

    function resize() {
      const box = node.getBoundingClientRect();
      const nextWidth = Math.round(box.width), nextHeight = Math.round(box.height);
      if (nextWidth === width && nextHeight === height) return;
      width = nextWidth;
      height = nextHeight;
      if (!width || !height) { stop(); return; }
      const pixelRatio = Math.min(2, devicePixelRatio || 1);
      node.width = Math.round(width * pixelRatio);
      node.height = Math.round(height * pixelRatio);
      context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
      const stencil = document.createElement('canvas');
      stencil.width = width;
      stencil.height = height;
      const mask = stencil.getContext('2d');
      if (mask) {
        mask.font = '700 ' + Math.floor(width * .36) + 'px system-ui';
        mask.textAlign = 'center';
        mask.textBaseline = 'middle';
        mask.fillText('AI', width / 2, height / 2);
        const pixels = mask.getImageData(0, 0, width, height).data;
        const locations: [number, number][] = [];
        for (let y = 0; y < height; y += 2) {
          for (let x = 0; x < width; x += 2) {
            if (pixels[(y * width + x) * 4 + 3] > 180) locations.push([x, y]);
          }
        }
        if (locations.length) points.forEach((point, index) => {
          // Spread neighboring sphere points across the letters.
          const location = locations[Math.floor(index * locations.length / pointCount)];
          const rotated = points[(index * 317) % pointCount];
          [rotated.targetX, rotated.targetY] = location;
          point.progress.position = 0;
          point.progress.velocity = 0;
        });
      }
      draw(0);
      setReady(true);
      resume();
    }
    function tick(now: number) {
      frame = requestAnimationFrame(tick);
      if (now - lastFrame < 1000 / 32) return;
      const elapsed = Math.min(.05, (now - lastFrame) / 1000);
      lastFrame = now;
      draw(elapsed);
    }
    function stop() {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
    }
    function resume() {
      stop();
      if (document.hidden || !width || reduced.matches) return;
      lastFrame = performance.now();
      frame = requestAnimationFrame(tick);
    }
    function position(event: PointerEvent) {
      const bounds = node.getBoundingClientRect();
      return { x: event.clientX - bounds.left, y: event.clientY - bounds.top };
    }
    function down(event: PointerEvent) {
      if (reduced.matches || !event.isPrimary || event.button !== 0) return;
      lastInput = clock;
      manualMode = textMode;
      drag = { ...position(event), id: event.pointerId, at: performance.now(), distance: 0 };
      node.setPointerCapture(event.pointerId);
    }
    function move(event: PointerEvent) {
      if (reduced.matches) return;
      const next = position(event);
      if (event.pointerType === 'mouse') pointer = next;
      if (drag?.id !== event.pointerId) return;
      const dx = next.x - drag.x, dy = next.y - drag.y;
      const now = performance.now();
      drag.distance += Math.hypot(dx, dy);
      if (drag.distance > 6) {
        manualMode = false;
        yaw += dx * .011;
        yawSpeed = stretch(dx * 11 / Math.max(6, now - drag.at), -8, 8);
        tilt = stretch(tilt + dy * .006, -.6, 1.1);
      }
      drag = { ...drag, ...next, at: now };
    }
    function finish(event: PointerEvent) {
      if (drag?.id !== event.pointerId) return;
      if (event.type === 'pointerup' && drag.distance <= 6) manualMode = !textMode;
      drag = undefined;
      lastInput = clock;
    }
    const leave = () => { pointer = undefined; };
    const keydown = (event: KeyboardEvent) => {
      if (reduced.matches || !['Enter', ' '].includes(event.key)) return;
      event.preventDefault();
      lastInput = clock;
      manualMode = !textMode;
    };
    const updatePreference = () => {
      if (reduced.matches) {
        for (const point of points) { point.progress.position = 0; point.progress.velocity = 0; }
        draw(0);
      }
      resume();
    };

    const observer = new ResizeObserver(resize);
    observer.observe(node);
    resize();
    document.addEventListener('visibilitychange', resume);
    reduced.addEventListener('change', updatePreference);
    node.addEventListener('pointerdown', down);
    node.addEventListener('pointermove', move);
    node.addEventListener('pointerup', finish);
    node.addEventListener('pointercancel', finish);
    node.addEventListener('lostpointercapture', finish);
    node.addEventListener('pointerleave', leave);
    node.addEventListener('keydown', keydown);
    return () => {
      stop();
      observer.disconnect();
      document.removeEventListener('visibilitychange', resume);
      reduced.removeEventListener('change', updatePreference);
      node.removeEventListener('pointerdown', down);
      node.removeEventListener('pointermove', move);
      node.removeEventListener('pointerup', finish);
      node.removeEventListener('pointercancel', finish);
      node.removeEventListener('lostpointercapture', finish);
      node.removeEventListener('pointerleave', leave);
      node.removeEventListener('keydown', keydown);
    };
  }, []);
  return <div className="sphere-frame" data-busy={busy} data-canvas-ready={ready}>
    <div className="sphere-halo" aria-hidden="true" />
    <div className="sphere-body" aria-hidden="true">
      {rings.map((ring) => <div className="sphere-ring" key={ring}
        style={{ transform: 'rotateY(' + ring * 12 + 'deg)' }} />)}
      <div className="sphere-equator" />
    </div>
    <canvas ref={canvas} className="sphere-canvas" tabIndex={ready ? 0 : -1} role="button"
      aria-hidden={!ready} aria-label="品牌粒子球，可拖动旋转，按回车切换形态" />
  </div>;
}
