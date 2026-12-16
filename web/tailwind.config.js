/** @type {import('tailwindcss').Config} */
// ViolinSense Design System V1.0 — Tailwind color mapping layer.
// 规范: web/design/DESIGN.md; token 源: web/src/design/tokens.css。
// Spec: web/design/DESIGN.md; token source: web/src/design/tokens.css.
//
// V1.0 变更 (changes):
//  1. 语义色改用 RGB 通道格式 rgb(var(--x-rgb) / <alpha-value>) — 修复此前所有
//     var() 颜色的 /xx 透明度类(bg-primary/15、border-error-red/40 等百余处)
//     不产出任何 CSS 的缺陷; 透明度修饰符在双主题下真实生效。
//     Semantic colors now use RGB-channel format — fixes the pre-existing
//     defect where alpha modifiers on var() colors emitted no CSS at all.
//  2. 新增 champagne 色族 (V1.0 身份色); amber-glow/secondary 从锈铜 #B87333
//     平移为香槟金族 — 旧类名继续可用, 色彩统一为一种金。
//     Added champagne family; legacy amber aliases now resolve to champagne.
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        // Graphite / Warm Ivory theme-adaptive scale (RGB channels enable alpha modifiers)
        'graphite-deep': 'rgb(var(--vs-canvas-rgb) / <alpha-value>)',
        'graphite-surface': 'rgb(var(--vs-surface-rgb) / <alpha-value>)',
        'graphite-elevated': 'rgb(var(--vs-surface-elevated-rgb) / <alpha-value>)',
        background: 'rgb(var(--vs-canvas-rgb) / <alpha-value>)',
        surface: 'rgb(var(--vs-surface-rgb) / <alpha-value>)',
        'surface-dim': 'rgb(var(--vs-canvas-rgb) / <alpha-value>)',
        'surface-bright': 'rgb(var(--vs-surface-elevated-rgb) / <alpha-value>)',
        'surface-variant': 'rgb(var(--vs-surface-elevated-rgb) / <alpha-value>)',
        'surface-container-lowest': 'rgb(var(--vs-surface-inset-rgb) / <alpha-value>)',
        'surface-container-low': 'rgb(var(--vs-rail-rgb) / <alpha-value>)',
        'surface-container': 'rgb(var(--vs-surface-rgb) / <alpha-value>)',
        'surface-container-high': 'rgb(var(--vs-surface-elevated-rgb) / <alpha-value>)',
        'surface-container-highest': 'rgb(var(--vs-surface-elevated-rgb) / <alpha-value>)',
        // Text
        'on-surface': 'rgb(var(--vs-text-rgb) / <alpha-value>)',
        'on-surface-variant': 'rgb(var(--vs-text-muted-rgb) / <alpha-value>)',
        'on-background': 'rgb(var(--vs-text-rgb) / <alpha-value>)',
        'silver-meta': 'rgb(var(--vs-text-subtle-rgb) / <alpha-value>)',
        outline: 'rgb(var(--vs-text-subtle-rgb) / <alpha-value>)',
        'outline-variant': 'rgb(var(--vs-border-strong-rgb) / <alpha-value>)',
        // Measurement teal (precision data / primary action)
        primary: 'rgb(var(--vs-teal-rgb) / <alpha-value>)',
        'on-primary': 'var(--vs-teal-fg)',
        'primary-container': 'rgb(var(--vs-teal-strong-rgb) / <alpha-value>)',
        'on-primary-container': 'var(--vs-teal-fg)',
        'primary-fixed': '#9be5dc',
        'primary-fixed-dim': '#84b7b5',
        'on-primary-fixed': 'var(--vs-teal-fg)',
        'on-primary-fixed-variant': '#0f4742',
        'pitch-curve': 'var(--vs-teal)',
        'surface-tint': 'var(--vs-teal)',
        'inverse-primary': '#1c6e67',
        // Champagne gold (V1.0 identity accent — artistry / "today" markers)
        champagne: 'rgb(var(--vs-champagne-rgb) / <alpha-value>)',
        'champagne-strong': 'var(--vs-champagne-strong)',
        'champagne-fg': 'var(--vs-champagne-fg)',
        // Classical warm accent — legacy alias, now unified to champagne family
        'amber-glow': 'rgb(var(--vs-amber-rgb) / <alpha-value>)',
        secondary: 'rgb(var(--vs-amber-rgb) / <alpha-value>)',
        'on-secondary': '#221a0e',
        'secondary-container': '#8c6a2f',
        'on-secondary-container': '#f7f1e4',
        'secondary-fixed': '#f7f1e4',
        'secondary-fixed-dim': '#c8a16a',
        'on-secondary-fixed': '#221a0e',
        'on-secondary-fixed-variant': '#7a5b2a',
        // Warm brass gold (legacy tertiary, unchanged)
        tertiary: '#d8b24c',
        'on-tertiary': '#332800',
        'tertiary-container': '#b9932e',
        'on-tertiary-container': '#fff4cc',
        'tertiary-fixed': '#f5df96',
        'tertiary-fixed-dim': '#d8b24c',
        'on-tertiary-fixed': '#221b00',
        'on-tertiary-fixed-variant': '#544600',
        // Error
        'error-red': 'rgb(var(--vs-danger-rgb) / <alpha-value>)',
        error: 'rgb(var(--vs-danger-rgb) / <alpha-value>)',
        'on-error': '#690005',
        'error-container': '#93000a',
        'on-error-container': '#ffdad6',
        // Inverse
        'inverse-surface': '#eae5d9',
        'inverse-on-surface': '#1c1a17',
      },
      borderRadius: {
        DEFAULT: '0.125rem',
        lg: '0.25rem',
        xl: '0.5rem',
        '2xl': '0.75rem',
        full: '9999px',
      },
      maxWidth: {
        page: '1440px',
      },
      fontFamily: {
        'headline-xl': ['"Playfair Display"', '"Noto Serif SC"', 'Georgia', 'serif'],
        'headline-lg': ['"Playfair Display"', '"Noto Serif SC"', 'Georgia', 'serif'],
        'headline-md': ['"Playfair Display"', '"Noto Serif SC"', 'Georgia', 'serif'],
        'body-lg': ['"Plus Jakarta Sans"', '"Noto Sans SC"', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        'body-md': ['"Plus Jakarta Sans"', '"Noto Sans SC"', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        'data-mono': ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
        'label-sm': ['"Plus Jakarta Sans"', '"Noto Sans SC"', 'ui-sans-serif', 'system-ui', 'sans-serif'],
      },
      fontSize: {
        'headline-xl': ['52px', { lineHeight: '1.1', letterSpacing: '-0.025em', fontWeight: '700' }],
        'headline-lg': ['32px', { lineHeight: '1.22', fontWeight: '600' }],
        'headline-md': ['22px', { lineHeight: '1.35', fontWeight: '500' }],
        'body-lg': ['17px', { lineHeight: '1.6', fontWeight: '400' }],
        'body-md': ['15px', { lineHeight: '1.55', fontWeight: '400' }],
        'data-mono': ['13px', { lineHeight: '1.4', letterSpacing: '0.02em', fontWeight: '500' }],
        'label-sm': ['11px', { lineHeight: '1', letterSpacing: '0.08em', fontWeight: '600' }],
      },
    },
  },
  plugins: [],
}
