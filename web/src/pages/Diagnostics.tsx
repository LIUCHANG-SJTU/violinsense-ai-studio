import { useEffect, useRef, useState } from 'react'
import { CapabilityTag } from '../components/CapabilityTag'
import { Icon } from '../components/Icon'
import { useI18n } from '../i18n'
import { computeSpectralMetrics } from '../lib/audioEngine'

const CHECKLIST_ITEMS = [
  { id: 'bridge', en: 'Bridge upright (90° to spruce top)', zh: '琴码与面板保持垂直（90° 不前倾）' },
  { id: 'bow', en: 'Bow hair tension relaxed after session', zh: '练琴后已松开弓毛，避免弓杆变形' },
  { id: 'humidity', en: 'Case hygrometer within 45%–55% RH', zh: '琴盒湿度保持在 45%–55% RH 区间' },
  { id: 'strings', en: 'Strings free of false-beat unraveling', zh: '琴弦缠丝完好、无明显假音拍频' },
]

export function Diagnostics() {
  const { lang } = useI18n()

  // MotionSense Local Camera Grid
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const camStreamRef = useRef<MediaStream | null>(null)
  const [camActive, setCamActive] = useState(false)
  const [camError, setCamError] = useState('')
  const [mirrorCam, setMirrorCam] = useState(true)

  // Instrument Doctor Real FFT + Noise Floor
  const audioStreamRef = useRef<MediaStream | null>(null)
  const audioCtxRef = useRef<AudioContext | null>(null)
  const fftRafRef = useRef<number | null>(null)
  const [fftActive, setFftActive] = useState(false)
  const [fftError, setFftError] = useState('')
  const [spectral, setSpectral] = useState({
    centroidHz: 0,
    peakHz: 0,
    tonalRatio: 0,
    wolfRisk: false,
    noiseFloorDb: -60,
  })
  const [checked, setChecked] = useState<Record<string, boolean>>({})

  function stopCamera() {
    camStreamRef.current?.getTracks().forEach((tr) => tr.stop())
    camStreamRef.current = null
    if (videoRef.current) videoRef.current.srcObject = null
    setCamActive(false)
  }

  function stopFft() {
    if (fftRafRef.current) cancelAnimationFrame(fftRafRef.current)
    audioStreamRef.current?.getTracks().forEach((tr) => tr.stop())
    audioStreamRef.current = null
    if (audioCtxRef.current) {
      void audioCtxRef.current.close()
      audioCtxRef.current = null
    }
    setFftActive(false)
  }

  useEffect(() => {
    return () => {
      stopCamera()
      stopFft()
    }
  }, [])

  async function startCamera() {
    setCamError('')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 360 } })
      camStreamRef.current = stream
      if (videoRef.current) {
        videoRef.current.srcObject = stream
        await videoRef.current.play()
      }
      setCamActive(true)
    } catch {
      setCamError(
        lang === 'zh'
          ? '无法打开本地摄像头。请确认浏览器摄像头权限。'
          : 'Camera unavailable or permission denied.',
      )
    }
  }

  async function startFft() {
    setFftError('')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      })
      const AC =
        window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext
      const ctx = new AC()
      const src = ctx.createMediaStreamSource(stream)
      const analyser = ctx.createAnalyser()
      analyser.fftSize = 2048
      src.connect(analyser)

      audioStreamRef.current = stream
      audioCtxRef.current = ctx
      setFftActive(true)

      const freqData = new Uint8Array(analyser.frequencyBinCount)
      const timeData = new Float32Array(analyser.fftSize)

      const loop = () => {
        if (!audioCtxRef.current) return
        analyser.getByteFrequencyData(freqData)
        analyser.getFloatTimeDomainData(timeData)
        let sumSq = 0
        for (let i = 0; i < timeData.length; i++) sumSq += timeData[i] * timeData[i]
        const rms = Math.sqrt(sumSq / timeData.length)
        const db = rms > 1e-6 ? Math.max(-72, Math.round(20 * Math.log10(rms))) : -72
        const m = computeSpectralMetrics(freqData, ctx.sampleRate, analyser.fftSize)
        setSpectral({ ...m, noiseFloorDb: db })
        fftRafRef.current = requestAnimationFrame(loop)
      }
      fftRafRef.current = requestAnimationFrame(loop)
    } catch {
      setFftError(
        lang === 'zh' ? '无法访问麦克风进行频谱体检。' : 'Microphone access denied for FFT diagnostics.',
      )
    }
  }

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="vs-eyebrow mb-1 block">
            {lang === 'zh' ? '工作站 · WORKSTATION' : 'WORKSTATION'}
          </span>
          <h1 className="text-[17px] font-semibold text-on-surface sm:text-xl">
            {lang === 'zh' ? '演奏姿态参考与乐器声学初筛' : 'MotionSense & Instrument Doctor'}
          </h1>
          <p className="mt-1 text-xs text-on-surface-variant">
            {lang === 'zh'
              ? '本地摄像头运弓几何参考线（非骨骼 AI 假冒）+ 真实 FFT 频谱亮度、底噪检测与狼音频段初筛'
              : 'Local camera bowing alignment grid (honestly scoped) + real Web Audio FFT spectral brightness, noise floor & wolf-tone screening'}
          </p>
        </div>
        <CapabilityTag status="implemented" />
      </header>

      <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-2">
        {/* MotionSense Card */}
        <section className="vs-panel">
          <div className="vs-panel-head">
            <span>
              {lang === 'zh' ? 'MotionSense 运弓几何参考镜' : 'MotionSense Bowing Alignment Mirror'}
            </span>
            <label className="flex items-center gap-1.5 text-xs normal-case tracking-normal text-silver-meta">
              <input
                type="checkbox"
                checked={mirrorCam}
                onChange={(e) => setMirrorCam(e.target.checked)}
                className="accent-primary-container"
              />
              <span>{lang === 'zh' ? '镜像' : 'Mirror'}</span>
            </label>
          </div>
          <div className="p-5">
            <p className="text-xs text-silver-meta">
              {lang === 'zh'
                ? '本地摄像头视频流仅在设备内显示，绝不上传'
                : '100% local camera stream — never leaves your browser'}
            </p>

            {/* 诚实边界: 金 = 身份/边界标注(非数据) */}
            {/* Honest scope notice: champagne marks identity/boundary, not data */}
            <div className="mt-3 rounded-lg border border-champagne/40 bg-champagne/10 px-3 py-2 text-[11px] text-on-surface-variant">
              {lang === 'zh'
                ? '诚实边界：当前浏览器本地模式提供「运弓平行度与肩部水平几何参考线」；自动骨骼关键点识别需接入 MediaPipe Pose/Hand Landmarker 权重。'
                : 'Scope Notice: Browser Local Mode provides a bowing-angle & posture alignment overlay. Automated skeletal pose tracking requires MediaPipe Pose/Hand Landmarker weights.'}
            </div>

            <div className="vs-well relative mt-4 aspect-video overflow-hidden">
              <video
                ref={videoRef}
                muted
                playsInline
                className={`h-full w-full object-cover ${mirrorCam ? '-scale-x-100' : ''}`}
              />
              {/* Bowing & Shoulder Geometry Reference Grid — 颜色走 token */}
              <svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox="0 0 640 360">
                <line x1="0" y1="180" x2="640" y2="180" stroke="var(--vs-teal)" strokeDasharray="6 6" strokeOpacity="0.6" />
                <line x1="320" y1="0" x2="320" y2="360" stroke="var(--vs-champagne)" strokeDasharray="6 6" strokeOpacity="0.55" />
                <line x1="120" y1="260" x2="520" y2="100" stroke="var(--vs-teal)" strokeWidth="1.5" strokeOpacity="0.45" />
              </svg>
              {!camActive && (
                <div className="absolute inset-0 flex flex-col items-center justify-center bg-graphite-deep/80 p-4 text-center text-xs text-silver-meta">
                  <Icon name="videocam" className="text-[32px] text-primary" />
                  <span className="mt-2">
                    {lang === 'zh' ? '点击下方开启本地摄像头运弓参考镜' : 'Click below to start local camera alignment mirror'}
                  </span>
                </div>
              )}
            </div>

            {camError && <p className="mt-2 text-xs text-error">{camError}</p>}

            <div className="mt-4 flex gap-2">
              {!camActive ? (
                <button type="button" onClick={() => void startCamera()} className="btn-primary text-xs">
                  <Icon name="videocam" className="text-[16px]" />
                  <span>{lang === 'zh' ? '开启摄像头参考镜' : 'Start Camera Mirror'}</span>
                </button>
              ) : (
                <button type="button" onClick={stopCamera} className="btn-secondary text-xs">
                  <Icon name="videocam_off" className="text-[16px]" />
                  <span>{lang === 'zh' ? '关闭摄像头' : 'Stop Camera'}</span>
                </button>
              )}
            </div>
          </div>
        </section>

        {/* Instrument Doctor FFT + Checklist — 四联读数条 */}
        <section className="vs-panel">
          <div className="vs-panel-head">
            <span>
              {lang === 'zh' ? 'Instrument Doctor 声学频谱初筛' : 'Instrument Doctor FFT Screener'}
            </span>
            <span className={`vs-status-dot ${fftActive ? 'vs-status-dot-live' : ''}`} />
          </div>
          <div className="p-5">
            <p className="text-xs text-silver-meta">
              {lang === 'zh'
                ? '实时测量环境底噪 (dBFS)、频谱质心、主共振峰与经典狼音频段提示（非专业制琴师物理检定）'
                : 'Real-time ambient noise floor (dBFS), spectral centroid, resonance peak & wolf-tone region check (not a substitute for a luthier)'}
            </p>

            {/* 四联读数: 等分四格共享 1px 缝; 数值 mono; 无数据写 — 同宽 */}
            <div className="vs-strip mt-4 grid grid-cols-2">
              <div className="p-3.5">
                <div className="vs-readout-label">
                  {lang === 'zh' ? '环境底噪 / 电平' : 'Room Level (dBFS)'}
                </div>
                <div className="tabular-metrics mt-1 text-xl font-semibold text-on-surface">
                  {fftActive ? `${spectral.noiseFloorDb} dB` : '—'}
                </div>
              </div>
              <div className="p-3.5">
                <div className="vs-readout-label">
                  {lang === 'zh' ? '频谱质心（明亮度）' : 'Spectral Centroid'}
                </div>
                <div className="tabular-metrics mt-1 text-xl font-semibold text-primary">
                  {fftActive ? `${spectral.centroidHz} Hz` : '—'}
                </div>
              </div>
              <div className="p-3.5">
                <div className="vs-readout-label">
                  {lang === 'zh' ? '主共振峰频率' : 'Dominant Peak'}
                </div>
                <div className="tabular-metrics mt-1 text-xl font-semibold text-primary">
                  {fftActive ? `${spectral.peakHz} Hz` : '—'}
                </div>
              </div>
              <div className="p-3.5">
                <div className="vs-readout-label">
                  {lang === 'zh' ? '狼音频段提示' : 'Wolf-Tone Flag'}
                </div>
                <div
                  className={`mt-1 text-sm font-semibold ${
                    !fftActive
                      ? 'text-silver-meta'
                      : spectral.wolfRisk
                        ? 'text-error'
                        : 'text-primary'
                  }`}
                >
                  {!fftActive
                    ? '—'
                    : spectral.wolfRisk
                      ? lang === 'zh'
                        ? '高共振预警'
                        : 'Narrow Peak Alert'
                      : lang === 'zh'
                        ? '频谱正常'
                        : 'Normal'}
                </div>
              </div>
            </div>

            {fftError && <p className="mt-2 text-xs text-error">{fftError}</p>}

            <div className="mt-4">
              {!fftActive ? (
                <button type="button" onClick={() => void startFft()} className="btn-primary text-xs">
                  <Icon name="monitor_heart" className="text-[16px]" />
                  <span>{lang === 'zh' ? '开始实时 FFT 声学初筛' : 'Start Live FFT Screener'}</span>
                </button>
              ) : (
                <button type="button" onClick={stopFft} className="btn-secondary text-xs">
                  <Icon name="stop" className="text-[16px]" />
                  <span>{lang === 'zh' ? '停止检测' : 'Stop Screener'}</span>
                </button>
              )}
            </div>
          </div>

          {/* Maintenance Checklist */}
          <div className="border-t border-outline-variant/40 p-5 pt-4">
            <h3 className="vs-eyebrow">
              {lang === 'zh' ? '乐器日常维护自查清单' : 'Instrument Care Checklist'}
            </h3>
            <div className="mt-2.5 space-y-2">
              {CHECKLIST_ITEMS.map((item) => (
                <label
                  key={item.id}
                  className="vs-well flex cursor-pointer items-center gap-2.5 px-3 py-2 text-xs text-on-surface"
                >
                  <input
                    type="checkbox"
                    checked={Boolean(checked[item.id])}
                    onChange={(e) => setChecked((prev) => ({ ...prev, [item.id]: e.target.checked }))}
                    className="accent-primary-container"
                  />
                  <span>{lang === 'zh' ? item.zh : item.en}</span>
                </label>
              ))}
            </div>
          </div>
        </section>
      </div>
    </div>
  )
}
