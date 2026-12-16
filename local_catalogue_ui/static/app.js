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
  profileForm.querySelector("button").disabled = Boolean(busy);
  $("posts-options").disabled = Boolean(busy || !job?.profile || job?.export);
  $("generate").disabled = Boolean(busy || !job?.export || job?.catalogue);
  $("resume").disabled = Boolean(busy || !$("saved-jobs").value);
  $("reveal").disabled = Boolean(busy);
  $("zip-path").disabled = Boolean(busy);
}

function render(snapshot) {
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
  $("catalogue-result").hidden = !catalogue;
  if (catalogue) {
    const hasZip = Boolean(catalogue.zip_path);
    $("catalogue-summary").textContent = hasZip
      ? `${catalogue.products} draft products · ${catalogue.default_prices} with the NPR 1,000 default price`
      : "No products had enough information and usable photos for the ZIP.";
    $("zip-path").textContent = catalogue.zip_path ?? "";
    $("zip-path").hidden = !hasZip;
    $("reveal").hidden = !hasZip;
    $("report").href = `${base}/report`;
  }

  appMessage(job.error || job.message, Boolean(job.error));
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
}

async function request(path, body, method = "POST") {
  const options = { method, cache: "no-store" };
  if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const result = await response.json();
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
  post(`/api/jobs/${job.id}/posts`, {
    count: $("post-count").valueAsNumber,
    include_videos: $("include-videos").checked,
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
    option.textContent = `@${item.username} · ${item.posts} posts · ${new Date(item.modified * 1000).toLocaleString()}`;
    savedJobs.append(option);
  }
}).catch(() => {});
