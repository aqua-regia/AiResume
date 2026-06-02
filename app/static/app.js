const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

/** Stored timestamps are UTC; shown in IST unless APP_TIMEZONE is changed server-side. */
const APP_TIMEZONE = "Asia/Kolkata";
const APP_TZ_LABEL = "IST";

function parseIsoTimestamp(iso) {
  if (!iso) return null;
  const s = String(iso).trim();
  if (!s) return null;
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? null : d;
}

function formatDateTimeIST(iso, { withLabel = true } = {}) {
  const d = parseIsoTimestamp(iso);
  if (!d) return (iso || "—").replace("T", " ").slice(0, 19);
  const text = d
    .toLocaleString("sv-SE", {
      timeZone: APP_TIMEZONE,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    })
    .replace("T", " ");
  return withLabel ? `${text} ${APP_TZ_LABEL}` : text;
}

/** ISO datetimes → IST; plain posted-date strings left as-is. */
function formatMaybeDateIST(value) {
  const s = String(value || "").trim();
  if (!s) return "";
  if (/^\d{4}-\d{2}-\d{2}[T ]/.test(s) || /[+-]\d{2}:\d{2}$/.test(s) || s.endsWith("Z")) {
    return formatDateTimeIST(s, { withLabel: false });
  }
  return s;
}

function setHidden(el, hidden) {
  if (el) el.classList.toggle("hidden", hidden);
}

let lastSlug = null;
let lastJobLink = "";
let lastJobProfile = null;
let baseResumeUrl = null;
let currentResumeUrl = null;
let loaderInterval = null;
let discoverBucket = "new";
let tokenFloaterTimer = null;

function formData() {
  const f = $("#jobForm");
  return {
    company: f.company.value.trim(),
    role_title: f.role_title.value.trim(),
    job_link: f.job_link.value.trim(),
    jd_text: f.jd_text.value.trim(),
    feedback: f.feedback.value.trim(),
  };
}

function normalizeLink(url) {
  return url.trim().toLowerCase().replace(/\/+$/, "");
}

function showLoader() {
  const overlay = $("#globalLoader");
  if (!overlay) return;
  overlay.classList.remove("hidden");
  clearInterval(loaderInterval);
}

function hideLoader() {
  setHidden($("#globalLoader"), true);
  clearInterval(loaderInterval);
}

function showApplyLoader() {
  setHidden($("#applyEntry"), true);
  const err = $("#applyEntryError");
  if (err) err.classList.add("hidden");
  $("#applyLoader")?.classList.remove("hidden");
}

function hideApplyLoader() {
  $("#applyLoader")?.classList.add("hidden");
}

function revealApplyWorkspace(url = "") {
  hideApplyLoader();
  setHidden($("#applyEntry"), true);
  $("#applyWorkspace")?.classList.remove("hidden");
  const u = url || $("#jobForm")?.job_link?.value?.trim() || "";
  const el = $("#applyWorkspaceUrl");
  if (el) el.textContent = u;
}

function showApplyEntry() {
  $("#applyWorkspace")?.classList.add("hidden");
  hideApplyLoader();
  setHidden($("#applyEntry"), false);
  const inp = $("#applyUrlInput");
  const link = $("#jobForm")?.job_link?.value?.trim();
  if (inp && link) inp.value = link;
  inp?.focus();
}

function showJobsSplit() {
  $("#jobsSplitView")?.classList.remove("hidden");
  $("#discoverDetail")?.classList.add("hidden");
}

function hideJobsSplit() {
  $("#jobsSplitView")?.classList.add("hidden");
}

function syncApplyPanelView() {
  const f = $("#jobForm");
  if (!f) return;
  const link = f.job_link?.value?.trim() || "";
  const hasWork =
    link &&
    (f.company.value.trim() ||
      f.role_title.value.trim() ||
      f.jd_text.value.trim().length >= 20);
  if (hasWork) revealApplyWorkspace(link);
  else showApplyEntry();
}

function closeResumeModal() {
  const modal = $("#resumeModal");
  const frame = $("#resumeModalFrame");
  setHidden(modal, true);
  if (frame) frame.src = "";
}

async function withLoader(_label, fn) {
  showLoader();
  try {
    return await fn();
  } finally {
    hideLoader();
  }
}

$$(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    $$(".tab").forEach((b) => b.classList.remove("active"));
    $$(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    const panel = $("#panel-" + btn.dataset.tab);
    if (panel) panel.classList.add("active");
    if (btn.dataset.tab === "applications") loadApplications();
    if (btn.dataset.tab === "base") loadBaseResumeEditor();
    if (btn.dataset.tab === "context") loadContextList();
    if (btn.dataset.tab === "prompts") loadPromptSets();
    if (btn.dataset.tab === "metrics") loadLlmMetrics();
    if (btn.dataset.tab === "discover") {
      loadBoardSources();
      loadDiscoverJobs();
    }
    if (btn.dataset.tab === "job") syncApplyPanelView();
  });
});

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...opts.headers },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  const method = (opts.method || "GET").toUpperCase();
  if (
    method !== "GET" &&
    (path.includes("analyze") ||
      path.includes("fetch") ||
      path.includes("generate") ||
      path.includes("rewrite") ||
      path.includes("crawl") ||
      path.includes("feedback"))
  ) {
    refreshTokenFloater();
  }
  return data;
}

function clearJobState() {
  const f = $("#jobForm");
  f.company.value = "";
  f.role_title.value = "";
  f.jd_text.value = "";
  f.feedback.value = "";
  lastSlug = null;
  currentResumeUrl = baseResumeUrl;
  $("#slugDisplay").textContent = "";
  $("#fetchStatus").textContent = "";
  lastJobProfile = null;
  const jpv = $("#jobProfileView");
  if (jpv) {
    jpv.classList.add("hidden");
    jpv.innerHTML = "";
  }
  setHidden($("#jobProfileJson"), true);
  setHidden($("#analysisBox"), true);
  const ac = $("#analysisContent");
  if (ac) ac.innerHTML = "";
  setHidden($("#resultBox"), true);
  setHidden($("#fetchPromptDetails"), true);
}

$("#jobForm").job_link.addEventListener("change", () => {
  const link = normalizeLink($("#jobForm").job_link.value);
  if (!lastJobLink) {
    lastJobLink = link;
    return;
  }
  if (link && link !== lastJobLink) {
    clearJobState();
    lastJobLink = link;
  }
});

$("#jobForm").job_link.addEventListener("blur", () => {
  const link = normalizeLink($("#jobForm").job_link.value);
  if (link) lastJobLink = link;
});

function chipList(items, cls = "chip") {
  if (!items || !items.length) return `<span class="chip empty">—</span>`;
  return items.map((t) => `<span class="${cls}">${escapeHtml(t)}</span>`).join("");
}

function profileMeta(label, value) {
  if (value === null || value === undefined || value === "") return "";
  return `<div class="jp-meta-item"><span class="jp-meta-k">${escapeHtml(label)}</span><span class="jp-meta-v">${escapeHtml(String(value))}</span></div>`;
}

function profileTechGroup(title, icon, items, variant = "") {
  if (!items || !items.length) return "";
  return `
    <div class="jp-tech-group ${variant}">
      <div class="jp-tech-head"><span class="jp-tech-icon">${icon}</span>${escapeHtml(title)}</div>
      <div class="jp-chips">${chipList(items)}</div>
    </div>`;
}

function profileBulletBlock(title, icon, items, opts = {}) {
  if (!items || !items.length) return "";
  const max = opts.maxItems ?? items.length;
  const slice = items.slice(0, max);
  return `
    <div class="jp-block jp-block-compact">
      <h4><span>${icon}</span> ${escapeHtml(title)}</h4>
      <ul class="jp-bullets-tight">${slice.map((i) => `<li>${escapeHtml(i)}</li>`).join("")}</ul>
    </div>`;
}

function renderKeywordSection(resumeKw, atsKw) {
  const r = resumeKw || [];
  const a = atsKw || [];
  const atsOnly = a.filter(
    (t) => !r.some((x) => x.toLowerCase() === t.toLowerCase() || x.toLowerCase().includes(t))
  );
  if (!r.length && !atsOnly.length) return "";
  if (r.length && !atsOnly.length) {
    return `<div class="jp-section kw"><h4>Keywords</h4><p class="jp-kw-hint">Skill tags for resume bullets</p><div class="jp-chips">${chipList(r, "chip kw")}</div></div>`;
  }
  if (!r.length && atsOnly.length) {
    return `<div class="jp-section kw"><h4>ATS tokens</h4><div class="jp-chips">${chipList(atsOnly, "chip ats")}</div></div>`;
  }
  return `<div class="jp-section kw"><h4>Keywords</h4>
    <p class="jp-kw-hint"><strong>Resume</strong> — emphasize in bullets</p>
    <div class="jp-chips">${chipList(r, "chip kw")}</div>
    <p class="jp-kw-hint"><strong>ATS only</strong> — extra parser tokens</p>
    <div class="jp-chips">${chipList(atsOnly, "chip ats")}</div>
  </div>`;
}

function renderJobProfile(p, targetEl) {
  const el = targetEl || $("#jobProfileView");
  if (!el) {
    console.warn("jobProfileView missing — hard refresh the page (Cmd+Shift+R)");
    return;
  }
  const hasContent =
    p &&
    (p.job_title ||
      p.company ||
      (p.must_have_skills || []).length ||
      (p.languages || []).length ||
      (p.domain_expertise || []).length);
  if (!hasContent) {
    el.classList.add("hidden");
    return;
  }
  el.classList.remove("hidden");
  lastJobProfile = p;

  const yrs = p.years_experience_required || {};
  let yearsLabel = "";
  if (yrs.min != null && yrs.preferred != null) {
    yearsLabel = `${yrs.min}–${yrs.preferred} yrs`;
  } else if (yrs.min != null) {
    yearsLabel = `${yrs.min}+ yrs`;
  } else if (yrs.preferred != null) {
    yearsLabel = `up to ${yrs.preferred} yrs`;
  }

  const comp = p.compensation || {};
  let compLabel = "";
  if (comp.min != null || comp.max != null) {
    const cur = comp.currency || "";
    compLabel = [comp.min, comp.max].filter((x) => x != null).join(" – ");
    if (cur) compLabel = `${cur} ${compLabel}`;
  }

  el.innerHTML = `
    <div class="jp-header">
      <div class="jp-header-main">
        <h3 class="jp-title">${escapeHtml(p.job_title || "Role")}</h3>
        <p class="jp-company">${escapeHtml(p.company || "Company")}</p>
      </div>
      <div class="jp-header-badges">
        ${p.seniority ? `<span class="jp-badge seniority">${escapeHtml(p.seniority)}</span>` : ""}
        ${p.engineering_specialization ? `<span class="jp-badge">${escapeHtml(p.engineering_specialization)}</span>` : ""}
        ${p.domain_category ? `<span class="jp-badge domain">${escapeHtml(p.domain_category)}</span>` : ""}
        ${yearsLabel ? `<span class="jp-badge years">${escapeHtml(yearsLabel)}</span>` : ""}
        ${p.employment_type ? `<span class="jp-badge">${escapeHtml(p.employment_type)}</span>` : ""}
      </div>
    </div>

    <div class="jp-meta-grid">
      ${profileMeta("Location", p.location)}
      ${profileMeta("Remote", p.remote_type)}
      ${profileMeta("Visa", p.visa_sponsorship)}
      ${profileMeta("Pay", compLabel)}
    </div>

    <div class="jp-section must">
      <h4>Hard requirements</h4>
      <div class="jp-chips must">${chipList(p.hard_requirements?.length ? p.hard_requirements : p.must_have_skills, "chip must")}</div>
    </div>
    ${
      (p.preferred_qualifications || p.nice_to_have_skills || []).length
        ? `<div class="jp-section nice"><h4>Preferred qualifications</h4><div class="jp-chips">${chipList(p.preferred_qualifications?.length ? p.preferred_qualifications : p.nice_to_have_skills, "chip nice")}</div></div>`
        : ""
    }
    ${
      (p.hiring_priorities || []).length
        ? `<div class="jp-section"><h4>Hiring priorities</h4><div class="jp-chips">${chipList(p.hiring_priorities, "chip domain")}</div></div>`
        : ""
    }

    <div class="jp-tech-grid">
      ${profileTechGroup("Languages", "⌁", p.languages)}
      ${profileTechGroup("Frameworks", "◇", p.frameworks)}
      ${profileTechGroup("Databases", "▣", p.databases)}
      ${profileTechGroup("Cloud", "☁", p.cloud)}
      ${profileTechGroup("Infra / DevOps", "⚙", p.infra_devops)}
      ${profileTechGroup("Messaging", "⇄", p.messaging_streaming)}
      ${profileTechGroup("Observability", "◉", p.observability)}
      ${profileTechGroup("Testing", "🧪", p.testing, "warn")}
      ${profileTechGroup("Security", "🔒", p.security)}
    </div>

    ${
      (p.domain_expertise || []).length
        ? `<div class="jp-domain">${chipList(p.domain_expertise, "chip domain")}</div>`
        : ""
    }

    <div class="jp-blocks">
      ${profileBulletBlock("Responsibilities", "→", p.responsibilities_specific, { maxItems: 5 })}
      ${profileBulletBlock("Scale", "↗", p.scale_signals)}
      ${profileBulletBlock("Leadership", "↑", p.leadership_signals)}
      ${profileBulletBlock("Architecture", "⬡", p.architectural_patterns)}
      ${profileBulletBlock("Operational maturity", "◎", p.operational_maturity_signals)}
      ${profileBulletBlock("Education", "🎓", p.education_requirements)}
    </div>

    ${renderKeywordSection(p.keywords_for_resume, p.keywords_for_ats)}
    ${
      (p.low_confidence_observations || []).length
        ? `<div class="jp-section low-conf"><h4>Low confidence</h4><ul class="jp-bullets muted jp-bullets-tight">${(p.low_confidence_observations || []).map((b) => `<li>${escapeHtml(b)}</li>`).join("")}</ul></div>`
        : ""
    }
  `;

  const jsonEl = $("#jobProfileJson");
  if (jsonEl) {
    jsonEl.textContent = JSON.stringify(p, null, 2);
    jsonEl.classList.remove("hidden");
  }
}

