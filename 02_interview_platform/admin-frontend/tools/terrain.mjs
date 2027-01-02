// Bake a print of the release map. Elevations, terrain shading and isolines come from
// the same field. The browser only moves the map and paints the active route.
import { spawnSync } from 'node:child_process'
import { writeFileSync } from 'node:fs'

const stations = 15
const length = (stations / 3) * 1000
const scale = 1.6,
  w = length * scale,
  h = 620 * scale
const pixels = Buffer.alloc(w * h * 3)
let seed = 7113
function random() {
  seed = (16807 * seed) % 2147483647
  return seed / 2147483647
}
const grain = Float32Array.from({ length: 65536 }, () => random() - 0.5)
function n(x, y) {
  const u = Math.floor(x),
    v = Math.floor(y)
  const a = x - u,
    b = y - v
  const i = a * a * (3 - 2 * a),
    j = b * b * (3 - 2 * b)
  const p = ((v & 255) << 8) + (u & 255)
  return (
    (grain[p] * (1 - i) + grain[(p + 1) & 65535] * i) * (1 - j) +
    (grain[(p + 256) & 65535] * (1 - i) + grain[(p + 257) & 65535] * i) * j
  )
}
function fb(x, y, steps = 6) {
  let s = 0,
    k = 1
  for (let t = 0; t < steps; t++) {
    s += k * n(x, y)
    k *= 0.53
    const r = x * 1.84 + y * 0.93 + 3
    y = y * 1.84 - x * 0.93 - 3
    x = r
  }
  return s
}
// [x, y, horizontal radius, vertical radius, elevation] in print coordinates.
// Keep the original opening view, then vary the direction and scale of the ranges.
const peaks = [
  [0, 624, 302, 116, 0.78],
  [99, 585, 141, 95, 0.78],
  [134, 555, 66, 43, 0.44],
  [285, 648, 155, 71, 0.43],
  [405, 632, 103, 68, 0.6],
  [-35, 218, 153, 129, 0.69],
  [107, 285, 116, 137, 0.78],
  [163, 237, 65, 112, 0.64],
  [219, 154, 65, 63, 0.44],
  [40, 43, 249, 100, 0.32],
  [279, 15, 182, 87, 0.4],
  [420, 287, 148, 61, 0.56],
  [483, 268, 70, 73, 0.51],
  [536, 246, 101, 79, 0.58],
  [557, 280, 60, 61, 0.43],
  [508, 392, 65, 21, 0.25],
  [380, 385, 109, 46, 0.31],
  [610, 68, 234, 104, 0.54],
  [594, 48, 62, 102, 0.56],
  [695, 130, 90, 95, 0.84],
  [762, 41, 124, 76, 0.53],
  [926, 70, 153, 99, 0.52],
  [987, 165, 84, 69, 0.58],
  [1019, 372, 164, 158, 0.75],
  [963, 410, 88, 69, 0.68],
  [843, 397, 162, 118, 0.73],
  [806, 446, 75, 93, 0.72],
  [700, 535, 132, 120, 0.62],
  [632, 657, 234, 95, 0.48],
  [994, 594, 157, 91, 0.58],
  [665, 281, 38, 25, 0.25],
  [727, 302, 44, 21, 0.37],
  [240, 388, 70, 18, 0.3],
  // A long headland and a string of small islands
  [1102, 86, 84, 160, 0.47],
  [1151, 241, 102, 95, 0.88],
  [1254, 218, 155, 58, 0.51],
  [1370, 158, 212, 98, 0.5],
  [1468, 81, 119, 115, 0.71],
  [1220, 425, 47, 26, 0.33],
  [1293, 491, 66, 34, 0.46],
  [1374, 530, 67, 56, 0.63],
  [1497, 419, 112, 98, 0.87],
  [1534, 389, 47, 69, 0.54],
  [1642, 474, 129, 134, 0.45],
  [1708, 543, 75, 89, 0.71],
  [1818, 614, 239, 118, 0.64],
  [1644, 259, 43, 32, 0.4],
  [1721, 283, 71, 48, 0.32],
  [1832, 285, 84, 83, 0.89],
  [1889, 272, 71, 97, 0.57],
  [1966, 180, 95, 105, 0.67],
  // Two interlocking ridges with a narrow saddle
  [2053, 86, 154, 193, 0.7],
  [2136, 114, 104, 98, 0.71],
  [2194, 25, 182, 81, 0.62],
  [2032, 535, 103, 94, 0.66],
  [2144, 480, 111, 158, 0.93],
  [2197, 422, 116, 71, 0.82],
  [2298, 398, 114, 90, 0.47],
  [2318, 559, 76, 111, 0.34],
  [2420, 646, 171, 114, 0.46],
  [2370, 270, 105, 44, 0.46],
  [2453, 272, 95, 91, 0.64],
  [2518, 283, 103, 103, 0.77],
  [2569, 201, 58, 109, 0.67],
  [2609, 121, 129, 113, 0.75],
  [2696, 394, 72, 27, 0.3],
  [2744, 370, 69, 53, 0.34],
  [2821, 361, 77, 84, 0.85],
  [2876, 352, 66, 60, 0.54],
  [2935, 420, 85, 116, 0.52],
  // Open water between steep north and south shelves
  [2925, 584, 217, 96, 0.71],
  [3004, 577, 115, 86, 0.75],
  [2887, 46, 221, 155, 0.66],
  [3085, 88, 134, 144, 0.89],
  [3132, 178, 80, 157, 0.79],
  [3173, 235, 77, 91, 0.65],
  [3246, 295, 47, 45, 0.37],
  [3395, 482, 176, 78, 0.39],
  [3492, 383, 140, 90, 0.77],
  [3432, 368, 68, 68, 0.56],
  [3510, 357, 53, 82, 0.64],
  [3562, 310, 60, 57, 0.42],
  [3659, 105, 179, 95, 0.7],
  [3730, 137, 94, 102, 0.56],
  [3861, 34, 157, 130, 0.68],
  [3665, 526, 114, 136, 0.45],
  [3776, 482, 102, 142, 0.77],
  [3837, 436, 103, 119, 0.84],
  [3928, 449, 124, 81, 0.61],
  [3985, 583, 178, 105, 0.61],
  // A diagonal chain of spurs leading back into the first valley
  [3995, 376, 73, 56, 0.42],
  [4081, 315, 92, 82, 0.57],
  [4161, 290, 81, 104, 0.94],
  [4235, 237, 79, 128, 0.62],
  [4321, 196, 124, 101, 0.59],
  [4292, 67, 164, 127, 0.71],
  [4146, 622, 135, 89, 0.62],
  [4262, 544, 85, 77, 0.51],
  [4410, 447, 109, 45, 0.39],
  [4501, 482, 194, 96, 0.35],
  [4517, 283, 91, 78, 0.94],
  [4560, 271, 45, 71, 0.47],
  [4659, 93, 151, 143, 0.42],
  [4764, 88, 94, 96, 0.86],
  [4883, 39, 181, 110, 0.46],
  [4712, 361, 83, 87, 0.47],
  [4818, 427, 103, 129, 0.83],
  [4858, 407, 61, 77, 0.73],
  [4892, 506, 134, 122, 0.59],
]
// Cull distant peaks in 100-unit strips including the two overlap regions.
const ranges = Array.from({ length: length / 100 + 4 }, (_, i) => {
  const x = (i - 2) * 100 + 50
  return peaks.flatMap(([cx, cy, rx, ry, a]) => {
    const center = cx + length * Math.round((x - cx) / length)
    return Math.abs(x - center) < 2.25 * rx + 80 ? [[center, cy, rx, ry, a]] : []
  })
})
function clamp(x) {
  return Math.max(0, Math.min(x, 1))
}
function relief(x, y) {
  const wx = x + 27 * fb(x / 92, y / 92, 5)
  const wy = y + 24 * fb(x / 82 - 6, y / 85 + 5, 5)
  let v = 0
  for (const [cx, cy, rx, ry, a] of ranges[Math.floor(x / 100) + 2]) {
    const d = (wx - cx) / rx,
      e = (wy - cy) / ry
    const r = d * d + e * e
    if (r < 5) v += a * Math.exp(-r * 1.34)
  }
  const s = fb(wx / 51, wy / 64, 6)
  const fold = Math.abs(fb((wx + 0.45 * wy) / 21, wy / 70, 5))
  return v * (0.94 + s * 0.26 + fold * 0.19) + s * 0.069 + 0.064 * fb(x / 240, y / 240, 4) - 0.24
}
// Join the relief itself before projecting cliffs and drawing contours. Both
// sides of the seam sample the same overlap, without reflecting the print.
function periodic(sample, x, y) {
  if (x >= 110 && x <= length - 110) return sample(x, y)
  const u = x > length - 110 ? x - length : x
  const t = (u + 110) / 220
  const weight = t ** 3 * (10 - 15 * t + 6 * t * t)
  return sample(u + length, y) * (1 - weight) + sample(u, y) * weight
}
const z = new Float32Array(w * (h + 210))
const visible = new Float32Array(w * h)
for (let j = 0; j < h + 210; j++)
  for (let i = 0; i < w; i++) z[j * w + i] = periodic(relief, i / scale, j / scale)
