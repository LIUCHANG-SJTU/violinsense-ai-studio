/**
 * workspaceClient 纯函数单元测试(node:test, 零依赖)。
 * 先经 esbuild(vite 自带依赖)打包 src/lib/workspaceClient.ts 与
 * src/lib/workspaceLocalStore.ts → .test-tmp/*.js 再运行:
 *   npx esbuild src/lib/workspaceClient.ts src/lib/workspaceLocalStore.ts \
 *     --bundle --format=esm --outdir=.test-tmp --log-level=warning
 *   node --test tests/workspaceClient.unit.test.mjs
 * (不用 tsc --outDir: 其产物保留无扩展名的相对 import, node ESM 无法解析。
 *  本测试未接入 package.json test 命令 — 遵守本任务"只改自己的新文件"的范围
 *  约束, 由集成方决定是否并入, 与 tests/scoreEditor.unit.test.mjs 同一模式。)
 *
 * workspaceClient pure-function unit tests (node:test, zero deps). Bundle the
 * two lib modules with esbuild first (tsc emit keeps extensionless relative
 * imports node ESM cannot resolve). Not wired into the npm test script out of
 * the task's new-files-only scope discipline — same pattern as
 * tests/scoreEditor.unit.test.mjs; left for the integrator to adopt.
 *
 * 覆盖面 / Coverage: 错误提取与降级检测(503 database_unavailable /
 * database_unreachable)、分页与过滤参数组装与钳制、客户端预校验(标题/标签/
 * file_ref/meta 尺寸)、注入式 fetch 的异步调用契约、本地层 localStorage
 * 读写/过滤/容错。
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  assetDeepLinkPath,
  assetFileUrl,
  assetPayloadFromEnsembleSession,
  assetPayloadFromPerformanceEntry,
  buildAssetListQuery,
  classifyErrorDetail,
  createAsset,
  deleteAsset,
  estimateJsonBytes,
  listAssets,
  networkErrorInfo,
  normalizeTags,
  parseErrorDetail,
  summarizeScoreDoc,
  updateAsset,
  validateAssetPayload,
  WORKSPACE_ASSET_KINDS,
} from '../.test-tmp/workspaceClient.js'
import {
  deleteLocalAsset,
  filterLocalAssets,
  loadLocalAssets,
  localVersionChain,
  newLocalAssetId,
  saveLocalAssets,
  upsertLocalAsset,
} from '../.test-tmp/workspaceLocalStore.js'

// ---------------------------------------------------------------------------
// helpers
// ---------------------------------------------------------------------------
/** 内存版 fetch: 记录请求并按脚本应答 / in-memory fetch double with recorder. */
function makeFetch(responder) {
  const calls = []
  const impl = async (input, init) => {
    calls.push({ input, init })
    return responder(input, init, calls)
  }
  impl.calls = calls
  return impl
}

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function makeStorage() {
  const map = new Map()
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  }
}

const SERVER_503_UNAVAILABLE = {
  detail: {
    reason: 'database_unavailable',
    message: 'Workspace persistence requires PostgreSQL.',
    hint: 'set DATABASE_URL=postgresql://... to enable /api/v1/workspace',
  },
}

const SERVER_503_UNREACHABLE = {
  detail: {
    reason: 'database_unreachable',
    message: 'DATABASE_URL is configured but PostgreSQL did not answer.',
    error: 'OperationalError',
  },
}

