import React from 'react'

export function StatusBarIcons({ time = '9:41' }: { time?: string }) {
  return (
    <div className="vivid-status-bar">
      <span className="vivid-time">{time}</span>
      <div className="vivid-status-right">
        {/* Cellular 4 bars */}
        <svg className="vivid-status-cellular" width="18" height="12" viewBox="0 0 18 12" fill="currentColor">
          <rect x="0" y="8" width="3" height="4" rx="0.8" />
          <rect x="4.8" y="5.2" width="3" height="6.8" rx="0.8" />
          <rect x="9.6" y="2.6" width="3" height="9.4" rx="0.8" />
          <rect x="14.4" y="0" width="3" height="12" rx="0.8" />
        </svg>

        {/* WiFi */}
        <svg
          className="vivid-status-wifi"
          width="16"
          height="12"
          viewBox="0 0 16 12"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M1 3.5a14 14 0 0 1 14 0" />
          <path d="M3.8 6.5a10 10 0 0 1 8.4 0" />
          <path d="M6.6 9.5a5 5 0 0 1 2.8 0" />
          <circle cx="8" cy="11.5" r="0.75" fill="currentColor" stroke="none" />
        </svg>

        {/* Battery with outline and filled level */}
        <svg className="vivid-status-battery" width="25" height="12" viewBox="0 0 25 12" fill="none">
          <rect x="0.75" y="0.75" width="20.5" height="10.5" rx="3.5" stroke="currentColor" strokeWidth="1.2" />
          <rect x="2.5" y="2.5" width="17" height="7" rx="2" fill="currentColor" />
          <path d="M23 4.2v3.6" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        </svg>
      </div>
    </div>
  )
}

export function HomeIndicator() {
  return (
    <div className="vivid-home-bar-wrap">
      <div className="vivid-home-bar" />
    </div>
  )
}

export function UserIcon({ size = 22, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <circle cx="12" cy="7" r="4.2" />
      <path d="M4.5 20.5c0-4.2 3.4-6.8 7.5-6.8s7.5 2.6 7.5 6.8" />
    </svg>
  )
}

export function FileLinesIcon({ size = 22, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <rect x="4.5" y="2.5" width="15" height="19" rx="3" />
      <line x1="8" y1="7.5" x2="16" y2="7.5" />
      <line x1="8" y1="12" x2="14" y2="12" />
      <line x1="8" y1="16.5" x2="11" y2="16.5" />
    </svg>
  )
}

export function InfoCircleIcon({ size = 22, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <circle cx="12" cy="12" r="9.5" />
      <line x1="12" y1="11" x2="12" y2="16.5" strokeWidth="2.2" />
      <circle cx="12" cy="7.5" r="1.1" fill="currentColor" stroke="none" />
    </svg>
  )
}

export function MicOutlineIcon({ size = 22, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <rect x="8.5" y="2.5" width="7" height="11" rx="3.5" />
      <path d="M4.8 10.5v1.2a7.2 7.2 0 0 0 14.4 0v-1.2" />
      <line x1="12" y1="19" x2="12" y2="22" strokeWidth="2" />
      <line x1="8.5" y1="22" x2="15.5" y2="22" strokeWidth="2" />
    </svg>
  )
}

export function KeyboardOutlineIcon({ size = 20, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={Math.round((size * 15) / 20)}
      viewBox="0 0 22 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <rect x="1" y="1" width="20" height="14" rx="2.5" />
      <circle cx="5" cy="5.2" r="0.75" fill="currentColor" stroke="none" />
      <circle cx="9" cy="5.2" r="0.75" fill="currentColor" stroke="none" />
      <circle cx="13" cy="5.2" r="0.75" fill="currentColor" stroke="none" />
      <circle cx="17" cy="5.2" r="0.75" fill="currentColor" stroke="none" />
      <circle cx="5" cy="8.7" r="0.75" fill="currentColor" stroke="none" />
      <circle cx="9" cy="8.7" r="0.75" fill="currentColor" stroke="none" />
      <circle cx="13" cy="8.7" r="0.75" fill="currentColor" stroke="none" />
      <circle cx="17" cy="8.7" r="0.75" fill="currentColor" stroke="none" />
      <line x1="6.5" y1="12.2" x2="15.5" y2="12.2" strokeWidth="1.8" />
    </svg>
  )
}

export function CheckIcon({ size = 18, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <polyline points="20 6 9 17 4 12" />
    </svg>
  )
}

export function ChevronLeftIcon({ size = 20, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <polyline points="15 18 9 12 15 6" />
    </svg>
  )
}

export function ChevronRightIcon({ size = 20, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <polyline points="9 18 15 12 9 6" />
    </svg>
  )
}

export function ChevronDownIcon({ size = 20, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <polyline points="6 9 12 15 18 9" />
    </svg>
  )
}

export function ChevronUpIcon({ size = 20, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <polyline points="18 15 12 9 6 15" />
    </svg>
  )
}

export function SearchIcon({ size = 18, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <circle cx="11" cy="11" r="7.5" />
      <line x1="21" y1="21" x2="16.5" y2="16.5" />
    </svg>
  )
}

export function PlusIcon({ size = 18, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <line x1="12" y1="5" x2="12" y2="19" />
      <line x1="5" y1="12" x2="19" y2="12" />
    </svg>
  )
}

export function ArrowRightIcon({ size = 18, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <line x1="5" y1="12" x2="19" y2="12" />
      <polyline points="12 5 19 12 12 19" />
    </svg>
  )
}

export function SpinnerIcon({ size = 18, className = '' }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.4"
      strokeLinecap="round"
      className={className}
    >
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" />
      <path d="M12 3a9 9 0 0 1 9 9" stroke="currentColor" />
    </svg>
  )
}
