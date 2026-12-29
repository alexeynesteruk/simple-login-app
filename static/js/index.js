function getHeaders() {
  return {
    "Content-Type": "application/json",
    "X-Sl-Allowcookies": 'allow',
  }
}

// Serialize writes per field. If edits accumulate during a request, send
// just the latest committed edit and leave any in-progress typing alone.
const pendingEdits = new WeakMap();

async function saveAliasText(input, aliasId, field, label) {
  const saving = pendingEdits.has(input);
  pendingEdits.set(input, input.value);
  if (saving) return;

  try {
    while (pendingEdits.get(input) !== null) {
      const value = pendingEdits.get(input);
      pendingEdits.set(input, null);
      try {
        const response = await fetch(`/api/aliases/${aliasId}`, {
          method: "PUT",
          headers: getHeaders(),
          body: JSON.stringify({ [field]: value }),
        });
        if (!response.ok) throw new Error("Alias update failed");
        if (pendingEdits.get(input) === null) {
          toastr.success(`${label} saved for ${input.dataset.aliasEmail}`);
        }
      } catch {
        if (pendingEdits.get(input) === null) {
          toastr.error(`Could not save the ${label.toLowerCase()}. Please try again.`);
        }
      }
    }
  } finally {
    pendingEdits.delete(input);
  }
}

function handleNoteChange(aliasId) {
  return saveAliasText(document.getElementById(`note-${aliasId}`), aliasId, "note", "Description");
}

function handleDisplayNameChange(aliasId) {
  return saveAliasText(document.getElementById(`alias-name-${aliasId}`), aliasId, "name", "Display name");
}

function handleNoteFocus(aliasId) {
  document.getElementById(`note-focus-message-${aliasId}`).classList.remove('d-none');
}

function handleNoteBlur(aliasId) {
  document.getElementById(`note-focus-message-${aliasId}`).classList.add('d-none');
}

$(".mailbox-select").multipleSelect().each(function () {
  const select = $(this);
  const {aliasId, aliasEmail} = this.dataset;
  let saved = select.val();
  let saving = false;
  let pending;

  // Send edits in order. A quick second click must not be overwritten by
  // a slower first request. Restore the last confirmed selection on failure.
  select.on("change", async function () {
    pending = select.val();
    if (saving) return;
    saving = true;
    try {
      while (pending) {
        const ids = pending;
        pending = null;
        if (!ids.length) {
          toastr.error("Select at least one mailbox", "Error");
        } else {
          try {
            const res = await fetch(`/api/aliases/${aliasId}`, {
              method: "PUT",
              headers: getHeaders(),
              body: JSON.stringify({mailbox_ids: ids}),
            });
            if (!res.ok) throw new Error("Mailbox update failed");
            saved = ids;
            if (!pending) toastr.success(`Mailbox updated for ${aliasEmail}`);
            continue;
          } catch (err) {
            toastr.error("Could not save the mailboxes. Please refresh and try again.");
          }
        }
        if (!pending) {
          // The plugin skips updates if its internal selection already matches.
          // Keep the native select in sync even after a programmatic change.
          select.val(saved).multipleSelect("setSelects", saved, "value", true);
        }
      }
    } finally {
      saving = false;
    }
  });
});

function handleDisplayNameFocus(aliasId) {
  document.getElementById(`display-name-focus-message-${aliasId}`).classList.remove('d-none');
}

function handleDisplayNameBlur(aliasId) {
  document.getElementById(`display-name-focus-message-${aliasId}`).classList.add('d-none');
}

if (document.getElementById('filter-app')) {
  Vue.createApp({
    compilerOptions: { delimiters: ["[[", "]]"] },
    data: () => ({
      showFilter: false,
      showStats: false
    }),
    methods: {
      async toggleFilter() {
        let that = this;
        that.showFilter = !that.showFilter;
        store.set('showFilter', that.showFilter);
      },

      async toggleStats() {
        let that = this;
        that.showStats = !that.showStats;
        store.set('showStats', that.showStats);
      }
    },
    async mounted() {
      if (store.get("showFilter"))
        this.showFilter = true;

      if (store.get("showStats"))
        this.showStats = true;
    }
  }).mount('#filter-app');
}