// ---------------------------------------------------------------------------
// 1. 分页与过滤参数 / query building
// ---------------------------------------------------------------------------
test('buildAssetListQuery emits pagination + filters and clamps bounds', () => {
  // 默认分页 / default pagination
  assert.equal(buildAssetListQuery({}), '?limit=50&offset=0')
  // 全参数按服务端 Query 顺序 / full param set in server Query order
  assert.equal(
    buildAssetListQuery({ owner: 'local', kind: 'recording', tag: 'scale', includeDeleted: true, limit: 25, offset: 50 }),
    '?owner=local&kind=recording&tag=scale&include_deleted=true&limit=25&offset=50',
  )
  // R5 互通参数: q 统一搜索 + source_module / project_id 精确过滤
  // R5 interop params: unified q + exact source_module / project_id filters
  assert.equal(
    buildAssetListQuery({ q: 'sonata', sourceModule: 'score_studio', projectId: 'proj-42' }),
    '?q=sonata&source_module=score_studio&project_id=proj-42&limit=50&offset=0',
  )
  // 空参数省略 / empty params omitted
  assert.equal(
    buildAssetListQuery({ kind: '   ', tag: '', owner: undefined, q: '   ', sourceModule: '', projectId: ' ', limit: 10, offset: 0 }),
    '?limit=10&offset=0',
  )
  // 钳制镜像服务端 ge/le: limit ∈ [1,200], offset ≥ 0
  // clamping mirrors the server's ge/le bounds
  assert.equal(buildAssetListQuery({ limit: 500 }), '?limit=200&offset=0')
  assert.equal(buildAssetListQuery({ limit: 0 }), '?limit=1&offset=0')
  assert.equal(buildAssetListQuery({ limit: 12, offset: -40 }), '?limit=12&offset=0')
  // kind/tag 里的保留字符被正确编码(URLSearchParams 为 form-urlencoded 口径, 空格 → '+')
  // reserved chars encoded (URLSearchParams is form-urlencoded, space → '+')
  assert.equal(
    buildAssetListQuery({ tag: 'a b&c=d' }),
    '?tag=a+b%26c%3Dd&limit=50&offset=0',
  )
})

// ---------------------------------------------------------------------------
// 2. 降级检测与错误提取 / degradation detection + error extraction
// ---------------------------------------------------------------------------
test('503 database_unavailable is detected as honest degradation', () => {
  const info = parseErrorDetail(503, JSON.stringify(SERVER_503_UNAVAILABLE))
  assert.equal(info.degraded, true)
  assert.equal(info.degradedReason, 'database_unavailable')
  assert.equal(info.status, 503)
  assert.ok(info.message.includes('Workspace persistence requires PostgreSQL'))
})

test('503 database_unreachable keeps the exception class name and never a DSN', () => {
  const info = classifyErrorDetail(503, SERVER_503_UNREACHABLE.detail)
  assert.equal(info.degraded, true)
  assert.equal(info.degradedReason, 'database_unreachable')
  assert.ok(info.message.includes('OperationalError'))
  // DSN 字样绝不出现 / a DSN never appears in the extracted message
  assert.ok(!info.message.includes('postgresql://'))
})

test('non-database 503 objects are NOT flagged as degraded', () => {
  const info = classifyErrorDetail(503, { reason: 'warming_up', message: 'models loading' })
  assert.equal(info.degraded, false)
  assert.equal(info.degradedReason, undefined)
  assert.equal(info.message, 'models loading')
})

test('string detail (404-style) is extracted verbatim', () => {
  const info = parseErrorDetail(404, JSON.stringify({ detail: "asset 'abc' not found" }))
  assert.equal(info.degraded, false)
  assert.equal(info.message, "asset 'abc' not found")
})

test('422 validation arrays are joined into one message', () => {
  const detail = [
    { loc: ['body', 'kind'], msg: 'Input should be a valid string', type: 'string_type' },
    { loc: ['body', 'tags'], msg: 'Tag too long', type: 'value_error' },
  ]
  const info = classifyErrorDetail(422, detail)
  assert.equal(info.degraded, false)
  assert.equal(info.message, 'Input should be a valid string; Tag too long')
})

test('non-JSON error bodies degrade to a truncated copy without guessing', () => {
  const info = parseErrorDetail(502, '<html>Bad Gateway</html>')
  assert.equal(info.degraded, false)
  assert.equal(info.message, '<html>Bad Gateway</html>')
})

test('missing body falls back to the HTTP status line', () => {
  assert.equal(parseErrorDetail(500, null).message, 'HTTP 500')
})

