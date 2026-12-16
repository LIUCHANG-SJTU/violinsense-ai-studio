# VS-Align V3 实验 B — 真实对齐数据(Matchmaker valid 子集)

- Git SHA: `2951040f1342`  JobID: `51477256`
- 许可: Matchmaker benchmark data/resources under CC BY-NC-SA 4.0 (research evaluation only, no redistribution)

## 口径(诚实边界)

- 观测 = 真实演奏 MIDI note-on 流(符号域, 非音频跟随)
- 真值 = 官方 .match 逐音符对齐 → 事件级 onset_beats
- 多声部展平; 同 onset 事件 +1ms 顺序化; 每片 1 次运行(无种子)

## Committed MAE (beats)

```
piece                   V04_greedy     V2_beam   online_dp     VSAlign VSAlign_no_ VSAlign_no_ VSAlign_no_ VSAlign_no_
asap_bwv862_Song04M         68.611      20.093      68.611       0.305       0.927       0.270       1.225       0.201
batik_kv279_3              309.583       0.181     309.583       1.304       0.448       1.108       2.142       0.413
batik_kv280_1              298.039       0.126     298.039       0.884       0.266       0.856       1.595       0.271
```

## acc@0.5 beat

```
piece                   V04_greedy     V2_beam   online_dp     VSAlign VSAlign_no_ VSAlign_no_ VSAlign_no_ VSAlign_no_
asap_bwv862_Song04M          0.005       0.364       0.005       0.858       0.809       0.876       0.764       0.911
batik_kv279_3                0.001       0.916       0.001       0.656       0.829       0.707       0.596       0.861
batik_kv280_1                0.002       0.934       0.002       0.666       0.879       0.684       0.556       0.859
```

## 安全/时效(3 片合计或均值)

```
arm                    wrong_reloc unsafe false_hold p50(ms) rtf
V04_greedy                       0      0.0000      0.0000    0.003 0.000033
V2_beam                         59      0.0000      0.0000    0.130 0.001500
online_dp                        0      0.0000      0.0000    1.060 0.010543
VSAlign                         29      0.0623      0.2330    0.195 0.002529
VSAlign_no_struct               26      0.0450      0.2634    0.187 0.002376
VSAlign_no_adaptive             29      0.0635      0.2271    0.145 0.001761
VSAlign_no_rhythm               26      0.0710      0.2368    0.191 0.002514
VSAlign_no_hold                 66      0.0779      0.1279    0.194 0.002509
```

## 如实结论(正负并报)

1. BWV862(快板前奏曲): VSAlign 0.305 beats(acc@0.5 0.858) 大幅优于 V2.2 的 20.093(0.364, 59 次错误重定位)。
2. batik 莫扎特两乐章: V2.2 近零误差(0.13-0.18), VSAlign 0.88-1.30 — 消融定位两个机制性代价: 结构先验误伤(no_struct 恢复到 0.45/0.27: 重复音型密集触发'重访旧地'惩罚误判) 与 HOLD/否决保守性(false_hold 0.23)。
3. 默认参数未对真实数据调参(事先声明); 负结果如实入档。