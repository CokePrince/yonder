import type { Finding } from '../findings'
import { shapes, type Shape } from './shapes'

export type Mark = { tone: string; shape: Shape }
export const fieldLimit = 5

// Register the entire study before selecting the leaders. Preserve assignments
// through progressive loads, a retry, a filter change and reverse playback.
export function assignMarks(previous: Map<string, Mark>, items: Finding[], palette: string[]) {
  const marks = new Map(previous)
  const used = new Set<string>()
  const counts = new Map<Shape, number>()
  const tones = new Map<string, number>()
  function reserve({ tone, shape }: Mark) {
    used.add(tone + shape)
    counts.set(shape, (counts.get(shape) ?? 0) + 1)
    tones.set(tone, (tones.get(tone) ?? 0) + 1)
  }
  for (const mark of marks.values()) reserve(mark)
  for (const key of items.map((f) => f.key).sort()) {
    if (marks.has(key)) continue
    let seed = 0
    for (const c of key) seed = (Math.imul(seed, 31) + c.charCodeAt(0)) >>> 0
    // Spread the first few findings across the palette. Both starting
    // positions are derived from the key, never its evidence rank.
    const start = seed % palette.length
    const colors = palette.slice(start).concat(palette.slice(0, start))
    colors.sort((a, b) => (tones.get(a) ?? 0) - (tones.get(b) ?? 0))
    let tone = colors[0]
    const order = shapes.slice(seed % shapes.length).concat(shapes.slice(0, seed % shapes.length))
    order.sort((a, b) => (counts.get(a) ?? 0) - (counts.get(b) ?? 0))
    let shape = order.find((s) => !used.has(tone + s))
    while (!shape) {
      // Very large studies can exhaust a colour's entire shape bank.
      const next = (parseInt(tone.slice(1), 16) + 0x120b07) & 0xffffff
      tone = '#' + next.toString(16).padStart(6, '0')
      shape = order.find((s) => !used.has(tone + s))
    }
    const mark = { tone, shape }
    reserve(mark)
    marks.set(key, mark)
  }
  return marks
}

// Keep a survivor on its original patch of paper even when its rank changes.
export function placeFindings(previous: string[], ranked: Finding[]) {
  const leaders = ranked.slice(0, fieldLimit)
  const free = leaders.slice()
  const slots = leaders.map((_, i) => {
    const at = free.findIndex((f) => f.key === previous[i])
    return at < 0 ? undefined : free.splice(at, 1)[0]
  })
  return slots.map((item) => item ?? free.shift()!)
}
