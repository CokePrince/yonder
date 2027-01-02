const standard = 'cubic-bezier(0.2, 0, 0, 1)'

// A shallow quadratic arc lets horizontal travel lead the descent.
// Sample in space so the browser applies a single easing across the entire flight.
function land(copy: HTMLElement, dx: number, dy: number, label: Element | null) {
  const distance = Math.hypot(dx, dy)
  const lift = Math.min(76, distance * 0.22)
  const tilt = Math.tanh(dx / 180)
  const frames = Array.from({ length: 25 }, (_, i) => {
    const t = i / 24
    const arc = 4 * t * (1 - t)
    const x = dx * (1 - t) - tilt * lift * arc * 0.45
    const y = dy * (1 - t) - lift * arc
    const scale = 1 + (1 - t) * (1.08 * arc - 0.28)
    return {
      transform: `translate(${x}px, ${y}px) rotate(${-5 * tilt * arc}deg) scale(${scale})`,
      opacity: Math.min(1, t * 7),
    }
  })
  const duration = distance > 360 ? 550 : distance > 150 ? 450 : 350
  const caption = label?.animate(
    [{ opacity: 0, transform: 'translateY(3px)' }, { opacity: 1, transform: 'none' }],
    { delay: duration * 0.55, duration: 150, fill: 'backwards', easing: standard },
  )
  const flight = copy.animate(frames, { duration, easing: 'cubic-bezier(0.3, 0, 0.15, 1)' })
  return { flight, caption }
}

function liftOut(copy: HTMLElement) {
  return copy.animate(
    [
      { transform: 'translateY(0) rotate(0) scale(1)', opacity: 1 },
      { transform: 'translateY(-30px) rotate(-3deg) scale(1.06)', opacity: 1, offset: 0.4 },
      { transform: 'translateY(-52px) rotate(-5deg) scale(0.94)', opacity: 0.55, offset: 0.7 },
      { transform: 'translateY(-68px) rotate(-6deg) scale(0.72)', opacity: 0 },
    ],
    { duration: 300, easing: 'cubic-bezier(0.25, 0, 0.2, 1)', fill: 'forwards' },
  )
}

// Capture the old grid just before React commits the saved selection.
export function prepareSlotMotion(id: string, adding: boolean, source: HTMLElement) {
  const grid = document.querySelector<HTMLElement>('.market .slots')
  if (!grid || grid.closest('[inert]') || !source.isConnected) return
  const bar = grid.parentElement!
  const tile = () => grid.querySelector<HTMLElement>(`[data-slot="${CSS.escape(id)}"] .print`)
  const previous = tile()
  const oldRect = previous?.getBoundingClientRect()
  const positions = Array.from(grid.querySelectorAll('button'), (button) => [button, button.offsetLeft] as const)

  return () => {
    const print = adding ? tile() : previous
    if (!print || bar.closest('[inert]')) return
    const viewport = grid.getBoundingClientRect()
    if (adding) {
      // Reveal only the new slot. scrollIntoView would also move the page.
      const bounds = print.getBoundingClientRect()
      grid.scrollLeft += Math.min(0, bounds.left - viewport.left) + Math.max(0, bounds.right - viewport.right)
    }
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return
    if (!adding) {
      for (const [button, left] of positions) {
        const dx = left - button.offsetLeft
        if (button.isConnected && dx) {
          button.animate([{ transform: `translateX(${dx}px)` }, { transform: 'none' }], {
            delay: 100, duration: 300, fill: 'backwards', easing: standard,
          })
        }
      }
    }

    const rect = adding ? print.getBoundingClientRect() : oldRect!
    if (rect.right <= viewport.left || rect.left >= viewport.right) return
    // Anchor the copy to the sticky bar so vertical scrolling moves both together.
    const base = bar.getBoundingClientRect()
    const copy = print.cloneNode(true) as HTMLElement
    copy.classList.add('slot-flight')
    Object.assign(copy.style, {
      left: rect.left - base.left - bar.clientLeft + 'px',
      top: rect.top - base.top - bar.clientTop + 'px',
      width: rect.width + 'px',
      height: rect.height + 'px',
    })
    bar.append(copy)
    const start = source.getBoundingClientRect()
    const visible = start.bottom > 0 && start.top < base.top && start.width > 0
    const dx = visible ? start.left + (start.width - rect.width) / 2 - rect.left : 0
    const dy = visible ? start.top + (start.height - rect.height) / 2 - rect.top : -48
    const { flight, caption } = adding
      ? land(copy, dx, dy, print.nextElementSibling)
      : { flight: liftOut(copy), caption: undefined }
    if (adding) print.style.visibility = 'hidden'
    const left = grid.scrollLeft
    const onScroll = () => {
      if (grid.scrollLeft !== left) finish()
    }
    const finish = () => {
      flight.onfinish = flight.oncancel = null
      flight.cancel()
      caption?.cancel()
      grid.removeEventListener('scroll', onScroll)
      window.removeEventListener('resize', finish)
      copy.remove()
      if (adding) print.style.removeProperty('visibility')
    }
    grid.addEventListener('scroll', onScroll)
    window.addEventListener('resize', finish)
    flight.onfinish = finish
    flight.oncancel = finish
    return finish
  }
}
