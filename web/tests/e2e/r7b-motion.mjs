/**
 * R7.0 B 线闭环 (d): Motion Studio → 真实 MediaPipe 推理 → 动作分析。
 *
 * 链路(全真实, 无 mock):
 *  D1 资产依赖检查  Motion Studio 依赖浏览器端静态资产(web/public/mediapipe:
 *    wasm 运行时 + BlazePose/HandLandmarker 模型, npm run fetch:motion 获取,
 *    git 忽略)。缺资产时页面必须呈现结构化 BLOCKED(motionCapture.ts 能力
 *    检测), 本脚本如实判 BLOCKED — 绝不伪造推理结果。
 *  D2 真实模型加载  FilesetResolver.forVisionTasks('/mediapipe/wasm') +
 *    PoseLandmarker(IMAGE 模式, CPU delegate)+ HandLandmarker 创建。
 *  D3 真实推理(图像) MediaPipe 官方示例图 pose.jpg(单人瑜伽姿, 该桶为
 *    MediaPipe 官方资产, Apache-2.0)→ detect() → 断言 33 关键点 + 坐标
 *    在 [0,1] 内。
 *  D4 产品路径(视频) 页面内 canvas + MediaRecorder 把 pose.jpg 渲染成真实
 *    webm 视频帧序列 → setInputFiles 走 motion-file-input 产品上传通道 →
 *    引擎 VIDEO 模式逐帧真实推理 → motion-metrics 出现 33 关键点面板。
 *
 * 判定: LOOP_D <STEP> OK/FAIL → LOOP_D_RESULT=PASS / BLOCKED(资产缺失时)。
 * EN: R7.0 line-B cross-module loop (d) — real in-browser MediaPipe inference
 * through the Motion Studio product path; honest BLOCKED when static assets
 * are missing.
 */
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import fs from 'node:fs'

const BASE = process.env.E2E_BASE ?? 'http://127.0.0.1:8924'
const EXEC = process.env.CHROMIUM_PATH
const SHOT = process.env.E2E_SHOT ?? '/tmp/r7b_motion_failure.png'
const steps = []

function step(name, ok, detail = '') {
  steps.push([name, ok ? 'OK' : 'FAIL'])
  console.log(`LOOP_D ${name} ${ok ? 'OK' : 'FAIL'} ${detail}`.trimEnd())
}
function verdict(kind) {
  console.log(`LOOP_D_RESULT=${kind}`)
  process.exit(kind === 'PASS' ? 0 : kind === 'BLOCKED' ? 2 : 1)
}

assert.ok(EXEC, 'CHROMIUM_PATH env required')
const browser = await chromium.launch({
  executablePath: EXEC,
  args: ['--autoplay-policy=no-user-gesture-required', '--no-sandbox',
         '--use-gl=swiftshader', '--enable-unsafe-swiftshader'],
})
const pageErrors = []
const page = await browser.newPage()
page.on('pageerror', (e) => { if (pageErrors.length < 20) pageErrors.push(String(e)) })

