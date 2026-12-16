/**
 * Web MIDI 输入桥(V0.5-E A2)。
 *
 * 职责 / Responsibilities:
 *  - 通过 navigator.requestMIDIAccess 枚举 MIDI 输入设备, 供选择器 UI 使用
 *    Enumerate MIDI inputs via navigator.requestMIDIAccess for the selector UI.
 *  - 解析 Note On/Off → 单音契约状态机: 同 pitch 必须 Off 后再 On 才算
 *    "重复触发"(产生新 observe); 持续期间重复 Note On 视为延音, 忽略。
 *    velocity 0 的 Note On 按 Note Off 处理(MIDI 规范)。
 *    Parse Note On/Off with a held-note state machine: a pitch must be
 *    released before a repeat counts as a NEW attack (new observe);
 *    duplicate Note On while held = sustain and is ignored.
 *  - 监听 statechange → 设备断开/重连状态上报(disconnect/reconnect)。
 *
 * 设计约束 / Design constraints:
 *  - 不引入 @types/webmidi 依赖: TS lib(ES2020+DOM) 无 Web MIDI 类型,
 *    用最小结构类型对接, 保证 `npm run build`(tsc --noEmit)可编译。
 *    No new dependency: minimal structural types only.
 *  - 纯 TS 无 React 依赖: 回调驱动, UI 状态映射由面板负责。
 *  - 不支持/拒绝/无设备均为显式状态(面板显示"MIDI 不可用"),
 *    不阻塞确定性回放(独立路径)。
 *    Unavailable states are explicit and never block deterministic replay.
 */

/** MIDI 链路状态机(面板据此渲染状态文本) */
export type MidiLinkStatus =
  | 'idle'          // 未启用(尚未 requestMIDIAccess)
  | 'requesting'    // 权限请求进行中
  | 'unsupported'   // 浏览器无 Web MIDI API
  | 'denied'        // 用户/系统拒绝端口访问
  | 'no-devices'    // 已授权但无输入设备
  | 'off'           // 已授权, 用户手动关闭监听(选择器 = 空)
  | 'ready'         // 已绑定输入, 可收音符
  | 'device-lost'   // 已选设备断开(保留选择, 同 id 重连自动恢复)

export interface MidiInputInfo {
  id: string
  name: string
  manufacturer: string
  state: 'connected' | 'disconnected'
}

export interface MidiNoteEvent {
  midi: number      // 0..127
  velocity: number  // Note On 力度 1..127(Note Off 恒 0)
  on: boolean       // true=新触发(Note On), false=Note Off
}

// ---- 最小结构类型(替代 @types/webmidi; 字段名与 Web MIDI 规范一致) ----
interface MidiMessageEventLike {
  data: Uint8Array | null
}
interface MidiInputLike {
  id: string
  name?: string
  manufacturer?: string
  state?: string
  onmidimessage: ((e: MidiMessageEventLike) => void) | null
}
interface MidiAccessLike {
  inputs: Map<string, MidiInputLike>
  onstatechange: (() => void) | null
}

export class WebMidiInput {
  private access: MidiAccessLike | null = null
  private active: MidiInputLike | null = null
  private selectedId = ''        // '' = 未选择
  private manualOff = false      // 用户显式关闭(区分"从未选择")
  /** noteon 状态机: 已按下未释放的 pitch 集合(单音契约核心) */
  private held = new Set<number>()
  status: MidiLinkStatus = 'idle'

  onStatus: ((s: MidiLinkStatus) => void) | null = null
  onInputs: ((list: MidiInputInfo[]) => void) | null = null
  onNote: ((e: MidiNoteEvent) => void) | null = null

  /** 当前选择(面板受控 select 的 value 来源) */
  get selection(): string {
    return this.selectedId
  }

  /** 请求 MIDI 访问权限并完成首次设备枚举。幂等: 已授权直接刷新。 */
  async request(): Promise<MidiLinkStatus> {
    const nav = navigator as unknown as {
      requestMIDIAccess?: (o?: { sysex?: boolean }) => Promise<MidiAccessLike>
    }
    if (typeof nav.requestMIDIAccess !== 'function') {
      return this.setStatus('unsupported')
    }
    if (this.access) return this.refresh()       // 已授权: 只重扫设备
    this.setStatus('requesting')
    try {
      // sysex=false: 不申请系统独占消息权限(最小授权)
      this.access = await nav.requestMIDIAccess({ sysex: false })
    } catch {
      return this.setStatus('denied')
    }
    this.access.onstatechange = () => {
      // 断开/重连/新设备统一走 refresh(幂等重绑)
      this.refresh()
    }
    return this.refresh()
  }

