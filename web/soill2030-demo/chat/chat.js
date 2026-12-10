/**
 * SOILL Assistant — web chat client for POST /api/chat.
 *
 * **Created:** 07-06-2026 (UK style).
 * **Updated:** 10-06-2026 — welcome screen, starter prompts, source panel.
 * **Updated:** 23-11-2026 — "Try again" after a failed request; helpful / not helpful feedback.
 */

const SESSION_KEY = "soill_chat_session_id";
const params = new URLSearchParams(window.location.search);
const configuredApi = typeof window.SOILL_CHAT_API === "string" ? window.SOILL_CHAT_API : "";
const apiBase = (params.get("api") || configuredApi || window.location.origin).replace(/\/$/, "");

const REQUEST_TIMEOUT_MS = 60000;
const CONNECTION_LOST_TEXT = "Connection lost. Please try again.";
const BUSY_TEXT = "The service is busy. Please wait a moment and try again.";
const GENERIC_ERROR_TEXT = "Something went wrong. Please try again.";
const NO_ANSWER_RESOURCES_URL = "https://www.soill2030.eu/soill-resources";
const NO_ANSWER_IMG_SRC = window.location.pathname.includes("/soill2030-demo/chat/")
  ? "../../assets/SOILL_dont_know.svg"
  : "assets/SOILL_dont_know.svg";

const THUMB_UP_ICON =
  '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 9V5a3 3 0 0 0-3-3l-4 9v11h11.28a2 2 0 0 0 2-1.7l1.38-9a2 2 0 0 0-2-2.3zM7 22H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3"/></svg>';
const THUMB_DOWN_ICON =
  '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 15v4a3 3 0 0 0 3 3l4-9V2H5.72a2 2 0 0 0-2 1.7l-1.38 9a2 2 0 0 0 2 2.3zm7-13h2.67A2.31 2.31 0 0 1 22 4v7a2.31 2.31 0 0 1-2.33 2H17"/></svg>';

class HttpError extends Error {
  constructor(status, detail) {
    super(`HTTP ${status}: ${detail}`);
    this.name = "HttpError";
    this.status = status;
  }
}

const STARTER_PROMPTS = [
  {
    label: "New to Mission Soil",
    text: "What is a Soil Health Living Lab and how does it support the EU Mission Soil?",
  },
  {
    label: "SOILL support",
    text: "What structured support does SOILL provide for Living Labs from start to scale?",
  },
  {
    label: "Applying for funding",
    text: "What guidance exists for applicants interested in Mission Soil Living Lab funding?",
  },
  {
    label: "Support at a glance",
    text: "Summarise SOILL support from start to scale in a table of stages, what is offered, and who it is for.",
  },
];

const messagesEl = document.getElementById("messages");
const welcomeEl = document.getElementById("welcome");
const startersEl = document.getElementById("starter-prompts");
const formEl = document.getElementById("chat-form");
const inputEl = document.getElementById("message-input");
const statusEl = document.getElementById("status");
const newChatBtn = document.getElementById("new-chat-btn");
const submitBtn = formEl.querySelector('button[type="submit"]');

function getSessionId() {
  return sessionStorage.getItem(SESSION_KEY);
}

function setSessionId(sessionId) {
  if (sessionId) {
    sessionStorage.setItem(SESSION_KEY, sessionId);
  }
}

function clearSession() {
  sessionStorage.removeItem(SESSION_KEY);
}

function escapeHtml(text) {
  const el = document.createElement("span");
  el.textContent = text || "";
  return el.innerHTML;
}

let activeReadButton = null;

function speechSupported() {
  return typeof window !== "undefined" && "speechSynthesis" in window;
}

function pickEnglishVoice() {
  const voices = window.speechSynthesis.getVoices();
  return (
    voices.find((voice) => voice.lang === "en-GB") ||
    voices.find((voice) => voice.lang.startsWith("en-GB")) ||
    voices.find((voice) => voice.lang.startsWith("en-")) ||
    null
  );
}

if (speechSupported()) {
  window.speechSynthesis.addEventListener("voiceschanged", pickEnglishVoice);
}

function plainTextForSpeech(text) {
  let value = (text || "").trim();
  value = value.replace(/\[[^\]]*\]/g, "");
  value = value.replace(/^#{1,6}\s+/gm, "");
  value = value.replace(/\*\*([^*]+)\*\*/g, "$1");
  value = value.replace(/\s+/g, " ");
  return value.trim();
}

function stopReadAloud() {
  if (!speechSupported()) {
    return;
  }
  window.speechSynthesis.cancel();
  if (activeReadButton) {
    activeReadButton.textContent = "Read aloud";
    activeReadButton.setAttribute("aria-pressed", "false");
    activeReadButton = null;
  }
}

function toggleReadAloud(text, button) {
  if (!speechSupported()) {
    button.textContent = "Not supported";
    window.setTimeout(() => {
      button.textContent = "Read aloud";
    }, 2000);
    return;
  }

  if (activeReadButton === button && button.getAttribute("aria-pressed") === "true") {
    stopReadAloud();
    return;
  }

  stopReadAloud();

  const plain = plainTextForSpeech(text);
  if (!plain) {
    return;
  }

  const utterance = new SpeechSynthesisUtterance(plain);
  utterance.lang = "en-GB";
  const voice = pickEnglishVoice();
  if (voice) {
    utterance.voice = voice;
  }

  utterance.onstart = () => {
    activeReadButton = button;
    button.textContent = "Stop";
    button.setAttribute("aria-pressed", "true");
  };

  const resetButton = () => {
    if (activeReadButton === button) {
      activeReadButton = null;
    }
    button.textContent = "Read aloud";
    button.setAttribute("aria-pressed", "false");
  };

  utterance.onend = resetButton;
  utterance.onerror = resetButton;

  window.speechSynthesis.speak(utterance);
}

