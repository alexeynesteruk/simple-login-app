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
  const loadMore = w.document.querySelector("#notifications button");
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
