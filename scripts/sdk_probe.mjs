/**
 * SDK Probe — Milestone 1 acceptance test.
 *
 * Verifies that @github/copilot-sdk v0.1.32 supports:
 *   1. SessionConfig.tools (local handler functions)
 *   2. Session event subscriptions (tool.execution_start, assistant.message_delta)
 *   3. sendAndWait with prompt-only input
 *
 * Run on the WORK MACHINE only (requires `copilot auth login`).
 * On Mac, this script exists for structure validation only.
 *
 * Usage:  node scripts/sdk_probe.mjs
 */

import { CopilotClient } from "@github/copilot-sdk";

async function main() {
  console.log("[probe] Starting SDK probe...");
  console.log("[probe] SDK version: 0.1.32 (pinned)");

  const client = new CopilotClient();

  const sess = await client.createSession({
    model: "gpt-4.1",
    systemPrompt: "You are a test assistant. Use the get_time tool to answer time questions.",
    tools: [
      {
        name: "get_time",
        description: "Get the current ISO timestamp",
        parameters: { type: "object", properties: {} },
        handler: async () => {
          const ts = new Date().toISOString();
          console.log(`[probe] get_time handler called, returning: ${ts}`);
          return { content: ts };
        },
      },
    ],
    mcpServers: [],
    onPermissionRequest: () => true,
  });

  // Subscribe to events
  sess.on("tool.execution_start", (e) => {
    console.log("[probe] tool.execution_start:", JSON.stringify(e.data));
  });
  sess.on("tool.execution_complete", (e) => {
    console.log("[probe] tool.execution_complete:", JSON.stringify(e.data));
  });
  sess.on("assistant.message_delta", (e) => {
    process.stdout.write(e.data?.deltaContent || "");
  });
  sess.on("session.error", (e) => {
    console.error("[probe] session.error:", e.data);
  });

  console.log("[probe] Session created. Sending prompt...");

  const result = await sess.sendAndWait({
    prompt: "What time is it right now? Use the get_time tool to find out.",
  });

  console.log("\n[probe] Final result:", result?.data?.content || "(no content)");
  console.log("[probe] SDK probe complete.");

  try {
    await sess.close?.();
  } catch {
    // ignore close errors
  }
  process.exit(0);
}

main().catch((err) => {
  console.error("[probe] FATAL:", err.message);
  console.error("[probe] Stack:", err.stack);
  console.error(
    "\n[probe] If this is an auth error, run: copilot auth login"
  );
  process.exit(1);
});
