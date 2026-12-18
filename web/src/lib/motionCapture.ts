/**
 * MediaPipe 姿态/手部关键点采集(V1.0 工作流 M)。
 * MediaPipe pose/hand keypoint capture (V1.0 flow M).
 *
 * 范围 / Scope:
 *  - 浏览器本地处理优先: @mediapipe/tasks-vision(Apache-2.0)经 npm 依赖打包,
 *    wasm + 模型资产由 web/scripts/fetchMotionAssets.mjs 落到
 *    web/public/mediapipe/(运行时零 CDN、零上传 — 视频帧不出设备)。
 *    Browser-local first: @mediapipe/tasks-vision (Apache-2.0) ships via the
 *    npm dependency; wasm + model assets land in web/public/mediapipe/ via
 *    web/scripts/fetchMotionAssets.mjs (no CDN, no upload at runtime —
 *    video frames never leave the device).
 *  - 能力检测: 资产可达 → ready;任一环节缺失 → BLOCKED 结构化状态
 *    (code + checks 逐项), **不伪造能力, 不回退到假数据**。
 *    Capability detection: reachable assets → ready; any missing piece → a
 *    structured BLOCKED state (code + per-check list). No faked capability,
 *    no fallback to synthetic data.
 *  - 资产缺失时的处置: MotionStudio 页面如实展示 BLOCKED 原因与
 *    `npm run fetch:motion` 补救指引, 不静默降级。
 *    On missing assets the MotionStudio page surfaces the BLOCKED reason and
 *    the `npm run fetch:motion` remedy — no silent degradation.
 *
 * 诚实边界 / Honest limits:
 *  - MediaPipe 输出为归一化图像坐标 + 单目 z(深度为投影估计, 实验性)。
 *    MediaPipe emits normalized image coords + monocular z (projection
 *    estimate, experimental).
 *  - handedness 为受试者解剖学左右(镜像显示不改变检测输入, 但镜像预览下
 *    与观众视角相反);据此映射按弦手(左)/运弓手(右), 检测不到手时如实 null。
 *    Handedness is subject-anatomical (mirroring the preview does not change
 *    detection input, but flips viewer perspective); fingering (left) / bow
 *    (right) hands map off it — honestly null when a hand is not detected.
 *  - 关键点检测 ≠ 专业演奏纠错(评审要求): 本模块只负责采集帧结果。
 *    Landmark detection is NOT professional performance coaching: this module
 *    only captures per-frame results.
 */
import type { HandLandmarker, PoseLandmarker } from '@mediapipe/tasks-vision'
import { countOccluded, type MotionKeypoint } from './motionAnalysis.js'

// ---- 资产清单(与 web/scripts/fetchMotionAssets.mjs 保持一致) ------------------
// ---- Asset manifest (kept in sync with web/scripts/fetchMotionAssets.mjs) ----

export const MOTION_WASM_BASE = 'mediapipe/wasm/'
export const MOTION_MODEL_POSE = 'mediapipe/models/pose_landmarker_lite.task'
export const MOTION_MODEL_HAND = 'mediapipe/models/hand_landmarker.task'

/** 资产探测超时(ms): 登录节点/弱网下避免无限等待。Asset probe timeout (ms). */
const PROBE_TIMEOUT_MS = 8000

// ---- 能力检测状态机 / Capability detection ------------------------------------

export type MotionCheckStatus = 'ok' | 'failed' | 'skipped'

export interface MotionCapabilityCheck {
  name: string
  status: MotionCheckStatus
  /** 失败原因(人读, 中英并给)。Human-readable reason (bilingual). */
  detail?: { en: string; zh: string }
}

export interface MotionCapability {
  status: 'ready' | 'blocked'
  /** blocked 时的首个失败环节代号(供 UI 精确展示)。First failing check code. */
  code: MotionBlockedCode | null
  checks: MotionCapabilityCheck[]
}

export type MotionBlockedCode =
  | 'WASM_API_UNSUPPORTED'
  | 'SIMD_UNSUPPORTED'
  | 'ASSET_WASM_LOADER_MISSING'
  | 'ASSET_WASM_BINARY_MISSING'
  | 'ASSET_MODEL_POSE_MISSING'
  | 'ASSET_MODEL_HAND_MISSING'
  | 'RUNTIME_IMPORT_FAILED'
  | 'ENGINE_INIT_FAILED'

