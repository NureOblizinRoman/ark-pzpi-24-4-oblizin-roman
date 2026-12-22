const byId = (id) => document.getElementById(id);

const state = {
  ownerKey: localStorage.getItem("petfeeder-owner-key") || "",
  adminKey: sessionStorage.getItem("petfeeder-admin-key") || "",
  pets: [],
  feeders: [],
  plans: [],
  commands: [],
};

if (byId("owner-key")) byId("owner-key").value = state.ownerKey;
if (byId("admin-key")) byId("admin-key").value = state.adminKey;

document.querySelectorAll("nav a").forEach((link) => {
  if (link.pathname === location.pathname) link.setAttribute("aria-current", "page");
});
fetch("/health")
  .then((response) => {
    if (!response.ok) throw new Error();
    byId("status").textContent = "Сервер доступний";
  })
  .catch(() => { byId("status").textContent = "Сервер недоступний"; });

let messageTimer;
function message(value) {
  const box = byId("message");
  box.textContent = value;
  box.hidden = false;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => { box.hidden = true; }, 6000);
}

async function api(path, method = "GET", body = null, access = "owner") {
  const headers = {};
  if (access === "owner") {
    if (!state.ownerKey) throw new Error("Спочатку введіть ключ власника");
    headers["X-API-Key"] = state.ownerKey;
  }
  if (access === "admin") {
    state.adminKey = byId("admin-key").value.trim();
    sessionStorage.setItem("petfeeder-admin-key", state.adminKey);
    if (!state.adminKey) throw new Error("Введіть ключ адміністратора");
    headers["X-Admin-Key"] = state.adminKey;
  }
  if (body !== null) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method,
    headers,
    body: body === null ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try { detail = (await response.json()).detail || detail; } catch (_) {}
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  if (response.status === 204) return null;
  return response.json();
}

function handle(formId, action) {
  const form = byId(formId);
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try { await action(); } catch (error) { message(error.message); }
  });
}

function optionList(selectId, items, label, empty = null) {
  const select = byId(selectId);
  if (!select) return;
  const previous = select.value;
  const requested = ["plan-feeder", "command-feeder", "history-feeder"].includes(selectId)
    ? new URLSearchParams(location.search).get("feeder")
    : null;
  select.replaceChildren();
  if (empty !== null) select.add(new Option(empty, ""));
  if (!items.length && empty === null) {
    const hint = selectId === "feeder-pet"
      ? "Спочатку додайте тварину"
      : "Спочатку додайте годівницю";
    select.add(new Option(hint, ""));
  }
  items.forEach((item) => select.add(new Option(label(item), String(item.id))));
  select.disabled = !items.length && empty === null;
  const selected = previous || requested;
  if ([...select.options].some((option) => option.value === selected)) {
    select.value = selected;
  }
}

function item(container, lines, buttons = []) {
  const card = document.createElement("div");
  card.className = "item";
  lines.forEach((line) => {
    const paragraph = document.createElement("p");
    paragraph.textContent = line;
    card.append(paragraph);
  });
  buttons.forEach(([label, action]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary";
    button.textContent = label;
    button.addEventListener("click", async () => {
      try { await action(); } catch (error) { message(error.message); }
    });
    card.append(button);
  });
  container.append(card);
  return card;
}

function feederName(id) {
  return state.feeders.find((feeder) => feeder.id === id)?.name || `#${id}`;
}

function addText(parent, tag, value, className = "") {
  const element = document.createElement(tag);
  element.textContent = value;
  if (className) element.className = className;
  parent.append(element);
  return element;
}

function showEmpty(container, text) {
  container.replaceChildren();
  addText(container, "p", text, "hint");
}

function feederStatus(status) {
  return {
    online: "У мережі",
    offline: "Не в мережі",
    error: "Помилка",
  }[status] || status;
}

function countWord(count, one, few, many) {
  if (count % 10 === 1 && count % 100 !== 11) return `${count} ${one}`;
  if (count % 10 >= 2 && count % 10 <= 4 && (count % 100 < 12 || count % 100 > 14)) {
    return `${count} ${few}`;
  }
  return `${count} ${many}`;
}

