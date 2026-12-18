# REST API 端点总表 / API Endpoint Table

> 来源 / Source: 由 FastAPI `app.openapi()` 自动生成(R7.0-C, 生成作业
> Slurm 51556685; 本文只列端点表, 不逐字段展开)。
> 重新生成 / Regenerate:
>
> ```bash
> PYTHONPATH=. python -c "from backend.app.main import app; import json; print(json.dumps(app.openapi()))"
> ```
>
> 前缀 / Prefix: `API_PREFIX` 为 `backend/app/config.py` 冻结常量
> `/api/v1`(非环境变量)。逐端点语义契约(请求/响应字段、幂等、取消、诚实
> 降级)见 [`API_CONTRACT.md`](./API_CONTRACT.md); 科研算法复现入口见
> [`RESEARCH_ALGORITHMS.md §6`](./RESEARCH_ALGORITHMS.md)。

- OpenAPI 版本: `3.1.0` · title: `ViolinSense AI Studio Backend` · version: `0.4.0` · 端点数: 68

## academy

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/academy/plans` | Create Plan | `create_plan_api_v1_academy_plans_post` |
| `GET` | `/api/v1/academy/plans/{plan_id}` | Get Plan | `get_plan_api_v1_academy_plans__plan_id__get` |
| `GET` | `/api/v1/academy/plans/{plan_id}/export` | Export Plan | `export_plan_api_v1_academy_plans__plan_id__export_get` |
| `POST` | `/api/v1/academy/plans/{plan_id}/measurements` | Add Measurements | `add_measurements_api_v1_academy_plans__plan_id__measurements_post` |
| `GET` | `/api/v1/academy/reports` | List Reports | `list_reports_api_v1_academy_reports_get` |
| `POST` | `/api/v1/academy/reports` | Create Report | `create_report_api_v1_academy_reports_post` |
| `GET` | `/api/v1/academy/reports/{report_id}` | Get Report | `get_report_api_v1_academy_reports__report_id__get` |
| `GET` | `/api/v1/academy/teacher/students/{student_id}/reports` | Teacher Student Reports | `teacher_student_reports_api_v1_academy_teacher_students__student_id__reports_get` |
| `GET` | `/api/v1/academy/trend` | Trend | `trend_api_v1_academy_trend_get` |

## arrange

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/arrange` | Arrange | `arrange_api_v1_arrange_post` |

## audiotools

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/audiotools/analyze` | Analyze | `analyze_api_v1_audiotools_analyze_post` |
| `POST` | `/api/v1/audiotools/normalize` | Normalize | `normalize_api_v1_audiotools_normalize_post` |

## ensemble

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/ensemble/instruments/{program}/{midi}.wav` | Get Sample | `get_sample_api_v1_ensemble_instruments__program___midi__wav_get` |
| `POST` | `/api/v1/ensemble/sessions` | Create Session | `create_session_api_v1_ensemble_sessions_post` |
| `DELETE` | `/api/v1/ensemble/sessions/{sid}` | Close Session | `close_session_api_v1_ensemble_sessions__sid__delete` |

## expression

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/expression/analyze` | Analyze Expression | `analyze_expression_api_v1_expression_analyze_post` |

## jobs

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/generation` | Enqueue Generation | `enqueue_generation_api_v1_generation_post` |
| `GET` | `/api/v1/jobs` | List Jobs | `list_jobs_api_v1_jobs_get` |
| `GET` | `/api/v1/jobs/{job_id}` | Get Job | `get_job_api_v1_jobs__job_id__get` |
| `POST` | `/api/v1/jobs/{job_id}/cancel` | Cancel Job | `cancel_job_api_v1_jobs__job_id__cancel_post` |

