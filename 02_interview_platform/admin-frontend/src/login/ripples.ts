import { smooth } from '../ink/render'
import { poolSize, type Stroke } from '../ink/spread'
import { frame, outline } from '../ink/shapes'

type Dab = { x: number; y: number; start: number; click: boolean; release?: number }
export type Contact = { stroke: Stroke; ctx: CanvasRenderingContext2D; dabs: Dab[] }

export function interact(mark: HTMLElement, layers: Contact[], wake: () => void) {
  const targets = [...layers].reverse()
  let active: HTMLCanvasElement | undefined

  function leave() {
    active?.style.removeProperty('--tilt')
    active = undefined
  }

  function respond(event: PointerEvent) {
    const click = event.type === 'pointerdown'
    if (click ? event.button !== 0 : event.pointerType === 'touch') return
    const box = mark.getBoundingClientRect()
    for (const { ctx: { canvas }, stroke, dabs } of targets) {
      // The transformed box and print share a centre. Undo the focus and hover
      // rotations so a drop travels with the dye under the pointer.
      const rect = canvas.getBoundingClientRect()
      const style = getComputedStyle(canvas)
      const scale = frame / (canvas.offsetWidth * (parseFloat(style.scale) || 1))
      const point = new DOMPoint(event.clientX - rect.left - rect.width / 2, event.clientY - rect.top - rect.height / 2)
      const rotation = new DOMMatrix(style.transform === 'none' ? undefined : style.transform)
      const local = rotation.rotate(parseFloat(style.rotate) || 0).inverse().transformPoint(point)
      const x = local.x * scale, y = local.y * scale
      const { radii } = outline(stroke.shape)
      const index = Math.round((1 + Math.atan2(y, x) / (2 * Math.PI)) * radii.length) % radii.length
      if (Math.hypot(x, y) > radii[index] + (active === canvas ? .15 : 0)) continue
      if (active !== canvas) leave()
      if (event.pointerType !== 'touch') {
        active = canvas
        const dx = (event.clientX - box.left - canvas.offsetLeft) * scale
        const dy = (event.clientY - box.top - canvas.offsetTop) * scale
        canvas.style.setProperty('--tilt', (stroke.bend * 5 + dx * 4 + dy * 3) + 'deg')
      }
      const start = performance.now()
      const last = dabs.at(-1)
      if (!click && last && (start - last.start < 90 || Math.hypot(x - last.x, y - last.y) < .14)) return
      if (click) for (const dab of dabs) dab.release ??= start
      if (dabs.length === 4) dabs.splice(dabs[0].click && !click ? 1 : 0, 1)
      dabs.push({ x, y, start, click })
      wake()
      return
    }
    leave()
  }

  mark.addEventListener('pointermove', respond)
  mark.addEventListener('pointerdown', respond)
  mark.addEventListener('pointerleave', leave)
  return () => {
    leave()
    mark.removeEventListener('pointermove', respond)
    mark.removeEventListener('pointerdown', respond)
    mark.removeEventListener('pointerleave', leave)
  }
}

// A small water field drives both renderers. RG displaces the brush, B carries
// water that lifts the dye, A is pigment compressed into the advancing bank.
export function wetPaper(dabs: Dab[], now: number, field: Uint8ClampedArray) {
  field.fill(0)
  for (let i = 0; i < field.length; i += 4) field[i] = field[i + 1] = 128
  for (let i = dabs.length - 1; i >= 0; i--) {
    const { x, y, start, click, release } = dabs[i]
    const t = Math.max(0, now - start) / (click ? 1700 : 800)
    const fade = release === undefined ? 1 : 1 - smooth((now - release) / 135)
    if (t >= 1 || !fade) {
      dabs.splice(i, 1)
      continue
    }
    const strength = (click ? 1 : .24) * fade * smooth(t / .08) * (1 - smooth((t - .16) / .84))
    const reach = t * (click ? 3.9 : 1.55)
    const width = click ? .27 : .21
    const swell = click ? .075 * Math.sin(t * 9) : 0
    for (let row = 0; row < poolSize; row++) {
      const v = ((row + .5) / poolSize - .5) * frame
      for (let col = 0; col < poolSize; col++) {
        const u = ((col + .5) / poolSize - .5) * frame
        const dx = u - x, dy = v - y
        const r = Math.sqrt(dx * dx + dy * dy)
        const front = (r - reach) / width
        const crest = Math.exp(-front * front)
        const wake = Math.exp(-.66 * (front + 1.55) ** 2)
        const echo = click ? Math.exp(-2.4 * (front + 2.85) ** 2) : 0
        const pool = Math.exp(-r * r / (click ? .48 : .13))
        const push = (.145 * crest - .075 * wake + .04 * echo) / (r + .08)
        const k = 4 * (row * poolSize + col)
        field[k] += 400 * strength * (dx * push + u * swell)
        field[k + 1] += 400 * strength * (dy * push + v * swell)
        field[k + 2] += 255 * strength * (.68 * wake + .41 * pool)
        field[k + 3] += 255 * strength * (crest + .57 * echo)
      }
    }
  }
  return dabs.length > 0
}
