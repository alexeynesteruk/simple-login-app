$(".enable-disable-alias").change(async function () {
  let aliasId = $(this).data("alias");
  let alias = $(this).data("alias-email");

  const oldValue = !this.checked;
  this.disabled = true;
  try {
    let res = await fetch(`/api/aliases/${aliasId}/toggle`, {
      method: "POST",
      headers: getHeaders()
    });

    if (res.ok) {
      let json = await res.json();

      this.checked = json.enabled;
      if (json.enabled) {
        toastr.success(`${alias} is enabled`);
        $(`#send-email-${aliasId}`).removeClass("disabled");
      } else {
        toastr.success(`${alias} is disabled`);
        $(`#send-email-${aliasId}`).addClass("disabled");
      }
    } else {
      toastr.error("Sorry for the inconvenience! Could you refresh the page & retry please?", "Unknown Error");
      this.checked = oldValue;
    }
  } catch (e) {
    toastr.error("Sorry for the inconvenience! Could you refresh the page & retry please?", "Unknown Error");
    this.checked = oldValue;
  } finally {
    this.disabled = false;
  }
});

function getHeaders() {
  return {
    "Content-Type": "application/json",
    "X-Sl-Allowcookies": 'allow',
  }
}

$(".enable-disable-pgp").change(async function (e) {
  let aliasId = $(this).data("alias");
  let alias = $(this).data("alias-email");
  const oldValue = !$(this).prop("checked");
  let newValue = !oldValue;

  try {
    let res = await fetch(`/api/aliases/${aliasId}`, {
      method: "PUT",
      headers: getHeaders(),
      body: JSON.stringify({
        disable_pgp: oldValue,
      }),
    });

    if (res.ok) {
      if (newValue) {
        toastr.success(`PGP is enabled for ${alias}`);
      } else {
        toastr.info(`PGP is disabled for ${alias}`);
      }
    } else {
      toastr.error("Sorry for the inconvenience! Could you refresh the page & retry please?", "Unknown Error");
      // reset to the original value
      $(this).prop("checked", oldValue);
    }
  } catch (err) {
    toastr.error("Sorry for the inconvenience! Could you refresh the page & retry please?", "Unknown Error");
    // reset to the original value
    $(this).prop("checked", oldValue);
  }
});

$(".pin-alias").change(async function () {
  let aliasId = $(this).data("alias");
  let alias = $(this).data("alias-email");
  const oldValue = !$(this).prop("checked");
  let newValue = !oldValue;

  try {
    let res = await fetch(`/api/aliases/${aliasId}`, {
      method: "PUT",
      headers: getHeaders(),
      body: JSON.stringify({
        pinned: newValue,
      }),
    });

    if (res.ok) {
      if (newValue) {
        toastr.success(`${alias} is pinned`);
      } else {
        toastr.info(`${alias} is unpinned`);
      }
    } else {
      toastr.error("Sorry for the inconvenience! Could you refresh the page & retry please?", "Unknown Error");
      // reset to the original value
      $(this).prop("checked", oldValue);
    }
  } catch (e) {
    toastr.error("Sorry for the inconvenience! Could you refresh the page & retry please?", "Unknown Error");
    // reset to the original value
    $(this).prop("checked", oldValue);
  }
});

async function handleNoteChange(aliasId) {
  const noteInput = document.getElementById(`note-${aliasId}`);
  const note = noteInput.value;
  const aliasEmail = noteInput.dataset.aliasEmail;

  try {
    let res = await fetch(`/api/aliases/${aliasId}`, {
      method: "PUT",
      headers: getHeaders(),
      body: JSON.stringify({
        note: note,
      }),
    });

    if (res.ok) {
      toastr.success(`Description saved for ${aliasEmail}`);
    } else {
      toastr.error("Sorry for the inconvenience! Could you refresh the page & retry please?", "Unknown Error");
    }
  } catch (e) {
    toastr.error("Sorry for the inconvenience! Could you refresh the page & retry please?", "Unknown Error");
  }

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

async function handleDisplayNameChange(aliasId) {
  const nameInput = document.getElementById(`alias-name-${aliasId}`);
  const name = nameInput.value;
  const aliasEmail = nameInput.dataset.aliasEmail;

  try {
    let res = await fetch(`/api/aliases/${aliasId}`, {
      method: "PUT",
      headers: getHeaders(),
      body: JSON.stringify({
        name: name,
      }),
    });

    if (res.ok) {
      toastr.success(`Display name saved for ${aliasEmail}`);
    } else {
      toastr.error("Sorry for the inconvenience! Could you refresh the page & retry please?", "Unknown Error");
    }
  } catch (e) {
    toastr.error("Sorry for the inconvenience! Could you refresh the page & retry please?", "Unknown Error");
  }

}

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
