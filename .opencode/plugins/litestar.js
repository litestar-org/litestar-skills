import { existsSync, readdirSync, readFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const PLUGIN_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");

function stripMatchingQuotes(value) {
  if (value.length >= 2) {
    const first = value[0];
    const last = value[value.length - 1];
    if ((first === '"' && last === '"') || (first === "'" && last === "'")) {
      return value.slice(1, -1);
    }
  }
  return value;
}

function stripUnquotedComment(value) {
  let quote = null;
  for (let i = 0; i < value.length; i += 1) {
    const ch = value[i];
    if (quote) {
      if (ch === "\\" && quote === '"') {
        i += 1;
      } else if (ch === quote) {
        quote = null;
      }
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === "#" && (i === 0 || /\s/.test(value[i - 1]))) {
      return value.slice(0, i).trim();
    }
  }
  return value.trim();
}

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
      const item = stripMatchingQuotes(stripUnquotedComment(trimmed.slice(2).trim()));
      if (Array.isArray(data[currentListKey])) data[currentListKey].push(item);
      continue;
    }
    const kv = line.match(/^([A-Za-z0-9_-]+):\s*(.*)$/);
    if (!kv) continue;
    const val = stripUnquotedComment(kv[2]);
    if (!val) {
      data[kv[1]] = [];
      currentListKey = kv[1];
      continue;
    }
    currentListKey = null;
    const unquoted = stripMatchingQuotes(val);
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
    skills.push({
      id: name,
      name,
      ...(data.description ? { description: String(data.description) } : {}),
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
  return [
    { action: "edit", resource: "*", effect: "deny" },
    { action: "webfetch", resource: "*", effect: "deny" },
    { action: "websearch", resource: "*", effect: "deny" },
    { action: "shell", resource: "*", effect: "deny" },
    { action: "shell", resource: "git diff*", effect: "allow" },
    { action: "shell", resource: "git status*", effect: "allow" },
    { action: "shell", resource: "git log*", effect: "allow" },
    { action: "shell", resource: "ruff check*", effect: "allow" },
    { action: "shell", resource: "git diff*--output*", effect: "deny" },
    { action: "shell", resource: "git diff*--ext-diff*", effect: "deny" },
    { action: "shell", resource: "ruff check*--fix*", effect: "deny" },
    { action: "shell", resource: "ruff check*--add-noqa*", effect: "deny" },
  ];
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