function renderFeederCards(container) {
  if (!container) return;
  container.replaceChildren();
  if (!state.feeders.length) {
    addText(container, "p", "Годівниць ще немає. Додайте першу на сторінці «Годівниці».", "hint");
    return;
  }
  state.feeders.forEach((feeder) => {
    const pet = state.pets.find((item) => item.id === feeder.pet_id);
    const latest = state.commands.filter((item) => item.feeder_id === feeder.id).at(-1);
    const tile = document.createElement("article");
    tile.className = "feeder-tile";
    const title = document.createElement("div");
    title.className = "tile-title";
    addText(title, "h3", feeder.name);
    addText(title, "span", feederStatus(feeder.status), `badge ${feeder.status}`);
    tile.append(title);
    addText(tile, "p", `Тварина: ${pet?.name || "невідома"}`);
    addText(tile, "p", `Добовий ліміт: ${feeder.daily_limit_grams} г`);
    addText(tile, "p", `Плани: ${state.plans.filter((item) => item.feeder_id === feeder.id).length}`);
    addText(tile, "p", latest
      ? `Остання видача: ${latest.actual_grams ?? "очікується"} г · ${latest.status}`
      : "Видач ще немає");
    const link = document.createElement("a");
    link.href = `/static/feeder.html?id=${feeder.id}`;
    link.className = "text-link";
    link.textContent = "Докладніше про годівницю →";
    tile.append(link);
    container.append(tile);
  });
}

function renderPets() {
  const container = byId("pets");
  if (!container) return;
  if (!state.pets.length) {
    showEmpty(container, "Тварин ще немає");
    return;
  }
  container.replaceChildren();
  state.pets.forEach((pet) => {
    const tile = document.createElement("article");
    tile.className = "feeder-tile";
    addText(tile, "h3", pet.name);
    addText(tile, "p", pet.species === "cat" ? "Кіт" : "Собака");
    const count = state.feeders.filter((item) => item.pet_id === pet.id).length;
    addText(tile, "p", countWord(count, "годівниця", "годівниці", "годівниць"));
    container.append(tile);
  });
}

async function renderFeederDetail() {
  const container = byId("feeder-detail");
  if (!container) return;
  const feederId = Number(new URLSearchParams(location.search).get("id"));
  const feeder = state.feeders.find((item) => item.id === feederId);
  if (!feeder) {
    showEmpty(container, "Годівницю не знайдено серед ваших пристроїв");
    return;
  }
  const pet = state.pets.find((item) => item.id === feeder.pet_id);
  container.replaceChildren();
  const heading = document.createElement("div");
  heading.className = "tile-title";
  addText(heading, "h2", feeder.name);
  addText(heading, "span", feederStatus(feeder.status), `badge ${feeder.status}`);
  container.append(heading);
  const details = document.createElement("div");
  details.className = "detail-grid";
  for (const [label, value] of [
    ["Тварина", pet?.name || "Невідома"],
    ["Серійний номер", feeder.serial_number],
    ["Часовий пояс", feeder.timezone],
    ["Добовий ліміт", `${feeder.daily_limit_grams} г`],
  ]) {
    const box = document.createElement("div");
    addText(box, "span", label, "hint");
    addText(box, "strong", value);
    details.append(box);
  }
  container.append(details);
  const links = document.createElement("div");
  links.className = "quick-links";
  for (const [label, page] of [
    ["Редагувати план", "plans"],
    ["Видача", "commands"],
    ["Журнал", "history"],
  ]) {
    const link = document.createElement("a");
    link.href = `/static/${page}.html?feeder=${feeder.id}`;
    link.textContent = label;
    links.append(link);
  }
  container.append(links);

  const planBox = byId("feeder-plans");
  const plans = state.plans.filter((item) => item.feeder_id === feeder.id);
  if (!plans.length) showEmpty(planBox, "Планів ще немає");
  else {
    planBox.replaceChildren();
    plans.forEach((plan) => item(planBox, [
      `${plan.local_time.slice(0, 5)} · ${plan.portion_grams} г`,
      `Версія ${plan.version} · ${plan.enabled ? "Активний" : "Вимкнений"}`,
    ]));
  }

  const commandBox = byId("feeder-commands");
  const commands = state.commands.filter((entry) => entry.feeder_id === feeder.id).slice(-5).reverse();
  if (!commands.length) showEmpty(commandBox, "Видач ще немає");
  else {
    commandBox.replaceChildren();
    commands.forEach((command) => item(commandBox, [
      `#${command.id} · ${command.status} · ${command.created_at}`,
      `План ${command.requested_grams} г, факт ${command.actual_grams ?? "очікується"} г`,
    ]));
  }

  const [events, maintenance] = await Promise.all([
    api(`/events?feeder_id=${feeder.id}`),
    api(`/maintenance?feeder_id=${feeder.id}`),
  ]);
  const eventBox = byId("feeder-events");
  if (!events.length) showEmpty(eventBox, "Подій ще немає");
  else {
    eventBox.replaceChildren();
    events.slice(-5).reverse().forEach((event) => item(eventBox, [
      `${event.event_type} · ${event.created_at}`, event.details || "Без деталей",
    ]));
  }
  const maintenanceBox = byId("feeder-maintenance");
  if (!maintenance.length) showEmpty(maintenanceBox, "Записів ще немає");
  else {
    maintenanceBox.replaceChildren();
    maintenance.slice(-5).reverse().forEach((record) => item(maintenanceBox, [
      `${record.action} · ${record.created_at}`, record.note || "Без примітки",
    ]));
  }
}

