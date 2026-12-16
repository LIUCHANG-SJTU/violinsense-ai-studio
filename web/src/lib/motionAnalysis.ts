/**
 * 运动分析纯函数库(V1.0 工作流 M)。
 * Motion analysis pure functions (V1.0 flow M).
 *
 * 范围 / Scope:
 *  - 本文件零依赖、零浏览器 API: 输入关键点数组 → 输出角度/轨迹/姿态指标,
 *    node --test 可直接运行(见 web/tests/motionAnalysis.unit.test.mjs)。
 *    Zero dependencies, zero browser APIs: keypoints in → metrics out; runs
 *    under plain node (see web/tests/motionAnalysis.unit.test.mjs).
 *  - 坐标系: MediaPipe 归一化坐标 x,y ∈ [0,1](x 沿画面宽、y 沿画面高, 左上
 *    原点, y 向下)。像素坐标先经 normalizePixelKeypoints 归一。
 *    Coordinates: MediaPipe normalized x,y ∈ [0,1] (origin top-left, y down).
 *    Pixel inputs must go through normalizePixelKeypoints first.
 *  - 关键点索引 = MediaPipe BlazePose 33 点标准(11 左肩 / 12 右肩 / 13 左肘 /
 *    14 右肘 / 15 左腕 / 16 右腕 / 23 左髋 / 24 右髋, 左右为受试者解剖学
 *    左右, 镜像预览时与观众视角相反)。
 *    Keypoint indices follow the BlazePose 33-point spec (subject's anatomical
 *    left/right — inverted vs. the viewer when the preview is mirrored).
 *
 * 诚实边界 / Honest limits:
 *  - 所有指标来自单目 2D 投影: 角度是画面平面内投影角, 轨迹长度按画面尺度
 *    或躯干长度归一(无量纲), 都不是物理空间量。单目 z(深度)只开放为
 *    experimental 字段, 禁止作为确定性物理输出(调用方必须展示
 *    EXPERIMENTAL_NOTICE_3D)。
 *    All metrics come from a monocular 2D projection: angles are in-plane
 *    projected angles and trajectory lengths are dimensionless (normalized by
 *    frame or torso size) — never physical-space quantities. Monocular depth
 *    (z) is exposed only behind an experimental flag; callers MUST surface
 *    EXPERIMENTAL_NOTICE_3D. Monocular 3D must not be presented as
 *    deterministic physical output.
 *  - visibility < 0.5 的关键点视为遮挡, 不参与确定性输出(角度/指标返回 null
 *    并给出遮挡清单), 不伪造数值。
 *    Landmarks with visibility < 0.5 are treated as occluded: deterministic
 *    outputs return null with an occlusion list instead of fabricated values.
 *  - 普通关键点检测 ≠ 专业演奏纠错: 本库只描述画面内几何, 不评估演奏质量。
 *    Generic landmark detection is NOT professional performance coaching:
 *    this library describes in-frame geometry only.
 */

// ---- 关键点索引(BlazePose 33) / Pose landmark indices (BlazePose 33) --------
export const POSE_LEFT_SHOULDER = 11
export const POSE_RIGHT_SHOULDER = 12
export const POSE_LEFT_ELBOW = 13
export const POSE_RIGHT_ELBOW = 14
export const POSE_LEFT_WRIST = 15
export const POSE_RIGHT_WRIST = 16
export const POSE_LEFT_HIP = 23
export const POSE_RIGHT_HIP = 24

export const HAND_LANDMARK_COUNT = 21
export const POSE_LANDMARK_COUNT = 33

/** 遮挡判定门限(任务规格: visibility<0.5 → 遮挡)。 */
/** Occlusion gate (task spec: visibility<0.5 → occluded). */
export const VISIBILITY_GATE = 0.5

/**
 * 单目 3D 实验性标注文案(调用方必须原样展示, 不得删除或改写成确定性表述)。
 * Monocular-3D experimental notice (callers MUST surface this verbatim —
 * never delete it or reword it into deterministic phrasing).
 */
