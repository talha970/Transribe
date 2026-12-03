"""Fake transcripts for TRANSCRIBE_MOCK=1 (UI demo without AWS)."""
import random

SCRIPT = (
    "Hi, thanks for calling Acme support, my name is Jordan. "
    "Hi Jordan, this is Maria Lopez, I'm calling about my last invoice. "
    "Sure, can I get the email on the account? "
    "It's maria dot lopez at example dot com and my phone is 555 0134. "
    "Thanks Maria, I can see the invoice from March. "
    "There is a duplicate charge of forty two dollars that I would like refunded. "
    "I have issued the refund, it should show up within five business days. "
    "Great, thank you so much for your help today."
).split(" ")
PII = {"Jordan.": "NAME", "Jordan,": "NAME", "Maria": "NAME", "Lopez,": "NAME", "Maria,": "NAME",
       "maria": "EMAIL", "dot": None, "lopez": "EMAIL", "555": "PHONE", "0134.": "PHONE"}


def words(duration: float, redact: bool = False):
    duration = max(duration or 20.0, 5.0)
    n = len(SCRIPT)
    step = duration / n
    out = []
    speaker = 0
    for i, raw in enumerate(SCRIPT):
        t = i * step
        punct = raw[-1] in ".,?" and len(raw) > 1
        word = raw.rstrip(".,?")
        pii = PII.get(raw)
        conf = round(random.uniform(0.55, 1.0), 3)
        out.append({"start": round(t, 2), "end": round(t + step * 0.9, 2),
                    "content": "[PII]" if (pii and redact) else word, "confidence": conf,
                    "punct": False, "pii": pii, "speaker": f"spk_{speaker}"})
        if punct:
            out.append({"start": None, "end": None, "content": raw[-1], "confidence": None,
                        "punct": True, "pii": None, "speaker": f"spk_{speaker}"})
            if raw[-1] in ".?":
                speaker = 1 - speaker
    return out


def segments(duration: float, redact: bool = False, speakers: bool = True, language="en-US"):
    segs, cur = [], None
    for w in words(duration, redact):
        spk = w.pop("speaker") if speakers else (w.pop("speaker") and None)
        if cur is None or (spk != cur["speaker"] and not w["punct"]):
            cur = {"start": w["start"], "end": w["end"], "speaker": spk, "language": language, "words": []}
            segs.append(cur)
        cur["words"].append(w)
        if w["end"] is not None:
            cur["end"] = w["end"]
    return segs
