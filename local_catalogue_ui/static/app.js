const $ = (id) => document.getElementById(id);

const profileForm = $("profile-form");
const postsForm = $("posts-form");
const status = $("status");
const error = $("error");
const progress = $("progress");
const sessionKey = "instagram-catalogue-job";
let job = null;
let stream = null;
let submitting = false;
let operationTimer = null;

function appMessage(message, isError = false) {
  $("activity").hidden = false;
  status.textContent = isError ? "" : message;
  error.textContent = isError ? message : "";
  error.hidden = !isError;
  progress.hidden = true;
  $("login-help").hidden = true;
}

function updateControls() {
  const busy = submitting || job?.running;
  $("revise-source").hidden = !job?.export;
  $("revise-source").disabled = Boolean(busy);
  profileForm.querySelector("button").disabled = Boolean(busy);
  $("posts-options").disabled = Boolean(busy || !job?.profile || job?.export);
  $("generate").disabled = Boolean(busy || !job?.export || job?.catalogue);
  $("resume").disabled = Boolean(busy || !$("saved-jobs").value);
  $("reveal").disabled = Boolean(busy);
  $("zip-path").disabled = Boolean(busy);
}

function render(snapshot) {
  if (job?.id !== snapshot.id) { $("review").hidden = true; $("review").dataset.job = ""; }
  job = snapshot;
  sessionStorage.setItem(sessionKey, job.id);
  const base = `/api/jobs/${job.id}`;
  const profile = job.profile;
  $("profile-card").hidden = !profile;
  if (profile) {
    $("profile-name").textContent = profile.name || profile.username;
    $("profile-handle").textContent = `@${profile.username} · ${profile.posts} posts`;
    $("profile-bio").textContent = profile.bio || "";
    const photo = $("profile-photo");
    if (profile.has_photo && photo.getAttribute("src") !== `${base}/photo`) {
      photo.src = `${base}/photo`;
      photo.hidden = false;
    } else if (!profile.has_photo) {
      photo.hidden = true;
    }
  }
  const posts = job.export;
  $("posts-summary").hidden = !posts;
  if (posts) {
    $("posts-summary").textContent = `${posts.posts} posts processed · ${posts.photos} photos · ${posts.videos} videos · ${posts.skipped_videos} videos skipped`;
  }
  const catalogue = job.catalogue;
  if (!catalogue) $("draft-review").hidden = true;
  $("catalogue-result").hidden = !catalogue;
  if (catalogue) {
    const hasZip = Boolean(catalogue.zip_path);
    $("catalogue-summary").textContent = hasZip
      ? `${catalogue.products} draft products · ${catalogue.default_prices} with the NPR 1,000 default price`
      : "Review the catalogue below before building the ZIP.";
    $("zip-path").textContent = catalogue.zip_path ?? "";
    $("zip-path").hidden = !hasZip;
    $("reveal").hidden = !hasZip;
    $("report").href = `${base}/report`;
  }

  clearInterval(operationTimer);
  appMessage(job.error || job.message, Boolean(job.error));
  if (job.running) {
    const message = job.message;
    const started = job.operation_started || Date.now() / 1000;
    operationTimer = setInterval(() => {
      const elapsed = Math.max(0, Math.floor(Date.now()/1000 - started));
      const wait = message.match(/^Waiting ([0-9.]+) seconds/);
      const current = wait ? message.replace(wait[0], "Waiting " + Math.max(0, Math.ceil(Number(wait[1]) - elapsed)) + " seconds") : message;
      status.textContent = current + " · " + elapsed +
        " s elapsed" + (job.total ? " · " + (job.completed || 0) + "/" + job.total + " batches completed" : "");
    }, 1000);
  }
  if (job.login_commands) {
    $("login-command").textContent = job.login_commands[0];
    $("login-2fa-command").textContent = job.login_commands[1];
    $("login-help").hidden = false;
  }
  if (job.running) {
    progress.hidden = false;
    if (job.total > 0 && job.completed !== null) {
      progress.max = job.total;
      progress.value = job.completed;
    } else {
      progress.removeAttribute("value");
    }
  }
  updateControls();
  if (!job.running && job.catalogue) loadDraft();
  if (job.profile && $("review").dataset.job !== job.id) previewPosts();
}

