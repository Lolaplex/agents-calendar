"use strict";
// A thin window on the calendar tools. Everything goes through the app
// (postMessage); the window itself has no network and no storage.

const TEXT = {
  en: {
    today: "Today", back: "Previous week", next: "Next week", add: "New event", save: "Save", cancel: "Cancel",
    title: "Title", day: "Day", from: "From", to: "To", allDay: "All day", place: "Place", empty: "No events this week.",
    remove: "Delete", sure: "Really delete?", loading: "Loading…", connect: "Connect calendar",
    intro: "Enter the CalDAV address of your calendar, or the address of an .ics feed to only read it. Use an app password if your provider offers one. It stays on this computer.",
    url: "Address", user: "User name", password: "Password", order: "The end must be after the start.", login: "Login refused. Check the user name and password.", nothing: "No calendar found at this address.",
    repeat: "Repeat", once: "Never", daily: "Daily", weekly: "Weekly", monthly: "Monthly", yearly: "Yearly", calendar: "Calendar", series: "Really delete all dates?",
    links: "Connect and share", close: "Back", out: "Klanker in your other calendars", outIntro: "Add Klanker's calendar to your phone or computer as a CalDAV account. Changes go both ways.",
    makePassword: "Create access", newPassword: "New password", stop: "Stop", server: "Server", copy: "Copy", copied: "Copied", once2: "You see this password only now. A new one replaces it.",
    active: "Access is set up. For another device, or if you lost the password, create a new one. The old one then stops working.",
    where: "iPhone: Settings → Apps → Calendar → Calendar Accounts → Add Account → Other → Add CalDAV Account. Android: with the app DAVx⁵.",
    link: "Link to look only", linkIntro: "Whoever has this link sees all your events here and changes nothing. It also works for Google Calendar (From URL).", makeLink: "Create link",
    local: "Open Klanker through its internet address to do this. Other devices cannot reach this one.",
    inside: "Your other calendar in Klanker", inIntro: "Show the calendar you already use here too. Klanker can then read it and write into it.", isIn: "Connected.", disconnect: "Disconnect", unreachable: "Your other calendar does not answer: ", again: "Its password is missing on this computer. Connect it again under “Connect and share”.",
    week: "Week", month: "Month", emptyMonth: "No events this month.", import: "Import .ics", noEvents: "No events in this file.",
    imported: (n) => `${n} event${n === 1 ? "" : "s"} imported.`,
  },
  de: {
    today: "Heute", back: "Vorige Woche", next: "Nächste Woche", add: "Neuer Termin", save: "Speichern", cancel: "Abbrechen",
    title: "Titel", day: "Tag", from: "Von", to: "Bis", allDay: "Ganztägig", place: "Ort", empty: "Keine Termine in dieser Woche.",
    remove: "Löschen", sure: "Wirklich löschen?", loading: "Lädt…", connect: "Kalender verbinden",
    intro: "Trage die CalDAV-Adresse deines Kalenders ein, oder die Adresse eines .ics-Abos, um nur zu lesen. Nimm ein App-Passwort, wenn dein Anbieter eins anbietet. Es bleibt auf diesem Computer.",
    url: "Adresse", user: "Benutzername", password: "Passwort", order: "Das Ende muss nach dem Anfang liegen.", login: "Anmeldung abgelehnt. Prüfe Benutzername und Passwort.", nothing: "Unter dieser Adresse ist kein Kalender.",
    repeat: "Wiederholen", once: "Nie", daily: "Täglich", weekly: "Wöchentlich", monthly: "Monatlich", yearly: "Jährlich", calendar: "Kalender", series: "Wirklich alle Termine der Serie löschen?",
    links: "Verbinden und teilen", close: "Zurück", out: "Klanker in deinen anderen Kalendern", outIntro: "Füge Klankers Kalender auf Handy oder Computer als CalDAV-Account hinzu. Änderungen gehen in beide Richtungen.",
    makePassword: "Zugang erstellen", newPassword: "Neues Passwort", stop: "Beenden", server: "Server", copy: "Kopieren", copied: "Kopiert", once2: "Dieses Passwort siehst du nur jetzt. Ein neues ersetzt es.",
    active: "Der Zugang ist eingerichtet. Für ein weiteres Gerät, oder wenn das Passwort weg ist, erstelle ein neues. Das alte gilt dann nicht mehr.",
    where: "iPhone: Einstellungen → Apps → Kalender → Kalenderaccounts → Account hinzufügen → Andere → CalDAV-Account hinzufügen. Android: mit der App DAVx⁵.",
    link: "Link nur zum Ansehen", linkIntro: "Wer diesen Link hat, sieht alle deine Termine hier und ändert nichts. Er geht auch für Google Kalender (Per URL).", makeLink: "Link erstellen",
    local: "Öffne Klanker dafür über seine Internet-Adresse. Diese hier erreichen andere Geräte nicht.",
    inside: "Dein anderer Kalender in Klanker", inIntro: "Zeig den Kalender, den du schon nutzt, auch hier. Klanker kann ihn dann lesen und hineinschreiben.", isIn: "Verbunden.", disconnect: "Trennen", unreachable: "Dein anderer Kalender antwortet nicht: ", again: "Auf diesem Computer fehlt das Passwort. Verbinde ihn unter „Verbinden und teilen“ neu.",
    week: "Woche", month: "Monat", emptyMonth: "Keine Termine in diesem Monat.", import: ".ics importieren", noEvents: "Keine Termine in dieser Datei.",
    imported: (n) => `${n} ${n === 1 ? "Termin" : "Termine"} importiert.`,
  },
};

