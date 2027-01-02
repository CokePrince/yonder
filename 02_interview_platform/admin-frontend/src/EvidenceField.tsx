import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { CircleHelp, Pause, Play, RotateCcw } from 'lucide-react'
import { Swatches, type Wash } from './ink/Swatches'
import { outline, hitBox } from './ink/shapes'
import { smooth } from './ink/render'
import { placeFindings, type Mark } from './ink/marks'
import { sharedSessions, type Finding } from './findings'
import { stamp, type Person } from './model'

type Props = {
  items: Finding[]
  ranked: Finding[]
  index?: number
  seek: (position?: number) => void
  sample: Person[]
  marks: Map<string, Mark>
  hover?: string
  point: (key?: string) => void
  show: (f: Finding) => void
  busy: boolean
  report: boolean
}

type Spot = [x: number, y: number, labelSide: number, direction: number]
const layouts: { diameter: number; spots: Spot[] }[] = [
  { diameter: 38, spots: [[50, 53, -1, -0.35]] },
  {
    diameter: 37,
    spots: [
      [32, 43, -1, 0.36],
      [68, 57, 1, -2.7],
    ],
  },
  {
    diameter: 35,
    spots: [
      [23, 43, -1, 0.45],
      [54, 61, 1, -1.48],
      [78, 37, -1, 2.68],
    ],
  },
  {
    diameter: 30,
    spots: [
      [20, 46, -1, -0.47],
      [45, 62, 1, -1.4],
      [64, 35, -1, 1.28],
      [83, 61, 1, -2.71],
    ],
  },
  {
    diameter: 26,
    spots: [
      [16.5, 44, -1, -0.23],
      [35.5, 63, 1, 0.35],
      [51, 37, -1, 2.58],
      [68, 63, 1, -1.38],
      [84, 41, -1, 2.9],
    ],
  },
]

export function MarkIcon({ mark }: { mark: Mark }) {
  return <i aria-hidden style={{ background: mark.tone, clipPath: outline(mark.shape).clip }} />
}

// Route a fine arc into the open paper between each pair. In the overview,
// each finding contributes its strongest tie (prefer a short one on ties).
function Connections({ ties, washes, focus }: { ties: number[][]; washes: Wash[]; focus: number }) {
  const prefix = useId()
  const pairs = ties
    .flatMap((row, j) =>
      row.slice(0, j).flatMap((count, i) => {
        if (!count) return []
        const x = washes[i].x * 5.8,
          y = washes[i].y * 3.32
        const dx = washes[j].x * 5.8 - x,
          dy = washes[j].y * 3.32 - y
        const length = Math.hypot(dx, dy)
        const span = j - i
        const below = span === 4 || y + dy / 2 > 166
        const arch = (below ? 1 : -1) * Math.min(76, length * 0.49)
        // A link spanning other marks bows around the cluster. The longest
        // one goes under the middle label when all five slots are occupied.
        const mx = x + dx / 2 - (span === 1 ? (dy / length) * arch : 0)
        const margin = 100 - 18 * span
        const my = span === 1 ? y + dy / 2 + (dx / length) * arch : below ? 332 - margin : margin
        const cx = 2 * mx - x - dx / 2,
          cy = 2 * my - y - dy / 2
        const path = `M${x} ${y} Q${cx} ${cy} ${x + dx} ${y + dy}`
        return [{ i, j, count, length, path, mx, my }]
      }),
    )
    .sort((a, b) => b.count - a.count || a.length - b.length)
  const strongest = new Set(ties.map((_, k) => pairs.find(({ i, j }) => i === k || j === k)))
  return (
    <svg className="connections" aria-hidden viewBox="0 0 580 332">
      {pairs.map((pair) => {
        const { i, j, count, path, mx, my } = pair
        const id = prefix + '-' + i + '-' + j
        const lit = focus === i || focus === j
        const strength = count / Math.min(ties[i][i], ties[j][j])
        return (
          <g
            key={id}
            data-flow={lit ? (focus === i ? 'right' : 'left') : undefined}
            opacity={lit ? 0.88 : focus < 0 && strongest.has(pair) ? 0.42 + strength * 0.26 : 0}
          >
            <defs>
              <linearGradient
                id={id}
                gradientUnits="userSpaceOnUse"
                x1={washes[i].x + '%'}
                x2={washes[j].x + '%'}
              >
                <stop stopColor={washes[i].tone} />
                <stop offset="1" stopColor={washes[j].tone} />
              </linearGradient>
            </defs>
            <path
              d={path}
              pathLength="1"
              fill="none"
              stroke={'url(#' + id + ')'}
              strokeWidth={lit ? 1.4 : 0.86 + strength * 0.5}
            />
            <circle cx={mx} cy={my} r={lit ? 3.4 : 2.25} fill={washes[lit ? focus : i].tone} />
          </g>
        )
      })}
    </svg>
  )
}

