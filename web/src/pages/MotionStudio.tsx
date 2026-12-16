/**
 * MotionStudio 页面(V1.0 工作流 M)。
 * MotionStudio page (V1.0 flow M).
 *
 * 数据来源(全部本地, 禁 Mock) / Data sources, all local:
 *  - 关键点: @mediapipe/tasks-vision PoseLandmarker(33)+HandLandmarker(21×2),
 *    wasm+模型资产由 web/scripts/fetchMotionAssets.mjs 落到 web/public/mediapipe,
 *    浏览器内推理 — **视频帧/关键点一律不上传**(无任何网络发送)。
 *    Keypoints from in-browser MediaPipe inference; video frames / landmarks
 *    never leave the device (no upload anywhere).
 *  - 指标: 纯函数 src/lib/motionAnalysis.ts(角度/轨迹/肩线), 全部为单目 2D
 *    投影量的归一化表达。
 *    Metrics from pure functions in src/lib/motionAnalysis.ts.
 *
 * 诚实边界 / Honest limits:
 *  - 实验性标注(评审要求, 不得移除): 普通关键点检测 ≠ 专业演奏纠错; 本页
 *    只呈现画面内几何参考。
 *    Experimental labeling (review requirement, must not be removed): generic
 *    landmark detection is NOT professional performance coaching — this page
 *    presents in-frame geometric references only.
 *  - 单目 z(深度)仅以实验性字段呈现, 必须伴随 EXPERIMENTAL_NOTICE_3D。
 *    Monocular depth (z) appears only as an experimental field with
 *    EXPERIMENTAL_NOTICE_3D.
 *  - 时间轴同步为**预留接口**(节奏线性占位, 见 scoreIndexAtTime), 不是实时
 *    对齐; 与 Ensemble observe 的真实对齐链路留待后续工作流。
 *    Timeline sync is a RESERVED interface (tempo-linear placeholder,
 *    scoreIndexAtTime) — NOT real-time alignment.
 *  - 能力检测 BLOCKED 时如实展示原因与补救命令, 不伪造运行能力。
 *    A blocked capability is reported honestly with its remedy — no faked
 *    runtime capability.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Icon } from '../components/Icon'
import { CommandPalette, type CommandItem } from '../components/shell/CommandPalette'
import { ResizableSplit } from '../components/shell/ResizableSplit'
import { TransportBar } from '../components/shell/TransportBar'
import { useHotkeys } from '../components/shell/useHotkeys'
import { useI18n } from '../i18n'
import { useStudio } from '../lib/studioStore'
import {
  EXPERIMENTAL_NOTICE_3D,
  HAND_OVERLAY_EDGES,
  POSE_OVERLAY_EDGES,
  computeDepthSpanZ,
  computePoseAngles,
  computeShoulderMetrics,
  computeTrajectoryStats,
  smoothTrajectory,
  scoreIndexAtTime,
  torsoScale,
  type MotionKeypoint,
  type TrajectorySample,
} from '../lib/motionAnalysis'
import {
  MotionEngine,
  detectMotionCapability,
  closeMotionStream,
  openMotionCamera,
  type MotionCapability,
  type MotionFrameResult,
} from '../lib/motionCapture'

/** 轨迹采样上限(≈60s @50FPS): 有界内存, 超出丢最旧。Trajectory cap (bounded memory). */
const TRAJECTORY_MAX_SAMPLES = 3000
/** React 状态节流: 每 N 帧刷新一次指标(其余帧仅 canvas 重绘)。UI update cadence. */
const UI_UPDATE_EVERY_N_FRAMES = 4
/** 平滑窗口(半宽, 帧)。Smoothing half-window (frames). */
const TRAJECTORY_SMOOTH_HALF_WINDOW = 2

type SourceKind = 'none' | 'file' | 'camera'

