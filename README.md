# Amazon Transcribe feasibility tool

A small web app for trying Amazon Transcribe on real audio: upload a file (or
talk into the mic), get a transcript back, and see exactly how long it took.

![Batch mode](docs/batch.png)

More screenshots: [streaming](docs/streaming.png). Both were taken in demo mode
(fake transcript).

## What it does

| | Batch | Streaming |
|---|---|---|
| Input | Upload a file (MP3, MP4/M4A, WAV, FLAC, OGG, WebM, AMR) | Upload a file (sent at 1×/2×/4× real time) **or** microphone |
| Language | Auto-detect from the product languages (default), auto-detect **mixed languages**, or choose one | Same. Auto-detect needs 2+ candidates (an AWS rule) |
| Speaker labels | Auto-detected (optionally cap at 2–10) | Auto-detected |
| PII | Redact. Original and redacted versions side by side, PII highlighted in both | Identify (highlight only) or Redact |
| Timestamps | Per line (click to jump the audio player there), per word on hover | Same, plus per-phrase latency |
| Timing shown | Total click→transcript, upload, AWS queue time, AWS processing, speed (× real time) | Time to first text, final-text latency avg/p90, connect time, wrap-up time |
| Quality signals | Average word confidence, low-confidence words underlined | Same |

Also:
- Download TXT / SRT / JSON.
- A **run history** table (saved in the browser), with CSV export, to compare files and settings.
- A **language support check** that asks AWS which product languages work in batch and streaming.
- An optional **password** sign-in page for when the app is hosted.

## Give someone a link (hosted on AWS)

One command puts the app on a small EC2 server in your AWS account with HTTPS
and a password, and prints the link. The easiest place to run it is **AWS
CloudShell** (the `>_` icon in the AWS console). It already has every tool the
deploy needs, and it works from a phone browser.

```bash
git clone -b claude/amazon-transcribe-feasibility-yubrkp https://github.com/talha970/transribe
cd transribe
./deploy/check.sh                                   # optional: shows which permissions the account allows
APP_PASSWORD='pick-a-password' AWS_REGION=us-east-2 ./deploy/deploy.sh
# ... Ready. Send your PM:  https://1.2.3.4.sslip.io
```

- **Region:** use a region your account allows. Pass the same `AWS_REGION` to
  every script, or they won't find the app. `check.sh` shows which regions work.
- **What it creates:**
  - one `t3.small` server
  - a fixed IP address
  - an S3 bucket for audio (files auto-delete after a day)
  - a bucket for the packaged code
  - a role with only the Transcribe and S3 access the app needs
- **HTTPS:** a free Let's Encrypt certificate on a free `sslip.io` hostname, so no domain is needed.
  The microphone only works over HTTPS.
- **Password:** everyone signs in with `APP_PASSWORD`, which covers every page, the API and streaming.
- **Updating:** run `git pull`, then the same deploy command. The link stays the same.

### Pausing and deleting

```bash
AWS_REGION=us-east-2 ./deploy/stop.sh       # pause; same link when resumed
AWS_REGION=us-east-2 ./deploy/start.sh      # resume (~3–5 min)
AWS_REGION=us-east-2 ./deploy/teardown.sh   # delete everything; a new deploy gets a new link
```

| State | Approx. cost (US regions) |
|---|---|
| Running | ~$20/month (server ~$15, disk ~$1.60, IP ~$3.60) |
| Paused (`stop.sh`) | ~$5/month (disk + IP) |
| Deleted (`teardown.sh`) | $0 |
| Transcribing | ~$0.024 per minute of audio, only when used (PII redaction costs a little extra) |

### Account gotchas we hit

- **AWS's newer "projects" sign-up** puts the account inside an organization that
  AWS manages. You'll see *Switch project* / *Projects* / *Team* in the console's
  account menu. On the **Free plan** these accounts block Transcribe, and only one
  region works (`us-east-2` for US projects). Upgrading to the paid plan unblocked
  Transcribe. The region limit stayed, so deploy to `us-east-2`.
- An error saying *"explicit deny in a service control policy"* means an organization
  rule is blocking something. Run `./deploy/check.sh` to see exactly what is blocked.

### SharePoint

SharePoint can't run the app, but you can put the hosted link on a SharePoint page
(Button or Link block). Showing the app *inside* a page with the Embed block isn't
recommended:
- A SharePoint admin has to approve the domain.
- Browsers usually block the sign-in cookie inside the embed.
- The microphone isn't available there.

## Run it locally

Needs Python 3.10+ and `ffmpeg` (or use Docker).

