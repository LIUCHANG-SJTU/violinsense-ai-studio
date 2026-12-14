import type { Analysis, SampleManifest } from './types'

const BASE = import.meta.env.BASE_URL

/** Load the public sample manifest. */
export async function fetchManifest(): Promise<SampleManifest> {
  const res = await fetch(`${BASE}samples/manifest.json`)
  if (!res.ok) throw new Error(`Failed to load manifest (${res.status})`)
  return (await res.json()) as SampleManifest
}

/** Load a single pre-computed analysis by sample id. */
export async function fetchAnalysis(id: string): Promise<Analysis> {
  const res = await fetch(`${BASE}analysis/${id}.json`)
  if (!res.ok) throw new Error(`Failed to load analysis (${res.status})`)
  return (await res.json()) as Analysis
}
