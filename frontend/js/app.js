import { api } from "./api.js";
import { AudioPlayerController } from "./player.js";

const ACTIVE_STATUSES = new Set(["PENDING", "DOWNLOADING", "PROCESSING"]);
const OUTPUT_FORMAT = "aac";
const OUTPUT_BITRATE = 256;

const state = {
  currentTrack: null,
  downloads: [],
  filter: "all",
  pollTimer: null,
  drive: null,
  channel: null,
  channelFilter: "",
  queuedChannelIds: new Set(),
};

// DOM refs
const els = {
  engineStatus: document.getElementById("engineStatus"),
  engineStatusText: document.getElementById("engineStatusText"),
  tabLink: document.getElementById("tabLink"),
  tabSearch: document.getElementById("tabSearch"),
  tabChannel: document.getElementById("tabChannel"),
  panelLink: document.getElementById("panelLink"),
  panelSearch: document.getElementById("panelSearch"),
  panelChannel: document.getElementById("panelChannel"),
  channelForm: document.getElementById("channelForm"),
  channelInput: document.getElementById("channelInput"),
  channelPasteBtn: document.getElementById("channelPasteBtn"),
  channelFetchBtn: document.getElementById("channelFetchBtn"),
  channelCard: document.getElementById("channelCard"),
  channelThumb: document.getElementById("channelThumb"),
  channelName: document.getElementById("channelName"),
  channelMeta: document.getElementById("channelMeta"),
  downloadAllBtn: document.getElementById("downloadAllBtn"),
  downloadAllLabel: document.getElementById("downloadAllLabel"),
  channelFilterInput: document.getElementById("channelFilterInput"),
  channelCountNote: document.getElementById("channelCountNote"),
  channelVideos: document.getElementById("channelVideos"),
  urlForm: document.getElementById("urlForm"),
  urlInput: document.getElementById("urlInput"),
  clearUrlBtn: document.getElementById("clearUrlBtn"),
  pasteBtn: document.getElementById("pasteBtn"),
  fetchBtn: document.getElementById("fetchBtn"),
  searchForm: document.getElementById("searchForm"),
  searchInput: document.getElementById("searchInput"),
  searchBtn: document.getElementById("searchBtn"),
  searchResults: document.getElementById("searchResults"),
  errorBanner: document.getElementById("errorBanner"),
  errorText: document.getElementById("errorText"),
  dismissErrorBtn: document.getElementById("dismissErrorBtn"),
  quickFormatHints: document.getElementById("quickFormatHints"),
  previewCard: document.getElementById("previewCard"),
  previewThumb: document.getElementById("previewThumb"),
  previewDuration: document.getElementById("previewDuration"),
  previewTitle: document.getElementById("previewTitle"),
  previewArtist: document.getElementById("previewArtist"),
  previewViewsWrap: document.getElementById("previewViewsWrap"),
  previewViews: document.getElementById("previewViews"),
  closePreviewBtn: document.getElementById("closePreviewBtn"),
  convertBtn: document.getElementById("convertBtn"),
  downloadCount: document.getElementById("downloadCount"),
  downloadsList: document.getElementById("downloadsList"),
  emptyState: document.getElementById("emptyState"),
  toastContainer: document.getElementById("toastContainer"),
  driveStatusText: document.getElementById("driveStatusText"),
  driveStateBadge: document.getElementById("driveStateBadge"),
  driveConnectBtn: document.getElementById("driveConnectBtn"),
  driveDisconnectBtn: document.getElementById("driveDisconnectBtn"),
  driveForm: document.getElementById("driveForm"),
  driveFolderInput: document.getElementById("driveFolderInput"),
  drivePasteBtn: document.getElementById("drivePasteBtn"),
  driveSaveBtn: document.getElementById("driveSaveBtn"),
  driveClearBtn: document.getElementById("driveClearBtn"),
  driveAutoToggle: document.getElementById("driveAutoToggle"),
  driveFolderLink: document.getElementById("driveFolderLink"),
  driveHint: document.getElementById("driveHint"),
};

const player = new AudioPlayerController(() => renderDownloads());

// Helpers
function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text ?? "";
  return div.innerHTML;
}