export const EXPERIMENTAL_NOTICE_3D = {
  en: 'Monocular depth (z) is an experimental projection artifact — NOT a deterministic physical measurement.',
  zh: '单目深度(z)为实验性投影量 — 不构成确定性物理测量。',
} as const

// ---- 类型 / Types ------------------------------------------------------------

export interface MotionKeypoint {
  x: number
  y: number
  z: number
  visibility: number
}

/** 轨迹采样: 时间戳(ms, 由调用方时钟注入)+ 归一化平面坐标。 */
/** Trajectory sample: caller-clock timestamp (ms) + normalized planar coords. */
export interface TrajectorySample {
  tMs: number
  x: number
  y: number
  /** 可选单目深度(仅 experimental 用途)。Optional monocular depth (experimental only). */
  z?: number
  visibility: number
}

export interface PoseAngles {
  /** 运弓臂(BLZ 12/14/16): 右肩-右肘-右腕 投影角。Bow arm elbow angle. */
  bowElbowDeg: number | null
  /** 运弓臂躯干-肩-肘 投影角(抬臂程度)。Bow arm torso-shoulder-elbow angle. */
  bowShoulderDeg: number | null
  /** 按弦臂(BLZ 11/13/15): 左肩-左肘-左腕 投影角。Fingering arm elbow angle. */
  fingeringElbowDeg: number | null
  /** 参与计算但被门限剔除的关键点名。Keypoints excluded by the gate. */
  occluded: string[]
}

export interface ShoulderMetrics {
  /** 双肩连线与画面水平线的夹角(°, 正=左肩高)。0° = level. */
  tiltDeg: number | null
  /**
   * 左肩相对右肩的抬升量 / 躯干长度(无量纲)。正值 = 左肩更高
   * (持琴侧抬高参考)。
   * Left-shoulder raise over right, normalized by torso length. Positive =
   * left shoulder higher (instrument-hold tilt reference).
   */
  leftRaiseTorso: number | null
  occluded: boolean
}

export interface TrajectoryStats {
  sampleCount: number
  durationSec: number
  /** 可用(未被门限剔除)样本数。Usable (gate-passing) samples. */
  usableCount: number
  /** 弧长(归一化画面单位)。Arc length in normalized frame units. */
  arcLength: number | null
  /** 弧长 / 躯干长度(尺度不变, 实验性 2D 投影)。Arc length in torso units. */
  arcLengthTorso: number | null
  /** 直线度 = 端点位移 / 弧长 ∈ (0,1](1 = 严格直线)。Straightness 0..1. */
  straightness: number | null
  /** 平滑度 = 相邻段方向变化均角(°, 越低越平滑)。Direction-change mean (°). */
  smoothnessDeg: number | null
  /** 被门限剔除的样本数(含首尾剔除导致的中断段)。Occluded sample count. */
  occludedCount: number
  start: { x: number; y: number } | null
  end: { x: number; y: number } | null
}

// ---- 基础几何 / Basic geometry ----------------------------------------------

/** 两点距离(归一化平面)。Euclidean distance on the normalized plane. */
export function distance2D(
  a: { x: number; y: number },
  b: { x: number; y: number },
): number {
  return Math.hypot(b.x - a.x, b.y - a.y)
}

/** 单点遮挡判定。Single-point occlusion check. */
export function isUsable(kp: { visibility: number }, gate: number = VISIBILITY_GATE): boolean {
  return Number.isFinite(kp.visibility) && kp.visibility >= gate
}

/** 一组关键点中被门限判为遮挡的数量。Count of gate-flagged (occluded) keypoints. */
export function countOccluded(kps: Array<{ visibility: number }>, gate: number = VISIBILITY_GATE): number {
  return kps.filter((k) => !isUsable(k, gate)).length
}

// ---- 叠加层拓扑 / Overlay topology ---------------------------------------------
// 绘制用骨架连线(索引对): 覆盖层只画姿态相关的躯干/双臂链, 不画全身全部
// 连线(面部/下肢对持琴分析无增益, 减少视觉噪声)。
// Skeleton edges (index pairs) for the overlay: posture-relevant torso/arm
// chains only — face/leg chains add no value for violin-hold analysis.

