/**
 * motionAnalysis 纯函数单元测试(node:test, 零依赖, 合成关键点序列)。
 * motionAnalysis pure-function unit tests (node:test, zero deps, synthetic
 * keypoint sequences).
 *
 * 运行 / Run:
 *   cd web
 *   npx tsc src/lib/motionAnalysis.ts --outDir .test-tmp --module es2022 \
 *     --target es2022 --moduleResolution bundler --skipLibCheck
 *   node --test tests/motionAnalysis.unit.test.mjs
 *   (或 / or: npm run test:motion)
 *
 * 说明: motionAnalysis.ts 零依赖(无相对 import), tsc --outDir 单文件产物
 * 可直接被 node ESM 加载, 无需 esbuild 打包步骤(scoreEditor 测试因依赖
 * audioEngine 链才需要)。未并入 npm test 主脚本 — 遵循
 * tests/scoreEditor.unit.test.mjs 的同一范围纪律, 由集成方决定是否并入。
 * motionAnalysis.ts has zero imports, so a single-file tsc emit is directly
 * loadable by node ESM (no esbuild bundling needed, unlike scoreEditor which
 * pulls in the audioEngine graph). Not wired into the main npm test script —
 * same scope discipline as tests/scoreEditor.unit.test.mjs; the integrator
 * decides adoption.
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  HAND_OVERLAY_EDGES,
  POSE_OVERLAY_EDGES,
  POSE_LANDMARK_COUNT,
  HAND_LANDMARK_COUNT,
  POSE_LEFT_SHOULDER,
  POSE_RIGHT_SHOULDER,
  POSE_LEFT_ELBOW,
  POSE_RIGHT_ELBOW,
  POSE_LEFT_WRIST,
  POSE_RIGHT_WRIST,
  POSE_LEFT_HIP,
  POSE_RIGHT_HIP,
  VISIBILITY_GATE,
  EXPERIMENTAL_NOTICE_3D,
  angleAtDeg,
  countOccluded,
  isUsable,
  normalizePixelKeypoints,
  torsoScale,
  computePoseAngles,
  computeShoulderMetrics,
  computeTrajectoryStats,
  computeDepthSpanZ,
  smoothTrajectory,
  scoreIndexAtTime,
  distance2D,
} from '../.test-tmp/motionAnalysis.js'

/** 构造 33 点 pose 数组: 只填给定索引, 其余为不可见占位。 */
function mkPose(anchors) {
  const pose = Array.from({ length: POSE_LANDMARK_COUNT }, () => ({ x: 0, y: 0, z: 0, visibility: 0 }))
  for (const [idx, x, y, vis = 1] of anchors) {
    pose[idx] = { x, y, z: 0, visibility: vis }
  }
  return pose
}

/** 标准持琴姿态 fixture: 双肩/双髋成矩形(躯干尺度 0.2), 双臂自然下垂带弯。 */
function violinHoldPose({ occlude = null } = {}) {
  return mkPose([
    [POSE_LEFT_SHOULDER, 0.45, 0.3],
    [POSE_RIGHT_SHOULDER, 0.55, 0.3],
    [POSE_LEFT_HIP, 0.45, 0.5],
    [POSE_RIGHT_HIP, 0.55, 0.5],
    [POSE_LEFT_ELBOW, 0.38, 0.42],
    [POSE_LEFT_WRIST, 0.44, 0.52],
    [POSE_RIGHT_ELBOW, 0.68, 0.42],
    [POSE_RIGHT_WRIST, 0.78, 0.42, occlude === 'right_wrist' ? 0.3 : 1],
  ])
}

test('angleAtDeg: 直角/共线/零向量', () => {
  const b = { x: 0, y: 0 }
  // 直角: v1=(1,0), v2=(0,1) → 90°
  assert.ok(Math.abs(angleAtDeg({ x: 1, y: 0 }, b, { x: 0, y: 1 }) - 90) < 1e-9)
  // 共线同向 → 180°; 共线反向 → 0°
  assert.ok(Math.abs(angleAtDeg({ x: -1, y: 0 }, b, { x: 1, y: 0 }) - 180) < 1e-9)
  assert.ok(Math.abs(angleAtDeg({ x: 1, y: 0 }, b, { x: 2, y: 0 }) - 0) < 1e-9)
  // 零长度向量 → null(不伪造)
  assert.equal(angleAtDeg({ x: 0, y: 0 }, b, { x: 1, y: 0 }), null)
  assert.equal(angleAtDeg({ x: 1, y: 0 }, b, { x: 0, y: 0 }), null)
})

