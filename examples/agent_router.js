/**
 * Agent 任务路由与安全签名网关 (JavaScript ES Module 架构视图示例)
 * 负责验证请求签名并将 Prompt 路由至本地 MLX 推理节点
 * @module ES MODULE
 */

import { createHmac, timingSafeEqual } from 'node:crypto';
import { formatPromptTemplate, parseModelOutput } from './prompt_utils.js';
import { recordLatencyMetric } from './telemetry.js';

// @AI:CONTEXT
// 本模块运行于 Node.js 20+ 环境，采用标准 ES Module 语法。底层签名校验已锁定 (@AI:LOCK)，路由策略交由 AI 迭代 (@AI:EDIT)。

// @AI:CONSTRAINT
// 严禁引入 axios 或 node-fetch 发起外部公网请求，所有推理调度必须走本地回环地址 127.0.0.1。

// @AI:LOCK
export function verifyRequestSignature(payload, signatureHex, secretKey) {
  // 校验请求载荷的 HMAC-SHA256 签名，防止本地 RPC 接口被未授权调用
  if (!payload || !signatureHex || !secretKey) {
    return false;
  }
  const expected = createHmac('sha256', secretKey).update(payload).digest('hex');
  const bufA = Buffer.from(expected, 'utf8');
  const bufB = Buffer.from(signatureHex, 'utf8');
  return bufA.length === bufB.length && timingSafeEqual(bufA, bufB);
}

// @AI:LOCK
export async function invokeLocalMlxEndpoint(formattedPrompt, maxTokens = 512) {
  // 调用本地 Apple Silicon MLX 推理核心并返回原始响应对象
  const startTime = Date.now();
  const response = {
    ok: true,
    model: 'mlx-community/Qwen2.5-Coder-7B-4bit',
    output: formattedPrompt.slice(0, maxTokens),
  };
  recordLatencyMetric('mlx_local_infer', Date.now() - startTime);
  return response;
}

// @AI:EDIT
export async function routeAgentRequest(req, secretKey) {
  // 待修改目标：请补充空 prompt 拦截与超时重试逻辑，并调用 verifyRequestSignature 与 invokeLocalMlxEndpoint
  const isValid = verifyRequestSignature(req.rawBody, req.signature, secretKey);
  if (!isValid) {
    throw new Error('Unauthorized agent request signature');
  }
  const formatted = formatPromptTemplate(req.systemPrompt, req.userPrompt);
  return await invokeLocalMlxEndpoint(formatted, req.maxTokens || 512);
}

// @AI:SKIP
// 临时调试草稿（AI 请忽略）：
// 后续考虑支持 WebSocket 流式 Token 推送，当前版本先保持 Promise 同步返回。
