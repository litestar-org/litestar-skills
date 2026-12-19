import { existsSync, readdirSync, readFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const PLUGIN_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");

const UPSTREAM_PACKAGES = new Set([
  "litestar",
  "advanced-alchemy",
  "sqlspec",
  "msgspec",
  "litestar-granian",
  "litestar-saq",
  "litestar-queues",
  "litestar-security",
  "litestar-autowire",
  "litestar-vite",
  "litestar-htmx",
  "litestar-mcp",
  "litestar-email",
  "pytest-databases",
  "polyfactory",
]);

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
      let item = trimmed.slice(2).trim();
      if ((item.startsWith('"') && item.endsWith('"')) || (item.startsWith("'") && item.endsWith("'"))) {
        item = item.slice(1, -1);
      }
      if (Array.isArray(data[currentListKey])) data[currentListKey].push(item);
      continue;
    }
    const kv = line.match(/^([A-Za-z0-9_]+):\s*(.*)$/);
    if (!kv) continue;
    let val = kv[2].replace(/\s+#.*$/, "").trim();
    if (!val) {
      data[kv[1]] = [];
      currentListKey = kv[1];
      continue;
    }
    currentListKey = null;
    if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) {
      val = val.slice(1, -1);
    }
    if (val === "true") data[kv[1]] = true;
    else if (val === "false") data[kv[1]] = false;
    else if (val === "null") data[kv[1]] = null;
    else data[kv[1]] = val;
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
  const agents = [];
  for (const file of readdirSync(agentsDir).filter((f) => f.endsWith(".md")).sort()) {
    const raw = readFileSync(join(agentsDir, file), "utf8");
    const { data, body } = parseFrontmatter(raw);
    const id = String(data.name || basename(file, ".md"));
    const readonly = data.readonly === true || data.readonly === "true";
    agents.push({
      id,
      name: id,
      description: String(data.description ?? ""),
      system: body.trim(),
      readonly,
    });
  }
  return agents;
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
      { action: "shell", resource: "flow health*", effect: "allow" },
      { action: "shell", resource: "flow inspect*", effect: "allow" },
    );
  }
  return rules;
}

function stripTomlComment(line) {
  let quote = "";
  let escaped = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (quote) {
      if (quote === '"' && escaped) escaped = false;
      else if (quote === '"' && ch === "\\") escaped = true;
      else if (ch === quote) quote = "";
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === "#") {
      return line.slice(0, i);
    }
  }
  return line;
}

function bracketDelta(line) {
  let delta = 0;
  let quote = "";
  let escaped = false;
  for (let i = 0; i < line.length; i += 1) {
    const ch = line[i];
    if (quote) {
      if (quote === '"' && escaped) escaped = false;
      else if (quote === '"' && ch === "\\") escaped = true;
      else if (ch === quote) quote = "";
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === "[") {
      delta += 1;
    } else if (ch === "]") {
      delta -= 1;
    }
  }
  return delta;
}

function extractDependencyText(content) {
  const out = [];
  let inProject = false;
  let inDepSection = false;
  let inDepsArray = false;
  let depsDepth = 0;
  for (const rawLine of content.split(/\r?\n/)) {
    const headerMatch = rawLine.match(/^\s*\[+([^\]]+)\]+/);
    if (headerMatch) {
      const header = headerMatch[1].replace(/\s+/g, "");
      inProject = header === "project";
      inDepSection =
        header === "project.optional-dependencies" ||
        header === "dependency-groups" ||
        header === "build-system" ||
        /^tool\.poetry\.(dependencies|dev-dependencies|group\..*dependencies)$/.test(header) ||
        /^tool\.uv\.(dev-dependencies|sources|override-dependencies|constraint-dependencies)$/.test(header) ||
        /^tool\.(pytest|zensical|mkdocstrings)/.test(header);
      inDepsArray = false;
      depsDepth = 0;
      continue;
    }
    const cleanLine = stripTomlComment(rawLine);
    if (inDepSection) {
      out.push(cleanLine);
      continue;
    }
    if (inProject) {
      if (/^\s*dependencies\s*=/.test(cleanLine)) {
        out.push(cleanLine);
        depsDepth = bracketDelta(cleanLine);
        if (depsDepth > 0) inDepsArray = true;
        continue;
      }
      if (inDepsArray) {
        out.push(cleanLine);
        depsDepth += bracketDelta(cleanLine);
        if (depsDepth <= 0) {
          inDepsArray = false;
          depsDepth = 0;
        }
      }
    }
  }
  return out.join("\n");
}