const app = document.getElementById("app");
const zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
const waiting = new Map();
let lang = "en";
let t = TEXT.en;
let monday = weekStart(new Date());
let cursor = new Date();
let view = "week";
let selected = "";
let flash = null;
let reopen = new Set();
/** What `connected` last said, and the calendars to write into. */
let state = {};
let calendars = [];
let target = "";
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
  const known = error.message === "login refused, check the user name and password" ? t.login : error.message.includes("home-set not found") ? t.nothing : error.message;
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

function button(text, className, onclick) {
  return el("button", { type: "button", textContent: text, className, onclick });
}

function connectForm() {
  const [urlLabel, url] = field(t.url, { type: "url", required: true, placeholder: "https://", name: "url" });
  const [userLabel, user] = field(t.user, { autocomplete: "off", name: "user" });
  const [passLabel, password] = field(t.password, { type: "password", autocomplete: "off", name: "password" });
  const save = button(t.connect, "main");
  const form = el("form", {}, el("p", { textContent: t.intro }), urlLabel, userLabel, passLabel, el("div", { className: "row" }, save));
  onSave(form, save, async () => {
    await tool("connect", { url: url.value, username: user.value, password: password.value });
    await start();
  });
  return form;
}

/** A value to take over by hand into another program. */
function toCopy(label, value) {
  const input = el("input", { value, readOnly: true, onfocus: () => input.select() });
  const copy = button(t.copy, "", async () => {
    input.focus();
    input.select();
    // The window may not use the clipboard of newer browsers.
    if (document.execCommand("copy")) copy.textContent = t.copied;
  });
  return el("label", {}, label, el("div", { className: "row copy" }, input, copy));
}

function box(title, intro, ...rest) {
  return el("section", { className: "box" }, el("h2", { textContent: title }), el("p", { textContent: intro }), ...rest);
}