test('network-level failure (no answer) is distinct from 503 degradation', () => {
  const info = networkErrorInfo()
  assert.equal(info.status, 0)
  assert.equal(info.degraded, false)
  assert.ok(info.message.length > 0)
})

// ---------------------------------------------------------------------------
// 3. 异步调用契约 / async call contract with injected fetch
// ---------------------------------------------------------------------------
test('listAssets hits /api/v1/workspace/assets with the built query', async () => {
  const f = makeFetch(() => jsonResponse(200, { items: [], total: 0, limit: 12, offset: 0 }))
  const res = await listAssets('http://localhost:8000/', { kind: 'score', tag: 'sonata', limit: 12, offset: 24 }, f)
  assert.equal(res.ok, true)
  assert.equal(f.calls[0].input, 'http://localhost:8000/api/v1/workspace/assets?kind=score&tag=sonata&limit=12&offset=24')
  assert.equal(res.value.total, 0)
})

test('listAssets maps a 503 database_unavailable answer to a degraded error', async () => {
  const f = makeFetch(() => jsonResponse(503, SERVER_503_UNAVAILABLE))
  const res = await listAssets('http://localhost:8000', {}, f)
  assert.equal(res.ok, false)
  assert.equal(res.error.degraded, true)
  assert.equal(res.error.degradedReason, 'database_unavailable')
})

test('listAssets treats a thrown fetch as a network error (status 0)', async () => {
  const f = makeFetch(async () => {
    throw new TypeError('fetch failed')
  })
  const res = await listAssets('http://localhost:8000', {}, f)
  assert.equal(res.ok, false)
  assert.equal(res.error.status, 0)
  assert.equal(res.error.degraded, false)
})

test('createAsset posts the normalized payload with owner default "local"', async () => {
  const f = makeFetch((input, init) => {
    assert.equal(init.method, 'POST')
    assert.equal(input, 'http://b:1/api/v1/workspace/assets')
    return jsonResponse(201, { id: 'a1', owner: 'local', kind: 'score', title: 'Sonata', meta: {}, file_ref: null, deleted_at: null, created_at: null, updated_at: null, tags: [] })
  })
  const res = await createAsset(
    'http://b:1',
    { kind: 'score', title: '  Sonata  ', tags: [' baroque ', 'baroque', ''], meta: { bpm: 96 } },
    f,
  )
  assert.equal(res.ok, true)
  const body = JSON.parse(f.calls[0].init.body)
  assert.equal(body.owner, 'local')
  assert.equal(body.title, 'Sonata')
  assert.deepEqual(body.tags, ['baroque'])
  assert.equal(body.file_ref, null)
})

test('createAsset pre-validates locally and never calls fetch on invalid input', async () => {
  const f = makeFetch(() => {
    throw new Error('fetch must not be called for invalid payloads')
  })
  for (const payload of [
    { kind: 'score', title: '   ' }, // 空标题 / empty title
    { kind: 'symphony', title: 'x' }, // 非法 kind / bad kind
    { kind: 'score', title: 'x', tags: Array.from({ length: 33 }, (_, i) => `t${i}`) }, // 标签超量
    { kind: 'score', title: 'x', file_ref: '/etc/passwd' }, // 绝对路径
    { kind: 'score', title: 'x', file_ref: 'uploads/../../secrets' }, // 穿越
  ]) {
    const res = await createAsset('http://b', payload, f)
    assert.equal(res.ok, false, `expected rejection for ${JSON.stringify(payload).slice(0, 40)}`)
    assert.equal(res.error.status, 400)
    assert.equal(res.error.degraded, false)
  }
  assert.equal(f.calls.length, 0)
})

test('createAsset rejects oversized meta before the request (server cap mirror)', async () => {
  const f = makeFetch(() => jsonResponse(201, {}))
  const bigMeta = { blob: 'x'.repeat(300 * 1024) }
  const res = await createAsset('http://b', { kind: 'score', title: 'x', meta: bigMeta }, f)
  assert.equal(res.ok, false)
  // 上限 = 256 * 1024 = 262144 字节 / cap is 256 * 1024 = 262144 bytes
  assert.ok(res.error.message.includes('262144'))
  assert.equal(f.calls.length, 0)
})

