# VS-Align V3 基准报告

- Git SHA: `2951040f1342`  JobID: `51477177`

## 消融表(committed MAE, V3 新场景)

```
scenario            V04_greedy     V2_beam   online_dp     VSAlign VSAlign_no_ VSAlign_no_ VSAlign_no_ VSAlign_no_
dup_midjump             0.000      1.688      4.688      2.188      2.188      2.188      2.188      0.688
repeat_continue         3.458      0.208      0.000      1.167      0.292      0.292      1.486      0.972
cross_jump              8.400      2.100      9.150      5.850      5.850      2.833      5.850      1.550
dacapo                  5.000      4.300      5.650      2.250      2.250      3.567      2.250      4.850
wrong_run               2.733      1.400      0.000      1.400      1.400      1.400      1.400      1.400
silent_skip             0.000      0.688      9.938      0.688      0.688      0.688      0.688      0.688
```

## 消融表(错误重定位提交数)

```
scenario            V04_greedy     V2_beam   online_dp     VSAlign VSAlign_no_ VSAlign_no_ VSAlign_no_ VSAlign_no_
dup_midjump                 0          2          0          0          0          0          0          0
repeat_continue             0          0          0          0          0          0          0          2
cross_jump                  0          0          0          0          0          0          0          0
dacapo                      0          4          0          0          0          2          0          4
wrong_run                   0          0          0          0          0          0          0          0
silent_skip                 0          0          0          0          0          0          0          0
```

## 安全性(不安全跟随率 / 误 HOLD 率)

```
scenario            V04_greedy     V2_beam   online_dp     VSAlign VSAlign_no_ VSAlign_no_ VSAlign_no_ VSAlign_no_
dup_midjump             0.000      0.000      0.000      0.000      0.000      0.000      0.000      0.000
repeat_continue         0.000      0.000      0.000      0.000      0.000      0.000      0.000      0.083
cross_jump              0.000      0.000      0.000      0.050      0.050      0.100      0.050      0.050
dacapo                  0.000      0.000      0.000      0.050      0.050      0.183      0.050      0.250
wrong_run               0.000      0.000      0.000      0.000      0.000      0.000      0.000      0.000
silent_skip             0.000      0.000      0.000      0.000      0.000      0.000      0.000      0.000
```
```
scenario            V04_greedy     V2_beam   online_dp     VSAlign VSAlign_no_ VSAlign_no_ VSAlign_no_ VSAlign_no_
dup_midjump             0.000      0.000      0.000      0.000      0.000      0.000      0.000      0.000
repeat_continue         0.000      0.000      0.000      0.042      0.042      0.042      0.042      0.000
cross_jump              0.000      0.000      0.000      0.000      0.000      0.000      0.000      0.000
dacapo                  0.000      0.000      0.000      0.050      0.050      0.000      0.050      0.000
wrong_run               0.000      0.000      0.000      0.000      0.000      0.000      0.000      0.000
silent_skip             0.000      0.000      0.000      0.000      0.000      0.000      0.000      0.000
```

## 恢复 / 时序 / 实时性

- V04_greedy: stable_recovery=0.667 (n=18), rtf=0.00001, p50=0.003ms
- V2_beam: stable_recovery=1.000 (n=18), rtf=0.00019, p50=0.106ms
- online_dp: stable_recovery=0.500 (n=18), rtf=0.00003, p50=0.015ms
- VSAlign: stable_recovery=1.000 (n=18), rtf=0.00030, p50=0.166ms
- VSAlign_no_struct: stable_recovery=1.000 (n=18), rtf=0.00028, p50=0.157ms
- VSAlign_no_adaptive: stable_recovery=1.000 (n=18), rtf=0.00026, p50=0.150ms
- VSAlign_no_rhythm: stable_recovery=1.000 (n=18), rtf=0.00029, p50=0.163ms
- VSAlign_no_hold: stable_recovery=1.000 (n=18), rtf=0.00029, p50=0.164ms

## 置信度校准检查(ECE, 未校准声明见 report.json)

- VSAlign: ECE=0.1657 (n=7581)
- VSAlign_no_struct: ECE=0.1705 (n=7581)
- VSAlign_no_adaptive: ECE=0.1607 (n=7581)
- VSAlign_no_rhythm: ECE=0.1636 (n=7581)
- VSAlign_no_hold: ECE=0.2 (n=7581)

## 诚实边界

- 真实数据(实验 B): 部分解锁: 集群无普通外网出口, 但 gh(api.github.com) 通道可用 — 已从公开仓库 pymatchmaker/matchmaker-benchmark-data 获取 valid fold 子集(2 batik Mozart + 1 asap Bach, CC BY-NC-SA 4.0, 研究评测用途); 真实数据实验见 benchmarks/align_benchmark_v3_real.py(符号域: 真实演奏 MIDI note-on 流 + 官方 .match 逐音符对齐真值; 非音频跟随, 如实声明)
- 合成演奏; confidence 未概率校准; cross_jump 场景为不可辨识歧义(安全性口径)。