test('visibility 门限: 0.5 边界与计数', () => {
  assert.equal(VISIBILITY_GATE, 0.5)
  assert.equal(isUsable({ visibility: 0.5 }), true)
  assert.equal(isUsable({ visibility: 0.49 }), false)
  assert.equal(isUsable({ visibility: NaN }), false)
  assert.equal(countOccluded([{ visibility: 1 }, { visibility: 0.3 }, { visibility: 0.49 }]), 2)
})

test('normalizePixelKeypoints: 按画面尺度归一; 非法画幅原样透传', () => {
  const pts = normalizePixelKeypoints([{ x: 100, y: 200, visibility: 0.9 }], 400, 800)
  assert.equal(pts[0].x, 0.25)
  assert.equal(pts[0].y, 0.25)
  assert.equal(pts[0].visibility, 0.9)
  // 非法画幅: 原值透传(不静默编造)
  const passthrough = normalizePixelKeypoints([{ x: 100, y: 50 }], 0, 800)
  assert.equal(passthrough[0].x, 100)
  assert.equal(passthrough[0].y, 50)
})

test('torsoScale: 肩中点-髋中点距离; 遮挡 → null', () => {
  const pose = violinHoldPose()
  // 肩中点 (0.5,0.3), 髋中点 (0.5,0.5) → 0.2
  assert.ok(Math.abs(torsoScale(pose) - 0.2) < 1e-9)
  const occluded = mkPose([
    [POSE_LEFT_SHOULDER, 0.45, 0.3, 0.2],
    [POSE_RIGHT_SHOULDER, 0.55, 0.3],
    [POSE_LEFT_HIP, 0.45, 0.5],
    [POSE_RIGHT_HIP, 0.55, 0.5],
  ])
  assert.equal(torsoScale(occluded), null)
})

test('computePoseAngles: 运弓肘角 135° 合成序列; 遮挡腕 → null + occluded 清单', () => {
  // 右肩(0.6,0.3)/右肘(0.7,0.4)/右腕(0.8,0.4): 肘角 = 135°
  const pose = mkPose([
    [POSE_RIGHT_SHOULDER, 0.6, 0.3],
    [POSE_RIGHT_ELBOW, 0.7, 0.4],
    [POSE_RIGHT_WRIST, 0.8, 0.4],
    [POSE_RIGHT_HIP, 0.55, 0.5],
  ])
  const res = computePoseAngles(pose)
  assert.ok(Math.abs(res.bowElbowDeg - 135) < 1e-9, `bowElbowDeg=${res.bowElbowDeg}`)
  assert.ok(res.bowShoulderDeg > 0 && res.bowShoulderDeg < 180)
  assert.equal(res.fingeringElbowDeg, null) // 左臂未提供 → null
  assert.deepEqual(res.occluded, ['left_shoulder', 'left_elbow', 'left_wrist'])

  // 遮挡右腕: 肘角 null, 肩角仍可算(部分降级, occluded 收全)
  const occludedPose = violinHoldPose({ occlude: 'right_wrist' })
  const res2 = computePoseAngles(occludedPose)
  assert.equal(res2.bowElbowDeg, null)
  assert.ok(res2.bowShoulderDeg !== null)
  assert.ok(res2.occluded.includes('right_wrist'))
})

test('computeShoulderMetrics: 左肩高 → tilt 负角/正值提升量; 双肩遮挡 → occluded', () => {
  // 左肩(0.45,0.28) 高于右肩(0.55,0.30)(y 小 = 高, 画面 y 向下)
  const pose = mkPose([
    [POSE_LEFT_SHOULDER, 0.45, 0.28],
    [POSE_RIGHT_SHOULDER, 0.55, 0.3],
    [POSE_LEFT_HIP, 0.45, 0.5],
    [POSE_RIGHT_HIP, 0.55, 0.5],
  ])
  const m = computeShoulderMetrics(pose)
  // 约定: dy = rs.y - ls.y = +0.02 > 0 表示左肩更高;
  // tiltDeg = atan2(-dy, dx) = atan2(-0.02, 0.1) ≈ -11.31°
  assert.ok(Math.abs(m.tiltDeg - (Math.atan2(-0.02, 0.1) * 180) / Math.PI) < 1e-9)
  assert.ok(m.tiltDeg < 0) // 左肩高 → 负角
  // torsoScale = 肩中点(0.5,0.29) → 髋中点(0.5,0.5) = 0.21 → leftRaise = 0.02/0.21 > 0
  assert.ok(Math.abs(m.leftRaiseTorso - 0.02 / 0.21) < 1e-9)
  assert.ok(m.leftRaiseTorso > 0)
  assert.equal(m.occluded, false)

  const occluded = computeShoulderMetrics(
    mkPose([
      [POSE_LEFT_SHOULDER, 0.55, 0.3, 0.1],
      [POSE_RIGHT_SHOULDER, 0.45, 0.35],
    ]),
  )
  assert.equal(occluded.tiltDeg, null)
  assert.equal(occluded.occluded, true)
})

