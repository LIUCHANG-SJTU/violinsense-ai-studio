/**
 * webfonts — Google Fonts 静默加载器(FontFace API)。
 * webfonts — silent Google Fonts loader via the FontFace API.
 *
 * 范围 (Scope): 替换 index.html 的 fonts.googleapis.com <link> 标签。
 * 动机(AGENTS.md #1 零云服务 + R6 验收 0 console.error 契约):
 *   - 离线集群/自托管环境无法访问 CDN, <link> 的资源失败会以
 *     console.error("Failed to load resource") 出现, 污染逐页验收;
 *   - FontFace API 路径下, CSS 与字体二进制都经 fetch() 获取, 失败只是
 *     rejected promise → 本模块逐面 catch, 零控制台噪音; 在线环境效果
 *     与原 <link> + display=swap 等价(字面无变化, 字体到位即换装)。
 * Scope: replaces the fonts.googleapis.com <link> tags in index.html.
 * Rationale (AGENTS.md #1 zero-cloud + R6 "0 console.error" contract):
 *   offline clusters cannot reach the CDN and a dead <link> logs console
 *   errors; the FontFace path fetches CSS/binaries via fetch() whose
 *   rejections are caught per-face — zero console noise offline, identical
 *   rendering online (swap semantics preserved).
 *
 * 诚实性: 加载失败不伪造字体 — 页面如实回落到系统字体栈(index.css tokens)。
 * Honesty: on failure no fake font is injected; pages fall back to the
 * system font stack declared in index.css tokens.
 */

const FONT_CSS_URLS = [
  // 文本家族: Playfair Display / Noto Serif SC / Plus Jakarta Sans /
  //          Noto Sans SC / JetBrains Mono
  // Text families (serif display, CJK serif/sans, UI sans, mono).
  'https://fonts.googleapis.com/css2?family=Playfair+Display:wght@500;600;700' +
    '&family=Noto+Serif+SC:wght@500;600;700&family=Plus+Jakarta+Sans:wght@400;500;600;700' +
    '&family=Noto+Sans+SC:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap',
  // 图标: Material Symbols Outlined(可变轴, Icon.tsx 用 fontVariationSettings)
  // Icons: Material Symbols Outlined (variable axes, driven by Icon.tsx).
  'https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:' +
    'opsz,wght,FILL,GRAD@20..48,100..700,0..1,-50..200&display=swap',
]

const FETCH_TIMEOUT_MS = 5000

interface FaceSpec {
  family: string
  url: string
  weight?: string
  style?: string
  stretch?: string
  unicodeRange?: string
  display?: string
}

/** 从一条 CSS 声明里取 `key: value;`。Pull a `key: value;` out of one CSS rule. */
function readDescriptor(rule: string, key: string): string | undefined {
  const m = rule.match(new RegExp(`${key}\\s*:\\s*([^;]+);`))
  return m ? m[1].trim().replace(/^['"]|['"]$/g, '') : undefined
}

/** 解析 css2 响应为逐面规格(含 unicode-range, CJK 分片子集不受影响)。
 *  Parse a css2 response into per-face specs (unicode-range kept — CJK
 *  subsetting still works through document.fonts). */
function parseCssToFaces(css: string): FaceSpec[] {
  const faces: FaceSpec[] = []
  const blocks = css.match(/@font-face\s*\{[^}]*\}/g) ?? []
  for (const block of blocks) {
    const urlMatch = block.match(/url\((https:\/\/[^)]+\.woff2)\)/)
    const family = readDescriptor(block, 'font-family')
    if (!urlMatch || !family) continue
    faces.push({
      family,
      url: urlMatch[1],
      weight: readDescriptor(block, 'font-weight'),
      style: readDescriptor(block, 'font-style'),
      stretch: readDescriptor(block, 'font-stretch'),
      unicodeRange: readDescriptor(block, 'unicode-range'),
      display: readDescriptor(block, 'font-display'),
    })
  }
  return faces
}

async function loadCssFaces(cssUrl: string): Promise<void> {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS)
  let css: string
  try {
    const res = await fetch(cssUrl, { signal: controller.signal })
    if (!res.ok) return
    css = await res.text()
  } catch {
    // 离线/代理拦截: 静默回落系统字体栈, 零控制台噪音。
    // Offline / proxy interception: silently fall back, no console noise.
    return
  } finally {
    clearTimeout(timer)
  }
  for (const spec of parseCssToFaces(css)) {
    try {
      const face = new FontFace(spec.family, `url(${spec.url})`, {
        weight: spec.weight ?? 'normal',
        style: spec.style ?? 'normal',
        stretch: spec.stretch ?? 'normal',
        unicodeRange: spec.unicodeRange,
        display: spec.display === 'block' || spec.display === 'fallback'
          || spec.display === 'optional' ? spec.display : 'swap',
      })
      const loaded = await face.load().catch(() => null)
      if (loaded) document.fonts.add(loaded)
    } catch {
      // 单面失败不牵连其余面(逐面静默)。
      // Per-face failure stays contained — no console output.
    }
  }
}

let started = false

/** 应用启动后调用一次(fire-and-forget, 不阻塞首帧)。
 *  Call once at app start (fire-and-forget, never blocks first paint). */
export function initWebFonts(): void {
  if (started) return
  started = true
  // 部署开关 VITE_FONT_CDN=off: 完全跳过 CDN 尝试(零网络请求, 零控制台
  // 噪音)。必须走这个开关的原因: fetch() 的网络失败本身会以浏览器级
  // "Failed to load resource" console.error 记录(pilot 51497162 实证),
  // FontFace 的 JS 层 catch 拦不掉它; 离线验收要 0 console.error, 就必须
  // 不发起请求。默认(未设置)仍尝试 CDN — 在线部署的字体体验不变。
  // Deployment switch VITE_FONT_CDN=off: skip all CDN attempts (zero
  // network requests, zero console noise). The switch is required because a
  // failed fetch logs a browser-level resource error that JS-level catches
  // cannot suppress; offline acceptance needs "0 console.error", so it must
  // not attempt at all. Default (unset) still tries the CDN — online
  // deployments keep identical typography.
  const cdn = import.meta.env.VITE_FONT_CDN
  if (cdn === 'off') return
  void (async () => {
    for (const url of FONT_CSS_URLS) await loadCssFaces(url)
  })()
}
