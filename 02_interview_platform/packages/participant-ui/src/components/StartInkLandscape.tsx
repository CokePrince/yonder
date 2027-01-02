import React from 'react'

export type StartInkLandscapeProps = {
  lifted?: boolean
}

/**
 * Shared ink-wash mountain landscape background for StartScreen and ConsentScreen.
 */
export function StartInkLandscape({ lifted = false }: StartInkLandscapeProps) {
  return (
    <div
      className={`vivid-start-landscape ${lifted ? 'is-lifted' : ''}`}
      aria-hidden="true"
    >
      <div className="vivid-start-wash vivid-start-wash-valley" />
      <div className="vivid-start-wash vivid-start-wash-slope" />
      <div className="vivid-start-wash vivid-start-wash-ridge" />
    </div>
  )
}
