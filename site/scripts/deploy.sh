#!/usr/bin/env bash
# Deploys the built site (dist/) to S3, and invalidates CloudFront.
#
#     SITE_BUCKET=dev.eyetek.io SITE_DISTRIBUTION_ID=E123... npm run deploy
#
# Needs the AWS CLI, signed in (AWS_PROFILE or the usual variables) as a
# user allowed to write the bucket and invalidate the distribution. Build
# first (`npm run build`); this script deploys what's in dist/ as is.
# infra/README.md describes the bucket and distribution it expects.

set -euo pipefail
cd "$(dirname "$0")/.."

: "${SITE_BUCKET:?Set SITE_BUCKET to the name of the S3 bucket}"
if [ ! -f dist/index.html ]; then
    echo "dist/ has no build. Run: npm run build" >&2
    exit 1
fi

echo "Deploying dist/ to s3://$SITE_BUCKET"

# Astro names its assets by their content hash, so they can be cached
# forever. Everything else may change with the next deploy, so browsers
# and CloudFront revalidate it.
aws s3 sync dist/_astro "s3://$SITE_BUCKET/_astro" \
    --delete \
    --cache-control "public, max-age=31536000, immutable"
aws s3 sync dist "s3://$SITE_BUCKET" \
    --delete \
    --exclude "_astro/*" \
    --cache-control "public, max-age=0, must-revalidate"

if [ -n "${SITE_DISTRIBUTION_ID:-}" ]; then
    echo "Invalidating CloudFront distribution $SITE_DISTRIBUTION_ID"
    aws cloudfront create-invalidation \
        --distribution-id "$SITE_DISTRIBUTION_ID" \
        --paths "/*" \
        --query 'Invalidation.{Id:Id,Status:Status}' \
        --output table
else
    echo "SITE_DISTRIBUTION_ID isn't set: CloudFront's cache wasn't invalidated"
fi
