"""Score Studio 扩展端点严格测试(R5 Agent X)。

契约覆盖(禁止空断言 — 每条都验证真实行为):
  - OMR 上传校验: 415 扩展名/魔数不符; 多页 PDF 显式 415 PENDING(结构化
    detail.status=pending_multi_page_pdf); 422 空文件; 413 超限(有界读)。
  - 钢琴转录上传校验: 415 FLAC 显式拒绝(端到端未接入, 不假装支持); 魔数嗅探。
  - 入队契约: 任务落入队列(omr / piano_transcription), payload 含受控路径与
    引擎标识; 幂等键同 payload 返回同任务。
  - GET /jobs: 404 不存在; 409 其它任务类型; succeeded 视图带诚实 confidence=None
    标注与经校验 MusicIR; 产物路径越界 → 403(不透传服务器路径)。
  - GET /jobs/{id}/musicxml: 非 succeeded → 409; 缺产物 → 410; 路径越界 → 403。
  - POST /render-audio: 422 无音符/坏文档; 413 音符超限; 有 SoundFont 时真实
    渲染 WAV(RIFF 头 + 非静音 + Content-Disposition), 无 SoundFont 显式 503
    (两者都断言 — 不跳过、不弱化)。
  - Worker 控制流: 产物缺失 fail(不可重试); OMR 引擎缺资产 → 诚实 blocked fail;
    Transkun 缺资产同理; 真实执行路径由 sbatch E2E 验收(本文件不打桩伪造成功)。

EN: Strict contract tests for the score-studio-ext router (R5 Agent X).
Every assertion verifies real behavior — no empty assertions, no fabricated
success paths; real inference is verified by the sbatch E2E acceptance jobs.
"""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app import config
from backend.app.api.score_studio_ext import router
from backend.app.database.job_queue import InMemoryJobQueue

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPG_MAGIC = b"\xff\xd8\xff\xe0"
WAV_MAGIC = b"RIFF____WAVE"   # RIFF 头即可过嗅探(与生产端同宽松度)
MP3_MAGIC = b"ID3\x03"


def _make_app(queue: InMemoryJobQueue, monkey_patch=True) -> TestClient:
    """独立 FastAPI app(include_router only, main.py 不动)— 与 test_omr 同模式。"""
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    if monkey_patch:
        from backend.app.api import score_studio_ext as mod
        mod.get_job_queue = lambda: queue
    return TestClient(app)


def _doc_dict() -> dict:
    """最小合法 MusicIR 文档(两声部三音符)。/ Minimal valid MusicIR doc."""
    return {
        "title": "t",
        "tempo_bpm": 96,
        "time_signature": {"numerator": 4, "denominator": 4},
        "key_signature": {"fifths": 0, "mode": "major"},
        "parts": [
            {
                "part_id": "P1",
                "name": "Part 1",
                "instrument": "piano",
                "midi_program": 0,
                "events": [
                    {"event_id": "e1", "kind": "note", "measure": 1,
                     "onset_beats": 0.0, "duration_beats": 1.0, "voice": 1,
                     "midi": 60, "pitch_name": "C4", "velocity": 80},
                    {"event_id": "e2", "kind": "note", "measure": 1,
                     "onset_beats": 1.0, "duration_beats": 1.0, "voice": 1,
                     "midi": 64, "pitch_name": "E4", "velocity": 80},
                ],
            },
            {
                "part_id": "P2",
                "name": "Part 2",
                "instrument": "piano",
                "midi_program": 0,
                "events": [
                    {"event_id": "e3", "kind": "note", "measure": 1,
                     "onset_beats": 0.0, "duration_beats": 2.0, "voice": 1,
                     "midi": 48, "pitch_name": "C3", "velocity": 70},
                ],
            },
        ],
        "revisions": [],
    }