function formatViews(num) {
  if (!num || num < 1) return "";
  if (num >= 1e9) return `${(num / 1e9).toFixed(1)}B views`;
  if (num >= 1e6) return `${(num / 1e6).toFixed(1)}M views`;
  if (num >= 1e3) return `${(num / 1e3).toFixed(1)}K views`;
  return `${num} views`;
}

function setButtonLoading(btn, loading) {
  btn.disabled = loading;
  const label = btn.querySelector(".btn-label");
  const spinner = btn.querySelector(".spinner");
  if (spinner) spinner.hidden = !loading;
  if (label && loading) {
    btn.dataset.origLabel = label.textContent;
  } else if (label && btn.dataset.origLabel) {
    label.textContent = btn.dataset.origLabel;
  }
}

function showError(message) {
  els.errorText.textContent = message;
  els.errorBanner.hidden = false;
}

function clearError() {
  els.errorBanner.hidden = true;
  els.errorText.textContent = "";
}

function showToast(message, type = "info") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  els.toastContainer.appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

function isLikelyYouTubeUrl(value) {
  return /(youtube\.com|youtu\.be|music\.youtube\.com)\//i.test(value || "");
}

function isLikelySingleVideoUrl(value) {
  return /(youtu\.be\/|youtube\.com\/(watch\?|shorts\/|embed\/|live\/|v\/))/i.test(value || "");
}

function isLikelyChannelInput(value) {
  const v = (value || "").trim();
  if (!v) return false;
  if (/youtube\.com\/(@|channel\/|c\/|user\/)/i.test(v)) return true;
  if (/^@[A-Za-z0-9._-]{2,100}$/.test(v)) return true;
  return false;
}

// Mode switching
function switchTab(mode) {
  const isLink = mode === "link";
  const isSearch = mode === "search";
  const isChannel = mode === "channel";
  els.tabLink.classList.toggle("active", isLink);
  els.tabLink.setAttribute("aria-selected", String(isLink));
  els.tabSearch.classList.toggle("active", isSearch);
  els.tabSearch.setAttribute("aria-selected", String(isSearch));
  els.tabChannel.classList.toggle("active", isChannel);
  els.tabChannel.setAttribute("aria-selected", String(isChannel));
  els.panelLink.hidden = !isLink;
  els.panelSearch.hidden = !isSearch;
  els.panelChannel.hidden = !isChannel;
  clearError();
}

function showPreview(track) {
  state.currentTrack = track;
  els.previewThumb.src = track.thumbnail || "";
  els.previewDuration.textContent = track.duration_formatted || "0:00";
  els.previewTitle.textContent = track.title;
  els.previewArtist.textContent = track.artist;

  const views = formatViews(track.view_count);
  els.previewViewsWrap.hidden = !views;
  els.previewViews.textContent = views;

  els.quickFormatHints.hidden = true;
  els.previewCard.hidden = false;
  els.previewCard.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function hidePreview() {
  state.currentTrack = null;
  els.previewCard.hidden = true;
  els.quickFormatHints.hidden = false;
}

// Fetch metadata
async function fetchMetadata(url) {
  const trimmed = (url || "").trim();
  if (!trimmed) {
    showError("Please paste a YouTube video link first.");
    return;
  }
  // If user pastes a channel URL or @handle into the Paste Link tab, seamlessly switch to Channel tab
  if (isLikelyChannelInput(trimmed)) {
    switchTab("channel");
    els.channelInput.value = trimmed;
    showToast("Channel detected — fetching all songs…", "info");
    fetchChannelSongs(trimmed);
    return;
  }
  clearError();
  setButtonLoading(els.fetchBtn, true);
  try {
    const track = await api.getMetadata(trimmed);
    els.urlInput.value = track.source_url;
    els.clearUrlBtn.hidden = false;
    showPreview(track);
  } catch (err) {
    showError(err.message || "Could not fetch video information.");
  } finally {
    setButtonLoading(els.fetchBtn, false);
  }
}

// Search YouTube
async function runSearch(query) {
  const cleaned = (query || "").trim();
  if (!cleaned) {
    showError("Enter a song title or artist to search.");
    return;
  }
  clearError();
  setButtonLoading(els.searchBtn, true);
  try {
    const data = await api.search(cleaned, 8);
    if (!data.results.length) {
      els.searchResults.innerHTML = `<div class="search-item"><div class="search-meta"><div class="search-title">No results found</div><div class="search-artist">Try another search query or paste a direct YouTube link.</div></div></div>`;
      els.searchResults.hidden = false;
      return;
    }
    els.searchResults.innerHTML = data.results
      .map(
        (item) => `
        <div class="search-item">
          <div class="search-thumb">
            <img src="${escapeHtml(item.thumbnail || "")}" alt="" loading="lazy" />
            <span>${escapeHtml(item.duration_formatted || "0:00")}</span>
          </div>
          <div class="search-meta">
            <div class="search-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</div>
            <div class="search-artist">${escapeHtml(item.artist)}${item.view_count ? ` • ${escapeHtml(formatViews(item.view_count))}` : ""}</div>
          </div>
          <button type="button" class="btn-secondary btn-compact" data-select-url="${escapeHtml(item.source_url)}">
            Select
          </button>
        </div>`
      )
      .join("");
    els.searchResults.hidden = false;

    els.searchResults.querySelectorAll("[data-select-url]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const selectedUrl = btn.getAttribute("data-select-url");
        switchTab("link");
        els.urlInput.value = selectedUrl;
        els.clearUrlBtn.hidden = false;
        fetchMetadata(selectedUrl);
      });
    });
  } catch (err) {
    showError(err.message || "Search failed. Please try again.");
  } finally {
    setButtonLoading(els.searchBtn, false);
  }
}

