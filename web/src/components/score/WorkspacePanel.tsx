/**
 * Workspace 保存/重开面板(R5 Agent X)— 复用已有 /workspace 资产 API。
 *
 * 行为:
 *  - 保存: 当前乐谱 MusicIR 存入 asset.meta(kind='score'), 客户端预检 240KB
 *    (服务端上限 256KB — 超限显式报错, 不静默截断)
 *  - 重开: 列表(kind=score, 最近 8 条)→ 一键载回工作台(验收 A 的"重新打开")
 *  - 失败诚实展示(PG 未配置/不可达 → degraded 提示, 不假装已保存)
 *
 * EN: Workspace save/reopen panel reusing the existing /workspace asset API.
 * Save stores MusicIR in asset.meta (client-side 240KB pre-check vs the 256KB
 * server cap); reopen lists recent score assets and loads one back. Failures
 * (DB unconfigured/unreachable) are surfaced honestly.
 */
import { useCallback, useEffect, useState } from 'react'
import { Icon } from '../Icon'
import { getConfiguredApiBase } from '../../data/api'
import {
  createAsset,
  listAssets,
  type AssetListResult,
  type WorkspaceAsset,
} from '../../lib/workspaceClient'

const CLIENT_META_CAP = 240 * 1024   // 服务端 256KB, 预检留余量 / server 256KB cap

export interface WorkspaceScoreMeta {
  musicir: unknown
  tempo_bpm: number
  provenance: Record<string, unknown>
}

export interface WorkspacePanelProps {
  title: string
  meta: WorkspaceScoreMeta | null
  onOpen: (meta: WorkspaceScoreMeta, assetTitle: string) => void
}

export function WorkspacePanel({ title, meta, onOpen }: WorkspacePanelProps) {
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [assets, setAssets] = useState<AssetListResult | null>(null)
  const [listError, setListError] = useState('')

  const refresh = useCallback(async () => {
    setListError('')
    const res = await listAssets(getConfiguredApiBase(), { kind: 'score', limit: 8 })
    if (res.ok) {
      setAssets(res.value)
    } else {
      setAssets(null)
      setListError(`${res.error.status} ${res.error.message}`)
    }
  }, [])

  useEffect(() => {
    void refresh()
  }, [refresh])

  async function save() {
    setError('')
    setStatus('')
    if (!meta) return
    const jsonSize = JSON.stringify(meta).length
    if (jsonSize > CLIENT_META_CAP) {
      setError(`meta ${jsonSize}B 超过 ${CLIENT_META_CAP}B 上限 — 请先精简乐谱(诚实拒绝, 不静默截断)`)
      return
    }
    const res = await createAsset(getConfiguredApiBase(), {
      kind: 'score',
      title,
      meta: meta as unknown as Record<string, unknown>,
      tags: ['score-studio'],
    })
    if (res.ok) {
      setStatus(`saved: ${res.value.id.slice(0, 12)}…`)
      void refresh()
    } else {
      setError(`${res.error.status} ${res.error.message}`)
    }
  }

  function openAsset(asset: WorkspaceAsset) {
    const m = asset.meta as unknown as WorkspaceScoreMeta
    if (!m || typeof m !== 'object' || !('musicir' in m)) {
      setError(`asset ${asset.id.slice(0, 12)} has no musicir meta`)
      return
    }
    setError('')
    onOpen(m, asset.title)
  }

  return (
    <div data-testid="ws-panel" className="studio-inset rounded-lg border border-outline-variant/30 p-4">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Icon name="cloud_upload" className="text-[16px]" />
          <h3 className="text-xs font-semibold uppercase tracking-wide">
            Workspace 琴谱资产
          </h3>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            data-testid="ws-save"
            className="btn-primary text-xs disabled:opacity-40"
            disabled={!meta}
            onClick={() => void save()}
          >
            {`保存当前乐谱`}
          </button>
          <button type="button" data-testid="ws-refresh" className="btn-secondary text-xs"
            onClick={() => void refresh()}>
            <Icon name="refresh" className="text-[15px]" />
          </button>
        </div>
      </div>
      {status && <p data-testid="ws-status" className="text-xs text-emerald-400">{status}</p>}
      {error && <p data-testid="ws-error" className="text-xs text-error">{error}</p>}
      {listError && (
        <p className="text-xs text-amber-glow">
          资产列表不可用(后端 {listError}) — 保存同样需要 Workspace 后端
        </p>
      )}
      <div className="mt-2 space-y-1.5">
        {(assets?.items ?? []).map((a, i) => (
          <div key={a.id}
            className="flex items-center justify-between gap-2 rounded-md border border-outline-variant/40 px-2.5 py-1.5 text-xs">
            <span className="truncate text-on-surface">{a.title}</span>
            <button
              type="button"
              data-testid={`ws-open-${i + 1}`}
              className="btn-secondary shrink-0 py-0.5 text-xs"
              onClick={() => openAsset(a)}
            >
              {`重开`}
            </button>
          </div>
        ))}
        {assets !== null && assets.items.length === 0 && (
          <p className="text-xs text-silver-meta">Workspace 中暂无 score 资产。</p>
        )}
      </div>
    </div>
  )
}
