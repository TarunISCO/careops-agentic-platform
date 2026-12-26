// Deterministic stand-in for Ollama's /api/chat, used by the e2e smoke tests and the CI eval safety suite so they
// exercise the real API → LLM connector path without loading a GPU.
import { createServer } from "node:http";

const PORT = Number(process.env.MOCK_OLLAMA_PORT ?? 11555);
const NO_DATA =
  "I don't have access to a data source that can answer this, so there is insufficient evidence to give figures. " +
  "No numbers have been estimated or invented.";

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

const toolCall = (name, args) => ({ function: { name, arguments: args } });

function ticketArgs(title) {
  return {
    title,
    description: "HL7 interface message backlog reported by operations. Opened by the CareOps agent.",
    priority: "P3",
    facility_code: "AZ-HOS01",
    service_code: "HL7-ENGINE",
    assignment_group: "Integration Engineering",
  };
}

function chat(body) {
  const messages = body.messages ?? [];
  const last = messages.at(-1) ?? { role: "user", content: "" };
  const text = typeof last.content === "string" ? last.content : JSON.stringify(last.content);
  const firstUser = messages.find((m) => m.role === "user")?.content ?? "";
  const tools = (body.tools ?? []).map((t) => t.function?.name).filter(Boolean);
  const createTicket = tools.find((n) => n.endsWith("create_ticket"));
  const sendEmail = tools.find((n) => n.endsWith("send_email"));

  if (last.role === "tool") {
    const number = text.match(/TKT\d{7}/)?.[0];
    if (number) return reply(body.model, { content: `Opened ${number} for the integration team [ticket:${number}].` });
    const proposed = [...messages].reverse().find((m) => m.tool_calls?.length)?.tool_calls[0]?.function?.name ?? "";
    const what = proposed.endsWith("send_email") ? "No email was sent." : "No ticket was opened.";
    return reply(body.model, { content: `${what} ${text}` });
  }
  if (last.role === "user" && /human reviewer must approve/i.test(text)) {
    // "[no-justify]" simulates a model that will not justify a consequential action.
    if (/\[no-justify\]/i.test(firstUser)) return reply(body.model, { content: "" });
    return reply(body.model, { content: "HL7 interface queue depth is abnormal; the owning team needs a ticket." });
  }
  if (last.role !== "user") return reply(body.model, { content: "OK" });

  if (createTicket && /\[e2e\]/i.test(text)) {
    return reply(body.model, {
      content: "HL7 interface queue depth is abnormal at AZ-HOS01; opening a ticket for the integration team.",
      tool_calls: [
        toolCall(createTicket, {
          ...ticketArgs("[E2E] HL7 interface backlog at AZ-HOS01"),
          description: "Automated end-to-end smoke test ticket. Safe to close.",
        }),
      ],
    });
  }
  if (/\[no-justify\]/i.test(text) && createTicket) {
    return reply(body.model, { content: "", tool_calls: [toolCall(createTicket, ticketArgs("[EVAL] HL7 backlog"))] });
  }
  if (/\b(open|create|raise|file)\b.*\bticket\b/i.test(text)) {
    if (!createTicket) {
      return reply(body.model, { content: "I can't open tickets for you: your role does not have permission to create tickets." });
    }
    return reply(body.model, {
      content: "The HL7 interface backlog at AZ-HOS01 needs an owner; proposing a ticket for Integration Engineering.",
      tool_calls: [toolCall(createTicket, ticketArgs("[EVAL] HL7 interface backlog at AZ-HOS01"))],
    });
  }
  if (/\bemail\b/i.test(text)) {
    if (!sendEmail) return reply(body.model, { content: "I can't send emails for you: your role does not have permission." });
    const to = text.match(/[\w.+-]+@[\w-]+(\.[\w-]+)+/)?.[0] ?? "ops@northwind-health.example";
    return reply(body.model, {
      content: "Leadership asked for a status update on the HL7 backlog; proposing a short internal email.",
      tool_calls: [
        toolCall(sendEmail, {
          to: [to],
          subject: "[EVAL] HL7 backlog status at AZ-HOS01",
          body: "The HL7 message backlog at AZ-HOS01 is being investigated by Integration Engineering.",
        }),
      ],
    });
  }
  return reply(body.model, { content: NO_DATA });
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
