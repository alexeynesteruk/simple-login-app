// A second toggle before the first response can undo the user's change.
// Keep each switch locked until we have its confirmed state.
function bindSwitch(selector, save) {
  for (const input of document.querySelectorAll(selector)) {
    input.addEventListener("change", async () => {
      const previous = !input.checked;
      input.disabled = true;
      try {
        await save(input);
      } catch {
        input.checked = previous;
        toastr.error("Could not confirm the change. Refresh to check the saved setting.");
      } finally {
        input.disabled = false;
      }
    });
  }
}

async function saveSwitch(url, changes) {
  const response = await fetch(url, {
    method: changes ? "PUT" : "POST",
    headers: { "Content-Type": "application/json", "X-Sl-Allowcookies": "allow" },
    body: JSON.stringify(changes),
  });
  if (!response.ok) throw new Error("Switch update failed");
  return response.json();
}

bindSwitch(".enable-disable-contact", async (input) => {
  const { contact, contactEmail } = input.dataset;
  const { block_forward } = await saveSwitch(`/api/contacts/${contact}/toggle`);
  if (typeof block_forward !== "boolean") throw new Error("Missing contact status");
  input.checked = !block_forward;
  toastr.success(`${contactEmail} is ${block_forward ? "blocked" : "unblocked"}`);
});

bindSwitch(".enable-disable-alias", async (input) => {
  const { alias, aliasEmail } = input.dataset;
  const { enabled } = await saveSwitch(`/api/aliases/${alias}/toggle`);
  if (typeof enabled !== "boolean") throw new Error("Missing alias status");
  input.checked = enabled;
  document.getElementById(`send-email-${alias}`)?.classList.toggle("disabled", !enabled);
  toastr.success(`${aliasEmail} is ${enabled ? "enabled" : "disabled"}`);
});

bindSwitch(".enable-disable-pgp", async (input) => {
  const { alias, aliasEmail } = input.dataset;
  await saveSwitch(`/api/aliases/${alias}`, { disable_pgp: !input.checked });
  toastr.success(`PGP is ${input.checked ? "enabled" : "disabled"} for ${aliasEmail}`);
});

bindSwitch(".pin-alias", async (input) => {
  const { alias, aliasEmail } = input.dataset;
  await saveSwitch(`/api/aliases/${alias}`, { pinned: input.checked });
  toastr.success(`${aliasEmail} is ${input.checked ? "pinned" : "unpinned"}`);
});