async function refreshOwner() {
  if (!state.ownerKey) return;
  const [pets, feeders, plans, commands] = await Promise.all([
    api("/pets"), api("/feeders"), api("/plans"), api("/commands"),
  ]);
  Object.assign(state, { pets, feeders, plans, commands });
  optionList("feeder-pet", pets, (pet) => `${pet.name} (${pet.species === "cat" ? "кіт" : "собака"})`);
  for (const id of ["plan-feeder", "command-feeder", "history-feeder"]) {
    optionList(id, feeders, (feeder) => `${feeder.name} · #${feeder.id}`);
  }
  optionList("plan-existing", plans,
    (plan) => `#${plan.id} · ${plan.local_time.slice(0, 5)} · версія ${plan.version}`,
    "Новий план");
  for (const [formId, enabled] of [
    ["pet-form", true],
    ["feeder-form", pets.length > 0],
    ["plan-form", feeders.length > 0],
    ["command-form", feeders.length > 0],
    ["maintenance-form", feeders.length > 0],
  ]) {
    const button = byId(formId)?.querySelector("button");
    if (button) button.disabled = !enabled;
  }

  renderFeederCards(byId("feeders"));
  renderFeederCards(byId("home-feeders"));
  renderPets();
  if (byId("home-summary")) {
    const owner = await api("/users/me");
    byId("home-summary").textContent =
      `${owner.name}, у вас ${countWord(feeders.length, "годівниця", "годівниці", "годівниць")} і ${countWord(plans.length, "план", "плани", "планів")} годування`;
  }

  const plansBox = byId("plans");
  if (plansBox) {
    if (!plans.length) showEmpty(plansBox, "Планів ще немає. Додайте перший план для годівниці");
    else {
      plansBox.replaceChildren();
      plans.forEach((plan) => item(plansBox, [
        `${feederName(plan.feeder_id)} · ${plan.local_time.slice(0, 5)} · ${plan.portion_grams} г`,
        `Версія ${plan.version}, ${plan.enabled ? "активний" : "вимкнений"}`,
      ]));
    }
  }

  const commandsBox = byId("commands");
  if (commandsBox) {
    if (!commands.length) showEmpty(commandsBox, "Видач ще немає. Створіть ручну команду або дочекайтеся виконання плану");
    else {
      commandsBox.replaceChildren();
      commands.slice(-12).reverse().forEach((command) => item(commandsBox, [
    `#${command.id} · ${feederName(command.feeder_id)} · ${command.status}`,
    `Запит ${command.requested_grams} г, факт ${command.actual_grams ?? "очікується"} г`,
    `Джерело: ${command.source}, ${command.created_at}`,
  ], [
    ["Підсумок", async () => {
      const summary = await api(`/commands/${command.id}/summary`);
      message(`План ${summary.requested_grams} г, факт ${summary.actual_grams ?? "немає"} г, стан ${summary.status}`);
    }],
    ["Пояснення", async () => {
      const result = await api(`/commands/${command.id}/explanation`, "POST");
      message(result.explanation);
    }],
      ]));
    }
  }
  await refreshHistory();
  await renderFeederDetail();
  byId("status").textContent =
    `Сервер доступний · ${countWord(feeders.length, "годівниця", "годівниці", "годівниць")}`;
}

