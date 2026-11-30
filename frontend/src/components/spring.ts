export type Spring = { position: number; velocity: number };

export function advanceSpring(value: Spring, target: number, stiffness: number, damping: number, seconds: number) {
  value.velocity += ((target - value.position) * stiffness - value.velocity * damping) * seconds;
  value.position += value.velocity * seconds;
  if (Math.abs(target - value.position) < 0.001 && Math.abs(value.velocity) < 0.01) {
    value.position = target;
    value.velocity = 0;
  }
}
