import { impressions, type Paint } from './impressions'

type Task = { paints: Paint[]; grain?: Uint8ClampedArray; side: number }

// No finding text, keys, evidence or interview identifiers cross this boundary.
self.onmessage = ({ data: { paints, grain, side } }: MessageEvent<Task>) => {
  const maps = paints.flatMap((paint) => {
    const rows = impressions(paint, grain, side)
    let result = rows.next()
    while (!result.done) result = rows.next()
    return result.value
  })
  self.postMessage(maps, { transfer: maps.map((m) => m.data.buffer) })
}