function renderTagList(items, cls) {
  if (!items || !items.length) return `<span class="tag empty">—</span>`;
  return items
    .map((t) => `<span class="tag ${cls}">${escapeHtml(t)}</span>`)
    .join("");
}

function renderStackRow(row) {
  const cls =
    row.status === "have"
      ? "have"
      : row.status === "partial"
        ? "partial"
        : "gap";
  const icon = row.status === "have" ? "✓" : row.status === "partial" ? "~" : "✗";
  const note = row.note ? ` <span class="hint">(${escapeHtml(row.note)})</span>` : "";
  return `<div class="stack-row ${cls}"><span class="stack-icon">${icon}</span><span>${escapeHtml(row.name)}${note}</span></div>`;
}

function setSlugDisplay(slug, key) {
  const el = $("#slugDisplay");
  if (!slug) {
    el.textContent = "";
    return;
  }
  el.textContent = `Files: ${slug}.tex · ${slug}.pdf`;
  el.title = key ? `DB key: ${key}` : "";
}

function formatDualScores(fit) {
  const rules = fit.rules_score ?? fit.score ?? 0;
  const ds =
    fit.deepseek_score != null && fit.deepseek_score !== ""
      ? fit.deepseek_score
      : null;
  if (ds == null) return { primary: rules, html: `${rules}<span class="pct">%</span>`, dual: false };
  const delta = ds - rules;
  const deltaHint =
    delta === 0 ? "" : delta > 0 ? ` (+${delta} DS)` : ` (${delta} DS)`;
  return {
    primary: rules,
    html: `<span class="dual-score-rules" title="Rules caps">${rules}</span><span class="dual-score-sep">/</span><span class="dual-score-ds" title="DeepSeek rubric">${ds}</span><span class="pct">%</span>`,
    dual: true,
    deltaHint,
  };
}

function renderAnalysis(a) {
  const fit = a.fit || {};
  const sections = a.sections || [];
  const dual = formatDualScores(fit);
  const score = dual.primary;
  const tone =
    fit.tone ||
    (score >= 75 ? "good" : score >= 50 ? "ok" : score >= 30 ? "warn" : "bad");
  const stack = fit.stack || a.required_stack || [];
  const scoring = fit.scoring || {};
  const dsBlock = scoring.deepseek;

  const matching =
    fit.score_drivers_up?.length ? fit.score_drivers_up : fit.have || [];
  const lowers =
    fit.score_drivers_down?.length ? fit.score_drivers_down : fit.gaps || [];
  const improve = fit.resume_boosters || [];

  const canApply = (a.can_apply || "maybe").toLowerCase();
  const applyTone =
    canApply === "yes" ? "good" : canApply === "no" ? "bad" : "warn";
  const applyLabel =
    canApply === "yes"
      ? "Can apply"
      : canApply === "no"
        ? "Likely cannot apply"
        : "Apply — check blockers";

  const dsDrivers =
    dsBlock?.score_drivers_down?.length || dsBlock?.score_drivers_up?.length
      ? `<div class="dual-score-drivers hint">
          <strong>DeepSeek rubric</strong> (v${escapeHtml(dsBlock.rubric_version || "?")}):
          ${dsBlock.language_requirement_type ? ` · ${escapeHtml(dsBlock.language_requirement_type)}` : ""}
          ${(dsBlock.scoring_rules_applied || []).slice(0, 4).map((r) => `<code>${escapeHtml(r)}</code>`).join(" ")}
        </div>`
      : "";

  let html = `
    <div class="match-hero fit-${tone}">
      <div class="match-hero-score">${dual.html}</div>
      <div class="match-hero-meta">
        <div class="match-hero-label">${escapeHtml(fit.label || "Resume match score")}</div>
        <div class="hint">Rules / DeepSeek · ${escapeHtml(a.analyzer || "AI")}${dual.deltaHint ? ` · ${escapeHtml(dual.deltaHint.trim())}` : ""}</div>
        ${fit.deepseek_label ? `<div class="hint">${escapeHtml(fit.deepseek_label)}</div>` : ""}
        ${dsDrivers}
      </div>
    </div>
    <div class="skill-match-strip">
      <span><strong>${fit.skill_match_percentage ?? 0}%</strong> skill coverage</span>
      <span>${fit.direct_skill_match_percentage ?? 0}% direct</span>
      <span>${fit.partial_skill_matches ?? 0} partial</span>
      <span>${fit.skill_gaps ?? 0} gaps</span>
    </div>
    <div class="fit-grid">
      <div class="fit-col match-col">
        <h3>✓ Matching</h3>
        ${
          matching.length
            ? `<ul class="analysis-bullets compact">${matching
                .map((b) => `<li>${escapeHtml(b)}</li>`)
                .join("")}</ul>`
            : `<p class="hint">None called out.</p>`
        }
      </div>
      <div class="fit-col down-col">
        <h3>↓ Lowers score</h3>
        ${
          lowers.length
            ? `<ul class="analysis-bullets compact">${lowers
                .map((b) => `<li>${escapeHtml(b)}</li>`)
                .join("")}</ul>`
            : `<p class="hint">No major gaps flagged.</p>`
        }
      </div>
      <div class="fit-col boost-col">
        <h3>↑ Improve</h3>
        ${
          improve.length
            ? `<ul class="analysis-bullets compact">${improve
                .map((b) => `<li>${escapeHtml(b)}</li>`)
                .join("")}</ul>`
            : `<p class="hint">Re-run analyze if empty.</p>`
        }
      </div>
    </div>
  `;

  if (fit.partial_matches?.length) {
    html += `<div class="analysis-card inline-card">
      <h3>Partial / adjacent</h3>
      <div class="tag-row">${renderTagList(fit.partial_matches, "partial")}</div>
    </div>`;
  }

  if (dual.dual && scoring.rules && dsBlock?.score != null) {
    const langGroups = (dsBlock.language_groups || [])
      .map(
        (g) =>
          `${escapeHtml(g.type || "")}: [${(g.options || []).map(escapeHtml).join(", ")}] → ${escapeHtml((g.satisfied_by || []).join(", ") || g.status || "")}`
      )
      .join("<br>");
    html += `<div class="analysis-card inline-card dual-score-compare">
      <h3>Score comparison</h3>
      <div class="fit-grid">
        <div class="fit-col">
          <h4>Rules (${scoring.rules.score}%)</h4>
          <ul class="analysis-bullets compact">${(scoring.rules.score_drivers_down || [])
            .slice(0, 4)
            .map((b) => `<li>${escapeHtml(b)}</li>`)
            .join("") || "<li class='hint'>—</li>"}</ul>
        </div>
        <div class="fit-col">
          <h4>DeepSeek (${dsBlock.score}%)</h4>
          <ul class="analysis-bullets compact">${(dsBlock.score_drivers_down || [])
            .slice(0, 4)
            .map((b) => `<li>${escapeHtml(b)}</li>`)
            .join("") || "<li class='hint'>—</li>"}</ul>
          ${langGroups ? `<p class="hint">${langGroups}</p>` : ""}
        </div>
      </div>
    </div>`;
  }

  html += `
    <div class="fit-banner fit-${applyTone} apply-banner slim-banner">
      <div class="fit-score apply-verdict">${canApply === "yes" ? "✓" : canApply === "no" ? "✗" : "?"}</div>
      <div class="fit-meta">
        <strong>${applyLabel}</strong>
        <span class="hint">${escapeHtml(a.apply_summary || "")}</span>
      </div>
    </div>
  `;

  const blockers = a.apply_blockers || [];
  if (blockers.length) {
    html += `<div class="analysis-card blockers-card"><h3>Apply blockers</h3><ul class="analysis-bullets compact">${blockers
      .map((b) => `<li>${escapeHtml(b)}</li>`)
      .join("")}</ul></div>`;
  }

  if (stack.length) {
    html += `<div class="analysis-card stack-card"><h3>Tech stack vs resume</h3>
      <div class="stack-list">${stack.map(renderStackRow).join("")}</div></div>`;
  }

  if (fit.hard_requirements?.length) {
    html += `<div class="analysis-card"><h3>Hard requirements</h3><ul class="analysis-bullets compact">`;
    for (const hr of fit.hard_requirements) {
      const st = hr.status || "verify";
      html += `<li><span class="req-badge ${st}">${st}</span> ${escapeHtml(hr.text)}</li>`;
    }
    html += `</ul></div>`;
  }

  return html;
}

function escapeHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function escapeAttr(s) {
  return escapeHtml(s).replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function showLlmPrompt(prompt, htmlStatsEl, detailsEl, systemEl, userEl) {
  if (!prompt) {
    detailsEl?.classList.add("hidden");
    return;
  }
  detailsEl?.classList.remove("hidden");
  if (htmlStatsEl && prompt.html_stats) {
    const s = prompt.html_stats;
    htmlStatsEl.textContent =
      `Fetch: ${s.fetch_method || "?"} · HTML ${s.chars} chars` +
      (s.rendered_text_words ? ` · ${s.rendered_text_words} browser words` : "") +
      (prompt.provider ? ` · ${prompt.provider}` : "");
  }
  if (systemEl) systemEl.textContent = prompt.system || "";
  if (userEl) userEl.textContent = prompt.user || "";
}

function currentJobPreviewPayload() {
  if (selectedDiscoverJob && !$("#discoverDetail")?.classList.contains("hidden")) {
    return {
      job_link: selectedDiscoverJob.job_link || "",
      company: selectedDiscoverJob.company || "",
      role_title: selectedDiscoverJob.job_title || "",
    };
  }
  const f = $("#jobForm");
  if (f) {
    return {
      job_link: f.job_link?.value?.trim() || "",
      company: f.company?.value?.trim() || "",
      role_title: f.role_title?.value?.trim() || "",
      slug: lastSlug,
    };
  }
  return {};
}

async function resolveCurrentResumePreview() {
  const res = await api("/api/resume/preview", {
    method: "POST",
    body: JSON.stringify(currentJobPreviewPayload()),
  });
  if (res.kind === "job") currentResumeUrl = res.pdf_url;
  if (res.kind === "base") currentResumeUrl = baseResumeUrl || res.pdf_url;
  return res;
}

async function openResumeModal(opts = {}) {
  let url = opts.url || "";
  let titleText = opts.title || "";
  if (!url) {
    try {
      const preview = await resolveCurrentResumePreview();
      url = preview.pdf_url;
      titleText = preview.kind === "job" ? "Resume for this job" : "Base resume";
    } catch (e) {
      alert(e.message || "No resume PDF yet.");
      return;
    }
  }
  if (!url) {
    alert("No resume PDF yet — generate or compile base resume first.");
    return;
  }
  const modal = $("#resumeModal");
  const frame = $("#resumeModalFrame");
  const title = $("#resumeModalTitle");
  if (!modal || !frame) return;
  if (title) {
    title.textContent =
      titleText || (url === baseResumeUrl ? "Base resume" : "Resume for this job");
  }
  frame.src = url + (url.includes("?") ? "&" : "?") + "t=" + Date.now();
  modal.classList.remove("hidden");
}

$$("[data-close-modal]").forEach((el) => {
  el.addEventListener("click", closeResumeModal);
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#resumeModal")?.classList.contains("hidden")) {
    closeResumeModal();
  }
  if (e.key === "Escape" && !$("#boardUrlModal")?.classList.contains("hidden")) {
    closeBoardUrlModal();
  }
});

$("#btnViewResume").addEventListener("click", () => openResumeModal());
$("#btnGlobalViewResume")?.addEventListener("click", () => openResumeModal());

async function fetchJobFromUrl(link) {
  const status = $("#fetchStatus");
  const errEl = $("#applyEntryError");
  showApplyLoader();
  try {
    const res = await api("/api/fetch-job", {
      method: "POST",
      body: JSON.stringify({ job_link: link }),
    });
    lastJobLink = normalizeLink(link);
    const f = $("#jobForm");
    f.job_link.value = link;
    if (res.company) f.company.value = res.company;
    if (res.role_title) f.role_title.value = res.role_title;
    if (res.job_profile) renderJobProfile(res.job_profile);
    if (res.jd_text) f.jd_text.value = res.jd_text;
    if (res.slug) {
      lastSlug = res.slug;
      setSlugDisplay(res.slug, res.job_link_key);
    }
    if (res.saved_to_to_apply) {
      discoverBucket = "liked";
      loadDiscoverJobs();
    }
    const parts = [];
    if (res.llm_error === "insufficient_balance") {
      parts.push(
        "DeepSeek balance is too low for structured extract. Page text was loaded when possible — top up at platform.deepseek.com or add OPENAI_API_KEY in .env."
      );
    } else if (res.status_message) {
      parts.push(res.status_message);
    } else if (res.warnings?.length) {
      parts.push(res.warnings[0]);
    }
    if (res.used_fallback && res.jd_text?.trim().length >= 80) {
      parts.push("Edit company/role if needed, then Analyze or paste a cleaner JD.");
    } else if (!res.ok) {
      parts.push("Review fields below or paste the full JD manually.");
    }
    if (res.saved_to_to_apply) {
      parts.push("Saved to Jobs → To apply.");
    }
    const isWarn =
      !res.ok || res.llm_error || (res.warnings?.length && res.extractor === "none");
    status.className = isWarn ? "hint warn" : "hint ok";
    status.textContent = parts.filter(Boolean).join(" ");
    showLlmPrompt(
      res.llm_prompt,
      $("#fetchHtmlStats"),
      $("#fetchPromptDetails"),
      $("#fetchPromptSystem"),
      $("#fetchPromptUser")
    );
    revealApplyWorkspace(link);
    return res;
  } catch (e) {
    hideApplyLoader();
    setHidden($("#applyEntry"), false);
    if (errEl) {
      errEl.textContent = e.message;
      errEl.classList.remove("hidden");
    }
    if (status) {
      status.className = "hint warn";
      status.textContent = e.message;
    }
    throw e;
  }
}

