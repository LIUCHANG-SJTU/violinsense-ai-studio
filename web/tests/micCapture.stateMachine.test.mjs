/**
 * micCapture 纯函数状态机 + 合成音频注入测试(node:test, 零浏览器依赖)。
 * micCapture pure state machine + synthetic-audio injection tests (node:test).
 *
 * 运行 / Run: 任一入口 / either entry:
 *   node tests/micCapture.stateMachine.test.mjs
 *   node --test tests/micCapture.stateMachine.test.mjs
 *
 * 先经 tsc 将 src/lib/micCapture.ts(+ 依赖 audioEngine.ts)编译到
 * .test-tmp/, 再对编译产物断言 — 与 parser.unit.test.mjs 同模式。
 * Compiles src/lib/micCapture.ts (+ dependency audioEngine.ts) via tsc into
 * .test-tmp/ first, then asserts against the compiled output.
 *
 * 合成注入覆盖 / Synthetic injection coverage:
 *  A. 纯 F0 序列: 440Hz 1s → 静音 0.5s → 523Hz(事件序列契约)
 *  B. 重复音: 440 → 跳 494 → 回 440(回同音 = 新事件)
 *  C. 持续音去重: 3s 同音只发 1 次 onset
 *  D. 置信度门限: 低置信帧不输出
 *  E. RMS 静音门限: 低电平帧不输出
 *  F. 揉弦容错: ±0.4 半音抖动不重触发
 *  G. PCM 端到端: 合成正弦波(440→静音→523)整链路 YIN+状态机注入
 *  H. reset(): 会话边界无残留
 *  J. 帧装配器: 512 块 → 1024 窗(512 步进)样本级精确(实况链路回归,
 *     集群浏览器 E2E 曾在此抓出计数错位 bug)
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const WEB = resolve(HERE, '..')
// tsc 解析顺序: workspace 根(hoisted) → web 本地(非 workspace 安装)
// (tsc resolution: workspace root first, then local web install)
const TSC = [join(WEB, '..', 'node_modules', '.bin', 'tsc'),
             join(WEB, 'node_modules', '.bin', 'tsc')]
  .find((p) => existsSync(p)) ?? join(WEB, '..', 'node_modules', '.bin', 'tsc')
const OUT = join(WEB, '.test-tmp', 'micCapture.js')

// ---- 编译(幂等, 已存在则跳过) / compile (idempotent) ------------------------
if (!existsSync(OUT)) {
  const tsc = TSC + (process.platform === 'win32' ? '.cmd' : '')
  const r = spawnSync(tsc, [
    'src/lib/micCapture.ts',
    '--outDir', '.test-tmp',
    '--module', 'es2022', '--target', 'es2022',
    '--moduleResolution', 'bundler',
    '--skipLibCheck', '--strict',
  ], { cwd: WEB, encoding: 'utf8' })
  if (r.status !== 0) {
    console.error('tsc compile failed:', r.stdout, r.stderr)
    process.exit(1)
  }
}
// tsc rootDir 取共同父目录(src), 产物落在 .test-tmp/lib/
const MOD = existsSync(OUT)
  ? OUT
  : join(WEB, '.test-tmp', 'lib', 'micCapture.js')
assert.ok(existsSync(MOD), `编译产物缺失: ${MOD}`)
const { MicNoteStateMachine, MicFrameAssembler, analyzePcmFrame, processPcmFrame,
        MIC_SAMPLE_RATE }
  = await import(MOD)

const FRAME_MS = 32                       // 与实况 hop(512@16k)一致的帧距

/** 构造 F0 帧序列 / build F0 frame sequence */
function seg(machine, events, { midiHz, seconds, conf = 0.9, rms = 0.3, t0 }) {
  const n = Math.round(seconds * 1000 / FRAME_MS)
  for (let i = 0; i < n; i++) {
    events.push(...machine.process({
      rms, f0: midiHz, confidence: conf, timestampMs: t0 + i * FRAME_MS,
    }))
  }
  return t0 + n * FRAME_MS
}

function segSilence(machine, events, { seconds, t0 }) {
  const n = Math.round(seconds * 1000 / FRAME_MS)
  for (let i = 0; i < n; i++) {
    events.push(...machine.process({ rms: 0, f0: null, confidence: 0,
                                     timestampMs: t0 + i * FRAME_MS }))
  }
  return t0 + n * FRAME_MS
}

const types = (evs) => evs.map((e) => e.type)
const midis = (evs) => evs.map((e) => e.midi)

