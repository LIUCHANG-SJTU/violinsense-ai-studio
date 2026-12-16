/**
 * InstrumentAudioEngine(V0.5-E Task 2, 路线 B MVP)。
 *
 * 音色来源: 服务器按需用 FluidSynth + GeneralUser-GS 渲染单音采样
 * (GET /api/v1/ensemble/instruments/{program}/{midi}.wav), 浏览器以
 * AudioBufferSourceNode + AudioContext.currentTime 排程播放。
 *
 * MVP 音色限制(如实标注):
 *  - 单力度层(velocity 映射到音量, 非采样分层)
 *  - 最近音采样移调(非每半音采样)
 *  - 小提琴为固定时长持续采样(无循环延展), 长音会截断
 *  - 无真实 SoundFont 循环包络; 复音上限 32
 *
 * 生命周期: 每个活跃声音以 (epoch, note_id) 唯一标识; cancelEpoch/
 * allNotesOff/dispose 全量释放; AudioContext 需用户手势解锁。
 */
export type EngineState = 'uninitialized' | 'ready' | 'disposed'

interface Voice {
  source: AudioBufferSourceNode
  gain: GainNode
  epoch: number
  chan: number
  key: number
}

const POLYPHONY_CAP = 32

export class InstrumentAudioEngine {
  private ctx: AudioContext | null = null
  private master: GainNode | null = null
  private chanGain = new Map<number, GainNode>()
  private chanMuted = new Map<number, boolean>()
  private buffers = new Map<string, AudioBuffer>()
  private voices = new Map<number, Voice>()       // voiceKey = epoch*1e6+seq
  private chanVolume = new Map<number, number>()
  private inflight = new Map<string, Promise<AudioBuffer>>()
  private seq = 0
  private evSeq = 0
  state: EngineState = 'uninitialized'
  lastError: string | null = null

  async initialize(): Promise<void> {
    if (this.ctx) {
      if (this.ctx.state === 'suspended') await this.ctx.resume()
      return
    }
    this.ctx = new AudioContext()
    this.master = this.ctx.createGain()
    this.master.gain.value = 0.8
    this.master.connect(this.ctx.destination)
    this.state = 'ready'
  }

  /** 用户手势解锁(浏览器自动播放策略)。 */
  async unlock(): Promise<void> {
    await this.initialize()
  }

  setChannelVolume(chan: number, volume: number): void {
    this.chanVolume.set(chan, volume)
    const g = this.chanGain.get(chan)
    if (g) g.gain.value = this.chanMuted.get(chan) ? 0 : volume
  }

  setChannelMuted(chan: number, muted: boolean): void {
    this.chanMuted.set(chan, muted)
    const g = this.chanGain.get(chan)
    if (g) g.gain.value = muted ? 0 : (this.chanVolume.get(chan) ?? 0.8)
  }

  private chanNode(chan: number): GainNode {
    let g = this.chanGain.get(chan)
    if (!g && this.ctx && this.master) {
      g = this.ctx.createGain()
      g.gain.value = this.chanMuted.get(chan) ? 0 : (this.chanVolume.get(chan) ?? 0.8)
      g.connect(this.master)
      this.chanGain.set(chan, g)
    }
    return g as GainNode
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

  /** 播放一个音符(采样最近音移调); 返回 voiceKey 用于 noteOff。 */
  async noteOn(epoch: number, noteId: number, chan: number, program: number,
              key: number, velocity: number, whenSec?: number): Promise<number> {
    await this.initialize()
    if (!this.ctx) throw new Error('engine not initialized')
    if (this.voices.size >= POLYPHONY_CAP) {
      const oldest = this.voices.keys().next().value as number | undefined
      if (oldest !== undefined) this.stopVoice(oldest, 0.05)
    }
    const base = Math.max(48, Math.min(84, key))
    const buf = await this.sample(program, base)
    const when = whenSec !== undefined
      ? Math.max(this.ctx.currentTime, whenSec)
      : this.ctx.currentTime
    const src = this.ctx.createBufferSource()
    src.buffer = buf
    src.playbackRate.value = Math.pow(2, (key - base) / 12)
    const g = this.ctx.createGain()
    g.gain.value = Math.max(0.05, Math.min(1, velocity / 100))
    src.connect(g).connect(this.chanNode(chan))
    const voiceKey = epoch * 1_000_000 + (this.seq += 1)
    src.start(when)
    this.voices.set(voiceKey, { source: src, gain: g, epoch, chan, key })
    src.onended = () => {
      this.voices.delete(voiceKey)
      g.disconnect()
    }
    void noteId
    this.evSeq += 1
    return voiceKey
  }

  private stopVoice(voiceKey: number, fadeSec: number): void {
    const v = this.voices.get(voiceKey)
    if (!v || !this.ctx) return
    const t = this.ctx.currentTime
    try {
      v.gain.gain.setValueAtTime(v.gain.gain.value, t)
      v.gain.gain.linearRampToValueAtTime(0.0001, t + fadeSec)
      v.source.stop(t + fadeSec + 0.01)
    } catch {
      v.source.stop()
    }
  }

  /** Note Off: 短释放包络(采样自然衰减之外的确定性截止)。 */
  noteOff(voiceKey: number): void {
    this.stopVoice(voiceKey, 0.12)
  }

  /** epoch 取消: 该 epoch 全部活跃声音快速淡出(旧事件不得发声)。 */
  cancelEpoch(epoch: number): void {
    for (const [vk, v] of [...this.voices]) {
      if (v.epoch === epoch) this.stopVoice(vk, 0.05)
    }
  }

  allNotesOff(): void {
    for (const vk of [...this.voices.keys()]) this.stopVoice(vk, 0.05)
  }

  dispose(): void {
    this.allNotesOff()
    void this.ctx?.close()
    this.ctx = null
    this.master = null
    this.buffers.clear()
    this.voices.clear()
    this.chanGain.clear()
    this.state = 'disposed'
  }

  get activeVoiceCount(): number {
    return this.voices.size
  }

  get eventCount(): number {
    return this.evSeq
  }
}