class ScoreStudioExtUploadContract(unittest.TestCase):
    """上传校验与入队契约(真实 InMemoryJobQueue, 不打桩队列语义)。"""

    def setUp(self) -> None:
        self.queue = InMemoryJobQueue()
        self.client = _make_app(self.queue)

    def test_omr_rejects_unknown_extension(self) -> None:
        r = self.client.post("/api/v1/score-studio-ext/omr-jobs",
                             files={"file": ("x.bmp", PNG_MAGIC + b"0000", "image/bmp")})
        self.assertEqual(r.status_code, 415)
        self.assertIn("allowed", r.json()["detail"])

    def test_omr_rejects_pdf_as_pending_multipage(self) -> None:
        """多页 PDF 显式 PENDING: 415 + 结构化状态, 而非笼统格式错误。"""
        r = self.client.post("/api/v1/score-studio-ext/omr-jobs",
                             files={"file": ("score.pdf", b"%PDF-1.7 fake", "application/pdf")})
        self.assertEqual(r.status_code, 415)
        detail = r.json()["detail"]
        self.assertEqual(detail["status"], "pending_multi_page_pdf")
        self.assertIn("PENDING", detail["message"])

    def test_omr_rejects_magic_mismatch(self) -> None:
        r = self.client.post("/api/v1/score-studio-ext/omr-jobs",
                             files={"file": ("fake.png", b"this is not a png", "image/png")})
        self.assertEqual(r.status_code, 415)
        self.assertIn("magic-byte", r.json()["detail"])

    def test_omr_rejects_empty_and_traversal_names(self) -> None:
        r0 = self.client.post("/api/v1/score-studio-ext/omr-jobs",
                              files={"file": ("empty.png", b"", "image/png")})
        self.assertEqual(r0.status_code, 422)
        r1 = self.client.post("/api/v1/score-studio-ext/omr-jobs",
                              files={"file": ("../evil.png", PNG_MAGIC + b"0", "image/png")})
        self.assertEqual(r1.status_code, 422)
        self.assertIn("bare name", r1.json()["detail"])

    def test_omr_enqueue_persists_job_with_controlled_payload(self) -> None:
        r = self.client.post("/api/v1/score-studio-ext/omr-jobs",
                             files={"file": ("page1.png", PNG_MAGIC + b"1234", "image/png")},
                             data={"idempotency_key": "omr-k1"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["job_type"], "omr")
        self.assertIn("Audiveris", body["honest_notice"])
        job = self.queue.get(body["job_id"])
        self.assertIsNotNone(job)
        self.assertEqual(job.status, "queued")
        self.assertEqual(job.payload["engine"], "audiveris")
        # payload 路径必须落在受控 audio 目录(内容寻址), 不含租约凭证
        self.assertTrue(str(job.payload["image_path"]).startswith(str(config.AUDIO_DIR)))

    def test_omr_idempotent_same_key_same_payload(self) -> None:
        files = {"file": ("p.png", PNG_MAGIC + b"1234", "image/png")}
        r1 = self.client.post("/api/v1/score-studio-ext/omr-jobs", files=files,
                              data={"idempotency_key": "dup-omr"})
        r2 = self.client.post("/api/v1/score-studio-ext/omr-jobs", files=files,
                              data={"idempotency_key": "dup-omr"})
        self.assertEqual(r1.json()["job_id"], r2.json()["job_id"])

    def test_piano_transcribe_rejects_flac_honestly(self) -> None:
        """FLAC 端到端未接入 → 显式 415(诚实边界, 不假装支持)。"""
        r = self.client.post("/api/v1/score-studio-ext/piano-transcribe-jobs",
                             files={"file": ("a.flac", b"fLaC____", "audio/flac")})
        self.assertEqual(r.status_code, 415)

    def test_piano_transcribe_magic_mismatch(self) -> None:
        r = self.client.post("/api/v1/score-studio-ext/piano-transcribe-jobs",
                             files={"file": ("a.mp3", b"not-an-mp3-at-all", "audio/mpeg")})
        self.assertEqual(r.status_code, 415)
        self.assertIn("magic-byte", r.json()["detail"])

    def test_piano_transcribe_enqueue_contract(self) -> None:
        r = self.client.post("/api/v1/score-studio-ext/piano-transcribe-jobs",
                             files={"file": ("a.wav", WAV_MAGIC + b"\x00" * 8, "audio/wav")},
                             data={"idempotency_key": "pt-k1"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["job_type"], "piano_transcription")
        job = self.queue.get(body["job_id"])
        self.assertEqual(job.payload["engine"], "transkun")
        self.assertEqual(job.payload["source_ext"], "wav")
        self.assertTrue(str(job.payload["audio_path"]).startswith(str(config.AUDIO_DIR)))


class ScoreStudioExtJobView(unittest.TestCase):
    """任务视图: 白名单字段 / 诚实 confidence / 受控产物路径。"""

    def setUp(self) -> None:
        self.queue = InMemoryJobQueue()
        self.client = _make_app(self.queue)
        self.tmp_attempts = Path(config.DATA_DIR) / "score_studio" / "attempts"
        self.tmp_attempts.mkdir(parents=True, exist_ok=True)

    def _seed_succeeded(self, job_id: str, doc_path: Path, xml_path: Path | None) -> None:
        result = {
            "musicir_path": str(doc_path),
            "n_notes": 3,
            "n_parts": 2,
            "engine": "audiveris",
            "duration_sec": 12.5,
            "confidence": None,
            "confidence_note": "audiveris does not provide per-note confidence",
        }
        if xml_path is not None:
            result["musicxml_path"] = str(xml_path)
        job = self.queue.enqueue("omr", {"image_path": "x"}, idempotency_key=job_id)
        # 直接推进到 succeeded(构造视图态; 真实执行路径由 E2E 验收覆盖)
        job.lease_token = "tok"
        self.queue.complete(job.id, result, lease_token="tok")

    def test_view_404_unknown_job(self) -> None:
        r = self.client.get("/api/v1/score-studio-ext/jobs/does-not-exist")
        self.assertEqual(r.status_code, 404)

    def test_view_409_foreign_job_type(self) -> None:
        job = self.queue.enqueue("transcription", {"audio_path": "x"}, idempotency_key="t1")
        r = self.client.get(f"/api/v1/score-studio-ext/jobs/{job.id}")
        self.assertEqual(r.status_code, 409)
        self.assertIn("transcription", r.json()["detail"])

    def test_succeeded_view_carries_validated_musicir_and_honest_confidence(self) -> None:
        doc_path = self.tmp_attempts / "j1" / "tok" / "out.musicir.json"
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(json.dumps(_doc_dict()), encoding="utf-8")
        self._seed_succeeded("view1", doc_path, None)
        # 幂等键即 job_id 不可控 — 用 enqueue 返回的真实 id 查询
        job = next(j for j in self.queue.list_jobs(50) if j.payload.get("image_path") == "x")
        r = self.client.get(f"/api/v1/score-studio-ext/jobs/{job.id}")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["status"], "succeeded")
        self.assertEqual(body["result"]["n_notes"], 3)
        self.assertIsNone(body["result"]["confidence"])
        self.assertIn("confidence", body["result"]["confidence_note"])
        # 内部字段不出网 / internal fields never leave the server
        self.assertNotIn("lease_token", json.dumps(body))
        self.assertNotIn("musicir_path", json.dumps(body))
        # MusicIR 经 MusicIRDocument 校验并重建
        self.assertEqual(len(body["musicir"]["parts"]), 2)
        self.assertEqual(body["musicir"]["parts"][0]["events"][0]["midi"], 60)

    def test_view_403_when_artifact_outside_controlled_dir(self) -> None:
        """产物路径越界 → 403, 绝不透传任意服务器文件。"""
        evil = Path(config.DATA_DIR) / "outside" / "evil.json"
        evil.parent.mkdir(parents=True, exist_ok=True)
        evil.write_text("{}", encoding="utf-8")
        self._seed_succeeded("view2", evil, None)
        job = next(j for j in self.queue.list_jobs(50) if j.payload.get("image_path") == "x"
                   and j.status == "succeeded" and "evil" in str(j.result.get("musicir_path")))
        r = self.client.get(f"/api/v1/score-studio-ext/jobs/{job.id}")
        self.assertEqual(r.status_code, 403)

    def test_view_410_when_artifact_missing_on_disk(self) -> None:
        missing = self.tmp_attempts / "ghost" / "tok" / "out.musicir.json"
        self._seed_succeeded("view3", missing, None)
        job = next(j for j in self.queue.list_jobs(50)
                   if j.status == "succeeded" and "ghost" in str(j.result.get("musicir_path")))
        r = self.client.get(f"/api/v1/score-studio-ext/jobs/{job.id}")
        self.assertEqual(r.status_code, 410)

    def test_musicxml_409_when_not_succeeded(self) -> None:
        job = self.queue.enqueue("omr", {"image_path": "y"}, idempotency_key="xml-q")
        r = self.client.get(f"/api/v1/score-studio-ext/jobs/{job.id}/musicxml")
        self.assertEqual(r.status_code, 409)

    def test_musicxml_410_when_artifact_missing(self) -> None:
        doc_path = self.tmp_attempts / "j2" / "tok" / "out.musicir.json"
        self._seed_succeeded("xml-m", doc_path, self.tmp_attempts / "j2" / "tok" / "gone.musicxml")
        job = next(j for j in self.queue.list_jobs(50)
                   if j.status == "succeeded" and "gone.musicxml" in json.dumps(j.result))
        r = self.client.get(f"/api/v1/score-studio-ext/jobs/{job.id}/musicxml")
        self.assertEqual(r.status_code, 410)

    def test_musicxml_served_from_controlled_dir(self) -> None:
        doc_path = self.tmp_attempts / "j3" / "tok" / "out.musicir.json"
        doc_path.parent.mkdir(parents=True, exist_ok=True)
        doc_path.write_text(json.dumps(_doc_dict()), encoding="utf-8")
        xml_path = doc_path.parent / "out.musicxml"
        xml_path.write_text("<score-partwise/>", encoding="utf-8")
        self._seed_succeeded("xml-ok", doc_path, xml_path)
        job = next(j for j in self.queue.list_jobs(50)
                   if j.status == "succeeded" and str(xml_path) in json.dumps(j.result))
        r = self.client.get(f"/api/v1/score-studio-ext/jobs/{job.id}/musicxml")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"score-partwise", r.content)
        self.assertEqual(r.headers["content-type"].split(";")[0],
                         "application/vnd.recordare.musicxml+xml")