const ASSET_REMEDY = { en: 'npm run fetch:motion', zh: 'npm run fetch:motion' } as const

function assetUrl(relPath: string): string {
  // vite BASE_URL(默认 '/'): 兼容子路径部署。
  // vite BASE_URL (default '/'): sub-path deploys work too.
  const base = import.meta.env.BASE_URL ?? '/'
  return `${base.replace(/\/?$/, '/')}${relPath}`
}

async function probeAsset(url: string): Promise<boolean> {
  // HEAD 优先, 部分静态托管不支持 HEAD → 回退小体积 GET(range 2KB)。
  // HEAD first; fall back to a 2KB ranged GET where HEAD is not supported.
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS)
  try {
    let res = await fetch(url, { method: 'HEAD', signal: controller.signal })
    if (!res.ok) {
      res = await fetch(url, { headers: { Range: 'bytes=0-2047' }, signal: controller.signal })
    }
    return res.ok
  } catch {
    return false
  } finally {
    window.clearTimeout(timer)
  }
}

/** WebAssembly SIMD 特性检测(tasks-vision 1.4.0 运行时要求 SIMD)。 */
/** WebAssembly SIMD feature check (the 1.4.0 runtime requires SIMD). */
function hasWasmSimd(): boolean {
  // R7.0 修正: 旧探测阵的段长度声明各差一字节(code 段声明 22 实为 21),
  // 在任何浏览器 validate() 都为 false → Motion Studio 被 SIMD_UNSUPPORTED
  // 误判 BLOCKED(Chromium 156 实证, R7b 诊断作业 51556968/51557xxxx)。
  // 现阵为按规范构造的最小 v128 模块: header + type(()->v128) + func +
  // code(v128.const 16 字节立即数), Chromium 156 validate()=true 实证。
  // R7.0 fix: the old probe's section length fields were each one byte short
  // (code section declared 22, actual 21) so validate() returned false on
  // EVERY browser → Motion Studio falsely BLOCKED as SIMD_UNSUPPORTED.
  // The new array is a spec-constructed minimal v128 module (v128.const with
  // its 16-byte immediate); verified validate()=true on Chromium 156.
  return WebAssembly.validate(
    new Uint8Array([
      0, 97, 115, 109, 1, 0, 0, 0, // wasm header
      1, 5, 1, 96, 0, 1, 123, // type: () -> v128
      3, 2, 1, 0, // func: type 0
      10, 22, 1, 20, 0, // code: size 22 = 1 计数 + 1 entry 大小 + 20 字节函数体
      253, 12, // v128.const(0xFD 0x0C)
      0, 0, 0, 0, 0, 0, 0, 0, // 16 字节立即数(4×4)
      0, 0, 0, 0, 0, 0, 0, 0, // ———
      11, // end
    ]),
  )
}

/**
 * 运动采集能力检测(结构化, 逐项 checks, 失败即 BLOCKED 不伪造)。
 * Structured motion-capture capability detection; any failed check means
 * BLOCKED — never a faked capability.
 */
