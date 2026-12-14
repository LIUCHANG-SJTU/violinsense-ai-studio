"""Comprehensive V0.4 unit tests (pure stdlib, zero external dependencies).

Covers:
1. ABRSM 150-point exact arithmetic, bounds validation, and incomplete guard.
2. Guitar Viterbi DP with alternate tunings, Capo, playability score, and infeasible alerts.
3. Causal Online Score Follower beat_phase, uncertainty, and safety_pause state.
4. Job Queue idempotency_key deduplication and cancellation.
5. Expressive Violin Pitch vibrato vs glissando separation.
6. MusicIR MusicXML & MIDI round-trip integrity.
7. ModelGateway zero-env safe initialization.
"""
from __future__ import annotations

import unittest

from backend.app.database.job_queue import InMemoryJobQueue
from benchmarks.generate_fixtures import build_vibrato_frames
from engines.accompaniment.exam_scoring import (
    ABRSM_TOTAL_MAX,
    evaluate_abrsm_practice,
)
from engines.guitar.fingering import (
    TUNINGS,
    greedy_guitar_fingering,
    optimize_guitar_fingering,
)
from engines.score_following.online_align import CausalScoreFollower, ScoreTarget
from engines.violin.expressive_pitch import analyze_expressive_pitch
from model_gateway.gateway import ModelGateway
from musicir.converters.midi import midi_bytes_to_musicir, musicir_to_midi_bytes
from musicir.converters.musicxml import musicir_to_musicxml, musicxml_to_musicir
from musicir.models import MusicIRDocument, ScoreEvent, ScorePart


class TestAbrsmExactScoring(unittest.TestCase):
    def test_total_max_is_150(self) -> None:
        self.assertEqual(ABRSM_TOTAL_MAX, 150)

    def test_exact_sum_and_bands(self) -> None:
        distinction = evaluate_abrsm_practice(
            {
                "piece_a": 27,
                "piece_b": 26,
                "piece_c": 27,
                "scales_arpeggios": 18,
                "sight_reading": 17,
                "aural": 15,
            }
        )
        self.assertTrue(distinction.is_complete)
        self.assertEqual(distinction.scored_points, 130)
        self.assertEqual(distinction.possible_points, 150)
        self.assertEqual(distinction.band, "distinction")

        merit = evaluate_abrsm_practice(
            {
                "piece_a": 24,
                "piece_b": 24,
                "piece_c": 24,
                "scales_arpeggios": 17,
                "sight_reading": 16,
                "aural": 15,
            }
        )
        self.assertEqual(merit.scored_points, 120)
        self.assertEqual(merit.band, "merit")

        passed = evaluate_abrsm_practice(
            {
                "piece_a": 20,
                "piece_b": 20,
                "piece_c": 20,
                "scales_arpeggios": 14,
                "sight_reading": 14,
                "aural": 12,
            }
        )
        self.assertEqual(passed.scored_points, 100)
        self.assertEqual(passed.band, "pass")

    def test_incomplete_never_fabricates_pass_or_distinction(self) -> None:
        partial = evaluate_abrsm_practice({"piece_a": 30, "scales_arpeggios": 21})
        self.assertFalse(partial.is_complete)
        self.assertEqual(partial.completed_components, 2)
        self.assertEqual(partial.scored_points, 51)
        self.assertEqual(partial.band, "incomplete")

    def test_out_of_range_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            evaluate_abrsm_practice({"aural": 25})
        with self.assertRaises(ValueError):
            evaluate_abrsm_practice({"piece_a": -1})


class TestGuitarViterbiV04(unittest.TestCase):
    def test_viterbi_beats_or_matches_greedy(self) -> None:
        phrase = [52, 59, 64, 67, 71, 67, 64, 59, 55, 62, 67, 71]
        dp = optimize_guitar_fingering(phrase, tuning_name="standard", capo=0)
        gr = greedy_guitar_fingering(phrase, tuning_name="standard", capo=0)
        self.assertLessEqual(dp.total_cost, gr.total_cost)
        self.assertEqual(dp.infeasible_indices, [])
        self.assertGreater(dp.playability_score, 50.0)

    def test_capo_flags_infeasible_low_notes(self) -> None:
        # Low E2 (MIDI 40) is unreachable when Capo is on Fret 5 in Standard tuning
        res = optimize_guitar_fingering([40, 64, 69], tuning_name="standard", capo=5)
        self.assertEqual(res.infeasible_indices, [0])
        self.assertFalse(res.positions[0].playable)
        self.assertTrue(res.positions[1].playable)

    def test_alternate_tunings_supported(self) -> None:
        self.assertIn("drop_d", TUNINGS)
        self.assertIn("dadgad", TUNINGS)
        # D2 (MIDI 38) is playable open on Drop D string 6
        res = optimize_guitar_fingering([38, 45, 50], tuning_name="drop_d", capo=0)
        self.assertEqual(res.infeasible_indices, [])
        self.assertEqual(res.positions[0].fret, 0)
        self.assertEqual(res.positions[0].string, 6)