function fmtClock(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return '--:--.-'
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  const d = Math.floor((sec * 10) % 10)
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}.${d}`
}

/** 角度/无量纲指标的统一展示(遮挡 → "—" + 遮挡原因, 不伪造数值)。 */
function fmtValue(v: number | null, digits = 1, unit = '°'): string {
  return v === null || !Number.isFinite(v) ? '—' : `${v.toFixed(digits)}${unit}`
}

export function MotionStudio() {
  const { lang } = useI18n()
  const zh = lang === 'zh'
  const { activeScore } = useStudio()

  const [capability, setCapability] = useState<MotionCapability | null>(null)
  const [capChecking, setCapChecking] = useState(true)
  const [engineReady, setEngineReady] = useState(false)
  const [engineBusy, setEngineBusy] = useState(false)
  const [engineError, setEngineError] = useState('')
  const [source, setSource] = useState<SourceKind>('none')
  const [playing, setPlaying] = useState(false)
  const [cameraError, setCameraError] = useState('')
  // 节流更新的帧结果(指标面板数据源)。
  const [uiFrame, setUiFrame] = useState<MotionFrameResult | null>(null)
  const [uiTick, setUiTick] = useState(0)

  const videoRef = useRef<HTMLVideoElement | null>(null)
  const overlayRef = useRef<HTMLCanvasElement | null>(null)
  const trajCanvasRef = useRef<HTMLCanvasElement | null>(null)
  const engineRef = useRef<MotionEngine | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const rafRef = useRef<number | null>(null)
  const frameCountRef = useRef(0)
  const trajectoryRef = useRef<TrajectorySample[]>([])
  const objectUrlRef = useRef<string | null>(null)
  const capabilityRef = useRef<MotionCapability | null>(null)

  // 预留时间轴: 活跃乐谱音符事件(结构兼容 motionAnalysis.TimelineNoteEvent)。
  const scoreEvents = useMemo(
    () => activeScore.parts[0]?.events.filter((e) => e.kind === 'note') ?? [],
    [activeScore],
  )

  // ---- 能力检测(挂载时一次) / Capability detection on mount ----
  useEffect(() => {
    let cancelled = false
    detectMotionCapability()
      .then((cap) => {
        if (cancelled) return
        capabilityRef.current = cap
        setCapability(cap)
        setCapChecking(false)
      })
      .catch((err) => {
        if (cancelled) return
        capabilityRef.current = {
          status: 'blocked',
          code: 'RUNTIME_IMPORT_FAILED',
          checks: [
            {
              name: 'detection',
              status: 'failed',
              detail: {
                en: `Capability probe crashed: ${err instanceof Error ? err.message : String(err)}`,
                zh: `能力检测异常: ${err instanceof Error ? err.message : String(err)}`,
              },
            },
          ],
        }
        setCapChecking(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  const ensureEngine = useCallback(async (): Promise<MotionEngine | null> => {
    if (engineRef.current) return engineRef.current
    setEngineBusy(true)
    setEngineError('')
    try {
      const engine = await MotionEngine.create({ preferGpu: true })
      engineRef.current = engine
      setEngineReady(true)
      return engine
    } catch (err) {
      // 资产虽可达但引擎初始化失败(解码/内存/权限) — 如实报错, 不降级伪装。
      setEngineError(zh ? `引擎初始化失败: ${err instanceof Error ? err.message : String(err)}` : `Engine init failed: ${err instanceof Error ? err.message : String(err)}`)
      return null
    } finally {
      setEngineBusy(false)
    }
  }, [zh])

  // ---- 叠加层绘制(镜像与预览一致) / Overlay drawing (mirrored) ----
  const drawOverlay = useCallback((frame: MotionFrameResult | null, w: number, h: number) => {
    const canvas = overlayRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    const dpr = window.devicePixelRatio || 1
    const pw = Math.max(1, Math.round(w * dpr))
    const ph = Math.max(1, Math.round(h * dpr))
    if (canvas.width !== pw || canvas.height !== ph) {
      canvas.width = pw
      canvas.height = ph
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, w, h)
    if (!frame) return

    // 预览用 CSS 镜像(自拍习惯), 叠加层做同样镜像保持关键点与画面对齐。
    // Preview is CSS-mirrored; the overlay mirrors identically to stay aligned.
    ctx.save()
    ctx.translate(w, 0)
    ctx.scale(-1, 1)

    const drawChain = (kps: MotionKeypoint[], edges: ReadonlyArray<readonly [number, number]>, color: string) => {
      ctx.strokeStyle = color
      ctx.lineWidth = 2
      for (const [a, b] of edges) {
        const ka = kps[a]
        const kb = kps[b]
        if (!ka || !kb) continue
        if (ka.visibility < 0.5 || kb.visibility < 0.5) continue
        ctx.beginPath()
        ctx.moveTo(ka.x * w, ka.y * h)
        ctx.lineTo(kb.x * w, kb.y * h)
        ctx.stroke()
      }
      ctx.fillStyle = color
      for (const kp of kps) {
        if (kp.visibility < 0.5) continue
        ctx.beginPath()
        ctx.arc(kp.x * w, kp.y * h, 2.5, 0, Math.PI * 2)
        ctx.fill()
      }
    }

    if (frame.pose) drawChain(frame.pose, POSE_OVERLAY_EDGES, 'rgba(73,191,179,0.9)') // teal
    const handColor = 'rgba(201,134,72,0.9)' // amber
    if (frame.rightHand) drawChain(frame.rightHand.keypoints, HAND_OVERLAY_EDGES, handColor)
    if (frame.leftHand) drawChain(frame.leftHand.keypoints, HAND_OVERLAY_EDGES, handColor)
    for (const unknown of frame.unknownHands) drawChain(unknown.keypoints, HAND_OVERLAY_EDGES, 'rgba(148,148,148,0.9)')
    ctx.restore()
  }, [])

  const drawTrajectory = useCallback((w: number, h: number) => {
    const canvas = trajCanvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    const dpr = window.devicePixelRatio || 1
    const pw = Math.max(1, Math.round(w * dpr))
    const ph = Math.max(1, Math.round(h * dpr))
    if (canvas.width !== pw || canvas.height !== ph) {
      canvas.width = pw
      canvas.height = ph
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, w, h)

    // 轻网格(画面 10 等分)。Light 10×10 grid.
    ctx.strokeStyle = 'rgba(128,128,128,0.18)'
    ctx.lineWidth = 1
    for (let i = 1; i < 10; i++) {
      ctx.beginPath()
      ctx.moveTo((i / 10) * w, 0)
      ctx.lineTo((i / 10) * w, h)
      ctx.stroke()
      ctx.beginPath()
      ctx.moveTo(0, (i / 10) * h)
      ctx.lineTo(w, (i / 10) * h)
      ctx.stroke()
    }

    const pts = trajectoryRef.current.filter((p) => p.visibility >= 0.5)
    if (pts.length < 2) return
    // 轨迹与预览同为镜像显示(与叠加层一致)。
    // Trajectory mirrors like the overlay for consistency.
    ctx.strokeStyle = 'rgba(73,191,179,0.95)'
    ctx.lineWidth = 1.6
    ctx.beginPath()
    let penDown = false
    for (let i = 0; i < pts.length; i++) {
      const x = (1 - pts[i].x) * w
      const y = pts[i].y * h
      const contiguous = i === 0 || pts[i - 1].visibility >= 0.5
      if (!contiguous) {
        penDown = false
      }
      if (!penDown) {
        ctx.moveTo(x, y)
        penDown = true
      } else {
        ctx.lineTo(x, y)
      }
    }
    ctx.stroke()
    // 起止点标记。Start/end markers.
    ctx.fillStyle = 'rgba(73,191,179,0.9)'
    ctx.beginPath()
    ctx.arc((1 - pts[0].x) * w, pts[0].y * h, 3.5, 0, Math.PI * 2)
    ctx.fill()
    ctx.fillStyle = 'rgba(201,134,72,0.95)'
    ctx.beginPath()
    ctx.arc((1 - pts[pts.length - 1].x) * w, pts[pts.length - 1].y * h, 3.5, 0, Math.PI * 2)
    ctx.fill()
  }, [])

  // ---- 主循环 / Main loop ----
  const tick = useCallback(() => {
    rafRef.current = window.requestAnimationFrame(tick)
    const engine = engineRef.current
    const video = videoRef.current
    if (!engine || !video || video.readyState < 2 || video.paused || video.ended) {
      return
    }
    const frame = engine.detect(video, performance.now())
    if (frame) {
      frameCountRef.current++
      // 运弓手(受试者右腕, BlazePose #16)轨迹采样; 遮挡帧仍记录(visibility
      // 门限在统计与绘制阶段剔除), 时间戳用视频时钟。
      const wrist = frame.pose?.[16]
      if (wrist) {
        const traj = trajectoryRef.current
        const last = traj[traj.length - 1]
        if (!last || frame.timestampMs > last.tMs) {
          traj.push({ tMs: frame.timestampMs, x: wrist.x, y: wrist.y, z: wrist.z, visibility: wrist.visibility })
          if (traj.length > TRAJECTORY_MAX_SAMPLES) traj.shift()
        }
      }
      drawOverlay(frame, video.clientWidth || 640, video.clientHeight || 360)
      drawTrajectory(trajCanvasRef.current?.clientWidth || 320, trajCanvasRef.current?.clientHeight || 180)
      if (frameCountRef.current % UI_UPDATE_EVERY_N_FRAMES === 0) {
        setUiFrame(frame)
        setUiTick((t) => t + 1)
      }
    }
  }, [drawOverlay, drawTrajectory])

  useEffect(() => {
    if (!engineReady || source === 'none') return
    rafRef.current = window.requestAnimationFrame(tick)
    return () => {
      if (rafRef.current !== null) window.cancelAnimationFrame(rafRef.current)
      rafRef.current = null
    }
  }, [engineReady, source, tick])

  // ---- 卸载清理 / Unmount cleanup ----
  useEffect(() => {
    return () => {
      if (rafRef.current !== null) window.cancelAnimationFrame(rafRef.current)
      closeMotionStream(streamRef.current)
      engineRef.current?.close()
      if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current)
    }
  }, [])

  function clearTrajectory(): void {
    trajectoryRef.current = []
    frameCountRef.current = 0
    setUiFrame(null)
    drawTrajectory(trajCanvasRef.current?.clientWidth || 320, trajCanvasRef.current?.clientHeight || 180)
  }

  function stopAll(): void {
    const video = videoRef.current
    if (video) {
      video.pause()
      video.removeAttribute('src')
      video.load()
    }
    closeMotionStream(streamRef.current)
    streamRef.current = null
    setSource('none')
    setPlaying(false)
    clearTrajectory()
  }

  async function onPickFile(file: File | null): Promise<void> {
    if (!file) return
    closeMotionStream(streamRef.current)
    streamRef.current = null
    const engine = await ensureEngine()
    if (!engine || !videoRef.current) return
    if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current)
    const url = URL.createObjectURL(file)
    objectUrlRef.current = url
    videoRef.current.srcObject = null
    videoRef.current.src = url
    setCameraError('')
    setSource('file')
    clearTrajectory()
    void videoRef.current.play().then(() => setPlaying(true)).catch(() => setPlaying(false))
  }

  async function startCamera(): Promise<void> {
    setCameraError('')
    const engine = await ensureEngine()
    if (!engine || !videoRef.current) return
    try {
      if (objectUrlRef.current) {
        URL.revokeObjectURL(objectUrlRef.current)
        objectUrlRef.current = null
      }
      const stream = await openMotionCamera(videoRef.current)
      streamRef.current = stream
      setSource('camera')
      clearTrajectory()
      setPlaying(true)
    } catch (err) {
      setCameraError(
        zh
          ? `摄像头不可用: ${err instanceof Error ? err.message : String(err)}(本地处理, 不会上传画面)`
          : `Camera unavailable: ${err instanceof Error ? err.message : String(err)} (local processing, frames are never uploaded)`,
      )
    }
  }

  function togglePlay(): void {
    const video = videoRef.current
    if (!video || source === 'none') return
    if (video.paused) {
      void video.play().then(() => setPlaying(true)).catch(() => setPlaying(false))
    } else {
      video.pause()
      setPlaying(false)
    }
  }

  // ---- 指标计算(渲染期, 数据来自 ref, 触发由节流 uiFrame/uiTick) ----
  const videoTime = videoRef.current?.currentTime ?? 0
  const metrics = useMemo(() => {
    const traj = trajectoryRef.current
    const scale = uiFrame?.pose ? torsoScale(uiFrame.pose) : null
    const angles = uiFrame?.pose ? computePoseAngles(uiFrame.pose) : null
    const shoulders = uiFrame?.pose ? computeShoulderMetrics(uiFrame.pose) : null
    const stats = computeTrajectoryStats(smoothTrajectory(traj, TRAJECTORY_SMOOTH_HALF_WINDOW), scale)
    const depth = computeDepthSpanZ(traj)
    return { angles, shoulders, stats, depth, scale }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uiFrame, uiTick, source, scoreEvents])

  // 时间轴占位映射(预留接口 — 节奏线性, 非实时对齐, 如实标注)。
  const timelineInfo = useMemo(() => {
    if (source === 'none' || scoreEvents.length === 0) return null
    // scoreIndexAtTime 为纯函数(测试覆盖); videoTime 读取延迟可接受(预留 UI)。
    const { index, event } = scoreIndexAtTime(
      scoreEvents as unknown as Array<{ event_id: string; onset_beats: number; midi: number | null }>,
      activeScore.tempo_bpm,
      videoTime,
    )
    return { index, event, tempo: activeScore.tempo_bpm, total: scoreEvents.length }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uiTick, source, scoreEvents, activeScore.tempo_bpm])

  const occludedPose = uiFrame?.occludedCount ?? 0

  // ---- 壳层接线: 空格 = 播放/暂停(input 不劫持); Ctrl+K 索引本页真实动作 ----
  // ---- Shell wiring: space toggles playback; Ctrl+K indexes real page actions ----
  useHotkeys([{ key: ' ' }], [togglePlay])

  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const commands: CommandItem[] = [
    { id: 'pick-file', label: zh ? '选择本地视频(本地处理)' : 'Pick a local video (local processing)', run: () => fileInputRef.current?.click() },
    { id: 'start-camera', label: zh ? '开启摄像头输入' : 'Start camera input', run: () => void startCamera() },
    { id: 'toggle-play', label: zh ? '播放 / 暂停' : 'Play / pause', hint: 'SPACE', run: togglePlay },
    { id: 'clear-traj', label: zh ? '清空运弓轨迹' : 'Clear bow trajectory', run: clearTrajectory },
    { id: 'stop-all', label: zh ? '停止并清除输入源' : 'Stop & clear input source', run: stopAll },
  ]

  return (
    <div className="mx-auto max-w-7xl space-y-4 p-4 lg:p-6">
      {/* 页头 / Header — 工作站语域(vs-eyebrow + 17px 封顶标题) */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-lg border border-primary/40 bg-primary/15 text-primary">
            <Icon name="accessibility_new" className="text-[20px]" />
          </span>
          <div>
            <span className="vs-eyebrow mb-0.5 block">{zh ? '工作站 · WORKSTATION' : 'WORKSTATION'}</span>
            <h1 className="text-[17px] font-semibold text-on-surface">
              {zh ? 'Motion Studio · 姿态分析' : 'Motion Studio · Motion Intelligence'}
            </h1>
            <p className="text-xs text-silver-meta">
              {zh
                ? '浏览器本地 MediaPipe 关键点采集 — 运弓轨迹 / 肩肘腕角度 / 持琴姿态参考'
                : 'In-browser MediaPipe keypoints — bow trajectory / arm angles / instrument-hold references'}
            </p>
          </div>
        </div>
        <span
          data-testid="motion-capability"
          className={`inline-flex items-center gap-1.5 rounded border px-2 py-1 text-[11px] font-medium ${
            capChecking
              ? 'border-outline-variant/60 bg-graphite-elevated text-on-surface-variant'
              : capability?.status === 'ready'
                ? 'border-primary/40 bg-primary/10 text-primary'
                : 'border-error/40 bg-error/10 text-error'
          }`}
        >
          <span
            className={`vs-status-dot ${
              capChecking ? '' : capability?.status === 'ready' ? '' : 'vs-status-dot-danger'
            }`}
          />
          <Icon name={capChecking ? 'hourglass_top' : capability?.status === 'ready' ? 'check_circle' : 'block'} className="text-[14px]" />
          {capChecking
            ? zh
              ? '能力检测中…'
              : 'Checking capability…'
            : capability?.status === 'ready'
              ? zh
                ? `关键点引擎就绪 · delegate ${engineRef.current?.delegateUsed ?? 'GPU/CPU'}`
                : `Landmark engine ready · delegate ${engineRef.current?.delegateUsed ?? 'GPU/CPU'}`
              : zh
                ? `BLOCKED: ${capability?.code ?? 'unknown'}`
                : `BLOCKED: ${capability?.code ?? 'unknown'}`}
        </span>
      </div>

      {/* 隐私说明(常驻) / Privacy note (persistent) — teal = 测量/系统语义 */}
      <div
        data-testid="motion-privacy"
        className="flex items-start gap-2 rounded border border-primary/30 bg-primary/10 p-3 text-xs text-on-surface-variant"
      >
        <span className="vs-status-dot mt-1" />
        <Icon name="lock" className="mt-0.5 text-[15px] text-primary" />
        <p>
          {zh
            ? '隐私: 视频帧与关键点仅在本地浏览器内存中处理, 不上传服务器、不写入存储; 关闭页面即消失。'
            : 'Privacy: video frames and landmarks are processed in local browser memory only — never uploaded or persisted; they vanish when the page closes.'}
        </p>
      </div>

      {/* 实验性标注(常驻, 评审要求) / Experimental labeling (persistent) */}
      <div
        data-testid="motion-experimental"
        className="flex items-start gap-2 rounded border border-champagne/35 bg-champagne/[0.07] p-3 text-xs text-champagne-fg"
      >
        <Icon name="science" className="mt-0.5 text-[15px]" />
        <p>
          {zh
            ? '实验性功能: 普通单目关键点检测 ≠ 专业演奏纠错。以下角度/轨迹均为画面内 2D 投影几何(按画面/躯干尺度归一), 仅作参考, 不构成演奏质量评判或确定性物理测量。'
            : 'Experimental: generic monocular landmark detection is NOT professional performance coaching. Angles/trajectories below are in-frame 2D projected geometry (normalized by frame/torso scale) — references only, never a verdict on playing quality or a deterministic physical measurement.'}
        </p>
      </div>

      {/* BLOCKED 明细 / BLOCKED detail */}
      {capability?.status === 'blocked' && (
        <div className="rounded border border-error/40 bg-error/[0.07] p-3 text-xs text-error">
          <p className="font-semibold">
            {zh ? '运动采集能力不可用(如实降级, 无伪造回退)' : 'Motion capture unavailable (honest degradation, no synthetic fallback)'}
          </p>
          <ul className="mt-1.5 list-disc pl-4">
            {capability.checks.map((c) => (
              <li key={c.name}>
                <span className="font-data-mono">{c.name}</span>: {c.status}
                {c.detail ? ` — ${zh ? c.detail.zh : c.detail.en}` : ''}
              </li>
            ))}
          </ul>
          <p className="mt-1.5 text-on-surface-variant">
            {zh ? '补救: 在 web/ 目录运行 ' : 'Remedy: run '}
            <code className="rounded bg-surface px-1 py-0.5 font-data-mono text-on-surface">npm run fetch:motion</code>
            {zh ? ' 获取 wasm+模型资产(sha256 校验), 然后刷新本页。' : ' inside web/ to fetch the wasm+model assets (sha256-verified), then reload.'}
          </p>
        </div>
      )}
      {engineError && (
        <div className="rounded border border-error/40 bg-error/[0.07] p-3 text-xs text-error">{engineError}</div>
      )}

      {/* 输入源 / Input source */}
      <div className="flex flex-wrap items-center gap-2">
        <label className="btn-secondary cursor-pointer text-xs">
          <Icon name="upload_file" className="text-[16px]" />
          {zh ? '上传视频(本地处理)' : 'Upload video (local)'}
          <input
            ref={fileInputRef}
            data-testid="motion-file-input"
            type="file"
            accept="video/*"
            className="hidden"
            disabled={capChecking || capability?.status !== 'ready'}
            onChange={(e) => void onPickFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <button
          type="button"
          data-testid="motion-camera-start"
          onClick={() => void startCamera()}
          disabled={capChecking || capability?.status !== 'ready' || engineBusy}
          className="btn-secondary text-xs disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Icon name="videocam" className="text-[16px]" />
          {zh ? '摄像头输入' : 'Camera input'}
        </button>
        {source !== 'none' && (
          <button
            type="button"
            onClick={stopAll}
            className="btn-secondary border-error/40 bg-error/10 text-xs text-error hover:border-error"
          >
            <Icon name="stop" className="text-[16px]" />
            {zh ? '停止并清除' : 'Stop & clear'}
          </button>
        )}
        {engineBusy && <span className="text-xs text-on-surface-variant">{zh ? '引擎加载中…' : 'Loading engine…'}</span>}
        {cameraError && <span className="text-xs text-error">{cameraError}</span>}
      </div>

      {/* ===== 可调工作台: 左=预览+走带 右=轨迹+指标 (≥1280px 拖拽, 窄屏堆叠) ===== */}
      <ResizableSplit
        responsive
        initialPct={55}
        minPct={35}
        maxPct={70}
        ariaLabel={zh ? '预览与指标面板' : 'Preview and metrics panels'}
        left={
          <>
      {/* 视频预览 + 关键点叠加 / Video + overlay */}
      <div className="vs-panel overflow-hidden" data-testid="motion-stage">
        <div className="relative aspect-video w-full bg-black">
          <video
            ref={videoRef}
            className="h-full w-full object-contain"
            style={{ transform: 'scaleX(-1)' }}
            playsInline
            muted
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
          />
          <canvas ref={overlayRef} data-testid="motion-overlay" className="pointer-events-none absolute inset-0 h-full w-full" />
          {source === 'none' && (
            <div className="absolute inset-0 flex items-center justify-center text-sm text-silver-meta">
              {zh ? '上传视频或开启摄像头开始(本地处理)' : 'Upload a video or start the camera to begin (local processing)'}
            </div>
          )}
        </div>
        {/* Transport Bar: 真实 video.currentTime 时钟 + 预留时间轴信息(如实标注) */}
        <TransportBar
          playing={playing}
          canPlay={source !== 'none'}
          onPlayPause={togglePlay}
          timeSec={source !== 'none' ? videoTime : null}
          durationSec={null}
          label={zh ? '视频走带控制' : 'Video transport'}
        />
        <div className="border-t border-outline-variant/30 px-3 py-2">
          <div data-testid="motion-timeline" className="truncate font-data-mono text-[11px] text-silver-meta">
            {timelineInfo
              ? `${zh ? '时间轴(预留·节奏线性占位)' : 'Timeline (reserved · tempo-linear placeholder)'} t=${fmtClock(videoTime)} · ${timelineInfo.index + 1}/${timelineInfo.total}${timelineInfo.event ? ` · ev=${timelineInfo.event.event_id}${timelineInfo.event.midi !== null ? ` midi=${timelineInfo.event.midi}` : ''}` : ' · —'} @${timelineInfo.tempo.toFixed(0)}bpm`
              : zh
                ? '时间轴同步接口: 预留(未加载乐谱/视频)'
                : 'Timeline sync interface: reserved (no score/video loaded)'}
          </div>
        </div>
      </div>
          </>
        }
        right={
          <>
      {/* 运弓轨迹 / Bow trajectory */}
      <div className="vs-panel mb-2.5" >
        <div className="vs-panel-head">
          <span>{zh ? '运弓轨迹(右腕 · 受试者解剖学右)' : 'Bow trajectory (right wrist · subject-anatomical right)'}</span>
          <button
            type="button"
            onClick={clearTrajectory}
            className="rounded border border-outline-variant/50 px-2 py-0.5 text-xs text-on-surface-variant hover:bg-surface-elevated"
          >
            {zh ? '清空轨迹' : 'Clear'}
          </button>
        </div>
        <div className="p-3">
        <canvas ref={trajCanvasRef} data-testid="motion-trajectory" className="vs-well h-40 w-full" />
        </div>
      </div>

      {/* 指标面板 / Metrics panel */}
      <div className="vs-panel" data-testid="motion-metrics">
        <div className="vs-panel-head">
          <span>{zh ? '姿态指标(单目 2D 投影)' : 'Posture metrics (monocular 2D projection)'}</span>
          <span className="text-[10px] normal-case tracking-normal text-silver-meta">
            {uiFrame
              ? zh
                ? `遮挡关键点 ${occludedPose}/${uiFrame.pose?.length ?? 0}(visibility<0.5 剔除)`
                : `Occluded keypoints ${occludedPose}/${uiFrame.pose?.length ?? 0} (visibility<0.5 gated)`
              : zh
                ? '等待视频/摄像头…'
                : 'Waiting for video/camera…'}
          </span>
        </div>
        <div className="p-3">
        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          <MetricCell
            label={zh ? '运弓肘角' : 'Bow elbow'}
            value={fmtValue(metrics.angles?.bowElbowDeg ?? null)}
            hint={metrics.angles?.occluded.length ? (zh ? `遮挡: ${metrics.angles.occluded.join(', ')}` : `occluded: ${metrics.angles.occluded.join(', ')}`) : zh ? '肩-肘-腕 夹角' : 'shoulder-elbow-wrist'}
          />
          <MetricCell
            label={zh ? '运弓肩角' : 'Bow shoulder'}
            value={fmtValue(metrics.angles?.bowShoulderDeg ?? null)}
            hint={zh ? '髋-肩-肘 夹角(抬臂)' : 'hip-shoulder-elbow (arm elevation)'}
          />
          <MetricCell
            label={zh ? '按弦肘角' : 'Fingering elbow'}
            value={fmtValue(metrics.angles?.fingeringElbowDeg ?? null)}
            hint={zh ? '左肩-肘-腕 夹角' : 'left shoulder-elbow-wrist'}
          />
          <MetricCell
            label={zh ? '肩线倾角' : 'Shoulder tilt'}
            value={fmtValue(metrics.shoulders?.tiltDeg ?? null)}
            hint={zh ? '正=左肩高(持琴侧)' : 'positive = left (violin side) higher'}
          />
          <MetricCell
            label={zh ? '轨迹弧长' : 'Arc length'}
            value={fmtValue(metrics.stats.arcLengthTorso, 2, '')}
            hint={zh ? '躯干单位(尺度不变 · 实验性 2D)' : 'torso units (scale-free · experimental 2D)'}
          />
          <MetricCell
            label={zh ? '直线度' : 'Straightness'}
            value={fmtValue(metrics.stats.straightness, 2, '')}
            hint={zh ? '位移/弧长 · 1=直线' : 'displacement/arc · 1 = straight'}
          />
          <MetricCell
            label={zh ? '平滑度' : 'Smoothness'}
            value={fmtValue(metrics.stats.smoothnessDeg, 1, '°')}
            hint={zh ? '方向变化均角 · 越低越平滑' : 'mean direction change · lower = smoother'}
          />
          <MetricCell
            label={zh ? '轨迹样本' : 'Trajectory samples'}
            value={`${metrics.stats.usableCount}/${metrics.stats.sampleCount}`}
            hint={zh ? `可用/总数 · 遮挡剔除 ${metrics.stats.occludedCount}` : `usable/total · occluded dropped: ${metrics.stats.occludedCount}`}
          />
        </div>
        {/* 单目深度: 实验性字段 + 强制标注。Monocular depth: experimental field + mandatory notice. */}
        <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1 border-t border-outline-variant/30 pt-2" data-testid="motion-3d-notice">
          <span className="font-data-mono text-xs text-on-surface-variant">
            {zh ? '深度跨度(z) [实验性]: ' : 'Depth span (z) [experimental]: '}
            {fmtValue(metrics.depth.spanZ, 3, '')}
          </span>
          <span className="text-[10px] text-champagne-fg">{zh ? EXPERIMENTAL_NOTICE_3D.zh : EXPERIMENTAL_NOTICE_3D.en}</span>
        </div>
        <p className="mt-2 text-[10px] leading-relaxed text-silver-meta">
          {zh
            ? '评审边界: 关键点检测输出的是画面内几何; 运弓轨迹的"弧长/直线度/平滑度"描述腕点在投影平面上的运动, 受机位、景别与镜像影响 — 不等同真实运弓物理量。'
            : 'Review boundary: landmark detection yields in-frame geometry. Trajectory arc/straightness/smoothness describe wrist motion on the projection plane and vary with camera pose/framing/mirroring — they are NOT physical bow measurements.'}
        </p>
        </div>
      </div>
          </>
        }
      />

      <CommandPalette commands={commands} kbdHint="Ctrl K" />
    </div>
  )
}

/** 指标单元: 读数井语法 — label(subtle)/数值(mono tabular)/hint, 无数据写 “—” */
/** Metric cell: well grammar — subtle label / mono value / hint; em-dash when unknown */
function MetricCell({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="vs-well p-2">
      <div className="vs-readout-label">{label}</div>
      <div className="tabular-metrics mt-1 break-words text-sm text-on-surface">{value}</div>
      {hint && <div className="mt-0.5 text-[10px] text-on-surface-variant">{hint}</div>}
    </div>
  )
}