export const POSE_OVERLAY_EDGES: ReadonlyArray<readonly [number, number]> = [
  [POSE_LEFT_SHOULDER, POSE_RIGHT_SHOULDER],   // 双肩线 / shoulder line
  [POSE_LEFT_SHOULDER, POSE_LEFT_HIP],         // 左躯干 / left torso
  [POSE_RIGHT_SHOULDER, POSE_RIGHT_HIP],       // 右躯干 / right torso
  [POSE_LEFT_HIP, POSE_RIGHT_HIP],             // 髋线 / hip line
  [POSE_LEFT_SHOULDER, POSE_LEFT_ELBOW],       // 左上臂 / left upper arm
  [POSE_LEFT_ELBOW, POSE_LEFT_WRIST],          // 左前臂 / left forearm
  [POSE_RIGHT_SHOULDER, POSE_RIGHT_ELBOW],     // 右上臂 / right upper arm
  [POSE_RIGHT_ELBOW, POSE_RIGHT_WRIST],        // 右前臂 / right forearm
]

/** MediaPipe 21 点手部拓扑(官方 HAND_CONNECTIONS 等价, 自带 palm 环)。 */
/** MediaPipe 21-point hand topology (equivalent to official HAND_CONNECTIONS). */
export const HAND_OVERLAY_EDGES: ReadonlyArray<readonly [number, number]> = [
  [0, 1], [1, 2], [2, 3], [3, 4],
  [0, 5], [5, 6], [6, 7], [7, 8],
  [5, 9], [9, 10], [10, 11], [11, 12],
  [9, 13], [13, 14], [14, 15], [15, 16],
  [13, 17], [17, 18], [18, 19], [19, 20],
  [0, 17],
]

/**
 * 向量夹角(顶点 b): 返回 0..180°, 任一向量长度为 0 → null。
 * Angle at vertex b between a and c in degrees (0..180); null for zero-length
 * vectors.
 */
export function angleAtDeg(
  a: { x: number; y: number },
  b: { x: number; y: number },
  c: { x: number; y: number },
): number | null {
  const v1x = a.x - b.x
  const v1y = a.y - b.y
  const v2x = c.x - b.x
  const v2y = c.y - b.y
  const n1 = Math.hypot(v1x, v1y)
  const n2 = Math.hypot(v2x, v2y)
  if (n1 < 1e-9 || n2 < 1e-9) return null
  const cos = (v1x * v2x + v1y * v2y) / (n1 * n2)
  return Math.acos(Math.min(1, Math.max(-1, cos))) * (180 / Math.PI)
}

// ---- 坐标归一化 / Coordinate normalization -----------------------------------

/**
 * 像素坐标 → 归一化坐标(按画面尺度: x/宽、y/高)。
 * 非有限或非正画幅 → 返回原值并保持原样(调用方自行处置), 不静默编造。
 * Pixel coords → normalized (x/frameW, y/frameH). Non-finite or non-positive
 * frame sizes pass the input through unchanged — never silently fabricated.
 */
export function normalizePixelKeypoints(
  points: Array<{ x: number; y: number; z?: number; visibility?: number }>,
  frameW: number,
  frameH: number,
): MotionKeypoint[] {
  const valid = Number.isFinite(frameW) && Number.isFinite(frameH) && frameW > 0 && frameH > 0
  return points.map((p) => ({
    x: valid ? p.x / frameW : p.x,
    y: valid ? p.y / frameH : p.y,
    z: valid && typeof p.z === 'number' ? p.z / frameW : (p.z ?? 0),
    visibility: p.visibility ?? 1,
  }))
}

/**
 * 躯干尺度: 双肩中点到双髋中点的归一化平面距离。
 * 用于把轨迹长度表达成无量纲"躯干单位"(部分抵消拍摄距离差异);
 * 任一关键点遮挡 → null(不降级到部分估算)。
 * Torso scale: distance from the shoulder midpoint to the hip midpoint.
 * Trajectory lengths can be expressed in these dimensionless torso units to
 * partially cancel camera-distance differences. null when any of the four
 * anchors is occluded (no partial-estimate fallback).
 */