test('updateAsset sends PATCH and deleteAsset reports soft/hard mode', async () => {
  const f = makeFetch((input, init) => {
    if (init.method === 'PATCH') return jsonResponse(200, { id: 'a1', title: 'Renamed' })
    return jsonResponse(200, { id: 'a1', deleted: true, mode: 'soft', reason: 'still referenced' })
  })
  const upd = await updateAsset('http://b', 'a1', { title: 'Renamed', tags: ['x'] }, f)
  assert.equal(upd.ok, true)
  assert.equal(upd.value.title, 'Renamed')
  const del = await deleteAsset('http://b', 'a1', f)
  assert.equal(del.ok, true)
  assert.equal(del.value.mode, 'soft')
  assert.equal(f.calls[1].input, 'http://b/api/v1/workspace/assets/a1')
})

test('assetFileUrl targets the controlled file endpoint', () => {
  assert.equal(assetFileUrl('http://b', 'a1'), 'http://b/api/v1/workspace/assets/a1/file')
})

// ---------------------------------------------------------------------------
// 4. 工具函数 / utilities
// ---------------------------------------------------------------------------
test('normalizeTags trims, drops empties, dedupes and caps at 32', () => {
  assert.deepEqual(normalizeTags(' a , b ,a,  ,b;中 '), ['a', 'b', '中'])
  const many = Array.from({ length: 40 }, (_, i) => `t${i}`)
  assert.equal(normalizeTags(many).length, 32)
  const long = 'x'.repeat(70)
  assert.equal(normalizeTags([long])[0].length, 64)
})

test('estimateJsonBytes matches TextEncoder UTF-8 size', () => {
  const value = { a: '乐谱', b: 123 }
  assert.equal(estimateJsonBytes(value), new TextEncoder().encode(JSON.stringify(value)).length)
  // 中文每字 3 字节 / CJK chars cost 3 UTF-8 bytes each
  assert.ok(estimateJsonBytes('乐') >= 5)
})

test('validateAssetPayload mirrors the server 400 rules field by field', () => {
  assert.deepEqual(validateAssetPayload({ kind: 'score', title: 'ok' }), [])
  const issues = validateAssetPayload({ kind: 'score', title: 'x'.repeat(301) })
  assert.ok(issues.some((i) => i.field === 'title'))
  const ref = validateAssetPayload({ kind: 'score', title: 'x', file_ref: 'C:\\data\\a.wav' })
  assert.ok(ref.some((i) => i.field === 'file_ref'))
})

test('summarizeScoreDoc reports counts only when the structure really has them', () => {
  const s = summarizeScoreDoc(JSON.stringify({ events: [{}, {}], bpm: 96, key: 'A minor', source: 'x' }))
  assert.equal(s.eventCount, 2)
  assert.equal(s.noteCount, null)
  assert.equal(s.bpm, 96)
  assert.equal(s.key, 'A minor')
  assert.ok(s.topLevelKeys.includes('events'))
  const bad = summarizeScoreDoc('not json')
  assert.equal(bad.eventCount, null)
  assert.deepEqual(bad.topLevelKeys, [])
  assert.ok(bad.byteSize > 0)
})