export async function detectMotionCapability(): Promise<MotionCapability> {
  const checks: MotionCapabilityCheck[] = []
  const fail = (name: string, code: MotionBlockedCode, detail: { en: string; zh: string }): MotionCapability => ({
    status: 'blocked',
    code,
    checks: [...checks, { name, status: 'failed', detail }],
  })

  if (typeof window === 'undefined' || typeof WebAssembly === 'undefined') {
    return fail('wasm_api', 'WASM_API_UNSUPPORTED', {
      en: 'WebAssembly is unavailable in this browser.',
      zh: '当前浏览器不支持 WebAssembly。',
    })
  }
  checks.push({ name: 'wasm_api', status: 'ok' })

  if (!hasWasmSimd()) {
    return fail('wasm_simd', 'SIMD_UNSUPPORTED', {
      en: 'WebAssembly SIMD is required by the MediaPipe runtime.',
      zh: 'MediaPipe 运行时要求 WebAssembly SIMD。',
    })
  }
  checks.push({ name: 'wasm_simd', status: 'ok' })

  const loaderOk = await probeAsset(assetUrl(`${MOTION_WASM_BASE}vision_wasm_internal.js`))
  checks.push({
    name: 'wasm_loader',
    status: loaderOk ? 'ok' : 'failed',
    detail: loaderOk
      ? undefined
      : { en: `Missing ${MOTION_WASM_BASE}vision_wasm_internal.js — run ${ASSET_REMEDY.en}.`, zh: `缺少 ${MOTION_WASM_BASE}vision_wasm_internal.js — 运行 ${ASSET_REMEDY.zh}。` },
  })
  if (!loaderOk) return fail('wasm_loader', 'ASSET_WASM_LOADER_MISSING', { en: 'wasm loader missing (see remedy above).', zh: 'wasm 加载器缺失(见补救指引)。' })

  const binaryOk = await probeAsset(assetUrl(`${MOTION_WASM_BASE}vision_wasm_internal.wasm`))
  checks.push({
    name: 'wasm_binary',
    status: binaryOk ? 'ok' : 'failed',
    detail: binaryOk
      ? undefined
      : { en: `Missing ${MOTION_WASM_BASE}vision_wasm_internal.wasm — run ${ASSET_REMEDY.en}.`, zh: `缺少 ${MOTION_WASM_BASE}vision_wasm_internal.wasm — 运行 ${ASSET_REMEDY.zh}。` },
  })
  if (!binaryOk) return fail('wasm_binary', 'ASSET_WASM_BINARY_MISSING', { en: 'wasm binary missing (see remedy above).', zh: 'wasm 二进制缺失(见补救指引)。' })

  const poseOk = await probeAsset(assetUrl(MOTION_MODEL_POSE))
  checks.push({
    name: 'model_pose',
    status: poseOk ? 'ok' : 'failed',
    detail: poseOk
      ? undefined
      : { en: `Missing ${MOTION_MODEL_POSE} — run ${ASSET_REMEDY.en}.`, zh: `缺少 ${MOTION_MODEL_POSE} — 运行 ${ASSET_REMEDY.zh}。` },
  })
  const handOk = await probeAsset(assetUrl(MOTION_MODEL_HAND))
  checks.push({
    name: 'model_hand',
    status: handOk ? 'ok' : 'failed',
    detail: handOk
      ? undefined
      : { en: `Missing ${MOTION_MODEL_HAND} — run ${ASSET_REMEDY.en}.`, zh: `缺少 ${MOTION_MODEL_HAND} — 运行 ${ASSET_REMEDY.zh}。` },
  })
  if (!poseOk) return fail('model_pose', 'ASSET_MODEL_POSE_MISSING', { en: 'pose model missing (see remedy above).', zh: '姿态模型缺失(见补救指引)。' })
  if (!handOk) return fail('model_hand', 'ASSET_MODEL_HAND_MISSING', { en: 'hand model missing (see remedy above).', zh: '手部模型缺失(见补救指引)。' })

  try {
    await import('@mediapipe/tasks-vision')
    checks.push({ name: 'runtime_import', status: 'ok' })
  } catch (err) {
    return fail('runtime_import', 'RUNTIME_IMPORT_FAILED', {
      en: `tasks-vision bundle failed to load: ${err instanceof Error ? err.message : String(err)}`,
      zh: `tasks-vision 运行时加载失败: ${err instanceof Error ? err.message : String(err)}`,
    })
  }

  return { status: 'ready', code: null, checks }
}

// ---- 帧结果类型 / Frame result types ------------------------------------------

export interface MotionHandFrame {
  /** 21 个归一化关键点。21 normalized landmarks. */
  keypoints: MotionKeypoint[]
  /** 受试者解剖学左右(MediaPipe handedness)。Subject-anatomical handedness. */
  handedness: 'left' | 'right' | 'unknown'
  /** 检测置信度(MediaPipe category score)。Detection score. */
  score: number | null
}

