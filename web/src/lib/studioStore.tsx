import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import {
  getConfiguredApiBase,
  getSavedLocalAnalyses,
  probeBackendHealth,
  probeBackendModels,
  saveLocalAnalysis,
  setConfiguredApiBase,
} from '../data/api'
import type { Analysis, BackendHealth, BackendModelsResponse, JobRecord } from '../data/types'
import {
  mediaLibrary,
  type LibraryTrack,
  type PracticeRecord,
  type SavedExamAttempt,
} from './mediaLibrary'
import { BUILTIN_SCORES, type MusicIRDocTS } from './musicir'

export type RuntimeMode = 'browser_local' | 'self_hosted' | 'optional_cloud'

export interface PracticeEvidenceSnapshot {
  instrument: 'violin' | 'piano' | 'guitar'
  target_note: string
  mean_cents_error: number | null
  std_cents_error: number | null
  voiced_ratio: number | null
  vibrato_rate_hz: number | null
  vibrato_extent_cents: number | null
  alignment_lag_ms?: number | null
  source_label: string
  recorded_at: string
}

interface StudioContextValue {
  // Runtime Mode (3 explicit self-hosted/local/cloud tiers)
  runtimeMode: RuntimeMode
  apiBaseUrl: string
  updateApiBaseUrl: (url: string) => Promise<void>
  backendHealth: BackendHealth | null
  backendModels: BackendModelsResponse | null
  probingBackend: boolean
  refreshBackend: () => Promise<void>

  // Active MusicIR Score + Undo/Redo + Saved Library
  activeScore: MusicIRDocTS
  setActiveScore: (doc: MusicIRDocTS) => void
  pushScoreVersion: (next: MusicIRDocTS) => void
  undoScore: () => void
  redoScore: () => void
  canUndoScore: boolean
  canRedoScore: boolean
  savedScores: MusicIRDocTS[]
  saveCurrentScoreToLibrary: () => Promise<void>

  // Persistent IndexedDB Media Library & History (Zero fake defaults!)
  tracks: LibraryTrack[]
  saveTrackToLibrary: (track: LibraryTrack) => Promise<void>
  deleteTrackFromLibrary: (id: string) => Promise<void>
  toggleTrackFavorite: (id: string) => Promise<void>

  practiceRecords: PracticeRecord[]
  addPracticeRecord: (rec: PracticeRecord) => Promise<void>

  examAttempts: SavedExamAttempt[]
  addExamAttempt: (attempt: SavedExamAttempt) => Promise<void>

  localAnalyses: Analysis[]
  addLocalAnalysis: (analysis: Analysis) => void

  // Grounded Practice Evidence (null until user records/uploads/selects real data)
  latestEvidence: PracticeEvidenceSnapshot | null
  setLatestEvidence: (ev: PracticeEvidenceSnapshot | null) => void

  // Async Generation / Transcription Jobs
  jobs: JobRecord[]
  addJob: (job: JobRecord) => void

  // Global Cross-Page Audio Player
  currentTrack: LibraryTrack | null
  isPlaying: boolean
  currentTime: number
  duration: number
  volume: number
  playbackRate: number
  loopTrack: boolean
  playTrack: (track: LibraryTrack) => void
  togglePlay: () => void
  seekTo: (sec: number) => void
  setVolume: (vol: number) => void
  setPlaybackRate: (rate: number) => void
  toggleLoop: () => void
  nextTrack: () => void
  prevTrack: () => void
}

const StudioContext = createContext<StudioContextValue | null>(null)

