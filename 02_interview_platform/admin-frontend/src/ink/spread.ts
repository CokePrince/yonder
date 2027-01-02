import type { Paint } from './impressions'
import { clamp, mix, smooth } from './render'
import { frame, outline, type Shape } from './shapes'

// The root is a point on the paper. The tip travels first, followed by the
// shoulders and finally the lobes. The last part of the stroke is all water.
export type Stroke = Paint & {
  root: readonly [number, number]
  bend: number
  delay: number
}

export const strokeTime = 1560
export const poolSize = 96

export function spread(stroke: Stroke, elapsed: number) {
  const t = clamp((elapsed - stroke.delay) / strokeTime)
  const x = (stroke.root[0] / 100 - .5) * frame
  const y = (stroke.root[1] / 100 - .5) * frame
  const reach = Math.hypot(x, y)
  const extension = smooth(t / .62)
  const width = smooth((t - .065) / .68)
  const opening = smooth((t - .27) / .49)
  const swell = Math.sin(Math.PI * smooth((t - .44) / .42))
  const release = smooth((t - .42) / .37)
  const length = .06 + (reach + 1) * .5 * extension
  return {
    t,
    nx: x / reach,
    ny: y / reach,
    center: (reach - length * .94) * (1 - release),
    major: mix(length, 1, release) + .028 * swell,
    minor: .06 + .94 * width + .046 * swell,
    bend: stroke.bend * .31 * Math.sin(Math.PI * extension),
    opening,
    // The saturated rim retreats into the shared pool as the paper dries.
    wet: 1 - smooth((t - .23) / .77),
    wick: smooth((t - .18) / .6),
    opacity: smooth(t / .065),
  }
}

export type Spread = ReturnType<typeof spread>

// Expand each sector at a slightly different time. The terminal radii are
// the same MD3 curves used for hits, dry prints and wet prints in the studio.
export function openingRadii(shape: Shape, state: Spread) {
  const { radii } = outline(shape)
  if (state.opening === 1) return radii
  return radii.map((r, i) => {
    const angle = 2 * Math.PI * i / radii.length
    const inward = Math.cos(angle) * state.nx + Math.sin(angle) * state.ny
    const open = smooth((state.opening - .16 * (1 + inward)) / .68)
    return mix(1, r, open)
  })
}
