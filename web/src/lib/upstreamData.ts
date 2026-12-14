export interface UpstreamRepoAudit {
  name: string
  repo: string
  head_sha: string
  license: string
  tier: 'product_ok' | 'research_only' | 'isolated_cli' | 'link_only'
  role: string
  size_kb: number
}

export interface ResearchPaperRef {
  title: string
  venue: string
  year: number
  track: 'expressive_pitch' | 'playability_arrangement' | 'online_alignment' | 'foundation_models'
  url: string
}

export interface ExamSyllabusSpec {
  id: string
  board: string
  instrument: 'violin' | 'piano' | 'guitar'
  grade: number
  syllabus_year: string
  official_url: string
  scales: string[]
  arpeggios: string[]
  sight_reading_bpm: string
  aural_focus_en: string
  aural_focus_zh: string
  rubric_total: number
}

// Live-audited via GitHub REST API v3 (mirrors manifests/upstream_sources.json)
export const UPSTREAM_REPOS: UpstreamRepoAudit[] = [
  { name: 'ace-step-ui', repo: 'fspecii/ace-step-ui', head_sha: 'a8a7820', license: 'UNKNOWN (UI reference only)', tier: 'link_only', role: 'Studio UI workflow inspiration', size_kb: 4120 },
  { name: 'ACE-Step-1.5', repo: 'ACE-Music/ACE-Step-1.5', head_sha: '0952360', license: 'MIT', tier: 'product_ok', role: 'Music generation foundation (SJTU HPC)', size_kb: 18900 },
  { name: 'Qwen2.5-Omni', repo: 'QwenLM/Qwen2.5-Omni', head_sha: '0bb358f', license: 'Apache-2.0', tier: 'product_ok', role: 'Multimodal music coaching (SJTU HPC)', size_kb: 2450 },
  { name: 'basic-pitch', repo: 'spotify/basic-pitch', head_sha: '8e001f4', license: 'Apache-2.0', tier: 'product_ok', role: 'Lightweight polyphonic AMT', size_kb: 14200 },
  { name: 'torchcrepe', repo: 'maxrmorrison/torchcrepe', head_sha: 'd52b6dc', license: 'MIT', tier: 'product_ok', role: 'Neural F0 pitch tracking', size_kb: 4100 },
  { name: 'Transkun', repo: 'Yujia-Yan/Transkun', head_sha: '873e247', license: 'MIT', tier: 'product_ok', role: 'High-accuracy piano AMT', size_kb: 980 },
  { name: 'audiveris', repo: 'Audiveris/audiveris', head_sha: '0d8e61e', license: 'AGPL-3.0', tier: 'isolated_cli', role: 'Optical Music Recognition (isolated CLI)', size_kb: 92400 },
  { name: 'music21', repo: 'cuthbertLab/music21', head_sha: 'd2f99ab', license: 'BSD-3-Clause', tier: 'product_ok', role: 'Symbolic music theory & MusicXML', size_kb: 218000 },
  { name: 'pretty-midi', repo: 'craffel/pretty-midi', head_sha: 'a8a63c4', license: 'MIT', tier: 'product_ok', role: 'MIDI timing & velocity utilities', size_kb: 3150 },
  { name: 'opensheetmusicdisplay', repo: 'opensheetmusicdisplay/opensheetmusicdisplay', head_sha: 'b225d36', license: 'BSD-3-Clause', tier: 'product_ok', role: 'Browser MusicXML engraving', size_kb: 64200 },
  { name: 'alphaTab', repo: 'CoderLine/alphaTab', head_sha: '46f21cb', license: 'MPL-2.0 (verify)', tier: 'link_only', role: 'Guitar TAB & GuitarPro renderer', size_kb: 112000 },
  { name: 'matchmaker', repo: 'pymatchmaker/matchmaker', head_sha: '997661f', license: 'Apache-2.0', tier: 'product_ok', role: 'Real-time online score following', size_kb: 11400 },
  { name: 'matchmaker-demo', repo: 'pymatchmaker/matchmaker-demo', head_sha: 'f3d79e2', license: 'Apache-2.0', tier: 'product_ok', role: 'Score-following web demo reference', size_kb: 8200 },
  { name: 'matchmaker_benchmark', repo: 'pymatchmaker/matchmaker_benchmark', head_sha: 'e2b910c', license: 'NOASSERTION', tier: 'research_only', role: 'Online alignment evaluation harness', size_kb: 1640 },
  { name: 'partitura', repo: 'CPJKU/partitura', head_sha: '10142f7', license: 'Apache-2.0', tier: 'product_ok', role: 'MusicXML/MEI/MIDI research IR', size_kb: 18500 },
  { name: 'mediapipe', repo: 'google-ai-edge/mediapipe', head_sha: 'c4598d7', license: 'Apache-2.0', tier: 'product_ok', role: 'Local hand & posture landmarking', size_kb: 196000 },
  { name: 'fluidsynth', repo: 'FluidSynth/fluidsynth', head_sha: '887c82a', license: 'LGPL-2.1', tier: 'isolated_cli', role: 'SoundFont2 offline/server synth', size_kb: 15800 },
  { name: 'GeneralUser-GS', repo: 'mrbumpy409/GeneralUser-GS', head_sha: '1b832a2', license: 'Custom Permissive', tier: 'link_only', role: 'Compact 30MB GM SoundFont2', size_kb: 31200 },
]