async function request(path, body, method = "POST") {
  const options = { method, cache: "no-store" };
  if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const raw = await response.text();
  let result;
  try { result = JSON.parse(raw); }
  catch {
    throw new Error(response.ok
      ? "The server returned an unreadable response. Retry the operation."
      : "The server could not complete the request (HTTP " + response.status + "). Retry to reuse saved work.");
  }
  if (!response.ok) {
    throw new Error(typeof result.detail === "string" ? result.detail : "Check the form and try again.");
  }
  return result;
}

function watch(snapshot) {
  stream?.close();
  render(snapshot);
  if (!snapshot.running) return;
  const source = new EventSource(`/api/jobs/${snapshot.id}/events`);
  stream = source;
  source.addEventListener("snapshot", (event) => {
    if (stream !== source) return;
    const update = JSON.parse(event.data);
    render(update);
    if (!update.running) {
      source.close();
      stream = null;
    }
  });
  source.onerror = () => {
    if (stream !== source) return;
    if (source.readyState === EventSource.CLOSED) {
      stream = null;
      appMessage("The progress stream closed. Reload this page to check the job.", true);
    } else {
      status.textContent = "Reconnecting to the job…";
    }
  };
}

async function post(path, body) {
  submitting = true;
  updateControls();
  try {
    watch(await request(path, body));
  } catch (failure) {
    appMessage(failure.message, true);
  } finally {
    submitting = false;
    updateControls();
  }
}

profileForm.addEventListener("submit", (event) => {
  event.preventDefault();
  post("/api/jobs", { url: $("profile-url").value });
});
postsForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (!job) return;
  previewPosts({
    count: $("post-count").valueAsNumber,

  });
});
$("generate").addEventListener("click", () => {
  if (job) post(`/api/jobs/${job.id}/catalogue`);
});
$("profile-photo").addEventListener("error", () => {
  $("profile-photo").hidden = true;
});

async function reveal() {
  if (!job) return;
  submitting = true;
  updateControls();
  try {
    await request(`/api/jobs/${job.id}/reveal`);
    appMessage("ZIP selected in Finder.");
  } catch (failure) {
    appMessage(failure.message, true);
  } finally {
    submitting = false;
    updateControls();
  }
}

$("reveal").addEventListener("click", reveal);
$("zip-path").addEventListener("click", reveal);

const savedJob = sessionStorage.getItem(sessionKey);
if (savedJob) {
  request(`/api/jobs/${savedJob}`, undefined, "GET").then(watch).catch((failure) => {
    sessionStorage.removeItem(sessionKey);
    appMessage(failure.message, true);
  });
}

const savedJobs = $("saved-jobs");
$("resume").addEventListener("click", async () => {
  if (!savedJobs.value || submitting || job?.running) return;
  submitting = true;
  updateControls();
  try {
    watch(await request(`/api/jobs/${savedJobs.value}`, undefined, "GET"));
  } catch (failure) {
    appMessage(failure.message, true);
  } finally {
    submitting = false;
    updateControls();
  }
});
savedJobs.addEventListener("change", () => {
  $("resume").disabled = !savedJobs.value || submitting || Boolean(job?.running);
});
fetch("/api/saved-jobs").then(r => r.json()).then(items => {
  for (const item of items) {
    const option = document.createElement("option");
    option.value = item.id;
    option.textContent = `@${item.username} · ${item.stage || "Downloaded export"} · ${item.posts} posts · ${new Date(item.modified * 1000).toLocaleString()}`;
    savedJobs.append(option);
  }
}).catch(() => {});

