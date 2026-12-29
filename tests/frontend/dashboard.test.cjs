const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { createRequire } = require("node:module");
const { resolve } = require("node:path");
const { setImmediate: tick } = require("node:timers/promises");

const root = resolve(__dirname, "../..");
const { JSDOM } = createRequire(resolve(root, "static/package.json"))("jsdom");
const source = (name) => readFileSync(resolve(root, name), "utf8");

function page(t, html, ...scripts) {
  const { window } = new JSDOM(html, { runScripts: "outside-only", url: "https://fixture.invalid/" });
  t.after(() => window.close());
  window.toastr = { error() {}, success() {} };
  for (const script of scripts) window.eval(source("static/" + script));
  return window;
}

const jquery = "node_modules/jquery/dist/jquery.min.js";

test("the theme button persists its state and leaves browser shortcuts alone", (t) => {
  const w = page(t, '<html data-theme="dark"><button data-toggle="dark-mode"></button></html>', "js/theme.js");
  const button = w.document.querySelector("button");
  const checkTheme = (dark) => {
    assert.equal(w.document.documentElement.dataset.theme, dark ? "dark" : "light");
    assert.equal(button.getAttribute("aria-pressed"), String(dark));
    assert.equal(button.title, dark ? "Switch to light mode" : "Switch to dark mode");
  };
  checkTheme(true);
  for (const key of ["ctrlKey", "metaKey"]) {
    const event = new w.KeyboardEvent("keydown", { key: "d", [key]: true, bubbles: true, cancelable: true });
    button.dispatchEvent(event);
    assert.equal(event.defaultPrevented, false);
    checkTheme(true);
  }
  button.click();
  checkTheme(false);
  assert.equal(w.document.cookie, "dark-mode=false");
  button.click();
  checkTheme(true);
  assert.equal(w.document.cookie, "dark-mode=true");
  w.document.cookie = "dark-mode=false; Domain=fixture.invalid; Path=/";
  w.dispatchEvent(new w.PageTransitionEvent("pageshow", { persisted: true }));
  checkTheme(false);
});

test("dialog treats labels as plain text and confirms a transfer only once", (t) => {
  const w = page(t, "<button>Transfer</button>", jquery,
    "node_modules/bootstrap/dist/js/bootstrap.bundle.min.js", "js/dialog.js");
  const opener = w.document.querySelector("button");
  opener.focus();
  const selections = [];
  const label = "<b>mailbox</b>";
  const options = {
    title: label,
    message: label,
    inputOptions: [{ text: label, value: "5" }],
    buttons: { cancel: { label: "Cancel" }, confirm: { label: "Transfer" } },
    callback: (id) => selections.push(id),
  };
  w.showDialog(options);
  assert.equal(w.document.querySelector(".modal b"), null);
  assert.equal(w.document.querySelector(".modal-title").textContent, label);
  assert.equal(w.document.querySelector(".modal option").textContent, label);
  w.document.querySelector(".modal-footer button").click();
  assert.deepEqual(selections, []);
  assert.equal(w.document.activeElement, opener);
  w.showDialog(options);
  const confirm = w.document.querySelector(".modal-footer button:last-child");
  confirm.click();
  confirm.click();
  assert.deepEqual(selections, ["5"]);
  assert.equal(w.document.querySelector(".modal"), null);
});

test("rapid mailbox edits serialize and roll back to the last saved value", async (t) => {
  const w = page(t, `<select class="mailbox-select" multiple data-alias-id="42">
    <option value="1" selected>A</option><option value="2">B</option>
  </select>`, jquery, "node_modules/multiple-select/dist/multiple-select.min.js", "js/index.js");
  const requests = [];
  w.fetch = (url, init) => new Promise((resolve) => {
    requests.push({ url, body: JSON.parse(init.body), resolve });
  });
  const select = w.$("select");
  select.val(["2"]).trigger("change");
  select.val(["1", "2"]).trigger("change");
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "/api/aliases/42");
  assert.deepEqual(requests[0].body.mailbox_ids, ["2"]);
  requests[0].resolve({ ok: true });
  await tick();
  assert.deepEqual(requests[1].body.mailbox_ids, ["1", "2"]);
  requests[1].resolve({ ok: false });
  await tick();
  assert.deepEqual([...select.val()], ["2"]);
  select.val([]).trigger("change");
  await tick();
  assert.deepEqual([...select.val()], ["2"]);
  assert.equal(requests.length, 2);
});

