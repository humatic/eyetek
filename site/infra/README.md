# Hosting the site on S3 and CloudFront

The site is static files, built into `dist/` by `npm run build` and copied
to an S3 bucket by `npm run deploy` ([`scripts/deploy.sh`](../scripts/deploy.sh)).
CloudFront serves the bucket over HTTPS at the site's name. There are two
sites, set up the same way, in AWS account `592136587899`:

| Site | S3 bucket (`us-east-2`) | CloudFront distribution | Deploy role |
|---|---|---|---|
| `dev.eyetek.io` | `dev.eyetek.io` | `E4VNRAYPAG2NF` | `eyetek-site-deploy-dev` |
| `eyetek.io` | `eyetek.io` | `E245QEF5TPPEPM` | `eyetek-site-deploy-prod` |

Both use the `*.eyetek.io` certificate, the `Astro_S3` CloudFront Function
([`cloudfront-url-rewrite.js`](cloudfront-url-rewrite.js)), and Route 53
alias records (A and AAAA) in the `eyetek.io` hosted zone.


## Deploying

With the **Site** workflow ([`.github/workflows/site.yml`](../../.github/workflows/site.yml)):
Actions > Site > Run workflow, pick the branch or tag under "Use workflow
from", and the site to deploy to. It builds the site for that site's URL
and deploys it. With the GitHub CLI:

```bash
gh workflow run site.yml --ref dev -f site=dev.eyetek.io
gh workflow run site.yml --ref v0.10.0 -f site=eyetek.io
```

Each site is a GitHub environment (Settings > Environments) of the same
name, holding variables the workflow reads: `SITE_URL`, `SITE_BUCKET`,
`SITE_DISTRIBUTION_ID` and `AWS_ROLE_ARN`. The `eyetek.io` environment
only deploys from `main` or a `v*` tag, so the public site always shows
a release's docs; `dev.eyetek.io` takes any branch.

The workflow signs in to AWS without stored keys: GitHub's OIDC provider
(`token.actions.githubusercontent.com`, registered in IAM) issues the run
a token, and each deploy role trusts only runs of this repository in its
own environment. The token's subject names them, as
`repo:humatic@4943090/eyetek@1433569705:environment:<site>`: the
repository uses immutable subjects, which carry the owner's and the
repository's numeric IDs, so a renamed or recreated repository doesn't
inherit the roles (`gh api repos/humatic/eyetek/actions/oidc/customization/sub`
shows the prefix). Each role may only write its own bucket and invalidate
its own distribution.

By hand, from `site/`, signed in to the AWS CLI:

```bash
SITE_URL=https://eyetek.io npm run build
SITE_BUCKET=eyetek.io SITE_DISTRIBUTION_ID=E245QEF5TPPEPM npm run deploy
```

The deploy syncs `dist/` to the bucket, deleting files that are no longer
built, with cache headers: Astro's hashed assets (`/_astro/`) are
immutable, everything else revalidates. It then invalidates the whole
distribution, so the new pages show at once.

`SITE_URL` sets canonical links, the sitemap and `robots.txt`
(`src/pages/robots.txt.ts`): only a build for `https://eyetek.io` may be
indexed; any other asks crawlers to stay away.


## Setting up another site

What each site above is, to repeat it (by hand, or with whatever
infrastructure tool you prefer):

1. **An S3 bucket**, private (Block Public Access on), with no website
   hosting: CloudFront reads it through an origin access control (OAC).
2. **A certificate** for the site's name in AWS Certificate Manager, in
   `us-east-1` (CloudFront requires that region), validated through DNS.
   The existing `eyetek.io` certificate covers `*.eyetek.io`.
3. **A CloudFront distribution** with:
    - The bucket as its origin, with its own OAC, and a bucket policy
      allowing `s3:GetObject` to the CloudFront service principal for that
      distribution's ARN only.
    - Default root object `index.html`.
    - The default behavior: redirect HTTP to HTTPS, GET and HEAD only,
      compression on, the `CachingOptimized` cache policy.
    - The CloudFront Function in
      [`cloudfront-url-rewrite.js`](cloudfront-url-rewrite.js) as the
      behavior's **viewer request** function (runtime `cloudfront-js-2.0`),
      so that `/docs/faq/` finds `/docs/faq/index.html`.
    - A custom error response: HTTP 403 (what S3 returns for a missing key
      through an OAC) to `/404.html` with response code 404, and the same
      for 404. Astro builds `404.html` from `src/pages/404.astro`.
    - The alternate domain name and the certificate.
    - The managed `SecurityHeadersPolicy` response headers policy.
4. **DNS**: Route 53 alias records (A and AAAA) from the site's name to
   the distribution.
5. **Deploying**: an IAM role trusting the GitHub OIDC provider for
   `repo:humatic@4943090/eyetek@1433569705:environment:<site>` (the
   subject above), allowed `s3:ListBucket` on
   the bucket, `s3:PutObject` and `s3:DeleteObject` on its objects, and
   `cloudfront:CreateInvalidation` and `cloudfront:GetInvalidation` on the
   distribution. Then a GitHub environment named after the site, with the
   four variables above, and the site added to the workflow's `site`
   choices.

`dev.eyetek.io` is also on a CloudFront flat-rate pricing plan, which
comes with its web application firewall (WAF). A plan is chosen in the
CloudFront console (the distribution's pricing plan), not with the CLI.