export interface MotionFrameResult {
  timestampMs: number
  /** BlazePose 33 关键点; 画面内无人 → null(如实)。33 landmarks; null when no person. */
  pose: MotionKeypoint[] | null
  /** 按弦手(受试者左)。Fingering hand (subject's left). */
  leftHand: MotionHandFrame | null
  /** 运弓手(受试者右)。Bow hand (subject's right). */
  rightHand: MotionHandFrame | null
  /**
   * handedness 标签缺失的手(如实单列, 不猜测左右归属)。
   * Hands without a handedness label — listed honestly, never side-guessed.
   */
  unknownHands: MotionHandFrame[]
  /** 本帧遮挡关键点数(visibility<0.5)。Occluded landmark count this frame. */
  occludedCount: number
}

// ---- 采集引擎 / Capture engine -------------------------------------------------

export interface MotionEngineOptions {
  /** GPU delegate 失败自动回退 CPU。GPU delegate auto-falls back to CPU. */
  preferGpu?: boolean
  minPoseDetectionConfidence?: number
  minTrackingConfidence?: number
}

/** 最小帧间隔: 轨迹采样上限 ≈ 50 FPS(高于此丢帧, 控制内存增长)。 */
/** Min frame interval: trajectory sampling capped ≈50 FPS to bound memory. */
export const MOTION_MIN_FRAME_INTERVAL_MS = 20

export class MotionEngine {
  private pose: PoseLandmarker | null = null
  private hand: HandLandmarker | null = null
  private lastVideoTimeMs = -1
  private lastIssuedTs = 0

  private constructor() {}

  /**
   * 创建引擎: wasm Fileset → Pose(33)+Hand(21×2)双 landmarker。
   * delegate 优先 GPU, 加载失败如实回退 CPU(状态由调用方提示)。
   * Creates wasm Fileset + pose(33) and hand(21×2) landmarkers; prefers the
   * GPU delegate and honestly falls back to CPU on failure.
   */
  static async create(options: MotionEngineOptions = {}): Promise<MotionEngine> {
    const preferGpu = options.preferGpu ?? true
    const vision = await import('@mediapipe/tasks-vision')
    const fileset = await vision.FilesetResolver.forVisionTasks(assetUrl(MOTION_WASM_BASE))
    const engine = new MotionEngine()

    const mkPose = (delegate: 'GPU' | 'CPU') =>
      vision.PoseLandmarker.createFromOptions(fileset, {
        baseOptions: { modelAssetPath: assetUrl(MOTION_MODEL_POSE), delegate },
        runningMode: 'VIDEO',
        numPoses: 1,
        minPoseDetectionConfidence: options.minPoseDetectionConfidence ?? 0.5,
        minTrackingConfidence: options.minTrackingConfidence ?? 0.5,
      })
    const mkHand = (delegate: 'GPU' | 'CPU') =>
      vision.HandLandmarker.createFromOptions(fileset, {
        baseOptions: { modelAssetPath: assetUrl(MOTION_MODEL_HAND), delegate },
        runningMode: 'VIDEO',
        numHands: 2,
        minHandDetectionConfidence: 0.5,
        minTrackingConfidence: 0.5,
      })

    try {
      if (!preferGpu) throw new Error('cpu-first requested')
      engine.pose = await mkPose('GPU')
      engine.hand = await mkHand('GPU')
      engine.delegateUsed = 'GPU'
    } catch (gpuErr) {
      // GPU 初始化失败 → CPU 回退(如实标注 delegateUsed; 不伪造 GPU 能力)。
      // GPU init failed → CPU fallback (recorded honestly, no fake GPU claim).
      console.warn(`[motionCapture] GPU delegate unavailable (${errOf(gpuErr)}), falling back to CPU`)
      engine.pose = await mkPose('CPU')
      engine.hand = await mkHand('CPU')
      engine.delegateUsed = 'CPU'
    }
    return engine
  }

  /** 实际使用的 delegate('GPU'|'CPU', 供 UI 如实展示)。Delegate actually in use. */
  delegateUsed: 'GPU' | 'CPU' = 'CPU'