// Channel fetch & batch download
async function fetchChannelSongs(rawInput) {
  const cleaned = (rawInput || "").trim();
  if (!cleaned) {
    showError("Paste a YouTube channel link or @handle.");
    return;
  }
  // If user pastes a single video URL into the Channel tab, seamlessly switch to Paste Link tab
  if (isLikelySingleVideoUrl(cleaned)) {
    switchTab("link");
    els.urlInput.value = cleaned;
    els.clearUrlBtn.hidden = false;
    showToast("Single video detected — loading track preview…", "info");
    fetchMetadata(cleaned);
    return;
  }
  clearError();
  setButtonLoading(els.channelFetchBtn, true);
  const labelEl = els.channelFetchBtn.querySelector(".btn-label");
  if (labelEl) labelEl.textContent = "Fetching all…";
  try {
    // Background job + polling avoids HTTP timeouts on large channels (500–2000+ songs)
    const started = await api.startChannelFetch(cleaned);
    let channel = null;
    while (!channel) {
      await new Promise((r) => setTimeout(r, 1200));
      const job = await api.getChannelJob(started.job_id);
      if (job.status === "COMPLETED" && job.result) {
        channel = job.result;
      } else if (job.status === "FAILED") {
        throw new Error(job.error || "Could not load channel videos.");
      } else if (labelEl) {
        labelEl.textContent = `Fetching… ${job.elapsed_seconds || 0}s`;
      }
    }
    state.channel = channel;
    state.channelFilter = "";
    els.channelFilterInput.value = "";
    state.queuedChannelIds = new Set();

    // Mark songs already in local library as queued/done
    const existingUrls = new Set(
      state.downloads
        .filter((d) => ACTIVE_STATUSES.has(d.status) || d.status === "COMPLETED")
        .map((d) => d.source_url)
    );
    for (const v of channel.videos) {
      if (existingUrls.has(v.source_url)) {
        state.queuedChannelIds.add(v.id);
      }
    }

    els.channelThumb.src = channel.thumbnail || "";
    els.channelName.textContent = channel.channel_name;
    const handlePart = channel.channel_handle ? `${channel.channel_handle} • ` : "";
    els.channelMeta.textContent = `${handlePart}${channel.video_count} song${channel.video_count === 1 ? "" : "s"}${channel.truncated ? ` (showing first ${channel.limit})` : ""}`;
    els.downloadAllLabel.textContent = `Download All (${channel.video_count})`;
    els.channelCard.hidden = false;
    renderChannelVideos();
  } catch (err) {
    showError(err.message || "Could not load channel videos.");
  } finally {
    setButtonLoading(els.channelFetchBtn, false);
  }
}

function getFilteredChannelVideos() {
  if (!state.channel) return [];
  const q = state.channelFilter.trim().toLowerCase();
  if (!q) return state.channel.videos;
  return state.channel.videos.filter(
    (v) => v.title.toLowerCase().includes(q) || v.artist.toLowerCase().includes(q)
  );
}

