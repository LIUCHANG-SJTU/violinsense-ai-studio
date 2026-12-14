import type { MusicIRDocTS } from './musicir'

export type TrackSourceType =
  | 'browser_procedural'
  | 'user_upload'
  | 'recorded_take'
  | 'backend_generated'

export interface LibraryTrack {
  id: string
  title: string
  artist: string
  sourceType: TrackSourceType
  bpm: number
  musicKey: string
  durationSec: number
  lyrics: string
  tags: string[]
  folder: string
  favorite: boolean
  coverUrl?: string
  waveform: number[]
  mimeType: string
  audioBlob?: Blob
  createdAt: string
}

export interface SavedExamAttempt {
  id: string
  syllabusId: string
  instrument: 'violin' | 'piano' | 'guitar'
  grade: number
  components: Record<string, number | null>
  scoredPoints: number
  possiblePoints: number
  band: string
  createdAt: string
}

export interface PracticeRecord {
  id: string
  instrument: 'violin' | 'piano' | 'guitar'
  title: string
  targetNote: string
  meanCentsError: number | null
  voicedRatio: number
  durationSec: number
  analysisId?: string
  createdAt: string
}

const DB_NAME = 'violinsense_v04_db'
const DB_VERSION = 1

function openDB(): Promise<IDBDatabase | null> {
  if (typeof window === 'undefined' || !('indexedDB' in window)) {
    return Promise.resolve(null)
  }
  return new Promise((resolve) => {
    try {
      const req = window.indexedDB.open(DB_NAME, DB_VERSION)
      req.onupgradeneeded = () => {
        const db = req.result
        if (!db.objectStoreNames.contains('tracks')) db.createObjectStore('tracks', { keyPath: 'id' })
        if (!db.objectStoreNames.contains('scores')) db.createObjectStore('scores', { keyPath: 'id' })
        if (!db.objectStoreNames.contains('practice')) db.createObjectStore('practice', { keyPath: 'id' })
        if (!db.objectStoreNames.contains('exams')) db.createObjectStore('exams', { keyPath: 'id' })
      }
      req.onsuccess = () => resolve(req.result)
      req.onerror = () => resolve(null)
    } catch {
      resolve(null)
    }
  })
}

async function idbGetAll<T>(storeName: string): Promise<T[]> {
  const db = await openDB()
  if (!db) return []
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(storeName, 'readonly')
      const req = tx.objectStore(storeName).getAll()
      req.onsuccess = () => resolve((req.result as T[]) || [])
      req.onerror = () => resolve([])
    } catch {
      resolve([])
    }
  })
}

async function idbPut<T>(storeName: string, value: T): Promise<boolean> {
  const db = await openDB()
  if (!db) return false
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(storeName, 'readwrite')
      tx.objectStore(storeName).put(value)
      tx.oncomplete = () => resolve(true)
      tx.onerror = () => resolve(false)
    } catch {
      resolve(false)
    }
  })
}

async function idbDelete(storeName: string, key: string): Promise<boolean> {
  const db = await openDB()
  if (!db) return false
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(storeName, 'readwrite')
      tx.objectStore(storeName).delete(key)
      tx.oncomplete = () => resolve(true)
      tx.onerror = () => resolve(false)
    } catch {
      resolve(false)
    }
  })
}

export const mediaLibrary = {
  getTracks: () => idbGetAll<LibraryTrack>('tracks'),
  saveTrack: (track: LibraryTrack) => idbPut('tracks', track),
  deleteTrack: (id: string) => idbDelete('tracks', id),

  getScores: () => idbGetAll<MusicIRDocTS>('scores'),
  saveScore: (score: MusicIRDocTS) => idbPut('scores', score),
  deleteScore: (id: string) => idbDelete('scores', id),

  getPractice: () => idbGetAll<PracticeRecord>('practice'),
  savePractice: (rec: PracticeRecord) => idbPut('practice', rec),

  getExams: () => idbGetAll<SavedExamAttempt>('exams'),
  saveExam: (att: SavedExamAttempt) => idbPut('exams', att),
}