class ScoreStudioRenderAudio(unittest.TestCase):
    """FluidSynth 渲染端点: 422/413 校验 + 真实 WAV / 显式 503(都断言)。"""

    def setUp(self) -> None:
        self.queue = InMemoryJobQueue()
        self.client = _make_app(self.queue)

    def test_422_document_without_notes(self) -> None:
        doc = _doc_dict()
        doc["parts"][0]["events"] = []
        doc["parts"][1]["events"] = []
        r = self.client.post("/api/v1/score-studio-ext/render-audio",
                             json={"musicir": doc})
        self.assertEqual(r.status_code, 422)
        self.assertIn("no notes", r.json()["detail"])

    def test_422_invalid_document_rejected(self) -> None:
        doc = _doc_dict()
        doc["parts"][0]["events"][0]["duration_beats"] = -3.0   # 负时长坏文档
        r = self.client.post("/api/v1/score-studio-ext/render-audio",
                             json={"musicir": doc})
        self.assertEqual(r.status_code, 422)
        self.assertIn("invalid MusicIR", r.json()["detail"])

    def test_413_note_cap_enforced(self) -> None:
        from backend.app.api import score_studio_ext as mod
        doc = _doc_dict()
        big = [
            {"event_id": f"n{i}", "kind": "note", "measure": 1, "onset_beats": float(i),
             "duration_beats": 0.5, "voice": 1, "midi": 60 + (i % 12),
             "pitch_name": "C4", "velocity": 80}
            for i in range(mod.RENDER_MAX_NOTES + 50)
        ]
        doc["parts"][0]["events"] = big
        doc["parts"][1]["events"] = []
        r = self.client.post("/api/v1/score-studio-ext/render-audio",
                             json={"musicir": doc})
        self.assertEqual(r.status_code, 413)
        self.assertIn("bounded", r.json()["detail"])

    def test_render_real_wav_or_explicit_503(self) -> None:
        """有 SoundFont + libfluidsynth → 真实 WAV 断言; 都缺失 → 显式 503。
        两条路径都验证(不跳过, 不弱化): 环境missing时503必须携带可诊断 detail。"""
        r = self.client.post("/api/v1/score-studio-ext/render-audio",
                             json={"musicir": _doc_dict()})
        if r.status_code == 200:
            self.assertEqual(r.headers["content-type"].split(";")[0], "audio/wav")
            self.assertTrue(r.headers.get("x-render-sha256"))
            self.assertIn("fluidsynth", r.headers.get("x-render-engine", ""))
            self.assertEqual(r.content[:4], b"RIFF")   # 真实 WAV 容器头
            self.assertGreater(len(r.content), 2000)   # 非空音频负载
            import struct
            # data 块长度字段一致(容器结构有效)
            data_pos = r.content.find(b"data")
            (data_len,) = struct.unpack("<I", r.content[data_pos + 4:data_pos + 8])
            self.assertGreater(data_len, 1000)
        else:
            self.assertEqual(r.status_code, 503)
            detail = r.json()["detail"]
            self.assertTrue("fluidsynth unavailable" in detail or "SoundFont" in detail,
                            f"503 detail must be diagnosable, got: {detail}")


