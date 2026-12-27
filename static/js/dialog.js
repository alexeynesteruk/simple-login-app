// Render user-supplied names, addresses and option labels as text, never HTML.
function showDialog({ title, message, buttons, callback, inputOptions, size }) {
  const opener = document.activeElement;
  const modal = $('<div class="modal" tabindex="-1" role="dialog" aria-modal="true">')
    .attr('aria-label', title || message);
  const dialog = $('<div class="modal-dialog" role="document">').appendTo(modal);
  if (size === 'large') dialog.addClass('modal-lg');
  const content = $('<div class="modal-content">').appendTo(dialog);
  if (title) {
    $('<div class="modal-header">').append($('<h5 class="modal-title">').text(title)).appendTo(content);
  }
  const body = $('<div class="modal-body">').appendTo(content);
  // Native append creates text nodes for strings and accepts explicitly built DOM nodes.
  body[0].append(message);
  let select;
  if (inputOptions) {
    select = $('<select class="form-control mt-3" aria-label="Transfer aliases">').appendTo(body);
    for (const option of inputOptions) {
      select.append(new Option(option.text, option.value));
    }
  }

  const footer = $('<div class="modal-footer">').appendTo(content);
  for (const [name, button] of Object.entries(buttons)) {
    $('<button type="button" class="btn">').addClass(button.className)
      .text(button.label).appendTo(footer).one('click', () => {
        modal.modal('hide');
        if (button.callback) button.callback();
        if (name === 'confirm') callback(select ? select.val() : true);
      });
  }

  modal.one('hidden.bs.modal', () => {
    modal.modal('dispose').remove();
    opener.focus();
  });
  modal.appendTo(document.body).modal('show');
}
