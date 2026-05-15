/**
 * Copilot Orchestrator — Node HTTP server that bridges Streamlit ↔ Copilot SDK.
 *
 * Endpoints:
 *   POST /analyze   — Run an RCA investigation (SSE stream)
 *   GET  /preflight — Connection health checks
 *   GET  /skills    — List available skills
 *   POST /feedback  — Capture user feedback
 *   POST /post-rca  — Post RCA to ServiceNow (authorized)
 *   GET  /health    — Orchestrator health
 *
 * Run: node scripts/copilot_orchestrator.mjs
 */

import http from "node:http";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import crypto from "node:crypto";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PROJECT_ROOT = path.resolve(__dirname, "..");

// ---------------------------------------------------------------------------
// Config
// ---------------------------------------------------------------------------

let CONFIG;
try {
  const yamlText = await fs.readFile(
    path.join(PROJECT_ROOT, "config.yaml"),
    "utf-8"
  );
  // Simple YAML parser for our flat-ish config (avoids npm dep in minimal build)
  // In production use the 'yaml' package
  try {
    const yaml = await import("yaml");
    CONFIG = yaml.parse(yamlText);
  } catch {
    console.error("FATAL: yaml package is required. Run: npm install yaml");
    process.exit(1);
  }
} catch (e) {
  console.error("[orchestrator] Failed to load config.yaml:", e.message);
  process.exit(1);
}

const HOST = CONFIG.orchestrator?.host || "127.0.0.1";
const PORT = CONFIG.orchestrator?.port || 3100;
const VALIDATOR_PORT = CONFIG.orchestrator?.validator_port || 3101;

// ---------------------------------------------------------------------------
// Keyring helper (reads from OS keyring via keytar, falls back to env)
// ---------------------------------------------------------------------------

let keytar;
try {
  keytar = await import("keytar");
} catch {
  keytar = null;
  console.warn("[orchestrator] keytar not available — using env vars only for secrets");
}

const KEYRING_SERVICE = "rca_agent_ghcp";

async function resolveEnvValue(key, fallback = "") {
  const fromEnv = process.env[key];
  if (fromEnv && fromEnv !== "USE_KEYRING") return fromEnv;
  if (keytar) {
    try {
      const fromKeyring = await keytar.default.getPassword(KEYRING_SERVICE, key);
      if (fromKeyring) return fromKeyring;
    } catch {}
  }
  return fallback;
}

// ---------------------------------------------------------------------------
// MCP server config builder
// ---------------------------------------------------------------------------

async function buildMcpServers(universe) {
  const result = [];
  const servers = CONFIG.mcp_servers || {};
  for (const [name, cfg] of Object.entries(servers)) {
    const resolvedEnv = {};
    for (const [k, v] of Object.entries(cfg.env || {})) {
      if (typeof v === "string" && v.startsWith("${") && v.endsWith("}")) {
        const refKey = v.slice(2, -1);
        resolvedEnv[k] = await resolveEnvValue(refKey, "");
      } else {
        resolvedEnv[k] = v;
      }
    }
    // Pass MOCK_MODE through if set
    if (process.env.MOCK_MODE) {
      resolvedEnv.MOCK_MODE = process.env.MOCK_MODE;
    }
    // Pass UNIVERSE so MCP servers know which collections to use
    if (universe) {
      resolvedEnv.UNIVERSE = universe;
    }
    result.push({
      name,
      command: cfg.command,
      args: cfg.args,
      env: { ...process.env, ...resolvedEnv },
      cwd: PROJECT_ROOT,
    });
  }
  return result;
}

// ---------------------------------------------------------------------------
// System prompt builder
// ---------------------------------------------------------------------------

async function loadGuidanceYaml(filename) {
  try {
    const text = await fs.readFile(
      path.join(PROJECT_ROOT, "agent", "guidance", filename),
      "utf-8"
    );
    try {
      const yamlMod = await import("yaml");
      return yamlMod.parse(text);
    } catch {
      return {};
    }
  } catch {
    return {};
  }
}

