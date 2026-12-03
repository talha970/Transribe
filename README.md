# Amazon Transcribe feasibility tool

A small web app for trying Amazon Transcribe on real audio: upload a file (or
talk into the mic), get a transcript back, and see exactly how long it took.

![Batch mode](docs/batch.png)

## What it does

| | Batch | Streaming |
|---|---|---|
| Input | Upload a file (MP3, MP4/M4A, WAV, FLAC, OGG, WebM, AMR) | Upload a file (sent at 1×/2×/4× real time) **or** microphone |
| Language | Choose one, **auto-detect**, or auto-detect **mixed languages** | Same (auto-detect needs 2+ candidate languages — AWS rule) |
| Speaker labels | Yes (set max speakers) | Yes |
| PII | Redact — shows original and redacted side by side, PII highlighted | Identify (highlight only) or Redact |
| Timestamps | Per segment (click to jump the audio player there), per word on hover | Same, plus per-phrase latency |
| Timing shown | Total click→transcript, upload, AWS queue time, AWS processing, speed (× real time) | Time to first text, final-text latency avg/p90, connect time, wrap-up time |
| Quality signals | Average word confidence, low-confidence words underlined | Same |

Also: download TXT / SRT / JSON, and a **run history** table (saved in the
browser) with CSV export, so several files and settings can be compared.

## Give someone a link (hosted on AWS)

One command puts the app on a small EC2 server in your AWS account with HTTPS
and a password, and prints the link:

```bash
APP_PASSWORD='pick-a-password' AWS_REGION=us-east-1 ./deploy/deploy.sh
# ... Ready. Send your PM:  https://1.2.3.4.sslip.io
```

- Needs the AWS CLI logged in as someone allowed to create CloudFormation stacks,
  EC2, IAM roles and S3 buckets.
- Creates: one `t3.small` server (~$15/month), a fixed IP, an S3 bucket for audio
  (files auto-delete after a day), and a role with only the Transcribe/S3 access it needs.
  Transcribe itself is billed per minute of audio.
- HTTPS comes from Let's Encrypt on a free `sslip.io` hostname, so no domain is needed.
- Run the same command again to ship code changes.
- Pause when not in use: `./deploy/stop.sh` (same link when resumed with `./deploy/start.sh`;
  about $5/month while stopped, for the disk and fixed IP).
- Delete everything with `./deploy/teardown.sh` ($0 afterwards; a new deploy gets a new link).

## Run it locally

Needs Python 3.10+ and `ffmpeg` (or use Docker).

```bash
cp .env.example .env        # set AWS_REGION and TRANSCRIBE_S3_BUCKET
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
# open http://localhost:8000
```

Docker:

```bash
docker build -t transcribe-poc .
docker run -p 8000:8000 --env-file .env \
  -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_SESSION_TOKEN transcribe-poc
```

**Try it without AWS:** set `TRANSCRIBE_MOCK=1`. The UI then returns a fake
transcript (clearly labelled "DEMO MODE") so you can see how everything works.

> The microphone only works on `http://localhost` or over HTTPS (browser rule).
> If the app is hosted for others, put it behind HTTPS.

## AWS setup

1. An S3 bucket **in the same region** as `AWS_REGION` (batch jobs read audio from S3).
   Uploaded audio is deleted after each job unless `KEEP_UPLOADS=1`.
2. Credentials via the normal AWS chain (env vars, `~/.aws`, SSO, or an instance/task role) with:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow",
      "Action": ["transcribe:StartTranscriptionJob", "transcribe:GetTranscriptionJob",
                 "transcribe:StartStreamTranscription", "transcribe:StartStreamTranscriptionWebSocket"],
      "Resource": "*" },
    { "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::YOUR_BUCKET/transcribe-poc/*" }
  ]
}
```

Transcripts are written to AWS's service-managed bucket and fetched through the
temporary link AWS returns, so no output bucket is needed.

## How the timings are measured

**Batch**
- *Total (click → transcript)* — measured in the browser; includes your upload to this app.
- *Upload to S3* — this server → S3.
- *Queued at AWS* / *AWS processing* — `StartTime − CreationTime` and `CompletionTime − StartTime`, as reported by AWS.
- *AWS time* — `CompletionTime − CreationTime`. *Processing speed* = audio length ÷ AWS time.
- The server polls job status every second, so the total can include up to ~1 s of polling delay.

**Streaming**
- *Time to first text* — first audio chunk sent → first partial words back.
- *Final latency* — for each finished phrase: time its final text arrived − the moment the end of that phrase was sent. Average and p90.
- *Wrap-up after audio ends* — last audio sent → last final text.
- At 2×/4× the latency is measured against the sped-up clock. Use **1×** for numbers that match a live call. AWS may throttle streams sent faster than real time.

## Product languages

Auto-detect starts with the product's languages (`PRODUCT_LANGUAGES` in
`app/languages.py`): English (US), French, German, Italian, Czech, Hungarian, Dutch, Swedish,
Slovak, Spanish (Spain), Polish, Danish, Finnish, Portuguese (Portugal). UK English and Canadian
French are in the list but not pre-selected, because AWS allows only one variant
of a language per auto-detect run. *Check which languages AWS supports* asks AWS
directly whether each one works in batch and streaming (about a minute, ~$0.10).

## Things worth knowing when judging the results

- Not every feature works with every language or combination; e.g. PII
  redaction is limited to certain languages, and streaming has a smaller language
  list than batch. AWS's error message is shown in the UI when a combination
  isn't allowed. The language list lives in `app/languages.py`.
- Speaker labels: AWS can split one person into two (its minimum speaker cap is 2).
  The app merges a "speaker" with under 15 s of talk time and under 10% of the
  speech into the person around it, as a product would. Untick *Merge likely
  mis-split speakers* to see AWS's raw output; the history's Speakers column shows
  e.g. `2 → 1` when a merge happened.
- Average word confidence is AWS's own score — a useful signal, but not the same
  as accuracy. For an accuracy number, compare against a human transcript (WER).
- Batch speed varies with file length and AWS load; run a few files of
  representative length.

## Layout

```
app/main.py         FastAPI routes + WebSocket
app/batch.py        S3 upload, StartTranscriptionJob, polling, timings
app/streaming.py    Streaming via amazon-transcribe SDK, latency metrics
app/transcript.py   Normalises AWS output for the UI
app/mock.py         Fake transcripts for TRANSCRIBE_MOCK=1
app/static/         Single-page UI (plain HTML/CSS/JS)
```