function formatLocation(source) {
  const type = source.location_type || "page";
  return `${type}s ${source.location_start}–${source.location_end}`;
}

function extractCitationLabels(inner) {
  const labels = new Set();
  for (const part of inner.split(/[,;]/)) {
    const match = part.trim().match(/^(\d+)/);
    if (match) {
      labels.add(Number(match[1]));
    }
  }
  return [...labels].sort((a, b) => a - b);
}

function renderCitationBadges(inner, sources) {
  const labels = extractCitationLabels(inner);
  if (labels.length === 0) {
    return null;
  }

  return labels
    .map((label) => {
      const source = sources.find((item) => item.label === label);
      const title = source ? sourceDisplayName(source) : `Source ${label}`;
      return `<button type="button" class="citation-badge" data-source-label="${label}" aria-label="${escapeHtml(title)}">${label}</button>`;
    })
    .join("");
}

let citationPopoverEl = null;
let citationHideTimer = null;

function getCitationPopover() {
  if (citationPopoverEl) {
    return citationPopoverEl;
  }
  const el = document.createElement("div");
  el.className = "citation-popover";
  el.setAttribute("role", "tooltip");
  el.hidden = true;
  el.addEventListener("mouseenter", () => {
    window.clearTimeout(citationHideTimer);
  });
  el.addEventListener("mouseleave", () => {
    scheduleHideCitationPopover();
  });
  document.body.appendChild(el);
  citationPopoverEl = el;
  return el;
}

function hideCitationPopover() {
  window.clearTimeout(citationHideTimer);
  if (citationPopoverEl) {
    citationPopoverEl.hidden = true;
  }
}

function scheduleHideCitationPopover() {
  window.clearTimeout(citationHideTimer);
  citationHideTimer = window.setTimeout(hideCitationPopover, 180);
}

function showCitationPopover(badge, source, onJumpToSource) {
  window.clearTimeout(citationHideTimer);
  const popover = getCitationPopover();
  const title = sourceDisplayName(source);
  const location = formatLocation(source);

  popover.innerHTML = "";

  const titleEl = document.createElement("div");
  titleEl.className = "citation-popover__title";
  titleEl.textContent = `${source.label}. ${title}`;

  const metaEl = document.createElement("div");
  metaEl.className = "citation-popover__meta";
  metaEl.textContent = location;

  popover.append(titleEl, metaEl);

  if (source.public_url) {
    const link = document.createElement("a");
    link.className = "citation-popover__link";
    link.href = source.public_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.textContent = "Open source ↗";
    popover.appendChild(link);
  } else {
    const jumpBtn = document.createElement("button");
    jumpBtn.type = "button";
    jumpBtn.className = "citation-popover__link citation-popover__jump";
    jumpBtn.textContent = "View in Sources ↓";
    jumpBtn.addEventListener("click", () => {
      hideCitationPopover();
      onJumpToSource();
    });
    popover.appendChild(jumpBtn);
  }

  popover.hidden = false;

  const rect = badge.getBoundingClientRect();
  const popRect = popover.getBoundingClientRect();
  const margin = 8;
  let left = rect.left + rect.width / 2 - popRect.width / 2;
  left = Math.max(margin, Math.min(left, window.innerWidth - popRect.width - margin));
  let top = rect.top - popRect.height - 6;
  if (top < margin) {
    top = rect.bottom + 6;
  }
  popover.style.left = `${Math.round(left)}px`;
  popover.style.top = `${Math.round(top)}px`;
}

if (messagesEl) {
  messagesEl.addEventListener("scroll", hideCitationPopover, { passive: true });
}
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    hideCitationPopover();
  }
});

function stripMarkdownHeading(line) {
  return (line || "").replace(/^#{1,6}\s+/, "").trim();
}

function stripBulletPrefix(line) {
  return (line || "").replace(/^[-*]\s+/, "").trim();
}

function formatListItem(line, sources) {
  let content = stripMarkdownHeading(stripBulletPrefix(line));

  const numbered = content.match(/^(\d+[.)]\s*)(.+)$/);
  if (numbered) {
    content = numbered[2].trim();
  }

  // Inline "label: detail" inside a bullet — keep as one list item
  const colonSplit = content.match(/^\*\*([^*]+)\*\*:\s+(.+)$/);
  if (colonSplit) {
    return `<strong>${formatInline(colonSplit[1].trim(), sources, true)}:</strong> ${formatInline(colonSplit[2].trim(), sources, true)}`;
  }

  const titled = content.match(/^(.{1,90}?)\s*[-–—]\s+(.+)$/);
  if (titled) {
    return `<strong>${formatInline(titled[1].trim(), sources, true)}</strong> ${formatInline(titled[2].trim(), sources, true)}`;
  }

  return formatInline(content, sources, true);
}