export function torsoScale(pose: MotionKeypoint[]): number | null {
  const ls = pose[POSE_LEFT_SHOULDER]
  const rs = pose[POSE_RIGHT_SHOULDER]
  const lh = pose[POSE_LEFT_HIP]
  const rh = pose[POSE_RIGHT_HIP]
  if (!ls || !rs || !lh || !rh) return null
  // 注意: 不能直接 every(isUsable) — every 会把数组索引当第二参(gate)传入。
  // NB: never pass isUsable bare to every/filter — the array index would be
  // forwarded as the gate argument.
  if (![ls, rs, lh, rh].every((kp) => isUsable(kp))) return null
  const smx = (ls.x + rs.x) / 2
  const smy = (ls.y + rs.y) / 2
  const hmx = (lh.x + rh.x) / 2
  const hmy = (lh.y + rh.y) / 2
  const d = Math.hypot(smx - hmx, smy - hmy)
  return d > 1e-6 ? d : null
}

// ---- 姿态角度 / Pose angles --------------------------------------------------

/**
 * 肩-肘-腕链投影角集合。遮挡关键点 → 对应指标 null + occluded 清单。
 * Shoulder-elbow-wrist chain projected angles; occluded anchors yield null
 * plus an occlusion list.
 */
export function computePoseAngles(pose: MotionKeypoint[]): PoseAngles {
  const idx = {
    rs: POSE_RIGHT_SHOULDER,
    re: POSE_RIGHT_ELBOW,
    rw: POSE_RIGHT_WRIST,
    ls: POSE_LEFT_SHOULDER,
    le: POSE_LEFT_ELBOW,
    lw: POSE_LEFT_WRIST,
    rh: POSE_RIGHT_HIP,
  }
  const occluded: string[] = []
  const seen = new Set<string>()
  const need = (i: number, name: string): boolean => {
    const p = pose[i]
    if (!p || !isUsable(p)) {
      if (!seen.has(name)) {
        seen.add(name)
        occluded.push(name)
      }
      return false
    }
    return true
  }
  // 数组收集 + every: 全部求值(无短路), 即使部分关键点已遮挡,
  // occluded 清单也要收全。
  // Array collection + every: evaluates all checks (no short-circuit) so the
  // occlusion list stays complete even when earlier anchors already failed.
  const bowOk = [
    need(idx.rs, 'right_shoulder'),
    need(idx.re, 'right_elbow'),
    need(idx.rw, 'right_wrist'),
  ].every(Boolean)
  const shoulderOk = [
    need(idx.rh, 'right_hip'),
    need(idx.rs, 'right_shoulder'),
    need(idx.re, 'right_elbow'),
  ].every(Boolean)
  const fingeringOk = [
    need(idx.ls, 'left_shoulder'),
    need(idx.le, 'left_elbow'),
    need(idx.lw, 'left_wrist'),
  ].every(Boolean)

  return {
    bowElbowDeg: bowOk ? angleAtDeg(pose[idx.rs], pose[idx.re], pose[idx.rw]) : null,
    bowShoulderDeg: shoulderOk ? angleAtDeg(pose[idx.rh], pose[idx.rs], pose[idx.re]) : null,
    fingeringElbowDeg: fingeringOk ? angleAtDeg(pose[idx.ls], pose[idx.le], pose[idx.lw]) : null,
    occluded,
  }
}

// ---- 持琴姿态 / Instrument-hold posture --------------------------------------

/**
 * 双肩相对位置指标(持琴姿态参考: 小提琴演奏者左肩通常略抬高且躯干略侧倾)。
 * 仅描述画面内几何, 不评估姿态对错(评审边界: 关键点检测≠演奏纠错)。
 * Shoulder relative-position metrics (instrument-hold reference: violinists
 * usually raise the left shoulder slightly). In-frame geometry only — this is
 * NOT a quality judgment (generic landmarks ≠ performance coaching).
 */
