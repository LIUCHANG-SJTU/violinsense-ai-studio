# VAGI 基准小结(test 阶段)

- repo SHA: `430249458b263cd3b438b922cc5330a5507b88b8` / JobID: 51477025

## 总体(onset F1 @±50ms / onset-offset F1)

| 系统 | onset F1 | on-off F1 | P | R | FP | FN |
|---|---|---|---|---|---|---|
| bp_default | 0.7436 | 0.2868 | 0.7285 | 0.7785 | 3.8333 | 2.6667 |
| bp_tuned | 0.8637 | 0.3289 | 0.9176 | 0.8193 | 0.8333 | 2.1667 |
| transkun | 0.5066 | 0.1512 | 0.6548 | 0.4906 | 0.1667 | 5.8333 |
| simple_thresh | 0.0833 | 0.0185 | 0.25 | 0.05 | 0.1667 | 10.8333 |
| vagi_full | 0.7074 | 0.2103 | 0.8148 | 0.6394 | 1.8333 | 4.3333 |
| vagi_no_fit | 0.6877 | 0.1929 | 0.8581 | 0.5882 | 1.0 | 5.0 |
| vagi_no_cont | 0.7176 | 0.2131 | 0.8403 | 0.6394 | 1.5 | 4.3333 |
| vagi_no_fusion | 0.7074 | 0.2647 | 0.8148 | 0.6394 | 1.8333 | 4.3333 |
| vagi_range | 0.7074 | 0.2103 | 0.8148 | 0.6394 | 1.8333 | 4.3333 |

## 诚实边界

- 外网出口: {'egress': 'BLOCKED', 'host': 'storage.googleapis.com', 'detail': 'OSError: [Errno 101] Network is unreachable'}
- 峰值内存: 290.8 MB(进程级)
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