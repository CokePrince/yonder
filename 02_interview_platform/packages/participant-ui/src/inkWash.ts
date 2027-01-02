/**
 * Ink Wash Renderer and Palette Derivation for Yuanjian (远见).
 * Generates authored geometry, multi-scale fractal displacement, capillary edge drying,
 * and 11-tier physical pigment lookups natively for mountain illustrations.
 */

export type InkWashOptions = {
  palette?: string | string[]
  ink?: number    // 0.55 - 1.4, default 1
  bleed?: number  // 0 - 2, default 1
  grain?: number  // 0 - 2, default 1
  seed?: number   // default 29
  id?: string
  layer?: 'all' | 'valley' | 'slope' | 'ridge'
}

export const INK_PAPER_DEFAULT = '#f7f6f1'

export const INK_PRESET_PALETTES: Record<string, string[]> = {
  teal: [
    INK_PAPER_DEFAULT,
    '#dbe6dc',
    '#bfd4c8',
    '#9cbdae',
    '#7ba595',
    '#598b7b',
    '#3d7465',
    '#296253',
    '#174e41',
    '#0b3e33',
    '#032d25',
  ],
  soot: [
    INK_PAPER_DEFAULT,
    '#e3e3dc',
    '#c8c9c0',
    '#b0b0a6',
    '#96988f',
    '#7b7e75',
    '#666960',
    '#53564e',
    '#42453f',
    '#323530',
    '#20231f',
  ],
  indigo: [
    INK_PAPER_DEFAULT,
    '#dde4e7',
    '#c3d1d9',
    '#a3b8c6',
    '#849eaf',
    '#66899d',
    '#4a738a',
    '#365f77',
    '#244e69',
    '#163d57',
    '#0a2940',
  ],
}

// ---------------------------------------------------------------------------
// Color helpers for dynamic palette derivation
// ---------------------------------------------------------------------------

function hexToRgb(hexColor: string): [number, number, number] {
  let hex = hexColor.replace('#', '').trim()
  if (hex.length === 3) {
    hex = hex.split('').map(c => c + c).join('')
  }
  const n = parseInt(hex, 16)
  if (isNaN(n) || hex.length !== 6) return [30, 89, 74] // Default teal
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}

function rgbToHex(r: number, g: number, b: number): string {
  const clamp = (v: number) => Math.max(0, Math.min(255, Math.round(v)))
  return `#${[clamp(r), clamp(g), clamp(b)].map(x => x.toString(16).padStart(2, '0')).join('')}`
}

function rgbToHsl(r: number, g: number, b: number): [number, number, number] {
  const rNorm = r / 255
  const gNorm = g / 255
  const bNorm = b / 255
  const max = Math.max(rNorm, gNorm, bNorm)
  const min = Math.min(rNorm, gNorm, bNorm)
  let h = 0
  let s = 0
  const l = (max + min) / 2

  if (max !== min) {
    const d = max - min
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min)
    switch (max) {
      case rNorm:
        h = (gNorm - bNorm) / d + (gNorm < bNorm ? 6 : 0)
        break
      case gNorm:
        h = (bNorm - rNorm) / d + 2
        break
      case bNorm:
        h = (rNorm - gNorm) / d + 4
        break
    }
    h = h * 60
  }
  return [Math.round(h), s, l]
}

function hslToRgb(h: number, s: number, l: number): [number, number, number] {
  if (s === 0) {
    const val = Math.round(l * 255)
    return [val, val, val]
  }
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s
  const p = 2 * l - q
  const hNorm = h / 360

  const hue2rgb = (pVal: number, qVal: number, t: number) => {
    let tNorm = t
    if (tNorm < 0) tNorm += 1
    if (tNorm > 1) tNorm -= 1
    if (tNorm < 1 / 6) return pVal + (qVal - pVal) * 6 * tNorm
    if (tNorm < 1 / 2) return qVal
    if (tNorm < 2 / 3) return pVal + (qVal - pVal) * (2 / 3 - tNorm) * 6
    return pVal
  }

  return [
    Math.round(hue2rgb(p, q, hNorm + 1 / 3) * 255),
    Math.round(hue2rgb(p, q, hNorm) * 255),
    Math.round(hue2rgb(p, q, hNorm - 1 / 3) * 255),
  ]
}

function hslToHex(h: number, s: number, l: number): string {
  const [r, g, b] = hslToRgb(h, s, l)
  return rgbToHex(r, g, b)
}