async function previewPosts(options) {
  try {
    appMessage("Loading post previews…");
    const posts = await request(`/api/jobs/${job.id}/preview`, options, options ? "POST" : "GET");
    if (!posts.length) return;
    $("review").dataset.job = job.id;
    const storageKey = "scraper-review-" + job.id;
    const reviewJobId = job.id;
    const disk = await request(`/api/jobs/${reviewJobId}/selections`, undefined, "GET");
    const stored = Object.keys(disk).length ? disk : JSON.parse(localStorage.getItem(storageKey) || "{}");
    let saving = Promise.resolve();
    const save = () => {
      const data = Object.fromEntries(Object.entries(choices).map(
        ([id, value]) => [id, {included: value.check.checked, frames: [...value.frames]}]));
      localStorage.setItem(storageKey, JSON.stringify(data));
      saving = saving.catch(() => {}).then(() => request(`/api/jobs/${reviewJobId}/selections`, data));
      saving.catch(error => appMessage("Review could not save: " + error.message, true));
      return saving;
    };
    $("review").hidden = false;
    $("post-grid").replaceChildren();
    const choices = {};
    refreshCaptionStatus();
    for (const post of posts) {
      const card = document.createElement("article");
      card.className = "post-card";
      card.dataset.kind = post.items.some(item => item.video) ? "videos" : "images";
      const label = document.createElement("label");
      const check = document.createElement("input");
      check.type = "checkbox"; check.checked = stored[post.pk]?.included ?? true;
      check.onchange = save;
      label.append(check, "Include post"); card.append(label);
      const frames = stored[post.pk]?.frames || [];
      choices[post.pk] = {check, frames};
      const mediaList = document.createElement("div");
      mediaList.className = "media-list";
      card.append(mediaList);
      for (const item of post.items) {
        const base = `/api/jobs/${job.id}/media/${item.id}`;
        const media = document.createElement(item.video ? "video" : "img");
        media.src = base + (item.video ? "/video" : "/photo");
        if (item.video) {
          media.controls = true; media.preload = "none";
          if (item.photo) media.poster = base + "/photo";
        } else media.loading = "lazy";
        const mediaColumn = document.createElement("div");
        mediaColumn.className = "media-column";
        mediaColumn.append(media);
        mediaList.append(mediaColumn);
        if (item.video) {
          const seek = document.createElement("input");
          seek.type = "range"; seek.min = "0"; seek.max = "0"; seek.step = "0.01";
          seek.disabled = true;
          seek.setAttribute("aria-label", "Seek video");
          const time = document.createElement("output");
          time.textContent = "0.00 s";
          media.addEventListener("loadedmetadata", () => {
            seek.max = String(media.duration); seek.disabled = !Number.isFinite(media.duration);
          });
          media.addEventListener("timeupdate", () => {
            seek.value = String(media.currentTime); time.textContent = media.currentTime.toFixed(2) + " s";
          });
          seek.addEventListener("input", () => { media.pause(); media.currentTime = Number(seek.value); });
          mediaColumn.append(seek, time);
          const button = document.createElement("button");
          button.textContent = "Add current frame";
          const strip = document.createElement("div"); strip.className = "frames selected-frames";
          function showFrame(file, source, capturedTime) {
            const wrapper = document.createElement("div");
            const preview = document.createElement("button");
            preview.className = "frame-preview";
            const image = document.createElement("img");
            image.src = source;
            image.alt = "Captured frame " + capturedTime;
            preview.append(image);
            preview.onclick = () => {
              const dialog = document.createElement("dialog"); dialog.className = "image-dialog";
              const full = image.cloneNode(); const close = document.createElement("button");
              close.textContent = "Close preview"; close.onclick = () => dialog.close();
              dialog.onclose = () => dialog.remove();
              dialog.append(close, full); document.body.append(dialog); dialog.showModal();
            };
            const remove = document.createElement("button"); remove.textContent = "×";
            remove.setAttribute("aria-label", "Remove captured frame");
            remove.title = "Remove captured frame";
            remove.className = "remove-frame";
            remove.onclick = () => { frames.splice(frames.indexOf(file), 1); save(); wrapper.remove(); };
            wrapper.append(preview, remove); strip.append(wrapper);
          }
          for (const file of frames.filter(file => file.startsWith("frame-" + item.id + "-"))) {
            showFrame(file, `/api/jobs/${job.id}/frame/${file}`, "");
          }
          button.onclick = async () => {
            try {
              if (!media.videoWidth) throw new Error("Play the video before capturing.");
              const canvas = document.createElement("canvas");
              canvas.width = media.videoWidth; canvas.height = media.videoHeight;
              canvas.getContext("2d").drawImage(media, 0, 0);
              const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", .95));
              const response = await fetch(`/api/jobs/${job.id}/frames/${item.id}`, {method:"POST", body:blob});
              if (!response.ok) throw new Error("Frame could not be saved.");
              const saved = await response.json(); frames.push(saved.file);
              save();
              showFrame(saved.file, canvas.toDataURL("image/jpeg", .95), media.currentTime.toFixed(2) + " s");
              appMessage("Frame saved.");
            } catch (error) { appMessage(error.message, true); }
          };
          const suggest = document.createElement("button");
          suggest.textContent = "Generate random frames";
          suggest.className = "secondary";
          const candidates = document.createElement("div");
          candidates.className = "frames candidate-frames";
          const pending = [];
          const confirm = document.createElement("button");
          confirm.textContent = "Confirm selected frames";
          confirm.hidden = true;
          function candidateCard(candidate) {
            const wrapper = document.createElement("div");
            const label = document.createElement("label");
            const selected = document.createElement("input");
            selected.type = "checkbox"; selected.checked = candidate.selected;
            selected.onchange = () => { candidate.selected = selected.checked; };
            const image = document.createElement("img"); image.src = candidate.source;
            image.alt = "Candidate at " + candidate.time.toFixed(2) + " seconds";
            label.append(selected, image);
            const timestamp = document.createElement("span");
            timestamp.textContent = candidate.time.toFixed(2) + " s";
            wrapper.append(label, timestamp); candidates.append(wrapper);
          }
          suggest.onclick = async () => {
            suggest.disabled = true; button.disabled = true; confirm.disabled = true;
            const wasPaused = media.paused;
            const previousTime = media.currentTime;
            media.pause();
            try {
              if (!media.videoWidth || !Number.isFinite(media.duration)) {
                throw new Error("Play the video once before generating frames.");
              }
              for (let index = pending.length - 1; index >= 0; index--) {
                if (!pending[index].selected) pending.splice(index, 1);
              }
              candidates.replaceChildren();
              pending.forEach(candidateCard);
              for (let index = 0; index < 4; index++) {
                appMessage("Generating frame " + (index + 1) + " of 4…");
                const timestamp = Math.random() * Math.max(0, media.duration - 0.1);
                await new Promise((resolve, reject) => {
                  const timeout = setTimeout(() => finish(new Error("Video seek timed out. Try again.")), 20000);
                  const sought = () => finish();
                  const failed = () => finish(new Error("Video could not seek."));
                  function finish(error) {
                    clearTimeout(timeout);
                    media.removeEventListener("seeked", sought);
                    media.removeEventListener("error", failed);
                    error ? reject(error) : resolve();
                  }
                  media.addEventListener("seeked", sought, {once:true});
                  media.addEventListener("error", failed, {once:true});
                  media.currentTime = timestamp;
                });
                const canvas = document.createElement("canvas");
                canvas.width = media.videoWidth; canvas.height = media.videoHeight;
                canvas.getContext("2d").drawImage(media, 0, 0);
                const candidate = {time:media.currentTime, source:canvas.toDataURL("image/jpeg", .95), selected:false};
                pending.push(candidate); candidateCard(candidate);
              }
              appMessage("Select frames to keep, generate another batch, or confirm.");
            } catch (error) { appMessage(error.message, true); }
            finally {
              confirm.hidden = pending.length === 0;
              suggest.disabled = false; button.disabled = false; confirm.disabled = false;
              if (Number.isFinite(previousTime)) media.currentTime = previousTime;
              if (!wasPaused) media.play().catch(() => {});
            }
          };
          confirm.onclick = async () => {
            confirm.disabled = true; suggest.disabled = true;
            try {
              for (const candidate of [...pending].filter(candidate => candidate.selected)) {
                const bytes = atob(candidate.source.split(",")[1]);
                const blob = new Blob([Uint8Array.from(bytes, character => character.charCodeAt(0))], {type:"image/jpeg"});
                const response = await fetch(`/api/jobs/${job.id}/frames/${item.id}`, {method:"POST", body:blob});
                if (!response.ok) throw new Error("A selected frame could not save. Confirm again to retry.");
                const saved = await response.json();
                frames.push(saved.file);
                await save();
                showFrame(saved.file, candidate.source, candidate.time.toFixed(2) + " s");
                pending.splice(pending.indexOf(candidate), 1);
              }
              pending.length = 0; candidates.replaceChildren(); confirm.hidden = true;
              appMessage("Selected frames confirmed and saved.");
            } catch (error) {
              candidates.replaceChildren(); pending.forEach(candidateCard);
              appMessage(error.message, true);
            } finally { confirm.disabled = false; suggest.disabled = false; }
          };
          mediaColumn.append(button, strip, suggest, candidates, confirm);
        }
      }
      const captionLabel = document.createElement("label");
      captionLabel.textContent = "Caption";
      const caption = document.createElement("textarea");
      caption.value = post.caption; caption.maxLength = 22000; caption.rows = 5;
      captionLabel.append(caption);
      const saveCaption = document.createElement("button");
      saveCaption.textContent = "Save caption"; saveCaption.className = "secondary";
      const captionStatus = document.createElement("span");
      captionStatus.setAttribute("role", "status");
      caption.addEventListener("input", () => { captionStatus.textContent = "Unsaved"; });
      saveCaption.onclick = async () => {
        saveCaption.disabled = true;
        const value = caption.value;
        try {
          await request(`/api/jobs/${reviewJobId}/caption/${post.pk}`, {caption:value});
          captionStatus.textContent = caption.value === value ? "Saved" : "Unsaved";
        } catch (error) { appMessage(error.message, true); }
        finally { saveCaption.disabled = false; }
      };
      const captionActions = document.createElement("div"); captionActions.className = "caption-actions";
      captionActions.append(saveCaption, captionStatus);
      card.append(captionLabel, captionActions);
      const photos = post.items.filter(item => !item.video && item.photo);
      if (photos.length) {
        const selectedImages = new Set(photos.map(item => item.id));
        const imageChoices = document.createElement("div"); imageChoices.className = "caption-image-choices";
        for (const [index, item] of photos.entries()) {
          const label = document.createElement("label");
          const selected = document.createElement("input"); selected.type = "checkbox"; selected.checked = true;
          selected.onchange = () => {
            selected.checked ? selectedImages.add(item.id) : selectedImages.delete(item.id);
          };
          label.append(selected, "Image " + (index + 1)); imageChoices.append(label);
        }
        const generate = document.createElement("button");
        generate.className = "secondary generate-caption"; generate.textContent = "Generate caption";
        generate.disabled = !captionServiceReady;
        const suggestion = document.createElement("textarea"); suggestion.rows = 5;
        suggestion.setAttribute("aria-label", "Suggested caption");
        const panel = document.createElement("div"); panel.className = "caption-suggestion"; panel.hidden = true;
        const use = document.createElement("button"); use.textContent = "Use suggestion";
        use.onclick = () => { caption.value = suggestion.value; captionStatus.textContent = "Unsaved"; };
        const dismiss = document.createElement("button"); dismiss.className = "secondary"; dismiss.textContent = "Dismiss";
        dismiss.onclick = () => { panel.hidden = true; };
        panel.append(suggestion, use, dismiss);
        const generationStatus = document.createElement("p");
        generationStatus.setAttribute("role", "status");
        const cancel = document.createElement("button"); cancel.textContent = "Cancel";
        cancel.className = "secondary"; cancel.hidden = true;
        let cancelled = false;
        cancel.onclick = () => { cancelled = true; generationStatus.textContent = "Stopping after the current request. Completed batches remain saved."; };
        generate.onclick = async () => {
          const ids = [...selectedImages];
          if (!ids.length) { generationStatus.textContent = "Select at least one image."; return; }
          const inputCaption = caption.value;
          const model = $("caption-model").value;
          const provider = $("caption-provider").value;
          generate.disabled = true; generate.dataset.running = "true";
          cancelled = false; cancel.hidden = false;
          const started = Date.now();
          let stage = "Preparing " + ids.length + " images";
          const tick = setInterval(() => {
            if (!cancelled) generationStatus.textContent = stage + " · " + Math.floor((Date.now() - started) / 1000) + " s";
          }, 1000);
          let completed = 0;
          try {
            const observations = [];
            const total = Math.ceil(ids.length / 2);
            for (let index = 0; index < ids.length; index += 2) {
              if (cancelled) break;
              stage = "Analysing images " + (index + 1) + "–" + Math.min(index + 2, ids.length) + " · batch " + (completed + 1) + " of " + total;
              generationStatus.textContent = stage;
              const batch = ids.slice(index, index + 2);
              const result = await request(`/api/jobs/${reviewJobId}/caption-suggestion/${post.pk}`,
                {caption:inputCaption, images:batch, model, provider});
              observations.push({images:batch, text:result.text}); completed++;
            }
            if (cancelled) { generationStatus.textContent = "Cancelled. " + completed + " batches saved. Click Retry to continue."; return; }
            stage = "Combining observations"; generationStatus.textContent = stage;
            const result = await request(`/api/jobs/${reviewJobId}/caption-merge/${post.pk}`,
              {caption:inputCaption, observations, model, provider});
            if (!cancelled) {
              suggestion.value = result.text; panel.hidden = false;
              generationStatus.textContent = "Caption ready for review.";
            }
          } catch (error) { generationStatus.textContent = error.message + " · " + completed + " batches saved. Retry reuses completed work."; }
          finally {
            clearInterval(tick); cancel.hidden = true;
            delete generate.dataset.running; generate.disabled = !captionServiceReady;
            generate.textContent = "Retry / generate caption";
          }
        };
        request(`/api/jobs/${reviewJobId}/caption-suggestion/${post.pk}`, undefined, "GET")
          .then(result => { if (result.text) { suggestion.value = result.text; panel.hidden = false; } })
          .catch(error => appMessage(error.message, true));
        card.append(imageChoices, generate, cancel, generationStatus, panel);
      }
      $("post-grid").append(card);
    }
    function selectTab(kind) {
      $("post-grid").dataset.kind = kind;
      $("unselect-all").textContent = "Unselect all " + kind;
      $("unselect-all").onclick = async () => {
        for (const card of $("post-grid").children) {
          if (card.dataset.kind === kind) card.querySelector('input[type="checkbox"]').checked = false;
        }
        await save();
        appMessage("All " + kind + " posts unselected.");
      };
      for (const card of $("post-grid").children) card.hidden = card.dataset.kind !== kind;
      $("images-tab").setAttribute("aria-selected", String(kind === "images"));
      $("videos-tab").setAttribute("aria-selected", String(kind === "videos"));
    }
    $("images-tab").onclick = () => selectTab("images");
    $("videos-tab").onclick = () => selectTab("videos");
    selectTab("images");
    if (!job.export && !job.running) await save();
    $("approve").onclick = () => post(`/api/jobs/${job.id}/approve`,
      Object.fromEntries(Object.entries(choices).filter(([,v]) => v.check.checked).map(([id,v]) => [id,v.frames])));
    if (job.export || job.running) {
      for (const control of $("post-grid").querySelectorAll("input[type=checkbox], textarea, button")) {
        if (!control.classList.contains("frame-preview")) control.disabled = true;
      }
      $("unselect-all").disabled = true;
      $("approve").hidden = true;
    } else {
      $("unselect-all").disabled = false;
      $("approve").hidden = false;
      appMessage("Review posts and capture frames, then download selected media.");
    }
  } catch (error) { appMessage(error.message, true); }
}