function showLinks(fresh = {}) {
  const parts = [el("header", {}, el("h1", { textContent: t.links }), button(t.close, "", () => void render()))];
  const outside = state.outside;
  if (outside) {
    const change = (what, on) => async () => {
      const answer = await tool("open", { what, on });
      state.outside = answer.outside;
      showLinks(answer);
    };
    const doing = (text, className, what, on) => {
      const node = button(text, className);
      node.onclick = () => void act(node, node.closest("section"), change(what, on));
      return node;
    };
    if (location.protocol !== "https:") {
      parts.push(box(t.out, t.local));
    } else {
      const account = fresh.password
        ? [toCopy(t.server, location.host), toCopy(t.user, fresh.user), toCopy(t.password, fresh.password), el("p", { textContent: t.once2 }), el("p", { textContent: t.where })]
        : outside.account ? [el("p", { textContent: t.active })] : [];
      parts.push(box(t.out, t.outIntro, ...account, el("div", { className: "row" },
        doing(outside.account ? t.newPassword : t.makePassword, outside.account ? "" : "main", "password", true),
        outside.account ? doing(t.stop, "danger", "password", false) : null)));
      parts.push(box(t.link, t.linkIntro, outside.link ? toCopy(t.link, location.origin + outside.link) : null, el("div", { className: "row" },
        outside.link ? doing(t.stop, "danger", "link", false) : doing(t.makeLink, "", "link", true))));
    }
  }
  const broken = state.connected && state.problem;
  const drop = button(t.disconnect, "danger");
  drop.onclick = () => void act(drop, drop.closest("section"), async () => {
    await tool("disconnect");
    state = await tool("connected");
    calendars = [];
    showLinks();
  });
  parts.push(state.connected ? box(t.inside, broken ? t.again : t.isIn, broken ? connectForm() : null, el("div", { className: "row" }, drop)) : box(t.inside, t.inIntro, connectForm()));
  app.replaceChildren(...parts);
}

function choice(label, options, props = {}) {
  const select = el("select", props, ...options.map(([value, text]) => el("option", { value, textContent: text })));
  return [el("label", {}, label, select), select];
}

function addForm(close, preset) {
  const now = new Date();
  const today = preset || (weekStart(now).getTime() === monday.getTime() ? now : monday);
  const [titleLabel, title] = field(t.title, { required: true, name: "title" });
  const [dayLabel, day] = field(t.day, { type: "date", required: true, value: iso(today), name: "day" });
  const [fromLabel, from] = field(t.from, { type: "time", value: "10:00", name: "from" });
  const [toLabel, to] = field(t.to, { type: "time", value: "11:00", name: "to" });
  const [placeLabel, place] = field(t.place, { name: "place" });
  const whole = el("input", { type: "checkbox", name: "allDay" });
  whole.onchange = () => { from.disabled = to.disabled = whole.checked; };
  const [repeatLabel, repeat] = choice(t.repeat, [["", t.once], ["daily", t.daily], ["weekly", t.weekly], ["monthly", t.monthly], ["yearly", t.yearly]], { name: "repeat" });
  const writable = calendars.filter((row) => !row.components?.length || row.components.includes("VEVENT"));
  const [calendarLabel, calendar] = choice(t.calendar, writable.map((row) => [row.href, row.displayname]), { name: "calendar" });
  if (target) calendar.value = target;
  calendar.onchange = () => { target = calendar.value; };
  const save = el("button", { className: "main", type: "button", textContent: t.save });
  const form = el("form", {}, titleLabel, el("div", { className: "row" }, dayLabel, fromLabel, toLabel),
    el("label", { className: "check" }, whole, t.allDay), el("div", { className: "row" }, repeatLabel, writable.length > 1 ? calendarLabel : null), placeLabel,
    el("div", { className: "row" }, save, el("button", { type: "button", textContent: t.cancel, onclick: close })));
  onSave(form, save, async () => {
    if (!whole.checked && !(from.value && to.value > from.value)) throw new Error(t.order);
    await tool("add", {
      summary: title.value,
      dtstart: whole.checked ? day.value : `${day.value}T${from.value}:00`,
      dtend: whole.checked ? day.value : `${day.value}T${to.value}:00`,
      all_day: whole.checked, location: place.value, timezone: zone, repeat: repeat.value, calendar: writable.length > 1 ? calendar.value : "",
    });
    const when = new Date(`${day.value}T00:00`);
    monday = weekStart(when);
    cursor = when;
    await render();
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
      remove.textContent = event.repeats ? t.series : t.sure;
      return;
    }
    void act(remove, more, async () => {
      await tool("delete", { href: event.href, etag: event.etag });
      await render();
    });
  };
  if (event.href && event.etag) more.append(remove);
  const row = el("details", {}, el("summary", {}, el("time", { textContent: hours(event, day) }), el("span", { textContent: event.summary || "–" })), more);
  if (event.href) {
    row.dataset.href = event.href;
    if (reopen.has(event.href)) row.open = true;
  }
  return row;
}

