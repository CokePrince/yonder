import { sw, sh, noise, clamp, smooth, mix, field } from './render'
import { frame, outline, shapes, type Shape } from './shapes'
import { openingRadii, type Spread } from './spread'

export type Paint = { tone: string; shape: Shape; direction: number }

// Reflectance from the same pigment scan as Sona, converted to optical density.
// A white pixel contributes no pigment, including at the edge of the scan.
const density = Float32Array.from(
  { length: 256 },
  (_, i) => -Math.log(Math.min(1, Math.max(0.028, i / 255 + 0.007))),
)

// Static swatches and the software path for growing ink share one material.
// Only the latter has a moving pressure front. No endpoint images are needed
// to draw a stroke at any intermediate age.
export function* impressions(
  { tone, shape, direction }: Paint,
  grain: Uint8ClampedArray | undefined,
  side: number,
  state?: Spread,
) {
  const radii = state ? openingRadii(shape, state) : outline(shape).radii
  const water = state?.wet ?? 0, wick = state?.wick ?? 1
  const [r, g, b] = [1, 3, 5].map((c) => parseInt(tone.slice(c, c + 2), 16))
  const wet = new ImageData(side, side),
    dry = state ? undefined : new ImageData(side, side)
  const id = shapes.indexOf(shape)
  let seed = 39467 + id
  const c = Math.cos(direction),
    s = Math.sin(direction)
  const px = frame / side
  function ink(x: number, y: number) {
    if (x < 0 || y < 0 || x >= 1 || y >= 1) return 0
    if (!grain) {
      // A branching wash when the local scan cannot be decoded.
      const fold = noise(x * 9, y * 14) * 0.18 + noise(x * 34, y * 40) * 0.06 + noise(x * 96, y * 103) * 0.025
      const bank = y - 0.93 + 0.7 * x + fold
      return Math.exp(-Math.abs(bank) * 14) + 0.6 * Math.exp(-Math.abs(bank + 2 * fold) * 34)
    }
    return density[grain[((x * sw) | 0) + ((y * sh) | 0) * sw]]
  }
  for (let y = 0; y < side; y++) {
    if (y && y % 16 === 0) yield
    for (let x = 0; x < side; x++) {
      const paperX = (x + 0.5) * px - frame / 2, paperY = (y + 0.5) * px - frame / 2
      let u = paperX, v = paperY
      if (state && state.t < 1) {
        const { nx, ny, center, major, minor, bend, opening } = state
        const axial = (paperX * nx + paperY * ny - center) / major
        if (Math.abs(axial) > frame / 2) continue
        const cross = (paperY * nx - paperX * ny - bend * (1 - axial) * .5)
          / (minor * (1 - .25 * (1 - opening) * axial))
        u = nx * axial - ny * cross
        v = ny * axial + nx * cross
      }
      const radius = Math.sqrt(u * u + v * v)
      if (radius >= frame / 2) continue
      const t = (Math.atan2(v, u) / (2 * Math.PI) + 1) * radii.length
      const i = Math.floor(t)
      const d = radius - mix(radii[i % radii.length], radii[(i + 1) % radii.length], t - i)

      // Only the inward-facing bank wicks strongly. Keep the exposed arcs
      // crisp enough to read a scallop even when every claim is pending.
      const along = u * c + v * s,
        across = v * c - u * s
      const fx = 2.7 * paperX + 13 * id,
        fy = 3.4 * paperY - 7 * id
      const fibre = noise(fx * 6.6, fy * 6.6) * 0.15 + noise(fx * 15.7, fy * 15.7) * 0.09
      const flow = noise(fx, fy) * 0.48 + noise(fx * 2.43, fy * 2.43) * 0.28 + fibre
      const tooth = 0.46 * noise(fx * 14, fy * 14) + 0.29 * noise(fx * 36, fy * 36) + fibre
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
      // A changing footprint must not advance the noise on already wet paper.
      const dust = state ? field[(x & 255) + ((side - 1 - y) & 255) * 256] : seed / 4294967296 - 0.5
      const contact = smooth((along + 0.62 + 0.65 * flow + water * .82) / 1.26)
      const a = 0.84 * along + 0.54 * across + water * (.68 + .32 * flow)
      const h = -0.54 * along + 0.84 * across - water * (.46 - .28 * flow)
      const fan = ink(0.386 + a * 0.301 + flow * 0.03, 0.646 + h * 0.407 + tooth * 0.012)
      const suspended = ink(0.445 + a * 0.318 + tooth * 0.025, 0.536 + h * 0.44 + flow * 0.09)
      const pigment = 1 - Math.exp(-0.84 * fan - 0.19 * suspended)
      const porous = contact * (1 - smooth(Math.abs(d) / 0.46)) * (.38 + .62 * wick)
      const edge = d - porous * (0.29 * flow + 0.096 * tooth + 0.014 * dust + 0.085 * (pigment - 0.65))
      const front = px * 0.76 + porous * (0.022 + 0.068 * Math.abs(tooth))
      const plate = smooth(0.5 - edge / (2 * front))
      const deposit = Math.exp(-Math.abs(edge + 0.012) * 90) * porous
      const bloom = Math.exp(-Math.abs(edge + 0.05) * 7) * porous
      const fade = smooth((frame / 2 - radius) / 0.36)
      const seep = fade * (contact * (1.02 * fan + 0.23 * suspended) + 0.42 * deposit + bloom * (0.42 + fan))
      const stain = 1 - Math.exp(-seep * wick)
      const tint = 1.025 + 0.112 * tooth + 0.098 * flow
      const value = tint - contact * (0.03 + 0.23 * pigment) - (0.09 + .22 * water) * deposit
      const delta = 19 * dust + 4 * tooth
      const k = 4 * (y * side + x)
      wet.data[k] = r * value + delta
      wet.data[k + 1] = g * value + delta
      wet.data[k + 2] = b * value + delta
      wet.data[k + 3] = 255 * mix(stain, clamp(0.978 + 0.075 * flow - 0.32 * contact + 0.29 * pigment), plate) * (state?.opacity ?? 1)
      if (!dry) continue
      const dryValue = tint - 0.098 * pigment
      dry.data[k] = r * dryValue + delta
      dry.data[k + 1] = g * dryValue + delta
      dry.data[k + 2] = b * dryValue + delta
      dry.data[k + 3] = 255 * clamp(0.5 - d / px) * (0.968 + 0.05 * flow)
    }
  }
  return dry ? [wet, dry] : [wet]
}