async function loadDraft() {
  const id = job.id;
  try {
    const draft = await request(`/api/jobs/${id}/draft`, undefined, "GET");
    $("draft-review").hidden = !draft.products.length && !draft.skipped?.length;
    $("draft-products").replaceChildren();
    const skipped = document.createElement("div");
    skipped.className = "skipped-posts";
    if (draft.skipped?.length) {
      const heading = document.createElement("h3");
      heading.textContent = draft.skipped.length + " skipped post(s)";
      skipped.append(heading);
      for (const item of draft.skipped) {
        const reason = document.createElement("p");
        reason.textContent = (item.name || item.id) + " · " + item.id + " · " +
          item.reasons.map(reason => reason.replaceAll("_", " ")).join(", ");
        skipped.append(reason);
      }
      $("draft-products").append(skipped);
    }
    const inputs = [];
    function validate(state) {
      inputs.forEach((input, index) => {
        input.setAttribute("aria-invalid", String(state.conflicts.includes(index)));
        input.closest("article").classList.toggle("sku-conflict", state.conflicts.includes(index));
      });
      $("sku-status").textContent = state.conflicts.length
        ? state.conflicts.length + " products have conflicting or invalid SKUs. Use letters, numbers, underscores or hyphens."
        : "All product and generated variant SKUs are unique.";
      $("build-zip").disabled = Boolean(state.conflicts.length);
    }
    let saving = Promise.resolve();
    for (const [index, product] of draft.products.entries()) {
      const card = document.createElement("article"); card.className = "post-card";
      const name = document.createElement("strong"); name.textContent = product.name;
      const summary = document.createElement("p"); summary.className = "draft-summary";
      summary.textContent = product.category + " | " + product.name + " | NPR " + product.price;
      const variants = document.createElement("p");
      variants.textContent = "Colors: " + (product.colors.join(", ") || "Unspecified") + " | Sizes: " + (product.sizes.join(", ") || "Unspecified");
      const description = document.createElement("p"); description.className = "draft-description";
      description.textContent = product.description;
      const gallery = document.createElement("div"); gallery.className = "media-list";
      for (let imageIndex = 0; imageIndex < product.images; imageIndex++) {
        const image = document.createElement("img"); image.loading = "lazy";
        image.src = `/api/jobs/${id}/draft-image/${index}/${imageIndex}`;
        image.alt = product.name; image.className = "draft-image"; gallery.append(image);
      }
      const label = document.createElement("label"); label.textContent = "Product SKU";
      const input = document.createElement("input"); input.value = product.sku; input.maxLength = 80;
      inputs.push(input); label.append(input);
      input.oninput = () => {
        $("build-zip").disabled = true;
        const values = inputs.map(field => field.value);
        saving = saving.catch(() => {}).then(() => request(`/api/jobs/${id}/draft`, values)).then(validate);
        saving.catch(error => appMessage(error.message, true));
      };
      card.append(label, gallery, summary, variants, description); $("draft-products").append(card);
    }
    validate(draft);
    $("build-zip").onclick = async () => {
      try { await saving; post(`/api/jobs/${id}/build-zip`); }
      catch (error) { appMessage(error.message, true); }
    };
  } catch (error) { appMessage(error.message, true); }
}

