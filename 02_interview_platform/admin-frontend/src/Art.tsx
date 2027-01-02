import type { Widget } from './catalog'

// The gallery and the trial share the same shapes and motion.
const designs = {
  pair: [
    '#e7efe9',
    '#008c80',
    '#e85d35',
    <>
      <circle cx="118" cy="95" r="58" />
      <circle className="alt" cx="192" cy="95" r="58" />
    </>,
  ],
  sequence: [
    '#eaeef4',
    '#3c64c4',
    '#1b2d47',
    <g transform="rotate(-26 155 95)">
      <rect x="64" y="34" width="148" height="33" rx="16.5" />
      <rect className="alt" x="82" y="79" width="148" height="33" rx="16.5" />
      <rect x="100" y="124" width="148" height="33" rx="16.5" />
    </g>,
  ],
  cluster: [
    '#f6efe0',
    '#e2a21e',
    '#e25732',
    <g transform="rotate(14 155 95)">
      <circle cx="110" cy="73" r="47" />
      <circle className="alt" cx="124" cy="133" r="30" />
      <circle cx="204" cy="117" r="44" />
      <circle className="alt" cx="194" cy="42" r="20" />
    </g>,
  ],
  point: [
    '#efebf2',
    '#6e549b',
    '#e86348',
    <>
      <path fillRule="evenodd" d="M151 17a78 78 0 1 0 .1 0M151 47a48 48 0 1 0 .1 0" />
      <circle cx="186" cy="82" r="33" className="alt" />
    </>,
  ],
  path: [
    '#ebf0e2',
    '#66873d',
    '#253c2f',
    <>
      <path d="M64 139v-35a74 74 0 0 1 148 0v35h-44v-35a30 30 0 1 0-60 0v35Z" />
      <circle cx="208" cy="122" r="40" className="alt" />
    </>,
  ],
  mirror: [
    '#f6eae4',
    '#e55a34',
    '#9d3b2f',
    <g transform="rotate(-24 155 95)">
      <path d="M148 20a75 75 0 0 0 0 150Z" />
      <path className="alt" d="M164 20a75 75 0 0 1 0 150Z" />
    </g>,
  ],
  edit: [
    '#e7eef0',
    '#146684',
    '#e19f28',
    <>
      <g transform="rotate(-14 155 95)">
        <rect x="94" y="27" width="120" height="140" rx="6" />
      </g>
      <g transform="rotate(38 180 95)">
        <rect className="alt" x="164" y="22" width="34" height="162" rx="17" />
      </g>
    </>,
  ],
  media: [
    '#f0eaef',
    '#7f5e8c',
    '#e86137',
    <>
      <circle cx="132" cy="95" r="72" />
      <path className="alt" d="M150 29v132l106-66Z" />
    </>,
  ],
  plus: [
    '#f8eee0',
    '#e8732a',
    '#9f4a22',
    <g transform="rotate(30 155 95)">
      <rect x="75" y="65" width="160" height="60" rx="30" />
      <rect className="alt" x="125" y="15" width="60" height="160" rx="30" />
    </g>,
  ],
  device: [
    '#e5f0ea',
    '#008277',
    '#e4a82a',
    <>
      <rect x="66" y="31" width="178" height="128" rx="30" />
      <circle className="alt" cx="206" cy="68" r="47" />
    </>,
  ],
  direction: [
    '#e7edf4',
    '#3f65b3',
    '#182c49',
    <>
      <path d="M66 156L156 22l94 134-94-51Z" />
      <circle cx="156" cy="130" r="37" className="alt" />
    </>,
  ],
  model: [
    '#f4e9e4',
    '#e45b35',
    '#274552',
    <>
      <g transform="rotate(18 126 95)">
        <rect x="71" y="40" width="112" height="112" rx="22" />
      </g>
      <circle className="alt" cx="191" cy="99" r="54" />
    </>,
  ],
  summary: [
    '#edf0e2',
    '#798b32',
    '#e4a422',
    <>
      <path d="M81 99a74 74 0 0 1 148 0Z" />
      <rect x="81" y="109" width="148" height="22" rx="11" className="alt" />
      <rect x="81" y="140" width="148" height="18" rx="9" />
    </>,
  ],
} as const

