import type { PointerEvent } from 'react';

export const glassTilt = {
  onPointerMove(event: PointerEvent<HTMLElement>) {
    if (event.pointerType !== 'mouse' ||
        !matchMedia('(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)').matches) return;
    const surface = event.currentTarget;
    const bounds = surface.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    const x = Math.min(1, Math.max(0, (event.clientX - bounds.left) / bounds.width));
    const y = Math.min(1, Math.max(0, (event.clientY - bounds.top) / bounds.height));
    surface.style.setProperty('--glass-tilt-x', (0.5 - y) * 6 + 'deg');
    surface.style.setProperty('--glass-tilt-y', (x - 0.5) * 6 + 'deg');
    surface.style.setProperty('--glass-light-x', x * 100 + '%');
    surface.style.setProperty('--glass-light-y', y * 100 + '%');
    surface.style.setProperty('--glass-light', '1');
    const angle = Math.atan2(y - .5, x - .5) * 180 / Math.PI + 90;
    surface.style.setProperty('--glass-edge-angle', angle + 'deg');
  },
  onPointerLeave(event: PointerEvent<HTMLElement>) {
    for (const name of ['--glass-tilt-x', '--glass-tilt-y', '--glass-light']) {
      event.currentTarget.style.removeProperty(name);
    }
  },
};