  /**
   * 单帧检测: MediaPipe VIDEO 模式要求单调递增时间戳 — 用
   * max(墙钟, 上一发出时间戳+1) 保证;同帧重复(视频未推进)如实返回 null。
   * 倒退拖动进度条时仍处理(时间戳继续单调), 由调用方自行清空轨迹。
   * Per-frame detection: MediaPipe VIDEO mode requires monotonic timestamps —
   * guaranteed via max(wall clock, last issued + 1). Duplicate video frames
   * honestly return null; backward seeks still process (timestamps stay
   * monotonic) and the caller clears the trajectory.
   */
  detect(video: HTMLVideoElement, wallClockMs: number): MotionFrameResult | null {
    const vtMs = video.currentTime * 1000
    if (vtMs === this.lastVideoTimeMs) return null
    const ts = Math.max(Math.floor(wallClockMs), this.lastIssuedTs + 1)
    this.lastIssuedTs = ts
    this.lastVideoTimeMs = vtMs

    const poseRes = this.pose?.detectForVideo(video, ts)
    const handRes = this.hand?.detectForVideo(video, ts)

    const poseKeypoints = toKeypoints(poseRes?.landmarks?.[0] ?? null)
    const hands = mapHands(handRes)
    return {
      timestampMs: vtMs,
      pose: poseKeypoints,
      leftHand: hands.left,
      rightHand: hands.right,
      unknownHands: hands.unknown,
      occludedCount: poseKeypoints ? countOccluded(poseKeypoints) : 0,
    }
  }

  close(): void {
    this.pose?.close()
    this.hand?.close()
    this.pose = null
    this.hand = null
    this.lastVideoTimeMs = -1
    this.lastIssuedTs = 0
  }
}

function errOf(v: unknown): string {
  return v instanceof Error ? v.message : String(v)
}

function toKeypoints(landmarks: Array<{ x: number; y: number; z: number; visibility?: number }> | null | undefined): MotionKeypoint[] | null {
  if (!landmarks || landmarks.length === 0) return null
  return landmarks.map((p) => ({ x: p.x, y: p.y, z: p.z, visibility: typeof p.visibility === 'number' ? p.visibility : 1 }))
}

interface RawHandResult {
  landmarks?: Array<Array<{ x: number; y: number; z: number; visibility?: number }>>
  handedness?: Array<Array<{ categoryName?: string; score?: number }>>
}

/**
 * MediaPipe 手部结果 → 按弦(左)/运弓(右)双手。
 * handedness 为受试者解剖学左右; 标签缺失/未知 → handedness='unknown' 如实
 * (不猜测)。
 * Maps raw hand results to fingering (left) / bow (right) hands. Handedness
 * labels are subject-anatomical; missing labels stay 'unknown' — no guessing.
 */
function mapHands(raw: RawHandResult | undefined): {
  left: MotionHandFrame | null
  right: MotionHandFrame | null
  unknown: MotionHandFrame[]
} {
  let left: MotionHandFrame | null = null
  let right: MotionHandFrame | null = null
  const unknown: MotionHandFrame[] = []
  const hands = raw?.landmarks ?? []
  for (let i = 0; i < hands.length; i++) {
    const keypoints = toKeypoints(hands[i])
    if (!keypoints || keypoints.length === 0) continue
    const cat = raw?.handedness?.[i]?.[0]
    const label = cat?.categoryName === 'Left' || cat?.categoryName === 'Right' ? (cat.categoryName.toLowerCase() as 'left' | 'right') : 'unknown'
    const frame: MotionHandFrame = {
      keypoints,
      handedness: label,
      score: typeof cat?.score === 'number' ? cat.score : null,
    }
    if (label === 'left' && !left) left = frame
    else if (label === 'right' && !right) right = frame
    else if (label === 'unknown') unknown.push(frame)
  }
  return { left, right, unknown }
}

// ---- 输入源 / Input sources -----------------------------------------------------

/** 摄像头输入(本地处理, 不上传)。Camera input (local processing, no upload). */
export async function openMotionCamera(video: HTMLVideoElement): Promise<MediaStream> {
  const stream = await navigator.mediaDevices.getUserMedia({
    video: { facingMode: 'user', width: { ideal: 1280 }, height: { ideal: 720 } },
    audio: false,
  })
  video.srcObject = stream
  await video.play()
  return stream
}

export function closeMotionStream(stream: MediaStream | null): void {
  stream?.getTracks().forEach((t) => t.stop())
}