function linkifyHtml(html) {
  // Convert Markdown links [label](https://...) first.
  let out = html.replace(
    /\[([^\]]+)\]\((https?:\/\/(?:[^\s<>"')&]|&amp;)+)\)/g,
    (_, label, url) =>
      `<a class="answer-link" href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`
  );

  // Convert bare http(s) URLs that are not already inside an anchor tag.
  out = out.replace(
    /(<a\b[^>]*>[\s\S]*?<\/a>)|(https?:\/\/(?:[^\s<>"'&]|&amp;)+)/g,
    (match, existingAnchor, rawUrl) => {
      if (existingAnchor) {
        return existingAnchor;
      }
      let url = rawUrl;
      let trailing = "";
      while (url.length > 0 && /[.,;:!?)\]]$/.test(url)) {
        if (
          url.endsWith(")") &&
          (url.match(/\(/g) || []).length >= (url.match(/\)/g) || []).length
        ) {
          break;
        }
        trailing = url.slice(-1) + trailing;
        url = url.slice(0, -1);
      }
      return `<a class="answer-link" href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>${trailing}`;
    }
  );

  return out;
}

function formatInline(text, sources, skipHeadingStrip = false) {
  let raw = text || "";
  if (!skipHeadingStrip) {
    raw = stripMarkdownHeading(raw);
  }

  let html = escapeHtml(raw);
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = linkifyHtml(html);
  html = html.replace(/\[([^\]]+)\]/g, (match, inner) => {
    const badges = renderCitationBadges(inner, sources);
    return badges || match;
  });
  return html;
}

function plainListText(line) {
  return stripMarkdownHeading(stripBulletPrefix(line))
    .replace(/\*\*/g, "")
    .replace(/\[[^\]]+\]/g, "")
    .trim();
}

/**
 * Section subtitle: bold/plain title ending with a colon, or a short heading-like
 * bullet with no sentence body (common model slip).
 */
function isSectionSubtitleLine(line, nextLine, prevLine) {
  const trimmed = (line || "").trim();
  if (!trimmed || isTableLine(trimmed)) {
    return false;
  }
  if (/^#{1,6}\s+/.test(trimmed) && !/^#{1,6}\s+\d+[.)]/.test(trimmed)) {
    return false; // real ### heading handled separately
  }

  const content = stripMarkdownHeading(stripBulletPrefix(trimmed)).trim();

  if (/^\*\*[^*]+\*\*:?\s*$/.test(content)) {
    return true;
  }
  if (/^[^:*]{2,90}:\s*$/.test(content.replace(/\*\*/g, ""))) {
    return true;
  }

  // Detail bullets keep citations or inline bold+explanation
  if (/\[[0-9]/.test(content)) {
    return false;
  }
  if (/\*\*[^*]+\*\*\s+\S/.test(content)) {
    return false;
  }

  const plain = plainListText(trimmed);
  const wordCount = plain.split(/\s+/).filter(Boolean).length;
  const isShortHeading =
    /^[-*]\s+/.test(trimmed) &&
    plain.length > 0 &&
    plain.length <= 70 &&
    wordCount <= 10 &&
    !/[.!?]$/.test(plain);

  if (!isShortHeading) {
    return false;
  }

  // Imperative detail lines without a trailing period
  if (
    /^(Apply|Assemble|Use|Show|Describe|Highlight|Diversify|Ensure|Include|Provide|Create|Develop|Deploy|Follow the|Plan for)\b/i.test(
      plain
    ) &&
    wordCount >= 5
  ) {
    return false;
  }

  const nextIsBullet = nextLine && /^[-*]\s+/.test(nextLine.trim());
  const nextPlain = nextLine ? plainListText(nextLine) : "";
  const nextIsLongDetail =
    nextIsBullet && (nextPlain.length > plain.length + 15 || /[.!?]/.test(nextPlain) || /\[[0-9]/.test(nextLine));
  const nextIsShortHeading =
    nextIsBullet &&
    nextPlain.length > 0 &&
    nextPlain.length <= 70 &&
    nextPlain.split(/\s+/).filter(Boolean).length <= 10 &&
    !/[.!?]$/.test(nextPlain) &&
    !/\[[0-9]/.test(nextLine || "");
  const prevPlain = prevLine ? plainListText(prevLine) : "";
  const prevIsLongDetail =
    prevLine &&
    /^[-*]\s+/.test(prevLine.trim()) &&
    (prevPlain.length > 80 || /[.!?]/.test(prevPlain) || /\[[0-9]/.test(prevLine));

  if (!prevLine && nextIsBullet) {
    return true;
  }
  if (nextIsLongDetail || nextIsShortHeading) {
    return true;
  }
  if (prevIsLongDetail && nextIsLongDetail) {
    return true;
  }

  return false;
}

function subtitleLabel(line) {
  let content = stripMarkdownHeading(stripBulletPrefix(line)).trim();
  const bold = content.match(/^\*\*([^*]+)\*\*:?\s*$/);
  if (bold) {
    content = bold[1].trim();
  } else {
    content = content.replace(/\*\*/g, "").replace(/:\s*$/, "").trim();
  }
  if (!content.endsWith(":")) {
    content = `${content}:`;
  }
  return content;
}

function formatSubtitle(line, sources) {
  const label = subtitleLabel(line);
  const core = label.endsWith(":") ? label.slice(0, -1) : label;
  return `<p class="answer-subtitle"><strong>${formatInline(core, sources, true)}:</strong></p>`;
}

function isListLine(line) {
  return /^[-*]\s+/.test((line || "").trim());
}

function formatStructuredListBlock(lines, sources) {
  let html = "";
  let listOpen = false;

  const closeList = () => {
    if (listOpen) {
      html += "</ul>";
      listOpen = false;
    }
  };

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const next = lines[i + 1];
    const prev = lines[i - 1];

    if (/^#{1,6}\s+/.test(line) && !/^#{1,6}\s+\d+[.)]/.test(line)) {
      closeList();
      html += `<h3 class="answer-heading">${formatInline(stripMarkdownHeading(line), sources, true)}</h3>`;
      continue;
    }

    if (isSectionSubtitleLine(line, next, prev)) {
      closeList();
      html += formatSubtitle(line, sources);
      continue;
    }

    if (isListLine(line)) {
      if (!listOpen) {
        html += '<ul class="answer-list">';
        listOpen = true;
      }
      html += `<li>${formatListItem(line, sources)}</li>`;
      continue;
    }

    closeList();
    const lone = line.trim();
    if (
      /^\*\*[^*]+\*\*:?\s*$/.test(lone) ||
      /^[^:*]{2,90}:\s*$/.test(lone.replace(/\*\*/g, ""))
    ) {
      html += formatSubtitle(line, sources);
    } else {
      html += `<p class="answer-paragraph">${formatInline(stripMarkdownHeading(line), sources, true)}</p>`;
    }
  }

  closeList();
  return html;
}

function isTableSeparator(line) {
  const trimmed = (line || "").trim();
  if (!trimmed.includes("|") || !/-{2,}/.test(trimmed)) {
    return false;
  }
  return /^[\s|:-]+$/.test(trimmed);
}

function isTableRow(line) {
  const trimmed = (line || "").trim();
  if (!trimmed || isTableSeparator(trimmed)) {
    return false;
  }
  const pipes = (trimmed.match(/\|/g) || []).length;
  return pipes >= 1 && /\|/.test(trimmed.slice(1, -1) || trimmed);
}

function isTableLine(line) {
  return isTableSeparator(line) || isTableRow(line);
}

function parseTableCells(line) {
  let trimmed = (line || "").trim();
  if (trimmed.startsWith("|")) {
    trimmed = trimmed.slice(1);
  }
  if (trimmed.endsWith("|")) {
    trimmed = trimmed.slice(0, -1);
  }
  return trimmed.split("|").map((cell) => cell.trim());
}

function formatTableRow(cells) {
  return `| ${cells.map((cell) => cell || "").join(" | ")} |`;
}

/**
 * Models often emit a whole Markdown table on one line, joining rows with
 * "||" or "| |", sometimes after an intro sentence on the same line.
 * Rebuild proper newline-separated rows from the header width.
 */
function expandCollapsedTableLine(line) {
  let trimmed = (line || "").trim();
  if ((trimmed.match(/\|/g) || []).length < 6 || !/-{2,}/.test(trimmed)) {
    return line;
  }

  // Peel off leading prose before the table starts
  const tableStartMatch = trimmed.match(/\|\s*[^|]+\s*\|\s*[^|]+\s*\|/);
  let prefix = "";
  if (tableStartMatch && tableStartMatch.index > 0) {
    prefix = trimmed.slice(0, tableStartMatch.index).trim();
    trimmed = trimmed.slice(tableStartMatch.index).trim();
  }

  const sepMatch = trimmed.match(
    /\|[\t ]*[-:]{2,}[\t :|-]*(?:\|[\t ]*[-:]{2,}[\t :|-]*)*\|?/
  );
  if (!sepMatch || sepMatch.index == null) {
    return line;
  }

  const before = trimmed.slice(0, sepMatch.index).trim();
  let after = trimmed.slice(sepMatch.index + sepMatch[0].length).trim();
  if (!before || !after) {
    return line;
  }

  const headerCells = parseTableCells(before.startsWith("|") ? before : `| ${before}`);
  while (headerCells.length > 1 && !headerCells[headerCells.length - 1]) {
    headerCells.pop();
  }
  const colCount = headerCells.length;
  if (colCount < 2) {
    return line;
  }

  const separator = formatTableRow(Array(colCount).fill("---"));
  const rows = [formatTableRow(headerCells), separator];

  let rowStrings = [];
  if (/\|\|/.test(after)) {
    rowStrings = after.split(/\|\|/).map((part) => {
      let row = part.trim();
      if (!row) {
        return "";
      }
      if (!row.startsWith("|")) {
        row = `| ${row}`;
      }
      if (!row.endsWith("|")) {
        row = `${row} |`;
      }
      return row;
    }).filter(Boolean);
  } else {
    const bodyCells = parseTableCells(after.startsWith("|") ? after : `| ${after}`);
    const cleaned = [];
    for (let i = 0; i < bodyCells.length; i += 1) {
      const atRowStart = cleaned.length % colCount === 0;
      if (atRowStart && !bodyCells[i] && i + 1 < bodyCells.length && bodyCells[i + 1]) {
        continue;
      }
      cleaned.push(bodyCells[i]);
    }
    for (let i = 0; i < cleaned.length; i += colCount) {
      const chunk = cleaned.slice(i, i + colCount);
      if (chunk.every((cell) => !cell)) {
        continue;
      }
      while (chunk.length < colCount) {
        chunk.push("");
      }
      rowStrings.push(formatTableRow(chunk));
    }
  }

  for (const row of rowStrings) {
    const cells = parseTableCells(row);
    if (cells.every((cell) => !cell)) {
      continue;
    }
    while (cells.length < colCount) {
      cells.push("");
    }
    rows.push(formatTableRow(cells.slice(0, colCount)));
  }

  if (rows.length < 3) {
    return line;
  }

  const table = rows.join("\n");
  return prefix ? `${prefix}\n\n${table}` : table;
}

function formatMarkdownTable(lines, sources) {
  const dataLines = lines.filter((line) => !isTableSeparator(line));
  if (dataLines.length === 0) {
    return "";
  }

  const header = parseTableCells(dataLines[0]);
  const bodyRows = dataLines.slice(1).map(parseTableCells);
  const colCount = Math.max(
    header.length,
    ...bodyRows.map((row) => row.length),
    1
  );

  const pad = (cells) => {
    const next = cells.slice(0, colCount);
    while (next.length < colCount) {
      next.push("");
    }
    return next;
  };

  let html = '<div class="answer-table-wrap"><table class="answer-table"><thead><tr>';
  for (const cell of pad(header)) {
    html += `<th>${formatInline(cell, sources, true)}</th>`;
  }
  html += "</tr></thead><tbody>";
  for (const row of bodyRows) {
    html += "<tr>";
    for (const cell of pad(row)) {
      html += `<td>${formatInline(cell, sources, true)}</td>`;
    }
    html += "</tr>";
  }
  html += "</tbody></table></div>";
  return html;
}

function isTableBlock(lines) {
  if (lines.length < 2) {
    return false;
  }
  if (!lines.every((line) => isTableLine(line))) {
    return false;
  }
  return lines.some(isTableSeparator) || lines.filter(isTableRow).length >= 2;
}

function preprocessAnswerText(text) {
  let value = (text || "").trim().replace(/\r\n/g, "\n");
  value = value.replace(/\s+(?=####\s+\d+[.)])/g, "\n");
  value = value.replace(/^####\s+(\d+[.)]\s*)/gm, "- ");
  value = value.replace(/^####\s+/gm, "- ");
  // Expand jammed single-line pipe tables before block parsing
  value = value
    .split("\n")
    .map((line) => expandCollapsedTableLine(line))
    .join("\n");
  return value;
}

function formatAssistantContent(text, sources) {
  const normalised = preprocessAnswerText(text);
  if (!normalised) {
    return "";
  }

  const rawBlocks = normalised.split(/\n\s*\n/);
  const blocks = [];

  for (const block of rawBlocks) {
    const lines = block.split("\n").map((line) => line.trim()).filter(Boolean);
    if (lines.length === 0) {
      continue;
    }
    if (
      blocks.length > 0 &&
      isTableBlock(blocks[blocks.length - 1]) &&
      lines.every((line) => isTableLine(line))
    ) {
      blocks[blocks.length - 1] = blocks[blocks.length - 1].concat(lines);
      continue;
    }
    blocks.push(lines);
  }

  const htmlParts = [];

  for (const lines of blocks) {
    if (lines.length === 1 && /^#{1,6}\s+/.test(lines[0]) && !/^#{1,6}\s+\d+[.)]/.test(lines[0])) {
      htmlParts.push(
        `<h3 class="answer-heading">${formatInline(stripMarkdownHeading(lines[0]), sources, true)}</h3>`
      );
      continue;
    }

    if (
      lines.length === 1 &&
      ( /^\*\*[^*]+\*\*:?\s*$/.test(lines[0]) ||
        /^[^:*]{2,90}:\s*$/.test(lines[0].replace(/\*\*/g, "")) )
    ) {
      htmlParts.push(formatSubtitle(lines[0], sources));
      continue;
    }

    if (isTableBlock(lines)) {
      htmlParts.push(formatMarkdownTable(lines, sources));
      continue;
    }

    // Mixed heading / subtitle / bullet blocks
    if (
      lines.some((line) => isListLine(line) || /^#{1,6}\s+/.test(line)) ||
      lines.some((line, idx) => isSectionSubtitleLine(line, lines[idx + 1], lines[idx - 1]))
    ) {
      htmlParts.push(formatStructuredListBlock(lines, sources));
      continue;
    }

    const paragraph = lines
      .map((line) => formatInline(stripMarkdownHeading(stripBulletPrefix(line)), sources, true))
      .join(" ");
    htmlParts.push(`<p class="answer-paragraph">${paragraph}</p>`);
  }

  return htmlParts.join("");
}

function sourceDisplayName(source) {
  return source.title || source.filename || "Source";
}

function buildSourcesPanel(sources) {
  const panel = document.createElement("details");
  panel.className = "sources-panel";

  const summary = document.createElement("summary");
  summary.className = "sources-panel__title";
  summary.textContent = `Sources (${sources.length})`;
  panel.appendChild(summary);

  const list = document.createElement("ol");
  list.className = "sources-panel__list";

  for (const source of sources) {
    const item = document.createElement("li");
    item.dataset.sourceLabel = String(source.label);
    item.className = "sources-panel__item";

    const title = document.createElement("div");
    title.className = "sources-panel__filename";
    title.textContent = `${source.label}. ${sourceDisplayName(source)}`;

    const meta = document.createElement("div");
    meta.className = "sources-panel__meta";
    if (source.public_url) {
      meta.innerHTML = `${escapeHtml(formatLocation(source))} · <a class="sources-panel__link" href="${escapeHtml(source.public_url)}" target="_blank" rel="noopener noreferrer">View public document</a>`;
    } else {
      meta.textContent = formatLocation(source);
    }

    item.append(title, meta);

    const preview = document.createElement("p");
    preview.className = "sources-panel__preview";
    preview.textContent = source.preview || "";

    item.appendChild(preview);
    list.appendChild(item);
  }

  panel.appendChild(list);
  return panel;
}

function buildFollowUpQuestions(questions) {
  const section = document.createElement("section");
  section.className = "follow-up";

  const heading = document.createElement("h3");
  heading.className = "follow-up__title";
  heading.textContent = "Suggested questions";
  section.appendChild(heading);

  const list = document.createElement("div");
  list.className = "follow-up__list";

  for (const question of questions) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "follow-up__button";
    button.textContent = question;
    button.addEventListener("click", () => {
      inputEl.value = question;
      formEl.requestSubmit();
    });
    list.appendChild(button);
  }

  section.appendChild(list);
  return section;
}

function submitQuestion(message) {
  appendMessage("user", message);
  inputEl.value = "";
  return sendMessage(message);
}

function appendStatusMessage(text) {
  const div = document.createElement("div");
  div.className = "message status";
  div.innerHTML = `
    <ul class="status-steps">
      <li>${escapeHtml(text)}</li>
    </ul>
  `;
  messagesEl.appendChild(div);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  return div;
}

function createFeedbackButton(iconHtml, label) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "message__action feedback__button";
  button.setAttribute("aria-label", label);
  button.setAttribute("aria-pressed", "false");
  button.title = label;
  button.innerHTML = iconHtml;
  return button;
}

const FEEDBACK_DOWN_REASONS = [
  "Incorrect or inaccurate",
  "Incomplete answer",
  "Off-topic or misunderstood",
  "Missing or wrong source",
  "Other",
];

function buildFeedbackControls(messageId, sessionId) {
  const group = document.createElement("div");
  group.className = "feedback";
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", "Rate this answer");

  const label = document.createElement("span");
  label.className = "feedback__label";
  label.textContent = "Was this helpful?";

  const upBtn = createFeedbackButton(THUMB_UP_ICON, "Helpful");
  const downBtn = createFeedbackButton(THUMB_DOWN_ICON, "Not helpful");

  const note = document.createElement("span");
  note.className = "feedback__note";
  note.setAttribute("role", "status");

  const detailPanel = document.createElement("div");
  detailPanel.className = "feedback-detail";
  detailPanel.hidden = true;

  const detailTitle = document.createElement("p");
  detailTitle.className = "feedback-detail__title";
  detailTitle.textContent = "What went wrong? (optional)";

  const optionsWrap = document.createElement("div");
  optionsWrap.className = "feedback-detail__options";

  const otherBox = document.createElement("div");
  otherBox.className = "feedback-detail__other";
  otherBox.hidden = true;

  const otherInput = document.createElement("textarea");
  otherInput.className = "feedback-detail__input";
  otherInput.rows = 2;
  otherInput.maxLength = 500;
  otherInput.placeholder = "Tell us more (do not include personal data)…";

  const otherSend = document.createElement("button");
  otherSend.type = "button";
  otherSend.className = "feedback-detail__submit";
  otherSend.textContent = "Send";

  otherBox.append(otherInput, otherSend);
  detailPanel.append(detailTitle, optionsWrap, otherBox);

  let current = "none";
  let busy = false;

  function showRating(rating) {
    upBtn.setAttribute("aria-pressed", String(rating === "up"));
    downBtn.setAttribute("aria-pressed", String(rating === "down"));
  }

  function resetDetailPanel() {
    detailPanel.hidden = true;
    otherBox.hidden = true;
    otherInput.value = "";
    optionsWrap.querySelectorAll(".feedback-detail__option").forEach((btn) => {
      btn.setAttribute("aria-pressed", "false");
    });
  }

  async function sendFeedback(rating, reason = null, comment = null) {
    const payload = {
      session_id: sessionId,
      message_id: messageId,
      rating,
    };
    if (reason) {
      payload.reason = reason;
    }
    if (comment) {
      payload.comment = comment;
    }
    const response = await fetch(`${apiBase}/api/feedback`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) {
      throw new HttpError(response.status, "feedback not saved");
    }
  }

  async function choose(clicked) {
    if (busy) {
      return;
    }
    // Pressing the selected thumb again clears the rating.
    const next = current === clicked ? "none" : clicked;
    busy = true;
    upBtn.disabled = true;
    downBtn.disabled = true;
    try {
      await sendFeedback(next);
      current = next;
      showRating(current);
      if (next === "down") {
        resetDetailPanel();
        detailPanel.hidden = false;
        note.textContent = "";
      } else {
        resetDetailPanel();
        note.textContent = next === "none" ? "" : "Thank you for your feedback.";
      }
    } catch (_err) {
      note.textContent = "Feedback not sent. Please try again.";
    } finally {
      busy = false;
      upBtn.disabled = false;
      downBtn.disabled = false;
    }
  }

  for (const reason of FEEDBACK_DOWN_REASONS) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "feedback-detail__option";
    btn.textContent = reason;
    btn.setAttribute("aria-pressed", "false");
    btn.addEventListener("click", async () => {
      optionsWrap.querySelectorAll(".feedback-detail__option").forEach((el) => {
        el.setAttribute("aria-pressed", String(el === btn));
      });
      if (reason === "Other") {
        otherBox.hidden = false;
        otherInput.focus();
        return;
      }
      otherBox.hidden = true;
      if (busy) {
        return;
      }
      busy = true;
      try {
        await sendFeedback("down", reason, null);
        resetDetailPanel();
        note.textContent = "Thank you for your feedback.";
      } catch (_err) {
        note.textContent = "Feedback not sent. Please try again.";
      } finally {
        busy = false;
      }
    });
    optionsWrap.appendChild(btn);
  }

  otherSend.addEventListener("click", async () => {
    if (busy) {
      return;
    }
    const comment = otherInput.value.trim();
    busy = true;
    otherSend.disabled = true;
    try {
      await sendFeedback("down", "Other", comment || null);
      resetDetailPanel();
      note.textContent = "Thank you for your feedback.";
    } catch (_err) {
      note.textContent = "Feedback not sent. Please try again.";
    } finally {
      busy = false;
      otherSend.disabled = false;
    }
  });

  upBtn.addEventListener("click", () => choose("up"));
  downBtn.addEventListener("click", () => choose("down"));

  group.append(label, upBtn, downBtn, note);
  return { group, detailPanel };
}

function appendErrorMessage(text, message) {
  hideWelcome();

  const div = document.createElement("article");
  div.className = "message error";
  div.setAttribute("role", "alert");

  const textEl = document.createElement("p");
  textEl.className = "message__error-text";
  textEl.textContent = text;

  const retryBtn = document.createElement("button");
  retryBtn.type = "button";
  retryBtn.className = "message__retry";
  retryBtn.textContent = "Try again";
  retryBtn.addEventListener("click", () => {
    if (!submitBtn.disabled) {
      sendMessage(message);
    }
  });

  div.append(textEl, retryBtn);
  messagesEl.appendChild(div);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  retryBtn.focus({ preventScroll: true });
}

function appendMessage(role, content, sources, suggestedQuestions, messageId, noAnswer = false) {
  hideWelcome();

  const div = document.createElement("article");
  div.className = `message ${role}`;

  if (role === "assistant") {
    const body = document.createElement("div");
    body.className = "message__body";
    if (noAnswer) {
      div.classList.add("message--no-answer");
      body.innerHTML = `
        <div class="no-answer">
          <img class="no-answer__img" src="${NO_ANSWER_IMG_SRC}" alt="">
          <div class="no-answer__content">
            ${formatAssistantContent(content, [])}
            <p class="no-answer__link-row">
              <a class="answer-link" href="${NO_ANSWER_RESOURCES_URL}" target="_blank" rel="noopener noreferrer">${NO_ANSWER_RESOURCES_URL}</a>
            </p>
          </div>
        </div>
      `;
    } else {
      body.innerHTML = formatAssistantContent(content, sources || []);
    }
    div.appendChild(body);

    body.querySelectorAll(".citation-badge").forEach((badge) => {
      const label = badge.getAttribute("data-source-label");
      const source = (sources || []).find((item) => String(item.label) === String(label));
      const jumpToSource = () => {
        // Look up within this answer only: source numbers repeat across the thread.
        const sourcesPanel = div.querySelector(".sources-panel");
        if (sourcesPanel && !sourcesPanel.open) {
          sourcesPanel.open = true;
        }
        const target = sourcesPanel
          ? sourcesPanel.querySelector(`.sources-panel__item[data-source-label="${label}"]`)
          : null;
        if (target) {
          target.scrollIntoView({ behavior: "smooth", block: "nearest" });
          target.classList.add("is-highlighted");
          window.setTimeout(() => target.classList.remove("is-highlighted"), 1200);
        }
      };

      badge.addEventListener("click", jumpToSource);
      if (source) {
        badge.addEventListener("mouseenter", () => showCitationPopover(badge, source, jumpToSource));
        badge.addEventListener("mouseleave", scheduleHideCitationPopover);
        badge.addEventListener("focus", () => showCitationPopover(badge, source, jumpToSource));
        badge.addEventListener("blur", scheduleHideCitationPopover);
      }
    });

    const actions = document.createElement("div");
    actions.className = "message__actions";

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "message__action";
    copyBtn.textContent = "Copy";
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(content || "");
        copyBtn.textContent = "Copied";
        window.setTimeout(() => {
          copyBtn.textContent = "Copy";
        }, 1500);
      } catch (_err) {
        copyBtn.textContent = "Copy failed";
      }
    });

    const readBtn = document.createElement("button");
    readBtn.type = "button";
    readBtn.className = "message__action";
    readBtn.textContent = "Read aloud";
    readBtn.setAttribute("aria-pressed", "false");
    readBtn.setAttribute("aria-label", "Read this answer aloud");
    readBtn.addEventListener("click", () => {
      toggleReadAloud(content, readBtn);
    });

    const feedbackSessionId = getSessionId();
    let feedbackDetailPanel = null;
    if (messageId && feedbackSessionId) {
      const feedbackControls = buildFeedbackControls(messageId, feedbackSessionId);
      actions.appendChild(feedbackControls.group);
      feedbackDetailPanel = feedbackControls.detailPanel;
    }
    actions.append(copyBtn, readBtn);
    div.appendChild(actions);
    if (feedbackDetailPanel) {
      div.appendChild(feedbackDetailPanel);
    }

    if (sources && sources.length > 0) {
      div.appendChild(buildSourcesPanel(sources));
    }

    if (suggestedQuestions && suggestedQuestions.length > 0) {
      div.appendChild(buildFollowUpQuestions(suggestedQuestions));
    }
  } else if (role === "error") {
    div.textContent = content;
  } else {
    div.textContent = content;
  }

  messagesEl.appendChild(div);
  if (role === "assistant") {
    scrollToMessageStart(div);
  } else {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }
}

function scrollToMessageStart(messageEl) {
  const containerTop = messagesEl.getBoundingClientRect().top;
  const messageTop = messageEl.getBoundingClientRect().top;
  messagesEl.scrollTop += messageTop - containerTop;
}

function hideWelcome() {
  if (welcomeEl) {
    welcomeEl.hidden = true;
  }
}

function showWelcome() {
  messagesEl.innerHTML = "";
  if (welcomeEl) {
    welcomeEl.hidden = false;
  }
}

function setStatus(text) {
  statusEl.textContent = text;
}

function renderStarterPrompts() {
  startersEl.innerHTML = "";
  for (const prompt of STARTER_PROMPTS) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "starter-prompt";
    button.innerHTML = `
      <span class="starter-prompt__label">${escapeHtml(prompt.label)}</span>
      <span class="starter-prompt__text">${escapeHtml(prompt.text)}</span>
    `;
    button.addEventListener("click", () => {
      inputEl.value = prompt.text;
      formEl.requestSubmit();
    });
    startersEl.appendChild(button);
  }
}

async function sendMessage(message) {
  const payload = { message };
  const sessionId = getSessionId();
  if (sessionId) {
    payload.session_id = sessionId;
  }

  // A new attempt (including "Try again") replaces any earlier error message.
  messagesEl.querySelectorAll(".message.error").forEach((el) => el.remove());

  submitBtn.disabled = true;
  setStatus("Connecting to SOILL knowledge base…");
  const pendingStatus = appendStatusMessage("Searching project documents…");

  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);

  try {
    const response = await fetch(`${apiBase}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });

    if (!response.ok) {
      const detail = await response.text();
      throw new HttpError(response.status, detail);
    }

    const data = await response.json();
    pendingStatus.remove();
    setSessionId(data.session_id);

    if (data.error) {
      console.error("Chat error:", data.error);
      const busy = /429|rate limit|too many requests/i.test(data.error);
      appendErrorMessage(busy ? BUSY_TEXT : GENERIC_ERROR_TEXT, message);
      setStatus("Request failed. Use Try again to resend your question.");
    } else {
      appendMessage(
        "assistant",
        data.answer,
        data.sources,
        data.suggested_questions,
        data.message_id,
        Boolean(data.no_answer)
      );
      const publicCount = (data.sources || []).filter((s) => s.public_url).length;
      let statusText = data.no_answer
        ? "No matching information found in the knowledge base."
        : data.sources?.length
          ? `Answered using ${data.sources.length} cited source(s).`
          : "Answer ready.";
      if (publicCount > 0) {
        statusText += ` Expand Sources below for ${publicCount} public link(s).`;
      }
      setStatus(statusText);
    }
  } catch (err) {
    pendingStatus.remove();
    console.error("Chat request failed:", err);
    // Network failures, timeouts and gateway errors all mean the connection was lost.
    const connectionLost =
      err.name === "AbortError" ||
      err instanceof TypeError ||
      (err instanceof HttpError && [502, 503, 504].includes(err.status));
    const busy = err instanceof HttpError && err.status === 429;
    appendErrorMessage(
      connectionLost ? CONNECTION_LOST_TEXT : busy ? BUSY_TEXT : GENERIC_ERROR_TEXT,
      message
    );
    setStatus("Request failed. Use Try again to resend your question.");
  } finally {
    window.clearTimeout(timeoutId);
    submitBtn.disabled = false;
    if (!messagesEl.querySelector(".message.error")) {
      inputEl.focus();
    }
  }
}

formEl.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = inputEl.value.trim();
  if (!message) {
    return;
  }

  await submitQuestion(message);
});

newChatBtn.addEventListener("click", () => {
  stopReadAloud();
  clearSession();
  showWelcome();
  setStatus("New conversation started.");
  inputEl.focus();
});

renderStarterPrompts();

const isLocalDev =
  window.location.hostname === "localhost" ||
  window.location.hostname === "127.0.0.1";

const existingSession = getSessionId();
if (existingSession) {
  setStatus(`Session restored (${existingSession.slice(0, 8)}…).`);
} else if (isLocalDev) {
  setStatus(`Local test client. API: ${apiBase}/api/chat`);
}

inputEl.focus();
