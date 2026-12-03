#!/usr/bin/env bash
# Checks which of the permissions deploy.sh needs this AWS account allows.
# Anything it creates as a test is deleted straight away.
REGION="${AWS_REGION:-us-east-1}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
ok()   { printf '  %-44s ALLOWED\n' "$1"; }
no()   { printf '  %-44s DENIED  %s\n' "$1" "$(echo "$2" | grep -oE '(explicit deny[^:]*|not authorized|AccessDenied|UnauthorizedOperation|OptInRequired|[A-Za-z]+Exception)' | head -1)"; }
try()  { local name="$1"; shift; local out; if out="$("$@" 2>&1)"; then ok "$name"; return 0; else no "$name" "$out"; return 1; fi; }

echo "Account $ACCOUNT, checking region $REGION"
echo "Who am I: $(aws sts get-caller-identity --query Arn --output text)"
echo
echo "Existing S3 buckets (could be reused):"
aws s3api list-buckets --query 'Buckets[].Name' --output text 2>&1 | tr '\t' '\n' | sed 's/^/  /' | head -20
echo
echo "Permissions:"
B="transcribe-poc-check-$ACCOUNT-$RANDOM"
for R in "$REGION" us-west-2 eu-west-1; do
  if [ "$R" = us-east-1 ]; then CFG=(); else CFG=(--create-bucket-configuration LocationConstraint=$R); fi
  try "S3 create bucket ($R)" aws s3api create-bucket --bucket "$B-$R" --region "$R" "${CFG[@]}" \
    && aws s3api delete-bucket --bucket "$B-$R" --region "$R" >/dev/null 2>&1
done
try "Transcribe (list jobs)"           aws transcribe list-transcription-jobs --max-results 1 --region "$REGION"
try "Transcribe (list vocabularies)"     aws transcribe list-vocabularies --max-results 1 --region "$REGION"
try "CloudFormation (list stacks)"     aws cloudformation list-stacks --max-items 1 --region "$REGION"
R_NAME="transcribe-poc-check-$RANDOM"
try "IAM create role" aws iam create-role --role-name "$R_NAME" \
  --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' \
  && aws iam delete-role --role-name "$R_NAME" >/dev/null 2>&1
AMI="$(aws ssm get-parameter --region "$REGION" --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64 --query Parameter.Value --output text 2>/dev/null)"
OUT="$(aws ec2 run-instances --dry-run --region "$REGION" --image-id "${AMI:-ami-00000000}" --instance-type t3.small 2>&1)"
if echo "$OUT" | grep -q DryRunOperation; then ok "EC2 launch t3.small"; else no "EC2 launch t3.small" "$OUT"; fi
OUT="$(aws ec2 allocate-address --dry-run --region "$REGION" 2>&1)"
if echo "$OUT" | grep -q DryRunOperation; then ok "EC2 fixed IP (Elastic IP)"; else no "EC2 fixed IP (Elastic IP)" "$OUT"; fi
try "App Runner (list services)" aws apprunner list-services --region "$REGION"
try "Lambda (list functions)"    aws lambda list-functions --max-items 1 --region "$REGION"
echo
echo "Copy everything above and send it back."
