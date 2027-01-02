import { createContext, useContext, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

export const CanvasFooterContext = createContext<HTMLElement | null>(null)

/**
 * Renders interactive component confirmation/action controls into the pinned
 * canvas footer slot inside InterviewExperience, or inline when rendered standalone.
 */
export function CanvasActions({ children }: { children: ReactNode }) {
  const footerSlot = useContext(CanvasFooterContext)
  if (!footerSlot) return <>{children}</>
  return createPortal(children, footerSlot)
}
