import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { Home } from './pages/Home'
import { Gallery } from './pages/Gallery'
import { Analysis } from './pages/Analysis'
import { Studio } from './pages/Studio'
import { Upload } from './pages/Upload'
import { Story } from './pages/Story'

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Home />} />
        <Route path="/gallery" element={<Gallery />} />
        <Route path="/analysis/:sampleId" element={<Analysis />} />
        <Route path="/studio" element={<Studio />} />
        <Route path="/upload" element={<Upload />} />
        <Route path="/story" element={<Story />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