test('A: 纯 F0 序列 440Hz 1s → 静音 → 523Hz 事件契约', () => {
  const m = new MicNoteStateMachine()
  const evs = []
  let t = 0
  t = seg(m, evs, { midiHz: 440, seconds: 1, t0: t })        // A4 (midi 69)
  t = segSilence(m, evs, { seconds: 0.5, t0: t })
  t = seg(m, evs, { midiHz: 523.25, seconds: 0.6, t0: t })   // C5 (midi 72)
  segSilence(m, evs, { seconds: 0.6, t0: t })

  // 序列: onset(69) → hold_end(69) → onset(72) → hold_end(72)
  assert.deepEqual(types(evs),
    ['onset', 'hold_end', 'onset', 'hold_end'], `事件序列: ${JSON.stringify(evs)}`)
  assert.deepEqual(midis(evs), [69, 69, 72, 72])
  // 时间戳单调不减
  for (let i = 1; i < evs.length; i++)
    assert.ok(evs[i].timestampMs >= evs[i - 1].timestampMs, '时间戳倒退')
  // 起音时间落在第一段内(首个稳定帧), hold_end 落在静音段
  assert.ok(evs[0].timestampMs <= 64, `onset 应在前两帧: ${evs[0].timestampMs}`)
  assert.ok(evs[1].timestampMs >= 1000, `hold_end 应在静音 300ms 后: ${evs[1].timestampMs}`)
  assert.ok(evs[1].timestampMs < 1000 + 500, 'hold_end 应在静音段内')
  // 置信度透传
  assert.ok(evs.every((e) => e.confidence > 0.5 && e.confidence <= 1))
})

test('B: 重复音 — 440 → 跳 494 → 回 440 → 回同音即新事件', () => {
  const m = new MicNoteStateMachine()
  const evs = []
  let t = 0
  t = seg(m, evs, { midiHz: 440, seconds: 0.6, t0: t })
  t = seg(m, evs, { midiHz: 493.88, seconds: 0.4, t0: t })   // B4 (midi 71)
  t = seg(m, evs, { midiHz: 440, seconds: 0.6, t0: t })      // 回 A4
  // onset(69) → [hold_end(69), onset(71)] → [hold_end(71), onset(69)]
  assert.deepEqual(types(evs),
    ['onset', 'hold_end', 'onset', 'hold_end', 'onset'], JSON.stringify(evs))
  assert.deepEqual(midis(evs), [69, 69, 71, 71, 69])
})

test('C: 持续音去重 — 3s 同音只发 1 次 onset, 零其他事件', () => {
  const m = new MicNoteStateMachine()
  const evs = []
  seg(m, evs, { midiHz: 440, seconds: 3, t0: 0 })
  assert.deepEqual(types(evs), ['onset'])
  assert.deepEqual(midis(evs), [69])
})

test('D: 置信度门限 — 低于阈值不输出', () => {
  const m = new MicNoteStateMachine()
  const evs = []
  seg(m, evs, { midiHz: 440, seconds: 1, conf: 0.5, t0: 0 })  // 阈值 0.6
  assert.deepEqual(evs, [])
  // 高置信恢复后正常起音
  let t = 1000
  t = seg(m, evs, { midiHz: 440, seconds: 0.5, conf: 0.9, t0: t })
  assert.deepEqual(types(evs), ['onset'])
})

test('E: RMS 静音门限 — 低电平帧不输出', () => {
  const m = new MicNoteStateMachine()
  const evs = []
  seg(m, evs, { midiHz: 440, seconds: 1, rms: 0.004, t0: 0 })  // < 0.006
  assert.deepEqual(evs, [])
})

test('F: 揉弦容错 — ±0.4 半音抖动不重触发', () => {
  const m = new MicNoteStateMachine()
  const evs = []
  let t = 0
  const n = Math.round(1000 / FRAME_MS)
  for (let i = 0; i < n; i++) {
    const wobble = Math.sin(i / 3) * 0.4                      // ±0.4 半音
    const hz = 440 * Math.pow(2, wobble / 12)
    evs.push(...m.process({ rms: 0.3, f0: hz, confidence: 0.9,
                            timestampMs: t + i * FRAME_MS }))
  }
  assert.deepEqual(types(evs), ['onset'], `揉弦被误判: ${JSON.stringify(evs)}`)
  assert.equal(evs[0].midi, 69)
})