$("#applyUrlForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const link = $("#applyUrlInput")?.value?.trim();
  if (!link) return;
  try {
    await fetchJobFromUrl(link);
  } catch {
    /* error shown in applyEntryError */
  }
});

$("#btnApplyChangeUrl")?.addEventListener("click", () => {
  const link = $("#jobForm")?.job_link?.value?.trim() || "";
  clearJobState();
  showApplyEntry();
  const inp = $("#applyUrlInput");
  if (inp && link) inp.value = link;
});

$("#btnAnalyze").addEventListener("click", async () => {
  const d = formData();
  if (!d.company || !d.role_title) return alert("Company and role required");
  if (d.jd_text.length < 20) return alert("JD too short");
  $("#btnAnalyze").disabled = true;
  try {
    const res = await withLoader("Analyzing JD vs your resume…", () =>
      api("/api/analyze", { method: "POST", body: JSON.stringify(d) })
    );
    lastSlug = res.slug;
    setSlugDisplay(res.slug, res.job_link_key);
    $("#analysisBox").classList.remove("hidden");
    $("#analysisContent").innerHTML = renderAnalysis(res.analysis);
    if (res.saved_to_to_apply) {
      discoverBucket = "liked";
      loadDiscoverJobs();
    }
  } catch (e) {
    alert(e.message);
  } finally {
    $("#btnAnalyze").disabled = false;
  }
});

async function runGenerate(endpoint, btn) {
  const d = formData();
  if (!d.job_link) return alert("Job link is required");
  if (!d.company || !d.role_title) return alert("Company and role required");
  if (d.jd_text.length < 20) return alert("JD too short");
  btn.disabled = true;
  try {
    const res = await withLoader("Generating LaTeX & compiling PDF…", () =>
      api(endpoint, {
        method: "POST",
        body: JSON.stringify({ ...d, slug: lastSlug }),
      })
    );
    lastSlug = res.slug;
    setSlugDisplay(res.slug, res.job_link_key);
    const analysis = res.analysis || res.application?.analysis_json;
    if (analysis) {
      const a = typeof analysis === "object" ? analysis : JSON.parse(analysis);
      $("#analysisBox").classList.remove("hidden");
      $("#analysisContent").innerHTML = renderAnalysis(a);
    }
    if (res.pdf_url) {
      currentResumeUrl = res.pdf_url;
    }
    $("#resultBox").classList.remove("hidden");
    $("#resultPaths").textContent = `Slug: ${res.slug}\nTeX: ${res.tex_path}\nPDF: ${res.pdf_path || "(compile failed)"}`;
    $("#compileLog").textContent = res.compile_log || "";
    loadApplications();
  } catch (e) {
    alert(e.message);
  } finally {
    btn.disabled = false;
  }
}

$("#btnGenerate").addEventListener("click", () =>
  runGenerate("/api/generate", $("#btnGenerate"))
);

$("#btnApplyFeedback").addEventListener("click", () => {
  const d = formData();
  if (!d.feedback || d.feedback.length < 10) return alert("Write feedback first");
  runGenerate("/api/apply-feedback", $("#btnApplyFeedback"));
});

async function loadApplications() {
  const apps = await api("/api/applications");
  const el = $("#applicationsList");
  if (!apps.length) {
    el.innerHTML = "<p class='hint'>No applications yet.</p>";
    return;
  }
  el.innerHTML = apps
    .map(
      (a) => `
    <div class="app-row" data-slug="${a.slug}">
      <div class="app-row-main">
        <strong>${escapeHtml(a.company)}</strong> — ${escapeHtml(a.role_title)}<br/>
        <span class="hint">${a.status}${a.applied_date ? ` · ${escapeHtml(a.applied_date)}` : ""}</span>
      </div>
      <button type="button" class="reaction-btn app-restore" data-slug="${escapeHtml(a.slug)}" title="Return to Jobs list">
        <span class="reaction-icon">↩</span><span>Jobs</span>
      </button>
    </div>`
    )
    .join("");
  el.querySelectorAll(".app-row-main").forEach((row) => {
    row.addEventListener("click", () => openApplication(row.closest(".app-row")?.dataset.slug));
  });
  el.querySelectorAll(".app-restore").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      restoreApplicationToTracker(btn.dataset.slug);
    });
  });
}

async function openApplication(slug) {
  const a = await api(`/api/applications/${slug}`);
  $("#appDetail").classList.remove("hidden");
  const f = $("#appDetailForm");
  f.slug.value = slug;
  f.company_email.value = a.company_email || "";
  f.applied_date.value = a.applied_date || "";
  f.status.value = a.status || "draft";
  f.user_notes.value = a.user_notes || "";
  const restoreBtn = $("#btnAppRestoreTracker");
  if (restoreBtn) {
    restoreBtn.dataset.slug = slug;
    restoreBtn.disabled = !a.job_link;
  }
}

async function restoreApplicationToTracker(slug) {
  if (!slug) return;
  try {
    await api(`/api/applications/${encodeURIComponent(slug)}/restore-tracker`, {
      method: "POST",
    });
    $("#appDetail")?.classList.add("hidden");
    await loadApplications();
    discoverBucket = "new";
    await loadDiscoverJobs();
    const tab = $('[data-tab="discover"]');
    if (tab) {
      $$(".tab").forEach((b) => b.classList.remove("active"));
      $$(".panel").forEach((p) => p.classList.remove("active"));
      tab.classList.add("active");
      $("#panel-discover")?.classList.add("active");
    }
  } catch (e) {
    alert(e.message);
  }
}

$("#btnAppRestoreTracker")?.addEventListener("click", () => {
  const slug = $("#appDetailForm")?.slug?.value || $("#btnAppRestoreTracker")?.dataset.slug;
  if (slug) restoreApplicationToTracker(slug);
});

$("#appDetailForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  try {
    await withLoader("Saving…", () =>
      api(`/api/applications/${f.slug.value}`, {
        method: "PATCH",
        body: JSON.stringify({
          company_email: f.company_email.value,
          applied_date: f.applied_date.value,
          job_link: null,
          status: f.status.value,
          user_notes: f.user_notes.value,
        }),
      })
    );
    loadApplications();
  } catch (err) {
    alert(err.message);
  }
});

async function loadBaseResumeEditor() {
  const editor = $("#baseResumeEditor");
  if (!editor) return;
  try {
    const res = await api("/api/base-resume/tex");
    editor.value = res.content || "";
    refreshBaseResumePdf();
    setSaveStatus($("#baseResumeStatus"), "PDF loaded", true);
  } catch (e) {
    setSaveStatus($("#baseResumeStatus"), e.message, false);
  }
}

function refreshBaseResumePdf(url) {
  const frame = $("#baseResumeFrame");
  const pdfUrl = url || baseResumeUrl || "/api/download/base";
  if (frame) {
    frame.src = pdfUrl + (pdfUrl.includes("?") ? "&" : "?") + "t=" + Date.now();
  }
}

$("#btnBaseLoad")?.addEventListener("click", loadBaseResumeEditor);

$("#btnBaseRewrite")?.addEventListener("click", async () => {
  const instructions = ($("#baseResumeInstructions")?.value || "").trim();
  if (instructions.length < 3) return alert("Write pointers first");
  const btn = $("#btnBaseRewrite");
  btn.disabled = true;
  try {
    const rewrite = await withLoader("DeepSeek is updating your base resume…", () =>
      api("/api/base-resume/rewrite", {
        method: "POST",
        body: JSON.stringify({
          instructions,
          current_tex: $("#baseResumeEditor")?.value || "",
        }),
      })
    );
    $("#baseResumeEditor").value = rewrite.content || "";
    const res = await withLoader("Saving and refreshing PDF…", () =>
      api("/api/base-resume/tex", {
        method: "PUT",
        body: JSON.stringify({ content: rewrite.content || "", compile: true }),
      })
    );
    if (res.pdf_url) {
      baseResumeUrl = res.pdf_url;
      currentResumeUrl = res.pdf_url;
      refreshBaseResumePdf(res.pdf_url);
    }
    const log = $("#baseCompileLog");
    if (log) {
      log.classList.toggle("hidden", Boolean(res.pdf_url));
      log.textContent = res.compile_log || "";
    }
    setSaveStatus(
      $("#baseResumeStatus"),
      res.pdf_url
        ? `Updated via ${rewrite.provider || "AI"} and reloaded PDF`
        : "Updated source, but PDF compile failed",
      Boolean(res.pdf_url)
    );
  } catch (e) {
    setSaveStatus($("#baseResumeStatus"), e.message, false);
  } finally {
    btn.disabled = false;
  }
});

$("#btnBaseSaveCompile")?.addEventListener("click", async () => {
  const content = $("#baseResumeEditor")?.value || "";
  if (content.length < 200) return alert("Resume source is missing");
  const btn = $("#btnBaseSaveCompile");
  btn.disabled = true;
  try {
    const res = await withLoader("Saving and compiling base resume…", () =>
      api("/api/base-resume/tex", {
        method: "PUT",
        body: JSON.stringify({ content, compile: true }),
      })
    );
    if (res.pdf_url) {
      baseResumeUrl = res.pdf_url;
      currentResumeUrl = res.pdf_url;
      refreshBaseResumePdf(res.pdf_url);
    }
    const log = $("#baseCompileLog");
    if (log) {
      log.classList.remove("hidden");
      log.textContent = res.compile_log || "OK";
    }
    setSaveStatus(
      $("#baseResumeStatus"),
      res.pdf_url ? "Saved and compiled base PDF" : "Saved; compile failed",
      Boolean(res.pdf_url)
    );
  } catch (e) {
    setSaveStatus($("#baseResumeStatus"), e.message, false);
  } finally {
    btn.disabled = false;
  }
});

$("#btnBaseViewPdf")?.addEventListener("click", () => {
  openResumeModal({ url: baseResumeUrl || "/api/download/base", title: "Base resume" });
});

async function loadContextList() {
  const { files } = await api("/api/context");
  const list = $("#contextFileList");
  if (!list) return;
  let active = list.querySelector(".nav-picker-item.active")?.dataset.file || files[0];
  list.innerHTML = files
    .map((f) => {
      const meta = CONTEXT_FILE_META[f] || { label: f, desc: "" };
      return `<button type="button" class="nav-picker-item${f === active ? " active" : ""}" data-file="${escapeHtml(f)}" role="tab">
        <span class="nav-picker-title">${escapeHtml(meta.label)}</span>
        <span class="nav-picker-sub">${escapeHtml(f)}</span>
      </button>`;
    })
    .join("");
  list.querySelectorAll(".nav-picker-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      list.querySelectorAll(".nav-picker-item").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadContextFile(btn.dataset.file);
    });
  });
  if (active && files.includes(active)) loadContextFile(active);
  else if (files.length) loadContextFile(files[0]);
}

const editorLoadedSnapshots = new Map();

function snapshotKeyContext(filename) {
  return `context:${filename}`;
}

function snapshotKeyPrompt(name, part) {
  return `prompt:${name}:${part}`;
}

function isEditorDirty(textarea, snapshotKey) {
  if (!textarea) return false;
  if (!editorLoadedSnapshots.has(snapshotKey)) return false;
  return textarea.value !== editorLoadedSnapshots.get(snapshotKey);
}

async function loadContextFile(name) {
  updateContextMeta(name);
  const { content } = await api(`/api/context/${encodeURIComponent(name)}`);
  const text = content ?? "";
  $("#contextEditor").value = text;
  editorLoadedSnapshots.set(snapshotKeyContext(name), text);
  setSaveStatus($("#contextSaveStatus"), "");
}

function setSaveStatus(el, msg, ok) {
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("ok", ok === true);
  el.classList.toggle("err", ok === false);
  if (msg && ok !== undefined) {
    setTimeout(() => {
      if (el.textContent === msg) {
        el.textContent = "";
        el.classList.remove("ok", "err");
      }
    }, 2500);
  }
}

$("#btnSaveContext").addEventListener("click", async () => {
  const list = $("#contextFileList");
  const filename = list?.querySelector(".nav-picker-item.active")?.dataset.file;
  if (!filename) return;
  try {
    await api(`/api/context/${encodeURIComponent(filename)}`, {
      method: "PUT",
      body: JSON.stringify({
        filename,
        content: $("#contextEditor").value,
      }),
    });
    const text = $("#contextEditor").value;
    editorLoadedSnapshots.set(snapshotKeyContext(filename), text);
    setSaveStatus($("#contextSaveStatus"), "Saved", true);
  } catch (e) {
    setSaveStatus($("#contextSaveStatus"), e.message, false);
  }
});

$("#btnResetContext")?.addEventListener("click", async () => {
  const list = $("#contextFileList");
  const filename = list?.querySelector(".nav-picker-item.active")?.dataset.file;
  if (!filename) return;
  const key = snapshotKeyContext(filename);
  const editor = $("#contextEditor");
  if (
    isEditorDirty(editor, key) &&
    !confirm(
      `Restore the shipped default for ${filename}?\n\nUnsaved edits will be lost and the saved file will be overwritten.`
    )
  ) {
    return;
  }
  try {
    const data = await withLoader("Restoring default…", () =>
      api(`/api/context/${encodeURIComponent(filename)}/reset`, { method: "POST" })
    );
    const text = data.content ?? "";
    editor.value = text;
    editorLoadedSnapshots.set(key, text);
    setSaveStatus($("#contextSaveStatus"), "Reset to default", true);
  } catch (e) {
    setSaveStatus($("#contextSaveStatus"), e.message, false);
  }
});

let promptSets = [];
let activePromptSet = "";
let activePromptPart = "system";