test("the Vue notification widget escapes titles and updates the unread indicator", async (t) => {
  const header = source("templates/header.html");
  const widget = header.slice(header.indexOf('<div id="notification-app"'),
    header.indexOf("{% if ZENDESK_ENABLED")).replace(/{{\s*url_for\(.*?\)\s*}}/g, "#");
  const w = page(t, widget, "node_modules/vue/dist/vue.global.prod.js");
  const title = "<b>New notification</b>";
  const requests = [];
  w.fetch = async (url) => {
    requests.push(url);
    if (requests.length === 2) throw new Error("Offline");
    if (requests.length === 4) return { ok: false };
    const first = url.endsWith("page=0");
    return { ok: true, json: async () => ({ more: first,
      notifications: [{ id: first ? 42 : 43, title, created_at: "today", read: false }] }) };
  };
  const footer = source("templates/footer.html");
  const start = footer.indexOf("Vue.createApp(");
  w.eval(footer.slice(start, footer.indexOf("</script>", start)));
  await tick();
  assert.ok(w.document.querySelector(".nav-unread"));
  assert.equal(w.document.querySelector(".font-weight-bold").textContent, title);
  assert.equal(w.document.querySelector("#notifications b"), null);
  assert.equal(w.document.querySelector(".text-muted").textContent, "today");
  w.document.querySelector(".fe-check").click();
  await tick();
  assert.ok(w.document.querySelector(".nav-unread"), "restore state after a network error");
  w.document.querySelector(".fe-check").click();
  await tick();
  assert.ok(w.document.querySelector(".nav-read"));
  const loadMore = w.document.querySelector("#notifications .text-center button");
  loadMore.click();
  await tick();
  loadMore.click();
  await tick();
  assert.equal(w.document.querySelectorAll("#notifications .dropdown-item").length, 2);
  assert.deepEqual(requests, [
    "/api/notifications?page=0", "/api/notifications/42/read", "/api/notifications/42/read",
    "/api/notifications?page=1", "/api/notifications?page=1"
  ]);
});

const bootstrap = "node_modules/bootstrap/dist/js/bootstrap.bundle.min.js";

test("the header menu and account dropdown open with the installed Bootstrap bundle", async (t) => {
  const header = source("templates/header.html");
  const account = header.match(/<a [^>]*class="nav-link pr-0 leading-none"[^>]*>/)[0];
  const menu = header.match(/<a [^>]*class="header-toggler [^>]*>/)[0];
  const w = page(t, `<div class="dropdown">${account}Account</a>
      <div class="dropdown-menu dropdown-menu-right"></div></div>
      ${menu}Menu</a><div class="collapse" id="headerMenuCollapse"></div>`, jquery, bootstrap);
  const dropdown = w.document.querySelector(".nav-link");
  dropdown.click();
  assert.equal(dropdown.getAttribute("aria-expanded"), "true");
  assert.ok(w.document.querySelector(".dropdown-menu.show"));
  const panel = w.document.getElementById("headerMenuCollapse");
  const opened = new Promise((resolve) => panel.addEventListener("shown.bs.collapse", resolve));
  w.document.querySelector(".header-toggler").click();
  await opened;
  assert.ok(panel.classList.contains("show"));
  assert.equal(dropdown.getAttribute("aria-expanded"), "false");
});

test("pricing buttons activate the corresponding plan", (t) => {
  const pricing = source("templates/dashboard/pricing.html");
  const tabs = pricing.slice(pricing.indexOf('<div class="nav btn-group'), pricing.indexOf("</div>", pricing.indexOf('id="pills-tab"'))+6);
  const w = page(t, `${tabs}<div class="tab-content">
    <div id="yearly-plan" class="tab-pane active"></div>
    <div id="monthly-plan" class="tab-pane"></div></div>`, bootstrap);
  w.document.getElementById("monthly-plan-tab").click();
  assert.equal(w.document.querySelector(".tab-pane.active").id, "monthly-plan");
  assert.equal(w.document.getElementById("yearly-plan-tab").getAttribute("aria-selected"), "false");
});

test("tooltips work for the highlighted alias and controls inserted after page load", async (t) => {
  const w = page(t, '<span class="highlighted" data-bs-toggle="tooltip" title="Click to copy"></span>',
    bootstrap, "js/tooltips.js");
  assert.equal(w.document.querySelector(".tooltip-inner").textContent, "Click to copy");
  const button = w.document.createElement("button");
  button.dataset.bsToggle = "tooltip";
  button.title = "Unblock sender";
  w.document.body.append(button);
  const shown = new Promise((resolve) => button.addEventListener("shown.bs.tooltip", resolve));
  button.focus();
  await shown;
  const tip = w.document.getElementById(button.getAttribute("aria-describedby"));
  assert.equal(tip.querySelector(".tooltip-inner").textContent, "Unblock sender");
});

test("failed contact updates roll back the right switch and retries use the server state", async (t) => {
  const w = page(t, `<input type="checkbox" checked class="enable-disable-contact"
    data-contact="13" data-contact-email="sender@example.org">`, "js/alias-switches.js");
  const input = w.document.querySelector("input");
  const requests = [];
  w.fetch = (url, init) => new Promise((resolve, reject) => requests.push({url, init, resolve, reject}));
  input.click();
  input.click();
  assert.equal(input.disabled, true);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, "/api/contacts/13/toggle");
  assert.equal(requests[0].init.method, "POST");
  assert.equal(requests[0].init.headers["X-Sl-Allowcookies"], "allow");
  requests[0].reject(new Error("Offline"));
  await tick();
  assert.equal(input.checked, true);
  assert.equal(input.disabled, false);
  input.click();
  requests[1].resolve({ ok: false });
  await tick();
  assert.equal(input.checked, true);
  input.click();
  requests[2].resolve({ ok: true, json: async () => ({ block_forward: false }) });
  await tick();
  assert.equal(input.checked, true);
  input.click();
  requests[3].resolve({ ok: true, json: async () => ({ block_forward: true }) });
  await tick();
  assert.equal(input.checked, false);
  assert.equal(input.disabled, false);
});