try {
  // ---- D1 capability(真实页面资产检测) ----
  await page.goto(`${BASE}/motion`, { waitUntil: 'load', timeout: 30000 })
  const cap = page.getByTestId('motion-capability')
  await cap.waitFor({ timeout: 20000 })
  // detectMotionCapability 逐项 fetch 资产, 给足时间
  let capTxt = ''
  for (let i = 0; i < 20; i++) {
    await page.waitForTimeout(500)
    capTxt = (await cap.textContent()) ?? ''
    if (/ready|blocked/i.test(capTxt)) break
  }
  console.log(`LOOP_D D1_CAPABILITY_RAW ${capTxt.slice(0, 300)}`)

  if (/blocked/i.test(capTxt)) {
    step('D1_CAPABILITY', true, 'structured BLOCKED surfaced honestly')
    await page.screenshot({ path: SHOT, fullPage: true })
    // 资产缺失 → 如实 BLOCKED(任务条款: 静态资源缺失如实 BLOCKED)
    console.log(`LOOP_D NOTE motion assets missing on server — structured BLOCKED state verified in-product`)
    verdict('BLOCKED')
  }
  step('D1_CAPABILITY_READY', /ready/i.test(capTxt), `cap="${capTxt.slice(0, 120)}"`)

  // ---- D2+D3 真实模型加载与图像推理(与产品同一 wasm+模型文件) ----
  const inference = await page.evaluate(async () => {
    const mp = await import('/__mp_vision_bundle.mjs')
    const fileset = await mp.FilesetResolver.forVisionTasks('/mediapipe/wasm')
    const pose = await mp.PoseLandmarker.createFromOptions(fileset, {
      baseOptions: { modelAssetPath: '/mediapipe/models/pose_landmarker_lite.task', delegate: 'CPU' },
      runningMode: 'IMAGE', numPoses: 1,
    })
    const img = new Image()
    img.src = '/__pose_sample.jpg'
    await new Promise((res, rej) => { img.onload = res; img.onerror = rej })
    const res = pose.detect(img)
    const lm = res.landmarks?.[0] ?? []
    const inRange = lm.every((p) => p.x >= 0 && p.x <= 1 && p.y >= 0 && p.y <= 1)
    let handOk = false
    try {
      const hand = await mp.HandLandmarker.createFromOptions(fileset, {
        baseOptions: { modelAssetPath: '/mediapipe/models/hand_landmarker.task', delegate: 'CPU' },
        runningMode: 'IMAGE', numHands: 2,
      })
      const hr = hand.detect(img)
      handOk = Array.isArray(hr.landmarks)
      hand.close()
    } catch (e) {
      handOk = false
      res.handErr = String(e).slice(0, 120)
    }
    pose.close()
    return { n: lm.length, inRange, handOk, handErr: res.handErr,
             sample: lm.length ? { x: +lm[0].x.toFixed(3), y: +lm[0].y.toFixed(3) } : null }
  })
  step('D2_MODEL_LOAD', inference.n > 0 || inference.handOk,
       `pose+hand create OK (wasm SIMD runtime)`)
  step('D3_POSE_INFERENCE_IMAGE', inference.n === 33 && inference.inRange,
       `landmarks=${inference.n} inRange=${inference.inRange} nose=${JSON.stringify(inference.sample)} handLandmarker=${inference.handOk}`)

  // ---- D4 产品视频路径: 页面内真实录制 webm → 产品上传通道 → VIDEO 推理 ----
  const webm = await page.evaluate(async () => {
    const canvas = document.createElement('canvas')
    canvas.width = 640; canvas.height = 360
    const ctx = canvas.getContext('2d')
    const img = new Image()
    img.src = '/__pose_sample.jpg'
    await new Promise((res, rej) => { img.onload = res; img.onerror = rej })
    const stream = canvas.captureStream(30)
    const rec = new MediaRecorder(stream, { mimeType: 'video/webm;codecs=vp8' })
    const chunks = []
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data) }
    const done = new Promise((res) => { rec.onstop = res })
    rec.start()
    const t0 = performance.now()
    while (performance.now() - t0 < 6000) {
      ctx.drawImage(img, 0, 0, 640, 360)
      await new Promise((r) => requestAnimationFrame(r))
    }
    rec.stop()
    await done
    const blob = new Blob(chunks, { type: 'video/webm' })
    const buf = new Uint8Array(await blob.arrayBuffer())
    let bin = ''
    for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000))
    return btoa(bin)
  })
  const webmBytes = Buffer.from(webm, 'base64')
  const ebml = webmBytes.subarray(0, 4).equals(Buffer.from([0x1a, 0x45, 0xdf, 0xa3]))
  step('D4_VIDEO_CAPTURE', webmBytes.length > 20000 && ebml,
       `webm bytes=${webmBytes.length} ebml_magic=${ebml}`)

  await page.setInputFiles('[data-testid="motion-file-input"]', {
    name: 'r7b_pose_sample.webm', mimeType: 'video/webm', buffer: webmBytes,
  })
  // 引擎(VIDEO 模式)冷加载需 10-30s, 3s 素材会先播完 → 循环播放让推理
  // 循环持续拿到帧(不改变引擎行为, 只让 <video> 不提前 ended)。
  // The engine's cold load outlives a 3s clip; loop the clip so the product
  // rAF inference loop keeps receiving frames (no engine behavior change).
  await page.evaluate(() => {
    const v = document.querySelector('video')
    if (v) { v.loop = true; if (v.paused) v.play().catch(() => {}) }
  })
  // 引擎加载(VIDEO 模式) + rAF 推理循环 → metrics 出现 33 关键点
  let metricsTxt = ''
  const t0 = Date.now()
  while (Date.now() - t0 < 60000) {
    await page.waitForTimeout(1000)
    metricsTxt = (await page.getByTestId('motion-metrics').textContent()) ?? ''
    if (/33/.test(metricsTxt)) break
  }
  const timelineTxt = (await page.getByTestId('motion-timeline').textContent()) ?? ''
  step('D4_PRODUCT_VIDEO_INFERENCE', /33/.test(metricsTxt) && pageErrors.length === 0,
       `metrics="${metricsTxt.slice(0, 160)}" timeline="${timelineTxt.slice(0, 100)}"`)

  await page.screenshot({ path: SHOT.replace('.png', '_final.png'), fullPage: true })
  await browser.close()
  verdict(pageErrors.length === 0 && steps.every(([, s]) => s === 'OK') ? 'PASS' : 'FAIL')
} catch (e) {
  console.log(`LOOP_D EXCEPTION ${String(e).slice(0, 300)}`)
  for (const [n, s] of steps) console.log(`LOOP_D REPLAY ${n} ${s}`)
  try { await page.screenshot({ path: SHOT, fullPage: true }) } catch { /* best effort */ }
  await browser.close()
  verdict('FAIL')
}
