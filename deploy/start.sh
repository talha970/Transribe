#!/usr/bin/env bash
# Resume the app after ./deploy/stop.sh. Same link as before.
set -euo pipefail
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
STACK="${STACK_NAME:-transcribe-poc}"
ID="$(aws cloudformation describe-stack-resource --region "$REGION" --stack-name "$STACK" \
  --logical-resource-id Server --query StackResourceDetail.PhysicalResourceId --output text)"
URL="$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='Url'].OutputValue" --output text)"
aws ec2 start-instances --region "$REGION" --instance-ids "$ID" >/dev/null
echo "Starting server $ID ..."
aws ec2 wait instance-running --region "$REGION" --instance-ids "$ID"
echo "Server is running; waiting for the app at $URL ..."
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null "$URL/login" 2>/dev/null; then echo "Ready: $URL"; exit 0; fi
  sleep 10
done
echo "Server started but $URL isn't answering yet - give it a few more minutes."