function lineSamples(x0, x1, n, { y = 0.4, tMs = 20, vis = 1, z = 0 } = {}) {
  const out = []
  for (let i = 0; i < n; i++) {
    out.push({ tMs: i * tMs, x: x0 + ((x1 - x0) * i) / (n - 1), y, z, visibility: vis })
  }
  return out
}

test('computeTrajectoryStats: 直线 → 弧长=位移/直线度 1/平滑度 0; 躯干归一', () => {
  const stats = computeTrajectoryStats(lineSamples(0.3, 0.5, 21), 0.2)
  assert.equal(stats.sampleCount, 21)
  assert.equal(stats.usableCount, 21)
  assert.ok(Math.abs(stats.arcLength - 0.2) < 1e-9)
  assert.ok(Math.abs(stats.straightness - 1) < 1e-9)
  assert.ok(Math.abs(stats.smoothnessDeg) < 1e-6, `smoothness=${stats.smoothnessDeg}`)
  assert.ok(Math.abs(stats.arcLengthTorso - 1) < 1e-9)
  assert.ok(Math.abs(stats.durationSec - 0.4) < 1e-9)
  assert.ok(Math.abs(stats.start.x - 0.3) < 1e-9)
  assert.ok(Math.abs(stats.end.x - 0.5) < 1e-9)
})

test('computeTrajectoryStats: 直角折角平滑度 > 直线; 空样本如实 null', () => {
  // L 形轨迹: 先横走 10 步再竖走 10 步(每步 0.01)
  const samples = []
  for (let i = 0; i < 10; i++) samples.push({ tMs: i * 20, x: 0.3 + 0.01 * i, y: 0.4, z: 0, visibility: 1 })
  for (let i = 1; i <= 10; i++) samples.push({ tMs: (10 + i) * 20, x: 0.39, y: 0.4 + 0.01 * i, z: 0, visibility: 1 })
  const stats = computeTrajectoryStats(samples)
  // 一个 90° 转角 → 均方向变化 = 90°(19 段 → 1 个 90°, 18 个 0°) → 90/18=5°
  assert.ok(Math.abs(stats.smoothnessDeg - 90 / 18) < 1e-6, `smoothness=${stats.smoothnessDeg}`)
  assert.ok(Math.abs(stats.arcLength - 0.19) < 1e-9)
  // 直线参考
  const straight = computeTrajectoryStats(lineSamples(0.3, 0.5, 21))
  assert.ok(stats.smoothnessDeg > straight.smoothnessDeg)

  assert.equal(computeTrajectoryStats([]).arcLength, null)
  const single = computeTrajectoryStats([{ tMs: 0, x: 0.5, y: 0.5, z: 0, visibility: 1 }])
  assert.equal(single.arcLength, null)
  assert.equal(single.usableCount, 1)
  assert.equal(single.occludedCount, 0)
})

test('computeTrajectoryStats: 遮挡中断段不参与弧长(不跨跳变编造轨迹)', () => {
  const samples = lineSamples(0.3, 0.5, 21)
  samples[10].visibility = 0.2 // 中间一帧遮挡
  const stats = computeTrajectoryStats(samples)
  assert.equal(stats.occludedCount, 1)
  assert.equal(stats.usableCount, 20)
  // 跨越遮挡点的前后两段(9→10, 10→11)都不计入 — 被遮挡点处真实路径未知,
  // 不插值编造 → 20 段 - 2 段 = 18 × 0.01 = 0.18
  assert.ok(Math.abs(stats.arcLength - 0.18) < 1e-9)
  // 端点仍是首尾可用样本
  assert.ok(Math.abs(stats.start.x - 0.3) < 1e-9)
  assert.ok(Math.abs(stats.end.x - 0.5) < 1e-9)
})

test('computeTrajectoryStats: 首尾遮挡 → start/end 取可用样本', () => {
  const samples = lineSamples(0.3, 0.5, 11)
  samples[0].visibility = 0.1
  samples[10].visibility = 0.1
  const stats = computeTrajectoryStats(samples)
  assert.equal(stats.occludedCount, 2)
  assert.ok(Math.abs(stats.start.x - samples[1].x) < 1e-9)
  assert.ok(Math.abs(stats.end.x - samples[9].x) < 1e-9)
})

