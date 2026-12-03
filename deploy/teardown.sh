#!/usr/bin/env bash
# Delete everything deploy.sh created.
set -euo pipefail
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
STACK="${STACK_NAME:-transcribe-poc}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
AUDIO="$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='AudioBucket'].OutputValue" --output text 2>/dev/null || true)"
[ -n "$AUDIO" ] && [ "$AUDIO" != "None" ] && aws s3 rm "s3://$AUDIO" --recursive --region "$REGION" || true
aws cloudformation delete-stack --region "$REGION" --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --region "$REGION" --stack-name "$STACK"
aws s3 rb "s3://transcribe-poc-code-${ACCOUNT}-${REGION}" --force --region "$REGION" || true
echo "Deleted."