async function refreshHistory() {
  if (!byId("history-feeder")) return;
  const feederId = Number(byId("history-feeder").value);
  if (!feederId) {
    showEmpty(byId("events"), "Спочатку додайте годівницю");
    showEmpty(byId("maintenance"), "Спочатку додайте годівницю");
    return;
  }
  const [events, maintenance] = await Promise.all([
    api(`/events?feeder_id=${feederId}`),
    api(`/maintenance?feeder_id=${feederId}`),
  ]);
  const eventBox = byId("events");
  if (!events.length) showEmpty(eventBox, "Подій для цієї годівниці ще немає");
  else {
    eventBox.replaceChildren();
    events.slice(-10).reverse().forEach((event) => item(eventBox, [
      `${event.event_type} · ${event.created_at}`,
      event.details || "Без деталей",
    ]));
  }
  const maintenanceBox = byId("maintenance");
  if (!maintenance.length) showEmpty(maintenanceBox, "Записів обслуговування ще немає");
  else {
    maintenanceBox.replaceChildren();
    maintenance.slice(-10).reverse().forEach((record) => {
      const card = item(maintenanceBox, [
        `${record.action} · ${record.created_at}`,
        record.note || "Без примітки",
      ]);
      if (record.photo_base64) {
        const photo = document.createElement("img");
        const type = record.photo_base64.startsWith("iVBOR") ? "png" : "jpeg";
        photo.src = `data:image/${type};base64,${record.photo_base64}`;
        photo.alt = "Фото поповнення";
        photo.style.maxWidth = "180px";
        card.append(photo);
      }
    });
  }
  const key = `petfeeder-last-event-${feederId}`;
  const latest = Math.max(0, ...events.map((event) => event.id));
  const seen = Number(localStorage.getItem(key) || latest);
  if (latest > seen) message(`Нова подія годівниці: ${events.at(-1).event_type}`);
  localStorage.setItem(key, String(latest));
}

handle("register-form", async () => {
  const user = await api("/users", "POST", {
    name: byId("register-name").value.trim(),
    email: byId("register-email").value.trim(),
  }, "none");
  state.ownerKey = user.api_key;
  byId("owner-key").value = user.api_key;
  localStorage.setItem("petfeeder-owner-key", user.api_key);
  message("Власника створено. Збережіть ключ у безпечному місці");
  await refreshOwner();
});

handle("key-form", async () => {
  state.ownerKey = byId("owner-key").value.trim();
  localStorage.setItem("petfeeder-owner-key", state.ownerKey);
  await refreshOwner();
  message("Ключ власника збережено");
});

handle("pet-form", async () => {
  await api("/pets", "POST", {
    name: byId("pet-name").value.trim(),
    species: byId("pet-species").value,
  });
  byId("pet-name").value = "";
  await refreshOwner();
});

handle("feeder-form", async () => {
  const feeder = await api("/feeders", "POST", {
    pet_id: Number(byId("feeder-pet").value),
    name: byId("feeder-name").value.trim(),
    serial_number: byId("feeder-serial").value.trim(),
    timezone: byId("feeder-timezone").value.trim(),
    daily_limit_grams: Number(byId("feeder-limit").value),
  });
  byId("pairing").hidden = false;
  byId("pairing-qr").src = `data:image/png;base64,${feeder.pairing_qr_png}`;
  byId("device-key").textContent = `X-Device-Key: ${feeder.device_key}`;
  await refreshOwner();
});

byId("plan-existing")?.addEventListener("change", () => {
  const plan = state.plans.find((item) => item.id === Number(byId("plan-existing").value));
  if (!plan) return;
  byId("plan-feeder").value = String(plan.feeder_id);
  byId("plan-time").value = plan.local_time.slice(0, 5);
  byId("plan-grams").value = plan.portion_grams;
  byId("plan-enabled").checked = plan.enabled;
});

handle("plan-form", async () => {
  const feeder = state.feeders.find((item) => item.id === Number(byId("plan-feeder").value));
  const planId = Number(byId("plan-existing").value);
  const data = {
    local_time: byId("plan-time").value,
    timezone: feeder.timezone,
    portion_grams: Number(byId("plan-grams").value),
    enabled: byId("plan-enabled").checked,
  };
  if (planId) await api(`/plans/${planId}`, "PUT", data);
  else await api("/plans", "POST", { ...data, feeder_id: feeder.id });
  await refreshOwner();
});

