"""Pure-Python Standard MIDI File (SMF Type 1) <-> MusicIR v0.1 converter.

纯 Python 标准 MIDI 文件（SMF Type 1）与 MusicIR 双向编解码器：
- 不依赖 mido/pretty_midi 即可执行真实二进制 .mid 导出与解析
- 精确保留 PPQ、速度（Set Tempo Meta 0x51）、通道音色（Program Change）与音符起止拍点
"""
from __future__ import annotations

import struct

from musicir.models import (
    MusicIRDocument,
    Provenance,
    ScoreEvent,
    ScorePart,
    TimeSignature,
    midi_to_pitch_name,
)


def _encode_vlq(value: int) -> bytes:
    """Encode non-negative integer as MIDI Variable-Length Quantity."""
    buf = [value & 0x7F]
    value >>= 7
    while value:
        buf.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(buf))


def _read_vlq(data: bytes, offset: int) -> tuple[int, int]:
    val = 0
    while True:
        b = data[offset]
        offset += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            return val, offset


def _build_track(events: list[tuple[int, bytes]]) -> bytes:
    """Sort (abs_tick, raw_msg) events and wrap in an MTrk chunk."""
    events.sort(key=lambda item: item[0])
    body = bytearray()
    last_tick = 0
    for tick, msg in events:
        delta = max(0, tick - last_tick)
        body.extend(_encode_vlq(delta))
        body.extend(msg)
        last_tick = tick
    body.extend(b"\x00\xFF\x2F\x00")  # End of Track
    return b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


def musicir_to_midi_bytes(doc: MusicIRDocument) -> bytes:
    """Encode MusicIRDocument into valid Standard MIDI File (SMF Type 1) bytes."""
    ppq = doc.ppq
    tracks: list[bytes] = []

    # Track 0: tempo + time signature conductor track
    us_per_quarter = int(round(60_000_000 / max(20.0, doc.tempo_bpm)))
    tempo_meta = b"\xFF\x51\x03" + us_per_quarter.to_bytes(3, "big")
    denom_pow = {1: 0, 2: 1, 4: 2, 8: 3, 16: 4}.get(doc.time_signature.denominator, 2)
    ts_meta = bytes([0xFF, 0x58, 0x04, doc.time_signature.numerator, denom_pow, 24, 8])
    tracks.append(_build_track([(0, tempo_meta), (0, ts_meta)]))

    for idx, part in enumerate(doc.parts):
        ch = idx % 16
        if ch == 9:  # skip percussion channel 10
            ch = (ch + 1) % 16
        trk_events: list[tuple[int, bytes]] = [
            (0, bytes([0xC0 | ch, part.midi_program & 0x7F]))
        ]
        for ev in part.events:
            if ev.kind != "note" or ev.midi is None:
                continue
            start_tick = int(round(ev.onset_beats * ppq))
            end_tick = max(start_tick + 1, int(round((ev.onset_beats + ev.duration_beats) * ppq)))
            vel = max(1, min(127, ev.velocity))
            trk_events.append((start_tick, bytes([0x90 | ch, ev.midi & 0x7F, vel])))
            trk_events.append((end_tick, bytes([0x80 | ch, ev.midi & 0x7F, 0])))
        tracks.append(_build_track(trk_events))

    header = b"MThd" + struct.pack(">IHHH", 6, 1, len(tracks), ppq)
    return header + b"".join(tracks)


def midi_bytes_to_musicir(data: bytes, title: str = "Imported MIDI", doc_id: str = "midi_import") -> MusicIRDocument:
    """Decode Standard MIDI File bytes into MusicIRDocument."""
    if len(data) < 14 or data[:4] != b"MThd":
        raise ValueError("Invalid MIDI header (missing MThd)")
    hdr_len, _fmt, n_tracks, ppq = struct.unpack(">IHHH", data[4:14])
    pos = 8 + hdr_len

    tempo_bpm = 120.0
    time_sig = TimeSignature(4, 4)
    parts: list[ScorePart] = []

    for t_idx in range(n_tracks):
        if pos + 8 > len(data) or data[pos : pos + 4] != b"MTrk":
            break
        trk_len = struct.unpack(">I", data[pos + 4 : pos + 8])[0]
        end = pos + 8 + trk_len
        cur = pos + 8
        abs_tick = 0
        running_status = 0
        program = 40
        active: dict[tuple[int, int], tuple[int, int]] = {}
        notes: list[tuple[int, int, int, int]] = []

        while cur < end:
            delta, cur = _read_vlq(data, cur)
            abs_tick += delta
            if cur >= end:
                break
            status = data[cur]
            if status < 0x80:
                status = running_status
            else:
                cur += 1
                if status < 0xF0:
                    running_status = status

            if status == 0xFF:  # Meta event
                meta_type = data[cur]
                cur += 1
                mlen, cur = _read_vlq(data, cur)
                payload = data[cur : cur + mlen]
                cur += mlen
                if meta_type == 0x51 and len(payload) == 3:
                    us = int.from_bytes(payload, "big")
                    if us > 0:
                        tempo_bpm = round(60_000_000 / us, 2)
                elif meta_type == 0x58 and len(payload) >= 2:
                    time_sig = TimeSignature(payload[0], 1 << payload[1])
            elif status in (0xF0, 0xF7):  # SysEx
                slen, cur = _read_vlq(data, cur)
                cur += slen
            else:
                ev_type = status & 0xF0
                ch = status & 0x0F
                if ev_type in (0xC0, 0xD0):
                    d1 = data[cur]
                    cur += 1
                    if ev_type == 0xC0:
                        program = d1
                else:
                    d1, d2 = data[cur], data[cur + 1]
                    cur += 2
                    if ev_type == 0x90 and d2 > 0:
                        active[(ch, d1)] = (abs_tick, d2)
                    elif ev_type == 0x80 or (ev_type == 0x90 and d2 == 0):
                        if (ch, d1) in active:
                            s_tick, vel = active.pop((ch, d1))
                            notes.append((s_tick, max(s_tick + 1, abs_tick), d1, vel))

        if notes:
            bpm_beats = time_sig.beats_per_measure
            events = []
            for i, (s_tick, e_tick, midi, vel) in enumerate(sorted(notes)):
                onset_b = s_tick / ppq
                dur_b = (e_tick - s_tick) / ppq
                measure = int(onset_b // bpm_beats) + 1
                events.append(
                    ScoreEvent(
                        event_id=f"T{t_idx}_n{i + 1}",
                        kind="note",
                        measure=measure,
                        onset_beats=round(onset_b, 4),
                        duration_beats=round(dur_b, 4),
                        voice=1,
                        midi=midi,
                        pitch_name=midi_to_pitch_name(midi),
                        velocity=vel,
                    )
                )
            parts.append(
                ScorePart(
                    part_id=f"P{len(parts) + 1}",
                    name=f"Track {len(parts) + 1}",
                    instrument="piano" if program < 8 else "guitar" if 24 <= program <= 31 else "violin",
                    midi_program=program,
                    events=events,
                )
            )
        pos = end

    return MusicIRDocument(
        id=doc_id,
        title=title,
        ppq=ppq,
        tempo_bpm=tempo_bpm,
        time_signature=time_sig,
        parts=parts,
        provenance=Provenance(source_format="midi", source_name=title),
    )
