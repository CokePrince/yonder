import { impressions } from './impressions'
import { useLayoutEffect, useRef, type CSSProperties } from 'react'
import { loadGrain } from './texture'
import WashWorker from './field.worker?worker&inline'
import { outline, frame, hitBox } from './shapes'
import type { Mark } from './marks'

export type Wash = Mark & {
  x: number
  y: number
  direction: number
  size: number
  share: number
  focus: number
}

// Reuse the two endpoints of each wash. Neither a change of rank nor a
// different confirmation share needs a new paint job.
export function Swatches({ washes, diameter }: { washes: Wash[]; diameter: number }) {
  const root = useRef<HTMLDivElement>(null)
  const cache = useRef(new Map<string, ImageData[]>())
  const paints = washes.map(({ tone, shape, direction }) => ({ tone, shape, direction }))
  const keys = paints.map((p) => JSON.stringify(p))
  const signature = keys.join('|')
  useLayoutEffect(() => {
    const node = root.current!
    const bank = cache.current
    const slots = node.querySelectorAll<HTMLElement>('.spot')
    function print(index: number, images: ImageData[]) {
      const slot = slots[index]
      if (slot.dataset.printed) return
      slot.querySelectorAll('canvas').forEach((el, i) => {
        el.width = images[i].width
        el.height = images[i].height
        el.getContext('2d')?.putImageData(images[i], 0, 0)
      })
      slot.dataset.printed = 'true'
    }
    const missing: number[] = []
    keys.forEach((key, i) => {
      const images = bank.get(key)
      if (!images) missing.push(i)
      else {
        bank.delete(key)
        bank.set(key, images)
        print(i, images)
      }
    })
    if (!missing.length) {
      node.dataset.pigment = 'ready'
      return
    }
    delete node.dataset.pigment
    let task: Worker | undefined
    let stale = false
    let timer: number
    function save(index: number, pair: ImageData[]) {
      bank.set(keys[index], pair)
      print(index, pair)
      while (bank.size > 10) bank.delete(bank.keys().next().value!)
    }
    void loadGrain().then((grain) => {
      if (stale) return
      let local = false
      function fallback() {
        if (local || stale) return
        local = true
        clearTimeout(timer)
        task?.terminate()
        let i = 0
        let rows = impressions(paints[missing[i]], grain, 352)
        function step() {
          if (stale) return
          const deadline = performance.now() + 7
          do {
            const result = rows.next()
            if (result.done) {
              save(missing[i], result.value)
              if (++i === missing.length) {
                node.dataset.pigment = 'ready'
                return
              }
              rows = impressions(paints[missing[i]], grain, 352)
            }
          } while (performance.now() < deadline)
          timer = window.setTimeout(step, 0)
        }
        step()
      }
      try {
        task = new WashWorker()
        task.onmessage = ({ data }: MessageEvent<ImageData[]>) => {
          if (stale || local) return
          clearTimeout(timer)
          missing.forEach((index, i) => save(index, data.slice(2 * i, 2 * i + 2)))
          node.dataset.pigment = 'ready'
          task?.terminate()
        }
        task.onerror = (e) => {
          e.preventDefault()
          fallback()
        }
        task.onmessageerror = fallback
        timer = window.setTimeout(fallback, 5000)
        task.postMessage({
          paints: missing.map((i) => paints[i]),
          grain,
          side: matchMedia('(pointer:coarse)').matches || navigator.hardwareConcurrency <= 4 ? 352 : 540,
        })
      } catch {
        fallback()
      }
    })
    return () => {
      stale = true
      clearTimeout(timer)
      task?.terminate()
    }
  }, [signature])
  return (
    <div
      className="pigments"
      aria-hidden
      ref={root}
      style={{ '--inset': (1 - hitBox / frame) * 50 + '%' } as CSSProperties}
    >
      {washes.map(({ x, y, tone, shape, size, share, focus }, i) => (
        <div
          key={keys[i]}
          className={'spot spot-' + i}
          data-shape={shape}
          style={
            {
              left: x + '%',
              top: y + '%',
              width: (diameter * frame) / 2 + '%',
              '--focus': size ? focus : 0,
              '--size': size,
              '--share': share,
              '--tone': tone,
              '--outline': outline(shape).clip,
            } as CSSProperties
          }
        >
          <div className="impression">
            <div className="bleed">
              <canvas />
            </div>
            <div className="precise">
              <canvas />
            </div>
          </div>
        </div>
      ))}
    </div>
  )
}
