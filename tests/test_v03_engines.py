"""Pure-Python unit tests verifying ViolinSense V0.3 MusicIR, original engines,
job queue, ModelGateway, and ViolinSense-Bench without external dependencies.

Run with:
    PYTHONPATH=. python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from backend.app.database.job_queue import InMemoryJobQueue
from benchmarks.generate_fixtures import (
    build_a_major_scale_doc,
    build_guitar_arpeggio_phrase,
    build_vibrato_frames,
)
from benchmarks.violinsense_bench import run_all_benchmarks
from engines.accompaniment.adaptive_midi import (
    next_accompaniment_directive,
    recommend_practice_drills,
)
from engines.adapters.registry import probe_all_adapters
from engines.arrangement.playability import arrange_score
from engines.guitar.fingering import greedy_guitar_fingering, optimize_guitar_fingering
from engines.restoration.score_repair import (
    RestorationSession,
    apply_repair,
    detect_repair_candidates,
    undo_repair,
)
from engines.score_following.online_align import CausalScoreFollower, ScoreTarget
from engines.violin.expressive_pitch import analyze_expressive_pitch
from model_gateway.gateway import ModelGateway
from musicir.converters.midi import midi_bytes_to_musicir, musicir_to_midi_bytes
from musicir.converters.musicxml import musicir_to_musicxml, musicxml_to_musicir
from musicir.models import MusicIRDocument, ScoreEvent, ScorePart


class TestMusicIRAndConverters(unittest.TestCase):
    def test_musicxml_round_trip(self) -> None:
        doc = build_a_major_scale_doc()
        xml = musicir_to_musicxml(doc)
        self.assertIn("<score-partwise", xml)
        parsed = musicxml_to_musicir(xml)
        orig_pitches = [e.midi for e in doc.parts[0].events]
        parsed_pitches = [e.midi for e in parsed.parts[0].events]
        self.assertEqual(orig_pitches, parsed_pitches)

    def test_midi_binary_round_trip(self) -> None:
        doc = build_a_major_scale_doc()
        raw = musicir_to_midi_bytes(doc)
        self.assertTrue(raw.startswith(b"MThd"))
        parsed = midi_bytes_to_musicir(raw)
        orig_pitches = [e.midi for e in doc.parts[0].events]
        parsed_pitches = [e.midi for e in parsed.parts[0].events]
        self.assertEqual(orig_pitches, parsed_pitches)

    def test_from_dict_round_trip(self) -> None:
        doc = build_a_major_scale_doc()
        rebuilt = MusicIRDocument.from_dict(doc.to_dict())
        self.assertEqual(rebuilt.id, doc.id)
        self.assertEqual(len(rebuilt.parts[0].events), len(doc.parts[0].events))
        self.assertEqual(rebuilt.validate(), [])


class TestOriginalEngines(unittest.TestCase):
    def test_expressive_pitch_vibrato_detection(self) -> None:
        frames = build_vibrato_frames(
            center_midi=69.0,
            offset_cents=5.0,
            vibrato_rate_hz=5.8,
            vibrato_extent_cents=28.0,
        )
        reports = analyze_expressive_pitch(frames)
        self.assertGreaterEqual(len(reports), 1)
        rep = reports[0]
        self.assertTrue(rep.vibrato_detected)
        self.assertIsNotNone(rep.vibrato_rate_hz)
        self.assertAlmostEqual(rep.steady_center_cents, 5.0, delta=6.0)
        self.assertAlmostEqual(rep.vibrato_rate_hz or 0.0, 5.8, delta=1.2)

    def test_guitar_dp_beats_or_equals_greedy(self) -> None:
        phrase = build_guitar_arpeggio_phrase()
        dp = optimize_guitar_fingering(phrase)
        greedy = greedy_guitar_fingering(phrase)
        self.assertEqual(len(dp.positions), len(phrase))
        self.assertLessEqual(dp.total_cost, greedy.total_cost)

    def test_cross_instrument_arrangement(self) -> None:
        doc = MusicIRDocument(
            id="bass_test",
            title="Bass Test",
            parts=[
                ScorePart(
                    part_id="P1",
                    name="Piano",
                    instrument="piano",
                    events=[
                        ScoreEvent(event_id="e1", kind="note", measure=1, onset_beats=0.0, duration_beats=1.0, midi=40),
                        ScoreEvent(event_id="e2", kind="note", measure=1, onset_beats=1.0, duration_beats=1.0, midi=45),
                    ],
                )
            ],
        )
        arranged, report = arrange_score(doc, target_instrument="violin", mode="faithful")
        self.assertGreaterEqual(arranged.parts[0].events[0].midi or 0, 55)
        self.assertGreater(report.transposed_notes, 0)

    def test_causal_online_alignment_pause_and_wrong_note(self) -> None:
        targets = [
            ScoreTarget(event_id=f"t{i}", midi=m, onset_beats=float(i), duration_beats=1.0)
            for i, m in enumerate([69, 71, 73, 74, 76, 78])
        ]
        follower = CausalScoreFollower(targets, nominal_bpm=100.0)
        s0 = follower.step(obs_time_sec=0.0, obs_midi=69)
        self.assertEqual(s0.score_index, 0)
        s1 = follower.step(obs_time_sec=0.6, obs_midi=71)
        self.assertEqual(s1.score_index, 1)
        # Pause (silence) holds cursor without jumping ahead
        sp = follower.step(obs_time_sec=2.5, obs_midi=None)
        self.assertEqual(sp.state, "paused")
        # Wrong note then recovery
        sw = follower.step(obs_time_sec=3.0, obs_midi=60)
        self.assertEqual(sw.state, "wrong_note")
        s_rec = follower.step(obs_time_sec=3.6, obs_midi=73)
        self.assertGreaterEqual(s_rec.score_index, 2)

    def test_score_restoration_apply_and_undo(self) -> None:
        doc = MusicIRDocument(
            id="broken",
            title="Broken Study",
            parts=[
                ScorePart(
                    part_id="P1",
                    name="Violin",
                    instrument="violin",
                    events=[
                        ScoreEvent(event_id="e1", kind="note", measure=1, onset_beats=0.0, duration_beats=2.0, midi=40),
                        ScoreEvent(event_id="e2", kind="note", measure=1, onset_beats=2.0, duration_beats=1.0, midi=69),
                    ],
                )
            ],
        )
        cands = detect_repair_candidates(doc)
        self.assertGreaterEqual(len(cands), 2)
        session = RestorationSession(original=doc, current=doc)
        before_dict = session.current.to_dict()
        repaired = apply_repair(session, cands[0])
        self.assertNotEqual(repaired.to_dict(), before_dict)
        undone = undo_repair(session)
        self.assertEqual(undone.to_dict(), before_dict)

    def test_adaptive_accompaniment_and_drills(self) -> None:
        targets = [
            ScoreTarget(event_id="t0", midi=69, onset_beats=0.0, duration_beats=1.0),
            ScoreTarget(event_id="t1", midi=71, onset_beats=1.0, duration_beats=1.0),
        ]
        follower = CausalScoreFollower(targets, nominal_bpm=90.0)
        step = follower.step(obs_time_sec=0.0, obs_midi=69)
        directive = next_accompaniment_directive(step, nominal_bpm=90.0)
        self.assertGreater(len(directive.chord_midis), 0)
        drills = recommend_practice_drills(median_abs_cents=24.0, voiced_ratio=0.55)
        self.assertGreaterEqual(len(drills), 2)


class TestPlatformInfrastructure(unittest.TestCase):
    def test_job_queue_lease_retry_and_complete(self) -> None:
        q = InMemoryJobQueue()
        job = q.enqueue("generation", {"prompt": "baroque strings"}, max_attempts=2)
        claimed = q.claim_next("worker-1", job_types=["generation"])
        self.assertIsNotNone(claimed)
        assert claimed is not None
        self.assertEqual(claimed.status, "running")
        # V1.0 租约所有权模型(验收矩阵 51474365 实证的过时测试): claim 铸造
        # lease_token, 心跳/失败/完成必须出示凭证 — 与 PG 队列(lease_token
        # keyword-only 必填)语义一致。此处同时锁定"无凭证一律拒绝"的安全语义。
        # V1.0 lease-ownership model (stale test caught by QA matrix 51474365):
        # claim mints a lease_token; heartbeat/fail/complete must present it —
        # matching the PG queue (lease_token keyword-only). Also locks the
        # security property: token-less calls are always rejected.
        self.assertIsNotNone(claimed.lease_token)
        self.assertFalse(q.heartbeat(claimed.id, "worker-1"),
                         "无 lease_token 的心跳必须被拒绝 / token-less heartbeat must be rejected")
        self.assertFalse(q.heartbeat(claimed.id, "worker-1", lease_token="forged"),
                         "伪造 lease_token 必须被拒绝 / forged token must be rejected")
        self.assertTrue(
            q.heartbeat(claimed.id, "worker-1", lease_token=claimed.lease_token))
        q.fail(claimed.id, "transient OOM", retryable=True,
               lease_token=claimed.lease_token)
        retry_job = q.get(job.id)
        assert retry_job is not None
        self.assertEqual(retry_job.status, "queued")
        claimed2 = q.claim_next("worker-2")
        assert claimed2 is not None
        q.complete(claimed2.id, {"ok": True}, lease_token=claimed2.lease_token)
        done = q.get(job.id)
        assert done is not None
        self.assertEqual(done.status, "succeeded")

    def test_model_gateway_and_adapters_are_honest(self) -> None:
        gw = ModelGateway()
        providers = gw.list_providers()
        ids = {p.id for p in providers}
        self.assertIn("deterministic-maestro", ids)
        self.assertIn("qwen2.5-omni-7b-awq", ids)
        self.assertIn("ace-step-1.5", ids)
        reply = gw.evidence_grounded_coach(
            evidence={"mean_cents_error": 18.5, "target_note": "A4", "voiced_ratio": 0.91},
            question="Why does my A4 sound sharp?",
        )
        self.assertEqual(reply["provider_used"], "deterministic-maestro")
        self.assertGreaterEqual(len(reply["citations"]), 2)
        adapters = probe_all_adapters()
        self.assertGreaterEqual(len(adapters), 8)

    def test_upstream_manifest_and_benchmarks(self) -> None:
        manifest = json.loads(Path("manifests/upstream_sources.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["repositories"]), 18)
        bench = run_all_benchmarks()
        self.assertEqual(len(bench["results"]), 3)


if __name__ == "__main__":
    unittest.main()