async function buildSystemPrompt(skillNames) {
  let basePrompt;
  try {
    basePrompt = await fs.readFile(
      path.join(PROJECT_ROOT, "agent", "prompts", "base_system.md"),
      "utf-8"
    );
  } catch {
    throw new Error("base_system.md not found — cannot start without system prompt");
  }

  // Inject behavioral instructions from guidance config
  const profile = await loadGuidanceYaml("agent_profile.yaml");
  const behavioral = profile.behavioral_instructions || "";
  if (behavioral) {
    basePrompt += `\n\n## Behavioral Instructions\n\n${behavioral}`;
  }

  // Inject investigation guidance (application context, known errors, etc.)
  const investigation = await loadGuidanceYaml("investigation.yaml");
  const appCtx = investigation.application || {};
  if (appCtx.name) {
    basePrompt += `\n\n## Application Context\n\nTarget application: ${appCtx.name}`;
    if (appCtx.full_name) basePrompt += ` (${appCtx.full_name})`;
    if (appCtx.description) basePrompt += `\nDescription: ${appCtx.description}`;
    if (appCtx.tech_stack?.length) {
      basePrompt += `\nTech stack: ${appCtx.tech_stack.join(", ")}`;
    }
  }

  const errorPatterns = investigation.known_error_patterns || [];
  if (errorPatterns.length) {
    basePrompt += "\n\n## Known Error Patterns\n";
    for (const ep of errorPatterns) {
      basePrompt += `\n- \`${ep.pattern}\` → ${ep.category}: ${ep.guidance}`;
    }
  }

  // Inject prompt library templates if available
  try {
    const promptLibDir = path.join(PROJECT_ROOT, "agent", "prompts", "library");
    const promptFiles = await fs.readdir(promptLibDir).catch(() => []);
    for (const pf of promptFiles) {
      if (!pf.endsWith(".yaml")) continue;
      try {
        const text = await fs.readFile(path.join(promptLibDir, pf), "utf-8");
        const yamlMod = await import("yaml");
        const tmpl = yamlMod.parse(text);
        if (tmpl.inject_into_system_prompt && tmpl.content) {
          basePrompt += `\n\n## ${tmpl.name || pf.replace(".yaml", "")}\n\n${tmpl.content}`;
        }
      } catch {}
    }
  } catch {}

  // Append skill content
  let skillContent = "";
  const skillsDir = CONFIG.skills?.directory || "./skills";
  for (const name of skillNames) {
    const filePath = path.join(PROJECT_ROOT, skillsDir, `${name}.md`);
    try {
      const md = await fs.readFile(filePath, "utf-8");
      const stripped = md.replace(/^---[\s\S]*?---\n?/, "");
      skillContent += `\n\n## Skill: ${name}\n\n${stripped}`;
    } catch {
      console.warn(`[orchestrator] Skill not found: ${name}`);
    }
  }

  return basePrompt + skillContent;
}

// ---------------------------------------------------------------------------
// RCA validation (calls Python validator or does inline check)
// ---------------------------------------------------------------------------

async function validateRCA(args, traceId) {
  // Try Python validator first
  try {
    const resp = await fetch(`http://127.0.0.1:${VALIDATOR_PORT}/validate-rca`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rca: args, trace_id: traceId }),
    });
    return await resp.json();
  } catch {
    // Fallback: basic inline validation
    const issues = [];
    if (!args.incident_id) issues.push("incident_id is required");
    if (!args.summary) issues.push("summary is required");
    if (!args.trigger_event) issues.push("trigger_event is required");
    if (!args.immediate_cause) issues.push("immediate_cause is required");
    if (!args.root_cause) issues.push("root_cause is required");
    if (!args.confidence && args.confidence !== 0)
      issues.push("confidence is required (0.0 to 1.0)");
    if (
      !args.trigger_evidence ||
      !Array.isArray(args.trigger_evidence) ||
      args.trigger_evidence.length === 0
    )
      issues.push("trigger_evidence requires at least 1 entry");
    if (
      !args.remediation_actions ||
      !Array.isArray(args.remediation_actions) ||
      args.remediation_actions.length === 0
    )
      issues.push("remediation_actions requires at least 1 entry");

    return issues.length > 0
      ? { ok: false, issues }
      : { ok: true };
  }
}

// ---------------------------------------------------------------------------
// Confidence overrides (inline Node implementation)
// ---------------------------------------------------------------------------

