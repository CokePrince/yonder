import { useState } from 'react'

export function TopicCards({ choices, onSelect, disabled = false }: { choices: string[]; onSelect: (value: string) => void; disabled?: boolean }) {
  const [selected, setSelected] = useState('')
  return <div className="topic-grid">{choices.map(choice => <button key={choice} disabled={disabled} aria-pressed={selected === choice} className={'topic-tile ' + (selected === choice ? 'is-selected' : '')} onClick={() => { setSelected(choice); onSelect(choice) }}>{choice}</button>)}</div>
}