function renderChannelVideos() {
  if (!state.channel) return;
  const videos = getFilteredChannelVideos();
  els.channelCountNote.textContent = state.channelFilter.trim()
    ? `${videos.length} of ${state.channel.video_count} matching`
    : `${videos.length} ready as AAC 256 kbps`;

  if (!videos.length) {
    els.channelVideos.innerHTML = `<div class="search-item"><div class="search-meta"><div class="search-title">No matching songs</div><div class="search-artist">Try clearing your filter.</div></div></div>`;
    return;
  }

  els.channelVideos.innerHTML = videos
    .map((item) => {
      const queued = state.queuedChannelIds.has(item.id);
      return `
        <div class="search-item">
          <div class="search-thumb">
            <img src="${escapeHtml(item.thumbnail || "")}" alt="" loading="lazy" />
            <span>${escapeHtml(item.duration_formatted || "0:00")}</span>
          </div>
          <div class="search-meta">
            <div class="search-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</div>
            <div class="search-artist">${escapeHtml(item.artist)}${item.view_count ? ` • ${escapeHtml(formatViews(item.view_count))}` : ""}</div>
          </div>
          <button
            type="button"
            class="btn-secondary btn-compact ${queued ? "is-queued" : ""}"
            data-channel-dl="${escapeHtml(item.id)}"
            ${queued ? "disabled" : ""}
          >
            ${queued ? "Queued ✓" : "Download"}
          </button>
        </div>`;
    })
    .join("");

  els.channelVideos.querySelectorAll("[data-channel-dl]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const vid = btn.getAttribute("data-channel-dl");
      const item = state.channel.videos.find((v) => v.id === vid);
      if (!item) return;
      btn.disabled = true;
      btn.textContent = "Queueing…";
      try {
        const res = await api.startBatchDownload({
          tracks: [
            {
              url: item.source_url,
              source_id: item.id,
              title: item.title,
              artist: item.artist,
              thumbnail: item.thumbnail,
              duration: item.duration || 0,
            },
          ],
          file_format: OUTPUT_FORMAT,
          bitrate: OUTPUT_BITRATE,
        });
        state.queuedChannelIds.add(vid);
        btn.classList.add("is-queued");
        btn.textContent = "Queued ✓";
        for (const job of res.items || []) upsertDownloadLocal(job);
        renderDownloads();
        ensurePolling();
        showToast(
          res.skipped_duplicates ? "Already in your library" : "Queued AAC 256 kbps download",
          res.skipped_duplicates ? "info" : "success"
        );
      } catch (err) {
        btn.disabled = false;
        btn.textContent = "Download";
        showToast(err.message || "Could not queue song", "error");
      }
    });
  });
}