test('reserved builders produce practice-kind payloads for Ensemble/Performance', () => {
  const ens = assetPayloadFromEnsembleSession({
    title: 'Rehearsal', mode: 'auto_follow', stepsCount: 42, cursor: 7,
    metronomeOn: true, accompanimentVol: 0.55, scoreAssetId: 'a9',
  })
  assert.equal(ens.kind, 'practice')
  assert.equal(ens.tags.includes('ensemble'), true)
  assert.equal(ens.meta.source, 'ensemble_session')
  assert.equal(ens.meta.steps_count, 42)
  assert.equal(ens.meta.score_asset_id, 'a9')
  const perf = assetPayloadFromPerformanceEntry({
    title: '',
    entry: {
      id: 'e1', timestamp: '2026-12-16T00:00:00Z', pieceTitle: 'Kreutzer 2',
      notesAnalyzed: 120, meanAbsCenterCents: 12.3, meanRmsCents: 8.1,
      vibratoNotes: 5, glideNotes: 2, source: 'expression_api',
    },
  })
  assert.equal(perf.kind, 'practice')
  assert.equal(perf.title, 'Kreutzer 2')
  assert.equal(perf.meta.source, 'performance_practice')
  assert.equal(perf.meta.provenance, 'expression_api')
})

test('WORKSPACE_ASSET_KINDS matches the migration 0003→0005 CHECK constraint', () => {
  // R5: kind 扩到七类 — 新增 accompaniment(伴奏记录)/motion(动作分析)。
  // R5: seven kinds — accompaniment and motion join the original five.
  assert.deepEqual(
    [...WORKSPACE_ASSET_KINDS],
    ['score', 'recording', 'generation', 'analysis', 'practice', 'accompaniment', 'motion'],
  )
})

// ---------------------------------------------------------------------------
// 2b. R5 资产互通(纯函数) / R5 asset interop (pure functions)
// ---------------------------------------------------------------------------
test('assetDeepLinkPath maps each kind to its editor route with ?asset=', () => {
  const id = 'abc-123'
  assert.equal(assetDeepLinkPath('score', id), `/scores?asset=${id}`)
  assert.equal(assetDeepLinkPath('recording', id), `/practice?asset=${id}`)
  assert.equal(assetDeepLinkPath('analysis', id), `/performance?asset=${id}`)
  assert.equal(assetDeepLinkPath('practice', id), `/exam?asset=${id}`)
  assert.equal(assetDeepLinkPath('generation', id), `/studio-music?asset=${id}`)
  assert.equal(assetDeepLinkPath('accompaniment', id), `/ensemble?asset=${id}`)
  assert.equal(assetDeepLinkPath('motion', id), `/motion?asset=${id}`)
  // id 经过 encodeURIComponent / the id is URL-encoded
  assert.equal(assetDeepLinkPath('score', 'a/b?c'), '/scores?asset=a%2Fb%3Fc')
})

test('validateAssetPayload mirrors the R5 interop rules (source/project/parent)', () => {
  // 合法组合零告警 / a valid interop combination is clean
  assert.deepEqual(
    validateAssetPayload({
      kind: 'score', title: 'ok',
      source_module: 'score_studio', project_id: 'proj-1',
      parent_asset_id: '123e4567-e89b-12d3-a456-426614174000',
    }),
    [],
  )
  // source_module / project_id 超长 / overlong slug / project
  assert.ok(
    validateAssetPayload({ kind: 'score', title: 'x', source_module: 'm'.repeat(65) })
      .some((i) => i.field === 'source_module'),
  )
  assert.ok(
    validateAssetPayload({ kind: 'score', title: 'x', project_id: 'p'.repeat(129) })
      .some((i) => i.field === 'project_id'),
  )
  // 父指针非 UUID / parent pointer must be a UUID
  const bad = validateAssetPayload({ kind: 'score', title: 'x', parent_asset_id: 'not-a-uuid' })
  assert.ok(bad.some((i) => i.field === 'parent_asset_id' && i.message.includes('invalid parent_asset id')))
  // 空父指针不告警 / an absent parent pointer stays silent
  assert.ok(!validateAssetPayload({ kind: 'score', title: 'x' }).some((i) => i.field === 'parent_asset_id'))
})