export function computeShoulderMetrics(pose: MotionKeypoint[]): ShoulderMetrics {
  const ls = pose[POSE_LEFT_SHOULDER]
  const rs = pose[POSE_RIGHT_SHOULDER]
  const scale = torsoScale(pose)
  if (!ls || !rs || !isUsable(ls) || !isUsable(rs)) {
    return { tiltDeg: null, leftRaiseTorso: null, occluded: true }
  }
  // 画面 y 向下 → dy = rs.y - ls.y > 0 表示左肩更高。
  // Frame y points down → dy > 0 means the left shoulder is higher.
  const dx = rs.x - ls.x
  const dy = rs.y - ls.y
  if (Math.hypot(dx, dy) < 1e-9) {
    return { tiltDeg: null, leftRaiseTorso: null, occluded: false }
  }
  const tiltDeg = Math.atan2(-dy, dx) * (180 / Math.PI)
  return {
    tiltDeg,
    leftRaiseTorso: scale !== null ? dy / scale : null,
    occluded: false,
  }
}

// ---- 运弓轨迹 / Bow trajectory ------------------------------------------------

/**
 * 轨迹平滑: 滑动平均(窗口 2k+1, 端点截断), 只对可用样本插值。
 * Trajectory smoothing: centered moving average (window 2k+1, truncated at
 * the ends) over usable samples only.
 */
export function smoothTrajectory(
  samples: TrajectorySample[],
  halfWindow: number = 2,
): TrajectorySample[] {
  if (halfWindow < 1 || samples.length < 3) return samples.slice()
  const out: TrajectorySample[] = []
  for (let i = 0; i < samples.length; i++) {
    let sx = 0
    let sy = 0
    let n = 0
    for (let j = Math.max(0, i - halfWindow); j <= Math.min(samples.length - 1, i + halfWindow); j++) {
      if (!isUsable(samples[j])) continue
      sx += samples[j].x
      sy += samples[j].y
      n++
    }
    if (n === 0 || !isUsable(samples[i])) {
      out.push({ ...samples[i] })
      continue
    }
    out.push({ ...samples[i], x: sx / n, y: sy / n })
  }
  return out
}

/**
 * 运弓轨迹统计(弓臂腕点序列): 弧长 / 直线度 / 平滑度 / 遮挡计数。
 * 中断(遮挡剔除)的段不参与弧长(不跨遮挡跳变编造轨迹)。
 * Bow-wrist trajectory stats: arc length / straightness / smoothness /
 * occlusion count. Occlusion gaps break the path — no fabricated bridges.
 */
export function computeTrajectoryStats(
  samples: TrajectorySample[],
  torsoLen: number | null = null,
): TrajectoryStats {
  const usableIdx: number[] = []
  let occludedCount = 0
  for (let i = 0; i < samples.length; i++) {
    if (isUsable(samples[i])) usableIdx.push(i)
    else occludedCount++
  }
  const base: TrajectoryStats = {
    sampleCount: samples.length,
    durationSec: samples.length > 0 ? (samples[samples.length - 1].tMs - samples[0].tMs) / 1000 : 0,
    usableCount: usableIdx.length,
    arcLength: null,
    arcLengthTorso: null,
    straightness: null,
    smoothnessDeg: null,
    occludedCount,
    start: null,
    end: null,
  }
  if (usableIdx.length < 2) return base

  const first = samples[usableIdx[0]]
  const last = samples[usableIdx[usableIdx.length - 1]]
  let arc = 0
  for (let k = 1; k < usableIdx.length; k++) {
    // 仅累计时间相邻且都可用的连续样本; 遮挡剔除造成的索引跳跃按断开处理。
    // Only consecutive, both-usable samples accumulate; gate-induced index
    // jumps break the path.
    if (usableIdx[k] !== usableIdx[k - 1] + 1) continue
    arc += distance2D(samples[usableIdx[k - 1]], samples[usableIdx[k]])
  }
  const displacement = distance2D(first, last)
  const start = { x: first.x, y: first.y }
  const end = { x: last.x, y: last.y }

  // 平滑度: 相邻段方向变化角的均值(°)。直线 → 0°; 均匀圆弧 → 恒定小角。
  // Smoothness: mean direction-change angle between consecutive segments (°).
  let turnSum = 0
  let turnCount = 0
  for (let k = 1; k < usableIdx.length; k++) {
    if (usableIdx[k] !== usableIdx[k - 1] + 1) continue
    const i0 = usableIdx[k - 1]
    const i1 = usableIdx[k]
    const i2 = usableIdx[k + 1]
    if (i2 === undefined || i2 !== i1 + 1) continue
    const turn = angleAtDeg(samples[i0], samples[i1], samples[i2])
    if (turn !== null) {
      // 180°(折返)与 0°(共线)都计入: 折返=不平滑, 共线=平滑。
      // Both 180° (fold-back) and 0° (collinear) count: folding is rough,
      // collinear is smooth.
      turnSum += Math.abs(180 - turn)
      turnCount++
    }
  }

  return {
    ...base,
    arcLength: arc,
    arcLengthTorso: torsoLen !== null && torsoLen > 1e-6 ? arc / torsoLen : null,
    straightness: arc > 1e-9 ? displacement / arc : null,
    smoothnessDeg: turnCount > 0 ? turnSum / turnCount : null,
    start,
    end,
  }
}