/** Folds the continuation lines of an iCalendar stream back into one. */
function unfoldIcs(text) {
  const flat = [];
  for (const line of text.replace(/\r\n/g, "\n").replace(/\r/g, "\n").split("\n")) {
    if (/^[ \t]/.test(line) && flat.length) flat[flat.length - 1] += line.slice(1);
    else if (line.trim()) flat.push(line);
  }
  return flat;
}

function unesc(value) {
  return value.replace(/\\n/gi, "\n").replace(/\\,/g, ",").replace(/\\;/g, ";").replace(/\\\\/g, "\\");
}

/** An iCalendar date or date-time as the shapes `add` already takes. */
function icsDate(value, params) {
  const dateOnly = /VALUE=DATE(?!-TIME)/.test(params) || !/T/.test(value);
  const match = /^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?(Z)?)?/.exec(value);
  if (!match) return null;
  const [, year, month, day, hour, minute, second, zulu] = match;
  if (dateOnly) return { stamp: `${year}-${month}-${day}`, allDay: true };
  const stamp = `${year}-${month}-${day}T${hour}:${minute}:${second || "00"}${zulu ? "Z" : ""}`;
  return { stamp, allDay: false };
}

/** The VEVENTs of a single .ics file, cut down to what `add` understands. */
function parseIcs(text) {
  const events = [];
  let current = null;
  for (const line of unfoldIcs(text)) {
    if (line === "BEGIN:VEVENT") current = {};
    else if (line === "END:VEVENT") {
      if (current?.dtstart) events.push(current);
      current = null;
    } else if (current) {
      const match = /^([A-Z0-9-]+)(;[^:]*)?:(.*)$/.exec(line);
      if (!match) continue;
      const [, name, rawParams, rawValue] = match;
      const params = (rawParams || "").toUpperCase();
      const value = rawValue;
      if (name === "SUMMARY") current.summary = unesc(value);
      else if (name === "LOCATION") current.location = unesc(value);
      else if (name === "DTSTART") {
        const parsed = icsDate(value, params);
        if (parsed) {
          current.dtstart = parsed.stamp;
          current.all_day = parsed.allDay;
        }
      } else if (name === "DTEND") {
        const parsed = icsDate(value, params);
        if (parsed) current.dtend = parsed.stamp;
      } else if (name === "RRULE") {
        const freq = /FREQ=(DAILY|WEEKLY|MONTHLY|YEARLY)/.exec(value.toUpperCase());
        if (freq) current.repeat = freq[1].toLowerCase();
      }
    }
  }
  return events;
}

async function importFile(input) {
  const file = input.files?.[0];
  input.value = "";
  if (!file) return;
  let text;
  try {
    text = await file.text();
  } catch {
    flash = { text: t.noEvents, error: true };
    await render();
    return;
  }
  try {
    const events = parseIcs(text);
    if (!events.length) throw new Error(t.noEvents);
    for (const event of events) {
      await tool("add", {
        summary: event.summary || "",
        dtstart: event.dtstart,
        dtend: event.dtend || event.dtstart,
        all_day: Boolean(event.all_day),
        location: event.location || "",
        timezone: zone,
        repeat: event.repeat || "",
        calendar: target || "",
      });
    }
    flash = { text: t.imported(events.length), error: false };
  } catch (error) {
    flash = { text: error.message, error: true };
  }
  await render();
}

function importControl() {
  const input = el("input", { type: "file", accept: ".ics,text/calendar", className: "file" });
  input.onchange = () => void importFile(input);
  return el("label", { className: "import" }, input, t.import);
}

