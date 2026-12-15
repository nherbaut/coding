import test from "node:test";
import assert from "node:assert/strict";
import { readCodebookResponse } from "./codebook-response.js";
const payload = { revision: 3, codebook: {version: 1, codes: [], bibliography: {keep: true}}, referenced: [] };

test("accepts a complete state without rewriting book metadata", async () => {
  assert.deepEqual(await readCodebookResponse(Response.json(payload)), payload);
});
test("an empty 401 explains how to renew sign-in", async () => {
  await assert.rejects(readCodebookResponse(new Response("", {status: 401})), e =>
    e.authenticationRequired === true && e.status === 401 && /another tab/.test(e.message));
});
test("empty and HTML 403 responses explain security or access restrictions", async () => {
  for (const body of ["", "<html>Forbidden</html>"])
    await assert.rejects(readCodebookResponse(new Response(body, {status: 403})), e =>
      !e.authenticationRequired && e.status === 403 && /security check/.test(e.message) && !/html/.test(e.message));
});
test("redirected HTML login page is not treated as a saved codebook", async () => {
  const response = new Response("<html>Sign in</html>");
  Object.defineProperty(response, "redirected", { value: true });
  await assert.rejects(readCodebookResponse(response), e => e.authenticationRequired && /Sign-in/.test(e.message));
});
test("JSON validation and conflict messages remain actionable", async () => {
  for (const status of [400, 409]) {
    await assert.rejects(readCodebookResponse(Response.json({error: "Shared codebook changed"}, {status})), /Shared codebook changed/);
  }
});
test("empty proxy and request-size errors include HTTP status without echoing HTML", async () => {
  for (const status of [413, 502, 503, 504]) {
    await assert.rejects(readCodebookResponse(new Response("", {status})), e =>
      e.status === status && e.message.includes(`HTTP ${status}`) && !/JSON/.test(e.message));
  }
});
test("empty, malformed and incomplete successful responses cannot replace a draft", async () => {
  for (const body of ["", "{", "{}", '{"revision": 4}', JSON.stringify({...payload, referenced: undefined})])
    await assert.rejects(readCodebookResponse(new Response(body)), /could not be confirmed/);
});