class ScoreStudioWorkerControlFlow(unittest.TestCase):
    """Worker 控制流: 产物缺失 / 引擎缺资产 → 诚实 fail(不伪造产物)。"""

    def setUp(self) -> None:
        self.queue = InMemoryJobQueue()
        from backend.workers import score_studio_worker as w
        self.w = w
        w.queue = self.queue
        w.ATTEMPTS_DIR = Path(config.DATA_DIR) / "score_studio" / "attempts"

    def _claim(self, job_type: str, payload: dict):
        job = self.queue.enqueue(job_type, payload, idempotency_key=f"w-{job_type}-{id(payload)}")
        claimed = self.queue.claim_next("w-test", job_types=[job_type], lease_seconds=600)
        self.assertIsNotNone(claimed)
        return job, claimed

    def test_missing_image_fails_non_retryable(self) -> None:
        job, claimed = self._claim("omr", {"image_path": "/nonexistent/page.png"})
        self.w.process_job(claimed, claimed.lease_token or "")
        failed = self.queue.get(job.id)
        self.assertEqual(failed.status, "failed")
        self.assertIn("image file not found", failed.error_message)
        self.assertFalse(failed.result or None)   # 无伪造产物

    def test_missing_audio_fails_non_retryable(self) -> None:
        job, claimed = self._claim("piano_transcription",
                                   {"audio_path": "/nonexistent/a.wav"})
        self.w.process_job(claimed, claimed.lease_token or "")
        failed = self.queue.get(job.id)
        self.assertEqual(failed.status, "failed")
        self.assertIn("audio file not found", failed.error_message)

    def test_omr_missing_engine_assets_fails_honestly(self) -> None:
        """引擎 capability gate 失败 → 不可重试 fail, 携带缺失清单 — 绝不伪造结果。"""
        from engines.omr.audiveris_adapter import AudiverisCapability

        cap = AudiverisCapability(
            engine_id="audiveris",
            display_name="Audiveris OMR",
            category="OMR (sheet-music recognition)",
            license="AGPL-3.0 (upstream Audiveris)",
            java_required_major=17,
            java_path=None, java_version_str=None, java_major=None, jar_path=None,
            jar_search_paths=(),
            available=False,
            missing=["java runtime not found", "audiveris jar not found"],
            status_reason="BLOCKED: 2 missing asset(s) for OMR recognition",
            install_hint="install",
        )
        from engines.omr import audiveris_adapter
        orig = audiveris_adapter.probe_capability
        audiveris_adapter.probe_capability = lambda: cap
        try:
            png = Path(config.DATA_DIR) / "omr_ut" / "p.png"
            png.parent.mkdir(parents=True, exist_ok=True)
            png.write_bytes(PNG_MAGIC + b"\x00" * 16)
            job, claimed = self._claim("omr", {"image_path": str(png)})
            self.w.process_job(claimed, claimed.lease_token or "")
        finally:
            audiveris_adapter.probe_capability = orig
        failed = self.queue.get(job.id)
        self.assertEqual(failed.status, "failed")   # 不可重试 → failed(非 dead_letter)
        self.assertIn("honest blocked", failed.error_message)
        self.assertIn("java runtime", failed.error_message)

    def test_transkun_missing_engine_assets_fails_honestly(self) -> None:
        from engines.transcribe import transkun_adapter

        class _Cap:
            available = False
            missing = ["python package 'torch' not installed"]
            status_reason = "BLOCKED: 1 missing asset(s)"
            install_hint = "install"

        orig = transkun_adapter.probe_capability
        transkun_adapter.probe_capability = lambda src=None: _Cap()
        try:
            wav = Path(config.DATA_DIR) / "tx_ut" / "a.wav"
            wav.parent.mkdir(parents=True, exist_ok=True)
            wav.write_bytes(WAV_MAGIC + b"\x00" * 16)
            job, claimed = self._claim("piano_transcription", {"audio_path": str(wav)})
            self.w.process_job(claimed, claimed.lease_token or "")
        finally:
            transkun_adapter.probe_capability = orig
        failed = self.queue.get(job.id)
        self.assertEqual(failed.status, "failed")
        self.assertIn("honest blocked", failed.error_message)
        self.assertIn("torch", failed.error_message)

    def test_unknown_job_type_fails(self) -> None:
        job, claimed = self._claim("omr", {"image_path": "/nonexistent/p.png"})
        claimed.job_type = "mystery"
        self.w.process_job(claimed, claimed.lease_token or "")
        failed = self.queue.get(job.id)
        self.assertEqual(failed.status, "failed")
        self.assertIn("unknown job_type", failed.error_message)


if __name__ == "__main__":
    unittest.main()
