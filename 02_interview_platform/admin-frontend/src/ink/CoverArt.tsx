import { useEffect, useRef, type CSSProperties } from 'react'
import { impressions, type Paint } from './impressions'
import { frame, hitBox, outline, type Shape } from './shapes'
import { loadGrain } from './texture'
import texture from './ink.webp'
import { palettes } from '../model'

// Each cover has one print. Keep its contour visible until the ink is ready.
const editions: [Shape, number, 'main' | 'ink' | 'accent', number, number, number][] = [
  ['cookie6', -2.5, 'main', 62, 65, -16],
  ['triangle', -0.65, 'ink', 42, 75, 14],
  ['pill', -1.6, 'main', 55, 83, -34],
  ['flower', -0.5, 'accent', 44, 61, -17],
  ['diamond', -2.3, 'main', 62, 71, -16],
  ['clover4', -2, 'ink', 53, 66, 19],
]
const cache = new Map<string, Promise<ImageData>>()
let queue = Promise.resolve()
function ink(paint: Paint) {
  const key = paint.tone + paint.shape
  let image = cache.get(key)
  if (!image) {
    image = queue.then(async () => {
      const rows = impressions(paint, await loadGrain(), 252)
      let deadline = performance.now() + 6
      for (;;) {
        const next = rows.next()
        if (next.done) return next.value[0]
        if (performance.now() > deadline) {
          await new Promise<void>((resolve) => setTimeout(resolve, 0))
          deadline = performance.now() + 6
        }
      }
    })
    queue = image.then(
      () => {},
      () => {
        cache.delete(key)
      },
    )
    cache.set(key, image)
  }
  return image
}

export function CoverArt({ variant, palette }: { variant: number; palette: number }) {
  const ref = useRef<HTMLSpanElement>(null)
  const [shape, direction, color, x, width, angle] = editions[variant]
  const tone = palettes[palette][color]
  useEffect(() => {
    const node = ref.current!
    const canvas = node.querySelector('canvas')!
    delete node.dataset.ready
    let disposed = false
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries.some((e) => e.isIntersecting)) return
        observer.disconnect()
        void ink({ shape, direction, tone })
          .then((image) => {
            if (disposed) return
            canvas.width = image.width
            canvas.height = image.height
            const ctx = canvas.getContext('2d')
            if (!ctx) return
            ctx.putImageData(image, 0, 0)
            node.dataset.ready = ''
          })
          .catch(() => {}) // Retain the contour when canvas is unavailable.
      },
      { rootMargin: '180px' },
    )
    observer.observe(node)
    return () => {
      disposed = true
      observer.disconnect()
    }
  }, [shape, direction, tone])
  return (
    <span className="volume-art" aria-hidden>
      <span
        ref={ref}
        className="book-wash"
        style={
          {
            left: x + '%',
            width: (width * frame) / 2 + '%',
            transform: `translate(-50%,-50%) rotate(${angle}deg)`,
            '--surface': tone,
            '--paper-grain': `url("${texture}")`,
            '--cut': outline(shape).clip,
            '--edge': (1 - hitBox / frame) * 50 + '%',
          } as CSSProperties
        }
      >
        <canvas />
      </span>
    </span>
  )
}
