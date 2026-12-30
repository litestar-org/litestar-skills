(function () {
  "use strict";

  const root = document.querySelector("[data-stack-picker]");
  if (!root) return;

  const commandEl = root.querySelector("[data-command]");
  const copyBtn = root.querySelector("[data-copy-btn]");
  const statusEl = root.querySelector("[data-picker-status]");
  const hintEl = root.querySelector("[data-picker-hint]");
  const controlsEl = root.querySelector("[data-picker-controls]");

  if (!commandEl || !copyBtn || !statusEl || !controlsEl) return;

  const baseCommand = (commandEl.textContent || "").trim();
  const skillInputs = Array.from(root.querySelectorAll('input[type="checkbox"][name="skill"]'));
  const agentInputs = Array.from(root.querySelectorAll('input[type="radio"][name="agent"]'));

  function getSelectedAgent() {
    const selected = agentInputs.find((input) => input.checked);
    return selected ? selected.value : "";
  }

  function render() {
    const skills = skillInputs.filter((input) => input.checked).map((input) => input.value);
    const agent = getSelectedAgent();
    const parts = [baseCommand];
    for (const skill of skills) {
      parts.push(`--skill ${skill}`);
    }
    if (agent) {
      parts.push(`--agent ${agent}`);
    }
    commandEl.textContent = parts.join(" ");
    if (skills.length === 0) {
      statusEl.textContent = "Choose skills in the installer.";
    } else {
      const noun = skills.length === 1 ? "skill" : "skills";
      statusEl.textContent = `${skills.length} ${noun} selected.`;
    }
  }

  function selectCommandFallback() {
    const selection = window.getSelection();
    if (!selection) return;
    const range = document.createRange();
    range.selectNodeContents(commandEl);
    selection.removeAllRanges();
    selection.addRange(range);
  }

  controlsEl.addEventListener("change", () => {
    render();
  });

  copyBtn.addEventListener("click", () => {
    const text = commandEl.textContent || "";
    if (!navigator.clipboard || typeof navigator.clipboard.writeText !== "function") {
      selectCommandFallback();
      statusEl.textContent = "Command selected. Copy it manually.";
      return;
    }
    navigator.clipboard.writeText(text).then(
      () => {
        statusEl.textContent = "Copied";
      },
      () => {
        selectCommandFallback();
        statusEl.textContent = "Command selected. Copy it manually.";
      },
    );
  });

  if (hintEl) {
    hintEl.textContent = "Start with Litestar for routes and tests. Add the packages you use.";
  }

  render();
  copyBtn.hidden = false;
  statusEl.hidden = false;
  controlsEl.hidden = false;
})();
