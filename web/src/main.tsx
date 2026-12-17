import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { LanguageProvider } from './i18n'
import { StudioProvider } from './lib/studioStore'
import { ThemeProvider } from './lib/theme'
import { initWebFonts } from './lib/webfonts'
import './index.css'

// 字体静默加载(fire-and-forget, 不阻塞首帧; 离线零控制台噪音)。
// Silent font loading (fire-and-forget; zero console noise offline).
initWebFonts()

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <ThemeProvider>
        <LanguageProvider>
          <StudioProvider>
            <App />
          </StudioProvider>
        </LanguageProvider>
      </ThemeProvider>
    </BrowserRouter>
  </React.StrictMode>,
)