export function EvidenceField({
  items,
  ranked,
  index,
  seek,
  sample,
  marks,
  hover,
  point,
  show,
  busy,
  report,
}: Props) {
  const [run, play] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const previous = useRef<string[]>([])
  const viewed = useMemo(() => placeFindings(previous.current, ranked), [ranked])
  useLayoutEffect(() => {
    previous.current = viewed.map((f) => f.key)
  }, [viewed])
  const { spots, diameter } = layouts[viewed.length - 1]
  const n = sample.length
  const largest = items.reduce((max, f) => Math.max(max, f.sessions.length), 1)
  const focus = viewed.findIndex((f) => f.sessions.length && f.key === hover)
  const ties = useMemo(() => {
    const matrix = viewed.map(() => viewed.map(() => 0))
    viewed.forEach((f, j) => {
      matrix[j][j] = f.sessions.length
      for (let i = 0; i < j; i++) matrix[j][i] = matrix[i][j] = sharedSessions(f, viewed[i]).size
    })
    return matrix
  }, [viewed])
  const active = index !== undefined
  const pos = Math.min(index ?? n, n)
  const counts = viewed.map((f) => f.sessions.length)
  useEffect(() => {
    if (!run) return
    if (!active || busy) {
      play(false)
      return
    }
    const frame = window.setInterval(
      () => {
        const area = root.current?.getBoundingClientRect()
        if (
          document.hidden ||
          !area ||
          area.bottom < 0 ||
          area.top > innerHeight ||
          document.querySelector('dialog[open]')
        ) {
          play(false)
          return
        }
        if (pos >= n) {
          play(false)
          seek(undefined)
        } else seek(pos + 1)
      },
      Math.max(95, Math.min(800, 8500 / n)),
    )
    return () => clearInterval(frame)
  }, [run, pos, n, active, busy])

  const washes = viewed.map((f, i) => {
    const [x, y, , direction] = spots[i]
    const share = report ? 1 : f.evidence.length ? f.confirmed / f.evidence.length : 0
    return {
      ...marks.get(f.key)!,
      x,
      y,
      direction,
      size: Math.sqrt(counts[i] / largest),
      share: smooth(share),
      focus: focus < 0 || focus === i ? 1 : ties[i][focus] ? 0.46 : 0.16,
    }
  })
  const openAt = (i: number) => {
    play(false)
    show(viewed[i])
  }
  return (
    <div ref={root} className="ink-figure" data-active={active} data-report={report}>
      <div className="evidence-field" role="group" aria-label="各组涉及的访谈场数" data-count={viewed.length}>
        <Connections ties={ties} washes={washes} focus={focus} />
        <Swatches washes={washes} diameter={diameter} />
        {viewed.map((item, i) => {
          const [x, y, side] = spots[i]
          const label = item.label
          const note = report ? '' : '，确定 ' + item.confirmed + ' / ' + item.evidence.length + ' 条证据'
          const wash = washes[i]
          const joint = focus >= 0 && focus !== i && counts[i] ? ties[i][focus] : undefined
          return (
            <div key={item.key} className="field-key">
              {!!counts[i] && (
                <div
                  aria-hidden
                  className="spot-hit"
                  style={{
                    left: x + '%',
                    top: y + '%',
                    width: (diameter * hitBox * wash.size) / 2 + '%',
                    clipPath: outline(wash.shape).clip,
                  }}
                  onPointerEnter={(e) => e.pointerType !== 'touch' && point(item.key)}
                  onPointerLeave={() => point()}
                  onClick={() => openAt(i)}
                >
                  <i />
                </div>
              )}
              <button
                className="field-label"
                disabled={!counts[i]}
                data-lit={focus === i}
                data-related={joint === undefined ? undefined : !!joint}
                style={{
                  left: x + '%',
                  top: `calc(${y}% + ${side} * max(24px, ${diameter * wash.size * 0.42}%))`,
                }}
                aria-label={'查看' + label + '的来源'}
                aria-description={
                  counts[i] + ' 场' + note + (joint === undefined ? '' : '，同场 ' + joint + ' 场')
                }
                title={item.title.length > 5 ? item.title : undefined}
                onPointerEnter={(e) => e.pointerType !== 'touch' && point(item.key)}
                onPointerLeave={() => point()}
                onFocus={(e) => e.currentTarget.matches(':focus-visible') && point(item.key)}
                onBlur={() => point()}
                onClick={() => openAt(i)}
              >
                <span>{label}</span>
                {joint === undefined ? <strong>{counts[i]}</strong> : <small>同场 {joint}</small>}
              </button>
            </div>
          )
        })}
      </div>
      <div className="playback">
        {!busy && n > 1 && (
          <>
            <button
              className="quiet"
              onClick={() => {
                if (!active || pos === n) seek(0)
                play(!run)
              }}
              aria-label={run ? '暂停回看' : active ? '继续回看' : '按时间回看'}
            >
              {run ? <Pause /> : <Play fill="currentColor" />}
              {run ? '暂停' : active ? '继续' : '按时间回看'}
            </button>
            <input
              type="range"
              aria-label="按访谈时间回看"
              min={0}
              max={n}
              value={pos}
              onChange={(e) => {
                play(false)
                seek(Number(e.target.value))
              }}
              style={{ '--at': (100 * pos) / n + '%' } as CSSProperties}
            />
            {active ? (
              <button
                className="quiet"
                onClick={() => {
                  play(false)
                  seek(undefined)
                }}
                aria-label="回到全部访谈"
              >
                {pos ? stamp(sample[pos - 1].time).split(' ')[0] : ''}　{pos}/{n} <RotateCcw />
              </button>
            ) : (
              <span>{n} 场访谈</span>
            )}
          </>
        )}
        <FieldHelp report={report} pending={!busy && items.every((f) => !f.confirmed)} />
      </div>
    </div>
  )
}

function FieldHelp({ report, pending }: { report: boolean; pending: boolean }) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const dismiss = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('keydown', escape)
    }
  }, [open])
  return (
    <div
      className="field-help"
      ref={root}
      onPointerEnter={(e) => e.pointerType === 'mouse' && setOpen(true)}
      onPointerLeave={(e) => e.pointerType === 'mouse' && setOpen(false)}
      onBlur={() => setOpen(false)}
    >
      <button
        aria-label="图形说明"
        aria-describedby={id}
        aria-expanded={open}
        onFocus={(e) => e.currentTarget.matches(':focus-visible') && setOpen(true)}
        onClick={(e) => setOpen((e.nativeEvent as PointerEvent).pointerType === 'mouse' || !open)}
      >
        <CircleHelp />
      </button>
      <div role="tooltip" id={id} hidden={!open}>
        {report ? (
          '面积表示引用场数，连线表示引用了同一场访谈。'
        ) : (
          <>
            面积表示场数，连线表示共同提及。
            <br />
            边缘越清晰，确定的证据占比越高。
            {pending && <div className="none-confirmed">暂无确定的证据</div>}
          </>
        )}
      </div>
    </div>
  )
}
