/**
 * InstrumentAudioEngine V2(V0.5-E Round 2)。
 *
 * 修复(评审 P0.1/P0.2/P0.4):
 *  - 音符身份 = (epoch, note_id) — noteOn/noteOff 精确对应, 同音高复音
 *    独立释放(旧版 seq 与 note_id 错配)
 *  - generation 竞态防护: dispose/allNotesOff 递增 generation, 异步采样
 *    加载完成后二次校验(generation/epoch/cancel 标记/AudioContext 活性/
 *    复音上限), 失效则丢弃不发声
 *  - 精确排程: noteOn 接受 AudioContext 绝对时刻(由 when_sec 映射),
 *    不再"收到即发声"
 *  - Note Off 先于采样完成: 记录 pending cancel, 加载完成后直接不发声
 *
 * MVP 限制如实标注: 单力度层/最近音移调/小提琴固定时长采样(无循环)/
 * 复音上限 32。
 */
export type EngineState = 'uninitialized' | 'ready' | 'disposed'

interface Voice {
  source: AudioBufferSourceNode
  gain: GainNode
  epoch: number
  chan: number
  key: number
  noteId: number
}

const POLYPHONY_CAP = 32
const LATE_GRACE_SEC = 0.02

export class InstrumentAudioEngine {
  private ctx: AudioContext | null = null
  private master: GainNode | null = null
  private chanGain = new Map<number, GainNode>()
  private chanMuted = new Map<number, boolean>()
  private chanVolume = new Map<number, number>()
  private buffers = new Map<string, AudioBuffer>()
  private inflight = new Map<string, Promise<AudioBuffer>>()
  private voices = new Map<string, Voice>()
  private generation = 0                        // 全局生命周期代(停止/dispose 递增)
  private canceledKeys = new Set<string>()      // Note Off 先到的音符
  private deadEpochs = new Set<number>()        // cancelEpoch 登记的失效 epoch
  private lastErrorSeq = 0
  private seq = 0
  private evSeq = 0
  private chanVolumes = new Map<number, number>()
  private chanMutes = new Map<number, boolean>()
  state: EngineState = 'uninitialized'
  lastError: string | null = null

  /** 会话重置(新会话/重定位前调用): 旧代全部作废。 */
  newGeneration(): number {
    this.generation += 1
    return this.generation
  }

  async initialize(): Promise<void> {
    if (this.ctx) {
      if (this.ctx.state === 'suspended') await this.ctx.resume()
      return
    }
    this.ctx = new AudioContext()
    this.master = this.ctx.createGain()
    this.master.gain.value = 0.8
    this.master.connect(this.ctx.destination)
    this.generation += 1
    this.state = 'ready'
  }

  get currentGeneration(): number {
    return this.generation
  }

  get audioContextTime(): number {
    return this.ctx?.currentTime ?? 0
  }

  get audioContextState(): string {
    return this.ctx?.state ?? 'uninitialized'
  }

  setChannelVolume(chan: number, volume: number): void {
    this.chanVolumes.set(chan, volume)
    const g = this.chanGain.get(chan)
    if (g) g.gain.value = (this.chanMutes.get(chan) ? 0 : volume)
  }

  setChannelMuted(chan: number, muted: boolean): void {
    this.chanMutes.set(chan, muted)
    const g = this.chanGain.get(chan)
    if (g) g.gain.value = muted ? 0 : (this.chanVolumes.get(chan) ?? 0.8)
  }

  private chanNode(chan: number): GainNode {
    let g = this.chanGain.get(chan)
    if (!g && this.ctx && this.master) {
      g = this.ctx.createGain()
      g.gain.value = (this.chanMutes.get(chan) ? 0 : (this.chanVolumes.get(chan) ?? 0.8))
      g.connect(this.master)
      this.chanGain.set(chan, g)
    }
    return g as GainNode
  }

  private voiceKey(epoch: number, noteId: number): string {
    return `${epoch}:${noteId}`                 // 字符串组合消数字拼接碰撞
  }

  private async sample(program: number, midi: number): Promise<AudioBuffer> {
    if (!this.ctx) throw new Error('engine not initialized')
    const cacheKey = `${program}:${midi}`
    const hit = this.buffers.get(cacheKey)
    if (hit) return hit
    const inflight = this.inflight.get(cacheKey)
    if (inflight) return inflight
    const p = fetch(`/api/v1/ensemble/instruments/${program}/${midi}.wav`)
      .then((r) => {
        if (!r.ok) throw new Error(`sample fetch ${r.status}`)
        return r.arrayBuffer()
      })
      .then((ab) => {
        const buf = this.ctx!.decodeAudioData(ab)
        this.inflight.delete(cacheKey)
        return buf
      })
      .catch((e: unknown) => {
        this.inflight.delete(cacheKey)
        this.lastError = String(e)
        throw e
      })
    this.inflight.set(cacheKey, p)
    const buf = await p
    this.buffers.set(cacheKey, buf)
    return buf
  }

