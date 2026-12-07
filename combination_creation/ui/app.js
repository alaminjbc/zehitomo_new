const form = document.getElementById("form");
const fileInput = document.getElementById("file");
const fileName = document.getElementById("file-name");
const createBtn = document.getElementById("create");
const scrapeBtn = document.getElementById("scrape");
const result = document.getElementById("result");
const summary = document.getElementById("summary");
const errorBox = document.getElementById("error");
const nowLine = document.getElementById("now-line");
const cooldownNote = document.getElementById("cooldown-note");
const profileRows = document.getElementById("profile-rows");
const dashboardNote = document.getElementById("dashboard-note");
const stats = document.getElementById("stats");
const byProfile = document.getElementById("by-profile");
const runsBody = document.getElementById("runs");
const optionsRows = document.getElementById("options-rows");

fileInput.addEventListener("change", () => {
  const file = fileInput.files && fileInput.files[0];
  fileName.textContent = file ? file.name : ".xlsx or .csv (row 1 = service_url)";
});

function showError(message) {
  errorBox.hidden = !message;
  errorBox.textContent = message || "";
}

function setBusy(busy) {
  createBtn.disabled = busy;
  scrapeBtn.disabled = busy;
}

function fillSummary(rows) {
  summary.replaceChildren();
  for (const [label, value] of rows) {
    const dt = document.createElement("dt");
    dt.textContent = label;
    const dd = document.createElement("dd");
    dd.textContent = value;
    summary.append(dt, dd);
  }
  result.hidden = false;
}

function cell(text, wrap) {
  const td = document.createElement("td");
  td.textContent = text || "—";
  if (wrap) td.className = "wrap";
  return td;
}

function formatTime(iso) {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString();
}

function formatMoney(value) {
  const amount = Number(value);
  if (!Number.isFinite(amount) || amount === 0) return "—";
  return "$" + amount.toFixed(4);
}

function emptyRow(body, columns, message) {
  const tr = document.createElement("tr");
  const td = document.createElement("td");
  td.colSpan = columns;
  td.textContent = message;
  tr.append(td);
  body.append(tr);
}

function renderDashboard(data) {
  if (!data || data.ok === false) {
    dashboardNote.textContent = "output.json is being written. Showing the last good snapshot.";
    return;
  }
  const totals = data.totals || {};
  const updated = data.updated_at ? formatTime(data.updated_at) : "not yet";
  dashboardNote.textContent =
    (data.file || "output.json") + " · updated " + updated + " · refreshes every 2 seconds";

  const cards = [
    [String(totals.combinations || 0), "Combinations"],
    [String(totals.contractors || 0), "Contractors"],
    [String(totals.profiles || 0), "Accounts"],
    [String(totals.services || 0), "Services"],
    [formatMoney(totals.cost_usd), "LLM cost"],
  ];
  stats.replaceChildren();
  for (const [value, label] of cards) {
    const box = document.createElement("div");
    box.className = "stat";
    const strong = document.createElement("b");
    strong.textContent = value;
    const caption = document.createElement("span");
    caption.textContent = label;
    box.append(strong, caption);
    stats.append(box);
  }

  byProfile.replaceChildren();
  const profiles = data.by_profile || [];
  if (!profiles.length) {
    emptyRow(byProfile, 6, "No finished combinations in output.json yet");
  } else {
    for (const profile of profiles) {
      const tr = document.createElement("tr");
      tr.append(cell(profile.name));
      tr.append(cell(String(profile.combinations || 0)));
      tr.append(cell(String(profile.contractors || 0)));
      tr.append(cell((profile.postal_codes || []).join(", "), true));
      tr.append(cell(formatTime(profile.last_finished_at)));
      tr.append(cell(formatMoney(profile.cost_usd)));
      byProfile.append(tr);
    }
  }

  runsBody.replaceChildren();
  const runs = data.runs || [];
  if (!runs.length) {
    emptyRow(runsBody, 7, "No finished combinations in output.json yet");
    return;
  }
  for (const run of runs) {
    const tr = document.createElement("tr");
    tr.append(cell(formatTime(run.finished_at)));
    tr.append(cell(run.profile));
    tr.append(cell(run.service));
    tr.append(cell(run.combination));
    tr.append(cell(run.postal_code));
    tr.append(cell(String(run.contractors || 0)));
    tr.append(cell(formatMoney(run.cost_usd)));
    runsBody.append(tr);
  }
}

