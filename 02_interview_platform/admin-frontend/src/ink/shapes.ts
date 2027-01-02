// Radial interpretations of Material 3's expressive shapes. The same curve
// drives the pigment, pointer target, fallback and small identification marks.
const tau = Math.PI * 2
const { sin, cos, abs, sqrt } = Math
function oval(t: number, aspect: number, power = 2) {
  return (abs(cos(t) / aspect) ** power + abs(sin(t) * aspect) ** power) ** (-1 / power)
}
function cookie(t: number, lobes: number, depth: number) {
  return 1 + depth * (cos(t * lobes) - 0.21 * cos(t * lobes * 2))
}
// A soft maximum of the face normals rounds each vertex without flattening
// the middle of a side.
function polygon(t: number, sides: number, power: number) {
  let sum = 0
  for (let i = 0; i < sides; i++) sum += Math.max(0, cos(t + (tau * i) / sides)) ** power
  return sum ** (-1 / power)
}
const forms = {
  cookie6: (t: number) => cookie(t + 0.17, 6, 0.095),
  clover4: (t: number) => cookie(t - 0.55, 4, 0.155),
  oval: (t: number) => oval(t + 0.57, 1.22),
  pentagon: (t: number) => polygon(t - 1.32, 5, 10),
  diamond: (t: number) => oval(t - 0.91, 1, 5.8),
  flower: (t: number) => cookie(t + 0.12, 8, 0.12),
  circle: () => 1,
  pill: (t: number) => oval(t - 0.47, 1.23, 2.96),
  sunny: (t: number) => 1 + 0.087 * cos(12 * t),
  slanted: (t: number) => {
    const x = cos(t - 0.15),
      y = sin(t - 0.15)
    return ((x - 0.37 * y) ** 4 + y ** 4) ** -0.25
  },
  gem: (t: number) => polygon(t + 0.08, 6, 16) * (1 + 0.08 * cos(2 * t - 0.6)),
  triangle: (t: number) => polygon(t - 1.83, 3, 2.42),
  puffy: (t: number) => cookie(t - 0.18, 5, 0.145) * oval(t + 0.18, 1.07),
}
export const shapes = Object.keys(forms) as (keyof typeof forms)[]
export type Shape = (typeof shapes)[number]
export const frame = 3.4
export const hitBox = 2.72

const outlines = new Map<Shape, { radii: Float32Array; clip: string }>()
export function outline(shape: Shape) {
  const cached = outlines.get(shape)
  if (cached) return cached
  const radii = new Float32Array(512)
  for (let i = 0; i < radii.length; i++) radii[i] = forms[shape]((i * tau) / radii.length)
  // Integral of r² / 2 over a turn = π for every form.
  const scale = sqrt(radii.length / radii.reduce((sum, r) => sum + r * r, 0))
  const points: string[] = []
  for (let i = 0; i < radii.length; i++) {
    radii[i] *= scale
    if (i % 4) continue
    const a = (i * tau) / radii.length,
      r = (radii[i] * 100) / hitBox
    points.push((50 + r * cos(a)).toFixed(2) + '% ' + (50 + r * sin(a)).toFixed(2) + '%')
  }
  const result = { radii, clip: 'polygon(' + points.join(',') + ')' }
  outlines.set(shape, result)
  return result
}