class TestCausalFollowerV04(unittest.TestCase):
    def test_safety_pause_and_recovery(self) -> None:
        targets = [
            ScoreTarget(event_id=f"e{i}", midi=m, onset_beats=float(i), duration_beats=1.0)
            for i, m in enumerate([69, 71, 73, 74])
        ]
        follower = CausalScoreFollower(targets, nominal_bpm=96.0, safety_pause_wrong_limit=3)
        s0 = follower.step(obs_time_sec=0.0, obs_midi=69)
        self.assertEqual(s0.state, "tracking")
        self.assertGreaterEqual(s0.beat_phase, 0.0)
        self.assertLessEqual(s0.beat_phase, 1.0)

        # Feed 3 consecutive non-octave wrong notes to trigger safety_pause
        follower.step(obs_time_sec=0.5, obs_midi=50)
        follower.step(obs_time_sec=1.0, obs_midi=51)
        s3 = follower.step(obs_time_sec=1.5, obs_midi=52)
        self.assertEqual(s3.state, "safety_pause")
        self.assertGreaterEqual(s3.uncertainty, 0.7)

        # Play expected note (71) to recover
        rec = follower.step(obs_time_sec=2.0, obs_midi=71)
        self.assertIn(rec.state, ("tracking", "recovered"))


class TestJobQueueV04(unittest.TestCase):
    def test_idempotency_and_cancellation(self) -> None:
        q = InMemoryJobQueue()
        j1 = q.enqueue("music_generation", {"prompt": "violin"}, idempotency_key="req-abc-123")
        j2 = q.enqueue("music_generation", {"prompt": "violin"}, idempotency_key="req-abc-123")
        self.assertEqual(j1.id, j2.id)

        cancelled = q.cancel(j1.id)
        self.assertIsNotNone(cancelled)
        assert cancelled is not None
        self.assertEqual(cancelled.status, "cancelled")

        # After cancellation, reusing the idempotency key creates a fresh job
        j3 = q.enqueue("music_generation", {"prompt": "violin"}, idempotency_key="req-abc-123")
        self.assertNotEqual(j1.id, j3.id)


class TestExpressivePitchAndMusicIR(unittest.TestCase):
    def test_vibrato_not_misclassified_as_glissando(self) -> None:
        frames = build_vibrato_frames(
            center_midi=69.0,
            offset_cents=3.0,
            vibrato_rate_hz=5.6,
            vibrato_extent_cents=25.0,
        )
        reports = analyze_expressive_pitch(frames)
        self.assertGreaterEqual(len(reports), 1)
        self.assertTrue(reports[0].vibrato_detected)
        self.assertNotEqual(reports[0].classification, "glissando")

    def test_musicxml_and_midi_export_roundtrip(self) -> None:
        doc = MusicIRDocument(
            id="t1",
            title="Test Scale",
            composer="UnitTest",
            tempo_bpm=92,
            parts=[
                ScorePart(
                    part_id="P1",
                    name="Violin",
                    instrument="violin",
                    events=[
                        ScoreEvent(event_id="e1", kind="note", measure=1, onset_beats=0.0, duration_beats=1.0, midi=69),
                        ScoreEvent(event_id="e2", kind="note", measure=1, onset_beats=1.0, duration_beats=1.0, midi=71),
                    ],
                )
            ],
        )
        xml = musicir_to_musicxml(doc)
        parsed = musicxml_to_musicir(xml)
        self.assertEqual(len(parsed.parts[0].events), 2)
        midi_bytes = musicir_to_midi_bytes(doc)
        self.assertTrue(midi_bytes.startswith(b"MThd"))
        parsed_mid = midi_bytes_to_musicir(midi_bytes)
        self.assertEqual([e.midi for e in parsed_mid.parts[0].events], [69, 71])

    def test_model_gateway_zero_env_safe(self) -> None:
        gw = ModelGateway()
        providers = gw.list_providers()
        self.assertGreaterEqual(len(providers), 3)
        ids = [p.id for p in providers]
        self.assertIn("deterministic-maestro", ids)
        self.assertIn("qwen2.5-omni-7b-awq", ids)
        self.assertIn("ace-step-1.5", ids)


if __name__ == "__main__":
    unittest.main()
