function formatTime(secs) {
  if (!Number.isFinite(secs) || secs < 0) return "0:00";
  const total = Math.floor(secs);
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${mins}:${String(rem).padStart(2, "0")}`;
}

export class AudioPlayerController {
  constructor(onTrackChange) {
    this.audio = document.getElementById("audioElement");
    this.bar = document.getElementById("playerBar");
    this.thumb = document.getElementById("playerThumb");
    this.title = document.getElementById("playerTitle");
    this.artist = document.getElementById("playerArtist");
    this.playBtn = document.getElementById("playerPlayBtn");
    this.iconPlay = document.getElementById("iconPlay");
    this.iconPause = document.getElementById("iconPause");
    this.seek = document.getElementById("playerSeek");
    this.currentTimeEl = document.getElementById("playerCurrentTime");
    this.totalTimeEl = document.getElementById("playerTotalTime");
    this.volume = document.getElementById("playerVolume");
    this.muteBtn = document.getElementById("playerMuteBtn");
    this.iconVolOn = document.getElementById("iconVolOn");
    this.iconVolOff = document.getElementById("iconVolOff");
    this.downloadLink = document.getElementById("playerDownloadLink");
    this.closeBtn = document.getElementById("playerCloseBtn");

    this.currentId = null;
    this.onTrackChange = onTrackChange || (() => {});
    this.audio.volume = Number(this.volume.value);

    this._bindEvents();
  }

  _bindEvents() {
    this.playBtn.addEventListener("click", () => this.togglePlay());

    this.audio.addEventListener("play", () => this._syncPlayIcons(true));
    this.audio.addEventListener("pause", () => this._syncPlayIcons(false));
    this.audio.addEventListener("ended", () => this._syncPlayIcons(false));

    this.audio.addEventListener("loadedmetadata", () => {
      this.seek.max = String(this.audio.duration || 100);
      this.totalTimeEl.textContent = formatTime(this.audio.duration);
    });

    this.audio.addEventListener("timeupdate", () => {
      if (!this.audio.duration) return;
      this.seek.value = String(this.audio.currentTime);
      this.currentTimeEl.textContent = formatTime(this.audio.currentTime);
    });

    this.seek.addEventListener("input", () => {
      const target = Number(this.seek.value);
      if (Number.isFinite(target)) {
        this.audio.currentTime = target;
        this.currentTimeEl.textContent = formatTime(target);
      }
    });

    this.volume.addEventListener("input", () => {
      const val = Number(this.volume.value);
      this.audio.volume = val;
      this.audio.muted = val === 0;
      this._syncVolumeIcons();
    });

    this.muteBtn.addEventListener("click", () => {
      this.audio.muted = !this.audio.muted;
      this._syncVolumeIcons();
    });

    this.closeBtn.addEventListener("click", () => this.close());
  }

  _syncPlayIcons(isPlaying) {
    this.iconPlay.hidden = isPlaying;
    this.iconPause.hidden = !isPlaying;
  }

  _syncVolumeIcons() {
    const muted = this.audio.muted || this.audio.volume === 0;
    this.iconVolOn.hidden = muted;
    this.iconVolOff.hidden = !muted;
  }

  playTrack(item) {
    if (!item || !item.stream_url) return;

    if (this.currentId === item.id) {
      this.togglePlay();
      return;
    }

    this.currentId = item.id;
    this.title.textContent = item.title || "Untitled Audio";
    this.artist.textContent = item.artist || "Unknown Artist";
    this.thumb.src = item.thumbnail || "";
    this.thumb.style.visibility = item.thumbnail ? "visible" : "hidden";
    this.downloadLink.href = item.download_url || "#";
    this.downloadLink.setAttribute("download", item.file_name || "");
    this.currentTimeEl.textContent = "0:00";
    this.totalTimeEl.textContent = item.duration_formatted || "0:00";
    this.seek.value = "0";

    this.audio.src = item.stream_url;
    this.bar.hidden = false;
    document.body.classList.add("player-open");
    this.audio.play().catch(() => {});
    this.onTrackChange(this.currentId);
  }

  togglePlay() {
    if (this.audio.paused) {
      this.audio.play().catch(() => {});
    } else {
      this.audio.pause();
    }
  }

  close() {
    this.audio.pause();
    this.audio.removeAttribute("src");
    this.audio.load();
    this.bar.hidden = true;
    document.body.classList.remove("player-open");
    this.currentId = null;
    this.onTrackChange(null);
  }
}