/**
 * 单目深度跨度(max−min z): **实验性投影量**, 禁止作确定性物理输出。
 * 调用方必须同时展示 EXPERIMENTAL_NOTICE_3D。
 * Monocular depth span (max−min z): an EXPERIMENTAL projection artifact, NOT
 * a deterministic physical measurement. Callers MUST surface
 * EXPERIMENTAL_NOTICE_3D alongside it.
 */
export function computeDepthSpanZ(samples: TrajectorySample[]): {
  spanZ: number | null
  experimental: true
  notice: typeof EXPERIMENTAL_NOTICE_3D
} {
  const zs = samples
    .filter((s) => isUsable(s))
    .map((s) => s.z)
    .filter((z): z is number => typeof z === 'number' && Number.isFinite(z))
  return {
    spanZ: zs.length >= 2 ? Math.max(...zs) - Math.min(...zs) : null,
    experimental: true,
    notice: EXPERIMENTAL_NOTICE_3D,
  }
}

// ---- 时间轴同步(预留接口) / Timeline sync (reserved interface) ---------------

/**
 * 时间轴音符事件(结构兼容 musicir.ScoreEventTS, 纯函数库不直接依赖其模块)。
 * Timeline note events (structurally compatible with musicir.ScoreEventTS;
 * this dependency-free lib re-declares the needed fields).
 */
export interface TimelineNoteEvent {
  event_id: string
  onset_beats: number
  midi: number | null
}

/**
 * [预留] 视频时间 → 活跃乐谱事件索引(节奏线性占位映射)。
 *
 * 诚实边界: 这只是 tempo_bpm 线性插值占位,**不是**实时对齐 — 真实对齐需要
 * 音频/音符事件观测驱动(与 Ensemble observe 链路一致), 由后续工作流接入。
 * CausalFollowerTS(含错音/任意速度恢复)不在此实现, 也不得伪装。
 *
 * [Reserved] Video time → active-score event index via a tempo-linear
 * placeholder. Honest limit: this is NOT real alignment — real score
 * following needs audio/note-event observations (the Ensemble observe chain)
 * and belongs to a later flow. CausalFollowerTS behavior (wrong-note and
 * rubato recovery) is out of scope here and must not be faked.
 */
export function scoreIndexAtTime(
  events: TimelineNoteEvent[],
  tempoBpm: number,
  timeSec: number,
): { index: number; event: TimelineNoteEvent | null; placeholder: true } {
  if (events.length === 0 || !(tempoBpm > 0) || !(timeSec >= 0)) {
    return { index: -1, event: null, placeholder: true }
  }
  const beats = timeSec * (tempoBpm / 60)
  let idx = -1
  for (let i = 0; i < events.length; i++) {
    if (events[i].onset_beats <= beats + 1e-9) idx = i
    else break
  }
  return { index: idx, event: idx >= 0 ? events[idx] : null, placeholder: true }
}
