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

function cell(text) {
  const td = document.createElement("td");
  td.textContent = text || "—";
  return td;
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
    const response = await fetch("/api/status");
    if (!response.ok) return;
    const data = await response.json();
    renderNow(data);
    renderProfiles(data);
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