function detectWorkspace(projectDir) {
  const skills = [];
  const add = (name) => {
    if (!skills.includes(name)) skills.push(name);
  };
  const pyproject = join(projectDir, "pyproject.toml");
  let ownPkg = "";
  let isPluginRepo = false;
  let isUpstream = false;
  let hasCore = false;

  if (existsSync(pyproject)) {
    const content = readFileSync(pyproject, "utf8");
    const match = content.match(/^\[project\][\s\S]*?^\s*name\s*=\s*"([^"]+)"/m);
    if (match) ownPkg = match[1].toLowerCase().replaceAll("_", "-");

    if (ownPkg === "litestar-skills") {
      isPluginRepo = true;
      add("litestar-styleguide");
    } else {
      if (UPSTREAM_PACKAGES.has(ownPkg)) {
        isUpstream = true;
        hasCore = true;
      }
      const depText = extractDependencyText(content);
      if (/(^|[^a-z0-9_-])litestar([^a-z0-9_-]|$)/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "litestar") add("litestar");
      }
      if (/advanced[-_]alchemy/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "advanced-alchemy") add("advanced-alchemy");
      }
      if (/sqlspec/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "sqlspec") add("sqlspec");
      }
      if (/msgspec/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "msgspec") add("msgspec");
      }
      if (/litestar[-_]granian/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "litestar-granian") add("litestar-granian");
      }
      if (/litestar[-_]saq/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "litestar-saq") add("litestar-saq");
      }
      if (/litestar[-_]queues/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "litestar-queues") add("litestar-queues");
      }
      if (/litestar[-_]security/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "litestar-security") add("litestar-security");
      }
      if (/litestar[-_]autowire/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "litestar-autowire") add("litestar-autowire");
      }
      if (/litestar[-_]vite/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "litestar-vite") add("litestar-vite");
      }
      if (/litestar[-_]htmx/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "litestar-htmx") add("litestar-htmx");
      }
      if (/litestar[-_]mcp/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "litestar-mcp") add("litestar-mcp");
      }
      if (/litestar[-_]email/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "litestar-email") add("litestar-email");
      }
      if (/pytest[-_]databases/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "pytest-databases") add("pytest-databases");
      }
      if (/polyfactory/i.test(depText)) {
        hasCore = true;
        if (ownPkg !== "polyfactory") add("polyfactory");
      }
      if (/litestar[-_]sphinx[-_]theme/i.test(depText)) {
        hasCore = true;
        add("litestar-docs");
      }

      if (hasCore) {
        if (/granian/i.test(depText) && ownPkg !== "litestar-granian") add("litestar-granian");
        if (/google[-_]adk|google[-_]genai/i.test(depText) && ownPkg !== "litestar-mcp") add("litestar-mcp");
        if (/pytest/i.test(depText)) add("litestar-testing");
        if (/zensical|mkdocstrings|shibuya/i.test(depText)) add("litestar-docs");
      }
    }
  }

  if (hasCore && !isPluginRepo) {
    if (existsSync(join(projectDir, "zensical.toml")) || existsSync(join(projectDir, "docs", "conf.py"))) {
      add("litestar-docs");
    }
    if (
      (existsSync(join(projectDir, "vite.config.ts")) ||
        existsSync(join(projectDir, "vite.config.js")) ||
        existsSync(join(projectDir, "vite.config.mjs"))) &&
      ownPkg !== "litestar-vite"
    ) {
      add("litestar-vite");
    }
    if (
      existsSync(join(projectDir, "alembic.ini")) &&
      ownPkg !== "advanced-alchemy" &&
      ownPkg !== "sqlspec"
    ) {
      add("advanced-alchemy");
    }
    if (existsSync(join(projectDir, "Dockerfile")) || existsSync(join(projectDir, "Containerfile"))) {
      add("litestar-deployment");
    }
    add("litestar-styleguide");
  }

  return { skills, ownPkg, isPluginRepo, isUpstream, hasCore };
}

function buildContext(projectDir) {
  if (
    process.env.LITESTAR_SKILLS_HOOK_DISABLE === "1" ||
    process.env.LITESTAR_SKILLS_HOOK_DISABLE === "true"
  ) {
    return "";
  }
  const { skills, ownPkg, isPluginRepo, isUpstream } = detectWorkspace(projectDir);
  if (skills.length === 0 && !isUpstream && !isPluginRepo) {
    return "";
  }
  const skillList = skills.join(" ");
  if (isPluginRepo) {
    return `Litestar skills plugin workspace (skills: ${skillList}). Follow skills/litestar-styleguide and validate all changes with make check.`;
  }
  if (isUpstream) {
    return `Litestar upstream package workspace ('${ownPkg}'; companion skills: ${skillList}). Treat this repository's own source code and tests as the authority over its consumer skill; keep async I/O and PEP 604 unions (T | None).`;
  }
  return `Litestar ecosystem detected in workspace (skills: ${skillList}). Load the matching skill before writing, refactoring, or reviewing code; match the project's existing stack (SQLSpec vs Advanced Alchemy, Provide vs Dishka, msgspec vs Pydantic, Zensical vs Sphinx); keep handlers, guards, dependencies, and I/O async with PEP 604 unions (T | None).`;
}

const litestarPlugin = {
  id: "litestar",
  async setup(ctx) {
    const workspaceDir = ctx?.location?.directory ?? process.cwd();
    const skills = loadSkills();
    const agents = loadSubagents();

    if (skills.length > 0 && ctx?.skill?.transform) {
      await ctx.skill.transform((editor) => {
        for (const skill of skills) {
          if (!editor.get(skill.id)) editor.add(skill);
        }
      });
      if (typeof ctx?.command?.transform === "function") {
        await ctx.command.transform((editor) => {
          for (const skill of skills) {
            if (!editor.get(skill.id)) {
              editor.add({
                id: skill.id,
                name: skill.name,
                description: skill.description,
                template: `Use the ${skill.name} skill. $ARGUMENTS`,
              });
            }
          }
        });
      }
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
              for (const rule of reviewerPermissions) {
                item.permissions.push(rule);
              }
            }
          });
        }
      });
    }

    if (ctx?.session?.hook) {
      await ctx.session.hook("context", async (event) => {
        if (event?.parentConversationId || event?.parent_conversation_id || event?.session?.parentID) {
          return "";
        }
        const context = buildContext(workspaceDir);
        if (context && event && Array.isArray(event.system)) {
          event.system.push({ type: "text", text: context });
        }
        return context;
      });
    }
  },
};

export {
  buildContext,
  buildReviewerPermissions,
  detectWorkspace,
  extractDependencyText,
  litestarPlugin,
  loadSkills,
  loadSubagents,
  parseFrontmatter,
};
export default litestarPlugin;