test('G: PCM 端到端合成注入 — 440Hz 1s → 静音 → 523Hz 整链路', () => {
  const sr = MIC_SAMPLE_RATE
  // 合成 PCM: 正弦段(幅度 0.4) + 数字静音 + 第二段 (synthetic PCM)
  const pcm = []
  const sine = (hz, sec) => {
    const n = Math.round(sec * sr)
    for (let i = 0; i < n; i++) pcm.push(0.4 * Math.sin(2 * Math.PI * hz * i / sr))
  }
  const silence = (sec) => {
    for (let i = 0; i < Math.round(sec * sr); i++) pcm.push(0)
  }
  sine(440, 1.0)
  silence(0.5)
  sine(523.25, 1.0)

  // 按 512 样本块注入 → 1024 窗/512 步进(与 MicCapture.handleChunk 同构)
  const m = new MicNoteStateMachine()
  const evs = []
  let frameIdx = 0
  let buf = []
  const CHUNK = 512
  for (let c = 0; c < pcm.length; c += CHUNK) {
    buf.push(...pcm.slice(c, c + CHUNK))
    while (buf.length >= 1024) {
      const frame = new Float32Array(buf.slice(0, 1024))
      evs.push(...processPcmFrame(m, frame, sr, (frameIdx++) * FRAME_MS))
      buf = buf.slice(512)
    }
  }

  // YIN 真值: 440→midi 69, 523.25→midi 72 (±0.6 半音)
  assert.ok(types(evs).includes('onset'), `应检测到起音: ${JSON.stringify(evs)}`)
  const onsetA = evs.find((e) => e.type === 'onset')
  assert.equal(onsetA.midi, 69, `首音应为 A4/69: ${onsetA.midi}`)
  const onsetC = evs.filter((e) => e.type === 'onset').find((e) => e.midi !== 69)
  assert.ok(onsetC, `应检测到第二音: ${JSON.stringify(midis(evs))}`)
  assert.equal(onsetC.midi, 72, `第二音应为 C5/72: ${onsetC.midi}`)
  // 中段静音必须产生 hold_end(69), 且不得把静音后的 C5 与 A4 混同
  const heIdx = types(evs).indexOf('hold_end')
  assert.ok(heIdx > 0, '应有 hold_end')
  assert.equal(evs[heIdx].midi, 69)
  const seq = evs.map((e) => `${e.type}:${e.midi}`).join(' → ')
  assert.match(seq, /^onset:69 .*hold_end:69 .*onset:72/, `序列异常: ${seq}`)
  // 帧分析真值抽查: YIN 对纯净正弦应高置信命中
  const probe = new Float32Array(
    pcm.slice(Math.round(0.4 * sr), Math.round(0.4 * sr) + 1024))
  const a = analyzePcmFrame(probe, sr)
  assert.ok(a.f0 !== null && Math.abs(a.f0 - 440) < 8,
    `YIN 应检出 440Hz: ${a.f0}`)
  assert.ok(a.confidence > 0.85, `纯弦置信度应高: ${a.confidence}`)
})

test('H: reset() — 会话边界无状态残留', () => {
  const m = new MicNoteStateMachine()
  const evs1 = []
  seg(m, evs1, { midiHz: 440, seconds: 1, t0: 0 })
  assert.equal(types(evs1).length, 1)
  m.reset()
  const evs2 = []
  seg(m, evs2, { midiHz: 440, seconds: 1, t0: 0 })
  assert.deepEqual(types(evs2), ['onset'], 'reset 后应重新起音')
})

test('I: 合法事件负载契约 (midi 整数 0..127, timestampMs 有限)', () => {
  const m = new MicNoteStateMachine()
  const evs = []
  seg(m, evs, { midiHz: 440, seconds: 0.5, t0: 0 })
  segSilence(m, evs, { seconds: 0.5, t0: 500 })
  for (const e of evs) {
    assert.ok(Number.isInteger(e.midi) && e.midi >= 0 && e.midi <= 127)
    assert.ok(Number.isFinite(e.timestampMs))
    assert.ok(e.type === 'onset' || e.type === 'hold_end')
    assert.ok(['onset', 'hold_end'].includes(e.type))
  }
})

test('J: 帧装配器 — 512 块 → 1024 窗/512 步进 样本级精确(实况链路回归)', () => {
  const asm = new MicFrameAssembler()
  // 斜坡样本: 值 = 全局下标(装配错位立刻可辨)
  // ramp samples: value = global index (any misalignment is visible)
  const chunkOf = (start, len) => {
    const c = new Float32Array(len)
    for (let i = 0; i < len; i++) c[i] = start + i
    return c
  }
  const emitted = []
  for (let c = 0; c < 10; c++) {
    const frames = asm.push(chunkOf(c * 512, 512))
    assert.ok(Array.isArray(frames), 'push 应返回帧数组')
    for (const f of frames) emitted.push({ at: c * 512, f })
    // 总推入 (c+1)*512, 每分析一窗丢 512(hop) → 每块之后恒为 512
    // (pushed (c+1)*512 minus one hop per emitted frame → always 512)
    assert.equal(asm.buffered, 512, `chunk ${c} 后缓冲计数错位: ${asm.buffered}`)
    assert.ok(asm.buffered < 1024 + 512, '缓冲必须随步进丢弃, 不得无限增长')
  }
  // 第 2 块起每块产出一帧(1024 窗就绪) → 共 9 帧
  assert.equal(emitted.length, 9, `应产出 9 窗: ${emitted.length}`)
  assert.ok(emitted.every((e) => e.f.length === 1024))
  // 样本级精确: 第 k 窗 = 全局样本 [512k .. 512k+1024)
  for (let k = 0; k < emitted.length; k++) {
    const base = k * 512
    for (let i = 0; i < 1024; i++) {
      if (emitted[k].f[i] !== base + i) {
        assert.fail(`窗 ${k}[${i}] = ${emitted[k].f[i]}, 应为 ${base + i}`)
      }
    }
  }
  // reset 后重新计数(会话边界无残留)
  asm.reset()
  assert.equal(asm.buffered, 0)
  assert.deepEqual(asm.push(chunkOf(0, 512)), [])
})