const PROMPT_LABELS = {
  extract_job: "Job fetch (extract)",
  analyze_jd: "JD vs resume",
  score_match: "Match score",
  parse_feedback: "Feedback",
  refine_slug: "Slug",
  base_resume_rewrite: "Base resume rewrite",
  infer_role_years: "Crawler years filter",
};

const PROMPT_DESCRIPTIONS = {
  extract_job:
    "Parses job pages into structured JSON for resume tailoring and ATS. Uses rendered browser text when the HTML is an SPA shell.",
  analyze_jd:
    "Compares your base resume to the JD: fit, gaps, keywords, and bullet-level guidance for tailoring.",
  score_match: "Scores discover-feed jobs 0–100 against your profile and match criteria.",
  parse_feedback: "Turns free-text feedback into structured resume edit notes for regeneration.",
  refine_slug: "Suggests a short filesystem-safe slug from company, role, and job URL.",
  base_resume_rewrite: "Rewrites the master LaTeX resume from natural-language instructions.",
  infer_role_years: "Estimates years-of-experience from listing text for crawl filtering.",
};

const PROMPT_PART_LABELS = {
  system: "System instructions",
  user: "User template",
  extra: "Extra rules (appended to system)",
};

const CONTEXT_FILE_META = {
  "candidate_profile.md": {
    label: "Candidate profile",
    desc: "Narrative, strengths, and positioning used in matching and analyze prompts.",
  },
  "experience.json": {
    label: "Experience JSON",
    desc: "Structured roles, bullets, and skills — source of truth for resume content.",
  },
  "profile.md": {
    label: "Profile notes",
    desc: "Additional background and preferences for the AI.",
  },
  "cover-letter-notes.md": {
    label: "Cover letter notes",
    desc: "Talking points and tone guidance for cover letters.",
  },
  "resume_feedback_notes.md": {
    label: "Resume feedback",
    desc: "Standing instructions applied when parsing feedback and regenerating.",
  },
};

function renderFilePathChip(el, fullPath) {
  if (!el) return;
  const slash = fullPath.lastIndexOf("/");
  const prefix = slash >= 0 ? fullPath.slice(0, slash + 1) : "";
  const name = slash >= 0 ? fullPath.slice(slash + 1) : fullPath;
  el.innerHTML = `<span class="file-path-chip" title="${escapeHtml(fullPath)}">${
    prefix ? `<span class="file-path-prefix">${escapeHtml(prefix)}</span>` : ""
  }<span class="file-path-name">${escapeHtml(name)}</span></span>`;
}

function promptPartSuffix(part) {
  return part === "extra" ? ".extra.txt" : `.${part}.txt`;
}

function updatePromptMeta(name, part) {
  renderFilePathChip($("#promptEditorPath"), `prompts/${name}${promptPartSuffix(part)}`);
  const descEl = $("#promptEditorDesc");
  if (descEl) {
    const title = metricsPromptLabel(name);
    const partLabel = PROMPT_PART_LABELS[part] || part;
    const blurb = PROMPT_DESCRIPTIONS[name] || "";
    descEl.innerHTML = `<span class="editor-desc-head"><strong class="editor-desc-title">${escapeHtml(title)}</strong><span class="editor-desc-part">${escapeHtml(partLabel)}</span></span>${
      blurb ? `<span class="editor-desc-body">${escapeHtml(blurb)}</span>` : ""
    }`;
  }
}

function updateContextMeta(filename) {
  renderFilePathChip($("#contextEditorPath"), `config/${filename}`);
  const meta = CONTEXT_FILE_META[filename] || { label: filename, desc: "Editable config file." };
  const descEl = $("#contextEditorDesc");
  if (descEl) {
    descEl.innerHTML = `<strong class="editor-desc-title">${escapeHtml(meta.label)}</strong><span class="editor-desc-body">${escapeHtml(meta.desc)}</span>`;
  }
}

const METRICS_SOURCE_LABELS = {
  discover_auto: "Auto-discover",
  apply_fetch: "Apply · fetch",
  apply_analyze: "Apply · analyze",
  discover_fetch: "Jobs · fetch",
  discover_analyze: "Jobs · analyze",
  generate: "Generate resume",
  apply_feedback: "Apply feedback",
  crawl_years: "Crawl years filter",
  crawl_extract: "Crawl extract",
  slug_refine: "Slug refine",
  base_resume: "Base resume",
};

let metricsCharts = { prompt: null, day: null, source: null, board: null };

