import { useLayoutEffect, useRef } from 'react'

// Capture the currently rendered positions, including in-flight motion. Stable nodes
// keep their identity when moved in a list, ranking or two-dimensional gallery.
export function useReorder(selector: string) {
  const host = useRef<HTMLElement | null>(null)
  const before = useRef(new Map<Element, DOMRect>())
  const active = useRef(new WeakMap<Element, Animation>())
  function capture() {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const nodes = host.current?.querySelectorAll<HTMLElement>(selector)
    nodes?.forEach((node) => before.current.set(node, node.getBoundingClientRect()))
    nodes?.forEach((node) => active.current.get(node)?.cancel())
  }
  useLayoutEffect(() => {
    if (!before.current.size) return
    host.current?.querySelectorAll<HTMLElement>(selector).forEach((node) => {
      const from = before.current.get(node)
      if (!from) return
      const to = node.getBoundingClientRect()
      const dx = from.left - to.left,
        dy = from.top - to.top
      if (!dx && !dy) return
      const animation = node.animate(
        [{ transform: 'translate(' + dx + 'px,' + dy + 'px)' }, { transform: 'none' }],
        { duration: 420, easing: 'cubic-bezier(.22,.88,.24,1)' },
      )
      active.current.set(node, animation)
    })
    before.current.clear()
  })
  return { host, capture }
}