$("revise-source").onclick = async () => {
  try {
    const revised = await request(`/api/jobs/${job.id}/revise`);
    $("review").dataset.job = "";
    watch(revised);
  } catch (error) { appMessage(error.message, true); }
};

let captionServiceReady = false;
const allowedCaptionProviders = new Set(["gemini", "lm-studio"]);
const savedCaptionProvider = localStorage.getItem("caption-provider");
if (allowedCaptionProviders.has(savedCaptionProvider)) $("caption-provider").value = savedCaptionProvider;
async function refreshCaptionStatus() {
  $("refresh-caption-status").disabled = true;
  try {
    const selectedProvider = $("caption-provider").value;
    const state = await request(`/api/caption-status?provider=${encodeURIComponent(selectedProvider)}`, undefined, "GET");
    captionServiceReady = state.ready;
    $("caption-service-status").textContent = state.message;
    const previous = $("caption-model").value;
    $("caption-model").replaceChildren();
    for (const model of state.models) {
      const option = document.createElement("option"); option.value = model; option.textContent = model;
      $("caption-model").append(option);
    }
    if (state.models.includes(previous)) $("caption-model").value = previous;
    for (const button of document.querySelectorAll(".generate-caption")) {
      button.disabled = !state.ready || Boolean(job?.export || job?.running || button.dataset.running);
    }
  } catch (error) {
    captionServiceReady = false;
    $("caption-service-status").textContent = "Caption provider unavailable. Refresh status to retry.";
    document.querySelectorAll(".generate-caption").forEach(button => { button.disabled = true; });
  } finally { $("refresh-caption-status").disabled = false; }
}
$("refresh-caption-status").onclick = refreshCaptionStatus;
$("caption-provider").onchange = () => {
  localStorage.setItem("caption-provider", $("caption-provider").value);
  refreshCaptionStatus();
};
