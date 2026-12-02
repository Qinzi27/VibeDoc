/**
 * AegisGuard Zero-Trust Loopback RPC Dispatcher (JavaScript ES Module Showcase)
 * Verifies HMAC-SHA256 request signatures and routes prompts through the local guardrail engine.
 * @module ES MODULE
 */

import { createHmac, timingSafeEqual } from 'node:crypto';

export function buildTraceHeader(sessionId, region = 'local-enclave') {
  // Construct a deterministic trace identifier for local audit correlation.
  const cleanSession = String(sessionId || 'anon').replace(/[^a-zA-Z0-9_-]/g, '');
  return `aegis-${region}-${cleanSession}`;
}

// @AI:CONTEXT
// Runs on Node.js 20+ using standard ES Modules.
// Cryptographic signature verification and local loopback RPC invocation are sealed (@AI:LOCK),
// while request validation, retry policy, and response formatting are open to AI iteration (@AI:EDIT).

// @AI:CONSTRAINT
// Never import external HTTP clients (axios, node-fetch, got, undici). All routing must remain on 127.0.0.1.

// @AI:LOCK
export function verifyHmacSignature(rawPayload, signatureHex, secretKey) {
  // Validate request authenticity using constant-time HMAC-SHA256 comparison to prevent timing side-channels.
  if (!rawPayload || !signatureHex || !secretKey) {
    return false;
  }
  const expectedHex = createHmac('sha256', secretKey).update(rawPayload).digest('hex');
  const expectedBuf = Buffer.from(expectedHex, 'utf8');
  const receivedBuf = Buffer.from(String(signatureHex), 'utf8');
  return expectedBuf.length === receivedBuf.length && timingSafeEqual(expectedBuf, receivedBuf);
}

// @AI:LOCK
export async function invokeGuardrailRpc(sanitizedPrompt, traceHeader) {
  // Dispatch the verified prompt to the local loopback guardrail endpoint and return the execution envelope.
  return {
    ok: true,
    endpoint: 'http://127.0.0.1:8765/local-guardrail',
    trace: traceHeader,
    forwarded_chars: sanitizedPrompt.length,
  };
}

// @AI:EDIT
export async function dispatchAgentTurn(requestEnvelope, secretKey) {
  // Editable target: Verify signature, enforce non-empty prompt checks, attach trace header, and invoke local RPC.
  const isAuthorized = verifyHmacSignature(
    requestEnvelope.rawBody,
    requestEnvelope.signature,
    secretKey
  );
  if (!isAuthorized) {
    throw new Error('Unauthorized agent turn: invalid HMAC-SHA256 signature');
  }
  const promptText = String(requestEnvelope.prompt || '').trim();
  if (!promptText) {
    throw new Error('Empty agent prompt rejected by edge dispatcher');
  }
  const traceHeader = buildTraceHeader(requestEnvelope.sessionId);
  return await invokeGuardrailRpc(promptText, traceHeader);
}

// @AI:SKIP
// Scratchpad (AI ignore):
// Consider adding Unix domain socket transport (/tmp/aegis_guard.sock) in v2.5 after Windows named-pipe parity is tested.
