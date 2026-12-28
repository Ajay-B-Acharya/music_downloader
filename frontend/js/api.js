async function request(path, options = {}) {
  const res = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const payload = await res.json();
      if (payload && payload.detail) {
        detail = typeof payload.detail === "string"
          ? payload.detail
          : JSON.stringify(payload.detail);
      }
    } catch {
      // Ignore non-JSON error body
    }
    throw new Error(detail);
  }

  return res.json();
}

export const api = {
  health: () => request("/api/health"),
  getFormats: () => request("/api/audio/formats"),
  getMetadata: (url) =>
    request(`/api/audio/metadata?url=${encodeURIComponent(url)}`),
  search: (query, limit = 8) =>
    request(`/api/audio/search?q=${encodeURIComponent(query)}&limit=${limit}`),
  getChannel: (input, limit = null) => {
    const params = new URLSearchParams({ q: input });
    if (limit !== null && limit !== undefined) params.set("limit", String(limit));
    return request(`/api/audio/channel?${params.toString()}`);
  },
  startChannelFetch: (input, limit = null) => {
    const params = new URLSearchParams({ q: input });
    if (limit !== null && limit !== undefined) params.set("limit", String(limit));
    return request(`/api/audio/channel/start?${params.toString()}`, {
      method: "POST",
    });
  },
  getChannelJob: (jobId) =>
    request(`/api/audio/channel/job/${encodeURIComponent(jobId)}`),
  startDownload: (payload) =>
    request("/api/audio/download", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  startBatchDownload: (payload) =>
    request("/api/audio/download/batch", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listDownloads: (limit = 50, offset = 0) =>
    request(`/api/audio/downloads?limit=${limit}&offset=${offset}`),
  getDownloadStatus: (id) =>
    request(`/api/audio/download/${encodeURIComponent(id)}/status`),
  cancelDownload: (id) =>
    request(`/api/audio/download/${encodeURIComponent(id)}/cancel`, {
      method: "POST",
    }),
  retryDownload: (id) =>
    request(`/api/audio/download/${encodeURIComponent(id)}/retry`, {
      method: "POST",
    }),
  deleteDownload: (id) =>
    request(`/api/audio/download/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  getDriveStatus: () => request("/api/drive/status"),
  saveDriveFolder: (folder_url, auto_upload) =>
    request("/api/drive/folder", {
      method: "POST",
      body: JSON.stringify({ folder_url, auto_upload }),
    }),
  clearDriveFolder: () =>
    request("/api/drive/folder", {
      method: "DELETE",
    }),
  getDriveAuthUrl: () =>
    request("/api/drive/auth/url", {
      method: "POST",
    }),
  disconnectDrive: () =>
    request("/api/drive/auth/disconnect", {
      method: "POST",
    }),
  uploadToDrive: (id) =>
    request(`/api/drive/upload/${encodeURIComponent(id)}`, {
      method: "POST",
    }),
};