test('createAsset sends normalized source_module and passes parent/project through', async () => {
  const f = makeFetch(() =>
    jsonResponse(201, {
      id: 'a1', owner: 'local', kind: 'score', title: 'v2', meta: {}, file_ref: null,
      deleted_at: null, created_at: null, updated_at: null,
      source_module: 'score_studio', parent_asset_id: null, project_id: null, tags: [],
    }),
  )
  const res = await createAsset(
    'http://b',
    {
      kind: 'score', title: 'v2',
      source_module: '  Score_Studio ',
      parent_asset_id: '123e4567-e89b-12d3-a456-426614174000',
      project_id: ' proj-1 ',
    },
    f,
  )
  assert.equal(res.ok, true)
  const body = JSON.parse(f.calls[0].init.body)
  assert.equal(body.source_module, 'score_studio', 'slug stripped + lowercased')
  assert.equal(body.parent_asset_id, '123e4567-e89b-12d3-a456-426614174000')
  assert.equal(body.project_id, 'proj-1')
})

test('createAsset omits parent/project fields the caller did not provide', async () => {
  const f = makeFetch(() => jsonResponse(201, { id: 'a1' }))
  await createAsset('http://b', { kind: 'score', title: 'plain' }, f)
  const body = JSON.parse(f.calls[0].init.body)
  // 未提供 ≠ 显式 null: 不发键, 服务端保持其默认/未归属语义。
  // "absent" ≠ "explicit null": keys omitted, server keeps its defaults.
  assert.equal('parent_asset_id' in body, false)
  assert.equal('project_id' in body, false)
  assert.equal(body.source_module, 'workspace', 'default source_module always sent')
})

test('updateAsset forwards the R5 patch fields verbatim (snake_case body)', async () => {
  const f = makeFetch((input, init) => {
    const body = JSON.parse(init.body)
    assert.equal(body.parent_asset_id, null, 'explicit null clears the pointer')
    assert.equal(body.project_id, 'proj-9')
    return jsonResponse(200, { id: 'a1' })
  })
  const res = await updateAsset('http://b', 'a1', { parent_asset_id: null, project_id: 'proj-9' }, f)
  assert.equal(res.ok, true)
})

// ---------------------------------------------------------------------------
// 5. 本地持久层 / local persistence tier
// ---------------------------------------------------------------------------
test('loadLocalAssets starts empty on missing, corrupt or non-array state', () => {
  const empty = makeStorage()
  assert.deepEqual(loadLocalAssets(empty), [])
  const corrupt = makeStorage()
  corrupt.setItem('violinsense_workspace_local_v1', '{not json')
  assert.deepEqual(loadLocalAssets(corrupt), [])
  const nonArray = makeStorage()
  nonArray.setItem('violinsense_workspace_local_v1', '{"id":"x"}')
  assert.deepEqual(loadLocalAssets(nonArray), [])
  assert.deepEqual(loadLocalAssets(null), [])
})

test('loadLocalAssets keeps valid records when one sibling is corrupt', () => {
  const s = makeStorage()
  const good = { id: 'a', owner: 'local', kind: 'score', title: 'ok', meta: {}, file_ref: null, deleted_at: null, created_at: null, updated_at: null, tags: [] }
  s.setItem('violinsense_workspace_local_v1', JSON.stringify([good, { id: 42 }]))
  const assets = loadLocalAssets(s)
  assert.equal(assets.length, 1)
  assert.equal(assets[0].id, 'a')
})

test('upsertLocalAsset inserts at head and updates in place', () => {
  const s = makeStorage()
  const now = new Date().toISOString()
  const mk = (id, title) => ({ id, owner: 'local', kind: 'score', title, meta: {}, file_ref: null, deleted_at: null, created_at: now, updated_at: now, tags: [] })
  assert.equal(upsertLocalAsset(mk('a', 'first'), s), true)
  assert.equal(upsertLocalAsset(mk('b', 'second'), s), true)
  let assets = loadLocalAssets(s)
  assert.deepEqual(assets.map((a) => a.id), ['b', 'a']) // 新资产置顶 / newest first
  assert.equal(upsertLocalAsset(mk('a', 'renamed'), s), true)
  assets = loadLocalAssets(s)
  assert.equal(assets.length, 2)
  const a = assets.find((x) => x.id === 'a')
  assert.equal(a.title, 'renamed')
})