test("alias switches lock independently, restore failed saves and keep PGP semantics", async (t) => {
  const w = page(t, `<input type="checkbox" checked class="enable-disable-alias" data-alias="42">
    <a id="send-email-42"></a>
    <input type="checkbox" checked class="enable-disable-pgp" data-alias="42">
    <input type="checkbox" class="pin-alias" data-alias="42">`, "js/alias-switches.js");
  const requests = [];
  w.fetch = (url, init) => new Promise((resolve) => requests.push({url, init, resolve}));
  const [alias, pgp, pin] = w.document.querySelectorAll("input");
  for (const input of [alias, pgp, pin]) {
    input.click();
    input.click();
  }
  assert.equal(requests.length, 3);
  assert.equal(requests[0].url, "/api/aliases/42/toggle");
  assert.deepEqual(JSON.parse(requests[1].init.body), {disable_pgp: true});
  assert.deepEqual(JSON.parse(requests[2].init.body), {pinned: true});
  requests[0].resolve({ ok: true, json: async () => ({enabled: false}) });
  requests[1].resolve({ ok: false });
  requests[2].resolve({ ok: true, json: async () => ({ok: true}) });
  await tick();
  assert.equal(alias.checked, false);
  assert.ok(w.document.getElementById("send-email-42").classList.contains("disabled"));
  assert.equal(pgp.checked, true);
  assert.equal(pin.checked, true);
  assert.equal(w.document.querySelector("input:disabled"), null);
});

test("custom alias creation uses one validated submission for a click or Ctrl+Enter", (t) => {
  const template = source("templates/dashboard/custom_alias.html");
  const form = template.slice(template.indexOf("<form"), template.indexOf("</form>") + 7)
    .replace(/{%.*?%}/gs, "").replace(/{{.*?}}/gs, "1");
  const w = page(t, form, jquery, "node_modules/multiple-select/dist/multiple-select.min.js",
    "node_modules/parsleyjs/dist/parsley.min.js");
  w.eval(template.slice(template.indexOf("<script>") + 8, template.indexOf("</script>")));
  const create = w.document.getElementById("create");
  const prefix = w.document.getElementById("prefix");
  const mailboxes = w.document.getElementById("mailboxes");
  let submitted = 0;
  create.form.addEventListener("submit", (event) => {
    if (!event.defaultPrevented) submitted++;
    event.preventDefault();
  });

  prefix.value = "newsletter";
  create.click();
  assert.equal(submitted, 1);
  const shortcut = () => prefix.dispatchEvent(new w.KeyboardEvent("keydown", {
    key: "Enter", ctrlKey: true, bubbles: true, cancelable: true,
  }));
  assert.equal(shortcut(), false);
  assert.equal(submitted, 2);
  prefix.value = "  ";
  create.click();
  prefix.value = "newsletter";
  mailboxes.selectedIndex = -1;
  shortcut();
  assert.equal(submitted, 2);
});

test("rapid text edits save in order, including clearing a note, without blocking the name", async (t) => {
  const w = page(t, '<textarea id="note-7">first</textarea><input id="alias-name-7" value="Work">',
    jquery, "node_modules/multiple-select/dist/multiple-select.min.js", "js/index.js");
  const requests = [];
  w.fetch = (url, init) => new Promise((resolve) => {
    requests.push({ url, body: JSON.parse(init.body), resolve });
  });
  const note = w.document.getElementById("note-7");
  const first = w.handleNoteChange(7);
  note.value = "second";
  w.handleNoteChange(7);
  note.value = "";
  w.handleNoteChange(7);
  const name = w.handleDisplayNameChange(7);
  assert.deepEqual(requests.map(r => r.body), [{ note: "first" }, { name: "Work" }]);
  requests[1].resolve({ ok: true });
  await name;
  requests[0].resolve({ ok: false });
  await tick();
  assert.equal(requests[2].url, "/api/aliases/7");
  assert.deepEqual(requests[2].body, { note: "" });
  requests[2].resolve({ ok: true });
  await first;
});
