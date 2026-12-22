#!/usr/bin/env bash
# Optional GCP Cloud Run Always-Free Tier Deployment Script
# Region `us-central1` qualifies for GCP Cloud Run Always Free Tier:
#   - 2,000,000 requests/month, 180,000 vCPU-sec, 360,000 GiB-sec, min-instances=0 ($0 when idle)
set -euo pipefail

PROJECT_ID="${1:-$(gcloud config get-value project)}"
SERVICE_NAME="terra-scale-modelling"
REGION="us-central1"

echo "Deploying ${SERVICE_NAME} to GCP Cloud Run Free-Tier (${REGION}) in project ${PROJECT_ID}..."
gcloud run deploy "${SERVICE_NAME}" \
  --project="${PROJECT_ID}" \
  --source="." \
  --region="${REGION}" \
  --platform=managed \
  --allow-unauthenticated \
  --port=8080 \
  --cpu=1 \
  --memory=256Mi \
  --min-instances=0 \
  --max-instances=1 \
  --cpu-throttling \
  --quiet
