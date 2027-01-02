import { impressions } from '../ink/impressions'
import { poolSize, spread, strokeTime, type Stroke, type Spread } from '../ink/spread'
import { spreadGL } from '../ink/spreadGL'
import { soak } from '../ink/soak'
import { loadGrain } from '../ink/texture'
import { interact, wetPaper, type Contact } from './ripples'

export const prints = [
  { name: 'petal', shape: 'pill', root: [83.33, 76.32], bend: -1, delay: 135, tone: '#19384b', direction: .77 },
  { name: 'bloom', shape: 'cookie6', root: [22.73, 70.56], bend: 1, delay: 0, tone: '#009e8f', direction: 2.42 },
  { name: 'seed', shape: 'oval', root: [73.81, 10.32], bend: 1, delay: 290, tone: '#ff673b', direction: -.58 },
] as const satisfies readonly (Stroke & { name: string })[]

const duration = strokeTime + Math.max(...prints.map(p => p.delay))

function paint(ctx: CanvasRenderingContext2D, image: ImageData) {
  if (ctx.canvas.width !== image.width) ctx.canvas.width = ctx.canvas.height = image.width
  ctx.putImageData(image, 0, 0)
}

export function growInk(mark: HTMLElement, scan: boolean) {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)')
  const layers = prints.map((stroke): Contact & {
    side: number; preview: number; settled: boolean; dry?: ImageData; wet?: ImageData
  } => {
    const canvas = mark.querySelector<HTMLCanvasElement>('.' + stroke.name)!
    const ctx = canvas.getContext('2d')!
    const side = Math.min(960, Math.max(260, Math.round(canvas.clientWidth * Math.max(1.35, devicePixelRatio))))
    const preview = Math.min(208, Math.max(112, Math.round(side * .25)))
    return { stroke, ctx, side, preview, dabs: [], settled: false }
  })
  const pool = new Uint8ClampedArray(4 * poolSize * poolSize)
  let cancelled = false
  let frame = 0
  let timer = 0
  let gpu: ReturnType<typeof spreadGL>
  let start: number | undefined
  let grain: Uint8ClampedArray | undefined

  // Keep the software frames small, then fill in the fine paper texture
  // a few rows at a time so typing doesn't stall on the last three frames.
  function* refine() {
    for (const layer of layers) {
      const { ctx, stroke, side } = layer
      if (ctx.canvas.width === side) continue
      const [image] = yield* impressions(stroke, grain, side, spread(stroke, duration))
      layer.dry = image
      paint(ctx, image)
    }
  }
  function complete() {
    const rows = refine()
    function step() {
      const deadline = performance.now() + 6
      do {
        if (rows.next().done) {
          mark.dataset.pigment = 'ready'
          return
        }
      } while (performance.now() < deadline)
      timer = window.setTimeout(step, 0)
    }
    step()
  }
  function previewFrame(stroke: Stroke, state: Spread, side: number) {
    const rows = impressions(stroke, grain, side, state)
    let result = rows.next()
    while (!result.done) result = rows.next()
    return result.value[0]
  }
  function tick(now: number) {
    frame = 0
    start ??= now
    const ms = reduced.matches ? duration : Math.min(duration, now - start)
    if (gpu?.lost()) {
      gpu.dispose()
      gpu = undefined
      mark.dataset.renderer = 'canvas'
    }
    for (const layer of layers) {
      const { ctx, stroke, dabs } = layer
      if (reduced.matches) dabs.length = 0
      if (ms < stroke.delay || (layer.settled && !dabs.length)) continue
      const state = spread(stroke, ms)
      const wet = dabs.length && wetPaper(dabs, now, pool) ? pool : undefined
      layer.settled = state.t === 1 && !wet
      if (gpu) gpu.draw(ctx, stroke, state, wet)
      else {
        const base = layer.dry ?? previewFrame(stroke, state, layer.preview)
        if (wet) {
          if (layer.wet?.width !== base.width) layer.wet = new ImageData(base.width, base.height)
          paint(ctx, soak(base, wet, layer.wet))
        } else paint(ctx, base)
      }
    }
    if (layers.every(layer => layer.settled)) complete()
    else frame = requestAnimationFrame(tick)
  }
  function wake() {
    clearTimeout(timer)
    if (!frame) frame = requestAnimationFrame(tick)
  }
  let detach: (() => void) | undefined
  async function mount() {
    if (scan) {
      // A slow request should not leave the page blank. The procedural
      // pigment can carry the entire stroke without swapping materials.
      grain = await Promise.race([
        loadGrain(),
        new Promise<undefined>(resolve => { timer = window.setTimeout(resolve, 400) }),
      ])
      clearTimeout(timer)
    }
    if (cancelled) return
    try {
      gpu = spreadGL(Math.max(...layers.map(l => l.side)), grain)
    } catch (e) {
      console.warn('Using Canvas for ink', e)
    }
    mark.dataset.renderer = gpu ? 'webgl2' : 'canvas'
    if (gpu) for (const { ctx, side } of layers) ctx.canvas.width = ctx.canvas.height = side
    detach = interact(mark, layers, wake)
    reduced.addEventListener('change', wake)
    wake()
  }
  void mount()
  return () => {
    cancelled = true
    detach?.()
    cancelAnimationFrame(frame)
    clearTimeout(timer)
    gpu?.dispose()
    reduced.removeEventListener('change', wake)
  }
}
