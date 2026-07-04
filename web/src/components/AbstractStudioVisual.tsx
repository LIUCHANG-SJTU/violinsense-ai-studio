// Abstract scientific-music-studio visual — pure SVG/CSS, no external image deps.
// Used to replace the empty placeholder boxes in Home and Story.

export function AbstractStudioVisual() {
  return (
    <div className="relative h-full w-full overflow-hidden rounded-xl border border-white/5 bg-graphite-deep">
      {/* Subtle grid */}
      <div
        className="absolute inset-0 opacity-[0.15]"
        style={{
          backgroundImage:
            'linear-gradient(rgba(255,255,255,0.04) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.04) 1px, transparent 1px)',
          backgroundSize: '24px 24px',
        }}
      />

      {/* Ambient glows */}
      <div className="absolute -left-10 top-1/2 h-64 w-64 -translate-y-1/2 rounded-full bg-pitch-curve/15 blur-[80px]" />
      <div className="absolute -right-6 bottom-0 h-56 w-56 rounded-full bg-amber-glow/15 blur-[70px]" />

      {/* Abstract f-hole / string contour (violin-like silhouette) */}
      <svg
        className="absolute inset-0 h-full w-full"
        viewBox="0 0 400 320"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        preserveAspectRatio="xMidYMid slice"
      >
        {/* Outer soundboard outline */}
        <ellipse
          cx="200"
          cy="160"
          rx="130"
          ry="100"
          stroke="rgba(184,115,51,0.15)"
          strokeWidth="1"
          fill="none"
        />
        {/* Sound-hole C-shapes (abstract f-holes) */}
        <path
          d="M165 120c-8 0-14 10-14 22s6 18 10 24c-4 6-10 10-10 22s8 24 18 24"
          stroke="rgba(184,115,51,0.35)"
          strokeWidth="2"
          strokeLinecap="round"
          fill="none"
        />
        <path
          d="M235 120c8 0 14 10 14 22s-6 18-10 24c4 6 10 10 10 22s-8 24-18 24"
          stroke="rgba(184,115,51,0.35)"
          strokeWidth="2"
          strokeLinecap="round"
          fill="none"
        />

        {/* String / bridge lines */}
        <line x1="200" y1="70" x2="200" y2="250" stroke="rgba(0,212,255,0.12)" strokeWidth="1" />
        <line x1="170" y1="80" x2="170" y2="240" stroke="rgba(0,212,255,0.08)" strokeWidth="1" />
        <line x1="230" y1="80" x2="230" y2="240" stroke="rgba(0,212,255,0.08)" strokeWidth="1" />

        {/* Pitch curve / waveform */}
        <path
          d="M40 200 Q70 180 90 210 T140 190 T190 205 T240 150 T290 170 T360 140"
          stroke="#00D4FF"
          strokeWidth="2"
          strokeLinecap="round"
          fill="none"
          opacity="0.85"
        />
        {/* Target dashed line */}
        <line
          x1="40"
          y1="180"
          x2="360"
          y2="180"
          stroke="rgba(168,232,255,0.25)"
          strokeWidth="1"
          strokeDasharray="6 6"
        />

        {/* Data points along the curve */}
        <circle cx="90" cy="210" r="3" fill="#00D4FF" opacity="0.9" />
        <circle cx="140" cy="190" r="3" fill="#00D4FF" opacity="0.9" />
        <circle cx="190" cy="205" r="3" fill="#00D4FF" opacity="0.9" />
        <circle cx="240" cy="150" r="4" fill="#a8e8ff" opacity="0.95" />
        <circle cx="290" cy="170" r="3" fill="#00D4FF" opacity="0.9" />
        <circle cx="340" cy="155" r="3" fill="#00D4FF" opacity="0.9" />

        {/* Frequency markers */}
        <text x="48" y="120" fill="rgba(168,232,255,0.35)" fontSize="10" fontFamily="Geist, monospace">
          440.00 Hz
        </text>
        <text x="290" y="110" fill="rgba(168,232,255,0.3)" fontSize="10" fontFamily="Geist, monospace">
          +12¢
        </text>
      </svg>

      {/* Bottom-left data readout */}
      <div className="absolute bottom-4 left-4 rounded border border-white/5 bg-graphite-surface/60 px-3 py-2 backdrop-blur-sm">
        <div className="font-data-mono text-[10px] uppercase tracking-wider text-silver-meta">F0 Tracking</div>
        <div className="font-data-mono text-sm text-pitch-curve">A4 · 440.00 Hz</div>
      </div>
    </div>
  )
}