## maestro

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/maestro/chat` | Maestro Chat | `maestro_chat_api_v1_maestro_chat_post` |
| `POST` | `/api/v1/maestro/feedback` | Maestro Feedback | `maestro_feedback_api_v1_maestro_feedback_post` |
| `POST` | `/api/v1/maestro/session` | Create Session | `create_session_api_v1_maestro_session_post` |
| `DELETE` | `/api/v1/maestro/session/{session_id}` | Close Session | `close_session_api_v1_maestro_session__session_id__delete` |

## musicgen

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/musicgen/audio/{job_id}` | Musicgen Audio | `musicgen_audio_api_v1_musicgen_audio__job_id__get` |
| `GET` | `/api/v1/musicgen/capability` | Capability | `capability_api_v1_musicgen_capability_get` |
| `POST` | `/api/v1/musicgen/generate` | Generate | `generate_api_v1_musicgen_generate_post` |
| `GET` | `/api/v1/musicgen/jobs/{job_id}` | Musicgen Job View | `musicgen_job_view_api_v1_musicgen_jobs__job_id__get` |

## omni

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/omni/analyze` | Analyze | `analyze_api_v1_omni_analyze_post` |
| `GET` | `/api/v1/omni/answer/{job_id}` | Omni Answer | `omni_answer_api_v1_omni_answer__job_id__get` |
| `GET` | `/api/v1/omni/capability` | Capability | `capability_api_v1_omni_capability_get` |
| `GET` | `/api/v1/omni/jobs/{job_id}` | Omni Job View | `omni_job_view_api_v1_omni_jobs__job_id__get` |

## omr

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/omr/capability` | Omr Capability | `omr_capability_api_v1_omr_capability_get` |
| `POST` | `/api/v1/omr/recognize` | Omr Recognize | `omr_recognize_api_v1_omr_recognize_post` |

## other

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/analysis` | Analyze Audio | `analyze_audio_api_v1_analysis_post` |
| `GET` | `/api/v1/analysis/{analysis_id}` | Get Analysis | `get_analysis_api_v1_analysis__analysis_id__get` |
| `GET` | `/api/v1/health` | Health | `health_api_v1_health_get` |
| `GET` | `/api/v1/models` | Models | `models_api_v1_models_get` |

## research

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/research/benchmarks` | Run Lightweight Benchmarks | `run_lightweight_benchmarks_api_v1_research_benchmarks_get` |
| `GET` | `/api/v1/research/upstream` | Get Upstream Manifest | `get_upstream_manifest_api_v1_research_upstream_get` |

## score-studio

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/score-studio/transcriptions/{job_id}` | Score Studio Transcription | `score_studio_transcription_api_v1_score_studio_transcriptions__job_id__get` |
| `GET` | `/api/v1/score-studio/transcriptions/{job_id}/export/midi` | Score Studio Export Midi | `score_studio_export_midi_api_v1_score_studio_transcriptions__job_id__export_midi_get` |
| `GET` | `/api/v1/score-studio/transcriptions/{job_id}/export/musicxml` | Score Studio Export Musicxml | `score_studio_export_musicxml_api_v1_score_studio_transcriptions__job_id__export_musicxml_get` |
| `PUT` | `/api/v1/score-studio/transcriptions/{job_id}/notes` | Score Studio Edit Notes | `score_studio_edit_notes_api_v1_score_studio_transcriptions__job_id__notes_put` |

## score-studio-ext

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/score-studio-ext/jobs/{job_id}` | Ext Job View | `ext_job_view_api_v1_score_studio_ext_jobs__job_id__get` |
| `GET` | `/api/v1/score-studio-ext/jobs/{job_id}/musicxml` | Ext Job Musicxml | `ext_job_musicxml_api_v1_score_studio_ext_jobs__job_id__musicxml_get` |
| `POST` | `/api/v1/score-studio-ext/omr-jobs` | Create Omr Job | `create_omr_job_api_v1_score_studio_ext_omr_jobs_post` |
| `POST` | `/api/v1/score-studio-ext/piano-transcribe-jobs` | Create Piano Transcription Job | `create_piano_transcription_job_api_v1_score_studio_ext_piano_transcribe_jobs_post` |
| `POST` | `/api/v1/score-studio-ext/render-audio` | Render Audio | `render_audio_api_v1_score_studio_ext_render_audio_post` |

