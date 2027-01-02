import type { CSSProperties } from 'react'
import { outline } from './ink/shapes'
import './arrival.css'

function Bud({ name, d }: { name: string; d: string }) {
  return <path className={name} d={d} style={{ '--open': `path("${d}")` } as CSSProperties} />
}

const wave = 'M0-42C12-42 19-31 14-20C10-12 19-10 19 0C19 10 10 12 14 20C19 31 12 42 0 42C-12 42-19 31-14 20C-10 12-19 10-19 0C-19-10-10-12-14-20C-19-31-12-42 0-42Z'
const tile = 'M-20-1Q-20-20-1-20H12Q20-20 20-12V1Q20 20 1 20H-12Q-20 20-20 12Z'

// Each drawing has a complete resting pose, including with reduced motion.
const drawings = {
  ask: (
    <g className="bud" transform="translate(0 12)">
      <Bud name="bud-tail" d="M4 4C2 19-10 28-27 26C-25 10-11 2 4 4Z" />
      <Bud name="bud-left" d="M-3-2C-27-4-41-20-41-45C-16-45-3-32-3-2Z" />
      <Bud name="bud-right" d="M4-2C-2-29 11-49 41-49C41-23 27-6 4-2Z" />
    </g>
  ),
  echo: (
    <g transform="scale(.88)">
      {[-1, 1].map((side) => (
        <g key={side} transform={'scale(' + side + ' 1)'}>
          <path className="overtone" d={wave} />
          <path className="voice" d={wave} />
        </g>
      ))}
      <rect className="syllable" x="-23" y="-23" width="46" height="46" />
    </g>
  ),
  gather: (
    <>
      <g className="whorl">
        {[0, 90, 180, 270].map((angle) => (
          <g transform={'rotate(' + angle + ')'} key={angle}>
            <path className="petal" d={tile} />
          </g>
        ))}
      </g>
      <circle className="pollen" r="7" />
    </>
  ),
  focus: (
    <>
      <rect className="iris" x="-52" y="-52" width="104" height="104" />
      <g className="aperture">
        <path fill="var(--paper)" d="M-25 0Q0-32 25 0Q0 32-25 0Z" />
      </g>
      <g className="pupil">
        <circle r="10" />
        <circle cx="3" cy="-3" r="3.2" fill="var(--cinnabar)" />
      </g>
    </>
  ),
  link: (
    <>
      <g transform="rotate(-12)">
        <circle className="link-source" r="33" />
        <rect className="link-result" x="-30" y="-30" width="60" height="60" rx="16" />
      </g>
      <path className="insight" d="M0-22C3-7 5-4 17 0C5 4 3 7 0 22C-3 7-5 4-17 0C-5-4-3-7 0-22Z" />
    </>
  ),
  compose: (
    <>
      <g transform="translate(0 26)">
        {[0, 1, 2].map((i) => (
          <path key={i} className="leaf" d="M-21-50Q-21-62-9-62H9Q21-62 21-50V-5Q21 13 0 13Q-21 13-21-5Z" />
        ))}
      </g>
      <rect className="seal" x="-11" y="-11" width="22" height="22" rx="6" />
    </>
  ),
}
export type ArrivalMotion = keyof typeof drawings

const contours: Partial<Record<ArrivalMotion, CSSProperties>> = {
  echo: {
    '--circle': outline('circle').clip,
    '--cookie': outline('cookie6').clip,
    '--wave': `path("${wave}")`,
  } as CSSProperties,
  gather: { '--tile': `path("${tile}")` } as CSSProperties,
  focus: {
    '--diamond': outline('diamond').clip,
    '--flower': outline('flower').clip,
  } as CSSProperties,
}

function Illustration({ motion }: { motion: ArrivalMotion }) {
  return (
    <svg className="arrival-art" viewBox="-90 -56 180 112" aria-hidden="true" style={contours[motion]}>
      {drawings[motion]}
    </svg>
  )
}

// Reserve illustrations for empty surfaces. Only measured work moves the meter.
export function Arrival({
  label,
  motion,
  immediate = false,
  done,
  total,
  unit,
  small = false,
}: {
  label: string
  motion: ArrivalMotion
  immediate?: boolean
  done?: number
  total?: number
  unit?: string
  small?: boolean
}) {
  const measured = done !== undefined && total !== undefined && total > 0
  return (
    <div
      className={'arrival' + (small ? ' compact' : '')}
      data-motion={motion}
      data-deferred={!immediate || undefined}
      role="status"
      aria-live="polite"
    >
      <Illustration motion={motion} />
      <span>
        {label}
        {measured && (
          <b>
            {done} / {total}
            {unit && ' ' + unit}
          </b>
        )}
      </span>
      {measured && <progress className="arrival-meter" aria-label={label} value={done} max={total} />}
    </div>
  )
}
