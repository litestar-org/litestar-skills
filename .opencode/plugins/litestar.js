import { existsSync, readdirSync, readFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const PLUGIN_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");

function parseFrontmatter(markdown) {
  const normalized = String(markdown || "").replace(/\r\n/g, "\n");
  const match = normalized.match(/^---\n([\s\S]*?)\n---\n?([\s\S]*)$/);
  if (!match) return { data: {}, body: normalized };
  const data = {};
  let currentListKey = null;
  for (const line of match[1].split("\n")) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;
    if (trimmed.startsWith("- ") && currentListKey) {
      let item = trimmed.slice(2).trim().replace(/^["']|["']$/g, "");
      if (Array.isArray(data[currentListKey])) data[currentListKey].push(item);
      continue;
    }
    const kv = line.match(/^([A-Za-z0-9_-]+):\s*(.*)$/);
    if (!kv) continue;
    const val = kv[2].replace(/\s+#.*$/, "").trim();
    if (!val) {
      data[kv[1]] = [];
      currentListKey = kv[1];
      continue;
    }
    currentListKey = null;
    const unquoted = val.replace(/^["']|["']$/g, "");
    if (unquoted === "true") data[kv[1]] = true;
    else if (unquoted === "false") data[kv[1]] = false;
    else if (unquoted === "null") data[kv[1]] = null;
    else data[kv[1]] = unquoted;
  }
  return { data, body: match[2] };
}

function loadSkills(pluginRoot = PLUGIN_ROOT) {
  const skillsDir = join(pluginRoot, "skills");
  if (!existsSync(skillsDir)) return [];
  const skills = [];
  for (const entry of readdirSync(skillsDir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    if (!entry.isDirectory()) continue;
    const skillPath = join(skillsDir, entry.name, "SKILL.md");
    if (!existsSync(skillPath)) continue;
    const raw = readFileSync(skillPath, "utf8").replace(/\r\n/g, "\n");
    const { data, body } = parseFrontmatter(raw);
    const name = String(data.name || entry.name);
    const autoinvoke = data["disable-model-invocation"] === true ? false : undefined;
    skills.push({
      id: name,
      name,
      ...(data.description ? { description: String(data.description) } : {}),
      ...(autoinvoke === false ? { autoinvoke } : {}),
      path: skillPath,
      content: body.trimStart(),
    });
  }
  return skills;
}

function loadSubagents(pluginRoot = PLUGIN_ROOT) {
  const agentsDir = join(pluginRoot, "agents");
  if (!existsSync(agentsDir)) return [];
  return readdirSync(agentsDir)
    .filter((f) => f.endsWith(".md"))
    .sort()
    .map((file) => {
      const { data, body } = parseFrontmatter(readFileSync(join(agentsDir, file), "utf8"));
      const id = String(data.name || basename(file, ".md"));
      return {
        id,
        name: id,
        description: String(data.description ?? ""),
        system: body.trim(),
        readonly: data.readonly === true || data.readonly === "true",
      };
    });
}

function buildReviewerPermissions() {
  const denyAllShell =
    process.env.LITESTAR_REVIEWER_DENY_SHELL === "1" || process.env.LITESTAR_REVIEWER_DENY_SHELL === "true";
  const rules = [
    { action: "edit", resource: "*", effect: "deny" },
    { action: "webfetch", resource: "*", effect: "deny" },
    { action: "websearch", resource: "*", effect: "deny" },
    { action: "shell", resource: "*", effect: "deny" },
  ];
  if (!denyAllShell) {
    rules.push(
      { action: "shell", resource: "git diff*", effect: "allow" },
      { action: "shell", resource: "git status*", effect: "allow" },
      { action: "shell", resource: "git log*", effect: "allow" },
      { action: "shell", resource: "ruff check*", effect: "allow" },
    );
  }
  return rules;
}

const litestarPlugin = {
  id: "litestar",
  async setup(ctx) {
    const skills = loadSkills();
    const agents = loadSubagents();

    if (skills.length > 0 && ctx?.skill?.transform) {
      await ctx.skill.transform((editor) => {
        for (const skill of skills) {
          if (!editor.get(skill.id)) editor.add(skill);
        }
      });
    }

    if (agents.length > 0 && ctx?.agent?.transform) {
      const reviewerPermissions = buildReviewerPermissions();
      await ctx.agent.transform((editor) => {
        for (const agent of agents) {
          editor.update(agent.id, (item) => {
            item.name = agent.name;
            item.description = agent.description;
            item.system = agent.system;
            item.mode = "subagent";
            if (agent.readonly) {
              if (!Array.isArray(item.permissions)) item.permissions = [];
              item.permissions.push(...reviewerPermissions);
            }
          });
        }
      });
    }
  },
};

export { buildReviewerPermissions, litestarPlugin, loadSkills, loadSubagents, parseFrontmatter };
export default litestarPlugin;
