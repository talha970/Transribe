#!/usr/bin/env bash
# Deploy (or update) the Transcribe POC to your AWS account and print the link.
# Usage:  APP_PASSWORD='choose-a-password' AWS_REGION=us-east-1 ./deploy/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."

: "${APP_PASSWORD:?Set APP_PASSWORD to the password the PM will type}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
STACK="${STACK_NAME:-transcribe-poc}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
CODE_BUCKET="transcribe-poc-code-${ACCOUNT}-${REGION}"

echo "==> Packaging app"
aws s3api head-bucket --bucket "$CODE_BUCKET" 2>/dev/null || {
  if [ "$REGION" = "us-east-1" ]; then aws s3api create-bucket --bucket "$CODE_BUCKET" --region "$REGION" >/dev/null
  else aws s3api create-bucket --bucket "$CODE_BUCKET" --region "$REGION" --create-bucket-configuration LocationConstraint="$REGION" >/dev/null; fi
}
KEY="app-$(date +%Y%m%d-%H%M%S).tgz"
TMP="$(mktemp -d)"
tar czf "$TMP/app.tgz" --exclude=__pycache__ app requirements.txt Dockerfile
aws s3 cp "$TMP/app.tgz" "s3://$CODE_BUCKET/$KEY" --region "$REGION" >/dev/null
rm -rf "$TMP"

echo "==> Deploying stack $STACK in $REGION (first time takes ~5 minutes)"
aws cloudformation deploy --region "$REGION" --stack-name "$STACK" \
  --template-file deploy/template.yaml --capabilities CAPABILITY_IAM \
  --parameter-overrides CodeBucket="$CODE_BUCKET" CodeKey="$KEY" AppPassword="$APP_PASSWORD"

URL="$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='Url'].OutputValue" --output text)"
echo
echo "Waiting for the app to come up at $URL ..."
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null "$URL/login" 2>/dev/null; then
    echo; echo "Ready. Send your PM:  $URL   (password: the APP_PASSWORD you set)"; exit 0
  fi
  sleep 10
done
echo "Stack is up but $URL is not answering yet - give it a few more minutes."
echo "Logs: connect via EC2 > Instances > $STACK > Connect > Session Manager, then: sudo docker logs app"
