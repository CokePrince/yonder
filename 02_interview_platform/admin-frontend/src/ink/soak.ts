import { frame } from './shapes'
import { poolSize } from './spread'
import { mix, noise } from './render'

// Without WebGL, carry the full-resolution dry pigment through the same water
// field. Always sample the original, never a previously resampled frame.
function sample(data: Uint8ClampedArray, step: number, k: number, x: number, y: number) {
  const j = k + step
  return mix(mix(data[k], data[k + 4], x), mix(data[j], data[j + 4], x), y)
}

export function soak(dry: ImageData, pool: Uint8ClampedArray, output: ImageData) {
  const { data, width: side } = dry
  const out = output.data
  const scale = side / frame
  // Vary the current along the fibres once per grid cell. A smooth velocity
  // field keeps the outer edge continuous even at maximum displacement.
  for (let row = 0; row < poolSize; row++) {
    for (let col = 0; col < poolSize; col++) {
      const k = (row * poolSize + col) * 4
      const warp = (.075 * pool[k + 2] + .035 * pool[k + 3]) * 400 / 255
      if (!warp) continue
      const grain = noise(col * .15, row * .15)
      pool[k] += grain * warp
      pool[k + 1] += noise(col * .17 + 17, row * .17) * warp
      pool[k + 2] *= 1 + .45 * grain
    }
  }
  out.set(data)
  const margin = Math.ceil(side / poolSize)
  for (let y = margin; y < side - margin; y++) {
    for (let x = margin; x < side - margin; x++) {
      const u = (x + .5) * poolSize / side - .5
      const v = (y + .5) * poolSize / side - .5
      const i = Math.floor(u), j = Math.floor(v)
      const k = (j * poolSize + i) * 4
      const dx = sample(pool, poolSize * 4, k, u - i, v - j) - 128
      const dy = sample(pool, poolSize * 4, k + 1, u - i, v - j) - 128
      const lift = sample(pool, poolSize * 4, k + 2, u - i, v - j) / 255
      const load = sample(pool, poolSize * 4, k + 3, u - i, v - j) / 255
      if (!(dx || dy || lift || load)) continue
      const sx = x - dx * scale / 400
      const sy = y - dy * scale / 400
      const a = Math.floor(sx), b = Math.floor(sy)
      if (a < 0 || b < 0 || a >= side - 1 || b >= side - 1) continue
      const src = (b * side + a) * 4, dest = (y * side + x) * 4
      const value = 1 + .12 * lift - .26 * load
      for (let c = 0; c < 3; c++) {
        out[dest + c] = sample(data, side * 4, src + c, sx - a, sy - b) * value
      }
      out[dest + 3] = sample(data, side * 4, src + 3, sx - a, sy - b) * (1 - lift * .42 + .16 * load)
    }
  }
  return output
}