test('deleteLocalAsset reports whether the record existed', () => {
  const s = makeStorage()
  const now = new Date().toISOString()
  const asset = { id: 'a', owner: 'local', kind: 'score', title: 'x', meta: {}, file_ref: null, deleted_at: null, created_at: now, updated_at: now, tags: [] }
  upsertLocalAsset(asset, s)
  assert.equal(deleteLocalAsset('a', s), true)
  assert.equal(deleteLocalAsset('a', s), false) // 幂等缺失 / idempotent miss
})

test('saveLocalAssets reports quota/write failures honestly', () => {
  const failing = {
    getItem: () => null,
    setItem: () => {
      throw new Error('QuotaExceededError')
    },
    removeItem: () => {},
  }
  assert.equal(saveLocalAssets([], failing), false)
})

test('filterLocalAssets filters by kind, tag substring (case-insensitive) and title', () => {
  const now = '2026-12-16T10:00:00.000Z'
  const later = '2026-12-16T11:00:00.000Z'
  const mk = (id, kind, title, tags, created) => ({ id, owner: 'local', kind, title, meta: {}, file_ref: null, deleted_at: null, created_at: created, updated_at: created, tags })
  const assets = [
    mk('a', 'recording', 'Take One', ['scale', 'A4'], now),
    mk('b', 'score', 'Sonata KV', ['sonata'], later),
    mk('c', 'recording', 'Scales Warmup', ['warmup'], now),
  ]
  // 同 created_at 并列时按 id DESC 决序(镜像服务端 created_at DESC, id DESC)
  // equal created_at ties break by id DESC (mirrors server created_at DESC, id DESC)
  assert.deepEqual(filterLocalAssets(assets, { kind: 'recording' }).map((x) => x.id), ['c', 'a'])
  assert.deepEqual(filterLocalAssets(assets, { tag: 'SON' }).map((x) => x.id), ['b'])
  assert.deepEqual(filterLocalAssets(assets, { query: 'warmup' }).map((x) => x.id), ['c'])
  // 排序镜像服务端 created_at DESC, id DESC / mirrors server created_at DESC, id DESC
  assert.deepEqual(filterLocalAssets(assets, {}).map((x) => x.id), ['b', 'c', 'a'])
})

test('filterLocalAssets matches source_module / project_id exactly and tolerates pre-R5 records', () => {
  const now = '2026-12-16T10:00:00.000Z'
  const mk = (id, kind, title, created, extra = {}) => ({
    id, owner: 'local', kind, title, meta: {}, file_ref: null, deleted_at: null,
    created_at: created, updated_at: created, tags: [], ...extra,
  })
  const assets = [
    mk('a', 'score', 'Studio score', now, { source_module: 'score_studio', project_id: 'proj-1' }),
    mk('b', 'motion', 'Motion capture', now, { source_module: 'motion' }),
    // R5 之前的本地记录: 没有互通字段 / a pre-R5 record: no interop fields
    mk('c', 'score', 'Legacy record', now),
  ]
  assert.deepEqual(filterLocalAssets(assets, { sourceModule: 'score_studio' }).map((x) => x.id), ['a'])
  assert.deepEqual(filterLocalAssets(assets, { sourceModule: 'motion' }).map((x) => x.id), ['b'])
  // 精确匹配: 前缀/大小写不放大 / exact match: no prefix or case widening
  assert.deepEqual(filterLocalAssets(assets, { sourceModule: 'score' }).map((x) => x.id), [])
  assert.deepEqual(filterLocalAssets(assets, { sourceModule: 'SCORE_STUDIO' }).map((x) => x.id), [])
  assert.deepEqual(filterLocalAssets(assets, { projectId: 'proj-1' }).map((x) => x.id), ['a'])
  // 旧记录缺字段 → 不匹配精确过滤(如实, 不猜默认值)。
  // Pre-R5 records lack the field → never match exact filters (honest).
  assert.deepEqual(filterLocalAssets(assets, { projectId: 'proj-1', sourceModule: 'workspace' }).map((x) => x.id), [])
  // 空过滤条件 = 不过滤 / empty filter axes do not constrain
  assert.deepEqual(filterLocalAssets(assets, { sourceModule: ' ', projectId: '' }).length, 3)
})

