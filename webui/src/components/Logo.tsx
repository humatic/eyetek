// The Eyetek mark: an eye in a rounded square (also the favicon)
export function Logo({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden>
      <rect width="32" height="32" rx="8" className="fill-primary" />
      <path
        d="M5 16c3-5.3 6.7-8 11-8s8 2.7 11 8c-3 5.3-6.7 8-11 8s-8-2.7-11-8z"
        fill="none"
        strokeWidth="2.2"
        strokeLinejoin="round"
        className="stroke-primary-foreground"
      />
      <circle cx="16" cy="16" r="3.6" className="fill-primary-foreground" />
    </svg>
  )
}