/**
 * Derives an 11-tier physical ink pigment palette matching traditional Chinese ink wash
 * for any given primary theme color hex code.
 */
export function deriveInkPalette(primaryHex: string, paperColor = INK_PAPER_DEFAULT): string[] {
  const hex = (primaryHex || '').trim().toLowerCase()
  if (hex === '#1e594a' || hex === '#1e5749') {
    return [paperColor, ...INK_PRESET_PALETTES.teal.slice(1)]
  }
  if (hex === '#334155' || hex === '#20231f') {
    return [paperColor, ...INK_PRESET_PALETTES.soot.slice(1)]
  }
  if (hex === '#1e3a8a') {
    return [paperColor, ...INK_PRESET_PALETTES.indigo.slice(1)]
  }

  const [r, g, b] = hexToRgb(primaryHex)
  const [h, s] = rgbToHsl(r, g, b)

  // 11 tiers:
  // 0: Paper ground
  // 1 - 5: Water wash layers (L: 0.88 down to 0.45, soft saturation)
  // 6 - 8: Core ink body (L: 0.35 down to 0.20, rich and true hue)
  // 9 - 10: Concentrated pool and charred ink bottom (L: 0.14 down to 0.08)
  const lTargets = [0.957, 0.88, 0.79, 0.68, 0.57, 0.45, 0.35, 0.27, 0.20, 0.14, 0.09]
  const sFactors = [0.27, 0.35, 0.40, 0.42, 0.45, 0.52, 0.68, 0.82, 0.95, 1.05, 1.15]

  const result = [paperColor]
  for (let i = 1; i <= 10; i++) {
    const tierL = lTargets[i]
    const tierS = Math.min(1, Math.max(0.12, s * sFactors[i]))
    result.push(hslToHex(h, tierS, tierL))
  }
  return result
}

// ---------------------------------------------------------------------------
// SVG Curve, Fractal Noise, and Mountain Geometry Engine
// ---------------------------------------------------------------------------

const WIDTH = 464
const HEIGHT = 600

const clamp = (n: number, a: number, b: number) => Math.max(a, Math.min(b, n))
const num = (n: number) => (+n.toFixed(3)).toString()
const safe = (text: string) =>
  String(text).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' }[c] || c))

function randomField(seed: number) {
  const hash = (i: number) => {
    let h = Math.imul(i ^ seed, 0x45d9f3b)
    h = Math.imul(h ^ (h >>> 16), 0x45d9f3b)
    return (((h ^ (h >>> 16)) >>> 0) / 4294967295) * 2 - 1
  }
  return (x: number) => {
    const i = Math.floor(x)
    const f = x - i
    const u = f * f * (3 - 2 * f)
    return hash(i) * (1 - u) + hash(i + 1) * u
  }
}

function sampledCurve(points: [number, number][]): [number, number][] {
  const path: [number, number][] = []
  for (let i = 0; i < points.length - 1; i++) {
    const p0 = points[Math.max(0, i - 1)]
    const p1 = points[i]
    const p2 = points[i + 1]
    const p3 = points[Math.min(i + 2, points.length - 1)]
    const n = Math.max(2, Math.ceil(Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) / 1.1))
    for (let j = 0; j < n; j++) {
      const t = j / n
      const pt: [number, number] = [
        0.5 * (2 * p1[0] + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t * t + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t * t * t),
        0.5 * (2 * p1[1] + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t * t + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t * t * t),
      ]
      path.push(pt)
    }
  }
  path.push(points[points.length - 1])
  return path
}

function tideCurve(
  samples: [number, number][],
  seed: number,
  amount: number,
  spread: number | ((x: number, y: number) => number),
  pass: number
): string {
  const base = randomField(seed)
  const separate = randomField(seed + 891 + pass * 37)
  let distance = 0
  return samples
    .map(([x, y], i) => {
      const prev = samples[Math.max(0, i - 1)]
      distance += Math.hypot(x - prev[0], y - prev[1])
      const ahead = samples[Math.min(samples.length - 1, i + 7)]
      const behind = samples[Math.max(0, i - 7)]
      const dx = ahead[0] - behind[0]
      const dy = ahead[1] - behind[1]
      const len = Math.hypot(dx, dy) || 1
      const rough = 2.7 * base(distance / 12) + 1.8 * base(distance / 5.2 + 60) + 1.25 * base(distance / 2.4 + 90) + 0.8 * base(distance / 0.98 + 40)
      const width = typeof spread === 'function' ? spread(x, y) : spread
      const expand = width * (0.84 + 0.5 * separate(distance / 29) + 0.22 * separate(distance / 6))
      const shift = amount * (rough + expand + (0.75 + Math.abs(width) * 0.14) * separate(distance / 3.2))
      return (i ? 'L' : 'M') + num(x + (dy / len) * shift) + ' ' + num(y - (dx / len) * shift)
    })
    .join('')
}