function applyConfidenceOverrides(rca, auditEntry) {
  const applied = [];
  let conf = rca.confidence || 0;
  const rules = CONFIG.rca?.confidence_overrides || [];
  const toolNames = (auditEntry.tool_calls || []).map((t) => t.name || "");

  const totalEvidence =
    (rca.trigger_evidence?.length || 0) +
    (rca.immediate_cause_evidence?.length || 0) +
    (rca.root_cause_evidence?.length || 0);

  for (const rule of rules) {
    const cap = rule.cap ?? 1.0;
    let matched = false;
    let reason = rule.reason || rule.rule;

    switch (rule.rule) {
      case "evidence_count_lt_3": {
        const threshold = rule.threshold ?? 3;
        if (totalEvidence < threshold && conf > cap) {
          reason = `Only ${totalEvidence} evidence citations across all causes`;
          matched = true;
        }
        break;
      }
      case "cause_similarity_high": {
        if (rca.immediate_cause && rca.root_cause) {
          const a = new Set(rca.immediate_cause.toLowerCase().split(/\s+/));
          const b = new Set(rca.root_cause.toLowerCase().split(/\s+/));
          const intersection = [...a].filter((x) => b.has(x)).length;
          const union = new Set([...a, ...b]).size;
          const sim = union > 0 ? intersection / union : 0;
          const jaccardThreshold = rule.jaccard_threshold ?? 0.7;
          if (sim > jaccardThreshold && conf > cap) {
            reason = `Immediate cause and root cause word similarity ${sim.toFixed(2)}`;
            matched = true;
          }
        }
        break;
      }
      case "no_knowledge_gaps_high_confidence": {
        const confThreshold = rule.confidence_threshold ?? 0.9;
        if (
          rca.confidence > confThreshold &&
          (!rca.knowledge_gaps || rca.knowledge_gaps.length === 0) &&
          conf > cap
        ) {
          matched = true;
        }
        break;
      }
      case "no_past_incident_search": {
        const searchedPast = toolNames.some(
          (t) =>
            t.includes("search_past_incidents") ||
            t.includes("search_problems") ||
            t.includes("search_kb")
        );
        if (!searchedPast && conf > cap) {
          matched = true;
        }
        break;
      }
      case "no_change_search": {
        const searchedChanges = toolNames.some((t) => t.includes("search_changes"));
        if (!searchedChanges && conf > cap) {
          matched = true;
        }
        break;
      }
      case "no_vendor_docs_search": {
        const searchedVendor = toolNames.some(
          (t) => t.includes("knowledge_search") || t.includes("vendor_docs")
        );
        if (!searchedVendor && conf > cap) {
          matched = true;
        }
        break;
      }
      case "no_feedback_search": {
        const searchedFeedback = toolNames.some(
          (t) => t.includes("knowledge_search") || t.includes("feedback_runbook")
        );
        if (!searchedFeedback && conf > cap) {
          matched = true;
        }
        break;
      }
      case "single_hypothesis": {
        const minHypotheses = rule.min_hypotheses ?? 2;
        const hypotheses = rca.hypotheses_considered || [];
        if (hypotheses.length < minHypotheses && conf > cap) {
          matched = true;
        }
        break;
      }
      default:
        console.warn(`[orchestrator] Unknown confidence override rule: ${rule.rule}`);
    }

    if (matched) {
      applied.push({ rule: rule.rule, raw: conf, cap, reason });
      conf = cap;
    }
  }

  return { ...rca, confidence: conf, applied_overrides: applied };
}

// ---------------------------------------------------------------------------
// Skills listing
// ---------------------------------------------------------------------------