export const printColor = (item: Widget) => designs[item.art][1]

export interface Feedback {
  side: number
  group: string[]
  order: number[]
  changed: boolean
  position: number[]
  state: 'open' | 'confirmed' | 'skipped'
}

function Sorting({ slots }: { slots: number[] }) {
  const gap = 143 / slots.length
  return (
    <g transform="rotate(-22 155 95)">
      {slots.map((at, i) => (
        <rect
          className={'bar' + (i % 2 ? ' alt' : '')}
          key={i}
          width={136 + ((i * 17) % 43)}
          height={gap * 0.73}
          rx={gap * 0.36}
          style={{
            transform:
              'translate(' + (58 + (34 * i) / slots.length) + 'px,' + (23.5 + gap * (at + 0.14)) + 'px)',
          }}
        />
      ))}
    </g>
  )
}

function Grouping({ labels }: { labels: string[] }) {
  return (
    <g>
      {labels.map((label, i) => {
        const n = labels.filter((v) => v === label).length
        const a = labels.slice(0, i).filter((v) => v === label).length
        const angle = (Math.PI * 2 * a) / n + 0.65
        const spread = n === 1 ? 0 : label ? 28 : 54
        const x = (label === '0' ? 76 : label === '1' ? 234 : 155) + spread * Math.cos(angle)
        const y = 95 + spread * Math.sin(angle)
        return (
          <circle
            className={'seed' + (label === '1' ? ' alt' : '')}
            key={i}
            r={Math.min(41, 53 / Math.sqrt(n))}
            style={{ transform: 'translate(' + x + 'px,' + y + 'px)', opacity: label ? 1 : 0.48 }}
          />
        )
      })}
    </g>
  )
}

function Excerpt({ position: [from, to, current] }: { position: number[] }) {
  return (
    <g transform="rotate(-90 155 95)">
      <circle cx={155} cy={95} r={64} fill="none" stroke="#463057" opacity={0.16} strokeWidth={22} />
      <circle
        cx={155}
        cy={95}
        r={64}
        fill="none"
        stroke="#7f5e8c"
        strokeWidth={22}
        pathLength={1}
        strokeDasharray={to - from + ' 1'}
        strokeDashoffset={-from}
      />
      <circle className="alt" cx={219} cy={95} r={14} transform={'rotate(' + 360 * current + ' 155 95)'} />
      <path className="alt" d="M120 73H190L155 128Z" />
    </g>
  )
}

export function Print({ item, feedback: f }: { item: Widget; feedback?: Feedback }) {
  const [bg, main, accent, shapes] = designs[item.art]
  const located = f?.position.length === 2
  return (
    <div
      aria-hidden="true"
      className={'print ' + item.art}
      style={{ backgroundColor: bg, color: accent }}
      data-side={f?.side}
      data-active={f?.changed}
      data-state={f?.state}
    >
      {/* Subtle organic sumi pigment aura tied to the print bed */}
      <span className="print-wash" />
      <svg fill={main} viewBox="-14 -14 338 218">
        {f && item.art === 'sequence' && f.order.length ? (
          <Sorting slots={f.order} />
        ) : f && item.art === 'cluster' ? (
          <Grouping labels={f.group} />
        ) : f && item.art === 'media' && f.position.length === 3 ? (
          <Excerpt position={f.position} />
        ) : (
          shapes
        )}
        {f && located && (
          <g transform={'translate(' + (45 + 220 * f.position[0]) + ' ' + (16 + f.position[1] * 158) + ')'}>
            <circle className="alt" r="13" stroke="#fff" strokeWidth="4" />
            <circle
              key={f.position.join()}
              className="location-wave"
              r="14"
              fill="none"
              stroke={accent}
              strokeWidth="3"
            />
          </g>
        )}
      </svg>
    </div>
  )
}