function formatTokenCount(n) {
  const v = Number(n) || 0;
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`;
  if (v >= 1000) return `${(v / 1000).toFixed(1)}k`;
  return String(v);
}

function formatUsd(amount) {
  const v = Number(amount) || 0;
  if (v >= 100) return `~$${v.toFixed(0)}`;
  if (v >= 10) return `~$${v.toFixed(2)}`;
  if (v >= 0.01) return `~$${v.toFixed(2)}`;
  if (v > 0) return `~$${v.toFixed(3)}`;
  return "~$0.00";
}

async function refreshTokenFloater() {
  const root = $("#tokenBurnFloater");
  if (!root) return;
  root.classList.add("is-loading");
  try {
    const s = await api("/api/metrics/summary");
    const today = s.today || {};
    const all = s.all_time || {};
    const todayEl = $("#tokenBurnTodayTokens");
    const todayUsd = $("#tokenBurnTodayUsd");
    const allTok = $("#tokenBurnAllTokens");
    const allUsd = $("#tokenBurnAllUsd");
    if (todayEl) todayEl.textContent = formatTokenCount(today.total_tokens);
    if (todayUsd) todayUsd.textContent = formatUsd(today.cost_usd);
    if (allTok) allTok.textContent = formatTokenCount(all.total_tokens);
    if (allUsd) allUsd.textContent = formatUsd(all.cost_usd);
    root.dataset.day = s.day || "";
    const tzLabel = s.label || APP_TZ_LABEL;
    root.title = `Today (${tzLabel}): ${today.total_tokens || 0} tokens (${formatUsd(today.cost_usd)} est.)`;
    const unitEl = root.querySelector(".token-burn-hero-unit");
    if (unitEl) unitEl.textContent = `tokens today (${tzLabel})`;
  } catch (_) {
    const todayEl = $("#tokenBurnTodayTokens");
    if (todayEl) todayEl.textContent = "—";
  } finally {
    root.classList.remove("is-loading");
  }
}

function startTokenFloaterPolling() {
  refreshTokenFloater();
  clearInterval(tokenFloaterTimer);
  tokenFloaterTimer = setInterval(refreshTokenFloater, 20000);
}

$("#btnTokenBurnMetrics")?.addEventListener("click", () => {
  const tab = $('[data-tab="metrics"]');
  if (tab) tab.click();
  loadLlmMetrics();
});

function metricsPromptLabel(name) {
  return PROMPT_LABELS[name] || name;
}

function metricsSourceLabel(name) {
  return METRICS_SOURCE_LABELS[name] || name || "(unknown)";
}

function metricsBoardLabel(name) {
  const n = (name || "").trim();
  return n || "(unknown)";
}

function chartTheme() {
  return {
    text: "#8b9cb3",
    grid: "rgba(42, 53, 72, 0.85)",
    accent: "#38bdf8",
    accent2: "#2dd4bf",
    accent3: "#818cf8",
    fills: [
      "rgba(56, 189, 248, 0.75)",
      "rgba(45, 212, 191, 0.72)",
      "rgba(129, 140, 248, 0.7)",
      "rgba(251, 191, 36, 0.68)",
      "rgba(248, 113, 113, 0.65)",
      "rgba(167, 139, 250, 0.68)",
      "rgba(52, 211, 153, 0.65)",
    ],
  };
}

function ensureChartJs() {
  if (window.Chart) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js";
    s.onload = () => resolve();
    s.onerror = () => reject(new Error("Could not load Chart.js"));
    document.head.appendChild(s);
  });
}

function destroyMetricsCharts() {
  Object.keys(metricsCharts).forEach((k) => {
    if (metricsCharts[k]) {
      metricsCharts[k].destroy();
      metricsCharts[k] = null;
    }
  });
}

function renderMetricsStats(totals) {
  const el = $("#metricsStats");
  if (!el) return;
  const t = totals || {};
  const cards = [
    { label: "Total tokens", value: formatTokenCount(t.total_tokens), sub: "all time" },
    { label: "API calls", value: String(t.calls || 0), sub: `${t.ok_calls || 0} ok · ${t.failed_calls || 0} failed` },
    { label: "Prompt tokens", value: formatTokenCount(t.prompt_tokens), sub: "input side" },
    { label: "Completion tokens", value: formatTokenCount(t.completion_tokens), sub: "output side" },
  ];
  el.innerHTML = cards
    .map(
      (c) => `
    <div class="metrics-stat-card">
      <span class="metrics-stat-label">${escapeHtml(c.label)}</span>
      <span class="metrics-stat-value">${escapeHtml(c.value)}</span>
      <span class="metrics-stat-sub">${escapeHtml(c.sub)}</span>
    </div>`
    )
    .join("");
}

function renderMetricsBoardStats(totals) {
  const el = $("#metricsBoardStats");
  if (!el) return;
  const t = totals || {};
  const cards = [
    { label: "Jobs detected", value: String(t.total || 0), sub: "all boards" },
    { label: "Liked", value: String(t.liked || 0), sub: "to apply" },
    { label: "Applied", value: String(t.applied || 0), sub: "marked applied" },
    { label: "Skipped", value: String(t.disliked || 0), sub: "user skipped" },
    { label: "Not scanned", value: String(t.not_scanned || 0), sub: "pre-LLM gate" },
    { label: "Analyzed", value: String(t.analyzed || 0), sub: "has JD analysis" },
    { label: "Pending", value: String(t.pending || 0), sub: "awaiting analyze" },
  ];
  el.innerHTML = cards
    .map(
      (c) => `
    <div class="metrics-stat-card">
      <span class="metrics-stat-label">${escapeHtml(c.label)}</span>
      <span class="metrics-stat-value">${escapeHtml(c.value)}</span>
      <span class="metrics-stat-sub">${escapeHtml(c.sub)}</span>
    </div>`
    )
    .join("");
}

function renderMetricsBoardTable(rows) {
  const el = $("#metricsBoardTable");
  if (!el) return;
  if (!rows?.length) {
    el.innerHTML =
      '<p class="hint metrics-empty">No discovered jobs yet. Run a crawl or fetch jobs from Discover.</p>';
    return;
  }
  const th = (label) => `<th>${escapeHtml(label)}</th>`;
  el.innerHTML = `<table class="metrics-table metrics-board-table">
    <thead><tr>${th("Board")}${th("Total")}${th("Liked")}${th("Applied")}${th("Skipped")}${th("Not scanned")}${th("Analyzed")}${th("Pending")}${th("Analyzing")}${th("Failed")}</tr></thead>
    <tbody>${rows
      .map(
        (r) => `<tr>
      <td>${escapeHtml(metricsBoardLabel(r.board))}</td>
      <td class="metrics-num">${r.total || 0}</td>
      <td class="metrics-num">${r.liked || 0}</td>
      <td class="metrics-num">${r.applied || 0}</td>
      <td class="metrics-num">${r.disliked || 0}</td>
      <td class="metrics-num">${r.not_scanned || 0}</td>
      <td class="metrics-num">${r.analyzed || 0}</td>
      <td class="metrics-num">${r.pending || 0}</td>
      <td class="metrics-num">${r.analyzing || 0}</td>
      <td class="metrics-num">${r.analysis_failed || 0}</td>
    </tr>`
      )
      .join("")}</tbody></table>`;
}

function renderMetricsTopJobs(rows) {
  const el = $("#metricsTopJobs");
  if (!el) return;
  if (!rows?.length) {
    el.innerHTML = '<p class="hint metrics-empty">No job-linked usage yet.</p>';
    return;
  }
  el.innerHTML = `<table class="metrics-table">
    <thead><tr><th>Company</th><th>Role</th><th>Calls</th><th>Tokens</th></tr></thead>
    <tbody>${rows
      .map(
        (r) => `<tr>
      <td>${escapeHtml(r.company || "—")}</td>
      <td>${escapeHtml((r.role_title || "").slice(0, 48) || "—")}</td>
      <td>${r.calls}</td>
      <td class="metrics-num">${formatTokenCount(r.total_tokens)}</td>
    </tr>`
      )
      .join("")}</tbody></table>`;
}

function renderMetricsRecent(rows) {
  const el = $("#metricsRecentTable");
  if (!el) return;
  if (!rows?.length) {
    el.innerHTML = '<p class="hint metrics-empty">No LLM calls recorded yet. Fetch or analyze a job to start tracking.</p>';
    return;
  }
  el.innerHTML = `<table class="metrics-table metrics-table-recent">
    <thead><tr><th>When</th><th>Prompt</th><th>Source</th><th>Job</th><th>In</th><th>Out</th><th>Total</th></tr></thead>
    <tbody>${rows
      .map((r) => {
        const when = formatDateTimeIST(r.created_at);
        const job = [r.company, r.role_title].filter(Boolean).join(" · ") || (r.job_link || "").slice(0, 40) || "—";
        const ok = r.ok !== 0 && r.ok !== false;
        return `<tr class="${ok ? "" : "metrics-row-fail"}">
      <td class="metrics-when">${escapeHtml(when)}</td>
      <td>${escapeHtml(metricsPromptLabel(r.prompt_set))}</td>
      <td>${escapeHtml(metricsSourceLabel(r.source))}</td>
      <td class="metrics-job-cell" title="${escapeHtml(job)}">${escapeHtml(job.slice(0, 56))}${job.length > 56 ? "…" : ""}</td>
      <td class="metrics-num">${formatTokenCount(r.prompt_tokens)}</td>
      <td class="metrics-num">${formatTokenCount(r.completion_tokens)}</td>
      <td class="metrics-num metrics-total">${formatTokenCount(r.total_tokens)}</td>
    </tr>`;
      })
      .join("")}</tbody></table>`;
}

function buildMetricsCharts(data) {
  const theme = chartTheme();
  Chart.defaults.color = theme.text;
  Chart.defaults.borderColor = theme.grid;
  Chart.defaults.font.family = '"SF Pro Text", system-ui, sans-serif';

  const byPrompt = data.by_prompt_set || [];
  const promptCtx = document.getElementById("chartByPrompt");
  if (promptCtx) {
    metricsCharts.prompt = new Chart(promptCtx, {
      type: "doughnut",
      data: {
        labels: byPrompt.map((r) => metricsPromptLabel(r.prompt_set)),
        datasets: [
          {
            data: byPrompt.map((r) => r.total_tokens || 0),
            backgroundColor: theme.fills,
            borderColor: "rgba(15, 20, 28, 0.9)",
            borderWidth: 2,
            hoverOffset: 6,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12, padding: 14 } },
          tooltip: {
            callbacks: {
              label: (ctx) => ` ${formatTokenCount(ctx.raw)} tokens (${byPrompt[ctx.dataIndex]?.calls || 0} calls)`,
            },
          },
        },
      },
    });
  }

  const byDay = data.by_day || [];
  const dayCtx = document.getElementById("chartByDay");
  if (dayCtx) {
    metricsCharts.day = new Chart(dayCtx, {
      type: "line",
      data: {
        labels: byDay.map((r) => (r.day || "").slice(5)),
        datasets: [
          {
            label: "Total tokens",
            data: byDay.map((r) => r.total_tokens || 0),
            borderColor: theme.accent,
            backgroundColor: "rgba(56, 189, 248, 0.12)",
            fill: true,
            tension: 0.35,
            pointRadius: 3,
            pointHoverRadius: 5,
            pointBackgroundColor: theme.accent2,
            pointBorderColor: "#0f1419",
            pointBorderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { grid: { color: theme.grid } },
          y: { beginAtZero: true, grid: { color: theme.grid } },
        },
        plugins: { legend: { display: false } },
      },
    });
  }

  const bySource = data.by_source || [];
  const srcCtx = document.getElementById("chartBySource");
  if (srcCtx) {
    metricsCharts.source = new Chart(srcCtx, {
      type: "bar",
      data: {
        labels: bySource.map((r) => metricsSourceLabel(r.source === "(unknown)" ? "" : r.source)),
        datasets: [
          {
            label: "Tokens",
            data: bySource.map((r) => r.total_tokens || 0),
            backgroundColor: theme.fills,
            borderColor: theme.accent,
            borderWidth: 1,
            borderRadius: 6,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { beginAtZero: true, grid: { color: theme.grid } },
          y: { grid: { display: false } },
        },
        plugins: { legend: { display: false } },
      },
    });
  }

  const byBoard = data.by_board || [];
  const boardCtx = document.getElementById("chartByBoard");
  if (boardCtx) {
    if (!byBoard.length) {
      metricsCharts.board = null;
    } else {
      metricsCharts.board = new Chart(boardCtx, {
        type: "bar",
        data: {
          labels: byBoard.map((r) => metricsBoardLabel(r.board)),
          datasets: [
            {
              label: "Pending",
              data: byBoard.map((r) => r.stack_pending || 0),
              backgroundColor: "rgba(139, 156, 179, 0.78)",
              stack: "pipeline",
            },
            {
              label: "Not scanned",
              data: byBoard.map((r) => r.stack_not_scanned || 0),
              backgroundColor: "rgba(251, 191, 36, 0.82)",
              stack: "pipeline",
            },
            {
              label: "Analyzed (inbox)",
              data: byBoard.map((r) => r.stack_analyzed || 0),
              backgroundColor: "rgba(129, 140, 248, 0.78)",
              stack: "pipeline",
            },
            {
              label: "Liked",
              data: byBoard.map((r) => r.stack_liked || 0),
              backgroundColor: "rgba(45, 212, 191, 0.82)",
              stack: "pipeline",
            },
            {
              label: "Applied",
              data: byBoard.map((r) => r.stack_applied || 0),
              backgroundColor: "rgba(52, 211, 153, 0.85)",
              stack: "pipeline",
            },
            {
              label: "Skipped",
              data: byBoard.map((r) => r.stack_disliked || 0),
              backgroundColor: "rgba(248, 113, 113, 0.8)",
              stack: "pipeline",
            },
          ],
        },
        options: {
          indexAxis: "y",
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            x: { stacked: true, beginAtZero: true, grid: { color: theme.grid } },
            y: { stacked: true, grid: { display: false } },
          },
          plugins: {
            legend: { position: "bottom", labels: { color: theme.text, boxWidth: 12 } },
          },
        },
      });
    }
  }
}

async function loadLlmMetrics() {
  const stats = $("#metricsStats");
  if (stats) stats.innerHTML = '<p class="hint metrics-loading">Loading metrics…</p>';
  try {
    await ensureChartJs();
    const data = await api("/api/metrics/usage");
    destroyMetricsCharts();
    renderMetricsStats(data.totals);
    renderMetricsBoardStats(data.board_totals);
    renderMetricsBoardTable(data.by_board);
    renderMetricsTopJobs(data.by_job);
    renderMetricsRecent(data.recent);
    buildMetricsCharts(data);
    refreshTokenFloater();
  } catch (e) {
    destroyMetricsCharts();
    if (stats) stats.innerHTML = `<p class="hint metrics-empty">${escapeHtml(e.message)}</p>`;
  }
}

$("#btnRefreshMetrics")?.addEventListener("click", () => loadLlmMetrics());

async function loadPromptSets() {
  const { prompts } = await api("/api/prompts");
  promptSets = prompts;
  const list = $("#promptSetList");
  if (!list) return;
  if (!activePromptSet && prompts.length) activePromptSet = prompts[0].name;
  list.innerHTML = prompts
    .map((p) => {
      const label = PROMPT_LABELS[p.name] || p.name;
      const desc = (PROMPT_DESCRIPTIONS[p.name] || "").slice(0, 72);
      return `<button type="button" class="nav-picker-item${p.name === activePromptSet ? " active" : ""}" data-name="${escapeHtml(p.name)}" role="tab" title="${escapeHtml(p.name)}">
        <span class="nav-picker-title">${escapeHtml(label)}</span>
        ${desc ? `<span class="nav-picker-sub">${escapeHtml(desc)}${desc.length >= 72 ? "…" : ""}</span>` : `<span class="nav-picker-sub">${escapeHtml(p.name)}</span>`}
      </button>`;
    })
    .join("");
  list.querySelectorAll(".nav-picker-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      activePromptSet = btn.dataset.name;
      list.querySelectorAll(".nav-picker-item").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadPromptPart();
    });
  });
  $("#promptPartList")?.querySelectorAll(".segment").forEach((btn) => {
    btn.addEventListener("click", () => {
      activePromptPart = btn.dataset.part;
      $("#promptPartList").querySelectorAll(".segment").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadPromptPart();
    });
  });
  if (prompts.length) loadPromptPart();
}

async function loadPromptPart() {
  const name = activePromptSet || $("#promptSetList")?.querySelector(".nav-picker-item.active")?.dataset.name;
  const part = activePromptPart || $("#promptPartList")?.querySelector(".segment.active")?.dataset.part || "system";
  if (!name) return;
  const data = await api(`/api/prompts/${name}`);
  const text = data[part] || "";
  $("#promptEditor").value = text;
  editorLoadedSnapshots.set(snapshotKeyPrompt(name, part), text);
  updatePromptMeta(name, part);
  setSaveStatus($("#promptSaveStatus"), "");
}

$("#btnResetPrompt")?.addEventListener("click", async () => {
  const name = activePromptSet || $("#promptSetList")?.querySelector(".nav-picker-item.active")?.dataset.name;
  const part = activePromptPart || $("#promptPartList")?.querySelector(".segment.active")?.dataset.part;
  if (!name || !part) return;
  const key = snapshotKeyPrompt(name, part);
  const editor = $("#promptEditor");
  const partLabel = PROMPT_PART_LABELS[part] || part;
  if (
    isEditorDirty(editor, key) &&
    !confirm(
      `Restore the shipped default for ${name} (${partLabel})?\n\nUnsaved edits will be lost and the saved file will be overwritten.`
    )
  ) {
    return;
  }
  try {
    const data = await withLoader("Restoring default…", () =>
      api(`/api/prompts/${name}/reset`, {
        method: "POST",
        body: JSON.stringify({ part }),
      })
    );
    const text = data.content ?? "";
    editor.value = text;
    editorLoadedSnapshots.set(key, text);
    setSaveStatus($("#promptSaveStatus"), "Reset to default", true);
  } catch (e) {
    setSaveStatus($("#promptSaveStatus"), e.message, false);
  }
});

$("#btnSavePrompt").addEventListener("click", async () => {
  const name = activePromptSet || $("#promptSetList")?.querySelector(".nav-picker-item.active")?.dataset.name;
  const part = activePromptPart || $("#promptPartList")?.querySelector(".segment.active")?.dataset.part;
  if (!name) return;
  try {
    await api(`/api/prompts/${name}`, {
      method: "PUT",
      body: JSON.stringify({ part, content: $("#promptEditor").value }),
    });
    const text = $("#promptEditor").value;
    editorLoadedSnapshots.set(snapshotKeyPrompt(name, part), text);
    setSaveStatus($("#promptSaveStatus"), "Saved", true);
  } catch (e) {
    setSaveStatus($("#promptSaveStatus"), e.message, false);
  }
});

$("#btnPreviewAnalyzePrompt").addEventListener("click", async () => {
  const d = formData();
  try {
    const prev = await withLoader("Building prompt preview…", () =>
      api("/api/prompts/preview", {
        method: "POST",
        body: JSON.stringify({
          name: "analyze_jd",
          company: d.company,
          role: d.role_title,
          jd_text: d.jd_text,
        }),
      })
    );
    $("#promptPreviewDetails").classList.remove("hidden");
    $("#promptPreviewOut").textContent =
      "=== SYSTEM ===\n" + prev.system + "\n\n=== USER ===\n" + prev.user;
  } catch (e) {
    alert(e.message);
  }
});

let selectedDiscoverJob = null;
let discoverPollTimer = null;

function renderJobContextSummary(ctx) {
  if (!ctx) return "<p class='hint'>No saved resume notes yet.</p>";
  const skills = [...(ctx.resume_skills_add || []), ...(ctx.skills_line_add || [])];
  const notes = ctx.resume_edit_notes || ctx.feedback_log || [];
  const extras = ctx.extra_bullets || {};
  const extraCount = Object.values(extras).reduce((n, arr) => n + (arr?.length || 0), 0);
  return `
    <div class="context-summary">
      <div><strong>Saved skills:</strong> ${
        skills.length ? skills.map((s) => `<span class="chip">${escapeHtml(s)}</span>`).join(" ") : "<span class='hint'>none</span>"
      }</div>
      <div><strong>Experience edits:</strong> ${extraCount || 0}</div>
      ${
        notes.length
          ? `<details><summary>Saved notes (${notes.length})</summary><ul class="analysis-bullets compact">${notes
              .slice(-8)
              .map((n) => `<li>${escapeHtml(n)}</li>`)
              .join("")}</ul></details>`
          : ""
      }
    </div>`;
}

function syncCrawlControls(st) {
  const run = $("#btnCrawl");
  const pause = $("#btnCrawlPause");
  const resume = $("#btnCrawlResume");
  if (!run) return;
  const active = Boolean(st?.running);
  const paused = Boolean(st?.paused);
  run.classList.toggle("hidden", active && !paused);
  run.disabled = active && !paused;
  pause?.classList.toggle("hidden", !active || paused);
  resume?.classList.toggle("hidden", !paused);
}

function updateCrawlStatus(st) {
  const el = $("#crawlStatus");
  if (!el || !st) return;
  syncCrawlControls(st);
  if (st.running) {
    el.classList.add("running");
    el.classList.toggle("paused", Boolean(st.paused));
    const n = st.scored ?? 0;
    const label = st.paused ? "Paused" : st.current || "Crawling…";
    el.textContent = `${label} · ${n} saved`;
    if (st.listings_found) el.textContent += ` · ${st.listings_found} listings`;
    if (st.new_found != null) el.textContent += ` · ${st.new_found} new`;
    if (st.cycle) el.textContent += ` · cycle ${st.cycle}`;
  } else {
    el.classList.remove("running", "paused");
    if (st.scored != null && st.listings_found != null) {
      let msg = `Done — ${st.scored} job(s) saved`;
      if (st.listings_found) msg += ` (${st.listings_found} listings)`;
      if (st.errors?.length) msg += ` · ${st.errors.length} error(s)`;
      el.textContent = msg;
    }
  }
  if (st.analyzer?.busy) {
    el.classList.add("running");
    el.textContent += ` · analyzer: ${st.analyzer.current || "analyzing"}`;
  } else if (st.analyzer?.processed) {
    el.textContent += ` · analyzed ${st.analyzer.processed}`;
  }
}

async function refreshCrawlStatus() {
  try {
    const st = await api("/api/crawl/status");
    updateCrawlStatus(st);
    return st;
  } catch (_) {
    return { running: false };
  }
}

function startDiscoverPolling() {
  if (discoverPollTimer) return;
  loadDiscoverJobs();
  discoverPollTimer = setInterval(async () => {
    await loadDiscoverJobs();
    const st = await refreshCrawlStatus();
    if (!st.running && !st.analyzer?.busy) stopDiscoverPolling();
  }, 2500);
}

function stopDiscoverPolling() {
  if (discoverPollTimer) {
    clearInterval(discoverPollTimer);
    discoverPollTimer = null;
  }
}

let crawlSourceTypes = {};
let crawlSources = [];
let activeBoardUrlSourceId = null;
let boardDiagnostics = {};

const BOARD_TYPE_ICONS = {
  relocate_me: "🌍",
  web3_career: "⛓",
  greenhouse: "🌿",
  lever: "⚡",
  ashby: "◆",
  wellfound: "🚀",
  web3_career: "⛓",
  crypto_jobs: "₿",
  sailonchain: "⛵",
  polychain: "🔷",
  electric_capital: "⚡",
  a16z: "a16z",
  linkedin: "in",
  careers_page: "🔗",
  generic_html: "🔗",
};

function boardStatusClass(src) {
  if (src.enabled && src.implemented) return "active";
  if (src.implemented) return "paused";
  return "manual";
}

function boardStatusLabel(src) {
  if (src.enabled && src.implemented) return "Crawling";
  if (src.implemented) return "Paused";
  return "Manual";
}

async function loadBoardSources() {
  const grid = $("#boardSourcesGrid");
  const statsEl = $("#boardSourcesStats");
  if (!grid) return;
  try {
    const data = await api("/api/crawl/sources");
    crawlSourceTypes = data.types || {};
    crawlSources = data.sources || [];
    if (statsEl && data.stats) {
      statsEl.innerHTML = `
        <span class="stat-pill stat-active">${data.stats.active_crawl} active</span>
        <span class="stat-pill">${data.stats.total} boards</span>
        <button type="button" id="btnDiagnoseAllBoards" class="btn small">Diagnose all</button>
      `;
    }
    renderBoardSources(crawlSources);
    populateBoardTypeSelect();
    $("#btnDiagnoseAllBoards")?.addEventListener("click", diagnoseAllBoards);
  } catch (e) {
    grid.innerHTML = `<p class="hint warn">${escapeHtml(e.message)}</p>`;
  }
}

function renderBoardSources(sources) {
  const grid = $("#boardSourcesGrid");
  if (!sources.length) {
    grid.innerHTML = "<p class='hint'>No boards configured.</p>";
    return;
  }
  const sorted = [...sources].sort((a, b) => {
    const order = { active: 0, paused: 1, manual: 2 };
    return (order[boardStatusClass(a)] ?? 9) - (order[boardStatusClass(b)] ?? 9);
  });
  grid.innerHTML = sorted
    .map((src) => {
      const status = boardStatusClass(src);
      const icon = BOARD_TYPE_ICONS[src.type] || "📋";
      const canToggle = src.implemented;
      const crawlUrl = src.crawl_url || src.board || "";
      const urlCount = src.urls?.length || 1;
      return `
      <article class="board-card status-${status}" data-id="${escapeHtml(src.id)}">
        <div class="board-card-top">
          <span class="board-icon" aria-hidden="true">${icon}</span>
          <span class="board-status ${status}">${boardStatusLabel(src)}</span>
        </div>
        <h3 class="board-name">${escapeHtml(src.company)}</h3>
        <p class="board-type">${escapeHtml(src.type_label)}</p>
        <p class="board-slug" title="${escapeHtml(src.board)}">${escapeHtml(src.board)}</p>
        <a class="board-follow-url" href="${escapeHtml(crawlUrl)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(crawlUrl)}">
          follows: ${escapeHtml(crawlUrl)}
        </a>
        ${urlCount === 1 ? `<div class="board-url-edit">
          <input type="url" data-url-input="${escapeAttr(src.id)}" value="${escapeAttr(crawlUrl)}" aria-label="Crawl URL for ${escapeAttr(src.company)}" />
          <button type="button" class="btn small" data-save-url="${escapeAttr(src.id)}">Save URL</button>
        </div>` : ""}
        <p class="board-cat">${escapeHtml(src.category_label || "")} · ${urlCount} URL${urlCount === 1 ? "" : "s"}</p>
        ${src.note ? `<p class="board-note">${escapeHtml(src.note)}</p>` : ""}
        ${renderBoardDiagnostic(src.id)}
        <div class="board-card-actions">
          ${
            canToggle
              ? `<label class="board-toggle"><input type="checkbox" data-toggle="${escapeHtml(src.id)}" ${src.enabled ? "checked" : ""} /> Crawl</label>`
              : `<span class="hint board-manual-hint">Use New job → Fetch</span>`
          }
          <button type="button" class="btn small" data-manage-urls="${escapeAttr(src.id)}">Manage URLs</button>
          <button type="button" class="btn small" data-diagnose="${escapeAttr(src.id)}">Diagnose</button>
          <button type="button" class="btn small board-delete" data-delete="${escapeHtml(src.id)}" title="Remove">×</button>
        </div>
      </article>`;
    })
    .join("");

  grid.querySelectorAll("[data-toggle]").forEach((cb) => {
    cb.addEventListener("change", async () => {
      try {
        await api(`/api/crawl/sources/${encodeURIComponent(cb.dataset.toggle)}`, {
          method: "PATCH",
          body: JSON.stringify({ enabled: cb.checked }),
        });
        await loadBoardSources();
      } catch (e) {
        alert(e.message);
        cb.checked = !cb.checked;
      }
    });
  });

  grid.querySelectorAll("[data-save-url]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.saveUrl;
      const input = grid.querySelector(`[data-url-input="${CSS.escape(id)}"]`);
      const url = (input?.value || "").trim();
      if (!id || !url) return;
      btn.disabled = true;
      try {
        await api(`/api/crawl/sources/${encodeURIComponent(id)}`, {
          method: "PATCH",
          body: JSON.stringify({ url }),
        });
        await loadBoardSources();
      } catch (e) {
        alert(e.message);
      } finally {
        btn.disabled = false;
      }
    });
  });

  grid.querySelectorAll("[data-manage-urls]").forEach((btn) => {
    btn.addEventListener("click", () => openBoardUrlModal(btn.dataset.manageUrls));
  });

  grid.querySelectorAll("[data-diagnose]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await diagnoseBoard(btn.dataset.diagnose, btn);
    });
  });

  grid.querySelectorAll("[data-delete]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (!confirm("Remove this job board from the list?")) return;
      try {
        await api(`/api/crawl/sources/${encodeURIComponent(btn.dataset.delete)}`, {
          method: "DELETE",
        });
        await loadBoardSources();
      } catch (e) {
        alert(e.message);
      }
    });
  });
}

async function diagnoseBoard(id, btn = null) {
  if (!id) return;
  if (btn) btn.disabled = true;
  boardDiagnostics[id] = { loading: true };
  renderBoardSources(crawlSources);
  try {
    boardDiagnostics[id] = await api(`/api/crawl/sources/${encodeURIComponent(id)}/diagnose`);
  } catch (e) {
    boardDiagnostics[id] = { error: e.message };
  } finally {
    if (btn) btn.disabled = false;
    renderBoardSources(crawlSources);
  }
}

async function diagnoseAllBoards() {
  const btn = $("#btnDiagnoseAllBoards");
  const ids = crawlSources.filter((src) => src.enabled && src.implemented).map((src) => src.id);
  if (!ids.length) return;
  if (btn) btn.disabled = true;
  for (const id of ids) {
    await diagnoseBoard(id);
  }
  if (btn) btn.disabled = false;
}

function countValue(value, fallback = "?") {
  return value == null ? fallback : value;
}

function renderBoardDiagnostic(sourceId) {
  const diag = boardDiagnostics[sourceId];
  if (!diag) return "";
  if (diag.loading) return `<div class="board-diagnostic">Checking portal…</div>`;
  if (diag.error) return `<div class="board-diagnostic warn">${escapeHtml(diag.error)}</div>`;
  const t = diag.totals || {};
  const searched = t.candidate_links ?? t.raw_links;
  const included = t.matched_links ?? 0;
  const ignored =
    t.ignored_links ??
    (Number.isFinite(t.candidate_links) && Number.isFinite(t.matched_links)
      ? Math.max(0, t.candidate_links - t.matched_links)
      : null);
  const reasons = [];
  if (t.errors) reasons.push(`${t.errors} fetch error(s)`);
  if (!t.errors && t.raw_links === 0) reasons.push("no links parsed from HTML");
  if (t.raw_links > 0 && t.candidate_links === 0) reasons.push("links found, none matched include paths");
  if (t.candidate_links > 0 && t.matched_links === 0) reasons.push("candidate links ignored by date/duplicate/link checks");
  if (t.stale_links) reasons.push(`${t.stale_links} old`);
  if (t.duplicate_links) reasons.push(`${t.duplicate_links} duplicate`);
  const detail = reasons.length ? ` · ${reasons.join(" · ")}` : "";
  const rejected = (diag.seeds || []).flatMap((seed) =>
    (seed.sample_rejections || []).map((r) => ({
      ...r,
      seed: seed.label || seed.url || "",
    }))
  );
  const matches = (diag.seeds || []).flatMap((seed) =>
    (seed.sample_matches || []).map((r) => ({
      ...r,
      seed: seed.label || seed.url || "",
    }))
  );
  const includedHtml = matches.length
    ? `<details class="board-diagnostic-details">
        <summary>Included samples (${matches.length})</summary>
        <ul>
          ${matches
            .slice(0, 8)
            .map((r) => {
              const url = r.url || r.job_link || "#";
              return `<li><strong>${escapeHtml(r.title || r.job_title || "Untitled")}</strong><span>${escapeHtml(r.posted_at || r.seed || "date unknown")}</span><a href="${escapeAttr(url)}" target="_blank" rel="noopener noreferrer">open</a></li>`;
            })
            .join("")}
        </ul>
      </details>`
    : "";
  const ignoredHtml = rejected.length
    ? `<details class="board-diagnostic-details">
        <summary>Ignored samples (${rejected.length})</summary>
        <ul>
          ${rejected
            .slice(0, 12)
            .map((r) => {
              const url = r.url || r.job_link || "#";
              return `<li><strong>${escapeHtml(r.title || r.job_title || "Untitled")}</strong><span>${escapeHtml(r.reason || "ignored")}</span><a href="${escapeAttr(url)}" target="_blank" rel="noopener noreferrer">open</a></li>`;
            })
            .join("")}
        </ul>
      </details>`
    : "";
  return `<div class="board-diagnostic">
    <div class="board-diagnostic-stats">
      <span>Searched <strong>${countValue(searched)}</strong></span>
      <span>Included <strong>${included}</strong></span>
      <span>Ignored <strong>${countValue(ignored, 0)}</strong></span>
      <span>Raw <strong>${countValue(t.raw_links)}</strong></span>
    </div>
    ${detail ? `<div class="board-diagnostic-note">${escapeHtml(detail.replace(/^ · /, ""))}</div>` : ""}
    ${includedHtml}
    ${ignoredHtml}
  </div>`;
}

function boardSeedRows(source) {
  if (source?.urls?.length) return source.urls;
  const crawlUrl = source?.crawl_url || source?.board || "";
  return [
    {
      id: "main",
      label: "Main",
      url: crawlUrl,
      enabled: source?.enabled ?? true,
      max_pages: source?.max_pages || 5,
      link_include: source?.link_include || "",
      link_exclude: source?.link_exclude || "",
      stop_when_seen: true,
      use_browser: inferUseBrowser(crawlUrl),
      scroll_steps: inferScrollSteps(crawlUrl),
    },
  ];
}

function boardSeedText(source) {
  return boardSeedRows(source)
    .map((row) => row.url)
    .filter(Boolean)
    .join("\n");
}

function openBoardUrlModal(sourceId) {
  const source = crawlSources.find((s) => s.id === sourceId);
  if (!source) return;
  activeBoardUrlSourceId = sourceId;
  $("#boardUrlModalTitle").textContent = `${source.company} crawl URLs`;
  const text = $("#boardUrlTextarea");
  if (text) text.value = boardSeedText(source);
  $("#boardUrlModalStatus").textContent = "";
  setHidden($("#boardUrlModal"), false);
}

function closeBoardUrlModal() {
  activeBoardUrlSourceId = null;
  setHidden($("#boardUrlModal"), true);
}

function collectBoardUrlRows() {
  return ($("#boardUrlTextarea")?.value || "")
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((url, idx) => ({
      id: slugify(inferUrlLabel(url) || `url-${idx + 1}`),
      label: inferUrlLabel(url) || `URL ${idx + 1}`,
      url,
      enabled: true,
      max_pages: urlHasPage(url) ? 10 : 1,
      page_param: "page",
      link_include: inferIncludePath(url),
      link_exclude: "",
      expand_keywords: /backend/i.test(url),
      stop_when_seen: true,
      use_browser: inferUseBrowser(url),
      scroll_steps: inferScrollSteps(url),
    }))
}

function slugify(s) {
  return String(s).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "url";
}

function urlHasPage(url) {
  return /\{page\}/i.test(url) || /[?&]page=/.test(url);
}

function inferUrlLabel(url) {
  try {
    const u = new URL(url);
    const search = u.searchParams.get("search") || u.searchParams.get("title") || "";
    return search || u.hostname.replace(/^www\./, "");
  } catch (_) {
    return "";
  }
}

function inferIncludePath(url) {
  try {
    const host = new URL(url).hostname;
    if (host.includes("crypto.jobs")) return "/jobs/";
    if (host.includes("laborx.com")) return "/vacancies/";
  } catch (_) {
    return "";
  }
  return "";
}

function inferUseBrowser(url) {
  try {
    return new URL(url).hostname.includes("laborx.com");
  } catch (_) {
    return false;
  }
}

function inferScrollSteps(url) {
  return inferUseBrowser(url) ? 4 : 0;
}

function populateBoardTypeSelect() {
  const sel = $("#boardTypeSelect");
  const hint = $("#boardTypeHint");
  const label = $("#boardFieldLabel");
  if (!sel) return;
  sel.innerHTML = Object.entries(crawlSourceTypes)
    .map(
      ([key, meta]) =>
        `<option value="${escapeHtml(key)}">${escapeHtml(meta.label)}${meta.implemented ? "" : " (manual)"}</option>`
    )
    .join("");
  const updateHints = () => {
    const meta = crawlSourceTypes[sel.value] || {};
    if (label) {
      const labelText = meta.field === "url" ? "URL" : "Board slug";
      const inp = label.querySelector("input");
      label.childNodes[0].textContent = labelText + " ";
      if (inp) inp.placeholder = meta.placeholder || "";
    }
    if (hint) {
      hint.textContent = meta.implemented
        ? meta.description + " — will be included in Run crawl when enabled."
        : meta.description + " — saved as reference; paste job links manually.";
    }
    const enableCb = $("#boardSourceForm")?.enabled;
    if (enableCb) {
      enableCb.checked = !!meta.implemented;
      enableCb.disabled = !meta.implemented;
    }
  };
  sel.onchange = updateHints;
  updateHints();
}

$("#boardSourceForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const status = $("#boardFormStatus");
  try {
    await api("/api/crawl/sources", {
      method: "POST",
      body: JSON.stringify({
        company: form.company.value.trim(),
        type: form.type.value,
        board: form.board.value.trim(),
        enabled: form.enabled.checked,
      }),
    });
    form.reset();
    populateBoardTypeSelect();
    setSaveStatus(status, "Added", true);
    $("#addBoardForm")?.removeAttribute("open");
    await loadBoardSources();
  } catch (err) {
    setSaveStatus(status, err.message, false);
  }
});

$("#quickBoardUrlForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const status = $("#quickBoardUrlStatus");
  try {
    const res = await api("/api/crawl/sources/url", {
      method: "POST",
      body: JSON.stringify({ url: form.url.value.trim() }),
    });
    form.reset();
    if (status) {
      status.textContent = `Added ${res.source?.company || "URL"} for future crawls`;
      status.className = "save-status ok";
    }
    await loadBoardSources();
  } catch (err) {
    if (status) {
      status.textContent = err.message;
      status.className = "save-status warn";
    }
  }
});

$$("[data-close-board-url-modal]").forEach((el) => {
  el.addEventListener("click", closeBoardUrlModal);
});

$("#btnSaveBoardUrls")?.addEventListener("click", async () => {
  const status = $("#boardUrlModalStatus");
  if (!activeBoardUrlSourceId) return;
  const source = crawlSources.find((s) => s.id === activeBoardUrlSourceId);
  const rows = collectBoardUrlRows();
  if (!rows.length) {
    setSaveStatus(status, "Add at least one URL", false);
    return;
  }
  try {
    await api(`/api/crawl/sources/${encodeURIComponent(activeBoardUrlSourceId)}`, {
      method: "PATCH",
      body: JSON.stringify({
        company: source?.company || "",
        enabled: rows.some((r) => r.enabled),
        urls: rows,
      }),
    });
    setSaveStatus(status, "Saved portal URLs", true);
    await loadBoardSources();
  } catch (err) {
    setSaveStatus(status, err.message, false);
  }
});

const DISCOVER_EMPTY = {
  new: "No new jobs. Run <strong>Run crawl</strong> or check <strong>To apply</strong> / <strong>Skipped</strong>.",
  liked: "Nothing in <strong>To apply</strong> yet. Use <strong>Like</strong> on jobs in <strong>New</strong> to save them here.",
  applied: "No jobs marked <strong>Applied</strong> here yet. Use <strong>Applied</strong> when you submit an application.",
  disliked: "No <strong>Skipped</strong> jobs. Use <strong>Skip</strong> to hide roles you are not pursuing.",
  gate_skipped:
    "No <strong>Not analyzed</strong> jobs. Roles that fail the pre-LLM gate (title + backend tech signals) appear here with the skip reason.",
};

function updateDiscoverBucketTabs(counts = {}) {
  $$(".discover-bucket").forEach((btn) => {
    const b = btn.dataset.bucket;
    const active = b === discoverBucket;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", active ? "true" : "false");
    const n = counts[b];
    const base = btn.dataset.label || btn.textContent.trim();
    btn.innerHTML =
      escapeHtml(base) +
      (typeof n === "number" ? `<span class="discover-bucket-count">(${n})</span>` : "");
  });
}

async function loadDiscoverJobs() {
  const minRaw = $("#filterMinScore")?.value;
  const min = minRaw ? parseInt(minRaw, 10) : null;
  const qs = new URLSearchParams();
  if (min != null && !Number.isNaN(min)) qs.set("min_score", String(min));
  qs.set("bucket", discoverBucket);
  try {
    const data = await api("/api/discover/jobs?" + qs.toString());
    if (data.bucket) discoverBucket = data.bucket;
    updateDiscoverBucketTabs(data.counts || {});
    renderDiscoverList(data.jobs || []);
  } catch (e) {
    $("#discoverList").innerHTML = `<p class="hint warn">${escapeHtml(e.message)}</p>`;
  }
}

function discoverCardLocation(job) {
  return (job?.location || job?.job_profile?.location || "").trim();
}

function discoverTileLanguages(job) {
  const langs = job?.languages?.length
    ? job.languages
    : job?.job_profile?.languages || [];
  return langs.filter((l) => {
    const t = String(l || "").trim();
    if (!t) return false;
    return !/visa|sponsor|relocation|work\s*authorization/i.test(t);
  });
}

function renderDiscoverList(jobs) {
  const el = $("#discoverList");
  if (!jobs?.length) {
    el.innerHTML = `<p class='hint'>${DISCOVER_EMPTY[discoverBucket] || DISCOVER_EMPTY.new}</p>`;
    return;
  }
  const isGateSkipped = discoverBucket === "gate_skipped";
  el.innerHTML = jobs
    .map((j) => {
      const fit = j.analysis?.fit || {};
      const score = j.match_score ?? fit.rules_score ?? fit.score ?? 0;
      const ds = fit.deepseek_score;
      const analyzed = Boolean(j.analysis && Object.keys(j.analysis).length);
      const gateReason = (j.skip_reason || j.match_label || "").trim();
      let tone = analyzed ? (score >= 70 ? "good" : score >= 45 ? "ok" : "bad") : "ok";
      let scoreHtml;
      if (isGateSkipped || j.status === "skipped_llm") {
        tone = "gate";
        scoreHtml = `<span class="discover-gate-label" title="Pre-LLM gate">—</span>`;
      } else if (analyzed) {
        scoreHtml =
          ds != null && ds !== ""
            ? `<span class="dual-score-rules">${score}</span><span class="dual-score-sep">/</span><span class="dual-score-ds">${ds}</span><span>%</span>`
            : `${score}<span>%</span>`;
      } else {
        scoreHtml = `<span class="discover-new-label">New</span>`;
      }
      const posted = formatMaybeDateIST(j.posted_at);
      const sourceBits = [posted || j.posted_at, j.source_board].filter(Boolean).join(" · ");
      const locationLine = discoverCardLocation(j);
      const tileLangs = discoverTileLanguages(j);
      const reaction = j.reaction || "";
      const reasonLine = isGateSkipped || j.status === "skipped_llm"
        ? `<div class="discover-skip-reason">${escapeHtml(gateReason)}</div>`
        : `<div class="discover-meta">${escapeHtml(j.match_label || "")}</div>`;
      const gateCard = isGateSkipped || j.status === "skipped_llm";
      const reactionsHtml = gateCard
        ? `<div class="discover-reactions discover-gate-reactions" aria-label="Job actions">
            ${renderReactionButtons(reaction, "tile")}
          </div>`
        : `<div class="discover-reactions" aria-label="Job preference">
            ${renderReactionButtons(reaction, "tile")}
          </div>`;
      return `
      <div class="discover-card fit-${tone}${gateCard ? " discover-card-gate" : ""}" data-key="${escapeHtml(j.job_link_key)}">
        <div class="discover-score">${scoreHtml}</div>
        <div class="discover-card-body">
          <strong>${escapeHtml(j.company)}</strong>
          <div class="discover-title">${escapeHtml(j.job_title)}</div>
          ${locationLine ? `<div class="discover-meta discover-location"><span class="discover-location-label">Location</span> ${escapeHtml(locationLine)}</div>` : ""}
          ${reasonLine}
          ${sourceBits ? `<div class="discover-meta">${escapeHtml(sourceBits)}</div>` : ""}
          ${gateCard || !tileLangs.length ? "" : `<div class="discover-tags">
            ${tileLangs.slice(0, 4).map((l) => `<span class="chip">${escapeHtml(l)}</span>`).join("")}
          </div>`}
        </div>
        ${reactionsHtml}
      </div>`;
    })
    .join("");
  el.querySelectorAll(".discover-card").forEach((card) => {
    card.addEventListener("click", () => openDiscoverJob(card.dataset.key));
  });
  el.querySelectorAll(".reaction-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const card = btn.closest(".discover-card");
      if (!card?.dataset.key) return;
      setDiscoverReaction(card.dataset.key, btn.dataset.reaction, card);
    });
  });
}

function renderReactionButtons(reaction = "", scope = "tile") {
  const r = reaction || "";
  const parts = [];
  if (r !== "liked") {
    parts.push(`
    <button type="button" class="reaction-btn ${scope} like" data-reaction="liked" title="Like: save to To apply">
      <span class="reaction-icon">♡</span><span>Like</span>
    </button>`);
  }
  if (r !== "applied") {
    parts.push(`
    <button type="button" class="reaction-btn ${scope} applied" data-reaction="applied" title="Mark as applied" aria-label="Mark as applied">
      <span class="reaction-icon" aria-hidden="true">✓</span>${scope === "tile" ? "" : "<span>Applied</span>"}
    </button>`);
  }
  if (r !== "disliked") {
    parts.push(`
    <button type="button" class="reaction-btn ${scope} dislike" data-reaction="disliked" title="Skip: hide from New">
      <span class="reaction-icon">×</span><span>Skip</span>
    </button>`);
  }
  return parts.join("");
}

function discoverBucketForReaction(reaction) {
  if (reaction === "liked") return "liked";
  if (reaction === "applied") return "applied";
  if (reaction === "disliked") return "disliked";
  return discoverBucket;
}

async function setDiscoverReaction(key, reaction, cardEl) {
  const root = cardEl || document;
  const buttons = root.querySelectorAll?.(".reaction-btn") || [];
  buttons.forEach((b) => (b.disabled = true));
  try {
    const res = await api(`/api/discover/jobs/${encodeURIComponent(key)}/reaction`, {
      method: "POST",
      body: JSON.stringify({ reaction }),
    });
    if (reaction === "liked" || reaction === "applied") {
      discoverBucket = discoverBucketForReaction(reaction);
      if (selectedDiscoverJob?.job_link_key === key) {
        selectedDiscoverJob = null;
        showJobsSplit();
      }
      await loadDiscoverJobs();
      if (reaction === "applied") {
        await loadApplications();
      }
      return;
    }
    if (reaction === "disliked") {
      if (selectedDiscoverJob?.job_link_key === key) {
        selectedDiscoverJob = null;
        showJobsSplit();
      }
      await loadDiscoverJobs();
      return;
    }
    cardEl?.querySelectorAll(".reaction-btn.like").forEach((b) => {
      b.classList.toggle("active", res.job?.reaction === "liked");
    });
    if (selectedDiscoverJob?.job_link_key === key) {
      selectedDiscoverJob = res.job || selectedDiscoverJob;
      renderDiscoverDetailReactions(selectedDiscoverJob);
    }
  } catch (e) {
    alert(e.message);
  } finally {
    buttons.forEach((b) => (b.disabled = false));
  }
}

function renderDiscoverDetailReactions(job) {
  const host = $("#discoverDetailReactions");
  if (!host || !job) return;
  host.innerHTML = renderReactionButtons(job.reaction || "", "detail");
  host.querySelectorAll(".reaction-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      setDiscoverReaction(job.job_link_key, btn.dataset.reaction, host);
    });
  });
}

function discoverNeedsFetch(job) {
  const jd = (job?.jd_text || "").trim();
  const p = job?.job_profile || {};
  const hasProfile =
    (p.must_have_skills || []).length ||
    (p.hard_requirements || []).length ||
    (p.responsibilities_specific || []).length ||
    (p.languages || []).length;
  return jd.length < 200 || !hasProfile;
}

function renderDiscoverDetail(job) {
  const el = $("#discoverDetailContent");
  const linkEl = $("#discoverJobLink");
  const statusEl = $("#discoverDetailStatus");
  if (!el) return;

  const link = (job?.job_link || "").trim();
  if (linkEl) {
    if (link) {
      linkEl.href = link;
      linkEl.classList.remove("hidden");
    } else {
      linkEl.classList.add("hidden");
    }
  }
  renderDiscoverDetailReactions(job);

  const score = job?.match_score ?? 0;
  const analyzed = Boolean(job?.analysis && Object.keys(job.analysis).length);
  const gateSkipped = job?.status === "skipped_llm";
  const skipReason = (job?.skip_reason || job?.match_label || "").trim();
  const tone = gateSkipped
    ? "gate"
    : analyzed
      ? score >= 70
        ? "good"
        : score >= 45
          ? "ok"
          : "bad"
      : "ok";
  const scoreLabel = gateSkipped
    ? "Not analyzed (gate)"
    : analyzed
      ? `${score}%`
      : "Not analyzed";
  const gateBanner = gateSkipped
    ? `<div class="discover-gate-banner" role="status">
        <strong>Pre-LLM gate</strong> — no extract/analyze/score tokens spent.
        <p class="discover-skip-reason-detail">${escapeHtml(skipReason)}</p>
        <p class="hint">Use <strong>Fetch details</strong> or <strong>Analyze JD</strong> to run LLM anyway.</p>
      </div>`
    : "";
  el.innerHTML = `
    ${gateBanner}
    <h3 class="discover-detail-title">
      ${escapeHtml(job?.job_title || "Role")}
      <span class="discover-meta">@ ${escapeHtml(job?.company || "")}</span>
      <span class="discover-score-inline fit-${tone}">${scoreLabel}</span>
    </h3>
    <p class="discover-meta">
      ${escapeHtml(
        [
          formatMaybeDateIST(job?.posted_at) || job?.posted_at,
          job?.source_board,
          job?.location,
        ]
          .filter(Boolean)
          .join(" · ")
      )}
    </p>
    <div id="discProfileHost" class="job-profile"></div>
    <div id="discProfileEmpty" class="discover-detail-empty hidden">
      No structured requirements yet. Click <strong>Fetch details</strong> to extract the job posting.
    </div>
    <div id="discAnalysisHost" class="analysis-content"></div>
    <div id="discAnalysisEmpty" class="discover-detail-empty hidden">
      Click <strong>Analyze JD</strong> to compare this role against your resume.
    </div>
    <div class="discover-feedback-panel">
      <h3>Notes for this role</h3>
      <p class="hint">Saved to this job link. DeepSeek parses the notes, then the generator applies safe resume overrides.</p>
      <textarea id="discoverFeedbackText" rows="5" placeholder="Examples:
Add Terraform to Skills section
Mention ArgoCD or similar GitOps tool
add these as skills: Docker, Kubernetes
I solved database scaling using Prometheus and PgBouncer deployed in Docker containers on ECS"></textarea>
      <div class="actions">
        <button type="button" id="btnDiscoverApplyFeedbackInline" class="btn primary">Apply feedback & regenerate</button>
        <button type="button" id="btnDiscoverReloadContext" class="btn">Reload saved notes</button>
      </div>
      <div id="discoverContextSummary" class="discover-context-summary"></div>
    </div>
  `;

  const profileHost = $("#discProfileHost");
  const profileEmpty = $("#discProfileEmpty");
  const p = job?.job_profile || {};
  const hasProfile =
    p.job_title ||
    p.company ||
    (p.must_have_skills || []).length ||
    (p.hard_requirements || []).length ||
    (p.responsibilities_specific || []).length ||
    (p.languages || []).length;

  if (hasProfile && profileHost) {
    profileEmpty?.classList.add("hidden");
    renderJobProfile(p, profileHost);
  } else {
    profileHost?.classList.add("hidden");
    profileEmpty?.classList.remove("hidden");
  }

  const analysisHost = $("#discAnalysisHost");
  const analysisEmpty = $("#discAnalysisEmpty");
  if (job?.analysis && Object.keys(job.analysis).length) {
    analysisEmpty?.classList.add("hidden");
    if (analysisHost) analysisHost.innerHTML = renderAnalysis(job.analysis);
  } else {
    if (analysisHost) analysisHost.innerHTML = "";
    analysisEmpty?.classList.remove("hidden");
  }

  if (statusEl && !statusEl.dataset.busy) {
    statusEl.className = "hint";
    statusEl.textContent = job?.match_label
      ? `${job.match_label}${job.location ? " · " + job.location : ""}`
      : "";
  }
  loadDiscoverJobContext(job.job_link_key);
  $("#btnDiscoverApplyFeedbackInline")?.addEventListener("click", () => {
    discoverApplyFeedback(job.job_link_key);
  });
  $("#btnDiscoverReloadContext")?.addEventListener("click", () => {
    loadDiscoverJobContext(job.job_link_key);
  });
}

async function loadDiscoverJobContext(key) {
  const host = $("#discoverContextSummary");
  if (!host || !key) return;
  try {
    const res = await api(`/api/discover/jobs/${encodeURIComponent(key)}/context`);
    host.innerHTML = renderJobContextSummary(res.job_context);
    const notes = res.job_context?.resume_edit_notes || [];
    const text = $("#discoverFeedbackText");
    if (text && !text.value && notes.length) {
      text.placeholder = "Add more notes. Existing notes are shown below.";
    }
  } catch (e) {
    host.innerHTML = `<p class="hint warn">${escapeHtml(e.message)}</p>`;
  }
}

async function discoverApplyFeedback(key) {
  const textEl = $("#discoverFeedbackText");
  const statusEl = $("#discoverDetailStatus");
  const feedback = (textEl?.value || "").trim();
  if (feedback.length < 3) {
    if (statusEl) {
      statusEl.className = "hint warn";
      statusEl.textContent = "Write what to add/change first.";
    }
    return;
  }
  if (statusEl) {
    statusEl.dataset.busy = "1";
    statusEl.className = "hint";
    statusEl.textContent = "Saving resume instructions…";
  }
  const btn = $("#btnDiscoverApplyFeedbackInline");
  if (btn) btn.disabled = true;
  try {
    if ((selectedDiscoverJob?.jd_text || "").trim().length < 20) {
      await discoverFetchDetails(key, { auto: true });
    }
    const res = await withLoader("Applying feedback and regenerating resume…", () =>
      api(`/api/discover/jobs/${encodeURIComponent(key)}/feedback`, {
        method: "POST",
        body: JSON.stringify({ feedback }),
      })
    );
    if (res.pdf_url) currentResumeUrl = res.pdf_url;
    if (res.analysis && selectedDiscoverJob) {
      selectedDiscoverJob.analysis = res.analysis;
      selectedDiscoverJob.match_score = res.analysis.fit?.score ?? selectedDiscoverJob.match_score;
      renderDiscoverDetail(selectedDiscoverJob);
    }
    $("#discoverFeedbackText") && ($("#discoverFeedbackText").value = "");
    await loadDiscoverJobContext(key);
    await loadDiscoverJobs();
    const freshStatus = $("#discoverDetailStatus");
    if (freshStatus) {
      freshStatus.className = "hint ok";
      freshStatus.textContent = `Saved notes and regenerated ${res.slug}.pdf`;
    }
  } catch (e) {
    if (statusEl) {
      statusEl.className = "hint warn";
      statusEl.textContent = e.message;
    }
  } finally {
    if (statusEl) delete statusEl.dataset.busy;
    if (btn) btn.disabled = false;
  }
}

async function discoverFetchDetails(key, { auto = false } = {}) {
  const statusEl = $("#discoverDetailStatus");
  const btn = $("#btnDiscoverFetch");
  if (btn) btn.disabled = true;
  if (statusEl) {
    statusEl.dataset.busy = "1";
    statusEl.className = "hint";
    statusEl.textContent = auto ? "Loading job details…" : "Fetching job page…";
  }
  try {
    const res = await withLoader(
      auto ? "Loading job details…" : "Fetching job page…",
      () =>
        api(`/api/discover/jobs/${encodeURIComponent(key)}/fetch`, {
          method: "POST",
        })
    );
    selectedDiscoverJob = res.job || selectedDiscoverJob;
    renderDiscoverDetail(selectedDiscoverJob);
    if (statusEl) {
      statusEl.className = res.ok === false ? "hint warn" : "hint ok";
      statusEl.textContent =
        res.status_message ||
        `Details loaded (${res.fetch_method || "?"} · ${res.extractor || "extract"})`;
      if (res.warnings?.length) statusEl.textContent += " — " + res.warnings.join(" ");
    }
    await loadDiscoverJobs();
    return res;
  } catch (e) {
    if (statusEl) {
      statusEl.className = "hint warn";
      statusEl.textContent = e.message;
    }
    throw e;
  } finally {
    if (statusEl) delete statusEl.dataset.busy;
    if (btn) btn.disabled = false;
  }
}

async function discoverAnalyzeJob(key) {
  const statusEl = $("#discoverDetailStatus");
  const btn = $("#btnDiscoverAnalyze");
  if (btn) btn.disabled = true;
  if (statusEl) {
    statusEl.dataset.busy = "1";
    statusEl.className = "hint";
    statusEl.textContent = "Analyzing JD vs your resume…";
  }
  try {
    const res = await withLoader("Analyzing JD vs your resume…", () =>
      api(`/api/discover/jobs/${encodeURIComponent(key)}/analyze`, {
        method: "POST",
      })
    );
    selectedDiscoverJob = res.job || selectedDiscoverJob;
    renderDiscoverDetail(selectedDiscoverJob);
    if (statusEl) {
      statusEl.className = "hint ok";
      const fit = res.analysis?.fit || {};
      statusEl.textContent = fit.label
        ? `Analysis complete — ${fit.score ?? "?"}% · ${fit.label}`
        : "Analysis complete";
    }
    await loadDiscoverJobs();
    return res;
  } catch (e) {
    if (statusEl) {
      statusEl.className = "hint warn";
      statusEl.textContent = e.message;
    }
    throw e;
  } finally {
    if (statusEl) delete statusEl.dataset.busy;
    if (btn) btn.disabled = false;
  }
}

async function openDiscoverJob(key) {
  const job = await api(`/api/discover/jobs/${encodeURIComponent(key)}`);
  selectedDiscoverJob = job;
  hideJobsSplit();
  $("#discoverDetail").classList.remove("hidden");
  renderDiscoverDetail(job);
}

function loadJobFromDiscover(job) {
  const f = $("#jobForm");
  const link = job.job_link || "";
  f.job_link.value = link;
  f.company.value = job.company || "";
  f.role_title.value = job.job_title || "";
  f.jd_text.value = job.jd_text || "";
  lastJobLink = normalizeLink(link);
  if (job.job_profile) renderJobProfile(job.job_profile);
  if (job.analysis) {
    $("#analysisBox").classList.remove("hidden");
    $("#analysisContent").innerHTML = renderAnalysis(job.analysis);
  }
  $$(".tab").forEach((b) => b.classList.remove("active"));
  $$(".panel").forEach((p) => p.classList.remove("active"));
  $('[data-tab="job"]').classList.add("active");
  $("#panel-job").classList.add("active");
  revealApplyWorkspace(link);
}

$("#btnCrawl")?.addEventListener("click", async () => {
  const btn = $("#btnCrawl");
  btn.disabled = true;
  try {
    const res = await api("/api/crawl/run", { method: "POST" });
    if (res.already_running && !res.paused) {
      $("#crawlStatus").textContent = "Crawl already running…";
    }
    updateCrawlStatus(res);
    startDiscoverPolling();
    await loadDiscoverJobs();
  } catch (e) {
    $("#crawlStatus").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
});

$("#btnCrawlPause")?.addEventListener("click", async () => {
  const btn = $("#btnCrawlPause");
  btn.disabled = true;
  try {
    const res = await api("/api/crawl/pause", { method: "POST" });
    updateCrawlStatus(res);
  } catch (e) {
    alert(e.message);
  } finally {
    btn.disabled = false;
  }
});

$("#btnCrawlResume")?.addEventListener("click", async () => {
  const btn = $("#btnCrawlResume");
  btn.disabled = true;
  try {
    const res = await api("/api/crawl/resume", { method: "POST" });
    updateCrawlStatus(res);
    startDiscoverPolling();
  } catch (e) {
    alert(e.message);
  } finally {
    btn.disabled = false;
  }
});

$("#btnClearDb")?.addEventListener("click", async () => {
  if (
    !confirm(
      "Delete ALL discovered jobs and applications from the database? Running crawls will be stopped. This cannot be undone."
    )
  ) {
    return;
  }
  stopDiscoverPolling();
  const listEl = $("#discoverList");
  if (listEl) listEl.innerHTML = "<p class='hint'>Clearing…</p>";
  try {
    const res = await api("/api/db/clear", { method: "POST" });
    const d = res.deleted?.discovered_jobs ?? 0;
    const a = res.deleted?.applications ?? 0;
    let msg = `Cleared ${d} discovered · ${a} applications`;
    if (res.crawl_stopped) msg += " · crawl stopped";
    $("#crawlStatus").textContent = msg;
    $("#crawlStatus").classList.remove("running");
    selectedDiscoverJob = null;
    showJobsSplit();
    await loadDiscoverJobs();
    await refreshCrawlStatus();
  } catch (e) {
    alert(e.message);
    await loadDiscoverJobs();
  }
});

$("#filterMinScore")?.addEventListener("change", loadDiscoverJobs);

$$(".discover-bucket").forEach((btn) => {
  btn.addEventListener("click", () => {
    const b = btn.dataset.bucket;
    if (!b || b === discoverBucket) return;
    discoverBucket = b;
    selectedDiscoverJob = null;
    showJobsSplit();
    loadDiscoverJobs();
  });
});

$("#btnDiscoverBack")?.addEventListener("click", () => {
  selectedDiscoverJob = null;
  showJobsSplit();
});

$("#btnDiscoverFetch")?.addEventListener("click", async () => {
  const statusEl = $("#discoverDetailStatus");
  if (!selectedDiscoverJob?.job_link_key) {
    if (statusEl) {
      statusEl.className = "hint warn";
      statusEl.textContent = "Select a discovered job first.";
    }
    return;
  }
  try {
    await discoverFetchDetails(selectedDiscoverJob.job_link_key);
  } catch (e) {
    console.warn("Discover fetch failed", e);
  }
});

$("#btnDiscoverAnalyze")?.addEventListener("click", async () => {
  const statusEl = $("#discoverDetailStatus");
  if (!selectedDiscoverJob?.job_link_key) {
    if (statusEl) {
      statusEl.className = "hint warn";
      statusEl.textContent = "Select a discovered job first.";
    }
    return;
  }
  const jd = (selectedDiscoverJob.jd_text || "").trim();
  if (jd.length < 20) {
    try {
      await discoverFetchDetails(selectedDiscoverJob.job_link_key, { auto: true });
    } catch (e) {
      console.warn("Discover pre-analyze fetch failed", e);
      return;
    }
  }
  try {
    await discoverAnalyzeJob(selectedDiscoverJob.job_link_key);
  } catch (e) {
    console.warn("Discover analyze failed", e);
  }
});

$("#btnDiscoverApply")?.addEventListener("click", () => {
  if (!selectedDiscoverJob) return;
  loadJobFromDiscover(selectedDiscoverJob);
});

$("#btnDiscoverGenerate")?.addEventListener("click", async () => {
  if (!selectedDiscoverJob) return;
  loadJobFromDiscover(selectedDiscoverJob);
  await runGenerate("/api/generate", $("#btnGenerate"));
});

async function init() {
  try {
    const base = await api("/api/base-resume");
    if (base.pdf_url) {
      baseResumeUrl = base.pdf_url;
      currentResumeUrl = base.pdf_url;
    }
  } catch (_) {}
  await loadBoardSources();
  await loadDiscoverJobs();
  const st = await refreshCrawlStatus();
  if (st.running || st.analyzer?.busy) startDiscoverPolling();
  startTokenFloaterPolling();
}

init();