test('computeDepthSpanZ: 实验性标注强制存在', () => {
  const samples = [
    { tMs: 0, x: 0.3, y: 0.4, z: 0.12, visibility: 1 },
    { tMs: 20, x: 0.35, y: 0.4, z: 0.30, visibility: 1 },
    { tMs: 40, x: 0.4, y: 0.4, z: 0.2, visibility: 1 },
  ]
  const d = computeDepthSpanZ(samples)
  assert.ok(Math.abs(d.spanZ - 0.18) < 1e-9)
  assert.equal(d.experimental, true)
  assert.equal(d.notice, EXPERIMENTAL_NOTICE_3D)
  // 遮挡帧剔除
  const gated = computeDepthSpanZ([{ tMs: 0, x: 0.3, y: 0.4, z: 5, visibility: 0.1 }])
  assert.equal(gated.spanZ, null)
})

test('smoothTrajectory: 抑制单点噪声; 短序列原样返回(副本)', () => {
  const noisy = lineSamples(0.3, 0.5, 21).map((p, i) =>
    i === 10 ? { ...p, y: 0.5 } : { ...p },
  )
  const smoothed = smoothTrajectory(noisy, 2)
  // 异常点被拉回邻近均值方向
  assert.ok(Math.abs(smoothed[10].y - 0.4) < 0.05)
  assert.equal(smoothed.length, noisy.length)
  // 中点仍近似原线
  assert.ok(Math.abs(smoothed[5].y - 0.4) < 1e-9)

  const short = lineSamples(0.3, 0.4, 2)
  const copy = smoothTrajectory(short, 2)
  assert.equal(copy.length, 2)
  // 短序列走 slice 快路径: 数组是新副本(不改原数组), 元素为浅引用
  // Short input takes the slice fast path: new array, shallow element refs
  assert.notEqual(copy, short)
  assert.equal(copy[0], short[0])
  assert.ok(Math.abs(copy[0].x - short[0].x) < 1e-12)
})

test('scoreIndexAtTime: 节奏线性占位映射(预留接口)', () => {
  const events = [
    { event_id: 'n1', onset_beats: 0, midi: 69 },
    { event_id: 'n2', onset_beats: 2, midi: 71 },
    { event_id: 'n3', onset_beats: 4, midi: 73 },
  ]
  // 120 BPM → 1s = 2 beats
  assert.equal(scoreIndexAtTime(events, 120, 0).index, 0)
  assert.equal(scoreIndexAtTime(events, 120, 1).index, 1)
  assert.equal(scoreIndexAtTime(events, 120, 1.99).index, 1)
  assert.equal(scoreIndexAtTime(events, 120, 2.9).index, 2)
  assert.equal(scoreIndexAtTime(events, 120, 100).index, 2)
  const r = scoreIndexAtTime(events, 120, 0.5)
  assert.equal(r.placeholder, true)
  assert.equal(r.event.event_id, 'n1')
  // 空事件/负时间/非法 BPM → -1
  assert.equal(scoreIndexAtTime([], 120, 1).index, -1)
  assert.equal(scoreIndexAtTime(events, 0, 1).index, -1)
  assert.equal(scoreIndexAtTime(events, 120, -1).index, -1)
})

test('distance2D 基础几何', () => {
  assert.ok(Math.abs(distance2D({ x: 0, y: 0 }, { x: 3, y: 4 }) - 5) < 1e-12)
})

test('叠加层拓扑: 索引范围与数量', () => {
  for (const [a, b] of POSE_OVERLAY_EDGES) {
    assert.ok(a >= 0 && a < POSE_LANDMARK_COUNT, `pose idx ${a}`)
    assert.ok(b >= 0 && b < POSE_LANDMARK_COUNT, `pose idx ${b}`)
    assert.notEqual(a, b)
  }
  for (const [a, b] of HAND_OVERLAY_EDGES) {
    assert.ok(a >= 0 && a < HAND_LANDMARK_COUNT, `hand idx ${a}`)
    assert.ok(b >= 0 && b < HAND_LANDMARK_COUNT, `hand idx ${b}`)
    assert.notEqual(a, b)
  }
  assert.equal(HAND_OVERLAY_EDGES.length, 21) // MediaPipe HAND_CONNECTIONS 等价
  assert.equal(POSE_OVERLAY_EDGES.length, 8)
})

test('BlazePose 索引常量与任务规格一致', () => {
  assert.equal(POSE_LEFT_SHOULDER, 11)
  assert.equal(POSE_RIGHT_SHOULDER, 12)
  assert.equal(POSE_LEFT_ELBOW, 13)
  assert.equal(POSE_RIGHT_ELBOW, 14)
  assert.equal(POSE_LEFT_WRIST, 15)
  assert.equal(POSE_RIGHT_WRIST, 16)
  assert.equal(POSE_LEFT_HIP, 23)
  assert.equal(POSE_RIGHT_HIP, 24)
})
