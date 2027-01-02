export const clamp = (x: number) => Math.max(0, Math.min(1, x))
export const mix = (a: number, b: number, t: number) => a + (b - a) * t
export const smooth = (x: number) => clamp(x) ** 2 * (3 - 2 * clamp(x))
export const sw = 1400,
  sh = 930

export const field = new Float32Array(256 * 256)
let seed = 111
function random() {
  seed = (Math.imul(seed, 1664525) + 1013904223) | 0
  return seed / 4294967296
}
for (let i = 0; i < field.length; i++) field[i] = random()
export function noise(x: number, y: number) {
  const a = Math.floor(x),
    b = Math.floor(y)
  const p = (a & 255) + (b & 255) * 256
  const q = ((a + 1) & 255) + (b & 255) * 256
  const k = smooth(x - a)
  return mix(
    mix(field[p], field[q], k),
    mix(field[(p + 256) & 65535], field[(q + 256) & 65535], k),
    smooth(y - b),
  )
}
