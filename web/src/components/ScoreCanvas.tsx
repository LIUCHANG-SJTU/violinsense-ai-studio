import type { MusicIRDocTS, ScoreEventTS } from '../lib/musicir'

interface ScoreCanvasProps {
  doc: MusicIRDocTS
  activeIndex?: number
  onSelectEvent?: (ev: ScoreEventTS, index: number) => void
}

/**
 * Clean, legible SVG notation & TAB renderer for MusicIR v0.1 documents.
 * Renders treble staff + measure barlines + bowing marks, and automatically
 * includes 6-string guitar TAB frets whenever string/fret assignments exist.
 */
export function ScoreCanvas({ doc, activeIndex = -1, onSelectEvent }: ScoreCanvasProps) {
  const part = doc.parts[0]
  const events = part?.events ?? []
  const hasTab = part?.instrument === 'guitar' || events.some((e) => e.fret !== undefined)

  const leftPad = 56
  const noteSpacing = 54
  const width = Math.max(660, leftPad + events.length * noteSpacing + 40)
  const staffTop = 36
  const lineGap = 12
  const tabTop = 136
  const tabGap = 13
  const height = hasTab ? 236 : 132

  // Map MIDI pitch to approximate treble staff Y coordinate (E4 = bottom line = staffTop + 4*lineGap)
  const midiToStaffY = (midi: number): number => {
    const semiFromE4 = midi - 64
    const approxSteps = Math.round((semiFromE4 * 7) / 12)
    return staffTop + 4 * lineGap - approxSteps * (lineGap / 2)
  }

  return (
    <div className="w-full overflow-x-auto rounded-lg border border-white/10 bg-[#101012] p-3">
      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        className="block select-none"
      >
        {/* 5 treble staff lines */}
        {[0, 1, 2, 3, 4].map((i) => (
          <line
            key={`s-${i}`}
            x1="16"
            x2={width - 16}
            y1={staffTop + i * lineGap}
            y2={staffTop + i * lineGap}
            stroke="rgba(255,255,255,0.22)"
            strokeWidth="1"
          />
        ))}

        {/* Clef & Time signature */}
        <text x="22" y={staffTop + 34} fill="#a8e8ff" fontSize="22" fontFamily="serif">
          𝄞
        </text>
        <text x="41" y={staffTop + 19} fill="#e5e2e3" fontSize="12" fontFamily="JetBrains Mono, monospace">
          {doc.time_signature.numerator}
        </text>
        <text x="41" y={staffTop + 37} fill="#e5e2e3" fontSize="12" fontFamily="JetBrains Mono, monospace">
          {doc.time_signature.denominator}
        </text>

        {/* Optional 6-string Guitar TAB lines */}
        {hasTab && (
          <>
            <text x="20" y={tabTop + 26} fill="#ffb77b" fontSize="10" fontFamily="JetBrains Mono, monospace">
              T
            </text>
            <text x="20" y={tabTop + 40} fill="#ffb77b" fontSize="10" fontFamily="JetBrains Mono, monospace">
              A
            </text>
            <text x="20" y={tabTop + 54} fill="#ffb77b" fontSize="10" fontFamily="JetBrains Mono, monospace">
              B
            </text>
            {[0, 1, 2, 3, 4, 5].map((s) => (
              <line
                key={`t-${s}`}
                x1="36"
                x2={width - 16}
                y1={tabTop + s * tabGap}
                y2={tabTop + s * tabGap}
                stroke="rgba(255,183,123,0.22)"
                strokeWidth="1"
              />
            ))}
          </>
        )}

        {/* Events & measure barlines */}
        {events.map((ev, idx) => {
          const x = leftPad + idx * noteSpacing + 16
          const prevMeasure = idx > 0 ? events[idx - 1].measure : ev.measure
          const showBarline = idx > 0 && ev.measure !== prevMeasure
          const isActive = idx === activeIndex
          const y = ev.midi !== null ? midiToStaffY(ev.midi) : staffTop + 2 * lineGap

          return (
            <g
              key={ev.event_id}
              onClick={() => onSelectEvent?.(ev, idx)}
              className="cursor-pointer"
            >
              {showBarline && (
                <>
                  <line
                    x1={x - noteSpacing / 2}
                    x2={x - noteSpacing / 2}
                    y1={staffTop}
                    y2={staffTop + 4 * lineGap}
                    stroke="rgba(255,255,255,0.28)"
                    strokeWidth="1"
                  />
                  {hasTab && (
                    <line
                      x1={x - noteSpacing / 2}
                      x2={x - noteSpacing / 2}
                      y1={tabTop}
                      y2={tabTop + 5 * tabGap}
                      stroke="rgba(255,183,123,0.28)"
                      strokeWidth="1"
                    />
                  )}
                  <text
                    x={x - noteSpacing / 2 + 3}
                    y={staffTop - 10}
                    fill="#859398"
                    fontSize="10"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    M{ev.measure}
                  </text>
                </>
              )}

              {/* Active playhead column */}
              {isActive && (
                <rect
                  x={x - 16}
                  y={16}
                  width="32"
                  height={height - 28}
                  rx="4"
                  fill="rgba(0, 212, 255, 0.14)"
                  stroke="rgba(0, 212, 255, 0.45)"
                  strokeWidth="1"
                />
              )}

              {ev.kind === 'rest' || ev.midi === null ? (
                <rect
                  x={x - 6}
                  y={staffTop + 20}
                  width="12"
                  height="6"
                  fill={isActive ? '#00D4FF' : '#859398'}
                />
              ) : (
                <>
                  {/* Ledger line if above/below staff */}
                  {y < staffTop - 4 && (
                    <line x1={x - 10} x2={x + 10} y1={y} y2={y} stroke="rgba(255,255,255,0.35)" />
                  )}
                  {y > staffTop + 4 * lineGap + 4 && (
                    <line x1={x - 10} x2={x + 10} y1={y} y2={y} stroke="rgba(255,255,255,0.35)" />
                  )}

                  {/* Note head */}
                  <ellipse
                    cx={x}
                    cy={y}
                    rx="6.2"
                    ry="4.4"
                    transform={`rotate(-18 ${x} ${y})`}
                    fill={ev.duration_beats >= 2 ? '#101012' : isActive ? '#00D4FF' : '#e5e2e3'}
                    stroke={isActive ? '#00D4FF' : '#e5e2e3'}
                    strokeWidth="1.6"
                  />
                  {/* Stem */}
                  <line
                    x1={x + 5.5}
                    x2={x + 5.5}
                    y1={y}
                    y2={y - 26}
                    stroke={isActive ? '#00D4FF' : '#e5e2e3'}
                    strokeWidth="1.25"
                  />
                  {/* Pitch label */}
                  <text
                    x={x}
                    y={staffTop + 4 * lineGap + 24}
                    textAnchor="middle"
                    fill={isActive ? '#00D4FF' : '#9ca7ad'}
                    fontSize="10"
                    fontFamily="JetBrains Mono, monospace"
                  >
                    {ev.pitch_name}
                  </text>
                  {/* Violin bowing */}
                  {ev.bowing && (
                    <text
                      x={x}
                      y={staffTop - 12}
                      textAnchor="middle"
                      fill="#ffb77b"
                      fontSize="10"
                      fontFamily="JetBrains Mono, monospace"
                    >
                      {ev.bowing === 'down' ? 'Π' : 'V'}
                    </text>
                  )}
                  {/* Guitar TAB fret */}
                  {hasTab && ev.string_index && ev.fret !== undefined && (
                    <g>
                      <rect
                        x={x - 9}
                        y={tabTop + (ev.string_index - 1) * tabGap - 7}
                        width="18"
                        height="14"
                        rx="2"
                        fill="#101012"
                      />
                      <text
                        x={x}
                        y={tabTop + (ev.string_index - 1) * tabGap + 4}
                        textAnchor="middle"
                        fill={isActive ? '#00D4FF' : '#ffb77b'}
                        fontSize="11"
                        fontWeight="600"
                        fontFamily="JetBrains Mono, monospace"
                      >
                        {ev.fret}
                      </text>
                    </g>
                  )}
                </>
              )}
            </g>
          )
        })}
      </svg>
    </div>
  )
}
