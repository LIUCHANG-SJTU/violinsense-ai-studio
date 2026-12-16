import type { ScoreEventTS } from '../lib/musicir'

interface ScoreCanvasProps {
  events: ScoreEventTS[]
  /** 每小节拍数(numerator * 4 / denominator) — 决定小节线 x 与 measure 推导。 */
  beatsPerMeasure: number
  timeSignature?: { numerator: number; denominator: number }
  selectedId?: string | null
  /** 播放光标位置(beats); null 隐藏。渲染为 data-testid="ss-cursor"。 */
  cursorOnset?: number | null
  playingId?: string | null
  loopRange?: { startMeasure: number; endMeasure: number } | null
  showTab?: boolean
  onSelectEvent?: (ev: ScoreEventTS) => void
}

/**
 * 轻量自绘 SVG 五线谱渲染器(V1.0-F 工作站)。
 *
 * 渲染方案决策: 仓库依赖中无 OpenSheetMusicDisplay / alphaTab 且网络受限
 * (web/package.json 仅 react/react-router), 故不安装制谱库 — 用本组件按
 * MusicIR 事件自绘: 五线五间、treble 音域映射(E4=下加一线)、音符头/符干/
 * 临时加线、onset→x 线性映射、小节线、休止符与播放光标(ss-cursor)。
 * 诚实边界: 这是"近似记谱"(无调号升降自动推导、无连拍符尾/附点、谱面 x
 * 与 onset 成正比不按拍值缩放) — 编辑定位与试听跟随用途足够, 不足以出版
 * 级排版。弦/品存在时附加 6 线 TAB(沿用旧组件能力)。
 *
 * Lightweight self-drawn SVG staff. No OSMD/alphaTab is available in the
 * dependency list (and the network is restricted), so notation is drawn from
 * MusicIR events: 5 staff lines, treble-clef pitch mapping (E4 = bottom line),
 * note heads/stems/ledger lines, linear onset->x mapping, measure barlines,
 * rests and a playback cursor (data-testid="ss-cursor"). Honest limitation:
 * approximate notation (no key-signature accidental derivation, no beams/
 * dots, x proportional to onset rather than note value) — fit for editing and
 * audition follow-along, not for publication-grade engraving.
 */

// 布局常量(px): 左侧留给谱号/拍号, 每拍固定像素宽
const LEFT_PAD = 64
const RIGHT_PAD = 48
const PX_PER_BEAT = 52
const STAFF_TOP = 40
const LINE_GAP = 13
const STAFF_BOTTOM = STAFF_TOP + 4 * LINE_GAP
const LABEL_Y = STAFF_BOTTOM + 28
const TAB_TOP = 158
const TAB_GAP = 13

// 主题色: 结构用 currentColor 随主题; 选中/播放用页面既有铜色/青色 accent
const COLOR_SELECT = '#b87333'
const COLOR_PLAY = '#2ea89c'

/** MIDI → treble 谱面行(step, 半线距单位; E4=底线=0, F5=顶线=8)。 */
function midiToSteps(midi: number): number {
  return Math.round(((midi - 64) * 7) / 12)
}

function stepsToY(steps: number): number {
  return STAFF_BOTTOM - steps * (LINE_GAP / 2)
}

