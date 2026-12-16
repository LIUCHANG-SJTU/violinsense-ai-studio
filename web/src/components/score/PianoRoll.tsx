/**
 * Piano Roll(R5 Agent X)— 自绘 SVG, 零新依赖。
 *
 * 设计:
 *  - x 轴 = onset(拍), y 轴 = MIDI 音高(倒置, 高音在上); 颜色按声部(voice 1..4)
 *  - 播放光标: cursorOnset(拍) → 竖线; 与 InstrumentAudioEngine 播放回调对齐
 *  - 可疑音符(suspiciousIds)琥珀描边; 选中音符高亮; 点击选择回调
 *  - 小节网格 + 小节号; 尺寸随事件范围自适应, 超宽横向滚动
 *  - 诚实边界: 这是钢琴卷帘视图, 不是五线谱记谱(五线谱见 ScoreCanvas 自绘谱面)
 *
 * EN: Self-drawn SVG piano roll, zero new npm dependencies. x = onset beats,
 * y = MIDI pitch (inverted), colors by voice, play cursor aligned with the
 * audio-clock callback, suspicious notes outlined, click-to-select. This is a
 * piano-roll view, not staff notation (see ScoreCanvas for the staff view).
 */
import type { ScoreEventTS } from '../../lib/musicir'

export interface PianoRollProps {
  events: ScoreEventTS[]
  beatsPerMeasure: number
  cursorOnset: number | null
  selectedId: string | null
  playingId: string | null
  suspiciousIds: Set<string>
  onSelectEvent: (ev: ScoreEventTS) => void
}

// 声部配色(设计系统语义色, 深/浅主题均可读) / voice palette (semantic tokens)
const VOICE_COLORS = ['#7dd3fc', '#f0abfc', '#86efac', '#fcd34d']
const CELL_H = 6          // 每 MIDI 半音像素 / px per semitone
const PX_PER_BEAT = 34
const MARGIN_L = 44       // 左侧音名轴 / left pitch axis
const MARGIN_T = 20       // 顶部小节号轴 / top measure axis

export function PianoRoll({
  events, beatsPerMeasure, cursorOnset, selectedId, playingId, suspiciousIds, onSelectEvent,
}: PianoRollProps) {
  const noteEvents = events.filter((e) => e.kind === 'note' && e.midi !== null)
  if (noteEvents.length === 0) {
    return (
      <div
        data-testid="piano-roll-empty"
        className="studio-inset rounded-lg p-6 text-center text-xs text-silver-meta"
      >
        Piano roll: no notes yet — transcribe/import first, or add notes in the editor.
      </div>
    )
  }
  const minMidi = Math.min(...noteEvents.map((e) => e.midi as number)) - 2
  const maxMidi = Math.max(...noteEvents.map((e) => e.midi as number)) + 2
  const maxOnset = Math.max(
    ...noteEvents.map((e) => e.onset_beats + e.duration_beats), 1)
  const measures = Math.max(1, Math.ceil(maxOnset / beatsPerMeasure))
  const width = Math.max(560, MARGIN_L + maxOnset * PX_PER_BEAT + 16)
  const height = MARGIN_T + (maxMidi - minMidi + 1) * CELL_H + 8
  const yFor = (midi: number) => MARGIN_T + (maxMidi - midi) * CELL_H
  const xFor = (onset: number) => MARGIN_L + onset * PX_PER_BEAT
  const gridLines = []
  for (let m = 0; m <= measures; m += 1) {
    const x = xFor(m * beatsPerMeasure)
    gridLines.push(
      <line key={`g${m}`} x1={x} y1={MARGIN_T} x2={x} y2={height - 4}
        stroke="currentColor" strokeOpacity={m % 4 === 0 ? 0.28 : 0.12}
        strokeWidth={1} />,
    )
    if (m < measures) {
      gridLines.push(
        <text key={`t${m}`} x={x + 4} y={12} fontSize={10}
          fill="currentColor" opacity={0.55}>
          M{m + 1}
        </text>,
      )
    }
  }
  // 八度参考线(C 每 12 半音) / octave reference lines at each C
  const octaveLines = []
  for (let midi = minMidi + 1; midi <= maxMidi; midi += 1) {
    if (midi % 12 === 0) {
      octaveLines.push(
        <line key={`o${midi}`} x1={MARGIN_L} y1={yFor(midi) + CELL_H}
          x2={width - 8} y2={yFor(midi) + CELL_H}
          stroke="currentColor" strokeOpacity={0.15} strokeDasharray="3 4" />,
      )
      octaveLines.push(
        <text key={`on${midi}`} x={4} y={yFor(midi) + CELL_H} fontSize={9}
          fill="currentColor" opacity={0.5}>
          C{Math.floor(midi / 12) - 1}
        </text>,
      )
    }
  }
  return (
    <div className="studio-inset overflow-x-auto rounded-lg" data-testid="piano-roll">
      <svg width={width} height={height} className="text-on-surface" role="img"
        aria-label="piano roll view of the score">
        {gridLines}
        {octaveLines}
        {noteEvents.map((ev) => {
          const midi = ev.midi as number
          const x = xFor(ev.onset_beats)
          const w = Math.max(5, ev.duration_beats * PX_PER_BEAT - 2)
          const y = yFor(midi) + 1
          const color = VOICE_COLORS[(ev.voice - 1) % VOICE_COLORS.length]
          const suspicious = suspiciousIds.has(ev.event_id)
          const selected = ev.event_id === selectedId
          const playing = ev.event_id === playingId
          return (
            <rect
              key={ev.event_id}
              data-testid={`pr-note-${ev.event_id}`}
              data-onset={ev.onset_beats}
              x={x} y={y} width={w} height={CELL_H - 2} rx={2}
              fill={color}
              fillOpacity={playing ? 1 : selected ? 0.95 : 0.78}
              stroke={suspicious ? '#f59e0b' : selected ? '#ffffff' : 'none'}
              strokeWidth={suspicious ? 2 : selected ? 1.5 : 0}
              className="cursor-pointer"
              onClick={() => onSelectEvent(ev)}
            >
              <title>{`${ev.pitch_name ?? ''} · M${ev.measure} · v${ev.voice} · ${ev.duration_beats} beats`}</title>
            </rect>
          )
        })}
        {cursorOnset !== null && (
          <line
            data-testid="pr-cursor"
            x1={xFor(cursorOnset)} y1={MARGIN_T}
            x2={xFor(cursorOnset)} y2={height - 4}
            stroke="#22d3ee" strokeWidth={2}
          />
        )}
      </svg>
    </div>
  )
}