function switcher() {
  const pick = (next) => () => {
    if (view === next) return;
    view = next;
    selected = "";
    flash = null;
    void render();
  };
  return el("div", { className: "switch", role: "group" },
    button(t.week, view === "week" ? "on" : "", pick("week")),
    button(t.month, view === "month" ? "on" : "", pick("month")));
}

function render() {
  return view === "month" ? showMonth() : showWeek();
}

function flashNote() {
  return flash ? el("p", { className: flash.error ? "error" : "note", role: flash.error ? "alert" : "status", textContent: flash.text }) : null;
}

async function fetchEvents(start, end) {
  const answer = await tool("list", { start: iso(start), end: iso(end), timezone: zone });
  const events = Array.isArray(answer) ? answer : answer.events;
  if (!calendars.length) calendars = await tool("calendars");
  return { events, missing: answer.unreachable || "" };
}

function missingNote(missing) {
  return missing ? failure(new Error(t.unreachable + (missing.includes("CALDAV_") ? t.again : missing))) : null;
}

function header(titleText, goPrev, goToday, goNext, add) {
  return el("header", {}, el("h1", { textContent: titleText }),
    el("button", { type: "button", textContent: "‹", ariaLabel: t.back, onclick: goPrev }),
    el("button", { type: "button", textContent: t.today, onclick: goToday }),
    el("button", { type: "button", textContent: "›", ariaLabel: t.next, onclick: goNext }),
    switcher(), add, importControl());
}