function renderOptionFiles(data) {
  optionsRows.replaceChildren();
  const files = data.options_files || [];
  if (!files.length) {
    emptyRow(optionsRows, 3, "No options JSON yet");
    return;
  }
  for (const file of files) {
    const tr = document.createElement("tr");
    const nameCell = document.createElement("td");
    nameCell.textContent = file.name || "—";
    if (file.current) {
      const badge = document.createElement("span");
      badge.className = "badge active";
      badge.textContent = "current";
      badge.style.marginLeft = "0.45rem";
      nameCell.append(badge);
    }
    tr.append(nameCell);
    tr.append(cell(formatTime(file.updated_at)));
    const action = document.createElement("td");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "danger";
    button.textContent = "Delete";
    button.addEventListener("click", () => deleteOptionFile(file.name));
    action.append(button);
    tr.append(action);
    optionsRows.append(tr);
  }
}

async function deleteOptionFile(name) {
  if (!name) return;
  if (!window.confirm("Delete " + name + "?")) return;
  showError("");
  try {
    const response = await fetch("/api/options/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const data = await response.json();
    if (!response.ok) {
      showError(data.error || "Could not delete the file");
      return;
    }
    fillSummary([
      ["Deleted", data.deleted || name],
      ["rotate_config", data.config_cleared ? "service and options cleared" : "unchanged"],
    ]);
  } catch (err) {
    showError(err && err.message ? err.message : "Could not delete the file");
  }
}

function renderNow(data) {
  const current = data.current || {};
  if (!data.running) {
    nowLine.textContent = "Not running";
    return;
  }
  if (!current.profile) {
    nowLine.textContent = "Starting…";
    return;
  }
  nowLine.textContent =
    "Account " + current.profile +
    " · " + (current.combination || "combination") +
    (current.service ? " · " + current.service : "");
}

function renderProfiles(data) {
  const days = data.cooldown_days || 3;
  cooldownNote.textContent = "Captcha cooldown is " + days + " days.";
  profileRows.replaceChildren();
  const currentName = data.running && data.current ? data.current.profile : "";
  const profiles = data.profiles || [];
  if (!profiles.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 5;
    td.textContent = "No profiles in profile_status.json";
    tr.append(td);
    profileRows.append(tr);
    return;
  }
  for (const profile of profiles) {
    const tr = document.createElement("tr");
    if (profile.name === currentName) tr.className = "running";
    tr.append(cell(profile.name));
    const statusCell = document.createElement("td");
    const badge = document.createElement("span");
    const status = profile.status || "active";
    badge.className = "badge " + status;
    badge.textContent = status;
    statusCell.append(badge);
    tr.append(statusCell);
    tr.append(cell(profile.last_service));
    tr.append(cell(profile.last_combination));
    tr.append(cell(profile.eligible_after));
    profileRows.append(tr);
  }
}

async function pollStatus() {
  try {
    const [statusResponse, dashboardResponse] = await Promise.all([
      fetch("/api/status"),
      fetch("/api/dashboard"),
    ]);
    if (statusResponse.ok) {
      const data = await statusResponse.json();
      renderNow(data);
      renderProfiles(data);
      renderOptionFiles(data);
    }
    if (dashboardResponse.ok) {
      renderDashboard(await dashboardResponse.json());
    }
  } catch (_err) {
    /* keep the last values if the page is briefly unreachable */
  }
  setTimeout(pollStatus, 2000);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  showError("");
  const file = fileInput.files && fileInput.files[0];
  if (!file) {
    showError("Choose an .xlsx or .csv file first.");
    return;
  }
  setBusy(true);
  createBtn.textContent = "Working…";
  try {
    const body = new FormData();
    body.append("file", file);
    const response = await fetch("/api/generate", { method: "POST", body });
    const data = await response.json();
    if (!response.ok) {
      showError(data.error || "Could not create combinations");
      return;
    }
    fillSummary([
      ["Service", data.service],
      ["Options JSON", data.options],
      ["Combinations", String(data.combinations)],
      ["rotate_config", "service and options updated"],
      ["Removed", (data.removed || []).join(", ") || "none"],
    ]);
  } catch (err) {
    showError(err && err.message ? err.message : "Could not create combinations");
  } finally {
    createBtn.textContent = "1. Create combinations";
    setBusy(false);
  }
});

scrapeBtn.addEventListener("click", async () => {
  showError("");
  setBusy(true);
  scrapeBtn.textContent = "Starting…";
  try {
    const response = await fetch("/api/scrape", { method: "POST" });
    const data = await response.json();
    if (!response.ok) {
      showError(data.error || "Could not start the scraper");
      return;
    }
    fillSummary([
      ["Service", data.service],
      ["Options JSON", data.options],
      ["Scraper", "started"],
    ]);
    nowLine.textContent = "Starting…";
  } catch (err) {
    showError(err && err.message ? err.message : "Could not start the scraper");
  } finally {
    scrapeBtn.textContent = "2. Run scraper";
    setBusy(false);
  }
});

pollStatus();