export function ScoreCanvas({
  events,
  beatsPerMeasure,
  timeSignature,
  selectedId = null,
  cursorOnset = null,
  playingId = null,
  loopRange = null,
  showTab,
  onSelectEvent,
}: ScoreCanvasProps) {
  const hasTab = showTab ?? events.some((e) => e.fret !== undefined)
  // 总拍数: 至少一小节, 取最后事件结束拍; 宽度随 onset 线性增长(横向滚动)
  const totalBeats = Math.max(
    beatsPerMeasure,
    ...events.map((e) => e.onset_beats + e.duration_beats),
  )
  const width = Math.max(680, LEFT_PAD + totalBeats * PX_PER_BEAT + RIGHT_PAD)
  const height = hasTab ? TAB_TOP + 6 * TAB_GAP + 24 : LABEL_Y + 26
  const xFor = (onset: number) => LEFT_PAD + onset * PX_PER_BEAT
  const nMeasures = Math.max(1, Math.ceil(totalBeats / beatsPerMeasure))

  return (
    <div className="studio-inset w-full overflow-x-auto rounded-lg p-3">
      <svg
        data-testid="score-canvas"
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        className="block select-none"
      >
        {/* 循环区间底色(按小节块) / loop-range shading per measure */}
        {loopRange &&
          Array.from({ length: Math.max(0, loopRange.endMeasure - loopRange.startMeasure + 1) }, (_, i) => {
            const m = loopRange.startMeasure + i
            const x = xFor((m - 1) * beatsPerMeasure)
            return (
              <rect
                key={`loop-${m}`}
                x={x}
                y={STAFF_TOP - 10}
                width={beatsPerMeasure * PX_PER_BEAT}
                height={LABEL_Y - STAFF_TOP + 16}
                fill={COLOR_PLAY}
                fillOpacity="0.04"
                rx="4"
              />
            )
          })}

        {/* 五线 / 5 staff lines */}
        {[0, 1, 2, 3, 4].map((i) => (
          <line
            key={`staff-${i}`}
            x1={16}
            x2={width - 16}
            y1={STAFF_TOP + i * LINE_GAP}
            y2={STAFF_TOP + i * LINE_GAP}
            stroke="currentColor"
            strokeOpacity="0.22"
            strokeWidth="1"
          />
        ))}

        {/* 谱号与拍号 / treble clef + time signature */}
        <text x={20} y={STAFF_TOP + 4 * LINE_GAP - 2} fill="currentColor" fontSize="30" fontFamily="serif">
          𝄞
        </text>
        {timeSignature && (
          <>
            <text x={44} y={STAFF_TOP + 2 * LINE_GAP - 4} textAnchor="middle" fill="currentColor" fontSize="13" fontWeight="600">
              {timeSignature.numerator}
            </text>
            <text x={44} y={STAFF_TOP + 3 * LINE_GAP + 6} textAnchor="middle" fill="currentColor" fontSize="13" fontWeight="600">
              {timeSignature.denominator}
            </text>
          </>
        )}

        {/* 小节线与编号 / measure barlines + numbers */}
        {Array.from({ length: nMeasures + 1 }, (_, i) => i).map((m) => {
          const x = xFor(m * beatsPerMeasure)
          return (
            <g key={`bar-${m}`}>
              {m > 0 && (
                <line x1={x} x2={x} y1={STAFF_TOP} y2={STAFF_BOTTOM} stroke="currentColor" strokeOpacity="0.3" strokeWidth="1" />
              )}
              {m > 0 && (
                <text x={x + 4} y={STAFF_TOP - 12} fill="currentColor" fillOpacity="0.55" fontSize="10">
                  M{m}
                </text>
              )}
              {hasTab && m > 0 && (
                <line x1={x} x2={x} y1={TAB_TOP} y2={TAB_TOP + 5 * TAB_GAP} stroke={COLOR_SELECT} strokeOpacity="0.3" strokeWidth="1" />
              )}
            </g>
          )
        })}

        {/* TAB 六线(存在弦/品数据时) / optional 6-line TAB */}
        {hasTab && (
          <>
            {[0, 1, 2, 3, 4, 5].map((s) => (
              <line
                key={`tab-${s}`}
                x1={16}
                x2={width - 16}
                y1={TAB_TOP + s * TAB_GAP}
                y2={TAB_TOP + s * TAB_GAP}
                stroke={COLOR_SELECT}
                strokeOpacity="0.22"
                strokeWidth="1"
              />
            ))}
            <text x={20} y={TAB_TOP + 5 * TAB_GAP + 4} fill={COLOR_SELECT} fontSize="10" fontWeight="700">
              TAB
            </text>
          </>
        )}

        {/* 事件 / note & rest glyphs */}
        {events.map((e) => {
          const x = xFor(e.onset_beats)
          const isSelected = selectedId === e.event_id
          const isPlaying = playingId === e.event_id
          const accent = isPlaying ? COLOR_PLAY : isSelected ? COLOR_SELECT : 'currentColor'
          // 提前固定 step(避免闭包内 e.midi 联合类型收窄丢失)
          const noteSteps = e.midi !== null ? midiToSteps(e.midi) : 0
          const y = e.midi !== null ? stepsToY(noteSteps) : STAFF_TOP + 2 * LINE_GAP
          return (
            <g
              key={e.event_id}
              data-testid="ss-note"
              data-event-id={e.event_id}
              data-pitch={e.midi !== null ? String(e.midi) : undefined}
              data-onset={e.onset_beats}
              onClick={() => onSelectEvent?.(e)}
              className="cursor-pointer"
            >
              {e.kind === 'rest' || e.midi === null ? (
                // 休止符: >=1.75 拍画整/二分休止小节, 否则四分休止折线 + 时值标签
                e.duration_beats >= 1.75 ? (
                  <>
                    <rect
                      x={x - 6}
                      y={e.duration_beats >= 3.5 ? STAFF_TOP + 3 * LINE_GAP : STAFF_TOP + 2 * LINE_GAP}
                      width="12"
                      height="6"
                      fill={accent}
                    />
                    <text x={x} y={LABEL_Y} textAnchor="middle" fontSize="10" fill={accent} fillOpacity="0.8">
                      R({e.duration_beats})
                    </text>
                  </>
                ) : (
                  <>
                    <polyline
                      points={`${x - 3},${STAFF_TOP + 2 * LINE_GAP - 8} ${x + 3},${STAFF_TOP + 2 * LINE_GAP - 2} ${x - 3},${STAFF_TOP + 2 * LINE_GAP + 4} ${x + 3},${STAFF_TOP + 2 * LINE_GAP + 10}`}
                      fill="none"
                      stroke={accent}
                      strokeWidth="1.6"
                    />
                    <text x={x} y={LABEL_Y} textAnchor="middle" fontSize="10" fill={accent} fillOpacity="0.8">
                      R({e.duration_beats})
                    </text>
                  </>
                )
              ) : (
                <>
                  {/* 临时加线: 越出五线的偶数 step(线位置) / ledger lines */}
                  {Array.from({ length: Math.ceil(noteSteps / 2) - 4 }, (_, i) => 10 + i * 2)
                    .filter((s) => s <= noteSteps)
                    .map((s) => (
                      <line key={`led-u-${s}`} x1={x - 9} x2={x + 9} y1={stepsToY(s)} y2={stepsToY(s)} stroke={accent} strokeOpacity="0.5" strokeWidth="1" />
                    ))}
                  {Array.from({ length: Math.ceil(-noteSteps / 2) }, (_, i) => -2 - i * 2)
                    .filter((s) => s >= noteSteps)
                    .map((s) => (
                      <line key={`led-d-${s}`} x1={x - 9} x2={x + 9} y1={stepsToY(s)} y2={stepsToY(s)} stroke={accent} strokeOpacity="0.5" strokeWidth="1" />
                    ))}
                  {/* 符干方向: 中线(B4)以下向上, 其余向下 / stem direction */}
                  <line
                    x1={noteSteps <= 6 ? x + 5.8 : x - 5.8}
                    x2={noteSteps <= 6 ? x + 5.8 : x - 5.8}
                    y1={y}
                    y2={noteSteps <= 6 ? y - 3.5 * LINE_GAP : y + 3.5 * LINE_GAP}
                    stroke={accent}
                    strokeWidth="1.3"
                  />
                  {/* 音符头: >=2 拍空心(二分及以上), 否则实心 */}
                  <ellipse
                    cx={x}
                    cy={y}
                    rx="6.2"
                    ry="4.4"
                    transform={`rotate(-18 ${x} ${y})`}
                    fill={e.duration_beats >= 2 ? 'none' : accent}
                    stroke={accent}
                    strokeWidth="1.6"
                  />
                  <text x={x} y={LABEL_Y} textAnchor="middle" fontSize="10" fill={accent} fillOpacity="0.72">
                    {e.pitch_name}
                  </text>
                  {/* 弓法标记(小提琴) / bowing marks */}
                  {e.bowing && (
                    <text x={x} y={STAFF_TOP - 16} textAnchor="middle" fontSize="10" fill={COLOR_SELECT} fontWeight="700">
                      {e.bowing === 'down' ? '∏' : 'V'}
                    </text>
                  )}
                  {/* 吉他 TAB 品位 / TAB fret */}
                  {hasTab && e.string_index && e.fret !== undefined && (
                    <text
                      x={x}
                      y={TAB_TOP + (e.string_index - 1) * TAB_GAP + 4}
                      textAnchor="middle"
                      fontSize="11"
                      fontWeight="600"
                      fill={COLOR_PLAY}
                    >
                      {e.fret < 0 ? '!' : e.fret}
                    </text>
                  )}
                </>
              )}
            </g>
          )
        })}

        {events.length === 0 && (
          <text x={LEFT_PAD} y={STAFF_TOP + 2 * LINE_GAP + 5} fontSize="12" fill="currentColor" fillOpacity="0.55">
            empty part — add notes from the editor toolbar / 空声部 — 从编辑工具栏添加音符
          </text>
        )}

        {/* 播放光标: 竖线 + 顶部三角, 位置 = xFor(cursorOnset) / playback cursor */}
        {cursorOnset !== null && (
          <g data-testid="ss-cursor">
            <line
              x1={xFor(cursorOnset)}
              x2={xFor(cursorOnset)}
              y1={STAFF_TOP - 12}
              y2={LABEL_Y + 4}
              stroke={COLOR_PLAY}
              strokeWidth="2"
            />
            <polygon
              points={`${xFor(cursorOnset) - 5},${STAFF_TOP - 12} ${xFor(cursorOnset) + 5},${STAFF_TOP - 12} ${xFor(cursorOnset)},${STAFF_TOP - 5}`}
              fill={COLOR_PLAY}
            />
          </g>
        )}
      </svg>
    </div>
  )
}
