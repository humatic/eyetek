# Hosting the site on S3 and CloudFront

The site is static files, built into `dist/` by `npm run build` and copied
to an S3 bucket by `npm run deploy` ([`scripts/deploy.sh`](../scripts/deploy.sh)).
CloudFront serves the bucket over HTTPS at the site's name. This is what
to set up once, by hand or with whatever infrastructure tool you prefer,
for `dev.eyetek.io` (and later `eyetek.io`).

1. **An S3 bucket**, private (Block Public Access on), with no website
   hosting: CloudFront reads it through an origin access control (OAC).
   Its name doesn't matter to the site; `SITE_BUCKET` names it to the
   deploy script.
2. **A certificate** for the site's name in AWS Certificate Manager, in
   `us-east-1` (CloudFront requires that region), validated through DNS.
3. **A CloudFront distribution** with:
    - The bucket as its origin, with an OAC, and the bucket policy
      CloudFront offers to copy for it.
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
    - The alternate domain name (`dev.eyetek.io`) and the certificate.
    - Security headers, if wanted: the managed `SecurityHeadersPolicy`
      response headers policy works as is.
4. **DNS**: an alias (Route 53) or CNAME record from the site's name to
   the distribution's domain.

Then, from `site/`:

```bash
npm run build
SITE_BUCKET=<bucket> SITE_DISTRIBUTION_ID=<id> npm run deploy
```

The deploy syncs `dist/` to the bucket, deleting files that are no longer
built, with cache headers: Astro's hashed assets (`/_astro/`) are
immutable, everything else revalidates. It then invalidates the whole
distribution, so the new pages show at once.

Build for a different name with `SITE_URL`, which sets canonical links and
the sitemap: `SITE_URL=https://eyetek.io npm run build`. Update
`public/robots.txt`'s sitemap line to match.