const sea = [241, 245, 236],
  shelf = [224, 236, 221],
  jade = [25, 136, 121],
  carbon = [17, 52, 61],
  chalk = [252, 250, 239]
function mix(a, b, v) {
  const t = clamp(v)
  return [a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]), a[2] + t * (b[2] - a[2])]
}
function dot(x, y, col) {
  const p = (y * w + x) * 3
  for (let k = 0; k < 3; k++) pixels[p + k] = Math.round(Math.min(255, Math.max(0, col[k])))
}
const columns = new Int32Array(w).fill(-1)
for (let j = 0; j < h + 210; j++) {
  for (let i = 0; i < w; i++) {
    const x = i / scale,
      y = j / scale
    const p = j * w + i
    const a = z[p]
    const height = Math.max(a, 0)
    const yy = Math.floor(j - height * scale * 89)
    if (yy < 0 || yy >= h) continue
    const fine = fb(x * 0.37, y * 0.45, 4)
    const silt = periodic((u) => fb(u / 24, y / 27), x, y)
    const tooth = (random() - 0.5) * 11 + fine * 8
    let rgb
    if (a < 0) {
      rgb = mix(sea, [166, 204, 195], -0.055 + (a + 0.25) * 1.1 + 0.07 * silt)
      const tides = Math.abs(Math.sin(9 * (y / 10 + fb(x / 134, y / 19) * 0.23)))
      if (tides < 0.22) rgb = mix(rgb, chalk, 0.32)
      if (Math.abs(a + 0.021) < 0.002 || Math.abs(a + 0.047) < 0.0017) rgb = mix(rgb, carbon, 0.15)
    } else {
      const nx = z[j * w + ((i + 2) % w)] - z[j * w + ((i + w - 2) % w)]
      const ny = (z[p + w] || 0) - (z[p - w] || 0)
      const slope = clamp(0.42 + nx * 10 + ny * 11)
      const valley = clamp(0.44 + silt * 0.6 + fine * 0.3)
      const amount = Math.min(1.25, height) * (0.68 + slope * 0.4 + valley * 0.44)
      rgb = mix(chalk, shelf, amount * 5.5)
      rgb = mix(rgb, jade, (amount - 0.115) * 1.69)
      rgb = mix(rgb, carbon, (amount - 0.375) * 1.63)
      rgb = mix(rgb, chalk, (1 - slope) * clamp(amount) * (0.33 + fine * 0.18))
      // Vary the contour width with the local slope.
      const width = Math.min(0.013, Math.hypot(nx, ny) * 0.19 + 0.0006)
      const band = Math.abs(a - 0.085 * Math.round(a / 0.085))
      const extra = Math.abs(a - 0.0425 * Math.round(a / 0.0425))
      if (band < width || extra < width * 0.48)
        rgb = mix(rgb, height > 0.27 ? chalk : carbon, (band < width ? 0.29 : 0.16) * (0.93 + fine * 0.5))
      if (a < 0.005) rgb = mix(rgb, carbon, 0.32)
      if (a > 0.2 && random() < 0.06) rgb = mix(rgb, carbon, 0.32)
    }
    if (columns[i] > yy + 3) rgb = mix(rgb, carbon, 0.36)
    const haze =
      0.38 * clamp((255 - y) / 226) +
      0.16 * clamp(1 - height * 6) +
      0.1 * periodic((u) => clamp(u / 550), x, y)
    rgb = mix(rgb, chalk, haze)
    const brightness = tooth * (1 + Math.min(1, height) * 1.5)
    for (let k = 0; k < 3; k++) rgb[k] += brightness
    const first = columns[i] + 1
    // Fill any exposed cliff face down to this scan line.
    for (let t = Math.min(first, yy); t <= yy; t++) {
      dot(i, t, rgb)
      visible[t * w + i] = a
    }
    columns[i] = yy
  }
}
// A steep face can project past the bottom edge between two scan lines.
for (let i = 0; i < w; i++) {
  const source = (columns[i] * w + i) * 3
  for (let j = columns[i] + 1; j < h; j++) pixels.copyWithin((j * w + i) * 3, source, source + 3)
}
// Sample the printed surface after projection and occlusion. x is in stations.
function elevation(x, y, spread = 2) {
  const col = Math.round((x * w) / stations)
  const row = Math.round(y * scale)
  let sum = 0
  for (let dx = -4; dx <= 4; dx++)
    for (let dy = -4; dy <= 4; dy++)
      sum += visible[(row + dy * spread) * w + ((col + dx * spread + w) % w)]
  return sum / 81
}
function pick(x, from, to, score) {
  let best = -Infinity
  let row = from
  for (let y = from; y <= to; y++) {
    const value = score(elevation(x, y), y)
    if (value > best) {
      best = value
      row = y
    }
  }
  return row
}
const anchors = Array.from({ length: stations }, (_, i) => {
  const x = i + 0.5
  return {
    peak: pick(x, 160, 360, (z) => z),
    // Leave space around a valley marker, even beneath an overhanging ridge.
    valley: pick(x, 174, 435, (z, y) =>
      -Math.abs(z + 0.12) - Math.abs(y - 330) / 1800 - Math.max(0, elevation(x, y, 12))),
  }
})