async function downloadAllChannelSongs() {
  if (!state.channel || !state.channel.videos.length) return;
  const targets = getFilteredChannelVideos();
  if (!targets.length) return;

  clearError();
  setButtonLoading(els.downloadAllBtn, true);
  try {
    const CHUNK_SIZE = 200;
    let totalQueued = 0;
    let totalSkipped = 0;
    let totalFailed = 0;

    for (let i = 0; i < targets.length; i += CHUNK_SIZE) {
      const slice = targets.slice(i, i + CHUNK_SIZE);
      if (targets.length > CHUNK_SIZE) {
        els.downloadAllLabel.textContent = `Queueing ${Math.min(i + slice.length, targets.length)}/${targets.length}…`;
      }
      const res = await api.startBatchDownload({
        tracks: slice.map((item) => ({
          url: item.source_url,
          source_id: item.id,
          title: item.title,
          artist: item.artist,
          thumbnail: item.thumbnail,
          duration: item.duration || 0,
        })),
        file_format: OUTPUT_FORMAT,
        bitrate: OUTPUT_BITRATE,
      });
      totalQueued += res.queued || 0;
      totalSkipped += res.skipped_duplicates || 0;
      totalFailed += res.failed || 0;
      for (const item of slice) state.queuedChannelIds.add(item.id);
      for (const job of res.items || []) upsertDownloadLocal(job);
    }

    renderChannelVideos();
    renderDownloads();
    ensurePolling();

    const parts = [];
    if (totalQueued) parts.push(`${totalQueued} queued`);
    if (totalSkipped) parts.push(`${totalSkipped} already in library`);
    if (totalFailed) parts.push(`${totalFailed} failed`);
    showToast(`Channel batch: ${parts.join(", ") || "done"}`, totalQueued ? "success" : "info");
    document.querySelector(".library-section").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (err) {
    showError(err.message || "Could not queue channel downloads.");
  } finally {
    setButtonLoading(els.downloadAllBtn, false);
    els.downloadAllLabel.textContent = `Download All (${state.channel.video_count})`;
  }
}

// Start conversion/download
async function startConversion() {
  if (!state.currentTrack) return;
  clearError();
  setButtonLoading(els.convertBtn, true);
  try {
    const job = await api.startDownload({
      url: state.currentTrack.source_url,
      file_format: OUTPUT_FORMAT,
      bitrate: OUTPUT_BITRATE,
      embed_metadata: false,
    });
    upsertDownloadLocal(job);
    renderDownloads();
    ensurePolling();
    if (job.status === "COMPLETED") {
      showToast("Already ready in AAC 256 kbps!", "success");
    } else {
      showToast("Started converting to AAC 256 kbps", "info");
    }
    document.querySelector(".library-section").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (err) {
    showError(err.message || "Could not start download.");
  } finally {
    setButtonLoading(els.convertBtn, false);
  }
}

function renderDriveStatus(drive) {
  state.drive = drive;
  if (!drive) return;

  els.driveStatusText.textContent = drive.message || "";
  els.driveFolderInput.value = drive.folder_url || "";
  els.driveAutoToggle.checked = Boolean(drive.auto_upload);
  els.driveClearBtn.hidden = !drive.folder_url;
  els.driveFolderLink.hidden = !drive.folder_url;
  if (drive.folder_url) {
    els.driveFolderLink.href = drive.folder_url;
  }

  els.driveStateBadge.classList.remove("ready", "partial");
  if (drive.ready_to_upload) {
    els.driveStateBadge.classList.add("ready");
    els.driveStateBadge.textContent = "Ready";
  } else if (drive.folder_id || drive.configured) {
    els.driveStateBadge.classList.add("partial");
    els.driveStateBadge.textContent = drive.configured ? "Add Folder" : "Setup Needed";
  } else {
    els.driveStateBadge.textContent = "Not Linked";
  }

  els.driveConnectBtn.hidden = drive.auth_mode !== "oauth_needs_login";
  els.driveDisconnectBtn.hidden = drive.auth_mode !== "oauth_ready";

  if (drive.auth_mode === "service_account" && drive.service_account_email) {
    els.driveHint.hidden = false;
    els.driveHint.innerHTML =
      `Share your target Google Drive folder as <strong>Editor</strong> with <code>${escapeHtml(drive.service_account_email)}</code>.`;
  } else if (drive.auth_mode === "unconfigured") {
    els.driveHint.hidden = false;
    els.driveHint.innerHTML =
      `To enable direct uploads, drop either <code>client_secret.json</code> (OAuth 2.0) or <code>service_account.json</code> into <code>backend/data/</code> and refresh.`;
  } else {
    els.driveHint.hidden = true;
    els.driveHint.innerHTML = "";
  }
}

async function refreshDriveStatus() {
  try {
    const drive = await api.getDriveStatus();
    renderDriveStatus(drive);
  } catch (err) {
    console.warn("Failed to load Google Drive status:", err);
  }
}

async function saveDriveFolderFromUI() {
  const url = els.driveFolderInput.value.trim();
  if (!url) {
    showError("Paste a Google Drive folder link first.");
    return;
  }
  clearError();
  els.driveSaveBtn.disabled = true;
  try {
    const drive = await api.saveDriveFolder(url, els.driveAutoToggle.checked);
    renderDriveStatus(drive);
    renderDownloads();
    showToast(
      drive.ready_to_upload
        ? "Google Drive folder saved & ready!"
        : "Google Drive folder link saved.",
      "success"
    );
  } catch (err) {
    showError(err.message || "Invalid Google Drive folder link.");
  } finally {
    els.driveSaveBtn.disabled = false;
  }
}

function upsertDownloadLocal(job) {
  const idx = state.downloads.findIndex((d) => d.id === job.id);
  if (idx >= 0) {
    state.downloads[idx] = job;
  } else {
    state.downloads.unshift(job);
  }
}

async function refreshDownloads() {
  try {
    const data = await api.listDownloads(60, 0);
    state.downloads = data.items || [];
    renderDownloads();
    if (state.downloads.some((d) => ACTIVE_STATUSES.has(d.status))) {
      ensurePolling();
    } else {
      stopPolling();
    }
  } catch (err) {
    console.warn("Failed to load downloads:", err);
  }
}

function ensurePolling() {
  if (state.pollTimer) return;
  state.pollTimer = setInterval(() => {
    refreshDownloads();
  }, 1000);
}

function stopPolling() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

function renderDownloads() {
  const filtered = state.downloads.filter((item) => {
    if (state.filter === "active") return ACTIVE_STATUSES.has(item.status);
    if (state.filter === "completed") return item.status === "COMPLETED";
    return true;
  });

  els.downloadCount.textContent = String(state.downloads.length);

  if (!filtered.length) {
    els.downloadsList.innerHTML = "";
    els.downloadsList.appendChild(els.emptyState);
    els.emptyState.hidden = false;
    return;
  }

  els.emptyState.hidden = true;
  els.downloadsList.innerHTML = filtered
    .map((item) => {
      const isActive = ACTIVE_STATUSES.has(item.status);
      const isCompleted = item.status === "COMPLETED";
      const isFailed = item.status === "FAILED" || item.status === "CANCELLED";
      const isPlaying = player.currentId === item.id;
      const qualityChip =
        item.file_format === "wav" || item.file_format === "flac"
          ? `${item.file_format.toUpperCase()} • LOSSLESS`
          : `${item.file_format.toUpperCase()} • ${item.bitrate} kbps`;

      let bodyExtra = "";
      if (isActive) {
        const speedEta = [item.speed, item.eta ? `ETA ${item.eta}` : null]
          .filter(Boolean)
          .join(" • ");
        bodyExtra = `
          <div class="progress-wrap">
            <div class="progress-track">
              <div class="progress-fill ${item.status === "PROCESSING" ? "processing" : ""}" style="width: ${Math.max(4, item.progress)}%"></div>
            </div>
            <div class="progress-meta">
              <span>${escapeHtml(item.status_message || item.status)}</span>
              <span>${speedEta ? `${escapeHtml(speedEta)} • ` : ""}${item.progress.toFixed(0)}%</span>
            </div>
          </div>`;
      } else if (isFailed && item.error_message) {
        bodyExtra = `<div class="dl-error">${escapeHtml(item.error_message)}</div>`;
      } else if (isCompleted && item.drive_status === "FAILED" && item.drive_error) {
        bodyExtra = `<div class="dl-error">Drive upload failed: ${escapeHtml(item.drive_error)}</div>`;
      }

      let actions = "";
      if (isActive) {
        actions = `
          <button type="button" class="btn-secondary btn-compact" data-action="cancel" data-id="${escapeHtml(item.id)}">
            Cancel
          </button>`;
      } else if (isCompleted) {
        let driveAction = "";
        if (item.drive_status === "UPLOADED" && item.drive_web_link) {
          driveAction = `
            <a class="btn-drive-row uploaded" href="${escapeHtml(item.drive_web_link)}" target="_blank" rel="noopener noreferrer" title="Open in Google Drive">
              In Drive ↗
            </a>`;
        } else if (item.drive_status === "UPLOADING") {
          driveAction = `
            <button type="button" class="btn-drive-row" disabled>
              Uploading…
            </button>`;
        } else if (state.drive && state.drive.folder_id) {
          driveAction = `
            <button type="button" class="btn-drive-row" data-action="drive-upload" data-id="${escapeHtml(item.id)}" title="${escapeHtml(item.drive_error || "Save this song to your Google Drive folder")}">
              ${item.drive_status === "FAILED" ? "Retry Drive" : "Save to Drive"}
            </button>`;
        }

        actions = `
          ${driveAction}
          <button type="button" class="btn-play-row" data-action="play" data-id="${escapeHtml(item.id)}">
            <svg viewBox="0 0 24 24" fill="currentColor"><polygon points="6 4 20 12 6 20 6 4"/></svg>
            ${isPlaying ? "Playing" : "Preview"}
          </button>
          <a class="btn-primary btn-save-row" href="${escapeHtml(item.download_url || "#")}" download="${escapeHtml(item.file_name || "")}">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>
              <polyline points="7 10 12 15 17 10"/>
              <line x1="12" y1="15" x2="12" y2="3"/>
            </svg>
            Save
          </a>
          <button type="button" class="icon-action danger" data-action="delete" data-id="${escapeHtml(item.id)}" title="Delete">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <polyline points="3 6 5 6 21 6"/>
              <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>
              <path d="M10 11v6M14 11v6"/>
            </svg>
          </button>`;
      } else {
        actions = `
          <button type="button" class="btn-secondary btn-compact" data-action="retry" data-id="${escapeHtml(item.id)}">
            Retry
          </button>
          <button type="button" class="icon-action danger" data-action="delete" data-id="${escapeHtml(item.id)}" title="Delete">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <polyline points="3 6 5 6 21 6"/>
              <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>
            </svg>
          </button>`;
      }

      return `
        <article class="download-card ${isPlaying ? "is-playing" : ""}">
          <div class="dl-thumb">
            <img src="${escapeHtml(item.thumbnail || "")}" alt="" loading="lazy" />
          </div>
          <div class="dl-main">
            <div class="dl-top">
              <div class="dl-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</div>
              <span class="status-badge status-${escapeHtml(item.status)}">${escapeHtml(item.status)}</span>
            </div>
            <div class="dl-sub">
              <span>${escapeHtml(item.artist)}</span>
              <span class="meta-chip">${escapeHtml(qualityChip)}</span>
              ${item.duration_formatted ? `<span>${escapeHtml(item.duration_formatted)}</span>` : ""}
              ${isCompleted && item.file_size_formatted ? `<span>${escapeHtml(item.file_size_formatted)}</span>` : ""}
            </div>
            ${bodyExtra}
          </div>
          <div class="dl-actions">
            ${actions}
          </div>
        </article>`;
    })
    .join("");

  els.downloadsList.querySelectorAll("[data-action]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const action = btn.getAttribute("data-action");
      const id = btn.getAttribute("data-id");
      const item = state.downloads.find((d) => d.id === id);
      if (!id) return;

      if (action === "play" && item) {
        player.playTrack(item);
      } else if (action === "drive-upload") {
        btn.disabled = true;
        btn.textContent = "Uploading…";
        try {
          const updated = await api.uploadToDrive(id);
          upsertDownloadLocal(updated);
          renderDownloads();
          showToast("Saved to Google Drive!", "success");
        } catch (err) {
          showToast(err.message || "Google Drive upload failed", "error");
          refreshDownloads();
        }
      } else if (action === "cancel") {
        try {
          await api.cancelDownload(id);
          showToast("Download cancelled", "info");
          refreshDownloads();
        } catch (err) {
          showToast(err.message, "error");
        }
      } else if (action === "retry") {
        try {
          await api.retryDownload(id);
          showToast("Retrying download…", "info");
          refreshDownloads();
          ensurePolling();
        } catch (err) {
          showToast(err.message, "error");
        }
      } else if (action === "delete") {
        try {
          if (player.currentId === id) player.close();
          await api.deleteDownload(id);
          state.downloads = state.downloads.filter((d) => d.id !== id);
          renderDownloads();
          showToast("Removed from library", "info");
        } catch (err) {
          showToast(err.message, "error");
        }
      }
    });
  });
}