async function showWeek() {
  const mine = ++turn;
  const last = plusDays(monday, 6);
  const range = new Intl.DateTimeFormat(lang, { day: "numeric", month: "long", year: "numeric" }).formatRange(monday, last);
  const go = (day) => () => { monday = weekStart(day); flash = null; void showWeek(); };
  const place = el("div");
  const add = el("button", { className: "main", type: "button", textContent: t.add });
  add.onclick = () => { const form = addForm(() => place.replaceChildren()); place.replaceChildren(form); form.querySelector("input").focus(); };
  const list = el("section", {}, el("p", { textContent: t.loading }));
  app.replaceChildren(
    header(range, go(plusDays(monday, -7)), go(new Date()), go(plusDays(monday, 7)), add),
    flashNote(), place, list, button(t.links, "", () => showLinks()));
  let events;
  let missing = "";
  try {
    ({ events, missing } = await fetchEvents(monday, plusDays(monday, 7)));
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
  if (missing) list.prepend(missingNote(missing));
}

/** The day detail under the month grid: inspect, delete, add. */
function dayDetail(day, events, detail) {
  detail.replaceChildren();
  const rows = events.filter((event) => event.dtstart_local && onDay(event, day));
  rows.sort((a, b) => Number(b.all_day) - Number(a.all_day) || a.dtstart_local.localeCompare(b.dtstart_local));
  const heading = new Intl.DateTimeFormat(lang, { weekday: "long", day: "numeric", month: "long" }).format(new Date(`${day}T00:00`));
  detail.append(el("h2", { textContent: heading, className: day === iso(new Date()) ? "today" : "" }));
  const place = el("div");
  const add = el("button", { className: "main", type: "button", textContent: t.add });
  add.onclick = () => {
    const form = addForm(() => place.replaceChildren(), new Date(`${day}T00:00`));
    place.replaceChildren(form);
    form.querySelector("input").focus();
  };
  detail.append(...rows.map((row) => eventRow(row, day)), place, el("div", { className: "row" }, add));
}

async function showMonth() {
  const mine = ++turn;
  const first = new Date(cursor.getFullYear(), cursor.getMonth(), 1);
  const start = weekStart(first);
  const inMonth = new Date(cursor.getFullYear(), cursor.getMonth() + 1, 0).getDate();
  const lead = (first.getDay() + 6) % 7;
  const cells = Math.ceil((lead + inMonth) / 7) * 7;
  const end = plusDays(start, cells);
  const title = new Intl.DateTimeFormat(lang, { month: "long", year: "numeric" }).format(first);
  const shift = (months) => () => {
    cursor = new Date(cursor.getFullYear(), cursor.getMonth() + months, 1);
    selected = "";
    flash = null;
    void showMonth();
  };
  const today = () => { cursor = new Date(); selected = ""; flash = null; void showMonth(); };
  const place = el("div");
  const add = el("button", { className: "main", type: "button", textContent: t.add });
  add.onclick = () => { const form = addForm(() => place.replaceChildren()); place.replaceChildren(form); form.querySelector("input").focus(); };
  const grid = el("section", { className: "gridwrap" }, el("p", { textContent: t.loading }));
  const detail = el("section", {});
  app.replaceChildren(
    header(title, shift(-1), today, shift(1), add),
    flashNote(), place, grid, detail, button(t.links, "", () => showLinks()));
  let events;
  let missing = "";
  try {
    ({ events, missing } = await fetchEvents(start, end));
  } catch (error) {
    if (mine === turn) grid.replaceChildren(failure(error));
    return;
  }
  if (mine !== turn) return;
  const weekday = new Intl.DateTimeFormat(lang, { weekday: "short" });
  const names = el("div", { className: "grid names" },
    ...Array.from({ length: 7 }, (_, i) => el("span", { className: "wn", textContent: weekday.format(plusDays(start, i)) })));
  const table = el("div", { className: "grid" });
  const todayIso = iso(new Date());
  for (let i = 0; i < cells; i += 1) {
    const day = plusDays(start, i);
    const key = iso(day);
    const cell = el("div", {
      className: `day${day.getMonth() !== cursor.getMonth() ? " dim" : ""}${key === todayIso ? " today" : ""}${key === selected ? " picked" : ""}`,
      role: "button", tabIndex: 0,
    }, el("span", { className: "num", textContent: String(day.getDate()) }));
    const rows = events.filter((event) => event.dtstart_local && onDay(event, key));
    rows.sort((a, b) => Number(b.all_day) - Number(a.all_day) || a.dtstart_local.localeCompare(b.dtstart_local));
    for (const row of rows.slice(0, 4)) {
      cell.append(el("span", { className: "chip" },
        row.all_day ? null : el("time", { textContent: row.dtstart_local.slice(0, 10) === key ? row.dtstart_local.slice(11, 16) : "…" }),
        row.summary || "–"));
    }
    if (rows.length > 4) cell.append(el("span", { className: "chip more-chip", textContent: `+${rows.length - 4}` }));
    const pick = () => {
      selected = key;
      grid.querySelectorAll(".day.picked").forEach((node) => node.classList.remove("picked"));
      cell.classList.add("picked");
      dayDetail(key, events, detail);
    };
    cell.onclick = pick;
    cell.onkeydown = (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); pick(); } };
    table.append(cell);
  }
  grid.replaceChildren(names, table);
  if (missing) grid.prepend(missingNote(missing));
  if (selected && selected >= iso(start) && selected < iso(end)) {
    dayDetail(selected, events, detail);
  } else {
    detail.replaceChildren();
    if (!events.length) detail.append(el("p", { textContent: t.emptyMonth }));
  }
}

/** A quiet reload, so changes from agents and phones just appear. Open forms
 *  and half-typed input stay untouched. */
function refresh() {
  if (document.hidden) return;
  if (document.querySelector("form")) return;
  const active = document.activeElement;
  if (active && /^(INPUT|SELECT|TEXTAREA)$/.test(active.tagName)) return;
  reopen = new Set([...document.querySelectorAll("details[data-href][open]")].map((row) => row.dataset.href));
  void render().finally(() => { reopen = new Set(); });
}

function armLiveRefresh() {
  setInterval(refresh, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  try {
    const source = new EventSource("/v1/events");
    source.onmessage = () => refresh();
    source.onerror = () => { source.close(); };
  } catch { /* The window has no network of its own. Polling still covers it. */ }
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
    state = await tool("connected");
    calendars = [];
    await render();
    armLiveRefresh();
  } catch (error) {
    app.replaceChildren(failure(error));
  }
}

void start();
