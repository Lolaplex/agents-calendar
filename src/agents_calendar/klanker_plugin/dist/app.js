"use strict";
// A thin window on the calendar tools. Everything goes through the app
// (postMessage); the window itself has no network and no storage.

const TEXT = {
  en: {
    today: "Today", back: "Previous week", next: "Next week", add: "New event", save: "Save", cancel: "Cancel",
    title: "Title", day: "Day", from: "From", to: "To", allDay: "All day", place: "Place", empty: "No events this week.",
    remove: "Delete", sure: "Really delete?", loading: "Loading…", connect: "Connect calendar",
    intro: "Enter the CalDAV address of your calendar, or the address of an .ics feed to only read it. Use an app password if your provider offers one. It stays on this computer.",
    url: "Address", user: "User name", password: "Password", order: "The end must be after the start.", login: "Login refused. Check the user name and password.", nothing: "No calendar found at this address.", other: "Other calendar",
  },
  de: {
    today: "Heute", back: "Vorige Woche", next: "Nächste Woche", add: "Neuer Termin", save: "Speichern", cancel: "Abbrechen",
    title: "Titel", day: "Tag", from: "Von", to: "Bis", allDay: "Ganztägig", place: "Ort", empty: "Keine Termine in dieser Woche.",
    remove: "Löschen", sure: "Wirklich löschen?", loading: "Lädt…", connect: "Kalender verbinden",
    intro: "Trage die CalDAV-Adresse deines Kalenders ein, oder die Adresse eines .ics-Abos, um nur zu lesen. Nimm ein App-Passwort, wenn dein Anbieter eins anbietet. Es bleibt auf diesem Computer.",
    url: "Adresse", user: "Benutzername", password: "Passwort", order: "Das Ende muss nach dem Anfang liegen.", login: "Anmeldung abgelehnt. Prüfe Benutzername und Passwort.", nothing: "Unter dieser Adresse ist kein Kalender.", other: "Anderer Kalender",
  },
};

const app = document.getElementById("app");
const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
const waiting = new Map();
let lang = "en";
let t = TEXT.en;
let monday = weekStart(new Date());
let count = 0;
let turn = 0;

addEventListener("message", (event) => {
  if (event.source !== parent) return;
  const done = waiting.get(event.data?.id);
  if (!done) return;
  waiting.delete(event.data.id);
  done(event.data);
});

function ask(method, params) {
  return new Promise((resolve, reject) => {
    const id = `c${++count}`;
    waiting.set(id, (answer) => {
      if (!answer.error) return resolve(answer.result);
      reject(new Error(typeof answer.error === "string" ? answer.error : answer.error.message || "error"));
    });
    parent.postMessage({ id, method, params }, "*");
  });
}

async function tool(name, params = {}) {
  const answer = await ask("capability.invoke", { capability_id: `calendar.window.${name}`, params });
  const output = answer.output;
  const text = output?.content?.[0]?.text ?? "";
  if (output?.isError) throw new Error(text);
  const value = JSON.parse(text);
  if (value?.error) throw new Error(value.error);
  return value;
}

/** Everything a calendar sends ends up as text, never as markup. */
function el(name, props = {}, ...children) {
  const node = Object.assign(document.createElement(name), props);
  node.append(...children.filter((child) => child !== null));
  return node;
}

function iso(day) {
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
}

function plusDays(day, days) {
  return new Date(day.getFullYear(), day.getMonth(), day.getDate() + days);
}

function weekStart(day) {
  return plusDays(day, -((day.getDay() + 6) % 7));
}

/** Days an event touches. The end is not part of it (RFC 5545). */
function onDay(event, day) {
  const start = event.dtstart_local;
  const end = event.dtend_local || start;
  const next = iso(plusDays(new Date(`${day}T00:00`), 1));
  if (event.all_day) return start < next && (end > day || start === day);
  return start.slice(0, 10) < next && (end.slice(0, 19) > `${day}T00:00:00` || start.slice(0, 10) === day);
}

function hours(event, day) {
  if (event.all_day) return t.allDay;
  const from = event.dtstart_local.slice(0, 10) === day ? event.dtstart_local.slice(11, 16) : "…";
  const end = event.dtend_local || "";
  const to = end.slice(0, 10) === day ? end.slice(11, 16) : end ? "…" : "";
  return to ? `${from}–${to}` : from;
}

function field(label, props) {
  const input = el("input", props);
  return [el("label", {}, label, input), input];
}

function failure(error) {
  const known = error.message.includes("login refused") ? t.login : error.message.includes("home-set not found") ? t.nothing : error.message;
  return el("p", { className: "error", role: "alert", textContent: known });
}

/** Runs one action, keeps its button from being pressed twice, shows errors. */
async function act(button, place, action) {
  place.querySelector(".error")?.remove();
  button.disabled = true;
  try {
    await action();
  } catch (error) {
    place.append(failure(error));
  } finally {
    button.disabled = false;
  }
}

/** The app's frame does not let a window submit forms, so the button and the
 *  Enter key do it here. */
function onSave(form, button, action) {
  const save = () => { if (!button.disabled && form.reportValidity()) void act(button, form, action); };
  button.onclick = save;
  form.onkeydown = (event) => {
    if (event.key !== "Enter" || event.target.tagName !== "INPUT") return;
    event.preventDefault();
    save();
  };
}