## scores

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/score/arrange` | Arrange Score Endpoint | `arrange_score_endpoint_api_v1_score_arrange_post` |
| `POST` | `/api/v1/score/convert` | Convert Score | `convert_score_api_v1_score_convert_post` |
| `POST` | `/api/v1/score/fingering/guitar` | Guitar Fingering Endpoint | `guitar_fingering_endpoint_api_v1_score_fingering_guitar_post` |
| `POST` | `/api/v1/score/import` | Import Score | `import_score_api_v1_score_import_post` |
| `POST` | `/api/v1/score/repair` | Repair Score Endpoint | `repair_score_endpoint_api_v1_score_repair_post` |

## transcription

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/transcribe` | Transcribe | `transcribe_api_v1_transcribe_post` |
| `GET` | `/api/v1/transcription/{job_id}` | Transcription Result | `transcription_result_api_v1_transcription__job_id__get` |
| `GET` | `/api/v1/transcription/{job_id}/midi` | Transcription Midi | `transcription_midi_api_v1_transcription__job_id__midi_get` |

## workspace

| Method | Path | Summary | operationId |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/workspace/assets` | List Assets | `list_assets_api_v1_workspace_assets_get` |
| `POST` | `/api/v1/workspace/assets` | Create Asset | `create_asset_api_v1_workspace_assets_post` |
| `DELETE` | `/api/v1/workspace/assets/{asset_id}` | Delete Asset | `delete_asset_api_v1_workspace_assets__asset_id__delete` |
| `GET` | `/api/v1/workspace/assets/{asset_id}` | Get Asset | `get_asset_api_v1_workspace_assets__asset_id__get` |
| `PATCH` | `/api/v1/workspace/assets/{asset_id}` | Update Asset | `update_asset_api_v1_workspace_assets__asset_id__patch` |
| `GET` | `/api/v1/workspace/assets/{asset_id}/file` | Get Asset File | `get_asset_file_api_v1_workspace_assets__asset_id__file_get` |
| `GET` | `/api/v1/workspace/assets/{asset_id}/versions` | Get Asset Versions | `get_asset_versions_api_v1_workspace_assets__asset_id__versions_get` |
| `GET` | `/api/v1/workspace/practice-records` | List Practice Records | `list_practice_records_api_v1_workspace_practice_records_get` |
| `POST` | `/api/v1/workspace/practice-records` | Create Practice Record | `create_practice_record_api_v1_workspace_practice_records_post` |
| `DELETE` | `/api/v1/workspace/practice-records/{record_id}` | Delete Practice Record | `delete_practice_record_api_v1_workspace_practice_records__record_id__delete` |
| `GET` | `/api/v1/workspace/practice-records/{record_id}` | Get Practice Record | `get_practice_record_api_v1_workspace_practice_records__record_id__get` |

---

## 附: 科研线四算法 — 简述与复现入口(速览)

完整版见 [`RESEARCH_ALGORITHMS.md §6`](./RESEARCH_ALGORITHMS.md); 此处仅索引。

| 算法 | 简述 | 基准入口 | sbatch | 证据 |
| :--- | :--- | :--- | :--- | :--- |
| VS-Align V3 | 结构先验+自适应重定位+校准置信; BWV862 committed MAE 0.305 beats; Mozart 负结果保留 | `benchmarks/align_benchmark_v3.py` / `align_benchmark_v3_real.py` | `scripts/vs_align/bench_v3*.sbatch` | `benchmarks/results/vs_align/` |
| VAGI | 谐波图+NNLS 模板拟合; TEST onset F1 0.707 < bp 0.864(负结果如实保留); 价值=逐候选解释性 | `benchmarks/vagi_benchmark.py` | `scripts/vagi_bench_{dev,test}.sbatch` | `benchmarks/results/vagi/` |
| VS-Expression | 揉弦/滑音分离; MTG TEST 揉弦 F1 0.909(P=1.0); 整八度陷阱修正留档 | `benchmarks/vs_expression_benchmark.py` | `scripts/vs_expression.sbatch` | `benchmarks/results/vs_expression/` |
| VS-Arrange | 多目标可演奏性编配; 429-run: 代价 20.7 vs 41.1; 难度分=heuristic 标签(如实) | `benchmarks/vs_arrange_benchmark.py` | `scripts/vs_arrange.sbatch` | `benchmarks/results/vs_arrange/` |
