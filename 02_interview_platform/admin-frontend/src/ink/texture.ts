import { sh, sw } from './render'
import texture from './ink.webp'

// Reuse the pigment scan only. Text, names and identifiers stay on the main thread.
let grain: Promise<Uint8ClampedArray | undefined> | undefined

// Decode once, on demand. Restoring a session can skip this work entirely.
export function loadGrain() {
  return (grain ??= readGrain())
}

async function readGrain() {
  try {
    const sample = new Image()
    sample.src = texture
    await sample.decode()
    const sheet = document.createElement('canvas')
    sheet.width = sw
    sheet.height = sh
    const ctx = sheet.getContext('2d')!
    ctx.drawImage(sample, 0, 0, sw, sh)
    const pixels = ctx.getImageData(0, 0, sw, sh).data
    const grey = new Uint8ClampedArray(sw * sh)
    for (let i = 0; i < grey.length; i++) grey[i] = pixels[4 * i + 1]
    return grey
  } catch {
    return undefined
  }
}