// Event bindings
els.tabLink.addEventListener("click", () => switchTab("link"));
els.tabSearch.addEventListener("click", () => switchTab("search"));
els.tabChannel.addEventListener("click", () => switchTab("channel"));

els.channelForm.addEventListener("submit", (e) => {
  e.preventDefault();
  fetchChannelSongs(els.channelInput.value);
});

els.channelPasteBtn.addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      els.channelInput.value = text.trim();
      fetchChannelSongs(text);
    }
  } catch {
    els.channelInput.focus();
    showToast("Press Ctrl+V to paste a channel link or @handle", "info");
  }
});

els.channelInput.addEventListener("paste", () => {
  setTimeout(() => {
    const val = els.channelInput.value.trim();
    if (/youtube\.com\/(@|channel\/|c\/|user\/)/i.test(val)) {
      fetchChannelSongs(val);
    }
  }, 30);
});

els.channelFilterInput.addEventListener("input", () => {
  state.channelFilter = els.channelFilterInput.value;
  renderChannelVideos();
});

els.downloadAllBtn.addEventListener("click", downloadAllChannelSongs);

els.urlInput.addEventListener("input", () => {
  els.clearUrlBtn.hidden = !els.urlInput.value;
});

els.urlInput.addEventListener("paste", () => {
  setTimeout(() => {
    const val = els.urlInput.value.trim();
    els.clearUrlBtn.hidden = !val;
    if (isLikelyYouTubeUrl(val)) {
      fetchMetadata(val);
    }
  }, 30);
});