  /**
   * 选择输入设备; '' = 手动关闭监听。断开的设备也可选
   * (状态 device-lost, 同 id 重连时 refresh 自动恢复绑定)。
   */
  select(id: string): void {
    this.selectedId = id
    this.manualOff = id === ''
    if (id === '') {
      this.unbind()
      this.setStatus(this.listInputs().some((d) => d.state === 'connected')
        ? 'off' : 'no-devices')
      return
    }
    const dev = this.listInputs().find((d) => d.id === id)
    if (dev && dev.state === 'connected') {
      this.bind(id)
      this.setStatus('ready')
    } else {
      this.unbind()
      this.setStatus('device-lost')
    }
  }

  /** 会话边界调用: 清 held 状态机, 防跨会话残留吞掉首个触发 */
  resetHeld(): void {
    this.held.clear()
  }

  /** 释放回调与输入绑定(组件卸载) */
  dispose(): void {
    this.unbind()
    if (this.access) this.access.onstatechange = null
    this.onStatus = null
    this.onInputs = null
    this.onNote = null
  }

  private setStatus(s: MidiLinkStatus): MidiLinkStatus {
    this.status = s
    this.onStatus?.(s)
    return s
  }

  private listInputs(): MidiInputInfo[] {
    const list: MidiInputInfo[] = []
    this.access?.inputs.forEach((inp) => {
      list.push({
        id: inp.id,
        name: inp.name ?? inp.id,
        manufacturer: inp.manufacturer ?? '',
        state: inp.state === 'connected' ? 'connected' : 'disconnected',
      })
    })
    return list
  }

  /**
   * 设备表重扫 + 状态自愈 / Rescan + self-healing:
   * 手动关闭→尊重不重绑; 未选择→自动绑首个可用输入;
   * 已选→断开报 device-lost(保留 id), 同 id 重连自动恢复 ready。
   */
  private refresh(): MidiLinkStatus {
    if (!this.access) return this.status
    this.onInputs?.(this.listInputs())
    if (this.manualOff) {
      return this.status                          // 用户显式关闭: 不自动重绑
    }
    if (this.selectedId === '') {
      const first = this.listInputs().find((d) => d.state === 'connected')
      if (!first) return this.setStatus('no-devices')
      this.selectedId = first.id                  // 单音 MVP: 自动选首个输入
      this.bind(first.id)
      return this.setStatus('ready')
    }
    const sel = this.listInputs().find((d) => d.id === this.selectedId)
    if (sel && sel.state === 'connected') {
      this.bind(sel.id)
      return this.setStatus('ready')
    }
    this.unbind()
    return this.setStatus('device-lost')
  }

  private bind(id: string): void {
    const inp = this.access?.inputs.get(id)
    if (!inp) {
      // 设备已不在表中: 先解绑旧监听, 避免悬空 active 继续收消息
      this.unbind()
      return
    }
    if (this.active && this.active !== inp) this.active.onmidimessage = null
    this.active = inp
    inp.onmidimessage = (e) => this.handleMessage(e.data)
  }

  private unbind(): void {
    if (this.active) this.active.onmidimessage = null
    this.active = null
  }

  /**
   * 单音契约状态机 / Single-note contract state machine:
   *  - On(vel>0) 且 pitch 未 held → 新触发: 发 onNote + 登记 held
   *  - On(vel>0) 且 pitch 已 held → 延音重复: 忽略(不产生新 observe)
   *  - Off(0x80, 或 0x90 且 vel=0) → 仅当 held 存在才发(防虚假 Off)
   *  - 其余状态字节(CC/Program/PitchBend/SysEx…)不消费
   */
  private handleMessage(data: Uint8Array | null): void {
    if (!data || data.length < 2) return
    const st = data[0] & 0xf0
    const pitch = data[1] & 0x7f
    const vel = data.length > 2 ? (data[2] & 0x7f) : 0
    if (st === 0x90 && vel > 0) {
      if (this.held.has(pitch)) return            // 持续中的重复 On: 忽略
      this.held.add(pitch)
      this.onNote?.({ midi: pitch, velocity: vel, on: true })
    } else if (st === 0x80 || (st === 0x90 && vel === 0)) {
      if (!this.held.delete(pitch)) return        // 未 held 的 Off: 忽略
      this.onNote?.({ midi: pitch, velocity: 0, on: false })
    }
  }
}
