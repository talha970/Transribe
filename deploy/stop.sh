#!/usr/bin/env bash
# Pause the app: stops the server so it no longer bills for compute.
# The link and everything else stay; start it again with ./deploy/start.sh
set -euo pipefail
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
STACK="${STACK_NAME:-transcribe-poc}"
ID="$(aws cloudformation describe-stack-resource --region "$REGION" --stack-name "$STACK" \
  --logical-resource-id Server --query StackResourceDetail.PhysicalResourceId --output text)"
aws ec2 stop-instances --region "$REGION" --instance-ids "$ID" >/dev/null
echo "Stopping server $ID ..."
aws ec2 wait instance-stopped --region "$REGION" --instance-ids "$ID"
echo "Stopped. The link is offline until you run ./deploy/start.sh"
