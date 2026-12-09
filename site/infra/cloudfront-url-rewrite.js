// CloudFront Function (viewer request) for the site's S3 origin.
//
// Astro writes each page as a folder with an index.html (/docs/faq/ is
// /docs/faq/index.html). S3 through CloudFront doesn't serve index.html
// for folders, so this maps "/docs/faq/" and "/docs/faq" to it. Requests
// for files (anything with an extension) pass through unchanged.
//
// Create it in the CloudFront console (Functions, runtime cloudfront-js-2.0),
// publish it, and associate it with the distribution's default behavior
// as the viewer request function. See README.md here.

function handler(event) {
    var request = event.request;
    var uri = request.uri;
    if (uri.endsWith('/')) {
        request.uri = uri + 'index.html';
    } else if (!uri.split('/').pop().includes('.')) {
        request.uri = uri + '/index.html';
    }
    return request;
}
