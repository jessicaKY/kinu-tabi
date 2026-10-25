#!/usr/bin/env bash
set -euo pipefail
PROJECT=project-b089868a-2341-4678-b6d
REGION=asia-east1
BUILD_SA=kinu-mcp-build@${PROJECT}.iam.gserviceaccount.com
RUNTIME_SA=kinu-mcp-runtime@${PROJECT}.iam.gserviceaccount.com
BUILD_BUCKET=kinu-mcp-build-231806797310-20261023

gcloud artifacts repositories describe kinu-mcp-test --project="$PROJECT" --location="$REGION" >/dev/null 2>&1 || gcloud artifacts repositories create kinu-mcp-test --project="$PROJECT" --location="$REGION" --repository-format=docker --description='KINU TABI isolated MCP test image'
gcloud iam service-accounts describe "$BUILD_SA" --project="$PROJECT" >/dev/null 2>&1 || gcloud iam service-accounts create kinu-mcp-build --project="$PROJECT" --display-name='KINU MCP test build only'
gcloud iam service-accounts describe "$RUNTIME_SA" --project="$PROJECT" >/dev/null 2>&1 || gcloud iam service-accounts create kinu-mcp-runtime --project="$PROJECT" --display-name='KINU MCP transport no data roles'
gcloud storage buckets describe "gs://$BUILD_BUCKET" --project="$PROJECT" >/dev/null 2>&1 || gcloud storage buckets create "gs://$BUILD_BUCKET" --project="$PROJECT" --location="$REGION" --uniform-bucket-level-access --public-access-prevention

gcloud artifacts repositories add-iam-policy-binding kinu-mcp-test --project="$PROJECT" --location="$REGION" --member="serviceAccount:$BUILD_SA" --role=roles/artifactregistry.writer --quiet
gcloud storage buckets add-iam-policy-binding "gs://$BUILD_BUCKET" --member="serviceAccount:$BUILD_SA" --role=roles/storage.objectAdmin --quiet
gcloud storage buckets add-iam-policy-binding "gs://$BUILD_BUCKET" --member="serviceAccount:$BUILD_SA" --role=roles/storage.legacyBucketReader --quiet
printf '%s\n' '{"rule":[{"action":{"type":"Delete"},"condition":{"age":14}}]}' > /tmp/kinu-mcp-build-lifecycle.json
gcloud storage buckets update "gs://$BUILD_BUCKET" --lifecycle-file=/tmp/kinu-mcp-build-lifecycle.json

gcloud artifacts repositories describe kinu-mcp-test --project="$PROJECT" --location="$REGION" --format='yaml(name,format)'
gcloud storage buckets describe "gs://$BUILD_BUCKET" --format='yaml(name,location,public_access_prevention,uniform_bucket_level_access,lifecycle_config)'
