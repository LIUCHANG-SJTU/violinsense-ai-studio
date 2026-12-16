# VAGI 基准小结(dev 阶段)

- repo SHA: `430249458b263cd3b438b922cc5330a5507b88b8` / JobID: 51476702

## 总体(onset F1 @±50ms / onset-offset F1)

| 系统 | onset F1 | on-off F1 | P | R | FP | FN |
|---|---|---|---|---|---|---|
| bp_default | 0.8239 | 0.2479 | 0.8558 | 0.8018 | 2.6667 | 2.8333 |
| bp_tuned | 0.8654 | 0.3281 | 0.9354 | 0.8057 | 0.8333 | 2.8333 |
| transkun | 0.5154 | 0.147 | 0.545 | 0.5167 | 0.8333 | 6.5 |
| simple_thresh | 0.1147 | 0.0303 | 0.3333 | 0.0753 | 0.5 | 12.8333 |
| vagi_full | 0.7532 | 0.3687 | 0.8897 | 0.6548 | 1.0 | 4.8333 |
| vagi_no_fit | 0.7118 | 0.3332 | 0.8774 | 0.6028 | 1.0 | 5.6667 |
| vagi_no_cont | 0.7463 | 0.3593 | 0.8876 | 0.6465 | 1.0 | 5.0 |
| vagi_no_fusion | 0.7469 | 0.2485 | 0.8709 | 0.6548 | 1.3333 | 4.8333 |
| vagi_range | 0.7532 | 0.3687 | 0.8897 | 0.6548 | 1.0 | 4.8333 |

## 诚实边界

- 外网出口: {'egress': 'BLOCKED', 'host': 'storage.googleapis.com', 'detail': 'OSError: [Errno 101] Network is unreachable'}
- 峰值内存: 240.5 MB(进程级)
- Transkun 为钢琴模型, 小提琴 clip 属 out-of-domain, 如实报告
- 数据层 A 为 FluidSynth 真实 SF2 渲染(合成音频, 非真实录音)

## 冻结协议

```json
{
 "bp": {
  "onset_thr": 0.7,
  "frame_thr": 0.4
 },
 "simple_tau": 0.4,
 "vagi": {
  "tau": 0.35,
  "w_comp": 0.25,
  "fit_target": 0.06
 },
 "vagi_weights_frozen": {
  "n_fft": 4096,
  "hop": 512,
  "max_harmonic": 6,
  "template_alpha": 0.8,
  "tol_cents": 35.0,
  "overlap_frac": 0.5,
  "align_scale_sec": 0.1,
  "w_fit": 0.4,
  "w_res": 0.1,
  "w_vote": 0.2,
  "w_cont": 0.15,
  "w_comp": 0.25,
  "w_range": 0.1,
  "fit_target": 0.06,
  "residual_target": 0.9,
  "tau": 0.35,
  "min_fit_share": 0.005,
  "instrument_range": null,
  "candidate_sources": null,
  "use_harmonic_fit": true,
  "use_continuity": true
 }
}
```