handle("command-form", async () => {
  const command = await api("/commands", "POST", {
    operation_id: globalThis.crypto?.randomUUID?.()
      ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`,
    feeder_id: Number(byId("command-feeder").value),
    plan_id: null,
    plan_version: null,
    requested_grams: Number(byId("command-grams").value),
    source: "manual",
  });
  message(`Команду #${command.id} створено`);
  await refreshOwner();
});

function fileBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

handle("maintenance-form", async () => {
  const photo = byId("maintenance-photo").files[0];
  if (photo && photo.size > 1_000_000) throw new Error("Фото має бути до 1 МБ");
  const data = {
    feeder_id: Number(byId("history-feeder").value),
    action: byId("maintenance-action").value,
    note: byId("maintenance-note").value.trim(),
    photo_base64: photo ? await fileBase64(photo) : null,
  };
  await api("/maintenance", "POST", data);
  byId("maintenance-note").value = "";
  byId("maintenance-photo").value = "";
  await refreshHistory();
});

async function refreshAdmin() {
  const [stats, users, events, settings] = await Promise.all([
    api("/admin/stats", "GET", null, "admin"),
    api("/admin/users", "GET", null, "admin"),
    api("/admin/events", "GET", null, "admin"),
    api("/admin/settings", "GET", null, "admin"),
  ]);
  byId("tolerance").value = settings.tolerance_grams;
  const statsBox = byId("admin-stats");
  statsBox.replaceChildren();
  item(statsBox, ["Статистика сервісу", JSON.stringify(stats)]);
  const usersBox = byId("admin-users");
  if (!users.length) showEmpty(usersBox, "Користувачів ще немає");
  else {
    usersBox.replaceChildren();
    users.forEach((user) => item(usersBox, [
      `#${user.id} · ${user.name} · ${user.email}`,
      user.active ? "Активний" : "Заблокований",
    ], [[user.active ? "Заблокувати" : "Відновити", async () => {
      await api(`/admin/users/${user.id}/active`, "PUT",
        { active: !user.active }, "admin");
      await refreshAdmin();
    }]]));
  }
  const eventsBox = byId("admin-events");
  if (!events.length) showEmpty(eventsBox, "Подій у журналі ще немає");
  else {
    eventsBox.replaceChildren();
    events.slice(-10).reverse().forEach((event) => item(eventsBox, [
      `Годівниця #${event.feeder_id} · ${event.event_type}`,
      event.created_at,
    ]));
  }
}

async function downloadAdmin(path, filename) {
  state.adminKey = byId("admin-key").value.trim();
  const response = await fetch(path, {
    headers: { "X-Admin-Key": state.adminKey },
  });
  if (!response.ok) throw new Error(`Експорт: HTTP ${response.status}`);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

byId("refresh-owner")?.addEventListener("click", () => {
  refreshOwner().catch((error) => message(error.message));
});
byId("history-feeder")?.addEventListener("change", () => {
  refreshHistory().catch((error) => message(error.message));
});
byId("refresh-admin")?.addEventListener("click", () => {
  refreshAdmin().catch((error) => message(error.message));
});
byId("export-admin")?.addEventListener("click", () => {
  downloadAdmin("/admin/export", "petfeeder.json")
    .catch((error) => message(error.message));
});
byId("backup-admin")?.addEventListener("click", () => {
  downloadAdmin("/admin/backup.sql", "petfeeder.sql")
    .catch((error) => message(error.message));
});

handle("admin-feeder-form", async () => {
  await api(`/admin/feeders/${byId("admin-feeder-id").value}/status`, "PUT",
    { status: byId("admin-feeder-status").value }, "admin");
  await refreshAdmin();
  await refreshOwner();
});
handle("tolerance-form", async () => {
  await api("/admin/settings", "PUT",
    { tolerance_grams: Number(byId("tolerance").value) }, "admin");
  await refreshAdmin();
});

if (state.ownerKey) refreshOwner().catch((error) => message(error.message));
setInterval(() => {
  if (state.ownerKey && byId("history-feeder")) refreshHistory().catch(() => {});
}, 30000);
