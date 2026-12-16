/**
 * Motion Studio 资产获取脚本(V1.0 工作流 M)。
 * Motion Studio asset fetcher (V1.0 flow M).
 *
 * 职责 / Responsibilities:
 *  1. 把 @mediapipe/tasks-vision npm 包内的 wasm 运行时复制到
 *     web/public/mediapipe/wasm(本地优先: 运行时零 CDN 依赖)。
 *     Copy the wasm runtime from the installed @mediapipe/tasks-vision npm
 *     package into web/public/mediapipe/wasm (local-first: no CDN at runtime).
 *  2. 下载 BlazePose(33 关键点)+ Hand(21×2 关键点)float16 模型到
 *     web/public/mediapipe/models(官方 storage.googleapis.com 通道)。
 *     Download the BlazePose (33-landmark) + hand (21×2) float16 models.
 *  3. sha256 逐文件校验(权威裁决; 缺失/不匹配非零退出, 不静默放行 —
 *     与 scripts/verify_model_download.py 同一纪律)。
 *     Verify every file by sha256 (authoritative; missing/mismatch exits
 *     non-zero, never silently passes — same discipline as
 *     scripts/verify_model_download.py).
 *
 * 说明 / Notes:
 *  - 产物写入 web/public/mediapipe/(git 忽略): 与仓库"模型二进制不入库,
 *    脚本+sha256 清单获取"的既有约定一致。资产缺失时 Motion Studio 运行时
 *    如实进入 BLOCKED 状态(能力检测见 src/lib/motionCapture.ts)。
 *    Outputs land in web/public/mediapipe/ (git-ignored), matching the repo
 *    convention "model binaries are fetched by script + sha256 manifest, never
 *    committed". Missing assets make Motion Studio report a structured BLOCKED
 *    state at runtime (see src/lib/motionCapture.ts).
 *  - 用法 / Usage: cd web && npm run fetch:motion
 *  - 许可证 / License: MediaPipe Apache-2.0 (npm 包 LICENSE/NOTICE + 模型官方
 *    发布页; 记录于 manifest.license 字段)。
 */
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const WEB_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const OUT_WASM_DIR = path.join(WEB_DIR, 'public', 'mediapipe', 'wasm')
const OUT_MODEL_DIR = path.join(WEB_DIR, 'public', 'mediapipe', 'models')
const MANIFEST_PATH = path.join(WEB_DIR, 'public', 'mediapipe', 'fetched-manifest.json')

// tasks-vision wasm 运行时(随 npm 包分发, 免网络; forVisionTasks 默认
// useModule=false → vision_wasm_internal.*, ES6 module 变体一并复制备用)。
// Wasm runtime shipped inside the npm package (no network needed); the
// default forVisionTasks(useModule=false) loads vision_wasm_internal.*, the
// ES6-module variant is copied alongside for completeness.
const WASM_FILES = [
  { file: 'vision_wasm_internal.js', sha256: '6923fb81cd329cc178bf6431810b075a5318ed82d4727ed0c14b99b4657159bb' },
  { file: 'vision_wasm_internal.wasm', sha256: 'f576c8eb51efd419e700b13c5802cfb9df1d150e1ada442a73eb1194bb2683e3' },
  { file: 'vision_wasm_module_internal.js', sha256: '046d9379701c7dfe637daa64abfa9a7202b5600ce1ea59a8fed86a57bb7a35e7' },
  { file: 'vision_wasm_module_internal.wasm', sha256: '14066d89e6339d0a5957754adb33f95e2e8b68a1276183d77dc7125e360cf48f' },
]

// 模型权重(float16, 官方版本化 URL /1/ — 不用 /latest/ 以保证可复现;
// sha256 为 2026-12-16 实测, /1/ 与 /latest/ 逐字节一致)。
// Model weights (float16, official versioned /1/ URLs — not /latest/, for
// reproducibility; sha256 measured 2026-12-16, /1/ is byte-identical to
// /latest/).
const MODEL_FILES = [
  {
    file: 'pose_landmarker_lite.task',
    url: 'https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task',
    sha256: '59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a',
    bytes: 5777746,
  },
  {
    file: 'hand_landmarker.task',
    url: 'https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task',
    sha256: 'fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1',
    bytes: 7819105,
  },
]

function sha256File(absPath) {
  const buf = readFileSync(absPath)
  return createHash('sha256').update(buf).digest('hex')
}

function sha256Data(data) {
  return createHash('sha256').update(data).digest('hex')
}

