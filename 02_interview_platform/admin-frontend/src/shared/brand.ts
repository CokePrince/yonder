import { teal } from './model'
export const palette = [
  ['水鸭青', teal],
  ['松绿', '#1e594a'],
  ['墨蓝', '#17384a'],
  ['黛蓝', '#1e3a8a'],
  ['远山紫', '#7e22ce'],
  ['胭脂红', '#be123c'],
  ['朱砂', '#c2410c'],
]

// Group neighbouring RGB values before taking a weighted mean. Transparent
// margins and white backgrounds should not outvote a small coloured mark.
function logoColor(pixels: Uint8ClampedArray) {
  const bins = new Map<number, { r: number; g: number; b: number; weight: number }>()
  for (let i = 0; i < pixels.length; i += 4) {
    const r = pixels[i],
      g = pixels[i + 1],
      b = pixels[i + 2],
      a = pixels[i + 3]
    const high = Math.max(r, g, b),
      low = Math.min(r, g, b)
    if (a < 100 || low > 224) continue
    const weight = a * (0.04 + (high - low) / 255)
    const key = (r >> 4) * 256 + (g >> 4) * 16 + (b >> 4)
    const bin = bins.get(key) ?? { r: 0, g: 0, b: 0, weight: 0 }
    bin.r += r * weight
    bin.g += g * weight
    bin.b += b * weight
    bin.weight += weight
    bins.set(key, bin)
  }
  const dominant = [...bins.values()].sort((a, b) => b.weight - a.weight)[0]
  if (!dominant) return ''
  const rgb = [dominant.r, dominant.g, dominant.b].map((c) => c / dominant.weight)
  // Keep the platform's white action labels legible on bright logos.
  const lightness = (scale: number) =>
    rgb.reduce((sum, c, i) => {
      const x = (c * scale) / 255
      return sum + [0.2126, 0.7152, 0.0722][i] * (x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4)
    }, 0)
  let scale = 1
  while (lightness(scale) > 0.18) scale *= 0.97
  return (
    '#' +
    rgb
      .map((c) =>
        Math.round(c * scale)
          .toString(16)
          .padStart(2, '0'),
      )
      .join('')
  )
}

// Match the platform's size, format and pixel limits. Only a small local
// rendition reaches the preview, even when the editor changes on each key.
export async function loadBrand(file: File, logo: boolean) {
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 5 * 1024 ** 2)
    throw Error('请选择不超过 5 MB 的 PNG、JPEG 或 WebP 图片')
  const bitmap = await createImageBitmap(file).catch(() => {
    throw Error('无法读取图片，请换一张试试')
  })
  try {
    if (bitmap.width * bitmap.height > 24_000_000) throw Error('图片不能超过 2400 万像素')
    const canvas = document.createElement('canvas')
    const scale = Math.min(1, 256 / Math.max(bitmap.width, bitmap.height))
    canvas.width = Math.max(1, Math.round(bitmap.width * scale))
    canvas.height = Math.max(1, Math.round(bitmap.height * scale))
    const ctx = canvas.getContext('2d')!
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
    const color = logo ? logoColor(ctx.getImageData(0, 0, canvas.width, canvas.height).data) : ''
    return { image: canvas.toDataURL('image/webp', 0.92), color }
  } finally {
    bitmap.close()
  }
}
