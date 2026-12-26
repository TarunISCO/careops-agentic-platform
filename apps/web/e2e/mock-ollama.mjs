// Deterministic stand-in for Ollama's /api/chat, used by the e2e smoke tests so they exercise the
// real API → LLM connector path without loading a GPU. Script: propose a ticket → justify → summarize.
import { createServer } from "node:http";

const PORT = Number(process.env.MOCK_OLLAMA_PORT ?? 11555);

function reply(model, message) {
  return {
    model,
    created_at: new Date().toISOString(),
    message: { role: "assistant", content: "", ...message },
    done: true,
    done_reason: "stop",
    prompt_eval_count: 120,
    eval_count: 30,
  };
}

function chat(body) {
  const messages = body.messages ?? [];
  const last = messages.at(-1) ?? { role: "user", content: "" };
  const text = typeof last.content === "string" ? last.content : JSON.stringify(last.content);
  const createTicket = (body.tools ?? []).map((t) => t.function?.name).find((n) => n?.endsWith("create_ticket"));

  if (last.role === "tool") {
    const number = text.match(/TKT\d{7}/)?.[0];
    return reply(body.model, {
      content: number ? `Opened ${number} for the integration team [ticket:${number}].` : `No ticket was opened. ${text}`,
    });
  }
  if (last.role === "user" && /human reviewer must approve/i.test(text)) {
    return reply(body.model, { content: "HL7 interface queue depth is abnormal; the owning team needs a ticket." });
  }
  if (last.role === "user" && createTicket && /\[e2e\]/i.test(text)) {
    return reply(body.model, {
      content: "HL7 interface queue depth is abnormal at AZ-HOS01; opening a ticket for the integration team.",
      tool_calls: [
        {
          function: {
            name: createTicket,
            arguments: {
              title: "[E2E] HL7 interface backlog at AZ-HOS01",
              description: "Automated end-to-end smoke test ticket. Safe to close.",
              priority: "P3",
              facility_code: "AZ-HOS01",
              service_code: "HL7-ENGINE",
              assignment_group: "Integration Engineering",
            },
          },
        },
      ],
    });
  }
  return reply(body.model, { content: "OK" });
}

const server = createServer((req, res) => {
  let raw = "";
  req.on("data", (c) => (raw += c));
  req.on("end", () => {
    const send = (code, obj) => {
      res.writeHead(code, { "Content-Type": "application/json" });
      res.end(JSON.stringify(obj));
    };
    try {
      if (req.method === "GET" && (req.url === "/" || req.url === "/api/tags")) {
        return send(200, { models: [{ name: "e2e-mock", model: "e2e-mock" }] });
      }
      if (req.method === "POST" && req.url === "/api/show") {
        return send(200, { model_info: {}, details: { family: "mock" }, capabilities: ["completion", "tools"] });
      }
      if (req.method === "POST" && req.url === "/api/chat") {
        return send(200, chat(JSON.parse(raw || "{}")));
      }
      send(404, { error: `not found: ${req.method} ${req.url}` });
    } catch (e) {
      send(500, { error: String(e) });
    }
  });
});

server.listen(PORT, "127.0.0.1", () => console.log(`mock-ollama listening on http://127.0.0.1:${PORT}`));