  /**
   * 采样预热(P0.4): 首跑按需渲染耗时数秒 — 演奏开始前批量预取。
   * A1.3: 返回 allSettled 统计(成功/失败计数) — 失败不再静默,
   * 由调用方决定降级/报错(全部失败→引擎错误; 部分失败→警示)。
   * A1.3: returns allSettled counters so callers can surface failures
   * instead of swallowing them.
   */
  async prefetch(items: Array<{ program: number; key: number }>)
    : Promise<{ total: number; fulfilled: number; rejected: number }> {
    const results = await Promise.allSettled(
      items.map((it) => this.sample(it.program, it.key)))
    let rejected = 0
    for (const r of results) if (r.status === 'rejected') rejected += 1
    return { total: results.length, fulfilled: results.length - rejected, rejected }
  }

  /**
   * 播放一个音符。voiceKey = (epoch, note_id) — 与 noteOff 精确对应。
   * whenCtxSec: AudioContext 绝对时刻(由服务端 when_sec 映射);
   * 缺省=立即。返回 voiceKey(异步加载后仍有效 — 内部二次校验)。
   */
  async noteOn(epoch: number, noteId: number, chan: number, program: number,
               key: number, velocity: number,
               whenCtxSec?: number): Promise<string> {
    const gen = this.generation
    const vkey = this.voiceKey(epoch, noteId)
    if (this.deadEpochs.has(epoch)) return ''         // 在途采样: 失效 epoch 拦截
    if (this.canceledKeys.has(vkey)) return ''        // Off 先于 On: 不发声
    if (this.voices.has(vkey)) return vkey            // 重复消息去重
    if (!this.ctx || this.state === 'disposed') return ''
    const base = Math.max(48, Math.min(84, key))
    const buf = await this.sample(program, base)
    // 异步完成后的二次有效性检查(P0.2): 代/取消/上下文活性/复音上限
    if (gen !== this.generation) return ''            // 加载后二次拦截
    if (this.deadEpochs.has(epoch)) return ''
    if (this.canceledKeys.has(vkey)) return ''
    if (this.voices.has(vkey)) return vkey
    if (!this.ctx || this.ctx.state !== 'running' || this.state !== 'ready') return ''
    if (this.voices.size >= POLYPHONY_CAP) {
      const oldest = this.voices.keys().next().value as string | undefined
      if (oldest !== undefined) this.stopVoice(oldest, 0.05)
    }
    const when = whenCtxSec !== undefined
      ? Math.max(this.ctx.currentTime + LATE_GRACE_SEC, whenCtxSec)
      : this.ctx.currentTime
    const src = this.ctx.createBufferSource()
    src.buffer = buf
    src.playbackRate.value = Math.pow(2, (key - base) / 12)
    const g = this.ctx.createGain()
    g.gain.value = Math.max(0.05, Math.min(1, velocity / 100))
    src.connect(g).connect(this.chanNode(chan))
    src.start(when)
    const voice: Voice = { source: src, gain: g, epoch, chan, key, noteId }
    this.voices.set(vkey, voice)
    this.evSeq += 1
    const thisSrc = src
    src.onended = () => {
      const cur = this.voices.get(vkey)
      if (cur && cur.source === thisSrc) {            // 身份校验: 旧回调不删新声音
        this.voices.delete(vkey)
        this.canceledKeys.delete(vkey)
      }
      g.disconnect()
    }
    void gen
    return vkey
  }

  /** Note Off(epoch+note_id 精确定位; 未发声则登记取消)。 */
  noteOff(epoch: number, noteId: number): void {
    const vkey = this.voiceKey(epoch, noteId)
    const v = this.voices.get(vkey)
    if (!v) {
      this.canceledKeys.add(vkey)      // Note Off 先于采样完成 → 到达后不发声
      return
    }
    this.stopVoice(vkey, 0.12)
  }

  private stopVoice(vkey: string, fadeSec: number): void {
    const v = this.voices.get(vkey)
    if (!v || !this.ctx) return
    const t = this.ctx.currentTime
    try {
      v.gain.gain.setValueAtTime(v.gain.gain.value, t)
      v.gain.gain.linearRampToValueAtTime(0.0001, t + fadeSec)
      v.source.stop(t + fadeSec + 0.01)
    } catch {
      v.source.stop()
    }
    this.voices.delete(vkey)
    this.canceledKeys.delete(vkey)
  }

  /** epoch 取消: 该 epoch 全部活跃声音淡出 + 拦截该 epoch 在途加载。 */
  cancelEpoch(epoch: number): void {
    this.deadEpochs.add(epoch)               // 登记失效 epoch — 在途采样被拦截
    for (const [vk, v] of [...this.voices]) {
      if (v.epoch === epoch) this.stopVoice(vk, 0.05)
    }
    if (this.canceledKeys.size > 500) this.canceledKeys.clear()   // 防无限增长
  }

  allNotesOff(): void {
    this.generation += 1               // 在途异步加载全部作废
    this.deadEpochs.add(this.currentEpoch)
    for (const vk of [...this.voices.keys()]) this.stopVoice(vk, 0.05)
    this.canceledKeys.clear()
  }

  currentEpoch = 0                     // 消费端在 observe 帧更新

  dispose(): void {
    this.generation += 1
    for (const vk of [...this.voices.keys()]) this.stopVoice(vk, 0.03)
    void this.ctx?.close()
    this.ctx = null
    this.master = null
    this.buffers.clear()
    this.voices.clear()
    this.chanGain.clear()
    this.canceledKeys.clear()
    this.deadEpochs.clear()
    this.state = 'disposed'
  }

  get activeVoiceCount(): number {
    return this.voices.size
  }

  get eventCount(): number {
    return this.evSeq
  }
}