function showConnect(cancel) {
  const [urlLabel, url] = field(t.url, { type: "url", required: true, placeholder: "https://", name: "url" });
  const [userLabel, user] = field(t.user, { autocomplete: "off", name: "user" });
  const [passLabel, password] = field(t.password, { type: "password", autocomplete: "off", name: "password" });
  const save = el("button", { className: "main", type: "button", textContent: t.connect });
  const form = el("form", {}, el("h1", { textContent: t.connect }), el("p", { textContent: t.intro }), urlLabel, userLabel, passLabel,
    el("div", { className: "row" }, save, cancel ? el("button", { type: "button", textContent: t.cancel, onclick: () => void showWeek() }) : null));
  onSave(form, save, async () => {
    await tool("connect", { url: url.value, username: user.value, password: password.value });
    await showWeek();
  });
  app.replaceChildren(form);
  url.focus();
}

function addForm(close) {
  const now = new Date();
  const today = weekStart(now).getTime() === monday.getTime() ? now : monday;
  const [titleLabel, title] = field(t.title, { required: true, name: "title" });
  const [dayLabel, day] = field(t.day, { type: "date", required: true, value: iso(today), name: "day" });
  const [fromLabel, from] = field(t.from, { type: "time", value: "10:00", name: "from" });
  const [toLabel, to] = field(t.to, { type: "time", value: "11:00", name: "to" });
  const [placeLabel, place] = field(t.place, { name: "place" });
  const whole = el("input", { type: "checkbox", name: "allDay" });
  whole.onchange = () => { from.disabled = to.disabled = whole.checked; };
  const save = el("button", { className: "main", type: "button", textContent: t.save });
  const form = el("form", {}, titleLabel, el("div", { className: "row" }, dayLabel, fromLabel, toLabel),
    el("label", { className: "check" }, whole, t.allDay), placeLabel,
    el("div", { className: "row" }, save, el("button", { type: "button", textContent: t.cancel, onclick: close })));
  onSave(form, save, async () => {
    if (!whole.checked && !(from.value && to.value > from.value)) throw new Error(t.order);
    await tool("add", {
      summary: title.value,
      dtstart: whole.checked ? day.value : `${day.value}T${from.value}:00`,
      dtend: whole.checked ? day.value : `${day.value}T${to.value}:00`,
      all_day: whole.checked, location: place.value, timezone: zone,
    });
    monday = weekStart(new Date(`${day.value}T00:00`));
    await showWeek();
  });
  return form;
}

function eventRow(event, day) {
  const remove = el("button", { className: "danger", type: "button", textContent: t.remove });
  const more = el("div", { className: "more" });
  for (const text of [event.location, event.description, event.calendar]) if (text) more.append(el("p", { textContent: text }));
  let sure = false;
  remove.onclick = () => {
    if (!sure) {
      sure = true;
      remove.textContent = t.sure;
      return;
    }
    void act(remove, more, async () => {
      await tool("delete", { href: event.href, etag: event.etag });
      await showWeek();
    });
  };
  if (event.href && event.etag) more.append(remove);
  return el("details", {}, el("summary", {}, el("time", { textContent: hours(event, day) }), el("span", { textContent: event.summary || "–" })), more);
}

async function showWeek() {
  const mine = ++turn;
  const last = plusDays(monday, 6);
  const range = new Intl.DateTimeFormat(lang, { day: "numeric", month: "long", year: "numeric" }).formatRange(monday, last);
  const go = (day) => () => { monday = weekStart(day); void showWeek(); };
  const place = el("div");
  const add = el("button", { className: "main", type: "button", textContent: t.add });
  add.onclick = () => { const form = addForm(() => place.replaceChildren()); place.replaceChildren(form); form.querySelector("input").focus(); };
  const list = el("section", {}, el("p", { textContent: t.loading }));
  app.replaceChildren(
    el("header", {}, el("h1", { textContent: range }),
      el("button", { type: "button", textContent: "‹", ariaLabel: t.back, onclick: go(plusDays(monday, -7)) }),
      el("button", { type: "button", textContent: t.today, onclick: go(new Date()) }),
      el("button", { type: "button", textContent: "›", ariaLabel: t.next, onclick: go(plusDays(monday, 7)) }), add),
    place, list, el("button", { type: "button", textContent: t.other, onclick: () => showConnect(true) }));
  let events;
  try {
    events = await tool("list", { start: iso(monday), end: iso(plusDays(monday, 7)), timezone: zone });
  } catch (error) {
    if (mine === turn) list.replaceChildren(failure(error));
    return;
  }
  if (mine !== turn) return;
  list.replaceChildren();
  const heading = new Intl.DateTimeFormat(lang, { weekday: "long", day: "numeric", month: "long" });
  for (let i = 0; i < 7; i += 1) {
    const day = plusDays(monday, i);
    const rows = events.filter((event) => event.dtstart_local && onDay(event, iso(day)));
    if (!rows.length) continue;
    rows.sort((a, b) => Number(b.all_day) - Number(a.all_day) || a.dtstart_local.localeCompare(b.dtstart_local));
    list.append(el("h2", { textContent: heading.format(day), className: iso(day) === iso(new Date()) ? "today" : "" }), ...rows.map((row) => eventRow(row, iso(day))));
  }
  if (!list.children.length) list.append(el("p", { textContent: t.empty }));
}

async function start() {
  try {
    const context = await ask("ui.context", {});
    lang = context.lang || "en";
    t = TEXT[lang.slice(0, 2)] || TEXT.en;
    document.documentElement.lang = lang;
    document.documentElement.classList.toggle("light", context.theme === "light");
    for (const [name, value] of Object.entries(context.colors || {})) document.documentElement.style.setProperty(`--${name}`, value);
  } catch { /* An older app has no context. The defaults stay readable. */ }
  try {
    const { connected } = await tool("connected");
    if (connected) await showWeek();
    else showConnect(false);
  } catch (error) {
    app.replaceChildren(failure(error));
  }
}

void start();
