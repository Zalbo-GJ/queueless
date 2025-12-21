import { test } from "@playwright/test";

/**
 * Makes every test in the file a fresh visitor: the local stack trusts this header for the
 * client IP (docker-compose QL_CLIENT_IP_HEADER), so rate limits and the 1-sandbox-per-IP cap
 * don't carry over between tests or runs.
 */
export function asFreshVisitor() {
  test.use({ extraHTTPHeaders: { "X-Test-Client-IP": `e2e-${Date.now()}-${Math.random().toString(36).slice(2)}` } });
}