test('localVersionChain walks the whole chain from any member (server-shape mirror)', () => {
  const t = (s) => `2026-12-16T10:0${s}:00.000Z`
  const mk = (id, title, parent, created) => ({
    id, owner: 'local', kind: 'score', title, meta: {}, file_ref: null, deleted_at: null,
    created_at: created, updated_at: created, tags: [], source_module: 'workspace',
    parent_asset_id: parent, project_id: null,
  })
  const v1 = mk('v1', 'Kreutzer v1', null, t('0'))
  const v2 = mk('v2', 'Kreutzer v2', 'v1', t('1'))
  const v3 = mk('v3', 'Kreutzer v3', 'v2', t('2'))
  const assets = [v3, v2, v1] // 存储顺序为倒序, 与真实 localStorage 一致
  const fromLeaf = localVersionChain(assets, 'v3')
  assert.equal(fromLeaf.count, 3)
  assert.equal(fromLeaf.root_id, 'v1')
  assert.equal(fromLeaf.latest_id, 'v3')
  assert.deepEqual(fromLeaf.items.map((i) => i.id), ['v1', 'v2', 'v3'], 'root → leaf order')
  assert.deepEqual(fromLeaf.items.map((i) => i.chain_depth), [0, 1, 2])
  // 从中间成员出发仍是整条链 / starting from a middle member still yields the full chain
  const fromMid = localVersionChain(assets, 'v2')
  assert.equal(fromMid.count, 3)
  assert.deepEqual(fromMid.items.map((i) => i.id), ['v1', 'v2', 'v3'])

  // 分支链: 两子同父, breadth-first 同层相邻, 同层按 created_at, id 排序。
  // Branching chain: two children of one parent, breadth-first with
  // same-level (created_at, id) ordering.
  const b1 = mk('b1', 'branch A', 'v2', t('4'))
  const b2 = mk('b2', 'branch B', 'v2', t('3'))
  const branched = localVersionChain([v3, v2, v1, b1, b2], 'b1')
  // 深度 2 同层有三个成员(v3/b1/b2), 按 created_at 升序: v3(t2), b2(t3), b1(t4)。
  // Depth 2 holds three members (v3/b1/b2), sorted by created_at ascending.
  assert.equal(branched.count, 5)
  assert.deepEqual(branched.items.map((i) => i.chain_depth), [0, 1, 2, 2, 2])
  assert.deepEqual(branched.items.map((i) => i.id), ['v1', 'v2', 'v3', 'b2', 'b1'], 'same level sorted by created_at')
  assert.equal(branched.root_id, 'v1')
  assert.equal(branched.latest_id, 'b1')

  // 环防御: 脏数据 v1.parent = v2 时不得死循环/重复(深度上限兜底)。
  // Cycle guard: corrupted v1.parent = v2 must not loop forever or duplicate.
  const corrupt = [
    { ...v1, parent_asset_id: 'v2' },
    { ...v2, parent_asset_id: 'v1' },
  ]
  const guarded = localVersionChain(corrupt, 'v1')
  const ids = guarded.items.map((i) => i.id)
  assert.equal(new Set(ids).size, ids.length, 'no duplicated members under cyclic data')
  assert.ok(ids.length > 0 && ids.length <= 2, 'the walk terminates')

  // 缺失 id → 空链(如实) / a missing id yields an honest empty chain
  assert.deepEqual(localVersionChain(assets, 'missing'), { root_id: null, latest_id: null, count: 0, items: [] })
})

test('newLocalAssetId is unique and uuid-shaped when crypto is available', () => {
  const a = newLocalAssetId()
  const b = newLocalAssetId()
  assert.notEqual(a, b)
  assert.ok(a.length > 8)
})
