import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { Analysis } from './pages/Analysis'
import { Diagnostics } from './pages/Diagnostics'
import { ExamAcademy } from './pages/ExamAcademy'
import { InstrumentDoctor } from './pages/InstrumentDoctor'
import { MusicWorkspace } from './pages/MusicWorkspace'
import { MusicStudio } from './pages/MusicStudio'
import { PerformancePractice } from './pages/PerformancePractice'
import { Ensemble } from './pages/Ensemble'
import { Exams } from './pages/Exams'
import { Gallery } from './pages/Gallery'
import { Home } from './pages/Home'
import { Maestro } from './pages/Maestro'
import { ModelHub } from './pages/ModelHub'
import { MotionStudio } from './pages/MotionStudio'
import { Practice } from './pages/Practice'
import { Research } from './pages/Research'
import { ScoreStudio } from './pages/ScoreStudio'
import { Story } from './pages/Story'
import { Studio } from './pages/Studio'
import { Upload } from './pages/Upload'

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Home />} />
        <Route path="/practice" element={<Practice />} />
        <Route path="/scores" element={<ScoreStudio />} />
        <Route path="/studio" element={<Studio />} />
        <Route path="/ensemble" element={<Ensemble />} />
        <Route path="/performance" element={<PerformancePractice />} />
        <Route path="/exam" element={<ExamAcademy />} />
        <Route path="/instrument-doctor" element={<InstrumentDoctor />} />
        <Route path="/motion" element={<MotionStudio />} />
        <Route path="/workspace" element={<MusicWorkspace />} />
        <Route path="/studio-music" element={<MusicStudio />} />
        <Route path="/exams" element={<Exams />} />
        <Route path="/maestro" element={<Maestro />} />
        <Route path="/diagnostics" element={<Diagnostics />} />
        <Route path="/research" element={<Research />} />
        <Route path="/models" element={<ModelHub />} />
        {/* Preserved V0.2 routes */}
        <Route path="/gallery" element={<Gallery />} />
        <Route path="/analysis/:sampleId" element={<Analysis />} />
        <Route path="/upload" element={<Upload />} />
        <Route path="/story" element={<Story />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