async function listSkills() {
  const skillsDir = path.join(
    PROJECT_ROOT,
    CONFIG.skills?.directory || "./skills"
  );
  const files = await fs.readdir(skillsDir).catch(() => []);
  const skills = [];

  for (const file of files) {
    if (!file.endsWith(".md")) continue;
    const content = await fs.readFile(path.join(skillsDir, file), "utf-8");
    const fmMatch = content.match(/^---\n([\s\S]*?)\n---/);
    if (!fmMatch) continue;

    // Simple frontmatter parser
    const fm = {};
    for (const line of fmMatch[1].split("\n")) {
      const [key, ...rest] = line.split(":");
      if (key && rest.length) {
        let val = rest.join(":").trim();
        // Parse arrays
        if (val.startsWith("[")) {
          try {
            val = JSON.parse(val.replace(/'/g, '"'));
          } catch {
            val = val
              .replace(/[\[\]"]/g, "")
              .split(",")
              .map((s) => s.trim());
          }
        }
        // Parse booleans
        if (val === "true") val = true;
        if (val === "false") val = false;
        fm[key.trim()] = val;
      }
    }

    skills.push({
      name: fm.name || file.replace(".md", ""),
      description: fm.description || "",
      triggers: fm.triggers || [],
      universe: fm.universe || [],
      version: fm.version || 1,
      auto_load: fm.auto_load || false,
    });
  }

  return skills;
}

// ---------------------------------------------------------------------------
// Audit log (simple JSONL append)
// ---------------------------------------------------------------------------

const PII_PATTERNS = (CONFIG.audit?.pii_scrub_patterns || []).map((p) => new RegExp(p, "g"));

function scrubPii(text) {
  let result = text;
  for (const pattern of PII_PATTERNS) {
    result = result.replace(pattern, "[REDACTED]");
  }
  return result;
}

async function writeAuditEntry(entry) {
  const dir = path.join(PROJECT_ROOT, CONFIG.audit?.directory || "./logs/audit");
  await fs.mkdir(dir, { recursive: true });
  const today = new Date().toISOString().slice(0, 10);
  const file = path.join(dir, `${today}.jsonl`);
  const raw = JSON.stringify(entry);
  const scrubbed = scrubPii(raw);
  await fs.appendFile(file, scrubbed + "\n");
}

// ---------------------------------------------------------------------------
// HTTP helpers
// ---------------------------------------------------------------------------

const ALLOWED_ORIGIN = `http://127.0.0.1:${CONFIG.ui?.port || 8501}`;

function jsonResponse(res, status, body) {
  res.writeHead(status, {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
  });
  res.end(JSON.stringify(body));
}

const MAX_BODY_BYTES = 1_048_576; // 1 MB

function readBody(req) {
  return new Promise((resolve, reject) => {
    let data = "";
    let bytes = 0;
    req.on("data", (chunk) => {
      bytes += chunk.length;
      if (bytes > MAX_BODY_BYTES) {
        req.destroy();
        reject(new Error("Request body too large"));
        return;
      }
      data += chunk;
    });
    req.on("end", () => resolve(data));
    req.on("error", reject);
  });
}

// ---------------------------------------------------------------------------
// /analyze handler (SSE)
// ---------------------------------------------------------------------------

async function handleAnalyze(req, res) {
  let body;
  try {
    body = JSON.parse(await readBody(req));
  } catch {
    return jsonResponse(res, 400, { ok: false, message: "Invalid JSON" });
  }
  const {
    incident_id,
    skills = [],
    universe: rawUniverseAnalyze,
  } = body;
  let universe = rawUniverseAnalyze;
  if (!universe) {
    if (!CONFIG.default_universe) {
      console.error("[orchestrator] default_universe not set in config.yaml — using first universe key");
    }
    universe = CONFIG.default_universe || Object.keys(CONFIG.universes || {})[0] || "legacy";
  }

  // Check universe capabilities
  const univConfig = CONFIG.universes?.[universe];
  if (univConfig && univConfig.capabilities?.rca === false) {
    jsonResponse(res, 403, {
      ok: false,
      message: `RCA not available for universe '${universe}'. Use this universe for knowledge maintenance only.`,
    });
    return;
  }

  // SSE headers
  res.writeHead(200, {
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-cache",
    Connection: "keep-alive",
    "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
  });

  const traceId = crypto.randomUUID();
  const sse = (event, data) =>
    res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);

  // Filter auto_load skills by universe: read each skill's YAML frontmatter
  // and skip skills whose "universe" field doesn't include the current universe.
  const autoLoadCandidates = CONFIG.skills?.auto_load || [];
  const filteredAutoLoad = [];
  const skillsDir = CONFIG.skills?.directory || "./skills";
  for (const skillName of autoLoadCandidates) {
    const filePath = path.join(PROJECT_ROOT, skillsDir, `${skillName}.md`);
    try {
      const content = await fs.readFile(filePath, "utf-8");
      const fmMatch = content.match(/^---\n([\s\S]*?)\n---/);
      if (fmMatch) {
        const universeMatch = fmMatch[1].match(/^universe:\s*\[([^\]]*)\]/m);
        if (universeMatch) {
          const universes = universeMatch[1].split(",").map((s) =>
            s.trim().replace(/['"]/g, "")
          );
          if (!universes.includes(universe)) {
            console.log(
              `[orchestrator] Skipping skill '${skillName}' — not in universe '${universe}'`
            );
            continue;
          }
        }
      }
    } catch {
      // Skill file not found — still include it so buildSystemPrompt can warn
    }
    filteredAutoLoad.push(skillName);
  }

  const skillsToLoad = [
    ...new Set([...filteredAutoLoad, ...skills]),
  ];

  sse("session_start", {
    trace_id: traceId,
    ts: new Date().toISOString(),
    skills_loaded: skillsToLoad,
  });

  const auditEntry = {
    ts: new Date().toISOString(),
    trace_id: traceId,
    incident_id,
    universe,
    skills_loaded: skillsToLoad,
    tool_calls: [],
    tokens: { prompt: 0, completion: 0, total: 0 },
    rca_output: null,
    confidence_raw: null,
    confidence_final: null,
    confidence_overrides: [],
    duration_sec: null,
  };

  let session;
  try {
    // Dynamic import of Copilot SDK
    const { CopilotClient } = await import("@github/copilot-sdk");

    const client = new CopilotClient();
    const mcpServers = await buildMcpServers(universe);
    const systemPrompt = await buildSystemPrompt(skillsToLoad);

    // Build the submit_rca tool
    const submitRcaTool = {
      name: "submit_rca",
      description:
        "Submit the final RCA. You MUST call this exactly once when your " +
        "investigation is complete. The payload must conform to the RCAOutput " +
        "schema. If the schema validator rejects your call, fix the issues and " +
        "call submit_rca again. Do not produce a final assistant message instead " +
        "of calling this tool.",
      parameters: {
        type: "object",
        properties: {
          incident_id: { type: "string" },
          generated_at: { type: "string" },
          universe: { type: "string" },
          skills_loaded: { type: "array", items: { type: "string" } },
          model: { type: "string" },
          summary: { type: "string", maxLength: 600 },
          trigger_event: { type: "string" },
          trigger_evidence: {
            type: "array",
            items: {
              type: "object",
              properties: {
                evidence_id: { type: "string" },
                source: { type: "string" },
                quote: { type: "string" },
                relevance: { type: "string" },
              },
              required: ["evidence_id", "source", "quote", "relevance"],
            },
            minItems: 1,
          },
          immediate_cause: { type: "string" },
          immediate_cause_evidence: {
            type: "array",
            items: {
              type: "object",
              properties: {
                evidence_id: { type: "string" },
                source: { type: "string" },
                quote: { type: "string" },
                relevance: { type: "string" },
              },
              required: ["evidence_id", "source", "quote", "relevance"],
            },
            minItems: 1,
          },
          root_cause: { type: "string" },
          root_cause_evidence: {
            type: "array",
            items: {
              type: "object",
              properties: {
                evidence_id: { type: "string" },
                source: { type: "string" },
                quote: { type: "string" },
                relevance: { type: "string" },
              },
              required: ["evidence_id", "source", "quote", "relevance"],
            },
            minItems: 1,
          },
          contributing_factors: { type: "array", items: { type: "string" } },
          hypotheses_considered: {
            type: "array",
            items: {
              type: "object",
              properties: {
                hypothesis: { type: "string" },
                supporting_evidence: { type: "array" },
                refuting_evidence: { type: "array" },
                verdict: {
                  type: "string",
                  enum: ["accepted", "rejected", "inconclusive"],
                },
                rationale: { type: "string" },
              },
              required: ["hypothesis", "verdict", "rationale"],
            },
            minItems: 1,
          },
          confidence: { type: "number", minimum: 0, maximum: 1 },
          confidence_rationale: { type: "string" },
          knowledge_gaps: { type: "array", items: { type: "string" } },
          similar_past_incidents: { type: "array" },
          remediation_actions: {
            type: "array",
            items: {
              type: "object",
              properties: {
                action: { type: "string" },
                type: { type: "string", enum: ["tactical", "strategic"] },
                rationale: { type: "string" },
                suggested_owner: { type: "string" },
              },
              required: ["action", "type", "rationale"],
            },
            minItems: 1,
          },
        },
        required: [
          "incident_id",
          "summary",
          "trigger_event",
          "trigger_evidence",
          "immediate_cause",
          "immediate_cause_evidence",
          "root_cause",
          "root_cause_evidence",
          "hypotheses_considered",
          "confidence",
          "confidence_rationale",
          "remediation_actions",
        ],
      },
      handler: async (args) => {
        const validation = await validateRCA(args, traceId);
        if (!validation.ok) {
          return {
            isError: true,
            content: JSON.stringify({
              error: "validation_failed",
              issues: validation.issues,
              hint: "Fix the issues and call submit_rca again.",
            }),
          };
        }

        const finalRca = applyConfidenceOverrides(args, auditEntry);
        auditEntry.rca_output = finalRca;
        auditEntry.confidence_raw = args.confidence;
        auditEntry.confidence_final = finalRca.confidence;
        auditEntry.confidence_overrides = finalRca.applied_overrides;

        sse("rca_complete", {
          trace_id: traceId,
          rca: finalRca,
          confidence_overrides: finalRca.applied_overrides,
        });
        return {
          content: JSON.stringify({
            accepted: true,
            final_confidence: finalRca.confidence,
          }),
        };
      },
    };

    const allowedPerms = new Set(["read", "search", "query", "write"]);
    session = await client.createSession({
      model: CONFIG.llm?.model || "gpt-4.1",
      systemPrompt,
      mcpServers,
      tools: [submitRcaTool],
      onPermissionRequest: (perm) => allowedPerms.has(perm?.type),
    });

    // Event subscriptions
    session.on("tool.execution_start", (e) => {
      const call = {
        name: e.data?.toolName || e.data?.name || "unknown",
        args: e.data?.args || {},
        started_at: Date.now(),
      };
      auditEntry.tool_calls.push(call);
      sse("tool_call", {
        tool: call.name,
        args: call.args,
        call_id: e.data?.callId || "",
      });
    });

    session.on("tool.execution_complete", (e) => {
      const call = auditEntry.tool_calls[auditEntry.tool_calls.length - 1];
      if (call) {
        call.duration_ms = Date.now() - call.started_at;
        call.ok = !e.data?.isError;
      }
      sse("tool_result", {
        call_id: e.data?.callId || "",
        ok: !e.data?.isError,
        duration_ms: call?.duration_ms,
        preview: typeof e.data?.result === "string"
          ? e.data.result.slice(0, 200)
          : "",
      });
    });

    session.on("assistant.message_delta", (e) => {
      sse("assistant_delta", { delta: e.data?.deltaContent || "" });
    });

    session.on("assistant.usage", (e) => {
      if (e.data) auditEntry.tokens = e.data;
    });

    session.on("session.error", (e) => {
      sse("error", {
        message: e.data?.message || "Unknown error",
        actionable_hint: e.data?.hint || "Check orchestrator logs",
      });
    });

    // Send the prompt — template from guidance or default
    const promptTemplate = profile.analysis_prompt_template ||
      "Analyze incident {incident_id}. Universe: {universe}. Follow the canonical_investigation skill. End by calling submit_rca with a complete structured payload.";
    const prompt = promptTemplate
      .replace("{incident_id}", incident_id)
      .replace("{universe}", universe);
    await session.sendAndWait({ prompt });

    const durationSec =
      (Date.now() - new Date(auditEntry.ts).getTime()) / 1000;
    auditEntry.duration_sec = durationSec;

    sse("session_end", {
      duration_sec: durationSec,
      token_usage: auditEntry.tokens,
    });
  } catch (err) {
    console.error("[orchestrator] analyze error:", err);
    sse("error", {
      message: err.message,
      actionable_hint: err.message.includes("auth")
        ? "Run: copilot auth login"
        : "Check orchestrator logs",
    });
  } finally {
    if (session) {
      try {
        await session.close?.();
      } catch {}
    }
    await writeAuditEntry(auditEntry);
    res.end();
  }
}

// ---------------------------------------------------------------------------
// /ask handler (SSE) — general questions, no submit_rca tool
// ---------------------------------------------------------------------------

async function handleAsk(req, res) {
  let body;
  try {
    body = JSON.parse(await readBody(req));
  } catch {
    return jsonResponse(res, 400, { ok: false, message: "Invalid JSON" });
  }
  const {
    question = "",
    universe: rawUniverse,
    intent = "general",
    skills = [],
  } = body;
  let universe = rawUniverse;
  if (!universe) {
    if (!CONFIG.default_universe) {
      console.error("[orchestrator] default_universe not set in config.yaml — using first universe key");
    }
    universe = CONFIG.default_universe || Object.keys(CONFIG.universes || {})[0] || "legacy";
  }

  if (!question.trim()) {
    return jsonResponse(res, 400, { ok: false, message: "question is required" });
  }

  // Intent-specific prompt hints
  const INTENT_HINTS = {
    knowledge:
      "The user is asking a knowledge/documentation question. " +
      "You MUST search the knowledge base using BOTH of these calls before answering:\n" +
      "1. knowledge_search(query, sources=['vendor_docs']) — official documentation\n" +
      "2. knowledge_search(query, sources=['feedback_runbook']) — verified RCAs from past investigations\n" +
      "Base your answer on retrieved documents, not your training data. " +
      "If no relevant documents are found, say so explicitly. " +
      "If results from feedback_runbook are found, note that these were human-verified.",
    health:
      "The user is asking about infrastructure health. " +
      "You MUST use the available metrics tools (get_metrics, search) to gather real data. " +
      "Provide specific numbers and thresholds in your answer. " +
      "Do NOT guess metrics — always query first.",
    failure:
      "The user is describing a failure or error. " +
      "You MUST search for similar past incidents and verified RCAs before answering:\n" +
      "1. snow_mcp/search_past_incidents(text) — similar past incidents\n" +
      "2. knowledge_search(query, sources=['feedback_runbook']) — past verified RCAs\n" +
      "3. snow_mcp/search_changes(query) — recent changes that might be related\n" +
      "Think step-by-step: gather evidence, then form hypotheses, then conclude.",
    general: "",
  };
  const intentHint = INTENT_HINTS[intent] || "";

  // SSE headers
  res.writeHead(200, {
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-cache",
    Connection: "keep-alive",
    "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
  });

  const traceId = crypto.randomUUID();
  const sse = (event, data) =>
    res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);

  sse("session_start", {
    trace_id: traceId,
    ts: new Date().toISOString(),
    mode: "ask",
  });

  // Load auto-load skills filtered by universe (same logic as /analyze)
  const autoLoadCandidates = CONFIG.skills?.auto_load || [];
  const filteredAutoLoad = [];
  const skillsDir = CONFIG.skills?.directory || "./skills";
  for (const skillName of autoLoadCandidates) {
    const filePath = path.join(PROJECT_ROOT, skillsDir, `${skillName}.md`);
    try {
      const content = await fs.readFile(filePath, "utf-8");
      const fmMatch = content.match(/^---\n([\s\S]*?)\n---/);
      if (fmMatch) {
        const universeMatch = fmMatch[1].match(/^universe:\s*\[([^\]]*)\]/m);
        if (universeMatch) {
          const universes = universeMatch[1].split(",").map((s) =>
            s.trim().replace(/['"]/g, "")
          );
          if (!universes.includes(universe)) continue;
        }
      }
    } catch {}
    filteredAutoLoad.push(skillName);
  }

  // Merge enforced skills from client (deduplicated)
  const skillsToLoad = [...new Set([...filteredAutoLoad, ...skills])];

  const auditEntry = {
    ts: new Date().toISOString(),
    trace_id: traceId,
    mode: "ask",
    intent,
    question: scrubPii(question),
    universe,
    skills_loaded: skillsToLoad,
    tool_calls: [],
    tokens: { prompt: 0, completion: 0, total: 0 },
    duration_sec: null,
  };

  let session;
  try {
    const { CopilotClient } = await import("@github/copilot-sdk");

    const client = new CopilotClient();
    const mcpServers = await buildMcpServers(universe);
    const systemPrompt = await buildSystemPrompt(skillsToLoad);

    const allowedPermissions = new Set(["read", "search", "query"]);
    session = await client.createSession({
      model: CONFIG.llm?.model || "gpt-4.1",
      systemPrompt,
      mcpServers,
      onPermissionRequest: (perm) => allowedPermissions.has(perm?.type),
    });

    session.on("tool.execution_start", (e) => {
      const call = {
        name: e.data?.toolName || e.data?.name || "unknown",
        args: e.data?.args || {},
        started_at: Date.now(),
      };
      auditEntry.tool_calls.push(call);
      sse("tool_call", {
        tool: call.name,
        args: call.args,
      });
    });

    session.on("tool.execution_complete", (e) => {
      const call = auditEntry.tool_calls[auditEntry.tool_calls.length - 1];
      if (call) {
        call.duration_ms = Date.now() - call.started_at;
        call.ok = !e.data?.isError;
      }
      sse("tool_result", {
        ok: !e.data?.isError,
        duration_ms: call?.duration_ms,
      });
    });

    session.on("assistant.message_delta", (e) => {
      sse("assistant_delta", { delta: e.data?.deltaContent || "" });
    });

    session.on("assistant.usage", (e) => {
      if (e.data) auditEntry.tokens = e.data;
    });

    session.on("session.error", (e) => {
      sse("error", {
        message: e.data?.message || "Unknown error",
      });
    });

    const fullPrompt = intentHint
      ? `[Intent: ${intent}] ${intentHint}\n\nUser question: ${question}`
      : question;
    await session.sendAndWait({ prompt: fullPrompt });

    const durationSec = (Date.now() - new Date(auditEntry.ts).getTime()) / 1000;
    auditEntry.duration_sec = durationSec;

    sse("session_end", { trace_id: traceId, duration_sec: durationSec });
  } catch (err) {
    console.error("[orchestrator] ask error:", err);
    sse("error", {
      message: err.message,
      actionable_hint: err.message.includes("auth")
        ? "Run: copilot auth login"
        : "Check orchestrator logs",
    });
  } finally {
    if (session) {
      try {
        await session.close?.();
      } catch {}
    }
    await writeAuditEntry(auditEntry);
    res.end();
  }
}

// ---------------------------------------------------------------------------
// /preflight handler
// ---------------------------------------------------------------------------

let preflightCache = null;
let preflightCacheTime = 0;

async function handlePreflight(req, res) {
  const now = Date.now();
  const cacheTtl = (CONFIG.orchestrator?.preflight_cache_sec || 60) * 1000;

  if (preflightCache && now - preflightCacheTime < cacheTtl) {
    return jsonResponse(res, 200, preflightCache);
  }

  try {
    const resp = await fetch(`http://127.0.0.1:${VALIDATOR_PORT}/preflight`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    preflightCache = await resp.json();
    preflightCacheTime = now;
    jsonResponse(res, 200, preflightCache);
  } catch (e) {
    jsonResponse(res, 500, {
      overall: "blocked",
      error: e.message,
      integrations: {},
    });
  }
}

// ---------------------------------------------------------------------------
// /feedback handler
// ---------------------------------------------------------------------------

async function handleFeedback(req, res) {
  let body;
  try {
    body = JSON.parse(await readBody(req));
  } catch {
    return jsonResponse(res, 400, { ok: false, message: "Invalid JSON" });
  }

  try {
    const resp = await fetch(`http://127.0.0.1:${VALIDATOR_PORT}/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const result = await resp.json();
    jsonResponse(res, 200, result);
  } catch (e) {
    jsonResponse(res, 500, { ok: false, message: e.message });
  }
}

// ---------------------------------------------------------------------------
// /post-rca handler
// ---------------------------------------------------------------------------

async function handlePostRca(req, res) {
  let body;
  try {
    body = JSON.parse(await readBody(req));
  } catch {
    return jsonResponse(res, 400, { ok: false, message: "Invalid JSON" });
  }
  const {
    incident_id,
    rca_payload,
    reviewer_name,
    ownership_acknowledged,
    post_as,
    trace_id,
  } = body;

  if (!ownership_acknowledged) {
    return jsonResponse(res, 400, {
      ok: false,
      message: "Ownership acknowledgment required.",
    });
  }
  if (!reviewer_name || reviewer_name.trim().length < 2) {
    return jsonResponse(res, 400, {
      ok: false,
      message: "Reviewer name required.",
    });
  }

  const minConfidence = CONFIG.post_to_snow?.min_confidence || 0.7;
  if ((rca_payload.confidence || 0) < minConfidence) {
    return jsonResponse(res, 400, {
      ok: false,
      message: `Confidence ${rca_payload.confidence} below threshold (${minConfidence}).`,
    });
  }

  // Build disclosure block
  const template = CONFIG.post_to_snow?.disclosure_template || "";
  const disclosure = template
    .replace("{reviewer_name}", reviewer_name)
    .replace("{confidence}", (rca_payload.confidence || 0).toFixed(2))
    .replace("{skills_loaded}", (rca_payload.skills_loaded || []).join(", "))
    .replace("{tool_version}", CONFIG.project?.version || "0.0.0")
    .replace("{generated_at}", rca_payload.generated_at || new Date().toISOString());

  // Post via Python sidecar (safe — no shell interpolation)
  try {
    const resp = await fetch(`http://127.0.0.1:${VALIDATOR_PORT}/post-rca`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ incident_id, disclosure, post_as }),
    });
    const result = await resp.json();

    await writeAuditEntry({
      trace_id,
      post_to_snow: {
        posted_at: new Date().toISOString(),
        reviewer_name,
        ownership_ack: true,
        post_as,
        snow_record_id: result.record_id,
      },
    });

    jsonResponse(res, 200, {
      ok: true,
      record_url: result.url,
      record_id: result.record_id,
    });
  } catch (e) {
    jsonResponse(res, 500, { ok: false, message: e.message });
  }
}

// ---------------------------------------------------------------------------
// HTTP server
// ---------------------------------------------------------------------------

const server = http.createServer(async (req, res) => {
  // CORS preflight
  if (req.method === "OPTIONS") {
    res.writeHead(204, {
      "Access-Control-Allow-Origin": ALLOWED_ORIGIN,
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
    });
    res.end();
    return;
  }

  const url = new URL(req.url, `http://${HOST}:${PORT}`);

  try {
    if (url.pathname === "/health" && req.method === "GET") {
      jsonResponse(res, 200, {
        ok: true,
        service: "copilot_orchestrator",
        version: CONFIG.project?.version || "0.0.0",
      });
    } else if (url.pathname === "/analyze" && req.method === "POST") {
      await handleAnalyze(req, res);
    } else if (url.pathname === "/ask" && req.method === "POST") {
      await handleAsk(req, res);
    } else if (url.pathname === "/preflight" && req.method === "GET") {
      await handlePreflight(req, res);
    } else if (url.pathname === "/skills" && req.method === "GET") {
      const skills = await listSkills();
      jsonResponse(res, 200, skills);
    } else if (url.pathname === "/feedback" && req.method === "POST") {
      await handleFeedback(req, res);
    } else if (url.pathname === "/post-rca" && req.method === "POST") {
      await handlePostRca(req, res);
    } else {
      jsonResponse(res, 404, { error: "Not found" });
    }
  } catch (err) {
    console.error(`[orchestrator] ${req.method} ${url.pathname} error:`, err);
    jsonResponse(res, 500, { error: err.message });
  }
});

server.listen(PORT, HOST, () => {
  console.log(
    `[orchestrator] listening on http://${HOST}:${PORT}`
  );
  console.log(`[orchestrator] model: ${CONFIG.llm?.model || "gpt-4.1"}`);
  console.log(
    `[orchestrator] MCP servers: ${Object.keys(CONFIG.mcp_servers || {}).join(", ")}`
  );
});