function copyWasmFromNodeModules() {
  // npm workspaces 下依赖会提升到仓库根 node_modules; 独立安装则在 web/node_modules
  // (deploy/Dockerfile.frontend 即此布局)。向上回溯解析, 两种布局都可用。
  // Under npm workspaces deps hoist to the repo-root node_modules; standalone
  // installs (deploy/Dockerfile.frontend) use web/node_modules. Walk up so
  // both layouts work.
  let pkgDir = null
  for (let dir = WEB_DIR; dir !== path.dirname(dir); dir = path.dirname(dir)) {
    const candidate = path.join(dir, 'node_modules', '@mediapipe', 'tasks-vision', 'wasm')
    if (existsSync(candidate)) {
      pkgDir = candidate
      break
    }
  }
  if (!pkgDir) {
    console.error('FAIL: @mediapipe/tasks-vision wasm dir not found (walked up from web/)')
    console.error('      → npm install  (先装依赖 / install dependencies first)')
    process.exit(2)
  }
  mkdirSync(OUT_WASM_DIR, { recursive: true })
  console.log(`wasm src ${pkgDir}`)
  const results = []
  for (const item of WASM_FILES) {
    const src = path.join(pkgDir, item.file)
    const dst = path.join(OUT_WASM_DIR, item.file)
    if (!existsSync(src)) {
      console.error(`FAIL: wasm file missing in package: ${item.file}`)
      process.exit(2)
    }
    const actual = sha256File(src)
    // npm 包内容与锁定版本不一致 → 拒绝复制(包升版必须同步更新本清单)。
    // Refuse to copy when the package content differs from the pinned manifest
    // (a package upgrade must update this manifest in the same change).
    if (actual !== item.sha256) {
      console.error(`FAIL: sha256 mismatch for wasm ${item.file}`)
      console.error(`      expected ${item.sha256}`)
      console.error(`      actual   ${actual}`)
      process.exit(3)
    }
    const data = readFileSync(src)
    writeFileSync(dst, data)
    results.push({ ...item, bytes: data.length, source: `node_modules/@mediapipe/tasks-vision/wasm/${item.file}` })
    console.log(`OK wasm  ${item.file} (${data.length} bytes)`)
  }
  return results
}

function downloadModels() {
  mkdirSync(OUT_MODEL_DIR, { recursive: true })
  const results = []
  for (const item of MODEL_FILES) {
    const dst = path.join(OUT_MODEL_DIR, item.file)
    if (existsSync(dst) && sha256File(dst) === item.sha256) {
      console.log(`SKIP     ${item.file} (already fetched, sha256 match)`)
      results.push({ ...item, bytes: statSync(dst).size, source: item.url, fetched: false })
      continue
    }
    console.log(`GET      ${item.url}`)
    // 同步下载(单文件 ~6-8MB, 简单优先; 走环境代理)。
    // Synchronous download (~6-8MB per file; honors http(s)_proxy env vars).
    const tmp = `${dst}.part`
    try {
      execFileSync('curl', ['-fsSL', '--retry', '3', '--max-time', '300', '-o', tmp, item.url], {
        stdio: ['ignore', 'ignore', 'inherit'],
      })
    } catch (err) {
      console.error(`FAIL: download error for ${item.file}: ${err.message}`)
      process.exit(4)
    }
    const data = readFileSync(tmp)
    const actual = sha256Data(data)
    if (actual !== item.sha256) {
      console.error(`FAIL: sha256 mismatch for model ${item.file}`)
      console.error(`      expected ${item.sha256}`)
      console.error(`      actual   ${actual}`)
      process.exit(3)
    }
    writeFileSync(dst, data)
    // 清理 .part 临时文件(失败路径已由 process.exit 前置, 成功路径在此移除)。
    // Remove the .part temp file on the success path (failures exit earlier).
    rmSync(tmp, { force: true })
    results.push({ ...item, bytes: data.length, source: item.url, fetched: true })
    console.log(`OK model ${item.file} (${data.length} bytes, sha256 verified)`)
  }
  return results
}

function main() {
  console.log('== Motion Studio assets: wasm (npm) + models (official channel) ==')
  const wasm = copyWasmFromNodeModules()
  const models = downloadModels()
  const manifest = {
    generated: new Date().toISOString(),
    license: 'Apache-2.0 (MediaPipe; see node_modules/@mediapipe/tasks-vision/{LICENSE,NOTICE})',
    runtime: '@mediapipe/tasks-vision',
    files: [...wasm, ...models].map(({ sha256, file, bytes, source }) => ({ file, sha256, bytes, source })),
    note: 'Fetched by web/scripts/fetchMotionAssets.mjs — sha256 is authoritative; do not commit binaries.',
  }
  writeFileSync(MANIFEST_PATH, `${JSON.stringify(manifest, null, 2)}\n`)
  console.log(`OK manifest ${path.relative(WEB_DIR, MANIFEST_PATH)}`)
  console.log('== all assets verified ==')
}

main()
