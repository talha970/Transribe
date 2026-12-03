"""Turn Amazon Transcribe output into one simple shape the UI renders.

Shape:
{
  "text": "...",
  "language": "en-US" | None,
  "language_scores": [{"code": "en-US", "score": 0.98}],
  "segments": [
    {"start": 0.0, "end": 3.2, "speaker": "spk_0" | None, "language": "en-US" | None,
     "words": [{"start", "end", "content", "confidence", "punct": bool, "pii": "NAME" | None}]}
  ]
}
"""

SENTENCE_END = {".", "?", "!", "。", "？", "！"}


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def from_batch_json(data: dict) -> dict:
    results = data.get("results", {})
    items = results.get("items", [])

    # Older output format keeps speakers in speaker_labels.segments only.
    speaker_by_start = {}
    for seg in (results.get("speaker_labels") or {}).get("segments", []):
        for it in seg.get("items", []):
            speaker_by_start[it.get("start_time")] = it.get("speaker_label") or seg.get("speaker_label")

    segments = []
    cur = None
    last_speaker = None
    for item in items:
        alt = (item.get("alternatives") or [{}])[0]
        content = alt.get("content", "")
        is_punct = item.get("type") == "punctuation"
        speaker = item.get("speaker_label") or speaker_by_start.get(item.get("start_time")) or (None if is_punct else last_speaker)
        redactions = alt.get("redactions") or item.get("redactions") or []
        pii = None
        if redactions:
            pii = redactions[0].get("type") or "PII"
        elif content == "[PII]":
            pii = "PII"
        word = {
            "start": _f(item.get("start_time")),
            "end": _f(item.get("end_time")),
            "content": content,
            "confidence": _f(alt.get("confidence")),
            "punct": is_punct,
            "pii": pii,
        }
        lang = item.get("language_code")
        if is_punct:
            if cur is None:
                continue
            cur["words"].append(word)
            if content in SENTENCE_END and len(cur["words"]) >= 12:
                cur = None
            continue
        if cur is None or (speaker and speaker != cur["speaker"]) or (lang and cur["language"] and lang != cur["language"]):
            cur = {"start": word["start"], "end": word["end"], "speaker": speaker, "language": lang, "words": []}
            segments.append(cur)
        cur["words"].append(word)
        cur["end"] = word["end"] if word["end"] is not None else cur["end"]
        last_speaker = speaker

    text = " ".join(t.get("transcript", "") for t in results.get("transcripts", []))
    langs = results.get("language_identification") or []
    scores = [{"code": l.get("code"), "score": _f(l.get("score"))} for l in langs]
    scores.sort(key=lambda s: s["score"] or 0, reverse=True)
    return {
        "text": text,
        "language": results.get("language_code") or (scores[0]["code"] if scores else None),
        "language_scores": scores[:5],
        "segments": segments,
    }


def mark_pii(original: dict, redacted: dict) -> None:
    """Highlight in the unredacted transcript the words AWS redacted in the other copy."""
    pii_at = {w["start"]: w["pii"] for seg in redacted["segments"] for w in seg["words"]
              if w["pii"] and w["start"] is not None}
    for seg in original["segments"]:
        for w in seg["words"]:
            if w["start"] in pii_at:
                w["pii"] = pii_at[w["start"]]


def from_stream_result(result) -> dict:
    """One final/partial streaming Result -> a segment."""
    alt = result.alternatives[0] if result.alternatives else None
    words = []
    speaker = None
    entities = list(getattr(alt, "entities", None) or []) if alt else []
    for it in (alt.items if alt and alt.items else []):
        pii = None
        for e in entities:
            if e.start_time is not None and it.start_time is not None and e.start_time - 0.01 <= it.start_time <= (e.end_time or 0) + 0.01:
                pii = e.entity_type or e.category or "PII"
                break
        if it.content == "[PII]" and not pii:
            pii = "PII"
        if it.speaker and speaker is None:
            speaker = "spk_" + str(it.speaker) if str(it.speaker).isdigit() else it.speaker
        words.append({
            "start": it.start_time, "end": it.end_time, "content": it.content,
            "confidence": it.confidence, "punct": it.item_type == "punctuation", "pii": pii,
        })
    if not words and alt and alt.transcript:
        words = [{"start": result.start_time, "end": result.end_time, "content": alt.transcript,
                  "confidence": None, "punct": False, "pii": None}]
    return {
        "id": result.result_id,
        "start": result.start_time,
        "end": result.end_time,
        "speaker": speaker,
        "language": result.language_code,
        "partial": bool(result.is_partial),
        "text": alt.transcript if alt else "",
        "words": words,
    }
