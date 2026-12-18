# Third-Party Open-Source Licenses & Attribution

ViolinSense AI Studio builds upon and interoperates with open-source music intelligence tools. No proprietary model weights or commercial datasets are committed to this repository.

| Component | Upstream Repository | License | Usage in ViolinSense |
| :--- | :--- | :--- | :--- |
| React / Vite / Tailwind CSS | npm registry | MIT | Frontend workstation UI |
| FastAPI / Uvicorn / Pydantic | PyPI | MIT / BSD | Optional self-hosted REST API |
| SQLAlchemy / Alembic / PostgreSQL | PyPI / PGDG | MIT / PostgreSQL | Optional self-hosted relational persistence |
| ACE-Step 1.5 | `ACE-Music/ACE-Step-1.5` | MIT (verified: upstream LICENSE "MIT License, Copyright (c) 2026 ACEStep"; ModelScope metadata also MIT) | Optional self-hosted GPU music generation |
| Qwen2.5-Omni | `QwenLM/Qwen2.5-Omni` | Apache-2.0 / Qwen | Optional self-hosted multimodal music coaching |
| Basic Pitch | `spotify/basic-pitch` | Apache-2.0 | Optional neural AMT adapter |
| torchcrepe | `maxrmorrison/torchcrepe` | MIT | Optional neural monophonic F0 adapter |
| Transkun | `Yujia-Yan/Transkun` | MIT | Optional neural piano transcription adapter |
| OpenSheetMusicDisplay | `opensheetmusicdisplay/opensheetmusicdisplay` | BSD-3-Clause | MusicXML reference ecosystem |
| alphaTab | `CoderLine/alphaTab` | MPL-2.0 | Guitar TAB reference ecosystem |
| music21 / pretty-midi / partitura | GitHub | BSD-3 / MIT / Apache-2.0 | Symbolic score interop |
| Matchmaker | `pymatchmaker/matchmaker` | MIT | Real-time score following reference |
| Audiveris | `Audiveris/audiveris` | AGPL-3.0 | External optional OMR CLI (not linked in-process) |
| MediaPipe | `google-ai-edge/mediapipe` | Apache-2.0 | Optional pose/hand landmark integration |
| FluidSynth & GeneralUser-GS | GitHub | LGPL-2.1 / Permissive | Optional offline SoundFont synthesis |
| Google Fonts (Playfair Display, Plus Jakarta Sans, Noto Serif SC / Noto Sans SC, JetBrains Mono) + Material Symbols | fonts.google.com | SIL OFL 1.1 / Apache-2.0 (Material Symbols) | Loaded at runtime from the Google Fonts CDN (`web/index.html`); no font files are committed or redistributed |

All built-in sample scores (`web/src/lib/musicir.ts`) are CC0-1.0 or Public Domain.