export function StudioProvider({ children }: { children: ReactNode }) {
  const [activeScore, setActiveScoreState] = useState<MusicIRDocTS>(BUILTIN_SCORES[0])
  const [scoreHistory, setScoreHistory] = useState<MusicIRDocTS[]>([])
  const [redoStack, setRedoStack] = useState<MusicIRDocTS[]>([])
  const [savedScores, setSavedScores] = useState<MusicIRDocTS[]>([])

  const [tracks, setTracks] = useState<LibraryTrack[]>([])
  const [practiceRecords, setPracticeRecords] = useState<PracticeRecord[]>([])
  const [examAttempts, setExamAttempts] = useState<SavedExamAttempt[]>([])

  const [apiBaseUrl, setApiBaseUrlState] = useState<string>(() => getConfiguredApiBase())
  const [backendHealth, setBackendHealth] = useState<BackendHealth | null>(null)
  const [backendModels, setBackendModels] = useState<BackendModelsResponse | null>(null)
  const [probingBackend, setProbingBackend] = useState(false)

  const [localAnalyses, setLocalAnalyses] = useState<Analysis[]>(() =>
    Object.values(getSavedLocalAnalyses()).reverse(),
  )
  const [jobs, setJobs] = useState<JobRecord[]>([])
  // Strictly null on fresh launch — never fabricate user acoustic history!
  const [latestEvidence, setLatestEvidence] = useState<PracticeEvidenceSnapshot | null>(null)

  // --- Global Persistent Audio Player State ---
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const objectUrlRef = useRef<string | null>(null)
  const [currentTrackId, setCurrentTrackId] = useState<string | null>(null)
  const [isPlaying, setIsPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [volume, setVolumeState] = useState(0.85)
  const [playbackRate, setPlaybackRateState] = useState(1.0)
  const [loopTrack, setLoopTrack] = useState(false)

  const currentTrack = tracks.find((t) => t.id === currentTrackId) ?? null

  // Hydrate IndexedDB on mount
  useEffect(() => {
    let alive = true
    Promise.all([
      mediaLibrary.getTracks(),
      mediaLibrary.getScores(),
      mediaLibrary.getPractice(),
      mediaLibrary.getExams(),
    ]).then(([tr, sc, pr, ex]) => {
      if (!alive) return
      setTracks(tr.sort((a, b) => b.createdAt.localeCompare(a.createdAt)))
      setSavedScores(sc)
      setPracticeRecords(pr.sort((a, b) => b.createdAt.localeCompare(a.createdAt)))
      setExamAttempts(ex.sort((a, b) => b.createdAt.localeCompare(a.createdAt)))
    })
    return () => {
      alive = false
    }
  }, [])

  // Setup shared HTMLAudioElement once
  useEffect(() => {
    const audio = new Audio()
    audio.preload = 'metadata'
    audio.volume = volume
    audioRef.current = audio

    const onTime = () => setCurrentTime(audio.currentTime || 0)
    const onMeta = () => setDuration(audio.duration || 0)
    const onPlay = () => setIsPlaying(true)
    const onPause = () => setIsPlaying(false)
    const onEnded = () => setIsPlaying(false)

    audio.addEventListener('timeupdate', onTime)
    audio.addEventListener('loadedmetadata', onMeta)
    audio.addEventListener('play', onPlay)
    audio.addEventListener('pause', onPause)
    audio.addEventListener('ended', onEnded)

    return () => {
      audio.pause()
      audio.removeEventListener('timeupdate', onTime)
      audio.removeEventListener('loadedmetadata', onMeta)
      audio.removeEventListener('play', onPlay)
      audio.removeEventListener('pause', onPause)
      audio.removeEventListener('ended', onEnded)
      if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (audioRef.current) audioRef.current.loop = loopTrack
  }, [loopTrack])

  const playTrack = useCallback((track: LibraryTrack) => {
    const audio = audioRef.current
    if (!audio || !track.audioBlob) return
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current)
      objectUrlRef.current = null
    }
    const url = URL.createObjectURL(track.audioBlob)
    objectUrlRef.current = url
    audio.src = url
    audio.playbackRate = playbackRate
    audio.volume = volume
    audio.loop = loopTrack
    setCurrentTrackId(track.id)
    setCurrentTime(0)
    setDuration(track.durationSec)
    void audio.play().catch(() => setIsPlaying(false))
  }, [loopTrack, playbackRate, volume])

  const togglePlay = useCallback(() => {
    const audio = audioRef.current
    if (!audio || !audio.src) return
    if (audio.paused) {
      void audio.play().catch(() => setIsPlaying(false))
    } else {
      audio.pause()
    }
  }, [])

  const seekTo = useCallback((sec: number) => {
    const audio = audioRef.current
    if (!audio) return
    audio.currentTime = Math.max(0, Math.min(audio.duration || sec, sec))
    setCurrentTime(audio.currentTime)
  }, [])

  const setVolume = useCallback((vol: number) => {
    const v = Math.max(0, Math.min(1, vol))
    setVolumeState(v)
    if (audioRef.current) audioRef.current.volume = v
  }, [])

  const setPlaybackRate = useCallback((rate: number) => {
    setPlaybackRateState(rate)
    if (audioRef.current) audioRef.current.playbackRate = rate
  }, [])

  const toggleLoop = useCallback(() => setLoopTrack((l) => !l), [])

  const nextTrack = useCallback(() => {
    if (!tracks.length) return
    const idx = tracks.findIndex((t) => t.id === currentTrackId)
    const next = tracks[(idx + 1) % tracks.length]
    if (next) playTrack(next)
  }, [tracks, currentTrackId, playTrack])

  const prevTrack = useCallback(() => {
    if (!tracks.length) return
    const idx = tracks.findIndex((t) => t.id === currentTrackId)
    const prev = tracks[(idx - 1 + tracks.length) % tracks.length]
    if (prev) playTrack(prev)
  }, [tracks, currentTrackId, playTrack])

  // Backend probing
  const refreshBackend = useCallback(async (overrideUrl?: string) => {
    const target = overrideUrl ?? getConfiguredApiBase()
    if (!target) {
      setBackendHealth(null)
      setBackendModels(null)
      return
    }
    setProbingBackend(true)
    const [h, m] = await Promise.all([probeBackendHealth(target), probeBackendModels(target)])
    setBackendHealth(h)
    setBackendModels(m)
    setProbingBackend(false)
  }, [])

  useEffect(() => {
    void refreshBackend()
  }, [refreshBackend])

  const updateApiBaseUrl = useCallback(
    async (url: string) => {
      const clean = url.trim().replace(/\/+$/, '')
      setConfiguredApiBase(clean)
      setApiBaseUrlState(clean)
      await refreshBackend(clean)
    },
    [refreshBackend],
  )

  const hasCloudByok = Boolean(
    backendModels?.providers?.some(
      (p) => p.kind === 'server_byok' && p.status === 'configured_server_side',
    ),
  )
  const runtimeMode: RuntimeMode = backendHealth
    ? hasCloudByok
      ? 'optional_cloud'
      : 'self_hosted'
    : 'browser_local'

  // Score state with Undo + Redo
  const setActiveScore = useCallback((doc: MusicIRDocTS) => {
    setScoreHistory([])
    setRedoStack([])
    setActiveScoreState(doc)
  }, [])

  const pushScoreVersion = useCallback((next: MusicIRDocTS) => {
    setActiveScoreState((prev) => {
      setScoreHistory((h) => [...h.slice(-19), prev])
      setRedoStack([])
      return next
    })
  }, [])

  const undoScore = useCallback(() => {
    setScoreHistory((h) => {
      if (!h.length) return h
      const previous = h[h.length - 1]
      setActiveScoreState((curr) => {
        setRedoStack((r) => [...r, curr])
        return previous
      })
      return h.slice(0, -1)
    })
  }, [])

  const redoScore = useCallback(() => {
    setRedoStack((r) => {
      if (!r.length) return r
      const nextDoc = r[r.length - 1]
      setActiveScoreState((curr) => {
        setScoreHistory((h) => [...h, curr])
        return nextDoc
      })
      return r.slice(0, -1)
    })
  }, [])

  const saveCurrentScoreToLibrary = useCallback(async () => {
    await mediaLibrary.saveScore(activeScore)
    setSavedScores((prev) => [activeScore, ...prev.filter((s) => s.id !== activeScore.id)])
  }, [activeScore])

  const saveTrackToLibrary = useCallback(async (track: LibraryTrack) => {
    await mediaLibrary.saveTrack(track)
    setTracks((prev) => [track, ...prev.filter((t) => t.id !== track.id)])
  }, [])

  const deleteTrackFromLibrary = useCallback(async (id: string) => {
    await mediaLibrary.deleteTrack(id)
    setTracks((prev) => prev.filter((t) => t.id !== id))
    if (currentTrackId === id && audioRef.current) {
      audioRef.current.pause()
      setCurrentTrackId(null)
    }
  }, [currentTrackId])

  const toggleTrackFavorite = useCallback(async (id: string) => {
    const target = tracks.find((t) => t.id === id)
    if (!target) return
    const updated = { ...target, favorite: !target.favorite }
    await mediaLibrary.saveTrack(updated)
    setTracks((prev) => prev.map((t) => (t.id === id ? updated : t)))
  }, [tracks])

  const addPracticeRecord = useCallback(async (rec: PracticeRecord) => {
    await mediaLibrary.savePractice(rec)
    setPracticeRecords((prev) => [rec, ...prev.filter((p) => p.id !== rec.id)])
  }, [])

  const addExamAttempt = useCallback(async (attempt: SavedExamAttempt) => {
    await mediaLibrary.saveExam(attempt)
    setExamAttempts((prev) => [attempt, ...prev.filter((e) => e.id !== attempt.id)])
  }, [])

  const addLocalAnalysis = useCallback(
    (analysis: Analysis) => {
      saveLocalAnalysis(analysis)
      setLocalAnalyses((prev) => [analysis, ...prev.filter((a) => a.sample_id !== analysis.sample_id)])
      setLatestEvidence({
        instrument: 'violin',
        target_note: analysis.target_note,
        mean_cents_error: analysis.summary.mean_cents_error,
        std_cents_error: analysis.summary.std_f0_hz,
        voiced_ratio: analysis.summary.voiced_ratio,
        vibrato_rate_hz: analysis.meta?.vibrato?.rate_hz ?? null,
        vibrato_extent_cents: analysis.meta?.vibrato?.extent_cents ?? null,
        source_label: analysis.title,
        recorded_at: new Date().toISOString(),
      })
      void addPracticeRecord({
        id: `pr_${analysis.sample_id}`,
        instrument: 'violin',
        title: analysis.title,
        targetNote: analysis.target_note,
        meanCentsError: analysis.summary.mean_cents_error,
        voicedRatio: analysis.summary.voiced_ratio,
        durationSec: analysis.duration_sec,
        analysisId: analysis.sample_id,
        createdAt: new Date().toISOString(),
      })
    },
    [addPracticeRecord],
  )

  const addJob = useCallback((job: JobRecord) => {
    setJobs((prev) => [job, ...prev.slice(0, 29)])
  }, [])

  return (
    <StudioContext.Provider
      value={{
        runtimeMode,
        apiBaseUrl,
        updateApiBaseUrl,
        backendHealth,
        backendModels,
        probingBackend,
        refreshBackend,
        activeScore,
        setActiveScore,
        pushScoreVersion,
        undoScore,
        redoScore,
        canUndoScore: scoreHistory.length > 0,
        canRedoScore: redoStack.length > 0,
        savedScores,
        saveCurrentScoreToLibrary,
        tracks,
        saveTrackToLibrary,
        deleteTrackFromLibrary,
        toggleTrackFavorite,
        practiceRecords,
        addPracticeRecord,
        examAttempts,
        addExamAttempt,
        localAnalyses,
        addLocalAnalysis,
        latestEvidence,
        setLatestEvidence,
        jobs,
        addJob,
        currentTrack,
        isPlaying,
        currentTime,
        duration,
        volume,
        playbackRate,
        loopTrack,
        playTrack,
        togglePlay,
        seekTo,
        setVolume,
        setPlaybackRate,
        toggleLoop,
        nextTrack,
        prevTrack,
      }}
    >
      {children}
    </StudioContext.Provider>
  )
}

export function useStudio(): StudioContextValue {
  const ctx = useContext(StudioContext)
  if (!ctx) throw new Error('useStudio must be used inside StudioProvider')
  return ctx
}