els.clearUrlBtn.addEventListener("click", () => {
  els.urlInput.value = "";
  els.clearUrlBtn.hidden = true;
  clearError();
  els.urlInput.focus();
});

els.pasteBtn.addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      els.urlInput.value = text.trim();
      els.clearUrlBtn.hidden = false;
      if (isLikelyYouTubeUrl(text)) {
        fetchMetadata(text);
      }
    }
  } catch {
    els.urlInput.focus();
    showToast("Press Ctrl+V to paste your link", "info");
  }
});

els.urlForm.addEventListener("submit", (e) => {
  e.preventDefault();
  fetchMetadata(els.urlInput.value);
});

els.searchForm.addEventListener("submit", (e) => {
  e.preventDefault();
  runSearch(els.searchInput.value);
});

els.dismissErrorBtn.addEventListener("click", clearError);
els.closePreviewBtn.addEventListener("click", hidePreview);
els.convertBtn.addEventListener("click", startConversion);

// Google Drive controls
els.drivePasteBtn.addEventListener("click", async () => {
  try {
    const text = await navigator.clipboard.readText();
    if (text) {
      els.driveFolderInput.value = text.trim();
      saveDriveFolderFromUI();
    }
  } catch {
    els.driveFolderInput.focus();
    showToast("Press Ctrl+V to paste your Drive folder link", "info");
  }
});