/**
 * Renders the mountain ink background SVG string with the specified palette and options.
 */
export function renderInkMountainSvg(
  paletteInput: string | string[] = 'teal',
  options: InkWashOptions = {}
): string {
  let palette: string[]
  if (Array.isArray(paletteInput) && paletteInput.length >= 11) {
    palette = paletteInput
  } else if (typeof paletteInput === 'string' && INK_PRESET_PALETTES[paletteInput]) {
    palette = INK_PRESET_PALETTES[paletteInput]
  } else if (typeof paletteInput === 'string' && paletteInput.startsWith('#')) {
    palette = deriveInkPalette(paletteInput)
  } else {
    palette = INK_PRESET_PALETTES.teal
  }

  const selectedLayer = options.layer || 'all'
  const isLayer = selectedLayer !== 'all'

  const ink = clamp(options.ink ?? 1, 0.55, 1.4)
  const wet = clamp(options.bleed ?? 1, 0, 2)
  const grain = clamp(options.grain ?? 1, 0, 2)
  const seed = Math.round(clamp(options.seed ?? 29, 1, 9999))

  const prefix = 'iw' + String(options.id || selectedLayer || 'start').replace(/[^a-z0-9_-]/gi, '') + '-'
  const defs: string[] = []
  const ref = (name: string) => `url(#${prefix}${name})`
  const id = (name: string) => prefix + name

  const gradient = (type: string, name: string, attrs: string, stops: [number, number][]) => {
    defs.push(
      `<${type} id="${id(name)}" gradientUnits="userSpaceOnUse" ${attrs}>` +
        stops.map(([offset, opacity]) => `<stop offset="${offset}" stop-color="white" stop-opacity="${num(opacity)}"/>`).join('') +
        `</${type}>`
    )
    return ref(name)
  }

  const linear = (name: string, x1: number, y1: number, x2: number, y2: number, stops: [number, number][]) =>
    gradient('linearGradient', name, `x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"`, stops)

  const radial = (name: string, x: number, y: number, rx: number, ry: number, a: number) =>
    gradient(
      'radialGradient',
      name,
      `cx="0" cy="0" r="1" gradientTransform="translate(${x} ${y}) scale(${rx} ${ry})"`,
      [
        [0, a],
        [0.35, a * 0.88],
        [0.68, a * 0.46],
        [0.86, a * 0.15],
        [1, 0],
      ]
    )

  const shape = (d: string, fill: string, attrs = '') => `<path d="${safe(d)}" fill="${fill}" ${attrs}/>`
  const rect = (fill: string) => `<rect x="-10" y="-10" width="484" height="620" fill="${fill}"/>`
  const clip = (name: string, d: string) => {
    defs.push(`<clipPath id="${id(name)}">${shape(d, 'white', 'clip-rule="evenodd"')}</clipPath>`)
    return ref(name)
  }
  const mask = (name: string, body: string) => {
    defs.push(`<mask id="${id(name)}" maskUnits="userSpaceOnUse" x="-20" y="-20" width="504" height="640">${body}</mask>`)
    return ref(name)
  }
  const fx = (name: string, content: string) => {
    defs.push(
      `<filter id="${id(name)}" filterUnits="userSpaceOnUse" x="-12" y="-12" width="488" height="624" color-interpolation-filters="sRGB">${content}</filter>`
    )
    return ref(name)
  }

  const seep = fx(
    'wick',
    `<feTurbulence type="fractalNoise" baseFrequency=".058 .075" numOctaves="3" seed="${seed}" result="n"/><feDisplacementMap in="SourceGraphic" in2="n" scale="${num(
      wet * 7
    )}" xChannelSelector="R" yChannelSelector="G"/>`
  )
  const washWarp = fx(
    'water',
    `<feTurbulence type="fractalNoise" baseFrequency=".019 .027" numOctaves="3" seed="${
      seed + 9
    }" result="n"/><feDisplacementMap in="SourceGraphic" in2="n" scale="${num(wet * 18)}" xChannelSelector="R" yChannelSelector="G"/>`
  )

  const washes: string[] = []

  fx('soft-light', '<feGaussianBlur stdDeviation="19"/>')
  const lift = (name: string, x: number, y: number, rx: number, ry: number, alpha: number) => {
    const white = radial(name, x, y, rx, ry, alpha)
    defs[defs.length - 1] = defs[defs.length - 1].replaceAll('stop-color="white"', 'stop-color="black"')
    return rect(white)
  }

  // 1. back (valley mist)
  const back = 'M-10 249 C42 261 126 289 181 305 C127 334 55 398 14 492 L-10 526Z'
  const leftFade = mask(
    'valley-mist',
    rect(
      linear('valley-depth', 0, 353, 0, 500, [
        [0, 1],
        [0.4, 0.79],
        [0.8, 0.32],
        [1, 0],
      ])
    )
  )
  const backWash = `<g mask="${leftFade}">${shape(back, radial('distant-wash', -25, 365, 211, 170, 0.106))}</g>`

  // 2. far (long arc)
  const far = 'M164 376 C202 338 244 278 285 246 C354 194 442 141 461 31 Q465 14 468 -3 L485 -8 L485 584 L40 584Z'
  const farFoot = mask(
    'far-mist',
    rect(
      linear('far-depth', 0, 283, 0, 548, [
        [0, 1],
        [0.3, 0.96],
        [0.52, 0.7],
        [0.69, 0.31],
        [0.88, 0.065],
        [1, 0],
      ])
    )
  )
  const slope = linear('far-pigment', 202, 316, 447, 160, [
    [0, 0.07],
    [0.19, 0.11],
    [0.35, 0.26],
    [0.52, 0.44],
    [0.69, 0.58],
    [0.84, 0.68],
    [1, 0.68],
  ])
  const farDark = radial('far-pool', 386, 157, 101, 112, 0.5)
  const farMist = mask(
    'summit-light',
    rect('white') + `<ellipse cx="460" cy="47" rx="46" ry="74" fill="black" opacity=".16" filter="${ref('soft-light')}"/>`
  )
  const farWash = `<g clip-path="${clip('long-arc', far)}"><g mask="${farFoot}"><g mask="${farMist}">${rect(slope)}${rect(farDark)}</g></g></g>`

  // 3. fore (mid ridge)
  const fore =
    'M10 513 C28 459 66 413 112 389 C145 372 163 365 182 359 C204 351 213 352 225 355 Q280 379 350 358 L478 267 L478 580 L-12 580Z'
  const under = linear('thin-wash', 177, 343, 157, 516, [
    [0, 0.32],
    [0.32, 0.25],
    [0.62, 0.15],
    [0.86, 0.04],
    [1, 0],
  ])
  const midWash = shape(fore, under) + shape(fore, radial('left-wick', 126, 419, 68, 64, 0.15))

  // 4. near (capillary ridge with dark ink)
  const ridge = sampledCurve([
    [115, 455],
    [127, 413],
    [136, 389],
    [148, 364],
    [166, 355],
    [182, 350],
    [190, 355],
    [209, 347],
    [244, 340],
    [258, 345],
    [279, 351],
    [298, 349],
    [314, 336],
    [338, 324],
    [348, 297],
    [360, 271],
    [383, 255],
    [399, 250],
    [417, 235],
    [443, 219],
    [475, 204],
  ])

  const bandMask = mask(
    'ridge-fade',
    rect(
      linear('side-feather', 103, 439, 153, 398, [
        [0, 0],
        [0.28, 0.08],
        [0.64, 0.58],
        [1, 1],
      ])
    )
  )
  const skirt = linear('skirt', 199, 340, 163, 525, [
    [0, 0.41],
    [0.18, 0.32],
    [0.42, 0.22],
    [0.65, 0.12],
    [0.87, 0.045],
    [1, 0],
  ])
  const main = linear('heart', 211, 346, 177, 515, [
    [0, 0.75],
    [0.15, 0.66],
    [0.29, 0.5],
    [0.46, 0.41],
    [0.62, 0.28],
    [0.79, 0.12],
    [1, 0],
  ])
  const edgePool = linear('lip', 216, 347, 194, 473, [
    [0, 0.6],
    [0.22, 0.56],
    [0.55, 0.29],
    [0.85, 0.07],
    [1, 0],
  ])

  function band(spreadVal: number, passIndex: number, fillGrad: string, opacity = 1) {
    const d =
      tideCurve(
        ridge,
        seed,
        wet,
        (x: number) =>
          spreadVal *
          (0.14 +
            0.89 * Math.exp(-((x - 181) ** 2) / 530) +
            1.64 * Math.exp(-((x - 303) ** 2) / 1350) +
            0.72 * Math.exp(-((x - 377) ** 2) / 910)),
        passIndex
      ) + ' L492 620 L-18 620Z'
    return shape(d, fillGrad, `opacity="${opacity}"`)
  }

  const sponge = fx(
    'wet-margin',
    `<feGaussianBlur stdDeviation="1.2" result="soft"/><feTurbulence type="fractalNoise" baseFrequency=".17 .19" numOctaves="3" seed="${
      seed + 22
    }" result="capillaries"/><feDisplacementMap in="soft" in2="capillaries" scale="${num(
      8 * wet
    )}" xChannelSelector="R" yChannelSelector="G"/>`
  )
  const near =
    `<g filter="${sponge}">${band(14, 1, skirt, 0.5)}${band(7.3, 2, skirt, 0.48)}${band(2.8, 3, skirt, 0.43)}</g>` +
    band(0, 4, main) +
    band(-2.1, 5, edgePool, 0.27)

  const foot =
    'M95 406 C137 387 189 409 228 436 S329 461 403 415 L480 394 L480 542 Q446 558 417 548 T350 557 Q324 569 298 554 T251 532 Q231 524 207 512 T150 495 Q116 492 96 469Z'
  const footWash = `<g filter="${washWarp}">${shape(foot, radial('foot-glaze', 289, 452, 198, 129, 0.09))}</g>`
  const nearWash = `<g mask="${bandMask}"><g filter="${seep}">${near}</g></g>`

  const rim =
    tideCurve(ridge, seed, wet, 0.2, 4) +
    ' L490 610 L-10 610Z ' +
    tideCurve(ridge, seed, wet, -5, 4) +
    ' L490 610 L-10 610Z'
  const rimWash = `<g mask="${bandMask}" filter="${seep}">${shape(rim, 'white', 'fill-rule="evenodd" opacity=".18"')}</g>`

  const deep = radial('ridge-pool', 343, 315, 119, 83, 0.48)
  const deepWash = `<g clip-path="${clip('wet-side', tideCurve(ridge, seed, wet, -3, 4) + ' L490 610 L-10 610Z')}">${rect(deep)}</g>`

  const lower = mask(
    'evaporation',
    rect(
      linear('evaporation-depth', 0, 324, 0, 597, [
        [0, 1],
        [0.1, 0.97],
        [0.21, 0.91],
        [0.3, 0.84],
        [0.39, 0.77],
        [0.49, 0.73],
        [0.59, 0.72],
        [0.7, 0.64],
        [0.82, 0.44],
        [0.91, 0.26],
        [1, 0],
      ])
    )
  )

  const absorb = mask(
    'wicking',
    rect('white') + lift('clear-right', 490, 483, 135, 163, 0.54) + lift('clear-left', 205, 418, 61, 83, 0.24)
  )
  const lightFoot = rect(radial('mist-residue', 323, 518, 161, 86, 0.053))

  const activeWashes: string[] = []
  let hasBack = false
  let hasLightFoot = false

  if (selectedLayer === 'valley') {
    hasBack = true
    activeWashes.push(`<g opacity=".24">${midWash}</g>`)
  } else if (selectedLayer === 'slope') {
    activeWashes.push(farWash)
  } else if (selectedLayer === 'ridge') {
    hasLightFoot = true
    activeWashes.push(footWash, nearWash, rimWash, deepWash)
  } else {
    // 'all'
    hasBack = true
    hasLightFoot = true
    activeWashes.push(farWash, midWash, footWash, nearWash, rimWash, deepWash)
  }

  const inner = `<g mask="${absorb}">${activeWashes.join('')}</g>`
  if (hasBack) {
    washes.push(backWash)
  }
  washes.push(`<g mask="${lower}">${inner}</g>${hasLightFoot ? lightFoot : ''}`)

  // Grayscale underpainting concentration modulation
  const noise = (frequency: string, octaves: number, s: number, res: string) =>
    `<feTurbulence type="fractalNoise" baseFrequency="${frequency}" numOctaves="${octaves}" seed="${s}" result="${res}"/>`
  const arithmetic = (a: string, b: string, k1: number, k2: number, k3: number, k4: number, res: string) =>
    `<feComposite in="${a}" in2="${b}" operator="arithmetic" k1="${num(k1)}" k2="${num(k2)}" k3="${num(k3)}" k4="${num(
      k4
    )}" result="${res}"/>`
  const mono = (input: string, res: string) =>
    `<feColorMatrix in="${input}" type="matrix" values="1 0 0 0 0  1 0 0 0 0  1 0 0 0 0  0 0 0 0 1" result="${res}"/>`

  function modulation(source: string, freq: string, n: number, s: number, amp: number, label: string) {
    return noise(freq, n, s, label + 'raw') + mono(label + 'raw', label + 'noise') + arithmetic(source, label + 'noise', amp, 1 - amp * 0.5, 0, 0, label)
  }

  const table = ['R', 'G', 'B']
    .map(
      (channel, i) =>
        `<feFunc${channel} type="table" tableValues="${palette
          .map(color => num(parseInt(color.slice(1 + 2 * i, 3 + 2 * i), 16) / 255))
          .join(' ')}"/>`
    )
    .join('')

  const veins = Array.from({ length: 96 }, (_, i) => {
    const v = i / 95
    const peak = (at: number, w: number) => Math.exp(-(((v - at) / w) ** 2))
    return num(0.5 + 0.32 * peak(0.455, 0.016) - 0.14 * peak(0.478, 0.023) + 0.22 * peak(0.56, 0.013) - 0.08 * peak(0.58, 0.024))
  }).join(' ')

  const capillary =
    noise('.032 .042', 3, seed + 26, 'water-field') +
    noise('.073 .089', 3, seed + 24, 'wick-field') +
    '<feDisplacementMap in="water-field" in2="wick-field" scale="14" xChannelSelector="R" yChannelSelector="G" result="wicked"/>' +
    mono('wicked', 'levels') +
    '<feComponentTransfer in="levels" result="fronts">' +
    ['R', 'G', 'B'].map(c => `<feFunc${c} type="table" tableValues="${veins}"/>`).join('') +
    '</feComponentTransfer>' +
    arithmetic('tooth', 'fronts', 0.18 * wet, 1 - 0.09 * wet, 0, 0, 'pigment-field')

  const alphaFunc = isLayer
    ? '<feFuncA type="table" tableValues="0 0.25 0.5 0.7 0.85 0.95 1 1 1 1 1"/>'
    : '<feFuncA type="linear" slope="0" intercept="1"/>'

  const pigment = fx(
    'pigment',
    modulation('SourceGraphic', '.014 .023', 4, seed + 3, 0.16 * wet, 'cloud') +
      modulation('cloud', '.072 .085', 3, seed + 5, 0.13 * grain, 'bloom') +
      modulation('bloom', '.39 .49', 2, seed + 6, 0.245 * grain, 'silt') +
      modulation('silt', '.81 .65', 1, seed + 2, 0.2 * grain, 'tooth') +
      capillary +
      `<feComponentTransfer in="pigment-field"><feFuncR type="linear" slope="${num(ink)}"/><feFuncG type="linear" slope="${num(
        ink
      )}"/><feFuncB type="linear" slope="${num(ink)}"/></feComponentTransfer>` +
      `<feComponentTransfer>${table}${alphaFunc}</feComponentTransfer>`
  )

  const paperFx = fx(
    'paper',
    noise('.47 .63', 2, seed + 17, 'fibre') +
      mono('fibre', 'fibremono') +
      noise('.025 .016', 3, seed + 4, 'size') +
      mono('size', 'sizemono') +
      arithmetic('fibremono', 'sizemono', 0, 0.65, 0.35, 0, 'surface') +
      '<feComponentTransfer in="surface"><feFuncA type="linear" slope="0" intercept="1"/></feComponentTransfer>'
  )

  const bgFill = isLayer ? '' : rect('black')
  const paperOverlay = isLayer
    ? ''
    : `<rect width="464" height="600" fill="gray" filter="${paperFx}" opacity=".012" style="mix-blend-mode:multiply"/>`

  return (
    `<svg xmlns="http://www.w3.org/2000/svg" width="${WIDTH}" height="${HEIGHT}" viewBox="0 0 ${WIDTH} ${HEIGHT}" role="img" aria-label="山峦 · 水墨背景">` +
    `<title>山峦 · 水墨背景</title>` +
    `<defs>${defs.join('')}</defs>` +
    `<g filter="${pigment}">${bgFill}${washes.join('')}</g>` +
    paperOverlay +
    `</svg>`
  )
}

export function getInkMountainDataUri(primaryHex: string, paperColor = INK_PAPER_DEFAULT, layer: InkWashOptions['layer'] = 'all'): string {
  const palette = deriveInkPalette(primaryHex, paperColor)
  const svg = renderInkMountainSvg(palette, { id: 'theme', layer })
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}