export const RESEARCH_PAPERS: ResearchPaperRef[] = [
  { title: 'YIN, a fundamental frequency estimator for speech and music', venue: 'JASA', year: 2002, track: 'expressive_pitch', url: 'https://doi.org/10.1121/1.1458024' },
  { title: 'CREPE: A Convolutional Representation for Pitch Estimation', venue: 'ICASSP', year: 2018, track: 'expressive_pitch', url: 'https://arxiv.org/abs/1802.06182' },
  { title: 'Vibrato Analysis in Violin Performance (Zenodo 1016050)', venue: 'ISMIR / JNMR', year: 2017, track: 'expressive_pitch', url: 'https://zenodo.org/records/1016050' },
  { title: 'A Lightweight Instrument-Agnostic Model for Polyphonic Note Transcription (Basic Pitch)', venue: 'ICASSP', year: 2022, track: 'playability_arrangement', url: 'https://arxiv.org/abs/2203.09893' },
  { title: 'GuitarSet: A Dataset for Guitar Transcription & Fingering', venue: 'ISMIR', year: 2018, track: 'playability_arrangement', url: 'https://zenodo.org/records/3371780' },
  { title: 'Skipping the Frame-Level: Event-Based Piano Transcription (Transkun)', venue: 'IEEE/ACM TASLP', year: 2024, track: 'playability_arrangement', url: 'https://github.com/Yujia-Yan/Transkun' },
  { title: 'Matchmaker: A Python Library for Real-Time Score Following', venue: 'ISMIR LBD', year: 2024, track: 'online_alignment', url: 'https://github.com/pymatchmaker/matchmaker' },
  { title: 'Partitura: A Python Package for Symbolic Music Processing', venue: 'MEC', year: 2022, track: 'online_alignment', url: 'https://github.com/CPJKU/partitura' },
  { title: 'Qwen2.5-Omni Technical Report: End-to-End Multimodal Architecture', venue: 'arXiv', year: 2025, track: 'foundation_models', url: 'https://github.com/QwenLM/Qwen2.5-Omni' },
]

// Versioned official ABRSM syllabus outlines (metadata + official links only; zero unauthorized commercial scores)
export const ABRSM_SYLLABUSES: ExamSyllabusSpec[] = [
  {
    id: 'abrsm-violin-g3-2024',
    board: 'ABRSM',
    instrument: 'violin',
    grade: 3,
    syllabus_year: '2024–2027',
    official_url: 'https://www.abrsm.org/en-gb/instruments/bowed-strings/violin',
    scales: ['A major (2 oct)', 'D major (2 oct)', 'Bb major (1 oct)', 'G minor harmonic/melodic (1 oct)'],
    arpeggios: ['A major (2 oct)', 'D major (2 oct)', 'G minor (1 oct)'],
    sight_reading_bpm: '72–96 BPM · 2/4, 3/4, 4/4, 6/8',
    aural_focus_en: 'Clap pulse in 2/3/4 time, echo 2-bar melody, recognize major/minor tonality & dynamic contrast.',
    aural_focus_zh: '拍出二/三/四拍律动、模唱 2 小节旋律、辨别大小调色彩与力度对比。',
    rubric_total: 150,
  },
  {
    id: 'abrsm-violin-g5-2024',
    board: 'ABRSM',
    instrument: 'violin',
    grade: 5,
    syllabus_year: '2024–2027',
    official_url: 'https://www.abrsm.org/en-gb/instruments/bowed-strings/violin',
    scales: ['Ab major (2 oct)', 'E major (2 oct)', 'C minor (2 oct)', 'Chromatic starting on A (1 oct)'],
    arpeggios: ['Ab major (2 oct)', 'E major (2 oct)', 'Dominant 7th in A'],
    sight_reading_bpm: '66–112 BPM · 1st–3rd position shifts',
    aural_focus_en: 'Sing from score, identify cadences (perfect/imperfect), articulate phrasing and vibrato character.',
    aural_focus_zh: '视唱旋律片段、辨别正格/半终止、描述乐句呼吸与揉弦表现力。',
    rubric_total: 150,
  },
  {
    id: 'abrsm-piano-g3-2025',
    board: 'ABRSM',
    instrument: 'piano',
    grade: 3,
    syllabus_year: '2025–2026',
    official_url: 'https://www.abrsm.org/en-gb/instruments/piano',
    scales: ['A major hands together (2 oct)', 'Eb major hands together (2 oct)', 'B minor harmonic (2 oct)'],
    arpeggios: ['A major (2 oct)', 'Eb major (2 oct)', 'B minor (2 oct)'],
    sight_reading_bpm: '76–104 BPM · simple hands-together textures',
    aural_focus_en: 'Identify meter, echo short melodic phrases, spot pitch/rhythm changes on second hearing.',
    aural_focus_zh: '判别拍号、模唱短乐句、在第二遍聆听中找出音高或节奏变化。',
    rubric_total: 150,
  },
  {
    id: 'abrsm-guitar-g3-2024',
    board: 'ABRSM',
    instrument: 'guitar',
    grade: 3,
    syllabus_year: '2024+',
    official_url: 'https://www.abrsm.org/en-gb/instruments/guitar',
    scales: ['C major (2 oct)', 'A major (2 oct)', 'E minor melodic (2 oct)', 'Chromatic on E (1 oct)'],
    arpeggios: ['C major (2 oct)', 'A major (2 oct)', 'E minor (2 oct)'],
    sight_reading_bpm: '72–96 BPM · 1st & 2nd position',
    aural_focus_en: 'Right-hand balance (p-i-m-a), clean shifts without string buzz, steady pulse across chords.',
    aural_focus_zh: '右手 p-i-m-a 声部均衡、换把无杂音、和弦连接节拍稳定。',
    rubric_total: 150,
  },
]