els.driveFolderInput.addEventListener("paste", () => {
  setTimeout(() => {
    const val = els.driveFolderInput.value.trim();
    if (/drive\.google\.com\//i.test(val)) {
      saveDriveFolderFromUI();
    }
  }, 30);
});

els.driveForm.addEventListener("submit", (e) => {
  e.preventDefault();
  saveDriveFolderFromUI();
});

els.driveAutoToggle.addEventListener("change", () => {
  if (state.drive && state.drive.folder_url) {
    saveDriveFolderFromUI();
  }
});

els.driveClearBtn.addEventListener("click", async () => {
  try {
    const drive = await api.clearDriveFolder();
    renderDriveStatus(drive);
    renderDownloads();
    showToast("Google Drive folder removed", "info");
  } catch (err) {
    showToast(err.message, "error");
  }
});

els.driveConnectBtn.addEventListener("click", async () => {
  try {
    const { auth_url } = await api.getDriveAuthUrl();
    window.location.href = auth_url;
  } catch (err) {
    showError(err.message || "Could not start Google sign-in.");
  }
});

els.driveDisconnectBtn.addEventListener("click", async () => {
  try {
    await api.disconnectDrive();
    await refreshDriveStatus();
    showToast("Google account disconnected", "info");
  } catch (err) {
    showToast(err.message, "error");
  }
});

document.querySelectorAll(".filter-pill").forEach((pill) => {
  pill.addEventListener("click", () => {
    document.querySelectorAll(".filter-pill").forEach((p) => p.classList.remove("active"));
    pill.classList.add("active");
    state.filter = pill.getAttribute("data-filter") || "all";
    renderDownloads();
  });
});

// Boot
async function init() {
  try {
    const health = await api.health();
    if (health.ffmpeg_available) {
      els.engineStatus.classList.add("ready");
      els.engineStatusText.textContent = "FFmpeg Ready";
    } else {
      els.engineStatus.classList.add("error");
      els.engineStatusText.textContent = "FFmpeg Missing";
    }
  } catch {
    els.engineStatus.classList.add("error");
    els.engineStatusText.textContent = "Offline";
  }

  const params = new URLSearchParams(window.location.search);
  if (params.get("drive") === "connected") {
    showToast("Google Drive connected!", "success");
    window.history.replaceState({}, "", "/");
  } else if (params.get("drive") === "error") {
    showError("Google Drive authorization was cancelled or failed.");
    window.history.replaceState({}, "", "/");
  }

  await Promise.all([refreshDriveStatus(), refreshDownloads()]);
}

init();
