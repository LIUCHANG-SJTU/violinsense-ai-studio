# ViolinSense AI Studio — Original Research Algorithms (V0.4)

All core research engines are implemented as deterministic, pure-Python stdlib modules under `/engines/` with 1:1 TypeScript mirrors under `/web/src/lib/` for zero-latency Browser Local Mode.

---

## 1. Expressive Violin Pitch, Vibrato & Glissando Separation (`engines/violin/expressive_pitch.py`)

- **Problem**: Classical pitch-error metrics misclassify intentional violin vibrato (±15–45 cents at 4.5–7.5 Hz) as poor intonation or glissandi.
- **Method**:
  1. Computes robust median pitch center per sustained note.
  2. Detrends the cents contour and measures peak-to-peak extent (5th–95th percentile) and zero-crossing modulation rate.
  3. Distinguishes **periodic vibrato** from **monotonic glissando** by requiring a consistent monotonic slope across a 5-frame window and prioritizing confirmed periodic modulation.

---

## 2. Guitar Viterbi DP Fingering Optimizer (`engines/guitar/fingering.py`)

- **Problem**: Greedy lowest-fret assignment causes excessive longitudinal hand shifts and unplayable stretches.
- **Method**:
  - Formulates single-line fingering across `S = 6` strings and frets `0..max_fret` under configurable **Alternate Tunings** (`Standard`, `Drop D`, `DADGAD`, `Open G`) and **Capo (`0..12`)**.
  - Minimizes global unary (fret height / high-register penalty) + pairwise transition cost (fret distance, string crossing, stretch > 4 frets) via exact Viterbi Dynamic Programming.
  - Explicitly flags unreachable notes (`infeasible_indices`, `playable=False`) and outputs a `0..100` `playability_score`.

---

## 3. Causal Online Score Follower (`engines/score_following/online_align.py`)

- **Problem**: Live accompaniment must operate strictly causally (zero future lookahead) while tolerating human rubato, skips, wrong notes, and sudden pauses.
- **Method**:
  - Bounded local forward search (`cursor..cursor+5`) with octave-error tolerance and single-step backward recovery after wrong notes.
  - Exponentially smoothed tempo adaptation (`tempo_ratio` clamped to `[0.5, 1.8]`), live `beat_phase` `[0, 1]`, and alignment `uncertainty` `[0, 1]`.
  - **Safety Pause (`safety_pause`)**: Automatically silences accompaniment when `consecutive_wrong >= safety_pause_wrong_limit` until the player plays a valid re-lock pitch.

---

## 4. Exact ABRSM 150-Point Rubric Engine (`engines/accompaniment/exam_scoring.py`)

- Enforces strict bounds and exact integer addition:
  $$\text{Total} = \text{Piece A}_{[0,30]} + \text{Piece B}_{[0,30]} + \text{Piece C}_{[0,30]} + \text{Scales}_{[0,21]} + \text{SightReading}_{[0,21]} + \text{Aural}_{[0,18]} \in [0, 150]$$
- Returns `band = "incomplete"` whenever any component is `None`.

---

## 5. Undoable OMR Score Restoration Auditor (`musicir/restoration.py`)

- Audits MusicIR measures for beat underflow and physical instrument compass octave errors, emitting structured, reversible `RepairCandidate` patches with full Undo/Redo history.