```bash
cp .env.example .env        # set AWS_REGION and TRANSCRIBE_S3_BUCKET (APP_PASSWORD optional)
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
transcript, clearly labelled "DEMO MODE", so you can see how everything works.

### Settings (`.env`)

| Variable | Purpose |
|---|---|
| `AWS_REGION` | Region for Transcribe and S3 |
| `TRANSCRIBE_S3_BUCKET` | Bucket batch audio is uploaded to (same region) |
| `TRANSCRIBE_S3_PREFIX` | Key prefix in the bucket (default `transcribe-poc/`) |
| `KEEP_UPLOADS` | `1` keeps uploaded audio in S3 after a job (default: delete) |
| `APP_PASSWORD` | Password for the sign-in page (empty = no password) |
| `TRANSCRIBE_MOCK` | `1` = demo mode, AWS not called |
| `MAX_UPLOAD_MB` | Upload size limit (default 500) |

### AWS permissions (when running outside the deploy script)

Credentials come from the normal AWS chain (env vars, `~/.aws`, SSO, or an instance/task role). They need:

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

## What is sent to AWS

**Batch** (`StartTranscriptionJob`)
- **Language:** `IdentifyLanguage` with `LanguageOptions` set to the selected candidates.
  *Mixed languages* uses `IdentifyMultipleLanguages`, and *Choose* sends `LanguageCode`.
- **Speakers:** `ShowSpeakerLabels` on, with `MaxSpeakerLabels` of 30 for auto, or the chosen cap.
  AWS needs an upper limit and detects the real count up to it.
- **PII:** `ContentRedaction` with `RedactionOutput: redacted_and_unredacted` and all types (or the chosen ones).
- **Audio:** the file is sent unchanged, and format and sample rate are auto-detected.

**Streaming** (`StartStreamTranscription`)
- **Audio:** converted to 16 kHz mono PCM (stereo is mixed down) and sent in 100 ms chunks.
- **Microphone:** captured with the browser's noise suppression and echo cancellation on.
- **Language:** `identify_language` (or `identify_multiple_languages`) with the candidates, or `language_code`.
- **Speakers:** `show_speaker_label` on.
- **PII:** `content_identification_type` or `content_redaction_type` set to `PII`.
- **Partial-result stabilization:** not used.

**Not used:** custom vocabularies, custom language models, vocabulary filters,
channel identification, alternatives, Call Analytics.

**Done by the app, not AWS:**
- Merging mis-split speakers (see below).
- Line breaks: a new line starts on a speaker change, or after a sentence once the line has 12+ words.
- The low-confidence underline (below 0.7 by default).

## Product languages

Auto-detect starts with the product's languages (`PRODUCT_LANGUAGES` in
`app/languages.py`):
English (US), French, German, Italian, Czech, Hungarian, Dutch, Swedish, Slovak,
Spanish (Spain), Polish, Danish, Finnish and Portuguese (Portugal).

UK English and Canadian French are in the list but not pre-selected. AWS allows
only one variant of a language per auto-detect run, and the app warns if two are
selected. *Reset to product languages* restores the list.

*Check which languages AWS supports* asks AWS directly whether each language works
in batch and streaming, and whether auto-detect works across all of them. It takes
about a minute and costs ~$0.10.

## How the timings are measured

**Batch**
- *Total (click → transcript)*: measured in the browser, and includes the upload to this app.
- *Upload to S3*: from this server to S3.
- *Queued at AWS*: `StartTime − CreationTime`, as reported by AWS.
- *AWS processing*: `CompletionTime − StartTime`, as reported by AWS.
- *AWS time*: `CompletionTime − CreationTime`.
- *Processing speed*: audio length ÷ AWS time.
- The server checks job status every second, so the total can include up to ~1 s of delay.

**Streaming**
- *Time to first text*: from the first audio chunk sent to the first partial words back.
- *Final latency*: for each finished phrase, when its final text arrived minus when the end of that phrase was sent. Shown as average and p90.
- *Wrap-up after audio ends*: from the last audio sent to the last final text.
- At 2×/4× the latency is measured against the sped-up clock. Use **1×** for numbers that match a live call. AWS may throttle streams sent faster than real time.

## Things worth knowing when judging the results

- **Feature limits:** not every feature works with every language or combination.
  For example, PII redaction is limited to certain languages. AWS's error message
  is shown in the UI when a combination isn't allowed.
- **Auto-detect across many languages:** it can confuse close pairs such as
  Czech/Slovak, Danish/Swedish and Spanish/Portuguese. Test those specifically.
  If the product knows the user's language in advance, sending it directly is more accurate.
- **Speaker labels:** AWS can split one person into two, because its minimum speaker
  cap is 2. The app merges a "speaker" with under 15 s of talk time and under 10% of
  the speech into the person around it, as a product would.
  - Untick *Merge likely mis-split speakers* to see AWS's raw output.
  - The history's Speakers column shows e.g. `2 → 1` when a merge happened.
  - A roughly even split of one voice can't be told apart from two real speakers.
- **Confidence vs accuracy:** average word confidence is AWS's own score. It's a
  useful signal, but not the same as accuracy. For an accuracy number, compare
  against a human transcript (word error rate, WER).
- **Batch speed:** it varies with file length and AWS load, so run a few files of representative length.

## Layout

```
app/main.py           FastAPI routes + WebSocket
app/auth.py           Optional password sign-in (APP_PASSWORD)
app/batch.py          S3 upload, StartTranscriptionJob, polling, timings
app/streaming.py      Streaming via amazon-transcribe SDK, latency metrics
app/langcheck.py      Language support check against AWS
app/transcript.py     Normalises AWS output for the UI
app/languages.py      Language list, product languages, PII types
app/audio.py          ffmpeg helpers (duration, PCM conversion)
app/config.py         Settings from the environment / .env
app/mock.py           Fake transcripts for TRANSCRIBE_MOCK=1
app/static/           Single-page UI (plain HTML/CSS/JS)
deploy/template.yaml  CloudFormation: EC2 + Caddy HTTPS, S3 bucket, IAM role
deploy/*.sh           check, deploy, stop, start, teardown
```
