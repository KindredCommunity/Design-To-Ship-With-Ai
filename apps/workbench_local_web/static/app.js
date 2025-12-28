async function api(path, opts) {
  const res = await fetch(path, opts);
  const txt = await res.text();
  let data = null;
  try { data = JSON.parse(txt); } catch { data = { ok: false, error: txt }; }
  if (!res.ok) {
    throw new Error(data && data.error ? data.error : `HTTP ${res.status}`);
  }
  return data;
}

function $(id) { return document.getElementById(id); }

function setLog(el, msg) { el.textContent = msg || ""; }

function guessHomeDefaults() {
  $("projectDir").value = "";
  $("workspace").value = "";
}

async function refreshReports() {
  const ws = $("workspace").value.trim();
  const sel = $("reportSelect");
  sel.innerHTML = "";
  setLog($("reportView"), "");
  if (!ws) return;

  const data = await api(`/api/reports?workspace=${encodeURIComponent(ws)}`);
  for (const r of data.reports) {
    const opt = document.createElement("option");
    opt.value = r.path;
    opt.textContent = r.name;
    sel.appendChild(opt);
  }
  if (data.reports.length > 0) {
    await loadReport();
  }
}

async function loadReport() {
  const ws = $("workspace").value.trim();
  const path = $("reportSelect").value;
  if (!ws || !path) return;
  const data = await api(`/api/report?workspace=${encodeURIComponent(ws)}&path=${encodeURIComponent(path)}`);
  setLog($("reportView"), JSON.stringify(data.json, null, 2));
}

async function runAction(action) {
  const ws = $("workspace").value.trim();
  if (!ws) {
    setLog($("runOut"), "Set a workspace path first.");
    return;
  }
  setLog($("runOut"), `Running: ${action}...`);
  const data = await api("/api/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ workspace: ws, action })
  });
  setLog($("runOut"), data.stdout + (data.stderr ? "\n" + data.stderr : ""));
  await refreshReports();
}

async function createProject() {
  const name = $("projectName").value.trim() || "My First SDDE Project";
  const parent = $("projectDir").value.trim();
  setLog($("genesisOut"), "Creating workspace...");
  const data = await api("/api/create_project", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, parent_dir: parent || null })
  });
  setLog($("genesisOut"), data.stdout + (data.stderr ? "\n" + data.stderr : ""));
  $("workspace").value = data.workspace;
  await refreshReports();
}

async function openDist() {
  const ws = $("workspace").value.trim();
  if (!ws) return;
  await api(`/api/open_dist?workspace=${encodeURIComponent(ws)}`, { method: "POST" });
}

document.addEventListener("click", async (ev) => {
  const btn = ev.target.closest("button");
  if (!btn) return;
  const action = btn.getAttribute("data-action");
  try {
    if (btn.id === "refreshReports") await refreshReports();
    else if (btn.id === "createProject") await createProject();
    else if (btn.id === "openDist") await openDist();
    else if (btn.id === "useRepo") {
      const data = await api("/api/repo_root");
      $("workspace").value = data.repo_root;
      await refreshReports();
    } else if (btn.id === "pickExample") {
      const data = await api("/api/example_workspace");
      $("workspace").value = data.workspace;
      await refreshReports();
    } else if (action) await runAction(action);
  } catch (e) {
    const msg = (e && e.message) ? e.message : String(e);
    if (btn.id === "createProject") setLog($("genesisOut"), msg);
    else setLog($("runOut"), msg);
  }
});

$("reportSelect").addEventListener("change", async () => {
  try { await loadReport(); } catch (e) { setLog($("reportView"), e.message || String(e)); }
});

guessHomeDefaults();