// Find a low-cost trail across the relief. Each column keeps the best approach
// to each row. Favour moderate grades, contour shelves and gentle turns.
function trail(i, start, end) {
  const steps = 16
  const rows = Array.from({ length: 108 }, (_, j) => 144 + j * 3)
  let previous = [{ y: start, z: elevation(i + 0.5, start), cost: 0, dy: 0, path: [] }]
  for (let j = 1; j <= steps; j++) {
    const t = j / steps
    // Ease into the pins and keep uphill bends clear of the labels above them.
    const distance = Math.min(j, steps - j)
    const pin = t < 0.5 ? start : end
    const choices = distance === 0
      ? [end]
      : rows.filter((y) => (distance > 5 || y >= pin - distance ** 2 - 2) && y <= pin + 6 * distance ** 2)
    const level = start * (1 - t) + end * t
    previous = choices.map((y) => {
      const z = elevation(i + 0.5 + t, y)
      const terrain = 2.5 * Math.abs(z) + ((y - level) / 200) ** 2
      let best = Infinity
      let via
      for (const p of previous) {
        const dy = y - p.y
        const cost = p.cost + terrain + ((z - p.z) * 3) ** 2 + (dy / 46) ** 2 + ((dy - p.dy) / 29) ** 2
        if (cost < best) {
          best = cost
          via = p
        }
      }
      return { y, z, cost: best, dy: y - via.y, path: [...via.path, y] }
    })
  }
  return previous[0].path.slice(0, -1)
}
// All four adjacent update combinations, including the wrap, are baked once.
const landmarks = anchors.map(({ peak, valley }, i) => {
  const next = anchors[(i + 1) % stations]
  function routes(y) {
    return { y, toPeak: trail(i, y, next.peak), toValley: trail(i, y, next.valley) }
  }
  return { peak: routes(peak), valley: routes(valley) }
})
function printMap(file, width) {
  const result = spawnSync(
    'ffmpeg',
    [
      '-loglevel', 'error', '-f', 'rawvideo', '-s', w + 'x' + h, '-pix_fmt', 'rgb24', '-i', '-',
      '-vf', 'scale=' + width + ':-2:flags=lanczos', '-frames:v', '1',
      '-c:v', 'libwebp', '-quality', '85', '-compression_level', '6', '-y', file,
    ],
    { input: pixels, windowsHide: true, maxBuffer: 8 * 1024 * 1024 },
  )
  if (result.status !== 0) throw Error(String(result.error || result.stderr))
}
printMap('src/ink/terrain.webp', w)
printMap('src/ink/terrain-mobile.webp', length)
writeFileSync('src/ink/terrain.json', '[\n' + landmarks.map((p) => '  ' + JSON.stringify(p)).join(',\n') + '\n]\n')
